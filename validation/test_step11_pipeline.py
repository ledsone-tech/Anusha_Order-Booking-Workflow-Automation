"""Step 11 end-to-end DRY RUNS: MOCK Teams/Discord messages and MOCK OM list pages (real page structure) through intake, snapshots, workflow
plans and the person's checklist. Covers MSG/Post, Packlist (Hold -> Warehouse -> OK) and Germany not sending (stock -> Book from UK), plus
duplicates, uncertain messages, missing references, stale/filtered/incomplete lists and failures. Nothing is contacted, executed or sent."""
import copy
import datetime
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import om_reader as rd  # noqa: E402
import phase2_reader as pr  # noqa: E402
import step11_intake as si  # noqa: E402
import step11_mock as mk  # noqa: E402
import step11_pipeline as pl  # noqa: E402
import step11_plan as s11  # noqa: E402
import step11_workflows as wf  # noqa: E402

UTC = datetime.timezone.utc
NOW = datetime.datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
REF = "111-0000009-0000009"


def feeds(teams=(), discord=()):
    return [si.MockFeed("Teams", list(teams)), si.MockFeed("Discord", list(discord))]


def m(i, text, channel="msg"):
    return mk.msg(i, text, channel)


def page(rows, queue="In Progress", age=2, **kw):
    return {"queue": queue, "html": mk.mock_page(rows, queue, **kw), "captured_at": (NOW - datetime.timedelta(minutes=age)).isoformat()}


def row(number=REF, oid="9100001", **kw):
    return dict({"id": oid, "number": number, "country": "Germany", "flags": ["Book from DE"]}, **kw)


def run(teams=(), discord=(), pages=None, extras=None, queue=None, **kw):
    q = queue or si.ReviewQueue()
    rep = pl.run_pipeline(feeds(teams, discord), q, mk.GROUP_MAP, pages if pages is not None else [page([row()])], NOW, extras=extras, **kw)
    return rep, q


def step(plan, n):
    return next(s for s in plan["steps"] if s["n"] == n)


