"""Tests for the activation baseline capture (internal OM ids), the store's internal-id mode and the
high-water mark. Mock data only (fake 7-digit ids); no OM, no network; temp folders only."""
import copy
import json
import math
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import activation_store as st  # noqa: E402
import baseline_capture as cap  # noqa: E402
import step01_check as s1  # noqa: E402
import step02_plan as s2  # noqa: E402
import step04_plan as s4  # noqa: E402
import step05_plan as s5  # noqa: E402

ACT = "2026-12-30T09:55:00"
NOW = datetime(2026, 12, 30, 10, 20, 0)
CAPTURED = "2026-12-30T10:19:30"


def queue(ids):
    n = len(ids)
    if n == 0:
        return {"badge": 0, "pages": []}
    total = math.ceil(n / 50)
    pages = []
    for k in range(total):
        chunk = ids[k * 50:(k + 1) * 50]
        pages.append({"page": k + 1, "pages_total": total, "showing": len(chunk),
                      "hrefs": ["/order/%s" % i for i in chunk]})
    return {"badge": n, "pages": pages}


def base_ids():
    r = lambda a, n: [str(a + i) for i in range(n)]  # noqa: E731
    return {"New": r(9100500, 57), "Queue": r(9100400, 34), "In Progress": r(9100100, 122),
            "Packing": r(9200000, 446), "Hold": r(9100001, 1), "Don't send": []}


def mkpass(qids, start="2026-12-30T09:40:00", end="2026-12-30T09:45:00"):
    return {"captured_from": start, "captured_to": end,
            "queues": {q: queue(qids[q]) for q in cap.REQUIRED_QUEUES}}


def two_passes(q1=None, q2=None):
    q1 = q1 or base_ids()
    q2 = q2 or copy.deepcopy(q1)
    return mkpass(q1), mkpass(q2, "2026-12-30T09:46:00", "2026-12-30T09:51:00")


