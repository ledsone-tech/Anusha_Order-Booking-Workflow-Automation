"""Tests for the activation arrival guard (Steps 1, 2, 4, 5). Mock data only; nothing live; nothing moved.

Rule: only an order that is NOT in the activation baseline, NOT already handled, and was created in the
OM (the OM "Created At" field) at or after activation may be planned. Anything unconfirmed goes to a
person. Never historical, existing or previously handled orders.
"""
import os
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import step01_check as s1  # noqa: E402
import step02_plan as s2  # noqa: E402
import step04_plan as s4  # noqa: E402
import step05_plan as s5  # noqa: E402

ACT = "2026-12-30T10:00:00"
NOW = datetime(2026, 12, 30, 10, 30, 0)
CAPTURED = "2026-12-30T10:29:30"
LATE = "2026-12-30T10:05:00"
EARLY = "2026-12-30T09:00:00"

ACTIVATION = {"activated_at": ACT, "baseline_refs": ["MOCK-OLD1", "MOCK-OLD2"], "handled_refs": ["MOCK-DONE"]}

# (ref, created_at) used by every step: the expected outcome is in the comment
CASES = [
    ("MOCK-OLD1", EARLY),                       # in baseline            -> historical
    ("MOCK-OLD2", LATE),                        # in baseline, even with a late time -> historical
    ("MOCK-DONE", LATE),                        # already handled        -> historical
    ("MOCK-NEW1", LATE),                        # new                    -> planned
    ("MOCK-NOTIME", None),                      # no created_at          -> person
    ("MOCK-EARLY", EARLY),                      # not in baseline, but created before activation -> person
    ("MOCK-TZ", "2026-12-30T10:05:00+00:00"),   # timezone mismatch      -> person
    ("MOCK-JUNK", "yesterday"),                 # unreadable             -> person
]
PERSON = ["MOCK-EARLY", "MOCK-JUNK", "MOCK-NOTIME", "MOCK-TZ"]
HISTORICAL = ["MOCK-DONE", "MOCK-OLD1", "MOCK-OLD2"]


def with_time(d, created):
    if created is not None:
        d["created_at"] = created
    return d


def snap2(activation=ACTIVATION):
    orders = [with_time({"id": r, "status": "New", "country": "Deutschland", "flag": "Book from DE",
                         "source": "WITHOUT REPLACEMENT"}, c) for r, c in CASES]
    s = {"page_state": "queue", "new_count": len(orders), "orders": orders, "captured_at": CAPTURED}
    if activation is not None:
        s["activation"] = activation
    return s


def snap4(activation=ACTIVATION):
    orders = [with_time({"ref": r, "source": "FAIRE", "status": "New", "country": "Deutschland"}, c) for r, c in CASES]
    s = {"page_state": "queue", "new_count": len(orders), "orders": orders, "captured_at": CAPTURED}
    if activation is not None:
        s["activation"] = activation
    return s


def snap5(activation=ACTIVATION):
    orders = [with_time({"ref": r, "source": "AVASAM", "status": "In Progress", "country": "UK"}, c) for r, c in CASES]
    s = {"page_state": "queue", "queue_count": len(orders), "orders": orders, "captured_at": CAPTURED,
         # a person's upload list that wrongly also names existing orders
         "uploaded_refs": [r for r, _ in CASES]}
    if activation is not None:
        s["activation"] = activation
    return s


def ids(items, key):
    return sorted(i[key] for i in items)


