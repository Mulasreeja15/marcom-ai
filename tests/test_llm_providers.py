"""Provider-agnostic LLM layer: Gemini / Groq adapters (mocked HTTP), structured
output, tool calling, rate-limit retry, zero-cost safety rules, grounding, hybrid RAG."""
import asyncio
import json

import httpx
import pytest

from app import config, llm, rag
from app.llm import base


@pytest.fixture()
def http(client, monkeypatch):
    """Route every provider call to a scripted handler; record requests."""
    state = {"handler": None, "requests": []}

    def handler(request):
        state["requests"].append(request)
        return state["handler"](request)

    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **k: real(*a, transport=httpx.MockTransport(handler), **k))
    return state


def run_with_used(coro_fn):
    """llm.used() is a ContextVar: read it inside the same task, as the agents do."""
    async def inner():
        out = await coro_fn()
        return out, llm.used()
    return asyncio.run(inner())


def gemini_reply(text=None, call=None, finish="STOP"):
    parts = ([{"text": text}] if text is not None else []) + ([{"functionCall": call}] if call else [])
    return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}, "finishReason": finish}],
                                     "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7}})


def use(monkeypatch, **kv):
    for k, v in kv.items():
        monkeypatch.setattr(config.settings, k, v)


SECRET = "AIzaSy-TEST-SECRET-123456"


def test_auto_selects_free_provider_and_never_paid(client, monkeypatch):
    assert llm.mode() == "local-simulation"
    use(monkeypatch, aoai_endpoint="https://x", aoai_key="k", aoai_deployment="d")  # paid creds present
    assert llm.mode() == "local-simulation"          # ...but auto never picks a paid provider
    use(monkeypatch, groq_api_key="gk")
    assert llm.mode() == "groq"
    use(monkeypatch, gemini_api_key="gem")
    assert llm.mode() == "gemini"                    # gemini first, groq second
    use(monkeypatch, llm_fallback="azure_openai,groq")
    assert [p.name for p in llm.chain()] == ["gemini", "groq"]  # paid fallback refused
    use(monkeypatch, llm_provider="simulation")
    assert llm.mode() == "local-simulation"


def test_placeholder_key_is_not_configured(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "PASTE_YOUR_GEMINI_API_KEY_HERE")
    assert config.Settings().gemini_api_key == ""


def test_gemini_structured_output_request_shape(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET, gemini_model="gemini-test-lite", llm_max_output_tokens=321)
    http["handler"] = lambda r: gemini_reply('```json\n{"title": "T", "body": "B"}\n```')
    out, used = run_with_used(lambda: llm.chat_json("sys", "user", temperature=0.2))
    assert out == {"title": "T", "body": "B"} and used == "gemini:gemini-test-lite"
    req = http["requests"][0]
    assert req.url.path == "/v1beta/models/gemini-test-lite:generateContent"
    assert req.headers["x-goog-api-key"] == SECRET and SECRET not in str(req.url)  # key in header, not URL
    body = json.loads(req.content)
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"
    assert body["generationConfig"] == {"maxOutputTokens": 321, "temperature": 0.2, "responseMimeType": "application/json"}
    st = llm.status()["providers"]["gemini"]
    assert st["today"]["requests"] == 1 and st["today"]["tokens_in"] == 11 and st["today"]["tokens_out"] == 7


def test_gemini_tool_calling(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET)
    http["handler"] = lambda r: gemini_reply(call={"name": "check_compliance", "args": {"text": "best ever"}})
    tools = [llm.ToolSpec("check_compliance", "d", {"type": "object", "properties": {"text": {"type": "string"}}}),
             llm.ToolSpec("get_governance_kpis", "d", {"type": "object", "properties": {}})]
    out = asyncio.run(llm.chat_tools("sys", "u", tools))
    assert out["tool_calls"] == [{"name": "check_compliance", "args": {"text": "best ever"}}]
    decls = json.loads(http["requests"][0].content)["tools"][0]["functionDeclarations"]
    assert "parameters" not in decls[1]  # Gemini rejects empty OBJECT schemas
    assert "responseMimeType" not in json.loads(http["requests"][0].content)["generationConfig"]


def test_orchestrator_uses_llm_tool_routing(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET)
    calls = iter([gemini_reply(call={"name": "check_compliance", "args": {"text": "100% guaranteed!!"}}),
                  gemini_reply('{"findings": []}')])  # 2nd call = AI second-opinion review
    http["handler"] = lambda r: next(calls)
    r = client_post(http, "/api/chat", {"message": "can you look at this copy: 100% guaranteed!!"})
    assert r["agent"] == "compliance" and r["router"].startswith("gemini:") and "BLOCKED" in r["reply"]


def client_post(http, path, body):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        return c.post(path, json=body).json()


