# ZENO — Complete Usage Guide

What ZENO can do, how to set it up properly, and how to use it safely.
For the 30-second tour see the [README](../README.md); this is the manual.

---

## 1. First setup (one-line launch)

```powershell
.\run.ps1            # Windows — or double-click Zeno.bat
./run.sh             # macOS / Linux
python zeno.py   # anywhere Python 3.11+ exists
```

On the **first interactive launch** ZENO walks you through setup:

1. **Dependencies** — creates `.venv` and installs requirements automatically.
2. **Voice setup** — plays a 3-second sample of each voice, you pick by
   number, only your pick auto-installs (see §7). Skippable forever with
   `ZENO_SKIP_VOICE_SETUP=1` or `--skip-voice`; redo anytime with the
   `voice setup` command.
3. **OpenCode install** — if OpenCode is not found, it auto-installs the
   official OpenCode CLI (checksum-verified download from the
   `sst/opencode` GitHub releases into `data/tools/`, no admin rights),
   verifies it, and connects. It then downloads and opens the official
   Desktop app installer as well — finish those clicks, and ZENO will
   auto-connect through the desktop service next launch. Skip with
   `ZENO_SKIP_OPENCODE_INSTALL=1`, `--skip-opencode`, or
   `ZENO_SKIP_DESKTOP=1` (desktop part only).
   Every step is announced with its download size, and any failure simply
   continues to the API-keys path — setup never gets stuck.

Later launches are instant: voice/presence checks are skipped once chosen,
and OpenCode (installed locally under `data/tools/` or found on PATH /
as the desktop app) is detected automatically.

### What "connected" means
In `auto` mode, ordinary chat uses the first configured API key. Coding,
workflow planning, and tool requests go to OpenCode. With no key or after an
API error, Zeno tries OpenCode Desktop and then the local service for text.
A rate limit switches straight to OpenCode and pauses requests to that key
for the provider’s retry period (60 seconds if unspecified). No configuration is needed when OpenCode is
present; with `--skip-opencode` or on a machine where download failed,
fill keys in the Keys Hub (§4) instead. Your consumer chat subscriptions
(e.g. Gemini Pro) are **not** API access and are never scraped.

---

## 2. Talking to ZENO

Open the companion with `python main.py`, start the REPL with
`python main.py chat`, or run a one-shot command with `python main.py "briefing"`.
Tap **Talk** for one message. Use **Wake word** for “Hey Zeno” and **Voice**
to turn spoken replies on or off.
The main screen shows Zeno’s voice state. The sphere moves with the microphone
level when the listening engine supplies one, and with Zeno’s audio while it
speaks. Move your pointer near the sphere to draw the particles toward it, or
click for a ripple. Windows desktop users can minimize Zeno to a floating
Z icon. Drag it to reposition it or click it to restore the window.
**Conversation** opens the transcript and text input. **Actions**
holds quick commands and due reminders. Open the top-right menu for other
conversations, tools, and settings.
Use **New conversation** to start a separate thread. The sidebar searches titles
and messages. You can rename or pin a thread from its header. Hotkey, background
wake word, and terminal exchanges go to **Inbox**. **Talk** uses the open thread.
While Zeno is waiting for a model, **Cancel request** lets you stop it and send a
correction in the same conversation immediately. An action that has already
started keeps running and shows its own outcome.
Use the paperclip to ask about up to three UTF-8 TXT, Markdown, CSV, LOG, or JSON
files (48 KB total). Zeno includes the selected text in the current AI provider
request and records the filenames with the exchange. **Set a reminder** opens
a form where you can choose the delay and enter the message.
Try “My current project is Atlas”, “What am I working on?”, “Where did we leave off?”,
“Remind me in ten minutes to stretch”, or “What needs my attention?”.
Say “I’m also working on Beacon” to keep another project alongside your current
focus. Ask “What are my projects?” to see both. A correction such as “Actually,
my current project is Nova” replaces your current focus and updates the next
welcome. In **Memory → Manage fact**, you can edit or forget a saved detail.
The conversation remains in your transcript for historical search.
System lets you limit chat to local inference, enable routine suggestions,
and pause suggestions overnight. Stop speaking interrupts Windows playback.
Say `help` anytime. Address it normally — it answers as your personal
desktop companion and grounds factual answers in sources (see §5).

