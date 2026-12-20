# MarCom AI — Agentic Marketing Compliance & Brand Governance

**MarCom AI helps individuals, freelancers and teams turn a campaign brief into marketing copy for email, social media, SMS and the web.** Its agents check drafts against brand guidelines and policy rules, suggest revisions and record human approval decisions.

MarCom AI is connected to **Microsoft Copilot Studio** through the Model Context Protocol (MCP). Users can ask questions in plain language, such as “Which campaigns are waiting for approval?” or “Does this draft follow our brand guidelines?”

The demo includes a financial services scenario covering insurance add-ons and device financing.

> Built with FastAPI, a provider-agnostic LLM layer (Google Gemini free tier verified live; Groq and Azure OpenAI
> adapters), hybrid RAG with citation validation, a deterministic policy engine and a multistage human-in-the-loop workflow.
> "Zava", its products and its policies are **fictional**; the financial policy is illustrative, not legal advice.

![Campaign page: strategy, self-corrected assets, approval stages and the multi-agent trace (live Gemini)](docs/screenshots/02-campaign-live.png)

---

## The business problem

Marketing teams in regulated industries such as banking, insurance and lending publish high volumes of copy across email,
social, SMS and web. Every asset must be on-brand **and** must not mislead. Typical failures include an insurance ad
that says *"covers everything"*, a financing post that omits the credit disclosure, or copy that claims a product is
*"FCA approved"* when no such approval is a permitted claim. Manual review is slow, inconsistent and hard to audit.
Generic LLM copywriters make it worse: they produce fluent text with confident, unsupported claims.

**MarCom AI treats compliance as part of generation, not an afterthought:**
1. A **Content agent** drafts copy grounded in approved product facts (RAG).
2. A **Compliance agent** runs 20 deterministic, citable policy rules plus an LLM second opinion that can only *add* risk.
3. The Content agent **self-corrects** (at most 2 rounds) before any human sees the copy.
4. **Humans decide**: Brand review, then Legal when claims, financial, privacy or promotional rules fired.
   Segregation of duties is enforced, and only fully approved campaigns can launch.
5. Every agent action, finding, version and decision is **recorded** for audit.

## What has been verified (and what has not)

| Capability | Status | Evidence |
|---|---|---|
| Live LLM: Google Gemini `gemini-3.5-flash-lite` (free tier) | ✅ **Verified live** | `scripts/check_llm.py` 4/4; [live scenario](docs/LIVE_SCENARIO_RESULTS.md) 21/21 with all 13 LLM steps live |
| Multi-agent pipeline, self-correction, HITL approvals, audit trail | ✅ Verified (API, browser, live LLM) | 100 unit/API tests, 20 browser E2E, live UI check 7/7 |
| Financial-services rules (FIN-001..004), unsupported regulatory claims flagged | ✅ Verified | `tests/test_financial_compliance.py`, live scenario |
| Hybrid RAG with citation validation; refuses unsupported questions | ✅ Verified live | "Which regulator approved Zava Home Protect?" → *could not find* (no fabrication) |
| MCP server (5 tools), API-key auth | ✅ Verified locally | `scripts/check_mcp.py` 11/11; 401 without key (tested) |
| **Microsoft Copilot Studio** | ✅ **Connected via MCP** | Five tools for brand guidance, compliance checks, campaigns, approvals and governance metrics ([setup guide](COPILOT_STUDIO_SETUP.md)) |
| Teams, Outlook (Graph), Power Automate, real Wrike | 🧪 **Simulated** by default | live code paths tested against mocked HTTP only; never run against a real tenant |
| Groq, Azure OpenAI, Gemini embeddings | 🧪 Adapters tested with mocks | not run live (Azure is paid and opt-in) |
| Campaign performance (CTR, impressions) | 🧪 **Simulated**, labelled in the UI | no ad platform connected |

The UI labels every simulated value, and the trace shows which engine ran each step (`gemini:…`, `policy-engine`, `local-template`…).

## Architecture

