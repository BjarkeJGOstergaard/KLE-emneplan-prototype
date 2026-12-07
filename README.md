# KLE-emneplan prototype

Micro-webapp that helps municipal employees find the correct KLE number for a case or document.

**Status: complete prototype pipeline** — ingestion (WP2), the six-endpoint API (WP3) and the
Vue UI are in place. Retrieval is hybrid (pgvector + keyword) with optional LLM selection; the
default `off` mode is fully local and key-free (ADR-0007).

## Run

```bash
cp .env.example .env   # optional — a key is only needed for cloud-LLM mode (LLM_PROVIDER=openai);
                       # the default (off) runs fully local and key-free
docker compose up      # frontend :8080, backend :8000, ollama :11434 (postgres stays internal)
```

First startup runs ingestion (fetch → parse → embed → store): the emneplan fetch is ~8 MB, and
embedding all 2,401 emner with local bge-m3 takes **~30 min on CPU** — the API container blocks
until ingestion is done, and the app itself shows a live determinate progress bar in the startup
gate ("Beregner vektor N af 2.401…", ticket 0011; phases without a count show an animated
indeterminate bar). `GET /api/health` carries the same `phase`/`progress`/`total` fields while a
run is pending/running. Image and model downloads add a few more minutes on a cold machine.
Subsequent starts skip ingestion and reuse the `db-data` volume. With `LLM_PROVIDER=ollama`,
the chat model (`gemma3:4b`, ~3 GB) is pulled on first use.

Endpoints: open the app at <http://localhost:8080>, check <http://localhost:8000/api/health>.
Interactive API docs: <http://localhost:8000/docs>.

Every suggestion carries its evidence chunks and a neutral "Relevans (baseret på vektorafstand)"
bar — relevans is always the measured retrieval distance, never an LLM self-assessment
(ADR-0003/0006; in `off` mode there is no LLM at all and the reasoning section is replaced by a
static note). Hybrid fusion (RRF) decides *which* emner make the top-k candidate set, but the
presented order follows the measured distance, so #1 is always the nearest match and the bars
narrow monotonically down the list — an `udgået` emne can legitimately rank #1 when it is
genuinely nearest (badged, not hidden).

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | startup gate: ingestion status, counts, active AI mode, live progress mid-run |
| `POST /api/suggest` | document (`.txt`/`.pdf` upload) or text → ranked suggestions |
| `GET /api/hierarchy` | full browse tree (numbers, titles, `udgaar` flags) |
| `GET /api/emner/{nr}` | one emne's details (vejledning, stikord, facetter, retskilder) |
| `GET /api/search?q=` | deterministic hybrid search, never calls an LLM |
| `POST /api/reindex` | background re-ingestion; progress via `/api/health` |

Refresh the KLE data: delete the `db-data` volume and restart, or call `POST /api/reindex`.

## Tests

```bash
cd backend && python -m pytest -q     # ~160 tests, offline, well under 5 s
```

The suite needs no Postgres, no Ollama and no API key:

- **pure functions** — parsers, chunk builder, distance aggregation, RRF fusion, filter SQL,
  the browse-tree fold, LLM JSON parsing/validation;
- **API-level tests** — the whole HTTP surface through `TestClient` with a fake 1024-dim embedder
  and an in-memory store standing in for the SQL layer, in AI-off mode (ticket 0001, option b).

### Known limitations ("kendte begrænsninger")

Not covered by the automated suite, verified manually with `docker compose` (ticket 0001,
option c — deliberately out of scope):

- the SQL text itself (pgvector `<->` operators, the `ILIKE` keyword subquery, psycopg's jsonb
  decoding) and the real `bge-m3` embeddings;
- PDFs that are scanned images (no OCR — only layered text is extracted);
- live `openai` mode (a real key/model round-trip); the provider code path is tested with a fake
  HTTP client instead.

## Layout

```
frontend/        Vue 3 + Vite SPA (served on :8080)
backend/         FastAPI app
  main.py        the six endpoints (health, suggest, hierarchy, emner, search, reindex)
  retrieval.py   shared hybrid retrieval (vector + keyword + RRF), all read paths
  llm.py         optional chat step: ollama / openai, strict JSON contract (ticket 0005)
  db.py          schema + connection helpers (one row per emne)
  entrypoint.sh  first-startup ingestion gate
  scripts/ingest_kle.py
  tests/         offline unit + API tests (fake embedder, in-memory store)
documents/       case text and recorded reference findings (read-only source material)
docs/adr/        architecture decision records
docs/tickets/    deferred decisions that must not be forgotten
```

Architecture decisions live in `docs/adr/` (ADR-0001…0008); domain vocabulary in `GLOSSARY.md`.
