"""Opt-in daily read checks. Only aggregate counts go into workspace storage."""
from datetime import datetime, timedelta
from functools import partial
import re
import time

from . import app_briefing, app_roundup
from .mail_conversation import result

SOURCES = {
    "orders.yesterday": "Yesterday’s paid orders by creation date",
    "woocommerce.processing": "Processing orders in the latest ten",
    "mail.priority": "Priority mail in the inbox sample",
    "instagram.threads": "Recent Instagram conversations",
}


_FOCUS = re.compile(r"(?:put|show) (mail|email|instagram|orders|sales) first in (?:my |the )?(?:daily )?business brief[.!?]*", re.I)
_KEYS = {"mail":"mail.priority","email":"mail.priority","orders":"woocommerce.processing",
         "sales":"orders.yesterday","instagram":"instagram.threads"}


def focus_request(text):
    return _FOCUS.fullmatch(text.strip())


def set_focus(memory, match):
    rev, state = memory.business_brief()
    key = _KEYS[match[1].lower()]
    if key not in state.get("sources", []):
        return result("Select that source in Extensions → Daily business brief first.",
                      "clarify", operation="brief.focus")
    if state.get("status") == "running":
        return result("A check is running. Try again after it finishes.", "clarify", operation="brief.focus")
    state["focus"] = key
    if not memory.save_business_brief(rev, state):
        return result("The schedule changed. Try again.", "failed", operation="brief.focus")
    return result(f"I’ll start your brief with {SOURCES[key].lower()}.", operation="brief.focus")


def requested(text):
    return bool(re.fullmatch(r"(?:(?:show|read|get)(?: me)? |what changed (?:in|since) )?(?:my |the )?(?:last |daily )?business brief[?.!]*",
                             text.strip(), re.I))


def search_request(line):
    return re.fullmatch(r"(?:please )?(?:find|look up|search for) (.+?) across (?:my |the )?(?:brief sources|apps)[?.!]*",
                        line.strip(), re.I)


def _linked_notes(book, term):
    """Use active, explicitly linked notes only. Never infer a link from similar wording."""
    from .conversation import private_input
    from .private_text import mask_secrets
    names, lines = [term], []
    if book is None:
        return names, lines
    for note in book.recall(term, limit=20, status="active"):
        if note["title"].casefold() != term.casefold():
            continue
        for child in book.neighbors(note["id"], limit=20):
            title = child["title"]
            if (child["status"] != "active" or title in names or not 3 <= len(title) <= 90
                    or not title.isprintable() or not any(c.isalnum() for c in title)
                    or private_input(title) or mask_secrets(title) != title):
                continue
            names.append(title)
            lines.append(f'{term} ↔ {title} · notes #{note["id"]} and #{child["id"]}')
            if len(lines) >= 5:
                return names, lines
    return names, lines


def search(memory, term, book=None):
    """Filter on this PC. The search phrase never goes to a provider."""
    from .conversation import private_input
    from .private_text import mask_secrets
    def reply(text, status, **kwargs):
        return result(text, status, operation="brief.search", **kwargs)
    term = term.strip()
    if not 3 <= len(term) <= 90 or not any(c.isalnum() for c in term) or private_input(term) or mask_secrets(term) != term:
        return reply("Choose a project or customer name without credentials.", "clarify")
    rev, state = memory.business_brief()
    keys = state.get("sources")
    if not keys:
        return reply("Choose the app samples in Extensions → Daily business brief first.", "clarify")
    scope = _scope(keys)
    if state.get("scope", scope) != scope:
        return reply("Check the changed account and refresh the brief before searching.", "clarify")
    values, _ = app_briefing.collect({k:partial(app_roundup._run, k) for k in keys})
    if scope != _scope(keys) or rev != memory.business_brief()[0]:
        return reply("Your sources changed during the search. Run it again.", "failed")
    names, links = _linked_notes(book,term)
    needle = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)", re.I)
    def select(lines):
        return [mask_secrets(s.strip())[:240] for s in lines
                if needle.search(s) and not private_input(s)][:5]
    facts = select(dict.fromkeys(r["text"] for name in names for r in memory.recall(name, limit=50)))
    groups = ["Second Brain links\n" + "\n".join(links)] if links else []
    if facts:
        groups.append("Saved memory\n" + "\n".join(facts))
    missing = []
    for key in sorted(keys, key=lambda k:k != state.get("focus")):
        value = values.get(key)
        if getattr(value, "status", "") != "done":
            missing.append(SOURCES[key])
            continue
        hits = select(str(value).splitlines())
        if hits:
            groups.append(SOURCES[key] + "\n" + "\n".join(hits))
    summary = f"{len(groups)} source{'s' if len(groups)!=1 else ''} matched in saved memory and the selected app samples."
    if missing:
        summary += " Unavailable · " + ", ".join(missing) + "."
    status = "done" if not missing else "partial" if groups or len(missing)<len(keys) else "failed"
    return reply("\n\n".join([summary,*groups]), status, spoken=summary, count=len(groups))


