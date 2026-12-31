"""Guarded Move -> Hold (hold_move.py): LOCAL, mock mover only. Nothing here touches a browser or the live OM."""
import copy
import os
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import hold_move as hm  # noqa: E402
import step02_plan as s2  # noqa: E402
import step04_plan as s4  # noqa: E402
import step05_plan as s5  # noqa: E402

NOW = datetime(2026, 12, 30, 10, 30, 0)
ACT = {"activated_at": "2026-12-30T10:00:00", "baseline_refs": ["MOCK-OLD"], "handled_refs": []}
CAP = "2026-12-30T10:29:30"
LATE = "2026-12-30T10:05:00"
ENV_ON = {hm.LIVE_ENV: "1"}


def row2(i, **kw):
    d = {"id": i, "status": "New", "country": "Deutschland", "flag": "Book from DE", "source": "WITHOUT REPLACEMENT",
         "created_at": LATE}
    d.update(kw)
    return d


CHECKS = {"chip_signature": True, "replacement_disjoint": True, "replacement_seen": 2, "internal_value_checked": False}


def snap(orders, **kw):
    s = {"page_state": "queue", "new_count": len(orders), "orders": orders, "captured_at": CAP, "activation": ACT}
    s.update(kw)
    return s


def snap2(orders, **kw):
    kw.setdefault("source_checks", dict(CHECKS))
    return snap(orders, om_source_filter="WITHOUT REPLACEMENT", **kw)


def plan2(orders):
    return s2.plan(snap2(orders), s2.CONFIRMED_MODE, NOW)


def plan4(orders, refs):
    return s4.plan(snap(orders), "expected_list_only", [{"source": "FAIRE", "ref": r} for r in refs], now=NOW)


def plan5(orders, uploaded):
    s = {"page_state": "queue", "queue_count": len(orders), "orders": orders, "captured_at": CAP, "activation": ACT,
         "uploaded_refs": uploaded}
    return s5.plan(s, NOW)


class MockMover:
    """What the OM would do, step by step. Records every call; `fail` names one step to break."""

    def __init__(self, rows, key, fail=None):
        self.rows, self.key, self.fail = copy.deepcopy(rows), key, fail
        self.calls, self.sel, self.dest, self.dialog = [], [], "Inprogress", False

    def _c(self, name):
        self.calls.append(name)

    def select_order(self, i):
        self._c("select_order")
        self.sel = [i] if self.fail != "select_none" else []
        if self.fail == "select_two":
            self.sel = [i, "MOCK-OTHER"]

    def selected_orders(self):
        return list(self.sel)

    def open_move_dialog(self):
        self._c("open_move_dialog")
        self.dialog = True

    def read_dialog(self):
        return {"selected_count": 2 if self.fail == "dialog_count" else len(self.sel)}

    def set_destination(self, d):
        self._c("set_destination")
        if self.fail != "dest_ignored":
            self.dest = d

    def read_destination(self):
        return self.dest

    def confirm(self):
        self._c("confirm")
        if self.fail == "no_effect":
            return
        for r in self.rows:
            if r[self.key] in self.sel:
                r["status"] = "Hold"

    def fresh_rows(self):
        return copy.deepcopy(self.rows)

    def cancel_dialog(self):
        self._c("cancel_dialog")

    def clear_selection(self):
        self._c("clear_selection")
        self.sel = []


def go(step, plan, rows, chips, expected=None, mover=None, **kw):
    key = hm.STEPS[step]["key"]
    return hm.execute(step, plan, rows, chips, expected, mover or MockMover(rows, key), **kw)


