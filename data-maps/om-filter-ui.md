# OM filter UI — confirmed values

Source: **read-only observation, 2026-12-30** (L1 and L2), New Orders page and two settings pages, in a Chrome session logged in by a person. Only labels and counts were recorded: no customer data, no order IDs, no saved screenshots. Nothing was saved, selected for moving, or changed. This replaces the earlier screenshot-based lists. Spellings are as shown in the OM.

## 1. Filter panel layout
Opened with the **Filter** button. Sections, in order: Saved Filters (groups u3_lamp, u3_other, u4_lamp, u5_lamp, de_trossingen), Some Filters, Countries, Shipping Methods, Booking Flags, Product Flags, Info Flags, Warehouses, Shipping Services, Sources, Packing Boxes, Channels.

## 2. Option values
| Group | Values |
|---|---|
| Countries | United Kingdom, United States, Belgium, Netherlands, France métropolitaine, Deutschland, Canada, Puerto Rico |
| Booking Flags | Book from CA, Book from DE, Book from FR, Book from NL, Book from UK, Book from US |
| Sources | AMAZON, AVASAM, B&Q, BOL, EBAY, ETSY, FAIRE, LABEL ONLY, MANOMANO, MANUAL OM, MANUALORDER, ONBUY, REPLACEMENT, RESEND, SHOPIFY, TEMU, WALMART, WAYFAIR, WOO, WITHOUT REPLACEMENT |
| Warehouses | UK Unit3, UK Unit4, UK Unit18, France1, Netherlands1, Canada1, Duisburg warehouse, Trossingen schmutter str, Trossingen kronen str, US1, F2&F3, No Warehouse |
| Shipping Methods | Firstclass, Collection, Prime, SecondDay, International, Wayfair, Others |
| Shipping Services | A long list of named services (Royal Mail, Evri Hermes, DPD, DHL, UPS, GLS, Trossingen DHL/GLS and others). Not transcribed in full. |
| Channels | Account names grouped under their source, including a REPLACEMENT group. Individual names not recorded. |

## 3. Verified behaviour
- **Panel controls:** the header has "Save Filter" (bookmark), "Cancel" (red X) and "Apply Filter" (check). Filters take effect only on Apply Filter. Escape closes the panel without applying. The panel remembers the active selection.
- **Selection:** a selected option is highlighted **blue**. An applied filter shows as a chip with an x and a **Clear All** link; Clear All restores the view. Save Filter was never used.
- **Tab badges follow the filter in every tab** and can lag several seconds (an early reading of "Queue and In Progress unchanged" was a timing artifact).
- **Pagination:** 50 orders per page, with page links (New 52 showed "Showing 50 orders", pages 1 and 2). So `page_limit` is 50.
- **Filter counts** (New tab; each a single moment, because the live system changes):
  | Filter | New | Other tabs |
  |---|---|---|
  | Source = WITHOUT REPLACEMENT | 27 (of 44) | Hold 3 (of 4) |
  | Book from DE | 14 (of 49) | Queue 0, In Progress 115, Hold 0 |
  | Country = Deutschland | **0** | all tabs 0 |
  | Book from DE + Deutschland | **0** | all tabs 0 |
  | Country = United Kingdom | 22 | Queue 25, In Progress 431, Hold 1 |
  | Country = Netherlands | 0 | In Progress 1 |
  | Country = France métropolitaine | **0** | all tabs 0 |
  | Source = AVASAM | 0 | In Progress 1, others 0 |
  | Source = FAIRE | 0 | all active tabs 0 |
  German and French customers exist in New (rows show "Germany", "France"), yet the **Deutschland and France métropolitaine chips return nothing**. Book from DE did return results.
