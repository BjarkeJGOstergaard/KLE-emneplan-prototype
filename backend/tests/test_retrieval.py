"""Pure-function tests for the shared hybrid-retrieval module (ticket 0001 b).

Everything ranking-related is exercised here without a database: chunking, term
extraction, RRF fusion, best-distance aggregation, filter SQL, the browse-tree
fold and the orchestration in ``hybrid_search`` (which runs against the in-memory
store from ``conftest.py``).
"""

from __future__ import annotations

import pytest

import retrieval
import db


# ---------------------------------------------------------------------------
# Query chunking (ticket 0003)
# ---------------------------------------------------------------------------


def test_chunk_text_empty_returns_no_chunks():
    assert retrieval.chunk_text("") == []
    assert retrieval.chunk_text("   \n\t ") == []
    assert retrieval.chunk_text(None) == []


def test_chunk_text_short_text_is_one_chunk():
    assert retrieval.chunk_text("Skolebuskørsel og befordring") == [
        "Skolebuskørsel og befordring"
    ]


def test_chunk_text_long_text_splits_on_word_count():
    text = " ".join(f"ord{i}" for i in range(1600))
    chunks = retrieval.chunk_text(text)  # default ≈750 words per chunk
    assert len(chunks) == 3
    assert all(len(chunk.split()) <= retrieval.WORDS_PER_CHUNK for chunk in chunks)
    # No text is dropped: the chunks concatenate back to the input.
    assert " ".join(chunks).split() == text.split()


def test_chunk_text_caps_absurd_documents():
    text = " ".join("ord" for _ in range(retrieval.WORDS_PER_CHUNK * 60))
    assert len(retrieval.chunk_text(text)) == retrieval.MAX_QUERY_CHUNKS


def test_chunk_text_normalises_whitespace():
    assert retrieval.chunk_text("  to\n\nord\tigen  ") == ["to ord igen"]


# ---------------------------------------------------------------------------
# Keyword terms
# ---------------------------------------------------------------------------


def test_keyword_terms_drops_short_tokens_and_duplicates():
    terms = retrieval.keyword_terms("Om klage over skolebus, skolebus OG chauffør")
    assert terms == ["klage", "over", "skolebus", "chauffør"]


def test_keyword_terms_strips_punctuation_and_caps_count():
    terms = retrieval.keyword_terms("alfabet bravo charlie delta echo foxtrot golf hotel india")
    assert len(terms) == retrieval.MAX_KEYWORD_TERMS
    assert terms[0] == "alfabet"


def test_keyword_terms_handles_empty():
    assert retrieval.keyword_terms("") == []
    assert retrieval.keyword_terms("a i o") == []


# ---------------------------------------------------------------------------
# RRF fusion (ticket 0004)
# ---------------------------------------------------------------------------


def test_rrf_scores_rank_one_beats_rank_two():
    scores = retrieval.rrf_scores([["a", "b"]])
    assert scores["a"] > scores["b"]
    assert scores["a"] == pytest.approx(1 / 61)
    assert scores["b"] == pytest.approx(1 / 62)


def test_rrf_scores_sum_across_rankings():
    scores = retrieval.rrf_scores([["a", "b"], ["b", "a"]])
    assert scores["a"] == pytest.approx(scores["b"])


def test_fuse_rankings_prefers_agreement_over_single_list_leadership():
    vector = ["v1", "shared"]
    keyword = ["k1", "shared"]
    # 'shared' is rank 2 in both lists: 2/62 beats 1/61 from either leader.
    assert retrieval.fuse_rankings(vector, keyword)[0] == "shared"


def test_fuse_rankings_is_deterministic_on_ties():
    first = retrieval.fuse_rankings(["17.22.01", "17.21.01"], [])
    second = retrieval.fuse_rankings(["17.22.01", "17.21.01"], [])
    assert first == second
    # Equal RRF scores fall back to kle_nummer, not to dict order.
    assert retrieval.fuse_rankings(["b", "a"], ["a", "b"]) == ["a", "b"]


