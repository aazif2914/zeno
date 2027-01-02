"""Optional, single-frame face matching for a personal greeting only."""
import base64
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from . import config

_MODELS = (
    ("face_detection_yunet/face_detection_yunet_2023mar.onnx", 232589,
     "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    ("face_recognition_sface/face_recognition_sface_2021dec_int8.onnx", 9896933,
     "2b0e941e6f16cc048c20aee0c8e31f569118f65d702914540f7bfdc14048d78a"),
)
_lock = Lock()


def _path(name):
    return config.DATA_DIR / "vision" / Path(name).name


def _valid(item):
    name, size, digest = item
    p = _path(name)
    return p.is_file() and p.stat().st_size == size and sha256(p.read_bytes()).hexdigest() == digest


def install():
    import requests
    with _lock, requests.Session() as client:
        client.trust_env = False
        for item in _MODELS:
            if _valid(item):
                continue
            name, size, digest = item
            url = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/" + name
            with client.get(url, timeout=(6, 40), stream=True, allow_redirects=False) as resp:
                if resp.status_code != 200:
                    raise ValueError("OpenCV model unavailable. Retry the download later.")
                raw = bytearray()
                for block in resp.iter_content(65536):
                    raw.extend(block)
                    if len(raw) > size:
                        raise ValueError("Unexpected model size.")
            if len(raw) != size or sha256(raw).hexdigest() != digest:
                raise ValueError("Model checksum mismatch. Download discarded.")
            path = _path(name)
            path.parent.mkdir(exist_ok=True, parents=True)
            with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                tmp.write(raw)
            Path(tmp.name).replace(path)
    return "Both face models are verified. Enroll once in good light."


def feature(frame):
    try:
        import cv2
        import numpy as np
        if not hasattr(cv2,"FaceDetectorYN") or not hasattr(cv2,"FaceRecognizerSF"):
            raise ImportError
    except (ImportError,OSError):
        raise ValueError("Install opencv-contrib-python in Zeno's Python environment, then restart.") from None
    from PIL import Image
    if not isinstance(frame, str) or not 1 <= len(frame) <= 500000:
        raise ValueError("Capture one small JPEG frame.")
    with Image.open(BytesIO(base64.b64decode(frame, validate=True)), formats=["JPEG"]) as im:
        if max(im.size) > 960 or min(im.size) < 100:
            raise ValueError("Use a camera frame between 100 and 960 pixels.")
        pixels = cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR)
    if not all(map(_valid, _MODELS)):
        raise ValueError("Install the face models first.")
    detector = cv2.FaceDetectorYN.create(str(_path(_MODELS[0][0])), "", im.size, 0.85)
    _, faces = detector.detect(pixels)
    if faces is None or len(faces) != 1 or min(faces[0][2:4]) < 70:
        raise ValueError("Face the camera alone and move a little closer.")
    net = cv2.FaceRecognizerSF.create(str(_path(_MODELS[1][0])), "")
    vector = net.feature(net.alignCrop(pixels, faces[0])).ravel()
    if vector.size != 128 or not np.isfinite(vector).all() or np.linalg.norm(vector) <= 0:
        raise ValueError("I couldn't read a clear face. Try better lighting.")
    return (vector / np.linalg.norm(vector)).astype("<f4")


def greeting(memory, action, frame=""):
    import numpy as np
    from .local_secret import protect, reveal
    with _lock:
        path = memory.db_path.parent / "face-greeting.dat"
        if action == "forget":
            path.unlink(missing_ok=True)
            return "Face template removed."
        if action not in ("enroll", "match"):
            raise ValueError("Unknown face operation.")
        if action == "match" and not path.exists():
            raise ValueError("Enroll your face first.")
        if action == "enroll" and path.exists():
            raise ValueError("Forget the old template before enrolling again.")
        current = feature(frame)
        if action == "enroll":
            data = protect(current.tobytes())
            with path.open("xb") as f:
                f.write(data)
            return "Face enrolled for greetings. The picture was discarded."
        saved = np.frombuffer(reveal(path.read_bytes()), dtype="<f4")
        if saved.shape != current.shape or not np.isfinite(saved).all():
            raise ValueError("Remove the unreadable template and enroll again.")
        if float(saved @ current) < 0.48:
            return "I couldn't confirm a match. Try facing the camera in better light."
        return "Welcome back. Good to see you again."
