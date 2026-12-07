# ADR 0006: Transparency-First UI (Show Evidence Chunks)

## Status
Accepted

## Context
The case explicitly asks: "Overvej undervejs, hvordan en medarbejder kan vurdere, om løsningens forslag er til at stole på" (Consider how an employee can assess whether the solution's suggestions are trustworthy).

For Feature 1 (Document → KLE suggestion), the UI must make the reasoning auditable.

## Decision
The UI for Feature 1 **must show**:
1. **Ranked suggestions** with KLE number, name, confidence %
2. **LLM reasoning** for each suggestion (natural language explanation)
3. **Retrieved evidence chunks** that the LLM used (expandable)
4. **Source metadata** per chunk: kle_nummer, hierarchy path, stikord, handlingsfacetter

For Feature 2 (Browse/Search), the UI shows the hierarchy path and all metadata natively.

## Consequences

### Positive
- Directly satisfies the case's trust/transparency requirement
- Medarbejder can verify: "Does this emne actually match my document?"
- Chunks serve as citations — enables "trust but verify"
- Low implementation cost: chunks are already retrieved by RAG pipeline

### Negative
- More UI complexity (expandable evidence panel)
- Information density — keep it scannable

## Alternatives Considered
- **Black-box suggestions only**: Rejected — violates explicit case requirement
- **Confidence score only**: Rejected — insufficient for trust; "why this emne?" unanswered

## Notes
- UI pattern: suggestion card → click "Vis begrundelse" → shows reasoning + evidence chunks
- Evidence chunk display: kle_nummer badge + hierarchy path + relevant text snippet
- Relevance display: a neutral **relevans-bar per suggestion, labelled as vector distance** ("baseret på vektorafstand") — no traffic-light colour bands and no percentage pretension (decided round 2, superseding the colour-coding idea above). Trust comes from the evidence chunks, not a coloured number
- In AI-off mode (ADR-0007), the reasoning section is replaced by a static note: "AI er slået fra — forslagene er rene søgeresultater. Vælg selv ud fra beviserne." Same card component, two states