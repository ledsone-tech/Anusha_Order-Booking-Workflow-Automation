"""Tests for the rendered-page OM reader against a MOCK BROWSER that behaves like the live OM did when observed:
tabs and pager switch by script (a "Processing..." spinner first, stale content possible), the pager is a sliding
window of 4 numbers, pages hold 50 orders, order links are /order/<7 digits>, rows carry country / booking-flag /
date text. Its markup mirrors the REAL OM structure verified read-only on 2026-12-30 (tab strip `listing-tap`,
`VuePagination`, `li.row.list` rows, `om-showing`, `li.mb-1` Created At). Fake ids and fake names only (never real
customer data). No network, no real browser, no live OM."""
import math
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import activation_store as st  # noqa: E402
import baseline_capture as cap  # noqa: E402
import om_reader as rd  # noqa: E402
import step02_plan as s2  # noqa: E402
import step04_plan as s4  # noqa: E402
import step05_plan as s5  # noqa: E402

NAMES = ["New", "Queue", "In Progress", "Packing", "Hold", "Don't send"]
VERIFIED = {"New": "/", "Queue": "/queue", "In Progress": "/inprogress", "Packing": "/booking",
            "Hold": "/hold", "Don't send": "/nosend"}
CYCLE = ["Germany", "United Kingdom", "France", "Netherlands", "Italy"]
FLAG_FOR = {"Germany": "Book from DE", "United Kingdom": "Book from UK", "France": "Book from FR",
            "Netherlands": "Book from NL", "Italy": "Book from DE"}              # Italian orders carry DE (seen live)
NOW = datetime(2026, 12, 30, 10, 20, 0)
FAKE_NAME = "Zz Fakename"                                                         # obviously fake, on purpose
TABCLS = {"New": "new", "Queue": "queue", "In Progress": "in-progress", "Packing": "booking",
          "Hold": "hold", "Don't send": "nosend"}


def base_ids():
    r = lambda a, n: [str(a + i) for i in range(n)]  # noqa: E731
    return {"New": r(9100500, 57), "Queue": r(9100400, 34), "In Progress": r(9100100, 122),
            "Packing": r(9200000, 446), "Hold": r(9100001, 1), "Don't send": []}


class MockBrowser:
    """A rendered OM page. Tabs and pager change the DOM by 'script': after an action the DOM may show a spinner
    (or stale content) for `load_polls` re-reads before the new content appears."""

    def __init__(self, queues=None, meta=None, details=None, load_polls=0, stale=False, active_tab="correct"):
        self.queues = queues or base_ids()
        self.meta = meta or {}
        self.details = details or {}
        self.load_polls, self.stale, self.active_tab = load_polls, stale, active_tab
        self.asked, self.polls, self.hooks = [], 0, []
        self.sign_in_after_actions = None
        self.sign_in_after_polls = None
        self.stuck_on_page_1 = False
        self.target, self.shown, self.pending, self.last_html, self.mode, self.order = None, None, 0, None, "list", None
        self.filter, self.panel, self.selected = None, False, None        # the Source filter (a view setting)
        self.pager_window = 4                                              # numbers shown by the sliding pager
        self.ignore_apply = self.select_wrong = self.clear_fails = False
        self.lose_filter_on_page, self.chip_html, self.chip_sticky = None, None, False
        self.stale_selected = None                                         # a selection the panel keeps after Clear All

    def ids(self, queue):
        if self.filter is None:
            return self.queues[queue]
        return [i for i in self.queues[queue] if self.meta.get(i, {}).get("source") == self.filter]

    def chips(self):
        if self.chip_html is not None and self.chip_sticky:         # a wrong chip that appears only after Apply
            return self.chip_html
        pills = "<span class='badge bg-warning'>Label error</span><span class='alert alert-warning small'>No remove icon</span>"
        if not self.filter:
            return "<div>%s</div>" % pills
        return ("<div class='d-flex flex-wrap mb-1 mt-2'>%s<span class='alert alert-primary p-1 rounded-1 me-2 mb-1 small select'>%s "
                "<i class='glyphicon glyphicon-remove'></i></span> <span class='small text-decoration-underline text-primary pt-2 select'>"
                "Clear All</span></div>" % (pills, "" if self.filter == "WITHOUT REPLACEMENT" else self.filter))   # U24: the real OM shows no label for it

    def render_panel(self):
        q, p = self.target if self.target else ("New", 1)
        opt = "<li class='col-4'><div class='border-bottom border-light ps-2 ptb-1-custom noselect text-truncate list%s'>%s</div></li>"
        sources = "".join(opt % (" selected" if self.selected == n else "", n) for n in ("AMAZON", "AVASAM", "FAIRE", "REPLACEMENT", "WITHOUT REPLACEMENT"))
        panel = ("<div class='small'><button class='btn btn-outline-success rounded-0 btn-sm' title='Save Filter'></button>"
                 "<button class='btn btn-outline-danger rounded-0 btn-sm' title='Cancel'></button>"
                 "<button class='btn btn-outline-primary rounded-0 btn-sm' title='Apply Filter'></button>"
                 "<div class='border p-2 rounded-2'><h6 class='border-bottom mb-2 pb-2 small'>Sources</h6><ul class='list-unstyled row'>%s</ul></div>"
                 "<div class='border p-2 rounded-2'><h6 class='border-bottom mb-2 pb-2 small'>Channels</h6><ul class='list-unstyled row'>%s</ul></div></div>"
                 % (sources, opt % ("", "AVASAM")))
        return self.render(q, p).replace("</body>", panel + "</body>")

    # ----- rendering
    def attrs(self, i):
        m = self.meta.get(i, {})
        country = m.get("country", CYCLE[int(i) % 5])
        return {"country": country, "flags": m.get("flags", [FLAG_FOR.get(country)] if FLAG_FOR.get(country) else []),
                "number": m.get("number", "NO-%s" % i), "date": m.get("date", "2026-12-30"), "time": m.get("time", "09:21:23")}

    def tabs(self, queue):
        out = []
        for n in NAMES:
            on = {"correct": n == queue, "wrong": n == NAMES[(NAMES.index(queue) + 1) % 6], "none": False,
                  "two": n in (queue, NAMES[(NAMES.index(queue) + 1) % 6])}[self.active_tab]
            out.append("<div class='col pt-3 pb-3 tap %s fw-bold fs-6%s'>%s <span class='badge bg-secondary rounded-pill'>%d</span></div>"
                       % (TABCLS[n], " active" if on else "", n, len(self.ids(n))))
        return ("<div class='row text-center listing-tap'>%s <div class='col pt-3 pb-3 tap dispatched fw-bold fs-6'>"
                "Dispatched <span class='badge'>1175.89k</span></div></div>" % " ".join(out))

    def spinner(self, queue):
        return "<html><body>%s<div>Processing...</div></body></html>" % self.tabs(queue or "New")

    def render(self, queue, page):
        ids = self.ids(queue)
        total = max(1, math.ceil(len(ids) / 50))
        chunk = ids[(page - 1) * 50:page * 50]
        item = "VuePagination__pagination-item page-item"
        nums = ""
        if chunk:                                        # sliding window of 4, as seen on the 446-order queue
            w = self.pager_window
            start = page if w == 1 else max(1, min(page - 1, total - w + 1))
            nums = "".join("<li class='%s%s'><a class='page-link%s'>%d</a></li>" % (
                item, " active" if k == page else "", " active" if k == page else "", k)
                for k in range(start, min(total, start + w - 1) + 1))
        first = " disabled" if page == 1 else ""
        last = " disabled" if page >= total else ""
        pag = ("<div class='VuePagination'><nav><ul class='VuePagination__pagination pagination'>"
               "<li class='%s VuePagination__pagination-item-prev-page VuePagination__pagination-item-prev-chunk%s'><a class='page-link'>&lt;&lt;</a></li>"
               "<li class='%s VuePagination__pagination-item-prev-page%s'><a class='page-link'>&lt;</a></li>%s"
               "<li class='%s VuePagination__pagination-item-next-page%s'><a class='page-link'>&gt;</a></li>"
               "<li class='%s VuePagination__pagination-item-next-page VuePagination__pagination-item-next-chunk%s'><a class='page-link'>&gt;&gt;</a></li>"
               "</ul></nav></div>" % (item, first, item, first, nums, item, last, item, last))
        rows = []
        for i in chunk:
            a = self.attrs(i)
            rows.append(
                "<li class='row pt-2 pb-2 border-bottom list'>"
                "<div class='col-4'><img alt='shopify'><a class='small' href='/order/%s'>%s</a>"
                "<span class='ms-2'>%s</span><div class='items'><a href='/product/55'>Pendant light made in Germany</a></div></div>"
                "<div class='col'><ul><li class='small'>%s</li><li class='small'>%s</li></ul></div>"
                "<div class='col-7 CustomerTip'><div class='small'>%s</div><div class='small'>%s</div></div>"
                "<div class='col-2'><span class='small'>%s %s</span></div>"
                "<span class='alert small fw-bold'>Lampshade</span>"
                "<a href='/order/%s/delete'>x</a><button class='move'>Move all to In Progress</button></li>"
                % (i, a["number"], "".join("<span class='alert small fw-bold'>%s</span><i>✖</i>" % f for f in a["flags"]),
                   a["country"], FAKE_NAME, FAKE_NAME, a["country"], a["date"], a["time"], i))
        body = "<ul class='list-group list-unstyled rounded-0 ps-3 col'>%s</ul>" % "".join(rows) if chunk \
            else "<div>No Data in %s</div>" % queue
        return ("<html><head><script>var c = 'New 1 Queue 2 In Progress 3 Packing 4 Hold 5 Don\\'t send 6';</script></head>"
                "<body>%s<button class='btn btn-primary btn-sm'>Filter</button>%s<span class='text-muted fw-bold me-3 om-showing'>Showing %d orders</span>"
                "<div class='text-end mt-3'>%s</div>%s<footer>Germany</footer></body></html>" % (self.tabs(queue), self.chips(), len(chunk), pag, body))

    # ----- the view
    def _view(self):
        if self.panel and self.mode == "list":
            return self.render_panel()
        if self.mode == "order":
            if self.pending > 0:
                return "<html><body><div>Processing...</div></body></html>"
            return self.details.get(self.order, "<html><body>no such order</body></html>")
        if self.pending > 0:
            return self.last_html if (self.stale and self.last_html) else self.spinner(self.target[0] if self.target else None)
        self.shown = self.target
        html = self.render(*self.shown)
        self.last_html = html
        return html

    def _begin(self, mode, target=None, order=None):
        self.mode, self.order, self.pending = mode, order, self.load_polls
        if target:
            self.target = target

    def _act(self, action, arg):
        self.asked.append((action, arg))
        for h in self.hooks:
            h(action, arg, self)
        if self.sign_in_after_actions is not None and len(self.asked) > self.sign_in_after_actions:
            return "<html><body><h1>Welcome Back</h1><p>Sign in to continue</p></body></html>"
        return None

    def open_list(self, path):
        early = self._act("open_list", path)
        if early:
            return early
        self._begin("list", (next(q for q, p in VERIFIED.items() if p == path), 1))
        return self._view()

    def goto_page(self, n):
        early = self._act("goto_page", n)
        if early:
            return early
        if self.lose_filter_on_page == n:
            self.filter = None                                              # the page forgot the filter
        self._begin("list", (self.target[0], 1 if self.stuck_on_page_1 else n))
        return self._view()

    def open_filter_panel(self):
        early = self._act("open_filter_panel", None)
        if early:
            return early
        self.panel, self.selected = True, self.stale_selected
        return self._view()

    def select_source(self, name):
        early = self._act("select_source", name)
        if early:
            return early
        self.selected = "AMAZON" if self.select_wrong else name
        return self._view()

    def apply_filter(self):
        early = self._act("apply_filter", None)
        if early:
            return early
        self.panel = False
        if self.chip_html is not None:
            self.chip_sticky = True
        if not self.ignore_apply:
            self.filter = self.selected
        self._begin("list", (self.target[0], 1))
        return self._view()

    def clear_filters(self):
        early = self._act("clear_filters", None)
        if early:
            return early
        if not self.clear_fails:
            self.filter = None
        self.panel, self.selected = False, None
        self._begin("list", (self.target[0], 1))
        return self._view()

    def close_filter_panel(self):
        early = self._act("close_filter_panel", None)
        if early:
            return early
        self.panel, self.selected = False, None
        return self._view()

    def open_order(self, internal_id):
        early = self._act("open_order", internal_id)
        if early:
            return early
        self._begin("order", order=internal_id)
        return self._view()

    def current(self):
        self.polls += 1
        if self.sign_in_after_polls is not None and self.polls > self.sign_in_after_polls:
            return "<html><body><h1>Welcome Back</h1></body></html>"
        if self.pending > 0:
            self.pending -= 1
        return self._view()


