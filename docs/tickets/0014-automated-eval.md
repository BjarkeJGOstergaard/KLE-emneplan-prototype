<!-- labels: wayfinder:grilling -->

# Ticket 0014: Automated evaluation of the test documents

**Status:** Closed
**Map:** [Build-readiness map](0000-build-readiness-map.md)

## Question

How is the suggestion pipeline regression-tested against Bjark's real test
documents (`documents/KLE documents/`)?

## Resolution

Resolved 2026-12-08 (Q4-b — "det skal være til at automatisere eval"):

- **`backend/scripts/eval_documents.py`** (stdlib only, runs from the host
  against a live backend): uploads every document in
  `documents/KLE documents/` to `POST /api/suggest` as a multipart file and
  reports, per document, whether the expected emne is in the **top-5**.
- **Expectations come from the filenames** — files are named
  `... Forventet KLE xx.xx.xx.pdf`:
  - `6766 - Forventet KLE 24.10.07.pdf` → 24.10.07 Erhvervsserviceaktiviteter
    og iværksætteri (Bjark-supplied, 2026-12-08)
  - `dokument - Forventet KLE 01.02.03.txt` → 01.02.03 Kommuneplanlægning
    (Bjark-supplied, 2026-12-08)
  - `smart city strategi endelig.pdf` — genuinely ambiguous (a strategy
    document spanning city planning, climate and digitalisation), so it is
    evaluated against an **accept list** recorded in the script:
    01.02.03, 01.00.05, 01.30.00, 85.13.00.
- **Mojibake is accepted as testdata** (Q9-a): both PDFs carry legacy-encoded
  text (æ/ø/å lost on extraction), which is exactly what the app would receive
  from a real legacy document. The eval therefore also measures how robust the
  semantic path is when the keyword path is degraded — a feature, not a bug.
- Exit code 0 when every document hits, 1 otherwise — runnable after every
  change to the pipeline, prompt or chunking.
