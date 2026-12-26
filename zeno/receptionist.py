"""Receptionist agent: alert the user, handle a waiting client, hand over.

The waiting-client flow: a client is waiting (meeting link, call, or chat) → Zeno
alerts the user (phone push + ring, plus any configured channels) → Zeno
joins/greets the client as a *disclosed* AI assistant, gathers what they
need, and keeps them engaged → when the user arrives (or the conversation
ends), Zeno produces a briefing and saves it to memory.

Hard rules baked in:
- Never impersonates the user: it always identifies as Zeno, the user's
  AI assistant, in the greeting and whenever asked.
- Never agrees to prices/deadlines on the user's behalf: it collects and
  promises only a follow-up from the user.
- Every run is bounded (max turns, silence exits) and audited via memory.
"""
from __future__ import annotations

import re
import time

_MAX_TURNS = 8
_MAX_SILENCES = 2
_END_RE = re.compile(r"\b(stop|leave|that's all|thats all|thanks,?\s*bye|goodbye)\b", re.IGNORECASE)


class Receptionist:
    def __init__(self, *, alerter, joiner=None, listener, speaker,
                 answer_fn=None, memory=None, user_name: str = "",
                 contact_type: str = "customer",
                 max_turns: int = _MAX_TURNS):
        self.alerter = alerter
        self.joiner = joiner
        self.listener = listener      # () -> str | None (None = silence/timeout)
        self.speaker = speaker        # (text) -> None
        self.answer_fn = answer_fn
        self.memory = memory
        self.user_name = user_name or "the user"
        ct = (contact_type or "customer").strip().lower()
        self.contact_type = ct if ct in ("customer", "friend", "meeting", "parent") else "customer"
        self.max_turns = max(1, min(20, int(max_turns)))

    def _ask(self, prompt: str, system: str) -> str:
        fn = self.answer_fn
        if fn is None:
            from .providers.router import call_brain
            fn = call_brain
        res = fn(prompt, system=system, purpose="chat")
        return str((res or {}).get("content") or "").strip()

    def run(self, client_name: str, meeting_url: str = "") -> dict:
        client = " ".join(str(client_name or "").split()) or "there"
        transcript: list[dict] = []
        errors: list[str] = []
        started = time.time()

        def record(speaker_kind, text):
            transcript.append({"speaker": speaker_kind, "text": text,
                               "ts": time.time() - started})

        alert_detail = ""
        try:
            alert_detail = str(self.alerter(
                {"client_name": client, "meeting_url": meeting_url,
                 "user_name": self.user_name}) or "")
        except Exception as error:  # noqa: BLE001
            errors.append(f"alert failed: {error}")
            alert_detail = f"alert failed: {error}"

        handle = None
        if meeting_url and self.joiner is not None:
            try:
                handle = self.joiner.join(meeting_url, f"Zeno (assistant for {self.user_name})")
            except Exception as error:  # noqa: BLE001
                errors.append(f"meeting join failed: {error}")
                handle = None

        if self.contact_type == "friend":
            greeting = (f"Hey {client} — I'm Zeno, {self.user_name}'s AI assistant. "
                        f"{self.user_name} is tied up for a minute, so tell me what's up and I'll pass it straight along.")
        elif self.contact_type == "parent":
            greeting = (f"Hello {client}, I'm Zeno, the AI assistant for {self.user_name}. "
                        f"They've been notified and will join shortly. Feel free to share what you'd like to discuss.")
        else:
            greeting = (f"Hey {client}, I'm Zeno, {self.user_name}'s AI assistant — I help them stay on top of messages. "
                        f"They're stepping in shortly. Give me the quick version and I'll make sure they're briefed.")
        try:
            self.speaker(greeting)
            record("zeno", greeting)
        except Exception as error:  # noqa: BLE001
            errors.append(f"greeting failed: {error}")

        silences = 0
        hold_sent = False
        for _turn in range(self.max_turns):
            try:
                utterance = self.listener()
            except Exception as error:  # noqa: BLE001
                errors.append(f"listening failed: {error}")
                break
            text = " ".join(str(utterance or "").split())
            if not text:
                silences += 1
                if silences >= _MAX_SILENCES:
                    break
                if not hold_sent:
                    hold = (f"I'm still here, {client} — no rush at all. "
                            "Whenever you're ready, just give me the gist and I'll pass it on.")
                    try:
                        self.speaker(hold)
                        record("zeno", hold)
                    except Exception:
                        pass
                    hold_sent = True
                continue
            silences = 0
            record("client", text)
            if _END_RE.search(text):
                closing = (f"Got it, thanks {client} — I've noted everything and will brief "
                           f"{self.user_name} before they jump in.")
                try:
                    self.speaker(closing)
                    record("zeno", closing)
                except Exception:
                    pass
                break
            history = "\n".join(f"{r['speaker']}: {r['text']}" for r in transcript[-10:])
            prompt = (
                f"You are Zeno, the experienced, warm, loyal AI assistant for {self.user_name}. Client waiting: {client}.\n"
                f"CONVERSATION SO FAR:\n{history}\n\n"
                "Reply naturally like a poised senior client agent (keep it under ~50 spoken words, or under 20 "
                "if a live meeting is actively waiting): make them feel heard, smoothly gather the goal, timeline, "
                "and decision they need, and protect the owner's reputation. Never agree to prices, discounts, "
                "refunds, dates, or commitments — reassure them the owner will confirm directly. If asked who you "
                "are, disclose honestly that you are the owner's AI assistant."
            )
            from .persona import build_register_prompt, humanize_reply

            sys_prompt = build_register_prompt(
                "meeting" if meeting_url else self.contact_type,
                channel="voice",
                user_name=self.user_name,
            )
            try:
                raw_reply = self._ask(prompt, sys_prompt)
                reply = humanize_reply(raw_reply, audience="meeting" if meeting_url else self.contact_type)
            except Exception as error:  # noqa: BLE001
                errors.append(f"reply generation failed: {error}")
                reply = (f"Got it, {client}. I'll make sure {self.user_name} confirms "
                         "that with you directly.")
            if reply:
                try:
                    self.speaker(reply)
                    record("zeno", reply)
                except Exception as error:  # noqa: BLE001
                    errors.append(f"speaking failed: {error}")
                    break

        brief = self._brief(client, transcript, errors)
        if self.memory is not None and brief:
            try:
                self.memory.remember(
                    f"Receptionist briefing for {client}: {brief}",
                    source="receptionist", topic="meetings")
            except Exception:
                pass
        if handle is not None and self.joiner is not None:
            try:
                self.joiner.leave(handle)
            except Exception:
                pass
        return {"ok": True, "client_name": client, "meeting_url": meeting_url,
                "alert_detail": alert_detail, "brief": brief,
                "transcript": transcript, "errors": errors,
                "duration_s": round(time.time() - started, 1)}

    def _brief(self, client: str, transcript: list[dict], errors: list[str]) -> str:
        convo = "\n".join(f"{r['speaker']}: {r['text']}" for r in transcript) or "(no conversation)"
        prompt = (
            f"Write a handover briefing for {self.user_name} about waiting client {client}.\n\n"
            f"TRANSCRIPT:\n{convo}\n\n"
            "Summarize in under 120 words: who they are, what they need, any deadline "
            "mentioned, and what you should decide or reply. Facts only."
        )
        try:
            brief = self._ask(prompt, "You are Zeno writing a concise handover briefing.")
        except Exception:
            brief = ""
        if not brief:
            brief = f"Client {client} waited and spoke briefly. See transcript ({len(transcript)} turns)."
        if errors:
            brief += f" (Session issues: {'; '.join(errors[:2])})"
        return brief


