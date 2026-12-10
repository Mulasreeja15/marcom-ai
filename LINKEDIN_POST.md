# LinkedIn post (draft)

> Ready to post. Attach 2–3 images from `docs/screenshots/`, for example `02-campaign-live.png`, `04-compliance.png` and `01-dashboard.png`.
> Every statement below is backed by code and tests in the repository. Don't add usage numbers or business results: none exist yet.

---

**What if AI-generated marketing was compliant by design, not checked as an afterthought?**

In banking and insurance, one line like "covers everything" or "FCA approved" can turn a campaign into a regulatory problem. Generic AI copywriters produce fluent text, and confident, unsupported claims along with it.

So I built **MarCom AI**, a multi-agent platform that takes a campaign brief to approved, audit-ready marketing copy:

🔹 **7 cooperating agents**: orchestrator, strategist, content, compliance, approval, Wrike sync and analytics
🔹 **A deterministic policy engine (20 rules)** where every finding cites the guideline it comes from. An LLM second opinion can add risk but never clear it.
🔹 **Self-correction**: the content agent fixes its own copy before any human sees it
🔹 **Human-in-the-loop approvals** (Brand → Legal), with segregation of duties and a full audit trail of versions, findings and decisions
🔹 **Hybrid RAG** (BM25 + n-gram + rank fusion) with citation validation. Asked which regulator approved a product, it answers "not found" instead of making one up.
🔹 **A provider-agnostic LLM layer**: verified live on the Google Gemini free tier, with Groq and Azure OpenAI as configuration options
🔹 **An MCP server** that exposes the governance tools to Microsoft Copilot Studio and other MCP clients

**Engineering I'm proud of:**
✅ 100 hermetic unit/API tests + 20 Playwright browser tests
✅ Live end-to-end scenario scripts that fail loudly if any step silently falls back from the LLM
✅ Every agent step records which engine ran it. Simulated integrations are labelled as simulated.

**What I learned:**
- Grounding is a validation problem, not a prompting problem.
- Free-tier LLMs need retries, JSON repair and visible fallbacks to be demo-reliable.
- The most useful AI guardrail is often a deterministic one.

The brand and the financial policies in the demo are fictional. Teams, Outlook, Power Automate and the Copilot Studio connection are built and tested against mocks, and are next on my list to connect live.

Code, architecture and test report: https://github.com/Mulasreeja15/marcom-ai

#AIEngineering #GenerativeAI #MultiAgentSystems #RAG #LLM #ResponsibleAI #MarTech #FinancialServices #CopilotStudio #MCP #Python #FastAPI
