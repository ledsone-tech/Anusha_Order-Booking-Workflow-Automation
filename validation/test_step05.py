"""Local tests for the Step 5 planner (Avasam to Hold). Mock data only; moves nothing; no network."""
import copy
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import step05_plan as s5  # noqa: E402

DATA = os.path.join(HERE, "mock", "step05_mock_oms.json")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def refs(items):
    return sorted(o["ref"] for o in items)


class Step5Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = sha(DATA)
        cls.cases = s5.load_cases(DATA)
        cls.pristine = copy.deepcopy(cls.cases)

    def p(self, name):
        return s5.plan(self.cases[name]["snapshot"])

    def test_C1_only_avasam_moves(self):
        r = self.p("C1_mixed_sources")
        self.assertEqual(refs(r["to_move"]), ["MOCK-AV1", "MOCK-AV2"])
        self.assertEqual(refs(r["excluded"]), ["MOCK-AZ1", "MOCK-FA1", "MOCK-WR1"])
        self.assertEqual(r["overall"], "READY_TO_PLAN")

    def test_C2_duplicate_rows_never_moved(self):
        r = self.p("C2_duplicate_avasam_row")
        self.assertEqual(refs(r["ambiguous"]), ["MOCK-AV1"])
        self.assertEqual(refs(r["to_move"]), ["MOCK-AV2"])
        self.assertEqual(r["overall"], "REVIEW")

    def test_C3_already_hold_not_moved(self):
        r = self.p("C3_already_hold")
        self.assertEqual((r["to_move"], r["overall"]), ([], "NOTHING_TO_MOVE"))

    def test_C4_avasam_in_new_is_moved_from_its_verified_queue(self):
        r = self.p("C4_avasam_in_new")
        self.assertEqual(sorted(refs(r["to_move"])), ["MOCK-AV1", "MOCK-AV2"])
        self.assertEqual({m["ref"]: m["from_status"] for m in r["to_move"]}, {"MOCK-AV1": "New", "MOCK-AV2": "In Progress"})
        self.assertEqual((r["review"], r["overall"]), ([], "READY_TO_PLAN"))

    def test_C4b_other_queues_still_go_to_a_person_and_reread_uses_each_orders_own_queue(self):
        import step05_plan as s5
        for status in ("Queue", "Packing", "Don't send", "Dispatched"):
            snap = dict(self.cases["C4_avasam_in_new"]["snapshot"])
            snap["orders"] = [dict(o, status=status) if o["ref"] == "MOCK-AV1" else o for o in snap["orders"]]
            r = s5.plan(snap)
            self.assertEqual(refs(r["review"]), ["MOCK-AV1"], status)
            self.assertNotIn("MOCK-AV1", refs(r["to_move"]))
        moves = self.p("C4_avasam_in_new")["to_move"]
        fresh = [{"ref": "MOCK-AV1", "status": "New"}, {"ref": "MOCK-AV2", "status": "In Progress"}]
        self.assertEqual(s5.reread_check(moves, fresh), [])
        fresh[0]["status"] = "Hold"                                      # moved by someone since the plan
        self.assertEqual([p["ref"] for p in s5.reread_check(moves, fresh)], ["MOCK-AV1"])

    def test_C5_upload_absent_from_om_waits(self):
        r = self.p("C5_empty")
        self.assertEqual((r["status"], r["overall"], r["to_move"]), ("OK", "WAIT", []))
        self.assertEqual(r["not_yet_in_om"], ["MOCK-AV1"])

    def test_C9_older_avasam_not_in_upload_never_moved(self):
        r = self.p("C9_older_avasam_not_in_upload")
        self.assertEqual(refs(r["to_move"]), ["MOCK-AV2"])
        self.assertEqual(refs(r["excluded"]), ["MOCK-OLD1"])
        self.assertEqual(r["overall"], "READY_TO_PLAN")

    def test_C10_partial_sync_withholds_plan(self):
        r = self.p("C10_upload_not_fully_synced")
        self.assertEqual((r["overall"], r["to_move"]), ("WAIT", []))
        self.assertEqual(refs(r["held_back"]), ["MOCK-AV1"])
        self.assertEqual(r["not_yet_in_om"], ["MOCK-AV2"])

    def test_stop_conditions(self):
        for name in ("C6_count_mismatch", "C7_login_page", "C8_count_missing", "C11_uploaded_refs_missing"):
            with self.subTest(case=name):
                r = self.p(name)
                self.assertEqual((r["status"], r["moves_executed"]), ("STOP", 0))

    def test_live_url_refused(self):
        with self.assertRaises(ValueError):
            s5.load_cases("https://example.test/in-progress")

    def test_main_runs_and_rejects_bad_args(self):
        self.assertEqual(s5.main(["x", DATA]), 0)
        self.assertEqual(s5.main(["x"]), 2)
        self.assertEqual(s5.main(["x", "https://example.test/a"]), 2)

    def test_mock_data_is_marked_mock(self):
        for c in self.cases.values():
            for o in c["snapshot"]["orders"]:
                self.assertTrue(o["ref"].startswith("MOCK-"))

    def test_nothing_is_executed_and_inputs_unchanged(self):
        for c in self.cases.values():
            self.assertEqual(s5.plan(c["snapshot"])["moves_executed"], 0)
        self.assertEqual(self.cases, self.pristine)
        self.assertEqual(sha(DATA), self.before)

    def test_no_action_functions(self):
        for name in ("login", "upload", "accept", "move", "move_to_hold", "click", "submit"):
            self.assertFalse(hasattr(s5, name), name)

    def test_source_has_no_write_network_or_browser_code(self):
        with open(os.path.join(HERE, "..", "workflows", "step05_plan.py"), encoding="utf-8") as fh:
            src = fh.read().replace('"r"', "")
        for banned in ("'w'", '"w"', "'a'", '"a"', "import requests", "urllib", "socket",
                       "subprocess", "os.remove", "selenium", "playwright", "password"):
            self.assertNotIn(banned, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
