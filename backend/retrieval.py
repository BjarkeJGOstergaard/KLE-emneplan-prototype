"""Shared hybrid retrieval for every read path (ADR-0003, tickets 0003 and 0004).

Both ``POST /api/suggest`` and ``GET /api/search`` go through :func:`hybrid_search`
here — there is exactly one retrieval implementation, so the two features can
never drift apart.

The pipeline, in order:

1. **Query chunking** (ticket 0003): the input text is split into ~1k-token
   chunks and all chunks are embedded in ONE batched call to Ollama's
   ``POST /api/embed`` (``ingest_kle.embed_texts``). A short query degrades to a
   single chunk; a long document is never head-truncated.
2. **Vector search per chunk**: ``ORDER BY embedding <-> %s::vector LIMIT n``
   (``<->`` = pgvector's Euclidean distance, the operator the index uses).
   Distances are merged per Emne by BEST (minimum) distance across the
   document's chunks.
3. **Keyword search**: plain ``ILIKE`` over ``emne_titel``/``embedded_text``/
   ``stikord``, scored by how many query terms matched. No external search
   engine, no Postgres FTS — the taxonomy is ~2.4k short rows.
4. **Fusion** (ticket 0004): reciprocal rank fusion of the two rankings,
   ``1 / (60 + rank)`` summed per Emne. Structured filters (``kle_nummer``
   prefix, exact number, hovedgruppe) stay hard ``WHERE`` clauses and are
   applied *before* ranking. ``udgaar`` is a *flag*, never a hard filter:
   udgåede emner stay searchable and are badged in the browse UI (ADR-0005 /
   Q9). The one exception is the opt-in ``exclude_udgaar`` switch, which the
   suggestion path sets because udgåede emner must never be suggested
   (ticket 0015); ``/api/search`` and ``/api/hierarchy`` keep today's behaviour.

   RRF is a *working approach, not a hard rule* (ticket 0004 caveat): it avoids
   normalising vector distance against keyword scores, which live on different
   scales, and it is deterministic.

``relevans`` is ALWAYS the retrieval vector distance (ADR-0003, ADR-0007) — the
LLM never contributes to ranking or relevance, and this module never calls an
LLM at all.

Storage is one row per Emne (ADR-0005); the SQL below is plain psycopg 3
against ``emne_chunks``. The pure helpers (chunking, fusion, row mapping) are
separated from the four thin SQL functions (``vector_search``,
``keyword_search``, ``resolve_distances``, ``fetch_emne``) so tests can swap
the database out without a Postgres server.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from scripts import ingest_kle

# bge-m3 takes ~8k tokens. Chunking is a WORD-COUNT APPROXIMATION: ~1000 tokens
# is treated as ~750 words (Danish text runs ~1.3 tokens/word). This is
# deliberately crude — it only needs to keep each chunk inside the model's
# context, not to be token-exact (ticket 0003).
WORDS_PER_CHUNK = 750

# Safety cap for absurd uploads (a 100-page PDF). 40 chunks ≈ 30k words; beyond
# that the marginal recall is nil and the latency is not worth it.
MAX_QUERY_CHUNKS = 40

# Candidates fetched per ranking before fusion. Wide enough that fusion, not the
# SQL LIMIT, decides the order; small enough to stay fast.
VECTOR_CANDIDATES = 50
KEYWORD_CANDIDATES = 50

# Final result count: top-10 candidates go to the LLM (ticket 0005).
DEFAULT_LIMIT = 10

# RRF damping constant (ticket 0004: 1/(60+rank), the standard value).
RRF_K = 60

# Up to this many distinct query terms drive the keyword ranking.
MAX_KEYWORD_TERMS = 8
MIN_KEYWORD_LENGTH = 3

# Snippet length recorded as the best-matching query chunk in the evidence.
MATCHED_TEXT_CHARS = 400

DEFAULT_OLLAMA_HOST = ingest_kle.DEFAULT_OLLAMA_HOST
DEFAULT_EMBED_MODEL = ingest_kle.DEFAULT_EMBED_MODEL

# Column order used by every SELECT below; keep in sync with :func:`row_to_emne`.
EMNE_COLUMNS: tuple[str, ...] = (
    "kle_nummer",
    "hovedgruppe_nr",
    "hovedgruppe_titel",
    "gruppe_nr",
    "gruppe_titel",
    "emne_titel",
    "vejledning",
    "handlingsfacetter",
    "stikord",
    "retskildereferencer",
    "udgaar",
    "embedded_text",
)
COLUMNS_SQL = ", ".join(EMNE_COLUMNS)


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested without a database)
# ---------------------------------------------------------------------------


def chunk_text(text: str | None, max_words: int = WORDS_PER_CHUNK) -> list[str]:
    """Split ``text`` into word-count chunks (≈750 words ≈ ~1k tokens).

    Whitespace is normalised as a side effect of ``str.split()``. Empty text
    yields ``[]``; short text yields a single chunk, which is the natural
    degradation ticket 0003 asks for. No overlap: an Emne description is a
    whole-row embedding, so overlap would only duplicate candidates.
    """
    if not text or not text.strip():
        return []
    if max_words < 1:
        raise ValueError("max_words must be >= 1")
    words = text.split()
    return [
        " ".join(words[start : start + max_words])
        for start in range(0, len(words), max_words)
    ][:MAX_QUERY_CHUNKS]


def keyword_terms(text: str | None, limit: int = MAX_KEYWORD_TERMS) -> list[str]:
    """Distinct lowercase words from ``text`` used for the ILIKE keyword ranking.

    Crude on purpose: ``ILIKE`` has no stemming, so short/stopword-ish tokens
    are dropped by length and the first ``limit`` distinct words are kept. The
    first words of a Danish document (subject line, case type) are the most
    informative, so document order is the right priority.
    """
    if not text:
        return []
    terms: list[str] = []
    seen: set[str] = set()
    for raw in text.split():
        term = raw.strip(".,;:!?()[]{}\"'«»/\\-–—").lower()
        if len(term) < MIN_KEYWORD_LENGTH:
            continue
        if term in seen:
            continue
        seen.add(term)
        terms.append(term)
        if len(terms) >= limit:
            break
    return terms


def rrf_scores(rankings: Iterable[Sequence[str]], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal rank fusion: ``sum(1 / (k + rank))`` over every ranking.

    ``rank`` is 1-based. Missing from a ranking = no contribution from it, so
    an Emne found by both lists outranks one found by only one of them.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, kle_nummer in enumerate(ranking, start=1):
            scores[kle_nummer] = scores.get(kle_nummer, 0.0) + 1.0 / (k + rank)
    return scores


def fuse_rankings(*rankings: Sequence[str], k: int = RRF_K) -> list[str]:
    """Order Emne numbers by fused RRF score (descending), ties by number.

    Deterministic: equal scores fall back to ``kle_nummer`` so the same query
    always returns the same order (the frontend must not flicker).
    """
    scores = rrf_scores(rankings, k=k)
    return sorted(scores, key=lambda nr: (-scores[nr], nr))


def ranking_of(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """Project rows to their ``kle_nummer`` order, preserving duplicates-free order."""
    ranking: list[str] = []
    seen: set[str] = set()
    for row in rows:
        kle_nummer = str(row["kle_nummer"])
        if kle_nummer in seen:
            continue
        seen.add(kle_nummer)
        ranking.append(kle_nummer)
    return ranking


def best_distance(per_query: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Merge per-query-chunk distance maps by BEST (minimum) distance per Emne.

    This is the aggregation ticket 0003 specifies: an Emne is as relevant as the
    single document chunk that matches it best, not as its average match.
    """
    merged: dict[str, float] = {}
    for distances in per_query:
        for kle_nummer, distance in distances.items():
            current = merged.get(kle_nummer)
            if current is None or float(distance) < current:
                merged[kle_nummer] = float(distance)
    return merged


