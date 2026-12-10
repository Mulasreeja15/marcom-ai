"""Campaign Strategist agent: brief -> plan (objectives, KPIs, channel mix, budget, milestones)."""
from __future__ import annotations

from datetime import date, timedelta

from app import llm, rag

CHANNEL_WEIGHTS = {"email": 3, "linkedin": 3, "x": 2, "instagram": 3, "sms": 1, "web_banner": 2, "blog": 2}
CHANNEL_KPIS = {
    "email": "Open rate ≥ 35%, CTR ≥ 3%", "linkedin": "Engagement rate ≥ 2.5%",
    "x": "Engagement rate ≥ 1.5%", "instagram": "Reach and saves", "sms": "Click-through ≥ 6%",
    "web_banner": "CTR ≥ 0.4%", "blog": "Time on page ≥ 2 min",
}
PILLARS = {"energy": "Sustainable-minded", "save": "Sustainable-minded", "privacy": "Trustworthy",
           "secure": "Trustworthy", "camera": "Trustworthy", "setup": "Effortless", "easy": "Effortless"}


def _parse(d: str | None, default: date) -> date:
    try:
        return date.fromisoformat(d) if d else default
    except ValueError:
        return default


def _local_plan(c: dict) -> dict:
    channels = c.get("channels") or ["email", "linkedin"]
    budget = float(c.get("budget") or 0)
    total_w = sum(CHANNEL_WEIGHTS.get(ch, 1) for ch in channels)
    mix = [{"channel": ch, "share": round(CHANNEL_WEIGHTS.get(ch, 1) / total_w * 100),
            "budget": round(budget * CHANNEL_WEIGHTS.get(ch, 1) / total_w, 2), "kpi": CHANNEL_KPIS.get(ch, "")}
           for ch in channels]
    start = _parse(c.get("start_date"), date.today() + timedelta(days=28))
    end = _parse(c.get("end_date"), start + timedelta(days=30))
    text = " ".join([c.get("objective") or "", " ".join(c.get("key_messages") or []), c.get("product") or ""]).lower()
    pillar = next((p for k, p in PILLARS.items() if k in text), "Effortless")
    risky = [w for w in ("free", "off", "%", "guarantee", "best", "eco", "green") if w in text]
    milestones = [
        {"name": "Brief and plan approved", "due": (start - timedelta(days=21)).isoformat(), "owner": "Marketing lead"},
        {"name": "Copy drafted (AI) for all channels", "due": (start - timedelta(days=14)).isoformat(), "owner": "Content agent"},
        {"name": "Compliance review and approvals", "due": (start - timedelta(days=7)).isoformat(), "owner": "Brand & Legal"},
        {"name": "Campaign launch", "due": start.isoformat(), "owner": "Channel owners"},
        {"name": "Mid-flight performance review", "due": (start + (end - start) / 2).isoformat(), "owner": "Analytics"},
        {"name": "Wrap-up report", "due": (end + timedelta(days=7)).isoformat(), "owner": "Analytics"},
    ]
    return {
        "summary": f"{c.get('name')}: reach {c.get('audience') or 'target audience'} to {(c.get('objective') or 'drive awareness').lower()}.",
        "brand_pillar": pillar,
        "objectives": [c.get("objective") or "Drive awareness", "Grow qualified traffic to zava.example",
                       "Ship every asset with a compliance score ≥ 70 on first approval"],
        "kpis": [m["kpi"] for m in mix if m["kpi"]],
        "channel_mix": mix,
        "milestones": milestones,
        "risk_notes": ["Brief contains claim/promo language; expect Legal stage in approvals."] if risky else [],
    }


CRITICAL_PLAN_RULES = ("FIN-001", "FIN-004", "CLM-002", "LEG-002")


def _screen(plan: dict) -> dict:
    """LLM plans are shown to users: never let one restate an unsupported claim unflagged."""
    from app.agents import compliance  # late import keeps agent modules decoupled
    text = " ".join([str(plan.get("summary", ""))] + [str(o) for o in plan.get("objectives") or []])
    hits = [f for f in compliance.run_rules("", text, "blog") if f["rule_id"] in CRITICAL_PLAN_RULES]
    if hits:
        notes = list(plan.get("risk_notes") or [])
        notes += [f"Plan text repeats an unsupported claim ({f['rule_id']}: {f['message']}) - it will be blocked in "
                  "copy; do not use it." for f in hits]
        plan["risk_notes"] = notes
    return plan


async def plan(c: dict) -> dict:
    local = _local_plan(c)
    pillars = rag.search("brand pillars effortless trustworthy sustainable", 1)
    result = await llm.chat_json(
        "You are a B2C marketing strategist for the Zava smart-home brand. Improve the draft plan. "
        "Keep channel_mix budgets summing to the total budget and keep the milestones array dates. "
        "Do not repeat or endorse claims from the brief (regulatory approvals, guarantees, statistics): "
        "the brief is unverified input; flag risky claims in risk_notes instead. "
        'Return JSON with keys: summary, brand_pillar, objectives[], kpis[], channel_mix[{channel,share,budget,kpi}], '
        "milestones[{name,due,owner}], risk_notes[].",
        f"Brand pillars: {pillars[0]['text'] if pillars else ''}\nBrief: {c}\nDraft plan: {local}", temperature=0.4)
    if result and isinstance(result.get("channel_mix"), list) and isinstance(result.get("milestones"), list):
        result["mode"] = llm.used()
        return _screen(result)
    local["mode"] = "local-heuristic"
    return local
