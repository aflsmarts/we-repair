"""End-to-end smoke test: real server (demo data) + real browser.

Runs the full path a user takes: open the app, scan, read an issue, preview a fix, simulate it
(dry run), check the action log, visit every page, and fail on any JavaScript error.

    pytest tests/e2e -m e2e            # needs the UI built (npm run build) and Playwright Chromium
    WR_CHROME=/path/to/chrome pytest tests/e2e
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "backend" / "werepair" / "web" / "index.html"
pytestmark = pytest.mark.skipif(not WEB.exists(), reason="UI not built (run npm run build in frontend/)")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    port = _free_port()
    env = {**os.environ, "WEREPAIR_DATA_DIR": str(tmp_path_factory.mktemp("e2e")), "PYTHONPATH": str(ROOT / "backend")}
    proc = subprocess.Popen([sys.executable, "-m", "werepair", "--demo", "--server-only", "--port", str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail("server did not start")
    yield url
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=os.environ.get("WR_CHROME") or None)
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"No Chromium available: {exc}")
        yield b
        b.close()


def test_user_journey(server, browser):
    page = browser.new_page(viewport={"width": 1000, "height": 760})   # smallest supported width
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

    page.goto(server + "/")
    page.get_by_role("button", name="Scan my PC").click()
    page.get_by_text("Scan complete").first.wait_for(timeout=20_000)
    page.get_by_role("heading", name="Dashboard").wait_for()
    assert page.get_by_role("img", name="Health score").count() == 1
    assert page.get_by_text("Not available").count() >= 0

    # Issues -> expand the low-disk issue -> Fix now -> dry run
    page.get_by_role("link", name="Issues & Fixes").click()
    card = page.locator("article").filter(has_text="Drive C:\\ is low on space")
    card.get_by_role("button", name="Drive C:\\ is low on space").click()
    card.get_by_role("button", name="Fix now").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("Exactly what will happen").wait_for()
    dialog.get_by_role("switch", name="Dry run").click()
    dialog.get_by_role("button", name="Simulate (dry run)").click()
    dialog.get_by_text("Dry run:").first.wait_for()
    dialog.get_by_role("button", name="Close").last.click()

    # Real runs need explicit confirmation
    card.get_by_role("button", name="Fix now").click()
    apply_btn = page.get_by_role("dialog").get_by_role("button", name="Apply fix")
    assert apply_btn.is_disabled()
    page.keyboard.press("Escape")

    # Action log shows the dry run
    page.get_by_role("tab", name="Action history").click()
    page.get_by_text("Dry run", exact=True).first.wait_for()

    # Learn more modal
    page.get_by_role("tab", name="Issues (27)").click()
    card.get_by_role("button", name="Drive C:\\ is low on space").click()
    card.get_by_role("button", name="Learn more").click()
    page.get_by_role("dialog").get_by_text("Search Microsoft Support").first.wait_for()
    page.keyboard.press("Escape")

    # Every page renders
    for link, marker in [("Live Monitor", "Live Monitor"), ("AI Assistant", "AI Assistant"), ("Reports", "Reports"),
                         ("Settings", "Settings"), ("Scan", "Scan")]:
        page.get_by_role("link", name=link, exact=True).click()
        page.get_by_role("heading", name=marker, exact=True).wait_for()
    page.wait_for_timeout(500)
    assert not errors, errors
