"""Small user-defined tools. Treat every agent reply as untrusted data, never Python."""

from __future__ import annotations

import ast
from decimal import Decimal, localcontext
import json
import operator
import re

from .actions import ActionResult
from .private_text import mask_secrets

_NAME = r"[a-z][a-z0-9_-]*(?: [a-z0-9_-]+){0,4}"
_CREATE = re.compile(
    rf"(?:(?:please|can you|could you) )?(?:build|create|make|add)(?: me)? (?:a |an |the )?"
    rf"(?:(?P<source>python) |(?P<before>{_NAME}) )?tool(?: called (?P<name>{_NAME}?))?"
    r"(?: to | that | for |: )(?P<goal>.+)",
    re.I,
)
_RUN = re.compile(
    rf"(?:use|run|apply) (?:my |the )?(?:tool (?P<name>{_NAME}?)|(?P<before>{_NAME}) tool)"
    r"(?: on | with | for |: )(?P<value>.+)",
    re.I,
)
_MANAGE = re.compile(rf"(show|forget) (?:my )?tool ({_NAME})", re.I)
_MISSING = re.compile(
    r"\b(?:i (?:don['’]t have|do not have|lack)|there (?:isn['’]t|is no)|i['’]m missing)"
    r" (?:access to )?(?:(?:an?|the|any|right|specific|suitable|available|built-in|necessary|direct|dedicated) ){0,4}"
    r"(?:tools?|capability|integration)\b",
    re.I,
)
_STEPS = {
    "trim": str.strip,
    "lower": str.lower,
    "upper": str.upper,
    "title": str.title,
    "collapse": lambda s: " ".join(s.split()),
    "slug": lambda s: re.sub(r"[\W_]+", "-", s.casefold()).strip("-"),
    "snake": lambda s: re.sub(r"[\W_]+", "_", s.casefold()).strip("_"),
    "words": lambda s: str(len(s.split())),
    "length": lambda s: str(len(s)),
    "reverse": lambda s: s[::-1],
    "unique_lines": lambda s: "\n".join(dict.fromkeys(s.splitlines())),
    "sort_lines": lambda s: "\n".join(sorted(s.splitlines())),
}
_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_AGGREGATES = {
    "sum": sum,
    "average": lambda xs: sum(xs) / len(xs),
    "minimum": min,
    "maximum": max,
    "range": lambda xs: max(xs) - min(xs),
}
_NUMBER = re.compile(r"-?\d{1,12}(?:\.\d{1,8})?")
_HELP = (
    "Try “Build a tool called service fee to calculate x * 1.12” or "
    "“Build a tool called headline to trim and uppercase text with OpenCode”. "
    "Review it on this PC, then say “Run tool service fee on 100”. "
    "Use Show my tools or Forget tool service fee. I can build local text tools, formulas "
    "and summaries of comma-separated numbers. For more complex logic, try "
    "“Build a Python tool called pair to swap two words with Antigravity”. "
    "Python drafts need manual review and separate approval to run."
)


def safe(text):
    from .conversation import private_input

    return (
        isinstance(text, str)
        and bool(text.strip())
        and len(text) <= 480
        and text.isprintable()
        and not private_input(text)
        and mask_secrets(text) == text
        and not re.search(
            r"(?i)\b(?:password|passcode|pin|token|api[_ -]?key|secret|bearer|cookie|authorization)\b"
            r"|https?://|@|[A-Za-z0-9_-]{32,}",
            text,
        )
    )


def _formula(expr, values):
    if (
        not isinstance(expr, str)
        or len(expr) > 100
        or not re.fullmatch(r"[\dxyz+*/.() -]+", expr)
    ):
        raise ValueError
    tree = ast.parse(expr.strip(), mode="eval")
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    if not names or names != set("xyz"[: len(names)]) or len(values) != len(names):
        raise ValueError("Give one number per input, separated by commas.")
    if not all(_NUMBER.fullmatch(v) for v in values):
        raise ValueError
    env = dict(zip("xyz", map(Decimal, values)))

    def calc(node):
        if isinstance(node, ast.Name):
            return env[node.id]
        if isinstance(node, ast.Constant):
            literal = ast.get_source_segment(expr.strip(), node)
            if _NUMBER.fullmatch(literal):
                return Decimal(literal)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -calc(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](calc(node.left), calc(node.right))
        raise ValueError

    with localcontext() as ctx:
        ctx.prec = 28
        result = calc(tree.body)
        if not result.is_finite() or abs(result) > Decimal("1e24"):
            raise ValueError
        return format(result.normalize(), "f")


