"""External integrations. Each one is LIVE only when configured; otherwise it is
SIMULATED and the would-be payload is logged to the `notifications` table so the
behaviour is visible and testable. `status()` reports the mode of each one.
"""
from __future__ import annotations

import json
import logging
import time

import httpx

from app import config, db, llm

log = logging.getLogger("marcom.integrations")


# ------------------------------------------------------------------- Wrike
class WrikeClient:
    """Thin Wrike v4 client. Talks to real Wrike when WRIKE_BASE_URL is set,
    otherwise to the in-process mock over an ASGI transport (real HTTP semantics,
    no network)."""

    def _client(self) -> httpx.AsyncClient:
        s = config.settings
        headers = {"Authorization": f"bearer {s.wrike_token}"}
        if s.wrike_live:
            return httpx.AsyncClient(base_url=s.wrike_base_url.rstrip("/"), headers=headers, timeout=30)
        from app.wrike_mock import wrike_app
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=wrike_app),
                                 base_url="http://wrike.mock/api/v4", headers=headers, timeout=30)

    @staticmethod
    def _form(params: dict) -> dict:
        # Wrike expects form fields; complex values are JSON-encoded strings.
        return {k: json.dumps(v) if isinstance(v, (dict, list)) else str(v) for k, v in params.items() if v is not None}

    async def _call(self, method: str, path: str, params: dict | None = None) -> list[dict]:
        async with self._client() as c:
            resp = await c.request(method, path, data=self._form(params) if params else None)
        if resp.status_code >= 400:
            raise RuntimeError(f"Wrike {method} {path} failed: {resp.status_code} {resp.text[:200]}")
        return resp.json().get("data", [])

    async def create_project(self, title: str, description: str, start: str | None, end: str | None) -> dict:
        project = {"status": "Green"}
        if start and end:
            project.update({"startDate": start, "endDate": end})
        data = await self._call("POST", f"/folders/{config.settings.wrike_parent_folder}/folders",
                                {"title": title, "description": description, "project": project})
        return data[0]

    async def create_task(self, folder_id: str, title: str, description: str = "", due: str | None = None,
                          importance: str = "Normal") -> dict:
        params = {"title": title, "description": description, "importance": importance, "status": "Active"}
        if due:
            params["dates"] = {"due": due}
        return (await self._call("POST", f"/folders/{folder_id}/tasks", params))[0]

    async def update_task(self, task_id: str, **params) -> dict:
        return (await self._call("PUT", f"/tasks/{task_id}", params))[0]

    async def comment(self, task_id: str, text: str) -> dict:
        return (await self._call("POST", f"/tasks/{task_id}/comments", {"text": text}))[0]

    async def folder_tasks(self, folder_id: str) -> list[dict]:
        return await self._call("GET", f"/folders/{folder_id}/tasks")

    async def tasks(self) -> list[dict]:
        return await self._call("GET", "/tasks")

    async def comments(self, task_id: str) -> list[dict]:
        return await self._call("GET", f"/tasks/{task_id}/comments")


wrike = WrikeClient()


# ------------------------------------------------------------- notifications
def _log(channel: str, target: str, subject: str, body: str, mode: str, status: str, error: str = "") -> dict:
    row = {"id": db.new_id("ntf"), "channel": channel, "target": target, "subject": subject, "body": body,
           "mode": mode, "status": status, "error": error, "created_at": db.now()}
    db.insert("notifications", row)
    return row


def adaptive_card(title: str, facts: dict[str, str], text: str, url: str | None = None) -> dict:
    card = {
        "type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "version": "1.4",
        "body": [{"type": "TextBlock", "size": "Medium", "weight": "Bolder", "text": title, "wrap": True},
                 {"type": "FactSet", "facts": [{"title": k, "value": str(v)} for k, v in facts.items()]},
                 {"type": "TextBlock", "text": text, "wrap": True}],
    }
    if url:
        card["actions"] = [{"type": "Action.OpenUrl", "title": "Open in MarCom AI", "url": url}]
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive",
                                                "content": card}]}


async def notify_teams(title: str, facts: dict[str, str], text: str, url: str | None = None) -> dict:
    s = config.settings
    payload = adaptive_card(title, facts, text, url)
    if not s.teams_enabled:
        return _log("teams", "simulated channel", title, json.dumps(payload), "simulated", "logged")
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(s.teams_webhook_url, json=payload)
            r.raise_for_status()
        return _log("teams", "webhook", title, json.dumps(payload), "live", "sent")
    except httpx.HTTPError as exc:
        return _log("teams", "webhook", title, json.dumps(payload), "live", "failed", str(exc))


_token_cache: dict[str, tuple[str, float]] = {}


async def _graph_token() -> str:
    s = config.settings
    cached = _token_cache.get("graph")
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(f"https://login.microsoftonline.com/{s.graph_tenant_id}/oauth2/v2.0/token", data={
            "client_id": s.graph_client_id, "client_secret": s.graph_client_secret,
            "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"})
        r.raise_for_status()
        data = r.json()
    _token_cache["graph"] = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
    return data["access_token"]


