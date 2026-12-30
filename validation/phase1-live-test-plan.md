# Phase 1 live verification and integration plan (Steps 1–5)

Status: **L1 done 2026-12-30** (read-only look at the New page, plus one non-saving Source filter, restored). **L2 is partly done** (see below). L3-L6 are NOT run and NOT approved. Each live step below needs its own explicit "approved" (CLAUDE.md §5). "Deployed / validated / signed off" is **not** reached; Step 6 stays blocked.

## 0. Principle: reuse existing OM functionality
Use the OM's own filters, saved views and move control, operated by a person (or by an approved script pressing the same controls). No new OM code, no API or database writes, no changes to OM filters or rules.

## 1. Gates before any live step
| # | Gate | State |
|---|---|---|
| G1 | Lakshi confirmation (`documentation/phase1-lakshi-confirmation.md`) | Workflow approved (section D). Per-question answers still open |
| G2 | Passing mock tests, Steps 1–5 | PASS (76 tests, mock only) |
| G3 | Site owner / shared-system policy allows automation (CLAUDE.md §4.7) | Unconfirmed |
| G4 | Person-only login, no credentials handled by Claude | Rule in force |
| G5 | Explicit approval per live step | None given |

## 2. Proposed live steps (in order; each separately approved)
| Live step | Action | Kind | Data | Side effect / undo |
|---|---|---|---|---|
| L1 | Person logs in; read-only look at the New queue page (Step 1 fields, counts, filter names). **DONE**: filter panel read, one Source filter applied and cleared | Read-only | Real; redact before saving | None |
| L2 | Read-only: record Source/Country/Booking Flag filter behaviour, move-control name, status values (answers U-2.9, U-5.3, U-5.6). **PARTLY DONE**: option lists and the Source filter alone verified; AND/OR across filters and the Move menu (Hold) still to do | Read-only | Real; redact | None. `data-maps/om-filter-ui.md` updated |
| L3 | Compare a real snapshot (typed by a person or exported and redacted) against the Step 1, 4 and 5 planners: dry-run output only | Local dry-run | Redacted | None |
| L4 | **Data-changing:** Step 5 move of ONE chosen AVASAM order to Hold, then read-back | Changes real order | One real order | Undo only if Hold to In Progress is possible (U-5.6, U-2.10): confirm first |
| L5 | Same for ONE Faire order (Step 4) after sync is confirmed | Changes real order | One real order | As L4 |
| L6 | Small batch, then full filter, only after L4/L5 read back correctly | Changes real orders | Real | As L4 |
Step 2 follows the same ladder (one order, small batch, rest). Steps 3 (uploads, Faire accept) stay **Manual**. Safety gate before each press: read, compare, screenshot, approve, press once, confirm. No retry on error; stop on any unexpected page or login prompt.

## 3. Pass criteria per live step
- L1-L3: no page changed; findings recorded; planner output matches what a person sees.
- L4-L6: exactly the approved orders changed; counts before/after match; no duplicates; read-back shown.

## 4. Sign-off checklist (Phase 1 complete only when all are ticked)
- [x] Lakshi approved the Step 1-5 workflow (section D)
- [ ] Lakshi answered the open questions (U-1.x to U-5.x)
- [ ] Real OM behaviour verified (L1-L3) and `data-maps/` updated
- [ ] Live trials passed (L4-L6) with evidence kept out of the repo
- [ ] Open questions U1/U11/U12/U15/U-5.x settled or consciously accepted
- [ ] Person sign-off recorded in `handover/phase1-signoff.md`
- [ ] Only then: Step 6 may begin
