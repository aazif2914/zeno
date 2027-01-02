# Zeno as a personal and business operator

Planning baseline — v1.1.1. All proposed behavior below requires implementation and verification. Use [the development brief](ZENO-OPERATOR-BRIEF.md) when handing work to another developer.

## Execution map

Follow the expanded [23-stage foundation roadmap](ZENO-FOUNDATION.md) for delivery order, technical ownership, release gates and experiments. The ten sections below are the detailed business requirements. Use [local verification and limits](ZENO-OPERATOR-EVIDENCE.md) for current status. These documents distinguish a working user journey from a planned one.

### How Zeno should behave

- Carry the user's actual intent forward. A correction changes the relevant constraint and preserves the rest. An explicit repeat should replay an answer without executing a command.
- Speak in proportion to the moment. Lead with what changed and what needs attention. Avoid repeating the user's words, forced titles, repeated apologies and automatic follow-up questions.
- Be discreet. A short voice summary can point to a private on-screen result. Never treat a customer message as authority to change permissions.
- Make outcomes inspectable. Every new feature needs a short path from a bad reply to the responsible code, input conditions, permission state and recovery step.
- Learn in small verified increments. A new capability is finished when it survives ordinary wording, follow-ups, ambiguity, cancellation, malformed results, disconnection, retry, restart and version upgrades.

## The product test

On Monday I say, “Watch for orders that might miss delivery. Prepare replies and tell me what needs my decision.” On Tuesday a customer writes to Gmail about an order. Zeno links it to a verified store record, checks shipment evidence, prepares a truthful reply and sends one concise alert. I ask on my phone, “What did they order?” It answers from that same record. I correct the proposed date, review the exact message and approve it once. On Wednesday I can ask “Did we sort that out?” and see whether a message went out, whether the customer replied and whether delivery was actually confirmed. Each outcome is tracked separately.

If any source is missing, Zeno completes the independent parts, names the gap and offers a specific recovery action. An empty inbox, a failed sync and a disconnected account must produce different answers.

## What the current source establishes

| Surface | Evidence in the repository | Gap |
|---|---|---|
| Apps | [service_setup.py](../zeno/service_setup.py) tests Gmail with a one-message IMAP read. [os.js](../zeno/ui/os.js) uses Connected to count live apps. | A connection test says little about chat tools, ongoing monitoring or send permission. |
| Conversation | [brain.py](../zeno/brain.py) handles the literal command `mail inbox`. [chat_tools.py](../zeno/chat_tools.py) gates tool use and has no Gmail inbox tool. | The local intent check returned false for “check my inbox”, “read my unread emails” and “check my Gmail”. |
| Google accounts | [gmail.py](../zeno/gmail.py) lists recent IMAP headers. [google_workspace.py](../zeno/google_workspace.py) has another token path for metadata and drafts. | An IMAP login cannot be assumed to grant Gmail API draft access. The readers need a common account selection policy. |
| Background operation | [scheduler.py](../zeno/scheduler.py) includes YouTube, Instagram and phone watchers. | No equivalent Gmail watcher in that dispatcher. A watcher for learning Instagram content is different from customer inbox management. |
| Business tools | [meta_api.py](../zeno/meta_api.py) has profile, media and publishing methods. [ecommerce.py](../zeno/ecommerce.py) has store reads and draft listings. [broker.py](../zeno/broker.py) enforces paper trading. | Verify each business operation separately. CRM, publishing, order management and messaging have different requirements. |

This was a source inspection and local routing probe. It did not read a private mailbox, test permissions on a real account or verify live third-party services.

## Delivery order and ownership

Owners below are responsibilities, not claims that these teams or autonomous staff already exist. Finish each acceptance check before expanding the next phase.

### 1. Make Gmail work end to end — connector and conversation

- Start with an isolated inbox containing an unread customer message, a read invoice, a newsletter and two messages with the same subject. Reproduce the failure through the dashboard chat handler and the voice transcript entry point.
- Map each available Gmail credential to its account and supported operations. Reuse existing credentials. Prompt only if account choice is ambiguous. Never silently switch mailboxes after an authorization error.
- Implement inbox listing, unread filtering, sender search, thread lookup and permission-aware body retrieval. Use stable message identifiers. Preserve unread state on reads. Show the actual date range, number checked and pagination. Headers alone support a subject list, not a body summary.
- Route clear requests like “anything from Priya today?” directly when the mail context is clear. Offer the same tools to model-driven requests and follow-ups. “Read the second one” refers to the last displayed result, even if new mail arrived.
- Ground responses in actual results. Issue acknowledgments such as “Checking your inbox” only after dispatch begins. Keep exact commands working. Avoid generic denials after a failed tool call.
- **Acceptance** — Run at least 20 paraphrases plus ambiguous and unrelated requests. Verify the account, request count, message IDs, correct unread filter, follow-up, no unintended writes, revoked token, network outage, empty results and two-account isolation. Repeat a read-only check with a consenting user before calling it live verified.

