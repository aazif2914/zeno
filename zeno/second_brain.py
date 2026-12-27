"""Linked Second Brain for domain expertise (trading, ecommerce, marketing, business).

Runs as a separate SQLite database (data/domain_brain.sqlite3) linked directly
to Zeno's main Brain so personal conversation memory and specialized domain
knowledge stay cleanly organized yet work together as "two brains, one body".
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
import unicodedata

from .config import DATA_DIR

DOMAINS = (
    "software", "sales", "ops", "research", "qa", "policy", "content", "school",
    "trading", "ecommerce", "marketing", "business", "automation",
    "academics", "admin", "events", "study", "general",
)
STATUSES = ("active", "reference", "review", "archived")
RECALLABLE = ("active", "reference")
ENTITY_KINDS = ("person", "project", "organization", "concept", "place")
ENTITY_RELATIONS = ("related_to", "works_on", "part_of", "depends_on", "supports", "located_in")

KINDS = ("strategy", "playbook", "rule", "insight", "sop", "checklist", "policy", "lesson", "note")


def requested_note_id(query: str) -> int | None:
    match = re.match(r"(?i)^using my saved note #(\d{1,18})\b", query.strip())
    return int(match[1]) if match else None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS domain_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'note',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user',
    confidence REAL NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL DEFAULT 'active',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_domain_entries_domain ON domain_entries(domain, updated_at DESC);
CREATE TABLE IF NOT EXISTS domain_links (
    from_id INTEGER NOT NULL,
    to_id INTEGER NOT NULL,
    relation TEXT NOT NULL DEFAULT 'related_to',
    created_at REAL NOT NULL,
    PRIMARY KEY (from_id, to_id, relation)
);
CREATE INDEX IF NOT EXISTS idx_domain_links_to ON domain_links(to_id);
CREATE TABLE IF NOT EXISTS graph_entities (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, normalized TEXT NOT NULL,
    UNIQUE(kind, normalized)
);
CREATE TABLE IF NOT EXISTS graph_assertions (
    id INTEGER PRIMARY KEY, subject INTEGER NOT NULL, relation TEXT NOT NULL, object INTEGER NOT NULL,
    note_id INTEGER NOT NULL, UNIQUE(subject, relation, object, note_id)
);
CREATE INDEX IF NOT EXISTS idx_graph_evidence ON graph_assertions(note_id);
CREATE INDEX IF NOT EXISTS idx_graph_subject ON graph_assertions(subject);
CREATE INDEX IF NOT EXISTS idx_graph_object ON graph_assertions(object);
CREATE TRIGGER IF NOT EXISTS clean_unused_graph_entities AFTER DELETE ON graph_assertions BEGIN
    DELETE FROM graph_entities WHERE id IN (OLD.subject, OLD.object)
      AND NOT EXISTS (SELECT 1 FROM graph_assertions WHERE subject=graph_entities.id OR object=graph_entities.id);
END;
CREATE TABLE IF NOT EXISTS note_embeddings (
    entry_id INTEGER PRIMARY KEY, updated_at REAL NOT NULL, model TEXT NOT NULL, vector BLOB NOT NULL
);
"""

_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "what", "how", "why",
    "who", "where", "when", "can", "could", "would", "should", "will", "just",
    "about", "into", "your", "have", "has", "been", "are", "was", "were", "you",
    "they", "them", "our", "but", "not", "all", "any", "some", "more", "very",
    "like", "give", "tell", "show", "make", "need", "want", "please", "help",
    "know", "think", "also", "then", "than", "does", "did", "done", "use",
    "using", "used", "my", "me", "its", "it's", "one", "two", "get", "got",
}

_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "trading": (
        "trade", "trading", "strategy", "strategies", "backtest", "chart",
        "candle", "candlestick", "rsi", "macd", "ema", "sma", "moving average",
        "stop loss", "stoploss", "take profit", "risk management", "position size",
        "drawdown", "win rate", "risk reward", "crypto", "btc", "eth", "sol",
        "stock", "stocks", "equity", "equities", "forex", "options", "futures",
        "portfolio", "market", "bull", "bear", "breakout", "swing", "scalp",
        "intraday", "liquidity", "orderbook", "paper trade", "broker",
    ),
    "ecommerce": (
        "ecommerce", "e-commerce", "ecom", "dropship", "dropshipping", "shopify",
        "woocommerce", "store", "product", "sku", "supplier", "inventory",
        "margin", "markup", "breakeven", "unit economics", "aov", "ltv", "cac",
        "checkout", "cart", "fulfillment", "shipping", "refund", "listing",
        "conversion", "upsell", "cross-sell", "bundle", "competitor price",
    ),
    "marketing": (
        "marketing", "ad", "ads", "advertising", "campaign", "funnel", "roas",
        "ctr", "cpc", "cpm", "seo", "content", "reel", "reels", "short", "shorts",
        "hook", "copywriting", "offer", "positioning", "audience", "persona",
        "email", "newsletter", "instagram", "tiktok", "youtube", "meta ads",
        "google ads", "landing page", "lead", "leads", "conversion rate", "brand",
    ),
    "business": (
        "business", "revenue", "profit", "pricing", "price", "sales", "growth",
        "workflow", "sop", "operations", "ops", "client", "clients", "crm",
        "retention", "churn", "kpi", "metrics", "roadmap", "launch", "pitch",
        "proposal", "competitor", "competitors", "moat", "budget", "cashflow",
        "cash flow", "margin", "scale", "scaling", "automation",
    ),
    "automation": (
        "automate", "automation", "workflow", "macro", "schedule", "watcher",
        "pipeline", "orchestrator", "smart home", "home assistant", "tuya",
        "kasa", "script", "integration", "api", "webhook", "cron",
    ),
    "academics": (
        "syllabus", "curriculum", "lesson", "lesson plan", "classroom", "teacher",
        "teachers", "faculty", "subject", "chapter", "lecture", "grading",
        "rubric", "pedagogy", "timetable", "school",
    ),
    "admin": (
        "policy", "circular", "notice", "attendance", "parent", "parents",
        "principal", "admission", "admissions", "fee", "fees", "transport",
        "discipline", "compliance", "inspection", "staff", "school management",
    ),
    "events": (
        "assembly", "annual day", "sports day", "event", "events", "seminar",
        "workshop", "competition", "parent meeting", "ptm", "exhibition", "tour",
    ),
    "study": (
        "exam", "exams", "quiz", "flashcard", "flashcards", "revision", "revise",
        "homework", "assignment", "assignments", "notes", "textbook", "formula",
        "concept", "study", "study plan", "test prep", "active recall",
    ),
}

_ALL_DOMAIN_TRIGGERS = tuple(
    sorted({kw for words in _DOMAIN_KEYWORDS.values() for kw in words}, key=len, reverse=True)
)

