# T163 master HOLD tracker

The single list of everything unfinished, blocked or deferred. Each item appears once; a question is never repeated (later items point to the earlier one).
Created 2027-01-01 from `documentation/unclear-rules.md`, `documentation/lakshi-step11-open-questions.md`, the step documents in `workflows/`, and `.claude/skills/t163-phase1/SKILL.md`.
**Pending items: 27** (HOLD 4, BLOCKED 19, DEFERRED 4). Every item has **Answer: PENDING**.

**Status meanings.** BLOCKED = cannot go on until a specific answer arrives. HOLD = paused or not started; waits for a decision, an approval or a predecessor. DEFERRED = postponed on purpose by the owner.
**People.** Lakshi = workflow author (business rules). Owner = the project owner (approvals, access, data decisions). IT = whoever administers the machine, Chrome, Teams/Entra, Discord and the repository.
**Sheet ref.** = the question number in `documentation/lakshi-step11-open-questions.md` (the sheet already sent or to be sent to Lakshi).

## How to use this file when answers arrive
1. Find the item by rule id (or by sheet question number). Record the answer under its **Answer:** line (keep the date and who gave it).
2. Update the matching row(s) in `documentation/unclear-rules.md` (status and the answer; do not delete the history).
3. Do ONLY the item's **Next action**: change the relevant local code or state, add or update focused tests, keep every guard closed (no live access, no order change, no send) unless the answer comes with a separate explicit approval for one named action.
4. Run the focused tests, then the full suite (`python -m unittest discover -s validation -p "test_*.py"`); update `workflows/step-11-workflows.md` (or the step document) and SKILL.md; set the item's Status (done items move to the "Closed" list at the bottom).
5. Anything that would touch the live OM, Teams, Discord or the repository remote needs a fresh approval for that exact action (CLAUDE.md section 1).

## Summary
| ID | Task / step | Rules | Responsible | Status |
|---|---|---|---|---|
| H-01 | Step 1: auto rule and New check | U21, U11, U-1.x | Lakshi, IT | BLOCKED |
| H-02 | Step 2: remaining selection and move rules | U17, U-2.5 to U-2.12 | Lakshi | BLOCKED |
| H-03 | Steps 2, 4, 5: live pilot and activation | U22, U23, U25 | Owner, IT | HOLD |
| H-04 | Steps 3 and 4: Faire | U19, U12, U-3.3, U-4.1, U-4.3 | Lakshi, IT, Owner | BLOCKED |
| H-05 | Steps 3 and 5: Avasam | U20, U-3.5, U-3.7 to U-3.10, U-5.2 to U-5.5 | Lakshi, IT | BLOCKED |
| H-06 | Steps 6 and 7: wrong SKU | U27, U31, U32 | Lakshi, IT, Owner | BLOCKED |
| H-07 | Step 8: missing from the document | U1 | Lakshi | BLOCKED |
| H-08 | Step 9: UK + International flag to DE | U34, B3, B4 | Lakshi, Owner | BLOCKED |
| H-09 | Step 10: German International check | U35, U29, U10 | Lakshi | BLOCKED |
| H-10 | Step 11 MSG/Post: cancel | U36, U14 | Lakshi, Owner | BLOCKED |
| H-11 | Step 11 MSG/Post: address change | U37 | Lakshi, Owner | BLOCKED |
| H-12 | Step 11 MSG/Post: alternative | U38 | Lakshi | BLOCKED |
| H-13 | Step 11 packlist: Hold | U56 | Lakshi | BLOCKED |
| H-14 | Step 11 packlist: warehouse change and "OK" | U39 | Lakshi, Owner | BLOCKED |
| H-15 | Step 11 Germany not sending: stock check | U40 | Lakshi, IT | BLOCKED |
| H-16 | Booking-flag control (Step 9 and Step 11) | U33 | Lakshi, Owner | BLOCKED |
| H-17 | Step 11: finding the order from a message | U57 | Lakshi | BLOCKED |
| H-18 | Step 11 intake: channel names and classification | U41, U42, U43 | Lakshi | BLOCKED |
| H-19 | Real Teams connection | U45 | IT, Owner | DEFERRED |
| H-20 | Real Discord connection | U46, U52 | IT, Owner | DEFERRED |
| H-21 | Live feeds: approval, secrets, first run, scheduling | U44, U47, U50, U51, U53 | Owner | DEFERRED |
| H-22 | Inbox storage and privacy | U48, U49, U54, U55 | Owner | DEFERRED |
| H-23 | Document gaps in later steps | U2, U3, U4 | Lakshi | BLOCKED |
| H-24 | Service definitions and thresholds | U5 to U9 | Lakshi | BLOCKED |
| H-25 | Steps 12 to 59 (Phases 3 to 8): not started | U11 | Lakshi, Owner | HOLD |
| H-26 | Repository housekeeping | none | Owner, IT | HOLD |
| H-27 | Debug Chrome housekeeping | none | Owner, IT | HOLD |

