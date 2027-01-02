<p align="center"><img src="assets/mark.svg" alt="ZENO emblem" width="72"></p>

# ZENO

[![Download Zeno for Windows x64](https://img.shields.io/badge/Download_Zeno_for_Windows_x64-Setup.exe-16a478?style=for-the-badge&logo=windows)](https://github.com/aazif2914/zeno/releases/latest/download/ZenoSetup-x64.exe)

**[Download the Windows installer · ZenoSetup-x64.exe](https://github.com/aazif2914/zeno/releases/latest/download/ZenoSetup-x64.exe)**

Close Zeno if it is running. Open the EXE, choose **Install** or **Update**, then **Finish**. Setup adds a Start menu shortcut. Python and Git are optional for Windows users.

> **Already downloaded a ZIP?** GitHub's **Code → Download ZIP** and **Source code** archives contain developer files. Use the Windows installer above to run Zeno. This build is unsigned, so Windows may display a publisher warning. [Release notes and SHA-256 checksum](https://github.com/aazif2914/zeno/releases/latest)

[Setup guide](docs/ZENO-PERSONAL-ASSISTANT.md) · [Android Standard](https://github.com/aazif2914/zeno/releases/download/v1.1.1/Zeno-Connect-Standard.apk) · [Android Power](https://github.com/aazif2914/zeno/releases/download/v1.1.1/Zeno-Connect.apk)

![tests](https://github.com/aazif2914/zeno/actions/workflows/tests.yml/badge.svg) ![license](https://img.shields.io/badge/license-MIT-blue)

A local-first desktop AI companion for voice and text conversation, personal memory, laptop control, and everyday work. Original codebase, written from scratch (see `PROVENANCE.md`).

### What's new in v1.1.3

The [Windows installer](https://github.com/aazif2914/zeno/releases/latest/download/ZenoSetup-x64.exe) includes the Kokoro English model and nine voice choices. A fresh install uses Kokoro immediately. Open **Voice & Keys** to preview a different voice or select Studio. **Keep speech synthesis offline** prevents online speech synthesis. Chat models and microphone recognition have separate settings.

Windows builds fetch two [checksum-pinned voice assets](scripts/prepare_kokoro.py) into the build cache. The installer needs no model download. See the [voice credits](docs/voice-licenses/README.md).

### What's new in v1.1.2

- Windows setup shows progress and lets you choose a desktop shortcut and launch after installation.
- Power mode checks saved GPU connections while AI Keys is open. **Check now** refreshes the model name. If your notebook tunnel changes, pair again.
- The reply details show which model answered and when Zeno used a fallback.
- [Connected apps](docs/ZENO-CONNECTED-APPS.md), [personal assistant](docs/ZENO-PERSONAL-ASSISTANT.md) and [local evaluation](docs/LOCAL_COMPARISON.md) describe the expanded tools and their testing limits.

### What's new in v1.1.1

- Fixed spoken replies cutting off after 400 characters, mid-word audio breaks and repeated endings.
- Added a first-launch choice of Instant, Power or Local. Existing users can keep their settings.
- Fixed GPU health refresh, GPU-first chat routing and one-time pairing timeouts.
- Added a starter model download for running Ollama installations. Local vision and tool proposals require compatible models.

### Added in v1.1.0

- **Dual-GPU Cloud Cluster (0 GB heavy models on your laptop)** — keep everyday voice/chat on fast free cloud APIs while heavy coding, multi-agent workflows, vision loops, and media generation run on free cloud GPUs:
  - **GPU 1 · Flagship Brain (`deploy/ZenO_Kaggle_2xT4_Flagship.ipynb`)** — Kaggle `2× T4` (`30 GB VRAM`, `--tensor-split 1,1`) serving **`unsloth/Qwen4-35B-A3B-GGUF` (`Q4_K_M` + `mmproj-F16.gguf` Vision)**, or switchable dense `32B` **`Qwen2.5-Coder-32B`** / **`DeepSeek-R1-32B`** (`Q4_K_M`) behind a Bearer-authenticated Cloudflare HTTPS tunnel.
  - **GPU 2 · Parallel Worker (`deploy/ZenO_Colab_GPU_Server.ipynb`)** — RAM-aware Colab `1× T4` server: unlocks **`Qwen4-35B-A3B` (`UD-IQ2_XXS` + Vision)** when `>=24 GB` RAM is available (falls back to `qwen2.5vl:7b`, `qwen2.5-coder:14b`, or `gemma3:12b` on free `~12.7 GB` RAM Colab).
  - **Async Media Worker (`deploy/ZenO_Colab_Media_Worker.ipynb`)** — serialized `/media/jobs` queue supporting **`Wan 2.2 TI2V-5B`**, **`LTX`**, and **`LatentSync 1.6`** (`t2v`, `i2v`, `lipsync`).
- **One-time `ZP1` GPU Pairing & Mode Presets** — switch cleanly between **`Instant`** (fast cloud APIs), **`Power`** (dual-GPU cluster for heavy workflows + optional chat), and **`Local`** (offline Ollama fallback under `Advanced · Offline emergency fallback`). Download pre-paired notebooks directly from **Voice & Keys → AI Keys → Cloud GPUs** and redeem single-use `ZP1.*` pairing codes with live `/health` status pills.
- **11 Specialist Agent Playbooks & Real Tool Belts** — dedicated SOP playbooks in `zeno/agent_playbooks/` for `trader`, `marketer`, `sales`, `researcher`, `operator`, `architect`, `builder`, `creator`, `critic`, `guardian`, and `school`, with scoped memory domains, risk caps (`0.5%–1.5%`, min `2:1` R:R for `trader`), approval rules, and verified `Tools run` badges in **Team & Bots** and **War Room**.
- **Silk-Strata Command Core & Voice-Synced Reaction** — layered translucent silk ribbons, meridian filaments, stardust ring, calibration dial, and bottom-arc vocal EQ meter synced to live speech playback.
- **Sharper Personal Memory** — cross-thread deduplication, contradiction replacement for single-valued profile slots (`name`, `age`, `location`, `answer_length`), cleaner natural-intro extraction, and top personal facts injected consistently into replies.
- **[Zeno Connect Android v1.1.0](docs/ZENO_CONNECT.md)** — upgraded adaptive ZenO logo, dark HUD, live status dot, battery/PC telemetry, call timer, quick actions (`Torch`, `Sync Inbox`, `Clear Chat`), and two builds:
  - **`Zeno-Connect-Standard.apk`** *(Play Protect clean — no Accessibility or Notification Listener permissions)*
  - **`Zeno-Connect.apk`** *(Power build with full notification/device features)*
- **School, Shop & Founder Workspaces** — CRM follow-up pipeline, offline unit-profit & ad-budget calculators, trade journal & position sizing, WooCommerce store snapshot, and school circulars, lesson plans & local attendance tallying.
- **Windows mini sphere** — appears when the desktop window loses focus or minimizes. Hover to expand live status, drag to move, click to return, or right-click for quick actions (`See screen now`, `Stop speaking`, `Private voice`).

See the [latest release](https://github.com/aazif2914/zeno/releases/latest) for the SHA-256 checksum and Windows signing status.

### Hands-free voice

Local wake detection uses the [Vosk English model](https://alphacephei.com/vosk/models)
when it is installed. Enable **Mic** and **Wake word** in Companion. Install
Whisper English in **Voice studio** for higher-quality transcription after the wake phrase. Restart wake listening if switching from Windows speech. Turn on
**Listen during replies** to interrupt with "Hey Zeno" or "stop". Headphones
help in rooms with echo. Recognition and filtering run locally.

For optional matching, install the [CAMPPlus speaker model](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models).
Choose **Enroll my voice**, speak for five seconds, then use **Test voice match**.
Use **Add voice sample** in another room or at your usual desk distance.
Zeno keeps the initial fingerprint and up to two matching additions in `data/speaker.npy`.
**Test Hey Zeno** checks recognition and voice match without executing commands. **Forget my voice**
removes it. A match can interrupt without saying the wake phrase. Voice matching
is approximate and never grants permissions. Manual Talk bypasses the filter.
The model downloads require internet access. No enrolled voice ships in the installer.

One-line launch (deps auto-install on first run; first setup also
auto-installs the OpenCode CLI + voice of your choice):

```powershell
.\run.ps1            # Windows
./installer/install-linux.sh && ./run.sh   # Linux (installs .venv + desktop entry)
./run.sh             # macOS / Linux
# or: python zeno.py
```

**📖 Complete instructions — what it can do and how to use it properly:
[`docs/USAGE.md`](docs/USAGE.md)** (first setup, commands, memory &
grounding, Keys Hub, screen awareness, account learning, approvals,
company mode, autostart, troubleshooting).

## What it does

- **Role Modes (`zeno business mode`, `trader`, `school`, `student`, `default`)** — switch Zeno by voice or text (or in **Modes & Second Brain**) to tailor its focus, Second Brain priority, and quick tools for Founders/SMBs, Traders, School Management/Teachers, or Students.
- **Linked Second Brain ("Two Brains, One Body")** — separate domain knowledge base (`data/domain_brain.sqlite3`) linked to Zeno's main memory across `trading`, `ecommerce`, `marketing`, `business`, `automation`, `academics`, `admin`, `events`, and `study`, with knowledge-graph links, starter packs, file ingestion (`brain2 ingest`), and automatic grounded recall in chat.
- **Operational Suites & Backup** — persistent SQLite tools in `data/workspace_suite.sqlite3`: Founder **CRM deal pipeline** (`crm`, `deal add`, `deal due`), Trader **risk/position sizing & trade journal** (`risk`, `journal`), School **circulars, lesson plans & CSV attendance** (`circular`, `lesson`, `attendance`), Student **Leitner flashcards & exam tracker** (`cards`, `card due`, `exams`), one-click **Markdown report export** (`report`), and verified **SQLite backup/restore** (`backup create`, `backup restore`).
- **Doctor, 1-Click Recipes & Isolated Profiles** — run `doctor` (or **Lab → Zeno Doctor**) to check Python, disk space, configured key slots (names only), OpenCode, Second Brain, and backup freshness. Launch 5 ready workflows (`morning-digest`, `founder-weekly`, `trader-prep`, `school-admin-check`, `exam-sprint`) in one click, and separate School/Business/Trader/Client vaults via **Workspace Profiles** (`profiles`, `profile create`, `profile use`).
- **Lab Utilities, Exports & Artifacts Gallery** — browse generated Markdown reports, HTML circulars, audio briefs, and sanitized JSONL exports in **Backup → Artifacts Gallery** (`artifacts`). Includes **Obsidian `.md` vault export** (`export obsidian`), **audio brief** generator (`audio brief`), **Alpaca/ShareGPT JSONL** export (`export jsonl`), key-free RSS **headlines** (`news [topic]`), offline **dictionary with fuzzy spell-check** (`define <word>`), SSRF-safe **site uptime probe** (`is down <url>`), and **price-drop check** (`price watch <url> <target>`).
- **Security Shield, FTS5 Search & Context Compaction** — prompt-injection scanning on web/file/screen excerpts, SSRF blocking on private/loopback/metadata URLs, credential redaction on exports, runaway tool-loop guard, per-chat model pinning, SQLite **FTS5** search inside Second Brain (with automatic fallback), deterministic conversation compaction for long threads, and `.gitleaks.toml` secret-scanning rules.
- **First-Person Persona, Ambient Context & Quick Setup** — grounded first-person voice with `full`/`lean` prompt profiles, silent memory recall, live date/time/part-of-day context, time-aware mood nudges, editable `config/persona.md`, and a **Quick Setup & Updates** card in **Settings Hub** with read-only GitHub Release update checking (`update check`).
- **Voice & Text Tool Calling** — natural replies and tool execution work in both voice and text chat: launch apps/Chrome profiles, inspect windows, queue approval-gated laptop/smart-home actions, search the live web, fetch market quotes/backtests, calculate ecommerce margins, and update your Second Brain or suites.
- **Companion** — an animated presence that responds to real listening,
  thinking, and speaking states. Talk or type, continue hands-free after
  saying “Hey Zeno,” and keep separate conversations you can name, pin, and search.
- **Files, documents, and daily actions** — index local PDFs, Word `.docx` files, and notes (`learn file <path>`, `read pdf <path>`) into sourced memory, launch apps or Chrome profiles (`open chrome <profile>`), set reminders, and review approvals in conversation.
- **Adaptive context & tool-calling** — toggle **Adaptive context** in Settings/System to scale history from 4,500 chars on free/local routes to 12,000+ chars when keyed (or turn off for full 12,000+ chars everywhere). Chat automatically invokes memory, reminders, apps, live web search, and workflows when needed.
- **Live web & YouTube/Shorts explanation** — paste a web URL or ask live internet questions, or ask Zeno to explain any YouTube video or Short (`explain <youtube-or-shorts-url>`) with notes saved straight to memory.
- **Automatic model routing** — configured API keys handle ordinary chat.
  Coding and workflows go to OpenCode, which also handles chat when no key
  is available or a provider is rate limited.
- **Fillable API Keys Hub** — paste keys for Claude, Gemini, OpenAI, Groq,
  DeepSeek, OpenRouter, NVIDIA, OpenCode Console, or any custom
  OpenAI-compatible endpoint: in Connections → Custom endpoint, paste your
  base URL (`https://api.example.com/v1`) and model name, then **Save
  endpoint** and **Test saved keys** to connect (`keys status`,
  dashboard, or `config/keys.json`).
- **Screen awareness** — Look now requests one screen read. Background
  capture and sending images to a configured vision provider have separate
  controls in Privacy. Local OCR requires a local OCR engine.
- **Video notes and website drafts** — coverage is shown as Metadata only,
  Captions, Sampled frames, or Video analysis. Website and video jobs have
  separate IDs. Website drafts report their output type and preview status.
- **Grounded answers** — factual replies cite memory/screen/tool sources or
  say when a source is missing. Numbers are checked
  against sources before speaking.
- **Memory that grows** — facts and knowledge items in local SQLite, each
  tagged with its source URL/file and timestamp.
- **Learns by watching accounts** — YouTube channels/playlists are ingested
  automatically (transcripts → sourced facts). Instagram: drop-in post
  links, a user-logged-in browser profile for whole-account watching, and
  the official Meta API for your own business account — all approval-gated
  and capped. See `docs/USAGE.md` §6.
- **Automations + approvals** — schedulers, watchers and routines run on
  their own for small reversible decisions; anything important (publish,
  price change, send, pay, delete) waits in an approvals queue for your tap.
- **Company mode** — WooCommerce store pulse (orders, low stock), profit
  math, competitor price watch, product scouting, grounded listing drafts,
  and a morning briefing. Publishing always needs approval.
- **Full workstation agent** — apps/files/clipboard/system control,
  reminders, weather, media keys, cleanup-to-trash (Phases A–J in
  `docs/USAGE.md` §11): offline ears + wake word, approval-gated desktop/
  browser hands and macros, Android bridge + official messaging channels,
  gesture/background watching, memory graph + proactive suggestions,
  complete commerce suite (site forge, promo reels, paper-trading
  simulator), own-network guard + local network diagnostics, IoT/drone planners,
  operations dashboard, and dev utilities (git/code summary/OpenCode
  delegation, game/flight/bounty watchers).

No Claude/Gemini API subscription? No problem: the OpenCode paths work
keyless, and a free Google AI Studio key pasted into the Keys Hub unlocks
Gemini vision. Your consumer subscriptions are never scraped.

## Companion workspace

Tap **Talk** to speak one message, type into the composer, or enable the
**Wake word** and say “Hey Zeno.” The companion view shows when Zeno is
listening, working, and speaking. **Voice** controls spoken replies separately
from the wake word. The default follow-up window is 12 seconds and can be
adjusted in **Voice Studio**. **Ctrl+K** opens the command palette.

Choose **New conversation** to give a topic its own thread. Use the sidebar
to search conversation titles and messages. The **Inbox** contains your
earlier history and receives background voice and terminal exchanges.
**Talk** uses the open thread. Ask `what did I say about <topic>?` to look
across conversations even when the AI provider is offline. **Privacy & activity**
can clear the conversation log.

Use the paperclip to attach up to three UTF-8 text files (48 KB total). Zeno
includes their contents in the current AI provider request and saves their
names with the exchange. Use **Set a reminder** to choose a delay, or review
the status of a requested action directly in the transcript.

For general questions Zeno uses your configured AI provider. Say
`look up <topic>` to search the web and receive source links.

The sidebar gives you access to Approvals, saved Memory, Automations,
Workflows, Connections, Voice Studio, and Privacy & Activity. Each view
keeps its direct URL.

For the offline ears install the small companion pack once:

```powershell
pip install -r requirements-companion.txt
```

It pulls `faster-whisper` and downloads the `base.en` model (~140 MB) on first
use. Without it, companion mode falls back to the Windows SAPI recognizer,
and the Voice Studio system-mic test remains available. The system-wide **Ctrl+Space** hotkey can
also be enabled from Voice Studio.

**Brain model:** Settings Hub → **Brain model** lists the models exposed by
your running OpenCode desktop app (`provider/model`), saves the choice on this
machine, and includes a **Test model** button. The choice applies to chat,
voice and Workflows runs. Terminal equivalents: `model`, `model set
<provider/model>`, `companion on|off|status`.

Double-click **`Zeno.bat`** (Windows) to open the Zeno desktop app window —
one native window, no separate Chrome tab and no URL to manage; the scheduler
runs inside it. From a terminal: `python main.py` (or `python main.py app`)
opens the same app, `python main.py app --browser` / `python main.py dashboard`
uses the browser instead, `python main.py chat` is the terminal REPL, and
`python main.py service` runs headless (dashboard server + scheduler).

## Quick start

```text
hi                                   # say hello to Zeno
what do you see?                     # screen awareness (grounded)
remember: supplier is Acme GmbH      # sourced memory
learn youtube <channel-or-video-url> # ingest + extract facts
watch youtube <channel-url>          # approval-gated account watcher
watch instagram <handle>             # approval-gated, capped
approvals                            # review important actions
objective <goal>                     # Workflows background job: plan -> assign -> execute -> review
objective now <goal>                 # same, synchronously with the full report
objective status [id] / objectives   # background job progress and history
plan <goal>                          # dry-run plan for an objective
agents                               # the 12 agents in 6 departments, with real run status
autonomy                             # full-autonomy policy (auto|approval per action)
quote <sym> / backtest <sym>         # live market data + simulation backtest
trade buy|sell <sym> <qty>           # broker order when configured, else paper fallback
leads / lead add / ad insights       # CRM pipeline + real Meta Ads insights
deploy staging                       # push HEAD to the staging branch
circuit <components>                 # pinouts + starter Arduino sketch
skill draft <name> | <purpose>        # save generated Python for review
skill drafts / skill run <name> | <query>  # list drafts or request approval to run one
repair proposals / heal status       # review recorded failures and proposed repairs
converse [turns]                     # hands-free voice conversation loop (terminal)
office doc|sheet|slides|pdf …        # Word/Excel/PowerPoint/PDF generation
spotify search|play <query>          # Spotify catalog + playback (needs token)
home list|on|off                     # Home Assistant devices
route <from> to <to>                 # straight-line distance estimate
calendar add <title> | <when>        # local calendar events
clipboard sentry                     # analyse clipboard (flags secrets)
freeze/thaw, brightness, wifi, theme # deeper Windows controls
mcp servers|tools|call               # MCP stdio servers from config
discord on                           # Discord bot via the Brain (optional dep)
update check                         # latest GitHub commit check
vision watch / anticipate / gesture check
converse stream                      # continuous streaming voice conversation
mail inbox / image <prompt> / dm list / shop <q> | <max> / reverse <path>
home tuya list|on|off                # Tuya LAN devices (optional tinytuya)
office merge-pdf / pdf-text          # PDF merge + text extraction
undo                                 # restore the last trashed file
briefing                             # company morning briefing
profit 40 99 12                      # cost, price, fees -> margin math
store status                         # WooCommerce pulse
keys status                          # Keys Hub
dashboard                            # local operations workspace
listen                               # push-to-talk via the system microphone
wake                                 # listen for the Zeno wake word
companion on|off|status              # always-listening ears + spoken replies
model / model set <provider/model>   # OpenCode desktop brain model
hotkey                               # global Ctrl+Space push-to-talk (pynput)
voice test                           # hear the selected voice
voice on                             # speak replies (REPL)
voice list / voice set <profile>     # oliver / zeno / emily
autostart on|off|status              # start ZENO automatically at login
business mode / trader mode          # switch role modes (school / student / default)
brain2 status / brain2 list          # linked Second Brain (trading, ecom, school, study)
crm / deal add / risk / journal      # founder CRM pipeline & trader journal/risk math
circular / lesson / attendance       # school management & teacher toolkit
cards / card due / exams             # student flashcards (Leitner) & exam tracker
report business|trader|school|student # export clean Markdown reports
backup create / list / restore       # SQLite-safe backup & verified restore
doctor                               # runtime, disk, key-slot, & backup health check
recipes / recipe run <id>            # 1-click daily/weekly/prep workflows
profiles / profile create|use <slug> # isolated School/Business/Client vaults
news [topic] / define <word>         # free RSS headlines & offline fuzzy dictionary
is down <url> / price watch <url> <target> # SSRF-safe uptime & price-drop checks
audio brief / export obsidian / export jsonl # listenable brief, Obsidian vault & JSONL exports
artifacts                            # list generated reports, briefs & exports
```

## Voice (free, no cloning) — best sound, your pick at setup

First launch runs a **voice picker**: it plays a 3-second sample of each
candidate, you pick by number, and only the chosen engine auto-installs
(pip wheels + at most one upstream Piper model download; failure → built-in
Windows voice, setup never breaks). Reopen anytime with `voice setup` or
the dashboard Voice Studio (with a Preview button for every profile).

- **Oliver** — British male neural speaker (Oliver), calm delivery.
- **Zeno** — American male neural speaker (Guy), with an offline fallback.
- **Emily** — Irish female neural speaker (Emily), direct delivery.

These are assistant voice presets using named TTS speakers. Neural speech needs
internet access. If a specific Windows fallback speaker is unavailable, the
preview reports it instead of silently substituting the default voice.

Engines are free (Edge neural / Piper / SAPI / espeak-ng) with automatic
fallback. No voice cloning and no actor samples are used or shipped;
the three voices are defined in `zeno/voice.py`; offline model paths can be set in `config/voices.json`. Piper
models download from upstream at setup and are not redistributed here.
Test samples: `data/voice_*.wav`.

## Tests

```powershell
python -m unittest discover -s tests
```

## License

MIT — see `LICENSE`. Provenance & third-party notes: `PROVENANCE.md`.
