"""Optional offline Tamil speech pack. UI language is independent of speech settings."""
import hashlib
import os
from pathlib import Path
import tempfile
import threading

from . import config

_VOICE = "ta_IN-rasa_female-medium.onnx"
_PIPER = "tinisoft/piper-ta_IN-rasa_female-medium/resolve/89e15edafc8b31e66ddf25f2adbe3bd3f20a9496/"
_WHISPER = "Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/"
_ASSETS = {
    _VOICE: (_PIPER, 63511037, "1befd7c4034429cecf3143d5eab4810b29833420aedb951bef4092779d074d59"),
    _VOICE+".json": (_PIPER, 7091, "e49a5f947bfe64bc232d9f900a163b3b771b812780fd8efe0d411a3d8f4b4ee2"),
    "asr/config.json": (_WHISPER, 2370, "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
    "asr/tokenizer.json": (_WHISPER, 2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    "asr/vocabulary.txt": (_WHISPER, 459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
    "asr/model.bin": (_WHISPER, 483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
}
_lock = threading.Lock()


def folder():
    return config.DATA_DIR / "tamil"


def voice_path():
    return folder() / _VOICE


def ready():
    try:
        return all((folder()/k).stat().st_size==v[1] for k,v in _ASSETS.items())
    except OSError:
        return False


def _valid(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest() == digest


def install():
    import requests
    if not _lock.acquire(blocking=False):
        raise ValueError("Tamil download already in progress.")
    try:
        with requests.Session() as session:
            session.trust_env = False
            for name,(base,size,digest) in _ASSETS.items():
                path = folder()/name
                if _valid(path,size,digest):
                    continue
                path.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=path.parent) as d:
                    part=Path(d)/"asset"
                    with session.get("https://huggingface.co/"+base+path.name,
                                     stream=True,timeout=(10,60)) as r, part.open("xb") as f:
                        r.raise_for_status()
                        for chunk in r.iter_content(262144):
                            if f.tell()+len(chunk)>size:
                                raise ValueError("Unexpected language pack file size.")
                            f.write(chunk)
                    if not _valid(part,size,digest):
                        raise ValueError("Tamil download incomplete or changed. Retry installation.")
                    os.replace(part,path)
    finally:
        _lock.release()
    return "Tamil voice and recognition models verified."


def select(active):
    if type(active) is not bool:
        raise ValueError("Select a speech mode.")
    if active:
        if not ready():
            raise ValueError("Install the offline Tamil pack first.")
        from .ears import _whisper_model
        _whisper_model(str(folder()/"asr"),local_only=True)
    config.set_companion(tamil_speech=active)
    return "தமிழில் பேசலாம்." if active else "Previous recognition settings restored."


def direct(line):
    from datetime import datetime
    from .mail_conversation import result
    line = line.strip(" .!?")
    if line in {"வணக்கம்","வணக்கம் ஜீனோ","ஹலோ ஜீனோ","ஹாய் ஜீனோ"}:
        return result("வணக்கம்! எப்படி இருக்கிறீர்கள்? இன்று என்ன செய்யலாம்?",operation="tamil.hello")
    if line in {"நேரம் என்ன","இப்போது மணி என்ன","மணி என்ன","கடிகாரத்தில் இப்போது மணி என்ன"}:
        now = datetime.now()
        part = "காலை" if now.hour < 12 else "மதியம்" if now.hour < 16 else "மாலை" if now.hour < 19 else "இரவு"
        return result(f"இப்போது {part} {now.hour%12 or 12} மணி {now.minute} நிமிடம்.",operation="tamil.clock")
    if line in {"இன்று என்ன தேதி","இன்றைய தேதி என்ன"}:
        months="ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்".split()
        now = datetime.now()
        return result(f"இன்று {now.day} {months[now.month-1]} {now.year}.",operation="tamil.date")
    return None


def localized(answer):
    """Read the verified count aloud and keep original source rows visible."""
    from .mail_conversation import result
    if answer is None:
        return result("இந்தத் தகவலைச் சரிபார்க்க முடியவில்லை.","failed",operation="tamil.read")
    trace = answer.trace
    op = trace["operation"]
    n = trace["items"]
    if answer.status in ("failed","clarify"):
        summary = "இதைச் சரிபார்க்க முடியவில்லை. திரையில் உள்ள வழிமுறைகளைப் பாருங்கள்."
    elif op=="extensions.list":
        summary = "நீட்டிப்புகளின் நிலையைத் திரையில் காட்டியுள்ளேன்."
    elif op=="extensions.disk":
        summary = "சேமிப்பக விவரங்களைத் திரையில் காட்டியுள்ளேன்."
    elif op=="extensions.printer":
        summary = "அச்சுப்பொறியின் நிலையைத் திரையில் காட்டியுள்ளேன்."
    else:
        noun = {"personal.day":"திட்டங்கள்","personal.reminders":"நினைவூட்டல்கள்",
                "memory.shared":"பகிர்ந்த குறிப்புகள்","mail.list":"மின்னஞ்சல்கள்",
                "personal.shopping":"பட்டியலில் உள்ள பொருட்கள்","instagram.threads":"உரையாடல்கள்",
                "workspace.tasks":"பணிகள்"}.get(op,"பதிவுகள்")
        summary = f"{noun} எதுவும் இல்லை." if n==0 else f"{noun} மொத்தம் {n}."
    if answer.status=="partial":
        summary = "சில தகவல்களை மட்டுமே சரிபார்க்க முடிந்தது. " + summary
    return result(summary+"\n"+str(answer),answer.status,operation=op,spoken=summary,count=n)
