# Connecting MarCom AI to Microsoft Copilot Studio (MCP)

**Status:** everything that can run locally is done and verified. The MCP endpoint passes Copilot Studio's call sequence (`scripts/check_mcp.py`, 11/11), API-key authentication is enforced (tested), and the Dev Tunnels CLI is installed. **The steps below need your Microsoft sign-in, so the connection has not been made yet.**

## Security model while tunnelled
- `/mcp` requires the header `x-api-key` = `MCP_API_KEY` (stored in your local `.env`, never committed). A missing or wrong key gets 401.
- `scripts/start_copilot_tunnel.ps1` generates **per-session** secrets for `MARCOM_API_KEY` (every POST/PUT/DELETE under `/api`) and `WRIKE_TOKEN` (the mock Wrike API). Writes through the public URL fail without a key; this was verified locally.
- The tunnel uses `--allow-anonymous` only because Copilot Studio cannot sign in to a dev tunnel. The app's keys still apply.
- Read-only pages (the fictional demo data, `/api/health`, `/docs`) stay visible to anyone who has the URL. Close the tunnel (Ctrl+C) when you are done.
- Each MCP `check_compliance` call makes one Gemini request, which counts against your free-tier quota (`LLM_DAILY_REQUEST_LIMIT` caps it).

## One-time manual steps (about 10 minutes)

**1. Sign in to Dev Tunnels** (opens a browser; use your Microsoft or GitHub account):
```powershell
cd marcom-ai                    # your clone of this repository
devtunnel user login            # new terminal; if not found: & "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Microsoft.devtunnel_Microsoft.Winget.Source_8wekyb3d8bbwe\devtunnel.exe" user login
```

**2. Start the app + tunnel** (leave this window open):
```powershell
.\scripts\start_copilot_tunnel.ps1
```
Note the `https://<id>-8000.<region>.devtunnels.ms` URL it prints. A temporary tunnel gets a **new URL each run**, so update the Copilot Studio tool if you restart it.

**3. Verify through the tunnel** (second terminal):
```powershell
$env:MCP_API_KEY = (Select-String '^MCP_API_KEY=(.+)$' .env).Matches.Groups[1].Value
.\.venv\Scripts\python scripts\check_mcp.py https://<id>-8000.<region>.devtunnels.ms/mcp     # expect 11/11 PASS
```

**4. Add the tool in Copilot Studio** (https://copilotstudio.microsoft.com; needs a Copilot Studio license or trial):
1. Create or open an agent and turn on **generative orchestration** if your tenant asks.
2. Go to **Tools → Add a tool → New tool → Model Context Protocol**. Menu labels may differ slightly as the portal evolves.
3. Fill in the form:
   - Server name: `MarCom AI brand governance`
   - Description: `Checks marketing copy against brand, legal and financial-promotion rules; searches brand guidelines; lists campaigns and pending approvals.`
   - Server URL: `https://<id>-8000.<region>.devtunnels.ms/mcp`
4. Under **Authentication**, choose **API key**, type **Header**, header name **`x-api-key`**.
5. Create a new connection and paste the value of `MCP_API_KEY` from `.env`.
6. Add the tool to the agent. Five tools should be listed: `search_brand_guidelines`, `check_compliance`, `list_campaigns`, `list_pending_approvals` and `get_governance_kpis`.

**5. Test in the agent's test pane:**
> Check this LinkedIn copy for compliance: "Zava Home Protect covers everything with no exclusions - FCA approved!"

Expected: the agent calls `check_compliance` and reports **FIN-001** (unsupported regulatory claim), **FIN-003** and **FIN-004**, with a suggested rewrite. The app's console logs the `POST /mcp` request.

Only after step 5 succeeds is the Copilot Studio integration **verified live**. Record a screenshot for the README at that point.

## Troubleshooting
| Symptom | Fix |
|---|---|
| 401 in Copilot Studio | The connection's key does not match `MCP_API_KEY` in `.env`, or the header name isn't `x-api-key` |
| Tool list is empty / connection fails | Check the URL ends in `/mcp` and the tunnel window is still running; run step 3 again |
| "No LLM provider" style answers | `.env` has no `GEMINI_API_KEY`; `check_compliance` still works (policy engine) without the AI second opinion |
| URL changed | A temporary tunnel gets a new URL each run. For a stable URL: `devtunnel create marcom-ai -a`, `devtunnel port create marcom-ai -p 8000`, `devtunnel host marcom-ai` (then set `MARCOM_API_KEY`/`WRIKE_TOKEN` yourself as the script does) |