async def send_mail(subject: str, html: str, to: str | None = None) -> dict:
    """Outlook e-mail through Microsoft Graph /users/{sender}/sendMail (app permission Mail.Send)."""
    s = config.settings
    target = to or s.approver_email or "approver@simulated.local"
    if not s.graph_enabled:
        return _log("outlook", target, subject, html, "simulated", "logged")
    msg = {"message": {"subject": subject, "body": {"contentType": "HTML", "content": html},
                       "toRecipients": [{"emailAddress": {"address": target}}]}, "saveToSentItems": True}
    try:
        token = await _graph_token()
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(f"https://graph.microsoft.com/v1.0/users/{s.graph_sender}/sendMail", json=msg,
                             headers={"Authorization": f"Bearer {token}"})
            r.raise_for_status()
        return _log("outlook", target, subject, html, "live", "sent")
    except (httpx.HTTPError, KeyError) as exc:
        return _log("outlook", target, subject, html, "live", "failed", str(exc))


async def start_approval_flow(approval: dict, asset: dict, campaign: dict) -> dict:
    """Hand a manual approval stage to a Power Automate flow (HTTP trigger), as in the
    human-in-the-loop lab. The flow calls back POST /api/approvals/{id}/callback."""
    s = config.settings
    payload = {
        "approvalId": approval["id"], "stage": approval["stage_name"], "approverRole": approval["approver_role"],
        "campaign": campaign["name"], "channel": asset["channel"], "title": asset["title"], "body": asset["body"],
        "complianceScore": asset.get("compliance_score"),
        "callbackUrl": f"{s.public_base_url}/api/approvals/{approval['id']}/callback",
        "callbackSecret": "<configured in flow>",
    }
    if not s.approval_flow_enabled:
        return _log("power-automate", approval["approver_role"], f"Approval: {asset['title']}",
                    json.dumps(payload), "simulated", "logged")
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(s.approval_flow_url, json={**payload, "callbackSecret": s.callback_secret})
            r.raise_for_status()
        return _log("power-automate", approval["approver_role"], f"Approval: {asset['title']}",
                    json.dumps(payload), "live", "sent")
    except httpx.HTTPError as exc:
        return _log("power-automate", approval["approver_role"], f"Approval: {asset['title']}",
                    json.dumps(payload), "live", "failed", str(exc))


def status() -> list[dict]:
    s = config.settings

    def item(name, live, live_desc, sim_desc, env):
        return {"name": name, "mode": "live" if live else "simulated",
                "description": live_desc if live else sim_desc, "env": env}

    st = llm.status()
    active = st["provider"]

    def llm_item(name: str, label: str, env: list[str], cost: str) -> dict:
        p = st["providers"][name]
        if not p["configured"]:
            return {"name": label, "mode": "simulated", "env": env,
                    "description": f"Not configured ({cost}). Agents use local engines unless another provider is active."}
        role = "ACTIVE" if name == active else ("fallback" if name in st["chain"] else "configured, not selected")
        desc = f"{role} - model '{p['model']}' ({cost}). Today: {p['today']['requests']} requests, " \
               f"{p['today']['tokens_in'] + p['today']['tokens_out']} tokens."
        if p["last_error"]:
            desc += f" LAST CALL FAILED ({p['last_error_at']}): {p['last_error']} - agents fell back."
        elif p["last_ok_at"]:
            desc += f" Last successful call: {p['last_ok_at']}."
        return {"name": label, "mode": "live" if name in st["chain"] else "available", "env": env, "description": desc}

    return [
        llm_item("gemini", "Google Gemini", ["GEMINI_API_KEY", "GEMINI_MODEL", "LLM_PROVIDER"], "free tier"),
        llm_item("groq", "Groq", ["GROQ_API_KEY", "GROQ_MODEL"], "free plan"),
        llm_item("azure_openai", "Azure OpenAI", ["LLM_PROVIDER=azure_openai", "AZURE_OPENAI_ENDPOINT",
                                                  "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT"],
                 "PAID - opt-in only"),
        item("Microsoft Teams", s.teams_enabled, "Adaptive Cards posted to the configured webhook.",
             "Adaptive Card payloads are logged in Notifications.", ["TEAMS_WEBHOOK_URL"]),
        item("Outlook via Microsoft Graph", s.graph_enabled, f"Approval e-mails sent as {s.graph_sender}.",
             "E-mails are logged in Notifications.",
             ["GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET", "GRAPH_SENDER_UPN", "APPROVER_EMAIL"]),
        item("Power Automate approvals", s.approval_flow_enabled,
             "Manual stages start the configured approval flow (callback to /api/approvals/{id}/callback).",
             "Approvals are decided in the MarCom AI approval queue.", ["POWER_AUTOMATE_APPROVAL_URL",
                                                                        "APPROVAL_CALLBACK_SECRET", "PUBLIC_BASE_URL"]),
        item("Wrike", s.wrike_live, f"Real Wrike API at {s.wrike_base_url}.",
             "In-process mock Wrike API v4 at /mock/wrike/api/v4 (same contract).",
             ["WRIKE_BASE_URL", "WRIKE_TOKEN", "WRIKE_PARENT_FOLDER_ID"]),
        {"name": "Copilot Studio (MCP server)", "mode": "available",
         "description": "MCP endpoint at /mcp exposes brand tools to Copilot Studio or any MCP client. "
                        "Needs a public HTTPS URL (e.g. dev tunnel) for Copilot Studio to reach it.",
         "env": ["MCP_API_KEY"]},
        {"name": "Knowledge retrieval (RAG)", "mode": "local" if s.rag_embeddings != "gemini" else "live",
         "description": "Hybrid retrieval: BM25 + character n-gram similarity fused with RRF"
                        + (" + Gemini embeddings (free tier)." if s.rag_embeddings == "gemini" else " (fully local)."),
         "env": ["RAG_EMBEDDINGS"]},
        {"name": "LLM mode", "mode": llm.mode(), "description": "Mode currently used by all agents.", "env": []},
    ]
