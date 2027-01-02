"""Local SQLite memory: sourced facts, knowledge items, watchers,
approval queue, automation jobs, audit log. Stdlib only.

Every fact carries its source (URL, file, screen, or Boss) + timestamp so
answers can cite it and the grounding verifier can check against it.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR, ROOT
from .conversation import private_input, redact_command, redact_reply
from .persona import companion_detail, profile_fact_value


def _process_alive(pid: int) -> bool:
    """Treat permission failures as live until the bounded tool lease expires."""
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE, no write access
        if not handle:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER for absent PID
        try:
            return kernel.WaitForSingleObject(handle, 0) != 0
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # POSIX existence check only
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        return True
    return True

_PROFILE_SOURCE = "companion profile"
_VISIBLE_FACT = (
    "NOT (topic='user-profile' AND source GLOB 'chat #[0-9]*' "
    "AND companion_topic(text) IN (SELECT topic FROM companion_profile_state))"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS supplier_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, supplier TEXT NOT NULL,
    sku TEXT NOT NULL, qty TEXT NOT NULL, unit_cost TEXT NOT NULL, currency TEXT NOT NULL,
    due TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS supplier_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES supplier_orders(id),
    vendor TEXT NOT NULL, kind TEXT NOT NULL, reference TEXT NOT NULL,
    qty TEXT NOT NULL, total TEXT NOT NULL, approval_id INTEGER NOT NULL UNIQUE,
    created_at REAL NOT NULL, UNIQUE(vendor,kind,reference)
);
CREATE TABLE IF NOT EXISTS operator_state (
    id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS operation_checks (
    operation TEXT PRIMARY KEY, checked INTEGER NOT NULL, succeeded INTEGER,
    status TEXT NOT NULL, elapsed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS business_brief (
    id INTEGER PRIMARY KEY CHECK (id=1), revision INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_watch (
    id INTEGER PRIMARY KEY CHECK (id=1), revision INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mailbox_watch (
    id INTEGER PRIMARY KEY CHECK (id=1), revision INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_requests (
    request_id TEXT PRIMARY KEY, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_request_age ON chat_requests(created_at);
CREATE TABLE IF NOT EXISTS workspace_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    saved_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS workspace_kind ON workspace_items(kind,saved_at);
CREATE TABLE IF NOT EXISTS route_experience (
    route TEXT NOT NULL, outcome TEXT NOT NULL, attempts INTEGER NOT NULL,
    last_ms INTEGER NOT NULL, last_seen REAL NOT NULL, PRIMARY KEY(route,outcome)
);
CREATE TABLE IF NOT EXISTS app_usage_settings (
  id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0, last_slot INTEGER NOT NULL DEFAULT -1
);
CREATE TABLE IF NOT EXISTS app_usage_daily (
  day TEXT NOT NULL, app TEXT NOT NULL, seconds INTEGER NOT NULL,
  PRIMARY KEY(day,app)
);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'boss',
    topic TEXT NOT NULL DEFAULT '',
    hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_profile_state (
    topic TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS knowledge (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    external_id TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    UNIQUE(platform, external_id)
);
CREATE TABLE IF NOT EXISTS conversation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    reply TEXT NOT NULL,
    channel TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_session (
    id INTEGER PRIMARY KEY CHECK (id=1),
    thread_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS conversation_threads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS watchers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    target TEXT NOT NULL,
    cadence_seconds INTEGER NOT NULL DEFAULT 86400,
    cap_per_run INTEGER NOT NULL DEFAULT 10,
    approved INTEGER NOT NULL DEFAULT 0,
    last_run REAL NOT NULL DEFAULT 0,
    UNIQUE(platform, target)
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    decided_at REAL
);
CREATE TABLE IF NOT EXISTS desktop_progress (
    approval_id INTEGER PRIMARY KEY, step INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS desktop_lessons (
    workspace TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL,
    button TEXT NOT NULL,
    PRIMARY KEY (workspace, scope)
);
CREATE TABLE IF NOT EXISTS procedure_epochs (workspace TEXT PRIMARY KEY, generation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assistant_identity (
    workspace TEXT PRIMARY KEY, revision INTEGER NOT NULL, settings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_owners (
    approval_id INTEGER PRIMARY KEY, pid INTEGER NOT NULL, session TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS personal_tools (
    workspace TEXT NOT NULL, name TEXT NOT NULL, spec TEXT NOT NULL,
    PRIMARY KEY (workspace,name)
);
CREATE TABLE IF NOT EXISTS desktop_procedures (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT UNIQUE NOT NULL,
    workspace TEXT NOT NULL, app_version TEXT NOT NULL, revision TEXT NOT NULL,
    enabled INTEGER NOT NULL, prior_label TEXT NOT NULL, failed_button TEXT NOT NULL,
    steps TEXT NOT NULL, report TEXT NOT NULL, last_approval INTEGER NOT NULL,
    verified_at REAL NOT NULL, successes INTEGER NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    task_type TEXT NOT NULL DEFAULT 'windows.buttons'
);
CREATE TABLE IF NOT EXISTS approval_results (
    approval_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL,
    output TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sheet_writes (
    approval_id INTEGER PRIMARY KEY, target TEXT NOT NULL, expected TEXT NOT NULL,
    staged_name TEXT NOT NULL, staged_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_assignments (
    approval_id INTEGER PRIMARY KEY,
    case_key TEXT NOT NULL,
    role TEXT NOT NULL,
    operation TEXT NOT NULL,
    expires INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    artifact TEXT,
    closed_at INTEGER
);
CREATE INDEX IF NOT EXISTS assignment_case ON agent_assignments(case_key,approval_id);
CREATE TABLE IF NOT EXISTS phone_approval_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approval_id INTEGER NOT NULL,
    queued_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    stage TEXT NOT NULL DEFAULT 'queued',
    received_at REAL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    every_seconds INTEGER NOT NULL DEFAULT 3600,
    last_run REAL NOT NULL DEFAULT 0,
    local_time TEXT NOT NULL DEFAULT '',
    days_mask INTEGER NOT NULL DEFAULT 127,
    enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS objectives (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    report TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS objective_plans (
    objective_id INTEGER PRIMARY KEY, payloads TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS objective_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    agent_id TEXT NOT NULL,
    title TEXT NOT NULL,
    command TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'auto',
    approval_kind TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    output TEXT NOT NULL DEFAULT '',
    approval_id INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""

_CONVERSATION_STOP_WORDS = set("""
    about again also been boss can could did does from have here just like
    look make mine more must only please said say should show tell than that
    them then there these they thing this those time told very want was were
    what when where which who why will with would you your know remember
    recall need take think mention mentioned something and the for are but
