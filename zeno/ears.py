"""Phase B — ears: offline speech recognition + wake word + meeting scribe.

Free/offline first: Windows built-in SAPI recognition (zero install) →
Vosk (if a model is downloaded) → SpeechRecognition pocketsphinx (if
installed). Push-to-talk = listen_once window; wake word = repeated
short listens checking for the keyword. Nothing is uploaded by default.
"""
from __future__ import annotations

import os
import json
from functools import lru_cache
from contextlib import contextmanager
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .config import ASSET_ROOT, DATA_DIR
from .conversation import is_thinking, private_input, run_turn

WAKE_WORDS = ("zeno", "aurellius", "hey zeno")
MEETINGS_DIR = DATA_DIR / "meetings"
VOSK_MODEL_DIR = DATA_DIR / "vosk_model"

# Whisper often hears "Zeno" as "Zano"/"Zino"/"Hesano"; the greeting prefix
# is required for the looser variants so ordinary words do not wake Zeno.
_WAKE_RE = re.compile(
    r"\b(?:(?:hey|hi|ok|okay|yo|hello)\s+)?"
    r"(?:zeno|zino|zenoh|zeeno|xeno|zano|zenno|zen\s+o|aurel(?:l)?ius)\b", re.I)
_WAKE_FUZZY_RE = re.compile(
    r"\b(?:hey|hi|ok|okay|yo|hello)\s+"
    r"(?:hesano|hsano|seno|zena|zenah|zayno|zeyno|zeno|zano|zino)\b", re.I)


_TAMIL_WAKE = re.compile(r"^(?:ஹே|ஹாய்|ஹலோ|வணக்கம்)[\s,]+(?:ஜீனோ|ஸீனோ|ஜெனோ)(?=$|[\s,:.!?])[\s,:.!?]*")


def _wake_search(text: str):
    return _TAMIL_WAKE.match(text or "") or _WAKE_RE.search(text or "") or _WAKE_FUZZY_RE.search(text or "")


def contains_wake_word(text: str) -> bool:
    return bool(_wake_search(text))


def split_wake_word(text: str) -> tuple[bool, str]:
    """Return (woke, directive_without_the_wake_phrase)."""
    raw = (text or "").strip()
    m = _wake_search(raw)
    if not m:
        return False, raw
    rest = (raw[:m.start()] + " " + raw[m.end():]).strip(" ,.!?;:-")
    return True, " ".join(rest.split())


_WAKE_LEAD_RE = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay|yo|hello)[\s,]+)?"
    r"(?:zeno|zino|zenoh|zeeno|xeno|zano|zenno|zen\s+o(?:h)?|zee\s+no|aurel(?:l)?ius)\b[\s,:.!?]*", re.I)
_WAKE_LEAD_FUZZY_RE = re.compile(
    r"^\s*(?:hey|hi|ok|okay|yo|hello)[\s,]+"
    r"(?:hesano|hsano|seno|zena|zenah|zayno|zeyno|zeno|zano|zino)\b[\s,:.!?]*", re.I)


def strip_leading_wake_word(text: str) -> tuple[bool, str]:
    """Strip a leading wake phrase ('Hey Zeno, ...') from a request."""
    raw = (text or "").strip()
    m = _TAMIL_WAKE.match(raw) or _WAKE_LEAD_RE.match(raw) or _WAKE_LEAD_FUZZY_RE.match(raw)
    if not m:
        return False, raw
    return True, " ".join(raw[m.end():].split())


_PHANTOM_RE = re.compile(
    r"^(?:\s*[\W_]+\s*|"
    r"thank(?:s| you)(?: very much)? for watching[.!]*|"
    r"please subscribe[.!]*|"
    r"subtitles?\s+(?:by|created by)\s+.*|"
    r"transcript(?:ion)?\s+by\s+.*|"
    r"\[(?:blank_audio|music|applause|silence)\]|"
    r"\((?:music|applause|silence)\)|"
    r"you\.?\s*)$",
    re.I,
)


def is_phantom_transcript(text: str) -> bool:
    """True for common Whisper silence hallucinations or punctuation-only noise."""
    raw = (text or "").strip()
    if not raw:
        return True
    return bool(_PHANTOM_RE.fullmatch(raw))


def _clean_reco_output(out: str) -> str:
    """Drop PowerShell warning/banner lines from recognizer stdout."""
    lines = [ln.strip() for ln in (out or "").splitlines()
             if ln.strip() and not ln.strip().upper().startswith("WARNING")]
    return " ".join(lines).strip()


def mic_enabled() -> bool:
    from .config import companion_settings

    return not _mic_paused.is_set() and companion_settings()["mic_enabled"]


def _input_device() -> str:
    from .config import load_settings

    return str((load_settings().get("audio") or {}).get("input_device") or "Default")


def _listen_sapi(timeout_s: int, culture: str, cancelled) -> dict:
    script = Path(__file__).parent / "sapi_reco.ps1"
    engine = "windows-sapi-reco"
    if not script.exists():
        return {"ok": False, "engine": engine, "detail": "Windows Speech Recognition helper is missing."}
    try:
        with subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
             "-TimeoutSeconds", str(timeout_s), "-Culture", culture],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            deadline = time.monotonic() + timeout_s + 8
            while not cancelled() and time.monotonic() < deadline:
                try:
                    out, _ = process.communicate(timeout=0.1)
                    text = _clean_reco_output(out)
                    if (process.returncode and text != "__NO_SPEECH__") or text.startswith("__ERROR__"):
                        return {"ok": False, "engine": engine, "detail": "Windows Speech Recognition failed. Check Windows microphone access and installed speech languages."}
                    if text and text != "__NO_SPEECH__":
                        return {"ok": True, "text": text, "engine": engine}
                    return {"ok": False, "engine": engine, "detail": "No speech detected."}
                except subprocess.TimeoutExpired:
                    continue
            process.kill()
            process.communicate()
    except OSError:
        return {"ok": False, "engine": engine, "detail": "Windows Speech Recognition could not start."}
    return {"ok": False, "engine": engine, "detail": "Microphone capture cancelled or timed out."}


@contextmanager
def _audio_thread():
    """WASAPI requires COM on the thread opening the input device."""
    initialized = False
    if sys.platform == "win32":
        import ctypes
        ole = ctypes.WinDLL("ole32")
        initialized = ole.CoInitializeEx(None, 0) in (0, 1)
    try:
        yield
    finally:
        if initialized:
            ole.CoUninitialize()


def _stream_input(sd, np):
    """Open the chosen input at a supported rate and normalize to 16 kHz PCM."""
    wanted = _input_device()
    device = None if wanted.lower() == "default" else int(wanted) if wanted.isdigit() else wanted
    rate = _STREAM_RATE
    if hasattr(sd, "check_input_settings"):
        try:
            sd.check_input_settings(device=device, channels=1, dtype="int16", samplerate=rate)
        except sd.PortAudioError:
            rate = int(sd.query_devices(device, kind="input")["default_samplerate"])
    blocksize = round(_STREAM_BLOCK * rate / _STREAM_RATE)

    def pcm(indata):
        if rate == _STREAM_RATE:
            return indata.tobytes()
        samples = indata.reshape(-1)
        positions = np.linspace(0, len(samples), max(1, round(len(samples) * _STREAM_RATE / rate)),
                                endpoint=False)
        return np.interp(positions, np.arange(len(samples)), samples).astype(np.int16).tobytes()

    options = {"samplerate": rate, "blocksize": blocksize, "channels": 1, "dtype": "int16"}
    if device is not None:
        options["device"] = device
    return options, pcm


class _SpeechGate:
    """One Silero v6 recurrent state per live stream, with an energy fallback."""
    def __init__(self):
        import numpy as np
        self.np = np
        self.floor = .002
        self.session = None
        try:
            from faster_whisper.vad import get_vad_model
            session = get_vad_model().session
            if [i.name for i in session.get_inputs()] == ["input", "h", "c"]:
                self.session = session
        except Exception:
            pass
        self.reset()

    def reset(self):
        self.h = self.np.zeros((1, 1, 128), dtype="float32")
        self.c = self.h.copy()
        self.context = self.np.zeros(64, dtype="float32")

    def voiced(self, chunk, level, active):
        np = self.np
        if self.session is not None and len(chunk) == 2048:
            try:
                samples = np.frombuffer(chunk, "<i2").astype(np.float32) / 32768
                # A low-level microphone can report speech 20 dB below a typical
                # signal. Condition VAD separately from the audio we keep.
                samples *= max(1, min(10, .015 / max(level, .001)))
                batch = np.empty((2, 576), dtype=np.float32)
                batch[0, :64] = self.context
                batch[0, 64:] = samples[:512]
                batch[1] = samples[448:]
                self.context = samples[-64:].copy()
                score, self.h, self.c = self.session.run(
                    None, {"input": batch, "h": self.h, "c": self.c})
                return level > .0006 and float(score.max()) >= (.22 if active else .50)
            except Exception:
                self.session = None
        if not active and level < max(.006, self.floor * 2.1):
            self.floor += .07 * (level-self.floor)
        return level > (max(.004, self.floor*1.5) if active else max(.006, self.floor*2.1))