def _scope(keys):
    from .app_watch import _accounts, _digest
    accounts = _accounts()
    slots = {"orders":"orders","woocommerce":"orders","mail":"mail","instagram":"instagram"}
    return _digest({k:accounts.get(slots[k.split(".")[0]]) for k in keys})


def _changes(state):
    previous = state.get("previous", {})
    values = state.get("results", {})
    return {key: values[key]-old for key,old in previous.get("counts", {}).items()
            if type(old) is int and type(values.get(key)) is int and old != values[key]}


def _signals(state):
    """Require three consecutive comparable samples. Missing values break a trend."""
    history = state.get("history", [])
    if len(history) != 2:
        return
    day = datetime.fromisoformat(state["day"])
    if [s["day"] for s in history] != [(day-timedelta(days=i)).date().isoformat() for i in (2,1)]:
        return
    actions = {"mail.priority":"Review priority mail before it builds up.",
               "woocommerce.processing":"Check the oldest processing orders.",
               "instagram.threads":"Check for conversations awaiting a reply.",
               "orders.yesterday":"Check stock against demand."}
    for key in state["sources"]:
        values = [item["counts"].get(key) for item in history] + [state["results"].get(key)]
        if all(type(v) is int for v in values) and values[0] < values[1] < values[2]:
            yield f"{SOURCES[key]} rose over three days ({' → '.join(map(str,values))}). {actions[key]}"


_PAUSED = object()


def run(memory, *, manual=False, now=None):
    rev, state = memory.business_brief()
    if not state or memory.automation_paused():
        return None
    import copy
    now = now or datetime.now()
    day, clock = now.date().isoformat(), now.strftime("%H:%M")
    stamp = time.time()
    same_day = day == state.get("day")
    abandoned = state.get("status") == "running"
    if abandoned and stamp < state.get("lease", 0):
        return None
    if day < state.get("day", ""):
        return None
    retry = same_day and (abandoned or state.get("status") in ("partial", "failed"))
    if not manual:
        if clock < state["at"]:
            return None
        if same_day and (not retry or state.get("attempts", 0) >= 2
                         or (not abandoned and stamp < state.get("next_check", 0))):
            return None
    orig_state = copy.deepcopy(state)
    orig_state.pop("lease", None)
    scope = _scope(state["sources"])
    if state.get("scope") != scope:
        for key in ("previous","results","times","notice","history"):
            state.pop(key, None)
        retry = False
    elif not same_day and state.get("results"):
        state["previous"] = dict(day=state["day"], counts=state["results"])
        state["history"] = [*state.get("history", [])[-1:],state["previous"]]
    state["scope"] = scope
    previous = state.get("results", {}) if retry else {}
    remaining = [k for k in state["sources"] if k in SOURCES and previous.get(k) is None]
    state.update(day=day, checked=clock, status="running", results=previous,
                 times=state.get("times", {}) if retry else {},
                 attempts=state.get("attempts", 0)+1 if retry else 1, lease=stamp+120)
    if not memory.save_business_brief(rev, state):
        return None

    def read(key):
        if memory.automation_paused():
            return _PAUSED
        return app_roundup._run(key)

    checks = {k: partial(read, k) for k in remaining}
    try:
        values, _ = app_briefing.collect(checks)
    except Exception:
        values = {}
    if memory.automation_paused() or any(v is _PAUSED for v in values.values()):
        memory.save_business_brief(rev + 1, orig_state)
        return None
    scope_changed = scope != _scope(state["sources"])
    if scope_changed:
        values = {}
        state["results"] = {k:None for k in state["sources"]}
        state.pop("previous", None)
        state.pop("history", None)
        state.pop("notice", None)
    for key in checks:
        item = values.get(key)
        count = item.trace.get("items") if item is not None else None
        success = getattr(item, "status", "") == "done" and type(count) is int and count >= 0
        state["results"][key] = count if success else None
        state["times"][key] = clock
    passed = sum(v is not None for v in state["results"].values())
    state.pop("lease", None)
    state["next_check"] = stamp + 300
    state["status"] = "done" if passed and passed == len(state["sources"]) else "partial" if passed else "failed"
    if (not scope_changed and state.get("alerts") and state.get("sent") != day and
            (state["status"] != "done" or any(delta > 0 for delta in _changes(state).values()))):
        state["notice"] = day
    else:
        state.pop("notice", None)
    save_state = memory.save_business_brief(rev + 1, state, require_unpaused=True, return_status=True)
    if save_state == "paused":
        memory.save_business_brief(rev + 1, orig_state)
        return None
    if save_state != "saved":
        return None
    return state["status"]


