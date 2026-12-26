import unittest

from zeno.receptionist import Receptionist


class _FakeMemory:
    def __init__(self):
        self.remembered = []

    def remember(self, text, source="", topic=""):
        self.remembered.append((text, source, topic))
        return 1

    def audit(self, *args):
        return None


def _answer(prompt, system=None, purpose=None):
    if "handover briefing" in system.lower():
        return {"content": "Brief: client needs invoice revised by Friday."}
    return {"content": "Noted — the user will confirm that directly."}


def _make(utterances, joiner=None):
    events = []
    spoken = []

    def alerter(session):
        events.append("alert")
        return "pushed to phone"

    def speaker(text):
        events.append("speak")
        spoken.append(text)

    it = iter(utterances)
    rec = Receptionist(alerter=alerter, joiner=joiner,
                       listener=lambda: next(it, None), speaker=speaker,
                       answer_fn=_answer, memory=_FakeMemory(), user_name="Alex")
    return rec, events, spoken


class _FakeJoiner:
    def __init__(self, fail=False):
        self.fail = fail
        self.left = False

    def join(self, url, display_name):
        if self.fail:
            raise OSError("cannot join meeting")
        return {"url": url, "display_name": display_name}

    def leave(self, handle):
        self.left = True


class ReceptionistTests(unittest.TestCase):
    def test_alert_then_greeting_then_conversation_then_brief(self):
        rec, events, spoken = _make(["Hi, I need the invoice revised",
                                     "Deadline is Friday"])
        result = rec.run("Priya", "https://meet.example.com/abc")
        self.assertTrue(result["ok"])
        self.assertEqual(events[0], "alert")  # user alerted before greeting
        self.assertIn("AI assistant", spoken[0])
        self.assertIn("Priya", spoken[0])
        self.assertIn("invoice revised by Friday", result["brief"])
        self.assertTrue(rec.memory.remembered)
        self.assertIn("receptionist", rec.memory.remembered[0][1])

    def test_silence_ends_after_one_hold_message(self):
        rec, _events, spoken = _make([])
        result = rec.run("Sam")
        self.assertTrue(result["ok"])
        self.assertTrue(any("still here" in s for s in spoken))
        self.assertEqual(len([s for s in spoken if "still here" in s]), 1)

    def test_joiner_failure_falls_back_to_direct_conversation(self):
        joiner = _FakeJoiner(fail=True)
        rec, _events, _spoken = _make(["thanks, bye"], joiner=joiner)
        result = rec.run("Lee", "https://meet.example.com/x")
        self.assertTrue(result["ok"])
        self.assertTrue(any("meeting join failed" in e for e in result["errors"]))

    def test_end_phrase_closes_politely(self):
        rec, _events, spoken = _make(["thanks, bye"])
        result = rec.run("Lee")
        self.assertTrue(any("noted everything" in s for s in spoken))


if __name__ == "__main__":
    unittest.main()
