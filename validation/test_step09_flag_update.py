"""Step 9 flag-update automation: MOCK executor only, plus REDACTED real-OM shapes (read-only, 2027-01-01).
No network, no OM, no real customer data. Proves dry-run default, exact-plan approval, duplicate protection and fail-closed stops."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import om_reader as rd  # noqa: E402
import om_transport as tr  # noqa: E402
import phase2_plan as p2  # noqa: E402
import phase2_reader as pr  # noqa: E402
import step09_flag_update as fu  # noqa: E402

FILTERS = list(p2.STEP9_FILTERS)

# Redacted from the real read-only run of 2027-01-01: 6 orders, Germany 3 + France 3, every flag Book from UK.
REAL_SHAPE = [("Germany", "Book from UK")] * 3 + [("France", "Book from UK")] * 3

# A real list row with every customer value replaced (structure and class names kept).
ROW = ("<html><body><div class='row text-center listing-tap'>"
       "<div class='tap new'>New <span class='badge'>0</span></div><div class='tap queue'>Queue <span class='badge'>0</span></div>"
       "<div class='tap in-progress active'>In Progress <span class='badge'>1</span></div><div class='tap booking'>Packing <span class='badge'>0</span></div>"
       "<div class='tap hold'>Hold <span class='badge'>0</span></div><div class='tap nosend'>Don't send <span class='badge'>0</span></div></div>"
       "<span class='om-showing'>Showing 1 orders</span>"
       "<div class='VuePagination'><ul class='pagination'><li class='page-item active'><a class='page-link active'>1</a></li></ul></div>"
       "<ul><li class='row pt-2 pb-2 border-bottom list'><label class='col-1'><input type='checkbox' value='9999999'></label>"
       "<div class='col-11'><div class='row'><div class='col-4'><a href='/order/9999999' class='small' target='_blank'>MOCK-ORDER</a>"
       "<span class='badge om-sku'> MOCK-SKU </span></div>"
       "<div class='col text-end'><span class='ms-2'><span class='alert small fw-bold list-flags alert-danger'>Book from UK"
       "<i class='glyphicon glyphicon-remove text-danger small'></i></span></span></div></div>"
       "<div class='col'><ul><li class='small'>Germany</li></ul></div></div></li></ul></body></html>")


def snap(pairs, filters=None):
    orders = [{"id": "MOCK-%d" % (i + 1), "country": c, "flag": f, "skus": ["MOCK-SKU"], "status": "In Progress"} for i, (c, f) in enumerate(pairs)]
    return {"queue": "In Progress", "count": len(orders), "orders": orders, "om_filters": filters or FILTERS, "page_state": "queue"}


def plan(pairs):
    return p2.plan_step9(snap(pairs))


class MockOM:
    """A fake OM holding flags; read_order and the executor both act on it."""
    is_mock = True

    def __init__(self, pairs, read_after=None):
        self.orders = {"MOCK-%d" % (i + 1): {"country": c, "flag": f} for i, (c, f) in enumerate(pairs)}
        self.writes, self.reads, self.read_after = [], [], read_after

    def read_order(self, oid):
        self.reads.append(oid)
        return dict(self.orders[oid])

    def set_flag(self, oid, flag):
        self.writes.append((oid, flag))
        self.orders[oid]["flag"] = self.read_after or flag


def go(pairs=REAL_SHAPE, om=None, **kw):
    step9 = plan(pairs)
    om = om or MockOM(pairs)
    built = fu.build_actions(step9, mock=True)["actions"]
    kw.setdefault("approval", fu.approval_for(built))
    kw.setdefault("ledger", fu.Ledger())
    return fu.run(step9, mode="execute", executor=om, read_order=om.read_order, mock=True, **kw), om


class Defaults(unittest.TestCase):
    def test_live_writes_are_not_built(self):
        self.assertFalse(fu.LIVE_WRITES_BUILT)
        self.assertFalse(p2.plan_step9(snap(REAL_SHAPE))["enabled"])

    def test_dry_run_is_the_default_and_touches_nothing(self):
        om = MockOM(REAL_SHAPE)
        r = fu.run(plan(REAL_SHAPE), executor=om, read_order=om.read_order, mock=True)
        self.assertEqual((r["status"], r["mode"], r["writes_executed"]), ("OK", "dry-run", 0))
        self.assertEqual(len(r["planned"]), 6)
        self.assertEqual((om.reads, om.writes), ([], []))
        self.assertTrue(r["approval_needed"].startswith(fu.APPROVAL_PREFIX))

    def test_real_shape_gives_six_candidates_none_refused(self):
        b = fu.build_actions(plan(REAL_SHAPE), mock=True)
        self.assertEqual((len(b["actions"]), b["refused"]), (6, []))


class Execute(unittest.TestCase):
    def test_exact_approval_on_a_mock_executes_and_verifies(self):
        r, om = go()
        self.assertEqual((r["status"], r["writes_executed"], len(r["done"])), ("OK", 6, 6))
        self.assertEqual({f["flag"] for f in om.orders.values()}, {"Book from DE"})

    def test_missing_or_wrong_approval_writes_nothing(self):
        for bad in (None, "", "approved", fu.APPROVAL_PREFIX + "000000000000", fu.APPROVAL_PREFIX):
            om = MockOM(REAL_SHAPE)
            r, _ = go(om=om, approval=bad)
            self.assertEqual((r["status"], om.writes), ("STOP", []), bad)

    def test_an_approval_for_another_plan_is_refused(self):
        other = fu.approval_for(fu.build_actions(plan(REAL_SHAPE[:5]), mock=True)["actions"])
        om = MockOM(REAL_SHAPE)
        r, _ = go(om=om, approval=other)
        self.assertEqual((r["status"], om.writes), ("STOP", []))

    def test_a_non_mock_executor_is_refused_because_live_writes_are_not_built(self):
        om = MockOM(REAL_SHAPE)
        om.is_mock = False
        r, _ = go(om=om)
        self.assertEqual((r["status"], om.writes, om.reads), ("STOP", [], []))

    def test_execute_needs_read_order_executor_and_ledger(self):
        step9 = plan(REAL_SHAPE)
        ap = fu.approval_for(fu.build_actions(step9, mock=True)["actions"])
        om = MockOM(REAL_SHAPE)
        for kw in ({"executor": None, "read_order": om.read_order, "ledger": fu.Ledger()},
                   {"executor": om, "read_order": None, "ledger": fu.Ledger()},
                   {"executor": om, "read_order": om.read_order, "ledger": None},
                   {"executor": om, "read_order": om.read_order, "ledger": {}}):
            self.assertEqual(fu.run(step9, mode="execute", approval=ap, mock=True, **kw)["status"], "STOP")
        self.assertEqual(om.writes, [])

    def test_live_style_ids_are_required_unless_mock(self):
        self.assertEqual(fu.build_actions(plan(REAL_SHAPE), mock=False)["actions"], [])      # MOCK-n is not a 7-digit id
        self.assertEqual(len(fu.build_actions(plan(REAL_SHAPE), mock=False)["refused"]), 6)

    def test_unknown_mode_stops(self):
        self.assertEqual(fu.run(plan(REAL_SHAPE), mode="live", mock=True)["status"], "STOP")


class PlanValidation(unittest.TestCase):
    def test_excluded_countries_and_unreadable_countries_are_never_actions(self):
        pairs = [("United States", "Book from UK"), ("Malta", "Book from UK"), (None, "Book from UK"), ("Germany", "Book from UK")]
        b = fu.build_actions(plan(pairs), mock=True)
        self.assertEqual([a["id"] for a in b["actions"]], ["MOCK-4"])

    def test_a_tampered_plan_with_an_excluded_country_is_refused(self):
        s = plan([("Germany", "Book from UK")])
        s["would_flag_to_DE"][0]["country"] = "Ireland"
        self.assertEqual(fu.build_actions(s, mock=True)["actions"], [])

    def test_only_book_from_uk_is_changed(self):
        b = fu.build_actions(plan([("Germany", "Book from FR"), ("Germany", None), ("Germany", "Book from UK")]), mock=True)
        self.assertEqual([a["id"] for a in b["actions"]], ["MOCK-3"])

    def test_duplicates_are_never_written(self):
        s = plan([("Germany", "Book from UK")])
        s["would_flag_to_DE"] = s["would_flag_to_DE"] * 2
        b = fu.build_actions(s, mock=True)
        self.assertEqual(b["actions"], [])

    def test_the_cap_refuses_the_whole_plan(self):
        r = fu.build_actions(plan([("Germany", "Book from UK")] * (fu.MAX_PER_RUN + 1)), mock=True)
        self.assertEqual(r["status"], "STOP")

    def test_a_plan_that_reports_executed_changes_or_is_not_ok_is_refused(self):
        s = plan(REAL_SHAPE)
        s["flag_changes_executed"] = 1
        self.assertEqual(fu.build_actions(s, mock=True)["status"], "STOP")
        self.assertEqual(fu.build_actions({"status": "STOP"}, mock=True)["status"], "STOP")
        self.assertEqual(fu.build_actions(None, mock=True)["status"], "STOP")

    def test_the_planner_itself_refuses_wrong_filters(self):
        s = p2.plan_step9(snap(REAL_SHAPE, filters=["Countries: United Kingdom", "Shipping Methods: International"]))
        self.assertEqual(fu.run(s, mock=True)["status"], "STOP")


class FailClosed(unittest.TestCase):
    def test_drift_before_the_write_stops_the_run_with_nothing_further_attempted(self):
        om = MockOM(REAL_SHAPE)
        om.orders["MOCK-2"]["flag"] = "Book from DE"           # changed by someone since the plan
        r, _ = go(om=om)
        self.assertEqual(r["status"], "STOP")
        self.assertEqual(om.writes, [("MOCK-1", "Book from DE")])
        self.assertEqual(r["not_attempted"], ["MOCK-3", "MOCK-4", "MOCK-5", "MOCK-6"])

    def test_a_country_that_changed_to_an_excluded_one_stops(self):
        om = MockOM(REAL_SHAPE)
        om.orders["MOCK-1"]["country"] = "Canada"
        r, _ = go(om=om)
        self.assertEqual((r["status"], om.writes), ("STOP", []))

    def test_a_bad_read_back_stops_and_is_not_marked_done(self):
        om = MockOM(REAL_SHAPE, read_after="Book from UK")
        led = fu.Ledger()
        r, _ = go(om=om, ledger=led)
        self.assertEqual((r["status"], len(om.writes)), ("STOP", 1))
        self.assertEqual(led.data, {"MOCK-1": "attempted"})

    def test_an_unexpected_error_stops_and_is_never_retried(self):
        om = MockOM(REAL_SHAPE)
        def boom(oid, flag):
            om.writes.append((oid, flag))
            raise RuntimeError("page changed")
        om.set_flag = boom
        r, _ = go(om=om)
        self.assertEqual((r["status"], len(om.writes)), ("STOP", 1))

    def test_nothing_to_do_is_a_no_op(self):
        r, om = go(pairs=[("United States", "Book from UK")])
        self.assertEqual((r["status"], om.writes), ("OK", []))


class DuplicateProtection(unittest.TestCase):
    def test_a_second_run_never_writes_an_order_twice(self):
        led = fu.Ledger()
        om = MockOM(REAL_SHAPE)
        go(om=om, ledger=led)
        self.assertEqual(len(om.writes), 6)
        om2 = MockOM(REAL_SHAPE)                                 # same plan against orders still showing Book from UK
        r, _ = go(om=om2, ledger=led)
        self.assertEqual((om2.writes, len(r["skipped"])), ([], 6))

    def test_an_attempted_but_unconfirmed_order_blocks_the_run(self):
        led = fu.Ledger()
        led.mark("MOCK-3", "attempted")
        om = MockOM(REAL_SHAPE)
        r, _ = go(om=om, ledger=led)
        self.assertEqual((r["status"], om.writes), ("STOP", []))

    def test_the_ledger_survives_a_restart_and_rejects_bad_files(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ledger.json")
            led = fu.Ledger(path)
            om = MockOM(REAL_SHAPE)
            go(om=om, ledger=led)
            self.assertEqual(len(fu.Ledger(path).data), 6)
            om2 = MockOM(REAL_SHAPE)
            go(om=om2, ledger=fu.Ledger(path))
            self.assertEqual(om2.writes, [])
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"MOCK-1": "weird"}')
            with self.assertRaises(fu.Stop):
                fu.Ledger(path)
        with self.assertRaises(fu.Stop):
            fu.Ledger("https://order.example.test/ledger")


class RealMarkupShapes(unittest.TestCase):
    """Redacted real row structure: how a Booking Flag is shown, and that no click target can reach it."""

    def test_the_real_row_shape_parses_with_the_flag_and_country(self):
        o = pr.parse_orders(ROW, "In Progress")["orders"][0]
        self.assertEqual((o["country"], o["flag"], o["skus"]), ("Germany", "Book from UK", ["MOCK-SKU"]))

    def test_the_only_flag_control_on_the_list_is_a_remove_icon_and_is_unreachable(self):
        self.assertIn("glyphicon-remove", ROW)
        for css in tr.ALLOWED_CSS:
            self.assertNotIn("glyphicon", css)
            self.assertNotIn("list-flags", css)
            self.assertNotIn("li.row", css)
        for css in ("span.list-flags", "i.glyphicon-remove", "span.alert"):
            self.assertFalse(tr.OMTransport._shape_ok(tr.Target(css)))

    def test_no_list_toolbar_button_is_clickable(self):
        for title in ("Shipment", "Move", "Shiped", "Soldlist", "Packlist", "Instruction/Jobsheet", "Delete", "Rule Run",
                      "Update Inventory", "Refresh Selro Orders", "Save Filter", "Cancel"):
            self.assertFalse(tr.OMTransport._shape_ok(tr.Target("button", text=title)), title)
        self.assertTrue(tr.OMTransport._shape_ok(tr.Target(tr.CSS_FILTER, text="Filter")))


if __name__ == "__main__":
    unittest.main()
