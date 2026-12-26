"""Offline UI regression check. Run with python scripts/check_os_ui.py [screenshot-dir]."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zeno import agent_bots, agents, config, flows
from zeno.dashboard import serve_async
from zeno.memory import Memory


def exercise(browser, base):
    page = browser.new_page(viewport={"width": 1366, "height": 768}, reduced_motion="reduce")
    page.set_default_timeout(25000)
    errors = []
    page.on("pageerror", lambda error: (print(error, flush=True), errors.append(str(error))))
    services = {k: {"configured": False, "state": "Needs setup"} for k in
                ("gmail", "discord", "woocommerce", "instagram", "android", "smart_home", "tuya", "broker", "spotify")}
    services["spotify"] = {"configured": True, "state": "Connected"}
    services["discord"] = {"configured": True, "state": "Unverified"}
    services["android"] = {"state": "Dependency missing", "detail": "Install Android platform-tools."}
    services["instagram"] = {"configured": True, "state": "Authorization required"}
    checks = []
    voice_requests = []
    # Drive microphone telemetry inside the page so timed samples do not
    # compete with screenshot transport on slow Windows machines.
    page.add_init_script("""
        const browserFetch = window.fetch.bind(window);
        window.fetch = (path, opts) => path === '/api/mic/level'
          ? Promise.resolve(Response.json(window.sampleMic || {phase:'idle'}))
          : browserFetch(path, opts);
    """)

    def route_request(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(base + "/"):
            errors.append("External request blocked")
            return route.abort()
        if path == "/api/chat" and req.post_data_json.get("text") == "Call me when my task finishes":
            return route.continue_()
        if path.startswith("/api/connect/") or path in ("/api/phone-companion", "/", "/api/flows", "/api/tools", "/api/suite/calculate", "/api/bots") or path.startswith("/assets/"):
            return route.continue_()
        result = {}
        if path == "/api/agents/state":
            result = {"agents": agents.agents_overview(data_dir=config.DATA_DIR)}
        if path == "/api/welcome":
            result = {"welcome": {"title":"Good morning, Sam.", "detail":"Ready for your next project."}}
        if path == "/api/threads/active":
            result = {"id": 42}
        if path == "/api/companion":
            result = {"settings": {"voice_replies":False}}
        if path == "/api/memory":
            result = {"facts":[{"id": 12, "text": "School demo", "topic":"Project"}]}
        if path == "/api/conversation" and "?q=" in req.url:
            result = {"turns":[{"text":"Who is coming to the demo?", "reply":"Your director."}]}
        if path in ("/api/listen", "/api/chat"):
            voice_requests.append(path)
            assert req.post_data_json["thread_id"] == 42
            result = {"text":"Test message", "reply":"Local test reply"}
        if path == "/api/services/status":
            result = services
        if path == "/api/services/setup":
            if req.method == "GET":
                result = {"fields": {"token": {"saved": True}, "owner_ids": {"value": ""}}}
            else:
                assert req.post_data_json["service"] == "discord"
                services["discord"] = result = {"configured": True, "state": "Unverified"}
        if path == "/api/services/test":
            checks.append(req.post_data_json["service"])
            services["discord"] = result = {"configured": True, "state": "Connected", "detail": "Check passed"}
        if path == "/api/keys":
            result = {"providers": ["gemini", "openai", "custom"], "status":
                      {"gemini": "masked", "openai": "— missing", "custom": "— missing"}}
        if path == "/api/keys/test":
            errors.append("Unrequested key check")
        if path == "/api/local-models":
            if req.method == "POST":
                assert req.post_data_json == {"model": "demo:1b"}
                result = {"selected": "demo:1b"}
            else:
                result = {"models": ["demo:1b"], "selected": "demo:1b"}
        if path == "/api/system-console":
            result = {"interaction": {"local_only": True}}
        if path == "/api/events":
            return route.fulfill(status=204)
        return route.fulfill(json=result)

    page.route("**/*", route_request)
    loc = page.locator

    def room(name):
        if loc("#compact-nav").is_visible():
            loc("#compact-nav").select_option(name)
        else:
            loc(f"button.os-nav-btn[data-room={name}]").click()
        expect(loc("#room-" + name)).to_be_visible()

    def capture(name):
        if len(sys.argv) > 1:
            page.wait_for_timeout(260)
            page.screenshot(path=Path(sys.argv[1]) / (name + ".png"))

    page.goto(base,timeout=35000)
    expect(loc("#zc-intro")).to_be_visible()
    with page.expect_response("**/api/connect/intro"):
        loc("#zc-go").click()
    expect(loc("#room-phone")).to_be_visible()
    expect(loc("#zc-ip")).to_have_value("127.0.0.1")
    capture("connect")
    loc("#zc-download").click()
    expect(loc("#zc-file img")).to_be_visible()
    from urllib.request import urlopen
    from hashlib import sha256
    with urlopen(loc("#zc-link").get_attribute("href"), timeout=5) as response:
        apk = response.read()
    assert apk.startswith(b"PK") and sha256(apk).hexdigest() == loc("#zc-hash").inner_text()
    loc("#zc-pair").click()
    expect(loc("#zc-code img")).to_be_visible()
    assert loc("#zc-code input").input_value().startswith("wss://127.0.0.1:")
    assert "&fp=" in loc("#zc-code input").input_value()
    assert loc("#zc-code img").get_attribute("src") != loc("#zc-file img").get_attribute("src")
    loc("#zc-end").click()
    expect(loc("#zc-file")).to_be_hidden()
    expect(loc("#zc-code")).to_be_visible()
    loc("#zc-stop").click()
    expect(loc("#zc-code")).to_be_hidden()
    page.reload()
    assert page.evaluate("""async () => (await (await fetch('/api/phone-companion', {
      headers:{'X-Zeno-Token':document.querySelector('meta[name="zeno-token"]').content}
    })).json()).connect.first_launch""") is False
    expect(loc("#zc-intro")).to_be_hidden()
    setup_reply = page.evaluate("""async () => {
        const r = await fetch('/api/chat', {method:'POST', headers:{
          'Content-Type':'application/json',
          'X-Zeno-Token': document.querySelector('meta[name="zeno-token"]').content
        }, body:JSON.stringify({text:'Call me when my task finishes',thread_id:0})});
        return r.json();
    }""")
    assert setup_reply.get("open_connect") and "No alert or call" in setup_reply["reply"], setup_reply
    room("phone")
    expect(loc("#zc-file")).to_be_hidden()
    room("command")
    print("PASS first launch, APK transfer, separate TLS pairing QR, stop sharing and reload", flush=True)
    expect(loc("#cmd-hello")).to_have_text("Good morning, Sam.", timeout=30000)
    expect(loc("#cmd-toggle-voice")).to_have_text("Voice OFF")
    capture("home")
    loc("[data-orb-id=marketing]").click()
    expect(loc("#orb-active-name")).to_have_text("MARKETING")
    loc("#home-add-bot").click()
    expect(loc("#bot-parent-select")).to_have_value("marketer")
    loc("#bot-modal-close").click()
    loc("#orb-prev").click()
    expect(loc("#orb-active-name")).to_have_text("ZENO")
    loc("#cmd-mic").click()
    expect(loc("#reply-peek")).to_contain_text("Local test reply")
    loc("#reply-peek").click()
    capture("conversation")
    loc("#cmd-close-stream").click()
    expect(loc("#cmd-messages")).to_contain_text("Local test reply")
    assert voice_requests == ["/api/listen"]
    room("team")
    expect(loc("#team-stat-bots")).to_have_text("13")
    specialists = loc("#org-chart-root [role=button]")
    expect(specialists).to_have_count(13)
    specialists.first.press("Enter")
    expect(loc(".spec-card:focus")).to_have_count(1)
    expect(loc(".bot-row")).to_have_count(13)
    card = loc(".spec-card").first
    card.locator(".bot-input").fill("Local fixture")
    card.get_by_text("▶ Run", exact=True).click()
    expect(card.locator(".bot-output")).to_contain_text("Test bot reply")
    card.get_by_text("+ Bot", exact=True).click()
    expect(loc("#bot-parent-select")).to_have_value(card.get_attribute("data-agent"))
    loc("#bot-name-input").fill("Demo bot")
    loc("#bot-task-input").fill("Prepare a test report for review")
    loc("#bot-modal-form button[type=submit]").click()
    expect(loc("#team-stat-bots")).to_have_text("14")
    expect(card.locator(".bot-row")).to_have_count(2)
    loc("[data-team-tab=org]").click()
    room("settings")
    expect(loc('a[href="/legacy"]')).to_have_count(0)
    loc("#calc-fields input[name=cost]").fill("20")
    loc("#calc-fields input[name=price]").fill("50")
    loc("#quick-calc button").click()
    expect(loc("#calc-result")).to_contain_text("Profit 30")
    loc(".tool-example button").first.click()
    assert loc("#cmd-input").input_value()
    assert voice_requests == ["/api/listen"]
    room("memory")
    loc("#os-mem-q").fill("demo")
    loc("#os-mem-q").press("Enter")
    expect(loc("#memory-turns")).to_contain_text("Your director.")
    expect(loc("#os-mem-facts")).to_contain_text("School demo")
    room("apps")
    expect(loc("#apps-stat-live")).to_have_text("1")
    expect(loc("#apps-stat-health")).to_have_text("3")
    capture("apps")
    loc("[data-apps-filter=connected]").click()
    expect(loc("#room-apps .app-card:visible")).to_have_count(1)
    expect(loc("#apps-feedback")).to_be_hidden()
    loc("#apps-search").fill("zzzz")
    loc("#apps-feedback button").click()
    loc("#room-apps [data-app=discord] button").click()
    expect(loc("#app-drawer-fields input[type=password]")).to_have_value("")
    capture("setup")
    loc("input[name=owner_ids]").fill("123456789012345678")
    expect(loc("#app-drawer-test")).to_be_disabled()
    loc("#app-drawer-save").click()
    expect(loc("#app-drawer-test")).to_be_enabled()
    loc("#app-drawer-test").click()
    expect(loc("#app-drawer-status")).to_have_text("Connected")
    assert checks == ["discord"]
    page.keyboard.press("Escape")
    expect(loc("#app-drawer-fields input")).to_have_count(0)
    room("flows")
    expect(loc("#n8n-run-btn")).to_be_enabled()
    capture("workflows")
    loc("#n8n-flow-name").fill("Daily brief")
    loc(".node-select").nth(1).click()
    loc("#n8n-insp-body input").fill("briefing")
    loc("#n8n-save-btn").click()
    expect(loc("#n8n-save-state")).to_have_text("Saved")
    loc("#n8n-insp-body input").fill("updated")
    loc("#n8n-run-btn").click()
    expect(loc("#n8n-console-title")).to_contain_text("Completed")
    expect(loc("#n8n-console-out")).to_contain_text("received updated")
    capture("steps")
    loc("#n8n-history").click()
    expect(loc(".run-row").first).to_contain_text("Daily brief")
    loc("#n8n-history").click()
    loc("#n8n-new-btn").click()
    loc("#n8n-flow-name").fill("Daily brief")
    loc("#n8n-insp-body input").fill("second")
    loc("#n8n-run-btn").click()
    expect(loc("#n8n-console-out")).to_contain_text("received second")
    assert {f["id"] for f in flows.list_flows()["flows"]} == {"daily-brief", "daily-brief-2"}
    loc("[data-add-node=http_request]").click()
    loc("#n8n-insp-body input").fill("https://example.invalid/hooks")
    loc("#n8n-run-btn").click()
    expect(loc("#n8n-console-title")).to_contain_text("Waiting for approval")
    loc("#n8n-del-btn").click()
    loc("dialog[open] button").first.click()
    expect(loc("#n8n-flow-picker option")).to_have_count(2)
    loc("#n8n-tpl-toggle").click()
    loc("#n8n-tpl-bar button").first.click()
    expect(loc("#n8n-save-state")).to_have_text("Unsaved")
    assert len(flows.list_flows()["flows"]) == 2
    room("connect")
    loc("[data-conn-tab=keys]").click()
    expect(loc(".key-row").first).to_contain_text("Key saved")
    expect(loc("#os-inf-chip")).to_have_text("Local only")
    loc("#lm-save").click()
    expect(loc("#lm-note")).to_contain_text("Saved for local chat")
    import ast, base64, json, re
    task = "What's new?\n!echo unsafe\n" + chr(0x2603)
    loc("#gpu-task").fill(task)
    with page.expect_download() as dl:
        loc("#gpu-export").click()
    notebook = json.loads(dl.value.path().read_text("utf8"))
    cells = [c["source"] for c in notebook["cells"] if c["cell_type"] == "code"]
    for code in cells:
        ast.parse(code)
    assert base64.b64decode(re.search("b64decode\\('([^']+)'", cells[0])[1]).decode() == task
    loc("#gpu-import").set_input_files({"name":"result.txt","mimeType":"text/plain","buffer":b"<strong>review only</strong>"})
    expect(loc("#gpu-output")).to_have_text("<strong>review only</strong>")
    assert loc("#gpu-output strong").count() == 0
    print("PASS local model selection and notebook export/import", flush=True)
    capture("keys")
    loc("[data-conn-tab=devices]").click()
    expect(loc("#os-dev-grid .app-card")).to_have_count(3)
    for width, height in [(1366, 768), (1093, 614), (911, 512), (390, 844)]:
        page.set_viewport_size({"width":width, "height":height})
        for name in ("apps", "flows", "phone", "connect", "memory", "settings", "inbox", "team", "warroom", "command"):
            room(name)
            page.wait_for_timeout(50)
            if name == "command" or (name in ("apps", "flows") and width in (911, 390)):
                capture(name + str(width))
            if name == "command":
                assert loc(".orb-target").count() == 5
                assert loc(".orb-target, .orb-focus-actions").evaluate_all("""
                    items => items.every((item, i) => {
                        const r = item.getBoundingClientRect();
                        return items.slice(i + 1).every(other => {
                            const o = other.getBoundingClientRect();
                            return r.right <= o.left || r.left >= o.right ||
                                   r.bottom <= o.top || r.top >= o.bottom;
                        });
                    })
                """), f"Overlapping agent targets at {width}"
            overflow = loc(".os-main").evaluate("el => el.scrollWidth - el.clientWidth")
            if overflow > 1:
                errors.append((width, name, overflow))
    assert voice_requests == ["/api/listen"]
    assert not errors, errors
    print("PASS team, bots, settings and four viewport checks", flush=True)
    page.set_viewport_size({"width":1366, "height":768})
    page.emulate_media(reduced_motion="no-preference")
    page.reload(timeout=60000, wait_until="domcontentloaded")
    expect(loc("#cmd-hello")).to_have_text("Good morning, Sam.", timeout=30000)
    loc("#orb-picker").select_option("3")
    expect(loc("#orb-active-name")).to_have_text("RESEARCH")
    page.mouse.move(680, 310)
    page.mouse.click(680, 310)
    page.evaluate("window.sampleMic = {phase:'listening', level:0.09}")
    expect(loc("#orb-state")).to_have_text("LISTENING")
    page.wait_for_function("parseFloat(document.documentElement.style.getPropertyValue('--audio-energy')) > 0.45")
    capture("listening")
    page.evaluate("window.sampleMic = {phase:'speaking', speech_level:0.11}")
    expect(loc("#orb-state")).to_have_text("SPEAKING")
    capture("speaking")
    page.evaluate("window.sampleMic = {phase:'idle'}")
    expect(loc("#orb-state")).to_have_text("READY")
    loc("#orb-picker").select_option("0")
    capture("active-home")
    assert not errors, errors
    print("PASS apps, workflows, keys, devices and all ten rooms at four sizes")


def main():
    with TemporaryDirectory() as td, patch.object(config, "DATA_DIR", Path(td)), \
            patch("zeno.connect.discovery.lan_addresses", return_value=["127.0.0.1"]), \
            patch("zeno.connect.discovery.announce", return_value=None), \
            patch.object(agent_bots, "_store_path", return_value=Path(td) / "bots.json"), \
            patch("zeno.profiles.profile_data_dir", return_value=Path(td)), \
            patch("zeno.providers.router.call_brain", return_value={"content": "Test bot reply"}), \
            patch("zeno.flows._flows_path", return_value=Path(td) / "flows.json"):
        memory = Memory(Path(td) / "test.db")
        brain = Mock(memory=memory)
        brain.handle.side_effect = lambda command: "received " + command
        server = serve_async(brain, port=0)
        try:
            with sync_playwright() as p:
                chrome = Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe"
                browser = p.chromium.launch(executable_path=str(chrome) if chrome.exists() else None)
                exercise(browser, "http://127.0.0.1:" + str(server.server_port))
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            memory.close()


if __name__ == "__main__":
    main()
