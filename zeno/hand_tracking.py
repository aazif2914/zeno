"""Local hand detection for the cursor preview and the one-frame diagnostic."""
from __future__ import annotations

import base64
from hashlib import sha256
from io import BytesIO
from functools import lru_cache
import math
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
import time

from . import config


class OneEuro:
    """Adaptive 1-Euro low-pass filter: steady at rest, low-lag when moving."""

    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.4, d_cutoff: float = 1.0):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self._x: float | None = None
        self._dx: float = 0.0
        self._last_at: float | None = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def filter(self, x: float, at: float | None = None) -> float:
        now = time.monotonic() if at is None else at
        if self._last_at is None or self._x is None:
            self._last_at = now
            self._x = x
            self._dx = 0.0
            return x
        dt = min(max(now - self._last_at, 1.0 / 240.0), 0.2)
        self._last_at = now
        speed = (x - self._x) / dt
        ad = self._alpha(self.d_cutoff, dt)
        self._dx = ad * speed + (1.0 - ad) * self._dx
        cutoff = self.min_cutoff + self.beta * abs(self._dx)
        ax = self._alpha(cutoff, dt)
        self._x = ax * x + (1.0 - ax) * self._x
        return self._x

    def reset(self) -> None:
        self._x = None
        self._dx = 0.0
        self._last_at = None


class OneEuroPoint:
    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.4, d_cutoff: float = 1.0):
        self._fx = OneEuro(min_cutoff, beta, d_cutoff)
        self._fy = OneEuro(min_cutoff, beta, d_cutoff)

    def filter(self, x: float, y: float, at: float | None = None) -> tuple[float, float]:
        now = time.monotonic() if at is None else at
        return self._fx.filter(x, now), self._fy.filter(y, now)

    def reset(self) -> None:
        self._fx.reset()
        self._fy.reset()


_preview_smoother = OneEuroPoint(min_cutoff=1.2, beta=0.4)

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
             "hand_landmarker/float16/1/hand_landmarker.task")
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
MAX_MODEL_BYTES = 8_000_000
_download_lock = Lock()
_detect_lock = Lock()
_detector = None
_detector_key = None
_last_frame_ms = 0


class SetupError(ValueError):
    def __init__(self, state: str, detail: str):
        self.state = state
        super().__init__(detail)


def model_path() -> Path:
    return config.DATA_DIR / "hand_landmarker.task"


def _runtime():
    try:
        import mediapipe as mp
    except ModuleNotFoundError as error:
        if error.name == "mediapipe":
            raise SetupError("package_missing",
                "Install mediapipe into the Python environment that runs Zeno, then restart.") from None
        raise SetupError("unavailable", "MediaPipe is missing a runtime dependency. Reinstall it in Zeno’s Python environment.") from None
    except (ImportError, OSError):
        raise SetupError("unavailable", "MediaPipe could not load in Zeno’s Python environment.") from None
    if hasattr(getattr(getattr(mp, "tasks", None), "vision", None), "HandLandmarker"):
        return mp, "tasks"
    if hasattr(getattr(getattr(mp, "solutions", None), "hands", None), "Hands"):
        return mp, "legacy"
    raise SetupError("unavailable", "This MediaPipe build has no hand detector. Install a supported MediaPipe build.")


def status() -> dict:
    try:
        _, kind = _runtime()
        if kind == "tasks":
            _model_version()
        return {"state": "ready", "detail": "Hand tracking is ready. Start the preview and point your index finger."}
    except SetupError as error:
        return {"state": error.state, "detail": str(error)}


