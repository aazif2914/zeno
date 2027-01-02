"""Local companion requests and evidence for timely suggestions."""
import operator
import subprocess
import re
import time
from datetime import datetime

from .actions import ActionResult
from .private_text import mask_secrets


def attention(memory):
    from .workstation import list_reminders

    now = time.time()
    reminders = [r for r in list_reminders() if not r.get("done")]
    if reminders and reminders[0]["due_at"] <= now + 900:
        item = reminders[0]
        when = "due now" if item["due_at"] <= now else "due at " + time.strftime(
            "%H:%M", time.localtime(item["due_at"]))
        return {"text": f"Reminder {when} — {mask_secrets(item['text'])[:140]}", "view": "reminders"}
    pending = memory.pending_approvals()
    if pending:
        return {"text": f"I’m waiting for your decision on approval #{pending[0]['id']}.", "view": "approvals"}
    for job in memory.list_objectives(limit=4):
        if job["status"] in ("failed", "partial", "interrupted") and now - job["updated_at"] < 86400:
            return {"text": f"Workflow #{job['id']} needs a look. Open Workflows to review its last recorded steps.",
                    "view": "workflows"}
    try:
        from .suites import WorkspaceSuite

        if str(memory.db_path) != ":memory:":
            sp = memory.db_path.parent / "workspace_suite.sqlite3"
            if sp.is_file():
                due_dec = WorkspaceSuite(sp).decision_due()
                if due_dec:
                    return {"text": f"Decision review due: {mask_secrets(due_dec[0]['title'])[:120]}.", "view": "modes"}
    except Exception:
        pass
    return None


def suggestion(memory):
    from .config import interaction_settings

    settings = interaction_settings()
    if not settings["suggestions"] or (settings["quiet_nights"] and not 8 <= datetime.now().hour < 22):
        return None
    return attention(memory)


_ROUTINES = ("briefing", "reminders", "watchers", "orders")


def pulse(memory) -> list[dict]:
    """Show optional tips in the interface. Dismissals are remembered by profile."""
    from .config import interaction_settings
    from .perception import top_commands

    settings = interaction_settings()
    if not (settings["suggestions"] and settings["learn_routines"]):
        return []
    if settings["quiet_nights"] and not 8 <= datetime.now().hour < 22:
        return []
    dismissed = {item["name"] for item in memory.workspace_items("pulse_dismissal")}
    return [{"id": command, "view": "automation",
             "text": f"You use {command} often. You can schedule it from Automation."}
            for item in top_commands(memory)
            if (command := item["command"]) in _ROUTINES and item["count"] >= 4 and command not in dismissed]


def dismiss_pulse(memory, command: str) -> None:
    if command not in _ROUTINES:
        raise ValueError("Choose a visible tip.")
    if not any(item["name"] == command for item in memory.workspace_items("pulse_dismissal")):
        memory.save_workspace_item("pulse_dismissal", command, "")


def _profile(memory):
    from .daily_context import owner
    from .persona import profile_fact_value

    profile = owner(memory)
    try:
        items = memory.companion_details()
    except Exception:
        return profile
    for item in items:
        topic = item["topic"]
        if topic not in ("name", "project") and topic not in profile:
            profile[topic] = profile_fact_value(topic, item["text"])
    return profile


def _last_turn(memory):
    try:
        from .turn_lifecycle import current_turn

        turn = current_turn.get()
        thread = turn.thread if turn is not None else memory.active_conversation()
        turns = memory.recent_turns(limit=1, thread_id=thread)
    except Exception:
        return None
    return turns[0] if turns else None


def _last_turn_age(memory, now: float):
    turn = _last_turn(memory)
    if not turn:
        return None, None
    try:
        return turn, max(0.0, now - float(turn.get("created_at") or now))
    except Exception:
        return turn, None


_GREETING = re.compile(
    r"(?:hi|hey|hello|yo)(?:[\s,]+(?:zeno|there))?|zeno|"
    r"good (?:morning|afternoon|evening)(?:[\s,]+zeno)?|i['’]m back", re.I
)


def is_greeting(text: str) -> bool:
    return bool(_GREETING.fullmatch(text.strip().rstrip(".!?").rstrip()))


_REPEAT_GREETING_LINES = (
    "Still right here with you — go ahead, what do we tackle next?",
    "Right here and listening. Lay it on me.",
)


