"""Unit tests for the LLM layer: structured output, parsing, provider forking.

No network: the Ollama and OpenAI-compatible clients are exercised through an
injected fake HTTP client, which is the same seam the app uses in tests
(ticket 0001 b — AI-off mode is the default, but the contract still has to hold).
"""

from __future__ import annotations

import json

import pytest

import llm


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class RecordingClient:
    """Minimal httpx.Client stand-in that records the request it was given."""

    def __init__(self, payload, status_code: int = 200):
        self.payload = payload
        self.status_code = status_code
        self.requests: list[dict] = []
        self.closed = False

    def post(self, url, json=None, headers=None, **kwargs):
        self.requests.append({"url": url, "json": json, "headers": headers or {}})
        return FakeResponse(self.payload, self.status_code)

    def close(self):
        self.closed = True


CANDIDATES = [
    {
        "kle_nummer": "17.21.01",
        "emne_titel": "Skolebuskørsel",
        "hovedgruppe_titel": "Folkeskoleundervisning",
        "gruppe_titel": "Befordring af elever",
        "vejledning": "Emnet dækker sager om bestilling af ruter og klager over chauffør.",
        "stikord": ["skolebus, befordring", "Skolebuskørsel [=Emne]"],
        "handlingsfacetter": [{"nr": "A26", "titel": "Procedurer mv."}],
        "udgaar": False,
        "relevans": 0.12,
    },
    {
        "kle_nummer": "17.22.01",
        "emne_titel": "Budgetopfølgning",
        "hovedgruppe_titel": "Folkeskoleundervisning",
        "gruppe_titel": "Skolens økonomi",
        "vejledning": None,
        "stikord": ["budget & regnskab"],
        "handlingsfacetter": [{"nr": "Ø34", "titel": "Budget og regnskab"}],
        "udgaar": True,
        "relevans": 0.44,
    },
]


# ---------------------------------------------------------------------------
# Configuration (env only)
# ---------------------------------------------------------------------------