class Demo(unittest.TestCase):
    """The complete mock scenario: ten messages on both platforms, a mock OM with three lists."""

    @classmethod
    def setUpClass(cls):
        cls.rep, cls.q = pl.demo(NOW)

    def plans(self, workflow=None, kind=None):
        return [p for p in self.rep["plans"] if (workflow is None or p["workflow"] == workflow) and (kind is None or p["kind"] == kind)]

    def test_ten_messages_become_seven_plans_and_two_person_items(self):
        self.assertEqual(self.rep["status"], "OK")
        self.assertEqual((self.rep["intake"]["new"], self.rep["intake"]["merged"]), (9, 1))
        self.assertEqual(len(self.rep["plans"]), 7)
        self.assertEqual((len(self.rep["needs_person"]), self.rep["intake"]["uncertain"]), (2, 2))
        self.assertEqual(self.rep["by_workflow"], {"germany": 2, "msg_post": 3, "packlist": 2})

    def test_nothing_is_executed_sent_or_changed_anywhere(self):
        self.assertEqual((self.rep["executed"], self.rep["messages_sent"], self.rep["orders_changed"], self.rep["dry_run"]), (0, 0, 0, True))
        self.assertTrue(all(p["can_execute"] is False and p["executed"] == 0 for p in self.rep["plans"]))
        self.assertTrue(all(e["executed"] is False and e["automated"] is False for e in self.q.entries.values()))

    def test_the_cancel_from_teams_and_discord_is_one_irreversible_plan(self):
        (p,) = self.plans("msg_post", "cancel")
        self.assertEqual(sorted(p["message_ids"]), ["Discord:MOCK-M6", "Teams:MOCK-M1"])
        self.assertTrue(p["irreversible"])
        self.assertEqual((step(p, 3)["state"], p["located"]["queue"]), ("CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN", "In Progress"))

    def test_the_address_change_warns_that_a_label_exists(self):
        (p,) = self.plans("msg_post", "address_change")
        self.assertTrue(any("label exists" in n for n in p["notes"]))

    def test_the_alternative_is_blocked_by_a_missing_rule(self):
        (p,) = self.plans("msg_post", "alternative")
        self.assertEqual((step(p, 3)["state"], p["blocked_by"]), ("MISSING_RULE", ["U38"]))

    def test_packlist_with_one_named_warehouse_is_checked_and_the_order_is_in_hold(self):
        p = [x for x in self.plans("packlist") if x["order_ref"] == mk.PACK][0]
        self.assertEqual(step(p, 4)["state"], "DRY_RUN_OK")
        self.assertIn("Duisburg warehouse", step(p, 4)["detail"])
        self.assertTrue(any("already in Hold" in n for n in p["notes"]))
        self.assertEqual([step(p, 3)["state"], step(p, 5)["state"], step(p, 6)["state"]], ["KNOWN_CONTROL_NOT_CONFIGURED", "CONTROL_DOCUMENTED_NOT_IDENTIFIED", "MISSING_RULE"])

    def test_packlist_with_two_named_warehouses_asks_a_person_and_the_merged_order_is_flagged(self):
        p = [x for x in self.plans("packlist") if x["order_ref"] == mk.PACK2][0]
        self.assertEqual(step(p, 4)["state"], "NEEDS_INPUT")
        self.assertIn("F2&F3, UK Unit3", step(p, 4)["detail"])
        self.assertTrue(any("merged order" in n for n in p["notes"]))

    def test_germany_candidate_and_germany_no_candidate(self):
        a = [x for x in self.plans("germany") if x["order_ref"] == mk.GERMANY][0]
        b = [x for x in self.plans("germany") if x["order_ref"] == mk.GERMANY2][0]
        self.assertIn("CANDIDATE_BOOK_FROM_UK", step(a, 4)["detail"])
        self.assertEqual((step(a, 5)["state"], step(a, 5)["blockers"]), ("CONTROL_DOCUMENTED_NOT_IDENTIFIED", ["U33"]))
        self.assertIn("PERSON", step(b, 4)["detail"])                        # UK stock absent
        self.assertEqual(step(b, 5)["state"], "NOT_APPLICABLE")
        self.assertTrue(any("evidence only" in n for n in b["notes"]))      # the info flag

    def test_uncertain_messages_stay_with_a_person(self):
        reasons = {n["reason"] for n in self.rep["needs_person"]}
        self.assertEqual(reasons, {"the entry is UNCERTAIN: a person classifies it first"})

    def test_the_blocked_summary_names_every_rule_once_with_its_question(self):
        self.assertEqual(self.rep["blocked_by"], {"U33": 1, "U36": 1, "U37": 1, "U38": 1, "U39": 2, "U40": 2, "U56": 2})
        text = pl.render_text(self.rep)
        for rule in ("U33", "U36", "U37", "U38", "U39", "U40", "U56"):
            self.assertIn("%s:" % rule, text)

    def test_the_checklist_is_plain_text_without_any_message_text(self):
        text = pl.render_text(self.rep)
        self.assertIn("nothing was executed, sent or changed", text)
        blob = text + json.dumps(self.rep, default=str) + json.dumps(self.q.entries)
        for leak in ("Customer asks", "new address needed", "Germany not sending order", "thanks everyone", "asap", "instead please", "also change the address"):
            self.assertNotIn(leak, blob)


