# Step 11: the three confirmed operational workflows (dry-run status)

Scope (per the owner): only these three. The general message inbox is finished as it is and is not extended here.
Code: `workflows/step11_workflows.py` (plans), `step11_plan.py` and `phase2_plan.germany_not_sending` (reused), `step11_intake.py` (queue, reused), `phase2_reader.py` (now also returns each row's order number and every flag badge). Tests: `validation/test_step11_workflows.py` (46) and `validation/test_step11_pipeline.py` (54).

**Nothing executes.** Every plan has `can_execute: False`, `executed: 0`, `messages_sent: 0`. No Teams/Discord access, no OM write, no reply. `python step11_workflows.py status` prints the matrix below; `python step11_workflows.py plan REQUESTS.json [SNAPSHOTS.json]` prints dry-run plans from local files.

## How a request becomes a plan
Teams/Discord message (a person pastes a record, or the mock/gated feeds and `step11_intake` queue it) -> a CLASSIFIED entry with ONE strong order reference -> `request_from_queue_entry` -> `plan_request` -> an ordered step list. Uncertain entries (no/weak/several references, ambiguous kind, unmapped channel) stay with a person. The same request on Teams AND Discord is one plan listing both messages. Steps where the order is looked up use `locate_order` on list snapshots a person/the read-only reader captured: exactly one row with that order number, else NOT_FOUND or AMBIGUOUS (never guessed).

## Completion status (25 steps across the workflows; updated 2027-01-01 for the confirmed Cancel control)
| State | Count | Meaning |
|---|---|---|
| READY (done in the dry run) | 5 | locate the order (read-only, by order number) |
| NEEDS_INPUT | 2 | a person supplies the requested warehouse / the checked stock values; then the local check runs |
| PERSON | 10 | read the request, tell the requester: no Teams/Discord access is built, nothing is sent |
| MISSING_CONTROL | 4 | no OM control was found |
| CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN | 1 | the owner confirmed the control (Cancel = red X); what a label or shipment changes and what happens after the click are unknown |
| MISSING_RULE | 2 | the business rule is not stated |
| KNOWN_CONTROL_NOT_CONFIGURED | 1 | the control was seen working once, no guarded executor is configured for this workflow |

### 1. MSG / Post requests (document: "do that")
| Step | State | Blocker |
|---|---|---|
| Read the request | PERSON | no access |
| Find the order | READY | U57 if not found |
| Cancel | **CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN** | **U36**. Owner-confirmed from an OM screenshot: the **red X is Cancel**, the **red trash-bin is a separate Delete** (never used). We have not clicked or inspected it and hold no selector; red X icons also appear on flag badges in list rows, so it must be identified from the screenshot, not by the icon. UNKNOWN: what to do when a label or shipment exists, what happens after the click, requester verification. Irreversible: never auto-approved. |
| Address change | MISSING_CONTROL | **U37** (evidence review 2027-01-01). The address is plain text on the order page; the only edit icon is for the customer email. None of the document's screenshots shows an address screen (none are in the Step 11 section). Static evidence only: a control shown only on interaction, on another page, or on the sales channel would not have appeared. Next: the owner's screenshot of the address-edit screen, or a read-only look at ONE named order page with a person pointing at the control. |
| Alternative | MISSING_RULE | **U38** (evidence review 2027-01-01). The meaning is not defined anywhere; the only mention is the Step 11 line. Candidate readings that exist in the OM but are NOT confirmed: a different product/SKU (the only documented item change is Step 7 wrong-SKU correction, U27/U31), a replacement order (Sources REPLACEMENT / RESEND, `Rep_*` saved filters), a different shipping service, a different warehouse. Replacement item identification and the control are unknown; no item-change control was seen on the order page. Nothing is built for an assumed meaning. |
| Tell the requester | PERSON | automation never replies |

### 2. Packlist label issue: Hold -> Warehouse change -> OK
| Step | State | Blocker |
|---|---|---|
| Read / find | PERSON / READY | |
| **Hold the order** | KNOWN_CONTROL_NOT_CONFIGURED | **U56**. Move > destination Hold was verified once on a New order (U18). `hold_move.py` is fixed to Steps 2, 4, 5. The source queue for a packlist issue is NOT stated. Evidence only, not confirmed: In Progress has a "Labelled" sub-tab (has a label, waiting to be picked and moved to Dispatched); Packing is another candidate. Not imported, not called. |
| Check the requested warehouse | NEEDS_INPUT, then DRY_RUN_OK / REFUSED / ALREADY_THERE | Exact match against the OM's warehouse options ("No Warehouse" excluded); case, spacing and look-alikes are refused. A person types the name (message text is never read). |
| **Change the warehouse** | **CONTROL_DOCUMENTED_NOT_IDENTIFIED** | **U39** (evidence review 2027-01-01). CORRECTION: the document describes a warehouse change as an existing OM action on a filtered selection with a confirm step (Step 14 choose the warehouse and confirm; Step 20 change the warehouse name to Unit 3; Step 34 the same). Not identified in the OM: which button or dialog, whether it works on one order. The document's names (Unit 3, Unit 4, Schmutter, Kronen) differ from the OM's (UK Unit3, UK Unit4, Trossingen schmutter str, Trossingen kronen str): mapping not confirmed, so only exact OM names are accepted. |
| **OK** | MISSING_RULE | **U39**. Not defined. Candidate readings, none confirmed: the confirm step of the warehouse choice (Step 14: "choose and confirm"); a Move out of Hold (Step 14 moves Hold orders to In Progress); booking after the change (the group's message says "change the warehouse and book"). |
The documented order (Hold, then warehouse, then OK) is kept and tested.

### 3. Germany not sending -> OM stock check -> Book from UK
| Step | State | Blocker |
|---|---|---|
| Read / find | PERSON / READY | |
| **Check stock in the OM** | **SCREEN_IDENTIFIED_RULE_MISSING** | **U40** (evidence review 2027-01-01). The stock screen is the **Products page** (Step 15 and its screenshot; the LEDSone app, not the order list): per SKU it shows German Inv, DE Location, UK Stock (Total, Unit 1/2/3/5, Supply) and 30 days sales. Its URL is unknown (U31) and reading it is not approved. Unknown: which figures count as German/UK stock, quantity and combo-SKU handling, who confirms, what if neither has stock (Step 16 suggests Hold; unconfirmed here). A person who checked supplies the values. |
| Decide | NEEDS_INPUT, then DRY_RUN_OK | Reuses `germany_not_sending`: CANDIDATE_BOOK_FROM_UK only if German stock is verified absent AND UK stock verified present; an order already Book from UK = NO_ACTION; anything else = PERSON. The info flag "DE out of stock -> UK", when on the order, is shown as evidence only (its meaning is unverified, U32/U34) and never replaces the stock check. |
| **Book from UK** | **CONTROL_DOCUMENTED_NOT_IDENTIFIED** | **U33** (evidence review 2027-01-01). CORRECTION: the document describes the booking-flag change as an existing action on a filtered list (Step 9 to DE; Step 14: orders without German stock get the UK flag), so it exists. Not identified in the OM: button or dialog, one order or a selection, confirm, undo; none on the order page or list toolbar; flag badges have only a remove icon. Unknown whether a UK warehouse choice follows. `step09_flag_update` is Book from DE only and disabled (`LIVE_WRITES_BUILT = False`). |

## What is missing, exactly
**OM controls (nothing to click has been found or approved):** change an address (U37); change a warehouse (U39); see German/UK stock (U40); set Booking Flag Book from UK (U33); plus, for Hold, a configured and guarded executor for these orders (U56).
**Lakshi rules:** U36 cancel procedure and requester verification; U37 address change procedure; U38 what an alternative is; U39 target warehouse and what "OK" is; U40 how stock is checked and who confirms; U56 which queues/chips may be moved to Hold for a packlist issue; U57 which reference the message gives and where to look. Also U41-U44 (how messages reach us, channel names, wording, access) for the intake side.

## To finish these workflows live (nothing below is done)
1. Lakshi answers the open questions in `documentation/lakshi-step11-open-questions.md` (U36 partly, U37-U40, U56, U57).
2. The OM owner shows (or approves a read-only look at) the controls for cancel, address, warehouse, stock and Booking Flag, one named page at a time.
3. A guarded executor per workflow is then built like `hold_move` (fresh read, exact checks, one order, read-back, no retry), tested on mocks, and only run after a separate explicit approval for one named order.

## End-to-end dry run (added 2027-01-01)
`python step11_pipeline.py demo` runs fabricated Teams + Discord messages and a fabricated OM (three list pages in the real page structure, built by `step11_mock.py`) through the whole chain and prints a checklist a person can follow. `python step11_pipeline.py run MESSAGES.json PAGES.json [EXTRAS.json] [--json]` does the same on **local files** a person prepared (messages pasted as raw records per platform, list pages captured by a person or the read-only reader, and the values a person typed after checking). Nothing is fetched or contacted; the queue lives in memory. Library entry point: `step11_pipeline.run_pipeline`.

Chain: feeds -> `step11_intake.run_intake` (classify, references, exact OM warehouse names only, duplicate merge) -> `phase2_reader.parse_orders` (order number, flags, label/shipped/merged, complete/filtered) -> `usable_snapshots` -> `plan_from_queue` -> `render_text`.

What the dry run now guards (each is tested):
- **Lists that cannot be trusted are not used:** a list with a filter chip (it can hide orders), older than 30 minutes or without a capture time, or not a list at all is rejected with a warning; an incomplete list (page 1 of several) makes "not found" inconclusive, never "does not exist"; a list that cannot be parsed is reported as an error.
- **Order found exactly once:** zero, several (also across queues) or an inconclusive miss are reported with rule U57; nothing is guessed.
- **Order state:** a label or shipment on a cancel, address or warehouse request, and a merged order, are flagged for a person.
- **Warehouse for the packlist flow:** the name is taken from the message only if it is an exact OM option and named once (a person confirms); two names = a person picks (from/to unclear); a person-typed name overrides; anything that is not an exact OM name is refused; "already there" is flagged.
- **Duplicates:** the same request on Teams and Discord is one plan; a cancel and an address change on one order are two plans (fixed: they were wrongly merged); re-running over the same messages adds nothing; a new message about an already reviewed request reopens it (fixed: it used to be absorbed silently).
- **Person values are restricted:** only `requested_warehouse`, `current_warehouse` and `stock` can be added to a request; a typed value can never change the kind, the order, or the execution flags.
- **Failures are reported, not hidden:** a feed that fails (the other platform is still planned), an unreadable page, too many messages or requests, and the inputs are never modified.
- **Privacy:** the report contains references, kinds, states and rule ids, never message text.

## Exactly what is left
**Deferred by the owner (not attempted):** the real Teams connection, the real Discord connection, fetching real messages (administrator setup in `step-11-connector-setup.md`, U41-U55).

**BLOCKED, not invented:**
| Blocked item | Needs | Rule |
|---|---|---|
| Cancel the order | control CONFIRMED (red X); still needed: label/shipment handling, post-click behaviour, requester verification | U36 |
| Change the address | the OM control, who confirms, label handling | U37 |
| Handle an alternative | the meaning and the approver | U38 |
| Hold the order (packlist) | the queues and filter chips to require; a configured guarded executor | U56 |
| Change the warehouse, and "OK" | the OM control, the target rule, what "OK" is, how the order leaves Hold | U39 |
| Check German/UK stock | where and how in the OM | U40 |
| Book from UK | the Booking Flag control, undo, side effects, an executor | U33 |
| Which reference and which queues to search | what staff write; the queues | U57 |
Once each answer exists the remaining work is one guarded executor per workflow (fresh read, exact checks, one order, read-back, no retry, plan-bound approval), tested on mocks, then a separate approval for one named order. No executor is built or configured now, on purpose.

## Audit of the seven clarification questions against the evidence (2027-01-01)
| # | Question | Status | What is still unanswered |
|---|---|---|---|
| 1 | Cancel; what if a label exists | PARTLY ANSWERED | Control confirmed (red X). Unknown: label/shipment handling, post-click behaviour, requester verification (U36). |
| 2 | Where is the address edited | UNANSWERED (evidence reviewed, nothing found) | Whether it is in the OM at all, the screen, the save step, label case, who confirms (U37). Only the email edit icon was seen; no document screenshot shows it. |
| 3 | What is an alternative | UNANSWERED (evidence reviewed, nothing found) | Which of the candidate readings it is, how the replacement item is identified, who decides, the control (U38). |
| 4 | Hold from which status; where is the warehouse changed | UNANSWERED | Source queues (U56), the warehouse control (U39). The Hold move itself was verified once; the warehouse control was not seen. |
| 5 | What is "OK" | UNANSWERED | Button, move or message; release from Hold and to which status (U39). |
| 6 | How stock is verified; where Book from UK is set | UNANSWERED | Stock screen, who confirms (U40); the Booking Flag control, undo, and the meaning of the info flag (U33). |
| 7 | Which reference; which queues | UNANSWERED | What staff write and which queues to search (U57). The local lookup matches the order number on list rows. |
The questions Lakshi still has to answer, without the confirmed facts, are in `documentation/lakshi-step11-open-questions.md`.

### Packlist label issue: evidence review (2027-01-01, offline)
- **Confirmed:** Move with destination Hold works (once, on a New order); the Move dialog also offers Inprogress and Dispatched; a warehouse change exists as an OM action (per the document, Steps 14, 20, 34); the warehouse options in the panel (11 places plus "No Warehouse").
- **Not identified:** the source queue (U56); the warehouse-change button or dialog and its confirm step (U39); what "OK" is and where the order goes afterwards (U39); whether booking follows.
- **Caution for the intake:** the Teams Packlist group is also where picking posts are made (Step 34: "post the picking in the Teams Packlist and label issues group"), so a message there is not automatically a label-issue request. The intake already keeps a channel-only kind UNCERTAIN.
- Step table now: `CONTROL_DOCUMENTED_NOT_IDENTIFIED` (1 step) joins the matrix: 10 PERSON, 5 READY, 3 MISSING_CONTROL, 2 MISSING_RULE, 2 NEEDS_INPUT, 1 KNOWN_CONTROL_NOT_CONFIGURED, 1 CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN, 1 CONTROL_DOCUMENTED_NOT_IDENTIFIED (25).

### Germany not sending: evidence review (2027-01-01, offline)
- **Confirmed (from the document and its screenshot):** the stock screen is the Products page; Step 14 and Step 9 describe booking-flag changes as existing actions on a filtered list; the OM shows the info flag "DE out of stock -> UK" on some Book from UK orders (3 of the 6 orders read on 2027-01-01).
- **Unknown:** the stock figures and rule, combo handling, who confirms, what sets the info flag, the flag-change control and undo, whether a UK warehouse choice follows, and what to do when neither side has stock.
- **Caution:** the Products page has its own red X action; it is a different page from the order list's Cancel (U36). Never conflate them.
- Matrix of 25 steps: 10 PERSON, 5 READY, 1 MISSING_CONTROL (address), 2 MISSING_RULE, 2 NEEDS_INPUT, 1 KNOWN_CONTROL_NOT_CONFIGURED (Hold), 1 CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN (Cancel), 2 CONTROL_DOCUMENTED_NOT_IDENTIFIED (warehouse change, Book from UK), 1 SCREEN_IDENTIFIED_RULE_MISSING (stock).

