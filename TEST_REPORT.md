# MarCom AI — Test Report

**Current as of:** 2026-12-10 11:05 local · **Repository:** https://github.com/Mulasreeja15/marcom-ai (`main`)
**Environment:** Windows 11 · Python 3.14.5 · fastapi 0.166.0 · starlette 1.10.0 · httpx 0.29.0 · uvicorn 0.56.0 ·
pytest 9.2.0 · playwright 1.65.3 · Microsoft Edge (headless via Playwright `channel="msedge"`)

The automated suites are **hermetic**: they never read `.env`, never use real API keys and never call a real
provider (`MARCOM_DISABLE_DOTENV=1`, mocked HTTP transports). Live checks against Google Gemini are separate scripts (§2).

## 1. Automated results (recorded run)

| Suite | Command | Tests | Passed | Failed | Errors | Skipped | Duration |
|---|---|---|---|---|---|---|---|
| Unit / API / integration (mocked) | `python -m pytest` | 100 | **100** | 0 | 0 | 0 | 33.5 s |
| Browser E2E, Edge (simulation mode) | `python -m pytest e2e` | 20 | **20** | 0 | 0 | 0 | 16.3 s |

Also verified from a **fresh virtual environment** installed only from `requirements*.txt` in the standalone repository.
JUnit XML: `data/test-results/unit.xml`, `data/test-results/e2e.xml` (local artifacts; `data/` is git-ignored).
One warning is printed: a Starlette deprecation notice about `httpx` in `TestClient`; it does not affect results.

| File | Tests | Covers |
|---|---|---|
| `tests/test_compliance.py` | 25 | every brand/legal rule fires on a positive case, scoring, critical blocks, RAG-grounded auto-fix |
| `tests/test_platform.py` | 18 | API pipeline, 3-stage approvals, launch gate, versioning, callback secret, Wrike mock contract, MCP protocol, chat routing, security headers, API key, rate limit, body limit, injection screening, **MCP API key (401 without/wrong key)** |
| `tests/test_llm_providers.py` | 16 | provider selection (free-only auto/fallback), Gemini/Groq request shapes, tool calling, 429 retry, **5xx backoff**, daily cap, truncation, JSON repair, **raw-newline JSON**, secret redaction, hybrid RAG, quota-free seeding |
| `tests/test_financial_compliance.py` | 14 | FIN-001..004 on non-compliant vs compliant insurance/credit copy, 6 regulatory-claim phrasings, fixer never invents a regulatory statement, "0% APR" is not a statistic, no false positive on "privacy policy", regulated pipeline → Legal → reject + audit trail, MCP check, **strategist plan restating an unsupported claim is flagged** |
| `tests/test_rag_citations.py` | 13 | declared-only citations kept and marked inline; inline unchanged; empty / out-of-range / non-integer / string / bool citations rejected; "could not find" never marked grounded |
| `tests/test_live_integrations.py` | 9 | Teams, Graph, Power Automate, Azure OpenAI live code paths against mocked HTTP |
| `tests/test_db_startup.py` | 5 | blank env values use defaults, non-persistent DB path rejected, **fresh-DB app startup**, `check_llm.py` init sequence, non-destructive init on an existing DB |

Browser E2E (20): dashboard, 7 nav pages, create & run a campaign, Brand → Legal approval with a segregation-of-duties
error, request changes, reject, human edit re-review, compliance reviewer (12 findings / 11 rules; **rule catalog = 20 rules**),
knowledge ingest + ask, Wrike, chat routing, integrations page, launch gate, dark theme + demo reset. Each step fails on any
JS error or unexpected HTTP ≥ 400.

## 2. Live verification against Google Gemini (free tier, `gemini-3.5-flash-lite`)

Not part of the pytest suites, because they use a real key and free-tier quota. Each script uses a throwaway database.

| Script | What it does | Result |
|---|---|---|
| `scripts/check_llm.py` | model available to key, structured JSON, tool calling, grounded RAG answer with valid citations | **4/4 PASS**, RAG mode `gemini:gemini-3.5-flash-lite`, 0 failures |
| `scripts/demo_scenario.py` | regulated financial-services scenario end to end (see `docs/LIVE_SCENARIO_RESULTS.md`) | **21/21 PASS**; 13 LLM-backed agent steps all live; 19 Gemini calls; 0 provider errors |
| `scripts/live_browser_check.py` | same workflow driven through the UI in Edge against a live-LLM server; saves `docs/screenshots/` | **7/7 PASS**; no JS errors |
| `scripts/check_mcp.py` | Copilot Studio's MCP call sequence against the running server, with `x-api-key` | **11/11 PASS** (local endpoint, also with the tunnel-session lockdown: unauthenticated writes, `/mcp` and mock Wrike all 401). Not yet via a real tunnel |

