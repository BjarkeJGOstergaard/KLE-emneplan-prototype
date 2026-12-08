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

## Results (2026-12-08)

First full run against the live stack, after the
[ADR-0009](../adr/0009-llm-annotates-never-filters.md) changes were deployed:

- **PASS** — `dokument - Forventet KLE 01.02.03.txt`: 01.02.03
  Kommuneplanlægning ranked #1.
- **PASS** — `smart city strategi endelig.pdf`: accept-list hit (01.02.03) at
  #1.
- **FAIL** — `6766 - Forventet KLE 24.10.07.pdf`: 24.10.07 did not appear in
  the top-5 (top-1: 01.02.03 Kommuneplanlægning). No degradation notice — the
  pipeline worked as designed, so this is a retrieval-quality miss, not an
  error.

**Root cause of the 6766 FAIL** (measured in the live container): 24.10.07 is
vector-distance rank **#3** for this document (distance 0.9503), but the RRF
cut drops it in favour of keyword-boosted emner — e.g. 09.16.00 "Kemiske
stoffer, produkter og bekæmpelsesmidler", only distance-rank #12 (distance
1.0110). The expected emne therefore never becomes a Kandidat and the LLM
never sees it.

**Resolution (Bjark, 2026-12-08) — option (a): the FAIL stands.** It is
accepted as a known, documented retrieval-quality limitation:

- The eval exists to **measure** the pipeline, not to pass. A red result that
  is understood and recorded is the eval doing its job.
- Tuning the retrieval until one document hits its expected emne would be
  backwards — it optimises the metric instead of the behaviour. Note that
  [0004](0004-hybrid-fusion-mechanics.md) already records RRF as "a working
  approach, not a hard rule", so a tuning change *was* allowed at ticket
  level; it was deliberately declined.
- No change to the RRF fusion mechanics. The presentation order stays the
  measured vector distance (Relevans), per AGENTS.md and 0004.

The expectation stays **24.10.07** in the filename, so every future run keeps
reporting this miss honestly, and a change to retrieval will show up as a
flip from FAIL to PASS rather than being hidden by a relaxed expectation.
