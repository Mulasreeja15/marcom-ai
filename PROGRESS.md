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

## How to resume
```powershell
cd marcom-ai
.\.venv\Scripts\python -m pytest -q          # verify
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

## Status: MVP complete (2026-12-09)
- 45/45 unit/API tests + 20/20 browser E2E tests pass (see TEST_REPORT.md); fixed a stale-render race found by E2E.
- Everything runs locally in simulation mode; live integrations need credentials in `.env` (see README).

## Next steps (optional)
1. Paste the Gemini key into `.env` (line 16), run `scripts/check_llm.py`, restart the server (see LLM_SETUP.md) → richer copy + AI second-opinion review (needs your Azure subscription).
2. Teams webhook / Graph app registration / Power Automate flow → live notifications and approvals (needs tenant admin consent).
3. Dev tunnel + Copilot Studio MCP connection (needs Microsoft sign-in).
4. Production roadmap: see INTERVIEW_GUIDE.md §6.
