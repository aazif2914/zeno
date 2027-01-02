"""Drive the actual dashboard and a disposable WPF window, without personal data."""
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlsplit
import uuid

from playwright.sync_api import sync_playwright
from scripts.check_window_button import _FORM
from tests.test_app_conversation import AppTests
from zeno import config
from zeno.dashboard import serve_async


def main():
    case = AppTests("test_catalog_dashboard_and_voice")
    case.setUp()
    try:
        fixture = case.fixture
        server = serve_async(fixture.brain, port=0)
        case.addCleanup(server.server_close)
        case.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        name = "Zeno Check " + uuid.uuid4().hex[:8]
        counter = fixture.path.parent / "desktop-presses.txt"
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        allowed = {"/", "/api/extensions", "/api/chat", "/api/approvals", "/api/approve"}

        def route(req):
            if not req.request.url.startswith(url + "/"):
                return req.abort()
            path = urlsplit(req.request.url).path
            if path in allowed:
                return req.continue_()
            return req.fulfill(json={"id": 0, "turns": []})

        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(30000)
            page.route("**/*", route)
            page.goto(url)
            page.click('button[data-room="extensions"]')
            page.click("#desk-guide summary")
            page.fill("#desk-window", name)
            page.click("#desk-add")
            for index, label in enumerate(("Prepare","Ready","Finish","Completed")):
                page.locator("#desk-steps input").nth(index).fill(label)
            page.click("#desk-plan .os-btn-primary")
            proc = subprocess.Popen([str(ps), "-STA", "-WindowStyle", "Hidden", "-NoProfile",
                                     "-NonInteractive", "-Command", _FORM],
                                    env=dict(os.environ, PSModulePath=str(ps.parent/"Modules"),
                                             ZENO_TEST_TITLE=name, ZENO_COUNTER=str(counter)),
                                    **config.hidden_subprocess_kwargs())
            try:
                for _ in range(150):
                    if counter.exists():
                        break
                    time.sleep(.1)
                assert counter.read_text()==""
                with page.expect_response("**/api/chat") as sent:
                    page.press("#cmd-input", "Enter")
                turn = sent.value.json()
                assert turn["status"]=="waiting_approval", turn["reply"]
                page.click('button.os-nav-btn[data-room="inbox"]')
                row = page.locator(f'#inbox-approvals [data-approval-id="{turn["approval_id"]}"]')
                assert "Ready" in row.inner_text() and "Completed" in row.inner_text()
                assert counter.read_text()==""
                with page.expect_response("**/api/approve") as decision:
                    row.locator(".os-btn-primary").click()
                result = decision.value.json()
                assert result["status"]=="done" and counter.read_text()=="AB", result
                page.click('button[data-room="extensions"]')
                if not page.locator("#desk-guide").evaluate("el=>el.open"):
                    page.click("#desk-guide summary")
                page.click("#desk-refresh")
                page.locator("#desk-results").filter(has_text="Verified 2/2").wait_for()
                fixture.model.assert_not_called()
                print("PASS Chrome form -> Command -> Inbox approval -> two WPF presses -> verified receipt")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=5)
            browser.close()
    finally:
        case.doCleanups()


if __name__ == "__main__":
    main()