**Observed during live runs (not hidden):** Gemini intermittently returned HTTP 503 "high demand" and, a few times,
malformed JSON. Earlier runs showed two steps falling back to local engines; every fallback is **labelled** in the trace
(`policy-engine`, `local-heuristic`, `local-policy-fixer`) and the scenario script fails when it detects one. Mitigations
added: longer 5xx backoff, tolerant JSON parsing of raw newlines, decoder position in the error. The recorded 21/21 run had 0 errors.

## 3. Issues found and fixed on 2026-12-10

| # | Symptom | Root cause | Fix | Regression test |
|---|---|---|---|---|
| 1 | `sqlite3.OperationalError: no such table: documents` at startup and in `check_llm.py` | `.env` line `MARCOM_DB=   # default …` → empty string; `_env()` returned it instead of the default; `sqlite3.connect("")` opens a private temp DB per connection, so tables vanished | blank env values fall back to defaults; `init_db()` rejects non-persistent paths and verifies the schema from a second connection | `test_db_startup.py` (5) |
| 2 | Correct Gemini RAG answers replaced by the local extractive answer | Gemini returned `"citations": [2]` without inline `[2]`; validator required inline markers | accept declared citations only when all are valid source numbers and the text has no markers; append markers; prompt requires inline markers | `test_rag_citations.py` (13) |
| 3 | Strategist plan (Gemini) restated "FCA-approved" from the brief | plans were not screened | prompt forbids restating brief claims; plan text screened by critical rules → risk note | `test_llm_strategy_plan_restating_unsupported_claim_is_flagged` |
| 4 | Two "malformed JSON" responses with `finishReason=STOP` | not reproduced in 4 targeted calls; raw control characters in strings are a known cause | `json.loads(strict=False)`; decoder message/position recorded | `test_parse_json_tolerates_raw_newlines_in_strings` |
| 5 | Gemini 503 bursts exhausted retries (1 s, 2 s) | short backoff for server overload | 5xx without `Retry-After` waits 2 s, 4 s | `test_server_overload_backs_off_longer_than_rate_limit` |
| 7 | MCP key compared with `!=`; mock Wrike accepted **any** bearer token (risky once the port is tunnelled) | not constant-time; no token check | `hmac.compare_digest` for the MCP key; mock Wrike requires the configured `WRIKE_TOKEN` (randomised per tunnel session) | `test_mcp_api_key_required_when_configured`, stricter `test_wrike_mock_contract` |
| 6 | E2E rule catalog expected 16 rows | 4 FIN rules intentionally added | expectation updated to 20 (finding counts on the sample copy unchanged) | — |

## 4. Not verified / known limitations

| Area | Status |
|---|---|
| Copilot Studio | MCP protocol verified locally only. **No real Copilot Studio connection yet** (needs a public tunnel + Microsoft sign-in). |
| Teams, Outlook/Graph, Power Automate, real Wrike | request shapes tested against mocks; **never run against a real tenant** |
| Azure OpenAI | mocked only (paid; opt-in) |
| Groq, Gemini embeddings | mocked only |
| Docker image / Render blueprint | written but **not build-tested** (Docker not installed on this machine) |
| Load, concurrency, accessibility audit, cross-browser, pen-test | not performed |

- AI-REVIEW (LLM) findings are advisory and capped at *high*; the deterministic rules are the blocking gate, and humans see every AI finding.
- Lexical rules miss paraphrases unless the LLM reviewer catches them.
- Segregation of duties compares self-asserted names (production: Entra ID identities).
- The pipeline runs synchronously in the HTTP request (≈ 2–3 min for 2 channels with the free-tier throttle of 10 RPM).
- The financial policy is **fictional and illustrative**, not a statement of any real regulation.

## 5. How to reproduce

```powershell
cd marcom-ai
.\.venv\Scripts\python -m pytest -q                     # 100 unit/API/integration tests (no keys, no network)
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest e2e -q                 # 20 browser E2E tests (uses installed Edge)
# live checks (need GEMINI_API_KEY in .env; use free-tier quota):
.\.venv\Scripts\python scripts\check_llm.py
.\.venv\Scripts\python scripts\demo_scenario.py --out docs\LIVE_SCENARIO_RESULTS.md
.\.venv\Scripts\python scripts\live_browser_check.py
.\.venv\Scripts\python scripts\check_mcp.py            # with the server running on :8000
```

