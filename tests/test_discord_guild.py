import unittest

from zeno.discord_bot import guild_decision

ALLOWED = {"111"}


class GuildDecisionTests(unittest.TestCase):
    def test_stranger_mention_is_refused_never_answered(self):
        decision, reason = guild_decision(
            author_id="999", allowed=ALLOWED, mentioned=True,
            direct_question=False, turns_since_bot=0, last_was_bot=False,
            text="do things")
        self.assertEqual((decision, reason), ("refuse", "not_allowlisted"))

    def test_stranger_without_mention_is_ignored(self):
        decision, _ = guild_decision(
            author_id="999", allowed=ALLOWED, mentioned=False,
            direct_question=True, turns_since_bot=9, last_was_bot=False,
            text="anyone there?")
        self.assertEqual(decision, "ignore")

    def test_owner_mention_responds(self):
        decision, reason = guild_decision(
            author_id="111", allowed=ALLOWED, mentioned=True,
            direct_question=False, turns_since_bot=0, last_was_bot=True,
            text="hello")
        self.assertEqual((decision, reason), ("respond", "mentioned"))

    def test_owner_direct_question_without_mention_responds(self):
        decision, reason = guild_decision(
            author_id="111", allowed=ALLOWED, mentioned=False,
            direct_question=True, turns_since_bot=0, last_was_bot=False,
            text="should we launch monday?")
        self.assertEqual((decision, reason), ("respond", "direct_question"))

    def test_owner_casual_after_bot_stays_silent(self):
        decision, reason = guild_decision(
            author_id="111", allowed=ALLOWED, mentioned=False,
            direct_question=False, turns_since_bot=0, last_was_bot=True,
            text="lol nice")
        self.assertEqual((decision, reason), ("ignore", "avoid_triple_tap"))

    def test_owner_long_message_after_pause_adds_value(self):
        decision, _ = guild_decision(
            author_id="111", allowed=ALLOWED, mentioned=False,
            direct_question=False, turns_since_bot=3, last_was_bot=False,
            text="x" * 60)
        self.assertEqual(decision, "respond")


if __name__ == "__main__":
    unittest.main()
