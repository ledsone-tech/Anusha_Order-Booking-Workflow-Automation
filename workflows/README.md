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

## Arrival guard: only orders that arrive after activation (Steps 1, 2, 4, 5)
Add `activation` to the snapshot: `{"activated_at": ISO time, "baseline_refs": [every order reference that existed at activation], "handled_refs": [orders already handled]}`. Each order may carry `created_at`, the OM **Created At** time (not the order date shown in the list).

| Order | Result |
|---|---|
| In `baseline_refs` or `handled_refs` | **historical**: excluded, never planned (even if it also matches every other rule) |
| Not in the baseline, `created_at` at or after activation | **new**: planned normally |
| Not in the baseline, but `created_at` missing, unreadable, in another timezone, or before activation | **unverified**: sent to a person, never planned |
| `activation` missing parts (no time, empty or missing baseline, wrong type) | **STOP** |

Without `activation` the planner still runs offline but reports `arrival_guard: OFF` and `live_ready: False`, with a "never for live use" note. `live_ready` is also False unless `now` was passed (snapshot age checked). The planners only read the baseline; recording it, and the handled list, is not built and would need approval. Step 3 needs no guard: its inputs are the orders a person uploaded or accepted.

## Activation store: baseline and handled orders (`activation_store.py`)
The planners stay write-free. This separate module keeps the state in ONE local file inside the project (default `state/activation.json`, git-ignored because it holds real order references). It never touches the OM: no network, browser or login.

| Function | What it does |
|---|---|
| `build_baseline(captures, activated_at)` | Takes a person's capture of **every page** of New, Queue, In Progress, Packing, Hold and Don't send, each with its displayed count. Refuses a count mismatch (a page missing), a missing or repeated queue, duplicate rows, a capture older than 15 minutes before activation, or an empty result. |
| `create_activation(refs, activated_at, approved_by)` | Writes the baseline **once**. Never overwrites. Needs the approving person's name. A SHA-256 digest detects edits. |
| `claim(ref, step, at)` | Records an order as handled **before** a person presses Move. Only steps 2, 4, 5. Once per order. A baseline order can never be claimed. |
| `confirm(ref, at)` | Marks a claim confirmed after the person has read the order back in the OM. |
| `activation_for_snapshot()` | Returns the `activation` block the planners read (baseline plus every claimed or confirmed order). |
| `unsafe_to_move(refs)` | Last check before pressing Move: flags any historical or already-handled order. |
| `pending_claims()` | Claimed but never confirmed (a crash or a doubt). They stay handled, are never re-planned or retried, and a person checks them in the OM. |

Fail closed: a missing, unreadable, edited, inconsistent or locked state raises `StoreError` and nothing may be processed. An existing lock file (even a stale one) refuses writes and is never deleted automatically. Times are naive OM local times. `python workflows/activation_store.py status` is read-only and prints counts only. Dispatched is not baselined (over a million orders): an old dispatched order that reappeared would have a `created_at` before activation and go to a person.

## Baseline capture with internal ids (`baseline_capture.py`) and the high-water mark
Every order link in the OM lists points to `/order/<7-digit internal id>`; that id is the `ref`. A person (or a separately approved read-only tool) reads each of the six queues page by page and records the link targets, **twice**. `baseline_capture.py` validates the two passes locally (no OM access, no writes) and builds the baseline.

| Check | Refused when |
|---|---|
| Queues | any of New, Queue, In Progress, Packing, Hold, Don't send missing, or an unknown queue |
| Pages | a page missing or repeated, or pages disagree about the page total |
| Rows | a full page without exactly 50 links, the last page not the remainder, or a total not equal to the queue's displayed count (page cut short, or the queue changed) |
| Links | anything but exactly `/order/<7 digits>` (full URLs, other paths, other lengths); an id repeating in a queue |
| Passes | a pass longer than 10 minutes, passes out of order, the second not before activation, more than 20 minutes in total |
| Completeness | the second pass shows an order **older than the first pass's newest**: the first pass missed an existing order |

