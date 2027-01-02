"""Local answers about what the installed assistant can do and how to fix setup."""
import re

from .app_conversation import NAMES, examples, normalize
from .mail_conversation import result


GUIDE = {
    "gmail": "Use a Gmail address and app password for IMAP reads, or Google Workspace with Gmail read access. Drafts require Workspace and review.",
    "workspace": "Grant Calendar, Drive, Tasks and Gmail access separately. A working Calendar connection doesn't verify the others.",
    "instagram": "Use a professional account linked to a Facebook Page. Add the Meta token and account ID. Messages need messaging permissions. Replies require approval.",
    "android": "For USB, install Android platform tools, enable USB debugging and authorize this PC. For Wi-Fi pairing, open Zeno Connect instead.",
    "tuya": "Add the device ID, local IP and local key in the Tuya LAN settings. Connect both devices to the same network.",
    "broker": "Use Alpaca paper credentials. I can check paper positions and balances. Live trades are disabled.",
    "woocommerce": "Enter the shop URL and WooCommerce REST credentials. Reading orders needs read access. Changes require review and write permission.",
    "smart_home": "Enter the Home Assistant URL and a long-lived access token. Confirm this PC can reach the server. Device changes require review.",
    "spotify": "Client credentials allow catalog search. Listing players requires a user token with playback state access.",
    "discord": "Add the bot token, invite the bot to your server, and check its permissions. A valid token doesn't mean the bot is running.",
}

_TOPICS = {
    "learned fixes": (
        "After a desktop task stops at an unavailable final button, teach the remaining steps. "
        "Example — Resume desktop task 12 with steps press Refresh and verify Ready, then press "
        "Retry and verify Complete. Keep the same final result. For reports, append “, check report "
        "file report.md” to require a changed Markdown file in this workspace’s reports folder. "
        "Review the exact steps in Inbox. Try “Show learned fixes”, “Disable learned fix 1”, "
        "“Enable learned fix 1” or “Forget learned fix 1”. To replace a fix, disable it, repeat the "
        "original task and teach the new sequence at the blocked step. Every use needs fresh approval. "
        "Window titles, account labels, file paths and report contents are intentionally omitted from "
        "Show learned fixes for privacy; use the opaque version tag and approval ID to distinguish fixes."
    ),
    "review sheet": (
        "Use a plain Invoice review.xlsx beside this workspace’s database. Name the only tab Review. "
        "Use these six columns in order — Invoice, PO, Supplier, SKU, Currency, Difference. "
        "Put one invoice per row and leave Difference empty. Close Excel. Ask “Propose recording the "
        "invoice discrepancy for INV-17 in the review sheet”. Zeno checks yesterday’s invoice and "
        "local order. Review the exact cell and amount in Inbox before approving. "
        "Ask “Check review sheet” to see the last decision."
    ),
    "task previews": (
        "Ask “Show me the plan for comparing yesterday’s Northwind invoice with the purchase order” "
        "or “Preview: In Demo, verify account Northwind, then press Start and verify Ready”. "
        "A preview opens no mail or windows and creates no approval. To request the task, leave off "
        "the preview phrase. For Windows, check that the app shows the exact label “Account: Northwind”. "
        "A label is a visual check only. Review the window, account and buttons in Inbox before approving."
    ),
    "invoice comparison": (
        "For a private preview without opening mail, ask “Show me the plan for comparing yesterday’s Northwind invoice with the purchase order”. "
        "Try “Compare yesterday’s Northwind invoice with the purchase order”. Use the supplier’s "
        "exact sender name. Connect Gmail or Workspace in Apps and keep the matching PO in this workspace. "
        "Zeno checks the local message date and a single plain-text invoice with a subject like Invoice INV-17. "
        "Put Supplier, PO, SKU, Quantity, Unit price and Total on separate lines with a colon after each label. "
        "Use amounts like INR 100. Attachments and multi-line orders require manual review."
    ),
    "phone": "Open Zeno Connect. On the same Wi-Fi, scan the download QR to install the Android app, then use the separate pairing QR in the app. Only grant reviews to your own phone.",
    "memory": "Tell me your preferred name or a goal. Open Memory to check what I saved. Private app results stay out of conversation memory.",
    "approvals": "Open Inbox to inspect the target and action. Approve only the request you recognize. Check the outcome there after it runs.",
    "plugins": "Only install plugins from a source you trust. Check the script path and fingerprint before approving a run. A plugin can run with your account permissions.",
    "screen": "Try 'Press the Save button in Project' with the exact button label and Windows title. Review in Inbox within 90 seconds. Screen watching and sending images to a cloud model have separate permissions.",
    "extensions": "Open Extensions for the storage map, 3D printer, game updates, shared notes, camera features and local AI check. Only enable the tools you want.",
    "3d printer": "Enable 3D printer in Extensions and save the OctoPrint HTTPS address and app key. Ask 'Check my 3D printer' or 'Pause my print'. Review the job in Inbox.",
    "shared notes": "Enable Shared notes in Extensions. Connect an existing synchronized folder on each PC using the same separate passphrase. Try 'Share note Buy milk'.",
    "game updates": "Enable Game updates in Extensions and select an installed game. Ask 'Check for updates for OpenTTD'. Review upgrades in Inbox.",
    "routines": "Try 'When I say morning check, check my inbox and show my Google Tasks'. Then say 'morning check'. Use 'list my routines' or 'forget routine morning check' to manage it.",
    "trading": "I can calculate position sizes, simulate strategies and read Alpaca paper positions. I don't place live trades.",
    "voice": "Press F4 in the dashboard to toggle microphone input. Check your selected input and Windows microphone access. Wake word listening is separate from Talk now.",
    "shopping list": "Try 'add rice to my shopping list', 'show my shopping list' or 'export my shopping list to Excel'. Say 'remove rice from my shopping list' when you're done.",
}
_ALIASES = {"google calendar":"workspace", "google drive":"workspace", "google tasks":"workspace",
            "email":"gmail", "mail":"gmail", "ig":"instagram", "insta":"instagram",
            "microphone":"voice", "mic":"voice", "wake word":"voice", "hey zeno":"voice",
            "zeno connect":"phone", "my phone":"phone", "smart home":"smart_home",
            "android phone":"android", "shop":"woocommerce", "store":"woocommerce"}
