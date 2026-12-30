# Step 2 — New orders to Hold (design)

Status: mock-only planner built and tested (`workflows/step02_plan.py`). Workflow approved by Lakshi. L1 confirmed the Country, Booking Flag and WITHOUT REPLACEMENT options exist (`data-maps/om-filter-ui.md`); filter combination (AND/OR) and the Hold control are NOT verified. No move executed, no live changes. Mock data only (see `CLAUDE.md`).
Label: **Automate** (per `step-map.md`), meaning Claude prepares the move and presses only after the approval gate. A move changes live order status, so it is never auto-approved.

## 1. Exact rules from the booking document
Source: `1st Booking.docx`, Phase 1, Step 2 "New orders → Hold".

Original (Tanglish):
> New-la ulla orders-a DE, FR, NL, UK + Without Replacement filter panni Hold-ku move pannanum.

My translation (author to confirm):
> Filter the orders in New by DE, FR, NL, UK + Without Replacement, and move them to Hold.

The document states only:
- R1. Start from orders in **New**.
- R2. Filter by **DE, FR, NL, UK** and **Without Replacement**.
- R3. Move the filtered orders to **Hold**.

Recorded instruction (Lakshi, as reported by the user; not in the booking document):
- R4. The selection uses **both** Booking Flags and Countries for DE/FR/NL/UK, plus Source WITHOUT REPLACEMENT, and the matching New orders move to Hold.
  - Booking Flags: Book from DE, Book from FR, Book from NL, Book from UK.
  - Countries: Deutschland, France métropolitaine, Netherlands, UK.
  - Source: WITHOUT REPLACEMENT.
  - **How the three combine (AND/OR) is not stated and stays unverified.**

The booking document itself still says only "DE, FR, NL, UK + Without Replacement".

Related text (not Step 2 rules, but affects it):
- Step 4: Faire orders accepted in Faire stay in New after sync, then move to Hold.
- Step 5: Avasam orders sit In Progress after upload, then move to Hold with an AVASAM filter.
- Step 12: New orders can still arrive before the rule run. It repeats the move for "FR, NL, UK, DE + Without Replacement".
- Step 1 (`step-01-new-orders-check.md`) lists what is in New first.

## 2. Verified UI facts that apply (`data-maps/om-filter-ui.md`, partial lists)
- Sources include `WITHOUT REPLACEMENT` (also REPLACEMENT, RESEND, AMAZON, EBAY, AVASAM, FAIRE, SHOPIFY).
- Countries include Deutschland, France métropolitaine, Netherlands, UK (also Belgium, US, Canada, Puerto Rico).
- Booking Flags are Book from CA, DE, FR, NL, UK, US.
- **Filter logic (AND/OR) and blue selections are unverified.**

## 3. Unclear conditions (do not guess; ask the author)
| ID | Question |
|---|---|
| U-2.1 | **"DE, FR, NL, UK": Country or Booking Flag?** *Partly answered:* Lakshi's instruction (R4) says both Booking Flags and Countries are involved. Still unverified: how they combine (see U-2.13). The two fields can select different orders. |
| U-2.2 | **OR inside the list?** Is it DE or FR or NL or UK (any of them)? Assumed but not stated. |
| U-2.3 | **What does "+" mean?** AND with Without Replacement? Not stated, and OM filter logic is unverified. |
| U-2.4 | **Is "Without Replacement" the Source filter?** The UI shows it under Sources. Confirm there is no other place it is set. |
| U-2.5 | **Other sources in the same countries** (AMAZON, EBAY, SHOPIFY, REPLACEMENT, RESEND): are they left in New on purpose? The document says nothing about them. |
| U-2.6 | **Other countries** (Belgium, US, Canada, Puerto Rico, others) with Without Replacement: left in New, or handled elsewhere? |
| U-2.7 | **Faire and Avasam in New or In Progress:** can a Faire order also match this filter? Do Steps 2 and 4/5 overlap? |
| U-2.8 | **Selection method:** select-all on one page or all pages? Page size? Not stated. |
| U-2.9 | **The move control:** its name and location in the OM is unknown (no screenshot yet). |
| U-2.10 | **Reversibility:** can an order be moved from Hold back to New, and by whom? Not stated. |
| U-2.11 | **Timing:** when relative to Step 1 and the rule run? Step 12 repeats the move. Same procedure or different? |
| U-2.12 | **Batch limit:** any maximum number of orders per move? |
| U-2.13 | **Are both groups required, and how do Booking Flag and Country combine?** Flag only, Country only, Flag AND Country, or Flag OR Country (the four tested candidate modes)? Or two separate filter panels applied together? What does the OM select when they disagree (e.g. Book from DE with Country UK)? Not stated. **Unverified.** |

