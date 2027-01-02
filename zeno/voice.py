"""Three distinct assistant speakers with streaming neural synthesis.

Oliver uses British Oliver, Zeno uses American Guy, and Emily uses Irish
Emily. Zeno also supports offline synthesis. The legacy DSP helpers remain
available for callers, while these profiles use natural pitch and no warp.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from contextvars import ContextVar
from pathlib import Path
from typing import Callable

from .config import ASSET_ROOT, CONFIG_DIR, DATA_DIR, ROOT, hidden_subprocess_kwargs, load_settings

TARGET_SR = 22050
PITCH_FLOOR = 0.75
DEFAULT_PROFILE = "zeno"
_BUILTIN_PROFILES = {
    "zeno_oliver": {
        "label": "Oliver",
        "description": "British male \u00b7 George (Kokoro offline) / Oliver (Edge). Calm, clear delivery.",
        "edge_voice": "en-GB-OliverNeural",
        "kokoro_voice": "bm_george",
        "kokoro_lang": "en-gb",
        "sapi_voice": "Microsoft George",
        "engine": "edge",
        "pitch": 1.0,
        "intensity": 0.0,
        "rate": 0,
        "edge_rate": "-2%",
        "fallback_engines": [
            "sapi"
        ]
    },
    "zeno": {
        "label": "Zeno",
        "description": "American male \u00b7 Michael (Kokoro offline) / Brian (Edge). Warm, conversational delivery.",
        "edge_voice": "en-US-BrianNeural",
        "kokoro_voice": "am_michael",
        "kokoro_lang": "en-us",
        "sapi_voice": "Microsoft David Desktop",
        "piper_model": "data/piper_models/en_GB-alan-medium.onnx",
        "engine": "edge",
        "pitch": 1.0,
        "intensity": 0.0,
        "rate": 0,
        "edge_rate": "+0%",
        "fallback_engines": [
            "piper",
            "sapi",
            "espeak"
        ]
    },
    "zeno_emily": {
        "label": "Emily",
        "description": "British/Irish female \u00b7 Emma (Kokoro offline) / Emily (Edge). Direct, natural delivery.",
        "edge_voice": "en-IE-EmilyNeural",
        "kokoro_voice": "bf_emma",
        "kokoro_lang": "en-gb",
        "sapi_voice": "Microsoft Zira Desktop",
        "engine": "edge",
        "pitch": 1.0,
        "intensity": 0.0,
        "rate": 0,
        "edge_rate": "+0%",
        "fallback_engines": [
            "sapi"
        ]
    }
}
SAMPLE_LINE = "Ready whenever you are. Give me the first thing on your list."


# ── profiles ───────────────────────────────────────────────────────────────

def load_profiles() -> dict:
    profiles = {key: dict(value) for key, value in _BUILTIN_PROFILES.items()}
    # Keep existing offline model locations while retiring speed/effect presets.
    try:
        data = json.loads((CONFIG_DIR / "voices.json").read_text(encoding="utf-8"))
        for name, overrides in data.items():
            if isinstance(overrides, dict) and _normalize_profile_name(name) == "zeno":
                model = overrides.get("piper_model")
                if isinstance(model, str) and model.strip():
                    profiles["zeno"]["piper_model"] = model
    except (OSError, ValueError, AttributeError):
        pass
    return profiles


def _normalize_profile_name(name: str) -> str:
    n = (name or "").lower().strip()
    if n.startswith("aurelius_"):
        n = "zeno_" + n[len("aurelius_"):]
    aliases = {
        "oliver": "zeno_oliver", "emily": "zeno_emily",
        "zeno_villain": "zeno_oliver", "zeno_prime": "zeno_oliver",
        "zeno_whisper": "zeno_oliver", "zeno_cold": "zeno_oliver",
        "zeno_natural": "zeno", "zeno_brief": "zeno",
        "zeno_offline": "zeno", "zeno_villain_sapi": "zeno",
        "zeno_hindi": "zeno", "zeno_alert": "zeno",
    }
    return aliases.get(n, n)


def get_profile(name: str | None = None) -> tuple[str, dict]:
    profiles = load_profiles()
    name = _normalize_profile_name(name or DEFAULT_PROFILE)
    if name not in profiles:
        name = DEFAULT_PROFILE
    return name, profiles[name]


def _read_voice_state() -> dict:
    try:
        return json.loads((CONFIG_DIR / "voice_state.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


KOKORO_VOICES: dict[str, dict[str, str]] = {
    "am_michael": {"label": "Michael (US Male)", "lang": "en-us", "style": "Calm, warm, natural"},
    "bm_george": {"label": "George (UK Male)", "lang": "en-gb", "style": "Crisp, poised, classic"},
    "bf_emma": {"label": "Emma (UK Female)", "lang": "en-gb", "style": "Direct, clear"},
    "bm_lewis": {"label": "Lewis (UK Male)", "lang": "en-gb", "style": "Warm, smooth"},
    "bm_daniel": {"label": "Daniel (UK Male)", "lang": "en-gb", "style": "Balanced, clear"},
    "am_adam": {"label": "Adam (US Male)", "lang": "en-us", "style": "Bright, crisp"},
    "am_onyx": {"label": "Onyx (US Male)", "lang": "en-us", "style": "Deep, steady"},
    "af_heart": {"label": "Heart (US Female)", "lang": "en-us", "style": "Warm, expressive"},
    "bf_isabella": {"label": "Isabella (UK Female)", "lang": "en-gb", "style": "Smooth, natural"},
}
DEFAULT_KOKORO_SPEED = 1.08
_VOICE_STATE_LOCK = threading.RLock()
_HINDI_SCRIPT = re.compile(r"[ऄ-हक़-ॡ]")
_TAMIL_SCRIPT = re.compile(r"[\u0b80-\u0bff]")
HINDI_SAMPLE_LINE = "नमस्ते। बताइए, आज मैं आपकी क्या मदद करूँ?"


def _update_voice_state(changes: dict, *, reset: tuple = ()) -> None:
    with _VOICE_STATE_LOCK:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        state = _read_voice_state()
        for key in reset:
            state.pop(key, None)
        state.update(changes)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG_DIR, delete=False) as output:
            temp = Path(output.name)
            json.dump(state, output)
        try:
            temp.replace(CONFIG_DIR / "voice_state.json")
        finally:
            temp.unlink(missing_ok=True)


def private_voice_enabled() -> bool:
    return _read_voice_state().get("private_voice") is True


def voice_is_local() -> bool:
    from .config import interaction_settings

    return private_voice_enabled() or bool(interaction_settings().get("local_only"))


def change_voice_settings(*, voice=None, speed=None, private=None) -> None:
    changes = {}
    if voice is not None:
        if not isinstance(voice, str) or (voice and voice not in KOKORO_VOICES):
            raise ValueError("Choose a voice from the Kokoro list.")
        changes["kokoro_voice"] = voice
    if speed is not None:
        if type(speed) not in (int, float) or not 0.85 <= speed <= 1.35:
            raise ValueError("Choose a speed from 0.85× to 1.35×.")
        changes["kokoro_speed"] = round(speed, 2)
    if private is not None:
        if type(private) is not bool:
            raise ValueError("Private voice needs an on or off setting.")
        changes["private_voice"] = private
    if changes:
        _update_voice_state(changes)
    if private is True:
        stop_playback()



def kokoro_voice_catalog() -> list[dict]:
    """Return all curated local Kokoro voices with labels and ready state."""
    ready = kokoro_ready()
    return [
        {"id": vid, "label": meta["label"], "lang": meta["lang"], "style": meta["style"], "ready": ready}
        for vid, meta in KOKORO_VOICES.items()
    ]


def kokoro_voice_override() -> str:
    saved = str(_read_voice_state().get("kokoro_voice") or "").strip().lower()
    return saved if saved in KOKORO_VOICES else ""


def current_kokoro_voice(profile_name: str | None = None) -> str:
    saved = kokoro_voice_override()
    if saved in KOKORO_VOICES:
        return saved
    _, prof = get_profile(profile_name or current_profile())
    return str(prof.get("kokoro_voice") or "am_michael")


def set_kokoro_voice(voice_id: str) -> bool:
    vid = (voice_id or "").strip().lower()
    if vid not in KOKORO_VOICES:
        return False
    _update_voice_state({"kokoro_voice": vid, "chosen": True})
    return True


def current_kokoro_speed() -> float:
    raw = _read_voice_state().get("kokoro_speed")
    try:
        val = float(raw) if raw is not None else DEFAULT_KOKORO_SPEED
        return max(0.85, min(1.35, round(val, 2)))
    except (TypeError, ValueError):
        return DEFAULT_KOKORO_SPEED


def set_kokoro_speed(speed: float) -> float:
    val = max(0.85, min(1.35, round(float(speed), 2)))
    _update_voice_state({"kokoro_speed": val})
    return val


def set_default_profile(name: str) -> bool:
    name = _normalize_profile_name(name or "")
    if name not in load_profiles():
        return False
    _update_voice_state({"profile": name, "chosen": True}, reset=("kokoro_voice",))
    return True


def voice_chosen() -> bool:
    return bool(_read_voice_state().get("chosen"))


def current_profile() -> str:
    name = _normalize_profile_name(str(_read_voice_state().get("profile") or DEFAULT_PROFILE))
    return name if name in load_profiles() else DEFAULT_PROFILE


def save_profile_override(name: str, overrides: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    path = CONFIG_DIR / "voices.json"
    data = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        data = {}
    data.setdefault(name, {}).update(overrides)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── engine availability ────────────────────────────────────────────────────

def _has_edge_tts() -> bool:
    try:
        import edge_tts  # noqa: F401
        return True
    except Exception:
        return False


def _has_miniaudio() -> bool:
    try:
        import miniaudio  # noqa: F401
        return True
    except Exception:
        return False


def _has_piper() -> bool:
    if shutil.which("piper"):
        return True
    try:
        import importlib.util

        return (importlib.util.find_spec("piper_tts") is not None
                or importlib.util.find_spec("piper") is not None)
    except Exception:
        return False


def _kokoro_model_paths() -> tuple[Path, Path] | None:
    """Keep model and voices together. Prefer the vetted pair shipped with the app."""
    for base in (ASSET_ROOT / "kokoro_models", DATA_DIR / "kokoro_models", ROOT / "data" / "kokoro_models"):
        voices = base / "voices-v1.0.bin"
        if not voices.is_file():
            continue
        for model_name in ("kokoro-v1.0.int8.onnx", "kokoro-v1.0.onnx", "kokoro-v1.0.fp16.onnx"):
            model = base / model_name
            if model.is_file():
                return model, voices
    return None


def _has_kokoro() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("kokoro_onnx") is not None
    except Exception:
        return False


def kokoro_ready() -> bool:
    return _has_kokoro() and _kokoro_model_paths() is not None


def kokoro_preferred() -> bool:
    """A fresh bundled install starts locally. Respect explicit Studio choices."""
    state = _read_voice_state()
    if "kokoro_voice" in state:
        return str(state["kokoro_voice"]).strip().lower() in KOKORO_VOICES
    if state.get("profile") or state.get("chosen"):
        return False
    paths = _kokoro_model_paths()
    return bool(paths and paths[0].parent == ASSET_ROOT / "kokoro_models")


def available_engines() -> dict:
    return {
        "kokoro-neural": kokoro_ready(),
        "edge-neural": _has_edge_tts() and (_has_miniaudio() or bool(shutil.which("ffmpeg"))),
        "piper": _has_piper(),
        "windows-sapi": sys.platform == "win32",
        "espeak-ng": bool(shutil.which("espeak-ng")),
    }


def sapi_voices() -> list[str]:
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Add-Type -AssemblyName System.Speech; "
             "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
             "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"],
            capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
        return [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
    except Exception:
        return []


def voice_collection_report() -> str:
    profiles = load_profiles()
    engines = available_engines()
    lines = ["VOICE COLLECTION — Oliver, Zeno and Emily"]
    cur = current_profile()
    for name, p in profiles.items():
        lines.append(
            f"• {name}{'  ← ACTIVE' if name == cur else ''}: "
            f"engine={p.get('engine')} edge={p.get('edge_voice')} "
            f"pitch={p.get('pitch')} warp={p.get('intensity')}")
    lines.append("Engines: " + ", ".join(
        f"{k}={'ready' if v else 'unavailable'}" for k, v in engines.items()))
    sv = sapi_voices()
    if sv:
        lines.append("Windows voices: " + ", ".join(sv))
    lines.append("Commands: voice test | voice say <text> | voice set <profile> | voice setup | voice on/off")
    return "\n".join(lines)


# ── WAV IO + DSP warp v2 (stdlib only, original implementation) ───────────

def read_wav_mono(path: Path) -> tuple[list[float], int]:
    with wave.open(str(path), "rb") as w:
        nch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError(f"expected 16-bit wav, got sampwidth={sw}")
    vals = struct.unpack("<" + "h" * (len(raw) // 2), raw)
    if nch > 1:
        mono = [sum(vals[i:i + nch]) / nch for i in range(0, len(vals), nch)]
    else:
        mono = [float(v) for v in vals]
    return [v / 32768.0 for v in mono], sr


def write_wav_mono(path: Path, samples: list[float], sr: int = TARGET_SR) -> None:
    frames = b"".join(
        struct.pack("<h", max(-32767, min(32767, int(s * 32767)))) for s in samples)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(frames)


def _resample(samples: list[float], factor: float) -> list[float]:
    """Linear-interp resample: factor<1 lowers pitch (and slows)."""
    if factor == 1.0 or not samples:
        return list(samples)
    out_len = max(1, int(len(samples) / factor))
    out = []
    last = len(samples) - 1
    for i in range(out_len):
        pos = i * factor
        j = int(pos)
        frac = pos - j
        a = samples[j]
        b = samples[j + 1] if j + 1 <= last else a
        out.append(a + (b - a) * frac)
    return out


def _resample_np(arr, factor: float):
    import numpy as np

    if factor == 1.0 or len(arr) == 0:
        return arr.copy()
    out_len = max(1, int(len(arr) / factor))
    positions = np.arange(out_len, dtype=np.float64) * factor
    return np.interp(positions, np.arange(len(arr), dtype=np.float64), arr)


def _lowpass_np(signal, coeff: float):
    """One-pole lowpass (same recurrence as the Python loop) via a truncated
    exponential kernel — C-speed convolution instead of a Python loop."""
    import numpy as np

    kernel = coeff * (1.0 - coeff) ** np.arange(256, dtype=np.float64)
    return np.convolve(signal, kernel)[:len(signal)]


def _warp_samples_np(samples: list[float], sr: int, pitch: float, intensity: float) -> list[float]:
    """Vectorized twin of the pure-Python warp: identical stages/math,
    dramatically less per-sentence latency on the reply path."""
    import numpy as np

    pitch = max(PITCH_FLOOR, min(1.5, pitch))
    arr = np.asarray(samples, dtype=np.float64)
    x = _resample_np(arr, pitch)
    if intensity <= 0 or len(x) == 0:
        return x.tolist()
    inten = max(0.0, min(1.0, intensity))
    n = len(x)
    sub = _resample_np(x, 0.5)[:n]
    lp = _lowpass_np(sub, 0.18)
    mixed = x + 0.38 * inten * lp
    d_late = max(1, int(0.021 * sr))
    if d_late < n:
        mixed[d_late:] += 0.28 * inten * x[:-d_late]
    d1 = max(1, int(0.0085 * sr))
    d2 = max(1, int(0.0132 * sr))
    g1, g2 = 0.35 * inten, -0.22 * inten
    ring = 0.06 * inten * x * np.sin(2 * np.pi * 46 * np.arange(n) / sr)
    comb = mixed + ring
    if d1 < n:
        comb[d1:] += g1 * mixed[:-d1]
    if d2 < n:
        comb[d2:] += g2 * mixed[:-d2]
    knee = 0.45
    drive = 1.0 + 1.6 * inten
    norm = float(np.tanh(drive * knee)) / knee
    excess = np.clip((np.abs(comb) - knee) / 0.55, 0.0, 1.0) * inten
    sat = np.tanh(drive * comb) / (norm * drive)
    wet = (1.0 - excess) * comb + excess * sat
    lp2 = _lowpass_np(wet, 0.45 + 0.3 * inten)
    out = (1.0 - inten * 0.55) * x + (inten * 0.55) * lp2
    peak = float(np.max(np.abs(out))) if n else 0.0
    out *= 0.89 / (peak or 1.0)
    fade = min(int(0.005 * sr), max(1, n // 20))
    if 0 < fade <= n:
        ramp = np.ones(n)
        ramp[:fade] *= np.arange(fade, dtype=np.float64) / fade
        ramp[n - fade:] *= np.arange(fade - 1, -1, -1, dtype=np.float64) / fade
        out *= ramp
    return out.tolist()


def warp_samples(samples: list[float], sr: int, pitch: float = 0.78,
                 intensity: float = 0.65) -> list[float]:
    try:
        import numpy  # noqa: F401
    except Exception:
        return _warp_samples_py(samples, sr, pitch, intensity)
    return _warp_samples_np(samples, sr, pitch, intensity)


def _warp_samples_py(samples: list[float], sr: int, pitch: float = 0.78,
                 intensity: float = 0.65) -> list[float]:
    """Villain warp: deep pitch + sub weight + subtle comb + peak saturation."""
    pitch = max(PITCH_FLOOR, min(1.5, pitch))  # floor: below 0.75 = cartoon
    x = _resample(samples, pitch)
    if intensity <= 0:
        return x
    inten = max(0.0, min(1.0, intensity))
    n = len(x)
    # Octave-down sub layer (lowpassed half-rate copy), mixed underneath.
    sub = _resample(x, 0.5)
    sub_g = 0.38 * inten
    # Layered late copy (~21 ms, the reference Ultron "many voices" layer):
    # a second, slightly delayed voice underneath makes the metallic mask.
    d_late = max(1, int(0.021 * sr))
    mixed = []
    lp = 0.0
    for i in range(n):
        s = sub[i] if i < len(sub) else 0.0
        lp += 0.18 * (s - lp)
        late = x[i - d_late] if i >= d_late else 0.0
        mixed.append(x[i] + sub_g * lp + 0.28 * inten * late)
    # Feed-forward comb resonance — subtle shell (felt, not heard as effect).
    d1 = max(1, int(0.0085 * sr))
    d2 = max(1, int(0.0132 * sr))
    g1, g2 = 0.35 * inten, -0.22 * inten
    comb = []
    for i in range(n):
        # Faint 46 Hz ring modulation: digital buzz inside the mask.
        v = mixed[i] + 0.06 * inten * x[i] * math.sin(2 * math.pi * 46 * i / sr)
        if i - d1 >= 0:
            v += g1 * mixed[i - d1]
        if i - d2 >= 0:
            v += g2 * mixed[i - d2]
        comb.append(v)
    # Soft-knee saturation: dry below the knee, tanh grit only on peaks.
    knee = 0.45
    drive = 1.0 + 1.6 * inten
    norm = math.tanh(drive * knee) / knee if knee else 1.0
    out = []
    lp2 = 0.0
    for i in range(n):
        v = comb[i]
        excess = max(0.0, min(1.0, (abs(v) - knee) / 0.55)) * inten
        sat = math.tanh(drive * v) / (norm * drive) if norm else v
        wet = (1.0 - excess) * v + excess * sat
        lp2 += (0.45 + 0.3 * inten) * (wet - lp2)  # darkens highs = menace
        out.append((1.0 - inten * 0.55) * x[i] + (inten * 0.55) * lp2)
    peak = max((abs(v) for v in out), default=0.0) or 1.0
    gain = 0.89 / peak
    fade = min(int(0.005 * sr), max(1, n // 20))
    for i in range(n):
        g = gain
        if i < fade:
            g *= i / fade
        elif i >= n - fade:
            g *= (n - 1 - i) / fade
        out[i] *= g
    return out


def warp_wav(src: Path, dst: Path, pitch: float, intensity: float) -> None:
    samples, sr = read_wav_mono(src)
    if sr != TARGET_SR:
        samples = _resample(samples, sr / TARGET_SR)
        sr = TARGET_SR
    write_wav_mono(dst, warp_samples(samples, sr, pitch, intensity), sr)


def estimate_pitch_hz(samples: list[float], sr: int) -> float:
    """Crude zero-crossing pitch estimate (accurate on tones, rough on speech)."""
    if not samples:
        return 0.0
    win = min(len(samples), sr // 2)
    start = max(0, (len(samples) - win) // 2)
    seg = samples[start:start + win]
    crossings = sum(1 for i in range(1, len(seg)) if (seg[i - 1] < 0) != (seg[i] < 0))
    return crossings / 2.0 * sr / max(1, len(seg))


# ── synthesis engines (each writes a wav; Edge decodes via miniaudio/ffmpeg) ─

# Chosen per reply; voice previews and manual speech keep the selected profile.
# Values are (SAPI rate delta, Edge rate delta %, Edge pitch, SAPI pitch).
# Edge deltas are ADDED to the profile's own edge_rate, so the selected
# voice (e.g. Whisper at +5%) keeps its character and just gets faster or
# slower per emotion — never replaced by the delivery's absolute rate.
spoken_delivery: ContextVar[str] = ContextVar("spoken_delivery", default="natural")
_DELIVERY = {
    "natural": (0, 0, "", "normal"),
    "gentle": (-4, -10, "-5%", "lower"),
    "bright": (2, 6, "+10%", "higher"),
    "excited": (2, 6, "+10%", "higher"),
    "proud": (2, 4, "+8%", "higher"),
    "playful": (2, 4, "+7%", "higher"),
    "annoyed": (3, 6, "+3%", "higher"),
    "possessive": (0, -3, "-4%", "lower"),
    "hurt": (-3, -10, "-6%", "lower"),
    "worried": (-3, -8, "-5%", "lower"),
    "grateful": (1, 1, "+5%", "higher"),
    "relieved": (0, -2, "+3%", "higher"),
    "apologetic": (-3, -8, "-4%", "lower"),
    "sleepy": (-5, -14, "-8%", "lower"),
}


def _delivery_for_current() -> tuple:
    return _DELIVERY.get(spoken_delivery.get(), (0, 0, "", "normal"))


def _profile_edge_pct(profile: dict) -> int:
    raw = str(profile.get("edge_rate") or "").strip()
    try:
        return int(raw.rstrip("%"))
    except ValueError:
        return 0


def combined_edge_rate(profile: dict) -> str:
    """Profile Edge rate plus the current emotion's delta, as '+N%'."""
    _, edge_delta, _, _ = _delivery_for_current()
    total = _profile_edge_pct(profile) + int(edge_delta or 0)
    return f"{total:+d}%" if total else ""


