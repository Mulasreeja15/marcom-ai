"""MOCK Wrike REST API (v4 subset) - a local simulation, NOT the real Wrike service.

It mirrors the real contract closely enough that switching to production Wrike is
configuration only (WRIKE_BASE_URL=https://www.wrike.com/api/v4 + WRIKE_TOKEN +
WRIKE_PARENT_FOLDER_ID):
  - Bearer-token auth, `{"kind": ..., "data": [...]}` envelopes, Wrike-style errors
  - form-encoded parameters with JSON-encoded complex values (e.g. dates={"due": ...})
  - task statuses Active / Completed / Deferred / Cancelled, importance High / Normal / Low

Served in-process at /mock/wrike/api/v4.
"""
from __future__ import annotations

import hmac
import json
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import config, db

ROOT_FOLDER = "IEAAMOCKROOT"
STATUSES = {"Active", "Completed", "Deferred", "Cancelled"}
IMPORTANCE = {"High", "Normal", "Low"}

wrike_app = FastAPI(title="Mock Wrike API v4 (local simulation)", docs_url="/docs", openapi_url="/openapi.json")


def _id() -> str:
    return "IEAAMOCK" + uuid.uuid4().hex[:8].upper()


def _err(status: int, error: str, desc: str) -> JSONResponse:
    return JSONResponse({"error": error, "errorDescription": desc}, status_code=status)


async def _params(request: Request) -> dict:
    ctype = request.headers.get("content-type", "")
    if "application/json" in ctype:
        data = await request.json()
    else:
        data = dict(await request.form())
    data.update(dict(request.query_params))
    for k in ("dates", "project", "customFields"):  # Wrike sends these as JSON strings
        if isinstance(data.get(k), str):
            try:
                data[k] = json.loads(data[k])
            except json.JSONDecodeError:
                pass
    return data


@wrike_app.middleware("http")
async def auth(request: Request, call_next):
    if request.url.path.endswith(("/docs", "/openapi.json")):
        return await call_next(request)
    header = request.headers.get("authorization", "")
    # The mock accepts only the configured WRIKE_TOKEN, so it stays closed when the port is tunnelled.
    if not header.lower().startswith("bearer ") or not hmac.compare_digest(header[7:].strip(), config.settings.wrike_token):
        return _err(401, "not_authorized", "Authorization required")
    return await call_next(request)


def _task(row: dict) -> dict:
    return {"id": row["id"], "accountId": "IEAAMOCKACCT", "title": row["title"],
            "description": row["description"] or "", "briefDescription": (row["description"] or "")[:120],
            "parentIds": [row["folder_id"]], "status": row["status"], "importance": row["importance"],
            "createdDate": row["created_date"], "updatedDate": row["updated_date"],
            "dates": {"type": "Planned" if row["due_date"] else "Backlog", "due": row["due_date"]},
            "scope": "WsTask", "customStatusId": row["custom_status"],
            "permalink": f"https://www.wrike.com/open.htm?id={row['id']}#mock"}


def _folder(row: dict) -> dict:
    project = json.loads(row["project"]) if row.get("project") else None
    return {"id": row["id"], "title": row["title"], "description": row["description"] or "",
            "childIds": [], "scope": "WsFolder", "project": project, "createdDate": row["created_date"],
            "permalink": f"https://www.wrike.com/open.htm?id={row['id']}#mock"}


@wrike_app.get("/api/v4/folders")
async def list_folders():
    rows = db.query("SELECT * FROM wrike_folders ORDER BY created_date DESC")
    root = {"id": ROOT_FOLDER, "title": "Root", "childIds": [r["id"] for r in rows], "scope": "WsRoot"}
    return {"kind": "folderTree", "data": [root, *(_folder(r) for r in rows)]}


@wrike_app.post("/api/v4/folders/{parent_id}/folders")
async def create_folder(parent_id: str, request: Request):
    p = await _params(request)
    if not p.get("title"):
        return _err(400, "invalid_parameter", "Parameter 'title' is required")
    row = {"id": _id(), "title": p["title"], "description": p.get("description", ""),
           "project": json.dumps(p["project"]) if p.get("project") else None, "created_date": db.now()}
    db.insert("wrike_folders", row)
    return {"kind": "folders", "data": [_folder(row)]}


