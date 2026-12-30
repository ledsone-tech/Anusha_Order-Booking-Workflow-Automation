# Phase 1 (Steps 1–5): confirmation record for Lakshi

Status: Lakshi **approved the Phase 1 workflow** (section A, relayed by the user; not independently verified by Claude). `1st Booking.docx` is followed exactly. Section B lists what the document already answers, so it is **not asked again**. Section C holds only what it leaves open. This draft was not sent by Claude.
Source: `1st Booking.docx` (Lakshi, 23 Dec 2026). Our translations of the Tanglish are in each `workflows/step-0N-*.md`; the tracker is `documentation/unclear-rules.md`.

## A. Approved Phase 1 workflow (as relayed)
1. Check existing auto rules and orders in In Progress and New.
2. Filter New orders by DE, FR, NL, UK + WITHOUT REPLACEMENT and move to Hold.
3. Upload Avasam CSV, accept Faire orders and verify OM sync.
4. Move synced Faire orders from New to Hold.
5. Filter uploaded AVASAM orders in In Progress and move to Hold.

## B. Already answered by the document (do not ask again)
| Question | Answer in the document (Tanglish, then our reading) |
|---|---|
| U-1.3 is there an auto rule | Step 1: "autova rule run aaki nikkum" = a rule runs automatically; Steps 12-13 also use "rule run" on Hold orders. |
| U-2.5 / U-2.6 which markets | Step 2: DE, FR, NL, UK + Without Replacement. No other countries or sources. |
| U-3.1 where the Avasam CSV goes | Step 3: "Login panni Avasam order-ku CSV upload" = log in and upload the CSV for Avasam orders; they then sync into the OM (Step 5: they stand in In Progress). |
| U-3.3 which Faire orders | Step 3: the orders a person accepts in the Faire account. |
| U-4.2 Step 4 scope | Step 4: "Faire-la accept panna order ... athaiyum Hold-ku move" = the order accepted in Faire, after sync. Only accepted orders. |
| U-4.6 countries for Step 4 | None stated: no country limit. |
| U-5.1 Step 5 scope | Step 5: the uploaded Avasam orders in In Progress. |

## C. Still open for Lakshi (answer each; one line is enough)
**Step 1:** U-1.2 what makes an order one to "book that day" ("antha andu") · U-1.5 what to do with orders left in New · U-1.9 normal or alert count.
**Step 2:** U-2.13 which control selects DE/FR/NL/UK: Booking Flag or Country, and how it combines with Without Replacement · U-2.10 can an order go back from Hold · U-2.12 batch limit.
**Step 3:** U-3.4 sync time and how we know it finished · U-3.5 which reference identifies an order · U-3.7 what happens on a double upload.
**Step 5:** U-5.2 an uploaded AVASAM order found in New or another status: leave or move? · U-5.4 what confirms the upload finished · U-5.5 must Step 5 run before the rule run.

## D. Technical blockers (not for Lakshi; see `data-maps/om-filter-ui.md` sections 3 and 4)
Move dialog shows no destination with nothing selected; Country chips "Deutschland" and "France métropolitaine" return 0 orders; Manage Rules is labelled DISABLED while Step 1 expects an automatic rule; no Faire store in the OM store list.

## E. Sign-off wanted
"Steps 1–5 as in section A, with the section C answers, are correct." Name, date and the answers go in `handover/phase1-signoff.md` (to be created when received).