class _SapiWorker:
    """One persistent hidden PowerShell worker serves every SAPI synth,
    instead of paying PowerShell + System.Speech startup per reply.
    Any failure kills it and the caller falls back to the one-shot script."""

    def __init__(self):
        self._proc = None
        self._lock = threading.Lock()

    def _ensure(self):
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        script = Path(__file__).parent / "sapi_worker.ps1"
        if not script.exists():
            raise FileNotFoundError(script)
        self._proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", **hidden_subprocess_kwargs())
        return self._proc

    def synth(self, text: str, profile: dict, out_wav: Path, rate: int, pitch: str) -> bool:
        with self._lock:
            try:
                proc = self._ensure()
                payload = json.dumps({
                    "voice": str(profile.get("sapi_voice") or ""),
                    "culture": str(profile.get("sapi_culture") or ""),
                    "rate": rate, "pitch": pitch,
                    "text": text, "out": str(out_wav),
                })
                proc.stdin.write(payload + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line or line.strip() != "OK":
                    raise RuntimeError("sapi worker refused")
                return out_wav.exists() and out_wav.stat().st_size > 1000
            except Exception:
                try:
                    if self._proc is not None:
                        self._proc.kill()
                except Exception:
                    pass
                self._proc = None
                return False


_SAPI_WORKER = _SapiWorker()


def _synth_sapi(text: str, profile: dict, out_wav: Path) -> bool:
    if sys.platform != "win32":
        return False
    script = Path(__file__).parent / "sapi_synth.ps1"
    if not script.exists():
        return False
    rate_delta, _, _, pitch = _delivery_for_current()
    rate = max(-10, min(10, int(profile.get("rate", -1)) + rate_delta))
    if _SAPI_WORKER.synth(text, profile, out_wav, rate, pitch):
        return True
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                     encoding="utf-8") as tf:
        tf.write(text)
        text_file = tf.name
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(script), "-TextFile", text_file,
             "-OutFile", str(out_wav),
             "-VoiceName", str(profile.get("sapi_voice") or ""),
             "-Culture", str(profile.get("sapi_culture") or ""),
             "-Rate", str(rate), "-Pitch", pitch],
            capture_output=True, text=True, timeout=8, **hidden_subprocess_kwargs())
        return r.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 1000
    except Exception:
        return False
    finally:
        try:
            Path(text_file).unlink()
        except OSError:
            pass


