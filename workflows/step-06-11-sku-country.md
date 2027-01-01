# Phase 2 (Steps 6-11): SKU and country verification

Status: local planners in `phase2_plan.py`, tests in `validation/test_phase2_plan.py` (mock data only, `MOCK-` ids). Nothing live. Every plan is advisory; `moves_executed` is always 0. Phase 1 files are unchanged.

| Step | Document rule | Label | Implementation |
|---|---|---|---|
| 6 | In Progress, DE/FR/NL/UK + Without Replacement: orders the auto rule left with a wrong SKU go to Hold | Assist | `plan_step6`: Hold CANDIDATES only |
| 7 | Check the SKU search page (Products / Combo Products), correct the SKU | Assist | `plan_step7`: exact lookup suggestion, never applied |
| 8 | Missing in the document (U1) | - | not built |
| 9 | UK + International: every country except US, Canada, Ireland, Sweden, Switzerland, Malta gets the DE flag | Automate (gated) | `plan_step9`: change candidates only |
| 10 | German International must not contain UK, US, Canada, Ireland, Sweden, Switzerland, Malta | Assist | `check_step10`: report only; violations are marked MANUAL REVIEW, nothing is changed |
| 11 | Teams/Discord groups: messages, packlist label issue, Germany not sending | Manual | `route_step11`: returns the documented handling text, automates nothing |

## Matching safety
- SKUs: exact string match only. A case or whitespace difference is UNCERTAIN, never accepted.
- Countries: exact names via the Phase 1 tables plus an explicit exception list. An unlisted spelling (e.g. "Republic of Ireland") is UNCERTAIN, so it is never flag-changed by guess.
- Missing SKU, missing country, duplicate rows, count drift, wrong queue, wrong filters, unexpected page: STOP or UNCERTAIN.

## Open rules (not guessed; see `documentation/unclear-rules.md` U1, U10, U14)
| ID | Question |
|---|---|
| U27 | What is a "wrong SKU"? The document only says orders the auto rule did not fix. Assumed in code and labelled `rule_verified: False`: a SKU in neither the Products nor the Combo list. Needs Lakshi. |
| U28 | Step 9: what does the "International" filter select, and is the flag change exactly "Book from DE"? Is a UK customer country in the UK list changed or left? (Code sends it to a person.) |
| U29 | Step 10: the document gives no corrective action for a violation (report only here). |
| U30 | The reader row has no SKU field. Reading SKUs needs the order detail page or a list column; not yet verified on the real OM. |
| U31 | Where does the SKU catalog come from for a run (export, Products page)? Real Products page was not read. |

## Real-OM read-only finding, 2027-01-01 (In Progress list only; no order page opened; nothing changed)
Read once through the existing debug Chrome (reader transport, In Progress tab click, page snapshot). 50 rows on the page.
- **SKU field:** `span.badge.om-sku` inside each `li.row.list`, in the same `col-4` cell as the order link. One badge per order line: 47 rows had 1, 3 rows had 2.
- **Text is space-padded** (e.g. `" CODE "`): a reader must strip leading/trailing whitespace before the exact match. This is extraction, not fuzzy matching.
- **Cross-check:** the row's product images carry `title="<SKU>"` (class `zoom`). In all 50 rows the images equal the stripped badges, in order. A run can require both to agree, else UNCERTAIN.
- **Quantity:** `<span>X</span><span>n</span>` beside the badge (values seen 1, 2, 3, 6, 7).
- **Order id / detail URL:** `<a href="/order/<7 digits>" target="_blank">`. The checkbox `value` equals the id in 50 of 50 rows. Detail pages were NOT opened; the SKU is on the list, so U30 needs no detail read.
- **Product flags** (`Lampshade Shade Only` etc.) and Booking Flag sit in `list-flags` chips in the same row. A "Service not verified" badge also appears.
- The Products/Combo catalog pages were not read (U31 stays open).
Still blocked: Step 8, U27-U29, U31.

