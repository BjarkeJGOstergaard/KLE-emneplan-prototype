"""KLE prototype API — skeleton.

Only the health endpoint exists in this work package. The remaining endpoints
(suggest, hierarchy, emner, search, reindex) arrive in later packages; the
decided surface is documented in AGENTS.md.
"""

import os

from fastapi import FastAPI

app = FastAPI(title="KLE prototype API", version="0.1.0")


@app.get("/api/health")
def health() -> dict:
    """Startup gate: ingestion status, counts, active provider mode (ADR-0007).

    Env is read per request so a restarted container (or a test) sees the
    current LLM_PROVIDER without re-importing the module.
    """
    return {
        "status": "ok",
        "ingestion": "not_started",
        "counts": {},
        "llm_provider": os.getenv("LLM_PROVIDER", "off"),
    }
