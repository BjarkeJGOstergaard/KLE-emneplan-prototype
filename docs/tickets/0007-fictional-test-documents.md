<!-- labels: wayfinder:task -->

# Ticket 0007: Fictional test-document set

**Status:** Closed (2026-12-08) — superseded by [0014](0014-automated-eval.md) for the automated eval

**Status note (2026-12-07):** nothing was created yet — Bjark chose to supply the texts himself. Expected home: `documents/testdocs/`. The pipeline is ready to demo with them: the suggest endpoint was live-verified with an ad-hoc school-bus complaint whose #1 hit was 17.21.01 Befordring af folkeskoleelever, as this ticket anticipated.

**Status note (2026-12-08):** Closed. Bjark supplied three **real** documents rather than a hand-written fictional set, and they live in `documents/KLE documents/` (note the space in the folder name). The planned `documents/testdocs/` folder was never created and is not where the material ended up — the eval in [0014](0014-automated-eval.md) points at the actual location, so nothing needs moving. Expected KLE is encoded in the two filenames that have an expectation (`… Forventet KLE xx.xx.xx.pdf|.txt`); the third document has no single expectation and is scored against an accept list kept in `backend/scripts/eval_documents.py`. Personal-data check passed (details under Resolution). The case constraint from `AGENTS.md` — no personal data in test documents — is satisfied by using public municipal documents; the ticket's "fictional" framing is what changed, not the constraint.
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

## Resolution (2026-12-08)

Bjark supplied real, public documents instead of the sketched fictional set. They cover three different hovedgrupper anyway, and the expected-KLE mapping is in the filenames:

| Document (`documents/KLE documents/`) | Expected emne | Basis |
| --- | --- | --- |
| `6766 - Forventet KLE 24.10.07.pdf` | 24.10.07 Erhvervsserviceaktiviteter og iværksætteri | Public Odense Kommune erhvervs-/bystrategi text |
| `dokument - Forventet KLE 01.02.03.txt` | 01.02.03 Kommuneplanlægning | Public Odense Kommune Økonomiudvalget agenda text (11-01-2012, kommuneplantillæg nr. 27) |
| `smart city strategi endelig.pdf` | accept list: 01.02.03 Kommuneplanlægning, 01.00.05 Byudvikling, 01.30.00 Klimaindsats og fremme af vedvarende energi, 85.13.00 Grundlaget for digitalisering | Public "Strategi 2015 — Smart City Odense" |

No separate expected-KLE notes were written: the choice was to encode the expectation in the filename so the eval can parse it (`Forventet KLE xx.xx.xx`), which is the mechanism [0014](0014-automated-eval.md) builds on. Legacy-encoding mojibake (æ/ø/å lost on PDF extraction) is accepted as honest testdata — see 0014 (Q9-a).

**Personal-data check (2026-12-08).** Full text of all three documents extracted (`pypdf`, already present in the repo's Python 3.11 environment — nothing installed) and scanned for CPR-shaped numbers (`dddddd-dddd`, `dddd-dd-dd-dd`), emails, 8-digit phone numbers, `+45` numbers and URLs:

- `dokument - Forventet KLE 01.02.03.txt` — **clean.** No hits. No personal names; the only addresses are erhvervsområde street names (4.EB4: Munkerisvej–Gørtlervej–Stærmosegårdsvej–Rødegårdsvej) and one business address (Tagtækkervej 5, an already established furniture store).
- `6766 - Forventet KLE 24.10.07.pdf` — **clean** as to case-subject data. No CPR/email/phone/URL hits. One person name: *Morten Teglsbo*, only in a photo credit ("Billedkreditering: Odense Kommune/Morten Teglsbo") in a public document — a professional credit, not data about a case subject.
- `smart city strategi endelig.pdf` — **clean** as to case-subject data. No CPR/email/phone/URL hits. One person name: *Jane Jegind*, By- og kulturrådmand, who signs the foreword in her public role.

**Superseded by:** [0014](0014-automated-eval.md) — the automated eval of these documents (`backend/scripts/eval_documents.py`, expectations from filenames, accept list for the strategy document). Further work on test documents happens there, not here.
