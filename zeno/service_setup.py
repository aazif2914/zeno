"""Shared, redacted connection checks for the local dashboard."""
from __future__ import annotations

import importlib.util
import re
import time
from urllib.parse import urlsplit

from . import broker, discord_bot, ecommerce, gmail, meta_api, phone, smarthome, spotify
from . import google_workspace
from .config import clear_connection_fields, instagram_account_id, load_settings, resolve_key, save_connection_fields

_results: dict[str, tuple[float, dict]] = {}


# Only these fields may be written through the connection form. The value
# identifies fields that can be shown back in the local dashboard.
FORMS = {
    "workspace": ("google_workspace", {"token": False}),
    "discord": ("discord", {"token": False, "owner_ids": True}),
    "instagram": ("instagram", {"token": False, "ig_user_id": True}),
    "spotify": ("spotify", {"client_id": True, "client_secret": False, "access_token": False}),
    "smart_home": ("smarthome", {"base_url": True, "token": False}),
    "gmail": ("gmail", {"username": True, "password": False}),
    "broker": ("broker", {"api_key_id": False, "api_secret_key": False}),
    "woocommerce": ("store", {"site_url": True, "consumer_key": False, "consumer_secret": False}),
}


def setup_fields(service: str) -> dict:
    if service == "workspace":
        return {"token": {"saved": google_workspace.status()["configured"]}}
    section, names = FORMS[service]
    saved = load_settings().get(section) or {}
    if service == "instagram":
        saved = {"ig_user_id": instagram_account_id(), "token": bool(resolve_key("meta"))}
    fields = {}
    for key, public in names.items():
        value = saved.get(key)
        if key == "owner_ids":
            value = ", ".join(str(item) for item in value if str(item).isdigit()) if isinstance(value, list) else ""
        fields[key] = {"value": str(value or "")} if public else {"saved": bool(value)}
    return fields


def save_setup(service: str, fields: dict) -> dict:
    section, allowed = FORMS[service]
    if not isinstance(fields, dict) or any(key not in allowed for key in fields):
        raise ValueError("Check the connection fields and try again.")
    values = {}
    for key, value in fields.items():
        if not isinstance(value, str) or len(value) > 4096:
            raise ValueError("A connection field has an invalid value.")
        value = value.strip()
        if not value:
            continue
        if key == "owner_ids":
            value = list(dict.fromkeys(re.split(r"[,\s]+", value)))
            if len(value) > 20 or any(not re.fullmatch(r"[0-9]{15,22}", user) for user in value):
                raise ValueError("Enter Discord user IDs separated by commas or spaces.")
        elif key == "ig_user_id" and not re.fullmatch(r"[0-9]{5,25}", value):
            raise ValueError("Enter the numeric Instagram account ID.")
        elif key in ("site_url", "base_url"):
            url = urlsplit(value)
            if (url.scheme not in ("http", "https") or not url.hostname or
                    url.username or url.password or url.query or url.fragment):
                raise ValueError("Enter an HTTP or HTTPS address without credentials or query parameters.")
            value = value.rstrip("/")
        values[key] = value
    if not values:
        raise ValueError("Enter at least one field to save.")
    if service == "workspace":
        google_workspace.set_token(values["token"])
    else:
        save_connection_fields(section, values)
    _results.pop(service, None)
    return statuses()[service]


def clear_setup(service: str) -> dict:
    section, fields = FORMS[service]
    if service == "workspace":
        google_workspace.set_token("")
    else:
        clear_connection_fields(section, tuple(fields))
    _results.pop(service, None)
    return statuses()[service]


def android_check() -> dict:
    if not phone.adb_path():
        return {"state": "Dependency missing", "detail": "Install Android platform-tools.", "devices": []}
    try:
        code, output = phone._adb(["devices"], timeout=4)
    except (OSError, TimeoutError, phone.subprocess.TimeoutExpired):
        code, output = -1, ""
    devices = [{"serial": serial, "state": state} for serial, state in
               re.findall(r"(?m)^([^\s]+)\t(device|unauthorized|offline)\s*$", output)]
    if code:
        state, detail = "Unreachable", "ADB did not respond."
    elif any(device["state"] == "device" for device in devices):
        state, detail = "Connected", "An authorized Android device is available."
    elif any(device["state"] == "unauthorized" for device in devices):
        state, detail = "Authorization required", "Unlock your phone and accept its USB debugging prompt."
    elif devices:
        state, detail = "Unreachable", "Reconnect your Android device."
    else:
        state, detail = "Needs setup", "Connect an Android device with USB debugging enabled."
    return {"state": state, "detail": detail, "devices": devices}


def _tuya_entries():
    return [dev for dev in smarthome.tuya_devices() if dev.get("ip") and dev.get("key")]


