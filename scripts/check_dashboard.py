"""Browser regression checks against a temporary real Zeno HTTP workspace."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "ui-check"


def check_conversation_interrupt(page, base, brain, expect):
    thread = brain.memory.create_thread()["id"]
    brain.memory.save_turn("The Atlas prototype is mint green.", "We’ll use mint green for Atlas.",
                           "text", thread_id=thread)
    first = "Write two paragraphs about the Atlas prototype."
    correction = "Actually, make it one sentence."
    release = Event()

    def answer(prompt, **kwargs):
        if prompt.endswith(first):
            release.wait(30)
            return {"content": "Discard this late reply."}
        assert prompt.endswith(correction)
        assert "The Atlas prototype is mint green." in prompt
        return {"content": "Atlas is our mint green prototype."}

    page.goto(base + f"/#home?thread={thread}")
    page.locator("#transcript-open").click()
    editor = page.locator("#q")
    dialog = page.locator("#transcript-panel")
    expect(dialog).to_be_visible()
    with patch("zeno.brain.call_brain", side_effect=answer):
        try:
            editor.fill(first)
            editor.press("Enter")
            dialog.get_by_role("button", name="Cancel request").click(timeout=8000)
            expect(page.locator("#latest-reply")).to_have_text("I stopped that request.")
            expect(editor).to_have_value(first)
            editor.fill(correction)
            editor.press("Enter")
            expect(dialog.get_by_text("Atlas is our mint green prototype.", exact=True)).to_be_visible()
            with page.expect_response(lambda response: response.url.endswith("/api/chat"), timeout=7000) as late:
                release.set()
            assert late.value.json()["status"] == "cancelled"
            expect(dialog.get_by_text("Discard this late reply.")).to_have_count(0)
        finally:
            release.set()
    assert [row["text"] for row in brain.memory.thread_turns(thread)] == [
        "The Atlas prototype is mint green.", correction,
    ]


def check_deep_plan(page, base, brain, expect):
    from zeno.conversation import run_turn

    page.set_viewport_size({"width":1366,"height":768})
    page.goto(base+"/#memory")
    page.locator("#owner-profile-panel summary").click()
    expect(page.locator("#owner-profile-status")).to_contain_text("No weather snapshot")
    profile = page.locator("#owner-profile-form")
    profile.locator("[name=name]").fill("Ada")
    profile.locator("[name=tone]").fill("Warm and concise")
    profile.get_by_role("button", name="Save profile").click()
    expect(page.locator("#owner-profile-status")).to_contain_text("Owner profile saved")
    page.locator("#daily-memory-panel summary").click()
    expect(page.locator("#daily-memory-items")).to_contain_text("I found another supplier in Seattle.")
    page.reload()
    page.locator("#owner-profile-panel summary").click()
    expect(profile.locator("[name=name]")).to_have_value("Ada")
    run_turn(brain, "Call me Ari", "text")
    profile.locator("[name=tone]").fill("Direct and concise")
    profile.get_by_role("button", name="Save profile").click()
    expect(profile.locator("[name=name]")).to_have_value("Ari")
    assert brain.memory.companion_name() == "Ari"

    one = brain.second_brain.save("business", "Particle prototype", "Ada is reviewing the prototype.")
    two = brain.second_brain.save("business", "Design notes", "Sketch the revised animation.")
    brain.second_brain.link(one, two, "supports")
    page.goto(base+f"/#modes?tab=brain&graph=1&note={one}")
    detail = page.locator("#sb-graph-details")
    expect(detail).to_contain_text("Design notes")
    detail.get_by_text("People, projects and other entities").click()
    detail.locator("[name=subject]").fill("Ada")
    detail.locator("[name=object]").fill("Particle prototype")
    detail.locator("[name=object_kind]").select_option("project")
    detail.locator("[name=relation]").select_option("works_on")
    detail.get_by_role("button", name="Save with this note as evidence").click()
    expect(detail).to_contain_text(f"Evidence note #{one}")
    assert brain.second_brain.graph(focus=one)["entities"][0]["subject"] == "Ada"

    page.goto(base+"/#voice")
    expect(page.locator("#kokoro-voice option")).to_have_count(10, timeout=12000)
    page.locator("#private-voice").check()
    page.locator("#voice-preferences button[type=submit]").click()
    expect(page.locator("#voice-preview-status")).to_contain_text("Saved")
    page.reload()
    expect(page.locator("#private-voice")).to_be_checked()
    with patch("zeno.google_workspace.list_items", return_value={
        "ok": True, "items": [{"title": "Fixture calendar event", "detail": "Tomorrow"}],
    }):
        page.goto(base+"/#connections")
        page.locator("#google-workspace-panel > summary").click()
        page.locator("#google-read-form button").click()
        expect(page.locator("#google-workspace-results")).to_contain_text("Fixture calendar event")



def main(*, deep_only=False):
    from playwright.sync_api import expect, sync_playwright
    from zeno.brain import Brain
    from zeno.browser_profile import chrome_executable
    from zeno import ears as zeno_ears
    from zeno import config as zeno_config
    from zeno import workstation
    from zeno.dashboard import serve_async
    from zeno.memory import Memory

    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
         patch.object(zeno_config, "CONFIG_DIR", Path(tmp) / "config"), \
         patch.object(workstation, "REMINDERS_FILE", Path(tmp) / "reminders.json"):
        memory = Memory(Path(tmp) / "test.db")
        zeno_config.set_companion(always_listening=False, voice_replies=False,
                                  screen_watch=False, cloud_vision=False)
        workstation.add_reminder("Review the prototype", 0)
        memory.save_turn("I found another supplier in Seattle.", "I’ll remember.", "text")
        memory.remember('A supplier note with <script>window.INJECTED=true</script> and "quotes".', source="https://example.org/source?name=O'Reilly", topic="supplier")
        watcher = memory.add_watcher("youtube", "https://youtube.com/@example")
        _, approval = memory.request_action("watch_enable", "Enable the example account watcher", json.dumps({"watcher_id": watcher}))
        memory.audit("test", "workspace:ready", "Temporary browser verification workspace")
        brain = Brain(memory)
        server = serve_async(brain, port=0)
        base = f"http://127.0.0.1:{server.server_port}"
        results = {"viewports": [], "interactions": [], "errors": []}
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, executable_path=chrome_executable())
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                page = context.new_page()
                page.add_init_script("window.__shifts=0; new PerformanceObserver(l=>{for(const e of l.getEntries())if(!e.hadRecentInput)window.__shifts+=e.value}).observe({type:'layout-shift',buffered:true});")
                page.on("pageerror", lambda error: results["errors"].append(str(error)))
                page.goto(base)
                page.wait_for_function("document.body.dataset.state==='online'")
                if deep_only:
                    check_deep_plan(page, base, brain, expect)
                    assert not results["errors"], results["errors"]
                    print("Source dashboard passed deep-plan interactions.")
                    browser.close()
                    return
                page.locator("#route-now").filter(has_text="Automatic").wait_for()
                page.set_viewport_size({"width":1366,"height":768})
                page.evaluate("document.fonts.ready")
                page.screenshot(path=str(OUT/"companion.png"))
                page.set_viewport_size({"width":1440,"height":1000})
                from zeno.providers import router
                import threading
                release = threading.Event()
                def fake_model():
                    release.wait(12)
                    return {"model": "fixture", "content": "Ready"}
                worker = threading.Thread(target=router._try, args=("opencode-desktop", fake_model, "fixture"))
                worker.start()
                try:
                    page.locator(".main-links a[href='#models']").click()
                    page.locator("#running-models").get_by_text("fixture").wait_for(timeout=8000)
                finally:
                    release.set()
                    worker.join()
                page.locator("#last-model").get_by_text("fixture").wait_for()
                page.locator("#running-models").get_by_text("Idle").wait_for()
                page.goto(base+"/#home")
                results["interactions"].append("Active model and completed response from router fixture")
                expect(page.locator("#presence-core")).to_be_in_viewport()
                expect(page.locator("#speak-now")).to_be_in_viewport()
                expect(page.locator("#transcript-panel")).to_be_hidden()
                page.locator("#right-toggle").click()
                page.locator("#connection-status").get_by_text("Zeno is connected", exact=True).wait_for()
                page.locator("#memory-used").filter(has_text="%").wait_for()
                for width,height in ((1366,768),(1093,614),(910,512)):
                    page.set_viewport_size({"width":width,"height":height})
                    rail=page.get_by_role("region",name="System overview content")
                    rail.focus()
                    rail.press("End")
                    page.wait_for_function("""() => {
                      const body = document.querySelector('.overview-scroll');
                      const last = document.querySelector('#system-note');
                      return last.getBoundingClientRect().bottom <= body.getBoundingClientRect().bottom;
                    }""")
                    expect(page.get_by_role("button",name="Close system overview")).to_be_in_viewport()
                page.set_viewport_size({"width":1440,"height":1000})
                page.get_by_role("button",name="Close system overview").click()
                page.evaluate("document.fonts.ready")
                page.screenshot(path=str(OUT / "desktop.png"), full_page=True)
                results["layout_shift"] = page.evaluate("window.__shifts")
                assert results["layout_shift"] <= .1
                for width,height in [(1440,1000),(1366,768),(1024,768),(768,1024),(390,844),(320,740)]:
                    page.set_viewport_size({"width":width,"height":height})
                    for view in ["home","models","modes","studio","system","approvals","memory","automation","army","tools","devices","settings","connections","voice","privacy"]:
                        page.goto(base+"/#"+view)
                        page.locator("#view-"+view).wait_for(state="visible")
                        if view == "connections" and not page.locator("#model-key-connections").evaluate("el=>el.open"):
                            page.locator("#model-key-connections summary").click()
                        # Wait for view data, rather than arbitrary screenshot sleeps.
                        selector={"models":"#model-catalog .model-row","modes":".mode-card","studio":".studio-tabs","system":"#ops-current","home":"#presence-core","approvals":"#approvals .item-row","memory":"#memory-results .item-row","automation":"#watchers .item-row","army":"#army-departments .dept-card","tools":"#tool-list .item-row","devices":"#devices-grid .device-card","settings":"#settings-hub .hub-card","connections":"#keys input","voice":"#voices .voice-row","privacy":"#privacy .item-row"}[view]
                        page.locator(selector).first.wait_for(timeout=8000)
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"),f"Overflow: {width}/{view}"
                        assert page.locator("h1:visible").count()==1
                        if width in [1440,390]:page.screenshot(path=str(OUT/f"{view}-{width}.png"),full_page=True)
                    results["viewports"].append({"width":width,"height":height,"views":15,"overflow":False})
                page.set_viewport_size({"width":390,"height":844})
                page.locator("#menu-toggle").click()
                page.locator('#sidebar a[data-view="memory"]').click()
                assert page.locator("#menu-toggle").get_attribute("aria-expanded")=="false"
                assert page.locator("#memory-results").inner_text().find("<script>")>=0
                assert not page.evaluate("window.INJECTED === true")
                page.locator("#memory-results").get_by_role("button",name="Pin",exact=True).click()
                page.locator("#memory-results").get_by_role("button",name="Unpin").wait_for()
                assert memory.recall()[0]["pinned"] == 1
                page.locator("#memory-query").fill("supplier")
                page.locator('#memory-search button').click()
                page.wait_for_url("**/#memory?q=supplier")
                page.locator("#memory-turns").get_by_text("I found another supplier in Seattle.").wait_for()
                results["interactions"].append("Mobile menu, source escaping, deep-linked memory search")
                page.goto(base+"/#approvals")
                page.get_by_role("button",name="Approve & execute").click()
                page.locator("#approval-result").filter(has_text=f"Watcher #{watcher} enabled").wait_for()
                assert memory.list_watchers()[0]["approved"]==1
                results["interactions"].append("Real Brain approval execution enables a temporary local watcher")
                page.goto(base+"/#home")
                page.locator("#quick-open").click()
                page.locator("#due-reminders").get_by_role("button", name="Dismiss").click()
                page.locator("#due-reminders").wait_for(state="hidden")
                page.get_by_role("button",name="Close actions").click()
                page.keyboard.press("Control+k")
                assert page.locator("#palette-input").evaluate("el=>el===document.activeElement")
                page.keyboard.press("Escape")
                page.locator("#transcript-open").click()
                page.locator("#q").click()
                assert page.locator("#q").evaluate("el=>el===document.activeElement")
                page.locator("#q").fill("remember: browser verification fact")
                page.locator("#q").press("Shift+Enter")
                assert "\n" in page.locator("#q").input_value()
                page.locator("#q").press("Enter")
                page.locator("#conversation").get_by_text("browser verification fact",exact=False).first.wait_for()
                assert memory.recall("verification fact")
                results["interactions"].append("Command shortcut, multiline input and real sourced-memory command")
                page.route("**/api/chat",lambda route:route.fulfill(status=503,content_type="application/json",body=json.dumps({"error":"Provider unavailable. Check your connection."})))
                page.locator("#q").fill("test failure")
                page.locator("#q").press("Enter")
                page.locator("#command-error").filter(has_text="Provider unavailable").wait_for()
                assert page.locator("#q").input_value()=="test failure"
                page.locator("#q").fill("")
                page.unroute("**/api/chat")
                results["interactions"].append("Failed command shows error and preserves submitted text")
                page.goto(base+"/?keys-check#connections?keys=1")
                page.locator("#key-gemini").wait_for()
                provider=page.locator("form.provider-row").filter(has=page.locator("#key-gemini"))
                page.locator("#key-gemini").fill("fake-key-for-browser-check")
                with patch("zeno.dashboard.set_key") as save_key:
                    provider.get_by_role("button",name="Save key").click()
                    provider.locator(".provider-status").filter(has_text="Saved on this machine").wait_for()
                    save_key.assert_called_once_with("gemini","fake-key-for-browser-check")
                page.route("**/api/keys/test?scope=models",lambda route:route.fulfill(content_type="application/json",body=json.dumps({"ok":False,"report":"Gemini: unavailable"})))
                page.locator("#test-keys").click()
                page.locator("#key-result").filter(has_text="Gemini: unavailable").wait_for()
                results["interactions"].append("Key form submission mocked at persistence boundary; failed key report retained")
                custom_row = page.locator("form.provider-row").filter(has=page.locator("#key-custom"))
                assert page.locator("#custom-base-url").get_attribute("placeholder")=="https://api.example.com/v1"
                custom_row.locator("#custom-base-url").fill("https://api.example.com/v1")
                custom_row.locator("#custom-model").fill("gpt-4o-mini")
                custom_row.locator("#key-custom").fill("fake-custom-key")
                with patch.object(zeno_config, "CONFIG_DIR", Path(tmp) / "custom-keys"):
                    custom_row.get_by_role("button", name="Save endpoint").click()
                    custom_row.locator(".provider-status").filter(has_text="https://api.example.com/v1").wait_for()
                results["interactions"].append("Custom endpoint row shows base-URL placeholder; saving URL + model + key stores the endpoint and the status line displays it")
                page.goto(base+"/?startup-check#settings")
                page.locator("#autostart-status").filter(has_text="Start").wait_for()
                page.route("**/api/autostart/set",lambda route:route.fulfill(status=500,content_type="application/json",body=json.dumps({"error":"Startup registration failed"})))
                previous=page.locator("#autostart-switch").is_checked()
                page.locator("#autostart-switch").click()
                page.locator("#autostart-error").filter(has_text="Startup registration failed").wait_for()
                assert page.locator("#autostart-switch").is_checked()==previous
                results["interactions"].append("Startup toggle rolls back on registration error")
                page.goto(base+"/#voice")
                page.locator("#voices .voice-row").first.wait_for()
                page.route("**/api/voice/preview",lambda route:route.fulfill(status=503,content_type="application/json",body=json.dumps({"error":"No voice engine available"})))
                page.get_by_role("button",name="Preview",exact=True).first.click()
                page.locator("#voice-error").filter(has_text="No voice engine available").wait_for()
                results["interactions"].append("Voice preview failure is visible next to voice controls")
                page.goto(base+"/#privacy")
                page.get_by_role("button",name="Delete source").first.wait_for()
                page.once("dialog",lambda dialog:dialog.dismiss())
                page.get_by_role("button",name="Delete source").first.click()
                assert memory.fact_count()==2
                page.once("dialog",lambda dialog:dialog.accept())
                page.get_by_role("button",name="Delete source").first.click()
                page.locator("#privacy-result").filter(has_text="Deleted").wait_for()
                assert memory.fact_count()==1
                results["interactions"].append("Source deletion confirmation cancels safely and deletes selected source on acceptance")
                page.goto(base+"/?mic-check#home?thread=0")
                page.locator("#mic-button").wait_for()
                assert page.locator("#mic-button").get_attribute("aria-pressed")=="false"
                assert page.locator("#wake-toggle").count()==0

                def fixture_stream(_, stop, ready):
                    ready.set()
                    stop.wait(25)

                with patch.object(zeno_ears, "_streaming_available", return_value=True), \
                     patch.object(zeno_ears, "_stream_thread", side_effect=fixture_stream), \
                     patch("zeno.ecommerce.store_status", return_value={"open_orders": 0, "low_stock": 0}):
                    page.locator("#mic-button").click()
                    expect(page.locator("#mic-button")).to_have_attribute("aria-pressed", "true")
                    brain.voice_on=False
                    zeno_ears._handle_utterance(brain, "hey zeno briefing")
                    turn = memory.recent_turns(limit=1, thread_id=0)[0]
                    assert "Daily briefing" in turn["reply"], turn["reply"]
                    page.locator("#voice-line").filter(has_text="Daily briefing").wait_for(timeout=8000)
                    page.locator("#mic-button").click()
                    expect(page.locator("#mic-button")).to_have_attribute("aria-pressed", "false")
                results["interactions"].append("Wake stream fixture exercises the toggle, briefing dispatch, and Companion reply")
                page.set_viewport_size({"width":1440,"height":1000})
                with patch("zeno.brain.describe_screen",
                           return_value={"via": "ocr", "text": "You are watching a video page on screen."}):
                    page.locator("#right-toggle").click()
                    page.locator("#screen-look").click()
                    page.locator("#conversation").get_by_text("video page on screen",exact=False).wait_for(timeout=15000)
                results["interactions"].append("Look now shows an OCR fixture through the real Companion command")
                page.goto(base+"/?army-check#army")
                page.locator("#army-departments .dept-card").first.wait_for()
                assert page.locator("#army-departments .dept-card").count()==7
                page.locator("#army-departments .agent-row button").first.click()
                assert page.locator("#q").input_value()=="objective "
                results["interactions"].append("Workflows renders six departments plus shared staff and Assign fills the objective command")
                page.keyboard.press("Control+k")
                page.locator("#palette-input").fill("workflows")
                page.keyboard.press("Enter")
                page.wait_for_function("() => location.hash === '#workflows'", timeout=10000)
                expect(page.locator("#palette-scrim")).to_be_hidden()
                page.set_viewport_size({"width":1440,"height":1000})
                page.locator("#menu-toggle").click()
                expect(page.locator("#sidebar")).to_be_visible()
                page.get_by_role("button",name="Close workspace menu").click()
                expect(page.locator("#sidebar")).to_be_hidden()
                page.set_viewport_size({"width":390,"height":844})
                results["interactions"].append("Command palette (Ctrl+K) navigates; workspace menu opens and closes")

                check_deep_plan(page, base, brain, expect)
                results["interactions"].append("Owner profile, daily timeline, evidence-backed knowledge graph, private voice persistence, and Google read fixture")
                check_conversation_interrupt(page, base, brain, expect)
                results["interactions"].append("Cancel in the conversation drawer, edit the draft, and ignore the late model response")
                page.route("**/api/events?*",lambda route:route.abort())
                page.route("**/api/status",lambda route:route.abort())
                page.goto(base+"/#home")
                page.reload()
                page.wait_for_function("() => document.getElementById('sidebar-status').textContent.includes('Service unavailable')")
                assert page.locator("#approval-count").evaluate("el => el.textContent")=="–"
                results["interactions"].append("Offline status does not claim zero pending approvals")
                page.unroute("**/api/status")
                page.unroute("**/api/events?*")
                page.emulate_media(reduced_motion="reduce")
                page.goto(base+"/?reduced#home")
                page.wait_for_function("document.body.dataset.state==='online'")
                assert page.locator("#send").evaluate("el=>getComputedStyle(el).transitionDuration")=="0s"
                assert page.locator("#presence-core").is_visible()
                external=page.evaluate("performance.getEntriesByType('resource').filter(r=>!r.name.startsWith(location.origin)).map(r=>r.name)")
                assert not external,external
                results["interactions"].append("Reduced-motion preference and no external UI resource requests")
                assert not results["errors"],results["errors"]
                browser.close()
        finally:
            zeno_ears.stop_wake_service()
            server.shutdown();server.server_close();memory.close()
    (OUT/"results.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
    print(json.dumps(results,indent=2))


if __name__=="__main__":
    main(deep_only="--deep-plan" in sys.argv[1:])
