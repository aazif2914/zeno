"""Upgrades: live market data, broker, price extraction, CRM/ads, deploy,
wake service, autonomy policy, background objective jobs."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, mock_open, patch

from zeno import broker, devtools, market
from zeno.commerce2 import ad_insights, lead_add, lead_list, lead_set_stage
from zeno.config import get_autonomy, set_autonomy
from zeno.ecommerce import _extract_price
from zeno.memory import Memory
from zeno.orchestrator import start_objective


class MarketTests(unittest.TestCase):
    def test_crypto_quote_binance(self):
        resp = Mock(status_code=200)
        resp.json.return_value = {"price": "67000.50"}
        resp.raise_for_status.return_value = None
        with patch("zeno.market.requests.get", return_value=resp) as get:
            r = market.fetch_quote("BTC")
        self.assertTrue(r["ok"])
        self.assertEqual(r["price"], 67000.50)
        self.assertIn("BTCUSDT", get.call_args.kwargs["params"]["symbol"])

    def test_stock_quote_stooq(self):
        resp = Mock(status_code=200)
        resp.text = "Symbol,Date,Close\nAAPL,2026-12-12,250.5\n"
        resp.raise_for_status.return_value = None
        with patch("zeno.market.requests.get", return_value=resp):
            r = market.fetch_quote("AAPL")
        self.assertEqual((r["ok"], r["price"], r["source"]), (True, 250.5, "stooq"))

    def test_backtest_uptrend(self):
        closes = [100.0 + i for i in range(60)]
        with patch("zeno.market.fetch_history", return_value={"ok": True, "symbol": "TEST", "closes": closes, "source": "fake"}):
            r = market.backtest("TEST", 5, 15)
        self.assertTrue(r["ok"])
        self.assertGreater(r["final_equity"], 10000.0)


class BrokerTests(unittest.TestCase):
    def test_unconfigured_broker_refuses(self):
        with patch("zeno.broker._cfg", return_value={"key": "", "secret": "", "paper": True}):
            r = broker.place_order("AAPL", 1, "buy")
        self.assertFalse(r["ok"])
        self.assertIn("not configured", r["detail"])

    def test_paper_broker_order_posts_to_alpaca(self):
        resp = Mock(status_code=201)
        resp.json.return_value = {"id": "ord1", "status": "accepted", "symbol": "AAPL", "side": "buy", "qty": "1"}
        with patch("zeno.broker._cfg", return_value={"key": "k", "secret": "s", "paper": True}), \
             patch("zeno.broker.requests.post", return_value=resp) as post:
            r = broker.place_order("AAPL", 1, "buy")
        self.assertTrue(r["ok"])
        self.assertEqual(r["environment"], "paper")
        self.assertIn("paper-api.alpaca.markets", post.call_args.args[0])
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_legacy_live_account_cannot_read_or_place_orders(self):
        with patch("zeno.broker._cfg", return_value={"key": "k", "secret": "s", "paper": False}), \
             patch("zeno.broker.requests.get") as get, patch("zeno.broker.requests.post") as post:
            self.assertTrue(broker.broker_status()["blocked"])
            self.assertFalse(broker.test_broker_connection()["ok"])
            self.assertFalse(broker.place_order("AAPL", 1, "buy")["ok"])
        get.assert_not_called()
        post.assert_not_called()


class PriceExtractionTests(unittest.TestCase):
    def test_meta_and_microdata_and_currency(self):
        self.assertEqual(_extract_price('<meta property="product:price:amount" content="42.50">'), 42.50)
        self.assertEqual(_extract_price('<span itemprop="price" content="99.00">'), 99.00)
        self.assertEqual(_extract_price('<div>Price: ₹1,299.00</div>'), 1299.00)
        self.assertIsNone(_extract_price("<p>no prices here</p>"))


class CrmAdsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.memory = Memory(Path(self.temp.name) / "crm.db")

    def tearDown(self):
        self.memory.close()
        self.temp.cleanup()

    def test_lead_pipeline(self):
        r = lead_add(self.memory, "Acme", "a@x.test", "new")
        self.assertTrue(r["ok"])
        self.assertEqual(lead_list(self.memory)[0]["name"], "Acme")
        r2 = lead_set_stage(self.memory, "Acme", "contacted")
        self.assertTrue(r2["ok"])
        self.assertIn("stage contacted", lead_list(self.memory)[0]["detail"])

    def test_ad_insights_unconfigured_is_honest(self):
        with patch("zeno.config.resolve_key", return_value=""), \
             patch("zeno.commerce2.load_settings", return_value={"ads": {}}):
            r = ad_insights()
        self.assertFalse(r["ok"])
        self.assertIn("not connected", r["detail"])


class DevtoolsUpgradeTests(unittest.TestCase):
    def test_code_summary_languages_and_symbols(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            p = Path(td)
            (p / "app.py").write_text("def hello():\n    return 1\n# TODO fix\n", encoding="utf-8")
            r = devtools.code_summarize(str(p))
        self.assertEqual(r["languages"].get(".py"), 1)
        self.assertTrue(any("def hello" in s for s in r["symbols"]))

    def test_deploy_staging_pushes_branch(self):
        done = Mock(returncode=0, stdout="", stderr="pushed")
        with patch.object(devtools, "_is_git_dir", return_value=True), \
             patch("zeno.devtools.subprocess.run", return_value=done) as run:
            r = devtools.deploy_staging(".", "staging")
        self.assertTrue(r["ok"])
        self.assertIn("HEAD:staging", " ".join(run.call_args.args[0]))


class WakeServiceTests(unittest.TestCase):
    def test_wake_loop_hands_phrase_to_brain(self):
        from zeno import ears

        ears.stop_wake_service()
        brain = Mock()
        brain.handle.return_value = "done"
        calls = {"n": 0}

        def fake_listen(*args):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"ok": True, "text": "hey zeno briefing", "engine": "fake"}
            ears._wake_service["stop"].set()
            return {"ok": False, "text": "", "engine": "fake"}

        with patch("zeno.ears._capture_turn", side_effect=fake_listen), \
             patch("zeno.ears.mic_enabled", return_value=True), \
             patch("zeno.ears._streaming_available", return_value=False), \
             patch("zeno.ears.sys.platform", "win32"):
            r = ears.start_wake_service(brain)
            self.assertTrue(r["ok"])
            thread = ears._wake_service["thread"]
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        brain.handle.assert_called_once_with("briefing")
        self.assertFalse(ears.wake_service_status()["active"])


class AutonomyAndJobTests(unittest.TestCase):
    def test_set_autonomy_roundtrip(self):
        import zeno.config as cfg

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with patch.object(cfg, "CONFIG_DIR", Path(td)):
                pol = set_autonomy("publish", "approval")
                self.assertEqual(pol["publish"], "approval")
                self.assertEqual(get_autonomy()["trade"], "approval")

    def test_background_objective_completes_with_tasks(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            memory = Memory(Path(td) / "job.db")
            brain = Mock(memory=memory)
            brain.handle.return_value = "ok"
            oid = start_objective(brain, "check the store status today")
            obj = None
            for _ in range(50):
                obj = memory.get_objective(oid)
                if obj and obj["status"] == "done":
                    break
                time.sleep(0.1)
            self.assertEqual(obj["status"], "done")
            self.assertTrue(obj["tasks"])
            self.assertTrue(any(t["agent_id"] == "operator" for t in obj["tasks"]))
            memory.close()


if __name__ == "__main__":
    unittest.main()
