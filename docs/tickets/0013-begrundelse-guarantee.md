<!-- labels: wayfinder:grilling -->

# Ticket 0013: Begrundelse guarantee and LLM-call robustness

**Status:** Closed
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

A long pasted document returned suggestions with "Sprogmodellen gav ingen
begrundelse for dette forslag" — no LLM evaluation at all. Is a `begrundelse`
per suggestion a hard requirement, and what must the pipeline do to uphold it?

## Resolution

Resolved 2026-12-08 (round 1 Q3 / round 2 Q7 — "hårdt krav, ellers er der ingen
grund til at bruge en LLM"):

- **A `begrundelse` is a hard requirement** for every suggestion in AI modes.
  The LLM must return one JSON entry per candidate with non-empty Danish
  reasoning; a response that misses candidates or reasons is *invalid*, not
  silently accepted (this was the old behaviour: a bare one-object answer was
  wrapped into a one-item list and per-item empty reasons became `null`).
- **Root causes fixed:**
  1. The Ollama chat call now sets an explicit **`num_ctx = 8192`** — before,
     a ~10k-token prompt was silently context-truncated by Ollama's default
     window, producing unparseable JSON.
  2. **One corrective retry**: on invalid JSON / missing coverage / missing
     `begrundelse`, the model gets one retry with an explicit Danish
     description of what was wrong. Only then does the pipeline fall back.
- **The fallback notice becomes visible**: the backend already sent a Danish
     `notice` on degradation, but `shape.js` read only `suggestions` and
     dropped it — fixed; the UI shows the notice as a banner above the list.
     The static per-card "vurder selv" note remains only for the genuine
     post-retry degradation case.
