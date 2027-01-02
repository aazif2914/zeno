"""Optional, explicitly selected cloud speech providers."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import tempfile
from threading import Lock
from time import monotonic
from urllib.parse import quote
import wave

import requests

from . import config
from .private_text import mask_secrets
from .providers.base import retry_after_seconds

KEYS = {"elevenlabs":"ELEVENLABS_API_KEY", "cartesia":"CARTESIA_API_KEY",
        "deepgram":"DEEPGRAM_API_KEY", "openai":"OPENAI_API_KEY"}
TTS = {"elevenlabs", "cartesia", "openai"}
STT = {"deepgram", "openai"}
STORE = "speech_connections.json"
_provider_locks = {provider: Lock() for provider in KEYS}
_limited_until: dict[str, float] = {}


def _settings() -> dict:
    return config._read_json(config.CONFIG_DIR / STORE)


def selected_provider(kind: str) -> str:
    if kind=="stt" and config.companion_settings().get("tamil_speech"):
        return ""
    return str(_settings().get(kind) or "")


def key_for(provider: str) -> str:
    value = str((_settings().get("keys") or {}).get(provider) or os.getenv(KEYS[provider], "")).strip()
    return value or (config.resolve_key("openai") if provider=="openai" else "")


def status() -> dict:
    settings = _settings()
    now = monotonic()
    return {"tts":settings.get("tts",""), "stt":settings.get("stt",""),
            "voice_ids":settings.get("voice_ids",{}),
            "configured":{provider:bool(key_for(provider)) for provider in KEYS},
            "cooldown":{provider:math.ceil(max(0, _limited_until.get(provider, 0) - now))
                        for provider in KEYS}}


def _write_settings(settings: dict) -> None:
    config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=config.CONFIG_DIR, delete=False) as output:
        path = Path(output.name)
        json.dump(settings, output)
    try:
        path.replace(config.CONFIG_DIR / STORE)
    finally:
        path.unlink(missing_ok=True)


@config._mutates_settings
def update(*, tts: str, stt: str, provider: str = "", key: str = "", voice_id: str = "") -> None:
    if tts not in TTS | {""} or stt not in STT | {""} or provider not in KEYS.keys() | {""}:
        raise ValueError("Choose a supported speech provider.")
    if key and (not provider or not re.fullmatch(r"[!-~]{8,1000}",key)):
        raise ValueError("Paste a valid provider key.")
    if voice_id and (provider not in TTS or not re.fullmatch(r"[\w-]{1,100}",voice_id)):
        raise ValueError("Use the voice ID supplied by your provider.")
    settings=_settings()
    settings.update(tts=tts, stt=stt)
    if key:
        settings.setdefault("keys",{})[provider]=key
    if provider in TTS and voice_id:
        settings.setdefault("voice_ids",{})[provider]=voice_id
    _write_settings(settings)


def _request(url, *, provider, headers, payload=None, files=None, data=None, params=None) -> requests.Response:
    lock = _provider_locks[provider]
    if not lock.acquire(blocking=False):
        raise ValueError("Speech provider is already in use.")
    try:
        if monotonic() < _limited_until.get(provider, 0):
            raise ValueError("Speech provider is in rate-limit cooldown.")
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(url, headers=headers, json=payload, files=files, data=data,
                                    params=params, timeout=(4, 15), allow_redirects=False)
        if response.status_code == 429:
            delay = retry_after_seconds(response.headers.get("Retry-After"))
            if delay is None or not math.isfinite(delay):
                delay = 60
            _limited_until[provider] = monotonic() + max(1, delay)
        if response.status_code != 200:
            raise ValueError(f"Speech provider returned HTTP {response.status_code}.")
        return response
    finally:
        lock.release()


def synthesize(text: str, out_wav: Path) -> str | None:
    from .voice import voice_is_local

    provider = _settings().get("tts", "")
    if voice_is_local() or provider not in TTS:
        return None
    key = key_for(provider)
    if not key:
        return None
    selected=(_settings().get("voice_ids") or {}).get(provider)
    text=mask_secrets(text)
    try:
        if provider=="elevenlabs" and selected:
            resp=_request("https://api.elevenlabs.io/v1/text-to-speech/"+quote(selected,safe=""),
                provider=provider, headers={"xi-api-key":key},params={"output_format":"pcm_24000"},
                payload={"text":text,"model_id":"eleven_multilingual_v2"})
            pcm=resp.content
            if not pcm or len(pcm)>12_000_000 or len(pcm)%2:
                return None
            with wave.open(str(out_wav),"wb") as result:
                result.setparams((1,2,24000,0,"NONE","not compressed"))
                result.writeframes(pcm)
        elif provider=="cartesia" and selected:
            resp=_request("https://api.cartesia.ai/tts/bytes",
                provider=provider, headers={"Authorization":"Bearer "+key,"Cartesia-Version":"2025-04-16"},
                payload={"transcript":text,"model_id":"sonic-3","voice":{"mode":"id","id":selected},
                         "output_format":{"container":"wav","encoding":"pcm_s16le","sample_rate":24000}})
            out_wav.write_bytes(resp.content)
        elif provider=="openai":
            resp=_request("https://api.openai.com/v1/audio/speech",provider=provider,
                headers={"Authorization":"Bearer "+key},
                payload={"input":text,"model":"gpt-4o-mini-tts","voice":selected or "alloy","response_format":"wav"})
            out_wav.write_bytes(resp.content)
        else:
            return None
        with wave.open(str(out_wav),"rb") as result:
            if not result.getnframes():
                return None
        return "cloud-"+provider
    except (requests.RequestException, OSError, ValueError, wave.Error, EOFError):
        return None


def transcribe(path: Path) -> dict | None:
    from .voice import voice_is_local

    provider=_settings().get("stt","")
    if voice_is_local() or provider not in STT:
        return None
    key=key_for(provider)
    if not key or path.stat().st_size > 5_000_000:
        return None
    try:
        if provider=="deepgram":
            resp=_request("https://api.deepgram.com/v1/listen",
                provider=provider, headers={"Authorization":"Token "+key,"Content-Type":"audio/wav"},
                params={"model":"nova-3","smart_format":"true"},data=path.read_bytes())
            text=resp.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
        else:
            with path.open("rb") as audio:
                resp=_request("https://api.openai.com/v1/audio/transcriptions",
                    provider=provider, headers={"Authorization":"Bearer "+key},data={"model":"whisper-1"},
                    files={"file":("speech.wav",audio,"audio/wav")})
            text=resp.json()["text"]
        return {"ok":True,"text":mask_secrets(text.strip()),"engine":"cloud-"+provider} if text.strip() else None
    except (requests.RequestException, OSError, ValueError, KeyError, IndexError, TypeError):
        return None