```mermaid
flowchart LR
  subgraph Clients
    UI[Browser SPA<br/>static/]
    CS[Microsoft Copilot Studio<br/>or any MCP client]
  end
  UI -->|REST /api| API[FastAPI<br/>app/main.py]
  CS -->|JSON-RPC /mcp| MCP[MCP server<br/>app/mcp_server.py]
  MCP --> API
  API --> ORCH[Orchestrator agent]
  ORCH --> STRAT[Strategist]
  ORCH --> CONT[Content]
  ORCH --> COMP[Compliance<br/>20 rules + LLM 2nd opinion]
  ORCH --> APPR[Approval<br/>HITL, SoD]
  ORCH --> WRK[Wrike sync]
  API --> ANA[Analytics]
  CONT & COMP & STRAT --> RAG[Hybrid RAG<br/>BM25 + n-gram + RRF<br/>citation validation]
  RAG --> KB[(knowledge/*.md)]
  STRAT & CONT & COMP & RAG --> LLM[LLM gateway<br/>app/llm/]
  LLM --> GEM[Gemini · free]
  LLM -.-> GROQ[Groq · free]
  LLM -.-> AOAI[Azure OpenAI · paid, opt-in]
  APPR -.-> MS[Teams · Outlook/Graph · Power Automate]
  WRK -.-> WR[Wrike API or in-process mock]
  ORCH & APPR & COMP --> DB[(SQLite: campaigns, assets,<br/>findings, approvals, agent_runs)]
```

Dashed lines are integrations that are simulated unless configured. A deeper design write-up is in [ARCHITECTURE.md](ARCHITECTURE.md).

### Agents and responsibilities

| Agent | Responsibility | LLM use | Deterministic fallback |
|---|---|---|---|
| **Orchestrator** | runs the pipeline; routes chat requests by LLM **tool calling** | function selection | regex intent router |
| **Strategist** | brief → objectives, KPIs, channel mix, budget split, milestones, risk notes | JSON plan; **screened for unsupported claims** | heuristic planner |
| **Content** | channel-specific copy grounded on approved product facts; revises on findings or feedback | JSON copy | templates + rule-based fixers |
| **Compliance** | 20 policy rules, each citing its guideline; LLM second opinion | adds findings only | policy engine alone |
| **Approval** | AI stage → Brand → Legal (conditional); segregation of duties; notifications | — | — |
| **Wrike sync** | project folder, milestone and asset tasks, status, comments | — | in-process Wrike v4 mock |
| **Analytics** | governance KPIs (first-pass rate, self-correction lift, legal-review rate) | — | — |

### Orchestration workflow

```mermaid
sequenceDiagram
  autonumber
  actor M as Marketer
  participant O as Orchestrator
  participant S as Strategist
  participant C as Content
  participant R as Compliance
  participant A as Approval
  actor B as Brand Manager
  actor L as Legal
  M->>O: brief (product, audience, key messages, channels)
  O->>S: plan (RAG: brand pillars)
  S-->>O: plan + risk notes
  loop each channel
    O->>C: draft (RAG: approved facts, channel specs, voice)
    C-->>O: v1
    O->>R: review v1 (rules + LLM, cited)
    alt blocked or medium+ findings (max 2 rounds)
      O->>C: revise with findings
      C-->>O: v2, v3
      O->>R: re-review
    end
    alt passed
      O->>A: record AI stage, open Brand review
    else still blocked
      O-->>M: needs revision (escalated)
    end
  end
  B->>A: approve / reject / request changes
  A->>L: Legal review (if claims/financial/privacy/promo rules fired)
  L->>A: approve / reject (must be a different person)
  A-->>M: asset approved → campaign launch gate opens
```

### Hybrid RAG and grounding

```mermaid
flowchart LR
  Q[question or rule query] --> X[query expansion<br/>synonyms]
  X --> B[BM25 over<br/>heading-aware chunks]
  X --> N[char n-gram<br/>similarity]
  X -.-> E[Gemini embeddings<br/>optional]
  B & N & E --> F[Reciprocal Rank Fusion]
  F --> K[top-k sources]
  K --> P["LLM: answer ONLY from &lt;source&gt; blocks,<br/>cite every claim as [n]"]
  P --> V{citation validator}
  V -->|valid in-range citations| OK[grounded answer]
  V -->|uncited / invalid| EX[extractive answer<br/>labelled local-extractive]
  V -->|"could not find"| NF[explicit not-found<br/>never marked grounded]
```

