# KLE XML Structure — Findings

Record of the actual structure of the KLE REST API data (`https://api.kle-online.dk/`), gathered by probing the live API and the local API documentation (`documents/KLE-REST.htm`). This validates the chunking model in ADR-0005 and retires the "pending validation" status of ADR-0003/0005.

**Sources:** `documents/KLE-REST.htm`, live `GET /resources/kle/handlingsfacetter` (785 KB, fetched fully), live `GET /resources/kle/emneplan` (7.5 MB / 162k lines, sampled), official XSDs at `skemaer.kle-online.dk/rest/` (`KLE-REST-Emneplan-fuld-version-1-3.xsd`).

## Emneplan document shape

Root: `<KLE-Emneplan>` → `<UdgivelsesDato>` + repeating `<Hovedgruppe>`. Nesting is exactly **Hovedgruppe → Gruppe → Emne** (3 levels, fully nested — an emne's ancestors are implicit in its position, not stored as fields):

- **Hovedgruppe:** `HovedgruppeNr` (2 digits) · `HovedgruppeTitel` · `HovedgruppeVejledning` (mandatory) · `HovedgruppeAdministrativInfo` · `HovedgruppeFilter*` · `HovedgruppeStikord*` · `UUID` · `Gruppe+`
- **Gruppe:** `GruppeNr` (NN.NN) · `GruppeTitel` · `GruppeVejledning?` · `GruppeRetskildeReference*` · `GruppeAdministrativInfo` · `GruppeFilter*` · `GruppeStikord*` · `UUID` · `Emne+`
- **Emne:** `EmneNr` (NN.NN.NN) · `EmneTitel` · `EmneVejledning?` · `EmneRetskildeReference*` · `EmneAdministrativInfo` · `BevaringJaevnfoerArkivloven?` · `SletningJaevnfoerPersondataloven?` · `EmneFilter*` · `EmneStikord*` · `EmneOgHandlingsfacetStikord*` · `UUID`

(`*` = repeating, `?` = optional.)

## Key facts

1. **Emne "description"** = `EmneVejledning/VejledningTekst` — XHTML (p/ul/li) inside a single element. **Optional**: present on only 1,704 of 2,401 emner. Chunks must tolerate an emne with no Vejledning.
2. **Stikord** = `EmneStikord` with `Orden` + `Tekst` (no type attribute). Nearly every emne carries one echo-stikord ending in `[=Emne]` — just the title repeated. Facet-side stikord use `[=Facet]`/`[+Emne]` markers inside `Tekst` — markers, not attributes.
3. **Lovgivning is NOT stikord.** Legislation references are separate `EmneRetskildeReference` elements (`RetskildeTitel`, `ParagrafEllerKapitel?`, `RetsinfoAccessionNr`, `RetsinfoURL?`) — 3,383 of them. "Retskildestikord" only exists as a flattened view in `/resources/stikord/{nr}`. Map `RetskildeReference` → chunk metadata; do not try to separate legislation out of `stikord[]`.
4. **Facets per emne are derived, not listed.** There is no plain facet list on an emne. Facet references appear only as `EmneOgHandlingsfacetStikord` (`Orden` + `Tekst` + `HandlingsfacetNr`) — 2,743 instances. Derive an emne's handlingsfacetter by collecting distinct `HandlingsfacetNr` from these. The mapping is mirrored in the handlingsfacetter document (each facet's `EmneOgHandlingsfacetStikord` carries `EmneNr`). Zero dangling references — a simple dict lookup from facet number to name suffices.
5. **Handlingsfacetter document:** root `<KLE-Handlingsfacetter>` → `UdgivelsesDato` + `HandlingsfacetKategori` (Nr `A`…`Ø`, single letter · Titel · Vejledning · AdminInfo · UUID) containing `Handlingsfacet` (Nr like `A00`, Titel, Vejledning, Bevaring, Stikord, EmneOgHandlingsfacetStikord, UUID). Facet codes grouped in 7 categories.

