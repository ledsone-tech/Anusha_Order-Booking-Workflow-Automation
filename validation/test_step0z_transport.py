"""Tests for the rendered-browser transport (workflows/om_transport.py) through a MOCK DRIVER.
The mock driver models how the real OM page reacts to clicks on the verified targets (tabs, pager, Filter button,
a Source option, Apply Filter, Clear All). It fails the test on ANY click outside that set, it has no navigate, and
it records every press so the tests can prove nothing forbidden was ever pressed. Fake ids only; nothing live."""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import baseline_capture as cap  # noqa: E402
import integration as it  # noqa: E402
import om_reader as rd  # noqa: E402
import om_transport as tr  # noqa: E402
import step02_plan as s2  # noqa: E402
from test_step0z_om_reader import MockBrowser, TABCLS, VERIFIED, Clock, base_ids, detail  # noqa: E402

FORBIDDEN_UI = ("Save Filter", "Cancel", "Move", "Move all to In Progress", "Mark selected as resolved", "Delete",
                "Rule Run", "Shipment", "Shiped", "Update Inventory", "<<", ">>")
CLASS_QUEUE = {v: k for k, v in TABCLS.items()}


class MockDriver:
    """A stand-in for a real browser driver: six primitives, reacting like the page. No navigate on purpose."""

    def __init__(self, site):
        self.site = site
        self.site.target, self.site.mode = ("New", 1), "list"
        self.clicks, self.keys, self.order_paths, self.closed_order_tabs = [], [], [], 0
        self.snapshots = 0
        self.pressed_forbidden = []
        self.sign_in_after_snapshots = None
        self.order_open, self.order_id, self.order_pending = False, None, 0

    # ----- the six primitives
    def snapshot(self):
        self.snapshots += 1
        if self.sign_in_after_snapshots is not None and self.snapshots > self.sign_in_after_snapshots:
            return "<html><body><h1>Welcome Back</h1><p>Sign in to continue</p></body></html>"
        html = self.site._view()
        if self.site.pending > 0:
            self.site.pending -= 1
        return html

    def click(self, target):
        self.clicks.append((target.css, target.text, target.section))
        if target.text in FORBIDDEN_UI or "Save Filter" in target.css:
            self.pressed_forbidden.append(target)
        s, css, text = self.site, target.css, target.text
        if css.startswith("div.listing-tap div.tap."):
            s._begin("list", (CLASS_QUEUE[css.rsplit(".", 1)[1]], 1))                    # a tab switch keeps the filter
        elif css == tr.CSS_PAGE:
            n = int(text)
            if s.lose_filter_on_page == n:
                s.filter = None
            s._begin("list", (s.target[0], 1 if s.stuck_on_page_1 else n))
        elif css == tr.CSS_NEXT:
            s._begin("list", (s.target[0], 1 if s.stuck_on_page_1 else s.target[1] + 1))
        elif css == tr.CSS_FILTER and text == "Filter":
            s.panel, s.selected = True, None
        elif css == tr.CSS_OPTION and target.section == "Sources":
            s.selected = "AMAZON" if s.select_wrong else text
        elif css == tr.CSS_APPLY:
            s.panel = False
            if not s.ignore_apply:
                s.filter = s.selected
            s._begin("list", (s.target[0], 1))
        elif css == tr.CSS_CLEAR and text == "Clear All":
            if not s.clear_fails:
                s.filter = None
            s.panel, s.selected = False, None
            s._begin("list", (s.target[0], 1))
        else:
            raise AssertionError("unexpected click outside the verified set: %r" % ((css, text, target.section),))

    def key(self, name):
        if name != "Escape":
            raise AssertionError("only Escape may be pressed")
        self.keys.append(name)
        self.site.panel, self.site.selected = False, None

    def open_order_tab(self, path):
        if not re.fullmatch(r"/order/\d{7}", path):
            raise AssertionError("only an order detail path may be opened: %r" % path)
        self.order_paths.append(path)
        self.order_open, self.order_id, self.order_pending = True, path.rsplit("/", 1)[1], self.site.load_polls

    def order_snapshot(self):
        if not self.order_open:
            raise AssertionError("no order tab is open")
        if self.order_pending > 0:
            self.order_pending -= 1
            return "<html><body><div>Processing...</div></body></html>"
        return self.site.details.get(self.order_id, "<html><body>no such order</body></html>")

    def close_order_tab(self):
        self.order_open = False
        self.closed_order_tabs += 1


