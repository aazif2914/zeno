"""Tests for Hybrid 'Carved Gold' Persona, 5 registers, humanizer, and speech normalizer."""
from __future__ import annotations

import unittest

from zeno import call_draft, persona, receptionist, voice


class TestHybridPersona(unittest.TestCase):
    def test_five_audience_registers(self):
        for aud in ("owner", "customer", "friend", "meeting", "parent"):
            prompt = persona.build_register_prompt(aud, channel="voice", user_name="Alex")
            self.assertIn("Zeno", prompt)
            self.assertIn("spoken voice", prompt)
            if aud != "owner":
                self.assertIn("Alex", prompt)
        self.assertIn("zero sarcasm", persona.build_register_prompt("customer").lower())
        self.assertIn("under 20 spoken words", persona.build_register_prompt("meeting").lower())

    def test_humanize_reply_strips_robotic_filler(self):
        raw = "Sure! Great question! I'd be happy to help with that. The invoice is ready!! Let me know if you need anything else!"
        clean = persona.humanize_reply(raw, audience="owner")
        self.assertEqual(clean, "The invoice is ready.")

    def test_natural_opener_rotates_without_immediate_repeat(self):
        first = persona.natural_opener("done")
        second = persona.natural_opener("done")
        self.assertNotEqual(first, second)

    def test_spoken_normalizer_formats_dates_money_times_and_abbrevs(self):
        out = voice.clean_for_speech("Meeting on 2026-12-24 at 8:00 AM for $2,500, e.g. ₹1,500 vs. 14:30.")
        self.assertIn("December 24, 2026", out)
        self.assertIn("8 AM", out)
        self.assertIn("2,500 dollars", out)
        self.assertIn("1,500 rupees", out)
        self.assertIn("for example", out)
        self.assertIn("versus", out)
        self.assertIn("2 30 PM", out)

    def test_keep_honorific_option(self):
        self.assertNotIn("Boss", voice.clean_for_speech("All set, Boss."))
        self.assertIn("Boss", voice.clean_for_speech("All set, Boss.", keep_honorific=True))

    def test_natural_call_scripts_no_ivr_jargon(self):
        for ctype in ("customer", "friend", "restaurant"):
            res = call_draft.draft_call("+1 555 234 5678", "confirm tomorrow's slot", contact_type=ctype)
            self.assertNotIn("I'm calling regarding:", res["script"])
            self.assertIn("confirm tomorrow's slot", res["script"])

    def test_receptionist_friend_and_customer_warm_human_greetings(self):
        spoken = []
        rec = receptionist.Receptionist(
            alerter=lambda _s: "ok",
            listener=lambda: "thanks, bye",
            speaker=spoken.append,
            answer_fn=lambda *_args, **_kwargs: {"content": "Sam ended the call."},
            user_name="Alex",
            contact_type="friend",
        )
        res = rec.run("Sam")
        self.assertTrue(res["ok"])
        self.assertIn("tied up for a minute", spoken[0])
        self.assertIn("AI assistant", spoken[0])
        self.assertNotIn("While you wait", spoken[0])


if __name__ == "__main__":
    unittest.main()
