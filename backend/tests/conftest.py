"""Test doubles for the API-level tests (ticket 0001, option b).

Two substitutions make the whole HTTP surface testable **offline**:

* **fake embedder** — deterministic, 1024-dim, hash-of-word based. Same shape as
  bge-m3 (``db.EMBEDDING_DIM``) so no dimension assumptions leak into the app.
* **fake store** — replaces the four SQL functions in :mod:`retrieval` with an
  in-memory implementation of the same contract (rows + ``distance``, rows +
  ``keyword_score``). The corpus is built from the real XML fixtures through the
  real ingestion chunker, so row shapes are the production ones.

What this deliberately does NOT cover: the SQL text itself (the pgvector
operators, the ILIKE subquery, the jsonb decoding by psycopg). That path is
integration-tested manually against ``docker compose`` — see README "Kendte
begrænsninger" and the note at the end of ``tests/test_api.py``.
"""

from __future__ import annotations

import re
import zlib
from pathlib import Path

import pytest

import db
import main as main_module
import retrieval
from scripts.ingest_kle import build_chunks, parse_emneplan, parse_handlingsfacetter

FIXTURES = Path(__file__).parent / "fixtures"
WORD_RE = re.compile(r"[0-9a-zA-ZæøåÆØÅ]+", re.UNICODE)


# ---------------------------------------------------------------------------
# Fake embedder
# ---------------------------------------------------------------------------


def fake_embed_text(text: str) -> list[float]:
    """Deterministic word-hash embedding (1024 dims, one increment per word).

    Words that literally occur in both texts land in the same dimension, so
    Euclidean distance behaves like keyword-cosine — enough to rank fixtures
    without a model, and completely reproducible.
    """
    vector = [0.0] * db.EMBEDDING_DIM
    for word in WORD_RE.findall((text or "").lower()):
        vector[zlib.crc32(word.encode("utf-8")) % db.EMBEDDING_DIM] += 1.0
    if not any(vector):
        vector[0] = 1.0
    return vector


def fake_embed_texts(texts: list[str], **kwargs) -> list[list[float]]:
    """Batched fake embedder — the drop-in replacement for ``embed_query_chunks``.

    ``**kwargs`` swallows the ``client``/``ollama_host``/``model`` keyword arguments
    the real function receives, so the patch is transparent to callers.
    """
    return [fake_embed_text(text) for text in texts]


def l2(left: list[float], right: list[float]) -> float:
    return sum((a - b) ** 2 for a, b in zip(left, right)) ** 0.5


# ---------------------------------------------------------------------------
# Corpus built from the ingestion fixtures
# ---------------------------------------------------------------------------


def build_corpus() -> list[dict]:
    """One row dict per Emne, shaped exactly like ``retrieval.row_to_emne`` output."""
    emner, _ = parse_emneplan((FIXTURES / "emneplan_sample.xml").read_bytes())
    facets = parse_handlingsfacetter(
        (FIXTURES / "handlingsfacetter_sample.xml").read_bytes()
    )
    rows: list[dict] = []
    for chunk in build_chunks(emner, facets):
        rows.append(
            {
                "kle_nummer": chunk.kle_nummer,
                "hovedgruppe_nr": chunk.hovedgruppe_nr,
                "hovedgruppe_titel": chunk.hovedgruppe_titel,
                "gruppe_nr": chunk.gruppe_nr,
                "gruppe_titel": chunk.gruppe_titel,
                "emne_titel": chunk.emne_titel,
                "vejledning": chunk.vejledning,
                "handlingsfacetter": [
                    {"nr": facet.nr, "titel": facet.titel}
                    for facet in chunk.handlingsfacetter
                ],
                "stikord": list(chunk.stikord),
                "retskildereferencer": [
                    {"titel": ref.titel, "paragraf": ref.paragraf}
                    for ref in chunk.retskildereferencer
                ],
                "udgaar": chunk.udgaar,
                "embedded_text": chunk.embedded_text,
            }
        )
    return rows


