<!-- labels: wayfinder:prototype -->

# Ticket 0008: UI wireframe prototype — Suggest + Browse views

**Status:** Closed — resolved by Bjark's live reaction to the wireframe (2026-12-07)

## Resolved design decisions

Asset: [wireframe](assets/0008-wireframe.html) — mock data, no backend. Opened and reacted to in browser.

- **Two-column mode comparison** (AI-off vs Lokal AI): approved for the wireframe only — the real app shows **one column, the active mode**.
- **Suggestion card contents**: approved as-is — KLE nr + emne navn → relevans-bar → "Vis begrundelse" (AI modes only) → expandable "Beviser fra emneplanen" (kle_nummer badge, hierarchy path, vejledning snippet, handlingsfacet/stikord chips).
- **Relevans-bar**: approved — bar width only, no number, neutral label "Relevans (baseret på vektorafstand)" per card + footer disclaimer. Bjark flagged mild uncertainty whether the per-card bar survives to the end — keep it per ADR-0006/0003 unless he says otherwise.
- **Browse view flow**: approved — search box top, Hovedgruppe → Gruppe → Emne tree, detail panel (vejledning, stikord, handlingsfacetter, retskildereferencer, Udgået greyed with strikethrough).
- **Page flow and wording**: approved, no changes requested.
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

How should the two views (Suggest and Browse/Search) actually **look and behave** — beyond ADR-0006's principles?

## Question detail (prototype)

Raise fidelity with a cheap, rough artifact (wireframe, mockup, or stub HTML/Vue) that Bjark reacts to **before build starts**. Must honor ADR-0006 (transparency-first):

- Every suggestion shows its **evidence chunks** and a **neutrally labelled relevans-bar** (ADR-0003/0007 — retrieval distance, never LLM self-report).
- **LLM reasoning shown whenever an LLM mode is enabled**; gracefully omitted in `off` mode (ADR-0007).
- The active **AI mode is visible** in the UI.
- Suggest view inputs: paste-text + `.txt`/`.pdf` upload (ticket 0002).
- Browse view: Hovedgruppe → Gruppe → Emne navigation plus deterministic search (`/api/search`).

Link the prototype as an asset from this ticket; the answer records the reacted-to design decisions (layout, page flow, what a suggestion card contains).

## Resolution requirements

Only resolves through Bjark's live reaction to the artifact (HITL). Outcomes graduate the map's "concrete UI layout and flow" fog into build-ready decisions.
