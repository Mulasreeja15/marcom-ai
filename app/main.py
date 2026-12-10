"""MarCom AI - Agentic Marketing & Brand Governance Platform (FastAPI entry point)."""
from __future__ import annotations

import hmac
import logging
import os
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import config, db, integrations, llm, rag
from app.agents import analytics, approval, compliance, orchestrator
from app.agents.analytics import simulated_performance
from app.agents.base import AGENTS
from app.config import ROOT
from app.mcp_server import router as mcp_router
from app.wrike_mock import wrike_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
Channel = Literal["email", "linkedin", "x", "instagram", "sms", "web_banner", "blog"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    rag.ingest_folder()
    rag.rebuild()
    if os.environ.get("MARCOM_SEED", "1") == "1" and not db.one("SELECT id FROM campaigns LIMIT 1"):
        from app.seed import seed_demo
        await seed_demo()
    yield


app = FastAPI(title="MarCom AI - Agentic Marketing & Brand Governance", version="1.0.0", lifespan=lifespan)
app.mount("/mock/wrike", wrike_app)

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
OPEN_WRITE_PATHS = ("/callback",)  # authenticated by their own shared secret


_hits: dict[str, list[float]] = {}  # client ip -> recent write timestamps (sliding 60 s window)
RATE_LIMITED = ("/api/", "/mcp")


def _rate_limited(request: Request) -> bool:
    limit = config.settings.rate_limit_per_min
    if limit <= 0 or request.method in ("GET", "HEAD", "OPTIONS") or not request.url.path.startswith(RATE_LIMITED):
        return False
    import time
    now, ip = time.monotonic(), (request.client.host if request.client else "unknown")
    recent = [t for t in _hits.get(ip, []) if now - t < 60]
    limited = len(recent) >= limit
    if not limited:
        recent.append(now)
    _hits[ip] = recent
    return limited


@app.middleware("http")
async def security(request: Request, call_next):
    key = config.settings.api_key
    path = request.url.path
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > config.settings.max_body_bytes:
        return JSONResponse({"detail": "Request body too large"}, status_code=413)
    if _rate_limited(request):
        # Protects the free LLM quota (and the server) from bursts and abuse.
        return JSONResponse({"detail": "Too many requests; slow down."}, status_code=429, headers={"Retry-After": "60"})
    if (key and path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS")
            and not path.endswith(OPEN_WRITE_PATHS)
            and not hmac.compare_digest(request.headers.get("x-api-key", ""), key)):
        return JSONResponse({"detail": "Missing or invalid X-API-Key"}, status_code=401)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    if not path.endswith(("/docs", "/redoc")):  # Swagger UI loads assets from a CDN
        response.headers.setdefault("Content-Security-Policy", CSP)
    return response
app.include_router(mcp_router)


# ------------------------------------------------------------------ schemas
class CampaignIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    product: str = "Zava Home Hub"
    audience: str = "homeowners"
    objective: str = "Drive awareness"
    key_messages: list[str] = Field(default=[], max_length=10)
    channels: list[Channel] = Field(min_length=1)
    budget: float = Field(default=10000, ge=0)
    region: str = "North America"
    start_date: str | None = None
    end_date: str | None = None
    owner: str = "Marketing team"


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject", "request_changes"]
    decided_by: str = Field(min_length=1, max_length=80)
    comment: str = Field(default="", max_length=2000)


class CallbackIn(DecisionIn):
    secret: str


class AssetEditIn(BaseModel):
    title: str
    body: str = Field(min_length=1, max_length=10000)
    editor: str = Field(default="Marketer", max_length=80)


class ComplianceIn(BaseModel):
    title: str = Field(default="", max_length=300)
    body: str = Field(min_length=1, max_length=10000)
    channel: Channel = "linkedin"


class DocIn(BaseModel):
    title: str = Field(min_length=1)
    content: str = Field(min_length=20, max_length=200_000)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


def _404(what: str):
    raise HTTPException(404, f"{what} not found")


# ------------------------------------------------------------------ system
@app.get("/api/health")
def health():
    return {"status": "ok", "llm_mode": llm.mode(), "llm": llm.status(), "rag": rag.stats()}


@app.get("/api/integrations")
def integrations_status():
    return integrations.status()


@app.get("/api/agents")
def agents():
    runs = db.query("SELECT r.*, c.name AS campaign FROM agent_runs r LEFT JOIN campaigns c ON c.id = r.campaign_id "
                    "ORDER BY r.created_at DESC, r.rowid DESC LIMIT 100")
    return {"agents": [{"name": k, "role": v} for k, v in AGENTS.items()], "recent_runs": runs}


# ------------------------------------------------------------------ campaigns
@app.get("/api/campaigns")
def list_campaigns():
    rows = db.query("""SELECT c.*, COUNT(a.id) AS asset_count,
                       SUM(CASE WHEN a.status = 'approved' THEN 1 ELSE 0 END) AS approved_count,
                       ROUND(AVG(a.compliance_score), 0) AS avg_score
                       FROM campaigns c LEFT JOIN assets a ON a.campaign_id = c.id
                       GROUP BY c.id ORDER BY c.created_at DESC""")
    return rows


@app.post("/api/campaigns", status_code=201)
def create_campaign(body: CampaignIn):
    cid = db.new_id("cmp")
    data = body.model_dump()
    data["key_messages"] = [m for m in data["key_messages"] if m.strip()]
    db.insert("campaigns", {"id": cid, **data, "status": "draft", "plan": None, "wrike_folder_id": None,
                            "created_at": db.now(), "updated_at": db.now()})
    return db.one("SELECT * FROM campaigns WHERE id = ?", (cid,))


@app.get("/api/campaigns/{cid}")
def get_campaign(cid: str):
    c = db.one("SELECT * FROM campaigns WHERE id = ?", (cid,)) or _404("campaign")
    assets = db.query("SELECT * FROM assets WHERE campaign_id = ? ORDER BY created_at", (cid,))
    for a in assets:
        a["findings"] = db.query("SELECT * FROM findings WHERE asset_id = ? AND asset_version = ?", (a["id"], a["version"]))
        a["history"] = db.query("SELECT asset_version, COUNT(*) AS findings FROM findings WHERE asset_id = ? "
                                "GROUP BY asset_version ORDER BY asset_version", (a["id"],))
        a["approvals"] = db.query("SELECT * FROM approvals WHERE asset_id = ? ORDER BY created_at, stage", (a["id"],))
    runs = db.query("SELECT * FROM agent_runs WHERE campaign_id = ? ORDER BY created_at, rowid", (cid,))
    perf = simulated_performance(c) if c["status"] == "launched" else []
    return {**c, "assets": assets, "agent_runs": runs, "performance": perf}


@app.post("/api/campaigns/{cid}/run")
async def run_campaign(cid: str):
    c = db.one("SELECT * FROM campaigns WHERE id = ?", (cid,)) or _404("campaign")
    if c["status"] != "draft":
        raise HTTPException(409, f"Campaign is already {c['status']}; the pipeline runs once per draft.")
    return await orchestrator.run_campaign(cid)


@app.post("/api/campaigns/{cid}/launch")
async def launch_campaign(cid: str):
    c = db.one("SELECT * FROM campaigns WHERE id = ?", (cid,)) or _404("campaign")
    if c["status"] != "approved":
        raise HTTPException(409, "Only fully approved campaigns can be launched (governance gate).")
    db.update("campaigns", cid, {"status": "launched", "updated_at": db.now()})
    await integrations.notify_teams(f"Campaign launched: {c['name']}", {"Channels": ", ".join(c["channels"])},
                                    "Launched after passing compliance and human approval.")
    return db.one("SELECT * FROM campaigns WHERE id = ?", (cid,))


@app.delete("/api/campaigns/{cid}", status_code=204)
def delete_campaign(cid: str):
    db.one("SELECT id FROM campaigns WHERE id = ?", (cid,)) or _404("campaign")
    ids = [a["id"] for a in db.query("SELECT id FROM assets WHERE campaign_id = ?", (cid,))]
    for aid in ids:
        db.execute("DELETE FROM findings WHERE asset_id = ?", (aid,))
    for table in ("approvals", "assets", "agent_runs"):
        db.execute(f"DELETE FROM {table} WHERE campaign_id = ?", (cid,))
    db.execute("DELETE FROM campaigns WHERE id = ?", (cid,))


@app.put("/api/assets/{aid}")
async def edit_asset(aid: str, body: AssetEditIn):
    a = db.one("SELECT * FROM assets WHERE id = ?", (aid,)) or _404("asset")
    if a["status"] in ("approved", "rejected"):
        raise HTTPException(409, f"Asset is {a['status']}; it can no longer be edited.")
    out = await orchestrator.edit_asset(aid, body.title, body.body, body.editor)
    return {"asset": out["asset"], "review": out["review"]}


# ------------------------------------------------------------------ approvals
@app.get("/api/approvals")
def list_approvals(status: str = "pending"):
    return db.query("""SELECT ap.*, a.channel, a.title, a.body, a.compliance_score, a.version, a.requires_legal,
                       c.name AS campaign FROM approvals ap JOIN assets a ON a.id = ap.asset_id
                       JOIN campaigns c ON c.id = ap.campaign_id WHERE (? = 'all' OR ap.status = ?)
                       ORDER BY ap.created_at DESC""", (status, status))


@app.post("/api/approvals/{apr_id}/decision")
async def decide(apr_id: str, body: DecisionIn):
    try:
        return await approval.decide(apr_id, body.decision, body.decided_by, body.comment)
    except LookupError:
        _404("approval")
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/approvals/{apr_id}/callback")
async def approval_callback(apr_id: str, body: CallbackIn):
    """Called by the Power Automate approval flow with the approver's outcome."""
    if not hmac.compare_digest(body.secret, config.settings.callback_secret):
        raise HTTPException(401, "invalid callback secret")
    return await decide(apr_id, DecisionIn(**body.model_dump(exclude={"secret"})))


# ------------------------------------------------------------------ compliance & knowledge
@app.post("/api/compliance/check")
async def check(body: ComplianceIn):
    review = await compliance.review(body.title, body.body, body.channel)
    title, fixed, applied = compliance.auto_fix(body.title, body.body, body.channel, review["findings"])
    after = compliance.score_findings(compliance.run_rules(title, fixed, body.channel))
    return {**review, "suggested": {"title": title, "body": fixed, "applied": applied, "score": after}}


@app.get("/api/compliance/rules")
def rules():
    return [{"id": r.id, "name": r.name, "category": r.category, "severity": r.severity,
             "requires_legal": r.requires_legal, "auto_fix": r.fix is not None} for r in compliance.RULES]


@app.get("/api/knowledge/documents")
def documents():
    return db.query("SELECT id, title, source, LENGTH(content) AS size, created_at FROM documents ORDER BY created_at")


@app.get("/api/knowledge/documents/{doc_id}")
def document(doc_id: str):
    return db.one("SELECT * FROM documents WHERE id = ?", (doc_id,)) or _404("document")


@app.post("/api/knowledge/documents", status_code=201)
def add_document(body: DocIn):
    try:
        return rag.add_document(body.title, body.content)
    except rag.UnsafeDocumentError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.delete("/api/knowledge/documents/{doc_id}", status_code=204)
def delete_document(doc_id: str):
    db.one("SELECT id FROM documents WHERE id = ?", (doc_id,)) or _404("document")
    rag.delete_document(doc_id)


@app.get("/api/knowledge/search")
async def search(q: str, k: int = 5):
    return {"query": q, "results": await rag.search_hybrid(q, min(max(k, 1), 20)), "stats": rag.stats()}


@app.post("/api/knowledge/ask")
async def ask(body: AskIn):
    return await rag.answer(body.question)


# ------------------------------------------------------------------ analytics, notifications, wrike, chat
@app.get("/api/analytics")
def get_analytics():
    k = analytics.kpis()
    return {**k, "insights": analytics.insights(k)}


@app.get("/api/notifications")
def notifications():
    return db.query("SELECT * FROM notifications ORDER BY created_at DESC, rowid DESC LIMIT 100")


@app.get("/api/wrike/tasks")
async def wrike_tasks():
    try:
        tasks = await integrations.wrike.tasks()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Wrike unavailable: {exc}") from exc
    return {"mode": "live" if config.settings.wrike_live else "mock", "tasks": tasks}


@app.get("/api/wrike/tasks/{task_id}/comments")
async def wrike_comments(task_id: str):
    return await integrations.wrike.comments(task_id)


@app.post("/api/chat")
async def chat(body: ChatIn):
    return await orchestrator.chat(body.message)


@app.post("/api/demo/reset")
async def reset_demo(request: Request):
    if request.client and request.client.host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "demo reset is only allowed from localhost")
    from app.seed import reset_and_seed
    await reset_and_seed()
    return {"status": "reset"}


# ------------------------------------------------------------------ UI
STATIC = ROOT / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")
