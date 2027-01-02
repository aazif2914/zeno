"""Offline checks for build assets and installed/default voice selection."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import prepare_kokoro as assets
from zeno import voice


class KokoroAssets(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.root = Path(folder)
        self.payload = b"trusted-model"
        self.enterContext(patch.object(assets, "ASSETS", {
            "public.onnx": (len(self.payload), sha256(self.payload).hexdigest())
        }))
        self.download = self.enterContext(patch.object(assets, "urlopen"))

    def test_only_verified_assets_and_no_second_download(self):
        (self.root / "my-voice.bin").write_bytes(b"private")
        self.download.return_value = BytesIO(self.payload)
        first = assets.prepare(self.root)
        self.assertEqual(first, [self.root / "public.onnx"])
        self.assertEqual(first, assets.prepare(self.root))
        self.download.assert_called_once()

    def test_mismatch_never_publishes_a_partial_file(self):
        path = self.root / "public.onnx"
        path.write_bytes(b"old")
        for data in [b"x" * len(self.payload), b"", self.payload + b"x"]:
            self.download.return_value = BytesIO(data)
            with self.assertRaises(ValueError):
                assets.prepare(self.root)
            self.assertEqual(path.read_bytes(), b"old")
            self.assertEqual(list(self.root.iterdir()), [path])


class InstalledVoice(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("ROOT", "DATA_DIR", "CONFIG_DIR", "ASSET_ROOT"):
            self.enterContext(patch.object(voice, name, root / name))
        self.enterContext(patch.object(voice, "_has_kokoro", return_value=True))
        self.bundle = voice.ASSET_ROOT / "kokoro_models"
        self.bundle.mkdir(parents=True)
        self.model = self.bundle / "kokoro-v1.0.int8.onnx"
        self.bank = self.bundle / "voices-v1.0.bin"
        self.model.touch()
        self.bank.touch()

    def test_bundled_default_and_studio_switch(self):
        self.assertTrue(voice.kokoro_ready())
        self.assertTrue(voice.kokoro_preferred())
        self.assertFalse(voice.CONFIG_DIR.exists())
        voice.change_voice_settings(voice="bm_george", speed=1.15)
        self.assertTrue(voice.kokoro_preferred())
        self.assertEqual(voice.current_kokoro_voice(), "bm_george")
        self.assertTrue(voice.set_default_profile("zeno"))
        self.assertFalse(voice.kokoro_preferred())
        self.assertEqual(voice.current_kokoro_speed(), 1.15)

    def test_no_mixed_model_pairs_and_existing_download_supported(self):
        self.bank.unlink()
        legacy = voice.DATA_DIR / "kokoro_models"
        legacy.mkdir(parents=True)
        (legacy / self.bank.name).touch()
        self.assertFalse(voice.kokoro_ready())
        (legacy / self.model.name).touch()
        self.assertTrue(voice.kokoro_ready())
        self.assertEqual(voice._kokoro_model_paths()[0].parent, legacy)
        self.assertFalse(voice.kokoro_preferred())

    def test_first_stream_uses_kokoro_without_contacting_studio(self):
        self.enterContext(patch.object(voice, "voice_is_local", return_value=False))
        self.enterContext(patch("zeno.cloud_speech.selected_provider", return_value=""))
        edge = self.enterContext(patch.object(voice, "_edge_stream_emit"))
        synth = self.enterContext(patch.object(voice, "_synth_kokoro", return_value=True))
        self.assertEqual(voice.synthesize_stream("Hello there.", emit=lambda p: p.unlink()), 1)
        synth.assert_called_once()
        edge.assert_not_called()
