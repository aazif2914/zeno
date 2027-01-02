"""Explicit navigation. Bind exact targets to a one-use review and observe each change."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import threading
import time
from urllib.parse import urlsplit

from .actions import ActionResult
from .mail_conversation import result
from .private_text import mask_secrets
from .verification import normalize, visible_change

_LOCK = threading.Lock()
_START = re.compile(r"^(?:please |can you |could you )?(?:on|in) (?:my |the )?"
                    r"(phone|android|browser|https?://[^\s,]+)(?:,\s*|\s+)(.*)$", re.I)
_UNSAFE = re.compile(r"\b(?:delete|remove|send|pay|checkout|transfer|buy|purchase|order now|"
                     r"publish|save|install|authorize|allow|accept|confirm|submit|subscribe|"
                     r"password|sign in|log in|approve|refund|reset|erase|logout|sign out)\b", re.I)
_EXAMPLE = ("Try “On my phone, open Network and verify Network settings” or "
            "“On https://example.org, open Help and verify Help center”.")


def history_requested(line):
    return bool(re.fullmatch(r"(?:show (?:my )?(?:recent |last )?(?:verified tasks|task results)|"
                             r"what did you verify|why did (?:that|the last task) stop)[?.!]*", line.strip(), re.I))


def history(memory):
    rows = memory.desktop_receipts()
    if not rows:
        return result("No desktop or navigation reviews yet.", operation="navigation.history")
    states = {"pending":"Waiting for review in Inbox.", "executing":"Still running.",
              "approved":"Approved. Waiting for execution."}
    lines = [f"#{r['id']} · {r['status']} · {r['output'] or states.get(r['status'], 'Check Inbox.')}"
             for r in rows]
    return result("\n".join(lines), operation="navigation.history", count=len(rows),
                  spoken=f"Your latest task is {rows[0]['status']}. I’ve shown the details here.")


def requested(line):
    match = _START.fullmatch(line.strip())
    return bool(match and (re.match(r"(?:open|tap|follow|click|go to)\b", match[2], re.I)
                           or re.search(r"\bverify\b", match[2], re.I)))


def _url(value):
    from .studio import website
    target = website(value)
    parsed = urlsplit(target)
    if (parsed.scheme != "https" or parsed.query or parsed.fragment or parsed.port not in (None, 443)
            or not parsed.netloc.isascii() or mask_secrets(target) != target or _UNSAFE.search(parsed.path)):
        raise ValueError("Use a plain HTTPS page address without private links or account actions.")
    return target


def _steps(pairs):
    from .conversation import private_input
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 3:
        raise ValueError("Use one to three navigation steps.")
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(_EXAMPLE)
        for label in pair:
            if (not isinstance(label, str) or not 1 <= len(label) <= 80 or not label.isprintable()
                    or not normalize(label) or private_input(label) or mask_secrets(label) != label
                    or re.search(r"[<>;|]|\bthen\b", label, re.I)):
                raise ValueError("Use clear labels without extra instructions or credentials.")
        if _UNSAFE.search(pair[0]):
            raise ValueError("Only navigation is supported. Use a dedicated app action for changes.")
        numbers = re.findall(r"\d+", pair[0])
        if numbers and numbers != re.findall(r"\d+", pair[1]):
            raise ValueError("Include the same item number in the expected heading.")
    return pairs


def _phone(brain):
    gateway = getattr(brain, "connect_gateway", None)
    owner = getattr(getattr(gateway, "companion", None), "owner", "")
    if not owner or not gateway.tls or owner not in gateway.status()["online"]:
        raise ValueError("Open Zeno Connect, pair your phone securely and enable Allow reviews & calls.")
    device = gateway.registry.get(owner)
    if not device or device.get("tier") != "dangerous":
        raise ValueError("In Zeno Connect, select Advanced controls for your phone. Enable Android accessibility.")
    return owner


def request(brain, line):
    match = _START.fullmatch(line.strip().rstrip(" .!?"))
    try:
        if not match:
            raise ValueError(_EXAMPLE)
        name, commands = match.groups()
        if name.lower() == "browser":
            url = re.fullmatch(r"(?:on |at )?(https?://[^\s,]+)(?:,\s*|\s+)(.*)", commands, re.I)
            if not url:
                raise ValueError(_EXAMPLE)
            name, commands = url.groups()
        pairs = []
        for clause in re.split(r",?\s+(?:and )?then\s+", commands, flags=re.I):
            m = re.fullmatch(r"(?:open|tap|follow|click|go to) (.+?),?\s+(?:and )?"
                             r"(?:verify|wait for|confirm) (.+)", clause, re.I)
            if not m:
                raise ValueError(_EXAMPLE)
            pairs.append([value.strip(' “”"') for value in m.groups()])
        _steps(pairs)
        phone = name.lower() in ("phone", "android")
        target = _phone(brain) if phone else _url(name)
        title = ("Owner phone · Read the current screen and tap the named controls." if phone
                 else f"Isolated browser · Follow same-site links starting at {target}")
        detail = "\n".join([title, *(f'{i}. Open “{a}” and verify “{b}”'
                                    for i, (a,b) in enumerate(pairs, 1)),
                            "Expires in two minutes. Stop at the first unverified result."])
        data = dict(target=target, surface="phone" if phone else "browser",
                    steps=pairs, expires=time.time()+120)
        pending = brain._request_approval("navigation_task", detail, data)
        reply = result(str(pending), pending.status, operation="navigation.review",
                       spoken="The steps are ready to review in Inbox.")
        reply.approval_id = pending.approval_id
        return reply
    except ValueError as error:
        return result(str(error), "clarify", operation="navigation.review")


@dataclass
class Review:
    brain: object
    target: str
    pairs: list
    expires: float
    verified: list = field(default_factory=list)
    attempted: bool = False

    def check(self):
        if self.brain.memory.automation_paused() or time.time() >= self.expires:
            raise ValueError("Paused or expired. Review a new request.")

    def finish(self):
        if len(self.verified) != len(self.pairs):
            raise ValueError("The final destination is unverified.")
        return {"ok": True, "verified": self.verified}


def execute(brain, data):
    if not _LOCK.acquire(blocking=False):
        return ActionResult("Another navigation task is active. No new steps started.", "failed")
    job = None
    try:
        job = Review(brain, data["target"], _steps(data["steps"]), data["expires"])
        job.check()
        if data["surface"] == "phone" and job.target == _phone(brain):
            from .connect.autopilot import run_autopilot
            outcome = run_autopilot(brain.connect_gateway, job.target, job.pairs[-1][1],
                                    approval_granted=True, reviewed=job)
        elif data["surface"] == "browser" and job.target == _url(job.target):
            from .browser_agent import run_browser_task
            outcome = run_browser_task(job.pairs[-1][1], reviewed=job)
        else:
            raise ValueError("The approved device changed. Request a fresh review.")
        if outcome.get("ok") is not True or job.verified != [p[1] for p in job.pairs]:
            raise ValueError("The final heading was not verified.")
        return ActionResult(f"Verified {len(job.pairs)}/{len(job.pairs)} · " + " → ".join(job.verified), "done")
    except Exception as error:
        message = str(error) if type(error) is ValueError else "The app stopped responding. Check the screen."
        count = len(job.verified) if job else 0
        status = "partial" if job and (count or job.attempted) else "failed"
        return ActionResult(f"Verified {count} steps. {message} No steps will be replayed.", status)
    finally:
        _LOCK.release()


def _wait(job, read, before, expected):
    limit = time.monotonic() + 4
    seen = False
    while time.monotonic() < limit:
        job.check()
        visible = visible_change(before, read(), expected)
        if visible and seen:
            job.verified.append(expected)
            return
        seen = visible
        time.sleep(.18)
    raise ValueError(f"I couldn't verify “{expected}”. Check the destination before retrying.")


def _ensure_new(before, expected):
    if normalize(expected) in map(normalize, before):
        raise ValueError("That result is already visible. No new action was taken.")


def browser_route(job):
    """Follow explicitly approved same-origin document links in a disposable browser."""
    from playwright.sync_api import sync_playwright
    from .web_tasks import chrome_executable
    from .browser_agent import page_labels
    origin = urlsplit(job.target).hostname
    pending = current_url = None
    blocked = False

    def permitted(url):
        try:
            return urlsplit(_url(url)).hostname == origin
        except ValueError:
            return False

    def guard(route):
        nonlocal pending, blocked
        req = route.request
        if req.resource_type == "document":
            if req.url != pending or req.frame != page.main_frame:
                blocked = True
                route.abort()
                return
            pending = None
        if (req.method == "GET" and req.resource_type in ("document","stylesheet")
                and permitted(req.url) and req.frame == page.main_frame):
            response = route.fetch(max_redirects=0, timeout=6000)
            if response.status == 200:
                route.fulfill(response=response)
            else:
                route.abort()
        else:
            route.abort()

    def visit(url):
        nonlocal pending, current_url
        job.check()
        pending = current_url = page.evaluate("url => new URL(url).href", url)
        try:
            response = page.goto(current_url, wait_until="domcontentloaded", timeout=8000)
        finally:
            pending = None
        if not response or not response.ok or page.url != current_url or blocked:
            raise ValueError("The approved page did not load.")

    def labels():
        result = page_labels(page)
        if page.url != current_url or blocked:
            raise ValueError("Unexpected navigation stopped the task.")
        return result

    with sync_playwright() as pw:
        exe = chrome_executable()
        browser = pw.chromium.launch(headless=True, **({"executable_path":exe} if exe else {"channel":"chrome"}))
        try:
            page = browser.new_page(java_script_enabled=False, accept_downloads=False, service_workers="block")
            page.set_default_timeout(3000)
            page.route("**/*", guard)
            visit(job.target)
            for label, expected in job.pairs:
                before = labels()
                _ensure_new(before, expected)
                link = page.get_by_role("link", name=label, exact=True)
                if link.count() != 1 or not link.is_visible() or link.get_attribute("download") is not None:
                    raise ValueError("I need one visible, exact link on a static page.")
                href = link.evaluate("el => el.href")
                if not href or not permitted(href):
                    raise ValueError("The link leaves the approved site or contains an unsupported address.")
                job.attempted = True
                visit(href)
                _wait(job, labels, before, expected)
            return job.finish()
        finally:
            browser.close()


def phone_route(job, gateway, device_id):
    package = None
    window = None
    def command(action, params):
        job.check()
        if gateway is not job.brain.connect_gateway or _phone(job.brain) != device_id:
            raise ValueError("Phone access changed. Request a fresh review.")
        response = gateway.execute(device_id, action, params, approval_granted=True, timeout=4)
        if response.get("success") is not True:
            raise ValueError("Check the phone and Android accessibility permission.")
        return response.get("data") or {}

    def screen():
        nonlocal package, window
        state = command("ui_dump", {})
        if state.get("unavailable") or state.get("password_present") or not state.get("nodes"):
            raise ValueError("Unlock your phone and leave any password screen before trying again.")
        if not state.get("package") or type(state.get("window_id")) is not int or state["window_id"] < 0:
            raise ValueError("Update Zeno Connect on Android to enable verified navigation.")
        if package is not None and state["package"] != package:
            raise ValueError("The phone switched apps. Check it before retrying.")
        package, window = state["package"], state["window_id"]
        return [n for n in state["nodes"] if not n.get("password") and n.get("visible") is True
                and len(n.get("bounds", [])) == 4 and n["bounds"][2] > n["bounds"][0] >= 0
                and n["bounds"][3] > n["bounds"][1] >= 0]

    def labels(nodes):
        return [n.get("text","") for n in nodes if not n.get("clickable")
                and not n.get("focused") and "EditText" not in n.get("class_name","")]

    def control(nodes, label):
        found = [n for n in nodes if n.get("clickable") and n.get("enabled") is True
                 and normalize(n.get("text")) == normalize(label)]
        if len(found) != 1:
            raise ValueError("I need exactly one matching phone control. Leave the target app open.")
        return found[0]["bounds"], found[0]["text"]

    for label, expected in job.pairs:
        nodes = screen()
        approved_window = window
        before = labels(nodes)
        if job.verified and sum(normalize(s)==normalize(job.verified[-1]) for s in before) != 1:
            raise ValueError("The previous phone destination changed. No further taps were sent.")
        _ensure_new(before, expected)
        bounds, text = control(nodes, label)
        fresh = screen()
        _ensure_new(labels(fresh), expected)
        if window != approved_window or control(fresh, label) != (bounds, text) or labels(fresh) != before:
            raise ValueError("The screen changed before the tap. Please review again.")
        left, top, right, bottom = bounds
        job.attempted = True
        receipt = command("ui_tap", {"x":(left+right)//2, "y":(top+bottom)//2, "label":text,
                                     "window_id":window, "package":package})
        if receipt.get("reviewed") is not True:
            raise ValueError("The phone did not confirm the named action.")
        _wait(job, lambda: labels(screen()), before, expected)
    return job.finish()
