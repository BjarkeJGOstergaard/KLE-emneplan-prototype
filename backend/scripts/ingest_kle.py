"""KLE data ingestion: fetch -> parse -> chunk -> embed -> store.

Implements ADR-0002 (runtime ingestion on first startup), ADR-0005 (one chunk
per Emne with its ancestor path) and ADR-0008 (local bge-m3 embeddings, 1024
dims, batched through Ollama's ``POST /api/embed``). Ollama never auto-pulls a
model, so the embed step first calls :func:`ollama_admin.ensure_model` — on a
fresh clone the model store is empty and every ``/api/embed`` would otherwise
answer HTTP 404.

Run it once at container startup (see ``backend/entrypoint.sh``) or by hand:

    python scripts/ingest_kle.py             # no-op when a previous run finished
    python scripts/ingest_kle.py --force     # always re-fetch and re-index
    python scripts/ingest_kle.py --refresh   # ignore the raw-XML cache, keep status check

The pipeline is deliberately a set of small importable functions
(:func:`parse_emneplan`, :func:`parse_handlingsfacetter`, :func:`build_chunks`,
:func:`build_embedded_text`, :func:`embed_texts`) so the interesting logic can
be unit-tested without a database, network or Ollama (``backend/tests``).

Domain vocabulary follows GLOSSARY.md (Emne, Hovedgruppe, Gruppe,
Handlingsfacet, Stikord, Vejledning, Retskildereference, udgaar). XML field
names are the recorded ones from ``documents/kle-xml-findings.md`` — do not
invent alternatives.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

# Allow `python scripts/ingest_kle.py`: sys.path[0] is then backend/scripts,
# while `db` lives one level up. Importing as `scripts.ingest_kle` (tests) is
# unaffected by this insert.
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import db  # noqa: E402  (path set up above)
from ollama_admin import ensure_model  # noqa: E402  (path set up above)

DEFAULT_EMNEPLAN_URL = "https://api.kle-online.dk/resources/kle/emneplan"
DEFAULT_HANDLINGSFACETTER_URL = "https://api.kle-online.dk/resources/kle/handlingsfacetter"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"
DEFAULT_EMBED_MODEL = "bge-m3"
DEFAULT_CACHE_DIR = "./.cache"

# ADR-0008: bge-m3, 1024 dims, one embedding path. Kept in sync with db.py.
EMBEDDING_DIM = db.EMBEDDING_DIM

FETCH_TIMEOUT_SECONDS = 300.0  # 7.5 MB emneplan from a public API
EMBED_BATCH_SIZE = 32  # ~54 ms per embedding on CPU; 32 keeps requests short
EMBED_TIMEOUT_SECONDS = 600.0

# Ingestion progress scheme (ticket 0011). Recorded as three more keys in the
# `ingestion_meta` key/value table, read by `/api/health` and rendered by the
# startup gate:
#   phase     one of PHASE_FETCH / PHASE_PARSE / PHASE_EMBED / PHASE_STORE
#   progress  how many chunks of the current phase are done
#   total     how many that phase covers (0 when it has no measurable count)
# Write frequency: once when the run starts (= reset), once per pipeline stage,
# and once per embed batch. At EMBED_BATCH_SIZE = 32 that is ~75 progress writes
# for today's ~2,401 emner — each a 3-row upsert, negligible next to the ~20 s
# an embed batch takes on CPU. Extending the scheme means adding a phase value
# here plus a label in the frontend; no schema change is involved.
PHASE_FETCH = "fetch"
PHASE_PARSE = "parse"
PHASE_EMBED = "embed"
PHASE_STORE = "store"

# Findings: an emne's title carries a "[udgår YYYY]" marker; there is no
# Historisk/UdgaaetDato field in the fuld documents, so the title is the only
# signal. Markers appear on 43 emner in the active document.
UDGAAR_MARKER_RE = re.compile(r"\[\s*udg[åa]", re.IGNORECASE)

# Findings: nearly every emne carries an echo-stikord ending in "[=Emne]" that
# just repeats the title. It is stripped from the embedded text (Q10) but kept
# in the stored metadata.
ECHO_STIKORD_MARKER = "[=Emne]"

_WS_RE = re.compile(r"\s+")
_TAG_RE = re.compile(r"<[^>]+>")


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class Retskilde:
    """One Retskildereference: legislation title plus optional paragraf/kapitel."""

    titel: str
    paragraf: str | None = None


@dataclass
class Handlingsfacet:
    """A Handlingsfacet reference: code (e.g. ``A26``) plus resolved title."""

    nr: str
    titel: str | None = None


@dataclass
class Emne:
    """One parsed Emne with its ancestor Hovedgruppe/Gruppe from nesting position."""

    kle_nummer: str
    emne_titel: str
    hovedgruppe_nr: str
    hovedgruppe_titel: str
    gruppe_nr: str
    gruppe_titel: str
    vejledning: str | None = None
    stikord: list[str] = field(default_factory=list)
    retskildereferencer: list[Retskilde] = field(default_factory=list)
    # Facet codes referenced by EmneOgHandlingsfacetStikord on this emne.
    facet_nrs: list[str] = field(default_factory=list)
    # `[udgår YYYY]` emners stay in the index (Q9) but are flagged.
    udgaar: bool = False


@dataclass
class FacetIndex:
    """The handlingsfacetter document, indexed both ways.

    ``titles``: facet code -> title (the dict lookup findings call sufficient,
    zero dangling references). ``by_emne``: emne number -> facet entries, as
    mirrored by the facet document's own EmneOgHandlingsfacetStikord/EmneNr.
    """

    titles: dict[str, str] = field(default_factory=dict)
    by_emne: dict[str, list[Handlingsfacet]] = field(default_factory=dict)
    kategorier: dict[str, str] = field(default_factory=dict)


@dataclass
class Chunk:
    """One chunk = one Emne (ADR-0005). Mirrors a row of ``emne_chunks``."""

    kle_nummer: str
    hovedgruppe_nr: str
    hovedgruppe_titel: str
    gruppe_nr: str
    gruppe_titel: str
    emne_titel: str
    vejledning: str | None
    handlingsfacetter: list[Handlingsfacet]
    stikord: list[str]
    retskildereferencer: list[Retskilde]
    udgaar: bool
    embedded_text: str = ""


# ---------------------------------------------------------------------------
# Fetch (cached on disk so dev re-runs do not hit the public API)
# ---------------------------------------------------------------------------


def fetch_xml(
    url: str,
    cache_path: Path,
    timeout: float = FETCH_TIMEOUT_SECONDS,
    refresh: bool = False,
    log=print,
) -> bytes:
    """Return the raw XML bytes for ``url``, using ``cache_path`` when present.

    ADR-0002 forbids per-request calls to api.kle-online.dk; caching the raw
    bytes means an aborted ingestion can be retried without re-downloading.
    """
    if cache_path.exists() and not refresh:
        data = cache_path.read_bytes()
        log(f"[ingest] fetch: reusing cache {cache_path} ({len(data)} bytes)")
        return data

    import httpx

    log(f"[ingest] fetch: GET {url}")
    # Content negotiation: the server serves text/xml; an Accept of ONLY
    # "application/xml" is answered with 406 Not Acceptable (verified).
    response = httpx.get(url, timeout=timeout, headers={"Accept": "text/xml, application/xml"})
    response.raise_for_status()
    data = response.content
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(data)
    log(f"[ingest] fetch: {len(data)} bytes -> {cache_path}")
    return data


# ---------------------------------------------------------------------------
# Parse (pure)
# ---------------------------------------------------------------------------


def _clean(text: str | None) -> str | None:
    """Collapse whitespace and turn empty strings into ``None``."""
    if text is None:
        return None
    collapsed = _WS_RE.sub(" ", text).strip()
    return collapsed or None


def flatten_markup(text: str | None) -> str | None:
    """Flatten (possibly escaped) XHTML to plain text, or ``None`` when empty.

    Handles both shapes the API can produce: real child elements (``<p>…</p>``,
    what the fuld documents use) and escaped markup (``&lt;p&gt;…&lt;/p&gt;``,
    which arrives as text after XML decoding). Tags become spaces so list items
    do not run together, entities are decoded, whitespace is collapsed.
    """
    if not text:
        return None
    value = unescape(text)
    value = _TAG_RE.sub(" ", value)
    value = unescape(value)
    return _clean(value)


def flatten_element(element: ET.Element | None) -> str | None:
    """Flatten an XHTML-bearing element (e.g. ``EmneVejledning``) to plain text.

    ``EmneVejledning`` is optional on ~29% of emners, so ``None`` is normal.
    """
    if element is None:
        return None
    return flatten_markup(" ".join(element.itertext()))


def element_text(element: ET.Element | None, tag: str) -> str | None:
    """Return the flattened text of a direct child ``tag``, or ``None``."""
    if element is None:
        return None
    child = element.find(tag)
    if child is None:
        return None
    return _clean(" ".join(child.itertext()))


def is_udgaar(emne_titel: str | None) -> bool:
    """True when the emne title carries a ``[udgår YYYY]`` marker (Q9 flag)."""
    return bool(emne_titel and UDGAAR_MARKER_RE.search(emne_titel))


def is_echo_stikord(stikord: str) -> bool:
    """True for the ``… [=Emne]`` echo-stikord that just repeats the title (Q10)."""
    return stikord.strip().lower().endswith(ECHO_STIKORD_MARKER.lower())


def _parse_stikord(emne_element: ET.Element) -> list[str]:
    """Collect ``EmneStikord/Tekst`` values in document order (no capping, Q11)."""
    stikord: list[str] = []
    for node in emne_element.findall("EmneStikord"):
        value = element_text(node, "Tekst")
        if value:
            stikord.append(value)
    return stikord


def _parse_retskildereferencer(emne_element: ET.Element) -> list[Retskilde]:
    """Collect ``EmneRetskildeReference`` entries (title + optional paragraf)."""
    references: list[Retskilde] = []
    for node in emne_element.findall("EmneRetskildeReference"):
        titel = element_text(node, "RetskildeTitel")
        if not titel:
            continue
        references.append(
            Retskilde(titel=titel, paragraf=element_text(node, "ParagrafEllerKapitel"))
        )
    return references


def _parse_facet_nrs(emne_element: ET.Element) -> list[str]:
    """Distinct facet codes from ``EmneOgHandlingsfacetStikord/HandlingsfacetNr``.

    Findings: an emne has no plain facet list; facets are derived from these
    stikord elements, and the code is resolved to a title via the
    handlingsfacetter document.
    """
    codes: list[str] = []
    for node in emne_element.findall("EmneOgHandlingsfacetStikord"):
        code = element_text(node, "HandlingsfacetNr")
        if code and code not in codes:
            codes.append(code)
    return codes


def parse_emneplan(xml: bytes | str) -> tuple[list[Emne], str | None]:
    """Parse the emneplan document into ``(emner, udgivelsesdato)``.

    Ancestors come from nesting position (Hovedgruppe -> Gruppe -> Emne); the
    fuld documents have no namespaces, so plain element paths are correct.
    Titles, vejledninger and identifiers are all optional-tolerant because the
    real document contains empty elements.
    """
    root = ET.fromstring(xml)
    udgivelsesdato = element_text(root, "UdgivelsesDato")

    emner: list[Emne] = []
    for hovedgruppe in root.findall("Hovedgruppe"):
        hovedgruppe_nr = element_text(hovedgruppe, "HovedgruppeNr")
        hovedgruppe_titel = element_text(hovedgruppe, "HovedgruppeTitel")
        for gruppe in hovedgruppe.findall("Gruppe"):
            gruppe_nr = element_text(gruppe, "GruppeNr")
            gruppe_titel = element_text(gruppe, "GruppeTitel")
            for emne_element in gruppe.findall("Emne"):
                kle_nummer = element_text(emne_element, "EmneNr")
                if not kle_nummer:
                    continue  # an emne without a number is unusable as a key
                emne_titel = element_text(emne_element, "EmneTitel") or ""
                emner.append(
                    Emne(
                        kle_nummer=kle_nummer,
                        emne_titel=emne_titel,
                        hovedgruppe_nr=hovedgruppe_nr or "",
                        hovedgruppe_titel=hovedgruppe_titel or "",
                        gruppe_nr=gruppe_nr or "",
                        gruppe_titel=gruppe_titel or "",
                        vejledning=flatten_element(emne_element.find("EmneVejledning")),
                        stikord=_parse_stikord(emne_element),
                        retskildereferencer=_parse_retskildereferencer(emne_element),
                        facet_nrs=_parse_facet_nrs(emne_element),
                        udgaar=is_udgaar(emne_titel),
                    )
                )
    return emner, udgivelsesdato


def parse_handlingsfacetter(xml: bytes | str) -> FacetIndex:
    """Parse the handlingsfacetter document into a :class:`FacetIndex`.

    Shape (verified against the live document): ``KLE-Handlingsfacetter`` ->
    ``HandlingsfacetKategori`` (``HandlingsfacetKategoriNr``/``-Titel``) ->
    ``Handlingsfacet`` (``HandlingsfacetNr``/``HandlingsfacetTitel``, … ,
    ``EmneOgHandlingsfacetStikord`` whose ``EmneNr`` mirrors the emne-side
    reference). NOTE: the fuld document prefixes every field with
    ``Handlingsfacet``/``HandlingsfacetKategori`` — there are no bare ``Nr``/
    ``Titel`` elements.
    """
    root = ET.fromstring(xml)
    index = FacetIndex()

    for kategori in root.findall("HandlingsfacetKategori"):
        kategori_nr = element_text(kategori, "HandlingsfacetKategoriNr")
        kategori_titel = element_text(kategori, "HandlingsfacetKategoriTitel")
        if kategori_nr and kategori_titel:
            index.kategorier[kategori_nr] = kategori_titel

        for facet_element in kategori.findall("Handlingsfacet"):
            facet_nr = element_text(facet_element, "HandlingsfacetNr")
            if not facet_nr:
                continue
            facet_titel = element_text(facet_element, "HandlingsfacetTitel")
            if facet_titel:
                index.titles[facet_nr] = facet_titel
            facet = Handlingsfacet(nr=facet_nr, titel=facet_titel)
            for link in facet_element.findall("EmneOgHandlingsfacetStikord"):
                emne_nr = element_text(link, "EmneNr")
                if not emne_nr:
                    continue
                attached = index.by_emne.setdefault(emne_nr, [])
                if all(existing.nr != facet_nr for existing in attached):
                    attached.append(facet)

    return index


# ---------------------------------------------------------------------------
# Chunk (pure)
# ---------------------------------------------------------------------------


def resolve_handlingsfacetter(emne: Emne, facet_index: FacetIndex) -> list[Handlingsfacet]:
    """Resolve an emne's facet codes to ``(nr, titel)`` entries.

    The emne-side ``HandlingsfacetNr`` references are authoritative; the
    facet-side mirror is merged in as a safety net (findings report zero
    dangling references, so the two normally agree).
    """
    resolved: list[Handlingsfacet] = []
    seen: set[str] = set()

    for code in emne.facet_nrs:
        resolved.append(Handlingsfacet(nr=code, titel=facet_index.titles.get(code)))
        seen.add(code)

    for facet in facet_index.by_emne.get(emne.kle_nummer, []):
        if facet.nr in seen:
            continue
        resolved.append(
            Handlingsfacet(nr=facet.nr, titel=facet.titel or facet_index.titles.get(facet.nr))
        )
        seen.add(facet.nr)

    return resolved


def build_embedded_text(chunk: Chunk) -> str:
    """Build the text that gets embedded for one chunk (ADR-0005).

    Concatenation order: hovedgruppe titel, gruppe titel, emne titel, vejledning
    (optional), handlingsfacet titler, stikord — with the ``[=Emne]`` echo
    stikord stripped (Q10) and no capping of stikord (Q11). Retskildereferencer
    stay metadata: findings say legislation is not stikord and the titles would
    add noise to the emne's semantic description.
    """
    parts: list[str] = [
        chunk.hovedgruppe_titel,
        chunk.gruppe_titel,
        chunk.emne_titel,
        chunk.vejledning or "",
    ]
    parts.extend(facet.titel or "" for facet in chunk.handlingsfacetter)
    parts.extend(stikord for stikord in chunk.stikord if not is_echo_stikord(stikord))
    return "\n".join(part.strip() for part in parts if part and part.strip())


def build_chunks(emner: list[Emne], facet_index: FacetIndex | None = None) -> list[Chunk]:
    """Turn parsed emner into one chunk per emne (never more, never fewer).

    ``[udgår YYYY]`` emners are kept and indexed (Q9) with ``udgaar=True``;
    the UI badges them rather than the pipeline hiding them.
    """
    index = facet_index or FacetIndex()
    chunks: list[Chunk] = []
    for emne in emner:
        chunk = Chunk(
            kle_nummer=emne.kle_nummer,
            hovedgruppe_nr=emne.hovedgruppe_nr,
            hovedgruppe_titel=emne.hovedgruppe_titel,
            gruppe_nr=emne.gruppe_nr,
            gruppe_titel=emne.gruppe_titel,
            emne_titel=emne.emne_titel,
            vejledning=emne.vejledning,
            handlingsfacetter=resolve_handlingsfacetter(emne, index),
            stikord=list(emne.stikord),
            retskildereferencer=list(emne.retskildereferencer),
            udgaar=emne.udgaar,
        )
        chunk.embedded_text = build_embedded_text(chunk)
        chunks.append(chunk)
    return chunks


# ---------------------------------------------------------------------------
# Embed (batched, local, ADR-0008)
# ---------------------------------------------------------------------------


def embed_texts(
    texts: list[str],
    ollama_host: str = DEFAULT_OLLAMA_HOST,
    model: str = DEFAULT_EMBED_MODEL,
    batch_size: int = EMBED_BATCH_SIZE,
    timeout: float = EMBED_TIMEOUT_SECONDS,
    log=print,
    client=None,
    on_batch=None,
) -> list[list[float]]:
    """Embed ``texts`` with Ollama's batched ``POST /api/embed``.

    The legacy single-prompt ``/api/embeddings`` endpoint is forbidden: it was
    measured at ~4 s per request versus ~54 ms per embedding here.

    ``client`` may be injected (anything with ``post(url, json=...)``) so the
    batching logic is unit-testable without a network. ``on_batch(done, total)``
    is called after every completed batch so the caller can record progress
    (ticket 0011) without the embedder knowing about the database.
    """
    if not texts:
        return []
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")

    import httpx

    own_client = client is None
    http = client or httpx.Client(base_url=ollama_host, timeout=timeout)
    embeddings: list[list[float]] = []
    batches = range(0, len(texts), batch_size)

    try:
        for start in batches:
            batch = texts[start : start + batch_size]
            response = http.post("/api/embed", json={"model": model, "input": batch})
            response.raise_for_status()
            payload = response.json()
            vectors = payload.get("embeddings") or []
            if len(vectors) != len(batch):
                raise RuntimeError(
                    f"ollama returned {len(vectors)} embeddings for {len(batch)} inputs"
                )
            for vector in vectors:
                if len(vector) != EMBEDDING_DIM:
                    raise RuntimeError(
                        f"expected {EMBEDDING_DIM}-dim embeddings from {model}, got {len(vector)}"
                    )
            embeddings.extend(vectors)
            log(
                f"[ingest] embed: {len(embeddings)}/{len(texts)} "
                f"(batch {start // batch_size + 1})"
            )
            if on_batch is not None:
                on_batch(len(embeddings), len(texts))
    finally:
        if own_client:
            http.close()

    return embeddings


# ---------------------------------------------------------------------------
# Store (TRUNCATE + full re-insert => idempotent re-ingestion)
# ---------------------------------------------------------------------------


INSERT_CHUNK_SQL = """
INSERT INTO emne_chunks (
    kle_nummer, hovedgruppe_nr, hovedgruppe_titel,
    gruppe_nr, gruppe_titel, emne_titel,
    vejledning, handlingsfacetter, stikord, retskildereferencer,
    udgaar, embedded_text, embedding
) VALUES (
    %s, %s, %s,
    %s, %s, %s,
    %s, %s::jsonb, %s::jsonb, %s::jsonb,
    %s, %s, %s::vector
)
""".strip()


def vector_literal(values: list[float]) -> str:
    """Render a float list as a pgvector text literal (``[0.1,0.2,...]``)."""
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


def chunk_to_row(chunk: Chunk, embedding: list[float]) -> tuple:
    """Map a chunk plus its vector onto the ``emne_chunks`` column order."""
    return (
        chunk.kle_nummer,
        chunk.hovedgruppe_nr,
        chunk.hovedgruppe_titel,
        chunk.gruppe_nr,
        chunk.gruppe_titel,
        chunk.emne_titel,
        chunk.vejledning,
        json.dumps([{"nr": f.nr, "titel": f.titel} for f in chunk.handlingsfacetter]),
        json.dumps(chunk.stikord),
        json.dumps(
            [{"titel": r.titel, "paragraf": r.paragraf} for r in chunk.retskildereferencer]
        ),
        chunk.udgaar,
        chunk.embedded_text,
        vector_literal(embedding),
    )


def store_chunks(conn, chunks: list[Chunk], embeddings: list[list[float]], log=print) -> int:
    """Replace the whole ``emne_chunks`` table with ``chunks`` (one transaction)."""
    if len(chunks) != len(embeddings):
        raise ValueError(f"{len(embeddings)} embeddings for {len(chunks)} chunks")

    rows = [chunk_to_row(chunk, embedding) for chunk, embedding in zip(chunks, embeddings)]
    with conn.transaction():
        conn.execute("TRUNCATE TABLE emne_chunks")
        with conn.cursor() as cur:
            cur.executemany(INSERT_CHUNK_SQL, rows)
    log(f"[ingest] store: wrote {len(rows)} rows to emne_chunks")
    return len(rows)


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_progress(conn, *, phase: str, progress: int = 0, total: int = 0, log=print) -> None:
    """Record ``phase``/``progress``/``total`` in ``ingestion_meta``; never raises.

    Progress is a UI nicety (ticket 0011, ADR-0006): a failed meta write must not
    abort a multi-minute ingestion, so it is logged and swallowed.
    """
    try:
        db.write_meta(conn, {"phase": phase, "progress": progress, "total": total})
    except Exception as exc:  # noqa: BLE001 - progress must never break ingestion
        log(f"[ingest] progress write failed (continuing): {type(exc).__name__}: {exc}")


def run_ingestion(*, force: bool = False, refresh: bool = False, log=print) -> int:
    """Fetch, parse, chunk, embed and store. Returns 0 on success, 1 on failure.

    Never raises for expected failures: the caller (entrypoint) starts the API
    regardless so ``/api/health`` can report ``failed`` instead of the container
    dying silently.
    """
    cache_dir = Path(os.getenv("CACHE_DIR", DEFAULT_CACHE_DIR))
    ollama_host = os.getenv("OLLAMA_HOST", DEFAULT_OLLAMA_HOST)
    embed_model = os.getenv("EMBED_MODEL", DEFAULT_EMBED_MODEL)
    emneplan_url = os.getenv("KLE_EMNEPLAN_URL", DEFAULT_EMNEPLAN_URL)
    facetter_url = os.getenv("KLE_HANDLINGSFACETTER_URL", DEFAULT_HANDLINGSFACETTER_URL)

    started = time.time()
    conn = None
    try:
        conn = db.connect()
        db.ensure_schema(conn)

        if not force and db.ingestion_status(conn) == db.STATUS_DONE:
            meta = db.read_meta(conn)
            log(
                "[ingest] ingestion already done "
                f"({meta.get('emner', '?')} emner, udgivelsesdato {meta.get('udgivelsesdato', '?')}); "
                "skipping (use --force to re-ingest)"
            )
            return 0

        db.write_meta(
            conn,
            {
                "status": db.STATUS_RUNNING,
                "started_at": _utc_now(),
                "error": "",
                # Reset a previous run's counters so /api/health cannot show a
                # stale bar in the seconds before the first stage reports.
                "phase": PHASE_FETCH,
                "progress": 0,
                "total": 0,
            },
        )

        emneplan_xml = fetch_xml(emneplan_url, cache_dir / "emneplan.xml", refresh=refresh, log=log)
        facetter_xml = fetch_xml(
            facetter_url, cache_dir / "handlingsfacetter.xml", refresh=refresh, log=log
        )

        write_progress(conn, phase=PHASE_PARSE, log=log)
        emner, udgivelsesdato = parse_emneplan(emneplan_xml)
        facet_index = parse_handlingsfacetter(facetter_xml)
        log(
            f"[ingest] parse: {len(emner)} emner, "
            f"{len({e.hovedgruppe_nr for e in emner})} hovedgrupper, "
            f"{len({e.gruppe_nr for e in emner})} grupper, "
            f"{len(facet_index.titles)} handlingsfacetter "
            f"(attached to {len(facet_index.by_emne)} emner), "
            f"udgivelsesdato={udgivelsesdato}"
        )

        chunks = build_chunks(emner, facet_index)
        udgaar_count = sum(1 for chunk in chunks if chunk.udgaar)
        log(
            f"[ingest] chunk: {len(chunks)} chunks (one per emne), "
            f"{udgaar_count} udgaar, "
            f"{sum(len(c.stikord) for c in chunks)} stikord, "
            f"{sum(len(c.retskildereferencer) for c in chunks)} retskildereferencer"
        )

        # The embed loop is the slow part (~20 s per batch on CPU), so it is the
        # phase whose progress the gate can actually watch advance.
        write_progress(conn, phase=PHASE_EMBED, progress=0, total=len(chunks), log=log)
        # Ollama never auto-pulls: on a fresh clone the model store is empty and
        # the first /api/embed would 404. The embed phase starts here so the
        # startup gate shows what the (multi-minute) download is for; a pull
        # failure lands in the normal failure path below (status 'failed', the
        # entrypoint still starts the API, /api/health reports it).
        log(f"[ingest] ensure model {embed_model} (pull if missing)")
        ensure_model(ollama_host, embed_model, log=log)
        log(f"[ingest] embed: {len(chunks)} texts via {embed_model} at {ollama_host}")
        embeddings = embed_texts(
            [chunk.embedded_text for chunk in chunks],
            ollama_host=ollama_host,
            model=embed_model,
            log=log,
            on_batch=lambda done, total: write_progress(
                conn, phase=PHASE_EMBED, progress=done, total=total, log=log
            ),
        )

        write_progress(
            conn, phase=PHASE_STORE, progress=len(chunks), total=len(chunks), log=log
        )
        stored = store_chunks(conn, chunks, embeddings, log=log)

        db.write_meta(
            conn,
            {
                "status": db.STATUS_DONE,
                "emner": len(chunks),
                "udgaar": udgaar_count,
                "udgivelsesdato": udgivelsesdato or "",
                "embedded": len(embeddings),
                "finished_at": _utc_now(),
                "error": "",
            },
        )
        log(
            f"[ingest] done: {stored} chunks stored in {time.time() - started:.1f}s "
            f"(emner={len(chunks)}, udgaar={udgaar_count}, udgivelsesdato={udgivelsesdato})"
        )
        return 0

    except Exception as exc:  # noqa: BLE001 - report, never crash the container
        log(f"[ingest] FAILED: {type(exc).__name__}: {exc}")
        if conn is not None:
            try:
                db.write_meta(
                    conn,
                    {"status": db.STATUS_FAILED, "error": f"{type(exc).__name__}: {exc}"[:500]},
                )
            except Exception:  # noqa: BLE001 - the DB may be the thing that failed
                log("[ingest] could not record failure in ingestion_meta")
        return 1
    finally:
        if conn is not None:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest KLE XML into pgvector (ADR-0002).")
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-ingest even when ingestion_meta.status is already 'done'",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="re-download the XML instead of using the raw cache",
    )
    args = parser.parse_args(argv)
    return run_ingestion(force=args.force, refresh=args.refresh)


if __name__ == "__main__":
    sys.exit(main())