def _listen_mic_whisper(timeout_s: int, cancelled=lambda: False, *, sample_only=False, enrollment=False, cloud=False) -> dict:
    """Push-to-talk through the companion ASR (Whisper/Vosk via sounddevice).

    Records one VAD utterance (pre-roll kept, ends on ~0.75 s silence or at
    the timeout), then transcribes offline. Returns {ok, text, engine};
    {ok: False, error: ...} on device/engine failure so callers can fall
    back to SAPI.
    """
    import collections
    import wave as _wave

    import numpy as np
    import sounddevice as sd

    speech = bytearray()
    preroll: collections.deque = collections.deque(maxlen=_PREROLL_CHUNKS)
    gate = _SpeechGate()
    state = {"active": False, "silence": 0, "done": threading.Event(), "heard": False, "peak": 0.0}
    onset = collections.deque(maxlen=5)

    def _cb(indata, _frames, _info, _status):
        global _manual_level
        if state["done"].is_set():
            return
        level = float(np.sqrt(np.mean(np.square(indata.astype(np.float32))))) / 32768.0 \
            if len(indata) else 0.0
        _manual_level = level
        state["peak"] = max(state["peak"], level)
        chunk = pcm(indata)
        # Ignore isolated clicks and opening transients. Once speech starts,
        # use a lower release threshold to keep quieter trailing syllables.
        voiced = gate.voiced(chunk, level, state["active"])
        if not state["active"]:
            onset.append(voiced)
            if sum(onset) < 3:
                preroll.append(chunk)
                return
        if voiced:
            if not state["active"]:
                speech.extend(b"".join(preroll))
                preroll.clear()
            speech.extend(chunk)
            state["active"] = True
            state["heard"] = True
            state["silence"] = 0
        elif state["active"]:
            speech.extend(chunk)
            state["silence"] += 1
            if state["silence"] >= (26 if enrollment else _SILENCE_CHUNKS):
                state["done"].set()
        else:
            preroll.append(chunk)

    try:
        with _capture_device, _audio_thread():
            if cancelled() or not mic_enabled():
                return {"ok": False, "detail": "Microphone capture cancelled."}
            stream_kwargs, pcm = _stream_input(sd, np)
            with sd.InputStream(callback=_cb, **stream_kwargs) as stream:
                deadline = time.monotonic() + max(3, int(timeout_s))
                while not cancelled() and time.monotonic() < deadline:
                    if state["done"].wait(0.05):
                        break
                    if not getattr(stream, "active", True):
                        raise RuntimeError("Microphone disconnected or stopped.")
    except Exception as e:  # noqa: BLE001 - caller falls back to SAPI
        return {"ok": False, "text": "", "engine": _asr_engine(),
                "error": f"microphone capture failed: {str(e)[:160]}"}
    if cancelled():
        return {"ok": False, "detail": "Microphone capture cancelled."}
    min_seconds = 0.22 if state["peak"] >= 0.015 else 0.35
    if not state["heard"] or len(speech) < _STREAM_RATE * 2 * min_seconds:
        detail = ("Very little microphone signal. Check the selected input, input volume, or move closer."
                  if state["peak"] < .003 else "No clear speech detected. Try again after the listening indicator appears.")
        return {"ok": False, "text": "", "engine": _asr_engine(),
                "detail": detail}
    if sample_only:
        return {"pcm": bytes(speech)}
    seg_dir = DATA_DIR / "wake_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    path = seg_dir / f"push_{int(time.time() * 1000)}.wav"
    try:
        with _wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(_STREAM_RATE)
            wf.writeframes(bytes(speech))
        from .cloud_speech import transcribe

        if cancelled():
            return {"ok": False, "detail": "Microphone capture cancelled."}
        res = transcribe(path) if cloud else None
        if cancelled():
            return {"ok": False, "detail": "Microphone capture cancelled."}
        if res is None:
            res = transcribe_file(str(path), allow_online=False)
        text = (res.get("text") or "").strip() if res.get("ok") else ""
        if text and not is_phantom_transcript(text):
            return {"ok": True, "text": text, "engine": str(res.get("engine") or _asr_engine())}
        return {"ok": False, "text": "", "engine": str(res.get("engine") or _asr_engine()),
                "detail": res.get("detail") or "No speech recognized by the local engine."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "text": "", "engine": _asr_engine(),
                "error": f"speech transcription failed: {str(e)[:160]}"}
    finally:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass


_manual_mic = threading.Lock()
_capture_device = threading.Lock()
_manual_level = 0.0
_mic_epoch = 0
_mic_paused = threading.Event()
_mic_setting_lock = threading.Lock()


def _capture_turn(timeout_s, culture, cancelled, *, cloud=False) -> dict:
    if _streaming_available():
        try:
            start = time.monotonic()
            result = _listen_mic_whisper(timeout_s, cancelled, cloud=True) if cloud else _listen_mic_whisper(timeout_s, cancelled)
            # A short non-speech burst can end the first segment prematurely.
            remaining = int(timeout_s - (time.monotonic() - start))
            if (remaining >= 3 and not cancelled() and not result.get("ok")
                    and result.get("engine", "").startswith("faster-whisper")
                    and not result.get("error")):
                result = (_listen_mic_whisper(remaining, cancelled, cloud=True) if cloud
                          else _listen_mic_whisper(remaining, cancelled))
        except Exception as error:
            result = {"ok": False, "error": str(error)[:160]}
        if result.get("error"):
            result["detail"] = result["error"]
        return result
    if sys.platform == "win32" and _input_device().lower() == "default":
        with _capture_device:
            if cancelled() or not mic_enabled():
                return {"ok": False, "detail": "Microphone capture cancelled."}
            return _listen_sapi(timeout_s, culture, cancelled)
    return {"ok": False, "detail": "Install the offline speech dependencies to use the selected microphone, or select Default for Windows Speech Recognition."}


def capture_is_current(epoch: int) -> bool:
    return epoch == _mic_epoch and mic_enabled()


def listen_once(timeout_s: int = 10, culture: str = "en-US", *, cloud=False) -> dict:
    """Capture a manual turn and give it priority over wake listening."""
    global _manual_level, _mic_epoch
    epoch = _mic_epoch
    if not capture_is_current(epoch):
        return {"ok": False, "detail": "Microphone is off."}
    if is_thinking() or _speech_state["phase"] == "speaking":
        return {"ok": False, "detail": "Wait for Zeno to finish responding."}
    if not _manual_mic.acquire(blocking=False):
        return {"ok": False, "detail": "The microphone is already recording a turn."}
    try:
        with _mic_setting_lock:
            if not capture_is_current(epoch):
                return {"ok": False, "detail": "Microphone capture cancelled."}
            _mic_epoch += 1
            epoch = _mic_epoch
        def cancelled():
            return epoch != _mic_epoch or _speech_state["phase"] == "speaking"

        result = (_capture_turn(timeout_s, culture, cancelled, cloud=True) if cloud
                  else _capture_turn(timeout_s, culture, cancelled))
        if cancelled() or not capture_is_current(epoch):
            return {"ok": False, "detail": "Microphone capture cancelled."}
        return {**result, "epoch": epoch}
    finally:
        _manual_level = 0.0
        _manual_mic.release()


def listen_for_turn(timeout_s: int = 10, *, cloud=False) -> dict:
    """An explicit Talk request can cut short a spoken or preparing reply."""
    if _speech_state["phase"] in ("speaking", "preparing") and capture_is_current(_mic_epoch):
        from .voice import stop_playback
        import time
        epoch = _mic_epoch
        stop_playback()
        deadline = time.monotonic() + 0.8
        while _speech_state["phase"] in ("speaking", "preparing") and time.monotonic() < deadline:
            time.sleep(0.02)
        if not capture_is_current(epoch):
            return {"ok": False, "detail": "Microphone capture cancelled."}
    return listen_once(timeout_s=timeout_s, cloud=True) if cloud else listen_once(timeout_s=timeout_s)


def set_mic_enabled(enabled: bool, brain) -> dict:
    from .config import companion_settings, set_companion

    global _mic_epoch
    with _mic_setting_lock:
        if not enabled:
            _mic_paused.set()
            _mic_epoch += 1
        try:
            settings = set_companion(mic_enabled=enabled)
        finally:
            _mic_paused.clear()
        if not enabled:
            stop_wake_service()
            with _capture_device:
                pass  # Capture has cancelled and released the input.
            _stream_state.update(level=0.0, last_text="")
        else:
            warm_recognizer()
            if settings["always_listening"]:
                start_wake_service(brain, mode="companion")
        return {"ok": True, "settings": companion_settings()}


def wake_loop(max_cycles: int = 60, timeout_s: int = 5, culture: str = "en-US",
              on_wake=None, sleep=time.sleep) -> dict:
    """Listen cycles until the wake word is heard or cycles run out."""
    for i in range(max_cycles):
        res = listen_once(timeout_s=timeout_s, culture=culture)
        if res.get("text") and contains_wake_word(res["text"]):
            if on_wake:
                on_wake(res["text"])
            return {"woke": True, "cycles": i + 1, "heard": res["text"]}
        sleep(0.2)
    return {"woke": False, "cycles": max_cycles, "heard": ""}