def detail(created="Dec 30, 2026, 10:05 AM", times=1):
    one = "<ul><li class='mb-1'><b>Created At:</b> %s</li></ul>" % created
    return "<html><body><h1>Order</h1><div class='border mb-2 p-3 bg-light'>%s</div></body></html>" % (one * times)


class Clock:
    def __init__(self, start="2026-12-30T09:40:00"):
        self.t = datetime.fromisoformat(start)

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def reader(site, **kw):
    sleeps = []
    kw.setdefault("delay", 0)
    kw.setdefault("poll_delay", 0)
    r = rd.OMReader(site, Clock(), sleeps.append, **kw)
    r.sleeps = sleeps
    return r


# =============================================================================== gate
class Gate(unittest.TestCase):
    def test_all_six_list_paths_are_verified_and_queue_names_match_the_capture(self):
        self.assertEqual(rd.QUEUE_PATHS, VERIFIED)
        self.assertEqual(rd.REQUIRED_QUEUES, cap.REQUIRED_QUEUES)

    def test_a_missing_path_refuses_before_any_action(self):
        site = MockBrowser()
        with self.assertRaises(rd.ReaderError) as ctx:
            reader(site, queue_paths=dict(VERIFIED, Queue=None)).read_pass()
        self.assertIn("Queue", str(ctx.exception))
        self.assertEqual(site.asked, [])

    def test_only_the_view_actions_with_valid_arguments_reach_the_transport(self):
        site = MockBrowser()
        r = reader(site)
        for bad in ("/order/9100001/delete", "/hold?action=move", "/inprogress?rule=run", "https://order.example.test/",
                    "//evil.example.test/", "order/9100001", "/order/123456", "/settings/store", "/product/55",
                    "/completed", "", None, 7, "/shipment", "/booking?update=1", "/nosend/resolve", "/queue?page=2"):
            with self.subTest(open_list=bad):
                with self.assertRaises(rd.ReaderError):
                    r._do("open_list", bad)
        for bad in (2, "2", True, 0, 1, 201, -3, None, 2.0):                 # no list is open yet
            with self.subTest(goto_page_before_open=bad):
                with self.assertRaises(rd.ReaderError):
                    r._do("goto_page", bad)
        for action in ("post", "click", "submit", "login", "move", "delete", "get", "open_settings", None):
            with self.subTest(action=action):
                with self.assertRaises(rd.ReaderError):
                    r._do(action, "/hold")
        for bad in ("123", "ABC1234", "12345678", None, 9300001, "930000a", " 9300001"):
            with self.subTest(open_order=bad):
                with self.assertRaises(rd.ReaderError):
                    r._do("open_order", bad)
        with self.assertRaises(rd.ReaderError):                               # current() before anything is shown
            r._poll()
        self.assertEqual(site.asked, [])
        self.assertEqual(site.polls, 0)

    def test_current_takes_no_argument(self):
        r = reader(MockBrowser())
        r._do("open_list", "/hold")
        with self.assertRaises(rd.ReaderError):
            r._do("current", "/hold")

    def test_page_numbers_are_bounded_once_a_list_is_open(self):
        r = reader(MockBrowser())
        r._do("open_list", "/booking")
        for bad in (1, 0, -1, 201, True, "3", 3.0, None):
            with self.subTest(page=bad):
                with self.assertRaises(rd.ReaderError):
                    r._do("goto_page", bad)
        r._do("goto_page", 2)

    def test_a_configured_path_that_names_a_dangerous_action_is_still_refused(self):
        site = MockBrowser()
        for bad in ("/hold/delete", "/queue/move-all", "/nosend/resolve", "/booking/rule-run", "https://order.example.test/hold"):
            with self.subTest(path=bad):
                with self.assertRaises(rd.ReaderError):
                    reader(site, queue_paths=dict(VERIFIED, Hold=bad))._do("open_list", bad)
        self.assertEqual(site.asked, [])

    def test_request_cap_and_delays(self):
        r = reader(MockBrowser(), max_requests=5, delay=2.5, poll_delay=0.5)
        with self.assertRaises(rd.ReaderError) as ctx:
            r.read_pass()
        self.assertIn("cap", str(ctx.exception))
        self.assertLessEqual(len(r.requests), 5)
        self.assertEqual(r.sleeps.count(2.5), len(r.requests) - 1)            # a delay between actions, none before the first
        self.assertTrue(all(s in (2.5, 0.5) for s in r.sleeps))

    def test_sign_in_stops_immediately_on_an_action_or_a_poll(self):
        site = MockBrowser()
        site.sign_in_after_actions = 3
        with self.assertRaises(rd.ReaderError) as ctx:
            reader(site).read_pass()
        self.assertIn("sign-in", str(ctx.exception))
        self.assertEqual(len(site.asked), 4)
        site = MockBrowser()
        site.sign_in_after_polls = 2
        with self.assertRaises(rd.ReaderError) as ctx:
            reader(site).read_pass()
        self.assertIn("sign-in", str(ctx.exception))

    def test_no_write_style_functions_no_live_transport_and_exact_actions(self):
        for bad in ("post", "put", "click", "submit", "login", "move", "move_to_hold", "delete", "upload", "get", "apply_filter"):
            self.assertFalse(hasattr(rd, bad) or hasattr(rd.OMReader, bad), bad)
        self.assertFalse(rd.LIVE_TRANSPORT_BUILT)
        self.assertEqual(rd.OMReader.ACTIONS, ("open_list", "goto_page", "open_order", "current", "open_filter_panel",
                                               "select_source", "apply_filter", "clear_filters", "close_filter_panel"))
        self.assertEqual(rd.FILTER_SOURCES, ("WITHOUT REPLACEMENT", "FAIRE", "AVASAM", "REPLACEMENT"))

    def test_a_transport_without_exactly_those_actions_is_refused(self):
        class OnlyGet:
            def get(self, path):
                return ""

        class Three:
            open_list = goto_page = open_order = lambda self, x: ""  # noqa: E731
        for t in (OnlyGet(), object(), Three()):
            with self.assertRaises(rd.ReaderError):
                rd.OMReader(t, Clock(), lambda s: None)


# =============================================================================== JavaScript rendering
SKELETON = "<html><head><title>Order Management</title><script>var x=1;</script></head><body><div id='app'></div></body></html>"


class SkeletonPage(unittest.TestCase):
    """The OM shows a ~1.6 KB empty shell (no tab strip, no 'Showing') while a big queue renders (seen live). It is LOADING."""

    def test_an_empty_shell_is_loading_but_a_sign_in_page_a_list_and_a_big_page_are_not(self):
        self.assertTrue(rd.is_loading(SKELETON))
        self.assertFalse(rd.is_loading("<html><body>Welcome Back</body></html>"))
        self.assertFalse(rd.is_loading(MockBrowser().open_list("/inprogress")))
        self.assertFalse(rd.is_loading(SKELETON + "x" * (rd.SKELETON_MAX + 1)))      # a big page lacking a list still fails closed
        self.assertFalse(rd.is_loading(""))

    def test_a_skeleton_shown_for_a_while_is_waited_out_then_the_queue_is_read(self):
        site = MockBrowser()
        r = reader(site)
        orig_open, left = site.open_list, {"n": 3}

        def open_list(path):
            html = orig_open(path)
            return SKELETON if path == "/inprogress" else html

        def current():
            if left["n"] > 0:
                left["n"] -= 1
                return SKELETON
            return orig_cur()
        orig_cur = site.current
        site.open_list, site.current = open_list, current
        self.assertEqual(r.read_queue("In Progress")["badge"], 122)

    def test_a_skeleton_that_never_fills_in_stops_the_run_within_the_poll_cap(self):
        site = MockBrowser()
        site.open_list = lambda path: SKELETON
        site.current = lambda: SKELETON
        with self.assertRaises(rd.ReaderError) as ctx:
            reader(site, max_polls=4).read_queue("In Progress")
        self.assertIn("did not finish", str(ctx.exception))


