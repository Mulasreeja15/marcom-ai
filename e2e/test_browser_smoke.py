"""Browser end-to-end smoke test (Playwright driving the installed Microsoft Edge).

Hermetic: starts its own uvicorn server on a free port with a temporary database
and forced simulation mode, then clicks through the real UI.
Run:  .venv\\Scripts\\python -m pytest e2e -v
"""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "data" / "test-results"
CHANNEL = os.environ.get("E2E_BROWSER_CHANNEL", "msedge")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    port = _free_port()
    env = {**os.environ, "MARCOM_DB": str(tmp_path_factory.mktemp("e2e") / "e2e.db"), "MARCOM_SEED": "1",
           "AZURE_OPENAI_ENDPOINT": "", "TEAMS_WEBHOOK_URL": "", "GRAPH_TENANT_ID": "",
           "POWER_AUTOMATE_APPROVAL_URL": "", "WRIKE_BASE_URL": "", "MARCOM_API_KEY": "", "MCP_API_KEY": "",
           # never use real LLM keys/quota from .env in browser tests
           "MARCOM_DISABLE_DOTENV": "1",
           "GEMINI_API_KEY": "", "GROQ_API_KEY": "", "LLM_PROVIDER": "simulation", "RAG_EMBEDDINGS": "off",
           "MARCOM_RATE_LIMIT_PER_MIN": "0"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            urllib.request.urlopen(base + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("server did not start")
    yield base
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="module")
def page(server):
    SHOTS.mkdir(parents=True, exist_ok=True)
    with playwright_sync.sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel=CHANNEL, headless=True)
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"browser channel '{CHANNEL}' not available: {exc}")
        pg = browser.new_page(viewport={"width": 1400, "height": 1000})
        pg.errors, pg.bad = [], []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and pg.errors.append(m.text))
        pg.on("response", lambda r: r.status >= 400 and pg.bad.append((r.status, r.url)))
        pg.on("dialog", lambda d: d.accept())
        pg.base = server
        yield pg
        browser.close()


def _expected_only(pg, allowed: set[int]):
    """Fail on any JS error or HTTP error other than the ones a step deliberately provokes."""
    unexpected = [b for b in pg.bad if b[0] not in allowed]
    js = [e for e in pg.errors if not re.search(r"status of (409)", e)]
    assert not unexpected, unexpected
    assert not js, js


def test_01_dashboard_loads(page):
    page.goto(page.base + "/#/dashboard")
    expect(page.locator("h1")).to_have_text("Governance dashboard")
    expect(page.locator(".tile")).to_have_count(6)
    expect(page.locator("svg.chart").first).to_be_visible()
    expect(page.locator("#modeChip")).to_contain_text("local simulation")
    page.screenshot(path=SHOTS / "e2e-01-dashboard.png", full_page=True)
    _expected_only(page, set())


@pytest.mark.parametrize("nav,heading", [
    ("campaigns", "Campaigns"), ("approvals", "Approval queue"), ("compliance", "Compliance reviewer"),
    ("knowledge", "Brand knowledge (RAG)"), ("wrike", "Wrike projects"), ("agents", "Agents & trace"),
    ("integrations", "Integrations")])
def test_02_navigation(page, nav, heading):
    page.click(f"[data-nav='{nav}']")
    expect(page.locator("h1")).to_have_text(heading)
    expect(page.locator(f"[data-nav='{nav}']")).to_have_class(re.compile("active"))
    _expected_only(page, set())


def test_03_create_campaign_runs_agent_pipeline(page):
    page.goto(page.base + "/#/campaigns")
    page.fill("#f-name", "E2E Browser Campaign")
    page.click("button[type=submit][value='1']")
    expect(page.locator("h1")).to_have_text("E2E Browser Campaign", timeout=30000)
    assets = page.locator(".asset")
    expect(assets).to_have_count(3)  # email, linkedin, sms (default checked)
    for i in range(3):
        expect(assets.nth(i).locator(".pill")).to_contain_text("pending approval")
    trace = page.locator(".trace li")
    expect(trace.filter(has_text="self-correct round 1").first).to_be_visible()
    expect(trace.filter(has_text="create_project")).to_have_count(1)
    page.screenshot(path=SHOTS / "e2e-03-campaign.png", full_page=True)
    page.campaign_url = page.url
    _expected_only(page, set())


def _card(page, stage: str, nth: int = 0):
    return page.locator(".asset").filter(has_text="E2E Browser Campaign").filter(has_text=stage).nth(nth)


def test_04_multistage_approval_with_segregation_of_duties(page):
    page.goto(page.base + "/#/approvals")
    page.fill("#me", "Jordan E2E")
    _card(page, "Brand review").locator("[data-decide='approve']").click()
    expect(page.locator("#toast")).to_contain_text("routed to Legal review")
    page.fill("#me", "Jordan E2E")
    _card(page, "Legal review").locator("[data-decide='approve']").click()
    expect(page.locator("#toast")).to_contain_text("Segregation of duties")
    page.fill("#me", "Sam E2E")
    _card(page, "Legal review").locator("[data-decide='approve']").click()
    expect(page.locator("#toast")).to_contain_text("Asset approved")
    page.screenshot(path=SHOTS / "e2e-04-approvals.png", full_page=True)
    _expected_only(page, {409})  # the SoD rejection is a deliberate 409


def test_05_request_changes_creates_new_version(page):
    page.goto(page.base + "/#/approvals")
    card = _card(page, "Brand review")
    card.locator("input[id^='c-']").fill("Lead with the scheduling benefit")
    card.locator("[data-decide='request_changes']").click()
    expect(page.locator("#toast")).to_contain_text(re.compile(r"Revised to v\d+"))
    _expected_only(page, {409})


