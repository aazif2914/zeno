"""Small offline acoustic classifier for an isolated 'Hey Zeno' at 16 kHz.

Only a short high-confidence standalone greeting can open the wake window.
A command, including a command following the greeting, still needs ASR.
"""
from functools import lru_cache
from .config import ASSET_ROOT

MODEL = ASSET_ROOT / "assets" / "hey_zeno.npz"


@lru_cache(maxsize=1)
def _bank():
    import numpy as np
    freqs = np.fft.rfftfreq(512, 1 / 16000)
    cuts = np.geomspace(780, 8000, 26) - 700
    lo, mid, hi = (a[:, None] for a in (cuts[:-2], cuts[1:-1], cuts[2:]))
    return np.maximum(0, np.minimum((freqs - lo) / (mid - lo), (hi - freqs) / (hi - mid))).T


def features(pcm):
    import numpy as np
    if not 8000 <= len(pcm) <= 80000 or len(pcm) % 2:
        return None
    audio = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
    frames = np.lib.stride_tricks.sliding_window_view(audio, 400)[::160]
    level = np.sqrt(np.mean(frames ** 2, axis=1))
    floor = max(0.0002, float(level.max()) * 0.055)
    active = np.flatnonzero(level > floor)
    if not len(active) or active[0] > 80 or not 30 <= active[-1] - active[0] <= 145:
        return None
    frames = frames[active[0]:active[-1] + 1]
    power = abs(np.fft.rfft(frames * np.hanning(400), n=512)) ** 2
    mel = power @ _bank()
    log = np.log(np.maximum(mel, mel.max() * 1e-5))
    log -= log.mean(axis=0)
    # Keep spectral transitions but suppress energy differences across devices.
    log -= 0.7 * log.mean(axis=1, keepdims=True)
    bins = np.array_split(log, 28)
    vector = np.stack([b.mean(axis=0) for b in bins]).reshape(-1)
    return (vector / max(1e-6, np.linalg.norm(vector))).astype(np.float32)


@lru_cache(maxsize=1)
def _load():
    import numpy as np
    with np.load(MODEL, allow_pickle=False) as model:
        return model["positive"], model["negative"]


def classify(x, positive, negative):
    import numpy as np
    if x is None:
        return False
    # Align small timing differences between words with banded dynamic
    # time warping. Penalize stretching so a shared "Hey" isn't enough.
    templates = np.concatenate((positive, negative)).reshape(-1, 28, 24)
    sample = x.reshape(28, 24)
    scores = np.full((len(templates), 29, 29), -np.inf, dtype=np.float32)
    scores[:, 0, 0] = 0
    for i in range(1, 29):
        for j in range(max(1, i - 4), min(29, i + 5)):
            delta = templates[:, i - 1] - sample[j - 1]
            cost = (delta * delta).sum(axis=1) * 0.5
            stretched = np.maximum(scores[:, i - 1, j], scores[:, i, j - 1]) - 0.005
            scores[:, i, j] = np.maximum(scores[:, i - 1, j - 1], stretched) - cost
    end = 1 + scores[:, -1, -1]
    score = float(end[:len(positive)].max())
    return score >= 0.70 and score - float(end[len(positive):].max()) >= 0.02


def detected(pcm):
    if not MODEL.is_file():
        return False
    try:
        return classify(features(pcm), *_load())
    except (ImportError, OSError, KeyError, ValueError, EOFError):
        return False
