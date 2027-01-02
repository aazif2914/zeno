"""Lightweight localhost dashboard; UI sources live in ui/ without a build step."""
from __future__ import annotations

import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .brief import build_briefing
from .config import ASSET_ROOT, PROVIDER_NAMES, custom_endpoint, key_status, set_custom_endpoint, set_key
from .conversation import private_input, run_turn, text_attachments
from .keys_hub import test_keys

UI_DIR = Path(__file__).resolve().parent / "ui"
CONNECTION_GUIDES = (UI_DIR / "connection_guides.js").read_text(encoding="utf-8") + "\n"
OS_PAGE = (UI_DIR / "os.html").read_text(encoding="utf-8").replace(
    "__ZENO_OS_STYLE__", (UI_DIR / "os.css").read_text(encoding="utf-8")
).replace("__ZENO_OS_SCRIPT__", CONNECTION_GUIDES + (UI_DIR / "os.js").read_text(encoding="utf-8"))
PAGE = (UI_DIR / "index.html").read_text(encoding="utf-8").replace(
    "__ZENO_STYLE__", (UI_DIR / "interface.css").read_text(encoding="utf-8")
).replace("__ZENO_SCRIPT__", CONNECTION_GUIDES + "\n".join((UI_DIR / name).read_text(encoding="utf-8")
                                       for name in ("app.js", "studio.js", "system.js", "presence.js", "brain_graph.js")))

# Exact allowlist: never expose config, state, or arbitrary filesystem paths.
ASSETS = {
    "/assets/logo.png": ("logo.png", "image/png"),
    "/assets/mark.svg": ("mark.svg", "image/svg+xml"),
    "/assets/core.svg": ("core.svg", "image/svg+xml"),
    "/assets/fonts/dm-sans.woff2": ("fonts/dm-sans.woff2", "font/woff2"),
    "/assets/fonts/newsreader.woff2": ("fonts/newsreader.woff2", "font/woff2"),
    "/assets/fonts/chakra-petch.woff2": ("fonts/chakra-petch.woff2", "font/woff2"),
    "/assets/fonts/ibm-plex-mono.woff2": ("fonts/ibm-plex-mono.woff2", "font/woff2"),
}


def _revenue() -> list:
    try:
        from .commerce2 import revenue_series
        return revenue_series(days=14)
    except Exception:
        return []


