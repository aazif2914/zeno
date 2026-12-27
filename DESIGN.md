# Zeno interface

## Command deck

The default desktop dashboard opens on Command. Home uses a compact dock
and a collapsible conversation panel. Select a sphere or choose a name
below the center sphere to focus a specialist. Create bot opens the worker
form with that specialist selected. Chat and voice still use Zeno's normal
command dispatcher. The sphere colors identify specialists. The central
wave reacts to microphone levels and playback, and motion pauses outside
Command. Reduced motion keeps the state labels and static artwork.

Apps groups services by the latest check. Saving credentials and testing
access are separate actions. The classic dashboard and Command deck share
the setup guides. Model keys live under Voice & Keys. An online key check
requires confirmation.

Workflows opens templates as drafts. Save & run saves the displayed steps
before running. Schedule task creates a separate command schedule. Run
history shows the latest recorded runs across workflows. External steps
still use Inbox approval.

Run `python scripts/check_os_ui.py` with Playwright and Chrome or Chromium
installed to exercise the local dashboard at four viewport sizes. Pass a
directory as the first argument to capture screenshots. It uses a temporary
database, a temporary workflow store, simulated audio levels, and fixture
service responses. No external accounts are required.

## Classic dashboard

Companion puts Talk, typing, the latest reply, reminders, and conversation
history in one place. The presence changes with microphone activity, reply
generation, and playback. The audio animation uses amplitude and service state.
Conversation search in Memory shows what the user said alongside sourced facts.

The Windows companion opens maximized by default. The sphere sits between
the clock and quick links on wide screens. Narrow screens retain a model
shortcut above the sphere and put navigation in the workspace menu. Talk
and Conversation stay below the greeting. Pointer movement bends the shell,
taps send waves, and microphone and playback levels change its shape.
Reduced motion stops continuous animation. System overview scrolls separately.

Models shows active router attempts, the last response and up to 16 recent
attempts in this process. The local event stream signals changes. A token-
protected endpoint returns route metadata without prompts or API keys. The
model label represents the requested model or the model the provider returned.
A service default can leave the actual model unknown. Reading the page does
not invoke a model. Connection tests and model tests are separate controls.

In Memory, pin a fact to move it above other matching facts. A pin persists
in SQLite and does not force unrelated facts into future conversations.
A failed turn can be reopened as an editable draft. The user submits it again
explicitly. Sequences are available through Actions and still require approval.

Talk and the manual listening hotkey can interrupt active playback. Zeno
waits up to 800 ms for playback to release before the normal capture checks.
Muting cancels a pending interruption. Hands-free capture during playback requires a separate opt-in and a playback reference. The local echo filter removes a delayed, scaled copy of outgoing speech. Reverberation and multiple speakers can still confuse it.

Settings and secondary actions have addressable views. Workflows offers a
preview and shows each command’s outcome. Approvals lists consequential
actions before they execute. Tools lists examples, prerequisites, and expected
outputs. The command palette is available with Ctrl+K or Cmd+K.

The Windows desktop app hosts the same interface in a native WebView2 window.
The browser dashboard remains available from the CLI. The frontend is served
locally and has no build step or CDN dependency.

Run the Python suite with `python -m unittest discover -s tests`. Run
`python scripts/check_dashboard.py` with Playwright and a locally installed
Chromium browser for responsive and interaction checks. The browser check
uses a temporary workspace. On Windows, run
`python scripts/check_companion_preview.py dist/CompanionPreview/Zeno`
to launch a temporary copy of the portable build with the mic muted, a
loopback OpenCode fixture, and no scheduler. This checks native window startup
and uses Chromium against the packaged HTTP server for interaction checks. See [feature verification](docs/USAGE.md#verifying-features)
for checks that need an account, permission, or device.

## Connect & Groups

Zeno Connect (`zeno/connect/`) is the opt-in LAN phone companion: a
WebSocket gateway with single-use QR pairing, a browser portal at
`/mobile`, and an Android client. Phone chat runs in one persistent Memory
thread per paired device; approvals for phone-originated commands appear in
the same Approvals queue as everything else, and outcomes are pushed back
to the phone. Groups (`zeno/groups.py`) are named conversations with human
members (paired devices/people) and agent members (registry roles), a
shared message log, and an optional bound Memory thread. A deterministic
speak policy decides when agents answer (mentioned, asked directly, or
adding value after the conversation moved on — never pile onto their own
last message). Council Mode runs Operator/Growth/Risk members in parallel
with a moderator synthesis, and can deliberate inside a group
(`run_group_council`), posting member views and the synthesis to the log.
