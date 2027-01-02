"""Nonblocking preparation of local chat. No prompts, pulls, or remote endpoints."""
from __future__ import annotations

import atexit
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import requests

from . import ollama


def _available_mb():
    if sys.platform != "win32":
        return 0
    import ctypes
    # MEMORYSTATUSEX includes two DWORDs followed by eight-byte fields.
    state = (ctypes.c_ulonglong * 8)()
    state[0] = ctypes.sizeof(state)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
        return state[2] // (1024 * 1024)
    return 0


def _starter_present():
    root = Path(os.environ.get("OLLAMA_MODELS") or Path.home()/".ollama"/"models")
    return any((root / layout / "library/qwen3.5/0.8b").is_file()
               for layout in ("manifests/registry.ollama.ai", "manifests-v2/ollama.com"))


def _launch():
    """Only use an installed Windows Ollama. Never search the working directory."""
    from ..config import hidden_subprocess_kwargs
    if sys.platform != "win32":
        return None
    for env, suffix in (("LOCALAPPDATA","Programs/Ollama/ollama.exe"),
                        ("ProgramFiles","Ollama/ollama.exe")):
        folder = os.getenv(env)
        if not folder:
            continue
        binary = Path(folder)/suffix
        if binary.is_absolute() and binary.is_file():
            return subprocess.Popen([str(binary),"serve"], cwd=str(binary.parent),
                env=dict(os.environ, OLLAMA_HOST=ollama.URL.removeprefix("http://"),
                         OLLAMA_NO_CLOUD="1", OLLAMA_NUM_PARALLEL="1"),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                **hidden_subprocess_kwargs())
    return None


def _json(response):
    if response.status_code != 200:
        raise ValueError("Unexpected Ollama response")
    return response.json()


def _resident(session, model):
    data = _json(session.get(ollama.URL+"/api/ps",timeout=(1,3),allow_redirects=False))
    return any(item.get("name")==model for item in data.get("models",[]))


class LocalStart:
    def __init__(self):
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.active_model = None
        self.idle = threading.Event()
        self.idle.set()
        self.target = None
        self.state = "idle"
        self.state_model = None
        self.child = None
        self.closed = False

    def schedule(self, model, fallback=False):
        with self.lock:
            if self.closed:
                return
            next_target = (model, fallback) if model else None
            changed = next_target != self.target
            self.target = next_target
            if not self.target:
                self.state = "off"
                self.state_model = None
            elif changed:
                self.state = "checking"
                self.state_model = model
            self.changed.notify_all()
            if not self.target or not self.idle.is_set():
                return
            self._start_locked(model)

    def _start_locked(self, model):
        self.idle.clear()
        self.active_model = model
        self.state = "checking"
        self.state_model = model
        try:
            threading.Thread(target=self._worker, name="zeno-local-start", daemon=True).start()
        except RuntimeError:
            self.state = "unavailable"
            self.state_model = model
            self.active_model = None
            self.changed.notify_all()
            self.idle.set()

    def _worker(self):
        while True:
            with self.lock:
                task = self.target
                if not task:
                    self.active_model = None
                    self.state_model = None
                    self.changed.notify_all()
                    self.idle.set()
                    return
                self.active_model = task[0]
                self.state = "checking"
                self.state_model = task[0]
            try:
                state = self._prepare(task)
            except Exception:
                # Startup must never block or expose a server error to the UI.
                state = "unavailable"
            with self.lock:
                self.active_model = None
                if task == self.target:
                    self.state = state
                    self.state_model = task[0]
                    self.idle.set()
                    self.changed.notify_all()
                    return
                self.changed.notify_all()

    def _prepare(self, task):
        model, fallback = task
        if model.lower().endswith(("-cloud", ":cloud")):
            return "unsupported"
        if fallback and (model != ollama.MODEL or not _starter_present()):
            return "off"
        with requests.Session() as client:
            client.trust_env = False
            def tags():
                return _json(client.get(ollama.URL+"/api/tags",timeout=(0.6,4),allow_redirects=False))
            try:
                data = tags()
            except requests.ConnectionError:
                if fallback and _available_mb() < 1792:
                    return "low_memory"
                with self.lock:
                    if self.target != task or self.closed:
                        return "off"
                    self.state = "starting"
                    if self.child is None or self.child.poll() is not None:
                        self.child = _launch()
                    if self.child is None:
                        return "offline"
                deadline = time.monotonic()+40
                while time.monotonic()<deadline and self.target == task:
                    try:
                        data = tags()
                        break
                    except (requests.ConnectionError,requests.Timeout):
                        time.sleep(.25)
                else:
                    return "offline"
            if not any(item.get("name")==model and not item.get("remote_host")
                       for item in data.get("models",[])):
                return "missing"
            if _resident(client,model):
                return "ready"
            if fallback and _available_mb() < 1792:
                return "low_memory"
            info = _json(client.post(ollama.URL+"/api/show",json={"model":model},
                                     timeout=(1,8),allow_redirects=False))
            if info.get("remote_host") or "completion" not in info.get("capabilities",[]):
                return "unsupported"
            with self.lock:
                if self.target != task or self.closed:
                    return "off"
                self.state = "loading"
            _json(client.post(ollama.URL+"/api/chat",
                  json={"model":model,"messages":[],"stream":False,"think":False,
                        "keep_alive":ollama.KEEP_ALIVE,"options":{"num_ctx":ollama.CONTEXT_SIZE}},
                  timeout=(1.5,55),allow_redirects=False))
            return "ready" if _resident(client,model) else "unavailable"

    def wait(self, model):
        from .base import request_timeout
        with self.changed:
            return self.changed.wait_for(
                lambda: self.closed or self.active_model != model
                or not self.target or self.target[0] != model,
                request_timeout(30),
            )

    def recover(self, model):
        """Only recheck service availability before sending any user data."""
        from .base import request_timeout
        with self.changed:
            if not self.target or self.target[0] != model or self.closed:
                return False
            if self.idle.is_set():
                self._start_locked(model)
            self.changed.wait_for(
                lambda: self.closed or self.idle.is_set()
                or not self.target or self.target[0] != model,
                request_timeout(30),
            )
            return bool(
                not self.closed
                and self.target
                and self.target[0] == model
                and self.idle.is_set()
                and self.state_model == model
                and self.state == "ready"
            )

    def close(self):
        with self.lock:
            self.closed = True
            self.target = None
            self.changed.notify_all()
            child = self.child
        if child and child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=4)
            except (OSError,subprocess.TimeoutExpired):
                pass


startup = LocalStart()
atexit.register(startup.close)