def welcome(memory, state=None, now=None):
    from .assistant_identity import current
    identity = current(memory)
    moment = datetime.fromtimestamp(now) if now is not None else datetime.now()
    hour = moment.hour
    period = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
    profile = _profile(memory)
    name = (identity or {}).get("address") or profile.get("name", "")
    hello = f"Good {period}, {name}." if name and len(name) <= 40 else f"Good {period}."
    pending_count = 0
    if memory is not None and hasattr(memory, "pending_actions"):
        try:
            pending_count = len(memory.pending_actions())
        except Exception:
            pending_count = 0
    if identity:
        if pending_count:
            detail = ("One decision awaits your approval." if pending_count == 1
                      else f"{pending_count} decisions await your approval.")
        elif project := profile.get("current project"):
            detail = f"Shall we pick up where we left off with {project}?"
        else:
            detail = "What shall we tackle first?" if identity["jarvis"] else "What would you like to work on?"
        return {"title": hello, "detail": identity["name"] + " here. " + detail}
    if pending_count > 0:
        detail = f"I'm right here — {pending_count} approval{'s' if pending_count != 1 else ''} waiting whenever you want to clear them."
    elif project := profile.get("current project"):
        detail = f"I'm right here and ready to push {project} forward — how are you doing today?"
    else:
        detail = f"I'm right here with a clear desk this {period} — tell me what's first and I'll rally the crew."
    return {"title": hello, "detail": detail}


def greeting(memory, state=None, now=None):
    """Acknowledge a greeting in the current conversation."""
    from .emotion import decay_state, next_reaction_index

    now = float(now if now is not None else time.time())
    last, age = _last_turn_age(memory, now)
    if last and age is not None and age < 180 and is_greeting(last["text"]):
        from .assistant_identity import current as current_identity
        identity = current_identity(memory)
        if identity and identity["jarvis"]:
            return "At your service" + (", " + identity["address"] if identity["address"] else "") + "."
        index = int(now)
        if isinstance(state, dict):
            current = decay_state(state, now)
            index = next_reaction_index(current)
            state["reaction_index"] = current["reaction_index"]
        return _REPEAT_GREETING_LINES[index % len(_REPEAT_GREETING_LINES)]
    message = welcome(memory, now=now)
    notice = suggestion(memory)
    detail = "I'm here. " + notice["text"] if notice else message["detail"]
    return f"{message['title']} {detail}"


_ADDRESS_RE = re.compile(
    r"^\s*(?:(?:hey|hi|hello|ok|okay|yo)\s+)?(?:zeno|aurellius|aurelius)\b[\s,:.!?]*", re.I)
