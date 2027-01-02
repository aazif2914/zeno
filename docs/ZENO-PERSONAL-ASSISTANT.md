# Zeno personal assistant

Use the [Windows installer](https://github.com/aazif2914/zeno/releases/latest/download/ZenoSetup-x64.exe) for desktop features. The published Android apps remain at v1.1.1. Features that depend on newer Android source require a separate Android build.

## Try it

In Command, type a request or use Talk. F4 while the dashboard has focus toggles microphone input. Esc still stops speech. Inbox → My day and voice routines loads editable examples.

| Ask Zeno | What to expect |
|---|---|
| What's my day looking like? | Local upcoming events today, overdue and today's reminders, plus today's entries among the first ten upcoming Google Calendar results if connected. Times are local. |
| Is there anything important waiting in my email? | Local keyword screening of at most ten recent subject lines. Follow up with “read the first email” for a private preview. Sender claims are unverified. |
| Who has messaged us on Instagram lately? | Participants in recent conversations. Use “read Instagram conversation 1” to inspect messages and review any proposed reply separately. |
| What were my last few orders on WooCommerce? | Recent store orders with the returned statuses. |
| Do I have any orders I still need to ship? | Recent orders marked processing. Check shipping records before dispatch. |
| Which suppliers still owe us a delivery? | Confirmed local purchase orders with an outstanding balance of units among the last 50. Returns reduce the received quantity. |
| What devices can I play Spotify on? | Available player names. Requires playback scope. |
| Add rice to my shopping list | Saves a local item. Ask to show the list, remove rice from it, or “export my shopping list to Excel”. The workbook is in the data artifacts folder. |
| How do I set up Discord? | Local setup guidance and current connection state. Run “test my Discord connection” for an actual probe. |

## Personal routines

Say “When I say morning check, show my day and check my inbox”. Then say “morning check”. This is an on-demand summary of the requested checks. An inbox step in a routine reports unread counts. If you have two mail connections, select the mailbox in a standalone request. “List my routines” and “forget routine morning check” manage saved routines.

A routine contains one to four allow-listed read identifiers. A second attempt to save the same name is rejected. Enabling a routine never enables background capture or automatic writes. Connected app results remain private, outside general conversation history and model prompts. Voice answers use summaries. Unavailable checks are reported separately. Assistant help and the phrase matcher use the existing readers. They cannot infer unsupported filters, and novel requests can still require clarification.

## Ask a specialist

| First request | Follow-up in the same conversation |
|---|---|
| Ask Sales to show recent store orders | Which ones need shipping? |
| Ask Operator to check my inbox | Read the first email |
| Ask Marketer to show my Instagram posts | Who commented? |
| Ask Trader to show my Alpaca positions | Check again |

The specialist name in the trace identifies the requested role. These checks run in the interactive session using the existing app readers. A disabled or unrelated specialist cannot perform that request. This does not grant background automation access to messages. A follow-up about shipping checks the recent processing queue, and a follow-up about comments reads the latest post. After listing Instagram conversations, “read the first one” uses the original list order for up to ten minutes.

If two mailboxes are configured, specify “check IMAP priority mail” or “check Workspace priority mail”. Numbered selections refer to the filtered list.

## Several checks in one request

Try “Check my inbox, tell me what needs shipping and who messaged me on Instagram.” The desktop can combine up to four distinct supported read-only views. It checks each source separately and keeps the result private. It shows the processing queue as a starting point for shipping. Verify physical fulfillment in the store. Unpaid orders use the separate pending-payment view.

If only some checks finish, use **Retry unfinished checks** or say “Retry failed checks” in the same conversation within five minutes. A retry checks the source again. It retains only the requested view names and expiry in memory. Ask separately for changes such as sending or deleting messages. “Go through my inbox and tell me what's urgent” screens recent subjects only.

Try “What did I sell yesterday?” or “Check yesterday's sales, my inbox and my Spotify devices.” The report uses the PC's local calendar day and the [WooCommerce orders API](https://developer.woocommerce.com/docs/apis/rest-api/v3/orders/). It groups gross order totals by currency for paid processing or completed orders created on that date. It flags refunds, excludes other statuses and shows up to ten products by quantity. The report stops at 500 orders and marks incomplete results. For net revenue, settlement dates or profit, check the accounting system.

For a repeatable comparison, use the same accounts, permissions, sample orders and spoken requests. Verify the result against the source, disconnect one provider, retry, and check that successful sources are untouched. Record response time and unexpected side effects separately. A simulated provider verifies routing and error handling. Only count live execution after confirming the result in that account.

## Extensions on Windows

Open **Extensions** in the sidebar of the development dashboard. Built-in tools are off until enabled for this workspace. Type **List extensions** to check their settings. An enabled tool can still require a device, permission or download. Use the check inside its card before relying on it.

| Tool | Setup and example | What happens |
|---|---|---|
| Local AI | Select an installed Ollama model in **Voice & Keys**. Click **Test local AI**. | Checks the installed model list and verifies an arithmetic answer over loopback. **Test & use local only** changes AI routing and turns off web search after success. Connected services can still access their own APIs. |
| Storage map | Choose one of six personal folders and select **Scan folder**, or say “What's taking up space in Downloads?” | Shows top-level totals by file size. Each scan is bounded to 24,000 entries and approximately four seconds. Redirected paths and skipped entries can make totals partial. No cleanup runs. |
| 3D printer | Enter the OctoPrint server address and application key. Use HTTPS, or HTTP on loopback. Say “Check my 3D printer” or “Pause my print”. | Reads job state from [OctoPrint](https://docs.octoprint.org/en/main/api/job.html). A pause requires review in Inbox within five minutes. Zeno rechecks the job, progress and connection before sending the pause, then verifies the reported state. |
| Game updates | Install Windows App Installer. Select OpenTTD, 0 A.D., SuperTuxKart or Warzone 2100. Try “Check for updates for OpenTTD” and “Update game OpenTTD”. | Checks a WinGet installation, submits a specific version for approval and verifies it again before and after the upgrade. The request expires after five minutes. Other launchers have their own update controls. |
| Shared notes | On each Windows PC, choose a dedicated folder your sync app already replicates. Connect the first PC and let the key check arrive before connecting the second with the same passphrase. | “Share note Buy milk” and “Remember across devices that my project is Atlas” save encrypted notes. “Show shared notes” reads the folder afresh. The secured owner phone can read or add notes through the connected PC. “Forget shared note 1234abcd” on the PC removes the matching file. |
| Face greeting | Enable it, install the two local OpenCV models, start preview and select **Enroll face**. Select **Match face** for a greeting. | Each operation uses one frame. A single encrypted template stays on this Windows profile. A match never grants permissions. Use **Forget face** to erase the template. This has no liveness detection. |
| Gesture cursor | Install the hand model and start preview. In the native Windows app, select **Control cursor**. | Point to move and pinch to hold still. Press F8 to release. Control expires in two minutes. A regular browser only shows the tracking preview. Stop the camera or leave the page to release it. |
| Signed updates | Only available from a signed Windows build. Enable it to check daily while Zeno's scheduler runs, or use **Check now**. | Stages a newer installer only after checking size, SHA-256, Windows signature, current signing certificate and version. Approval opens setup after a second check. A changed signing certificate requires manual review. Source builds cannot enable this. |
| Local plugins | Enter the name and full path to a trusted Python file. Review the code and request a run. | A separate Inbox approval binds the file checksum. Changed or unregistered files cannot run under the old approval. Approved scripts run with your user permissions. Unregistering preserves the original file. |

Camera tools require the optional MediaPipe and OpenCV packages listed in `requirements-optional.txt`. The first model installation requires internet access. A preview is processed locally. Disable stops access through the card. Use **Forget face** or **Disconnect** before disabling if you also want to remove saved settings.

Shared notes are separate from the full profile and the Away host. Use a fresh passphrase of at least 12 characters and keep it available for the other PC. Windows protects the local key. The folder holds an encrypted check and individual encrypted notes. Disconnecting removes this profile's link. Files already replicated or backed up can remain elsewhere. Notes have a 400-character limit and only the latest 20 are displayed.

**Named Windows controls** work through Command or Talk. Try “Press the Save button in Project” using the exact accessible button label and window title. A single visible, enabled button is required. Check the window and its contents before approving within 90 seconds. Zeno rechecks the process, window and button identities. A successful invocation confirms the press only. Verify the result in the target app. Canvas controls and apps without accessible button names may be unavailable.

**Navigation language** switches the sidebar, compact menu and main section titles between English, Tamil, Malayalam, Hindi and Spanish. Five read shortcuts also have translated phrases for mail, reminders, shared notes, storage and printer status. Examples include “Revisa mi correo”, “डिस्क मैप दिखाओ” and “പങ്കിട്ട കുറിപ്പുകൾ കാണിക്കൂ”. Setup descriptions, many commands and status messages remain in English.

### Tamil on this PC

1. In **Extensions**, select **தமிழ்** for navigation. This also translates several home controls and extension titles. The **வணக்கம்** shortcut fills in a greeting. Press Send to submit it.
2. For speech, use **Install Tamil** if shown. The optional pack downloads about 550 MB and verifies the files before use. Select **Use Tamil speech**, or **தமிழில் பேசு**, then use the Talk button. This keeps the previous recognizer preference and microphone state. **Restore previous language** switches back. Navigation and recognition are independent.
3. Try one command at a time. “மணி என்ன?” gives local time. “என் நினைவூட்டல்களைக் காட்டு” reads reminders. “இன்றைய திட்டம் என்ன?” requests today's agenda. “என் மின்னஞ்சல்களைக் காட்டு” checks the connected inbox. “பகிர்ந்த குறிப்புகளைக் காட்டு” opens shared notes. “என் பட்டியலைக் காட்டு” shows the shopping list.

Local Tamil speech uses the [Systran multilingual Whisper small model](https://huggingface.co/Systran/faster-whisper-small) and [tinisoft's Tamil Rasa female Piper voice](https://huggingface.co/tinisoft/piper-ta_IN-rasa_female-medium), trained on AI4Bharat Rasa and credited under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Pack downloads are pinned by revision and checksum. Use the optional Piper and faster-whisper dependencies. Tamil recognition may take several seconds on a laptop CPU. Connected services and general AI conversations retain their own network settings. Localized summaries keep the underlying result visible. The app does not translate private message bodies automatically.

### Routine library

Open **Extensions → Routine library**. Install **personal checklist**, then say its name or type it in Command. Other choices include **shop pulse**, **paper portfolio** and **creator check**. Each recipe lists its actions. Missing connections can produce a partial result. Removing a routine keeps its source accounts intact.

**Show JSON** displays the name and built-in read identifiers only. Paste a definition and use **Review** to inspect its checks before installing. Editing the text clears the review. This local library has no public marketplace or automatic downloads of third-party scripts.

## Android and PC-off chat

Normal Zeno Connect still needs the desktop. For optional Away chat, run a separate copy of the source on a machine you control that stays awake. Use a private LAN or VPN. Do not expose this listener publicly. The host requires its own installed local Ollama model for general chat. Notes work independently. On that host, run the following from a private interactive terminal.

```text
python -m zeno.connect --away --address YOUR_PRIVATE_IPV4
```

In the updated Android source, tap **Away chat · PC off** and paste the one-time secure link. Keep that link private. Start again with the same address and **--resume** to accept existing pairings without generating another code. Use **Return to PC** to switch back. Both profiles have separate tokens and certificate pins. The host keeps up to eight exchanges and twenty explicit notes per device in a local SQLite database. Protect that host's disk. Say “remember that my project is Atlas”, “show my away notes” or “erase away history”. Clear before forgetting the host.

Away chat has no PC approvals or desktop access. It does not automatically sync desktop history, keys, contacts or private results. A separate always-on host is required for chat while the PC is off. Shared notes use the connected PC profile.

To share selected notes with one Away phone, first pair the phone as above. On a Windows Away host with a separately synced copy of the encrypted folder, run the following after stopping the pairing process.

```powershell
python -m zeno.connect --away --list-away-devices
python -m zeno.connect --away --resume --address <private-IP> --notes-owner <paired-device-ID> --notes-folder "<folder>"
```

Enter the passphrase in the terminal prompt. For subsequent starts, omit **--notes-folder**. Omit **--notes-owner** to start without shared access. Try “find shared notes for Atlas”. Other Away devices cannot read these notes. The phone may add notes but cannot delete them. The folder provider handles delivery while the PC is offline.

For Wake-on-LAN, use the saved PC profile, tap **Wake my PC over Wi-Fi** and enter the Ethernet adapter's physical address. The PC needs compatible power and network settings and the phone must be on the home Wi-Fi. A sent packet is not proof of wake. Reconnect to verify.

## Verified desktop tasks

Open **Extensions → Verified tasks → Windows app**. Enter the exact visible window title, a named button, and a new status label the app will display. Add up to two more steps in the same window. **Review in Command** prepares a draft. Send it and review the full list in Inbox within two minutes.

For example, in an app with those controls, try “In Dispatch demo, press Prepare and verify Ready, then press Finish and verify Completed”. Windows must expose the controls through UI Automation. An image of a button or a canvas may have no usable controls. Choose a meaningful status, since verifying a local label cannot prove a remote payment, message or delivery.

Zeno waits up to five seconds for each new label, checks it twice and checks the previous result before moving on. A changed window, ambiguous button, missing status, expired review or automation pause stops the sequence. Use **Recent results** for the five most recent outcomes. If a press was attempted but its result was lost, inspect the app before trying again. No automatic replay occurs. An interrupted execution is marked partial after four minutes from the original request, on the next scheduler or review check.

## Browser and Android navigation

Use **Extensions → Verified tasks** to choose a target, or speak or type the commands below. The examples assume a site or phone displaying those exact labels. Send the draft and check every step in Inbox. Your authorization covers up to three specified steps. Use **Recent results** or ask “What did you verify?” to check the receipt without running it again.

| Target | Sample request | Requirements |
|---|---|---|
| Public website | On https://example.org, open Help and verify Help center | Replace the sample address and labels. Use a public HTTPS page with a unique same-site link and a new heading or status. |
| Two pages | On https://example.org, open Orders and verify Order list, then open Invoice 17 and verify Invoice 17 details | Keep the exact item number. The second link needs to be visible on the first destination. |
| Android | On my phone, open Network and verify Network settings | Open the source app. Enable accessibility for Zeno Connect. In the PC’s Zeno Connect view use an encrypted connection, select Advanced controls, then Allow reviews & calls on your own phone. |

The browser uses a temporary headless session with scripts disabled. Redirects, downloads, query strings and off-site destinations are blocked. Forms, sign-in and purchases are outside this command. This checks what a site displays. It does not prove that the site processed an external transaction. Android reads accessibility labels and rechecks the target before sending a tap. A UI can still change between observation and a tap. Use navigation controls only. The device grant is powerful. Reduce it again when you finish.

The older **web task** command uses its existing browser profile. You can end a sequence with `verify Order list` to check a newly visible heading. A click or fill without final verification reports partial completion. No automatic retry occurs. If a check stops, inspect the page or phone before requesting any further action.

## Daily business brief

In **Extensions → Daily business brief**, choose a local time and at least one source. Save the schedule before selecting **Check now**. This feature starts off. The scheduler checks once on the first available tick at or after the chosen time each day. A manual check counts for that day. An automation pause blocks checks.

The brief records counts and check times for the chosen sources. WooCommerce can report yesterday’s paid orders by creation date and up to ten current processing orders. Gmail priority and Instagram conversations are samples. A failed check is marked unverified. Check permissions in Apps and select **Retry unfinished**. The scheduler also retries incomplete sources once after five minutes. A lost running check can be reclaimed after two minutes. Turning off the schedule clears its stored summary.

Say “Show my business brief” on the desktop or the secured owner phone connected to it. Check the displayed date. Reading the brief returns the saved results and leaves the accounts alone.

- Say “Put orders first in my business brief” on the PC. You can also choose email, Instagram or sales. Your preference applies to selected sources and survives a restart.
- Ask “What changed in my business brief?” to compare the latest saved counts with the previous checked day in this workspace. These are changes in samples. They do not identify individual new messages or orders. Credentials changing resets the comparison, and a failed check supplies no count.
- Ask “Find Atlas across my apps” on the PC to check saved facts and fresh samples from the sources selected for the brief. Zeno matches the phrase locally and labels each source. It shows up to five matching lines per source. The results stay out of conversation memory. This reads the connected apps again.
- To receive one generic notice on days when counts rise or a source fails, enable the phone alert option with your authorized owner phone online. The scheduler checks for delivery on each tick. If the owner is offline, the current notice waits for that pairing to reconnect. A successful push records dispatch, not device acknowledgement. Switching phones requires saving the option again.

Verified Android navigation requires a companion with visible-node and named-click support. Older clients must be updated before they can run these steps. The phone rechecks the app, window and control before activating it. A second step requires the first destination to remain visible. The two offline Gradle test targets are `:app:testStandardDebugUnitTest` and `:app:testPowerDebugUnitTest`.

## Shared corrections and Away reminders

With Shared notes enabled and connected, ask “What do you remember about Atlas across devices?” On the PC, use “correct shared note 1234abcd to Atlas launches on Tuesday” with the ID from **Show shared notes**. This replaces the encrypted note in place. Let the folder finish syncing before editing on another PC. Private desktop memory stays separate.

With an Away host running, try “Remind me in 15 minutes to review dispatch”. Use minutes or hours. The host checks every 15 seconds and sends a generic notice through the paired connection. Offline phones receive pending notices after reconnecting. Ask “show away reminders”, then “acknowledge away reminder 1” using the number shown. Each pairing has its own list. Erasing Away history also clears that device’s reminders. These reminders require the Away process to be running and are independent of desktop reminders.

## Offline verification

- `python -m unittest discover -s tests -v` runs the Python suite.
- `python -m scripts.check_operator_ui` runs Chrome with isolated accounts and blocked external browser requests.
- `python -m scripts.check_window_button` opens a temporary WPF window and verifies approvals, a two-step task, duplicate decisions, pre-existing status and a missing result.
- `python -m scripts.check_desktop_flow` exercises the full desktop form in Chrome, submits the draft, checks Inbox, approves a temporary two-button demonstration and verifies the saved result in the UI.
- `python -m scripts.check_navigation` runs Chrome with synthetic pages served on loopback. It checks two destinations in order, hidden and wrong invoice labels, ambiguous links, off-site navigation, duplicate approvals, macro verification and premature completion.
- `python -m unittest tests.test_navigation tests.test_browser_agent tests.test_autopilot` exercises the assistant entry points and a simulated Android accessibility bridge.

For a comparison, use these same pages and target labels on each assistant. Count a success only when the requested destination is observed. Record any false successes, extra actions after failure, duplicate actions after approval, time to verified outcome, manual interventions and unavailable features. Keep physical device results separate from simulated ones. No identifying navigation data needs to leave the workspace for the local rehearsal.
- `python -m unittest tests.test_verified_operations tests.test_away_chat` covers the speech queue, daily checks, recovery, owner phone permissions and Away reminders over loopback TLS.
- `python -m scripts.check_verified_voice` checks a business brief and a shared note through Windows synthetic speech and offline recognition, then times local synthesis.
- `python -m unittest tests.test_extensions` checks permissions, storage bounds, protected notes, staged updates and simulated devices.
- `python -m scripts.check_app_speech` synthesizes Windows speech and uses the installed local recognizer.
- `python -m scripts.check_tamil_speech` rehearses seven Tamil routes using local synthesized audio, temporary profiles and fixture accounts.
- `python -m scripts.check_live_gesture` requires an attended Windows laptop. It briefly opens the webcam, checks a temporary face match and tracks a raised hand. Cursor movement is bounded and the script never clicks. F8 stops it. Add **--hand-only** to omit face processing.
- `python -m scripts.train_hey_zeno` evaluates the small local keyword model with synthetic speech. Pass `--train` only to regenerate it. The optional scratch cache contains synthesized audio only.

The dedicated keyword model uses 16 kHz audio, spectral features and time-aligned acoustic templates. It recognizes short standalone greetings. A match can open the listening window, never issue a command. Ordinary speech recognition remains available for the full wake-and-command sentence. Speaker checks and mute cancellation remain in force. Synthetic evaluations do not establish live accuracy across microphones, accents or noise.
