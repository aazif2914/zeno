import tempfile
import unittest
from pathlib import Path

from zeno.groups import GroupStore, decide_speak


class GroupStoreTests(unittest.TestCase):
    def test_crud_membership_and_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "groups.json"
            store = GroupStore(path)
            group = store.create("  Family   Setup  ")
            self.assertEqual(group["name"], "Family Setup")

            member = store.add_member(group["id"], "agent", "critic", role="reviewer",
                                      model="muse-ember-1.1-free", thread_id=3)
            self.assertEqual(member["ref_id"], "critic")
            self.assertEqual(member["model"], "muse-ember-1.1-free")
            self.assertEqual(member["thread_id"], 3)
            # Idempotent re-add returns the existing member, no duplicate.
            again = store.add_member(group["id"], "agent", "critic")
            self.assertEqual(again["joined_at"], member["joined_at"])
            store.add_member(group["id"], "human", "phone-abc123")

            with self.assertRaises(ValueError):
                store.add_member(group["id"], "agent", "no-such-agent")
            with self.assertRaises(ValueError):
                store.add_member(group["id"], "robot", "x")
            with self.assertRaises(KeyError):
                store.add_member("missing-group", "human", "x")

            first = store.post_message(group["id"], "human", "phone-abc123", "hello group")
            second = store.post_message(group["id"], "agent", "critic", "hi there")
            self.assertEqual((first["seq"], second["seq"]), (1, 2))
            self.assertEqual([m["text"] for m in store.history(group["id"])],
                             ["hello group", "hi there"])

            store.set_thread(group["id"], 7)
            reloaded = GroupStore(path)
            loaded = reloaded.get(group["id"], include_messages=True)
            self.assertEqual(loaded["thread_id"], 7)
            self.assertEqual(len(loaded["members"]), 2)
            self.assertEqual(len(loaded["messages"]), 2)
            self.assertNotIn("messages", reloaded.list_groups()[0])

            self.assertTrue(reloaded.remove_member(group["id"], "human", "phone-abc123"))
            self.assertFalse(reloaded.remove_member(group["id"], "human", "phone-abc123"))
            self.assertTrue(reloaded.delete(group["id"]))
            self.assertEqual(reloaded.list_groups(), [])

    def test_validation(self):
        store = GroupStore()
        with self.assertRaises(ValueError):
            store.create("   ")
        group = store.create("Ok")
        with self.assertRaises(ValueError):
            store.post_message(group["id"], "human", "x", "  ")
        with self.assertRaises(ValueError):
            store.post_message(group["id"], "alien", "x", "hello")
        with self.assertRaises(ValueError):
            store.set_thread(group["id"], -1)


class SpeakPolicyTests(unittest.TestCase):
    def test_policy_matrix(self):
        self.assertEqual(decide_speak(mentioned=True), (True, "mentioned"))
        self.assertEqual(decide_speak(direct_question=True),
                         (True, "direct_question"))
        self.assertEqual(decide_speak(last_was_agent=True, turns_since_agent=1),
                         (False, "avoid_triple_tap"))
        self.assertEqual(decide_speak(last_was_agent=True, mentioned=True),
                         (True, "mentioned"))
        self.assertEqual(decide_speak(turns_since_agent=3, has_value_hint=True),
                         (True, "adds_value"))
        self.assertEqual(decide_speak(turns_since_agent=0), (False, "stay_silent"))
        self.assertEqual(decide_speak(turns_since_agent=5),
                         (False, "stay_silent"))


class MalformedLoadTests(unittest.TestCase):
    def test_bad_numeric_fields_do_not_crash_load(self):
        import json

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "groups.json"
            path.write_text(json.dumps({"g1": {
                "name": "G", "thread_id": "bad", "created_at": "bad",
                "members": [{"kind": "human", "ref_id": "p1", "joined_at": "bad"}],
                "messages": [{"seq": "bad", "sender_kind": "human",
                              "sender_id": "p1", "text": "hi", "ts": "bad"}],
            }}))
            store = GroupStore(path)
            group = store.get("g1", include_messages=True)
            self.assertEqual(group["thread_id"], 0)
            self.assertEqual(group["messages"][0]["seq"], 0)
            self.assertEqual(group["members"][0]["joined_at"], 0.0)


if __name__ == "__main__":
    unittest.main()
