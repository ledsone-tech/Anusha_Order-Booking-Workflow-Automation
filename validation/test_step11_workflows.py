"""Step 11, the three confirmed workflows (MSG/Post, Packlist Hold -> Warehouse -> OK, Germany not sending): dry-run plans, integrations
and exact blockers. MOCK data only (fabricated order numbers, MOCK list pages built in this file). No Teams, Discord or OM is contacted;
nothing is executed, sent or written."""
import copy
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import phase2_reader as pr  # noqa: E402
import step11_intake as si  # noqa: E402
import step11_plan as s11  # noqa: E402
import step11_workflows as wf  # noqa: E402

REF_CANCEL, REF_PACK, REF_DE = "111-0000001-0000001", "111-0000002-0000002", "111-0000003-0000003"
INFO = "DE out of stock → UK"
RULES_FILE = os.path.join(HERE, "..", "documentation", "unclear-rules.md")


def page(rows, active="in-progress"):
    """A list page in the real OM structure (fabricated content). rows = [(internal id, order number, country, [flag badge texts])]."""
    tabs = "".join("<div class='tap %s%s'>%s <span class='badge'>%d</span></div>" % (c, " active" if c == active else "", n, len(rows) if c == active else 0)
                   for n, c in (("New", "new"), ("Queue", "queue"), ("In Progress", "in-progress"), ("Packing", "booking"), ("Hold", "hold"),
                                ("Don't send", "nosend")))
    body = ""
    for oid, number, country, flags in rows:
        badges = "".join("<span class='ms-2'><span class='alert small fw-bold list-flags'>%s<i class='glyphicon glyphicon-remove'></i></span></span>" % f for f in flags)
        body += ("<li class='row pt-2 pb-2 border-bottom list'><label class='col-1'><input type='checkbox' value='%s'></label><div class='col-11'><div class='row'>"
                 "<div class='col-4'><a href='/order/%s' class='small' target='_blank'>%s</a><span class='badge om-sku'> MOCK-SKU </span></div>"
                 "<div class='col text-end'>%s</div></div><div class='col'><ul><li class='small'>%s</li></ul></div></div></li>" % (oid, oid, number, badges, country))
    return ("<html><body><div class='row listing-tap'>%s</div><span class='om-showing'>Showing %d orders</span>"
            "<div class='VuePagination'><ul class='pagination'><li class='page-item active'><a class='page-link active'>1</a></li></ul></div><ul>%s</ul></body></html>"
            % (tabs, len(rows), body))


def snap(rows, queue="In Progress"):
    return pr.parse_orders(page(rows, {"In Progress": "in-progress", "Hold": "hold"}[queue]), queue)


def order(number, queue="In Progress", flags=("Book from DE",), country="Germany", warehouse=None):
    o = {"id": "9000001", "number": number, "status": queue, "country": country, "flag": flags[0] if flags else None, "list_flags": list(flags), "skus": []}
    if warehouse:
        o["warehouse"] = warehouse
    return {"queue": queue, "orders": [o]}


def req(kind, ref, **kw):
    return dict({"kind": kind, "order_ref": ref}, **kw)


def step(plan, n):
    return next(s for s in plan["steps"] if s["n"] == n)


class Reader(unittest.TestCase):
    def test_the_list_parser_now_gives_the_order_number_and_every_flag_badge(self):
        s = snap([("9000001", REF_DE, "Germany", ["Book from UK", INFO, "Lampshade"])])
        o = s["orders"][0]
        self.assertEqual((o["number"], o["flag"], o["list_flags"]), (REF_DE, "Book from UK", ["Book from UK", INFO, "Lampshade"]))

    def test_rows_without_flags_and_several_rows_keep_their_own_badges(self):
        s = snap([("9000001", "A-1", "Germany", []), ("9000002", "A-2", "France", ["Book from FR"])])
        self.assertEqual([o["list_flags"] for o in s["orders"]], [[], ["Book from FR"]])
        self.assertEqual([o["number"] for o in s["orders"]], ["A-1", "A-2"])


