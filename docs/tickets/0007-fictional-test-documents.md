<!-- labels: wayfinder:task -->

# Ticket 0007: Fictional test-document set

**Status:** Open — assigned to Bjark (texts awaited; session closed 2026-12-07 with this still open)

**Status note (2026-12-07):** nothing was created yet — Bjark chose to supply the texts himself. Expected home: `documents/testdocs/`. The pipeline is ready to demo with them: the suggest endpoint was live-verified with an ad-hoc school-bus complaint whose #1 hit was 17.21.01 Befordring af folkeskoleelever, as this ticket anticipated.
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

Which sample documents make Suggest demonstrable and testable without any personal data (case constraint)?

## Question detail (task)

Assemble **3–5 fictional/public documents** covering distinct hovedgrupper, in the accepted input formats (`.txt` / `.pdf`, ticket 0002). Sketch:

- A parent complaint letter about school-bus transport (should land near `17.21` Befordring af elever).
- A building-permit application (byggesag area).
- A meeting invitation / agenda (administrativ område).

For each, record the **expected KLE emne** so retrieval quality can be judged during build. Store them under `documents/testdocs/` (read-only material dir) or wherever the build session will expect samples.

## Resolution requirements

Record what was created, where, and the expected-KLE mapping per document.
