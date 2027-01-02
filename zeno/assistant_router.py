"""Local intent selection shared by interactive desktop turns and Zeno Connect.

Only a registered, read-only operation can be selected here. Names, IDs,
free-form searches and edits stay with their strict, argument-aware parsers.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re

from .app_conversation import READS, normalize


@dataclass(frozen=True)
class Capability:
    key: str
    command: str
    cues: str

    @property
    def app(self):
        return self.key.partition(".")[0]


# Match the requested object independently of question form and word order.
# Require the whole remaining vocabulary to be explained before touching data.
_OBJECTS = {
    "instagram.profile": "profile|followers|stats|account",
    "instagram.threads": "inbox|dms?|messages?|messaged|messaging|conversations?|threads?|texted|wrote|contacted",
    "instagram.comments": "comments?|commented",
    "instagram.media": "posts?|posted|media|uploads?",
    "instagram.engagement": "engagement|performance|likes",
    "discord.servers": "servers?|guilds?",
    "discord.bot": "bot|online|running",
    "spotify.devices": "devices?|players?|playback|speakers?",
    "woocommerce.orders": "orders?|purchases?",
    "woocommerce.processing": "ship|shipped|shipping|dispatch|dispatched|processing|fulfill|fulfil|unfulfilled|unshipped",
    "woocommerce.stock": "unavailable|sold out|out of stock|run out|ran out",
    "woocommerce.fulfillment": "risks?|at risk",
    "woocommerce.overview": "overview|summary|doing|status",
    "woocommerce.customers": "customer (?:emails?|messages?)",
    "workspace.meeting": "next meeting|meeting prep|prepare",
    "workspace.calendar": "calendar|meetings?|events?|schedule|agenda|booked",
    "workspace.tasks": "tasks?|to dos?",
    "workspace.drive": "drive|files?|documents?",
    "broker.positions": "holdings|positions?|portfolio|holding",
    "broker.account": "cash|account|equity|balance",
    "smart_home.lights": "lights?|lamps?",
    "smart_home.entities": "devices?|entities|switches?",
    "tuya.states": "devices?|status|switches?|states?",
    "android.info": "phone|version|device|connected|status",
}
_APPS = {
    "gmail": r"g ?mail|inbox|e ?mails?|mail",
    "instagram": r"instagram|insta|ig",
    "workspace": r"google (?:calendar|tasks?|drive|workspace)|calendar|meetings?",
    "discord": r"discord",
    "spotify": r"spotify",
    "woocommerce": r"woo ?commerce|shop|store|orders?|out of stock",
    "android": r"android|adb|usb phone",
    "smart_home": r"home assistant|smart home|lights",
    "tuya": r"tuya(?: lan)?",
    "broker": r"alpaca|paper trading",
    "supplier": r"suppliers?|vendors?|purchase orders?",
}
_QUESTION = re.compile(
    r"^(?:i (?:want|need|would like) to (?:see|know|check)|tell|show|look|list|pull|fetch|get|find|"
    r"check|read|give|bring|any|anything|who|which|when|where|what|how|do|did|does|have|has|"
    r"are|is|can|could|was|were|let me see|catch me up|take a look|summarize|review)\b"
)
_FILLER = frozenset("""
    i me my we us our you your the a an to from in into of on at up by through now please for and with about
    tell show look list pull fetch get find check read give bring any anything who which when where what how
    do did does have has got is are was were s can could would let see want need know like yes there
    been they them it that this these those all few most last latest lately just new recently recent
    current currently right still available connected going many back left waiting since happening
    need needs needing yet pending already ready awaiting play open active using being use online running
    google direct incoming catch take summarize review upcoming next coming soon modified changed
    again outstanding owe owed delivery deliveries delayed missing late overdue issues delays received
    part belong joined member am put saved updated stored sitting listed showing
    around over time out like keep these getting across via bot much
    messages message priority important urgent unread box high attention require action
