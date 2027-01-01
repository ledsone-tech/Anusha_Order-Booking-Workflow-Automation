"""Step 9 view-only filter (Warehouses = F2&F3 + Shipping Methods = International) through a MOCK OM and MOCK DRIVER.
Proves: only those two extra options can be clicked, in that order, in their own sections; nothing is saved; the chips are
verified; failures and Clear All restore the view. Fake ids only; nothing live."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import om_reader as rd  # noqa: E402
import om_transport as tr  # noqa: E402
from test_step0z_om_reader import MockBrowser, Clock, base_ids  # noqa: E402
from test_step0z_transport import MockDriver  # noqa: E402

OPTION_CSS = (tr.CSS_OPTION, tr.CSS_OPTION_WH, tr.CSS_OPTION_SM)
CHIP = "<span class='alert alert-primary p-1 rounded-1 me-2 mb-1 small select'>%s <i class='glyphicon glyphicon-remove'></i></span>"


class Site(MockBrowser):
    """Two-section panel. `chosen` = options selected in the panel; `applied` = the applied filter."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.chosen, self.applied, self.chip_override = [], [], None

    def ids(self, queue):
        if not self.applied:
            return self.queues[queue]
        return [i for i in self.queues[queue] if self.meta.get(i, {}).get("step9")]

    def chips(self):
        if not self.applied:
            return "<div></div>"
        labels = self.chip_override if self.chip_override is not None else [l.lower() if l == "International" else l for l in self.applied]   # the real OM shows it lower-case
        return ("<div class='d-flex flex-wrap mb-1 mt-2'>%s<span class='small text-primary pt-2 select'>Clear All</span></div>"
                % "".join(CHIP % label for label in labels))

    def render_panel(self):
        q, p = self.target if self.target else ("New", 1)
        opt = "<li class='col-4'><div class='border-bottom border-light ps-2 ptb-1-custom noselect text-truncate list%s'>%s</div></li>"

        def sec(name, labels):
            return ("<div class='border p-2 rounded-2'><h6 class='border-bottom mb-2 pb-2 small'>%s</h6><ul class='list-unstyled row'>%s</ul></div>"
                    % (name, "".join((opt if name == "Sources" else opt.replace("col-4", "col-6")) % (" selected" if label in self.chosen else "", label) for label in labels)))

        def spans(name, labels):                       # Shipping Methods are bare spans, as on the real panel
            return ("<div class='border rounded-2 pt-2'><h6 class='border-bottom mb-2 pb-2 small'>%s</h6>%s</div>"
                    % (name, "".join("<span class='ps-2 ptb-1-custom d-inline-block list select mb-1 alert alert-warning%s'>%s</span>"
                                     % (" selected" if label in self.chosen else "", label) for label in labels)))
        panel = ("<div class='small'><button title='Save Filter'></button><button title='Cancel'></button>"
                 "<button title='Apply Filter'></button>" + sec("Warehouses", ["UK Unit3", "F2&F3"]) +
                 spans("Shipping Methods", ["Firstclass", "International"]) + sec("Sources", ["AVASAM", "WITHOUT REPLACEMENT"]) + "</div>")
        return self.render(q, p).replace("</body>", panel + "</body>")


class Driver(MockDriver):
    def click(self, target):
        s = self.site
        if target.css in (tr.CSS_OPTION, tr.CSS_OPTION_WH, tr.CSS_OPTION_SM, tr.CSS_FILTER, tr.CSS_APPLY, tr.CSS_CLEAR):
            self.clicks.append((target.css, target.text, target.section))
            if target.css in (tr.CSS_OPTION, tr.CSS_OPTION_WH, tr.CSS_OPTION_SM):
                s.chosen = list(s.chosen) + [target.text]
            elif target.css == tr.CSS_FILTER:
                s.panel = True
                s.chosen = list(getattr(self, "stale", []))
            elif target.css == tr.CSS_APPLY:
                s.panel, s.applied = False, list(s.chosen)
                s._begin("list", (s.target[0], 1))
            else:
                s.applied, s.chosen, s.panel = ([] if not getattr(s, "clear_fails", False) else s.applied), [], False
                s._begin("list", (s.target[0], 1))
            return
        super().click(target)

    def key(self, name):
        super().key(name)
        self.site.chosen = []