class Reader(unittest.TestCase):
    def snap(self, rows, queue="In Progress", **kw):
        return pr.parse_orders(mk.mock_page(rows, queue, **kw), queue)

    def test_order_states_come_through_from_the_real_parser(self):
        s = self.snap([row("A-1", "9100001", labelled=True), row("A-2", "9100002", shipped=True), row("A-3", "9100003", merged=True), row("A-4", "9100004")])
        self.assertEqual([(o["labelled"], o["shipped"], o["merged"]) for o in s["orders"]],
                         [(True, None, None), (None, True, None), (None, None, True), (None, None, None)])

    def test_complete_incomplete_and_filtered_are_reported(self):
        self.assertTrue(self.snap([row()])["complete"])
        s = self.snap([row()], total=120)
        self.assertEqual((s["complete"], s["queue_count"], s["count"]), (False, 120, 1))
        f = self.snap([row()], chip="F2&F3")
        self.assertTrue(f["filtered"])
        self.assertFalse(self.snap([row()])["filtered"])


class Snapshots(unittest.TestCase):
    def snap(self, **kw):
        return dict(pr.parse_orders(mk.mock_page([row()], "In Progress", **kw.pop("page", {})), "In Progress"), **kw)

    def test_fresh_unfiltered_snapshots_are_used(self):
        u, r = wf.usable_snapshots([self.snap(captured_at=(NOW - datetime.timedelta(minutes=5)).isoformat())], NOW)
        self.assertEqual((len(u), r), (1, []))

    def test_stale_filtered_and_undated_snapshots_are_refused(self):
        old = self.snap(captured_at=(NOW - datetime.timedelta(minutes=45)).isoformat())
        filt = self.snap(page={"chip": "F2&F3"}, captured_at=NOW.isoformat())
        undated = self.snap()
        bad = ["x", None, {"queue": "New"}, {"queue": "New", "orders": "no"}]
        u, r = wf.usable_snapshots([old, filt, undated] + bad, NOW)
        self.assertEqual(u, [])
        reasons = " | ".join(x["reason"] for x in r)
        for word in ("older than 30 minutes", "filter chip", "no capture time", "not a list snapshot"):
            self.assertIn(word, reasons)
        self.assertEqual(len(r), 7)

    def test_without_a_clock_only_structure_and_filters_are_checked(self):
        self.assertEqual(len(wf.usable_snapshots([self.snap()])[0]), 1)

    def test_not_found_in_an_incomplete_list_is_inconclusive_not_absent(self):
        s = self.snap(page={"total": 90}, captured_at=NOW.isoformat())
        r = wf.locate_order("NOT-HERE", [s])
        self.assertEqual((r["found"], r.get("incomplete")), (False, True))
        self.assertIn("not proof", r["reason"])
        self.assertTrue(wf.locate_order(REF, [s])["found"])                    # a hit in an incomplete list is still a hit

    def test_located_orders_carry_their_states(self):
        s = pr.parse_orders(mk.mock_page([row(labelled=True, merged=True)]), "In Progress")
        r = wf.locate_order(REF, [s])
        self.assertEqual((r["labelled"], r["merged"], r["shipped"]), (True, True, None))


class Warnings(unittest.TestCase):
    def plan(self, kind, **order):
        s = pr.parse_orders(mk.mock_page([row(**order)]), "In Progress")
        return wf.plan_request({"kind": kind, "order_ref": REF}, [s])

    def test_a_label_or_a_shipment_warns_on_cancel_address_and_warehouse_only(self):
        for kind, rule in (("cancel", "U36"), ("address_change", "U37"), ("warehouse_change", "U39")):
            with self.subTest(kind=kind):
                self.assertTrue(any(rule in n for n in self.plan(kind, labelled=True)["notes"]))
                self.assertTrue(any("shipment" in n for n in self.plan(kind, shipped=True)["notes"]))
        self.assertEqual(self.plan("alternative", labelled=True)["notes"], [])
        self.assertEqual(self.plan("no_german_stock", labelled=True)["notes"], [])

    def test_a_merged_order_is_flagged(self):
        self.assertTrue(any("merged order" in n for n in self.plan("cancel", merged=True)["notes"]))

    def test_no_states_no_warnings(self):
        self.assertEqual(self.plan("cancel")["notes"], [])


