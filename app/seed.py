"""Demo data: realistic campaigns run through the real agent pipeline (no
hard-coded results), plus some human decisions, so every screen has content."""
from __future__ import annotations

from datetime import date, timedelta

from app import db, llm, rag
from app.agents import approval, orchestrator

TODAY = date.today()

DEMO = [
    {"name": "Winter Energy Savings", "product": "Zava Thermostat", "audience": "homeowners in colder regions",
     "objective": "Cut heating bills this winter",
     "key_messages": ["Save up to 23% on heating and cooling", "Set it once and let it learn your schedule"],
     "channels": ["email", "linkedin", "sms"], "budget": 25000, "owner": "Priya (Lifecycle Marketing)",
     "_flow": "partial"},
    {"name": "SecureCam Holiday Promo", "product": "Zava SecureCam", "audience": "first-time smart-home buyers",
     "objective": "Drive holiday sales",
     "key_messages": ["The best security camera on the market, 100% unhackable!!",
                      "Hey guys, get 20% off this holiday season - way better than Fabrikam"],
     "channels": ["x", "instagram", "web_banner"], "budget": 40000, "owner": "Marco (Retail Marketing)",
     "_flow": "pending"},
    {"name": "Energy Insights Free Trial", "product": "Zava Energy Insights", "audience": "energy-conscious renters",
     "objective": "Grow trial sign-ups",
     "key_messages": ["See where your energy goes, appliance by appliance", "Start your 30-day free trial today"],
     "channels": ["email", "instagram"], "budget": 18000, "owner": "Aisha (Growth)", "_flow": "launched"},
    {"name": "Home Hub Spring Launch", "product": "Zava Home Hub", "audience": "busy families",
     "objective": "Launch the new Home Hub",
     "key_messages": ["Connect lights, locks and cameras in one app", "Works with Matter and Thread"],
     "channels": ["email", "blog", "linkedin"], "budget": 30000, "owner": "Priya (Lifecycle Marketing)",
     "_flow": "draft"},
    # Regulated financial-services scenario: insurance add-on + device financing (see
    # knowledge/financial-promotions-policy.md). The brief is deliberately non-compliant.
    {"name": "Home Protect & Pay Monthly", "product": "Zava Home Protect", "audience": "new SecureCam owners",
     "objective": "Grow insurance add-on and financing uptake",
     "key_messages": ["Zava Home Protect covers everything with no exclusions, FCA approved",
                      "Spread the cost at 0% APR with no credit check"],
     "channels": ["email", "linkedin"], "budget": 22000, "owner": "Dana (Financial Services Marketing)",
     "_flow": "pending"},
]


async def _approve_all(cid: str, who: dict[int, str]) -> None:
    for _ in range(3):  # brand stage, then legal stage
        for ap in db.query("SELECT * FROM approvals WHERE campaign_id = ? AND status = 'pending'", (cid,)):
            await approval.decide(ap["id"], "approve", who[ap["stage"]], "Looks good.")


async def seed_demo() -> None:
    with llm.local_only():  # deterministic demo data; never spends free-tier LLM quota
        await _seed()


async def _seed() -> None:
    for i, original in enumerate(DEMO):
        spec = dict(original)
        flow = spec.pop("_flow")
        cid = db.new_id("cmp")
        start = TODAY + timedelta(days=21 + i * 14)
        db.insert("campaigns", {"id": cid, **spec, "region": "North America", "start_date": start.isoformat(),
                                "end_date": (start + timedelta(days=30)).isoformat(), "status": "draft",
                                "plan": None, "wrike_folder_id": None, "created_at": db.now(), "updated_at": db.now()})
        if flow == "draft":
            continue
        await orchestrator.run_campaign(cid)
        who = {2: "Jordan Lee (Brand)", 3: "Sam Rivera (Legal)"}
        if flow == "launched":
            await _approve_all(cid, who)
            if db.one("SELECT status FROM campaigns WHERE id = ?", (cid,))["status"] == "approved":
                db.update("campaigns", cid, {"status": "launched", "updated_at": db.now()})
        elif flow == "partial":
            pending = db.query("SELECT * FROM approvals WHERE campaign_id = ? AND status = 'pending' ORDER BY created_at", (cid,))
            if pending:
                await approval.decide(pending[0]["id"], "approve", who[2], "On brand. Over to Legal for the savings claim.")
            if len(pending) > 1:
                await approval.decide(pending[1]["id"], "request_changes", who[2],
                                      "Please lead with the scheduling benefit.")


async def reset_and_seed() -> None:
    for table in ("findings", "approvals", "assets", "agent_runs", "notifications", "campaigns",
                  "wrike_comments", "wrike_tasks", "wrike_folders"):
        db.execute(f"DELETE FROM {table}")
    db.execute("DELETE FROM documents WHERE source LIKE 'knowledge/%'")
    rag.ingest_folder()
    rag.rebuild()
    await seed_demo()
