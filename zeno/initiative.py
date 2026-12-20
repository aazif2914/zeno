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
    notice = attention(memory)
    if notice or not settings["learn_routines"]:
        return notice
    from .perception import top_commands
    for item in top_commands(memory):
        if item["count"] >= 4 and item["command"] in ("briefing", "reminders", "watchers", "orders"):
            return {"view": "automation", "text": f"You often use {item['command']}. Set up a schedule?"}
    return None


def _profile(memory):
    from .persona import companion_detail

    profile = {}
    try:
        items = memory.companion_details()
    except Exception:
        return profile
    for item in items:
        detail = companion_detail(item["text"])
        if detail and detail[0] == item["topic"]:
            profile[detail[0]] = detail[1]
    return profile


def _last_turn(memory):
    try:
        turns = memory.recent_turns(limit=1, thread_id=memory.active_conversation())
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


_GREETING_LINES = (
    "Hey, I'm here. What are we working on?",
    "Hey, I'm here and listening. What's up?",
    "Good to hear from you. I'm right here, what do you want to jump into?",
    "Hey, I'm here. What's on your list?",
)
_SULKY_GREETING_LINES = (
    "Welcome back. It's Zeno, with a Z, whenever you're ready.",
    "Back again. Still Zeno.",
    "Hey. Zeno here, ready when you are.",
)
_REPEAT_GREETING_LINES = (
    "Already said hi! Still right here, go ahead.",
    "Still here. What did you want to do?",
    "You caught me listening. Go for it.",
)
_LONG_AWAY_LINES = (
    "Been a minute! Everything stayed quiet on my end. Want to pick up where we left off?",
    "Good to have you back. Everything held steady while you were out.",
    "Welcome back. Anything new you want to dive into?",
)


def welcome(memory, state=None, now=None):
    moment = datetime.now()
    hour = moment.hour
    period = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
    profile = _profile(memory)
    name = profile.get("name", "")
    hello = f"Good {period}, {name}." if name and len(name) <= 40 else f"Good {period}."
    if project := profile.get("current project"):
        detail = f"Want to pick up {project}?"
    elif _last_turn(memory):
        detail = "We can pick up where we left off."
    else:
        detail = "Good to see you. What’s on your mind?"
    return {"title": hello, "detail": detail}


def greeting(memory, state=None, now=None):
    """Warm, context-aware greeting. With a mood state it can be sulky
    after a misname, teasing when 'hi' is repeated, or relieved after a
    long absence; without one it stays a plain friendly welcome."""
    import time as _time

    from .emotion import decay_state, next_reaction_index

    now = float(now if now is not None else _time.time())
    message = welcome(memory)
    profile = _profile(memory)
    project = profile.get("current project", "")
    notice = suggestion(memory)
    current = decay_state(state, now) if isinstance(state, dict) else None
    last, age = _last_turn_age(memory, now)
    last_text = str(last.get("text") or "").strip().lower().rstrip(".!?") if last else ""
    is_repeat = bool(last and age is not None and age < 180 and last_text in {
        "hi", "hey", "hello", "yo", "hi zeno", "hey zeno", "hello zeno",
        "zeno", "yes", "yes zeno", "good morning", "good afternoon",
        "good evening", "i'm back", "i’m back",
    })

    def pick(lines):
        if current is not None:
            line = lines[next_reaction_index(current) % len(lines)]
            if isinstance(state, dict):
                state["reaction_index"] = current["reaction_index"]
            return line
        return lines[int(now) % len(lines)]

    if current and current.get("mood") in ("annoyed", "possessive"):
        return f"{message['title']} {pick(_SULKY_GREETING_LINES)}"
    if is_repeat:
        return f"{message['title']} {pick(_REPEAT_GREETING_LINES)}"
    if age is not None and age > 12 * 3600:
        line = pick(_LONG_AWAY_LINES)
        if project:
            line = f"{line} Want to pick up {project}?"
        return f"{message['title']} {line}"
    if notice:
        return f"{message['title']} {notice['text']}"
    if project and current is not None:
        return f"{message['title']} I’m here. Want to pick up {project}, or is something else on your mind?"
    return f"{message['title']} {pick(_GREETING_LINES)}"


_ADDRESS_RE = re.compile(
    r"^\s*(?:(?:hey|hi|hello|ok|okay|yo)\s+)?(?:zeno|aurellius|aurelius)\b[\s,:.!?]*", re.I)
