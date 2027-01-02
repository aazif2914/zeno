"""Smart home via Home Assistant REST (lights, switches, climate, media).

Config: `smarthome` block in config/config.json
({"base_url": "http://homeassistant.local:8123", "token": "..."}) or
HOMEASSISTANT_URL / HOMEASSISTANT_TOKEN env vars. Without config, every
function returns an honest not-configured detail.
"""
from __future__ import annotations

import os

import requests

from .config import load_settings

_DEVICE_DOMAINS = ("light", "switch", "climate", "fan", "media_player", "cover", "lock")


def _cfg() -> dict:
    cfg = load_settings().get("smarthome") or {}
    return {
        "base_url": (cfg.get("base_url") or os.environ.get("HOMEASSISTANT_URL") or "").rstrip("/"),
        "token": cfg.get("token") or os.environ.get("HOMEASSISTANT_TOKEN") or "",
    }


def _headers(cfg: dict) -> dict:
    return {"Authorization": f"Bearer {cfg['token']}", "Content-Type": "application/json"}


def home_status() -> dict:
    cfg = _cfg()
    return {"configured": bool(cfg["base_url"] and cfg["token"]),
            "base_url": cfg["base_url"] or None,
            "detail": "Home Assistant connected configuration present" if cfg["base_url"] and cfg["token"]
                      else "not configured — set smarthome.base_url/token in config/config.json"}


def list_entities(*, config=None, limit=50) -> dict:
    cfg = _cfg() if config is None else config
    if not (cfg["base_url"] and cfg["token"]):
        return {"ok": False, "detail": home_status()["detail"]}
    r = requests.get(f"{cfg['base_url']}/api/states", headers=_headers(cfg), timeout=30)
    if r.status_code >= 400:
        return {"ok": False, "detail": f"Home Assistant HTTP {r.status_code}: {r.text[:200]}"}
    entities = []
    states = r.json()
    if not isinstance(states, list):
        return {"ok": False, "detail": "Home Assistant returned invalid device data."}
    for s in states:
        eid = s.get("entity_id") or ""
        if eid.split(".")[0] in _DEVICE_DOMAINS:
            entities.append({"entity_id": eid, "state": s.get("state"),
                             "name": (s.get("attributes") or {}).get("friendly_name", eid)})
    return {"ok": True, "entities": entities[:limit]}


def tuya_devices() -> list[dict]:
    cfg = load_settings().get("smarthome") or {}
    return [d for d in (cfg.get("tuya_devices") or []) if isinstance(d, dict) and d.get("id")]


def tuya_set(device_id: str, on: bool, *, entries=None) -> dict:
    """Tuya LAN control via tinytuya (optional dependency)."""
    devices = {str(d["id"]): d for d in (tuya_devices() if entries is None else entries)}
    dev = devices.get(device_id)
    if dev is None:
        return {"ok": False, "detail": f"unknown Tuya device {device_id} (configure smarthome.tuya_devices)"}
    try:
        import tinytuya  # type: ignore
    except ImportError:
        return {"ok": False, "detail": "tinytuya not installed — pip install tinytuya"}
    try:
        device = tinytuya.Device(str(dev["id"]), dev.get("ip", ""), str(dev.get("key") or ""))
        result = device.set_status(on)
        if not isinstance(result, dict) or result.get("Error") or result.get("Err") or not result:
            return {"ok": False, "detail": "Tuya did not confirm the requested state change."}
        return {"ok": True, "device": device_id, "on": bool(on)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"Tuya control failed: {str(e)[:250]}"}


def call_service(entity_id: str, action: str, *, config=None) -> dict:
    cfg = _cfg() if config is None else config
    if not (cfg["base_url"] and cfg["token"]):
        return {"ok": False, "detail": home_status()["detail"]}
    eid = (entity_id or "").strip()
    domain = eid.split(".")[0] if "." in eid else ""
    service = (action or "").lower()
    if domain not in _DEVICE_DOMAINS or service not in ("on", "off", "toggle"):
        return {"ok": False, "detail": "usage: home on|off <light.living_room> (entity id with domain)"}
    method = "toggle" if service == "toggle" else "turn_" + service
    r = requests.post(f"{cfg['base_url']}/api/services/{domain}/{method}",
                      json={"entity_id": eid}, headers=_headers(cfg), timeout=30, allow_redirects=False)
    if not 200 <= r.status_code < 300:
        return {"ok": False, "detail": f"Home Assistant HTTP {r.status_code}: {r.text[:200]}"}
    return {"ok": True, "entity_id": eid, "service": method}