| You type | What happens |
|---|---|
| `hi` / anything | Grounded chat (replies spoken if voice is on) |
| `what do you see?` | Screen awareness: describes what's visible (§6) |
| `remember: <fact>` | Stores a sourced fact in memory |
| `what did I say about <topic>?` | Searches your saved conversation, even with the AI provider offline |
| `look up <topic>` | Searches the web, shows its sources and uses your model when available to summarize the results |
| `memory about <topic>` | Recalls sourced facts with their sources |
| `ask <question>` | Grounded Q&A over memory only |
| `briefing` | Daily briefing (§9) |

---

## 3. Memory & grounded (non-hallucinated) answers

- Conversation history and facts live in local SQLite (`data/zeno.db`).
  Recent context for an ordinary reply comes from the open thread. Explicit
  recall and the Memory page can search across threads.
  The log includes sent messages, accepted voice turns and replies. Recent
  turns and relevant older messages can be sent to the configured AI provider
  as context for a reply. The wake word is detected using local speech
  recognition. It keeps accepted turns after the wake word and during the
  follow-up window. Review the log on Companion or clear it in Privacy & activity.
- Every saved fact carries
  its source** (you, a URL, a file, the screen) and timestamp.
- Factual replies must cite sources or abstain: *"I don't have a source
  for that."* Numbers in answers are verified against source text
  before speaking; unverifiable numbers are flagged for you.
- Teach it deliberately: `remember:` for your facts, `learn` for videos.
  Memory grows without a fixed cap (bounded by your disk); retrieval
  fetches only relevant facts per answer.

---

## 4. API Keys Hub (your keys, your machine)

Fill keys for Gemini, OpenAI, Claude, Groq, DeepSeek, OpenRouter, NVIDIA,
OpenCode Console, or any custom OpenAI-compatible endpoint:

- CLI: `keys set <provider> <key>` · `keys status` · `keys test`
- Dashboard: Keys Hub section (password fields, masked status)
- File: `config/keys.json` (git-ignored — never commit it) or env vars
  (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, …)

Resolution order: hub file → config → environment. Status views mask
keys (`•••1234`). A free Gemini key (Google AI Studio, same Google
account as a Gemini subscription) unlocks Gemini vision/chat as a
backup brain. Claude gets proper tool-calling (Messages API).

---

## 5. Screen awareness

`what do you see?` (also `process screen`, `look at my screen`,
`what's on my screen`) captures the screen and answers **only from what is
visible**, quoting on-screen text. Order: OpenCode service vision
(keyless, multimodal session) → filled vision keys (Gemini/Claude/OpenAI)
→ local OCR (needs `requirements-optional.txt` + Tesseract binary) →
honest abstention. Screenshots are processed in memory and not kept on
disk. Only ask it to look when you're comfortable with what's on screen —
see `SECURITY.md`.

**Screen watch** (on by default with companion mode; toggle in the
home rail card **On your screen**, or `screen watch on|off|status`):
a background loop spots significant screen/window changes and keeps a
fresh one-line summary (local OCR when Tesseract is installed, throttled
vision when the window changes). Ask `what am i doing?` any time for an
instant answer from that context; **Look now** in the rail card runs a
full vision capture on demand.

**Instant open/search (voice-friendly, no LLM wait):** `open YouTube
search cats`, `play lofi beats on YouTube`, `search best headphones`
(Google), `open github`, `open https://example.com` — executed
immediately in your default browser.

**Watch & learn:** `watch and learn <youtube-url>` learns a video beyond
captions. When a video-capable model is available (Gemini key filled, or
the desktop model accepts a verified video attachment) Zeno sends a
trimmed clip for native understanding — motion, screen actions and speech
together; otherwise it falls back to captions + sampled-frame vision.
Timestamped notes (concepts, on-screen steps/code, takeaways) are saved
as sourced facts, so `memory about <topic>` and later questions answer
from what was seen, with timestamps. Track progress with `build status`.

---

## 6. Learning by watching accounts

- **YouTube:** `learn <video-url>` ingests one video (captions → sourced
  facts); `learn channel <url>` ingests a whole channel (capped per run);
  `watch youtube <url>` queues a recurring watcher. Transcript quality
  needs `youtube-transcript-api` or `yt-dlp` from
  `requirements-optional.txt` — otherwise metadata-only, said out loud.
