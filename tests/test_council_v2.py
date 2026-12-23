import tempfile
import unittest
from pathlib import Path

from zeno.council import run_council, run_group_council
from zeno.groups import GroupStore


def _dispatch_answer(prompt, system=None, purpose=None):
    low = prompt.lower()
    if "exactly these four short sections" in low:
        return {"content": "1. Operator: legacy\n2. Growth: legacy\n"
                           "3. Risk: legacy\n4. Recommendation: legacy move."}
    if "member views" in low or "synthesize" in low:
        return {"content": "Synthesis\n4. Recommendation: do the measured thing."}
    for role in ("operator", "growth", "risk"):
        if f"the {role} member" in low:
            return {"content": f"{role} view"}
    if "in a zeno group council" in low:
        return {"content": "group member view"}
    return {"content": "generic"}


class CouncilV2Tests(unittest.TestCase):
    def test_parallel_members_then_moderator(self):
        calls = []

        def answer(prompt, system=None, purpose=None):
            calls.append(prompt)
            return _dispatch_answer(prompt)

        res = run_council("Raise prices?", answer_fn=answer)
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "parallel")
        self.assertEqual([m["role"] for m in res["members"]],
                         ["operator", "growth", "risk"])
        self.assertTrue(all(m["ok"] for m in res["members"]))
        self.assertIn("Recommendation", res["reply"])
        self.assertEqual(len(calls), 4)  # 3 members + moderator

    def test_one_member_failure_is_tolerated(self):
        def answer(prompt, system=None, purpose=None):
            if "the risk member" in prompt.lower():
                raise RuntimeError("provider down")
            return _dispatch_answer(prompt)

        res = run_council("Expand?", answer_fn=answer)
        self.assertTrue(res["ok"])
        by_role = {m["role"]: m["ok"] for m in res["members"]}
        self.assertEqual(by_role, {"operator": True, "growth": True, "risk": False})

    def test_all_members_fail_falls_back_to_single_call(self):
        def answer(prompt, system=None, purpose=None):
            if "exactly these four short sections" in prompt.lower():
                return _dispatch_answer(prompt)
            raise RuntimeError("down")

        res = run_council("Expand?", answer_fn=answer)
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "single")
        self.assertIn("Recommendation", res["reply"])

    def test_member_votes_are_tallied(self):
        def answer(prompt, system=None, purpose=None):
            low = prompt.lower()
            if "member views" in low:
                return {"content": "Synthesis VOTE summary. Recommendation: proceed carefully."}
            if "the operator member" in low:
                return {"content": "cheap to test. VOTE: yes"}
            if "the growth member" in low:
                return {"content": "strong demand. VOTE: yes"}
            if "the risk member" in low:
                return {"content": "margin risk. VOTE: no"}
            return {"content": "generic"}

        res = run_council("Expand?", answer_fn=answer)
        self.assertTrue(res["ok"])
        self.assertEqual(res["tally"], {"yes": 2, "no": 1, "abstain": 0})
        self.assertEqual(res["votes"]["risk"], "no")

    def test_empty_topic(self):
        res = run_council("   ", answer_fn=_dispatch_answer)
        self.assertFalse(res["ok"])


class GroupCouncilTests(unittest.TestCase):
    def test_deliberation_posts_to_group_log(self):
        with tempfile.TemporaryDirectory() as directory:
            store = GroupStore(Path(directory) / "groups.json")
            group = store.create("Launch council")
            store.add_member(group["id"], "agent", "marketer")
            store.add_member(group["id"], "agent", "critic")
            store.add_member(group["id"], "human", "phone-1")

            res = run_group_council(store, group["id"], "Launch on Monday?",
                                    answer_fn=_dispatch_answer)
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "group")
            history = store.history(group["id"], limit=10)
            agent_msgs = [m for m in history if m["sender_kind"] == "agent"]
            self.assertEqual(len(agent_msgs), 3)  # 2 members + moderator (critic)
            self.assertEqual(agent_msgs[-1]["sender_id"], "critic")

    def test_group_without_agents(self):
        with tempfile.TemporaryDirectory() as directory:
            store = GroupStore(Path(directory) / "groups.json")
            group = store.create("Humans only")
            store.add_member(group["id"], "human", "phone-1")
            res = run_group_council(store, group["id"], "Topic?",
                                    answer_fn=_dispatch_answer)
            self.assertFalse(res["ok"])
            self.assertIn("no agent members", res["detail"])


if __name__ == "__main__":
    unittest.main()
