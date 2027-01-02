"""Paired component trials, using specific locally installed reference snapshots.

Opt in by passing --downloads and --torvis. No releases, installer execution,
personal profiles, microphone, live desktop launches or model traffic.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ARITHMETIC = [
    ("cart", "x*3+2", "19.95", "61.85"),
    ("discount", "x*(1-0.15)", "480", "408"),
    ("negative", "(x-12)*2", "3", "-18"),
    ("precedence", "x+6/2", "1", "4"),
    ("reject zero denominator", "x/0", "1", None),
]
TABS = [
    ("two tabs", "Project", 2, False),
    ("Unicode workspace", "வரவு", 1, False),
    ("eight tabs", "Eight", 8, False),
    ("nine tabs", "Nine", 9, False),
    ("browser refused", "Blocked", 2, True),
]
MESSAGES = ["Invoice 42", "வணக்கம்", "North & South <draft>", "Line 1\nLine 2", "Item " + "a"*1000]


def checked(content, digest):
    if sha256(content).hexdigest() != digest:
        raise ValueError("Reference version changed. Review it before running.")
    return content


@contextmanager
def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {name: mod}):
        spec.loader.exec_module(mod)
        yield mod


def calculators(downloads, root):
    from zeno.tool_builder import evaluate
    repo = downloads/"OpenJarvis-main"/"OpenJarvis-main"
    checked((repo/"src/openjarvis/tools/calculator.py").read_bytes(),
            "60f08d48ad2af2e8640ec919fb9c461447ca0878e86391a6998c7eb26c9b7b61")
    # Use OpenJarvis's own environment and the public calculator tool.
    script = """
import json,sys,socket
from pathlib import Path
from unittest.mock import patch
with patch.object(socket.socket,'connect',side_effect=PermissionError('offline')):
    from openjarvis.tools import calculator
    if Path(calculator.__file__).resolve()!=Path(sys.argv[1]).resolve():
        raise RuntimeError('Unexpected calculator source')
    tool=calculator.CalculatorTool()
    results=[]
    for expression in json.load(sys.stdin):
        response=tool.execute(expression=expression)
        results.append(response.content if response.success else None)
    print(json.dumps(results))
