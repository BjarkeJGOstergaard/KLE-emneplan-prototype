#!/bin/sh
# Container entrypoint: first-startup ingestion gate, then the API server (ADR-0002).
#
# Sequence:
#   1. wait for Postgres (compose waits for the healthcheck too; this covers restarts)
#   2. run the ingestion — it is a no-op when ingestion_meta.status is already 'done',
#      and it re-runs after a failed attempt (status 'failed')
#   3. ensure the Ollama models — the embedding model unconditionally (queries
#      always embed) and the chat model when LLM_PROVIDER=ollama (non-fatal)
#   4. exec the API
#
# The ingestion is deliberately BLOCKING: a first `docker compose up` stays in
# "starting" for a long while (bge-m3 model pull ~1.2 GB + 7.5 MB XML fetch +
# ~2.4k bge-m3 embeddings on CPU) before uvicorn listens on :8000. Subsequent
# starts reuse the db volume and the model store; step 3 is then just a cheap
# tags check (no download). Refresh = delete the db-data volume and restart, or
# `docker compose exec backend python scripts/ingest_kle.py --force`.
#
# Ingestion failures do NOT stop the container: /api/health reports
# {"status": "degraded", "ingestion": "failed"} and the gate stays pollable.
set -e

echo "[entrypoint] waiting for database..."
python scripts/wait_for_db.py || echo "[entrypoint] database not ready — starting API anyway (health will report degraded)"

echo "[entrypoint] ingestion gate..."
python scripts/ingest_kle.py || echo "[entrypoint] ingestion failed — starting API anyway (health will report the error); retry with: python scripts/ingest_kle.py --force"

# The embedding model is needed in EVERY mode (queries always embed), so it is
# ensured unconditionally; the chat model is additionally ensured only in
# `ollama` mode (silent no-op otherwise). Both are non-fatal: a failed pull must
# NOT stop the container — /api/health reports degraded with an
# embed_model_status reason and queries fail visibly until the model is back
# (ADR-0007/0009).
python scripts/ensure_models.py || echo "[entrypoint] model pull failed — /api/health will report degraded; queries may fail until the model is available"

echo "[entrypoint] starting uvicorn"
exec uvicorn main:app --host 0.0.0.0 --port 8000