def evaluate(spec, value):
    if (
        not isinstance(spec, dict)
        or not isinstance(value, str)
        or not 0 < len(value) <= 4096
    ):
        raise ValueError
    if set(spec) in ({"formula"}, {"aggregate"}):
        value = re.sub(r"(?<=\d)[.!?]$", "", value.strip())
    if set(spec) == {"formula"}:
        return _formula(spec["formula"], [s.strip() for s in value.split(",")])
    if set(spec) == {"aggregate"}:
        numbers = [s.strip() for s in value.split(",")]
        if not all(_NUMBER.fullmatch(s) for s in numbers):
            raise ValueError
        with localcontext() as ctx:
            ctx.prec = 28
            return format(
                _AGGREGATES[spec["aggregate"]](list(map(Decimal, numbers))).normalize(),
                "f",
            )
    if (
        set(spec) != {"steps"}
        or not isinstance(spec["steps"], list)
        or not 1 <= len(spec["steps"]) <= 6
    ):
        raise ValueError
    for step in spec["steps"]:
        if not isinstance(step, str) or step not in _STEPS:
            raise ValueError
        value = _STEPS[step](value)
    if not value.strip() or len(value) > 4096:
        raise ValueError
    return value


def validate(draft):
    if not isinstance(draft, dict) or set(draft) != {"spec", "input", "expected"}:
        raise ValueError
    if (
        not safe(draft["input"])
        or not safe(draft["expected"])
        or len(draft["input"] + draft["expected"]) > 140
    ):
        raise ValueError
    if evaluate(draft["spec"], draft["input"]) != draft["expected"]:
        raise ValueError
    return draft


def builtin(goal):
    s = goal.lower().strip().rstrip(".")
    match = re.fullmatch(
        r"(?:(?:calculate|find|get) (?:the )?)?(sum|total|average|minimum|maximum|range)(?: of)?(?: (?:numbers|prices|sales|orders|costs|values|expenses))?",
        s,
    )
    if match:
        kind = match[1] if match[1] != "total" else "sum"
        spec = {"aggregate": kind}
        return validate(
            dict(spec=spec, input="10,15,20", expected=evaluate(spec, "10,15,20"))
        )
    templates = {
        "double": "x*2",
        "double a number": "x*2",
        "multiply by two": "x*2",
        "multiply by 2": "x*2",
        "triple": "x*3",
        "calculate profit margin": "(x-y)/x*100",
        "calculate profit": "x-y",
        "calculate markup": "(x-y)/y*100",
        "calculate percentage change": "(y-x)/x*100",
    }
    expr = templates.get(s)
    if not expr:
        match = re.fullmatch(r"(?:calculate |compute |use )?([xyz0-9 +*/.()-]+)", s)
        tax = re.fullmatch(
            r"(add|apply|subtract|remove|calculate) (\d{1,3}(?:\.\d{1,3})?)\s*(?:%|percent)(?: (tax|vat|gst|discount|fee))?",
            s,
        )
        if tax:
            verb, rate, label = tax.groups()
            if label == "discount":
                if Decimal(rate) > 100 or verb == "remove":
                    raise ValueError("Specify a discount from 0 to 100 percent.")
                verb = "calculate" if verb == "calculate" else "subtract"
            elif verb == "apply" and label:
                verb = "add"
            elif verb in ("apply", "remove"):
                raise ValueError("Specify add or subtract.")
            expr = (
                {"add": "x+x*", "subtract": "x-x*", "calculate": "x*"}[verb]
                + tax[2]
                + "/100"
            )
        elif match and "x" in match[1]:
            expr = match[1]
    if expr:
        spec = {"formula": expr}
        sample = "100,80,5" if "z" in expr else "100,80" if "y" in expr else "100"
    else:
        names = {
            "uppercase": "upper",
            "lowercase": "lower",
            "count words": "words",
            "count characters": "length",
            "slugify": "slug",
            "make a slug": "slug",
            "convert to snake case": "snake",
            "title case": "title",
        }
        steps = [
            names.get(w, w)
            for w in re.split(r"(?: and | then |, )", s.removesuffix(" text"))
        ]
        if not all(w in _STEPS for w in steps):
            return None
        spec = {"steps": steps}
        sample = "  Northwind Blue Lamp  "
    return validate(dict(spec=spec, input=sample, expected=evaluate(spec, sample)))


