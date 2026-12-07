<!-- labels: wayfinder:grilling -->

# Ticket 0001: Test scope and strategy

**Status:** Closed — decided 0001 session
**Decision:** option **(b)** — pure-function unit tests + API-level tests via FastAPI TestClient with a fake embedder in AI-off mode. Option (c) (docker-compose–gated integration against real pgvector/Ollama) is documented in the README as manual verification ("kendte begrænsninger").
**Map:** [Build-readiness map](0000-build-readiness-map.md)

**Status note:** do not start coding the suggestion pipeline before this is decided.

## Origin
Decision round 2, Q17. The user deferred the test-scope decision so it isn't lost. Tests are stated to be important ("shows the thinking"), but the 8-hour budget forces a line somewhere.

## The open question
How far does testing go?

- **(a) Pure-function unit tests only**: XML parser, chunk builder, distance→relevance transform. Fast, no external services.
- **(b) (a) + API-level tests** via FastAPI's TestClient using a fake embedder and **AI-off mode** — the off mode makes the whole suggest path testable without any external service (no LLM to fake, no key needed).
- **(c) (b) + docker-compose–gated integration test** against real pgvector and real Ollama embeddings.

## Current lean
(b), with (c) documented in the README as manual verification ("kendte begrænsninger").

## Inputs already available when this is picked up
- XML fixture with parser gotchas: `documents/kle-xml-findings.md`
- Decisions that must be pinned by tests: udgår emners stay (Q9), `[=Emne]` echo-stikord stripped from embedded text (Q10), no stikord capping (Q11), one-table schema (Q18)
- Off-mode suggestion UX contract: ADR-0007 + ADR-0006 notes
