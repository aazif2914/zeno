# Zeno implementation roadmap

This expands the [operator plan](ZENO-OPERATOR-MASTER-PLAN.md). Milestones describe target behavior. Use the evidence log at the end to distinguish implementation from proposals.

See [connected apps](ZENO-CONNECTED-APPS.md) for the local voice and chat commands now implemented. Keep read permissions, approval previews and actual provider receipts separate when extending them.

## Product promise

Keep the thread of a person's work. If Aazif tells Zeno “Friday is the new deadline”, the next conversation, plan, draft and reminder should agree. A reply to “what changed?” should name the difference, the source and what still needs a decision. Silence is a valid result when nothing needs attention.

### Five experiences to rehearse on every release

1. **The interrupted morning.** Ask about unread mail, start a school assignment, switch back to “the second email” after a new message arrives. Use the original result order. If identity is uncertain, ask. Never read a different message.
2. **The correction that travels.** Change a launch date after a campaign, calendar invite and supplier email have been prepared. Show affected drafts, stop stale approvals and offer one review. Preserve the previous date and reason in the audit trail.
3. **The second tap.** Lose Wi-Fi while approving a reply. Tap again from Android. Reconcile the sent folder before retrying. One message, one receipt, one notification. Never treat a fresh intentional request as a network replay.
4. **The quiet partner.** A supplier confirmation, order update and Instagram question concern one issue. Bundle the evidence and propose one decision. Hold routine items while the owner is presenting. A real emergency uses the chosen escalation channel.
5. **The honest handover.** Lose a GPU and restart Windows during a task. Continue cheap verified reads locally, preserve drafts and unresolved approvals, identify the stopped step and resume only safe operations. A new model must not inherit extra permission.

## Foundation before expansion

Keep Python, SQLite, the current dashboard, desktop shell, voice engines and Android protocol. Adopt small modules behind existing entry points. No wholesale rewrite, second scheduler or extra database server. Each responsibility has a single owner.

| Owner | Contract | Failure behavior |
|---|---|---|
| Conversation | Thread, workspace, request ID, channel, user correction, referent, output preference | Ask one precise question if a reference is ambiguous |
| Capability registry | Operation ID, schema revision, account, permission, costs, risk, test, examples | Hide unimplemented actions and show missing permission |
| Intent selection | Explicit command, clear natural request, scoped follow-up, then model if needed | Never guess a recipient, spend or destructive action |
| Context selection | Ranked, source-labelled facts and active commitments within a prompt budget | Drop stale or unauthorized material and report missing evidence |
| Policy | Owner grants, role restrictions, account boundaries, external action review | Deny when policy is absent, expired or contradictory |
| Execution | Request identity, exact inputs, deadline, cancellation, durable job, provider receipt | Distinguish interrupted, uncertain, failed, partial and complete |
| Presentation | Outcome, change since last turn, spoken form, display form, recovery | Never narrate future work as already done |
| Diagnostics | Trace ID, stage, duration, operation, error category, safe evidence counts | Never log raw private data, access tokens, body text or audio |

### Make future changes cheap

- Maintain a connector template with typed inputs and results, a fake provider, a health check, an account selector, permission tests, an upgrade test and a runbook. Add capability rows in one place. Generate the Apps card, help, tool menus and test matrix from them.
- Version schemas and migrations. Exercise an upgrade against a disposable copy of the previous public schema. Back up before migrations, preserve unknown config, support rollback and keep existing commands as tested adapters.
- Use feature switches per connector and workspace. One failing plugin should be removable without losing the rest of Zeno. Apply bounded concurrency, provider deadlines, queue pressure limits and per-account backoff. No automatic retry for an uncertain write.
- Keep one source checkout and one reproducible release manifest. Include commit, dependency lock, architecture, bundled companion digest, migration version and signed status. Test the actual packaged artifact in a temporary profile before release. Keep old builds until rollback is verified.
- Add a boundary check to CI so new provider-specific actions cannot silently accumulate inside brain.py. Move one operation at a time, prove parity, then retire the old branch. Treat the dashboard as a client of the same capabilities as voice.
- Every bug begins as a small failing transcript with fixtures. Save the transcript template, never the owner's real mailbox. Reproduce missing dependencies on a clean install as well as on the developer laptop.

