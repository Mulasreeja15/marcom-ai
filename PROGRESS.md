# MarCom AI — Progress / Checkpoint Log

Resume point for any interrupted session. Update after every milestone.

| # | Milestone | Status |
|---|-----------|--------|
| 1 | Backend: config, SQLite, RAG (BM25), 7 agents, approvals, Wrike mock, MCP, API | ✅ done — 36 tests pass |
| 2 | Frontend SPA (`static/app.js`) + local server running | ✅ done — verified via headless Edge screenshots |
| 3 | Security hardening (API key / headers / input limits / segregation of duties) + tests | ⏳ in progress |
| 4 | README, .env.example, run script, integration setup docs | ⬜ |
| 5 | INTERVIEW_GUIDE.md | ⬜ |

## How to resume
```powershell
cd marcom-ai
.\.venv\Scripts\python -m pytest -q          # verify
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