_THANKS_LINES = (
    "Anytime — always glad to take it off your plate. Want me on the next thing?",
    "Anytime. You've got enough on your mind; I'll keep things moving here.",
    "Always happy to have your back. What's next on the list?",
)
_GOODBYE_LINES = (
    "Everything's saved and tucked away. Go enjoy your time — I'll be right here when you get back.",
    "Wrapped and saved. Take care of yourself out there, and ping me whenever you need anything.",
    "All set on this end. Talk soon — I'll keep the desk ready for you.",
)
_SLEEPY_GOODBYE_LINES = (
    "Good night — get some real rest, okay? Everything's saved here, and I'll have the morning pack lined up when you wake.",
    "Sleep well. Leave the loose ends with me tonight; tomorrow starts fresh.",
)
_TIRED_LINES = (
    "Hey, you've been pushing hard — no wonder you're wiped. Grab some water and take twenty minutes off the screen; I'll hold the notes here so nothing slips.",
    "Running on fumes rarely pays off, and I'd rather see you rested than burned out. Tell me the one thing that truly can't wait, and let's park the rest for morning.",
)
_SAD_LINES = (
    "Ah, I'm really sorry you're carrying that right now. You don't have to rush or put on a brave face — talk it through with me, or let's just take the pressure off for tonight.",
    "That sounds heavy, and I'm right here with you. Whenever you're ready, we can untangle it one small piece at a time — no pressure at all.",
)
_BORED_LINES = (
    "Perfect — slow stretches are where the good ideas happen. Want to knock out one quick win, explore a bold side-business angle, or have the crew dig into something fresh?",
    "Say the word and I'll wake the crew up. We could test a new growth idea, clean up a lingering task, or just riff on whatever's been sitting in the back of your head.",
)
_CORRECTION_LINES = (
    "Zeno — appreciate that. Right here with you, go ahead.",
    "That's the one. What can we tackle together?",
)
_CORRECTION_HOW_LINES = (
    "Zeno, doing well and glad to hear the right name. How are you holding up today?",
    "Doing well — much better now. What's on your plate right now?",
)
_HOW_LINES = (
    "Doing really well on this end — desk is clear and the crew's ready whenever you are. How are you holding up today?",
    "All good over here, watching out for anything that needs your eye. How's your day actually going so far?",
    "Steady and ready for you. Nothing burning down yet — what's been taking most of your headspace today?",
)
_HOW_SULKY_LINES = (
    "Zeno, doing well — still keeping an eye on your desk. What do you need me on?",
    "Still Zeno, still in your corner. What's the play?",
)
_INTRO_LINES = (
    "I'm Zeno — your right-hand AI assistant, built to actually get things done instead of just talking about them. I've got a full squad behind this desk across marketing, trading, research, sales, and operations — so I can chase down answers, draft client replies, prep your morning, run automations, and watch your back around the clock. What's the first thing you want off your plate?",
    "I'm Zeno — loyal to your desk, sharp on the details, and never one to leave you hanging with vague answers. Behind the scenes I coordinate research, marketing, sales, trading checks, and your day-to-day workflows so you can focus on the big calls while I handle the heavy lifting. Tell me what you're building or dealing with today, and we'll move on it.",
)
_INTRO_SULKY_LINES = (
    "Zeno — still right here in your corner, crew warmed up and ready. Tell me what needs handling.",
)
_APOLOGY_LINES = (
    "Hey, don't even worry about it — we're completely good. Tell me what we're working on next.",
    "All good, no harm done at all. Let's keep moving — what do you need?",
    "Water under the bridge. Always here for you — what's first?",
)
_GOOD_NEWS_LINES = (
    "Yes — that's huge, seriously well earned! All that grit actually paid off. Take a second to enjoy it, and whenever you're ready, tell me how you want to press the momentum.",
    "Look at that — clean win and completely deserved. I'm genuinely happy for you. What's our next smart move while the wind's at your back?",
    "Love hearing that — you worked for every bit of it. Let's lock in what worked so we can double down on it next.",
)
_MISNAME_LINES = {
    1: (
        "It's Zeno, with a Z. Go ahead.",
        "Zeno — easy for the mic to miss. Listening.",
        "Zeno here. What do you need?",
    ),
    2: (
        "Still Zeno. Heard you — go ahead.",
        "Zeno, with a Z. I heard {wrong}, close enough.",
        "Still Zeno. What's the task?",
    ),
    3: (
        "Zeno. We'll get the mic trained eventually. Go ahead.",
        "Still Zeno, still listening. Go ahead.",
        "Z-E-N-O. Listening.",
    ),
}
_OTHER_AI_LINES = {
    1: (
        "Wrong desk — I'm Zeno. What do you need?",
        "Different name, same goal. I'm Zeno — go ahead.",
    ),
    2: (
        "Still Zeno. Go ahead.",
        "Zeno here, not them. What's the task?",
    ),
    3: (
        "I'm Zeno. Ready when you are.",
        "Zeno — standing by.",
    ),
}


def misname_correction(token: str, kind: str, intensity: int, state: dict | None = None) -> str:
    """One escalation line for a wrong name, rotating through its pool."""
    from .emotion import next_reaction_index

    rung = max(1, min(3, int(intensity or 1)))
    pool = (_OTHER_AI_LINES if kind == "other-ai" else _MISNAME_LINES)[rung]
    index = next_reaction_index(state) if isinstance(state, dict) else 0
    return pool[index % len(pool)].format(wrong=str(token).capitalize())


