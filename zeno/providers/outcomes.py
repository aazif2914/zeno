"""Bounded, process-local evidence. Never store requests, results, tool arguments or keys."""
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass, field
import hashlib
import math
from statistics import median
import threading
from time import monotonic as clock
from uuid import uuid4

_lock = threading.RLock()
_samples = deque(maxlen=192)
receipt = ContextVar("provider_receipt", default=None)


@dataclass(frozen=True)
class Policy:
    allowed: frozenset[str] | None = None
    budget: float | None = None
    # Caller supplies conservative per-attempt ceilings, in the same units as budget.
    ceilings: dict = field(default_factory=dict)

    def permits(self, route, remaining):
        if self.allowed is not None and route not in self.allowed:
            return False
        if remaining is None:
            return True
        cap = self.ceilings.get(route)
        return all(valid(x) for x in (cap, remaining)) and cap <= remaining


def valid(x):
    try:
        return type(x) in (int, float) and math.isfinite(x) and x >= 0
    except OverflowError:
        return False


@dataclass
class Request:
    task: str
    policy: Policy
    remaining: float | None = field(init=False)
    identities: dict = field(default_factory=dict)
    explanation: str = ""

    def __post_init__(self):
        self.remaining = self.policy.budget

    def eligible(self, route):
        return self.policy.permits(route, self.remaining)

    def reserve(self, route):
        from .base import ProviderError
        if not self.eligible(route):
            raise ProviderError("unavailable", "Route excluded by permissions or cost ceiling.")
        if self.remaining is not None:
            self.remaining -= self.policy.ceilings[route]


current = ContextVar("route_request", default=None)


def signature(route, key, model):
    return hashlib.sha256(repr((route, key, model)).encode()).digest()


def _recent():
    now = clock()
    return [row for row in _samples if 0 <= now-row["_at"] < 600]


def system_memory() -> dict | None:
    """Return real OS memory telemetry on Windows via ctypes, else None (never fabricated)."""
    import sys

    if sys.platform != "win32":
        return None
    try:
        import ctypes

        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(stat)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
        k32.GlobalMemoryStatusEx.restype = ctypes.c_int
        if not k32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return None
        total = int(stat.ullTotalPhys)
        avail = min(int(stat.ullAvailPhys), total)
        if total <= 0:
            return None
        load = min(100, max(0, int(stat.dwMemoryLoad)))
        return {"total_bytes": total, "available_bytes": avail, "load_pct": load}
    except (OSError, ValueError, AttributeError):
        return None


def record(task, route, model, status, elapsed_ms, first_ms=None, *, identity=None,
           cost=None, peak_bytes=None, verified=None, warm=None, output_tokens=None):
    token = uuid4().hex
    if status not in {"answered","partial","cancelled","rate_limit","bad_reply","auth","gone","timeout"}:
        status = "failed"
    tps = None
    if status == "answered" and type(output_tokens) is int and output_tokens >= 0 and valid(elapsed_ms) and elapsed_ms > 0:
        try:
            secs = elapsed_ms / 1000.0
            if secs > 0:
                cand = float(output_tokens) / secs
                if math.isfinite(cand) and cand >= 0:
                    tps = round(cand, 2)
        except (ZeroDivisionError, OverflowError, ValueError):
            tps = None
    with _lock:
        _samples.append(dict(_at=clock(), _key=identity, id=token, task=task, route=route,
                             model=model, status=status, first_ms=first_ms, total_ms=elapsed_ms,
                             verified=verified if status=="answered" else False, corrected=False,
                             cost=cost if valid(cost) else None,
                             peak_bytes=peak_bytes if valid(peak_bytes) else None,
                             warm=warm if type(warm) is bool else None,
                             tok_per_sec=tps))
    return token


def confirm(token, success, *, corrected=False):
    """Accept one local verifier decision. Later corrections can veto a success."""
    if type(success) is not bool:
        return False
    with _lock:
        for row in reversed(_recent()):
            if row["id"] == token and row["status"] == "answered":
                if row["verified"] is not None and (not corrected or row["corrected"]):
                    return False
                row.update(verified=success and not corrected, corrected=bool(corrected))
                return True
    return False


def recent():
    with _lock:
        return [{k:v for k,v in row.items() if not k.startswith("_")} for row in _recent()[-32:]]


def is_rankable(token: str | None) -> bool:
    """True when the recorded receipt carries a provider identity usable by rank()."""
    if not token:
        return False
    with _lock:
        for row in reversed(_recent()):
            if row["id"] == token:
                return bool(row["_key"])
    return False


def clear() -> None:
    """Reset recorded outcome samples so learned routing preferences can be cleared."""
    with _lock:
        _samples.clear()


def summary_by_task() -> dict:
    """Anonymized aggregate metrics per task and route (no prompts, models or keys)."""
    groups: dict[tuple[str, str], list[dict]] = {}
    with _lock:
        for row in _recent():
            groups.setdefault((str(row["task"]), str(row["route"])), []).append(dict(row))
    out: dict[str, list[dict]] = {}
    for (task, route), rows in sorted(groups.items()):
        wins = sum(r["verified"] is True for r in rows)
        losses = sum(r["verified"] is False for r in rows)
        firsts = [r["first_ms"] for r in rows if valid(r.get("first_ms"))]
        totals = [r["total_ms"] for r in rows if valid(r.get("total_ms"))]
        peaks = [r["peak_bytes"] for r in rows if valid(r.get("peak_bytes"))]
        costs = [r["cost"] for r in rows if valid(r.get("cost"))]
        rates = [r["tok_per_sec"] for r in rows if valid(r.get("tok_per_sec"))]
        med_rate = median(rates) if rates else None
        out.setdefault(task, []).append({
            "route": route,
            "samples": len(rows),
            "wins": wins,
            "losses": losses,
            "warm_count": sum(r.get("warm") is True for r in rows),
            "cold_count": sum(r.get("warm") is False for r in rows),
            "median_first_ms": median(firsts) if firsts else None,
            "median_total_ms": median(totals) if totals else None,
            "median_peak_bytes": median(peaks) if peaks else None,
            "median_tok_per_sec": round(med_rate, 2) if (med_rate is not None and math.isfinite(med_rate)) else None,
            "known_cost": round(sum(costs), 6) if costs else None,
        })
    return out


