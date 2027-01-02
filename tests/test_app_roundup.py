"""Owner-facing checks with external requests blocked by the personal assistant fixture."""
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs
import unittest

from tests import test_personal_assistant as fixtures
from zeno import app_roundup, ecommerce, order_day
from zeno.connect.chat import _private_reply


class RealRequests(unittest.TestCase):
    def setUp(self):
        self.c=fixtures.PersonalAssistant("test_interactive")
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)
        self.ask=self.c.ask

    def test_mail_paraphrases(self):
        for channel in ("dashboard","voice"):
            for phrase in ("Can you see if anything came in on Gmail?", "Catch me up on my Gmail",
                           "Did anyone email me?", "Who emailed me recently?",
                           "Have any new messages landed in my inbox?"):
                with self.subTest(phrase=phrase,channel=channel):
                    answer=self.ask(phrase,channel=channel)
                    self.assertEqual(answer["trace"]["operation"],"mail.list")
                    self.assertEqual(answer["status"],"done")
                    self.assertTrue(answer["private_result"])
            answer=self.ask("Go through my inbox and tell me what's urgent",channel=channel)
            self.assertEqual(answer["trace"]["operation"],"mail.priority")
            self.assertIn("subject lines",answer["reply"])
        self.assertFalse(self.c.m.recent_turns())
        self.c.case.fixture.model.assert_not_called()

    def test_combo_evidence(self):
        for channel in ("voice","dashboard"):
            turn=self.ask("Check my inbox, tell me what needs shipping and who messaged me on Instagram",channel=channel)
            self.assertEqual(turn["status"],"done")
            self.assertEqual([i["operation"] for i in turn["trace"]["checks"]],
                             ["mail.list","woocommerce.processing","instagram.threads"])
            self.assertIn("#17",turn["reply"])
            self.assertNotIn("#17",turn["spoken_reply"])
            self.assertNotIn("#17",str(turn["trace"]))
            self.assertEqual(self.ask("Check my Gmail then show my Spotify devices",channel=channel)["trace"]["items"],2)
        self.assertFalse(self.c.m.recent_turns())

    def test_recent_failed_only_and_scope(self):
        phrase="Check my inbox and show processing orders"
        ids=[self.c.m.create_thread()["id"] for _ in range(2)]
        with patch.object(ecommerce,"woo_request",side_effect=TimeoutError("private-provider-detail")):
            turn=self.ask(phrase,thread_id=ids[0])
            self.assertEqual(turn["status"],"partial")
            self.assertNotIn("private-provider-detail",str(turn))
            self.assertEqual(turn["trace"]["checks"][1]["status"],"failed")
        self.assertEqual(self.ask("retry failed checks",thread_id=ids[1])["status"],"clarify")
        self.c.case.fixture.client.uid.reset_mock()
        turn=self.ask("Retry the failed checks",thread_id=ids[0])
        self.assertEqual(turn["status"],"done")
        self.assertEqual(len(turn["trace"]["checks"]),1)
        self.c.case.fixture.client.uid.assert_not_called()
        self.assertEqual(self.ask("retry failed checks",thread_id=ids[0])["status"],"clarify")

    def test_ambiguous_and_mixed_abstain_before_read(self):
        for text in ("Show my unread emails, Instagram DMs and pending orders",
                     "Read my latest email and send it to Alex",
                     "Check my inbox and delete the first one",
                     "Show my inbox and my Spotify devices and processing orders and my reminders and my calendar"):
            with self.subTest(text=text):
                turn=self.ask(text)
                self.assertEqual(turn["status"],"clarify")
        self.c.case.fixture.client.uid.assert_not_called()
        self.assertFalse(self.c.case.calls)
        self.assertIsNone(app_roundup.parse("Don't check my inbox and orders"))
        self.assertIsNone(app_roundup.parse("When I say home check, check my inbox and show my reminders"))
        self.assertIn("PC",_private_reply(self.c.m,{"tier":"chat"},"check my inbox and my spotify devices",None))

    def test_distinct_order_states(self):
        with patch.object(ecommerce,"woo_request",return_value=[{"id":4,"status":"pending"}]) as read:
            answer=self.ask("Show my unpaid orders")
            self.assertIn("#4",answer["reply"])
            self.assertIn("status=pending",read.call_args.args[0])
        for phrase in ("What needs shipping?", "Which customer orders are waiting to be shipped?"):
            self.assertEqual(self.ask(phrase)["trace"]["operation"],"woocommerce.processing")

    def order(self,n,total="49.99",code="INR"):
        noon=datetime.combine(date.today()-timedelta(days=1),datetime.min.time()).replace(hour=12)
        utc=noon.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
        return dict(id=n,date_created_gmt=utc,date_paid_gmt=utc,total=total,currency=code,status="completed",
                    line_items=[dict(name="Tea",quantity=2)],refunds=[])

    def test_daily_orders_and_pagination(self):
        orders=[self.order(i+1) for i in range(100)]
        last=self.order(101,"8.50","USD")
        last["refunds"]=[{"id":321}]
        with patch.object(ecommerce,"woo_request",side_effect=[orders,[last,dict(self.order(102),status="cancelled")]]) as read:
            turn=self.ask("What did I sell yesterday?",channel="voice")
            self.assertEqual(turn["status"],"done")
            for part in ("INR 4999.00","USD 8.50","202 × Tea","101 paid","1 included"):
                self.assertIn(part,turn["reply"])
            params=parse_qs(read.call_args.args[0].split("?")[1])
            self.assertEqual(params["page"],["2"])
            self.assertEqual(params["dates_are_gmt"],["true"])
            self.assertNotIn("Tea",turn["spoken_reply"])
        with patch.object(ecommerce,"woo_request",return_value=[self.order(1)]):
            self.assertEqual(self.ask("Check yesterday's sales, my inbox and my Spotify devices")["trace"]["items"],3)

    def test_report_rejects_bad_or_stale_data(self):
        for rows,state in (([dict(self.order(1),total="NaN")],"failed"),
                           ([dict(self.order(1),date_created_gmt="2000-01-01T00:00:00")],"failed"),
                           ([self.order(1),self.order(1)],"partial"),([],"done")):
            with patch.object(ecommerce,"woo_request",return_value=rows):
                answer=order_day.for_period("yesterday")
                self.assertEqual(answer.status,state)
                if state=="failed":
                    self.assertNotIn("0 paid",answer)
