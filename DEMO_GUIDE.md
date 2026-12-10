# MarCom AI — 2–3 Minute Demo Script

## Before you present (10 minutes ahead)

```powershell
cd marcom-ai
.\.venv\Scripts\python scripts\check_llm.py          # expect 4/4 PASS (live Gemini)
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
1. Open http://127.0.0.1:8000. The sidebar chip should read **LLM: gemini · gemini-3.5-flash-lite**.
2. Optional: click **Reset demo data**. This **deletes the current demo data** and reseeds 5 campaigns, including
   *Home Protect & Pay Monthly* (the regulated scenario). Seeding uses no LLM quota.
3. **Pre-run one live campaign.** A live run takes about 1–3 minutes on the free tier, too long to wait for on stage.
   Go to **Campaigns** and fill in:
   - Name: *Home Protect launch*
   - Product: **Zava Home Protect**
   - Channels: **Email + LinkedIn**
   - Key messages:
     ```
     Zava Home Protect covers everything with no exclusions, FCA approved
     Spread the cost at 0% APR with no credit check
     ```
   Then click **Create & run agents** and leave the result page open in a tab.
4. Keep a second tab on **Compliance reviewer**.

If Gemini is slow or returns 503s, the app still works and labels each fallback step (`policy-engine`,
`local-template`). Say so: it shows the system never hides which engine produced an answer.
LLM wording and scores vary from run to run; check the pre-run page before you quote numbers.

## The script

**0:00 — The problem (15 s)**
> "Banks and insurers publish thousands of marketing assets. One line like *'covers everything'* or *'FCA approved'* is a
> regulatory problem. Generic AI copywriters make it worse. MarCom AI builds compliance into generation itself."

**0:15 — The brief and the agents (45 s).** Open the pre-run campaign page.
- **Strategy card:** written by the Strategist on Gemini. Point at the **risk note**: it flagged the unverified FCA claim instead of repeating it.
- **Asset card:** *First draft scored 0 → 92 now*. Then the stage chips: *AI compliance review: approved → Brand review: pending*.
- **Multi-agent trace:** *review v1 FAIL: FIN-002, FIN-004 → self-correct round 1 → review v2 PASS*. Point at the engine column:
  > "Every step records which engine ran it, Gemini or the deterministic policy engine. Nothing falls back silently."

**1:00 — Human in the loop (35 s).** Go to **Approvals**.
- Enter *Jordan* and approve the Brand stage. The asset routes to **Legal review**, because financial rules fired.
- Approve Legal as *Jordan* as well. Error: **segregation of duties**.
- Approve as *Sam*. The asset is approved, and the decision is recorded with its version.

**1:35 — Compliance reviewer and grounding (40 s).** Switch to the **Compliance reviewer** tab and paste:
`Zava Home Protect covers everything with no exclusions - FCA approved! Spread the cost at 0% APR. Learn more.`
- The result is **Blocked**, with FIN-001, FIN-003, FIN-004 and FIN-002, each citing the *Financial Promotions Standard* section.
- The suggested rewrite **removes** the FCA claim:
  > "It never invents a replacement regulatory statement. That comes from Legal."
- Then open **Knowledge** and ask: *"Which regulator approved Zava Home Protect?"* The answer: *could not find it in the sources*.
  > "It refuses rather than fabricates. Citations are validated against the retrieved sources."

**2:15 — Copilot Studio and engineering (30 s).**
> "The same governance tools are exposed over MCP, so a Copilot Studio agent can call `check_compliance` directly.
> The endpoint passes the MCP call sequence locally. Underneath: a provider-agnostic LLM layer with Gemini live and Groq
> or Azure OpenAI by configuration, hybrid RAG, 99 hermetic tests plus 20 browser tests, and live end-to-end scripts."

**2:45 — Close.**
> "Generation, grounding, policy, human approval and audit trail in one workflow. That's MarCom AI."

## Backup answers
- *Is Copilot Studio connected live?* Not yet. The MCP endpoint is verified locally. Connecting needs a dev tunnel and Microsoft sign-in; the steps are in the README.
- *Are Teams, Outlook and Power Automate live?* They are simulated by default and labelled on the Integrations page. The live code paths are tested against mocked HTTP.
- *Is the financial policy real regulation?* No. It is a fictional, illustrative internal standard.
