"""Approval agent: multistage human-in-the-loop workflow.

Stage 1  AI compliance review   (automatic, recorded for the audit trail)
Stage 2  Brand Manager review   (human)
Stage 3  Legal review           (human, only when a claims/legal/privacy rule fired)

Mirrors the "multistage approval with an AI stage" pattern from the
human-in-the-loop lab. Humans decide in the MarCom AI queue or, when configured,
through a Power Automate approval flow that calls back into the API.
"""
from __future__ import annotations

from app import config, db, integrations
from app.agents import wrike_sync
from app.agents.base import traced

STAGES = {1: ("AI compliance review", "Compliance agent"), 2: ("Brand review", "Brand Manager"),
          3: ("Legal review", "Legal")}
DECISIONS = {"approve", "reject", "request_changes"}


def _new(asset: dict, stage: int, status: str = "pending", decided_by: str | None = None,
         comment: str | None = None) -> dict:
    name, role = STAGES[stage]
    row = {"id": db.new_id("apr"), "asset_id": asset["id"], "campaign_id": asset["campaign_id"], "stage": stage,
           "stage_name": name, "approver_role": role, "status": status, "decided_by": decided_by,
           "comment": comment, "asset_version": asset["version"], "created_at": db.now(),
           "decided_at": db.now() if status != "pending" else None}
    db.insert("approvals", row)
    return row


def supersede_open(asset_id: str) -> None:
    db.execute("UPDATE approvals SET status = 'superseded', decided_at = ? WHERE asset_id = ? AND status = 'pending'",
               (db.now(), asset_id))


async def _request_human(asset: dict, stage: int) -> dict:
    approval = _new(asset, stage)
    campaign = db.one("SELECT * FROM campaigns WHERE id = ?", (asset["campaign_id"],))
    url = f"{config.settings.public_base_url}/#/approvals"
    await integrations.start_approval_flow(approval, asset, campaign)
    await integrations.send_mail(
        f"[MarCom AI] {approval['stage_name']} needed: {asset['title']}",
        f"<p>A {asset['channel']} asset for <b>{campaign['name']}</b> is waiting for your {approval['stage_name']}.</p>"
        f"<p>Compliance score: {asset.get('compliance_score')}/100</p><blockquote>{asset['body']}</blockquote>"
        f"<p><a href='{url}'>Open the approval queue</a></p>")
    await integrations.notify_teams(
        f"Approval needed: {approval['stage_name']}",
        {"Campaign": campaign["name"], "Channel": asset["channel"], "Approver": approval["approver_role"],
         "Compliance score": f"{asset.get('compliance_score')}/100"}, asset["body"][:400], url)
    return approval


async def start(asset: dict, review: dict) -> dict:
    """Record the AI stage and open the first human stage."""
    with traced("approval", "start_workflow", asset["campaign_id"]) as t:
        supersede_open(asset["id"])
        _new(asset, 1, "approved", "Compliance agent",
             f"Score {review['score']}/100, {len(review['findings'])} finding(s) remaining.")
        approval = await _request_human(asset, 2)
        db.update("assets", asset["id"], {"status": "pending_approval", "updated_at": db.now()})
        t.detail = f"Asset {asset['id']} v{asset['version']}: AI stage passed -> Brand review"
        return approval


async def decide(approval_id: str, decision: str, decided_by: str, comment: str = "") -> dict:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {sorted(DECISIONS)}")
    approval = db.one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
    if not approval:
        raise LookupError("approval not found")
    if approval["status"] != "pending":
        raise ValueError(f"approval already {approval['status']}")
    asset = db.one("SELECT * FROM assets WHERE id = ?", (approval["asset_id"],))
    if decision == "approve" and db.one(
            "SELECT 1 FROM approvals WHERE asset_id = ? AND asset_version = ? AND stage > 1 AND stage <> ? "
            "AND status = 'approved' AND LOWER(decided_by) = LOWER(?)",
            (asset["id"], approval["asset_version"], approval["stage"], decided_by)):
        raise ValueError("Segregation of duties: the same person cannot approve more than one stage of an asset.")
    status = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}[decision]
    db.update("approvals", approval_id, {"status": status, "decided_by": decided_by, "comment": comment,
                                         "decided_at": db.now()})
    with traced("approval", f"{approval['stage_name']}: {decision}", asset["campaign_id"]) as t:
        t.detail = f"{decided_by} ({approval['approver_role']}) -> {status}. {comment}".strip()
        result = {"approval_id": approval_id, "status": status, "asset_id": asset["id"]}

        if decision == "approve":
            if approval["stage"] == 2 and asset["requires_legal"]:
                nxt = await _request_human(asset, 3)
                result["next_stage"] = nxt["stage_name"]
                await wrike_sync.update_asset(asset["id"], None, f"Brand approved by {decided_by}. Routed to Legal.")
            else:
                db.update("assets", asset["id"], {"status": "approved", "updated_at": db.now()})
                result["asset_status"] = "approved"
                await wrike_sync.update_asset(asset["id"], "Completed",
                                              f"Approved by {decided_by} ({approval['approver_role']}). {comment}")
        elif decision == "reject":
            db.update("assets", asset["id"], {"status": "rejected", "updated_at": db.now()})
            result["asset_status"] = "rejected"
            await wrike_sync.update_asset(asset["id"], "Cancelled", f"Rejected by {decided_by}: {comment}")
        else:
            from app.agents import orchestrator  # late import: orchestrator imports this module
            await wrike_sync.update_asset(asset["id"], None, f"Changes requested by {decided_by}: {comment}")
            revised = await orchestrator.revise_asset(asset["id"], feedback=comment)
            result["asset_status"] = revised["status"]
            result["new_version"] = revised["version"]

    await refresh_campaign(asset["campaign_id"])
    return result


async def refresh_campaign(campaign_id: str) -> str:
    campaign = db.one("SELECT * FROM campaigns WHERE id = ?", (campaign_id,))
    if campaign["status"] in ("draft", "launched"):
        return campaign["status"]
    assets = db.query("SELECT status FROM assets WHERE campaign_id = ?", (campaign_id,))
    live = [a for a in assets if a["status"] != "rejected"]
    new = "approved" if live and all(a["status"] == "approved" for a in live) else "in_review"
    if new != campaign["status"]:
        db.update("campaigns", campaign_id, {"status": new, "updated_at": db.now()})
        if new == "approved":
            await integrations.notify_teams(
                f"Campaign approved: {campaign['name']}",
                {"Assets approved": str(len(live)), "Owner": campaign.get("owner") or "-"},
                "All assets passed compliance and human approval. Ready to launch.",
                f"{config.settings.public_base_url}/#/campaign/{campaign_id}")
    return new