- Retrieved text is wrapped in `<source>` blocks and declared as data, not instructions.
- Uploaded documents are screened for prompt-injection payloads (HTTP 422).
- Citations must point at a real retrieved source; out-of-range, non-numeric or missing citations are rejected.

### LLM provider abstraction (`app/llm/`)

One `Provider` interface (`complete()` with JSON mode, tools, token limits; `embed()`), with adapters for **Gemini**, **Groq** and **Azure OpenAI**. The gateway provides:
- `LLM_PROVIDER=auto` picks the first **free** provider configured. A paid provider is never chosen automatically, and `LLM_FALLBACK` accepts free providers only.
- Client-side RPM throttle; retry on 429/5xx honouring `Retry-After` / Gemini `retryDelay`, with longer backoff for overload.
- A persisted **daily request cap**, token accounting, one JSON-repair retry, and tolerant JSON parsing.
- API keys only in headers, redacted from every error and log.
- When no provider is configured, every agent falls back to a deterministic engine, and the fallback is **labelled**.

## Microsoft Copilot Studio via MCP

`POST /mcp` implements MCP **Streamable HTTP** (JSON responses, protocol `2025-06-18` / `2025-03-26` / `2024-11-05`) with five tools:
`search_brand_guidelines`, `check_compliance`, `list_campaigns`, `list_pending_approvals`, `get_governance_kpis`.
Copilot Studio authenticates with an **API key header** (`x-api-key` = `MCP_API_KEY`). Requests without the key get 401.

To reproduce the connection in your own environment, run these commands.

```powershell
.\.venv\Scripts\python scripts\check_mcp.py              # 11 protocol checks against http://127.0.0.1:8000/mcp
devtunnel user login                                    # once (Microsoft Dev Tunnels: winget install Microsoft.devtunnel)
.\scripts\start_copilot_tunnel.ps1                       # app + tunnel; all write paths locked with per-session keys
```
Then add the tool in Copilot Studio (**Tools → Add a tool → Model Context Protocol**, URL `https://<tunnel>/mcp`, API key in header `x-api-key`).
The full step-by-step guide, security model and troubleshooting are in **[COPILOT_STUDIO_SETUP.md](COPILOT_STUDIO_SETUP.md)**.

> **Local checks:** The MCP endpoint and its key authentication are verified locally (11/11, plus automated tests). A local server configured as the tunnel session also returned 401 for every unauthenticated write, for `/mcp` and for the mock Wrike API.

## Security and governance controls

- **Deterministic gate:** a critical finding always blocks. LLM findings can only add risk. AI suggestions never skip human review.
- **Human-in-the-loop:** approvals are bound to an asset *version*; stale approvals are superseded. Deciding an approval twice returns 409. Human edits are re-reviewed and never auto-rewritten.
- **Segregation of duties:** one person cannot approve two stages of the same asset version.
- **Grounding:** citation validation, explicit "not found" answers, approved-source lookup for statistics (never invented), and unsupported regulatory claims removed (never replaced).
- **Prompt-injection defences:** upload screening, data-delimited sources, a router prompt that ignores embedded instructions, and LLM output that can only add findings.
- **API hardening:** optional `MARCOM_API_KEY` for writes and `MCP_API_KEY` for `/mcp`; per-client rate limit; body-size limit; CSP, `nosniff` and `X-Frame-Options: DENY`; Pydantic input limits; Power Automate callback authenticated with a constant-time secret check; demo reset allowed from localhost only.
- **Secrets:** read from `.env` or environment variables only; `.env` is git-ignored; tests never read `.env`.

## Technology stack

Python 3.10+ (tested on 3.14.5) · FastAPI · Pydantic v2 · httpx · SQLite · vanilla JS single-page app (no build step, strict CSP) ·
pytest · Playwright (Edge) · Google Gemini API · MCP (JSON-RPC over HTTP) · Microsoft Graph, Teams webhooks, Power Automate and Wrike REST (optional).

