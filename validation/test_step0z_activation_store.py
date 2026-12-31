"""Tests for the persistent activation baseline and handled-order tracking. Mock data only.
Everything runs in a temporary folder; no OM, no network, no real order reference."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import activation_store as st  # noqa: E402
import step02_plan as s2  # noqa: E402
import step04_plan as s4  # noqa: E402
import step05_plan as s5  # noqa: E402

ACT = "2026-12-30T10:00:00"
NOW = datetime(2026, 12, 30, 10, 30, 0)
CAPTURED = "2026-12-30T10:29:30"


def captures(**overrides):
    base = {"New": ["MOCK-OLD1", "MOCK-OLD2"], "Queue": ["MOCK-Q1"],
            "In Progress": ["MOCK-IP1", "MOCK-IP2", "MOCK-IP3"], "Packing": ["MOCK-PK1"],
            "Hold": ["MOCK-H1"], "Don't send": []}
    base.update(overrides)
    return [{"queue": q, "count": len(r), "refs": r, "captured_at": "2026-12-30T09:55:00"}
            for q, r in base.items()]


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.path = os.path.join(self.root, "state", "activation.json")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def init(self):
        b = st.build_baseline(captures(), ACT)
        return st.create_activation(b["baseline_refs"], ACT, "Test Person", self.path, self.root)

    def raw(self):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def put(self, data):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def files(self):
        return sorted(os.listdir(os.path.dirname(self.path)))


class Baseline(StoreCase):
    def test_build_and_create_round_trip(self):
        d = self.init()
        self.assertEqual(d["activated_at"], ACT)
        self.assertEqual(d["approved_by"], "Test Person")
        self.assertEqual(len(d["baseline_refs"]), 8)
        self.assertEqual(d["handled"], {})
        self.assertEqual(self.files(), ["activation.json"])          # no .tmp or .lock left behind

    def test_baseline_is_never_overwritten(self):
        self.init()
        before = self.raw()
        with self.assertRaises(st.StoreError):
            st.create_activation(["MOCK-OTHER"], ACT, "Someone", self.path, self.root)
        self.assertEqual(self.raw(), before)

    def test_incomplete_captures_are_refused(self):
        c = captures()
        short = [dict(x, count=x["count"] + 1) if x["queue"] == "In Progress" else x for x in c]
        for bad, why in ((short, "count mismatch (a page missing)"),
                         ([x for x in c if x["queue"] != "Hold"], "queue missing"),
                         (c + [dict(c[0])], "queue twice"),
                         ([dict(x, queue="Dispatched") if x["queue"] == "Hold" else x for x in c], "unknown queue"),
                         ([dict(x, captured_at="2026-12-30T09:00:00") if x["queue"] == "New" else x for x in c], "too old"),
                         ([dict(x, captured_at="2026-12-30T10:05:00") if x["queue"] == "New" else x for x in c], "after activation"),
                         (captures(New=["MOCK-A", "MOCK-A"]), "duplicate rows in a queue"),
                         (captures(**{k: [] for k in ("New", "Queue", "In Progress", "Packing", "Hold")}), "empty baseline")):
            with self.subTest(why=why):
                with self.assertRaises(st.StoreError):
                    st.build_baseline(bad, ACT)

    def test_order_moved_between_queues_during_capture_is_noted_not_lost(self):
        b = st.build_baseline(captures(Queue=["MOCK-OLD1"]), ACT)
        self.assertIn("MOCK-OLD1", b["baseline_refs"])
        self.assertEqual(b["moved_during_capture"], ["MOCK-OLD1"])

    def test_create_validation(self):
        for refs, when, who in ((["A", "A"], ACT, "P"), ([], ACT, "P"), ([" A"], ACT, "P"), ([1], ACT, "P"),
                                (["A"], "nope", "P"), (["A"], "2026-12-30T10:00:00+00:00", "P"), (["A"], ACT, ""), (["A"], ACT, None)):
            with self.subTest(refs=refs, when=when, who=who):
                with self.assertRaises(st.StoreError):
                    st.create_activation(refs, when, who, self.path, self.root)
        self.assertFalse(os.path.exists(self.path))


class TamperAndPaths(StoreCase):
    def test_tampered_or_broken_state_is_refused(self):
        self.init()
        good = self.raw()
        edits = {
            "baseline edited": lambda d: d["baseline_refs"].append("MOCK-SNEAKY"),
            "digest removed": lambda d: d.pop("baseline_sha256"),
            "time edited": lambda d: d.update(activated_at="2026-12-30T09:00:00"),
            "version": lambda d: d.update(version=99),
            "no approver": lambda d: d.update(approved_by=""),
            "baseline order marked handled": lambda d: d["handled"].update(
                {"MOCK-OLD1": {"state": "claimed", "step": 2, "claimed_at": ACT}}),
            "bad entry state": lambda d: d["handled"].update(
                {"MOCK-N": {"state": "done", "step": 2, "claimed_at": "2026-12-30T10:05:00"}}),
            "claim before activation": lambda d: d["handled"].update(
                {"MOCK-N": {"state": "claimed", "step": 2, "claimed_at": "2026-12-30T09:00:00"}}),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                d = json.loads(json.dumps(good))
                edit(d)
                self.put(d)
                with self.assertRaises(st.StoreError):
                    st.load(self.path, self.root)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        with self.assertRaises(st.StoreError):
            st.load(self.path, self.root)

    def test_missing_state_means_nothing_may_be_processed(self):
        for call in (lambda: st.load(self.path, self.root), lambda: st.handled_refs(self.path, self.root),
                     lambda: st.activation_for_snapshot(self.path, self.root),
                     lambda: st.unsafe_to_move(["MOCK-1"], self.path, self.root),
                     lambda: st.claim("MOCK-1", 2, "2026-12-30T10:05:00", self.path, self.root)):
            with self.assertRaises(st.StoreError):
                call()

    def test_urls_and_outside_paths_are_refused(self):
        for bad in ("https://example.test/activation.json", os.path.join(tempfile.gettempdir(), "elsewhere.json")):
            with self.assertRaises(st.StoreError):
                st.create_activation(["A"], ACT, "P", bad, self.root)

    def test_default_location_is_inside_the_project_and_git_ignored(self):
        project = os.path.dirname(HERE)
        self.assertTrue(os.path.realpath(st.DEFAULT_PATH).startswith(os.path.realpath(project)))
        with open(os.path.join(project, ".gitignore"), encoding="utf-8") as fh:
            self.assertIn("state/", [ln.strip() for ln in fh])


class HandledTracking(StoreCase):
    def test_claim_confirm_lifecycle(self):
        self.init()
        st.claim("MOCK-NEW1", 2, "2026-12-30T10:05:00", self.path, self.root)
        self.assertEqual(st.handled_refs(self.path, self.root), ["MOCK-NEW1"])
        self.assertEqual(st.pending_claims(self.path, self.root), ["MOCK-NEW1"])
        st.confirm("MOCK-NEW1", "2026-12-30T10:06:00", self.path, self.root)
        self.assertEqual(st.pending_claims(self.path, self.root), [])
        self.assertEqual(st.handled_refs(self.path, self.root), ["MOCK-NEW1"])
        self.assertEqual(self.files(), ["activation.json"])

    def test_an_order_is_claimed_once_never_retried(self):
        self.init()
        st.claim("MOCK-NEW1", 2, "2026-12-30T10:05:00", self.path, self.root)
        before = self.raw()
        for step in (2, 4, 5):
            with self.assertRaises(st.StoreError):
                st.claim("MOCK-NEW1", step, "2026-12-30T10:07:00", self.path, self.root)
        self.assertEqual(self.raw(), before)

    def test_baseline_orders_can_never_be_claimed(self):
        self.init()
        before = self.raw()
        with self.assertRaises(st.StoreError):
            st.claim("MOCK-OLD1", 2, "2026-12-30T10:05:00", self.path, self.root)
        self.assertEqual(self.raw(), before)
        self.assertEqual(self.files(), ["activation.json"])          # the failed attempt left no lock behind

    def test_claim_and_confirm_validation(self):
        self.init()
        before = self.raw()
        for ref, step, at in (("MOCK-N", 3, "2026-12-30T10:05:00"), ("MOCK-N", "2", "2026-12-30T10:05:00"),
                              ("MOCK-N", 2, "2026-12-30T09:00:00"), ("MOCK-N", 2, "bad"), ("", 2, "2026-12-30T10:05:00"),
                              (" MOCK-N", 2, "2026-12-30T10:05:00"), ("MOCK-N", 2, "2026-12-30T10:05:00+00:00")):
            with self.subTest(ref=ref, step=step, at=at):
                with self.assertRaises(st.StoreError):
                    st.claim(ref, step, at, self.path, self.root)
        with self.assertRaises(st.StoreError):                       # confirm without a claim
            st.confirm("MOCK-N", "2026-12-30T10:06:00", self.path, self.root)
        st.claim("MOCK-N", 4, "2026-12-30T10:05:00", self.path, self.root)
        with self.assertRaises(st.StoreError):                       # confirmation before the claim
            st.confirm("MOCK-N", "2026-12-30T10:04:00", self.path, self.root)
        st.confirm("MOCK-N", "2026-12-30T10:06:00", self.path, self.root)
        with self.assertRaises(st.StoreError):                       # confirm twice
            st.confirm("MOCK-N", "2026-12-30T10:07:00", self.path, self.root)
        self.assertEqual(set(self.raw()["handled"]), {"MOCK-N"})
        self.assertEqual(self.raw()["baseline_refs"], before["baseline_refs"])

    def test_earlier_entries_survive_later_claims(self):
        self.init()
        st.claim("MOCK-A", 2, "2026-12-30T10:05:00", self.path, self.root)
        st.confirm("MOCK-A", "2026-12-30T10:06:00", self.path, self.root)
        st.claim("MOCK-B", 5, "2026-12-30T10:07:00", self.path, self.root)
        h = self.raw()["handled"]
        self.assertEqual((h["MOCK-A"]["state"], h["MOCK-B"]["state"]), ("confirmed", "claimed"))

    def test_existing_lock_refuses_writes_and_is_left_alone(self):
        self.init()
        lock = self.path + ".lock"
        open(lock, "w").close()
        before = self.raw()
        with self.assertRaises(st.StoreError):
            st.claim("MOCK-NEW1", 2, "2026-12-30T10:05:00", self.path, self.root)
        self.assertTrue(os.path.exists(lock))                        # a person must look; we never delete it
        self.assertEqual(self.raw(), before)

    def test_unsafe_to_move_flags_historical_and_handled(self):
        self.init()
        st.claim("MOCK-NEW1", 2, "2026-12-30T10:05:00", self.path, self.root)
        problems = {p["ref"]: p["problem"] for p in
                    st.unsafe_to_move(["MOCK-OLD1", "MOCK-NEW1", "MOCK-FRESH"], self.path, self.root)}
        self.assertEqual(sorted(problems), ["MOCK-NEW1", "MOCK-OLD1"])
        self.assertIn("historical", problems["MOCK-OLD1"])
        self.assertIn("already claimed", problems["MOCK-NEW1"])


class WithThePlanners(StoreCase):
    """End to end: baseline -> plan -> claim -> re-plan. Nothing is ever planned twice."""

    def snap(self):
        orders = [
            {"id": "MOCK-OLD1", "status": "New", "country": "Deutschland", "flag": "Book from DE",
             "source": "WITHOUT REPLACEMENT", "created_at": "2026-12-30T09:00:00"},
            {"id": "MOCK-NEW1", "status": "New", "country": "Deutschland", "flag": "Book from DE",
             "source": "WITHOUT REPLACEMENT", "created_at": "2026-12-30T10:05:00"},
        ]
        return {"page_state": "queue", "new_count": 2, "orders": orders, "captured_at": CAPTURED,
                "activation": st.activation_for_snapshot(self.path, self.root)}

    def test_new_order_planned_then_never_again_after_the_claim(self):
        self.init()
        r = s2.plan(self.snap(), "flag_only_and_source", now=NOW)
        self.assertEqual([m["id"] for m in r["to_move"]], ["MOCK-NEW1"])     # OLD1 is in the baseline
        self.assertTrue(r["live_ready"])
        st.claim("MOCK-NEW1", 2, "2026-12-30T10:06:00", self.path, self.root)
        r = s2.plan(self.snap(), "flag_only_and_source", now=NOW)
        self.assertEqual(r["to_move"], [])
        self.assertEqual(sorted(x["id"] for x in r["excluded"]), ["MOCK-NEW1", "MOCK-OLD1"])

    def test_an_unconfirmed_claim_after_a_crash_is_still_excluded_and_listed_for_a_person(self):
        self.init()
        st.claim("MOCK-NEW1", 2, "2026-12-30T10:06:00", self.path, self.root)    # then the run "crashes"
        self.assertEqual(s2.plan(self.snap(), "flag_only_and_source", now=NOW)["to_move"], [])
        self.assertEqual(st.pending_claims(self.path, self.root), ["MOCK-NEW1"])
        st.confirm("MOCK-NEW1", "2026-12-30T10:20:00", self.path, self.root)
        self.assertEqual(st.pending_claims(self.path, self.root), [])
        self.assertEqual(s2.plan(self.snap(), "flag_only_and_source", now=NOW)["to_move"], [])

    def test_steps_4_and_5_use_the_same_record(self):
        self.init()
        act = st.activation_for_snapshot(self.path, self.root)
        snap4 = {"page_state": "queue", "new_count": 2, "captured_at": CAPTURED, "activation": act, "orders": [
            {"ref": "MOCK-OLD1", "source": "FAIRE", "status": "New", "created_at": "2026-12-30T09:00:00"},
            {"ref": "MOCK-NEW1", "source": "FAIRE", "status": "New", "created_at": "2026-12-30T10:05:00"}]}
        exp = [{"source": "FAIRE", "ref": "MOCK-NEW1"}]
        self.assertEqual([m["ref"] for m in s4.plan(snap4, "expected_list_only", exp, now=NOW)["to_move"]], ["MOCK-NEW1"])
        snap5 = {"page_state": "queue", "queue_count": 2, "captured_at": CAPTURED, "activation": act,
                 "uploaded_refs": ["MOCK-OLD1", "MOCK-NEW1"], "orders": [
                     {"ref": "MOCK-OLD1", "source": "AVASAM", "status": "In Progress", "created_at": "2026-12-30T09:00:00"},
                     {"ref": "MOCK-NEW1", "source": "AVASAM", "status": "In Progress", "created_at": "2026-12-30T10:05:00"}]}
        self.assertEqual([m["ref"] for m in s5.plan(snap5, now=NOW)["to_move"]], ["MOCK-NEW1"])
        st.claim("MOCK-NEW1", 5, "2026-12-30T10:06:00", self.path, self.root)
        snap4["activation"] = snap5["activation"] = st.activation_for_snapshot(self.path, self.root)
        self.assertEqual(s4.plan(snap4, "expected_list_only", exp, now=NOW)["to_move"], [])
        self.assertEqual(s5.plan(snap5, now=NOW)["to_move"], [])


class ModuleIsLocalOnly(unittest.TestCase):
    def test_no_network_browser_or_credential_code(self):
        with open(os.path.join(HERE, "..", "workflows", "activation_store.py"), encoding="utf-8") as fh:
            src = fh.read()
        for banned in ("import requests", "urllib", "socket", "subprocess", "selenium", "playwright",
                       "password", "http", "webbrowser", "smtplib"):
            self.assertNotIn(banned, src)

    def test_cli_is_read_only_and_refuses_bad_input(self):
        self.assertEqual(st.main(["x"]), 2)
        self.assertEqual(st.main(["x", "init"]), 2)
        self.assertEqual(st.main(["x", "status", "https://example.test/a.json"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
