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
| U18 | 2, 4, 5 | L2: the Move dialog shows no destination and no control is named "Hold". How does an order reach Hold, and what does Move do with orders selected? | **Answered 2026-12-31 (PASS):** with ONE order selected the Move dialog offers a destination dropdown: Inprogress (default), **Hold**, Dispatched. Hold is available, not the default. Still open: reversibility, batch limit. | Answered; real moves still need approval |
| U19 | 3, 4 | L2 technical: the OM store list has no Faire store and no Faire orders were in any active tab. The document already says accepted Faire orders sync into the OM and sit in New, so this is not a question for Lakshi: it is a technical blocker (where and under which Source label they arrive) that needs a read-only check on a day with an accepted order. | Open (technical, blocks Steps 3, 4) |
| U20 | 3, 5 | L2 technical: the Avasam store shows "No connection in OM". The document says the CSV is uploaded at Avasam and the orders then appear in the OM, so manual upload is expected. Open: which 2 store tokens are expired and whether Avasam is one. | Open (technical) |
| U21 | 1 | L2 technical: the document says an auto rule runs by itself (Step 1), and the Hold tab has a Rule Run button (Steps 12-13). Manage Rules is labelled DISABLED and lists only SKU rules. Open: whether the automatic run is active, and what Rule Run uses. Not a repeat question for Lakshi. | Open (technical, blocks Step 1) |
| U22 | 1, 2, 4, 5 | Arrival after activation. The OM has a per-order "Created At" (OM arrival time, found on the order detail view; the list time is the marketplace order time, and the Date filter is date-only). Open: whether Created At is the same for eBay, Amazon, Avasam (its row date showed year 0026) and Faire; a stable unique order reference (the internal numeric id in the order URL looks unique); and the real baseline capture. The baseline capture (`workflows/baseline_capture.py`, internal order ids, two passes, high-water mark) and the store for the baseline and handled orders (`workflows/activation_store.py`) are built and tested locally. Still open: a person or an approved read-only tool must read every page of the six queues twice, Created At is verified on one Shopify order only, and strict monotonicity of ids is unproven. | Open (technical, blocks live use) |
| U23 | 1, 2, 4, 5 | Reader, transport and driver status (`workflows/om_reader.py`, `om_transport.py`, `om_driver.py`, `integration.py`): the real browser driver (Chrome DevTools Protocol over loopback, standard library only, seven whitelisted protocol methods, off by default behind `allow_live=True` and `OM_READER_LIVE=1`) is built and tested against a FAKE Chrome. Still open and genuine: (a) **it has never driven a real browser**: the protocol messages (`DOM.*`, `Input.*`) and their reply shapes follow the published DevTools protocol but were exercised only against my own fake, so a first live run could still fail (it would fail closed); (b) it needs a person to launch Chrome with a remote-debugging port and sign in; (c) the plain `>` pager button and the "Filter" button selector were never clicked live; (d) only the AVASAM chip's markup was seen (Booking Flag, Country and Date chips differ); (e) a non-empty Hold or Don't send list was not seen; (f) Faire's order-number format has not been seen; (g) the Don't send count vs its Not resolved list is unverified; (h) how an order reaches Hold is unknown (U18). | Open (technical, blocks live use) |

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
- **Arrival after activation (U22):** the guard is built and tested locally (activation baseline plus `created_at`, fail closed). Nothing is activated: it needs a real baseline, per-order Created At and a stable order reference.
- **Still unverified:** what Move does with orders selected (U18), AND/OR across filter groups, Book from FR/NL/UK individually, and the Faire path (U19).