class OnlyNewOrdersArePlanned(unittest.TestCase):
    def test_step2(self):
        r = s2.plan(snap2(), "flag_only_and_source", now=NOW)
        self.assertEqual(ids(r["to_move"], "id"), ["MOCK-NEW1"])
        self.assertEqual(ids(r["ambiguous"], "id"), PERSON)
        self.assertEqual(sorted(x["id"] for x in r["excluded"] if x["reason"].startswith("historical")), HISTORICAL)
        self.assertEqual((r["arrival_guard"], r["live_ready"], r["moves_executed"]), ("ON", True, 0))

    def test_step4(self):
        exp = [{"source": "FAIRE", "ref": "MOCK-NEW1"}]
        r = s4.plan(snap4(), "expected_list_only", exp, now=NOW)
        self.assertEqual(ids(r["to_move"], "ref"), ["MOCK-NEW1"])
        self.assertEqual(ids(r["ambiguous"], "ref"), PERSON)
        self.assertEqual(sorted(x["ref"] for x in r["excluded"] if x["reason"].startswith("historical")), HISTORICAL)
        self.assertEqual((r["overall"], r["arrival_guard"], r["live_ready"]), ("REVIEW", "ON", True))

    def test_step5_existing_orders_named_in_the_upload_list_are_still_never_moved(self):
        r = s5.plan(snap5(), now=NOW)
        self.assertEqual(ids(r["to_move"], "ref"), ["MOCK-NEW1"])
        self.assertEqual(ids(r["review"], "ref"), PERSON)
        self.assertEqual(sorted(x["ref"] for x in r["excluded"] if x["reason"].startswith("historical")), HISTORICAL)
        self.assertEqual((r["overall"], r["arrival_guard"], r["live_ready"]), ("REVIEW", "ON", True))

    def test_no_historical_or_unconfirmed_order_ever_reaches_to_move(self):
        never = set(HISTORICAL) | set(PERSON)
        for result, key in ((s2.plan(snap2(), "flag_or_country_and_source", now=NOW), "id"),
                            (s4.plan(snap4(), "expected_list_only", [{"source": "FAIRE", "ref": r} for r, _ in CASES], now=NOW), "ref"),
                            (s5.plan(snap5(), now=NOW), "ref")):
            self.assertFalse(never & {m[key] for m in result["to_move"]})

    def test_step1_tags_arrival(self):
        snap = {"page_state": "queue", "new_count": 4, "in_progress": [], "activation": ACTIVATION,
                "new": [{"id": "MOCK-OLD1", "country": "Germany", "source": "X", "created_at": EARLY},
                        {"id": "MOCK-NEW1", "country": "Germany", "source": "X", "created_at": LATE},
                        {"id": "MOCK-NOTIME", "country": "Germany", "source": "X"},
                        {"id": "MOCK-DONE", "country": "Germany", "source": "X", "created_at": LATE}]}
        r = s1.check([snap])
        self.assertEqual({o["id"]: o["arrival"] for o in r["orders"]},
                         {"MOCK-OLD1": "historical", "MOCK-NEW1": "new", "MOCK-NOTIME": "unverified", "MOCK-DONE": "historical"})
        self.assertEqual((r["arrival_guard"], r["changes_made"]), ("ON", 0))
        self.assertIn("arrival: historical", s1.format_report("x", r))


class FailsClosedOnBadActivation(unittest.TestCase):
    BAD = [
        {"baseline_refs": ["A"]},                                          # no activated_at
        {"activated_at": "not-a-time", "baseline_refs": ["A"]},
        {"activated_at": ACT},                                             # no baseline
        {"activated_at": ACT, "baseline_refs": []},                        # empty baseline
        {"activated_at": ACT, "baseline_refs": "MOCK-OLD1"},               # wrong type
        "yes", ["MOCK-OLD1"], 7,
    ]

    def test_every_planner_stops(self):
        for bad in self.BAD:
            with self.subTest(activation=bad):
                self.assertEqual(s2.plan(snap2(bad), "flag_only_and_source", now=NOW)["status"], "STOP")
                self.assertEqual(s4.plan(snap4(bad), "expected_list_only", [], now=NOW)["status"], "STOP")
                self.assertEqual(s5.plan(snap5(bad), now=NOW)["status"], "STOP")
                one = {"page_state": "queue", "new_count": 0, "new": [], "in_progress": [], "activation": bad}
                self.assertEqual(s1.check([one])["status"], "STOP")


class GuardOffIsNeverLiveReady(unittest.TestCase):
    def test_offline_plan_is_marked_and_not_live_ready(self):
        r2 = s2.plan(snap2(None), "flag_only_and_source", now=NOW)
        r4 = s4.plan(snap4(None), "expected_list_only", [], now=NOW)
        r5 = s5.plan(snap5(None), now=NOW)
        for r in (r2, r4, r5):
            self.assertEqual((r["arrival_guard"], r["live_ready"]), ("OFF", False))
        for fmt in (s2.format_report("x", r2), s4.format_report("x", r4), s5.format_report("x", r5)):
            self.assertIn("arrival guard OFF", fmt)
            self.assertIn("never for live use", fmt)

    def test_guard_on_still_needs_a_fresh_snapshot_age_check_to_be_live_ready(self):
        r = s2.plan(snap2(), "flag_only_and_source")            # no `now`: age NOT checked
        self.assertEqual((r["arrival_guard"], r["live_ready"]), ("ON", False))

    def test_guard_on_report_has_no_off_warning(self):
        self.assertNotIn("arrival guard OFF", s2.format_report("x", s2.plan(snap2(), "flag_only_and_source", now=NOW)))


class NothingIsExecuted(unittest.TestCase):
    def test_inputs_unchanged_and_zero_moves(self):
        import copy
        for snap, fn in ((snap2(), lambda s: s2.plan(s, "flag_only_and_source", now=NOW)),
                         (snap5(), lambda s: s5.plan(s, now=NOW))):
            before = copy.deepcopy(snap)
            self.assertEqual(fn(snap)["moves_executed"], 0)
            self.assertEqual(snap, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