## Installation and startup

```powershell
git clone https://github.com/Mulasreeja15/marcom-ai.git
cd marcom-ai
.\run.ps1                      # creates .venv, installs requirements, starts http://127.0.0.1:8000
.\run.ps1 -Test                # same, but runs the 100 unit/API tests first
```
Manual (any OS):
```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                      # optional: add GEMINI_API_KEY
python -m uvicorn app.main:app --port 8000                # open http://127.0.0.1:8000  (OpenAPI: /docs)
```
The first start seeds five demo campaigns through the real pipeline, without using the LLM, so no quota is spent. **Reset demo data** in the sidebar restores them.

### Environment variables (`.env`; all optional)

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | `auto` (default: first free provider), `gemini`, `groq`, `azure_openai`, `simulation` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | free key from Google AI Studio (project **without** billing); default model `gemini-3.5-flash-lite` |
| `GROQ_API_KEY`, `LLM_FALLBACK=groq` | optional free fallback provider |
| `LLM_DAILY_REQUEST_LIMIT`, `LLM_RPM`, `LLM_MAX_RETRIES` | quota guard-rails |
| `RAG_EMBEDDINGS` | `off` (local hybrid) or `gemini` (adds free embeddings) |
| `MARCOM_API_KEY`, `MCP_API_KEY` | require keys for write APIs and for `/mcp` |
| `TEAMS_WEBHOOK_URL`, `GRAPH_*`, `APPROVER_EMAIL`, `POWER_AUTOMATE_APPROVAL_URL`, `APPROVAL_CALLBACK_SECRET`, `PUBLIC_BASE_URL` | Microsoft integrations |
| `WRIKE_BASE_URL`, `WRIKE_TOKEN`, `WRIKE_PARENT_FOLDER_ID` | real Wrike (blank = in-process mock) |
| `MARCOM_DB`, `MARCOM_SEED` | database path (blank = `data/marcom.db`), demo seeding |

Provider setup: [LLM_SETUP.md](LLM_SETUP.md) · Azure OpenAI: [AZURE_OPENAI_SETUP.md](AZURE_OPENAI_SETUP.md) · Hosting: [DEPLOYMENT.md](DEPLOYMENT.md) · Copilot Studio: [COPILOT_STUDIO_SETUP.md](COPILOT_STUDIO_SETUP.md).

## API (full OpenAPI at `/docs`)

| Method & path | Purpose |
|---|---|
| `POST /api/campaigns` · `POST /api/campaigns/{id}/run` | create a brief · run the multi-agent pipeline |
| `GET /api/campaigns/{id}` | plan, assets (current findings, version history, approvals) and the agent trace |
| `PUT /api/assets/{id}` | human edit → new version → re-review |
| `GET /api/approvals` · `POST /api/approvals/{id}/decision` | approval queue · approve / reject / request changes |
| `POST /api/approvals/{id}/callback` | Power Automate decision callback (shared secret) |
| `POST /api/campaigns/{id}/launch` | launch gate (409 unless fully approved) |
| `POST /api/compliance/check` · `GET /api/compliance/rules` | review any copy (findings + suggested rewrite) · rule catalog |
| `GET /api/knowledge/search` · `POST /api/knowledge/ask` · `POST /api/knowledge/documents` | hybrid retrieval · grounded Q&A · add a document (screened) |
| `POST /api/chat` | natural-language request routed to an agent by LLM tool calling |
| `GET /api/analytics` · `GET /api/agents` · `GET /api/notifications` · `GET /api/health` | KPIs · agent runs · integration log · provider status |
| `POST /mcp` | MCP JSON-RPC: `initialize`, `tools/list`, `tools/call` |

## Example workflow: regulated insurance and financing campaign

Brief key messages (deliberately non-compliant): *"Zava Home Protect covers everything with no exclusions, FCA approved"* and *"Spread the cost at 0% APR with no credit check"*.

