"""Local-only, reviewed integrations shared by Command, speech and Extensions."""
import re
import threading

from . import device_plugins, shared_notes, storage_map
from .mail_conversation import result

_LOCK = threading.RLock()
NAMES = {"disk":"Storage map", "games":"Game updates", "printer":"3D printer",
         "sync":"Shared notes", "face":"Face greeting", "gesture":"Gesture cursor",
         "updates":"Signed updates"}

# Exact, read-only shortcuts. Preserve free text and never translate a write target.
_READS = {
    "check my inbox": ("revisa mi correo", "मेरा इनबॉक्स दिखाओ", "എന്റെ മെയിൽ കാണിക്കൂ"),
    "show my reminders": ("muéstrame mis recordatorios", "मेरे रिमाइंडर दिखाओ", "എന്റെ ഓർമ്മപ്പെടുത്തലുകൾ കാണിക്കൂ"),
    "show shared notes": ("mostrar notas compartidas", "साझा नोट दिखाओ", "പങ്കിട്ട കുറിപ്പുകൾ കാണിക്കൂ"),
    "show disk map": ("mostrar mapa de disco", "डिस्क मैप दिखाओ", "ഡിസ്ക് മാപ്പ് കാണിക്കൂ"),
    "check my 3d printer": ("revisa mi impresora 3d", "मेरा 3d प्रिंटर जांचो", "എന്റെ 3d പ്രിന്റർ പരിശോധിക്കൂ"),
}
_PHRASES = {text:key for key,phrases in _READS.items() for text in phrases}
_PHRASES.update({
    "என் மின்னஞ்சல்களைக் காட்டு":"check my inbox",
    "என் மின்னஞ்சலைப் பார்":"check my inbox",
    "என் மெயிலைப் பார்":"check my inbox",
    "மின்னஞ்சல்களைக் காட்டு":"check my inbox",
    "என் நினைவூட்டல்களைக் காட்டு":"show my reminders",
    "நினைவூட்டல்களைக் காட்டு":"show my reminders",
    "இன்று என்ன வேலை":"what do i have today",
    "இன்றைய திட்டம் என்ன":"what do i have today",
    "என் பட்டியலைக் காட்டு":"show my shopping list",
    "பொருட்களின் பட்டியலைக் காட்டு":"show my shopping list",
    "பகிர்ந்த குறிப்புகளைக் காட்டு":"show shared notes",
    "சேமிப்பக வரைபடத்தைக் காட்டு":"show disk map",
    "என் 3d அச்சுப்பொறியைச் சரிபார்":"check my 3d printer",
    "நீட்டிப்புகளைக் காட்டு":"list extensions",
    "இன்ஸ்டாகிராம் செய்திகளைக் காட்டு":"show instagram conversations",
    "கூகுள் பணிகளைக் காட்டு":"show my google tasks",
})


def read_alias(line):
    import unicodedata
    normalized=unicodedata.normalize("NFC"," ".join(line.split()).casefold().rstrip("?.!।"))
    return _PHRASES.get(normalized,line)


def speech_alias(line):
    """Allow Tamil case endings, sandhi and spacing variations on bounded read requests."""
    if not re.search(r"[\u0b80-\u0bff]",line):
        return line
    import unicodedata
    compact = "".join(unicodedata.normalize("NFC",line).strip(" .!?").split())
    if re.fullmatch(r"(?:கடிகா?ரத்தில்)?(?:இப்போது)?மணிஎன்ன",compact):
        return "இப்போது மணி என்ன"
    objects = (
        (r"மின்னஞ்சல்(?:கள்|களை|ஐ)?","என் மின்னஞ்சல்களைக் காட்டு"),
        (r"[நன]ினைவூட்டல்(?:கள்|களை|விளை|ஐ)?","என் நினைவூட்டல்களைக் காட்டு"),
        (r"பா?ட்டி(?:ய)?லை","என் பட்டியலைக் காட்டு"),
        (r"பகிர்ந்தகுறிப்பு(?:கள்|களை)?","பகிர்ந்த குறிப்புகளைக் காட்டு"),
    )
    for noun,canonical in objects:
        if re.fullmatch(r"(?:இப்போது)?(?:என்|எனது)?"+noun+r"(?:க்)?காட்டு(?:ங்கள்)?",compact):
            return canonical
    return line


