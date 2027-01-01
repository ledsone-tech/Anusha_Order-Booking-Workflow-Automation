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
| Address change | MISSING_CONTROL | **U37**. The only edit icon on the order page is for the customer email. |
| Alternative | MISSING_RULE | **U38**. What an "alternative" is and who approves it. |
| Tell the requester | PERSON | automation never replies |

### 2. Packlist label issue: Hold -> Warehouse change -> OK
| Step | State | Blocker |
|---|---|---|
| Read / find | PERSON / READY | |
| **Hold the order** | KNOWN_CONTROL_NOT_CONFIGURED | **U56**. Move > destination Hold was verified once on a New order (U18). `hold_move.py` is fixed to Steps 2, 4, 5 (their sources, queues and chips); a packlist order's queues and required chips are not given. Not imported, not called. |
| Check the requested warehouse | NEEDS_INPUT, then DRY_RUN_OK / REFUSED / ALREADY_THERE | Exact match against the OM's warehouse options ("No Warehouse" excluded); case, spacing and look-alikes are refused. A person types the name (message text is never read). |
| **Change the warehouse** | MISSING_CONTROL | **U39**. A warehouse is plain text on the order and only a filter group in the panel: no control to change it was seen. |
| **OK** | MISSING_RULE | **U39**. What "OK" is (a button, a move, a message) and how the order leaves Hold. |
The documented order (Hold, then warehouse, then OK) is kept and tested.

### 3. Germany not sending -> OM stock check -> Book from UK
| Step | State | Blocker |
|---|---|---|
| Read / find | PERSON / READY | |
| **Check stock in the OM** | MISSING_CONTROL | **U40**. No stock view was inspected. A person who checked supplies the values. |
| Decide | NEEDS_INPUT, then DRY_RUN_OK | Reuses `germany_not_sending`: CANDIDATE_BOOK_FROM_UK only if German stock is verified absent AND UK stock verified present; an order already Book from UK = NO_ACTION; anything else = PERSON. The info flag "DE out of stock -> UK", when on the order, is shown as evidence only (its meaning is unverified, U32/U34) and never replaces the stock check. |
| **Book from UK** | MISSING_CONTROL | **U33**. No Booking Flag control was found on the list or order page; `step09_flag_update` is Book from DE only and disabled (`LIVE_WRITES_BUILT = False`). |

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
| 2 | Where is the address edited | UNANSWERED | Screen, button, label case, who confirms (U37). Only the email edit icon was seen. |
| 3 | What is an alternative | UNANSWERED | Meaning, who decides, where (U38). |
| 4 | Hold from which status; where is the warehouse changed | UNANSWERED | Source queues (U56), the warehouse control (U39). The Hold move itself was verified once; the warehouse control was not seen. |
| 5 | What is "OK" | UNANSWERED | Button, move or message; release from Hold and to which status (U39). |
| 6 | How stock is verified; where Book from UK is set | UNANSWERED | Stock screen, who confirms (U40); the Booking Flag control, undo, and the meaning of the info flag (U33). |
| 7 | Which reference; which queues | UNANSWERED | What staff write and which queues to search (U57). The local lookup matches the order number on list rows. |
The questions Lakshi still has to answer, without the confirmed facts, are in `documentation/lakshi-step11-open-questions.md`.