---

## Historical record: 2026-12-09 report (superseded counts; kept for traceability)

**Date:** 2026-12-09 · **Branch:** `marcom-ai-development`
**Environment:** Windows 11 · Python 3.14.5 · fastapi 0.166.0 · httpx 0.29.0 · uvicorn 0.56.0 · pytest 9.2.0 ·
playwright 1.65.3 · Microsoft Edge 158.0.4370.61 (headless, via Playwright `channel="msedge"`)
**Mode under test:** local simulation. No `.env`; all external integrations unset.

### 1. Results (final recorded run, 13:19:36 – 13:20:08 local)

| Suite | Command | Tests | Passed | Failed | Errors | Skipped | Duration |
|---|---|---|---|---|---|---|---|
| Unit / API / integration | `python -m pytest` | 45 | **45** | 0 | 0 | 0 | 11.95 s |
| Browser E2E (Edge) | `python -m pytest e2e` | 20 | **20** | 0 | 0 | 0 | 17.26 s |

JUnit XML: `data/test-results/unit.xml`, `data/test-results/e2e.xml`.
Screenshots: `data/test-results/e2e-*.png`. These are local artifacts; `data/` is git-ignored.

**About the "44 tests" reported earlier:** all 44 were re-run and pass. The count is now 45 because one
regression test was added during this run (`test_finding_messages_quote_trimmed_match`, see §3). No existing
assertion was removed or relaxed.

Pytest prints one warning, a Starlette deprecation notice about `httpx` in `TestClient`. It does not affect results.

### 2. What was tested

### Unit / API suite (45 tests, `tests/`)

| File | Tests | Covers |
|---|---|---|
| `test_compliance.py` | 25 | Every rule fires on a positive example (15 parametrised cases); clean copy passes; "20% off" is not treated as a statistic; channel limits and SMS opt-out; findings cite the knowledge base; scoring and pass threshold; a critical finding blocks; auto-fix brings copy to ≥ 70 with no critical findings; the auto-fix pulls the *approved* source line from the fact sheet (RAG); banner trimming keeps the CTA; finding messages quote the trimmed match |
| `test_platform.py` | 15 | Default simulation mode; full pipeline (strategist → content → compliance → self-correction → approval → Wrike); pipeline runs once per draft (409); 3-stage approval order; launch gate (409 before approval); Wrike tasks set to Completed; notification channels logged; request-changes versioning and stale-approval 409; human edit with violations is blocked and the open approval superseded; Power Automate callback secret (401 and success); compliance check suggests a fix; knowledge upload/search/ask/delete; Wrike mock contract (401, 400, 404, form + JSON-encoded `dates`); MCP initialize / notification 202 / tools/list / tools/call / unknown tool; chat intent routing; seeded analytics; segregation of duties (case-insensitive); security headers and 422 input limit; API key required for writes |
| `test_live_integrations.py` | 5 | **Live code paths against a mocked HTTP transport:** Teams webhook Adaptive Card payload; Graph client-credentials token, then `/users/{upn}/sendMail` with bearer token; Power Automate payload carries the callback URL and secret, while the logged copy omits the secret; Azure OpenAI URL, `api-key` header and `json_object` format, driving the content agent; a failing live call is logged as `failed`, not raised |

### Browser E2E suite (20 tests, `e2e/test_browser_smoke.py`)

The suite starts its own uvicorn server on a free port with a temporary DB, so your demo data is not touched.
Each step **fails on any JS error or HTTP ≥ 400**, except the deliberate 409 from the segregation-of-duties step.