class JavaScriptRendering(unittest.TestCase):
    def test_a_spinner_is_never_parsed_and_the_result_equals_the_instant_case(self):
        instant = reader(MockBrowser()).read_queue("In Progress")
        slow_site = MockBrowser(load_polls=3)
        slow = reader(slow_site).read_queue("In Progress")
        self.assertEqual(slow, instant)
        self.assertGreater(slow_site.polls, 3)

    def test_stale_content_from_the_previous_page_or_queue_is_never_used(self):
        site = MockBrowser(load_polls=3, stale=True)
        r = reader(site)
        r.read_queue("New")                                                   # leaves New's page 2 as the stale DOM
        hold = r.read_queue("Hold")
        self.assertEqual([p["hrefs"] for p in hold["pages"]], [["/order/9100001"]])
        packing = r.read_queue("Packing")
        self.assertEqual(sum(p["showing"] for p in packing["pages"]), 446)
        self.assertEqual(len({h for p in packing["pages"] for h in p["hrefs"]}), 446)

    def test_a_stale_page_of_another_queue_is_rejected_by_its_row_count_without_any_tab_marker(self):
        site = MockBrowser(load_polls=3, stale=True, active_tab="none")
        r = reader(site)
        r.read_queue("New")                                                   # the stale DOM is now New page 2 (7 rows)
        q = r.read_queue("Queue")                                             # Queue has 34 orders
        self.assertEqual(q["badge"], 34)
        self.assertEqual(sorted(h for p in q["pages"] for h in p["hrefs"]), sorted("/order/%s" % i for i in site.queues["Queue"]))

    def test_a_stale_page_with_the_same_row_count_is_rejected_because_it_is_the_previous_queues_page(self):
        r50 = lambda a: [str(a + i) for i in range(50)]  # noqa: E731
        site = MockBrowser(queues=dict(base_ids(), New=r50(9400000), Queue=r50(9500000)), load_polls=3, stale=True, active_tab="none")
        r = reader(site)
        r.read_queue("New")                                                   # stale DOM = 50 New orders
        q = r.read_queue("Queue")                                             # also exactly 50 orders: only the ids differ
        self.assertEqual([h for p in q["pages"] for h in p["hrefs"]], ["/order/%s" % i for i in site.queues["Queue"]])

    def test_a_stale_page_that_marks_another_tab_active_is_waited_out_not_accepted(self):
        site = MockBrowser(load_polls=3, stale=True)                          # tab markers present
        r = reader(site)
        r.read_queue("Queue")
        q = r.read_queue("In Progress")
        self.assertEqual(q["badge"], 122)
        self.assertEqual(r.tab_checks_skipped, 0)

    def test_a_page_that_never_finishes_loading_stops_the_run(self):
        site = MockBrowser(load_polls=10 ** 6)
        r = reader(site, max_polls=4)
        with self.assertRaises(rd.ReaderError) as ctx:
            r.read_queue("New")
        self.assertIn("did not finish", str(ctx.exception))
        self.assertEqual(site.polls, 4)                                       # bounded, no hammering

    def test_the_total_poll_cap_holds(self):
        r = reader(MockBrowser(load_polls=2), max_total_polls=3)
        with self.assertRaises(rd.ReaderError) as ctx:
            r.read_pass()
        self.assertIn("poll cap", str(ctx.exception))

    def test_a_pager_that_never_shows_the_requested_page_stops_the_run(self):
        site = MockBrowser(load_polls=1)
        site.stuck_on_page_1 = True
        with self.assertRaises(rd.ReaderError) as ctx:
            reader(site, max_polls=3).read_queue("New")
        self.assertIn("pager shows page 1", str(ctx.exception))

    def test_a_page_that_changes_between_two_reads_is_not_accepted_until_it_settles(self):
        site = MockBrowser(load_polls=0)
        flips = {"n": 0}
        orig = site.current

        def current():
            flips["n"] += 1
            if flips["n"] == 1:                                               # first re-read: an order has arrived
                site.queues["Hold"].append("9300001")
            return orig()
        site.current = current
        q = reader(site).read_queue("Hold")
        self.assertEqual([p["hrefs"] for p in q["pages"]], [["/order/9100001", "/order/9300001"]])    # the settled page
        self.assertEqual(q["badge"], 2)

    def test_order_detail_waits_for_the_page_to_render(self):
        site = MockBrowser(load_polls=2, details={"9300001": detail("Dec 30, 2026, 10:05 AM")})
        self.assertEqual(reader(site).read_created_at("9300001"), "2026-12-30T10:05:00")
        self.assertEqual(site.polls, 2)
        never = MockBrowser(load_polls=10 ** 6, details={"9300001": detail()})
        with self.assertRaises(rd.ReaderError):
            reader(never, max_polls=3).read_created_at("9300001")


    def test_a_blank_skeleton_order_page_is_polled_until_created_at_shows(self):
        """The real OM opens an order tab on an empty skeleton (no spinner text) before the page renders (seen 2026-12-31)."""
        site = MockBrowser(details={"9300001": detail("Dec 30, 2026, 10:05 AM")})
        skeleton = "<html><body><div id='app'></div></body></html>"
        real_open, real_current, left = site.open_order, site.current, [2]

        def open_order(i):
            real_open(i)
            return skeleton

        def current():
            left[0] -= 1
            return skeleton if left[0] > 0 else real_current()
        site.open_order, site.current = open_order, current
        self.assertEqual(reader(site).read_created_at("9300001"), "2026-12-30T10:05:00")
        self.assertEqual(left[0], 0)                                           # it polled the skeleton, it did not parse it
        site.open_order = lambda i: skeleton
        site.current = lambda: skeleton
        with self.assertRaises(rd.ReaderError):                                # a page that never shows it still fails closed
            reader(site, max_polls=2).read_created_at("9300001")


    def test_a_pager_with_no_active_page_for_an_instant_is_polled_not_fatal(self):
        """Seen live 2026-12-31: right after a tab or page change the pager lists numbers but marks none active."""
        site = MockBrowser()
        real, left = site.render, [2]

        def render(queue, page):
            html = real(queue, page)
            if left[0] > 0:
                left[0] -= 1
                return html.replace("page-item active", "page-item")
            return html
        site.render = render
        self.assertEqual(reader(site).read_rows("New")[0], len(site.queues["New"]))
        self.assertEqual(left[0], 0)                                           # the transient pages were polled past
        site2 = MockBrowser()
        real2 = site2.render
        site2.render = lambda q, p: real2(q, p).replace("page-item active", "page-item")
        with self.assertRaises(rd.ReaderError):                                # a pager that never shows its page still fails closed
            reader(site2, max_polls=2).read_rows("New")


    def test_two_identical_pagers_on_a_long_queue_are_read_as_one_and_disagreeing_ones_fail(self):
        """Seen live 2026-12-31: a queue of 400 orders shows the same pager twice (two `ul.pagination`)."""
        import re as _re
        site = MockBrowser()
        html = site.render("In Progress", 1)
        m = _re.search(r"<div class='VuePagination'>.*?</nav></div>", html, _re.S)
        self.assertIsNotNone(m)
        doubled = html.replace(m.group(0), m.group(0) + m.group(0))
        self.assertEqual(rd.parse_list_page(doubled)["page"], 1)
        self.assertEqual(rd.parse_list_page(doubled)["pager"], rd.parse_list_page(html)["pager"])
        other = m.group(0).replace("page-item active", "page-item").replace("<li class='page-item'><a class='page-link'>2", "<li class='page-item active'><a class='page-link'>2", 1)
        if other != m.group(0):
            with self.assertRaises(rd.ReaderError):
                rd.parse_list_page(html.replace(m.group(0), m.group(0) + other))


    def test_the_transport_also_reads_a_doubled_pager(self):
        import re as _re
        import om_transport as _tr
        html = MockBrowser().render("In Progress", 1)
        m = _re.search(r"<div class='VuePagination'>.*?</nav></div>", html, _re.S)
        one = _tr.OMTransport._pager(None, _tr.parse_tree(html))
        two = _tr.OMTransport._pager(None, _tr.parse_tree(html.replace(m.group(0), m.group(0) + m.group(0))))
        self.assertEqual(one, two)
        bad = m.group(0).replace("page-item active", "page-item")
        with self.assertRaises(_tr.TransportError):
            _tr.OMTransport._pager(None, _tr.parse_tree(html.replace(m.group(0), m.group(0) + bad)))


    def test_a_doubled_pager_does_not_make_a_page_or_next_click_ambiguous_but_other_duplicates_still_do(self):
        import re as _re
        import om_transport as _tr
        html = MockBrowser().render("In Progress", 1)
        m = _re.search(r"<div class='VuePagination'>.*?</nav></div>", html, _re.S)
        doubled = _tr.parse_tree(html.replace(m.group(0), m.group(0) + m.group(0)))
        for target in (_tr.next_target(), _tr.page_target(2)):
            self.assertEqual(len(_tr.find(doubled, target)), 2)                  # the raw match really is two
            self.assertEqual(len(_tr.find_unique(doubled, target)), 1)           # and is collapsed to the first pager's link
        single = _tr.parse_tree(html)
        self.assertEqual(len(_tr.find_unique(single, _tr.next_target())), 1)
        tripled = _tr.parse_tree(html.replace(m.group(0), m.group(0) * 3))
        self.assertEqual(len(_tr.find_unique(tripled, _tr.next_target())), 3)    # three is never collapsed: the click is refused
        disagree = _tr.parse_tree(html.replace(m.group(0), m.group(0) + m.group(0).replace(">2<", ">9<")))
        self.assertEqual(len(_tr.find_unique(disagree, _tr.page_target(2))), 1)  # a different second pager has no page 2 at all


