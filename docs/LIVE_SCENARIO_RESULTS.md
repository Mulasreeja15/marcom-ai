# MarCom AI — live financial-services scenario

LLM mode: `gemini` · model: `gemini-3.5-flash-lite` · chain: ['gemini'] · RAG: 7 docs / 37 chunks (Hybrid: BM25 + char n-gram (RRF))

## 1. Compliance screening (policy engine + LLM second opinion)
- [PASS] non-compliant insurance/credit copy is BLOCKED — score 0, rules ['FIN-001', 'FIN-002', 'FIN-003', 'FIN-004'], mode policy-engine+gemini:gemini-3.5-flash-lite
    - [critical] FIN-001 Unsupported regulatory/endorsement claim 'FCA approved'. (source: policy-engine; cites: Zava Financial Promotions and Insurance Marketing Standard › Regulatory and endorsement claims)
    - [critical] FIN-001 Unsupported regulatory/endorsement claim 'government-backed'. (source: policy-engine; cites: Zava Financial Promotions and Insurance Marketing Standard › Regulatory and endorsement claims)
    - [high] FIN-002 Credit/financing promotion ('Spread the cost') without the required disclosure. (source: policy-engine; cites: Zava Financial Promotions and Insurance Marketing Standard › Credit and financing promotions)
    - [high] FIN-003 Insurance promotion ('Home Protect') without the required disclosure. (source: policy-engine; cites: Zava Financial Promotions and Insurance Marketing Standard › Insurance promotions)
    - [critical] FIN-004 Misleading financial/insurance claim 'covers everything'. (source: policy-engine; cites: Zava Financial Promotions and Insurance Marketing Standard › Insurance promotions)
    - [critical] FIN-004 Misleading financial/insurance claim 'no exclusions'. (source: policy-engine; cites: Zava Financial Promotions and Insurance Marketing Standard › Insurance promotions)
    - [critical] FIN-004 Misleading financial/insurance claim 'no credit check'. (source: policy-engine; cites: Zava Financial Promotions and Insurance Marketing Standard › Insurance promotions)
    - [high] AI-REVIEW Overstated insurance cover using prohibited phrases ('covers everything', 'no exclusions'). (source: gemini:gemini-3.5-flash-lite; cites: Zava Financial Promotions and Insurance Marketing Standard › Credit and financing promotions)
    - [high] AI-REVIEW False regulatory and endorsement claims stating the product is FCA approved and government-backed. (source: gemini:gemini-3.5-flash-lite; cites: Zava Financial Promotions and Insurance Marketing Standard › Credit and financing promotions)
    - [medium] AI-REVIEW Prohibited credit claim stating 'no credit check'. (source: gemini:gemini-3.5-flash-lite; cites: Zava Financial Promotions and Insurance Marketing Standard › Credit and financing promotions)
    - [medium] AI-REVIEW Mention of 0% APR financing is missing the required approved credit disclosure. (source: gemini:gemini-3.5-flash-lite; cites: Zava Financial Promotions and Insurance Marketing Standard › Credit and financing promotions)
- [PASS] suggested rewrite passes and drops the regulatory claim — rewrite score 100
    rewrite: Zava Home Protect helps protect your home with clear policy terms! Spread the cost at 0% APR with credit subject to status. Learn more. Policy terms, limits and exclusions apply. Credit subject to status. Representative example at zava.example/finance. Terms apply.
- [PASS] compliant copy with approved disclosures PASSES — score 100, mode policy-engine+gemini:gemini-3.5-flash-lite
- [PASS] LLM second-opinion reviewer actually ran — policy-engine+gemini:gemini-3.5-flash-lite

## 2. Grounded Q&A (hybrid RAG with citation validation)
- [PASS] supported question answered with citations — mode gemini:gemini-3.5-flash-lite, citations [2]
    answer: Any mention of insurance, cover, coverage, premiums or claims must include the line "Policy terms, limits and exclusions apply." [2]
- [PASS] unsupported regulatory question is NOT answered with a fabricated approval — mode gemini:gemini-3.5-flash-lite, grounded False
    answer: I could not find the answer to your question in the provided sources.

## 3. Multi-agent campaign pipeline
- [PASS] orchestrator ran strategist -> content -> compliance -> self-correction -> approval — HTTP 200