def stack(site=None, **tkw):
    site = site or MockBrowser()
    driver = MockDriver(site)
    sleeps = []
    tkw.setdefault("poll_delay", 0)
    transport = tr.OMTransport(driver, sleeps.append, **tkw)
    reader = rd.OMReader(transport, Clock(), sleeps.append, delay=0, poll_delay=0)
    return site, driver, transport, reader


def filter_site(n_wr=6, n_av=2, **kw):
    wr = [str(9310000 + i) for i in range(n_wr)]
    av = [str(9320000 + i) for i in range(n_av)]
    q = dict(base_ids(), New=base_ids()["New"] + wr + av)
    meta = {i: {"source": "WITHOUT REPLACEMENT"} for i in wr}
    meta.update({i: {"source": "AVASAM"} for i in av})
    return MockBrowser(queues=q, meta=meta, **kw), wr, av


# =============================================================================== the contract
class Contract(unittest.TestCase):
    def test_it_offers_exactly_the_readers_nine_actions_and_nothing_that_can_press(self):
        self.assertEqual(tr.OMTransport.ACTIONS, rd.OMReader.ACTIONS)
        public = {n for n in dir(tr.OMTransport) if not n.startswith("_")}
        self.assertEqual(public, set(rd.OMReader.ACTIONS) | {"ACTIONS"})
        for bad in ("click", "navigate", "post", "submit", "move", "delete", "save_filter", "execute_script", "get"):
            self.assertFalse(hasattr(tr.OMTransport, bad) or hasattr(tr, bad), bad)
        self.assertFalse(tr.LIVE_BROWSER_DRIVER_BUILT)

    def test_the_driver_must_offer_exactly_the_six_primitives(self):
        for missing in ("snapshot", "click", "key", "open_order_tab", "order_snapshot", "close_order_tab"):
            with self.subTest(missing=missing):
                broken = type("Broken", (MockDriver,), {missing: None})(MockBrowser())       # a throwaway subclass, not the shared mock
                with self.assertRaises(tr.TransportError):
                    tr.OMTransport(broken, lambda s: None)
        tr.OMTransport(MockDriver(MockBrowser()), lambda s: None)                              # the intact driver is accepted

    def test_a_driver_with_a_navigate_is_never_asked_to_navigate(self):
        class Watching(MockDriver):
            def navigate(self, url):
                raise AssertionError("the transport must never navigate (it would drop the filters)")
        site = MockBrowser()
        driver = Watching(site)
        transport = tr.OMTransport(driver, lambda s: None, poll_delay=0)
        reader = rd.OMReader(transport, Clock(), lambda s: None, delay=0, poll_delay=0)
        reader.read_two_passes()
        site2, wr, _ = filter_site()
        reader2 = rd.OMReader(tr.OMTransport(Watching(site2), lambda s: None, poll_delay=0), Clock(), lambda s: None, delay=0, poll_delay=0)
        reader2.snapshot_for(2, apply_source="WITHOUT REPLACEMENT")