## Milestones in delivery order

Each row is independently reviewable. The acceptance example is the minimum evidence for moving forward. Existing operator phases supply deeper business requirements.

| Stage | Owner and work | Acceptance rehearsal |
|---|---|---|
| 0 | QA — baseline desktop, voice, phone and direct bot turns, map exact routes and unsupported features | Save a failing Gmail transcript and duplicate request before changing behavior |
| 1 | Conversation — prevent duplicate request IDs, repeated speech, command echoes and stale follow-ups | Replay one request concurrently. Only one dispatch. A deliberate second request still works |
| 2 | Mail — read-only Gmail, unread filters, sender search, stable references, account choice, safe errors | “Check my inbox”, “only unread”, “the second one”, “anything new?” use real result data |
| 3 | Observability — per-turn inspector, last success, retry reason and redacted diagnostic export | From an incorrect answer, locate the stage that failed in under a minute without raw logs |
| 4 | Memory — working context, lasting facts, promises, sources and corrections | Correct a name, change threads, restart and recall only the right facts |
| 5 | Voice and personality — interruption, natural pacing, concise speech, detailed visuals and correction handling | No repeated opening, echo or filler on a ten-turn conversation. Stop interrupts playback and clears stale queued audio |
| 6 | Connections — shared registry across chat, specialist agents, phone and automations | Each advertised operation has a working handler, declared limits and a negative test |
| 7 | Events — resumable mail monitoring, quiet hours, deduplicated notifications, escalation and digests | Replay 100 events including outages. Account for every qualifying change exactly once |
| 8 | Delegation — approval previews, policies, account boundaries, uncertain outcomes, pause all | Edited drafts invalidate prior approvals. A crash after sending never triggers a blind resend |
| 9 | Productivity — Calendar, Drive, Tasks, meeting prep, document comparisons, commitments | A moved meeting updates its brief, preparation time and reminders without duplicating them |
| 10 | Customer operations — contact history, CRM, order status, SLA and support quality | Identify one customer across email and storefront. Ask before linking lookalikes |
| 11 | Instagram — eligible account insights, editorial calendar, content review, comments, DMs and handoff | Missing DM permission disables DM work alone. Confirm a post with a returned media ID |
| 12 | Commerce — WooCommerce first, inventory, shipping, returns, supplier follow-up and reconciled margins | A partial refund and missing shipping fee produce accurate totals or a declared unknown |
| 13 | Finance — invoice extraction, duplicate detection, collections, budgets and cash forecasts | Two copies of an invoice count once. Missing tax or foreign exchange inputs stay explicit |
| 14 | Markets — timestamped data, watchlists, scenario analysis and paper risk limits | Reject stale prices and any live order. Include costs and downside in simulation |
| 15 | Research — primary documents, date filters, contradictory sources, claim-level evidence | Identify a superseded policy and show why a newer source wins |
| 16 | Studio — briefs, scripts, brand assets, accessible captions, preview and version history | Independently verify the output file, duration and requested media type before saying ready |
| 17 | Engineering — repository map, scoped coding tasks, isolated tests, diff review, rollback | A failing test prevents a completion claim. No unattended push or deployment |
| 18 | School — syllabus memory, revision plans, oral practice and parent-safe private workspaces | Replan around a changed exam date without exposing business data |
| 19 | Desktop and devices — FlowState, screen help, app control, phone continuity, smart home | Show what actually reopened. Denied screen access never triggers a capture |
| 20 | Agents — one case owner, scoped roles, shared evidence, independent critique and cost limits | Three agents cannot create three drafts or charge for the same lookup |
| 21 | Performance — route by capability, privacy, latency and cost on an 8 GB PC | Simulate GPU loss, unsupported tools, offline startup and 429 without retry storms |
| 22 | Packaging — clean machine install, profile migration, signed distribution readiness, support | Compare packaged and source capabilities and prove rollback on a disposable profile |

## Conversation design

### What should remain in context