def match_terms(
    chunk_text: str,
    emne_text: str | None,
    query_terms: Iterable[str] = (),
    limit: int = MAX_KEYWORD_TERMS,
) -> list[str]:
    """Terms to centre an evidence snippet on: words the chunk shares with the Emne.

    For a long document the query terms alone are a poor anchor (the first words
    of a report are usually boilerplate), so the chunk's own words that also
    occur in the matched Emne text are used. Empty list = no anchor, and the
    snippet then just takes the head of the chunk.
    """
    emne_lower = (emne_text or "").lower()
    if not emne_lower:
        return []

    candidates: list[str] = []
    seen: set[str] = set()
    for term in query_terms:
        if term and term not in seen:
            seen.add(term)
            candidates.append(term)
    for raw in (chunk_text or "").split():
        term = raw.strip(".,;:!?()[]{}\"'«»/\\-–—").lower()
        if len(term) < MIN_KEYWORD_LENGTH or term in seen:
            continue
        if term not in emne_lower:
            continue
        seen.add(term)
        candidates.append(term)
        if len(candidates) >= limit:
            break
    return [term for term in candidates if term in emne_lower][:limit]


def snippet(
    text: str | None,
    terms: Iterable[str] | None = None,
    max_chars: int = MATCHED_TEXT_CHARS,
) -> str:
    """Collapse whitespace and cut ``text`` to a readable evidence snippet.

    When ``terms`` (the query's keyword terms) are given and occur in the text,
    the window is centred on the first hit instead of taking the first 400
    characters. That matters for long documents: a 750-word chunk whose match is
    on the last sentence would otherwise show the user nothing relevant.
    """
    if not text:
        return ""
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_chars:
        return collapsed

    lowered = collapsed.lower()
    hits = [
        lowered.find(term.lower())
        for term in (terms or [])
        if term and len(term) >= MIN_KEYWORD_LENGTH and lowered.find(term.lower()) >= 0
    ]
    if hits:
        start = max(0, min(hits) - max_chars // 4)
        start = min(start, len(collapsed) - max_chars)
        window = collapsed[start : start + max_chars].strip()
        return ("..." if start else "") + window + "..."

    return collapsed[:max_chars].rstrip() + "..."


def _as_json(value: Any, default: Any) -> Any:
    """Return a jsonb column value, decoding the text form if psycopg gave one."""
    if value is None:
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value


def row_to_emne(row: Sequence[Any]) -> dict[str, Any]:
    """Map one ``EMNE_COLUMNS`` tuple onto a dict with decoded jsonb columns.

    The search SQL appends a distance/keyword_score column to ``EMNE_COLUMNS``;
    only the leading ``len(EMNE_COLUMNS)`` values belong to the Emne, so extra
    trailing columns are ignored and the caller reads them off ``row[-1]``.
    """
    (
        kle_nummer,
        hovedgruppe_nr,
        hovedgruppe_titel,
        gruppe_nr,
        gruppe_titel,
        emne_titel,
        vejledning,
        handlingsfacetter,
        stikord,
        retskildereferencer,
        udgaar,
        embedded_text,
    ) = row[: len(EMNE_COLUMNS)]
    return {
        "kle_nummer": kle_nummer,
        "hovedgruppe_nr": hovedgruppe_nr,
        "hovedgruppe_titel": hovedgruppe_titel,
        "gruppe_nr": gruppe_nr,
        "gruppe_titel": gruppe_titel,
        "emne_titel": emne_titel,
        "vejledning": vejledning,
        "handlingsfacetter": _as_json(handlingsfacetter, []),
        "stikord": _as_json(stikord, []),
        "retskildereferencer": _as_json(retskildereferencer, []),
        "udgaar": bool(udgaar),
        "embedded_text": embedded_text or "",
    }


def build_filters(filters: Mapping[str, Any] | None, prefix: str = "") -> tuple[str, list[Any]]:
    """Translate structured filters into a SQL ``WHERE`` fragment plus params.

    Structured filters are HARD filters (ticket 0004): they narrow the candidate
    set before ranking, they are never soft boosts. ``udgaar`` is not accepted
    here on purpose — it is a flag on the result, not a search filter.

    ``prefix`` lets the same fragment be reused inside the aliased keyword
    subquery (``t.``).
    """
    if not filters:
        return "", []

    table = f"{prefix}." if prefix and not prefix.endswith(".") else prefix
    clauses: list[str] = []
    params: list[Any] = []

    kle_prefix = filters.get("kle_prefix")
    if kle_prefix:
        clauses.append(f"{table}kle_nummer LIKE %s")
        params.append(f"{str(kle_prefix).rstrip('%')}%")

    kle_nummer = filters.get("kle_nummer")
    if kle_nummer:
        clauses.append(f"{table}kle_nummer = %s")
        params.append(str(kle_nummer))

    hovedgruppe_nr = filters.get("hovedgruppe_nr")
    if hovedgruppe_nr:
        clauses.append(f"{table}hovedgruppe_nr = %s")
        params.append(str(hovedgruppe_nr))

    gruppe_nr = filters.get("gruppe_nr")
    if gruppe_nr:
        clauses.append(f"{table}gruppe_nr = %s")
        params.append(str(gruppe_nr))

    if not clauses:
        return "", []
    return "WHERE " + " AND ".join(clauses), params


# ---------------------------------------------------------------------------
# Embedding (always local, ADR-0008; one batched /api/embed call)
# ---------------------------------------------------------------------------


def embed_query_chunks(
    texts: list[str],
    *,
    client: Any = None,
    ollama_host: str | None = None,
    model: str | None = None,
    log=lambda _message: None,
) -> list[list[float]]:
    """Embed every query chunk in one batched call, reusing the ingestion embedder.

    ``client`` is injectable all the way down to ``ingest_kle.embed_texts``, which
    is how the API tests run without Ollama.
    """
    if not texts:
        return []
    return ingest_kle.embed_texts(
        texts,
        ollama_host=ollama_host or os.getenv("OLLAMA_HOST", DEFAULT_OLLAMA_HOST),
        model=model or os.getenv("EMBED_MODEL", DEFAULT_EMBED_MODEL),
        log=log,
        client=client,
    )


def vector_literal(values: Sequence[float]) -> str:
    """Render a vector as a pgvector text literal (``[0.1,0.2]``)."""
    return ingest_kle.vector_literal(list(values))


# ---------------------------------------------------------------------------
# SQL access (thin: one query each, no ranking logic)
# ---------------------------------------------------------------------------

VECTOR_SEARCH_SQL = f"""
SELECT {COLUMNS_SQL}, embedding <-> %s::vector AS distance
FROM emne_chunks
{{where}}
ORDER BY distance
LIMIT %s
""".strip()

# Keyword ranking: match ANY query term across titel/embedded text/stikord and
# order by the NUMBER of matched terms. The nested SELECT keeps ``keyword_score``
# usable in ORDER BY without a window function (Postgres has no HAVING without
# GROUP BY, and this is simpler to read than a lateral join).
# NOTE: ``%%`` is a literal ``%`` for psycopg's pyformat parameter style — it
# reaches Postgres as the ILIKE wildcard.
KEYWORD_SEARCH_SQL = f"""
SELECT * FROM (
    SELECT {COLUMNS_SQL},
           (
               SELECT count(*)
               FROM unnest(%s::text[]) AS terms(term)
               WHERE (
                   t.emne_titel || ' ' || coalesce(t.embedded_text, '')
                   || ' ' || coalesce(t.stikord::text, '')
               ) ILIKE '%%' || term || '%%'
           ) AS keyword_score
    FROM emne_chunks t
    {{where}}
) matches
WHERE keyword_score > 0
ORDER BY keyword_score DESC, kle_nummer
LIMIT %s
""".strip()

DISTANCE_SQL = f"""
SELECT {COLUMNS_SQL}, embedding <-> %s::vector AS distance
FROM emne_chunks
WHERE kle_nummer = ANY(%s)
{{where}}
""".strip()

HIERARCHY_SQL = """
SELECT hovedgruppe_nr, hovedgruppe_titel, gruppe_nr, gruppe_titel,
       kle_nummer, emne_titel, udgaar
FROM emne_chunks
ORDER BY kle_nummer
""".strip()

EMNE_BY_NR_SQL = f"SELECT {COLUMNS_SQL} FROM emne_chunks WHERE kle_nummer = %s"


def _fetch_all(conn: Any, sql: str, params: Sequence[Any]) -> list[tuple]:
    """Run a SELECT on ``conn`` and return plain tuples."""
    with conn.cursor() as cur:
        cur.execute(sql, list(params))
        return cur.fetchall()


def vector_search(
    conn: Any,
    embedding: Sequence[float],
    filters: Mapping[str, Any] | None = None,
    limit: int = VECTOR_CANDIDATES,
) -> list[dict[str, Any]]:
    """Semantic search: ``ORDER BY embedding <-> query LIMIT k`` (the raw distance)."""
    where, params = build_filters(filters)
    rows = _fetch_all(
        conn,
        VECTOR_SEARCH_SQL.format(where=where),
        [vector_literal(embedding), *params, limit],
    )
    results: list[dict[str, Any]] = []
    for row in rows:
        emne = row_to_emne(row)
        emne["distance"] = float(row[-1])
        results.append(emne)
    return results


def keyword_search(
    conn: Any,
    query_text: str,
    filters: Mapping[str, Any] | None = None,
    limit: int = KEYWORD_CANDIDATES,
) -> list[dict[str, Any]]:
    """Lexical search: ILIKE over titel/embedded text/stikord, scored by matches."""
    terms = keyword_terms(query_text)
    if not terms:
        return []
    pattern = [f"%{term}%" for term in terms]
    where, params = build_filters(filters, prefix="t")
    rows = _fetch_all(
        conn,
        KEYWORD_SEARCH_SQL.format(where=where),
        [pattern, *params, limit],
    )
    results: list[dict[str, Any]] = []
    for row in rows:
        emne = row_to_emne(row)
        emne["keyword_score"] = int(row[-1])
        results.append(emne)
    return results


def resolve_distances(
    conn: Any,
    embeddings: Sequence[Sequence[float]],
    kle_nummers: Sequence[str],
    filters: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Distances for a specific Emne set, aggregated by best match over all chunks.

    Needed for Emner that only the keyword ranking found: ``relevans`` must still
    be a vector distance (ADR-0007), so it is measured rather than invented.
    """
    if not kle_nummers or not embeddings:
        return {}
    numbers = [str(nr) for nr in kle_nummers]
    where, params = build_filters(filters)
    resolved: dict[str, dict[str, Any]] = {}
    for embedding in embeddings:
        rows = _fetch_all(
            conn, DISTANCE_SQL.format(where=where), [vector_literal(embedding), numbers, *params]
        )
        for row in rows:
            emne = row_to_emne(row)
            distance = float(row[-1])
            current = resolved.get(emne["kle_nummer"])
            if current is None or distance < current["distance"]:
                emne["distance"] = distance
                resolved[emne["kle_nummer"]] = emne
    return resolved


def fetch_emne(conn: Any, kle_nummer: str) -> dict[str, Any] | None:
    """One Emne row by number, or ``None`` (the caller turns that into a 404)."""
    rows = _fetch_all(conn, EMNE_BY_NR_SQL, [str(kle_nummer)])
    if not rows:
        return None
    return row_to_emne(rows[0])


def hierarchy_rows(conn: Any) -> list[tuple]:
    """All rows needed for the browse tree (no embeddings/vejledning; lean payload)."""
    return _fetch_all(conn, HIERARCHY_SQL, [])


def build_hierarchy(rows: Iterable[Sequence[Any]]) -> dict[str, Any]:
    """Fold flat rows into the Hovedgruppe -> Gruppe -> Emne browse tree (ADR-0005).

    Each level carries ONLY ``nr``, ``titel`` and (on emner) ``udgaar`` — the
    browse view must stay cheap to transfer, and details come from
    ``GET /api/emner/{nr}``. Empty/unknown ancestors are tolerated because the
    source XML can carry emner with a missing number.
    """
    tree: dict[str, Any] = {"hovedgrupper": []}
    hovedgrupper: dict[str, dict[str, Any]] = {}
    grupper: dict[tuple[str, str], dict[str, Any]] = {}

    for row in rows:
        (
            hovedgruppe_nr,
            hovedgruppe_titel,
            gruppe_nr,
            gruppe_titel,
            kle_nummer,
            emne_titel,
            udgaar,
        ) = row

        hg_key = str(hovedgruppe_nr or "")
        hovedgruppe = hovedgrupper.get(hg_key)
        if hovedgruppe is None:
            hovedgruppe = {
                "nr": hg_key,
                "titel": hovedgruppe_titel or "",
                "grupper": [],
            }
            hovedgrupper[hg_key] = hovedgruppe
            tree["hovedgrupper"].append(hovedgruppe)

        gruppe_key = (hg_key, str(gruppe_nr or ""))
        gruppe = grupper.get(gruppe_key)
        if gruppe is None:
            gruppe = {"nr": gruppe_key[1], "titel": gruppe_titel or "", "emner": []}
            grupper[gruppe_key] = gruppe
            hovedgruppe["grupper"].append(gruppe)

        gruppe["emner"].append(
            {"nr": str(kle_nummer), "titel": emne_titel or "", "udgaar": bool(udgaar)}
        )

    return tree


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def hybrid_search(
    conn: Any,
    query_text: str,
    *,
    limit: int = DEFAULT_LIMIT,
    filters: Mapping[str, Any] | None = None,
    client: Any = None,
    embedder=None,
    exclude_udgaar: bool = False,
) -> list[dict[str, Any]]:
    """Hybrid vector + keyword search with RRF fusion (the only read path).

    Returns Emne dicts enriched with:
        ``relevans``            best vector distance across all query chunks
                                (LOWER = more relevant; always a distance)
        ``matched_text``        snippet of the query chunk that matched best
        ``matched_chunk_index`` index of that chunk (0 for short queries)

    ``embedder`` is a test seam: ``embedder(list_of_texts) -> list[vector]``.
    It defaults to one batched Ollama call via :func:`embed_query_chunks`.

    ``exclude_udgaar`` drops udgåede emner from the fused pool BEFORE the
    ``limit`` cut, so the caller still gets ``limit`` ACTIVE emner (ticket 0015:
    the suggestion list must never contain them). Default ``False`` keeps the
    browse behaviour: ``/api/search`` and ``/api/hierarchy`` show udgåede emner
    flagged (ADR-0005 / Q9).
    """
    chunks = chunk_text(query_text)
    if not chunks:
        return []

    embeddings = embedder(chunks) if embedder else embed_query_chunks(chunks, client=client)
    if len(embeddings) != len(chunks):
        raise RuntimeError(f"{len(embeddings)} embeddings for {len(chunks)} query chunks")

    # --- vector ranking, distances aggregated by best match per Emne ---
    best_by_query: list[dict[str, float]] = []
    vector_rows: dict[str, dict[str, Any]] = {}
    for embedding in embeddings:
        rows = vector_search(conn, embedding, filters, VECTOR_CANDIDATES)
        for row in rows:
            vector_rows.setdefault(row["kle_nummer"], row)
        best_by_query.append({row["kle_nummer"]: row["distance"] for row in rows})

    distances = best_distance(best_by_query)
    vector_ranking = sorted(distances, key=lambda nr: (distances[nr], nr))

    # --- keyword ranking (whole document text; first terms carry the signal) ---
    keyword_rows = keyword_search(conn, query_text, filters, KEYWORD_CANDIDATES)
    keyword_ranking = ranking_of(keyword_rows)
    for row in keyword_rows:
        vector_rows.setdefault(row["kle_nummer"], row)

    # --- fuse (structured filters already applied inside the SQL above) ---
    fused = fuse_rankings(vector_ranking, keyword_ranking)
    if exclude_udgaar:
        # Ticket 0015: drop the flagged emner from the fused pool *before* the
        # cut, so the caller still receives `limit` active emner. Both candidate
        # rankings are already VECTOR_CANDIDATES/KEYWORD_CANDIDATES (50) wide —
        # a 10x headroom over the 5-item suggestion cut — so this is one
        # over-fetch, no second query.
        udgaar_numbers = {nr for nr, row in vector_rows.items() if row.get("udgaar")}
        fused = [nr for nr in fused if nr not in udgaar_numbers]
    fused = fused[:limit]
    if not fused:
        return []

    # Keyword-only candidates have no distance yet: measure it, never invent it.
    missing = [nr for nr in fused if nr not in distances]
    if missing:
        for nr, row in resolve_distances(conn, embeddings, missing, filters).items():
            vector_rows.setdefault(nr, row)
            distances[nr] = row["distance"]

    # --- presentation order follows the measured distance ---
    # Fusion decides WHICH emner make the cut; the measured distance (the value
    # the UI labels "relevans") orders them, so the list can never contradict
    # its own relevans bars. The RRF order is a working approach, not a hard
    # rule (ticket 0004 caveat).
    ordered = sorted(
        (nr for nr in fused if nr in distances),
        key=lambda nr: (distances[nr], nr),
    )

    # --- which query chunk matched each Emne best (evidence) ---
    best_chunk: dict[str, tuple[float, int]] = {}
    for index, per_query in enumerate(best_by_query):
        for nr, distance in per_query.items():
            current = best_chunk.get(nr)
            if current is None or distance < current[0]:
                best_chunk[nr] = (distance, index)

    terms = keyword_terms(query_text)

    results: list[dict[str, Any]] = []
    for nr in ordered:
        row = vector_rows.get(nr)
        if row is None:  # pragma: no cover - fused sets come from these rows
            continue
        emne = dict(row)
        emne.pop("distance", None)
        emne.pop("keyword_score", None)
        # A fused Emne must carry a measured distance; if the resolution query
        # could not measure one, the row is dropped rather than given a fake score.
        relevans = distances.get(nr)
        if relevans is None:
            continue
        chunk_index = best_chunk.get(nr, (relevans, 0))[1]
        emne["relevans"] = float(relevans)
        emne["matched_chunk_index"] = int(chunk_index)
        matched_chunk = chunks[chunk_index] if chunks else query_text
        emne["matched_text"] = snippet(
            matched_chunk,
            match_terms(matched_chunk, emne.get("embedded_text"), terms),
        )
        results.append(emne)
    return results


def suggestion_from_emne(
    emne: Mapping[str, Any],
    *,
    handlingsfacet: str | None = None,
    begrundelse: str | None = None,
) -> dict[str, Any]:
    """Shape one retrieval hit into the /api/suggest suggestion object.

    ``relevans`` is copied from the retrieval distance and is never recomputed
    from anything the LLM said (ADR-0007). In ``off`` mode ``begrundelse`` is
    ``None`` and the UI omits the reasoning block (ADR-0006).
    """
    return {
        "kle_nummer": emne.get("kle_nummer"),
        "emne_titel": emne.get("emne_titel"),
        "hovedgruppe_nr": emne.get("hovedgruppe_nr"),
        "hovedgruppe_titel": emne.get("hovedgruppe_titel"),
        "gruppe_nr": emne.get("gruppe_nr"),
        "gruppe_titel": emne.get("gruppe_titel"),
        "relevans": emne.get("relevans"),
        "handlingsfacet": handlingsfacet,
        "begrundelse": begrundelse,
        "udgaar": bool(emne.get("udgaar")),
        "evidence": {
            "vejledning": emne.get("vejledning"),
            "stikord": emne.get("stikord") or [],
            "handlingsfacetter": emne.get("handlingsfacetter") or [],
            "retskildereferencer": emne.get("retskildereferencer") or [],
            "matched_text": emne.get("matched_text") or "",
        },
    }
