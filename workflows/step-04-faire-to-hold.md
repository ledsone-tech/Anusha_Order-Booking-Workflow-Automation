# Step 4 — Faire orders to Hold (design)

Status: mock-only planner built and tested. **Workflow approved by Lakshi. PENDING real-OM verification; sync timing, order identity and the move control are NOT verified against the real OM.** No live access, no moves. Mock data only (see `CLAUDE.md`).
Label: **Automate** (per `step-map.md`), meaning prepared by Claude and pressed only after the approval gate. A move changes live order status.

## 1. Exact rules from the booking document
Source: `1st Booking.docx`, Phase 1, Step 4 "Faire orders → Hold".

Original (Tanglish):
> Faire-la accept panna order OM-la New-la nikkum. Sync aana piragu athaiyum Hold-ku move pannanum.

My translation (author to confirm):
> Orders accepted in Faire stay in New in the OM. After they have synced, move them to Hold too.

The document states only:
- R1. Faire orders accepted in Faire appear in **New** in the OM (after Step 3's sync).
- R2. **After the sync**, move them to **Hold**.

Not stated: how to select them in the OM, whether Step 2's filter applies, how to confirm the sync is complete. No country limit is stated, so none applies.

## 2. Verified UI facts that apply (`data-maps/om-filter-ui.md`, partial lists)
- `FAIRE` is a Source option, so Source = FAIRE is the only verified way to select Faire orders. Channels (store accounts) are not named.
- Filter logic (AND/OR) and blue selections are unverified.

## 3. Unclear rules (do not guess; ask the author)
| ID | Question |
|---|---|
| U-4.1 | **Selection:** Source filter FAIRE, a Channel (store account), or another filter? Only the Source option is verified. |
| U-4.2 | **Scope: ANSWERED by the document** ("Faire-la accept panna order ... athaiyum Hold-ku move"): only the order accepted in Faire, after sync. The planner's only scope is `expected_list_only`. `all_faire_in_new` is NOT in the document and is **refused (fail closed)**: `plan()` returns STOP and no plan. |
| U-4.3 | **Overlap with Step 2:** Step 2 selects WITHOUT REPLACEMENT orders. Is "FAIRE" a separate Source value, so the two never overlap? Can one order have both? |
| U-4.4 | **Order identity:** what reference links a Faire order to its OM row? The planner assumes a `ref` field (same assumption as Step 3, U-3.5). |
| U-4.5 | **"After sync":** what proves the sync is complete (a count, a time, a message)? The planner withholds the plan until every accepted order has appeared, which is a design choice, not a stated rule. |
| U-4.6 | **Countries: ANSWERED by the document**: it states no country limit for Faire orders. |
| U-4.7 | **Move control:** its name and location in the OM is unknown (same as U-2.9). |
| U-4.8 | **Reversibility and batch limits:** can a Hold order go back to New? Any maximum per move? |
| U-4.9 | **Timing:** when relative to Steps 1, 2 and 12? |

## 4. Design
Inputs: a snapshot of the New queue (Step 1 style) and the person's list of accepted Faire orders (Step 3). The list is required; without it the planner stops.
`scope` is a required argument with no default. The only accepted value is `expected_list_only`. The command-line tool also refuses `all_faire_in_new` (exit code 2).

Planner (`workflows/step04_plan.py`) lists what would move. It executes nothing.
| Order situation | Result |
|---|---|
| FAIRE, status New, single row | Would move |
| Source is not FAIRE (Amazon, Avasam, Without Replacement...) | Excluded |
| FAIRE but not in New (Hold, In Progress, Shipped...) | Excluded; an accepted order found elsewhere is reported as **accepted but not in New** (review) |
| FAIRE appears twice in the OM | **Ambiguous**: never moved; a person decides |
| FAIRE in New but not on the accepted list | Excluded; reported as extra (review) |
| Accepted order absent from the OM | **Not yet synced**; the plan is held back until every accepted order has appeared (WAIT) |

Overall: `READY_TO_PLAN`, `WAIT`, `REVIEW`, `NOTHING_TO_MOVE`, or `STOP` (unexpected page, missing or mismatched count, unsupported source, missing accepted list).

Live use (not built, needs approval): freeze the list, review page, staged move (one order, small batch, rest), safety gate before every press, read-back, same as Step 2.

## 5. Safety checks
- Stop on an unexpected page, login prompt, unreadable or mismatching count.
- Never move an order that is not FAIRE, not in New, or duplicated.
- Never press anything from the planner: it has no move, click, login, upload or accept function (tested).
- Never save or edit a filter; never run the rule; no labels; no Shipped update.
- Live URLs are refused as input. Dry run is the only mode.

## 6. Mock tests (`validation/test_step04.py`, `validation/mock/step04_mock_oms.json`)
Mock schema (`ref`, `source`, `status`, `country`) is an assumption.

| # | Case | Expected |
|---|---|---|
| B1 | Mixed sources in New | Only FAIRE planned; Amazon, Avasam, Without Replacement excluded |
| B2 | Extra Faire order not on the accepted list | Excluded, REVIEW |
| B3 | Accepted order not yet in the OM | WAIT, nothing planned, synced ones held back |
| B4 | Duplicate FAIRE rows | Ambiguous, never moved; other orders still planned; REVIEW |
| B5 | Accepted order already in Hold | Excluded; accepted-list scope REVIEW (not "still syncing") |
| B6 | Accepted order in In Progress | Same as B5 |
| B7 | Empty New | NOTHING_TO_MOVE |
| B8–B10 | Count mismatch, login page, count missing | STOP |
| B11 | Accepted list contains an AVASAM order | STOP |
| B12 | Duplicate in the accepted list | Counted once; flagged |
| B13 | One accepted order in Hold, one absent, one in New | REVIEW; nothing planned; the New one held back |
| Scope | `all_faire_in_new` refused: STOP, no plan, CLI exit 2, even with an accepted list or a bad snapshot (`validation/test_step0x_audit_regressions.py`) | Pass |
| Safety | No default scope, expected list required, URL refused, inputs and data file unchanged, 0 moves, no write, network, browser or action code | Pass |

## 7. Before any live use
- Answer U-4.1, U-4.3 to U-4.5 and U-4.7 to U-4.9 (U-4.2 and U-4.6 are answered by the document).
- **Real-OM verification (needs your explicit approval):** read-only check that Source = FAIRE exists and selects Faire orders in the New queue, that the page shows a count and a per-order reference, and where the move control is. Nothing is clicked or changed.
- Then an approved staged move: one order first.