class Locate(unittest.TestCase):
    def test_exactly_one_match_is_found_with_its_queue_and_flags(self):
        r = wf.locate_order(REF_DE, [snap([("9000001", REF_DE, "Germany", ["Book from UK", INFO])])])
        self.assertEqual((r["found"], r["id"], r["queue"], r["flag"]), (True, "9000001", "In Progress", "Book from UK"))
        self.assertIn(INFO, r["list_flags"])

    def test_no_match_no_snapshots_and_several_matches_are_never_guessed(self):
        self.assertFalse(wf.locate_order("NOPE-1", [snap([("9000001", REF_DE, "Germany", [])])])["found"])
        self.assertIsNone(wf.locate_order(REF_DE, None)["found"])
        both = [snap([("9000001", REF_DE, "Germany", [])]), snap([("9000002", REF_DE, "Germany", [])], "Hold")]
        r = wf.locate_order(REF_DE, both)
        self.assertEqual((r["found"], r.get("ambiguous")), (False, True))

    def test_the_match_is_exact_apart_from_case_and_spaces(self):
        s = [snap([("9000001", REF_DE, "Germany", [])])]
        self.assertTrue(wf.locate_order(" " + REF_DE.lower() + " ", s)["found"])
        self.assertFalse(wf.locate_order(REF_DE[:-1], s)["found"])
        self.assertFalse(wf.locate_order(REF_DE + "0", s)["found"])


class MsgPost(unittest.TestCase):
    def test_each_kind_has_four_steps_and_the_action_step_is_blocked_by_its_rule(self):
        expect = {"cancel": ("CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN", ["U36"]), "address_change": ("MISSING_CONTROL", ["U37"]), "alternative": ("MISSING_RULE", ["U38"])}
        for kind, (state, blockers) in expect.items():
            with self.subTest(kind=kind):
                p = wf.plan_request(req(kind, REF_CANCEL))
                self.assertEqual((p["workflow"], len(p["steps"])), ("msg_post", 4))
                self.assertEqual((step(p, 3)["state"], step(p, 3)["blockers"]), (state, blockers))
                self.assertTrue(step(p, 3)["documented"])
                self.assertEqual(step(p, 1)["state"], "PERSON")
                self.assertEqual(step(p, 4)["state"], "PERSON")                  # the reply is always a person's
                self.assertFalse(p["can_execute"])

    def test_alternative_is_never_given_an_assumed_meaning(self):
        p = wf.plan_request(req("alternative", REF_CANCEL))
        d = step(p, 3)["detail"]
        self.assertEqual((step(p, 3)["state"], step(p, 3)["blockers"], p["blocked_by"]), ("MISSING_RULE", ["U38"], ["U38"]))
        for candidate in ("different product/SKU", "replacement order", "shipping service", "warehouse"):
            self.assertIn(candidate, d)
        self.assertIn("NOT confirmed", d)
        self.assertIn("No meaning is assumed", d)
        self.assertFalse(p["can_execute"])
        self.assertEqual([s["state"] for s in p["steps"] if s["n"] == 3], ["MISSING_RULE"])
        self.assertIn("none is confirmed", " ".join(s11.UNCLEAR["alternative"]))

    def test_cancel_is_flagged_irreversible_and_its_evidence_names_what_was_seen(self):
        p = wf.plan_request(req("cancel", REF_CANCEL))
        self.assertTrue(p["irreversible"])
        d = step(p, 3)["detail"]
        self.assertIn("red X", d)
        self.assertIn("red trash-bin is a separate Delete and is never used", d)
        self.assertIn("never by the icon alone", d)
        self.assertIn("UNKNOWN", d)
        self.assertFalse(wf.plan_request(req("alternative", REF_CANCEL))["irreversible"])

    def test_address_evidence_is_only_the_email_edit_icon(self):
        self.assertIn("customer email", step(wf.plan_request(req("address_change", REF_CANCEL)), 3)["detail"])

    def test_the_order_is_located_read_only_and_reported(self):
        p = wf.plan_request(req("cancel", REF_CANCEL), [snap([("9000001", REF_CANCEL, "Germany", ["Book from DE"])])])
        self.assertEqual((step(p, 2)["state"], p["located"]["queue"]), ("DRY_RUN_OK", "In Progress"))

    def test_an_order_that_cannot_be_found_blocks_on_the_reference_rule(self):
        p = wf.plan_request(req("cancel", "NOPE-9"), [snap([("9000001", REF_CANCEL, "Germany", [])])])
        self.assertEqual((step(p, 2)["state"], step(p, 2)["blockers"]), ("NOT_FOUND", ["U57"]))
        self.assertIn("U57", p["blocked_by"])

    def test_without_snapshots_the_lookup_asks_for_them(self):
        self.assertEqual(step(wf.plan_request(req("cancel", REF_CANCEL)), 2)["state"], "NEEDS_INPUT")


