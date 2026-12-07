# AGENTS.md

Guide for coding agents working in this repo.

## What this project is

Prototype micro-webapp for the **KLE case** (Odense Kommune, job assignment): help municipal employees find the correct KLE number (Kommunernes fælles journalplan) for a case or document. Two features:

1. **Suggest**: user uploads a document → ranked KLE suggestions with confidence, LLM reasoning, and expandable evidence chunks.
2. **Browse/Search**: user knows the case type → navigate the KLE hierarchy (Hovedgruppe → Gruppe → Emne).

Deadline: **Thursday 10 December 2026, 16:00**. Budget was 8 hours — it is a prototype with thoughtful choices, not a finished product.

## Read before doing anything substantial

- `GLOSSARY.md` — Danish domain terms (Emne, Handlingsfacet, Stikord, chunk, RAG). Domain terms in code and UI must match this vocabulary.
- `documents/KLE-case.md` — the original assignment. Source of truth for requirements.
- `docs/adr/` — accepted architecture decisions. Never contradict an ADR silently; if a decision must change, write a new ADR superseding it.

Architecture is decided (ADR-0001…0008): **monorepo, Vue 3 frontend, FastAPI backend, PostgreSQL + pgvector, RAG pipeline with local-only `bge-m3` embeddings (ADR-0008), configurable AI involvement — cloud OpenAI / local Ollama / retrieval-only off (ADR-0007) — runtime ingestion on first startup, transparency-first UI.** Do not reopen these without a new ADR.

## Repo layout

```
frontend/        Vue 3 + Vite SPA (served on :8080)
backend/         FastAPI app
  main.py        endpoints
  entrypoint.sh  first-startup ingestion gate
  scripts/ingest_kle.py
documents/       case text and recorded reference findings (read-only source material)
docs/adr/        architecture decision records
docs/tickets/    deferred decisions that must not be forgotten
```

## Hard rules

- **API keys via env vars only.** Never commit keys; `docker-compose.yml` reads `${OPENAI_API_KEY}` etc. from `.env` (gitignored).
- **Never call `api.kle-online.dk` per request.** It is a public API; data is fetched once at first startup, cached in a Docker volume, and all queries run against local pgvector (ADR-0002). Refresh = delete volume + restart, or `POST /api/reindex`.
- **KLE data is XML**, not JSON — endpoints `/resources/kle/emneplan` and `/resources/kle/handlingsfacetter`. Parse accordingly.
- **No personal data in test documents** — use fictional or public documents only.
- **Transparency is a requirement, not a nice-to-have** (ADR-0006): every suggestion in the UI must show its evidence chunks and relevans; LLM reasoning is shown whenever an LLM mode is enabled. Don't simplify the UI by removing them.

## Chunking model (ADR-0005)

One chunk per **Emne**, containing the full ancestor path plus metadata (`kle_nummer`, hierarchy names, `handlingsfacetter[]`, `stikord[]`, `retskildereferencer[]`, `udgaar` flag). The embedded text is the concatenation of names + vejledning (optional, XHTML flattened) + facet names + stikord — with `[=Emne]` echo-stikord stripped and **no capping** of stikord. Don't flatten per (Emne × Handlingsfacet) — that alternative was rejected. Actual XML field names, counts, and parser gotchas: `documents/kle-xml-findings.md`.

## Retrieval (ADR-0003)

Hybrid: semantic vector search (pgvector `<->` distance) + keyword/structured filters (kle_nummer prefix, stikord). Top-k chunks go to the LLM (when enabled), which returns structured JSON constrained to the retrieved candidates (kle number, handlingsfacet, reasoning). **Relevans is always the retrieval vector distance** — never LLM self-report — shown as a neutrally labelled relevans-bar. **Presentation order also follows the measured distance** (RRF fusion only decides which emner make the top-k cut; the ticket-0004 RRF order was a working approach, not a hard rule), so the list can never contradict its own relevans bars — do not reintroduce fused-order display. An `udgået` emne may legitimately rank #1 when it is nearest; it is badged, never hidden. AI mode is selected by env at startup (ADR-0007); in off mode the retrieval results are the suggestions.

## API surface (decided round 2)

Six endpoints, all read paths sharing one hybrid-retrieval module:

- `GET /api/health` — startup gate: ingestion status, counts, active modes; while ingestion is pending/running it also carries `phase`/`progress`/`total` (ticket 0011)
- `POST /api/suggest` — document/text → ranked suggestions (forks on AI mode)
- `GET /api/hierarchy` — full browse tree: numbers + titles + `udgaar` flags only
- `GET /api/emner/{nr}` — emne details (vejledning, stikord, handlingsfacetter, retskilder)
- `GET /api/search?q=` — deterministic hybrid search for the browse view (no LLM)
- `POST /api/reindex` — triggers re-ingestion; progress via `/api/health`

## Running

```bash
cp .env.example .env   # optional — a key is only needed for cloud-LLM mode (LLM_PROVIDER=openai); the default (off) runs fully local and key-free
docker compose up      # frontend :8080, backend :8000, ollama :11434 (postgres stays internal — port 5432 is taken on this host)
```

First startup runs ingestion (fetch → parse → embed → store) and pulls the local embedding model; expect ~30 min on CPU, visible via `GET /api/health`. Subsequent starts reuse the volume. For `LLM_PROVIDER=ollama`, the chat model default is `gemma3:4b` (env `OLLAMA_CHAT_MODEL`).

## Language

Domain terms and UI copy are **Danish**. Code, comments, and ADRs are English. When in doubt about a term, check `GLOSSARY.md` before inventing a translation.