_STARTER_FRAMEWORKS: tuple[dict, ...] = (
    {
        "domain": "trading",
        "kind": "checklist",
        "title": "Position Sizing & Risk Management Checklist",
        "tags": "risk,position-sizing,stop-loss,drawdown,trading",
        "content": (
            "1. Cap risk per trade at 0.5%-1.5% of account equity before entering.\n"
            "2. Define invalidation (stop loss) from market structure, not hope.\n"
            "3. Verify reward-to-risk is at least 2:1 after fees and slippage.\n"
            "4. Set a daily max loss stop (2%-3%): pause trading when hit.\n"
            "5. Backtest and paper-trade any new strategy before risking real capital."
        ),
    },
    {
        "domain": "ecommerce",
        "kind": "playbook",
        "title": "Product Unit Economics & Margin Gate",
        "tags": "margin,breakeven,pricing,roas,ecommerce,dropshipping",
        "content": (
            "Contribution margin = Selling Price - COGS - Shipping - Payment Fees - Expected Returns.\n"
            "Target >= 3x markup or >= 55% gross margin for paid-traffic products.\n"
            "Break-even ROAS = Selling Price / Contribution Margin before ads.\n"
            "Never scale ads before verifying delivery time, refund rate, and repeat-order potential."
        ),
    },
    {
        "domain": "marketing",
        "kind": "playbook",
        "title": "Short-Form Hook & Conversion Funnel Framework",
        "tags": "hook,funnel,ads,reels,shorts,ctr,marketing,offer",
        "content": (
            "First 2 seconds (Hook): call out a specific pain point, surprising result, or pattern interrupt.\n"
            "Middle (Proof): show the product or mechanism working in real context, not vague adjectives.\n"
            "End (Single CTA): one clear next step (link, comment keyword, or landing page offer).\n"
            "Track Hook Rate (3s views), CTR, Landing Page Conversion Rate, and CAC separately to diagnose drop-offs."
        ),
    },
    {
        "domain": "business",
        "kind": "sop",
        "title": "Weekly Business & Automation Review SOP",
        "tags": "sop,kpi,revenue,workflow,operations,business",
        "content": (
            "1. Review revenue, gross margin, cash on hand, and overdue orders/invoices.\n"
            "2. Identify the single biggest bottleneck (traffic, conversion, fulfillment, or retention).\n"
            "3. Pick 1 repeatable manual task to automate next week with an approval gate.\n"
            "4. Log what worked and what failed directly into the Second Brain so future plans improve."
        ),
    },
)


_MODE_PACKS: dict[str, tuple[dict, ...]] = {
    "school": (
        {
            "domain": "admin",
            "kind": "policy",
            "title": "School Circular & Parent Notice Checklist",
            "tags": "circular,notice,parents,school,admin,approval",
            "content": (
                "1. State purpose, exact date/time, and venue in the first two lines.\n"
                "2. Specify target audience (grade/section/staff/parents) and required action.\n"
                "3. Include deadline, contact person, and any fee/permission slip note.\n"
                "4. Mark draft as reviewed/approved before sending or printing."
            ),
        },
        {
            "domain": "academics",
            "kind": "sop",
            "title": "45-Minute Structured Lesson Plan Template",
            "tags": "lesson,teaching,classroom,academics,school",
            "content": (
                "0-5 min: Hook / recap of prior lesson with one diagnostic question.\n"
                "5-20 min: Core concept explanation with 1 worked example.\n"
                "20-35 min: Guided practice / pair problem solving.\n"
                "35-45 min: Exit ticket (2 quick recall questions) + homework clarity."
            ),
        },
    ),
    "student": (
        {
            "domain": "study",
            "kind": "playbook",
            "title": "Active Recall & Spaced Revision Loop",
            "tags": "study,exam,flashcards,revision,spaced-repetition",
            "content": (
                "1. After reading a chapter, close notes and write 5 key points from memory.\n"
                "2. Convert weak points into Q/A flashcards (`card add`).\n"
                "3. Review due cards daily using Leitner boxes (1d, 3d, 7d, 14d, 30d).\n"
                "4. Focus the last 48 hours before an exam on Box 1-2 cards and timed past questions."
            ),
        },
    ),
}


def _normalize_domain(domain: str) -> str:
    low = (domain or "").strip().lower().replace("-", "").replace("_", "")
    aliases = {
        "ecom": "ecommerce", "store": "ecommerce", "shop": "ecommerce",
        "dropship": "ecommerce", "dropshipping": "ecommerce",
        "trade": "trading", "market": "trading", "markets": "trading",
        "crypto": "trading", "stocks": "trading", "finance": "trading",
        "mkt": "marketing", "ads": "marketing", "growth": "marketing",
        "content": "marketing", "seo": "marketing", "brand": "marketing",
        "biz": "business", "ops": "business", "operations": "business",
        "strategy": "business", "sales": "business",
        "auto": "automation", "workflow": "automation", "workflows": "automation",
        "home": "automation", "smarthome": "automation",
        "school": "admin", "policy": "admin", "circular": "admin", "notice": "admin",
        "teacher": "academics", "teaching": "academics", "curriculum": "academics",
        "syllabus": "academics", "lesson": "academics", "class": "academics",
        "event": "events", "ptm": "events", "assembly": "events",
        "exam": "study", "exams": "study", "quiz": "study",
        "flashcard": "study", "flashcards": "study", "revision": "study",
        "homework": "study", "assignment": "study",
    }
    if low in DOMAINS:
        return low
    resolved = aliases.get(low, (domain or "general").strip().lower())
    return resolved if resolved in DOMAINS else "general"


def _normalize_kind(kind: str) -> str:
    low = (kind or "note").strip().lower()
    return low if low in KINDS else "note"


_CONCEPT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "discount": ("margin", "pricing", "promotion", "bundle"),
    "prices": ("margin", "pricing", "price"),
    "risk": ("loss", "drawdown", "stop", "stoploss", "position", "sizing"),
    "loss": ("risk", "drawdown", "stop", "stoploss"),
    "stop": ("stoploss", "invalidation", "risk", "exit"),
    "profit": ("margin", "markup", "revenue", "return", "target"),
    "margin": ("profit", "markup", "breakeven", "cogs", "pricing"),
    "price": ("pricing", "markup", "margin", "cost", "breakeven"),
    "ads": ("roas", "cac", "ctr", "campaign", "funnel", "marketing"),
    "ad": ("roas", "cac", "ctr", "campaign", "funnel", "marketing"),
    "roas": ("ads", "marketing", "breakeven", "margin", "funnel"),
    "hook": ("reel", "short", "shorts", "content", "ctr", "conversion"),
    "sales": ("revenue", "deal", "crm", "conversion", "funnel", "client"),
    "notice": ("circular", "policy", "parent", "parents", "admin", "school"),
    "circular": ("notice", "policy", "parent", "parents", "admin", "school"),
    "exam": ("quiz", "test", "revision", "flashcard", "flashcards", "study"),
    "test": ("exam", "quiz", "revision", "flashcard", "study"),
    "revise": ("revision", "flashcard", "flashcards", "recall", "study", "exam"),
    "study": ("exam", "revision", "flashcards", "recall", "homework"),
    "lesson": ("teaching", "classroom", "syllabus", "curriculum", "academics"),
}