## Risks to carry forward
- Irreversible: rule run (13), Shipped update (49, 58).
- Costs money: label printing (28, 43, 50, 52, 53).
- Bulk filter moves are only as safe as the filter.
- Shared live system: other staff work in the same queues.
- Credentials for Avasam, Faire and GLS are entered by a person only.
- Exports and screenshots contain customer data and stay out of the repo.
| U24 | 2 | L2b (2026-12-31, twice): the Source chip WITHOUT REPLACEMENT renders a blank label after Apply and does not change the counts, alone or with Book from DE (it worked on 2026-12-30: 27 of 44). OM owner to confirm by hand: (1) on New, apply only WITHOUT REPLACEMENT after a fresh page load: does the chip read "WITHOUT REPLACEMENT" and do the counts change; (2) is the source value renamed, empty, or applied by a different label; (3) does it combine with Book from DE as AND or OR (counts alone, together, and DE alone); (4) does Clear All leave the panel selection set (stale)? Also U18: with ONE order selected, what does the Move dialog offer (is Hold a destination)? | **Partial result 2026-12-31:** on a fresh load WITHOUT REPLACEMENT filters New 4 to 2, but its chip label is blank and other tab badges did not change; Clear All works. Still open: the blank label (OM owner) and AND/OR with Book from DE. The reader's chip check stays strict. **Root cause found 2026-12-31 (read-only page-script inspection, no customer data):** WITHOUT REPLACEMENT is a SYNTHETIC option. Selecting it sets the filter's `sources` to `[9999]`, but the chip label is looked up in the OM's own source list (19 sources: AMAZON, AVASAM=7, FAIRE=14, REPLACEMENT=11, and so on) which has no 9999, so the chip renders blank. The backend does handle 9999 (New went 4 to 2, dropping the two REPLACEMENT-channel orders). Still unconfirmed with the OM owner: what 9999 means exactly (presumed: every source except REPLACEMENT). Whether to accept the exact blank-chip signature for this one source is a safety-guard change that needs the user's approval. | Open (cause known; guard decision needed) |
| U25 | 2, 4, 5 | Move driver (`om_driver.OMMoveDriver`, built and tested against a FAKE Chrome only, live OFF behind allow_live, OM_READER_LIVE=1 and OM_MOVE_LIVE=1) rests on UNVERIFIED assumptions about the real OM markup: each row is `li.row.list` with one order link `/order/<7 digits>` and one checkbox; the toolbar Move is the one button whose text, title or aria-label is "Move"; the dialog is the one `select` with options Inprogress/Hold/Dispatched plus a "<n> Selected" label and Cancel/Move buttons; ArrowDown on the focused select changes it to Hold; the accessibility tree gives the checkbox `checked` and the select `value`. A read-only markup probe is needed before any pilot. Any mismatch fails closed. **Read-only live check 2026-12-31: structure MATCH** (one link `/order/<7 digits>` and one checkbox per row; one toolbar Move; dialog with `1 Selected`, select Inprogress/Hold/Dispatched, Cancel and Move) **and ArrowDown on the keyboard-focused select changes Inprogress to Hold** (read back via the accessibility tree; Escape discarded it, nothing confirmed). Only the `li.row.list` / `input` class and tag names rest on the earlier reader check. | U25 verified; live still needs approval |
| U26 | 2 | **Settled 2026-12-31 (Lakshi):** Step 2 eligibility = Country UK/DE/FR/NL + Source WITHOUT REPLACEMENT; the Booking Flag is NOT required (a contradicting flag still goes to a person). Real-OM findings the same day: the OM clock is UTC while this PC is UTC+5:30, so `phase1_run.om_activation` converts the activation time into OM time for the planners (override with OM_UTC_OFFSET_MINUTES); queue-tab tooltips are prose, not actions; a long queue shows its pager twice; order tabs open on a blank skeleton; the debug Chrome window must stay visible (a minimized window never renders the Filter panel). | Settled; U-2.13 closed |

## Update 2026-12-31 (AVASAM import, read-only OM inspection)
| ID | Question | Status |
|---|---|---|
| U-3.1 | Where is the AVASAM file imported? | **Answered:** in the OM, order list action menu "Upload CSV" -> "Import file" dialog (see `workflows/step-03-avasam-faire-intake.md`). |
| U-3.8 | Which Booking Flag (and Subsource/Warehouse/Marketplace) is chosen for the Avasam import? | Open: ask Lakshi. |
| U-3.9 | The OM file chooser accepts `.csv` only; staff export Excel. Is it saved as CSV first, or does AVASAM export CSV? | Open. |
| U-3.5 | Which file column becomes the OM order number? | Faire answered (display number without `#`). Avasam open. |