# =============================================================================== the closed set
class ClosedSet(unittest.TestCase):
    def test_the_set_is_exactly_the_verified_selectors(self):
        self.assertEqual(len(tr.ALLOWED_CSS), 14)           # 12 + the two Step 9 options (user-approved 2027-01-01)
        self.assertEqual({tr.CSS_OPTION_WH, tr.CSS_OPTION_SM},
                         {"ul.list-unstyled li.col-6 div.ptb-1-custom", "span.ptb-1-custom.list.select"})
        self.assertEqual({c for c in tr.ALLOWED_CSS if c.startswith("div.listing-tap")},
                         {"div.listing-tap div.tap.%s" % c for c in tr.PATH_CLASS.values()})
        self.assertEqual(set(tr.PATH_CLASS), set(VERIFIED.values()))
        for c in tr.ALLOWED_CSS:
            self.assertFalse(any(w in c.lower() for w in tr.FORBIDDEN_TEXT if w not in ("cancel",)), c)

    def test_anything_else_is_refused_before_the_driver_is_touched(self):
        site, driver, transport, _ = stack()
        T = tr.Target
        bad = [T('button[title="Save Filter"]'), T('button[title="Cancel"]'), T("button", text="Save Filter"), T("button", text="Move"),
               T("button.move", text="Move all to In Progress"), T("a", text="Delete"), T("span", text="Mark selected as resolved"),
               T(tr.CSS_PAGE, text="<<"), T(tr.CSS_PAGE, text=">>"), T(tr.CSS_PAGE, text=">"), T(tr.CSS_PAGE, text="x"),
               T(tr.CSS_PAGE, text="0"), T(tr.CSS_PAGE, text="201"), T(tr.CSS_PAGE),
               T(tr.CSS_NEXT, text=">>"), T(tr.CSS_NEXT), T(tr.CSS_FILTER, text="Save Filter"), T(tr.CSS_FILTER, text="Cancel"), T(tr.CSS_FILTER),
               T(tr.CSS_OPTION, text="AMAZON", section="Sources"), T(tr.CSS_OPTION, text="AVASAM"), T(tr.CSS_OPTION, text="AVASAM", section="Channels"),
               T(tr.CSS_APPLY, text="Apply Filter"), T(tr.CSS_CLEAR, text="Move"), T(tr.CSS_CLEAR),
               T("div.listing-tap div.tap.dispatched"), T("div.listing-tap div.tap.new", text="New"),
               T("li.row.list a.small"), T("a[href]")]
        for t in bad:
            with self.subTest(target=repr(t)):
                with self.assertRaises(tr.TransportError):
                    transport._click(t)
        self.assertEqual((driver.clicks, driver.snapshots), ([], 0))

    def test_the_forbidden_word_layer_works_on_its_own(self):
        # unreachable through the builders (the shape check comes first), so prove it directly by widening the word list
        from unittest import mock
        site, driver, transport, _ = stack()
        with mock.patch.object(tr, "FORBIDDEN_TEXT", tr.FORBIDDEN_TEXT + ("filter", "clear")):
            for target in (tr.filter_button_target(), tr.clear_target(), tr.option_target("AVASAM")):
                with self.subTest(target=repr(target)):
                    if "filter" in (target.text or "").lower() or "clear" in (target.text or "").lower():
                        with self.assertRaises(tr.TransportError):
                            transport._click(target)
        self.assertEqual(driver.clicks, [])

    def test_a_title_naming_a_forbidden_action_is_refused_even_on_an_allowed_target(self):
        site, driver, transport, _ = stack()
        site.panel, site.target = True, ("New", 1)
        orig = site.render_panel
        site.render_panel = lambda: orig().replace("title='Apply Filter'", "title='Apply Filter and Save'")
        with self.assertRaises(tr.TransportError):                      # the exact-title selector no longer matches at all
            transport._click(tr.apply_target())
        self.assertEqual(driver.clicks, [])

    def test_exactly_one_match_is_required(self):
        site, driver, transport, _ = stack()
        # none: the panel is closed so there is no Apply Filter button
        with self.assertRaises(tr.TransportError):
            transport._click(tr.apply_target())
        # two: a duplicate Clear All
        site.filter = "AVASAM"
        orig = site.chips
        site.chips = lambda: orig() + orig()
        with self.assertRaises(tr.TransportError):
            transport._click(tr.clear_target())
        self.assertEqual(driver.clicks, [])

    def test_a_disabled_next_page_is_not_clicked(self):
        site, driver, transport, _ = stack(MockBrowser(queues=dict(base_ids(), New=base_ids()["New"][:30])))
        transport.open_list("/")
        driver.clicks.clear()
        with self.assertRaises(tr.TransportError):
            transport._click(tr.next_target())                          # one page only: ">" is disabled
        self.assertEqual(driver.clicks, [])

    def test_a_sign_in_page_is_never_clicked(self):
        site, driver, transport, _ = stack()
        driver.sign_in_after_snapshots = 0
        for call in (lambda: transport.open_list("/hold"), lambda: transport.open_filter_panel()):
            with self.assertRaises(tr.TransportError) as ctx:
                call()
            self.assertIn("sign-in", str(ctx.exception))
        self.assertEqual(driver.clicks, [])

    def test_the_matcher_scopes_by_section_and_by_exact_text(self):
        site = MockBrowser()
        site.panel, site.target = True, ("New", 1)
        tree = tr.parse_tree(site.render_panel())
        both = tr.find(tree, tr.Target(tr.CSS_OPTION, text="AVASAM"))
        scoped = tr.find(tree, tr.option_target("AVASAM"))
        self.assertEqual((len(both), len(scoped)), (2, 1))                                     # a decoy in Channels is ignored
        self.assertEqual(len(tr.find(tree, tr.Target(tr.CSS_OPTION, text="AVA", section="Sources"))), 0)       # exact text only
        self.assertEqual(len(tr.find(tree, tr.apply_target())), 1)
        self.assertEqual(len(tr.find(tree, tr.Target('button[title="Save Filter"]'))), 1)     # it exists on the page, we just never click it


