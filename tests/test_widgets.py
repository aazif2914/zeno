import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zeno import circuit, widgets


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self, cap=-1):
        return self._buf.read(cap if cap and cap > 0 else 65536)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class WidgetTests(unittest.TestCase):
    def test_stock_parses_csv_quote(self):
        csv_bytes = (b"Symbol,Date,Time,Open,High,Low,Close,Volume\n"
                     b"AAPL.US,2026-12-22,22:00,100,110,99,105.5,12345\n")
        with patch("urllib.request.urlopen", return_value=_FakeResponse(csv_bytes)):
            res = widgets.stock("aapl")
        self.assertTrue(res["ok"])
        self.assertIn("105.5", res["text"])

    def test_crypto_parses_price(self):
        payload = json.dumps({"bitcoin": {"usd": 97000.5, "usd_24h_change": 2.34}}).encode()
        with patch("urllib.request.urlopen", return_value=_FakeResponse(payload)):
            res = widgets.crypto("btc")
        self.assertTrue(res["ok"])
        self.assertIn("97,000", res["text"])
        self.assertIn("+2.3%", res["text"])

    def test_iss_parses_position(self):
        payload = json.dumps({"iss_position": {"latitude": "12.34", "longitude": "-56.78"}}).encode()
        with patch("urllib.request.urlopen", return_value=_FakeResponse(payload)):
            res = widgets.iss()
        self.assertTrue(res["ok"])
        self.assertIn("12.34", res["text"])

    def test_unknown_widget_and_bad_symbol(self):
        self.assertFalse(widgets.widget("lottery")["ok"])
        self.assertFalse(widgets.stock("bad symbol!")["ok"])

    def test_weather_geocode_then_forecast(self):
        geo = json.dumps({"results": [{"latitude": 10.0, "longitude": 76.3,
                                        "name": "Kochi", "country": "India"}]}).encode()
        fc = json.dumps({"current": {"temperature_2m": 29.5, "weather_code": 2,
                                      "wind_speed_10m": 12}}).encode()

        def fake_open(req, timeout=None):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            return _FakeResponse(geo if "geocoding" in url else fc)

        with patch("urllib.request.urlopen", side_effect=fake_open):
            res = widgets.weather("Kochi")
        self.assertTrue(res["ok"])
        self.assertIn("Kochi", res["text"])
        self.assertIn("29.5", res["text"])
        self.assertIn("partly cloudy", res["text"])

    def test_news_parses_rss_items(self):
        rss = (b'<?xml version="1.0"?><rss><channel>'
               b"<item><title>First headline</title></item>"
               b"<item><title>Second headline</title></item>"
               b"</channel></rss>")
        with patch("urllib.request.urlopen", return_value=_FakeResponse(rss)):
            res = widgets.news("AI chips")
        self.assertTrue(res["ok"])
        self.assertIn("First headline", res["text"])
        self.assertIn("Second headline", res["text"])

    def test_study_guard_and_sentinel(self):
        res = widgets.study_guard(["Discord.exe", "Code.exe", "Spotify.exe"])
        self.assertTrue(res["ok"])
        self.assertIn("Discord", res["text"])
        res = widgets.study_guard(["Code.exe"])
        self.assertIn("all clear", res["text"])
        res = widgets.game_sentinel(["steam.exe", "Code.exe"])
        self.assertIn("steam", res["text"].lower())
        res = widgets.game_sentinel(["Code.exe"])
        self.assertIn("no games", res["text"])

    def test_shopping_parse_and_cricket(self):
        html = ('<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fshop.example%2Fitem1">'
                "Headphones Pro</a><a class=\"result__snippet\">Great sound for $49.99 today</a>"
                '<a class="result__a" href="https://example.com/other">Budget Earbuds</a>'
                '<a class="result__snippet">Cheap and cheerful</a>')
        items = widgets._parse_shopping_html(html)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["price"], "$49.99")
        self.assertEqual(items[0]["url"], "https://shop.example/item1")

        rss = (b'<?xml version="1.0"?><rss><channel>'
               b"<item><title>India wins thriller</title></item></channel></rss>")
        with patch("urllib.request.urlopen", return_value=_FakeResponse(rss)):
            res = widgets.cricket()
        self.assertTrue(res["ok"])
        self.assertIn("India wins", res["text"])

    def test_study_session_lifecycle(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "study.json"
            started = widgets.start_study_session(25, state_path=state)
            self.assertTrue(started["ok"])
            status = widgets.study_status(state_path=state,
                                          process_names=["Discord.exe", "Code.exe"])
            self.assertTrue(status["data"]["active"])
            self.assertIn("Discord", status["text"])
            stopped = widgets.stop_study_session(state_path=state)
            self.assertTrue(stopped["ok"])
            status = widgets.study_status(state_path=state, process_names=[])
            self.assertFalse(status["data"]["active"])

    def test_network_failure_is_graceful(self):
        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            res = widgets.stock("AAPL")
        self.assertFalse(res["ok"])
        self.assertIn("failed", res["detail"].lower())


class CircuitHudTests(unittest.TestCase):
    def test_diagram_is_animated_with_warning_callout(self):
        res = circuit.advise("DHT11 to Arduino Uno")
        self.assertTrue(res["ok"])
        svg = res["diagram_svg"]
        self.assertIn("animateMotion", svg)          # flowing pulses
        self.assertIn("5V", svg)                     # voltage callout present
        self.assertIn(">1</text>", svg)              # numbered pin bubbles


if __name__ == "__main__":
    unittest.main()
