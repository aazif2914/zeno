"""Optional local speaker matching and playback-reference echo reduction."""
from functools import lru_cache
import hashlib
from pathlib import Path
import threading
import time
from tempfile import NamedTemporaryFile
import wave

from . import config

_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
        "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx")
_SHA = "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5"
_RESNET_URL = ("https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/"
               "resolve/f0c48c2/voxceleb_resnet34_LM.onnx")
_RESNET_SHA = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
_lock = threading.Lock()


def _selector():
    return config.DATA_DIR / "speaker-engine.txt"


def _engine():
    try:
        return "resnet34" if _selector().read_text(encoding="ascii").strip() == "resnet34" else "campplus"
    except (OSError, UnicodeError):
        return "campplus"


def profile(engine=None):
    engine = engine or _engine()
    return config.DATA_DIR / ("speaker-resnet34.npy" if engine == "resnet34" else "speaker.npy")


def model(engine=None):
    engine = engine or _engine()
    return config.DATA_DIR / ("wespeaker-resnet34.onnx" if engine == "resnet34" else "camp.onnx")


def status():
    from .ears import wake_detector_ready
    engine = _engine()
    return {"model": model().is_file(), "enrolled": profile().exists(),
            "speaker_engine": "WeSpeaker ResNet34" if engine == "resnet34" else "CAMPPlus",
            "resnet_ready": model("resnet34").is_file(), "resnet_active": engine == "resnet34",
            "camp_enrolled": profile("campplus").is_file() and model("campplus").is_file(),
            "wake_detector": wake_detector_ready()}


def install():
    import requests
    response = requests.get(_URL, timeout=(10, 90))
    response.raise_for_status()
    if hashlib.sha256(response.content).hexdigest() != _SHA:
        raise ValueError("Speaker model checksum failed.")
    target = model("campplus")
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_bytes(response.content)
    session.cache_clear()
    session()


@lru_cache(maxsize=1)
def session():
    import onnxruntime as ort
    data = model("campplus").read_bytes()
    if hashlib.sha256(data).hexdigest() != _SHA:
        raise ValueError("Reinstall the speaker model.")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    return ort.InferenceSession(data, opts, providers=["CPUExecutionProvider"])


def _install_resnet():
    import requests

    target = model("resnet34")
    target.parent.mkdir(exist_ok=True, parents=True)
    checksum = hashlib.sha256()
    with NamedTemporaryFile(dir=target.parent, delete=False) as output:
        staged = Path(output.name)
        try:
            with requests.get(_RESNET_URL, stream=True, timeout=(10, 30)) as response:
                response.raise_for_status()
                size = 0
                for block in response.iter_content(65536):
                    size += len(block)
                    if size > 32_000_000:
                        raise ValueError("Unexpected WeSpeaker download size.")
                    checksum.update(block)
                    output.write(block)
            if checksum.hexdigest() != _RESNET_SHA:
                raise ValueError("WeSpeaker model checksum failed.")
        except BaseException:
            output.close()
            staged.unlink(missing_ok=True)
            raise
    try:
        with _lock:
            staged.replace(target)
            _resnet_session.cache_clear()
    finally:
        staged.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def _resnet_session(path):
    import onnxruntime as ort

    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != _RESNET_SHA:
        raise ValueError("Reinstall the WeSpeaker model.")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    return ort.InferenceSession(data, opts, providers=["CPUExecutionProvider"])


def _write_engine(engine):
    with NamedTemporaryFile(dir=config.DATA_DIR, mode="w", encoding="ascii", delete=False) as file:
        file.write(engine)
        staged = Path(file.name)
    try:
        staged.replace(_selector())
    finally:
        staged.unlink(missing_ok=True)


def speech_sample(pcm):
    """Measure voiced audio, excluding the wake buffer and trailing room tone."""
    import numpy as np
    from faster_whisper.vad import get_speech_timestamps
    x = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
    regions = get_speech_timestamps(x, threshold=.34, min_speech_duration_ms=160,
                                    min_silence_duration_ms=250, speech_pad_ms=75)
    if not regions:
        raise ValueError("No clear speech. Move closer or check the selected microphone.")
    return b"".join(pcm[r["start"]*2:r["end"]*2] for r in regions)


