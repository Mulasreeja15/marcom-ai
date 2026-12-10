"""LLM gateway.

LIVE:      Azure OpenAI Chat Completions REST API (when AZURE_OPENAI_* are set).
SIMULATED: returns None, and every agent then uses its deterministic local
           engine. Agents record which mode produced each output, so the UI can
           show exactly what was AI-generated and what was simulated.

Failures never break the workflow (agents fall back to local engines), but the
last error is kept in `status()` so a misconfiguration is visible in the UI.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from app import config, db

log = logging.getLogger("marcom.llm")

# Reasoning-model deployments (o-series, GPT-5 family) reject a custom temperature.
# Learned at runtime on the first 400 that names the parameter, then omitted.
_state: dict[str, Any] = {"omit_temperature": False, "last_error": None, "last_error_at": None,
                          "last_ok_at": None, "calls": 0, "failures": 0}


def mode() -> str:
    return "azure-openai" if config.settings.aoai_enabled else "local-simulation"


def status() -> dict[str, Any]:
    return {"mode": mode(), **_state}


def reset_state() -> None:
    _state.update(omit_temperature=False, last_error=None, last_error_at=None, last_ok_at=None, calls=0, failures=0)


def _describe(resp: httpx.Response) -> str:
    hints = {401: "invalid API key (check AZURE_OPENAI_API_KEY)",
             403: "access denied (key/network restrictions on the resource)",
             404: "deployment or endpoint not found (check AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_DEPLOYMENT)",
             429: "rate limited / quota exceeded (raise the deployment's TPM or retry later)"}
    try:
        detail = resp.json().get("error", {}).get("message", "")
    except (json.JSONDecodeError, AttributeError):
        detail = resp.text[:200]
    return f"HTTP {resp.status_code}: {hints.get(resp.status_code, 'request rejected')}. {detail}".strip()


def _fail(message: str) -> None:
    _state.update(last_error=message[:400], last_error_at=db.now(), failures=_state["failures"] + 1)
    log.warning("Azure OpenAI call failed, falling back to local engine: %s", message)


async def chat_json(system: str, user: str, temperature: float = 0.4) -> dict[str, Any] | None:
    """Ask Azure OpenAI for a JSON object. Returns None when not configured or on error."""
    s = config.settings
    if not s.aoai_enabled:
        return None
    url = (f"{s.aoai_endpoint.rstrip('/')}/openai/deployments/{s.aoai_deployment}"
           f"/chat/completions?api-version={s.aoai_api_version}")
    payload: dict[str, Any] = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    }
    if not _state["omit_temperature"]:
        payload["temperature"] = temperature
    _state["calls"] += 1
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            resp = await client.post(url, json=payload, headers={"api-key": s.aoai_key})
            if resp.status_code == 400 and "temperature" in payload and "temperature" in resp.text:
                _state["omit_temperature"] = True  # reasoning model: retry once with the default
                payload.pop("temperature")
                resp = await client.post(url, json=payload, headers={"api-key": s.aoai_key})
            if resp.status_code >= 400:
                _fail(_describe(resp))
                return None
            content = resp.json()["choices"][0]["message"]["content"]
            result = json.loads(content)
    except httpx.HTTPError as exc:
        _fail(f"network error: {exc!r}")
        return None
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        _fail(f"unexpected response shape: {exc!r}")
        return None
    _state["last_ok_at"] = db.now()
    return result