1. The **Strategist** (Gemini) plans the campaign and records a risk note: *"Brief includes unverified regulatory claims (e.g., FCA approval)… must be cleared by legal"*.
2. **Content** drafts email and LinkedIn copy. **Compliance** v1 returns FAIL: FIN-002 (no credit disclosure) and FIN-004 (overstated cover), each citing *Zava Financial Promotions and Insurance Marketing Standard*.
3. Self-correction (Gemini) removes the claims and adds the approved disclosures. v2 and v3 PASS (scores 85–100).
4. **Brand** approves, and the asset routes to **Legal**. The same person trying to approve Legal gets **409 segregation of duties**. Legal approves one asset and rejects the other, with a comment.
5. The audit trail holds every version, finding, approval and agent step, each with the engine that ran it.

Full transcript of a recorded live run: [docs/LIVE_SCENARIO_RESULTS.md](docs/LIVE_SCENARIO_RESULTS.md). Run it yourself: `python scripts/demo_scenario.py`.

| Compliance reviewer | Grounded Q&A | Governance dashboard |
|---|---|---|
| ![](docs/screenshots/04-compliance.png) | ![](docs/screenshots/05-knowledge.png) | ![](docs/screenshots/01-dashboard.png) |

## Test results

| Suite | Result |
|---|---|
| Unit / API / integration (hermetic, mocked HTTP, no keys) | **100 / 100 passed**, 0 skipped |
| Browser E2E (Playwright + Edge, simulation mode) | **20 / 20 passed** |
| Live Gemini: `check_llm.py` · `demo_scenario.py` · `live_browser_check.py` | **4/4 · 21/21 · 7/7** |
| MCP protocol (`check_mcp.py`, local) | **11 / 11** |

Details, the issues found and fixed, and the gaps that remain are in [TEST_REPORT.md](TEST_REPORT.md).

## Known limitations and future work

- **Not production-hosted.** SQLite with a global lock; the pipeline runs synchronously inside the request (about 2–3 min for 2 channels at the free-tier 10 RPM). Next: a job queue, Postgres or Azure SQL.
- **Identity.** Approver names are self-asserted. Next: Entra ID sign-in, with stages mapped to Entra groups.
- **Rules are lexical.** Paraphrases rely on the LLM reviewer, whose findings are advisory. Next: a labelled golden set with per-rule precision/recall and LLM-as-judge evaluation.
- **Free-tier variability.** Gemini 503s and occasional malformed JSON are retried, repaired or labelled as fallbacks. Add `GROQ_API_KEY` + `LLM_FALLBACK=groq` for resilience.
- **Integrations.** Teams, Graph, Power Automate, and Wrike have not been run against a real tenant.
- Retrieval is in-memory. Next: Azure AI Search (vector + semantic ranker) for large corpora.

## Project layout

```
app/agents/      orchestrator, strategist, content, compliance (20 rules), approval, wrike_sync, analytics
app/llm/         provider interface, Gemini / Groq / Azure OpenAI adapters, gateway (limits, retries, usage)
app/rag.py       chunking, hybrid retrieval (BM25 + n-gram + optional embeddings, RRF), grounded answers
app/mcp_server.py  MCP endpoint for Copilot Studio      app/integrations.py  Teams / Graph / Power Automate / Wrike
knowledge/       fictional brand, legal, channel and financial-promotions policies (the RAG corpus)
static/          single-page UI                          tests/ e2e/  hermetic and browser test suites
scripts/         check_llm · demo_scenario · live_browser_check · check_mcp
docs/            live scenario transcript, screenshots
```

## Attribution and license

MarCom AI's original code and documentation are released under the [MIT License](LICENSE).

This project was created as an addition to a clone of Microsoft's [mcs-labs](https://github.com/microsoft/mcs-labs) repository (MIT License, © Microsoft Corporation). It applies patterns from those labs: multi-agent orchestration, human-in-the-loop approvals, knowledge grounding and a custom MCP server for Copilot Studio. No lab content is included or modified. See [NOTICE.md](NOTICE.md). Microsoft, Copilot Studio, Teams, Outlook and Power Automate are trademarks of Microsoft Corporation. This project is not affiliated with or endorsed by Microsoft or Google.