_SUMMARY_INT_KEYS = ("samples", "wins", "losses", "warm_count", "cold_count")
_SUMMARY_OPT_KEYS = ("median_first_ms", "median_total_ms", "median_peak_bytes", "median_tok_per_sec", "known_cost")


def _safe_summary_path(path, base_dir=None):
    import os
    from pathlib import Path

    if not isinstance(path, (str, Path)) or not str(path).strip() or "\x00" in str(path):
        raise ValueError("Invalid summary path.")
    p = Path(path)
    norm = str(p)
    drive, rest = os.path.splitdrive(norm)
    if norm.startswith(("\\\\", "//")) or (drive and not rest.startswith(("\\", "/"))) or (not drive and os.name == "nt" and norm.startswith(("\\", "/"))):
        raise ValueError("Network or drive-relative paths are not allowed.")
    probe = p if p.is_absolute() else p.absolute()
    while True:
        if os.path.islink(probe) or (hasattr(probe, "is_junction") and probe.is_junction()):
            raise ValueError("Linked summary paths are not allowed.")
        if probe.parent == probe:
            break
        probe = probe.parent
    resolved = p.resolve()
    if resolved.exists() and resolved.is_dir():
        raise ValueError("Summary path must be a file, not a directory.")
    if base_dir is not None:
        if not isinstance(base_dir, (str, Path)) or not str(base_dir).strip() or "\x00" in str(base_dir):
            raise ValueError("Invalid base directory.")
        base_res = Path(base_dir).resolve()
        if resolved == base_res or not resolved.is_relative_to(base_res):
            raise ValueError("Summary path is outside the allowed directory.")
    return resolved


def save_summary(path, *, base_dir=None) -> None:
    """Persist anonymized task/route aggregates atomically without model names or secrets."""
    import json
    from uuid import uuid4

    target = _safe_summary_path(path, base_dir=base_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".{uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(summary_by_task(), indent=2), encoding="utf-8")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def _valid_summary_row(entry) -> dict | None:
    if not isinstance(entry, dict) or not isinstance(entry.get("route"), str) or not entry["route"].strip():
        return None
    row: dict = {"route": entry["route"]}
    for key in _SUMMARY_INT_KEYS:
        val = entry.get(key)
        if type(val) is not int or val < 0:
            return None
        row[key] = val
    if row["wins"] + row["losses"] > row["samples"] or row["warm_count"] + row["cold_count"] > row["samples"]:
        return None
    for key in _SUMMARY_OPT_KEYS:
        val = entry.get(key)
        if val is not None and not valid(val):
            return None
        row[key] = val
    return row


def load_summary(path, *, base_dir=None) -> dict:
    """Safely load bounded anonymized route summaries (returns {} if missing or invalid)."""
    import json
    import os
    import stat as stat_mod

    try:
        target = _safe_summary_path(path, base_dir=base_dir)
        initial = target.lstat()
        fd = os.open(target, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    except (OSError, ValueError):
        return {}
    try:
        st = os.fstat(fd)
        if (
            not os.path.samestat(initial, st)
            or not stat_mod.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_size > 1_048_576
        ):
            return {}
        with os.fdopen(fd, "rb", closefd=False) as fh:
            raw_bytes = fh.read(1_048_577)
        final = target.lstat()
        if (
            not os.path.samestat(st, final)
            or final.st_nlink != 1
            or final.st_mtime_ns != st.st_mtime_ns
            or final.st_size != len(raw_bytes)
        ):
            return {}
    except OSError:
        return {}
    finally:
        os.close(fd)
    if len(raw_bytes) > 1_048_576:
        return {}
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, list[dict]] = {}
    for task, entries in raw.items():
        if isinstance(task, str) and isinstance(entries, list):
            valid_rows = [r for r in (_valid_summary_row(e) for e in entries) if r is not None]
            if valid_rows:
                clean[task] = valid_rows
    return clean


def rank(order, request):
    """Compare identical task classes within the caller's already eligible tier."""
    with _lock:
        rows = _recent()
        scores = {}
        for name in order:
            key = request.identities.get(name)
            samples = [s for s in rows if key and s["_key"] == key and s["task"] == request.task
                       and s["status"] != "cancelled"][-8:]
            if not samples:
                continue
            wins = [s for s in samples if s["verified"] is True]
            losses = sum(s["verified"] is False for s in samples)
            if not wins and not losses:
                continue
            speeds = [s["first_ms"] for s in wins if s["first_ms"] is not None]
            # Laplace-smoothed prior keeps a heavily failing route below untried (-0.5) peers.
            scores[name] = (-((len(wins) + 1) / (len(wins) + losses + 2)), losses / len(samples),
                            median(speeds) if speeds else math.inf)
    if not scores:
        return order
    result = sorted(order, key=lambda n: scores.get(n, (-0.5, 0, math.inf)))
    request.explanation = f"{request.task} · verified results, failures, then latency · " + ", ".join(
        f"{name} {abs(scores[name][0]):.0%}" if name in scores else f"{name} unknown" for name in result)
    return result