_whisper_models: dict = {}
_whisper_lock = threading.Lock()
_ASR_NOISE = ("thank you.", "thank you", "thanks.", "thanks for watching.",
              "thank you for watching.", "thank you very much.", "please subscribe.",
              "bye.", "bye", "[music]", "(music)", "[applause]", "...", "you", "you.",
              "uh", "um", "hmm", "huh", "ah", "oh", "the", "a", "and", "but", "so")


def _clean_asr(text: str) -> str:
    t = " ".join((text or "").split()).strip()
    low = t.lower().strip()
    if not low or low in _ASR_NOISE:
        return ""
    if sum(char.isalnum() for char in low) < 2:
        return ""
    return t


def _whisper_model(name: str, *, local_only: bool = False):
    """Load one Whisper model and keep it resident."""
    from .tamil import folder
    if name == "tamil-small":
        name,local_only = str(folder()/"asr"),True
    cpu_options = {"cpu_threads":3} if name == str(folder()/"asr") else {}
    with _whisper_lock:
        model = _whisper_models.get(name)
        if model is None:
            from faster_whisper import WhisperModel  # type: ignore

            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            model = WhisperModel(name, device="cpu", compute_type="int8",
                                 download_root=str(DATA_DIR / "whisper_models"),
                                 local_files_only=local_only,**cpu_options)
            _whisper_models[name] = model
        return model


_warm_lock = threading.Lock()


def warm_recognizer() -> None:
    """Load an installed Whisper model off the UI thread without recording."""
    if not mic_enabled() or not _warm_lock.acquire(blocking=False):
        return

    def load() -> None:
        try:
            model_dir = wake_model_path()
            if model_dir is not None and wake_detector_ready():
                _vosk_model(model_dir)
            engine = _asr_engine()
            if engine.startswith("faster-whisper-"):
                _whisper_model(engine.removeprefix("faster-whisper-"), local_only=True)
        except Exception:
            # Live recognition reports the actual engine error if loading still fails.
            pass
        finally:
            _warm_lock.release()

    threading.Thread(target=load, name="zeno-asr-warmup", daemon=True).start()


