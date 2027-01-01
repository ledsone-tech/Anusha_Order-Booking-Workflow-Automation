"""Read-only OM reader for a RENDERED page (local; tested against a mock browser only).

WHAT WAS OBSERVED ON THE LIVE OM (read-only, 2026-12-30) AND SHAPES THIS DESIGN
- Tab paths: New `/`, Queue `/queue`, In Progress `/inprogress`, Packing `/booking`, Hold `/hold`,
  Don't send `/nosend` (Dispatched `/completed`). The tabs are not links: they switch by script.
- Pages are 50 orders. Changing page does NOT change the address bar (one script call per change, shown
  as a "Processing..." spinner first). The pager is a SLIDING WINDOW ("< 1 2 3 4 >" for a 446-order
  queue), so the page total is ceil(count / 50), never read from the pager.
- A plain GET of a URL cannot read a list. This reader therefore works on a RENDERED page source: a
  transport that shows each queue by switching its tab and moving the pager, and returns the page as
  rendered. The reader never calls the OM's script endpoint itself.

READ-ONLY BY CONSTRUCTION
- The transport offers exactly eight view actions: open_list(path), goto_page(n), open_order(internal_id),
  current() (re-read what is shown, no interaction), and the four filter actions open_filter_panel(),
  select_source(name), apply_filter() and clear_filters() plus close_filter_panel(). A real one may only
  switch the tab strip, move the pager, open one order's detail view and drive the Source filter. It presses
  "Apply Filter" by its exact title and must NEVER be able to press "Save Filter". Never press: Move,
  Move all to In Progress (Queue tab), Mark selected as resolved (Don't send tab), Delete, Rule Run,
  Shipment, Shiped, Update Inventory, Save Filter. LIVE_TRANSPORT_BUILT is False; a real one needs your
  explicit approval and a person-only login.
- Every action passes one gate (verified list path only, no forbidden word, page numbers only after a list
  is open, order ids of exactly 7 digits), a request cap, a poll cap, a detail-read cap and a delay.
- JavaScript rendering: a spinner or a stale page is never parsed. After each action the reader waits until
  the page is not loading and two consecutive reads are identical (and show the page asked for).
- A sign-in page, a missing page element, a wrong active tab or any surprise raises ReaderError. Never
  retried, never guessed.

VERIFIED REAL STRUCTURE (read-only structure query, 2026-12-30; no customer data kept)
- Tab strip: `div.listing-tap > div.col.pt-3.pb-3.tap.<queue>.fw-bold.fs-6[.active]` with a `span.badge`; the
  queue class is new, queue, in-progress, booking, hold, nosend or dispatched. The shown tab carries `active`.
- "Showing n orders": `span.om-showing`. Pager: `div.VuePagination > nav > ul.pagination`, items `li.page-item`
  (`.active`, `.disabled`) with `<<`, `<`, page numbers, `>`, `>>`; an empty list has no number item.
- Rows: `ul.list-group > li.row.list`, exactly one per order, holding exactly one order link (`a.small`). After
  that link, inside the same row: the booking flag (`span.alert`, exact text "Book from XX"), the customer
  country as an exact text line TWICE (`li.small` and `div.CustomerTip > div.small`), and the order date and time
  as ONE text node "YYYY-MM-DD HH:MM:SS" (`div.col-2 > span.small`). Checked on New, Queue, In Progress, Packing and
  Dispatched (rows equal order links; every attribute after the link). Hold and Don't send were empty when checked.
- Order detail: `li.mb-1 > <b>Created At:</b>` followed by the value text, exactly once on the page.
- Filter panel (verified 2026-12-30 by applying ONE non-saving AVASAM filter, then Clear All): header buttons are
  identified by their exact `title` ("Save Filter" never, "Cancel", "Apply Filter"). Source options are
  `div.border-bottom.border-light.ps-2.ptb-1-custom.noselect.text-truncate.list` in `li.col-4`; a selected option
  gains the class `selected`. An applied filter shows as a chip `span.alert.alert-primary.p-1.rounded-1.me-2.mb-1.small.select`
  (text = the label only; the cross is an `i.glyphicon-remove`) in `div.d-flex.flex-wrap.mb-1.mt-2`, next to a
  "Clear All" `span`. Filters persist when the tab is switched; a page navigation drops them.
Anything outside this structure raises ReaderError; nothing is guessed.

It reads: queue pages (order ids, as capture passes for `baseline_capture`), row attributes, planner
snapshots, and one order's "Created At". It does NOT apply filters: the Source filter in a snapshot is
declared by a person.
"""
import math
import re
import sys
from datetime import datetime
from html.parser import HTMLParser

LIVE_TRANSPORT_BUILT = False
PAGE_SIZE = 50                       # seen live: badge 52, "Showing 50 orders"
MAX_PAGE = 200

# All six list paths were read from the address bar after switching tabs.
QUEUE_PATHS = {"New": "/", "Queue": "/queue", "In Progress": "/inprogress", "Packing": "/booking",
               "Hold": "/hold", "Don't send": "/nosend"}
