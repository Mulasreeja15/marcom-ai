# Connecting Azure OpenAI (live LLM mode, PAID)

> Zero-budget alternative: use the free Gemini or Groq providers instead (see [LLM_SETUP.md](LLM_SETUP.md)).
> `scripts/check_llm.py` refuses to run checks against a paid provider.

MarCom AI needs **three values** in `marcom-ai/.env`:

| Variable | What it is | Where you find it |
|---|---|---|
| `AZURE_OPENAI_ENDPOINT` | Your resource URL, e.g. `https://my-marcom-aoai.openai.azure.com/` | Azure portal → your resource → **Keys and Endpoint** |
| `AZURE_OPENAI_API_KEY` | KEY 1 (or KEY 2) of the resource | same page |
| `AZURE_OPENAI_DEPLOYMENT` | The **deployment name you choose** (not the model name), e.g. `marcom-chat` | Azure AI Foundry → **Deployments** |

`AZURE_OPENAI_API_VERSION` defaults to `2024-10-21` (GA); leave it unless told otherwise.

> **Cost:** creating the resource is free; you pay per token used by deployments. A demo session with a
> small "mini" model typically costs cents, but check current prices on the Azure OpenAI pricing page
> for your region. Nothing in this repo creates Azure resources for you.

## Steps

1. **Subscription.** Sign in at <https://portal.azure.com> (MFA as required). You need a subscription where you can create resources (Contributor role or higher). New Azure accounts usually include introductory credit.
2. **Create the resource.** In the portal search box type **Azure OpenAI**, then click *Create*.
   - Resource group: new, e.g. `rg-marcom-ai-dev` (makes cleanup a one-click delete)
   - Region: one near you that lists the model you want
   - Name: e.g. `marcom-aoai-<yourinitials>` (this becomes the endpoint host name)
   - Pricing tier: **Standard S0**
   - Network: *All networks* is fine for local development

   Then *Review + create*.
3. **Deploy a model.** Open the resource, then *Go to Azure AI Foundry portal* → **Deployments** → *Deploy model* → *Deploy base model*.
   - Pick a cost-efficient chat model that supports JSON output, e.g. a current **"mini"** model (gpt-4o-mini, gpt-4.1-mini or a newer mini model offered in your region).
   - Deployment name: `marcom-chat`. Deployment type: *Global Standard* (or *Standard*).
   - Under *Customize*, **lower the tokens-per-minute limit** (e.g. 10K TPM). This caps spend and is plenty for the demo.

   Reasoning-model deployments (o-series, GPT-5 family) also work: the app detects that they don't accept a custom temperature and adapts automatically.
4. **Copy the endpoint and key.** In the portal, go to the resource → *Resource Management* → **Keys and Endpoint**. Copy *Endpoint* and *KEY 1*.
5. **Create `.env` yourself.** Please **don't paste the key into chat**. In `marcom-ai/`:
   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```
   Fill in the three `AZURE_OPENAI_*` lines and save. `.env` is git-ignored.
6. **Verify with one small call:**
   ```powershell
   .\.venv\Scripts\python scripts\check_llm.py --allow-paid   # after setting LLM_PROVIDER=azure_openai
   ```
   `SUCCESS` means you're done. On failure it prints the cause:
   - 401: wrong key
   - 404: wrong endpoint or deployment name
   - 429: quota or TPM limit
7. **Opt in explicitly.** Set `LLM_PROVIDER=azure_openai` in `.env`; paid providers are never auto-selected. Then **restart the server**. The sidebar chip shows the active provider and model. The Integrations page shows the last successful call, or the last error if calls fail. If calls fail, agents fall back to local engines, so the app keeps working.

## Cost guard-rails (recommended)

- **Budget alert:** Cost Management → Budgets → *Add*, e.g. $5/month with an alert at 80%.
- Keep a low TPM limit on the deployment.
- When finished, delete the `rg-marcom-ai-dev` resource group (removes all charges).
- **Approximate calls per pipeline run:** 1 strategist call, then per channel 1 draft call plus 1 AI-review call per version reviewed (a first review, plus one for each self-correction round). Each call is around 1–2K tokens.

## What changes when live

| Agent | Local simulation | With Azure OpenAI |
|---|---|---|
| Strategist | heuristic plan | LLM-refined plan (falls back if the JSON is invalid) |
| Content | templates | grounded copy written by the LLM |
| Content revise | deterministic policy fixer | LLM rewrite that also follows the reviewer's free-text feedback |
| Compliance | 16-rule policy engine | same engine **plus** an AI second opinion, which can add findings but never remove them |
| Knowledge Q&A | extractive answer | grounded answer with `[n]` citations |
