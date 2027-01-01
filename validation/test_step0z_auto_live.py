"""phase1_live (real-OM entry point) and phase1_auto (automatic execution, disabled by default): wiring and gates only."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import hold_move as hm  # noqa: E402
import integration as it  # noqa: E402
import om_driver as dr  # noqa: E402
import phase1_auto as au  # noqa: E402
import phase1_live as lv  # noqa: E402
import phase1_run as pr  # noqa: E402


class Boom:
    """A reader that fails on any use: proves a disabled run never touches the OM."""

    def __getattr__(self, name):
        raise AssertionError("the OM was touched: %s" % name)


class Live(unittest.TestCase):
    def run_main(self, argv, env):
        out, calls = [], []

        def build(origin, **kw):
            calls.append(("build", origin, kw))
            return "READER", mock.Mock()

        def run(step, reader, mover, **kw):
            calls.append(("run", step, mover, kw))
            return {"status": "VERIFIED_DRY_RUN"}

        code = lv.main(["phase1_live.py"] + argv, env=env, build=build, run=run, out=out.append)
        return code, out, calls

    def test_nothing_is_contacted_without_the_origin_or_with_bad_arguments(self):
        for argv, env in ((["2"], {}), (["6"], {"OM_BASE_URL": "https://x.test"}), ([], {"OM_BASE_URL": "https://x.test"}),
                          (["2", "--live"], {"OM_BASE_URL": "https://x.test"}), (["4"], {"OM_BASE_URL": "https://x.test"}),
                          (["2", "--bogus"], {"OM_BASE_URL": "https://x.test"}), (["2", "--max-moves", "x"], {"OM_BASE_URL": "https://x.test"})):
            with self.subTest(argv=argv, env=env):
                code, out, calls = self.run_main(argv, env)
                self.assertEqual((code, calls), (2, []))

    def test_dry_run_is_the_default_and_passes_no_mover_and_no_live_flag(self):
        code, out, calls = self.run_main(["2"], {"OM_BASE_URL": "https://x.test"})
        self.assertEqual(code, 0)
        _, _, kw = calls[0]
        self.assertEqual((kw["move"], kw["allow_live"]), (False, True))              # read gate only; no Move driver
        _, step, mover, rk = calls[1]
        self.assertEqual((step, mover, rk["dry_run"], rk["allow_live"], rk["max_moves"]), (2, None, True, False, 1))

    def test_live_passes_the_move_driver_the_approval_and_the_one_order_cap(self):
        code, out, calls = self.run_main(["2", "--live", "--approval", "approved:1000300"], {"OM_BASE_URL": "https://x.test"})
        self.assertEqual(code, 0)
        self.assertTrue(calls[0][2]["move"])
        rk = calls[1][3]
        self.assertEqual((rk["dry_run"], rk["allow_live"], rk["approval"], rk["max_moves"], rk["full_activation"]),
                         (False, True, "approved:1000300", 1, None))

    def test_a_refusal_is_a_clean_stop_not_a_retry(self):
        def run(*a, **k):
            raise hm.MoveRefused("nope")
        out = []
        code = lv.main(["phase1_live.py", "2"], env={"OM_BASE_URL": "https://x.test"}, build=lambda *a, **k: ("R", mock.Mock()),
                       run=run, out=out.append)
        self.assertEqual((code, out), (1, ["STOPPED: nope"]))

    def test_the_real_drivers_refuse_to_be_built_without_their_gates(self):
        for kw in ({"allow_live": False, "env": {"OM_READER_LIVE": "1"}}, {"allow_live": True, "env": {}}):
            with self.assertRaises(dr.DriverError):
                lv.build_stack("https://x.test", **kw)
        for env in ({"OM_READER_LIVE": "1"}, {"OM_MOVE_LIVE": "1"}):
            with self.assertRaises(dr.DriverError):
                lv.build_stack("https://x.test", allow_live=True, env=env, move=True)

    def test_the_number_list_is_local_non_empty_and_unique(self):
        d = tempfile.mkdtemp()
        try:
            good, dup, empty = (os.path.join(d, n) for n in ("g.txt", "d.txt", "e.txt"))
            open(good, "w").write("A-1\n\nA-2\n")
            open(dup, "w").write("A-1\nA-1\n")
            open(empty, "w").write("\n \n")
            self.assertEqual(lv.read_numbers(good), ["A-1", "A-2"])
            for bad in (dup, empty, "https://x.test/list.txt", None):
                with self.assertRaises(ValueError):
                    lv.read_numbers(bad)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Step3(unittest.TestCase):
    ENV = {"OM_BASE_URL": "https://x.test"}

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def f(self, name, text):
        path = os.path.join(self.d, name)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        return path

    def run3(self, argv, env=None, sync=None):
        out, calls = [], []

        def build(origin, **kw):
            calls.append(("build", kw))
            return "READER", mock.Mock()

        def fake_sync(reader, expected):
            calls.append(("sync", expected))
            return {"sync": {"status": "OK", "overall": "READY", "counts": {"SYNCED": 2, "NOT_YET": 0, "WRONG_STATUS": 0, "DUPLICATE_IN_OM": 0},
                             "step4_candidates": ["F-1"], "step5_candidates": ["A-1"]}}
        code = lv.main(["phase1_live.py", "3"] + argv, env=self.ENV if env is None else env, build=build, sync=sync or fake_sync, out=out.append)
        return code, out, calls

    def test_it_only_reads_and_refuses_every_write_flag_or_missing_list(self):
        faire = self.f("f.txt", "F-1\n")
        for argv in (["--live"], ["--approval", "approved:1"], ["--full-activation", "x"], [], ["--faire-file", faire, "--live"],
                     ["--avasam-csv", faire], ["--avasam-column", "X"],
                     ["--faire-file", faire, "--avasam-file", faire, "--avasam-csv", faire, "--avasam-column", "X"]):
            with self.subTest(argv=argv):
                code, out, calls = self.run3(argv)
                self.assertNotEqual(code, 0)
                self.assertEqual(calls, [])                                           # nothing was contacted
        self.assertEqual(self.run3(["--faire-file", faire], env={})[0], 2)             # no origin

    def test_the_lists_become_the_expected_sources_and_the_summary_has_no_extra_data(self):
        faire = self.f("f.txt", "F-1\nF-2\n")
        csv_path = self.f("a.csv", "Order No,Customer Name,Address\nA-1,Jane Doe,1 Test Road\nA-2,Joe Roe,2 Test Road\n")
        code, out, calls = self.run3(["--faire-file", faire, "--avasam-csv", csv_path, "--avasam-column", "Order No"])
        self.assertEqual(code, 0)
        self.assertEqual(calls[1][1], [{"source": "FAIRE", "ref": "F-1"}, {"source": "FAIRE", "ref": "F-2"},
                                       {"source": "AVASAM", "ref": "A-1"}, {"source": "AVASAM", "ref": "A-2"}])
        text = " ".join(out)
        self.assertIn("changes made: 0", text)
        for secret in ("Jane", "Doe", "Test Road", "Customer Name"):
            self.assertNotIn(secret, text)
        self.assertFalse(calls[0][1]["move"])                                           # the read-only driver, never the Move driver

    def test_csv_reading_is_one_named_column_and_fails_closed(self):
        good = self.f("g.csv", "﻿Order No,Name\nA-1,x\nA-2,y\n")
        self.assertEqual(lv.read_csv_column(good, "Order No"), ["A-1", "A-2"])           # also with a BOM
        for path, col in ((good, "Missing"), (good, ""), (self.f("d.csv", "Order No\nA-1\nA-1\n"), "Order No"),
                          (self.f("e.csv", "Order No\n\n"), "Order No"), ("https://x.test/a.csv", "Order No"), (None, "Order No")):
            with self.assertRaises(ValueError):
                lv.read_csv_column(path, col)

    def test_the_avasam_import_facts_and_excel_is_refused(self):
        self.assertEqual((lv.AVASAM_IMPORT["accept"], lv.AVASAM_IMPORT["endpoint"], lv.AVASAM_IMPORT["required_choice"]),
                         (".csv", "/upload/csv-file", "booking_flag"))
        self.assertIn(lv.AVASAM_IMPORT["default_flag"], lv.AVASAM_IMPORT["flag_options"])
        with self.assertRaises(ValueError) as cm:
            lv.read_csv_column(self.f("orders.xlsx", "Order No" + chr(10) + "A-1" + chr(10)), "Order No")
        self.assertIn(".csv only", str(cm.exception))

    def test_a_failed_sync_read_is_a_clean_stop(self):
        faire = self.f("f.txt", "F-1\n")

        def boom(reader, expected):
            raise RuntimeError("sign-in page")
        code, out, calls = self.run3(["--faire-file", faire], sync=boom)
        self.assertEqual((code, out[-1]), (1, "STOPPED: sign-in page"))

    def test_end_to_end_on_the_mock_om_reports_where_each_order_is_and_changes_nothing(self):
        from test_step0z_integration import make, FAIRE, AVASAM
        from test_step0z_om_reader import reader as mk_reader
        site = make()
        faire = self.f("f.txt", "\n".join(FAIRE) + "\n")
        av = self.f("a.txt", "\n".join(AVASAM) + "\n")
        out = []
        code = lv.main(["phase1_live.py", "3", "--faire-file", faire, "--avasam-file", av], env=self.ENV,
                       build=lambda origin, **kw: (mk_reader(site), mock.Mock()), sync=it.sync_report, out=out.append)
        self.assertEqual(code, 0)
        self.assertIn("READY | SYNCED 4, NOT_YET 0, WRONG_STATUS 0, DUPLICATE 0", out[-1])
        self.assertIn(FAIRE[0], out[-1])
        self.assertIn(AVASAM[0], out[-1])
        self.assertEqual({a for a, _ in site.asked}, {"open_list", "goto_page"})         # views only: nothing opened or pressed
        late = make(drop=("F2",))                                                        # one Faire order has not synced yet
        out = []
        lv.main(["phase1_live.py", "3", "--faire-file", faire, "--avasam-file", av], env=self.ENV,
                build=lambda origin, **kw: (mk_reader(late), mock.Mock()), sync=it.sync_report, out=out.append)
        self.assertIn("WAIT | SYNCED 3, NOT_YET 1", out[-1])


class Auto(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.auto = os.path.join(self.d, "auto.json")
        self.calls = []

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def write(self, **cfg):
        base = {"enabled": au.SWITCH, "pilot_passed": True, "max_moves_per_run": 1}
        base.update(cfg)
        with open(self.auto, "w") as fh:
            json.dump(base, fh)

    def fake_run(self, results=None, fail_step=None):
        def run(step, reader, mover, **kw):
            self.calls.append((step, mover, dict(kw)))
            if step == fail_step:
                raise hm.MoveRefused("boom")
            if kw["dry_run"]:
                return {"status": "VERIFIED_DRY_RUN", "orders": ["123%04d" % step]}
            return {"status": "MOVED", "orders": kw["approval"]}
        return mock.patch.object(pr, "run_step", run)

    def test_disabled_by_default_and_touches_nothing(self):
        r = au.run_once(Boom(), auto_path=self.auto)                           # no file
        self.assertEqual((r["status"], r["reason"]), ("DISABLED", "no switch file"))
        for cfg in ({"enabled": "yes"}, {"enabled": True}, {"pilot_passed": False}, {"pilot_passed": "true"},
                    {"max_moves_per_run": 0}, {"max_moves_per_run": 6}, {"max_moves_per_run": True}, {"max_moves_per_run": "1"}):
            with self.subTest(cfg=cfg):
                self.write(**cfg)
                with self.fake_run():
                    r = au.run_once(Boom(), auto_path=self.auto)
                self.assertEqual((r["status"], self.calls), ("DISABLED", []))
        with open(self.auto, "w") as fh:
            fh.write("not json")
        self.assertEqual(au.run_once(Boom(), auto_path=self.auto)["status"], "DISABLED")

    def test_the_module_never_creates_its_own_switch(self):
        with open(os.path.join(HERE, "..", "workflows", "phase1_auto.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn('open(path, "w"', src)
        self.assertNotIn("json.dump", src)
        self.assertFalse(os.path.exists(au.AUTO_FILE))

    def test_enabled_is_still_a_dry_run_by_default_in_step_order_one_pass(self):
        self.write()
        with self.fake_run():
            r = au.run_once("R", auto_path=self.auto, numbers_by_step={4: ["F"], 5: ["A"]})
        self.assertEqual(r["status"], "DONE")
        self.assertEqual([c[0] for c in self.calls], [2, 4, 5])                  # one pass, no loop
        self.assertTrue(all(c[2]["dry_run"] for c in self.calls))
        self.assertTrue(all(c[1] is None for c in self.calls))

    def test_steps_4_and_5_are_skipped_without_their_lists(self):
        self.write()
        with self.fake_run():
            r = au.run_once("R", auto_path=self.auto)
        self.assertEqual([c[0] for c in self.calls], [2])
        self.assertEqual((r["steps"][4]["status"], r["steps"][5]["status"]), ("SKIPPED", "SKIPPED"))

    def test_a_live_pass_needs_the_explicit_flags_and_uses_the_verified_ids_as_approval(self):
        self.write()
        with self.fake_run():
            r = au.run_once("R", "MOVER", auto_path=self.auto, dry_run=False, allow_live=True, env={"X": "1"})
        live = [c for c in self.calls if not c[2]["dry_run"]]
        self.assertEqual([c[0] for c in live], [2])
        self.assertEqual((live[0][1], live[0][2]["approval"], live[0][2]["max_moves"], live[0][2]["allow_live"]),
                         ("MOVER", hm.approval_for(["1230002"]), 1, True))

    def test_more_than_one_move_per_run_needs_the_full_activation_token(self):
        self.write(max_moves_per_run=3)
        with self.fake_run():
            self.assertEqual(au.run_once("R", auto_path=self.auto)["status"], "DISABLED")
            self.assertEqual(au.run_once("R", auto_path=self.auto, full_activation="yes")["status"], "DISABLED")
            self.assertEqual(au.run_once("R", auto_path=self.auto, full_activation=pr.FULL_ACTIVATION_TOKEN)["status"], "DONE")

    def test_a_failing_step_stops_the_rest_and_nothing_is_retried(self):
        self.write()
        with self.fake_run(fail_step=2):
            r = au.run_once("R", auto_path=self.auto, numbers_by_step={4: ["F"], 5: ["A"]})
        self.assertEqual((r["status"], [c[0] for c in self.calls]), ("STOPPED", [2]))


if __name__ == "__main__":
    unittest.main()
