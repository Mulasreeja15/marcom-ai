import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Force a hermetic, offline configuration for every test run: never read marcom-ai/.env.
os.environ["MARCOM_DISABLE_DOTENV"] = "1"
for var in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT", "TEAMS_WEBHOOK_URL",
            "GRAPH_TENANT_ID", "POWER_AUTOMATE_APPROVAL_URL", "WRIKE_BASE_URL", "MCP_API_KEY", "MARCOM_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "LLM_FALLBACK"):
    os.environ[var] = ""
os.environ["LLM_PROVIDER"] = "auto"
os.environ["LLM_RPM"] = "0"                 # no client throttle in tests
os.environ["RAG_EMBEDDINGS"] = "off"
os.environ["MARCOM_RATE_LIMIT_PER_MIN"] = "0"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARCOM_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("MARCOM_SEED", "0")
    from app import config, llm
    config.reload_settings()
    llm.reset_state()
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def seeded_client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARCOM_DB", str(tmp_path / "seeded.db"))
    monkeypatch.setenv("MARCOM_SEED", "1")
    from app import config, llm
    config.reload_settings()
    llm.reset_state()
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c