class Warehouses(unittest.TestCase):
    def test_only_exact_om_spellings_are_extracted(self):
        ex = si.extract_warehouses
        self.assertEqual(ex("to F2&F3 please"), ["F2&F3"])
        self.assertEqual(ex("from UK Unit3 to F2&F3"), ["F2&F3", "UK Unit3"])
        self.assertEqual(ex("Trossingen kronen str and US1."), ["Trossingen kronen str", "US1"])
        for no in ("f2&f3", "F2 & F3", "UK Unit30", "UK Unit 3", "xUS1", "US10", "Duisburg", "No Warehouse", "UK Unit1"):
            self.assertEqual(ex(no), [], no)

    def test_the_names_are_the_oms_and_the_queue_keeps_only_names_never_text(self):
        self.assertEqual(si.s11.OM_WAREHOUSES, wf.WAREHOUSE_TARGETS)
        self.assertEqual(set(si.s11.OM_WAREHOUSES) | {"No Warehouse"}, set(wf.OM_EVIDENCE["warehouse_options"]))
        rep, q = run(discord=[m(1, "change the warehouse for order %s to F2&F3, customer lives at 5 Test Road" % REF, "packlist")])
        self.assertEqual(list(q.entries.values())[0]["warehouses"], ["F2&F3"])
        self.assertNotIn("Test Road", json.dumps(q.entries) + json.dumps(rep, default=str))

    def test_warehouses_from_two_platforms_are_merged_into_one_entry(self):
        rep, q = run([m(1, "change the warehouse for %s to F2&F3" % REF, "packlist")], [m(2, "change the warehouse for %s to F2&F3" % REF, "post")])
        (e,) = q.entries.values()
        self.assertEqual((e["warehouses"], len(e["sources"])), (["F2&F3"], 2))

    def test_a_named_warehouse_is_a_suggestion_a_person_can_override(self):
        msgs = [m(1, "change the warehouse for %s to F2&F3" % REF, "packlist")]
        r1, _ = run(msgs)
        self.assertIn("named once in the message", step(r1["plans"][0], 4)["detail"])
        r2, _ = run(msgs, extras={REF: {"requested_warehouse": "US1"}})
        self.assertIn("US1", step(r2["plans"][0], 4)["detail"])
        self.assertIn("typed by a person", step(r2["plans"][0], 4)["detail"])

    def test_a_named_warehouse_the_order_already_has_is_flagged(self):
        r, _ = run([m(1, "change the warehouse for %s to F2&F3" % REF, "packlist")], extras={REF: {"current_warehouse": "F2&F3"}})
        self.assertEqual(step(r["plans"][0], 4)["state"], "ALREADY_THERE")

    def test_no_named_warehouse_asks_a_person(self):
        r, _ = run([m(1, "please change the warehouse for %s" % REF, "packlist")])
        self.assertEqual(step(r["plans"][0], 4)["state"], "NEEDS_INPUT")

    def test_a_typed_warehouse_that_is_not_an_om_name_is_refused(self):
        r, _ = run([m(1, "change the warehouse for %s" % REF, "packlist")], extras={REF: {"requested_warehouse": "Duisburg"}})
        self.assertEqual(step(r["plans"][0], 4)["state"], "REFUSED")


class Extras(unittest.TestCase):
    def test_only_the_three_person_values_can_be_added_nothing_else(self):
        r, _ = run([m(1, "cancel order %s" % REF)], extras={REF: {"kind": "no_german_stock", "can_execute": True, "executed": 5, "order_ref": "EVIL-1",
                                                                 "steps": [], "stock": {"de_stock_known": True}}})
        p = r["plans"][0]
        self.assertEqual((p["kind"], p["order_ref"], p["can_execute"], p["executed"]), ("cancel", REF, False, 0))
        self.assertTrue(p["steps"])

    def test_extras_are_matched_by_order_number_case_insensitively(self):
        ref = "abc-123456"
        r, _ = run([m(1, "Germany not sending order %s, no German stock" % ref.upper(), "germany")], pages=[page([row(ref.upper())])],
                   extras={ref.upper(): {"stock": {"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": True}}})
        self.assertIn("CANDIDATE", step(r["plans"][0], 4)["detail"])