- **Instagram — two different connections:**
  - *Learn from accounts (watching others):* `ingest <post-url>` stores one
    post's caption. For whole accounts: `instagram login` opens a browser
    window where **you** log in yourself (password/2FA never touch
    ZENO code; needs `pip install playwright`, uses your installed
    Chrome/Edge). Approved `watch instagram <handle>` watchers then run
    through that logged-in profile with caps and slow cadence. Without a
    session they fall back to public-page reads (often login-walled —
    reported honestly). Automated browsing can violate Instagram's terms
    and risks account flags — conservative caps are enforced.
  - *Your own business account (Meta Graph API):* `instagram connect`
    prints the official setup (Meta developer app → long-lived token →
    `keys set meta <token>` + `"meta": {"ig_user_id": …}` in
    `config/config.json`). Then: `instagram status` (verify),
    `instagram media` (your recent posts), and
    `instagram post <image-or-video-url> | <caption>` — publishing always
    sits in the approvals queue until you `approve`. App Review is needed
    to publish beyond app-role accounts; dev-mode tokens work for your
    own test accounts meanwhile.
- New watchers need your **approval** before they run (§8). Deduped by
  video/post ID: re-learning the same item costs nothing.

---

## 7. Voice (free, your pick, no cloning)

Engines, in fallback order: Edge neural voices (best sound, online) →
Piper offline neural → Windows SAPI built-ins → espeak-ng. Finished with
ZENO's own DSP warp for the deep commander tone (pitch-floored so it
never turns cartoonish). No voice cloning, no actor samples.

- `voice test` — hear the current voice
- `voice on` / `voice off` — spoken replies; persisted in companion settings
- `voice set <profile>` — `zeno_natural` (default), `zeno_villain`, `zeno_offline`,
  `zeno_villain_sapi`, `zeno_prime`, `zeno_cold`,
  `zeno_brief`
- `voice setup` — reopen the hear-and-pick installer picker
- `voice list` — profiles + which engines are ready on this machine
- `companion on|off|status` — always-listening ears + spoken replies;
  `companion status` shows the ASR engine, last heard phrase and last reply
- `model` / `model list` — models available from OpenCode desktop
- `model set <provider/model>` — choose the brain model (also in Settings Hub)

Companion mode starts automatically with the app: say **“Hey Zeno”**, then
the directive; a 12-second follow-up window stays open and replies are spoken.
Install offline ears once with `pip install -r requirements-companion.txt`
(faster-whisper `base.en` downloads ~140 MB on first use). Without it the
service falls back to Windows SAPI recognition.

Best quality: `pip install -r requirements-optional.txt` once (Edge +
miniaudio decoder; Piper model downloads during voice setup).

---

## 8. Automations, scheduler & approvals (autonomy tiers)

- **Small decisions run themselves:** fetching, watching, summarizing,
  storing memory, price checks, drafting.
- **Important decisions wait for you** in the approvals queue: publishing
  products, changing prices, sending messages, payments/purchases,
  deletes, posting/following on socials, enabling new watchers.
  `approvals` → `approve <id>` / `deny <id>` (dashboard has the same queue).
- Everything is written to an audit log (`recent_audit` in the DB).
- Watchers run on their cadence via the daemon (`python main.py daemon`)
  or inside service mode (§10). `run watchers` runs approved ones now.

---

## 9. Company mode (your store, run with a chief of staff)

Configure WooCommerce in `config/config.json`:
`"store": {"site_url": "https://your-shop.example", "consumer_key": "ck_…", "consumer_secret": "cs_…"}` (Read/Write keys; HTTPS strongly recommended).

| Command | Result |
|---|---|
| `briefing` | Daily briefing: orders, low stock, memory, watchers, pending approvals |
| `store status` | WooCommerce pulse: open orders + low-stock items |
| `profit <cost> <price> [fees] [shipping]` | Margin/markup/breakeven math |
| `competitor <url>` | Reads the competitor page's listed price, stores it sourced |
| `scout <query>` | Web scouting (no key needed) |
| `draft listing <title> | <price>` | Grounded draft from your sourced facts; pushing to the store needs approval and creates a **draft**, never a live product silently |

---

## 10. Dashboard, service mode & autostart

- **Desktop app (default):** double-click `Zeno.bat`, or run
  `python main.py` / `python main.py app`. Zeno opens in one native window
  (pywebview on Edge WebView2) with the scheduler running inside it; the
  local server uses an internal ephemeral port, so there is no Chrome tab
  or URL to manage. If the desktop runtime is unavailable it falls back to
  the browser dashboard automatically.