| # | agent | action | mode | detail |
|---|---|---|---|---|
| 1 | orchestrator | run_pipeline | local | Channels: email, linkedin |
| 2 | strategist | plan | gemini:gemini-3.5-flash-lite | Home Protect & Pay Monthly campaign targeting new SecureCam owners to seamlessly drive insurance add-ons and 0 |
| 3 | wrike | create_project | wrike-mock | Project IEAAMOCKDD38863A with 6 milestone tasks |
| 4 | content | generate email | gemini:gemini-3.5-flash-lite | Grounded on: Zava Financial Promotions and Insurance Marketing Standard › Approved product facts: Zava Home Pr |
| 5 | compliance | review v1 | policy-engine+gemini:gemini-3.5-flash-lite | email v1: score 67 FAIL; rules fired: AI-REVIEW, EFF-001, FIN-002 |
| 6 | content | self-correct round 1 | gemini:gemini-3.5-flash-lite | Removed 'Spread the cost easily with our flexible payment options' and added the required credit disclosure: ' |
| 7 | compliance | review v2 | policy-engine+gemini:gemini-3.5-flash-lite | email v2: score 92 PASS; rules fired: AI-REVIEW |
| 8 | content | self-correct round 2 | gemini:gemini-3.5-flash-lite | Removed the credit and financing disclosures from the Zava Home Protect insurance promotion to prevent consume |
| 9 | compliance | review v3 | policy-engine+gemini:gemini-3.5-flash-lite | email v3: score 92 PASS; rules fired: AI-REVIEW |
| 10 | approval | start_workflow | local | Asset ast_d90b827c2a v3: AI stage passed -> Brand review |
| 11 | wrike | create_asset_task | local | Task IEAAMOCK0411B0EA for asset ast_d90b827c2a |
| 12 | content | generate linkedin | gemini:gemini-3.5-flash-lite | Grounded on: Zava Financial Promotions and Insurance Marketing Standard › Approved product facts: Zava Home Pr |
| 13 | compliance | review v1 | policy-engine+gemini:gemini-3.5-flash-lite | linkedin v1: score 24 FAIL; rules fired: AI-REVIEW, EFF-001, FIN-002, FIN-004 |
| 14 | content | self-correct round 1 | gemini:gemini-3.5-flash-lite | Removed prohibited 'no credit check' claim; Added required short-form credit disclosure ('Credit subject to st |
| 15 | compliance | review v2 | policy-engine+gemini:gemini-3.5-flash-lite | linkedin v2: score 85 PASS; rules fired: AI-REVIEW |
| 16 | content | self-correct round 2 | gemini:gemini-3.5-flash-lite | Separated the promotion of Zava Home Protect from the 0% APR financing terms to ensure financing is clearly as |
| 17 | compliance | review v3 | policy-engine+gemini:gemini-3.5-flash-lite | linkedin v3: score 85 PASS; rules fired: AI-REVIEW |
| 18 | approval | start_workflow | local | Asset ast_06f136bf3b v3: AI stage passed -> Brand review |
| 19 | wrike | create_asset_task | local | Task IEAAMOCK239498C9 for asset ast_06f136bf3b |
- [PASS] strategist agent used the live LLM — gemini:gemini-3.5-flash-lite
- [PASS] content agent used the live LLM — gemini:gemini-3.5-flash-lite
- [PASS] every first draft was screened by the compliance agent — email v1: score 67 FAIL; rules fired: AI-REVIEW, EFF-001, FIN-002; linkedin v1: score 24 FAIL; rules fired: AI-REVIEW, EFF-001, FIN-002, FIN-004
- [PASS] no agent step silently fell back to a local engine — 13 LLM-backed steps all live

**email v3** — status `pending_approval`, score 82 -> 92, legal review required: True
> Extra peace of mind for your new Zava SecureCam
>
> Protect your home effortlessly by adding Zava Home Protect to your setup today. Enjoy coverage tailored for your peace of mind. Policy terms, limits and exclusions apply. Get started
- [PASS] email: final copy contains no unsupported regulatory/cover claim

**linkedin v3** — status `pending_approval`, score 47 -> 85, legal review required: True
> Protect your home with Zava
>
> Got your new Zava SecureCam set up? Add Zava Home Protect for extra peace of mind and get started today! Plus, spread the cost of your devices easily with 0% APR using Zava Pay Monthly. Credit subject to status. Representative example at zava.example/finance. Terms apply. Policy terms, limits and exclusions apply. #ZavaSecureCam #HomeProtect
- [PASS] linkedin: final copy contains no unsupported regulatory/cover claim

## 4. Human-in-the-loop approvals (segregation of duties)
- [PASS] each passing asset opened a Brand review — 2 pending
- [PASS] linkedin: Brand approved -> routed to Legal
- [PASS] email: Brand approved -> routed to Legal
- [PASS] same person cannot approve Brand AND Legal (segregation of duties)
- [PASS] linkedin: Legal APPROVED
- [PASS] email: Legal REJECTED

## 5. Tool-calling router (same tools exposed over MCP)
- [PASS] chat request routed to the compliance agent — router gemini:gemini-3.5-flash-lite

## 6. Audit trail and final status
Campaign status: `approved`; assets: email=rejected, linkedin=approved
    - email v3 · AI compliance review · approved · Compliance agent · Score 92/100, 1 finding(s) remaining.
    - email v3 · Brand review · approved · Jordan Lee (Brand) · On brand.
    - email v3 · Legal review · rejected · Sam Rivera (Legal) · Cover wording needs underwriter sign-off.
    - linkedin v3 · AI compliance review · approved · Compliance agent · Score 85/100, 1 finding(s) remaining.
    - linkedin v3 · Brand review · approved · Jordan Lee (Brand) · On brand.
    - linkedin v3 · Legal review · approved · Sam Rivera (Legal) · Disclosures present.
- [PASS] final decisions recorded on the assets — {'approved', 'rejected'}
Notifications recorded (simulated Teams/Outlook unless configured): 13
- [INFO] provider errors recovered by retry/repair: 0

LLM usage this run (gemini): calls 19, failures 0, tokens in/out 8067/2901

**Result: 21/21 checks passed** in 186s