def enabled(memory, key):
    return key in NAMES and any(row["name"] == key and row["value"] == "on"
                                for row in memory.workspace_items("extension"))


def toggle(memory, key, on):
    if key not in NAMES or type(on) is not bool:
        raise ValueError("Select a built-in extension.")
    if key == "updates" and on:
        from .secure_updates import identity
        identity()
    with _LOCK:
        old = next((r for r in memory.workspace_items("extension") if r["name"] == key), {})
        memory.save_workspace_item("extension", key, "on" if on else "off", old.get("id",""))
    return {"message": NAMES[key] + (" enabled." if on else " disabled.")}


def _local(use):
    from . import config
    from .providers import ollama
    name = ollama.selected_model()
    try:
        choices = ollama.chat_models()
    except Exception:
        raise ValueError("Open Ollama on this computer, then retry the test.") from None
    if name not in choices:
        raise ValueError("Select an installed local model in Voice & Keys first.")
    reply = ollama.call_ollama("What is 7 plus 4? Reply with digits only.", "Be concise.", brief_text=True)
    if str(reply.get("content") or "").strip().rstrip(".") != "11":
        raise ValueError("The local model didn't return 11. Check the model and try again.")
    if use:
        config.select_zeno_mode("local")
        config.set_interaction({"local_only":True, "local_web_search":False,
                                "gpu_for_chat":False, "gpu_for_heavy":False})
    return {"message":f"{name} answered 7 + 4 correctly." + (" Local-only mode is on." if use else "")}


def readiness(brain):
    """Only cached service states and local settings. Never test accounts on page load."""
    from . import ears, service_setup
    from .app_conversation import NAMES
    from .assistant_router import catalog
    from .providers import router
    rows = []
    def add(name,state,hint,room):
        rows.append(dict(name=name,state=state,hint=hint,room=room))
    try:
        voice = ears.streaming_status()
        add("Microphone", "Off" if not voice["mic_enabled"] else
            "Wake listener active" if voice["active"] else "Enabled",
            "Open Command and use Mic or F4 to switch input on or off.", "command")
    except Exception:
        add("Microphone","Unverified","Check the Mic control in Command.","command")
    try:
        route = router.route_status()
        state = "Local only" if route["mode"]=="ollama" else (
            "API key saved" if route["configured_keys"] else "No saved API key")
        add("Model routing",state,"Check model settings in Voice & Keys. You can also test Local AI below.","connect")
    except Exception:
        add("Model routing","Unverified","Review your model settings.","connect")
    paused = brain.memory.automation_paused()
    add("Automation","Paused" if paused else "Enabled",
        "Review pending requests before resuming." if paused else "Check requests in Inbox before approving.","inbox")
    try:
        states = service_setup.statuses()
    except Exception:
        states = {}
    for key,name in NAMES.items():
        state = states.get(key,{}).get("state","Unverified")
        if key=="gmail" and state=="Needs setup" and states.get("workspace",{}).get("configured"):
            state = "Verify Workspace mail access"
        sample = next((item.command for item in catalog().values()
                       if item.app==key and item.key!="spotify.devices"),"")
        hint = ("Open setup in Apps." if state=="Needs setup" else
                "Run Test connection in Apps." if state!="Connected" else "Last check passed.")
        if key=="spotify" and state=="Connected":
            state = "Catalog connected"
            hint = "Device access requires a user token with playback permissions."
        add(name,state,hint+(f" Try “{sample}”." if sample else ""),"apps")
    return {"checks":rows}