# =============================================================================== the Source filter
def filter_site(n_wr=6, n_av=2, load_polls=0, **kw):
    """New holds `n_wr` WITHOUT REPLACEMENT orders, `n_av` AVASAM orders and the usual unrelated ones."""
    wr = [str(9310000 + i) for i in range(n_wr)]
    av = [str(9320000 + i) for i in range(n_av)]
    q = dict(base_ids(), New=base_ids()["New"] + wr + av)
    meta = {i: {"source": "WITHOUT REPLACEMENT"} for i in wr}
    meta.update({i: {"source": "AVASAM"} for i in av})
    return MockBrowser(queues=q, meta=meta, load_polls=load_polls, **kw), wr, av


class SourceFilter(unittest.TestCase):
    def test_apply_verifies_the_option_and_the_chip_then_clear_restores_the_view(self):
        site, wr, av = filter_site()
        r = reader(site)
        r.apply_source_filter("AVASAM", "New")
        self.assertEqual((r._filter, site.filter), (("applied", "AVASAM"), "AVASAM"))
        badge, rows = r.read_rows("New")
        self.assertEqual((badge, sorted(x["id"] for x in rows)), (2, sorted(av)))               # badges follow the filter
        r.clear_filters("New")
        self.assertEqual((r._filter, r._chips_expected, site.filter), (None, None, None))
        self.assertEqual(r.read_rows("New")[0], len(site.queues["New"]))
        self.assertEqual([a for a, _ in site.asked if a in rd.OMReader.ACTIONS[4:]],
                         ["open_filter_panel", "select_source", "apply_filter", "clear_filters"])

    def test_the_filter_persists_across_a_tab_switch_while_applied(self):
        site, _, av = filter_site()
        site.queues["Packing"] = site.queues["Packing"][:3] + [av[0]]
        r = reader(site)
        r.apply_source_filter("AVASAM", "New")
        self.assertEqual([x["id"] for x in r.read_rows("Packing")[1]], [av[0]])
        with self.assertRaises(rd.ReaderError):                         # the view is on Packing now: Clear All is checked there
            r.clear_filters("New")
        r.clear_filters("Packing")
        self.assertIsNone(site.filter)

    def test_snapshot_applies_verifies_reads_and_restores(self):
        site, wr, _ = filter_site(n_wr=60, load_polls=2, stale=True)                          # 60 orders: two pages, slow script
        snap = reader(site).snapshot_for(2, apply_source="WITHOUT REPLACEMENT")
        self.assertEqual((snap["om_source_filter"], snap["new_count"], len(snap["orders"])), ("WITHOUT REPLACEMENT", 60, 60))
        self.assertEqual(sorted(o["id"] for o in snap["orders"]), sorted(wr))
        self.assertIsNone(site.filter)                                                         # the view was restored
        plan = s2.plan(snap, "flag_or_country_and_source", now=datetime.fromisoformat(snap["captured_at"]) + timedelta(seconds=30))
        self.assertEqual((plan["status"], plan["source_basis"]), ("OK", "OM filter declared (UNVERIFIED)"))
        self.assertEqual(plan["moves_executed"], 0)

    def test_declared_and_applied_filters_cannot_be_mixed(self):
        site, _, _ = filter_site()
        with self.assertRaises(rd.ReaderError):
            reader(site).snapshot_for(2, declared_source_filter="WITHOUT REPLACEMENT", apply_source="WITHOUT REPLACEMENT")
        self.assertEqual(site.asked, [])

    def test_the_state_machine_and_the_source_whitelist_gate_every_filter_action(self):
        site, _, _ = filter_site()
        r = reader(site)
        for name in ("open_filter_panel", "select_source", "apply_filter", "clear_filters", "close_filter_panel"):
            with self.subTest(before_a_list_is_open=name):
                with self.assertRaises(rd.ReaderError):
                    r._do(name, "AVASAM" if name == "select_source" else None)
        r._do("open_list", "/")
        for name, arg in (("select_source", "AVASAM"), ("apply_filter", None), ("clear_filters", None), ("close_filter_panel", None)):
            with self.subTest(before_the_panel=name):
                with self.assertRaises(rd.ReaderError):
                    r._do(name, arg)
        r._filter = "panel"
        for bad in ("AMAZON", "RESEND", "avasam", "", None, "AVASAM ", 7):
            with self.subTest(source=bad):
                with self.assertRaises(rd.ReaderError):
                    r._do("select_source", bad)
        with self.assertRaises(rd.ReaderError):                                                # apply needs a selection first
            r._do("apply_filter", None)
        with self.assertRaises(rd.ReaderError):                                                # and a panel is not opened twice
            r._do("open_filter_panel", None)
        for bad in ("AMAZON", "Save Filter", "RESEND"):
            with self.assertRaises(rd.ReaderError):
                r.apply_source_filter(bad, "New")
        self.assertEqual([a for a, _ in site.asked], ["open_list"])                          # nothing else reached the transport

    def test_a_second_filter_is_refused_until_the_first_is_cleared(self):
        site, _, _ = filter_site()
        r = reader(site)
        r.apply_source_filter("AVASAM", "New")
        with self.assertRaises(rd.ReaderError):
            r.apply_source_filter("FAIRE", "New")
        r.clear_filters("New")
        r.apply_source_filter("FAIRE", "New")
        r.clear_filters("New")

    def test_every_failure_stops_the_run_and_restores_the_view_when_it_can(self):
        for name, setup in {"the click on Apply did nothing": lambda s: setattr(s, "ignore_apply", True),
                            "the panel selected a different source": lambda s: setattr(s, "select_wrong", True)}.items():
            with self.subTest(case=name):
                site, _, _ = filter_site()
                setup(site)
                r = reader(site, max_polls=2)
                with self.assertRaises(rd.ReaderError):
                    r.apply_source_filter("AVASAM", "New")
                self.assertEqual((r._filter, r._chips_expected, site.filter, site.panel), (None, None, None, False))

    def test_a_wrong_selection_in_the_panel_is_caught_before_apply_is_ever_pressed(self):
        site, _, _ = filter_site()
        site.select_wrong = True
        r = reader(site)
        with self.assertRaises(rd.ReaderError) as ctx:
            r.apply_source_filter("AVASAM", "New")
        self.assertIn("selected", str(ctx.exception))
        self.assertNotIn(("apply_filter", None), site.asked)                    # nothing was applied
        self.assertIn(("close_filter_panel", None), site.asked)                 # and the panel was closed again
        self.assertEqual((r._filter, site.filter, site.panel), (None, None, False))

    def test_a_wrong_chip_that_cannot_be_cleared_leaves_the_reader_dirty_and_refuses_everything_new(self):
        wrong_colour = "<div><span class='alert alert-danger p-1 select'>AVASAM <i class='glyphicon glyphicon-remove'></i></span></div>"
        two_chips = ("<div><span class='alert alert-primary select'>AVASAM <i class='glyphicon glyphicon-remove'></i></span>"
                     "<span class='alert alert-danger select'>Today <i class='glyphicon glyphicon-remove'></i></span></div>")
        for name, html in (("another colour", wrong_colour), ("a second chip", two_chips)):
            with self.subTest(case=name):
                site, _, _ = filter_site()
                site.chip_html = html                                            # the page keeps showing it, even after Clear All
                r = reader(site, max_polls=2)
                with self.assertRaises(rd.ReaderError):
                    r.apply_source_filter("AVASAM", "New")
                self.assertEqual(r._filter, ("applied", "AVASAM"))               # NOT forgotten: the view may still be filtered
                self.assertEqual(r._chips_expected, ["AVASAM"])
                with self.assertRaises(rd.ReaderError):
                    r.apply_source_filter("FAIRE", "New")                        # no new filter on a dirty view
                site.chip_html = None
                r.clear_filters("New")                                           # a verified clear finally resets it
                self.assertEqual((r._filter, r._chips_expected), (None, None))

    def test_losing_the_filter_while_reading_stops_the_snapshot_and_restores(self):
        site, _, _ = filter_site(n_wr=60)
        site.lose_filter_on_page = 2
        r = reader(site, max_polls=2)
        with self.assertRaises(rd.ReaderError):
            r.snapshot_for(2, apply_source="WITHOUT REPLACEMENT")
        self.assertEqual((r._filter, r._chips_expected, site.filter), (None, None, None))
        self.assertNotIn(("clear_filters", None), site.asked)                  # the page had already lost it: nothing to press

    def test_a_stale_panel_selection_stops_the_run_before_anything_is_clicked(self):
        for stale in ("WITHOUT REPLACEMENT", "AMAZON"):                         # the same source, or another one
            with self.subTest(stale=stale):
                site, _, _ = filter_site()
                site.stale_selected = stale
                r = reader(site)
                with self.assertRaises(rd.ReaderError) as ctx:
                    r.apply_source_filter("WITHOUT REPLACEMENT", "New")
                self.assertIn("stale selection", str(ctx.exception))
                self.assertNotIn("select_source", [a for a, _ in site.asked])
                self.assertNotIn("apply_filter", [a for a, _ in site.asked])
                self.assertIn(("close_filter_panel", None), site.asked)
                self.assertEqual((r._filter, r._chips_expected, site.filter, site.panel), (None, None, None, False))

    def test_a_blank_chip_or_unfiltered_view_after_apply_is_an_error_and_is_cleared(self):
        site, _, _ = filter_site()
        site.ignore_apply = True                                                 # Apply did nothing: no chip, unfiltered counts
        r = reader(site, max_polls=2)
        with self.assertRaises(rd.ReaderError):
            r.apply_source_filter("WITHOUT REPLACEMENT", "New")
        self.assertEqual((r._filter, r._chips_expected, site.filter, site.panel), (None, None, None, False))

    def _chip(self, label, cls="alert alert-primary p-1 select"):
        return "<div><span class='%s'>%s <i class='glyphicon glyphicon-remove'></i></span></div>" % (cls, label)

    def test_u24_without_replacement_is_accepted_only_with_its_exact_blank_chip_signature(self):
        site, wr, _ = filter_site()
        r = reader(site)
        r.apply_source_filter("WITHOUT REPLACEMENT", "New")                     # panel [WR], one blank alert-primary chip
        self.assertEqual((r._filter, r._chips_expected, site.filter), (("applied", "WITHOUT REPLACEMENT"), [""], "WITHOUT REPLACEMENT"))
        self.assertEqual(sorted(x["id"] for x in r.read_rows("New")[1]), sorted(wr))
        r.clear_filters("New")
        self.assertEqual((r._filter, r._chips_expected, site.filter), (None, None, None))
        self.assertEqual(rd.source_chip_label("AVASAM"), "AVASAM")
        self.assertEqual(rd.SOURCE_INTERNAL_VALUES["WITHOUT REPLACEMENT"], [9999])

    def test_u24_every_other_chip_for_without_replacement_is_refused_and_left_dirty(self):
        for name, html in (("a labelled chip", self._chip("WITHOUT REPLACEMENT")), ("another label", self._chip("AMAZON")),
                           ("wrong colour", self._chip("", "alert alert-danger p-1 select")),
                           ("two chips", self._chip("") .replace("</div>", "") + "<span class='alert alert-primary select'>x <i class='glyphicon glyphicon-remove'></i></span></div>"),
                           ):
            with self.subTest(case=name):
                site, _, _ = filter_site()
                site.chip_html = html
                r = reader(site, max_polls=2)
                with self.assertRaises(rd.ReaderError):
                    r.apply_source_filter("WITHOUT REPLACEMENT", "New")
                self.assertEqual(r._filter, ("applied", "WITHOUT REPLACEMENT"))   # not forgotten: the view may still be filtered
                with self.assertRaises(rd.ReaderError):
                    r.apply_source_filter("FAIRE", "New")                           # and no new filter on a dirty view
                site.chip_html = None
                r.clear_filters("New")
                self.assertEqual((r._filter, site.filter), (None, None))

    def test_u24_no_chip_after_apply_is_refused_and_the_state_is_clean(self):
        site, _, _ = filter_site()
        site.ignore_apply = True
        r = reader(site, max_polls=2)
        with self.assertRaises(rd.ReaderError):
            r.apply_source_filter("WITHOUT REPLACEMENT", "New")
        self.assertEqual((r._filter, r._chips_expected, site.filter), (None, None, None))

    def test_u24_a_blank_chip_is_never_accepted_for_any_other_source(self):
        for source in ("AVASAM", "FAIRE"):
            with self.subTest(source=source):
                site, _, _ = filter_site()
                site.chip_html = self._chip("")
                r = reader(site, max_polls=2)
                with self.assertRaises(rd.ReaderError):
                    r.apply_source_filter(source, "New")

    def test_u24_the_internal_value_is_checked_when_a_probe_is_supplied(self):
        for value, ok in (([9999], True), ([1], False), ([], False), ([9999, 1], False), (9999, False), (None, False)):
            with self.subTest(value=value):
                site, _, _ = filter_site()
                r = reader(site, max_polls=2)
                r.value_probe = lambda v=value: v
                if ok:
                    r.apply_source_filter("WITHOUT REPLACEMENT", "New")
                    r.clear_filters("New")
                else:
                    with self.assertRaises(rd.ReaderError):
                        r.apply_source_filter("WITHOUT REPLACEMENT", "New")
                    self.assertEqual((r._filter, r._chips_expected, site.filter), (None, None, None))   # cleared again, not left on

    def test_u24_a_stale_or_wrong_panel_selection_is_still_refused_for_without_replacement(self):
        for stale in ("WITHOUT REPLACEMENT", "AVASAM"):
            site, _, _ = filter_site()
            site.stale_selected = stale
            r = reader(site)
            with self.assertRaises(rd.ReaderError):
                r.apply_source_filter("WITHOUT REPLACEMENT", "New")
            self.assertNotIn("select_source", [a for a, _ in site.asked])
        site, _, _ = filter_site()
        site.select_wrong = True
        with self.assertRaises(rd.ReaderError):
            reader(site).apply_source_filter("WITHOUT REPLACEMENT", "New")

    def test_a_filter_the_person_already_has_is_never_touched(self):
        site, _, _ = filter_site()
        site.filter = "FAIRE"                                                    # a chip is showing before the reader starts
        r = reader(site)
        with self.assertRaises(rd.ReaderError) as ctx:
            r.apply_source_filter("AVASAM", "New")
        self.assertIn("already active", str(ctx.exception))
        self.assertEqual((site.filter, r._filter), ("FAIRE", None))
        self.assertFalse([a for a, _ in site.asked if a in ("open_filter_panel", "select_source", "apply_filter", "clear_filters")])

    def test_a_clear_that_leaves_a_chip_is_an_error_not_a_success(self):
        site, _, _ = filter_site()
        site.clear_fails = True
        r = reader(site, max_polls=2)
        r.apply_source_filter("AVASAM", "New")
        with self.assertRaises(rd.ReaderError):
            r.clear_filters("New")
        self.assertEqual((r._filter, r._chips_expected), (("applied", "AVASAM"), ["AVASAM"]))   # still applied: not forgotten
        with self.assertRaises(rd.ReaderError):
            r.apply_source_filter("FAIRE", "New")
        site.clear_fails = False
        r.clear_filters("New")                                                                     # a retry that verifies resets it
        self.assertEqual((r._filter, r._chips_expected, site.filter), (None, None, None))

    def test_clear_without_an_applied_filter_is_refused(self):
        with self.assertRaises(rd.ReaderError):
            reader(filter_site()[0]).clear_filters("New")

    def test_the_chip_and_panel_parsers_on_the_real_markup(self):
        chip = ("<div class='d-flex flex-wrap mb-1 mt-2'><span class='alert alert-primary p-1 rounded-1 me-2 mb-1 small select'>AVASAM "
                "<i class='glyphicon glyphicon-remove'></i></span> <span class='small text-decoration-underline text-primary pt-2 select'>Clear All</span>"
                "<span class='badge bg-warning'>Label error</span><span class='alert alert-warning'>no icon</span></div>")
        p = rd._Page()
        p.feed(chip)
        self.assertEqual(p.chips, [{"label": "AVASAM", "color": "alert-primary"}])            # Clear All and the pills are not chips
        site = MockBrowser()
        site.panel, site.selected, site.target = True, "FAIRE", ("New", 1)
        panel = rd.parse_filter_panel(site.render_panel())
        self.assertEqual(panel["selected"], ["FAIRE"])
        self.assertIn("Apply Filter", panel["buttons"])
        with self.assertRaises(rd.ReaderError):
            rd.parse_filter_panel(site.render("New", 1))                                       # panel not open
        with self.assertRaises(rd.ReaderError):
            rd.parse_filter_panel("<h1>Welcome Back</h1>")

    def test_there_is_no_way_to_press_save_filter(self):
        for name in dir(rd.OMReader):
            self.assertNotIn("save", name.lower())
        with open(os.path.join(HERE, "..", "workflows", "om_reader.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn('"save_filter"', src)
        self.assertNotIn("'save_filter'", src)
        self.assertIn("Save Filter", src)                                                      # named only in the safety text


# =============================================================================== each layer on its own
class ChecksInIsolation(unittest.TestCase):
    """The reader's layers overlap on purpose (defence in depth). Each is tested directly so none can rot unseen."""

    def page(self, queue="Hold", page=1, **override):
        seen = rd.parse_list_page(MockBrowser().render(queue, page))
        seen.update(override)
        return seen

    def test_plausible_accepts_the_right_page_and_rejects_each_kind_of_stale_page(self):
        r = reader(MockBrowser())
        self.assertTrue(r._plausible(self.page(), "Hold", 1))
        self.assertFalse(r._plausible(self.page(), "Hold", 2))                         # not the page asked for
        self.assertFalse(r._plausible(self.page(active_tab="New"), "Hold", 1))          # the tab strip marks another queue
        self.assertFalse(r._plausible(self.page(showing=7), "Hold", 1))                 # the row count does not fit the queue
        self.assertTrue(r._plausible(self.page(active_tab=None), "Hold", 1))            # no tab marker: the other checks decide
        r._prev = ("New", 1, tuple(self.page()["ids"]))                                  # the previous queue's page, byte for byte
        self.assertFalse(r._plausible(self.page(), "Hold", 1))
        r._prev = ("Hold", 1, tuple(self.page()["ids"]))                                 # same queue again: fine
        self.assertTrue(r._plausible(self.page(), "Hold", 1))

    def test_plausible_row_count_rule_for_later_pages(self):
        r = reader(MockBrowser())
        last = self.page("Packing", 9)                                                   # 446 orders: page 9 holds 46
        self.assertTrue(r._plausible(last, "Packing", 9))
        self.assertFalse(r._plausible(dict(last, showing=50), "Packing", 9))
        self.assertFalse(r._plausible(dict(self.page("Packing", 8), page=9), "Packing", 9))

    def test_tab_check_directly(self):
        r = reader(MockBrowser())
        r._tab_check(self.page(active_tab="Hold"), "Hold")
        self.assertEqual(r.tab_checks_skipped, 0)
        r._tab_check(self.page(active_tab=None), "Hold")
        self.assertEqual(r.tab_checks_skipped, 1)
        with self.assertRaises(rd.ReaderError):
            r._tab_check(self.page(active_tab="New"), "Hold")

    def test_rows_must_add_up_to_the_displayed_count_even_if_every_page_looked_fine(self):
        r = reader(MockBrowser())
        good = self.page()
        r._read_pages = lambda queue: (5, 1, [good])                                     # one row, but the count says 5
        with self.assertRaises(rd.ReaderError):
            r.read_rows("Hold")
        r._read_pages = lambda queue: (1, 1, [good])
        self.assertEqual(r.read_rows("Hold")[0], 1)

    def test_checked_refuses_a_page_whose_links_and_rows_disagree(self):
        good = self.page()
        rd.OMReader._checked(good)
        for bad in (dict(good, showing=2), dict(good, rows=[])):
            with self.assertRaises(rd.ReaderError):
                rd.OMReader._checked(bad)


# =============================================================================== tab navigation
class TabNavigation(unittest.TestCase):
    def test_each_queue_is_opened_through_its_own_verified_path(self):
        for queue, path in VERIFIED.items():
            with self.subTest(queue=queue):
                site = MockBrowser()
                badge, rows = reader(site).read_rows(queue)
                self.assertEqual(site.asked[0], ("open_list", path))
                self.assertEqual((badge, len(rows)), (len(site.queues[queue]), len(site.queues[queue])))
                self.assertTrue(all(r["status"] == queue for r in rows))

    def test_the_active_tab_is_checked_when_the_page_shows_it(self):
        r = reader(MockBrowser(active_tab="correct"))
        r.read_queue("Packing")
        self.assertEqual(r.tab_checks_skipped, 0)
        for mode in ("wrong", "two"):
            with self.subTest(mode=mode):
                with self.assertRaises(rd.ReaderError):
                    reader(MockBrowser(active_tab=mode)).read_queue("Packing")

    def test_a_page_that_does_not_mark_its_tab_is_read_but_the_skipped_check_is_counted(self):
        r = reader(MockBrowser(active_tab="none"))
        r.read_queue("In Progress")                                           # 3 pages
        self.assertEqual(r.tab_checks_skipped, 3)


# =============================================================================== pagination and ids
class PaginationAndIds(unittest.TestCase):
    def test_page_parts_decoys_and_the_sliding_pager(self):
        site = MockBrowser()
        p = rd.parse_list_page(site.render("Packing", 1))
        self.assertEqual((p["page"], p["pager"], p["showing"], len(p["ids"])), (1, [1, 2, 3, 4], 50, 50))   # 9 pages, 4 shown
        self.assertEqual(p["badges"], {"New": 57, "Queue": 34, "In Progress": 122, "Packing": 446, "Hold": 1, "Don't send": 0})
        self.assertTrue(all(re.fullmatch(r"\d{7}", i) for i in p["ids"]))      # product and /delete links ignored
        self.assertEqual(len(set(p["ids"])), 50)
        last = rd.parse_list_page(site.render("Packing", 9))
        self.assertEqual((last["page"], last["pager"], last["showing"]), (9, [6, 7, 8, 9], 46))
        empty = rd.parse_list_page(site.render("Don't send", 1))
        self.assertEqual((empty["ids"], empty["showing"], empty["pager"], empty["rows"]), ([], 0, [], []))

    def test_the_page_total_comes_from_the_count_not_from_the_sliding_pager(self):
        site = MockBrowser()
        q = reader(site).read_queue("Packing")
        self.assertEqual(len(q["pages"]), 9)
        self.assertEqual({p["pages_total"] for p in q["pages"]}, {9})
        self.assertEqual(sum(p["showing"] for p in q["pages"]), 446)
        self.assertEqual([a for a in site.asked if a[0] == "goto_page"], [("goto_page", n) for n in range(2, 10)])

    def test_a_page_that_is_not_the_expected_list_is_refused(self):
        good = MockBrowser().render("New", 1)
        for name, html in (("empty", ""), ("not text", None), ("no tab counts", "<html><body>Showing 1 orders</body></html>"),
                           ("no Showing", re.sub(r"Showing \d+ orders", "", good)),
                           ("no active page", good.replace(" active", "")),
                           ("two active pages", good.replace("page-item'><a class='page-link'>2<", "page-item active'><a class='page-link'>2<", 1)),
                           ("sign in", "<h1>Welcome Back</h1>")):
            with self.subTest(case=name):
                with self.assertRaises(rd.ReaderError):
                    rd.parse_list_page(html)

    def test_count_changing_between_pages_stops_the_reader_itself(self):
        site = MockBrowser()
        site.hooks.append(lambda a, n, s: s.queues["New"].append("9300001") if (a, n) == ("goto_page", 2) else None)
        with self.assertRaises(rd.ReaderError) as ctx:
            reader(site).read_queue("New")
        self.assertIn("count changed", str(ctx.exception))
        self.assertEqual(site.asked, [("open_list", "/"), ("goto_page", 2)])

    def test_a_showing_text_that_disagrees_with_the_links_is_refused(self):
        site = MockBrowser()
        orig = site.render
        site.render = lambda q, p: orig(q, p).replace("Showing 50 orders", "Showing 49 orders", 1)
        with self.assertRaises(rd.ReaderError):
            reader(site).read_queue("New")

    def test_only_internal_order_paths_count_as_order_links(self):
        html = ("<a href='/order/1234567'>ok</a><a href='/order/123456'>x</a><a href='/order/12345678'>x</a>"
                "<a href='https://x.example.test/order/1234567'>x</a><a href='/order/1234567/edit'>x</a>")
        p = rd._Page()
        p.feed(html)
        self.assertEqual(p.order_ids, ["1234567"])

    def test_a_duplicate_order_id_is_refused_by_the_baseline(self):
        site = MockBrowser()
        dup = site.queues["Hold"][0]
        site.queues["Hold"] = [dup, dup]                                       # the same order appears twice
        self.assertEqual(reader(site).read_queue("Hold")["badge"], 2)
        first = reader(site).read_pass()
        second = reader(site).read_pass()
        with self.assertRaises(cap.CaptureError):
            cap.build_baseline_from_passes(first, second, "2026-12-30T09:55:00")

    def test_data_changing_while_reading_fails_closed(self):
        for name, hook in (
                ("an order leaves Packing mid-read", lambda a, n, s: s.queues["Packing"].pop() if (a, n) == ("goto_page", 5) else None),
                ("an order arrives in In Progress mid-read", lambda a, n, s: s.queues["In Progress"].append("9300001") if (a, n) == ("goto_page", 3) else None)):
            with self.subTest(case=name):
                site = MockBrowser()
                site.hooks.append(hook)
                with self.assertRaises((rd.ReaderError, cap.CaptureError)):
                    cap.build_baseline_from_passes(*reader(site).read_two_passes(), "2026-12-30T09:55:00")


# =============================================================================== the verified real structure
def row(i="9300001", body="", link=True):
    a = "<a class='small' href='/order/%s'>NO-%s</a>" % (i, i) if link else ""
    return "<li class='row pt-2 pb-2 border-bottom list'><div class='col-4'>%s</div>%s</li>" % (a, body)


def list_page(rows, active="new", showing=None, tabs=True):
    tabstrip = ("<div class='row listing-tap'>%s</div>" % "".join(
        "<div class='col tap %s fw-bold%s'>%s <span class='badge'>1</span></div>" % (c, " active" if c == active else "", n)
        for n, c in (("New", "new"), ("Queue", "queue"), ("In Progress", "in-progress"), ("Packing", "booking"),
                     ("Hold", "hold"), ("Don't send", "nosend")))) if tabs else ""
    n = showing if showing is not None else rows.count("<li class='row")
    return "<html><body>%s<span class='om-showing'>Showing %d orders</span><ul class='list-group'>%s</ul></body></html>" % (tabstrip, n, rows)


class RealStructure(unittest.TestCase):
    def test_each_queue_is_recognised_by_the_class_on_its_active_tab(self):
        for queue, cls in TABCLS.items():
            with self.subTest(queue=queue):
                self.assertEqual(rd.parse_list_page(list_page(row(), active=cls))["active_tab"], queue)
        p = rd._Page()
        p.feed("<div class='col tap dispatched fw-bold active'>Dispatched</div>")
        self.assertEqual(p.active_tabs, ["Dispatched"])

    def test_the_old_guess_of_a_tab_class_is_not_a_marker_and_an_unknown_queue_class_is_not_trusted(self):
        html = list_page(row()).replace("tap new fw-bold active", "tab new fw-bold active")
        self.assertIsNone(rd.parse_list_page(html)["active_tab"])               # "tab" is not the real class: no marker found
        odd = list_page(row()).replace("tap new fw-bold active", "tap mystery fw-bold active")
        self.assertEqual(rd.parse_list_page(odd)["active_tab"], "?")
        r = reader(MockBrowser())
        with self.assertRaises(rd.ReaderError):
            r._tab_check(rd.parse_list_page(odd), "New")                          # unknown never matches a queue

    def test_a_row_must_hold_exactly_one_order_link(self):
        for name, html in (("no link", list_page(row(link=False))),
                           ("two links", list_page(row(body="<a href='/order/9300002'>x</a>")))):
            with self.subTest(case=name):
                with self.assertRaises(rd.ReaderError):
                    rd.parse_list_page(html)

    def test_rows_function_enforces_one_link_per_row_on_its_own(self):
        for name, events in (("none", [("rowstart",), ("text", "Germany"), ("rowend",)]),
                             ("two", [("rowstart",), ("link", "9300001", "a"), ("link", "9300002", "b"), ("rowend",)])):
            with self.subTest(case=name):
                with self.assertRaises(rd.ReaderError):
                    rd._rows(events)
        ok = rd._rows([("text", "outside"), ("rowstart",), ("link", "9300001", "n"), ("text", "Germany"), ("rowend",), ("text", "Italy")])
        self.assertEqual((len(ok), ok[0]["country"]), (1, "Germany"))             # text outside a row is ignored

    def test_an_order_link_outside_a_row_container_is_refused_not_guessed(self):
        html = list_page(row("9300001")).replace("</ul>", "</ul><a href='/order/9300009'>stray</a>")
        with self.assertRaises(rd.ReaderError) as ctx:
            rd.parse_list_page(html)
        self.assertIn("outside the expected row structure", str(ctx.exception))

    def test_nested_list_items_do_not_end_a_row_early_and_footer_text_is_not_a_row_attribute(self):
        body = ("<div class='col'><ul><li class='small'>Netherlands</li><li class='small'>x</li></ul></div>"
                "<div class='col-7 CustomerTip'><div class='small'>Netherlands</div></div>"
                "<div class='col-2'><span class='small'>2026-12-30 09:21:23</span></div>"
                "<span class='alert small fw-bold'>Book from NL</span>")
        html = list_page(row("9300001", body)).replace("</body>", "<div>Germany</div><div>Book from DE</div></body>")
        r = rd.parse_list_page(html)["rows"][0]
        self.assertEqual((r["country"], r["flag"], r["order_date"], r["order_time"]), ("Netherlands", "Book from NL", "2026-12-30", "09:21:23"))

    def test_the_country_appears_twice_per_row_and_agreeing_copies_count_once(self):
        both = "<li class='small'>Germany</li><div class='CustomerTip'><div class='small'>Germany</div></div>"
        r = rd.parse_list_page(list_page(row("9300001", both)))["rows"][0]
        self.assertEqual((r["country"], r["country_conflict"]), ("Germany", False))

    def test_two_different_countries_in_one_row_are_a_conflict_and_stay_unknown(self):
        diff = "<li class='small'>Germany</li><div class='CustomerTip'><div class='small'>France</div></div>"
        r = rd.parse_list_page(list_page(row("9300001", diff)))["rows"][0]
        self.assertEqual((r["country"], r["country_conflict"]), (None, True))

    def test_date_and_time_are_one_text_node_and_the_old_two_line_guess_is_not_accepted(self):
        one = rd.parse_list_page(list_page(row("9300001", "<span class='small'>2026-12-30 09:21:23</span>")))["rows"][0]
        self.assertEqual((one["order_date"], one["order_time"], one["date_suspect"]), ("2026-12-30", "09:21:23", False))
        two = rd.parse_list_page(list_page(row("9300001", "<span>2026-12-30</span><span>09:21:23</span>")))["rows"][0]
        self.assertEqual((two["order_date"], two["order_time"]), (None, None))      # not the real layout: unknown, not guessed
        odd = rd.parse_list_page(list_page(row("9300001", "<span class='small'>0026-12-29 03:45:15</span>")))["rows"][0]
        self.assertEqual((odd["order_date"], odd["date_suspect"]), ("0026-12-29", True))

    def test_the_pager_variants_seen_live(self):
        item = "VuePagination__pagination-item page-item"
        nav = lambda inner: "<nav><ul class='VuePagination__pagination pagination'>%s</ul></nav>" % inner  # noqa: E731
        arrows = "<li class='%s disabled'><a class='page-link'>&lt;&lt;</a></li><li class='%s disabled'><a class='page-link'>&lt;</a></li>" % (item, item)
        tail = "<li class='%s disabled'><a class='page-link'>&gt;</a></li><li class='%s disabled'><a class='page-link'>&gt;&gt;</a></li>" % (item, item)
        single = list_page(row()).replace("<ul class='list-group'>", nav(arrows + "<li class='%s active'><a class='page-link active'>1</a></li>" % item + tail) + "<ul class='list-group'>")
        empty = list_page("", showing=0).replace("<ul class='list-group'>", nav(arrows + tail) + "<ul class='list-group'>")
        window = list_page(row()).replace("<ul class='list-group'>", nav(arrows + "".join(
            "<li class='%s%s'><a class='page-link'>%d</a></li>" % (item, " active" if k == 6 else "", k) for k in (5, 6, 7, 8)) + tail) + "<ul class='list-group'>")
        self.assertEqual((rd.parse_list_page(single)["page"], rd.parse_list_page(single)["pager"]), (1, [1]))
        self.assertEqual((rd.parse_list_page(empty)["page"], rd.parse_list_page(empty)["pager"]), (1, []))      # an empty list has no number item
        self.assertEqual((rd.parse_list_page(window)["page"], rd.parse_list_page(window)["pager"]), (6, [5, 6, 7, 8]))

    def test_an_empty_list_has_no_rows_and_is_still_a_valid_page(self):
        p = rd.parse_list_page(list_page("", showing=0))
        self.assertEqual((p["ids"], p["rows"], p["showing"]), ([], [], 0))

    def test_created_at_in_the_real_li_mb1_structure_and_nowhere_else(self):
        self.assertEqual(rd.parse_created_at(detail("Dec 28, 2026, 09:30 PM")), "2026-12-28T21:30:00")
        self.assertEqual(rd.parse_created_at("<ul><li class='mb-1'><b>Created At:</b>\n   Dec 8, 2026, 09:05 PM </li></ul>"), "2026-12-08T21:05:00")
        with self.assertRaises(rd.ReaderError):
            rd.parse_created_at(detail(times=2))


# =============================================================================== row attributes
class RowAttributes(unittest.TestCase):
    def rows(self, **meta):
        site = MockBrowser(queues=dict(base_ids(), Hold=list(meta)), meta=meta)
        return {r["id"]: r for r in reader(site).read_rows("Hold")[1]}

    def test_country_flag_number_and_date_are_read_from_each_row(self):
        r = self.rows(**{"9300001": {"country": "Germany", "number": "FAKE-NUM-0001"},
                         "9300002": {"country": "United Kingdom", "flags": ["Book from UK"], "date": "2026-12-29", "time": "23:59:01"}})
        a, b = r["9300001"], r["9300002"]
        self.assertEqual((a["country"], a["flag"], a["flags"], a["number"], a["status"]),
                         ("Germany", "Book from DE", ["Book from DE"], "FAKE-NUM-0001", "Hold"))
        self.assertEqual((b["country"], b["flag"], b["order_date"], b["order_time"], b["date_suspect"]),
                         ("United Kingdom", "Book from UK", "2026-12-29", "23:59:01", False))

    def test_only_an_exact_country_line_counts_never_a_product_title_that_mentions_one(self):
        # every mock row carries the decoy product text "Pendant light made in Germany"
        r = self.rows(**{"9300001": {"country": "Netherlands"}})["9300001"]
        self.assertEqual((r["country"], r["country_conflict"]), ("Netherlands", False))

    def test_unknown_or_missing_attributes_stay_unknown_never_guessed(self):
        r = self.rows(**{"9300001": {"country": "Atlantis"},                               # not a known country
                         "9300002": {"country": "Germany", "flags": []},                   # no booking flag
                         "9300003": {"country": "Germany", "flags": ["Book from DE", "Book from UK"]}})   # two flags
        self.assertIsNone(r["9300001"]["country"])
        self.assertEqual((r["9300002"]["flag"], r["9300002"]["flags"]), (None, []))
        self.assertEqual((r["9300003"]["flag"], r["9300003"]["flags"]), (None, ["Book from DE", "Book from UK"]))

    def test_a_suspect_order_date_is_flagged(self):
        r = self.rows(**{"9300001": {"date": "0026-12-29", "time": "03:45:15"}})["9300001"]        # the year-0026 Avasam case
        self.assertEqual((r["order_date"], r["date_suspect"]), ("0026-12-29", True))

    def test_rows_total_must_equal_the_displayed_count(self):
        site = MockBrowser()
        orig = site.render
        site.render = lambda q, p: orig(q, p).replace("<a class='small' href='/order/9100001'>", "<a class='small' href='/elsewhere'>", 1)
        with self.assertRaises(rd.ReaderError):
            reader(site).read_rows("Hold")


# =============================================================================== snapshots and the planners
class SnapshotsAndPlanners(unittest.TestCase):
    META = {"9300001": {"country": "Germany"}, "9300002": {"country": "Italy"},
            "9300003": {"country": "France", "flags": ["Book from DE"]},
            "9300004": {"country": "United Kingdom"}, "9300005": {"country": "Netherlands", "flags": []},
            "9300006": {"country": "Germany", "flags": ["Book from DE", "Book from UK"]}}

    def site(self):
        return MockBrowser(queues=dict(base_ids(), New=sorted(self.META)), meta=self.META)

    def test_step2_snapshot_and_plan_by_mode(self):
        snap = reader(self.site()).snapshot_for(2, declared_source_filter="WITHOUT REPLACEMENT")
        self.assertEqual((snap["new_count"], snap["page_limit"], snap["om_source_filter"]), (6, 50, "WITHOUT REPLACEMENT"))
        by_id = {o["id"]: o for o in snap["orders"]}
        self.assertEqual((by_id["9300001"]["country"], by_id["9300001"]["flag"], by_id["9300001"]["status"]),
                         ("Germany", "Book from DE", "New"))
        self.assertTrue(all("source" not in o for o in snap["orders"]))        # the row never shows the Source filter value
        flag = s2.plan(snap, "flag_only_and_source")
        self.assertEqual((flag["status"], sorted(m["id"] for m in flag["to_move"]), [m["id"] for m in flag["ambiguous"]],
                          sorted(x["id"] for x in flag["excluded"])),
                         ("OK", ["9300001", "9300002", "9300004"], ["9300003"], ["9300005", "9300006"]))
        country = s2.plan(snap, "country_only_and_source")
        self.assertEqual((sorted(m["id"] for m in country["to_move"]), [m["id"] for m in country["ambiguous"]],
                          [x["id"] for x in country["excluded"]]),
                         (["9300001", "9300004", "9300005", "9300006"], ["9300003"], ["9300002"]))

    def test_without_a_declared_source_filter_nothing_is_planned(self):
        snap = reader(self.site()).snapshot_for(2)
        self.assertNotIn("om_source_filter", snap)
        r = s2.plan(snap, "flag_or_country_and_source")
        self.assertEqual((r["to_move"], len(r["excluded"])), ([], 6))

    def test_the_snapshot_age_check_accepts_a_fresh_read_and_the_page_limit_is_set(self):
        snap = reader(self.site()).snapshot_for(2, declared_source_filter="WITHOUT REPLACEMENT")
        started = datetime.fromisoformat(snap["captured_at"])
        self.assertEqual(s2.plan(snap, "flag_only_and_source", now=started + timedelta(seconds=30))["status"], "OK")
        self.assertEqual(s2.plan(snap, "flag_only_and_source", now=started + timedelta(seconds=700))["status"], "STOP")

    def test_steps_4_and_5_snapshots(self):
        site = MockBrowser(queues=dict(base_ids(), New=["9300001", "9300002"], **{"In Progress": ["9300003", "9300004"]}))
        r = reader(site)
        s4snap = r.snapshot_for(4, declared_source_filter="FAIRE")
        self.assertEqual((s4snap["new_count"], [o["ref"] for o in s4snap["orders"]]), (2, ["9300001", "9300002"]))
        p4 = s4.plan(s4snap, "expected_list_only", [{"source": "FAIRE", "ref": "9300001"}])
        self.assertEqual([m["ref"] for m in p4["to_move"]], ["9300001"])
        s5snap = r.snapshot_for(5, declared_source_filter="AVASAM", uploaded_refs=["9300003"])
        self.assertEqual((s5snap["queue_count"], s5snap["uploaded_refs"]), (2, ["9300003"]))
        self.assertEqual([m["ref"] for m in s5.plan(s5snap)["to_move"]], ["9300003"])
        with self.assertRaises(rd.ReaderError):
            r.snapshot_for(3)
        self.assertEqual(s5.plan(r.snapshot_for(5, declared_source_filter="AVASAM"))["status"], "STOP")   # no upload list

    def test_snapshot_with_activation_opens_only_candidates_and_plans_only_new_orders(self):
        meta = {"9300001": {"country": "Germany"}, "9300002": {"country": "Germany"}, "9300003": {"country": "Germany"}}
        site = MockBrowser(queues=dict(base_ids(), New=["9100500", "9300001", "9300002", "9300003"]), meta=meta,
                           details={"9300001": detail("Dec 30, 2026, 10:05 AM"), "9300002": detail("Dec 30, 2026, 09:30 AM")})
        activation = {"activated_at": "2026-12-30T09:55:00", "baseline_refs": ["9100500"], "handled_refs": ["9300003"], "max_id": 9200445}
        snap = reader(site).snapshot_for(2, declared_source_filter="WITHOUT REPLACEMENT", activation=activation)
        self.assertEqual([a for a in site.asked if a[0] == "open_order"], [("open_order", "9300001"), ("open_order", "9300002")])
        plan = s2.plan(snap, "flag_only_and_source")
        self.assertEqual(plan["status"], "OK")
        self.assertEqual([m["id"] for m in plan["to_move"]], ["9300001"])
        self.assertEqual([m["id"] for m in plan["ambiguous"]], ["9300002"])                      # created before activation
        self.assertEqual(sorted(x["id"] for x in plan["excluded"]), ["9100500", "9300003"])     # baseline and handled
        self.assertEqual(plan["moves_executed"], 0)


# =============================================================================== baseline integration
class BaselineIntegration(unittest.TestCase):
    def test_two_passes_build_the_baseline_using_only_view_actions(self):
        site = MockBrowser()
        result = cap.build_baseline_from_passes(*reader(site).read_two_passes(), "2026-12-30T09:55:00")
        self.assertEqual((len(result["baseline_refs"]), result["max_id"]), (660, 9200445))
        self.assertEqual(len(site.asked), 34)                                  # 17 pages per pass, twice
        self.assertEqual({a for a, _ in site.asked}, {"open_list", "goto_page"})
        self.assertNotIn("open_order", {a for a, _ in site.asked})

    def test_the_baseline_is_identical_with_slow_javascript_and_stale_pages(self):
        plain = cap.build_baseline_from_passes(*reader(MockBrowser()).read_two_passes(), "2026-12-30T09:55:00")
        for kw in ({"load_polls": 2}, {"load_polls": 3, "stale": True}):
            with self.subTest(mode=kw):
                slow = cap.build_baseline_from_passes(*reader(MockBrowser(**kw)).read_two_passes(), "2026-12-30T09:55:00")
                self.assertEqual(slow["baseline_refs"], plain["baseline_refs"])
                self.assertEqual((slow["max_id"], slow["queues"]), (plain["max_id"], plain["queues"]))

    def test_a_missed_older_order_in_the_first_pass_is_caught(self):
        site = MockBrowser()
        r = reader(site)
        first = r.read_pass()
        site.queues["Hold"].append("9100050")
        with self.assertRaises(cap.CaptureError):
            cap.build_baseline_from_passes(first, r.read_pass(), "2026-12-30T09:55:00")

    def test_arrivals_between_passes_are_unioned_not_refused(self):
        site = MockBrowser()
        r = reader(site)
        first = r.read_pass()
        site.queues["New"].append("9300001")
        result = cap.build_baseline_from_passes(first, r.read_pass(), "2026-12-30T09:55:00")
        self.assertEqual((result["arrived_between_passes"], result["max_id"]), (1, 9300001))

    def test_read_capture_activate_snapshot_plan_claim_replan(self):
        root = tempfile.mkdtemp()
        try:
            path = os.path.join(root, "state", "activation.json")
            site = MockBrowser(load_polls=1, stale=True)
            r = reader(site)
            result = cap.build_baseline_from_passes(*r.read_two_passes(), "2026-12-30T09:55:00")
            st.create_from_capture(result, "2026-12-30T09:55:00", "Test Person", path, root)
            site.queues["New"] += ["9300001", "9300002"]
            site.meta.update({"9300001": {"country": "Germany"}, "9300002": {"country": "Germany"}})
            site.details.update({"9300001": detail("Dec 30, 2026, 10:05 AM"), "9300002": detail("Dec 30, 2026, 09:30 AM")})
            site.asked.clear()

            def plan():
                act = st.activation_for_snapshot(path, root)
                snap = r.snapshot_for(2, declared_source_filter="WITHOUT REPLACEMENT", activation=act)
                return s2.plan(snap, "flag_only_and_source", now=datetime.fromisoformat(snap["captured_at"]) + timedelta(seconds=30))
            first = plan()
            self.assertEqual([m["id"] for m in first["to_move"]], ["9300001"])
            self.assertEqual([m["id"] for m in first["ambiguous"]], ["9300002"])
            self.assertEqual([a for a in site.asked if a[0] == "open_order"], [("open_order", "9300001"), ("open_order", "9300002")])
            self.assertTrue(first["live_ready"])
            st.claim("9300001", 2, "2026-12-30T10:06:00", path, root)
            self.assertEqual(plan()["to_move"], [])                              # never planned twice
            self.assertEqual(st.pending_claims(path, root), ["9300001"])
        finally:
            shutil.rmtree(root, ignore_errors=True)


# =============================================================================== created at and module
class CreatedAtAndCandidates(unittest.TestCase):
    ACT = {"activated_at": "2026-12-30T09:55:00", "baseline_refs": ["9100500", "9100501"],
           "handled_refs": ["9300005"], "max_id": 9200445}

    def test_created_at_parsing(self):
        cases = {"Dec 28, 2026, 09:30 PM": "2026-12-28T21:30:00", "Dec 30, 2026, 12:05 AM": "2026-12-30T00:05:00",
                 "Dec 30, 2026, 12:05 PM": "2026-12-30T12:05:00", "Jan 1, 2027, 01:00 AM": "2027-01-01T01:00:00"}
        for text, iso in cases.items():
            with self.subTest(text=text):
                self.assertEqual(rd.parse_created_at(detail(text)), iso)
        for name, html in (("missing", "<html><body>nothing</body></html>"), ("twice", detail(times=2)),
                           ("bad month", detail("Foo 28, 2026, 09:30 PM")), ("bad hour", detail("Dec 28, 2026, 13:30 PM")),
                           ("bad date", detail("Feb 30, 2026, 09:30 PM")), ("sign in", "<h1>Welcome Back</h1>"), ("empty", "")):
            with self.subTest(case=name):
                with self.assertRaises(rd.ReaderError):
                    rd.parse_created_at(html)

    def test_only_candidates_are_ever_opened(self):
        site = MockBrowser(details={"9300001": detail("Dec 30, 2026, 10:05 AM"), "9300002": detail("Dec 30, 2026, 09:30 AM")})
        r = reader(site)
        orders = [{"ref": x} for x in ("9100500", "9150000", "9200445", "9300005", "9300001", "9300002")]
        self.assertEqual(r.candidates([o["ref"] for o in orders], self.ACT), ["9300001", "9300002"])
        out = r.with_created_at(orders, self.ACT)
        self.assertEqual(site.asked, [("open_order", "9300001"), ("open_order", "9300002")])
        self.assertEqual({o["ref"]: o.get("created_at") for o in out},
                         {"9100500": None, "9150000": None, "9200445": None, "9300005": None,
                          "9300001": "2026-12-30T10:05:00", "9300002": "2026-12-30T09:30:00"})
        self.assertNotIn("created_at", orders[4])

    def test_candidates_agree_with_the_planners_own_rule(self):
        r = reader(MockBrowser())
        refs = ["9100500", "9150000", "9200445", "9200446", "9300001", "9300005", "MOCK-TEXT"]
        cands = set(r.candidates(refs, self.ACT))
        for ref in refs:
            kind = s2._arrival({"id": ref, "created_at": "2026-12-30T10:05:00"}, "id", self.ACT)[0]
            self.assertEqual(ref in cands, kind != "historical", ref)

    def test_detail_reads_are_capped_and_ids_validated(self):
        site = MockBrowser(details={str(9300000 + i): detail() for i in range(10)})
        r = reader(site, max_detail_reads=3)
        for i in range(3):
            r.read_created_at(str(9300000 + i))
        with self.assertRaises(rd.ReaderError):
            r.read_created_at("9300003")
        for bad in ("123", "ABC1234", "12345678", None, 9300001):
            with self.assertRaises(rd.ReaderError):
                reader(MockBrowser()).read_created_at(bad)

    def test_a_detail_page_without_created_at_stops_the_run(self):
        r = reader(MockBrowser(details={"9300001": "<html><body>x</body></html>"}))
        with self.assertRaises(rd.ReaderError):
            r.with_created_at([{"ref": "9300001"}], self.ACT)


class Module(unittest.TestCase):
    def test_source_is_local_only_and_read_only(self):
        with open(os.path.join(HERE, "..", "workflows", "om_reader.py"), encoding="utf-8") as fh:
            src = fh.read()
        for banned in ("import requests", "urllib", "socket", "http.client", "subprocess", "selenium", "playwright",
                       "webbrowser", "smtplib", "password", "os.remove", ".post(", ".put(", ".delete(", "javascript",
                       "fetch(", ".click(", "api-request"):
            self.assertNotIn(banned, src)
        self.assertNotRegex(src, r"open\(")
        self.assertNotRegex(src, r"""['"][wax]\+?b?['"]\s*\)""")

    def test_errors_never_carry_page_text(self):
        secret = "ZZ-FAKE-CUSTOMER-TEXT"
        site = MockBrowser(details={"9300001": "<html><body>%s on a fake street</body></html>" % secret})
        try:
            reader(site).read_created_at("9300001")
        except rd.ReaderError as e:
            self.assertNotIn(secret, str(e))
            self.assertNotIn("fake street", str(e))
        else:
            self.fail("should have refused")


if __name__ == "__main__":
    unittest.main(verbosity=2)
