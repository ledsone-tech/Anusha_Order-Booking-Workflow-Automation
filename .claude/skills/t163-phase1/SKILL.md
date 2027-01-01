---
name: t163-phase1
description: Finish the remaining T163 Phase 1 (Order Intake & Hold, Steps 1-5 only) work on the live OMS safely. Use when asked to continue Phase 1, run the Step 2/4/5 dry run, prepare or run the one-order pilot, or activate Phase 1. Holds the confirmed rules, what is already done, what remains, and the approval gates. Do not use for Step 6+ or unrelated work.
---

# T163 Phase 1 (Steps 1-5): continue, do not redo

Read `CLAUDE.md` first: it is the safety policy and it wins over this file. This skill records the state as of 2026-12-31 so you can **finish the remaining work without repeating completed analysis**. If something below looks stale, verify it cheaply (one read, one test run) and update this file, rather than re-deriving it.

## The workflow (booking document, Lakshi's Phase 1 "Order intake & Hold")
| Step | What | Label | Status |
|---|---|---|---|
| 1 | Check the auto rule and what stays in New / In Progress | Assist (read-only report) | Planner built; auto rule status unknown (U21: Manage Rules shows "(DISABLED)") |
| 2 | New orders: Country UK/DE/FR/NL + Source WITHOUT REPLACEMENT -> Hold | Automate (gated) | Built and dry-run on the real OM |
| 3 | Person uploads the Avasam CSV and accepts Faire orders; verify OM sync | Manual (+ read-only sync check) | Check built; the uploads and Faire Accept stay Manual |
| 4 | Synced, person-accepted Faire orders in New -> Hold | Automate (gated) | Built, mock-tested; no Faire orders exist yet |
| 5 | The current Avasam upload's orders -> Hold, from the queue they are verified in (New or In Progress) | Automate (gated) | Built, mock-tested; no AVASAM orders exist yet |

## Confirmed rules (do not re-ask)
- **Step 2 eligibility (Lakshi, final): Country in United Kingdom / Germany(Deutschland) / France / Netherlands, AND Source WITHOUT REPLACEMENT. The Booking Flag is NOT required.** A flag that contradicts the country (e.g. Book from FR on a German order) goes to a person. Mode constant: `step02_plan.CONFIRMED_MODE = "country_only_and_source"`.
- **REPLACEMENT orders are never included.** WITHOUT REPLACEMENT is a synthetic OM filter (internal `sources=[9999]`, chip label EMPTY, U24 solved). `integration.step2_inputs` proves it by reading the REPLACEMENT list first and requiring no overlap.
- Only orders that arrive AFTER the activation baseline are touched: id above `max_id` (see `state/activation.json`), not in the baseline order list, not already claimed. Orders handled manually before are out of scope.
- Hold is a destination in the Move dialog but **not the default** (default is `Inprogress`; options Inprogress / Hold / Dispatched). Always set Hold explicitly and read it back before confirming.
- The OM clock is **UTC**; this PC is UTC+5:30. `phase1_run.om_activation` converts the activation time for the planners. Never compare the two clocks directly.
- Steps 3 uploads, **logins, and Faire Accept are person-only / Manual** (no Faire access exists; accepting commits the business). Do not build or run anything against Faire without authorized access and a specific approval per accept.
- Scope is Steps 1-5 only. Step 6+ is out of scope.

