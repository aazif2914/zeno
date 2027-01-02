"""Mobile autopilot: verified multi-step phone UI automation over Connect.

Deliberately stricter than the reference implementation:
- every step is executed through the gateway policy (dangerous tier +
  PC approval for UI writes), never directly;
- "done" is only believed when the goal is visible in a fresh UI dump;
- typing is refused while a password field is visible;
- a non-changing screen aborts instead of looping;
- exhausting the step budget is a failure, never a success.
The Android side redacts password-node text before dumps leave the phone.
"""
from __future__ import annotations

import json
import re
import time

from ..private_text import mask_secrets
from ..verification import matches

MAX_STEPS = 10
_STAGNANT_LIMIT = 2


def _flatten(dump_data: dict) -> list[dict]:
    nodes = (dump_data or {}).get("nodes") or []
    out = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        bounds = node.get("bounds") or [0, 0, 0, 0]
        try:
            cx, cy = (int(bounds[0]) + int(bounds[2])) // 2, (int(bounds[1]) + int(bounds[3])) // 2
        except (TypeError, ValueError, IndexError):
            continue
        if cx < 0 or cy < 0:
            continue  # partially off-screen node: no usable tap target
        if node.get("password") or node.get("focused") or node.get("visible") is not True:
            continue
        out.append({"text": str(node.get("text") or ""),
                    "class": str(node.get("class_name") or ""),
                    "clickable": bool(node.get("clickable")),
                    "center": (cx, cy)})
    return out


def _screen_text(nodes: list[dict]) -> str:
    return " ".join(n["text"] for n in nodes if n["text"])


def _goal_count(goal: str, nodes: list[dict]) -> int:
    return matches(goal, [n["text"] for n in nodes if not n["clickable"] and "EditText" not in n["class"]])


def _parse_action(raw: str) -> dict | None:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def run_autopilot(gateway, device_id: str, goal: str, *, answer_fn=None,
                  approval_granted: bool = False, max_steps: int = MAX_STEPS,
                  sleep_fn=time.sleep, verify: bool = True, reviewed=None) -> dict:
    if approval_granted is not True:
        return {"ok": False, "detail": "Review phone access on the PC first.", "steps": []}
    if reviewed is not None:
        from ..navigation import phone_route
        return phone_route(reviewed, gateway, device_id)
    goal = " ".join(str(goal or "").split())
    if not goal or mask_secrets(goal) != goal:
        return {"ok": False, "detail": "Give autopilot a goal, e.g. `open Wi-Fi settings`.", "steps": []}
    fn = answer_fn
    if fn is None:
        from ..providers.router import call_brain
        fn = call_brain

    steps: list[dict] = []

    def dump():
        result = gateway.execute(device_id, "ui_dump", {}, approval_granted=True, timeout=30)
        if not result.get("success"):
            raise ConnectionError("The phone could not provide accessibility labels.")
        state = result.get("data") or {}
        if state.get("unavailable") or not state.get("nodes"):
            raise ConnectionError("Check Android accessibility and unlock the phone.")
        if not state.get("password_present") and not _flatten(state):
            raise ConnectionError("No visible nodes. Check the Android companion version.")
        return state

    try:
        current = dump()
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Autopilot could not read the phone screen: {error}",
                "steps": steps}

    stagnant = 0
    previous_text = _screen_text(_flatten(current))
    initial = _goal_count(goal, _flatten(current))
    for step_no in range(1, min(MAX_STEPS, max_steps) + 1):
        nodes = _flatten(current)
        listing = "\n".join(
            f"{i}: [{n['center'][0]},{n['center'][1]}] {n['text'] or n['class']}"
            + (" (clickable)" if n["clickable"] else "")
            for i, n in enumerate(nodes[:60]))
        history = "; ".join(f"{s['action']}" for s in steps) or "none yet"
        prompt = (
            f"GOAL: {goal}\n\nCURRENT SCREEN:\n{listing or '(empty)'}\n\n"
            f"PREVIOUS ACTIONS: {history}\n\n"
            "Reply with ONLY one JSON object, one of:\n"
            '{"action": "tap", "x": 0, "y": 0}\n'
            '{"action": "swipe", "x1": 0, "y1": 0, "x2": 0, "y2": 0}\n'
            '{"action": "type", "text": "..."}\n'
            '{"action": "done"}\n'
            "Coordinates are the bracketed centers shown. Choose done only when the goal is visibly achieved."
        )
        try:
            res = fn(mask_secrets(prompt), system="You drive an Android phone UI step by step. "
                                    "Reply with a single JSON action object only.",
                     purpose="chat")
            action_data = _parse_action(str((res or {}).get("content") or ""))
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "detail": f"Autopilot planner failed: {str(error)[:180]}",
                    "steps": steps}
        if not action_data or "action" not in action_data:
            return {"ok": False, "detail": "Autopilot planner returned no usable action.",
                    "steps": steps}

        action = str(action_data["action"]).lower()
        if action == "done":
            if initial or not steps:
                return {"ok": False, "detail": "A new destination is not visible.", "steps": steps}
            if _goal_count(goal, nodes) != 1:
                # One fresh dump before failing: window transitions lag on
                # slow devices, and the previous dump may predate arrival.
                sleep_fn(1.5)
                try:
                    fresh = dump()
                except Exception:
                    fresh = None
                if fresh is None or _goal_count(goal, _flatten(fresh)) != 1:
                    return {"ok": False,
                            "detail": "Autopilot claimed done, but the goal is not visible on screen.",
                            "steps": steps}
            steps.append({"step": step_no, "action": "done", "success": True})
            return {"ok": True, "detail": "Verified the requested phone label.", "steps": steps}

        if action == "type" and current.get("password_present"):
            return {"ok": False,
                    "detail": "Refused to type while a password field is visible on the phone.",
                    "steps": steps}
        if action not in ("tap", "swipe", "type"):
            return {"ok": False, "detail": f"Autopilot planner returned unsupported action: {action}",
                    "steps": steps}

        if action == "tap":
            params = {"x": action_data.get("x", action_data.get("x1")),
                      "y": action_data.get("y", action_data.get("y1"))}
        elif action == "swipe":
            params = {"x1": action_data.get("x1", action_data.get("x")),
                      "y1": action_data.get("y1", action_data.get("y")),
                      "x2": action_data.get("x2"), "y2": action_data.get("y2")}
        else:  # type
            params = {"text": action_data.get("text", "")}
        params = {k: v for k, v in params.items() if v is not None}
        try:
            result = gateway.execute(device_id, f"ui_{action}", params,
                                     approval_granted=approval_granted, timeout=30)
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "detail": f"Step {action} could not run: {error}", "steps": steps}
        ok = bool(result.get("success"))
        steps.append({"step": step_no, "action": action, "success": ok})
        if not ok:
            return {"ok": False,
                    "detail": f"Step {action} failed on the phone: {result.get('error') or 'unknown error'}",
                    "steps": steps}
        sleep_fn(1.5)
        try:
            current = dump()
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "detail": f"Autopilot lost the phone screen: {error}", "steps": steps}
        text_now = _screen_text(_flatten(current))
        if text_now == previous_text:
            stagnant += 1
            if stagnant >= _STAGNANT_LIMIT:
                return {"ok": False, "detail": "Screen stopped changing; aborting autopilot.",
                        "steps": steps}
        else:
            stagnant = 0
            previous_text = text_now

    return {"ok": False,
            "detail": f"Autopilot reached the {max_steps}-step budget without finishing.",
            "steps": steps}