Orders that arrive or leave between the passes are expected: the baseline is the **union**. `moved_during_capture` lists orders seen in two queues. `max_id` (the high-water mark) is the largest id seen. `activation_store.create_from_capture()` stores it in internal-id mode: only 7-digit ids above `max_id` can ever be claimed, and the planners treat any id at or below `max_id` as historical even if it is not in the baseline (this can only exclude more, never include more). `python workflows/baseline_capture.py check <pass1.json> <pass2.json>` is a read-only dry check that prints counts only.

## Read-only OM reader (`om_reader.py`, mock-browser tested only)
**Why it works on a rendered page.** On the real OM a list cannot be read by requesting a URL: tabs and pages switch by script, a "Processing..." spinner shows first, the address bar does not change per page, and the pager is a sliding window. So the reader takes a **rendered-page source** (a mock browser in the tests) with exactly nine view actions: `open_list(path)` (switch to a queue tab), `goto_page(n)` (move the pager), `open_order(id)` (one order's detail view), `current()` (re-read what is shown, no interaction), and the Source-filter actions `open_filter_panel()`, `select_source(name)`, `apply_filter()`, `clear_filters()` and `close_filter_panel()`. It never calls the OM's script endpoint. **No live transport is built** (`LIVE_TRANSPORT_BUILT = False`); a real one would be a separate, explicitly approved step with a person-only login and must press nothing but the tab strip, the pager and one order link.

| Safeguard | Behaviour |
|---|---|
| Read-only by construction | Nine view actions only. No post, click, submit, login or move function exists, and no way to press Save Filter; no file access. |
| Action gate | `open_list` only for the six verified paths (`/`, `/queue`, `/inprogress`, `/booking`, `/hold`, `/nosend`) with no forbidden word or URL; `goto_page` only after a list is open and for 2..200; `open_order` only for exactly 7 digits; `current` takes no argument. |
| Source filter | A view setting, never saved. A state machine (open panel, select, apply, clear) in which each action is refused out of order; only WITHOUT REPLACEMENT, FAIRE and AVASAM may be selected. After selecting, the panel must show exactly that option selected (else the panel is closed and Apply is never pressed). After Apply, the page must show exactly one chip, the Source chip (`alert-primary`) with that label, and every page read while applied must still show it. Any failure closes the panel or clears the filter; if a Clear All cannot be verified the reader stays "applied", refuses any new filter, and says so. `snapshot_for(step, apply_source=...)` applies, verifies, reads and clears; the Source in the snapshot is then verified from the page, not just attested. |
| JavaScript rendering | After every action the reader waits until the page is not loading, **fits the queue and page asked for**, and two reads in a row agree. A spinner is never parsed. A stale page is rejected when its page number, its active tab, its row count (`min(50, count - 50*(page-1))`) or its ids (the previous queue's page) do not fit. Polls are capped per page and in total. |
| Page total | `ceil(displayed count / 50)`, never the pager (a sliding window). Each page: pager shows the page asked for, queue count unchanged, "Showing n" equals the links read, rows add up to the count. |
| Tab check | The real marker is class `active` on `div.tap.<queue>` (`new`, `queue`, `in-progress`, `booking`, `hold`, `nosend`). It must be the queue asked for; an unknown queue class never matches; no marker means the check is skipped and counted (`tab_checks_skipped`). |
| Pacing | Single-threaded, a delay between actions, a request cap (200), a poll cap, a detail-read cap (25). |
| Stops on surprise | A sign-in page, a missing tab strip, "Showing n orders" or active page, or any change while reading raises `ReaderError`. Never retried. |
| Row attributes | Rows are the real `li.row.list` containers, each holding exactly one order link (anything else raises). Inside a row, after the link: the booking flag (`span.alert`, exact `Book from XX`), the customer country as an exact text line (it appears twice per row; two different values are a conflict and stay unknown), and the date and time as one `YYYY-MM-DD HH:MM:SS` text node. Text outside a row (tab strip, footer) is ignored. Several or none stays unknown (`None`), never guessed. A year below 2000 sets `date_suspect` (the Avasam year-0026 case). `status` is the queue. |
| Snapshots | `snapshot_for(step, declared_source_filter=, uploaded_refs=, activation=)` builds the Step 2, 4 or 5 planner snapshot. `source` is **not** on a row, so it is only set through `declared_source_filter`, which a person attests after applying the OM filter; without it the planners plan nothing. With `activation`, candidates also get `created_at` from their detail view. |
| Created At | Only for **candidates** (not in the baseline, not handled, above the high-water mark). Historical orders are never opened. Errors never include page text (detail pages hold customer data). |
| Baseline | `read_two_passes()` feeds `baseline_capture.build_baseline_from_passes()`, then `activation_store.create_from_capture()`. |

Never pressed, anywhere: Move, Move all to In Progress (Queue), Mark selected as resolved (Don't send), Delete, Rule Run, Shipment, Shiped, Update Inventory, Save Filter. The markup the parser and the filter driver rely on was verified read-only on the real OM (see `data-maps/om-filter-ui.md` section 7) for the New, Queue, In Progress, Packing and Dispatched lists, one order detail page and the Source filter (one AVASAM filter, applied and cleared); a non-empty Hold or Don't send list was not yet seen.

## Reader integration (`integration.py`): Steps 3, 4, 5 and the Hold read-back
A local library with no OM access of its own and no way to press anything; every read goes through an `OMReader`, every record through `activation_store`. It uses the person's **order-number lists** (the Avasam CSV's numbers, the Faire orders accepted) because that is what they have: the OM row shows that number as its order-link text and the internal id in the link target, so a number becomes an internal id. **The Source of a row comes from that attested list, not from a filter.**

| Function | What it does |
|---|---|
| `sync_report(reader, expected, queues=None)` | Step 3. Reads all six queues (so an order in an unexpected queue is WRONG_STATUS, not "missing"), tags each row's source from the list, and runs `step03_sync_check.check`. A number listed under both sources is never guessed (it matches neither). Returns the check result and where each number was found. |
| `plan_inputs(reader, step, numbers, activation=None)` | Steps 4 and 5. Returns `(snapshot, expected, report)` for the planner. A number found exactly once in the step's queue becomes its internal id; any other (missing, in another queue, on several rows) is carried as `unmatched:<number>`, which no row has, so the planner reports it not yet synced and **withholds the plan**. Only matched rows get a Source; every other row has none and is excluded. With `activation`, only the listed orders are ever opened for Created At. |
| `confirm_moves(reader, refs, to_queue, from_queue, at)` | The read-back after a **person** moved orders: confirms a claim only if the order is now in Hold and gone from its source queue. Still in the source, in both, or in neither: it stays claimed and is reported, never confirmed or retried. A read error confirms nothing. Only claimed orders can be confirmed. |

Faire's order-number format has not been seen (no Faire order existed), so Faire matching is exact text equality only. How an order is moved to Hold is still unknown (U18); nothing here moves anything.

## Rendered-browser transport (`om_transport.py`, mock-driver tested only)
The reader needs a transport with nine view actions. `OMTransport` is that transport: it sits between the reader and a browser **driver** and turns each action into a click on a **closed set of verified targets**. **No driver exists in this project** (`LIVE_BROWSER_DRIVER_BUILT = False`); nothing here can reach the OM. A real driver is a separate step needing your explicit approval and a person-only login.

**The driver offers six primitives and nothing else:** `snapshot()` (the list tab's rendered HTML), `click(target)`, `key("Escape")`, `open_order_tab(path)` (a NEW tab for `/order/<7 digits>`, so the list and its filter are untouched), `order_snapshot()` and `close_order_tab()`. **There is no navigate**: a page navigation drops the filters and reloads the list, so the transport can never cause one. The driver does the login and the first page load.

| Reader action | What the transport clicks (verified selectors) |
|---|---|
| `open_list(path)` | the queue tab `div.listing-tap div.tap.<new\|queue\|in-progress\|booking\|hold\|nosend>` (a script switch; filters persist) |
| `goto_page(n)` | the page number `ul.pagination li.page-item a.page-link` with exactly that text; if it is not in the sliding window, the plain next-page `>` one step at a time (bounded, forward only, never `<<` or `>>`) |
| `open_order(id)` | nothing is clicked: the driver opens `/order/<id>` in a separate tab |
| `current()` | nothing: a re-read of the list tab (or the order tab while one is open) |
| `open_filter_panel()` | the button with the exact text "Filter" |
| `select_source(name)` | the option `div.ptb-1-custom` with that exact text **inside the "Sources" section only** (a same-named option under Channels is ignored); only WITHOUT REPLACEMENT, FAIRE, AVASAM |
| `apply_filter()` | `button[title="Apply Filter"]` |
| `clear_filters()` | the `span` with the exact text "Clear All" in the chip bar |
| `close_filter_panel()` | the Escape key (verified to close the panel without applying) |

**Before every click** the transport re-reads the page, refuses a sign-in page, finds the target itself and requires: the selector is one of the 12 in the closed set, the target has the one shape that selector allows (digits only for a page number, exactly `>` for next, and so on), **exactly one** match, not disabled, and no forbidden word in its text or title. Anything else raises `TransportError` and nothing is clicked. Never clickable: Save Filter, Cancel, Move, Move all to In Progress, Mark selected as resolved, Delete, Rule Run, Shipment, Shiped, Update Inventory, an order row or link, `<<`, `>>`.

Waiting is bounded (polls with the injected sleep). The reader, not the transport, decides when a page has settled.

## Browser driver (`om_driver.py`): built and tested locally, never run
The six primitives `OMTransport` needs, implemented as a **Chrome DevTools Protocol client over loopback** against a Chrome that a **person** launched with a remote-debugging port, logged in to the OM, and left on a list page. Pure standard library (`socket`, `http.client`): there is no automation library, and **no way to run a script in the page**. `LIVE_USE_APPROVED` does not exist; the only switch is the gate below, and this project never flips it.

| Safeguard | Behaviour |
|---|---|
| Off by default | Refuses to be built unless `allow_live=True` **and** the environment variable `OM_READER_LIVE` is exactly `1`. `connect()` opens no socket before that check. |
| Loopback only | Only 127.0.0.1, localhost or ::1, with a valid port; a tab's DevTools address must be loopback too. The OM is reached only by the browser itself. |
| One tab | Attaches only to a tab on the configured origin, on one of the six verified list paths, with no sign-in page. Zero or several: refused. |
| Seven protocol methods | `DOM.getDocument`, `DOM.querySelectorAll` (only a selector from the transport's closed set, or `html`), `DOM.getOuterHTML`, `DOM.scrollIntoViewIfNeeded`, `DOM.getBoxModel`, `Input.dispatchMouseEvent` (move, left press, left release, one click) and `Input.dispatchKeyEvent` (Escape only). Every parameter is validated. No page navigation, script evaluation, network, storage, DOM editing or browser control is on the list, and a test fails if any other method name appears in the source. |
| Click resolution | Re-reads the page, finds the target with the transport's matcher (exactly one, not disabled), maps it to the live element by position among the same-selector matches, requires the same element count live, re-checks the live element's tag and text, scrolls it into view, and clicks the centre of its box. Any mismatch (the page changed between reads) raises and clicks nothing. |
| Closed set | A target outside the transport's closed set (or of the wrong shape) is refused before any protocol call. Save Filter, Move, Delete and every other mutation control are unreachable. |
| Order tabs | A new tab is opened only for `<origin>/order/<7 digits>` through the browser's own endpoint, one at a time, and always closed. The list tab is never navigated, so its filters survive. |
| WebSocket client | RFC 6455 text messages only: masked client frames, the accept key checked, ping answered, close/binary/extension/oversize frames refused, bounded reads and timeouts. |

How a person would use it (not done here): launch Chrome with `--remote-debugging-port=9222`, sign in, open a list page, set `OM_READER_LIVE=1`, then `om_driver.connect("<origin>", allow_live=True)` and wrap it in `OMTransport` and `OMReader`. Every read still goes through the reader's gate, and every live step still needs its own explicit approval (CLAUDE.md section 5).
