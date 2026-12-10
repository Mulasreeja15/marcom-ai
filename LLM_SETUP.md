# LLM providers: zero-cost setup

MarCom AI talks to LLMs through one provider-agnostic interface (`app/llm/`).
**Switching providers is configuration only.** No agent code changes.

| `LLM_PROVIDER` | Cost | Notes |
|---|---|---|
| `auto` (default) | free | First configured **free** provider: Gemini, then Groq. Otherwise local simulation. |
| `gemini` | free tier | Google Gemini API. The free tier applies when the key's Google Cloud project has **no billing account**. |
| `groq` | free plan | OpenAI-compatible API |
| `simulation` | free | Deterministic local engines; no network |
| `azure_openai` | **paid** | Used only when selected explicitly; never chosen by `auto` and refused in `LLM_FALLBACK` |

When a provider fails (quota, outage, bad key), the gateway tries `LLM_FALLBACK`, which may list free providers only. After that, every agent uses its local engine. The app never stops working, and it never escalates to a paid API.

## Gemini (selected model: `gemini-3.5-flash-lite`)

**Why this model:** it is listed with a free tier on the Gemini API pricing page (checked 2026-12-09). It is a fast, low-latency "flash-lite" model, and it supports what MarCom AI needs:
- JSON output (`responseMimeType: application/json`)
- function calling (orchestrator routing)
- long enough context for RAG prompts

`scripts/check_llm.py` confirms the model is available **to your key** before anything else. If it isn't, the checker prints the flash-lite models your key *can* use; set `GEMINI_MODEL` to one of them.

### Where to paste your key

1. Open **`marcom-ai\.env`** in an editor, e.g. `notepad .env`.
2. Find the line (line 16):
   ```
   GEMINI_API_KEY=PASTE_YOUR_GEMINI_API_KEY_HERE
   ```
3. Replace **only** the placeholder text with your key. Use no quotes and no spaces:
   ```
   GEMINI_API_KEY=AIza...your-key...
   ```
4. Save the file. Do **not** paste the key into chat, screenshots, issues or commits.

### How the key is protected

- `.env` is listed in `marcom-ai/.gitignore`; `git status --ignored` shows it as ignored (`!!`).
- The key is sent only in the `x-goog-api-key` HTTP header, never in a URL, so it cannot appear in access logs.
- Every provider error is passed through `redact()` before it reaches logs, the database or the UI.
- The checker prints only `set (N chars)`.
- Tests and the browser suite set `MARCOM_DISABLE_DOTENV=1`, so they never read your key or spend your quota.
- If the key is ever exposed, delete it in Google AI Studio (*API keys*) and create a new one.

### Staying at $0

- Create or keep the key in a Google Cloud project **without a billing account**. If billing is linked, usage becomes paid.
- **Privacy:** Google's pricing page states that free-tier content is *used to improve their products*. Use only non-confidential demo data (the bundled fictional "Zava" brand is fine).
- **Built-in guard-rails** (all configurable in `.env`):
  - `LLM_RPM`: client-side throttle. Default 10 requests/min for Gemini.
  - `LLM_DAILY_REQUEST_LIMIT=200`: per-provider daily cap, persisted in SQLite. After it is reached, agents run locally.
  - `LLM_MAX_OUTPUT_TOKENS=2048`: per-call token limit.
  - `LLM_MAX_RETRIES=2` / `LLM_MAX_RETRY_WAIT=20`: retries on 429/5xx honour `Retry-After`/`retryDelay`, and give up fast when the wait is long.
- Demo seeding and **Reset demo data** always use local engines. They spend no quota.
- **Approximate calls per campaign run:**
  - 1 strategist call
  - per channel: 1 draft call, plus 1 AI-review call per version reviewed (a first review and one per self-correction round), plus up to 2 rewrites

  About 10–15 calls for 3 channels.

## Groq (optional second free provider)

Create a key in the Groq console (free plan), then set `GROQ_API_KEY=` in `.env`. To use Groq only as a backup, set `LLM_FALLBACK=groq`. The default model, `openai/gpt-oss-20b`, is listed as a production model. The free limits shown in Groq's docs are 30 requests/min and 1K requests/day; check your account's limits page.

## Verify

```powershell
cd marcom-ai
.\.venv\Scripts\python scripts\check_llm.py            # ~4 small requests
.\.venv\Scripts\python scripts\check_llm.py --embeddings  # also tests Gemini embeddings (needs RAG_EMBEDDINGS=gemini)
```

The checks are: model availability, structured JSON output, tool calling, and a grounded RAG answer with validated citations.

## Optional: dense retrieval with free Gemini embeddings

Set `RAG_EMBEDDINGS=gemini` to add `gemini-embedding-001` vectors to hybrid retrieval. Chunk vectors are cached in SQLite, so only queries are embedded after the first build. Agents' internal citation lookups always use the local hybrid retriever, which spends no quota.
