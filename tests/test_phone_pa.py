import base64
import hashlib
import hmac
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from zeno import phone_pa
from zeno.brain import Brain
from zeno.dashboard import serve_async
from zeno.memory import Memory
from zeno.phone_approval import CALLBACK_PATH


class TestPhonePA(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_settings_and_mandatory_disclosure(self):
        saved = phone_pa.save_settings(
            {"mode": "always", "owner_name": "Aazif", "working_hours": "09:00-18:00", "disclosure_always": False},
            data_dir=self.dir,
        )
        self.assertEqual(saved["mode"], "always")
        self.assertTrue(saved["disclosure_always"])
        line = phone_pa.greeting_line(saved)
        self.assertIn("AI assistant", line)
        self.assertIn("Aazif", line)

    def test_multi_turn_call_and_summary(self):
        phone_pa.save_settings({"mode": "always", "owner_name": "Aazif"}, data_dir=self.dir)
        r1 = phone_pa.handle_call_turn(
            "call-1",
            "Hi, my website checkout is broken and urgent, please call me back. Email is sarah@acme.com",
            caller="Sarah",
            data_dir=self.dir,
        )
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["urgency"], "high")
        self.assertIn("AI assistant", r1["reply"])
        self.assertFalse(r1["end_call"])

        r2 = phone_pa.handle_call_turn("call-1", "Thanks, bye!", data_dir=self.dir)
        self.assertTrue(r2["end_call"])
        self.assertTrue(r2["summary"]["ok"])
        self.assertIn("sarah@acme.com", r2["summary"]["call"]["summary"])

        ov = phone_pa.overview(data_dir=self.dir)
        self.assertEqual(len(ov["calls"]), 1)
        self.assertEqual(ov["active_count"], 0)

    def test_price_commitment_refused(self):
        phone_pa.save_settings({"mode": "always", "owner_name": "Aazif"}, data_dir=self.dir)

        def bad_llm(_prompt, _sys):
            return "Sure, I can guarantee a discount of $500 right now!"

        r = phone_pa.handle_call_turn(
            "call-2",
            "Can you give me a discount as a customer?",
            caller="Lead",
            llm_fn=bad_llm,
            data_dir=self.dir,
        )
        self.assertNotIn("$500", r["reply"])
        self.assertIn("owner", r["reply"].lower())

    def test_spam_ends_call_cleanly(self):
        r = phone_pa.handle_call_turn(
            "call-spam",
            "Congratulations you won a free crypto giveaway click here",
            caller="Spammer",
            data_dir=self.dir,
        )
        self.assertTrue(r["ok"])
        self.assertIn("not", r["reply"].lower())

    def test_twilio_hmac_signature_verification(self):
        url = "https://example.com/twilio"
        params = {"CallSid": "CA123", "From": "+15551234567"}
        token = "secret-token"
        payload = url + "CallSidCA123From+15551234567"
        sig = base64.b64encode(hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()).decode()
        self.assertTrue(phone_pa.verify_twilio_signature(url, params, sig, auth_token=token))
        self.assertFalse(phone_pa.verify_twilio_signature(url, params, "bad-sig", auth_token=token))
        self.assertFalse(phone_pa.verify_twilio_signature(url, params, sig, auth_token=""))

    def test_bridge_token_fail_closed(self):
        self.assertFalse(phone_pa.verify_bridge_token("Bearer anything", expected_token=""))
        self.assertFalse(phone_pa.verify_bridge_token("Bearer wrong", expected_token="top-secret"))
        self.assertTrue(phone_pa.verify_bridge_token("Bearer top-secret", expected_token="top-secret"))

    def test_twiml_escapes_xml(self):
        xml = phone_pa.build_twiml_gather('Hi & <welcome> "friend"', "https://x.com/turn?a=1&b=2")
        self.assertIn("&amp;", xml)
        self.assertIn("&lt;welcome&gt;", xml)
        self.assertNotIn("<welcome>", xml)

    def test_owner_notification_and_legacy_keypad(self):
        phone_pa.save_settings(
            {"mode": "always", "owner_name": "Aazif", "owner_phone": "+15559876543", "escalate_on_approval": True},
            data_dir=self.dir,
        )
        # Missing phone -> clean refusal
        r_no = phone_pa.call_owner_for_approval(99, "Pay vendor", owner_phone="", data_dir=self.dir)
        # Since saved owner_phone exists, test explicit mocked dial_fn
        called = {}
        def fake_dial(phone, script):
            called["phone"] = phone
            called["script"] = script
            return {"ok": True, "mode": "twilio", "sid": "CA-OWNER-1"}
        r_ok = phone_pa.call_owner_for_approval(42, "Send refund email", dial_fn=fake_dial, data_dir=self.dir)
        self.assertTrue(r_ok["ok"])
        self.assertEqual(called["phone"], "+15559876543")
        self.assertIn("approval number 42", called["script"])
        self.assertIn("Open Zeno to review and decide", called["script"])
        for digit in ("1", "2", "9"):
            self.assertEqual(phone_pa.resolve_owner_approval_digit(digit)["decision"], "pending")
        tw = phone_pa.build_twiml_approval_prompt(42, "A & B <test>", "https://x.com/digit?a=1&b=2", owner_name="Aazif")
        self.assertNotIn("<Gather", tw)
        self.assertIn("&amp;", tw)
        self.assertNotIn("<test>", tw)


