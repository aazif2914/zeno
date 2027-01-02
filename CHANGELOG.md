# Changelog

All notable changes to ZENO are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com).

## [1.1.3]

- Bundled the Kokoro speech engine, English model and voice bank for offline use from first launch on Windows.
- Kept saved voice choices and separated speech cache entries when switching between Studio and Kokoro.

## [1.1.2]

- Windows setup now includes progress, retry, an optional desktop shortcut and launch on finish. The latest Windows download is a single installer.
- Power mode distinguishes saved GPU settings from live model responses. Connection diagnostics cover missing models, expired tunnels, rate limits and denied credentials.
- Reply details show the responding model and fallback attempts. Windows update guidance points directly to the installer.
- Includes the connected-app, desktop task verification, personal assistant and local benchmark work described in the linked guides in the README.

## [1.1.1]

- Fixed spoken replies cutting off after 400 characters, mid-word audio breaks and repeated endings.
- Added a first-launch choice of Instant, Power or Local. Existing users can keep their settings.
- Fixed GPU health refresh, GPU-first chat routing and one-time pairing timeouts.
- Added a starter model download for running Ollama installations. Local vision and tool proposals require compatible models.

## [0.6.2]

- Add FlowState project setups with saved folders, apps, tabs, and conversation restoration.
- Redesign the Companion sphere with a refractive surface, cursor parallax, and live microphone and playback response.

## [0.6.1]

- Enforce paper-only broker access and require approval for paper orders.
- Route learned-rule commands to the rule store before video learning.
- Apply only the exact Space Cleaner list approved by the user, with a file-change check.
- Scope conversation snapshots to the active workspace and report missing conversations as failures.
- Require the local OCR dependency in Windows builds.

## [0.5.9]

- Use a compact prompt for short offline Qwen questions and preload the installed model when local chat is selected.
- Keep Qwen resident longer between turns and warm it when offline routing is selected. Improve quiet-input capture and require the wake phrase to lead the utterance.
- Remember corrected names, projects and preferences across restarts, with provenance and working edit and forget controls.
- Restore drafts immediately when a conversation request is cancelled and discard the late model response.
- Show Second Brain note evidence when model generation fails. Keep archived notes out of active recall.
- Resume saved Wi-Fi phone pairings, clear service settings from Connections, and show reasons for model choices and fallbacks.
- Block later workflow steps after a failed or pending step. Keep concurrent website drafts in separate output directories.
- Open the selected workspace's memory, Second Brain and suite database on restart. Show which profile is currently running before the switch.
- Preview saved school drafts, allocate the selected lesson duration exactly, and summarize attendance without saving the roster to chat.
- Add an Ecommerce workspace with offline unit-profit and ad budget calculators and a read-only WooCommerce snapshot. Show unavailable stores separately from empty results.
- Count the entire CRM and trade journal in totals, reject wrong-side targets in position sizing, and preserve closed trades when a close request is repeated. Report declined paper trades as failures.

- Add dedicated voice/text Role Modes (`default`, `business`, `trader`, `school`, `student`) with mode-aware prompt hints and Second Brain domain prioritization.
- Add linked Second Brain (`data/domain_brain.sqlite3`) across trading, ecommerce, marketing, business, automation, school admin/academics/events, and student study domains with starter packs and Markdown export.
- Add persistent operational suites (`data/workspace_suite.sqlite3`): CRM deal pipeline, trading risk/position sizing & journal, school circulars/lesson plans/attendance summary, and student Leitner flashcards & exam/assignment tracker.
- Add one-click SQLite-safe backup/restore (`zeno.db`, `domain_brain.sqlite3`, `workspace_suite.sqlite3`) with path-traversal protection and Markdown report export.
- Add the **Modes & Second Brain** dashboard view (`#modes`) wired to live token-protected API endpoints.
- Unlock tool calling during voice/streaming chat and expand tools to cover modes, laptop control, smart home, trading, CRM, school drafts, study cards, profit math, reports, and Second Brain read/write.
- Restore natural, context-aware conversational guidance and remove duplicate canned replies.

## [0.5.8]

- Replace the voice menu with Oliver, Zeno and Emily using three different speakers.
- Retire speed and effect duplicates and migrate old saved profile selections.
- Fail clearly when a Windows speaker is missing instead of silently using the default voice.


