"""Build a small acoustic template model using installed Kokoro voices only."""
import argparse
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zeno import voice, keyword

POSITIVES = ("Hey Zeno.", "Hey Zee No!")
NEGATIVES = ("Hey zero.", "Hey Siri.", "Hey Nina.", "Hello.", "Hey, you know.",
             "Please stop.", "Check my inbox.", "Thank you.", "Hey there!", "No.")


def samples(engine, names, rates, cache):
    for name in names:
        lang = voice.KOKORO_VOICES[name]["lang"]
        for phrase in POSITIVES + NEGATIVES:
            path = cache / f"{name}-{(POSITIVES + NEGATIVES).index(phrase)}.npz" if cache else None
            if path and path.exists():
                with np.load(path, allow_pickle=False) as saved:
                    data, sr = saved["data"], int(saved["sr"])
            else:
                data, sr = engine.create(phrase, voice=name, lang=lang, speed=1.0)
                if path:
                    np.savez(path, data=data, sr=sr)
            for rate in rates:
                x = np.arange(0, len(data), sr * rate / 16000)
                audio = np.interp(x, np.arange(len(data)), data)
                pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
                yield name, phrase, rate, keyword.features(pcm)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", action="store_true")
    parser.add_argument("--cache", type=Path, help="Optional scratch folder for synthetic audio only")
    args = parser.parse_args()
    if args.cache:
        args.cache.mkdir(exist_ok=True)
    model = voice._get_kokoro()
    if model is None:
        raise SystemExit("Install the offline Kokoro assets first.")
    if args.train:
        groups = {True: [], False: []}
        for name, phrase, rate, x in samples(model, ("am_michael","bf_emma","am_adam","af_heart","bm_george"), (0.88,1.0,1.12), args.cache):
            if x is not None:
                groups[phrase in POSITIVES].append(x)
        pos, neg = np.stack(groups[True]), np.stack(groups[False])
    else:
        pos, neg = keyword._load()
    counts = [0,0,0,0]
    for name, phrase, rate, x in samples(model, ("bm_lewis","bf_isabella","am_onyx"), (0.90,1.10), args.cache):
        expected = phrase in POSITIVES
        ok = keyword.classify(x, pos, neg)
        counts[2 * int(expected) + int(ok)] += 1
        if ok != expected:
            print(name, phrase, rate, "miss" if x is None else (round(float(max(pos@x)),3), round(float(max(neg@x)),3)))
    tn, fp, fn, tp = counts
    print(f"Held-out synthetic wake {tp}/{tp+fn}, false triggers {fp}/{tn+fp}.")
    if args.train and not fp and tp >= 8:
        np.savez_compressed(keyword.MODEL, positive=pos, negative=neg)
        print("Saved", len(pos), "wake and", len(neg), "negative templates")
    if fp or tp < 8:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