def stack(**kw):
    ids = [str(9400000 + i) for i in range(5)]
    q = dict(base_ids(), **{"In Progress": base_ids()["In Progress"] + ids})
    site = Site(queues=q, meta={i: {"step9": True} for i in ids})
    site.target, site.mode = ("In Progress", 1), "list"
    driver = Driver(site)
    transport = tr.OMTransport(driver, lambda s: None, poll_delay=0)
    reader = rd.OMReader(transport, Clock(), lambda s: None, delay=0, poll_delay=0, **kw)
    return site, driver, transport, reader


class Step9View(unittest.TestCase):
    def test_apply_selects_only_the_two_options_in_their_sections_then_clear_restores(self):
        site, driver, _, r = stack()
        r.apply_step9_view_filters("In Progress")
        self.assertEqual(site.applied, ["F2&F3", "International"])
        option_clicks = [c for c in driver.clicks if c[0] in OPTION_CSS]
        self.assertEqual(option_clicks, [(tr.CSS_OPTION_WH, "F2&F3", "Warehouses"),
                                         (tr.CSS_OPTION_SM, "International", "Shipping Methods")])
        self.assertEqual(r.read_rows("In Progress")[0], 5)
        r.clear_filters("In Progress")
        self.assertEqual((site.applied, r._filter, r._chips_expected), ([], None, None))
        self.assertEqual(driver.pressed_forbidden, [])
        self.assertEqual(driver.keys, [])

    def test_only_view_controls_are_ever_pressed(self):
        site, driver, _, r = stack()
        r.apply_step9_view_filters("In Progress")
        r.clear_filters("In Progress")
        allowed = (tr.CSS_FILTER, tr.CSS_OPTION_WH, tr.CSS_OPTION_SM, tr.CSS_APPLY, tr.CSS_CLEAR)
        self.assertFalse([c for c in driver.clicks if c[0] not in allowed and not c[0].startswith("div.listing-tap")])

    def test_wrong_chips_are_an_error_and_the_view_is_cleared(self):
        site, driver, _, r = stack(max_polls=2)
        site.chip_override = ["F2&F3", "Firstclass"]   # also covers the right text in the wrong case: "International"
        with self.assertRaises(rd.ReaderError):
            r.apply_step9_view_filters("In Progress")
        self.assertEqual((site.applied, r._filter), ([], None))

    def test_a_failed_clear_keeps_the_verified_chip_labels_as_a_list(self):
        site, driver, _, r = stack(max_polls=2)
        r.apply_step9_view_filters("In Progress")
        site.clear_fails = True
        with self.assertRaises(rd.ReaderError):
            r.clear_filters("In Progress")
        self.assertEqual((r._filter[0], r._chips_expected), ("applied", ["F2&F3", "international"]))   # still dirty: a new filter is refused
        with self.assertRaises(rd.ReaderError):
            r.apply_step9_view_filters("In Progress")
        site.clear_fails = False
        r.clear_filters("In Progress")
        self.assertEqual((site.applied, r._filter), ([], None))

    def test_the_chip_case_is_exact(self):
        site, driver, _, r = stack(max_polls=2)
        site.chip_override = ["F2&F3", "International"]        # the real OM shows 'international'
        with self.assertRaises(rd.ReaderError):
            r.apply_step9_view_filters("In Progress")
        self.assertEqual(site.applied, [])

    def test_a_stale_panel_selection_stops_before_any_option_click(self):
        site, driver, _, r = stack()
        driver.stale = ["WITHOUT REPLACEMENT"]
        with self.assertRaises(rd.ReaderError):
            r.apply_step9_view_filters("In Progress")
        self.assertFalse([c for c in driver.clicks if c[0] in OPTION_CSS])
        self.assertFalse(site.panel)                                       # the panel was closed again

    def test_an_existing_filter_is_never_touched(self):
        site, driver, _, r = stack()
        site.applied = ["AVASAM"]
        with self.assertRaises(rd.ReaderError):
            r.apply_step9_view_filters("In Progress")
        self.assertFalse([c for c in driver.clicks if c[0] in (tr.CSS_FILTER, tr.CSS_APPLY, tr.CSS_CLEAR) or c[0] in OPTION_CSS])

    def test_the_gate_allows_only_the_two_options_in_order(self):
        site, driver, _, r = stack()
        r._do("open_list", "/inprogress")
        r._do("open_filter_panel", None)
        r._filter = "panel"
        with self.assertRaises(rd.ReaderError):
            r._do("select_source", "International")            # the second option cannot come first
        for bad in ("Firstclass", "UK Unit3", "Save Filter", "f2&f3", "F2&F3 ", None, 7):
            with self.subTest(bad=bad), self.assertRaises(rd.ReaderError):
                r._do("select_source", bad)
        r._do("select_source", "F2&F3")
        r._filter = ("selected", "F2&F3")
        with self.assertRaises(rd.ReaderError):
            r._do("select_source", "F2&F3")                     # not twice
        with self.assertRaises(rd.ReaderError):
            r._do("select_source", "UK Unit3")
        r._do("select_source", "International")
        r._filter = ("selected", rd.STEP9_VIEW_OPTIONS)
        with self.assertRaises(rd.ReaderError):
            r._do("select_source", "International")             # nothing after the second

    def test_the_source_filter_cannot_be_used_for_the_new_options(self):
        _, _, _, r = stack()
        for name in ("F2&F3", "International"):
            with self.assertRaises(rd.ReaderError):
                r.apply_source_filter(name, "In Progress")

    def test_transport_shape_allows_each_option_only_in_its_own_section(self):
        def ok(t, s, css=None):
            css = css or {"F2&F3": tr.CSS_OPTION_WH, "International": tr.CSS_OPTION_SM}.get(t, tr.CSS_OPTION)
            return tr.OMTransport._shape_ok(tr.Target(css, text=t, section=s))
        self.assertTrue(ok("F2&F3", "Warehouses"))
        self.assertTrue(ok("International", "Shipping Methods"))
        self.assertTrue(ok("AVASAM", "Sources"))
        # each new selector is valid for exactly ONE option; the other selectors never carry the new options
        self.assertFalse(ok("International", "Shipping Methods", tr.CSS_OPTION_WH))
        self.assertFalse(ok("F2&F3", "Warehouses", tr.CSS_OPTION_SM))
        self.assertFalse(ok("F2&F3", "Warehouses", tr.CSS_OPTION))
        self.assertFalse(ok("International", "Shipping Methods", tr.CSS_OPTION))
        for t in ("UK Unit3", "Firstclass", "Book from DE", "Save Filter"):
            self.assertFalse(ok(t, "Warehouses", tr.CSS_OPTION_WH))
            self.assertFalse(ok(t, "Shipping Methods", tr.CSS_OPTION_SM))
        for t, s in (("F2&F3", "Sources"), ("F2&F3", "Shipping Methods"), ("International", "Warehouses"),
                     ("International", "Sources"), ("UK Unit3", "Warehouses"), ("Firstclass", "Shipping Methods"),
                     ("F2&F3", None), ("Save Filter", "Warehouses"), ("Book from DE", "Booking Flags"),
                     ("Wrong Sku", "Some Filters")):
            with self.subTest(t=t, s=s):
                self.assertFalse(ok(t, s))

    def test_a_decoy_option_in_another_section_is_not_found(self):
        site, _, _, _ = stack()
        html = site.render("In Progress", 1).replace("</body>", (
            "<div class='small'><button title='Apply Filter'></button><button title='Cancel'></button>"
            "<div><h6>Channels</h6><ul class='list-unstyled row'><li class='col-4'>"
            "<div class='ptb-1-custom list'>F2&F3</div></li></ul></div></div></body>"))
        self.assertEqual(tr.find(tr.parse_tree(html), tr.option_target("F2&F3")), [])

    def test_the_css_click_set_grew_by_exactly_the_two_step9_selectors(self):
        self.assertEqual(len(tr.ALLOWED_CSS), 6 + 8)          # 6 queue tabs + page, next, filter, option, 2 Step 9 options, apply, clear


if __name__ == "__main__":
    unittest.main()
