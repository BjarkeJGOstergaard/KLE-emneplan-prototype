# KLE-numre case

## Baggrund

Medarbejdere i Odense Kommune har journaliseringspligt. Dokumenter, der modtages eller sendes i forbindelse med sagsbehandling, skal journaliseres (offentlighedslovens § 15). Odense Kommune journaliserer ligesom landets øvrige kommuner efter **KL Emnesystematik (KLE)**, som er kommunernes fælles journalplan.

KLE er en hierarkisk emneplan over kommunernes opgaver:

| Niveau | Format | Eksempel |
|--------|--------|----------|
| Hovedgruppe | xx | 17 Folkeskoleundervisning |
| Gruppe | xx.xx | 17.21 Befordring af elever |
| Emne | xx.xx.xx | 17.21.xx : det konkrete emne, sagen journaliseres på |

Ud over emnet angives en **handlingsfacet**, som beskriver, hvilken slags handling sagen drejer sig om (fx **A26 Procedurer mv.**). Hvert emne har også **stikord**, herunder henvisninger til relevant lovgivning, som gør det lettere at finde det rigtige emne.

Et forkert KLE-nummer giver mere end rod i arkivet. Rigsarkivets regler for bevaring og kassation af kommunale dokumenter knytter sig til KLE. Et forkert nummer kan derfor betyde, at dokumenter bliver slettet, selvom de skulle have været bevaret, eller omvendt. Sagerne bliver også sværere at finde, fx ved aktindsigt.

Det er svært at ramme rigtigt. Emneplanen er stor, mange emner ligner hinanden, og de fleste medarbejdere journaliserer kun en gang imellem. Derfor har AI-teamet fået til opgave at hjælpe. Sammen med vores proceskonsulent har vi fundet frem til, at løsningen skal kunne to ting:

1. **Systemet skal hjælpe medarbejderen med at finde det rigtige KLE-nummer.** Her må det antages, at medarbejderen ved, hvilken type sag det drejer sig om.
2. **Medarbejderen har et dokument på sin computer, som der skal findes det rette KLE-nummer til.**

---

## Casens opgave

Byg en mikro-webapplikation, som efter din bedste overbevisning løser de to problemer. Du skal højst bruge **8 timer** på opgaven. Vi forventer ikke et færdigt produkt. Vi vil hellere se en fungerende prototype med gennemtænkte valg.

### Krav

- Brug AI-teamets tech stack: **Vue.js**, **FastAPI** og evt. **PostgreSQL**
- Løsningen skal køre i Docker-containere og kunne startes med `docker compose up`
- Du vælger selv tilgang og evt. sprogmodel (cloud eller lokal). API-nøgler og lignende skal konfigureres via miljøvariabler og må ikke committes
- Brug fiktive eller offentligt tilgængelige dokumenter til test. Brug ikke dokumenter med personoplysninger

---

## Resten er op til dig

Byg den løsning, du mener er bedst til at guide vores kollegaer frem til det rigtige KLE-nummer. Overvej undervejs, hvordan en medarbejder kan vurdere, om løsningens forslag er til at stole på.

### Du må gerne se bort fra:

- Single sign-on og brugerstyring
- Compliance, logning og governance

---

## KLE-data og API

Hele KLE er tilgængeligt via et REST-API: **https://api.kle-online.dk/**

### Gode at vide:

- API'et returnerer **XML**, ikke JSON
- `/resources/kle/emneplan` giver hele emneplanen inklusive stikord i ét dokument
- `/resources/kle/handlingsfacetter` giver alle handlingsfacetter i ét dokument
- Hent data én gang og gem dem lokalt, fx ved build eller første opstart, så vi ikke belaster et offentligt API

---

## Aflevering

Casen skal afleveres senest **torsdag den 10. december 2026 kl. 16.00**. Du må gerne aflevere før, hvis du synes, din løsning er på plads.

Vi vil gerne have:

- Link til et GitHub-repository (eller anden adgang til kildekoden)
- En README med:
  - Instruktioner til at køre projektet, herunder hvilke miljøvariabler eller nøgler der skal bruges
  - En kort beskrivelse af din tilgang og dine vigtigste valg
  - Kendte begrænsninger, og hvad du ville gøre med mere tid

---

## Gennemgang

Til 2. samtale præsenterer du din case. Her lægger vi især vægt på:

- **Problemforståelse**: hvilke overvejelser du har gjort dig om problemet og om brugerne
- **Løsningen**: hvordan den hjælper medarbejderen med at finde det rigtige KLE-nummer
- **Tekniske valg**: hvorfor du har valgt, som du har, og hvilke alternativer du har fravalgt
- Hvis tiden tillader det, dykker vi også ned i koden.