class Packlist(unittest.TestCase):
    def test_the_documented_order_is_hold_then_warehouse_then_ok(self):
        p = wf.plan_request(req("warehouse_change", REF_PACK))
        documented = [(s["n"], s["name"]) for s in p["steps"] if s["documented"]]
        self.assertEqual([name for _, name in documented], ["Hold the order", "Change the warehouse", "OK"])
        self.assertEqual([n for n, _ in documented], sorted(n for n, _ in documented))

    def test_hold_is_a_known_control_without_a_configured_guarded_executor(self):
        s = step(wf.plan_request(req("warehouse_change", REF_PACK)), 3)
        self.assertEqual((s["state"], s["blockers"]), ("KNOWN_CONTROL_NOT_CONFIGURED", ["U56"]))
        self.assertIn("Steps 2, 4, 5", s["detail"])

    def test_the_packlist_evidence_is_recorded_without_claiming_more_than_it_shows(self):
        p = wf.plan_request(req("warehouse_change", REF_PACK))
        hold, change, ok = step(p, 3)["detail"], step(p, 5)["detail"], step(p, 6)["detail"]
        self.assertIn("NOT stated", hold)
        self.assertIn("Evidence only, not confirmed", hold)
        self.assertIn("Labelled", hold)
        for step_no in ("Step 14", "Step 20", "Step 34"):
            self.assertIn(step_no, change)
        self.assertIn("NOT identified", change)
        self.assertIn("mapping is not confirmed", change)
        self.assertIn("NOT confirmed", ok)
        for reading in ("confirm step", "Move out of Hold", "booking after the change"):
            self.assertIn(reading, ok)
        self.assertEqual(step(p, 5)["who"], "blocked")
        self.assertFalse(p["can_execute"])

    def test_the_document_names_and_the_om_names_of_warehouses_are_kept_apart(self):
        self.assertEqual(wf.OM_EVIDENCE["in_progress_subtabs"], ["All", "Not labelled", "Labelled"])
        for short in ("Unit 3", "Unit 4", "Schmutter", "Kronen"):
            self.assertNotIn(short, wf.WAREHOUSE_TARGETS)                     # only exact OM names are accepted; aliases are not guessed
        self.assertEqual(step(wf.plan_request(req("warehouse_change", REF_PACK, requested_warehouse="Unit 3")), 4)["state"], "REFUSED")

    def test_warehouse_change_and_ok_are_missing_not_guessed(self):
        p = wf.plan_request(req("warehouse_change", REF_PACK))
        self.assertEqual((step(p, 5)["state"], step(p, 5)["blockers"]), ("CONTROL_DOCUMENTED_NOT_IDENTIFIED", ["U39"]))
        self.assertEqual((step(p, 6)["state"], step(p, 6)["blockers"]), ("MISSING_RULE", ["U39"]))
        self.assertEqual(set(p["blocked_by"]), {"U39", "U56"})

    def test_the_requested_warehouse_must_be_an_exact_om_warehouse(self):
        s = [snap([("9000001", REF_PACK, "Germany", [])])]
        for good in wf.WAREHOUSE_TARGETS:
            with self.subTest(good=good):
                self.assertEqual(step(wf.plan_request(req("warehouse_change", REF_PACK, requested_warehouse=good), s), 4)["state"], "DRY_RUN_OK")
        for bad in ("f2&f3", "F2 & F3", "F2&F3 ", "", "UK", "No Warehouse", "Duisburg", "Trossingen", 7):
            with self.subTest(bad=bad):
                self.assertEqual(step(wf.plan_request(req("warehouse_change", REF_PACK, requested_warehouse=bad), s), 4)["state"], "REFUSED")

    def test_an_unnamed_warehouse_asks_a_person_and_the_text_is_never_read(self):
        p = wf.plan_request(req("warehouse_change", REF_PACK, text="please move to Duisburg warehouse"))
        self.assertEqual(step(p, 4)["state"], "NEEDS_INPUT")
        self.assertNotIn("Duisburg", json.dumps(p))

    def test_already_in_that_warehouse_or_already_in_hold_is_flagged_for_a_person(self):
        s = [snap([("9000001", REF_PACK, "Germany", [])], "Hold")]
        s[0]["orders"][0]["warehouse"] = "F2&F3"
        p = wf.plan_request(req("warehouse_change", REF_PACK, requested_warehouse="F2&F3"), s)
        self.assertEqual(step(p, 4)["state"], "ALREADY_THERE")
        self.assertTrue(any("already in Hold" in n for n in p["notes"]))

    def test_the_warehouse_can_be_checked_even_when_the_order_was_not_found(self):
        p = wf.plan_request(req("warehouse_change", REF_PACK, requested_warehouse="US1"), [snap([("9000001", "OTHER", "Germany", [])])])
        self.assertEqual((step(p, 2)["state"], step(p, 4)["state"]), ("NOT_FOUND", "DRY_RUN_OK"))

    def test_hold_move_is_neither_imported_nor_called(self):
        src = open(os.path.join(HERE, "..", "workflows", "step11_workflows.py"), encoding="utf-8").read()
        self.assertNotIn("import hold_move", src)
        self.assertNotIn("execute(", src.split('"""', 2)[2])


