# MarCom AI — Interview Guide

Everything here refers to code that exists and is tested in this folder. File references are clickable in most editors.

## 1. The 60-second pitch

MarCom AI turns a marketing brief into channel-ready copy that is **governed by design**:

- **Plan and draft.** A Strategist agent plans the campaign. A Content agent drafts each channel, grounded in the brand knowledge base (RAG).
- **Review and self-correct.** A Compliance agent scores every draft against 16 policy rules, each citing the guideline it comes from. The Content agent then fixes its own copy (at most two rounds) before any human sees it.
- **Human approval.** A multistage workflow follows: AI stage, then Brand Manager, then Legal. Legal is added only when a claims, promotion or privacy rule fired. Segregation of duties is enforced, and only fully approved campaigns can launch.
- **Tracking and reporting.** Work is mirrored to Wrike. An Analytics agent reports governance KPIs, such as the lift from self-correction (seed data: about 54 → 100).
- **Integrations.** Microsoft integrations (Azure OpenAI, Teams, Outlook via Graph, Power Automate, Copilot Studio via MCP) are live when configured and clearly simulated when not.

## 2. Demo script (about 7 minutes)

1. **Dashboard.** Show the KPI tiles, the insights and the "SIMULATED" labels. Make the point: *we never present fake data as real.*
2. **Campaigns → New brief.** The default brief contains a risky claim ("The best thermostat… guaranteed!!"). Click *Create & run agents*.
3. **Campaign page.** Walk through the strategy and budget, then the Wrike milestones. On each asset, compare the first-draft score with the final score and read the **multi-agent trace**: review v1 FAIL → self-correct → v2 PASS → approval started → Wrike task.
4. **Approvals.** Approve the Brand stage as "Jordan", then try to approve the Legal stage as "Jordan" → **segregation-of-duties error**. Approve as "Sam".
5. **Request changes** on another asset → a new version is created, re-reviewed and re-queued.
6. **Compliance reviewer.** Review the pre-filled copy, which fires 11 rules (score 0 → suggested rewrite scores 100), with citations.
7. **Knowledge.** Add a "Holiday blackout" document, then ask about it: the answer cites the new document straight away.
8. **Integrations.** Show the live/simulated status and the logged Adaptive Card and Graph payloads. Show **Wrike** tasks completing as approvals land.
9. **Chat:** `Check "100% guaranteed savings"` → routed to the compliance agent.

## 3. Architecture decisions (and why)

| Decision | Rationale | Trade-off |
|---|---|---|
| **Deterministic policy engine + optional LLM second opinion** (`app/agents/compliance.py`) | Compliance must be reproducible, explainable and testable. LLM findings can *add* risk, never remove it. | Regex rules miss nuance (implied claims, sarcasm), which the LLM layer covers when configured. |
| **Self-correction loop, at most 2 rounds** (`orchestrator.review_cycle`) | Humans should only review the best compliant version; bounded so it can't loop forever. | A rewrite might drift in meaning, so claims-related fixes still force a Legal stage (`requires_legal` looks at *all* versions' findings). |
| **Human edits are re-reviewed, never auto-rewritten** (`edit_asset`, `allow_self_correction=False`) | Respect human authorship; avoid the AI silently changing approved wording. | The human must fix their own violations. |
| **Every agent action traced** (`agents/base.py::traced`) | Observability and audit: the UI shows the multi-agent conversation per campaign. | Write amplification; fine for SQLite at this scale. |
| **Integration graceful degradation** (`integrations.py`) | Every external call is logged with mode and status. Failures are recorded, never thrown into the marketing workflow. | An outage means notifications are delayed, not blocked; needs alerting in production. |
| **Wrike mock behind the real contract** (`wrike_mock.py` + `WrikeClient` over `httpx.ASGITransport`) | Same HTTP semantics in tests and demo; switching to real Wrike is configuration only. | The mock is only a v4 subset (folders, tasks, comments). |
| **BM25 RAG in pure Python** (`rag.py`) | Zero infrastructure, deterministic, instant re-index on upload. | No semantic matching; production would use Azure AI Search hybrid (vector + BM25 + semantic ranker). |
| **RAG-grounded auto-fix** (`compliance.approved_source`) | When a statistic lacks a source, the fixer looks up the *approved* source line in the fact sheet. If there is none, it inserts an explicit placeholder flagged for Legal. It never invents one. | Depends on the fact sheet's formatting (quoted `*Source:` lines). |
| **MCP over Streamable HTTP with JSON responses** (`mcp_server.py`) | Copilot Studio supports MCP natively (guildhall lab pattern), so the platform's tools are reusable from any agent. | No SSE stream or server-initiated messages; tools are stateless. |
| **SQLite + global RLock** (`db.py`) | Simple, file-based, adequate for an MVP. | Serialises writes; production would use Azure SQL or Postgres or Dataverse. |
| **Vanilla JS SPA, no build** | Fast to run anywhere; strict CSP (`script-src 'self'`). | Hand-rolled rendering; a larger product would use React or Fluent UI. |

