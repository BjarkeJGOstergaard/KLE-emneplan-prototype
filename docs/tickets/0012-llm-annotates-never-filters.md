<!-- labels: wayfinder:grilling -->

# Ticket 0012: The LLM annotates, it never filters

**Status:** Closed
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

Who owns the suggestion list in AI modes — retrieval or the LLM? And how many
suggestions does the user see?

## Resolution

Resolved in the feedback session of 2026-12-08 (round 2, Q1/Q2/Q5/Q6) and
recorded as [ADR-0009](../adr/0009-llm-annotates-never-filters.md):

- **The suggestion list is always the retrieval top-5**, in measured
  vector-distance order, identical in `off`/`ollama`/`openai` modes. The LLM
  may never drop, add, or reorder emner — it only **annotates every candidate**
  with a mandatory Danish `begrundelse` (which may state that the emne does
  *not* fit) and an optional `handlingsfacet`.
- **Top-k = 5** (was 10): shorter list, shorter prompt, same number in every
  mode so the modes stay comparable.
- **Rå genfinding is visible in AI modes** (Q1-a): an expandable section under
  the suggestions showing the exact candidates and distances the search
  produced — the same five emner, pre-annotation. In off mode the suggestions
  *are* the raw retrieval, so the section is redundant and omitted.
- Glossary terms `Rå genfinding`, `Kandidat`, `Forslag`, `Begrundelse` added to
  `GLOSSARY.md` with these semantics.

Prompt updated accordingly: one JSON object per candidate, same numbers as the
list, order irrelevant (the system ranks), no confidence talk.
