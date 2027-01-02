"""Spotify: catalog search always (with an app token), playback when a
user token is configured (`spotify.access_token` in config.json or
SPOTIFY_ACCESS_TOKEN). Graceful detail instead of fake success.
"""
from __future__ import annotations

import os

import requests

from .config import load_settings

_API = "https://api.spotify.com/v1"


def _cfg() -> dict:
    cfg = load_settings().get("spotify") or {}
    return {
        "access_token": cfg.get("access_token") or os.environ.get("SPOTIFY_ACCESS_TOKEN") or "",
        "client_id": cfg.get("client_id") or os.environ.get("SPOTIFY_CLIENT_ID") or "",
        "client_secret": cfg.get("client_secret") or os.environ.get("SPOTIFY_CLIENT_SECRET") or "",
    }


def _app_token(cfg: dict) -> str:
    if cfg["access_token"]:
        return cfg["access_token"]
    if not (cfg["client_id"] and cfg["client_secret"]):
        return ""
    r = requests.post("https://accounts.spotify.com/api/token",
                      data={"grant_type": "client_credentials",
                            "client_id": cfg["client_id"], "client_secret": cfg["client_secret"]},
                      timeout=30)
    r.raise_for_status()
    return (r.json() or {}).get("access_token") or ""


def spotify_status() -> dict:
    cfg = _cfg()
    return {"configured": bool(cfg["access_token"] or (cfg["client_id"] and cfg["client_secret"])),
            "playback_ready": bool(cfg["access_token"]),
            "detail": ("user token ready" if cfg["access_token"]
                       else "search ready with app token; playback needs a user access_token"
                       if cfg["client_id"] else "not configured — set spotify.client_id/secret "
                       "or spotify.access_token in config/config.json")}


def search_tracks(query: str, limit: int = 5) -> dict:
    cfg = _cfg()
    try:
        token = _app_token(cfg)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"Spotify token failed: {str(e)[:200]}"}
    if not token:
        return {"ok": False, "detail": "Spotify not configured — set spotify.client_id/secret in config/config.json"}
    r = requests.get(f"{_API}/search", params={"q": query, "type": "track", "limit": limit},
                     headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if r.status_code >= 400:
        return {"ok": False, "detail": f"Spotify HTTP {r.status_code}: {r.text[:200]}"}
    items = ((r.json() or {}).get("tracks") or {}).get("items")
    if not isinstance(items, list):
        return {"ok": False, "detail": "Spotify did not return track results."}
    tracks = [{"name": t.get("name"), "artist": ", ".join(a.get("name", "") for a in t.get("artists") or []),
               "uri": t.get("uri"), "preview_url": t.get("preview_url")} for t in items]
    return {"ok": True, "tracks": tracks}


def _player(method: str, path: str, cfg: dict, **kw) -> dict:
    if not cfg["access_token"]:
        return {"ok": False, "detail": "playback needs a user access_token (spotify.access_token)"}
    import requests as _rq

    r = _rq.request(method, f"{_API}{path}",
                    headers={"Authorization": f"Bearer {cfg['access_token']}",
                             "Content-Type": "application/json"}, timeout=30, **kw)
    if r.status_code >= 400:
        return {"ok": False, "detail": f"Spotify HTTP {r.status_code}: {r.text[:200]}"}
    return {"ok": True, "status": r.status_code}


def queue_track(uri: str) -> dict:
    return _player("POST", "/me/player/queue", _cfg(), params={"uri": uri})


def set_volume(level: int) -> dict:
    level = max(0, min(100, int(level)))
    r = _player("PUT", "/me/player/volume", _cfg(), params={"volume_percent": level})
    return {**r, "level": level}


def player_devices() -> dict:
    cfg = _cfg()
    if not cfg["access_token"]:
        return {"ok": False, "detail": "device list needs a user access_token (spotify.access_token)"}
    r = requests.get(f"{_API}/me/player/devices",
                     headers={"Authorization": f"Bearer {cfg['access_token']}"}, timeout=30)
    if r.status_code >= 400:
        return {"ok": False, "detail": f"Spotify HTTP {r.status_code}: {r.text[:200]}"}
    devices = (r.json() or {}).get("devices")
    if not isinstance(devices, list):
        return {"ok": False, "detail": "Spotify did not return player information."}
    return {"ok": True, "devices": devices}


def play_uri(uri: str) -> dict:
    cfg = _cfg()
    if not cfg["access_token"]:
        return {"ok": False, "detail": "playback needs a user access_token (spotify.access_token) — "
                                       "app tokens can search but cannot control devices"}
    r = requests.put(f"{_API}/me/player/play", json={"uris": [uri]},
                     headers={"Authorization": f"Bearer {cfg['access_token']}",
                              "Content-Type": "application/json"}, timeout=30)
    if r.status_code >= 400:
        return {"ok": False, "detail": f"Spotify HTTP {r.status_code}: {r.text[:200]}"}
    return {"ok": True, "playing": uri}