class Capture(unittest.TestCase):
    def test_good_capture_builds_the_baseline(self):
        r = cap.build_baseline_from_passes(*two_passes(), ACT)
        self.assertEqual(len(r["baseline_refs"]), 660)
        self.assertEqual(r["max_id"], 9200445)
        self.assertEqual(r["queues"], {"New": 57, "Queue": 34, "In Progress": 122, "Packing": 446, "Hold": 1, "Don't send": 0})
        self.assertEqual((r["arrived_between_passes"], r["left_between_passes"], r["moved_during_capture"]), (0, 0, []))

    def test_arrivals_and_departures_between_passes_are_expected_and_unioned(self):
        q2 = base_ids()
        q2["New"] = q2["New"] + ["9300001"]              # a new order arrived (id above everything seen)
        q2["Packing"] = q2["Packing"][:-1]               # one order left Packing (dispatched)
        r = cap.build_baseline_from_passes(*two_passes(q2=q2), ACT)
        self.assertEqual((r["arrived_between_passes"], r["left_between_passes"]), (1, 1))
        self.assertIn("9300001", r["baseline_refs"])
        self.assertIn("9200445", r["baseline_refs"])      # the one that left is still baseline: seen in pass 1
        self.assertEqual(r["max_id"], 9300001)

    def test_order_moved_between_queues_during_a_pass_is_noted(self):
        q1 = base_ids()
        moved = q1["In Progress"][0]
        q1["Packing"] = q1["Packing"][:445] + [moved]     # seen in two queues in the same pass
        r = cap.build_baseline_from_passes(*two_passes(q1=q1), ACT)
        self.assertEqual(r["moved_during_capture"], [moved])

    def test_an_older_order_first_seen_in_pass_two_means_pass_one_was_incomplete(self):
        q2 = base_ids()
        q2["Hold"] = q2["Hold"] + ["9100050"]            # older than pass 1's newest, but missing from pass 1
        with self.assertRaises(cap.CaptureError) as ctx:
            cap.build_baseline_from_passes(*two_passes(q2=q2), ACT)
        self.assertIn("incomplete", str(ctx.exception))

    def test_every_malformed_pass_is_refused(self):
        def edit(f):
            def go(p):
                f(p)
                return p
            return go
        pages = lambda p, q="New": p["queues"][q]["pages"]  # noqa: E731
        bad = {
            "missing queue": edit(lambda p: p["queues"].pop("Hold")),
            "unknown queue": edit(lambda p: p["queues"].update({"Dispatched": p["queues"].pop("Hold")})),
            "badge not a number": edit(lambda p: p["queues"]["New"].update(badge="57")),
            "badge is a bool": edit(lambda p: p["queues"]["New"].update(badge=True)),
            "badge negative": edit(lambda p: p["queues"]["New"].update(badge=-1)),
            "page missing": edit(lambda p: pages(p).pop()),
            "page repeated": edit(lambda p: pages(p).append(copy.deepcopy(pages(p)[0]))),
            "wrong pages_total": edit(lambda p: pages(p)[0].update(pages_total=3)),
            "full page short by one": edit(lambda p: pages(p)[0]["hrefs"].pop()),
            "last page too long": edit(lambda p: pages(p)[1]["hrefs"].append("/order/9999999")),
            "count mismatch": edit(lambda p: p["queues"]["Hold"].update(badge=2)),
            "showing disagrees": edit(lambda p: pages(p)[0].update(showing=49)),
            "id repeats in a queue": edit(lambda p: pages(p)[0]["hrefs"].__setitem__(1, pages(p)[0]["hrefs"][0])),
            "zero badge with links": edit(lambda p: p["queues"]["Don't send"].update(
                pages=[{"page": 1, "pages_total": 1, "hrefs": ["/order/9100001"]}])),
            "pages not a list": edit(lambda p: p["queues"]["New"].update(pages="none")),
            "pass too long": edit(lambda p: p.update(captured_to="2026-12-30T09:55:01")),
            "ends before it starts": edit(lambda p: p.update(captured_to="2026-12-30T09:39:00")),
            "time has a timezone": edit(lambda p: p.update(captured_from="2026-12-30T09:40:00+00:00")),
            "time missing": edit(lambda p: p.pop("captured_from")),
            "queues missing": edit(lambda p: p.pop("queues")),
        }
        for name, mut in bad.items():
            with self.subTest(defect=name):
                with self.assertRaises(cap.CaptureError):
                    cap.assemble_pass(mut(copy.deepcopy(mkpass(base_ids()))))

    def test_only_internal_order_paths_are_accepted(self):
        self.assertEqual(cap.parse_href("/order/9100077"), "9100077")
        for bad in ("https://order.example.test/order/9100077", "/order/123456", "/order/12345678", "/orders/9100077",
                    "/order/9100077/edit", "/order/12a6677", "order/9100077", "/order/9100077?x=1", "", None, 9100077):
            with self.subTest(href=bad):
                with self.assertRaises(cap.CaptureError):
                    cap.parse_href(bad)

    def test_pass_timing_rules(self):
        p1, p2 = two_passes()
        for name, a, b, act in (
                ("second starts before first ends", p1, dict(p2, captured_from="2026-12-30T09:44:00"), ACT),
                ("second ends after activation", p1, p2, "2026-12-30T09:50:00"),
                ("first started too long before activation", p1, p2, "2026-12-30T10:05:00"),
                ("activation unreadable", p1, p2, "soon")):
            with self.subTest(case=name):
                with self.assertRaises(cap.CaptureError):
                    cap.build_baseline_from_passes(a, b, act)

    def test_two_empty_passes_are_refused(self):
        empty = {q: [] for q in cap.REQUIRED_QUEUES}
        with self.assertRaises(cap.CaptureError):
            cap.build_baseline_from_passes(*two_passes(empty, empty), ACT)

    def test_queue_names_match_the_store(self):
        self.assertEqual(cap.REQUIRED_QUEUES, st.REQUIRED_QUEUES)


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.path = os.path.join(self.root, "state", "activation.json")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def activate(self):
        result = cap.build_baseline_from_passes(*two_passes(), ACT)
        return st.create_from_capture(result, ACT, "Test Person", self.path, self.root)

    def raw(self):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def put(self, d):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(d, fh)


