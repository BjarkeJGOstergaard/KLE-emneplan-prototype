# KLE-emneplan prototype

Micro-webapp that helps municipal employees find the correct KLE number for a case or document.

**Status: skeleton** — repository structure only (Work Package 1). No ingestion, retrieval, or
suggestion logic yet; the API serves a health endpoint and the frontend a placeholder page.

## Run

```bash
cp .env.example .env   # optional — a key is only needed for cloud-LLM mode (LLM_PROVIDER=openai);
                       # the default (off) runs fully local and key-free
docker compose up      # frontend :8080, backend :8000, postgres :5432, ollama :11434
```

First startup runs ingestion (fetch → parse → embed → store) and pulls the local embedding model;
it is slow on purpose. Subsequent starts reuse the volume.

Endpoints: open the app at <http://localhost:8080>, check <http://localhost:8000/api/health>.

Refresh the KLE data: delete the `db-data` volume and restart, or call `POST /api/reindex`.

## Layout

```
frontend/        Vue 3 + Vite SPA (served on :8080)
backend/         FastAPI app
  main.py        endpoints
  entrypoint.sh  first-startup ingestion gate
documents/       case text and recorded reference findings (read-only source material)
docs/adr/        architecture decision records
docs/tickets/    deferred decisions that must not be forgotten
```

Architecture decisions live in `docs/adr/` (ADR-0001…0008); domain vocabulary in `GLOSSARY.md`.
