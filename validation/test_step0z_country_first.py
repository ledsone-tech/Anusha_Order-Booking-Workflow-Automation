"""Step 2: an order whose country can never qualify is excluded without needing its arrival time (MOCK data only)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "workflows"))
import step02_plan as s2  # noqa: E402

ACT = {"activated_at": "2026-12-31T10:00:00", "max_id": 1000005, "baseline_refs": ["1000001"], "handled_refs": []}


def snap(orders):
    return {"page_state": "queue", "new_count": len(orders), "orders": orders, "om_source_filter": "WITHOUT REPLACEMENT",
            "source_checks": {"chip_signature": True, "replacement_disjoint": True}, "activation": ACT, "page_limit": 50}


class T(unittest.TestCase):
    def test_a_non_qualifying_country_without_created_at_is_excluded_not_sent_to_a_person(self):
        orders = [{"id": "1000010", "status": "New", "country": "United States", "flag": "Book from US"},
                  {"id": "1000011", "status": "New", "country": "Italy", "flag": None}]
        p = s2.plan(snap(orders), s2.CONFIRMED_MODE)
        self.assertEqual((len(p["excluded"]), p["ambiguous"], p["to_move"]), (2, [], []))

    def test_a_qualifying_country_still_needs_a_verified_arrival_time(self):
        p = s2.plan(snap([{"id": "1000012", "status": "New", "country": "Germany", "flag": None}]), s2.CONFIRMED_MODE)
        self.assertEqual((p["to_move"], len(p["ambiguous"])), ([], 1))
        ok = {"id": "1000013", "status": "New", "country": "Germany", "flag": None, "created_at": "2026-12-31T11:30:00"}
        p = s2.plan(snap([ok]), s2.CONFIRMED_MODE)
        self.assertEqual([m["id"] for m in p["to_move"]], ["1000013"])


if __name__ == "__main__":
    unittest.main()
