r"""Validate live LLM connectivity for the configured provider (from .env).

Usage:  .venv\Scripts\python scripts\check_llm.py [--embeddings]
Makes ~4 small requests (well within free-tier limits). API keys are never printed.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app import config, db, llm, rag  # noqa: E402  (loads .env)
from app.llm.base import redact  # noqa: E402


def masked(v: str) -> str:
    return f"set ({len(v)} chars)" if v else "(missing)"


async def gemini_models() -> list[str]:
    s = config.settings
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{s.gemini_base_url}/models", params={"pageSize": 1000},
                        headers={"x-goog-api-key": s.gemini_api_key})
    if r.status_code != 200:
        raise RuntimeError(redact(f"HTTP {r.status_code}: {r.text[:200]}"))
    return [m["name"].removeprefix("models/") for m in r.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])]


def step(ok: bool, label: str, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}{(' - ' + detail) if detail else ''}")
    return ok


async def main(check_embeddings: bool) -> int:
    s = config.settings
    print("LLM configuration (.env):")
    print(f"  LLM_PROVIDER   = {s.llm_provider}   -> active: {llm.mode()}")
    print(f"  GEMINI_API_KEY = {masked(s.gemini_api_key)}   GEMINI_MODEL = {s.gemini_model}")
    print(f"  GROQ_API_KEY   = {masked(s.groq_api_key)}   GROQ_MODEL = {s.groq_model}")
    print(f"  fallback chain = {[p.name for p in llm.chain()]}   daily cap = {s.llm_daily_request_limit}")
    if llm.mode() == "local-simulation":
        print("\nNo LLM provider is active. Paste your key into marcom-ai/.env (the GEMINI_API_KEY line).")
        return 2
    p = llm.primary()
    if p.paid and "--allow-paid" not in sys.argv:
        print("\nREFUSING: the active provider is PAID. Use LLM_PROVIDER=gemini/groq, or pass --allow-paid.")
        return 3
    db.init_db()
    rag.ingest_folder()
    rag.rebuild()
    results = []
    print("\nChecks:")
    if p.name == "gemini":
        try:
            models = await gemini_models()
        except Exception as exc:  # noqa: BLE001
            step(False, "list models available to this key", str(exc))
            return 1
        ok = s.gemini_model in models
        lite = sorted(m for m in models if "flash-lite" in m)
        results.append(step(ok, f"model '{s.gemini_model}' available to this key",
                            "" if ok else f"not found; flash-lite models available: {lite[:6]}"))
        if not ok:
            return 1

    out = await llm.chat_json('Reply with the JSON object {"ok": true, "word": "zava"}.', "ping", temperature=0)
    results.append(step(bool(out and out.get("ok") is True), "structured JSON output",
                        str(out) if out else str(llm.status()["last_error"])))

    tools = [llm.ToolSpec("check_compliance", "Review marketing copy for brand compliance.",
                          {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}),
             llm.ToolSpec("get_governance_kpis", "Return governance KPIs.", {"type": "object", "properties": {}})]
    tc = await llm.chat_tools("Route the request to exactly one tool.", 'Please review this copy: "The best camera ever!!"', tools)
    name = tc["tool_calls"][0]["name"] if tc and tc["tool_calls"] else None
    results.append(step(name == "check_compliance", "tool calling (function selection)", f"chose {name}"))

    ans = await rag.answer("When must marketing copy include 'Terms apply.'?")
    results.append(step(ans["grounded"] and not ans["mode"].startswith("local"),
                        "grounded RAG answer with valid citations", f"mode={ans['mode']} citations={ans['citations']}"))
    print(f"      answer: {ans['answer'][:220]}")

    if check_embeddings and p.name == "gemini":
        vec = await llm.embed(["test"], "RETRIEVAL_QUERY") if s.rag_embeddings == "gemini" else None
        results.append(step(bool(vec), "Gemini embeddings", f"dim={len(vec[0])}" if vec else "set RAG_EMBEDDINGS=gemini"))

    st = llm.status()["providers"][p.name]
    print(f"\nUsage today for {p.name}: {st['today']}")
    if all(results):
        print("\nSUCCESS: live LLM is working. Restart the server to use it.")
        return 0
    print(f"\nSOME CHECKS FAILED. Last error: {st['last_error']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main("--embeddings" in sys.argv)))