def operate(brain, body):
    memory = brain.memory
    action = body.get("action")
    key = body.get("key")
    if action == "readiness":
        return readiness(brain)
    if action == "desktop-receipts":
        return {"items": memory.desktop_receipts()}
    if action in ("brief-save", "brief-off", "brief-run", "brief-status"):
        from .business_brief import operate as brief
        return brief(memory, body, getattr(brain,"connect_gateway",None))
    if action == "catalog":
        from . import tamil, config
        checks = memory.workspace_items("update_check")
        return {"items":[dict(id=k, name=v, enabled=enabled(memory,k)) for k,v in NAMES.items()],
                "areas":storage_map.ROOTS, "games":list(device_plugins.GAMES),
                "tamil":tamil.ready(),"tamil_speech":config.companion_settings().get("tamil_speech",False),
                "last_check":checks[0]["value"] if checks else "",
                "plugins":[dict(id=row["id"],name=row["name"]) for row in memory.workspace_items("plugin")],
                "sync":shared_notes.configured(memory), "printer":device_plugins._printer_file(memory).is_file(),
                "face":(memory.db_path.parent/"face-greeting.dat").is_file()}
    if action == "toggle":
        return toggle(memory,key,body.get("enabled"))
    if action in ("routine-list","routine-preview","routine-import","routine-install","routine-remove"):
        from . import routine_library
        if action=="routine-list":
            return {"items":routine_library.catalog(memory)}
        return routine_library.operate(memory,action,body)
    if action in ("local-test","local-use"):
        return _local(action == "local-use")
    if action in ("tamil-install","tamil-select"):
        from . import tamil
        return {"message":tamil.install() if action=="tamil-install" else tamil.select(body.get("enabled"))}
    if action in ("plugin-register","plugin-request","plugin-remove"):
        from . import workspace_plugins
        if action == "plugin-register":
            item = workspace_plugins.install(memory,body)
            return {"message":"Registered locally. Review the file and checksum before running.",
                    "id":item["item"]["id"],"digest":item["digest"]}
        if action == "plugin-remove":
            if not memory.remove_workspace_item("plugin",body["id"]):
                raise ValueError("This plugin is no longer registered.")
            return {"message":"Registration removed. The original script is unchanged."}
        return workspace_plugins.prepare(memory,body["id"])
    if action == "sync-disconnect":
        return {"message":shared_notes.disconnect(memory)}
    if action == "printer-forget":
        device_plugins._printer_file(memory).unlink(missing_ok=True)
        return {"message":"Printer credentials removed."}
    if action == "face-forget":
        from .face_greeting import greeting
        return {"message":greeting(memory,"forget")}
    key = action.split("-",1)[0]
    if not enabled(memory,key):
        raise ValueError("Enable this feature in Extensions first.")
    if action == "disk":
        return storage_map.scan(body.get("area","Downloads"))
    if action == "printer-save":
        device_plugins.configure(memory,body.get("url",""),body.get("secret",""))
        return {"message":"Key saved locally. Check the printer to verify it."}
    if action in ("printer-check","printer-request","games-check","games-request"):
        answer = device_plugins.check(brain,key,body.get("game",""),action.endswith("-request"))
        return {"message":str(answer),"status":answer.status,"approval_id":answer.approval_id}
    if action == "sync-connect":
        return {"message":shared_notes.connect(memory,body.get("folder",""),body.get("secret",""))}
    if action == "sync-list":
        answer = shared_notes.handle(memory,"show shared notes")
        return {"message":str(answer),"status":answer.status}
    if action in ("face-install","face-enroll","face-match"):
        from . import face_greeting
        message = (face_greeting.install() if action.endswith("install") else
                   face_greeting.greeting(memory,action[5:],body.get("frame","")))
        return {"message":message}
    if action == "updates-check":
        from .secure_updates import stage
        return {"message":stage(brain)}
    raise ValueError("Unknown extension action.")