REQUIRED_QUEUES = ("New", "Queue", "In Progress", "Packing", "Hold", "Don't send")   # = baseline_capture
# step -> (queue, count key, id key, status)
STEPS = {2: ("New", "new_count", "id", "New"), 4: ("New", "new_count", "ref", "New"),
         5: ("In Progress", "queue_count", "ref", "In Progress")}

# The only Sources the reader may ever filter by: the ones Steps 2, 4 and 5 use.
STEP2_COUNTRIES = ("United Kingdom", "Germany", "France", "Netherlands")   # = step02_plan (Lakshi, final)
FILTER_SOURCES = ("WITHOUT REPLACEMENT", "FAIRE", "AVASAM", "REPLACEMENT")   # REPLACEMENT: only to prove it is excluded from WITHOUT REPLACEMENT
# U24 (verified read-only 2026-12-31): WITHOUT REPLACEMENT is a SYNTHETIC option. Selecting it sets the filter's `sources` to
# [9999]; the OM looks chip labels up in its own 19-source list, which has no 9999, so the applied chip has an EMPTY label.
# Every other source shows its own name. Only this exact signature is accepted: panel shows exactly [the option] selected,
# then exactly one chip with this label and the Source colour. Any other label, colour or chip count is refused.
SOURCE_CHIP_LABELS = {"WITHOUT REPLACEMENT": ""}
SOURCE_INTERNAL_VALUES = {"WITHOUT REPLACEMENT": [9999]}      # the page's internal `sources` value; see value_probe


# Step 9 (user-approved 2027-01-01, view only): exactly these two extra panel options may be selected, together, for the
# UK + International list. option label -> its panel section. Nothing else beyond FILTER_SOURCES can ever be selected.
VIEW_FILTER_OPTIONS = {"F2&F3": "Warehouses", "International": "Shipping Methods"}
STEP9_VIEW_OPTIONS = ("F2&F3", "International")
# Observed live 2027-01-01: the applied chips read exactly these labels (Shipping Methods chips are lower-case). Anything else is refused.
STEP9_CHIP_LABELS = ("F2&F3", "international")


def source_chip_label(source):
    """The label the OM shows on the applied chip for this Source."""
    return SOURCE_CHIP_LABELS.get(source, source)
FORBIDDEN = ("delete", "move", "rule", "ship", "update", "create", "edit", "upload", "label", "save",
             "accept", "cancel", "download", "print", "logout", "signout", "settings", "resolve")
# Country names exactly as order rows display them (seen live, plus the booking document's list).
COUNTRIES = ("United Kingdom", "United States", "Belgium", "Netherlands", "France", "Germany", "Canada",
             "Puerto Rico", "Italy", "Ireland", "Sweden", "Switzerland", "Malta")
_ORDER_LINK = re.compile(r"/order/(\d{7})")
_TABS = re.compile(r"New\s+(\d+)\s+Queue\s+(\d+)\s+In Progress\s+(\d+)\s+Packing\s+(\d+)\s+Hold\s+(\d+)"
                   r"\s+Don[’']t send\s+(\d+)")
_SHOWING = re.compile(r"Showing\s+(\d+)\s+orders?")
_CREATED = re.compile(r"Created At:\s*([A-Z][a-z]{2}) (\d{1,2}), (\d{4}), (\d{1,2}):(\d{2}) (AM|PM)")
_FLAG = re.compile(r"(Book from (?:CA|DE|FR|NL|UK|US))\b")
_DATETIME = re.compile(r"(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})")
_MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


class ReaderError(Exception):
    """Anything unexpected. Stop; a person decides. Never retried."""


