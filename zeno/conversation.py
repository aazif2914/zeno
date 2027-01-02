"""The local conversation shared by the dashboard, terminal and voice."""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from contextvars import ContextVar
from pathlib import PurePath

from .turn_lifecycle import has_active_turns as is_thinking

active_thread = ContextVar("active_thread", default=0)
_receipt_lock = threading.Lock()
ATTACHMENT_TYPES = {".txt", ".md", ".csv", ".log", ".json"}
ATTACHMENT_LIMIT = 48_000


def text_attachments(items: object) -> list[dict]:
    """Validate text the user selected in the dashboard. Never open a server path."""
    if not isinstance(items, list) or len(items) > 3:
        raise ValueError("Choose up to three text files.")
    result = []
    total = 0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid attachment.")
        name, text = item.get("name"), item.get("text")
        if (not isinstance(name, str) or not 1 <= len(name) <= 160
                or any(ch in name for ch in "/\\") or not name.isprintable()
                or PurePath(name).suffix.lower() not in ATTACHMENT_TYPES):
            raise ValueError("Use a TXT, MD, CSV, LOG, or JSON file.")
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError("Choose a non-empty UTF-8 text file.")
        total += len(text.encode("utf-8"))
        if total > ATTACHMENT_LIMIT:
            raise ValueError("Attachments must total 48 KB or less.")
        result.append({"name": name, "text": text})
    return result


_CREDENTIAL_PREFIX = (
    r"keys\s+set(?:\s+[\w-]+)?|vault\s+(?:set|unlock)|"
    r"(?:set|save|add|change|enter|remember)\s+(?:my\s+)?(?:[\w-]+\s+)?"
    r"(?:api[ _-]*key|access[ _-]*token|password|pin)"
)
_CREDENTIAL = re.compile(r"^(" + _CREDENTIAL_PREFIX + r")\b(?:\s*[:=]?\s+|\s*[:=]\s*)?(.*)$",
                         re.IGNORECASE | re.DOTALL)
_AUTOMATION = re.compile(r"^(?:schedule\b|when\b.*?\bthen\b)", re.IGNORECASE | re.DOTALL)
_NESTED_CREDENTIAL = re.compile(r"\b(?:" + _CREDENTIAL_PREFIX + r")\b", re.IGNORECASE)


def private_command(text: str):
    from .ears import strip_leading_wake_word

    return _CREDENTIAL.match(strip_leading_wake_word(text.strip())[1])


def _sensitive_command(text: str):
    from .ears import strip_leading_wake_word

    _, command = strip_leading_wake_word(text.strip())
    match = _CREDENTIAL.match(command)
    if match:
        return match
    if _AUTOMATION.match(command):
        nested = _NESTED_CREDENTIAL.search(command)
        if nested:
            return _CREDENTIAL.match(command[nested.start():])
    return None


def private_input(text: str) -> bool:
    return bool(_sensitive_command(text) or re.search(r"(?i)ZP1\.[kcm]\.",text) or re.search(r"zeno-(?:colab|gpu|media)-[a-z0-9]+", text, re.I))


def redact_command(text: str) -> str:
    match = _sensitive_command(text)
    from .private_text import mask_secrets

    return mask_secrets(match[1] + " [redacted]" if match else text)


def redact_reply(text: str, reply: str) -> str:
    match = _sensitive_command(text)
    secret = match[2] if match else None
    if secret and secret != "[redacted]":
        reply = reply.replace(secret, "[redacted]")
    from .private_text import hide_tool_markup, mask_secrets

    return hide_tool_markup(mask_secrets(reply))


def personal_tool_request(brain,command):
    from .tool_builder import handle, requested
    reply = handle(brain,command)
    if reply is not None and requested(command):
        reply.private_result = True
        reply.spoken = str(reply)
    return reply


