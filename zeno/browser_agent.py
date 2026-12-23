"""Snapshot-driven browser agent on the existing Playwright profile stack.

Loop: goto → snapshot interactable elements with stable refs → planner
picks one action (click/fill/done/extract) → execute → re-snapshot.
Safety gates the reference implementation lacked: sensitive targets
(pay/delete/password/submit-order) refuse without explicit caller consent,
password fields are never filled, and exhausting the step budget is a
failure, never a success.
"""
from __future__ import annotations

import re

from .connect.autopilot import _parse_action

_SNAPSHOT_JS = """
() => {
  const els = [...document.querySelectorAll('a,button,input,select,textarea,[role="button"]')];
  const out = [];
  let n = 0;
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    el.setAttribute('data-zeno-ref', 'e' + n);
    out.push({
      ref: 'e' + n,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      text: (el.innerText || el.value || el.placeholder || el.getAttribute('aria-label') || '').slice(0, 80),
      id: el.id || '',
      name: el.getAttribute('name') || '',
      href: el.href || '',
      password: el.type === 'password',
    });
    n++;
    if (n >= 80) break;
  }
  return out;
}
"""

_SENSITIVE_RE = re.compile(
    r"pay|checkout|buy now|place order|delete|remove account|send money|"
    r"wire|confirm payment|password", re.IGNORECASE)


def classify_sensitive(element: dict) -> bool:
    if element.get("password"):
        return True
    blob = " ".join(str(element.get(k) or "") for k in ("text", "type", "id", "name"))
    return bool(_SENSITIVE_RE.search(blob))


def _listing(elements: list[dict]) -> str:
    lines = []
    for el in elements:
        marker = " [SENSITIVE]" if classify_sensitive(el) else ""
        lines.append(f"{el.get('ref')}: <{el.get('tag')} type={el.get('type')}> "
                     f"{el.get('text')!r}{marker}")
    return "\n".join(lines) or "(no interactable elements)"


def run_browser_task(goal: str, *, start_url: str = "", page=None,
                     answer_fn=None, confirm_sensitive: bool = False,
                     max_steps: int = 8, headless: bool = True) -> dict:
    clean_goal = " ".join(str(goal or "").split())
    if not clean_goal:
        return {"ok": False, "detail": "Give the browser agent a goal.", "steps": []}
    fn = answer_fn
    if fn is None:
        from .providers.router import call_brain
        fn = call_brain

    steps: list[dict] = []
    own_ctx = None
    pw_cm = None
    try:
        if page is None:
            from playwright.sync_api import sync_playwright

            from .web_tasks import _launch
            pw_cm = sync_playwright()
            pw = pw_cm.__enter__()
            own_ctx = _launch(pw, headless=headless)
            page = own_ctx.pages[0] if own_ctx.pages else own_ctx.new_page()
        if start_url:
            from .studio import website
            response = page.goto(website(start_url), timeout=25000)
            if response is not None and response.status >= 400:
                return {"ok": False, "detail": f"Page returned HTTP {response.status}.",
                        "steps": steps}

        for step_no in range(1, max_steps + 1):
            elements = page.evaluate(_SNAPSHOT_JS) or []
            history = "; ".join(s["action"] for s in steps) or "none yet"
            prompt = (
                f"GOAL: {clean_goal}\n\nCURRENT PAGE ELEMENTS:\n{_listing(elements)}\n\n"
                f"PREVIOUS ACTIONS: {history}\n\n"
                "Reply with ONLY one JSON object, one of:\n"
                '{"action": "click", "ref": "e0"}\n'
                '{"action": "fill", "ref": "e0", "text": "..."}\n'
                '{"action": "extract"}\n'
                '{"action": "done"}\n'
                "Use refs exactly as listed. Choose done only when the goal is visibly achieved."
            )
            try:
                res = fn(prompt, system="You drive a web browser step by step. "
                                        "Reply with a single JSON action object only.",
                         purpose="chat")
                action_data = _parse_action(str((res or {}).get("content") or ""))
            except Exception as error:  # noqa: BLE001
                return {"ok": False, "detail": f"Browser planner failed: {str(error)[:180]}",
                        "steps": steps}
            if not action_data or "action" not in action_data:
                return {"ok": False, "detail": "Browser planner returned no usable action.",
                        "steps": steps}
            action = str(action_data["action"]).lower()

            if action == "done":
                from .web_tasks import extract_text
                got = extract_text(page.content())
                steps.append({"step": step_no, "action": "done", "success": True})
                return {"ok": True, "detail": f"Goal achieved: {clean_goal}",
                        "text": got["text"][:4000], "title": got["title"], "steps": steps}
            if action == "extract":
                from .web_tasks import extract_text
                got = extract_text(page.content())
                steps.append({"step": step_no, "action": "extract", "success": True})
                return {"ok": True, "detail": "Extracted page text.",
                        "text": got["text"][:4000], "title": got["title"], "steps": steps}
            if action not in ("click", "fill"):
                return {"ok": False,
                        "detail": f"Browser planner returned unsupported action: {action}",
                        "steps": steps}

            ref = str(action_data.get("ref") or "")
            element = next((e for e in elements if e.get("ref") == ref), None)
            if element is None:
                return {"ok": False, "detail": f"Planner chose unknown ref {ref!r}.",
                        "steps": steps}
            if classify_sensitive(element) and not confirm_sensitive:
                return {"ok": False,
                        "detail": f"Refused click/fill on sensitive element {ref} "
                                  f"({element.get('text') or element.get('type')!r}) without confirmation.",
                        "steps": steps}
            if action == "fill" and element.get("password"):
                return {"ok": False, "detail": "Refused to fill a password field.",
                        "steps": steps}
            try:
                locator = page.locator(f"[data-zeno-ref='{ref}']")
                if action == "click":
                    locator.click(timeout=10000)
                else:
                    locator.fill(str(action_data.get("text") or ""), timeout=10000)
            except Exception as error:  # noqa: BLE001
                return {"ok": False, "detail": f"Browser step {action} failed: {str(error)[:200]}",
                        "steps": steps}
            steps.append({"step": step_no, "action": action, "ref": ref, "success": True})
            try:
                page.wait_for_timeout(400)
            except Exception:
                pass

        return {"ok": False,
                "detail": f"Browser agent reached the {max_steps}-step budget without finishing.",
                "steps": steps}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": str(error)[:250], "steps": steps}
    finally:
        if own_ctx is not None:
            try:
                own_ctx.close()
            except Exception:
                pass
        if pw_cm is not None:
            try:
                pw_cm.__exit__(None, None, None)
            except Exception:
                pass