---

## Phase 1: Steps 1 to 5 (Order intake and Hold)

### H-01 Step 1: auto rule and New check
- **Task / rules:** Step 1 (Assist), U21, U11, U-1.1 to U-1.10 (`workflows/step-01-new-orders-check.md`).
- **Done / confirmed:** the report planner `step01_check.py` is built and mock-tested and was dry-run on the real OM. Manage Rules shows "(DISABLED)" and lists only SKU rules; the Hold tab has a Rule Run button.
- **Unanswered:** (a) Is the automatic rule active, when does it run, and how can we tell it has run? (b) What makes an order "need booking that day", and what should be done with orders left in New (exactly Step 2, or more)? (c) What is a normal New count and which count raises an alert? (d) Exact order and timing when new orders arrive while the rule runs (U11, shared with H-25).
- **Responsible:** Lakshi (a to d); IT for the read-only technical check of U21.
- **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** record in the Step 1 document and rules; set the Step 1 label (Assist); add the thresholds and report columns to `step01_check.py`; tests.

### H-02 Step 2: remaining selection and move rules
- **Task / rules:** Step 2 (New to Hold), U17, U-2.5 to U-2.8, U-2.10 to U-2.12. The same move questions for Faire and Avasam (U-4.7, U-4.8, U-4.9, U-5.6: move control, reversibility, batch limit, timing) are answered here once and apply to Steps 4 and 5.
- **Done / confirmed:** eligibility settled by Lakshi on 2026-12-31 (Country UK/DE/FR/NL AND Source WITHOUT REPLACEMENT; U26); planner, guarded executor (mock) and real-OM dry run exist; Move to Hold works on one order (U18); the blank Source chip signature is handled (U24).
- **Unanswered:** (a) The Country chips Deutschland and France metropolitaine return 0 orders although German and French customers exist: how are DE and FR orders selected (U17)? (b) Other sources (AMAZON, EBAY, SHOPIFY, REPLACEMENT, RESEND) or other countries (Belgium, US, Canada, Puerto Rico) in the same filter: left in New on purpose? (c) Can one order match both Step 2 and Faire/Avasam? (d) Select-all on one page or all pages; page size? (e) Can a Hold order be moved back, and by whom? (f) Timing against Step 1 and Step 12; is the move the same procedure in Step 12? (g) Maximum orders per move?
- **Responsible:** Lakshi. **Status:** BLOCKED (for live use). **Answer:** PENDING.
- **Next action:** update the Step 2 planner (exclusion reports, batch limit, selection scope) and the Step 2 document; tests.

### H-03 Steps 2, 4, 5: live pilot and activation
- **Task / rules:** one-order pilots and activation (SKILL "Remaining tasks" 1 to 3), U22, U23, U25.
- **Done / confirmed:** reader, transport, driver (live read-only runs succeeded), guarded `hold_move` executor (mock only), baseline capture, activation store; Move > Hold verified once.
- **Unanswered:** (a) Does the owner approve a one-order Step 2 pilot, with the exact text `approved:<order id>` for a fresh candidate, and later a separate final approval before any activation? (b) Real baseline capture: approved? (c) Technical: is "Created At" the same for eBay, Amazon, Avasam (its row date showed year 0026) and Faire (U22); the Move driver path has only run against a fake, so a markup probe of the real Move control comes first (U23, U25).
- **Responsible:** Owner (approvals); IT (Chrome session at 800 px, the probe).
- **Status:** HOLD. **Answer:** PENDING.
- **Next action:** re-run the dry run, then follow "Pilot procedure" in SKILL.md for ONE order; verify (in Hold, gone from New, claim confirmed); stop and ask for the final approval. Tests and guards unchanged.