def test_fuse_rankings_handles_empty_input():
    assert retrieval.fuse_rankings([], []) == []


# ---------------------------------------------------------------------------
# Best-distance aggregation (ticket 0003 chunk aggregation)
# ---------------------------------------------------------------------------


def test_best_distance_takes_minimum_per_emne():
    merged = retrieval.best_distance(
        [{"17.21.01": 0.9, "17.22.01": 0.2}, {"17.21.01": 0.4}]
    )
    assert merged == {"17.21.01": 0.4, "17.22.01": 0.2}


def test_best_distance_empty():
    assert retrieval.best_distance([]) == {}


def test_ranking_of_deduplicates_preserving_order():
    rows = [{"kle_nummer": "a"}, {"kle_nummer": "a"}, {"kle_nummer": "b"}]
    assert retrieval.ranking_of(rows) == ["a", "b"]


# ---------------------------------------------------------------------------
# Structured filters (hard WHERE clauses, udgaar is a flag)
# ---------------------------------------------------------------------------


def test_build_filters_empty():
    assert retrieval.build_filters(None) == ("", [])
    assert retrieval.build_filters({}) == ("", [])


def test_build_filters_kle_prefix_accepts_both_forms():
    where, params = retrieval.build_filters({"kle_prefix": "17."})
    assert where == "WHERE kle_nummer LIKE %s"
    assert params == ["17.%"]
    # A trailing '%' from the caller is not doubled up.
    assert retrieval.build_filters({"kle_prefix": "17.%"})[1] == ["17.%"]


def test_build_filters_exact_and_hierarchy():
    where, params = retrieval.build_filters(
        {"kle_nummer": "17.21.01", "hovedgruppe_nr": "17", "gruppe_nr": "17.21"}
    )
    assert where == "WHERE kle_nummer = %s AND hovedgruppe_nr = %s AND gruppe_nr = %s"
    assert params == ["17.21.01", "17", "17.21"]


def test_build_filters_ignores_udgaar_as_filter():
    # udgaar is a flag on the row, never a search filter (ADR-0005 / Q9).
    assert retrieval.build_filters({"udgaar": True}) == ("", [])


def test_build_filters_table_prefix_for_keyword_subquery():
    where, _ = retrieval.build_filters({"kle_prefix": "17."}, prefix="t")
    assert where == "WHERE t.kle_nummer LIKE %s"


# ---------------------------------------------------------------------------
# Row mapping
# ---------------------------------------------------------------------------


def test_row_to_emne_decodes_jsonb_text_and_flags():
    row = (
        "17.21.01",
        "17",
        "Folkeskoleundervisning",
        "17.21",
        "Befordring af elever",
        "Skolebuskørsel",
        "Vejledning",
        '[{"nr": "A26", "titel": "Procedurer mv."}]',  # jsonb as text (defensive)
        '["skolebus"]',
        '[{"titel": "Lov om folkeskolen", "paragraf": "§ 26"}]',
        None,
        "embedded text",
    )
    emne = retrieval.row_to_emne(row)
    assert emne["kle_nummer"] == "17.21.01"
    assert emne["handlingsfacetter"] == [{"nr": "A26", "titel": "Procedurer mv."}]
    assert emne["stikord"] == ["skolebus"]
    assert emne["retskildereferencer"][0]["paragraf"] == "§ 26"
    assert emne["udgaar"] is False
    assert emne["embedded_text"] == "embedded text"


def test_row_to_emne_tolerates_broken_json():
    row = ("17", "17", "h", "17.21", "g", "e", None, "not json", "[]", "[]", True, "")
    emne = retrieval.row_to_emne(row)
    assert emne["handlingsfacetter"] == []
    assert emne["udgaar"] is True


