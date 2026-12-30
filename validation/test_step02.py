"""Local tests for the Step 2 planner. Mock data only; no moves; no network.
Whether both groups (Booking Flag, Country) are required, and how they combine, is UNVERIFIED.
These tests check the planner under every candidate mode, not the real OM."""
import copy
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import step02_plan as s2  # noqa: E402

DATA = os.path.join(HERE, "mock", "step02_mock_oms.json")
FLAG_ONLY, COUNTRY_ONLY, AND, OR = s2.MODES

CORE = ["MOCK-F1", "MOCK-F2", "MOCK-F3", "MOCK-F4"]  # flag and country both match, same market

# Flag x Country matrix: expected result per candidate mode (UNVERIFIED candidates)
EXPECTED = {
    FLAG_ONLY:    {"move": CORE + ["MOCK-F10", "MOCK-F5"], "ambiguous": ["MOCK-F8"],
                   "excluded": ["MOCK-F6", "MOCK-F7", "MOCK-F9"]},
    COUNTRY_ONLY: {"move": CORE + ["MOCK-F6", "MOCK-F9"], "ambiguous": ["MOCK-F8"],
                   "excluded": ["MOCK-F10", "MOCK-F5", "MOCK-F7"]},
    AND:          {"move": CORE, "ambiguous": ["MOCK-F8"],
                   "excluded": ["MOCK-F10", "MOCK-F5", "MOCK-F6", "MOCK-F7", "MOCK-F9"]},
    OR:           {"move": CORE + ["MOCK-F10", "MOCK-F5", "MOCK-F6", "MOCK-F9"], "ambiguous": ["MOCK-F8"],
                   "excluded": ["MOCK-F7"]},
}


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def ids(items):
    return sorted(o["id"] for o in items)


class Step2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = sha(DATA)
        cls.cases = s2.load_cases(DATA)
        cls.pristine = copy.deepcopy(cls.cases)

    def p(self, name, mode):
        return s2.plan(self.cases[name], mode)

    def test_four_candidate_modes_exist(self):
        self.assertEqual(len(s2.MODES), 4)

    def test_matrix_every_mode(self):
        for mode, exp in EXPECTED.items():
            with self.subTest(mode=mode):
                r = self.p("matrix_flag_x_country", mode)
                self.assertEqual(ids(r["to_move"]), sorted(exp["move"]))
                self.assertEqual(ids(r["ambiguous"]), sorted(exp["ambiguous"]))
                self.assertEqual(ids(r["excluded"]), sorted(exp["excluded"]))
                self.assertFalse(r["mode_verified"])

    def test_modes_give_different_results(self):
        # shows the unverified choice changes what would move
        moves = [tuple(ids(self.p("matrix_flag_x_country", m)["to_move"])) for m in s2.MODES]
        self.assertEqual(len(set(moves)), 4)

    def test_conflicting_flag_country_never_moved(self):
        for mode in s2.MODES:
            r = self.p("matrix_flag_x_country", mode)
            self.assertNotIn("MOCK-F8", ids(r["to_move"]))
            self.assertIn("MOCK-F8", ids(r["ambiguous"]))

    def test_without_replacement_required_in_every_mode(self):
        for mode in s2.MODES:
            r = self.p("sources", mode)
            self.assertEqual(ids(r["to_move"]), ["MOCK-S1"])
            self.assertEqual(len(r["excluded"]), 4)  # AMAZON, REPLACEMENT, RESEND, FAIRE

    def test_other_countries_and_flags_excluded(self):
        for mode in s2.MODES:
            self.assertEqual(self.p("other_countries", mode)["to_move"], [])

    def test_only_new_status_planned(self):
        for mode in s2.MODES:
            r = self.p("status_filter", mode)
            self.assertEqual(ids(r["to_move"]), ["MOCK-H3"])
            self.assertEqual(len(r["excluded"]), 2)

    def test_duplicate_is_ambiguous_and_never_moved(self):
        # Audit defect 2: a duplicated id was planned for moving; it must be left to a person.
        for mode in s2.MODES:
            r = self.p("duplicates", mode)
            self.assertEqual((ids(r["to_move"]), ids(r["ambiguous"]), r["duplicates"]),
                             ([], ["MOCK-D1"], ["MOCK-D1"]))

    def test_empty_list(self):
        for mode in s2.MODES:
            r = self.p("empty", mode)
            self.assertEqual((r["status"], r["to_move"], r["ambiguous"]), ("OK", [], []))

    def test_stop_conditions_every_mode(self):
        for mode in s2.MODES:
            for case in ("count_mismatch", "count_missing", "unexpected_page"):
                with self.subTest(mode=mode, case=case):
                    r = self.p(case, mode)
                    self.assertEqual((r["status"], r["moves_executed"]), ("STOP", 0))

    def test_mode_has_no_default(self):
        with self.assertRaises(ValueError):
            s2.plan(self.cases["empty"], "")
        with self.assertRaises(ValueError):
            s2.plan(self.cases["empty"], "guess")
        with self.assertRaises(TypeError):
            s2.plan(self.cases["empty"])

    def test_live_url_refused(self):
        with self.assertRaises(ValueError):
            s2.load_cases("https://example.test/hold")

    def test_zero_moves_and_inputs_unchanged(self):
        for name in self.cases:
            for mode in s2.MODES:
                self.assertEqual(s2.plan(self.cases[name], mode)["moves_executed"], 0)
        self.assertEqual(self.cases, self.pristine)
        self.assertEqual(sha(DATA), self.before)

    def test_source_has_no_write_network_or_move_code(self):
        with open(os.path.join(HERE, "..", "workflows", "step02_plan.py"), encoding="utf-8") as fh:
            src = fh.read().replace('"r"', "")
        for banned in ("'w'", '"w"', "'a'", '"a"', "import requests", "urllib", "socket",
                       "subprocess", "os.remove", "selenium", "playwright"):
            self.assertNotIn(banned, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
