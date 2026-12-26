import unittest

from zeno.desktop_reflexes import execute_reflex, match_reflex


class TestDesktopReflexes(unittest.TestCase):
    def test_matches_common_spoken_reflexes(self):
        self.assertEqual(match_reflex("zoom in")[0], "zoom_in")
        self.assertEqual(match_reflex("zoom it a little bit?")[0], "zoom_in")
        self.assertEqual(match_reflex("zoom out")[0], "zoom_out")
        self.assertEqual(match_reflex("reset zoom")[0], "zoom_reset")
        self.assertEqual(match_reflex("scroll down")[0], "scroll_down")
        self.assertEqual(match_reflex("minimize all")[0], "show_desktop")
        self.assertEqual(match_reflex("mute")[0], "mute_toggle")
        self.assertEqual(match_reflex("lock my screen")[0], "lock_pc")

    def test_ignores_questions_and_normal_chat(self):
        self.assertIsNone(match_reflex("how do I zoom in Photoshop?"))
        self.assertIsNone(match_reflex("explain why my screen locked"))
        self.assertIsNone(match_reflex("should I mute notifications?"))
        self.assertIsNone(match_reflex("draft a customer email"))

    def test_execute_reflex_mocked(self):
        keys, scrolls, locks = [], [], []
        kf = lambda vk, ctrl=False, win=False: keys.append((vk, ctrl, win)) or True  # noqa: E731
        sf = lambda d: scrolls.append(d) or True  # noqa: E731
        lf = lambda: locks.append(True) or True  # noqa: E731

        self.assertTrue(execute_reflex("zoom_in", key_fn=kf))
        self.assertTrue(execute_reflex("scroll_down", scroll_fn=sf))
        self.assertTrue(execute_reflex("show_desktop", key_fn=kf))
        self.assertTrue(execute_reflex("lock_pc", lock_fn=lf))
        self.assertEqual(keys[0], (0xBB, True, False))
        self.assertEqual(keys[1], (0x44, False, True))
        self.assertEqual(scrolls, [-480])
        self.assertEqual(locks, [True])


if __name__ == "__main__":
    unittest.main()
