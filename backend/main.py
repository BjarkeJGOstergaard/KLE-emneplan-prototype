"""KLE prototype API.

This work package covers the health endpoint only; the ingestion pipeline lives
in ``scripts/ingest_kle.py`` and the schema in ``db.py``. The remaining
endpoints (suggest, hierarchy, emner, search, reindex) arrive in later packages;
the decided surface is documented in AGENTS.md.
"""

import os

from fastapi import FastAPI

import db

app = FastAPI(title="KLE prototype API", version="0.1.0")


def _as_int(value: str | None) -> int:
    """Parse a meta value to int, tolerating empty/garbage (never 500 a gate)."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


@app.get("/api/health")
def health() -> dict:
    """Startup gate: ingestion status, counts, active modes (ADR-0002, ADR-0007).

    Always HTTP 200 so the frontend/gate can poll it. A database that is not up
    yet is normal during first startup, so connection errors degrade the payload
    instead of raising:
        {"status": "degraded", "ingestion": "unknown", "error": "..."}

    Env is read per request so a restarted container (or a test) sees the
    current LLM_PROVIDER without re-importing the module.
    """
    payload: dict = {
        "status": "ok",
        "ingestion": "unknown",
        "counts": {},
        "llm_provider": os.getenv("LLM_PROVIDER", "off"),
        "embed_model": os.getenv("EMBED_MODEL", "bge-m3"),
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
    if ingestion == db.STATUS_FAILED:
        payload["status"] = "degraded"
        payload["error"] = meta.get("error", "")

    return payload