""".split())


def _process_alive(pid: int) -> bool:
    import sys
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() != 87  # Access denied is inconclusive.
        try:
            kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            return kernel.WaitForSingleObject(handle, 0) != 0
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _hash(text: str, source: str) -> str:
    return hashlib.sha256(f"{source}\x00{text.strip().lower()}".encode()).hexdigest()[:32]


def _companion_topic(text: str) -> str:
    detail = companion_detail(text)
    return detail[0] if detail else ""


def _workspace_database() -> Path:
    """Keep desktop builds from creating a new memory database on every update."""
    import sys

    if not getattr(sys, "frozen", False):
        return DATA_DIR / "zeno.db"
    for root in ROOT.parents:
        if (root / "main.py").is_file() and (root / "zeno" / "memory.py").is_file():
            return root / "data" / "zeno.db"
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "Zeno" / "data" / "zeno.db"
    return Path.home() / ".local" / "share" / "zeno" / "zeno.db"


def _carry_over_database(destination: Path) -> None:
    if destination.exists():
        return
    # Use SQLite backup so a previous process's committed WAL data is included.
    for candidate in (DATA_DIR / "zeno.db", DATA_DIR / "aurelius.db"):
        if candidate == destination or not candidate.is_file():
            continue
        with closing(sqlite3.connect(candidate.resolve().as_uri() + "?mode=ro", uri=True)) as source, \
                closing(sqlite3.connect(destination)) as target:
            source.backup(target)
        return


class Memory:
    def __init__(self, db_path: Path | None = None, *, profile_root: Path | None = None,
                 workspace_slug: str = "default"):
        self.db_path = db_path if db_path is not None else _workspace_database()
        self.profile_root = profile_root if profile_root is not None else (
            self.db_path.parent if str(self.db_path) != ":memory:" else None)
        self.workspace_slug = workspace_slug
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path is None:
            _carry_over_database(self.db_path)
        # check_same_thread=False + RLock (below) lets the threaded dashboard
        # share this connection safely; every public method is serialized.
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        try:
            self._initialize()
        except BaseException:
            self.conn.close()
            raise

    def _initialize(self):
        self.conn.row_factory = sqlite3.Row
        if str(self.db_path) != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)
        fact_columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(facts)")}
        for column, declaration in (("pinned", "INTEGER NOT NULL DEFAULT 0"), ("origin", "TEXT NOT NULL DEFAULT ''")):
            if column not in fact_columns:
                try:
                    self.conn.execute(f"ALTER TABLE facts ADD COLUMN {column} {declaration}")
                except sqlite3.OperationalError:
                    if column not in {row["name"] for row in self.conn.execute("PRAGMA table_info(facts)")}:
                        raise
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(conversation)")}
        for column, declaration in (
            ("thread_id", "INTEGER NOT NULL DEFAULT 0"),
            ("status", "TEXT NOT NULL DEFAULT ''"),
            ("approval_id", "INTEGER NOT NULL DEFAULT 0"),
            ("attachment_names", "TEXT NOT NULL DEFAULT '[]'"),
        ):
            if column not in columns:
                try:
                    self.conn.execute(f"ALTER TABLE conversation ADD COLUMN {column} {declaration}")
                except sqlite3.OperationalError:
                    current = {row["name"] for row in self.conn.execute("PRAGMA table_info(conversation)")}
                    if column not in current:
                        raise
        self.conn.execute("CREATE INDEX IF NOT EXISTS conversation_thread_turns ON conversation(thread_id, id)")
        if "pinned_model" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(conversation_threads)")}:
            try:
                self.conn.execute("ALTER TABLE conversation_threads ADD COLUMN pinned_model TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                if "pinned_model" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(conversation_threads)")}:
                    raise
        if "local_time" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(jobs)")}:
            try:
                self.conn.execute("ALTER TABLE jobs ADD COLUMN local_time TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                if "local_time" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(jobs)")}:
                    raise
        if "days_mask" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(jobs)")}:
            try:
                self.conn.execute("ALTER TABLE jobs ADD COLUMN days_mask INTEGER NOT NULL DEFAULT 127")
            except sqlite3.OperationalError:
                if "days_mask" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(jobs)")}:
                    raise
        if "owner_pid" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(objectives)")}:
            try:
                self.conn.execute("ALTER TABLE objectives ADD COLUMN owner_pid INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                if "owner_pid" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(objectives)")}:
                    raise
        if "task_type" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(desktop_procedures)")}:
            try:
                self.conn.execute("ALTER TABLE desktop_procedures ADD COLUMN task_type TEXT NOT NULL DEFAULT 'windows.buttons'")
            except sqlite3.OperationalError:
                if "task_type" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(desktop_procedures)")}:
                    raise
        if "workspace" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(desktop_lessons)")}:
            with self.conn:
                self.conn.execute("BEGIN IMMEDIATE")
                if "workspace" not in {row["name"] for row in self.conn.execute("PRAGMA table_info(desktop_lessons)")}:
                    self.conn.execute(
                        "CREATE TABLE desktop_lessons_new ("
                        "workspace TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL, button TEXT NOT NULL, "
                        "PRIMARY KEY (workspace, scope))"
                    )
                    self.conn.execute(
                        "INSERT INTO desktop_lessons_new(workspace, scope, button) "
                        "SELECT '', scope, button FROM desktop_lessons"
                    )
                    self.conn.execute("DROP TABLE desktop_lessons")
                    self.conn.execute("ALTER TABLE desktop_lessons_new RENAME TO desktop_lessons")
        self._redact_legacy_commands()
        self.conn.create_function("companion_topic", 1, _companion_topic)
        self.conn.execute("INSERT OR IGNORE INTO companion_profile_state SELECT topic FROM facts WHERE source=?",
                          (_PROFILE_SOURCE,))
        self.conn.commit()
        self._lock = threading.RLock()
        self._session = uuid.uuid4().hex
        self._recover_tools()
        for _name, _attr in type(self).__dict__.items():
            if _name.startswith("_") or _name == "close" or not callable(_attr):
                continue
            _fn = getattr(self, _name)

            def _wrap(fn=_fn):
                def inner(*a, **k):
                    with self._lock:
                        return fn(*a, **k)
                return inner

            setattr(self, _name, _wrap())

    def _redact_legacy_commands(self) -> None:
        self.conn.execute("PRAGMA secure_delete = ON")
        self.conn.create_function("redact_command", 1, redact_command)
        self.conn.create_function("redact_reply", 2, redact_reply)
        self.conn.create_function("private_input", 1, private_input)
        self.conn.execute(
            "UPDATE conversation SET reply=redact_reply(text, reply), text=redact_command(text) "
            "WHERE text <> redact_command(text)"
        )
        self.conn.execute("UPDATE audit SET detail=redact_command(detail) WHERE detail <> redact_command(detail)")
        self.conn.execute("UPDATE conversation_threads SET title=redact_command(title) WHERE title<>redact_command(title)")
        cursor = self.conn.execute("SELECT id,text,source,topic,pinned,created_at FROM facts")
        # Materialize the changed rows before updating the same table.
        pending = []
        for row in cursor:
            fields = tuple(redact_command(row[name]) for name in ("text", "source", "topic"))
            if fields != (row["text"], row["source"], row["topic"]):
                pending.append((row, fields))
        for row, (text, source, topic) in pending:
            digest = _hash(text, source)
            existing = self.conn.execute("SELECT id FROM facts WHERE hash=? AND id<>?",
                                         (digest, row["id"])).fetchone()
            if existing:
                self.conn.execute("UPDATE facts SET pinned=max(pinned,?), created_at=max(created_at,?) WHERE id=?",
                                  (row["pinned"], row["created_at"], existing["id"]))
                self.conn.execute("DELETE FROM facts WHERE id=?", (row["id"],))
            else:
                self.conn.execute("UPDATE facts SET text=?,source=?,topic=?,hash=? WHERE id=?",
                                  (text, source, topic, digest, row["id"]))

    def consume_tool_slot(self, tool: str, interval: float) -> bool:
        now = time.time()
        with self.conn:
            self.conn.execute("CREATE TABLE IF NOT EXISTS tool_rate (tool TEXT PRIMARY KEY, used REAL NOT NULL)")
            used = self.conn.execute(
                "INSERT INTO tool_rate VALUES (?,?) ON CONFLICT(tool) DO UPDATE SET used=excluded.used "
                "WHERE tool_rate.used<=excluded.used-? OR tool_rate.used>excluded.used",
                (tool, now, interval),
            )
        return bool(used.rowcount)

    def assistant_identity(self):
        from .assistant_identity import defaults
        import json
        row = self.conn.execute("SELECT revision, settings FROM assistant_identity WHERE workspace=?",
                                (self.workspace_slug,)).fetchone()
        if not row:
            return defaults()
        return dict(json.loads(row[1]), revision=row[0])

    def save_assistant_identity(self, body):
        from .assistant_identity import validate
        import json
        revision, settings = validate(body)
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            if self.assistant_identity()["revision"] != revision:
                raise ValueError("Settings changed. Reopen Settings before saving.")
            self.conn.execute("INSERT OR REPLACE INTO assistant_identity VALUES(?,?,?)",
                              (self.workspace_slug, revision + 1, json.dumps(settings)))
        return dict(settings, revision=revision + 1)

    def workspace_items(self, kind: str) -> list[dict]:
        return [dict(row) for row in self.conn.execute(
            "SELECT * FROM workspace_items WHERE kind=? ORDER BY saved_at DESC, id LIMIT 100", (kind,)
        )]

    def workspace_item(self, kind: str, id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM workspace_items WHERE kind=? AND id=?", (kind, id)).fetchone()
        return dict(row) if row else None

    def save_workspace_item(self, kind: str, name: str, value: str, id: str = "") -> dict:
        if id and self.workspace_item(kind, id) is None:
            raise ValueError("This saved item no longer exists.")
        id = id or uuid.uuid4().hex
        with self.conn:
            if kind == "alias":
                self.conn.execute("DELETE FROM workspace_items WHERE kind='alias' AND lower(name)=lower(?) AND id<>?",
                                  (name, id))
            self.conn.execute(
                "INSERT INTO workspace_items VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "name=excluded.name,value=excluded.value,saved_at=excluded.saved_at", (id, kind, name, value, time.time())
            )
            if kind == "clip":
                self.conn.execute("DELETE FROM workspace_items WHERE kind='clip' AND id NOT IN "
                                  "(SELECT id FROM workspace_items WHERE kind='clip' ORDER BY saved_at DESC, id LIMIT 30)")
        return self.workspace_item(kind, id)

    def remove_workspace_item(self, kind: str, id: str) -> bool:
        with self.conn:
            result = self.conn.execute("DELETE FROM workspace_items WHERE kind=? AND id=?", (kind, id))
        return bool(result.rowcount)

    def resolve_app_alias(self, name: str) -> str:
        row = self.conn.execute("SELECT value FROM workspace_items WHERE kind='alias' AND lower(name)=lower(?)",
                                (name,)).fetchone()
        return row[0] if row else name

    def merge_sync_items(self, items: list, profile: list) -> dict:
        added = skipped = 0
        with self.conn:
            for kind, name, value in items:
                existing = self.conn.execute(
                    "SELECT value FROM workspace_items WHERE kind=? AND lower(name)=lower(?)", (kind, name)
                ).fetchone()
                if existing is not None:
                    skipped += 1
                    continue
                self.conn.execute("INSERT INTO workspace_items VALUES (?,?,?,?,?)",
                                  (uuid.uuid4().hex, kind, name, value, time.time()))
                added += 1
            for topic, value in profile:
                text = f"My {topic} is {value}."
                if redact_command(value) != value or redact_command(text) != text:
                    skipped += 1
                    continue
                if not self._mark_profile_topic(topic):
                    skipped += 1
                    continue
                self._write_companion_detail(topic, text, "Workspace import")
                added += 1
        return {"added": added, "skipped": skipped}

    # -- facts ------------------------------------------------------------
    @staticmethod
    def _single_valued_user_prefix(text: str) -> str | None:
        low = text.strip().lower()
        for pat, key in (
            (r"^i live in\b", "live_in"),
            (r"^(?:i am|i['’]m)(?: \d{1,3}\s*(?:years old|yo))? (?:from|based in)\b", "from_place"),
            (r"^(?:my age is|(?:i am|i['’]m) \d{1,3}\s*(?:years old|yo))\b", "age"),
            (r"^my name(?:'s|’s| is)\b", "name"),
            (r"^i (?:now )?(?:prefer|like|want) (?:short|concise|detailed|thorough) (?:answers|replies|responses)\b", "answer_length"),
        ):
            if re.match(pat, low):
                return key
        return None

    def remember(self, text: str, source: str = "boss", topic: str = "") -> int:
        text = " ".join(redact_command(text or "").split())
        source, topic = redact_command(source), redact_command(topic)
        if not text:
            return -1
        if topic == "user-profile" and source.startswith("chat #"):
            existing = self.conn.execute(
                "SELECT id FROM facts WHERE topic='user-profile' AND source GLOB 'chat #[0-9]*' "
                "AND LOWER(text)=LOWER(?) LIMIT 1",
                (text,),
            ).fetchone()
            if existing:
                return -1
            slot = self._single_valued_user_prefix(text)
            if slot:
                prior = self.conn.execute(
                    "SELECT id, text FROM facts WHERE topic='user-profile' AND source GLOB 'chat #[0-9]*'",
                ).fetchall()
                stale_ids = [
                    r["id"] for r in prior if self._single_valued_user_prefix(r["text"]) == slot
                ]
                if stale_ids:
                    placeholders = ",".join("?" for _ in stale_ids)
                    self.conn.execute(f"DELETE FROM facts WHERE id IN ({placeholders})", stale_ids)
        h = _hash(text, source)
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO facts(text, source, topic, hash, created_at)"
            " VALUES (?,?,?,?,?)", (text, source, topic, h, time.time()))
        self.conn.commit()
        return int(cur.lastrowid or 0) if cur.rowcount else -1

    def _mark_profile_topic(self, topic: str) -> bool:
        return bool(self.conn.execute("INSERT OR IGNORE INTO companion_profile_state VALUES (?)", (topic,)).rowcount)

    def save_companion_detail(self, topic: str, value: str, *, origin: str = "") -> None:
        value = " ".join(value.split()).rstrip(".").strip()
        if not value or len(value) > 100:
            raise ValueError("Enter a profile value between 1 and 100 characters.")
        fact = f"My {topic} is {value}."
        if redact_command(value) != value or redact_command(fact) != fact:
            raise ValueError("Keep credentials out of your owner profile.")
        with self.conn:
            self._mark_profile_topic(topic)
            self._write_companion_detail(topic, fact, redact_command(origin))

    def _write_companion_detail(self, topic: str, fact: str, origin: str) -> None:
        digest = _hash(fact, _PROFILE_SOURCE)
        if topic != "project":
            row = self.conn.execute("SELECT id FROM facts WHERE source=? AND topic=? ORDER BY id DESC LIMIT 1",
                                    (_PROFILE_SOURCE, topic)).fetchone()
            if row:
                self.conn.execute("DELETE FROM facts WHERE source=? AND topic=? AND id<>?",
                                  (_PROFILE_SOURCE, topic, row["id"]))
                self.conn.execute("UPDATE facts SET text=?,hash=?,created_at=?,origin=? WHERE id=?",
                                  (fact, digest, time.time(), origin, row["id"]))
                return
        self.conn.execute("INSERT OR IGNORE INTO facts(text,source,topic,hash,created_at,origin) VALUES (?,?,?,?,?,?)",
                          (fact, _PROFILE_SOURCE, topic, digest, time.time(), origin))

    def companion_details(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM facts WHERE source=? ORDER BY id DESC",
                                 (_PROFILE_SOURCE,)).fetchall()
        return [dict(row) for row in rows]

    def managed_profile_topics(self) -> set[str]:
        return {row["topic"] for row in self.conn.execute("SELECT topic FROM companion_profile_state")}

    def personal_facts(self, limit: int = 8) -> list[str]:
        rows = self.conn.execute("SELECT text FROM facts WHERE topic='user-profile' AND " + _VISIBLE_FACT
                                 + " ORDER BY created_at DESC LIMIT ?", (limit,))
        return [row["text"] for row in rows]

    def companion_name(self) -> str:
        row = self.conn.execute(
            "SELECT text FROM facts WHERE source='companion profile' AND topic='name' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return profile_fact_value("name", row["text"]) if row else ""

    def resolve_companion_name(self, legacy_name: str = "") -> str:
        """Import a name from older owner settings once, including across a later forget."""
        name = self.companion_name()
        if name or not legacy_name or "name" in self.managed_profile_topics():
            return name
        if len(legacy_name) <= 100 and redact_command(legacy_name) == legacy_name:
            with self.conn:
                if self._mark_profile_topic("name") and not self.companion_name():
                    self._write_companion_detail("name", f"My name is {legacy_name}.", "Owner profile")
        return self.companion_name()

    def clear_companion_name(self) -> None:
        with self.conn:
            self._mark_profile_topic("name")
            self.conn.execute("DELETE FROM facts WHERE source='companion profile' AND topic='name'")

    def recall(self, query: str = "", limit: int = 12) -> list[dict]:
        words = re.findall(r"[^\W_]{3,}", (query or "")[:300])[:12]
        if words:
            likes = " OR ".join("text LIKE ? OR topic LIKE ?" for _ in words)
            params = []
            for w in words:
                params += [f"%{w}%", f"%{w}%"]
            rows = self.conn.execute(
                f"SELECT * FROM facts WHERE ({likes}) AND {_VISIBLE_FACT} ORDER BY pinned DESC, "
                "CASE source WHEN 'companion profile' THEN 0 WHEN 'boss' THEN 1 ELSE 2 END, "
                "created_at DESC, id DESC LIMIT ?",
                (*params, limit)).fetchall()
        else:
            rows = self.conn.execute(
                f"SELECT * FROM facts WHERE {_VISIBLE_FACT} ORDER BY pinned DESC, created_at DESC LIMIT ?",
                (limit,)).fetchall()
        return [dict(r) for r in rows]

    def pin_fact(self, fact_id: int, pinned: bool) -> bool:
        with self.conn:
            return bool(self.conn.execute("UPDATE facts SET pinned=? WHERE id=?",
                                          (int(pinned), fact_id)).rowcount)

    def change_fact(self, fact_id: int, text: str | None) -> bool:
        row = self.conn.execute("SELECT source,topic FROM facts WHERE id=?", (fact_id,)).fetchone()
        if not row:
            return False
        with self.conn:
            is_profile = row["source"] == _PROFILE_SOURCE
            if is_profile:
                self._mark_profile_topic(row["topic"])
            if text is None:
                return bool(self.conn.execute("DELETE FROM facts WHERE id=?", (fact_id,)).rowcount)
            if redact_command(text) != text:
                raise ValueError("Remove credentials before saving this fact.")
            if is_profile:
                value = profile_fact_value(row["topic"], text)
                if not value or len(value) > 100:
                    raise ValueError("Enter a profile value between 1 and 100 characters.")
                text = f"My {row['topic']} is {value}."
            digest = _hash(text, row["source"])
            duplicate = self.conn.execute(
                "SELECT id FROM facts WHERE hash=? AND id<>?", (digest, fact_id)).fetchone()
            if duplicate:
                raise ValueError("That fact is already saved.")
            if is_profile:
                return bool(self.conn.execute("UPDATE facts SET text=?,hash=?,created_at=?,origin=? WHERE id=?",
                                              (text, digest, time.time(), "Memory editor", fact_id)).rowcount)
            return bool(self.conn.execute("UPDATE facts SET text=?,hash=? WHERE id=?",
                                          (text, digest, fact_id)).rowcount)

    def fact_count(self) -> int:
        return int(self.conn.execute(f"SELECT COUNT(*) FROM facts WHERE {_VISIBLE_FACT}").fetchone()[0])

    def business_brief(self):
        import json
        row = self.conn.execute("SELECT revision,state FROM business_brief WHERE id=1").fetchone()
        return (row[0], json.loads(row[1])) if row else (0, {})

    def _save_cas(self, table: str, revision: int, state, *, require_unpaused: bool = False,
                  return_status: bool = False):
        import json
        with self.conn:
            if require_unpaused:
                self.conn.execute("BEGIN IMMEDIATE")
                if self.automation_paused():
                    return "paused" if return_status else False
            if not revision:
                changed = self.conn.execute(
                    f"INSERT OR IGNORE INTO {table} VALUES(1,1,?)", (json.dumps(state),)
                )
            else:
                changed = self.conn.execute(
                    f"UPDATE {table} SET revision=revision+1,state=? WHERE id=1 AND revision=?",
                    (json.dumps(state), revision),
                )
            ok = changed.rowcount == 1
            return ("saved" if ok else "conflict") if return_status else ok

    def save_business_brief(self, revision, state, *, require_unpaused: bool = False,
                            return_status: bool = False):
        return self._save_cas("business_brief", revision, state,
                              require_unpaused=require_unpaused, return_status=return_status)

    def app_watch(self):
        import json
        row = self.conn.execute("SELECT revision,state FROM app_watch WHERE id=1").fetchone()
        return (row[0], json.loads(row[1])) if row else (0, {})

    def operation_check(self, operation, status, elapsed):
        # Record only application-owned route names. Never persist turn text or provider errors.
        if not re.fullmatch(r"[a-z_]{1,32}\.[a-z_]{1,40}", operation):
            return None
        if status not in {"done","failed","partial","waiting_approval","clarify","denied","queued"}:
            return None
        now = int(time.time())
        with self.conn:
            self.conn.execute(
                "INSERT INTO operation_checks VALUES(?,?,?,?,?) ON CONFLICT(operation) DO UPDATE SET "
                "checked=excluded.checked,succeeded=coalesce(excluded.succeeded,succeeded),"
                "status=excluded.status,elapsed=excluded.elapsed",
                (operation,now,now if status=="done" else None,status,elapsed))
        return self.conn.execute("SELECT succeeded FROM operation_checks WHERE operation=?", (operation,)).fetchone()[0]

    def automation_paused(self):
        row = self.conn.execute("SELECT paused FROM operator_state WHERE id=1").fetchone()
        return bool(row and row[0])

    def pause_automation(self, paused):
        if type(paused) is not bool:
            raise ValueError("Choose pause or resume.")
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO operator_state VALUES(1,?)",(int(paused),))
        self.audit("owner","automation_pause" if paused else "automation_resume","Workspace schedule")

    def save_app_watch(self, revision, state, *, require_unpaused: bool = False,
                       return_status: bool = False):
        """Compare and swap the per-workspace schedule, cursors and local review queue."""
        return self._save_cas("app_watch", revision, state,
                              require_unpaused=require_unpaused, return_status=return_status)

    def mail_watch(self):
        import json
        row = self.conn.execute("SELECT revision,state FROM mailbox_watch WHERE id=1").fetchone()
        return (row[0], json.loads(row[1])) if row else (0, {})

    def save_mail_watch(self, revision, state, *, require_unpaused: bool = False,
                        return_status: bool = False):
        """Persist counts and cursor together. Reject stale checks after pause or reconnect."""
        return self._save_cas("mailbox_watch", revision, state,
                              require_unpaused=require_unpaused, return_status=return_status)

    def claim_chat_request(self, request_id: str) -> bool:
        """One dispatch per client request for 24h, including after a crash."""
        now = int(time.time())
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM chat_requests WHERE created_at < ?", (now - 86400,))
            return self.conn.execute(
                "INSERT OR IGNORE INTO chat_requests VALUES (?, ?)", (request_id, now)
            ).rowcount == 1

    def save_turn(self, text: str, reply: str, channel: str, *, thread_id: int = 0,
                  status: str = "", approval_id: int = 0, attachment_names: tuple[str, ...] = ()) -> int:
        import json

        now = time.time()
        with self.conn:
            row = self.conn.execute(
                "INSERT INTO conversation(text, reply, channel, created_at, thread_id, status, approval_id, attachment_names) "
                "SELECT ?,?,?,?,?,?,?,? WHERE ?=0 OR EXISTS (SELECT 1 FROM conversation_threads WHERE id=?)",
                (redact_command(text), redact_reply(text, reply), channel, now, thread_id, status,
                 approval_id or 0, json.dumps(attachment_names), thread_id, thread_id),
            )
            if not row.rowcount:
                raise sqlite3.IntegrityError("Conversation was deleted")
            if thread_id:
                title = " ".join(redact_command(text).split())
                if len(title) > 56:
                    title = title[:55] + "…"
                self.conn.execute(
                    "UPDATE conversation_threads SET updated_at=?, title=CASE WHEN title='' THEN ? ELSE title END WHERE id=?",
                    (now, title, thread_id),
                )
        return int(row.lastrowid)

    def recent_turns(self, limit: int = 30, thread_id: int = 0) -> list[dict]:
        return self.thread_turns(thread_id, limit=limit)

    def thread_turns(self, thread_id: int, *, limit: int = 40, before: int = 0) -> list[dict]:
        import json

        rows = self.conn.execute(
            "SELECT c.*, a.status AS decision, r.output AS action_output FROM conversation c "
            "LEFT JOIN approvals a ON c.approval_id=a.id "
            "LEFT JOIN approval_results r ON c.approval_id=r.approval_id "
            "WHERE c.thread_id=? AND (?=0 OR c.id<?) AND NOT private_input(c.text) "
            "ORDER BY c.id DESC LIMIT ?", (thread_id, before, before, limit),
        ).fetchall()
        turns = []
        for row in reversed(rows):
            turn = dict(row)
            turn["attachment_names"] = json.loads(turn["attachment_names"])
            decision = turn.pop("decision")
            if decision and decision not in {"pending", "approved", "executing"}:
                turn["status"] = decision
            elif decision == "executing":
                turn["status"] = "running"
            turns.append(turn)
        return turns

    def list_threads(self, query: str = "") -> list[dict]:
        term = query.strip()
        rows = self.conn.execute(
            "SELECT * FROM conversation_threads t WHERE ?='' OR instr(lower(t.title),lower(?))>0 "
            "OR EXISTS (SELECT 1 FROM conversation c WHERE c.thread_id=t.id "
            "AND NOT private_input(c.text) AND (instr(lower(c.text),lower(?))>0 "
            "OR instr(lower(c.reply),lower(?))>0)) ORDER BY pinned DESC, updated_at DESC, id DESC LIMIT 100",
            (term, term, term, term),
        ).fetchall()
        inbox = self.conn.execute(
            "SELECT MAX(created_at) FROM conversation WHERE thread_id=0 AND NOT private_input(text) "
            "AND (instr(lower(text),lower(?))>0 OR instr(lower(reply),lower(?))>0)",
            (term, term),
        ).fetchone()[0]
        result = [dict(row) for row in rows]
        if not term or inbox or term.lower() in "inbox":
            result.insert(0, {"id": 0, "title": "Inbox", "pinned": 0, "updated_at": inbox})
        return result

    def get_thread(self, thread_id: int) -> dict | None:
        if thread_id == 0:
            return {"id": 0, "title": "Inbox", "pinned": 0, "pinned_model": ""}
        row = self.conn.execute("SELECT * FROM conversation_threads WHERE id=?", (thread_id,)).fetchone()
        return dict(row) if row else None

    def set_thread_model(self, thread_id: int, model_spec: str) -> dict | None:
        if not thread_id:
            return None
        clean = str(model_spec or "").strip()[:120]
        with self.conn:
            self.conn.execute(
                "UPDATE conversation_threads SET pinned_model=? WHERE id=?",
                (clean, thread_id),
            )
        return self.get_thread(thread_id)

    def get_thread_model(self, thread_id: int) -> str:
        t = self.get_thread(thread_id) if thread_id else None
        return str((t or {}).get("pinned_model") or "")

    def active_conversation(self) -> int:
        row = self.conn.execute("SELECT thread_id FROM companion_session WHERE id=1").fetchone()
        if row is not None:
            return row[0] if self.get_thread(row[0]) is not None else 0
        row = self.conn.execute(
            "SELECT c.thread_id FROM conversation c WHERE NOT private_input(c.text) "
            "AND (c.thread_id=0 OR EXISTS (SELECT 1 FROM conversation_threads t WHERE t.id=c.thread_id)) "
            "ORDER BY c.id DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else 0

    def set_active_conversation(self, thread_id: int) -> bool:
        if self.get_thread(thread_id) is None:
            return False
        with self.conn:
            self.conn.execute("INSERT INTO companion_session(id,thread_id) VALUES (1,?) "
                              "ON CONFLICT(id) DO UPDATE SET thread_id=excluded.thread_id", (thread_id,))
        return True

    def create_thread(self) -> dict:
        now = time.time()
        with self.conn:
            row = self.conn.execute(
                "INSERT INTO conversation_threads(title, created_at, updated_at) VALUES ('',?,?)", (now, now))
        return self.get_thread(row.lastrowid)

    def update_thread(self, thread_id: int, *, title: str | None, pinned: bool | None) -> dict | None:
        with self.conn:
            self.conn.execute(
                "UPDATE conversation_threads SET title=COALESCE(?,title), pinned=COALESCE(?,pinned) WHERE id=?",
                (title, pinned, thread_id),
            )
        return self.get_thread(thread_id) if thread_id else None

    def delete_thread(self, thread_id: int) -> bool:
        if not thread_id:
            return False
        with self.conn:
            result = self.conn.execute("DELETE FROM conversation_threads WHERE id=?", (thread_id,))
            self.conn.execute("DELETE FROM conversation WHERE thread_id=?", (thread_id,))
            self.conn.execute("UPDATE companion_session SET thread_id=0 WHERE thread_id=?", (thread_id,))
        return bool(result.rowcount)

    def recall_turns(self, query: str, limit: int = 6, thread_id: int | None = None) -> list[dict]:
        words = dict.fromkeys(re.findall(r"[^\W_]{3,}", query.lower()))
        terms = [word for word in words if word not in _CONVERSATION_STOP_WORDS][:8]
        if not terms:
            return []
        score = " + ".join("(instr(lower(text), ?) > 0)" for _ in terms)
        rows = self.conn.execute(
            f"SELECT *, ({score}) AS match_count FROM conversation "
            "WHERE match_count > 0 AND NOT private_input(text) "
            "AND (? IS NULL OR thread_id=?) "
            "AND lower(text) NOT LIKE 'what did i % about %' "
            "AND lower(text) NOT LIKE 'recall our conversation about %' "
            "ORDER BY (substr(rtrim(text),-1)='?') ASC, match_count DESC, id DESC LIMIT ?",
            (*terms, thread_id, thread_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def surrounding_turns(self, turn_id: int, limit: int = 2) -> list[dict]:
        """Keep surrounding turns inside the same thread and exclude credential commands."""
        if not 1 <= limit <= 3:
            return []
        hit = self.conn.execute("SELECT thread_id FROM conversation WHERE id=? AND NOT private_input(text)",
                                (turn_id,)).fetchone()
        if not hit:
            return []
        thread_id = hit["thread_id"]
        before = self.conn.execute(
            "SELECT * FROM conversation WHERE thread_id=? AND id<? AND NOT private_input(text) "
            "ORDER BY id DESC LIMIT ?", (thread_id, turn_id, limit)).fetchall()
        after = self.conn.execute(
            "SELECT * FROM conversation WHERE thread_id=? AND id>? AND NOT private_input(text) "
            "ORDER BY id LIMIT ?", (thread_id, turn_id, limit)).fetchall()
        return [dict(row) for row in [*reversed(before), *after]]

    def clear_turns(self) -> int:
        with self.conn:
            result = self.conn.execute("DELETE FROM conversation")
            self.conn.execute("DELETE FROM conversation_threads")
            self.conn.execute("DELETE FROM companion_session")
        return result.rowcount

    # -- knowledge (learned items) ---------------------------------------
    def add_knowledge(self, platform: str, external_id: str, url: str,
                      title: str, body: str) -> bool:
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO knowledge(platform, external_id, url, title, body, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (platform, external_id, url, title, body, time.time()))
        self.conn.commit()
        return cur.rowcount > 0

    def knowledge_seen(self, platform: str, external_id: str) -> bool:
        r = self.conn.execute(
            "SELECT 1 FROM knowledge WHERE platform=? AND external_id=?",
            (platform, external_id)).fetchone()
        return r is not None

    def knowledge_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM knowledge").fetchone()[0])

    def youtube_captions_known(self, video_id: str) -> bool:
        row = self.conn.execute("SELECT body, title FROM knowledge WHERE platform='youtube' AND external_id=?",
                                (video_id,)).fetchone()
        return bool(row and row["body"].strip() not in ("", row["title"], row["title"] + "."))

    def save_youtube(self, video_id: str, url: str, title: str, transcript: str, facts: list[str]) -> dict:
        if self.youtube_captions_known(video_id):
            return {"new": False, "facts": 0, "transcript": True, "via": "captions"}
        cur = self.conn.execute(
            "INSERT INTO knowledge(platform, external_id, url, title, body, created_at) "
            "VALUES ('youtube',?,?,?,?,?) ON CONFLICT(platform, external_id) DO UPDATE SET "
            "title=excluded.title, body=excluded.body WHERE excluded.body <> ''",
            (video_id, url, title, transcript[:20000], time.time()))
        added = sum(self.remember(line, source=url, topic=title[:80]) > 0 for line in facts)
        self.conn.commit()
        return {"new": bool(cur.rowcount), "facts": added, "transcript": bool(transcript),
                "via": "captions" if transcript else "metadata"}

    # -- watchers ----------------------------------------------------------
    def add_watcher(self, platform: str, target: str, cadence_seconds: int = 86400,
                    cap_per_run: int = 10, approved: bool = False) -> int:
        cur = self.conn.execute(
            "INSERT INTO watchers(platform, target, cadence_seconds, cap_per_run, approved)"
            " VALUES (?,?,?,?,?)"
            " ON CONFLICT(platform, target) DO UPDATE SET"
            " cadence_seconds=excluded.cadence_seconds, cap_per_run=excluded.cap_per_run",
            (platform, target, cadence_seconds, cap_per_run, 1 if approved else 0))
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def list_watchers(self, due_only: bool = False) -> list[dict]:
        now = time.time()
        rows = self.conn.execute("SELECT * FROM watchers ORDER BY id").fetchall()
        out = [dict(r) for r in rows]
        if due_only:
            out = [w for w in out if w["approved"] and now - w["last_run"] >= w["cadence_seconds"]]
        return out

    def approve_watcher(self, watcher_id: int) -> bool:
        cur = self.conn.execute(
            "UPDATE watchers SET approved=1 WHERE id=?", (watcher_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def touch_watcher(self, watcher_id: int) -> None:
        self.conn.execute("UPDATE watchers SET last_run=? WHERE id=?", (time.time(), watcher_id))
        self.conn.commit()

    # -- approvals ---------------------------------------------------------
    IMPORTANT_KINDS = {
        "publish_product", "price_change", "send_message", "payment",
        "purchase", "delete", "post_social", "follow_account",
        "store_write", "watch_enable",
        "desktop_control", "web_action", "macro_run", "phone_action",
        "network_scan", "system_command", "dev_task", "iot_action",
        "purge_execute", "trade_order", "deploy",
    }
    SMALL_KINDS = {"fetch", "draft", "remember", "watch_run", "price_check", "summarize",
                   "workstation_read", "weather", "reminder_set", "web_read"}

    def request_action(self, kind: str, detail: str, payload: str = "{}") -> tuple[bool, int]:
        """Return (executed_now, approval_id). Small kinds execute now."""
        detail = redact_command(detail)
        if kind in ("tool_draft","tool_install","tool_forget","skill_run","agent_tool", "invoice_import", "google_workspace_draft", "supplier_record", "supplier_followup", "desktop_sequence", "navigation_task", "invoice_sheet"):
            import json
            data = json.loads(payload)
            payload = json.dumps(data, sort_keys=True)
            with self.conn:
                self.conn.execute("BEGIN IMMEDIATE")
                # Keep the first worker as owner. Identical proposals in the same
                # specialist scope subscribe to that receipt without changing it.
                for row in self.conn.execute(
                    "SELECT id,payload FROM approvals WHERE kind=? AND status='pending' ORDER BY id",
                    (kind,),
                ):
                    if row["payload"] == payload:
                        return False, row["id"]
                    if kind in ("desktop_sequence", "navigation_task", "invoice_sheet"):
                        prior = json.loads(row["payload"])
                        if (prior.pop("expires", 0) > time.time()
                                and prior == {k:v for k,v in data.items() if k != "expires"}):
                            return False, row["id"]
                    if kind == "agent_tool":
                        try:
                            prior = json.loads(row["payload"])
                        except ValueError:
                            continue
                        if isinstance(prior, dict):
                            prior.pop("bot_id", None)
                            if prior == {k: v for k, v in data.items() if k != "bot_id"}:
                                return False, row["id"]
                aid = self.conn.execute(
                    "INSERT INTO approvals(kind,detail,payload,created_at) VALUES(?,?,?,?)",
                    (kind,detail,payload,time.time())).lastrowid
            self.audit("zeno","action:"+kind,f"approval #{aid}")
            return False,aid
        self.audit("zeno", f"action:{kind}", detail)
        if kind not in self.SMALL_KINDS:
            cur = self.conn.execute(
                "INSERT INTO approvals(kind, detail, payload, created_at) VALUES (?,?,?,?)",
                (kind, detail, payload, time.time()))
            self.conn.commit()
            return False, int(cur.lastrowid)
        return True, 0

    def _recover_tools(self, *, closing=False):
        # Import outside the SQLite write transaction to avoid lock-order inversion.
        from . import report_export
        # Do not retry an interrupted agent. It may already have produced a file.
        rows = self.conn.execute(
            "SELECT a.id, a.status, t.pid, t.session, a.decided_at, a.kind FROM approvals a "
            "LEFT JOIN tool_owners t ON t.approval_id=a.id "
            "WHERE (a.kind IN ('tool_draft','tool_install','tool_forget','skill_run') "
            "OR (a.kind='desktop_sequence' AND t.pid IS NOT NULL)) "
            "AND a.status IN ('executing','approved')").fetchall()
        for aid,state,pid,session,started,kind in rows:
            if closing:
                if session != self._session:
                    continue
            elif pid and time.time() - (started or 0) < 180:
                if _process_alive(pid):
                    continue
            status = "partial" if kind == "desktop_sequence" and state == "executing" else "failed"
            with self.conn:
                updated = self.conn.execute(
                    "UPDATE approvals SET status=? WHERE id=? AND status=?", (status,aid,state))
                if updated.rowcount:
                    message = "Interrupted before completion was recorded. Check installed tools and skill drafts before retrying."
                    if kind == "desktop_sequence":
                        message = self._desktop_interruption(aid, report_export=report_export)
                    self.conn.execute("INSERT OR REPLACE INTO approval_results VALUES (?, ?, ?)",
                                      (aid,status,redact_reply("",message)))
                    self.conn.execute("DELETE FROM tool_owners WHERE approval_id=?", (aid,))

    def _desktop_interruption(self, aid, *, export_only=False, report_export=None):
        """Only a durable pre-press boundary permits a fresh suffix review."""
        import json
        row = self.conn.execute(
            "SELECT p.step,p.state,a.payload FROM approvals a "
            "LEFT JOIN desktop_progress p ON p.approval_id=a.id WHERE a.id=?", (aid,)).fetchone()
        stop = "Interrupted desktop task. Check the window before retrying." if export_only \
            else "Interrupted desktop task. Check the window before starting another task."
        if not row:
            return stop
        index, state, payload = row
        try:
            plan = json.loads(payload)
            if not isinstance(plan, dict):
                return stop
            if isinstance(plan.get("export"), dict):
                if report_export is None:
                    from . import report_export
                steps = plan.get("steps")
                if state in ("uncertain", None):
                    reason = "Process stopped before verification finished."
                elif isinstance(steps, list) and isinstance(index, int) and 0 <= index < len(steps):
                    reason = f"Stopped at step {index + 1}/{len(steps)} before final report verification."
                else:
                    reason = "Interrupted before final report verification."
                return report_export.interruption_receipt(plan, 0 if index is None else index, reason=reason)
            if export_only:
                return stop
            if index is None:
                return stop
            steps = plan["steps"]
            if not isinstance(steps,list) or not 0 <= index <= len(steps):
                return stop
            last = f" Last verified: “{steps[index-1][1]}”." if index else ""
        except Exception:
            return stop
        progress = f"Interrupted after {index}/{len(steps)} verified steps.{last}"
        if (state in ("blocked","unavailable","verified") and index < len(steps)
                and not plan.get("procedure") and "export" not in plan):
            if state == "verified":
                self.conn.execute("UPDATE desktop_progress SET state='blocked' WHERE approval_id=?", (aid,))
            return progress + f" Review the remaining steps with “resume desktop task {aid}”."
        return progress + " Check the result manually. I won't repeat an uncertain action."

    def recover_desktop_tasks(self):
        """Expire stale requests. A lost press receipt can never authorize a replay."""
        from . import report_export
        cutoff = time.time()
        with self.conn:
            rows = self.conn.execute(
                "SELECT id,status FROM approvals WHERE kind IN ('desktop_sequence','navigation_task') AND "
                "((status='pending' AND created_at<=?) OR "
                "(status IN ('approved','executing') AND created_at<=?))",
                (cutoff-120, cutoff-240)).fetchall()
            for aid, old in rows:
                status = "partial" if old == "executing" else "failed"
                changed = self.conn.execute(
                    "UPDATE approvals SET status=?, decided_at=coalesce(decided_at,?) WHERE id=? AND status=?",
                    (status, cutoff, aid, old))
                if changed.rowcount:
                    output = (
                        self._desktop_interruption(aid, export_only=True, report_export=report_export)
                        if old == "executing"
                        else "Desktop approval expired. Start a new review."
                    )
                    self.conn.execute("INSERT OR IGNORE INTO approval_results VALUES (?,?,?)",
                                      (aid, status, redact_reply("", output)))

    def desktop_checkpoint(self, aid, index, state):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO desktop_progress VALUES (?,?,?)",
                              (aid,index,state))

    def desktop_resume(self, aid, claim=False, *, unavailable=False):
        with self.conn:
            if claim:
                self.conn.execute("BEGIN IMMEDIATE")
            row = self.conn.execute(
                "SELECT p.step,a.payload FROM desktop_progress p JOIN approvals a ON a.id=p.approval_id "
                "WHERE a.id=? AND a.kind='desktop_sequence' AND a.status IN ('partial','failed') "
                "AND (p.state='unavailable' OR (p.state='blocked' AND ?=0))", (aid, int(unavailable))).fetchone()
            if row:
                import json
                if "export" in json.loads(row[1]):
                    return None
            if row and claim:
                self.conn.execute("UPDATE desktop_progress SET state='claimed' WHERE approval_id=?", (aid,))
            return tuple(row) if row else None

    def desktop_lesson(self, scope, button=None):
        from .procedures import workspace
        ws = workspace(self)
        with self.conn:
            if button:
                self.conn.execute(
                    "INSERT OR REPLACE INTO desktop_lessons(workspace, scope, button) VALUES (?,?,?)",
                    (ws, scope, button),
                )
            row = self.conn.execute(
                "SELECT button FROM desktop_lessons WHERE workspace=? AND scope=?", (ws, scope)
            ).fetchone()
            return row[0] if row else None

    def forget_desktop_lessons(self):
        from .procedures import workspace, invalidate_pending
        ws = workspace(self)
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM desktop_lessons WHERE workspace=? OR workspace=''", (ws,))
            self.conn.execute("DELETE FROM desktop_procedures WHERE workspace=?", (ws,))
            invalidate_pending(self)

    def desktop_receipts(self):
        self.recover_desktop_tasks()
        rows = self.conn.execute(
            "SELECT a.id,a.status,r.output FROM approvals a "
            "LEFT JOIN approval_results r ON a.id=r.approval_id "
            "WHERE a.kind IN ('desktop_sequence','navigation_task') ORDER BY a.id DESC LIMIT 5")
        return [dict(row) for row in rows]

    def pending_approvals(self) -> list[dict]:
        self._recover_tools()
        self.recover_desktop_tasks()
        if self.conn.execute("SELECT 1 FROM agent_assignments j JOIN approvals a ON a.id=j.approval_id "
                             "WHERE a.status='pending' AND j.expires<=? LIMIT 1",(time.time(),)).fetchone():
            self.retire_assignments()
        rows = self.conn.execute(
            "SELECT * FROM approvals WHERE status='pending' ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def retire_assignments(self, revision=None, current=None):
        """Cancel only still-pending assignments. Never replay interrupted writes."""
        import json
        retired = []
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            if revision is not None and self.app_watch()[0] != revision:
                return
            rows = self.conn.execute(
                "SELECT a.id,a.payload,j.role,j.expires FROM approvals a JOIN agent_assignments j "
                "ON a.id=j.approval_id WHERE a.status='pending'").fetchall()
            for row in rows:
                expired = time.time() >= row["expires"]
                if not expired:
                    if current is None:
                        continue
                    try:
                        if json.loads(row["payload"])["snapshot"] == current.get(row["role"]):
                            continue
                    except (ValueError,KeyError,TypeError):
                        pass
                status = "expired" if expired else "superseded"
                self.conn.execute("UPDATE approvals SET status=?,decided_at=? WHERE id=?",
                                  (status,time.time(),row["id"]))
                retired.append((row["id"],status))
        for aid,status in retired:
            self.finish_approval(aid,status,f"Request {status}. No action taken.")

    def last_assignment(self, case):
        return self.conn.execute(
            "SELECT a.id,a.status,j.expires FROM agent_assignments j JOIN approvals a "
            "ON a.id=j.approval_id WHERE case_key=? ORDER BY a.id DESC LIMIT 1", (case,)
        ).fetchone()

    def request_assignment(
        self, revision, case, role, operation, preview, payload, expires, automatic=False,
        *, require_unpaused: bool = False,
    ):
        """Atomic across dashboard, voice, worker and multiple app instances."""
        import json
        from .app_watch import WatchError, _digest

        raw = json.dumps(payload, sort_keys=True)
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            if require_unpaused and self.automation_paused():
                raise WatchError("Resume automation in Inbox first.")
            if self.app_watch()[0] != revision:
                raise WatchError("The review changed. Refresh Inbox before requesting an action.")
            last = self.last_assignment(case)
            if last:
                if automatic:
                    return last["id"], last["status"]
                if last["status"] == "pending" and last["expires"] <= time.time():
                    self.conn.execute("UPDATE approvals SET status='expired' WHERE id=?", (last["id"],))
                elif last["status"] not in ("failed","denied","expired","superseded"):
                    return last["id"], last["status"]
            cur = self.conn.execute(
                "INSERT INTO approvals(kind,detail,payload,created_at) VALUES('agent_assignment',?,?,?)",
                (preview,raw,time.time()))
            aid = cur.lastrowid
            self.conn.execute(
                "INSERT INTO agent_assignments(approval_id,case_key,role,operation,expires,fingerprint) "
                "VALUES(?,?,?,?,?,?)", (aid,case,role,operation,expires,_digest([preview,raw])))
        self.audit(role, "assignment_requested", f"{operation} approval #{aid}")
        return aid, "pending"

    def assignment(self, aid):
        row = self.conn.execute("SELECT * FROM agent_assignments WHERE approval_id=?", (aid,)).fetchone()
        return dict(row) if row else None

    def record_assignment(self, aid, text):
        with self.conn:
            cur = self.conn.execute(
                "UPDATE agent_assignments SET artifact=? WHERE approval_id=? AND artifact IS NULL "
                "AND EXISTS(SELECT 1 FROM approvals WHERE id=? AND status='executing')", (text,aid,aid))
            return cur.rowcount == 1

    def close_assignment(self, aid):
        with self.conn:
            cur = self.conn.execute(
                "UPDATE agent_assignments SET closed_at=? WHERE approval_id=? AND artifact IS NOT NULL "
                "AND operation='task' AND closed_at IS NULL", (int(time.time()),aid))
            return cur.rowcount == 1

    def assignment_history(self):
        import json
        rows = self.conn.execute(
            "SELECT j.approval_id,j.role,j.operation,j.artifact,j.closed_at,a.status,a.created_at,r.output "
            "FROM agent_assignments j JOIN approvals a ON a.id=j.approval_id "
            "LEFT JOIN approval_results r ON r.approval_id=a.id "
            "WHERE j.approval_id IN (SELECT approval_id FROM agent_assignments ORDER BY approval_id DESC LIMIT 20) "
            "OR (j.operation='task' AND j.artifact IS NOT NULL AND j.closed_at IS NULL) "
            "ORDER BY j.approval_id DESC").fetchall()
        history = [dict(row) for row in rows]
        # Keep prompts and private tool arguments out of monitoring responses.
        for row in self.conn.execute(
            "SELECT id,status,created_at,payload FROM approvals WHERE kind='agent_tool' ORDER BY id DESC LIMIT 20"
        ).fetchall():
            try:
                data = json.loads(row["payload"])
                role, tool = data["agent_id"],data["name"]
                if not all(isinstance(v,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",v) for v in (role,tool)):
                    continue
            except (ValueError,KeyError,TypeError):
                continue
            history.append(dict(approval_id=row["id"],role=role,operation="tool",tool=tool,
                status=row["status"],created_at=row["created_at"],closed_at=None,artifact=None,output=""))
        return sorted(history,key=lambda r:r["approval_id"],reverse=True)

    def decide(self, approval_id: int, approve: bool, *, expected: dict | None = None,
               phone_call_id: int | None = None) -> bool:
        now = time.time()
        query = "UPDATE approvals SET status=?, decided_at=? WHERE id=? AND status='pending'"
        params = ("approved" if approve else "denied", now, approval_id)
        if approve:
            query += " AND NOT EXISTS(SELECT 1 FROM operator_state WHERE paused=1)"
        if expected is not None:
            query += " AND kind=? AND detail=? AND payload=? AND created_at=?"
            params += tuple(expected[key] for key in ("kind", "detail", "payload", "created_at"))
        if phone_call_id is not None:
            if not approve or expected is None:
                return False
            query += (" AND kind NOT IN ('tool_draft','tool_install','tool_forget','skill_run','navigation_task','invoice_sheet','desktop_sequence') AND EXISTS (SELECT 1 FROM phone_approval_calls "
                      "WHERE id=? AND approval_id=? AND stage='queued')")
            params += (phone_call_id, approval_id)
        cur = self.conn.execute(
            query, params)
        if cur.rowcount and approve:
            self.conn.execute(
                "INSERT OR REPLACE INTO tool_owners SELECT id,?,? FROM approvals WHERE id=? "
                "AND kind IN ('tool_draft','tool_install','tool_forget','skill_run','desktop_sequence')",
                (os.getpid(), self._session, approval_id))
        if cur.rowcount and phone_call_id is not None:
            self.conn.execute("UPDATE phone_approval_calls SET stage='received', received_at=? WHERE id=?",
                              (now, phone_call_id))
        self.conn.commit()
        if cur.rowcount:
            self.audit("boss", "approve" if approve else "deny", f"approval #{approval_id}")
            if not approve:
                self.finish_approval(approval_id, "denied", "Approval denied.")
        return cur.rowcount > 0

    def record_phone_approval_call(self, approval_id: int, expires_at: float) -> int:
        cur = self.conn.execute(
            "INSERT INTO phone_approval_calls(approval_id,queued_at,expires_at) VALUES (?,?,?)",
            (approval_id, time.time(), expires_at))
        self.conn.commit()
        return int(cur.lastrowid)

    def close_phone_approval_call(self, call_id: int, stage: str) -> None:
        self.conn.execute("UPDATE phone_approval_calls SET stage=? WHERE id=? AND stage='queued'",
                          (stage, call_id))
        self.conn.commit()

    def list_phone_approval_calls(self) -> list[dict]:
        rows = self.conn.execute("""
            SELECT c.id, c.approval_id, a.detail, c.queued_at, c.received_at,
                   CASE WHEN c.stage='queued' AND c.expires_at <= ? THEN 'expired'
                        ELSE c.stage END AS call_status,
                   CASE WHEN c.stage='received' THEN COALESCE(r.status, a.status) END AS action_status,
                   CASE WHEN c.stage='received' THEN r.output END AS output
            FROM phone_approval_calls c
            JOIN approvals a ON a.id=c.approval_id
            LEFT JOIN approval_results r ON r.approval_id=c.approval_id
            ORDER BY c.id DESC LIMIT 12
            """, (time.time(),)).fetchall()
        return [dict(row) for row in rows]

    def update_approval_payload(self, approval_id: int, payload: str) -> bool:
        """Replace a still-pending approval's payload (e.g. to bind a
        confirmation token after the row id exists)."""
        cur = self.conn.execute(
            "UPDATE approvals SET payload=? WHERE id=? AND status='pending' "
            "AND kind NOT IN ('tool_draft','tool_install','tool_forget','skill_run','agent_tool','invoice_import','google_workspace_draft','app_change','date_correction','instagram_reply','supplier_record','supplier_followup','google_event','invoice_sheet','desktop_sequence')",
            (payload, approval_id))
        self.conn.commit()
        return cur.rowcount > 0

    def get_approval(self, approval_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
        return dict(row) if row else None

    def approval_result(self, approval_id):
        row = self.conn.execute("SELECT status,output FROM approval_results WHERE approval_id=?",(approval_id,)).fetchone()
        return dict(row) if row else None

    def claim_approval(self, approval_id: int) -> dict | None:
        cur = self.conn.execute(
            "UPDATE approvals SET status='executing' WHERE id=? AND status='approved'", (approval_id,))
        self.conn.commit()
        return self.get_approval(approval_id) if cur.rowcount else None

    def finish_approval(self, approval_id: int, status: str, output: str) -> None:
        verified_fix = getattr(output, "verified_fix", False) is True
        output = redact_reply("", output)
        self.conn.execute("INSERT OR REPLACE INTO approval_results VALUES (?,?,?)",
                          (approval_id, status, output[:2000]))
        changed = self.conn.execute("UPDATE approvals SET status=? WHERE id=? AND status='executing'",
                                    (status, approval_id))
        if changed.rowcount:
            self.conn.execute("DELETE FROM tool_owners WHERE approval_id=?", (approval_id,))
        if changed.rowcount and verified_fix and status == "done":
            from .procedures import record
            try:
                record(self, approval_id)
            except Exception:
                self.conn.rollback()
                raise
        self.conn.execute("UPDATE objective_tasks SET status=?, output=?, updated_at=? WHERE approval_id=?",
                          (status, output[:2000], time.time(), approval_id))
        objectives = self.conn.execute(
            "SELECT DISTINCT objective_id FROM objective_tasks WHERE approval_id=?", (approval_id,)
        ).fetchall()
        self.conn.commit()
        for item in objectives:
            self.refresh_objective(item["objective_id"], completed_only=True)
        row = self.get_approval(approval_id)
        if row and row["kind"] in ("agent_tool", "agent_assignment"):
            from .agent_bots import finish_approval
            try:
                finish_approval(self.db_path.parent, approval_id, status, output)
            except (OSError, ValueError, KeyError):
                self.audit("agents", "bot_receipt_sync_failed", f"approval #{approval_id}")

    def refresh_objective(self, objective_id: int, report: str = "", completed_only: bool = False) -> None:
        row = self.conn.execute("SELECT report,status FROM objectives WHERE id=?", (objective_id,)).fetchone()
        if not row or row["status"] == "interrupted" or (completed_only and not row["report"]):
            return
        states = {task["status"] for task in self.list_objective_tasks(objective_id)
                  if task["kind"] != "internal"}
        if states & {"queued", "waiting_approval", "running"}:
            status = "waiting_approval"
        elif states & {"failed", "denied", "partial", "blocked"}:
            status = "partial" if states & {"done", "partial"} else "failed"
        else:
            status = "done"
        self.update_objective(objective_id, status, report or row["report"])

    # -- jobs / audit --------------------------------------------------------
    def set_workspace_schedule(self, command: str, local_time: str) -> int | None:
        name = f"cmd:{command}"
        with self.conn:
            self.conn.execute("DELETE FROM jobs WHERE kind='scheduled_command' AND name=?", (name,))
            if local_time:
                result = self.conn.execute(
                    "INSERT INTO jobs(kind,name,every_seconds,local_time,last_run) VALUES (?,?,?,?,?)",
                    ("scheduled_command", name, 86400, local_time, time.time()),
                )
                return result.lastrowid
        return None

    def add_job(self, command: str, interval: int, local_time: str = "", *, days_mask: int = 127) -> int:
        cur = self.conn.execute(
            "INSERT INTO jobs(kind, name, every_seconds, local_time, last_run, days_mask) VALUES (?,?,?,?,?,?)",
            ("scheduled_command", f"cmd:{command}", interval, local_time, 0 if local_time else time.time(), days_mask))
        self.conn.commit()
        return int(cur.lastrowid)

    def list_jobs(self) -> list[dict]:
        return [dict(row) for row in self.conn.execute("SELECT * FROM jobs ORDER BY id")]

    def due_jobs(self, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        today = datetime.fromtimestamp(now)
        due = []
        for row in self.conn.execute("SELECT * FROM jobs WHERE enabled=1"):
            if row["local_time"]:
                if not row["days_mask"] & (1 << today.weekday()):
                    continue
                hour, minute = map(int, row["local_time"].split(":"))
                last = datetime.fromtimestamp(row["last_run"])
                if (today.hour, today.minute) >= (hour, minute) and last.date() < today.date():
                    due.append(dict(row))
            elif now - row["last_run"] >= row["every_seconds"]:
                due.append(dict(row))
        return due

    def claim_job(self, job: dict) -> bool:
        cur = self.conn.execute("UPDATE jobs SET last_run=? WHERE id=? AND enabled=1 AND last_run=?",
                                (time.time(), job["id"], job["last_run"]))
        self.conn.commit()
        return cur.rowcount > 0

    def touch_job(self, job_id: int) -> None:
        self.conn.execute("UPDATE jobs SET last_run=? WHERE id=?", (time.time(), job_id))
        self.conn.commit()

    def record_route_experience(self, route: str, outcome: str, duration_ms: int) -> None:
        if not all(re.fullmatch(r"[a-z0-9_-]{1,40}", value) for value in (route, outcome)):
            return
        with self.conn:
            self.conn.execute("INSERT INTO route_experience VALUES (?,?,1,?,?) "
                              "ON CONFLICT(route,outcome) DO UPDATE SET attempts=attempts+1,"
                              "last_ms=excluded.last_ms,last_seen=excluded.last_seen",
                              (route, outcome, duration_ms, time.time()))

    def route_experience(self) -> list[dict]:
        return [dict(row) for row in self.conn.execute(
            "SELECT * FROM route_experience ORDER BY last_seen DESC LIMIT 40")]

    def app_usage_enabled(self) -> bool:
        row = self.conn.execute("SELECT enabled FROM app_usage_settings WHERE id=1").fetchone()
        return bool(row and row["enabled"])

    def set_app_usage(self, enabled: bool) -> None:
        with self.conn:
            self.conn.execute("INSERT INTO app_usage_settings(id,enabled) VALUES (1,?) "
                              "ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled", (int(enabled),))

    def record_app_usage(self, app: str, day: str, slot: int, seconds: int, cutoff: str) -> None:
        if not re.fullmatch(r"[\w .()+-]{1,110}\.exe", app, re.I) or not 1 <= seconds <= 5:
            return
        with self.conn:
            row = self.conn.execute(
                "UPDATE app_usage_settings SET last_slot=? WHERE id=1 AND enabled=1 AND last_slot<?",
                (slot, slot))
            if not row.rowcount:
                return
            self.conn.execute("INSERT INTO app_usage_daily VALUES (?,?,?) ON CONFLICT(day,app) "
                              "DO UPDATE SET seconds=seconds+excluded.seconds", (day, app.casefold(), seconds))
            self.conn.execute("DELETE FROM app_usage_daily WHERE day<?", (cutoff,))

    def app_usage_for(self, day: str) -> list[dict]:
        return [dict(row) for row in self.conn.execute(
            "SELECT app,seconds FROM app_usage_daily WHERE day=? ORDER BY seconds DESC,app LIMIT 25", (day,))]

    def clear_app_usage(self) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM app_usage_daily")

    def audit(self, actor: str, action: str, detail: str = "") -> None:
        detail = redact_command(detail)
        self.conn.execute(
            "INSERT INTO audit(actor, action, detail, created_at) VALUES (?,?,?,?)",
            (actor, action, detail, time.time()))
        self.conn.commit()

    def recent_audit(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def purge_facts(self, source: str | None = None, topic: str | None = None) -> int:
        """Delete facts by source/topic (privacy purge). Returns rows removed."""
        clauses, params = [], []
        if source:
            clauses.append("source = ?"); params.append(source)
        if topic:
            clauses.append("topic = ?"); params.append(topic)
        if not clauses:
            return 0
        with self._lock:
            cur = self.conn.execute(
                f"DELETE FROM facts WHERE {' AND '.join(clauses)}", params)
            self.conn.commit()
            n = cur.rowcount
        self.audit("boss", "privacy_purge", f"source={source} topic={topic} rows={n}")
        return int(n or 0)

    def facts_by_source(self) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT source, topic, COUNT(*) AS n FROM facts "
                "GROUP BY source, topic ORDER BY n DESC LIMIT 50").fetchall()
        return [dict(r) for r in rows]

    # -- objectives (Agent Army background jobs) ---------------------------
    def create_objective(self, objective: str) -> int:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO objectives(objective, status, created_at, updated_at, owner_pid) VALUES (?,?,?,?,?)",
            (objective, "queued", now, now, os.getpid()))
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def update_objective(self, objective_id: int, status: str, report: str = "") -> None:
        self.conn.execute(
            "UPDATE objectives SET status=?, report=?, updated_at=? WHERE id=?",
            (status, report, time.time(), objective_id))
        self.conn.commit()

    def get_objective(self, objective_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM objectives WHERE id=?", (objective_id,)).fetchone()
        if not row:
            return None
        out = dict(row)
        out["tasks"] = self.list_objective_tasks(objective_id)
        return out

    def recover_workflows(self) -> None:
        """Restore truthful outcomes after termination without replaying any tasks."""
        rows = self.conn.execute(
            "SELECT id, owner_pid FROM objectives WHERE status IN ('queued', 'running')").fetchall()
        for row in rows:
            owner = row["owner_pid"]
            if not owner or _process_alive(owner):
                continue
            detail = "Zeno closed during this workflow. Check external changes before running it again."
            now = time.time()
            with self.conn:
                claimed = self.conn.execute(
                    "UPDATE objectives SET status='interrupted', report=?, updated_at=? "
                    "WHERE id=? AND owner_pid=? AND status IN ('queued','running')",
                    (detail, now, row["id"], owner))
                if not claimed.rowcount:
                    continue
                self.conn.execute(
                    "UPDATE objective_tasks SET status=CASE WHEN status='queued' AND EXISTS "
                    "(SELECT 1 FROM objective_plans p WHERE p.objective_id=objective_tasks.objective_id) "
                    "THEN 'blocked' ELSE 'interrupted' END, output=?, updated_at=? "
                    "WHERE objective_id=? AND status IN ('queued','running')", (detail, now, row["id"]))

    def list_objectives(self, limit: int = 10) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM objectives ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["tasks"] = self.list_objective_tasks(d["id"])
            out.append(d)
        return out

    def save_objective_plan(self, oid, plan):
        import json
        now = time.time()
        ids = {}
        with self.conn:
            self.conn.execute("INSERT INTO objective_plans VALUES (?,?)",
                              (oid,json.dumps([t.get("payload") or {} for t in plan])))
            for t in plan:
                ids[id(t)] = self.conn.execute(
                    "INSERT INTO objective_tasks(objective_id,agent_id,title,command,kind,approval_kind,"
                    "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (oid,t["agent_id"],t["title"],t["command"] or "",t["kind"],
                     t["approval_kind"] or "",now,now)).lastrowid
        return ids

    def claim_remaining_plan(self, oid):
        """Only claim a never-started suffix after a verified prefix."""
        import json
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            obj = self.get_objective(oid)
            row = self.conn.execute("SELECT payloads FROM objective_plans WHERE objective_id=?",(oid,)).fetchone()
            if not obj or not row or obj["status"] not in ("partial","interrupted","failed"):
                return None
            payloads = json.loads(row[0])
            if len(payloads) != len(obj["tasks"]):
                return None
            pending = []
            prior = []
            for t,payload in zip(obj["tasks"], payloads):
                if t["kind"] == "internal":
                    continue
                if t["status"] == "done" and not pending:
                    prior.append(t)
                elif t["status"] in ("blocked","queued") and not t["approval_id"]:
                    pending.append(dict(t,payload=payload))
                else:
                    return None
            if not pending:
                return None
            self.conn.execute("UPDATE objectives SET status='running',report='',owner_pid=?,updated_at=? WHERE id=?",
                              (os.getpid(),time.time(),oid))
            return obj["objective"], prior, pending

    def create_objective_task(self, objective_id: int, agent_id: str, title: str,
                              command: str = "", kind: str = "auto", approval_kind: str = "") -> int:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO objective_tasks(objective_id, agent_id, title, command, kind,"
            " approval_kind, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (objective_id, agent_id, title, command, kind, approval_kind, now, now))
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def update_objective_task(self, task_id: int, status: str, output: str = "",
                             approval_id: int = 0) -> None:
        if approval_id:
            result = self.conn.execute("SELECT status, output FROM approval_results WHERE approval_id=?",
                                       (approval_id,)).fetchone()
            if result:
                status, output = result
        self.conn.execute(
            "UPDATE objective_tasks SET status=?, output=?, approval_id=?, updated_at=?"
            " WHERE id=?",
            (status, output[:2000], approval_id, time.time(), task_id))
        self.conn.commit()

    def list_objective_tasks(self, objective_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM objective_tasks WHERE objective_id=? ORDER BY id",
            (objective_id,)).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            if getattr(self, "_closed",False):
                return
            try:
                if not self.conn.in_transaction:
                    self._recover_tools(closing=True)
            finally:
                self.conn.close()
                self._closed=True