# Queue class on the real tab element -> queue name.
_TAB_CLASS = {"new": "New", "queue": "Queue", "in-progress": "In Progress", "booking": "Packing",
              "hold": "Hold", "nosend": "Don't send", "dispatched": "Dispatched"}


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.order_ids = [], []
        self.events = []                # ("rowstart",) ("rowend",) ("link", id, text) ("text", chunk), outside the pager
        self.page_items = []            # (text, active) for each item of a `pagination` list
        self.pagers = []                # the same items, one list per `ul.pagination` (the real OM shows two on a long queue)
        self.active_tabs = []           # queue names of `tap` elements carrying class "active"
        self.chips = []                 # active-filter chips: {"label", "color"} (span.alert.select with a remove icon)
        self.selected = []              # labels of filter-panel options carrying class "selected"
        self.button_titles = []         # titles of every button (the filter panel's buttons are told apart by title)
        self._chip = None
        self._sel = None
        self._skip = 0
        self._pag = 0
        self._li = None
        self._link = None
        self._row_li = 0                # <li> depth while inside a li.row.list container (0 = outside any row)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "ul" and ("pagination" in cls or self._pag):
            if self._pag == 0:
                self.pagers.append([])
            self._pag += 1
        elif tag == "li" and self._pag:
            self._li = {"active": "active" in cls, "text": ""}
        elif tag == "li" and (("row" in cls and "list" in cls) or self._row_li):
            if self._row_li == 0:
                self.events.append(("rowstart",))
            self._row_li += 1
        elif tag == "a" and _ORDER_LINK.fullmatch(a.get("href") or ""):
            i = _ORDER_LINK.fullmatch(a["href"]).group(1)
            self.order_ids.append(i)
            self._link = {"id": i, "text": ""}
        if self._row_li:                                           # state markers inside an order row (seen live, read-only)
            title = a.get("title") or ""
            if "om-label-pdf" in cls or title.startswith("Label from ") or title == "Download the label (PDF)":
                self.events.append(("mark", "label"))
            if title == "The channel has this order as shipped":
                self.events.append(("mark", "shipped_channel"))
        if "tap" in cls and "active" in cls:
            self.active_tabs.append(next((_TAB_CLASS[c] for c in cls if c in _TAB_CLASS), "?"))
        if tag == "button" and a.get("title"):
            self.button_titles.append(a["title"])
        if self._chip is not None:
            if tag == "span":
                self._chip["depth"] += 1
            elif tag == "i" and "glyphicon-remove" in cls:
                self._chip["remove"] = True
        elif tag == "span" and "alert" in cls and "select" in cls:
            self._chip = {"label": "", "remove": False, "depth": 1,
                          "color": next((c for c in cls if c.startswith("alert-")), "")}
        if tag in ("div", "span") and "ptb-1-custom" in cls and "selected" in cls:
            self._sel = {"label": ""}

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag == "ul" and self._pag:
            self._pag -= 1
        elif tag == "li" and self._li is not None:
            self.page_items.append((self._li["text"].strip(), self._li["active"]))
            self.pagers[-1].append((self._li["text"].strip(), self._li["active"]))
            self._li = None
        elif tag == "li" and self._row_li:
            self._row_li -= 1
            if self._row_li == 0:
                self.events.append(("rowend",))
        elif tag == "a" and self._link is not None:
            self.events.append(("link", self._link["id"], self._link["text"].strip()))
            self._link = None
        if tag == "span" and self._chip is not None:
            self._chip["depth"] -= 1
            if self._chip["depth"] == 0:
                if self._chip["remove"]:
                    self.chips.append({"label": self._chip["label"].strip(), "color": self._chip["color"]})
                self._chip = None
        if tag in ("div", "span") and self._sel is not None:
            self.selected.append(self._sel["label"].strip())
            self._sel = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._li is not None:
            self._li["text"] += data
        if self._link is not None:
            self._link["text"] += data
        if self._chip is not None:
            self._chip["label"] += data
        if self._sel is not None:
            self._sel["label"] += data
        chunk = data.strip()
        if chunk:
            self.text.append(chunk)
            if self._link is None and not self._pag:
                self.events.append(("text", chunk))


def looks_like_sign_in(html):
    return isinstance(html, str) and ("Welcome Back" in html or "Sign in to continue" in html)


def is_loading(html):
    """The spinner state seen live: 'Processing...' with the tab strip but no 'Showing n orders'."""
    if not isinstance(html, str):
        return False
    text = re.sub(r"<[^>]+>", " ", html)
    if "Processing" in html and not _SHOWING.search(text):
        return True
    return is_skeleton(html)


SKELETON_MAX = 20000      # seen live 2026-12-31/2027-01-01: the empty shell shown while a big queue renders is ~1.6 KB


def is_skeleton(html):
    """The empty page shell the OM shows for a moment while a queue renders (seen live: ~1.6 KB, no tab strip, no 'Showing').
    It counts as LOADING, so the bounded polling waits for it. A sign-in page is never a skeleton, and a big page that merely lacks
    the list structure is not either: that still fails closed. If it never fills in, the poll cap stops the run."""
    if not isinstance(html, str) or not html.strip() or looks_like_sign_in(html) or len(html) > SKELETON_MAX:
        return False
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", html)))
    return _TABS.search(text) is None and _SHOWING.search(text) is None


# What a row shows about the order's state. ONLY what was proven on the real OM (In Progress, 17 rows, 2026-12-31). A state with no
# proof stays None = UNKNOWN, and the cancellation planner sends UNKNOWN to a person. A missing badge is never proof of the opposite.
#   labelled  True  = the label icon / "Label from <carrier>" title is on the row. Unlabelled rows were never seen (Not labelled was 0),
#                     so there is no marker for it: None.
#   shipped   True  = the "Shipped to channel" tag. Absent = None (a missing badge is not proof of "not shipped").
#   merged    True  = the "Multi Line" text (the OM's own order_merge value 'multi_line'). The "zzzmerge_order" flag chip has no explanation
#                     in the OM's script or flag configuration: it proves nothing either way, so it gives None. No single-line marker
#                     is known: None.
#   cancelled None always: no cancelled marker was ever seen (Don't send was empty; the order page shows no status).
_MERGE_TEXT = ("Multi Line",)


def _states(chunks, marks):
    return {"labelled": True if "label" in marks else None,
            "shipped": True if "shipped_channel" in marks else None,
            "merged": True if any(c in _MERGE_TEXT for c in chunks) else None,
            "cancelled": None}