## 4. Advanced technical questions (with answers grounded in the code)

**Q1. How do you stop the LLM from approving non-compliant content?**
The LLM never decides pass or fail alone. `review()` combines the rule findings with the LLM findings, and the score only goes down. A critical finding blocks regardless of score (`passed = score >= 70 and not critical`). Human stages are always required after the AI stage.

**Q2. What happens to an open approval when the asset changes?**
`approval.supersede_open()` marks pending approvals `superseded` before a new chain starts. Approvals carry `asset_version`, so a decision can never apply to a different text than the one reviewed. Deciding an already-decided approval returns 409.

**Q3. How is segregation of duties enforced, and what are its limits?**
In `approval.decide`, an approve is rejected if the same `decided_by` (case-insensitive) already approved another human stage of the same asset version. *Limit:* `decided_by` is self-asserted. Production would take identity from Entra ID tokens and map stages to Entra groups (Brand, Legal).

**Q4. Walk through the RAG pipeline.**
Markdown is split on `## ` headings, and long sections are windowed at about 900 characters. Tokens are lower-cased, stop words removed and lightly stemmed; the section title is weighted by repeating it. BM25 (k1=1.4, b=0.75) ranks the chunks. Answers come from Azure OpenAI with numbered context and an "answer ONLY from context" instruction, or else from extractive sentence selection with `[n]` citations. Every compliance finding stores the citation of the top guideline chunk for its rule.

**Q5. How would you evaluate the agents?**
The tests already pin the behaviour: every rule has a positive case, auto-fix must reach ≥ 70 with no critical findings, and pipeline assets must improve over the first draft. Next steps:
- a golden set of labelled copy, measuring precision and recall per rule
- LLM-as-judge for tone, with human calibration
- regression tracking of first-pass rate and self-correction lift, already computed in `analytics.kpis()`

**Q6. Prompt injection: could a brief or uploaded document subvert the agents?**
The mitigations today:
- rules run on raw text, independent of the LLM
- the LLM can only add findings
- outputs are parsed as JSON with `response_format=json_object` and length-truncated
- all UI output is HTML-escaped under a strict CSP

Gaps: uploaded documents are trusted knowledge. Production needs document approval before indexing, Azure AI Content Safety / Prompt Shields, and source allow-lists.

**Q7. Why is the Wrike client async with an ASGI transport?**
The pipeline is async (LLM and HTTP I/O). `httpx.ASGITransport` lets the client call the in-process mock app with real request and response objects, so the code under test is the code that talks to real Wrike: form-encoded parameters, JSON-encoded `dates`, a bearer token.

**Q8. How does the Power Automate hand-off stay secure?**
The callback (`/api/approvals/{id}/callback`) requires a shared secret, compared with `hmac.compare_digest`. The secret is sent to the flow but replaced by a placeholder in the logged payload (this is tested). Production would use OAuth (Entra-protected API) or a signed per-approval token with expiry instead of a static secret.

**Q9. What makes the analytics trustworthy?**
Governance KPIs are computed from real platform data:
- first-pass vs final score
- legal-review rate
- decision latency
- top rules
- agent activity

Channel performance is explicitly simulated, deterministic (seeded by campaign ID) and labelled in the UI, the API (`performance_is_simulated`) and the insights text.

**Q10. How does the orchestrator route chat?**
Through ordered regex intents: compliance (needs quoted text), analytics, status, with RAG as the fallback. With an LLM you would replace this with tool-calling (the MCP tool list is already the right tool catalogue) and keep the regex as a fast path.

**Q11. Concurrency issues?**
SQLite access is serialised with an RLock and short-lived connections. The pipeline runs inside the request (simple, but long requests). In production, `run_campaign` becomes a queued job (Azure Service Bus or Durable Functions). That also makes the human-wait stages natural durable timers.

