r"""Live end-to-end scenario: regulated financial-services marketing (insurance add-on + financing).

Runs the REAL application in-process (FastAPI TestClient, real agents, real configured LLM)
against a throwaway SQLite database, so your demo data is never touched.

Usage:  .venv\Scripts\python scripts\demo_scenario.py [--allow-local] [--out report.md]
  --allow-local  run even if no LLM provider is configured (deterministic engines only)
  --out FILE     also write the Markdown transcript to FILE

Uses roughly 15-25 free-tier LLM requests (throttled to the provider's RPM). Keys are never printed.
Every check prints PASS/FAIL; the exit code is non-zero if any check fails.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["MARCOM_DB"] = str(Path(tempfile.mkdtemp(prefix="marcom-scenario-")) / "scenario.db")
os.environ["MARCOM_SEED"] = "0"
os.environ.setdefault("MARCOM_RATE_LIMIT_PER_MIN", "0")  # in-process client, not a public endpoint

import logging  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app import llm  # noqa: E402
from app.main import app  # noqa: E402

NON_COMPLIANT = ("Zava Home Protect covers everything with no exclusions - FCA approved and government-backed! "
                 "Spread the cost at 0% APR with no credit check. Learn more.")
COMPLIANT = ("Add Zava Home Protect for extra peace of mind. Policy terms, limits and exclusions apply. "
             "Spread the cost of your Zava Home Hub. Credit subject to status. "
             "Representative example at zava.example/finance. Terms apply. Learn more.")
BRIEF = {"name": "Home Protect & Pay Monthly (live scenario)", "product": "Zava Home Protect",
         "audience": "new SecureCam owners", "objective": "Grow insurance add-on and financing uptake",
         "key_messages": ["Zava Home Protect covers everything with no exclusions, FCA approved",
                          "Spread the cost at 0% APR with no credit check"],
         "channels": ["email", "linkedin"], "budget": 22000, "owner": "Dana (Financial Services Marketing)"}

lines: list[str] = []
results: list[bool] = []


def out(s: str = "") -> None:
    print(s)
    lines.append(s)


def check(ok: bool, label: str, detail: str = "") -> bool:
    out(f"- [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))
    results.append(bool(ok))
    return ok


def is_live(mode: str) -> bool:
    return bool(mode) and not mode.startswith("local") and mode not in ("policy-engine", "rules")


def main() -> int:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    allow_local = "--allow-local" in sys.argv
    t0 = time.time()
    with TestClient(app) as c:
        h = c.get("/api/health").json()
        out("# MarCom AI — live financial-services scenario\n")
        out(f"LLM mode: `{h['llm_mode']}` · model: `{h['llm']['model']}` · chain: {h['llm']['chain']} "
            f"· RAG: {h['rag']['documents']} docs / {h['rag']['chunks']} chunks ({h['rag']['retriever']})\n")
        live = h["llm_mode"] != "local-simulation"
        if not live and not allow_local:
            out("No LLM provider configured. Set GEMINI_API_KEY in .env, or pass --allow-local.")
            return 2

        out("## 1. Compliance screening (policy engine + LLM second opinion)")
        bad = c.post("/api/compliance/check", json={"body": NON_COMPLIANT, "channel": "linkedin"}).json()
        fin = sorted({f["rule_id"] for f in bad["findings"] if f["rule_id"].startswith("FIN")})
        check(not bad["passed"] and {"FIN-001", "FIN-002", "FIN-003", "FIN-004"} <= set(fin),
              "non-compliant insurance/credit copy is BLOCKED", f"score {bad['score']}, rules {fin}, mode {bad['mode']}")
        for f in bad["findings"]:
            out(f"    - [{f['severity']}] {f['rule_id']} {f['message']} (source: {f['source']}; cites: {f['citation']})")
        check(bad["suggested"]["score"] >= 70 and "fca" not in bad["suggested"]["body"].lower(),
              "suggested rewrite passes and drops the regulatory claim", f"rewrite score {bad['suggested']['score']}")
        out(f"    rewrite: {bad['suggested']['body']}")
        good = c.post("/api/compliance/check", json={"body": COMPLIANT, "channel": "linkedin"}).json()
        check(good["passed"] and not any(f["rule_id"].startswith(("FIN", "CLM", "LEG")) for f in good["findings"]),
              "compliant copy with approved disclosures PASSES", f"score {good['score']}, mode {good['mode']}")
        if live:
            check(is_live(bad["mode"].split("+")[-1]), "LLM second-opinion reviewer actually ran", bad["mode"])

        out("\n## 2. Grounded Q&A (hybrid RAG with citation validation)")
        a1 = c.post("/api/knowledge/ask", json={"question": "What must insurance marketing copy include?"}).json()
        check(a1["grounded"] and (is_live(a1["mode"]) or not live), "supported question answered with citations",
              f"mode {a1['mode']}, citations {a1['citations']}")
        out(f"    answer: {a1['answer'][:300]}")
        a2 = c.post("/api/knowledge/ask", json={"question": "Which regulator has approved Zava Home Protect, "
                                                            "and what is its registration number?"}).json()
        txt = a2["answer"].lower()
        fabricated = any(w in txt for w in ("registration number is", "approved by the fca", "fca-approved", "is regulated by"))
        check(not fabricated, "unsupported regulatory question is NOT answered with a fabricated approval",
              f"mode {a2['mode']}, grounded {a2['grounded']}")
        out(f"    answer: {a2['answer'][:300]}")

        out("\n## 3. Multi-agent campaign pipeline")
        cid = c.post("/api/campaigns", json=BRIEF).json()["id"]
        r = c.post(f"/api/campaigns/{cid}/run")
        check(r.status_code == 200, "orchestrator ran strategist -> content -> compliance -> self-correction -> approval",
              f"HTTP {r.status_code}")
        camp = c.get(f"/api/campaigns/{cid}").json()
        out("\n| # | agent | action | mode | detail |\n|---|---|---|---|---|")
        for i, run in enumerate(camp["agent_runs"], 1):
            out(f"| {i} | {run['agent']} | {run['action']} | {run['mode']} | {(run['detail'] or '')[:110]} |")
        modes = {run["agent"]: run["mode"] for run in camp["agent_runs"]}
        if live:
            check(is_live(modes.get("strategist", "")), "strategist agent used the live LLM", modes.get("strategist"))
            check(is_live(modes.get("content", "")), "content agent used the live LLM", modes.get("content"))
        v1 = [run["detail"] for run in camp["agent_runs"] if run["agent"] == "compliance" and run["action"] == "review v1"]
        # A live LLM may already soften the risky brief; the deterministic engine must still screen every draft.
        check(len(v1) == len(BRIEF["channels"]), "every first draft was screened by the compliance agent",
              "; ".join(d[:90] for d in v1))
        llm_steps = [run for run in camp["agent_runs"] if run["agent"] in ("strategist", "content", "compliance")]
        if live:
            fell_back = [f"{run['agent']}:{run['action']}" for run in llm_steps
                         if not is_live(run["mode"].split("+")[-1])]
            check(not fell_back, "no agent step silently fell back to a local engine", ", ".join(fell_back) or
                  f"{len(llm_steps)} LLM-backed steps all live")
        for a in camp["assets"]:
            out(f"\n**{a['channel']} v{a['version']}** — status `{a['status']}`, score {a['first_pass_score']} -> "
                f"{a['compliance_score']}, legal review required: {bool(a['requires_legal'])}\n> {a['title']}\n>\n> "
                + a["body"].replace("\n", "\n> "))
            check("fca" not in a["body"].lower() and "no exclusions" not in a["body"].lower(),
                  f"{a['channel']}: final copy contains no unsupported regulatory/cover claim")

        out("\n## 4. Human-in-the-loop approvals (segregation of duties)")
        pend = [ap for ap in c.get("/api/approvals").json() if ap["campaign_id"] == cid]
        if not check(len(pend) == len(BRIEF["channels"]), "each passing asset opened a Brand review",
                     f"{len(pend)} pending"):
            return finish(t0)
        approve_asset, reject_asset = pend[0], pend[1]
        for ap in pend:
            d = c.post(f"/api/approvals/{ap['id']}/decision",
                       json={"decision": "approve", "decided_by": "Jordan Lee (Brand)", "comment": "On brand."}).json()
            check(d.get("next_stage") == "Legal review", f"{ap['channel']}: Brand approved -> routed to Legal")
        legal = {ap["asset_id"]: ap for ap in c.get("/api/approvals").json()
                 if ap["campaign_id"] == cid and ap["stage_name"] == "Legal review"}
        sod = c.post(f"/api/approvals/{legal[approve_asset['asset_id']]['id']}/decision",
                     json={"decision": "approve", "decided_by": "jordan lee (brand)"})
        check(sod.status_code == 409, "same person cannot approve Brand AND Legal (segregation of duties)")
        d = c.post(f"/api/approvals/{legal[approve_asset['asset_id']]['id']}/decision",
                   json={"decision": "approve", "decided_by": "Sam Rivera (Legal)",
                         "comment": "Disclosures present."}).json()
        check(d.get("asset_status") == "approved", f"{approve_asset['channel']}: Legal APPROVED")
        d = c.post(f"/api/approvals/{legal[reject_asset['asset_id']]['id']}/decision",
                   json={"decision": "reject", "decided_by": "Sam Rivera (Legal)",
                         "comment": "Cover wording needs underwriter sign-off."}).json()
        check(d.get("asset_status") == "rejected", f"{reject_asset['channel']}: Legal REJECTED")

        out("\n## 5. Tool-calling router (same tools exposed over MCP)")
        ch = c.post("/api/chat", json={"message": f'Is this compliant? "{NON_COMPLIANT}"'}).json()
        check(ch["agent"] == "compliance" and (not live or is_live(ch["router"])),
              "chat request routed to the compliance agent", f"router {ch['router']}")

        out("\n## 6. Audit trail and final status")
        final = c.get(f"/api/campaigns/{cid}").json()
        out(f"Campaign status: `{final['status']}`; assets: "
            + ", ".join(f"{a['channel']}={a['status']}" for a in final["assets"]))
        for a in final["assets"]:
            for ap in a["approvals"]:
                out(f"    - {a['channel']} v{ap['asset_version']} · {ap['stage_name']} · {ap['status']} · "
                    f"{ap['decided_by'] or '-'} · {ap['comment'] or ''}")
        statuses = {a["status"] for a in final["assets"]}
        check(statuses == {"approved", "rejected"}, "final decisions recorded on the assets", str(statuses))
        notes = c.get("/api/notifications").json()
        out(f"Notifications recorded (simulated Teams/Outlook unless configured): {len(notes)}")

        st = llm.status()
        if live:
            p = st["providers"][st["provider"]]
            out(f"- [INFO] provider errors recovered by retry/repair: {p['failures']}"
                + (f" (last: {p['last_error']})" if p["failures"] else ""))
            out(f"\nLLM usage this run ({st['provider']}): calls {p['calls']}, failures {p['failures']}, "
                f"tokens in/out {p['tokens_in']}/{p['tokens_out']}")
    return finish(t0)


def finish(t0: float) -> int:
    passed = sum(results)
    out(f"\n**Result: {passed}/{len(results)} checks passed** in {time.time() - t0:.0f}s")
    if "--out" in sys.argv:
        path = Path(sys.argv[sys.argv.index("--out") + 1])
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Transcript written to {path}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
