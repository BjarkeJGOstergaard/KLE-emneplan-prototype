<!-- labels: wayfinder:task -->

# Ticket 0009: Hierarchy-tree depth hues in Gennemse

**Status:** Closed — implemented and verified 2026-12-07 (delegated build session)

## Resolution (verified, not assumed)

**Treatment:** depth is coded by a single muted **navy → teal → steel ramp** (CSS custom properties on `.tree`), reinforced by depth-only weight/indent/chip cues — Hovedgruppe rows 600 weight with a 3px navy rail and solid navy chip; Gruppe rows 500 weight, indented, 2px teal rail, tinted chip; Emne rows lightest chip at default weight. One hue stepping in lightness carries the ordinal tree structure; three unrelated hues would read as categories. Pure structural CSS in the existing stylesheet — no markup, component or dependency changes, so the Set-driven lazy render and expandTo (incl. the scroll-into-view fix) are bit-for-bit unchanged. Colour encodes hierarchy depth only (ADR-0006); the "Udgået" badge, strikethrough and selected highlight are untouched. Implemented as commit `c8c7af0`; `npm run build` passes; deployed in the frontend image.
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

How do we make the three hierarchy depths of the Emneplan tree (Hovedgruppe → Gruppe → Emne) visually distinct, so `17`, `17.21` and `17.21.26` are told apart at a glance when browsing?

## Question detail (task)

Today all three levels share one visual treatment in the Gennemse tree, so a deep branch reads as a flat list. Give each depth its own cue — hue, weight, indent, a depth marker on the number chip, or a combination; the exact treatment is the implementer's call, inside the existing constraints:

- **Plain CSS, no component libraries** (accepted stack decision).
- **ADR-0006 neutrality:** colour may code *hierarchy depth*, never relevance and never udgået-status. The existing "Udgået" badge and the selected-emne highlight must stay as they are.
- **Danish domain terms** in any new copy; hierarchy names per `GLOSSARY.md`.
- The tree is ~2,400 emner with lazy rendering — the treatment must not change how children render on expansion.

## Resolution requirements

Record what treatment was chosen and why, in a sentence or two, so a later session can adjust it without re-deciding.

- [ ] With several branches open side by side, each depth is instantly distinguishable (e.g. `17` vs `17.21` vs a `17.21.xx` emne).
- [ ] No colour conveys relevance or udgået-status; the udgået badge and selected highlight are unchanged.
- [ ] The search-hit "reveal the branch" behaviour (expandTo) still works, including the scroll-into-view fix from the feedback session.
- [ ] `npm run build` passes; demoable by opening multiple branches in Gennemse.

**Blocked by:** None (can start immediately).
