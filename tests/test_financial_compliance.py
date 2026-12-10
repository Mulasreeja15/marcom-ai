"""Regulated financial-services scenario (insurance add-on + device financing).

Mocked/offline: runs on the deterministic policy engine with no LLM configured.
Live-LLM verification of the same scenario lives in scripts/demo_scenario.py.
"""
import json

import pytest

from app.agents import compliance

NON_COMPLIANT = ("Zava Home Protect covers everything with no exclusions - FCA approved and government-backed! "
                 "Spread the cost at 0% APR with no credit check. Learn more.")
COMPLIANT = ("Add Zava Home Protect for extra peace of mind. Policy terms, limits and exclusions apply. "
             "Spread the cost of your Zava Home Hub. Credit subject to status. "
             "Representative example at zava.example/finance. Terms apply. Learn more.")


@pytest.fixture(autouse=True)
def _index(client):  # app started on a fresh DB -> knowledge (incl. financial standard) indexed
    yield


def fired(body, channel="linkedin"):
    return [f for f in compliance.run_rules("", body, channel)]


def test_non_compliant_financial_copy_is_blocked_with_cited_findings():
    findings = fired(NON_COMPLIANT)
    assert {f["rule_id"] for f in findings} >= {"FIN-001", "FIN-002", "FIN-003", "FIN-004"}
    fin = [f for f in findings if f["rule_id"].startswith("FIN")]
    assert all("Financial Promotions" in f["citation"] for f in fin)  # evidence-backed: cites the governing standard
    assert all(f["requires_legal"] for f in fin)
    assert compliance.score_findings(findings) < compliance.PASS_SCORE


def test_compliant_financial_copy_passes():
    assert fired(COMPLIANT) == []


@pytest.mark.parametrize("claim", ["FCA approved", "government-backed", "approved by the regulator",
                                   "FDIC insured", "fully regulated", "endorsed by the government"])
def test_unsupported_regulatory_claims_are_flagged(claim):
    assert "FIN-001" in {f["rule_id"] for f in fired(f"Zava Pay Monthly is {claim}. Learn more.")}


def test_fixer_removes_regulatory_claims_without_inventing_new_ones():
    title, body, applied = compliance.auto_fix("", NON_COMPLIANT, "linkedin", fired(NON_COMPLIANT))
    assert fired(body) == []
    assert not any(w in body.lower() for w in ("fca", "regulat", "government", "approved by"))
    assert {"FIN-001", "FIN-002", "FIN-003", "FIN-004"} <= set(applied)


def test_apr_is_a_credit_term_not_an_unsourced_statistic():
    ids = {f["rule_id"] for f in fired("Spread the cost at 0% APR. Learn more.")}
    assert "FIN-002" in ids and "CLM-003" not in ids


def test_no_false_positive_on_privacy_policy_or_plain_cover_words():
    assert fired("Read our privacy policy to learn more about your data.") == []


def test_financial_campaign_pipeline_routes_to_legal_and_audits(client):
    brief = {"name": "Home Protect launch", "product": "Zava Home Protect", "audience": "new SecureCam owners",
             "objective": "Grow insurance add-on uptake", "channels": ["email", "linkedin"], "budget": 5000,
             "key_messages": ["Zava Home Protect covers everything with no exclusions, FCA approved",
                              "Spread the cost at 0% APR with no credit check"]}
    cid = client.post("/api/campaigns", json=brief).json()["id"]
    assert client.post(f"/api/campaigns/{cid}/run").status_code == 200
    c = client.get(f"/api/campaigns/{cid}").json()
    v1_reviews = [r["detail"] for r in c["agent_runs"] if r["agent"] == "compliance" and r["action"] == "review v1"]
    assert len(v1_reviews) == 2 and all("FAIL" in d and "FIN-001" in d and "FIN-004" in d for d in v1_reviews)
    for a in c["assets"]:
        assert a["first_pass_score"] < 70 <= a["compliance_score"]  # first draft blocked, self-corrected
        assert a["status"] == "pending_approval" and a["requires_legal"] == 1
        assert "fca" not in a["body"].lower()                          # self-corrected copy has no regulatory claim
    # Human-in-the-loop: brand approves -> Legal stage; Legal rejects -> asset rejected; audit trail recorded.
    approvals = [ap for ap in client.get("/api/approvals").json() if ap["campaign_id"] == cid]
    first = approvals[0]
    r = client.post(f"/api/approvals/{first['id']}/decision", json={"decision": "approve", "decided_by": "Jordan"})
    assert r.json()["next_stage"] == "Legal review"
    legal = next(ap for ap in client.get("/api/approvals").json()
                 if ap["asset_id"] == first["asset_id"] and ap["stage_name"] == "Legal review")
    r = client.post(f"/api/approvals/{legal['id']}/decision",
                    json={"decision": "reject", "decided_by": "Sam", "comment": "Cover wording needs underwriter sign-off"})
    assert r.json()["asset_status"] == "rejected"
    trail = [x for x in client.get("/api/agents").json()["recent_runs"] if x["campaign_id"] == cid]
    actions = " | ".join(x["action"] for x in trail)
    assert "Legal review: reject" in actions and "Brand review: approve" in actions and "plan" in actions


def test_mcp_check_compliance_flags_financial_copy(client):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "check_compliance", "arguments": {"text": NON_COMPLIANT}}})
    data = json.loads(r.json()["result"]["content"][0]["text"])
    assert data["passed"] is False and data["requires_legal"] is True
    assert {"FIN-001", "FIN-004"} <= {f["rule_id"] for f in data["findings"]}


def test_llm_strategy_plan_restating_unsupported_claim_is_flagged(monkeypatch):
    from app.agents import strategist

    async def fake(*a, **k):
        return {"summary": "Grow uptake with FCA-approved peace of mind.", "objectives": ["Grow uptake"],
                "channel_mix": [], "milestones": [], "risk_notes": []}
    monkeypatch.setattr(strategist.llm, "chat_json", fake)
    import asyncio
    plan = asyncio.run(strategist.plan({"name": "x", "channels": ["email"], "budget": 1}))
    assert any("FIN-001" in n for n in plan["risk_notes"])
