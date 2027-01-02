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
    parser.add_argument("--away", action="store_true", help="Chat-only host with isolated notes and local Ollama")
    parser.add_argument("--resume", action="store_true", help="Start with existing pairings and no new code")
    parser.add_argument("--list-away-devices",action="store_true",help="Show local Away device IDs without tokens")
    parser.add_argument("--notes-owner",help="Allow one paired Away device to access shared notes on resume")
    parser.add_argument("--notes-folder",help="Connect this host to an existing encrypted notes folder")
    args = parser.parse_args(argv)

    if (args.list_away_devices or args.notes_owner or args.notes_folder) and not args.away:
        parser.error("Shared Away settings require --away.")
    if args.away:
        if args.no_tls:
            parser.error("Away chat requires TLS.")
        from .away import AwayChat
        root = DATA_DIR / "away"
        from .registry import DeviceRegistry
        registry = DeviceRegistry(root / "devices.json")
        if args.list_away_devices:
            for device in registry.list_devices():
                print(device["id"],str(device["name"])[:64])
            return 0
        profile = None
        if args.notes_folder and not args.notes_owner:
            parser.error("Specify the paired --notes-owner device ID.")
        if args.notes_owner:
            if not args.resume or not registry.get(args.notes_owner):
                parser.error("Choose an existing Away device ID with --resume.")
            from .. import shared_notes
            from types import SimpleNamespace
            profile = SimpleNamespace(db_path=root/"notes.db")
            if args.notes_folder:
                import getpass
                if not (Path(args.notes_folder)/"zeno-notes-v1.keycheck").is_file():
                    parser.error("Wait for the encrypted folder to finish syncing first.")
                shared_notes.connect(profile,args.notes_folder,getpass.getpass("Shared notes passphrase: "))
            if not shared_notes.configured(profile):
                parser.error("Connect the existing --notes-folder on this Windows host first.")
        away = AwayChat(root / "notes.db", notes_owner=args.notes_owner, notes_profile=profile)
        gateway = ConnectGateway(root / "devices.json", chat_handler=away)
    else:
        gateway = ConnectGateway(Path(args.devices))
    try:
        result = gateway.start(args.address, port=args.port,
                               allow_loopback=args.loopback,
                               use_tls=not args.no_tls, reconnect=args.resume)
    except ImportError:
        print("QR dependency missing — install the project requirements first.")
        return 2
    except ValueError as error:
        print(f"Zeno Connect: {error}")
        return 2
    if args.resume:
        print("Listening for previously paired phones.", flush=True)
    else:
        print("Private one-time pairing link. Keep it off public logs.", flush=True)
        print(result["url"], flush=True)
        if not args.away:
            print(f"Browser portal: {result['portal_url']}", flush=True)
    if result.get("warning"):
        print(f"Warning: {result['warning']}", flush=True)
    print("Ctrl+C to stop.", flush=True)
    try:
        while True:
            if args.away:
                try:
                    away.notify_due(gateway)
                except Exception:
                    print("Away reminder check failed. Retrying shortly.", flush=True)
            time.sleep(15 if args.away else 3600)
    except KeyboardInterrupt:
        pass
    finally:
        gateway.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