# =============================================================================== tabs
class TabNavigation(unittest.TestCase):
    def test_each_queue_is_reached_by_its_own_tab_and_read_correctly(self):
        for queue, path in VERIFIED.items():
            with self.subTest(queue=queue):
                site, driver, _, reader = stack()
                badge, rows = reader.read_rows(queue)
                self.assertEqual(driver.clicks[0], ("div.listing-tap div.tap.%s" % tr.PATH_CLASS[path], None, None))
                self.assertEqual((badge, len(rows)), (len(site.queues[queue]),) * 2)
                self.assertTrue(all(r["status"] == queue for r in rows))

    def test_an_unknown_path_is_refused(self):
        site, driver, transport, _ = stack()
        for bad in ("/completed", "/settings/store", "https://order.example.test/", "", None, "/order/1234567"):
            with self.subTest(path=bad):
                with self.assertRaises(tr.TransportError):
                    transport.open_list(bad)
        self.assertEqual(driver.clicks, [])

    def test_tab_switches_keep_the_filter(self):
        site, driver, _, reader = stack(filter_site()[0])
        reader.apply_source_filter("AVASAM", "New")
        reader.read_rows("Packing")
        self.assertEqual(site.filter, "AVASAM")
        reader.clear_filters("Packing")


# =============================================================================== pagination
class Pagination(unittest.TestCase):
    def test_a_nine_page_queue_is_read_by_clicking_page_numbers_only(self):
        site, driver, _, reader = stack()
        q = reader.read_queue("Packing")
        self.assertEqual((len(q["pages"]), sum(p["showing"] for p in q["pages"])), (9, 446))
        clicks = driver.clicks[1:]
        self.assertEqual(clicks, [(tr.CSS_PAGE, str(n), None) for n in range(2, 10)])

    def test_when_the_wanted_page_is_not_shown_it_steps_forward_with_next_only(self):
        site = MockBrowser()
        site.pager_window = 1                                              # only the current page number is ever shown
        site, driver, transport, reader = stack(site)
        transport.open_list("/booking")
        driver.clicks.clear()
        html = transport.goto_page(4)
        self.assertEqual(site.target, ("Packing", 4))
        self.assertEqual(driver.clicks, [(tr.CSS_NEXT, ">", None)] * 3)    # 1 -> 2 -> 3 -> 4, never ">>"
        self.assertIn("Showing 50 orders", html)

    def test_a_whole_queue_is_readable_with_a_one_number_pager(self):
        site = MockBrowser()
        site.pager_window = 1
        _, driver, _, reader = stack(site)
        q = reader.read_queue("Packing")
        self.assertEqual(len({h for p in q["pages"] for h in p["hrefs"]}), 446)
        self.assertEqual([c for c in driver.clicks[1:]], [(tr.CSS_NEXT, ">", None)] * 8)

    def test_backward_unreachable_and_invalid_pages_are_refused(self):
        site, driver, transport, _ = stack()
        transport.open_list("/booking")
        transport.goto_page(5)
        driver.clicks.clear()
        with self.assertRaises(tr.TransportError):
            transport.goto_page(2)                                         # 2 is behind the window: no backward paging
        self.assertEqual(driver.clicks, [])                                # refused at once: not a single click was made
        with self.assertRaises(tr.TransportError):
            transport.goto_page(10)                                        # beyond the last page: next gets disabled
        for bad in (1, 0, -1, 201, True, "3", 3.0, None):
            with self.subTest(page=bad):
                with self.assertRaises(tr.TransportError):
                    transport.goto_page(bad)
        self.assertFalse([c for c in driver.clicks if c[1] in ("<<", ">>", "<")])

    def test_a_pager_that_does_not_advance_stops_instead_of_looping(self):
        site = MockBrowser()
        site.pager_window = 1
        site, driver, transport, _ = stack(site, max_polls=2)
        transport.open_list("/booking")
        site.stuck_on_page_1 = True
        with self.assertRaises(tr.TransportError) as ctx:
            transport.goto_page(3)
        self.assertIn("did not advance", str(ctx.exception))
        self.assertEqual(len([c for c in driver.clicks if c[0] == tr.CSS_NEXT]), 1)

    def test_a_page_without_a_readable_pager_is_refused(self):
        site, driver, transport, _ = stack()
        transport.open_list("/booking")
        site.render = lambda q, p: "<html><body><div class='row listing-tap'></div><span class='om-showing'>Showing 0 orders</span></body></html>"
        with self.assertRaises(tr.TransportError):
            transport.goto_page(2)