def answer(memory):
    _, state = memory.business_brief()
    if not state:
        return result("Set a daily business brief in Extensions first.", "clarify", operation="brief.read")
    rows = state.get("results", {})
    if rows and state.get("scope") != _scope(state["sources"]):
        return result("An app connection changed. Check your selected sources and run the brief again.",
                      "clarify", operation="brief.read")
    if state.get("status") == "running" and time.time() >= state.get("lease", 0):
        return result("The last check was interrupted. Retry in Extensions.", "failed", operation="brief.read")
    if not rows or state.get("status") == "running":
        text = ("Checking your selected apps." if state.get("status") == "running"
                else f"Your first check is scheduled for {state['at']} local time.")
        return result(text, "clarify", operation="brief.read")
    lines = [f"Business brief · {state['day']} · local time."]
    changes = _changes(state)
    for key in sorted(rows, key=lambda k:k != state.get("focus")):
        val = rows[key]
        at = state.get("times", {}).get(key, state["checked"])
        delta = f" ({changes[key]:+d} vs {state['previous']['day']})" if key in changes else ""
        lines.append(f"{at} · {SOURCES[key]} · {val if val is not None else 'unverified. Check Apps'}{delta}.")
    previous = state.get("previous", {}).get("counts", {})
    if not changes and state.get("previous") and state.get("status") == "done":
        if any(type(previous.get(k)) is int for k in rows):
            lines.append("No changes among comparable counts.")
        else:
            lines.append("The previous check had no verified counts to compare.")
    elif not state.get("previous"):
        lines.append("No earlier daily snapshot to compare yet.")
    lines.extend(_signals(state))
    return result("\n".join(lines), state["status"], operation="brief.read",
                  count=sum(v is not None for v in rows.values()))


def _owner(gateway):
    owner = getattr(getattr(gateway, "companion", None), "owner", None)
    if owner and gateway.tls and (gateway.registry.get(owner) or {}).get("tier") in ("control","dangerous"):
        return owner
    return None


def notify(memory, gateway, *, now=None):
    """At most one generic notice per local day. Keep an offline notice for the paired owner."""
    from .connect.protocol import build
    from .app_watch import _digest
    rev, state = memory.business_brief()
    day = state.get("notice")
    if not day or not state.get("alerts") or state.get("status") == "running" or memory.automation_paused():
        return False
    moment = now or datetime.now()
    if state.get("nights") and not 8 <= moment.hour < 22:
        return False
    owner = _owner(gateway)
    if (not owner or _digest(owner) != state.get("recipient") or owner not in gateway.status()["online"]
            or state.get("scope") != _scope(state["sources"])):
        return False
    claimed = dict(state, sent=day)
    claimed.pop("notice")
    if not memory.save_business_brief(rev, claimed):
        return False
    pushed = False
    try:
        if _owner(gateway) == owner and not memory.automation_paused():
            pushed = bool(gateway.push(owner, build(
                "notice", {"text": "Your business brief needs attention. Ask 'What changed in my business brief?'."})))
    except Exception:
        pushed = False
    if pushed:
        return True
    memory.save_business_brief(rev + 1, state)
    return False


def operate(memory, body, gateway=None):
    rev, state = memory.business_brief()
    action = body["action"]
    if action == "brief-save":
        at, keys = body.get("at"), body.get("sources")
        if not isinstance(at, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at):
            raise ValueError("Choose a local time.")
        if (not isinstance(keys, list) or not 1 <= len(keys) <= len(SOURCES)
                or any(type(k) is not str or k not in SOURCES for k in keys) or len(set(keys)) != len(keys)):
            raise ValueError("Choose one or more available sources.")
        if state.get("status") == "running" and time.time() < state.get("lease", 0):
            raise ValueError("Wait for the current check or turn it off first.")
        new = dict(state, at=at) if keys == state.get("sources") and state.get("status") != "running" else dict(at=at, sources=keys)
        if "nights" in body:
            if type(body["nights"]) is not bool:
                raise ValueError("Choose quiet hours on or off.")
            new["nights"] = body["nights"]
        elif "nights" in state:
            new["nights"] = bool(state["nights"])
        if body.get("alerts") is True:
            from .app_watch import _digest
            owner = _owner(gateway)
            if not owner or owner not in gateway.status()["online"]:
                raise ValueError("Connect the owner phone with Device controls and Allow reviews & calls first.")
            if new.get("recipient") != _digest(owner):
                new.pop("notice", None)
            new.update(alerts=True, recipient=_digest(owner))
        else:
            for key in ("recipient","alerts","notice"):
                new.pop(key, None)
        if not memory.save_business_brief(rev, new):
            raise ValueError("The schedule changed. Refresh and try again.")
    elif action == "brief-off":
        if not memory.save_business_brief(rev, {}):
            raise ValueError("The schedule changed. Refresh and try again.")
    elif action == "brief-run":
        if not run(memory, manual=True):
            raise ValueError("Check your schedule, automation pause or a check in progress.")
    _, state = memory.business_brief()
    if state.get("status") == "running" and time.time() >= state.get("lease", 0):
        state["status"] = "interrupted"
    public = {k:state[k] for k in ("at","sources","status","checked","day","focus","alerts","nights") if k in state}
    if state.get("results") and state.get("scope") == _scope(state["sources"]):
        public["results"] = state["results"]
    if state.get("alerts"):
        public["notice_pending"] = bool(state.get("notice"))
    return dict(options=SOURCES, schedule=public, paused=memory.automation_paused(),
                message=str(answer(memory)) if state else "Daily checks are off.")
