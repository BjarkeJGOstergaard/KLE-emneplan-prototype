# ADR 0002: Runtime KLE Data Ingestion

## Status
Accepted

## Context
The KLE case requires fetching the full KLE taxonomy (emneplan + handlingsfacetter) from `https://api.kle-online.dk/` once and storing it locally to avoid burdening the public API. The XML data must be processed and made searchable for the RAG pipeline.

Two approaches:
1. **Build-time**: Fetch and process during `docker build`, bake into the image
2. **Runtime on first startup**: Entrypoint script fetches to a mounted volume on container start

## Decision
Use **runtime ingestion on first startup** via an entrypoint script that:
1. Checks if processed data exists in a Docker volume
2. If not, fetches from the API, parses XML, chunks, embeds, and stores in vector DB
3. Subsequent starts reuse the cached data

## Consequences

### Positive
- Image stays small (no multi-hundred-MB XML + embeddings baked in)
- Data can be refreshed without rebuilding the image (delete volume → restart)
- Matches the case wording "gem dem lokalt, fx ved build eller første opstart" literally
- Separates data lifecycle from code lifecycle

### Negative
- First startup has latency (fetch + parse + embed) — mitigate with progress logging
- Requires a persistent Docker volume for the vector DB / processed data
- Network access needed at first startup (but API is public)

## Alternatives Considered
- **Build-time**: Rejected — bloats image, makes data refresh require rebuild, couples data freshness to code version.

## Notes
- The entrypoint should be idempotent and resumable (checkpoint progress)
- Consider a health endpoint that reports "data ready: true/false"
- Volume mount: `kle-data:/app/data` in docker-compose.yml