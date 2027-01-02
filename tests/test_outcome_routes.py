import unittest
from unittest.mock import patch
from collections import deque
from zeno.providers import router as r, outcomes as o
from zeno.providers.base import ProviderError, reply_text_sink, collect_reply


class OutcomeRoutes(unittest.TestCase):
    def setUp(self):
        self.keys = {"gemini":"private1", "groq":"private2"}
        self.models = {"gemini":"alpha", "groq":"beta"}
        self.cfg = {"mode":"auto"}
        self.prefs = {"prefer_ollama":False}
        for owner, key, value in [(o,"_samples",deque(maxlen=192)),(r,"_chat_samples",deque()),
                (r,"_cooldown",{}),(r,"_route_history",deque()),(r,"load_settings",lambda:self.cfg),
                (r,"interaction_settings",lambda:self.prefs),(r,"resolve_key",self.keys.get),
                (r,"_direct_model",self.models.get)]:
            self.enterContext(patch.object(owner,key,value))
        self.calls = []
        self.direct = self.enterContext(patch.object(r,"call_direct",side_effect=self.answer))
        self.services = [self.enterContext(patch.object(r,n,side_effect=ProviderError("unavailable","offline")))
                         for n in ("call_service","call_local","call_ollama")]
        self.enterContext(patch.object(r,"_service_cooldown",{}))

    def answer(self,name,*a,**kw):
        self.calls.append(name)
        return {"content":"wrong" if name=="gemini" else "correct","cost":0,"peak_bytes":1024}

    def ask(self,**kw):
        return r.call_brain("private request",**kw)["content"]

    def test_fixed_vs_verified_then_correction_swap_and_expiry(self):
        self.assertEqual(self.ask(),"wrong")
        self.assertTrue(o.confirm(o.receipt.get(),False))
        self.assertEqual(self.ask(),"correct")
        good=o.receipt.get()
        self.assertTrue(o.confirm(good,True))
        for _ in range(3):
            self.assertEqual(self.ask(),"correct")
            self.assertEqual(self.ask(mode="direct"),"wrong")
        self.assertTrue(o.confirm(good,False,corrected=True))
        self.assertFalse(o.confirm(good,True))
        self.models["gemini"]="new"
        self.keys["groq"]="rotated"
        self.assertEqual(self.ask(),"wrong")
        self.assertNotIn("private",str(o.recent()))
        self.assertEqual(o.recent()[0]["peak_bytes"],1024)
        with patch.object(o,"clock",return_value=o.clock()+601):
            self.assertEqual(o.recent(),[])

    def test_slow_verified_beats_fast_failure_by_task(self):
        for name,ms,ok in (("groq",900,True),("gemini",2,False)):
            o.record("chat",name,self.models[name],"answered",ms,ms,verified=ok,
                     identity=o.signature(name,self.keys[name],self.models[name]))
        self.assertEqual(self.ask(),"correct")
        self.assertIn("verified",r._route_history[0]["reason"])
        self.assertEqual(self.ask(provider="gemini"),"wrong")
        self.assertEqual(self.ask(tools=[{"name":"safe"}]),"wrong")
        self.assertEqual(self.ask(image_b64="fake"),"wrong")
        self.assertEqual(self.ask(purpose="complex"),"wrong")
        self.assertTrue({"tools","vision","chat","code"} <= {x["task"] for x in o.recent()})

    def test_budget_permissions_unknown_and_local(self):
        with self.assertRaises(ProviderError):
            self.ask(policy=o.Policy(budget=0))
        self.direct.assert_not_called()
        for service in self.services:
            service.assert_not_called()
        self.assertEqual(self.ask(policy=o.Policy(budget=1,ceilings={"groq":1,"gemini":2})),"correct")
        with self.assertRaises(ProviderError):
            self.ask(provider="gemini",policy=o.Policy(allowed={"groq"}))
        self.cfg["zeno_mode"]="local"
        self.services[-1].side_effect=None
        self.services[-1].return_value={"content":"local"}
        self.assertEqual(self.ask(provider="gemini",purpose="heavy"),"local")
        self.assertEqual(self.calls,["groq"])
        self.assertIsNone(o.recent()[-1]["cost"])

    def test_malformed_never_executes_and_budget_counts_failed_attempt(self):
        self.direct.side_effect=[{"tool_calls":[{"name":"safe","arguments":"{"}]},{"content":"ok"}]
        self.assertEqual(self.ask(tools=[{"name":"safe"}]),"ok")
        self.assertEqual(o.recent()[0]["status"],"bad_reply")
        self.direct.reset_mock()
        self.direct.side_effect=ProviderError("timeout","private failure")
        with self.assertRaises(ProviderError):
            self.ask(mode="direct",policy=o.Policy(budget=1,ceilings={"groq":1,"gemini":1}))
        self.assertEqual(self.direct.call_count,1)
        self.assertNotIn("private",str(o.recent()))

    def test_explicit_gpu_rejects_incompatible_capabilities(self):
        with patch("zeno.providers.direct.probe_gpu_endpoint",return_value={"ok":True,"mode":"llm","tools":False}):
            with self.assertRaises(ProviderError):
                self.ask(provider="gpu_worker",tools=[{"name":"safe"}])
        self.direct.assert_not_called()

    def test_limited_policy_resumes_untried_after_429(self):
        self.direct.side_effect=[ProviderError("rate_limit","429"),{"content":"correct"}]
        self.assertEqual(self.ask(policy=o.Policy(allowed={"gemini","groq"})),"correct")
        self.assertEqual([c.args[0] for c in self.direct.call_args_list],["gemini","groq"])

    def test_feedback_through_chat_and_voice(self):
        import tempfile
        from pathlib import Path
        from zeno.memory import Memory
        from zeno.brain import Brain
        from zeno.conversation import run_turn
        with tempfile.TemporaryDirectory() as d:
            m=Memory(Path(d)/"memory.db")
            try:
                b=Brain(m)
                with patch.object(b,"handle",side_effect=lambda text:self.ask()):
                    self.assertEqual(run_turn(b,"Explain evaporation","text")["reply"],"wrong")
                    self.assertIn("feedback",run_turn(b,"That answer was wrong","voice")["reply"])
                    self.assertTrue(o.recent()[-1]["corrected"])
                    self.assertEqual(run_turn(b,"Explain rainfall","voice")["reply"],"correct")
                    self.assertIn("feedback",run_turn(b,"That answer was correct","text")["reply"])
                    self.assertTrue(o.recent()[-1]["verified"])
                    self.assertEqual(self.direct.call_count,2)
            finally:
                m.close()

    def test_429_and_partial_stream_no_replay(self):
        self.direct.side_effect=ProviderError("rate_limit","429")
        self.services[0].side_effect=None
        self.services[0].return_value={"content":"fallback"}
        self.assertEqual(self.ask(),"fallback")
        self.assertEqual(self.direct.call_count,1)
        self.assertEqual(o.recent()[0]["status"],"rate_limit")
        self.assertFalse(o.recent()[0]["verified"])
        def chunks():
            yield "first"
            raise ConnectionError()
        buf=[]
        sink=reply_text_sink.set(buf.append)
        try:
            with patch.object(r,"call_streaming",side_effect=lambda *a:collect_reply(chunks(),"beta","groq")) as st:
                self.assertEqual(self.ask(),"first")
                self.assertEqual(st.call_count,1)
        finally:
            reply_text_sink.reset(sink)
        self.assertEqual(buf,["first"])
        self.assertIsNotNone(o.recent()[-1]["first_ms"])
        self.assertEqual(o.recent()[-1]["status"],"partial")
        self.assertFalse(o.confirm(o.receipt.get(),True))

    def test_auth_cooldown_not_rate_limited_and_laplace_rank_and_budget_skip(self):
        # 1. Auth & gone cooldowns must NOT trigger rate_limited/GPU chat fallback, and route_status() must not crash!
        import hashlib
        self.services[0].side_effect = None
        self.services[0].return_value = {"content": "svc"}
        g_ident = ("gemini", hashlib.sha256(b"key-g").digest())
        with patch.object(r, "_cooldown", {g_ident: (r.time.monotonic() + 300, "auth")}), \
                patch.object(r, "resolve_key", side_effect=lambda n: "key-g" if n == "gemini" else ""), \
                patch("zeno.providers.direct.probe_gpu_endpoint", side_effect=AssertionError("GPU should not be called")):
            st = r.route_status()
            self.assertIn("gemini", st["cooldowns"])
            self.assertEqual(self.ask(), "svc")
        self.assertNotIn("rate limit", str(r._route_history[-1]).lower())
        with patch.object(r, "_cooldown", {g_ident: (r.time.monotonic() + 300, "gone")}), \
                patch.object(r, "resolve_key", side_effect=lambda n: "key-g" if n == "gemini" else ""):
            self.cfg["mode"] = "direct"
            with self.assertRaises(ProviderError) as ctx:
                self.ask()
            self.assertIn("gemini: gone cooldown", str(ctx.exception))
            self.cfg["mode"] = "auto"
        # Check Laplace prior: 1 win + 7 losses loses to unknown healthy peer.
        req = o.Request("chat", o.Policy())
        req.identities = {"bad": b"b", "new": b"n"}
        o.record("chat", "bad", "m", "answered", 100, 100, identity=b"b", verified=True)
        for _ in range(7):
            o.record("chat", "bad", "m", "timeout", 100, 100, identity=b"b", verified=False)
        ranked = o.rank(["bad", "new"], req)
        self.assertEqual(ranked, ["new", "bad"])
        # Non-rankable receipt (identity=None) reports is_rankable == False.
        tok = o.record("chat", "local", "m", "answered", 50, 50, identity=None, verified=None)
        self.assertFalse(o.is_rankable(tok))
        tok2 = o.record("chat", "gemini", "m", "answered", 50, 50, identity=b"x", verified=None)
        self.assertTrue(o.is_rankable(tok2))
        # Budget-excluded second direct route must NOT pollute _chat_samples!
        r._chat_samples.clear()
        self.direct.side_effect = ProviderError("unavailable", "down")
        pol = o.Policy(budget=1.0, ceilings={"gemini": 0.6, "groq": 0.6, "opencode-desktop": 0.0})
        with patch.object(r, "resolve_key", side_effect=lambda n: "key-" + n if n in ("gemini", "groq") else ""):
            self.assertEqual(self.ask(policy=pol), "svc")
        self.assertEqual(len([s for s in r._chat_samples if s[1][0] == "groq"]), 0)
