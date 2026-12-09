"""Analytics agent: governance KPIs (real, from the platform's own data) and
campaign performance (SIMULATED - there is no ad platform connected; numbers are
deterministic pseudo-random values seeded by campaign id and labelled as such)."""
from __future__ import annotations

import hashlib
import random
from collections import Counter
from datetime import datetime

from app import db
from app.agents.compliance import PASS_SCORE

CHANNEL_BASELINES = {  # (impressions per $1k, CTR %, conversion %)
    "email": (9000, 3.2, 4.0), "linkedin": (6000, 0.9, 2.2), "x": (12000, 0.6, 1.1),
    "instagram": (15000, 0.8, 1.5), "sms": (2500, 6.5, 5.0), "web_banner": (20000, 0.35, 1.0),
    "blog": (4000, 2.0, 2.5),
}


def _hours(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600


def simulated_performance(campaign: dict) -> list[dict]:
    rng = random.Random(int(hashlib.sha256(campaign["id"].encode()).hexdigest(), 16) % 2**32)
    plan = campaign.get("plan") or {}
    mix = {m["channel"]: m.get("budget", 0) for m in plan.get("channel_mix", [])} if isinstance(plan, dict) else {}
    rows = []
    for ch in campaign.get("channels") or []:
        imp_k, ctr, conv = CHANNEL_BASELINES.get(ch, (5000, 1.0, 1.0))
        budget = float(mix.get(ch) or 1000)
        impressions = int(imp_k * budget / 1000 * rng.uniform(0.7, 1.3))
        clicks = int(impressions * ctr / 100 * rng.uniform(0.75, 1.3))
        conversions = int(clicks * conv / 100 * rng.uniform(0.7, 1.4))
        rows.append({"channel": ch, "impressions": impressions, "clicks": clicks, "conversions": conversions,
                     "ctr": round(clicks / impressions * 100, 2) if impressions else 0, "spend": round(budget, 2)})
    return rows


def kpis() -> dict:
    campaigns = db.query("SELECT * FROM campaigns")
    assets = db.query("SELECT * FROM assets")
    findings = db.query("SELECT rule_id, severity, category, source FROM findings")
    approvals = db.query("SELECT * FROM approvals")
    runs = db.query("SELECT agent, mode, duration_ms FROM agent_runs")

    scored = [a for a in assets if a["compliance_score"] is not None]
    first = [a for a in assets if a["first_pass_score"] is not None]
    manual = [a for a in approvals if a["stage"] > 1 and a["status"] in ("approved", "rejected", "changes_requested")]
    by_agent: dict[str, dict] = {}
    for r in runs:
        e = by_agent.setdefault(r["agent"], {"agent": r["agent"], "runs": 0, "total_ms": 0})
        e["runs"] += 1
        e["total_ms"] += r["duration_ms"] or 0
    for e in by_agent.values():
        e["avg_ms"] = round(e.pop("total_ms") / e["runs"], 1)

    perf = []
    for c in campaigns:
        if c["status"] == "launched":
            for row in simulated_performance(c):
                perf.append({**row, "campaign": c["name"]})
    rule_counts = Counter(f["rule_id"] for f in findings)

    return {
        "campaigns_total": len(campaigns),
        "campaigns_by_status": dict(Counter(c["status"] for c in campaigns)),
        "assets_total": len(assets),
        "assets_by_status": dict(Counter(a["status"] for a in assets)),
        "avg_compliance_score": round(sum(a["compliance_score"] for a in scored) / len(scored), 1) if scored else None,
        "avg_first_pass_score": round(sum(a["first_pass_score"] for a in first) / len(first), 1) if first else None,
        "first_pass_rate": round(sum(a["first_pass_score"] >= PASS_SCORE for a in first) / len(first) * 100, 1) if first else None,
        "self_corrected_assets": sum(1 for a in assets if a["revisions"] > 0),
        "legal_review_rate": round(sum(a["requires_legal"] for a in assets) / len(assets) * 100, 1) if assets else None,
        "findings_total": len(findings),
        "findings_by_severity": dict(Counter(f["severity"] for f in findings)),
        "findings_by_category": dict(Counter(f["category"] for f in findings)),
        "top_rules": [{"rule_id": r, "count": n} for r, n in rule_counts.most_common(8)],
        "approvals_pending": sum(1 for a in approvals if a["status"] == "pending"),
        "approvals_decided": len(manual),
        "approval_rate": round(sum(a["status"] == "approved" for a in manual) / len(manual) * 100, 1) if manual else None,
        "avg_decision_hours": round(sum(_hours(a["created_at"], a["decided_at"]) for a in manual) / len(manual), 2) if manual else None,
        "agent_activity": sorted(by_agent.values(), key=lambda e: -e["runs"]),
        "llm_modes": dict(Counter(r["mode"] for r in runs)),
        "performance": perf,
        "performance_is_simulated": True,
    }


def insights(k: dict) -> list[str]:
    out = []
    if k["campaigns_total"] == 0:
        return ["No campaigns yet - create one to see governance insights."]
    if k["avg_first_pass_score"] is not None and k["avg_compliance_score"] is not None:
        lift = k["avg_compliance_score"] - k["avg_first_pass_score"]
        out.append(f"Agent self-correction lifted the average compliance score from {k['avg_first_pass_score']} "
                   f"to {k['avg_compliance_score']} (+{lift:.1f} points) before any human review.")
    if k["first_pass_rate"] is not None:
        out.append(f"{k['first_pass_rate']}% of AI drafts passed compliance on the first attempt.")
    if k["top_rules"]:
        top = k["top_rules"][0]
        out.append(f"Most frequent issue: {top['rule_id']} ({top['count']} occurrences) - consider adding it to brief templates.")
    if k["legal_review_rate"] is not None:
        out.append(f"{k['legal_review_rate']}% of assets needed Legal review because of claims, promotions or privacy.")
    if k["approvals_pending"]:
        out.append(f"{k['approvals_pending']} approval(s) are waiting on a human reviewer.")
    if k["performance"]:
        best = max(k["performance"], key=lambda r: r["ctr"])
        out.append(f"(Simulated) best CTR: {best['channel']} in '{best['campaign']}' at {best['ctr']}%.")
    return out