def _check_name(name):
    if not re.fullmatch(_NAME, name) or not safe(name) or len(name) > 48:
        raise ValueError
    return name


def details(name, draft):
    validate(draft)
    spec = draft["spec"]
    rule = spec.get("formula") or spec.get("aggregate") or " → ".join(spec["steps"])
    return f"{name} · {rule} · example {draft['input']!r} → {draft['expected']!r}"


def _verify_goal(goal, draft):
    """Compare known intents with independent local examples, never trust a self-graded sample."""
    reference = builtin(goal)
    if not reference:
        return False
    spec = reference["spec"]
    if "formula" in spec:
        n = reference["input"].count(",") + 1
        probes = [
            ",".join(row[:n])
            for row in (("23", "7", "2"), ("140.5", "15", "9"), ("11", "13", "17"))
        ]
    elif "aggregate" in spec:
        probes = ["7,1,2,6", "-3,1,1", "4.01,0.01"]
    else:
        probes = ["  Oak  LaMp  ", "aB 34 !", "123 Test"]
    for sample in probes:
        try:
            expected = evaluate(spec, sample)
        except ArithmeticError:
            continue
        if evaluate(draft["spec"], sample) != expected:
            raise ValueError("Tool failed independent examples.")
    return True


def _propose(brain, name, goal, engine="auto", *, source=False):
    from .coding_bridge import resolve

    name = _check_name(name)
    if not safe(goal):
        return ActionResult(
            "Use a short generic tool description without private data.", "blocked"
        )
    if _lookup(brain.memory, name):
        return ActionResult(
            f"Tool {name} is already installed. Say “Show tool {name}”.", "clarify"
        )
    draft = builtin(goal) if not source and engine in ("auto", "local") else None
    if draft:
        return install_review(brain, name, draft, "local")
    if engine == "local":
        return ActionResult(
            "Try an explicit formula using x, y and z, or a text transformation.",
            "clarify",
        )
    choice = resolve(engine)
    if not choice:
        return ActionResult(
            "No matching coding CLI. Say “Coding agents” for setup or use a local formula.",
            "failed",
        )
    if not allowed():
        return ActionResult(
            "Local-only mode blocks external coding agents. Local formula and text tools still work.",
            "blocked",
        )
    kind = (
        "a Python file in this workspace’s Skill drafts for manual review. No execution"
        if source
        else "a local tool"
    )
    detail = f"Ask {choice} to draft {kind}. Name: {name}. This may use its account and quota. Send only: {goal}"
    return brain._request_approval(
        "tool_draft", detail, dict(name=name, goal=goal, engine=choice, source=source)
    )


def allowed():
    from .config import interaction_settings, load_settings

    cfg = load_settings()
    return not (
        interaction_settings().get("local_only")
        or cfg.get("zeno_mode") == "local"
        or cfg.get("mode") == "ollama"
    )


def install_review(brain, name, draft, source):
    message = f"Install local tool from {source} · " + details(name, draft)
    return brain._request_approval(
        "tool_install", message, dict(name=name, draft=draft, source=source)
    )


