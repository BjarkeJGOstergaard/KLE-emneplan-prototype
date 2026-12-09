"""KLE prototype API — the six decided endpoints (AGENTS.md).

Read paths all share :mod:`retrieval` (one hybrid-retrieval implementation);
the optional chat step lives in :mod:`llm` and is selected by ``LLM_PROVIDER``
(ADR-0007). The ingestion pipeline itself is ``scripts/ingest_kle.py`` and the
schema is ``db.py``.

Endpoints:
    GET  /api/health      startup gate: ingestion status, counts, active modes
    POST /api/suggest     document/text -> ranked suggestions (forks on AI mode)
    GET  /api/hierarchy   browse tree: numbers + titles + udgaar flags
    GET  /api/emner/{nr}  one emne's details (vejledning, stikord, facetter, retskilder)
    GET  /api/search      deterministic hybrid search, never calls an LLM
    POST /api/reindex     background re-ingestion; progress via /api/health

``relevans`` is always the retrieval vector distance (ADR-0003, ADR-0007); the
suggestion list is always the retrieval top-k in every mode, with udgåede emner
filtered out of that pool (ticket 0015). In AI modes the LLM only annotates each
candidate (``begrundelse`` + ``handlingsfacet``) — it can never filter the list
(ADR-0009). The order of the model's answer array is its own ranking, so in AI
modes ``POST /api/suggest`` additionally carries ``llm_ranking``: the model's
best-first ordering of the *same* emner, next to the measured-distance order
(ADR-0010, ticket 0016). ``suggestions`` keeps the retrieval order unchanged.
"""

from __future__ import annotations

import io
import os
import threading
from contextlib import contextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request

import db
import llm
import ollama_admin
import retrieval
from scripts import ingest_kle

app = FastAPI(title="KLE prototype API", version="0.2.0")

# Uploads are phone photos and one-page PDFs; 20 MB is generous and bounds memory.
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
# Below this a document cannot carry a useful classification signal.
MIN_TEXT_CHARS = 10

TEXT_SUFFIXES = (".txt", ".text", ".md", ".csv")
PDF_SUFFIXES = (".pdf",)
PDF_MAGIC = b"%PDF"

# How many retrieved candidates go to the LLM (ticket 0005) and how many
# suggestions the user sees in off mode.
CANDIDATE_LIMIT = llm.CANDIDATE_LIMIT
SEARCH_LIMIT = 20


class DocumentError(ValueError):
    """Raised when an upload cannot be turned into text.

    Carries the HTTP status so the frontend can show its Danish copy per case
    (415 unsupported type, 413 too large, 422 unusable input) instead of an
    English detail string.
    """

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Infrastructure seams (tests monkeypatch these)
# ---------------------------------------------------------------------------


@contextmanager
def db_connection():
    """One short-lived psycopg connection per request, closed no matter what."""
    try:
        conn = db.connect(connect_timeout=10)
    except Exception as exc:  # noqa: BLE001 - a dead DB is a 503, not a 500
        raise HTTPException(
            status_code=503, detail=f"database unavailable: {type(exc).__name__}"
        ) from exc
    try:
        yield conn
    finally:
        conn.close()