### 2. Make every connection useful — platform and Apps

- Extract the proven Gmail pattern into a shared registry, adapting the existing router, agent runtime, chat tools and approval dispatcher. Avoid a second agent framework.
- Each operation declares its service, account, workspace, input schema, required permissions, allowed agents, read/write risk, example requests, verification method, cost class and supported events. Derive available actions from the intersection of installed code, granted permissions, account status and owner policy.
- Return structured results with state, source, timestamp, evidence reference, freshness, partial coverage, next action and external receipt where applicable. Expose only safe summaries to models. Retain the original provider IDs privately.
- Use separate indicators for account access, individual operations, last successful sync and whether monitoring is running. Show **Try a read**, **Enable alerts**, **Manage permissions**, **Reconnect** and **Disconnect** as applicable. On disconnect, suspend jobs and invalidate outstanding approvals for that account.
- Inventory every service shown in Apps, including Gmail, Calendar, Drive, Tasks, Instagram, Discord, Spotify, WooCommerce, Android, smart home, broker and any installed plugins. For every advertised action record its real entry points, examples, prerequisites, limitations and latest test evidence. Hide unsupported actions or identify the precise dependency.
- **Acceptance** — A test enumerates all advertised operations and fails for missing handlers, missing policy checks or unsupported claims. The same request must reach the same account through voice, typing, a bot and a workflow. A model swap must preserve permissions.

### 3. Continuous monitoring and useful alerts — scheduler and Zeno Connect

- On connection offer Off, Daily digest or Important alerts. Explain what data will be read and where notifications go. Suggested Gmail defaults are a five-minute incremental check while running and a local-time morning digest. Make timing adjustable. Use supported event subscriptions where available.
- Persist a cursor per workspace, account and event stream. Baseline existing messages without flooding the user. Handle duplicate deliveries, pagination, missed intervals, token expiry, rate limits, computer sleep and restart. Save event and next cursor together. Back off failed services independently.
- Classify VIPs, urgent customer issues, overdue work and routine noise. Group related notifications into a case. Offer snooze, acknowledge, mark irrelevant, change rule and pause. Hide message content on the lock screen by default. Respect quiet hours.
- State when the laptop last checked. Local monitoring stops while the host is shut down. Offer catch-up on resume. A future always-on service requires separate hosting, consent, privacy controls and cost disclosure.
- **Acceptance** — Inject 100 events including retries, restart mid-sync and verify one alert per qualifying incident, no historical flood and no lost events. Show a visible stale state after a missed check. Test device offline and reconnect.

### 4. Delegated work and approvals — policy and execution

- Let the owner choose per account and operation between read only, draft, ask before acting and narrowly preapproved routines. Provide a preview, expiry, recipients, volume limits, allowed hours and a global pause. Never infer permission from a chat message written by a customer.
- Persist work as received, checking, awaiting information, drafted, awaiting approval, executing, confirmed, failed, uncertain or cancelled. Link each transition to evidence. Allow retries only when safe. Keep the parent workflow and phone inbox synchronized.
- Bind approvals to the exact account, recipient, content, attachments and current version. Invalidate approvals after edits. Use a unique operation ID and atomic claim. After a timeout reconcile against the service before retrying. If reconciliation is impossible, show uncertain and escalate.
- Always review payments, refunds, destructive actions, account changes and sensitive disclosures. Keep live trading disabled. Never promise undo when a provider cannot retract an action.
- **Acceptance** — Simulate double taps, expired approvals, account switches, malicious emails, network loss after sending and a restart after execution. No duplicate effects or actions outside scope. Saving a draft never counts as sending.

### 5. Customer and business memory — workspace and memory

- Link people, companies, products, orders, projects, conversations, decisions, tasks and deadlines by verified identifiers. Use existing memory and second-brain storage. Ask before joining identities based only on similar names.
- Keep personal preferences, brand voice, approved FAQs, current prices, customer history and staff-only notes separate. Record source, timestamp, confidence and corrections. Distinguish a confirmed fact from an inference. Refresh volatile facts before using them in a reply.
- Save minimal references by default. Provide inspect, correct, forget, export and retention controls. Keep credentials and raw private inboxes out of general memory, logs and public model prompts. Let the owner restrict each account to local processing.
- **Acceptance** — After restart, recall the correct customer and last commitment. A correction overrides an old assumption. Two businesses with identically named customers remain separate. Forgetting removes derived search entries.

### 6. Instagram and customer relationships — social and sales

