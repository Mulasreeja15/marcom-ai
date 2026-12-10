"""Provider-agnostic LLM primitives: request/response types, errors, HTTP retry
with rate-limit handling, robust JSON extraction and secret redaction."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from app import config


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema (object)


@dataclass
class LLMRequest:
    system: str
    user: str
    json_mode: bool = True
    temperature: float | None = 0.4
    max_tokens: int | None = None
    tools: list[ToolSpec] = field(default_factory=list)


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    finish_reason: str = ""


class LLMError(Exception):
    """kind: auth | forbidden | not_found | rate_limit | bad_request | server | network | bad_response | truncated"""

    def __init__(self, kind: str, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.kind, self.retry_after = kind, retry_after


HINTS = {
    "auth": "invalid API key (or key missing/revoked)",
    "forbidden": "access denied (key restrictions, region, or API not enabled for the project)",
    "not_found": "model/deployment or endpoint not found (check the model name)",
    "rate_limit": "rate limited / free-tier quota reached (wait, lower LLM_RPM, or try tomorrow)",
    "bad_request": "request rejected by the provider",
    "server": "provider temporarily unavailable",
}


def secrets() -> list[str]:
    s = config.settings
    return [v for v in (s.gemini_api_key, s.groq_api_key, s.aoai_key) if v and len(v) >= 6]


def redact(text: str) -> str:
    """Never let an API key reach logs, the DB or the UI."""
    for secret in secrets():
        text = text.replace(secret, "***")
    return re.sub(r"(key=)[A-Za-z0-9_\-]{10,}", r"\1***", text)


def _retry_after(resp: httpx.Response) -> float | None:
    header = resp.headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    try:  # Gemini: error.details[].retryDelay = "12s"
        for d in resp.json().get("error", {}).get("details", []):
            if "retryDelay" in d:
                return float(str(d["retryDelay"]).rstrip("s"))
    except (json.JSONDecodeError, AttributeError, ValueError, TypeError):
        pass
    return None


def _error(resp: httpx.Response) -> LLMError:
    kind = {400: "bad_request", 401: "auth", 403: "forbidden", 404: "not_found", 429: "rate_limit"}.get(
        resp.status_code, "server" if resp.status_code >= 500 else "bad_request")
    try:
        body = resp.json()
        err = body.get("error", body)
        detail = err.get("message", "") if isinstance(err, dict) else str(err)
    except (json.JSONDecodeError, AttributeError):
        detail = resp.text[:200]
    msg = f"HTTP {resp.status_code}: {HINTS.get(kind, 'error')}. {detail}".strip()
    return LLMError(kind, redact(msg)[:500], _retry_after(resp))


async def post_json(url: str, payload: dict, headers: dict) -> dict:
    """POST with bounded retries on 429/5xx, honouring Retry-After / RetryInfo."""
    s = config.settings
    attempt = 0
    async with httpx.AsyncClient(timeout=s.llm_timeout) as client:
        while True:
            try:
                resp = await client.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                raise LLMError("network", redact(f"network error: {exc!r}")) from None
            if resp.status_code < 400:
                try:
                    return resp.json()
                except json.JSONDecodeError:
                    raise LLMError("bad_response", "provider returned non-JSON body") from None
            err = _error(resp)
            retryable = resp.status_code == 429 or resp.status_code >= 500
            # Overloaded servers (5xx, e.g. Gemini 503 "high demand") get a longer backoff than 429s.
            wait = err.retry_after if err.retry_after is not None else 2 ** (attempt + (resp.status_code >= 500))
            if not retryable or attempt >= s.llm_max_retries or wait > s.llm_max_retry_wait:
                raise err
            attempt += 1
            await asyncio.sleep(wait)


def parse_json(text: str) -> dict[str, Any]:
    """Accept raw JSON, ```json fenced JSON, or JSON embedded in prose."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    # strict=False: models often put raw newlines/tabs inside string values (e.g. multi-line email bodies).
    try:
        value = json.loads(text, strict=False)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("bad_response", "model did not return JSON") from None
        try:
            value = json.loads(text[start:end + 1], strict=False)
        except json.JSONDecodeError as exc:  # decoder message + position only, never the content
            raise LLMError("bad_response", f"model returned malformed JSON ({exc.msg} at char {exc.pos})") from None
    if not isinstance(value, dict):
        raise LLMError("bad_response", "model returned JSON that is not an object")
    return value


class Provider:
    name = "base"
    paid = False
    supports_tools = True
    default_rpm = 0

    def configured(self) -> bool:
        raise NotImplementedError

    @property
    def model(self) -> str:
        raise NotImplementedError

    async def complete(self, req: LLMRequest) -> LLMResponse:
        raise NotImplementedError

    async def embed(self, texts: list[str], task: str) -> list[list[float]]:
        raise LLMError("bad_request", f"{self.name} does not provide embeddings")