def transcribe_file(path: str, *, allow_online: bool = True) -> dict:
    """Transcribe a media file. faster-whisper (offline, ~1-2 s clips) first;
    then Vosk if a model is installed; then Google only when the optional
    speech_recognition package exists. Never uploads unless that last path is
    the only one left and the package is installed."""
    p = Path(path).expanduser()
    if not p.is_file():
        return {"ok": False, "detail": f"no such file: {p}"}
    source = p
    if not allow_online and p.suffix.lower() == ".wav":
        import wave

        try:
            with wave.open(str(p), "rb") as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, _STREAM_RATE) and (
                        0 < wav.getnframes() <= 35 * _STREAM_RATE):
                    source = _recognizer_samples(wav.readframes(wav.getnframes()))
        except (OSError, EOFError, wave.Error):
            pass
    fw = _faster_whisper_transcribe(source, local_only=not allow_online)
    if fw.get("ok"):
        return fw
    if not allow_online and fw.get("engine") and not wake_model_path():
        return {**fw, "detail": "No clear speech recognized. Check the selected input and try again."}
    try:
        import wave
        with wave.open(str(p), "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                raise ValueError("Vosk requires mono 16-bit PCM.")
            return _vosk_transcribe(wf.readframes(wf.getnframes()), wf.getframerate())
    except Exception as e:  # noqa: BLE001
        if not allow_online:
            return {"ok": False, "detail": f"No offline speech engine was able to transcribe this audio: {fw.get('detail') or e}"}
        try:
            import speech_recognition as sr  # type: ignore  # optional online
            r = sr.Recognizer()
            with sr.AudioFile(str(p)) as source:
                audio = r.record(source)
            text = _clean_asr(r.recognize_google(audio))
            if text:
                return {"ok": True, "text": text, "engine": "google-webspeech"}
        except Exception:
            pass
        return {"ok": False, "detail": "no speech engine ready "
                                       f"({fw.get('detail') or e}); install faster-whisper "
                                       "(pip install faster-whisper -r requirements-companion.txt) "
                                       "or use live `listen` (Windows SAPI)"}


def _recognizer_samples(pcm: bytes):
    """Raise quiet speech for ASR after VAD. Keep original PCM for voice matching."""
    import numpy as np

    samples = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
    block = 320
    end = len(samples) - len(samples) % block
    if end:
        frames = samples[:end].reshape(-1, block)
        peak_rms = float(np.sqrt(np.mean(frames * frames, axis=1)).max())
        if .001 <= peak_rms < .035:
            samples = np.clip(samples * min(24, .045 / peak_rms), -.95, .95)
    return samples


def _faster_whisper_transcribe(path, *, local_only: bool = False) -> dict:
    try:
        from faster_whisper import WhisperModel  # type: ignore  # noqa: F401
    except Exception:
        return {"ok": False}
    try:
        from .config import companion_settings

        prefs = companion_settings()
        tamil = prefs.get("tamil_speech",False)
        name = "tamil-small" if tamil else str(prefs.get("asr_model") or "base.en")
        model = _whisper_model(name, local_only=local_only)
        # Keep offline turns greedy on small CPUs and bias only the name.
        kwargs = dict(
            vad_filter=True, beam_size=1 if local_only else 5,
            vad_parameters={"threshold": .34, "speech_pad_ms": 700} if local_only else None,
            initial_prompt="Hey Zeno. Voice commands and questions for an assistant named Zeno.",
            hotwords="Hey Zeno",
            condition_on_previous_text=False,
        )
        if tamil:
            kwargs.update(language="ta",initial_prompt="வணக்கம் ஜீனோ! எனது வேலை, மின்னஞ்சல்கள், நினைவூட்டல்கள், பகிர்ந்த குறிப்புகள், பட்டியல், நேரம், இன்றைய திட்டம்.",
                          hotwords=None,temperature=0.0,beam_size=3,without_timestamps=True)
        source = str(path) if isinstance(path, (str, Path)) else path
        try:
            segments, info = model.transcribe(source, **kwargs)
        except TypeError:
            kwargs.pop("hotwords", None)
            kwargs.pop("vad_parameters", None)
            segments, info = model.transcribe(source, **kwargs)
        text = _clean_asr(" ".join(s.text.strip() for s in segments))
        return {"ok": bool(text), "text": text,
                "engine": f"faster-whisper-{name}",
                "language": getattr(info, "language", "")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"faster-whisper: {str(e)[:180]}"}


_hotkey_state: dict = {"listener": None, "brain": None, "busy": False}


def start_hotkey(brain, combo: str = "ctrl+space") -> dict:
    """Global push-to-talk: combo -> listen_once -> brain.handle(text).
    Needs optional pynput. Returns honest status."""
    if _hotkey_state["listener"] is not None:
        return {"ok": True, "detail": "hotkey already listening"}
    try:
        from pynput import keyboard  # type: ignore
    except Exception:
        return {"ok": False, "detail": "pynput not installed (pip install pynput)"}
    _hotkey_state["brain"] = brain

    def on_activate():
        if _hotkey_state["busy"]:
            return
        _hotkey_state["busy"] = True
        try:
            res = listen_for_turn(timeout_s=12)
            if res.get("ok") and res.get("text") and capture_is_current(res["epoch"]):
                turn = run_turn(brain, res["text"], "voice", early_voice=True, wait_for_speech=True)
                if turn["text"] and not turn.get("spoken_early"):
                    _speak_reply(brain, turn.get("spoken_reply") or turn["reply"], turn.get("delivery", "natural"))
        finally:
            _hotkey_state["busy"] = False

    try:
        keys = combo.lower().replace(" ", "").split("+")
        key_map = {"ctrl": keyboard.Key.ctrl_l, "space": keyboard.Key.space,
                   "alt": keyboard.Key.alt_l, "shift": keyboard.Key.shift_l}
        parts = [key_map.get(k) for k in keys if k in key_map]
        if len(parts) != len(keys) or not parts:
            return {"ok": False, "detail": f"unsupported combo {combo!r} (try ctrl+space)"}
        listener = keyboard.GlobalHotKeys({KbHotkeyStr(parts): on_activate})
        listener.start()
        _hotkey_state["listener"] = listener
        return {"ok": True, "detail": f"hotkey active: {combo}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


def KbHotkeyStr(parts) -> str:  # pynput format helper (e.g. '<ctrl>+<space>')
    names = []
    for p in parts:
        v = getattr(p, "value", None) or getattr(p, "name", str(p))
        names.append(f"<{v}>")
    return "+".join(names)


_wake_service: dict = {"thread": None, "stop": None, "brain": None, "queue": None}
_stream_state: dict = {"level": 0.0, "segments": 0, "heard": 0, "last_text": "",
                       "last_wake_at": None, "error": "", "awake_until": 0.0,
                       "last_command": "", "last_reply": "", "engine": "",
                       "followups_left": 0, "awake_deadline": 0.0, "companion_turns": 0}

_STREAM_RATE = 16000
_STREAM_BLOCK = 1024            # ~64 ms per audio callback
_SILENCE_CHUNKS = 14            # about 900 ms at 16 kHz (stops cutting off mid-thought)
_PREROLL_CHUNKS = 20            # keep ~1.3 s so a quieter opening survives onset detection


def _streaming_available() -> bool:
    import importlib.util
    return (importlib.util.find_spec("sounddevice") is not None
            and importlib.util.find_spec("numpy") is not None
            and _asr_engine().startswith(("faster-whisper", "vosk")))


def _asr_engine() -> str:
    import importlib.util
    try:
        from .config import companion_settings
        prefs = companion_settings()
        if prefs.get("tamil_speech"):
            from .tamil import ready
            return "faster-whisper-tamil-small" if ready() else "tamil-pack-missing"
        model = prefs.get("asr_model") or "base.en"
    except Exception:
        model = "base.en"
    if importlib.util.find_spec("faster_whisper") is not None:
        cache = DATA_DIR / "whisper_models"
        models = (cache / f"models--Systran--faster-whisper-{model}").glob("snapshots/*/model.bin")
        if model in _whisper_models or Path(model, "model.bin").is_file() or next(models, None):
            return f"faster-whisper-{model}"
    if wake_detector_ready():
        return "vosk"
    if sys.platform == "win32":
        return "windows-sapi-reco"
    return "none"


def streaming_status() -> dict:
    from .keyword import MODEL as keyword_model
    thread = _wake_service.get("thread")
    phase = _speech_state["phase"]
    if phase == "idle":
        phase = "thinking" if is_thinking() else "listening" if _manual_mic.locked() else "idle"
    start, levels = _speech_state["meter"]
    frame_ms = int(_speech_state.get("frame_ms") or 25)
    elapsed_ms = max(0.0, (time.monotonic() - start) * 1000.0) if start > 0 else 0.0
    index = max(0, int(elapsed_ms / frame_ms)) if levels else 0
    speaking_now = phase == "speaking" and index < len(levels)
    speech_level = levels[index] if speaking_now else 0.0
    speech_env = list(levels[index : index + 240]) if speaking_now else []
    speech_offset_ms = round(elapsed_ms - index * frame_ms, 2) if speaking_now else 0.0
    speech_seq = int(_speech_state.get("seq") or 0)
    return {"active": bool(thread is not None and thread.is_alive()
                            and _stream_state.get("mode") in ("streaming", "companion", "converse", "sapi-loop")),
            "level": round(_manual_level if _manual_mic.locked() else
                           float(_stream_state.get("level") or 0.0), 4),
            "phase": phase,
            "mic_enabled": mic_enabled(),
            "speech_level": speech_level,
            "speech_env": speech_env,
            "speech_frame_ms": frame_ms,
            "speech_index": index if speaking_now else 0,
            "speech_offset_ms": speech_offset_ms,
            "speech_seq": speech_seq,
            "speech_error": _speech_state["error"],
            "wake_detector": ("Hey Zeno + " if keyword_model.is_file() else "") +
                             ("Vosk offline" if wake_detector_ready() else "transcript detection"),
            "last_wake_check": _stream_state.get("last_wake_check", ""),
            "segments": int(_stream_state.get("segments") or 0),
            "heard": int(_stream_state.get("heard") or 0),
            "last_text": _stream_state.get("last_text") or "",
            "last_command": _stream_state.get("last_command") or "",
            "last_reply": _stream_state.get("last_reply") or "",
            "last_wake_at": _stream_state.get("last_wake_at"),
            "awake": time.time() < float(_stream_state.get("awake_until") or 0),
            "followups_left": int(_stream_state.get("followups_left") or 0),
            "companion_turns": int(_stream_state.get("companion_turns") or 0),
            "mode": _stream_state.get("mode") or "off",
            "engine": _stream_state.get("engine") or _asr_engine(),
            "error": _stream_state.get("error") or "",
            "available": _streaming_available()}


def _should_speak(brain) -> bool:
    try:
        from .config import companion_settings
        if not companion_settings().get("voice_replies", True):
            return False
    except Exception:
        pass
    return getattr(brain, "voice_on", False) is True


_reply_lock = threading.Lock()
_speech_state = {"phase": "idle", "error": "", "meter": (0.0, ()), "first_audio_at": 0.0,
                 "seq": 0, "frame_ms": 25, "spoken": "", "recent_spoken": (), "play_id": 0,
                 "spoken_snap": (0, ())}


def _begin_playback(path) -> None:
    from .voice import playback_levels
    from .turn_lifecycle import phase

    from .config import interaction_settings
    from .speaker import Echo
    next_echo = None
    if interaction_settings()["interruptions"]:
        try:
            next_echo = Echo(path)
        except Exception:
            next_echo = None  # Leave playback half duplex without a usable reference.
    _speech_state["echo"] = next_echo
    if _speech_state["phase"] == "preparing":
        _speech_state["first_audio_at"] = time.monotonic()
    _speech_state["phase"] = "speaking"
    phase("speaking")
    levels = playback_levels(path, frame_seconds=0.025)
    _speech_state["seq"] = int(_speech_state.get("seq") or 0) + 1
    _speech_state["frame_ms"] = 25
    _speech_state["meter"] = (time.monotonic(), levels)


_SENTENCE_END = re.compile(r"(?<=[.!?])(?:[\"”’])?\s+")


def _spoken_sentences(text: str) -> list[str]:
    """Split a reply into speakable sentences so the first audio starts
    after synthesizing one sentence, not the whole reply."""
    from .speech_stream import ends_with_abbreviation

    parts: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text or ""):
        parts.append(text[start:match.end()].strip())
        start = match.end()
    if text[start:].strip():
        parts.append(text[start:].strip())
    merged: list[str] = []
    for part in parts:
        if not part:
            continue
        if merged and ends_with_abbreviation(merged[-1], part):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return [chunk for sentence in merged for chunk in _first_clause(sentence)]


def _first_clause(sentence: str) -> list[str]:
    """Start long replies at a natural pause and keep short phrases together."""
    if len(sentence) > 125:
        for pause in re.finditer(r"[,;—]\s+", sentence):
            if 44 <= pause.start() <= 115 and len(sentence) - pause.end() >= 40:
                return [sentence[:pause.end()].rstrip(), sentence[pause.end():]]
    return [sentence]


def _speak_pipelined(sentences, brain, delivery: str, epoch: int, *,
                     cancelled=None, stop=None, play_id: int | None = None) -> None:
    """Synthesize the next sentence while the current one plays, so a
    multi-sentence reply has no silent synth gaps between sentences
    (the Zoey/Ultron listen-while-generating pattern, for speech)."""
    from pathlib import Path as _Path
    from queue import Empty, Full as _Full, Queue

    from .voice import play_wav, playback_epoch, spoken_delivery, synthesize_stream

    queue: Queue = Queue(maxsize=4)
    streaming = stop is not None
    stop = stop or threading.Event()

    def interrupted():
        return stop.is_set() or epoch != playback_epoch() or bool(cancelled and cancelled.is_set())
    profile = getattr(brain, "voice_profile", None)

    handoff = threading.Lock()

    def _safe_put(item) -> None:
        while not interrupted():
            with handoff:
                if interrupted():
                    break
                try:
                    queue.put_nowait(item)
                    return
                except _Full:
                    pass
            stop.wait(0.025)
        if item and item[1]:
            _Path(item[1]).unlink(missing_ok=True)

    def produce() -> None:
        tone = spoken_delivery.set(delivery)
        try:
            for sentence in sentences:
                if interrupted():
                    break

                def emit(path, _src=sentence) -> None:
                    _safe_put(({"ok": True, "wav": str(path), "text": _src}, str(path)))

                try:
                    count = synthesize_stream(sentence, profile, emit)
                except Exception:
                    count = 0
                if not count:
                    _safe_put(({"ok": False}, ""))
                    if not streaming:
                        break
        finally:
            spoken_delivery.reset(tone)
            # A full buffer used to drop the end marker and block the next turn.
            _safe_put(None)

    worker = threading.Thread(target=produce, name="zeno-tts-prefetch", daemon=True)
    worker.start()
    prev_spoken = ""
    cur_play_id = int(_speech_state.get("play_id") or 0) if play_id is None else play_id
    try:
        while True:
            try:
                item = queue.get(timeout=0.05)
            except Empty:
                if interrupted() or not worker.is_alive():
                    break
                continue
            if item is None:
                break
            result, name = item
            try:
                if interrupted():
                    break
                if not result.get("ok"):
                    _speech_state["error"] = "Spoken reply failed. Check sound output in Voice Studio."
                    if streaming:
                        continue
                    break
                cur_spoken = str(result.get("text") or "").strip()
                if cur_spoken and not interrupted():
                    recent = (prev_spoken, cur_spoken) if prev_spoken else (cur_spoken,)
                    _speech_state["spoken_snap"] = (cur_play_id, recent)
                    _speech_state["spoken"] = cur_spoken
                    _speech_state["recent_spoken"] = recent
                try:
                    played = play_wav(_Path(name))
                except Exception:
                    played = False
                if cur_spoken and played:
                    prev_spoken = cur_spoken
                if not played:
                    _speech_state["error"] = "Spoken reply failed. Check sound output in Voice Studio."
                    if not streaming:
                        break
            finally:
                if name:
                    try:
                        _Path(name).unlink(missing_ok=True)
                    except Exception:
                        pass
    finally:
        with handoff:
            stop.set()
        while True:
            try:
                pending = queue.get_nowait()
            except Empty:
                break
            if pending and pending[1]:
                _Path(pending[1]).unlink(missing_ok=True)


def _speak_stream_queue(brain, text_queue, delivery: str, epoch) -> None:
    """Use the same cancellable playback and cleanup as non-streamed replies."""
    from queue import Empty
    from .voice import playback_epoch, playback_observer, spoken_delivery
    from .turn_lifecycle import current_turn

    turn = current_turn.get()
    stop = threading.Event()
    cancelled = turn.cancelled if turn else None

    def clauses():
        while not stop.is_set() and epoch == playback_epoch() and not (cancelled and cancelled.is_set()):
            try:
                sentence = text_queue.get(timeout=.05)
            except Empty:
                continue
            if sentence is None:
                return
            sentence = " ".join(str(sentence).split())
            if sentence:
                yield from _first_clause(sentence)

    with _reply_lock:
        if not _should_speak(brain) or epoch != playback_epoch():
            return
        pid = int(_speech_state.get("play_id") or 0) + 1
        _speech_state["spoken_snap"] = (pid, ())
        _speech_state["play_id"] = pid
        _speech_state.update(phase="preparing", error="", spoken="", recent_spoken=())
        observer = playback_observer.set(_begin_playback)
        tone = spoken_delivery.set(delivery)
        try:
            _speak_pipelined(clauses(), brain, delivery, epoch,
                             cancelled=cancelled, stop=stop, play_id=pid)
        finally:
            stop.set()
            spoken_delivery.reset(tone)
            playback_observer.reset(observer)
            _speech_state.update(phase="idle", meter=(0.0, ()), echo=None, spoken="", recent_spoken=())
            _speech_state["spoken_snap"] = (pid, ())



def _speak_reply(brain, text: str, delivery: str = "natural") -> None:
    text = " ".join((text or "").split())
    if not text or not _should_speak(brain):
        return
    from .voice import playback_epoch, playback_observer, speak as _speak, spoken_delivery
    epoch = playback_epoch()
    with _reply_lock:
        if epoch != playback_epoch() or not _should_speak(brain):
            return

        pid = int(_speech_state.get("play_id") or 0) + 1
        _speech_state["spoken_snap"] = (pid, (text,))
        _speech_state["play_id"] = pid
        _speech_state.update(phase="preparing", error="", spoken=text, recent_spoken=(text,))
        observer = playback_observer.set(_begin_playback)
        tone = spoken_delivery.set(delivery)
        try:
            sentences = _spoken_sentences(text)
            if len(sentences) > 1 or len(text) > 120:
                _speak_pipelined(sentences, brain, delivery, epoch, play_id=pid)
            else:
                result = _speak(text, getattr(brain, "voice_profile", None))
                if epoch == playback_epoch() and (not result.get("ok") or result.get("played") is False):
                    _speech_state["error"] = "Spoken reply failed. Check sound output in Voice Studio."
        except Exception:
            _speech_state["error"] = "Spoken reply failed. Check sound output in Voice Studio."
        finally:
            spoken_delivery.reset(tone)
            playback_observer.reset(observer)
            _speech_state.update(phase="idle", meter=(0.0, ()), echo=None, spoken="", recent_spoken=())
            _speech_state["spoken_snap"] = (pid, ())


_REAL_SPEAK_REPLY = _speak_reply


def _followup_seconds() -> int:
    try:
        from .config import companion_settings
        return int(companion_settings().get("followup_seconds") or 12)
    except Exception:
        return 12


_MAX_FOLLOWUPS = 2            # follow-up commands accepted per wake (then sleep)
_MAX_AWAKE_SECONDS = 45       # time available for input between replies
_FILLER_WORDS = {"hey", "hi", "hello", "yo", "okay", "ok", "yeah", "yep", "yes",
                 "thanks", "thank you", "great", "cool", "nice", "perfect",
                 "bye", "goodbye", "never mind", "nevermind"}


def _close_awake_window() -> None:
    _stream_state["awake_until"] = 0.0
    _stream_state["awake_deadline"] = 0.0
    _stream_state["followups_left"] = 0
    _stream_state["waiting_for_first"] = False


def _resume_awake_window(turn_started: float, deadline: float, follow: int) -> None:
    if _stream_state["awake_deadline"] != deadline:
        return  # the listener was stopped or the window was reset during the reply
    if not _stream_state["followups_left"]:
        _close_awake_window()
        return
    ready = time.time()
    deadline += max(0.0, ready - turn_started)
    _stream_state["awake_deadline"] = deadline
    _stream_state["awake_until"] = min(ready + follow, deadline)


def _handle_utterance(brain, text: str, heard_at: float | None = None) -> None:
    """Companion turn: wake word opens a bounded hands-free window.

    Safeguards against background talk (TV, other people): at most
    _MAX_FOLLOWUPS follow-up commands, a bounded time for input,
    filler follow-ups close the window and identical repeats do not re-run. A new
    wake word always resets the window.
    """
    if not mic_enabled() or _manual_mic.locked() or _speech_state["phase"] == "speaking":
        return
    woke, directive = strip_leading_wake_word(text)
    now = time.time()
    _turn_mono = time.monotonic()
    _speech_state["first_audio_at"] = 0.0
    follow = _followup_seconds()
    deadline = float(_stream_state.get("awake_deadline") or 0.0)
    if deadline <= 0:
        deadline = now + _MAX_AWAKE_SECONDS
    captured = now if heard_at is None else heard_at
    awake = captured < float(_stream_state.get("awake_until") or 0) and captured < deadline
    yes_answer = False
    if woke:
        _stream_state["heard"] = int(_stream_state.get("heard") or 0) + 1
        _stream_state["last_wake_at"] = now
        _stream_state["followups_left"] = _MAX_FOLLOWUPS
        _stream_state["waiting_for_first"] = not directive
        deadline = now + _MAX_AWAKE_SECONDS
        _stream_state["awake_deadline"] = deadline
        _stream_state["awake_until"] = now + follow
    else:
        if not awake or int(_stream_state.get("followups_left") or 0) <= 0:
            return
        cleaned = directive.lower().strip(" .!?,")
        asked_question = str(_stream_state.get("last_reply") or "").strip().endswith("?")
        yes_answer = asked_question and cleaned in ("yes", "yeah", "yep", "ok", "okay")
        if cleaned in _FILLER_WORDS and not yes_answer:
            _close_awake_window()
            _stream_state["last_reply"] = "I’ll be here."
            _speak_reply(brain, "I’ll be here.")
            return
        if _stream_state.get("waiting_for_first"):
            _stream_state["waiting_for_first"] = False
            decremented = False
        else:
            _stream_state["followups_left"] = int(_stream_state.get("followups_left") or 0) - 1
            decremented = True
        _stream_state["awake_until"] = min(now + follow, deadline)
    if not directive:
        _stream_state["last_reply"] = "I’m listening."
        _speak_reply(brain, "I’m listening.")
        _resume_awake_window(now, deadline, follow)
        return
    if directive.lower().strip(" .!?,") in ("exit", "quit", "stop", "goodbye", "stand down"):
        _close_awake_window()
        _stream_state["last_reply"] = "I’ll be here."
        _speak_reply(brain, "I’ll be here.")
        return
    if not woke and not yes_answer and directive.lower() == str(_stream_state.get("last_command") or "").lower():
        if decremented:
            _stream_state["followups_left"] = int(_stream_state.get("followups_left") or 0) + 1
        _resume_awake_window(now, deadline, follow)
        return  # echo/repeat of the previous command: do not re-run it
    _stream_state["last_command"] = "" if private_input(directive) else directive[:200]
    reply = ""
    delivery = "natural"
    early = False
    turn: dict = {}
    try:
        brain._speaking = True
        turn = run_turn(brain, directive, "voice", early_voice=True, wait_for_speech=True)
        early = turn.get("spoken_early", False)
        reply = turn.get("spoken_reply") or turn["reply"]
        delivery = turn.get("delivery", "natural")
    except Exception:
        reply = "Something went wrong during that request. Try again from Companion."
    finally:
        try:
            _stream_state["last_reply"] = " ".join((reply or "").split())[:300]
            _stream_state["companion_turns"] = int(_stream_state.get("companion_turns") or 0) + 1
            if not early and not private_input(directive):
                _speak_reply(brain, reply, delivery)
        finally:
            brain._speaking = False
            _resume_awake_window(now, deadline, follow)
            try:
                from .latency import record as _latency_record

                _first_audio = float(_speech_state.get("first_audio_at") or 0.0)
                _latency_record({
                    "brain_ms": turn.get("brain_ms") if isinstance(turn, dict) else None,
                    "first_audio_ms": ((_first_audio - _turn_mono) * 1000
                                       if _first_audio >= _turn_mono > 0 else None),
                    "total_ms": (time.monotonic() - _turn_mono) * 1000,
                })
            except Exception:
                pass


_interrupt_busy = threading.Lock()


_HALT_PHRASES = frozenset({
    "stop", "pause", "quiet", "stop speaking",
    "நிறுத்து", "நிறுத்துங்க", "நிறுத்துங்கள்", "போதும்",
})


_queue_lock = threading.Lock()


def _unicode_tokens(value: str) -> tuple[str, ...]:
    """Tokenize while preserving Unicode combining marks (Tamil & Devanagari matras/signs)."""
    import unicodedata
    norm = unicodedata.normalize("NFC", (value or "").casefold())
    return tuple(re.findall(
        r"(?:[^\W_]|[\u0300-\u036f\u0900-\u0903\u093a-\u094f\u0951-\u0957\u0962-\u0963\u0b82-\u0bcd\u0bd7])+",
        norm,
    ))


def _contains_token_seq(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    n = len(needle)
    if not n or n > len(haystack):
        return False
    return any(haystack[i:i + n] == needle for i in range(len(haystack) - n + 1))


def _enqueue_wake_item(item) -> None:
    work = _wake_service.get("queue")
    if work is None:
        return
    with _queue_lock:
        for _ in range(4):
            try:
                work.put_nowait(item)
                return
            except queue.Full:
                try:
                    work.get_nowait()
                    work.task_done()
                except queue.Empty:
                    pass
            except Exception:
                return


def _interrupt(pcm, epoch, stop, spoken, playback, *, play_id=None):
    """Decode outside the capture callback and the busy reply worker."""
    from . import speaker, voice
    from .config import interaction_settings
    try:
        def valid():
            return (not stop.is_set() and capture_is_current(epoch) and not _manual_mic.locked()
                    and playback == voice.playback_epoch() and interaction_settings()["interruptions"]
                    and (play_id is None or play_id == _speech_state.get("play_id")))
        enrolled = speaker.profile().exists()
        outcome = speaker.match_outcome(pcm)
        if not valid() or outcome not in ("matched", "not_enrolled", "too_short"):
            return
        res = _faster_whisper_transcribe(_recognizer_samples(pcm), local_only=True)
        text = res.get("text", "").strip()
        woke, directive = strip_leading_wake_word(text)
        heard_tokens = _unicode_tokens(text)
        dir_phrase = " ".join(_unicode_tokens(directive))
        if not heard_tokens or not valid():
            return
        halt = dir_phrase in _HALT_PHRASES or " ".join(heard_tokens) in _HALT_PHRASES
        if outcome == "too_short" and not halt:
            return
        if not halt:
            # Suppress echo only against whole-token sequences of raw + TTS-normalized spoken text.
            sources = spoken if isinstance(spoken, (tuple, list)) else (spoken,)
            candidates = []
            joined_raw: list[str] = []
            joined_clean: list[str] = []
            for src in sources:
                s = str(src or "")
                if s:
                    raw_toks = _unicode_tokens(s)
                    candidates.append(raw_toks)
                    joined_raw.extend(raw_toks)
                    try:
                        clean_toks = _unicode_tokens(voice.clean_for_speech(s))
                        candidates.append(clean_toks)
                        joined_clean.extend(clean_toks)
                    except Exception:
                        pass
            if len(sources) > 1:
                if joined_raw:
                    candidates.append(tuple(joined_raw))
                if joined_clean:
                    candidates.append(tuple(joined_clean))
            if any(_contains_token_seq(hay, heard_tokens) for hay in candidates):
                return
        if enrolled != speaker.profile().exists() or not (woke or halt or enrolled):
            return
        voice.stop_playback()
        if not halt and not stop.is_set() and capture_is_current(epoch):
            _enqueue_wake_item((None, time.time(), epoch, text if woke else "Hey Zeno " + text))
    except Exception:
        _stream_state["error"] = "Interruption unavailable. Check local speech in System."
    finally:
        _interrupt_busy.release()


def wake_model_path():
    for directory in (VOSK_MODEL_DIR, ASSET_ROOT / "vosk_model"):
        if (directory / "am" / "final.mdl").is_file():
            return directory
    return None


def wake_detector_ready():
    from importlib.util import find_spec
    return bool(wake_model_path() and find_spec("vosk"))


@lru_cache(maxsize=2)
def _vosk_model(directory):
    from vosk import Model, SetLogLevel
    SetLogLevel(-1)
    return Model(str(directory))


def _vosk_transcribe(pcm, rate=_STREAM_RATE):
    from vosk import KaldiRecognizer
    directory = wake_model_path()
    if directory is None:
        raise ValueError("Vosk model missing.")
    recognizer = KaldiRecognizer(_vosk_model(directory), rate)
    texts = []
    for offset in range(0, len(pcm), 8000):
        if recognizer.AcceptWaveform(pcm[offset:offset+8000]):
            texts.append(json.loads(recognizer.Result()).get("text", ""))
    texts.append(json.loads(recognizer.FinalResult()).get("text", ""))
    text = " ".join(filter(None, texts))
    return {"ok": bool(text), "text": text, "engine": "Vosk offline"}


def _decode_wake(pcm, phrase, end):
    if phrase in ("hey zeno", "hey xeno", "hey zee no", "hey zen oh"):
        tail = pcm[int(end * _STREAM_RATE)*2:]
        if len(tail) < 12800:
            return "Hey Zeno"
        if _asr_engine().startswith("faster-whisper"):
            result = _faster_whisper_transcribe(_recognizer_samples(tail), local_only=True)
        else:
            result = _vosk_transcribe(tail)
        return ("Hey Zeno " + result.get("text", "")).strip()
    # A common English word such as "zero" needs independent confirmation.
    result = _faster_whisper_transcribe(_recognizer_samples(pcm), local_only=True)
    text = result.get("text", "")
    woke, _ = strip_leading_wake_word(text)
    return text if woke else ""


def _wake_prefix(pcm: bytes) -> tuple[str, float] | None:
    """Return the detected initial phrase and its end time in seconds."""
    from vosk import KaldiRecognizer
    model = _vosk_model(wake_model_path())
    candidates = ("hey zeno", "hey zee no", "hey zen oh", "hey zero", "hey xeno")
    phrases = {phrase for phrase in candidates
               if all(model.vosk_model_find_word(word) >= 0 for word in phrase.split())}
    grammar = json.dumps(sorted(phrases) + ["[unk]"])
    recognizer = KaldiRecognizer(model, _STREAM_RATE, grammar)
    recognizer.SetWords(True)
    # Only the opening of the utterance may start a new wake window.
    blocks = pcm[:3 * _STREAM_RATE * 2]
    results = []
    for offset in range(0, len(blocks), 3200):
        if recognizer.AcceptWaveform(blocks[offset:offset+3200]):
            results.extend(json.loads(recognizer.Result()).get("result", []))
    results.extend(json.loads(recognizer.FinalResult()).get("result", []))
    for phrase in sorted(phrases, key=lambda item: -len(item.split())):
        words = results[:len(phrase.split())]
        if (words and words[0]["start"] <= 1.15 and words[-1]["end"] <= 2.35
                and " ".join(word["word"] for word in words) == phrase
                and min(word["conf"] for word in words) >= .62):
            return phrase, float(words[-1]["end"])
    return None


def _transcribe_segment(brain, pcm_bytes: bytes, heard_at: float, epoch: int, stop) -> None:
    """Transcribe one VAD segment and run the companion/wake turn."""
    import wave as _wave

    from .speaker import match_outcome, matches
    if stop.is_set() or not capture_is_current(epoch) or _manual_mic.locked():
        return
    asleep = (_stream_state.get("mode") != "converse"
              and heard_at >= float(_stream_state.get("awake_until") or 0))
    from .keyword import detected
    if asleep and detected(pcm_bytes):
        # The acoustic model is allowed to open a window only. Never infer
        # a command, bypass speaker checks or revive a cancelled capture.
        if not matches(pcm_bytes) and match_outcome(pcm_bytes) != "too_short":
            _stream_state["last_wake_check"] = "Possible wake phrase. Voice filter declined it."
            return
        if not stop.is_set() and capture_is_current(epoch) and not _manual_mic.locked():
            _stream_state["last_wake_check"] = "Hey Zeno acoustic match"
            _stream_state["segments"] += 1
            _handle_utterance(brain, "Hey Zeno", heard_at)
        return
    gate_active = asleep and wake_detector_ready()
    prefix = None
    if gate_active:
        try:
            prefix = _wake_prefix(pcm_bytes)
        except (OSError, RuntimeError, ValueError):
            _stream_state["error"] = "Offline wake model could not start. Check Voice studio."
            _stream_state["last_wake_check"] = "Detector unavailable"
            return
        if prefix is None:
            _stream_state["last_wake_check"] = "Speech received. Wake phrase missed."
            return
    verified = matches(pcm_bytes)
    if not verified:
        if not prefix:
            return
        # A brief wake phrase can open a listening window, but the next
        # request must supply a match before any command can be dispatched.
        if match_outcome(pcm_bytes) != "too_short":
            _stream_state["last_wake_check"] = "Possible wake phrase. Voice filter declined it."
            return
    if prefix:
        try:
            text = _decode_wake(pcm_bytes, *prefix)
        except (OSError, RuntimeError, ValueError):
            _stream_state["error"] = "The offline wake command could not be decoded."
            return
        if not stop.is_set() and capture_is_current(epoch) and not _manual_mic.locked():
            if not text:
                _stream_state["last_wake_check"] = "Similar phrase. Wake phrase missed."
            elif not verified and split_wake_word(text) != (True, ""):
                _stream_state["last_wake_check"] = "Repeat the request with a longer voice sample."
            else:
                _stream_state["last_wake_check"] = ("Wake phrase confirmed" if verified else
                                                    "Wake phrase heard. Checking your next request.")
                _stream_state["segments"] += 1
                _handle_utterance(brain, text, heard_at)
        return
    seg_dir = DATA_DIR / "wake_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    # Skip tiny sub-0.35s clicks/rustles before hitting Whisper/Vosk.
    if len(pcm_bytes) < int(_STREAM_RATE * 2 * 0.35):
        return
    path = seg_dir / f"seg_{int(time.time() * 1000)}.wav"
    try:
        with _wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(_STREAM_RATE)
            wf.writeframes(pcm_bytes)
        res = transcribe_file(str(path), allow_online=False)
        raw_text = (res.get("text") or "").strip() if res.get("ok") else ""
        text = _clean_asr(raw_text)
        if stop.is_set() or not capture_is_current(epoch) or _manual_mic.locked():
            return
        _stream_state["segments"] += 1
        _stream_state["engine"] = str(res.get("engine") or _stream_state.get("engine") or "")
        if asleep:
            _stream_state["last_wake_check"] = ("Wake phrase confirmed" if strip_leading_wake_word(text)[0]
                                                else "Speech received. Wake phrase missed." if text
                                                else "A sound reached the microphone. No clear words were recognized.")
        if not text:
            return
        if _stream_state.get("mode") == "converse":
            if text.lower().strip(" .!?,") in ("exit", "quit", "stop", "goodbye", "stand down"):
                stop.set()
                return
            _stream_state["heard"] += 1
            _stream_state["turns"] = int(_stream_state.get("turns") or 0) + 1
            reply = ""
            delivery = "natural"
            early = False
            try:
                brain._speaking = True
                turn = run_turn(brain, text, "voice", early_voice=True, wait_for_speech=True)
                early = turn.get("spoken_early", False)
                reply = turn.get("spoken_reply") or turn["reply"]
                delivery = turn.get("delivery", "natural")
            except Exception:
                reply = ""
            finally:
                if not early:
                    _speak_reply(brain, reply, delivery)
                brain._speaking = False
            return
        _handle_utterance(brain, text, heard_at)
    except Exception:
        pass
    finally:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass


def _transcribe_worker(brain, work_queue, stop) -> None:
    while True:
        try:
            segment = work_queue.get(timeout=0.25)
        except queue.Empty:
            if stop.is_set():
                return
            continue
        try:
            if segment is None or stop.is_set():
                return
            if not capture_is_current(segment[2]) or _manual_mic.locked():
                continue
            if segment[0] is None:
                while (_speech_state["phase"] == "speaking" or is_thinking()) and not stop.wait(.05):
                    if not capture_is_current(segment[2]):
                        break
                if not stop.is_set() and capture_is_current(segment[2]):
                    _handle_utterance(brain, segment[3], segment[1])
            else:
                _transcribe_segment(brain, *segment, stop)
        finally:
            work_queue.task_done()


def _enqueue_segment(segment: bytes, heard_at: float) -> None:
    work = _wake_service.get("queue")
    if work is None:
        return
    item = (segment, heard_at, _mic_epoch)
    with _queue_lock:
        try:
            work.put_nowait(item)
        except queue.Full:  # full: drop the oldest queued utterance, keep the newest
            try:
                work.get_nowait()
                work.task_done()
                work.put_nowait(item)
            except Exception:
                pass
        except Exception:
            pass


def _sapi_loop(brain, stop) -> None:
    """Zero-dependency fallback: repeated short SAPI listen windows."""
    _stream_state["mode"] = "sapi-loop"
    _stream_state["engine"] = "windows-sapi-reco"
    while not stop.is_set():
        if _manual_mic.locked() or _speech_state["phase"] == "speaking":
            stop.wait(0.1)
            continue
        res = _capture_turn(5, "en-US", lambda: stop.is_set() or _manual_mic.locked()
                            or _speech_state["phase"] == "speaking")
        if _manual_mic.locked() or _speech_state["phase"] == "speaking":
            continue
        if stop.is_set() or not mic_enabled():
            break
        if res.get("detail") and res["detail"] != "No speech detected.":
            _stream_state["error"] = res["detail"]
        text = res.get("text") or ""
        from .speaker import profile
        if text and not profile().exists():
            _stream_state["segments"] += 1
            _handle_utterance(brain, text)
        else:
            stop.wait(0.25)  # non-SAPI listen_once can return instantly; avoid a hot spin


def _stream_thread(brain, stop, ready) -> None:
    """Continuous mic stream with RMS voice-activity segmentation.

    A short pre-roll is kept so the first syllable of "Hey Zeno" survives;
    finished utterances go through one worker so segments run in order.
    """
    import collections

    import numpy as np
    import sounddevice as sd

    if _stream_state.get("mode") not in ("converse", "companion"):
        _stream_state["mode"] = "companion"
    _stream_state["engine"] = _asr_engine()
    _stream_state["error"] = ""
    speech = bytearray()
    preroll: collections.deque = collections.deque(maxlen=_PREROLL_CHUNKS)
    silence = 0
    active = False
    heard_at = 0.0

    interruption = None

    def _flush():
        nonlocal active, silence, interruption
        segment = bytes(speech)
        onset.clear()
        speech.clear()
        preroll.clear()
        active = False
        silence = 0
        if interruption is not None:
            args, kw, interruption = interruption[0], interruption[1], None
            if len(segment) > 11200 and _interrupt_busy.acquire(False):
                threading.Thread(target=_interrupt, args=(segment, *args), kwargs=kw, daemon=True).start()
            return
        if len(segment) > _STREAM_RATE * 2 * 0.35:
            _enqueue_segment(segment, heard_at)

    gate = _SpeechGate()
    onset = collections.deque(maxlen=4)

    def _callback(indata, frames, _time_info, _status):
        nonlocal silence, active, heard_at, interruption
        if stop.is_set():
            return
        level = float(np.sqrt(np.mean(np.square(indata.astype(np.float32)))) / 32768.0) if len(indata) else 0.0
        _stream_state["level"] = level
        echo = _speech_state.get("echo")
        if _manual_mic.locked() or (echo is None and interruption is None and
                (getattr(brain, "_speaking", False) or _speech_state["phase"] == "speaking")):
            interruption = None
            onset.clear()
            speech.clear()
            preroll.clear()
            active = False
            return
        chunk = pcm(indata)
        if echo is not None:
            chunk = echo.clean(chunk)
            level = float(np.sqrt(np.mean(np.frombuffer(chunk, "<i2").astype(np.float32)**2)) / 32768)
        voiced = gate.voiced(chunk, level, active)
        if not active:
            onset.append(voiced)
            if sum(onset) < 2:
                preroll.append(chunk)
                return
        if echo is not None and interruption is None and (active or voiced):
            from .voice import playback_epoch
            pair = _speech_state.get("spoken_snap")
            if pair is not None:
                snap_pid, snap = pair
            else:
                snap_pid = int(_speech_state.get("play_id") or 0)
                snap = _speech_state.get("recent_spoken") or (_speech_state.get("spoken", ""),)
            interruption = ((_mic_epoch, stop, snap, playback_epoch()),
                            {"play_id": snap_pid})
        if voiced:
            if not active:
                heard_at = time.time()
                speech.extend(b"".join(preroll))
                preroll.clear()
            speech.extend(chunk)
            silence = 0
            active = True
            if len(speech) > _STREAM_RATE * 2 * 30:  # cap: flush noisy-room run-ons
                _flush()
        elif active:
            speech.extend(chunk)
            silence += 1
            if silence >= (6 if interruption else _SILENCE_CHUNKS):
                _flush()
        else:
            preroll.append(chunk)

    try:
        while not stop.is_set() and mic_enabled():
            if _manual_mic.locked() or (_speech_state["phase"] == "speaking" and not _speech_state.get("echo")):
                stop.wait(0.05)
                continue
            active_dev = _input_device()
            with _capture_device, _audio_thread():
                if stop.is_set() or _manual_mic.locked() or not mic_enabled():
                    continue
                stream_kwargs, pcm = _stream_input(sd, np)
                with sd.InputStream(callback=_callback, **stream_kwargs) as stream:
                    if not getattr(stream, "active", True):
                        raise RuntimeError("Microphone did not start.")
                    if str(_stream_state.get("error") or "").startswith("Microphone capture failed:"):
                        _stream_state["error"] = ""
                    ready.set()
                    next_dev_check = time.monotonic() + 0.75
                    while not stop.wait(0.05):
                        if not getattr(stream, "active", True):
                            raise RuntimeError("Microphone disconnected or stopped.")
                        now_mono = time.monotonic()
                        if now_mono >= next_dev_check:
                            next_dev_check = now_mono + 0.75
                            if _input_device() != active_dev:
                                break
                        if _manual_mic.locked() or (_speech_state["phase"] == "speaking" and not _speech_state.get("echo")):
                            break
            interruption = None
            gate.reset()
            onset.clear()
            speech.clear()
            preroll.clear()
            active = False
            _stream_state["level"] = 0.0
    except Exception as error:
        _stream_state["error"] = f"Microphone capture failed: {str(error)[:75]}. Choose another input in Voice studio."
    finally:
        _stream_state["level"] = 0.0
        stop.set()
        ready.set()


def start_wake_service(brain, mode: str | None = None) -> dict:
    """Background wake-word listening on the system microphone.

    Streams the mic continuously with voice-activity segmentation when
    sounddevice is available (no browser speech engine involved); otherwise
    falls back to repeated Windows SAPI listen windows. "Hey Zeno" opens a
    hands-free window, the command runs through the Brain, and the reply is
    spoken when companion voice is on.
    """
    import threading

    if not mic_enabled():
        return {"ok": False, "detail": "Microphone is off."}
    if not _streaming_available() and _input_device().lower() != "default":
        return {"ok": False, "detail": "The selected input needs offline speech dependencies."}
    if _wake_service["thread"] is not None and _wake_service["thread"].is_alive():
        prior_stop = _wake_service.get("stop")
        if prior_stop is not None and prior_stop.is_set():
            return {"ok": False, "detail": "Previous microphone listener is still stopping. Retry in a moment."}
        if mode and _stream_state.get("mode") == "converse":
            _stream_state["mode"] = mode
        return {"ok": True, "detail": "companion already listening"}
    streaming = _streaming_available()
    from .speaker import profile
    if not streaming and profile().exists():
        return {"ok": False, "detail": "Install offline recognition in Voice studio or forget the voice profile."}
    if not streaming and sys.platform != "win32":
        return {"ok": False, "detail": "Install the offline companion audio dependencies to enable the wake word."}
    stop = threading.Event()
    _wake_service["stop"] = stop
    _wake_service["brain"] = brain
    work_queue: queue.Queue = queue.Queue(maxsize=4)
    _wake_service["queue"] = work_queue
    threading.Thread(target=_transcribe_worker, args=(brain, work_queue, stop),
                     daemon=True, name="zeno-wake-transcribe").start()
    target_mode = mode or ("converse" if _stream_state.get("mode") == "converse" else "companion")
    _stream_state.update({"level": 0.0, "segments": 0, "heard": 0, "last_text": "",
                          "last_wake_at": None, "error": "", "awake_until": 0.0,
                          "last_wake_check": "",
                          "last_command": "", "last_reply": "",
                          "followups_left": 0, "awake_deadline": 0.0, "companion_turns": 0,
                          "waiting_for_first": False,
                          "mode": target_mode if streaming else "sapi-loop"})
    target = _stream_thread if streaming else _sapi_loop
    ready = threading.Event()
    args = (brain, stop, ready) if streaming else (brain, stop)
    thread = threading.Thread(target=target, args=args, daemon=True, name="zeno-wake-service")
    _wake_service["thread"] = thread
    thread.start()
    if streaming and (not ready.wait(6) or stop.is_set()):
        stop.set()
        return {"ok": False, "detail": _stream_state["error"] or
                "Microphone did not open in time. Finish playback or Talk and retry."}
    mode_text = "streaming microphone" if target is _stream_thread else "system microphone (SAPI loop)"
    return {"ok": True, "detail": f"companion listening on the {mode_text}"}


def start_companion(brain) -> dict:
    """Start always-listening companion ears when the config enables it."""
    try:
        from .config import companion_settings
        enabled = bool(companion_settings().get("always_listening", False))
    except Exception:
        enabled = True
    if not enabled:
        return {"ok": False, "detail": "companion listening is off in settings"}
    return start_wake_service(brain, mode="companion")


def stop_companion() -> dict:
    return stop_wake_service()


def companion_status() -> dict:
    status = wake_service_status()
    status["streaming"] = streaming_status()
    try:
        from .config import companion_settings
        status["settings"] = companion_settings()
    except Exception:
        status["settings"] = {}
    return status


def stop_wake_service() -> dict:
    stop = _wake_service.get("stop")
    if stop is not None:
        stop.set()
    work = _wake_service.get("queue")
    if work is not None:
        try:
            work.put_nowait(None)
        except Exception:
            pass
    _close_awake_window()
    thread = _wake_service.get("thread")
    if thread is not None and thread.is_alive():
        thread.join(timeout=2.0)
    return {"ok": True, "detail": "wake-word service stopping"
            if thread is not None and thread.is_alive() else "wake-word service stopped"}


def wake_service_status() -> dict:
    thread = _wake_service.get("thread")
    stop = _wake_service.get("stop")
    active = bool(mic_enabled() and thread is not None and thread.is_alive() and stop is not None and not stop.is_set())
    return {"active": active, "mode": (_stream_state.get("mode") or "off") if active else "off"}


def streaming_converse(brain, max_turns: int = 10, timeout_s: float = 180) -> dict:
    """Continuous streaming conversation over the mic stream.

    Segments are transcribed as they end; every segment is a turn (no wake
    word needed), replies are spoken when voice is on, and audio is gated
    while Zeno is speaking. Falls back to the turn-based converse_loop when
    sounddevice is unavailable.
    """
    if not _streaming_available():
        r = converse_loop(brain, max_turns=max_turns)
        return {**r, "mode": "turn-based fallback"}
    _stream_state["turns"] = 0
    _stream_state["mode"] = "converse"
    stop_wake_service()
    r = start_wake_service(brain)  # mode preset to converse is kept by _stream_thread
    _stream_state["mode"] = "converse"
    if not r.get("ok"):
        return {**r, "turns": 0}
    deadline = time.time() + max(10, int(timeout_s))
    while time.time() < deadline and int(_stream_state.get("turns") or 0) < max(1, int(max_turns)):
        time.sleep(0.25)
        if not wake_service_status()["active"]:
            break
    turns = int(_stream_state.get("turns") or 0)
    stop_wake_service()
    _stream_state["mode"] = "off"
    return {"ok": True, "turns": turns, "mode": "streaming"}


def converse_loop(brain, max_turns: int = 10, listen_fn=None, speak_fn=None) -> dict:
    """Hands-free conversation: listen -> Brain -> speak, until silence/exit.

    Terminal-first (the dashboard mic button is the one-shot equivalent).
    While Zeno speaks, listening is paused because speak() blocks, which
    gives simple echo protection without a full-duplex audio pipeline.
    """
    listen = listen_fn or listen_once
    turns = 0
    heard_any = False
    while turns < max(1, int(max_turns)):
        res = listen(timeout_s=10)
        text = (res.get("text") or "").strip() if res.get("ok") else ""
        if not text:
            break
        heard_any = True
        if text.lower().strip(" .!?,") in ("exit", "quit", "stop", "goodbye", "stand down"):
            break
        turn = run_turn(brain, text, "voice")
        reply = turn.get("spoken_reply") or turn["reply"]
        turns += 1
        if getattr(brain, "voice_on", False):
            try:
                if speak_fn is not None:
                    speak_fn(" ".join(reply.split()))
                else:
                    _speak_reply(brain, reply)
            except Exception:
                pass
    return {"ok": True, "turns": turns, "heard": heard_any}


def scribe_meeting(memory, wav_path: str) -> dict:
    """Transcribe a meeting recording into memory + a saved transcript."""
    res = transcribe_file(wav_path)
    if not res.get("ok"):
        return res
    MEETINGS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = MEETINGS_DIR / f"meeting_{stamp}.txt"
    out.write_text(res["text"], encoding="utf-8")
    for sent in re.split(r"(?<=[.!?])\s+", res["text"]):
        s = sent.strip()
        if len(s) >= 40:
            memory.remember(s, source=str(out), topic="meeting")
    memory.audit("ears", "meeting_scribed", str(out))
    return {"ok": True, "transcript": str(out), "chars": len(res["text"])}


def audio_capabilities() -> dict:
    caps = {"windows-sapi-reco": sys.platform == "win32",
            "vosk": wake_detector_ready(),
            "ffmpeg": bool(shutil.which("ffmpeg"))}
    return caps


def hotkey_status() -> dict:
    """Dashboard-safe status for the optional global push-to-talk hotkey."""
    import importlib.util
    return {"active": _hotkey_state["listener"] is not None,
            "available": importlib.util.find_spec("pynput") is not None,
            "combo": "ctrl+space"}


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


_HINGLISH_MARKERS = {
    "hai", "hain", "kya", "mera", "meri", "mujhe", "tum", "aap", "kaise",
    "bhai", "boss", "karo", "karna", "chahiye", "nahi", "matlab", "accha",
    "theek", "bahut", "zaroor", "abhi", "kab", "kyun", "kahan",
}
_TANGLISH_MARKERS = {
    "epdi", "eppa", "sollu", "va", "da", "machi", "super", "nalla", "romba",
    "konjam", "apram", "seri", "sari", "pannu", "venum", "mudiyum", "kelvi",
    "tamil", "enna", "inga", "anga", "saptiya", "seekram",
}


def looks_hindi(text: str) -> bool:
    if _DEVANAGARI_RE.search(text or ""):
        return True
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    return len(words & _HINGLISH_MARKERS) >= 2


def looks_tanglish(text: str) -> bool:
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    return len(words & _TANGLISH_MARKERS) >= 2
