# MarCom AI — Technical Interview Guide

Every answer refers to code that exists and is tested in this repository. The live demo script is in [DEMO_GUIDE.md](DEMO_GUIDE.md), and the design is in [ARCHITECTURE.md](ARCHITECTURE.md).

## 1. The 60-second pitch

MarCom AI turns a marketing brief into channel-ready copy that is **compliant by design**:
- A **Strategist** agent plans the campaign. A **Content** agent drafts each channel, grounded in approved product facts (hybrid RAG).
- A **Compliance** agent applies 20 deterministic rules, each citing its guideline (brand, legal, channel, inclusivity and a financial-promotions pack for insurance and credit). An LLM second opinion can only *add* findings.
- Content **self-corrects** (at most 2 rounds) before any human sees it. Then the **Approval** agent runs AI stage → Brand → Legal, with segregation of duties.
- Every step records which engine ran it, and every decision is bound to an asset version.
- The governance tools are exposed to **Copilot Studio via MCP**. The LLM layer is provider-agnostic and verified live on the Gemini free tier.

## 2. Numbers you can quote (all verifiable)

- 7 agents · 20 policy rules (12 route to Legal) · 7 knowledge documents · 5 MCP tools
- 100 hermetic unit/API tests + 20 Playwright browser tests, all passing
- Live Gemini: `check_llm.py` 4/4, `demo_scenario.py` 21/21 (13 LLM-backed steps, none fell back), `live_browser_check.py` 7/7, `check_mcp.py` 11/11 locally
- **No** production users, business metrics or real-tenant integrations. Say so if asked.

## 3. Architecture and agents

**Q1. Why multiple agents instead of one big prompt?**
Each agent has a narrow contract and a deterministic fallback, so each can be tested and replaced on its own. The orchestrator (`orchestrator.py`) owns control flow: the plan → draft → review → self-correct → approve loop with bounded retries. Control flow should not depend on an LLM deciding what to do next. The LLM is used where language matters (planning, drafting, rewriting, reviewing nuance, routing chat). Rules, state transitions and approvals stay in code.

**Q2. How do you stop the LLM from approving non-compliant content?**
It never decides on its own. `compliance.review()` merges the rule findings and the LLM findings, and the score only goes down. Any critical finding blocks (`passed = score >= 70 and not critical`). LLM findings are capped at *high*, so they are advisory. Humans always review after the AI stage. Legal is required if claims, legal, financial, privacy or SMS rules fired on **any** version, so a rewrite cannot hide a past violation.

**Q3. What happens when a human edits copy or requests changes?**
- An edit creates a new version, which is re-reviewed **without** auto-rewriting (`allow_self_correction=False`), to respect human authorship.
- Request changes makes the Content agent revise with the feedback, then a full review cycle runs.
- Open approvals for the old version are superseded. Approvals carry `asset_version`, so a decision always applies to the exact text reviewed. Deciding twice returns 409.

**Q4. How is segregation of duties enforced, and what are its limits?**
`approval.decide` refuses an approval when the same name (case-insensitive) already approved another human stage of the same version. The limit: names are self-asserted. Production needs Entra ID tokens, with stages mapped to Entra groups.

**Q5. How does chat routing work?**
With a provider configured, the orchestrator uses LLM **tool calling**. The tool catalogue is the MCP tool list (`check_compliance`, `search_brand_guidelines`, …), and the system prompt declares the user message as data. With no provider, or an invalid tool call, a regex intent router takes over. The response reports `router: gemini:…` or `rules`.

## 4. RAG and grounding

**Q6. Walk through the retriever.**
- Markdown is chunked by `##` heading; long sections are windowed, and the section title is weighted.
- Three rankings are fused with Reciprocal Rank Fusion (k=60):
  - BM25 (k1=1.4, b=0.75) over stemmed tokens, with synonym expansion (e.g. "unsubscribe" → STOP / opt-out)
  - character 3–5-gram TF-IDF cosine, robust to morphology
  - optionally, Gemini embeddings cached by chunk hash
- Each hit reports which retrievers ranked it.

**Q7. How do you know an answer is grounded?**
Sources are numbered `<source>` blocks, and the prompt says to answer *only* from them and cite inline as `[n]`. `validate_citations` keeps only citations that point at a real retrieved source and appear inline. Gemini sometimes lists its sources in the JSON `citations` field without inline markers. `attach_declared_citations` accepts that only when **every** declared citation is an integer in range, the text has no markers, and the answer is not a refusal; it then appends the markers. Anything else falls back to an extractive answer labelled `local-extractive`. A "could not find" answer is never marked grounded. 13 tests pin these cases.

**Q8. How do you prevent fabricated regulatory claims?** Several layers:
- FIN-001 flags claims like "FCA approved", "government-backed" or "FDIC insured" as critical.
- The fixer **removes** the claim and never substitutes another regulatory statement; Legal owns those.
- LLM strategy plans are screened, so a plan that restates the claim gets a risk note.
- Asked "Which regulator approved Zava Home Protect?", the RAG answer is *could not find*, because the knowledge base says regulatory status is not an approved claim.
- Verified live in `docs/LIVE_SCENARIO_RESULTS.md`.

**Q9. Prompt injection?**
- Uploaded documents are screened for instruction-like payloads and rejected with 422.
- Retrieved text is delimited as data, and the router prompt ignores embedded instructions.
- The LLM can only add findings, and its JSON output is parsed and length-capped.
- The UI escapes all output under a strict CSP.
- Gaps: no ML-based classifier (e.g. Azure AI Content Safety Prompt Shields) and no document approval workflow before indexing.

