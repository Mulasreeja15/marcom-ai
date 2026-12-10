# MarCom AI — Agentic Marketing & Brand Governance Platform

A multi-agent platform that turns a campaign brief into on-brand, compliance-checked,
human-approved marketing assets, tracked in Wrike and reported on a governance dashboard.

It is built on the patterns in the Microsoft **mcs-labs** repository (this folder is a
self-contained addition; no lab content was modified):

| mcs-labs pattern | Where it shows up here |
|---|---|
| `mcs-multi-agent`: orchestrator + child agents | `app/agents/orchestrator.py` coordinates six specialist agents |
| `human-in-the-loop`: multistage approval with an AI stage | `app/agents/approval.py`: AI stage → Brand → Legal, Power Automate hand-off |
| `core-concepts-agent-knowledge-tools`: grounding on knowledge | `app/rag.py`: every finding and draft cites the brand knowledge base |
| `guildhall-custom-mcp`: custom MCP server for Copilot Studio | `app/mcp_server.py`: `/mcp` exposes brand tools |
| `mcs-governance` | policy engine, audit trail, segregation of duties, launch gate |

## Quick start

```powershell
cd marcom-ai
.\run.ps1            # creates .venv, installs deps, starts http://127.0.0.1:8000
.\run.ps1 -Test      # same, but runs the 65 unit/API tests first
```

The first start seeds four demo campaigns, which go **through the real agent pipeline** (nothing is hard-coded).
Use **Reset demo data** in the sidebar to start over.

## Architecture

```
Browser SPA (static/)  ──►  FastAPI (app/main.py)  ◄── Copilot Studio / MCP clients (/mcp)
                                  │
                         Orchestrator agent
     ┌──────────┬──────────┬──────┴─────┬───────────┬────────────┐
 Strategist  Content   Compliance    Approval    Wrike Sync   Analytics
  (plan)    (RAG copy)  (policy+AI)  (HITL)     (projects)    (KPIs)
     └──────────┴──── RAG: BM25 over knowledge/*.md ─┘
                                  │
     SQLite (campaigns, assets, findings, approvals, agent_runs, notifications)
                                  │
  Azure OpenAI · Teams · Outlook (Graph) · Power Automate · Wrike (real or mock)
```

**Pipeline per campaign:** Strategist → Wrike project and milestones → for each channel: Content draft →
Compliance review → self-correction loop (at most 2 rounds) → AI approval stage recorded → Brand Manager →
Legal (when claims, promotions or privacy rules fired) → campaign approved → launch gate → analytics.

## Live vs simulated: what is real

| Capability | Default (no config) | Live when configured |
|---|---|---|
| LLM (strategy, copy, AI review, RAG answers, chat routing) | **Simulated**: deterministic templates, heuristics and policy fixer | Provider-agnostic: **Google Gemini (free tier)**, **Groq (free plan)**, or Azure OpenAI (paid, explicit opt-in only). See [LLM_SETUP.md](LLM_SETUP.md) |
| Compliance policy engine (16 rules) | **Real** | same |
| RAG retrieval | **Real** local hybrid: BM25 + char n-gram + query expansion, fused with RRF | plus free Gemini embeddings (`RAG_EMBEDDINGS=gemini`) |
| Multistage approvals, audit trail, segregation of duties | **Real** | plus Power Automate approval flow + callback |
| Teams notifications | **Simulated**: Adaptive Card payload logged | Teams/Workflows webhook (`TEAMS_WEBHOOK_URL`) |
| Outlook approval e-mails | **Simulated**: logged | Microsoft Graph `sendMail`, client credentials (`GRAPH_*`) |
| Wrike | **Mock** Wrike v4 API in-process (`/mock/wrike/api/v4`) | Real Wrike (`WRIKE_BASE_URL`, `WRIKE_TOKEN`, `WRIKE_PARENT_FOLDER_ID`) |
| MCP server for Copilot Studio | **Real** endpoint `/mcp` | needs a public HTTPS URL (dev tunnel) |
| Campaign performance (impressions, CTR) | **Simulated**, labelled in the UI | no ad platform connected |

The live code paths are unit-tested against mocked HTTP transports (`tests/test_live_integrations.py`).
They have **not** been run against real tenants: that requires your credentials and admin consent.

## LLM providers (zero-cost by default)

`app/llm/` defines one `Provider` interface: `complete()` with JSON mode, tools and token limits, plus `embed()`. Adapters exist for **Gemini**, **Groq** and **Azure OpenAI**. The gateway handles:
- provider selection (`LLM_PROVIDER`) and a free-only fallback chain (`LLM_FALLBACK`)
- client throttling, and retry on 429/5xx with `Retry-After`
- a persisted daily request cap, token limits and usage accounting
- one JSON-repair retry, and secret redaction