class Duplicates(unittest.TestCase):
    def test_the_same_request_on_both_platforms_is_one_plan_with_both_messages(self):
        r, q = run([m(1, "cancel order %s" % REF)], [m(2, "please cancel %s" % REF, "post")])
        self.assertEqual((len(r["plans"]), len(r["plans"][0]["message_ids"])), (1, 2))

    def test_a_second_run_over_the_same_messages_plans_the_same_and_adds_nothing(self):
        q = si.ReviewQueue()
        msgs = [m(1, "cancel order %s" % REF)]
        a, _ = run(msgs, queue=q)
        b, _ = run(msgs, queue=q)
        self.assertEqual((b["intake"]["new"], b["intake"]["seen"], len(q.entries)), (0, 1, 1))
        self.assertEqual([p["order_ref"] for p in a["plans"]], [p["order_ref"] for p in b["plans"]])

    def test_a_reviewed_request_is_not_planned_again_until_a_new_message_arrives(self):
        q = si.ReviewQueue()
        run([m(1, "cancel order %s" % REF)], queue=q)
        q.mark_reviewed(next(iter(q.entries)))
        self.assertEqual(run([m(1, "cancel order %s" % REF)], queue=q)[0]["plans"], [])
        again, _ = run([m(1, "cancel order %s" % REF), m(5, "cancel %s urgently" % REF, "post")], queue=q)
        (p,) = again["plans"]
        self.assertTrue(any("after this was reviewed" in f for e in q.entries.values() for f in e["flags"]))
        self.assertEqual(len(p["message_ids"]), 2)

    def test_different_requests_about_one_order_stay_separate(self):
        r, _ = run([m(1, "cancel order %s" % REF), m(2, "new address for order %s" % REF, "post")])
        self.assertEqual(sorted(p["kind"] for p in r["plans"]), ["address_change", "cancel"])


class Uncertain(unittest.TestCase):
    def test_missing_weak_and_multiple_references_never_reach_a_plan(self):
        r, _ = run([m(1, "cancel this one please"), m(2, "cancel 1234567", "post"), m(3, "cancel %s and 111-0000008-0000008" % REF)])
        self.assertEqual((r["plans"], len(r["needs_person"])), ([], 3))
        self.assertEqual(r["status"], "OK")

    def test_a_channel_only_kind_is_a_person_item(self):
        r, _ = run([m(1, "look at order %s" % REF, "packlist")])
        self.assertEqual((r["plans"], len(r["needs_person"])), ([], 1))

    def test_two_kinds_in_one_message_is_a_person_item(self):
        r, _ = run([m(1, "cancel and new address for order %s" % REF)])
        self.assertEqual((r["plans"], len(r["needs_person"])), ([], 1))

    def test_an_order_that_is_not_in_any_list_is_reported_with_the_reference_rule(self):
        r, _ = run([m(1, "cancel order 111-0000008-0000008")])
        p = r["plans"][0]
        self.assertEqual((step(p, 2)["state"], p["blocked_by"]), ("NOT_FOUND", ["U36", "U57"]))

    def test_an_order_in_two_queues_is_ambiguous_never_guessed(self):
        r, _ = run([m(1, "cancel order %s" % REF)], pages=[page([row()]), page([row(oid="9100002")], "Hold")])
        loc = r["plans"][0]["located"]
        self.assertEqual((loc["found"], loc.get("ambiguous")), (False, True))


