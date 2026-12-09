"""LLM layer: the annotation contract (ticket 0012/0013, ADR-0009/0010).

The LLM has exactly one job here: **annotate every retrieved candidate**. It
never searches, never filters and never reports a relevance score —
``relevans`` is always the retrieval vector distance (ADR-0003, ADR-0009). The
suggestion list is the retrieval top-k in every mode; what the model returns
only adds text (``begrundelse``) and possibly a ``handlingsfacet`` to each
candidate.

The order of the model's answer array is its own ranking, best first
(ADR-0010, ticket 0016). The caller presents that ordering *next to* the
retrieval ordering; it can never change the vector-ordered suggestion list —
ADR-0009's annotate-never-filters contract stands unchanged.

Contract (ADR-0009)
-------------------
Input : the document excerpt plus the top-5 retrieved candidates with their
        metadata.
Output: STRICT JSON, exactly one object per candidate,
        ``[{"kle_nummer": "17.21.01", "handlingsfacet": "A26" | null,
            "begrundelse": "<Danish sentence, mandatory>"}]``
        The ``begrundelse`` may (and should) say that an emne does *not* fit.
        Anything the model returns that is not in the candidate set, or whose
        ``handlingsfacet`` is not attached to that candidate, is dropped /
        nulled by :func:`normalise_selection` — the caller can trust the shape.
Guarantee: an answer that fails to parse, misses candidates, or misses a
        ``begrundelse`` gets **one corrective retry** with an explicit Danish
        description of the problem (ticket 0013). Only a second failure raises
        :class:`LlmError`; the caller then falls back to the un-annotated
        retrieval ranking with a visible notice — never a silent hole.

Providers (ADR-0007)
--------------------
``ollama`` -> ``POST {OLLAMA_HOST}/api/chat`` with ``OLLAMA_CHAT_MODEL`` and an
              explicit ``num_ctx`` (Ollama's default window silently truncates
              large prompts into unparseable JSON).
``openai`` -> ``POST {OPENAI_BASE_URL}/chat/completions`` with an
              OpenAI-compatible payload. The API key is read from env only.
``off``    -> no call at all; the caller uses retrieval results as suggestions.

Both clients share one code path because both speak chat-completions-shaped
payloads; only the envelope differs.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from typing import Any

DEFAULT_OLLAMA_HOST = "http://localhost:11434"
DEFAULT_OLLAMA_CHAT_MODEL = "gemma3:4b"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_OPENAI_KEY_ENV = "OPENAI_API_KEY"

CHAT_TIMEOUT_SECONDS = 300.0  # local 4B models on CPU take 1-3 min per call (ticket 0013: num_ctx 8192 makes the prompt large); 120s measured as a false ReadTimeout on long documents

# ADR-0009 / ticket 0012: the prompt lists the retrieved candidates and the model
# must annotate ALL of them. Five keeps the prompt short and the list scannable,
# identically in every mode.
CANDIDATE_LIMIT = 5

# ADR-0009 / ticket 0012: how many times the model is asked to complete an
# invalid answer before the caller degrades to the un-annotated list.
MAX_ATTEMPTS = 2

# Ticket 0013: Ollama's default context window silently truncates a ~10k-token
# prompt into unparseable JSON — set it explicitly.
OLLAMA_NUM_CTX = 8192

# Ticket 0013: Ollama's "format" accepts a JSON schema, not just "json". A
# schema constrained to an ARRAY of annotation objects makes the bare-object
# answer (gemma3's favourite mistake) grammatically impossible.
RESPONSE_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "kle_nummer": {"type": "string"},
            "handlingsfacet": {"type": "string"},
            "begrundelse": {"type": "string"},
        },
        "required": ["kle_nummer", "begrundelse"],
    },
}

# Ticket 0013: at temperature 0 a small model repeats its first (wrong) answer
# verbatim even when the corrective message shows the exact skeleton to fill.
# A little entropy on the retry breaks the anchor; the contract is still
# enforced by validation, not by the model.
RETRY_TEMPERATURE = 0.3

# The model gets an excerpt of the document, not the whole thing: a municipal
# document can be tens of pages, and the retrieval already narrowed the field.
DOCUMENT_PROMPT_CHARS = 6000

# How much of each candidate's metadata is shown to the model. Enough to judge,
# short enough that 10 candidates fit any 4B model's context.
VEJLEDNING_PROMPT_CHARS = 300
STIKORD_PROMPT_ITEMS = 8

PROVIDERS = ("off", "ollama", "openai")

SYSTEM_PROMPT = (
    "Du er en dansk fagperson, der hjælper kommunale medarbejdere med at vælge "
    "den rigtige KLE-kode (Kommunernes fælles journalplan) for en sag eller et dokument.\n"
    "Du får en liste af kandidater, som en søgning allerede har fundet. Din opgave er at "
    "vurdere ALLE kandidaterne — du må hverken udelade nogen, tilføje nye eller opfinde "
    "et KLE-nummer.\n"
    "Svar KUN med gyldig JSON i præcis dette format, uden forklaring uden for JSON:\n"
    '[{"kle_nummer": "17.21.01", "handlingsfacet": "A26" eller null, '
    '"begrundelse": "kort dansk begrundelse"}]\n'
    "Der skal være præcis ét objekt per kandidat, med samme KLE-numre som listen. "
    "Begrundelsen er obligatorisk for hver eneste kandidat: skriv kort, hvorfor emnet "
    "passer på dokumentet — eller hvorfor det ikke gør. Rækkefølgen i dit svar ER "
    "din vurdering: placér den bedst passende kandidat først, derefter den "
    "næstbedste, og så fremdeles. Du må ikke vurdere, hvor sikker en kandidat er."
)

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
_THINK_RE = re.compile(r"<thought>.*?</thought>", re.IGNORECASE | re.DOTALL)


class LlmError(RuntimeError):
    """Any provider/parse failure; the caller degrades to retrieval-only mode."""


# ---------------------------------------------------------------------------
# Configuration (env only — never hardcode keys, AGENTS.md)
# ---------------------------------------------------------------------------


def active_provider(environ: Mapping[str, str] | None = None) -> str:
    """Return the configured provider, defaulting to ``off`` (ADR-0007).

    An unrecognised value degrades to ``off`` instead of raising: the product
    must stay useful when someone mistypes an env var.
    """
    env = environ if environ is not None else os.environ
    provider = (env.get("LLM_PROVIDER") or "off").strip().lower()
    return provider if provider in PROVIDERS else "off"


def ollama_host(environ: Mapping[str, str] | None = None) -> str:
    env = environ if environ is not None else os.environ
    return (env.get("OLLAMA_HOST") or DEFAULT_OLLAMA_HOST).rstrip("/")


def ollama_chat_model(environ: Mapping[str, str] | None = None) -> str:
    env = environ if environ is not None else os.environ
    return env.get("OLLAMA_CHAT_MODEL") or DEFAULT_OLLAMA_CHAT_MODEL


def openai_base_url(environ: Mapping[str, str] | None = None) -> str:
    env = environ if environ is not None else os.environ
    return (env.get("OPENAI_BASE_URL") or DEFAULT_OPENAI_BASE_URL).rstrip("/")


def openai_model(environ: Mapping[str, str] | None = None) -> str:
    env = environ if environ is not None else os.environ
    return env.get("OPENAI_CHAT_MODEL") or DEFAULT_OPENAI_MODEL


def openai_api_key(environ: Mapping[str, str] | None = None) -> str:
    env = environ if environ is not None else os.environ
    key = (env.get(DEFAULT_OPENAI_KEY_ENV) or "").strip()
    if not key:
        raise LlmError(
            f"LLM_PROVIDER=openai requires {DEFAULT_OPENAI_KEY_ENV} to be set "
            "(env only, see the tracked .env; if you switch to openai mode, "
            "keep the real key out of commits)"
        )
    return key


# ---------------------------------------------------------------------------
# Prompt construction (Danish content, English code)
# ---------------------------------------------------------------------------


def _one_line(value: Any) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def document_excerpt(text: str, max_chars: int = DOCUMENT_PROMPT_CHARS) -> str:
    """Return the part of a document that goes into the prompt.

    The beginning of a municipal document (case type, subject, first paragraphs)
    carries the classification signal; for long documents the middle would be
    mostly boilerplate. Truncation is explicit (``[...]``) so the model knows the
    text continues and does not invent an ending.
    """
    collapsed = " ".join((text or "").split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[:max_chars].rstrip() + " [...]"


def _facet_text(facets: Any) -> str:
    """Render ``handlingsfacetter`` as ``A26 Undervisning; A27 ...`` for the prompt."""
    if not isinstance(facets, Sequence) or isinstance(facets, (str, bytes)):
        return ""
    parts: list[str] = []
    for facet in facets:
        if isinstance(facet, Mapping):
            nr = _one_line(facet.get("nr"))
            titel = _one_line(facet.get("titel"))
            parts.append(f"{nr} {titel}".strip())
        else:
            parts.append(_one_line(facet))
    return "; ".join(part for part in parts if part)


def candidate_block(candidates: Sequence[Mapping[str, Any]], limit: int = CANDIDATE_LIMIT) -> str:
    """Render the retrieved candidates as numbered, line-per-candidate prompt text."""
    lines: list[str] = []
    for index, candidate in enumerate(list(candidates)[:limit], start=1):
        stikord = candidate.get("stikord") or []
        if isinstance(stikord, Sequence) and not isinstance(stikord, (str, bytes)):
            stikord_text = ", ".join(_one_line(item) for item in stikord[:STIKORD_PROMPT_ITEMS])
        else:
            stikord_text = _one_line(stikord)
        lines.append(
            "\n".join(
                part
                for part in (
                    f"{index}. KLE {candidate.get('kle_nummer')}: "
                    f"{_one_line(candidate.get('emne_titel'))}",
                    f"   Sti: {_one_line(candidate.get('hovedgruppe_titel'))} > "
                    f"{_one_line(candidate.get('gruppe_titel'))}",
                    f"   Vejledning: {_one_line(candidate.get('vejledning'))[:VEJLEDNING_PROMPT_CHARS]}"
                    if candidate.get("vejledning")
                    else "",
                    f"   Stikord: {stikord_text}" if stikord_text else "",
                    f"   Handlingsfacetter: {_facet_text(candidate.get('handlingsfacetter'))}"
                    if _facet_text(candidate.get("handlingsfacetter"))
                    else "",
                    "   (Udgået emne — vælg kun hvis intet aktivt emne passer.)"
                    if candidate.get("udgaar")
                    else "",
                )
                if part
            )
        )
        lines.append("")
    return "\n".join(lines).strip()


def build_messages(
    document_text: str,
    candidates: Sequence[Mapping[str, Any]],
    limit: int = CANDIDATE_LIMIT,
) -> list[dict[str, str]]:
    """Build the chat messages for one annotation request (ADR-0009)."""
    user_content = (
        "Dokumenttekst eller sag (uddrag):\n"
        f"{document_text.strip()}\n\n"
        f"Kandidater (højst {limit}, forhåndsudvalgt ved søgning — vurder alle):\n"
        f"{candidate_block(candidates, limit=limit)}\n\n"
        f"Vurder alle {limit} kandidater ovenfor. Du må kun bruge numre fra "
        "kandidatlisten, og du skal svare med præcis ét JSON-objekt per kandidat — "
        "med en begrundelse for hver. Begrundelsen må gerne sige, at emnet ikke "
        "passer. Angiv et handlingsfacet-nummer fra emnets handlingsfacetter, "
        "eller null hvis intet passer.\n"
        "Ranger kandidaterne i dit svar bedst først — rækkefølgen ER din vurdering. "
        "Svar kun med JSON-listen."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# Robust JSON parsing (models fence, chat, or prepend prose)
# ---------------------------------------------------------------------------


def extract_json(raw: str) -> Any:
    """Parse the model's JSON out of whatever wrapping it produced.

    Handles `````json`` fences, leading prose, ``<thought>`` blocks and a bare
    object where a list was requested. Raises :class:`LlmError` when nothing
    parses — the caller then falls back to retrieval-only suggestions.
    """
    if not raw or not raw.strip():
        raise LlmError("empty LLM response")

    text = _THINK_RE.sub(" ", raw).strip()
    text = _FENCE_RE.sub("", text).strip()

    for candidate_text in (text, _bracket_slice(text, "[", "]"), _bracket_slice(text, "{", "}")):
        if not candidate_text:
            continue
        try:
            return json.loads(candidate_text)
        except (json.JSONDecodeError, TypeError):
            continue
    raise LlmError(f"could not parse JSON from LLM response: {snippet(raw)}")


def _bracket_slice(text: str, opening: str, closing: str) -> str | None:
    """Return the outermost ``opening``..``closing`` slice of ``text``, if any."""
    start = text.find(opening)
    end = text.rfind(closing)
    if start == -1 or end == -1 or end <= start:
        return None
    return text[start : end + 1]


def snippet(text: str, max_chars: int = 200) -> str:
    """Shorten a string for an error message."""
    collapsed = " ".join(str(text).split())
    return collapsed[:max_chars] + ("..." if len(collapsed) > max_chars else "")


# ---------------------------------------------------------------------------
# Validation (the part that makes the contract safe)
# ---------------------------------------------------------------------------


def candidate_facet_numbers(candidate: Mapping[str, Any]) -> dict[str, str]:
    """Map upper-cased facet code -> the candidate's canonical spelling."""
    facets = candidate.get("handlingsfacetter")
    numbers: dict[str, str] = {}
    if isinstance(facets, Sequence) and not isinstance(facets, (str, bytes)):
        for facet in facets:
            if isinstance(facet, Mapping):
                nr = _one_line(facet.get("nr"))
            else:
                nr = _one_line(facet)
            if nr:
                numbers.setdefault(nr.upper(), nr)
    return numbers


def normalise_selection(
    parsed: Any,
    candidates: Sequence[Mapping[str, Any]],
    limit: int = CANDIDATE_LIMIT,
) -> list[dict[str, Any]]:
    """Validate the model's output against the candidate set (ADR-0009).

    Rules:
      * only ``kle_nummer`` values that were actually retrieved survive;
      * duplicates are dropped (first mention wins);
      * ``handlingsfacet`` must be a facet attached to that candidate, else
        ``None`` — a hallucinated facet is worse than no facet;
      * ``begrundelse`` becomes a stripped string or ``None`` (a missing reason
        is the caller's signal to demand a retry, ticket 0013).
      * a bare object is accepted as a one-item list (gemma3 sometimes returns
        the object form even when asked for a list).
    """
    if isinstance(parsed, Mapping):
        parsed = [parsed]
    if not isinstance(parsed, Sequence) or isinstance(parsed, (str, bytes)):
        return []

    by_number = {str(candidate.get("kle_nummer")): candidate for candidate in candidates}
    selection: list[dict[str, Any]] = []
    seen: set[str] = set()

    for item in parsed:
        if not isinstance(item, Mapping):
            continue
        kle_nummer = _one_line(item.get("kle_nummer"))
        if kle_nummer not in by_number or kle_nummer in seen:
            continue  # invented number or duplicate: drop silently (ADR-0003)

        facet = item.get("handlingsfacet")
        if isinstance(facet, Mapping):
            facet = facet.get("nr")
        # Keep the candidate's canonical spelling; unknown facets become null.
        handlingsfacet = candidate_facet_numbers(by_number[kle_nummer]).get(
            _one_line(facet).upper()
        )

        begrundelse = item.get("begrundelse")
        begrundelse_text = _one_line(begrundelse) or None

        seen.add(kle_nummer)
        selection.append(
            {
                "kle_nummer": kle_nummer,
                "handlingsfacet": handlingsfacet,
                "begrundelse": begrundelse_text,
            }
        )
        if len(selection) >= limit:
            break

    return selection


# ---------------------------------------------------------------------------
# Coverage: every candidate must be annotated, every annotation reasoned
# ---------------------------------------------------------------------------


def coverage_problem(
    selection: Sequence[Mapping[str, Any]],
    candidates: Sequence[Mapping[str, Any]],
) -> str | None:
    """Return a Danish description of what the model's answer is missing, or ``None``.

    An answer is complete when every candidate has exactly one entry with a
    non-empty ``begrundelse`` (ADR-0009, ticket 0013). Invented numbers are
    already gone by this point (dropped by :func:`normalise_selection`), so a
    missing candidate here also covers the "model answered off-list" case.
    """
    expected = [str(candidate.get("kle_nummer")) for candidate in candidates]
    annotated = {str(item.get("kle_nummer")) for item in selection}
    missing = [nr for nr in expected if nr not in annotated]
    unreasoned = [
        str(item.get("kle_nummer")) for item in selection if not item.get("begrundelse")
    ]
    if not missing and not unreasoned:
        return None
    parts: list[str] = []
    if missing:
        parts.append("dit svar manglede kandidaterne " + ", ".join(missing))
    if unreasoned:
        parts.append(
            "følgende kandidater manglede en begrundelse: " + ", ".join(unreasoned)
        )
    return "; ".join(parts) + "."


def correction_message(
    problem: str,
    candidates: Sequence[Mapping[str, Any]],
    selection: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """The Danish user message sent on a corrective retry (ticket 0013).

    Small models anchor on their previous (wrong) output at temperature 0, so
    naming the missing numbers is not enough — the retry hands them a complete
    JSON skeleton with the candidate numbers already filled in, and the only
    remaining job is writing the begrundelser.

    ``selection`` is the model's own validated answer from the failed attempt.
    When it is non-empty, the skeleton lists those numbers FIRST, in the order
    the model produced them, followed by the remaining candidates in the given
    candidate order: the answer array *is* the model's ranking (ADR-0010,
    ticket 0016), so the retry must not silently flatten it into retrieval
    order. With no usable selection the skeleton keeps the candidate order.
    """
    ordered_numbers = _skeleton_numbers(candidates, selection)
    skeleton = json.dumps(
        [
            {"kle_nummer": kle_nummer, "handlingsfacet": None, "begrundelse": "..."}
            for kle_nummer in ordered_numbers
        ],
        ensure_ascii=False,
    )
    return (
        f"Dit forrige svar kunne ikke bruges: {problem} "
        "Svar igen med gyldig JSON — præcis denne liste, hvor du udfylder hver "
        "begrundelse (og evt. et handlingsfacet-nummer fra emnets facetter) og "
        "IKKE ændrer KLE-numrene:\n"
        f"{skeleton}\n"
        "Behold rækkefølgen som vist — din rangering skal overleve dette svar.\n"
        "Ingen forklaring uden for JSON."
    )


def _skeleton_numbers(
    candidates: Sequence[Mapping[str, Any]],
    selection: Sequence[Mapping[str, Any]] | None,
) -> list[str]:
    """Numbers for the retry skeleton: the model's order first, then the rest."""
    remaining = [str(candidate.get("kle_nummer")) for candidate in candidates]
    numbers: list[str] = []
    for item in selection or []:
        number = str(item.get("kle_nummer"))
        if number in remaining and number not in numbers:
            numbers.append(number)
    numbers.extend(number for number in remaining if number not in numbers)
    return numbers


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


def chat_ollama(
    messages: list[dict[str, str]],
    *,
    client: Any = None,
    host: str | None = None,
    model: str | None = None,
    timeout: float = CHAT_TIMEOUT_SECONDS,
    temperature: float = 0.0,
) -> str:
    """Call Ollama's native chat endpoint and return the assistant text."""
    import httpx

    host = (host or ollama_host()).rstrip("/")
    model = model or ollama_chat_model()
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        # Ollama-specific: a JSON schema constrains the output grammar to an
        # array of annotation objects (ticket 0013) — valid AND correctly shaped.
        "format": RESPONSE_SCHEMA,
        "options": {"temperature": temperature, "num_ctx": OLLAMA_NUM_CTX},
    }

    own_client = client is None
    http = client or httpx.Client(timeout=timeout)
    try:
        response = http.post(f"{host}/api/chat", json=payload)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:  # noqa: BLE001 - normalised for the caller
        raise LlmError(f"ollama chat failed: {type(exc).__name__}: {exc}") from exc
    finally:
        if own_client:
            http.close()

    try:
        return str(data["message"]["content"])
    except (KeyError, TypeError) as exc:
        raise LlmError(f"unexpected ollama chat payload: {snippet(json.dumps(data))}") from exc


def chat_openai(
    messages: list[dict[str, str]],
    *,
    client: Any = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    timeout: float = CHAT_TIMEOUT_SECONDS,
) -> str:
    """Call an OpenAI-compatible ``/chat/completions`` endpoint (key from env only)."""
    import httpx

    base_url = (base_url or openai_base_url()).rstrip("/")
    model = model or openai_model()
    key = api_key or openai_api_key()
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0,
    }
    headers = {"Authorization": f"Bearer {key}"}

    own_client = client is None
    http = client or httpx.Client(timeout=timeout)
    try:
        response = http.post(f"{base_url}/chat/completions", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:  # noqa: BLE001 - normalised for the caller
        raise LlmError(f"openai chat failed: {type(exc).__name__}: {exc}") from exc
    finally:
        if own_client:
            http.close()

    try:
        return str(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise LlmError(f"unexpected openai chat payload: {snippet(json.dumps(data))}") from exc


def select_candidates(
    document_text: str,
    candidates: Sequence[Mapping[str, Any]],
    *,
    client: Any = None,
    provider: str | None = None,
    limit: int = CANDIDATE_LIMIT,
) -> list[dict[str, Any]]:
    """Full contract: prompt -> chat -> parse -> validate -> (retry once) -> validate.

    Returns one validated annotation per candidate, **in the model's own answer
    array order** — that order is the model's ranking, best first (ADR-0010,
    ticket 0016). The list is never reordered here: the caller maps the
    annotations onto the retrieval ranking AND uses the list order as the
    second presentation order (the vector-ordered suggestion list itself is
    untouchable, ADR-0009).
    Raises :class:`LlmError` when the answer is still incomplete after
    :data:`MAX_ATTEMPTS` attempts; the caller then falls back to the
    un-annotated retrieval ranking with a visible notice (ticket 0013).
    The one corrective retry preserves the model's order: its JSON skeleton
    lists the numbers the model already returned first, in the model's order.
    ``off`` is not a valid provider here — the caller must not call the LLM at
    all in off mode.
    """
    provider = provider or active_provider()
    if provider == "off":
        raise LlmError("select_candidates called with LLM_PROVIDER=off")
    if provider not in PROVIDERS:
        raise LlmError(f"unknown LLM provider: {provider}")

    shown = list(candidates)[:limit]
    if not shown:
        return []

    messages = build_messages(document_text, shown, limit=limit)
    problem: str | None = None
    raw_answer = ""
    selection: list[dict[str, Any]] = []

    for _attempt in range(MAX_ATTEMPTS):
        if problem is not None:  # corrective retry: show the model its mistake
            messages = [
                *messages,
                {"role": "assistant", "content": raw_answer},
                {
                    "role": "user",
                    # Pass the model's own order so the skeleton does not
                    # flatten its ranking into retrieval order (ticket 0016).
                    "content": correction_message(problem, shown, selection=selection),
                },
            ]

        if provider == "ollama":
            # Break the temperature-0 anchor on the corrective retry: the same
            # deterministic model would otherwise repeat its wrong answer.
            temperature = 0.0 if problem is None else RETRY_TEMPERATURE
            raw_answer = chat_ollama(messages, client=client, temperature=temperature)
        else:
            raw_answer = chat_openai(messages, client=client)

        try:
            parsed = extract_json(raw_answer)
        except LlmError as exc:
            problem = f"det var ikke gyldig JSON ({exc})"
            selection = []  # a parse failure carries no model order
            continue

        selection = normalise_selection(parsed, shown, limit=limit)
        problem = coverage_problem(selection, shown)
        if problem is None:
            return selection

    raise LlmError(
        "LLM did not return a complete annotation after "
        f"{MAX_ATTEMPTS} attempts: {problem}"
    )