## [0.5.7]

- Recall saved personal preferences and include naturally shared facts in the local profile summary.
- Guide API provider setup with console links and per-provider connection checks.
- Group device setup around Wi-Fi pairing, smart home, and optional USB access.


## [0.5.6]

- Build workflow previews locally without model requests.
- Show partial and denied tasks in workflow summaries.
- Restore the existing Windows installation if its replacement cannot be put in place.

## [0.5.4]

- Use saved names and projects in the welcome screen and spoken startup greeting.
- Save explicit profile details from phrases such as “Remember my name is Mira.”
- Require a confirmed leading wake phrase when the offline detector hears a similar phrase.

## [0.5.3]

- Report whether speech reached the wake detector and whether the speaker filter declined it.
- Allow a short, recognized wake phrase to open listening while still requiring a speaker match for the command.
- Preload the offline wake detector so a first-time wake need not load the model on demand.

## [0.5.2]

- Added an offline wake phrase recognizer to the Windows ZIP.
- Added individual memory corrections and removal with source and date retained on edits.
- Preserve completed workflow steps and mark in-flight runs interrupted after their process exits.

## [0.5.1]

- Use streaming speech detection for Talk, enrollment and wake listening. Report microphone startup failures.
- Exclude room tone from voice matching, allow additional voice samples and provide a local wake test in Voice studio.

## [0.5.0]

- Redesigned the companion stage, reactive sphere, and minimized Windows orb.
- Added hands-free interruptions, echo reduction, optional local voice matching and a Voice studio setup flow.
- Included the offline speech detector in Windows packages and improved Talk onset detection.
- Added local interaction preferences, follow-up suggestions and playback controls.

### Companion workspace update

- Redesigned the dashboard around voice, searchable conversations, and action results.
- Added separate conversation threads with rename, pin, delete, and older messages.
  Existing voice and terminal history stays in the Inbox.
- Added text attachments, a reminder form, and Home Assistant controls that prepare
  actions through Zeno's approval flow.
- Updated workflow and integration results to distinguish failed, partial, and pending
  work. Split background screen capture from cloud vision and excluded credential
  commands from conversation history.
- Made metadata-only videos retryable, kept generated skills as drafts, and separated
  website and video build status by job ID.

### Added
- **Live listening feedback + cleaner speech + interactive persona**: the
  command-bar status line now shows live mic state while companion mode
  listens (“Listening… I can hear you”, awake state, and the last heard
  words), so it is always obvious Zeno is hearing you. All spoken replies
  are cleaned of markdown, bullet hyphens, symbols and URLs before TTS —
  punctuation is never read aloud — and chat bubbles render without raw
  `**` markers. Zeno now greets aloud on launch, asks short follow-up
  questions, and offers next steps instead of only replying flatly.
- **Watch & learn mode**: “watch and learn \<YouTube link\>” learns a video
  beyond captions — native video understanding when the model supports it
  (Gemini direct video with a filled key, or the desktop service tried with
  a verified attachment check), falling back automatically to sampled
  frames + vision. Timestamped structured notes (concepts, on-screen
  steps/code, takeaways) are saved as sourced memory facts, so later
  questions answer from what was seen; completion is announced aloud.
- **Watch video → build same-design website + voice site builder +
  research**: “watch and build \<YouTube link\>” learns the video
  (captions) and reads its design from sampled frames via vision, then
  generates an original one-page site in that style under `data/sites/`
  and opens the preview — as a background job (“build status” tracks it;
  completion is announced aloud when voice is on). “build a website for
  \<topic\>” does the same via an OpenCode dev task with an LLM fallback.
  “research \<topic\>” scouts the web and saves the top sourced results to
  memory. Palettes and `help` updated.
- **Instant open/search voice commands + screen awareness**: “open YouTube
  search cats”, “play lofi on YouTube”, “search …”, “google …” and
  “open <url>” now execute immediately in the default browser (no LLM
  round-trip, no reply-only dead ends). Screen awareness follows the
  reference “process screen” idea in original code: background screen watch
  (frame-change detection, local OCR when Tesseract is installed, throttled
  vision on window change) keeps a fresh “what am I doing” context, an
  **On your screen** rail card with Look now / watch toggle, and voice
  commands `what do you see`, `process screen`, `what am i doing`,
  `screen watch on|off|status`. Vision captures are downscaled for speed.
