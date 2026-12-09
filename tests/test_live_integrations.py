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
    for k, v in {"aoai_endpoint": "https://x.openai.azure.com", "aoai_key": "k", "aoai_deployment": "gpt"}.items():
        monkeypatch.setattr(config.settings, k, v)
    out = asyncio.run(content.generate({"name": "C", "product": "Zava Thermostat", "channels": ["email"]}, "email"))
    assert out["mode"] == "azure-openai" and out["title"] == "Zava Thermostat"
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
