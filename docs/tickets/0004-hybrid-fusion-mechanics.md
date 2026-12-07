<!-- labels: wayfinder:grilling -->

# Ticket 0004: Hybrid fusion mechanics

**Status:** Closed
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

How do semantic vector results and keyword/structured matches combine in the one shared hybrid-retrieval module serving both `/api/suggest` and `/api/search`?

## Resolution

Resolved during charting (round 2, Q3 — option b, with a caveat):

- **Reciprocal rank fusion (RRF)** of the vector rank and the keyword rank; structured filters (`kle_nummer` prefix, `udgå`) remain **hard SQL filters**.
- RRF avoids cross-scale score normalization (vector distance and text-match scores live on different scales) and is deterministic.
- **Caveat (Bjark):** this is the *working approach, not a hard rule*. If a simpler fusion proves equivalent during build, the implementer may adjust without a new ADR.