# =============================================================================== order tabs
class OrderTabs(unittest.TestCase):
    def test_an_order_opens_in_its_own_tab_and_the_list_is_untouched(self):
        site, driver, transport, reader = stack(MockBrowser(details={"9300001": detail("Dec 30, 2026, 10:05 AM"),
                                                                     "9300002": detail("Dec 30, 2026, 09:30 AM")}))
        transport.open_list("/hold")
        clicks = len(driver.clicks)
        self.assertEqual(reader.read_created_at("9300001"), "2026-12-30T10:05:00")
        self.assertEqual(reader.read_created_at("9300002"), "2026-12-30T09:30:00")
        self.assertEqual(driver.order_paths, ["/order/9300001", "/order/9300002"])
        self.assertEqual(len(driver.clicks), clicks)                                 # no click was needed or made
        self.assertEqual(driver.closed_order_tabs, 1)                                # the first tab closed before the second opened
        self.assertEqual(site.target, ("Hold", 1))                                   # the list tab never moved

    def test_leaving_the_order_returns_to_the_list(self):
        site, driver, transport, _ = stack(MockBrowser(details={"9300001": detail()}))
        transport.open_list("/hold")
        transport.open_order("9300001")
        self.assertIn("Created At", transport.current())
        transport.open_list("/queue")
        self.assertFalse(driver.order_open)
        self.assertIn("Showing", transport.current())

    def test_the_order_page_may_still_be_loading(self):
        site, driver, _, reader = stack(MockBrowser(details={"9300001": detail("Dec 30, 2026, 10:05 AM")}, load_polls=2))
        self.assertEqual(reader.read_created_at("9300001"), "2026-12-30T10:05:00")

    def test_bad_ids_never_reach_the_driver(self):
        site, driver, transport, _ = stack()
        for bad in ("123", "ABC1234", "12345678", None, 9300001, " 9300001", "9300001/delete", "../9300001"):
            with self.subTest(id=bad):
                with self.assertRaises(tr.TransportError):
                    transport.open_order(bad)
        self.assertEqual((driver.order_paths, driver.clicks), ([], []))

    def test_an_applied_filter_survives_reading_an_order(self):
        site, wr, av = filter_site()[0], None, None
        site.details["9320000"] = detail("Dec 30, 2026, 10:05 AM")
        _, driver, _, reader = stack(site)
        reader.apply_source_filter("AVASAM", "New")
        reader.read_created_at("9320000")
        self.assertEqual(reader.read_rows("New")[0], 2)
        reader.clear_filters("New")


