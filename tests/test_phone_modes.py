"""Offline session boundaries with real local receipts and fake transports."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from zeno.connect import policy
from zeno.connect.live import LiveConnect
from zeno.memory import Memory


class PhoneModes(unittest.TestCase):
    def test_offline_reconnect_expiry_and_revocation(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        memory = Memory(Path(folder)/"trial.db")
        self.addCleanup(memory.close)
        self.enterContext(patch("zeno.workstation.due_reminders",return_value=[]))
        done = threading.Event()
        calls = []
        def execute(aid):
            if memory.claim_approval(aid):
                calls.append(aid)
                memory.finish_approval(aid,"done","one")
                done.set()
        brain = Mock(memory=memory)
        brain._execute_approved.side_effect=execute
        gateway = Mock(tls=True,conns={})
        gateway.registry.get.return_value={"id":"test"}
        live = LiveConnect(brain,gateway)
        with self.assertRaises(ValueError):
            live.grant("test")
        a=Mock(device={"id":"test"})
        gateway.conns["test"]=a
        live.grant("test")
        _, aid=memory.request_action("test_counter","Count one")
        def review(client):
            live.receive(client,"inbox",{})
            row = client.send.call_args.args[0]["payload"]["requests"][0]
            return dict(id=row["id"],ticket=row["ticket"],approve=True)
        old=review(a)
        b=Mock(device={"id":"test"})
        gateway.conns["test"]=b
        live.receive(a,"decision",old)
        live.receive(b,"decision",old)
        self.assertNotEqual(old,review(b))
        expired=review(b)
        with patch("zeno.connect.live.time.monotonic",return_value=live.offers[str(aid)][1]+1):
            live.receive(b,"decision",expired)
        active=review(b)
        gateway.registry.get.return_value=None
        live.receive(b,"decision",active)
        self.assertFalse(brain._execute_approved.called)
        gateway.registry.get.return_value={"id":"test"}
        live.grant("test")
        current=review(b)
        live.receive(b,"decision",current)
        live.receive(b,"decision",current)
        self.assertTrue(done.wait(3))
        self.assertEqual(calls,[aid])
        self.assertEqual(memory.get_approval(aid)["status"],"done")
        self.assertEqual(brain._execute_approved.call_count,1)

    def test_advertised_android_commands_have_handlers(self):
        source = Path(__file__).resolve().parents[1]/"android/app/src/main/java/com/zeno/companion/CommandHandler.kt"
        text = source.read_text("utf8")
        for name,(tier,approval,_) in policy.COMMANDS.items():
            self.assertIn(f'"{name}" ->',text)
            self.assertNotIn(f'"{name}" -> fail("unsupported"',text)
            self.assertEqual(policy.authorize(tier,name,False)[0],not approval)
            self.assertTrue(policy.authorize(tier,name,True)[0])
            self.assertFalse(policy.authorize("chat",name,True)[0])
        for action in ("take_photo","close_app"):
            self.assertFalse(policy.authorize("dangerous",action,True)[0])