def _rows(events):
    """One row per `li.row.list` container. Each must hold exactly one order link; text outside any row (tab strip,
    footer) is ignored. Several or no value stays unknown, never guessed."""
    rows, cur = [], None
    for ev in events:
        if ev[0] == "rowstart":
            cur = {"id": None, "number": "", "chunks": [], "links": 0, "marks": set()}
            rows.append(cur)
        elif ev[0] == "rowend":
            cur = None
        elif cur is None:
            continue
        elif ev[0] == "mark":
            cur["marks"].add(ev[1])
        elif ev[0] == "link":
            cur["links"] += 1
            cur["id"], cur["number"] = ev[1], ev[2]
        else:
            cur["chunks"].append(ev[1])
    out = []
    for r in rows:
        if r["links"] != 1:
            raise ReaderError("a row holds %d order links, expected exactly 1" % r["links"])
        countries = sorted({c for c in r["chunks"] if c in COUNTRIES})        # the same country appears twice in a row
        flags = sorted({m.group(1) for c in r["chunks"] for m in [_FLAG.match(c)] if m})
        date = time = None
        for c in r["chunks"]:
            m = _DATETIME.fullmatch(c)
            if m and date is None:
                date, time = m.group(1), m.group(2)
        out.append({"id": r["id"], "number": r["number"],
                    "country": countries[0] if len(countries) == 1 else None,    # none or conflicting: unknown
                    "country_conflict": len(countries) > 1,
                    "flag": flags[0] if len(flags) == 1 else None,               # none or several: unknown
                    "flags": flags, "order_date": date, "order_time": time,
                    "date_suspect": bool(date) and int(date[:4]) < 2000,
                    **_states(r["chunks"], r["marks"])})        # e.g. year 0026 seen on an Avasam order
    return out


def parse_list_page(html):
    """One rendered list page -> badges, 'Showing' count, ACTIVE page, pager numbers shown, active tab, rows.
    The pager is a sliding window, so no page total is derived from it."""
    if not isinstance(html, str) or not html.strip():
        raise ReaderError("empty page")
    if looks_like_sign_in(html):
        raise ReaderError("sign-in page: stop; a person must sign in")
    p = _Page()
    p.feed(html)
    p.close()
    text = re.sub(r"\s+", " ", " ".join(p.text))
    t = _TABS.search(text)
    if not t:
        raise ReaderError("tab counts not found: the page is not the expected list")
    badges = dict(zip(REQUIRED_QUEUES, (int(x) for x in t.groups())))
    s = _SHOWING.search(text)
    if not s:
        raise ReaderError("'Showing n orders' not found")
    pager_nums = [[(int(x), act) for x, act in pg if x.isdigit()] for pg in p.pagers]
    if len({tuple(pg) for pg in pager_nums if pg}) > 1:
        raise ReaderError("the page shows two pagers that disagree")
    nums = next((pg for pg in pager_nums if pg), [])                     # a long queue shows the same pager twice (seen live)
    if not nums:
        page, shown = 1, []
    else:
        active = [n for n, act in nums if act]
        if len(active) != 1:
            raise ReaderError("cannot tell which page is current")
        page, shown = active[0], [n for n, _ in nums]
    if len(p.active_tabs) > 1:
        raise ReaderError("more than one tab is marked active")
    rows = _rows(p.events)
    if [r["id"] for r in rows] != p.order_ids:
        raise ReaderError("order links found outside the expected row structure (%d links, %d rows)"
                          % (len(p.order_ids), len(rows)))
    return {"badges": badges, "showing": int(s.group(1)), "page": page, "pager": shown, "ids": p.order_ids,
            "active_tab": p.active_tabs[0] if p.active_tabs else None, "rows": rows, "chips": p.chips}


def parse_filter_panel(html):
    """The open filter panel -> the labels of the options marked selected, and the titles of its buttons."""
    if not isinstance(html, str) or not html.strip():
        raise ReaderError("empty page")
    if looks_like_sign_in(html):
        raise ReaderError("sign-in page: stop; a person must sign in")
    p = _Page()
    p.feed(html)
    p.close()
    if "Apply Filter" not in p.button_titles or "Cancel" not in p.button_titles:
        raise ReaderError("the filter panel is not open (its Apply Filter and Cancel buttons are missing)")
    return {"selected": p.selected, "buttons": p.button_titles}


def parse_created_at(html):
    """An order detail page -> its OM 'Created At' as a naive ISO time (minute precision)."""
    if not isinstance(html, str) or not html.strip():
        raise ReaderError("empty page")
    if looks_like_sign_in(html):
        raise ReaderError("sign-in page: stop; a person must sign in")
    p = _Page()
    p.feed(html)
    p.close()
    found = _CREATED.findall(re.sub(r"\s+", " ", " ".join(p.text)))
    if len(found) != 1:
        raise ReaderError("'Created At' must appear exactly once (found %d)" % len(found))
    mon, day, year, hour, minute, ap = found[0]
    if mon not in _MONTHS or not 1 <= int(hour) <= 12 or int(minute) > 59:
        raise ReaderError("'Created At' is not a valid time")
    h = int(hour) % 12 + (12 if ap == "PM" else 0)
    try:
        return datetime(int(year), _MONTHS[mon], int(day), h, int(minute)).isoformat()
    except ValueError:
        raise ReaderError("'Created At' is not a valid date")