class GermanyNotSending(unittest.TestCase):
    def go(self, stock=None, flags=("Book from DE",), found=True):
        s = [snap([("9000001", REF_DE, "Germany", list(flags))])] if found else [snap([("9000001", "OTHER", "Germany", [])])]
        return wf.plan_request(req("no_german_stock", REF_DE, **({"stock": stock} if stock is not None else {})), s)

    def test_no_stock_values_means_a_person_checks_first(self):
        p = self.go()
        self.assertEqual(step(p, 4)["state"], "NEEDS_INPUT")
        self.assertIn("PERSON", step(p, 4)["detail"])

    def test_candidate_only_when_german_stock_is_absent_and_uk_stock_present(self):
        p = self.go({"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": True})
        self.assertIn("CANDIDATE_BOOK_FROM_UK", step(p, 4)["detail"])
        self.assertEqual((step(p, 5)["state"], step(p, 5)["blockers"]), ("CONTROL_DOCUMENTED_NOT_IDENTIFIED", ["U33"]))
        self.assertIn("once U33 and U40 are answered", step(p, 5)["detail"])
        self.assertFalse(p["can_execute"])

    def test_every_other_stock_combination_is_not_a_candidate(self):
        cases = [({"de_stock_known": True, "de_stock_ok": True, "uk_stock_ok": True}, "NO_ACTION"),
                 ({"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": False}, "PERSON"),
                 ({"de_stock_known": True, "de_stock_ok": False}, "PERSON"),
                 ({"de_stock_known": False, "de_stock_ok": False, "uk_stock_ok": True}, "PERSON"),
                 ({}, "PERSON")]
        for stock, want in cases:
            with self.subTest(stock=stock):
                p = self.go(stock)
                self.assertIn(want, step(p, 4)["detail"])
                self.assertNotIn("CANDIDATE", step(p, 4)["detail"])
                self.assertEqual(step(p, 5)["state"], "NOT_APPLICABLE")

    def test_an_order_already_booked_from_uk_needs_nothing(self):
        p = self.go({"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": True}, flags=("Book from UK",))
        self.assertIn("NO_ACTION", step(p, 4)["detail"])
        self.assertEqual(step(p, 5)["state"], "NOT_APPLICABLE")

    def test_the_info_flag_is_evidence_only_and_never_replaces_the_stock_check(self):
        p = self.go(flags=("Book from DE", INFO))
        self.assertTrue(any("evidence only" in n for n in p["notes"]))
        self.assertEqual(step(p, 4)["state"], "NEEDS_INPUT")
        self.assertIn("PERSON", step(p, 4)["detail"])

    def test_the_stock_check_itself_is_a_missing_om_control(self):
        p = self.go()
        self.assertEqual((step(p, 3)["state"], step(p, 3)["blockers"]), ("SCREEN_IDENTIFIED_RULE_MISSING", ["U40"]))

    def test_the_germany_evidence_is_recorded_without_claiming_more_than_it_shows(self):
        p = self.go({"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": True})
        stock, book = step(p, 3)["detail"], step(p, 5)["detail"]
        for word in ("Products page", "German Inv", "UK Stock", "URL is unknown", "not approved", "UNKNOWN", "combo SKUs"):
            self.assertIn(word, stock)
        for word in ("Step 9", "Step 14", "EXISTS", "NOT identified", "UK warehouse choice"):
            self.assertIn(word, book)
        self.assertIn("Products page", wf.OM_EVIDENCE["stock_screen"])
        self.assertIn("never conflate", wf.OM_EVIDENCE["products_page_red_x"])
        self.assertEqual(step(p, 3)["who"], "blocked")
        self.assertFalse(p["can_execute"])

    def test_an_order_that_is_not_found_is_still_decided_from_the_stock_values_but_flagged(self):
        p = self.go({"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": True}, found=False)
        self.assertEqual(step(p, 2)["state"], "NOT_FOUND")
        self.assertIn("CANDIDATE_BOOK_FROM_UK", step(p, 4)["detail"])
        self.assertIn("U57", p["blocked_by"])


