"""Local tests for the Step 1 New Orders check. Mock data only; no network."""
import copy
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import step01_check as s1  # noqa: E402

DATA = os.path.join(HERE, "mock", "step01_mock_oms.json")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class Step1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = sha(DATA)
        cls.cases = s1.load_cases(DATA)
        cls.pristine = copy.deepcopy(cls.cases)
        cls.res = {k: s1.check(v) for k, v in cls.cases.items()}

    def test_T1_empty_new(self):
        r = self.res["T1_empty_new"]
        self.assertEqual((r["status"], r["new_count"], r["in_progress_count"]), ("OK", 0, 3))

    def test_T2_all_processed(self):
        r = self.res["T2_all_processed"]
        self.assertEqual((r["new_count"], r["in_progress_count"]), (0, 5))

    def test_T3_stuck_in_step2_scope(self):
        r = self.res["T3_stuck_in_step2_scope"]
        self.assertEqual(r["new_count"], 4)
        self.assertTrue(all(o["tag"] == "matches Step 2 filter" for o in r["orders"]))

    def test_T4_outside_filter(self):
        r = self.res["T4_stuck_outside_filter"]
        self.assertEqual(r["new_count"], 2)
        self.assertTrue(all(o["tag"] == "outside Step 2 filter" for o in r["orders"]))

    def test_T5_faire_listed(self):
        r = self.res["T5_faire_after_sync"]
        self.assertEqual([o["source"] for o in r["orders"]], ["FAIRE"])

    def test_T6_avasam_in_progress_not_in_new_report(self):
        r = self.res["T6_avasam_in_progress"]
        self.assertEqual((r["new_count"], r["in_progress_count"]), (0, 1))
        self.assertEqual(r["orders"], [])

    def test_T7_arrival(self):
        r = self.res["T7_order_arrives_mid_check"]
        self.assertEqual((r["arrived"], r["left"], r["new_count"]), (["MOCK-203"], [], 3))

    def test_T8_departure(self):
        r = self.res["T8_order_leaves_mid_check"]
        self.assertEqual((r["arrived"], r["left"], r["new_count"]), ([], ["MOCK-303"], 2))

    def test_T9_duplicate(self):
        r = self.res["T9_duplicate_id"]
        self.assertEqual((r["duplicates"], r["new_count"]), (["MOCK-109"], 1))

    def test_T10_unexpected_page_stops(self):
        r = self.res["T10_unexpected_page"]
        self.assertEqual(r["status"], "STOP")
        self.assertIn("unexpected page", r["reason"])

    def test_T11_unreadable_count_stops(self):
        r = self.res["T11_unreadable_count"]
        self.assertEqual(r["status"], "STOP")
        self.assertIn("cannot verify", r["reason"])

    def test_count_mismatch_stops(self):
        snap = copy.deepcopy(self.cases["T3_stuck_in_step2_scope"])
        snap[0]["new_count"] = 9
        self.assertEqual(s1.check(snap)["status"], "STOP")

    def test_no_snapshot_stops(self):
        self.assertEqual(s1.check([])["status"], "STOP")

    def test_live_url_refused(self):
        with self.assertRaises(ValueError):
            s1.load_cases("https://example.test/inprogress")

    def test_T12_zero_changes(self):
        # input data unchanged in memory and on disk; every report states 0 changes
        self.assertEqual(self.cases, self.pristine)
        self.assertEqual(sha(DATA), self.before)
        for r in self.res.values():
            if r["status"] == "OK":
                self.assertEqual(r["changes_made"], 0)

    def test_source_has_no_write_or_network(self):
        src = open(os.path.join(HERE, "..", "workflows", "step01_check.py"), encoding="utf-8").read()
        for banned in ("'w'", '"w"', "'a'", '"a"', "import requests", "urllib", "socket", "subprocess", "os.remove"):
            self.assertNotIn(banned, src.replace('"r"', ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