class Failures(unittest.TestCase):
    def test_a_failing_feed_is_reported_and_the_other_platform_is_still_planned(self):
        q = si.ReviewQueue()
        rep = pl.run_pipeline([si.MockFeed("Teams", [], fail=True), si.MockFeed("Discord", [m(1, "cancel order %s" % REF)])], q, mk.GROUP_MAP, [page([row()])], NOW)
        self.assertEqual((rep["status"], len(rep["plans"])), ("PARTIAL", 1))
        self.assertTrue(any("feed failed" in e for e in rep["errors"]))

    def test_a_page_that_cannot_be_read_is_reported_and_orders_are_then_not_found(self):
        r, _ = run([m(1, "cancel order %s" % REF)], pages=[{"queue": "In Progress", "html": "<html>garbage", "captured_at": NOW.isoformat()},
                                                           {"queue": "Hold"}, "junk", None])
        self.assertEqual(r["status"], "PARTIAL")
        self.assertEqual(len(r["errors"]), 4)
        self.assertEqual(len(r["plans"]), 1)

    def test_stale_filtered_and_incomplete_lists_are_reported_as_warnings(self):
        r, _ = run([m(1, "cancel order %s" % REF)], pages=[page([row()], age=45), page([row()], "Hold", chip="F2&F3"), page([row("OTHER-1")], "New", total=80)])
        self.assertEqual(r["status"], "PARTIAL")
        text = " | ".join(r["warnings"])
        for word in ("older than 30 minutes", "filter chip was active", "incomplete"):
            self.assertIn(word, text)
        self.assertEqual(r["plans"][0]["located"].get("incomplete"), True)

    def test_no_lists_at_all_asks_for_them(self):
        r, _ = run([m(1, "cancel order %s" % REF)], pages=[])
        self.assertEqual(step(r["plans"][0], 2)["state"], "NOT_FOUND")

    def test_everything_failing_still_returns_a_report_and_executes_nothing(self):
        q = si.ReviewQueue()
        rep = pl.run_pipeline([si.MockFeed("Teams", [], fail=True), si.MockFeed("Discord", [], fail=True)], q, mk.GROUP_MAP, None, NOW)
        self.assertEqual((rep["status"], rep["plans"], rep["executed"]), ("PARTIAL", [], 0))

    def test_too_many_messages_stop_the_run_cleanly(self):
        many = [m(i, "cancel order 111-%07d-%07d" % (i, i), "msg") for i in range(si.MAX_PER_RUN + 1)]
        r, q = run(many)
        self.assertEqual((r["status"], r["plans"], len(q.entries)), ("STOP", [], 0))

    def test_too_many_plans_stop_the_planning(self):
        q = si.ReviewQueue()
        n = wf.MAX_REQUESTS + 1
        msgs = [m(i, "cancel order 111-%07d-%07d" % (i, i)) for i in range(n)]
        rep, _ = run(msgs, queue=q, pages=[])
        self.assertEqual((rep["status"], rep["plans"]), ("STOP", []))
        self.assertTrue(any("planning stopped" in e for e in rep["errors"]))

    def test_the_inputs_are_not_modified(self):
        pages = [page([row()])]
        before = copy.deepcopy(pages)
        extras = {REF: {"stock": {"de_stock_known": True}}}
        extras_before = copy.deepcopy(extras)
        run([m(1, "cancel order %s" % REF)], pages=pages, extras=extras)
        self.assertEqual((pages, extras), (before, extras_before))


class Cli(unittest.TestCase):
    def test_the_demo_prints_the_checklist_and_the_json(self):
        out = io.StringIO()
        self.assertEqual(pl.main(["x", "demo"], out), 0)
        self.assertIn("STEP 11 DRY RUN", out.getvalue())
        out = io.StringIO()
        self.assertEqual(pl.main(["x", "demo", "--json"], out), 0)
        self.assertEqual(json.loads(out.getvalue())["executed"], 0)
        self.assertEqual(pl.main(["x", "demo", "--live"], io.StringIO()), 2)
        self.assertEqual(pl.main(["x"], io.StringIO()), 2)

    def test_the_pipeline_and_mock_modules_have_no_network_browser_or_sending_code(self):
        for name in ("step11_pipeline.py", "step11_mock.py", "step11_workflows.py"):
            with open(os.path.join(HERE, "..", "workflows", name), encoding="utf-8") as fh:
                src = fh.read().split('"""', 2)[2]
            for word in ("import socket", "import urllib", "import http", "import requests", "om_driver", "om_transport", "import hold_move",
                         "step11_connectors", "step11_inbox", "subprocess", "while True", "sleep(", "os.system"):
                self.assertNotIn(word, src, (name, word))

    def test_nothing_in_the_dry_run_offers_an_execute_or_send(self):
        for mod in (pl, wf, mk):
            for n in dir(mod):
                self.assertFalse(any(w in n.lower() for w in ("execute", "send_", "reply", "post_message")), (mod.__name__, n))