def classify_gap(error_text: str) -> dict:
    """Distinguish auth/provider gaps from genuine missing tools before proposing builds."""
    low = str(error_text or "").casefold()
    if re.search(
        r"\b(?:login expired|session expired|token expired|expired (?:login|session|token|credentials)|"
        r"sign[- ]?in\b(?!\s+(?:logs?|history|reports?|audits?|counts?|metrics?|events?|files?))|"
        r"signed out|logged out|not logged in|re-?authenticate|authentication failed|unauthenticated|"
        r"unauthorized|not authorized|invalid credentials|reconnect your account|"
        r"(?:http(?:/\d(?:\.\d)?)?|status|error|code)[:\s]+401)\b",
        low,
    ):
        return {
            "kind": "expired_login",
            "propose_tool": False,
            "next_step": "Reconnect or re-authorize the existing account in Apps. Do not build a new connector.",
        }
    if re.search(
        r"\b(?:missing permissions?|insufficient permissions?|permission denied|permission scope|"
        r"insufficient scope|access denied|forbidden|missing grant|permission grant|not granted|"
        r"(?:http(?:/\d(?:\.\d)?)?|status|error|code)[:\s]+403)\b",
        low,
    ):
        return {
            "kind": "missing_permission",
            "propose_tool": False,
            "next_step": "Enable the required permission scope in the connected service setup.",
        }
    if re.search(
        r"\b(?:unavailable|timed? ?out|offline|connection refused|rate[- ]?limit(?:ed|ing)?|"
        r"(?:http(?:/\d(?:\.\d)?)?|status|error|code)[:\s]+(?:502|503|504|429))\b",
        low,
    ):
        return {
            "kind": "unavailable_provider",
            "propose_tool": False,
            "next_step": "Check network/service status and retry later. Do not build a replacement tool.",
        }
    if re.search(r"\b(?:unsupported|not supported|cannot send|disallowed|prohibited)\b", low):
        return {
            "kind": "unsupported_operation",
            "propose_tool": False,
            "next_step": "This action is not supported through the current integration or policy.",
        }
    if _MISSING.search(low) or re.search(r"\b(?:don['’]t have|no)\s+(?:a\s+)?tool\b", low):
        return {
            "kind": "missing_tool",
            "propose_tool": True,
            "next_step": "Propose a bounded local tool or reviewed Python draft.",
        }
    return {
        "kind": "unsupported_operation",
        "propose_tool": False,
        "next_step": "Verify prerequisites and permissions before proposing a new tool.",
    }


def _ensure_versions_table(db) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS personal_tool_versions ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, name TEXT NOT NULL, "
        "version INTEGER NOT NULL, spec TEXT NOT NULL, UNIQUE(workspace, name, version))"
    )


def save_versioned(memory, name: str, draft: dict) -> int:
    """Install or update a validated personal tool while retaining up to 10 prior versions."""
    if not isinstance(name, str):
        raise ValueError
    clean_name = _check_name(name)
    validated = validate(draft)
    encoded = json.dumps(validated)
    with memory._lock:
        if memory.conn.in_transaction:
            raise RuntimeError("Cannot save tool version inside an active transaction.")
        memory.conn.execute("BEGIN IMMEDIATE")
        try:
            _ensure_versions_table(memory.conn)
            prev = memory.conn.execute(
                "SELECT spec FROM personal_tools WHERE workspace=? AND name=?",
                (memory.workspace_slug, clean_name),
            ).fetchone()
            max_ver = int(
                memory.conn.execute(
                    "SELECT COALESCE(MAX(version), 0) FROM personal_tool_versions WHERE workspace=? AND name=?",
                    (memory.workspace_slug, clean_name),
                ).fetchone()[0]
            )
            if prev is not None:
                archive_ver = max_ver + 1
                memory.conn.execute(
                    "INSERT INTO personal_tool_versions(workspace, name, version, spec) VALUES(?,?,?,?)",
                    (memory.workspace_slug, clean_name, archive_ver, prev[0]),
                )
                memory.conn.execute(
                    "DELETE FROM personal_tool_versions WHERE workspace=? AND name=? "
                    "AND id NOT IN (SELECT id FROM personal_tool_versions WHERE workspace=? AND name=? "
                    "ORDER BY id DESC LIMIT 10)",
                    (memory.workspace_slug, clean_name, memory.workspace_slug, clean_name),
                )
                memory.conn.execute(
                    "UPDATE personal_tools SET spec=? WHERE workspace=? AND name=?",
                    (encoded, memory.workspace_slug, clean_name),
                )
                memory.conn.commit()
                return archive_ver + 1
            memory.conn.execute(
                "INSERT INTO personal_tools(workspace, name, spec) VALUES(?,?,?)",
                (memory.workspace_slug, clean_name, encoded),
            )
            memory.conn.commit()
            return 1
        except Exception:
            memory.conn.rollback()
            raise


