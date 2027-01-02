"""Stage the two pinned public Kokoro files for Windows builds, never at runtime."""
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from urllib.request import urlopen

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
ASSETS = {
    "kokoro-v1.0.int8.onnx": (92361271, "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb"),
    "voices-v1.0.bin": (28214398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}


def verified(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest


def download(path, size, digest):
    with NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temp = Path(output.name)
    try:
        with urlopen(BASE + path.name, timeout=90) as response, temp.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                if output.tell() + len(chunk) > size:
                    raise ValueError(f"Oversized Kokoro asset: {path.name}")
                output.write(chunk)
        if not verified(temp, size, digest):
            raise ValueError(f"Kokoro checksum mismatch: {path.name}")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def prepare(cache):
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    for name, (size, digest) in ASSETS.items():
        path = cache / name
        if not verified(path, size, digest):
            for attempt in range(3):
                try:
                    download(path, size, digest)
                    break
                except OSError:
                    if attempt == 2:
                        raise
                    time.sleep(2 ** attempt)
    return [cache / name for name in ASSETS]


if __name__ == "__main__":
    for asset in prepare(Path(__file__).resolve().parents[1] / "build/kokoro"):
        print("Verified", asset.name)