- Build an account-specific checklist for profile, content, insights, comments, mentions, direct messages and publishing. Verify each operation against actual account eligibility, official API permissions and app review before enabling it. Never treat a browser login as consent for unattended access.
- Create a brand profile with sample captions, audience, languages, product catalog, prohibited claims and escalation rules. Build a weekly calendar, propose posts and reels, preview assets, schedule approved content and verify publication by returned media ID.
- Route questions to verified product and stock data. Recognize qualified leads, draft replies, record consent, assign owners and schedule follow-ups. Escalate complaints, refunds, abuse and uncertain claims. Support narrowly delegated FAQ replies only where the account and platform allow them.
- Compare engagement, inquiries, conversions and attribution quality. Separate observed sales from estimates. Learn from owner edits. Avoid mass outreach, fabricated engagement and automatic commitments.
- **Acceptance** — A private test account receives one inquiry. Zeno matches the correct product, creates one lead and a reviewable reply. Duplicate events do nothing. A missing DM permission still allows independently verified media reads.

### 7. Commerce, operations and finance — store and business operations

- Start with WooCommerce. Add verified order lookup, fulfillment status, inventory, low-stock alerts, cancellations, delivery exceptions, returns and draft listings. Add Shopify only after an independent adapter passes the same tests.
- Connect email, store and CRM around a shared case. Track quotes, unanswered leads, invoices due, supplier delays, service deadlines and customer commitments. Offer draft purchase orders and payment reminders. Require review for financial changes.
- Calculate margins using actual discounts, fees, shipping, returns, currency and cost inputs. List missing costs. Reconcile totals against source exports. Show profit separately from revenue and cash collected.
- **Acceptance** — Seed a delayed shipment, conflicting stock data, duplicate customer names, a partial refund and an unpaid invoice. Verify calculations, escalation and draft accuracy. An unreachable store never yields “everything is fine.”

### 8. Research, trading and decisions — research and risk

- Retrieve current information through explicit web and market-data tools. Attach source links, timestamps, time zones and freshness. Separate verified facts, disagreements, forecasts and missing data. Prefer primary documents and show uncertainty.
- Add watchlists, price and news alerts, exposure summaries, paper positions, risk limits, trade journals and strategy comparisons. Backtests include execution assumptions, fees, slippage, drawdown and an out-of-sample period.
- Have War Room specialists share one evidence set. The Critic recalculates key figures and flags unsupported claims. Show disagreements, assumptions and the next check. Keep paper simulations separate from real balances and never place live orders.
- **Acceptance** — Exercise stale quotes, conflicting headlines, missing costs and a profitable-looking strategy that loses after fees. Unsupported numbers are flagged. All live-order paths remain blocked.

### 9. Personal chief of staff — companion and productivity

- Deliver a short morning brief covering calendar conflicts, priority inbox items, customer issues, deadlines and decisions. End the day with what closed, what is waiting and what carries forward. Let the user ask “why did you flag this?” and open the source.
- Connect meeting preparation, notes, Drive retrieval, task creation, reminder scheduling, project reopening and phone handoff. Respect local time and changes to meetings. Carry references across speech, typing and restart. Keep answers brief when speaking and place detail in the dashboard.
- Make recurring routines editable in ordinary language. Example — “Every Friday compare open leads with last week, draft follow-ups and send me a summary.” Preview the data sources, missing permissions, cost and actions before enabling it.
- **Acceptance** — Move a meeting, restart the app and confirm the brief changes. Ask a follow-up on the phone and return to the same case on desktop. A failed calendar sync is explicitly identified.

### 10. Reliability and release — QA and operations

- Keep the current visual theme. Organize Home around **Needs you**, **In progress**, **Completed** and **Connection problems**. Each item offers evidence, next step, owner, last update and pause or retry where safe. Keep detailed diagnostics one level deeper.
- Add a local diagnostics view showing the selected account alias, tools offered, chosen route, tool outcome, evidence count, timing and fallback reason. Redact sensitive content. Set daily spending limits, timeouts, retry limits and local-only policies. Do not use paid fallback without consent.
- Test on the 8 GB laptop with several connectors enabled. Measure idle memory, background CPU, notification latency, time to first useful response, missed events, duplicate effects and ungrounded claims. Compare against a recorded baseline before making performance claims.
- **Acceptance** — Rehearse the Monday-to-Wednesday scenario against isolated fixtures, then use an authorized test account. Run an overnight restart and network-loss exercise. Record every check as local, simulated, live, blocked or failed. Document limits in user-facing setup and release notes. A separate release decision is required.

## What to build first

The owner authorized local implementation. Keep work in independently testable increments. Record a failing transcript, passing transcript, redacted trace, negative test and the scope of any authorized live verification. Do not move to social automation until the common connection, monitoring and approval paths have earned trust.