### H-04 Steps 3 and 4: Faire
- **Task / rules:** Faire intake and Faire to Hold, U19, U12, U-3.3, U-4.1, U-4.3; Faire Accept automation.
- **Done / confirmed:** sync checker and Step 4 planner built and mock-tested; Faire order number = display number without "#"; scope and countries answered by the document; Accept stays Manual.
- **Unanswered:** (a) Where and under which Source label do accepted Faire orders arrive (no Faire store or orders were seen; needs a read-only check on a day with an accepted order) (U19). (b) How long until Faire and Avasam orders sync, and what proves it is done (U12; also covers U-4.5 and U-5.4)? (c) Which Faire orders are accepted: all new, or criteria; is there a decline path (U-3.3)? (d) Select by Source FAIRE or by store Channel (U-4.1); can a Faire order also match Step 2 (U-4.3)? (e) Faire Accept automation: authorized access and the interface.
- **Responsible:** Lakshi (b, c, d); IT (a); Owner (e). **Status:** BLOCKED (Accept automation stays Manual). **Answer:** PENDING.
- **Next action:** set the Faire Source/label and sync proof in `step03_sync_check.py` and `step04_plan.py`; tests; Accept automation only after access and a named interface.

### H-05 Steps 3 and 5: Avasam
- **Task / rules:** Avasam import and Avasam to Hold, U20, U-3.5 (Avasam part), U-3.7, U-3.8, U-3.9, U-3.10, U-5.2, U-5.3, U-5.5.
- **Done / confirmed:** the import is an OM function (order list action menu, Upload CSV, Import file; the Booking Flag is required, default Book from UK; the file chooser accepts .csv only); local import/cancel tools with a duplicate guard; scope for Step 5 answered (only the uploaded orders).
- **Unanswered:** (a) The Avasam store shows "No connection in OM": which store tokens are expired, is Avasam one (U20)? (b) Which Booking Flag, Subsource, Warehouse and Marketplace are chosen for the import (U-3.8)? (c) The staff export is Excel: is it saved as CSV first, or does Avasam export CSV (U-3.9)? (d) Which CSV column becomes the OM order number (U-3.5)? (e) What happens on a double upload and on rejected rows (U-3.7)? (f) Who supplies the expected list of uploaded orders, in what form (U-3.10)? (g) An Avasam order in New or another status: what then (U-5.2)? (h) Must Step 5 come before the Step 12/13 rule run (U-5.5, with U11)?
- **Responsible:** Lakshi (b to h); IT (a). **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** fix the import defaults and column mapping in `avasam_import.py` / `avasam_import_run.py`, the expected-list format and status handling in `step05_plan.py`; tests; live import only with a separate approval.

## Phase 2: Steps 6 to 11