class StoreInternalIds(StoreCase):
    def test_created_from_a_capture(self):
        d = self.activate()
        self.assertEqual((d["ref_kind"], d["max_id"], len(d["baseline_refs"])), ("internal_id", 9200445, 660))
        self.assertEqual(st.activation_for_snapshot(self.path, self.root)["max_id"], 9200445)

    def test_only_ids_above_the_high_water_mark_can_be_claimed(self):
        self.activate()
        for ref in ("9200445", "9200000", "9150000", "9100077", "123", "ABC", "92004460", "9300001 "):
            with self.subTest(ref=ref):
                with self.assertRaises(st.StoreError):
                    st.claim(ref, 2, "2026-12-30T10:00:00", self.path, self.root)
        st.claim("9300001", 2, "2026-12-30T10:00:00", self.path, self.root)
        self.assertEqual(st.handled_refs(self.path, self.root), ["9300001"])
        with self.assertRaises(st.StoreError):                       # still only once
            st.claim("9300001", 4, "2026-12-30T10:01:00", self.path, self.root)

    def test_unsafe_to_move_flags_ids_at_or_below_the_mark_even_when_not_in_the_baseline(self):
        self.activate()
        problems = {p["ref"]: p["problem"] for p in
                    st.unsafe_to_move(["9150000", "9200445", "9300002"], self.path, self.root)}
        self.assertEqual(sorted(problems), ["9150000", "9200445"])
        self.assertIn("high-water", problems["9150000"])

    def test_tampering_with_the_mark_or_kind_is_refused(self):
        self.activate()
        good = self.raw()
        edits = {
            "mark lowered": lambda d: d.update(max_id=9100000),
            "mark raised": lambda d: d.update(max_id=9999999),                     # digest covers it
            "mark removed": lambda d: d.update(max_id=None),
            "kind changed": lambda d: d.update(ref_kind="opaque"),
            "kind unknown": lambda d: d.update(ref_kind="whatever"),
            "mark is a bool": lambda d: d.update(max_id=True),
            "handled id below the mark": lambda d: d["handled"].update(
                {"9150000": {"state": "claimed", "step": 2, "claimed_at": "2026-12-30T10:00:00"}}),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                d = json.loads(json.dumps(good))
                edit(d)
                self.put(d)
                with self.assertRaises(st.StoreError):
                    st.load(self.path, self.root)

    def test_internal_id_mode_rejects_a_bad_baseline_before_writing(self):
        for refs, mx in ((["9100001", "ABC"], 9100001), (["9100001"], None), (["9100001", "9100009"], 9100001),
                         (["123"], 123)):
            with self.subTest(refs=refs, mx=mx):
                with self.assertRaises(st.StoreError):
                    st.create_activation(refs, ACT, "P", self.path, self.root, max_id=mx, ref_kind="internal_id")
        self.assertFalse(os.path.exists(self.path))
        with self.assertRaises(st.StoreError):
            st.create_from_capture({"baseline_refs": ["9100001"]}, ACT, "P", self.path, self.root)
        with self.assertRaises(st.StoreError):
            st.create_from_capture("not a result", ACT, "P", self.path, self.root)


def act(**kw):
    a = {"activated_at": ACT, "baseline_refs": ["9100001"], "max_id": 9200445}
    a.update(kw)
    return a


class HighWaterMarkInPlanners(unittest.TestCase):
    def snap2(self, activation):
        mk = lambda i, c: {"id": i, "status": "New", "country": "Deutschland", "flag": "Book from DE",  # noqa: E731
                           "source": "WITHOUT REPLACEMENT", "created_at": c}
        orders = [mk("9150000", "2026-12-30T10:05:00"),     # not in baseline, id below the mark, "late" time
                  mk("9300001", "2026-12-30T10:05:00"),     # above the mark, created after activation
                  mk("9300002", "2026-12-30T09:00:00"),     # above the mark but created before activation
                  mk("MOCK-TEXT", "2026-12-30T10:05:00")]   # not numeric: the mark does not apply
        return {"page_state": "queue", "new_count": 4, "orders": orders, "captured_at": CAPTURED, "activation": activation}

    def test_step2(self):
        r = s2.plan(self.snap2(act()), "flag_only_and_source", now=NOW)
        self.assertEqual(sorted(m["id"] for m in r["to_move"]), ["9300001", "MOCK-TEXT"])
        self.assertEqual([m["id"] for m in r["ambiguous"]], ["9300002"])
        self.assertEqual([(x["id"], x["reason"]) for x in r["excluded"]],
                         [("9150000", "historical: id at or below the highest id at activation")])

    def test_steps_4_5_and_1_use_the_same_rule(self):
        o4 = [{"ref": "9150000", "source": "FAIRE", "status": "New", "created_at": "2026-12-30T10:05:00"},
              {"ref": "9300001", "source": "FAIRE", "status": "New", "created_at": "2026-12-30T10:05:00"}]
        r4 = s4.plan({"page_state": "queue", "new_count": 2, "orders": o4, "captured_at": CAPTURED, "activation": act()},
                     "expected_list_only", [{"source": "FAIRE", "ref": "9150000"}, {"source": "FAIRE", "ref": "9300001"}], now=NOW)
        self.assertEqual([m["ref"] for m in r4["to_move"]], ["9300001"])
        o5 = [dict(o, source="AVASAM", status="In Progress") for o in o4]
        r5 = s5.plan({"page_state": "queue", "queue_count": 2, "orders": o5, "captured_at": CAPTURED, "activation": act(),
                      "uploaded_refs": ["9150000", "9300001"]}, now=NOW)
        self.assertEqual([m["ref"] for m in r5["to_move"]], ["9300001"])
        snap1 = {"page_state": "queue", "new_count": 2, "in_progress": [], "activation": act(),
                 "new": [{"id": "9150000", "country": "Germany", "source": "X", "created_at": "2026-12-30T10:05:00"},
                         {"id": "9300001", "country": "Germany", "source": "X", "created_at": "2026-12-30T10:05:00"}]}
        self.assertEqual({o["id"]: o["arrival"] for o in s1.check([snap1])["orders"]},
                         {"9150000": "historical", "9300001": "new"})

    def test_an_invalid_mark_stops_every_planner(self):
        for bad in (True, "9200445", -1, 1.5, [9200445]):
            with self.subTest(max_id=bad):
                self.assertEqual(s2.plan(self.snap2(act(max_id=bad)), "flag_only_and_source", now=NOW)["status"], "STOP")
                self.assertEqual(s4.plan({"page_state": "queue", "new_count": 0, "orders": [], "activation": act(max_id=bad)},
                                         "expected_list_only", []) ["status"], "STOP")
                self.assertEqual(s5.plan({"page_state": "queue", "queue_count": 0, "orders": [], "uploaded_refs": ["1"],
                                          "activation": act(max_id=bad)})["status"], "STOP")
                self.assertEqual(s1.check([{"page_state": "queue", "new_count": 0, "new": [], "in_progress": [],
                                            "activation": act(max_id=bad)}])["status"], "STOP")

    def test_without_a_mark_the_baseline_and_created_at_rules_still_apply(self):
        a = act()
        a.pop("max_id")
        r = s2.plan(self.snap2(a), "flag_only_and_source", now=NOW)
        self.assertEqual(sorted(m["id"] for m in r["to_move"]), ["9150000", "9300001", "MOCK-TEXT"])


class EndToEnd(StoreCase):
    def test_capture_activate_plan_claim_replan(self):
        self.activate()
        orders = [
            {"id": "9100500", "status": "New", "country": "Deutschland", "flag": "Book from DE",   # existed at activation
             "source": "WITHOUT REPLACEMENT", "created_at": "2026-12-30T08:00:00"},
            {"id": "9300001", "status": "New", "country": "Deutschland", "flag": "Book from DE",   # arrived after
             "source": "WITHOUT REPLACEMENT", "created_at": "2026-12-30T10:05:00"},
            {"id": "9300002", "status": "New", "country": "Deutschland", "flag": "Book from DE",   # unseen, but created before
             "source": "WITHOUT REPLACEMENT", "created_at": "2026-12-30T09:30:00"},
        ]

        def snap():
            return {"page_state": "queue", "new_count": 3, "orders": orders, "captured_at": CAPTURED,
                    "activation": st.activation_for_snapshot(self.path, self.root)}

        r = s2.plan(snap(), "flag_only_and_source", now=NOW)
        self.assertEqual([m["id"] for m in r["to_move"]], ["9300001"])
        self.assertEqual([m["id"] for m in r["ambiguous"]], ["9300002"])          # a person decides; never moved
        self.assertTrue(r["live_ready"])
        self.assertEqual(st.unsafe_to_move(["9300001"], self.path, self.root), [])
        st.claim("9300001", 2, "2026-12-30T10:06:00", self.path, self.root)
        r = s2.plan(snap(), "flag_only_and_source", now=NOW)
        self.assertEqual(r["to_move"], [])
        self.assertEqual(st.pending_claims(self.path, self.root), ["9300001"])    # unconfirmed: a person checks it
        self.assertEqual(r["moves_executed"], 0)


class ModuleAndCli(unittest.TestCase):
    def test_capture_module_is_local_only(self):
        with open(os.path.join(HERE, "..", "workflows", "baseline_capture.py"), encoding="utf-8") as fh:
            src = fh.read()
        for banned in ("import requests", "urllib", "socket", "subprocess", "selenium", "playwright", "password",
                       "webbrowser", "smtplib", "os.remove", "'w'", '"w"', "'a'", '"a"', "open(path, \"w"):
            self.assertNotIn(banned, src)

    def test_cli_check_is_read_only_and_refuses_bad_input(self):
        tmp = tempfile.mkdtemp()
        try:
            p1, p2 = two_passes()
            f1, f2 = os.path.join(tmp, "p1.json"), os.path.join(tmp, "p2.json")
            for path, data in ((f1, p1), (f2, p2)):
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(data, fh)
            before = sorted(os.listdir(tmp))
            self.assertEqual(cap.main(["x", "check", f1, f2]), 0)
            self.assertEqual(sorted(os.listdir(tmp)), before)                      # nothing written
            p2["queues"]["New"]["pages"].pop()
            with open(f2, "w", encoding="utf-8") as fh:
                json.dump(p2, fh)
            self.assertEqual(cap.main(["x", "check", f1, f2]), 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(cap.main(["x"]), 2)
        self.assertEqual(cap.main(["x", "check", "https://example.test/a.json", "b.json"]), 2)
        self.assertEqual(cap.main(["x", "check", "missing1.json", "missing2.json"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