## Counts (active set, udgåede excluded)

| Entity | Count |
|---|---|
| Hovedgrupper | 37 |
| Grupper | 500 |
| Emner | 2,401 |
| Handlingsfacetkategorier | 7 |
| Handlingsfacetter | 69 (57 actually referenced from emner) |

## Gotchas for the ingestion parser

- **No namespaces** on the two fuld documents (only `xsi:noNamespaceSchemaLocation`) — plain element paths work. Beware: the *detail* endpoints (`/resources/emne/{nr}` etc.) DO use namespaces; don't reuse one parser for both.
- **UTF-8 with Danish chars incl. `Ø` in facet codes** — facet pattern is `[A-ZÆØÅ][0-9][0-9]`. Mixed straight/curly apostrophes in stikord (`FN's` / `FN’s`) — normalize for keyword search.
- **Empty elements occur** (`<EmneFilter/>`); `BevaringJaevnfoerArkivloven` can be the literal string `tom` for old emner; titles may contain `[udgår YYYY]` markers (43 in the active document — emners scheduled for retirement are still present, with no `Historisk`/`UdgaaetDato` field to distinguish them).
- **Size:** emneplan is 7.5 MB / 162k lines — fetch once, stream-parse (e.g. `iterparse`). Embedding cost for 2,401 chunks with `text-embedding-3-small` is pennies.
- `?udgaaede=true` / `?uuid=true` query params exist; the default fuld emneplan already includes UUIDs.

## Verbatim emne sample

```xml
<Emne>
   <EmneNr>00.03.04</EmneNr>
   <EmneTitel>Regionaludvikling EU</EmneTitel>
   <EmneVejledning>
      <VejledningTekst><p>Emnet dækker bl.a. sager om:</p>…</VejledningTekst>
   </EmneVejledning>
   <EmneAdministrativInfo>
      <OprettetDato>2003-08-01</OprettetDato>
   </EmneAdministrativInfo>
   <BevaringJaevnfoerArkivloven>K</BevaringJaevnfoerArkivloven>
   <EmneFilter>
      <FilterTitel>KommunalVand</FilterTitel>
   </EmneFilter>
   <EmneStikord>
      <Orden>1</Orden>
      <Tekst>EU, regionaludvikling</Tekst>
   </EmneStikord>
   <EmneStikord>
      <Orden>1</Orden>
      <Tekst>Regionaludvikling EU [=Emne]</Tekst>
   </EmneStikord>
   <EmneOgHandlingsfacetStikord>
      <Orden>1</Orden>
      <Tekst>Strukturfonde, EU, konkrete tilskud til kommunen</Tekst>
      <HandlingsfacetNr>Ø34</HandlingsfacetNr>
   </EmneOgHandlingsfacetStikord>
   <UUID>7c9febbf-3418-4f26-b36b-baf906c5b50c</UUID>
</Emne>
```

## Verdict for the chunk model (ADR-0005)

One chunk per emne — with ancestor path from nesting position, facet names resolved via the handlingsfacetter document, stikord from `EmneStikord`, lovgivning from `EmneRetskildeReference` — is **fully supported** by the actual XML, with these adjustments:

1. Tolerate missing `EmneVejledning` (29% of emner have none); the name/stikord/facet concatenation is safe because fields are optional.
2. Flatten `VejledningTekst` XHTML to plain text before embedding.
3. Resolve `HandlingsfacetNr` → name via a dict built from the handlingsfacetter document.
4. Map lovgivning from `Retskildereference` elements (`RetskildeTitel` + optional `ParagrafEllerKapitel`), not from stikord.
5. Strip `[=Emne]` echo-stikord from the embedded text (title already carries that signal); keep all stikord, markers included, in chunk metadata. No capping — all stikord stay in the embedded text (decision: keep data clean, no silent truncation).
6. Keep `[udgår YYYY]` emners in the index; the UI badges them (see ADR-0003 notes).