- **Browser dashboard:** `python main.py dashboard` (or `app --browser`)
  → http://127.0.0.1:8765 (Operations console: sidebar views, Approvals
  inbox with working Approve/Deny execution, Connections, Voice Studio with
  previews, Automation/autostart, Audit & Privacy with purge, Ask with
  quick-command chips). Localhost only.
- **Workflows:** `objective <goal>` runs one goal as a background job
  across twelve specialist agents in six departments — Trading Desk,
  Content Studio, Business Ops, Software Dev, Research & Intel and Growth
  Engine — plus central Memory, Critic, Evolver and Guardian staff.
  Track it with `objective status [id]` / `objectives` or the Workflows
  view (step and approval status). Side-effecting steps follow your
  autonomy policy (`autonomy` command or the Workflows approval panel:
  publish/send/build/deploy/trade = auto|approval, default approval). Existing automatic settings require a fresh opt-in. Auto
  executes through the normal approval executor when the account is
  connected; approval queues it in Approvals. The workflow stops at the first
  failed or pending step. Review blocked steps before starting them separately.
  The Critic verifies numbers, with optional model review via `critic_llm`.
  Failed steps can produce repair proposals for review. `objective now <goal>` runs synchronously; `plan
  <goal>` dry-runs; `agents` lists real per-agent run status (direct
  commands are credited to their owning agent too).
- **Trading:** `quote <symbol>`, `history <symbol>`, `backtest <symbol>
  [fast] [slow]` use live Binance/Stooq data (no key). `trade buy|sell
  <symbol> <qty>` places a broker order when Alpaca keys are set in the
  `broker` config block (`"paper": true` for Alpaca paper); without a
  broker it falls back to the paper simulator at the live quote price and
  says so. Set trade autonomy to approval to queue orders instead.
- **Growth:** `lead add <name> | <contact> | <stage>`, `leads`,
  `lead stage <name> | <stage>` manage the CRM pipeline; `ad insights`
  reads real Meta Ads performance when a Meta token and
  `ads.account_id` are configured.
- **Deploy:** `deploy staging [path]` pushes HEAD to origin's staging
  branch (policy-gated like other deploys).
- **Depth features:** `converse stream [turns]` continuous streaming voice
  conversation over the VAD mic stream (falls back to turn-based);
  `vision watch [seconds]` motion events described by the vision model;
  `anticipate` context snapshot; `gesture check` (MediaPipe and OpenCV
  development dependencies, one unsaved camera frame); `heal sentry on|off|status` live exception recording;
  `circuit …` also saves a wiring SVG diagram; `office merge-pdf
  <a>;<b>` / `office pdf-text <path>` (pypdf); `mail inbox` (IMAP,
  `gmail` config block); `image <prompt>` (OpenAI when keyed, else free
  Pollinations); `dm list` (Meta Graph, read-only); `shop <query> |
  <max price>` ranked priced listings; `reverse <path>` binary triage
  (format + strings); `home tuya list|on|off <id>` (tinytuya LAN);
  `phone call status|answer|reject` via ADB keyevents; `undo` restores
  the last trashed file; `windows tile` grids all windows (pygetwindow);
  bundled MCP files server (`python -m zeno.mcp_files_server`, scoped to
  the project root) usable via `mcp call files read_file | {"path": …}`.
  Workflow reports include step results and repair suggestions.
- **Gap-feature commands:** `circuit <components>` (pinouts, warnings and a
  starter Arduino sketch for Uno/ESP32/Pro Mini + DHT11/HC-SR04/SG90/LED/PIR);
  `skill draft <name> | <purpose>` saves Python for review without running it. `skill run <name> | <query>` queues approval for the reviewed version. `repair proposals` groups failures and queues a proposed repair for approval; `office doc|sheet|slides|pdf <title> | <body>` writes documents
  to `data/office/` (optional python-docx/openpyxl/python-pptx/reportlab);
  `converse [turns]` runs a hands-free listen→reply→speak loop in the
  terminal; `spotify search|play` (playback needs a user token);
  `home list|on|off <entity>` via Home Assistant REST; `route <from> to
  <to>` geocoded great-circle distance; `calendar add/list`, `clipboard
  sentry`, `freeze|thaw <process>`, `brightness <0-100>`, `wifi on|off`,
  `theme dark|light`; `mcp servers|tools|call` stdio MCP client
  (`mcp_servers` in config.json); `discord on` (optional discord.py +
  token); `update check|apply`. Voice Studio adds a live spectrum
  visualizer, and Workflows shows expandable per-task execution traces.
