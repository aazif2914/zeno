"""Desktop action target and approval workflow regression tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from zeno import desktop_access
from zeno.brain import Brain
from zeno.memory import Memory


class DesktopAccessTests(unittest.TestCase):
    def test_target_is_captured_from_window_and_unknown_targets_fail(self):
        with patch.object(desktop_access, "buttons", return_value={
            "ok":True,"pid":34,"buttons":[{"name":"Finish","runtime_id":"5,18"}],
        }):
            self.assertFalse(desktop_access.button_target(10,"5,19")["ok"])
            self.assertFalse(desktop_access.button_target(10,"name input")["ok"])
            self.assertEqual(desktop_access.button_target(10,"5,18")["target"],
                             {"name":"Finish","runtime_id":"5,18","hwnd":10,"pid":34})

    def test_only_approved_action_invokes_the_verified_target_once(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            m=Memory(Path(temp)/"zeno.db")
            brain=Brain(m)
            self.addCleanup(brain.second_brain.close)
            target={"name":"Finish","runtime_id":"5,18","hwnd":10,"pid":34}
            with patch.object(desktop_access,"invoke",return_value={"ok":True,"detail":"Invoked"}) as invoke:
                draft=brain._request_approval("desktop_button","Invoke Finish",target)
                invoke.assert_not_called()
                self.assertEqual(brain._decide_action(draft.approval_id,True).status,"done")
                self.assertEqual(brain._decide_action(draft.approval_id,True).status,"failed")
                invoke.assert_called_once_with(target)
            m.close()

