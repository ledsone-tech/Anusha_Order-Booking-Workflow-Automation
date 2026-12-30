"""Regression tests for the six Phase 1 audit defects. Mock data only; nothing live; nothing moved."""
import os
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import step01_check as s1  # noqa: E402
import step02_plan as s2  # noqa: E402
import step03_sync_check as s3  # noqa: E402
import step04_plan as s4  # noqa: E402
import step05_plan as s5  # noqa: E402

NOW = datetime(2026, 12, 30, 12, 0, 0)


def o2(i, **kw):
    d = {"id": i, "status": "New", "country": "Deutschland", "flag": "Book from DE",
         "source": "WITHOUT REPLACEMENT"}
    d.update(kw)
    return d


class D1RealCountryLabel(unittest.TestCase):
    """The live OM label is 'United Kingdom', not 'UK'."""

    def test_step2_uk_order_with_real_label_is_planned_in_every_mode(self):
        snap = {"page_state": "queue", "new_count": 1, "orders": [
            o2("MOCK-UK1", country="United Kingdom", flag="Book from UK")]}
        for mode in s2.MODES:
            with self.subTest(mode=mode):
                self.assertEqual([m["id"] for m in s2.plan(snap, mode)["to_move"]], ["MOCK-UK1"])

    def test_step1_tags_uk_order_with_real_label(self):
        snap = {"page_state": "queue", "new_count": 1, "in_progress": [],
                "new": [{"id": "MOCK-UK1", "country": "United Kingdom", "source": "WITHOUT REPLACEMENT"}]}
        self.assertEqual(s1.check([snap])["orders"][0]["tag"], "matches Step 2 filter")

    def test_old_short_label_is_gone(self):
        self.assertNotIn("UK", s1.STEP2_COUNTRIES)
        self.assertNotIn("UK", s2.COUNTRIES)


class D2DuplicateOrders(unittest.TestCase):
    def test_step2_duplicate_never_moved_other_orders_still_planned(self):
        snap = {"page_state": "queue", "new_count": 3,
                "orders": [o2("MOCK-D"), o2("MOCK-D"), o2("MOCK-OK")]}
        r = s2.plan(snap, "flag_only_and_source")
        self.assertEqual([m["id"] for m in r["to_move"]], ["MOCK-OK"])
        self.assertEqual([m["id"] for m in r["ambiguous"]], ["MOCK-D"])


class D3SourceScopeFromOmFilter(unittest.TestCase):
    """Rows show the marketplace, not the Source filter value. A list captured with the OM
    Source filter applied declares it in om_source_filter (person-attested, unverified)."""

    def test_step2_declared_filter_counts_marketplace_rows(self):
        snap = {"page_state": "queue", "new_count": 1, "om_source_filter": "WITHOUT REPLACEMENT",
                "orders": [o2("MOCK-1", source="SHOPIFY")]}
        r = s2.plan(snap, "flag_only_and_source")
        self.assertEqual([m["id"] for m in r["to_move"]], ["MOCK-1"])
        self.assertIn("UNVERIFIED", r["source_basis"])

    def test_step2_without_declaration_row_source_still_required(self):
        snap = {"page_state": "queue", "new_count": 1, "orders": [o2("MOCK-1", source="SHOPIFY")]}
        r = s2.plan(snap, "flag_only_and_source")
        self.assertEqual((r["to_move"], len(r["excluded"])), ([], 1))

    def test_step4_declared_filter(self):
        snap = {"page_state": "queue", "new_count": 1, "om_source_filter": "FAIRE",
                "orders": [{"ref": "MOCK-F1", "source": "SHOPIFY", "status": "New", "country": "Deutschland"}]}
        r = s4.plan(snap, "all_faire_in_new")
        self.assertEqual([m["ref"] for m in r["to_move"]], ["MOCK-F1"])

    def test_step5_declared_filter_still_limited_to_upload(self):
        snap = {"page_state": "queue", "queue_count": 2, "om_source_filter": "AVASAM",
                "uploaded_refs": ["MOCK-A1"],
                "orders": [{"ref": "MOCK-A1", "source": "SHOPIFY", "status": "In Progress", "country": "UK"},
                           {"ref": "MOCK-OLD", "source": "SHOPIFY", "status": "In Progress", "country": "UK"}]}
        r = s5.plan(snap)
        self.assertEqual([m["ref"] for m in r["to_move"]], ["MOCK-A1"])
        self.assertEqual([m["ref"] for m in r["excluded"]], ["MOCK-OLD"])

    def test_list_filtered_by_a_different_source_stops(self):
        s2snap = {"page_state": "queue", "new_count": 0, "om_source_filter": "AMAZON", "orders": []}
        self.assertEqual(s2.plan(s2snap, "flag_only_and_source")["status"], "STOP")
        s4snap = {"page_state": "queue", "new_count": 0, "om_source_filter": "AVASAM", "orders": []}
        self.assertEqual(s4.plan(s4snap, "all_faire_in_new")["status"], "STOP")
        s5snap = {"page_state": "queue", "queue_count": 0, "om_source_filter": "FAIRE",
                  "uploaded_refs": ["MOCK-A1"], "orders": []}
        self.assertEqual(s5.plan(s5snap)["status"], "STOP")


