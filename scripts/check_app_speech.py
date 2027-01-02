"""Offline Windows app speech rehearsal. No microphone, hardware writes, cloud models or account access."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ["HF_HUB_OFFLINE"] = "1"

from tests.test_app_conversation import AppTests
from zeno import app_watch, ears, voice
from zeno.app_conversation import READS, examples


def main():
    case = AppTests("test_catalog_dashboard_and_voice")
    case.setUp()
    matches = {}
    for entry in READS:
        matches[entry.example] = entry.key
        if entry.key == "instagram.threads":
            matches["Read Instagram conversation one"] = "instagram.messages"
    matches["Show supplier issues"] = "supplier.list"
    matches.update({
        "Is there anything important waiting in my email": "mail.priority",
        "Who has messaged us on Instagram lately": "instagram.threads",
        "What were my last few orders on WooCommerce": "woocommerce.orders",
        "Which suppliers still owe us a delivery": "supplier.delivery",
        "What devices can I play Spotify on": "spotify.devices",
        "Do I have any orders I still need to ship": "woocommerce.processing",
    })
    matches["Show corrections"] = "changes.history"
    matches.update(dict(zip(examples("gmail"), ("mail.list", "mail.list", "mail.status"), strict=True)))
    matches["Give me my daily briefing"] = "apps.briefing"
    matches["Show cash forecast"] = "finance.forecast"
    matches["Revision plan for physics"] = "school.revision"
    for phrase in ("Check my monitored apps", "Show app alerts", "Show agent reviews"):
        matches[phrase] = "apps.watch"
    matches["Ask operator to create a task"] = "agents.propose"
    matches["Show agent activity"] = "agents.activity"
    matches["Ask Sales to add a deal called Atlas for 250"] = "agents.delegate"
    matches["Pause app monitoring"] = "apps.watch"
    matches["List extensions"] = "extensions.list"
    matches["Show my storage map"] = "extensions.disk"
    matches["Check my 3D printer"] = "extensions.printer"
    matches["Show shared notes"] = "memory.shared"
    matches.update({
        "Did anyone email me": "mail.list",
        "Go through my inbox and tell me what's urgent": "mail.priority",
        "Check my Gmail then show my Spotify devices": "apps.roundup",
        "What needs shipping": "woocommerce.processing",
        "Check my inbox, tell me what needs shipping and who messaged me on Instagram": "apps.roundup",
    })
    failures = []
    try:
        from datetime import date, timedelta
        from zeno import extensions, shared_notes
        for key in ("disk","printer","sync"):
            extensions.toggle(case.fixture.memory,key,True)
        sync=case.fixture.path.parent/"shared"
        sync.mkdir()
        shared_notes.connect(case.fixture.memory,str(sync),"temporary speech fixture")
        case.enterContext(patch("zeno.device_plugins._printer",return_value=("Printing",40,"test",{})))
        case.enterContext(patch("zeno.storage_map.scan",return_value=dict(
            area="Downloads",count=1,total=1234,skipped=0,partial=False,rows=[])))
        original = case.response
        def response(url):
            if url.path.endswith("/t1"):
                msg={"id":"sample","created_time":"2025-01-01T12:00:00Z",
                     "from":{"id":"541","username":"Test sender"},"to":{"data":[{"id":"12345"}]},
                     "message":"Private example"}
                return {"id":"t1","messages":{"data":[msg]}}
            return original(url)
        case.response=response
        case.brain.suite.syllabus_add("Physics", "Optics")
        case.brain.suite.syllabus_set_exam("Physics", (date.today()+timedelta(days=7)).isoformat())
        app_watch.update(case.fixture.memory, "enable", revision=0, sources=["mail"], agents=True)
        case.fixture.ids = b"11 12 13"
        with TemporaryDirectory() as folder, patch.object(
            case.brain, "handle", side_effect=AssertionError("Fallback disabled")
        ), patch("zeno.app_changes.propose", return_value=None):
            for index, (phrase, expected) in enumerate(matches.items()):
                case.fixture.workspace.return_value = (
                    "fixture" if expected.startswith("workspace.") else ""
                )
                wav = Path(folder) / f"{index}.wav"
                if not voice._synth_sapi(phrase + ".", {}, wav):
                    raise SystemExit("Windows SAPI could not generate an offline sample.")
                heard = ears.transcribe_file(str(wav), allow_online=False)
                if not heard.get("ok"):
                    raise SystemExit(
                        "Offline speech recognizer unavailable or no transcript for " + phrase
                    )
                try:
                    turn = case.ask(heard["text"], channel="voice")
                    state = "waiting_approval" if expected in ("agents.propose","agents.delegate") else "done"
                    passed = turn["trace"]["operation"] == expected and turn["status"] == state
                    if expected == "apps.roundup":
                        keys = ["mail.list","spotify.devices"] if "Spotify" in phrase else [
                            "mail.list","woocommerce.processing","instagram.threads"]
                        passed = passed and [item["operation"] for item in turn["trace"]["checks"]] == keys
                    if expected == "school.revision":
                        passed = passed and "Optics" in turn["reply"]
                    if expected == "instagram.messages":
                        passed = passed and "Private example" in turn["reply"] and "Private example" not in turn["spoken_reply"]
                    if expected == "agents.delegate":
                        passed = passed and not case.brain.suite.deal_list()
                        passed = passed and case.brain._decide_action(turn["approval_id"],True).status == "done"
                        deals = case.brain.suite.deal_list()
                        passed = passed and len(deals) == 1 and deals[0]["name"].casefold() == "atlas" and deals[0]["value"] == 250
                    if expected == "agents.propose":
                        aid = turn["approval_id"]
                        passed = passed and case.fixture.memory.assignment(aid)["artifact"] is None
                        passed = passed and case.brain._decide_action(aid, True).status == "done"
                    if expected == "agents.activity":
                        passed = passed and "Inbox task" in turn["reply"]
                    if expected == "spotify.search":
                        passed = passed and "search for jazz" in turn["reply"].casefold()
                    if phrase == "Show unread mail":
                        passed = passed and ("search", None, "UNSEEN") in [
                            c.args for c in case.fixture.client.uid.call_args_list
                        ]
                    if phrase == "Show agent reviews":
                        passed = passed and "Operator" in turn["reply"]
                    if phrase == "Show app alerts":
                        passed = passed and "unread email count went from" in turn["spoken_reply"]
                    if phrase == "Pause app monitoring":
                        passed = passed and not app_watch.status(case.fixture.memory)["enabled"]
                except AssertionError:
                    passed = False
                if not passed:
                    failures.append(phrase)
                print("PASS" if passed else "FAIL", expected, heard["text"], flush=True)
            case.fixture.model.assert_not_called()
            assert not case.fixture.memory.recent_turns()
            print(f"{len(matches) - len(failures)}/{len(matches)} commands matched")
            if failures:
                raise SystemExit("Review the unmatched phrases.")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    main()