class FakeStore:
    """In-memory stand-in for the four SQL functions in :mod:`retrieval`.

    Implements the same contract, including the structured filters, so the
    orchestration in ``hybrid_search`` (chunk aggregation, RRF, evidence) is
    exercised for real.
    """

    def __init__(self, rows: list[dict]):
        self.rows = [dict(row) for row in rows]
        self.vectors = {row["kle_nummer"]: fake_embed_text(row["embedded_text"]) for row in self.rows}
        self.calls = {"vector": 0, "keyword": 0, "resolve": 0}

    # -- helpers ----------------------------------------------------------
    def _passes(self, row: dict, filters: dict | None) -> bool:
        if not filters:
            return True
        prefix = filters.get("kle_prefix")
        if prefix and not row["kle_nummer"].startswith(str(prefix).rstrip("%")):
            return False
        for key in ("kle_nummer", "hovedgruppe_nr", "gruppe_nr"):
            if filters.get(key) and row[key] != filters[key]:
                return False
        return True

    def _distance(self, embedding: list[float], kle_nummer: str) -> float:
        return l2(list(embedding), self.vectors[kle_nummer])

    # -- retrieval.vector_search -----------------------------------------
    def vector_search(self, conn, embedding, filters=None, limit=retrieval.VECTOR_CANDIDATES):
        self.calls["vector"] += 1
        scored = [
            (self._distance(embedding, row["kle_nummer"]), row)
            for row in self.rows
            if self._passes(row, filters)
        ]
        scored.sort(key=lambda item: (item[0], item[1]["kle_nummer"]))
        return [{**row, "distance": distance} for distance, row in scored[:limit]]

    # -- retrieval.keyword_search ----------------------------------------
    def keyword_search(self, conn, query_text, filters=None, limit=retrieval.KEYWORD_CANDIDATES):
        self.calls["keyword"] += 1
        terms = retrieval.keyword_terms(query_text)
        if not terms:
            return []
        scored = []
        for row in self.rows:
            if not self._passes(row, filters):
                continue
            haystack = " ".join(
                [
                    row["emne_titel"] or "",
                    row["embedded_text"] or "",
                    " ".join(row["stikord"] or []),
                ]
            ).lower()
            score = sum(1 for term in terms if term in haystack)
            if score:
                scored.append((score, row))
        scored.sort(key=lambda item: (-item[0], item[1]["kle_nummer"]))
        return [{**row, "keyword_score": score} for score, row in scored[:limit]]

    # -- retrieval.resolve_distances -------------------------------------
    def resolve_distances(self, conn, embeddings, kle_nummers, filters=None):
        self.calls["resolve"] += 1
        resolved: dict[str, dict] = {}
        wanted = {str(nr) for nr in kle_nummers}
        for row in self.rows:
            if row["kle_nummer"] not in wanted or not self._passes(row, filters):
                continue
            distance = min(self._distance(embedding, row["kle_nummer"]) for embedding in embeddings)
            resolved[row["kle_nummer"]] = {**row, "distance": distance}
        return resolved

    # -- retrieval.hierarchy_rows / fetch_emne ---------------------------
    def hierarchy_rows(self, conn):
        return [
            (
                row["hovedgruppe_nr"],
                row["hovedgruppe_titel"],
                row["gruppe_nr"],
                row["gruppe_titel"],
                row["kle_nummer"],
                row["emne_titel"],
                row["udgaar"],
            )
            for row in sorted(self.rows, key=lambda item: item["kle_nummer"])
        ]

    def fetch_emne(self, conn, kle_nummer):
        for row in self.rows:
            if row["kle_nummer"] == str(kle_nummer):
                return dict(row)
        return None


class FakeConn:
    """Connection shaped object; the SQL functions are replaced, so it is inert."""

    def __init__(self, meta: dict[str, str] | None = None):
        self.meta = meta if meta is not None else default_meta()
        self.closed = False

    def close(self):
        self.closed = True


def default_meta() -> dict[str, str]:
    return {
        "status": db.STATUS_DONE,
        "emner": "4",
        "udgaar": "1",
        "udgivelsesdato": "2026-11-01",
        "embedded": "4",
        "finished_at": "2026-12-07T10:00:00+00:00",
        "error": "",
    }


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def corpus() -> list[dict]:
    return build_corpus()


@pytest.fixture
def store(corpus) -> FakeStore:
    return FakeStore(corpus)


@pytest.fixture
def fake_retrieval(monkeypatch, store) -> FakeStore:
    """Swap the SQL layer of :mod:`retrieval` for the in-memory store."""
    monkeypatch.setattr(retrieval, "vector_search", store.vector_search)
    monkeypatch.setattr(retrieval, "keyword_search", store.keyword_search)
    monkeypatch.setattr(retrieval, "resolve_distances", store.resolve_distances)
    monkeypatch.setattr(retrieval, "hierarchy_rows", store.hierarchy_rows)
    monkeypatch.setattr(retrieval, "fetch_emne", store.fetch_emne)
    monkeypatch.setattr(retrieval, "embed_query_chunks", fake_embed_texts)
    return store


@pytest.fixture
def fake_db(monkeypatch) -> FakeConn:
    """Replace the database with an inert connection plus a fixed meta table."""
    conn = FakeConn()
    monkeypatch.setattr(db, "connect", lambda *args, **kwargs: conn)
    monkeypatch.setattr(db, "read_meta", lambda connection: dict(connection.meta))
    monkeypatch.setattr(db, "ingestion_status", lambda connection: connection.meta.get("status"))
    return conn


@pytest.fixture
def env_off(monkeypatch) -> None:
    """AI-off mode, the default and the mode the API tests pin (ticket 0001)."""
    monkeypatch.setenv("LLM_PROVIDER", "off")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


@pytest.fixture
def embed_model_ok(monkeypatch) -> None:
    """Stub the health embed-model check: Ollama has the model (offline tests)."""
    monkeypatch.setattr(main_module, "embed_model_available", lambda **kwargs: (True, ""))


@pytest.fixture
def client(fake_retrieval, fake_db, env_off, embed_model_ok):
    """FastAPI TestClient wired to the fakes — no Postgres, no Ollama, no key."""
    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as test_client:
        yield test_client
