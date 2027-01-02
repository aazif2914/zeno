"""Exercise the actual Windows bundle using an empty, disposable installed profile."""
from contextlib import contextmanager
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import wave


@contextmanager
def dashboard(app, profile):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {key: value for key, value in os.environ.items() if key.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
        "TEMP", "TMP", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
    }}
    env.update(USERPROFILE=str(profile), LOCALAPPDATA=str(profile / "Local"),
               APPDATA=str(profile / "Roaming"), HF_HUB_OFFLINE="1", OLLAMA_NO_CLOUD="1",
               HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
               NO_PROXY="localhost,127.0.0.1", ZENO_SKIP_STAR_NOTICE="1")
    process = subprocess.Popen([str(app / "Zeno.exe"), "dashboard", str(port)],
                               cwd=app, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(120):
            if process.poll() is not None:
                raise RuntimeError(f"Zeno exited with {process.returncode}")
            try:
                with urlopen(base, timeout=3) as page:
                    match = re.search(r'name="zeno-token" content="([^"]+)"', page.read().decode())
                if match:
                    break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("Zeno dashboard did not start")

        def api(route="", body=None):
            data = None if body is None else json.dumps(body).encode()
            req = Request(base + "/api/voice" + route, data=data,
                          headers={"Origin": base, "X-Zeno-Token": match[1],
                                   "Content-Type": "application/json"})
            with urlopen(req, timeout=90) as response:
                return json.load(response)
        yield api
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=15)


def preview(api, voice):
    result = api("/preview", {})
    if result.get("engine") != "kokoro-neural":
        raise RuntimeError(f"Expected Kokoro for {voice}, got {result.get('engine')}")
    with wave.open(io.BytesIO(base64.b64decode(result["wav_b64"]))) as audio:
        frames = audio.readframes(audio.getnframes())
        seconds = audio.getnframes() / audio.getframerate()
        if seconds < 0.2 or len(set(frames)) < 24:
            raise RuntimeError(f"Empty or silent preview for {voice}")
    print(f"{voice}: Kokoro, {seconds:.2f}s audio", flush=True)
    return hashlib.sha256(frames).digest()


def check(bundle):
    with tempfile.TemporaryDirectory(prefix="Zeno speech test ") as folder:
        profile = Path(folder)
        install = profile / "Local/Programs/Zeno"
        app = install / "versions/test"
        app.mkdir(parents=True)
        shutil.copy2(bundle / "Zeno.exe", app)
        shutil.copytree(bundle / "_internal", app / "_internal")
        (install / "install.marker").write_text("Zeno")
        (install / "config").mkdir()
        settings = {"companion": {"mic_enabled": False, "always_listening": False,
                                 "voice_replies": False, "screen_watch_opt_in": False}}
        (install / "config/config.json").write_text(json.dumps(settings))
        with dashboard(app, profile) as api:
            status = api()
            if not status["kokoro_ready"] or not status["kokoro_preferred"]:
                raise RuntimeError("No working Kokoro default on first launch")
            first = status["kokoro_voice"]
            voices = {v["id"] for v in status["kokoro_voices"] if v["ready"]}
            if len(voices) < 9 or first not in voices:
                raise RuntimeError("Incomplete offline voice catalog")
            hashes = {preview(api, first)}
            api("/settings", {"private": True})
            for voice in sorted(voices - {first}):
                api("/settings", {"voice": voice})
                hashes.add(preview(api, voice))
            if len(hashes) != len(voices):
                raise RuntimeError("Duplicate voice audio")
        with dashboard(app, profile) as api:
            saved = api()
            if not saved["private_voice"] or saved["kokoro_voice"] != voice or not saved["kokoro_ready"]:
                raise RuntimeError("Voice settings lost after restarting")
            if (install / "data/kokoro_models").exists() or (app / "data/kokoro_models").exists():
                raise RuntimeError("Expected bundled assets without a user model directory")
        print(f"Verified {len(voices)} unique offline previews and restart")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
