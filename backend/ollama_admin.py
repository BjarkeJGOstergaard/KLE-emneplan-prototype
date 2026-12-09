"""Ollama model administration: make sure a model is installed before use.

Why this exists (ADR-0002 "one `docker compose up`" / ADR-0008 local embeddings):
the Ollama service keeps its models in a volume that is **empty on a fresh
clone**, and Ollama does **not** auto-pull a model when an API call asks for it
— ``POST /api/embed`` (or ``/api/chat``) with an absent model answers HTTP 404
``{"error": "model '<name>' not found"}``. Without a pull step the first
startup ingestion dies at the first embed request and the documented recovery
(``python scripts/ingest_kle.py --force``) dies the same way, so the stack is
not actually unattended on a virgin machine.

Ollama's pull API (``POST /api/pull`` with ``{"name": "<model>"}``) streams
NDJSON progress lines, e.g.::

    {"status": "pulling manifest"}
    {"status": "downloading", "digest": "...", "total": 1200000, "completed": 400000}
    {"status": "verifying sha256 digest"}
    {"status": "success"}

and reports failures as ``{"error": "..."}`` — either as a line inside the
stream or with a non-200 response status. :func:`ensure_model` hides both.

Both call sites use this module rather than re-implementing the check:
:func:`scripts.ingest_kle.run_ingestion` (embedding model, fatal for ingestion)
and ``scripts/ensure_models.py`` (embed + chat models, non-fatal for the
entrypoint).
"""

from __future__ import annotations

import json

# A tags listing is a local round-trip: if it takes more than a few seconds the
# service is not answering and the caller should degrade instead of hanging.
TAGS_TIMEOUT_SECONDS = 15.0

# The pull is a multi-GB download over the user's internet connection; a
# per-read timeout has to be generous enough that a slow segment never aborts
# the download (the "600 s per-request timeout killed the first ingestion" bug).
PULL_TIMEOUT_SECONDS = 3600.0

# Log a download line only when the percentage crosses one of these steps, so a
# ~1.2 GB pull produces a handful of lines instead of thousands.
PROGRESS_LOG_STEP_PERCENT = 25


class OllamaModelError(RuntimeError):
    """A model is missing and could not be pulled (English message)."""


def _normalise(name: str) -> str:
    """Map a bare model name onto its implicit ``:latest`` tag.

    ``GET /api/tags`` reports ``bge-m3:latest`` when the caller asked for
    ``bge-m3``; comparing the raw strings would re-pull the model on every run.
    """
    clean = (name or "").strip()
    return clean if not clean or ":" in clean else f"{clean}:latest"


def installed_models(host: str, *, client=None, log=print) -> list[str]:
    """Return the model names Ollama already has, or raise :class:`OllamaModelError`."""
    import httpx

    own_client = client is None
    http = client or httpx.Client(timeout=TAGS_TIMEOUT_SECONDS)
    try:
        try:
            response = http.get(f"{host.rstrip('/')}/api/tags", timeout=TAGS_TIMEOUT_SECONDS)
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:  # noqa: BLE001 - normalised for the caller
            raise OllamaModelError(
                f"could not list Ollama models at {host}: {type(exc).__name__}: {exc}"
            ) from exc
    finally:
        if own_client:
            http.close()

    models = payload.get("models") if isinstance(payload, dict) else None
    names: list[str] = []
    for entry in models or []:
        if isinstance(entry, dict):
            name = entry.get("name") or entry.get("model")
            if name:
                names.append(str(name))
    return names


def is_installed(host: str, model: str, *, client=None, log=print) -> bool:
    """Return True when ``model`` is already in Ollama's tag list, without a pull.

    The health-check seam: one ``GET /api/tags`` plus a name comparison, so a
    status endpoint never triggers :func:`ensure_model`'s multi-GB download.
    Raises :class:`OllamaModelError` when the tag list cannot be read (Ollama
    down), so callers can distinguish "missing" from "unreachable".
    """
    installed = {_normalise(name) for name in installed_models(host, client=client, log=log)}
    return _normalise(model) in installed


def _error_text(response) -> str:
    """Best-effort extraction of Ollama's ``{"error": "..."}`` body."""
    try:
        payload = response.json()
    except Exception:  # noqa: BLE001 - the body may not be JSON at all
        return ""
    if isinstance(payload, dict):
        error = payload.get("error")
        if error:
            return str(error)
    return ""


def _pull(host: str, model: str, http, *, log=print) -> None:
    """Stream ``POST /api/pull`` to completion; raise on any failure."""
    url = f"{host.rstrip('/')}/api/pull"
    last_step = -1
    seen_statuses: set[str] = set()
    saw_success = False

    with http.stream(
        "POST", url, json={"name": model}, timeout=PULL_TIMEOUT_SECONDS
    ) as response:
        status_code = getattr(response, "status_code", 200)
        if status_code >= 400:
            detail = _error_text(response)
            raise OllamaModelError(
                f"ollama pull {model} failed (HTTP {status_code})"
                + (f": {detail}" if detail else "")
            )
        for raw_line in response.iter_lines():
            line = (raw_line or "").strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:  # noqa: PERF203 - a non-JSON keep-alive line is ignorable
                continue
            if not isinstance(event, dict):
                continue

            if event.get("error"):
                raise OllamaModelError(f"ollama pull {model} failed: {event['error']}")

            status = str(event.get("status") or "")
            if status == "success":
                saw_success = True
                break

            total = event.get("total")
            completed = event.get("completed")
            if isinstance(total, int) and isinstance(completed, int) and total > 0:
                percent = int(completed * 100 / total)
                step = percent // PROGRESS_LOG_STEP_PERCENT
                if step > last_step:
                    last_step = step
                    log(f"[ollama] pull {model}: {percent}%")
            elif status and status not in seen_statuses:
                # Manifest/digest/verification steps carry no byte counters, but
                # each one is worth a single line ("pulling manifest", ...).
                seen_statuses.add(status)
                log(f"[ollama] pull {model}: {status}")

    if not saw_success:
        raise OllamaModelError(f"ollama pull {model} ended without a success line")
    log(f"[ollama] model {model} ready")


def ensure_model(host: str, model: str, *, client=None, log=print) -> bool:
    """Ensure ``model`` is installed on the Ollama at ``host``.

    Returns ``True`` when the model had to be pulled and ``False`` when it was
    already installed (the warm path: one ``GET /api/tags``, no download — so
    calling this on every startup is free). Idempotent.

    ``client`` may be injected (an ``httpx.Client``-like object providing
    ``get``/``stream``) so the pull logic is unit-testable without a network.

    Raises :class:`OllamaModelError` on any failure — the caller decides whether
    that is fatal (ingestion: yes) or degradable (chat model: no).
    """
    if not model or not model.strip():
        raise OllamaModelError("no Ollama model name given")

    import httpx

    own_client = client is None
    http = client or httpx.Client(timeout=PULL_TIMEOUT_SECONDS)
    try:
        installed = {_normalise(name) for name in installed_models(host, client=http, log=log)}
        if _normalise(model) in installed:
            log(f"[ollama] model {model} already installed")
            return False

        log(f"[ollama] model {model} missing — pulling it (this can take several minutes)")
        _pull(host, model, http, log=log)
        return True
    finally:
        if own_client:
            http.close()