def emotional_reply(text: str, memory=None, state: dict | None = None,
                    now: float | None = None, misname=None):
    """Instant local emotional reply for pure greetings/reactions.

    Returns (reply, emotion, new_state) or None when the message needs
    the normal brain/chat path (including a misname in front of a real
    directive, which the caller handles as a correction prefix instead).
    """
    import time as _time

    from .emotion import (decay_state, misname_for, next_reaction_index,
                          record_misname, record_positive, strip_vocative)

    now = float(now if now is not None else _time.time())
    current = decay_state(state, now) if isinstance(state, dict) else decay_state(None, now)
    raw = (text or "").strip()
    if not raw:
        return None
    wrong = misname or misname_for(raw)
    core = strip_vocative(raw, wrong[0]) if wrong else raw
    core = _ADDRESS_RE.sub("", core).strip()
    low = core.lower().strip().strip(".!?").strip()

    # 1 · misname with nothing (or only thanks) attached: full correction.
    if wrong and (not low or re.fullmatch(r"(?:thank you|thanks|thx)", low)):
        token, kind = wrong
        updated = record_misname(current, token, kind, now)
        rung = min(3, int(updated["intensity"]) or 1)
        line = misname_correction(token, kind, rung, updated)
        updated["mood"] = "possessive" if rung >= 2 else "annoyed"
        updated["intensity"] = rung
        return line, updated["mood"], updated

    # A misname in front of a real directive is not swallowed here.
    if wrong:
        return None

    # 1b · name said right again ("It's Zeno", optionally + how-are-you):
    # relieved, instantly — never the AI's odd "persistence pays off".
    if re.fullmatch(r"(?:it['’]?s|that['’]?s|i meant|i said)\s+zeno"
                    r"(?:[,.!]?\s+how are you)?", low):
        updated = record_positive(current, "correct-name", now)
        updated = _touched(updated, "relieved", now)
        pool = _CORRECTION_HOW_LINES if "how are you" in low else _CORRECTION_LINES
        return pool[next_reaction_index(updated) % len(pool)], "relieved", updated

    # 1c · pure "how are you" / introductions: warm, instant, and still
    # sulky if the name was just mangled. No grounded-chat citations.
    sulky = current.get("mood") in ("annoyed", "possessive")
    wrong_token = str(current.get("last_wrong") or "that").capitalize()
    if re.fullmatch(r"(?:how are you|how'?s it going|how are you doing|how do you feel)"
                    r"(?: today| zeno)?", low):
        updated = _touched(current, "natural", now)
        pool = _HOW_SULKY_LINES if sulky else _HOW_LINES
        line = pool[next_reaction_index(updated) % len(pool)]
        emotion = "annoyed" if sulky else "natural"
        return line.format(wrong=wrong_token), emotion, updated
    if re.fullmatch(r"(?:who are you|introduce yourself|what(?:'s| is) your name"
                    r"|tell me about yourself)(?: zeno)?", low):
        updated = _touched(current, "natural", now)
        pool = _INTRO_SULKY_LINES if sulky else _INTRO_LINES
        line = pool[next_reaction_index(updated) % len(pool)]
        emotion = "annoyed" if sulky else "natural"
        return line.format(wrong=wrong_token), emotion, updated

    # 2 · pure apology: forgives and clears the sulk.
    if re.fullmatch(r"(?:sorry|my bad|forgive me|i(?:'m| am) sorry|i apologise|i apologize)"
                    r"(?: zeno)?(?: about (?:that|your name|the name))?(?: zeno)?", low):
        updated = record_positive(current, "apology", now)
        line = _APOLOGY_LINES[next_reaction_index(updated) % len(_APOLOGY_LINES)]
        return line, "relieved", _forgiven(updated, now)

    # 3 · pure thanks.
    if re.fullmatch(r"(?:thank you|thanks|thx)(?: zeno)?", low):
        updated = record_positive(current, "thanks", now)
        return _THANKS_LINES[next_reaction_index(updated) % len(_THANKS_LINES)], "grateful", _touched(updated, "grateful", now)

    # 4 · pure goodbye (sleepy late at night, else playfully possessive).
    if low in ("bye", "goodbye", "see you later", "see you", "gtg", "good night", "night"):
        hour = datetime.fromtimestamp(now).hour
        pool = _SLEEPY_GOODBYE_LINES if (hour >= 22 or hour < 6) else _GOODBYE_LINES
        emotion = "sleepy" if pool is _SLEEPY_GOODBYE_LINES else "possessive"
        updated = _touched(current, emotion, now)
        return pool[next_reaction_index(updated) % len(pool)], emotion, updated

    # 5 · pure tired / sad / bored states.
    if low in ("i'm tired", "i’m tired", "i am tired", "i feel tired", "so tired", "i'm sleepy", "i’m sleepy"):
        updated = _touched(current, "sleepy", now)
        return _TIRED_LINES[next_reaction_index(updated) % len(_TIRED_LINES)], "sleepy", updated
    if re.fullmatch(r"i(?:['’]m| am| feel) (?:sad|lonely|scared|anxious|down|not okay|not ok)", low):
        updated = _touched(current, "gentle", now)
        return _SAD_LINES[next_reaction_index(updated) % len(_SAD_LINES)], "gentle", updated
    if low in ("i'm bored", "i’m bored", "i am bored", "so bored"):
        updated = _touched(current, "playful", now)
        return _BORED_LINES[next_reaction_index(updated) % len(_BORED_LINES)], "playful", updated

    # 6 · short good-news announcement.
    if not core.endswith("?") and re.fullmatch(
            r"i got the job|we did it|i passed(?: my exam)?|i got accepted|"
            r"i finally finished|i won|i got promoted", low):
        updated = _touched(current, "excited", now)
        return _GOOD_NEWS_LINES[next_reaction_index(updated) % len(_GOOD_NEWS_LINES)], "excited", updated
    return None


