# Zeno roadmap checks on Windows

This is the source checkout after 1.1.1. [The roadmap](ZENO-FOUNDATION.md) sets the goals. This record distinguishes the behavior exercised locally from the broader goals. [Connected app examples](ZENO-CONNECTED-APPS.md) describe the prerequisites and commands. Each row lists a reproducible check and the boundary of its evidence.

| Stage and owner | Local exercise and observable result | Scope still open |
|---|---|---|
| 0 · QA | test_operator_foundation and test_dashboard exercise “check my inbox”, changed account, unavailable provider and two submissions of one request. The model fallback is forbidden in the mail tests. | No historical raw mailbox transcript was retained. |
| 1 · Conversation | Twelve concurrent claims yield one owner. A restart preserves the claim. Replaying speech does not repeat the action. | Request identity must come from the client. Separate intentional requests are allowed. |
| 2 · Mail | test_operator_foundation covers IMAP and Workspace, UID selection after new arrivals, interruption, sender filtering and ambiguous accounts. | Synthetic mailboxes. OAuth renewal and provider permissions need live checks. |
| 3 · Diagnostics | test_roadmap and check_operator_ui exercise a successful read followed by a failure. The inspector retains last success. The exported JSON contains operation, timings and outcome fields. | Last success is workspace and operation scoped. No account identity or raw response is exported. |
| 4 · Memory | test_persistent_profile and test_companion_continuity cover restarts, corrections and forgotten facts. test_business_operations covers date changes, vetoes, approval replacement, rollback and history after reopening SQLite. | Exact phrase and date matching on supported local records. No automatic inference about unrelated promises. |
| 5 · Voice | test_operator_foundation exercises interruption, stale queues, repeated sentences, intentional quotation and corrected answers. Ten consecutive turns pass through the real queue with a test renderer. check_app_speech sends synthetic speech through Windows SAPI and the offline recognizer. | No live room noise, microphone, speaker matching or subjective pacing check. |
| 6 · Connections | test_app_conversation exercises the registered app reads. check_operator_ui opens ten app drawers. test_roadmap exercises owner-only phone counts, both Gmail accounts and private command deflection before model routing. | Phone summaries have narrower scope. No physical device or third-party account was exercised in this pass. |
| 7 · Events | test_quiet_digest_replays_100_arrivals_through_outage verifies a mailbox replay. test_app_watch covers baseline, outages, restart and acknowledgment. | Aggregate monitoring can miss changes that cancel out. No external emergency escalation rehearsal. |
| 8 · Delegation | test_agent_execution and test_app_conversation cover account changes, stopped workers, expiry, denial, changed targets and uncertain writes. The Chrome pause control and persisted pause were exercised. | Running work can finish. An uncertain external change needs provider review. Automatic reconciliation after a remote crash remains open. |
| 9 · Productivity | Moving a fixture meeting changes preparation. An explicit correction prepares a separate Google Calendar request. Tests verify the version guard, changed event refusal and confirmation. Chrome compares two local files privately. | Google updates use simulated transport. Only one owned, non-recurring event is supported. |
| 10 · Customer operations | test_app_watch and test_agent_execution check exact sender and order matching, ambiguous matches and one reviewed draft to the verified address. | The checks use a bounded sample. No automatic identity merging or end-to-end support SLA tracking. |
| 11 · Instagram | List and read a private thread. Prepare a reply, deny or approve, replace after correction and check for a matching receipt. Timeouts, missing permissions, stale messages and changed accounts have separate tests. | Simulated Page-linked accounts only. No live messaging or post publication. |
| 12 · Commerce | Tests cover partial refunds, unknown costs and reconciliation across local purchase orders, deliveries, returns, bills and credits. Changed evidence blocks a stale follow-up draft. | Single-SKU local orders. Manual evidence entry. No live payment, stock mutation or fulfillment. |
| 13 · Finance | test_invoice_copies_and_currency_separation reviews two copies, rejects conflicting totals and groups open invoices by currency. | Structured entries only. No PDF invoice extraction, bank feed or exchange-rate conversion. |
| 14 · Paper trading | test_roadmap rejects stale or future quotes for the local price path. Long and short scenarios include round-trip costs and report budget excess. test_app_conversation covers the paper account adapter. | Scenarios assume specified prices. No broker order or live trading. A scenario budget is advisory. |
| 15 · Research | test_policy_revision_and_unbacked_claim checks explicit dated replacement on the same origin. Invalid tags or unsupported numbers fall back to excerpts. | Dates are derived from search metadata or excerpt text. This does not independently establish authority or verify every claim. |
| 16 · Studio | test_gpu_runtime uses loopback requests, malformed bytes and a generated 0.6 second MP4. PyAV checks stream dimensions, duration and decodes a frame before the file is published locally. | Requires PyAV. First-frame decoding cannot prove full playback, audio quality, captions or lip sync. |
| 17 · Engineering | test_verifier_requires_changes_and_passing_tests uses a disposable project. No changes, zero tests and a failing assertion all block a pass. Raw CLI success is marked unverified. | Verification covers Python changes and targeted tests. There is no automatic code rollback or deployment. |
| 18 · School | test_exam_shift_recomputes_private_revision_plan changes an exam twice. Pending chapters move, completed chapters and unrelated subjects stay out of the result. | Recalculate on request. No parental controls or oral exam grading were verified. |
| 19 · Desktop | test_phase7 restores a fixture snapshot with a missing folder and successful app and browser handoffs. The result is partial. Revoking screen watch stops the next capture. | Handoffs use test doubles. No real screen, home device or browser session was controlled. |
| 20 · Agents | Three concurrent proposals resolve the target once. Three Sales workers requesting the same deal receive one approval and one receipt. Denial and disabled workers are tested separately. | Lookup coalescing is in-process for the same monitored case. No universal cost ceiling across unrelated agents or model calls. |
| 21 · Routing | test_gpu_runtime, test_routing_and_speech and test_core exercise endpoint swaps, cooldown, 429 overflow, scope restrictions and fallback using fixtures and loopback. | No paid inference, T4 session, production latency or peak memory benchmark. |
| 22 · Release | test_disposable_profile_upgrade_and_sqlite_rollback snapshots a synthetic pre-migration SQLite file, upgrades it, changes it and restores it separately. The original fact returns without the later edit. | Source database only. Clean install, signing, installed app parity, whole-profile restoration and distribution remain untested. No executable was built. |

## Reproduce from the project root

Use the local virtual environment with the development dependencies, PyAV, Playwright, Chrome, Windows SAPI and an already cached offline recognizer. The browser and voice scripts create test profiles. They exercise the source directly.

```powershell
$env:PYTHONUTF8 = "1"
.venv/Scripts/python.exe -B -W ignore::ResourceWarning -m unittest discover -s tests -v
.venv/Scripts/python.exe -B -m scripts.check_operator_ui
.venv/Scripts/python.exe -B -m scripts.check_app_speech
node --check zeno/ui/os.js
```

The [operator log](ZENO-OPERATOR-EVIDENCE.md) records run counts. Earlier live results belong to the versions and profiles described in those entries.
