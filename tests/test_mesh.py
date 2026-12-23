import tempfile
import unittest
from pathlib import Path

from zeno.connect.mesh import MeshPeer
from zeno.connect.server import ConnectGateway


class MeshTests(unittest.TestCase):
    def test_peer_task_roundtrip_and_tier_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            gw = ConnectGateway(Path(directory) / "devices.json",
                                chat_handler=lambda d, t: "echo:" + t)
            gw.mesh_handler = lambda d, p: {"ok": True,
                                            "reply": str(p.get("task") or "")[::-1]}
            result = gw.start("127.0.0.1", port=0, allow_loopback=True, use_tls=False)
            peers = []
            try:
                _rec, token = gw.registry.add("Peer PC", tier="control")
                peer = MeshPeer(result["url"], token)
                peer.connect()
                peers.append(peer)
                res = peer.task("hello mesh")
                self.assertTrue(res.get("ok"))
                self.assertEqual(res.get("reply"), "hsem olleh")

                _rec2, token2 = gw.registry.add("Chat PC", tier="chat")
                peer2 = MeshPeer(result["url"], token2)
                peer2.connect()
                peers.append(peer2)
                denied = peer2.task("do things")
                self.assertFalse(denied.get("ok"))
                self.assertIn("control tier", str(denied.get("error")))
            finally:
                for peer in peers:
                    peer.close()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