All AND/OR logic in this document (U-2.2, U-2.3, U-2.13) and the meaning of blue selections in the OM are **unverified**. Until U-2.1 to U-2.3 and U-2.13 are settled, the build must treat the filter as a parameter that a person confirms, never a hard-coded rule.

## 4. Proposed design
Inputs: the Step 1 report (frozen list of New orders), and a person-confirmed filter definition (answers to U-2.1 to U-2.3 and U-2.13).

**Combine mode (required parameter, no default).** The planner `workflows/step02_plan.py` takes the mode as an argument that a person chooses. All four candidates are **unverified** and are for mock testing only. Whether both groups (Booking Flag and Country) are required, and how they combine, is not known. WITHOUT REPLACEMENT is required in every mode, as Lakshi's instruction states.
- `flag_only_and_source`: Booking Flag AND WITHOUT REPLACEMENT (Country not used).
- `country_only_and_source`: Country AND WITHOUT REPLACEMENT (Booking Flag not used).
- `flag_and_country_and_source`: Booking Flag AND Country AND WITHOUT REPLACEMENT (both required).
- `flag_or_country_and_source`: (Booking Flag OR Country) AND WITHOUT REPLACEMENT (either one).

**Conflict handling (unverified safety choice, not an OM rule):** in every mode, an order whose flag and country point to different markets (e.g. Book from DE with Country UK) is **ambiguous**. It goes to a person and is never moved by default. Whether the real OM would select such an order is unknown. The planner only lists what would move and executes nothing.

1. **Freeze the list.** Take the New orders that match the confirmed filter. Record IDs, count and a timestamp. Later arrivals are reported, not moved (Step 12 handles them).
2. **Per-order check** against the confirmed rule using each order's own fields, not just the page filter. An order that does not match, or whose status is no longer New, is excluded and reported.
3. **Review page.** Show the frozen list, the exclusions, any ambiguous orders (U-2.1) and the planned count. A person approves, per `CLAUDE.md` section 5.
4. **Staged move** (after approval only): one order first, read back; then a small batch; then the rest.
5. **Safety gate before each press:** read, compare to the frozen list, screenshot, approve, press once, confirm.
6. **Read-back:** every moved order is now in Hold, the New count dropped by the same number, and no unlisted order moved. Any mismatch is a STOP.
7. **Run record:** IDs, times, counts, results. No customer details.

## 5. Safety checks (stop conditions)
- Page is not the expected queue, a login prompt appears, or counts are unreadable.
- Selected count differs from the frozen list count, or the select-all reaches orders outside the list.
- Any order in the selection is not in the frozen list, not in New, or not matching the confirmed rule.
- The move control is unlabelled, ambiguous, or would also change status for other orders.
- Read-back after the first order does not match.
- Never save or edit a filter. Never run the rule (Step 13), print labels, or update Shipped.
- Dry run is the default and does everything except the final press.
- No bulk move before U-2.1 to U-2.3 and U-2.13 are answered and a one-order test is approved.

