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

Architecture is decided (ADR-0001…0009): **monorepo, Vue 3 frontend, FastAPI backend, PostgreSQL + pgvector, RAG pipeline with local-only `bge-m3` embeddings (ADR-0008), configurable AI involvement — cloud OpenAI / local Ollama / retrieval-only off (ADR-0007) — the LLM annotates every retrieved candidate and never filters the list (ADR-0009), runtime ingestion on first startup, transparency-first UI.** Do not reopen these without a new ADR.

## Repo layout

```
frontend/        Vue 3 + Vite SPA (served on :8080)
backend/         FastAPI app
  main.py        endpoints
  entrypoint.sh  first-startup ingestion gate
  scripts/ingest_kle.py
  scripts/eval_documents.py   regression eval against documents/KLE documents
documents/       case text, recorded reference findings, and the test-document corpus (KLE documents/)
                 — read-only source material; eval expectations live in the filenames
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

## Retrieval (ADR-0003, ADR-0009)

Hybrid: semantic vector search (pgvector `<->` distance) + keyword/structured filters (kle_nummer prefix, stikord). **The suggestion list is always the retrieval top-5** (k = 5, ticket 0012), in every AI mode. In `ollama`/`openai` modes the LLM **annotates every candidate** — mandatory Danish `begrundelse` (may be negative) + optional `handlingsfacet` — and can never drop, add or reorder emner (ADR-0009). **Relevans is always the retrieval vector distance** — never LLM self-report — shown as a neutrally labelled relevans-bar. **Presentation order also follows the measured distance** (RRF fusion only decides which emner make the top-k cut; the ticket-0004 RRF order was a working approach, not a hard rule), so the list can never contradict its own relevans bars — do not reintroduce fused-order display. The raw retrieval list is always visible in AI modes ("Rå genfinding" section, ADR-0006/0009). A `begrundelse` is a hard requirement (ticket 0013): the Ollama call sets an explicit `num_ctx`, an incomplete/invalid model answer gets **one corrective retry**, and only a post-retry failure falls back to the un-annotated list with a **visible Danish notice** in the UI. **Udgåede emner are excluded from the suggestion list** (k = 5 active emner; retrieval over-fetches so the list still holds 5, ticket 0015) — an owner-accepted transparency tradeoff: the measurably nearest match may be invisible. The browse view (`/api/search`, `/api/hierarchy`) still shows udgåede emner with their `Udgået` badge. AI mode is selected by env at startup (ADR-0007); in off mode the retrieval results are the suggestions.

## API surface (decided round 2)

Six endpoints, all read paths sharing one hybrid-retrieval module:

- `GET /api/health` — startup gate: ingestion status, counts, active modes; while ingestion is pending/running it also carries `phase`/`progress`/`total` (ticket 0011)
- `POST /api/suggest` — document/text → the retrieval top-5, annotated by the LLM in AI modes (ADR-0009); carries a Danish `notice` when the LLM degraded
- `GET /api/hierarchy` — full browse tree: numbers + titles + `udgaar` flags only
- `GET /api/emner/{nr}` — emne details (vejledning, stikord, handlingsfacetter, retskilder)
- `GET /api/search?q=` — deterministic hybrid search for the browse view (no LLM)
- `POST /api/reindex` — triggers re-ingestion; progress via `/api/health`

## Running

```bash
docker compose up      # the whole setup — no .env, no API key required
                       # frontend :8080, backend :8000, ollama :11434 (postgres stays internal)
```

A fresh clone boots with **no `.env` file**: `env_file` is declared `required: false` and every
setting has a code-level default (`LLM_PROVIDER=off`, `EMBED_MODEL=bge-m3`), so the default mode
is fully local and key-free (ADR-0007). Create the file only to opt into another AI mode:

```bash
cp .env.example .env   # then set LLM_PROVIDER (ollama | openai) — only openai needs OPENAI_API_KEY
```

| Variable | Default | When you set it |
| --- | --- | --- |
| `LLM_PROVIDER` | `off` | to change AI mode: `off` / `ollama` / `openai` (unknown values degrade to `off`) |
| `OPENAI_API_KEY` | *(empty)* | only with `LLM_PROVIDER=openai`; never used for embedding |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | optional, `openai` mode with an OpenAI-compatible endpoint |
| `OPENAI_CHAT_MODEL` | `gpt-4o-mini` | optional, `openai` mode |
| `OLLAMA_CHAT_MODEL` | `gemma3:4b` | optional, `ollama` mode |
| `EMBED_MODEL` | `bge-m3` | rarely; changing it forces re-ingestion (1024-dim column) |

`DATABASE_URL` and `OLLAMA_HOST` come from `docker-compose.yml` — do not set them in `.env`.

First startup runs ingestion (fetch → parse → embed → store) and pulls the local embedding model
(~1.2 GB bge-m3); expect ~30 min on CPU, visible via `GET /api/health`. Subsequent starts reuse
the volume. If the first run ends `failed` (slow model download against the 600 s per-request
timeout), `docker compose restart backend` re-runs it; the KLE XML is disk-cached, so the public
API is not hit again.

Regression eval against the test documents (expects the backend on :8000, expectations are in the filenames):

```bash
python backend/scripts/eval_documents.py
```

## Language

Domain terms and UI copy are **Danish**. Code, comments, and ADRs are English. When in doubt about a term, check `GLOSSARY.md` before inventing a translation.