def conversation(brain,command):
    line = command.strip()
    from . import navigation
    if navigation.history_requested(line):
        return navigation.history(brain.memory)
    if navigation.requested(line):
        return navigation.request(brain, line)
    candidate = re.sub(r"^(?:please |can you |could you )", "", line, flags=re.I)
    from .procedures import manage
    managed = manage(brain.memory, candidate)
    if managed is not None:
        return managed
    resume = re.fullmatch(r"(?:continue|resume) (?:workflow|objective) #?(\d{1,12})[.!?]*",candidate,re.I)
    if resume:
        from .orchestrator import continue_objective
        return continue_objective(brain,int(resume[1]))
    if re.match(r"^(?:in|press|click|resume desktop task|forget desktop|(?:list|show) (?:the )?buttons in) ",candidate,re.I):
        from .desktop_tasks import request
        verified = request(brain,candidate)
        if verified is not None:
            return verified
    if re.search(r"[\u0b80-\u0bff]",line):
        from .tamil import direct
        return direct(line)
    if " button " in line.lower():
        from .window_controls import request
        response = request(brain,line)
        if response is not None:
            return response
    if shared_notes.requested(line):
        if not enabled(brain.memory,"sync"):
            return result("Enable Shared notes in Extensions first.", "clarify", operation="memory.shared")
        return shared_notes.handle(brain.memory,line)
    cmd = re.sub(r"^(?:please |can you |could you )","",line.casefold()).rstrip("?.!")
    from . import business_brief
    lookup = business_brief.search_request(line)
    if lookup:
        return business_brief.search(brain.memory, lookup[1], getattr(brain,"second_brain",None))
    focus = business_brief.focus_request(cmd)
    if focus:
        return business_brief.set_focus(brain.memory, focus)
    if business_brief.requested(cmd):
        return business_brief.answer(brain.memory)
    if cmd in ("list extensions","show extensions","show my extensions"):
        return result("\n".join(v + (" · on" if enabled(brain.memory,k) else " · off")
                                for k,v in NAMES.items()),operation="extensions.list")
    printer = re.fullmatch(r"(pause|check|show|what's|what is) (?:my |the )?(?:3 ?d )?(?:printer|print)(?: status| job)?",cmd)
    game = re.fullmatch(r"(update|check(?: for)?(?: game)? updates? for|check game updates)(?: game)?(?: (.+))?",cmd)
    disk = re.fullmatch(r"(?:show (?:my |the )?(?:disk|storage) map|(?:what's|what is) taking up space)(?: (?:in|on|for) (?:my )?(\w+))?",cmd)
    if not (printer or game or disk):
        return None
    key = "printer" if printer else "games" if game else "disk"
    if game and game[1] == "update" and not cmd.startswith("update game ") and (game[2] or "").casefold() not in {g.casefold() for g in device_plugins.GAMES}:
        return None
    try:
        if disk:
            info = operate(brain,{"action":"disk","area":(disk[1] or "Downloads").title()})
            lines = [f"{info['area']} · {info['count']} files · {info['total']/2**20:.1f} MiB"]
            if info["partial"]:
                lines[0] += " · partial scan"
            lines.extend(f"{row['name']} · {row['size']/2**20:.1f} MiB" for row in info["rows"][:5])
            return result("\n".join(lines),"partial" if info["partial"] else "done",
                          spoken=lines[0],operation="extensions.disk")
        name = ""
        if game:
            name = next((g for g in device_plugins.GAMES if g.casefold() == (game[2] or "")), "")
            if not name:
                return result("Choose a game. " + ", ".join(device_plugins.GAMES),"clarify",operation="extensions.games")
        request = cmd.startswith(("pause ","update "))
        data = operate(brain,{"action":key+("-request" if request else "-check"),"game":name})
        answer = result(data["message"],data["status"],operation="extensions."+key)
        answer.approval_id = data["approval_id"]
        return answer
    except ValueError as exc:
        return result(str(exc),"failed",operation="extensions."+key)
    except Exception:
        return result("Check the connection in Extensions and try again.","failed",operation="extensions."+key)
