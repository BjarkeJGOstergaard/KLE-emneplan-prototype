#!/bin/sh
# Container entrypoint: first-startup ingestion gate, then the API server (ADR-0002).
#
# Sequence:
#   1. wait for Postgres (compose waits for the healthcheck too; this covers restarts)
#   2. run the ingestion — it is a no-op when ingestion_meta.status is already 'done',
#      and it re-runs after a failed attempt (status 'failed')
#   3. ensure the Ollama chat model when LLM_PROVIDER=ollama (non-fatal, silent
#      in every other mode)
#   4. exec the API
#
# The ingestion is deliberately BLOCKING: a first `docker compose up` stays in
# "starting" for a long while (bge-m3 model pull ~1.2 GB + 7.5 MB XML fetch +
# ~2.4k bge-m3 embeddings on CPU) before uvicorn listens on :8000. Subsequent
# starts reuse the db volume and the model store and skip to step 4. Refresh =
# delete the db-data volume and restart, or
# `docker compose exec backend python scripts/ingest_kle.py --force`.
#
# Ingestion failures do NOT stop the container: /api/health reports
# {"status": "degraded", "ingestion": "failed"} and the gate stays pollable.
set -e

echo "[entrypoint] waiting for database..."
python scripts/wait_for_db.py || echo "[entrypoint] database not ready — starting API anyway (health will report degraded)"

echo "[entrypoint] ingestion gate..."
python scripts/ingest_kle.py || echo "[entrypoint] ingestion failed — starting API anyway (health will report the error); retry with: python scripts/ingest_kle.py --force"

# The chat model is only needed in `ollama` mode; the script is silent and does
# nothing for `off` (default) and `openai`, so this line adds no log noise to a
# normal start. A failure must NOT stop the container: suggest calls degrade to
# the un-annotated retrieval list with a visible notice (ADR-0009).
python scripts/ensure_chat_model.py || echo "[entrypoint] chat model unavailable — LLM calls will degrade to the un-annotated list with a visible notice"

echo "[entrypoint] starting uvicorn"
exec uvicorn main:app --host 0.0.0.0 --port 8000
