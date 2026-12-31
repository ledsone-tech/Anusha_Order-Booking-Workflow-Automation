"""Step 2 end to end (LOCAL, mock OM): proven Source -> three-condition plan -> guarded executor in dry run."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import hold_move as hm  # noqa: E402
import integration as it  # noqa: E402
import om_reader as rd  # noqa: E402
import step02_plan as s2  # noqa: E402
from test_step0z_om_reader import MockBrowser, base_ids, reader  # noqa: E402


def site_with(n_wr=4, n_repl=3, **kw):
    wr = [str(9310000 + i) for i in range(n_wr)]
    repl = [str(9330000 + i) for i in range(n_repl)]
    q = dict(base_ids(), New=base_ids()["New"] + wr + repl)
    meta = {i: {"source": "WITHOUT REPLACEMENT"} for i in wr}
    meta.update({i: {"source": "REPLACEMENT"} for i in repl})
    return MockBrowser(queues=q, meta=meta, **kw), wr, repl


class LeakyOM(MockBrowser):
    """A faulty OM whose WITHOUT REPLACEMENT list also contains the REPLACEMENT orders."""

    def ids(self, queue):
        ids = super().ids(queue)
        if self.filter == "WITHOUT REPLACEMENT":
            ids = ids + [i for i in self.queues[queue] if self.meta.get(i, {}).get("source") == "REPLACEMENT" and i not in ids]
        return ids


class EndToEnd(unittest.TestCase):
    def test_source_is_proven_all_three_conditions_apply_and_replacement_is_excluded(self):
        site, wr, repl = site_with()
        r = reader(site)
        snap = it.step2_inputs(r)
        self.assertEqual(snap["om_source_filter"], "WITHOUT REPLACEMENT")
        self.assertEqual(snap["source_checks"], {"chip_signature": True, "replacement_disjoint": True, "replacement_seen": 3,
                                                 "internal_value_checked": False})
        ids = {o["id"] for o in snap["orders"]}
        self.assertTrue(ids >= set(wr) and not (ids & set(repl)))
        plan = s2.plan(snap, s2.CONFIRMED_MODE, r.clock())
        self.assertTrue(plan["source_verified"])
        self.assertEqual(plan["source_basis"], "OM filter verified (chip signature, REPLACEMENT disjoint)")
        moved = {m["id"] for m in plan["to_move"]}
        self.assertFalse(moved & set(repl))                                       # REPLACEMENT orders are never planned
        rows = it.stamp_source(snap)
        by_id = {o["id"]: o for o in rows}
        for i in moved:                                                           # flag AND country, agreeing, on every planned row
            o = by_id[i]
            self.assertIn(o["flag"], s2.FLAGS)
            self.assertEqual(s2.MARKETS[o["flag"]], s2.COUNTRY_ALIASES.get(o["country"], o["country"]))

    def test_only_reads_and_exactly_two_verified_filter_cycles_happen(self):
        site, _, _ = site_with()
        it.step2_inputs(reader(site))
        actions = [(a, arg) for a, arg in site.asked if a in ("select_source", "apply_filter", "clear_filters", "open_filter_panel")]
        self.assertEqual(actions, [("open_filter_panel", None), ("select_source", "REPLACEMENT"), ("apply_filter", None),
                                   ("clear_filters", None), ("open_filter_panel", None), ("select_source", "WITHOUT REPLACEMENT"),
                                   ("apply_filter", None), ("clear_filters", None)])
        self.assertEqual((site.filter, site.panel), (None, False))               # the view is restored

    def test_dry_run_executor_accepts_the_proven_plan_with_the_empty_chip_only(self):
        site, _, _ = site_with(n_wr=4)
        r = reader(site)
        snap = it.step2_inputs(r)
        plan = s2.plan(snap, s2.CONFIRMED_MODE, r.clock())
        n = len(plan["to_move"])
        if not n:
            self.skipTest("the mock produced no eligible order")
        rows = it.stamp_source(snap)
        report = hm.execute(2, plan, rows, [""], max_moves=5)
        self.assertEqual((report["status"], len(report["orders"])), ("VERIFIED_DRY_RUN", n))
        for bad in (["WITHOUT REPLACEMENT"], [], ["", "AVASAM"]):
            with self.assertRaises(hm.MoveRefused):
                hm.execute(2, plan, rows, bad, max_moves=5)

    def test_an_order_in_both_lists_stops_everything_and_restores_the_view(self):
        base, wr, repl = site_with()
        site = LeakyOM(queues=base.queues, meta=base.meta)
        with self.assertRaises(rd.ReaderError) as ctx:
            it.step2_inputs(reader(site))
        self.assertIn("both REPLACEMENT and WITHOUT REPLACEMENT", str(ctx.exception))
        self.assertEqual((site.filter, site.panel), (None, False))

    def test_internal_value_probe_mismatch_stops_the_run(self):
        site, _, _ = site_with()
        r = reader(site)
        r.value_probe = lambda: [1]
        with self.assertRaises(rd.ReaderError):
            it.step2_inputs(r)
        self.assertEqual(site.filter, None)
        site2, _, _ = site_with()
        r2 = reader(site2)
        r2.value_probe = lambda: [9999]
        self.assertTrue(it.step2_inputs(r2)["source_checks"]["internal_value_checked"])

    def test_stamp_source_refuses_an_unproven_snapshot(self):
        site, _, _ = site_with()
        snap = it.step2_inputs(reader(site))
        for mutate in (lambda s: s.pop("source_checks"), lambda s: s["source_checks"].update(replacement_disjoint=False),
                       lambda s: s["source_checks"].update(chip_signature=False), lambda s: s.update(om_source_filter="FAIRE")):
            bad = {k: (dict(v) if isinstance(v, dict) else v) for k, v in snap.items()}
            mutate(bad)
            with self.assertRaises(rd.ReaderError):
                it.stamp_source(bad)

    def test_a_read_failure_while_listing_replacement_restores_the_view(self):
        site, _, _ = site_with()
        site.ignore_apply = True                                                  # the REPLACEMENT filter never takes
        r = reader(site, max_polls=2)
        with self.assertRaises(rd.ReaderError):
            it.step2_inputs(r)
        self.assertEqual((r._filter, r._chips_expected, site.panel), (None, None, False))


if __name__ == "__main__":
    unittest.main()
