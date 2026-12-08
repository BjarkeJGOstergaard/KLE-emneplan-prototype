<!-- labels: wayfinder:map -->

# Wayfinder map: Build-readiness for the KLE prototype

**Status:** Open
**Assignee:** Bjark

## Destination

Every open decision about the KLE micro-webapp resolved (or consciously parked), so a build session can start coding with **nothing left to decide**. Building itself is uncharted — the map ends when the way is clear.

## Notes

- Domain: KLE case (Odense Kommune). Read `AGENTS.md`, `GLOSSARY.md`, `documents/KLE-case.md`, and `docs/adr/` before working any ticket.
- Tracker: local markdown issues in `docs/tickets/`. This file is the map; child tickets are the numbered files in the same folder. The **frontier** is every ticket with `Status: Open` and no assignee.
- Bjark tracks the 8-hour case budget personally — do not re-litigate scope to save time.
- Skills per ticket type (the `wayfinder:<type>` label names it, the body never does): `grilling` + `domain-modeling` for decision tickets; `prototype` for the wireframe ticket; `research` for anything needing outside reading.
- UI copy and domain terms are Danish; code, comments, and ADRs are English (`AGENTS.md`).
- ADR-0001…0008 are accepted — never contradict silently; supersede via a new ADR.

## Decisions so far

- [Upload input surface](0002-upload-input-surface.md): paste-text + `.txt` + `.pdf`; `.docx` ruled out (kendte begrænsninger).
- [Document → retrieval input](0003-document-retrieval-strategy.md): chunk-and-aggregate — ~1k-token chunks, best distance per emne.
- [Hybrid fusion mechanics](0004-hybrid-fusion-mechanics.md): RRF of vector + keyword rank, structured filters stay hard; a working approach, not a hard rule.
- [LLM structured-output contract](0005-llm-structured-output-contract.md): strict JSON (`kle_nummer`, `handlingsfacet`, `begrundelse` på dansk), top-10 candidates, off-mode fallback; relevans always retrieval distance.
- [Test scope](0001-test-scope.md): **(b)** — unit tests + API-level tests (TestClient, fake embedder, AI-off mode); real-pgvector/Ollama integration documented as manual verification only.
- [Environment smoke-check](0006-environment-smoke-check.md): verified — pgvector boots, bge-m3 pulls (1.2 GB, ~2 min), 1024 dims, 1.6 GB RAM in an 8 GB VM; `/api/embed` batching mandatory; KLE endpoints live (emneplan 7.5 MB, handlingsfacetter 0.8 MB, both UTF-8 XML). No blocking surprises.

- [Environment smoke-check](0006-environment-smoke-check.md): verified — pgvector boots, bge-m3 pulls (1.2 GB, ~2 min), 1024 dims, 1.6 GB RAM in an 8 GB VM; `/api/embed` batching mandatory; KLE endpoints live (emneplan 7.5 MB, handlingsfacetter 0.8 MB, both UTF-8 XML). No blocking surprises.
- [UI wireframe prototype](0008-ui-wireframe-prototype.md): reacted to and approved — resolved layout, page flow, and suggestion-card contents recorded in the ticket; two-column mode comparison is wireframe-only.
- **Default Ollama chat model**: **gemma3:4b** (decided 2026-12-07; fits alongside bge-m3 in the 8 GB VM).

## Not yet specified

- **RESOLVED 2026-12-08 — udgåede emner are excluded from the suggestions** ([0015](0015-udgaet-emner-excluded-from-suggestions.md), **closed**): they never appear in the Forslag list or "Rå genfinding"; the suggestion list holds 5 active emner (retrieval over-fetches), while the browse view (`/api/search`, `/api/hierarchy`) still shows them badged. Bjark accepted the transparency tradeoff — the measurably nearest emne may now be invisible in the suggest flow.
- Otherwise nothing left to decide. [0010](0010-ingestion-gate-indeterminate-bar.md)/[0011](0011-ingestion-determinate-progress-bar.md) are **closed** 2026-12-08: the live demo is covered by Bjark's planned cold start before delivery (delete the db volume + restart triggers first-startup ingestion, exercising the gate and the determinate bar), so no separate reindex demo remains. [0007](0007-fictional-test-documents.md) is **closed** — Bjark supplied three real public documents in `documents/KLE documents/` and the mapping was solved as **expectations in the filenames** by [0014](0014-automated-eval.md), so no separate expected-KLE notes are needed.

