# MarCom AI — Architecture

This document describes how the system is built and why. Everything refers to code in this repository.

## 1. Goals and non-goals

**Goals**
- Generate channel-specific marketing copy that is **grounded** in approved facts and **governed by policy**, with humans making the final decision.
- Be **explainable and auditable**: every finding cites a guideline, every step records which engine ran it, and every decision records who made it and for which version.
- Run anywhere at **zero cost**: the app works fully offline (deterministic engines), uses free LLM tiers when configured, and never escalates to a paid provider automatically.
- Be **reusable from Microsoft Copilot Studio** through MCP.

**Non-goals (for this MVP)**
- Production hosting, multi-tenant isolation, SSO, or horizontal scale.
- Legal advice. The financial-promotions standard is fictional and illustrative.

## 2. Component view

| Layer | Module | Notes |
|---|---|---|
| UI | `static/index.html`, `static/app.js`, `static/styles.css` | Vanilla JS single-page app, hash routing, no build step, strict CSP (`script-src 'self'`). A render-sequence token prevents stale views. |
| API | `app/main.py` | FastAPI: REST endpoints, security middleware (API key, rate limit, body limit, headers), startup lifecycle |
| MCP | `app/mcp_server.py` | JSON-RPC 2.0 over Streamable HTTP; 5 tools; optional `x-api-key` |
| Agents | `app/agents/*.py` | orchestrator, strategist, content, compliance, approval, wrike_sync, analytics; each action is traced by `agents/base.py::traced` |
| Retrieval | `app/rag.py` | chunking, hybrid retrieval, grounded answering, citation validation, injection screening |
| LLM gateway | `app/llm/` | `base.py` (types, HTTP retry, JSON parsing, redaction), `providers.py` (Gemini, Groq, Azure OpenAI), `__init__.py` (selection, fallback, throttle, caps, usage) |
| Integrations | `app/integrations.py`, `app/wrike_mock.py` | Teams webhook, Graph `sendMail`, Power Automate HTTP trigger, Wrike client (real API or in-process mock over `httpx.ASGITransport`) |
| Persistence | `app/db.py` | SQLite, one short-lived connection per operation, global re-entrant lock, idempotent non-destructive schema creation verified at startup |
| Config | `app/config.py` | environment variables and an optional `.env`. Blank values mean "use the default"; `PASTE_…` placeholders mean "not configured" |

### Data model (SQLite)

| Table | Purpose |
|---|---|
| `campaigns` | brief, plan (JSON), status (`draft → generating → in_review → approved → launched`), Wrike folder |
| `assets` | one per channel. Current `version`, `first_pass_score`, `compliance_score`, `revisions`, `requires_legal`, status |
| `findings` | every rule or AI finding **per asset version**: rule id, severity, excerpt, suggestion, citation, source engine |
| `approvals` | stage (1 AI, 2 Brand, 3 Legal), approver role, decision, decided_by, comment, **asset_version** |
| `agent_runs` | audit trace: agent, action, detail, **mode** (which engine ran it), duration |
| `notifications` | every Teams, Outlook or Power Automate call, with mode (`live`/`simulated`) and status |
| `documents`, `embeddings` | RAG corpus (bundled and uploaded) and the cached embedding vectors |
| `llm_usage` | per-day, per-provider requests, failures and tokens. Enforces the daily cap |
| `wrike_*` | state of the *mock* Wrike API only |

## 3. Main data flow: running a campaign

1. `POST /api/campaigns` stores the brief. `POST /api/campaigns/{id}/run` calls `orchestrator.run_campaign`.
2. **Strategist** builds a heuristic plan, then asks the LLM to improve it (JSON). An LLM plan is **screened** with the critical rules (FIN-001, FIN-004, CLM-002, LEG-002); any unsupported claim it restates becomes a risk note.
3. **Wrike sync** creates a project folder and milestone tasks.
4. For each channel:
   1. **Content** retrieves approved product facts, channel specs and voice guidance (RAG) and drafts the copy (LLM JSON, or a template).
   2. `first_pass_score` is computed by the deterministic engine. This is the honest baseline for analytics.
   3. **Compliance** runs the 20 rules. Each finding gets the citation of the top guideline chunk for that rule. The LLM second opinion receives guidance retrieved *for this copy* and may add findings (severity capped at *high*).
   4. **Self-correction** runs while the copy is blocked or has medium-or-higher findings, for at most 2 rounds. Content revises with the findings (LLM, or deterministic fixers), a new version is created, and Compliance re-reviews it.
   5. If it passes, **Approval** records the AI stage and opens *Brand review*, notifying Teams, Outlook and the Power Automate flow (live or simulated). If it is still blocked, the asset is marked `needs_revision` and escalated.
   6. `requires_legal` is set if any claims, legal, financial, privacy or SMS rule fired on **any** version, so a rewrite cannot hide the need for Legal.
5. **Human decisions** (`POST /api/approvals/{id}/decision` or the Power Automate callback):
   - approve: Brand moves to Legal if required, otherwise the asset is approved.
   - reject: the asset is rejected.
   - request changes: Content revises with the feedback, then a new review cycle runs.
   - Rules: deciding the same approval twice is refused; stale pending approvals are superseded when the version changes; **segregation of duties** stops one name approving two stages.
