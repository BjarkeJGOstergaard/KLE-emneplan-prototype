# KLE-emneplan-prototype

Lille webapplikation, der hjælper kommunale medarbejdere med at finde det rigtige
KLE-nummer til en sag eller et dokument. Upload et dokument og få de fem bedste emner
med begrundelser, en målt relevans og de tekststykker fra emneplanen, der blev fundet —
eller gennemsøg og gennemblad hele KLE-hierarkiet (hovedgruppe → gruppe → emne), hvis
du allerede kender sagsområdet.

Alt kører lokalt i Docker: indlejring (embedding) med `bge-m3` og tekstgenerering med
Ollama. Der kræves ingen API-nøgle — standardtilstanden (`ollama`) er sat i den
medfølgende `.env`.

## Kør applikationen

**CPU (standard):**

```bash
docker compose up
```

**GPU (NVIDIA-grafikkort med fungerende WSL2 passthrough):**

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up
```

Efter en GPU-start: kør `python backend/scripts/check_gpu.py` for at bekræfte, at
Ollama faktisk bruger GPU'en (reservationen kan i sjældne tilfælde blive droppet stille
ved start — så kører stacken videre på CPU uden fejlbesked).

Appen: <http://localhost:8080> · API: <http://localhost:8000> (`/docs`, status på
`/api/health`). Stop igen med `docker compose down`.

**Første start tager tid:** Ollama henter automatisk alle modeller (`bge-m3` ~1,2 GB
til embedding og `gemma3:4b` ~3 GB til tekstgenerering), og derefter hentes
KLE-emneplanen og alle 2.401 emner indlejres i databasen — regn med godt en halv time
på CPU (minutter på GPU). Fremskridtet kan følges live på `GET /api/health` og i
appens startskærm. Efterfølgende start er hurtige: modeller og data genbruges, og der
hentes intet igen.