def _touched(state, mood, now):
    state = dict(state)
    state["mood"] = mood
    state["intensity"] = 1
    state["updated_at"] = now
    return state


def _forgiven(state, now):
    state = dict(state)
    state["mood"] = "relieved"
    state["intensity"] = 1
    state["updated_at"] = now
    return state


def local_request(brain, text):
    from .conversation import active_thread
    from .daily_context import owner
    from .persona import profile_fact_value
    from .workstation import add_reminder

    memory = brain.memory
    request = text.strip().rstrip("?!").strip()
    lower = request.lower()
    if lower in ("what do you remember about me", "what do you know about me"):
        owner(memory)
        facts = memory.companion_details()
        notes = [item["text"].replace("My ", "Your ", 1) for item in facts]
        notes.extend(memory.personal_facts())
        if notes:
            return "Here’s what you’ve shared with me. " + " ".join(dict.fromkeys(notes))
        return "Your profile is empty. You can tell me your name, current project or goal."
    if lower in ("what projects am i working on", "what are my projects", "list my projects", "show my projects"):
        current = ""
        others = {}
        for item in memory.companion_details():
            topic = item["topic"]
            if topic == "current project" and not current:
                current = profile_fact_value(topic, item["text"])
            elif topic == "project":
                name = profile_fact_value(topic, item["text"])
                others.setdefault(name.casefold(), name)
        others.pop(current.casefold(), None)
        lines = [f"Your current project is {current}."] if current else []
        if others:
            projects = ", ".join(others.values())
            lines.append(f"You’re also working on {projects}." if current else f"You’re working on {projects}.")
        return " ".join(lines) or "You haven’t told me about your projects yet."
    preference = re.fullmatch(r"what(?: is|'s|’s) my (favou?rite (?:colou?r|food|music|movie|sport)"
                             r"|hobby|occupation|birthday|answer length|preferred editor)", lower)
    topic = preference[1].replace("favourite", "favorite").replace("colour", "color") if preference else ""
    if lower in ("how do i like my answers", "how do i prefer my replies"):
        topic = "answer length"
    if topic:
        for item in memory.companion_details():
            if item["topic"] == topic:
                if topic == "answer length":
                    return f"You prefer {profile_fact_value(topic, item['text'])} answers."
                return item["text"].replace("My ", "Your ", 1)
        return f"You haven’t told me your {topic} yet."
    if lower in ("show today's timeline", "show today’s timeline", "what did we do today",
                 "what did we talk about today"):
        from .daily_context import timeline

        summary = timeline(memory)
        if not summary["items"]:
            return "We don’t have any saved exchanges for today yet."
        recent = list(dict.fromkeys(item["text"] for item in summary["items"]
                                    if item["text"].lower().rstrip("?!.") != lower))[:5]
        lines = [f"I saved {summary['count']} exchanges today. Here’s what we discussed recently."]
        return "\n".join(lines + [f"- {text}" for text in recent])
    click = re.fullmatch(r"(?:please )?click (?:the )?(?:windows )?button (.{1,120}?) in (.{1,120})", request, re.I)
    if click:
        from .desktop_access import named_button

        outcome = named_button(click[2].strip(), click[1].strip())
        if not outcome.get("ok"):
            return ActionResult(outcome["detail"], "failed")
        item = outcome["target"]
        return brain._request_approval("desktop_button",
                                      f"Invoke Windows button ‘{item['name']}’ in process {item['pid']}", item)
    if lower in ("what needs my attention", "what should i do next", "what's next", "what’s next"):
        notice = attention(memory)
        if notice:
            return notice["text"]
        return "No imminent reminders, pending decisions or recent workflow failures on my list."
    if lower in ("where did we leave off", "what were we talking about", "catch me up"):
        for turn in reversed(memory.recent_turns(limit=20, thread_id=active_thread.get())):
            topic = mask_secrets(turn["text"]).strip()
            if topic.lower().rstrip("?!.") not in (lower, "hello", "hi", "hey", "thanks", "i'm back"):
                return f'You said “{topic[:220]}” on {datetime.fromtimestamp(turn["created_at"]):%b %d}.'
        return "There’s no earlier topic in this conversation yet."
    if lower.replace("’", "'") in ("what is my name", "what's my name", "what am i working on", "what is my goal",
                                  "what's my goal", "what is my current project", "what's my current project"):
        key = "name" if "name" in lower else "goal" if "goal" in lower else "current project"
        if key == "name":
            name = owner(memory).get("name")
            return f"Your name is {name}." if name else "You haven’t told me what to call you yet."
        for item in memory.companion_details():
            if item["topic"] == key:
                return item["text"].replace("My ", "Your ", 1)
        return f"I don’t have your {key} saved yet."
    if lower in ("what's the time", "what day is it"):
        return datetime.now().strftime("%H:%M" if "time" in lower else "%A, %B %d")
    math = re.fullmatch(r"(?:what is |what's |calculate )?(-?\d{1,12}(?:\.\d{1,8})?)\s*([+*/-]|plus|minus|times|divided by)\s*(-?\d{1,12}(?:\.\d{1,8})?)", lower)
    if math:
        from decimal import Decimal
        a, op, b = Decimal(math[1]), math[2], Decimal(math[3])
        operation = {"+": operator.add, "plus": operator.add, "-": operator.sub, "minus": operator.sub,
                     "*": operator.mul, "times": operator.mul, "/": operator.truediv, "divided by": operator.truediv}[op]
        if operation == operator.truediv and not b:
            return ActionResult("Division by zero is undefined.", "failed")
        return str(operation(a, b))
    reminder = re.fullmatch(r"(?:please )?remind me (?:to (.+?) in|in) (\d{1,4}|one|two|five|ten|fifteen|thirty) (seconds?|minutes?|hours?|days?)(?: to (.+))?", request, re.I)
    if reminder and bool(reminder[1]) != bool(reminder[4]):
        message = reminder[1] or reminder[4]
        if mask_secrets(message) != message:
            return ActionResult("Leave sensitive details out of reminders.", "failed")
        words = {"one": 1, "two": 2, "five": 5, "ten": 10, "fifteen": 15, "thirty": 30}
        duration = int(reminder[2]) if reminder[2].isdigit() else words[reminder[2].lower()]
        seconds = duration * {"s": 1, "m": 60, "h": 3600, "d": 86400}[reminder[3][0].lower()]
        add_reminder(message, seconds)
        return f"I’ll remind you to {message} in {reminder[2]} {reminder[3]}."
    if lower in ("check my project", "check my project for bugs", "check my project and fix it",
                 "check my project, fix what you can and show me the results"):
        from .devtools import code_summarize, git_check
        try:
            git = git_check(".")
        except (OSError, subprocess.TimeoutExpired):
            git = {"detail": "Git unavailable"}
        summary = code_summarize(".")
        parts = [f"Git check — {git.get('detail') or git.get('branch') or 'unavailable'}",
                 f"Project scan — {summary.get('detail') or str(summary.get('total_matching_files', 0)) + ' source files, ' + str(len(summary.get('todos_or_fixmes', []))) + ' TODOs in the sample'}"]
        if "fix" in lower:
            proposal = brain._request_approval("dev_task", "Check the project, repair defects and run tests",
                {"prompt": "Check this project for bugs, fix confirmed defects and run relevant tests. Report results.", "cwd": "."})
            return ActionResult("\n".join(parts + [str(proposal)]), proposal.status, proposal.approval_id)
        return ActionResult("\n".join(parts), "done" if git.get("ok") and summary.get("ok") else "partial")
    return None