def make_gateway_alerter(gateway, memory=None):
    """Alerter that pushes + rings every paired phone via the Connect gateway."""
    from .connect import protocol

    def alert(session: dict) -> str:
        if gateway is None:
            return "no paired phone gateway available"
        client = session.get("client_name") or "A client"
        user = session.get("user_name") or "you"
        text = (f"{client} is waiting for {user}. Zeno is handling them "
                "until you join.")
        details = []
        for device in gateway.status()["devices"]:
            did = device["id"]
            pushed = gateway.push(did, protocol.build("chat_reply", {"text": text}))
            try:
                res = gateway.execute(did, "ring_phone", {},
                                      approval_granted=True, timeout=10)
                ring = "rung" if res.get("success") else f"ring failed: {res.get('error')}"
            except Exception as error:  # noqa: BLE001
                ring = f"ring unavailable ({error})"
            details.append(f"{device.get('name') or did}: pushed={pushed}, {ring}")
        if memory is not None:
            try:
                memory.audit("receptionist", "client_waiting", f"{client}: {text}")
            except Exception:
                pass
        return "; ".join(details) or "no paired phones"

    return alert


class BrowserMeetJoiner:
    """Best-effort web-meeting joiner (Meet/Zoom web) via system Chrome.

    Joins muted/listen-first through the browser UI; speaking uses the
    configured output device, so the client hears Zeno when the user has a
    virtual audio cable routing TTS into the meeting mic. Failures are
    raised honestly for the session to record.
    """

    def join(self, url: str, display_name: str):
        from .browser_profile import chrome_executable
        from .studio import website

        try:
            from playwright.sync_api import sync_playwright
        except Exception as error:  # noqa: BLE001
            raise RuntimeError(f"playwright not installed ({error})") from error
        pw = sync_playwright().start()
        try:
            exe = chrome_executable()
            browser = pw.chromium.launch(headless=True, executable_path=exe or None)
            page = browser.new_page()
            page.goto(website(url), timeout=60000)
            page.wait_for_timeout(4000)
            for selector in ("text=Join now", "text=Join meeting", "text=Ask to join"):
                try:
                    page.locator(selector).first.click(timeout=3000)
                    break
                except Exception:
                    continue
            return {"pw": pw, "browser": browser, "page": page}
        except Exception:
            try:
                pw.stop()
            except Exception:
                pass
            raise

    def leave(self, handle) -> None:
        try:
            handle["browser"].close()
        except Exception:
            pass
        try:
            handle["pw"].stop()
        except Exception:
            pass