| # | Scenario (real clicks and typing in Edge) |
|---|---|
| 01 | Dashboard renders 6 KPI tiles and SVG charts; mode chip shows "local simulation" |
| 02 | All 7 nav links render the correct page and set the active state (7 parametrised cases) |
| 03 | Create a brief and click "Create & run agents": campaign page shows 3 assets pending approval, a `self-correct round 1` trace and one Wrike `create_project` |
| 04 | Brand approve as "Jordan E2E" routes to Legal; Legal approve as the same person shows a **Segregation of duties** error; approve as "Sam E2E" approves the asset |
| 05 | Request changes with a comment creates a new version (`Revised to vN`) |
| 06 | Reject shows "Asset rejected"; the campaign page then shows exactly 1 rejected and 1 approved asset |
| 07 | A human edit introducing violations is re-reviewed, giving "needs revision" |
| 08 | Compliance reviewer on the sample copy: Blocked; **12 findings across 11 distinct rules** (CLM-002 twice); suggested rewrite scores 100; rule catalog lists 16 rules |
| 09 | Ingest a document ("Indexed 2 chunk(s)"); asking about 25 December gets an answer citing the new document |
| 10 | Wrike page is labelled MOCK, shows more than 10 tasks including Completed ones; task comments expand |
| 11 | Chat: the suggestion routes to the compliance agent; a typed SMS question routes to the RAG agent and mentions STOP |
| 12 | Integrations: 8 cards; Teams, Graph, Power Automate and Wrike show "simulated"; the log contains teams, outlook and power-automate entries |
| 13 | The non-approved campaign has no Launch button; the launched campaign shows a Performance table labelled SIMULATED |
| 14 | Dark theme toggles; "Reset demo data" (confirm dialog) wipes the E2E campaign and reseeds |

### Manual checks during development (not automated)

- `curl` against the dev server on :8000: create → run (score 35 → 100) → Brand → Legal → launch.
- Response headers on the live server: CSP and `X-Frame-Options: DENY` present.

### 3. Failures found during this run and how they were fixed

| # | Symptom | Root cause | Fix | Verification |
|---|---|---|---|---|
| 1 | E2E `test_08` expected 11 `.finding` elements, got 12 | **Test expectation error.** The earlier claim "11 rules" counted distinct rules; CLM-002 legitimately fires twice ("100%" and "unhackable"). | Assertion made *stricter*: 12 findings **and** 11 distinct rule IDs **and** CLM-002 exactly twice. | passes |
| 2 | Finding message read `'100% '` (trailing space) | App bug: the regex `100% ?` captures the space and the message quoted the raw match | `_pattern_check` strips the match before formatting | new unit test `test_finding_messages_quote_trimmed_match` |
| 3 | **Intermittent E2E failures** (2 of 4 runs): `test_08` or `test_13` timed out with "element was detached from the DOM" | **Real app bug (race condition).** `render()` is async with no ordering guard. A slow render (e.g. the re-render after saving an asset) that finishes *after* a newer navigation overwrote the current page with a stale view. A real user who clicks quickly would hit this too. | Render sequence token in `static/app.js`: stale results are dropped | 5 of 5 consecutive E2E runs passed after the fix (12.7–15.8 s each), plus the final recorded run |
| 4 | One unit run took 58 min (`test_pipeline…` 2,370 s, `test_azure_openai…` 1,145 s), but all tests passed | **Environment, not code.** The Windows event log shows the laptop entering Modern Standby at 12:19:57, 5 s after the run started, and exiting at 13:18:28. | None needed | Re-run with the machine awake: 11.95 s |

### 4. Not tested / untested integrations

These are **not verified against real services**: no credentials were provided, and connecting them needs your sign-in or admin consent.

| Integration | Status |
|---|---|
| Azure OpenAI | Request shape unit-tested against a mock transport only. Generation quality, latency, rate limits and content filtering are untested. |
| Microsoft Teams webhook | Payload shape tested against a mock. Rendering of the Adaptive Card in a real Teams channel is untested. |
| Outlook via Microsoft Graph | Token and `sendMail` request shape tested against a mock. Real tenant, admin consent and mailbox delivery are untested. |
| Power Automate approval flow | Outbound payload and inbound callback tested locally. No real flow has been built or run. |
| Real Wrike API | Only the in-process mock (a v4 subset) is tested. Real Wrike may differ, e.g. in field names on folder creation, rate limits and pagination. |
| Copilot Studio via MCP | The MCP JSON-RPC protocol is tested with a local HTTP client. Never connected to Copilot Studio, which needs a dev tunnel and Microsoft sign-in. |
| Campaign performance data | Simulated by design; no ad platform exists to test against. |

**Other gaps:**
- No load or concurrency testing.
- No accessibility audit run: the repo has pa11y and Lighthouse configs, but they were not run on this app.
- Not tested on Firefox, Safari or mobile viewports.
- No security penetration testing.
- `MARCOM_API_KEY` is tested only at the API level; the UI prompt flow is not exercised by E2E.
- `run.ps1` was not executed end to end in this run; the server was started with the same uvicorn command.