def _as_int(value: str | None) -> int:
    """Parse a meta value to int, tolerating empty/garbage (never 500 a gate)."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def embed_model_available(*, environ=None) -> tuple[bool, str]:
    """Return ``(ok, reason)`` — whether Ollama has ``EMBED_MODEL``, without a pull.

    Health-check only: one ``GET /api/tags`` plus a name match (never an embed),
    so a status endpoint cannot trigger a multi-GB download. ``reason`` is ""
    when ok, ``"embed_model_missing"`` when Ollama answers but lacks the model,
    or ``"embed_model_unreachable"`` when the tags call fails.
    """
    env = os.environ if environ is None else environ
    host = llm.ollama_host(env)
    model = env.get("EMBED_MODEL") or "bge-m3"
    try:
        present = ollama_admin.is_installed(host, model)
    except ollama_admin.OllamaModelError:
        return False, "embed_model_unreachable"
    return present, ("" if present else "embed_model_missing")


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    """Startup gate: ingestion status, counts, active modes (ADR-0002, ADR-0007).

    Always HTTP 200 so the frontend/gate can poll it. A database that is not up
    yet is normal during first startup, so connection errors degrade the payload
    instead of raising:
        {"status": "degraded", "ingestion": "unknown", "error": "..."}

    Env is read per request so a restarted container (or a test) sees the
    current LLM_PROVIDER without re-importing the module.

    The embedding model is checked against Ollama's tag list too (a cheap
    ``GET /api/tags``, no pull and no real embed): queries embed in every mode,
    so a missing or unreachable model degrades the payload with an
    ``embed_model_status`` reason instead of letting the gate claim ``ok`` while
    ``suggest``/``search`` 503.

    While ingestion is pending/running the payload also carries ``phase``,
    ``progress`` and ``total`` (ticket 0011) so the gate can draw a determinate
    progress bar; those keys are omitted once the run is done or failed.
    """
    provider = llm.active_provider()
    payload: dict = {
        "status": "ok",
        "ingestion": "unknown",
        "counts": {},
        "llm_provider": provider,
        "embed_model": os.getenv("EMBED_MODEL", "bge-m3"),
        # Which chat model the active provider will use ("" in off mode).
        "chat_model": (
            llm.ollama_chat_model() if provider == "ollama"
            else llm.openai_model() if provider == "openai"
            else ""
        ),
        "reindex_running": _reindex_in_progress(),
    }

    try:
        conn = db.connect(connect_timeout=3)
        try:
            meta = db.read_meta(conn)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - a missing DB must not break the gate
        payload["status"] = "degraded"
        payload["error"] = f"{type(exc).__name__}: {exc}"
        return payload

    ingestion = meta.get("status", db.STATUS_PENDING)
    payload["ingestion"] = ingestion
    payload["counts"] = {
        "emner": _as_int(meta.get("emner")),
        "udgaar": _as_int(meta.get("udgaar")),
    }
    if meta.get("udgivelsesdato"):
        payload["udgivelsesdato"] = meta["udgivelsesdato"]
    if meta.get("finished_at"):
        payload["finished_at"] = meta["finished_at"]

    # Live pipeline progress (ticket 0011). Only meaningful mid-run: a done or
    # failed ingestion must not leave a half-filled bar in the gate.
    if ingestion in (db.STATUS_PENDING, db.STATUS_RUNNING):
        payload["phase"] = meta.get("phase", "")
        payload["progress"] = _as_int(meta.get("progress"))
        payload["total"] = _as_int(meta.get("total"))

    if ingestion == db.STATUS_FAILED:
        payload["status"] = "degraded"
        payload["error"] = meta.get("error", "")

    embed_ok, embed_reason = embed_model_available()
    payload["embed_model_status"] = "ok" if embed_ok else embed_reason
    if not embed_ok:
        payload["status"] = "degraded"

    return payload


# ---------------------------------------------------------------------------
# Document input: JSON {"text": ...} or multipart file upload (.txt / .pdf)
# ---------------------------------------------------------------------------


def extract_document_text(filename: str | None, content: bytes) -> str:
    """Turn an uploaded file into plain text (``.txt`` UTF-8, ``.pdf`` via pypdf).

    Suffix decides first; a missing/unknown suffix falls back to magic-byte
    sniffing so a file dragged in without an extension still works. Everything is
    in-memory (no temp files) because uploads are small and one-shot.
    """
    if not content:
        raise DocumentError("The uploaded file is empty.")

    suffix = os.path.splitext(filename or "")[1].lower()
    looks_pdf = content[: len(PDF_MAGIC)] == PDF_MAGIC

    if suffix in PDF_SUFFIXES or (suffix not in TEXT_SUFFIXES and looks_pdf):
        return _extract_pdf_text(content)
    if suffix in TEXT_SUFFIXES or not suffix:
        return content.decode("utf-8", errors="replace")
    if looks_pdf:  # unknown suffix but the bytes are a PDF
        return _extract_pdf_text(content)
    raise DocumentError(
        f"Unsupported file type '{suffix}'. Upload a .txt or .pdf file, or send JSON {{\"text\": ...}}.",
        status_code=415,
    )


def _extract_pdf_text(content: bytes) -> str:
    """Extract text from every PDF page with pypdf (layered text only, no OCR)."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(content))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - malformed upload is a 400
        raise DocumentError(f"Could not read the PDF: {type(exc).__name__}") from exc

    text = "\n".join(pages).strip()
    if not text:
        raise DocumentError(
            "The PDF contains no readable text (it may be a scanned image)."
        )
    return text