class LoopbackListener:
    """Transcribe system-audio loopback in short segments (Windows WASAPI).

    Records from the default output device via sounddevice loopback and
    transcribes each segment with ears.transcribe_file. Raises a clear
    error when sounddevice or loopback capture is unavailable.
    """

    def __init__(self, seconds: float = 8.0, sample_rate: int = 48000):
        self.seconds = seconds
        self.sample_rate = sample_rate

    def __call__(self) -> str | None:
        import tempfile
        import wave
        from pathlib import Path

        try:
            import sounddevice as sd
        except Exception as error:  # noqa: BLE001
            raise RuntimeError(f"sounddevice not installed ({error})") from error
        device = sd.default.device[1] if len(sd.default.device) > 1 else None
        data = sd.rec(int(self.seconds * self.sample_rate),
                      samplerate=self.sample_rate, channels=2,
                      dtype="int16", device=device)
        sd.wait()
        if data is None or len(data) == 0:
            return None
        tmp = Path(tempfile.mkstemp(suffix=".wav")[1])
        try:
            with wave.open(str(tmp), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(self.sample_rate)
                wf.writeframes(data.tobytes())
            from .ears import transcribe_file
            result = transcribe_file(str(tmp))
            if result.get("ok"):
                return str(result.get("text") or "").strip() or None
            return None
        finally:
            tmp.unlink(missing_ok=True)


_SPAM_RE = re.compile(
    r"\b(seo package|guaranteed ranking|buy followers|crypto giveaway|extended warranty|"
    r"unsolicited offer|kindly revert|winner of lottery|robocall)\b",
    re.I,
)
_SALES_RE = re.compile(
    r"\b(quote|pricing|price|book|booking|appointment|demo|proposal|hire|interested in)\b",
    re.I,
)


def triage_message(
    message: str,
    *,
    caller: str = "",
    deals: list[dict] | None = None,
    is_after_hours: bool = False,
) -> dict:
    """Deterministic 6-rule intake router (works offline, zero LLM latency).

    Rules in priority order:
      1. ``emergency`` -> escalate immediately to a human
      2. ``spam`` -> block / ignore safely
      3. ``existing_client`` -> match CRM deal and flag warm follow-up
      4. ``after_hours`` -> queue callback for working hours
      5. ``sales`` -> capture lead message (no pricing commitment)
      6. ``general`` -> answer FAQ / take a note
    """
    from .agents import check_escalation
    from .brand_profile import load_brand_profile

    text = " ".join(str(message or "").split())
    who = (caller or "").strip()
    bp = load_brand_profile()
    hours = bp.get("working_hours") or "09:00-18:00"

    esc, reason = check_escalation(text)
    if esc:
        return {
            "rule": "emergency",
            "lane": "escalate",
            "action": "alert_human",
            "reply": f"I'm flagging this for immediate human attention. {reason}",
        }
    if _SPAM_RE.search(text):
        return {
            "rule": "spam",
            "lane": "auto",
            "action": "block",
            "reply": "Filtered as spam — no follow-up queued.",
        }
    if who and deals:
        needle = who.lower()
        for d in deals:
            hay = " ".join(str(d.get(k) or "") for k in ("client", "company", "name", "contact")).lower()
            if needle in hay:
                return {
                    "rule": "existing_client",
                    "lane": "approval",
                    "action": "notify_owner_with_crm",
                    "matched_deal": d,
                    "reply": f"Welcome back, {who}. I've pulled your record and alerted the team to follow up.",
                }
    if is_after_hours:
        return {
            "rule": "after_hours",
            "lane": "auto",
            "action": "queue_callback",
            "reply": f"We're currently outside working hours ({hours}). I've logged your message for the next opening.",
        }
    if _SALES_RE.search(text):
        return {
            "rule": "sales",
            "lane": "approval",
            "action": "log_lead_no_price",
            "reply": "Appreciate you reaching out — I've flagged this right at the top so the owner can come back to you directly with exact pricing and availability. What timeline are you aiming for so I can include that in the brief?",
        }
    return {
        "rule": "general",
        "lane": "auto",
        "action": "take_note",
        "reply": "Got all of that noted clearly — I'll make sure it lands right in front of the owner with full context. Is there a preferred time or number for them to get back to you?",
    }
