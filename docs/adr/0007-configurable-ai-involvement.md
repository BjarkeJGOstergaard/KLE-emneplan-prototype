# ADR 0007: Configurable AI Involvement (Cloud, Local, or Off)

## Status
Accepted. Partially superseded by [ADR-0009](0009-llm-annotates-never-filters.md):
in `openai`/`ollama` modes the LLM no longer *selects* among the retrieved
candidates — it annotates all of them. The three-mode env switch, local
embeddings and "confidence = retrieval distance" decisions stand.

## Context
ADR-0003 named "OpenCode/DeepSeek" for the rerank/answer step — but that referred to the AI team's *coding tooling*, not the product. The prototype itself must support three modes of AI involvement:

1. **Cloud**: an external provider (OpenAI-compatible API, key via env var — a case hard constraint)
2. **Local**: a local model via Ollama (also OpenAI-compatible), for demos without cloud dependency or cost
3. **Off**: no LLM at all — retrieval alone serves the user, who makes the final judgement from ranked candidates and evidence

Additionally, per-decision round: **confidence must be comparable across all three modes**, so it cannot be LLM self-reported (mode 3 has no LLM).

## Decision
One suggestion pipeline with a runtime-selectable provider mode, configured by env var:

- `LLM_PROVIDER=openai | ollama | off` (default `off` — the system must be useful without any key)
- OpenAI and Ollama both speak the OpenAI chat-completions protocol, so one thin client serves both, parameterised by `LLM_BASE_URL` + `LLM_MODEL`
- In `off` mode the suggestion endpoint returns the retrieval-ranked top-k chunks directly, with no reasoning text; in `openai`/`ollama` modes the LLM still only selects among retrieved candidates (ADR-0003, Q2 decision)
- **Confidence is always derived from retrieval vector distance**, never LLM self-report, so the same scale applies in every mode
- Embeddings are a separate concern and are always local (ADR-0008); only the chat step varies by mode

## Consequences

### Positive
- Degrades gracefully: no key, no cloud, or no model still yields a working product
- Demonstrable trust story: the same evidence-first UI works with and without AI
- One client implementation (OpenAI-compatible) covers both providers

### Negative
- Prompt and structured-output handling must work across differently-capable models
- The UI must gracefully omit LLM reasoning in `off` mode (ADR-0006's reasoning requirement holds only where an LLM exists)

## Alternatives Considered
- **LLM self-reported confidence**: rejected — meaningless in `off` mode and not comparable across providers
- **A provider abstraction layer**: rejected — OpenAI-compatibility is already the seam; extra adapters would be hypothetical