def _local_turf_command(brain, command):
    """Private diagnostics, explicitly requested local exports, versions and UI discovery."""
    from .actions import ActionResult
    from .private_text import mask_secrets

    def _private(msg: str, status: str = "done", spoken: str = "Check the private details on screen."):
        ans = ActionResult(msg, status)
        ans.private_result = True
        ans.spoken = spoken
        return ans

    low = " ".join(str(command or "").split()).strip(" .!?")
    if re.fullmatch(r"(?:system memory|route diagnostics|routing summary)", low, re.I):
        from .providers import outcomes
        mem = outcomes.system_memory()
        summary = outcomes.summary_by_task()
        lines = []
        import math
        if (
            isinstance(mem, dict)
            and all(type(mem.get(k)) in (int, float) and math.isfinite(mem[k]) and mem[k] >= 0 for k in ("available_bytes", "total_bytes", "load_pct"))
        ):
            lines.append(
                f"PC memory: {int(mem['available_bytes']) // 1048576} / {int(mem['total_bytes']) // 1048576} MiB free ({mem['load_pct']}% used)."
            )
        else:
            lines.append("PC memory: unavailable on this platform.")
        added = 0
        if isinstance(summary, dict):
            for task, rows in list(summary.items())[:4]:
                if not isinstance(rows, list):
                    continue
                for r in rows[:2]:
                    if not isinstance(r, dict) or not isinstance(r.get("route"), str) or not r["route"].strip():
                        continue
                    tps = f" · {r['median_tok_per_sec']} tok/s" if r.get("median_tok_per_sec") is not None else ""
                    lines.append(f"{task} · {r['route']} · {r.get('wins', 0)}W/{r.get('losses', 0)}L{tps}")
                    added += 1
        if not added:
            lines.append("Routing telemetry: no samples recorded yet.")
        return _private("\n".join(lines), "done", "Diagnostics are shown on screen.")

    m_exp = re.fullmatch(r"explain routing(?: for)?\s+(.+)", low, re.I)
    if m_exp:
        from .providers import router
        comp = router.classify_complexity(m_exp[1])
        sig = ", ".join(comp["signals"]) or "none"
        return _private(
            f"Complexity tier: {comp['tier']} (score {comp['score']}/100, signals: {sig}). "
            f"Recommended tier: {comp['recommended_tier']} (explicit mode, local-only, and budget rules still apply).",
            "done",
            f"Classified as {comp['tier']}. Check the details on screen.",
        )

    if re.fullmatch(r"(?:please )?export (?:my )?learned fixes", low, re.I):
        from . import procedures
        try:
            saved = procedures.export_file(brain.memory)
        except ValueError as error:
            return _private(str(error), "clarify", "I couldn't export those fixes. Check the workspace.")
        except OSError:
            return _private("Couldn't write or verify the file. Check this workspace's exports folder.",
                            "failed", "I couldn't verify the export.")
        return _private(f"Saved and verified {saved['count']} learned fixes at {saved['path']}",
                        "done", "I saved the fixes and verified the file. The location is on screen.")

    m_ver = re.fullmatch(r"(?:show|list) (?:my )?tool versions (?:for|of) ([a-zA-Z0-9 _-]{1,40})", low, re.I)
    if m_ver:
        from . import tool_builder
        name = m_ver[1].strip().lower()
        vers = tool_builder.list_versions(brain.memory, name)
        if not vers:
            return _private(
                f"No archived versions for {mask_secrets(name)} in this workspace.",
                "clarify",
                "No archived versions found for that tool.",
            )
        return _private(
            "\n".join(f"v{v['version']} · {v['summary']}" for v in vers),
            "done",
            f"Found {len(vers)} archived {'version' if len(vers) == 1 else 'versions'}. Check the screen.",
        )

    m_btn = re.fullmatch(
        r"(?:discover|inspect)(?: (.+?))? buttons? in(?: window)?\s+(.+)",
        low,
        re.I,
    )
    if m_btn:
        from . import desktop_access
        raw_q = (m_btn[1] or "").strip()
        query = re.sub(r"^(?:the|my|an?)(?:\s+|$)", "", raw_q, flags=re.I).strip()
        target = m_btn[2].strip()
        if (
            re.search(r"\b(?:shirt|garment|jacket|(?:and|then)\s+(?:click|press|tap))\b", raw_q, re.I)
            or re.search(r"\b(?:(?:and|then)\s+(?:click|press|tap)|email|mail|react|html|css|component|drawer|shirt|garment|jacket|photo)\b", target, re.I)
        ):
            return None
        listed = desktop_access.windows()
        if not listed.get("ok"):
            return _private(
                listed.get("detail") or "Could not list open windows.",
                "failed",
                "Could not list open windows.",
            )
        hits = [
            w for w in (listed.get("windows") or [])
            if isinstance(w, dict) and "hwnd" in w and target.casefold() in str(w.get("title") or "").casefold()
        ]
        if not hits:
            return _private("No open window matched that title.", "clarify", "No open window matched that title.")
        if len(hits) > 1:
            return _private(
                f"{len(hits)} open windows matched that title. Name one window uniquely.",
                "clarify",
                "Multiple windows matched. Name one uniquely.",
            )
        found = desktop_access.discover_controls(hits[0]["hwnd"], query=query)
        if not found.get("ok"):
            return _private(
                found.get("detail") or "Could not inspect window buttons.",
                "failed",
                "Could not inspect window buttons.",
            )
        ctrls = found.get("controls") or []
        if not ctrls:
            return _private("No matching safe buttons found in that window.", "clarify", "No matching buttons found.")
        lines = [f"• {c['name']}" + (" (ambiguous duplicate)" if c.get("ambiguous") else "") for c in ctrls]
        return _private("\n".join(lines), "done", f"Found {len(ctrls)} {'button' if len(ctrls) == 1 else 'buttons'}. Check the screen.")
    return None


