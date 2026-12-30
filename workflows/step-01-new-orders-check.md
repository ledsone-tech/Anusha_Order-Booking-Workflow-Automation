# Step 1 — New Orders check (design)

Status: mock-only checker built and tested (`workflows/step01_check.py`). Read-only. L1 looked at the live New page (tab names and filter labels only); Step 1 fields and counts are NOT verified against real data. Mock data only (see `CLAUDE.md`).
Label: **Assist** (read-only report; a person decides what happens next).

## 1. Exact rules from the booking document
Source: `1st Booking.docx`, Phase 1 "Order intake & Hold", Step 1, headed "Auto rule check".

Original (Tanglish):
> Order Management Ia inprograess la antha andu book panna vendija orders autova rule run aaki nikkum Sila orders enha OM la inprogress ka varama new la nikkum.

My translation (to be confirmed by the author, see U-1.7):
> In Order Management, the orders that need to be booked that day have the rule run automatically and sit in In Progress. Some orders do not go to In Progress and stay in New.

The document states only these facts:
- R1. Orders due to be booked that day get the rule run automatically and end up in **In Progress**.
- R2. Some orders do **not** reach In Progress and remain in **New**.

The document says nothing else for Step 1. In particular it gives no action, filter, count, time or screenshot for this step.

Context from nearby steps (not Step 1 rules):
- Step 2 moves orders in New that match DE, FR, NL, UK + Without Replacement to Hold.
- Step 12 says New orders can still arrive before the rule run.
- The workflow overview diagram labels Steps 1-5 "Orders in, move to Hold".

## 2. Proposed design (read-only)
Purpose: show which orders are sitting in New instead of In Progress, so Step 2 starts from a known list.

1. Read the New queue and the In Progress queue. Change nothing.
2. Produce a report: count in New, and for each New order its ID, country, source and Without Replacement flag, as far as those fields are visible.
3. Tag each New order as "matches Step 2 filter" (DE, FR, NL, UK + Without Replacement) or "outside Step 2 filter". The tag is informational. Step 1 moves nothing.
4. Take a second snapshot before finishing and report any order that appeared or disappeared (R2 and Step 12 timing).
5. Stop and report if a page is unexpected, a login prompt appears, or counts are unreadable.

Safety: no Hold, move, rule run, label or filter-save action exists in this step. A dry run passes only with zero changed orders.

## 3. Unknowns (do not guess; ask the author)
| ID | Unknown |
|---|---|
| U-1.1 | When is Step 1 done (time of day), and is it before or after the automatic rule run? |
| U-1.2 | What makes an order "needs to be booked that day"? No cut-off, date field or marketplace rule is given. |
| U-1.3 | What is the automatic rule, when does it run, and how can we tell it has run? |
| U-1.4 | Why do some orders stay in New? Are there known, expected reasons? |
| U-1.5 | What should be done with orders left in New? The document is silent. Is that exactly Step 2, or something more? |
| U-1.6 | Heading is "Auto rule check" but the task is described as a New Orders check. Which is the real purpose? |
| U-1.7 | Translation: "antha andu" is unclear (possibly "that day"). Confirm the sentence. |
| U-1.8 | Where in the OMS is the New queue (page, saved filter names)? No screenshot is given for Step 1. |
| U-1.9 | What is a normal count in New, and what count should raise an alert? |
| U-1.10 | Which fields are visible in the New list (country, source, Without Replacement flag)? Needed for the report columns. |

## 4. Mock test cases
Mock data only: `MOCK-` order IDs, no real customers. The mock schema below is an assumption for testing and is not the OMS's real schema.

| # | Case | Mock input | Expected result |
|---|---|---|---|
| T1 | Empty New | New: none. In Progress: 3 orders | Report "0 in New"; no action |
| T2 | All processed | New: none. In Progress: MOCK-001..005 | "0 in New" |
| T3 | Stuck in step-2 scope | New: MOCK-101 (DE), MOCK-102 (FR), MOCK-103 (NL), MOCK-104 (UK), all Without Replacement | 4 listed, each tagged "matches Step 2 filter" |
| T4 | Stuck, outside filter | New: MOCK-105 (IT, Without Replacement), MOCK-106 (UK, with replacement) | Both listed, tagged "outside Step 2 filter"; handling recorded as unknown U-1.5 |
| T5 | Faire order after sync | New: MOCK-107 (source Faire) | Listed with source Faire; no special action (Step 4 handles it) |
| T6 | Avasam in In Progress | In Progress: MOCK-108 (source Avasam) | Not in the New report (Step 5 handles it) |
| T7 | Order arrives mid-check | Snapshot 1: 2 in New; snapshot 2: 3 in New | Report both counts and the new order ID |
| T8 | Order leaves New mid-check | Snapshot 1: 3; snapshot 2: 2 | Report the order that left |
| T9 | Duplicate ID | MOCK-109 appears twice in New | Listed once, flagged as duplicate |
| T10 | Unexpected page | Login prompt in place of the queue | Stop; report; no retry |
| T11 | Unreadable count | Count field missing | Stop; report "cannot verify" instead of guessing |
| T12 | Zero-change check | Any case above | Test fails if any order's status or any filter changed |

## 5. Before building
- Resolve U-1.1 to U-1.5 and U-1.8 with the author.
- Confirm the Step 1 label (Assist) once U-1.5 is answered.