def test_row_to_emne_ignores_trailing_distance_column():
    """Regression: the search SQL appends a distance/keyword_score column.

    row_to_emne must map only the leading EMNE_COLUMNS, leaving the extra value
    for the caller (which reads it off row[-1]).
    """
    row = ("17", "17", "h", "17.21", "g", "e", None, "[]", "[]", "[]", False, "txt", 0.42)
    emne = retrieval.row_to_emne(row)
    assert emne["kle_nummer"] == "17"
    assert emne["embedded_text"] == "txt"


def test_snippet_collapses_and_truncates():
    assert retrieval.snippet("  a\n\n b ") == "a b"
    long_text = "x" * 500
    assert retrieval.snippet(long_text).endswith("...")
    assert len(retrieval.snippet(long_text)) == retrieval.MATCHED_TEXT_CHARS + 3


def test_snippet_centres_on_the_matching_term():
    text = "fyld " * 400 + "skolebuskørsel klager"
    result = retrieval.snippet(text, ["skolebuskørsel"], max_chars=100)
    assert "skolebuskørsel" in result
    assert result.startswith("...")  # the window was cut out of the middle
    assert len(result) <= 100 + 6


# ---------------------------------------------------------------------------
# Embedding seam
# ---------------------------------------------------------------------------


def test_embed_query_chunks_is_one_batched_call(monkeypatch):
    calls = []

    def fake_embed_texts(texts, **kwargs):
        calls.append(texts)
        return [[0.0] * db.EMBEDDING_DIM for _ in texts]

    monkeypatch.setattr(retrieval.ingest_kle, "embed_texts", fake_embed_texts)
    vectors = retrieval.embed_query_chunks(["a", "b", "c"])
    assert len(vectors) == 3
    assert calls == [["a", "b", "c"]]  # one call for all chunks, not one per chunk


def test_embed_query_chunks_empty():
    assert retrieval.embed_query_chunks([]) == []


# ---------------------------------------------------------------------------
# Browse tree
# ---------------------------------------------------------------------------


def test_build_hierarchy_groups_and_flags():
    rows = [
        ("17", "Folkeskoleundervisning", "17.21", "Befordring af elever", "17.21.01", "Skolebuskørsel", False),
        ("17", "Folkeskoleundervisning", "17.21", "Befordring af elever", "17.21.02", "Befordring [udgår 2026]", True),
        ("17", "Folkeskoleundervisning", "17.22", "Skolens økonomi", "17.22.01", "Budgetopfølgning", False),
        ("00", "Kommunalbestyrelse", "00.03", "Regional udvikling", "00.03.04", "Regionaludvikling EU", False),
    ]
    tree = retrieval.build_hierarchy(rows)
    assert [hg["nr"] for hg in tree["hovedgrupper"]] == ["17", "00"]
    folkeskole = tree["hovedgrupper"][0]
    assert [gruppe["nr"] for gruppe in folkeskole["grupper"]] == ["17.21", "17.22"]
    first_emne = folkeskole["grupper"][0]["emner"][0]
    # Lean payload: nr + titel + udgaar only, never embeddings or vejledning.
    assert set(first_emne) == {"nr", "titel", "udgaar"}
    assert folkeskole["grupper"][0]["emner"][1]["udgaar"] is True


def test_build_hierarchy_empty():
    assert retrieval.build_hierarchy([]) == {"hovedgrupper": []}


# ---------------------------------------------------------------------------
# Orchestration: hybrid_search against the in-memory store
# ---------------------------------------------------------------------------