def embedding(pcm, engine=None):
    """Use model-specific analysis windows on normalized 16 kHz PCM."""
    engine = engine or _engine()
    resnet = engine == "resnet34"
    import numpy as np
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if len(x) < 9600:
        raise ValueError("Speak a longer sentence.")
    frames = np.lib.stride_tricks.sliding_window_view(x, 400)[::160].copy()
    if not resnet:
        frames -= frames.mean(axis=1, keepdims=True)
    rms = np.sqrt((frames**2).mean(axis=1))
    if (rms > max(.004, rms.max() * .07)).sum() < 45:
        raise ValueError("Speak closer to the microphone.")
    frames[:, 1:] -= .97 * frames[:, :-1]
    frames[:, 0] *= .03
    window = np.hamming(400) if not resnet else np.hanning(400) ** .85
    power = abs(np.fft.rfft(frames * window, 512)) ** 2
    bins = np.log1p(np.fft.rfftfreq(512, 1/16000) / 700)
    points = np.linspace(np.log1p(20/700), bins[-1], 82)
    filters = np.maximum(0, 1-abs(bins[:, None]-points[None, 1:-1])/(points[1]-points[0]))
    features = np.log(np.maximum(power @ filters, 1e-10))
    features -= features.mean(axis=0)
    runner = _resnet_session(model("resnet34")) if resnet else session()
    name = runner.get_inputs()[0].name if resnet else "x"
    vector = runner.run(None, {name: features[None].astype(np.float32)})[0].flatten()
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm < 1e-6:
        raise ValueError("No usable voice detected.")
    return vector / norm


def compare(vector, references):
    """Support existing single-vector profiles and up to three consistent samples."""
    import numpy as np
    refs = np.atleast_2d(references)
    if (refs.ndim != 2 or not 1 <= len(refs) <= 3 or refs.shape[1] != len(vector)
            or not np.isfinite(refs).all() or not np.allclose(np.linalg.norm(refs, axis=1), 1, atol=.01)):
        raise ValueError("Invalid voice profile. Enroll again.")
    center = refs.mean(axis=0)
    return float(vector @ center / max(float(np.linalg.norm(center)), 1e-6))


def match_outcome(pcm):
    """Return the reason the voice filter accepted or declined a sample."""
    import numpy as np
    with _lock:
        if not profile().exists():
            return "not_enrolled"
        try:
            voiced = speech_sample(pcm)
            if len(voiced) < 19200:
                return "too_short"
            vector = embedding(voiced)
        except ValueError:
            return "too_short"
        except Exception:
            return "unavailable"
        try:
            score = compare(vector, np.load(profile(), allow_pickle=False))
        except Exception:
            return "unavailable"
        return "matched" if score >= .60 else "different"


def matches(pcm):
    return match_outcome(pcm) in ("matched", "not_enrolled")


def wake_test_result(wake, pcm):
    outcome = match_outcome(pcm)
    if outcome == "not_enrolled":
        return {"wake": wake, "match": None}
    return {"wake": wake, "match": outcome == "matched", "voice_result": outcome}


