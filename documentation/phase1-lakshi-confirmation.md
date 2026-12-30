# Phase 1 (Steps 1–5): confirmation request for Lakshi

Status: Lakshi **approved the Phase 1 workflow** (wording in section D, relayed by the user; not independently verified by Claude). The per-question answers in section B are still **unanswered** except U-5.1. This draft was not sent by Claude.
Source: `1st Booking.docx` (Lakshi, 23 Dec 2026). Our translations of the Tanglish are in each `workflows/step-0N-*.md`. Full IDs and context are in those files; the tracker is `documentation/unclear-rules.md`.

## A. Please confirm the translations
| Step | Our reading |
|---|---|
| 1 | Check New for orders that still need booking that day; the auto rule should have moved the rest to In Progress. (U-1.7: "antha andu"?) |
| 2 | Move New orders for DE/FR/NL/UK + Without Replacement to Hold. |
| 3 | Person uploads the Avasam CSV and accepts Faire orders; they then sync into the OM. |
| 4 | Accepted Faire orders sit in New; after sync, move them to Hold. |
| 5 | Avasam orders sit in In Progress; filter AVASAM and move them to Hold. |

## B. Blocking questions (answer each; one line is enough)
**Step 1:** U-1.1 when/what order vs rule run · U-1.2 what makes an order "book that day" · U-1.3 what is the auto rule, when it runs · U-1.5 what to do with orders left in New · U-1.9 normal / alert count.
**Step 2:** U-2.13 / U-2.1–2.3 Booking Flag vs Country, and AND/OR with Without Replacement · U-2.5 / 2.6 other sources and countries · U-2.8 select-all scope · U-2.10 can Hold go back to New · U-2.12 batch limit.
**Step 3:** U-3.1 where the Avasam CSV goes (portal, OM or both) · U-3.3 which Faire orders are accepted · U-3.4 sync time and how we know it finished · U-3.5 what reference identifies an order · U-3.7 double upload.
**Step 4:** U-4.1 Source FAIRE or a Channel · U-4.2 all FAIRE in New, or only today's accepted · U-4.6 countries.
**Step 5:** 
- U-5.1 all AVASAM in In Progress, or only today's upload?
- U-5.2 AVASAM order in New or another status: leave, or move?
- U-5.3 which reference identifies an order, and is a queue count shown?
- U-5.4 what confirms the upload finished?
- U-5.5 must Step 5 run before the rule run (Steps 12/13)?
- U-5.6 move control name/location, reversibility, batch limit.

## C. Sign-off wanted
"Steps 1–5 as translated in section A, with answers in section B, are correct." Name, date, and the answers go in `handover/phase1-signoff.md` (to be created when received).

## D. Approved Phase 1 workflow (as relayed)
1. Check existing auto rules and orders in In Progress and New.
2. Filter New orders by DE, FR, NL, UK + WITHOUT REPLACEMENT and move to Hold.
3. Upload Avasam CSV, accept Faire orders and verify OM sync.
4. Move synced Faire orders from New to Hold.
5. Filter uploaded AVASAM orders in In Progress and move to Hold.

Still not assumed: filter behaviour (flag vs country, AND/OR), order scope beyond "uploaded" and "synced", move control, reversibility, batch limit.
