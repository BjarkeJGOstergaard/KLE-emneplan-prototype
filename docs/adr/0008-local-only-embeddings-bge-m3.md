# ADR 0008: Local-Only Embeddings with bge-m3

## Status
Accepted

## Context
ADR-0004 chose OpenAI `text-embedding-3-small`. Decision rounds 2–3 changed the constraints:

- The product must be genuinely zero-cloud in its `off` and `local` AI modes (ADR-0007) — an OpenAI embedding call in the core pipeline would quietly reintroduce a cloud key dependency
- Embeddings and the LLM were explicitly separated: the LLM varies by mode; **embeddings are always local**
- Danish is the working language, so the local model must be genuinely multilingual — most Ollama embedding models are English-first

## Decision
- Embeddings are **local-only**, using **bge-m3** (1024 dims, strong multilingual/Danish retrieval quality, available via Ollama)
- There is no cloud embedding path; `OPENAI_API_KEY` is only ever needed for the cloud **LLM** mode
- The pgvector column dimension is fixed at 1024 — no reindex-on-provider-switch, one embedding path
- bge-m3 is served by the **Ollama compose service** — the same service that provides the local chat model in ADR-0007's `ollama` LLM mode; one service, two uses
- **No LangChain**: with every provider speaking the OpenAI-compatible protocol against one thin client, the framework would wrap ~20 lines; hybrid retrieval SQL and the constrained-candidate prompt stay hand-written

Supersedes ADR-0004.

## Consequences

### Positive
- Core pipeline (ingestion, retrieval, suggestions) is zero-cloud and key-free
- One embedding path, one dimension — simplest possible data lifecycle
- bge-m3's Danish retrieval quality is competitive with the rejected OpenAI choice

### Negative
- ~1.2 GB model weight fetched at first startup into a volume (joins the already-slow first ingestion)
- CPU-only embedding of 2,401 chunks adds minutes to first startup (query-time is a single text — negligible)
- No live benchmark against `text-embedding-3-small` — acknowledged limitation for the README

## Serving mechanism (closed round 3, Q21)
**Ollama as a compose service** — `ollama/ollama` image with a model volume; first startup pulls `bge-m3` (and the local chat model) into the volume, cached on every subsequent `docker compose up`. In-process sentence-transformers was rejected: PyTorch would bloat the backend image by ~2 GB, and the Ollama service is needed for the local chat mode regardless — one service, two uses, everything contained in `docker compose up`.