## 5. LLM engineering

**Q10. How is the LLM layer provider-agnostic, and how is it kept free?**
`Provider.complete(LLMRequest) -> LLMResponse` plus `embed()`. Gemini uses native `generateContent` and `functionDeclarations`; Groq and Azure share an OpenAI-compatible adapter. The gateway works as follows:
- `auto` picks the first **free** provider configured. `LLM_FALLBACK` refuses paid providers, so a failure can never escalate to paid usage.
- An RPM throttle, bounded retries that honour `Retry-After`/`retryDelay`, a persisted daily cap, and token accounting.
- Keys go only in headers and are redacted from every error.

**Q11. What broke when you went live on Gemini, and how did you fix it?**
- **Grounded answers were discarded.** Gemini put citations in the JSON list but not inline. Fixed with strict declared-citation acceptance plus a stronger prompt.
- **HTTP 503 "high demand" bursts.** Fixed with a longer backoff for 5xx (2 s, 4 s) than for 429.
- **Occasional malformed JSON with `finishReason=STOP`.** Parsing now tolerates raw newlines in strings (`strict=False`), and the error records the decoder position. There is also one repair retry.
- **The strategist echoed "FCA-approved" from the brief.** Fixed with a prompt rule plus screening of the plan.
- The scenario script now **fails** if any LLM-backed step falls back to a local engine, so a fallback can't pass unnoticed.

**Q12. Tell me about a hard bug.**
Startup crashed with `no such table: documents`, even though `init_db()` ran first. The root cause was the `.env` line `MARCOM_DB=   # default …`. It became an empty string, `_env()` returned it instead of the default, and `sqlite3.connect("")` opens a **private temporary database per connection**. The tables were created and then thrown away on close. The fix: blank env values use their defaults, and `init_db()` refuses non-persistent paths and verifies the schema from a second connection. Regression tests cover startup on a fresh database and on an existing one, where data must be preserved.

## 6. MCP and Copilot Studio

**Q13. How does the MCP server work?**
`POST /mcp` speaks JSON-RPC 2.0 over Streamable HTTP with JSON responses:
- `initialize` negotiates the protocol (2025-06-18, 2025-03-26 or 2024-11-05) and returns an `Mcp-Session-Id`.
- Notifications get 202; `tools/list` returns 5 tools with JSON schemas; `tools/call` returns text content with an `isError` flag.
- Unknown tools return -32602, unknown methods -32601, and `GET` returns 405 (no SSE).
- An optional `x-api-key` header protects it.

**Q14. How would Copilot Studio use it, and what is verified?**
In Copilot Studio you add an MCP tool with the server's HTTPS URL (a dev tunnel locally). The agent's generative orchestration then calls `check_compliance` or `search_brand_guidelines` when a user asks. `scripts/check_mcp.py` replays Copilot Studio's call sequence (11 checks) and passes against localhost. The actual Copilot Studio connection has **not** been made yet, because it needs a Microsoft sign-in and a tunnel.

**Q15. How would you build this natively on the Microsoft stack?**
- The orchestrator becomes a Copilot Studio agent with generative orchestration; specialists become connected agents.
- Knowledge moves to SharePoint or Dataverse; compliance becomes an MCP tool (already exposed).
- Approvals become a Power Automate multistage approval with an AI stage.
- Identity moves to Entra ID, and analytics to Power BI.

## 7. Testing and quality

**Q16. What is your testing strategy?**
- **Hermetic suites (100):** every rule has a positive case. They also cover fixers, the pipeline, approvals and segregation of duties, security controls, provider request shapes, retry and repair, citation validation and fresh-DB startup. All HTTP is mocked, and the suites never read `.env`.
- **Browser E2E (20):** real Edge against a real server, failing on any JS error or unexpected HTTP status.
- **Live scripts:** verify real Gemini behaviour and fail on silent fallback. Assertions were never relaxed to make tests pass. When counts changed (16 → 20 rules), the expectation was updated and the reason documented.

**Q17. How would you evaluate the agents' quality?**
Build a labelled golden set of compliant and non-compliant copy, and track per-rule precision and recall. Use LLM-as-judge for tone, calibrated against human labels. Track the first-pass rate and self-correction lift (already computed in `analytics.kpis()`). Gate releases in CI on regressions.

## 8. Scalability and trade-offs

**Q18. What breaks first at scale?**
- The synchronous pipeline: a live run takes minutes inside one HTTP request.
- The SQLite global lock.
- The in-memory index.

The next steps would be:
- queued jobs (Service Bus/Durable Functions or Celery) with progress events
- Postgres or Azure SQL
- Azure AI Search
- per-tenant indexes and rule packs
- OpenTelemetry tracing, mapped from `agent_runs`

**Q19. Biggest trade-offs you made?**
- Deterministic rules over pure LLM judgement: reproducible and auditable, but lexical. The LLM reviewer covers some of the nuance.
- Synchronous MVP over infrastructure: easy to run and demo, but not production-grade.
- Free-tier LLMs: zero cost, but variable reliability, mitigated with retries, repair and labelled fallback.

## 9. Known limitations (say these before you are asked)

- Teams, Outlook, Power Automate, real Wrike and Copilot Studio are not connected to a real tenant. They are tested with mocks or locally only.
- AI-REVIEW findings are advisory, and rules are lexical.
- Approver identity is self-asserted.
- Performance metrics (CTR, impressions) are simulated and labelled as such.
- The brand and the financial policy are fictional.