6. When every non-rejected asset is approved, the campaign is `approved` and `POST /launch` opens. Analytics then reports KPIs.

## 4. Key design decisions

| Decision | Why | Trade-off / mitigation |
|---|---|---|
| **Deterministic policy engine as the gate; LLM as an additive second opinion** | Compliance must be reproducible, explainable and testable. An LLM must never be able to *clear* a violation. | Lexical rules miss paraphrases. The LLM reviewer adds advisory findings that humans see. Next step: a labelled evaluation set. |
| **Self-correction before human review, bounded at 2 rounds** | Reviewers see the best compliant version; the loop cannot run forever. | Rewrites can drift, so Legal is forced by findings on *any* version. |
| **Unsupported regulatory claims are removed, never replaced** (`_regulatory_fix`) | Inventing a "compliant" regulatory statement is itself a fabrication. Legal supplies such statements. | Copy may read slightly shorter after the fix. |
| **Citation validation** (`validate_citations`, `attach_declared_citations`) | An answer is trusted only if it cites real retrieved sources. Declared-only citations are accepted only when all are valid source ids. | A rejected answer falls back to an extractive answer, labelled `local-extractive`. |
| **Every agent step records its engine (`mode`)** | No silent fallback: the trace shows `gemini:…` versus `local-template` or `policy-engine`. | The scenario script *fails* when a live run falls back. |
| **Provider-agnostic gateway, free-only automatic selection** | Swap providers with configuration only; a failure can never escalate to paid usage. | Free tiers are variable (503s, malformed JSON): retries, repair, tolerant parsing, labelled fallback. |
| **Hybrid lexical retrieval in-process** | Zero infrastructure, deterministic and instant re-indexing. n-grams and synonyms cover vocabulary mismatch; optional embeddings add semantic recall. | Not built for very large corpora. Azure AI Search is the production mapping. |
| **MCP with JSON responses (no SSE)** | Simplest transport that Copilot Studio and other MCP clients accept; stateless tools. | No server-initiated notifications or streaming. |
| **SQLite + global lock + synchronous pipeline** | A simple, portable MVP. | Serialises writes, and a live-LLM run takes minutes inside one request. Next: a job queue (Azure Functions/Service Bus or Celery) with Postgres or Azure SQL. |
| **Graceful degradation for integrations** | Notification failures are logged with status, never thrown into the workflow. | Production would need alerting on failed notifications. |
| **Seeding never spends LLM quota** (`llm.local_only()`) | Startup and demo reset must be free and deterministic. | Seeded copy is template-based, and the trace labels it so. |

## 5. Security model

- **Trust boundaries:** brief text, uploaded documents, chat messages and LLM output are all untrusted.
  - Uploads are screened for instruction-like payloads (422).
  - Retrieved text is wrapped as `<source>` data.
  - The router prompt ignores embedded instructions.
  - LLM output can only add findings and must pass citation validation.
  - LLM plans are screened for unsupported claims.
- **AuthN/Z (MVP level):** optional shared API keys for writes (`MARCOM_API_KEY`) and MCP (`MCP_API_KEY`). The Power Automate callback uses a shared secret with constant-time comparison. Demo reset is allowed from localhost only.
- **Abuse and cost:** per-client write rate limit, body-size limit, daily LLM request cap, client RPM throttle, free-only provider selection.
- **Secrets:** environment variables or `.env` only (git-ignored). Keys travel in headers, never in URLs, and are redacted from errors and status output. Test suites never read `.env`.
- **Browser:** CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, and output escaping in the single-page app.
- **Known gap:** approver identity is self-asserted. Production should use Entra ID tokens, with stages mapped to Entra groups.

## 6. Testing strategy

- **Hermetic suites** (100 tests) mock every external HTTP call. They pin the rules, the fixers, the pipeline, approvals, security controls, provider request shapes, retry and repair behaviour, citation validation and startup on a fresh database.
- **Browser E2E** (20 tests) drives the real UI in Edge against a real server in simulation mode, and fails on any JavaScript error or unexpected HTTP error.
- **Live scripts** (`check_llm`, `demo_scenario`, `live_browser_check`, `check_mcp`) verify real Gemini behaviour and the MCP protocol on throwaway databases, and fail loudly on fallback.

## 7. Scaling path

| Concern | MVP | Production direction |
|---|---|---|
| Long LLM pipelines | synchronous request | background jobs with progress events (SSE/WebSocket); idempotent steps |
| Data | SQLite file | Postgres or Azure SQL; Dataverse if Power Platform-centric |
| Retrieval | in-memory hybrid | Azure AI Search (vector + BM25 + semantic ranker), per-tenant indexes |
| Identity | self-asserted names, shared keys | Entra ID (OIDC) for UI and API; OAuth for MCP in Copilot Studio |
| LLM | free tiers, one region | paid capacity with quotas, multi-provider failover, response caching, evaluation gates in CI |
| Observability | `agent_runs` table | OpenTelemetry traces, cost dashboards, alerting on fallback rate and failed notifications |
