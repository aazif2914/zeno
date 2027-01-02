"""Meta Graph API for YOUR OWN Instagram business/creator account.

Official API only: reads profile/media and publishes content containers
for the account you own and token-authorized. Setup (one-time, ~15 min):
  1. developers.facebook.com -> create app (Business type)
  2. Link a professional Instagram account to a Facebook Page
  3. Add the Instagram Graph API product; permissions: instagram_basic
     (+ instagram_content_publish for posting — public use needs App Review;
     dev-mode tokens work for app-role accounts)
  4. Get a long-lived user token (Graph API Explorer -> fb_exchange_token)
  5. Put the token in the Keys Hub:  keys set meta <token>
  6. Put your IG business account id in config.json:
     "meta": {"ig_user_id": "1784...", "graph_version": "v22.0"}
Verify anytime with: instagram status
"""
from __future__ import annotations

import time

import requests

from .config import instagram_account_id, load_settings, resolve_key

GRAPH_BASE = "https://graph.facebook.com"
DEFAULT_VERSION = "v22.0"


def _version() -> str:
    cfg = load_settings()
    return str((cfg.get("meta") or {}).get("graph_version") or DEFAULT_VERSION)


def _ig_user_id() -> str:
    return instagram_account_id()


def configured() -> bool:
    return bool(resolve_key("meta") and _ig_user_id())


def status() -> dict:
    return {"configured": configured(),
            "has_token": bool(resolve_key("meta")),
            "ig_user_id": _ig_user_id() or "(unset)",
            "graph_version": _version()}


def _url(path: str) -> str:
    return f"{GRAPH_BASE}/{_version()}{path}"


def _params(extra: dict | None = None) -> dict:
    p = {"access_token": resolve_key("meta")}
    if extra:
        p.update(extra)
    return p


def _get(path: str, params: dict | None = None) -> dict:
    r = requests.get(_url(path), params=_params(params), timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"Meta Graph HTTP {r.status_code}: {r.text[:300]}")
    return r.json() or {}


def _post(path: str, params: dict) -> dict:
    r = requests.post(_url(path), params=_params(params), timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Meta Graph HTTP {r.status_code}: {r.text[:300]}")
    return r.json() or {}


def get_profile() -> dict:
    """Your own IG profile: username, followers, media count."""
    ig = _ig_user_id()
    if not ig:
        raise RuntimeError("meta.ig_user_id not set in config/config.json")
    data = _get(f"/{ig}", {"fields": "username,name,followers_count,media_count"})
    return {"id": data.get("id", ig), "username": data.get("username", ""),
            "name": data.get("name", ""),
            "followers": data.get("followers_count"),
            "media_count": data.get("media_count")}


def test_instagram_connection() -> dict:
    data = _get(f"/{_ig_user_id()}", {"fields": "id,username"})
    return {"ok": str(data.get("id")) == _ig_user_id() and bool(data.get("username"))}


def list_media(limit: int = 5) -> list[dict]:
    ig = _ig_user_id()
    if not ig:
        raise RuntimeError("meta.ig_user_id not set in config/config.json")
    data = _get(f"/{ig}/media", {"fields": "id,caption,permalink,media_type,timestamp",
                                  "limit": str(limit)})
    if not isinstance(data.get("data"), list) or any(not item.get("id") for item in data["data"]):
        raise ValueError("Instagram didn't return a valid media list.")
    out = []
    for item in data["data"]:
        out.append({"id": item.get("id", ""), "caption": (item.get("caption") or "")[:120],
                    "permalink": item.get("permalink", ""),
                    "media_type": item.get("media_type", ""),
                    "timestamp": item.get("timestamp", "")})
    return out


def engagement() -> list[dict]:
    data = _get(f"/{_ig_user_id()}/media", {
        "fields": "id,timestamp,like_count,comments_count", "limit": "5"
    })
    if not isinstance(data.get("data"), list):
        raise ValueError("Instagram engagement unavailable.")
    return data["data"][:5]


def test_token(token: str | None = None) -> bool:
    tok = token or resolve_key("meta")
    if not tok:
        return False
    try:
        r = requests.get(_url("/me"), params={"access_token": tok}, timeout=20)
        return r.status_code < 400
    except Exception:
        return False


def _poll_container(container_id: str, tries: int = 6, delay_s: float = 10.0,
                    sleep=time.sleep) -> None:
    for _ in range(tries):
        data = _get(f"/{container_id}", {"fields": "status_code"})
        code = data.get("status_code", "")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"media container {code}")
        sleep(delay_s)
    raise RuntimeError("media container still processing after polling")


def publish_media(image_url: str | None = None, video_url: str | None = None,
                  caption: str = "", poll_delay_s: float = 10.0,
                  sleep=time.sleep) -> dict:
    """Create a content container and publish it to YOUR account.

    Caller must hold an approved approval (kind=post_social) — this module
    never publishes on its own initiative.
    """
    ig = _ig_user_id()
    if not ig:
        raise RuntimeError("meta.ig_user_id not set in config/config.json")
    if video_url:
        params = {"media_type": "REELS", "video_url": video_url, "caption": caption}
    elif image_url:
        params = {"image_url": image_url, "caption": caption}
    else:
        raise RuntimeError("publish_media needs image_url or video_url")
    created = _post(f"/{ig}/media", params)
    container_id = created.get("id", "")
    if not container_id:
        raise RuntimeError(f"container creation returned no id: {created}")
    if video_url:
        _poll_container(container_id, delay_s=poll_delay_s, sleep=sleep)
    published = _post(f"/{ig}/media_publish", {"creation_id": container_id})
    media_id = published.get("id", "")
    permalink = ""
    if media_id:
        try:
            permalink = _get(f"/{media_id}", {"fields": "permalink"}).get("permalink", "")
        except Exception:
            permalink = ""
    return {"id": media_id, "permalink": permalink, "container_id": container_id}


CONNECT_STEPS = """Connect YOUR Instagram business account (official Meta API):
1. developers.facebook.com -> My Apps -> Create App (Business type)
2. Instagram professional account linked to a Facebook Page
3. Add product: Instagram Graph API (permissions: instagram_basic,
   instagram_content_publish for posting — App Review needed for public use)
4. Graph API Explorer: generate a user token, exchange it for a long-lived
   token (60 days) with your App Secret
5. keys set meta <long-lived-token>
6. config/config.json -> "meta": {"ig_user_id": "<YOUR-IG-BUSINESS-ID>"}
   (find it via /me/accounts -> instagram_business_account.id)
7. Verify: instagram status"""