Agents only call `llm.chat_json()`, `llm.chat_tools()` and `llm.embed()`. Setup and the key handling are described in [LLM_SETUP.md](LLM_SETUP.md).

## Connecting the Microsoft integrations

Copy `.env.example` to `.env` and fill in only the blocks you want:

1. **Azure OpenAI** (paid, so it also needs `LLM_PROVIDER=azure_openai`): see [AZURE_OPENAI_SETUP.md](AZURE_OPENAI_SETUP.md).
2. **Teams**: in a channel, add a *Workflows* "Post to a channel when a webhook request is received" flow (or an Incoming Webhook) and paste its URL.
3. **Outlook (Graph)**: register an Entra app, add the *application* permission `Mail.Send`, grant admin consent, and create a client secret. Set `GRAPH_SENDER_UPN` to a licensed mailbox.
4. **Power Automate approvals**: build a flow with the trigger *When an HTTP request is received*, then *Start and wait for an approval*, then an HTTP POST to `callbackUrl` with `{"decision": "approve|reject|request_changes", "decided_by": "...", "comment": "...", "secret": "<APPROVAL_CALLBACK_SECRET>"}`. The callback must reach this server, so set `PUBLIC_BASE_URL` to a tunnel URL.
5. **Copilot Studio**: run `devtunnel host -p 8000 --allow-anonymous`, then in Copilot Studio choose *Tools → Add a tool → Model Context Protocol*, enter `https://<tunnel>/mcp`, and optionally use API-key auth with header `x-api-key` = `MCP_API_KEY`. Tools: `search_brand_guidelines`, `check_compliance`, `list_campaigns`, `list_pending_approvals`, `get_governance_kpis`.
6. **Wrike**: create a permanent access token, then set `WRIKE_BASE_URL=https://www.wrike.com/api/v4` and a parent folder ID.

## Security and governance controls

- `MARCOM_API_KEY`: every state-changing `/api` call needs `X-API-Key`. The UI prompts for it once.
- Power Automate callback is authenticated with a shared secret (constant-time compare). The secret is never logged.
- CSP, `nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy` headers; Pydantic length limits on all inputs.
- **Segregation of duties**: one person cannot approve two stages of the same asset version.
- **Launch gate**: only fully approved campaigns can launch. A human edit is re-reviewed and never auto-rewritten.
- Full audit trail: `approvals` (who, when, comment, version), `findings` per version, `agent_runs` per action.
- Demo reset is allowed from localhost only.
- Per-client rate limit on writes, `/api/chat` and `/mcp` (`MARCOM_RATE_LIMIT_PER_MIN`), plus a request body size limit (413). Together these protect the free LLM quota.
- **Prompt-injection defences:**
  - uploaded knowledge is screened for instruction-like payloads (422)
  - retrieved text is wrapped in `<source>` blocks and declared as data
  - the router prompt ignores embedded instructions
  - the LLM can only *add* compliance findings
  - RAG answers whose citations are missing or invalid are rejected
- API keys travel only in headers, are redacted from all errors and logs, and tests never read `.env` (`MARCOM_DISABLE_DOTENV=1`).

## API (excerpt; full OpenAPI at `/docs`)

`POST /api/campaigns` · `POST /api/campaigns/{id}/run` · `POST /api/campaigns/{id}/launch` ·
`PUT /api/assets/{id}` · `GET /api/approvals` · `POST /api/approvals/{id}/decision` ·
`POST /api/approvals/{id}/callback` · `POST /api/compliance/check` · `GET /api/knowledge/search` ·
`POST /api/knowledge/ask` · `GET /api/analytics` · `POST /api/chat` · `POST /mcp`

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```
65 unit/API tests (plus 20 browser E2E tests in `e2e/`, see TEST_REPORT.md) cover every compliance rule and auto-fix, RAG ingest/search/answer, the end-to-end pipeline,
the approval stages, request-changes versioning, human edits, the callback secret, segregation of duties,
the security headers and API key, the Wrike mock contract, the MCP protocol, chat routing, the seeded analytics,
and the live paths of Azure OpenAI, Teams, Graph and Power Automate.

## Project layout

```
app/agents/   orchestrator, strategist, content, compliance, approval, wrike_sync, analytics
app/llm/      provider interface, Gemini/Groq/Azure adapters, router (fallback, limits, usage)
app/rag.py    chunking + hybrid retrieval (BM25, n-gram, embeddings, RRF) + grounded answers
app/wrike_mock.py  mock Wrike v4 API    scripts/check_llm.py  live connectivity checker
app/mcp_server.py  MCP endpoint                       app/integrations.py Teams/Graph/Power Automate/Wrike client
knowledge/    brand guideline documents (fictional "Zava" brand)
static/       single-page UI      tests/  pytest suite      PROGRESS.md  checkpoint log
```
