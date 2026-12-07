<!-- labels: wayfinder:grilling -->

# Ticket 0003: Document → retrieval input strategy

**Status:** Closed
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

How does an uploaded document become the retrieval query, given bge-m3's context limit (~8k tokens) and that real municipal documents vary in length?

## Resolution

Resolved during charting (round 2, Q2 — option b):

- **Chunk-and-aggregate**: split the document into ~1k-token chunks, embed each chunk, retrieve per chunk, merge by **best (lowest) distance per emne** across the document's chunks.
- Short documents degrade naturally to a single chunk.
- Chosen over head-truncation (silently ignores the rest of a long document — a trust problem for the case's target users) and over LLM extractive summaries (does not work in `off` mode).
- Bjark has prior experience with this pattern and prefers it.