"""
    expressions = [expr.replace("x", val) for _,expr,val,_ in ARITHMETIC]
    proc = subprocess.run([str(repo/".venv/Scripts/python.exe"), "-I", "-B", "-c", script,
                           str(repo/"src/openjarvis/tools/calculator.py")], cwd=root,
                          input=json.dumps(expressions), text=True, capture_output=True, timeout=40, check=True)
    results = json.loads(proc.stdout)
    def matches(value, expected):
        if expected is None or value is None:
            return value is expected
        return abs(Decimal(value) - Decimal(expected)) < Decimal("0.000001")
    for (name, expr, val, expected), other in zip(ARITHMETIC, results, strict=True):
        try:
            ours = evaluate({"formula":expr}, val)
        except (ArithmeticError, ValueError):
            ours = None
        yield name, matches(ours, expected), matches(other, expected)


def workspaces(downloads, root):
    from zeno import flowstate
    file = downloads/"Brahma-Ai-Evo-main/Brahma-Ai-Evo-main/core/flowstate.py"
    checked(file.read_bytes(), "5b9471e3b9ad8394c3ea8a28f5ea08f102dba7b3ad0372270e33fea1b3547045")
    paths = ModuleType("core.user_paths")
    paths.get_user_data_dir = lambda: root
    processes = ModuleType("psutil")
    processes.process_iter = lambda *args: []
    with patch.dict(sys.modules, {"core.user_paths":paths, "psutil":processes}), module("ref_flowstate",file) as ref:
        for title, name, count, fail in TABS:
            tabs = [f"https://example.org/task/{i}" for i in range(count)]
            store = root/"zeno-flow.json"
            flowstate.FlowStateStore(store).save(name, dict(tabs=tabs, tab_window=True, restore_thread=False))
            record = flowstate.FlowStateStore(store).get(name)
            z_calls, b_calls = [], []
            def launcher(log):
                def launch(argv, **kw):
                    log.append(argv[2:])
                    if fail:
                        raise OSError("Synthetic launch refusal")
                return launch
            with patch("zeno.browser_profile.chrome_executable", return_value="fixture"), \
                    patch.object(flowstate,"launch_browser",side_effect=launcher(z_calls)):
                ours = flowstate.launch_snapshot(record, None)
            manager = ref.FlowStateManager()
            manager.extract_chrome_tabs = lambda: tabs
            manager.extract_edge_tabs = manager.extract_vscode_workspaces = lambda: []
            manager.snapshot_workspace(name)
            restored = ref.FlowStateManager()
            restored._find_browser_exe = lambda _: "fixture"
            with patch.object(ref.subprocess, "Popen", side_effect=launcher(b_calls)):
                other = restored.restore_workspace(name)
            # Exact list, order and one handoff. No success on a rejected launch.
            yield (title, z_calls == [tabs] and ours["status"] == ("failed" if fail else "done"),
                   b_calls == [tabs] and other["success"] is (not fail))


def tasks(downloads, root):
    from zeno import workstation as desk
    sdk = "bridges.python.src.sdk.memory"
    constants = ModuleType("bridges.python.src.constants")
    constants.PROFILE_NATIVE_SKILLS_PATH = str(root)
    constants.SKILL_PATH = str(root/"todo_list_skill")
    (root/"todo_list_skill/memory").mkdir(parents=True)
    with ZipFile(downloads/"leon-develop.zip") as archive:
        for filename, key, digest in (
            ("sdk.py","bridges/python/src/sdk/memory.py","56c361775bd2686c63f6bdca15e81a272618bafa0694c8b99e8379878be38dba"),
            ("todo.py","skills/native/todo_list_skill/src/lib/memory.py","089d258c220653991f37b9e17e21a4725b4d599f26f0b942c6a78c56cf055568"),
        ):
            (root/filename).write_bytes(checked(archive.read("leon-develop/"+key), digest))
    with patch.dict(sys.modules,{constants.__name__:constants}), module(sdk,root/"sdk.py"):
        todo = "Tasks"
        names = ["Check invoice", "பணி"]
        with module("ref_todo",root/"todo.py") as ref:
            ref.create_todo_list("group",todo)
            for i, name in enumerate(names):
                ref.create_todo_item(str(i),todo,name)
                desk.add_reminder(name, 300+i, data_dir=root)
        with module("ref_reopened",root/"todo.py") as ref:
            def results():
                return ([(r["text"],r["done"]) for r in desk.list_reminders(data_dir=root)],
                        [(r["name"],r["is_completed"]) for r in ref.get_todo_items(None,todo)])
            a,b = results()
            yield "reload both records", [r[0] for r in a]==names, [r[0] for r in b]==names
            yield "new tasks pending", a==[(n,False) for n in names], b==[(n,False) for n in names]
            first = desk.list_reminders(data_dir=root)[0]
            for i in range(2):
                desk.mark_reminders_done([first], data_dir=root)
                ref.complete_todo_item(todo,names[0])
                a,b = results()
                expected=[(names[0],True),(names[1],False)]
                yield ("repeat completion" if i else "complete only first"), a==expected,b==expected
        with module("ref_final",root/"todo.py") as ref:
            a,b = results()
            yield "completion after reload", a==expected,b==expected


def phones(torvis, root):
    from playwright.sync_api import sync_playwright
    html = checked((torvis/"dashboard/static/app.html").read_bytes(),
                   "1172c1f19746ff11540d3fe5d23c3e0ff06c20b75fa0f944fbd5053aec57ba54").decode("utf8")
    for key, value in {"PRODUCT":"Torvis","ASSISTANT":"Torvis","ASSISTANT_JSON":'"Torvis"',
                       "PORT":"8080","IP":"127.0.0.1"}.items():
        html=html.replace("__"+key+"__",value)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome",headless=True)
        try:
            z, t = [browser.new_page(viewport={"width":390,"height":844}, service_workers="block") for _ in range(2)]
            for page in (z,t):
                page.set_default_timeout(8000)
                page.route("**/*",lambda r:r.abort())
            z.route("http://localhost/zeno", lambda r:r.fulfill(content_type="text/html",body=(ROOT/"zeno/ui/phone.html").read_text("utf8")))
            z.route("http://localhost/status",lambda r:r.fulfill(json={"name":"Fixture"}))
            z.add_init_script("localStorage.setItem('zeno-phone-session','test-only')")
            z.goto("http://localhost/zeno")
            t.route("http://localhost/torvis",lambda r:r.fulfill(content_type="text/html",body=html))
            # Entirely synthetic transport. The installed server is never contacted.
            t.add_init_script("""sessionStorage.setItem('jarvis_token','test-only');
                window.WebSocket = class {constructor(){window.fixtureSocket=this;} send(){} close(){} };""")
            t.goto("http://localhost/torvis")
            for i, message in enumerate(MESSAGES):
                z.route("http://localhost/chat",lambda r:r.fulfill(json={"reply":message}),times=1)
                z.fill("#question","Example")
                z.locator("#ask button").first.click()
                z.locator("#messages article").nth(i*2+1).wait_for()
                t.evaluate("""s=>window.fixtureSocket.onmessage({data:JSON.stringify({type:'log',speaker:'jarvis',text:s})})""",message)
                ours=z.locator("#messages article").last
                other=t.locator("#feed .msg-j").last
                def visible_text(node):
                    return (node.is_visible() and node.text_content().endswith(message)
                            and node.locator("draft").count()==0)
                yield ("plain text","Tamil","literal markup","line break","long reply")[i],visible_text(ours),visible_text(other)
        finally:
            browser.close()


def run(downloads, torvis):
    import socket
    results = []
    for name, adapter in (("openjarvis",calculators),("brahma_evo",workspaces),("leon",tasks),("torvis",phones)):
        for repeat in (1,2):
            with tempfile.TemporaryDirectory(prefix="zeno-pair-") as folder:
                try:
                    def measure():
                        return list(adapter(torvis if name=="torvis" else downloads,Path(folder)))
                    if name=="torvis":
                        trials=measure()
                    else:
                        with patch.object(socket.socket, "connect", side_effect=PermissionError("Offline trial")):
                            trials=measure()
                    if len(trials)!=5:
                        raise ValueError("Incomplete adapter")
                    for label, ours, theirs in trials:
                        results.append(dict(reference=name, repeat=repeat, case=label, zeno=ours, other=theirs))
                except Exception as error:
                    import traceback
                    traceback.print_exc(limit=3,file=sys.stderr)
                    results.append(dict(reference=name,repeat=repeat,blocked=type(error).__name__))
    return results


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downloads",type=Path,required=True)
    parser.add_argument("--torvis",type=Path,required=True)
    args=parser.parse_args()
    data=run(args.downloads,args.torvis)
    print(json.dumps(data))
    sys.exit(int(any("blocked" in r for r in data)))
