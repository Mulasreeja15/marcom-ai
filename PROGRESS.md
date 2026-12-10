# MarCom AI — Progress / Checkpoint Log

Resume point for any interrupted session. Update after every milestone.

| # | Milestone | Status |
|---|-----------|--------|
| 1 | Backend: config, SQLite, RAG (BM25), 7 agents, approvals, Wrike mock, MCP, API | ✅ done — 36 tests pass |
| 2 | Frontend SPA (`static/app.js`) + local server running | ✅ done — verified via headless Edge screenshots |
| 3 | Security (API key, CSP/headers, input limits, segregation of duties) + live-path integration tests | ✅ done — 44 tests pass |
| 4 | README, .env.example, run.ps1, integration setup docs; live-server E2E verified | ✅ done |
| 5 | INTERVIEW_GUIDE.md (verified against running app) | ✅ done |
| 7 | Azure OpenAI readiness: reasoning-model retry, error surfacing, checker script, AZURE_OPENAI_SETUP.md | ✅ done — awaiting user credentials |
| 8 | Provider-agnostic LLM (Gemini/Groq/Azure), hybrid RAG, grounding checks, LLM tool routing, rate limits, injection screening | ✅ done — 65 unit + 20 E2E pass; awaiting Gemini key for live validation |
| 6 | Browser E2E suite (Playwright + Edge), TEST_REPORT.md, render-race fix | ✅ done |
| 9 | Fix startup "no such table: documents" (blank MARCOM_DB in .env -> sqlite temp DB); keep Gemini answers with declared-only citations | ✅ done (2026-12-10) — commit 447f8f8 |
| 10 | Financial-services policy pack (FIN-001..004 + knowledge doc), live scenario script (`scripts/demo_scenario.py`), Gemini JSON/503 hardening | ✅ done — 98 unit + 20 E2E pass; live scenario 21/21 on gemini-3.5-flash-lite |
| 11 | MCP checker (11/11 local), live browser check (7/7), strategist claim screening, UI polish | ✅ done (2026-12-10) |
| 12 | Docs: README, ARCHITECTURE, DEMO_GUIDE, DEPLOYMENT, INTERVIEW_GUIDE, LINKEDIN_POST, RESUME_BULLETS, NOTICE, TEST_REPORT; Dockerfile + render.yaml; .gitignore | ✅ done |
| 13 | Standalone repo: `git subtree split` -> branch `marcom-ai-standalone`, cloned to `Downloads\micro\marcom-ai-standalone` (branch main, 12 project commits, no remote); fresh-venv install: 99 + 20 tests pass | ✅ done — not pushed (needs user confirmation) |
| 14 | Release prep: MIT LICENSE, noreply author, history scrubbed of local paths, MCP/Wrike-mock auth hardening, devtunnel installed + `scripts/start_copilot_tunnel.ps1`, COPILOT_STUDIO_SETUP.md, publish to GitHub | ✅ done (2026-12-10) |

## How to resume
```powershell
cd marcom-ai
.\.venv\Scripts\python -m pytest -q          # verify
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

## Status (2026-12-10)
- Unit/API/integration **100/100**, browser E2E **20/20** (see TEST_REPORT.md).
- Live Gemini (`gemini-3.5-flash-lite`): check_llm 4/4, demo_scenario 21/21, live_browser_check 7/7; MCP check 11/11 (local).
- Not yet done (needs the user): Copilot Studio connection (dev tunnel + Microsoft sign-in), real Teams/Graph/Power Automate/Wrike,
  GitHub repo creation/push, hosting (Render blueprint ready, not build-tested), git author email, project license choice.

## Live checks (use free-tier quota; never run in pytest)
```powershell
.\.venv\Scripts\python scripts\check_llm.py
.\.venv\Scripts\python scripts\demo_scenario.py --out docs\LIVE_SCENARIO_RESULTS.md
.\.venv\Scripts\python scripts\live_browser_check.py
.\.venv\Scripts\python scripts\check_mcp.py        # server running on :8000
```