- **Service mode:** `python main.py service` runs the browser dashboard +
  scheduler daemon headless, with no window.
- **Autostart at login:** `autostart on` / `autostart off` /
  `autostart status` (or the dashboard toggle). Registers per-user
  (Windows Startup folder / macOS LaunchAgent / Linux systemd user unit)
  — no admin rights, removable anytime, setting mirrored in
  `config.json` under `"autostart"`.

---

### Resume a project with FlowState

Open **Workspace → FlowState**. Enter a setup name, add saved project folders or paste their absolute paths, and enter app names or local executable paths. Paste the browser tabs you want to keep, one address per line. Choose a new Chrome or Edge window to launch the entire tab list together, or select your default browser.

Use **Save setup**, then **Reopen saved setup** when you return. FlowState shows the result for each folder, app, tab, and conversation. Missing items are reported and the other items are still attempted. The setup records the conversation active when it was created. `resume project <name>` can also queue the saved launch list from Companion for approval.

## 11. Full capability map (Phases A–J)

**Phase A — Workstation:** `open app <name>` · `files <path>` ·
`find <query> in <path>` · `read file <path>` · `trash <path>` (approval →
moves to `data/trash/`, never hard-deletes) · `clipboard` / `clipboard set …` ·
`system status` · `processes` · `kill <pid>` (approval) · `run shell <cmd>`
(approval) · `settings [page]` · `volume <0-100>|mute|unmute` · `media playpause|next|prev` ·
`play <path>` · `remind <10m|1h> | <text>` · `reminders` · `weather [city]` ·
`cleanup scan`

**Phase B — Ears:** `listen [seconds]` (Windows built-in offline recognition;
Vosk if you add a model) · `wake` (wake-word loop, then it acts on what you
say next) · `meeting transcribe <wav>` · Hindi auto-routing (Devanagari text
speaks with the `zeno_hindi` profile)

**Phase C — Hands:** `click <x> <y>` · `type <text>` · `press <ctrl+c>` ·
`scroll <n>` · `macro create/run/list` — all execution approval-gated with the
exact action described first · `windows` · `workspace left|right|quarters` ·
`web read <url>` · `web task goto … ; fill … ; click … ; extract` (approval) ·
`web search <q>`

**Phase D — Phone & messaging:** `phone status` · `phone notifications` ·
`phone open <package>` (approval, needs ADB + authorized device) ·
`send telegram|whatsapp|sms <…> | <text>` and `send email <to> | <subject> | <body>`
(all approval-gated; configure channels under `telegram`/`smtp`/`whatsapp`
in `config/config.json`)

**Phase E — Perception:** `gesture test` / `gesture watch` (local webcam,
optional OpenCV) · `watch folder <path>` · `memory graph` · `proactive`
(suggestions) · `evolve` (your most-run commands) · `recall today`

**Phase F — Commerce depth:** `supplier add/list` · `site forge <title> | <price>`
(real HTML page in `data/sites/`) · `promo reel <title> | <price>` (ffmpeg
slideshow video, or PNG slides) · `ad plan <budget> <cpc> [ctr]` ·
`flip <query> | <cost>` · `orders` · `order set <id> <status>` (approval) ·
`store doctor` · `intel` · `paper buy/sell/portfolio` (simulator only)

**Phase G — Network diagnostics:** `net scan` (approval; your local
network only) · `net ports` · `net baseline` · `sentry` (new-device alerts) ·
`watch urls <url,…>` · `vault status` (legacy PIN information; PIN entry is disabled)

**Phase H — Hardware:** `iot list` · `iot send <name> <msg>` (approval;
webhook or MQTT devices you declare in `config.json`) · `drone plan <name> |
<lat,lng> …` + `drone list/simulate` (planner/simulator only — nothing flies) ·
`airspace <lat> <lng>` (honest checklist; no live airspace API wired)

**Phase I — Companion dashboard:** dashboard orb + systems/insights panel
(`/api/insights`: system status, proactive suggestions, top memory entities)

