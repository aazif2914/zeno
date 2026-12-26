import base64
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from zeno.connect import policy, protocol
from zeno.connect.pairing import PairingManager
from zeno.connect.registry import DeviceRegistry
from zeno.connect.server import ConnectGateway


class ProtocolTests(unittest.TestCase):
    def test_envelope_validation(self):
        ok = protocol.validate_envelope({"type": "chat", "payload": {"text": "hi"}})
        self.assertEqual(ok["type"], "chat")
        with self.assertRaises(ValueError):
            protocol.validate_envelope({"type": "nope", "payload": {}})
        with self.assertRaises(ValueError):
            protocol.validate_envelope({"type": "chat", "payload": ["x"]})
        with self.assertRaises(ValueError):
            protocol.validate_envelope("not a dict")

    def test_masked_frame_roundtrip(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        left.sendall(protocol.encode_frame("héllo", protocol.OP_TEXT, mask=True,
                                           mask_key=b"\x01\x02\x03\x04"))
        fin, opcode, data = protocol.read_frame(protocol.SocketBuffer(right))
        self.assertTrue(fin)
        self.assertEqual(opcode, protocol.OP_TEXT)
        self.assertEqual(data.decode("utf-8"), "héllo")

    def test_unmasked_client_frame_rejected(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        left.sendall(protocol.encode_frame("hi", protocol.OP_TEXT, mask=False))
        with self.assertRaises(ValueError):
            protocol.read_frame(protocol.SocketBuffer(right))


class PairingTests(unittest.TestCase):
    def test_single_use_and_attempt_burn(self):
        now = [1000.0]
        manager = PairingManager(clock=lambda: now[0])
        code = manager.begin()
        self.assertEqual(manager.status(), "waiting")
        for _ in range(5):
            self.assertFalse(manager.redeem("wrong-guess"))
        self.assertFalse(manager.redeem(code))  # burned after 5 attempts

    def test_expiry_and_consume(self):
        now = [2000.0]
        manager = PairingManager(clock=lambda: now[0])
        code = manager.begin()
        now[0] += 181
        self.assertEqual(manager.status(), "expired")
        self.assertFalse(manager.redeem(code))
        code2 = manager.begin()
        self.assertTrue(manager.redeem(code2))
        self.assertFalse(manager.redeem(code2))  # single-use


class RegistryPolicyTests(unittest.TestCase):
    def test_token_never_stored_and_expiry(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            registry = DeviceRegistry(path)
            record, token = registry.add("Test phone", tier="chat", ttl_s=60)
            self.assertNotIn(token, path.read_text())
            self.assertEqual(registry.authenticate(token)["id"], record["id"])
            self.assertIsNone(registry.authenticate("wrong-token"))
            # Force expiry in the stored record, then reload.
            registry.records[registry.digest(token)]["expires_at"] = time.time() - 1
            registry._save()
            self.assertIsNone(registry.authenticate(token))

    def test_tier_roundtrip_and_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = DeviceRegistry(Path(directory) / "devices.json")
            record, _ = registry.add("Phone")
            self.assertEqual(registry.get(record["id"])["tier"], "chat")
            self.assertTrue(registry.set_tier(record["id"], "control"))
            self.assertEqual(registry.get(record["id"])["tier"], "control")
            self.assertEqual(registry.get(record["id"])["thread_id"], 0)
            self.assertTrue(registry.set_thread_id(record["id"], 7))
            self.assertEqual(registry.get(record["id"])["thread_id"], 7)
            with self.assertRaises(ValueError):
                registry.set_thread_id(record["id"], -1)
            with self.assertRaises(ValueError):
                registry.set_tier(record["id"], "admin")
        # Policy gates: tier and approval both enforced server-side.
        self.assertFalse(policy.authorize("chat", "launch_app", True)[0])
        self.assertFalse(policy.authorize("control", "launch_app", False)[0])
        self.assertTrue(policy.authorize("control", "launch_app", True)[0])
        self.assertFalse(policy.authorize("control", "no_such_cmd", True)[0])
        # Dangerous tier: destructive writes need it on top of approval.
        self.assertFalse(policy.authorize("control", "file_write", True)[0])
        self.assertTrue(policy.authorize("dangerous", "file_write", True)[0])
        self.assertTrue(registry.set_tier(record["id"], "dangerous"))
        self.assertEqual(registry.get(record["id"])["tier"], "dangerous")
        self.assertEqual(policy.missing_params("launch_app", {}), ["app_name"])


class ThreadedChatTests(unittest.TestCase):
    def test_thread_created_reused_and_history_passed(self):
        from unittest.mock import patch

        from zeno.connect.chat import make_thread_chat
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as directory:
            registry = DeviceRegistry(Path(directory) / "devices.json")
            record, _token = registry.add("Phone")
            memory = Memory(Path(directory) / "zeno.db")
            handler = make_thread_chat(memory, registry)
            replies = iter(["first reply", "second reply"])
            with patch("zeno.providers.router.call_brain",
                       side_effect=lambda *a, **k: {"content": next(replies)}) as model:
                self.assertEqual(handler(record, "hello zeno"), "first reply")
                thread_id = registry.get(record["id"])["thread_id"]
                self.assertGreater(thread_id, 0)
                device2 = registry.get(record["id"])
                self.assertEqual(handler(device2, "and again?"), "second reply")
            turns = memory.thread_turns(thread_id)
            self.assertEqual([t["text"] for t in turns], ["hello zeno", "and again?"])
            second_system = model.call_args_list[1].kwargs.get("system") or ""
            self.assertIn("hello zeno", second_system)
            self.assertIn("first reply", second_system)
            memory.close()


class PhoneCommandTests(unittest.TestCase):
    def test_anchored_commands_parse(self):
        from zeno.connect.phone_commands import parse_phone_command

        self.assertEqual(parse_phone_command("open WhatsApp on my phone"),
                         ("launch_app", {"app_name": "WhatsApp"}))
        self.assertEqual(parse_phone_command("please launch Spotify on this phone"),
                         ("launch_app", {"app_name": "Spotify"}))
        self.assertEqual(parse_phone_command("ring my phone"), ("ring_phone", {}))
        self.assertEqual(parse_phone_command("turn the flashlight on"),
                         ("flashlight_on", {}))
        self.assertEqual(parse_phone_command("flashlight off"),
                         ("flashlight_off", {}))
        self.assertEqual(parse_phone_command("set the volume to 40 on my phone"),
                         ("volume_set", {"level": 40}))
        self.assertEqual(parse_phone_command("open https://example.com on my phone"),
                         ("open_url", {"url": "https://example.com"}))

    def test_unanchored_chat_is_not_a_command(self):
        from zeno.connect.phone_commands import parse_phone_command

        self.assertIsNone(parse_phone_command("open WhatsApp"))
        self.assertIsNone(parse_phone_command("open the settings page please"))
        self.assertIsNone(parse_phone_command("set the volume to 150 on my phone"))
        self.assertIsNone(parse_phone_command("open javascript:alert(1) on my phone"))
        self.assertIsNone(parse_phone_command("what time is it in Tokyo?"))


class _FakeGateway:
    def __init__(self):
        self.calls = []
        self.pushed = []

    def execute(self, device_id, action, params=None, *, approval_granted=False, timeout=30):
        self.calls.append((device_id, action, params, approval_granted))
        return {"success": True, "data": {"ok": True}}

    def push(self, device_id, obj):
        self.pushed.append((device_id, obj))
        return True


class ApprovalFlowTests(unittest.TestCase):
    def test_router_queues_then_approved_execution_pushes_result(self):
        from zeno.connect.approvals import execute_approved_payload, make_phone_command_router
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as directory:
            registry = DeviceRegistry(Path(directory) / "devices.json")
            record, _token = registry.add("Phone", tier="control")
            memory = Memory(Path(directory) / "zeno.db")
            fake = _FakeGateway()
            router = make_phone_command_router(memory, fake, secret=b"t" * 32)

            reply = router(record, "launch_app", {"app_name": "WhatsApp"})
            self.assertIn("Waiting for approval", reply)
            self.assertEqual(fake.calls, [])  # nothing executed before PC approval

            pending = memory.pending_approvals()
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["kind"], "connect_execute")
            payload = json.loads(pending[0]["payload"])
            self.assertEqual(payload["device_id"], record["id"])
            self.assertEqual(payload["action"], "launch_app")

            self.assertTrue(memory.decide(pending[0]["id"], approve=True))
            ok, message = execute_approved_payload(fake, payload)
            self.assertTrue(ok)
            self.assertEqual(fake.calls[0][3], True)  # approval_granted passed
            self.assertEqual(fake.pushed[0][1]["type"], "chat_reply")
            self.assertIn("launch_app", fake.pushed[0][1]["payload"]["text"])
            memory.close()

    def test_execute_approved_without_gateway(self):
        from zeno.connect.approvals import execute_approved_payload

        ok, message = execute_approved_payload(None, {"device_id": "x", "action": "ring_phone"})
        self.assertFalse(ok)
        self.assertIn("not running", message)

    def test_chat_tier_never_routes_commands_control_tier_does(self):
        from unittest.mock import patch

        from zeno.connect.chat import make_thread_chat
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as directory:
            registry = DeviceRegistry(Path(directory) / "devices.json")
            chat_record, _t1 = registry.add("Chat phone", tier="chat")
            control_record, _t2 = registry.add("Control phone", tier="control")
            memory = Memory(Path(directory) / "zeno.db")
            routed = []

            def router(device, action, params):
                routed.append((device["id"], action))
                return f"queued {action}"

            handler = make_thread_chat(memory, registry, command_router=router)
            with patch("zeno.providers.router.call_brain",
                       return_value={"content": "model reply"}) as model:
                self.assertEqual(handler(chat_record, "open WhatsApp on my phone"),
                                 "model reply")
                self.assertEqual(routed, [])
                model.assert_called_once()
                self.assertEqual(handler(control_record, "open WhatsApp on my phone"),
                                 "queued launch_app")
                self.assertEqual(routed, [(control_record["id"], "launch_app")])
            memory.close()


class LivePhoneTests(unittest.TestCase):
    def test_tls_review_and_call(self):
        import ssl
        from unittest.mock import patch, Mock
        from zeno.memory import Memory
        from zeno.connect.live import LiveConnect
        with tempfile.TemporaryDirectory() as td, patch("zeno.workstation.due_reminders",
                return_value=[{"id":"fixture","text":"Meet at noon"}]):
            gateway = ConnectGateway(Path(td) / "devices.json")
            memory = Memory(Path(td) / "demo.db")
            done = threading.Event()
            def run(i):
                if memory.claim_approval(i):
                    memory.finish_approval(i, "completed", "counted")
                    done.set()
            brain = Mock(memory=memory)
            brain._execute_approved.side_effect = run
            live = gateway.companion = LiveConnect(brain, gateway)
            try:
                pairing = gateway.start("127.0.0.1", port=0, allow_loopback=True)
                ctx = ssl.create_default_context(cafile=str(Path(td)/"connect-tls"/"cert.pem"))
                c = _WsClient("127.0.0.1", pairing["port"], ctx)
                self.assertTrue(c.recv()["payload"]["tls"])
                def send(kind, **fields):
                    c.send(protocol.build(kind,fields))
                    return c.recv()["payload"]
                d = send("pair", code=pairing["url"].split("pair=")[1].split("&")[0])
                self.assertFalse(send("inbox")["enabled"])
                live.grant(d["device_id"])
                _, aid = memory.request_action("test_counter", "Count one")
                box = send("inbox")
                self.assertEqual(box["reminders"][0]["text"], "Meet at noon")
                item = box["requests"][0]
                fields = dict(id=str(aid), ticket=item["ticket"], approve=True)
                memory.update_approval_payload(aid, '{"changed":1}')
                self.assertIn("changed",send("decision",**fields)["text"])
                fields["ticket"] = c.recv()["payload"]["requests"][0]["ticket"]
                send("decision",**fields)
                self.assertTrue(done.wait(4))
                c.recv()
                c.recv()
                self.assertIn("expired",send("decision",**fields)["text"])
                brain._execute_approved.assert_called_once_with(aid)
                self.assertEqual(memory.get_approval(aid)["status"], "completed")
                _, deny = memory.request_action("test_counter", "Deny me")
                item = send("inbox")["requests"][0]
                send("decision",id=item["id"],ticket=item["ticket"],approve=False)
                c.recv()
                self.assertEqual(memory.get_approval(deny)["status"], "denied")
                self.assertTrue(live.ring())
                self.assertEqual(c.recv()["type"],"ring")
                self.assertIn("reminders",send("call")["text"])
                with patch("zeno.providers.ollama.call_ollama",return_value={"content":"Hello!"}) as local:
                    self.assertEqual(send("voice",text="Hi")["text"],"Hello!")
                    local.assert_called_once()
                live.grant("")
                self.assertFalse(send("inbox")["enabled"])
                c.sock.close()
            finally:
                gateway.stop()
                memory.close()


class _WsClient:
    """Minimal masked-frame WebSocket client for loopback tests."""

    def __init__(self, address, port, tls=None):
        self.sock = socket.create_connection((address, port), timeout=5)
        if tls:
            self.sock = tls.wrap_socket(self.sock, server_hostname="ZenoConnect")
        self.reader = protocol.SocketBuffer(self.sock)
        key = base64.b64encode(b"\x01" * 16).decode()
        request = (
            "GET /connect HTTP/1.1\r\n"
            f"Host: {address}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode("ascii"))
        head = self.reader.read_until(b"\r\n\r\n", 16384).decode("iso-8859-1")
        assert head.startswith("HTTP/1.1 101"), head

    def send(self, obj):
        self.sock.sendall(protocol.encode_frame(json.dumps(obj), protocol.OP_TEXT,
                                                mask=True, mask_key=b"\x05\x06\x07\x08"))

    def recv(self, timeout=5):
        self.sock.settimeout(timeout)
        frag = bytearray()
        fragging = False
        while True:
            fin, opcode, data = protocol.read_frame(self.reader, require_masked=False)
            if opcode == protocol.OP_PING:
                self.sock.sendall(protocol.encode_frame(b"", protocol.OP_PONG, mask=True))
                continue
            if opcode == protocol.OP_CLOSE:
                raise ConnectionError("server closed")
            if opcode == protocol.OP_CONT:
                frag.extend(data)
                if not fin:
                    continue
                data = bytes(frag)
                frag, fragging = bytearray(), False
            elif not fin:
                frag, fragging = bytearray(data), True
                continue
            return json.loads(data.decode("utf-8"))

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class GatewayIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.devices_path = Path(self.tmp.name) / "connect-devices.json"
        self.gateway = ConnectGateway(
            self.devices_path,
            chat_handler=lambda device, text: "echo:" + text)
        self.addCleanup(self.gateway.stop)
        result = self.gateway.start("127.0.0.1", port=0, allow_loopback=True,
                                    use_tls=False)
        self.port = result["port"]
        self.code = urlsplit(result["url"]).fragment.split("pair=")[1].split("&")[0]
        self.clients = []

    def client(self):
        c = _WsClient("127.0.0.1", self.port)
        self.clients.append(c)
        self.assertEqual(c.recv()["type"], "hello")
        return c

    def test_pair_chat_execute_and_revocation(self):
        # Unauthenticated chat is refused before pairing.
        c = self.client()
        c.send(protocol.build("chat", {"text": "hi"}))
        self.assertEqual(c.recv()["type"], "error")
        c.close()

        # Pair with the single-use code; token must not be on disk in plaintext.
        c = self.client()
        c.send(protocol.build("pair", {"code": self.code, "name": "Test phone"}))
        paired = c.recv()
        self.assertEqual(paired["type"], "pair_ok")
        token, device_id = paired["payload"]["token"], paired["payload"]["device_id"]
        self.assertNotIn(token, self.devices_path.read_text())

        # Same code again on a fresh connection fails.
        c2 = self.client()
        c2.send(protocol.build("pair", {"code": self.code, "name": "Again"}))
        self.assertEqual(c2.recv()["type"], "error")
        c2.close()

        # Chat round-trips through the injected handler.
        c.send(protocol.build("chat", {"text": "Capital of France?"}, "r1"))
        reply = c.recv()
        self.assertEqual(reply["type"], "chat_reply")
        self.assertEqual(reply["payload"]["text"], "echo:Capital of France?")
        self.assertEqual(reply["request_id"], "r1")

        # Execute requires control tier + approval (server-side policy).
        with self.assertRaises(PermissionError):
            self.gateway.execute(device_id, "launch_app", {"app_name": "WhatsApp"},
                                 approval_granted=True, timeout=2)
        self.gateway.set_tier(device_id, "control")
        with self.assertRaises(PermissionError):
            self.gateway.execute(device_id, "launch_app", {"app_name": "WhatsApp"},
                                 approval_granted=False, timeout=2)

        # Fake-phone responder: sends a forged RESULT first, then the real one.
        def fake_phone():
            msg = c.recv(timeout=10)
            self.assertEqual(msg["type"], "execute")
            rid = msg["request_id"]
            c.send(protocol.build("result", {"success": True, "data": {"fake": 1}}, "forged00"))
            c.send(protocol.build("result", {"success": True,
                                             "data": {"opened": msg["payload"]["action"]}}, rid))

        thread = threading.Thread(target=fake_phone, daemon=True)
        thread.start()
        result = self.gateway.execute(device_id, "launch_app",
                                      {"app_name": "WhatsApp"},
                                      approval_granted=True, timeout=10)
        thread.join(timeout=10)
        self.assertTrue(result["success"])
        self.assertEqual(result["data"], {"opened": "launch_app"})

        # Forget revokes the credential.
        self.gateway.forget(device_id)
        c3 = self.client()
        c3.send(protocol.build("auth", {"token": token}))
        self.assertEqual(c3.recv()["type"], "error")
        c3.close()
        c.close()

    def test_portal_served_over_http(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(
                ("GET /mobile HTTP/1.1\r\n"
                 f"Host: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n").encode("ascii"))
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        self.assertIn(b"200 OK", data)
        self.assertIn(b"Zeno Connect", data)
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(
                ("GET /sw.js HTTP/1.1\r\n"
                 f"Host: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n").encode("ascii"))
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        self.assertIn(b"200 OK", data)
        self.assertIn(b"zeno-connect-v1", data)

    def test_auth_with_saved_token_after_restart(self):
        c = self.client()
        c.send(protocol.build("pair", {"code": self.code, "name": "Restart phone"}))
        token = c.recv()["payload"]["token"]
        c.close()
        self.gateway.stop()
        restarted = ConnectGateway(self.devices_path,
                                   chat_handler=lambda d, t: "ok:" + t)
        self.addCleanup(restarted.stop)
        started = restarted.start("127.0.0.1", port=0, allow_loopback=True,
                                  reconnect=True, use_tls=False)
        c2 = _WsClient("127.0.0.1", started["port"])
        self.clients.append(c2)
        self.assertEqual(c2.recv()["type"], "hello")
        c2.send(protocol.build("auth", {"token": token}))
        self.assertEqual(c2.recv()["type"], "auth_ok")
        c2.close()


class CoercePolicyTests(unittest.TestCase):
    def test_numeric_coercion_and_bounds(self):
        self.assertEqual(policy.coerce_params("volume_set", {"level": "40"}),
                         {"level": 40})
        self.assertEqual(policy.coerce_params("ui_tap", {"x": "10", "y": 20.9}),
                         {"x": 10, "y": 20})
        with self.assertRaises(ValueError):
            policy.coerce_params("volume_set", {"level": 150})
        with self.assertRaises(ValueError):
            policy.coerce_params("ui_tap", {"x": "abc"})
        with self.assertRaises(ValueError):
            policy.coerce_params("ui_tap", {"x": True})


class PortalUrlTests(unittest.TestCase):
    def test_start_returns_browser_portal_url(self):
        with tempfile.TemporaryDirectory() as directory:
            gateway = ConnectGateway(Path(directory) / "devices.json")
            try:
                result = gateway.start("127.0.0.1", port=0, allow_loopback=True,
                                       use_tls=False)
                self.assertTrue(result["portal_url"].startswith("http://127.0.0.1:"))
                self.assertIn("/mobile#pair=", result["portal_url"])
                self.assertTrue(result["url"].startswith("ws://127.0.0.1:"))
            finally:
                gateway.stop()


class BrainDispatchTests(unittest.TestCase):
    def test_approved_connect_execute_runs_through_brain(self):
        from unittest.mock import patch

        from zeno import config
        from zeno.brain import Brain
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(config, "CONFIG_DIR", Path(directory) / "config"):
                memory = Memory(Path(directory) / "zeno.db")
                brain = Brain(memory)
                fake = _FakeGateway()
                brain.connect_gateway = fake
                payload = {"device_id": "dev1", "action": "launch_app",
                           "params": {"app_name": "WhatsApp"}}
                _now, approval_id = memory.request_action(
                    "connect_execute", "Run launch_app on phone?", json.dumps(payload))
                outcome = brain._decide_action(approval_id, True)
                self.assertEqual(outcome.status, "done")
                self.assertEqual(fake.calls[0][1], "launch_app")
                self.assertTrue(fake.calls[0][3])
                self.assertEqual(fake.pushed[0][1]["type"], "chat_reply")
                memory.close()

    def test_tampered_confirm_token_blocks_execution(self):
        from unittest.mock import patch

        from zeno import config
        from zeno.brain import Brain
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(config, "CONFIG_DIR", Path(directory) / "config"), \
                    patch.object(config, "DATA_DIR", Path(directory)):
                memory = Memory(Path(directory) / "zeno.db")
                brain = Brain(memory)
                fake = _FakeGateway()
                brain.connect_gateway = fake
                payload = {"device_id": "dev1", "action": "launch_app",
                           "params": {"app_name": "WhatsApp"},
                           "confirm_token": "999." + "0" * 64}
                _now, approval_id = memory.request_action(
                    "connect_execute", "Run launch_app?", json.dumps(payload))
                outcome = brain._decide_action(approval_id, True)
                self.assertEqual(outcome.status, "failed")
                self.assertEqual(fake.calls, [])
                memory.close()


if __name__ == "__main__":
    unittest.main()