class Requests(unittest.TestCase):
    def test_invalid_requests_are_refused(self):
        for bad in (None, "x", {}, req("refund", REF_PACK), req("cancel", ""), req("cancel", "has space"), req("cancel", "https://x.example.test/1"),
                    req("cancel", None), dict(req("cancel", REF_PACK), workflow="packlist")):
            with self.subTest(bad=bad):
                self.assertEqual(wf.plan_request(bad)["status"], "REFUSED")

    def test_nothing_can_ever_be_executed_sent_or_changed(self):
        for kind in wf.WORKFLOW_OF_KIND:
            p = wf.plan_request(req(kind, REF_PACK))
            self.assertEqual((p["can_execute"], p["executed"], p["messages_sent"], p["dry_run"]), (False, 0, 0, True))
            self.assertTrue(all(s["who"] != "automation" or s["state"] in ("READY", "NEEDS_INPUT", "DRY_RUN_OK", "NOT_FOUND", "REFUSED", "ALREADY_THERE", "NOT_APPLICABLE")
                                for s in p["steps"]))

    def test_the_plan_is_pure_it_does_not_change_its_input(self):
        r, s = req("no_german_stock", REF_DE, stock={"de_stock_known": True}), [snap([("9000001", REF_DE, "Germany", [])])]
        before = copy.deepcopy((r, s))
        wf.plan_request(r, s)
        self.assertEqual((r, s), before)

    def test_every_blocked_step_names_a_documented_rule(self):
        with open(RULES_FILE, encoding="utf-8") as fh:
            doc = fh.read()
        for kind in wf.WORKFLOW_OF_KIND:
            for s in wf.step_table(kind):
                for b in s["blockers"]:
                    self.assertIn(b, wf.RULES)
                    self.assertRegex(doc, r"\| %s \|" % b, "rule %s is not in documentation/unclear-rules.md" % b)

    def test_blocked_steps_are_never_marked_documented_false_by_accident(self):
        for kind in wf.WORKFLOW_OF_KIND:
            for s in wf.step_table(kind):
                if s["state"] in ("MISSING_CONTROL", "MISSING_RULE", "KNOWN_CONTROL_NOT_CONFIGURED"):
                    self.assertTrue(s["documented"], (kind, s["name"]))


class Batch(unittest.TestCase):
    def test_duplicates_across_platforms_become_one_plan(self):
        b = wf.plan_batch([dict(req("cancel", REF_CANCEL), message_id="Teams:1"), dict(req("cancel", REF_CANCEL.lower()), message_id="Discord:9")])
        self.assertEqual((len(b["plans"]), b["plans"][0]["message_ids"]), (1, ["Teams:1", "Discord:9"]))
        self.assertTrue(any("more than once" in n for n in b["plans"][0]["notes"]))

    def test_the_same_order_in_different_workflows_stays_separate(self):
        b = wf.plan_batch([req("cancel", REF_CANCEL), req("warehouse_change", REF_CANCEL)])
        self.assertEqual(len(b["plans"]), 2)

    def test_a_cancel_and_an_address_change_on_the_same_order_are_two_plans(self):
        b = wf.plan_batch([dict(req("cancel", REF_CANCEL), message_id="Teams:1"), dict(req("address_change", REF_CANCEL), message_id="Teams:2"),
                           dict(req("cancel", REF_CANCEL.lower()), message_id="Discord:3")])
        self.assertEqual(sorted(p["kind"] for p in b["plans"]), ["address_change", "cancel"])
        self.assertEqual(sorted(len(p["message_ids"]) for p in b["plans"]), [1, 2])

    def test_handled_keys_are_skipped_and_bad_requests_are_listed(self):
        b = wf.plan_batch([req("cancel", REF_CANCEL), req("bogus", "x")], handled={"msg_post|cancel|" + REF_CANCEL})
        self.assertEqual((len(b["plans"]), len(b["skipped"]), len(b["refused"])), (0, 1, 1))

    def test_cap_and_bad_input(self):
        self.assertEqual(wf.plan_batch([req("cancel", "R%d" % i) for i in range(wf.MAX_REQUESTS + 1)])["status"], "STOP")
        self.assertEqual(wf.plan_batch("x")["status"], "STOP")
        self.assertEqual(wf.plan_batch([])["plans"], [])


