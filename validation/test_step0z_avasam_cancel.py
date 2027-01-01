"""AVASAM cancellation planner and guarded executor (MOCK data only: MOCK- ids). Nothing here presses anything."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "workflows"))
import avasam_cancel as ac  # noqa: E402
import avasam_import as ai  # noqa: E402
import om_reader as rd  # noqa: E402
from test_step0z_om_reader import list_page, row as html_row  # noqa: E402
from test_step0z_avasam_import import make_xlsx  # noqa: E402


def row(number, queue="In Progress", id_="9000001", labelled=False, shipped=False, cancelled=False, merged=False):
    return {"id": id_, "number": number, "status": queue, "labelled": labelled, "shipped": shipped,
            "cancelled": cancelled, "merged": merged}


class FakeCanceller:
    def __init__(self, boom=False):
        self.calls, self.boom = [], boom

    def cancel(self, order_id, reason):
        self.calls.append((order_id, reason))
        if self.boom:
            raise RuntimeError("page error")


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.led = ac.CancelLedger(os.path.join(self.d, "state", "cancel.json"))
        self.live = {"OM_CANCEL_LIVE": "1"}

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_only_an_exact_clear_in_progress_order_is_a_cancel(self):
        rows = [row("MOCK-1"), row("MOCK-2", cancelled=True), row("MOCK-3", labelled=True), row("MOCK-4", shipped=True),
                row("MOCK-5", queue="Packing"), row("MOCK-6", queue="Don't send"), row("MOCK-7", queue="Hold"),
                row("MOCK-8", id_="1"), row("MOCK-8", id_="2"), row("MOCK-9", labelled=None), row("MOCK-10", merged=True),
                row("MOCK-11", merged=None), row("MOCK-12 ", id_="3")]
        p = ac.plan(["MOCK-%d" % i for i in range(1, 13)] + ["MOCK-99"], rows, reason=70)
        d = {i["number"]: i["decision"] for i in p["items"]}
        self.assertEqual(d["MOCK-1"], "CANCEL")
        self.assertEqual(d["MOCK-2"], "SKIP_ALREADY_CANCELLED")
        for n in ("MOCK-3", "MOCK-4", "MOCK-5", "MOCK-6", "MOCK-7", "MOCK-8", "MOCK-9", "MOCK-10", "MOCK-11", "MOCK-12", "MOCK-99"):
            self.assertEqual(d[n], "MANUAL_REVIEW", n)        # labelled, shipped, other queues, ambiguous, unverified, merged, missing
        self.assertEqual([i["number"] for i in p["cancel"]], ["MOCK-1"])
        self.assertEqual(p["counts"], {"CANCEL": 1, "SKIP_ALREADY_CANCELLED": 1, "SKIP_ALREADY_ACTIONED": 0, "MANUAL_REVIEW": 11})

    def test_matching_is_exact_not_partial(self):
        p = ac.plan(["MOCK-1"], [row("MOCK-10"), row("xMOCK-1"), row("mock-1")], reason=70)
        self.assertEqual(p["items"][0]["decision"], "MANUAL_REVIEW")
        self.assertEqual(p["items"][0]["matches"], 0)

    def test_a_reason_is_never_assumed(self):
        p = ac.plan(["MOCK-1"], [row("MOCK-1")])
        self.assertEqual((p["cancel"][0]["number"], p["live_ready"]), ("MOCK-1", False))
        self.assertTrue(ac.plan(["MOCK-1"], [row("MOCK-1")], reason=70)["live_ready"])
        for bad in (0, 99, "70", True):
            with self.assertRaises(ac.CancelError):
                ac.plan(["MOCK-1"], [row("MOCK-1")], reason=bad)
        with self.assertRaises(ac.CancelError):
            ac.plan(["MOCK-1", "MOCK-1"], [row("MOCK-1")], reason=70)       # duplicate input

    def test_the_dry_run_presses_nothing_and_live_needs_every_gate(self):
        c = FakeCanceller()
        rows = [row("MOCK-1")]
        r = ac.execute("MOCK-1", ["MOCK-1"], rows, 70, c, self.led)
        self.assertEqual((r["result"], r["pressed"], c.calls), ("VERIFIED_DRY_RUN", False, []))
        kw = dict(dry_run=False, allow_live=True, env=self.live, approval=ac.approval_for("MOCK-1"))
        for name, bad in (("no allow_live", dict(allow_live=False)), ("no env", dict(env={})), ("no approval", dict(approval=None)),
                          ("move-style approval", dict(approval="approved:9000001")), ("other order", dict(approval=ac.approval_for("MOCK-2")))):
            with self.subTest(name), self.assertRaises(ac.CancelError):
                ac.execute("MOCK-1", ["MOCK-1"], rows, 70, c, self.led, **dict(kw, **bad))
        with self.assertRaises(ac.CancelError):
            ac.execute("MOCK-1", ["MOCK-1"], rows, None, c, self.led, **kw)  # no reason
        self.assertEqual((c.calls, self.led.claimed()), ([], set()))          # every refusal happened before any claim or press

    def test_live_presses_once_claims_first_and_never_repeats(self):
        c = FakeCanceller()
        kw = dict(dry_run=False, allow_live=True, env=self.live, approval=ac.approval_for("MOCK-1"))
        r = ac.execute("MOCK-1", ["MOCK-1"], [row("MOCK-1")], 70, c, self.led, **kw)
        self.assertEqual((r["pressed"], c.calls, self.led.claimed()), (True, [("9000001", 70)], {"MOCK-1"}))
        r2 = ac.execute("MOCK-1", ["MOCK-1"], [row("MOCK-1")], 70, c, self.led, **kw)      # a second run, same order
        self.assertEqual((r2["result"], r2["pressed"], len(c.calls)), ("SKIP_ALREADY_ACTIONED", False, 1))

    def test_a_failed_press_keeps_the_claim_and_is_not_retried(self):
        c = FakeCanceller(boom=True)
        kw = dict(dry_run=False, allow_live=True, env=self.live, approval=ac.approval_for("MOCK-1"))
        with self.assertRaises(RuntimeError):
            ac.execute("MOCK-1", ["MOCK-1"], [row("MOCK-1")], 70, c, self.led, **kw)
        self.assertEqual(self.led.claimed(), {"MOCK-1"})
        r = ac.execute("MOCK-1", ["MOCK-1"], [row("MOCK-1")], 70, c, self.led, **kw)
        self.assertEqual((r["result"], len(c.calls)), ("SKIP_ALREADY_ACTIONED", 1))

    def test_fresh_rows_stop_an_order_that_changed_since_the_plan(self):
        c = FakeCanceller()
        kw = dict(dry_run=False, allow_live=True, env=self.live, approval=ac.approval_for("MOCK-1"))
        for fresh in ([row("MOCK-1", labelled=True)], [row("MOCK-1", queue="Packing")], [], [row("MOCK-1", id_="1"), row("MOCK-1", id_="2")]):
            r = ac.execute("MOCK-1", ["MOCK-1"], fresh, 70, c, self.led, **kw)
            self.assertEqual((r["result"], r["pressed"]), ("MANUAL_REVIEW", False))
        self.assertEqual(c.calls, [])
        with self.assertRaises(ac.CancelError):
            ac.execute("MOCK-2", ["MOCK-1"], [row("MOCK-2")], 70, c, self.led, **kw)   # not in the CSV's cancelled list

    def test_the_reader_shows_only_the_states_a_row_proves(self):
        label = "<span class='om-label-pdf ms-1' title='Download the label (PDF)'></span>"
        carrier = "<span title='Label from Evri'></span>"
        shipped = "<span title='The channel has this order as shipped'>Shipped to channel</span>"
        multi = "<span class='small fw-bold'>Multi Line</span>"
        flag = "<span class='alert alert-dark list-flags'>zzzmerge_order</span>"
        html = list_page(html_row("9000001", label + shipped) + html_row("9000002", carrier + multi) + html_row("9000003", flag)
                         + html_row("9000004", ""), active="in-progress")
        r = {x["id"]: x for x in rd.parse_list_page(html)["rows"]}
        st = lambda i: (r[i]["labelled"], r[i]["shipped"], r[i]["merged"], r[i]["cancelled"])
        self.assertEqual(st("9000001"), (True, True, None, None))
        self.assertEqual(st("9000002"), (True, None, True, None))     # a missing Shipped badge is UNKNOWN, never "not shipped"
        self.assertEqual(st("9000003"), (None, None, None, None))     # the zzzmerge_order flag proves nothing: UNKNOWN
        self.assertEqual(st("9000004"), (None, None, None, None))     # nothing shown: everything UNKNOWN

    def test_unknown_shipped_or_merged_state_blocks_a_cancel_even_when_everything_else_is_clear(self):
        base = dict(id="9000001", number="MOCK-1", status="In Progress", labelled=False, shipped=False, cancelled=False, merged=False)
        self.assertEqual(ac.plan(["MOCK-1"], [base], reason=70)["items"][0]["decision"], "CANCEL")   # only fully VERIFIED states pass
        for k in ("labelled", "shipped", "cancelled", "merged"):
            with self.subTest(unknown=k):
                self.assertEqual(ac.plan(["MOCK-1"], [dict(base, **{k: None})], reason=70)["items"][0]["decision"], "MANUAL_REVIEW")

    def test_a_marker_outside_an_order_row_is_ignored(self):
        html = list_page(html_row("9000001", ""), active="in-progress").replace(
            "<ul class='list-group'>", "<ul class='list-group'><span class='om-label-pdf'></span>")
        self.assertIsNone(rd.parse_list_page(html)["rows"][0]["labelled"])

    def test_reader_rows_feed_the_planner_and_unverifiable_orders_go_to_a_person(self):
        label = "<span class='om-label-pdf'></span>"
        htmls = {"In Progress": list_page(html_row("9000001", label) + html_row("9000002", "") + html_row("9000003", label + "<span>Multi Line</span>"),
                                          active="in-progress")}

        class FakeReader:
            def read_all_rows(self):
                out = {}
                for q in rd.REQUIRED_QUEUES:
                    rows = [dict(x, status=q) for x in rd.parse_list_page(htmls[q])["rows"]] if q in htmls else []
                    out[q] = (len(rows), rows)
                return out
        # the mock rows carry order ids as numbers: map them to the CSV numbers
        reader = FakeReader()
        p = ac.plan_from_reader(reader, ["NO-9000001", "NO-9000002", "NO-9000003", "NO-9000099"], reason=70)
        d = {i["number"]: i["decision"] for i in p["items"]}
        self.assertEqual(set(d.values()), {"MANUAL_REVIEW"})       # labelled, unverifiable, merged and missing: all to a person
        self.assertEqual(p["cancel"], [])
        self.assertFalse(p["live_ready"])

    def test_the_stub_canceller_never_presses_and_a_damaged_ledger_stops(self):
        with self.assertRaises(ac.CancelError):
            ac.OMCanceller().cancel("1", 70)
        os.makedirs(os.path.dirname(self.led.path), exist_ok=True)
        with open(self.led.path, "w") as fh:
            fh.write("{}")
        with self.assertRaises(ac.CancelError):
            self.led.claimed()

    def test_only_csv_cancelled_orders_reach_the_planner(self):
        x = make_xlsx(os.path.join(self.d, "e.xlsx"), [["Order Id", "Order Status"], ["MOCK-1", "Cancelled"], ["MOCK-1", "Cancelled"],
                                                       ["MOCK-2", "Dispatch"], ["MOCK-3", "RETURN"], ["MOCK-4", "Cancelled"]])
        got = ai.read_batch(x, "Order Id", allowed_statuses=["Cancelled"])
        self.assertEqual(got["orders"], ["MOCK-1", "MOCK-4"])
        p = ac.plan(got["orders"], [row("MOCK-1"), row("MOCK-2"), row("MOCK-3")], reason=70)
        self.assertEqual([i["number"] for i in p["cancel"]], ["MOCK-1"])        # Dispatch and RETURN orders are never planned
        self.assertEqual(p["items"][1]["decision"], "MANUAL_REVIEW")           # MOCK-4 is not in the OM


if __name__ == "__main__":
    unittest.main()
