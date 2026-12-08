# ADR 0003: RAG Pipeline for KLE Lookup

## Status
Accepted. The *rerank/answer* selection semantics below are partially superseded
by [ADR-0009](0009-llm-annotates-never-filters.md): the LLM annotates every
retrieved candidate and never filters or reorders the list. The hybrid
retrieval, chunking and "confidence = retrieval distance" decisions stand.

## Context
The KLE taxonomy is large (hundreds of emner + handlingsfacetter) and hierarchical. The application needs to solve two problems:
1. **Document → KLE suggestion**: User uploads a document, system suggests relevant KLE numbers
2. **Case type → KLE browse/search**: User knows the case type, system helps navigate to the right KLE number

Two architectural approaches:
- **Full-context stuffing**: Put entire KLE taxonomy in LLM context window (too large, expensive, loses hierarchy)
- **RAG pipeline**: Embed KLE data → vector search → LLM reranks/structures answer

## Decision
Use a **RAG pipeline** with:
- **Embedding model**: `text-embedding-3-small` (OpenAI) or local equivalent — cheap, fast, good for Danish
- **Vector DB**: pgvector (PostgreSQL extension) — already in stack, persistent, SQL + vector in one
- **Chunking strategy**: One chunk per *emne* (leaf) + its ancestors (hovedgruppe, gruppe) + handlingsfacetter + stikord as metadata
- **Retrieval**: Hybrid — semantic search on emne description + keyword match on stikord/nummer
- **Rerank/Answer**: LLM receives top-k chunks and returns structured JSON (kle number, reasoning) — constrained to the retrieved candidates, never generating numbers outside them. Provider is configurable (cloud / local Ollama / off — see ADR-0007). **Confidence comes from retrieval vector distance, not LLM self-report**, so scores are comparable across provider modes.

## Consequences

### Positive
- Scales to full KLE taxonomy without context window limits
- Leverages hierarchy (chunks include ancestor path)
- Structured output enables UI to show confidence + reasoning
- pgvector integrates with FastAPI/PostgreSQL stack naturally

### Negative
- Added complexity: embedding pipeline, vector DB, retrieval logic
- Requires testing: "depends on structure of data" — if XML is flat or poorly structured, chunking strategy may need adjustment
- Two-step latency (search + LLM) vs. single LLM call

## Alternatives Considered
- **Full-context stuffing**: Rejected — KLE XML likely exceeds context window of cost-effective models
- **Keyword-only search (no embeddings)**: Rejected — "mange emner ligner hinanden", semantic similarity needed
- **Chroma/FAISS/Weaviate**: Rejected — pgvector avoids extra infrastructure; PostgreSQL already required

## Notes
- **Validated**: the emneplan XML structure was probed against the live API; the hybrid chunk model is confirmed. Findings, element names, counts, and parser gotchas: `documents/kle-xml-findings.md`
- Chunk metadata should include: `kle_nummer`, `hovedgruppe`, `gruppe`, `emne_navn`, `handlingsfacetter[]`, `stikord[]`, `lovgivning_refs[]`
- Consider storing raw XML chunks for debugging/transparency