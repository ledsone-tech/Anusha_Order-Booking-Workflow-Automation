"""Tests for the reader <-> Step 3/4/5 <-> store integration (workflows/integration.py), on the mock browser.
Fake ids and fake order numbers only. Nothing live, nothing moved: a "move" in these tests is the mock site being
edited, standing in for a person doing it."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import activation_store as st  # noqa: E402
import baseline_capture as cap  # noqa: E402
import integration as it  # noqa: E402
import om_reader as rd  # noqa: E402
import step03_sync_check as s3  # noqa: E402
import step04_plan as s4  # noqa: E402
import step05_plan as s5  # noqa: E402
from test_step0z_om_reader import MockBrowser, base_ids, detail, reader  # noqa: E402

FAIRE = ["FAKE-FAIRE-0001", "FAKE-FAIRE-0002"]                 # Faire's real number format has not been seen
AVASAM = ["900001-02-000001", "900001-02-000002"]              # the 6-2-6 digit shape seen on an Avasam order
IDS = {"F1": "9300001", "F2": "9300002", "A1": "9300011", "A2": "9300012"}


def make(faire_in="New", avasam_in="In Progress", drop=(), extra_meta=None, **site_kw):
    """A mock OM holding the two Faire and two Avasam orders, each in the queue named (or dropped)."""
    q = base_ids()
    meta = {IDS["F1"]: {"number": FAIRE[0]}, IDS["F2"]: {"number": FAIRE[1]},
            IDS["A1"]: {"number": AVASAM[0]}, IDS["A2"]: {"number": AVASAM[1]}}
    meta.update(extra_meta or {})
    for key, where in (("F1", faire_in), ("F2", faire_in), ("A1", avasam_in), ("A2", avasam_in)):
        if key not in drop:
            q[where] = q[where] + [IDS[key]]
    return MockBrowser(queues=q, meta=meta, **site_kw)


def expected_list():
    return [{"source": "FAIRE", "ref": n} for n in FAIRE] + [{"source": "AVASAM", "ref": n} for n in AVASAM]


def fresh(snap, seconds=30):
    return datetime.fromisoformat(snap["captured_at"]) + timedelta(seconds=seconds)


class SyncReport(unittest.TestCase):
    def test_everything_arrived_where_the_document_says(self):
        site = make()
        r = it.sync_report(reader(site), expected_list())
        sync = r["sync"]
        self.assertEqual((sync["status"], sync["overall"], sync["counts"]["SYNCED"]), ("OK", "READY", 4))
        self.assertEqual((sync["step4_candidates"], sync["step5_candidates"]), (sorted(FAIRE), sorted(AVASAM)))
        self.assertEqual(r["where"][FAIRE[0]], [("New", IDS["F1"])])
        self.assertEqual(r["where"][AVASAM[1]], [("In Progress", IDS["A2"])])
        self.assertEqual(sync["changes_made"], 0)
        self.assertEqual({a for a, _ in site.asked}, {"open_list", "goto_page"})      # nothing opened, nothing pressed
        self.assertEqual(len(site.asked), 17)                                          # all six queues, page by page

    def test_an_order_that_has_not_arrived_means_wait(self):
        r = it.sync_report(reader(make(drop=("F2",))), expected_list())
        self.assertEqual((r["sync"]["overall"], r["sync"]["counts"]["NOT_YET"], r["sync"]["counts"]["SYNCED"]), ("WAIT", 1, 3))

    def test_an_order_found_in_an_unexpected_queue_is_wrong_status_not_missing(self):
        r = it.sync_report(reader(make(avasam_in="Hold")), expected_list())
        self.assertEqual((r["sync"]["overall"], r["sync"]["counts"]["WRONG_STATUS"], r["sync"]["counts"]["NOT_YET"]), ("REVIEW", 2, 0))
        self.assertEqual(r["where"][AVASAM[0]], [("Hold", IDS["A1"])])
        r = it.sync_report(reader(make(faire_in="Packing")), expected_list())            # a queue the checker never expects
        self.assertEqual((r["sync"]["overall"], r["sync"]["counts"]["WRONG_STATUS"]), ("REVIEW", 2))

    def test_the_same_number_on_two_rows_is_a_duplicate(self):
        site = make()
        site.queues["New"].append("9300021")
        site.meta["9300021"] = {"number": FAIRE[0]}
        r = it.sync_report(reader(site), expected_list())
        self.assertEqual((r["sync"]["overall"], r["sync"]["counts"]["DUPLICATE_IN_OM"]), ("REVIEW", 1))
        self.assertEqual(len(r["where"][FAIRE[0]]), 2)

    def test_a_number_listed_under_two_sources_is_never_guessed(self):
        both = expected_list() + [{"source": "AVASAM", "ref": FAIRE[0]}]
        r = it.sync_report(reader(make()), both)
        self.assertEqual(r["sync"]["overall"], "WAIT")
        self.assertEqual((r["sync"]["counts"]["NOT_YET"], r["sync"]["counts"]["SYNCED"]), (2, 3))   # the AMBIGUOUS row matches neither key

    def test_unlisted_rows_never_become_extras_or_candidates(self):
        r = it.sync_report(reader(make()), expected_list())
        self.assertEqual(r["sync"]["extra"], [])
        self.assertEqual(r["sync"]["counts"], {"SYNCED": 4, "NOT_YET": 0, "WRONG_STATUS": 0, "DUPLICATE_IN_OM": 0})

    def test_a_restricted_queue_list_reads_only_those_queues(self):
        site = make()
        it.sync_report(reader(site), expected_list(), queues=("New", "In Progress"))
        self.assertEqual({p for a, p in site.asked if a == "open_list"}, {"/", "/inprogress"})
        with self.assertRaises(rd.ReaderError):
            it.sync_report(reader(make()), expected_list(), queues=("Dispatched",))

    def test_the_expected_list_is_validated(self):
        for bad in ([{"source": "AMAZON", "ref": "x"}], [{"source": "FAIRE", "ref": ""}], [{"source": "FAIRE", "ref": "  "}],
                    [{"source": "FAIRE", "ref": 7}], ["FAKE"], [{"ref": "x"}]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    it.sync_report(reader(make()), bad)


class PlanInputs(unittest.TestCase):
    def test_step5_plans_only_the_uploaded_avasam_orders(self):
        site = make()
        snap, expected, report = it.plan_inputs(reader(site), 5, AVASAM)
        self.assertEqual((snap["queue_count"], snap["uploaded_refs"], expected), (124, [IDS["A1"], IDS["A2"]], None))
        self.assertEqual(sorted(o["ref"] for o in snap["orders"] if o["source"] == "AVASAM"), [IDS["A1"], IDS["A2"]])
        self.assertEqual(sum(1 for o in snap["orders"] if o["source"] is None), 122)    # every other In Progress order
        self.assertEqual(report, {"ambiguous": [], "elsewhere": {}, "missing": []})
        plan = s5.plan(snap, now=fresh(snap))
        self.assertEqual((plan["status"], plan["overall"], sorted(m["ref"] for m in plan["to_move"])),
                         ("OK", "READY_TO_PLAN", [IDS["A1"], IDS["A2"]]))
        self.assertEqual(plan["moves_executed"], 0)

    def test_step5_waits_when_a_listed_order_is_missing(self):
        snap, _, report = it.plan_inputs(reader(make(drop=("A2",))), 5, AVASAM)
        self.assertEqual((snap["uploaded_refs"], report["missing"]), ([IDS["A1"], it.UNMATCHED + AVASAM[1]], [AVASAM[1]]))
        plan = s5.plan(snap, now=fresh(snap))
        self.assertEqual((plan["overall"], plan["to_move"], plan["not_yet_in_om"]), ("WAIT", [], [it.UNMATCHED + AVASAM[1]]))
        self.assertEqual([m["ref"] for m in plan["held_back"]], [IDS["A1"]])

    def test_step4_plans_only_the_accepted_faire_orders(self):
        snap, expected, report = it.plan_inputs(reader(make()), 4, FAIRE)
        self.assertEqual((snap["new_count"], [e["ref"] for e in expected], {e["source"] for e in expected}),
                         (59, [IDS["F1"], IDS["F2"]], {"FAIRE"}))
        plan = s4.plan(snap, "expected_list_only", expected, now=fresh(snap))
        self.assertEqual((plan["status"], plan["overall"], sorted(m["ref"] for m in plan["to_move"])),
                         ("OK", "READY_TO_PLAN", [IDS["F1"], IDS["F2"]]))
        self.assertEqual(report["missing"], [])

    def test_step4_waits_and_says_where_when_an_accepted_order_is_in_another_queue(self):
        site = make()
        site.queues["New"].remove(IDS["F2"])
        site.queues["Hold"].append(IDS["F2"])
        snap, expected, report = it.plan_inputs(reader(site), 4, FAIRE)
        self.assertEqual(report["elsewhere"], {FAIRE[1]: "Hold"})
        plan = s4.plan(snap, "expected_list_only", expected, now=fresh(snap))
        self.assertEqual((plan["overall"], plan["to_move"]), ("WAIT", []))
        self.assertEqual(plan["not_yet_synced"], [it.UNMATCHED + FAIRE[1]])

    def test_a_number_on_two_rows_is_never_planned(self):
        site = make()
        site.queues["New"].append("9300021")
        site.meta["9300021"] = {"number": FAIRE[0]}
        snap, expected, report = it.plan_inputs(reader(site), 4, FAIRE)
        self.assertEqual(report["ambiguous"], [FAIRE[0]])
        self.assertEqual(expected[0], {"source": "FAIRE", "ref": it.UNMATCHED + FAIRE[0]})        # carried as a placeholder, never an id
        plan = s4.plan(snap, "expected_list_only", expected, now=fresh(snap))
        self.assertEqual((plan["overall"], plan["to_move"]), ("WAIT", []))
        self.assertEqual([m["ref"] for m in plan["held_back_until_synced"]], [IDS["F2"]])         # only the unambiguous one is held back
        self.assertTrue(all(o["source"] is None for o in snap["orders"] if o["ref"] in (IDS["F1"], "9300021")))

    def test_an_unmatched_number_can_never_equal_an_unrelated_internal_id(self):
        # a listed "number" that happens to be the 7-digit internal id of some other order must not match that order
        snap, expected, report = it.plan_inputs(reader(make()), 4, ["9100500", FAIRE[1]])
        self.assertEqual(report["missing"], ["9100500"])
        self.assertEqual(expected[0]["ref"], it.UNMATCHED + "9100500")
        self.assertFalse(any(o["ref"] == expected[0]["ref"] for o in snap["orders"]))
        self.assertTrue(all(o["source"] is None for o in snap["orders"] if o["ref"] == "9100500"))

    def test_with_activation_only_the_listed_new_orders_are_opened_and_old_ones_stay_historical(self):
        site = make(details={IDS["A1"]: detail("Dec 30, 2026, 10:05 AM"), IDS["A2"]: detail("Dec 30, 2026, 10:06 AM"),
                             "9300031": detail("Dec 30, 2026, 10:07 AM")})
        site.queues["In Progress"].append("9300031")                                              # new, NOT listed: must not be opened
        site.meta["9300031"] = {"number": "FAKE-OTHER-0001"}
        activation = {"activated_at": "2026-12-30T09:55:00", "baseline_refs": base_ids()["In Progress"] + [IDS["A2"]],
                      "handled_refs": [], "max_id": 9200445}
        snap, _, _ = it.plan_inputs(reader(site), 5, AVASAM, activation=activation)
        self.assertEqual([a for a in site.asked if a[0] == "open_order"], [("open_order", IDS["A1"])])   # A2 is baseline, 9300031 unlisted
        plan = s5.plan(snap, now=fresh(snap))
        self.assertEqual([m["ref"] for m in plan["to_move"]], [IDS["A1"]])
        self.assertEqual([(x["ref"], x["reason"]) for x in plan["excluded"] if x["ref"] == IDS["A2"]],
                         [(IDS["A2"], "historical: existed at activation or already handled")])
        self.assertEqual(plan["arrival_guard"], "ON")

    def test_inputs_are_validated(self):
        r = reader(make())
        for step, nums in ((4, []), (4, FAIRE + FAIRE[:1]), (4, ["", "x"]), (4, [" "]), (4, "FAKE"), (4, [7]), (5, None)):
            with self.subTest(step=step, nums=nums):
                with self.assertRaises(ValueError):
                    it.plan_inputs(r, step, nums)
        for step in (1, 2, 3, 6):
            with self.assertRaises(ValueError):
                it.plan_inputs(r, step, FAIRE)

    def test_reading_is_view_only_and_a_failed_read_stops_everything(self):
        site = make()
        site.sign_in_after_actions = 5
        with self.assertRaises(rd.ReaderError):
            it.plan_inputs(reader(site), 5, AVASAM)


class ConfirmMoves(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.path = os.path.join(self.root, "state", "activation.json")
        self.site = MockBrowser()
        r = reader(self.site)
        result = cap.build_baseline_from_passes(*r.read_two_passes(), "2026-12-30T09:55:00")
        st.create_from_capture(result, "2026-12-30T09:55:00", "Test Person", self.path, self.root)
        self.site.queues["New"] += [IDS["F1"], IDS["F2"]]                        # two new orders arrive after activation
        self.r = reader(self.site)
        for ref in (IDS["F1"], IDS["F2"]):
            st.claim(ref, 4, "2026-12-30T10:06:00", self.path, self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def move(self, ref, to="Hold", leave=True):
        if leave:
            self.site.queues["New"].remove(ref)
        self.site.queues[to].append(ref)

    def confirm(self, refs):
        return it.confirm_moves(self.r, refs, "Hold", "New", "2026-12-30T10:20:00", self.path, self.root)

    def test_confirmed_only_when_in_hold_and_gone_from_new(self):
        self.move(IDS["F1"])
        self.move(IDS["F2"])
        out = self.confirm([IDS["F1"], IDS["F2"]])
        self.assertEqual(out, {IDS["F1"]: "confirmed", IDS["F2"]: "confirmed"})
        self.assertEqual(st.pending_claims(self.path, self.root), [])
        self.assertEqual(self.site.asked[0][0], "open_list")                                     # only views were used

    def test_everything_else_stays_claimed_for_a_person(self):
        self.move(IDS["F1"], leave=False)                                                        # in both queues
        out = self.confirm([IDS["F1"], IDS["F2"]])                                               # F2 never moved
        self.assertEqual(out[IDS["F1"]], "in both queues: a person checks")
        self.assertEqual(out[IDS["F2"]], "still in New: not moved")
        self.site.queues["New"].remove(IDS["F2"])                                                # F2 now in neither queue
        out = self.confirm([IDS["F2"]])
        self.assertEqual(out[IDS["F2"]], "in neither queue: a person checks")
        self.assertEqual(st.pending_claims(self.path, self.root), sorted([IDS["F1"], IDS["F2"]]))

    def test_already_confirmed_is_reported_and_not_touched(self):
        self.move(IDS["F1"])
        self.confirm([IDS["F1"]])
        before = st.load(self.path, self.root)
        self.assertEqual(self.confirm([IDS["F1"]]), {IDS["F1"]: "already confirmed"})
        self.assertEqual(st.load(self.path, self.root), before)

    def test_only_claimed_orders_can_be_confirmed_and_nothing_is_confirmed_on_a_bad_request(self):
        self.move(IDS["F1"])
        for refs in ([IDS["F1"], "9300099"], ["9100500"]):
            with self.subTest(refs=refs):
                with self.assertRaises(ValueError):
                    self.confirm(refs)
        self.assertEqual(st.pending_claims(self.path, self.root), sorted([IDS["F1"], IDS["F2"]]))
        for to, frm in (("New", "New"), ("Queue", "New"), ("Hold", "Packing"), ("Hold", "Hold")):
            with self.subTest(to=to, frm=frm):
                with self.assertRaises(ValueError):
                    it.confirm_moves(self.r, [IDS["F1"]], to, frm, "2026-12-30T10:20:00", self.path, self.root)

    def test_a_failed_read_confirms_nothing(self):
        self.move(IDS["F1"])
        self.site.sign_in_after_actions = 1
        with self.assertRaises(rd.ReaderError):
            self.confirm([IDS["F1"]])
        self.assertEqual(st.pending_claims(self.path, self.root), sorted([IDS["F1"], IDS["F2"]]))

    def test_a_confirmation_never_precedes_its_claim(self):
        self.move(IDS["F1"])
        with self.assertRaises(st.StoreError):
            it.confirm_moves(self.r, [IDS["F1"]], "Hold", "New", "2026-12-30T10:00:00", self.path, self.root)
        self.assertIn(IDS["F1"], st.pending_claims(self.path, self.root))

    def test_a_confirmed_order_is_never_planned_again(self):
        self.move(IDS["F1"])
        self.confirm([IDS["F1"]])
        act = st.activation_for_snapshot(self.path, self.root)
        site2 = self.site
        site2.meta.update({IDS["F1"]: {"number": FAIRE[0]}, IDS["F2"]: {"number": FAIRE[1]}})
        self.site.queues["New"].append(IDS["F1"])                                                # it reappears in New by mistake
        snap, expected, _ = it.plan_inputs(self.r, 4, FAIRE, activation=dict(act))
        plan = s4.plan(snap, "expected_list_only", expected, now=fresh(snap))
        self.assertNotIn(IDS["F1"], [m["ref"] for m in plan["to_move"]])


class Module(unittest.TestCase):
    def test_the_integration_module_has_no_way_to_press_or_move(self):
        with open(os.path.join(HERE, "..", "workflows", "integration.py"), encoding="utf-8") as fh:
            src = fh.read()
        for banned in ("import requests", "urllib", "socket", "subprocess", "selenium", "playwright", "webbrowser",
                       "password", "os.remove", ".post(", ".click(", "javascript", "open(", "transport"):
            self.assertNotIn(banned, src)
        for bad in ("move", "move_to_hold", "click", "submit", "login", "apply_filter", "post"):
            self.assertFalse(hasattr(it, bad), bad)
        self.assertEqual(it.DESTINATION, {2: "Hold", 4: "Hold", 5: "Hold"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