def test_06_reject(page):
    page.goto(page.base + "/#/approvals")
    _card(page, "Brand review").locator("[data-decide='reject']").click()
    expect(page.locator("#toast")).to_contain_text("Asset rejected")
    page.goto(page.campaign_url)
    expect(page.locator(".asset .pill", has_text="rejected")).to_have_count(1)
    expect(page.locator(".asset .pill", has_text="approved")).to_have_count(1)
    _expected_only(page, {409})


def test_07_human_edit_is_rereviewed(page):
    page.goto(page.campaign_url)
    editable = page.locator(".asset").filter(has=page.locator("details"))
    editable.first.locator("summary").click()
    editable.first.locator("textarea").fill("Guaranteed 100% savings, better than Contoso!")
    editable.first.locator("button[type=submit]").click()
    expect(page.locator("#toast")).to_contain_text("needs revision")
    _expected_only(page, {409})


def test_08_compliance_reviewer(page):
    page.goto(page.base + "/#/compliance")
    page.click("#checkForm button[type=submit]")
    result = page.locator("#checkResult")
    expect(result.locator("h2")).to_contain_text("Blocked")
    expect(result.locator(".finding")).to_have_count(12)  # 12 findings ...
    rule_ids = result.locator(".finding strong.mono").all_inner_texts()
    assert len(set(rule_ids)) == 11 and rule_ids.count("CLM-002") == 2  # ... across 11 distinct rules
    expect(result).to_contain_text("Suggested compliant version (score 100)")
    expect(page.locator("table tbody tr")).to_have_count(20)  # rule catalog: 16 brand/legal + 4 financial-services (FIN-*)
    page.screenshot(path=SHOTS / "e2e-08-compliance.png", full_page=True)
    _expected_only(page, {409})


def test_09_knowledge_ingest_and_ask(page):
    page.goto(page.base + "/#/knowledge")
    page.click("#docForm button[type=submit]")
    expect(page.locator("#toast")).to_contain_text("Indexed 2 chunk(s)")
    expect(page.locator("td", has_text="Holiday Communications Policy")).to_be_visible()
    page.fill("#askQ", "Can we send promotional SMS on 25 December?")
    page.click("#askForm button[type=submit]")
    expect(page.locator("#askOut")).to_contain_text("25 December")
    expect(page.locator("#askOut li").first).to_contain_text("Holiday Communications Policy")
    _expected_only(page, {409})


def test_10_wrike_tasks_and_comments(page):
    page.goto(page.base + "/#/wrike")
    expect(page.locator(".sub")).to_contain_text("MOCK WRIKE API")
    rows = page.locator("[data-comments]")
    assert rows.count() > 10
    expect(page.locator(".pill", has_text="Completed").first).to_be_visible()
    rows.first.click()
    expect(page.locator("tr[id^='cm-']:not([hidden]) td").first).not_to_be_empty()
    _expected_only(page, {409})


def test_11_chat_routes_to_agents(page):
    page.goto(page.base + "/#/dashboard")
    page.click("#chatToggle")
    page.locator("#chatLog [data-q]").nth(1).click()  # compliance check suggestion
    expect(page.locator(".msg.bot .via").last).to_have_text("via compliance agent")
    page.fill("#chatInput", "What are the rules for SMS messages?")
    page.press("#chatInput", "Enter")
    expect(page.locator(".msg.bot .via").last).to_have_text("via knowledge (RAG) agent")
    expect(page.locator(".msg.bot").last).to_contain_text("STOP")
    page.screenshot(path=SHOTS / "e2e-11-chat.png")
    page.click("#chatClose")
    _expected_only(page, {409})


def test_12_integrations_and_notifications(page):
    page.goto(page.base + "/#/integrations")
    expect(page.locator(".grid .card")).to_have_count(10)  # + Google Gemini, Groq provider cards
    for name in ("Google Gemini", "Groq", "Azure OpenAI", "Microsoft Teams", "Outlook via Microsoft Graph",
                 "Power Automate approvals", "Wrike"):
        expect(page.locator(".card", has_text=name).locator(".pill")).to_contain_text("simulated")
    channels = page.locator("table tbody tr td:nth-child(2)").all_inner_texts()
    assert {"teams", "outlook", "power-automate"} <= set(channels)
    _expected_only(page, {409})


def test_13_launch_gate_and_launch(page):
    page.goto(page.base + "/#/campaigns")
    page.locator("tr", has_text="Winter Energy Savings").locator("a").click()
    expect(page.locator("#launchBtn")).to_have_count(0)  # not approved -> no launch
    page.goto(page.base + "/#/campaigns")
    page.locator("tr", has_text="Energy Insights Free Trial").locator("a").click()
    expect(page.locator("h2", has_text="Performance")).to_contain_text("SIMULATED")
    _expected_only(page, {409})


def test_14_theme_toggle_and_reset(page):
    page.goto(page.base + "/#/dashboard")
    page.click("#themeBtn")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.screenshot(path=SHOTS / "e2e-14-dark.png")
    page.click("#resetBtn")  # confirm() auto-accepted
    expect(page.locator("#toast")).to_contain_text("Demo data reset", timeout=30000)
    page.goto(page.base + "/#/campaigns")
    expect(page.locator("td", has_text="E2E Browser Campaign")).to_have_count(0)
    page.click("#themeBtn")
    _expected_only(page, {409})