## Completed (reuse; do not rebuild or re-audit)
Code lives in `workflows/`, tests in `validation/` (616 passing, verified 2027-01-01: `python -m unittest discover -s validation -p "test_*.py"`).
- Planners: `step01_check.py`, `step02_plan.py`, `step03_sync_check.py`, `step04_plan.py`, `step05_plan.py` (dry-run, mock-tested, arrival guard, stale-list/count/duplicate checks, planner `reread_check`).
- Read-only stack: `om_reader.py` (reader + strict chip/panel checks, U24 signature, stale-selection stop), `om_transport.py` (closed click set), `om_driver.py` (CDP over loopback; `OMMoveDriver` for Move; extra whitelist DOM.focus, Accessibility.getPartialAXTree, ArrowDown), `integration.py` (sync report, `plan_inputs`, `step2_inputs`, `stamp_source`, `confirm_moves`).
- Safety/execution: `hold_move.py` (guarded executor: verified id/source/queue, exact chips `STEP_CHIPS` {2:[""],4:["FAIRE"],5:["AVASAM"]}, Hold set + read back, press once, read-back, no retry), `phase1_run.py` (`run_step`: plan -> filtered view -> fresh re-read -> dry run -> claim-before-press -> press -> clear filter -> confirm), `phase1_live.py` (real-OM CLI, dry run by default), `phase1_auto.py` (automatic execution, **disabled**: needs `state/auto.json` written by a person), `activation_store.py`, `baseline_capture.py`.
- Baseline: `state/activation.json` (git-ignored) created 2026-12-31 10:28:49 local from two validated passes: baseline orders and max_id kept only in `state/`, 0 handled, 0 claims. **Never overwrite or recreate it.**
- Verified on the real OM (read-only): filter panel/chips, Move dialog structure and ArrowDown -> Hold (U25), U24 root cause, the real-OM dry run through `phase1_live.py` (Step 2 returned `VERIFIED_DRY_RUN` for one new order, nothing moved).

## Remaining tasks (do only these)
1. **Step 2 pilot of ONE order** (a candidate is found by the fresh dry run; never reuse an id from an earlier session). Re-run the dry run first; the OM changes constantly and the candidate may have moved. Needs the user's exact text `approved:<order id>`. See "Pilot procedure".
2. **After the pilot passes**: verify the result (order in Hold, gone from New, claim confirmed), then ask for a separate **final approval** before any full activation or enabling `state/auto.json`.
3. **Steps 4 and 5 live**: blocked on manual inputs (a person accepts Faire orders and uploads the Avasam CSV, then gives order numbers, one per line, for `--numbers-file`). Then dry run, then one-order pilot each, with their own approvals.
4. **Faire Accept automation**: blocked (no authorized access, interface unknown). Keep Manual unless the user supplies access and names the interface.
5. **Open rule questions** (see `documentation/unclear-rules.md`): U21 (is the auto rule active?), Avasam CSV column layout, Faire order-number format, whether a Hold order can be moved back (U-2.10), batch limit (U-2.12).
6. Housekeeping when done: report the uncommitted files (about 32), close the debug Chrome and delete its temporary profile folder (it holds session cookies) **only if the user says so**. Commits and pushes only on request.

## Running the real OM (read-only first)
- A person launches an isolated Chrome with `--remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 --user-data-dir=<new temp dir> --disable-features=CalculateNativeWinOcclusion --disable-backgrounding-occluded-windows --disable-renderer-backgrounding`, signs in, and leaves ONE OM tab on the New list with no filters and nothing selected. Never touch the user's normal Chrome or credentials; passwords are typed by the person only.
- **Keep that window visible.** A minimized/hidden window never renders the Filter panel (symptoms: "filter panel is not open", "element is outside the page"). Restore it before a run. If a run aborts it can leave a stale filter selection or an extra order tab: close the extra tab, reload the page, retry. The reader refuses to start on a stale selection by design.
- Dry run: `cd workflows` then `OM_BASE_URL=<origin> OM_READER_LIVE=1 python phase1_live.py 2` (Steps 4/5 add `--numbers-file F`). Nothing is pressed in a dry run. `OM_BASE_URL` is never stored in code.
- Live (only after approval): add `OM_MOVE_LIVE=1` and `--live --approval approved:<ID>`. More than one order per run is refused unless the separate full-activation token is supplied (`phase1_run.FULL_ACTIVATION_TOKEN`).
- The Claude-in-Chrome extension tab (a different, already logged-in window) can do read-only page reads, but the Python driver cannot attach to it.