def manage(action):
    from . import ears
    if action == "install":
        install()
    elif action == "install-resnet":
        _install_resnet()
    elif action == "use-campplus":
        with _lock:
            if not profile("campplus").is_file() or not model("campplus").is_file():
                raise ValueError("Enroll a CAMPPlus profile first.")
            _write_engine("campplus")
    elif action == "recognizer":
        ears._whisper_model("base.en")
    elif action == "forget":
        with _lock:
            profile("resnet34").unlink(missing_ok=True)
            profile("campplus").unlink(missing_ok=True)
            _selector().unlink(missing_ok=True)
    elif action in ("enroll", "enroll-resnet", "add", "test", "wake-test"):
        import numpy as np
        if not ears._streaming_available() or ears._stream_state.get("mode") == "sapi-loop" and ears.streaming_status()["active"]:
            raise ValueError("Install offline recognition and restart wake listening first.")
        engine = "resnet34" if action == "enroll-resnet" else _engine()
        if action != "wake-test" and not model(engine).is_file():
            raise ValueError("Install the speaker model first.")
        if not ears.mic_enabled() or not ears._manual_mic.acquire(False):
            raise ValueError("Enable the microphone and wait until it is free.")
        try:
            with ears._mic_setting_lock:
                ears._mic_epoch += 1
                epoch = ears._mic_epoch
            def cancelled():
                return epoch != ears._mic_epoch or ears._speech_state["phase"] != "idle"
            sample = ears._listen_mic_whisper(9, cancelled, sample_only=True, enrollment=action in ("enroll", "enroll-resnet", "add"))
            if cancelled() or not ears.capture_is_current(epoch):
                raise ValueError("Recording cancelled.")
            if not sample.get("pcm"):
                raise ValueError(sample.get("error") or sample.get("detail")
                                 or "No clear speech. Check the selected input and try again.")
            if action == "wake-test":
                if ears.wake_detector_ready():
                    prefix = ears._wake_prefix(sample["pcm"])
                    wake = bool(prefix and ears._decode_wake(sample["pcm"], *prefix))
                    result = wake_test_result(wake, sample["pcm"])
                    if cancelled() or not ears.capture_is_current(epoch):
                        raise ValueError("Recording cancelled.")
                    return result
                result = ears._faster_whisper_transcribe(
                    ears._recognizer_samples(sample["pcm"]), local_only=True)
                if cancelled() or not ears.capture_is_current(epoch):
                    raise ValueError("Recording cancelled.")
                if not result.get("ok"):
                    raise ValueError("No words recognized. Check Whisper and try again.")
                check = wake_test_result(ears.strip_leading_wake_word(result["text"])[0], sample["pcm"])
                if cancelled() or not ears.capture_is_current(epoch):
                    raise ValueError("Recording cancelled.")
                return check
            if action == "test":
                outcome = match_outcome(sample["pcm"])
                if cancelled() or not ears.capture_is_current(epoch):
                    raise ValueError("Recording cancelled.")
                if outcome == "not_enrolled":
                    raise ValueError("Enroll first.")
                return {"match": outcome == "matched", "voice_result": outcome}
            voiced = speech_sample(sample["pcm"])
            if action != "test" and len(voiced) < 80000:
                raise ValueError("Use a longer sentence with at least three seconds of clear speech.")
            vector = embedding(voiced, engine) if action == "enroll-resnet" else embedding(voiced)
            with _lock, ears._mic_setting_lock:
                if cancelled() or not ears.capture_is_current(epoch):
                    raise ValueError("Recording cancelled.")
                if action == "add":
                    if not profile().is_file():
                        raise ValueError("Enroll first.")
                    refs = np.load(profile(), allow_pickle=False)
                    score = compare(vector, refs)
                    if score < .60:
                        raise ValueError("Voice did not match. Existing profile unchanged.")
                    # Keep the initial enrollment as the anchor.
                    bank = np.atleast_2d(refs)
                    vector = np.vstack((bank[:1], bank[1:][-1:], vector))
                target = profile(engine)
                with target.with_suffix(".tmp").open("wb") as output:
                    np.save(output, vector)
                target.with_suffix(".tmp").replace(target)
                if action == "enroll-resnet":
                    _write_engine(engine)
        finally:
            ears._manual_level = 0
            ears._manual_mic.release()
    else:
        raise ValueError("Unknown speaker action.")
    return status()


class Echo:
    """Estimate delay against actual playback and subtract the fitted echo per block."""
    def __init__(self, path):
        import numpy as np
        with wave.open(str(path), "rb") as wav:
            if wav.getsampwidth() != 2:
                raise ValueError("Expected 16-bit playback.")
            x = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
            x = x.reshape(-1, wav.getnchannels()).mean(axis=1)
            self.samples = np.interp(np.arange(0, len(x), wav.getframerate()/16000),
                                     np.arange(len(x)), x).astype(np.float32)
        self.start = time.monotonic()

    def clean(self, pcm):
        import numpy as np
        x = np.frombuffer(pcm, "<i2").astype(np.float32)
        end = int((time.monotonic()-self.start)*16000)
        ref = self.samples[max(0,end-8000-len(x)):end+1600]
        if len(ref) < len(x):
            return pcm
        corr = np.correlate(ref, x, "valid")
        offset = int(np.argmax(abs(corr)))
        y = ref[offset:offset+len(x)]
        power = float(y @ y) + 1
        fit = float(corr[offset])
        if fit*fit < .04*power*float(x @ x):
            return pcm
        residual = x-y*(fit/power)
        if residual @ residual < .24*(x @ x):
            return bytes(len(pcm))
        return residual.clip(-32768,32767).astype("<i2").tobytes()