def revert_tool(memory, name: str) -> bool:
    """Restore the most recently archived spec for an existing personal tool."""
    if not isinstance(name, str):
        return False
    try:
        clean_name = _check_name(name)
    except ValueError:
        return False
    with memory._lock:
        if memory.conn.in_transaction:
            return False
        memory.conn.execute("BEGIN IMMEDIATE")
        try:
            if not memory.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_tool_versions' LIMIT 1"
            ).fetchone():
                memory.conn.rollback()
                return False
            prev = memory.conn.execute(
                "SELECT id, spec FROM personal_tool_versions WHERE workspace=? AND name=? ORDER BY id DESC LIMIT 1",
                (memory.workspace_slug, clean_name),
            ).fetchone()
            if not prev:
                memory.conn.rollback()
                return False
            cur = memory.conn.execute(
                "UPDATE personal_tools SET spec=? WHERE workspace=? AND name=?",
                (prev[1], memory.workspace_slug, clean_name),
            )
            if cur.rowcount != 1:
                memory.conn.rollback()
                return False
            memory.conn.execute("DELETE FROM personal_tool_versions WHERE id=?", (prev[0],))
            memory.conn.commit()
            return True
        except Exception:
            memory.conn.rollback()
            raise


def list_versions(memory, name: str) -> list[dict]:
    """List workspace-scoped archived versions (newest first) without leaking secrets."""
    if not isinstance(name, str):
        return []
    try:
        clean_name = _check_name(name)
    except ValueError:
        return []
    with memory._lock:
        if not memory.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_tool_versions' LIMIT 1"
        ).fetchone():
            return []
        rows = memory.conn.execute(
            "SELECT version, spec FROM personal_tool_versions WHERE workspace=? AND name=? ORDER BY version DESC",
            (memory.workspace_slug, clean_name),
        ).fetchall()
    out: list[dict] = []
    for ver, raw_spec in rows:
        try:
            summary = mask_secrets(details(clean_name, validate(json.loads(raw_spec))))
        except (ValueError, KeyError, TypeError, SyntaxError, ArithmeticError):
            summary = f"{clean_name} · invalid archived spec"
        out.append({"version": int(ver), "summary": summary})
    return out


def verify_cases(draft: dict, cases) -> dict:
    """Run a validated tool draft against up to 25 independent (input, expected) cases."""
    if not isinstance(cases, (list, tuple)) or not 1 <= len(cases) <= 25:
        total = len(cases) if isinstance(cases, (list, tuple)) else 0
        return {"passed": False, "total": total, "failures": [{"error": "Supply 1 to 25 test cases."}]}
    try:
        validated = validate(draft)
    except (ValueError, KeyError, TypeError, SyntaxError, ArithmeticError) as exc:
        return {"passed": False, "total": len(cases), "failures": [{"error": f"Invalid draft: {type(exc).__name__}"}]}
    failures: list[dict] = []
    for pair in cases:
        if (
            not isinstance(pair, (list, tuple))
            or len(pair) != 2
            or not isinstance(pair[0], str)
            or not isinstance(pair[1], str)
        ):
            failures.append({"input": "", "expected": "", "actual": None, "error": "Malformed case pair."})
            continue
        inp, expected = pair
        try:
            actual = evaluate(validated["spec"], inp)
        except Exception as exc:
            failures.append({"input": mask_secrets(inp), "expected": mask_secrets(expected), "actual": None, "error": type(exc).__name__})
            continue
        if actual != expected:
            failures.append({"input": mask_secrets(inp), "expected": mask_secrets(expected), "actual": mask_secrets(actual), "error": "mismatch"})
    return {"passed": not failures, "total": len(cases), "failures": failures}


def _lookup(memory, name):
    with memory._lock:
        return memory.conn.execute(
            "SELECT spec FROM personal_tools WHERE workspace=? AND name=?",
            (memory.workspace_slug, name),
        ).fetchone()


