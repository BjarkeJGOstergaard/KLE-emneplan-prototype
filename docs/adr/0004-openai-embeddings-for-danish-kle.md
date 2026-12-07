# ADR 0004: OpenAI Embeddings for Danish KLE Data

## Status
Superseded by ADR-0008 (local-only embeddings, bge-m3)

## Context
The RAG pipeline needs an embedding model to vectorize KLE taxonomy chunks for semantic search. The model must handle Danish well, be fast, and cheap enough for prototyping.

Options:
- **OpenAI `text-embedding-3-small`** (cloud, 1536 dims, $0.02/1M tokens)
- **Local multilingual model** (e.g., `paraphrase-multilingual-MiniLM-L12-v2`, 384 dims, via Ollama/sentence-transformers)

## Decision
Use **OpenAI `text-embedding-3-small`** for the prototype.

## Consequences

### Positive
- Excellent Danish support (trained on multilingual data)
- Trivial integration (single API call, no local GPU/CPU inference setup)
- Consistent with Q4 decision (cloud LLM via OpenCode)
- Low cost for prototype scale (~hundreds of chunks = pennies)
- 1536 dimensions — good quality/size trade-off

### Negative
- Requires internet + API key at ingestion time
- Vendor lock-in (but embeddings are portable; can re-embed later)
- 1536 dims uses more pgvector storage than 384-dim local models (negligible for ~500 chunks)

## Alternatives Considered
- **Local sentence-transformers**: Rejected — adds Ollama/local inference complexity, slower on CPU, harder to manage in Docker for an 8h prototype.

## Notes
- Store `embedding_model = 'text-embedding-3-small'` in metadata for future migration
- If prototype grows, evaluate local models for cost/privacy