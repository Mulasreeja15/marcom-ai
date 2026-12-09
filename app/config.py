"""Runtime configuration.

Every external integration is OPTIONAL. When its settings are absent the platform
falls back to a clearly-labelled local simulation, so the MVP runs fully offline.
Settings are read from environment variables, or from a `.env` file in the
project root (simple KEY=VALUE lines; no extra dependency needed).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if value[:1] in ('"', "'"):
            value = value[1:].split(value[0], 1)[0]
        else:  # drop inline comments: KEY=   # note
            value = "" if value.startswith("#") else value.split(" #", 1)[0].strip()
        # Real environment variables win over the .env file.
        os.environ.setdefault(key, value)


_load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    db_path: str = field(default_factory=lambda: _env("MARCOM_DB", str(ROOT / "data" / "marcom.db")))
    brand_name: str = field(default_factory=lambda: _env("MARCOM_BRAND", "Zava"))

    # Azure OpenAI (LLM for strategist / content / compliance second opinion)
    aoai_endpoint: str = field(default_factory=lambda: _env("AZURE_OPENAI_ENDPOINT"))
    aoai_key: str = field(default_factory=lambda: _env("AZURE_OPENAI_API_KEY"))
    aoai_deployment: str = field(default_factory=lambda: _env("AZURE_OPENAI_DEPLOYMENT"))
    aoai_api_version: str = field(default_factory=lambda: _env("AZURE_OPENAI_API_VERSION", "2024-10-21"))

    # Microsoft Teams (Incoming Webhook or Power Automate "Workflows" webhook URL)
    teams_webhook_url: str = field(default_factory=lambda: _env("TEAMS_WEBHOOK_URL"))

    # Microsoft Graph (app-only, client credentials) for Outlook approval e-mails
    graph_tenant_id: str = field(default_factory=lambda: _env("GRAPH_TENANT_ID"))
    graph_client_id: str = field(default_factory=lambda: _env("GRAPH_CLIENT_ID"))
    graph_client_secret: str = field(default_factory=lambda: _env("GRAPH_CLIENT_SECRET"))
    graph_sender: str = field(default_factory=lambda: _env("GRAPH_SENDER_UPN"))
    approver_email: str = field(default_factory=lambda: _env("APPROVER_EMAIL"))

    # Power Automate approval flow (HTTP trigger URL) - mirrors the human-in-the-loop lab
    approval_flow_url: str = field(default_factory=lambda: _env("POWER_AUTOMATE_APPROVAL_URL"))
    callback_secret: str = field(default_factory=lambda: _env("APPROVAL_CALLBACK_SECRET", "local-dev-secret"))
    public_base_url: str = field(default_factory=lambda: _env("PUBLIC_BASE_URL", "http://127.0.0.1:8000"))

    # Wrike. Empty base URL => in-process mock Wrike API (same v4 contract).
    wrike_base_url: str = field(default_factory=lambda: _env("WRIKE_BASE_URL"))
    wrike_token: str = field(default_factory=lambda: _env("WRIKE_TOKEN", "mock-wrike-token"))
    wrike_parent_folder: str = field(default_factory=lambda: _env("WRIKE_PARENT_FOLDER_ID", "IEAAMOCKROOT"))

    # Optional API key required for every state-changing /api call (X-API-Key header).
    api_key: str = field(default_factory=lambda: _env("MARCOM_API_KEY"))

    # MCP endpoint for Copilot Studio. Empty => no API key required (local dev).
    mcp_api_key: str = field(default_factory=lambda: _env("MCP_API_KEY"))

    @property
    def aoai_enabled(self) -> bool:
        return bool(self.aoai_endpoint and self.aoai_key and self.aoai_deployment)

    @property
    def teams_enabled(self) -> bool:
        return bool(self.teams_webhook_url)

    @property
    def graph_enabled(self) -> bool:
        return bool(self.graph_tenant_id and self.graph_client_id and self.graph_client_secret
                    and self.graph_sender and self.approver_email)

    @property
    def approval_flow_enabled(self) -> bool:
        return bool(self.approval_flow_url)

    @property
    def wrike_live(self) -> bool:
        return bool(self.wrike_base_url)


settings = Settings()


def reload_settings() -> Settings:
    """Used by tests to re-read the environment."""
    global settings
    settings = Settings()
    return settings
