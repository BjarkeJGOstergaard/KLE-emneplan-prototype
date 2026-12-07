#!/bin/sh
# Container entrypoint: first-startup ingestion gate, then the API server.
set -e

# TODO(Work Package: ingestion gate) — ADR-0002.
# Before starting the API, check whether processed KLE data already exists
# (row count of kle_chunks in the pgvector DB). If not, run the ingestion:
#   1. fetch /resources/kle/emneplan + /resources/kle/handlingsfacetter (XML)
#   2. parse, chunk one-chunk-per-Emne with ancestor path + metadata (ADR-0005)
#   3. embed with bge-m3 via ollama (ADR-0008)
#   4. store in pgvector (1024 dims)
# Idempotent and resumable; on failure the API must still start so /api/health
# can report ingestion state. Refresh = delete the db-data volume + restart,
# or POST /api/reindex.

exec uvicorn main:app --host 0.0.0.0 --port 8000
