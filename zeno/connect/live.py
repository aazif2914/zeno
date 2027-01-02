"""Session-scoped phone approvals and local-only, turn-based calls."""
import secrets
import threading
import time

from .protocol import build
from ..private_text import mask_secrets
from ..conversation import private_input


class LiveConnect:
    def __init__(self, brain, gateway):
        self.brain = brain
        self.gateway = gateway
        self.lock = threading.RLock()
        self.owner = ""
        self.offers = {}
        self.offer_connection = None
        self.turn = threading.Lock()
        self.session = None

    def grant(self, device_id):
        with self.lock:
            if device_id and (not self.gateway.tls or device_id not in self.gateway.conns
                              or not self.gateway.registry.get(device_id)):
                raise ValueError("Pair and connect this phone securely first.")
            self.owner = device_id
            self.offers.clear()
            self.offer_connection = None
            self.session = None

    def ring(self):
        with self.lock:
            return bool(self.owner and self.gateway.registry.get(self.owner) and
                        self.gateway.push(self.owner, build("ring", {"text": "Zeno wants to talk"})))

    def _authorized(self, conn):
        return (self.owner and self.owner == conn.device["id"]
                and self.gateway.conns.get(self.owner) is conn
                and self.gateway.registry.get(self.owner))

    def _inbox(self):
        from ..workstation import due_reminders
        items, current = [], {}
        for row in self.brain.memory.pending_approvals()[:30]:
            key = str(row["id"])
            ticket, expiry, original = self.offers.get(key, ("", 0, None))
            if original != row or time.monotonic() >= expiry:
                ticket, expiry = secrets.token_urlsafe(24), time.monotonic() + 120
            current[key] = ticket, expiry, row
            detail = mask_secrets(str(row["detail"]))
            if row["kind"] in ("tool_draft","tool_install","tool_forget","skill_run","navigation_task", "invoice_sheet", "desktop_sequence") or detail != row["detail"] or private_input(detail):
                detail = "Private request. Review on the PC."
                current[key] = "", expiry, row
            elif len(detail) > 600:
                current[key] = "", expiry, row
            items.append({"id": key, "kind": row["kind"], "text": detail[:600],
                          "ticket": current[key][0]})
        self.offers = current
        reminders = [{"id": str(r["id"]), "text": ("Private reminder" if private_input(str(r["text"])) else mask_secrets(str(r["text"]))[:300])}
                     for r in due_reminders()[:20]]
        return {"enabled": True, "requests": items, "reminders": reminders}

    def receive(self, conn, kind, data):
        with self.lock:
            if not self._authorized(conn):
                conn.send(build("inbox", {"enabled": False}))
                return
            if self.offer_connection is not conn:
                self.offers.clear()
                self.session = None
                self.offer_connection = conn
            if kind == "inbox":
                conn.send(build("inbox", self._inbox()))
            elif kind == "decision":
                key = str(data.get("id", ""))
                offer = self.offers.get(key)
                answer = data.get("approve")
                if (not offer or type(answer) is not bool or time.monotonic() >= offer[1]
                        or not offer[0] or offer[0] != data.get("ticket")):
                    conn.send(build("notice", {"text": "Request expired. Review the updated inbox."}))
                    return
                del self.offers[key]
                aid = offer[2]["id"]
                ok = self.brain.memory.decide(aid, answer, expected=offer[2])
                if ok and answer:
                    threading.Thread(target=self._run, args=(aid, self.owner), daemon=True).start()
                conn.send(build("notice", {"text": ("Approved for execution." if answer else "Declined.")
                                           if ok else "Request changed or already decided."}))
                conn.send(build("inbox", self._inbox()))
            elif kind == "hangup":
                self.session = None
            elif kind == "call":
                self.session = (conn, [])
                box = self._inbox()
                n, m = len(box["requests"]), len(box["reminders"])
                intro = f"I'm here. You have {n} requests and {m} reminders due." if n or m else "I'm here. What's on your mind?"
                conn.send(build("voice", {"text": intro}))
            elif kind == "voice" and self.session and self.session[0] is conn:
                text = str(data.get("text") or "").strip()
                if not 0 < len(text) <= 1500 or private_input(text) or mask_secrets(text) != text:
                    conn.send(build("notice", {"text": "Keep private credentials out of calls."}))
                elif self.turn.acquire(False):
                    threading.Thread(target=self._reply, args=(self.session, text), daemon=True).start()
                else:
                    conn.send(build("notice", {"text": "Still finishing the previous turn."}))

    def _run(self, aid, device):
        try:
            self.brain._execute_approved(aid)
            state = self.brain.memory.get_approval(aid)["status"]
        except Exception:
            state = "execution interrupted, check the PC"
        with self.lock:
            if self.owner == device:
                self.gateway.push(device, build("notice", {"text": f"Request #{aid}: {state}"}))

    def _reply(self, session, text):
        conn, history = session
        try:
            from ..providers.ollama import call_ollama
            try:
                result = call_ollama(text, "You are Zeno on a private voice call. Reply warmly in two short sentences. "
                                     "You cannot run actions or approve requests by voice. Use the review buttons.",
                                     brief_voice=True, history=history[-6:])
                answer = mask_secrets(result["content"])[:900]
                history.extend([{"role":"user","content":text}, {"role":"assistant","content":answer}])
                del history[:-6]
            except Exception:
                answer = "I can't reach my local model. Check Ollama and Qwen on your PC."
            with self.lock:
                if self.session is session and self._authorized(conn):
                    conn.send(build("voice", {"text": answer}))
        finally:
            self.turn.release()