def make_handler(brain):
    # Per-launch token: the served page carries it, mutating API calls must
    # present it. Other local processes cannot drive approvals/mic/etc.
    _token = secrets.token_hex(16)
    _page = PAGE.replace("__ZENO_TOKEN__", _token)
    _os_page = OS_PAGE.replace("__ZENO_TOKEN__", _token)
    from .phone_approval import CALLBACK_PATH, PhoneApprovals
    phone_approvals = PhoneApprovals(brain)
    from .phone_companion import PhoneCompanion
    from .config import DATA_DIR
    from .connect.download import ApkShare
    apk_share = ApkShare(ASSET_ROOT / "android/app/build/outputs/apk/debug/app-debug.apk")
    intro_seen = DATA_DIR / "connect-intro-seen"
    companion_phone = PhoneCompanion(DATA_DIR / "phone-pairings.json")
    from .connect import ConnectGateway
    connect_gateway = ConnectGateway(DATA_DIR / "connect-devices.json", admin_token=_token)
    from .connect.live import LiveConnect
    connect_gateway.companion = LiveConnect(brain, connect_gateway)
    from .connect.approvals import make_phone_command_router
    from .connect.chat import make_thread_chat
    try:
        brain.connect_gateway = connect_gateway
    except Exception:
        pass
    _brain_memory = getattr(brain, "memory", None)
    if _brain_memory is not None:
        _command_router = make_phone_command_router(_brain_memory, connect_gateway)
        connect_gateway.chat_handler = make_thread_chat(
            _brain_memory, connect_gateway.registry, command_router=_command_router,
            owner_access=lambda device: bool(connect_gateway.tls and device.get("id")
                and device["id"] == connect_gateway.companion.owner
                and (connect_gateway.registry.get(device["id"]) or {}).get("tier") in ("control","dangerous")))

    def _connect_event(device, payload):
        if payload.get("kind") != "notification":
            return
        if not connect_gateway.tls or device.get("id") != connect_gateway.companion.owner:
            return
        from .conversation import private_input
        from .private_text import mask_secrets
        memory = getattr(brain, "memory", None)
        if memory is None:
            return
        text = f"[{payload.get('package')}] {payload.get('title')}: {payload.get('text')}".strip()
        if (25 < len(text) < 1500 and not private_input(text) and mask_secrets(text) == text
                and not re.search(r"(?i)\b(otp|verification|one.time|passcode|security code|password|login code|\d{4,8})\b", text)):
            memory.remember(text, source="android-notifications", topic="phone")

    connect_gateway.event_handler = _connect_event

    def _mesh_task(device, payload):
        task = str(payload.get("task") or "").strip()
        if not task or len(task) > 4000:
            return {"ok": False, "error": "empty or oversized mesh task"}
        from .actions import requires_local_review
        from .ears import strip_leading_wake_word
        from .tool_builder import requested
        _, command = strip_leading_wake_word(task)
        if requires_local_review(command) or requested(command):
            return {"ok": False, "error": "Review this request on the PC."}
        return {"ok": True, "reply": str(brain.handle(task))[:8000]}

    connect_gateway.mesh_handler = _mesh_task
    from .groups import GroupStore
    group_store = GroupStore(DATA_DIR / "groups.json")
    from .group_runtime import GroupRuntime
    group_runtime = GroupRuntime(group_store,
                                 second_brain=getattr(brain, "second_brain", None))
    receptionist_state = {"running": False, "result": None}

    class Handler(BaseHTTPRequestHandler):
        close_phone = staticmethod(lambda: (apk_share.stop(), companion_phone.stop(), connect_gateway.stop()))

        def log_message(self, fmt, *args):
            pass

        def _send(self, body, code=200, ctype="application/json"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, body, code=200):
            return self._send(json.dumps(body), code)

        def _require_token(self, message: str = "Reload the dashboard to continue.") -> bool:
            if self.headers.get("X-Zeno-Token") == _token:
                return True
            self._json({"error": message}, 401)
            return False

        def _studio_allowed(self) -> bool:
            host = self.headers.get("Host", "")
            port = self.server.server_port
            origin = self.headers.get("Origin")
            return (host in {f"127.0.0.1:{port}", f"localhost:{port}"}
                    and (origin is None or origin == f"http://{host}"))

        def do_GET(self):
            try:
                return self._get()
            except (BrokenPipeError, ConnectionError):
                pass  # The browser closed or cancelled a request.
            except Exception:
                try:
                    return self._json({"error": "This view could not load. Check the local service and try again."}, 500)
                except (BrokenPipeError, ConnectionError):
                    pass

        def _get(self):
            u = urlparse(self.path)
            if u.path == "/":
                return self._send(_os_page, ctype="text/html; charset=utf-8")
            if u.path == "/legacy":
                return self._send(_page, ctype="text/html; charset=utf-8")
            if u.path in ASSETS:
                filename, mime = ASSETS[u.path]
                asset = ASSET_ROOT / "assets" / filename
                if asset.is_file():
                    return self._send(asset.read_bytes(), ctype=mime)
                return self._json({"error": "Asset not found"}, 404)
            if u.path == "/favicon.ico":
                return self._send(b"", 204, "image/x-icon")
            m = brain.memory
            if u.path.startswith("/api/studio") and not self._studio_allowed():
                return self._json({"error": "Open Workspace from the local Zeno dashboard."}, 403)
            if u.path == "/api/studio/flowstate":
                if not self._require_token():
                    return None
                from .flowstate import store_for

                return self._json({"snapshots": store_for(m).list(), "projects": m.workspace_items("project")})
            if u.path == "/api/studio/space-cleaner":
                if not self._require_token():
                    return None
                from .space_cleaner import scan

                return self._json(scan())
            if u.path == "/api/studio/appearance":
                items = m.workspace_items("appearance")
                return self._json({"theme": items[0]["value"] if items else "original"})
            if u.path == "/api/studio":
                if not self._require_token("Reload the dashboard to view your workspace."):
                    return None
                from .studio import summary

                return self._json(summary(m))
            if u.path == "/api/attention":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .initiative import pulse, suggestion
                return self._json({"notice": suggestion(m), "pulse": pulse(m)})
            if u.path == "/api/assistant-identity":
                if not self._studio_allowed() or self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Open Settings on this PC."}, 403)
                return self._json(m.assistant_identity())
            if u.path == "/api/owner":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .daily_context import owner, weather
                return self._json({"owner": owner(m), "weather": weather(m)})
            if u.path == "/api/memory/day":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .daily_context import timeline
                try:
                    return self._json(timeline(m, parse_qs(u.query).get("day", [""])[0]))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if u.path == "/api/patterns":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .insights import analyze_patterns

                return self._json(analyze_patterns(brain.suite))
            if u.path == "/api/brief":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .modes import active_mode_id

                mid = active_mode_id()
                return self._json({"mode": mid, "text": brain.suite.briefing_text(mid, second_brain=brain.second_brain)})
            if u.path == "/api/decisions":
                if not self._require_token("Reload the dashboard."):
                    return None
                return self._json({"decisions": brain.suite.decision_list(limit=30), "due": brain.suite.decision_due()})
            if u.path == "/api/mode":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .modes import active_mode_id, list_modes_payload

                return self._json({"active": active_mode_id(), "modes": list_modes_payload()})
            if u.path == "/api/suite":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .backup import list_backups
                from .modes import active_mode_id

                bdir = brain.memory.db_path.parent if str(brain.memory.db_path) != ":memory:" else None
                return self._json({
                    "mode": active_mode_id(),
                    "deal_summary": brain.suite.deal_summary(),
                    "deals": brain.suite.deal_list(limit=30),
                    "journal_stats": brain.suite.journal_stats(),
                    "journal": brain.suite.journal_list(limit=30),
                    "notices": brain.suite.notice_list(limit=30),
                    "card_stats": brain.suite.card_stats(),
                    "cards_due": brain.suite.card_due(limit=20),
                    "assignments": brain.suite.assignment_list(include_done=False, limit=30),
                    "backups": list_backups(bdir) if bdir else [],
                })
            if u.path == "/api/suite/store":
                if not self._require_token():
                    return None
                from requests.exceptions import RequestException

                from .ecommerce import store_connection, store_status

                if not store_connection()["configured"]:
                    return self._json({"ok": False, "detail": "Needs setup. Connect WooCommerce first."}, 409)
                try:
                    status = store_status()
                except (RequestException, RuntimeError, ValueError):
                    return self._json({"ok": False, "detail": "Store unavailable. Test WooCommerce in Connections."}, 502)
                return self._json({"ok": True, "processing_orders": status["open_orders"], "out_of_stock": status["out_of_stock"]})
            if u.path == "/api/backup/list":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .backup import list_backups

                bdir = brain.memory.db_path.parent if str(brain.memory.db_path) != ":memory:" else None
                return self._json({"backups": list_backups(bdir) if bdir else []})
            if u.path in ("/api/second-brain/graph", "/api/second-brain/note"):
                if not self._studio_allowed() or not self._require_token():
                    if not self._studio_allowed():
                        return self._json({"error": "Open Second Brain on this computer."}, 403)
                    return None
                qs = parse_qs(u.query)
                raw_id = qs.get("id", [""])[0]
                if raw_id and (not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id) > 18
                               or int(raw_id) < 1):
                    return self._json({"error": "Choose a valid note."}, 400)
                eid = int(raw_id) if raw_id else None
                sb = brain.second_brain
                if u.path.endswith("/note"):
                    entry = sb.get(eid) if eid is not None else None
                    return self._json({"entry": entry}) if entry else self._json({"error": "Note not found."}, 404)
                status = qs.get("status", [""])[0] or None
                graph = sb.graph(domain=qs.get("domain", [""])[0] or None,
                                 query=qs.get("q", [""])[0][:300], focus=eid, status=status)
                return self._json(graph) if graph is not None else self._json({"error": "Note not found."}, 404)
            if u.path == "/api/second-brain":
                if not self._require_token("Reload the dashboard."):
                    return None
                from .second_brain import DOMAINS, KINDS

                qs = parse_qs(u.query or "")
                dom = (qs.get("domain") or [""])[0].strip() or None
                q = (qs.get("q") or [""])[0].strip()
                sb = brain.second_brain
                status = (qs.get("status") or [""])[0] or None
                semantic = False
                if q and qs.get("semantic") == ["1"]:
                    entries, semantic = sb.hybrid_recall(q[:300], domain=dom, status=status, limit=40)
                else:
                    entries = (sb.recall(q[:300], domain=dom, limit=40, status=status) if q
                               else sb.list_entries(domain=dom, limit=40, status=status))
                return self._json({
                    "stats": sb.stats(),
                    "embedding": sb.embedding_status(),
                    "semantic": semantic,
                    "semantic_chat": sb.use_semantic_chat(),
                    "entries": entries,
                    "domains": list(DOMAINS),
                    "kinds": list(KINDS),
                })
            if u.path == "/api/gesture":
                if not self._studio_allowed():
                    return self._json({"error": "Open Workspace on this computer."}, 403)
                if not self._require_token():
                    return None
                from .hand_tracking import status

                return self._json(status())
            if u.path == "/api/everyday/subtitles":
                if not self._studio_allowed():
                    return self._json({"error":"Open Tools on this computer."},403)
                if not self._require_token():
                    return None
                from .everyday import translation_status

                try:
                    result=translation_status(parse_qs(u.query).get("id",[""])[0],m.db_path.parent/"subtitles")
                    return self._json(result)
                except ValueError as error:
                    return self._json({"error":str(error)},404)
            if u.path == "/api/app-usage":
                if not self._studio_allowed():
                    return self._json({"error": "Open Desktop tools on this computer."}, 403)
                if not self._require_token():
                    return None
                from .app_usage import today

                return self._json(today(m))
            if u.path in ("/api/desktop/windows", "/api/desktop/buttons"):
                if not self._studio_allowed():
                    return self._json({"error": "Use Desktop tools on this PC."}, 403)
                if not self._require_token():
                    return None
                from . import desktop_access

                if u.path.endswith("/windows"):
                    result = desktop_access.windows()
                else:
                    raw = parse_qs(u.query).get("window", [""])[0]
                    if not raw.isascii() or not raw.isdecimal() or len(raw) > 19:
                        return self._json({"error": "Choose an open window."}, 400)
                    result = desktop_access.buttons(int(raw))
                return self._json(result, 200 if result.get("ok") else 409)
            if u.path == "/api/routing":
                if not self._studio_allowed() or self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Open Models in the local Zeno window."}, 403)
                from .providers.router import route_status
                return self._json({**route_status(), "experience": brain.memory.route_experience()})
            if u.path == "/api/system-console":
                if not self._studio_allowed() or self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Open System in the local Zeno window."}, 403)
                from .config import interaction_settings, load_settings
                from .providers.ollama import status as ollama_status
                from .providers.router import route_status
                from .workstation import system_status
                from .voice import current_profile
                from .ears import streaming_status

                cfg = load_settings()
                speech = streaming_status()
                return self._json({"host": system_status(include_battery=False), "routing": route_status(),
                                   "ollama": ollama_status(), "interaction": interaction_settings(),
                                   "zeno_mode": cfg.get("zeno_mode") or "",
                                   "mode_intro_seen": cfg.get("mode_intro_seen") is True,
                                   "voice": {"phase": speech.get("phase"), "engine": speech.get("engine"),
                                             "profile": current_profile()}})
            if u.path == "/api/status":
                return self._json({"facts": m.fact_count(), "knowledge": m.knowledge_count(),
                                   "pending_approvals": len(m.pending_approvals()), "watchers": m.list_watchers()})
            if u.path == "/api/app-watch":
                if not self._studio_allowed():
                    return self._json({"error": "Use Inbox on this computer."}, 403)
                if not self._require_token():
                    return
                from .app_watch import status as app_status
                return self._json(app_status(brain.memory))
            if u.path == "/api/ops-risks":
                if not self._studio_allowed():
                    return self._json({"error": "Use Inbox on this computer."}, 403)
                if not self._require_token():
                    return
                from .ops_risks import build_ops_risks
                return self._json(build_ops_risks(
                    brain.memory, suite=getattr(brain, "suite", None), require_invoices=True
                ))
            if u.path == "/api/procedures":
                if not self._studio_allowed():
                    return self._json({"error": "Use Extensions on this computer."}, 403)
                if not self._require_token():
                    return
                from .procedures import list_records
                return self._json({"items": list_records(brain.memory)})
            if u.path == "/api/auto-policy":
                if not self._studio_allowed():
                    return self._json({"error": "Use Extensions on this computer."}, 403)
                if not self._require_token():
                    return
                from .auto_policy import get_policy
                return self._json(get_policy(brain.memory))
            if u.path == "/api/diagnostics":
                if not self._studio_allowed():
                    return self._json({"error": "Use Extensions on this computer."}, 403)
                if not self._require_token():
                    return
                from .procedures import export_sanitized
                from .providers.outcomes import summary_by_task, system_memory
                return self._json({
                    "memory": system_memory(),
                    "routing": summary_by_task(),
                    "procedures_export": export_sanitized(brain.memory),
                })
            if u.path == "/api/mail-watch":
                if not self._studio_allowed():
                    return self._json({"error": "Use Inbox on this PC."}, 403)
                if not self._require_token():
                    return
                from .mail_watch import status as mail_status
                return self._json(mail_status(brain.memory))
            if u.path == "/api/zeno-mode":
                from .config import load_settings
                if not self._require_token():
                    return
                cfg = load_settings()
                return self._json({"first_launch": not cfg.get("mode_intro_seen"),
                                   "mode": cfg.get("zeno_mode") or ""})
            if u.path == "/api/local-models/status":
                if not self._require_token():
                    return
                from .providers.ollama import status
                return self._json(status())
            if u.path == "/api/local-models":
                if not self._require_token():
                    return
                from .providers.ollama import chat_models, selected_model
                try:
                    return self._json({"models": chat_models(), "selected": selected_model()})
                except (OSError, ValueError):
                    return self._json({"error": "Start Ollama on this PC and refresh."}, 503)
            if u.path == "/api/gpu/notebook":
                if not self._studio_allowed() or not self._require_token():
                    return
                qs = parse_qs(u.query)
                name = qs.get("name", [""])[0]
                if name not in ("ZenO_Kaggle_2xT4_Flagship.ipynb", "ZenO_Colab_GPU_Server.ipynb", "ZenO_Colab_Media_Worker.ipynb"):
                    return self._json({"error": "Unknown notebook"}, 404)
                from .config import load_settings
                paired_param = qs.get("paired", [""])[0]
                use_paired = paired_param == "1" or (
                    paired_param != "0" and load_settings().get("zeno_mode") == "power"
                )
                if use_paired:
                    from .gpu_pairing import paired_notebook
                    try:
                        return self._send(paired_notebook(name), ctype="application/x-ipynb+json")
                    except ValueError as error:
                        return self._json({"error": str(error)}, 500)
                return self._send((ASSET_ROOT / "deploy" / name).read_bytes(), ctype="application/x-ipynb+json")
            if u.path == "/api/gpu/health":
                from .providers.direct import probe_gpu_endpoint
                if not self._require_token():
                    return
                slot = parse_qs(u.query).get("slot", ["gpu_primary"])[0]
                if slot not in ("gpu_primary", "gpu_worker"):
                    return self._json({"error":"Unknown GPU slot"}, 400)
                from .config import interaction_settings, load_settings
                mode = load_settings().get("zeno_mode")
                query = parse_qs(u.query)
                if mode == "local" or interaction_settings().get("local_only"):
                    return self._json({"health": {"ok": False, "error": "Local mode blocks GPU requests."}})
                if "watch" in query and mode != "power":
                    return self._json({"health": {"ok": False, "error": "Select Power to monitor this GPU."}})
                return self._json({"health": probe_gpu_endpoint(slot, refresh=query.get("refresh") == ["1"])})
            if u.path == "/api/keys":
                from .config import gpu_endpoint
                slots = {slot: {k: v for k,v in gpu_endpoint(slot).items() if k in ("base_url","model")}
                         for slot in ("gpu_primary", "gpu_worker")}
                return self._json({"status": key_status(), "providers": list(PROVIDER_NAMES),
                                   "custom": slots["gpu_primary"], **slots})
            if u.path == "/api/approvals":
                if not self._require_token("Reload the dashboard to view approvals."):
                    return None
                return self._json({"approvals": m.pending_approvals()})
            if u.path == "/api/briefing":
                if not self._require_token("Reload the dashboard to view your briefing."):
                    return None
                return self._json({"text": build_briefing(m)})
            if u.path == "/api/reminders":
                from .workstation import due_reminders

                if not self._require_token("Reload the dashboard to view reminders."):
                    return None
                return self._json({"reminders": due_reminders()})
            if u.path == "/api/schedules":
                if not self._require_token("Reload the dashboard to view schedules."):
                    return None
                schedules = [job for job in m.list_jobs()
                             if job["kind"] == "scheduled_command" and
                             not private_input(job["name"].removeprefix("cmd:"))]
                return self._json({"schedules": schedules})
            if u.path == "/api/welcome":
                if not self._studio_allowed() or self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Open Companion on this PC."}, 403)
                from .config import load_settings
                from .initiative import welcome

                enabled = load_settings().get("boot_greeting", True)
                return self._json({"welcome": welcome(m) if enabled else None})
            if u.path == "/api/memory":
                if not self._require_token("Reload Zeno to view saved memory."):
                    return None
                return self._json({"facts": m.recall(parse_qs(u.query).get("q", [""])[0], limit=30)})
            if u.path == "/api/threads/active":
                if not self._require_token("Reload the dashboard to open your conversation."):
                    return None
                return self._json({"id": m.active_conversation()})
            if u.path == "/api/threads":
                if not self._require_token("Reload the dashboard to view conversations."):
                    return None
                query = parse_qs(u.query).get("q", [""])[0].strip()[:200]
                return self._json({"threads": m.list_threads(query)})
            if u.path == "/api/conversation":
                if not self._require_token("Reload the dashboard to view your conversation."):
                    return None
                params = parse_qs(u.query)
                query = params.get("q", [""])[0].strip()
                if "thread" in params:
                    try:
                        thread_id = int(params["thread"][0])
                        before = int(params.get("before", ["0"])[0])
                        if not 0 <= thread_id < 2**63 or not 0 <= before < 2**63:
                            raise ValueError
                    except ValueError:
                        return self._json({"error": "Invalid conversation or cursor."}, 400)
                    thread = m.get_thread(thread_id)
                    if thread is None:
                        return self._json({"error": "This conversation was deleted."}, 404)
                    turns = m.thread_turns(thread_id, limit=41, before=before)
                    return self._json({"thread": thread, "turns": turns[-40:], "has_more": len(turns) > 40})
                turns = m.recall_turns(query, limit=15) if query else m.recent_turns(limit=40)
                return self._json({"turns": turns})
            if u.path == "/api/keys/test":
                models_only = parse_qs(u.query).get("scope") == ["models"]
                provider = parse_qs(u.query).get("provider", [""])[0]
                if provider:
                    if provider not in PROVIDER_NAMES or provider == "meta":
                        return self._json({"error": "Choose a model provider."}, 400)
                    if not self._require_token():
                        return
                    ok, report = test_keys(models_only=True, provider=provider)
                else:
                    ok, report = test_keys(models_only=True) if models_only else test_keys()
                # A failed provider check is a completed report, not a transport error.
                return self._json({"ok": ok, "report": report})
            if u.path == "/api/privacy":
                if not self._require_token("Reload the dashboard to view privacy facts."):
                    return None
                return self._json({"facts": m.facts_by_source()})
            if u.path == "/api/audit":
                if not self._require_token("Reload the dashboard to view the audit log."):
                    return None
                return self._json({"audit": m.recent_audit(limit=30)})
            if u.path == "/api/system":
                if not self._require_token("Reload the dashboard to view system status."):
                    return None
                from .workstation import system_status
                # The System overview only uses memory and disk.
                return self._json({"system": system_status(include_battery=False)})
            if u.path == "/api/insights":
                if not self._require_token("Reload the dashboard to view insights."):
                    return None
                from .perception import memory_graph, proactive_suggestions
                from .workstation import system_status
                try:
                    graph = memory_graph(m, limit=8)
                except Exception:
                    graph = {"entities": []}
                return self._json({"system": system_status(), "pending_approvals": len(m.pending_approvals()),
                                   "proactive": proactive_suggestions(m), "revenue_series": _revenue(),
                                   "entities": graph.get("entities", [])})
            if u.path == "/api/doctor":
                if not self._require_token("Reload the dashboard to run diagnostics."):
                    return None
                from .doctor import run_doctor

                data_dir = m.db_path.parent if str(m.db_path) != ":memory:" else None
                return self._json(run_doctor(brain, data_dir=data_dir))
            if u.path == "/api/recipes":
                if not self._require_token("Reload the dashboard to view recipes."):
                    return None
                from .recipes import list_recipes

                return self._json({"recipes": list_recipes()})
            if u.path == "/api/artifacts":
                if not self._require_token("Reload the dashboard to view artifacts."):
                    return None
                from .backup import list_artifacts

                data_dir = m.db_path.parent if str(m.db_path) != ":memory:" else None
                return self._json({"artifacts": list_artifacts(data_dir) if data_dir else []})
            if u.path == "/api/profiles":
                if not self._require_token("Reload the dashboard to view profiles."):
                    return None
                from .profiles import workspace_profiles

                return self._json(workspace_profiles(m))
            if u.path == "/api/update-check":
                if not self._require_token("Reload the dashboard to check updates."):
                    return None
                from .updater import check_for_update

                return self._json(check_for_update())
            if u.path == "/api/flows":
                if not self._require_token("Reload the dashboard to view flows."):
                    return None
                from .flows import list_flows

                return self._json(list_flows())
            if u.path == "/api/phone-pa":
                if not self._require_token("Reload the dashboard to view Phone PA."):
                    return None
                from .phone_pa import overview as phone_pa_overview

                return self._json(phone_pa_overview())
            if u.path == "/api/phone-pa/approval-activity":
                if not self._require_token("Reload the dashboard to view phone approvals."):
                    return None
                return self._json({"calls": m.list_phone_approval_calls()})
            if u.path == "/api/brand-profile":
                if not self._require_token("Reload the dashboard to view your brand profile."):
                    return None
                from .brand_profile import load_brand_profile

                return self._json({"ok": True, "profile": load_brand_profile()})
            if u.path == "/api/agents/state":
                if not self._require_token("Reload the dashboard to view your specialists."):
                    return None
                from .agents import agents_overview
                from .custom_agents import list_custom_agents

                return self._json({"ok": True, "agents": agents_overview() + list_custom_agents()})
            if u.path == "/api/custom-agents":
                if not self._require_token("Reload the dashboard to view custom agents."):
                    return None
                from .custom_agents import overview as custom_agents_overview

                return self._json(custom_agents_overview())
            if u.path == "/api/bots":
                if not self._require_token("Reload the dashboard to view deployed bots."):
                    return None
                from .agent_bots import bots_summary

                return self._json(bots_summary(data_dir=m.db_path.parent))
            if u.path == "/api/team-room":
                if not self._require_token("Reload the dashboard to open the War Room."):
                    return None
                from .team_room import get_overview

                return self._json(get_overview())
            if u.path == "/api/utilities/news":
                if not self._require_token("Reload the dashboard to fetch news."):
                    return None
                from .utilities import news_headlines

                topic = parse_qs(u.query).get("topic", ["world"])[0][:60]
                return self._json(news_headlines(topic, limit=6))
            if u.path == "/api/utilities/define":
                if not self._require_token("Reload the dashboard to look up terms."):
                    return None
                from .utilities import define_word

                word = parse_qs(u.query).get("word", [""])[0][:60]
                return self._json(define_word(word))
            if u.path == "/api/autostart":
                from .autostart import status
                return self._json(status())
            if u.path == "/api/google-workspace":
                from .google_workspace import status

                if not self._studio_allowed():
                    return self._json({"error":"Open Connections on this computer."},403)
                if not self._require_token():
                    return None
                return self._json(status())
            if u.path == "/api/voice/cloud":
                from .cloud_speech import status

                if not self._studio_allowed():
                    return self._json({"error": "Open Voice Studio on this computer."}, 403)
                if not self._require_token():
                    return None
                return self._json(status())
            if u.path == "/api/voice":
                from .voice import (
                    available_engines,
                    current_kokoro_speed,
                    current_kokoro_voice,
                    kokoro_voice_override,
                    current_profile,
                    kokoro_preferred,
                    kokoro_ready,
                    kokoro_voice_catalog,
                    load_profiles,
                    private_voice_enabled,
                    voice_is_local,
                )
                profiles = load_profiles()
                return self._json({
                    "profiles": list(profiles),
                    "details": {key: {"label": value["label"], "description": value["description"]} for key, value in profiles.items()},
                    "current": current_profile(),
                    "kokoro_ready": kokoro_ready(),
                    "kokoro_preferred": kokoro_preferred(),
                    "kokoro_voice": current_kokoro_voice(),
                    "kokoro_override": kokoro_voice_override(),
                    "kokoro_speed": current_kokoro_speed(),
                    "kokoro_voices": kokoro_voice_catalog(),
                    "private_voice": private_voice_enabled(),
                    "voice_is_local": voice_is_local(),
                    "engines": ", ".join(f"{k}={'ready' if v else 'off'}" for k, v in available_engines().items()),
                })
            if u.path == "/api/agents":
                from .orchestrator import agent_status
                return self._json(agent_status(m))
            if u.path in ("/api/content/jobs", "/api/jobs"):
                from .media_jobs import merged_jobs as recent_jobs

                if not self._require_token("Reload the dashboard to view jobs."):
                    return None
                return self._json({"jobs": recent_jobs()})
            if u.path == "/api/tools":
                from .tools_catalog import catalog

                return self._json({"tools": catalog()})
            if u.path == "/api/phone-companion":
                if not self._require_token("Reload the dashboard to view phone pairing."):
                    return None
                status = companion_phone.status()
                status["connect"] = connect_gateway.status()
                from .connect.discovery import lan_addresses
                status["connect"]["addresses"] = lan_addresses()
                status["connect"]["first_launch"] = not intro_seen.exists() and not status["connect"]["devices"]
                status["connect"]["owner"] = connect_gateway.companion.owner
                return self._json(status)
            if u.path == "/api/groups":
                if not self._require_token("Reload the dashboard to view groups."):
                    return None
                return self._json({"groups": group_store.list_groups(
                    include_messages="history=1" in (u.query or ""))})
            if u.path == "/api/devices":
                from .service_setup import probe, statuses
                from .smarthome import list_entities, tuya_devices
                services = statuses()
                services["android"] = probe("android")
                entities = []
                if services["smart_home"]["configured"]:
                    try:
                        home = list_entities()
                        if home.get("ok"):
                            entities = home.get("entities", [])
                    except Exception:
                        pass
                ids = [str(device["id"]) for device in tuya_devices()]
                return self._json({"services": services, "entities": entities, "tuya_ids": ids,
                                   "smart_home": {"status": services["smart_home"], "entities": entities},
                                   "tuya": {"devices": [{"id": device} for device in ids]},
                                   "phone": {"devices": services["android"].get("devices", [])},
                                   **{key: services[key] for key in ("spotify", "discord", "broker")}})
            if u.path == "/api/services/setup":
                from .service_setup import FORMS, setup_fields

                if not self._studio_allowed():
                    return self._json({"error": "Open Connections on this PC."}, 403)
                if not self._require_token():
                    return
                service = parse_qs(u.query).get("service", [""])[0]
                if service not in FORMS:
                    return self._json({"error": "This service has no setup form."}, 400)
                return self._json({"fields": setup_fields(service)})
            if u.path == "/api/services/status":
                from .service_setup import statuses
                from .app_conversation import examples
                return self._json({key: dict(value, examples=examples(key)) for key, value in statuses().items()})
            if u.path == "/api/audio/devices":
                from .config import load_settings

                selected = load_settings().get("audio") or {}
                try:
                    import sounddevice as sd

                    devices = sd.query_devices()
                    inputs = [d["name"] for d in devices if d.get("max_input_channels", 0) > 0]
                    outputs = [d["name"] for d in devices if d.get("max_output_channels", 0) > 0]
                    return self._json({"ok": True, "inputs": ["Default"] + inputs,
                                       "outputs": ["Default"] + outputs, "selected": selected})
                except Exception as e:  # noqa: BLE001
                    return self._json({"ok": False, "inputs": [], "outputs": [], "detail": str(e)[:200]})
            if u.path == "/api/circuit":
                from .circuit import advise

                return self._json(advise(parse_qs(u.query).get("q", [""])[0]))
            if u.path == "/api/autonomy":
                from .config import get_autonomy
                return self._json({"autonomy": get_autonomy()})
            if u.path == "/api/wake/status":
                from .ears import streaming_status, wake_service_status
                return self._json({**wake_service_status(), "streaming": streaming_status()})
            if u.path == "/api/companion":
                from .companion import status

                return self._json(status())
            if u.path == "/api/models":
                from .config import load_settings
                from .providers.opencode_service import list_models

                cfg = load_settings()
                models = list_models()
                live_models = bool(models)
                current = str(cfg.get("default_model") or "")
                if current and "/" not in current and f"opencode/{current}" in models:
                    current = f"opencode/{current}"
                if current and current not in models:
                    models.insert(0, current)
                return self._json({"ok": True, "current": current, "models": models,
                                   "source": "opencode-desktop" if live_models else "fallback",
                                   "fallback": list(cfg.get("free_models") or [])})
            if u.path == "/api/mic/level":
                from .ears import streaming_status
                return self._json(streaming_status())
            if u.path == "/api/mic/status":
                from .ears import _asr_engine, _input_device, audio_capabilities, hotkey_status, mic_enabled
                engine = _asr_engine()
                return self._json({"backend_listen": engine != "none", "engine": engine,
                                   "mic_enabled": mic_enabled(), "input_device": _input_device(),
                                   "capabilities": audio_capabilities(), "hotkey": hotkey_status()})
            if u.path == "/api/screen/status":
                from .screen import watch_status

                return self._json(watch_status())
            if u.path == "/api/events":
                qtoken = parse_qs(u.query).get("token", [""])[0]
                if qtoken != _token and self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Reload the dashboard to stream events."}, 401)
                self._stream_events(m, once=parse_qs(u.query).get("once", [""])[0] == "1")
                return None
            return self._json({"error": "Not found"}, 404)

        def _stream_events(self, m, once: bool = False):
            import time
            from .companion import status as companion_status
            from .ears import streaming_status
            from .media_jobs import merged_jobs as recent_jobs

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close" if once else "keep-alive")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if once:
                self.close_connection = True
            stop_ev = getattr(self.server, "_stop_event", None)
            from .providers.router import route_revision
            last_payload = ""
            last_ping = time.monotonic()
            while not (stop_ev and stop_ev.is_set()):
                try:
                    mic = streaming_status()
                    comp = companion_status()
                    jobs = recent_jobs()
                    status = {
                        "facts": m.fact_count(),
                        "knowledge": m.knowledge_count(),
                        "pending_approvals": len(m.pending_approvals()),
                        "watchers": m.list_watchers(),
                    }
                    from .turn_lifecycle import snapshot
                    payload = json.dumps({"turns": snapshot(brain), "routing_revision": route_revision(), "mic": mic, "companion": comp, "jobs": jobs, "status": status})
                    if payload != last_payload:
                        self.wfile.write(f"event: state\ndata: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        last_payload = payload
                        last_ping = time.monotonic()
                    elif time.monotonic() - last_ping >= 10:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        last_ping = time.monotonic()
                except (BrokenPipeError, ConnectionError, OSError):
                    break
                except Exception:
                    break
                if once:
                    break
                if stop_ev:
                    if stop_ev.wait(0.35):
                        break
                else:
                    time.sleep(0.35)

        def do_POST(self):
            try:
                target = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                if target.path == CALLBACK_PATH:
                    if not 0 < length <= 16384:
                        return self._json({"error": "Invalid callback size."}, 400)
                    if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                        return self._json({"error": "Expected a Twilio form."}, 415)
                    code, reply = phone_approvals.receive(
                        target.query, self.rfile.read(length), self.headers.get("X-Twilio-Signature", ""))
                    if code != 200:
                        return self._json({"error": "Approval callback rejected."}, code)
                    from .phone_pa import build_twiml_gather

                    return self._send(build_twiml_gather(reply, "", end_call=True), ctype="text/xml; charset=utf-8")
                max_body = 2_810_000 if target.path == "/api/invoice-compare" else 1_048_576
                if length < 0 or length > max_body:
                    return self._json({"error": "Request body is too large."}, 413)
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    return self._json({"error": "Expected a JSON object."}, 400)
                if self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Missing or invalid dashboard token. Reload the page."}, 401)
                return self._post(target.path, body)
            except (ValueError, TypeError):
                return self._json({"error": "Invalid request. Check the supplied values."}, 400)
            except (BrokenPipeError, ConnectionError):
                pass
            except Exception:
                try:
                    return self._json({"error": "The action could not complete. Review the activity log before retrying."}, 500)
                except (BrokenPipeError, ConnectionError):
                    pass

        def _phone_setup(self, message):
            import re
            if re.fullmatch(r"(?:zeno[, ]+)?(?:pair|connect) my (?:android )?phone[.!?]?", message.strip(), re.I):
                return True
            return (re.match(r"(?:zeno[, ]+)?(?:call|alert|notify) me (?:when|once)\b", message.strip(), re.I)
                    and connect_gateway.companion.owner not in connect_gateway.status()["online"])

        def _show_connect(self, message):
            return self._json({"text": "" if private_input(message) else message, "open_connect": True,
                               "reply": "Let's connect your phone first. Pair it or reconnect it, then check owner access. No alert or call has been scheduled."})

        def _post(self, path, body):
            m = brain.memory
            if path == "/api/extensions":
                if not self._studio_allowed() or self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error":"Open Extensions on this computer."}, 403)
                from .extensions import operate
                try:
                    return self._json(operate(brain,body))
                except ValueError as error:
                    if type(error) is ValueError:
                        return self._json({"error":str(error)},400)
                except Exception:
                    pass
                return self._json({"error":"The extension didn't respond. Check setup and retry."},503)
            if path == "/api/assistant-identity":
                if not self._studio_allowed() or self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Open Settings on this PC."}, 403)
                try:
                    return self._json(m.save_assistant_identity(body))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/owner":
                from .daily_context import clear_weather, refresh_weather, save_owner
                try:
                    action = body.get("action")
                    if action == "profile":
                        return self._json({"owner": save_owner(m, body)})
                    if action == "weather":
                        return self._json({"weather": refresh_weather(m, body.get("city"))})
                    if action == "clear-weather":
                        clear_weather(m)
                        return self._json({"weather": {}})
                    raise ValueError("Choose an owner profile action.")
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                except OSError:
                    return self._json({"error": "The profile or weather service is unavailable."}, 503)
            if path == "/api/pulse/dismiss":
                from .initiative import dismiss_pulse
                try:
                    dismiss_pulse(m, body.get("id"))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                return self._json({"ok": True})
            if path == "/api/memory/fact":
                from .private_text import mask_secrets

                fact_id, action = body.get("id"), body.get("action")
                if type(fact_id) is not int or fact_id < 1 or action not in ("edit", "forget", "pin", "unpin"):
                    return self._json({"error": "Select a saved fact."}, 400)
                text = None
                if action == "edit":
                    value = body.get("text")
                    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
                        return self._json({"error": "Enter between 1 and 2000 characters."}, 400)
                    text = " ".join(value.split())
                    if mask_secrets(text) != text or private_input(text):
                        return self._json({"error": "Leave credentials out of saved memory."}, 400)
                try:
                    if action in ("pin", "unpin"):
                        ok = brain.memory.pin_fact(fact_id, action == "pin")
                    else:
                        ok = brain.memory.change_fact(fact_id, text)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                if not ok:
                    return self._json({"error": "This fact was already removed."}, 404)
                return self._json({"ok": True})
            if path == "/api/system-console/settings":
                if not self._studio_allowed():
                    return self._json({"error": "Open System in the local Zeno window."}, 403)
                from .config import set_interaction
                from .providers.ollama import preload_preferred

                try:
                    interaction = set_interaction(body)
                    if {"local_only","prefer_ollama","warm_fallback","gpu_for_chat"}.intersection(body):
                        preload_preferred()
                    return self._json({"interaction": interaction})
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/zeno-mode":
                if not self._studio_allowed():
                    return self._json({"error": "Open System in the local Zeno window."}, 403)
                from .config import interaction_settings, select_zeno_mode

                try:
                    chosen = select_zeno_mode(str(body.get("mode") or "").strip().lower())
                    from .providers.ollama import preload_preferred
                    preload_preferred()
                    return self._json({"ok": True, "zeno_mode": chosen or "", "interaction": interaction_settings()})
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/gpu/pair":
                if not self._studio_allowed():
                    return self._json({"error": "Open Connections in the local Zeno window."}, 403)
                from .gpu_pairing import redeem

                try:
                    paired = redeem(str(body.get("code") or ""))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                # redeem already verified /health and the served model.
                return self._json({**paired, "health": {k: paired.get(k) for k in ("ok","mode","vision","model")}})
            if path == "/api/studio/space-cleaner/delete":
                if not self._studio_allowed():
                    return self._json({"error": "Open Space Cleaner in the local Zeno dashboard."}, 403)
                from pathlib import Path as _Path

                from .space_cleaner import default_roots
                from .workstation import undoable_delete

                paths = body.get("paths") if isinstance(body.get("paths"), list) else []
                sizes = body.get("sizes") if isinstance(body.get("sizes"), dict) else {}
                roots = [r.resolve() for r in default_roots()]
                results = []
                for raw in paths[:50]:
                    target = _Path(str(raw)).expanduser()
                    try:
                        resolved = target.resolve()
                    except OSError:
                        results.append({"path": str(raw), "ok": False, "detail": "bad path"})
                        continue
                    if not any(resolved == root or root in resolved.parents for root in roots):
                        results.append({"path": str(raw), "ok": False,
                                        "detail": "outside the scanned folders"})
                        continue
                    if not resolved.is_file():
                        results.append({"path": str(raw), "ok": False,
                                        "detail": "missing or changed since scan"})
                        continue
                    expected = sizes.get(str(raw), sizes.get(str(resolved)))
                    try:
                        actual = resolved.stat().st_size
                    except OSError:
                        results.append({"path": str(raw), "ok": False, "detail": "unreadable"})
                        continue
                    if expected is not None and int(expected) != actual:
                        results.append({"path": str(raw), "ok": False,
                                        "detail": "changed since scan; skipped"})
                        continue
                    res = undoable_delete(str(resolved))
                    results.append({"path": str(raw), "ok": bool(res.get("ok")),
                                    "detail": res.get("detail", "")})
                deleted = sum(1 for r in results if r["ok"])
                return self._json({"results": results, "deleted": deleted})
            if path in ("/api/studio/flowstate/save", "/api/studio/flowstate/open", "/api/studio/flowstate/delete"):
                if not self._studio_allowed():
                    return self._json({"error": "Open FlowState in the local Zeno dashboard."}, 403)
                from .flowstate import capture_snapshot, launch_snapshot, store_for
                from .studio import label

                try:
                    name = label(body.get("name"))
                    store = store_for(brain.memory)
                    if path.endswith("/save"):
                        state = capture_snapshot(brain.memory)
                        previous = store.get(name) if body.get("overwrite") is True else None
                        if previous is not None:
                            state["active_thread_id"] = previous["active_thread_id"]
                        state.update({kind: body.get(kind, []) for kind in ("folders", "apps", "tabs")})
                        state["restore_thread"] = body.get("restore_thread", True) is True
                        state["tab_window"] = body.get("tab_window") is True
                        return self._json({"snapshot": store.save(name, state, overwrite=body.get("overwrite") is True)})
                    if path.endswith("/delete"):
                        return self._json({"deleted": store.delete(name)})
                    snapshot = store.get(name)
                    if snapshot is None:
                        return self._json({"error": "That project no longer exists."}, 404)
                    return self._json(launch_snapshot(snapshot, brain.memory))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path.startswith("/api/studio/"):
                if not self._studio_allowed():
                    return self._json({"error": "Open Workspace from the local Zeno dashboard."}, 403)
                from .studio import operate

                try:
                    return self._json(operate(brain.memory, path.removeprefix("/api/studio/"), body))
                except (ValueError, OSError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/ingest/auto":
                from .ingest_router import auto_ingest

                res = auto_ingest(
                    str(body.get("text") or ""),
                    filename=str(body.get("filename") or ""),
                    subject=str(body.get("subject") or "General"),
                    second_brain=brain.second_brain,
                    suite=brain.suite,
                )
                return self._json(res, 200 if res.get("ok") else 400)
            if path == "/api/council":
                from .council import run_council
                from .modes import get_mode

                res = run_council(
                    str(body.get("topic") or ""),
                    second_brain=brain.second_brain,
                    preferred_domains=get_mode().domains,
                )
                return self._json(res, 200 if res.get("ok") else 503)
            if path == "/api/decisions":
                try:
                    did = brain.suite.decision_add(
                        str(body.get("title") or ""),
                        str(body.get("rationale") or ""),
                        str(body.get("expected_outcome") or ""),
                        str(body.get("review_date") or ""),
                        str(body.get("domain") or "business"),
                    )
                    return self._json({"ok": True, "id": did}, 201)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/decisions/review":
                try:
                    updated = brain.suite.decision_review(
                        int(body.get("id") or 0),
                        str(body.get("actual_outcome") or ""),
                        second_brain=brain.second_brain,
                    )
                    return self._json({"ok": bool(updated), "decision": updated}, 200 if updated else 404)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/print/export":
                from .printable import export_printable_html

                title = str(body.get("title") or "Zeno Document").strip()
                content = str(body.get("body") or "").strip()
                subtitle = str(body.get("subtitle") or "").strip()
                if not content:
                    return self._json({"error": "Provide text to export."}, 400)
                if str(brain.memory.db_path) == ":memory:":
                    return self._json({"ok": True, "name": "preview.html"})
                res = export_printable_html(title, content, subtitle=subtitle, out_dir=brain.memory.db_path.parent / "reports")
                return self._json(res, 201)
            if path == "/api/mode":
                from .modes import list_modes_payload, set_active_mode

                try:
                    mode = set_active_mode(str(body.get("mode") or "default"))
                    if mode.id in ("school", "student"):
                        brain.second_brain.seed_pack(mode.id)
                    return self._json({"ok": True, "active": mode.id, "modes": list_modes_payload()})
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/second-brain/seed":
                pack = str(body.get("pack") or "default").strip().lower()
                added = brain.second_brain.seed_pack(pack)
                return self._json({"ok": True, "added": added, "stats": brain.second_brain.stats()})
            if path == "/api/recipes/run":
                from .recipes import run_recipe

                res = run_recipe(str(body.get("id") or ""), brain)
                return self._json(res, 200 if res.get("ok") else 400)
            if path == "/api/profiles/create":
                from .profiles import create_profile, workspace_profiles
                try:
                    res = create_profile(
                        str(body.get("slug") or ""),
                        str(body.get("label") or ""),
                        str(body.get("mode") or "default"),
                        data_dir=m.profile_root,
                    )
                    return self._json({**res, "profiles": workspace_profiles(m)}, 201)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/profiles/use":
                from .profiles import set_active_profile, workspace_profiles
                try:
                    res = set_active_profile(str(body.get("slug") or ""), data_dir=m.profile_root)
                    return self._json({**res, "profiles": workspace_profiles(m)}, 200 if res.get("ok") else 404)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/threads/model":
                tid = body.get("thread_id")
                model_spec = str(body.get("model") or "").strip()[:120]
                if type(tid) is not int or tid < 1:
                    return self._json({"error": "Select a saved conversation thread."}, 400)
                updated = brain.memory.set_thread_model(tid, model_spec)
                if not updated:
                    return self._json({"error": "Conversation not found."}, 404)
                return self._json({"ok": True, "thread": updated})
            if path == "/api/export/obsidian":
                if str(brain.memory.db_path) == ":memory:":
                    return self._json({"ok": False, "error": "Requires file-backed database."}, 400)
                out_dir = brain.memory.db_path.parent / "reports" / "obsidian-vault"
                return self._json(brain.second_brain.export_obsidian_vault(out_dir))
            if path == "/api/export/jsonl":
                from .utilities import export_training_jsonl

                if str(brain.memory.db_path) == ":memory:":
                    return self._json({"ok": False, "error": "Requires file-backed database."}, 400)
                fmt = str(body.get("format") or "alpaca").strip().lower()
                if fmt not in ("alpaca", "sharegpt"):
                    fmt = "alpaca"
                turns: list[dict] = []
                for item in brain.memory.recent_turns(limit=200):
                    turns.append({"role": "user", "content": item.get("text", "")})
                    turns.append({"role": "assistant", "content": item.get("reply", "")})
                res = export_training_jsonl(turns, fmt=fmt, out_dir=brain.memory.db_path.parent / "reports")
                return self._json(res, 201)
            if path == "/api/utilities/uptime":
                from .utilities import check_site_uptime

                res = check_site_uptime(str(body.get("url") or ""))
                return self._json(res, 200 if res.get("ok") else 400)
            if path == "/api/utilities/audio-brief":
                from .modes import active_mode_id
                from .utilities import export_audio_brief

                if str(brain.memory.db_path) == ":memory:":
                    return self._json({"ok": False, "error": "Requires file-backed database."}, 400)
                raw_text = str(body.get("text") or "").strip() or brain.suite.briefing_text(active_mode_id(), second_brain=brain.second_brain)
                res = export_audio_brief(raw_text, title=str(body.get("title") or "zeno-audio-brief"), out_dir=brain.memory.db_path.parent / "reports")
                return self._json(res, 201 if res.get("ok") else 400)
            if path == "/api/suite/deal":
                try:
                    did = brain.suite.deal_add(
                        str(body.get("name") or ""),
                        str(body.get("company") or ""),
                        float(body.get("value") or 0),
                        str(body.get("due_date") or ""),
                        str(body.get("next_action") or ""),
                        str(body.get("stage") or "lead"),
                    )
                    return self._json({"ok": True, "id": did}, 201)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/calculate":
                from .commerce2 import ad_plan
                from .ecommerce import profit
                from .suites import position_size

                try:
                    kind = body.get("kind")
                    if kind == "position":
                        target = body.get("target")
                        result = position_size(float(body["account"]), float(body["risk_pct"]),
                                               float(body["entry"]), float(body["stop"]),
                                               float(target) if target is not None else None)
                    elif kind == "profit":
                        result = profit(float(body["cost"]), float(body["price"]), float(body.get("fees", 0)),
                                        float(body.get("shipping", 0)))
                    elif kind == "ads":
                        result = ad_plan(float(body["budget"]), float(body["cpc"]), float(body.get("ctr_pct", 1)))
                    else:
                        return self._json({"error": "Choose a calculator."}, 400)
                except (KeyError, TypeError, OverflowError):
                    return self._json({"error": "Enter a number for each required field."}, 400)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                return self._json(result, 400 if result.get("ok") is False else 200)
            if path == "/api/suite/deal/stage":
                try:
                    ok = brain.suite.deal_update_stage(int(body.get("id") or 0), str(body.get("stage") or ""))
                    return self._json({"ok": ok}, 200 if ok else 404)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/journal":
                try:
                    tid = brain.suite.journal_log(
                        str(body.get("symbol") or ""),
                        str(body.get("side") or "long"),
                        float(body.get("entry") or 0),
                        float(body.get("stop") or 0),
                        float(body.get("qty") or 0),
                        target=float(body["target"]) if body.get("target") not in (None, "") else None,
                        strategy=str(body.get("strategy") or ""),
                    )
                    return self._json({"ok": True, "id": tid}, 201)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/journal/close":
                try:
                    closed = brain.suite.journal_close(int(body.get("id") or 0), float(body.get("exit_price") or 0))
                    return self._json({"ok": bool(closed), "trade": closed}, 200 if closed else 404)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/notice":
                from .suites import draft_circular, draft_lesson_plan

                kind = str(body.get("kind") or "circular").strip().lower()
                title = str(body.get("title") or "").strip()
                audience = str(body.get("audience") or "All").strip()
                raw_body = str(body.get("body") or "").strip()
                if kind not in ("circular", "lesson") or not (1 <= len(title) <= 180 and 1 <= len(raw_body) <= 4000):
                    return self._json({"error": "Choose a draft type and enter a title and content."}, 400)
                if kind == "lesson":
                    duration = body.get("duration", 45)
                    if type(duration) is not int or not 15 <= duration <= 180 or len(raw_body) > 120:
                        return self._json({"error": "Enter a subject and a duration from 15 to 180 minutes."}, 400)
                    text = draft_lesson_plan(raw_body, title, audience, duration)
                else:
                    text = draft_circular(title, audience, raw_body)
                nid = brain.suite.notice_save(kind, title, audience, text)
                return self._json({"ok": True, "id": nid, "body": text}, 201)
            if path == "/api/suite/attendance":
                from .suites import attendance_summary

                records = body.get("records")
                if not isinstance(records, str) or not (1 <= len(records.strip()) <= 32000):
                    return self._json({"error": "Paste attendance rows with a name and P, A, or L."}, 400)
                result = attendance_summary(records)
                return self._json(result) if result["ok"] else self._json({"error": result["detail"]}, 400)
            if path == "/api/suite/notice/status":
                try:
                    ok = brain.suite.notice_set_status(int(body.get("id") or 0), str(body.get("status") or ""))
                    return self._json({"ok": ok}, 200 if ok else 404)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/card":
                try:
                    cid = brain.suite.card_add(
                        str(body.get("subject") or "General"),
                        str(body.get("question") or ""),
                        str(body.get("answer") or ""),
                    )
                    return self._json({"ok": True, "id": cid}, 201)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/card/review":
                try:
                    updated = brain.suite.card_review(int(body.get("id") or 0), bool(body.get("got_it")))
                    return self._json({"ok": bool(updated), "card": updated}, 200 if updated else 404)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/assignment":
                try:
                    eid = brain.suite.assignment_add(
                        str(body.get("subject") or "General"),
                        str(body.get("title") or ""),
                        str(body.get("due_date") or ""),
                        str(body.get("priority") or "normal"),
                    )
                    return self._json({"ok": True, "id": eid}, 201)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/assignment/done":
                try:
                    ok = brain.suite.assignment_done(int(body.get("id") or 0))
                    return self._json({"ok": ok}, 200 if ok else 404)
                except (TypeError, ValueError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/suite/command":
                raw = str(body.get("command") or "").strip()
                if not raw:
                    return self._json({"error": "Command is required."}, 400)
                allowed_prefixes = (
                    "autotrader",
                    "tradebook",
                    "books export",
                    "premarket",
                    "risk",
                    "followup",
                    "payment",
                    "reorder",
                    "quote check",
                    "open risk",
                    "parent notes",
                    "syllabus",
                    "substitute",
                    "receptionist",
                    "inspect site",
                    "invoice",
                    "launch squad",
                    "night prep",
                    "call",
                    "coding status",
                    "dev status",
                    "days cover",
                    "purchase order",
                    "po draft",
                    "triage",
                    "template fill",
                    "templates",
                    "queue post",
                    "content queue",
                    "clean preview",
                    "summarize",
                    "unit econ",
                    "discount impact",
                    "ccc",
                    "reorder qty",
                    "mer",
                    "abc",
                    "scorecard",
                    "repurpose",
                    "seed playbooks",
                    "today summary",
                    "alerts check",
                    "doctor",
                )
                low = raw.lower()
                if not any(low == p or low.startswith(p + " ") for p in allowed_prefixes):
                    return self._json({"error": "Command is not allowed from Team & Services toolkit."}, 403)
                from .agents import AGENT_BY_ID, agent_for_command, check_escalation, is_agent_enabled

                esc, esc_reason = check_escalation(raw)
                if esc:
                    return self._json({"ok": True, "escalated": True, "output": f"Escalated to you: {esc_reason}"})
                owner = agent_for_command(raw)
                if owner and not is_agent_enabled(owner):
                    label = AGENT_BY_ID[owner].name if owner in AGENT_BY_ID else owner
                    return self._json(
                        {"error": f"Agent '{label}' is paused. Enable it in Team & Services."},
                        409,
                    )
                try:
                    result = brain.handle(raw)
                    if hasattr(result, "message"):
                        return self._json(
                            {
                                "ok": True,
                                "output": str(result.message),
                                "status": str(getattr(result, "status", "")),
                                "approval_id": getattr(result, "approval_id", None),
                            }
                        )
                    return self._json({"ok": True, "output": str(result)})
                except (TypeError, ValueError, RuntimeError) as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/flows":
                from .flows import add_starter_template, delete_flow, flow_requires_approval, get_flow, run_flow, save_flow

                action = str(body.get("action") or "save").strip().lower()
                try:
                    if action == "delete":
                        return self._json(delete_flow(str(body.get("id") or "")))
                    if action == "add_template":
                        return self._json(add_starter_template(str(body.get("template_id") or "")))
                    if action == "run":
                        fid = str(body.get("id") or "").strip()
                        flow_input = str(body.get("input") or "").strip()
                        flow = get_flow(fid)
                        if flow is None:
                            return self._json({"error": f"Flow '{fid}' not found."}, 404)
                        if flow_requires_approval(flow):
                            _, aid = brain.memory.request_action(
                                "flow_run",
                                f"run flow '{flow['name']}' (external HTTP/email steps)",
                                json.dumps({"flow_id": flow["id"], "input": flow_input}),
                            )
                            return self._json({"ok": False, "status": "waiting_approval", "approval_id": aid,
                                               "output": f"Approval #{aid} queued to run '{flow['name']}'."})
                        res = run_flow(fid, user_input=flow_input, command_fn=brain.handle)
                        return self._json({**res, "output": res["text"]})
                    raw_flow = body.get("flow") if isinstance(body.get("flow"), dict) else body
                    return self._json(save_flow(raw_flow), 201)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/phone-pa":
                from .phone_pa import (
                    delete_call as pa_delete_call,
                    end_call_session as pa_end_call,
                    handle_call_turn as pa_turn,
                    overview as pa_overview,
                    save_settings as pa_save_settings,
                )

                action = str(body.get("action") or "overview").strip().lower()
                try:
                    if action == "call_approval":
                        if not self._studio_allowed():
                            return self._json({"error": "Open the Inbox on this PC."}, 403)
                        approval_id = body.get("approval_id")
                        if type(approval_id) is not int or not 0 < approval_id < 2**63:
                            return self._json({"error": "Choose a pending approval."}, 400)
                        if (m.get_approval(approval_id) or {}).get("kind") in ("tool_draft","tool_install","tool_forget","skill_run"):
                            return self._json({"error":"Review personal tools on this computer."},409)
                        if (m.get_approval(approval_id) or {}).get("kind") == "invoice_sheet":
                            return self._json({"error": "Review the spreadsheet change on this PC."}, 409)
                        if (m.get_approval(approval_id) or {}).get("kind") == "navigation_task":
                            return self._json({"error": "Review navigation steps on the PC."}, 409)
                        result = phone_approvals.start(approval_id)
                        if not result["ok"]:
                            return self._json({"error": result["detail"]}, 409)
                        return self._json(result)
                    if action == "save_settings":
                        pa_save_settings(body)
                        return self._json(pa_overview())
                    if action == "simulate_turn":
                        res = pa_turn(
                            str(body.get("call_sid") or "sim-local"),
                            str(body.get("text") or ""),
                            caller=str(body.get("caller") or "Test caller"),
                            channel="sim",
                        )
                        return self._json(res)
                    if action == "end_call":
                        res = pa_end_call(str(body.get("call_sid") or "sim-local"))
                        return self._json(res)
                    if action == "delete_call":
                        return self._json(pa_delete_call(str(body.get("call_sid") or "")))
                    if action == "call_owner":
                        from .phone_pa import call_owner_for_approval

                        res = call_owner_for_approval(
                            body.get("approval_id") or "test",
                            str(body.get("summary") or "Urgent permission request"),
                            owner_phone=str(body.get("owner_phone") or ""),
                        )
                        return self._json(res)
                    return self._json(pa_overview())
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/voice-pa/turn":
                from .phone_pa import handle_call_turn as pa_turn, verify_bridge_token

                if not verify_bridge_token(self.headers.get("Authorization", "")):
                    return self._json({"error": "Unauthorized voice bridge token."}, 401)
                res = pa_turn(
                    str(body.get("call_sid") or body.get("callId") or "bridge-call"),
                    str(body.get("text") or body.get("transcript") or ""),
                    caller=str(body.get("caller") or body.get("from") or "Caller"),
                    channel="voice_bridge",
                )
                return self._json(res)
            if path == "/api/voice-pa/call-ended":
                from .phone_pa import end_call_session as pa_end_call, verify_bridge_token

                if not verify_bridge_token(self.headers.get("Authorization", "")):
                    return self._json({"error": "Unauthorized voice bridge token."}, 401)
                return self._json(pa_end_call(str(body.get("call_sid") or body.get("callId") or "")))
            if path == "/api/brand-profile":
                from .brand_profile import reset_brand_profile, save_brand_profile

                try:
                    if str(body.get("action") or "").lower() == "reset":
                        return self._json({"ok": True, "profile": reset_brand_profile()})
                    return self._json({"ok": True, "profile": save_brand_profile(body, source="ui")})
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/agents/state":
                from .agents import set_agent_enabled
                from .custom_agents import toggle_custom_agent

                try:
                    aid = str(body.get("id") or "")
                    en = bool(body.get("enabled"))
                    res = toggle_custom_agent(aid, en) if aid.startswith("custom-") else set_agent_enabled(aid, en)
                    return self._json({"ok": True, **res})
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/custom-agents":
                from .custom_agents import add_custom_agent, delete_custom_agent, overview as custom_agents_overview, restore_custom_agent, toggle_custom_agent

                action = str(body.get("action") or "add").strip().lower()
                try:
                    if action == "add":
                        ag = add_custom_agent(
                            str(body.get("name") or ""),
                            str(body.get("mission") or ""),
                            department=str(body.get("department") or "research"),
                            role=str(body.get("role") or ""),
                            color=str(body.get("color") or "#5cc8ff"),
                            cues=body.get("cues") if isinstance(body.get("cues"), list) else None,
                            lane=str(body.get("lane") or "auto"),
                            show_orb=bool(body.get("show_orb", True)),
                            tools=body.get("tools"), playbook_id=body.get("playbook_id"),
                            memory_domain=body.get("memory_domain"),
                        )
                        return self._json({"ok": True, "agent": ag, **custom_agents_overview()}, 201)
                    if action == "toggle":
                        ag = toggle_custom_agent(str(body.get("id") or ""), bool(body.get("enabled")))
                        return self._json({"ok": True, "agent": ag, **custom_agents_overview()})
                    if action == "delete":
                        rem = delete_custom_agent(str(body.get("id") or ""))
                        return self._json({"ok": True, "removed": rem, **custom_agents_overview()})
                    if action == "restore":
                        ag = restore_custom_agent(body.get("agent") or {})
                        return self._json({"ok": True, "agent": ag, **custom_agents_overview()})
                    return self._json({"error": f"Unknown custom-agent action '{action}'."}, 400)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/bots":
                from .agent_bots import bots_summary, delete_bot, deploy_bot, restore_bot, run_bot, toggle_bot

                directory = brain.memory.db_path.parent
                action = str(body.get("action") or "deploy").strip().lower()
                try:
                    if action == "deploy":
                        bot = deploy_bot(
                            str(body.get("agent_id") or ""),
                            str(body.get("name") or ""),
                            str(body.get("task_prompt") or body.get("task") or ""),
                            role=str(body.get("role") or "worker_bot"),
                            source=str(body.get("source") or "ui"), data_dir=directory,
                        )
                        return self._json({"ok": True, "bot": bot, "summary": bots_summary(data_dir=directory)}, 201)
                    if action == "run":
                        res = run_bot(
                            str(body.get("id") or ""),
                            extra_input=str(body.get("input") or ""),
                            second_brain=brain.second_brain, brain=brain, data_dir=directory,
                        )
                        return self._json({**res, "summary": bots_summary(data_dir=directory)})
                    if action == "toggle":
                        enabled_val = body.get("enabled")
                        bot = toggle_bot(str(body.get("id") or ""), None if enabled_val is None else bool(enabled_val), data_dir=directory)
                        return self._json({"ok": True, "bot": bot, "summary": bots_summary(data_dir=directory)})
                    if action == "delete":
                        removed = delete_bot(str(body.get("id") or ""), data_dir=directory)
                        return self._json({"ok": True, "removed": removed, "summary": bots_summary(data_dir=directory)})
                    if action == "restore":
                        bot = restore_bot(body.get("bot") or {}, data_dir=directory)
                        return self._json({"ok": True, "bot": bot, "summary": bots_summary(data_dir=directory)})
                    return self._json({"error": f"Unknown bot action '{action}'."}, 400)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/team-room":
                from .agent_bots import bots_summary, deploy_bot
                from .team_room import clear_thread, get_overview, mark_suggested_deployed, run_team_discussion, set_active_thread

                action = str(body.get("action") or "discuss").strip().lower()
                try:
                    if action in ("discuss", "reply"):
                        req_agents = body.get("agent_ids")
                        if not isinstance(req_agents, list):
                            req_agents = None
                        res = run_team_discussion(
                            str(body.get("text") or body.get("message") or ""),
                            thread_id=str(body.get("thread_id") or "") if action == "reply" else str(body.get("thread_id") or ""),
                            agent_ids=req_agents, brain=brain,
                        )
                        return self._json(res, 200 if res.get("ok") else 503)
                    if action == "select":
                        return self._json(set_active_thread(str(body.get("thread_id") or "")))
                    if action == "clear":
                        return self._json(clear_thread(str(body.get("thread_id") or "")))
                    if action == "deploy_suggested":
                        tid = str(body.get("thread_id") or "")
                        ov = get_overview()
                        thread = ov.get("active") if (ov.get("active") and ov["active"].get("id") == tid) else None
                        if thread is None:
                            return self._json({"error": "Open the meeting thread first."}, 404)
                        sugs = thread.get("suggested_bots") or []
                        idx = body.get("index")
                        targets = [int(idx)] if idx is not None else [i for i, s in enumerate(sugs) if not s.get("deployed")]
                        deployed = []
                        for i in targets:
                            if 0 <= i < len(sugs) and not sugs[i].get("deployed"):
                                s = sugs[i]
                                deployed.append(deploy_bot(s["agent_id"], s["name"], s["task_prompt"], source="war_room"))
                                mark_suggested_deployed(tid, i)
                        return self._json({"ok": True, "deployed": deployed, "overview": get_overview(), "bots": bots_summary()})
                    return self._json({"error": f"Unknown team-room action '{action}'."}, 400)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/backup/create":
                from .backup import create_backup

                if str(brain.memory.db_path) == ":memory:":
                    return self._json({"error": "Backup requires a file-backed workspace."}, 400)
                return self._json(create_backup(brain.memory.db_path.parent), 201)
            if path == "/api/report/export":
                from .backup import export_report_markdown

                sec = str(body.get("section") or "business").strip().lower()
                text = brain.suite.report_markdown(sec, second_brain=brain.second_brain)
                if str(brain.memory.db_path) == ":memory:":
                    return self._json({"ok": True, "markdown": text})
                res = export_report_markdown(f"Zeno {sec.title()} Report", text, out_dir=brain.memory.db_path.parent / "reports")
                return self._json({**res, "markdown": text}, 201)
            if path in ("/api/second-brain/entity", "/api/second-brain/semantic-chat"):
                if not self._studio_allowed():
                    return self._json({"error": "Open Second Brain on this computer."}, 403)
                sb = brain.second_brain
                if path.endswith("/semantic-chat"):
                    if type(body.get("enabled")) is not bool:
                        return self._json({"error": "Choose whether to use local search in replies."}, 400)
                    sb.set_semantic_chat(body["enabled"])
                    return self._json({"ok": True})
                note_id = body.get("note_id")
                if type(note_id) is not int or not 1 <= note_id < 2**63:
                    return self._json({"error": "Choose a valid evidence note."}, 400)
                try:
                    if body.get("action") == "remove":
                        aid = body.get("id")
                        if type(aid) is not int or not 1 <= aid < 2**63 or not sb.remove_assertion(note_id, aid):
                            raise ValueError("Relationship not found in this note.")
                    else:
                        sb.add_assertion(note_id, body.get("subject"), body.get("subject_kind"), body.get("relation"),
                                         body.get("object"), body.get("object_kind"))
                    return self._json({"ok": True})
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/second-brain/index":
                if not self._studio_allowed():
                    return self._json({"error": "Rebuild the local index on this computer."}, 403)
                from requests import RequestException

                try:
                    count = brain.second_brain.reindex_embeddings()
                except (RequestException, TypeError, ValueError):
                    return self._json({"error": "Start Ollama and install all-minilm to index notes. Keyword search is still available."}, 409)
                return self._json({"ok": True, "count": count, **brain.second_brain.embedding_status()})
            if path in ("/api/second-brain/edit", "/api/second-brain/unlink"):
                if not self._studio_allowed():
                    return self._json({"error": "Open Second Brain on this computer."}, 403)
                sb = brain.second_brain
                if path.endswith("/unlink"):
                    start, end, relation = body.get("from_id"), body.get("to_id"), body.get("relation")
                    if (any(type(value) is not int or not 1 <= value < 2**63 for value in (start, end))
                            or not isinstance(relation, str) or not 1 <= len(relation) <= 40):
                        return self._json({"error": "Choose a valid connection."}, 400)
                    ok = sb.unlink(start, end, relation)
                    return self._json({"ok": True}) if ok else self._json({"error": "Connection not found."}, 404)
                eid, version = body.get("id"), body.get("version")
                keys = ("title", "content", "tags", "domain", "kind", "status")
                if (type(eid) is not int or not 1 <= eid < 2**63 or type(version) not in (int, float)
                        or not all(isinstance(body.get(key), str) for key in keys)):
                    return self._json({"error": "Select a valid note and supply its fields."}, 400)
                try:
                    entry = sb.update(eid, version=version, **{key: body[key] for key in keys})
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                return self._json({"ok": True, "entry": entry}) if entry else self._json({"error": "Note not found."}, 404)
            if path == "/api/second-brain":
                from .private_text import mask_secrets

                if any(mask_secrets(str(body.get(key) or "")) != str(body.get(key) or "")
                       for key in ("title", "content", "tags")):
                    return self._json({"error": "Remove credentials or payment card details before saving."}, 400)
                try:
                    entry_id = brain.second_brain.save(
                        domain=str(body.get("domain") or "business"),
                        kind=str(body.get("kind") or "note"),
                        title=str(body.get("title") or ""),
                        content=str(body.get("content") or ""),
                        tags=str(body.get("tags") or ""),
                        source="dashboard", overwrite=False,
                    )
                    if not entry_id:
                        return self._json({"error": "This title already exists in that category. Open the note to edit it."}, 409)
                    return self._json({"ok": True, "id": entry_id, "entry": brain.second_brain.get(entry_id)}, 201)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/second-brain/link":
                try:
                    ok = brain.second_brain.link(
                        int(body.get("from_id") or 0),
                        int(body.get("to_id") or 0),
                        str(body.get("relation") or "related_to"),
                    )
                except (TypeError, ValueError):
                    return self._json({"error": "Invalid entry IDs."}, 400)
                return self._json({"ok": ok}, 200 if ok else 400)
            if path == "/api/second-brain/delete":
                try:
                    ok = brain.second_brain.delete(int(body.get("id") or 0))
                except (TypeError, ValueError):
                    return self._json({"error": "Invalid entry ID."}, 400)
                return self._json({"ok": ok}, 200 if ok else 404)
            if path == "/api/phone-companion/start":
                try:
                    return self._json(companion_phone.start(body.get("address"), reconnect=body.get("reconnect") is True))
                except ImportError:
                    return self._json({"error": "The QR dependency is missing. Install the project requirements and restart Zeno."}, 503)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/phone-companion/stop":
                companion_phone.stop()
                return self._json(companion_phone.status())
            if path == "/api/phone-companion/forget":
                try:
                    companion_phone.forget(str(body.get("id") or ""))
                except OSError:
                    return self._json({"error": "Zeno couldn’t remove the saved pairing."}, 503)
                return self._json(companion_phone.status())
            if path == "/api/connect/owner":
                try:
                    connect_gateway.companion.grant(str(body.get("id") or ""))
                    return self._json({"ok": True})
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 400)
            if path == "/api/connect/call":
                sent = connect_gateway.companion.ring()
                return self._json({"ok": True} if sent else {"error": "Connect the authorized phone first."}, 200 if sent else 409)
            if path == "/api/local-models/install":
                if not self._studio_allowed():
                    return self._json({"error": "Open Zeno on this PC."}, 403)
                from .providers.ollama import install_default
                try:
                    selected = install_default()
                    from .providers.ollama import preload_preferred
                    preload_preferred()
                    return self._json({"selected": selected})
                except (OSError, ValueError, AttributeError):
                    return self._json({"error": "Check that Ollama is running and has internet and disk space, then refresh."}, 503)
            if path == "/api/local-models":
                from .providers.ollama import chat_models
                from .config import save_ollama_chat_model
                try:
                    model = body.get("model")
                    if model not in chat_models():
                        return self._json({"error": "Choose an installed local chat model."}, 400)
                    save_ollama_chat_model(model)
                    from .providers.ollama import preload_preferred
                    preload_preferred()
                    return self._json({"selected": model})
                except (OSError, ValueError):
                    return self._json({"error": "Check Ollama and your config file, then retry."}, 503)
            if path == "/api/connect/intro":
                intro_seen.parent.mkdir(parents=True, exist_ok=True)
                intro_seen.touch()
                return self._json({"ok": True})
            if path == "/api/connect/download":
                try:
                    return self._json(apk_share.start(body.get("address")))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                except OSError:
                    return self._json({"error": "Cannot share on that adapter. Check Wi-Fi and try again."}, 400)
            if path == "/api/connect/download-stop":
                apk_share.stop()
                return self._json({"ok": True})
            if path == "/api/connect/start":
                try:
                    return self._json(connect_gateway.start(body.get("address"),
                        reconnect=body.get("reconnect") is True,
                        use_tls=body.get("tls") is not False))
                except ImportError:
                    return self._json({"error": "The QR dependency is missing. Install the project requirements and restart Zeno."}, 503)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/connect/stop":
                connect_gateway.companion.grant("")
                connect_gateway.stop()
                return self._json(connect_gateway.status())
            if path == "/api/connect/forget":
                try:
                    if body.get("id") == connect_gateway.companion.owner:
                        connect_gateway.companion.grant("")
                    connect_gateway.forget(str(body.get("id") or ""))
                except OSError:
                    return self._json({"error": "Zeno couldn’t remove the saved device."}, 503)
                return self._json(connect_gateway.status())
            if path == "/api/connect/tier":
                try:
                    connect_gateway.set_tier(str(body.get("id") or ""), str(body.get("tier") or ""))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                return self._json(connect_gateway.status())
            if path == "/api/connect/execute":
                # Dashboard-token gated (PC user present). Approval flag comes
                # from the user's own confirm action in this UI.
                try:
                    result = connect_gateway.execute(
                        str(body.get("device_id") or ""), str(body.get("action") or ""),
                        body.get("params") if isinstance(body.get("params"), dict) else {},
                        approval_granted=body.get("approval") is True)
                except PermissionError as error:
                    return self._json({"error": str(error)}, 403)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                except ConnectionError as error:
                    return self._json({"error": str(error)}, 409)
                except TimeoutError as error:
                    return self._json({"error": str(error)}, 504)
                return self._json(result)
            if path == "/api/connect/push":
                from .connect import protocol as _connect_protocol
                ok = connect_gateway.push(str(body.get("device_id") or ""),
                    _connect_protocol.build("chat_reply",
                                            {"text": str(body.get("text") or "")[:4000]}))
                return self._json({"ok": ok}, 200 if ok else 409)
            if path == "/api/connect/receptionist/start":
                if receptionist_state["running"]:
                    return self._json({"error": "A receptionist session is already running."}, 409)
                from .receptionist import BrowserMeetJoiner, LoopbackListener, Receptionist, make_gateway_alerter
                from .voice import speak as _speak
                client_name = str(body.get("client_name") or "Client").strip()
                meeting_url = str(body.get("meeting_url") or "").strip()

                def _session():
                    receptionist_state["running"] = True
                    try:
                        rec = Receptionist(
                            alerter=make_gateway_alerter(connect_gateway, brain.memory),
                            joiner=BrowserMeetJoiner() if meeting_url else None,
                            listener=LoopbackListener(), speaker=_speak,
                            memory=brain.memory)
                        receptionist_state["result"] = rec.run(client_name, meeting_url)
                    except Exception as error:  # noqa: BLE001
                        receptionist_state["result"] = {"ok": False, "detail": str(error)[:300]}
                    finally:
                        receptionist_state["running"] = False

                threading.Thread(target=_session, daemon=True, name="zeno-receptionist").start()
                return self._json({"ok": True,
                                   "detail": f"Receptionist is handling {client_name}."}, 202)
            if path == "/api/connect/receptionist/status":
                return self._json({"running": receptionist_state["running"],
                                   "result": receptionist_state["result"]})
            if path in ("/api/groups/create", "/api/groups/members/add",
                        "/api/groups/members/remove", "/api/groups/post",
                        "/api/groups/chat", "/api/groups/thread"):
                group_id = str(body.get("group_id") or "")
                try:
                    if path == "/api/groups/create":
                        return self._json(group_store.create(str(body.get("name") or "")), 201)
                    if path == "/api/groups/members/add":
                        group_store.add_member(group_id, str(body.get("kind") or ""),
                                               str(body.get("ref_id") or ""),
                                               str(body.get("role") or "member"),
                                               model=str(body.get("model") or ""),
                                               thread_id=body.get("thread_id") or 0)
                        return self._json(group_store.get(group_id))
                    if path == "/api/groups/members/remove":
                        group_store.remove_member(group_id, str(body.get("kind") or ""),
                                                  str(body.get("ref_id") or ""))
                        return self._json(group_store.get(group_id))
                    if path == "/api/groups/post":
                        return self._json(group_store.post_message(
                            group_id, str(body.get("sender_kind") or "human"),
                            str(body.get("sender_id") or "pc"),
                            str(body.get("text") or "")), 201)
                    if path == "/api/groups/chat":
                        return self._json(group_runtime.post_and_reply(
                            group_id, str(body.get("sender_kind") or "human"),
                            str(body.get("sender_id") or "pc"),
                            str(body.get("text") or "")), 201)
                    # /api/groups/thread — bind (or reuse) a Memory thread
                    memory = getattr(brain, "memory", None)
                    if memory is None:
                        return self._json({"error": "Memory unavailable in this session."}, 503)
                    group = group_store.get(group_id)
                    thread_id = int(group["thread_id"] or 0)
                    if not thread_id or memory.get_thread(thread_id) is None:
                        thread_id = int(memory.create_thread()["id"])
                        group_store.set_thread(group_id, thread_id)
                    return self._json({"group_id": group_id, "thread_id": thread_id})
                except KeyError:
                    return self._json({"error": "Group not found."}, 404)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                except OSError:
                    return self._json({"error": "Zeno could not save group changes."}, 503)

            if path == "/api/reminders/ack":
                from .workstation import due_reminders, mark_reminders_done

                items = [row for row in due_reminders() if row["id"] == body.get("id")]
                if items:
                    mark_reminders_done(items)
                return self._json({"acknowledged": bool(items)})
            if path == "/api/conversation/clear":
                if hasattr(brain, "app_conversation"):
                    brain.app_conversation.clear()
                if hasattr(brain, "mail_conversation"):
                    brain.mail_conversation.clear()
                return self._json({"deleted": brain.memory.clear_turns()})
            if path == "/api/threads/active":
                thread_id = body.get("id")
                if type(thread_id) is not int or not 0 <= thread_id < 2**63:
                    return self._json({"error": "Invalid conversation."}, 400)
                if not brain.memory.set_active_conversation(thread_id):
                    return self._json({"error": "This conversation was deleted."}, 404)
                return self._json({"id": thread_id})
            if path == "/api/threads/new":
                return self._json({"thread": brain.memory.create_thread()}, 201)
            if path in ("/api/threads/update", "/api/threads/delete"):
                thread_id = body.get("id")
                if type(thread_id) is not int or not 0 < thread_id < 2**63:
                    return self._json({"error": "Choose a named conversation."}, 400)
                if path.endswith("/delete"):
                    if not brain.memory.delete_thread(thread_id):
                        return self._json({"error": "This conversation was deleted."}, 404)
                    if hasattr(brain, "mail_conversation"):
                        brain.mail_conversation.clear(thread_id)
                    if hasattr(brain, "app_conversation"):
                        brain.app_conversation.clear(thread_id)
                    return self._json({"deleted": True})
                title, pinned = body.get("title"), body.get("pinned")
                if title is not None:
                    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
                        return self._json({"error": "Use a title between 1 and 80 characters."}, 400)
                    title = " ".join(title.split())
                    if private_input(title):
                        return self._json({"error": "Keep credentials in Connections."}, 400)
                if pinned is not None and type(pinned) is not bool:
                    return self._json({"error": "Use a valid pin setting."}, 400)
                thread = brain.memory.update_thread(thread_id, title=title, pinned=pinned)
                if thread is None:
                    return self._json({"error": "This conversation was deleted."}, 404)
                return self._json({"thread": thread})
            if path == "/api/keys":
                provider = str(body.get("provider") or "")
                key = str(body.get("key") or "")
                slot = body.get("slot") or provider
                if slot in ("gpu_primary", "gpu_worker"):
                    from .config import save_gpu_endpoint
                    try:
                        save_gpu_endpoint(slot, str(body["base_url"]), str(body.get("model") or ""), key)
                    except (KeyError,ValueError) as error:
                        return self._json({"error":str(error)},400)
                    return self._json({"ok":True, "status":key_status()})
                is_custom = provider.lower().strip() == "custom"
                custom = None
                if is_custom and ("base_url" in body or "model" in body):
                    try:
                        custom = set_custom_endpoint(str(body.get("base_url") or ""),
                                                     str(body.get("model") or ""))
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if is_custom and not key.strip():
                    pass  # editing URL/model only: keep the saved key
                else:
                    try:
                        set_key(provider, key)
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if custom is None:
                    ep = custom_endpoint()
                    custom = {"base_url": ep["base_url"], "model": ep["model"]}
                return self._json({"status": key_status(), "custom": custom})
            if path == "/api/chat":
                text = str(body.get("text") or "").strip()
                if not text:
                    return self._json({"error": "Say or type something first."}, 400)
                thread_id = body.get("thread_id", 0)
                if type(thread_id) is not int or not 0 <= thread_id < 2**63:
                    return self._json({"error": "Invalid conversation."}, 400)
                if brain.memory.get_thread(thread_id) is None:
                    return self._json({"error": "This conversation was deleted."}, 404)
                try:
                    attachments = text_attachments(body.get("attachments", []))
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                request_id = body.get("request_id", "")
                if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f-]{0,64}", request_id):
                    return self._json({"error": "Invalid request ID."}, 400)
                if request_id and not brain.memory.claim_chat_request(request_id):
                    from .mail_conversation import MailConversation
                    reader = getattr(brain, "mail_conversation", None)
                    if (attachments or not isinstance(reader, MailConversation)
                            or not reader.claim_invoice_retry(thread_id, request_id, text)):
                        return self._json({"error": "This request was already received. Check the conversation or activity before trying again."}, 409)
                if not attachments and self._phone_setup(text):
                    return self._show_connect(text)
                turn = run_turn(brain, text, "text", thread_id=thread_id, attachments=attachments,
                                early_voice=True, request_id=request_id)
                if not turn.get("spoken_early"):
                    self._speak_turn(text, turn.get("spoken_reply") or turn["reply"], turn.get("delivery", "natural"))
                return self._json(turn)
            if path == "/api/speaker":
                if not self._studio_allowed() or self.headers.get("X-Zeno-Token") != _token:
                    return self._json({"error": "Use Voice studio on this PC."}, 403)
                from . import speaker, ears
                from .config import interaction_settings
                action = body.get("action")
                try:
                    result = speaker.status() if action == "status" else speaker.manage(action)
                    return self._json({**result, "engine": ears._asr_engine(),
                                       "interruptions": interaction_settings()["interruptions"]})
                except ValueError as exc:
                    return self._json({"error": str(exc)[:120]}, 400)
                except Exception:
                    return self._json({"error": "Check the model download, audio device and disk access."}, 400)
            if path == "/api/speech/stop":
                from .voice import stop_playback
                stop_playback()
                return self._json({"ok": True})
            if path == "/api/mic/set":
                from .ears import set_mic_enabled
                if type(body.get("enabled")) is not bool:
                    return self._json({"error": "Enabled must be true or false."}, 400)
                return self._json(set_mic_enabled(body["enabled"], brain))
            if path == "/api/listen":
                # System-microphone push-to-talk (Windows SAPI, or Vosk when a
                # model is installed). Heard speech runs through the Brain only
                # when the operator explicitly asks to execute it.
                from .ears import capture_is_current, listen_for_turn
                execute = body.get("execute", True)
                if not isinstance(execute, bool):
                    return self._json({"error": "Execute must be true or false."}, 400)
                thread_id = body.get("thread_id", 0)
                if type(thread_id) is not int or not 0 <= thread_id < 2**63:
                    return self._json({"error": "Invalid conversation."}, 400)
                if execute and brain.memory.get_thread(thread_id) is None:
                    return self._json({"error": "This conversation was deleted."}, 404)
                timeout_s = max(3, min(20, int(body.get("timeout_s") or 10)))
                from .cloud_speech import selected_provider

                if execute and self._studio_allowed() and selected_provider("stt"):
                    result = listen_for_turn(timeout_s=timeout_s, cloud=True)
                else:
                    result = listen_for_turn(timeout_s=timeout_s)
                if not result.get("ok") or not (result.get("text") or "").strip():
                    return self._json({"error": result.get("detail") or "No speech recognized. Check the microphone and try again.",
                                       "engine": result.get("engine", "none")}, 503)
                if not capture_is_current(result["epoch"]):
                    return self._json({"error": "Microphone capture cancelled."}, 409)
                heard = result["text"]
                turn = {"text": "" if private_input(heard) else heard, "reply": None}
                if execute:
                    if self._phone_setup(heard):
                        return self._show_connect(heard)
                    turn = run_turn(brain, heard, "voice", thread_id=thread_id, early_voice=True)
                    if not turn.get("spoken_early"):
                        self._speak_turn(heard, turn.get("spoken_reply") or turn["reply"], turn.get("delivery", "natural"))
                return self._json({"ok": True, **turn, "engine": result.get("engine", "")})
            if path == "/api/audio/settings":
                from .config import set_audio_devices

                audio = set_audio_devices(str(body.get("input_device") or ""),
                                          str(body.get("output_device") or ""))
                return self._json({"ok": True, "audio": audio})
            if path == "/api/app-watch":
                if not self._studio_allowed():
                    return self._json({"error": "Use Inbox on this computer."}, 403)
                from .app_watch import update, WatchError
                try:
                    if body.get("action") in ("freeze","resume"):
                        from .app_watch import status as watch_status
                        brain.memory.pause_automation(body["action"]=="freeze")
                        return self._json(watch_status(brain.memory))
                    if body.get("action") == "assign":
                        from .agent_assignments import propose
                        if not all(isinstance(body.get(k), str) for k in ("role", "operation")) or type(body.get("revision")) is not int:
                            raise WatchError("Select a current specialist action in Inbox.")
                        receipt = propose(brain.memory,body["role"],body["operation"],revision=body["revision"])
                        return self._json({"id":receipt.approval_id,"status":receipt.status,"detail":str(receipt)})
                    if body.get("action") == "close_task":
                        aid = body.get("id")
                        if type(aid) is not int or not brain.memory.close_assignment(aid):
                            raise WatchError("That local task is no longer open.")
                        return self._json({"ok": True})
                    return self._json(update(brain.memory, body.get("action"), revision=body.get("revision"),
                                             sources=body.get("sources"), nights=body.get("nights", True),
                                             agents=body.get("agents", False), prepare=body.get("prepare", False),
                                             source=body.get("source"), minutes=body.get("minutes")))
                except WatchError as error:
                    return self._json({"error": str(error)}, 409)
            if path == "/api/procedures":
                if not self._studio_allowed():
                    return self._json({"error": "Use Extensions on this computer."}, 403)
                from .procedures import mutate_record
                action = body.get("action")
                if action == "export":
                    from .procedures import export_file
                    try:
                        return self._json(export_file(brain.memory))
                    except ValueError as error:
                        return self._json({"error": str(error)}, 400)
                    except OSError:
                        return self._json({"error": "Couldn't write or verify the file. Check the exports folder."}, 500)
                item_id = body.get("id")
                if action not in ("enable", "disable", "forget") or type(item_id) is not int or not 0 < item_id < 2**63:
                    return self._json({"error": "Choose a valid learned fix and action."}, 400)
                ok, items = mutate_record(brain.memory, action, item_id)
                if not ok:
                    return self._json({"error": "No matching fix in this workspace."}, 404)
                return self._json({"ok": True, "items": items})
            if path == "/api/invoice-compare":
                if not self._studio_allowed():
                    return self._json({"error": "Use Inbox on this computer."},403)
                import base64 as codec
                from . import invoice_multiline as inv
                try:
                    if set(body)=={"pdf"} and isinstance(body["pdf"],str):
                        raw = codec.b64decode(body["pdf"],validate=True)
                        content = inv.extract_bytes(raw)
                    elif set(body)=={"text"} and isinstance(body["text"],str):
                        content = body["text"]
                    else:
                        return self._json({"error":"Choose one TXT or PDF invoice."},400)
                    report = inv.compare_with_orders(m,inv.parse_invoice_text(content))
                    return self._json({k:report[k] for k in ("status","summary","issues")})
                except inv.InvoiceError as exc:
                    return self._json({"error":str(exc)},400)
                except ValueError:
                    return self._json({"error":"Invalid file data."},400)
            if path == "/api/auto-policy":
                if not self._studio_allowed():
                    return self._json({"error": "Use Extensions on this computer."}, 403)
                from .auto_policy import PolicyError, evaluate, undo, update_policy
                action = body.get("action")
                try:
                    if action == "save":
                        kwargs = {
                            k: body[k]
                            for k in ("enabled", "actions", "max_per_day", "max_order_value", "currency")
                            if k in body
                        }
                        return self._json(update_policy(brain.memory, **kwargs))
                    if action == "undo":
                        return self._json(undo(brain.memory, body.get("undo_token")))
                    if action == "test":
                        return self._json(evaluate(
                            brain.memory,
                            body.get("policy_action"),
                            order_value=body.get("order_value", "0"),
                            currency=body.get("currency", "USD"),
                            reference=body.get("reference", ""),
                            summary=body.get("summary", ""),
                            dry_run=True,
                        ))
                    return self._json({"error": "Unknown auto-policy action."}, 400)
                except PolicyError as error:
                    return self._json({"error": str(error)}, 400)
            if path == "/api/mail-watch":
                if not self._studio_allowed():
                    return self._json({"error": "Use Inbox on this PC."}, 403)
                from .mail_watch import update, MailError
                if body.get("action") not in ("enable", "ack", "pause", "nights", "anytime"):
                    return self._json({"error": "Unknown mail action."}, 400)
                try:
                    return self._json(update(brain.memory, body["action"], body.get("revision")))
                except MailError as exc:
                    return self._json({"error": str(exc)}, 409)
            if path == "/api/services/setup":
                from .service_setup import FORMS, clear_setup, save_setup

                if not self._studio_allowed():
                    return self._json({"error": "Open Connections on this PC."}, 403)
                service = body.get("service")
                if not isinstance(service, str) or service not in FORMS:
                    return self._json({"error": "This service has no setup form."}, 400)
                try:
                    if body.get("clear") is True:
                        saved = clear_setup(service)
                    else:
                        saved = save_setup(service, body.get("fields"))
                    if service == "gmail":
                        from .mail_watch import update
                        update(brain.memory, "pause")
                    if service in ("gmail", "workspace") and hasattr(brain, "mail_conversation"):
                        brain.mail_conversation.clear()
                    if hasattr(brain, "app_conversation"):
                        brain.app_conversation.clear()
                    return self._json(saved)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                except OSError:
                    return self._json({"error": "Zeno couldn’t write local connection settings."}, 503)
            if path == "/api/services/discord/start":
                from .discord_bot import start_bot

                if not self._studio_allowed():
                    return self._json({"error": "Open Connections on this PC."}, 403)
                result = start_bot(brain)
                return self._json(result if result["ok"] else {"error": result["detail"]},
                                  200 if result["ok"] else 400)
            if path == "/api/services/test":
                from .service_setup import probe
                result = probe(str(body.get("service") or ""))
                return self._json(result) if result is not None else self._json({"error": "Unknown service."}, 400)
            if path == "/api/autonomy/set":
                from .config import AUTONOMY_ACTIONS, get_autonomy, set_autonomy
                policy = body.get("policy") if isinstance(body.get("policy"), dict) else None
                if policy:
                    for action in AUTONOMY_ACTIONS:
                        if action in policy:
                            set_autonomy(action, str(policy[action]))
                else:
                    set_autonomy(str(body.get("action") or ""), str(body.get("mode") or ""))
                return self._json({"ok": True, "autonomy": get_autonomy()})
            if path == "/api/companion/set":
                from .companion import start, status
                from .config import companion_settings, set_companion

                try:
                    saved = set_companion(
                        always_listening=body.get("always_listening"),
                        voice_replies=body.get("voice_replies"),
                        screen_watch=body.get("screen_watch"),
                        cloud_vision=body.get("cloud_vision"),
                        followup_seconds=body.get("followup_seconds"),
                        asr_model=body.get("asr_model"),
                    )
                except (TypeError, ValueError) as e:
                    return self._json({"error": str(e)}, 400)
                brain.voice_on = bool(saved.get("voice_replies", True))
                if saved.get("screen_watch"):
                    from .screen import start_watch

                    start_watch()
                else:
                    from .screen import stop_watch

                    stop_watch()
                if saved.get("always_listening"):
                    wake = start(brain)
                else:
                    from .ears import stop_wake_service

                    wake = stop_wake_service()
                return self._json({**status(), "ok": True, "detail": wake.get("detail", ""), "settings": saved})
            if path == "/api/screen/watch":
                from .companion import set_companion as _set_comp
                from .screen import start_watch, stop_watch, watch_status

                enabled = body.get("enabled")
                if not isinstance(enabled, bool):
                    return self._json({"error": "Enabled must be true or false."}, 400)
                _set_comp(screen_watch=enabled)
                result = start_watch() if enabled else stop_watch()
                return self._json({"ok": True, **result})
            if path == "/api/screen/look":
                from .screen import describe_screen

                scr = describe_screen(prefer_gpu=True) if body.get("prefer_gpu") is True else describe_screen()
                return self._json({"ok": scr.get("via") != "abstain",
                                   "text": scr.get("text") or "",
                                   "via": scr.get("via") or ""})
            if path == "/api/models/set":
                from .config import set_default_model

                try:
                    model = set_default_model(str(body.get("model") or ""))
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                return self._json({"ok": True, "current": model})
            if path == "/api/models/test":
                from .config import load_settings
                from .providers.base import ProviderError
                from .providers.opencode_service import call_service

                model = str(body.get("model") or load_settings().get("default_model") or "")
                try:
                    result = call_service(
                        "Reply with exactly: Zeno model online.",
                        "You are a connectivity probe. Reply with exactly the requested text.",
                        model, allow_default=False,
                    )
                    text = str(result.get("content") or "").strip()[:160]
                    return self._json({"ok": True, "model": model, "reply": text})
                except ProviderError as e:
                    return self._json({"error": f"Model test failed: {str(e)[:220]}"}, 503)
                except Exception as e:  # noqa: BLE001
                    return self._json({"error": f"Model test failed: {str(e)[:220]}"}, 503)
            if path == "/api/wake/start":
                from .companion import start

                result = start(brain)
                if not result.get("ok"):
                    return self._json({"error": result["detail"]}, 503)
                return self._json({"ok": True, "detail": result.get("detail", "")})
            if path == "/api/wake/stop":
                from .ears import stop_wake_service
                result = stop_wake_service()
                return self._json({"ok": True, "detail": result.get("detail", "")})
            if path == "/api/hotkey/start":
                from .ears import start_hotkey
                combo = str(body.get("combo") or "ctrl+space").strip()[:40] or "ctrl+space"
                result = start_hotkey(brain, combo)
                if not result.get("ok"):
                    return self._json({"error": result.get("detail") or "Hotkey could not start."}, 503)
                return self._json({"ok": True, "detail": result.get("detail", "")})
            if path == "/api/privacy/purge":
                source, topic = body.get("source") or None, body.get("topic") or None
                if not source and not topic:
                    return self._json({"error": "Choose a source or topic to delete."}, 400)
                return self._json({"purged": brain.memory.purge_facts(source=source, topic=topic)})
            if path in ("/api/approve", "/api/deny"):
                # Always use the Brain's execution path, not just the DB decision flag.
                aid = int(body.get("id") or 0)
                if aid <= 0:
                    return self._json({"error": "Choose a valid approval."}, 400)
                if ((m.get_approval(aid) or {}).get("kind") in ("tool_draft","tool_install","tool_forget","skill_run")
                        and not self._studio_allowed()):
                    return self._json({"error":"Review personal tools on the PC."},403)
                reply = brain.handle(f"{'approve' if path == '/api/approve' else 'deny'} {aid}")
                from .actions import action_result

                outcome = action_result(reply)
                return self._json({"ok": outcome.status != "failed", "status": outcome.status,
                                   "reply": reply, "detail": reply})
            if path == "/api/autostart/set":
                from .autostart import set_autostart, status
                if not isinstance(body.get("enabled"), bool):
                    return self._json({"error": "Enabled must be true or false."}, 400)
                try:
                    _, message = set_autostart(body["enabled"])
                    current = status()
                except OSError:
                    return self._json({"error": "Windows startup settings could not be updated."}, 503)
                ok = current["registered"] == body["enabled"]
                return self._json({"ok": ok, "message": message, "status": current}, 200 if ok else 503)
            if path == "/api/voice/set":
                from .voice import set_default_profile
                ok = set_default_profile(str(body.get("profile") or ""))
                if ok:
                    from .voice import current_profile
                    brain.voice_profile = current_profile()
                return self._json({"ok": True} if ok else {"error": "Choose an available voice profile."}, 200 if ok else 400)
            if path == "/api/turn/cancel":
                from .turn_lifecycle import cancel

                if not self._studio_allowed():
                    return self._json({"error": "Cancel from this computer."}, 403)
                token = str(body.get("id") or "")
                if not cancel(brain, token):
                    return self._json({"error": "This request already finished or is executing an action."}, 409)
                return self._json({"ok": True, "status": "cancelled"})
            if path == "/api/app-usage":
                if not self._studio_allowed():
                    return self._json({"error": "Open Desktop tools on this computer."}, 403)
                from .app_usage import today

                if body == {"clear": True}:
                    brain.memory.clear_app_usage()
                elif set(body) == {"enabled"} and type(body["enabled"]) is bool:
                    if body["enabled"] and not today(brain.memory)["available"]:
                        return self._json({"error": "App usage tracking is only available on Windows."}, 409)
                    brain.memory.set_app_usage(body["enabled"])
                else:
                    return self._json({"error": "Choose a valid tracking preference."}, 400)
                return self._json(today(brain.memory))
            if path == "/api/desktop/invoke":
                if not self._studio_allowed():
                    return self._json({"error": "Use Desktop tools on this PC."}, 403)
                from .desktop_access import button_target

                result = button_target(body.get("window"), body.get("runtime_id"))
                if not result.get("ok"):
                    return self._json(result, 409)
                target = result["target"]
                approval = brain._request_approval("desktop_button",
                    f'Invoke Windows button "{target["name"]}" in process {target["pid"]}', target)
                return self._json({"ok": True, "status": approval.status,
                                   "approval_id": approval.approval_id, "detail": str(approval)})
            if path in ("/api/gesture/detect", "/api/gesture/install"):
                if not self._studio_allowed():
                    return self._json({"error": "Open Workspace on this computer."}, 403)
                from . import hand_tracking
                from requests import RequestException

                try:
                    if path.endswith("/install"):
                        return self._json(hand_tracking.install_model())
                    return self._json(hand_tracking.detect_preview(body.get("frame")))
                except hand_tracking.SetupError as error:
                    return self._json({"error": str(error), "state": error.state}, 409)
                except RequestException:
                    return self._json({"error": "Could not reach Google to download the hand model."}, 503)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                except (OSError, RuntimeError):
                    return self._json({"error": "The local hand detector could not complete. Check the hand model and try again."}, 503)
            if path == "/api/everyday":
                if not self._studio_allowed():
                    return self._json({"error":"Use Tools on this computer."},403)
                from . import everyday
                from requests import RequestException

                operation=body.get("operation")
                home=brain.memory.db_path.parent
                if str(brain.memory.db_path)==":memory:" and operation not in ("speed","breaches"):
                    return self._json({"error":"Open a saved workspace to use this tool."},400)
                try:
                    if operation=="speed":
                        return self._json(everyday.speed_sample())
                    if operation=="breaches":
                        return self._json(everyday.check_breaches(str(body.get("email") or "")))
                    if operation in ("open","inspect"):
                        return self._json(everyday.browser_task(home/"isolated-web-profile",
                            str(body.get("url") or ""),operation))
                    if operation=="follow":
                        url, link = everyday.browser_link_request(str(body.get("url") or ""),
                                                                  str(body.get("link") or ""))
                        approval = brain._request_approval("isolated_browser_link",
                            f"Follow the same-site link ‘{link}’ on {url}", {"url": url, "link": link})
                        return self._json({"ok": True, "detail": str(approval), "approval_id": approval.approval_id})
                    if operation=="translate":
                        text=str(body.get("path") or "")
                        file=Path(text).expanduser()
                        if not file.is_absolute():
                            raise ValueError("Enter an absolute path to a local media file.")
                        return self._json(everyday.start_translation(file,home/"subtitles"),202)
                    if operation=="skill-draft":
                        return self._json(everyday.write_skill_draft(home/"skill_drafts",
                            str(body.get("title") or ""),body.get("steps")),201)
                except ValueError as error:
                    return self._json({"error":str(error)},400)
                except RequestException:
                    return self._json({"error":"The external check timed out or the service is unavailable."},503)
                return self._json({"error":"Choose an everyday tool."},400)
            if path == "/api/google-workspace":
                if not self._studio_allowed():
                    return self._json({"error":"Open Connections on this computer."},403)
                from . import google_workspace
                from requests import RequestException

                action = body.get("action")
                try:
                    if action == "save":
                        google_workspace.set_token(body.get("token"))
                        return self._json({"ok":True,**google_workspace.status()})
                    if action == "list":
                        return self._json(google_workspace.list_items(str(body.get("service") or "")))
                    if action == "draft":
                        draft=google_workspace.checked_draft(body)
                        if not google_workspace.status()["configured"]:
                            raise ValueError("Add a Google Workspace OAuth access token first.")
                        approval=brain._request_approval("google_workspace_draft",
                            f'Create Gmail draft for {draft["to"]}: {draft["subject"]}\n{draft["message"]}', draft)
                        return self._json({"ok":True,"detail":str(approval),"approval_id":approval.approval_id})
                except ValueError as error:
                    return self._json({"error":str(error)},400)
                except RequestException:
                    return self._json({"error":"Could not reach Google Workspace."},503)
                return self._json({"error":"Choose a Google Workspace action."},400)
            if path == "/api/voice/cloud":
                if not self._studio_allowed():
                    return self._json({"error": "Change speech providers on this PC."}, 403)
                from .cloud_speech import status, update

                fields = ("tts", "stt", "provider", "key", "voice_id")
                if any(not isinstance(body.get(field, ""), str) for field in fields):
                    return self._json({"error": "Enter valid speech provider settings."}, 400)
                try:
                    update(**{field: body.get(field,"").strip() for field in fields})
                except ValueError as error:
                    return self._json({"error":str(error)}, 400)
                return self._json({"ok": True, **status()})
            if path == "/api/voice/settings":
                from .voice import change_voice_settings

                if not self._studio_allowed():
                    return self._json({"error": "Change voice settings on this computer."}, 403)
                fields = {"voice", "speed", "private"}
                if not body or set(body) - fields or any(value is None for value in body.values()):
                    return self._json({"error": "Invalid voice settings."}, 400)
                try:
                    change_voice_settings(**body)
                except ValueError as error:
                    return self._json({"error": str(error)}, 400)
                return self._json({"ok": True})
            if path == "/api/voice/preview":
                import base64
                import tempfile
                from .voice import HINDI_SAMPLE_LINE, SAMPLE_LINE, synthesize
                with tempfile.TemporaryDirectory(prefix="zeno-preview-") as folder:
                    line = HINDI_SAMPLE_LINE if body.get("language") == "hi" else SAMPLE_LINE
                    result = synthesize(line, str(body.get("profile") or "") or None,
                                        out_wav=Path(folder) / "preview.wav")
                    if result.get("ok") and result.get("wav"):
                        return self._json({"ok": True, "engine": result["engine"],
                                           "wav_b64": base64.b64encode(Path(result["wav"]).read_bytes()).decode()})
                return self._json({"error": result.get("detail") or "This voice could not be generated."}, 503)
            return self._json({"error": "Not found"}, 404)

        def _speak_turn(self, text, reply, delivery="natural"):
            from .ears import _should_speak, _speak_reply

            if _should_speak(brain) and not text.lower().startswith("voice ") and not private_input(text):
                threading.Thread(target=_speak_reply, args=(brain, reply, delivery),
                                 daemon=True, name="zeno-reply-voice").start()

    return Handler


class _DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address, RequestHandlerClass):
        self._stop_event = threading.Event()
        super().__init__(server_address, RequestHandlerClass)

    def start_app_usage(self, memory):
        from .app_usage import poll

        threading.Thread(target=poll, args=(memory, self._stop_event),
                         daemon=True, name="zeno-app-usage").start()

    def handle_error(self, request, client_address):
        import sys

        if not isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            super().handle_error(request, client_address)

    def server_close(self):
        self._stop_event.set()
        self.RequestHandlerClass.close_phone()
        super().server_close()

    def shutdown(self):
        self._stop_event.set()
        super().shutdown()


def serve(brain, host: str = "127.0.0.1", port: int = 8765) -> None:
    server = _DashboardServer((host, port), make_handler(brain))
    server.start_app_usage(brain.memory)
    print(f"Zeno workspace: http://{host}:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def serve_async(brain, host: str = "127.0.0.1", port: int = 8765):
    """Start the dashboard on a background thread for service mode."""
    import threading
    server = _DashboardServer((host, port), make_handler(brain))
    server.start_app_usage(brain.memory)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