**Q12. How would this map onto Copilot Studio natively?**
- The Orchestrator becomes a Copilot Studio agent with generative orchestration.
- Specialists become child or connected agents (mcs-multi-agent lab).
- The knowledge base becomes SharePoint/Dataverse knowledge.
- Compliance becomes an MCP or custom connector tool (already exposed at `/mcp`).
- Approvals become an agent flow with a multistage approval, an AI stage then manual stages (human-in-the-loop lab).
- Analytics use Copilot Studio analytics plus Power BI.

**Q13. How is the LLM layer provider-agnostic, and how do you guarantee zero cost?**
`app/llm/base.py` defines `Provider.complete(LLMRequest) -> LLMResponse` and `embed()`. `providers.py` implements Gemini (native `generateContent`/`functionDeclarations`) and an OpenAI-compatible adapter shared by Groq and Azure. The router in `app/llm/__init__.py` provides:
- selection by `LLM_PROVIDER`
- a fallback chain that **refuses paid providers**
- the default `auto`, which never selects Azure
- a client-side RPM throttle and bounded retries honouring `Retry-After`/`retryDelay`
- a persisted daily request cap, with usage and tokens tracked in `llm_usage`

Agents see only `chat_json`, `chat_tools` and `embed`.

**Q14. How do you know a RAG answer is grounded?**
`rag.validate_citations` keeps only `[n]` markers that point at a real retrieved source *and* appear inline. An LLM answer with no valid citation is rejected in favour of the extractive answer, unless it is an explicit "not found". The response reports `grounded` and `citations`.

**Q15. What is the hybrid retriever?**
Three rankings fused with Reciprocal Rank Fusion (k=60):
- BM25 over stemmed tokens, with marketing synonym expansion
- character 3–5-gram TF-IDF cosine, robust to morphology and partial words
- optionally, free Gemini embeddings cached per chunk hash

Each hit reports which retrievers ranked it and at what position.

## 5. Known limitations (be upfront)

- **Without a configured LLM provider (Gemini/Groq/Azure), generation is template-based.** The copy is functional but formulaic, and free-text reviewer feedback is recorded but not interpreted by the local fixer.
- **Live integrations are only verified against mocked transports.** They have not been run against a real tenant.
- **Rule coverage is lexical.** Paraphrased claims ("can't be hacked") slip past without an LLM provider.
- **Free-tier limits.** Throttling at about 10 RPM makes a live pipeline run take roughly 1–2 minutes, and free-tier prompts may be used by the provider to improve its products.
- **The local fixer can produce awkward phrasing.** For example, "way better than before" after removing a competitor, or a mid-sentence trim on banners.
- **Identity is self-asserted.** There is no SSO and no per-role authorisation beyond the optional API key.
- **Scale limits.** There is a single process with a global DB lock, and the pipeline runs synchronously within the HTTP request.
- **The MCP server is minimal.** It has no SSE, resources or prompts; tools only.
- **Performance metrics are simulated.**

## 6. Production roadmap

1. **Identity:** Entra ID (MSAL) for the UI and API, with roles from Entra groups and `decided_by` taken from the token. Use managed identity for Azure OpenAI and Key Vault for secrets.
2. **Data:** Azure SQL / Postgres or Dataverse; blob storage for assets; immutable audit log, e.g. append-only tables or Purview.
3. **RAG:** Azure AI Search hybrid with semantic ranker; SharePoint as the source of truth for guidelines with an approval workflow; versioned guideline citations.
4. **AI safety:** Azure AI Content Safety and Prompt Shields; evaluation pipeline (Azure AI Foundry evaluations) on a golden set; model version pinning.
5. **Orchestration:** Durable Functions or Service Bus for the pipeline and human waits; retries with backoff and dead-lettering for integrations.
6. **Integrations:** Teams Adaptive Card *actionable* approvals via a bot or Power Automate; real Wrike webhooks to sync status back; ad-platform connectors for real performance data.
7. **Ops:** Application Insights with OpenTelemetry (the `agent_runs` trace maps onto spans), CI running pytest plus pa11y (the repo already has pa11y/lighthouse configs), deployment to Azure Container Apps.
8. **Governance:** a rules-as-data admin UI with rule versioning, per-market rule packs (EU/UK claims law), SLA timers and escalation on approvals.

## 7. Numbers to quote (from the seeded demo and tests)

- 7 agents · 16 policy rules (8 route to Legal) · 6 knowledge documents (about 30 chunks)
- 65 unit/API tests + 20 browser E2E tests (Edge via Playwright), including Gemini/Groq adapters, live-path tests for Azure OpenAI, Teams, Graph and Power Automate
- Seed data: average first-draft score about 54 → 100 after self-correction; 62.5% first-pass rate