**Phase J — Developer & life:** `git check [path]` · `code summary [path]` ·
`dev task <prompt>` (approval → delegates to local OpenCode CLI) ·
`game check <steam-appid>` · `flight <from> <to> [date]` (search link) ·
`bounty watch <url,…>` (scope-page watcher only — test nothing out of scope)

**Tier upgrades:** `screen act <instruction>` (vision-guided click, screenshot
preview + approval) · `routine morning on [HH:MM]` (daily spoken/Telegram
briefing via scheduler) · `schedule every morning briefing` /
`every 2 hours run watchers` (natural-language jobs) ·
`when <file changes in PATH | price below N for NAME> then <command>` (rules) ·
`store suggestions` (sampled inventory and competitor notes) · `consolidate`
(memory summaries) · `privacy` + `purge source|topic …` ·
`hotkey [ctrl+space]` (global push-to-talk, needs `pynput`) ·
`wake service on|off|status` (background wake word on the system microphone:
continuous streaming with voice-activity segmentation when `sounddevice`
is installed — see `requirements-optional.txt` — otherwise repeated SAPI
listen windows; Voice Studio shows a live mic-level meter) ·
`companion on|off|status` (always-listening ears + spoken replies; see §7) ·
`model set <provider/model>` (OpenCode desktop brain model) ·
`instagram reel <public-video-url> | <caption>` (approval-gated posting) ·
emotion voice profiles `zeno_alert` / `zeno_whisper`; Hindi profiles
auto-route on Devanagari/Hinglish text; Tanglish/Hinglish detection in ears ·
**one-click exe**: `pip install pyinstaller
&& pyinstaller Zeno.spec` → `dist/Zeno/Zeno.exe` ·
**Release checksums**: `python scripts/sign_zip.py` writes `SHA256SUMS` ·
demo GIF: `python scripts/make_demo_gif.py` (needs service mode running)

## 12. Troubleshooting

| Symptom | Fix |
|---|---|
| "every brain path failed" | OpenCode missing + no keys: reinstall via setup (delete `data/tools` to redo), or fill a key in the Keys Hub |
| Voice silent, text fine | `voice list` to see engine readiness; `pip install -r requirements-optional.txt`; Windows SAPI works with zero installs |
| Screen says "cannot read reliably" | Keep the OpenCode desktop app running (service vision), or fill a Gemini key; OCR needs Tesseract binary |
| YouTube learned metadata only | Install optional deps (`youtube-transcript-api` or `yt-dlp`) |
| Store not reachable | Check `config.json` store block; site must allow its REST API (`/wp-json/wc/v3/`) |
| Setup prompts annoy you | `ZENO_SKIP_OPENCODE_INSTALL=1`, `ZENO_SKIP_VOICE_SETUP=1`, flags `--skip-opencode` / `--skip-voice` |
| Start over clean | Delete `data/` (memory) and/or `config/keys.json`; first-setup prompts return |

## 13. Safety rules (the short version)

Keys stay local and git-ignored · important actions need your approval ·
screen-looking is on your request · watch only accounts you're entitled
to follow, within caps · full text in `SECURITY.md`.

## Verifying features

Start with **Tools** for examples, prerequisites and expected output. Its
**Full command list** runs `help`. **Connections** shows **Needs setup** for
missing credentials and **Unverified** until you run a connection test.

| Area | Normal entry point | What to check |
| --- | --- | --- |
| Voice and memory | **Talk to Zeno**, then **Memory** | Recognized speech appears in Companion, and search finds the user's earlier words and saved facts. Wake-word mode needs a recognized language and working input device. |
| Reminders | `remind 1m \| Stretch` | **Due reminders** shows the reminder until you dismiss it. |
| Schedules | `schedule every morning at 8am briefing` | **Automations** shows 8 a.m. local time. The service runs scheduled commands while Zeno is open. |
| Workflows | `plan <goal>`, then `objective <goal>` | Each step shows its actual outcome. Pending steps link to **Approvals**. |
| Workstation | `files .`, `check folder .`, **Look now** | Check local folder results. Look now uses OCR when available, with cloud analysis controlled separately. |
| Video learning | `watch and learn <YouTube URL>` | Check the reported coverage and new fact count. Metadata-only jobs can retry. |
| Content creation | `build a website for <topic>`, `promo reel <title>` | **Tools** shows job IDs, template or slide fallbacks, output paths, and preview status during the current session. |
| Commerce | `store suggestions`, `ad plan 50 0.5 1` | WooCommerce must be configured for live findings. The calculator runs with the given inputs. |
| Devices | `phone status`, `home list` | ADB needs an authorized Android device. Live smart-home states need Home Assistant credentials. |
| Connections | **Test connections** for each configured service | Spotify uses a track search, Gmail checks one inbox item, Home Assistant reads states, Alpaca checks account access, and Discord checks the bot identity. |
| Skill drafts | `skill draft <name> \| <purpose>` | Inspect the saved Python and approve the exact version before executing it under Zeno’s local permissions. |
| Repair proposals | `repair proposals` | Recorded failures can produce a proposal for approval. |

