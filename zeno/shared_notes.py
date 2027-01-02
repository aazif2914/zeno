"""Opt-in, encrypted personal notes in an existing folder replicated by the user."""
import json
from pathlib import Path
import os
import re
import time
import uuid
from tempfile import NamedTemporaryFile
from threading import RLock

from .local_secret import protect, reveal
from .private_text import mask_secrets
from .mail_conversation import result

_LOCK = RLock()
_FILE = re.compile(r"zeno-note-[0-9a-f]{32}\.bin")
_COMMAND = re.compile(r"(?:remember across devices that |share note |show (?:my )?shared notes|"
                      r"(?:correct|forget) shared note |(?:search|find) shared notes(?: for)?\b|"
                      r"what do you remember about .+ across devices[?.!]*$)", re.I)


def _settings(memory):
    return memory.db_path.parent / "shared-notes.dat"


def configured(memory):
    return _settings(memory).is_file()


def _write(path, payload):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(payload)
    try:
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def connect(memory, folder, password):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from .workspace_sync import _folder
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValueError("Choose a separate sync passphrase of 12 to 256 characters.")
    root = _folder(folder)
    if root == memory.db_path.parent.resolve():
        raise ValueError("Choose a separate folder for encrypted sync.")
    with _LOCK:
        marker = root / "zeno-notes-v1.keycheck"
        creating = not marker.exists()
        if not creating and (marker.is_symlink() or marker.stat().st_size != 60):
            raise ValueError("This folder has a damaged key check.")
        data = os.urandom(28) if creating else marker.read_bytes()
        key = Scrypt(salt=data[:16], length=32, n=2**15, r=8, p=1).derive(password.encode())
        expected = data[:28] + AESGCM(key).encrypt(data[16:28], b"Zeno shared v1.0", None)
        if creating:
            if any(root.glob("zeno-note-*.bin")):
                raise ValueError("Wait for the existing key check to sync before connecting.")
            with marker.open("xb") as out:
                out.write(expected)
        elif data != expected:
            raise ValueError("Incorrect passphrase. No settings changed.")
        _write(_settings(memory), protect(json.dumps([str(root),key.hex(),expected.hex()]).encode()))
    return "Shared notes enabled. Only notes explicitly shared are included."


def disconnect(memory):
    with _LOCK:
        _settings(memory).unlink(missing_ok=True)
    return "Disconnected. Existing encrypted files remain in your folder."


def _open(memory):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    folder, secret, expected = json.loads(reveal(_settings(memory).read_bytes()))
    root = Path(folder)
    marker = root / "zeno-notes-v1.keycheck"
    if marker.is_symlink() or marker.stat().st_size != 60 or marker.read_bytes().hex() != expected:
        raise ValueError("Sync folder is unavailable or has changed.")
    return root, AESGCM(bytes.fromhex(secret))


def _load(root, cipher):
    from cryptography.exceptions import InvalidTag
    rows, errors = [], 0
    for path in root.glob("zeno-note-*.bin"):
        if len(rows) + errors >= 200:
            raise ValueError("Sync limit reached. Archive older notes first.")
        try:
            if not _FILE.fullmatch(path.name) or path.is_symlink() or path.stat().st_size > 4096:
                raise ValueError
            raw = path.read_bytes()
            when, text = json.loads(cipher.decrypt(raw[:12], raw[12:], path.name.encode()))
            if (type(when) is not int or not isinstance(text,str) or not 1 <= len(text) <= 400
                    or mask_secrets(text) != text):
                raise ValueError
            rows.append((when, path.name, text))
        except (ValueError, TypeError, InvalidTag, OSError):
            errors += 1
    return sorted(rows, reverse=True), errors


def handle(memory, text, *, phone=False):
    if not _COMMAND.match(text):
        return None
    def reply(message, status="done", **kwargs):
        return result(message, status, operation="memory.shared", **kwargs)
    try:
        with _LOCK:
            if not configured(memory):
                return reply("Use Extensions to connect an encrypted notes folder first.", "clarify")
            root, cipher = _open(memory)
            rows, errors = _load(root, cipher)
            m = re.fullmatch(r"(?:remember across devices that|share note) (.{1,400})", text, re.I)
            edit = re.fullmatch(r"correct shared note ([0-9a-f]{8}) to (.{1,400})", text, re.I)
            if m or edit:
                from .conversation import private_input
                value = (edit[2] if edit else m[1]).strip()
                if not value or private_input(value) or mask_secrets(value) != value:
                    return reply("Leave passwords and credentials out of shared notes.", "failed")
                if edit:
                    if phone:
                        return reply("Correct shared notes on your PC.", "failed")
                    names = [n for _, n, _ in rows if n[10:18] == edit[1].lower()]
                    if len(names) != 1 or errors:
                        return reply("Check sync and choose a verified ID from shared notes.", "clarify")
                elif len(rows)+errors >= 199:
                    return reply("Archive some shared notes first.", "failed")
                if any(value == row[2] for row in rows):
                    return reply("That note is already in your shared folder.")
                name = names[0] if edit else "zeno-note-" + uuid.uuid4().hex + ".bin"
                nonce = os.urandom(12)
                body = json.dumps([time.time_ns(), value], ensure_ascii=False).encode()
                _write(root / name, nonce + cipher.encrypt(nonce, body, name.encode()))
                if edit:
                    return reply("Corrected the encrypted note. Your sync app handles delivery.")
                return reply("Saved to the encrypted folder. Your sync app handles delivery.")
            drop = re.fullmatch("forget shared note ([0-9a-f]{8})", text, re.I)
            if drop and not phone:
                names = [n for _,n,_ in rows if n[10:18] == drop[1].lower()]
                if len(names) != 1:
                    return reply("Choose the exact ID shown in shared notes.", "clarify")
                (root / names[0]).unlink()
                return reply("Removed that note from the sync folder.")
            query = re.fullmatch(r"(?:search|find) shared notes(?: for)? (.{1,100})",text,re.I)
            query = query or re.fullmatch(r"what do you remember about (.{1,100}) across devices[?.!]*",text,re.I)
            if query or re.fullmatch("show (?:my )?shared notes[?.!]?", text, re.I):
                if query:
                    needle=query[1].strip(" .?!").casefold()
                    if not needle:
                        return reply("Give a search phrase after 'find shared notes for'.","clarify")
                    rows = [r for r in rows if needle in r[2].casefold()]
                summary = f"{len(rows)} shared note{'s' if len(rows)!=1 else ''}. Showing up to 20."
                if errors:
                    summary += f" {errors} files could not be verified."
                return reply("\n".join([summary,*[n[10:18]+" · "+v for _,n,v in rows[:20]]]),
                             "partial" if errors else "done", count=len(rows), spoken=summary)
            return reply("Try 'share note Buy milk' or 'show shared notes'.", "clarify")
    except Exception:
        return reply("I couldn't access your encrypted folder. Check sync settings.", "failed")


def requested(text):
    return bool(_COMMAND.match(text))