class FromIntake(unittest.TestCase):
    GROUPS = {"msg": "msg_post", "post": "msg_post", "packlist": "packlist_label_issue", "germany": "germany_not_sending"}

    def queue(self, teams, discord):
        q = si.ReviewQueue()
        si.run_intake([si.MockFeed("Teams", teams), si.MockFeed("Discord", discord)], q, self.GROUPS)
        return q

    @staticmethod
    def m(i, text, channel):
        return {"message_id": "M%d" % i, "channel": channel, "timestamp": "2027-01-01T10:%02d" % i, "text": text}

    def test_messages_from_both_platforms_flow_into_the_three_workflows(self):
        q = self.queue([self.m(1, "Please cancel order %s" % REF_CANCEL, "msg"), self.m(3, "no German stock for order %s" % REF_DE, "germany")],
                       [self.m(2, "change the warehouse for order %s to F2&F3" % REF_PACK, "packlist"), self.m(4, "cancel %s asap" % REF_CANCEL, "post")])
        snaps = [snap([("9000001", REF_CANCEL, "Germany", ["Book from DE"]), ("9000002", REF_PACK, "Germany", []), ("9000003", REF_DE, "Germany", ["Book from DE", INFO])])]
        r = wf.plan_from_queue(q, snaps)
        self.assertEqual(r["status"], "OK")
        self.assertEqual(sorted(p["workflow"] for p in r["plans"]), ["germany", "msg_post", "packlist"])
        cancel = [p for p in r["plans"] if p["workflow"] == "msg_post"][0]
        self.assertEqual(len(cancel["message_ids"]), 2)                           # the Teams and the Discord request are one plan
        self.assertTrue(all(p["located"]["found"] for p in r["plans"]))
        self.assertTrue(any("evidence only" in n for p in r["plans"] for n in p["notes"]))
        self.assertEqual((r["executed"], r["messages_sent"], r["orders_changed"]), (0, 0, 0))
        self.assertTrue(all(e["executed"] is False for e in q.entries.values()))   # the queue itself is untouched

    def test_uncertain_entries_stay_with_a_person(self):
        q = self.queue([self.m(1, "cancel but which order", "msg"), self.m(2, "cancel and new address %s" % REF_CANCEL, "msg")], [])
        r = wf.plan_from_queue(q, [])
        self.assertEqual((r["plans"], len(r["needs_person"])), ([], 2))

    def test_reviewed_entries_are_not_planned_again(self):
        q = self.queue([self.m(1, "cancel order %s" % REF_CANCEL, "msg")], [])
        q.mark_reviewed(next(iter(q.entries)))
        self.assertEqual(wf.plan_from_queue(q, [])["plans"], [])

    def test_only_classified_single_reference_entries_become_requests(self):
        ok = {"status": "CLASSIFIED", "kind": "cancel", "order_refs": [REF_CANCEL], "sources": ["Teams:M1"]}
        self.assertEqual(wf.request_from_queue_entry(ok)[0]["order_ref"], REF_CANCEL)
        for bad in (dict(ok, status="UNCERTAIN"), dict(ok, order_refs=[]), dict(ok, order_refs=["a", "b"]), dict(ok, kind=None), None, "x"):
            self.assertIsNone(wf.request_from_queue_entry(bad)[0])