@wrike_app.get("/api/v4/folders/{folder_id}/tasks")
async def folder_tasks(folder_id: str):
    rows = db.query("SELECT * FROM wrike_tasks WHERE folder_id = ? ORDER BY due_date", (folder_id,))
    return {"kind": "tasks", "data": [_task(r) for r in rows]}


@wrike_app.post("/api/v4/folders/{folder_id}/tasks")
async def create_task(folder_id: str, request: Request):
    p = await _params(request)
    if not p.get("title"):
        return _err(400, "invalid_parameter", "Parameter 'title' is required")
    if folder_id != ROOT_FOLDER and not db.one("SELECT id FROM wrike_folders WHERE id = ?", (folder_id,)):
        return _err(404, "resource_not_found", f"Folder {folder_id} not found")
    status = p.get("status", "Active")
    importance = p.get("importance", "Normal")
    if status not in STATUSES or importance not in IMPORTANCE:
        return _err(400, "invalid_parameter", "Invalid status or importance")
    ts = db.now()
    row = {"id": _id(), "folder_id": folder_id, "title": p["title"], "description": p.get("description", ""),
           "status": status, "importance": importance, "due_date": (p.get("dates") or {}).get("due"),
           "custom_status": None, "created_date": ts, "updated_date": ts}
    db.insert("wrike_tasks", row)
    return {"kind": "tasks", "data": [_task(row)]}


@wrike_app.get("/api/v4/tasks")
async def all_tasks():
    rows = db.query("SELECT * FROM wrike_tasks ORDER BY created_date DESC")
    return {"kind": "tasks", "data": [_task(r) for r in rows]}


@wrike_app.get("/api/v4/tasks/{task_id}")
async def get_task(task_id: str):
    row = db.one("SELECT * FROM wrike_tasks WHERE id = ?", (task_id,))
    if not row:
        return _err(404, "resource_not_found", f"Task {task_id} not found")
    return {"kind": "tasks", "data": [_task(row)]}


@wrike_app.put("/api/v4/tasks/{task_id}")
async def modify_task(task_id: str, request: Request):
    row = db.one("SELECT * FROM wrike_tasks WHERE id = ?", (task_id,))
    if not row:
        return _err(404, "resource_not_found", f"Task {task_id} not found")
    p = await _params(request)
    changes = {}
    if "status" in p:
        if p["status"] not in STATUSES:
            return _err(400, "invalid_parameter", f"Invalid status {p['status']}")
        changes["status"] = p["status"]
    for key in ("title", "description", "importance"):
        if key in p:
            changes[key] = p[key]
    if isinstance(p.get("dates"), dict) and "due" in p["dates"]:
        changes["due_date"] = p["dates"]["due"]
    changes["updated_date"] = db.now()
    db.update("wrike_tasks", task_id, changes)
    return {"kind": "tasks", "data": [_task(db.one("SELECT * FROM wrike_tasks WHERE id = ?", (task_id,)))]}


@wrike_app.post("/api/v4/tasks/{task_id}/comments")
async def add_comment(task_id: str, request: Request):
    if not db.one("SELECT id FROM wrike_tasks WHERE id = ?", (task_id,)):
        return _err(404, "resource_not_found", f"Task {task_id} not found")
    p = await _params(request)
    row = {"id": _id(), "task_id": task_id, "text": p.get("text", ""), "created_date": db.now()}
    db.insert("wrike_comments", row)
    return {"kind": "comments", "data": [{"id": row["id"], "taskId": task_id, "text": row["text"],
                                          "createdDate": row["created_date"], "authorId": "MARCOMAI"}]}


@wrike_app.get("/api/v4/tasks/{task_id}/comments")
async def list_comments(task_id: str):
    rows = db.query("SELECT * FROM wrike_comments WHERE task_id = ? ORDER BY created_date", (task_id,))
    return {"kind": "comments", "data": [{"id": r["id"], "taskId": task_id, "text": r["text"],
                                          "createdDate": r["created_date"]} for r in rows]}
