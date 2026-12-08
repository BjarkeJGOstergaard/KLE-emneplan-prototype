<!-- labels: wayfinder:grilling -->

# Ticket 0015: Udgåede emner are excluded from the suggestions

**Status:** Closed 2026-12-08 — implemented, deployed and live-verified (see [Implementation](#implementation)).
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

May an `udgået` emne appear in the suggestion list when it is the nearest match
— and if so, where? The previously documented working behaviour was that it
could legitimately rank #1, badged "Udgået", never hidden.

## Decision

**Udgåede emner are excluded from the suggestion flow.** They must never appear
in the Forslag list, nor in the "Rå genfinding" section of `POST /api/suggest`.
The suggestion list stays at **k = 5 active emner**: retrieval **over-fetches**
candidates so that after udgåede are dropped the list still holds five.

### Scope boundary

- **Suggest flow only** — `POST /api/suggest`, which covers both the Forslag
  list and its "Rå genfinding" section.
- The **browse view is unchanged**: `GET /api/search` and `GET /api/hierarchy`
  keep returning udgåede emner with their "Udgået" badge. Browse remains the
  place to see them.

### Rationale

Journalisering on an `udgået` KLE number is not allowed for new cases, so a
suggestion invites wrong use. A user acting on the #1 suggestion would pick a
number they cannot journalise on. The browse view still makes the full plan —
including udgåede emner — navigable, so nothing is lost from the data.

### Accepted tradeoff: transparency

Bjark explicitly accepts that this is **not 100 % transparent**: the emne that
is measurably nearest may now be invisible to the user, because it is filtered
out before presentation. This is a deliberate exception to the usual
"show the measured truth" stance — it trades a sliver of transparency for
preventing an invalid journalisering choice.

### Relationship to ADR-0009

This does **not** contradict [ADR-0009](../adr/0009-llm-annotates-never-filters.md)
(annotate-never-filters). The filter happens **at retrieval**, before the LLM
ever sees candidates. Within the active emner, the list still equals the
retrieval ranking: the LLM annotates every candidate and still never drops,
adds, or reorders emner.

## What this supersedes

The old statement — *"An `udgået` emne may legitimately rank #1 when it is
nearest; it is badged, never hidden"* — was never an ADR. It was a documented
working behaviour in `AGENTS.md` (Retrieval section) and an offered-but-unanswered
product call in the [build-readiness map](0000-build-readiness-map.md). This
ticket is the decision that closes it and replaces the documented behaviour for
the suggest flow.

## Resolution

Decided by Bjark 2026-12-08 and recorded here. The parallel backend change makes
hybrid search over-fetch, drop rows with the `udgaar` flag, and cut at 5;
`GET /api/search` and `GET /api/hierarchy` are untouched. `AGENTS.md` now
documents the new rule, and the [build-readiness map](0000-build-readiness-map.md)
no longer lists the old product call as open.

Acceptance: `POST /api/suggest` never returns an emne with `udgaar = true`, in
any AI mode, in either the Forslag list or "Rå genfinding"; the list still holds
5 active emner; the browse endpoints keep returning udgåede emner with their
badge.

## Implementation

Landed 2026-12-08 and verified against the live stack.

- **Seam:** `hybrid_search(..., exclude_udgaar=...)` in
  `backend/retrieval.py`. The flag filters the **fused RRF ranking** *before*
  the top-5 cut, so the cut still yields five active emner (retrieval
  over-fetches to absorb the dropped udgåede rows). Nothing else in the fusion
  or ranking changed.
- **Callers:** the suggest path passes `exclude_udgaar=True`; `GET /api/search`
  and `GET /api/hierarchy` pass `False` and keep returning udgåede emner with
  their badge.
- **Tests:** **176 offline tests pass**, of which 7 are new for this ticket —
  including **scope guards** asserting that `/api/search` and `/api/hierarchy`
  still return udgåede emner, so the filter cannot silently widen to browse.
- **Live verification (real index):** for the query *"anmeldelse af farligt
affald fra en virksomhed"*, the udgåede emne **07.13.02** is absent from
  `POST /api/suggest` — the response holds 5 active emner, all with
  `begrundelser` — while the same emne is still present in `GET /api/search`.
- `AGENTS.md` documents the new rule, and the
  [build-readiness map](0000-build-readiness-map.md) lists this ticket as
  closed.
