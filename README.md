# KLE-emneplan prototype

Micro-webapp that helps municipal employees find the correct KLE number for a case or document:
upload a document (or browse the tree) and get the five best-matching emner with their evidence
chunks and a measured Relevans score.

**Status: complete prototype pipeline** — ingestion (WP2), the six-endpoint API (WP3) and the
Vue UI are in place. Retrieval is hybrid (pgvector + keyword); AI involvement is configurable and
defaults to `off`, which is fully local and key-free (ADR-0007).

## Run

```bash
docker compose up
```

That is the whole setup: **no `.env`, no API key, no manual ingestion step.** The stack is
frontend on <http://localhost:8080>, API + interactive docs on <http://localhost:8000> (`/docs`,
status at `/api/health`), Ollama on :11434; Postgres stays internal (ADR-0001).

First startup runs ingestion (fetch → parse → embed → store): the emneplan fetch is ~8 MB, and
embedding all 2,401 emner with local bge-m3 takes **~30 min on CPU** — the API container blocks
until ingestion is done, and the app itself shows a live determinate progress bar in the startup
gate ("Beregner vektor N af 2.401…", ticket 0011; phases without a count show an animated
indeterminate bar). `GET /api/health` carries the same `phase`/`progress`/`total` fields while a
run is pending/running. Image and model downloads add a few more minutes on a cold machine.
Subsequent starts skip ingestion and reuse the `db-data` volume. With `LLM_PROVIDER=ollama`, the
chat model (`gemma3:4b`, ~3 GB) is pulled on first use.

**If the very first ingestion ends `failed`** (usually a slow one-off bge-m3 download hitting the
600 s per-request timeout): run `docker compose restart backend`. The entrypoint re-runs the
ingestion, the KLE XML is already disk-cached, so nothing re-hits the public API — check
`/api/health` until `ingestion` is `done`.

### Environment variables

Every setting has a code-level default, so `docker compose up` needs no configuration at all. A
`.env` file is only for opting into another mode — `cp .env.example .env` (gitignored; keys go
there only, never in code).

| Variable | Default | When you set it |
| --- | --- | --- |
| `LLM_PROVIDER` | `off` | Only to change AI involvement: `off` (retrieval only, key-free), `ollama` (local chat model, still key-free) or `openai` (cloud). An unrecognised value degrades to `off`. |
| `OPENAI_API_KEY` | *(empty)* | **Only** when `LLM_PROVIDER=openai`. Never used for embedding — embeddings are always local. |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Optional, `openai` mode with any OpenAI-compatible endpoint. |
| `OPENAI_CHAT_MODEL` | `gpt-4o-mini` | Optional, `openai` mode. |
| `OLLAMA_CHAT_MODEL` | `gemma3:4b` | Optional, `ollama` mode. |
| `EMBED_MODEL` | `bge-m3` | Optional, but changing it requires re-ingestion (delete the `db-data` volume and restart). Fixed at 1024 dimensions. |

`DATABASE_URL` and `OLLAMA_HOST` are set by `docker-compose.yml` to the internal service
addresses — do not set them in `.env`.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | startup gate: ingestion status, counts, active AI mode, live progress mid-run |
| `POST /api/suggest` | document (`.txt`/`.pdf` upload) or text → ranked suggestions |
| `GET /api/hierarchy` | full browse tree (numbers, titles, `udgaar` flags) |
| `GET /api/emner/{nr}` | one emne's details (vejledning, stikord, facetter, retskilder) |
| `GET /api/search?q=` | deterministic hybrid search, never calls an LLM |
| `POST /api/reindex` | background re-ingestion; progress via `/api/health` |

Refresh the KLE data: delete the `db-data` volume and restart, or call `POST /api/reindex`.

## Approach & key choices

RAG over the official KLE emneplan, with the retrieval result treated as the product and the LLM
as an optional annotator. The decision references (ADR-000n) below were recorded in the project's
architecture decision records during development.

- **One chunk per Emne, with its ancestor path** (ADR-0005). Each chunk carries `kle_nummer`, the
  hierarchy names, vejledning, `handlingsfacetter`, `stikord` and the `udgaar` flag, so a vector
  always knows *where* in the tree it sits. Flattening per (Emne × Handlingsfacet) was rejected.
- **Hybrid retrieval, fused with RRF** (ADR-0003): pgvector cosine distance over local embeddings
  + keyword/structured matching, fused to decide *which* emner enter the top-5 candidate set.
  Presentation order then follows the measured distance, so the list can never contradict its own
  Relevans bars.
- **The LLM annotates, never filters** (ADR-0009). The suggestion list is always the retrieval
  top-5, in every mode. In `ollama`/`openai` mode the model writes a mandatory Danish
  `begrundelse` (which may be negative) and optionally a `handlingsfacet`; it can never drop, add
  or reorder emner, and invented KLE numbers are discarded.