- **Custom endpoint form**: the Custom provider row in Connections now has a
  base-URL box (placeholder `https://api.example.com/v1`) and a model-name
  box. Saving stores them in the private keys file (URL validated, trailing
  slash trimmed; re-saving the URL/model keeps the saved key), shows them in
  the status line, and **Test saved keys** then pings `<base>/models` — so a
  custom OpenAI-compatible provider connects entirely from the dashboard.
- **Companion mode**: the desktop app now starts background ears at launch
  (always listening by default), transcribes mic segments offline with
  faster-whisper `base.en`, beam 5 (~3 s per utterance on this laptop), wakes on “Hey Zeno”
  including common Whisper mishears (“Zano”, “Zino”, “Zenoh”), keeps a
  12-second hands-free follow-up window, and speaks replies aloud. New
  Voice Studio switches for always listening / spoken replies and the
  follow-up window; status shows the ASR engine, last heard phrase and last
  reply. Optional pack: `requirements-companion.txt`; SAPI listening remains
  the zero-install fallback.
- **Companion safeguards + better push-to-talk**: the follow-up window is
  bounded (2 follow-ups, 45-second cap, filler/long room speech ignored) so
  TV or background talk cannot keep Zeno awake or run as commands; companion
  turns now appear in the Operations log; the mic button transcribes with
  Whisper when the companion pack is installed (Windows SAPI fallback);
  greetings like “hey” get a friendly reply instead of a grounded abstain,
  and typed “Hey Zeno, …” commands have the wake phrase stripped.