# =============================================================================== the Source filter
class SourceFilter(unittest.TestCase):
    def test_snapshot_applies_reads_and_clears_with_only_the_verified_clicks(self):
        site, wr, _ = filter_site(n_wr=60, load_polls=2, stale=True)
        _, driver, _, reader = stack(site)
        snap = reader.snapshot_for(2, apply_source="WITHOUT REPLACEMENT")
        self.assertEqual((snap["om_source_filter"], snap["new_count"]), ("WITHOUT REPLACEMENT", 60))
        self.assertEqual(sorted(o["id"] for o in snap["orders"]), sorted(wr))
        self.assertIsNone(site.filter)
        kinds = [c[0] for c in driver.clicks]
        self.assertEqual(kinds[0], "div.listing-tap div.tap.new")
        self.assertIn(tr.CSS_FILTER, kinds)
        self.assertIn((tr.CSS_OPTION, "WITHOUT REPLACEMENT", "Sources"), driver.clicks)
        self.assertEqual(kinds[-1], tr.CSS_CLEAR)
        self.assertEqual(driver.pressed_forbidden, [])
        self.assertEqual(driver.keys, [])
        plan = s2.plan(snap, "flag_or_country_and_source", now=datetime.fromisoformat(snap["captured_at"]) + timedelta(seconds=30))
        self.assertEqual((plan["status"], plan["moves_executed"]), ("OK", 0))

    def test_the_option_is_taken_from_the_sources_section_not_the_decoy(self):
        site, _, av = filter_site()
        _, driver, _, reader = stack(site)
        reader.apply_source_filter("AVASAM", "New")
        self.assertEqual(site.selected, "AVASAM")
        self.assertIn((tr.CSS_OPTION, "AVASAM", "Sources"), driver.clicks)
        reader.clear_filters("New")

    def test_failures_restore_the_view_and_never_press_anything_forbidden(self):
        cases = {"apply did nothing": lambda s: setattr(s, "ignore_apply", True),
                 "wrong option selected": lambda s: setattr(s, "select_wrong", True)}
        for name, setup in cases.items():
            with self.subTest(case=name):
                site, _, _ = filter_site()
                setup(site)
                _, driver, _, reader = stack(site, max_polls=2)
                with self.assertRaises(rd.ReaderError):
                    reader.apply_source_filter("AVASAM", "New")
                self.assertEqual((site.filter, site.panel, reader._filter), (None, False, None))
                self.assertEqual(driver.pressed_forbidden, [])
        site, _, _ = filter_site()
        site.select_wrong = True
        _, driver, _, reader = stack(site, max_polls=2)
        with self.assertRaises(rd.ReaderError):
            reader.apply_source_filter("AVASAM", "New")
        self.assertFalse([c for c in driver.clicks if c[0] == tr.CSS_APPLY])              # Apply was never pressed
        self.assertEqual(driver.keys, ["Escape"])                                         # the panel was closed with Escape

    def test_losing_the_filter_mid_read_stops_the_snapshot_and_clears(self):
        site, _, _ = filter_site(n_wr=60)
        site.lose_filter_on_page = 2
        _, driver, _, reader = stack(site, max_polls=2)
        with self.assertRaises(rd.ReaderError):
            reader.snapshot_for(2, apply_source="WITHOUT REPLACEMENT")
        self.assertEqual((site.filter, reader._filter), (None, None))
        self.assertNotIn(tr.CSS_CLEAR, [c[0] for c in driver.clicks])                  # nothing was left to clear

    def test_a_clear_that_leaves_a_chip_keeps_the_reader_dirty(self):
        site, _, _ = filter_site()
        site.clear_fails = True
        _, driver, _, reader = stack(site, max_polls=2)
        reader.apply_source_filter("AVASAM", "New")
        with self.assertRaises(rd.ReaderError):
            reader.clear_filters("New")
        self.assertEqual(reader._filter, ("applied", "AVASAM"))
        with self.assertRaises(rd.ReaderError):
            reader.apply_source_filter("FAIRE", "New")

    def test_save_filter_and_the_sources_outside_the_whitelist_cannot_be_reached(self):
        site, driver, transport, reader = stack()
        for bad in ("AMAZON", "RESEND", "Save Filter", "avasam", "", None):
            with self.subTest(source=bad):
                with self.assertRaises(rd.ReaderError):
                    reader.apply_source_filter(bad, "New")
                with self.assertRaises(tr.TransportError):
                    transport.select_source(bad)
        self.assertEqual([c for c in driver.clicks if c[0] not in ("div.listing-tap div.tap.new",)], [])

    def test_escape_is_the_only_key_and_it_closes_the_panel_without_applying(self):
        site, driver, transport, _ = stack()
        transport.open_list("/")
        transport.open_filter_panel()
        self.assertTrue(site.panel)
        transport.close_filter_panel()
        self.assertEqual((driver.keys, site.panel, site.filter), (["Escape"], False, None))

    def test_a_page_without_a_filter_button_is_refused(self):
        site, driver, transport, _ = stack()
        site.render = lambda q, p: "<html><body><div class='row listing-tap'></div><span class='om-showing'>Showing 0 orders</span></body></html>"
        with self.assertRaises(tr.TransportError):
            transport.open_filter_panel()
        self.assertEqual(driver.clicks, [])


