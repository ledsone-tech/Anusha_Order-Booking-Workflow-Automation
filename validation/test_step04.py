"""Local tests for the Step 4 planner (Faire to Hold). Mock data only; moves nothing; no network.
Scope (all FAIRE in New vs only the accepted list) is UNVERIFIED; both are tested."""
import copy
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import step04_plan as s4  # noqa: E402

DATA = os.path.join(HERE, "mock", "step04_mock_oms.json")
ALL, EXP = s4.SCOPES


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def refs(items):
    return sorted(o["ref"] for o in items)


class Step4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = sha(DATA)
        cls.cases = s4.load_cases(DATA)
        cls.pristine = copy.deepcopy(cls.cases)

    def p(self, name, scope):
        c = self.cases[name]
        return s4.plan(c["snapshot"], scope, c.get("expected"))

    def test_B1_only_faire_moves_in_every_scope(self):
        for scope in s4.SCOPES:
            with self.subTest(scope=scope):
                r = self.p("B1_mixed_sources", scope)
                self.assertEqual(refs(r["to_move"]), ["MOCK-FA1", "MOCK-FA2", "MOCK-FA3"])
                self.assertEqual(refs(r["excluded"]), ["MOCK-AV1", "MOCK-AZ1", "MOCK-WR1"])
                self.assertEqual(r["overall"], "READY_TO_PLAN")

    def test_B2_extra_faire_scope_difference(self):
        a = self.p("B2_extra_faire", ALL)
        e = self.p("B2_extra_faire", EXP)
        self.assertEqual(refs(a["to_move"]), ["MOCK-FA1", "MOCK-FA9"])
        self.assertEqual(refs(e["to_move"]), ["MOCK-FA1"])
        self.assertEqual((e["overall"], e["extra"]), ("REVIEW", ["MOCK-FA9"]))
        self.assertEqual(a["overall"], "READY_TO_PLAN")

    def test_B3_waits_until_all_synced(self):
        r = self.p("B3_not_all_synced", EXP)
        self.assertEqual((r["overall"], r["to_move"], r["not_yet_synced"]), ("WAIT", [], ["MOCK-FA2"]))
        self.assertEqual(refs(r["held_back_until_synced"]), ["MOCK-FA1"])

    def test_B3_all_scope_does_not_use_expected_list(self):
        r = self.p("B3_not_all_synced", ALL)
        self.assertEqual((r["overall"], refs(r["to_move"])), ("READY_TO_PLAN", ["MOCK-FA1"]))

    def test_B4_duplicate_rows_never_moved(self):
        for scope in s4.SCOPES:
            with self.subTest(scope=scope):
                r = self.p("B4_duplicate_faire_row", scope)
                self.assertEqual(refs(r["ambiguous"]), ["MOCK-FA1"])
                self.assertNotIn("MOCK-FA1", refs(r["to_move"]))
                self.assertEqual(refs(r["to_move"]), ["MOCK-FA2"])
                self.assertEqual(r["overall"], "REVIEW")

    def test_B5_B6_only_new_status_moves(self):
        for name, status in (("B5_already_hold", "Hold"), ("B6_in_progress", "In Progress")):
            for scope in s4.SCOPES:
                with self.subTest(case=name, scope=scope):
                    r = self.p(name, scope)
                    self.assertEqual(r["to_move"], [])
                    self.assertIn(status, r["excluded"][0]["reason"])

    def test_B5_B6_present_but_wrong_status_is_review_not_wait(self):
        # an accepted order that exists in the OM but is not in New is NOT "still syncing"
        for name in ("B5_already_hold", "B6_in_progress"):
            with self.subTest(case=name):
                r = self.p(name, EXP)
                self.assertEqual((r["overall"], r["wrong_status"], r["not_yet_synced"]),
                                 ("REVIEW", ["MOCK-FA1"], []))
                self.assertEqual(self.p(name, ALL)["overall"], "NOTHING_TO_MOVE")

    def test_B13_wrong_status_and_absent_together(self):
        r = self.p("B13_hold_and_absent", EXP)
        self.assertEqual((r["overall"], r["wrong_status"], r["not_yet_synced"]),
                         ("REVIEW", ["MOCK-FA1"], ["MOCK-FA2"]))
        self.assertEqual(r["to_move"], [])                        # withheld until everything synced
        self.assertEqual(refs(r["held_back_until_synced"]), ["MOCK-FA3"])

    def test_B7_empty(self):
        for scope in s4.SCOPES:
            r = self.p("B7_empty", scope)
            self.assertEqual((r["status"], r["overall"], r["to_move"]), ("OK", "NOTHING_TO_MOVE", []))

    def test_stop_conditions_every_scope(self):
        for name in ("B8_count_mismatch", "B9_login_page", "B10_count_missing"):
            for scope in s4.SCOPES:
                with self.subTest(case=name, scope=scope):
                    r = self.p(name, scope)
                    self.assertEqual((r["status"], r["moves_executed"]), ("STOP", 0))

    def test_B11_unsupported_source_stops(self):
        self.assertEqual(self.p("B11_unsupported_expected_source", EXP)["status"], "STOP")

    def test_B12_expected_duplicate_counted_once(self):
        r = self.p("B12_expected_duplicate", EXP)
        self.assertEqual((refs(r["to_move"]), r["expected_duplicates"]), (["MOCK-FA1"], ["MOCK-FA1"]))

    def test_expected_scope_needs_expected_list(self):
        r = s4.plan(self.cases["B7_empty"]["snapshot"], EXP)  # expected=None
        self.assertEqual(r["status"], "STOP")

    def test_scope_has_no_default(self):
        snap = self.cases["B7_empty"]["snapshot"]
        for bad in ("", "guess", None):
            with self.assertRaises(ValueError):
                s4.plan(snap, bad)
        with self.assertRaises(TypeError):
            s4.plan(snap)

    def test_live_url_refused(self):
        with self.assertRaises(ValueError):
            s4.load_cases("https://example.test/new")

    def test_nothing_is_executed_and_inputs_unchanged(self):
        for name, c in self.cases.items():
            for scope in s4.SCOPES:
                self.assertEqual(s4.plan(c["snapshot"], scope, c.get("expected"))["moves_executed"], 0)
        self.assertEqual(self.cases, self.pristine)
        self.assertEqual(sha(DATA), self.before)

    def test_no_action_functions(self):
        for name in ("login", "upload", "accept", "move", "move_to_hold", "click", "submit"):
            self.assertFalse(hasattr(s4, name), name)

    def test_source_has_no_write_network_or_browser_code(self):
        with open(os.path.join(HERE, "..", "workflows", "step04_plan.py"), encoding="utf-8") as fh:
            src = fh.read().replace('"r"', "")
        for banned in ("'w'", '"w"', "'a'", '"a"', "import requests", "urllib", "socket",
                       "subprocess", "os.remove", "selenium", "playwright", "password"):
            self.assertNotIn(banned, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
