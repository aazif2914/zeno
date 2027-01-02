"""Independent external-evidence verifier for agent and workflow claims (Phase 9).

Never trusts an acting agent's bare self-claim (e.g. ``{"claimed": "done"}``).
Verifies reopened files, exact Decimal totals, account identity, screenshot
freshness, and child task completion without extra paid model calls.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import hashlib
import math
import os
from pathlib import Path
import re
import stat as stat_mod
from typing import Any

_MAX_BYTES = 1_048_576
_MAX_CALC_ITEMS = 200
_MAX_CALC_TOTAL = Decimal("1e18")
_NUM_RE = re.compile(r"\d{1,12}(?:\.\d{1,2})?", re.ASCII)
_HEX64_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)


def _dec(raw: Any) -> Decimal | None:
    if isinstance(raw, bool) or raw is None:
        return None
    s = str(raw).strip()
    if not _NUM_RE.fullmatch(s):
        return None
    return Decimal(s)


def _check_file(spec: dict[str, Any]) -> tuple[bool, str]:
    raw = spec.get("path")
    if not isinstance(raw, (str, Path)) or (isinstance(raw, Path) and not raw.parts) or not str(raw).strip() or "\x00" in str(raw):
        return False, "Invalid artifact path."
    raw_before = spec.get("before_digest")
    if not isinstance(raw_before, str):
        return False, "Missing prior artifact digest (cannot prove freshness)."
    before = raw_before.strip().lower()
    if not _HEX64_RE.fullmatch(before):
        return False, "Invalid prior artifact digest."
    p = Path(raw)
    norm = str(p)
    drive, rest = os.path.splitdrive(norm)
    if norm.startswith(("\\\\", "//")) or (drive and not rest.startswith(("\\", "/"))) or (not drive and os.name == "nt" and norm.startswith(("\\", "/"))):
        return False, "Network or drive-relative paths cannot be verified locally."
    try:
        probe = p if p.is_absolute() else p.absolute()
        while True:
            if os.path.islink(probe) or (hasattr(probe, "is_junction") and probe.is_junction()):
                return False, "Linked artifact paths are rejected."
            if probe.parent == probe:
                break
            probe = probe.parent
        resolved = p.resolve()
        base = spec.get("base_dir")
        if base is not None:
            if not isinstance(base, (str, Path)) or (isinstance(base, Path) and not base.parts) or not str(base).strip() or "\x00" in str(base):
                return False, "Invalid workspace base directory."
            if not resolved.is_relative_to(Path(base).resolve()):
                return False, "Artifact path is outside the allowed workspace."
        initial = resolved.lstat()
        fd = os.open(resolved, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    except (OSError, RuntimeError, ValueError):
        return False, "Artifact file is missing or unreadable."
    try:
        st = os.fstat(fd)
        if (
            not os.path.samestat(initial, st)
            or not stat_mod.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_size <= 0
            or st.st_size > _MAX_BYTES
        ):
            return False, "Artifact is not a bounded, non-empty regular file."
        with os.fdopen(fd, "rb", closefd=False) as fh:
            data = fh.read(_MAX_BYTES + 1)
        final = resolved.lstat()
        if (
            not os.path.samestat(st, final)
            or final.st_nlink != 1
            or final.st_mtime_ns != st.st_mtime_ns
            or final.st_size != len(data)
        ):
            return False, "Artifact changed while being verified."
    except OSError:
        return False, "Artifact file changed or could not be verified."
    finally:
        os.close(fd)
    if len(data) > _MAX_BYTES:
        return False, "Artifact exceeds verification size limit."
    digest = hashlib.sha256(data).hexdigest()
    if digest == before:
        return False, "Artifact is unchanged (stale digest)."
    if "expected_text" in spec:
        expected = spec["expected_text"]
        if not isinstance(expected, str) or not expected:
            return False, "Expected artifact text must be a non-empty string."
        if expected not in data.decode("utf-8-sig", errors="replace"):
            return False, "Artifact does not contain the expected text."
    return True, f"file_fresh:{digest[:12]}"


def _check_calc(spec: dict[str, Any]) -> tuple[bool, str]:
    items = spec.get("items")
    claimed = _dec(spec.get("claimed_total"))
    if not isinstance(items, list) or not 1 <= len(items) <= _MAX_CALC_ITEMS or claimed is None:
        return False, "Invalid calculation evidence."
    subtotal = Decimal("0.00")
    try:
        with localcontext() as ctx:
            ctx.prec = 50
            for row in items:
                if not isinstance(row, dict):
                    return False, "Invalid calculation line item."
                q = _dec(row.get("qty"))
                p = _dec(row.get("unit_price"))
                if q is None or p is None:
                    return False, "Invalid quantity or unit price."
                subtotal += (q * p).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tax = _dec(spec.get("tax", "0"))
            ship = _dec(spec.get("shipping", "0"))
            disc = _dec(spec.get("discount", "0"))
            if None in (tax, ship, disc):
                return False, "Invalid tax, shipping or discount."
            raw_total = subtotal + tax + ship - disc
            if abs(raw_total) > _MAX_CALC_TOTAL:
                return False, "Calculation exceeds supported magnitude."
            computed = raw_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            target = claimed.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ArithmeticError):
        return False, "Calculation overflow or invalid number."
    if computed != target:
        return False, f"Total mismatch: computed {computed:.2f} vs claimed {target:.2f}."
    return True, f"calculation:{computed:.2f}"


def verify_claim(claim: dict[str, Any]) -> dict[str, Any]:
    """Verify an agent or workflow claim using external evidence only."""
    if not isinstance(claim, dict):
        return {"verified": False, "status": "rejected", "evidence": [], "reasons": ["Malformed claim."]}
    ev = claim.get("evidence")
    if not isinstance(ev, dict) or not ev:
        return {
            "verified": False,
            "status": "rejected",
            "evidence": [],
            "reasons": ["Agent self-claim rejected: no independent evidence supplied."],
        }
    checked: list[str] = []
    reasons: list[str] = []

    if "file_fresh" in ev:
        ok, msg = _check_file(ev["file_fresh"] if isinstance(ev["file_fresh"], dict) else {})
        (checked if ok else reasons).append(msg)
    if "calculation" in ev:
        ok, msg = _check_calc(ev["calculation"] if isinstance(ev["calculation"], dict) else {})
        (checked if ok else reasons).append(msg)
    if "account_match" in ev:
        acct = ev["account_match"] if isinstance(ev["account_match"], dict) else {}
        exp_raw, obs_raw = acct.get("expected"), acct.get("observed")
        if isinstance(exp_raw, str) and isinstance(obs_raw, str) and exp_raw.strip() and exp_raw.strip() == obs_raw.strip():
            checked.append("account_match:ok")
        else:
            reasons.append("Account identity mismatch or missing.")
    if "screenshot" in ev:
        shot = ev["screenshot"] if isinstance(ev["screenshot"], dict) else {}
        age = shot.get("age_seconds")
        cap = shot.get("max_age_seconds", 30)
        if (
            type(age) in (int, float) and type(cap) in (int, float)
            and math.isfinite(age) and math.isfinite(cap)
            and cap > 0 and 0 <= age <= cap
        ):
            checked.append("screenshot:fresh")
        else:
            reasons.append("Screenshot is stale or missing valid age metadata.")
    if "children" in ev:
        kids = ev["children"]
        if not isinstance(kids, list) or not kids:
            reasons.append("Child status list must be a non-empty list.")
        else:
            bad = [
                f"{k.get('id', '?')}:{k.get('status', 'unknown')}" if isinstance(k, dict) else "invalid_child"
                for k in kids
                if not isinstance(k, dict) or k.get("status") != "done"
            ]
            if bad:
                reasons.append("Unfinished/denied child step(s): " + ", ".join(bad) + ".")
            else:
                checked.append(f"children:{len(kids)}_done")

    unknown = sorted(str(k) for k in ev if k not in {"file_fresh", "calculation", "account_match", "screenshot", "children"})
    if unknown:
        reasons.append("Unrecognized evidence check(s): " + ", ".join(unknown) + ".")
    if not checked and not reasons:
        return {
            "verified": False,
            "status": "rejected",
            "evidence": [],
            "reasons": ["No recognized evidence checks supplied."],
        }
    if reasons:
        return {
            "verified": False,
            "status": "rejected",
            "evidence": checked,
            "reasons": reasons,
        }
    return {"verified": True, "status": "verified", "evidence": checked, "reasons": []}
