"""Offline Windows speech rehearsal. Temporary WAVs, no playback or personal accounts."""
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
import wave

os.environ["HF_HUB_OFFLINE"] = "1"

from tests.test_personal_assistant import PersonalAssistant
from zeno import business_brief, ears, extensions, shared_notes, voice


def main():
    fixture = PersonalAssistant("test_interactive")
    fixture.setUp()
    try:
        with TemporaryDirectory() as folder:
            wav = Path(folder) / "sample.wav"
            memory = fixture.m
            extensions.toggle(memory, "sync", True)
            shared_notes.connect(memory, folder, "test-only-passphrase")
            shared_notes.handle(memory, "share note Project Atlas on Monday")
            business_brief.operate(memory, dict(action="brief-save", at="08:00",
                                               sources=["woocommerce.processing"]))
            assert business_brief.run(memory, manual=True) == "done"
            cases = [
                ("Show my business brief", "brief.read", "Processing orders"),
                ("What do you remember about Atlas across devices", "memory.shared", "Monday"),
            ]
            for text, operation, evidence in cases:
                assert voice._synth_sapi(text + ".", {}, wav)
                heard = ears.transcribe_file(str(wav), allow_online=False)
                assert heard.get("ok")
                print("Local transcript", heard["text"], flush=True)
                turn = fixture.ask(heard["text"], channel="voice")
                assert turn["trace"]["operation"] == operation and turn["status"] == "done"
                assert evidence in turn["reply"]
                print("Verified", operation, flush=True)
            fixture.case.fixture.model.assert_not_called()
            assert not memory.recent_turns()
            text = ("I checked the dispatch paperwork for the orders you mentioned, "
                    "and the remaining items are still waiting for a shipping label before tomorrow morning.")
            first = ears._spoken_sentences(text)[0]
            timings = {text: [], first: []}
            for i in range(6):
                for part in ([text, first] if i % 2 else [first, text]):
                    start = perf_counter()
                    assert voice._synth_sapi(part, {}, wav)
                    timings[part].append((perf_counter() - start) * 1000)
                    with wave.open(str(wav)) as audio:
                        assert audio.getnframes() > 0
            for part in [text, first]:
                print(f"Warm SAPI synthesis median for {len(part)} characters {median(timings[part]):.1f} ms")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