class DryRunAndGate(unittest.TestCase):
    def setUp(self):
        self.rows = [row2("MOCK-1")]
        self.plan = plan2(self.rows)
        self.exp = [""]

    def test_dry_run_is_the_default_verifies_everything_and_presses_nothing(self):
        m = MockMover(self.rows, "id")
        r = hm.execute(2, self.plan, self.rows, self.exp, self.exp, m)
        self.assertEqual((r["status"], r["mode"], r["orders"], m.calls), ("VERIFIED_DRY_RUN", "DRY RUN", ["MOCK-1"], []))

    def test_live_needs_flag_environment_and_the_exact_approval_text(self):
        for kw in ({"allow_live": False, "env": ENV_ON, "approval": hm.approval_for(["MOCK-1"])},
                   {"allow_live": True, "env": {}, "approval": hm.approval_for(["MOCK-1"])},
                   {"allow_live": True, "env": ENV_ON, "approval": None},
                   {"allow_live": True, "env": ENV_ON, "approval": hm.approval_for(["MOCK-2"])},
                   {"allow_live": True, "env": ENV_ON, "approval": "approved"},
                   {"allow_live": 1, "env": ENV_ON, "approval": hm.approval_for(["MOCK-1"])}):
            with self.subTest(kw=kw):
                m = MockMover(self.rows, "id")
                with self.assertRaises(hm.MoveRefused):
                    go(2, self.plan, self.rows, self.exp, self.exp, m, dry_run=False, **kw)
                self.assertEqual(m.calls, [])

    def test_the_real_om_mover_does_not_exist_so_live_stays_disabled(self):
        with self.assertRaises(hm.MoveRefused):
            hm.OMMover()

    def test_a_plan_without_the_arrival_guard_or_age_check_is_never_live(self):
        plan = s2.plan({"page_state": "queue", "new_count": 1, "orders": [row2("MOCK-1")]}, s2.CONFIRMED_MODE)
        m = MockMover(self.rows, "id")
        with self.assertRaises(hm.MoveRefused):
            go(2, plan, self.rows, self.exp, self.exp, m, dry_run=False, allow_live=True, env=ENV_ON,
               approval=hm.approval_for(["MOCK-1"]))
        self.assertEqual(m.calls, [])

    def test_cap_of_one_by_default_and_never_above_five(self):
        rows = [row2("MOCK-1"), row2("MOCK-2")]
        with self.assertRaises(hm.MoveRefused):
            go(2, plan2(rows), rows, self.exp, self.exp)
        go(2, plan2(rows), rows, self.exp, self.exp, max_moves=2)
        for bad in (0, 6, True, "1"):
            with self.assertRaises(hm.MoveRefused):
                go(2, plan2(rows), rows, self.exp, self.exp, max_moves=bad)