## Map status

**Destination reached; build essentially complete (2026-12-07).** Everything the map cleared:

- WP1–WP5 built, committed on `main`: compose stack, ingestion pipeline, six-endpoint API (hybrid RRF, off/ollama/openai modes), Vue frontend per the approved wireframe, 150 offline tests.
- Live verification done: ingestion of 2,401 emner (24 udgåede) against the real KLE API, all six endpoints exercised on the real index, `POST /api/suggest` returns 17.21.01 Befordring af folkeskoleelever as the #1 hit for a school-bus complaint.
- Remaining before delivery: (1) a deliberate **code-review pass** — one was NOT run in the build session; tests + live checks cover integration, but a review session is a sensible next step before delivery prep; (2) **delivery prep — publishing to GitHub** (out of scope for this map). The **udgået-filter implementation** under [0015](0015-udgaet-emner-excluded-from-suggestions.md) is **closed** 2026-12-08 — implemented, deployed and live-verified: `hybrid_search(..., exclude_udgaar=...)` filters the fused RRF ranking before the top-5 cut, 176 offline tests pass with scope guards proving `/api/search` and `/api/hierarchy` still return udgåede emner, and on the real index the udgåede emne 07.13.02 is absent from `/api/suggest` while still present in `/api/search`. ([0007](0007-fictional-test-documents.md) is closed/superseded: the test-document set is Bjark's three real public documents in `documents/KLE documents/`, with expected KLE encoded in the filenames per [0014](0014-automated-eval.md)'s design rather than recorded as separate notes.)

**Post-build additions, session 2 (user feedback, 2026-12-08):** three tickets from live demo feedback on AI mode, all resolved the same session and recorded as [ADR-0009](../adr/0009-llm-annotates-never-filters.md): [0012](0012-llm-annotates-never-filters.md) — the LLM annotates every candidate, never filters; the suggestion list is always the retrieval top-5, with a visible "Rå genfinding" section; [0013](0013-begrundelse-guarantee.md) — `begrundelse` is a hard requirement (`num_ctx` set, one corrective retry, degradation notice now shown instead of dropped); [0014](0014-automated-eval.md) — automated eval of the real test documents with expectations in their filenames. Glossary gained `Rå genfinding`, `Kandidat`, `Forslag` and `Begrundelse`. First full [0014](0014-automated-eval.md) eval run (2026-12-08): **2/3 PASS** — the `24.10.07` document misses the top-5 because the RRF cut keeps keyword-boosted emner over it; accepted by Bjark as a known retrieval-quality limitation, no pipeline change (recorded in [0014](0014-automated-eval.md)).

**Post-build additions (user feedback, 2026-12-07):** three tickets opened from live demo feedback, all implemented the same day (delegated to subagents, orchestrator-reviewed): [tree depth hues](0009-hierarchy-tree-depth-hues.md) (closed), [indeterminate ingestion bar](0010-ingestion-gate-indeterminate-bar.md) and [determinate progress bar](0011-ingestion-determinate-progress-bar.md) (both **closed** 2026-12-08 — the live demo is covered by the planned cold start before delivery, see "Not yet specified"). The same session also fixed: retrieval rows crashing `row_to_emne` on live SQL (the fake-store tests had never exercised the real 13-column shape), presentation order now follows the measured vector distance, and both expansion flows scroll into view where the user pressed. Backend now at 162 offline tests.

## Out of scope

- Building the prototype, README, delivery prep, repo push — beyond the destination; happens after this map is done, uncharted.
- `.docx` upload support — ruled out in [the upload decision](0002-upload-input-surface.md).
- Cloud embeddings — ruled out by ADR-0008.
- SSO, compliance, logging, governance — excluded by the case itself.
- Time/budget tracking — Bjark manages it personally.
