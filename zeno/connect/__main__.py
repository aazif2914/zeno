"""Run the Connect gateway standalone on this laptop:

    python -m zeno.connect [--port 8767] [--address IP] [--loopback] [--no-tls]

Binds a LAN address (or 127.0.0.1 with --loopback), prints the pairing URL
(also rendered as QR by the dashboard), and serves until Ctrl+C. Chat uses
the stateless default handler here; the dashboard wires the thread-backed
handler instead. State lives next to the other Zeno data files.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from ..config import DATA_DIR
from .server import ConnectGateway


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="zeno.connect")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--address", default=None)
    parser.add_argument("--devices", default=str(DATA_DIR / "connect-devices.json"))
    parser.add_argument("--loopback", action="store_true",
                        help="bind 127.0.0.1 (local testing instead of LAN)")
    parser.add_argument("--no-tls", action="store_true")
    args = parser.parse_args(argv)

    gateway = ConnectGateway(Path(args.devices))
    try:
        result = gateway.start(args.address, port=args.port,
                               allow_loopback=args.loopback,
                               use_tls=not args.no_tls)
    except ImportError:
        print("QR dependency missing — install the project requirements first.")
        return 2
    except ValueError as error:
        print(f"Zeno Connect: {error}")
        return 2
    print("Zeno Connect listening - pair a phone with this link or QR "
          "(dashboard shows the QR):", flush=True)
    print(result["url"], flush=True)
    print(f"Browser portal: {result['portal_url']}", flush=True)
    if result.get("warning"):
        print(f"Warning: {result['warning']}", flush=True)
    print("Ctrl+C to stop.", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        gateway.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
