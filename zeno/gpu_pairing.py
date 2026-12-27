"""Issue single-use credentials in the notebook. No shared pairing directory."""
import json
import re

import requests

from . import config

PROFILES = {
    "k": ("gpu_primary", "llm", "zeno-gpu-"),
    "c": ("gpu_worker", "llm", "zeno-colab-"),
    "m": ("gpu_worker", "media", "zeno-media-"),
}
NOTEBOOKS = {
    "ZenO_Kaggle_2xT4_Flagship.ipynb": "k",
    "ZenO_Colab_GPU_Server.ipynb": "c",
    "ZenO_Colab_Media_Worker.ipynb": "m",
}

# This code runs alongside the notebook HTTP handler. It is included only in
# downloadable copies. The secret and API key are generated in the runtime.
PAIR_HANDLER = """
import hmac, json, threading, time
_zeno_lock = threading.Lock()
_zeno_until = time.monotonic() + 600

def _zeno_pair(handler, api_key):
    global _zeno_secret
    if handler.path != '/zeno/pair':
        return False
    supplied = handler.headers.get('Authorization', '')
    with _zeno_lock:
        valid = (_zeno_secret and time.monotonic() < _zeno_until and supplied.isascii()
                 and hmac.compare_digest(supplied, 'Bearer ' + _zeno_secret))
        if valid:
            _zeno_secret = None
    body = json.dumps(dict(key=api_key) if valid else dict(error='invalid or expired')).encode()
    handler.send_response(200 if valid else 403)
    handler.send_header('Content-Type','application/json')
    handler.send_header('Cache-Control','no-store')
    handler.send_header('Content-Length',str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
    return True
"""


def paired_notebook(name):
    kind = NOTEBOOKS[name]
    doc = json.loads((config.ASSET_ROOT / "deploy" / name).read_text(encoding="utf-8"))
    intro = ("# Zeno Power · private session\\nKeep this notebook private. Select the GPU and enable "
             "internet, then run the cells interactively. Copy the one-time code into Voice & Keys > AI Keys. "
             "It expires after 10 minutes or one connection. Stop the runtime when finished. "
             "Never share the code or save notebook outputs.\\n")
    doc["cells"][0]["source"] = intro.replace("\\n","\n").splitlines(True)
    cell = doc["cells"][-1]
    src = "".join(cell["source"])
    if kind == "m":
        marker = "class MediaHandler("
        injection = "PAIR_CODE = _zeno_secret = secrets.token_urlsafe(18)\n"+PAIR_HANDLER
        start = "    def do_POST(self):\n"
        hook = start+"        if _zeno_pair(self, API_KEY): return\n"
    else:
        marker = "proxy_code = f"
        injection = "import secrets\nPAIR_CODE = secrets.token_urlsafe(18)\n"
        start = "    def do_POST(self): self._handle()"
        hook = "    def do_POST(self):\n        if not _zeno_pair(self, TOKEN): self._handle()"
        # Prefix the generated child script outside the notebook's f-string.
        src = src.replace(".write(proxy_code)", ".write('_zeno_secret = ' + repr(PAIR_CODE) + '\\n' + "
                          + repr(PAIR_HANDLER) + " + proxy_code)")
    if marker not in src or start not in src or "print('COPY" not in src:
        raise ValueError("Unsupported notebook layout")
    src = src.replace(marker,injection+"\n"+marker,1).replace(start,hook,1)
    src = src[:src.index("print('COPY")] + (
        "print('Zeno Power | Copy this code within 10 minutes. Use once.')\n"
        f"print('ZP1.{kind}.' + base_url.split('://')[1].split('.')[0] + '.' + PAIR_CODE)\n"
        "print('Keep this runtime private. Stop it after use.')\n"
    ) + src[src.index("print('COPY"):]
    src = "".join(line for line in src.splitlines(True)
                  if not line.startswith("print('COPY") and not ("print(" in line and "API_KEY" in line))
    cell["source"] = src.splitlines(True)
    for item in doc["cells"]:
        if item["cell_type"]=="code":
            item.update(outputs=[],execution_count=None)
    return json.dumps(doc)


def redeem(code):
    match = re.fullmatch(r"ZP1\.([kcm])\.([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)\.([A-Za-z0-9_-]{24})",code.strip())
    if not match:
        raise ValueError("Copy the complete ZP1 code from a newly downloaded notebook.")
    kind,host,secret = match.groups()
    slot,mode,prefix = PROFILES[kind]
    if config.load_settings().get("zeno_mode") != "power" or config.interaction_settings()["local_only"]:
        raise ValueError("Choose Power before pairing.")
    root = "https://"+host+".trycloudflare.com"
    def fetch(method,path,token):
        with requests.request(method,root+path,headers={"Authorization":"Bearer "+token},
                              allow_redirects=False,timeout=(5,8),stream=True) as response:
            if response.status_code in (401,403):
                raise ValueError("Code invalid, used or expired. Restart the notebook for a new code.")
            if response.status_code!=200:
                raise ValueError("Notebook unavailable. Check the runtime and try a fresh code.")
            payload = json.loads(response.raw.read(65537,decode_content=True))
            if not isinstance(payload,dict):
                raise TypeError
            return payload
    try:
        key=fetch("POST","/zeno/pair",secret)["key"]
        if not re.fullmatch(prefix+r"[a-f0-9]{32}",key):
            raise TypeError
        health=fetch("GET","/v1/health",key)
        if health.get("ok") is not True or health.get("mode")!=mode:
            raise TypeError
        model=health.get("model")
        if mode=="llm":
            ids=[m["id"] for m in fetch("GET","/v1/models",key)["data"]]
            if model not in ids:
                model=ids[0]
        if not isinstance(model,str) or not re.fullmatch(r"[\w./:+-]{1,120}",model) or key in model or secret in model:
            raise TypeError
    except (requests.RequestException,TypeError,KeyError,IndexError,json.JSONDecodeError,UnicodeError) as exc:
        raise ValueError("Could not verify the notebook. Check its model and generate a fresh code.") from exc
    config.save_gpu_endpoint(slot,root+"/v1",model,key)
    return dict(slot=slot,model=model,mode=mode,vision=health.get("vision") is True,ok=True)