### 5. Known limitations observed while testing

- **The local (no-LLM) generator produces formulaic copy,** e.g. "A highly rated thermostat on the market, designed to help." after rewriting a superlative.
- **Footnote marker missing from titles.** CLM-003 is satisfied by a `*Source:` line anywhere in the asset, so an email *subject* can keep "23%" without a `*` marker (visible in `e2e-04-approvals.png`).
- **Lexical rules only.** Paraphrased risky claims ("can't be hacked") are not caught unless Azure OpenAI is configured.
- **Self-asserted identity.** Segregation of duties compares free-text names, so it can be bypassed by typing a different name. Production needs Entra ID identities.
- **Long-running request.** The pipeline runs synchronously inside the HTTP request: about 1 s locally, but it would be much longer with a real LLM.

### 6. How to reproduce

```powershell
cd marcom-ai
.\.venv\Scripts\python -m pytest -v                       # 45 unit/API/integration tests
.\.venv\Scripts\pip install -r requirements-dev.txt       # playwright (uses installed Edge; no browser download)
.\.venv\Scripts\python -m pytest e2e -v                   # 20 browser E2E tests
# other browser: $env:E2E_BROWSER_CHANNEL="chrome"
```

### 7. Addendum: Azure OpenAI readiness (same day)

Changes in `app/llm.py`:
- automatic retry without `temperature` for reasoning-model deployments
- diagnosed 401/403/404/429 errors, surfaced on the Integrations page and in `/api/health`

New tests: `test_reasoning_model_temperature_retry` and `test_llm_errors_are_diagnosed_and_surfaced` (3 cases).

**Result after the change:** unit/API **49/49 passed** (11.8 s); browser E2E **20/20 passed** (18.7 s).
Still **not tested against a real Azure OpenAI deployment**: no credentials have been provided yet.
`scripts/check_llm.py` performs that check once `.env` is filled in.

### 8. Addendum: provider-agnostic LLM, hybrid RAG, security (2026-12-09)

**Result:** unit/API **65/65 passed** (24.9 s); browser E2E **20/20 passed** (19.8 s).

**New tests:** `tests/test_llm_providers.py` (14) and 2 new tests in `test_platform.py`. All of them use mocked HTTP; none touches a real provider.

| Area | What is asserted |
|---|---|
| Provider selection | `auto` picks Gemini, then Groq, and never Azure (paid) even with Azure credentials present; `LLM_FALLBACK` refuses paid providers; an unedited `PASTE_...` placeholder counts as not configured |
| Gemini adapter | URL `/v1beta/models/{model}:generateContent`; key only in the `x-goog-api-key` header (not the URL); `systemInstruction`; `generationConfig` with token limit, temperature and JSON mime type; usage tokens recorded |
| Tool calling | Gemini `functionDeclarations` (empty-schema tools omit `parameters`; no JSON mime type with tools); Groq OpenAI-style `tools`/`tool_calls`; orchestrator chat routed by LLM tool choice, with the rule router as fallback |
| Resilience | 429 retry honouring `retry-after` and Gemini `retryDelay`; long waits fail fast to the **free** fallback, then local; daily request cap; `MAX_TOKENS` truncation; one JSON-repair retry |
| Secrets | API key redacted from errors and status (`***`) |
| Grounding | Invalid citation numbers dropped; an uncited LLM answer is rejected in favour of the extractive answer; sources are delimited as `<source>` data |
| Hybrid RAG | Synonym expansion plus n-gram retrieval finds SMS opt-out for "unsubscribe from texts"; optional dense ranking joins RRF; chunk embeddings are cached (only the query is re-embedded) |
| Quota safety | Demo seeding makes **zero** LLM requests; tests and E2E never read `.env` (`MARCOM_DISABLE_DOTENV=1`) |
| Security | Prompt-injection document rejected (422); per-client rate limit (429 on the 4th write with limit 3; reads unaffected); body too large (413) |

**Changed existing assertions (intended behaviour changes, not weakened):**
- Azure tests now set `LLM_PROVIDER=azure_openai`, because paid providers are opt-in. The expected mode label changed from `azure-openai` to `azure_openai:gpt` (provider:model).
- The E2E integrations page now expects 10 cards (8 + Gemini + Groq) and checks that the provider cards show "simulated".

**Not yet verified live:** the Gemini free tier (waiting for your key to be pasted into `.env`), Groq and Gemini embeddings.