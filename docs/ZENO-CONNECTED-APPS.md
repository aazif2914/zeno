# Connected apps in local development

See the [personal assistant guide](ZENO-PERSONAL-ASSISTANT.md) for natural requests, specialist follow-ups, named routines, microphone control and the optional Away host.

Open **Apps**, pick an app, then choose a phrase under **Say it or try it in chat**. Choosing a phrase fills the Command input. Press Enter to submit it. You can also use Talk or a wake phrase. “What apps are connected?” shows setup states and examples. “Test my Spotify connection” requests a fresh check. A successful check covers the operation tested. Other operations can require additional permissions.

## What you can ask

| App | Try these requests | Access and limits |
|---|---|---|
| Gmail | “Check my inbox”, “Show unread mail”, “Gmail status” | Gmail app password for IMAP or Workspace OAuth for manual reads. Choose IMAP or Workspace explicitly when both exist. IMAP alerts are optional. |
| Google Workspace | “Check my Google Calendar”, “Prepare my next meeting”, “Show my Google Tasks”, “List my Google Drive files” | Grant the corresponding Google read permissions. Review the individual results in the setup drawer. Replace expired OAuth tokens there. |
| Discord | “Check my Discord bot”, “List my Discord servers” | Checks bot identity, runtime state and up to ten servers visible to the bot. Starting the bot is separate. |
| Instagram | “Check my Instagram profile”, “Show my latest Instagram posts”, “Check Instagram engagement”, “Show Instagram comments”, “Show Instagram conversations” | Requires a professional account with the relevant Meta permissions. Check up to five recent posts, up to ten comments on the latest post, or conversation participants and dates. See [Instagram messages](#instagram-messages) to read a thread or prepare a reply. |
| WooCommerce | “Check my store”, “Show recent store orders”, “Show out of stock products”, “Check processing orders” | Read permissions for orders or products. Sampled order amounts are separated by currency. Missing amounts are excluded. The figures are not net profit. |
| Spotify | “Show Spotify devices”, “Search Spotify for jazz” | Search works with catalog credentials. Listing players requires user access. |
| Home Assistant | “List Home Assistant devices”, “Check my lights” | A configured reachable server and token. The read checks up to 50 supported entities and lists up to 12. |
| Alpaca | “Check my Alpaca paper account”, “List my Alpaca positions” | Paper account only. Legacy live settings are rejected before a request. |
| Android USB | “Check my Android phone” | Requires Android platform-tools and one authorized USB device. This is separate from Zeno Connect over Wi-Fi. |
| Tuya LAN | “Check Tuya devices” | Requires tinytuya and configured local devices. Checks up to five for responses. Power state depends on the device data model. |

## Private work in Command

| Try this | What happens |
|---|---|
| Choose **Compare** beside the message box | Select two local UTF-8 files totalling up to 48 KB and 5,000 lines. Check which file appears first. The private view shows line numbers and excerpts from up to 12 changes. The text stays out of model chat and saved conversation history. |
| “Margin for order 17 cost 40 shipping 6 fees 2” | Reads the WooCommerce order. Calculates contribution after reported refunds and the costs you supplied in the order currency. Missing costs remain unknown. This excludes tax adjustments and overhead. |
| “Import invoice INV-42 for Northwind total USD 250 due 2030-05-10 tax 20” | The total includes tax. Omit the tax field if unknown. Review before saving to local invoices. Duplicate imports share a record, conflicting values need correction. |
| “Show cash forecast” | Groups open invoices by currency and due date, with missing tax and currency information flagged. This is a receivables view. It does not predict bank balances. |
| “Paper scenario long 10 entry 100 stop 95 target 110 fees 2 slippage 1 budget 50” | Compares a hypothetical loss at the stop and net change at target using total round-trip costs. In this example the loss of 53 exceeds the budget by 3. Supports short positions too. No order, quote request or portfolio edit. |
| “Revision plan for Physics” | Add chapters with `syllabus add Physics \| Optics` and set the exam with `syllabus exam Physics \| 2030-05-10`. Ask again after changing the date to spread the remaining chapters over the available days. |

For an upcoming meeting, select Calendar in **Inbox → App monitoring** and enable local agent reviews. The scheduler can check ten minutes before the meeting. Automatic proposals require a separate opt-in. A moved event replaces the previous preparation time on the next successful calendar check. No calendar invitation is edited.

**Pause scheduled work and approvals** in Inbox persists in this workspace. You can also say “Pause automation”. Existing reminders remain visible, ongoing work can finish, and you can still deny a request. Resume from Inbox after checking for overdue jobs. This control covers the scheduler and approvals. Manually started actions and independent services have separate controls.

On a secured Zeno Connect owner phone with control access, try “Check my inbox” or “Show recent store orders” for counts. If both Gmail connections exist, choose “Check IMAP inbox” or “Check Workspace inbox”. Use the computer for private results, changes and review. This path uses the existing phone protocol.

## Dates and approvals

Open **Inbox → Dates, Instagram and supplier orders**. Choosing an example puts it in Command for editing. Zeno waits for Enter. The same commands work in the desktop voice channel. Use Inbox for the actual decision.

1. Try `Move Atlas launch from 2030-05-10 to 2030-05-17 because supplier delay`. Use the exact shared phrase, both dates in YYYY-MM-DD format and a current or future destination. For the primary Google calendar, append ` including Google Calendar` to the end.
2. Review the numbered changes. Zeno looks in the current workspace for matching local calendar titles and reminders due on that day, campaign drafts, pending Gmail drafts, outbound email proposals, Instagram posts and replies. Text matches require the old date in the message, caption or subject. The calendar and reminder moves preserve local clock time.
3. A matched pending send or post stops being executable when the review is created. To leave out item 2 from correction 7, say `Exclude item 2 from correction 7`. Review the replacement number. Excluding an item or denying a batch leaves the old request retired. Start a new request if it should still go ahead.
4. Approve the batch to update local items and prepare revised requests. Each external action needs its own fresh approval. Check **Inbox → Approvals**. Zeno does not edit already sent emails, published posts, original receipts or remote drafts. An interrupted file update can require a manual check. Ordinary write failures trigger a rollback attempt.
5. Use `Show corrections` for the ten most recent reviews, or ask `When is Atlas launch?` for the latest proposed or reviewed date. This describes the review, not the status of each external invitation.

The Google option needs Workspace calendar read and write access. It requires one confirmed, non-recurring event you organize with an exact title and start date. Review guest addresses, dates and times. The separate Calendar approval can notify guests. The review expires after 15 minutes. It uses Google's [conditional edits](https://developers.google.com/workspace/calendar/api/guides/version-resources) and [event update notifications](https://developers.google.com/workspace/calendar/api/v3/reference/events/patch). If a timezone is missing or a clock change makes the time ambiguous, check the event directly in Calendar.

## Instagram messages

Use **Apps → Instagram** with your professional account ID and a token for the linked Facebook Page with messaging access. Profile access alone cannot verify DMs. This integration uses the Page-linked Messenger route. No account is connected by these tests.

1. Say `Show Instagram conversations`. The list contains up to ten threads. Use the same desktop conversation within ten minutes.
2. Say `Read Instagram conversation 1`. The private panel shows up to ten recent messages, newest first. Speech reports the count. Media without text appears as a placeholder.
3. Say `Reply to Instagram 1 saying We can deliver on Friday`. Review the recipient and exact outgoing text in Inbox. The reply stays in the local approval database. Incoming bodies are excluded from normal chat history and language model prompts.
4. Approve within 15 minutes. Zeno rechecks the linked account, participant, latest message and [standard messaging window](https://developers.facebook.com/docs/messenger-platform/send-messages/). This implementation only responds to a recent incoming message in a one-to-one conversation. An accepted reply requires matching recipient and message IDs. This does not prove delivery or that someone read it. After a timeout or an incomplete receipt check Instagram directly. Zeno blocks a repeat for that incoming message.

## Supplier reconciliation

These local records cover one SKU per purchase order. They are separate from customer receivables. Use the number returned in the first step in place of 1. Examples use merchandise amounts in USD, excluding freight and tax. No stock changes, supplier orders, payments or messages are sent by recording a document.

1. Enter `Purchase order Northwind | SKU-1 | 10 | 25 | USD | 2030-05-10`. This creates a local order and printable HTML draft. Currency and delivery date are optional. If omitted, currency comes from the brand profile and the due date remains unknown. Old standalone HTML drafts are not imported automatically.
2. Once you place the order yourself, enter `Confirm purchase order 1` and approve the local record. Record each delivery, return, invoice or credit separately. Approve each entry before preparing the next one so it uses the latest figures.
3. Enter `Receive 8 for purchase order 1 reference GR1`, then `Supplier invoice INV1 for purchase order 1 quantity 10 total USD 250`. Reusing the same supplier, record type and reference cannot add a second charge.
4. Say `Reconcile purchase order 1`. Eight units received at USD 25 each represent USD 200. The bill exceeds that by USD 50. A second delivery of two with its own reference closes the gap. Additional examples include `Return 2 for PO 1 reference R1` and `Supplier credit C1 for PO 1 quantity 2 total USD 50`.
5. Say `Show supplier issues` to inspect up to 50 recent orders or `Draft supplier follow up for PO 1` to preview discrepancies. Add ` to orders@example.org` with the address you verified yourself to request a Gmail draft. Approval creates a draft only. Changes to the order or account invalidate the proposal.

## Briefings and customer lookups

Click **Apps → Daily briefing** or say “What needs my attention today?” The checks run concurrently on demand. Each section depends on the connections you configured. Zeno reports the unread inbox count, upcoming calendar summary, open task sample, processing order sample and Instagram profile figures. IMAP takes priority over Workspace for the unread count when both are set up. At 15 seconds, slow checks are labelled unavailable. Outstanding requests may finish in the background. They cannot update the displayed result.

“What changed?” compares the reported summaries for ten minutes within the same conversation. If a different order replaces a previous one while the processing count stays the same, the briefing may remain unchanged. Use individual app commands for details. “Say that again” repeats the summary without fetching anything.

“Find emails for order 17” reads the billing email from WooCommerce, then searches your selected inbox for that address. If both mail connections exist, use “Find IMAP emails for order 17” or “Find Workspace emails for order 17”. Only exact sender address matches in up to ten recent candidates are listed. This does not establish the sender’s identity or prove an email concerns that order. No customer records are merged. A changed billing address requires a fresh lookup.

## Follow-ups and quiet hours

- “Check again” repeats the last supported read within ten minutes in the same conversation. “What changed?” compares that view with its previous fingerprint. A change indicator alone does not explain why a value moved. “Say that again” repeats the spoken summary without fetching again.
- For Gmail, “read the second one” follows the list you were just looking at. After a different topic use “read the second email”. Message IDs are checked against the same account. Start with a fresh inbox request after ten minutes, a history reset or a restart.
- Choose **Inbox → Gmail alerts** or say “Enable Gmail alerts”. The desktop scheduler checks every five minutes while running. Use “Quiet Gmail alerts at night” to suppress popups from 10 PM until 8 AM local time. “Gmail digest” reports the pending count. Pausing clears the monitor and its baseline. Clearing an alert leaves messages unread.
- App read results stay out of normal chat history and model prompts. Private previews are visible for up to two minutes on the dashboard. Spoken summaries can include aggregate counts. Configured speech services have their own settings. The local read handlers require no language model.

## Proactive monitoring

In the development dashboard, open **Inbox → App monitoring**. Select the checks you want, optionally enable **Assign local reviews**, then press **Start monitoring**. The first successful read of each selected source sets a baseline. If a provider is offline, its next successful read sets the initial value. Use **Check now** to run an early check. Access also depends on each app's permissions.

| Signal | What an update means |
|---|---|
| Gmail unread | Unread count changed in IMAP, or in Workspace Gmail when IMAP is absent. A new message and a read message may cancel each other out. Use separate Gmail alerts for new IMAP deliveries. |
| Calendar | A timed event starts in the next 30 minutes or the set or time of those events changed. All-day events are excluded. Up to 50 results. |
| Google Tasks | A task in the first 50 open default-list results is due today or overdue, or the set or date changed. |
| Processing orders and out-of-stock items | The count or membership changed in the first 50 results for each selected WooCommerce check. |
| Unread senders matching order emails | Compares the From address of the latest 10 unread Gmail messages over IMAP with billing addresses from up to 50 processing WooCommerce orders. The comparison runs on this PC. Neither provider receives the other provider's addresses. |
| Instagram | Total comments on the five most recent posts changed. Rotation of the posts in the sample can change the total. No comment text or private messages are downloaded by this monitor. |

The desktop scheduler checks every ten minutes while running, with slower retries after complete outages. A failed check keeps the last good baseline and marks the source unavailable. The browser refreshes the local Inbox while visible. Popups are muted from 10 PM until 8 AM local time by default. The badge and review list remain available. Multiple changes to one source share an update until cleared.

**Clear updates** acknowledges the current batch without changing the connected accounts. **Pause monitoring** clears app baselines, pending updates and reviews. It leaves separate Gmail alerts alone. A changed credential or disconnected source pauses the selected group so a new account cannot quietly inherit permission. Re-select the sources to resume. A read already in progress can finish, but a paused session cannot publish its result.

Try “Check my monitored apps”, “Show app alerts”, “Show agent reviews” or “Pause app monitoring”. Choose permissions on the dashboard before starting monitoring. No monitoring is enabled by installing this code.

### Local specialist reviews

When opted in, each scheduler pass creates up to one current review per applicable specialist. Changes are grouped into a priority list. The local policy uses the specialist's enabled state in Team & Bots. It receives only the allowed counts and change summaries.

- **Operator** combines imminent meetings, due tasks and unread mail.
- **Sales** compares available inventory signals and processing orders. With both checks selected, Sales also counts exact product or variation ID matches. “Check fulfillment risks” performs a fresh read and shows matching order IDs privately. An ID match alone cannot prove a shipping delay. Missing line items and the sample size limit coverage.
- With customer matching selected, **Sales** also flags possible follow-ups. Say “Check customer emails” for a fresh comparison. Zeno reads sender headers without marking messages read and displays possible order numbers privately. A sender address alone cannot verify identity or which order a message concerns. Check both before replying.
- **Marketer** highlights changes in engagement on the sampled posts.
- **Guardian** reports failed checks without receiving private app records.

These are local rules. They require no model calls and cannot send replies, modify an account or approve an action. Use **Check details** for a fresh read. To inspect a single role from a worker bot, give a bot under that role the exact mission **Review app alerts** and run it in the same workspace. The bot reads that specialist's current local review and saves its last result in bot history. Other bot missions retain their existing routing and may use configured models. Pausing the monitor does not delete prior bot history.

## Approving work from an agent

Open **Inbox → App monitoring**, select sources and turn on **Assign local reviews**. Optionally turn on **Automatically prepare an Inbox task** before starting. After the baseline, a changed review then creates a proposal in **Approvals**. Approval saves a local follow-up with the evidence and next action. A saved task stays open until you close it in **Agent activity**. Declining it suppresses automatic re-proposals for the same unchanged review.

For other actions, use the **Review** buttons on a specialist card or say the matching command. Check the exact preview in **Inbox → Approvals** before clicking **Approve** or **Deny**. A spoken request can prepare work. Voice cannot grant approval.

| Specialist and example | What approval does | Conditions |
|---|---|---|
| “Ask Operator to create a task” | Saves a follow-up in this workspace. | All four specialists support local Inbox tasks for open reviews. |
| “Ask Operator to create a Google task” | Sends the reviewed title and summary to the default Google Tasks list. | Requires a Workspace token with Tasks write access. Verify the destination, which may differ from your IMAP account. |
| “Ask Sales to prepare a customer draft” | Saves the reviewed clarification message in the connected Workspace account's Gmail drafts. It never sends mail. | Requires IMAP, customer matching, WooCommerce and Gmail draft access. Requires one usable sender and one order in the checked sample. Verify the recipient yourself. |
| “Ask Sales to hold the matching order” | Requests a WooCommerce change to on-hold and checks the returned order ID and state. Store rules and notifications may run. | Processing and out-of-stock checks must agree on one order by product or variation ID. Requires store write permission. |
| “Ask Marketer to save the engagement report” | Saves a local report with the comment counts for the sampled Instagram posts. | Requires a current engagement review. No posting, messaging or comment moderation. |
| “Ask Guardian to retry app checks” | Performs a fresh read-only pass over the selected sources and reports failures. | Requires a failed check. |

Monitor proposals expire after 15 minutes. A changed review, disabled specialist, paused monitor, changed connection or edited preview can invalidate a request. **Clear updates** also withdraws pending monitor proposals. **Show agent activity** lists recent actions. **Show agent tasks** lists open local follow-ups. If a provider response is uncertain, check the provider before requesting another write. Zeno does not automatically resend it. The dashboard and bots share the same request for the same monitored case and action.

**Team & Bots** includes local missions named **Create Inbox task**, **Create Google task**, **Create customer draft**, **Hold matching order**, **Save engagement report** and **Retry app checks** for eligible roles. They operate on the current review in the same workspace. The existing **Review app alerts** mission remains read-only.

### Direct requests without monitoring

These examples go through specialist permissions and the local approval dispatcher without calling a language model. Review the captured values before approving, especially when using speech.

- “Ask Sales to add a deal called Northwind for 250” creates a local CRM deal.
- “Ask Operator to remind me in 15 minutes to call the supplier” starts the timer when approved.
- “Ask School to create a flashcard Capital of Spain answer Madrid” saves a revision card.
- “Ask Critic to log a decision Restock because stock is low” records the decision and its rationale.
- “Ask Researcher to save a note Study saying Trial had two groups” writes to the specialist's Second Brain domain. An existing note with the same title in that domain is updated.

Repeated identical direct tool requests share a pending approval. A later explicit request after completion is new work. These commands support the patterns shown here. Other free-form missions can still use the configured model router.

## Decisions that require review

| Request | Review and expected evidence |
|---|---|
| “Draft email to owner@example.org subject Delivery message I’ll confirm tomorrow.” | Use a Workspace OAuth token with Gmail draft access. Verify the address and body in Approvals. Approval creates a draft only. A changed credential or edited draft requires a new review. You can also type “Draft email to owner@example.org &#124; Delivery &#124; I’ll confirm tomorrow.” |
| “Turn off Desk in Home Assistant” | Use the exact friendly name or entity ID for one light, switch or fan. Zeno checks the state before and after the approved operation. |
| “Turn on Desk with Tuya” | Use one configured name or device ID. An acknowledgment without a verified state is partial. |
| “Mark WooCommerce order 17 as completed” | Requires order write permissions. Check the order number and status. A changed order, store or expired review stops the write. Completion requires the correct ID and status in the provider response. |

Device and WooCommerce reviews expire after 15 minutes. Pending actions and drafts are stored locally for review. A timeout can leave an uncertain outcome. Check the provider before another attempt. No new automation or remote agent permission is granted by a successful read.

## Maintenance and verification

- [Conversation registry](../zeno/app_conversation.py) owns supported phrases and service examples. [Read adapters](../zeno/app_reads.py) format bounded provider results. [Reviewed actions](../zeno/app_changes.py) resolve targets and recheck them before writes. [Gmail](../zeno/mail_conversation.py) keeps its own private selection logic.
- [App monitoring](../zeno/app_watch.py) owns the per-workspace SQLite schedule, credentials comparison, partial results, leases and alert acknowledgment. [Specialist policies](../zeno/app_agents.py) and the [agent runtime](../zeno/agent_runtime.py) limit local evidence by role. Run `.venv/Scripts/python.exe -B -m unittest tests.test_app_watch` to check the monitor without contacting real accounts.
- Open **How Zeno handled this** to inspect operation, outcome, result count, timing and model routes. **Save diagnostic summary** downloads a JSON file containing status, operation, timings, last success and attempt outcomes. It leaves out prompts, file names, user identifiers and provider responses. Last success refers to this operation in the workspace. Always check the currently selected account.
- Run `.venv/Scripts/python.exe -B -m unittest tests.test_app_conversation tests.test_operator_foundation` for local fixtures. Run `.venv/Scripts/python.exe -B -m scripts.check_operator_ui` for Chrome with synthetic data. Neither script requires personal accounts.
- The local source and installed app use different configuration directories. The live Gmail check used installed credentials in process with temporary test storage. No credentials were copied into the development profile. An existing installer does not include these source changes.
- On Windows, run `.venv/Scripts/python.exe -B -m scripts.check_app_speech` to generate temporary spoken examples with Windows SAPI and transcribe them locally using the installed offline speech model. The script uses simulated accounts and blocks general fallback. It does not test room noise, a person's accent or a physical microphone.
- The voice path recognizes several local speech recognition variants of “Tuya devices” and “unread mail”. A standalone spoken Spotify catalog search for “Jaz” is interpreted as the music genre “jazz”. Type the artist name to preserve its exact spelling. The search query appears in the private result.