- **Local-first embeddings** (ADR-0008). `bge-m3` (1024 dims, multilingual) served by the Ollama
  compose service — one service, two uses. There is no cloud embedding path, which is what makes
  the default mode genuinely key-free.
- **Configurable AI involvement** (ADR-0007): `off` / `ollama` / `openai`, selected by env at
  startup; a mistyped value degrades to `off` instead of breaking the app.
- **Transparency before polish** (ADR-0006): Relevans is always the measured retrieval distance,
  never an LLM self-assessment; evidence chunks and the raw retrieval list ("Rå genfinding") stay
  visible; a `begrundelse` is a hard requirement (ticket 0013) — an invalid model answer gets one
  corrective retry, and only then a visible Danish degradation notice replaces the reasoning.
- **Runtime ingestion, no live API traffic** (ADR-0002): the KLE XML is fetched once at first
  startup, cached on disk and in `db-data`; all queries run against local pgvector.
- **No LangChain** (ADR-0008): the hybrid SQL and the constrained-candidate prompt are
  hand-written, ~20 lines of glue beat a framework.

## Tests

```bash
cd backend && python -m pytest -q     # ~160 tests, offline, well under 5 s
```

The suite needs no Postgres, no Ollama and no API key:

- **pure functions** — parsers, chunk builder, distance aggregation, RRF fusion, filter SQL,
  the browse-tree fold, LLM JSON parsing/validation;
- **API-level tests** — the whole HTTP surface through `TestClient` with a fake 1024-dim embedder
  and an in-memory store standing in for the SQL layer, in AI-off mode (ticket 0001, option b).

Regression eval against the real test documents (needs a running backend on :8000; expectations
live in the filenames). The test-document corpus is not part of the public repo — drop your own
files into `documents/KLE documents/` with " - Forventet KLE xx.xx.xx" in each filename
and the script will evaluate them the same way:

```bash
python backend/scripts/eval_documents.py
```

## Known limitations & what more time would buy

Recorded honestly rather than tuned away — the eval exists to measure the pipeline, not to pass.

- **The retrieval cut can hide a measurably better emne.** Document `6766` and its expected emne
  24.10.07: 24.10.07 is vector-distance rank #3, but the RRF cut prefers keyword-boosted emner
  (e.g. 09.16.00 at distance-rank #12), so it never becomes a candidate. Owner-accepted as a
  documented retrieval-quality limitation, not a bug (ticket 0014). Udgåede emner are likewise
  excluded from suggestions (ticket 0015), so the nearest match *can* be invisible while the
  browse view still shows it, badged "Udgået".
- **No SQL-layer or real-embedding coverage in the automated suite**: the pgvector `<->`
  operators, the `ILIKE` keyword subquery, psycopg's jsonb decoding and the real `bge-m3` vectors
  are verified manually with `docker compose` only (ticket 0001, option c — deliberately out of
  scope for the offline suite).
- **Scanned PDFs are not supported** (no OCR — only a layered text layer is extracted), and the
  two PDF test documents carry legacy-encoded text (mojibake, æ/ø/å lost). That is accepted as
  realistic testdata: it measures how the semantic path holds up when the keyword path degrades.
- **Live `openai` mode was never exercised end-to-end** — no key on this machine. The provider
  code path is tested with a fake HTTP client only.
- **First startup is heavy and network-bound**: ~1.2 GB bge-m3 plus the chat model are pulled on a
  cold machine inside the first ingestion run, which is bounded by a 600 s per-request timeout; a
  very slow download can mark the run `failed` (recovery: `docker compose restart backend`), and
  the CPU embedding of 2,401 emner takes ~30 min.
- **No live benchmark of bge-m3 against a cloud embedding model** (the rejected
  `text-embedding-3-small`, ADR-0004/0008), and the eval corpus is three documents.

With more time, in the order I would actually do it:

1. **Guarantee that the measured-distance top-k survives fusion** (so the 0014 case cannot
   happen), then re-run the eval and report the flip from FAIL to PASS — a measurable change, not
   a tuned expectation.
2. **Integration tests against real Postgres + pgvector and real `bge-m3`**, so the untested SQL
   layer and embeddings are covered before any tuning.
3. **A larger eval corpus** (per-emne sample documents) with top-1/top-5 accuracy reported as a
   number, plus optional reranking of the candidate set.
4. **Text-layer robustness**: OCR fallback for scanned PDFs and legacy-encoding repair before
   retrieval.
5. **Verify `openai` mode live** against a real key, and measure whether annotation quality
   justifies the cloud dependency.
6. **Faster first start**: pre-baked embeddings or a shipped snapshot volume instead of a 30 min
   CPU run, so a reviewer sees a working app in seconds.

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
  scripts/eval_documents.py   regression eval against the test documents
  tests/         offline unit + API tests (fake embedder, in-memory store)
```

Architecture decisions were recorded as ADRs (0001–0009) during development; the
begrundelse-guaranteed suggestion flow is described in the sections above.
