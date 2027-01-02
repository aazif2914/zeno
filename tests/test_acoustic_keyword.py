import threading
import unittest
from unittest.mock import patch
from zeno import ears, keyword, speaker


class KeywordTests(unittest.TestCase):
    def test_model_and_silence(self):
        self.assertTrue(keyword.MODEL.is_file())
        self.assertFalse(keyword.detected(bytes(32000)))
        self.assertFalse(keyword.detected(bytes(95000)))
        positive, negative = keyword._load()
        self.assertTrue(keyword.classify(positive[0], positive, negative))
        self.assertFalse(keyword.classify(negative[0], positive, negative))

    def test_only_open_window_after_checks(self):
        stop = threading.Event()
        with patch.dict(ears._stream_state, mode="companion", awake_until=0), \
                patch.object(keyword, "detected", return_value=True), \
                patch.object(ears, "capture_is_current", return_value=True) as current, \
                patch.object(speaker, "matches", return_value=False) as speaker_check, \
                patch.object(speaker, "match_outcome", return_value="mismatch"), \
                patch.object(ears, "_handle_utterance") as handle:
            ears._transcribe_segment(None, bytes(24000), 1, 2, stop)
            handle.assert_not_called()
            speaker_check.return_value = True
            ears._transcribe_segment(None, bytes(24000), 1, 2, stop)
            handle.assert_called_once_with(None, "Hey Zeno", 1)
            handle.reset_mock()
            current.side_effect = [True, False]
            ears._transcribe_segment(None, bytes(24000), 1, 2, stop)
            handle.assert_not_called()
