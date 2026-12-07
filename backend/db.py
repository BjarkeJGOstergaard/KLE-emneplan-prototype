"""Database schema and connection helper (ADR-0005 one-table storage, ADR-0008 1024 dims).

Deliberately small: no ORM, no migrations. The schema is a handful of
``CREATE ... IF NOT EXISTS`` statements applied at startup, and every query in
the prototype is hand-written SQL against ``emne_chunks``.

Storage model (ADR-0005 `Storage` note): one row per Emne, one embedding per
row, hierarchy derivable from ``kle_nummer``. ``ingestion_meta`` is the tiny
key/value side table the startup gate and ``GET /api/health`` read.

``psycopg`` is imported lazily inside :func:`connect` so modules that only need
the DDL or the helpers (tests, ``main.py`` on a machine without psycopg) import
cleanly.
"""

from __future__ import annotations

import os
from typing import Any

# Fixed by ADR-0008: bge-m3 via Ollama. Changing this requires re-ingestion.
EMBEDDING_DIM = 1024

# Compose sets DATABASE_URL; the default keeps `python -m uvicorn main:app`
# usable on a dev machine with the db port published on localhost.
DEFAULT_DATABASE_URL = "postgresql://kle:kle@localhost:5432/kle"

CREATE_EXTENSION_SQL = "CREATE EXTENSION IF NOT EXISTS vector"

# One row per Emne. Names (not just numbers) are stored so retrieval and the
# browse view never need a second table; the vector is the embedded text of
# ADR-0005 (hierarchy names + vejledning + facet titles + stikord).
CREATE_CHUNKS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS emne_chunks (
    kle_nummer text PRIMARY KEY,
    hovedgruppe_nr text,
    hovedgruppe_titel text,
    gruppe_nr text,
    gruppe_titel text,
    emne_titel text,
    vejledning text,
    handlingsfacetter jsonb,
    stikord jsonb,
    retskildereferencer jsonb,
    udgaar boolean NOT NULL DEFAULT false,
    embedded_text text,
    embedding vector(1024)
)
""".strip()

# Key/value side table: ingestion status ("pending" / "running" / "done" /
# "failed"), emne + udgaar counts, udgivelsesdato, timestamps, last error.
CREATE_META_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS ingestion_meta (
    key text PRIMARY KEY,
    value text NOT NULL
)
""".strip()

# Applied in order at startup; idempotent so a restart is always safe.
SCHEMA_STATEMENTS: tuple[str, ...] = (
    CREATE_EXTENSION_SQL,
    CREATE_CHUNKS_TABLE_SQL,
    CREATE_META_TABLE_SQL,
)

# Ingestion lifecycle values used by the entrypoint gate and /api/health.
STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"


def database_url() -> str:
    """Return the configured Postgres DSN (``DATABASE_URL`` or the local default)."""
    return os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL


def connect(database_url_override: str | None = None, connect_timeout: int = 10) -> Any:
    """Open a psycopg 3 connection.

    ``connect_timeout`` keeps /api/health fast when the database is down instead
    of hanging on the TCP layer.
    """
    import psycopg  # imported here so importing db does not require psycopg

    dsn = database_url_override or database_url()
    return psycopg.connect(dsn, connect_timeout=connect_timeout)


def ensure_schema(conn: Any) -> None:
    """Create the extension, tables (and therefore the pgvector type) if missing."""
    with conn.cursor() as cur:
        for statement in SCHEMA_STATEMENTS:
            cur.execute(statement)
    conn.commit()


def read_meta(conn: Any) -> dict[str, str]:
    """Return the whole ``ingestion_meta`` table as a dict (empty if never ingested)."""
    with conn.cursor() as cur:
        cur.execute("SELECT key, value FROM ingestion_meta")
        rows = cur.fetchall()
    return {str(key): str(value) for key, value in rows}


def write_meta(conn: Any, values: dict[str, Any]) -> None:
    """Upsert meta keys and commit immediately.

    Committed per call on purpose: the ingestion status must survive a crash
    mid-pipeline, which is what makes /api/health able to report progress.
    """
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO ingestion_meta (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            [(key, "" if value is None else str(value)) for key, value in values.items()],
        )
    conn.commit()


def ingestion_status(conn: Any) -> str:
    """Return the current ingestion status, defaulting to ``pending``."""
    with conn.cursor() as cur:
        cur.execute("SELECT value FROM ingestion_meta WHERE key = 'status'")
        row = cur.fetchone()
    return str(row[0]) if row else STATUS_PENDING
