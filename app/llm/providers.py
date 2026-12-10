"""Concrete providers behind the common `Provider` interface.

- GeminiProvider      Google Gemini API (free tier when the key's project has no billing)
- GroqProvider        Groq free plan, OpenAI-compatible API
- AzureOpenAIProvider Azure OpenAI (PAID; only used when explicitly selected)
"""
from __future__ import annotations

import json
from typing import Any

from app import config
from app.llm.base import LLMError, LLMRequest, LLMResponse, Provider, post_json


class GeminiProvider(Provider):
    name = "gemini"
    paid = False
    default_rpm = 10  # conservative default for free-tier models; override with LLM_RPM

    def configured(self) -> bool:
        return bool(config.settings.gemini_api_key)

    @property
    def model(self) -> str:
        return config.settings.gemini_model

    def _headers(self) -> dict:
        # Key travels in a header (never in the URL) so it cannot leak into logs.
        return {"x-goog-api-key": config.settings.gemini_api_key}

    @staticmethod
    def _declaration(tool) -> dict:
        decl = {"name": tool.name, "description": tool.description}
        if tool.parameters.get("properties"):  # Gemini rejects OBJECT schemas with no properties
            decl["parameters"] = tool.parameters
        return decl

    async def complete(self, req: LLMRequest) -> LLMResponse:
        s = config.settings
        gen: dict[str, Any] = {"maxOutputTokens": req.max_tokens or s.llm_max_output_tokens}
        if req.temperature is not None:
            gen["temperature"] = req.temperature
        if req.json_mode and not req.tools:  # JSON mime type and function calling don't mix
            gen["responseMimeType"] = "application/json"
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": req.system}]},
            "contents": [{"role": "user", "parts": [{"text": req.user}]}],
            "generationConfig": gen,
        }
        if req.tools:
            payload["tools"] = [{"functionDeclarations": [self._declaration(t) for t in req.tools]}]
            payload["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        data = await post_json(f"{s.gemini_base_url}/models/{self.model}:generateContent", payload, self._headers())
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise LLMError("bad_response", f"Gemini returned no answer ({reason})")
        cand = candidates[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        calls = [{"name": p["functionCall"]["name"], "args": p["functionCall"].get("args") or {}}
                 for p in parts if "functionCall" in p]
        finish = cand.get("finishReason", "")
        if not text and not calls:
            if finish == "MAX_TOKENS":
                raise LLMError("truncated", "output hit LLM_MAX_OUTPUT_TOKENS before any text; raise the limit")
            raise LLMError("bad_response", f"Gemini returned an empty answer (finishReason={finish or 'n/a'})")
        usage = data.get("usageMetadata") or {}
        return LLMResponse(text, calls, usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0), finish)

    async def embed(self, texts: list[str], task: str) -> list[list[float]]:
        s = config.settings
        model = s.gemini_embedding_model
        out: list[list[float]] = []
        for i in range(0, len(texts), 100):  # API batch limit
            payload = {"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}, "taskType": task}
                                    for t in texts[i:i + 100]]}
            data = await post_json(f"{s.gemini_base_url}/models/{model}:batchEmbedContents", payload, self._headers())
            out.extend(e["values"] for e in data.get("embeddings", []))
        if len(out) != len(texts):
            raise LLMError("bad_response", "embedding count mismatch")
        return out


class _OpenAICompatible(Provider):
    """Shared Chat Completions adapter (Groq, Azure OpenAI)."""

    omit_temperature = False  # learned at runtime for reasoning models

    def _url(self) -> str:
        raise NotImplementedError

    def _headers(self) -> dict:
        raise NotImplementedError

    def _payload(self, req: LLMRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "messages": [{"role": "system", "content": req.system}, {"role": "user", "content": req.user}],
            "max_completion_tokens": req.max_tokens or config.settings.llm_max_output_tokens,
        }
        if self.name != "azure_openai":
            payload["model"] = self.model
        if req.temperature is not None and not self.omit_temperature:
            payload["temperature"] = req.temperature
        if req.tools:
            payload["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                                  "parameters": t.parameters}} for t in req.tools]
            payload["tool_choice"] = "auto"
        elif req.json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def complete(self, req: LLMRequest) -> LLMResponse:
        payload = self._payload(req)
        try:
            data = await post_json(self._url(), payload, self._headers())
        except LLMError as exc:
            if exc.kind == "bad_request" and "temperature" in str(exc) and "temperature" in payload:
                type(self).omit_temperature = True  # reasoning model: retry once with the default
                payload.pop("temperature")
                data = await post_json(self._url(), payload, self._headers())
            else:
                raise
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("bad_response", "unexpected response shape") from None
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append({"name": fn.get("name", ""), "args": args})
        text = msg.get("content") or ""
        if not text and not calls:
            if choice.get("finish_reason") == "length":
                raise LLMError("truncated", "output hit LLM_MAX_OUTPUT_TOKENS before any text; raise the limit")
            raise LLMError("bad_response", "empty answer")
        usage = data.get("usage") or {}
        return LLMResponse(text, calls, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                           choice.get("finish_reason", ""))


class GroqProvider(_OpenAICompatible):
    name = "groq"
    paid = False
    default_rpm = 30

    def configured(self) -> bool:
        return bool(config.settings.groq_api_key)

    @property
    def model(self) -> str:
        return config.settings.groq_model

    def _url(self) -> str:
        return f"{config.settings.groq_base_url.rstrip('/')}/chat/completions"

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {config.settings.groq_api_key}"}


class AzureOpenAIProvider(_OpenAICompatible):
    name = "azure_openai"
    paid = True
    default_rpm = 0

    def configured(self) -> bool:
        return config.settings.aoai_enabled

    @property
    def model(self) -> str:
        return config.settings.aoai_deployment

    def _url(self) -> str:
        s = config.settings
        return (f"{s.aoai_endpoint.rstrip('/')}/openai/deployments/{s.aoai_deployment}"
                f"/chat/completions?api-version={s.aoai_api_version}")

    def _headers(self) -> dict:
        return {"api-key": config.settings.aoai_key}


PROVIDERS: dict[str, Provider] = {p.name: p for p in (GeminiProvider(), GroqProvider(), AzureOpenAIProvider())}
FREE_ORDER = ("gemini", "groq")
