"""Settings + fillable API-key resolution.

Keys live in config/keys.json (git-ignored) or environment variables.
Resolution order: keys.json -> config.json -> environment -> "".
Status views always mask values.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from functools import wraps
from pathlib import Path


def hidden_subprocess_kwargs() -> dict:
    """Subprocess kwargs that keep console windows from flashing over the
    desktop app (the frozen exe is windowed; a child console app would
    otherwise pop a PowerShell/cmd window before every spoken reply)."""
    if sys.platform != "win32":
        return {}
    return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW


def _base_root() -> Path:
    # Frozen (PyInstaller): state/config live beside Zeno.exe, not in _internal.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT = _base_root()
# Bundled read-only assets (fonts, artwork): repo assets/ normally,
# PyInstaller's _internal/assets when frozen.
ASSET_ROOT = Path(getattr(sys, "_MEIPASS", ROOT)) if getattr(sys, "frozen", False) else ROOT
def _state_root() -> Path:
    installed = ROOT.parent.parent
    if (getattr(sys, "frozen", False) and ROOT.parent.name == "versions"
            and (installed / "install.marker").is_file()):
        return installed
    return ROOT


STATE_ROOT = _state_root()
CONFIG_DIR = STATE_ROOT / "config"
DATA_DIR = STATE_ROOT / "data"

KEY_PROVIDERS = (
    # hub name, env vars (first hit wins)
    ("gemini", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
    ("openai", ("OPENAI_API_KEY",)),
    ("claude", ("ANTHROPIC_API_KEY",)),
    ("groq", ("GROQ_API_KEY",)),
    ("deepseek", ("DEEPSEEK_API_KEY",)),
    ("openrouter", ("OPENROUTER_API_KEY",)),
    ("nvidia", ("NVIDIA_API_KEY", "NVAPI_KEY")),
    ("opencode", ("OPENCODE_API_KEY",)),
    ("meta", ("META_ACCESS_TOKEN", "INSTAGRAM_ACCESS_TOKEN")),
    ("custom", ("CUSTOM_API_KEY",)),
)
PROVIDER_NAMES = tuple(n for n, _ in KEY_PROVIDERS)
_settings_lock = threading.RLock()


def _mutates_settings(function):
    @wraps(function)
    def update(*args, **kwargs):
        with _settings_lock:
            return function(*args, **kwargs)
    return update


def _write_settings(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG_DIR, delete=False) as file:
        pending = Path(file.name)
        json.dump(cfg, file, indent=2)
    try:
        pending.replace(CONFIG_DIR / "config.json")
    finally:
        pending.unlink(missing_ok=True)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


@_mutates_settings
def save_ollama_chat_model(name):
    path = CONFIG_DIR / "config.json"
    cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    cfg["ollama_chat_model"] = name
    _write_settings(cfg)


def load_settings() -> dict:
    cfg = _read_json(CONFIG_DIR / "config.json")
    example = _read_json(CONFIG_DIR / "config.example.json")
    merged = {**example, **cfg}
    merged.setdefault("mode", "auto")
    merged.setdefault("default_model", "muse-ember-1.1-free")
    merged.setdefault(
        "free_models",
        ["big-pickle", "muse-ember-1.1-free", "deepseek-v4.1-flash-free"],
    )
    merged.setdefault("local_url", "http://127.0.0.1:4099")
    merged.setdefault("watch_caps", {"youtube_per_run": 10, "instagram_per_run": 20})
    merged.setdefault("store", {})
    merged.setdefault("autostart", False)
    merged.setdefault("morning_routine", False)
    merged.setdefault("morning_time", "08:00")
    merged.setdefault("morning_voice", False)
    merged.setdefault("boot_greeting", True)
    merged.setdefault("autonomy", {})
    # Companion mode: background ears off by default, spoken replies on by
    # default. followup_seconds is the hands-free window after the wake word.
    merged.setdefault("companion", {
        "always_listening": False, "voice_replies": True, "screen_watch": False,
        "followup_seconds": 12, "asr_model": "base.en",
    })
    merged.setdefault("planner", "auto")
    merged.setdefault("critic_llm", False)
    merged.setdefault("active_mode", "default")
    merged.setdefault("desk_presets", {
        "default": {"apps": [], "urls": [], "smart_home": []},
        "business": {"apps": ["code"], "urls": [], "smart_home": []},
        "trader": {"apps": [], "urls": [], "smart_home": []},
        "school": {"apps": [], "urls": [], "smart_home": []},
        "student": {"apps": [], "urls": [], "smart_home": []},
    })
    merged.setdefault("broker", {})
    merged.setdefault("ads", {})
    return merged


AUTONOMY_ACTIONS = ("publish", "send", "build", "deploy", "trade")


def get_autonomy() -> dict:
    """Per-action autonomy policy: 'auto' runs when connected, 'approval' queues."""
    raw = load_settings().get("autonomy_confirmed")
    raw = raw if isinstance(raw, dict) else {}
    return {action: "auto" if raw.get(action) == "auto" else "approval"
            for action in AUTONOMY_ACTIONS}


def autonomy_allows(action: str) -> bool:
    return get_autonomy().get(action) == "auto"


@_mutates_settings
def set_audio_devices(input_device: str = "", output_device: str = "") -> dict:
    """Persist microphone/speaker choices for the streaming wake service."""
    cfg = _read_json(CONFIG_DIR / "config.json")
    audio = dict(cfg.get("audio") or {})
    if input_device:
        audio["input_device"] = input_device
    if output_device:
        audio["output_device"] = output_device
    cfg["audio"] = audio
    _write_settings(cfg)
    return audio


def interaction_settings() -> dict:
    value = load_settings().get("interaction")
    block = value if isinstance(value, dict) else {}
    return {"interruptions": block.get("interruptions") is True,
            "suggestions": block.get("suggestions", True) is True,
            "quiet_nights": block.get("quiet_nights", True) is True,
            "local_only": block.get("local_only", False) is True,
            "learn_routines": block.get("learn_routines", False) is True,
            "early_speech": block.get("early_speech", True) is True,
            "prefer_ollama": block.get("prefer_ollama", False) is True,
            "warm_fallback": block.get("warm_fallback", True) is True,
            "gpu_for_heavy": block.get("gpu_for_heavy", True) is True,
            "gpu_for_chat": block.get("gpu_for_chat", False) is True,
            "prefer_colab": block.get("prefer_colab", False) is True and "gpu_for_chat" not in block,
            "local_web_search": block.get("local_web_search", True) is True,
            "adaptive_context": block.get("adaptive_context", True) is True,
            "strict_docs": block.get("strict_docs", False) is True,
            "sound_cues": block.get("sound_cues", False) is True,
            "second_brain_ai_learn": block.get("second_brain_ai_learn", False) is True}


@_mutates_settings
def set_interaction(update: dict) -> dict:
    cfg = _read_json(CONFIG_DIR / "config.json")
    block = interaction_settings()
    for key, value in update.items():
        if key not in block or type(value) is not bool:
            raise ValueError("Choose an available on/off preference.")
        block[key] = value
    if update.get("prefer_colab") and "gpu_for_chat" not in update:
        block.pop("gpu_for_chat",None)
    elif "gpu_for_chat" in update:
        block["prefer_colab"] = False
        if update["gpu_for_chat"]:
            block["prefer_ollama"] = False
    cfg["interaction"] = block
    _write_settings(cfg)
    return block


@_mutates_settings
def select_zeno_mode(mode):
    """Apply a routing preset without touching credentials or other preferences."""
    if mode not in ("instant", "local", "power", "later"):
        raise ValueError("Choose Instant, Local or Power.")
    cfg = _read_json(CONFIG_DIR / "config.json")
    cfg["mode_intro_seen"] = True
    if mode != "later" and mode != cfg.get("zeno_mode"):
        block = dict(load_settings().get("interaction") or {})
        block.update(local_only=mode=="local", prefer_ollama=False, prefer_colab=False,
                     gpu_for_heavy=mode=="power", gpu_for_chat=False)
        cfg.update(zeno_mode=mode, mode="auto", interaction=block)
    _write_settings(cfg)
    return cfg.get("zeno_mode")


def companion_settings() -> dict:
    """Always-listening spoken-reply settings with safe defaults."""
    raw = load_settings().get("companion")
    raw = raw if isinstance(raw, dict) else {}
    try:
        followup = max(4, min(60, int(raw.get("followup_seconds") or 12)))
    except (TypeError, ValueError):
        followup = 12
    return {
        "always_listening": raw.get("always_listening") is True,
        "mic_enabled": raw.get("mic_enabled", True) is True,
        "voice_replies": bool(raw.get("voice_replies", True)),
        "screen_watch": raw.get("screen_watch_opt_in") is True,
        "cloud_vision": raw.get("cloud_vision") is True,
        "followup_seconds": followup,
        "asr_model": str(raw.get("asr_model") or "base.en"),
        "tamil_speech": raw.get("tamil_speech") is True,
    }


@_mutates_settings
def set_companion(**changes) -> dict:
    """Persist companion toggles (booleans, follow-up seconds, ASR model)."""
    cfg = _read_json(CONFIG_DIR / "config.json")
    raw = cfg.get("companion")
    block = dict(raw) if isinstance(raw, dict) else {}
    for key in ("always_listening", "mic_enabled", "voice_replies", "screen_watch", "cloud_vision","tamil_speech"):
        if key in changes and changes[key] is not None:
            if not isinstance(changes[key], bool):
                raise ValueError(f"{key} must be true or false.")
            block["screen_watch_opt_in" if key == "screen_watch" else key] = changes[key]
    if changes.get("followup_seconds") is not None:
        block["followup_seconds"] = max(4, min(60, int(changes["followup_seconds"])))
    if changes.get("asr_model"):
        block["asr_model"] = str(changes["asr_model"])[:40]
    cfg["companion"] = block
    _write_settings(cfg)
    return companion_settings()


@_mutates_settings
def set_default_model(model: str) -> str:
    """Persist the brain model used by the OpenCode desktop service."""
    model = (model or "").strip()[:120]
    if not model:
        raise ValueError("Choose a model first.")
    cfg = _read_json(CONFIG_DIR / "config.json")
    cfg["default_model"] = model
    _write_settings(cfg)
    return model


@_mutates_settings
def set_autonomy(action: str, mode: str) -> dict:
    action = (action or "").lower().strip()
    mode = (mode or "").lower().strip()
    if action not in AUTONOMY_ACTIONS:
        raise ValueError(f"unknown autonomy action {action!r}; known: {', '.join(AUTONOMY_ACTIONS)}")
    if mode not in ("auto", "approval"):
        raise ValueError("mode must be 'auto' or 'approval'")
    cfg = _read_json(CONFIG_DIR / "config.json")
    autonomy = get_autonomy()
    autonomy[action] = mode
    cfg["autonomy_confirmed"] = autonomy
    _write_settings(cfg)
    return get_autonomy()


def _keys_file() -> dict:
    return _read_json(CONFIG_DIR / "keys.json")


def instagram_account_id() -> str:
    meta = load_settings().get("meta") or {}
    return str(_keys_file().get("meta_ig_user_id") or meta.get("ig_user_id") or "").strip()


def resolve_key(provider: str) -> str:
    """Hub file -> config store/provider block -> env var -> ''."""
    p = provider.lower().strip()
    keys = _keys_file()
    if p == "gpu_worker":
        return gpu_endpoint(p)["api_key"]
    if p == "gpu_primary":
        p = "custom"
    if keys.get(p):
        return str(keys[p]).strip()
    cfg = load_settings()
    store = cfg.get("store") or {}
    if p == "woocommerce":
        return (store.get("consumer_key") or "") + ":" + (store.get("consumer_secret") or "")
    for name, envs in KEY_PROVIDERS:
        if name == p:
            for e in envs:
                if os.environ.get(e):
                    return os.environ[e].strip()
    return ""


def _write_keys(keys: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG_DIR, delete=False) as file:
        pending = Path(file.name)
        json.dump(keys, file, indent=2)
    try:
        pending.replace(CONFIG_DIR / "keys.json")
    finally:
        pending.unlink(missing_ok=True)


@_mutates_settings
def set_key(provider: str, value: str) -> None:
    p = provider.lower().strip()
    if p not in PROVIDER_NAMES:
        raise ValueError(f"unknown provider {provider!r}; known: {', '.join(PROVIDER_NAMES)}")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    keys = _keys_file()
    if value:
        keys[p] = value.strip()
    else:
        keys.pop(p, None)
    _write_keys(keys)
    if p == "custom":
        from .providers.direct import clear_gpu_cache
        clear_gpu_cache("gpu_primary")


@_mutates_settings
def save_connection_fields(section: str, fields: dict) -> None:
    if section == "instagram":
        keys = _keys_file()
        keys.update({{"ig_user_id": "meta_ig_user_id", "token": "meta"}[key]: value
                     for key, value in fields.items()})
        _write_keys(keys)
    else:
        cfg = _read_json(CONFIG_DIR / "config.json")
        current = load_settings().get(section)
        cfg[section] = {**(current if isinstance(current, dict) else {}), **fields}
        _write_settings(cfg)


@_mutates_settings
def clear_connection_fields(section: str, fields: tuple[str, ...]) -> None:
    """Remove form-owned values while preserving environment and advanced settings."""
    if section == "instagram":
        keys = _keys_file()
        for field in fields:
            keys.pop({"ig_user_id": "meta_ig_user_id", "token": "meta"}[field], None)
        _write_keys(keys)
        return
    cfg = _read_json(CONFIG_DIR / "config.json")
    current = cfg.get(section)
    if isinstance(current, dict):
        cfg[section] = {key: value for key, value in current.items() if key not in fields}
        _write_settings(cfg)


@_mutates_settings
def set_custom_endpoint(base_url: str = "", model: str = "") -> dict:
    """Persist the Custom provider's base URL + model in the keys hub.

    Stored as custom_base_url/custom_model in keys.json (git-ignored, same
    file as the API keys). Empty values clear the stored endpoint. The URL
    must be http(s); a trailing slash is trimmed because callers append
    /chat/completions and /models themselves.
    """
    base = (base_url or "").strip()
    if base:
        if not (base.startswith("http://") or base.startswith("https://")):
            raise ValueError("Base URL must start with https:// (or http://).")
        if len(base) > 300 or any(ch.isspace() for ch in base):
            raise ValueError("Base URL looks invalid — paste the full provider URL, e.g. https://api.example.com/v1")
        base = base.rstrip("/")
    model = (model or "").strip()[:120]
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    keys = _keys_file()
    keys.pop("custom_gpu_slot", None)
    if base:
        keys["custom_base_url"] = base
    else:
        keys.pop("custom_base_url", None)
    if model:
        keys["custom_model"] = model
    else:
        keys.pop("custom_model", None)
    _write_keys(keys)
    from .providers.direct import clear_gpu_cache
    clear_gpu_cache("gpu_primary")
    return {"base_url": base, "model": model}


def mask(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return "— missing"
    return "•••" + v[-4:] if len(v) > 4 else "•••"


def key_status() -> dict:
    return {name: mask(resolve_key(name)) for name in PROVIDER_NAMES}


def custom_endpoint() -> dict:
    cfg = load_settings()
    block = cfg.get("custom") or {}
    keys = _keys_file()
    return {
        "base_url": keys.get("custom_base_url", block.get("base_url") or ""),
        "model": keys.get("custom_model", block.get("model") or ""),
        "api_key": resolve_key("custom"),
    }


GPU_SLOTS = ("gpu_primary", "gpu_worker")


def gpu_endpoint(slot):
    if slot in ("custom", "gpu_primary"):
        return custom_endpoint()
    if slot != "gpu_worker":
        raise ValueError("Unknown GPU slot")
    media = load_settings().get("media") or {}
    keys = _keys_file()
    base = (keys.get("worker_base_url", media.get("worker_base_url")) or "").rstrip("/")
    if base and not base.endswith("/v1"):
        base += "/v1"
    return {"base_url": base,
            "model": keys.get("worker_model", media.get("worker_model", "")),
            "api_key": keys.get("worker_key") or os.getenv("GPU_WORKER_KEY") or media.get("worker_key", "")}


@_mutates_settings
def save_gpu_endpoint(slot, base_url, model, key=None):
    from urllib.parse import urlsplit
    from .providers.direct import clear_gpu_cache
    if slot not in GPU_SLOTS:
        raise ValueError("Unknown GPU slot")
    base = base_url.strip().rstrip("/")
    u = urlsplit(base)
    if base and (not u.hostname or u.username is not None or u.query or u.fragment
                 or any(c.isspace() for c in base) or len(base) > 300 or "\\" in base
                 or (u.scheme != "https" and not (u.scheme == "http" and u.hostname in ("localhost","127.0.0.1","::1")))):
        raise ValueError("Use an HTTPS tunnel or a local server address.")
    if base and not base.endswith("/v1"):
        base += "/v1"
    old = gpu_endpoint(slot)
    if base and not key and old["api_key"] and urlsplit(old["base_url"]).netloc != u.netloc:
        raise ValueError("Enter a new key when changing tunnel hosts.")
    keys = _keys_file()
    prefix = "worker" if slot == "gpu_worker" else "custom"
    field = "worker_key" if prefix == "worker" else "custom"
    if slot == "gpu_primary":
        keys["custom_gpu_slot"] = bool(base)
    keys[prefix+"_base_url"] = base
    keys[prefix+"_model"] = model.strip()[:120] if base else ""
    if not base:
        keys.pop(field, None)
    elif key:
        keys[field] = key.strip()
    _write_keys(keys)
    clear_gpu_cache(slot)


def primary_gpu_configured():
    """Distinguish an explicit cloud slot from legacy direct-only API servers."""
    return _keys_file().get("custom_gpu_slot") is True