EDGE_SR = 24000


def _mp3_to_wav_samples(mp3_path: Path, sample_rate: int = TARGET_SR) -> list[float] | None:
    """Decode mp3 to mono PCM samples (miniaudio preferred, ffmpeg fallback)."""
    if _has_miniaudio():
        try:
            import miniaudio
            decoded = miniaudio.decode_file(
                str(mp3_path), output_format=miniaudio.SampleFormat.SIGNED16,
                nchannels=1, sample_rate=sample_rate)
            raw = decoded.samples
            vals = struct.unpack("<" + "h" * (len(raw) // 2), raw)
            return [v / 32768.0 for v in vals]
        except Exception:
            pass
    if shutil.which("ffmpeg"):
        tmp = mp3_path.with_suffix(".ff.wav")
        r = subprocess.run(["ffmpeg", "-y", "-i", str(mp3_path),
                            "-ar", str(sample_rate), "-ac", "1", str(tmp)],
                           capture_output=True, text=True, timeout=5, **hidden_subprocess_kwargs())
        if r.returncode == 0 and tmp.exists():
            samples, _ = read_wav_mono(tmp)
            tmp.unlink(missing_ok=True)
            return samples
    return None


def _synth_edge(text: str, profile: dict, out_wav: Path) -> bool:
    if not _has_edge_tts():
        return False
    mp3 = Path(str(out_wav) + ".mp3")
    if voice_is_local():
        return False
    voice_name = str(profile.get("edge_voice") or "en-US-BrianNeural")
    for attempt in range(2):
        try:
            import edge_tts

            async def _run():
                kwargs = {}
                _, _, pitch, _ = _delivery_for_current()
                rate = combined_edge_rate(profile)
                if rate:
                    kwargs["rate"] = rate
                if pitch:
                    kwargs["pitch"] = pitch
                await edge_tts.Communicate(text, voice_name, **kwargs).save(str(mp3))

            asyncio.run(asyncio.wait_for(_run(), timeout=12))
            if not mp3.exists() or mp3.stat().st_size < 256:
                continue
            # Decode at Edge's native 24 kHz to avoid linear-resampling dullness.
            samples = _mp3_to_wav_samples(mp3, sample_rate=EDGE_SR)
            mp3.unlink(missing_ok=True)
            if samples is None or not samples:
                return False
            write_wav_mono(out_wav, samples, EDGE_SR)
            return out_wav.exists() and out_wav.stat().st_size > 256
        except Exception:
            try:
                mp3.unlink(missing_ok=True)
            except OSError:
                pass
            if attempt == 0:
                time.sleep(0.15)
    return False


def _resolve_model_path(model: str) -> Path:
    p = Path(model)
    return p if p.is_absolute() else ROOT / p


_piper_lock = threading.RLock()
_piper_latest = {}


def _synth_piper(text: str, profile: dict, out_wav: Path) -> bool:
    model = str(profile.get("piper_model") or "")
    if not model:
        return False
    model_path = _resolve_model_path(model)
    if not model_path.exists():
        return False
    try:
        import piper  # type: ignore

        if hasattr(piper, "PiperVoice"):
            with _piper_lock:
                key = (model_path,model_path.stat().st_mtime_ns)
                pv = _piper_latest.get(key)
                if pv is None:
                    _piper_latest.clear()
                    pv = piper.PiperVoice.load(str(model_path))
                    _piper_latest[key] = pv
                with wave.open(str(out_wav), "wb") as wf:
                    if hasattr(pv,"synthesize_wav"):
                        pv.synthesize_wav(text,wf)
                    else:
                        pv.synthesize(text, wf)
            if out_wav.exists() and out_wav.stat().st_size > 44:
                return True
    except Exception:
        pass
    cmds = []
    exe = shutil.which("piper")
    if exe:
        cmds.append([exe])
    if not getattr(sys, "frozen", False):
        cmds.append([sys.executable, "-m", "piper"])
    for base in cmds:
        try:
            r = subprocess.run(base + ["--model", str(model_path),
                                       "--output_file", str(out_wav)],
                               input=text.encode("utf-8"), capture_output=True,
                               timeout=10, **hidden_subprocess_kwargs())
            if r.returncode == 0 and out_wav.exists():
                return True
        except Exception:
            continue
    return False


_KOKORO_LOCK = threading.Lock()
_KOKORO_INSTANCE = None


def _get_kokoro():
    global _KOKORO_INSTANCE
    with _KOKORO_LOCK:
        if _KOKORO_INSTANCE is not None:
            return _KOKORO_INSTANCE
        paths = _kokoro_model_paths()
        if paths is None:
            return None
        import os as _os
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        logical_cpus = _os.cpu_count() or 1
        # On small CPUs, synthesis competes with Whisper and the local LLM.
        opts.intra_op_num_threads = min(2, logical_cpus) if logical_cpus <= 4 else logical_cpus
        opts.inter_op_num_threads = 1
        session = ort.InferenceSession(str(paths[0]), sess_options=opts, providers=["CPUExecutionProvider"])
        _KOKORO_INSTANCE = Kokoro.from_session(session, str(paths[1]))
        return _KOKORO_INSTANCE


def _write_wav_fast(path: Path, samples, sr: int) -> None:
    """Vectorized 16-bit PCM WAV writer (much faster than Python struct loop)."""
    try:
        import numpy as np

        arr = np.asarray(samples, dtype=np.float32)
        pcm = (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(sr))
            w.writeframes(pcm)
        return
    except Exception:
        write_wav_mono(path, [float(s) for s in samples], int(sr))


def _synth_kokoro(text: str, profile: dict, out_wav: Path) -> bool:
    if not kokoro_ready():
        return False
    override = str(_read_voice_state().get("kokoro_voice") or "").strip().lower()
    if override in KOKORO_VOICES:
        voice_id = override
        lang = KOKORO_VOICES[override]["lang"]
    else:
        voice_id = str(profile.get("kokoro_voice") or "am_michael")
        lang = str(profile.get("kokoro_lang") or KOKORO_VOICES.get(voice_id, {}).get("lang", "en-us"))
    _, edge_delta, _, _ = _delivery_for_current()
    base_speed = current_kokoro_speed()
    speed = max(0.80, min(1.40, base_speed + (_profile_edge_pct(profile) + int(edge_delta or 0)) / 200.0))
    try:
        model = _get_kokoro()
        if model is None:
            return False
        with _KOKORO_LOCK:
            samples, sr = model.create(text, voice=voice_id, speed=speed, lang=lang)
        if samples is None or len(samples) == 0:
            return False
        _write_wav_fast(out_wav, samples, int(sr))
        return out_wav.exists() and out_wav.stat().st_size > 256
    except Exception:
        return False


def _synth_espeak(text: str, profile: dict, out_wav: Path) -> bool:
    if not shutil.which("espeak-ng"):
        return False
    r = subprocess.run(["espeak-ng", "-w", str(out_wav), text],
                       capture_output=True, timeout=6, **hidden_subprocess_kwargs())
    return r.returncode == 0 and out_wav.exists()


_ENGINE_FUNCS = {
    "kokoro": ("kokoro-neural", _synth_kokoro),
    "edge": ("edge-neural", _synth_edge),
    "piper": ("piper", _synth_piper),
    "sapi": ("windows-sapi", _synth_sapi),
    "espeak": ("espeak-ng", _synth_espeak),
}
_ENGINE_ORDER = ["edge", "piper", "sapi", "espeak"]


def _hindi_profile(profile: dict) -> dict:
    # Kokoro's current voice catalog is English. Request a Hindi voice explicitly.
    return {**profile, "edge_voice": "hi-IN-MadhurNeural", "sapi_culture": "hi-IN",
            "sapi_voice": "", "kokoro_voice": "", "engine": "edge",
            "fallback_engines": ["sapi"]}


def _ordered_engines(profile: dict) -> list[tuple[str, object]]:
    preferred = str(profile.get("engine") or "edge").lower()
    fallback = profile.get("fallback_engines")
    order = [preferred] + (fallback if isinstance(fallback, list) else list(_ENGINE_ORDER))
    return [_ENGINE_FUNCS[key] for key in dict.fromkeys(order) if key in _ENGINE_FUNCS]


# ── playback ───────────────────────────────────────────────────────────────

playback_observer: ContextVar[Callable[[Path], None] | None] = ContextVar(
    "playback_observer", default=None)


def playback_levels(path: Path, frame_seconds: float = .050) -> tuple[float, ...]:
    """Read a short RMS envelope from Zeno's 16-bit output WAV."""
    with wave.open(str(path), "rb") as wav:
        if wav.getsampwidth() != 2:
            return ()
        count = max(1, int(wav.getframerate() * frame_seconds))
        levels = []
        for _ in range(4800):
            frame = wav.readframes(count)
            if not frame:
                break
            samples = struct.unpack(f"<{len(frame) // 2}h", frame)
            power = sum(sample * sample for sample in samples) / len(samples)
            levels.append(round(math.sqrt(power) / 32768, 4))
        return tuple(levels)


_playback_epoch = 0


def stop_playback():
    global _playback_epoch
    _playback_epoch += 1
    if sys.platform == "win32":
        import winsound
        winsound.PlaySound(None, 0)


def playback_epoch():
    return _playback_epoch


def play_wav(path: Path) -> bool:
    from .turn_lifecycle import current_turn

    epoch = _playback_epoch
    turn = current_turn.get()

    def interrupted() -> bool:
        return epoch != _playback_epoch or bool(turn and turn.cancelled.is_set())

    def report_start():
        observe = playback_observer.get()
        if observe:
            try:
                observe(path)
            except (ValueError, OSError, wave.Error, EOFError):
                pass  # Metering can never interrupt playback.

    try:
        if interrupted():
            return True
        device = str((load_settings().get("audio") or {}).get("output_device") or "")
        if device and device.lower() != "default":
            import sounddevice as sd
            dev_arg = int(device) if device.isascii() and device.isdigit() else device

            with wave.open(str(path), "rb") as audio:
                with sd.RawOutputStream(device=dev_arg, samplerate=audio.getframerate(),
                                        channels=audio.getnchannels(), dtype="int16") as output:
                    samples = audio.readframes(audio.getnframes())
                    report_start()
                    block = max(2, audio.getframerate() // 20 * audio.getnchannels() * 2)
                    for offset in range(0, len(samples), block):
                        if interrupted():
                            output.abort()
                            break
                        output.write(samples[offset:offset + block])
            return True
        if sys.platform == "win32":
            import winsound
            report_start()
            with wave.open(str(path), "rb") as sound:
                duration = sound.getnframes() / sound.getframerate()
            if interrupted():
                return True
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            until = time.monotonic() + duration
            while not interrupted() and time.monotonic() < until:
                time.sleep(.025)
            if interrupted():
                winsound.PlaySound(None, 0)
            return True
        for player in ("ffplay", "afplay", "paplay", "aplay"):
            exe = shutil.which(player)
            if exe:
                args = [exe, str(path)] if player != "ffplay" else [exe, "-nodisp", "-autoexit", str(path)]
                report_start()
                if interrupted():
                    return True
                with subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
                    until = time.monotonic() + 120
                    while proc.poll() is None:
                        if interrupted() or time.monotonic() >= until:
                            proc.kill()
                            return interrupted()
                        time.sleep(.025)
                    return proc.returncode == 0
    except Exception:
        return False
    return False


# ── top level ──────────────────────────────────────────────────────────────

def warm() -> None:
    """Import TTS libraries in the background (reference: OpenUltron's
    voice warmup) so the first spoken reply is not late."""

    def load() -> None:
        for module in ("edge_tts", "miniaudio"):
            try:
                __import__(module)
            except Exception:
                pass
        if kokoro_ready():
            try:
                _get_kokoro()
            except Exception:
                pass

    threading.Thread(target=load, name="zeno-voice-warm", daemon=True).start()


def _edge_stream_emit(text: str, profile: dict, emit) -> None:
    """Decode each prefetched phrase once to preserve continuous audio."""
    if voice_is_local():
        return
    import edge_tts
    import miniaudio

    _, _, pitch, _ = _delivery_for_current()
    kwargs: dict = {}
    rate = combined_edge_rate(profile)
    if rate:
        kwargs["rate"] = rate
    if pitch:
        kwargs["pitch"] = pitch
    # A sentence is prefetched while the previous one plays. Decoding and
    # pitch-shifting arbitrary MP3 prefixes caused gaps in the middle of words.
    audio = bytearray()

    def decode_all() -> list[float]:
        decoded = miniaudio.decode(
            bytes(audio), output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1, sample_rate=TARGET_SR)
        raw = decoded.samples or b""
        raw_bytes = bytes(raw)
        # Partial-stream decodes can yield an odd trailing byte; trim to
        # whole int16 frames or struct.unpack rejects the buffer.
        raw_bytes = raw_bytes[:len(raw_bytes) // 2 * 2]
        values = struct.unpack(f"<{len(raw_bytes) // 2}h", raw_bytes) if raw_bytes else ()
        return [v / 32768.0 for v in values]

    def emit_segment(samples: list[float]) -> None:
        if not samples:
            return
        fd, name = tempfile.mkstemp(prefix="zeno-stream-", suffix=".wav")
        import os as _os
        _os.close(fd)
        path = Path(name)
        warped = warp_samples(samples, TARGET_SR,
                              float(profile.get("pitch", 0.78)),
                              float(profile.get("intensity", 0.65)))
        write_wav_mono(path, warped, TARGET_SR)
        emit(path)

    async def _run() -> None:
        comm = edge_tts.Communicate(
            text, str(profile.get("edge_voice") or "en-GB-OliverNeural"), **kwargs)
        async for chunk in comm.stream():
            if voice_is_local():
                return
            if chunk.get("type") != "audio":
                continue
            audio.extend(chunk.get("data") or b"")
        if audio and not voice_is_local():
            emit_segment(decode_all())

    asyncio.run(asyncio.wait_for(_run(), timeout=30))


def synthesize_stream(text: str, profile_name: str | None = None, emit=None) -> int:
    """Streamed synthesis: emit wav segment paths via emit(path) as Edge
    audio arrives (first segment long before a whole-utterance synth).
    Falls back to one-shot synthesize() when Edge streaming is unavailable
    or fails before its first segment. Returns segments emitted; the
    caller owns (and unlinks) every emitted path."""
    if emit is None:
        raise ValueError("synthesize_stream requires an emit callback")
    clean = " ".join(clean_for_speech(text or "").split()).strip()
    if not clean:
        return 0
    if len(clean) > 900:
        import textwrap
        return sum(synthesize_stream(part, profile_name, emit) for part in
                   textwrap.wrap(clean, width=800, break_on_hyphens=False))
    name, profile = get_profile(profile_name or current_profile())
    emitted = 0

    def _emit(path: Path) -> None:
        nonlocal emitted
        emitted += 1
        emit(path)

    local = voice_is_local()
    if _HINDI_SCRIPT.search(clean):
        profile = _hindi_profile(profile)
    if _TAMIL_SCRIPT.search(clean):
        local = True
        profile = {**profile,"kokoro_voice":""}
    prefer_kokoro = kokoro_preferred()
    from .cloud_speech import selected_provider
    explicit_cloud = not local and bool(selected_provider("tts"))
    if not explicit_cloud and kokoro_ready() and profile.get("kokoro_voice") and (local or prefer_kokoro):
        fd, tmp_k = tempfile.mkstemp(prefix="zeno-kokoro-", suffix=".wav")
        import os as _os
        _os.close(fd)
        k_path = Path(tmp_k)
        try:
            if _synth_kokoro(clean, profile, k_path):
                _emit(k_path)
                return emitted
        except Exception:
            pass
        try:
            k_path.unlink(missing_ok=True)
        except Exception:
            pass
    if not local and not explicit_cloud and not _TAMIL_SCRIPT.search(clean) and _has_edge_tts() and _has_miniaudio():
        try:
            _edge_stream_emit(clean, profile, _emit)
            if emitted:
                return emitted
        except Exception:
            if emitted:
                return emitted
    fd, tmp_name = tempfile.mkstemp(prefix="zeno-stream-fallback-", suffix=".wav")
    import os as _os
    _os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        result = synthesize(clean, profile_name, out_wav=tmp_path)
    except Exception:
        result = {"ok": False}
    if result.get("ok"):
        _emit(tmp_path)
    else:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
    return emitted


TTS_MAX_CONSECUTIVE_FAILURES = 3
_tts_failures: dict[str, int] = {}
_tts_latched: set[str] = set()


def _record_tts_result(eng_name: str, ok: bool) -> None:
    if ok:
        _tts_failures.pop(eng_name, None)
        return
    count = _tts_failures.get(eng_name, 0) + 1
    _tts_failures[eng_name] = count
    if count >= TTS_MAX_CONSECUTIVE_FAILURES:
        _tts_latched.add(eng_name)


def reset_tts_latches() -> None:
    """Clear per-engine failure latches for this session."""
    _tts_failures.clear()
    _tts_latched.clear()


def synthesize(text: str, profile_name: str | None = None,
               out_wav: Path | None = None) -> dict:
    """Synthesize + warp. Returns {ok, engine, profile, wav, seconds}.

    Short lines (greetings, emotional reactions) are cached by
    text+profile+delivery+local-only, so a repeat plays instantly with
    no TTS/network wait. Longer unique answers are never cached.
    """
    name, profile = get_profile(profile_name or current_profile())
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_wav = out_wav or (DATA_DIR / "voice_out.wav")
    local = voice_is_local()
    if _HINDI_SCRIPT.search(text or ""):
        profile = _hindi_profile(profile)
    if _TAMIL_SCRIPT.search(text or ""):
        from .tamil import voice_path
        if not voice_path().is_file():
            return {"ok":False,"detail":"Install offline Tamil speech in Extensions."}
        local = True
        profile = {**profile,"engine":"piper","piper_model":str(voice_path()),
                   "kokoro_voice":"","fallback_engines":[],"pitch":1.0,"intensity":0.0}
    cache_path: Path | None = None
    from .cloud_speech import selected_provider
    if len(text or "") <= 240 and not selected_provider("tts"):
        try:
            payload = json.dumps(
                [text, name, profile, current_kokoro_voice(name), current_kokoro_speed(), spoken_delivery.get(),
                 bool(local), kokoro_preferred(), kokoro_ready()],
                sort_keys=True, default=str)
            digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
            cache_path = DATA_DIR / "voice_cache" / f"{digest}.wav"
            if cache_path.exists() and cache_path.stat().st_size > 1000:
                shutil.copyfile(cache_path, out_wav)
                secs = out_wav.stat().st_size / (TARGET_SR * 2)
                return {"ok": True, "engine": "cache", "profile": name,
                        "wav": str(out_wav), "seconds": round(float(secs), 2),
                        "took_s": 0.0}
        except Exception:
            cache_path = None
    from .cloud_speech import synthesize as synthesize_cloud

    explicit_cloud = not local and bool(selected_provider("tts"))
    if explicit_cloud:
        chosen = synthesize_cloud(text, out_wav)
        if chosen:
            with wave.open(str(out_wav), "rb") as synthesized:
                duration = synthesized.getnframes() / synthesized.getframerate()
            return {"ok": True, "engine": chosen, "profile": name,
                    "wav": str(out_wav), "seconds": round(duration, 2)}
    with tempfile.TemporaryDirectory(prefix="zeno-synth-") as folder:
        raw = Path(folder) / "raw.wav"
        candidates = list(_ordered_engines(profile))
        prefer_kokoro = kokoro_preferred()
        if kokoro_ready() and profile.get("kokoro_voice") and all(e != "kokoro-neural" for e, _ in candidates):
            if local or prefer_kokoro:
                candidates.insert(0, ("kokoro-neural", _synth_kokoro))
            else:
                # Online default: fast Edge BrianNeural first, Kokoro as offline/backup before SAPI.
                idx = next((i for i, (e, _) in enumerate(candidates) if e in ("piper", "windows-sapi")), len(candidates))
                candidates.insert(idx, ("kokoro-neural", _synth_kokoro))
        for eng_name, fn in candidates:
            if (local or explicit_cloud) and eng_name == "edge-neural":
                continue
            if eng_name in _tts_latched and len(candidates) > 1:
                continue
            try:
                t0 = time.perf_counter()
                if fn(text, profile, raw):
                    _record_tts_result(eng_name, True)
                    if eng_name == "kokoro-neural" and float(profile.get("pitch", 1.0)) == 1.0 and float(profile.get("intensity", 0.0)) == 0.0:
                        shutil.copyfile(raw, out_wav)
                    else:
                        warp_wav(raw, out_wav, float(profile.get("pitch", 0.78)),
                                 float(profile.get("intensity", 0.65)))
                    if cache_path is not None:
                        try:
                            cache_path.parent.mkdir(parents=True, exist_ok=True)
                            tmp_cache = cache_path.with_suffix(".tmp.wav")
                            shutil.copyfile(out_wav, tmp_cache)
                            tmp_cache.replace(cache_path)
                        except Exception:
                            pass
                    sr_div = EDGE_SR if eng_name == "kokoro-neural" else TARGET_SR
                    secs = (out_wav.stat().st_size / (sr_div * 2)) if out_wav.exists() else 0
                    return {"ok": True, "engine": eng_name, "profile": name,
                            "wav": str(out_wav), "seconds": round(float(secs), 2),
                            "took_s": round(time.perf_counter() - t0, 2)}
                _record_tts_result(eng_name, False)
            except Exception:
                _record_tts_result(eng_name, False)
                continue
    detail = ("No offline Hindi voice is available. Add a Hindi Windows speech voice or allow online speech."
              if profile.get("sapi_culture") and local else "Voice synthesis did not return audio.")
    return {"ok": False, "engine": "", "profile": name, "wav": "", "seconds": 0, "detail": detail}


_MONTH_NAMES = (
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


def speed_for_audience(audience: str = "owner", base_speed: float | None = None) -> float:
    """Return a calm, register-aware TTS speed without ignoring manual overrides."""
    base = current_kokoro_speed() if base_speed is None else float(base_speed)
    aud = (audience or "owner").strip().lower()
    if aud in ("customer", "parent", "meeting"):
        return max(0.92, min(1.04, round(base - 0.05, 2)))
    return max(0.85, min(1.35, round(base, 2)))


def normalize_for_speech(text: str) -> str:
    """Expand dates, currencies, shorthand, URLs, markdown, and acronyms for natural TTS."""
    t = text or ""
    # Markdown cleanup before number/URL handling
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", t)
    t = re.sub(r"```[\s\S]*?```", " ", t)
    t = re.sub(r"`([^`]+)`", r"\1", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s+", "", t, flags=re.M)
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"__([^_]+)__", r"\1", t)
    t = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", t)
    # Shorten bare URLs to spoken domain
    t = re.sub(
        r"https?://(?:www\.)?([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+)(?:/[^\s)]*)?",
        lambda m: m.group(1).replace(".", " dot "),
        t,
    )
    # ISO dates: 2026-12-24 -> December 24, 2026
    def _iso_date(m: re.Match[str]) -> str:
        yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            return f"{_MONTH_NAMES[mo]} {dy}, {yr}"
        return m.group(0)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", _iso_date, t)
    # Currency shorthand: $12k -> 12 thousand dollars, ₹2.5L -> 2.5 lakh rupees
    _curr_map = {"$": "dollars", "₹": "rupees", "€": "euros", "£": "pounds"}
    _scale_map = {"k": "thousand", "m": "million", "b": "billion", "l": "lakh", "cr": "crore"}
    def _curr_short(m: re.Match[str]) -> str:
        sym, num, sc = m.group(1), m.group(2), m.group(3).lower()
        return f"{num} {_scale_map[sc]} {_curr_map[sym]}"
    t = re.sub(r"([$₹€£])(\d+(?:\.\d{1,2})?)\s*(cr|k|m|b|l)\b", _curr_short, t, flags=re.I)
    # Currencies: $2,500 -> 2,500 dollars, ₹1,500 -> 1,500 rupees
    t = re.sub(r"\$(\d(?:[\d,]*\d)?(?:\.\d{1,2})?)", r"\1 dollars", t)
    t = re.sub(r"₹(\d(?:[\d,]*\d)?(?:\.\d{1,2})?)", r"\1 rupees", t)
    t = re.sub(r"€(\d(?:[\d,]*\d)?(?:\.\d{1,2})?)", r"\1 euros", t)
    t = re.sub(r"£(\d(?:[\d,]*\d)?(?:\.\d{1,2})?)", r"\1 pounds", t)
    # Percentages, multipliers, ticket/order IDs
    t = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 percent", t)
    t = re.sub(r"\b(\d+(?:\.\d+)?)x\b", r"\1 times", t, flags=re.I)
    t = re.sub(r"(?<!\w)#(\d+)\b", r"number \1", t)
    # Times: 8:00 AM -> 8 AM; 14:30 -> 2 30 PM
    t = re.sub(r"\b(\d{1,2}):00\s*(AM|PM)\b", r"\1 \2", t, flags=re.I)
    def _mil_time(m: re.Match[str]) -> str:
        hh, mm = int(m.group(1)), int(m.group(2))
        if hh > 23 or mm > 59:
            return m.group(0)
        suffix = "AM" if hh < 12 else "PM"
        h12 = hh % 12 or 12
        return f"{h12} {suffix}" if mm == 0 else f"{h12} {mm:02d} {suffix}"
    t = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*(?:AM|PM))", _mil_time, t, flags=re.I)
    # Common abbreviations and business acronyms
    t = re.sub(r"\be\.g\.,?\s*", "for example ", t, flags=re.I)
    t = re.sub(r"\bi\.e\.,?\s*", "that is ", t, flags=re.I)
    t = re.sub(r"\betc\.", "and so on", t, flags=re.I)
    t = re.sub(r"\bvs\.", "versus", t, flags=re.I)
    t = re.sub(r"\bROAS\b", "row-as", t)
    t = re.sub(r"\bSKU\b", "S K U", t)
    t = re.sub(r"\bCAC\b", "C A C", t)
    t = re.sub(r"\bLTV\b", "L T V", t)
    t = re.sub(r"\bCEO\b", "C E O", t)
    # Smooth em-dash pauses into commas so voices breathe naturally
    t = re.sub(r"\s*—\s*", ", ", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def clean_for_speech(text: str, *, keep_honorific: bool = False) -> str:
    """Strip markdown/symbols and normalize prose so TTS sounds human."""
    t = text or ""
    if not keep_honorific:
        t = re.sub(r"(?m)^\s*Boss:\s*", "", t, flags=re.I)
        t = re.sub(r",\s*Boss(?=\s*(?:[.!?:,—–(]|$))", "", t, flags=re.I)
    t = normalize_for_speech(t)
    # Give formatted lists and headings a breath without interrupting prose
    # that simply wraps onto a new line.
    t = re.sub(r"\n\s*(?=(?:[-*•]|\d+[.)]|#{1,6})\s)", " · ", t)
    t = re.sub(r" ·\s*(?:[-*•]|\d+[.)]|#{1,6})\s+", " · ", t)
    t = re.sub(r"\s*[·→]\s*", ". ", t)
    t = re.sub(r"[.:,]\s*\.(?=\s)", ".", t)
    # Grounding citations are for readers, never for ears: "[S1]" must not
    # be spoken as "S one" in chat replies.
    t = re.sub(r"\[\s*S\d+(?:\s*,\s*S\d+)*\s*\]", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+", "link", t)
    t = re.sub(r"www\.\S+", "link", t)
    t = t.replace("```", " ").replace("`", " ")
    t = t.replace("**", "").replace("__", " ")
    t = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", t)
    t = re.sub(r"(?m)^\s*>\s?", "", t)
    t = re.sub(r"(?m)^\s*[-*•]\s+", "", t)
    t = re.sub(r"(?m)^\s*\d+[.)]\s+", "", t)
    t = t.replace("&", " and ")
    for ch in "*#|~^[]{}()<>":
        t = t.replace(ch, " ")
    t = t.replace("_", " ")
    t = t.replace("—", ", ").replace("–", ", ")
    t = re.sub(r"\s+-\s+", ", ", t)
    t = re.sub(r",\s*,+", ", ", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    return t.strip()


def speak(text: str, profile_name: str | None = None, play: bool = True) -> dict:
    text = " ".join(clean_for_speech(text).split()).strip()
    if not text:
        return {"ok": False, "engine": "", "profile": current_profile(), "wav": "", "seconds": 0}
    if len(text) > 2400:
        cut = text[:2400]
        last_end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[:last_end + 1].strip() if last_end > 600 else cut.rsplit(" ", 1)[0].strip()
    if not play:  # Tests and callers requesting a reusable WAV can keep it.
        return synthesize(text, profile_name)
    epoch = _playback_epoch
    with tempfile.TemporaryDirectory(prefix="zeno-play-") as folder:
        res = synthesize(text, profile_name, out_wav=Path(folder) / "reply.wav")
        if res["ok"]:
            res["played"] = epoch == _playback_epoch and play_wav(Path(res["wav"]))
            res["wav"] = ""
        return res
