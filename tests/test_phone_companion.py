import base64
import json
import tempfile
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from zeno.phone_companion import PhoneCompanion


class PhoneCompanionTests(unittest.TestCase):
    def test_saved_pairing_survives_listener_recreation_and_forgetting(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch("zeno.phone_companion.lan_addresses", return_value=["127.0.0.1"]):
            path = Path(directory) / "pairings.json"
            first = PhoneCompanion(path)
            try:
                code = urlsplit(first.start()["url"]).fragment.split("=")[1]
                token = first.pair(code, "Test phone")
                self.assertNotIn(token, path.read_text())
            finally:
                first.stop()
            restarted = PhoneCompanion(path)
            try:
                self.assertFalse(restarted.status()["active"])
                self.assertTrue(restarted.start(reconnect=True)["active"])
                conn = HTTPConnection("127.0.0.1", 8766, timeout=3)
                self.addCleanup(conn.close)
                conn.request("POST", "/status", "{}", {"Origin": "http://127.0.0.1:8766",
                             "Content-Type": "application/json", "Authorization": f"Bearer {token}"})
                response = conn.getresponse()
                self.assertEqual((response.status, json.loads(response.read())["name"]), (200, "Test phone"))
                restarted.forget(restarted.status()["devices"][0]["id"])
            finally:
                restarted.stop()
            self.assertEqual(PhoneCompanion(path).status()["devices"], [])

    def test_qr_pairing_chat_and_revocation(self):
        phone = PhoneCompanion()
        self.addCleanup(phone.stop)
        with patch("zeno.phone_companion.lan_addresses", return_value=["127.0.0.1"]):
            result = phone.start()
        url = urlsplit(result["url"])
        self.assertTrue(base64.b64decode(result["qr"]).startswith(b"\x89PNG"))
        code = url.fragment.split("=")[1]
        origin = f"{url.scheme}://{url.netloc}"

        def post(path, data, token="", source=origin):
            conn = HTTPConnection(url.hostname, url.port, timeout=3)
            try:
                conn.request("POST", path, json.dumps(data), {
                    "Content-Type": "application/json", "Origin": source,
                    "Authorization": f"Bearer {token}",
                })
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        self.assertEqual(post("/pair", {"code": code}, source="http://other.test")[0], 403)
        self.assertEqual(post("/chat", {"message": "Hello"})[0], 401)
        status, pair = post("/pair", {"code": code, "name": "Test phone"})
        self.assertEqual(status, 200)
        token = pair["token"]
        self.assertEqual(post("/pair", {"code": code})[0], 401)
        self.assertEqual(post("/status", {}, token)[1]["name"], "Test phone")
        self.assertEqual(post("/api/approve", {"id": 1}, token)[0], 404)
        with patch("zeno.providers.router.call_brain", return_value={"content": "Paris"}) as model:
            self.assertEqual(post("/chat", {"message": "Capital of France?"}, token)[1]["reply"], "Paris")
            model.assert_called_once_with("Capital of France?", purpose="chat", text_only=True)
        self.assertEqual(post("/disconnect", {}, token)[0], 200)
        self.assertEqual(post("/status", {}, token)[0], 401)
        with patch("zeno.phone_companion.lan_addresses", return_value=["127.0.0.1"]):
            expired = urlsplit(phone.start()["url"]).fragment.split("=")[1]
        phone.expires = time.monotonic() - 1
        self.assertEqual(post("/pair", {"code": expired})[0], 401)