## Safety and approval rules (non-negotiable)
- **No live write without the user's explicit approval of that exact action** (order id, queue, destination). Approval covers one named action and never carries over. A standing or conditional approval ("activate after the pilot passes") is not approval to execute; list the exact production changes and ask again.
- Hard prohibitions from `CLAUDE.md` stay: no unapproved browser/live access, no deploy/schedule, no push, no external uploads, no credentials in files/logs/commits, edit only inside this project.
- Pilot procedure: (1) fresh read-only dry run, (2) present exact order id, source proof, country/flag, Created At, current queue, expected side effects, undo (none verified: a person would move it back by hand), (3) wait for `approved:<ID>`, (4) run once with the cap of 1, (5) read back, report real output, never claim live verification you did not do, (6) on any mismatch stop; a claim without a proven move stays claimed for a person, never retried.
- Stop on any unexpected page, login prompt, stale filter, count drift, or failed check. No workarounds, no loosening guards. Guards that must not be weakened: strict chip check (WITHOUT REPLACEMENT is accepted only with its exact empty-label signature), stale-selection stop, closed click set + forbidden-word check on button titles, claim-before-press, no retry, Hold read-back.
- Mock data only for development and tests (`MOCK-` ids, `example.test`). Real data (screenshots, exports) stays out of the repo; the `state/` folder is git-ignored. Keep customer data out of files, logs and reports (ids and counts only).
- Report format: COMPLETED / BLOCKED / LIVE STATUS with evidence, plus the single action needed from the user. Be concise; do not re-explain completed work.

## Known real-OM behaviours (already handled in code; do not rediscover)
Queue-tab tooltips are prose (contain "Move", "label"): exempt from the title guard. A queue over 50 orders shows the pager twice. After a filter the tab badges lag several seconds. An order tab opens on a blank skeleton. Filters persist across tab switches and after a failed run; Clear All leaves the panel selection set (hence the stale-selection stop). Empty queues have no pager. Row identity is the internal id in `/order/<7 digits>`; the planners use it, not the order number.

## Update 2026-12-31 (Step 3)
Step 3's real-OM sync check now exists: `python phase1_live.py 3 --faire-file F --avasam-file F` (or `--avasam-csv F --avasam-column NAME`). Read-only; refuses live flags. It prints SYNCED/NOT_YET/WRONG_STATUS counts and the Step 4/5 ready lists. Not yet run on the real OM (needs the person's lists). Faire Accept and the Avasam upload remain Manual and blocked on access/inputs. The long-queue doubled pager is handled by `om_transport.find_unique`.

## Update 2026-12-31 (AVASAM import)
The AVASAM import is done in the OM: order list action menu "Upload CSV" -> "Import file" dialog (Booking Flag required for Avasam; file chooser accepts .csv only; POST /upload/csv-file). Still Manual. Open: which flag, Excel->CSV, which column is the order number (U-3.8, U-3.9, U-3.5). Faire order number in the OM = Faire's displayed number without `#` (verified once).

## Update 2027-01-01 (reader stops were environmental, not a reader defect)
The stops "asked for page N, the pager shows page M", "the tab shown is 'New', expected ...", "element is outside the page" and "filter panel is not open" came from the debug tab being HIDDEN (document.visibilityState = hidden: minimized, or another tab active in that window) so tab clicks were swallowed, and from stale state left by an aborted run. With the OM tab active and visible at about 800 px wide (NOT maximized: a 1680 px layout hides the filter panel), after a view-only reload of the OM home page, every queue, page change and Step 2/3/cancel run passed. Before each run: activate the OM tab, bring it to front, reload the home page, check visible. No reader code change was needed.

