"""Wrike Sync agent: mirrors campaign work into Wrike (real or mock). Failures are
traced but never block the marketing workflow."""
from __future__ import annotations

from app import db
from app.agents.base import traced
from app.integrations import wrike


async def create_project(campaign: dict, plan: dict) -> str | None:
    with traced("wrike", "create_project", campaign["id"]) as t:
        try:
            folder = await wrike.create_project(
                f"[MarCom] {campaign['name']}", plan.get("summary", ""),
                campaign.get("start_date"), campaign.get("end_date"))
            for m in plan.get("milestones", []):
                await wrike.create_task(folder["id"], m["name"], f"Owner: {m.get('owner', '')}", m.get("due"))
            db.update("campaigns", campaign["id"], {"wrike_folder_id": folder["id"]})
            t.detail = f"Project {folder['id']} with {len(plan.get('milestones', []))} milestone tasks"
            t.mode = "wrike-mock" if "#mock" in folder.get("permalink", "") else "wrike-live"
            return folder["id"]
        except Exception as exc:  # noqa: BLE001 - integration errors must not stop the pipeline
            t.detail, t.mode = f"Wrike unavailable: {exc}", "error"
            return None


async def create_asset_task(campaign: dict, asset: dict, review: dict) -> None:
    folder = db.one("SELECT wrike_folder_id FROM campaigns WHERE id = ?", (campaign["id"],))
    if not folder or not folder["wrike_folder_id"]:
        return
    with traced("wrike", "create_asset_task", campaign["id"]) as t:
        try:
            task = await wrike.create_task(
                folder["wrike_folder_id"], f"Approve {asset['channel']} copy: {asset['title'][:60]}",
                asset["body"][:1500], importance="High" if review.get("requires_legal") else "Normal")
            db.update("assets", asset["id"], {"wrike_task_id": task["id"]})
            await wrike.comment(task["id"], _summary(review))
            t.detail = f"Task {task['id']} for asset {asset['id']}"
        except Exception as exc:  # noqa: BLE001
            t.detail, t.mode = f"Wrike unavailable: {exc}", "error"


async def update_asset(asset_id: str, status: str | None, comment: str) -> None:
    asset = db.one("SELECT * FROM assets WHERE id = ?", (asset_id,))
    if not asset or not asset.get("wrike_task_id"):
        return
    with traced("wrike", "update_task", asset["campaign_id"]) as t:
        try:
            if status:
                await wrike.update_task(asset["wrike_task_id"], status=status)
            await wrike.comment(asset["wrike_task_id"], comment)
            t.detail = f"Task {asset['wrike_task_id']} -> {status or 'comment'}"
        except Exception as exc:  # noqa: BLE001
            t.detail, t.mode = f"Wrike unavailable: {exc}", "error"


def _summary(review: dict) -> str:
    lines = [f"MarCom AI compliance score: {review['score']}/100 ({'PASS' if review['passed'] else 'BLOCKED'})"]
    lines += [f"- [{f['severity']}] {f['rule_id']}: {f['message']}" for f in review["findings"][:8]]
    return "\n".join(lines)
