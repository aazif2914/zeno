# Operator development log

Development snapshot after v1.1.1. The v1.1.2 Windows installer includes the desktop changes. The Android downloads remain at v1.1.1.

## Date changes, Instagram replies and supplier reconciliation

Windows source discovery passed **797 of 797 tests** in 249.731 seconds. This includes 14 tests in [test_business_operations.py](../tests/test_business_operations.py). The original source reminders checksum was unchanged. The dashboard script passed the JavaScript syntax check.

| Exercise | Observed result |
|---|---|
| Corrections | The test retired stale approvals, excluded an individual item, changed a local event and a campaign, retained the reason after reopening the database and rolled back a simulated file failure. Google Calendar required separate review. The simulated request included the original event version. Changed or ambiguous events stopped the edit. |
| Instagram | Simulated linked Page and messaging responses verified private reads, reply approval, changed accounts and messages, denial, expiry of the incoming message window, stale reply replacement, uncertain receipts and duplicate suppression. No live message was sent. |
| Suppliers | An approved local bill for ten units and receipt of eight showed the two-unit discrepancy. The second receipt closed the gap after review. Separate tests covered credits, returns, duplicate references, stale proposals, currency mismatch and a simulated Gmail draft. |
| Chrome at 1366×768 | Opened Inbox shortcuts, created a temporary purchase order, confirmed it through the dashboard and opened supplier issues, date history and Instagram. The app rehearsal reported zero model calls. |
| Offline speech | 41 of 41 synthetic commands matched. The Instagram sample reached the private message reader. It did not speak the incoming body. No live microphone or external account was used. |

