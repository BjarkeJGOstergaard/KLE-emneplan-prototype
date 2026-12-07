"""Pure-function unit tests for the KLE ingestion pipeline (ticket 0001, option b).

No database, no network, no Ollama: the parsers and the chunk builder are
exercised against hand-written XML fixtures, and the embedder against a fake
HTTP client. The docker-compose path stays manual verification per ticket 0001.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ingest_kle import (
    EMBEDDING_DIM,
    Emne,
    FacetIndex,
    build_chunks,
    build_embedded_text,
    embed_texts,
    flatten_markup,
    is_echo_stikord,
    is_udgaar,
    parse_emneplan,
    parse_handlingsfacetter,
)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def emneplan_xml() -> bytes:
    return (FIXTURES / "emneplan_sample.xml").read_bytes()


@pytest.fixture(scope="module")
def facetter_xml() -> bytes:
    return (FIXTURES / "handlingsfacetter_sample.xml").read_bytes()


@pytest.fixture(scope="module")
def parsed(emneplan_xml):
    return parse_emneplan(emneplan_xml)


@pytest.fixture(scope="module")
def facet_index(facetter_xml):
    return parse_handlingsfacetter(facetter_xml)


@pytest.fixture(scope="module")
def chunks(parsed, facet_index):
    emner, _ = parsed
    return build_chunks(emner, facet_index)


def emne_by_nr(emner, kle_nummer) -> Emne:
    for emne in emner:
        if emne.kle_nummer == kle_nummer:
            return emne
    raise AssertionError(f"{kle_nummer} not in parsed emner: {[e.kle_nummer for e in emner]}")


# ---------------------------------------------------------------------------
# Emneplan parsing
# ---------------------------------------------------------------------------


def test_parse_emneplan_returns_udgivelsesdato(parsed):
    _, udgivelsesdato = parsed
    assert udgivelsesdato == "2026-11-01"


def test_parse_emneplan_one_record_per_emne(parsed):
    emner, _ = parsed
    assert [emne.kle_nummer for emne in emner] == [
        "17.21.01",
        "17.21.02",
        "17.22.01",
        "00.03.04",
    ]


def test_parse_emneplan_carries_ancestor_path(parsed):
    emner, _ = parsed
    emne = emne_by_nr(emner, "17.21.01")
    assert (emne.hovedgruppe_nr, emne.hovedgruppe_titel) == ("17", "Folkeskoleundervisning")
    assert (emne.gruppe_nr, emne.gruppe_titel) == ("17.21", "Befordring af elever")
    assert emne.emne_titel == "Skolebuskørsel"


def test_vejledning_flattened_from_child_elements(parsed):
    emner, _ = parsed
    vejledning = emne_by_nr(emner, "17.21.01").vejledning
    assert vejledning == (
        "Emnet dækker bl.a. sager om: bestilling af ruter klager over chauffør"
    )
    # No markup survived, and adjacent list items did not run together.
    assert "<" not in vejledning and ">" not in vejledning
    assert "ruterklager" not in vejledning


def test_vejledning_flattened_from_escaped_markup(parsed):
    emner, _ = parsed
    vejledning = emne_by_nr(emner, "17.22.01").vejledning
    assert vejledning == "Emnet dækker økonomiopfølgning. budget regnskab"
    assert "<p>" not in vejledning


def test_missing_vejledning_is_none(parsed):
    emner, _ = parsed
    assert emne_by_nr(emner, "17.21.02").vejledning is None


def test_stikord_captured_including_echo_marker(parsed):
    emner, _ = parsed
    stikord = emne_by_nr(emner, "17.21.01").stikord
    # Metadata keeps every stikord, marker included (Q10 strips it from text only).
    assert stikord == ["skolebus, befordring", "Skolebuskørsel [=Emne]"]


def test_stikord_entities_decoded(parsed):
    emner, _ = parsed
    assert emne_by_nr(emner, "17.22.01").stikord == ["budget & regnskab"]


def test_retskildereferencer_parsed(parsed):
    emner, _ = parsed
    referencer = emne_by_nr(emner, "17.21.01").retskildereferencer
    assert [(r.titel, r.paragraf) for r in referencer] == [
        ("Lov om folkeskolen", "§ 26"),
        ("Bekendtgørelse om befordring af elever", None),
    ]


def test_emne_without_retskildereferencer(parsed):
    emner, _ = parsed
    assert emne_by_nr(emner, "17.21.02").retskildereferencer == []


def test_udgaar_flag_from_title_marker(parsed):
    emner, _ = parsed
    assert emne_by_nr(emner, "17.21.02").udgaar is True
    assert emne_by_nr(emner, "17.21.01").udgaar is False


def test_facet_codes_derived_from_emne_og_handlingsfacet_stikord(parsed):
    emner, _ = parsed
    assert emne_by_nr(emner, "17.21.01").facet_nrs == ["A26"]
    assert emne_by_nr(emner, "00.03.04").facet_nrs == ["Ø34"]
    assert emne_by_nr(emner, "17.21.02").facet_nrs == []


# ---------------------------------------------------------------------------
# Handlingsfacetter parsing
# ---------------------------------------------------------------------------


def test_parse_handlingsfacetter_titles(facet_index):
    assert facet_index.titles == {
        "A26": "Procedurer mv.",
        "A27": "Ansættelse",
        "Ø34": "Budget og regnskab",
    }


def test_parse_handlingsfacetter_kategorier(facet_index):
    assert facet_index.kategorier == {"A": "Administration", "Ø": "Økonomi"}


def test_parse_handlingsfacetter_maps_emne_to_facets(facet_index):
    attached = facet_index.by_emne["17.21.01"]
    assert [(f.nr, f.titel) for f in attached] == [("A26", "Procedurer mv.")]
    assert [f.nr for f in facet_index.by_emne["17.22.01"]] == ["Ø34"]
    assert [f.nr for f in facet_index.by_emne["00.03.04"]] == ["Ø34"]


def test_unreferenced_facet_has_no_emne(facet_index):
    assert "A27" in facet_index.titles
    assert all(
        facet.nr != "A27"
        for facets in facet_index.by_emne.values()
        for facet in facets
    )


# ---------------------------------------------------------------------------
# Chunking (ADR-0005)
# ---------------------------------------------------------------------------


def test_one_chunk_per_emne(parsed, chunks):
    emner, _ = parsed
    assert len(chunks) == len(emner)
    assert [chunk.kle_nummer for chunk in chunks] == [emne.kle_nummer for emne in emner]
    # kle_nummer is the primary key, so duplicates would break re-ingestion.
    assert len({chunk.kle_nummer for chunk in chunks}) == len(chunks)


def test_embedded_text_has_hierarchy_path_in_order(chunks):
    text = next(c for c in chunks if c.kle_nummer == "17.21.01").embedded_text
    lines = text.split("\n")
    assert lines[:3] == ["Folkeskoleundervisning", "Befordring af elever", "Skolebuskørsel"]
    assert text.index("Folkeskoleundervisning") < text.index("Befordring af elever")
    assert text.index("Befordring af elever") < text.index("Skolebuskørsel")


def test_embedded_text_contains_vejledning_and_facet_titles(chunks):
    text = next(c for c in chunks if c.kle_nummer == "17.21.01").embedded_text
    assert "bestilling af ruter" in text  # from the flattened vejledning
    assert "Procedurer mv." in text  # resolved handlingsfacet title
    assert "skolebus, befordring" in text  # stikord


def test_echo_stikord_stripped_from_embedded_text(chunks):
    for chunk in chunks:
        assert "[=Emne]" not in chunk.embedded_text
    text = next(c for c in chunks if c.kle_nummer == "00.03.04").embedded_text
    assert "EU, regionaludvikling" in text
    assert "Regionaludvikling EU" in text  # the title itself, once


def test_echo_stikord_kept_in_metadata(chunks):
    chunk = next(c for c in chunks if c.kle_nummer == "00.03.04")
    assert chunk.stikord == ["EU, regionaludvikling", "Regionaludvikling EU [=Emne]"]


def test_udgaar_emne_still_indexed_and_flagged(chunks):
    chunk = next(c for c in chunks if c.kle_nummer == "17.21.02")
    assert chunk.udgaar is True
    assert chunk.embedded_text  # no vejledning, but the ancestor path still embeds
    assert chunk.vejledning is None


def test_chunk_metadata_json_fields(chunks):
    chunk = next(c for c in chunks if c.kle_nummer == "17.21.01")
    assert [(f.nr, f.titel) for f in chunk.handlingsfacetter] == [("A26", "Procedurer mv.")]
    assert [(r.titel, r.paragraf) for r in chunk.retskildereferencer][0] == (
        "Lov om folkeskolen",
        "§ 26",
    )


def test_facet_resolution_falls_back_to_facet_side_mirror():
    # Emne references no facet itself, but the facet document attaches one.
    emne = Emne(
        kle_nummer="17.21.99",
        emne_titel="Testemne",
        hovedgruppe_nr="17",
        hovedgruppe_titel="Folkeskoleundervisning",
        gruppe_nr="17.21",
        gruppe_titel="Befordring af elever",
    )
    index = parse_handlingsfacetter(
        b"""<KLE-Handlingsfacetter><HandlingsfacetKategori><HandlingsfacetKategoriNr>A</HandlingsfacetKategoriNr><HandlingsfacetKategoriTitel>Admin</HandlingsfacetKategoriTitel>
        <Handlingsfacet><HandlingsfacetNr>A99</HandlingsfacetNr><HandlingsfacetTitel>Testfacet</HandlingsfacetTitel>
        <EmneOgHandlingsfacetStikord><EmneNr>17.21.99</EmneNr></EmneOgHandlingsfacetStikord>
        </Handlingsfacet></HandlingsfacetKategori></KLE-Handlingsfacetter>"""
    )
    chunk = build_chunks([emne], index)[0]
    assert [(f.nr, f.titel) for f in chunk.handlingsfacetter] == [("A99", "Testfacet")]
    assert "Testfacet" in chunk.embedded_text


def test_no_stikord_capping():
    """Q11: every stikord reaches the embedded text — no silent truncation."""
    stikord = [f"stikord {index}" for index in range(30)]
    emne = Emne(
        kle_nummer="17.21.98",
        emne_titel="Testemne",
        hovedgruppe_nr="17",
        hovedgruppe_titel="Folkeskoleundervisning",
        gruppe_nr="17.21",
        gruppe_titel="Befordring af elever",
        stikord=stikord,
    )
    chunk = build_chunks([emne], FacetIndex())[0]
    lines = chunk.embedded_text.split("\n")
    assert len(chunk.stikord) == 30
    assert [line for line in lines if line.startswith("stikord ")] == stikord


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "titel,expected",
    [
        ("Befordring [udgår 2026]", True),
        ("Befordring [udgår]", True),
        ("Befordring [udgaar 2026]", True),
        ("Befordring af elever", False),
        ("", False),
        (None, False),
    ],
)
def test_is_udgaar(titel, expected):
    assert is_udgaar(titel) is expected


@pytest.mark.parametrize(
    "stikord,expected",
    [
        ("Skolebuskørsel [=Emne]", True),
        ("Skolebuskørsel [=emne]  ", True),
        ("skolebus, befordring", False),
        ("Strukturfonde [+Emne]", False),
    ],
)
def test_is_echo_stikord(stikord, expected):
    assert is_echo_stikord(stikord) is expected


def test_flatten_markup_handles_empty_and_whitespace():
    assert flatten_markup(None) is None
    assert flatten_markup("   ") is None
    assert flatten_markup("<p>a</p>\n\n <li>b</li>") == "a b"


# ---------------------------------------------------------------------------
# Embedding (fake client — no network, no Ollama)
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


class FakeEmbedClient:
    """Stands in for httpx.Client: records calls, returns deterministic vectors."""

    def __init__(self, dim: int = EMBEDDING_DIM):
        self.dim = dim
        self.calls: list[tuple[str, dict]] = []

    def post(self, url: str, json: dict) -> FakeResponse:
        self.calls.append((url, json))
        vectors = [[float(len(text))] * self.dim for text in json["input"]]
        return FakeResponse({"embeddings": vectors})

    def close(self) -> None:  # pragma: no cover - only used when client is owned
        return None


def test_embed_texts_batches_through_api_embed():
    client = FakeEmbedClient()
    texts = [f"tekst {index}" for index in range(5)]
    vectors = embed_texts(texts, model="bge-m3", batch_size=2, client=client, log=lambda *_: None)

    assert len(vectors) == 5
    assert all(len(vector) == EMBEDDING_DIM for vector in vectors)
    assert [url for url, _ in client.calls] == ["/api/embed"] * 3
    assert [len(payload["input"]) for _, payload in client.calls] == [2, 2, 1]
    assert {payload["model"] for _, payload in client.calls} == {"bge-m3"}
    # Order is preserved: vector[0] encodes len("tekst 0").
    assert vectors[0][0] == float(len("tekst 0"))


def test_embed_texts_empty_input_makes_no_request():
    client = FakeEmbedClient()
    assert embed_texts([], client=client) == []
    assert client.calls == []


def test_embed_texts_rejects_wrong_dimension():
    client = FakeEmbedClient(dim=3)
    with pytest.raises(RuntimeError, match="1024-dim"):
        embed_texts(["a"], client=client, log=lambda *_: None)


def test_build_embedded_text_skips_empty_parts():
    chunk = build_chunks(
        [
            Emne(
                kle_nummer="17.21.97",
                emne_titel="Titel",
                hovedgruppe_nr="17",
                hovedgruppe_titel="HG",
                gruppe_nr="17.21",
                gruppe_titel="G",
            )
        ]
    )[0]
    assert chunk.embedded_text == "HG\nG\nTitel"
