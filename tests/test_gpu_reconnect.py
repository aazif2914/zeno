"""Offline regression tests for saved vs active GPU identities and recovery."""
import unittest
from unittest.mock import MagicMock, Mock, patch

import requests

from zeno.providers import direct, router, streaming
from zeno.providers.base import ProviderError


class GPUReconnect(unittest.TestCase):
    slot = "gpu_primary"

    def setUp(self):
        direct.clear_gpu_cache(self.slot)
        self.addCleanup(direct.clear_gpu_cache, self.slot)
        self.ep = {"base_url": "https://example.invalid", "api_key": "fixture-key", "model": "saved"}
        for obj, name, value in ((direct, "gpu_endpoint", self.ep), (direct, "resolve_key", "fixture-key"),
                                 (streaming, "resolve_key", "fixture-key")):
            mock = patch.object(obj, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    @staticmethod
    def reply(code=200, **data):
        response = Mock(status_code=code)
        response.json.return_value = data
        return response

    def server(self, model):
        return [self.reply(mode="llm", model="saved"), self.reply(data=[{"id": model}])]

    def test_manual_refresh_detects_swap_before_expiry(self):
        with patch.object(requests, "get", side_effect=self.server("first")+self.server("second")) as get:
            self.assertEqual(direct.live_gpu(self.slot)["model"], "first")
            self.assertEqual(direct.live_gpu(self.slot)["model"], "first")
            fresh = direct.probe_gpu_endpoint(self.slot, refresh=True)
            self.assertEqual(fresh["model"], "second")
            self.assertEqual(get.call_count, 4)
            self.assertIn("checked_at", fresh)
            self.assertNotIn("fixture-key", repr(fresh))

    def test_network_recovers_and_manual_check_respects_cooldown(self):
        with patch.object(direct.time, "monotonic", return_value=30) as clock, \
                patch.object(requests, "get", side_effect=[requests.ConnectionError("fixture-key")]+self.server("back")) as get:
            failure = direct.probe_gpu_endpoint(self.slot)
            self.assertNotIn("fixture-key", repr(failure))
            self.assertIn("unreachable", failure["error"])
            self.assertIn("retry_after", direct.probe_gpu_endpoint(self.slot, refresh=True))
            self.assertEqual(get.call_count, 1)
            clock.return_value = 91
            self.assertEqual(direct.live_gpu(self.slot)["model"], "back")

    def test_auth_and_empty_model_list_do_not_advertise_saved_model(self):
        with patch.object(requests, "get", side_effect=[
            self.reply(401), self.reply(mode="llm"), self.reply(data=[])
        ]):
            for expected in ("access denied", "no model loaded"):
                status = direct.probe_gpu_endpoint(self.slot, refresh=True)
                self.assertFalse(status["ok"])
                self.assertNotIn("model", status)
                self.assertIn(expected, status["error"])

    def test_failed_reply_and_actual_answer_model_are_distinct(self):
        observed = []
        token = router.route_observer.set(lambda *args: observed.append(args))
        self.addCleanup(router.route_observer.reset, token)
        with patch.object(requests, "get", side_effect=self.server("alias")), \
                patch.object(requests, "post", return_value=self.reply(model="actual", choices=[{"message": {"content": "ready"}}])):
            with self.assertRaises(ProviderError):
                router._try("gpu_worker", Mock(side_effect=ProviderError("timeout", "fixture")))
            router._try(self.slot, lambda: direct._openai_compat(self.slot, "hello", None), "saved")
        self.assertEqual([a[1] for a in observed], ["timeout", "answered"])
        self.assertEqual(observed[-1][-1], "actual")

    def test_stream_reports_served_model(self):
        session = MagicMock()
        response = session.post.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_lines.return_value = [b'data: {"model":"actual-stream","choices":[{"delta":{"content":"hello"}}]}',
                                            b'data: [DONE]']
        with patch.object(requests, "get", side_effect=self.server("alias")), \
                patch.object(streaming, "http_session", return_value=session):
            answer = streaming.call_streaming(self.slot, "hello", "system")
        self.assertEqual(answer["model"], "actual-stream")
        self.assertEqual(answer["content"], "hello")
