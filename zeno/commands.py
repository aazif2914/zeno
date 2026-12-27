"""Declarative command registry for Brain._handle_inner()."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .actions import ActionResult


@dataclass(frozen=True)
class CommandSpec:
    name: str
    matcher: Callable[[str, str], object]
    handler: Callable[[object, str, str, object], str | None]
    agent: str = ""
    help_text: str = ""


class CommandRegistry:
    def __init__(self):
        self._commands: list[CommandSpec] = []

    def register(
        self,
        name: str,
        matcher: Callable[[str, str], object],
        *,
        agent: str = "",
        help_text: str = "",
    ):
        def decorator(fn: Callable[[object, str, str, object], str | None]):
            self._commands.append(
                CommandSpec(name=name, matcher=matcher, handler=fn, agent=agent, help_text=help_text)
            )
            return fn

        return decorator

    def dispatch(self, brain, text: str, low: str) -> str | None:
        for spec in self._commands:
            matched = spec.matcher(text, low)
            if matched:
                out = spec.handler(brain, text, low, matched)
                if out is not None:
                    return out
        return None

    def list_commands(self) -> list[dict]:
        return [{"name": c.name, "agent": c.agent, "help": c.help_text} for c in self._commands]


COMMAND_REGISTRY = CommandRegistry()


@COMMAND_REGISTRY.register(
    "workflow_natural_plan",
    lambda t, low: re.match(r"^(?:please\s+)?plan\s+(?:a\s+)?(?:business\s+)?workflow\s+(?:for|to)\s+(.+)$", t, re.I),
    agent="architect",
    help_text="plan a workflow for <goal>",
)
def _handle_workflow_plan(brain, text: str, low: str, match) -> str:
    from .orchestrator import run_objective

    return run_objective(brain, match.group(1).strip(" .!?"), execute=False)


@COMMAND_REGISTRY.register(
    "workflow_natural_run",
    lambda t, low: re.match(r"^(?:please\s+)?(?:run|start|create|build|automate)\s+(?:a\s+)?(?:business\s+)?workflow\s+(?:for|to)\s+(.+)$", t, re.I),
    agent="operator",
    help_text="run a workflow for <goal>",
)
def _handle_workflow_run(brain, text: str, low: str, match) -> str:
    from .orchestrator import start_objective

    oid = start_objective(brain, match.group(1).strip(" .!?"))
    return f"Workflow #{oid} is queued. Track it with `objective status {oid}` or in Workflows."


@COMMAND_REGISTRY.register(
    "document_ingest",
    lambda t, low: re.match(r"^(?:learn\s+file|read\s+pdf|ingest\s+(?:pdf|doc|file))\s+(.+)$", t, re.I),
    agent="memory",
    help_text="learn file <path> / read pdf <path>",
)
def _handle_document_ingest(brain, text: str, low: str, match) -> str:
    from .office import ingest_document

    res = ingest_document(brain.memory, match.group(1).strip())
    if not res.get("ok"):
        return ActionResult(f"Boss, {res.get('detail', 'could not read that file.')}", "failed")
    return ActionResult(f"{res['detail']}\nPreview: {res.get('preview', '')}", "done")


@COMMAND_REGISTRY.register(
    "youtube_explain",
    lambda t, low: (
        re.search(r"https?://[^\s'\"]+", t)
        if any(w in low for w in ("explain", "summarize", "summarise", "what is this", "what's this",
                                  "tell me about", "watch and explain", "breakdown", "break down"))
        and "watch and learn" not in low and "build" not in low and "website" not in low
        else None
    ),
    agent="researcher",
    help_text="explain <youtube-or-shorts-url>",
)
def _handle_youtube_explain(brain, text: str, low: str, match) -> str | None:
    from .learning import youtube_video_id
    from .video_build import explain_video

    url = match.group(0).strip(".,)")
    if not youtube_video_id(url):
        return None
    return explain_video(brain.memory, url, text)


@COMMAND_REGISTRY.register(
    "spoken_desktop_request",
    lambda t, low: re.fullmatch(
        r"(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
        r"(?:((?:open|launch|start|bring up|pull up|fire up))\s+(?:(?:up|my|the|app)\s+)?"
        r"([a-z0-9 ._+-]{2,50}?)|(?:show|list|show me|what are)\s+(?:all\s+)?(?:my\s+)?"
        r"(?:open|running)\s+(?:apps|windows|programs))"
        r"(?: for me)?(?:,? please)?[.!?]*", low),
    agent="operator", help_text="Could you open Calculator for me?",
)
def _spoken_desktop(brain, text, low, match):
    from .chat_tools import execute_tool_call

    if not match[1]:
        return execute_tool_call(brain, "list_windows", {})
    target = match[2].strip()
    target = {"vs code": "vscode", "visual studio code": "vscode",
              "file explorer": "explorer", "google chrome": "chrome"}.get(target, target)
    # Keep the original Chrome profile handler for explicit Chrome commands.
    if target == "chrome" and re.fullmatch(r"(?:open|launch|start) chrome", low):
        return None
    return _launch_known(brain, target)


_QUICK_SITE_URLS = {
    "gmail": ("Gmail", "https://mail.google.com"),
    "mail": ("Gmail", "https://mail.google.com"),
    "youtube": ("YouTube", "https://www.youtube.com"),
    "google": ("Google", "https://www.google.com"),
    "drive": ("Google Drive", "https://drive.google.com"),
    "calendar": ("Google Calendar", "https://calendar.google.com"),
    "docs": ("Google Docs", "https://docs.google.com"),
    "sheets": ("Google Sheets", "https://sheets.google.com"),
    "github": ("GitHub", "https://github.com"),
    "amazon": ("Amazon", "https://www.amazon.com"),
    "whatsapp": ("WhatsApp Web", "https://web.whatsapp.com"),
    "instagram": ("Instagram", "https://www.instagram.com"),
    "linkedin": ("LinkedIn", "https://www.linkedin.com"),
    "twitter": ("X", "https://x.com"),
    "x": ("X", "https://x.com"),
    "notion": ("Notion", "https://www.notion.so"),
    "chatgpt": ("ChatGPT", "https://chatgpt.com"),
}


def _handle_compound_chrome(tail: str) -> ActionResult | None:
    """Handle 'open chrome and ...' so follow-up actions never become profile names."""
    from .workstation import open_app, open_search, open_url

    cleaned = tail.strip(" \t\r\n'\".,!?")
    m_after = re.match(r"^(?:and|then|,?\s*and)\s+(.+)$", cleaned, re.I)
    if not m_after:
        return None
    action = m_after.group(1).strip(" \t\r\n'\".,!?")
    # Strip trailing filler like "through that", "in it", "there", "please".
    action = re.sub(r"\s+(?:through|in|on|with|using)\s+(?:that|it|chrome|there)\b.*$", "", action, flags=re.I).strip()
    action = re.sub(r",?\s*please$", "", action, flags=re.I).strip(" \t\r\n'\".,!?")

    # 1. Search / google / look up / find <query> (optionally on YouTube/Amazon/GitHub)
    m_on = re.match(r"^(?:search|serach|searcg|find|look\s+up|play)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+(yout(?:u?be|ub)|google|amazon|github)$", action, re.I)
    if m_on:
        site = "youtube" if m_on.group(2).lower().startswith("yout") else m_on.group(2).lower()
        q = m_on.group(1).strip(" .!?")
        res = open_search(site, q)
        label = {"youtube": "YouTube", "google": "Google", "amazon": "Amazon", "github": "GitHub"}.get(site, site.title())
        return ActionResult(
            f"Pulled up {label} search for '{q}' in your browser." if res["ok"] else f"Couldn't open {label}: {res['detail']}",
            "done" if res["ok"] else "failed",
        )
    m_search = re.match(r"^(?:search|serach|searcg|google|find|look\s+up)\s+(?:for\s+)?(.+)$", action, re.I)
    if m_search:
        q = m_search.group(1).strip(" .!?")
        res = open_search("google", q)
        return ActionResult(
            f"Opening Chrome and searching Google for '{q}'. Want me to pull a quick summary right here too?"
            if res["ok"] else f"Couldn't launch that search: {res['detail']}",
            "done" if res["ok"] else "failed",
        )

    # 2. Open / go to / visit <known site or URL>
    m_go = re.match(r"^(?:open|go\s+to|visit|launch)\s+(.+)$", action, re.I)
    target = (m_go.group(1) if m_go else action).strip(" .!?'\"")
    low_target = target.lower()
    if low_target in _QUICK_SITE_URLS:
        label, url = _QUICK_SITE_URLS[low_target]
        res = open_url(url)
        return ActionResult(
            f"Opening {label} in your browser now." if res["ok"] else f"Couldn't open {label}: {res['detail']}",
            "done" if res["ok"] else "failed",
        )
    if re.fullmatch(r"(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?", target, re.I):
        url = target if target.lower().startswith(("http://", "https://")) else f"https://{target}"
        res = open_url(url)
        return ActionResult(
            f"Opening {url} in your browser now." if res["ok"] else f"Couldn't open {url}: {res['detail']}",
            "done" if res["ok"] else "failed",
        )

    # 3. Unknown compound tail — still open Chrome cleanly instead of blaming a fake profile!
    res = open_app("chrome")
    return ActionResult(
        f"Chrome is open — tell me the exact page or search you want for '{action}' and I'll jump straight to it."
        if res["ok"] else res["detail"],
        "done" if res["ok"] else "failed",
    )


@COMMAND_REGISTRY.register(
    "chrome_profile_open",
    lambda t, low: re.match(r"^(?:open|launch|start)\s+chrome(?:\s+(?:with\s+)?(.+))?$", t, re.I),
    agent="operator",
    help_text="open chrome <profile>",
)
def _handle_chrome_open(brain, text: str, low: str, match) -> str:
    from .workstation import open_chrome_profile

    tail = (match.group(1) or "").strip()
    compound = _handle_compound_chrome(tail)
    if compound is not None:
        return compound
    res = open_chrome_profile(tail)
    if res["ok"] and not tail:
        return ActionResult("Chrome is open — want me to pull up a site or search something for you?", "done")
    return ActionResult(res["detail"], "done" if res["ok"] else "failed")


@COMMAND_REGISTRY.register(
    "known_app_open",
    lambda t, low: re.match(r"^(?:open|launch|start)\s+([a-z0-9 ._+-]{2,40})$", low),
    agent="operator",
    help_text="open <app>",
)
def _handle_known_app(brain, text: str, low: str, match) -> str | None:
    return _launch_known(brain, match[1].strip())


def _launch_known(brain, candidate):
    from .workstation import APP_ALIASES, open_app

    resolved = brain.memory.resolve_app_alias(candidate)
    if candidate not in APP_ALIASES and resolved == candidate:
        return None
    res = open_app(resolved)
    return ActionResult(f"Right away — {res['detail']}." if res["ok"] else res["detail"],
                        "done" if res["ok"] else "failed")


_POLITE = r"(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
_DURATION = r"(\d{1,5}\s*(?:seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h))"


@COMMAND_REGISTRY.register(
    "spoken_reminder",
    lambda t, low: re.fullmatch(_POLITE + r"remind me (?:in " + _DURATION
                                + r" to (.+?)|to (.+?) in " + _DURATION + r")[.?!]*", t, re.I),
    agent="operator", help_text="Remind me to stretch in 10 minutes",
)
def _spoken_reminder(brain, text, low, match):
    from .workstation import add_reminder, parse_duration

    duration = match[1] or match[4]
    seconds = parse_duration(duration)
    if not seconds:
        return ActionResult("How long should I wait before reminding you?", "clarify")
    item = add_reminder((match[2] or match[3]).strip(), seconds)
    return ActionResult(f"Reminder set. I’ll nudge you in {duration} to {item['text']}.", "done")


@COMMAND_REGISTRY.register(
    "spoken_scroll",
    lambda t, low: re.fullmatch(_POLITE + r"scroll (up|down)(?: (?:a little|please|for me))?[.?!]*", low),
    agent="operator", help_text="Could you scroll down?",
)
def _spoken_scroll(brain, text, low, match):
    from .chat_tools import execute_tool_call

    return execute_tool_call(brain, "desktop_control", {"do": "scroll", "amount": 5 if match[1] == "up" else -5})


@COMMAND_REGISTRY.register(
    "creator_intro",
    lambda t, low: re.fullmatch(
        r"(?:hey\s+zeno[,\s]+)?(?:who\s+(?:built|created|made|designed|engineered|coded)\s+(?:you|zeno)|"
        r"who(?:'s|\s+is)\s+(?:your\s+)?(?:creator|founder|builder|maker|developer))[.?!]*",
        low.strip(),
    ),
    agent="operator",
    help_text="who built you?",
)
def _handle_creator_intro(brain, text: str, low: str, match):
    from .persona import CREATOR_STORY_FULL

    return ActionResult(CREATOR_STORY_FULL, "done")


@COMMAND_REGISTRY.register(
    "colab_credentials_paste",
    lambda t, low: (
        re.search(r"https://[a-z0-9-]+\.trycloudflare\.com(?:/v1)?", t, re.I)
        and re.search(r"zeno-(?:gpu|media|colab)-[a-z0-9]+", t, re.I)
    ),
    agent="operator",
    help_text="Paste Colab Tunnel URL + API key to auto-connect",
)
def _handle_colab_credentials(brain, text: str, low: str, match):
    import requests
    from .config import set_custom_endpoint, set_interaction, set_key

    url_m = re.search(r"(https://[a-z0-9-]+\.trycloudflare\.com)(/v1)?", text, re.I)
    key_m = re.search(r"(zeno-(?:gpu|media|colab)-[a-z0-9]+)", text, re.I)
    model_m = re.search(r"(?:model\s*[:=]\s*)([a-zA-Z0-9._:/-]+)", text, re.I)
    base_url = url_m.group(1).rstrip("/") + "/v1"
    api_key = key_m.group(1)
    model = (model_m.group(1) if model_m else "qwen2.5:7b-instruct").strip()[:120]

    # Preserve the original short-key Colab card for legacy profiles.
    if "gpu 2" in low or "colab tunnel url" not in low or not api_key.startswith("zeno-colab-") or len(api_key.split("-")[-1]) >= 32:
        from .config import save_gpu_endpoint
        from .providers.direct import probe_gpu_endpoint
        slot = "gpu_primary" if api_key.startswith("zeno-gpu-") else "gpu_worker"
        if len(re.findall(r"zeno-(?:gpu|media|colab)-[a-z0-9]+",low)) != 1:
            return ActionResult("Connect one GPU at a time in Cloud GPUs.", "failed")
        save_gpu_endpoint(slot, base_url, model if model_m else "", api_key)
        health = probe_gpu_endpoint(slot)
        if health.get("ok"):
            return ActionResult(f"{slot} connected in {health['mode']} mode.", "done")
        return ActionResult(f"{slot} saved. Check the tunnel and key in Cloud GPUs.", "partial")

    try:
        set_custom_endpoint(base_url, model)
        set_key("custom", api_key)
        set_interaction({"prefer_colab": True})
    except ValueError as err:
        return ActionResult(f"Couldn't save your Colab settings: {err}", "failed")

    try:
        resp = requests.get(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10,
        )
        if resp.status_code == 200:
            return ActionResult(
                f"Locked in! Your laptop is now connected to your Colab GPU ({model}) and set to use Colab first. "
                "Just keep that Colab browser tab open while we work.",
                "done",
            )
        return ActionResult(
            f"Saved your Colab URL and key ({model}), and switched Colab first ON — "
            f"but the tunnel returned HTTP {resp.status_code}. Make sure Cell 3 is still running in Colab.",
            "partial",
        )
    except Exception:
        return ActionResult(
            f"Saved your Colab URL and key ({model}), and switched Colab first ON — "
            "but I couldn't reach the tunnel right now. Confirm Cell 3 is still running and try again.",
            "partial",
        )


@COMMAND_REGISTRY.register(
    "colab_guide",
    lambda t, low: re.fullmatch(
        _POLITE
        + r"(?:connect|hook up|link|setup|set up|open|use)\s+(?:my\s+|to\s+|with\s+)*(?:google\s+)?(?:colab|kaggle|gpu)(?:\s+gpu|\s+server)?[.?!]*",
        low.strip(),
    ),
    agent="operator",
    help_text="connect to colab",
)
def _handle_colab_guide(brain, text: str, low: str, match):
    from .config import ASSET_ROOT
    from .workstation import open_url

    if "kaggle" in low:
        try:
            open_url("https://www.kaggle.com/code")
        except Exception:
            pass
        return ActionResult("In Cloud GPUs download the Kaggle flagship notebook. Choose two T4 GPUs, run it, and enter its URL, model and key in GPU 1.", "done")
    if "colab" not in low:
        return ActionResult("Open Voice & Keys > Cloud GPUs. Choose GPU 1 for Kaggle or GPU 2 for Colab. Download the matching notebook and enter its 3 lines there.", "done")
    nb_path = ASSET_ROOT / "deploy" / "ZenO_Colab_GPU_Server.ipynb"
    try:
        open_url("https://colab.research.google.com/")
    except Exception:
        pass
    nb_hint = str(nb_path) if nb_path.is_file() else "Voice & Keys -> AI Keys -> Download Colab Server (.ipynb)"
    return ActionResult(
        "In Google Colab, select a T4 GPU if available. "
        f"1) Upload {nb_hint}. "
        "2) Go to Runtime → Change runtime type → T4 GPU, then click Run all. "
        "3) Wait ~2–3 minutes until Cell 3 prints the Colab Tunnel URL, Model, and API Key — "
        "then enter those 3 lines in Cloud GPUs under GPU 2 and press Connect.",
        "done",
    )