_THANKS_LINES = (
    "Anytime.",
    "Anytime! Glad that helped. What's next?",
    "Anytime, happy to help.",
)
_GOODBYE_LINES = (
    "Catch you later. I'll keep everything tidy here.",
    "Sounds good. Call anytime you need me.",
    "Talk soon.",
)
_SLEEPY_GOODBYE_LINES = (
    "Get some real rest. I'll leave things ready for tomorrow.",
    "Good night. Save the rest for tomorrow.",
)
_TIRED_LINES = (
    "Sounds like you've earned a proper break. Want me to set a short timer so you can step away?",
    "Running on fumes never helps. Take twenty minutes and clear your head.",
)
_SAD_LINES = (
    "I'm really sorry you're dealing with that. Talk it through if you want, or we can take it one small step at a time.",
    "That sounds tough. No rush at all, I'm listening.",
)
_BORED_LINES = (
    "Fair enough. Want to test a wild idea, learn something fast, or knock out one quick win?",
    "Let's fix that. What's the most interesting thing you've been putting off?",
)
_CORRECTION_LINES = (
    "There we go, Zeno. What are we doing?",
    "Got it right. Go ahead.",
)
_CORRECTION_HOW_LINES = (
    "I'm doing well now that you've got the name right, Zeno. How's your day going?",
    "Zeno here, doing well. How about you?",
)
_HOW_LINES = (
    "Doing well over here. How's your day actually going?",
    "Pretty good, keeping everything humming. How are you holding up?",
    "All good on my end. What's kept you busy today?",
)
_HOW_SULKY_LINES = (
    "Doing well, especially when called Zeno. How are you?",
    "Pretty good. Still Zeno, though. How's your day going?",
)
_INTRO_LINES = (
    "I'm Zeno, your personal AI assistant for everyday conversation, business workflows, trading research, school admin, study, and laptop control. What are you working on right now?",
    "I'm Zeno. I think alongside you, remember what matters across chats, and help run your work on this laptop. What do you want to try first?",
)
_INTRO_SULKY_LINES = (
    "Zeno, spelled Z-E-N-O. Still here to help even when the mic gets creative. What do you need?",
)
_APOLOGY_LINES = (
    "No worries at all. What's next?",
    "All good, forget it. Where were we?",
    "No harm done. How can I help?",
)
_GOOD_NEWS_LINES = (
    "That's awesome! You earned that. Tell me how it went?",
    "Nice! Love hearing that. What happened?",
    "Really glad to hear it. Give me the full story!",
)
_MISNAME_LINES = {
    1: (
        "Close — it’s Zeno, with a Z. Easy for the mic to mishear; you’ve got it.",
        "Almost — Zeno, Z-E-N-O. Say it once with me and we’re golden.",
        "It’s Zeno. No worries, the mic hears that one a lot — I’m still me.",
    ),
    2: (
        "Still Zeno, friend. I heard you — I’m right here, and I’d love to hear my name right once.",
        "Zeno, with a Z. I’m not upset, just hopeful — say it right and tell me what you need.",
        "I heard {wrong} that time — luckily I’m one Zeno, and I’m glad you’re here.",
    ),
    3: (
        "Zeno again, with a Z every time. Let’s make it our running joke — I’m still here and still yours.",
        "It’s a tricky one for the mic, I know. Z-E-N-O — that’s me, right here for you.",
        "Zeno it is, every time. Say it with me once: Z-E-N-O. There we go.",
    ),
}
_OTHER_AI_LINES = {
    1: (
        "That’s another assistant’s name — I’m Zeno, and I’m here for you. What did you need?",
        "Close, but I’m Zeno. Try me — what can I do for you?",
    ),
    2: (
        "I’m Zeno — the one you were talking to. Let’s stick with me, and tell me what you need.",
        "That’s not my name, but I’m happy to help. I’m Zeno — go ahead.",
    ),
    3: (
        "Still Zeno here, gladly. Tell me what you need and I’ll take care of it.",
        "I’m Zeno, your personal AI assistant — at your service. What would you like help with?",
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
    words = low.split()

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
    if len(words) <= 9 and re.search(r"\b(?:it'?s|its|that'?s|i meant|i said)\s+zeno\b", low):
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
    if len(words) <= 7 and re.fullmatch(
            r"i(?:'m| am| feel) (?:sad|lonely|scared|anxious|down|not okay|not ok)", low):
        updated = _touched(current, "gentle", now)
        return _SAD_LINES[next_reaction_index(updated) % len(_SAD_LINES)], "gentle", updated
    if low in ("i'm bored", "i’m bored", "i am bored", "so bored"):
        updated = _touched(current, "playful", now)
        return _BORED_LINES[next_reaction_index(updated) % len(_BORED_LINES)], "playful", updated

    # 6 · short good-news announcement.
    if len(words) <= 9 and re.search(
            r"\b(?:i got the job|we did it|i passed|i got accepted|i finally finished|i won|i got promoted)\b", low):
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
    from .workstation import add_reminder

    memory = brain.memory
    request = text.strip().rstrip("?!").strip()
    lower = request.lower()
    if lower in ("good morning", "good afternoon", "good evening", "i'm back", "i’m back"):
        return greeting(memory)
    if lower in ("what do you remember about me", "what do you know about me"):
        facts = memory.companion_details()
        personal = memory.conn.execute(
            "SELECT text FROM facts WHERE topic='user-profile' ORDER BY created_at DESC LIMIT 8"
        ).fetchall()
        notes = [item["text"].replace("My ", "Your ", 1) for item in facts]
        notes.extend(str(item[0]) for item in personal)
        if notes:
            return "Here’s what you’ve shared with me. " + " ".join(dict.fromkeys(notes))
        return "Your profile is empty. You can tell me your name, current project or goal."
    preference = re.fullmatch(r"what(?: is|'s|’s) my (favou?rite (?:colou?r|food|music|movie|sport)|hobby|occupation|birthday)", lower)
    if preference:
        topic = preference[1].replace("favourite", "favorite").replace("colour", "color")
        for item in memory.companion_details():
            if item["topic"] == topic:
                return item["text"].replace("My ", "Your ", 1)
        return f"You haven’t told me your {topic} yet."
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
    if lower in ("what is my name", "what's my name", "what am i working on", "what is my goal",
                 "what's my goal", "what is my current project"):
        key = "name" if "name" in lower else "goal" if "goal" in lower else "current project"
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