## Set up connections

Open **Connections**, choose the service, then follow the steps beside its form.
Save any new values and select **Test connection**. A blank secret field leaves
the saved credential in place.

- **Discord bot** checks the bot token. **Start bot** opens the Discord connection
  and the status shows when it is online. It answers direct messages only from
  the Discord user IDs you allow. Source installs need the optional discord.py package.
- **Instagram** checks that the Meta token can read the selected professional
  Instagram account through Facebook Login. Publishing also needs the publishing
  permission and Zeno's approval.
- **Model providers** holds the keys used for model requests. Its tests are
  separate from the Discord and Instagram checks.

## Phone companion over Wi-Fi

Open **Devices → Add device → Generate QR code**. Use the phone's Camera app
to scan it and confirm the pairing in the browser. Both devices must be on
the same trusted Wi-Fi, and Windows must allow Zeno on the private network.
The one-use code expires after three minutes. The phone can chat through a
keyed provider or OpenCode Desktop text generation. Its view has no access to
desktop actions, approvals, files, or saved conversations.

Phone access uses local HTTP. Use it only on a trusted network and keep
sensitive messages out of the phone view. Pairings last until Zeno closes
or you stop phone access. To remove a single paired phone, use **Forget
device** in the pairing panel. The USB integration remains available separately.

## Conversation continuity and voice delivery

Zeno resumes the selected desktop conversation after a restart. Talk, wake
word, and the voice hotkey use that conversation too. Use **New chat** to
start a separate thread. Preferences you state directly, such as “My name is
Mira” or “I prefer concise answers,” are saved as **companion profile**
memories and carry across threads. Review them in **Memory**, or remove them
from **Privacy & activity → Memory by source**. For other facts, say
“Remember:” followed by what you want saved.

Source runs and Windows builds inside the same Zeno project share its
`data/zeno.db`. A standalone Windows build stores its database in
`%LOCALAPPDATA%/Zeno/data` and copies its legacy database on first launch
when no shared database exists.

Zeno can adjust pace and pitch for clear conversational cues. It uses the
words you say or type for this, with normal delivery as the default.
## Offline fallback and early speech

Open **System** from the Workspace menu or System overview for model routes,
temporary provider cooldowns, recent request timings, and local resources.

- **Ollama:** Start the Windows app and install the lightweight model with
  `ollama pull qwen3.5:0.8b`. Auto routing falls back to it for ordinary text
  when the API and OpenCode routes fail. Turn on **Prefer Ollama for everyday
  questions** to try the local model first. Code and tool requests keep their
  existing routes. Short factual questions use a compact local prompt.
  Zeno preloads Qwen at startup when Ollama is selected or preferred, provided
  Ollama is already running and the model is installed. Short replies keep
  Qwen loaded for up to five minutes. Install Ollama and Qwen separately
  from the Windows installer.
- **Speech delivery:** **Speak as soon as the first sentence is ready** works
  with eligible streaming text routes, including Ollama and compatible keyed
  providers. It keeps your selected Zeno voice. OpenCode installations that
  return completed text keep normal playback. A partial stream is not
  automatically sent to another provider. Disable the setting for completed
  reply playback.
- **Cloud quotas:** Automatic routing respects rate-limit cooldowns and can
  fall back without retrying the same key. Provider limits still apply.
  Common credential patterns are masked before the text router forwards a
  prompt. Screening is best effort and does not inspect images.

This update does not add biometric speaker identification, OpenUltron's
training/evaluation framework, or full OpenUltron tool parity.


## Persistent companion memory

Tell Zeno your name, current project, goal, or a preference such as “My favorite
color is blue.” It saves these on the PC and uses them after restarting.
“What do you know about me?” lists saved profile details and personal notes.
Review and remove facts in Memory. Model replies receive relevant saved context,
so recall depends on what was saved and retrieved rather than every past message.

