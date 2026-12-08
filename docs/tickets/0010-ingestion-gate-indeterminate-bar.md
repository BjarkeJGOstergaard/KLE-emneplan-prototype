<!-- labels: wayfinder:task -->

# Ticket 0010: Ingestion-gate indeterminate loading bar

**Status:** Closed 2026-12-08 — implemented 2026-12-07 (commit `31ce193` + review fix `8ea88f3`), deployed. The live demo is covered by Bjark's planned cold start before delivery: deleting the db volume + restarting triggers first-startup ingestion, which exercises this gate. No separate reindex demo remains.
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

On a cold start (or a triggered re-ingestion), how do we make it unmistakable that the website is **running and will be ready** — not broken — while the emneplan is being fetched, embedded and stored?

## Question detail (task)

Today the gate shows a static notice ("Emneplanen indlæses — første opstart kan tage flere minutter") while `/api/health` reports ingestion as pending/running. A static sentence reads as a hang: first startup takes ~25–30 minutes, and nothing on screen moves.

Give the gate an **animated, indeterminate** progress bar (a moving fill or pulsing track — plain CSS, no libraries) plus status copy that sets expectations honestly (cold start can take up to about half an hour). This slice is **frontend-only**: the backend has no progress counter yet, so the bar cannot honestly show a percentage — which is exactly why it is indeterminate. It must appear in **both** cases where ingestion runs:

1. Cold start (first `docker compose up` against an empty volume).
2. `POST /api/reindex` / the "Genindlæs emneplan" button.

When `/api/health` reports done, the bar disappears and the input re-enables. If ingestion **fails**, the existing error notice with the Genindlæs button must still be shown unchanged. All copy Danish.

## Resolution requirements

Record the animation approach chosen and any copy decisions, so the determinate upgrade (0011) can replace the bar without re-deciding the gate's layout.

- [ ] While ingestion is in flight (cold start or reindex), the gate shows an animated indeterminate bar plus expectation-setting Danish copy.
- [ ] The bar disappears and the app becomes usable when health reports done.
- [ ] A failed ingestion still shows the existing error notice and Genindlæs button.
- [ ] `npm run build` passes; demoable (e.g. by triggering a reindex, or with health mocked to `running`).

**Blocked by:** None (can start immediately).