class Verification(unittest.TestCase):
    def setUp(self):
        self.exp = [""]

    def refused(self, step, plan, rows, chips, expected):
        m = MockMover(rows, hm.STEPS[step]["key"])
        with self.assertRaises(hm.MoveRefused):
            go(step, plan, rows, chips, expected, m, dry_run=False, allow_live=True, env=ENV_ON,
               approval=hm.approval_for([i[hm.STEPS[step]["key"]] for i in plan.get("to_move", [])]))
        self.assertEqual(m.calls, [])

    def test_step2_requires_country_and_source_and_a_flag_that_never_contradicts_it(self):
        rows = [row2("MOCK-1")]
        plan = plan2(rows)
        for label, fresh in (("source changed", [row2("MOCK-1", source="AMAZON")]),
                             ("queue changed", [row2("MOCK-1", status="Hold")]),
                             ("country changed", [row2("MOCK-1", country="United Kingdom")]),
                             ("country outside the four", [row2("MOCK-1", country="Italy")]),
                             ("flag contradicts the country", [row2("MOCK-1", flag="Book from FR")]),
                             ("country missing", [row2("MOCK-1", country=None)]),
                             ("order missing", []), ("duplicate", [row2("MOCK-1"), row2("MOCK-1")])):
            with self.subTest(label):
                self.refused(2, plan, fresh, self.exp, self.exp)

    def test_step2_does_not_need_a_booking_flag(self):
        for flag in ("", None, "Book from DE"):
            rows = [row2("MOCK-1", flag=flag)]
            r = go(2, plan2(rows), rows, [""])
            self.assertEqual((r["status"], r["orders"]), ("VERIFIED_DRY_RUN", ["MOCK-1"]), flag)
        for country in ("Germany", "France", "Netherlands", "United Kingdom"):             # the four markets, row spellings included
            rows = [row2("MOCK-1", country=country, flag="")]
            self.assertEqual(go(2, plan2(rows), rows, [""])["orders"], ["MOCK-1"], country)
        self.assertEqual(s2.CONFIRMED_MODE, "country_only_and_source")

    def test_step2_plan_must_use_the_confirmed_rule(self):
        rows = [row2("MOCK-1")]
        self.refused(2, s2.plan(snap2(rows), "flag_only_and_source", NOW), rows, self.exp, self.exp)

    def test_a_blank_or_wrong_or_missing_chip_stops_the_run(self):
        rows = [row2("MOCK-1")]
        for chips in (["WITHOUT REPLACEMENT"], ["AMAZON"], [], ["", ""], ["", "AMAZON"], ["Book from DE", "Deutschland", ""]):
            with self.subTest(chips=chips):
                self.refused(2, plan2(rows), rows, chips, self.exp)

    def test_step4_only_faire_in_new(self):
        rows = [{"ref": "MOCK-F1", "source": "FAIRE", "status": "New", "country": "Deutschland", "created_at": LATE}]
        plan = plan4(rows, ["MOCK-F1"])
        self.assertEqual(plan["overall"], "READY_TO_PLAN")
        go(4, plan, rows, ["FAIRE"], ["FAIRE"])
        for fresh in ([dict(rows[0], status="Hold")], [dict(rows[0], source="AVASAM")], [dict(rows[0], status="In Progress")]):
            self.refused(4, plan, fresh, ["FAIRE"], ["FAIRE"])
        self.refused(4, plan, rows, ["AVASAM"], ["FAIRE"])

    def test_step5_uses_the_recorded_queue_and_refuses_if_it_changed(self):
        rows = [{"ref": "MOCK-A1", "source": "AVASAM", "status": "New", "country": "UK", "created_at": LATE},
                {"ref": "MOCK-A2", "source": "AVASAM", "status": "In Progress", "country": "UK", "created_at": LATE}]
        plan = plan5(rows, ["MOCK-A1", "MOCK-A2"])
        self.assertEqual({m["ref"]: m["from_status"] for m in plan["to_move"]}, {"MOCK-A1": "New", "MOCK-A2": "In Progress"})
        go(5, plan, rows, ["AVASAM"], ["AVASAM"], max_moves=2)
        swapped = [dict(rows[0], status="In Progress"), rows[1]]          # A1 is no longer in the queue the plan recorded
        with self.assertRaises(hm.MoveRefused):
            go(5, plan, swapped, ["AVASAM"], ["AVASAM"], max_moves=2)

    def test_plans_with_review_ambiguous_wait_or_other_steps_are_refused(self):
        rows = [row2("MOCK-1"), row2("MOCK-2", flag="Book from FR")]       # flag and country disagree -> ambiguous
        with self.assertRaises(hm.MoveRefused):
            go(2, plan2(rows), rows, self.exp, self.exp, max_moves=2)
        with self.assertRaises(hm.MoveRefused):
            hm.execute(3, {"status": "OK", "moves_executed": 0, "to_move": [{"id": "X"}]}, [], [], [])
        with self.assertRaises(hm.MoveRefused):
            go(2, dict(plan2([row2("MOCK-1")]), moves_executed=1), [row2("MOCK-1")], self.exp, self.exp)
        with self.assertRaises(hm.MoveRefused):
            go(2, {"status": "STOP", "reason": "x", "moves_executed": 0}, [], [], [])