async def read_suggest_request(request: Request) -> tuple[str, str | None]:
    """Return ``(text, filename)`` from a JSON body, a multipart upload or raw text."""
    content_type = (request.headers.get("content-type") or "").lower()

    if content_type.startswith("application/json"):
        try:
            payload = await request.json()
        except Exception as exc:  # noqa: BLE001 - malformed JSON is a 400
            raise DocumentError("The request body is not valid JSON.") from exc
        if not isinstance(payload, dict):
            raise DocumentError('The JSON body must be an object: {"text": "..."}.')
        text = payload.get("text")
        if text is not None and not isinstance(text, str):
            raise DocumentError("The 'text' field must be a string.")
        return text or "", None

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None:
            # Tolerate a text field posted as a form value instead of a file.
            text = form.get("text")
            if isinstance(text, str):
                return text, None
            raise DocumentError(
                "Multipart request needs a 'file' field (.txt or .pdf)."
            )
        if hasattr(upload, "read"):
            content = await upload.read()
            filename = getattr(upload, "filename", None)
        else:  # a plain form value was sent under the name 'file'
            content = str(upload).encode("utf-8")
            filename = "upload.txt"
        if len(content) > MAX_UPLOAD_BYTES:
            raise DocumentError(
                f"The file is too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
                status_code=413,
            )
        return extract_document_text(filename, content), filename

    # Fallback: raw text/plain body (handy for curl and for the frontend's
    # "paste text" box, which can post the string directly).
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise DocumentError(
            f"The request is too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
            status_code=413,
        )
    return body.decode("utf-8", errors="replace"), None


# ---------------------------------------------------------------------------
# Suggestion assembly (off mode vs LLM mode) — pure, unit-testable
# ---------------------------------------------------------------------------


def build_suggestions(
    document_text: str,
    candidates: list[dict[str, Any]],
    *,
    provider: str | None = None,
    client: Any = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]] | None, str | None]:
    """Merge retrieval results with the LLM's per-candidate annotations (ADR-0009).

    Returns ``(suggestions, llm_ranking, notice)``.

    ``suggestions`` is ALWAYS the retrieval ranking, in measured-distance order —
    the LLM cannot filter, drop or reorder it, and its shape is unchanged (off
    mode's response stays byte-identical to before, ticket 0016). In AI modes it
    supplies a mandatory Danish ``begrundelse`` and an optional
    ``handlingsfacet`` for every candidate (ticket 0012); ``off`` skips the call
    entirely (ADR-0007).

    ``llm_ranking`` is the model's own ranking: the SAME suggestion objects,
    reordered by the array order of its answer, best first (ADR-0010, ticket
    0016). It is ``None`` in ``off`` mode and after any LLM failure.

    Any LLM failure — including an answer that stays incomplete after its one
    corrective retry — degrades to the un-annotated retrieval list plus a
    user-facing notice: the product must stay useful *and* visibly say so
    (ticket 0013, ADR-0006). ``notice`` is ``None`` on a clean run.
    """
    provider = provider or llm.active_provider()
    suggestions = [retrieval.suggestion_from_emne(candidate) for candidate in candidates]

    if provider == "off" or not candidates:
        return suggestions, None, None

    try:
        selection = llm.select_candidates(
            llm.document_excerpt(document_text),
            candidates,
            client=client,
            provider=provider,
            limit=CANDIDATE_LIMIT,
        )
    except llm.LlmError:
        return suggestions, None, (
            "Sprogmodellen kunne ikke bruges til dette dokument — "
            "forslagene er derfor kun baseret på søgningen."
        )

    by_number = {item["kle_nummer"]: item for item in selection}
    for suggestion in suggestions:  # retrieval order IS the presentation order
        annotation = by_number.get(suggestion["kle_nummer"])
        if annotation is None:
            continue
        suggestion["handlingsfacet"] = annotation.get("handlingsfacet")
        suggestion["begrundelse"] = annotation.get("begrundelse")

    # ADR-0010 / ticket 0016: the model's answer array order is its own
    # ranking, best first. llm_ranking is the SAME suggestion objects,
    # reordered by that judgment — never a different selection.
    by_suggestion = {suggestion["kle_nummer"]: suggestion for suggestion in suggestions}
    llm_ranking = [
        by_suggestion[item["kle_nummer"]]
        for item in selection
        if item["kle_nummer"] in by_suggestion
    ]
    # Defensive: only serve a full reordering of the same emner. Coverage
    # (ADR-0009) guarantees this, but a shorter list would be a silent lie.
    if len(llm_ranking) != len(suggestions):
        return suggestions, None, None
    return suggestions, llm_ranking, None


