"""Local tests for the Step 3 sync checker. Mock data only; read-only; no network."""
import copy
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import step03_sync_check as s3  # noqa: E402

DATA = os.path.join(HERE, "mock", "step03_mock_oms.json")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class Step3Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = sha(DATA)
        cls.cases = s3.load_cases(DATA)
        cls.pristine = copy.deepcopy(cls.cases)
        cls.res = {k: s3.check(v["expected"], v["om"]) for k, v in cls.cases.items()}

    def test_A1_all_synced(self):
        r = self.res["A1_all_synced"]
        self.assertEqual(r["overall"], "READY")
        self.assertEqual(r["step4_candidates"], ["MOCK-FA1", "MOCK-FA2"])
        self.assertEqual(r["step5_candidates"], ["MOCK-AV1", "MOCK-AV2"])

    def test_A2_not_yet_waits(self):
        r = self.res["A2_faire_not_yet"]
        self.assertEqual((r["overall"], r["counts"]["NOT_YET"], r["counts"]["SYNCED"]), ("WAIT", 1, 1))
        self.assertEqual(r["step4_candidates"], ["MOCK-FA1"])

    def test_A3_faire_in_hold(self):
        r = self.res["A3_faire_already_hold"]
        self.assertEqual((r["overall"], r["counts"]["WRONG_STATUS"]), ("REVIEW", 1))
        self.assertEqual(r["step4_candidates"], [])

    def test_A4_avasam_in_new(self):
        r = self.res["A4_avasam_in_new"]
        self.assertEqual((r["overall"], r["counts"]["WRONG_STATUS"]), ("REVIEW", 1))
        self.assertEqual(r["step5_candidates"], [])

    def test_A5_duplicate_in_om(self):
        r = self.res["A5_duplicate_in_om"]
        self.assertEqual((r["overall"], r["counts"]["DUPLICATE_IN_OM"]), ("REVIEW", 1))

    def test_A6_extra_listed_but_informational(self):
        # Audit defect 6: extras are listed but no longer force REVIEW on their own.
        r = self.res["A6_extra_faire"]
        self.assertEqual((r["overall"], r["extra"]), ("READY", ["FAIRE/MOCK-FA9"]))

    def test_A7_nothing_expected(self):
        self.assertEqual(self.res["A7_nothing_expected"]["overall"], "NOTHING_EXPECTED")

    def test_A8_A9_A10_A11_stop(self):
        for name in ("A8_count_mismatch", "A9_login_page", "A10_count_missing", "A11_unsupported_source"):
            with self.subTest(case=name):
                r = self.res[name]
                self.assertEqual((r["status"], r["changes_made"]), ("STOP", 0))

    def test_A12_expected_duplicate_counted_once(self):
        r = self.res["A12_expected_duplicate"]
        self.assertEqual((r["overall"], r["counts"]["SYNCED"], r["expected_duplicates"]),
                         ("READY", 1, ["FAIRE/MOCK-FA1"]))

    def test_A13_shipped_is_wrong_status(self):
        r = self.res["A13_faire_shipped"]
        self.assertEqual((r["overall"], r["counts"]["WRONG_STATUS"]), ("REVIEW", 1))

    # A14: manual boundary and read-only guarantees
    def test_manual_steps_not_implemented(self):
        for name in ("login", "upload", "upload_csv", "accept", "accept_order", "sync", "move_to_hold"):
            self.assertFalse(hasattr(s3, name), name)

    def test_live_url_refused(self):
        with self.assertRaises(ValueError):
            s3.load_cases("https://example.test/orders")

    def test_zero_changes_and_inputs_unchanged(self):
        for r in self.res.values():
            self.assertEqual(r["changes_made"], 0)
        self.assertEqual(self.cases, self.pristine)
        self.assertEqual(sha(DATA), self.before)

    def test_source_has_no_write_network_or_browser_code(self):
        with open(os.path.join(HERE, "..", "workflows", "step03_sync_check.py"), encoding="utf-8") as fh:
            src = fh.read().replace('"r"', "")
        for banned in ("'w'", '"w"', "'a'", '"a"', "import requests", "urllib", "socket",
                       "subprocess", "os.remove", "selenium", "playwright", "password"):
            self.assertNotIn(banned, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