def _save_source(name, goal, proposal, memory):
    """Sanity check a draft for manual review. This is not a Python sandbox."""
    from .skills import forge_skill

    if not isinstance(proposal, dict) or set(proposal) != {"source"}:
        raise ValueError
    code = proposal["source"]
    if not isinstance(code, str) or len(code) > 7000 or mask_secrets(code) != code:
        raise ValueError
    tree = ast.parse(code)
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError
    fn = tree.body[0]
    if (
        fn.name != "run"
        or fn.decorator_list
        or fn.args.defaults
        or fn.args.kwonlyargs
        or fn.args.posonlyargs
        or fn.args.vararg
        or fn.args.kwarg
        or [a.arg for a in fn.args.args] != ["query"]
    ):
        raise ValueError
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal))
            or isinstance(node, ast.Attribute)
            and node.attr.startswith("_")
            or isinstance(node, ast.Name)
            and (
                node.id.startswith("__")
                or node.id
                in {
                    "eval",
                    "exec",
                    "open",
                    "compile",
                    "globals",
                    "locals",
                    "vars",
                    "getattr",
                    "setattr",
                    "input",
                    "breakpoint",
                }
            )
        ):
            raise ValueError
    # Use the existing exclusive-create registry. Never import or run this file.
    saved = forge_skill("tool_" + name, goal, generate=lambda *_: code, memory=memory)
    if not saved["ok"]:
        return ActionResult(saved["detail"], "failed")
    return ActionResult(
        f"Saved untested Python draft at {saved['path']}. Review the file before using "
        f"“skill run {saved['skill']} | sample input”. Nothing ran.",
        "done",
    )


def dispatch(brain, kind, data):
    m = brain.memory
    name = _check_name(data["name"])
    if m.automation_paused():
        return ActionResult("Automation paused.", "blocked")
    if kind == "tool_draft":
        if not allowed() or not safe(data["goal"]):
            return ActionResult("Coding agent access is no longer allowed.", "blocked")
        from .coding_bridge import generate

        try:
            source = data.get("source") is True
            proposal = generate(
                data["engine"], data["goal"], tuple(_STEPS), source=source
            )
            if m.automation_paused() or not allowed():
                return ActionResult("Agent access paused. No draft saved.", "blocked")
            if source:
                return _save_source(name, data["goal"], proposal, m)
            if proposal == {}:
                followup = _propose(
                    brain, name, data["goal"], data["engine"], source=True
                )
                if followup.status != "waiting_approval":
                    return followup
                return ActionResult(
                    f"No matching local operation. Review optional Python draft request #{followup.approval_id} "
                    "in Inbox. No code was generated or installed.",
                    "partial",
                )
            draft = validate(proposal)
            verified = _verify_goal(data["goal"], draft)
        except (
            ValueError,
            TypeError,
            KeyError,
            SyntaxError,
            ArithmeticError,
            OSError,
            RuntimeError,
        ):
            return ActionResult(
                "The coding agent did not return a supported, tested tool. No tool was installed. "
                "Check its sign-in or request a simpler formula or text operation.",
                "failed",
            )
        if m.automation_paused():
            return ActionResult("Automation paused. Nothing installed.", "blocked")
        check = (
            "Independent examples passed"
            if verified
            else "Agent example only. Check the rule yourself"
        )
        review = install_review(brain, name, draft, data["engine"] + " · " + check)
        return ActionResult(
            f"{check}. Review installation #{review.approval_id} in Inbox.",
            "partial",
        )
    if kind == "tool_install":
        draft = validate(data["draft"])
        with m._lock, m.conn:
            cur = m.conn.execute(
                "INSERT OR IGNORE INTO personal_tools VALUES(?,?,?)",
                (m.workspace_slug, name, json.dumps(draft)),
            )
            if cur.rowcount != 1:
                return ActionResult(
                    "A tool with that name already exists. Nothing replaced.", "failed"
                )
        return ActionResult(
            f"Installed {name}. Try “Run tool {name} on {draft['input'].strip()}”.",
            "done",
        )
    if kind == "tool_forget":
        with m._lock, m.conn:
            cur = m.conn.execute(
                "DELETE FROM personal_tools WHERE workspace=? AND name=? AND spec=?",
                (m.workspace_slug, name, data["saved"]),
            )
            if cur.rowcount and m.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_tool_versions' LIMIT 1"
            ).fetchone():
                m.conn.execute(
                    "DELETE FROM personal_tool_versions WHERE workspace=? AND name=?",
                    (m.workspace_slug, name),
                )
        return ActionResult(
            "Tool removed." if cur.rowcount else "Tool changed or already removed.",
            "done" if cur.rowcount else "failed",
        )
    raise ValueError


