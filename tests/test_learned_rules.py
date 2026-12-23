import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zeno import config
from zeno.learned_rules import LearnedRulesStore


class LearnedRulesTests(unittest.TestCase):
    def test_chat_learn_rule_reaches_rule_store(self):
        from zeno.brain import Brain
        from zeno.conversation import run_turn
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            with patch.object(config, "CONFIG_DIR", Path(directory) / "config"):
                memory = Memory(Path(directory) / "memory.db")
                brain = Brain(memory)
                try:
                    reply = run_turn(brain, "learn rule Keep Science Fair notes short", "text")
                    self.assertIn("Learned rule", reply["reply"])
                    self.assertIn("Science Fair", brain.handle("learned rules"))
                finally:
                    brain.second_brain.close()
                    memory.close()

    def test_add_dedupe_match_and_forget(self):
        with tempfile.TemporaryDirectory() as directory:
            store = LearnedRulesStore(Path(directory) / "learned-rules.json")
            first = store.add("Always cite sources for prices", source="brain-command")
            duplicate = store.add("always  cite sources for prices")
            self.assertEqual(first["id"], duplicate["id"])
            self.assertEqual(len(store.list()), 1)
            store.add("Never send anything without approval")

            matched = store.match("prices and sources please")
            self.assertEqual(matched[0]["id"], first["id"])

            reloaded = LearnedRulesStore(Path(directory) / "learned-rules.json")
            self.assertEqual(len(reloaded.list()), 2)
            self.assertTrue(reloaded.forget(first["text"]))
            self.assertTrue(reloaded.forget(store.list()[1]["id"]))
            self.assertEqual(reloaded.list(), [])

    def test_persona_prompt_includes_enabled_rules_only_in_full(self):
        from zeno import persona

        with tempfile.TemporaryDirectory() as directory:
            config_dir = Path(directory) / "config"
            store = LearnedRulesStore(config_dir / "learned-rules.json")
            store.add("Always answer in short sentences")
            with patch.object(config, "CONFIG_DIR", config_dir):
                full = persona.load_system_prompt("full")
                lean = persona.load_system_prompt("lean")
            self.assertIn("Always answer in short sentences", full)
            self.assertNotIn("Always answer in short sentences", lean)


class DetectRulePhraseTests(unittest.TestCase):
    def test_imperatives_become_rules(self):
        from zeno.learned_rules import detect_rule_phrase

        self.assertEqual(detect_rule_phrase("Always cite sources for prices"),
                         "Always cite sources for prices")
        self.assertEqual(detect_rule_phrase("never send anything without approval."),
                         "Never send anything without approval")
        self.assertEqual(detect_rule_phrase("From now on, keep replies under five lines please"),
                         "From now on keep replies under five lines please")
        self.assertEqual(detect_rule_phrase("remember that mornings are for deep work"),
                         "Mornings are for deep work")

    def test_ordinary_chat_is_not_a_rule(self):
        from zeno.learned_rules import detect_rule_phrase

        self.assertIsNone(detect_rule_phrase("stop the music"))
        self.assertIsNone(detect_rule_phrase("what is the weather today?"))
        self.assertIsNone(detect_rule_phrase("always"))


if __name__ == "__main__":
    unittest.main()
