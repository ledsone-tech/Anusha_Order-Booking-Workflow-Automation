"""Step 11 planner tests: MOCK records only (MOCK- refs, example.test). No Teams, Discord or OM is contacted."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows"))
import step11_plan as s11  # noqa: E402


def m(i=1, group="msg", kind="cancel", source="Teams", ref=None):
    return {"message_id": "MOCK-M%d" % i, "source": source, "group": group, "kind": kind, "order_ref": ref or "MOCK-%d" % i}


class Messages(unittest.TestCase):
    def test_each_documented_group_and_kind_gives_a_manual_plan(self):
        cases = [("msg", "cancel"), ("post", "address_change"), ("msg", "alternative"), ("packlist_label_issue", "warehouse_change"),
                 ("germany_not_sending", "no_german_stock")]
        for n, (g, k) in enumerate(cases):
            with self.subTest(group=g, kind=k):
                r = s11.plan_message(m(n, g, k))
                self.assertEqual(r["status"], "PLAN")
                self.assertFalse(r["automated"])
                self.assertFalse(r["executed"])
                self.assertTrue(r["needs_person"])
                self.assertTrue(r["unclear"])

    def test_packlist_warehouse_change_keeps_the_documented_order_hold_change_ok(self):
        r = s11.plan_message(m(1, "packlist_label_issue", "warehouse_change"))
        self.assertEqual(r["documented_steps"], ["Hold the order", "Change the warehouse", "OK"])

    def test_only_documented_steps_are_listed_nothing_is_invented(self):
        for k, steps in s11.DOCUMENTED.items():
            self.assertTrue(1 <= len(steps) <= 3, k)
        self.assertEqual(s11.DOCUMENTED["cancel"], ["Do what the cancel message asks"])

    def test_cancel_is_marked_irreversible_and_others_are_not(self):
        self.assertTrue(s11.plan_message(m(1, "msg", "cancel"))["irreversible"])
        self.assertFalse(s11.plan_message(m(2, "msg", "alternative"))["irreversible"])

    def test_invalid_records_are_refused(self):
        bad = [None, "x", {}, dict(m(1), source="Email"), dict(m(1), source=None), dict(m(1), group="chat"),
               dict(m(1), kind="refund"), dict(m(1), group="packlist_label_issue", kind="cancel"),
               dict(m(1), message_id=None), dict(m(1), message_id="https://teams.example.test/x"),
               dict(m(1), order_ref=""), dict(m(1), order_ref="has space"), dict(m(1), order_ref="https://order.example.test/1")]
        for rec in bad:
            with self.subTest(rec=rec):
                self.assertEqual(s11.plan_message(rec)["status"], "REFUSED")

    def test_text_is_never_read_or_echoed(self):
        rec = dict(m(1), text="Please send to 1 Test Street, Example Town", body="secret address")
        out = repr(s11.plan_message(rec))
        self.assertNotIn("Test Street", out)
        self.assertNotIn("secret", out)

    def test_suggest_kind_is_only_a_hint(self):
        self.assertEqual(s11.suggest_kind("please CANCEL my order"), "cancel")
        self.assertEqual(s11.suggest_kind("new address please"), "address_change")
        self.assertIsNone(s11.suggest_kind("cancel and new address"))      # ambiguous -> no hint
        self.assertIsNone(s11.suggest_kind("hello"))
        self.assertIsNone(s11.suggest_kind(None))
        self.assertEqual(s11.plan_message(dict(m(1), text="cancel", kind="alternative"))["kind"], "alternative")   # the person's kind wins


class OrderState(unittest.TestCase):
    def test_without_an_order_it_is_not_verified(self):
        r = s11.plan_message(m(1))
        self.assertFalse(r["order_verified"])
        self.assertIn("order not supplied", r["order_note"])

    def test_a_mismatching_order_is_refused(self):
        self.assertEqual(s11.plan_message(m(1), {"order_ref": "MOCK-2"})["status"], "REFUSED")

    def test_an_existing_label_or_shipment_warns(self):
        for key in ("label_printed", "shipped"):
            r = s11.plan_message(m(1, "msg", "address_change"), {"order_ref": "MOCK-1", "queue": "Hold", key: True})
            self.assertIn("label or shipment", r["warning"])
            self.assertTrue(r["order_verified"])


class GermanyNotSending(unittest.TestCase):
    def go(self, **order):
        return s11.plan_message(m(1, "germany_not_sending", "no_german_stock"), dict({"order_ref": "MOCK-1"}, **order))

    def test_no_stock_info_sends_it_to_a_person(self):
        self.assertEqual(self.go()["stock_decision"], "PERSON")

    def test_candidate_only_when_german_stock_is_absent_and_uk_stock_present(self):
        r = self.go(de_stock_known=True, de_stock_ok=False, uk_stock_ok=True)
        self.assertEqual(r["stock_decision"], "CANDIDATE_BOOK_FROM_UK")
        self.assertFalse(r["executed"])
        self.assertEqual(r["label"], "Assist")

    def test_other_combinations_never_become_candidates(self):
        self.assertEqual(self.go(de_stock_known=True, de_stock_ok=True, uk_stock_ok=True)["stock_decision"], "NO_ACTION")
        self.assertEqual(self.go(de_stock_known=True, de_stock_ok=False, uk_stock_ok=False)["stock_decision"], "PERSON")
        self.assertEqual(self.go(de_stock_known=True, de_stock_ok=False)["stock_decision"], "PERSON")
        self.assertEqual(self.go(de_stock_known=False, de_stock_ok=False, uk_stock_ok=True)["stock_decision"], "PERSON")


class Batch(unittest.TestCase):
    def test_batch_executes_nothing(self):
        r = s11.plan_step11([m(1), m(2, "packlist_label_issue", "warehouse_change"), dict(m(3), kind="bogus")])
        self.assertEqual((r["status"], len(r["plans"]), len(r["refused"])), ("OK", 2, 1))
        self.assertEqual((r["actions_executed"], r["messages_sent"], r["orders_changed"]), (0, 0, 0))

    def test_a_repeated_message_id_is_planned_once(self):
        r = s11.plan_step11([m(1), m(1)])
        self.assertEqual((len(r["plans"]), r["duplicates"]), (1, ["MOCK-M1"]))

    def test_two_different_messages_for_the_same_request_are_flagged(self):
        a, b = m(1, ref="MOCK-9"), dict(m(2, ref="MOCK-9"))
        r = s11.plan_step11([a, b])
        self.assertEqual(len(r["plans"]), 2)
        self.assertTrue(all("same thing" in p["warning"] for p in r["plans"]))

    def test_cap_and_bad_input(self):
        self.assertEqual(s11.plan_step11([m(i) for i in range(s11.MAX_MESSAGES + 1)])["status"], "STOP")
        self.assertEqual(s11.plan_step11("x")["status"], "STOP")
        self.assertEqual(s11.plan_step11([])["plans"], [])

    def test_orders_are_matched_by_ref_and_input_is_not_modified(self):
        msgs, orders = [m(1, "msg", "address_change", ref="MOCK-1")], [{"order_ref": "MOCK-1", "queue": "Hold", "label_printed": True}]
        before = copy.deepcopy((msgs, orders))
        r = s11.plan_step11(msgs, orders)
        self.assertTrue(r["plans"][0]["order_verified"])
        self.assertEqual((msgs, orders), before)


class NoContact(unittest.TestCase):
    def test_the_module_imports_no_network_or_browser_code(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows", "step11_plan.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        for word in ("import socket", "import http", "import urllib", "import requests", "om_driver", "om_transport", "om_reader", "subprocess"):
            self.assertNotIn(word, src)

    def test_the_existing_route_helper_still_automates_nothing(self):
        import phase2_plan as p2
        for g in list(p2.ROUTES) + ["mystery"]:
            self.assertFalse(p2.route_step11(g)["automated"])


if __name__ == "__main__":
    unittest.main()