_HELP = re.compile(
    r"(?:how (?:do|can|should) i (?:set up|connect|use|fix|enable|configure)|"
    r"(?:help|help me) (?:with|set up|connect|use|fix)|(?:troubleshoot|diagnose|set up)|"
    r"what can you do (?:on|with)|why (?:isn't|isnt|is|doesn't|doesnt|won't|wont)|"
    r"why can(?:not|'t) you (?:access|read|use|check)) (?:my |the )?(.+?)"
    r"(?: (?:not )?(?:working|work|connected|responding|hearing me|listening|to zeno))?$"
)


def explain(app):
    from .service_setup import statuses
    try:
        states = statuses()
        state = states[app]["state"]
        if app == "gmail" and state == "Needs setup" and states["workspace"].get("configured"):
            state = "Workspace configured. Verify Gmail read access"
    except Exception:
        state = "I couldn't read the local connection status"
    samples = examples(app)
    if app=="spotify":
        samples = ["Search Spotify for jazz"]
    if app == "gmail":
        samples.append("Check important mail")
        samples.append("Help with invoice comparison")
    if app == "instagram":
        samples.append("Read Instagram conversation 1")
    name = NAMES[app]
    summary = f"{name}. {state}. {GUIDE[app]}"
    return result("\n".join([summary, f"Open Apps → {name}. Try these requests:",
                             f"• Test my {name} connection", *("• " + s for s in samples)]),
                  spoken=summary + f" Try saying {samples[0]}.", operation="apps.help", count=len(samples))


def role_help(brain, text):
    from .assistant_router import domains, specialist_commands
    from .agents import AGENT_BY_ID, is_agent_enabled
    from .service_setup import statuses
    line = normalize(text).casefold()
    m = re.fullmatch(r"what can (?:my |the )?([a-z]+)(?: agent)? do(?: (?:in|with|on) (?:my )?(.{1,55}))?",line)
    if not m or m[1] not in AGENT_BY_ID:
        return None
    role = m[1]
    apps = domains(m[2]) if m[2] else set()
    if m[2] and len(apps) != 1:
        return result("Name one app, for example Gmail or Instagram.", "clarify", operation="agents.help")
    if not is_agent_enabled(role,data_dir=brain.memory.db_path.parent):
        return result("This specialist is off. Check Team & Bots.", "clarify", operation="agents.help")
    commands = specialist_commands(brain,role,next(iter(apps),None))
    if not commands:
        return result("This specialist has no matching private app reads. Ask Zeno directly or check Team & Bots.",
                      "clarify",operation="agents.help")
    try:
        states = statuses()
    except Exception:
        states = {}
    lines = []
    for app in dict.fromkeys(key for key,_ in commands):
        state = states.get(app,{}).get("state","Local records" if app=="supplier" else "Unverified")
        if app == "gmail" and state == "Needs setup" and states.get("workspace",{}).get("configured"):
            state = "Verify Gmail permission in Workspace"
        if app == "spotify" and state == "Connected":
            state = "Catalog connected · devices require separate permission"
        lines.append(f"{NAMES.get(app,app.title())} · {state}")
        for key,example in commands:
            if key != app:
                continue
            if app=="spotify" and "devices" in example and not states.get(app,{}).get("user_token_saved"):
                continue
            lines.append(example)
    return result("\n".join(lines),spoken=f"{lines[0]}. Try saying {lines[1]}.",
                  operation="agents.help",count=len(commands))


def handle(text):
    line = normalize(text).casefold().replace("’", "'")
    if line in {"what can you do", "what can i ask you", "show me around", "zeno help", "how do i use zeno"}:
        return result("Try 'What's my day looking like?', 'Show my reminders', 'What apps are connected?' "
                      "or 'Help with routines'. Ask 'Help with task previews' to see steps before a task runs. "
                      "Ask 'How do I set up Instagram?' for help with an app. "
                      "Say 'Help with tool builder' to create a reusable local tool.",
                      operation="assistant.help")
    match = _HELP.fullmatch(line) if len(line) <= 140 else None
    if not match:
        return None
    topic = match[1]
    names = {name.casefold(): key for key, name in NAMES.items()}
    key = _ALIASES.get(topic, names.get(topic, topic))
    if key in GUIDE:
        return explain(key)
    if key not in _TOPICS:
        return None
    answer = _TOPICS[key]
    if key == "voice":
        from .ears import streaming_status
        state = streaming_status()
        mic = "enabled" if state["mic_enabled"] else "off"
        wake = "active" if state["active"] else "inactive"
        answer = f"The microphone is {mic}. Listening is {wake}. Detector: {state['wake_detector']}. " + answer
    return result(answer, operation="assistant.help")