## 6. Mock test cases
Mock data only (`MOCK-` IDs). Automated tests: `validation/test_step02.py` (14 tests) with `validation/mock/step02_mock_oms.json`.
Targets: Booking Flags Book from DE/FR/NL/UK; Countries Deutschland, France métropolitaine, Netherlands, UK; Source WITHOUT REPLACEMENT.
M1–M10 and M12–M23 use orders where flag and country agree, so they behave the same in all four candidate modes. Anything where the modes can differ is in the matrix (6a). Whether both groups are required, AND/OR logic, and conflict handling are all **unverified**.

| # | Case | Expected (candidate rule) |
|---|---|---|
| M1 | Deutschland, WITHOUT REPLACEMENT, New | In move list |
| M2 | France métropolitaine, WITHOUT REPLACEMENT, New | In move list |
| M3 | Netherlands, WITHOUT REPLACEMENT, New | In move list |
| M4 | UK, WITHOUT REPLACEMENT, New | In move list |
| M5 | UK, AMAZON, New | Excluded; reported (U-2.5) |
| M6 | UK, REPLACEMENT, New | Excluded |
| M7 | UK, RESEND, New | Excluded |
| M8 | Belgium, WITHOUT REPLACEMENT, New | Excluded; reported (U-2.6) |
| M9 | US, WITHOUT REPLACEMENT, New | Excluded |
| M10 | Faire order in New | Excluded from Step 2; Step 4 (U-2.7) |
| M11 | Flag and country point to different markets | See matrix 6a, MOCK-F8: ambiguous in all four modes; never moved (conflict handling unverified) |
| M12 | Already in Hold | Excluded; not moved twice |
| M13 | Arrives in New after the list is frozen | Not moved; reported |
| M14 | Status changed to In Progress before the press | Skipped; reported |
| M15 | Duplicate ID in the list | Listed once; flagged |
| M16 | Empty list | No action; "nothing to move" |
| M17 | Selection count != frozen count | STOP; no move |
| M18 | Select-all includes an unlisted order | STOP; no move |
| M19 | Read-back: one order did not reach Hold | STOP; no further moves; report |
| M20 | Read-back: an unlisted order moved | STOP; report as incident |
| M21 | Dry run | Zero moves; all checks and the review page produced |
| M22 | Unexpected page or login prompt | STOP; no retry |
| M23 | Live URL passed as input | Refused |

### 6a. Flag × Country matrix (all Source = WITHOUT REPLACEMENT, status New)
Expected results are **unverified candidates**. They test the planner, not the real OM. Tested in `test_matrix_every_mode`.

| Order | Booking Flag | Country | Flag only | Country only | Flag AND Country | Flag OR Country |
|---|---|---|---|---|---|---|
| MOCK-F1 | Book from DE | Deutschland | move | move | move | move |
| MOCK-F2 | Book from UK | UK | move | move | move | move |
| MOCK-F3 | Book from FR | France métropolitaine | move | move | move | move |
| MOCK-F4 | Book from NL | Netherlands | move | move | move | move |
| MOCK-F5 | Book from DE | Belgium (flag only) | move | excluded | excluded | move |
| MOCK-F6 | Book from US | UK (country only) | excluded | move | excluded | move |
| MOCK-F7 | Book from US | US (neither) | excluded | excluded | excluded | excluded |
| MOCK-F8 | Book from DE | UK (conflict) | ambiguous | ambiguous | ambiguous | ambiguous |
| MOCK-F9 | none | Deutschland (flag missing) | excluded | move | excluded | move |
| MOCK-F10 | Book from UK | none (country missing) | move | excluded | excluded | move |

- Moves per mode: Flag only 6, Country only 6, AND 4, OR 8. The four lists differ, so the unverified choice changes what would move.
- Other sources (AMAZON, REPLACEMENT, RESEND, FAIRE) are excluded in every mode, and only status New is planned (tests `sources`, `status_filter`).
- F5, F6, F9 and F10 are exactly where the modes disagree, which is why U-2.13 must be answered before any live move.

## 7. Before building
- Answer U-2.1 to U-2.3, U-2.13 and U-2.9 (needs a redacted screenshot of the move control).
- Confirm whether Step 12 reuses this procedure.
- Approve the staged-move plan (one order, small batch, full list) before any live move.
