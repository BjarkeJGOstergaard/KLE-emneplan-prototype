# ADR 0005: One Chunk Per Emne with Full Hierarchy Context

## Status
Accepted

## Context
The KLE taxonomy is hierarchical: Hovedgruppe → Gruppe → Emne. Each Emne has associated Handlingsfacetter and Stikord. The RAG pipeline must chunk this data for embedding and retrieval.

Options:
- **One chunk per Emne (leaf) + full ancestor path + metadata** — preserves hierarchy, ~hundreds of chunks
- **Flattened per (Emne × Handlingsfacet)** — more granular, thousands of chunks, loses natural grouping

## Decision
Use **one chunk per Emne** containing:
- `kle_nummer` (e.g., "17.21.01")
- `hovedgruppe_nummer`, `hovedgruppe_navn`
- `gruppe_nummer`, `gruppe_navn`
- `emne_vejledning` (from `EmneVejledning/VejledningTekst`; XHTML flattened to plain text; **absent on ~29% of emners** — chunk must tolerate empty)
- `handlingsfacetter[]` (array of {kode, navn})
- `stikord[]` (array of strings)
- `lovgivning_refs[]` (array of strings)

Embed the concatenated text: `hovedgruppe_navn + " " + gruppe_navn + " " + emne_navn + " " + emne_beskrivelse + " " + handlingsfacetter_navne + " " + stikord`.

## Consequences

### Positive
- Chunk count matches Emne count (manageable, ~300-500)
- Hierarchy preserved in every chunk — LLM sees full context
- Handlingsfacetter as metadata enables filtering (e.g., "only A26 Procedurer")
- Simple to implement, explain, and debug

### Negative
- If an Emne has many handlingsfacetter, chunk text grows (but still well within token limits)
- Assumes XML structure maps cleanly to this model — **needs validation**

## Alternatives Considered
- **Flattened**: Rejected — explodes chunk count, fragments hierarchy, harder for LLM to reason about "the emne as a whole".

## Notes
- **Validated**: see `documents/kle-xml-findings.md` for actual structure, counts, and parser gotchas. Confirmed: no namespaces on the fuld documents; ancestor path comes from nesting position; lovgivning maps from `Retskildereference` elements, not stikord; `[=Emne]` echo-stikord are stripped from the embedded text; **no stikord capping** — all stikord stay in the embedded text (keep data clean, no silent truncation); `[udgår YYYY]` emners stay in the index and are badged in the UI
- Store raw XML snippet in chunk metadata for debugging
- **Storage (decided round 2)**: one Postgres table, one row per emne (`kle_nummer`, hierarchy names, vejledning plain text, `facets`/`stikord`/`retskilder` as jsonb, `udgaar` flag, vector column); hierarchy browse and hybrid search query the same table by number-prefix. A normalized 3-table model was rejected as implementation ceremony — the hierarchy is fully derivable from `kle_nummer`