class TestPhoneApprovalWebhook(unittest.TestCase):
    owner = "+15559876543"
    account = "AC" + "b" * 32
    sid = "CA" + "a" * 32
    secret = "local-twilio-test-only"
    public = "https://phone.example.invalid" + CALLBACK_PATH

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.memory = Memory(Path(tmp.name) / "test.db")
        self.addCleanup(self.memory.close)
        self.brain = Brain(self.memory)
        server = serve_async(self.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"
        with urlopen(self.base + "/", timeout=5) as page:
            self.token = re.search(r'name="zeno-token" content="([^"]+)"', page.read().decode()).group(1)
        env = patch.dict(os.environ, {
            "ZENO_PHONE_APPROVAL_URL": self.public,
            "TWILIO_ACCOUNT_SID": self.account,
            "TWILIO_AUTH_TOKEN": self.secret,
            "TWILIO_FROM_NUMBER": "+15550001000",
        })
        env.start()
        self.addCleanup(env.stop)
        settings = patch("zeno.phone_pa.get_settings", return_value={"owner_phone": self.owner})
        settings.start()
        self.addCleanup(settings.stop)
        self.rest = Mock(status_code=201, content=b"{}", json=lambda: {"sid": self.sid})
        dial = patch("requests.post", return_value=self.rest)
        self.dial = dial.start()
        self.addCleanup(dial.stop)

    def post(self, path, data, headers):
        request = Request(self.base + path, data=data, headers=headers)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.read().decode()

    def pending(self, command="briefing"):
        return self.memory.request_action("automation_rule", f"Schedule {command}", json.dumps({
            "when": "monday", "time": "09:00", "command": command,
        }))[1]

    def activity(self):
        request = Request(self.base + "/api/phone-pa/approval-activity",
                          headers={"X-Zeno-Token": self.token})
        with urlopen(request, timeout=5) as response:
            return json.load(response)["calls"]

    def wait_for_action(self, approval_id, status):
        limit = time.monotonic() + 4
        while self.memory.get_approval(approval_id)["status"] != status and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertEqual(self.memory.get_approval(approval_id)["status"], status)

    def call(self, approval_id):
        status, body = self.post("/api/phone-pa",
                                 json.dumps({"action": "call_approval", "approval_id": approval_id}).encode(),
                                 {"Content-Type": "application/json", "X-Zeno-Token": self.token})
        self.assertEqual(status, 200, body)
        sent = self.dial.call_args.kwargs["data"]
        self.assertEqual(sent["To"], self.owner)
        gather = ElementTree.fromstring(sent["Twiml"]).find("Gather")
        self.assertEqual(gather.get("input"), "dtmf")
        self.assertIn("Press 1", gather.findtext("Say"))
        return gather.get("action")

    def digit(self, url, digit, *, sid=None, number=None, signed=True):
        form = {"Digits": digit, "CallSid": sid or self.sid, "To": number or self.owner, "AccountSid": self.account}
        payload = url + "".join(f"{key}{form[key]}" for key in sorted(form))
        signature = base64.b64encode(hmac.new(self.secret.encode(), payload.encode(), hashlib.sha1).digest()).decode()
        return self.post(f"{CALLBACK_PATH}?{urlsplit(url).query}", urlencode(form).encode(),
                         {"Content-Type": "application/x-www-form-urlencoded",
                          "X-Twilio-Signature": signature if signed else "invalid"})

    def test_pressing_one_executes_exact_pending_request_once(self):
        first = self.pending()
        other = self.pending("dailybriefing")
        url = self.call(first)
        queued, = self.activity()
        self.assertEqual(queued["call_status"], "queued")
        self.assertIsNone(queued["received_at"])
        self.assertIsNone(queued["action_status"])
        self.assertNotIn(self.sid, json.dumps(queued))
        self.assertNotIn(self.owner, json.dumps(queued))
        self.assertEqual(self.digit(url, "1", signed=False)[0], 403)
        self.assertEqual(self.digit(url, "1", sid="CA" + "f" * 32)[0], 403)
        self.assertEqual(self.digit(url, "1", number="+15550000123")[0], 403)
        self.assertEqual(self.memory.get_approval(first)["status"], "pending")
        started, release = Event(), Event()
        dispatch = self.brain._dispatch_approval

        def pause_execution(request):
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release the action")
            return dispatch(request)

        with patch.object(self.brain, "_dispatch_approval", side_effect=pause_execution):
            try:
                status, reply = self.digit(url, "1")
                self.assertEqual(status, 200)
                self.assertIn("Approval recorded", reply)
                self.assertTrue(started.wait(4))
                received, = self.activity()
                self.assertEqual(received["call_status"], "received")
                self.assertGreaterEqual(received["received_at"], received["queued_at"])
                self.assertEqual(received["action_status"], "executing")
                self.assertIn("no longer active", self.digit(url, "1")[1])
            finally:
                release.set()
            self.wait_for_action(first, "done")
        completed, = self.activity()
        self.assertEqual(completed["action_status"], "done")
        self.assertIn("Scheduled rule", completed["output"])
        self.assertEqual([job["name"] for job in self.memory.list_jobs()], ["cmd:briefing"])
        self.assertEqual(self.memory.get_approval(other)["status"], "pending")

    def test_pressing_two_and_stale_calls_leave_request_pending(self):
        approval_id = self.pending()
        url = self.call(approval_id)
        self.assertIn("No approval recorded", self.digit(url, "2")[1])
        self.assertIn("no longer active", self.digit(url, "1")[1])
        with patch("zeno.phone_approval.CALL_LIFETIME", -1):
            expired = self.call(approval_id)
        self.assertIn("no longer active", self.digit(expired, "1")[1])
        self.assertEqual([row["call_status"] for row in self.activity()], ["expired", "held"])
        self.assertEqual(self.memory.get_approval(approval_id)["status"], "pending")
        self.assertEqual(self.memory.list_jobs(), [])

    def test_call_cannot_approve_an_edited_request(self):
        approval_id = self.pending()
        url = self.call(approval_id)
        self.assertTrue(self.memory.update_approval_payload(approval_id, '{"command":"changed"}'))
        self.assertIn("request changed", self.digit(url, "1")[1])
        self.assertEqual(self.memory.get_approval(approval_id)["status"], "pending")
        self.assertEqual(self.memory.list_jobs(), [])

    def test_failure_after_pressing_one_keeps_the_approval_and_failure_distinct(self):
        approval_id = self.pending()
        self.memory.update_approval_payload(approval_id, '{"when":"monday","time":"99:00","command":"briefing"}')
        url = self.call(approval_id)
        self.assertIn("Approval recorded", self.digit(url, "1")[1])
        self.wait_for_action(approval_id, "failed")
        failed, = self.activity()
        self.assertEqual(failed["call_status"], "received")
        self.assertEqual(failed["action_status"], "failed")
        self.assertTrue(failed["output"])
        self.assertEqual(self.memory.list_jobs(), [])
        reopened = Memory(self.memory.db_path)
        try:
            self.assertEqual(reopened.list_phone_approval_calls(), [failed])
        finally:
            reopened.close()

    def test_phone_activity_requires_a_dashboard_token(self):
        request = Request(self.base + "/api/phone-pa/approval-activity")
        with self.assertRaises(HTTPError) as error:
            urlopen(request, timeout=5)
        self.assertEqual(error.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