def run_turn(brain, text: str, channel: str, *, thread_id: int | None = None,
             attachments: list[dict] | None = None, early_voice: bool = False,
             wait_for_speech: bool = False, request_id: str = "") -> dict:
    text = text.strip()
    if channel in ("dashboard", "terminal", "text", "voice") and re.match(r"^(?:hey )?jarvis\b", text, re.I):
        from .assistant_identity import current
        if (current(brain.memory) or {}).get("jarvis"):
            # Accept a deliberate address, without changing the microphone wake engine.
            text = re.sub(r"^(?:hey jarvis[,: ]+|jarvis[,:]\s*)(?=\S)", "", text, flags=re.I)
    private = private_input(text)
    if thread_id is None:
        from .memory import Memory

        thread_id = brain.memory.active_conversation() if isinstance(brain.memory, Memory) else 0
    token = active_thread.set(thread_id)
    from .speech_stream import EarlySpeech, current_speech

    _started = time.perf_counter()
    delivery_stream = None
    speech_token = current_speech.set(None)
    from .providers.router import route_observer

    record_route = getattr(brain.memory, "record_route_experience", None)
    routes = []

    def observe(route, status, elapsed, model=""):
        if len(routes) < 12 and re.fullmatch(r"[a-z0-9_-]{1,40}", route):
            routes.append({"route": route, "status": status if re.fullmatch(r"[a-z_]{1,30}", status) else "unknown",
                           "ms": elapsed})
            if model and status in ("answered", "partial"):
                routes[-1]["model"] = model
        if callable(record_route):
            record_route(route, status, elapsed)

    route_token = route_observer.set(observe)
    from .providers import outcomes
    receipt_token = outcomes.receipt.set(None)
    from .turn_lifecycle import TurnCancelled, begin, current_turn

    lifecycle = begin(brain, thread_id, channel, request_id=request_id)
    phase_token = current_turn.set(lifecycle)
    lifecycle.change("thinking")
    try:
        if early_voice and not private and not attachments:
            from .config import interaction_settings
            from .ears import _should_speak

            if interaction_settings()["early_speech"] and _should_speak(brain):
                delivery_stream = EarlySpeech(brain, text)
                current_speech.set(delivery_stream)

        from .actions import ActionResult, action_result, requires_local_review
        from .ears import strip_leading_wake_word
        from .persona import companion_detail

        _, command = strip_leading_wake_word(text)
        from . import task_preview, review_sheet, report_export
        export = not private and report_export.requested(command)
        preview = task_preview.goal(command) if not private else None
        sheet = not private and review_sheet.requested(command)
        detail = companion_detail(command) if not private and not attachments else None
        from .memory import Memory

        if (private or detail or attachments or preview or sheet or export) and hasattr(brain, "mail_conversation"):
            brain.mail_conversation.interrupt(thread_id)
            if hasattr(brain, "app_conversation"):
                brain.app_conversation.clear(thread_id)

        feedback = re.fullmatch(r"(?:that|your last) answer was (correct|wrong)[.!]?",command,re.I)
        local_feedback = channel in ("dashboard","terminal","text","voice") and isinstance(brain.memory,Memory)
        if feedback and local_feedback and not attachments:
            correct = feedback[1].casefold() == "correct"
            with _receipt_lock:
                previous = getattr(brain.memory, "_answer_receipts", {}).pop(thread_id, None)
            if previous and outcomes.confirm(previous, correct, corrected=not correct):
                reply = ActionResult("Thanks. I’ll use that feedback when choosing a model.", "done")
            else:
                reply = ActionResult("There’s no recent model answer to rate in this conversation.", "clarify")
        elif channel == "voice" and (private or requires_local_review(command)):
            reply = ActionResult("Use the dashboard to review approvals or manage credentials.", "failed")
        elif (private and not attachments and channel in ("terminal","dashboard","text")
              and re.search(r"zeno-(?:colab|gpu|media)-[a-z0-9]+", text, re.I)
              and re.search(r"https://[a-z0-9-]+[.]trycloudflare[.]com",text,re.I)):
            reply = brain.handle(text)
        elif private and (attachments or channel != "terminal" or not private_command(text)
                          or not re.match(r"^(?:keys\s+set|vault\s+)", command, re.I)):
            reply = ActionResult("Use Connections to manage API keys or local settings to manage your PIN.", "failed")
        elif export:
            if local_feedback and not attachments:
                reply = report_export.request(brain)
            else:
                reply = ActionResult("Request the export on this PC without attachments.", "clarify")
        elif (local_feedback and not private and not attachments
              and (turf_reply := _local_turf_command(brain, command)) is not None):
            reply = turf_reply
        elif (local_feedback and not private and not attachments
              and (tool_reply := personal_tool_request(brain,command)) is not None):
            reply = tool_reply
        elif attachments and local_feedback and re.fullmatch(
                r"(?:please )?(?:compare|verify|check|reconcile) (?:my |the |this |attached )?(?:multi[- ]?line )?(?:supplier )?invoice(?: (?:against|with) (?:my |the )?(?:purchase orders?|pos?))?[.!?]?",
                command,re.I):
            from .invoice_multiline import compare_attachment
            reply = compare_attachment(brain.memory, attachments)
        elif preview:
            reply = task_preview.render(preview, attachments=bool(attachments))
        elif sheet:
            reply = review_sheet.request(brain, command, attachments=bool(attachments))
        elif detail and isinstance(brain.memory, Memory):
            topic, value = detail
            try:
                brain.memory.save_companion_detail(topic, value, origin=f"chat #{thread_id}")
            except ValueError as error:
                reply = ActionResult(str(error), "failed")
            else:
                if topic == "project":
                    reply = ActionResult(f"I’ll remember that you’re also working on {value}.", "done")
                elif topic in ("goal", "current project"):
                    reply = ActionResult(f"I’ll remember your {topic} — {value}.", "done")
                elif topic == "name":
                    reply = ActionResult(f"I’ll remember, {value}.", "done")
                elif topic == "age":
                    reply = ActionResult(f"Got it — noted that you’re {value}.", "done")
                elif topic == "location":
                    reply = ActionResult(f"Got it — I’ll remember you’re in {value}.", "done")
                elif topic == "occupation":
                    reply = ActionResult(f"Got it — noted your role as {value}.", "done")
                elif topic == "birthday":
                    reply = ActionResult(f"Noted — I’ll remember your birthday is {value}.", "done")
                elif topic == "answer length":
                    reply = ActionResult(f"Got it — I’ll keep replies {value}.", "done")
                elif topic == "preferred editor":
                    reply = ActionResult(f"Noted — I’ll keep {value} in mind as your editor.", "done")
                else:
                    reply = ActionResult(f"Got it. I’ve saved your {topic}: {value}.", "done")
        elif re.fullmatch(r"(?:please )?compare (?:these |my |the )?(?:two )?(?:files|documents|attachments)[.!?]?",
                          command.strip(), re.I):
            from .operator_desk import compare_documents
            reply = compare_documents(attachments or [])
        elif attachments:
            reply = action_result(brain.chat(text, attachments=attachments))
        else:
            from .mail_conversation import MailConversation
            reader = getattr(brain, "mail_conversation", None)
            local = None
            if isinstance(reader, MailConversation) and channel in ("text", "dashboard", "voice", "terminal") and not private:
                from .extensions import read_alias, speech_alias
                original_command = command
                command = read_alias(speech_alias(command) if channel=="voice" else command)
                from .app_conversation import AppConversation, spoken_read
                from .assistant_router import canonical, specialist_read
                read_command = spoken_read(command) if channel == "voice" else command
                read_command = canonical(read_command)
                from .app_watch import conversation as watch_conversation
                from .agent_assignments import delegate
                from .operator_desk import handle as desk_request
                from . import assistant_help, personal_day
                specialist, delegated = specialist_read(brain, read_command)
                if specialist:
                    read_command = delegated
                else:
                    local = delegated
                if local is None and isinstance(brain.memory, Memory):
                    local = assistant_help.role_help(brain,command)
                if local is None:
                    local = assistant_help.handle(command)
                if local is None and not specialist and isinstance(brain.memory, Memory):
                    from .app_roundup import Roundups
                    roundups = getattr(brain,"roundups",None)
                    if isinstance(roundups,Roundups):
                        local = roundups.handle(command,thread_id)
                        if local is not None:
                            reader.clear(thread_id)
                if local is None and isinstance(brain.memory, Memory):
                    from .extensions import conversation as extension_request
                    local = extension_request(brain, command)
                if local is None and isinstance(brain.memory, Memory):
                    local = personal_day.handle(brain.memory, command)
                if local is None:
                    local = desk_request(brain,read_command)
                if local is None:
                    local = delegate(brain, command)
                if local is None:
                    local = watch_conversation(brain.memory, read_command)
                if local is None:
                    local = reader.handle(read_command, thread_id, brain.memory, voice=channel=="voice")
                else:
                    reader.interrupt(thread_id)
                apps = getattr(brain, "app_conversation", None)
                if isinstance(apps, AppConversation):
                    if local is None:
                        local = apps.handle(read_command, thread_id, brain=brain)
                        if local is None:
                            from .app_changes import propose
                            local = propose(brain, command)
                        if local is None:
                            from .assistant_router import clarify
                            local = clarify(command)
                    else:
                        apps.clear(thread_id)
                if specialist:
                    if local is None:
                        from .mail_conversation import result
                        local = result("That private read is unavailable.", "failed", operation="agents.read")
                    local.trace["specialist"] = specialist
                if (command != original_command and re.search(r"[\u0b80-\u0bff]", original_command)
                        and not str(getattr(local, "trace", {}).get("operation", "")).startswith("tamil.")):
                    from .tamil import localized
                    local = localized(local)
            reply = local if local is not None else action_result(brain.handle(text))
            if (local is None and local_feedback and not private and reply.status in ("done", "failed", "clarify")
                    and not getattr(reply,"private_result",False)):
                from .tool_builder import offer
                reply = offer(brain,command,reply) or reply
        private_result = getattr(reply, "private_result", False) is True
        spoken = getattr(reply, "spoken", "") if private_result else ""
        trace = getattr(reply, "trace", {}) if private_result else {}
        outcome = reply.status
        approval_id = reply.approval_id
        reply = redact_reply(text, reply)
        names = [item["name"] for item in attachments or []] if not private else []
        turn = {"text": "" if private else redact_command(text), "reply": reply, "channel": channel,
                "thread_id": thread_id, "attachment_names": names,
                "brain_ms": round((time.perf_counter() - _started) * 1000)}
        if private_result:
            # This turn is ephemeral. Private app results must never enter model history,
            # auto-learning, activity logs or the default speech renderer.
            turn["spoken_reply"] = spoken
            turn["trace"] = trace
            turn["private_result"] = True
        # Remember the channel so voice-only learning (wake variants,
        # voiceprint gate) can tell spoken turns from typed ones.
        try:
            brain._turn_channel = channel
        except Exception:
            pass
        if delivery_stream and delivery_stream.finish(reply, wait=wait_for_speech):
            turn["spoken_early"] = True
        if channel in ("text", "voice") and not private:
            from .emotion import emotion_for

            _state = None
            try:
                _load = getattr(brain, "_load_emotion_state", None)
                _candidate = _load() if callable(_load) else None
                # Duck-typed test doubles may hand back non-dicts; only a
                # real mood dict participates (also avoids stray clock use).
                _state = _candidate if isinstance(_candidate, dict) else None
            except Exception:
                _state = None
            _emotion = "gentle" if outcome in ("failed", "partial") else emotion_for(text, reply, state=_state)
            turn["delivery"] = _emotion
            turn["emotion"] = _emotion
        if outcome:
            turn.update(status=outcome, approval_id=approval_id)
        if text and not private and not private_result:
            try:
                turn["id"] = brain.memory.save_turn(text, reply, channel, thread_id=thread_id,
                                                   status=outcome or "", approval_id=approval_id,
                                                   attachment_names=names)
            except sqlite3.Error:
                # The command may already have taken effect. Keep its reply.
                logging.getLogger(__name__).exception("Unable to save conversation turn")
                turn["history_warning"] = "This exchange couldn’t be saved."
            if channel in ("text", "voice") and isinstance(brain.memory, Memory):
                try:
                    from .persona import extract_user_facts

                    if not detail:
                        for fact in extract_user_facts(text):
                            brain.memory.remember(fact, source=f"chat #{thread_id}", topic="user-profile")
                except Exception:
                    pass
                from .second_brain import SecondBrain

                sb = getattr(brain, "second_brain", None)
                if isinstance(sb, SecondBrain) and not detail:
                    learned = []
                    try:
                        learned = sb.auto_learn_from_turn(text, reply, source=f"chat #{thread_id}")
                        if isinstance(learned, list) and learned:
                            turn["second_brain_saved"] = learned
                    except Exception:
                        pass
                    if not learned and len(text) >= 28:
                        try:
                            from .config import interaction_settings
                            if interaction_settings().get("second_brain_ai_learn", False):
                                threading.Thread(
                                    target=sb.ai_extract_from_turn,
                                    args=(text, reply),
                                    kwargs={"source": f"chat #{thread_id}"},
                                    name="zeno-sb-ai-learn",
                                    daemon=True,
                                ).start()
                        except Exception:
                            pass
        lifecycle.change(outcome if outcome in ("failed","partial","denied","blocked","waiting_approval","preview")
                         else "submitted" if outcome == "queued" else "completed")
        turn["turn_id"] = lifecycle.id
        if not private:
            turn.setdefault("trace", {})["routes"] = routes
            turn["trace"]["tools"] = lifecycle.tools
            if trace.get("operation") and trace["operation"] != "task.preview" and isinstance(brain.memory, Memory):
                try:
                    trace["last_success"] = brain.memory.operation_check(trace["operation"], outcome, turn["brain_ms"])
                except sqlite3.Error:
                    trace["last_success"] = None
        if local_feedback:
            tok = outcomes.receipt.get()
            with _receipt_lock:
                receipts = brain.memory.__dict__.setdefault("_answer_receipts", {})
                receipts.pop(thread_id, None)
                if (not private and not private_result and not attachments and outcome == "done"
                        and tok and routes and routes[-1]["status"] == "answered"
                        and outcomes.is_rankable(tok)):
                    if len(receipts) >= 32:
                        receipts.pop(next(iter(receipts)))
                    receipts[thread_id] = tok
        return turn
    except TurnCancelled:
        return {"turn_id": lifecycle.id, "thread_id": thread_id, "channel": channel,
                "text": "" if private else redact_command(text), "reply": "I stopped that request.", "status": "cancelled",
                "spoken_early": True}
    finally:
        lifecycle.change("failed")
        current_turn.reset(phase_token)
        if delivery_stream:
            delivery_stream.finish(None)
        current_speech.reset(speech_token)
        route_observer.reset(route_token)
        outcomes.receipt.reset(receipt_token)
        active_thread.reset(token)
