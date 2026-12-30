# Unclear rules (T162)

Source: `1st Booking.docx` (Order Booking Work Flow, 23 Dec 2026, @Lakshika). The text is Tanglish and was interpreted; the author should confirm subtle wording.
Do not automate a step with an open question until it is settled.

| # | Steps | Question | Status |
|---|---|---|---|
| U1 | 8 | Step 8 is missing; the doc jumps from 7 to 9. So 58 steps are written, not 59. | Open |
| U2 | 51 | Only a screenshot note ("Label button screenshot"). No rule. | Open |
| U3 | 40, 42 | Both are cut-off fragments. | Open |
| U4 | 35-39, 43, 56-57 | Rules depend on screenshots (service lists, filter sets, zip icon to warehouse mapping) that could not be extracted. | Open |
| U5 | 17, 18, 22, 30 | "Correct service" is not defined. Step 30 lists no services for UK 2nd Day. Step 22 has no condition for Kleinpaket vs Paket. | Open |
| U6 | 21 | "Shipping above 20 EUR": which field? | Open |
| U7 | 26 | "5 parcel": 5 orders or 5 parcels? | Open |
| U8 | 41, 42 | Thresholds conflict: all orders above 70 GBP vs parcels between 70 and 100 GBP allowed. | Open |
| U9 | 29 | "Check only if the service already exists": what if it is wrong? | Open |
| U10 | 9, 10, 31, 32 | Country exception lists differ between steps. Confirm they are intended. | Open |
| U11 | 1, 12 | New orders can appear while the rule runs. What is the exact order and timing? | Open |
| U12 | 3-5 | How long until Faire and Avasam orders sync into the OMS? What confirms it is done? | Open |
| U13 | All | Scope: all 59 steps, covering UK, DE, Avasam, Faire, GLS and Dropbox. | Resolved: confirmed full 59-step scope. |
| U14 | 11 | Message handling (cancel, address change) needs human judgment. Confirm it stays Manual. | Open |
| U15 | 2 | Step 2: are both Booking Flag (Book from DE/FR/NL/UK) and Country (Deutschland, France métropolitaine, Netherlands, United Kingdom) required, and how do they combine with WITHOUT REPLACEMENT? Four candidate modes are mock-tested (flag only, country only, AND, OR); all are unverified, as is conflict handling. Tracked in `workflows/step-02-new-to-hold.md` as U-2.13 (with U-2.1 to U-2.3). | Open |
| U16 | 5 | Step 5 (Avasam to Hold) open questions, tracked in `workflows/step-05-avasam-to-hold.md` as U-5.1 to U-5.6. See the table below. | Open |
| U17 | 2 | L2: the Country chips "Deutschland" and "France métropolitaine" return 0 orders in every tab although German and French customers exist. How should DE and FR orders be selected (Booking Flag only)? | Open (blocks Step 2) |
| U18 | 2, 4, 5 | L2: the Move dialog shows no destination and no control is named "Hold". How does an order reach Hold, and what does Move do with orders selected? | Open (blocks Steps 2, 4, 5) |
| U19 | 3, 4 | L2 technical: the OM store list has no Faire store and no Faire orders were in any active tab. The document already says accepted Faire orders sync into the OM and sit in New, so this is not a question for Lakshi: it is a technical blocker (where and under which Source label they arrive) that needs a read-only check on a day with an accepted order. | Open (technical, blocks Steps 3, 4) |
| U20 | 3, 5 | L2 technical: the Avasam store shows "No connection in OM". The document says the CSV is uploaded at Avasam and the orders then appear in the OM, so manual upload is expected. Open: which 2 store tokens are expired and whether Avasam is one. | Open (technical) |
| U21 | 1 | L2 technical: the document says an auto rule runs by itself (Step 1), and the Hold tab has a Rule Run button (Steps 12-13). Manage Rules is labelled DISABLED and lists only SKU rules. Open: whether the automatic run is active, and what Rule Run uses. Not a repeat question for Lakshi. | Open (technical, blocks Step 1) |

### Step 5 detail (U-5.1 to U-5.6)
| ID | Question | Status |
|---|---|---|
| U-5.1 | Scope: all AVASAM in In Progress, or only the current upload? | Answered by Lakshi: uploaded orders only. Planner follows `uploaded_refs`. How the OM identifies upload orders stays open (U-5.3). |
| U-5.2 | Other statuses: what if an AVASAM order is in New or another status? Planner reports it for review and never moves it. | Open |
| U-5.3 | Order identity and counts: planner assumes a `ref` field and a displayed queue count (same assumption as U-3.5). | Open |
| U-5.4 | Upload done: what confirms the upload finished (count, time, message)? Related to U12. | Open |
| U-5.5 | Overlap with the Step 12/13 rule run: must Step 5 happen before it? Related to U11. | Open |
| U-5.6 | Move control, reversibility, batch limit: unknown (same as U-2.9, U-4.8). | Open |

### Phase 1 verification status (details: `data-maps/om-filter-ui.md`)
- **Approval:** Lakshi approved the Phase 1 workflow (Steps 1-5; `documentation/phase1-lakshi-confirmation.md` section A). That file's section B lists what `1st Booking.docx` already answers; only section C goes back to Lakshi.
- **Steps 2, 4 and 5 are mock-only.** Nothing is automated live. Each live step needs its own explicit approval.
- **Read-only checks done (2026-12-30), no live write:** the Filter panel options, six single filters and one combined filter, the Move dialog opened with 0 selected (dismissed with Escape), the Hold tab toolbar, and the Manage Rules and Store integrations pages.
- **Verified:** Source options (AVASAM, FAIRE, WITHOUT REPLACEMENT), the Booking Flag labels, Book from DE selects orders, United Kingdom selects orders, filters can be applied and cleared, pages hold 50 orders.
- **Booking Flag is not the customer country** (a "Book from DE" flag was seen on non-German customers). U-2.13 / U15 stays open.
- **Counts change constantly** (staff and syncs; New 52 to 49, Hold 4 to 1, Queue 18 to 28 in one session), so any count check must be a same-moment comparison. This is U11 / U12.
- **The Hold tab toolbar holds Delete, Rule Run, Shipment and Shiped next to Move.** No automation should ever be pointed at it.
- **Still unverified:** what Move does with orders selected (U18), AND/OR across filter groups, Book from FR/NL/UK individually, and the Faire path (U19).

## Risks to carry forward
- Irreversible: rule run (13), Shipped update (49, 58).
- Costs money: label printing (28, 43, 50, 52, 53).
- Bulk filter moves are only as safe as the filter.
- Shared live system: other staff work in the same queues.
- Credentials for Avasam, Faire and GLS are entered by a person only.
- Exports and screenshots contain customer data and stay out of the repo.