API provider cards link to each provider console and offer a single-key access
check. Devices groups Wi-Fi phone pairing, Home Assistant, and optional USB
access, with advanced device tools collapsed below.


## Three voice choices

Voice studio offers Oliver (British male, Oliver), Zeno (American male, Guy), and
Emily (Irish female, Emily). Each uses a separate neural speaker with natural
pitch. Preview shows which synthesis engine produced the audio.

Saved legacy profile selections migrate to these choices. Existing offline
models remain available for Zeno. Oliver and Emily require internet access or
their configured Windows speaker. Missing Windows voices fail explicitly.

Commands: `voice set oliver`, `voice set zeno`, `voice set emily`.

## Companion development features

- **Voice Studio** offers nine Kokoro speakers when its local files are installed. Private voice keeps speech synthesis and manual transcription local. Private Hindi playback requires a Hindi Windows speech voice. WeSpeaker is an optional voice filter that needs a separate enrollment. [WeSpeaker model and license](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM)
- **Memory** holds the editable owner profile, daily timeline and optional weather snapshot. A directly stated correction replaces the saved preference for the same field. Enable routine learning and suggestions to see Quiet FYI on the Companion page. Zeno remembers dismissed tips for that profile.
- **Modes → Second Brain** connects notes and typed entities with evidence. Use **Index next notes** with the local Ollama `all-minilm` model to index a batch. You can enable related meanings separately for searches and replies. [Ollama embeddings API](https://docs.ollama.com/api/embed)
- **Workspace → Desktop** can list Windows buttons by name and request approval to invoke one. App usage is opt-in and stores daily time by executable name. Recording pauses after two minutes of inactivity.
- **Workspace → Desktop → Gesture cursor** follows an index finger with MediaPipe or a green marker through a local camera preview. For index-finger tracking in source, install `mediapipe` in Zeno's Python environment and download the hand model from the panel. The desktop app lets you arm Windows cursor movement for two minutes. Losing tracking, stopping the preview or pressing F8 while tracking releases cursor control. [Google Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker?tab=Python)
- **Models** shows recent route and tool outcomes for the current workspace. The floating Windows pill shows Companion activity when minimized. Cancel is available during model generation.
- **Connections → Google Workspace** uses a scoped access token to read Calendar events, Drive file names, Tasks and Gmail headers. Open Gmail after approving a draft to review or send it. Optional speech provider keys live in Voice Studio.
- **Tools → Everyday tools** has a separate browser profile, download-speed sampling, an email breach lookup, local English subtitle generation and reviewable skill drafts. Browser sign-in is manual. Follow same-site links through Approvals.
- **Workspace → Plugins** can stage an approved script with an embeddable Python ZIP for Windows Sandbox. Zeno maps the staged files read-only with network access disabled. The sandbox window shows the outcome. [Windows Sandbox configuration](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file)

## Phone companion (Connect) & Groups — verification

- **Start:** Devices → Add device (classic phone access), or Connect via
  `python -m zeno.connect` / dashboard `/api/connect/start`. Both devices
  must be on the same trusted Wi-Fi. The pairing QR/link expires in 3 minutes.
- **Phone chat:** pair once (token persists; Android stores it encrypted),
  then chat from the Zeno Companion app or the browser portal at
  `http(s)://<pc-lan-ip>:8767/mobile`. Each device gets its own persistent
  conversation thread. Messages containing keys/PINs are rejected.
- **Phone control:** grant a device the `control` tier on the PC first.
  From the phone, anchored commands like `open WhatsApp on my phone` queue
  an approval here — approve it in **Approvals** and the outcome is pushed
  back to the phone. PC-originated commands run from Devices → Connect.
- **Groups:** create one in Devices → Groups, add Critic/Marketer agents
  (or paired devices as human members), then post messages. Agents answer
  when mentioned, asked directly, or adding value; they stay silent during
  casual chat. `council <topic>` deliberates in parallel with a moderator.
- **Learned rules:** teach with `learn rule <text>` in chat, list with
  `learned rules` (plain `rules` remains the automation-rules list),
  remove with `forget rule <id-or-text>`. Enabled rules are added
  to the full persona prompt (not the lean prompt).
- **Undo:** `undo` reverses the last trash/delete/move/write recorded by
  the workstation helpers (writes restore the backed-up previous content).
