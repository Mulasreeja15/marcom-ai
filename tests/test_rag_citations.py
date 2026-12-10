"""Regression: a grounded LLM answer whose citations are only declared in the JSON `citations`
list (no inline [n] markers) must be kept, not replaced by the local extractive fallback,
while invalid/absent citations are still rejected."""
import asyncio

import pytest

from app import llm, rag

Q = "When must marketing copy include 'Terms apply.'?"
GEMINI_SHAPE = {"answer": "Marketing copy must include 'Terms apply.' whenever it mentions a price or a "
                          "promotional offer.", "citations": [2]}   # as observed from gemini-3.5-flash-lite


def run(monkeypatch, result):
    async def fake_chat_json(*a, **k):
        return result
    monkeypatch.setattr(rag.llm, "chat_json", fake_chat_json)
    monkeypatch.setattr(rag.llm, "used", lambda: "gemini")
    return asyncio.run(rag.answer(Q))


@pytest.fixture()
def kb(client):  # app started on a fresh DB: knowledge ingested and indexed
    return client


def test_declared_only_citations_are_kept_and_marked_inline(kb, monkeypatch):
    out = run(monkeypatch, dict(GEMINI_SHAPE))
    assert out["mode"] == "gemini" and out["grounded"] is True
    assert out["citations"] == [2] and out["answer"].endswith("[2]")


def test_inline_citations_unchanged(kb, monkeypatch):
    out = run(monkeypatch, {"answer": "Offers need 'Terms apply.' [1].", "citations": [1]})
    assert out["mode"] == "gemini" and out["answer"] == "Offers need 'Terms apply.' [1]." and out["citations"] == [1]


@pytest.mark.parametrize("cited", [[], None, [99], [0], [2, 99], ["2"], [True], "2"])
def test_invalid_declared_citations_still_rejected(kb, monkeypatch, cited):
    out = run(monkeypatch, {"answer": "Offers need a disclaimer.", "citations": cited})
    assert out["mode"].startswith("local-extractive")


def test_inline_out_of_range_still_rejected(kb, monkeypatch):
    out = run(monkeypatch, {"answer": "Offers need a disclaimer [7].", "citations": [7]})
    assert out["mode"].startswith("local-extractive")


def test_not_found_answer_is_never_marked_grounded(kb, monkeypatch):
    out = run(monkeypatch, {"answer": "I could not find this in the sources.", "citations": [1]})
    assert not (out["mode"] == "gemini" and out["grounded"])


def test_attach_helper_unit():
    assert rag.attach_declared_citations("A claim.", [3, 1, 3], 4) == "A claim. [1][3]"
    assert rag.attach_declared_citations("A claim [1].", [1], 4) is None
    assert rag.attach_declared_citations("A claim.", [5], 4) is None