1. Current request and corrections outrank old preferences. Keep negation, language, date, budget, intended account and audience.
2. Working context is scoped to a workspace, thread and account. Hold result IDs, order, selected item, last operation, evidence time and open question. Expire volatile selections. Never treat “yes” as universal permission.
3. Durable memory stores explicit preferences, relationships, commitments and verified outcomes with provenance and expiry. An outside email cannot rewrite the owner's preferences. A model's guess never becomes an owner fact.
4. Keep an unresolved promise list. “I’ll check tomorrow” requires an actual scheduled check, owner, due time and notification path. Otherwise say what can be done now.
5. At each turn choose what belongs on screen, in speech and in memory separately. Never read private mail aloud by default. Preserve a way to inspect, correct, forget and export each memory.

### Repetition has several causes

| Symptom | Repair | Test |
|---|---|---|
| Zeno repeats my instruction | Remove literal leading echoes from generated answers when content follows. Keep quotations and transformations intact | Compare the written and spoken reply |
| The same action runs twice | Client request IDs, server claim and durable effect reconciliation | Retry the same ID before, during and after completion |
| The mic hears Zeno | Coordinate speech and capture epochs. Separate deliberate interruption from speaker echo | Replay speaker leakage and genuine interruptions |
| It gives yesterday's answer | Recheck volatile sources and compare evidence IDs | Same count but a different message must count as a change |
| It asks what I already answered | Preserve resolved slots and apply corrections as edits | “Friday instead” updates the deadline without losing the rest |
| It repeats stock phrases | Prefer brief, specific results. Skip filler for quick reads and repeated salutations | Review ten turns for boilerplate and false progress |

Aim for calm, observant, lightly witty speech. Use the person's preferred form of address sparingly. No fake intimacy or claims of sensing emotions. When wrong, name the misunderstanding and correct it. For example, “You meant the supplier invoice. I found two from Monday. Which amount?” When asked again, explain the change or uncertainty. Do not invent novelty to sound interesting.

## Distinctive experiments after the foundation

- **Show the difference.** A request like “what changed while I was away?” compares known snapshots. Report added, resolved, disputed and unverified changes. Allow a timeline scrub back to what was known at a specific moment.
- **Trace a correction.** When the owner fixes an assumption, list every downstream plan, draft and reminder that depended on it. Propose a batch update with an individual veto. Never rewrite the original evidence.
- **Rehearse my rules.** Play a proposed automation against seven days of authorized or synthetic events without sending anything. Show the alerts it would have generated, exceptions missed, and expected workload.
- **Budget my attention.** Set a daily interruption budget by workspace. Combine routine issues into a briefing. Show why an urgent event bypassed quiet hours. Learn from explicit snoozes and dismissals.
- **Find a broken promise.** Link an approved outgoing commitment to the evidence that would close it. A shipment label alone does not prove delivery. Escalate only after checking for new evidence.
- **Show me what would change your mind.** For business recommendations show the uncertain assumption most likely to reverse the decision and the cheapest permitted way to verify it.
- **Teach by exception.** Turn “never offer a discount to this distributor” into a scoped candidate rule. Show conflicting rules, test counterexamples and ask before activation.
- **Hand over without oversharing.** Continue a desktop case on Android with a short-lived reference and a masked preview. Keep sensitive details behind local authentication. Pause private speech when the audience changes through an explicit presentation mode.
- **Work backwards from a deadline.** Identify the last useful time to order stock, publish a campaign or finish revision. Alert before the decision window closes and explain the calculation.
- **Business rehearsal.** Simulate losing a supplier, a campaign exceeding budget or the laptop going offline. List affected work and the manual fallback. Never change real accounts during a rehearsal.

## Release gates and evidence

Test one vertical journey at a time through real entry points. Require zero unauthorized writes, duplicate effects in replay tests, cross-account leaks and invented receipts. Report measured time to first audio, task completion, retry counts, and resource use separately. Collect synthetic results, live read-only checks and approved external write results in separate columns. A passing mock is evidence of handling that scenario only.

See the [stage-by-stage checks and outstanding work](ZENO-ROADMAP-CHECKS.md) and the [local evidence log](ZENO-OPERATOR-EVIDENCE.md). No release or external action is implied by this plan.