class D4PageLimit(unittest.TestCase):
    """Seen live: badge 52, page 'Showing 50'. A truncated list must stop with a clear reason."""

    def test_every_planner_stops_on_truncated_page(self):
        n = [o2("MOCK-%d" % i) for i in range(50)]
        results = {
            "step1": s1.check([{"page_state": "queue", "new_count": 52, "page_limit": 50, "in_progress": [],
                                "new": [{"id": x["id"], "country": "Deutschland", "source": "X"} for x in n]}]),
            "step2": s2.plan({"page_state": "queue", "new_count": 52, "page_limit": 50, "orders": n},
                             "flag_only_and_source"),
            "step3": s3.check([], {"page_state": "queue", "order_count": 52, "page_limit": 50,
                                   "orders": [{"source": "FAIRE", "ref": "R%d" % i, "status": "New"} for i in range(50)]}),
            "step4": s4.plan({"page_state": "queue", "new_count": 52, "page_limit": 50,
                              "orders": [{"ref": "R%d" % i, "source": "FAIRE", "status": "New"} for i in range(50)]},
                             "all_faire_in_new"),
            "step5": s5.plan({"page_state": "queue", "queue_count": 52, "page_limit": 50, "uploaded_refs": ["R1"],
                              "orders": [{"ref": "R%d" % i, "source": "AVASAM", "status": "In Progress"} for i in range(50)]}),
        }
        for name, r in results.items():
            with self.subTest(step=name):
                self.assertEqual(r["status"], "STOP")
                self.assertIn("truncated", r["reason"])

    def test_plain_count_mismatch_still_stops_with_old_reason(self):
        r = s2.plan({"page_state": "queue", "new_count": 5, "orders": [o2("MOCK-1")]}, "flag_only_and_source")
        self.assertEqual(r["status"], "STOP")
        self.assertIn("displayed count 5 != rows read 1", r["reason"])


