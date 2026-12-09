"""LLM gateway.

LIVE:      Azure OpenAI Chat Completions REST API (when AZURE_OPENAI_* are set).
SIMULATED: returns None, and every agent then uses its deterministic local
           engine. Agents record which mode produced each output, so the UI can
           show exactly what was AI-generated and what was simulated.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from app import config

log = logging.getLogger("marcom.llm")


def mode() -> str:
    return "azure-openai" if config.settings.aoai_enabled else "local-simulation"


async def chat_json(system: str, user: str, temperature: float = 0.4) -> dict[str, Any] | None:
    """Ask Azure OpenAI for a JSON object. Returns None when not configured or on error."""
    s = config.settings
    if not s.aoai_enabled:
        return None
    url = (f"{s.aoai_endpoint.rstrip('/')}/openai/deployments/{s.aoai_deployment}"
           f"/chat/completions?api-version={s.aoai_api_version}")
    payload = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=payload, headers={"api-key": s.aoai_key})
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return json.loads(content)
    except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as exc:
        # Never let an LLM outage break the workflow: fall back to the local engine.
        log.warning("Azure OpenAI call failed, falling back to local engine: %s", exc)
        return None
