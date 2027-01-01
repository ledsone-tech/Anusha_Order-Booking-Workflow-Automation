# Step 3 — Avasam CSV upload and Faire acceptance, then sync (design)

Status: design plus a mock-only **sync checker**. No live access. Logins, uploads and order acceptance are **Manual** and stay manual. Mock data only (see `CLAUDE.md`).

## 1. Exact rules from the booking document
Source: `1st Booking.docx`, Phase 1, Step 3 "Manual order upload (Avasam, Faire)".

Original (Tanglish):
> Login panni Avasam order-ku CSV upload pannanum. Faire account-la order-a Accept pannanum. Appuram order OM-ku sync aagum.

My translation (author to confirm):
> Log in and upload the CSV for the Avasam orders. In the Faire account, accept the orders. After that the orders sync to the OM.

The document states only:
- R1. A person logs in and uploads a **CSV** for Avasam orders.
- R2. A person **accepts** the orders in the Faire account.
- R3. The orders then **sync to the OM**.

Stated outcomes in the next steps (not Step 3 rules, but they define what "synced" looks like):
- Step 4: an accepted Faire order stays in **New** in the OM after sync, then moves to Hold.
- Step 5: the Avasam file, once uploaded in the OM, stays in **In Progress**, then moves to Hold with the AVASAM filter.

## 2. Labels
| Part | Label | Why |
|---|---|---|
| Log in to Avasam, Faire (and any upload site) | **Manual** | Passwords are entered by a person only (`CLAUDE.md` §3). |
| Upload the Avasam CSV | **Manual** | Changes live data; source and destination unclear (U-3.1). |
| Accept orders in Faire | **Manual** | Commits the business to the order; may not be reversible. |
| Check that the orders reached the OM | **Assist** (mock-built) | Read-only comparison. Safe to automate once reading the OM is approved. |

## 3. Unclear rules (do not guess; ask the author)
| ID | Question |
|---|---|
| U-3.1 | **Where is the CSV uploaded?** Step 3 says "Avasam order-ku CSV upload", but Step 5 says the Avasam file is uploaded into the OM and sits In Progress. Is the upload to the Avasam portal, to the OM, or both? Where does the CSV come from and what is it named? |
| U-3.2 | **CSV format:** columns, encoding, one file or several per day? Not described. No CSV validation is built because of this. |
| U-3.3 | **Which Faire orders are accepted?** All new ones, or by criteria (stock, country, value)? Is there a decline path? Can an acceptance be undone? |
| U-3.4 | **Sync timing:** how long until orders appear in the OM, and what confirms the sync is complete? (Same as tracker U12.) |
| U-3.5 | **Order identity:** what reference links a Faire or Avasam order to its OM order? The checker assumes a `ref` field and a Source label (AVASAM, FAIRE are verified Source options). Whether the OM shows such a reference is unknown. |
| U-3.6 | **When in the day** is Step 3 done relative to Steps 1, 2 and 12? |
| U-3.7 | **Double upload:** if the CSV is uploaded twice, does the OM reject, skip or duplicate the orders? |
| U-3.8 | **Partial or failed import:** how does the OM show rejected rows or errors? |
| U-3.9 | **Faire in-progress case:** the document says Faire orders appear in New. Can they ever appear in In Progress? |
| U-3.10 | **Who supplies the "expected" list** (orders uploaded or accepted today) and in what form? The checker needs it as input. |

## 4. Design
Person does (outside this tool): log in, upload the CSV, accept the Faire orders, and write down which orders they handled (source and reference).

Tool does (read-only, `workflows/step03_sync_check.py`): compare that expected list with a snapshot of the OM and report. It never logs in, uploads, accepts, moves or clicks.

For each expected order, one result:
| Result | Meaning |
|---|---|
| SYNCED | Found once in the OM with the stated status (FAIRE in New, AVASAM in In Progress) |
| NOT_YET | Not found; keep waiting (see U-3.4) |
| WRONG_STATUS | Found, but not in the stated status (for example already in Hold, or Avasam in New) |
| DUPLICATE_IN_OM | Found more than once |

