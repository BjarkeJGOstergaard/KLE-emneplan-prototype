# Glossary

## KLE (KL Emnesystematik)
Kommunernes fælles hierarkiske journalplan. Struktureret i tre niveauer: **Hovedgruppe** → **Gruppe** → **Emne**. Hvert emne kan have en **Handlingsfacet** og **Stikord**.

## Hovedgruppe
Øverste niveau i KLE-hierarkiet. Format: `xx` (to cifre). Eksempel: `17 Folkeskoleundervisning`.

## Gruppe
Mellemniveau i KLE-hierarkiet. Format: `xx.xx`. Eksempel: `17.21 Befordring af elever`.

## Emne
Lavniveau (blad) i KLE-hierarkiet. Format: `xx.xx.xx`. Det konkrete emne, som en sag journaliseres på.

## Handlingsfacet
En facet, der beskriver, hvilken slags handling en sag drejer sig om. Eksempel: `A26 Procedurer mv.` Angives udover selve emnet.

## Vejledning
Det beskrivende tekstfelt på et niveau i hierarkiet (fx `EmneVejledning`). Er XHTML-formateret og findes ikke på alle emner.
_Avoid_: beskrivelse, emne_beskrivelse

## Retskildereference
Henvisning til relevant lovgivning tilknyttet et emne: retskildens titel samt evt. paragraf eller kapitel.
_Avoid_: lovgivningsstikord, retskildestikord

## Stikord
Nøgleord tilknyttet et emne, brugt til at finde det rigtige emne lettere. Bemærk: henvisninger til lovgivning er i emneplanens datamodel ikke stikord, men separate Retskildereference-elementer; de foldes kun sammen i visningen `/resources/stikord/{nr}`.

## Journalisering
Pligt ifølge offentlighedslovens § 15 til at registrere dokumenter, der modtages eller afsendes i forbindelse med sagsbehandling.

## RAG (Retrieval-Augmented Generation)
Arkitekturmønster hvor en korpus embeddes, gemmes i en vektordatabase, og ved query hentes relevante chunks som kontekst til et LLM.

## Monorepo
Enkelt repository der indeholder både frontend (Vue.js) og backend (FastAPI), styreret af én `docker-compose.yml` i roden.

## OpenCode
AI-orkestreringstool hvor en frontier-model fungerer som orkestrator og en hurtigere/lavere model (her DeepSeek 4.1 Flash) udfører kodning/agent-opgaver.

## Ollama
Lokal modelserver med OpenAI-kompatibel protokol. Kører som compose-service og betjener både embedding (bge-m3) og lokal chat (ADR-0007/0008).

## bge-m3
Lokal flersproget embedding-model (BAAI, 1024 dimensioner) med stærk dansk sprogdækning. Prototypens eneste embedding-model — der findes ingen cloud-embeddingsti (ADR-0008).

## Relevans
En forslags score, beregnet fra vektorafstanden ved retrieval. Vises i UI'et som en neutralt mærket relevans-bar — aldrig som LLM-selvvurdering.

## Chunk (RAG)
Én søgbar enhed: et emne + dets forfældre-sti (hovedgruppe → gruppe) + handlingsfacetter + stikord som metadata.

## Hybrid Search
Kombination af semantisk vektorsøgning (embeddings) med keyword/strukturerede filtre (kle_nummer, stikord).

## Rå genfinding
De bedst matchede emner fra hybrid search, rangeret efter vektorafstand, før nogen sprogmodelvurdering. Vises i AI-tilstand som sin egen sektion, så brugeren kan se, hvad sprogmodellen fik udleveret.
_Avoid_: søgeresultater, rå resultater

## Kandidat
Et emne i rå genfinding, som sprogmodellen skal forholde sig til. Alle kandidater bliver forslag.

## Forslag
Et emne, som systemet viser brugeren som muligt journaliseringssted for et dokument — altid med målt relevans og beviser. Forslagslisten er i alle AI-tilstande rå genfinding; sprogmodellen tilføjer begrundelser, men frasorterer aldrig emner (rå genfinding frasorterer dog selv udgåede emner, før sprogmodellen ser kandidaterne).
_Avoid_: resultat, hit, anbefaling

## Begrundelse
Sprogmodellens korte, danske forklaring på, hvorfor et emne passer — eller ikke passer — til dokumentet. Krav i alle AI-tilstande, aldrig valgfri.
_Avoid_: forklaring, vurdering, konfidens