def install_model() -> dict:
    import requests

    _, kind = _runtime()
    if kind == "legacy":
        return status()
    with _download_lock:
        target = model_path()
        try:
            _model_version()
            return status()
        except SetupError:
            pass
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = None
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.get(MODEL_URL, stream=True, timeout=(5, 20), allow_redirects=False) as reply:
                    if reply.status_code != 200:
                        raise ValueError("Google’s hand model download is unavailable. Try again later.")
                    checksum = sha256()
                    size = 0
                    with NamedTemporaryFile(dir=target.parent, delete=False) as output:
                        staged = Path(output.name)
                        for block in reply.iter_content(65536):
                            size += len(block)
                            if size > MAX_MODEL_BYTES:
                                raise ValueError("The hand model download had an unexpected size.")
                            checksum.update(block)
                            output.write(block)
            if checksum.hexdigest() != MODEL_SHA256:
                raise ValueError("The hand model download failed its integrity check.")
            staged.replace(target)
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
    return status()


def detect(rgb) -> dict:
    global _detector, _detector_key, _last_frame_ms
    mp, kind = _runtime()
    with _detect_lock:
        key = _model_version() if kind == "tasks" else (kind,)
        if _detector_key != key:
            if _detector is not None:
                _detector.close()
                _detector, _detector_key = None, None
            if kind == "tasks":
                vision = mp.tasks.vision
                options = vision.HandLandmarkerOptions(
                    base_options=mp.tasks.BaseOptions(model_asset_buffer=_model_bytes(*key)),
                    running_mode=vision.RunningMode.VIDEO, num_hands=1,
                    min_hand_detection_confidence=0.42, min_hand_presence_confidence=0.48,
                )
                _detector = vision.HandLandmarker.create_from_options(options)
            else:
                _detector = mp.solutions.hands.Hands(static_image_mode=True, max_num_hands=1)
            _detector_key = key
        if kind == "tasks":
            image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            _last_frame_ms = max(_last_frame_ms + 1, time.monotonic_ns() // 1000000)
            hands = _detector.detect_for_video(image, _last_frame_ms).hand_landmarks
            landmarks = hands[0] if hands else ()
        else:
            hands = _detector.process(rgb).multi_hand_landmarks
            landmarks = hands[0].landmark if hands else ()
        if len(landmarks) > 8:
            x, y = float(landmarks[8].x), float(landmarks[8].y)
            if math.isfinite(x) and math.isfinite(y):
                point = {"hand": True, "x": min(1.0, max(0.0, x)), "y": min(1.0, max(0.0, y))}
                if len(landmarks) > 17:
                    def distance(a,b):
                        return math.hypot(landmarks[a].x-landmarks[b].x,landmarks[a].y-landmarks[b].y)
                    point["pinch"] = distance(4,8) < 0.32 * distance(5,17)
                return point
        return {"hand": False}


def _model_version() -> tuple[Path, int, int]:
    path = model_path()
    try:
        stat = path.stat()
        signature = (path, stat.st_mtime_ns, stat.st_size)
        if _model_bytes(*signature) is not None:
            return signature
    except OSError:
        pass
    raise SetupError("model_missing", "Open Extensions → Gesture cursor → Install models.")


@lru_cache(maxsize=1)
def _model_bytes(path: Path, modified_ns: int, size: int) -> bytes | None:
    if not 0 < size <= MAX_MODEL_BYTES:
        return None
    with path.open("rb") as source:
        data = source.read(MAX_MODEL_BYTES + 1)
    return data if len(data) == size and sha256(data).hexdigest() == MODEL_SHA256 else None


def detect_preview(frame: str) -> dict:
    import numpy as np
    from PIL import Image, UnidentifiedImageError

    if not isinstance(frame, str) or not 1 <= len(frame) <= 95_000:
        raise ValueError("Use a small camera preview frame.")
    try:
        data = base64.b64decode(frame, validate=True)
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            if image.width > 512 or image.height > 512:
                raise ValueError("The camera preview frame is too large.")
            rgb = np.asarray(image.convert("RGB"))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise ValueError("Zeno could not read that JPEG camera frame.") from error
    result = detect(rgb)
    if result.get("hand"):
        sx, sy = _preview_smoother.filter(float(result["x"]), float(result["y"]))
        return {**result, "x": min(1.0, max(0.0, sx)), "y": min(1.0, max(0.0, sy))}
    _preview_smoother.reset()
    return result