# ---------------------------------------------------------------------------
# POST /api/suggest
# ---------------------------------------------------------------------------


@app.post("/api/suggest")
async def suggest(request: Request) -> dict:
    """Document or text -> ranked KLE suggestions (ADR-0003, ADR-0007).

    Accepts ``{"text": "..."}`` JSON, a multipart ``file`` (.txt/.pdf) or a raw
    text/plain body. The retrieval step is identical in every AI mode; only the
    optional selection/reasoning step differs.
    """
    try:
        text, filename = await read_suggest_request(request)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    text = (text or "").strip()
    if len(text) < MIN_TEXT_CHARS:
        raise HTTPException(
            status_code=422,
            detail=f"Not enough text to classify (need at least {MIN_TEXT_CHARS} characters).",
        )

    provider = llm.active_provider()
    # The suggestion list is the retrieval top-k in EVERY mode (ADR-0009,
    # ticket 0012); in AI modes those same k candidates are what the model
    # annotates — it can never remove emner from the list.
    limit = CANDIDATE_LIMIT

    with db_connection() as conn:
        try:
            # Ticket 0015: udgåede emner must never be suggested, and they must
            # not reach the raw "Rå genfinding" data either — those are these
            # same candidates. Dropping them inside retrieval (before
            # llm.select_candidates) also keeps ADR-0009 intact: the model only
            # ever sees, and can only ever annotate, active candidates.
            candidates = retrieval.hybrid_search(
                conn, text, limit=limit, exclude_udgaar=True
            )
        except Exception as exc:  # noqa: BLE001 - embedding/DB failure is a 503
            raise HTTPException(
                status_code=503, detail=f"retrieval failed: {type(exc).__name__}: {exc}"
            ) from exc

    suggestions, llm_ranking, notice = build_suggestions(text, candidates, provider=provider)
    payload: dict = {"mode": provider, "suggestions": suggestions}
    # ADR-0010 / ticket 0016: the model's own best-first ordering of the same
    # emner. Only present on a clean AI-mode run, so off mode's response is
    # unchanged and a degraded run falls back to the single vector column.
    if llm_ranking is not None:
        payload["llm_ranking"] = llm_ranking
    if notice:
        payload["notice"] = notice
    if filename:
        payload["filename"] = filename
    return payload


# ---------------------------------------------------------------------------
# GET /api/hierarchy
# ---------------------------------------------------------------------------


@app.get("/api/hierarchy")
def hierarchy() -> dict:
    """Full browse tree (Hovedgruppe -> Gruppe -> Emne), numbers/titles/flags only."""
    with db_connection() as conn:
        try:
            rows = retrieval.hierarchy_rows(conn)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=503, detail=f"hierarchy unavailable: {type(exc).__name__}"
            ) from exc
    return retrieval.build_hierarchy(rows)


# ---------------------------------------------------------------------------
# GET /api/emner/{nr}
# ---------------------------------------------------------------------------


