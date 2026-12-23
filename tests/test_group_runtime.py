import tempfile
import unittest
from pathlib import Path

from zeno.group_runtime import GroupRuntime
from zeno.groups import GroupStore


def _answer(prompt, system=None, purpose=None):
    low = prompt.lower()
    if "you are marketer" in low:
        return {"content": "Marketer here: strong launch angle."}
    if "you are critic" in low:
        return {"content": "Critic here: margin risk noted."}
    return {"content": "generic agent reply"}


class GroupRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = GroupStore(Path(self.tmp.name) / "groups.json")
        self.runtime = GroupRuntime(self.store, answer_fn=_answer)

    def test_no_agent_members(self):
        g = self.store.create("Humans")
        self.store.add_member(g["id"], "human", "phone-1")
        res = self.runtime.post_and_reply(g["id"], "human", "phone-1", "anyone here?")
        self.assertFalse(res["spoke"])
        self.assertEqual(res["reason"], "no_agent_members")
        self.assertEqual(res["posted"]["text"], "anyone here?")

    def test_mention_routes_to_that_agent(self):
        g = self.store.create("Team")
        self.store.add_member(g["id"], "agent", "critic")
        self.store.add_member(g["id"], "agent", "marketer")
        res = self.runtime.post_and_reply(g["id"], "human", "boss",
                                          "@marketer thoughts on launch?")
        self.assertTrue(res["spoke"])
        self.assertEqual(res["agent_id"], "marketer")
        self.assertEqual(res["replies"][0]["sender_id"], "marketer")

    def test_direct_question_gets_first_agent_casual_gets_silence(self):
        g = self.store.create("Team")
        self.store.add_member(g["id"], "agent", "marketer")
        self.store.add_member(g["id"], "agent", "critic")

        res = self.runtime.post_and_reply(g["id"], "human", "boss",
                                          "should we launch monday?")
        self.assertTrue(res["spoke"])
        self.assertEqual(res["reason"], "direct_question")
        self.assertEqual(res["agent_id"], "marketer")

        res = self.runtime.post_and_reply(g["id"], "human", "boss", "lol nice")
        self.assertFalse(res["spoke"])
        self.assertEqual(res["reason"], "avoid_triple_tap")  # agent spoke just before

        res = self.runtime.post_and_reply(g["id"], "human", "boss", "indeed")
        self.assertFalse(res["spoke"])


if __name__ == "__main__":
    unittest.main()
