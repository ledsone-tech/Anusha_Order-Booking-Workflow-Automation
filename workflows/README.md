# workflows/

Purpose: the booking workflow, step by step.
- `step-map.md` — each of the 59 steps labelled Automate, Assist or Manual.

## Snapshot safety fields (added after the Phase 1 audit)
Planners read a local snapshot and move nothing. A snapshot captured from the real OM should carry these optional fields. Live automation stays OFF; these only make a planner stricter.

| Field | Meaning | Effect |
|---|---|---|
| `page_limit` | Rows the OM page shows at most (seen live: badge 52, "Showing 50") | Full page with a larger count: STOP "list truncated". Narrow the filter until it fits one page. |
| `om_source_filter` | Source filter applied in the OM when the list was captured (person-attested, UNVERIFIED) | Counts rows even though they show the marketplace, not the Source value. A different source than the step expects: STOP. |
| `captured_at` | ISO time of capture | With `now` passed to the planner: older than 120 s, missing or future: STOP. Without `now` the report says "age NOT checked". |

`reread_check(to_move, fresh_orders)` (Steps 2, 4, 5) is for the moment just before a person presses Move: on a fresh read, every planned order must still appear once, in the expected status. Anything else means a colleague changed it: stop and re-plan. Country labels follow the live OM ("United Kingdom", not "UK").
