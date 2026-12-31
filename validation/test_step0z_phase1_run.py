"""Phase 1 orchestration (phase1_run) against a mock OM: dry run first, live gates, claims, read-back, final-approval gate."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import activation_store as st  # noqa: E402
import baseline_capture as cap  # noqa: E402
import hold_move as hm  # noqa: E402
import phase1_run as pr  # noqa: E402
from test_step0z_om_reader import MockBrowser, base_ids, detail, reader  # noqa: E402

ENV = {hm.LIVE_ENV: "1"}
GOOD, REPL, ITALY, SECOND = "9310001", "9330001", "9310002", "9310003"
AV, FA = "9320001", "9340001"


class SiteMover:
    """A mover that acts on the mock OM: select, dialog, Hold, confirm moves the order out of New."""

    def __init__(self, site, rdr, queue="New", fail=None):
        self.site, self.queue, self.fail, self.sel, self.dest, self.calls = site, queue, fail, [], "Inprogress", []
        self.fresh_rows = pr.readback_rows_fn(rdr, queue)

    def select_order(self, i):
        self.calls.append("select"); self.sel = [i]

    def selected_orders(self):
        return list(self.sel)

    def open_move_dialog(self):
        self.calls.append("open")

    def read_dialog(self):
        return {"selected_count": len(self.sel)}

    def set_destination(self, d):
        self.calls.append("set"); self.dest = d

    def read_destination(self):
        return self.dest

    def confirm(self):
        self.calls.append("confirm")
        if self.fail == "noop":
            return
        for i in self.sel:
            self.site.queues[self.queue].remove(i)
            self.site.queues["Hold"].append(i)

    def cancel_dialog(self):
        self.calls.append("cancel")

    def clear_selection(self):
        self.sel = []


class Phase1(unittest.TestCase):
    def setUp(self):
        pr.PC_UTC_OFFSET_MINUTES = 0                                                       # the mock's PC clock and OM clock are the same
        self.root = tempfile.mkdtemp()
        self.path = os.path.join(self.root, "state", "activation.json")
        self.site = MockBrowser()
        r = reader(self.site)
        p1, p2 = r.read_two_passes()
        act = r.clock().isoformat(timespec="seconds")                                      # just after the second pass
        st.create_from_capture(cap.build_baseline_from_passes(p1, p2, act), act, "Test Person", self.path, self.root)
        # new orders after activation: eligible WR+DE, a REPLACEMENT order, a WR Italian order, a WR+UK order, AVASAM, FAIRE
        q, meta = self.site.queues, self.site.meta
        q["New"] += [GOOD, REPL, ITALY, SECOND, FA]
        q["In Progress"] += [AV]
        meta.update({GOOD: {"source": "WITHOUT REPLACEMENT", "country": "Germany", "number": "ORD-G"},
                     REPL: {"source": "REPLACEMENT", "country": "Germany", "number": "ORD-R"},
                     ITALY: {"source": "WITHOUT REPLACEMENT", "country": "Italy", "number": "ORD-I"},
                     SECOND: {"source": "WITHOUT REPLACEMENT", "country": "Italy", "number": "ORD-S"},
                     AV: {"source": "AVASAM", "country": "United Kingdom", "number": "AVS-1"},
                     FA: {"source": "FAIRE", "country": "Germany", "number": "FAI-1"}})
        self.site.details = {i: detail("Dec 30, 2026, 10:05 AM") for i in (GOOD, ITALY, SECOND, AV, FA)}
        self.r = reader(self.site)
        self.r.clock.t = datetime.fromisoformat(act)                                       # one clock: claims come after activation
        self.kw = dict(path=self.path, root=self.root)

    def tearDown(self):
        pr.PC_UTC_OFFSET_MINUTES = None
        shutil.rmtree(self.root, ignore_errors=True)

    def mover(self, **kw):
        return SiteMover(self.site, self.r, **kw)

    def live(self, step, ids, **kw):
        m = kw.pop("mover", None) or self.mover(queue=kw.pop("queue", "New"))
        return m, dict(dry_run=False, allow_live=True, env=ENV, approval=hm.approval_for(ids), **kw)

    # ------------------------------------------------------------------ Step 2
    def test_step2_dry_run_plans_only_the_eligible_order_and_presses_nothing(self):
        r = pr.run_step(2, self.r, **self.kw)
        self.assertEqual((r["status"], r["orders"], r["moved"]), ("VERIFIED_DRY_RUN", [GOOD], []))     # not REPLACEMENT, not Italy
        self.assertEqual(st.pending_claims(self.path, self.root), [])
        self.assertEqual((self.r._filter, self.site.filter), (None, None))                              # view restored
        self.assertNotIn("confirm", [a for a, _ in self.site.asked])

    def test_step2_live_claims_moves_to_hold_reads_back_and_confirms(self):
        m, kw = self.live(2, [GOOD])
        r = pr.run_step(2, self.r, m, **self.kw, **kw)
        self.assertEqual((r["status"], r["moved"], r["verified"]), ("MOVED", [GOOD], [GOOD]))
        self.assertEqual(r["confirmed"], {GOOD: "confirmed"})
        self.assertEqual((m.dest, m.calls.count("confirm")), ("Hold", 1))
        self.assertIn(GOOD, self.site.queues["Hold"])
        self.assertNotIn(GOOD, self.site.queues["New"])
        self.assertEqual((st.pending_claims(self.path, self.root), st.handled_refs(self.path, self.root)), ([], [GOOD]))

    def test_u22_step2_needs_no_booking_flag_and_never_includes_replacement_orders(self):
        self.site.meta[GOOD]["flags"] = []                                                # no Book-from flag at all
        self.site.meta[REPL]["flags"] = []
        self.site.meta[REPL]["country"] = "United Kingdom"                                # a REPLACEMENT order in a qualifying country
        self.site.details[REPL] = detail("Dec 30, 2026, 10:05 AM")
        r = pr.run_step(2, self.r, **self.kw)
        self.assertEqual((r["status"], r["orders"]), ("VERIFIED_DRY_RUN", [GOOD]))        # flagless order qualifies; REPLACEMENT never does

    def test_the_activation_time_is_converted_into_the_oms_clock_for_the_planners(self):
        act = {"activated_at": "2026-12-31T10:28:49", "baseline_refs": [], "handled_refs": []}
        pr.PC_UTC_OFFSET_MINUTES = 330                                                    # this PC is UTC+5:30, the OM shows UTC
        self.assertEqual(pr.om_activation(act, {})["activated_at"], "2026-12-31T04:58:49")
        self.assertEqual(pr.om_activation(act, {"OM_UTC_OFFSET_MINUTES": "330"})["activated_at"], "2026-12-31T10:28:49")
        self.assertEqual(pr.om_activation(act, {})["baseline_refs"], [])                  # nothing else changes
        with self.assertRaises(pr.RunRefused):
            pr.om_activation(act, {"OM_UTC_OFFSET_MINUTES": "five"})
        # the real case: an order created 05:10 OM time after a 10:28 PC activation is NEW, not "before activation"
        import step02_plan as s2
        ok = s2._arrival({"id": "1000006", "created_at": "2026-12-31T05:10:00"}, "id", dict(pr.om_activation(act, {}), max_id=1000005))
        self.assertEqual(ok[0], "new")
        bad = s2._arrival({"id": "1000006", "created_at": "2026-12-31T05:10:00"}, "id", dict(act, max_id=1000005))      # unconverted
        self.assertNotEqual(bad[0], "new")

    def test_nothing_happens_without_every_live_gate(self):
        for kw in ({"allow_live": False}, {"env": {}}, {"approval": "approved:9999999"}, {"approval": None}, {"dry_run": True}):
            with self.subTest(kw=kw):
                site_before = {k: list(v) for k, v in self.site.queues.items()}
                m, base = self.live(2, [GOOD])
                base.update(kw)
                if kw.get("dry_run"):
                    pr.run_step(2, self.r, m, **self.kw, **base)
                else:
                    with self.assertRaises(hm.MoveRefused):
                        pr.run_step(2, self.r, m, **self.kw, **base)
                self.assertNotIn("confirm", m.calls)
                self.assertEqual(self.site.queues, site_before)
                self.assertEqual(st.handled_refs(self.path, self.root), [])                         # and nothing was claimed either

    def test_the_pilot_is_one_order_and_more_needs_the_separate_final_approval(self):
        self.site.meta[SECOND]["country"] = "Netherlands"
        for kw in ({"max_moves": 2}, {"max_moves": 2, "full_activation": "yes"}, {"max_moves": 2, "full_activation": None}):
            m, base = self.live(2, [GOOD, SECOND])
            base.update(kw)
            with self.assertRaises(pr.RunRefused):
                pr.run_step(2, self.r, m, **self.kw, **base)
            self.assertEqual(m.calls, [])
        m, base = self.live(2, [GOOD, SECOND], max_moves=2, full_activation=pr.FULL_ACTIVATION_TOKEN)
        self.assertEqual(pr.run_step(2, self.r, m, **self.kw, **base)["status"], "MOVED")                # only with the token

    def test_one_order_cap_refuses_a_two_order_plan_even_with_valid_approval(self):
        self.site.meta[SECOND]["country"] = "Netherlands"
        m, base = self.live(2, [GOOD, SECOND])
        with self.assertRaises(hm.MoveRefused):
            pr.run_step(2, self.r, m, **self.kw, **base)
        self.assertEqual(m.calls, [])

    def test_a_confirm_with_no_effect_leaves_the_order_claimed_for_a_person(self):
        m, kw = self.live(2, [GOOD], mover=self.mover(fail="noop"))
        with self.assertRaises(hm.MoveRefused):
            pr.run_step(2, self.r, m, **self.kw, **kw)
        self.assertEqual(m.calls.count("confirm"), 1)
        self.assertEqual(st.pending_claims(self.path, self.root), [GOOD])                                # never retried, never confirmed
        self.assertEqual((self.r._filter, self.site.filter), (None, None))
        with self.assertRaises(st.StoreError):                                                           # and a second run cannot claim it again
            st.claim(GOOD, 2, "2026-12-30T11:00:00", self.path, self.root)

    def test_baseline_and_handled_orders_are_never_planned(self):
        old = self.site.queues["New"][0]                                                                 # a baseline order
        self.site.meta[old] = {"source": "WITHOUT REPLACEMENT", "country": "Germany"}
        r = pr.run_step(2, self.r, **self.kw)
        self.assertEqual(r["orders"], [GOOD])
        st.claim(GOOD, 2, "2026-12-30T10:10:00", self.path, self.root)
        self.assertEqual(pr.run_step(2, self.r, **self.kw)["status"], "NOTHING_TO_MOVE")

    # ------------------------------------------------------------------ Steps 4 and 5
    def test_step5_moves_the_listed_avasam_order_from_its_verified_queue(self):
        r = pr.run_step(5, self.r, numbers=["AVS-1"], **self.kw)
        self.assertEqual((r["status"], r["orders"], r["queue"]), ("VERIFIED_DRY_RUN", [AV], "In Progress"))
        m, kw = self.live(5, [AV], queue="In Progress")
        out = pr.run_step(5, self.r, m, numbers=["AVS-1"], **self.kw, **kw)
        self.assertEqual((out["status"], out["confirmed"]), ("MOVED", {AV: "confirmed"}))
        self.assertIn(AV, self.site.queues["Hold"])

    def test_step4_moves_only_the_accepted_faire_order(self):
        r = pr.run_step(4, self.r, numbers=["FAI-1"], **self.kw)
        self.assertEqual((r["status"], r["orders"]), ("VERIFIED_DRY_RUN", [FA]))
        m, kw = self.live(4, [FA])
        self.assertEqual(pr.run_step(4, self.r, m, numbers=["FAI-1"], **self.kw, **kw)["confirmed"], {FA: "confirmed"})

    def test_only_steps_2_4_and_5_exist(self):
        for step in (1, 3, 6):
            with self.assertRaises(pr.RunRefused):
                pr.run_step(step, self.r, **self.kw)

    def test_the_activation_record_alone_enables_nothing(self):
        with open(self.path, encoding="utf-8") as fh:
            text = fh.read()
        for word in ("allow_live", "OM_MOVE_LIVE", "approved:", "FULL_PHASE1", "live"):
            self.assertNotIn(word, text)
        for name in ("hold_move", "phase1_run"):
            with open(os.path.join(HERE, "..", "workflows", name + ".py"), encoding="utf-8") as fh:
                src = fh.read()
            self.assertNotIn("approved_by", src)
        with open(os.path.join(HERE, "..", "workflows", "hold_move.py"), encoding="utf-8") as fh:
            self.assertNotIn("activation_store", fh.read())


if __name__ == "__main__":
    unittest.main()