def requested(text):
    line = text.strip().rstrip(".?!")
    return bool(
        _CREATE.fullmatch(line)
        or _RUN.fullmatch(line)
        or _MANAGE.fullmatch(line)
        or line.casefold()
        in ("show my tools", "list my tools", "coding agents", "show coding agents")
    )


def handle(brain, text):
    original = text.strip()
    text = original.rstrip(".?!")
    low = text.casefold()
    if low in ("help with tools", "help with tool builder", "how do i build a tool"):
        return ActionResult(_HELP, "done")
    if low in ("coding agents", "show coding agents"):
        from .coding_bridge import status

        return ActionResult(status(), "done")
    m = brain.memory
    if low in ("show my tools", "list my tools"):
        with m._lock:
            names = [
                row[0]
                for row in m.conn.execute(
                    "SELECT name FROM personal_tools WHERE workspace=? ORDER BY name",
                    (m.workspace_slug,),
                )
            ]
        return ActionResult(
            "Your tools · " + ", ".join(names) if names else _HELP, "done"
        )
    try:
        create = _CREATE.fullmatch(text)
        if create:
            goal = create["goal"].rstrip(".")
            engine = "auto"
            choice = re.search(
                r" (?:using|with) (opencode|antigravity|agy|codex|local)$", goal, re.I
            )
            if choice:
                engine = choice[1].lower()
                goal = goal[: choice.start()]
            name = (
                create["name"]
                or create["before"]
                or re.sub("[^a-z0-9 ]", "", goal.lower()).strip()
            ).lower()
            name = " ".join(name.split()[:5])
            return _propose(brain, name, goal, engine, source=bool(create["source"]))
        match = _RUN.fullmatch(original)
        manage = _MANAGE.fullmatch(text)
        if not match and not manage:
            return None
        name = _check_name(
            (match["name"] or match["before"] if match else manage[2]).lower()
        )
        row = _lookup(m, name)
        if not row and match and builtin(name) is not None:
            return _propose(brain, name, name, "local")
        if (
            not row
            and match
            and re.search(
                r" (formatter|cleaner|calculator|converter|counter|sorter|normalizer)$",
                name,
            )
        ):
            # A missing tool can be proposed from its name alone. Never send the input.
            return _propose(
                brain, name, "Design a tool named " + name + ". Return {} if ambiguous."
            )
        if not row:
            return ActionResult(
                f"I don’t have {name}. Say “Build a tool called {name} to …” and describe the result.",
                "clarify",
            )
        draft = validate(json.loads(row[0]))
        if match:
            if mask_secrets(match["value"]) != match["value"]:
                return ActionResult("Keep secrets out of tool inputs.", "blocked")
            return ActionResult(evaluate(draft["spec"], match["value"]), "done")
        if manage[1].lower() == "forget":
            return brain._request_approval(
                "tool_forget",
                "Remove " + details(name, draft),
                dict(name=name, saved=row[0]),
            )
        return ActionResult(details(name, draft), "done")
    except (ValueError, KeyError, SyntaxError, TypeError, ArithmeticError):
        return ActionResult(
            "Check the tool name, formula or input. " + _HELP, "clarify"
        )


def offer(brain, text, reply):
    """A refusal can only propose a draft from the user's words. Never send the model answer."""
    if not _MISSING.search(str(reply)[:240]) or not safe(text):
        return None
    if not re.match(
        r"(?i)^(?:(?:can you|please|could you) )?(?:calculate|convert|format|transform|extract|count|sort|turn|generate|translate|clean|summarize|normalize|split|combine|deduplicate|uppercase|lowercase|reverse|average|sum|trim|round|multiply|double|apply)\b",
        text,
    ):
        return None
    text = re.sub(r"^(?:can you|please|could you) ", "", text, flags=re.I)
    name = " ".join(re.findall(r"[a-z]+", text.lower())[:4])
    if not name:
        return None
    try:
        return _propose(brain, name, text)
    except (ValueError, TypeError, ArithmeticError, SyntaxError):
        return None