### H-06 Steps 6 and 7: wrong SKU
- **Task / rules:** Step 6 (wrong SKU to Hold), Step 7 (SKU correction), U27, U31, U32.
- **Done / confirmed:** advisory planners `plan_step6` / `plan_step7`; the SKU field was found on the real list (`span.om-sku`, cross-checked by the image title, 50 of 50 agreed; U30 answered); the real page 1 had 0 SKU conflicts; the catalog was never read; the document says the correction is done through the SKU search link.
- **Unanswered:** (a) What is a "wrong SKU": not in the Products list and not in the Combo list (the code's assumption), or the OM's built-in "Wrong Sku" view (U27, U32)? (b) The URLs of the Products and Combo Products pages, and approval to read them read-only (U31). (c) How the SKU is changed on the order: which control.
- **Responsible:** Lakshi (a, c); IT (URLs); Owner (read approval). **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** set the wrong-SKU definition in `phase2_plan.py`; with the read approval load the catalog and validate on a real snapshot; tests. No SKU edit without a separate approval.

### H-07 Step 8: missing from the document
- **Task / rules:** Step 8, U1 (the document jumps from Step 7 to Step 9; 58 steps are written).
- **Done / confirmed:** nothing can be built; Steps 6 to 11 are otherwise handled.
- **Unanswered:** What is Step 8? (Or confirm it does not exist.)
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** write the Step 8 workflow document and a local planner with mock tests; update the step map.

### H-08 Step 9: UK + International flag to Book from DE
- **Task / rules:** Step 9, U34; the unverified items B3 and B4 of `workflows/step-09-live-approval-checklist.md`.
- **Done / confirmed:** filter = Warehouses F2&F3 AND Shipping Methods International (user, 2027-01-01); the six excluded countries keep Book from UK; advisory planner; view-only filter; real list read (6 orders: Germany 3, France 3, all Book from UK; 3 carried the info flag "DE out of stock -> UK"); dry-run flag-update module (disabled, mock executor only).
- **Unanswered:** (a) Should Step 9 skip orders that carry the info flag "DE out of stock -> UK" (U34)? (b) Should Germany and France orders on Book from UK in this list become Book from DE, and what happens to a source flag other than Book from UK (B4)? (c) A real list that includes an excluded-country order is needed to verify the six-country exclusion (B3).
- **Responsible:** Lakshi (a, b); Owner (read-only approval for c). **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** make the planner read the info flag and apply the answer; read the real list for B3; tests. The flag change itself waits for H-16.

### H-09 Step 10: German International check
- **Task / rules:** Step 10, U35, U29, U10.
- **Done / confirmed:** report-only `check_step10` (reading A); live panel inspection showed three candidate readings; the real list was not read.
- **Unanswered:** (a) What is "German International": (A) Booking Flag Book from DE + Shipping Method International, (B) a German warehouse (Trossingen schmutter, Trossingen kronen, Duisburg) + International, or (C) the saved filters DE_S_Intl / DE_K_Intl? Which queue (U35)? (b) What is the corrective action for a violation (U29)? (c) The country exception lists differ between Steps 9, 10, 31 and 32: intended (U10)?
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** set `STEP10_FILTERS` to the answer; ask the owner to approve adding the filter option(s) to the read-only click set; read the real list; tests.

### H-10 Step 11 MSG/Post: cancel
- **Task / rules:** U36, U14. **Sheet ref.** Q1.
- **Done / confirmed:** the Cancel control exists (owner, from an OM screenshot: the red X is Cancel; the red trash-bin is a separate Delete); the step is `CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN`; cancel is irreversible and stays Manual.
- **Unanswered:** (a) If a label or shipment already exists, what do you do? (b) After the Cancel click, what happens (confirmation, resulting status)? (c) How is the requester verified? (d) Confirm that message handling stays Manual (U14).
- **Responsible:** Lakshi; Owner for a screenshot of the post-click state and the selector. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** update U36 and the cancel step; design one guarded cancel executor on mocks (fresh read, exact checks, one order, read-back, no retry, plan-bound approval); tests. Live use only with a separate approval for one named order.

### H-11 Step 11 MSG/Post: address change
- **Task / rules:** U37. **Sheet ref.** Q2.
- **Done / confirmed:** evidence reviewed offline: no address-edit control found (address is plain text; only the customer email has an edit icon; no document screenshot shows one).
- **Unanswered:** (a) Is the address changed in the OM at all, or on the sales channel? (b) If in the OM: which screen, which button, how is it saved? (c) What if a label is printed? (d) Who confirms the new address?
- **Responsible:** Lakshi; Owner for a screenshot (or a named read-only look at one order page with a person pointing at the control). **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** record the control and rules; change the address step state; executor design as H-10; tests.

### H-12 Step 11 MSG/Post: alternative
- **Task / rules:** U38. **Sheet ref.** Q3.
- **Done / confirmed:** evidence reviewed: the meaning is not defined anywhere; candidate readings listed as unconfirmed (different SKU, replacement order, shipping service, warehouse).
- **Unanswered:** (a) Which of the four readings does an "alternative" mean (or another)? (b) How is the replacement item identified, against which list? (c) Who decides, and where in the OM (screen and button)?
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** define the alternative kind(s) in `step11_plan.py` / `step11_workflows.py`; reuse Step 7 machinery only if the answer says so; tests.

### H-13 Step 11 packlist: Hold
- **Task / rules:** U56. **Sheet ref.** Q4a.
- **Done / confirmed:** Move with destination Hold works (once, on a New order); the Move dialog offers Inprogress, Hold, Dispatched; `hold_move` is fixed to Steps 2, 4, 5 and is not used here; candidate source queues (unconfirmed): In Progress "Labelled", Packing.
- **Unanswered:** From which status or queue is a packlist-issue order moved to Hold, and which filters must be on when you do it?
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** add a Step 11 Hold configuration (allowed queues, required chips) to a guarded executor on mocks; tests; live only with an approval for one named order.

### H-14 Step 11 packlist: warehouse change and "OK"
- **Task / rules:** U39. **Sheet ref.** Q4b, Q4c, Q5.
- **Done / confirmed:** a warehouse change is documented as an existing OM action (Steps 14, 20, 34: select the filtered orders, choose or change the warehouse, confirm), not identified in the OM; the OM warehouse names are known and only exact names are accepted.
- **Unanswered:** (a) Which button or dialog changes the warehouse; one order or only a selection; what is the confirm step? (b) Do staff write Unit 3, Unit 4, Schmutter, Kronen for UK Unit3, UK Unit4, Trossingen schmutter str, Trossingen kronen str? Does the message name the new warehouse, or do you decide? (c) What is "OK": the confirm, a Move out of Hold, or booking? (d) If the order leaves Hold: to which status?
- **Responsible:** Lakshi; Owner for a screenshot of the warehouse control. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** record the control, the name mapping and the OK rule; update steps 5 and 6 of the packlist workflow and the warehouse-name validation (add the alias map only if confirmed); executor design as H-10; tests.

### H-15 Step 11 Germany not sending: stock check
- **Task / rules:** U40. **Sheet ref.** Q6a, Q6b, Q6c, Q6e, Q6f.
- **Done / confirmed:** the stock screen is the Products page (Step 15 screenshot: German Inv, DE Location, UK Stock Total / Unit 1, 2, 3, 5 / Supply, 30 days sales); the info flag "DE out of stock -> UK" exists; values stay person-supplied.
- **Unanswered:** (a) Which figure is German stock (German Inv or DE Location), which is UK stock (Total, or per unit; does Supply count)? (b) How is it compared with the ordered quantity; for a combo SKU, do all components need stock? (c) Who confirms before booking from UK? (d) If neither side has stock: Hold? (e) What sets the info flag: a rule or a person?
- **Responsible:** Lakshi; IT for the Products page URL (with U31, H-06) and Owner for a named read-only approval. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** encode the stock rule in the Germany decision (`germany_not_sending` and its plan step); if a read is approved, add a read-only stock lookup on mocks first; tests.

### H-16 Booking-flag control (Step 9 Book from DE and Step 11 Book from UK)
- **Task / rules:** U33. **Sheet ref.** Q6d.
- **Done / confirmed:** the flag change is documented as an existing OM action on a filtered list (Steps 9 and 14); not identified in the OM (order page, list toolbar and flag badges show none; badges only have a remove icon); `step09_flag_update` (Book from DE only) is built and disabled with dry-run, approval binding, ledger and read-back.
- **Unanswered:** Which button or dialog sets the flag; one order or a selection; what is the confirm step; how is it undone; is a UK warehouse chosen afterwards (Unit 3 / Unit 4 / F2&F3)?
- **Responsible:** Lakshi; Owner for a screenshot of the control. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** record the control; build a real executor behind `LIVE_WRITES_BUILT` for Book from DE and a Book from UK variant on mocks; tests; the first live write needs the CLAUDE.md section 5 approval package (`workflows/step-09-live-approval-checklist.md`).

### H-17 Step 11: finding the order from a message
- **Task / rules:** U57. **Sheet ref.** Q7.
- **Done / confirmed:** the local lookup matches the order number shown on list rows (exactly one match, else NOT_FOUND or AMBIGUOUS); stale, filtered or incomplete lists are not trusted.
- **Unanswered:** (a) Which reference do staff write in Teams/Discord (Amazon order ID, OM order number, other); one example with the digits changed. (b) Which queues are searched, in what order?
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** adapt the reference extraction and `locate_order` (key, queues, order of search); tests with the example pattern.

### H-18 Step 11 intake: channel names and classification
- **Task / rules:** U41, U42, U43. **Sheet ref.** Q4d.
- **Done / confirmed:** intake classification (fixed English and German keyword patterns), exact OM warehouse names, duplicate merge and review queue are built with mock feeds; a channel-only kind stays UNCERTAIN.
- **Unanswered:** (a) The real Teams and Discord channel names for MSG, Post, Packlist label issue and Germany not sending (U42). (b) The words staff really use (including Tanglish) for cancel, address, alternative, warehouse, German stock, and real redacted example messages (U43). (c) How do you tell a label-issue request from a normal picking post in the Packlist group? (d) How should messages reach the process while there is no live feed: pasted records by a person (U41)?
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** fill the channel map, tune the patterns with redacted examples, add regression tests for each example.

## Deferred: Teams and Discord connections (built, gated, never run live)

### H-19 Real Teams connection
- **Task / rules:** U45; administrator steps in `workflows/step-11-connector-setup.md` section 2.
- **Done / confirmed:** read-only Teams feed and a request allowlist built and tested on a fake transport; the Microsoft reference offers `ChannelMessage.Read.Group` (per-team consent, no private channels) or `ChannelMessage.Read.All` (tenant-wide, Microsoft protected-API approval).
- **Unanswered:** Which permission model (Group or All); are the four channels standard or private? Tenant ID, client ID, client secret, team ID and the four channel IDs.
- **Responsible:** IT (Entra/Teams administrator); Owner decides the model. **Status:** DEFERRED. **Answer:** PENDING.
- **Next action:** after setup: set the environment variables, run `check-config` and `approval`, then a supervised first read on a test channel (with the owner's approval). Nothing runs before that.

### H-20 Real Discord connection
- **Task / rules:** U46, U52; setup doc section 3.
- **Done / confirmed:** read-only Discord feed (messages, threads, forum posts) built and tested on a fake transport.
- **Unanswered:** Bot created with the Message Content intent, invited with permissions 66560 (View Channels + Read Message History only) and limited to the four channels? The server ID, which channels are forums, the four channel IDs, and whether private archived threads (Manage Threads) are needed.
- **Responsible:** IT (Discord server admin). **Status:** DEFERRED. **Answer:** PENDING.
- **Next action:** as H-19 for Discord (`STEP11_DISCORD_GUILD_ID`, `STEP11_DISCORD_FORUMS`), then a supervised first read.

### H-21 Live feeds: approval, secrets, first run, scheduling
- **Task / rules:** U44, U47, U50, U51, U53.
- **Done / confirmed:** approval strings bound to the exact channel list; a foreground scheduler built and disabled behind its own approval; a request allowlist that only permits reads.
- **Unanswered:** (a) Who approves the access, and who holds and rotates the secrets (U44, U47)? (b) Who runs the supervised first poll and the test channel to use, to confirm what the fake server assumed (U50)? (c) Polling interval, and approval to schedule at all (U51)? (d) Is polling recent Teams threads for replies acceptable, or should Microsoft's delta endpoints be evaluated (U53)?
- **Responsible:** Owner. **Status:** DEFERRED. **Answer:** PENDING.
- **Next action:** follow the activation list in `workflows/step-11-message-inbox.md` (supervised `sync --live` on a test channel, then a short supervised `schedule --live` window); adjust code only if the first run disagrees with the fake (then add tests).

### H-22 Inbox storage and privacy
- **Task / rules:** U48, U49, U54, U55.
- **Done / confirmed:** local SQLite inbox outside the repo, read-only viewers, read-only security check, retention `purge`; the application does not encrypt.
- **Unanswered:** (a) Retention period, who may read the database, and encryption at rest (a disk-encrypted folder, or field-level encryption with an approved library) (U48, U54)? (b) Who may run the web viewer and the HTML export, on which machine and account (U55)? (c) Are Discord private threads, threads the bot cannot see, and Teams reply deletions acceptable gaps (U49)?
- **Responsible:** Owner (Lakshi for c). **Status:** DEFERRED. **Answer:** PENDING.
- **Next action:** record the decisions; set the retention job and the disk statement; if field encryption is chosen, add the approved library as a project dependency with tests.

## Phases 3 to 8: Steps 12 to 59 (not started)

### H-23 Document gaps in later steps
- **Task / rules:** U2 (Step 51 is only a screenshot note), U3 (Steps 40 and 42 are cut-off fragments), U4 (Steps 35 to 39, 43, 56, 57 depend on screenshots: service lists, filter sets, zip icon to warehouse mapping).
- **Done / confirmed:** the document and its 54 screenshots were reviewed; nothing was implemented for these steps.
- **Unanswered:** The missing text for Steps 40, 42 and 51, and the screenshot content that the rules depend on (service lists, filter sets, zip icon to warehouse mapping).
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** add the text to the step documents and rules; plan read-only planners for those steps with mock tests.

### H-24 Service definitions and thresholds
- **Task / rules:** U5, U6, U7, U8, U9.
- **Unanswered:** (a) "Correct service" is not defined (Steps 17, 18, 22, 30); Step 30 lists no services for UK 2nd Day; Step 22 has no condition for Kleinpaket versus Paket (U5). (b) Step 21 "shipping above 20 EUR": which field (U6)? (c) Step 26 "5 parcel": 5 orders or 5 parcels (U7)? (d) Steps 41 and 42 thresholds conflict: all orders above 70 GBP versus parcels between 70 and 100 GBP (U8). (e) Step 29 "check only if the service already exists": what if it is wrong (U9)?
- **Done / confirmed:** nothing implemented (the steps are not started).
- **Responsible:** Lakshi. **Status:** BLOCKED. **Answer:** PENDING.
- **Next action:** encode each answered rule in the planner for its step, with mock tests.

### H-25 Steps 12 to 59: implementation not started
- **Task / rules:** scope confirmed as all 59 steps (U13); U11 (exact order and timing when new orders arrive while the rule runs; shared with H-01).
- **Done / confirmed:** Phases 3 to 8 (Steps 12 to 59: rule run, stock and warehouse, services and product flags, DE and UK labelling, errors, Emptyall, GLS, zip, shipped updates, picklist) have no planner yet. Steps 12, 13 and 14 move orders and run the rule (never auto-approved; irreversible).
- **Unanswered:** the timing in U11, and which phase to start first.
- **Responsible:** Lakshi (timing); Owner (priority). **Status:** HOLD. **Answer:** PENDING.
- **Next action:** after H-01 and H-23/H-24 answers: one read-only planner per phase, label Automate/Assist/Manual in `workflows/step-map.md`, mock tests; no live step without its approval gate.

## Housekeeping

### H-26 Repository housekeeping
- **Task / rules:** none (observed during every push).
- **Done / confirmed:** pushes to the given URL succeed, but GitHub reports that the repository moved to `https://github.com/ledsone-tech/Anusha_Order-Booking-Workflow-Automation.git`; git has no author identity on this machine (commits used the repository's existing author identity, passed on the command line only).
- **Unanswered:** Should `origin` be switched to the new location, and should a git identity be configured for this machine?
- **Responsible:** Owner, IT. **Status:** HOLD. **Answer:** PENDING.
- **Next action:** only if approved: change the remote and/or set the identity; verify with `git ls-remote`; no other change.

### H-27 Debug Chrome housekeeping
- **Task / rules:** SKILL "Remaining tasks" 6.
- **Done / confirmed:** a signed-in debug Chrome (port 9222) and its temporary profile folder (it holds session cookies) were used for the read-only checks; the filter panel was left open after one inspection (Escape did not close it).
- **Unanswered:** Close the debug Chrome and delete its temporary profile folder now, or keep it for further read-only checks? Close the open filter panel (Cancel or a reload)?
- **Responsible:** Owner, IT. **Status:** HOLD. **Answer:** PENDING.
- **Next action:** only when the owner says so: close Chrome, delete the profile folder; a reload needs its own approval with the same pre-checks as before.

---

## Closed: do not reopen
Step 2 eligibility settled (U26); the Move dialog offers Hold and Move to Hold works (U18); the Source chip signature and stale panel selection are handled (U24); "UK + International" filter defined (U28); Step 5 scope = uploaded orders only (U-5.1); Faire scope and countries answered by the document (U-4.2, U-4.6); Faire order number format; the Avasam import is an OM function (U-3.1); full 59-step scope (U13); the SKU field on the list was found (U30); Step 2 flag/country combination (U15, settled by U26); U16 is only the umbrella for U-5.1 to U-5.6 (tracked in H-05 and H-02); the Cancel control is the red X (U36, partly); local Teams/Discord connectors, inbox, intake and the three workflow dry runs are built and tested (they only wait on the items above).