def statuses() -> dict:
    settings = {
        "workspace": google_workspace.status(),
        "smart_home": smarthome.home_status(),
        "spotify": spotify.spotify_status(),
        "discord": discord_bot.discord_status(),
        "instagram": {"configured": meta_api.configured()},
        "broker": broker.broker_status(),
        "gmail": gmail.gmail_status(),
        "woocommerce": ecommerce.store_connection(),
        "tuya": {"configured": bool(_tuya_entries())},
    }
    data = {}
    for key, setting in settings.items():
        configured = bool(setting.get("configured"))
        state = "Unverified" if configured else "Needs setup"
        detail = ""
        if key == "instagram" and not configured:
            detail = "Add a Meta access token and the numeric Instagram account ID."
        elif key == "discord" and not configured:
            detail = "Add a bot token from Discord’s Developer Portal."
        if configured and key == "tuya" and importlib.util.find_spec("tinytuya") is None:
            state, detail = "Dependency missing", "Install the optional tinytuya package."
        elif configured and key == "discord" and not setting.get("installed"):
            state, detail = "Dependency missing", "Install discord.py to run the bot."
        cached = _results.get(key)
        if (state == "Unverified" or (configured and key == "discord")) and cached and time.monotonic() - cached[0] < 300:
            state, detail = cached[1]["state"], cached[1]["detail"]
        data[key] = {"configured": configured, "state": state, "detail": detail}
        if key == "spotify":
            data[key]["user_token_saved"] = bool(setting.get("playback_ready"))
        if key == "discord":
            data[key]["runtime"] = setting.get("runtime", "Stopped")
    cached_phone = _results.get("android")
    data["android"] = (cached_phone[1] if cached_phone and time.monotonic() - cached_phone[0] < 30 else
                       {"state": "Unverified", "detail": "Test to check for an authorized phone."} if phone.adb_path() else
                       {"state": "Dependency missing", "detail": "Install Android platform-tools."})
    return data


def _tuya_probe() -> dict:
    import tinytuya

    for entry in _tuya_entries():
        device = tinytuya.Device(str(entry["id"]), entry["ip"], entry["key"])
        device.set_socketTimeout(3)
        result = device.status()
        if not isinstance(result, dict) or not isinstance(result.get("dps"), dict):
            return {"ok": False, "detail": "Unable to read Tuya device state."}
    return {"ok": True}


def _woocommerce_probe() -> dict:
    return {"ok": isinstance(ecommerce.woo_request("products?per_page=1"), list)}


def _workspace_probe():
    # Verify permissions separately, without requesting file names or event titles.
    checked = []
    denied = []
    for name, (endpoint, _) in google_workspace._ENDPOINTS.items():
        size = "pageSize" if name == "drive" else "maxResults"
        try:
            result = google_workspace._request("GET", endpoint, params={size: 1, "fields": "resultSizeEstimate" if name == "gmail" else "kind"})
            if isinstance(result, dict) and (result.get("kind") or (name == "gmail" and "resultSizeEstimate" in result)):
                checked.append(name)
            else:
                denied.append(name)
        except Exception:
            denied.append(name)
    if not checked:
        return {"ok": False, "detail": "No Google access verified."}
    detail = "Verified " + ", ".join(checked) + "."
    if denied:
        detail += " Unverified " + ", ".join(denied) + "."
    return {"ok": True, "detail": detail}


def probe(service: str) -> dict | None:
    if service == "android":
        result = android_check()
        _results[service] = time.monotonic(), result
        return result
    probes = {
        "workspace": _workspace_probe,
        "smart_home": smarthome.list_entities,
        "spotify": lambda: spotify.search_tracks("test", limit=1),
        "discord": discord_bot.test_discord_connection,
        "instagram": meta_api.test_instagram_connection,
        "broker": broker.test_broker_connection,
        "gmail": lambda: gmail.inbox(limit=1),
        "woocommerce": _woocommerce_probe,
        "tuya": _tuya_probe,
    }
    if service not in probes:
        return None
    before = statuses()[service]
    if before["state"] == "Needs setup" or (before["state"] == "Dependency missing" and service != "discord"):
        return before
    try:
        checked = probes[service]()
    except Exception as error:
        checked = {"ok": False, "detail": str(error)}
    if checked.get("ok"):
        state, detail = "Connected", "Read-only check passed."
        if service == "workspace":
            detail = checked["detail"]
        if service == "gmail":
            detail = "Inbox read verified. Ask 'check my inbox'. Manage alerts in Inbox."
        if service == "discord":
            where = discord_bot.discord_status()
            detail = "Discord accepted the bot token. The bot has not been started by this test."
            if not where["installed"]:
                state, detail = "Dependency missing", "Token verified. Install discord.py to start the bot."
        if service == "spotify":
            detail = "Catalog access verified. Playback requires a user access token."
    elif re.search(r"HTTP(?: Error)? (?:401|403)\b|authenticat|invalid credential|login failed",
                   str(checked.get("detail", "")), re.I):
        state, detail = "Authorization required", "Check your credentials and permissions."
    else:
        state, detail = "Unreachable", "The read-only check failed. Check the service and try again."
    result = {"configured": True, "state": state, "detail": detail}
    _results[service] = time.monotonic(), result
    return result
