"""Exercise the LIVE code paths of each Microsoft integration against a mocked
HTTP transport: verifies request shape (URLs, auth headers, payloads) without
needing real credentials."""
import asyncio
import json

import httpx
import pytest

from app import config, integrations, llm
from app.agents import content


@pytest.fixture()
def captured(client, monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        url = str(request.url)
        if "login.microsoftonline.com" in url:
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if "openai/deployments" in url:
            body = {"title": "Zava Thermostat", "body": "Designed to help. Learn more.", "answer": "ok"}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})
        return httpx.Response(202 if "sendMail" in url else 200, json={})

    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs.setdefault("transport", httpx.MockTransport(handler))
        return real(*args, **kwargs)

    monkeypatch.setattr(integrations.httpx, "AsyncClient", factory)
    monkeypatch.setattr(llm.httpx, "AsyncClient", factory)
    integrations._token_cache.clear()
    return calls


def test_teams_webhook_posts_adaptive_card(captured, monkeypatch):
    monkeypatch.setattr(config.settings, "teams_webhook_url", "https://example.webhook.office.com/x")
    row = asyncio.run(integrations.notify_teams("Hello", {"A": "1"}, "text"))
    assert row["mode"] == "live" and row["status"] == "sent"
    sent = json.loads(captured[0].content)
    assert sent["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"


def test_graph_sendmail_uses_client_credentials(captured, monkeypatch):
    for k, v in {"graph_tenant_id": "t", "graph_client_id": "c", "graph_client_secret": "s",
                 "graph_sender": "marcom@contoso.example", "approver_email": "brand@contoso.example"}.items():
        monkeypatch.setattr(config.settings, k, v)
    row = asyncio.run(integrations.send_mail("Subj", "<p>x</p>"))
    assert row["status"] == "sent"
    token_req, mail_req = captured
    assert b"grant_type=client_credentials" in token_req.content
    assert mail_req.url.path == "/v1.0/users/marcom@contoso.example/sendMail"
    assert mail_req.headers["authorization"] == "Bearer tok"


def test_power_automate_flow_receives_callback_url(captured, monkeypatch):
    monkeypatch.setattr(config.settings, "approval_flow_url", "https://prod.flow.example/trigger")
    row = asyncio.run(integrations.start_approval_flow(
        {"id": "apr_1", "stage_name": "Brand review", "approver_role": "Brand Manager"},
        {"channel": "email", "title": "T", "body": "B", "compliance_score": 90}, {"name": "C"}))
    sent = json.loads(captured[0].content)
    assert row["mode"] == "live" and sent["callbackUrl"].endswith("/api/approvals/apr_1/callback")
    assert sent["callbackSecret"] == config.settings.callback_secret
    assert "local-dev-secret" not in row["body"]  # secret is never written to the log


def test_azure_openai_drives_content_agent(captured, monkeypatch):
    for k, v in {"aoai_endpoint": "https://x.openai.azure.com", "aoai_key": "k", "aoai_deployment": "gpt",
                 "llm_provider": "azure_openai"}.items():  # paid provider: explicit opt-in required
        monkeypatch.setattr(config.settings, k, v)
    out = asyncio.run(content.generate({"name": "C", "product": "Zava Thermostat", "channels": ["email"]}, "email"))
    assert out["mode"] == "azure_openai:gpt" and out["title"] == "Zava Thermostat"
    req = captured[0]
    assert req.headers["api-key"] == "k" and "/openai/deployments/gpt/chat/completions" in req.url.path
    assert json.loads(req.content)["response_format"] == {"type": "json_object"}


def test_failed_live_call_is_logged_not_raised(client, monkeypatch):
    def boom(request):
        raise httpx.ConnectError("down")
    real = httpx.AsyncClient
    monkeypatch.setattr(integrations.httpx, "AsyncClient", lambda *a, **k: real(*a, transport=httpx.MockTransport(boom), **k))
    monkeypatch.setattr(config.settings, "teams_webhook_url", "https://example/x")
    row = asyncio.run(integrations.notify_teams("Hi", {}, "t"))
    assert row["status"] == "failed" and "down" in row["error"]


def _aoai(monkeypatch):
    for k, v in {"aoai_endpoint": "https://x.openai.azure.com", "aoai_key": "k", "aoai_deployment": "gpt",
                 "llm_provider": "azure_openai", "llm_max_retries": 0}.items():
        monkeypatch.setattr(config.settings, k, v)
    llm.reset_state()


def _patch_transport(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **k: real(*a, transport=httpx.MockTransport(handler), **k))


def test_reasoning_model_temperature_retry(client, monkeypatch):
    _aoai(monkeypatch)
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if "temperature" in body:
            return httpx.Response(400, json={"error": {"message": "Unsupported value: 'temperature' does not support 0.4"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": "ok"}'}}]})

    _patch_transport(monkeypatch, handler)
    assert asyncio.run(llm.chat_json("s", "u")) == {"answer": "ok"}
    assert asyncio.run(llm.chat_json("s", "u")) == {"answer": "ok"}
    assert ["temperature" in b for b in bodies] == [True, False, False]  # learned once, then omitted
    assert llm.status()["last_error"] is None and llm.status()["last_ok_at"]


@pytest.mark.parametrize("code,hint", [(401, "invalid API key"), (404, "deployment or endpoint not found"),
                                       (429, "rate limited")])
def test_llm_errors_are_diagnosed_and_surfaced(client, monkeypatch, code, hint):
    _aoai(monkeypatch)
    _patch_transport(monkeypatch, lambda r: httpx.Response(code, json={"error": {"message": "boom"}}))
    assert asyncio.run(llm.chat_json("s", "u")) is None  # falls back, never raises
    assert hint in llm.status()["last_error"]
    aoai = next(i for i in client.get("/api/integrations").json() if i["name"] == "Azure OpenAI")
    assert aoai["mode"] == "live" and "LAST CALL FAILED" in aoai["description"] and hint in aoai["description"]
    assert client.get("/api/health").json()["llm"]["failures"] == 1