## Update 2027-01-01 (T163 Phase 2, Step 9 state; Phase 1 itself is unchanged and still pending)
Phase 2 (Steps 6-11) lives in `workflows/phase2_plan.py`, `phase2_reader.py`, `step09_flag_update.py` and `workflows/step-06-11-sku-country.md`; the Step 9 go-live list is `workflows/step-09-live-approval-checklist.md`. Everything is advisory or mock-only: `step09_flag_update.LIVE_WRITES_BUILT = False`, no flag is ever changed. Step 9 = filter Warehouses F2&F3 + Shipping Methods International (view only: `OMReader.apply_step9_view_filters`, chips `F2&F3` + `international`), six countries (US, Canada, Ireland, Sweden, Switzerland, Malta) keep Book from UK. The click set is 14 selectors (two added for those options). Read-only finding: no Booking Flag change control is visible on the list page or an order page (flags are plain badges there; list badges only have a remove icon), so the setter is unknown (U33); 3 of the 6 real matching orders also carry the info flag "DE out of stock -> UK" (U34). Do not guess the control; ask for a named approval to inspect further.

## Update 2027-01-01 (Step 10 local check)
`phase2_plan.check_step10` (Assist, report-only): German International = `Booking Flags: Book from DE` + `Shipping Methods: International` (INFERRED, U35, `filters_verified: False`), queue In Progress. Orders to UK/US/Canada/Ireland/Sweden/Switzerland/Malta are violations marked MANUAL REVIEW; unknown/conflicting country, a flag other than Book from DE, or duplicates are uncertain and also manual; nothing is changed (U29 has no corrective action). `plan_step9` and `check_step10` now really require In Progress (a self-comparison bug was fixed). Reading the real Step 10 list needs a named approval plus a click-set change (Book from DE is not an allowed option). Tests: 616 passing (38 in test_phase2_plan.py, 20 in test_step11_plan.py, 39 in test_step11_intake.py).
Step 10 live inspection 2027-01-01: "German International" has three candidate meanings in the OM panel (Book from DE + International; German warehouse + International; saved filters DE_S_Intl / DE_K_Intl) and stays unverified (U35); do not pick one without Lakshi. If Escape fails to close the Filter panel, do not work around it: ask a person to press Cancel or approve a reload.

## Update 2027-01-01 (Step 11 local planning)
`workflows/step11_plan.py` (Manual; Assist for the stock check): plans from PERSON-SUPPLIED message records (`message_id`, `source` Teams|Discord, `group` msg/post/packlist_label_issue/germany_not_sending, `kind`, `order_ref`); returns only the documented steps (packlist: Hold the order -> change the warehouse -> OK) plus the open rules U36-U41, with `executed: False`. It never reads Teams/Discord, never echoes message text, never touches the OM, and sends/changes nothing. Cancel is marked irreversible. Germany not sending yields CANDIDATE_BOOK_FROM_UK only with verified stock values (U40). Do not build Teams/Discord access or any cancel, address, warehouse or booking action without Lakshi's answers and separate approval.

## Update 2027-01-01 (Step 11 intake from Teams AND Discord)
`workflows/step11_intake.py`: messages arrive from BOTH Teams and Discord. Mock feeds (`MockFeed`) feed `run_intake`, which classifies (fixed keyword patterns: cancel, address, alternative, warehouse, German stock), extracts order references (strong: Amazon number / `order <ref>` / `/order/<id>`; weak: bare 7 digits) and queues every message in a `ReviewQueue` for a person. Nothing is executed (`executed: False`, `review: PENDING`); duplicates across platforms merge into one entry; missing, weak or several references, ambiguous kinds, channel conflicts and unmapped channels are UNCERTAIN but still queued. Message text is never stored, echoed or followed. Feeds are read-only (`fetch()` only; `check_feed` rejects send/reply/react/edit/delete/ack/mark_read); `LiveTeamsFeed`/`LiveDiscordFeed` refuse to start (`LIVE_FEEDS_BUILT = False`). Open: U41-U44 (channel names, real wording, who approves read-only access, data retention). Do not build live Teams/Discord access or any reply/cancel/address/warehouse action without separate approval.
