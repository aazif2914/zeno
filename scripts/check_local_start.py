"""Windows-only benchmark. Disposable loopback server, installed starter, synthetic text."""
from contextlib import ExitStack
import socket
import time
from unittest.mock import patch
import requests

from zeno import config
from zeno.providers import local_start, ollama, outcomes, router
from zeno.providers.base import reply_text_sink

PROMPT = "Reply with just the number. We ordered 12 boxes, but only 9 arrived. How many boxes are missing?"


def measure(label):
    answers = []
    sink = reply_text_sink.set(answers.append)
    try:
        result = router.call_brain(PROMPT,system="Output only digits.",
            local_voice=(PROMPT,"Output only digits."),
            policy=outcomes.Policy(allowed={"ollama-local"}))
    finally:
        reply_text_sink.reset(sink)
    row = outcomes.recent()[-1]
    if (result["content"].strip()!="3" or not answers or row["route"]!="ollama-local"
            or row["status"]!="answered" or row["first_ms"] is None):
        raise RuntimeError("Local answer or route did not verify")
    print(label,"correct, first text",row["first_ms"],"ms, total",row["total_ms"],"ms",flush=True)


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        url = "http://127.0.0.1:"+str(sock.getsockname()[1])
    control=local_start.LocalStart()
    with ExitStack() as stack:
        for obj,key,value in ((ollama,"URL",url),(ollama,"KEEP_ALIVE","30s"),
                              (local_start,"startup",control),
                              (config,"load_settings",lambda:{"zeno_mode":"local"}),
                              (config,"interaction_settings",lambda:{"local_only":True}),
                              (router,"load_settings",lambda:{"zeno_mode":"local"}),
                              (router,"interaction_settings",lambda:{"local_only":True,"prefer_ollama":True})):
            stack.enter_context(patch.object(obj,key,value))
        stack.callback(control.close)
        start=time.monotonic()
        ollama.preload_preferred()
        returned=round(1000*(time.monotonic()-start))
        if not control.idle.wait(105) or not control.child or control.child.poll() is not None:
            raise RuntimeError("Temporary Ollama startup failed: "+control.state)
        if not ollama.status()["ready"]:
            raise RuntimeError("Qwen did not load: "+control.state)
        print("launch returned",returned,"ms, model resident",round(1000*(time.monotonic()-start)),"ms")
        measure("prepared")
        measure("repeat")
        client=stack.enter_context(requests.Session())
        client.trust_env=False
        # Unload only inside this test's own new server.
        if control.child.poll() is not None:
            raise RuntimeError("Lost temporary server")
        client.post(url+"/api/chat",json={"model":ollama.MODEL,"messages":[],"keep_alive":0},
                    timeout=12,allow_redirects=False).raise_for_status()
        for _ in range(40):
            if not local_start._resident(client,ollama.MODEL):
                break
            time.sleep(.25)
        else:
            raise RuntimeError("Cold trial unavailable")
        measure("unloaded")


if __name__ == "__main__":
    main()
