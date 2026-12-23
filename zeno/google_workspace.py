"""Least-scope Google Workspace reads and explicitly approved Gmail drafts."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from email.message import EmailMessage
import json
import os
import re
import tempfile

import requests

from . import config
from .private_text import mask_secrets

_ENDPOINTS = {
    "calendar": ("https://www.googleapis.com/calendar/v3/calendars/primary/events", "items"),
    "drive": ("https://www.googleapis.com/drive/v3/files", "files"),
    "tasks": ("https://tasks.googleapis.com/tasks/v1/lists/@default/tasks", "items"),
    "gmail": ("https://gmail.googleapis.com/gmail/v1/users/me/messages", "messages"),
}
_DRAFTS = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
_TOKEN_FILE = "google_workspace_token.json"


def _token() -> str:
    return str(config._read_json(config.CONFIG_DIR / _TOKEN_FILE).get("token")
               or os.getenv("GOOGLE_WORKSPACE_ACCESS_TOKEN", "")).strip()


def status() -> dict:
    return {"configured": bool(_token()), "services": list(_ENDPOINTS)}


@config._mutates_settings
def set_token(value: str) -> None:
    if not isinstance(value,str) or (value and not re.fullmatch(r"[!-~]{20,4000}",value)):
        raise ValueError("Enter a Google OAuth access token.")
    config.CONFIG_DIR.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=config.CONFIG_DIR,delete=False) as output:
        path=output.name
        json.dump({"token":value},output)
    try:
        os.replace(path,config.CONFIG_DIR/_TOKEN_FILE)
    finally:
        if os.path.exists(path):
            os.unlink(path)


def _request(method: str, url: str, **kwargs) -> dict:
    token=_token()
    if not token:
        raise ValueError("Add a Google Workspace OAuth access token first.")
    with requests.Session() as session:
        session.trust_env=False
        reply=session.request(method,url,headers={"Authorization":"Bearer "+token},
                              timeout=(4,10),allow_redirects=False,**kwargs)
    if reply.status_code in (401,403):
        raise ValueError("Google rejected the token or scope. Check the account permissions and refresh the token.")
    if not 200 <= reply.status_code < 300:
        raise ValueError("Google Workspace returned HTTP "+str(reply.status_code)+".")
    return reply.json()


def list_items(service: str) -> dict:
    if service not in _ENDPOINTS:
        raise ValueError("Choose a Google Workspace service.")
    url, field = _ENDPOINTS[service]
    params = {
        "calendar":{"maxResults":10,"singleEvents":"true","orderBy":"startTime",
                    "timeMin":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
                    "fields":"items(summary,start),nextPageToken"},
        "drive":{"pageSize":10,"q":"trashed=false","orderBy":"modifiedTime desc",
                 "fields":"files(name,mimeType,modifiedTime),nextPageToken"},
        "tasks":{"maxResults":10,"showCompleted":"false","fields":"items(title,due),nextPageToken"},
        "gmail":{"maxResults":5,"labelIds":"INBOX"},
    }[service]
    result = _request("GET", url, params=params)
    rows=[]
    for item in result.get(field,[])[:10]:
        if service=="calendar":
            start=item.get("start",{})
            rows.append((item.get("summary","Untitled event"),start.get("dateTime") or start.get("date","")))
        elif service=="drive":
            rows.append((item.get("name","Untitled file"),item.get("modifiedTime","")))
        elif service=="tasks":
            rows.append((item.get("title","Untitled task"),item.get("due","")))
        else:
            message_id=str(item.get("id") or "")
            if not re.fullmatch(r"[0-9a-zA-Z_-]{1,120}",message_id):
                continue
            message = _request("GET",url+"/"+message_id,params={"format":"metadata",
                "metadataHeaders":["Subject","From","Date"]})
            headers={h["name"].lower():h["value"] for h in message.get("payload",{}).get("headers",[])}
            rows.append((headers.get("subject","No subject"), headers.get("from","")))
    return {"ok":True,"items":[{"title":mask_secrets(str(title))[:200],"detail":mask_secrets(str(detail))[:220]}
                               for title,detail in rows],"more":bool(result.get("nextPageToken"))}


def checked_draft(body: dict) -> dict:
    recipient, subject, message = [body.get(key) for key in ("to","subject","message")]
    if (not all(isinstance(value,str) for value in (recipient,subject,message))
            or not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+",recipient)
            or not 1<=len(subject.strip())<=160 or any(c in subject for c in "\r\n")
            or not 1<=len(message.strip())<=8000):
        raise ValueError("Enter one recipient, a short subject, and a message.")
    if any(mask_secrets(value)!=value or (_token() and _token() in value)
           for value in (recipient,subject,message)):
        raise ValueError("Remove credentials or one-time codes from the draft.")
    return {"to":recipient,"subject":subject.strip(),"message":message.strip()}


def create_draft(body: dict) -> str:
    value=checked_draft(body)
    mail=EmailMessage()
    mail["To"],mail["Subject"]=value["to"],value["subject"]
    mail.set_content(value["message"])
    raw=base64.urlsafe_b64encode(mail.as_bytes()).decode("ascii")
    response=_request("POST",_DRAFTS,json={"message":{"raw":raw}})
    if not response.get("id"):
        raise ValueError("Google did not confirm draft creation.")
    return "Gmail draft created. Open Drafts in Gmail to review it."

