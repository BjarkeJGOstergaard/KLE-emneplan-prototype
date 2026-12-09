"""Entrypoint helper: make sure the Ollama chat model is installed (ADR-0007).

The Ollama service never auto-pulls a model, so with ``LLM_PROVIDER=ollama`` the
first ``POST /api/chat`` on a fresh clone would 404 (``model 'gemma3:4b' not
found``) and every suggestion would silently degrade to the un-annotated list.
This script pulls the chat model once, at startup, so `docker compose up` stays
unattended in that mode.

Deliberately thin and non-fatal:

* it is silent (and does nothing) unless ``LLM_PROVIDER`` resolves to ``ollama``
  — ``off`` and ``openai`` produce no log noise at all;
* it exits 1 on a failed pull, and the entrypoint only echoes a note: the
  runtime fallback in :mod:`llm` keeps the list usable with a visible notice, so
  a missing chat model must never stop the container.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# `python scripts/ensure_chat_model.py` puts backend/scripts on sys.path; the
# shared modules live one level up (same handling as scripts/wait_for_db.py).
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import llm  # noqa: E402  (path set up above)
from ollama_admin import OllamaModelError, ensure_model  # noqa: E402  (path set up above)


def ensure_chat_model(*, environ=None, log=print) -> int:
    """Return 0 when no pull was needed/succeeded or the provider is not ollama, else 1."""
    env = os.environ if environ is None else environ
    if llm.active_provider(env) != "ollama":
        return 0

    host = llm.ollama_host(env)
    model = llm.ollama_chat_model(env)
    log(f"[entrypoint] ensure chat model {model} (pull if missing)")
    try:
        ensure_model(host, model, log=log)
    except OllamaModelError as exc:
        log(f"[entrypoint] chat model {model} unavailable: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(ensure_chat_model())
