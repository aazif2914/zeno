"""Feed generated speech through local capture and wake handling, without a microphone."""
import argparse
from contextlib import ExitStack, nullcontext
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["HF_HUB_OFFLINE"] = "1"

import numpy as np

from zeno import config, ears, voice
from zeno.brain import Brain
from zeno.memory import Memory
from zeno.providers import ollama, router


def sample_blocks(path, peak_rms=None):
    with wave.open(str(path), "rb") as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
        rate = wav.getframerate()
    positions = np.arange(round(len(samples) * ears._STREAM_RATE / rate)) * rate / ears._STREAM_RATE
    pcm = np.interp(positions, np.arange(len(samples)), samples).astype("<i2")
    block = ears._STREAM_BLOCK
    pcm = np.pad(pcm, (4 * block, 24 * block + (-len(pcm) % block)))
    blocks = pcm.reshape(-1, block, 1)
    if peak_rms is not None:
        peak = np.sqrt(np.mean(blocks.astype(np.float32) ** 2, axis=1)).max() / 32768
        if peak:
            blocks = np.clip(blocks.astype(np.float32) * (peak_rms / peak), -32768, 32767).astype("<i2")
    return blocks


def check(turns, peak_rms=None):
    status = ollama.status()
    assets = voice._kokoro_model_paths()
    if not (assets and status["installed"]):
        raise SystemExit(f"Install the Zeno Kokoro voice assets and run Ollama with {ollama.MODEL}.")
    asr = config.companion_settings()["asr_model"]
    ears._whisper_model(asr, local_only=True)
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder, ExitStack() as changes:
        root = Path(folder)
        for module in (config, voice):
            changes.enter_context(patch.object(module, "CONFIG_DIR", root / "config"))
        for module in (config, ears, voice):
            changes.enter_context(patch.object(module, "DATA_DIR", root / "data"))
        changes.enter_context(patch.object(voice, "_kokoro_model_paths", return_value=assets))
        changes.enter_context(patch.object(ears, "_asr_engine", return_value=f"faster-whisper-{asr}"))
        for route in ("call_direct", "call_service", "call_local"):
            changes.enter_context(patch.object(router, route, side_effect=AssertionError(f"Unexpected route: {route}")))
        config.set_companion(mic_enabled=True, voice_replies=True, always_listening=False, asr_model=asr)
        config.set_interaction({"local_only": True, "early_speech": True})
        voice.change_voice_settings(voice="am_michael", private=True)

        question = root / "input.wav"
        if not voice.synthesize("Hey Zeno, why does the moon shine?", out_wav=question)["ok"]:
            raise SystemExit("Failed to render the local speech sample.")
        blocks = sample_blocks(question, peak_rms)
        memory = Memory(root / "zeno.db")
        changes.callback(memory.close)
        brain = Brain(memory)
        changes.callback(brain.second_brain.close)
        brain.voice_on = True
        first_audio = []

        def timed_audio(path):
            with wave.open(str(path), "rb") as rendered:
                if rendered.getnframes():
                    first_audio.append(time.monotonic())
            return bool(first_audio)

        def feed_stream(callback, **options):
            for block in blocks:
                callback(block, len(block), None, None)
            return nullcontext()

        def capture():
            stream_options = ({"samplerate": ears._STREAM_RATE}, np.ndarray.tobytes)
            with patch("sounddevice.InputStream", side_effect=feed_stream), \
                 patch.object(ears, "_stream_input", return_value=stream_options):
                return ears._listen_mic_whisper(3, sample_only=True).get("pcm")

        pcm = capture()
        if not pcm:
            raise SystemExit("The wake fixture reached capture but no speech segment passed VAD.")
        changes.enter_context(patch.object(voice, "play_wav", side_effect=timed_audio))
        for run in range(1, turns + 1):
            ears._close_awake_window()
            first_audio.clear()
            started = time.monotonic()
            ears._transcribe_segment(brain, pcm, time.time(), ears._mic_epoch, Event())
            recent = memory.recent_turns(limit=1)
            routes = memory.route_experience()
            result = {
                "run": run, "recognizer": asr, "input_peak_rms": peak_rms,
                "route": routes[0]["route"] if routes else None,
                "outcome": routes[0]["outcome"] if routes else None,
                "heard": recent[0]["text"] if recent else None,
                "reply": recent[0]["reply"] if recent else None,
                "capture_to_audio_s": round(first_audio[0] - started, 2) if first_audio else None,
            }
            print(json.dumps(result), flush=True)
            reply = (result["reply"] or "").casefold()
            heard = (result["heard"] or "").casefold().rstrip("?.!")
            if (result["route"] != "ollama-local" or result["outcome"] != "answered" or not first_audio
                    or heard != "why does the moon shine" or not all(word in reply for word in ("reflect", "sunlight"))
                    or "from earth" in reply):
                return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", type=int, default=2, choices=range(1, 6))
    parser.add_argument("--peak-rms", type=float, help="Scale the sample to this fraction of full-scale RMS.")
    args = parser.parse_args()
    if args.peak_rms is not None and not 0 < args.peak_rms <= 1:
        parser.error("--peak-rms must be greater than zero and no more than one.")
    sys.exit(check(args.turns, args.peak_rms))
