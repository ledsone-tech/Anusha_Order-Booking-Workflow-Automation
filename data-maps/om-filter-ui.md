# OM filter UI — confirmed values

Source: **L1 read-only observation, 2026-12-30**, New Orders page, in a Chrome session logged in by a person. Only labels and counts were recorded: no customer data, no order IDs, no saved screenshots. Nothing was saved, selected for moving, or changed.
This replaces the earlier screenshot-based lists, which the L1 observation superseded. Spellings are as shown in the OM.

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
- **Controls:** the panel header has "Save Filter" (bookmark), a red X and "Apply Filter" (check). Filters take effect only on Apply Filter. Escape closes the panel without applying. The red X was not tested.
- **Selection:** a selected option is highlighted **blue**.
- **One filter tested:** Source = WITHOUT REPLACEMENT alone, on the New tab, reduced the list from 44 to **27** orders ("Showing 27 orders"). The active filter appears as a chip with an x and a **Clear All** link. Clear All restored the view. No Save was used.
- **Tab badges while that filter was on:** New 44 to 27 and Hold 4 to 3. Queue (18), In Progress (568) and Dispatched did not change. Why only some badges changed is not verified.
- **Toolbar:** Select menu (Select Page / Select All), Move button, Soldlist, Packlist, More. The Date menu offers Today, Yesterday, Last 7 days, Last 30 days and Custom range.
- **Counts move in real time:** New rose from 44 to 52 during the session with no action from this project. Compare counts only within one moment. "Showing 50 orders" appeared when New was 52, possibly a page-size cap (unverified).

## 4. Findings for the booking rules
- WITHOUT REPLACEMENT is a **Source** option, matching the booking document. It is different from the REPLACEMENT source and from the REPLACEMENT channel group.
- **Booking Flag is not the customer's country.** Orders flagged "Book from DE" were seen for French, Belgian and Italian customers. Treat the two filters as separate (U-2.13).
- The document's other countries (Ireland, Sweden, Switzerland, Malta) are not among the Countries chips.
- The Warehouses list includes both Trossingen locations named in the document and the UK Unit names. UK Unit18 is not mentioned in the document, and whether F2&F3 maps to it is unknown.

## 5. Unverified
- **Move menu:** its options (including Hold), whether rows must be selected first, any confirmation step, reversibility and batch limit. The menu was not opened.
- **Filter logic across groups:** whether Booking Flag, Country and Source combine as AND or OR. Only one filter was tested.
- Whether each group is single-select or multi-select.
- What the red X in the panel header does.
- Why the Hold badge changed with the filter while Queue and In Progress did not.

## Safety
Reference only. Nothing here authorises a live action. Filters are used as they are and never saved or edited from this project (see `CLAUDE.md`).