class Status(unittest.TestCase):
    def test_the_completion_matrix_is_exact(self):
        st = wf.completion_status()
        self.assertFalse(st["can_execute_anything"])
        self.assertEqual(st["state_counts"], {"PERSON": 10, "READY": 5, "MISSING_CONTROL": 1, "MISSING_RULE": 2, "CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN": 1,
                                              "CONTROL_DOCUMENTED_NOT_IDENTIFIED": 2, "SCREEN_IDENTIFIED_RULE_MISSING": 1,
                                              "KNOWN_CONTROL_NOT_CONFIGURED": 1, "NEEDS_INPUT": 2})
        self.assertEqual(sum(st["state_counts"].values()), 25)
        self.assertEqual(sorted(st["rules_for_lakshi"]), ["U33", "U36", "U37", "U38", "U39", "U40", "U56"])

    def test_the_missing_controls_are_listed_with_their_rules(self):
        miss = {(c["workflow"], c["kind"], c["step"]): c["rules"] for c in wf.completion_status()["missing_om_controls"]}
        self.assertNotIn(("msg_post", "cancel", "Cancel the order as requested"), miss)        # the control is confirmed, no longer missing
        self.assertEqual([c["step"] for c in wf.completion_status()["confirmed_controls_behaviour_unknown"]], ["Cancel the order as requested"])
        self.assertEqual(miss[("msg_post", "address_change", "Change the address as requested")], ["U37"])
        self.assertEqual(miss[("packlist", "warehouse_change", "Hold the order")], ["U56"])
        self.assertNotIn(("packlist", "warehouse_change", "Change the warehouse"), miss)        # documented as existing, not identified
        st = wf.completion_status()
        self.assertNotIn(("germany", "no_german_stock", "Check German and UK stock in the OM"), miss)       # screen identified from the document
        self.assertNotIn(("germany", "no_german_stock", "Book from UK"), miss)                            # documented as existing
        self.assertEqual([c["step"] for c in st["screens_identified_rule_missing"]], ["Check German and UK stock in the OM"])
        self.assertEqual([c["step"] for c in st["documented_controls_not_identified"]], ["Change the warehouse", "Book from UK"])
        self.assertEqual(len(miss), 2)                                                                    # the address control and the Hold executor

    def test_no_step_of_any_workflow_is_executable(self):
        for kind in wf.WORKFLOW_OF_KIND:
            for s in wf.step_table(kind):
                self.assertNotIn(s["state"], ("EXECUTABLE", "LIVE"))
                self.assertNotEqual(s["who"], "executor")

    def test_the_evidence_matches_what_was_inspected(self):
        e = wf.OM_EVIDENCE
        self.assertEqual(len(e["warehouse_options"]), 12)
        self.assertIn("Book from UK", e["booking_flags"])
        self.assertEqual(e["info_flags"], [INFO])
        self.assertNotIn("Cancel", " ".join(e["order_page_buttons"]))
        self.assertEqual(e["move_dialog_destinations"], ["Inprogress", "Hold", "Dispatched"])


class Cli(unittest.TestCase):
    def test_status_and_plan_commands_read_local_files_only(self):
        out = io.StringIO()
        self.assertEqual(wf.main(["x", "status"], out), 0)
        self.assertFalse(json.loads(out.getvalue())["can_execute_anything"])
        with tempfile.TemporaryDirectory() as d:
            rf, sf = os.path.join(d, "r.json"), os.path.join(d, "s.json")
            json.dump([req("cancel", REF_CANCEL)], open(rf, "w", encoding="utf-8"))
            json.dump([snap([("9000001", REF_CANCEL, "Germany", [])])], open(sf, "w", encoding="utf-8"))
            out = io.StringIO()
            self.assertEqual(wf.main(["x", "plan", rf, sf], out), 0)
            self.assertEqual(json.loads(out.getvalue())["plans"][0]["located"]["found"], True)
            for bad in (["x", "plan", "https://example.test/r.json"], ["x", "plan", os.path.join(d, "missing.json")], ["x", "plan"], ["x"]):
                self.assertIn(wf.main(bad, io.StringIO()), (1, 2))

    def test_the_module_has_no_network_browser_or_om_code(self):
        src = open(os.path.join(HERE, "..", "workflows", "step11_workflows.py"), encoding="utf-8").read().split('"""', 2)[2]
        for word in ("import socket", "import urllib", "import http", "import requests", "om_driver", "om_transport", "import hold_move", "step11_connectors",
                     "step11_inbox", "subprocess", "while True", "sleep("):
            self.assertNotIn(word, src, word)


if __name__ == "__main__":
    unittest.main()
