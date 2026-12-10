r"""Verify the MarCom AI MCP endpoint the way Microsoft Copilot Studio calls it
(MCP Streamable HTTP, JSON responses): initialize -> notifications/initialized -> tools/list -> tools/call.

Usage:
  .venv\Scripts\python scripts\check_mcp.py                                  # http://127.0.0.1:8000/mcp
  .venv\Scripts\python scripts\check_mcp.py https://<tunnel-id>-8000.<region>.devtunnels.ms/mcp
  set MCP_API_KEY=... first if the server requires the x-api-key header.

Read-only tools only: nothing is created or approved. check_compliance makes one LLM call (the AI
second-opinion reviewer) when a provider is configured.
"""
from __future__ import annotations

import json
import os
import sys

import httpx

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/mcp"
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
if os.environ.get("MCP_API_KEY"):
    HEADERS["x-api-key"] = os.environ["MCP_API_KEY"]

ok_all = True


def step(ok: bool, label: str, detail: str = "") -> None:
    global ok_all
    ok_all &= ok
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}{(' - ' + detail) if detail else ''}")


def rpc(c: httpx.Client, method: str, params: dict | None = None, id_: int | None = 1, headers: dict | None = None):
    msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})}
    if id_ is not None:
        msg["id"] = id_
    return c.post(URL, json=msg, headers={**HEADERS, **(headers or {})})


def tool_text(r: httpx.Response) -> tuple[bool, object]:
    res = r.json().get("result", {})
    text = res.get("content", [{}])[0].get("text", "")
    try:
        return not res.get("isError"), json.loads(text)
    except json.JSONDecodeError:
        return not res.get("isError"), text


def main() -> int:
    print(f"MCP endpoint: {URL}")
    with httpx.Client(timeout=30) as c:
        r = rpc(c, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "check_mcp", "version": "1"}})
        if r.status_code == 401:
            step(False, "initialize", "401 Unauthorized: set MCP_API_KEY to the server's key")
            return 1
        info = r.json().get("result", {})
        step(r.status_code == 200 and info.get("protocolVersion") == "2025-06-18",
             "initialize (protocol 2025-06-18)", f"server {info.get('serverInfo')}, session header "
             f"{'present' if r.headers.get('mcp-session-id') else 'missing'}")
        sid = {"Mcp-Session-Id": r.headers.get("mcp-session-id", "")}
        r = rpc(c, "notifications/initialized", id_=None, headers=sid)
        step(r.status_code == 202, "notifications/initialized -> 202 Accepted")
        r = rpc(c, "tools/list", headers=sid)
        tools = r.json()["result"]["tools"]
        names = [t["name"] for t in tools]
        step(len(tools) == 5 and all(t.get("inputSchema", {}).get("type") == "object" for t in tools),
             "tools/list", ", ".join(names))

        ok, data = tool_text(rpc(c, "tools/call", {"name": "search_brand_guidelines",
                                                   "arguments": {"query": "insurance promotion disclosure"}}, headers=sid))
        step(ok and isinstance(data, list) and data and "citation" in data[0],
             "search_brand_guidelines", data[0]["citation"] if ok and data else str(data)[:120])
        bad = "Zava Home Protect covers everything with no exclusions - FCA approved! Learn more."
        ok, data = tool_text(rpc(c, "tools/call", {"name": "check_compliance",
                                                   "arguments": {"text": bad, "channel": "linkedin"}}, headers=sid))
        step(ok and data["passed"] is False and any(f["rule_id"] == "FIN-001" for f in data["findings"]),
             "check_compliance (non-compliant financial copy blocked)",
             f"score {data['score']}, rules {sorted({f['rule_id'] for f in data['findings']})}" if ok else str(data))
        for name in ("list_campaigns", "list_pending_approvals", "get_governance_kpis"):
            ok, data = tool_text(rpc(c, "tools/call", {"name": name, "arguments": {}}, headers=sid))
            step(ok, name, f"{len(data)} item(s)" if isinstance(data, list) else ", ".join(list(data)[:4]))

        r = rpc(c, "tools/call", {"name": "does_not_exist", "arguments": {}}, headers=sid)
        step(r.json().get("error", {}).get("code") == -32602, "unknown tool -> JSON-RPC error -32602")
        r = rpc(c, "no/such/method", headers=sid)
        step(r.json().get("error", {}).get("code") == -32601, "unknown method -> JSON-RPC error -32601")
        r = c.get(URL)
        step(r.status_code == 405, "GET /mcp -> 405 (no server-initiated SSE stream)")
    print("\nSUCCESS: endpoint passes the MCP call sequence Copilot Studio uses (protocol-level check)." if ok_all else "\nSOME CHECKS FAILED.")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
