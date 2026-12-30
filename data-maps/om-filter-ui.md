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

## Safety
Reference only. Nothing here authorises a live action. Filters are used as they are and never saved or edited from this project (see `CLAUDE.md`).