class RunFiles(unittest.TestCase):
    """The same dry run on local files a person prepared."""

    def files(self, d, msgs=None, pages=None, extras=None):
        paths = []
        for name, data in (("m.json", msgs if msgs is not None else {"Teams": [m(1, "cancel order %s" % REF)], "Discord": [m(2, "please cancel %s" % REF, "post")]}),
                           ("p.json", pages if pages is not None else [page([row()])]), ("e.json", extras)):
            if data is None:
                continue
            p = os.path.join(d, name)
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            paths.append(p)
        return paths

    def test_files_in_a_dry_run_out(self):
        with tempfile.TemporaryDirectory() as d:
            mp, pp = self.files(d)
            rep, q = pl.run_files(mp, pp, now=NOW)
            self.assertEqual((rep["status"], len(rep["plans"]), len(rep["plans"][0]["message_ids"])), ("OK", 1, 2))
            self.assertEqual((rep["executed"], rep["messages_sent"], rep["orders_changed"]), (0, 0, 0))

    def test_extras_keys_are_normalised_to_upper_case(self):
        ref = "abc-123456"
        with tempfile.TemporaryDirectory() as d:
            mp, pp, ep = self.files(d, {"Teams": [m(1, "Germany not sending order %s, no German stock" % ref.upper(), "germany")]}, [page([row(ref.upper())])],
                                    {ref: {"stock": {"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": True}, "kind": "cancel"}})
            rep, _ = pl.run_files(mp, pp, ep, now=NOW)
            self.assertIn("CANDIDATE", step(rep["plans"][0], 4)["detail"])
            self.assertEqual(rep["plans"][0]["kind"], "no_german_stock")

    def test_bad_inputs_stop_cleanly_and_nothing_is_fetched(self):
        with tempfile.TemporaryDirectory() as d:
            mp, pp = self.files(d)
            for bad in (["x", "run"], ["x", "run", mp], ["x", "run", "https://example.test/m.json", pp], ["x", "run", mp, os.path.join(d, "missing.json")]):
                with self.subTest(bad=bad):
                    self.assertEqual(pl.main(bad, io.StringIO()), 1 if len(bad) >= 4 else 2)
            wrong, _ = self.files(d, {"Slack": []})[:2]
            self.assertEqual(pl.main(["x", "run", wrong, pp], io.StringIO()), 1)
            with open(os.path.join(d, "n.json"), "w", encoding="utf-8") as fh:
                json.dump({"Teams": "not a list"}, fh)
            self.assertEqual(pl.main(["x", "run", os.path.join(d, "n.json"), pp], io.StringIO()), 1)

    def test_the_cli_prints_the_checklist_or_json(self):
        with tempfile.TemporaryDirectory() as d:
            mp, pp = self.files(d)
            out = io.StringIO()
            self.assertEqual(pl.main(["x", "run", mp, pp], out), 0)
            self.assertIn("STEP 11 DRY RUN", out.getvalue())
            self.assertIn("[msg_post] cancel", out.getvalue())
            self.assertNotIn("please cancel", out.getvalue())
            out = io.StringIO()
            self.assertEqual(pl.main(["x", "run", mp, pp, "--json"], out), 0)
            self.assertEqual(json.loads(out.getvalue())["executed"], 0)


if __name__ == "__main__":
    unittest.main()
