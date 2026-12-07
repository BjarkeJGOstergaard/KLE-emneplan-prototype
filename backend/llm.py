"""LLM layer: the structured-output contract (ticket 0005, ADR-0007).

The LLM has exactly one job here: **choose among retrieved candidates**. It never
searches, never ranks beyond reordering the candidates it was given, and never
reports a relevance score — ``relevans`` is always the retrieval vector distance
(ADR-0003, ADR-0007).

Contract (ticket 0005)
----------------------
Input : the document text (or representative query chunks) plus the top-10
        retrieved candidates with their metadata.
Output: STRICT JSON, a list of
        ``[{"kle_nummer": "17.21.01", "handlingsfacet": "A26" | null,
            "begrundelse": "<Danish sentence>"}]``
        Anything the model returns that is not in the candidate set, or whose
        ``handlingsfacet`` is not attached to that candidate, is dropped /
        nulled by :func:`normalise_selection` — the caller can trust the shape.
Fallback: JSON parse failure is not an error path for the user. The caller
        falls back to the retrieval ranking without reasoning, preserving
        ADR-0007's "always useful" promise.

Providers (ADR-0007)
--------------------
``ollama`` -> ``POST {OLLAMA_HOST}/api/chat`` with ``OLLAMA_CHAT_MODEL``.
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

CHAT_TIMEOUT_SECONDS = 120.0  # local 4B models on CPU are slow; be patient

# Ticket 0005: the prompt lists the top-10 retrieved candidates and the model may
# only select among them.
CANDIDATE_LIMIT = 10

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
    "Du må KUN vælge blandt de kandidater, du får udleveret. Du må aldrig opfinde "
    "et KLE-nummer, og du må ikke vurdere, hvor sikker en kandidat er.\n"
    "Svar KUN med gyldig JSON i præcis dette format, uden forklaring uden for JSON:\n"
    '[{"kle_nummer": "17.21.01", "handlingsfacet": "A26" eller null, '
    '"begrundelse": "kort begrundelse på dansk"}]\n'
    "Rækkefølgen skal være den bedste kandidat først."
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
            "(env only, see .env.example)"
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
    """Build the chat messages for one selection request (ticket 0005)."""
    user_content = (
        "Dokumenttekst eller sag (uddrag):\n"
        f"{document_text.strip()}\n\n"
        f"Kandidater (højst {limit}, forhåndsudvalgt ved søgning — vælg kun blandt disse):\n"
        f"{candidate_block(candidates, limit=limit)}\n\n"
        "Vælg de KLE-numre, der passer bedst på dokumentet. Du må kun bruge numre "
        "fra kandidatlisten ovenfor. Angiv et handlingsfacet-nummer fra emnets "
        "handlingsfacetter, eller null hvis intet passer.\n"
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
    """Validate the model's output against the candidate set (ticket 0005).

    Rules:
      * only ``kle_nummer`` values that were actually retrieved survive;
      * duplicates are dropped (first mention wins, so the model's order holds);
      * ``handlingsfacet`` must be a facet attached to that candidate, else
        ``None`` — a hallucinated facet is worse than no facet;
      * ``begrundelse`` becomes a stripped string or ``None``.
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
# Providers
# ---------------------------------------------------------------------------


def chat_ollama(
    messages: list[dict[str, str]],
    *,
    client: Any = None,
    host: str | None = None,
    model: str | None = None,
    timeout: float = CHAT_TIMEOUT_SECONDS,
) -> str:
    """Call Ollama's native chat endpoint and return the assistant text."""
    import httpx

    host = (host or ollama_host()).rstrip("/")
    model = model or ollama_chat_model()
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        # Ollama-specific: asks the runtime to constrain output to valid JSON.
        "format": "json",
        "options": {"temperature": 0},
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
    """Full contract: prompt -> chat -> parse -> validate.

    Returns the validated selection in the model's order. Raises :class:`LlmError`
    on any provider or parse failure; the caller falls back to the retrieval
    ranking (ticket 0005). ``off`` is not a valid provider here — the caller must
    not call the LLM at all in off mode.
    """
    provider = provider or active_provider()
    if provider == "off":
        raise LlmError("select_candidates called with LLM_PROVIDER=off")
    if provider not in PROVIDERS:
        raise LlmError(f"unknown LLM provider: {provider}")
    if not candidates:
        return []

    messages = build_messages(document_text, candidates, limit=limit)
    if provider == "ollama":
        raw = chat_ollama(messages, client=client)
    else:
        raw = chat_openai(messages, client=client)

    return normalise_selection(extract_json(raw), candidates, limit=limit)