def test_groq_openai_compatible_with_tools(http, monkeypatch):
    use(monkeypatch, groq_api_key="gsk_test", groq_model="openai/gpt-oss-20b")
    http["handler"] = lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": None, "tool_calls": [
            {"function": {"name": "get_governance_kpis", "arguments": "{}"}}]}, "finish_reason": "tool_calls"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2}})
    out = asyncio.run(llm.chat_tools("s", "u", [llm.ToolSpec("get_governance_kpis", "d", {"type": "object", "properties": {}})]))
    assert out["tool_calls"][0]["name"] == "get_governance_kpis"
    req = http["requests"][0]
    assert str(req.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer gsk_test"
    body = json.loads(req.content)
    assert body["model"] == "openai/gpt-oss-20b" and body["tool_choice"] == "auto" and "max_completion_tokens" in body


def test_rate_limit_retry_honours_retry_after(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET, llm_max_retries=2)
    replies = iter([httpx.Response(429, headers={"retry-after": "0"}, json={"error": {"message": "quota"}}),
                    httpx.Response(429, json={"error": {"message": "quota", "details": [{"retryDelay": "0s"}]}}),
                    gemini_reply('{"ok": true}')])
    http["handler"] = lambda r: next(replies)
    assert asyncio.run(llm.chat_json("s", "u")) == {"ok": True}
    assert len(http["requests"]) == 3


def test_rate_limit_too_long_fails_fast_to_free_fallback_then_local(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET, groq_api_key="gsk", llm_fallback="groq", llm_max_retry_wait=5)

    def handler(r):
        if "googleapis" in str(r.url):
            return httpx.Response(429, headers={"retry-after": "3600"}, json={"error": {"message": f"quota {SECRET}"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"via": "groq"}'}, "finish_reason": "stop"}]})

    http["handler"] = handler
    out, used = run_with_used(lambda: llm.chat_json("s", "u"))
    assert out == {"via": "groq"} and used.startswith("groq:")
    err = llm.status()["providers"]["gemini"]["last_error"]
    assert "rate_limit" in err and SECRET not in err and "***" in err   # key redacted from errors
    http["handler"] = lambda r: httpx.Response(503, headers={"retry-after": "3600"}, json={})
    out, used = run_with_used(lambda: llm.chat_json("s", "u"))
    assert out is None and used == "local"


def test_daily_cap_and_truncation(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET, llm_daily_request_limit=1)
    http["handler"] = lambda r: gemini_reply(text="", finish="MAX_TOKENS")
    assert asyncio.run(llm.chat_json("s", "u")) is None
    assert "truncated" in llm.status()["providers"]["gemini"]["last_error"]
    assert asyncio.run(llm.chat_json("s", "u")) is None
    assert len(http["requests"]) == 1 and "daily request cap" in llm.status()["providers"]["gemini"]["last_error"]


def test_malformed_json_gets_one_repair_attempt(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET)
    replies = iter([gemini_reply("not json at all"), gemini_reply('{"fixed": 1}')])
    http["handler"] = lambda r: next(replies)
    assert asyncio.run(llm.chat_json("s", "u")) == {"fixed": 1}


def test_grounded_answer_validates_citations(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET)
    http["handler"] = lambda r: gemini_reply('{"answer": "Append Terms apply. [1]", "citations": [1, 9]}')
    ans = asyncio.run(rag.answer("When do I need Terms apply?"))
    assert ans["grounded"] and ans["citations"] == [1] and ans["mode"].startswith("gemini:")
    prompt = json.loads(http["requests"][0].content)["contents"][0]["parts"][0]["text"]
    assert '<source id="1"' in prompt  # sources delimited as data
    http["handler"] = lambda r: gemini_reply('{"answer": "Trust me, no citations needed.", "citations": []}')
    ans = asyncio.run(rag.answer("When do I need Terms apply?"))
    assert ans["mode"].startswith("local-extractive (llm answer rejected") and "[" in ans["answer"]


def test_hybrid_retrieval_with_optional_gemini_embeddings(http, monkeypatch):
    hits = rag.search("unsubscribe from texts", 3)          # synonym expansion + n-grams, no network
    assert any("SMS" in h["section"] for h in hits) and set(hits[0]["retrievers"]) <= {"bm25", "ngram"}
    use(monkeypatch, gemini_api_key=SECRET, rag_embeddings="gemini")

    def handler(r):
        reqs = json.loads(r.content)["requests"]
        return httpx.Response(200, json={"embeddings": [{"values": [1.0 if "SMS" in q["content"]["parts"][0]["text"] else 0.1, 0.5]}
                                                        for q in reqs]})
    http["handler"] = handler
    hits = asyncio.run(rag.search_hybrid("opt out of SMS", 3))
    assert "dense" in hits[0]["retrievers"]
    n = len(http["requests"])
    asyncio.run(rag.search_hybrid("opt out of SMS", 3))
    assert len(http["requests"]) == n + 1  # chunk vectors cached; only the query is embedded again


def test_seeding_never_spends_llm_quota(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET)
    http["handler"] = lambda r: pytest.fail("seeding must not call the LLM")
    from app import seed
    asyncio.run(seed.seed_demo())
    assert http["requests"] == []


def test_redact_helper(monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET)
    assert base.redact(f"bad key {SECRET} and ?key=AIzaSyABCDEFGHIJKLMNOP") == "bad key *** and ?key=***"


def test_parse_json_tolerates_raw_newlines_in_strings():
    from app.llm.base import LLMError, parse_json
    assert parse_json('{"title": "Hi", "body": "Line one\nLine two"}')["body"] == "Line one\nLine two"
    with pytest.raises(LLMError, match=r"malformed JSON \(Expecting"):
        parse_json('{"a": 1 "b": 2}')


def test_server_overload_backs_off_longer_than_rate_limit(http, monkeypatch):
    use(monkeypatch, gemini_api_key=SECRET, llm_max_retries=2)
    waits = []

    async def fake_sleep(s):
        waits.append(s)
    monkeypatch.setattr(base.asyncio, "sleep", fake_sleep)
    replies = iter([httpx.Response(503, json={"error": {"message": "high demand"}})] * 2
                   + [gemini_reply('{"ok": true}')])
    http["handler"] = lambda r: next(replies)
    assert asyncio.run(llm.chat_json("s", "u")) == {"ok": True}
    assert waits == [2, 4]
