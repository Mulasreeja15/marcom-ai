"""Minimal MCP server (Streamable HTTP transport, JSON responses) at POST /mcp.

Lets Microsoft Copilot Studio (Tools > Add a tool > Model Context Protocol) or any
MCP client use MarCom AI's brand-governance tools - the same pattern as the
guildhall-custom-mcp lab. Copilot Studio needs a public HTTPS URL, e.g.
`devtunnel host -p 8000 --allow-anonymous`, and optionally MCP_API_KEY sent as
the `x-api-key` header.
"""
from __future__ import annotations

import hmac
import json
import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app import config, db, rag
from app.agents import analytics, compliance

router = APIRouter()
PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]

TOOLS = [
    {"name": "search_brand_guidelines",
     "description": "Search the Zava brand, legal, tone and channel guidelines. Returns cited passages.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "check_compliance",
     "description": "Review marketing copy against brand governance rules. Returns score, findings and a compliant rewrite.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string", "description": "The copy to review"},
         "channel": {"type": "string", "enum": ["email", "linkedin", "x", "instagram", "sms", "web_banner", "blog"]}},
         "required": ["text"]}},
    {"name": "list_campaigns", "description": "List marketing campaigns with their status.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_pending_approvals", "description": "List assets waiting for human approval.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_governance_kpis", "description": "Brand-governance KPIs and insights.",
     "inputSchema": {"type": "object", "properties": {}}},
]


async def _call_tool(name: str, args: dict[str, Any]) -> Any:
    if name == "search_brand_guidelines":
        return rag.search(str(args.get("query", "")), 4)
    if name == "check_compliance":
        channel = args.get("channel") or "linkedin"
        review = await compliance.review("", str(args.get("text", "")), channel)
        fixed = compliance.auto_fix("", str(args.get("text", "")), channel, review["findings"])[1]
        return {"score": review["score"], "passed": review["passed"], "requires_legal": review["requires_legal"],
                "findings": [{k: f[k] for k in ("rule_id", "severity", "message", "suggestion", "citation")}
                             for f in review["findings"]], "suggested_rewrite": fixed}
    if name == "list_campaigns":
        return db.query("SELECT id, name, product, status, start_date FROM campaigns ORDER BY created_at DESC")
    if name == "list_pending_approvals":
        return db.query("SELECT ap.id, ap.stage_name, ap.approver_role, a.channel, a.title, c.name AS campaign "
                        "FROM approvals ap JOIN assets a ON a.id = ap.asset_id JOIN campaigns c ON c.id = ap.campaign_id "
                        "WHERE ap.status = 'pending' ORDER BY ap.created_at")
    if name == "get_governance_kpis":
        k = analytics.kpis()
        return {"insights": analytics.insights(k), **{x: k[x] for x in (
            "campaigns_total", "avg_compliance_score", "first_pass_rate", "approvals_pending", "top_rules")}}
    raise KeyError(name)


def _result(id_: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


@router.get("/mcp")
async def mcp_get() -> Response:
    return Response(status_code=405, headers={"Allow": "POST"})  # no server-initiated SSE stream


@router.post("/mcp")
async def mcp(request: Request) -> Response:
    key = config.settings.mcp_api_key
    if key and not hmac.compare_digest(request.headers.get("x-api-key", ""), key):  # constant-time
        return JSONResponse(_error(None, -32001, "Unauthorized"), status_code=401)
    try:
        msg = await request.json()
    except json.JSONDecodeError:
        return JSONResponse(_error(None, -32700, "Parse error"), status_code=400)
    if isinstance(msg, list):  # batch
        out = [r for r in [await _handle(m) for m in msg] if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    res = await _handle(msg)
    if res is None:
        return Response(status_code=202)
    headers = {"Mcp-Session-Id": uuid.uuid4().hex} if msg.get("method") == "initialize" else {}
    return JSONResponse(res, headers=headers)


async def _handle(msg: dict) -> dict | None:
    method, id_ = msg.get("method"), msg.get("id")
    if id_ is None:  # notification (e.g. notifications/initialized)
        return None
    if method == "initialize":
        requested = (msg.get("params") or {}).get("protocolVersion")
        return _result(id_, {
            "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "marcom-ai-brand-governance", "version": "1.0.0"},
            "instructions": "Use check_compliance before publishing any Zava marketing copy."})
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        try:
            data = await _call_tool(params.get("name", ""), params.get("arguments") or {})
        except KeyError:
            return _error(id_, -32602, f"Unknown tool: {params.get('name')}")
        except Exception as exc:  # noqa: BLE001 - report tool failures to the client
            return _result(id_, {"content": [{"type": "text", "text": f"Tool error: {exc}"}], "isError": True})
        return _result(id_, {"content": [{"type": "text", "text": json.dumps(data, default=str, indent=2)}],
                             "isError": False})
    return _error(id_, -32601, f"Method not found: {method}")
