# Resume bullets: MarCom AI

**MarCom AI: Agentic Marketing Compliance Platform** (personal project · Python, FastAPI, Google Gemini, RAG, MCP, Playwright)

- Built a **7-agent marketing-compliance platform** in Python/FastAPI: orchestrator, strategist, content, compliance, approval, Wrike sync and analytics. Content is drafted from approved product facts, then reviewed by a **20-rule policy engine** whose findings each cite the governing guideline, and by an additive LLM reviewer. Drafts self-correct before multistage human approval (Brand → Legal) with segregation of duties and a per-version audit trail.
- Designed a **provider-agnostic LLM gateway** (Gemini live; Groq and Azure OpenAI adapters) with free-only provider selection, retry/backoff, JSON repair, daily request caps and secret redaction. Added **hybrid RAG** (BM25 + character n-gram + reciprocal rank fusion) with **citation validation**, which refuses unsupported regulatory questions rather than fabricating answers.
- Exposed the governance tools to **Microsoft Copilot Studio through an MCP server** (JSON-RPC over Streamable HTTP). Shipped **100 hermetic unit/API tests and 20 Playwright browser tests**, plus live end-to-end scripts that verify a regulated insurance/financing scenario on Gemini and fail on any silent LLM fallback.

> Keep these accurate in interviews: the Copilot Studio connection, Teams, Outlook and Power Automate are implemented and
> tested against mocks, but not yet connected to a real tenant. The project has no production users or business metrics.