class D5StaffSafety(unittest.TestCase):
    def snap(self, captured):
        s = {"page_state": "queue", "new_count": 1, "orders": [o2("MOCK-1")]}
        if captured:
            s["captured_at"] = captured
        return s

    def test_fresh_snapshot_passes_and_is_marked_checked(self):
        r = s2.plan(self.snap("2026-12-30T11:59:30"), "flag_only_and_source", now=NOW)
        self.assertEqual((r["status"], r["age_checked"]), ("OK", True))

    def test_old_missing_or_future_snapshot_stops(self):
        for cap in ("2026-12-30T11:50:00", None, "2026-12-30T12:30:00", "not-a-time"):
            with self.subTest(captured=cap):
                self.assertEqual(s2.plan(self.snap(cap), "flag_only_and_source", now=NOW)["status"], "STOP")

    def test_offline_run_says_age_not_checked(self):
        r = s2.plan(self.snap(None), "flag_only_and_source")
        self.assertEqual((r["status"], r["age_checked"]), ("OK", False))
        self.assertIn("age NOT checked", s2.format_report("x", r))

    def test_steps_4_and_5_enforce_age(self):
        old = "2026-12-30T11:00:00"
        r4 = s4.plan({"page_state": "queue", "new_count": 0, "orders": [], "captured_at": old},
                     "all_faire_in_new", now=NOW)
        r5 = s5.plan({"page_state": "queue", "queue_count": 0, "orders": [], "captured_at": old,
                      "uploaded_refs": ["MOCK-A1"]}, now=NOW)
        self.assertEqual((r4["status"], r5["status"]), ("STOP", "STOP"))

    def test_reread_detects_a_colleague_moving_or_changing_an_order(self):
        plan = [{"id": "A"}, {"id": "B"}, {"id": "C"}, {"id": "D"}]
        fresh = [{"id": "A", "status": "New"}, {"id": "C", "status": "Hold"},
                 {"id": "D", "status": "New"}, {"id": "D", "status": "New"}, {"id": "NEW1", "status": "New"}]
        problems = {p["id"]: p["problem"] for p in s2.reread_check(plan, fresh)}
        self.assertEqual(sorted(problems), ["B", "C", "D"])   # A is fine; the new arrival is ignored
        self.assertIn("no longer", problems["B"])
        self.assertIn("Hold", problems["C"])
        self.assertIn("more than once", problems["D"])

    def test_reread_clean_when_nothing_changed(self):
        self.assertEqual(s2.reread_check([{"id": "A"}], [{"id": "A", "status": "New"}]), [])
        self.assertEqual(s4.reread_check([{"ref": "F"}], [{"ref": "F", "status": "New"}]), [])
        self.assertEqual(s5.reread_check([{"ref": "V"}], [{"ref": "V", "status": "In Progress"}]), [])
        self.assertEqual(len(s5.reread_check([{"ref": "V"}], [{"ref": "V", "status": "Hold"}])), 1)


class D6Step3ExtrasInformational(unittest.TestCase):
    def test_old_orders_in_expected_status_do_not_force_review(self):
        expected = [{"source": "AVASAM", "ref": "MOCK-A1"}]
        om = {"page_state": "queue", "order_count": 3, "orders": [
            {"source": "AVASAM", "ref": "MOCK-A1", "status": "In Progress"},
            {"source": "AVASAM", "ref": "MOCK-OLD1", "status": "In Progress"},
            {"source": "FAIRE", "ref": "MOCK-OLD2", "status": "New"}]}
        r = s3.check(expected, om)
        self.assertEqual(r["overall"], "READY")
        self.assertEqual(r["extra"], ["AVASAM/MOCK-OLD1", "FAIRE/MOCK-OLD2"])

    def test_real_problems_still_force_review(self):
        expected = [{"source": "AVASAM", "ref": "MOCK-A1"}]
        om = {"page_state": "queue", "order_count": 1, "orders": [
            {"source": "AVASAM", "ref": "MOCK-A1", "status": "New"}]}
        self.assertEqual(s3.check(expected, om)["overall"], "REVIEW")


class LiveStaysOff(unittest.TestCase):
    def test_nothing_executes_and_no_action_functions_exist(self):
        for mod in (s1, s2, s3, s4, s5):
            for name in ("login", "upload", "accept", "move", "move_to_hold", "click", "submit"):
                self.assertFalse(hasattr(mod, name), (mod.__name__, name))
        self.assertEqual(s2.plan({"page_state": "queue", "new_count": 0, "orders": []},
                                 "flag_only_and_source")["moves_executed"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
