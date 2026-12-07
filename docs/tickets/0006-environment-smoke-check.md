<!-- labels: wayfinder:task -->

# Ticket 0006: Environment smoke-check

**Status:** Closed — verified 2026-12-07

## Resolution (verified, not assumed)

**Dev machine:** AMD Ryzen 5 7500F (6 cores), 16 GB host RAM. Docker Desktop 29.8.1, Compose v5.5.1, Linux VM allocated **8 GB / 6 CPUs**.

**1. Compose skeleton** (`.smokecheck/docker-compose.yml`, throwaway):
- `pgvector/pgvector:pg16` boots; `CREATE EXTENSION vector` + `'\[1,2,3\]'::vector` works. ✅
- `ollama/ollama:latest` boots. ✅
- Backend/frontend containers deferred — no code exists yet; verified at first real `docker compose up`.
- Image pulls (pgvector + ollama) took ~6.5 min on this connection — first-run slowness is network, not the stack.

**2. bge-m3 via Ollama:**
- Pull: **1.2 GB in 1m52s** (~11 MB/s). ✅
- Dimensions: **1024**, non-zero. ✅
- RAM while loaded: **~1.6 GB of the VM's 8 GB**. Fits comfortably. ✅
- First request after start: ~13 s (model load). Legacy `/api/embeddings` single-prompt: ~4 s/request — **avoid**.
- Modern `/api/embed` with a batch of 8 inputs: **0.43 s total (~54 ms/item)**. → **Build guidance: batch embeddings via `/api/embed`, never per-item legacy calls.** Whole-emneplan ingestion (≈5–6k chunks) ≈ a few minutes at that rate.
- Chat-model headroom: 8 GB VM − 1.6 GB (bge-m3) leaves ~6 GB — a 3–4B local chat model (e.g. llama3.2:3b / qwen2.5:3b) fits; default Ollama chat model decision still open on the map.

**3. api.kle-online.dk:**
- `/resources/kle/emneplan` — HTTP 200, `text/xml`, UTF-8, **7,510,400 bytes**, `UdgivelsesDato 2026-11-01`. ✅
- `/resources/kle/handlingsfacetter` — HTTP 200, `text/xml`, UTF-8, **788,370 bytes**, same release date. ✅

**Surprises:** none blocking. Two build-relevant notes recorded above: (a) use `/api/embed` batching; (b) first-startup slowness is dominated by image/model downloads, not ingestion compute.

**Addendum (first real ingestion, same day):** in-compose embedding runs ~20 s per 32-batch (CPU shared with other containers) → full 2,401-chunk ingestion ≈ 25–30 min, plus a one-time fetch of 7.5 MB. Still comfortably within "first startup is slow on purpose". Also: `api.kle-online.dk` answers `Accept: application/xml`-only with **406 Not Acceptable** — always send `Accept: text/xml, application/xml`. And the handlingsfacetter document uses `HandlingsfacetNr`/`HandlingsfacetTitel`/`HandlingsfacetKategoriNr` element names, never bare `Nr`/`Titel` (cost of learning this live: one re-ingestion).

**Leftovers:** `.smokecheck/ollama-data/` holds the pulled bge-m3 (1.2 GB) so the real stack can bind-mount it instead of re-downloading; containers stopped. Delete the dir once the real compose volume has the model.
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

What does it take to run the full stack on the dev machine with a bare `docker compose up` — **verified, not assumed**? Bjark: "this is the smoking gun — everything should be working just with docker compose up, as by the task."

## Question detail (task)

Before any build session, verify on the dev machine:

1. A minimal `docker-compose.yml` skeleton boots: postgres + pgvector extension available, backend and frontend containers start.
2. **Ollama pulls `bge-m3`** — record pull time, model size, and RAM/CPU it needs (this feeds the default-Ollama-chat-model fog on the map).
3. `api.kle-online.dk` is reachable; `/resources/kle/emneplan` and `/resources/kle/handlingsfacetter` fetch as XML (spot-check size and encoding).

## Resolution requirements

Record what was done and the resulting facts (versions, sizes, timings, any surprises). A surprise (e.g., bge-m3 exceeds available RAM) reopens embedding questions — see the map's Not yet specified.
