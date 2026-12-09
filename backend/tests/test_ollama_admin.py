"""Unit tests for the Ollama model-install gate (fresh clone = empty model store).

No network and no Ollama: the helper is exercised through a fake httpx client
that answers ``GET /api/tags`` and streams ``POST /api/pull`` NDJSON progress,
which is the same seam style as ``tests/test_llm.py``. The model-ensurer
wrappers are tested against the imported seam (:func:`ensure_models.ensure_model`)
so the env/provider branching is checked without a pull.
"""

from __future__ import annotations

import contextlib
import json as jsonlib

import pytest

import ollama_admin
from ollama_admin import OllamaModelError, ensure_model


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, payload=None, status_code: int = 200, lines=None):
        self._payload = payload
        self.status_code = status_code
        self._lines = lines

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_lines(self):
        for line in self._lines or []:
            yield line


class RecordingClient:
    """Minimal httpx.Client stand-in: ``get`` for tags, ``stream`` for the pull.

    ``tags`` is the payload of ``GET /api/tags``; ``pull_lines`` is the NDJSON
    body of ``POST /api/pull`` (strings, or dicts that get serialised).
    """

    def __init__(
        self,
        *,
        tags=None,
        pull_lines=None,
        tags_status: int = 200,
        pull_status: int = 200,
        tags_error: Exception | None = None,
    ):
        self.tags = {"models": []} if tags is None else tags
        self.pull_lines = pull_lines or []
        self.tags_status = tags_status
        self.pull_status = pull_status
        self.tags_error = tags_error
        self.requests: list[dict] = []
        self.closed = False

    # -- tags -------------------------------------------------------------
    def get(self, url, timeout=None, **kwargs):
        self.requests.append({"method": "GET", "url": url, "timeout": timeout})
        if self.tags_error is not None:
            raise self.tags_error
        return FakeResponse(self.tags, self.tags_status)

    # -- pull -------------------------------------------------------------
    @contextlib.contextmanager
    def stream(self, method, url, json=None, timeout=None, **kwargs):
        self.requests.append(
            {"method": method, "url": url, "json": json, "timeout": timeout}
        )
        lines = [
            line if isinstance(line, str) else jsonlib.dumps(line) for line in self.pull_lines
        ]
        yield FakeResponse(None, self.pull_status, lines)

    def close(self):
        self.closed = True

    # -- helpers ----------------------------------------------------------
    def pulls(self) -> list[dict]:
        return [request for request in self.requests if request["method"] == "POST"]


def pull_progress_lines(percentages=(0, 10, 40, 60, 90)) -> list[dict]:
    """A realistic pull stream: manifest, downloads, verification, success."""
    lines: list[dict] = [{"status": "pulling manifest"}]
    for percent in percentages:
        lines.append(
            {
                "status": "downloading",
                "digest": "sha256:abc",
                "total": 1_200_000_000,
                "completed": int(1_200_000_000 * percent / 100),
            }
        )
    lines.extend(
        [
            {"status": "verifying sha256 digest"},
            {"status": "writing manifest"},
            {"status": "success"},
        ]
    )
    return lines


HOST = "http://ollama:11434"


# ---------------------------------------------------------------------------
# Warm path: the model is already there
# ---------------------------------------------------------------------------


def test_ensure_model_is_a_no_op_when_the_model_is_installed():
    client = RecordingClient(tags={"models": [{"name": "bge-m3:latest", "model": "bge-m3:latest"}]})
    logs: list[str] = []

    pulled = ensure_model(HOST, "bge-m3", client=client, log=logs.append)

    assert pulled is False
    # The fast path is one tags request and nothing else: no download.
    assert client.pulls() == []
    assert [request["url"] for request in client.requests] == [f"{HOST}/api/tags"]
    assert any("already installed" in line for line in logs)


def test_ensure_model_matches_the_implicit_latest_tag():
    # GET /api/tags reports "gemma3:4b" for a model pulled as "gemma3:4b"; a bare
    # name must compare equal to its :latest form or every start re-pulls.
    client = RecordingClient(tags={"models": [{"model": "gemma3:4b"}]})
    assert ensure_model(HOST, "gemma3:4b", client=client, log=lambda *_: None) is False
    assert client.pulls() == []

    client = RecordingClient(tags={"models": [{"name": "bge-m3:latest"}]})
    assert ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None) is False
    assert client.pulls() == []


def test_ensure_model_ignores_unrelated_installed_models():
    client = RecordingClient(
        tags={"models": [{"name": "llama3:8b"}, {"name": "nomic-embed-text:latest"}]},
        pull_lines=pull_progress_lines(),
    )
    assert ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None) is True
    assert [request["json"] for request in client.pulls()] == [{"name": "bge-m3"}]


def test_ensure_model_does_not_close_an_injected_client():
    client = RecordingClient(tags={"models": [{"name": "bge-m3:latest"}]})
    ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None)
    assert client.closed is False