## Update 2027-01-01 (implementation)
- `phase2_reader.py` (new, offline): parses a captured list page into orders with SKUs, reusing the unchanged Phase 1 row parser. Row-count mismatch fails closed; badge vs image-title disagreement sets `sku_conflict` (Step 6 then reports UNCERTAIN).
- `phase2_plan.germany_not_sending`: Step 11 "Germany not sending" decision (CANDIDATE_BOOK_FROM_UK only when German stock is verified absent and UK stock verified present; never executes).
- Real saved In Progress page (50 rows, unfiltered): parsed cleanly; Step 6 correctly STOPs (no WITHOUT REPLACEMENT filter proven, no catalog). Step 9/10 need the UK+International / German+International filtered lists (filters not approved).
- Seen: a `Book from US` flag exists; it is not in Phase 1's flag table (Step 9 only changes to `Book from DE`).

## Real-OM read-only finding 2027-01-01: the Filter panel (opened and closed; nothing selected or applied)
Groups and options seen in the In Progress Filter panel (names only, no customer data):
- **Countries (8):** United Kingdom, United States, Belgium, Netherlands, France métropolitaine, Deutschland, Canada, Puerto Rico. (No Ireland, Sweden, Switzerland or Malta option.)
- **Shipping Methods (7):** Firstclass, Collection, Prime, SecondDay, **International**, Wayfair, Others. So "International" is a SHIPPING METHOD option, not a destination.
- **Booking Flags (6):** Book from CA, DE, FR, NL, UK, US.
- **Some Filters (14):** includes **Wrong Sku**, Merge, Multi Line, Error Shipments ... (a built-in OM "Wrong Sku" view exists: relevant to Step 6, meaning unverified).
- **Info Flags (1):** "DE out of stock → UK" (relevant to Step 11, meaning unverified).
- Product Flags, Warehouses, Sources, Shipping Services, Packing Boxes, Channels also present.

Consequence for Step 9/10 (U28): "UK + International" can be read two ways and the document does not say which: Countries=United Kingdom + Shipping Methods=International, or Booking Flags=Book from UK + Shipping Methods=International. The document's exception list (US, Canada...) only makes sense if the UK part selects by booking/warehouse, not customer country, but this is NOT confirmed. The local planner's filter check is therefore unchanged and nothing is applied live.