- **General questions now get answered**: the brain no longer abstains on
  every unsourced question (“I don't have a source…”). Boss's own facts stay
  strictly grounded/cited, general knowledge is answered directly, and the
  persona prompt distinguishes the two. Hearing upgraded to Whisper
  `base.en` beam-5 with a Zeno-biased prompt/hotwords and a longer
  end-of-utterance silence (1.3 s) so sentences are not split at pauses.
  The command bar is now exactly two buttons — microphone toggle (always
  listening / off) and Send.
- **OpenCode desktop model selector**: Settings Hub → Brain model lists the
  live `provider/model` catalogue from the running desktop app, saves the
  choice (config `default_model`), and offers a Test model probe. The router
  and session transport now honour provider-qualified model ids. Terminal:
  `model`, `model set <provider/model>`, `companion on|off|status`.

### Changed
- Brahma-style shell (original design): collapsible sidebars, top taskbar
  with real state badge + live waveform, Ctrl+K command palette, Settings
  Hub page, Devices page (smart-home/phone/Spotify/broker/discord status
  with grid/list toggle + circuit advisor panel), per-service Test
  Connection cards, audio input/output device settings, and command-bar
  state glow.
- Depth pass on the gap features: streaming voice conversation over the
  VAD mic stream, continuous vision watch with described motion events,
  planner discovery of forged skills, live exception sentry, circuit SVG
  diagrams + flash instructions, Spotify queue/volume/devices, PDF
  merge/extract, Gmail IMAP inbox, image generation, Instagram DM list,
  shopping search, reverse triage, Tuya LAN control, phone call
  answer/reject, trash undo, multi-window tiling, bundled MCP files
  server, gesture check, anticipatory context, and reflection memory.
- Gap features from reference inspection (original implementations):
  Skill Crucible (forge sandbox-tested runtime skills), self-heal analysis
  and repair queueing, circuit advisor with pinouts/sketches, Office
  doc/xlsx/pptx/pdf generation, Spotify search/playback, Home Assistant
  smart-home control, geocoded routes, process freeze/thaw, brightness/
  Wi-Fi/theme controls, clipboard sentry, calendar events, voice
  conversation loop, minimal MCP stdio client, Discord bot, update checks,
  live spectrum visualizer, and expandable execution traces in the Army view.
- Wake word fixed Brahma-style: the background wake service now streams the
  microphone continuously with RMS voice-activity segmentation (sounddevice)
  and transcribes segments offline-first, instead of respawned 5-second
  SAPI listen windows (which missed boundary words). Voice Studio shows a
  live mic-level meter; the SAPI loop remains the zero-dependency fallback.
- Limitations upgrade pass (full autonomy): objectives now run as background
  jobs with persisted per-task status and progress (`objective status`);
  standalone commands are credited to their owning agent; an autonomy
  policy (publish/send/build/deploy/trade = auto|approval, default auto)
  executes connected actions through the normal approval executor; live
  market quotes/history and SMA backtests (Binance/Stooq, no key), Alpaca
  broker execution when configured (paper fallback otherwise); deeper
  competitor-price extraction; CRM leads pipeline; read-only Meta Ads
  insights; staging-branch deploys; optional validated LLM planner and
  semantic critic; background system-microphone wake-word service;
  per-launch dashboard token on mutating API calls.
- Agent Army: twelve specialist agents in six departments (Trading Desk,
  Content Studio, Business Ops, Software Dev, Research & Intel, Growth
  Engine) plus central Memory/Critic/Evolver/Guardian staff. One
  `objective <goal>` directive plans, assigns, executes and reviews work
  through existing Brain commands; publish/send/deploy steps queue for
  approval, Trader stays paper-simulation only, and Evolver proposals are
  stored for review rather than auto-deployed. New Agent Army dashboard
  view shows real per-agent status from the audit log.
- Default launch is now a desktop app: double-clicking `Zeno.bat` (or running
  `python main.py`) opens one native ZENO window with the scheduler inside —
  no separate Chrome tab or localhost URL to manage. The browser dashboard
  remains via `dashboard` / `app --browser` and as an automatic fallback.
  Autostart now opens the app window at login.
- Rebuilt the dashboard as a navigable operations workspace: a slim command
  bar with an operations log (not a chat composer), sourced memory search,
  approval inbox, connection forms, voice studio, automation preferences and
  privacy/activity views.
- Microphone input in the dashboard: push-to-talk with local system-mic
  fallback, opt-in always-on “Hey Zeno” wake-word listening while the tab is
  open, a system-mic test, and an optional Ctrl+Space global hotkey.
- New original geometric core artwork and dark engineering visual direction,
  informed by JARVIS and Territory Studio's Age of Ultron screen references.
  All fonts and artwork load locally; removed the external Three.js dependency
  and continuous rendering loop.
- Added explicit loading/failure states, duplicate-submit prevention, safe DOM
  rendering, keyboard shortcuts, URL-based view state and mobile navigation.
- Fast system metrics endpoint skips the Windows battery probe. Dashboard
  source is split into HTML/CSS/JS files; no frontend build tool is required.
- Added HTTP regressions and a browser verification script using isolated
  memory, including actual approval execution and responsive layouts.

### Added
- **Zeno rename**: package `aurelius/` → `zeno/`, entry `zeno.py`, exe spec
  `Zeno.spec`, voice profiles `zeno_*` (old `aurelius_*` ids auto-map),
  DB migration `aurelius.db` → `zeno.db`, new Z-hexagon emblem
- Quiet Command Deck redesign: single-page bento (hero reactor + greeting,
  ledger stats, sentence-case Manrope type, solid surfaces — blueprint
  grid/corner clutter removed); impeccable audit **0 anti-patterns**
- Command Deck bento redesign: single-page flight deck (sticky top bar +
  section chips, hero reactor with dynamic greeting + ledger stat rows,
  drawn SVG icons), light-laptop 3D loop (pauses off-screen/hidden,
  DPR≤1.5, 150 particles, compiled shaders), impeccable audit clean
  (0 anti-patterns; blueprint grid kept as the HUD surface)
- Command Deck HUD redesign: cinematic sci-fi command interface (original
  design) — boot splash, live clock, corner-bracket holographic panels,
  animated reactor orb with rotating tick dial/segmented rings/sweep/
  particles, stat gauges with bars, system ticker; all previous tabs,
  endpoints and the star notice preserved
- Command Center dashboard UI: sidebar-tabbed interface (Overview stats +
  animated War Room orb, Approvals inbox, Keys Hub cards, Voice profile
  cards, Automation/autostart switch, Audit & Privacy tables, Ask with
  quick chips), logo route, polished REPL banner; dashboard Approve/Deny
  now EXECUTES through the Brain (same path as console `approve`)
- Tier upgrades: see→act screen automation (approval-gated), morning
  routine, natural-language schedules + when/then rules, memory
  consolidation + privacy/audit dashboard, global push-to-talk hotkey,
  faster-whisper multilingual ears (Tanglish/Hinglish detection + Hindi
  voice auto-routing), emotion voice profiles, store autopilot +
  War Room revenue sparkline, Instagram reel posting, schedule/rule
  execution in scheduler tick
- Dashboard star notice bar (10s, dismiss/star persists per-browser;
  REPL prints once) pointing to github.com/aazif2914/zeno
- One-click exe build (Zeno.spec/PyInstaller onedir, smoke-tested),
  checksum helper (scripts/sign_zip.py → SHA256SUMS), live
  dashboard demo GIF (assets/demo.gif, scripts/make_demo_gif.py)
- Phases A–J parity build (original implementations): workstation basics,
  offline ears + wake word + meeting scribe + Hindi voice routing,
  approval-gated desktop/browser hands + macros + workspaces, Android
  bridge + Telegram/email/WhatsApp/SMS channels, gesture/background/
  proactive/memory-graph/self-evolution, commerce depth (site forge,
  promo reels, ad planning, order desk, supplier vault, flip hunter,
  store doctor, business intel, paper-trading simulator), own-network
  guard + PIN vault, IoT bridge + drone planner/simulator, HUD War Room
  dashboard, dev utilities (git sentinel, code summary, OpenCode task
  delegation, game/flight/bounty watchers)
- First-setup OpenCode auto-install: detect → checksum-verified CLI install
  (official sst/opencode releases, user-local under `data/tools/`) →
  desktop-app installer download-and-open assist; skippable with
  `ZENO_SKIP_OPENCODE_INSTALL=1` / `--skip-opencode`
- OS autostart (`autostart on|off|status`, dashboard toggle): per-user
  login registration (Windows Startup / macOS LaunchAgent / Linux systemd
  user unit) launching new `service` mode (dashboard + scheduler daemon)
- `docs/USAGE.md` — complete usage guide (capabilities, proper use,
  troubleshooting), linked from the README
- Instagram connections: (a) user-logged-in browser-profile worker for
  watching allowlisted accounts (system Chrome via Playwright, caps +
  approvals, no credential handling), (b) official Meta Graph API module
  for your own business account — profile/media reads and approval-gated
  publishing; Meta token in the Keys Hub

## [0.1.0] — 2026-12-11

Initial public release. Original codebase written from scratch
(see `PROVENANCE.md`).

### Added
- Personal-agent persona ("Boss") with persona-lock framing and leak detection
- Provider transports: OpenCode desktop-app service, local `opencode serve`
  free-model ladder, and direct APIs (OpenAI-compatible, Claude Messages
  with real tool-calling, Gemini) with automatic fallback routing
- Fillable API Keys Hub (status/test/set via CLI, dashboard, or `config/keys.json`)
- Screen awareness: service-vision screenshots with OCR and direct-API
  fallbacks; answers only from what is visible
- Grounded answering: sourced memory (SQLite, every fact carries its
  source), citation-or-abstain composition, numeric-claim verification
- Automated learning: YouTube video/channel ingestion (captions → sourced
  facts), Instagram post-link ingest, approval-gated whole-account watchers
  with per-run caps, density-capped scheduler daemon
- Automations with autonomy tiers: small reversible actions run
  automatically; publishing, price changes, sends, payments and deletes
  require approval (CLI + dashboard queues, full audit log)
- Company mode: WooCommerce store pulse (orders/low-stock), profit
  X-ray, competitor price watch, product scouting, grounded listing
  drafts with approval-gated draft push, morning briefing
- Voice collection: free engines (Edge neural, Piper offline, Windows SAPI,
  espeak-ng) with original DSP warp v2 (deep commander tone, pitch-floored);
  first-launch picker with played samples and auto-install, dashboard
  preview/picker
- One-line bootstrap (`run.ps1`/`run.sh`/`Zeno.bat`): creates venv,
  installs deps, probes OpenCode connectivity
- Local dashboard (stdlib http.server): briefing, Keys Hub, approvals,
  voice picker, chat
- 38 unit tests; GitHub Actions CI (Python 3.11–3.13)