# ---------------------------------------------------------------------------
# Cold path: the model has to be pulled
# ---------------------------------------------------------------------------


def test_ensure_model_pulls_a_missing_model_and_reads_the_success_line():
    client = RecordingClient(pull_lines=pull_progress_lines())
    logs: list[str] = []

    pulled = ensure_model(HOST, "bge-m3", client=client, log=logs.append)

    assert pulled is True
    pull_requests = client.pulls()
    assert len(pull_requests) == 1
    assert pull_requests[0]["url"] == f"{HOST}/api/pull"
    assert pull_requests[0]["json"] == {"name": "bge-m3"}
    # A 1.2 GB download cannot run under the short tags timeout.
    assert pull_requests[0]["timeout"] == ollama_admin.PULL_TIMEOUT_SECONDS
    assert logs[-1].endswith("model bge-m3 ready")


def test_ensure_model_logs_sparse_progress_not_every_line():
    client = RecordingClient(pull_lines=pull_progress_lines(percentages=(0, 5, 10, 15, 30, 55, 80, 99)))
    logs: list[str] = []
    ensure_model(HOST, "bge-m3", client=client, log=logs.append)

    progress = [line for line in logs if "%" in line]
    # One line per crossed 25% bucket, never one line per NDJSON event.
    assert progress == [
        "[ollama] pull bge-m3: 0%",
        "[ollama] pull bge-m3: 30%",
        "[ollama] pull bge-m3: 55%",
        "[ollama] pull bge-m3: 80%",
    ]
    assert any("pulling manifest" in line for line in logs)
    assert any("verifying sha256 digest" in line for line in logs)


def test_ensure_model_passes_the_ndjson_stream_json_lines():
    # Guards against "just call response.json()": the payload is newline-delimited.
    client = RecordingClient(
        pull_lines=[
            jsonlib.dumps({"status": "pulling manifest"}),
            "",
            jsonlib.dumps({"status": "success"}),
        ]
    )
    assert ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None) is True


def test_ensure_model_uses_a_short_timeout_for_the_tags_check():
    client = RecordingClient(tags={"models": [{"name": "bge-m3:latest"}]})
    ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None)
    assert client.requests[0]["timeout"] == ollama_admin.TAGS_TIMEOUT_SECONDS


# ---------------------------------------------------------------------------
# Failures: one clear English exception, the caller decides what to do
# ---------------------------------------------------------------------------


def test_ensure_model_raises_on_an_error_line_inside_the_stream():
    client = RecordingClient(
        pull_lines=[
            {"status": "pulling manifest"},
            {"error": "pull model manifest: file does not exist"},
        ]
    )
    with pytest.raises(OllamaModelError, match="file does not exist"):
        ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None)


def test_ensure_model_raises_on_a_non_200_pull_response():
    client = RecordingClient(
        pull_lines=[{"error": "model 'bge-m3' not found"}], pull_status=404
    )
    with pytest.raises(OllamaModelError, match="HTTP 404"):
        ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None)


def test_ensure_model_raises_when_the_stream_ends_without_success():
    client = RecordingClient(pull_lines=[{"status": "pulling manifest"}])
    with pytest.raises(OllamaModelError, match="without a success line"):
        ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None)


def test_ensure_model_raises_when_ollama_is_unreachable():
    client = RecordingClient(tags_error=ConnectionError("connection refused"))
    with pytest.raises(OllamaModelError, match="could not list Ollama models"):
        ensure_model(HOST, "bge-m3", client=client, log=lambda *_: None)
    assert client.pulls() == []


def test_ensure_model_rejects_an_empty_model_name():
    client = RecordingClient()
    with pytest.raises(OllamaModelError):
        ensure_model(HOST, "", client=client, log=lambda *_: None)
    assert client.requests == []


# ---------------------------------------------------------------------------
# Health-check seam: is_installed (tags check, no pull)
# ---------------------------------------------------------------------------


def test_is_installed_is_true_when_the_model_is_listed():
    client = RecordingClient(tags={"models": [{"name": "bge-m3:latest"}]})
    assert ollama_admin.is_installed(HOST, "bge-m3", client=client) is True
    assert client.pulls() == []


def test_is_installed_is_false_when_the_model_is_missing():
    client = RecordingClient(tags={"models": [{"name": "llama3:8b"}]})
    assert ollama_admin.is_installed(HOST, "bge-m3", client=client) is False
    assert client.pulls() == []


def test_is_installed_raises_when_ollama_is_unreachable():
    client = RecordingClient(tags_error=ConnectionError("connection refused"))
    with pytest.raises(OllamaModelError, match="could not list Ollama models"):
        ollama_admin.is_installed(HOST, "bge-m3", client=client)
    assert client.pulls() == []


# ---------------------------------------------------------------------------
# Entrypoint wrapper: scripts/ensure_models.py
# ---------------------------------------------------------------------------