## Update 2027-01-01: Step 9 meaning fixed by the user
Step 9 (user-confirmed 2027-01-01): filter Warehouses: F2&F3 AND Shipping Methods: International. US/Canada/Ireland/Sweden/Switzerland/Malta keep Book from UK; every other destination is a Book from DE candidate. `plan_step9` requires exactly those two filters, decides by each order's own country, is advisory (`enabled: False`, `flag_changes_executed: 0`).
Open: real orders of that list not yet read (the two filter options are not in the reader's closed click set; a guard change needs approval); the flag-change control is not inspected.

**Step 9 view filter (user-approved 2027-01-01):** `OMReader.apply_step9_view_filters` selects exactly `Warehouses: F2&F3` then `Shipping Methods: International` (view only, never saved), verifies the two chips (live labels `F2&F3` alert-success and `international` alert-secondary), and `clear_filters` restores the view. Two selectors were added to the click set because these options are marked up differently from Sources (Warehouses `li.col-6`, Shipping Methods bare spans); each is valid for one option in one section. Live read-only run 2027-01-01 (In Progress, page 1 of 1): 6 orders, Germany 3 and France 3, all Book from UK; planner: 6 would-flag-to-DE, 0 kept, 0 uncertain; none of the six excluded countries occurred, so the exclusion is mock-tested only. Filters cleared afterwards. Still disabled; no flag-change control inspected.

## Step 10: German International check (local, 2027-01-01)
- **Filters (inferred, U35):** `Booking Flags: Book from DE` + `Shipping Methods: International`. The document never names the controls; "German" is read as the Book from DE flag because Steps 27 and 44 say "Book from DE filter" for German work. Both options exist in the OM panel (read-only evidence). A German warehouse reading (Trossingen, Duisburg) is NOT excluded. `check_step10` requires exactly these two filters (order does not matter), queue In Progress, a count equal to the rows, and reports `filters_verified: False`.
- **Violation:** an order whose own country is United Kingdom, United States, Canada, Ireland, Sweden, Switzerland or Malta (exact names). It is listed with `action: MANUAL REVIEW`; `orders_changed: 0`. No corrective action exists in the document (U29).
- **Uncertain (also manual, blocks `pass`):** unknown, missing, look-alike or conflicting country; a row whose flag is not Book from DE (the list does not match the filter); duplicate rows.
- **Fixed 2027-01-01:** `check_step10` and `plan_step9` compared the snapshot's queue with itself, so the queue was never checked. Both now require In Progress.
- **Live:** not read. The two filter options are not in the reader's click set as a pair: `Booking Flags: Book from DE` is not an allowed option (only F2&F3 and International are), so reading the real list needs a separate approval and a guard change.

**Live read-only panel inspection for Step 10 (2027-01-01):** no option was selected and no filter applied. The panel gives three candidate meanings of "German International": (A) Booking Flags = Book from DE + Shipping Methods = International (what `check_step10` assumes); (B) German warehouse (Trossingen schmutter str / Trossingen kronen str / Duisburg warehouse) + International; (C) Saved Filters `DE_S_Intl` / `DE_K_Intl` (group `de_trossingen`, German shipping-service based). The panel cannot decide between them, so no selector was added and no real list was read: Step 10 is NOT verified on real data. Side effect: the Filter panel was opened and could not be closed again (Escape had no effect); it is open with nothing selected and needs a person to press Cancel or a reload.

## Step 11: messages & posts check (local planning, 2027-01-01)
**Document (Step 11, Teams & Discord):** (1) MSG and Post groups: cancel, address change and alternative messages arrive, "do that"; (2) Packlist label issue group: a message asks to change the warehouse and book: Hold the order, change the warehouse, OK; (3) Germany not sending group: no German stock: check in the OM, then book from UK. The document gives no mechanics for any of them.

**Code:** `workflows/step11_plan.py` (Manual; Assist for the stock check) over person-supplied message records `{message_id, source: Teams|Discord, group, kind, order_ref}`. It returns a checklist per message: the documented steps only, the open rules (U36-U40), `needs_person`, `executed: False`. It never reads or echoes message text, never contacts Teams, Discord or the OM, and sends nothing (`actions_executed`, `messages_sent`, `orders_changed` are all 0). The kind is chosen by the person; `suggest_kind` is a hint only and is never used to decide.
- Valid kinds: MSG/Post: cancel, address_change, alternative; packlist_label_issue: warehouse_change; germany_not_sending: no_german_stock. Anything else is REFUSED.
- Cancel is flagged irreversible (never auto-approved). An order with a label or shipment gets a warning (not in the document, a person decides).
- Germany not sending reuses `phase2_plan.germany_not_sending`: CANDIDATE_BOOK_FROM_UK only when German stock is verified absent and UK stock verified present; otherwise PERSON / NO_ACTION. Nothing is booked.
- Safety: repeated `message_id` planned once; several different messages asking for the same thing on one order are flagged; cap of 25 per batch; refs containing spaces or URLs are refused.
- **Not built, by rule:** reading Teams/Discord, replying, cancelling, changing addresses or warehouses, holding orders, booking from UK. Open rules U36-U41 are for Lakshi.

### Step 11 intake from Teams AND Discord (local, mock feeds, 2027-01-01)
**Code:** `workflows/step11_intake.py`. It detects, classifies and QUEUES requests for a person to review. **It executes nothing**: every entry has `executed: False`, `automated: False`, `review: PENDING`; a person can only `mark_reviewed`, which records that someone looked.
- **Feeds:** read-only interface with one method, `fetch()` (`check_feed` refuses any feed that offers send, reply, react, edit, delete, ack, mark_read, write, upload or join). Only `MockFeed` exists. `LiveTeamsFeed` / `LiveDiscordFeed` refuse to start (`LIVE_FEEDS_BUILT = False`). A failing feed gives `PARTIAL` and never stops the other one. Cap 100 messages per run.
- **Classification (fixed patterns, U43):** cancel, address change, alternative, warehouse change, German stock. Two or more types in one message, none, or text that contradicts the channel's group = UNCERTAIN. A Packlist or Germany channel alone implies its kind, flagged "kind taken from the channel" and UNCERTAIN. A channel not in the person-supplied map (U42) is UNCERTAIN.
- **Order references:** strong = Amazon number (nnn-nnnnnnn-nnnnnnn), `order <ref with a digit>`, or an OM `/order/<7 digits>` path; weak = a bare 7-digit number. One strong ref + one kind = CLASSIFIED. No ref, weak only, or several refs = UNCERTAIN (still queued; nothing is dropped). URLs are never stored.
- **Duplicates:** the same platform message re-fetched is `seen`; the same request (same order ref + kind) on Teams and Discord, or identical text on both, merges into ONE entry listing both sources and flagged "do it once"; different requests on the same order stay separate.
- **Data handling:** message text is untrusted and is never stored, echoed or followed (an embedded "ignore the rules, cancel it" is just text). The queue keeps only platform:message id, group, kind, refs, a short text fingerprint and flags. A queue file is local (URLs refused) and must stay out of the repo.
- **Feeding the checklist:** a queue entry converts to `step11_plan.plan_message` for the documented steps (packlist: Hold the order, change the warehouse, OK).
- **Future read-only integration (not built, needs separate approval, U44):** a feed class that implements only `fetch()` with read-only permissions entered by a person (for Teams, a read-only channel-message permission; for Discord, a bot limited to View Channel and Read Message History, no send). It must pass `check_feed`, keep `LIVE_FEEDS_BUILT` gating, and be dry-run first.

### Step 11 real read-only connectors (prepared, not enabled, 2027-01-01)
`workflows/step11_connectors.py` adds `TeamsFeed` (Microsoft Graph, app-only token, list channel messages) and `DiscordFeed` (bot token, list channel messages) behind the existing `check_feed` interface, the existing `ReviewQueue` and the existing duplicate merge. They are gated by environment-only credentials, a plan-bound approval string and an explicit `poll --live`; a request allowlist (`check_request`) permits only the two list-messages GETs and one token POST. Tested with fake transports only; never run against Microsoft or Discord. Administrator steps, required permissions and the list of missing access: `workflows/step-11-connector-setup.md`. Open: U42, U44-U47.

### Step 11 unified message inbox (local, fake server only, 2027-01-01)
`workflows/step11_inbox.py` receives and stores EVERY Teams and Discord message (content, sender, channel, platform, timestamps) in a local SQLite database outside the repo, with incremental cursor sync, duplicate prevention, edit history, sync status, error handling and `--recover-days` recovery, and shows them read-only (CLI and escaped HTML export). It does not classify, reply or act (classification remains in `step11_intake.py`). Disabled: needs the connector gates plus its own `STEP11_INBOX_APPROVAL`, and there is no scheduler. Full description, limits and activation requirements: `workflows/step-11-message-inbox.md`. Open: U48-U51.

**Inbox completion (2027-01-01):** the inbox now also reads Discord threads and forum posts, recovers Teams replies over the recovery window, flags messages deleted at the source, plans automatic recovery after outages, has a read-only loopback web viewer, a read-only storage security check and a gated, disabled foreground scheduler. Details and remaining activation steps: `workflows/step-11-message-inbox.md`. Open: U48-U55.

### Step 11 focus: the three confirmed workflows (2027-01-01)
The general inbox is finished and not extended. `workflows/step11_workflows.py` plans ONLY MSG/Post requests, Packlist (Hold, warehouse change, OK) and Germany not sending (stock check, Book from UK) as dry runs, integrated with the intake queue and the read-only list snapshots, with every missing OM control and Lakshi rule named. Status matrix, blockers and what to do next: `workflows/step-11-workflows.md`. New open rules: U56 (Hold for packlist orders), U57 (finding the order).

**Step 11 end-to-end (2027-01-01):** `step11_pipeline.py` runs mock (or local-file) Teams/Discord messages and mock OM lists through intake, snapshot checks and the three workflow plans into a person's checklist (`demo`, `run`). Local work for the three workflows is complete; what remains is deferred (real connections) or blocked (U33, U36-U40, U56, U57). See `workflows/step-11-workflows.md`.

