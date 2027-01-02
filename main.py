#!/usr/bin/env python3
"""ZENO entry point: interactive chat, one-shot commands, dashboard, scheduler."""
from __future__ import annotations

import sys

from zeno import __version__
from zeno.brain import HELP, Brain
from zeno.conversation import run_turn
from zeno.profiles import open_workspace_memory


def _star_notice_once() -> None:
    """One-time REPL star notice (dashboard has the 10-second bar version)."""
    import json as _json
    import os as _os

    if _os.environ.get("ZENO_SKIP_STAR_NOTICE"):
        return
    from zeno.config import DATA_DIR as _DD

    stamp = _DD / "star_notice_seen.json"
    try:
        if stamp.exists():
            return
        _DD.mkdir(parents=True, exist_ok=True)
        stamp.write_text(_json.dumps({"seen_at": "repl"}), encoding="utf-8")
        print("⭐ Enjoying ZENO? Star it on GitHub: "
              "https://github.com/aazif2914/zeno (shown once; "
              "the dashboard keeps its own 10-second star bar).")
    except Exception:
        pass


def repl(brain: Brain) -> int:
    print("=" * 62)
    print(f"  ZENO v{__version__}  ·  personal agent online")
    print("  Type `help` for commands · `voice on` to hear replies · Ctrl+C to exit")
    print("=" * 62)
    _star_notice_once()
    while True:
        try:
            line = input("\nYou › ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nI’ll be here.")
            return 0
        if line.lower() in ("exit", "quit"):
            print("I’ll be here.")
            return 0
        try:
            turn = run_turn(brain, line, "terminal")
            reply = turn["reply"]
            print(reply)
            # Spoken replies (free TTS + warp) when voice is on; never for voice commands themselves.
            if brain.voice_on and not line.lower().startswith("voice"):
                from zeno.voice import speak as voice_speak

                short = " ".join((turn.get("spoken_reply") or reply).split())
                voice_speak(short, brain.voice_profile)
        except Exception as e:  # noqa: BLE001 - keep the agent alive
            print(f"Boss, that hit a snag: {e}")


def _maybe_greet(brain: Brain) -> None:
    try:
        from zeno.config import load_settings
        from zeno.ears import _should_speak
        if load_settings().get("boot_greeting", True) and _should_speak(brain):
            import threading as _th

            def _greet():
                try:
                    from zeno.ears import _speak_reply
                    from zeno.initiative import welcome

                    message = welcome(brain.memory)
                    _speak_reply(brain, f"{message['title']} {message['detail']}")
                except Exception:
                    pass
            _th.Thread(target=_greet, daemon=True).start()
    except Exception:
        pass


def _launch_desktop(brain: Brain, args: list) -> int:
    """One-window desktop app (default launch). `--browser` / ZENO_DESKTOP=0
    keeps the classic browser dashboard; `--no-scheduler` skips background jobs."""
    import os as _os

    _start_companion(brain)
    _maybe_greet(brain)
    if "--browser" in args or _os.environ.get("ZENO_DESKTOP") == "0":
        from zeno.dashboard import serve

        serve(brain, port=8765)
        return 0
    from zeno.desktop import run_desktop

    return run_desktop(brain, start_scheduler="--no-scheduler" not in args)


def _start_companion(brain: Brain) -> None:
    """Always-listening companion ears when the config enables it."""
    try:
        from zeno.companion import ensure_started
        from zeno.ears import warm_recognizer
        from zeno.voice import warm as _warm_voice

        warm_recognizer()
        _warm_voice()
        result = ensure_started(brain)
        print(f"[companion] {result.get('detail', 'status unknown')}")
    except Exception as exc:  # noqa: BLE001 - never block the app window
        print(f"[companion] unavailable: {exc}")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if next((arg for arg in argv if arg != "--voice"), "app") in ("app","desktop","dashboard","service","chat"):
        try:
            from zeno.providers.ollama import preload_preferred
            preload_preferred()
        except Exception:
            pass  # Local preparation is optional. Continue opening the workspace.
    brain = Brain(open_workspace_memory())
    brain.memory.recover_workflows()
    if "--voice" in argv:
        brain.voice_on = True
        argv = [a for a in argv if a != "--voice"]
    if not argv or argv[0] in ("app", "desktop"):
        return _launch_desktop(brain, argv[1:] if argv else [])
    if argv and argv[0] == "dashboard":
        from zeno.dashboard import serve

        _start_companion(brain)
        port = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 8765
        serve(brain, port=port)
        return 0
    if argv and argv[0] == "daemon":
        from zeno.scheduler import daemon

        daemon(brain.memory, interval_s=60, brain=brain)
        return 0
    if argv and argv[0] == "service":
        # Autostart target: dashboard (background thread) + scheduler loop.
        from zeno.dashboard import serve_async
        from zeno.scheduler import daemon

        server = serve_async(brain, port=8765)
        print("ZENO service online: dashboard http://127.0.0.1:8765 + scheduler.")
        _start_companion(brain)
        _maybe_greet(brain)
        try:
            daemon(brain.memory, interval_s=60, brain=brain)
        except KeyboardInterrupt:
            server.shutdown()
        return 0
    if argv and argv[0] == "chat":
        return repl(brain)
    if argv:
        print(run_turn(brain, " ".join(argv), "terminal")["reply"])
        return 0
    return repl(brain)


if __name__ == "__main__":
    raise SystemExit(main())