def test_chat_model_gate_is_silent_for_non_ollama_providers(monkeypatch):
    from scripts import ensure_models as gate

    def unexpected(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("no pull may be attempted outside ollama mode")

    monkeypatch.setattr(gate, "ensure_model", unexpected)
    logs: list[str] = []

    for provider in ("off", "", "openai", "mistyped"):
        assert gate.ensure_chat_model(environ={"LLM_PROVIDER": provider}, log=logs.append) == 0
    # "mistyped" degrades to off, so no call and no log line at all.
    assert logs == []


def test_chat_model_gate_pulls_for_the_ollama_provider(monkeypatch):
    from scripts import ensure_models as gate

    calls: list[tuple[str, str]] = []

    def fake_ensure(host, model, **kwargs):
        calls.append((host, model))
        return True

    monkeypatch.setattr(gate, "ensure_model", fake_ensure)
    logs: list[str] = []

    code = gate.ensure_chat_model(
        environ={
            "LLM_PROVIDER": "Ollama",  # provider resolution is case-insensitive
            "OLLAMA_HOST": "http://ollama:11434",
            "OLLAMA_CHAT_MODEL": "gemma3:4b",
        },
        log=logs.append,
    )

    assert code == 0
    assert calls == [("http://ollama:11434", "gemma3:4b")]
    assert any("ensure chat model gemma3:4b" in line for line in logs)


def test_chat_model_gate_uses_the_code_defaults_without_env(monkeypatch):
    from scripts import ensure_models as gate

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        gate, "ensure_model", lambda host, model, **kwargs: calls.append((host, model)) or False
    )

    assert gate.ensure_chat_model(environ={"LLM_PROVIDER": "ollama"}, log=lambda *_: None) == 0
    assert calls == [("http://localhost:11434", "gemma3:4b")]


def test_chat_model_gate_reports_a_failed_pull_without_raising(monkeypatch):
    from scripts import ensure_models as gate

    def failing_ensure(host, model, **kwargs):
        raise OllamaModelError("ollama pull gemma3:4b failed (HTTP 404): not found")

    monkeypatch.setattr(gate, "ensure_model", failing_ensure)
    logs: list[str] = []

    code = gate.ensure_chat_model(environ={"LLM_PROVIDER": "ollama"}, log=logs.append)

    assert code == 1  # the entrypoint echoes the degradation note, uvicorn still starts
    assert any("chat model gemma3:4b unavailable" in line for line in logs)


def test_embed_model_gate_ensures_the_embed_model_in_every_mode(monkeypatch):
    from scripts import ensure_models as gate

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        gate, "ensure_model", lambda host, model, **kwargs: calls.append((host, model)) or False
    )

    for provider in ("off", "openai", "ollama", ""):
        assert gate.ensure_embed_model(environ={"LLM_PROVIDER": provider}, log=lambda *_: None) == 0

    # The embedding model is needed in every mode, so exactly one call per mode.
    assert calls == [("http://localhost:11434", "bge-m3")] * 4


def test_embed_model_gate_uses_the_code_default_and_env_override(monkeypatch):
    from scripts import ensure_models as gate

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        gate, "ensure_model", lambda host, model, **kwargs: calls.append((host, model)) or False
    )

    assert gate.ensure_embed_model(environ={}, log=lambda *_: None) == 0
    assert gate.ensure_embed_model(environ={"EMBED_MODEL": "custom-embed"}, log=lambda *_: None) == 0

    assert calls == [
        ("http://localhost:11434", "bge-m3"),
        ("http://localhost:11434", "custom-embed"),
    ]


def test_ensure_models_ensures_embed_in_every_mode_and_chat_only_in_ollama(monkeypatch):
    from scripts import ensure_models as gate

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        gate, "ensure_model", lambda host, model, **kwargs: calls.append((host, model)) or False
    )

    for provider in ("off", "openai", "ollama"):
        assert gate.ensure_models(environ={"LLM_PROVIDER": provider}, log=lambda *_: None) == 0

    # Embed model once per mode; the chat model only in ollama mode.
    assert calls == [
        ("http://localhost:11434", "bge-m3"),
        ("http://localhost:11434", "bge-m3"),
        ("http://localhost:11434", "bge-m3"),
        ("http://localhost:11434", "gemma3:4b"),
    ]


def test_ensure_models_reports_a_failed_embed_pull_without_raising(monkeypatch):
    from scripts import ensure_models as gate

    def failing_embed(host, model, **kwargs):
        if model != "gemma3:4b":
            raise OllamaModelError("ollama pull bge-m3 failed (HTTP 404): not found")
        return False

    monkeypatch.setattr(gate, "ensure_model", failing_embed)
    logs: list[str] = []

    code = gate.ensure_models(environ={"LLM_PROVIDER": "ollama"}, log=logs.append)

    assert code == 1  # the entrypoint echoes the degradation note, uvicorn still starts
    assert any("embed model bge-m3 unavailable" in line for line in logs)
