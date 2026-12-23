import unittest

from zeno.connect.autopilot import run_autopilot


def _node(text, x=10, y=10, x2=110, y2=60, clickable=False, password=False):
    return {"text": text, "class_name": "android.widget.TextView",
            "bounds": [x, y, x2, y2], "clickable": clickable,
            "focused": False, "password": password}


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
                    "root_class": "test",
                    "password_present": bool(
                        self.password_on_last and idx == len(self.screens) - 1)}
            return {"success": True, "data": data}
        if action in ("ui_tap", "ui_swipe", "ui_type"):
            return {"success": True, "data": {}}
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
            [_node("Wi-Fi"), _node("Bluetooth")],
        ])
        res = run_autopilot(gw, "dev1", "open Wi-Fi settings",
                            answer_fn=_planner([
                                '{"action": "tap", "x": 60, "y": 35}',
                                '{"action": "done"}',
                            ]), sleep_fn=lambda *_: None)
        self.assertTrue(res["ok"])
        self.assertEqual([c[0] for c in gw.calls], ["ui_dump", "ui_tap", "ui_dump"])

    def test_false_done_is_rejected(self):
        gw = _FakeGateway([[_node("Home")]])
        res = run_autopilot(gw, "dev1", "open Wi-Fi settings",
                            answer_fn=_planner(['{"action": "done"}']),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("not visible", res["detail"])

    def test_type_refused_on_password_screen(self):
        gw = _FakeGateway([[_node("Sign in", password=True)]], password_on_last=True)
        res = run_autopilot(gw, "dev1", "sign in",
                            answer_fn=_planner(['{"action": "type", "text": "secret"}']),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("password field", res["detail"])
        self.assertNotIn("ui_type", [c[0] for c in gw.calls])

    def test_stagnant_screen_aborts(self):
        gw = _FakeGateway([[_node("Same screen")]])
        res = run_autopilot(gw, "dev1", "change something",
                            answer_fn=_planner(['{"action": "tap", "x": 1, "y": 1}'] * 5),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("stopped changing", res["detail"])

    def test_budget_exhaustion_is_failure_not_success(self):
        screens = [[_node(f"screen {i}")] for i in range(6)]
        gw = _FakeGateway(screens)
        res = run_autopilot(gw, "dev1", "keep going", max_steps=3,
                            answer_fn=_planner(['{"action": "tap", "x": 1, "y": 1}'] * 3),
                            sleep_fn=lambda *_: None)
        self.assertFalse(res["ok"])
        self.assertIn("budget", res["detail"])


if __name__ == "__main__":
    unittest.main()
