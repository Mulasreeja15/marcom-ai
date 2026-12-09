"""Shared agent plumbing: every agent action is traced to `agent_runs` so the UI
can show the full multi-agent conversation for a campaign (observability)."""
from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Iterator

from app import db


class Trace:
    def __init__(self, agent: str, action: str, campaign_id: str | None) -> None:
        self.agent, self.action, self.campaign_id = agent, action, campaign_id
        self.detail = ""
        self.mode = "local"


@contextmanager
def traced(agent: str, action: str, campaign_id: str | None = None) -> Iterator[Trace]:
    t = Trace(agent, action, campaign_id)
    start = time.perf_counter()
    try:
        yield t
    except Exception as exc:  # record failures too, then re-raise
        t.detail = f"FAILED: {exc}"
        raise
    finally:
        db.insert("agent_runs", {
            "id": db.new_id("run"), "campaign_id": campaign_id, "agent": agent, "action": action,
            "detail": t.detail[:2000], "mode": t.mode,
            "duration_ms": int((time.perf_counter() - start) * 1000), "created_at": db.now(),
        })


AGENTS = {
    "orchestrator": "Routes requests and runs the campaign pipeline end to end.",
    "strategist": "Turns a brief into objectives, KPIs, channel mix, budget split and milestones.",
    "content": "Generates channel-specific copy grounded in brand knowledge (RAG); revises on feedback.",
    "compliance": "Reviews copy against brand, legal, channel and inclusivity rules with cited guidance.",
    "approval": "Runs the multistage human-in-the-loop approval workflow and notifications.",
    "wrike": "Syncs campaign work to Wrike: project folder, tasks, statuses and comments.",
    "analytics": "Computes governance and campaign KPIs and writes insights.",
}
