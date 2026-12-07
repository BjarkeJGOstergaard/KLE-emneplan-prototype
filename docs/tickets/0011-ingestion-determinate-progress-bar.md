<!-- labels: wayfinder:task -->

# Ticket 0011: Ingestion determinate progress bar

**Status:** Open — ready-for-agent (2026-12-07)
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

Can the ingestion gate show **real progress** — how many emner are embedded out of the total, and which phase is running — instead of an indeterminate animation?

## Question detail (task)

Ingestion currently records meta only twice (running at start, done at end), so `/api/health` cannot say how far it is. The embed loop already runs in batches of 32 over ~2,401 emner — real progress is measurable at batch granularity. Make it visible end to end:

1. **Ingestion:** the embed loop updates ingestion meta per batch (phase, current count, total) — roughly 75 small writes across the whole run, cheap next to ~20 s per embed batch. Store-phase and fetch/parse phases get phase labels too, even though they are fast.
2. **API:** `/api/health` exposes the progress (e.g. `phase`, `progress`, `total`) while ingestion runs.
3. **UI:** the gate from ticket 0010 upgrades to a **determinate** bar with phase copy — "Henter emneplan…", "Beregner vektorer 432 af 2401…", "Gemmer i databasen…" — filling as the count advances. Indeterminate animation remains the fallback for any phase without a count.

Same rules as 0010: shows on cold start *and* reindex; done removes the bar; failure keeps the error notice. ADR-0006 applies: the bar shows *pipeline progress*, never any relevance-like quality judgement. All copy Danish.

## Resolution requirements

Record the meta keys chosen and the write frequency, so future phases (or a bigger emneplan) can extend the scheme without re-deciding.

- [ ] During embedding, `/api/health` reports phase + progress + total, advancing roughly every batch.
- [ ] The gate shows a determinate bar with per-phase Danish copy; it reaches full and disappears at done.
- [ ] Both cold start and reindex show the same determinate bar.
- [ ] Offline tests cover the per-batch meta updates (fake embedder) and the extended health payload; full pytest suite passes.
- [ ] Live demo: a triggered reindex shows the bar filling over its run.

**Blocked by:** [0010 — Ingestion-gate indeterminate loading bar](0010-ingestion-gate-indeterminate-bar.md) (it upgrades that gate's bar; do 0010 first so a cold-start demo exists without any backend change).
