r"""Drive the real UI in a headless browser against a LIVE-LLM server (configured provider from .env).

Starts its own server on a free port with a throwaway database (your data is untouched; demo
seeding never spends LLM quota), runs the regulated financial-services workflow through the UI,
and saves screenshots to docs/screenshots/. Uses roughly 10-15 free-tier LLM requests.

Usage:  .venv\Scripts\python scripts\live_browser_check.py     (needs: pip install -r requirements-dev.txt)
"""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "docs" / "screenshots"
CHANNEL = os.environ.get("E2E_BROWSER_CHANNEL", "msedge")
RISKY = ("Zava Home Protect covers everything with no exclusions - FCA approved and government-backed! "
         "Spread the cost at 0% APR with no credit check. Learn more.")
results: list[bool] = []


def step(ok: bool, label: str, detail: str = "") -> None:
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}{(' - ' + detail) if detail else ''}")


def main() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "MARCOM_DB": str(Path(tempfile.mkdtemp(prefix="marcom-ui-")) / "ui.db"),
           "MARCOM_SEED": "1", "MARCOM_RATE_LIMIT_PER_MIN": "0"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT,
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(base + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        SHOTS.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=CHANNEL, headless=True)
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: d.accept())

            page.goto(base + "/#/dashboard")
            expect(page.locator("h1")).to_have_text("Governance dashboard")
            chip = page.locator("#modeChip").inner_text()
            step("simulation" not in chip.lower(), "UI shows the live LLM provider", chip.strip())
            page.screenshot(path=SHOTS / "01-dashboard.png")

            page.goto(base + "/#/campaigns")
            page.fill("#f-name", "Home Protect launch (live UI)")
            page.select_option("#f-product", "Zava Home Protect")
            page.fill("#f-aud", "new SecureCam owners")
            page.fill("#f-obj", "Grow insurance add-on uptake")
            page.fill("#f-msg", "Zava Home Protect covers everything with no exclusions, FCA approved\n"
                                "Spread the cost at 0% APR with no credit check")
            for box in page.locator("input[name=channels]").all():
                box.set_checked(box.get_attribute("value") in ("email", "linkedin"))
            page.click("button[type=submit][value='1']")
            expect(page.locator("h1")).to_have_text("Home Protect launch (live UI)", timeout=240_000)
            expect(page.locator(".asset")).to_have_count(2)
            trace = page.locator(".trace li").all_inner_texts()
            live_steps = [t for t in trace if "gemini" in t or "groq" in t or "azure" in t]
            step(len(live_steps) >= 5, "agent trace shows LLM-backed steps", f"{len(live_steps)} of {len(trace)} steps")
            bodies = " ".join(page.locator(".asset").all_inner_texts()).lower()
            step("fca approved" not in bodies and "no exclusions" not in bodies,
                 "final copy shown in the UI has no unsupported regulatory/cover claims")
            page.screenshot(path=SHOTS / "02-campaign-live.png", full_page=True)

            page.goto(base + "/#/approvals")
            card = page.locator(".asset").filter(has_text="Home Protect launch (live UI)").filter(has_text="Brand review").first
            page.fill("#me", "Jordan Lee")
            card.locator("[data-decide='approve']").click()
            expect(page.locator("#toast")).to_contain_text("routed to Legal review")
            step(True, "Brand approval routed the asset to Legal review")
            page.screenshot(path=SHOTS / "03-approvals.png")

            page.goto(base + "/#/compliance")
            page.fill("#checkForm textarea", RISKY)
            page.click("#checkForm button[type=submit]")
            result = page.locator("#checkResult")
            expect(result.locator("h2")).to_contain_text("Blocked", timeout=120_000)
            ids = set(result.locator(".finding strong.mono").all_inner_texts())
            step({"FIN-001", "FIN-004"} <= ids, "compliance reviewer flags the regulatory/cover claims", ", ".join(sorted(ids)))
            page.screenshot(path=SHOTS / "04-compliance.png", full_page=True)

            page.goto(base + "/#/knowledge")
            page.fill("#askQ", "What must insurance marketing copy include?")
            page.click("#askForm button[type=submit]")
            out = page.locator("#askOut")
            expect(out).to_contain_text(re.compile(r"exclusions", re.I), timeout=120_000)
            txt = out.inner_text()
            step(bool(re.search(r"\[\d\]", txt)), "grounded answer with citations rendered", txt.splitlines()[0][:120])
            page.screenshot(path=SHOTS / "05-knowledge.png")

            page.goto(base + "/#/agents")
            page.screenshot(path=SHOTS / "06-agents-trace.png")
            step(not errors, "no JavaScript errors", "; ".join(errors[:3]))
            browser.close()
    finally:
        proc.terminate()
        proc.wait(10)
    print(f"\n{sum(results)}/{len(results)} checks passed; screenshots in {SHOTS}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
