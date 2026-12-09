# MarCom AI — Progress / Checkpoint Log

Resume point for any interrupted session. Update after every milestone.

| # | Milestone | Status |
|---|-----------|--------|
| 1 | Backend: config, SQLite, RAG (BM25), 7 agents, approvals, Wrike mock, MCP, API | ✅ done — 36 tests pass |
| 2 | Frontend SPA (`static/app.js`) + local server running | ✅ done — verified via headless Edge screenshots |
| 3 | Security (API key, CSP/headers, input limits, segregation of duties) + live-path integration tests | ✅ done — 44 tests pass |
| 4 | README, .env.example, run script, integration setup docs | ⏳ in progress |
| 5 | INTERVIEW_GUIDE.md | ⬜ |

## How to resume
```powershell
cd marcom-ai
.\.venv\Scripts\python -m pytest -q          # verify
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