def _expand_terms(terms: list[str]) -> tuple[list[str], list[str]]:
    """Return (exact_terms, expanded_synonym_terms) without duplicates."""
    exact = list(terms)
    seen = set(exact)
    expanded: list[str] = []
    for t in exact:
        for syn in _CONCEPT_SYNONYMS.get(t, ()):
            if syn not in seen:
                seen.add(syn)
                expanded.append(syn)
    return exact, expanded[:16]


def _keywords(text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z0-9][a-zA-Z0-9_-]{2,}", (text or "").lower())
    seen: list[str] = []
    for w in words:
        if w not in _STOP_WORDS and w not in seen:
            seen.append(w)
    return seen[:16]


def detect_domains(text: str) -> list[str]:
    low = f" {(text or '').lower()} "
    hits: list[str] = []
    for domain, kws in _DOMAIN_KEYWORDS.items():
        if any((f" {kw} " in low or kw in low) if " " in kw else re.search(rf"\b{re.escape(kw)}\b", low) for kw in kws):
            hits.append(domain)
    return hits


def is_domain_query(text: str) -> bool:
    low = (text or "").lower()
    if "brain2" in low or "second brain" in low or "playbook" in low:
        return True
    return bool(detect_domains(low))


def _graph_terms(note) -> set[str]:
    """Use explicit tags and title words, excluding category labels and generic filler."""
    general = set(DOMAINS) | set(KINDS) | {"auto", "learned", "extracted", "saved", "related"}
    return set(_keywords(f'{note["title"]} {note["tags"]}')) - general


