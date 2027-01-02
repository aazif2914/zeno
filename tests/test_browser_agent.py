import json
import unittest
from types import SimpleNamespace

from zeno.browser_agent import classify_sensitive, run_browser_task


class _FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    def click(self, timeout=None):
        self.page.clicked = self.selector
        self.page.screen = 1

    def fill(self, text, timeout=None):
        self.page.filled = (self.selector, text)
        self.page.screen = 1


class _FakePage:
    def __init__(self, screens):
        self.screens = screens
        self.screen = 0
        self.url = "about:blank"
        self.clicked = None
        self.filled = None

    def goto(self, url, timeout=None):
        self.url = url
        return SimpleNamespace(status=200)

    def evaluate(self, script):
        if "checkVisibility" in script:
            return [e["text"] for e in self.screens[self.screen] if e["tag"] in ("h1","output")]
        return self.screens[min(self.screen, len(self.screens) - 1)]

    def locator(self, selector):
        return _FakeLocator(self, selector)

    def content(self):
        return "<html><title>Done Page</title><body>final text here</body></html>"

    def wait_for_timeout(self, ms):
        return None


def _el(ref, tag, text, type_="", password=False):
    return {"ref": ref, "tag": tag, "type": type_, "text": text,
            "id": "", "name": "", "href": "", "password": password}


class BrowserAgentTests(unittest.TestCase):
    def test_click_then_done(self):
        page = _FakePage([
            [_el("e0", "button", "Menu"), _el("e1", "a", "More information")],
            [_el("e0", "a", "iana"), _el("e1", "h1", "More information")],
        ])
        answers = iter(['{"action": "click", "ref": "e1"}', '{"action": "done"}'])
        res = run_browser_task("open more information", page=page,
                               answer_fn=lambda p, **kw: {"content": next(answers)})
        self.assertTrue(res["ok"])
        self.assertEqual(page.clicked, "[data-zeno-ref='e1']")
        self.assertIn("final text", res["text"])

    def test_sensitive_click_refused_without_confirmation(self):
        page = _FakePage([[_el("e0", "button", "Pay now")]])
        res = run_browser_task("pay", page=page,
                               answer_fn=lambda p, **kw: {"content": '{"action": "click", "ref": "e0"}'})
        self.assertFalse(res["ok"])
        self.assertIn("sensitive", res["detail"])
        self.assertIsNone(page.clicked)
        # With confirmation it proceeds.
        page2 = _FakePage([[_el("e0", "button", "Pay now")], [_el("e0", "output", "paid")]])
        answers = iter(['{"action": "click", "ref": "e0"}', '{"action": "done"}'])
        res2 = run_browser_task("pay", page=page2, confirm_sensitive=True,
                                answer_fn=lambda p, **kw: {"content": next(answers)})
        self.assertTrue(res2["ok"])

    def test_duplicate_existing_title_is_not_new(self):
        title = _el("e1", "h1", "Invoice 17")
        page = _FakePage([[_el("e0","a","Details"),title,title],[title]])
        actions = iter(['{"action":"click","ref":"e0"}','{"action":"done"}'])
        reply = run_browser_task("open Invoice 17", page=page,
                                 answer_fn=lambda *a, **k: {"content":next(actions)})
        self.assertFalse(reply["ok"])

    def test_wrong_or_missing_evidence(self):
        for title in ("Invoice 34", "Invoice 17 is closed", "Invoice 170", ""):
            page = _FakePage([[_el("e0","a","Open invoice 17")], [_el("e0","h1",title)]])
            for actions in (['{"action":"done"}'], ['{"action":"extract"}'],
                            ['{"action":"click","ref":"e0"}','{"action":"done"}']):
                page.screen = 0
                script = iter(actions)
                res = run_browser_task("open invoice 17", page=page,
                                       answer_fn=lambda *a, **k: {"content": next(script)})
                self.assertFalse(res["ok"])

    def test_password_fill_always_refused(self):
        page = _FakePage([[_el("e0", "input", "", type_="password", password=True)]])
        res = run_browser_task("log in", page=page, confirm_sensitive=True,
                               answer_fn=lambda p, **kw: {
                                   "content": json.dumps(
                                       {"action": "fill", "ref": "e0", "text": "hunter2"})})
        self.assertFalse(res["ok"])
        self.assertIn("password", res["detail"])
        self.assertIsNone(page.filled)

    def test_classify_sensitive(self):
        self.assertTrue(classify_sensitive(_el("e0", "button", "Delete account")))
        self.assertTrue(classify_sensitive(_el("e0", "input", "", type_="password", password=True)))
        self.assertFalse(classify_sensitive(_el("e0", "a", "Read more")))

    def test_budget_exhaustion_is_failure(self):
        page = _FakePage([[_el("e0", "button", "Loop")]])
        res = run_browser_task("loop forever", page=page, max_steps=2,
                               answer_fn=lambda p, **kw: {"content": '{"action": "click", "ref": "e0"}'})
        self.assertFalse(res["ok"])
        self.assertIn("budget", res["detail"])


if __name__ == "__main__":
    unittest.main()