def test_hybrid_search_returns_evidence_and_distance(fake_retrieval):
    from conftest import fake_embed_text

    results = retrieval.hybrid_search(None, "skolebuskørsel befordring")
    assert results
    # Presentation order follows the measured distance, so the list can never
    # contradict its own relevans bars (the RRF order is ticket 0004's working
    # approach, not the display contract).
    distances = [row["relevans"] for row in results]
    assert distances == sorted(distances)

    # relevans IS the retrieval vector distance for that Emne (ADR-0003/0007):
    # a raw float, measured here independently of the fusion score.
    top = results[0]
    expected = fake_retrieval._distance(
        fake_embed_text("skolebuskørsel befordring"), top["kle_nummer"]
    )
    assert isinstance(top["relevans"], float)
    assert top["relevans"] == pytest.approx(expected)
    assert top["matched_chunk_index"] == 0

    # Under the word-hash fake embedder the short, udgået sibling emne measures
    # nearer than the exact-title hit; the exact-title emne is still in the
    # candidate set with its own measured distance and evidence.
    match = next(row for row in results if row["kle_nummer"] == "17.21.01")
    assert match["matched_text"].startswith("skolebuskørsel")
    assert match["stikord"] and match["handlingsfacetter"]


def test_hybrid_search_empty_query_short_circuits(fake_retrieval):
    assert retrieval.hybrid_search(None, "   ") == []


def test_hybrid_search_keeps_udgaar_emner_as_flagged_results(fake_retrieval):
    # Default behaviour = the browse path: udgåede emner stay searchable and are
    # badged, never silently dropped (ADR-0005 / Q9).
    results = retrieval.hybrid_search(None, "befordring svømmeundervisning")
    numbers = [row["kle_nummer"] for row in results]
    assert "17.21.02" in numbers
    udgaar = next(row for row in results if row["kle_nummer"] == "17.21.02")
    assert udgaar["udgaar"] is True  # flagged, not filtered out (Q9)


def test_hybrid_search_exclude_udgaar_drops_the_flagged_emne(fake_retrieval):
    # Ticket 0015: the suggestion path opts in, and 17.21.02 is the fixture
    # corpus' udgåede emne (it would otherwise rank FIRST for this query).
    results = retrieval.hybrid_search(
        None, "befordring svømmeundervisning", exclude_udgaar=True
    )
    numbers = [row["kle_nummer"] for row in results]
    assert "17.21.02" not in numbers
    assert all(row["udgaar"] is False for row in results)
    # The active emner are untouched: same rows, same measured distances.
    assert numbers == ["17.21.01", "00.03.04", "17.22.01"]
    distances = [row["relevans"] for row in results]
    assert distances == sorted(distances)


def test_hybrid_search_exclude_udgaar_still_fills_the_limit(monkeypatch):
    # Ticket 0015: the pool is over-fetched and cut AFTER udgåede emner are
    # dropped, so a flagged emne in the top ranks cannot shorten the list.
    from conftest import FakeStore, build_corpus, fake_embed_texts

    rows = build_corpus()
    template = next(row for row in rows if row["kle_nummer"] == "17.21.01")
    for index in range(3, 9):  # six extra ACTIVE siblings with the same text
        rows.append({**template, "kle_nummer": f"17.21.0{index}"})

    store = FakeStore(rows)
    monkeypatch.setattr(retrieval, "vector_search", store.vector_search)
    monkeypatch.setattr(retrieval, "keyword_search", store.keyword_search)
    monkeypatch.setattr(retrieval, "resolve_distances", store.resolve_distances)
    monkeypatch.setattr(retrieval, "embed_query_chunks", fake_embed_texts)

    query = "skolebuskørsel befordring"
    unfiltered = retrieval.hybrid_search(None, query, limit=5)
    assert len(unfiltered) == 5
    assert "17.21.02" in [row["kle_nummer"] for row in unfiltered]  # takes a slot

    filtered = retrieval.hybrid_search(None, query, limit=5, exclude_udgaar=True)
    assert len(filtered) == 5  # still a full list
    assert all(row["udgaar"] is False for row in filtered)


def test_hybrid_search_fuses_keyword_only_candidates_with_a_real_distance(fake_retrieval):
    # 'EU' only appears in 00.03.04's stikord/embedded text; it must still carry a
    # measured vector distance, because relevans is never invented (ADR-0007).
    results = retrieval.hybrid_search(None, "regionaludvikling strukturfonde EU")
    eu = [row for row in results if row["kle_nummer"] == "00.03.04"]
    assert eu and isinstance(eu[0]["relevans"], float)


