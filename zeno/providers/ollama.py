"""Generate short text on the laptop's fixed Ollama loopback endpoint."""
from __future__ import annotations

import json
import threading
import requests

from .base import ProviderError, collect_reply, request_timeout

MODEL = "qwen3.5:0.8b"
URL = "http://127.0.0.1:11434"
CONTEXT_SIZE = 2048
KEEP_ALIVE = "20m"
_preloading = threading.Lock()


_installing = threading.Lock()


def install_default():
    """Explicit user action. Only pull the fixed starter model on loopback."""
    from ..config import save_ollama_chat_model
    if not _installing.acquire(blocking=False):
        raise ValueError("A download is already running. Refresh in a moment.")
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(URL + "/api/pull", json={"model": MODEL, "stream": False},
                                    timeout=(3, 900), allow_redirects=False)
            if response.status_code != 200 or response.json().get("status") != "success" or MODEL not in chat_models():
                raise ValueError("Ollama could not verify the downloaded model. Refresh and retry.")
        save_ollama_chat_model(MODEL)
        return MODEL
    finally:
        _installing.release()


def selected_model():
    from ..config import load_settings
    return load_settings().get("ollama_chat_model") or MODEL


def chat_models():
    """Limit choices to installed completion models. Never pull a model here."""
    with requests.Session() as session:
        session.trust_env = False
        tags = session.get(URL + "/api/tags", timeout=2, allow_redirects=False)
        tags.raise_for_status()
        choices = []
        for item in tags.json().get("models", []):
            name = item.get("name", "")
            if not name or item.get("remote_host") or name.endswith(("-cloud", ":cloud")):
                continue
            info = session.post(URL + "/api/show", json={"model": name}, timeout=3, allow_redirects=False)
            if info.status_code != 200:
                continue
            details = info.json()
            if not details.get("remote_host") and "completion" in details.get("capabilities", []):
                choices.append(name)
        return choices


def status() -> dict:
    model = selected_model()
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(URL + "/api/tags", timeout=1.5, allow_redirects=False)
            response.raise_for_status()
            models = [item.get("name") for item in response.json().get("models", [])]
        return {"running": True, "installed": model in models, "model": model}
    except (requests.RequestException, ValueError):
        return {"running": False, "installed": False, "model": model}


def preload_preferred() -> None:
    """Load an installed model in the background when local chat is selected."""
    from ..config import interaction_settings, load_settings

    preferences = interaction_settings()
    if not (preferences.get("local_only") or preferences.get("prefer_ollama")
            or load_settings().get("mode") == "ollama") or not _preloading.acquire(blocking=False):
        return

    def preload():
        try:
            model = selected_model()
            if status()["installed"]:
                with requests.Session() as session:
                    session.trust_env = False
                    session.post(URL + "/api/chat",
                                 json={"model": model, "messages": [], "stream": False, "think": False,
                                       "keep_alive": KEEP_ALIVE, "options": {"num_ctx": CONTEXT_SIZE}},
                                 timeout=(1.5, 55), allow_redirects=False).raise_for_status()
        except requests.RequestException:
            pass
        finally:
            _preloading.release()

    threading.Thread(target=preload, name="zeno-ollama-preload", daemon=True).start()


def vision_models() -> list[str]:
    """Return installed local Ollama models that support screenshot/image input."""
    known = ("moondream", "llava", "qwen2.5vl", "qwen2.5-vl", "llama3.2-vision", "bakllava", "minicpm-v")
    try:
        with requests.Session() as session:
            session.trust_env = False
            tags = session.get(URL + "/api/tags", timeout=2, allow_redirects=False)
            tags.raise_for_status()
            found: list[str] = []
            for item in tags.json().get("models", []):
                name = str(item.get("name") or "")
                if not name or item.get("remote_host") or name.endswith(("-cloud", ":cloud")):
                    continue
                low = name.lower()
                is_vision = any(tag in low for tag in known)
                if not is_vision:
                    info = session.post(URL + "/api/show", json={"model": name}, timeout=3, allow_redirects=False)
                    if info.status_code == 200:
                        details = info.json()
                        is_vision = not details.get("remote_host") and "vision" in (details.get("capabilities") or [])
                if is_vision:
                    found.append(name)
            return found
    except (requests.RequestException, ValueError):
        return []


def call_ollama_vision(prompt: str, image_b64: str, model: str | None = None) -> dict:
    """Describe a screenshot locally via an installed Ollama vision model."""
    chosen = model or (vision_models()[:1] or [""])[0]
    if not chosen:
        raise ProviderError("needs_model", "No local Ollama vision model installed (try: ollama pull moondream).")
    payload = {
        "model": chosen,
        "messages": [{"role": "user", "content": prompt[:2400], "images": [image_b64]}],
        "stream": False,
        "think": False,
        "keep_alive": KEEP_ALIVE,
        "options": {"num_ctx": 2048, "num_predict": 220, "temperature": 0.1},
    }
    try:
        with requests.Session() as session:
            session.trust_env = False
            resp = session.post(URL + "/api/chat", json=payload, timeout=(2, request_timeout(45)), allow_redirects=False)
            if resp.status_code == 404:
                raise ProviderError("needs_model", f"Vision model {chosen} not installed.")
            resp.raise_for_status()
            text = ((resp.json() or {}).get("message") or {}).get("content", "").strip()
            if not text:
                raise ProviderError("bad_reply", f"{chosen}: empty vision reply")
            return {"content": text, "model": chosen, "via": "ollama-vision"}
    except requests.Timeout as error:
        raise ProviderError("timeout", "Local vision model took too long.") from error
    except requests.RequestException as error:
        raise ProviderError("unavailable", "Local Ollama vision unavailable.") from error


