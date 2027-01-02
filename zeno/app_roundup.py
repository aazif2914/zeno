"""Interactive multi-app reads. Resolve all clauses before starting any checks."""
from collections import OrderedDict
from functools import partial
import re
import threading
import time

from . import app_briefing, order_day, personal_day
from .app_conversation import normalize
from .assistant_router import canonical
from .mail_conversation import MailConversation, result

_MAIL = {
    "mail.list":"Check my inbox",
    "mail.unread":"Show unread mail",
    "mail.priority":"Check important mail",
}
_LABELS = {**_MAIL, "orders.today":"Today's sales", "orders.yesterday":"Yesterday's sales",
           "woocommerce.unpaid":"Orders awaiting payment",
           "local.reminders":"Reminders", "local.today":"My day"}
_RETRY = {"retry failed checks","retry the failed checks","try the failed ones again"}
_JOIN = re.compile(r"(?:,\s*(?:and\s+|then\s+)?|\s+(?:and then|and|then|plus|as well as)\s+)",re.I)
_ACTION = re.compile(r"\b(?:send|forward|reply|delete|pay|place|refund|publish|post to|buy|execute|approve|cancel|change|update|remove|mark|turn|run|restart|draft)\b")


def _key(part):
    period=order_day.match(part)
    if period:
        return "orders."+period
    line=normalize(canonical(part)).casefold()
    if re.fullmatch(r"(?:(?:check|read|show|list|get|fetch)(?: me)? )?(?:(?:my|the|new|recent|latest|unread) )*(?:inbox|gmail|emails?|mail)",line):
        return "mail.unread" if re.search(r"\b(?:new|unread)\b",line) else "mail.list"
    if line in ("unpaid orders","orders awaiting payment","orders pending payment"):
        return "woocommerce.unpaid"
    if line in ("show unread mail","unread emails","unread mail","unread messages","my unread emails","check unread mail","show my unread emails"):
        return "mail.unread"
    if line in ("check important mail","urgent emails","priority mail","important emails","urgent mail"):
        return "mail.priority"
    if line in ("pending orders","my pending orders"):
        # Pending payment and awaiting dispatch are different states in WooCommerce.
        return None
    if line in ("instagram dms","my instagram dms","insta dms"):
        return "instagram.threads"
    key=personal_day._step(line)
    return "mail.list" if key=="gmail.unread" else key


def _label(key):
    return _LABELS[key] if key in _LABELS else personal_day._label(key)


def _run(key):
    if key.startswith("orders."):
        return order_day.for_period(key.partition(".")[2])
    if key in _MAIL:
        # A late provider response must never change a live thread's selected email.
        return MailConversation().handle(_MAIL[key],0)
    if key in ("local.reminders","local.today"):
        return personal_day.day(key=="local.reminders")
    if key=="woocommerce.unpaid":
        return order_day.unpaid()
    entry=personal_day._READERS[key]
    view=entry.handler(entry.op,"")
    return result("\n".join([view.summary,*view.rows[:10]]),spoken=view.summary,
                  operation=key,count=view.count)


def parse(text):
    line=normalize(text).casefold().replace("’","'")
    if not line or len(line)>420:
        return None
    period=order_day.match(line)
    if period:
        return ("orders."+period,)
    if re.fullmatch(r"(?:show|check|list|read)(?: me)? (?:my |the )?(?:unpaid orders|orders (?:awaiting|pending) payment)",line):
        return ("woocommerce.unpaid",)
    if line in _RETRY:
        return ()
    if not re.match(r"^(?:check|show|list|read|give|tell|review|what|who|how|do i|is there|have i|look at|catch me up|go through)\b",line):
        return None
    if not _JOIN.search(line) or re.search(r"\b(?:don'?t|not|never|if|unless|instead|except|without)\b",line):
        return None
    parts=_JOIN.split(line)
    # The entire priority query can include "and tell me what's urgent".
    if canonical(line)=="Check important mail":
        return None
    first=_key(parts[0])
    if not first:
        return None
    if _ACTION.search(line):
        return "mixed"
    if not 2<=len(parts)<=4 or any(not p for p in parts):
        return "unclear"
    keys=[first,*(_key(p) for p in parts[1:])]
    if None in keys or len(set(keys))!=len(keys):
        return "unclear"
    return tuple(keys)


class Roundups:
    def __init__(self):
        self.lock=threading.Lock()
        self.pending=OrderedDict()

    def handle(self,text,thread):
        plan=parse(text)
        if plan is None:
            return None
        def message(text,status="clarify"):
            return result(text,status,operation="apps.roundup")
        if plan=="mixed":
            return message("I haven't run anything. Ask for the checks first, then request the change separately for review.")
        if plan=="unclear":
            return message("I haven't checked anything yet. Does pending mean awaiting payment or ready for dispatch? Say ‘unpaid orders’ or ‘processing orders’." if "pending orders" in text.casefold() else
                           "I haven't run any checks. Try “Check my inbox, show my processing orders and list Instagram conversations”.")
        with self.lock:
            previous=self.pending.pop(thread,None)
        if not plan:
            if not previous or time.monotonic()>=previous[0]:
                return message("There are no recent failed checks to retry in this conversation.")
            plan=previous[1]
        data,errors=app_briefing.collect({key:partial(_run,key) for key in plan})
        rows,spoken,checks,retry=[],[],[],[]
        for key in plan:
            reply=data.get(key)
            if reply is None:
                reply=result(errors.get(key,"Unavailable. Check Apps."),"failed",operation=key)
            state=reply.status
            label=_label(key)
            checks.append(dict(operation=key,status=state,items=reply.trace["items"]))
            rows.append(f"{label} · {state}\n{str(reply)[:1800]}")
            if state in ("failed","clarify"):
                spoken.append(label+" needs attention.")
            else:
                spoken.append(reply.spoken)
            if state!="done":
                retry.append(key)
        if retry:
            # Keep identifiers alone, never provider content, account names, or secrets.
            with self.lock:
                self.pending[thread]=(time.monotonic()+300,tuple(retry))
                while len(self.pending)>32:
                    self.pending.popitem(last=False)
            rows.append("Say “retry failed checks” within five minutes to rerun only the unfinished views.")
        complete=len(plan)-len(retry)
        state="done" if not retry else "partial" if any(c["status"] in ("done","partial") for c in checks) else "failed"
        if len(plan)==1 and plan[0]=="woocommerce.unpaid":
            operation=plan[0]
            state=checks[0]["status"]
        elif len(plan)==1 and plan[0].startswith("orders."):
            state=checks[0]["status"]
            operation="woocommerce.sales_day"
        else:
            operation="apps.roundup"
        answer=result("\n\n".join(rows),state,spoken=" ".join(spoken),operation=operation,count=complete)
        answer.trace["checks"]=checks
        return answer
