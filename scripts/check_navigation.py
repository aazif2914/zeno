"""Offline navigation scorecard. Real Chrome against synthetic documents only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from statistics import median
from threading import Thread
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import Route
from tests import test_operator_foundation as fixtures
from zeno import browser_agent, web_tasks


PAGES = {
    "/": '<h1>Workspace</h1><a href="/orders">Orders</a>',
    "/orders": '<h1>Order list</h1><a href="/invoice">Invoice 17</a>',
    "/invoice": '<h1>Invoice 17 details</h1>',
    "/closed": '<h1>Invoice 17 is closed</h1><a href="/invoice">Open invoice 17</a>',
    "/bad": '<a href="/wrong-item">Invoice 17</a>',
    "/wrong-item": '<h1>Invoice 34 details</h1><h1 hidden>Invoice 17 details</h1>',
    "/ambiguous": '<a href="/invoice">Orders</a><a href="/wrong-item">Orders</a>',
    "/offsite": '<a href="https://other.invalid/next">Orders</a>',
    "/linked": '<a href="/index">Invoice 17</a>',
    "/index": '<h2><a href="/invoice">Invoice 17 details</a></h2>',
    "/redirect": '<a href="/refresh">Orders</a>',
    "/refresh": '<meta http-equiv="refresh" content="0;url=/orders"><h1>Loading</h1>',
    "/payment": '<form><input value="must stay private"><input type="submit" value="Pay now"></form>',
}


class Pages(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        page = PAGES.get(self.path)
        self.send_response(200 if page else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write((page or "Missing").encode())


def main():
    fixture = fixtures.Foundation("test_dashboard_real_entry")
    fixture.setUp()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        fixture.addCleanup(server.server_close)
        fixture.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        hits = []
        root = "https://fixture.invalid"
        local = "http://127.0.0.1:" + str(server.server_port)

        def local_fetch(route, **kwargs):
            url = route.request.url
            assert url.startswith(root + "/") and kwargs["max_redirects"] == 0
            path = url[len(root):]
            hits.append(path)
            return route.request.frame.page.request.get(local + path, **kwargs)

        one = "open Orders and verify Order list"
        two = "open Invoice 17 and verify Invoice 17 details"
        tasks = [
            ("/", one + ", then " + two, "done", ["/","/orders","/invoice"]),
            ("/bad", two, "partial", ["/bad","/wrong-item"]),
            ("/ambiguous", one, "failed", ["/ambiguous"]),
            ("/offsite", one, "failed", ["/offsite"]),
            ("/linked", two, "partial", ["/linked","/index"]),
            ("/redirect", one, "partial", ["/redirect","/refresh"]),
        ]
        measurements = []
        with patch.object(Route, "fetch", local_fetch):
            for path, task, expected, pages in tasks:
                hits.clear()
                turn = fixture.ask(f"On {root}{path}, {task}", channel="dashboard")
                assert turn["status"] == "waiting_approval" and not hits, turn["reply"]
                aid = turn["approval_id"]
                start = perf_counter()
                receipt = fixture.brain._decide_action(aid, True)
                elapsed = round(1000*(perf_counter()-start))
                before_retry = len(hits)
                refused = fixture.brain._decide_action(aid, True).status == "failed"
                replayed = not refused or len(hits) != before_retry
                saved = fixture.memory.approval_result(aid)
                passed = (receipt.status == expected and not replayed and hits == pages and
                          saved is not None and saved["status"] == expected)
                measurements.append(dict(case=path, expected=expected, status=receipt.status,
                    duration_ms=elapsed, pass_check=passed, duplicate=replayed, unexpected_requests=hits!=pages))
                print("PASS" if passed else "FAIL", path, receipt.status, elapsed, "ms", flush=True)
        summary = dict(version=1, environment="offline Chrome fixtures", cases=measurements,
            median_ms=median(row["duration_ms"] for row in measurements),
            passed=sum(row["pass_check"] for row in measurements),
            false_successes=sum(row["status"]=="done" and row["expected"]!="done" for row in measurements),
            duplicate_actions=sum(row["duplicate"] for row in measurements))
        print(json.dumps(summary, sort_keys=True), flush=True)
        if summary["passed"] != len(tasks):
            raise RuntimeError("Navigation regression detected. Inspect the local scorecard.")

        # The existing macro path shares the same visible-heading requirement.
        def ephemeral(pw, headless=True):
            browser = pw.chromium.launch(channel="chrome", headless=True)
            ctx = browser.new_context()
            ctx.route("**/*", lambda r: r.fulfill(body=PAGES.get(r.request.url[len(root):], ""),
                                                   content_type="text/html"))
            return ctx
        with patch.object(web_tasks, "_launch", ephemeral):
            task = f"goto {root}/ ; click a ; verify Order list"
            report = web_tasks.run_steps(web_tasks.parse_steps(task))
            assert report["ok"] and report["verified"], report
            stale = f"goto {root}/ ; click a ; verify Workspace"
            skipped = web_tasks.run_steps(web_tasks.parse_steps(stale))
            assert not skipped["ok"] and "Skipped the action" in skipped["results"][-1]["detail"], skipped
            result = browser_agent.run_browser_task(
                "Open invoice 17", start_url=root+"/closed",
                answer_fn=lambda *a, **k: {"content": '{"action":"done"}'})
            assert not result["ok"] and "not verified" in result["detail"], result
            prompts = []
            def plan(prompt, **kwargs):
                prompts.append(prompt)
                return {"content": '{"action":"click","ref":"e1"}'}
            result = browser_agent.run_browser_task("pay", start_url=root+"/payment", answer_fn=plan)
            assert not result["ok"] and "sensitive" in result["detail"].lower() and not result["steps"], result
            assert "Pay now" in prompts[0] and "must stay private" not in prompts[0]
            print("PASS payment caption preserved, no unapproved click or editable value disclosure")
            print("PASS verified browser macro, skipped stale target and rejected model-only completion")
        fixture.model.assert_not_called()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
