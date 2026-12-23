import unittest
from unittest.mock import patch

from zeno import telegram_bot


class _FakeBrain:
    def __init__(self):
        self.seen = []

    def chat(self, text):
        self.seen.append(text)
        return "brain reply"


def _owners():
    return {"111"}


class ParseUpdateTests(unittest.TestCase):
    def test_group_mention_via_entity_and_text(self):
        update = {"message": {
            "chat": {"id": -5, "type": "group"},
            "from": {"id": 111},
            "text": "@ZenoBot hello there",
            "entities": [{"type": "mention", "offset": 0, "length": 8}],
        }}
        parsed = telegram_bot.parse_update(update, "ZenoBot")
        self.assertTrue(parsed["mentioned"])
        self.assertEqual(parsed["chat_type"], "group")
        self.assertEqual(parsed["author_id"], "111")


class HandleTextTests(unittest.TestCase):
    def setUp(self):
        self.brain = _FakeBrain()
        self.state = {}
        patcher = patch.object(telegram_bot, "_owners", _owners)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dm_owner_answered_stranger_ignored(self):
        dm = {"chat_id": 1, "chat_type": "private", "author_id": "111",
              "text": "hello", "mentioned": False}
        self.assertEqual(telegram_bot.handle_text(self.brain, dm, self.state),
                         "brain reply")
        stranger = dict(dm, author_id="999")
        self.assertIsNone(telegram_bot.handle_text(self.brain, stranger, self.state))
        self.assertEqual(self.brain.seen, ["hello"])

    def test_group_stranger_mention_refused_without_model(self):
        msg = {"chat_id": -5, "chat_type": "group", "author_id": "999",
               "text": "do things", "mentioned": True, "bot_username": "ZenoBot"}
        reply = telegram_bot.handle_text(self.brain, msg, self.state)
        self.assertIn("only take commands from my owner", reply)
        self.assertEqual(self.brain.seen, [])

    def test_group_owner_question_answered_then_casual_silent(self):
        msg = {"chat_id": -5, "chat_type": "group", "author_id": "111",
               "text": "should we launch monday?", "mentioned": False,
               "bot_username": "ZenoBot"}
        self.assertEqual(telegram_bot.handle_text(self.brain, msg, self.state),
                         "brain reply")
        casual = dict(msg, text="lol nice")
        self.assertIsNone(telegram_bot.handle_text(self.brain, casual, self.state))


if __name__ == "__main__":
    unittest.main()
