"""Local dashboard rehearsal. Run python -m scripts.check_operator_ui from the source root.
Requires Playwright and Chrome. Uses a disposable profile and a synthetic mailbox.
"""

import json
from playwright.sync_api import sync_playwright
from tests.test_app_conversation import AppTests
from zeno.app_conversation import NAMES, examples
from zeno.dashboard import serve_async
from urllib.parse import urlsplit


def main():
    case = AppTests("test_catalog_dashboard_and_voice")
    case.setUp()
    t = case.fixture
    from zeno import ears, workstation
    from unittest.mock import patch
    for key in ("REMINDERS_FILE", "CALENDAR_FILE"):
        case.enterContext(patch.object(workstation, key, t.path.parent / (key + ".json")))
    case.enterContext(patch.object(ears, "warm_recognizer"))
    t.client.response.side_effect = lambda name: (name, [b"13" if name == "UIDNEXT" else b"1"])
    srv = serve_async(t.brain, port=0)
    url = f"http://127.0.0.1:{srv.server_port}"

    def route(r):
        path = urlsplit(r.request.url).path
        if not r.request.url.startswith(url + "/"):
            return r.abort()
        if path in ("/", "/api/chat", "/api/mic/status", "/api/mic/set", "/api/mail-watch", "/api/app-watch",
                    "/api/ops-risks", "/api/procedures", "/api/auto-policy", "/api/diagnostics", "/api/services/status",
                    "/api/extensions", "/api/services/setup", "/api/approvals", "/api/approve", "/api/deny"):
            return r.continue_()
        if path == "/api/threads/active":
            return r.fulfill(json={"id": 0})
        if path == "/api/conversation":
            return r.fulfill(json={"turns": [{"text": "old", "reply": "reply"}]})
        return r.fulfill(json={})

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True,
                                         args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream"])
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(20000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/*", route)
            page.goto(url)
            page.click('button[data-room="extensions"]')
            page.wait_for_selector("#ext-list #ext-disk")
            assert page.locator("#ext-list article").count()==9
            with page.expect_response("**/api/diagnostics") as diag_open:
                page.click("#diagnostics-card summary")
            assert diag_open.value.status == 200
            page.wait_for_selector("#diagnostics-grid .watch-item")
            page.wait_for_function("document.getElementById('diagnostics-output').textContent.trim()==='' && !document.getElementById('diagnostics-refresh').hasAttribute('aria-busy')")
            with page.expect_response("**/api/diagnostics") as diag_ref:
                page.click("#diagnostics-refresh")
            assert diag_ref.value.status == 200
            page.wait_for_function("document.getElementById('diagnostics-output').textContent.trim()==='' && !document.getElementById('diagnostics-refresh').hasAttribute('aria-busy')")
            page.locator("#diagnostics-grid").filter(has_text="PC Memory").wait_for()
            page.click("#diagnostics-card summary")
            page.click("#setup-checks summary")
            page.wait_for_selector(".setup-check-row")
            assert "Gmail" in page.inner_text("#setup-check-list")
            page.click("#setup-check-refresh")
            page.wait_for_selector(".setup-check-row")
            page.click("#setup-checks summary")
            page.click("#daily-guide summary")
            page.check('#daily-options input[value="mail.priority"]')
            page.check("#daily-alerts")
            page.click("#daily-save")
            page.locator("#daily-output").filter(has_text="Connect the owner phone").wait_for()
            page.uncheck("#daily-alerts")
            page.fill("#daily-time", "09:13")
            page.click("#daily-save")
            page.locator("#daily-state").filter(has_text="09:13").wait_for()
            page.click("#daily-run")
            page.locator("#daily-output").filter(has_text="Priority mail").wait_for()
            assert not page.is_checked("#daily-alerts")
            page.click("#daily-stop")
            page.locator("#daily-state").filter(has_text="Off").wait_for()
            page.click("#daily-guide summary")
            page.click("#desk-guide summary")
            page.click("#desk-refresh")
            page.locator("#desk-results").filter(has_text="No desktop tasks").wait_for()
            page.fill("#desk-window","Demo")
            page.click("#desk-add")
            for index, label in enumerate(("Prepare","Ready","Finish","Completed")):
                page.locator("#desk-steps input").nth(index).fill(label)
            page.set_viewport_size({"width":390,"height":800})
            assert page.locator("#desk-plan").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            page.set_viewport_size({"width":1366,"height":768})
            page.click("#desk-plan .os-btn-primary")
            assert page.input_value("#cmd-input")=="In Demo, press Prepare and verify Ready, then press Finish and verify Completed"
            page.fill("#cmd-input","")
            print("Desktop draft, receipts, narrow layout and daily brief checks passed")
            for mode, target, expected in (("phone", "", "On my phone, open Help and verify Help center"),
                                           ("browser", "https://example.org", "On https://example.org, open Help and verify Help center")):
                page.click('button[data-room="extensions"]')
                page.select_option("#desk-surface", mode)
                if target:
                    page.fill("#desk-window", target)
                for i, value in enumerate(("Help","Help center")):
                    page.locator("#desk-steps input").nth(i).fill(value)
                page.click("#desk-plan .os-btn-primary")
                assert page.input_value("#cmd-input")==expected
                page.fill("#cmd-input", "")
            print("Browser and Android command drafts passed")
            page.click('button[data-room="extensions"]')
            page.select_option("#ext-language","ml")
            assert "ഓർമ്മ" in page.locator('button[data-room="memory"]').inner_text()
            page.select_option("#ext-language","ta")
            assert "நினைவகம்" in page.locator('button[data-room="memory"]').inner_text()
            page.get_by_text("சேமிப்பக வரைபடம்",exact=True).first.wait_for()
            page.click("#ta-try")
            assert page.input_value("#cmd-input")=="வணக்கம்"
            page.press("#cmd-input","Enter")
            page.wait_for_function("document.body.textContent.includes('எப்படி இருக்கிறீர்கள்')")
            page.click('button[data-room="extensions"]')
            page.select_option("#ext-language","en")
            page.click("#routine-store summary")
            card=page.locator("#routine-cards article").filter(has_text="personal checklist")
            card.get_by_text("Install",exact=True).click()
            card.get_by_text("Remove",exact=True).click()
            card.get_by_text("Install",exact=True).wait_for()
            page.fill("#routine-json",'{"name":"example morning","reads":["local.reminders"]}')
            page.click("#routine-preview")
            page.wait_for_selector("#routine-import")
            page.fill("#routine-json",'{"name":"example morning","reads":["shell"]}')
            assert page.locator("#routine-import").is_hidden()
            page.click("#routine-store summary")
            print("Tamil dashboard, greeting and routine review passed")
            page.click("#ext-disk .card-head button")
            page.wait_for_selector("#ext-disk select")
            sample=t.path.parent/"Downloads"
            sample.mkdir(exist_ok=True)
            (sample/"fixture.txt").write_text("data")
            with patch("pathlib.Path.home",return_value=t.path.parent):
                page.click("#ext-disk .ext-controls button")
                page.wait_for_selector("#ext-disk progress")
                assert "4 bytes" in page.locator("#ext-disk output").inner_text()
            page.click("#ext-face .card-head button")
            page.locator("#ext-face").get_by_text("Start preview",exact=True).click()
            page.wait_for_function("document.querySelector('#ext-face video').videoWidth>0")
            page.evaluate("window.track = document.querySelector('#ext-face video').srcObject.getTracks()[0]")
            page.click('button[data-room="command"]')
            assert page.evaluate("window.track.readyState")== "ended"
            print("Extensions, navigation, storage map and fake camera release passed")

            def ask(line):
                page.fill("#cmd-input", line)
                page.press("#cmd-input", "Enter")

            page.wait_for_selector('#cmd-mic-power[aria-pressed="true"]', state="attached")
            page.keyboard.press("F4")
            page.wait_for_selector('#cmd-mic-power[aria-pressed="false"]', state="attached")
            assert not ears.mic_enabled()
            with patch("zeno.ecommerce.woo_request",side_effect=TimeoutError("simulated offline store")):
                ask("Check my inbox and show processing orders")
                page.wait_for_selector("#cmd-retry-checks")
                assert "Check my inbox" in page.inner_text("#cmd-private-text")
                assert "simulated offline store" not in page.inner_text("#cmd-private-text")
            page.click("#cmd-retry-checks")
            page.wait_for_function("document.querySelector('#cmd-private-text').textContent.includes('#17')")
            assert "Check my inbox" not in page.inner_text("#cmd-private-text")
            assert page.locator("#cmd-retry-checks").is_hidden()
            page.click("#cmd-dismiss")
            print("Multi-app partial result and targeted retry passed")
            ask("Is there anything important waiting in my email?")
            page.wait_for_function("document.querySelector('#cmd-private-text').textContent.includes('subject lines')")
            page.keyboard.press("F4")
            page.wait_for_selector('#cmd-mic-power[aria-pressed="true"]', state="attached")
            assert ears.mic_enabled()
            print("F4 mute, typed priority mail and unmute passed")
            page.click("#cmd-dismiss")
            ask("check my inbox")
            page.wait_for_function(
                "document.querySelector('#cmd-private-text').textContent.includes('Order 12')"
            )
            assert page.is_visible("#cmd-private")
            page.click("#cmd-trace summary")
            assert "mail.list / 2" in page.inner_text("#cmd-trace-info")
            assert "Order" not in page.inner_text("#cmd-trace-info")
            with page.expect_download() as download:
                page.click("#trace-download")
            diagnostic = json.loads(download.value.path().read_text(encoding="utf-8"))
            assert diagnostic["operation"] == "mail.list"
            assert set(diagnostic) == {"operation","status","last_success","ms","attempts","tools"}
            assert "Order" not in str(diagnostic) and "check my inbox" not in str(diagnostic)
            t.ids = b"12 13"
            ask("read the second one")
            page.wait_for_function(
                "document.querySelector('#cmd-private-text').textContent.includes('Private contents 11')"
            )
            page.click("#cmd-dismiss")
            assert not page.text_content("#cmd-private-text")
            assert not t.memory.recent_turns()
            with page.expect_file_chooser() as chooser:
                page.click("#cmd-compare")
            chooser.value.set_files([
                {"name": "before.txt", "mimeType": "text/plain", "buffer": b"Ship Friday"},
                {"name": "after.txt", "mimeType": "text/plain", "buffer": b"Ship Monday"},
            ])
            page.wait_for_function("document.querySelector('#cmd-private-text').textContent.includes('Ship Monday')")
            assert "Ship Friday" in page.inner_text("#cmd-private-text")
            assert not t.memory.recent_turns()
            page.click("#cmd-dismiss")
            page.click('button.os-nav-btn[data-room="inbox"]')
            for paused, label in [(True, "Resume"), (False, "Pause")]:
                page.click("#watch-freeze")
                page.click("dialog.confirm-change .os-btn-danger")
                page.wait_for_function("label => document.querySelector('#watch-freeze').textContent.startsWith(label)", arg=label)
                assert t.memory.automation_paused() == paused
            page.click("#mail-toggle")
            page.wait_for_function("document.getElementById('mail-state').textContent==='Enabled'")
            page.click("#mail-nights")
            page.wait_for_selector('#mail-nights[aria-pressed="true"]')
            page.click("#mail-nights")
            page.wait_for_selector('#mail-nights[aria-pressed="false"]')
            from zeno.mail_watch import update

            revision, state = t.memory.mail_watch()
            t.memory.save_mail_watch(revision, dict(state, next=0))
            assert update(t.memory, "poll")["pending"] == 1
            page.click("#inbox-refresh")
            page.wait_for_selector("#mail-ack:visible")
            page.click("#mail-ack")
            page.wait_for_selector("#mail-ack", state="hidden")
            page.click("#mail-toggle")
            page.wait_for_function("document.getElementById('mail-state').textContent==='Off'")
            print("Enable, poll, badge, acknowledge, pause passed")
            assert page.is_disabled("#watch-enable")
            for key in ("mail", "orders", "stock"):
                page.check(f'#watch-sources input[value="{key}"]')
            page.check("#watch-agents")
            page.click("#watch-enable")
            page.wait_for_selector("#watch-check:visible")
            assert not page.is_visible("#watch-badge")
            t.ids = b"12 13 14"
            original = case.response
            case.response = lambda url: [{"id": 99}] if url.path.endswith("/orders") else original(url)
            page.click("#watch-check")
            page.wait_for_selector("#watch-ack:visible")
            assert page.inner_text("#watch-badge") == "2"
            assert page.locator(".watch-review").count() == 2
            assert "Check fulfillment against stock" in page.inner_text("#watch-reviews")
            page.locator('#watch-reviews button[data-operation="task"]').first.click()
            page.wait_for_selector('#inbox-approvals [data-approval-id]')
            assert "Create Inbox task" in page.inner_text("#inbox-approvals")
            page.click("#inbox-approvals .os-btn-primary")
            page.wait_for_selector('#agent-activity summary:has-text("done")')
            page.click("#agent-activity summary")
            page.click("#agent-activity button")
            page.wait_for_selector('#agent-activity summary:has-text("closed")')
            print("Inbox proposal, approved execution, persisted task and closure passed")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.locator("#watch-reviews button").first.click()
            page.wait_for_selector("#cmd-private:visible")
            page.click('button.os-nav-btn[data-room="inbox"]')
            page.click("#watch-ack")
            page.wait_for_selector("#watch-ack", state="hidden")
            assert not page.is_visible("#watch-badge")
            page.click("#watch-pause")
            page.click("dialog.confirm-change .os-btn-danger")
            page.wait_for_selector("#watch-setup:visible")
            case.response = original
            print("App baseline, paired alerts, specialist cards, read, clear and pause passed")
            for key in NAMES:
                t.workspace.return_value = "fixture" if key == "workspace" else ""
                page.click('button.os-nav-btn[data-room="apps"]')
                page.click(f'.app-card[data-app="{key}"] button')
                page.wait_for_function("!document.querySelector('#app-drawer-test').disabled")
                samples = page.locator('#app-guide .os-actions button')
                assert samples.all_text_contents() == [*examples(key), f"How do I set up {NAMES[key]}?"], key
                samples.first.click()
                assert page.input_value("#cmd-input") == examples(key)[0], key
                with page.expect_response("**/api/chat") as sent:
                    page.press("#cmd-input", "Enter")
                turn = sent.value.json()
                assert turn["status"] == "done", (key, turn)
                page.wait_for_selector("#cmd-private:visible")
                page.click("#cmd-dismiss")
            page.click('button.os-nav-btn[data-room="apps"]')
            with page.expect_response("**/api/chat") as sent:
                page.click("#apps-briefing")
            turn = sent.value.json()
            assert turn["trace"]["operation"] == "apps.briefing", turn
            assert turn["status"] == "done", turn
            page.wait_for_selector("#cmd-private:visible")
            assert "Gmail IMAP" in page.inner_text("#cmd-private-text")
            t.model.assert_not_called()
            print("Connected daily briefing passed")
            print("All ten app drawers, chat shortcuts and private results passed")
            page.click("#cmd-dismiss")
            page.click('button.os-nav-btn[data-room="inbox"]')
            page.click("#personal-actions summary")
            for button, op in (("Today","personal.day"), ("New routine","personal.routine"),
                               ("Voice help","assistant.help")):
                page.locator("#personal-actions").get_by_role("button", name=button, exact=True).click()
                with page.expect_response("**/api/chat") as sent:
                    page.press("#cmd-input", "Enter")
                turn = sent.value.json()
                assert turn["trace"]["operation"] == op and turn["status"] == "done", turn
                page.click("#cmd-dismiss")
                page.click('button.os-nav-btn[data-room="inbox"]')
            page.click('button.os-nav-btn[data-room="command"]')
            print("Personal day, routine creation and voice help passed")
            for label, button, status in (("CancelMe", ".os-btn", "denied"), ("Northwind", ".os-btn-primary", "done")):
                with page.expect_response("**/api/chat") as sent:
                    ask(f"Ask Sales to create a deal called {label} for 250")
                turn=sent.value.json()
                assert turn["status"] == "waiting_approval", turn
                assert not case.brain.suite.deal_list()
                page.click('button.os-nav-btn[data-room="inbox"]')
                row=page.locator(f'#inbox-approvals [data-approval-id="{turn["approval_id"]}"]')
                assert label in row.inner_text()
                row.locator(button).first.click()
                page.wait_for_selector(f'#agent-activity summary:has-text("crm add deal"):has-text("{status}")')
                page.click('button.os-nav-btn[data-room="command"]')
            assert [d["name"] for d in case.brain.suite.deal_list()] == ["Northwind"]
            page.click('button.os-nav-btn[data-room="inbox"]')
            page.click("#business-actions summary")
            for button, expected in (("Draft an order","supplier.draft"), ("Confirm placement","supplier.review"),
                                    ("Supplier issues","supplier.list"),("Date history","changes.history"),
                                    ("Instagram inbox","instagram.threads")):
                page.locator("#business-actions").get_by_role("button",name=button,exact=True).click()
                assert page.input_value("#cmd-input")
                with page.expect_response("**/api/chat") as sent:
                    page.press("#cmd-input","Enter")
                turn=sent.value.json()
                assert turn["trace"]["operation"]==expected and turn["private_result"],turn
                assert turn["status"] in ("waiting_approval","done"),turn
                page.click("#cmd-dismiss")
                page.click('button.os-nav-btn[data-room="inbox"]')
                if expected=="supplier.review":
                    row=page.locator(f'#inbox-approvals [data-approval-id="{turn["approval_id"]}"]')
                    assert "Northwind" in row.inner_text()
                    with page.expect_response("**/api/approve"):
                        row.locator(".os-btn-primary").click()
                    assert t.memory.approval_result(turn["approval_id"])["status"]=="done"
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            print("Inbox supplier draft and confirmation, issues, date history and Instagram passed")
            t.model.assert_not_called()
            print("Chat delegation, denial and one approved CRM write passed")
            assert not errors, errors
            print(
                "Chrome 1366x768 OK: chat -> fixture inbox -> trace -> stable selection -> clear; zero model calls"
            )
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()
        case.doCleanups()


if __name__ == "__main__":
    main()
