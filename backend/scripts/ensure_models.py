"""Entrypoint helper: make sure the Ollama models the app needs are installed.

Two stores with different lifetimes created the bug this fixes: the pgvector
``db-data`` Docker volume (keyed to the compose project/folder) survives a
delete + re-clone, while the ``.ollama-data`` bind mount lives *inside* the
folder and is wiped empty by a fresh ``git clone``. When the database reports
ingestion ``done`` but the model store is empty, ``scripts/ingest_kle.py`` skips
entirely — including its ``ensure_model(..., EMBED_MODEL)`` call — and every
query embedding then 404s ``model 'bge-m3' not found`` while ``/api/health``
still reports ``ok``.

So this script runs at startup and ensures the models, reusing
:func:`ollama_admin.ensure_model` (tags check + streaming pull, ADR-0008):

* the embedding model ``EMBED_MODEL`` (default ``bge-m3``) is ensured
  **unconditionally** — queries always embed, in every AI mode, so unlike the
  chat model it must not be gated on ``LLM_PROVIDER``;
* the chat model is additionally ensured when ``LLM_PROVIDER=ollama``, keeping
  the old ``ensure_chat_model.py`` behaviour (silent no-op in ``off``/``openai``).

Deliberately non-fatal (ADR-0007/0009): a failed pull returns 1, the entrypoint
only echoes a note, the container still starts, and ``/api/health`` reports
``degraded`` with an ``embed_model_status`` reason instead of a silent 503.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# `python scripts/ensure_models.py` puts backend/scripts on sys.path; the
# shared modules live one level up (same handling as scripts/wait_for_db.py).
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import llm  # noqa: E402  (path set up above)
from ollama_admin import OllamaModelError, ensure_model  # noqa: E402  (path set up above)

DEFAULT_EMBED_MODEL = "bge-m3"


def ensure_embed_model(*, environ=None, log=print) -> int:
    """Ensure ``EMBED_MODEL`` is installed, in every mode. Return 0 on success, else 1."""
    env = os.environ if environ is None else environ
    host = llm.ollama_host(env)
    model = env.get("EMBED_MODEL") or DEFAULT_EMBED_MODEL
    log(f"[entrypoint] ensure embed model {model} (pull if missing)")
    try:
        ensure_model(host, model, log=log)
    except OllamaModelError as exc:
        log(f"[entrypoint] embed model {model} unavailable: {exc}")
        return 1
    return 0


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


def ensure_models(*, environ=None, log=print) -> int:
    """Ensure the embed model (always) and the chat model (ollama mode only).

    Returns 0 when every needed model is present or was pulled, else 1. The
    entrypoint treats a non-zero exit as a warning, not a stop signal.
    """
    embed_code = ensure_embed_model(environ=environ, log=log)
    chat_code = ensure_chat_model(environ=environ, log=log)
    return 0 if (embed_code == 0 and chat_code == 0) else 1


if __name__ == "__main__":
    sys.exit(ensure_models())