Also reported: **EXTRA** orders (source AVASAM or FAIRE in New or In Progress that are not in today's expected list, informational) and duplicate entries in the expected list.

Overall: **READY** (all synced, no anomalies), **WAIT** (only NOT_YET), **REVIEW** (any WRONG_STATUS, DUPLICATE, EXTRA), **NOTHING_EXPECTED**, or **STOP** (unexpected page, missing or mismatched count, or an unsupported source).

Hints for the next steps are **lists only**: FAIRE orders that are SYNCED in New are the Step 4 candidates, AVASAM orders SYNCED in In Progress are the Step 5 candidates. Nothing is moved (those steps have their own approval gates).

Safety: read-only, no default actions, live URLs refused, passwords never handled. A Hold move or label never happens from this step.

## 5. Mock test cases (`validation/test_step03.py`, `validation/mock/step03_mock_oms.json`)
Mock data only. The mock schema (`ref`, `source`, `status`) is an assumption (U-3.5).

| # | Case | Expected |
|---|---|---|
| A1 | 2 Faire in New, 2 Avasam in In Progress, all expected | READY; Step 4 list 2, Step 5 list 2 |
| A2 | One Faire order not in the OM yet | WAIT; NOT_YET listed |
| A3 | Faire order already in Hold | REVIEW; WRONG_STATUS |
| A4 | Avasam order shows in New instead of In Progress | REVIEW; WRONG_STATUS |
| A5 | Same order twice in the OM | REVIEW; DUPLICATE_IN_OM |
| A6 | Extra Faire order in New, not in the expected list | REVIEW; EXTRA listed |
| A7 | Empty expected list | NOTHING_EXPECTED |
| A8 | Displayed count differs from rows read | STOP |
| A9 | Login page instead of the queue | STOP |
| A10 | Count missing | STOP |
| A11 | Expected list contains an unsupported source (AMAZON) | STOP |
| A12 | Duplicate entry in the expected list | Counted once; flagged |
| A13 | Faire order already Shipped | REVIEW; WRONG_STATUS |
| A14 | Manual-boundary check | The module has no login, upload or accept function; no write, network or browser code; live URL refused; inputs unchanged |

## 6. Blockers before any live use
- Answer U-3.1 (where the CSV goes) and U-3.5 (order reference). Without them the checker cannot be pointed at the real OM.
- Approval to read the OM (browser access is currently prohibited without explicit approval).
- A redacted screenshot of what a synced Faire and Avasam order looks like in the OM.

## Real-OM Step 3 sync check (built 2026-12-31, local and mock-tested; not yet run live)
`python phase1_live.py 3 [--faire-file F] [--avasam-file F | --avasam-csv F --avasam-column NAME]` (read-only: it refuses `--live`, `--approval` and `--full-activation`). The person
uploads the Avasam CSV and accepts the Faire orders by hand first (both stay Manual), then lists the order numbers. From a CSV only the ONE
named column is read, in memory (the column layout is the person's to name: it has not been seen). The run reads all six queues and prints one
line: overall (READY / WAIT / REVIEW), SYNCED / NOT_YET / WRONG_STATUS / DUPLICATE counts, the order numbers ready for Step 4 (Faire in New)
and Step 5 (Avasam in In Progress), and `changes made: 0`. A long queue's doubled pager no longer makes the page and next-page clicks ambiguous.

## Update 2026-12-31: the AVASAM import is an OM function (read-only finding, answers U-3.1)
Source: Lakshi's clarification (staff export the orders from AVASAM Orders as an Excel file and import them into the OM, where they appear in In Progress), plus a read-only look at the OM's own page script. Nothing was uploaded or pressed.

- **Where:** the OM order list's action menu has **"Upload CSV"** (cloud-upload icon, internal action `CSV_upload`). It opens an **"Import file"** dialog. The OM's page script lists Avasam among the sources it handles (with Zenstores, Manomano, Bol, OnBuy). It is a menu action, not a separate page or URL.
- **Dialog fields:** Booking Flag (required for Avasam), Subsource, Marketplace, Warehouse, and **Choose File**, then an **Upload** button. The dialog's own note says Avasam must have a **Booking Flag** chosen. Which flag to choose is NOT known (open: U-3.8).
- **File format:** the file chooser is `accept=".csv"`. The OM takes **CSV, not Excel**. The staff's AVASAM export is Excel, so either it is saved as CSV before the upload or the export has a CSV option. Which one is open (U-3.9). Nothing here converts or edits the file.
- **Submit:** `POST /upload/csv-file` with the file, booking flag, subsource, warehouse and marketplace. The page then says "Please refresh the page to view uploaded orders".
- **Order-number mapping:** the column-to-field mapping runs on the server and is not visible. It is still unconfirmed which column of the AVASAM file becomes the OM order number (U-3.5 for Avasam). Faire is confirmed: the OM order number is Faire's displayed number without the `#`.
- **Still MANUAL:** the upload, with its own exact-action approval. The tool only runs the read-only Step 3 sync check afterwards, then Step 5 (the current import's orders, In Progress -> Hold).
- **Order list for the check:** give the order-number column of the CSV that was imported (`--avasam-csv F --avasam-column NAME`) once the column that maps to the OM number is confirmed.

## Update 2026-12-31 (import dialog options, read from the OM page script and config; nothing uploaded)
- **Required for Avasam:** only the **Booking Flag**. Options: Book from CA / DE / FR / NL / UK / US (default **Book from UK**). Which one staff choose per file is still open (U-3.8).
- **Not required for Avasam** (the dialog's note): Subsource (default 6, an Amazon sub-source), Marketplace (default All), Warehouse (default 1, "UK Unit3"). These belong to the Amazon, Mapping and FBA/Vendor file types.
- **Format:** `.csv` only. `phase1_live.read_csv_column` now refuses any other extension with a clear message and never converts. Facts are kept in `phase1_live.AVASAM_IMPORT`.
- **OM source:** AVASAM is OM source 7. No AVASAM order exists in any of the six queues now, so a past import could not be compared; the booking document shows 2 AVASAM orders in In Progress, all Labelled.
- **Still unknown (server side, not visible):** which CSV column becomes the OM order number and what the OM does on a double upload (U-3.5, U-3.7).

## Update 2026-12-31 (local Excel/CSV handling and duplicate guard; `workflows/avasam_import.py`, offline, never uploads)
- **No AVASAM export exists in the project**, so the order-number column is still unverified. A person points the tool at an export they are authorized to use; it reads only the header row and structure.
- `python avasam_import.py inspect <file> [sheet]` prints sheet names, column names and the row count, never a data value.
- `python avasam_import.py convert <file.xlsx> <new.csv> [sheet]` copies one sheet to a new UTF-8 CSV. It refuses (fail closed): several sheets without a named sheet, date cells, formulas, merged cells, duplicate or empty headers, data beyond the header, an existing destination. The CSV holds customer data: put it where the person says, never in the repo.
- `phase1_live.py 3 --avasam-csv F --avasam-column NAME` now also accepts `.xlsx`.
- **Duplicate guard (ours, not the OM's):** `ImportLedger` refuses the same file hash or any already-imported order number, and is recorded only after a person confirms the upload. U-3.7 (what the OM does) stays open. Before a real upload the read-only Step 3 check should also show the numbers as NOT_YET (not already in the OM).
- **Never assumed:** the Booking Flag, which column is the order number, and whether a converted CSV is what the OM wants. All three are the person's or Lakshi's decision.

### Decisions for Lakshi (consolidated)
1. Which **Booking Flag** is chosen for an Avasam file (the dialog defaults to Book from UK, which must not be assumed). Is it by destination country, one flag for all, or one file per flag?
2. Does the **AVASAM Excel export** get saved as CSV by staff, or is there a CSV export? Is any column edited before the import?
3. Which **column** of the file is the order number in the OM (AVASAM order number or the seller order number)?
4. Is importing the same file twice harmful, and how do staff know an upload finished (U-3.7, U-5.4)?
5. Where do the imported orders sit afterwards (In Progress, as the document says, and Labelled)?

## Update 2026-12-31 (the real AVASAM export, structure only; no customer data kept)
- **Columns (31):** Order Id, Channel order reference, Full Name, Telephone No, Shipping Address1-3, Shipping Town/Region/State/Country/Post Code, CreatedDate, Currency, SKU, Product ID, Title, Quantity, Price, TotalPrice, Shipping Service, Shipping Charge, Notes 1, Notes 2, Dispatch By Date, **Order Status**, Errors, Order Total, Order VAT, Paid Total, Payment Id.
- **Structure:** 78 rows = **75 orders**; one row per order LINE (3 orders have several lines). `Order Id` and `Channel order reference` both have 75 distinct values and map 1:1 (no order has two references, no reference two orders). Order Status is the same on every line of an order.
- **Formats (shape only):** Order Id looks like `999999-99-999999`; Channel order reference is `99-99999-99999` or `#9999`/`#99999` (a marketplace order number, 31 of them with a leading `#`).
- **Order Status values:** Dispatch 61 rows, RETURN 10, Cancelled 7. The export holds returned and cancelled orders too.
- **OM lookup (read-only, six queues):** none of the 75 Order Ids, none of the 71 channel references (with or without `#`) is in the OM yet, as expected before the import. So **which one the OM uses cannot be verified until a person has imported a file**; nothing in the OM's page script names either column.
- **Multi-row handling (built):** `phase1_live.py 3 --avasam-csv F --avasam-column "Order Id" --avasam-lines` (or `avasam_import.read_column(..., allow_repeats=True)`) returns each order once. Without `--avasam-lines` a repeated value still stops the run.
- **Not decided here:** the column, the Booking Flag, and whether RETURN and Cancelled rows are imported.

## Update 2026-12-31 (batch filter: RETURN, Cancelled and historical orders cannot enter silently)
`avasam_import.read_batch` (used by `phase1_live.py 3 --avasam-csv F --avasam-column "Order Id" --avasam-lines --avasam-allow-status A,B [--avasam-ledger F]`):
- returns each order once; if the file has an **Order Status** column the run **stops until a person names the allowed statuses** (no default; the message shows orders per status), a typo in an allowed status stops, and an order whose lines carry different statuses stops;
- orders with any other status are left out and only counted; orders already in the import ledger (historical) are left out and counted; nothing left = stop.
- Evidence limits: the OM's closed list-path set blocks `/completed` (Dispatched), so historical AVASAM orders could not be read to confirm the mapping, flag or status rules; that guard was not loosened.
- This is a safety filter, not a business rule: which statuses are eligible is still Lakshi's decision.

## Update 2026-12-31 (AVASAM "Cancelled" rows: `workflows/avasam_cancel.py`, mock-tested, presses nothing)
Confirmed by Lakshi: CSV **Order Id** = OM order number; **Booking Flag is country-based**; CSV status **Cancelled** = find the exact OM order and use the red X Cancel.
- **How the OM cancels (read-only, page script and list DOM):** each row has a red X (`span[title=cancel]`, seen on In Progress rows). It opens an "Are you sure?" dialog with a required Cancellation Reason (fixed list; none is AVASAM-specific) and a Cancel Order button, which posts `/cancel-order`. Merged / multi-line orders need the lines ticked by a person. The Don't send queue holds cancelled orders that already have a label.
- **Planner (`plan`):** exact number match across the six queues. CANCEL only for one match, in **In Progress** (the only queue where the X was seen), with labelled / shipped / cancelled / merged all verified False. Already cancelled -> SKIP; already started by this tool (append-only ledger) -> SKIP; missing, ambiguous, other queue, labelled, shipped, merged or unverified -> MANUAL_REVIEW. No cancellation reason is assumed.
- **Executor (`execute`):** one order, re-planned from rows read just now, dry run by default; live needs `OM_CANCEL_LIVE=1`, allow_live, a person-chosen reason and the exact text `approved-cancel:<order number>` (a move approval does not count); claim written before the press; no retry. The real press (`OMCanceller`) is a stub that raises: not built.
- **Not verified, so manual:** the labelled/shipped/cancelled state of a row (the reader does not read it yet), how a cancelled order is displayed, whether New or Queue allow the X, and which reason to use for AVASAM.

## Update 2026-12-31 (row states for the cancel planner; `om_reader` rows now carry labelled / shipped / merged / cancelled)
Read-only evidence from the real In Progress list (17 rows) and one order page; nothing was pressed:
- **labelled = True** when the row shows the label icon (`span.om-label-pdf`, title "Download the label (PDF)" or "Label from <carrier>"). All 17 rows had it, and the sub-count read "All 17, Not labelled 0, Labelled 17"; the booking document's Step 5 screenshot likewise shows the imported AVASAM orders as Labelled. **No unlabelled row was ever seen**, so absence stays None, never False.
- **shipped = True** with the "Shipped to channel" tag (title "The channel has this order as shipped"); 11 of 17 had it, so absence is False.
- **merged = True** with the "Multi Line" text or the "zzzmerge_order" flag chip; no marker proves a single-line order, so otherwise None. (What the zzzmerge_order flag means is not verified; it is treated as merged.)
- **cancelled = None always**: no cancelled marker was seen (the order page shows no status, only Create shipment / Shipped to Channel / Leave).
- `avasam_cancel.plan_from_reader(reader, numbers, reason)` reads the six queues read-only and classifies. Result today: every order goes to MANUAL_REVIEW (labelled, or a state that cannot be verified). A CANCEL decision needs an unlabelled, not-merged order whose cancelled state is verified False, which the OM's display cannot yet prove.
- **To unlock automatic cancelling, a person must show:** (1) how an unlabelled In Progress order looks, (2) how a cancelled order appears (list or order page), (3) how a single-line order is told from a multi-line one. Also a business question: imported AVASAM orders are already Labelled, so a cancel needs the courier label cancelled too: is that always manual?

## Update 2026-12-31 (cancel markers: only proven states; the rest UNKNOWN)
Checked read-only on the real OM: the **Not labelled** sub-view (In Progress, "No label yet") and **Don't send** are both EMPTY (badges 0), so no sample row exists for an unlabelled, cancelled or single-line order. The OM's script defines the sub-views (`to_book` = Not labelled, `in_picking` = Labelled) but no row marker for them. `zzzmerge_order` is not explained anywhere in the OM's script or flag configuration (it is a data flag), so it proves nothing.
- Reader row states are now: `labelled` True only with the label icon; `shipped` True only with the "Shipped to channel" tag (**a missing badge is UNKNOWN, not "not shipped"**); `merged` True only with the "Multi Line" text (zzzmerge_order = UNKNOWN); `cancelled` always UNKNOWN. Everything else is None and the planner sends None to a person.
- To unlock: when a Not labelled / Don't send / single-line order exists, a person shows it (or Lakshi explains the flag); then a marker can be added with a test.