""".split())
_PRIORITY = r"urgent|important|priority|attention|action required"


@lru_cache(maxsize=1)
def catalog():
    records = [Capability(r.key, r.example, _OBJECTS.get(r.key, "")) for r in READS]
    records.extend((
        Capability("gmail.inbox", "Check my inbox", "inbox|emails?|mail|messages?"),
        Capability("gmail.unread", "Show unread mail", "unread|new"),
        Capability("gmail.priority", "Check important mail", _PRIORITY),
        Capability("supplier.issues", "Show supplier issues", "issues?|discrepancies|problems"),
        Capability("supplier.delivery", "Show outstanding deliveries", "owe|owed|deliveries|delivery|outstanding|short shipped"),
        Capability("supplier.orders", "Show purchase orders", "purchase orders?"),
    ))
    return {item.key: item for item in records}


def _words(pattern):
    return rf"\b(?:{pattern})\b"


def _phrase(text):
    line = normalize(text).casefold().replace("’", "'")
    line = re.sub(r"^(?:hey )?zeno[, ]+", "", line)
    line = re.sub(r"\bd[ .]?m[' ]?s\b", "dms", line)
    return " ".join(re.sub(r"[-,']", " ", line).split())


def domains(line):
    apps = {a for a, cue in _APPS.items() if re.search(_words(cue), line)}
    if "supplier" in apps and not re.search(r"\b(?:store|shop|woo ?commerce)\b", line):
        apps.discard("woocommerce")
    if "instagram" in apps and not re.search(r"\b(?:g ?mail|e ?mails?|mail)\b", line):
        apps.discard("gmail")
    if "tuya" in apps and "home assistant" not in line:
        apps.discard("smart_home")
    return apps


def resolve(text):
    """Return a read capability or abstain. Never convert arbitrary text into a write."""
    if len(text) > 240:
        return None
    line = _phrase(text)
    if (not _QUESTION.match(line) or not re.fullmatch("[a-z ]+", line)
            or re.match(r"what (?:is|s|are) (?:a |an )?", line) and not re.search(r"\b(?:my|our|the|on|in)\b", line)):
        return None
    apps = domains(line)
    if len(apps) != 1:
        return None
    app = apps.pop()
    if " and " in line or re.search(r"\b(?:not|never|don|except|without|instead|ignore|only if)\b", line):
        return None
    options = [item for item in catalog().values() if item.app == app and item.cues]
    matched = [item for item in options if re.search(_words(item.cues), line)]
    if not matched:
        return None
    # Specific views supersede a parent collection, e.g. orders awaiting shipping.
    if len(matched) > 1:
        parent = {"gmail": "inbox", "woocommerce": "orders", "workspace": "calendar",
                  "supplier": "orders", "smart_home": "entities", "instagram": "media"}.get(app)
        matched = [x for x in matched if x.key != f"{app}.{parent}"]
    if len(matched) != 1:
        return None
    selected = matched[0]
    rest = re.sub(_words(selected.cues), " ", line)
    rest = re.sub(_words(_APPS[app]), " ", rest)
    if selected.key == "instagram.comments":
        rest = re.sub(r"\bpost\b", "", rest)
    if set(rest.split()) - _FILLER:
        return None
    return selected


def _direct_view(text):
    """Resolve whole utterances only. Do not discard sender, date, or action qualifiers."""
    line = _phrase(text)
    mail = r"(?:my |the )?(?:g ?mail(?: inbox)?|inbox|e ?mails?|mail)"
    if re.fullmatch(
        rf"(?:go through|look through|check|scan|review) {mail} (?:and (?:tell me |show me )?(?:what s |what is |which (?:ones? )?(?:are )?)?|for )"
        r"(?:urgent|important|priorit(?:y|ies)|needs (?:my )?attention)(?: messages| emails)?",line):
        return "Check important mail"
    if re.fullmatch(
        rf"(?:see (?:if|whether) |check (?:if|whether) )?(?:has |have |did )?(?:any(?:thing|one)|any (?:new )?(?:mail|messages?|emails?)) "
        rf"(?:came in|come in|arrive[d]?|land(?:ed)?|show(?:ed)? up)(?: in| on| into| through) {mail}"
        rf"|(?:did|has) (?:anyone|anybody|someone) (?:e ?mail(?:ed)?|mail(?:ed)?) (?:me|us)(?: (?:recently|lately|yet))?"
        rf"|who (?:has )?(?:e ?mailed|mailed) (?:me|us)(?: (?:recently|lately|last))?"
        rf"|(?:catch me up on|go through|take a look (?:at|through)|pull up|look inside|see what s in) {mail}",line):
        return "Check my inbox"
    if re.fullmatch(
        r"(?:tell me |show me )?(?:what|which)(?: (?:customer |store |woocommerce )?orders)? "
        r"(?:(?:are |is )?(?:still )?(?:waiting|ready) to (?:be )?(?:ship|shipped|dispatch|dispatched)"
        r"|(?:still )?needs? (?:shipping|dispatching|to (?:be )?(?:ship|shipped)))"
        r"|(?:show|check|list) (?:my |our )?(?:unshipped orders|orders awaiting (?:shipment|dispatch))",line):
        return "Check processing orders"
    return None


def canonical(text):
    from .app_conversation import match_read
    from .mail_conversation import private_mail_request
    line = normalize(text)
    if private_mail_request(line) or match_read(line):
        return text
    direct = _direct_view(line)
    if direct:
        return direct
    if re.fullmatch(r"(?:show|check|list|read)(?: me)? (?:the |my )?(?:latest |recent )?(?:dms?|direct messages|messages) on (?:insta(?:gram)?|ig)", line, re.I):
        return "Show Instagram conversations"
    hit = resolve(line)
    return hit.command if hit else text


def relevant(text):
    """Only public command descriptions. Never attach a service result or credential."""
    if len(text) > 360:
        return []
    apps = domains(_phrase(text))
    return [item for item in catalog().values() if item.app in apps]


# Interactive reads stay in the owner's private session. This does not give
# background agents, plugins or a remote provider access to raw results.
_READ_SCOPES = {
    "operator": {"gmail", "workspace", "smart_home", "tuya", "android", "discord", "spotify"},
    "sales": {"woocommerce", "supplier"},
    "marketer": {"instagram"},
    "trader": {"broker"},
}


def specialist_commands(brain, role, app=None):
    """Only advertise examples that resolve through the same local role checks."""
    if role not in _READ_SCOPES:
        return []
    commands = []
    for capability in catalog().values():
        if capability.app not in _READ_SCOPES[role] or app and capability.app != app:
            continue
        line = f"Ask {role} to {capability.command.lower()}"
        match, _ = specialist_read(brain,line)
        if match == role:
            commands.append((capability.app,line))
    return commands


def specialist_read(brain, command):
    """Resolve explicit delegated reads to known commands, never generative text."""
    from .agents import is_agent_enabled
    from .app_conversation import match_read
    from .mail_conversation import result
    m = re.fullmatch(r"(?:ask|have) (?:the )?(operator|sales|marketer|trader|researcher|"
                     r"creator|critic|school|architect|guardian|builder)(?: agent)?(?: to)?[,]? (.+)",
                     normalize(command), re.I)
    if not m:
        return None, None
    role = m[1].casefold()
    request = normalize(canonical(m[2]))
    hit = match_read(request)
    if hit:
        app = hit[0].app
    elif request.casefold() in {"check my inbox", "check my email", "check my gmail", "show unread mail",
                                "check important mail", "check imap inbox", "check workspace inbox"}:
        app = "gmail"
    elif request.casefold() in {"show supplier issues", "show outstanding deliveries", "show purchase orders"}:
        app = "supplier"
    else:
        return None, None
    if app not in _READ_SCOPES.get(role, ()) or not is_agent_enabled(role, data_dir=brain.memory.db_path.parent):
        return None, result("That specialist is disabled or outside its app permissions. "
                            "Ask me directly or check Team & Bots.", "failed", operation="agents.read")
    return role, request


def clarify(text):
    """Give an actionable local response when a private read lacks a safe mapping."""
    from .mail_conversation import result
    line = _phrase(text)
    if not re.match(r"^(?:show|read|list|fetch|check|summarize|review|look through|look at|who|which|what|do i have|are there)\b", line):
        return None
    if not re.search(r"\b(?:my|our|me|us|waiting|unread|recent|latest|messages|dms|inbox)\b", line):
        return None
    if re.search(r"\b(?:code|api|design|plugin|documentation|explain|write|example|strategy|advice|should|tutorial|how|send|change|create|draft|delete|post to|play|turn|switch|profit|margin)\b", line):
        return None
    choices = relevant(text)
    if not choices:
        return None
    if not re.search(r"\b(?:emails?|inbox|messages?|dms?|orders?|calendar|meetings?|comments?|photos?|files?|tasks?|receipts?|deliveries|customers?|followers|lights|players|devices|portfolio|positions|servers|reels|payments?)\b",line):
        return None
    examples = list(dict.fromkeys(x.command for x in choices))
    return result("I haven't checked that yet. Which view do you want?\n" + "\n".join(examples),
                  "clarify", operation="apps.choose", count=len(examples),
                  spoken="I haven't checked that yet. Try " + " or ".join(examples[:2]) + ".")
