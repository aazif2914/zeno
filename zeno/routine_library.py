"""One-click installation of reviewed read-only routines, with portable JSON manifests."""
import json
import re
from threading import RLock

from . import personal_day as day

_PACKS = {
    "morning overview":["local.today","gmail.unread","workspace.tasks"],
    "shop pulse":["woocommerce.orders","woocommerce.stock","woocommerce.processing"],
    "creator check":["instagram.profile","instagram.threads","instagram.comments"],
    "paper portfolio":["broker.account","broker.positions"],
    "home check":["smart_home.lights","tuya.states"],
    "desk check":["workspace.calendar","workspace.tasks","workspace.drive"],
    "delivery desk":["woocommerce.fulfillment","gmail.unread"],
    "personal checklist":["local.reminders"],
}
_lock = RLock()


def _manifest(name, keys):
    if (not isinstance(name,str) or not re.fullmatch(r"[a-z]+(?: [a-z]+){1,5}",name)
            or len(name)>40 or day._RESERVED.search(name) or day._step(name)):
        raise ValueError("Choose a short, unique phrase with two to six English words.")
    if (not isinstance(keys,list) or not 1<=len(keys)<=4
            or any(not isinstance(k,str) or k not in day._READERS and k not in day._EXTRA for k in keys)
            or len(set(keys))!=len(keys)):
        raise ValueError("Only one to four distinct built-in read actions are allowed.")
    return {"name":name,"reads":keys,"steps":[day._label(k) for k in keys]}


def catalog(memory):
    rows = memory.workspace_items(day._KIND)
    items=[]
    for name,keys in _PACKS.items():
        same = next((r for r in rows if r["name"]==name),None)
        installed = bool(same and same["value"]==json.dumps(keys))
        items.append(dict(_manifest(name,keys),installed=installed,conflict=bool(same and not installed)))
    return items


def operate(memory,action,body):
    name=body.get("name")
    if action in ("routine-preview","routine-import"):
        raw=body.get("manifest")
        if not isinstance(raw,str) or not 1<=len(raw)<=1200:
            raise ValueError("Paste a short Zeno routine manifest.")
        try:
            data=json.loads(raw)
        except ValueError:
            raise ValueError("Invalid routine JSON.") from None
        if type(data) is not dict or set(data)!={"name","reads"}:
            raise ValueError("Only a name and reads are allowed.")
        view=_manifest(data["name"],data["reads"])
        if action=="routine-preview":
            return view
        name,keys=view["name"],view["reads"]
    else:
        if name not in _PACKS:
            raise ValueError("Choose an available routine.")
        keys=_PACKS[name]
    with _lock:
        rows=memory.workspace_items(day._KIND)
        row=next((r for r in rows if r["name"]==name),None)
        if action=="routine-remove":
            if not row or row["value"]!=json.dumps(keys):
                raise ValueError("This routine changed. Refresh the list.")
            memory.remove_workspace_item(day._KIND,row["id"])
            return {"message":"Removed "+name+"."}
        if action not in ("routine-install","routine-import") or row or len(rows)>=30:
            raise ValueError("Name already taken or routine limit reached. Check your saved routines.")
        memory.save_workspace_item(day._KIND,name,json.dumps(keys))
    return {"message":f"Installed. Say “{name}” to run it."}