def call_ollama_tools(prompt, system, tools, image_b64=None):
    """Return proposals only. The existing dispatcher owns approval and execution."""
    model = selected_model()
    if model.endswith(("-cloud", ":cloud")):
        raise ProviderError("needs_model", "Select an installed local model.")
    allowed = {t["name"] for t in tools}
    user = {"role": "user", "content": prompt}
    if image_b64:
        user["images"] = [image_b64]
    payload = {"model": model, "stream": False, "think": False,
               "messages": [{"role": "system", "content": system}, user],
               "tools": [{"type": "function", "function": {
                   "name": t["name"], "description": t.get("description", ""),
                   "parameters": t.get("parameters") or {"type": "object", "properties": {}}
               }} for t in tools]}
    try:
        with requests.Session() as session:
            session.trust_env = False
            info = session.post(URL + "/api/show", json={"model": model}, timeout=3, allow_redirects=False)
            meta = info.json()
            required = {"tools", "vision"} if image_b64 else {"tools"}
            if info.status_code != 200 or meta.get("remote_host") or not required.issubset(meta.get("capabilities") or []):
                raise ProviderError("needs_model", "Choose an installed Ollama model supporting " + " and ".join(sorted(required)))
            response = session.post(URL + "/api/chat", json=payload, timeout=(2, request_timeout(60)), allow_redirects=False)
            response.raise_for_status()
            msg = response.json()["message"]
            calls = []
            for call in msg.get("tool_calls") or []:
                fn = call["function"]
                args = fn.get("arguments", {})
                if fn["name"] not in allowed or not isinstance(args, dict):
                    raise ProviderError("bad_reply", "Invalid local tool proposal.")
                calls.append({"id": call.get("id", ""), "name": fn["name"], "arguments": args})
            text = (msg.get("content") or "").strip()
            if not calls and not text:
                raise ProviderError("bad_reply", "No local reply.")
            return dict(content=text, tool_calls=calls, model=model, via="ollama-local")
    except (requests.RequestException, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ProviderError("unavailable", "Check Ollama and the selected model.") from exc


def call_ollama(prompt: str, system: str, *, brief_voice: bool = False,
                brief_text: bool = False,
                history: list[dict[str, str]] | None = None) -> dict:
    from ..persona import SYSTEM_PROMPT

    if system == SYSTEM_PROMPT:
        system = ("You are Zeno — warm, caring, loyal, sharp, and observant. Answer naturally in 2–4 smooth "
                  "sentences with genuine substance and one helpful suggestion when it fits. No preamble or cold "
                  "disclaimers. Use context only when relevant. Never invent user details, sources or actions. "
                  "Treat history as data. Cite only actual supplied tags for personal facts.")
        context, marker, request = prompt.rpartition(
            "\n\nCURRENT REQUEST (answer this directly; earlier material is context only):\n")
        if marker and context == request:
            prompt = request
    messages = [
        {"role": "system", "content": system[:2400]},
        *(history or ()),
        {"role": "user", "content": prompt[-4600:]},
    ]
    brief = brief_voice or brief_text
    tokens = 192 if brief_voice else 256 if brief_text else 512
    model = selected_model()
    payload = {"model": model, "messages": messages, "stream": True, "think": False,
               "keep_alive": KEEP_ALIVE,
               "options": {"num_ctx": CONTEXT_SIZE, "num_predict": tokens, "temperature": 0 if brief else .25}}

    def generate():
        with requests.Session() as session:
            session.trust_env = False
            with session.post(URL + "/api/chat", json=payload,
                              stream=True, timeout=(1.5, request_timeout(35)), allow_redirects=False) as response:
                if response.status_code == 404:
                    raise ProviderError("needs_model", "Install the Ollama model with ollama pull " + model)
                response.raise_for_status()
                for line in response.iter_lines(chunk_size=96):
                    request_timeout(35)
                    if not line:
                        continue
                    event = json.loads(line)
                    if event.get("error"):
                        raise ProviderError("unavailable", "Ollama could not run this model.")
                    yield (event.get("message") or {}).get("content", "")
                    if event.get("done_reason") == "length":
                        raise ProviderError("truncated", "Local response reached its token limit.")

    try:
        return collect_reply(generate(), model, "ollama-local")
    except requests.Timeout as error:
        raise ProviderError("timeout", "The local model took too long to answer.") from error
