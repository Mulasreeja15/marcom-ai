"""Provider-agnostic LLM gateway used by every agent.

Selection (env only, no code changes):
  LLM_PROVIDER = auto | simulation | gemini | groq | azure_openai
    auto -> first configured FREE provider (gemini, then groq), else local simulation.
    azure_openai is PAID and is only used when selected explicitly.
  LLM_FALLBACK = comma list of FREE providers tried after the primary fails.
    Paid providers are refused here, so a failure can never escalate to paid usage.
After the chain is exhausted every agent falls back to its deterministic local engine.

Zero-dollar guard-rails: client-side throttle (LLM_RPM), retry with Retry-After on
429/5xx (bounded by LLM_MAX_RETRIES / LLM_MAX_RETRY_WAIT), a persisted per-provider
daily request cap (LLM_DAILY_REQUEST_LIMIT) and token limits (LLM_MAX_OUTPUT_TOKENS).
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import time
from datetime import date
from typing import Any

import httpx  # noqa: F401  (re-exported so tests can patch llm.httpx.AsyncClient)

from app import config, db
from app.llm.base import LLMError, LLMRequest, LLMResponse, ToolSpec, parse_json, redact
from app.llm.providers import FREE_ORDER, PROVIDERS, Provider

log = logging.getLogger("marcom.llm")
__all__ = ["chat_json", "chat_tools", "embed", "mode", "used", "status", "reset_state", "ToolSpec", "LLMError"]

_used: contextvars.ContextVar[str] = contextvars.ContextVar("llm_used", default="local")
_force_local: contextvars.ContextVar[bool] = contextvars.ContextVar("llm_force_local", default=False)


class local_only:
    """Context manager: run agents on local engines (e.g. demo seeding) to save free-tier quota."""

    def __enter__(self):
        self._token = _force_local.set(True)

    def __exit__(self, *exc):
        _force_local.reset(self._token)
_stats: dict[str, dict[str, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}
_last_call: dict[str, float] = {}


def _stat(name: str) -> dict[str, Any]:
    return _stats.setdefault(name, {"calls": 0, "failures": 0, "last_error": None, "last_error_at": None,
                                    "last_ok_at": None, "tokens_in": 0, "tokens_out": 0})


def reset_state() -> None:
    _stats.clear()
    _last_call.clear()
    _locks.clear()
    for p in PROVIDERS.values():
        if hasattr(type(p), "omit_temperature"):
            type(p).omit_temperature = False


def primary() -> Provider | None:
    choice = config.settings.llm_provider
    if choice in ("simulation", "local", "off", "none"):
        return None
    if choice in ("", "auto"):
        return next((PROVIDERS[n] for n in FREE_ORDER if PROVIDERS[n].configured()), None)
    p = PROVIDERS.get(choice)
    if p is None:
        log.warning("Unknown LLM_PROVIDER=%s; using local simulation", choice)
        return None
    return p if p.configured() else None


def chain() -> list[Provider]:
    first = primary()
    out = [first] if first else []
    for name in [n.strip() for n in config.settings.llm_fallback.split(",") if n.strip()]:
        p = PROVIDERS.get(name)
        if p is None or p in out or not p.configured():
            continue
        if p.paid:
            log.warning("LLM_FALLBACK refuses paid provider %s (zero-cost policy)", name)
            continue
        out.append(p)
    return out


def mode() -> str:
    p = primary()
    return p.name if p else "local-simulation"


def used() -> str:
    """Which provider:model produced the most recent result in this task ('local' if none)."""
    return _used.get()


def _rpm(p: Provider) -> float:
    raw = config.settings.llm_rpm
    return float(raw) if raw else float(p.default_rpm)


async def _throttle(p: Provider) -> None:
    rpm = _rpm(p)
    if rpm <= 0:
        return
    lock = _locks.setdefault(p.name, asyncio.Lock())
    async with lock:
        wait = _last_call.get(p.name, 0) + 60.0 / rpm - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call[p.name] = time.monotonic()


def _today_requests(name: str) -> int:
    row = db.one("SELECT requests FROM llm_usage WHERE day = ? AND provider = ?", (date.today().isoformat(), name))
    return row["requests"] if row else 0


def _record_usage(name: str, ok: bool, resp: LLMResponse | None) -> None:
    db.execute("""INSERT INTO llm_usage (day, provider, requests, failures, tokens_in, tokens_out)
                  VALUES (?, ?, 1, ?, ?, ?)
                  ON CONFLICT(day, provider) DO UPDATE SET requests = requests + 1,
                  failures = failures + excluded.failures, tokens_in = tokens_in + excluded.tokens_in,
                  tokens_out = tokens_out + excluded.tokens_out""",
               (date.today().isoformat(), name, 0 if ok else 1, resp.tokens_in if resp else 0,
                resp.tokens_out if resp else 0))


def _fail(p: Provider, message: str) -> None:
    st = _stat(p.name)
    st.update(failures=st["failures"] + 1, last_error=redact(message)[:400], last_error_at=db.now())
    log.warning("LLM provider %s failed: %s", p.name, redact(message))


async def _complete(req: LLMRequest) -> tuple[LLMResponse, Provider] | None:
    if _force_local.get():
        _used.set("local")
        return None
    for p in chain():
        limit = config.settings.llm_daily_request_limit
        if limit and _today_requests(p.name) >= limit:
            _fail(p, f"daily request cap reached ({limit}, LLM_DAILY_REQUEST_LIMIT); skipped")
            continue
        await _throttle(p)
        st = _stat(p.name)
        st["calls"] += 1
        try:
            resp = await p.complete(req)
        except LLMError as exc:
            _record_usage(p.name, False, None)
            _fail(p, f"[{exc.kind}] {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - never let a provider bug break the workflow
            _record_usage(p.name, False, None)
            _fail(p, f"[unexpected] {exc!r}")
            continue
        _record_usage(p.name, True, resp)
        st.update(last_ok_at=db.now(), tokens_in=st["tokens_in"] + resp.tokens_in,
                  tokens_out=st["tokens_out"] + resp.tokens_out)
        _used.set(f"{p.name}:{p.model}")
        return resp, p
    _used.set("local")
    return None


async def chat_json(system: str, user: str, temperature: float | None = 0.4,
                    max_tokens: int | None = None) -> dict[str, Any] | None:
    """Structured output: returns a JSON object, or None => caller uses its local engine."""
    req = LLMRequest(system, user, json_mode=True, temperature=temperature, max_tokens=max_tokens)
    for _ in range(2):  # one repair attempt if the model returns malformed JSON
        out = await _complete(req)
        if out is None:
            return None
        resp, p = out
        try:
            return parse_json(resp.text)
        except LLMError as exc:
            # Diagnostics only (never the content): finish reason + length tell truncation from bad formatting.
            _fail(p, f"[bad_response] {exc} (finishReason={resp.finish_reason or 'n/a'}, {len(resp.text)} chars)")
            req = LLMRequest(system + "\nReturn ONLY a valid JSON object, no prose.", user,
                             json_mode=True, temperature=0, max_tokens=max_tokens)
    _used.set("local")
    return None


async def chat_tools(system: str, user: str, tools: list[ToolSpec]) -> dict[str, Any] | None:
    """Tool calling: returns {"tool_calls": [{"name", "args"}], "text"} or None."""
    req = LLMRequest(system, user, json_mode=False, temperature=0, tools=tools)
    out = await _complete(req)
    if out is None:
        return None
    resp, _ = out
    names = {t.name for t in tools}
    calls = [c for c in resp.tool_calls if c["name"] in names]  # ignore hallucinated tools
    return {"tool_calls": calls, "text": resp.text}


async def embed(texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]] | None:
    """Embeddings from the (free) Gemini provider when RAG_EMBEDDINGS=gemini; None otherwise."""
    p = PROVIDERS["gemini"]
    if _force_local.get() or config.settings.rag_embeddings != "gemini" or not p.configured() or not texts:
        return None
    limit = config.settings.llm_daily_request_limit
    if limit and _today_requests("gemini-embeddings") >= limit:
        _fail(p, "daily embedding request cap reached; using local retrieval only")
        return None
    await _throttle(p)
    try:
        vectors = await p.embed(texts, task)
    except LLMError as exc:
        _record_usage("gemini-embeddings", False, None)
        _fail(p, f"[embeddings:{exc.kind}] {exc}")
        return None
    _record_usage("gemini-embeddings", True, None)
    return vectors


def status() -> dict[str, Any]:
    p = primary()
    today = {r["provider"]: r for r in db.query("SELECT * FROM llm_usage WHERE day = ?", (date.today().isoformat(),))}
    providers = {}
    for name, prov in PROVIDERS.items():
        providers[name] = {"configured": prov.configured(), "paid": prov.paid, "model": prov.model,
                           "rpm_limit": _rpm(prov), "omit_temperature": bool(getattr(prov, "omit_temperature", False)),
                           "today": {k: today.get(name, {}).get(k, 0) for k in ("requests", "failures", "tokens_in", "tokens_out")},
                           **_stat(name)}
    active = providers[p.name] if p else _stat("local")
    return {"mode": mode(), "provider": p.name if p else None, "model": p.model if p else None,
            "chain": [c.name for c in chain()], "daily_request_limit": config.settings.llm_daily_request_limit,
            "max_output_tokens": config.settings.llm_max_output_tokens, "embeddings": config.settings.rag_embeddings,
            "providers": providers,
            **{k: active.get(k) for k in ("calls", "failures", "last_error", "last_error_at", "last_ok_at")},
            "omit_temperature": bool(active.get("omit_temperature"))}