# =============================================================================== end to end through the transport
class EndToEnd(unittest.TestCase):
    def test_the_baseline_is_identical_through_the_transport_even_with_slow_script_and_stale_pages(self):
        direct = rd.OMReader(MockBrowser(), Clock(), lambda s: None, delay=0, poll_delay=0)
        plain = cap.build_baseline_from_passes(*direct.read_two_passes(), "2026-12-30T09:55:00")
        for kw in ({}, {"load_polls": 2}, {"load_polls": 3, "stale": True}):
            with self.subTest(mode=kw):
                site, driver, _, reader = stack(MockBrowser(**kw))
                got = cap.build_baseline_from_passes(*reader.read_two_passes(), "2026-12-30T09:55:00")
                self.assertEqual((got["baseline_refs"], got["max_id"], got["queues"]), (plain["baseline_refs"], plain["max_id"], plain["queues"]))
                self.assertEqual(driver.pressed_forbidden, [])
                self.assertEqual(driver.keys, [])
                allowed = set(tr.ALLOWED_CSS)
                self.assertTrue({c[0] for c in driver.clicks} <= allowed)
                self.assertEqual(driver.order_paths, [])

    def test_integration_results_match_the_direct_reader(self):
        def build():
            q = base_ids()
            q["New"] = q["New"] + ["9300001"]
            q["In Progress"] = q["In Progress"] + ["9300011"]
            return MockBrowser(queues=q, meta={"9300001": {"number": "FAKE-FAIRE-0001"}, "9300011": {"number": "900001-02-000001"}})
        expected = [{"source": "FAIRE", "ref": "FAKE-FAIRE-0001"}, {"source": "AVASAM", "ref": "900001-02-000001"}]
        direct = it.sync_report(rd.OMReader(build(), Clock(), lambda s: None, delay=0, poll_delay=0), expected)
        _, driver, _, reader = stack(build())
        via = it.sync_report(reader, expected)
        self.assertEqual(via["sync"]["overall"], direct["sync"]["overall"])
        self.assertEqual((via["sync"]["counts"], via["where"]), (direct["sync"]["counts"], direct["where"]))
        self.assertEqual(driver.pressed_forbidden, [])

    def test_a_sign_in_page_mid_run_stops_everything(self):
        site, driver, _, reader = stack()
        driver.sign_in_after_snapshots = 25
        with self.assertRaises(rd.ReaderError):
            reader.read_pass()
        clicks_at_stop = len(driver.clicks)
        with self.assertRaises(rd.ReaderError):
            reader.read_queue("New")
        self.assertEqual(len(driver.clicks), clicks_at_stop)                         # nothing clicked after the sign-in page

    def test_the_polling_is_bounded(self):
        site = MockBrowser(load_polls=10 ** 6)
        _, driver, transport, reader = stack(site, max_polls=3)
        with self.assertRaises(rd.ReaderError):
            transport.open_list("/hold")
            reader.read_queue("Hold")


class Module(unittest.TestCase):
    def test_source_is_local_only_and_cannot_navigate_or_run_scripts(self):
        with open(os.path.join(HERE, "..", "workflows", "om_transport.py"), encoding="utf-8") as fh:
            src = fh.read()
        for banned in ("import requests", "urllib", "socket", "http.client", "subprocess", "selenium", "playwright", "webbrowser",
                       "smtplib", "password", "os.remove", ".post(", "javascript", "execute_script", "evaluate(", "eval(", "exec(",
                       "navigate(", ".navigate", "goto(", "api-request", "fetch("):
            self.assertNotIn(banned, src)
        self.assertNotRegex(src, r"\bopen\(")
        self.assertEqual(src.count("driver.click("), 1)                              # one click site: the guarded one

    def test_builders_only_produce_closed_set_targets(self):
        built = [tr.tab_target(c) for c in tr.PATH_CLASS.values()] + [tr.page_target(2), tr.next_target(), tr.filter_button_target(),
                 tr.option_target("AVASAM"), tr.apply_target(), tr.clear_target()]
        for t in built:
            self.assertIn(t.css, tr.ALLOWED_CSS)
            self.assertTrue(tr.OMTransport._shape_ok(t), t)


if __name__ == "__main__":
    unittest.main(verbosity=2)