@app.get("/api/emner/{nr:path}")
def emne(nr: str) -> dict:
    """One Emne's details, including its Hovedgruppe/Gruppe path. 404 if unknown."""
    # Accept both '17.21.01' and an encoded '17.21.01/' trailing slash.
    kle_nummer = nr.strip().rstrip("/")
    with db_connection() as conn:
        try:
            row = retrieval.fetch_emne(conn, kle_nummer)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=503, detail=f"database error: {type(exc).__name__}"
            ) from exc

    if row is None:
        raise HTTPException(status_code=404, detail=f"Unknown KLE number: {kle_nummer}")

    return {
        "kle_nummer": row["kle_nummer"],
        "emne_titel": row["emne_titel"],
        "hovedgruppe_nr": row["hovedgruppe_nr"],
        "hovedgruppe_titel": row["hovedgruppe_titel"],
        "gruppe_nr": row["gruppe_nr"],
        "gruppe_titel": row["gruppe_titel"],
        "vejledning": row["vejledning"],
        "stikord": row["stikord"],
        "handlingsfacetter": row["handlingsfacetter"],
        "retskildereferencer": row["retskildereferencer"],
        "udgaar": row["udgaar"],
    }


# ---------------------------------------------------------------------------
# GET /api/search
# ---------------------------------------------------------------------------


@app.get("/api/search")
def search(
    q: str = Query(..., min_length=1, description="Case type or free-text query"),
    limit: int = Query(SEARCH_LIMIT, ge=1, le=50),
) -> dict:
    """Deterministic hybrid search for the browse view. Never calls an LLM."""
    query = q.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Query 'q' must not be empty.")

    with db_connection() as conn:
        try:
            # Browse path: udgåede emner stay searchable and badged — ticket
            # 0015 scopes the hide rule to /api/suggest only.
            results = retrieval.hybrid_search(
                conn, query, limit=limit, exclude_udgaar=False
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=503, detail=f"retrieval failed: {type(exc).__name__}: {exc}"
            ) from exc

    return {
        "query": query,
        "results": [
            {
                "kle_nummer": row["kle_nummer"],
                "emne_titel": row["emne_titel"],
                "hovedgruppe_nr": row["hovedgruppe_nr"],
                "hovedgruppe_titel": row["hovedgruppe_titel"],
                "gruppe_nr": row["gruppe_nr"],
                "gruppe_titel": row["gruppe_titel"],
                "relevans": row["relevans"],
                "udgaar": row["udgaar"],
            }
            for row in results
        ],
    }


# ---------------------------------------------------------------------------
# POST /api/reindex
# ---------------------------------------------------------------------------

_reindex_lock = threading.Lock()
_reindex_thread: threading.Thread | None = None


def _reindex_in_progress() -> bool:
    """True while this process' reindex thread is alive."""
    thread = _reindex_thread
    return bool(thread is not None and thread.is_alive())


def run_reindex() -> None:
    """Background worker: force a full re-ingestion (status is in ``ingestion_meta``)."""
    try:
        ingest_kle.run_ingestion(force=True)
    except Exception:  # noqa: BLE001 - run_ingestion already records failures
        pass


@app.post("/api/reindex")
def reindex() -> dict:
    """Start a background re-ingestion. 409 when one is already running.

    Progress is observable through ``GET /api/health`` because the pipeline
    writes ``status`` (pending/running/done/failed) to ``ingestion_meta``.
    """
    global _reindex_thread

    with _reindex_lock:
        if _reindex_in_progress():
            raise HTTPException(status_code=409, detail="Reindex is already running.")

        # A reindex started by another process (or by the startup gate) is also a
        # conflict: two concurrent TRUNCATE+INSERT runs would interleave.
        with db_connection() as conn:
            try:
                status = db.ingestion_status(conn)
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=503, detail=f"database unavailable: {type(exc).__name__}"
                ) from exc
        if status == db.STATUS_RUNNING:
            raise HTTPException(status_code=409, detail="Ingestion is already running.")

        _reindex_thread = threading.Thread(
            target=run_reindex, name="kle-reindex", daemon=True
        )
        _reindex_thread.start()

    return {"accepted": True}
