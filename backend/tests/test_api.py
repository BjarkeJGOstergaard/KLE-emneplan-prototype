"""API-level tests: the six endpoints through FastAPI's TestClient (ticket 0001 b).

The whole HTTP surface runs offline: ``conftest.py`` substitutes the fake
embedder and an in-memory store for the SQL layer, and AI mode defaults to
``off`` so no LLM, key or network is involved. What this proves is the wiring —
request parsing, provider forking, response shapes, fallbacks, status codes.

What it does NOT prove: the SQL text (pgvector operators, ILIKE subquery, jsonb
decoding) and the real bge-m3 embeddings. Those are verified manually against
``docker compose`` (README: "Kendte begrænsninger"), per ticket 0001's decision
to keep integration testing out of the suite.
"""

from __future__ import annotations

import json
import threading

import db
import llm
import main as main_module

SUGGEST_TEXT = "Klage over skolebuskørsel og befordring af elever i indskolingen"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_pdf(text: str) -> bytes:
    """Build a minimal one-page PDF with a single text object (no dependencies)."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content
        + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_offset = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode()
    return bytes(out)


def suggest(client, text=SUGGEST_TEXT):
    response = client.post("/api/suggest", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# GET /api/health
# ---------------------------------------------------------------------------


def test_health_reports_gate_payload(client):
    payload = client.get("/api/health").json()
    assert payload["status"] == "ok"
    assert payload["ingestion"] == "done"
    assert payload["counts"] == {"emner": 4, "udgaar": 1}
    assert payload["udgivelsesdato"] == "2026-11-01"
    assert payload["llm_provider"] == "off"
    assert payload["embed_model"]
    assert payload["embed_model_status"] == "ok"
    assert payload["chat_model"] == ""  # no chat model in off mode
    assert payload["reindex_running"] is False


def test_health_degrades_on_failed_ingestion(client, fake_db, monkeypatch):
    monkeypatch.setattr(
        db, "read_meta", lambda conn: {"status": "failed", "error": "boom"}
    )
    payload = client.get("/api/health").json()
    assert payload["status"] == "degraded"
    assert payload["ingestion"] == "failed"
    assert payload["error"] == "boom"


def test_health_degrades_when_database_is_down(client, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(db, "connect", boom)
    response = client.get("/api/health")
    assert response.status_code == 200  # the gate must stay pollable
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["ingestion"] == "unknown"


def test_health_reports_chat_model_in_ollama_mode(client, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    payload = client.get("/api/health").json()
    assert payload["llm_provider"] == "ollama"
    assert payload["chat_model"] == "gemma3:4b"


def test_health_degrades_when_embed_model_is_missing(client, monkeypatch):
    monkeypatch.setattr(
        main_module, "embed_model_available", lambda **kwargs: (False, "embed_model_missing")
    )
    payload = client.get("/api/health").json()
    assert payload["status"] == "degraded"
    assert payload["embed_model_status"] == "embed_model_missing"
    assert payload["ingestion"] == "done"  # the database gate is still healthy


def test_health_degrades_when_ollama_is_unreachable(client, monkeypatch):
    monkeypatch.setattr(
        main_module, "embed_model_available", lambda **kwargs: (False, "embed_model_unreachable")
    )
    payload = client.get("/api/health").json()
    assert payload["status"] == "degraded"
    assert payload["embed_model_status"] == "embed_model_unreachable"


def test_health_has_no_progress_fields_when_done(client):
    # A finished run must not leave a half-filled bar in the gate (ticket 0011).
    payload = client.get("/api/health").json()
    assert payload["ingestion"] == "done"
    assert "phase" not in payload
    assert "progress" not in payload
    assert "total" not in payload


def test_health_reports_progress_while_ingesting(client, monkeypatch):
    monkeypatch.setattr(
        db,
        "read_meta",
        lambda conn: {
            "status": "running",
            "phase": "embed",
            "progress": "432",
            "total": "2401",
        },
    )
    payload = client.get("/api/health").json()
    assert payload["status"] == "ok"
    assert payload["ingestion"] == "running"
    assert payload["phase"] == "embed"
    # Strings in the key/value table, ints on the wire (the gate divides them).
    assert payload["progress"] == 432
    assert payload["total"] == 2401


def test_health_reports_progress_before_any_stage_reports(client, monkeypatch):
    # Cold start: pending, no phase yet => the gate falls back to the sweep.
    monkeypatch.setattr(db, "read_meta", lambda conn: {"status": db.STATUS_PENDING})
    payload = client.get("/api/health").json()
    assert payload["ingestion"] == "pending"
    assert payload["phase"] == ""
    assert (payload["progress"], payload["total"]) == (0, 0)


def test_health_progress_tolerates_garbage_meta(client, monkeypatch):
    monkeypatch.setattr(
        db,
        "read_meta",
        lambda conn: {"status": "running", "phase": "embed", "progress": "?", "total": "2401"},
    )
    payload = client.get("/api/health").json()
    assert payload["progress"] == 0
    assert payload["total"] == 2401


def test_health_hides_progress_when_ingestion_failed(client, monkeypatch):
    monkeypatch.setattr(
        db,
        "read_meta",
        lambda conn: {
            "status": "failed",
            "error": "boom",
            "phase": "embed",
            "progress": "432",
            "total": "2401",
        },
    )
    payload = client.get("/api/health").json()
    assert payload["status"] == "degraded"
    assert "progress" not in payload and "total" not in payload


# ---------------------------------------------------------------------------
# POST /api/suggest — input shapes
# ---------------------------------------------------------------------------


def test_suggest_json_text_in_off_mode(client):
    payload = suggest(client)
    assert payload["mode"] == "off"
    assert payload["suggestions"]
    assert "notice" not in payload

    top = payload["suggestions"][0]
    # Presentation order follows the measured distance (ADR-0003/0007): the
    # first suggestion IS the nearest, so the list never contradicts its bars.
    relevanser = [item["relevans"] for item in payload["suggestions"]]
    assert relevanser == sorted(relevanser)
    assert isinstance(top["relevans"], float)
    # No LLM in off mode: no reasoning anywhere, but evidence is always there.
    assert all(item["begrundelse"] is None for item in payload["suggestions"])
    assert all(item["handlingsfacet"] is None for item in payload["suggestions"])

    # The exact-title hit keeps its full shape wherever the distance puts it.
    hit = next(item for item in payload["suggestions"] if item["kle_nummer"] == "17.21.01")
    assert hit["emne_titel"] == "Skolebuskørsel"
    assert hit["hovedgruppe_nr"] == "17"
    assert hit["gruppe_nr"] == "17.21"
    assert hit["udgaar"] is False
    assert set(hit["evidence"]) == {
        "vejledning",
        "stikord",
        "handlingsfacetter",
        "retskildereferencer",
        "matched_text",
    }
    assert hit["evidence"]["stikord"]
    assert hit["evidence"]["matched_text"]


def test_suggest_never_returns_udgaar_emner(client):
    # Ticket 0015: 17.21.02 is flagged udgået in the fixture corpus and would
    # otherwise rank FIRST for this query (see
    # test_search_still_returns_udgaar_emner for the unfiltered ranking), so the
    # suggestion path has to drop it before the top-5 cut.
    payload = suggest(client, "befordring til svømmeundervisning")
    numbers = [item["kle_nummer"] for item in payload["suggestions"]]
    assert "17.21.02" not in numbers
    assert all(item["udgaar"] is False for item in payload["suggestions"])


def test_suggest_still_lists_every_active_emne(client):
    # Dropping the udgåede emne must not shorten the list: the fixture corpus has
    # three active emner and all three survive in the suggestion set, still in
    # measured-distance order (ADR-0009).
    payload = suggest(client, "befordring til svømmeundervisning")
    assert {item["kle_nummer"] for item in payload["suggestions"]} == {
        "17.21.01",
        "17.22.01",
        "00.03.04",
    }
    relevanser = [item["relevans"] for item in payload["suggestions"]]
    assert relevanser == sorted(relevanser)


def test_suggest_off_mode_shows_no_udgaar_emner(client):
    # The rule lives at the retrieval/candidate stage, so off mode — which serves
    # the retrieval results unchanged — is covered by the same filter as AI modes.
    payload = suggest(client)
    assert payload["mode"] == "off"
    assert payload["suggestions"]
    assert all(item["udgaar"] is False for item in payload["suggestions"])


def test_suggest_accepts_raw_text_body(client):
    response = client.post(
        "/api/suggest",
        content=SUGGEST_TEXT.encode("utf-8"),
        headers={"Content-Type": "text/plain"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert "17.21.01" in [item["kle_nummer"] for item in payload["suggestions"]]
    relevanser = [item["relevans"] for item in payload["suggestions"]]
    assert relevanser == sorted(relevanser)


def test_suggest_accepts_txt_upload(client):
    response = client.post(
        "/api/suggest",
        files={"file": ("sag.txt", SUGGEST_TEXT.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["filename"] == "sag.txt"
    assert "17.21.01" in [item["kle_nummer"] for item in payload["suggestions"]]
    relevanser = [item["relevans"] for item in payload["suggestions"]]
    assert relevanser == sorted(relevanser)


def test_suggest_accepts_pdf_upload(client):
    pdf = make_pdf("Klage over skolebuskoersel og befordring af elever")
    response = client.post(
        "/api/suggest", files={"file": ("sag.pdf", pdf, "application/pdf")}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "17.21.01" in [item["kle_nummer"] for item in payload["suggestions"]]
    relevanser = [item["relevans"] for item in payload["suggestions"]]
    assert relevanser == sorted(relevanser)


def test_suggest_rejects_too_short_text(client):
    response = client.post("/api/suggest", json={"text": "kort"})
    # 422 (not 400) so the frontend can show its own Danish copy for the case.
    assert response.status_code == 422
    assert "Not enough text" in response.json()["detail"]


def test_suggest_rejects_unsupported_upload(client):
    response = client.post(
        "/api/suggest", files={"file": ("sag.docx", b"whatever", "application/msword")}
    )
    assert response.status_code == 415
    assert "Unsupported file type" in response.json()["detail"]


def test_suggest_rejects_malformed_json(client):
    response = client.post(
        "/api/suggest", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422


def test_suggest_requires_a_file_on_multipart(client):
    response = client.post("/api/suggest", files={"other": ("x.txt", b"abc", "text/plain")})
    assert response.status_code == 422


def test_suggest_reports_database_outage_as_503(client, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(db, "connect", boom)
    response = client.post("/api/suggest", json={"text": SUGGEST_TEXT})
    assert response.status_code == 503


# ---------------------------------------------------------------------------
# POST /api/suggest — provider forking (ADR-0007)
# ---------------------------------------------------------------------------


# ADR-0009: the answer must annotate EVERY retrieved candidate. Building a
# full-coverage answer from the live off-mode list keeps the test honest no
# matter how many emner the fixture corpus retrieves.
def full_coverage_answer(numbers, facet_for=None):
    return json.dumps(
        [
            {
                "kle_nummer": nr,
                "handlingsfacet": facet_for(nr) if facet_for else None,
                "begrundelse": f"Vurdering af {nr}.",
            }
            for nr in numbers
        ]
    )


def test_suggest_llm_mode_annotates_every_candidate_and_keeps_retrieval_order(client, monkeypatch):
    off_mode = suggest(client)["suggestions"]
    order = [item["kle_nummer"] for item in off_mode]

    # The model answers in REVERSED order: under ADR-0009 its order is ignored —
    # presentation is always the measured-distance order.
    answer = full_coverage_answer(list(reversed(order)))
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(llm, "chat_ollama", lambda messages, **kwargs: answer)

    payload = suggest(client)
    assert payload["mode"] == "ollama"
    # Retrieval order wins over the model's order (ADR-0009).
    assert [item["kle_nummer"] for item in payload["suggestions"]] == order
    # Every candidate carries the model's begrundelse — none is dropped.
    for item in payload["suggestions"]:
        assert item["begrundelse"] == f"Vurdering af {item['kle_nummer']}."
    # relevans is still the retrieval distance — the LLM never supplies a number.
    for off_item, llm_item in zip(off_mode, payload["suggestions"]):
        assert llm_item["relevans"] == off_item["relevans"]
    assert "notice" not in payload


def test_suggest_llm_nulls_a_facet_the_emne_does_not_have(client, monkeypatch):
    order = [item["kle_nummer"] for item in suggest(client)["suggestions"]]
    # A26 belongs to 17.21.01, not to 17.22.01 — the model must not invent it.
    answer = full_coverage_answer(order, facet_for=lambda nr: "A26" if nr == "17.22.01" else None)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(llm, "chat_ollama", lambda messages, **kwargs: answer)

    payload = suggest(client)
    item = next(
        candidate for candidate in payload["suggestions"] if candidate["kle_nummer"] == "17.22.01"
    )
    assert item["handlingsfacet"] is None


def test_suggest_llm_mode_never_sees_udgaar_emner(client, monkeypatch):
    # Ticket 0015 + ADR-0009: the filter sits *before* select_candidates, so the
    # model is never asked to annotate an udgået emne and cannot keep one alive.
    query = "befordring til svømmeundervisning"
    order = [item["kle_nummer"] for item in suggest(client, query)["suggestions"]]
    seen: list[list[str]] = []
    real_block = llm.candidate_block

    def recording_block(candidates, limit=llm.CANDIDATE_LIMIT):
        seen.append([candidate["kle_nummer"] for candidate in list(candidates)[:limit]])
        return real_block(candidates, limit=limit)

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(llm, "candidate_block", recording_block)
    monkeypatch.setattr(
        llm, "chat_ollama", lambda messages, **kwargs: full_coverage_answer(order)
    )

    payload = suggest(client, query)
    assert seen, "the LLM prompt must be built from the candidates"
    assert all("17.21.02" not in block for block in seen)
    assert "notice" not in payload  # full coverage over the active candidates
    assert "17.21.02" not in [item["kle_nummer"] for item in payload["suggestions"]]


def test_suggest_llm_failure_falls_back_to_retrieval_with_a_notice(client, monkeypatch):
    baseline = [item["kle_nummer"] for item in suggest(client)["suggestions"]]

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(
        llm, "chat_ollama", lambda messages, **kwargs: "Det kan jeg ikke svare på."
    )

    payload = suggest(client)
    assert payload["mode"] == "ollama"  # the configured mode is still reported
    assert [item["kle_nummer"] for item in payload["suggestions"]] == baseline
    assert all(item["begrundelse"] is None for item in payload["suggestions"])
    assert "notice" in payload


def test_suggest_llm_invented_numbers_are_dropped_and_fall_back(client, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(
        llm,
        "chat_ollama",
        lambda messages, **kwargs: '[{"kle_nummer": "99.99.99", "begrundelse": "?"}]',
    )
    payload = suggest(client)
    numbers = [item["kle_nummer"] for item in payload["suggestions"]]
    assert "99.99.99" not in numbers
    assert "notice" in payload


def test_suggest_openai_mode_without_key_degrades_instead_of_crashing(client, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    payload = suggest(client)
    assert payload["mode"] == "openai"
    assert payload["suggestions"]  # retrieval results still served
    assert "notice" in payload


def test_suggest_openai_mode_uses_the_llm(client, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured = {}

    order = [item["kle_nummer"] for item in suggest(client)["suggestions"]]
    answer = full_coverage_answer(order)

    def fake_chat_openai(messages, **kwargs):
        captured["called"] = True
        return answer

    monkeypatch.setattr(llm, "chat_openai", fake_chat_openai)
    payload = suggest(client)
    assert captured["called"] is True
    assert payload["mode"] == "openai"
    assert [item["kle_nummer"] for item in payload["suggestions"]] == order
    for item in payload["suggestions"]:
        assert item["begrundelse"] == f"Vurdering af {item['kle_nummer']}."
    assert "notice" not in payload


def test_suggest_off_mode_never_calls_an_llm(client, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("off mode must not call an LLM")

    monkeypatch.setattr(llm, "chat_ollama", forbidden)
    monkeypatch.setattr(llm, "chat_openai", forbidden)
    assert suggest(client)["mode"] == "off"


# ---------------------------------------------------------------------------
# POST /api/suggest — dual ranking (ADR-0010, ticket 0016)
# ---------------------------------------------------------------------------


def test_suggest_off_mode_has_no_llm_ranking(client):
    payload = suggest(client)
    assert payload["mode"] == "off"
    # Off mode's response is unchanged in shape (backward compatible).
    assert set(payload) == {"mode", "suggestions"}
    assert "llm_ranking" not in payload


def test_suggest_llm_mode_serves_the_models_ranking_beside_the_vector_order(client, monkeypatch):
    off_mode = suggest(client)["suggestions"]
    order = [item["kle_nummer"] for item in off_mode]
    model_order = list(reversed(order))

    # The model answers in REVERSED order: that order is its ranking (ADR-0010).
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(
        llm, "chat_ollama", lambda messages, **kwargs: full_coverage_answer(model_order)
    )

    payload = suggest(client)
    # The vector-ordered list is untouched: same order, same shape (ADR-0009).
    assert [item["kle_nummer"] for item in payload["suggestions"]] == order

    ranking = payload["llm_ranking"]
    assert [item["kle_nummer"] for item in ranking] == model_order
    # A reordering of the SAME emner — never a different selection.
    assert sorted(item["kle_nummer"] for item in ranking) == sorted(order)
    assert "notice" not in payload

    for item in ranking:
        # Every emne keeps its annotation and its full evidence block.
        assert item["begrundelse"] == f"Vurdering af {item['kle_nummer']}."
        assert item["handlingsfacet"] is None
        assert item["udgaar"] is False
        assert set(item["evidence"]) == {
            "vejledning",
            "stikord",
            "handlingsfacetter",
            "retskildereferencer",
            "matched_text",
        }


def test_suggest_llm_ranking_carries_the_measured_relevans(client, monkeypatch):
    off_mode = suggest(client)["suggestions"]
    relevans_by_number = {item["kle_nummer"]: item["relevans"] for item in off_mode}
    model_order = list(reversed(list(relevans_by_number)))

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(
        llm, "chat_ollama", lambda messages, **kwargs: full_coverage_answer(model_order)
    )

    ranking = suggest(client)["llm_ranking"]
    # relevans is the measured vector distance in BOTH columns — including the
    # less flattering, larger values the model's ranking pushes to the top.
    for item in ranking:
        assert item["relevans"] == relevans_by_number[item["kle_nummer"]]
    assert ranking[0]["relevans"] == max(relevans_by_number.values())
    assert ranking[0]["relevans"] > off_mode[0]["relevans"]


def test_suggest_llm_failure_has_no_llm_ranking(client, monkeypatch):
    baseline = suggest(client)["suggestions"]

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(
        llm, "chat_ollama", lambda messages, **kwargs: "Det kan jeg ikke svare på."
    )

    payload = suggest(client)
    assert "llm_ranking" not in payload  # degraded run: one column only
    assert "notice" in payload
    assert payload["suggestions"] == baseline  # nothing annotated, nothing reordered


def test_suggest_llm_ranking_also_excludes_udgaar_emner(client, monkeypatch):
    # Ticket 0015 holds for both orderings: the pool is filtered before the LLM
    # ever sees it, so the second column cannot revive a retired emne either.
    query = "befordring til svømmeundervisning"
    order = [item["kle_nummer"] for item in suggest(client, query)["suggestions"]]

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(
        llm, "chat_ollama", lambda messages, **kwargs: full_coverage_answer(list(reversed(order)))
    )

    payload = suggest(client, query)
    assert payload["llm_ranking"]  # the feature is active for this query too
    for key in ("suggestions", "llm_ranking"):
        numbers = [item["kle_nummer"] for item in payload[key]]
        assert "17.21.02" not in numbers
        assert all(item["udgaar"] is False for item in payload[key])


def test_suggest_openai_mode_also_serves_the_models_ranking(client, monkeypatch):
    order = [item["kle_nummer"] for item in suggest(client)["suggestions"]]
    model_order = list(reversed(order))

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(
        llm, "chat_openai", lambda messages, **kwargs: full_coverage_answer(model_order)
    )

    payload = suggest(client)
    assert payload["mode"] == "openai"
    assert [item["kle_nummer"] for item in payload["suggestions"]] == order
    assert [item["kle_nummer"] for item in payload["llm_ranking"]] == model_order


# ---------------------------------------------------------------------------
# build_suggestions (seam 1): the dual-ranking contract as a pure function
# ---------------------------------------------------------------------------


PURE_CANDIDATES = [
    {
        "kle_nummer": "17.21.01",
        "emne_titel": "Skolebuskørsel",
        "relevans": 0.12,
        "udgaar": False,
    },
    {
        "kle_nummer": "17.22.01",
        "emne_titel": "Budgetopfølgning",
        "relevans": 0.44,
        "udgaar": False,
    },
]


def fake_selection(numbers):
    return [
        {"kle_nummer": nr, "handlingsfacet": None, "begrundelse": f"Vurdering af {nr}."}
        for nr in numbers
    ]


def test_build_suggestions_off_mode_returns_no_llm_ranking(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("off mode must not call the LLM")

    monkeypatch.setattr(llm, "select_candidates", forbidden)

    suggestions, llm_ranking, notice = main_module.build_suggestions(
        "Klage over skolebussen", PURE_CANDIDATES, provider="off"
    )
    assert [item["kle_nummer"] for item in suggestions] == ["17.21.01", "17.22.01"]
    assert llm_ranking is None
    assert notice is None
    assert all(item["begrundelse"] is None for item in suggestions)


def test_build_suggestions_returns_both_orderings(monkeypatch):
    monkeypatch.setattr(
        llm,
        "select_candidates",
        lambda document_text, candidates, **kwargs: fake_selection(["17.22.01", "17.21.01"]),
    )

    suggestions, llm_ranking, notice = main_module.build_suggestions(
        "Klage over skolebussen", PURE_CANDIDATES, provider="ollama"
    )
    assert notice is None
    # The suggestion list stays in retrieval order, with annotations applied.
    assert [item["kle_nummer"] for item in suggestions] == ["17.21.01", "17.22.01"]
    assert all(item["begrundelse"] for item in suggestions)
    # The ranking is the SAME objects in the model's order.
    assert [item["kle_nummer"] for item in llm_ranking] == ["17.22.01", "17.21.01"]
    assert llm_ranking[0] is suggestions[1]
    assert llm_ranking[1] is suggestions[0]


def test_build_suggestions_degrades_with_the_danish_notice(monkeypatch):
    def boom(document_text, candidates, **kwargs):
        raise llm.LlmError("nope")

    monkeypatch.setattr(llm, "select_candidates", boom)

    suggestions, llm_ranking, notice = main_module.build_suggestions(
        "Klage over skolebussen", PURE_CANDIDATES, provider="ollama"
    )
    assert llm_ranking is None
    assert notice is not None and "kun baseret på søgningen" in notice
    assert [item["kle_nummer"] for item in suggestions] == ["17.21.01", "17.22.01"]
    assert all(item["begrundelse"] is None for item in suggestions)


def test_build_suggestions_refuses_a_partial_ranking(monkeypatch):
    # Defensive branch: a shorter llm_ranking would be a silent lie, so it is
    # dropped (and the vector-ordered list is served alone).
    monkeypatch.setattr(
        llm,
        "select_candidates",
        lambda document_text, candidates, **kwargs: fake_selection(["17.22.01"]),
    )

    suggestions, llm_ranking, notice = main_module.build_suggestions(
        "Klage over skolebussen", PURE_CANDIDATES, provider="ollama"
    )
    assert llm_ranking is None
    assert notice is None
    assert len(suggestions) == 2


# ---------------------------------------------------------------------------
# GET /api/hierarchy
# ---------------------------------------------------------------------------


def test_hierarchy_returns_the_lean_tree(client):
    tree = client.get("/api/hierarchy").json()
    assert [hg["nr"] for hg in tree["hovedgrupper"]] == ["00", "17"]
    folkeskole = next(hg for hg in tree["hovedgrupper"] if hg["nr"] == "17")
    assert folkeskole["titel"] == "Folkeskoleundervisning"
    assert [gruppe["nr"] for gruppe in folkeskole["grupper"]] == ["17.21", "17.22"]
    emner = folkeskole["grupper"][0]["emner"]
    assert [emne["nr"] for emne in emner] == ["17.21.01", "17.21.02"]
    assert set(emner[0]) == {"nr", "titel", "udgaar"}
    assert emner[1]["udgaar"] is True


def test_hierarchy_never_contains_embeddings_or_vejledning(client):
    body = client.get("/api/hierarchy").text
    assert "embedding" not in body
    assert "vejledning" not in body


# ---------------------------------------------------------------------------
# GET /api/emner/{nr}
# ---------------------------------------------------------------------------


def test_emne_details(client):
    payload = client.get("/api/emner/17.21.01").json()
    assert payload["kle_nummer"] == "17.21.01"
    assert payload["emne_titel"] == "Skolebuskørsel"
    assert payload["hovedgruppe_titel"] == "Folkeskoleundervisning"
    assert payload["gruppe_titel"] == "Befordring af elever"
    assert payload["vejledning"].startswith("Emnet dækker bl.a. sager om")
    assert payload["stikord"] == ["skolebus, befordring", "Skolebuskørsel [=Emne]"]
    assert payload["handlingsfacetter"] == [{"nr": "A26", "titel": "Procedurer mv."}]
    assert payload["retskildereferencer"][0]["titel"] == "Lov om folkeskolen"
    assert payload["udgaar"] is False


def test_emne_details_404_for_unknown_number(client):
    response = client.get("/api/emner/99.99.99")
    assert response.status_code == 404
    assert "Unknown KLE number" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /api/search
# ---------------------------------------------------------------------------


def test_search_ranks_hybrid_results_with_relevans(client):
    payload = client.get("/api/search", params={"q": "skolebuskørsel befordring"}).json()
    assert payload["query"] == "skolebuskørsel befordring"
    assert payload["results"]
    # Presentation order follows the measured distance, so the first result IS
    # the nearest and the list never contradicts its relevans bars.
    relevanser = [row["relevans"] for row in payload["results"]]
    assert relevanser == sorted(relevanser)
    assert isinstance(payload["results"][0]["relevans"], float)
    # The exact-title hit stays in the candidate set wherever the distance puts it.
    hit = next(row for row in payload["results"] if row["kle_nummer"] == "17.21.01")
    assert hit["emne_titel"] == "Skolebuskørsel"


def test_search_is_deterministic_and_never_calls_an_llm(client, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("search must be deterministic, no LLM")

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(llm, "chat_ollama", forbidden)
    first = client.get("/api/search", params={"q": "befordring elever"}).json()
    second = client.get("/api/search", params={"q": "befordring elever"}).json()
    assert first == second


def test_search_requires_a_query(client):
    assert client.get("/api/search").status_code == 422
    assert client.get("/api/search", params={"q": ""}).status_code == 422


def test_search_respects_limit(client):
    payload = client.get("/api/search", params={"q": "befordring", "limit": 1}).json()
    assert len(payload["results"]) == 1


def test_search_still_returns_udgaar_emner(client):
    # Ticket 0015 scope guard: the browse path keeps udgåede emner searchable and
    # flagged — only POST /api/suggest hides them.
    payload = client.get(
        "/api/search", params={"q": "befordring til svømmeundervisning"}
    ).json()
    numbers = [row["kle_nummer"] for row in payload["results"]]
    assert "17.21.02" in numbers
    udgaar = next(row for row in payload["results"] if row["kle_nummer"] == "17.21.02")
    assert udgaar["udgaar"] is True


def test_hierarchy_still_lists_udgaar_emner(client):
    # Same scope guard, tree form: the udgåede emne is still browsable.
    tree = client.get("/api/hierarchy").json()
    emner = {
        emne["nr"]: emne["udgaar"]
        for hovedgruppe in tree["hovedgrupper"]
        for gruppe in hovedgruppe["grupper"]
        for emne in gruppe["emner"]
    }
    assert emner["17.21.02"] is True


# ---------------------------------------------------------------------------
# POST /api/reindex
# ---------------------------------------------------------------------------


def test_reindex_starts_a_background_thread(client, monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def blocking_run():
        started.set()
        release.wait(5)

    monkeypatch.setattr(main_module, "_reindex_thread", None)
    monkeypatch.setattr(main_module, "run_reindex", blocking_run)

    try:
        assert client.post("/api/reindex").json() == {"accepted": True}
        assert started.wait(5)
        assert client.get("/api/health").json()["reindex_running"] is True
        # Second call while the first is running is a conflict, not a second run.
        assert client.post("/api/reindex").status_code == 409
    finally:
        release.set()
        thread = main_module._reindex_thread
        if thread is not None:
            thread.join(5)


def test_reindex_conflicts_with_an_ingestion_started_elsewhere(client, fake_db, monkeypatch):
    monkeypatch.setattr(main_module, "_reindex_thread", None)
    fake_db.meta["status"] = db.STATUS_RUNNING
    response = client.post("/api/reindex")
    assert response.status_code == 409
    assert "already running" in response.json()["detail"]


def test_run_reindex_forces_a_full_reingestion(monkeypatch):
    calls = []
    monkeypatch.setattr(
        main_module.ingest_kle, "run_ingestion", lambda **kwargs: calls.append(kwargs) or 0
    )
    main_module.run_reindex()
    assert calls == [{"force": True}]


def test_run_reindex_swallows_ingestion_crashes(monkeypatch):
    # run_ingestion records failures in ingestion_meta; the thread must not die loudly.
    def boom(**kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(main_module.ingest_kle, "run_ingestion", boom)
    main_module.run_reindex()  # must not raise