class Step2SourceAndChips(unittest.TestCase):
    def test_a_step2_plan_whose_source_was_not_proven_is_refused(self):
        rows = [row2("MOCK-1")]
        for label, plan in (("declared only", s2.plan(snap(rows, om_source_filter="WITHOUT REPLACEMENT"), s2.CONFIRMED_MODE, NOW)),
                            ("no overlap proof", s2.plan(snap2(rows, source_checks={"chip_signature": True}), s2.CONFIRMED_MODE, NOW)),
                            ("no chip proof", s2.plan(snap2(rows, source_checks={"replacement_disjoint": True}), s2.CONFIRMED_MODE, NOW))):
            with self.subTest(label):
                self.assertFalse(plan["source_verified"])
                with self.assertRaises(hm.MoveRefused):
                    go(2, plan, rows, [""], None)
        self.assertTrue(plan2(rows)["source_verified"])

    def test_the_required_chips_cannot_be_loosened_by_the_caller(self):
        rows = [row2("MOCK-1")]
        go(2, plan2(rows), rows, [""])                                            # default = the required chips
        for expected in (["WITHOUT REPLACEMENT"], [], ["", "AMAZON"], ["Book from DE", "Deutschland", ""]):
            with self.assertRaises(hm.MoveRefused):
                go(2, plan2(rows), rows, [""], expected)
        self.assertEqual(hm.STEP_CHIPS, {2: [""], 4: ["FAIRE"], 5: ["AVASAM"]})


class Sequence(unittest.TestCase):
    def setUp(self):
        self.rows = [row2("MOCK-1")]
        self.plan = plan2(self.rows)
        self.exp = [""]
        self.live = dict(dry_run=False, allow_live=True, env=ENV_ON, approval=hm.approval_for(["MOCK-1"]))

    def test_the_happy_path_sets_hold_explicitly_reads_it_back_then_confirms_once_and_verifies(self):
        m = MockMover(self.rows, "id")
        self.assertEqual(m.dest, "Inprogress")                                # the OM default is NOT Hold
        r = hm.execute(2, self.plan, self.rows, self.exp, self.exp, m, **self.live)
        self.assertEqual(m.calls, ["select_order", "open_move_dialog", "set_destination", "confirm"])
        self.assertEqual((r["status"], r["moved"], r["verified"]), ("MOVED", ["MOCK-1"], ["MOCK-1"]))
        self.assertEqual(m.rows[0]["status"], "Hold")

    def test_every_pre_confirm_failure_cancels_and_never_confirms(self):
        for fail in ("select_none", "select_two", "dialog_count", "dest_ignored"):
            with self.subTest(fail):
                m = MockMover(self.rows, "id", fail=fail)
                with self.assertRaises(hm.MoveRefused):
                    hm.execute(2, self.plan, self.rows, self.exp, self.exp, m, **self.live)
                self.assertNotIn("confirm", m.calls)
                self.assertEqual(m.calls[-2:], ["cancel_dialog", "clear_selection"])
                self.assertEqual(m.rows[0]["status"], "New")

    def test_a_confirm_with_no_effect_is_a_failure_that_is_never_retried(self):
        m = MockMover(self.rows, "id", fail="no_effect")
        with self.assertRaises(hm.MoveRefused) as ctx:
            hm.execute(2, self.plan, self.rows, self.exp, self.exp, m, **self.live)
        self.assertIn("no retry", str(ctx.exception))
        self.assertEqual(m.calls.count("confirm"), 1)


class Wiring(unittest.TestCase):
    def test_the_driver_click_set_is_unchanged_and_nothing_imports_the_mover(self):
        import om_driver as dr
        import om_transport as tr
        self.assertEqual(len(dr.ALLOWED_CDP), 7)
        self.assertFalse([w for w in tr.FORBIDDEN_TEXT if w not in ("save", "move", "delete", "rule", "ship", "update", "create",
                                                                   "upload", "label", "accept", "cancel", "download", "print",
                                                                   "logout", "signout", "settings", "resolve", "export", "inventory")])
        for name in ("om_driver", "om_transport", "om_reader", "integration"):
            with open(os.path.join(HERE, "..", "workflows", name + ".py"), encoding="utf-8") as fh:
                self.assertNotRegex(fh.read(), r"(?m)^\s*(import|from)\s+hold_move")


if __name__ == "__main__":
    unittest.main()