- **Toolbars differ per tab.** New: Select (Select Page / Select All), Move, Soldlist, Packlist, More (Add Sub Flags, Add Flags, Download Orders, box ZIP). Hold tab (`/hold`): Shipment, Move, Shiped, Soldlist, Packlist, Instruction/Jobsheet, **Delete, Rule Run, Update Inventory**, More. The Date menu offers Today, Yesterday, Last 7 days, Last 30 days and Custom range.
- **Move button:** with nothing selected it opens an "Are you sure?" dialog ("0 Selected", "Please Select Orders", buttons Cancel and Move) with **no destination and no Hold option**. It was dismissed with Escape; nothing moved. **No control is named "Hold": Hold is a status tab.** The irreversible or costly buttons (Delete, Rule Run, Shipment, Shiped) sit in the same toolbar as Move.
- **Per-order row icons** (edit, red X, trash, green document, refresh) have no tooltips or accessible names. Not probed.
- **Row time is the order date, not the OM arrival time.** Each row shows a date and time to the second (newest first), for example "2026-12-28 21:22:38". The Date filter works on dates only (Today, Yesterday, Last 7 days, Last 30 days, Custom range in dd/mm/yyyy, no time of day). Counts taken minutes apart in one session: Today 30, Last 7 days 31, Last 30 days 50, unfiltered 55, so New holds orders 8-30 days old.
- **Order detail view** (read-only inspection of ONE dispatched Shopify order, 2026-12-30): clicking the order number opens `/order/<7-digit internal id>` in a **new tab**. It shows the store line with the order date at minute precision ("Dec 28, 2026, 09:22 PM", the same time as the list row), and under **ADDITIONAL DETAILS a separate "Created At: Dec 28, 2026, 09:30 PM"**, eight minutes later. So **Created At is the OM arrival time** and the list time is the marketplace order time. Also shown: the order number (Shopify form: `#LSDE` followed by digits), payment status, items, History tabs, a Note box with a Leave button, and customer and address blocks (never recorded here).
- **Avasam date anomaly (one order):** its row showed the year as `0026` ("0026-12-29 03:45:15") although the Store integrations page counted one Avasam order "today". A date rule on the row time would misread Avasam imports.
- **Staff move orders in bulk:** about 446 orders moved from In Progress to Packing during one session, and the single Avasam order moved from In Progress to Packing within the hour.
- **Order links carry the internal id (verified read-only, 18 links on New, Hold and In Progress):** every order-number link in the lists points to `/order/<7-digit internal id>`, for every source seen (replacement `LED...` / `Repla-LED...`, eBay, Amazon, Shopify DE and FR). The ids were all distinct and can be read from the link target without opening any order. They rise with creation time (an old replacement order lowest, the 12-28 dispatched order higher, today's orders highest), with small inversions among the newest rows because the list sorts by order date; strict monotonicity is not proven. The order-number text differs by source and even by tab, so the internal id is the reference to use.
- **Tab paths (read from the address bar after switching tabs):** New `/`, Queue `/queue`, In Progress `/inprogress`, Packing `/booking`, Hold `/hold`, Don't send `/nosend`, Dispatched `/completed`. The tabs are not links; they switch by script.
- **Paging is by script, not by URL.** Pages hold 50 orders. Changing page does not change the address bar; the page made one `POST /api/api-request-new` (plus image loads) per page change. The pager is a **sliding window** of about 4 numbers ("< 1 2 3 4 >" on a 446-order queue with 9 pages), so the page total must come from the queue's displayed count: `ceil(count / 50)`. Whether page 1 also loads through that call is unverified (a "Processing..." spinner appears first). That call was observed, never replicated.
- **Tab tooltips** (accessible names, truncated at about 100 characters): Queue "Orders that arrived after the morning run, already with their service. Move them to In Progress when..."; Packing "The orders being packed now (UK and Germany), live on the Bookings page. At 22:00 UK time the ones s..."; Don't send "Orders cancelled, or with an eBay or Amazon cancel request, that already have a label. Take the label...".
- **Page-specific bulk buttons that automation must never press:** Queue has a purple **"Move all to In Progress (n)"**; Don't send has sub-tabs **Not resolved / Resolved** (default view Not resolved) and **"Mark selected as resolved"**; Packing has an "Open the Bookings page" link; the Hold toolbar holds Delete, Rule Run, Shipment, Shiped and Update Inventory.
- **The queues change constantly:** New 44 to 52, then 49; Hold 4 to 1; Queue 18 to 28 within about an hour, with no action from this project. Compare counts only within one moment.

## 4. Settings and integrations (viewed only)
- **Settings menu:** My Account, Store integrations, Add Reason, BoxSizes, BoxSizeRules, Set Mapping, Picking Users, Resource Forecast, Filters, Manage Rules.
- **Manage Rules** (`/settings/manage-rules`): the header reads **"(DISABLED)"**. The rules listed are product-SKU rules ("Order SKU contains ... ends without PK") with edit, delete and reorder icons. None mentions moving orders between statuses.
- **Store integrations** (`/settings/store`): 32 integrations (Live 23, Need attention 1, To check 8). Channels: eBay 13, Shopify 8, Amazon 5, Wayfair 3, B&Q 1, Avasam 1, Walmart 1. **No Faire integration.** The Avasam store shows **"No connection in OM"** (every other store shows Connected), with 1 order today and 30 in 30 days. The header badge reports "2 Token(s) Expired"; which stores was not identified. The page was not read for token values.

## 5. Findings for the booking rules
- WITHOUT REPLACEMENT is a **Source** option, matching the booking document. It is different from the REPLACEMENT source and from the REPLACEMENT channel group.
- **Booking Flag is not the customer's country.** Orders flagged "Book from DE" were seen for French, Belgian and Italian customers. Treat the two filters as separate (U-2.13).
- **Rows and chips name countries differently.** Order rows displayed "Germany" and "France"; the chips are "Deutschland" and "France métropolitaine". The planners accept either spelling for matching a captured row (`COUNTRY_ALIASES`). Whether "France" equals "France métropolitaine" is unverified.
- The document's other countries (Ireland, Sweden, Switzerland, Malta) are not among the Countries chips.
- The Warehouses list includes both Trossingen locations named in the document and the UK Unit names. UK Unit18 is not mentioned in the document, and whether F2&F3 maps to it is unknown.

## 6. Unverified
- **How an order reaches Hold:** what the Move dialog shows with orders selected, whether Hold is a destination, reversibility and batch limit.
- **Filter logic across groups (AND/OR).** The only cross-group test returned 0, which is inconclusive because Deutschland alone also returns 0.
- Whether Book from FR, NL and UK each work (only Book from DE was tested).
- Why the Deutschland and France métropolitaine chips return nothing.
- How Faire orders reach the OM (no Faire integration exists); which two store tokens expired and whether Avasam is one.
- Whether "Rule Run" uses Manage Rules, and what the DISABLED label means.
- Whether each filter group is single-select or multi-select.
- A non-empty Hold or Don't send list's markup (empty when checked), and whether the Don't send tab count always equals its Not resolved list.
- **Created At for other sources** (eBay, Amazon, Avasam, Faire): only one Shopify order was inspected. Whether the list link carries the internal id (so it can be read without opening orders) and whether ids increase with arrival are unverified.

## 7. Rendered HTML structure (verified read-only 2026-12-30; structure only, no customer data kept)
Read with a structure-only query that returns tag and class names, and text only when it is a known country, a booking-flag label, a date or a time (everything else as "text of length n").
- **Tab strip:** `div.row.text-center.listing-tap` holding `div.col.pt-3.pb-3.tap.<queue>.fw-bold.fs-6` per tab, each with a `span.badge`. `<queue>` is `new`, `queue`, `in-progress`, `booking`, `hold`, `nosend` or `dispatched`. **The shown tab also carries the class `active`** (confirmed on New and Dispatched; the same `.listing-tap .active` rule gave the right queue on `/queue`, `/inprogress`, `/booking`, `/hold` and `/nosend`).
- **Showing line:** `span.text-muted.fw-bold.me-3.om-showing`, text "Showing n orders".
- **Pager:** `div.VuePagination > nav > ul.VuePagination__pagination.pagination`. Items `li.VuePagination__pagination-item.page-item` with `a.page-link`; the current page is `li.page-item.active` (its link also gets `active`); `<<`, `<`, `>`, `>>` are items too and are `disabled` at the ends. A single page still shows its pager (`<< < 1 > >>`). An **empty list has no number item** (`<< < > >>`). A 446-order queue showed `<<x <x 1* 2 3 4 > >>`: a sliding window.
- **Rows:** `ul.list-group.list-unstyled.rounded-0.ps-3.col > li.row.pt-2.pb-2.border-bottom.list`, **exactly one per order** (rows equal order links on New, Queue, In Progress, Packing and Dispatched). Inside a row the order link is `a.small` in `div.col-4`. After that link, in the same row (all 30 country/flag values and 10 of 10 dates sampled came after it, none before): the booking flag as `span.alert.small.fw-bold` (inside `span.ms-2`) with the exact text "Book from XX" and one flag per row sampled; the customer country as an exact text line **twice** (`li.small` inside `div.col`, and `div.small` inside `div.col-7.CustomerTip`); the order date and time as **one** text node "YYYY-MM-DD HH:MM:SS" in `span.small` inside `div.col-2`. The Source filter value is not on the row.
- **Don't send:** an empty list shows "No Data in Nosend" plus Not resolved / Resolved sub-tabs; same tab strip and pager.
- **Order detail (`/order/<id>`):** `ul > li.mb-1` holding `<b>Created At:</b>` and the value as the next text node ("Mon D, YYYY, HH:MM AM/PM"); exactly one such field on the page. No loading spinner was showing when read.
- **Filter panel (opened, nothing selected, closed with Escape; read 2026-12-30):** the header holds three `button.btn.btn-sm.rounded-0` identified by their exact `title`: `Save Filter` (btn-outline-success; never press), `Cancel` (btn-outline-danger) and `Apply Filter` (btn-outline-primary). The Sources section is `div.border.p-2.rounded-2` with an `h6 "Sources"` heading; each option is `div.border-bottom.border-light.ps-2.ptb-1-custom` (text = the source name) inside `li.col-4` inside `ul.list-unstyled.row`. **Applied once, live, on 2026-12-30 (ONE non-saving filter, AVASAM on the New list, then Clear All; nothing selected, nothing saved):** a selected option gains the class `selected` (all other classes unchanged). The applied filter shows as a chip `span.alert.alert-primary.p-1.rounded-1.me-2.mb-1.small.select` in `div.d-flex.flex-wrap.mb-1.mt-2`; its text is the label only (AVASAM) and the cross is an `i.glyphicon.glyphicon-remove` with no text. Beside it is `span.small.text-decoration-underline.text-primary.pt-2.select` with the text "Clear All". The other pills near the Filter button (Label error, Shipped error) are not `alert` chips. After Clear All no chip and no Clear All remained, and the New list returned to its full count. The tab badges follow the filter, the filter persists when the tab is switched (seen earlier), and a page navigation drops it. Only the Source chip colour (`alert-primary`) was seen; the Booking Flag and Country chips looked pink and yellow, so their classes differ.
- **Not verified:** a non-empty Hold or Don't send list (both were empty at the time), the spinner's own markup (text "Processing..." only), and any other source's Created At.

## Safety
Reference only. Nothing here authorises a live action. Filters are used as they are and never saved or edited from this project (see `CLAUDE.md`).

## 7. L2b findings (2026-12-31, read-only, unsaved filters only; counts and labels, no order data)
- **Booking Flag chips work on their own:** Book from FR = New 0 (all tabs 0); Book from NL = New 0 (all tabs 0); Book from UK = New 3 (In Progress 285, Hold 2). Start: New 108, Queue 0, In Progress 286, Packing 0, Hold 2, Don't send 0.
- **STALE SELECTION (safety):** after Book from UK was applied and Clear All pressed, the chip disappeared but the filter panel still showed WITHOUT REPLACEMENT as selected (blue). Applying it produced a chip with a blank label and unfiltered counts (New 106, In Progress 286), not a real WITHOUT REPLACEMENT result. Treat any chip whose label is not exactly the expected value, or a panel that opens with something already selected, as invalid. `om_reader.apply_source_filter` now stops on a stale selection before clicking anything.
- **Queues moved during the session with no action from this project:** New 108 to 4 and In Progress 286 to 390 within about 30 minutes. Counts taken at different times are not comparable.
- **Not verified:** AND/OR across groups, single or multi select, Country chips, FAIRE and AVASAM counts, and the Move destination (U18).

## 8. L2b second run (2026-12-31): PARTIAL FAIL, WITHOUT REPLACEMENT chip blank twice
- Book from DE alone: valid chip; New 0, In Progress 104, Hold 0.
- Book from DE + WITHOUT REPLACEMENT: the WITHOUT REPLACEMENT chip showed a **blank label** and the counts equalled DE alone (In Progress 104). Same blank chip and unchanged counts as the first run. No count from this filter is trustworthy; AND/OR is unknown.
- **Not retried.** Needs the OM owner (see `documentation/unclear-rules.md` U24). No automation may use WITHOUT REPLACEMENT until it is settled.

## 9. L2b third run (2026-12-31): U18 PASS, U24 PARTIAL FAIL (read-only; one order ticked then unticked, nothing moved)
- **U18 PASS.** With exactly ONE order selected on an unfiltered New page, the toolbar Move button opens "Are you sure?" with a destination dropdown: options `Inprogress` (the default), `Hold`, `Dispatched`. **Hold is available but is NOT the default**, so a move must set Hold explicitly and read it back before the Move button is pressed. Escape closed the dialog; the order was unticked; counts unchanged (New 4, In Progress 389, Hold 2). Still unknown: reversibility (Hold back to In Progress) and any batch limit.
- **U24 PARTIAL FAIL.** After a fresh page load with an empty panel, WITHOUT REPLACEMENT alone filtered New from 4 to 2 orders, so it does filter. Its chip had a **blank label**, and the other tab badges did not change after about 16 seconds. Clear All removed the chip and restored New 4. The reader's chip check (label must equal the source) correctly refuses it; it stays unchanged. Still unknown: AND/OR with Book from DE.
- Safety rules unchanged: the stale-selection stop, the chip check and the closed click set all stay as they are.
