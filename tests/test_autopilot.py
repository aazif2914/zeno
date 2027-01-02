import unittest

from zeno.connect.autopilot import run_autopilot


def _node(text, x=10, y=10, x2=110, y2=60, clickable=False, password=False):
    return {"text": text, "class_name": "android.widget.TextView",
            "bounds": [x, y, x2, y2], "clickable": clickable,
            "focused": False, "password": password, "visible": True, "enabled": True}


class _FakeGateway:
    """Scripted phone: ui_dump walks a list of screens; writes succeed."""

    def __init__(self, screens, password_on_last=False):
        self.screens = screens
        self.dump_count = 0
        self.calls = []
        self.password_on_last = password_on_last

    def execute(self, device_id, action, params=None, *, approval_granted=False, timeout=30):
        self.calls.append((action, params or {}))
        if action == "ui_dump":
            idx = min(self.dump_count, len(self.screens) - 1)
            self.dump_count += 1
            data = {"nodes": self.screens[idx],
                    "root_class": "test", "package":"demo.test", "window_id":4,
                    "password_present": bool(
                        self.password_on_last and idx == len(self.screens) - 1)}
            return {"success": True, "data": data}
        if action in ("ui_tap", "ui_swipe", "ui_type"):
            return {"success": True, "data": {"reviewed": "label" in (params or {})}}
        return {"success": False, "error": f"unexpected {action}"}


def _planner(script):
    items = iter(script)

    def answer(prompt, system=None, purpose=None):
        return {"content": next(items)}

    return answer


class AutopilotTests(unittest.TestCase):
    def test_happy_path_tap_then_verified_done(self):
        gw = _FakeGateway([
            [_node("Settings"), _node("Apps", clickable=True)],
            [_node("Wi-Fi settings"), _node("Bluetooth")],
        ])
        res = run_autopilot(gw, "dev1", "open Wi-Fi settings",
                            approval_granted=True, answer_fn=_planner([
                                '{"action": "tap", "x": 60, "y": 35}',
                                '{"action": "done"}',
                            ]), sleep_fn=lambda *_: None)
        self.assertTrue(res["ok"])
        self.assertEqual([c[0] for c in gw.calls], ["ui_dump", "ui_tap", "ui_dump"])

    def test_approval_required_before_read(self):
        gw = _FakeGateway([[_node("Settings")]])
        self.assertFalse(run_autopilot(gw, "dev1", "open Settings")["ok"])
        self.assertFalse(gw.calls)

    def test_wrong_target_and_false_completion(self):
        for goal, text in (("open Bluetooth settings", "Display settings"),
                           ("open invoice 17", "Invoice 34"), ("open invoice 17", "Invoice 170"),
                           ("open invoice 17", "Invoice 17 is closed")):
            for taps in ([], ['{"action":"tap","x":60,"y":35}']):
                gw = _FakeGateway([[_node("Overview")], [_node(text)]])
                res = run_autopilot(gw, "dev1", goal, approval_granted=True, verify=False,
                                    answer_fn=_planner(taps + ['{"action":"done"}']), sleep_fn=lambda _: None)
                self.assertFalse(res["ok"])

    def test_wrong_panel_and_nonvisible_evidence(self):
        missing = _node("Bluetooth settings")
        del missing["visible"]
        for end in ([_node("Display settings"), _node("Bluetooth")],
                    [missing], [dict(missing, visible=False)]):
            gw = _FakeGateway([[_node("Home")], end])
            actions = ['{"action":"tap","x":60,"y":35}', '{"action":"done"}']
            self.assertFalse(run_autopilot(gw, "dev1", "open Bluetooth settings",
                approval_granted=True, answer_fn=_planner(actions), sleep_fn=lambda _: None)["ok"])

    def test_duplicate_existing_title_is_not_new(self):
        gw = _FakeGateway([[_node("Invoice 17")]*2, [_node("Invoice 17")]])
        self.assertFalse(run_autopilot(gw, "dev1", "open Invoice 17", approval_granted=True,
            answer_fn=_planner(['{"action":"tap","x":60,"y":35}', '{"action":"done"}']),
            sleep_fn=lambda _: None)["ok"])

    def test_false_done_is_rejected(self):
        gw = _FakeGateway([[_node("Home")]])
        res = run_autopilot(gw, "dev1", "open Wi-Fi settings",
                            approval_granted=True, answer_fn=_planner(['{"action": "done"}']),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("not visible", res["detail"])

    def test_type_refused_on_password_screen(self):
        gw = _FakeGateway([[_node("Sign in", password=True)]], password_on_last=True)
        res = run_autopilot(gw, "dev1", "sign in",
                            approval_granted=True, answer_fn=_planner(['{"action": "type", "text": "secret"}']),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("password field", res["detail"])
        self.assertNotIn("ui_type", [c[0] for c in gw.calls])

    def test_stagnant_screen_aborts(self):
        gw = _FakeGateway([[_node("Same screen")]])
        res = run_autopilot(gw, "dev1", "change something",
                            approval_granted=True, answer_fn=_planner(['{"action": "tap", "x": 1, "y": 1}'] * 5),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("stopped changing", res["detail"])

    def test_budget_exhaustion_is_failure_not_success(self):
        screens = [[_node(f"screen {i}")] for i in range(6)]
        gw = _FakeGateway(screens)
        res = run_autopilot(gw, "dev1", "keep going", max_steps=3,
                            approval_granted=True, answer_fn=_planner(['{"action": "tap", "x": 1, "y": 1}'] * 3),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("budget", res["detail"])


if __name__ == "__main__":
    unittest.main()