class SecondBrain:
    """Dedicated SQLite knowledge graph for business, trading, ecommerce, and marketing."""

    def __init__(self, db_path: Path | str | None = None, *, seed: bool = True):
        self._is_memory = str(db_path) == ":memory:"
        self.db_path = Path(":memory:") if self._is_memory else (
            Path(db_path) if db_path is not None else DATA_DIR / "domain_brain.sqlite3"
        )
        if not self._is_memory:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._mem_conn = (
            sqlite3.connect(":memory:", check_same_thread=False) if self._is_memory else None
        )
        if self._mem_conn is not None:
            self._mem_conn.row_factory = sqlite3.Row
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            self._init_fts(conn)
        if seed:
            self._seed_once()

    def _init_fts(self, conn: sqlite3.Connection) -> None:
        """Enable SQLite FTS5 full-text search when compiled in (fallback to keyword scoring)."""
        self._has_fts = False
        try:
            conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS domain_entries_fts USING fts5("
                "entry_id UNINDEXED, domain, title, tags, content)"
            )
            self._has_fts = True
            # Backfill index once if entries exist without FTS rows
            n_entries = int(conn.execute("SELECT COUNT(*) FROM domain_entries").fetchone()[0])
            n_fts = int(conn.execute("SELECT COUNT(*) FROM domain_entries_fts").fetchone()[0])
            if n_entries != n_fts:
                conn.execute("DELETE FROM domain_entries_fts")
                conn.execute(
                    "INSERT INTO domain_entries_fts(entry_id, domain, title, tags, content) "
                    "SELECT id, domain, title, tags, content FROM domain_entries"
                )
        except sqlite3.OperationalError:
            self._has_fts = False

    def _sync_fts(self, conn: sqlite3.Connection, entry_id: int, domain: str, title: str, tags: str, content: str) -> None:
        if not getattr(self, "_has_fts", False):
            return
        try:
            conn.execute("DELETE FROM domain_entries_fts WHERE entry_id=?", (int(entry_id),))
            conn.execute(
                "INSERT INTO domain_entries_fts(entry_id, domain, title, tags, content) VALUES (?,?,?,?,?)",
                (int(entry_id), domain, title, tags, content),
            )
        except sqlite3.OperationalError:
            pass

    def _delete_fts(self, conn: sqlite3.Connection, entry_id: int) -> None:
        if not getattr(self, "_has_fts", False):
            return
        try:
            conn.execute("DELETE FROM domain_entries_fts WHERE entry_id=?", (int(entry_id),))
        except sqlite3.OperationalError:
            pass

    @contextmanager
    def _connect(self):
        with self._lock:
            if self._mem_conn is not None:
                with self._mem_conn:
                    yield self._mem_conn
                return
            conn = sqlite3.connect(str(self.db_path), timeout=5.0)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def close(self) -> None:
        with self._lock:
            if self._mem_conn is not None:
                try:
                    self._mem_conn.close()
                except Exception:
                    pass
                self._mem_conn = None

    def _seed_once(self) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='seeded_v1'").fetchone()
            if row:
                return
            count = int(conn.execute("SELECT COUNT(*) FROM domain_entries").fetchone()[0])
        if count == 0:
            self.seed_defaults()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('seeded_v1', ?)",
                (str(time.time()),),
            )

    def seed_defaults(self) -> int:
        added = 0
        with self._connect() as conn:
            existing_titles = {
                str(r[0]).lower()
                for r in conn.execute("SELECT title FROM domain_entries").fetchall()
            }
        ids_by_domain: dict[str, int] = {}
        for item in _STARTER_FRAMEWORKS:
            if item["title"].lower() in existing_titles:
                continue
            entry_id = self.save(
                domain=item["domain"],
                kind=item["kind"],
                title=item["title"],
                content=item["content"],
                tags=item["tags"],
                source="framework-template",
                confidence=0.95,
                status="reference",
            )
            ids_by_domain[item["domain"]] = entry_id
            added += 1
        if "ecommerce" in ids_by_domain and "marketing" in ids_by_domain:
            self.link(ids_by_domain["ecommerce"], ids_by_domain["marketing"], "feeds_into")
        if "marketing" in ids_by_domain and "business" in ids_by_domain:
            self.link(ids_by_domain["marketing"], ids_by_domain["business"], "measured_in")
        if "trading" in ids_by_domain and "business" in ids_by_domain:
            self.link(ids_by_domain["trading"], ids_by_domain["business"], "reviewed_in")
        return added

    def save(
        self,
        domain: str,
        title: str,
        content: str,
        *,
        kind: str = "note",
        tags: str = "",
        source: str = "user",
        confidence: float = 1.0,
        status: str = "active",
        overwrite: bool = True,
    ) -> int:
        from .conversation import redact_command

        dom = _normalize_domain(domain)
        knd = _normalize_kind(kind)
        if any(redact_command(value) != value for value in (title, content, tags, source) if value):
            raise ValueError("Remove credentials or payment card details before saving.")
        clean_title = (title or "").strip()[:180]
        clean_content = (content or "").strip()[:12000]
        if not clean_title or not clean_content:
            raise ValueError("Title and content are required.")
        clean_tags = ", ".join(
            t.strip().lower() for t in re.split(r"[,;\s]+", str(tags or "")) if t.strip()
        )[:300]
        now = time.time()
        conf = max(0.0, min(1.0, float(confidence)))
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM domain_entries WHERE lower(domain)=? AND lower(title)=?",
                (dom, clean_title.lower()),
            ).fetchone()
            if existing and not overwrite:
                return 0
            if existing:
                entry_id = int(existing[0])
                conn.execute(
                    "UPDATE domain_entries SET kind=?, content=?, tags=?, source=?, "
                    "confidence=?, status=?, updated_at=? WHERE id=?",
                    (knd, clean_content, clean_tags, str(source or "user")[:120],
                     conf, str(status or "active")[:40], now, entry_id),
                )
            else:
                cur = conn.execute(
                    "INSERT INTO domain_entries "
                    "(domain, kind, title, content, tags, source, confidence, status, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (dom, knd, clean_title, clean_content, clean_tags,
                     str(source or "user")[:120], conf, str(status or "active")[:40], now, now),
                )
                entry_id = int(cur.lastrowid)
            self._sync_fts(conn, entry_id, dom, clean_title, clean_tags, clean_content)
        return entry_id

    def get(self, entry_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM domain_entries WHERE id=?", (int(entry_id),)
            ).fetchone()
        return dict(row) if row else None

    def delete(self, entry_id: int) -> bool:
        eid = int(entry_id)
        with self._connect() as conn:
            conn.execute("DELETE FROM domain_links WHERE from_id=? OR to_id=?", (eid, eid))
            self._delete_fts(conn, eid)
            conn.execute("DELETE FROM note_embeddings WHERE entry_id=?", (eid,))
            conn.execute("DELETE FROM graph_assertions WHERE note_id=?", (eid,))
            cur = conn.execute("DELETE FROM domain_entries WHERE id=?", (eid,))
            return cur.rowcount > 0

    def link(self, from_id: int, to_id: int, relation: str = "related_to") -> bool:
        a, b = int(from_id), int(to_id)
        if a == b:
            return False
        rel = re.sub(r"[^a-zA-Z0-9_-]+", "_", (relation or "related_to").strip().lower())[:40] or "related_to"
        with self._connect() as conn:
            found = conn.execute(
                "SELECT COUNT(*) FROM domain_entries WHERE id IN (?, ?)", (a, b)
            ).fetchone()[0]
            if int(found) < 2:
                return False
            conn.execute(
                "INSERT OR IGNORE INTO domain_links(from_id, to_id, relation, created_at) "
                "VALUES (?,?,?,?)",
                (a, b, rel, time.time()),
            )
        return True

    def unlink(self, from_id: int, to_id: int, relation: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM domain_links WHERE from_id=? AND to_id=? AND relation=?",
                (from_id, to_id, relation),
            )
            return cur.rowcount > 0

    def update(self, entry_id: int, *, title: str, content: str, tags: str,
               domain: str, kind: str, status: str, version: float) -> dict | None:
        """Edit by ID so renaming or recategorizing never detaches existing links."""
        from .private_text import mask_secrets

        title, content = title.strip(), content.strip()
        if not title or not content or len(title) > 180 or len(content) > 12000 or len(tags) > 300:
            raise ValueError("Enter a title and note within the field limits.")
        if status not in STATUSES:
            raise ValueError("Choose a valid note status.")
        if any(mask_secrets(value) != value for value in (title, content, tags)):
            raise ValueError("Remove credentials or payment card details before saving.")
        domain, kind = _normalize_domain(domain), _normalize_kind(kind)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT updated_at FROM domain_entries WHERE id=?", (entry_id,)).fetchone()
            if current is None:
                return None
            if current["updated_at"] != version:
                raise ValueError("This note changed elsewhere. Reopen it before saving.")
            duplicate = conn.execute(
                "SELECT id FROM domain_entries WHERE domain=? AND lower(title)=lower(?) AND id<>?",
                (domain, title, entry_id),
            ).fetchone()
            if duplicate:
                raise ValueError("A note with that title already exists in this category.")
            conn.execute(
                "UPDATE domain_entries SET title=?,content=?,tags=?,domain=?,kind=?,status=?,updated_at=? WHERE id=?",
                (title, content, tags.strip(), domain, kind, status, time.time(), entry_id),
            )
            self._sync_fts(conn, entry_id, domain, title, tags.strip(), content)
            return dict(conn.execute("SELECT * FROM domain_entries WHERE id=?", (entry_id,)).fetchone())

    def neighbors(self, entry_id: int, *, limit: int = 30) -> list[dict]:
        eid = int(entry_id)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT e.*, l.relation, 'out' AS direction FROM domain_links l "
                "JOIN domain_entries e ON e.id = l.to_id WHERE l.from_id=? "
                "UNION ALL "
                "SELECT e.*, l.relation, 'in' AS direction FROM domain_links l "
                "JOIN domain_entries e ON e.id = l.from_id WHERE l.to_id=? "
                "ORDER BY updated_at DESC, id DESC LIMIT ?",
                (eid, eid, max(1, min(limit, 100))),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _entity(conn, label: str, kind: str) -> int:
        from .private_text import mask_secrets

        if not isinstance(label, str) or not isinstance(kind, str) or kind not in ENTITY_KINDS:
            raise ValueError("Choose an entity type and name.")
        name = " ".join(unicodedata.normalize("NFKC", label).split())
        if not 1 <= len(name) <= 100 or mask_secrets(name) != name:
            raise ValueError("Enter an entity name without credentials.")
        normalized = name.casefold()
        conn.execute("INSERT OR IGNORE INTO graph_entities(kind,name,normalized) VALUES (?,?,?)",
                     (kind, name, normalized))
        return conn.execute("SELECT id FROM graph_entities WHERE kind=? AND normalized=?",
                            (kind, normalized)).fetchone()[0]

    def add_assertion(self, note_id: int, subject: str, subject_kind: str, relation: str,
                      object_name: str, object_kind: str) -> None:
        if relation not in ENTITY_RELATIONS:
            raise ValueError("Choose a relationship.")
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM domain_entries WHERE id=?", (note_id,)).fetchone() is None:
                raise ValueError("Choose an existing note as evidence.")
            start = self._entity(conn, subject, subject_kind)
            end = self._entity(conn, object_name, object_kind)
            if start == end:
                raise ValueError("Choose two different entities.")
            conn.execute("INSERT OR IGNORE INTO graph_assertions(subject,relation,object,note_id) VALUES (?,?,?,?)",
                         (start, relation, end, note_id))

    def remove_assertion(self, note_id: int, assertion_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute("DELETE FROM graph_assertions WHERE id=? AND note_id=?",
                               (assertion_id, note_id))
            return bool(row.rowcount)

    @staticmethod
    def _assertions(conn, note_id):
        return [dict(row) for row in conn.execute(
            """SELECT a.id, a.relation, a.note_id, s.name AS subject, s.kind AS subject_kind,
                      o.name AS object, o.kind AS object_kind
               FROM graph_assertions a JOIN graph_entities s ON a.subject=s.id
               JOIN graph_entities o ON a.object=o.id
               WHERE a.note_id=? ORDER BY a.id DESC LIMIT 30""", (note_id,),
        )]

    def graph(self, *, domain: str | None = None, query: str = "", focus: int | None = None,
              status: str | None = None) -> dict | None:
        """Return a bounded graph plus a separate set of explainable link suggestions."""
        note = None
        if focus is not None:
            note = self.get(focus)
            if note is None:
                return None
            nearby = self.neighbors(focus, limit=18)
            entries = {item["id"]: item for item in nearby}
            entries = {focus: note} | entries
        else:
            matches = (self.recall(query, domain=domain, limit=40, status=status) if query
                       else self.list_entries(domain, limit=24, status=status))
            entries = {item["id"]: item for item in matches[:24]}
        ids = tuple(entries)
        with self._connect() as conn:
            edges = []
            if ids:
                marks = ",".join("?" for _ in ids)
                rows = conn.execute(
                    f"SELECT from_id, to_id, relation FROM domain_links "
                    f"WHERE from_id IN ({marks}) AND to_id IN ({marks}) "
                    "ORDER BY created_at DESC, from_id, to_id, relation LIMIT 100", (*ids, *ids),
                )
                edges = [dict(row) for row in rows]
            suggestions = []
            if focus is not None and note["status"] == "active":
                rows = conn.execute(
                    """SELECT id, title, tags, kind, domain, updated_at FROM domain_entries
                       WHERE id<>? AND status='active' AND source<>'framework-template'
                         AND NOT EXISTS (
                            SELECT 1 FROM domain_links l
                            WHERE (l.from_id=? AND l.to_id=domain_entries.id)
                               OR (l.to_id=? AND l.from_id=domain_entries.id)
                         )
                       ORDER BY updated_at DESC LIMIT 250""", (focus, focus, focus),
                )
                source_terms = _graph_terms(note)
                ranked = []
                for row in rows:
                    common = source_terms & _graph_terms(row)
                    if len(common) >= 2:
                        ranked.append((len(common), row["updated_at"], dict(row), sorted(common)[:5]))
                ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
                suggestions = [{"id": row["id"], "title": row["title"], "domain": row["domain"],
                                "terms": terms} for _, _, row, terms in ranked[:6]]
            assertions = self._assertions(conn, focus) if focus is not None else []
        return {"focus": focus, "preview": note["content"][:280] if note else "", "entities": assertions, "nodes": [
            {key: entry[key] for key in ("id", "title", "kind", "domain", "status", "source")}
            for entry in entries.values()], "edges": edges, "suggestions": suggestions}

    def list_entries(self, domain: str | None = None, limit: int = 30, *, status: str | None = None) -> list[dict]:
        lim = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if domain:
                dom = _normalize_domain(domain)
                rows = conn.execute(
                    "SELECT * FROM domain_entries WHERE domain=? AND (? IS NULL OR status=?) ORDER BY updated_at DESC LIMIT ?",
                    (dom, status, status, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM domain_entries WHERE ? IS NULL OR status=? ORDER BY updated_at DESC LIMIT ?",
                    (status, status, lim),
                ).fetchall()
        return [dict(r) for r in rows]

    def seed_pack(self, pack: str) -> int:
        key = (pack or "").strip().lower()
        if key in ("default", "business", "trader", "all"):
            added = self.seed_defaults()
            if key == "all":
                for p in _MODE_PACKS:
                    added += self.seed_pack(p)
            return added
        items = _MODE_PACKS.get(key, ())
        if not items:
            return 0
        added = 0
        with self._connect() as conn:
            existing_titles = {
                str(r[0]).lower()
                for r in conn.execute("SELECT title FROM domain_entries").fetchall()
            }
        for item in items:
            if item["title"].lower() in existing_titles:
                continue
            self.save(
                domain=item["domain"],
                kind=item["kind"],
                title=item["title"],
                content=item["content"],
                tags=item["tags"],
                source="framework-template",
                confidence=0.95,
                status="reference",
            )
            added += 1
        return added

    def recall(
        self,
        query: str,
        *,
        domain: str | None = None,
        preferred_domains: tuple[str, ...] | list[str] = (),
        limit: int = 6,
        status: str | None = "recallable",
    ) -> list[dict]:
        q_terms, syn_terms = _expand_terms(_keywords(query))
        title_query = " ".join(q_terms)
        all_fts_terms = (q_terms + syn_terms)[:12]
        matched_domains = [_normalize_domain(domain)] if domain else detect_domains(query)
        preferred = {_normalize_domain(d) for d in preferred_domains or ()}
        with self._connect() as conn:
            fts_ids: list[int] = []
            if all_fts_terms and getattr(self, "_has_fts", False):
                fts_q = " OR ".join(f'"{t.replace(chr(34), "")}"' for t in all_fts_terms)
                try:
                    fts_rows = conn.execute(
                        "SELECT f.entry_id FROM domain_entries_fts f JOIN domain_entries e ON e.id=f.entry_id "
                        "WHERE domain_entries_fts MATCH ? AND (? IS NULL OR e.status=? OR (?='recallable' AND e.status IN ('active','reference'))) "
                        "AND (? IS NULL OR e.domain=?) ORDER BY bm25(domain_entries_fts) LIMIT 80",
                        (fts_q, status, status, status, matched_domains[0] if domain else None,
                         matched_domains[0] if domain else None),
                    ).fetchall()
                    fts_ids = [int(r[0]) for r in fts_rows]
                except sqlite3.OperationalError:
                    fts_ids = []
            if fts_ids:
                placeholders = ",".join("?" for _ in fts_ids)
                rows = conn.execute(
                    f"SELECT * FROM domain_entries WHERE id IN ({placeholders})",
                    tuple(fts_ids),
                ).fetchall()
            else:
                category = matched_domains[0] if domain else None
                rows = conn.execute(
                    "SELECT * FROM domain_entries WHERE (? IS NULL OR status=? OR (?='recallable' AND status IN ('active','reference'))) AND (? IS NULL OR domain=?) "
                    "ORDER BY updated_at DESC LIMIT 300", (status, status, status, category, category),
                ).fetchall()
        fts_bonus = {eid: max(0.5, 2.5 - idx * 0.08) for idx, eid in enumerate(fts_ids)}
        scored: list[tuple[float, dict]] = []
        for raw in rows:
            item = dict(raw)
            title = str(item["title"]).lower()
            tags = str(item["tags"]).lower()
            body = str(item["content"]).lower()
            evidence = any(t in title or t in tags or t in body for t in all_fts_terms)
            if all_fts_terms and not evidence:
                continue
            score = fts_bonus.get(int(item["id"]), 0.0)
            if title_query and title_query == " ".join(_keywords(title)):
                score += 12.0
            if item["domain"] in matched_domains:
                score += 2.0
            if item["domain"] in preferred:
                score += 0.75
            for term in q_terms:
                if term in title:
                    score += 3.0
                if term in tags:
                    score += 2.2
                if term in body:
                    score += 1.0
            for syn in syn_terms:
                if syn in title:
                    score += 1.8
                if syn in tags:
                    score += 1.4
                if syn in body:
                    score += 0.6
            if item["status"] == "active":
                score += 0.25
            if score >= (1.0 if (q_terms or domain) else 0.0):
                item["score"] = round(score, 2)
                scored.append((score, item))
        scored.sort(key=lambda pair: (pair[0], pair[1]["updated_at"]), reverse=True)
        return [item for _, item in scored[: max(1, min(40, int(limit)))]]

    def use_semantic_chat(self) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='semantic_chat'").fetchone()
            return bool(row and row["value"] == "1")

    def set_semantic_chat(self, enabled: bool) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('semantic_chat',?)",
                         ("1" if enabled else "0",))

    def embedding_status(self) -> dict:
        from .memory_search import EMBEDDING_MODEL, INDEX_LIMIT

        with self._connect() as conn:
            eligible = conn.execute("SELECT COUNT(*) FROM domain_entries WHERE status='active'").fetchone()[0]
            indexed = conn.execute(
                "SELECT COUNT(*) FROM note_embeddings v JOIN domain_entries n ON n.id=v.entry_id "
                "WHERE n.status='active' AND n.updated_at=v.updated_at AND v.model=?", (EMBEDDING_MODEL,),
            ).fetchone()[0]
        return {"model": EMBEDDING_MODEL, "indexed": indexed, "eligible": eligible, "limit": INDEX_LIMIT}

    def reindex_embeddings(self) -> int:
        """Index a small explicit batch. Ollama is loopback only and no model is pulled."""
        from .memory_search import BATCH_SIZE, EMBEDDING_MODEL, INDEX_LIMIT, local_embeddings, pack

        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """WITH eligible AS (
                        SELECT * FROM domain_entries WHERE status='active'
                        ORDER BY updated_at DESC,id DESC LIMIT ?
                    )
                    SELECT e.* FROM eligible e LEFT JOIN note_embeddings v ON v.entry_id=e.id
                    WHERE v.entry_id IS NULL OR v.updated_at<>e.updated_at OR v.model<>?
                    ORDER BY e.updated_at DESC,e.id DESC LIMIT ?""", (INDEX_LIMIT, EMBEDDING_MODEL, BATCH_SIZE),
                ).fetchall()
        if not rows:
            return 0
        vectors = local_embeddings([f"{row['title']}\n{row['tags']}\n{row['content']}" for row in rows], timeout=35)
        count = 0
        with self._connect() as conn:
            for row, vector in zip(rows, vectors):
                saved = conn.execute(
                    "INSERT OR REPLACE INTO note_embeddings "
                    "SELECT id,updated_at,?,? FROM domain_entries WHERE id=? AND updated_at=? AND status='active'",
                    (EMBEDDING_MODEL, pack(vector), row["id"], row["updated_at"]),
                )
                count += saved.rowcount
            conn.execute(
                "DELETE FROM note_embeddings WHERE entry_id NOT IN (SELECT id FROM domain_entries "
                "WHERE status='active' ORDER BY updated_at DESC,id DESC LIMIT ?)", (INDEX_LIMIT,),
            )
        return count

    def hybrid_recall(self, query: str, *, domain=None, status="active", limit=20,
                      preferred_domains=()) -> tuple[list[dict], bool]:
        from .memory_search import EMBEDDING_MODEL, INDEX_LIMIT, cosine, fuse_rankings, local_embeddings
        from .private_text import mask_secrets
        import requests

        lexical = self.recall(query, domain=domain, status=status, limit=limit,
                              preferred_domains=preferred_domains)
        if not query.strip() or status not in ("active", "recallable", None) or mask_secrets(query) != query:
            return lexical, False
        category = _normalize_domain(domain) if domain else None
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT v.entry_id, v.vector, v.updated_at FROM note_embeddings v JOIN domain_entries e ON v.entry_id=e.id
                   WHERE e.status='active' AND e.updated_at=v.updated_at AND v.model=?
                     AND (? IS NULL OR e.domain=?) ORDER BY e.updated_at DESC LIMIT ?""",
                (EMBEDDING_MODEL, category, category, INDEX_LIMIT),
            ).fetchall()
        if not rows:
            return lexical, False
        try:
            vector, = local_embeddings([query], timeout=4)
        except (requests.RequestException, ValueError, TypeError):
            return lexical, False
        ranking = sorted(((cosine(vector, row["vector"]), row["entry_id"]) for row in rows), reverse=True)
        semantic_ids = [eid for score, eid in ranking if score >= .36]
        ids = fuse_rankings([item["id"] for item in lexical], semantic_ids)
        lexical_revisions = {item["id"]: item["updated_at"] for item in lexical}
        semantic_matches = set(semantic_ids)
        semantic_revisions = {row["entry_id"]: row["updated_at"] for row in rows if row["entry_id"] in semantic_matches}
        hits = []
        for eid in ids:
            item = self.get(eid)
            if item and item["updated_at"] in (lexical_revisions.get(eid), semantic_revisions.get(eid)) and (
                    status is None or item["status"] == status
                    or (status == "recallable" and item["status"] in RECALLABLE)):
                hits.append(item)
                if len(hits) >= limit:
                    break
        return hits, True

    def context_for(
        self,
        query: str,
        *,
        preferred_domains: tuple[str, ...] | list[str] = (),
        limit: int = 4,
    ) -> list[dict]:
        """Ground domain questions, named notes, and opted-in semantic queries."""
        note_ref = requested_note_id(query)
        if note_ref is not None:
            note = self.get(note_ref)
            hits = [note] if note is not None and note["status"] in RECALLABLE else []
        else:
            domain_query = is_domain_query(query)
            use_semantics = self.use_semantic_chat()
            if use_semantics and _keywords(query):
                hits, _ = self.hybrid_recall(query, status="recallable" if domain_query else "active",
                                             preferred_domains=preferred_domains, limit=limit)
            elif domain_query:
                hits = self.recall(query, preferred_domains=preferred_domains, limit=limit)
            else:
                phrase = " ".join(_keywords(query))
                if not phrase:
                    return []
                candidates = self.recall(query, status="active", limit=40)
                hits = []
                for item in candidates:
                    title = " ".join(_keywords(item["title"]))
                    if title and f" {title} " in f" {phrase} ":
                        hits.append(item)
                        if len(hits) == limit:
                            break
        if not hits:
            return []
        sources: list[dict] = []
        for item in hits:
            text = f"[{item['domain']}/{item['kind']}] {item['title']}: {item['content'][:900]}"
            linked = [
                n for n in self.neighbors(item["id"])
                if n["status"] in RECALLABLE and n["relation"] in
                ("related_to", "supports", "depends_on", "part_of", "contrasts_with")
            ][:2]
            if linked:
                links_txt = ", ".join(f"{n['title']} ({n['relation']})" for n in linked)
                text += f"\nLinked: {links_txt}"
            with self._connect() as conn:
                assertions = self._assertions(conn, item["id"])[:3]
            if assertions:
                edges = [f"{edge['subject']} {edge['relation'].replace('_', ' ')} {edge['object']}"
                         for edge in assertions]
                text += "\nReviewed relationships: " + "; ".join(edges)
            sources.append({
                "text": text,
                "source": f"second-brain:{item['domain']}#{item['id']}",
            })
        return sources

    def stats(self) -> dict:
        with self._connect() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM domain_entries").fetchone()[0])
            links = int(conn.execute("SELECT COUNT(*) FROM domain_links").fetchone()[0])
            template_count = int(conn.execute(
                "SELECT COUNT(*) FROM domain_entries WHERE source='framework-template'"
            ).fetchone()[0])
            auto_learned = int(conn.execute(
                "SELECT COUNT(*) FROM domain_entries WHERE source LIKE 'chat%' OR tags LIKE '%auto-learned%'"
            ).fetchone()[0])
            manual_count = max(0, total - template_count - auto_learned)
            by_domain = {
                str(r[0]): int(r[1])
                for r in conn.execute(
                    "SELECT domain, COUNT(*) FROM domain_entries GROUP BY domain"
                ).fetchall()
            }
            by_kind = {
                str(r[0]): int(r[1])
                for r in conn.execute(
                    "SELECT kind, COUNT(*) FROM domain_entries GROUP BY kind"
                ).fetchall()
            }
        return {
            "path": str(self.db_path),
            "total": total,
            "links": links,
            "template_count": template_count,
            "auto_learned": auto_learned,
            "manual_count": manual_count,
            "by_domain": {d: by_domain.get(d, 0) for d in DOMAINS if by_domain.get(d, 0)},
            "by_kind": by_kind,
        }

    def export_all(self) -> dict:
        with self._connect() as conn:
            entries = [
                dict(r)
                for r in conn.execute("SELECT * FROM domain_entries ORDER BY id").fetchall()
            ]
            links = [
                dict(r)
                for r in conn.execute("SELECT * FROM domain_links ORDER BY from_id, to_id").fetchall()
            ]
        return {"format": "zeno-second-brain-v1", "entries": entries, "links": links}

    def auto_learn_from_turn(
        self,
        user_text: str,
        reply: str = "",
        *,
        source: str = "chat",
    ) -> list[dict]:
        """Automatically grow the Second Brain from substantive domain chats.

        Captures strategies, rules, insights, metrics, decisions, SOPs, study
        notes, and school policies mentioned in normal conversation, and skips secrets,
        greetings, fragments, and pure questions.
        """
        raw = " ".join((user_text or "").split()).strip()
        if len(raw) < 24 or len(raw) > 4000:
            return []
        try:
            from .private_text import mask_secrets
            if mask_secrets(raw) != raw:
                return []
        except Exception:
            pass
        # Skip pure questions with no declarative learning/rule statement
        if raw.endswith("?") and len(raw.split(".")) <= 1:
            return []
        domains = detect_domains(raw)
        if not domains:
            return []
        dom = domains[0]
        signal_re = re.compile(
            r"\b(?:my (?:strategy|rule|playbook|sop|plan|goal|policy|margin|target|setup|lesson|process)|"
            r"i (?:learned|noticed|discovered|decided|prefer|always|never|use|risk|charge|price|sell|trade|study|teach)|"
            r"we (?:decided|switched|launched|changed|set|policy|require|always|never)|"
            r"remember (?:that|this)?|note (?:that|this)?|key (?:takeaway|rule|insight|metric|formula)|"
            r"stop[- ]?loss|take[- ]?profit|win rate|risk[- ]reward|breakeven|roas|cac|ltv|"
            r"deadline|exam (?:is|on)|circular|attendance|syllabus|chapter)\b",
            re.I,
        )
        if not signal_re.search(raw):
            return []
        low = raw.lower()
        if any(k in low for k in ("strategy", "setup", "entry", "breakout", "swing", "scalp")):
            kind = "strategy"
        elif any(k in low for k in ("rule", "always", "never", "stop loss", "stop-loss", "risk")):
            kind = "rule"
        elif any(k in low for k in ("policy", "circular", "require", "attendance")):
            kind = "policy"
        elif any(k in low for k in ("sop", "process", "checklist", "workflow")):
            kind = "sop"
        elif any(k in low for k in ("learned", "noticed", "discovered", "takeaway", "lesson")):
            kind = "lesson"
        else:
            kind = "insight"

        # Build a readable title from the leading words of the insight
        words = [w.strip(" ,;:\"'") for w in raw.split() if w.strip(" ,;:\"'")]
        title = " ".join(words[:7])
        if len(title) > 72:
            title = title[:69].rsplit(" ", 1)[0] + "..."
        if not title:
            return []
        tags = ",".join(dict.fromkeys(["auto-learned", dom, kind, *_keywords(raw)[:4]]))
        entry_id = self.save(
            domain=dom,
            kind=kind,
            title=title[0].upper() + title[1:],
            content=raw[:1200],
            tags=tags,
            source=str(source or "chat")[:120],
            confidence=0.85,
            status="active",
            overwrite=False,
        )
        if not entry_id:
            return []
        return [{"id": entry_id, "domain": dom, "kind": kind, "title": title[0].upper() + title[1:]}]

    def ai_extract_from_turn(
        self,
        user_text: str,
        reply: str = "",
        *,
        source: str = "chat",
        call_fn=None,
    ) -> list[dict]:
        """Optional AI-backed Second Brain extractor using schema-validated JSON.

        Extracts 0-2 durable reusable notes (rules, strategies, insights,
        lessons, policies, SOPs) from meaningful conversations even when no
        explicit keyword rule matched. Never stores secrets or chatter.
        """
        u_clean = " ".join((user_text or "").split()).strip()
        r_clean = " ".join((reply or "").split()).strip()
        if len(u_clean) < 28:
            return []
        from .private_text import mask_secrets
        if mask_secrets(u_clean) != u_clean or mask_secrets(r_clean) != r_clean:
            return []
        if call_fn is None:
            def _default_call(prompt_text: str) -> str:
                from .providers.router import call_brain
                res = call_brain(
                    prompt_text,
                    system="Extract durable reusable personal/domain knowledge as strict JSON only.",
                    purpose="chat",
                    text_only=True,
                )
                return str(res.get("content") or "")
            call_fn = _default_call

        from .structured import call_structured

        prompt = (
            "Read this chat exchange and extract 0 to 2 durable, reusable knowledge notes "
            "(strategies, rules, business metrics, lessons, school policies, or study insights). "
            "If the exchange is small talk, a greeting, or has no reusable fact/rule, return {\"notes\": []}.\n"
            f"User: {u_clean[:1600]}\n"
            f"Assistant: {r_clean[:1200]}\n\n"
            "Reply ONLY with JSON: "
            '{"notes": [{"domain": "trading|ecommerce|marketing|business|automation|academics|admin|events|study|general", '
            '"kind": "strategy|playbook|rule|insight|sop|checklist|policy|lesson|note", '
            '"title": "short title", "content": "concise reusable note", "tags": "comma,separated"}]}'
        )
        res = call_structured(call_fn, prompt, {"notes": list}, max_retries=1)
        if not res.get("ok"):
            return []
        raw_notes = res["data"].get("notes") or []
        saved: list[dict] = []
        for item in raw_notes[:2]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()[:120]
            content = str(item.get("content") or "").strip()[:2000]
            if not title or len(content) < 12 or any(mask_secrets(value) != value for value in (title, content)):
                continue
            dom = _normalize_domain(str(item.get("domain") or "general"))
            kind = _normalize_kind(str(item.get("kind") or "insight"))
            tags_raw = str(item.get("tags") or "")
            tags = ",".join(dict.fromkeys(["auto-learned", "ai-extracted", dom, *[t.strip().lower() for t in tags_raw.split(",") if t.strip()][:5]]))
            if mask_secrets(tags_raw) != tags_raw:
                continue
            eid = self.save(
                domain=dom,
                kind=kind,
                title=title,
                content=content,
                tags=tags,
                source=str(source or "chat-ai")[:120],
                confidence=0.80,
                status="review",
                overwrite=False,
            )
            if not eid:
                continue
            saved.append({"id": eid, "domain": dom, "kind": kind, "title": title})
        return saved

    def export_obsidian_vault(self, out_dir: Path | str | None = None) -> dict:
        """Export Second Brain entries as Obsidian-compatible Markdown notes with YAML frontmatter."""
        target = Path(out_dir) if out_dir is not None else DATA_DIR / "reports" / "obsidian-vault"
        target.mkdir(parents=True, exist_ok=True)
        entries = self.list_entries(limit=200)
        written = 0
        for e in entries:
            dom_dir = target / _normalize_domain(str(e.get("domain") or "general"))
            dom_dir.mkdir(parents=True, exist_ok=True)
            slug = re.sub(r"[^a-z0-9]+", "-", str(e.get("title") or "note").lower()).strip("-")[:56] or f"note-{e['id']}"
            note_path = dom_dir / f"{e['id']}-{slug}.md"
            tags_list = [t.strip() for t in str(e.get("tags") or "").split(",") if t.strip()]
            yaml_tags = ", ".join(tags_list)
            linked = self.neighbors(int(e["id"]))
            links_md = ""
            if linked:
                links_md = "\n\n## Linked Notes\n" + "\n".join(
                    f"- [[{n['id']}-{re.sub(r'[^a-z0-9]+', '-', str(n['title']).lower()).strip('-')[:56]}|{n['title']}]] ({n['relation']})"
                    for n in linked
                )
            frontmatter = (
                "---\n"
                f"id: {e['id']}\n"
                f"domain: {e['domain']}\n"
                f"kind: {e['kind']}\n"
                f"status: {e['status']}\n"
                f"tags: [{yaml_tags}]\n"
                "---\n\n"
            )
            title_clean = str(e["title"]).strip()
            body = str(e["content"]).strip()
            note_path.write_text(f"{frontmatter}# {title_clean}\n\n{body}{links_md}\n", encoding="utf-8")
            written += 1
        return {"ok": True, "path": str(target), "count": written}

    def format_markdown(self, domain: str | None = None) -> str:
        entries = self.list_entries(domain=domain, limit=200)
        if not entries:
            return "No entries stored yet."
        lines = []
        for e in entries:
            tag_line = f" (`{e['tags']}`)" if e.get("tags") else ""
            lines.append(f"### #{e['id']} [{e['domain']}/{e['kind']}] {e['title']}{tag_line}")
            lines.append(str(e["content"]).strip())
            linked = self.neighbors(int(e["id"]))
            if linked:
                lines.append("_Linked: " + ", ".join(f"#{n['id']} {n['title']} ({n['relation']})" for n in linked) + "_")
            lines.append("")
        return "\n".join(lines).strip()

    def ingest_file(self, domain: str, path: str | Path, *, kind: str = "note") -> dict:
        """Read a local PDF/DOCX/TXT/MD file and store it inside the Second Brain."""
        target = Path(path).expanduser()
        if not target.is_file():
            return {"ok": False, "detail": f"File not found: {target}"}
        if target.suffix.lower() in (".md", ".txt", ".csv", ".json", ".log"):
            text = target.read_text(encoding="utf-8", errors="ignore").strip()
        elif target.suffix.lower() == ".pdf":
            from .office import extract_pdf_text

            extracted = extract_pdf_text(str(target), max_chars=24000)
            if not extracted.get("ok"):
                return {"ok": False, "detail": extracted.get("detail") or "Could not read PDF."}
            text = str(extracted.get("text") or "").strip()
        elif target.suffix.lower() == ".docx":
            try:
                from docx import Document  # type: ignore

                doc = Document(str(target))
                text = "\n".join(p.text for p in doc.paragraphs if p.text.strip()).strip()
            except ImportError:
                return {"ok": False, "detail": "python-docx not installed — run: pip install python-docx"}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "detail": str(exc)[:250]}
        else:
            return {"ok": False, "detail": f"Unsupported file type {target.suffix!r}."}
        if not text:
            return {"ok": False, "detail": "No readable text found in file."}
        entry_id = self.save(
            domain=domain,
            kind=kind,
            title=target.stem[:180],
            content=text[:12000],
            tags=f"imported,{target.suffix.lstrip('.').lower()}",
            source=str(target),
        )
        return {"ok": True, "id": entry_id, "domain": _normalize_domain(domain),
                "title": target.stem, "chars": min(len(text), 12000)}

    def format_status(self) -> str:
        st = self.stats()
        if st["total"] == 0:
            return (
                "Second Brain (linked domain memory) is empty.\n"
                "Run `brain2 seed` to add starter trading/ecommerce/marketing/business frameworks, "
                "or `brain2 add <domain> | <kind> | <title> | <content>`."
            )
        dom_str = ", ".join(f"{k}: {v}" for k, v in st["by_domain"].items())
        return (
            f"Second Brain (linked domain memory): {st['total']} entries, {st['links']} links.\n"
            f"Domains: {dom_str}\n"
            f"Database: {st['path']}\n"
            "Commands: brain2 list [domain] | brain2 search <query> | "
            "brain2 add <domain> | <kind> | <title> | <content> | brain2 link <a> <b> [rel] | "
            "brain2 ingest <domain> <path> | brain2 delete <id> | brain2 export"
        )
