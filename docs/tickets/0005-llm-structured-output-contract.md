<!-- labels: wayfinder:grilling -->

# Ticket 0005: LLM structured-output contract

**Status:** Closed
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

What exactly does the LLM return in `openai`/`ollama` modes, and what happens when the model fails to comply?

## Resolution

Resolved during charting (round 2, Q4 — option b):

- **Strict JSON** per suggestion: `kle_nummer`, `handlingsfacet`, `begrundelse` (**Danish**).
- The prompt lists the **top-10 retrieved candidates**; the LLM may only select among them (ADR-0003).
- **Robust parsing with off-mode fallback**: on JSON parse failure, return the retrieval-ranked candidates without reasoning — preserving ADR-0007's "always useful" promise.
- **Relevans is always the retrieval vector distance**, never LLM self-report (ADR-0007).
- In `off` mode there is no reasoning text; the UI omits it gracefully (ADR-0006's reasoning requirement holds only where an LLM exists).
