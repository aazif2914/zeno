from contextlib import nullcontext
import threading
import unittest
from unittest.mock import Mock, patch

import requests

from zeno import config
from zeno.providers import local_start as ls, ollama


def response(data):
    return Mock(status_code=200, **{"json.return_value":data})


class LocalPreparation(unittest.TestCase):
    def setUp(self):
        self.control = ls.LocalStart()
        self.enterContext(patch.object(ls,"startup",self.control))
        self.addCleanup(self.control.close)
        self.prefs = {}
        self.cfg = {"zeno_mode":"instant"}
        self.enterContext(patch.object(config,"load_settings",lambda:self.cfg))
        self.enterContext(patch.object(config,"interaction_settings",lambda:self.prefs))
        self.enterContext(patch.object(ls,"_starter_present",return_value=True))
        self.free = self.enterContext(patch.object(ls,"_available_mb",return_value=2500))
        self.launch = self.enterContext(patch.object(ls,"_launch"))
        self.launch.return_value.poll.return_value=None
        self.session = self.enterContext(patch.object(requests,"Session")).return_value.__enter__.return_value
        self.models = [{"name":ollama.MODEL},{"name":"demo:1b"}]
        self.resident = []
        self.loads = []
        self.session.get.side_effect=self.get
        self.session.post.side_effect=self.post

    def get(self,url,**kwargs):
        self.assertFalse(kwargs["allow_redirects"])
        self.assertTrue(url.startswith(ollama.URL+"/api/"))
        return response({"models": self.models if url.endswith("tags") else self.resident})

    def post(self,url,json,**kwargs):
        self.assertFalse(kwargs["allow_redirects"])
        self.assertTrue(url.startswith(ollama.URL+"/api/"))
        if url.endswith("show"):
            return response({"capabilities":["completion"]})
        self.assertTrue(url.endswith("/chat"))
        self.assertEqual(json["messages"],[])
        self.assertEqual(json["options"]["num_ctx"],ollama.CONTEXT_SIZE)
        self.loads.append(json["model"])
        self.resident=[{"name":json["model"]}]
        return response({"done":True})

    def prepare(self):
        ollama.preload_preferred()
        self.assertTrue(self.control.idle.wait(3))
        return self.control.state

    def test_instant_resident_dedup_and_eviction(self):
        self.assertEqual(self.prepare(),"ready")
        self.assertEqual(self.prepare(),"ready")
        self.assertEqual(self.loads,[ollama.MODEL])
        self.assertTrue(ollama.status()["ready"])
        self.resident.clear()
        self.assertFalse(ollama.status()["ready"])
        self.assertTrue(ollama.status()["installed"])
        self.launch.assert_not_called()
        self.assertFalse(self.session.trust_env)
        self.assertEqual(self.cfg,{"zeno_mode":"instant"})

    def test_cold_service_owned_and_reaped(self):
        attempts = []
        def get(url,**kw):
            if not attempts:
                attempts.append(url)
                raise requests.ConnectionError()
            return self.get(url,**kw)
        self.session.get.side_effect=get
        self.assertEqual(self.prepare(),"ready")
        self.launch.assert_called_once()
        self.control.close()
        self.launch.return_value.terminate.assert_called_once()
        self.launch.return_value.wait.assert_called_once()

    def test_power_disabled_and_low_ram(self):
        self.cfg["zeno_mode"]="power"
        self.assertEqual(self.prepare(),"off")
        self.cfg["zeno_mode"]="instant"
        self.prefs["warm_fallback"]=False
        self.assertEqual(self.prepare(),"off")
        self.session.get.assert_not_called()
        self.prefs["warm_fallback"]=True
        self.free.return_value=500
        self.assertEqual(self.prepare(),"low_memory")
        self.session.post.assert_not_called()
        self.launch.assert_not_called()
        self.prefs["prefer_ollama"]=True
        self.assertEqual(self.prepare(),"ready")

    def test_no_pulls_remote_or_invalid_response(self):
        self.models[0]["remote_host"]="external"
        self.assertEqual(self.prepare(),"missing")
        self.session.post.assert_not_called()
        self.models[0].pop("remote_host")
        self.session.post.side_effect=None
        self.session.post.return_value=response({"remote_host":"external","capabilities":["completion"]})
        self.assertEqual(self.prepare(),"unsupported")
        self.assertTrue(self.session.post.call_args.args[0].endswith("/show"))
        self.session.get.side_effect=None
        self.session.get.return_value=Mock(status_code=302)
        self.assertEqual(self.prepare(),"unavailable")
        self.launch.assert_not_called()
        self.assertEqual(self.loads,[])

    def test_switch_while_starting_queues_latest(self):
        self.cfg["zeno_mode"]="local"
        entered,release=threading.Event(),threading.Event()
        def blocked(url,**kwargs):
            entered.set()
            release.wait(3)
            return self.get(url,**kwargs)
        self.session.get.side_effect=blocked
        ollama.preload_preferred()
        self.assertTrue(entered.wait(2))
        ollama.preload_preferred()
        self.cfg["ollama_chat_model"]="demo:1b"
        ollama.preload_preferred()
        release.set()
        self.assertTrue(self.control.idle.wait(3))
        self.assertEqual(self.loads,["demo:1b"])

    def test_loading_is_not_residency(self):
        self.session.get.side_effect=lambda *a,**kw: response({"models":self.models if a[0].endswith("tags") else []})
        self.assertEqual(self.prepare(),"unavailable")
        self.assertFalse(ollama.status()["ready"])

    def test_remote_alias_never_receives_content(self):
        self.session.post.side_effect=None
        for metadata in ({"remote_host":"host","capabilities":["vision","completion"]}, {}, None):
            self.session.post.return_value=response(metadata)
            with self.assertRaises(ollama.ProviderError):
                ollama.call_ollama("private","instructions",history=[{"role":"user","content":"sensitive"}])
            with self.assertRaises(ollama.ProviderError):
                ollama.call_ollama_vision("private","screenshot",model="alias")
        for call in self.session.post.call_args_list:
            self.assertTrue(call.args[0].endswith("/api/show"))
            self.assertEqual(set(call.kwargs["json"]),{"model"})

    def test_new_selection_does_not_wait_for_old_loader(self):
        self.cfg["zeno_mode"]="local"
        entered, release=threading.Event(), threading.Event()
        def block(url,**kwargs):
            if url.endswith("/chat"):
                entered.set()
                release.wait(3)
            return self.post(url,**kwargs)
        self.session.post.side_effect=block
        ollama.preload_preferred()
        try:
            self.assertTrue(entered.wait(2))
            self.cfg["ollama_chat_model"]="demo:1b"
            ollama.preload_preferred()
            with patch.object(self.control.changed,"wait",side_effect=AssertionError("stale load")):
                self.control.wait("demo:1b")
        finally:
            release.set()
        self.assertTrue(self.control.idle.wait(3))
        self.assertEqual(self.control.state,"ready")

    def test_disappeared_server_recovered_before_sending_prompt(self):
        self.cfg["zeno_mode"]="local"
        self.assertEqual(self.prepare(),"ready")
        self.resident.clear()
        count=[]
        def stopped(url,**kwargs):
            if not self.launch.called:
                raise requests.ConnectionError()
            return self.get(url,**kwargs)
        self.session.get.side_effect=stopped
        def post(url,**kwargs):
            if not self.launch.called:
                raise requests.ConnectionError()
            if kwargs["json"].get("messages"):
                count.append(kwargs["json"]["messages"][-1]["content"])
                stream=Mock()
                stream.iter_lines.return_value=[b'{"message":{"content":"OK"}}']
                return nullcontext(stream)
            return self.post(url,**kwargs)
        self.session.post.side_effect=post
        self.assertEqual(ollama.call_ollama("only once","test")["content"],"OK")
        self.assertEqual(count,["only once"])
        self.launch.assert_called_once()

    def test_stopped_unavailable_and_retry(self):
        self.session.get.side_effect=requests.ConnectionError()
        self.launch.return_value=None
        self.assertEqual(self.prepare(),"offline")
        self.session.get.side_effect=self.get
        self.assertEqual(self.prepare(),"ready")

    def test_cloud_suffix_case_insensitive_and_non_json_show_status(self):
        self.cfg["zeno_mode"] = "local"
        self.cfg["ollama_chat_model"] = "demo:CLOUD"
        self.assertEqual(self.prepare(), "unsupported")
        self.cfg["ollama_chat_model"] = "demo:1b"
        resp = Mock(status_code=404)
        resp.json.side_effect = ValueError("not json")
        self.session.post.side_effect = lambda url, **kw: resp if url.endswith("/show") else self.post(url, **kw)
        with self.assertRaises(ollama.ProviderError) as ctx:
            ollama.call_ollama("hi", "test")
        self.assertEqual(ctx.exception.kind, "needs_model")

    def test_recover_does_not_return_true_from_stale_model_state(self):
        self.control.target = ("m1", False)
        self.control.state = "ready"
        self.control.state_model = "m1"
        self.control.active_model = "m1"
        self.control.idle.clear()
        self.control.schedule("m2", False)
        self.assertEqual(self.control.state_model, "m2")
        self.assertEqual(self.control.state, "checking")
        # Release worker with m1 stale 'ready' state on a different model: recover("m2") must return False!
        def finish_stale():
            with self.control.lock:
                self.control.state = "ready"
                self.control.state_model = "m1"
                self.control.idle.set()
                self.control.changed.notify_all()
        threading.Timer(0.05, finish_stale).start()
        self.assertFalse(self.control.recover("m2"))
        # Test HTTP 500 on /api/show maps to 'unavailable' (not 'needs_model').
        resp500 = Mock(status_code=500)
        resp500.json.side_effect = ValueError("server error")
        self.session.post.side_effect = lambda url, **kw: resp500 if url.endswith("/show") else self.post(url, **kw)
        self.cfg["ollama_chat_model"] = "demo:1b"
        with self.assertRaises(ollama.ProviderError) as ctx:
            ollama.call_ollama("hi", "test")
        self.assertEqual(ctx.exception.kind, "unavailable")
