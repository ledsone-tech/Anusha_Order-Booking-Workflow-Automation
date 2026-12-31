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
