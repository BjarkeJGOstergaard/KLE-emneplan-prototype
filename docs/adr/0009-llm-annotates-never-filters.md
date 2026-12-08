# ADR 0009: The LLM Annotates, It Never Filters

## Status

Accepted (2026-12-08). Partially supersedes the *selection* semantics of
[ADR-0003](0003-rag-pipeline-for-kle-lookup.md) ("Rerank/Answer") and
[ADR-0007](0007-configurable-ai-involvement.md) ("the LLM still only selects
among retrieved candidates"). Everything else in those ADRs stands.

## Context

Live demo feedback (2026-12-08) exposed three symptoms of the same design flaw —
the LLM owning the shape of the suggestion list:

1. A vague query ("svømmehaller er godt") returned a single suggestion:
   retrieval had found 10 candidates, but the model simply picked one. The
   prompt never asked for a minimum, and its one-object example invited a
   one-item answer.
2. A long document returned suggestions with no reasoning: the Ollama call ran
   without an explicit context window, the model silently failed, and the
   pipeline degraded to the un-annotated retrieval list — invisibly, because
   the frontend dropped the backend's notice.
3. The user could not see what the embedding model itself had found while an
   LLM was running, because the LLM's filtered output *was* the whole UI.

Behind all three: the LLM decided list membership, so the list could shrink,
lose its reasoning, or hide the retrieval that produced it.

## Decision

The suggestion list **is** the raw retrieval top-k in every mode, in measured
vector-distance order (already mandated by ADR-0003's "the list can never
contradict its own relevans bars"). The LLM has one job: **annotate every
candidate** with a mandatory Danish `begrundelse` (which may say the emne does
*not* fit) and an optional `handlingsfacet`. It may never drop, add, or reorder
emner.

Consequences of that contract:

- **One corrective retry.** If the model returns invalid JSON, an incomplete
  set (missing candidates), or entries without a `begrundelse`, it gets one
  retry with an explicit description of what was wrong. Only after the retry
  fails does the pipeline fall back to the un-annotated retrieval list — with
  a visible Danish notice in the UI (the frontend previously discarded it;
  ADR-0006 demands the degradation be transparent).
- **Explicit Ollama context window.** The chat call sets `num_ctx` explicitly
  so a large prompt cannot be silently truncated into unparseable JSON.
- **The raw retrieval is always visible** in AI modes as its own expandable
  section ("Rå genfinding", see `GLOSSARY.md`): the exact candidates, with
  their measured distances, that the search produced and the LLM received.
  Since the LLM can no longer remove emner, this is the same list as the
  suggestions — shown pre-annotation to keep the pipeline honest.
- The visible list size (top-k) is a parameter, not an architecture decision:
  it is 5 as of this ADR (ticket 0012), shared by all modes.

## Consequences

### Positive
- The list always answers "what did the search find" — a vague query still
  yields a full ranked list instead of one confident pick.
- Every suggestion in an AI mode carries reasoning (transparency-first,
  ADR-0006) or a clearly noticed degradation — never a silent hole.
- Presentation order and relevans bars can never contradict retrieval, in any
  mode, by construction.

### Negative
- The LLM cannot prune obviously irrelevant candidates; its judgement lives
  entirely in the per-candidate `begrundelse`.
- Every candidate costs LLM output tokens (5 short reasons instead of 1–3).
- One extra round-trip when the model misbehaves.

## Alternatives Considered

- **Keep filtering, pad to a minimum**: rejected — a padded list mixes
  annotated and un-annotated items, and the model's "no fit" candidates
  reappear anyway; the seam between who owns membership and who owns text
  stays blurry.
- **LLM marks a top pick**: rejected — presentation order is the measured
  distance; a model-chosen "best" could contradict the relevans bars.
