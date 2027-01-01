# Step 9 (Book from DE flag update): live-approval checklist

Status: **NOT READY FOR LIVE APPROVAL.** Nothing here is deployed, scheduled, committed or pushed. `step09_flag_update.LIVE_WRITES_BUILT = False`: no real executor exists, so the code cannot write to the OM.

## What exists (local, mock-tested)
- `phase2_plan.plan_step9`: advisory planner. Filters = `Warehouses: F2&F3` + `Shipping Methods: International`; six excluded countries keep Book from UK; other known countries are Book from DE candidates; unknown or odd countries go to a person. `enabled: False`.
- `om_reader.apply_step9_view_filters`: view-only filter (two options, in order, chips verified, Clear All verified).
- `step09_flag_update`: dry-run by default; exact-plan approval string; mock-only executor; duplicate protection (ledger with attempted/done); cap of 10; re-read before and read-back after each write; stops at the first surprise.

## Blockers (all open)
| # | Blocker | Needed to clear it |
|---|---|---|
| B1 | **The OM control that sets a Booking Flag is not identified** (CORRECTION 2027-01-01: the document describes the flag change as an existing action on a filtered list, Steps 9 and 14, so it exists; an order detail page was inspected and shows none, so my earlier 'probably on the order detail page' was wrong). **What was found:** The list page shows a flag only as a `list-flags` badge with a remove icon; the toolbar (Shipment, Move, Shiped, Soldlist, Packlist, Instruction/Jobsheet, Delete, Rule Run, Update Inventory, Refresh Selro Orders) has no flag setter. An order detail page was also read read-only: it shows none either. | The owner's screenshot of the flag-change control (as for Cancel), or a read-only look at ONE named list view while a person points at it; then record the control, its confirm step and undo (U33). |
| B2 | No real executor (`LIVE_WRITES_BUILT = False`); real reader of one order (`read_order`) does not exist either. | Build after B1, as a separate change, with its own tests. |
| B3 | The six-country exclusion is unverified on real data: the only real list read (6 orders: Germany 3, France 3) had none. | A real list that contains an excluded-country order (read-only). |
| B4 | Rule confirmation: whether Germany and France orders on Book from UK in the F2&F3 + International list should become Book from DE (U28); what happens to a source flag other than Book from UK. | Lakshi. |
| B5 | Undo is unknown: how to set the flag back, and whether changing it triggers side effects (labels, stock, messages, emails). | Lakshi / read-only inspection (B1). |
| B6 | Reload handling is a one-off scratch script outside the repo, not part of the code. | If it is ever needed again: a fresh named approval, and the script must keep its checks (list page only, no textarea, dialog, order form or filled visible input). |
| B7 | CLAUDE.md section 5 approval gate for the first live write. | The items below, presented to the owner. |

## Approval package for the first live write (one order only)
1. Exact action and URL: which order page, which control, which value.
2. Data: a real order id (never a mock), its current flag and country, taken from a fresh read-only read.
3. Side effects and how to undo them (B5).
4. The passing mock test run (`python -m unittest discover -p "test_*.py"` in `validation/`).
5. The exact plan approval string printed by the dry run (`approval_needed`); it changes if any order or flag in the plan changes.
6. A person present, tab visible at 800px, no filter left applied, ledger file path outside the repo.
7. After the write: read-back shows Book from DE; then STOP and report before any second order.

## Rules that must stay true
- Dry-run default; approval covers one named plan only and does not carry over.
- One order per first live run; cap 10 afterwards; single-threaded with delays.
- No Save Filter, Move, Rule Run, Shipment, Delete or label actions; the click set is closed (14 selectors).
- Stop on any unexpected page, error or login prompt; never retry a write.
- Commit and push only when asked.
