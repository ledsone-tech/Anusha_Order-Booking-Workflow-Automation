# Step 5 — Avasam orders to Hold (design)

Status: mock-only planner built and tested. **Workflow approved by Lakshi (scope: uploaded AVASAM orders only). PENDING real-OM verification; filter behaviour and move control are NOT verified against the real OM.** No live access, no moves. Mock data only (see `CLAUDE.md`).
Label: **Automate** (per `step-map.md`), meaning prepared by Claude and pressed only after the approval gate. A move changes live order status.

## 1. Exact rules from the booking document
Source: `1st Booking.docx`, Phase 1, Step 5 "Avasam orders → Hold".

Original (Tanglish):
> Avasam file OM-la upload aagi In Progress-la nikkum. AVASAM filter panni Hold-ku move pannanum.

My translation (author to confirm):
> After the Avasam file is uploaded into the OM, the orders stay in In Progress. Filter by AVASAM and move them to Hold.

- R1. Uploaded Avasam orders sit in **In Progress** (unlike Faire, which sits in New).
- R2. Select with the **AVASAM** filter, then move to **Hold**.

## 2. Verified UI facts that apply (`data-maps/om-filter-ui.md`, partial lists)
- `AVASAM` is a Source option. Move control, filter logic and blue selections are unverified.

## 3. Unclear rules (do not guess; ask the author)
| ID | Question |
|---|---|
| U-5.1 | **Scope: ANSWERED by Lakshi:** only the uploaded AVASAM orders in In Progress. The planner moves only refs listed in the snapshot's `uploaded_refs` (a person supplies the upload's refs). STILL OPEN: how the OM shows which orders came from this upload (U-5.3). Older AVASAM orders are excluded, never moved. |
| U-5.2 | **Other statuses:** what if an AVASAM order is in New or another status? The planner reports it for review and never moves it. |
| U-5.3 | **Order identity and counts:** the planner assumes a `ref` field and a displayed queue count (same assumption as U-3.5). |
| U-5.4 | **Upload done:** what confirms the upload finished (count, time, message)? Related to U12. |
| U-5.5 | **Overlap with the Step 12/13 rule run:** the rule moves In Progress orders; must Step 5 happen before it? (U11) |
| U-5.6 | **Move control, reversibility, batch limit:** unknown (same as U-2.9, U-4.8). |

## 4. Design
Planner (`workflows/step05_plan.py <local mock json>`) lists what would move. It executes nothing.
| Order situation | Result |
|---|---|
| In this upload, AVASAM, In Progress, single row | Would move |
| AVASAM but not in this upload | Excluded (out of scope) |
| Upload refs not all in the OM yet | **WAIT**: plan withheld (U-5.4) |
| `uploaded_refs` missing | **STOP**: scope unknown, not guessed |
| Other source | Excluded |
| AVASAM already in Hold | Excluded |
| AVASAM in another status | **Review**; never moved |
| AVASAM appears twice | **Ambiguous**; never moved |

Overall: `READY_TO_PLAN`, `NOTHING_TO_MOVE`, `REVIEW`, `WAIT`, or `STOP` (unexpected page, missing or mismatched count).

Live use (not built, needs approval): freeze list, review page, staged move, safety gate before every press, read-back (same as Steps 2 and 4).

## 5. Safety checks
- Stop on an unexpected page, login prompt, unreadable or mismatching count.
- The planner has no move, click, login, upload or accept function (tested).
- No filter saving, rule run, labels or Shipped update.