class OMReader:
    """Reads through one gate. `clock()` returns a naive OM local datetime; `sleep(seconds)` is injected."""

    ACTIONS = ("open_list", "goto_page", "open_order", "current", "open_filter_panel", "select_source",
               "apply_filter", "clear_filters", "close_filter_panel")

    def __init__(self, transport, clock, sleep, queue_paths=None, delay=2.0, poll_delay=1.0, max_polls=6,
                 max_total_polls=400, max_requests=200, max_detail_reads=25, value_probe=None):
        if not all(callable(getattr(transport, a, None)) for a in self.ACTIONS):
            raise ReaderError("transport must offer exactly the view actions %s" % (self.ACTIONS,))
        self.transport, self.clock, self.sleep = transport, clock, sleep
        self.queue_paths = dict(QUEUE_PATHS if queue_paths is None else queue_paths)
        self.delay, self.poll_delay, self.max_polls = delay, poll_delay, max_polls
        self.max_total_polls, self.max_requests, self.max_detail_reads = max_total_polls, max_requests, max_detail_reads
        self.value_probe = value_probe    # optional person-supplied read of the page's internal `sources` value (the driver cannot script the page)
        self.requests = []                # every action, for audit
        self.polls = 0
        self.tab_checks_skipped = 0       # pages whose active tab could not be read
        self._details = 0
        self._open = None                 # the list path currently shown
        self._shown = False
        self._prev = None                 # (queue, page, ids) of the last settled page
        self._filter = None               # None | "panel" | ("selected", source) | ("applied", source)
        self._chips_expected = None       # the exact chip list every list page must show while a filter is applied

    # ---------------------------------------------------------------- the gate
    def _check(self, action, arg):
        if action == "open_list":
            ok = isinstance(arg, str) and arg in {p for p in self.queue_paths.values() if p} \
                and "://" not in arg and not any(w in arg.lower() for w in FORBIDDEN)
        elif action == "goto_page":
            ok = self._open is not None and isinstance(arg, int) and not isinstance(arg, bool) and 2 <= arg <= MAX_PAGE
        elif action == "open_order":
            ok = isinstance(arg, str) and re.fullmatch(r"\d{7}", arg) is not None
        elif action == "current":
            ok = self._shown and arg is None
        elif action == "open_filter_panel":
            ok = self._open is not None and arg is None and self._filter is None
        elif action == "select_source":
            ok = isinstance(arg, str) and (
                (self._filter == "panel" and (arg in FILTER_SOURCES or arg == STEP9_VIEW_OPTIONS[0]))
                or (isinstance(self._filter, tuple) and self._filter[0] == "selected" and self._filter[1] == STEP9_VIEW_OPTIONS[0]
                    and arg == STEP9_VIEW_OPTIONS[1]))                      # the second of the two Step 9 options only
        elif action == "apply_filter":
            ok = isinstance(self._filter, tuple) and self._filter[0] == "selected" and arg is None
        elif action == "clear_filters":
            ok = isinstance(self._filter, tuple) and self._filter[0] == "applied" and arg is None
        elif action == "close_filter_panel":
            ok = (self._filter == "panel" or (isinstance(self._filter, tuple) and self._filter[0] == "selected")) and arg is None
        else:
            ok = False
        if not ok:
            raise ReaderError("action refused by the read-only gate")

    def _do(self, action, arg):
        self._check(action, arg)
        if len(self.requests) >= self.max_requests:
            raise ReaderError("request cap reached (%d)" % self.max_requests)
        if self.requests:
            self.sleep(self.delay)
        self.requests.append((action, arg))
        if action == "open_list":
            self._open = arg
        self._shown = True
        html = getattr(self.transport, action)(arg) if arg is not None else getattr(self.transport, action)()
        if looks_like_sign_in(html):
            raise ReaderError("sign-in page: stop; a person must sign in")
        return html

    def _poll(self):
        self._check("current", None)
        if self.polls >= self.max_total_polls:
            raise ReaderError("poll cap reached (%d)" % self.max_total_polls)
        self.polls += 1
        self.sleep(self.poll_delay)
        html = self.transport.current()
        if looks_like_sign_in(html):
            raise ReaderError("sign-in page: stop; a person must sign in")
        return html

    def _plausible(self, seen, queue, expect_page):
        """Is this the page we asked for, or still the old one? Content must fit the queue and page requested."""
        if seen["page"] != expect_page:
            return False
        if seen["active_tab"] not in (None, queue):
            return False                                           # the tab strip still marks another queue
        if self._chips_expected is not None and [c["label"] for c in seen["chips"]] != self._chips_expected:
            return False                                           # the filter is not (or no longer) the one asked for
        badge = seen["badges"][queue]
        if seen["showing"] != min(PAGE_SIZE, max(0, badge - PAGE_SIZE * (expect_page - 1))):
            return False                                           # the row count does not fit this queue's count
        prev = getattr(self, "_prev", None)
        if prev is not None and prev[0] != queue and seen["ids"] and tuple(seen["ids"]) == prev[2]:
            return False                                           # the previous queue's page, not this one
        return True

    def _settle_list(self, html, queue, expect_page):
        """Wait until the rendered list is not loading, is the page asked for (not a stale one), and two reads in a
        row agree."""
        last, seen = None, None
        for attempt in range(self.max_polls + 1):
            if not is_loading(html):
                try:
                    seen = parse_list_page(html)
                except ReaderError as e:
                    # the real OM shows a pager with no active page for an instant after a tab or page change (seen 2026-12-31)
                    if "cannot tell which page is current" in str(e) and attempt < self.max_polls:
                        last = None
                        html = self._poll()
                        continue
                    raise
                fp = (seen["page"], tuple(seen["ids"]), seen["badges"][queue], seen["showing"], seen["active_tab"])
                if self._plausible(seen, queue, expect_page):
                    if fp == last:
                        self._prev = (queue, expect_page, tuple(seen["ids"]))
                        return seen
                    last = fp
                else:
                    last = None
            else:
                last = None
            if attempt == self.max_polls:
                break
            html = self._poll()
        if seen is not None and seen["page"] != expect_page:
            raise ReaderError("%s: asked for page %d, the pager shows page %d" % (queue, expect_page, seen["page"]))
        if seen is not None and seen["active_tab"] not in (None, queue):
            raise ReaderError("the tab shown is '%s', expected '%s'" % (seen["active_tab"], queue))
        if seen is not None and self._chips_expected is not None and [c["label"] for c in seen["chips"]] != self._chips_expected:
            raise ReaderError("the active filters are %s, expected %s" % ([c["label"] for c in seen["chips"]], self._chips_expected))
        raise ReaderError("%s: the page did not finish loading and settle" % queue)

    # ---------------------------------------------------------------- queues
    def _require_paths(self):
        missing = [q for q in REQUIRED_QUEUES if not self.queue_paths.get(q)]
        if missing:
            raise ReaderError("list path not verified for: %s" % ", ".join(missing))

    def _read_pages(self, queue):
        """Every page of one queue, parsed and cross-checked -> (badge, need, [page dicts])."""
        path = self.queue_paths.get(queue)
        if not path:
            raise ReaderError("list path not verified for %s" % queue)
        first = self._settle_list(self._do("open_list", path), queue, 1)
        self._tab_check(first, queue)
        badge = first["badges"][queue]
        need = max(1, math.ceil(badge / PAGE_SIZE))      # the pager is a sliding window: the count decides
        pages = [self._checked(first)]
        for n in range(2, need + 1):
            nxt = self._settle_list(self._do("goto_page", n), queue, n)
            self._tab_check(nxt, queue)
            if nxt["badges"][queue] != badge:
                raise ReaderError("%s: displayed count changed while reading (%d to %d)" % (queue, badge, nxt["badges"][queue]))
            pages.append(self._checked(nxt))
        return badge, need, pages

    def _tab_check(self, p, queue):
        if p["active_tab"] is None:
            self.tab_checks_skipped += 1
        elif p["active_tab"] != queue:
            raise ReaderError("the tab shown is '%s', expected '%s'" % (p["active_tab"], queue))

    @staticmethod
    def _checked(p):
        if p["showing"] != len(p["ids"]) or len(p["rows"]) != len(p["ids"]):
            raise ReaderError("page %d: 'Showing %d' but %d order links read" % (p["page"], p["showing"], len(p["ids"])))
        return p

    def read_queue(self, queue):
        """One queue, every page -> {"badge", "pages": [...]} in the shape `baseline_capture` validates."""
        badge, need, pages = self._read_pages(queue)
        return {"badge": badge, "pages": [{"page": p["page"], "pages_total": need, "showing": p["showing"],
                                           "hrefs": ["/order/%s" % i for i in p["ids"]]} for p in pages]}

    def read_rows(self, queue):
        """One queue, every page -> (badge, rows). Each row: id, number, country, flag, flags, order date/time,
        status (= the queue). The total must equal the displayed count."""
        badge, _, pages = self._read_pages(queue)
        rows = [dict(r, status=queue) for p in pages for r in p["rows"]]
        if len(rows) != badge:
            raise ReaderError("%s: %d rows read but the count says %d" % (queue, len(rows), badge))
        return badge, rows

    # ---------------------------------------------------------------- the Source filter (a view change, never saved)
    def apply_source_filter(self, source, queue):
        """Apply ONE Source filter on `queue`'s list and VERIFY it from the page: the option shows as selected, and
        the active chips are exactly [source] with the Source chip colour. Any surprise closes or clears the filter and
        raises. Needs a list to be open on `queue`. Never saves anything."""
        if source not in FILTER_SOURCES:
            raise ReaderError("source not allowed for filtering")
        if self._filter is not None or self._chips_expected is not None:
            raise ReaderError("a filter is already in progress; clear it first")
        first = self._settle_list(self._do("open_list", self.queue_paths[queue]), queue, 1)
        if first["chips"]:
            raise ReaderError("a filter is already active on the page; a person must clear it first")   # never wipe a person's view
        try:
            html = self._do("open_filter_panel", None)
            self._filter = "panel"                                   # the state only advances after the action happened
            stale = parse_filter_panel(html)["selected"]
            if stale:                                                # the OM keeps a selection after Clear All (seen live 2026-12-31)
                raise ReaderError("the filter panel already shows %s selected (stale selection); nothing was clicked" % stale)
            html = self._do("select_source", source)
            self._filter = ("selected", source)
            panel = parse_filter_panel(html)
            if panel["selected"] != [source]:
                raise ReaderError("the panel shows %s selected, expected only %s" % (panel["selected"], [source]))
            html = self._do("apply_filter", None)
            self._filter = ("applied", source)
            label = source_chip_label(source)
            self._chips_expected = [label]
            seen = self._settle_list(html, queue, 1)
            if [(c["label"], c["color"]) for c in seen["chips"]] != [(label, "alert-primary")]:
                raise ReaderError("the active filter chip is not the Source chip for %s" % source)
            wanted = SOURCE_INTERNAL_VALUES.get(source)
            if wanted is not None and self.value_probe is not None and self.value_probe() != wanted:
                raise ReaderError("the filter's internal value is not %s" % wanted)
        except Exception:
            self._abort_filter(queue)
            raise

    def apply_step9_view_filters(self, queue):
        """Step 9, VIEW ONLY: select Warehouses = F2&F3 and Shipping Methods = International, apply, and verify from the
        page that exactly those two chips show. Any surprise closes or clears the filter and raises. Saves nothing."""
        if self._filter is not None or self._chips_expected is not None:
            raise ReaderError("a filter is already in progress; clear it first")
        first = self._settle_list(self._do("open_list", self.queue_paths[queue]), queue, 1)
        if first["chips"]:
            raise ReaderError("a filter is already active on the page; a person must clear it first")
        a, b = STEP9_VIEW_OPTIONS
        try:
            html = self._do("open_filter_panel", None)
            self._filter = "panel"
            stale = parse_filter_panel(html)["selected"]
            if stale:
                raise ReaderError("the filter panel already shows %s selected (stale selection); nothing was clicked" % stale)
            html = self._do("select_source", a)
            self._filter = ("selected", a)
            if parse_filter_panel(html)["selected"] != [a]:
                raise ReaderError("the panel does not show exactly %s selected" % a)
            html = self._do("select_source", b)
            self._filter = ("selected", STEP9_VIEW_OPTIONS)
            if sorted(parse_filter_panel(html)["selected"]) != sorted([a, b]):
                raise ReaderError("the panel does not show exactly %s selected" % [a, b])
            html = self._do("apply_filter", None)
            self._filter = ("applied", STEP9_VIEW_OPTIONS)
            self._chips_expected = None                              # chip labels for these options are checked just below
            seen = self._settle_list_any_chips(html, queue)
            labels = sorted(c["label"] for c in seen["chips"])
            if labels != sorted(STEP9_CHIP_LABELS):
                raise ReaderError("the active chips are %s, expected %s" % (labels, sorted(STEP9_CHIP_LABELS)))
            self._chips_expected = [c["label"] for c in seen["chips"]]
        except Exception:
            self._abort_filter(queue)
            raise

    def _settle_list_any_chips(self, html, queue):
        self._chips_expected = None
        for _ in range(self.max_polls + 1):                          # the chips appear a moment after Apply
            seen = self._settle_list(html, queue, 1)
            if len(seen["chips"]) >= len(STEP9_CHIP_LABELS):
                return seen
            html = self._poll()
        return seen

    def _abort_filter(self, queue):
        """Best effort to leave the view as found. Never hides the original error. The state is reset ONLY when the
        panel was closed or Clear All was verified; otherwise the reader stays 'dirty' and refuses a new filter."""
        try:
            if self._filter == "panel" or (isinstance(self._filter, tuple) and self._filter[0] == "selected"):
                self._do("close_filter_panel", None)
                self._filter = None
                self._chips_expected = None
            elif isinstance(self._filter, tuple) and self._filter[0] == "applied":
                self.clear_filters(queue)
        except Exception:
            pass

    def clear_filters(self, queue):
        """Press Clear All and verify: no chip is left. If that cannot be verified the reader keeps the 'applied'
        state (the view may still be filtered), so a retry is possible and a new filter is refused."""
        if not (isinstance(self._filter, tuple) and self._filter[0] == "applied"):
            raise ReaderError("no applied filter to clear")
        source = self._filter[1]
        restore = list(self._chips_expected) if (source == STEP9_VIEW_OPTIONS and self._chips_expected) else None
        try:                                                    # nothing filtered (it never took, or was lost): already clean
            html = self._poll()
            if not is_loading(html) and not parse_list_page(html)["chips"]:
                self._filter = None
                self._chips_expected = None
                return
        except ReaderError:
            pass
        self._chips_expected = []
        try:
            seen = self._settle_list(self._do("clear_filters", None), queue, 1)
            if seen["chips"]:
                raise ReaderError("a filter chip is still showing after Clear All")
        except Exception:
            if source == STEP9_VIEW_OPTIONS:                    # a view filter: keep the verified chip labels, never a tuple
                self._chips_expected = restore if restore is not None else list(STEP9_CHIP_LABELS)
            else:
                self._chips_expected = [source_chip_label(source)]
            raise
        self._filter = None
        self._chips_expected = None

    def read_all_rows(self, queues=REQUIRED_QUEUES):
        """Rows of several queues, each read page by page -> {queue: (badge, rows)}. Read-only."""
        if any(q not in REQUIRED_QUEUES for q in queues):
            raise ReaderError("unknown queue requested")
        self._require_paths()
        return {q: self.read_rows(q) for q in queues}

    def read_pass(self):
        """All six queues, once -> a pass for `baseline_capture.build_baseline_from_passes`."""
        self._require_paths()
        start = self.clock().isoformat(timespec="seconds")
        queues = {q: self.read_queue(q) for q in REQUIRED_QUEUES}
        return {"captured_from": start, "captured_to": self.clock().isoformat(timespec="seconds"), "queues": queues}

    def read_two_passes(self):
        first = self.read_pass()
        return first, self.read_pass()

    # ---------------------------------------------------------------- planner snapshots
    def snapshot_for(self, step, declared_source_filter=None, uploaded_refs=None, activation=None, apply_source=None):
        """A snapshot for the Step 2, 4 or 5 planner, built from the rendered rows. Row attributes the page shows
        (country, booking flag) are filled in; `source` is NOT on the row, so it is only set through
        `declared_source_filter`, which a person attests after applying the OM filter. Without it nothing is
        planned. With `activation`, candidates also get `created_at` (their detail view is opened)."""
        if step not in STEPS:
            raise ReaderError("only steps 2, 4 and 5 have planner snapshots")
        queue, count_key, id_key, status = STEPS[step]
        if apply_source is not None:
            if declared_source_filter is not None:
                raise ReaderError("give either a declared source filter or one to apply, not both")
            self.apply_source_filter(apply_source, queue)
            try:
                started = self.clock().isoformat(timespec="seconds")
                badge, rows = self.read_rows(queue)
            except Exception:
                self._abort_filter(queue)                      # best effort; the original error is what is reported
                raise
            self.clear_filters(queue)                          # success: Clear All must be verified, not assumed
            declared_source_filter = apply_source              # now verified from the page, not just attested
        else:
            started = self.clock().isoformat(timespec="seconds")
            badge, rows = self.read_rows(queue)
        orders = [{id_key: r["id"], "status": status, "country": r["country"], "flag": r["flag"]} for r in rows]
        if activation is not None:
            if step == 2:                       # Step 2 can only ever move UK/DE/FR/NL orders: do not open the others' detail pages
                eligible = [o for o in orders if o["country"] in STEP2_COUNTRIES]
                enriched = {o[id_key]: o for o in self.with_created_at(eligible, activation, key=id_key)}
                orders = [enriched.get(o[id_key], o) for o in orders]
            else:
                orders = self.with_created_at(orders, activation, key=id_key)
        snap = {"page_state": "queue", count_key: badge, "orders": orders, "captured_at": started, "page_limit": PAGE_SIZE}
        if declared_source_filter is not None:
            snap["om_source_filter"] = declared_source_filter
        if step == 5:
            snap["uploaded_refs"] = list(uploaded_refs or [])
        if activation is not None:
            snap["activation"] = activation
        return snap

    # ---------------------------------------------------------------- one order's Created At
    def read_created_at(self, internal_id):
        if not isinstance(internal_id, str) or not re.fullmatch(r"\d{7}", internal_id):
            raise ReaderError("not a 7-digit internal order id")
        if self._details >= self.max_detail_reads:
            raise ReaderError("order detail read cap reached (%d)" % self.max_detail_reads)
        self._details += 1
        html = self._do("open_order", internal_id)
        for attempt in range(self.max_polls + 1):
            # The real OM opens an order tab on an empty skeleton first (no spinner text), so "not loaded" means: no 'Created At'
            # yet and not a sign-in page. Only then is it polled again; a page that never shows it still fails closed below.
            if isinstance(html, str) and ("Created At" in html or looks_like_sign_in(html)):
                return parse_created_at(html)
            if attempt == self.max_polls:
                break
            html = self._poll()
        raise ReaderError("the order page did not finish loading")

    def candidates(self, refs, activation):
        """The only refs worth a detail read: not in the baseline, not handled, above the high-water mark.
        Historical orders are never opened."""
        base, done = set(activation.get("baseline_refs", [])), set(activation.get("handled_refs", []))
        mx = activation.get("max_id")
        out = []
        for r in refs:
            if r in base or r in done or (mx is not None and isinstance(r, str) and r.isdigit() and int(r) <= mx):
                continue
            out.append(r)
        return out

    def with_created_at(self, orders, activation, key="ref"):
        """Copies of the orders; each candidate gets `created_at` from its detail page. Others untouched."""
        want = set(self.candidates([o.get(key) for o in orders], activation))
        out = []
        for o in orders:
            c = dict(o)
            if o.get(key) in want and "created_at" not in c:
                c["created_at"] = self.read_created_at(o[key])
            out.append(c)
        return out


def main(argv):
    print("om_reader.py has no command line: it is a library. No live transport is built "
          "(LIVE_TRANSPORT_BUILT = %s)." % LIVE_TRANSPORT_BUILT)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