def test_hybrid_search_aggregates_long_documents_by_best_chunk(fake_retrieval):
    filler = " ".join(f"fyldord{i}" for i in range(800))  # forces two chunks
    results = retrieval.hybrid_search(None, f"{filler} skolebuskørsel klager over chauffør")
    # Ticket 0003: the document is not head-truncated, so the emne is still found
    # through its SECOND chunk — and the evidence says which chunk matched.
    match = next(row for row in results if row["kle_nummer"] == "17.21.01")
    assert match["matched_chunk_index"] == 1
    assert "skolebuskørsel" in match["matched_text"]
    assert "fyldord0" not in match["matched_text"]


def test_hybrid_search_respects_limit(fake_retrieval):
    assert len(retrieval.hybrid_search(None, "befordring", limit=2)) <= 2


def test_hybrid_search_applies_kle_prefix_filter(fake_retrieval):
    results = retrieval.hybrid_search(None, "befordring budget", filters={"kle_prefix": "17.22"})
    assert {row["kle_nummer"] for row in results} == {"17.22.01"}


def test_hybrid_search_is_deterministic(fake_retrieval):
    first = [row["kle_nummer"] for row in retrieval.hybrid_search(None, "befordring elever")]
    second = [row["kle_nummer"] for row in retrieval.hybrid_search(None, "befordring elever")]
    assert first == second


def test_hybrid_search_presentation_order_follows_measured_distance(fake_retrieval):
    # Fusion decides WHICH emner are returned, but the presentation order must
    # follow the measured distance (the value the UI labels "relevans") so the
    # list never contradicts its own relevans bars.
    results = retrieval.hybrid_search(None, "befordring svømmeundervisning")
    distances = [row["relevans"] for row in results]
    assert distances == sorted(distances)


def test_hybrid_search_uses_the_injected_embedder(fake_retrieval):
    seen: list[list[str]] = []

    def embedder(chunks):
        seen.append(chunks)
        return [[0.0] * db.EMBEDDING_DIM for _ in chunks]

    retrieval.hybrid_search(None, "skolebuskørsel", embedder=embedder)
    assert seen == [["skolebuskørsel"]]


def test_hybrid_search_rejects_mismatched_embedding_count(fake_retrieval):
    with pytest.raises(RuntimeError):
        retrieval.hybrid_search(None, "skolebuskørsel", embedder=lambda chunks: [])


# ---------------------------------------------------------------------------
# Suggestion shaping
# ---------------------------------------------------------------------------


def test_suggestion_from_emne_shape(fake_retrieval):
    emne = retrieval.hybrid_search(None, "skolebuskørsel")[0]
    suggestion = retrieval.suggestion_from_emne(emne)
    assert suggestion["kle_nummer"] == emne["kle_nummer"]
    assert suggestion["relevans"] == emne["relevans"]
    assert suggestion["begrundelse"] is None  # off mode: no reasoning text
    assert suggestion["handlingsfacet"] is None
    assert set(suggestion["evidence"]) == {
        "vejledning",
        "stikord",
        "handlingsfacetter",
        "retskildereferencer",
        "matched_text",
    }


def test_suggestion_from_emne_passes_through_llm_fields_without_touching_relevans(fake_retrieval):
    emne = retrieval.hybrid_search(None, "skolebuskørsel")[0]
    suggestion = retrieval.suggestion_from_emne(
        emne, handlingsfacet="A26", begrundelse="Handler om skolebuskørsel."
    )
    assert suggestion["handlingsfacet"] == "A26"
    assert suggestion["begrundelse"] == "Handler om skolebuskørsel."
    assert suggestion["relevans"] == emne["relevans"]  # never the LLM's number