def test_active_provider_defaults_to_off(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert llm.active_provider() == "off"


def test_active_provider_reads_env_case_insensitively():
    assert llm.active_provider({"LLM_PROVIDER": "Ollama"}) == "ollama"
    assert llm.active_provider({"LLM_PROVIDER": "openai"}) == "openai"


def test_active_provider_degrades_on_unknown_value():
    # A typo must not break the product (ADR-0007: always useful).
    assert llm.active_provider({"LLM_PROVIDER": "gpt-9"}) == "off"


def test_hosts_and_models_have_defaults_and_trim_slashes():
    assert llm.ollama_host({}) == llm.DEFAULT_OLLAMA_HOST
    assert llm.ollama_host({"OLLAMA_HOST": "http://ollama:11434/"}) == "http://ollama:11434"
    assert llm.ollama_chat_model({}) == "gemma3:4b"
    assert llm.ollama_chat_model({"OLLAMA_CHAT_MODEL": "llama3"}) == "llama3"
    assert llm.openai_base_url({}) == "https://api.openai.com/v1"
    assert llm.openai_base_url({"OPENAI_BASE_URL": "http://local:8000/v1/"}) == "http://local:8000/v1"


def test_openai_api_key_must_come_from_env():
    with pytest.raises(llm.LlmError):
        llm.openai_api_key({"OPENAI_API_KEY": "   "})
    assert llm.openai_api_key({"OPENAI_API_KEY": "sk-test"}) == "sk-test"


# ---------------------------------------------------------------------------
# Prompt construction (Danish content, no invented candidates)
# ---------------------------------------------------------------------------


def test_document_excerpt_truncates_and_marks_truncation():
    assert llm.document_excerpt("  kort   dokument ") == "kort dokument"
    long_text = "ord " * 5000
    excerpt = llm.document_excerpt(long_text, max_chars=100)
    assert excerpt.endswith("[...]")
    assert len(excerpt) <= 100 + len(" [...]")


def test_candidate_block_renders_numbers_titles_and_facets():
    block = llm.candidate_block(CANDIDATES)
    assert "KLE 17.21.01: Skolebuskørsel" in block
    assert "Sti: Folkeskoleundervisning > Befordring af elever" in block
    assert "A26 Procedurer mv." in block
    assert "skolebus, befordring" in block


def test_candidate_block_marks_udgaar_and_respects_limit():
    block = llm.candidate_block(CANDIDATES)
    assert "Udgået emne" in block
    limited = llm.candidate_block(CANDIDATES, limit=1)
    assert "17.21.01" in limited and "17.22.01" not in limited


def test_build_messages_has_system_and_user_with_document_and_candidates():
    messages = llm.build_messages("Klage over skolebussen", CANDIDATES)
    assert [message["role"] for message in messages] == ["system", "user"]
    assert "KLE" in messages[0]["content"]
    assert "Klage over skolebussen" in messages[1]["content"]
    assert "17.21.01" in messages[1]["content"]
    # The model is told its output shape explicitly (ticket 0005).
    assert "begrundelse" in messages[0]["content"]


# ---------------------------------------------------------------------------
# Robust JSON parsing
# ---------------------------------------------------------------------------


def test_extract_json_bare_array():
    parsed = llm.extract_json('[{"kle_nummer": "17.21.01"}]')
    assert parsed == [{"kle_nummer": "17.21.01"}]


def test_extract_json_strips_markdown_fences():
    raw = '```json\n[{"kle_nummer": "17.21.01"}]\n```'
    assert llm.extract_json(raw) == [{"kle_nummer": "17.21.01"}]


def test_extract_json_ignores_surrounding_prose():
    raw = 'Her er resultatet:\n[{"kle_nummer": "17.21.01"}]\nGod fornøjelse.'
    assert llm.extract_json(raw) == [{"kle_nummer": "17.21.01"}]


def test_extract_json_accepts_object_instead_of_list():
    raw = '{"kle_nummer": "17.21.01"}'
    assert llm.extract_json(raw) == {"kle_nummer": "17.21.01"}


def test_extract_json_ignores_thought_blocks():
    raw = '<thought>overvejer...</thought>[{"kle_nummer": "17.21.01"}]'
    assert llm.extract_json(raw) == [{"kle_nummer": "17.21.01"}]


@pytest.mark.parametrize("raw", ["", "   ", "jeg kan ikke svare", "[ikke json]"])
def test_extract_json_raises_on_garbage(raw):
    with pytest.raises(llm.LlmError):
        llm.extract_json(raw)


# ---------------------------------------------------------------------------
# Validation: only retrieved candidates survive
# ---------------------------------------------------------------------------


def test_normalise_selection_keeps_valid_items_in_model_order():
    parsed = [
        {"kle_nummer": "17.22.01", "handlingsfacet": "Ø34", "begrundelse": "  Budgetsag.  "},
        {"kle_nummer": "17.21.01", "handlingsfacet": None, "begrundelse": "Skolebus."},
    ]
    selection = llm.normalise_selection(parsed, CANDIDATES)
    assert [item["kle_nummer"] for item in selection] == ["17.22.01", "17.21.01"]
    assert selection[0]["handlingsfacet"] == "Ø34"
    assert selection[0]["begrundelse"] == "Budgetsag."


def test_normalise_selection_drops_invented_kle_numbers():
    parsed = [{"kle_nummer": "99.99.99", "begrundelse": "opdigtet"}]
    assert llm.normalise_selection(parsed, CANDIDATES) == []


def test_normalise_selection_drops_duplicates():
    parsed = [{"kle_nummer": "17.21.01"}, {"kle_nummer": "17.21.01"}]
    assert len(llm.normalise_selection(parsed, CANDIDATES)) == 1


def test_normalise_selection_nulls_a_facet_the_emne_does_not_have():
    # A26 belongs to 17.21.01, not to 17.22.01 — the model must not invent it.
    parsed = [{"kle_nummer": "17.22.01", "handlingsfacet": "A26", "begrundelse": "x"}]
    selection = llm.normalise_selection(parsed, CANDIDATES)
    assert selection[0]["handlingsfacet"] is None
    assert selection[0]["begrundelse"] == "x"


def test_normalise_selection_accepts_facet_as_object_and_lowercase():
    parsed = [{"kle_nummer": "17.21.01", "handlingsfacet": {"nr": "a26"}}]
    assert llm.normalise_selection(parsed, CANDIDATES)[0]["handlingsfacet"] == "A26"


def test_normalise_selection_handles_object_root_and_missing_begrundelse():
    parsed = {"kle_nummer": "17.21.01"}
    selection = llm.normalise_selection(parsed, CANDIDATES)
    assert selection == [
        {"kle_nummer": "17.21.01", "handlingsfacet": None, "begrundelse": None}
    ]


def test_normalise_selection_ignores_non_dict_items_and_caps_limit():
    parsed = ["17.21.01", {"kle_nummer": "17.21.01"}, {"kle_nummer": "17.22.01"}]
    assert len(llm.normalise_selection(parsed, CANDIDATES, limit=1)) == 1


# ---------------------------------------------------------------------------
# Providers (fake HTTP client)
# ---------------------------------------------------------------------------


def test_chat_ollama_posts_the_native_chat_payload():
    client = RecordingClient({"message": {"content": "[]"}})
    content = llm.chat_ollama(
        [{"role": "user", "content": "hej"}],
        client=client,
        host="http://ollama:11434",
        model="gemma3:4b",
    )
    assert content == "[]"
    request = client.requests[0]
    assert request["url"] == "http://ollama:11434/api/chat"
    assert request["json"]["model"] == "gemma3:4b"
    assert request["json"]["stream"] is False
    assert request["json"]["format"] == "json"
    assert request["json"]["messages"] == [{"role": "user", "content": "hej"}]


def test_chat_ollama_raises_llm_error_on_http_failure():
    client = RecordingClient({"error": "boom"}, status_code=500)
    with pytest.raises(llm.LlmError):
        llm.chat_ollama([{"role": "user", "content": "hej"}], client=client, host="http://x")


def test_chat_ollama_raises_on_unexpected_payload():
    client = RecordingClient({"unexpected": True})
    with pytest.raises(llm.LlmError):
        llm.chat_ollama([{"role": "user", "content": "hej"}], client=client, host="http://x")


def test_chat_openai_posts_completions_with_bearer_key():
    client = RecordingClient({"choices": [{"message": {"content": "[]"}}]})
    content = llm.chat_openai(
        [{"role": "user", "content": "hej"}],
        client=client,
        base_url="https://api.example.com/v1",
        model="gpt-test",
        api_key="sk-test",
    )
    assert content == "[]"
    request = client.requests[0]
    assert request["url"] == "https://api.example.com/v1/chat/completions"
    assert request["headers"]["Authorization"] == "Bearer sk-test"
    assert request["json"]["model"] == "gpt-test"
    assert request["json"]["temperature"] == 0


def test_chat_openai_requires_a_key_before_calling():
    client = RecordingClient({"choices": [{"message": {"content": "[]"}}]})
    with pytest.raises(llm.LlmError):
        llm.chat_openai([{"role": "user", "content": "x"}], client=client, api_key=None)
    assert client.requests == []


def test_chat_openai_raises_on_unexpected_payload():
    client = RecordingClient({"choices": []})
    with pytest.raises(llm.LlmError):
        llm.chat_openai(
            [{"role": "user", "content": "x"}], client=client, api_key="sk-test"
        )


# ---------------------------------------------------------------------------
# End-to-end contract
# ---------------------------------------------------------------------------


def test_select_candidates_parses_and_validates_a_fenced_answer():
    answer = json.dumps(
        [{"kle_nummer": "17.21.01", "handlingsfacet": "A26", "begrundelse": "Skolebuskørsel."}]
    )
    client = RecordingClient({"message": {"content": f"```json\n{answer}\n```"}})
    selection = llm.select_candidates("Klage over skolebussen", CANDIDATES, client=client, provider="ollama")
    assert selection == [
        {"kle_nummer": "17.21.01", "handlingsfacet": "A26", "begrundelse": "Skolebuskørsel."}
    ]


def test_select_candidates_filters_invented_numbers_end_to_end():
    client = RecordingClient(
        {"message": {"content": '[{"kle_nummer": "01.02.03", "begrundelse": "opdigt"}]'}}
    )
    assert llm.select_candidates("noget", CANDIDATES, client=client, provider="ollama") == []


def test_select_candidates_refuses_to_run_in_off_mode():
    with pytest.raises(llm.LlmError):
        llm.select_candidates("noget", CANDIDATES, provider="off")


def test_select_candidates_without_candidates_makes_no_call():
    client = RecordingClient({"message": {"content": "[]"}})
    assert llm.select_candidates("noget", [], client=client, provider="ollama") == []
    assert client.requests == []


def test_select_candidates_openai_path(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    client = RecordingClient(
        {"choices": [{"message": {"content": '[{"kle_nummer": "17.22.01"}]'}}]}
    )
    selection = llm.select_candidates(
        "budget", CANDIDATES, client=client, provider="openai", limit=5
    )
    assert selection[0]["kle_nummer"] == "17.22.01"
    assert client.requests[0]["url"].endswith("/chat/completions")