See [the command guide](ZENO-CONNECTED-APPS.md#dates-and-approvals) for setup and limitations. No installer, executable or release was produced.

## Earlier roadmap verification on the Windows source checkout

The final discovery run passed **783 of 783 tests** in 237.683 seconds with zero failures, errors or skips. This includes the ten-turn speech queue, the three-worker CRM receipt and the dashboard draft account-change checks. The source reminders file matched its pre-run SHA-256 checksum. The dashboard JavaScript syntax check passed. Focused runs below overlap the full suite.

Use the [23-stage evidence table](ZENO-ROADMAP-CHECKS.md) to see what each test covers and where real accounts or hardware are still needed. [Connected app instructions](ZENO-CONNECTED-APPS.md) include the new Command and Inbox controls.

| Exercise | Observed result |
|---|---|
| Chrome at 1366×768 | The real local dashboard opened ten setup drawers, displayed private results, downloaded a diagnostic summary with only the allowed fields, paused and resumed automation, compared two files, and processed approval and denial. The test CRM received one approved deal. |
| Offline recognition | 38 of 38 Windows SAPI samples reached the expected operation. Includes “Prepare my next meeting”, Instagram conversations and comments, the cash forecast and a Physics revision plan. The local speech test blocks general model fallback. |
| Speech queue | 102 focused tests passed after the last opening filter change. The ten-turn rehearsal used synthetic text with the real playback queue and fake rendering and playback. It preserves a standalone answer and an explicit request to repeat. |
| Worker execution | Three workers with the same specialist, tool and deal parameters shared one pending approval and receipt. Separate explicit requests after completion still require new review. Simultaneous monitored proposals used one target lookup. |
| Private requests | Synthetic phone tests exercised owner and tier checks, IMAP and Workspace selection, and desktop-only requests without model calls. Draft approval checks rejected changed accounts and reported timeouts and empty IDs as partial. No email was sent. |
| Release boundary | Disposable SQLite rollback succeeded. Existing executables, archives, releases and remote repositories were left alone. No live account, physical microphone, phone or cloud GPU was required. |

## Previous run · approved specialist execution

That Windows run passed **764 of 764 tests** in 274.576 seconds. The source workspace reminders file had the same SHA-256 checksum before and after this run. A greeting regression test also verifies that a due notice preserves the wake acknowledgement.

[Actions and voice examples](ZENO-CONNECTED-APPS.md#approving-work-from-an-agent) describe the supported requests. The new execution path uses the existing approval dispatcher. It never treats a review, queued job or unconfirmed provider write as completed work.

| Check | Result |
|---|---|
| Chrome at 1366×768 | Requested, approved, saved and closed an Inbox task. Delegated two deals through chat and denied one. The disposable CRM contained exactly the approved deal. |
| Windows SAPI → offline speech recognition → conversation | All 33 generated samples matched the expected operations. The CRM test checked the captured name and amount, no deal before approval and one after a simulated local decision. This was not a live microphone or playback test. |
| Local execution | Tested direct delegation to the CRM, flashcards, decision log, reminders and domain notes. Covered specialist scope, repeated approvals, a stopped bot, duplicate requests across SQLite connections, expiry, restart, opt-in scheduling and changed reviews. |
| Provider simulations | Google Tasks, Gmail draft creation, WooCommerce holds, Instagram reports and Guardian retries used synthetic accounts and simulated transport. No live provider writes, new permissions, package or upload. |
| Test isolation | An earlier test restored the entire Python module cache. Two synthetic reminder records reached the source workspace. Removed only those two by ID, timestamp, duration and text. The test now substitutes only the optional device module and verifies the temporary reminders path before execution. |

Run `.venv/Scripts/python.exe -B -m unittest tests.test_agent_execution` for this increment. Live permissions, other specialist tools and the broader roadmap need separate verification.

## Proactive monitoring and local agent reviews

The Windows suite passed **747 of 747 tests** in 259.876 seconds. After the last spoken summary changes the focused checks passed **25 of 25** and the offline audio rehearsal matched **30 of 30** commands. The rehearsal checks the operation and selected results, including the spoken unread count change. Recognition can still misspell words that the command handler resolves.

Use [Inbox setup and voice commands](ZENO-CONNECTED-APPS.md#proactive-monitoring) to enable individual checks. No new monitoring runs in existing profiles by default.

| Check | Outcome and limits |
|---|---|
| Gmail IMAP on Windows | Read the installed account's unread count in a disposable workspace. Established a baseline, reopened the database, verified an early check was skipped, moved the test clock past the next scheduled check, read the count again and paused. No chat turns or model calls. |
| Chrome at 1366×768 | Passed monitoring setup, two changes, badge, specialist cards, private detail, clear and pause. Also passed the existing alert, briefing, ten app drawer and private inbox checks against synthetic services. |
| Cross-app fixtures | Compared unread sender headers with processing orders, rejected a lookalike display name and detected missing billing information. Compared stock by product or variation ID. Checked that private identifiers were absent from monitor state and speech. Calendar, Tasks and Instagram also used synthetic accounts. |
| Scheduler and roles | Covered partial outages, restart, simultaneous poll attempts, pause during an active read, changed credentials, stale acknowledgements, disabled roles, scope restrictions and the local bot mission. |

Run `.venv/Scripts/python.exe -B -m unittest tests.test_app_watch tests.test_app_conversation` for the 25 focused tests. Run `.venv/Scripts/python.exe -B -m scripts.check_operator_ui` for Chrome and `.venv/Scripts/python.exe -B -m scripts.check_app_speech` for synthetic speech in Windows. The latter uses Windows SAPI and a cached offline recognizer. It does not test microphone capture or speaker playback.

These four specialist reviews are local rules. Phone notifications, unattended account changes and live checks of unconfigured services remain outside this pass.

## Earlier connected apps pass

The full run passed **737 of 737 tests** in 194.306 seconds. Windows SAPI samples through local faster-whisper base.en then exposed two missed routes and one misspelled Spotify query. After narrow voice-only corrections, **64 of 64 targeted tests** passed and **24 of 24 generated audio samples** matched, including the unread filter and Spotify query checks. The physical microphone and actual playback remain untested in this pass.

See [voice and chat commands](ZENO-CONNECTED-APPS.md) for the supported requests and required access. This increment covers portions of stages 4 through 12 and 14. It does not finish the wider roadmap.

| Check | Outcome and limits |
|---|---|
| Installed Gmail credentials with the updated source | Live IMAP reads through both local HTTP endpoints returned HTTP 200, operation mail.list and status done. The voice test injected a transcript. Mail headers were read privately with a temporary database. Zero model attempts and zero saved chat turns. |
| Other accounts and devices | Eight entries needed account or device settings. Android USB lacked platform-tools. No live writes, microphone recording, paid model call, package or upload. |
| Local integration rehearsal | All 23 examples across ten app drawers passed through chat and the wake handler using synthetic providers. An independent 23-request rehearsal passed the dashboard Listen endpoint, and a stale microphone epoch returned 409. |
| Chrome at 1366×768 | All ten setup drawers showed the registry examples. The first chip in each filled the input and produced a private result on submission. Quiet hours, alert clearing, pause, and the interrupted inbox flow passed. |
| Approval and outage fixtures | Covered stale or unclear targets, denied actions, a changed Workspace credential, unconfirmed receipts and duplicate approval attempts. Replayed 100 mail arrivals across one failure, keeping the correct count. |
| Daily briefing | Tested an installed-account Gmail count via the local Listen endpoint with a simulated transcript. The “what changed?” chat follow-up also passed live. No content or counts printed to the test log. The five-service combination, offline results and interaction timeout used fixtures. |
| Order lookup | Synthetic order data and IMAP headers. An exact sender matched and a display name containing the same address was excluded. A changed billing address stopped the follow-up. |

Still pending are a live microphone and playback test, live setup for the other services, phone and autonomous agent parity for these new local commands, and wider event coverage. Google Workspace uses a separate temporary OAuth access token. An IMAP password cannot create a Google draft. No Instagram DM access was added.

## Short rehearsal

1. Start the updated source in a private workspace. Open Apps and review Gmail access. A connected badge confirms a read check. It does not grant sending or background access.
2. Say or type “Check my inbox.” With both credential types configured, specify “Check IMAP inbox” or “Check Workspace inbox.” The dashboard shows up to ten messages. It clears the private panel after two minutes or on dismissal. Voice gives a discreet summary.
3. Ask “Only unread”, “Read the second one”, “Check again” and “Show emails from Ada.” The ordinal refers to the last displayed list in this thread. References expire in ten minutes. After a different topic, say “Read the second email” explicitly. After a restart, list the inbox again. Reading does not mark a message read.
4. Select **How Zeno handled this** in Conversation. For a supported inbox request, expect a mail operation, status, timing and a count with no model route. The trace is per response. It is not a full audit of every action in the app.
5. Optional — open **Inbox → Gmail alerts → Enable alerts** or say “Enable Gmail alerts.” Only the IMAP connector currently supports this. Existing mail becomes the starting point and does not generate alerts. The desktop scheduler checks around every five minutes when running. The dashboard checks local status every 30 seconds while visible. The badge and toast report a count, without senders or content. Acknowledging clears the count, leaving Gmail unread flags unchanged.
6. Say “Pause Gmail alerts” to stop polling and clear the count. Enabling again starts from the current inbox. A changed account or UID validity requires a fresh baseline.
7. Try “Say that again” after an ordinary answer. Zeno retrieves the previous reply in the current thread without executing the older command. A private mailbox selection never replays the body as speech.

## Finding a failure

| Symptom | Inspect first | Diagnostic question |
|---|---|---|
| No answer or double submission | [os.js](../zeno/ui/os.js), [dashboard.py](../zeno/dashboard.py), [memory.py](../zeno/memory.py) | Was a request ID supplied twice? HTTP 409 means the original may still be running. Inspect history before deliberately resubmitting. |
| Model denies inbox access | [conversation.py](../zeno/conversation.py), [mail_conversation.py](../zeno/mail_conversation.py) | Did this wording enter the local read handler? Record a synthetic paraphrase to test. |
| Wrong message or empty results | [mail_reader.py](../zeno/mail_reader.py), [google_workspace.py](../zeno/google_workspace.py) | Verify provider, UID validity, account identity, sender filter, read permissions and result bounds. |
| Alerts delayed | [mail_watch.py](../zeno/mail_watch.py), [scheduler.py](../zeno/scheduler.py) | Check the last successful time, scheduler process and backoff. A browser-only launch without a scheduler cannot poll in the background. |
| Answer starts by repeating the request | [dialogue.py](../zeno/dialogue.py), [speech_stream.py](../zeno/speech_stream.py), [brain.py](../zeno/brain.py) | Is the repetition in the generated answer, audio only, or a second HTTP request? Preserve verbatim tasks. |
| Unexpected tool or provider | [turn_lifecycle.py](../zeno/turn_lifecycle.py), [conversation.py](../zeno/conversation.py) | Compare the recorded operation and model attempts. No trace entry means no observation, not proof of inactivity. |

## Current boundaries

- Mail is intentionally a direct, read-only route for supported local conversation inputs. This prevents third-party models from receiving messages. It does not grant arbitrary agents access, auto-send mail, read attachments, summarize complete threads or satisfy every wording.
- IMAP uses UID references and a bounded plain-text preview from the first 128 KiB. Workspace uses a provider snippet. Headers alone cannot establish urgency or customer intent. Results are not persisted as ordinary conversation memory. Dashboard preview text can still be seen by anyone looking at the screen.
- Mail checks compare the latest view, not an exhaustive change history. Alerts count new IMAP IDs still present at check time. Mail moved or removed between checks can be missed. No phone notification, always-on cloud worker or priority classifier is claimed.
- The duplicate guard covers the main dashboard chat submission while pending and repeated request IDs for 24 hours. It does not prevent all semantically similar commands, redelivery from external services or provider-side double writes. A crashed, already claimed request needs reconciliation. No universal exactly-once guarantee.
- The correction guard catches exact repeated answers in recognized follow-ups. It does not solve every repetitive model answer or acoustic echo. No new voice engine was installed.
- The next release gate is real account verification with explicit scope, followed by independent provider permissions, cross-channel routing and durable effect reconciliation. Keep broker actions paper-only.

## Reproducible local checks

Run with the project's Python environment from the repository root.

```powershell
.venv/Scripts/python.exe -B -m unittest tests.test_operator_foundation tests.test_conversation tests.test_mode_repairs
.venv/Scripts/python.exe -B -m unittest tests.test_dashboard.DashboardHTTPTests.test_duplicate_chat_not_executed_or_spoken_twice
node --check zeno/ui/os.js
.venv/Scripts/python.exe -B -m scripts.check_operator_ui
.venv/Scripts/python.exe -B -m scripts.check_app_speech
.venv/Scripts/python.exe -B -m unittest discover -s tests
```

The foundation suite uses disposable databases and simulated IMAP and Google responses. It covers 20 phrasings, ambiguity, account changes, stale IDs, filtered lists, private previews, duplicates, concurrent requests, restart, correction handling, periodic polling, failure, pause, acknowledgment and the authenticated dashboard endpoint. A separate 1366×768 Chrome rehearsal exercised the source UI and local server using synthetic messages. No private inbox was opened.

## Earlier foundation verification

- The full local suite passed 718 of 718 tests in 175.985 seconds. After a final change to the spoken preview wording, 43 of 43 tests passed across operator foundation, conversation, wake stream and mode repairs.
- A simulated wake turn followed by “read the second one” returned the count then a private response directing the user to dashboard chat. Speech output was intercepted. No mail text was spoken or saved to turn history and the model stub was never called. This did not test a physical microphone or speaker.
- The dashboard script passed in Chrome at 1366×768, including the mail reference after a new arrival, private panel dismissal, trace, alert baseline, badge, acknowledgment and pause. JavaScript syntax passed Node's syntax check.
- A disposable database with the two additions absent retained a saved fact and conversation through schema creation and two reopens. SQLite integrity passed, the duplicate guard survived restart and alerts stayed off. This simulated the old schema without opening the owner's database.

## Upgrade and rollback

The memory schema adds two isolated tables, mailbox_watch and chat_requests. Creation is idempotent. Neither table stores message bodies or command text. Before a real deployment, test migration against a disposable copy of the previous database. Pause alerts and shut down the app before reverting source. Keep the database intact. Older versions ignore the extra tables. A future release must verify installed-profile migration and packaged behavior separately.
