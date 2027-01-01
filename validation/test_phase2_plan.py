"""Mock-only tests for Phase 2 (Steps 6-11). Fabricated data: MOCK- ids only."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "workflows"))
import phase2_plan as p

CAT = {"products": ["CRSF1204YB", "PHSH2PBRYB4PK"], "combos": {"ENC4660": "CRSF1204YB+PHSH2PBRYB4PK"}}


def snap(orders, queue="In Progress", **kw):
    d = {"queue": queue, "count": len(orders), "orders": orders, "om_source_filter": "WITHOUT REPLACEMENT"}
    d.update(kw)
    return d


def o(i, country="Germany", skus=("CRSF1204YB",), status="In Progress", flag=None):
    return {"id": "MOCK-%s" % i, "status": status, "country": country, "skus": list(skus), "flag": flag}


class Step6(unittest.TestCase):
    def test_wrong_sku_is_hold_candidate_only(self):
        r = p.plan_step6(snap([o(1, skus=["NOPE1"]), o(2), o(3, skus=["ENC4660"])]), CAT)
        self.assertEqual([c["id"] for c in r["hold_candidates"]], ["MOCK-1"])
        self.assertEqual({x["id"] for x in r["ok"]}, {"MOCK-2", "MOCK-3"})
        self.assertEqual(r["moves_executed"], 0)
        self.assertFalse(r["rule_verified"])

    def test_no_catalog_stops(self):
        self.assertEqual(p.plan_step6(snap([o(1)]), {})["status"], "STOP")

    def test_case_difference_is_uncertain_not_accepted(self):
        r = p.plan_step6(snap([o(1, skus=["crsf1204yb"])]), CAT)
        self.assertEqual(r["uncertain"][0]["id"], "MOCK-1")
        self.assertEqual(r["hold_candidates"], [])

    def test_mixed_order_with_one_wrong_sku_is_candidate(self):
        r = p.plan_step6(snap([o(1, skus=["CRSF1204YB", "BAD"])]), CAT)
        self.assertEqual(r["hold_candidates"][0]["wrong_skus"], ["BAD"])

    def test_missing_sku_uncertain(self):
        self.assertEqual(p.plan_step6(snap([o(1, skus=[])]), CAT)["uncertain"][0]["id"], "MOCK-1")

    def test_country_gates(self):
        r = p.plan_step6(snap([o(1, country="Canada", skus=["BAD"]), o(2, country="Atlantis", skus=["BAD"]),
                               o(3, country="France", skus=["BAD"])]), CAT)
        self.assertEqual([c["id"] for c in r["hold_candidates"]], ["MOCK-3"])
        self.assertEqual(r["uncertain"][0]["id"], "MOCK-2")
        self.assertEqual(r["excluded"][0]["id"], "MOCK-1")

    def test_other_queue_and_status_never_candidates(self):
        self.assertEqual(p.plan_step6(snap([o(1)], queue="New"), CAT)["status"], "STOP")
        r = p.plan_step6(snap([o(1, skus=["BAD"], status="New")]), CAT)
        self.assertEqual(r["hold_candidates"], [])

    def test_source_filter_required_and_count_drift(self):
        self.assertEqual(p.plan_step6(snap([o(1)], om_source_filter=None), CAT)["status"], "STOP")
        s = snap([o(1)]); s["count"] = 5
        self.assertEqual(p.plan_step6(s, CAT)["status"], "STOP")

    def test_duplicates_uncertain(self):
        r = p.plan_step6(snap([o(1, skus=["BAD"]), o(1, skus=["BAD"])]), CAT)
        self.assertEqual(r["hold_candidates"], [])
        self.assertEqual(r["uncertain"][0]["id"], "MOCK-1")

    def test_unexpected_page(self):
        self.assertEqual(p.plan_step6(snap([o(1)], page_state="login"), CAT)["status"], "STOP")

    def test_refuses_url(self):
        with self.assertRaises(ValueError):
            p.load("https://example.test/x.json")


class Step7(unittest.TestCase):
    def test_exact_only(self):
        r = p.plan_step7([{"id": "MOCK-1", "wrong_skus": ["ENC4660", "ZZZ", "enc4660"]}], CAT)
        s = {x["sku"]: x for x in r["suggestions"]}
        self.assertEqual(s["ENC4660"]["confidence"], "exact")
        self.assertIsNone(s["ZZZ"]["suggestion"])
        self.assertIsNone(s["enc4660"]["suggestion"])   # case variant: no guess
        self.assertEqual(r["corrections_applied"], 0)


def f9(orders, filters=None):
    return snap(orders, queue="In Progress", om_filters=list(filters or p.STEP9_FILTERS))


class Step9(unittest.TestCase):
    def test_filters_are_warehouse_f2f3_and_international(self):
        self.assertEqual(sorted(p.STEP9_FILTERS), ["Shipping Methods: International", "Warehouses: F2&F3"])

    def test_other_destinations_are_candidates_but_disabled(self):
        r = p.plan_step9(f9([o(1, "United Kingdom", flag="Book from UK"), o(2, "Germany", flag="Book from UK"),
                             o(3, "France", flag="Book from DE")]))
        self.assertEqual([x["id"] for x in r["would_flag_to_DE"]], ["MOCK-1", "MOCK-2"])
        self.assertEqual([x["id"] for x in r["keep"]], ["MOCK-3"])
        self.assertFalse(r["enabled"])
        self.assertEqual(r["flag_changes_executed"], 0)

    def test_six_excluded_countries_keep_book_from_uk(self):
        r = p.plan_step9(f9([o(i, c, flag="Book from UK") for i, c in
                             enumerate(("United States", "Canada", "Ireland", "Sweden", "Switzerland", "Malta"))]))
        self.assertEqual(r["would_flag_to_DE"], [])
        self.assertEqual(len(r["keep"]), 6)

    def test_excluded_country_with_other_flag_goes_to_person(self):
        r = p.plan_step9(f9([o(1, "Canada", flag="Book from DE"), o(2, "Malta", flag=None)]))
        self.assertEqual(r["would_flag_to_DE"], [])
        self.assertEqual(len(r["uncertain"]), 2)

    def test_unreadable_or_lookalike_country_goes_to_person(self):
        r = p.plan_step9(f9([o(1, None), o(2, "Republic of Ireland"), o(3, "Atlantis")]))
        self.assertEqual(r["would_flag_to_DE"], [])
        self.assertEqual(len(r["uncertain"]), 3)

    def test_conflicting_country_row_uncertain(self):
        row = o(1, "Germany"); row["country_conflict"] = True
        self.assertEqual(p.plan_step9(f9([row]))["uncertain"][0]["id"], "MOCK-1")

    def test_exact_filters_required(self):
        for bad in (["Countries: United Kingdom", "Shipping Methods: International"],
                    ["Booking Flags: Book from UK", "Shipping Methods: International"],
                    ["Warehouses: F2&F3"], ["Warehouses: F2&F3", "Shipping Methods: Firstclass"], None):
            self.assertEqual(p.plan_step9(snap([o(1)], om_filters=bad))["status"], "STOP")

    def test_the_queue_must_be_in_progress(self):
        for q in ("Hold", "New", None):
            self.assertEqual(p.plan_step9(dict(f9([o(1, "Germany", flag="Book from UK")]), queue=q))["status"], "STOP")

    def test_duplicates(self):
        r = p.plan_step9(f9([o(1, "Germany"), o(1, "Germany")]))
        self.assertEqual(r["would_flag_to_DE"], [])


DEF = "Book from DE"


def f10(orders, filters=None):
    return snap(orders, queue="In Progress", om_filters=list(filters or p.STEP10_FILTERS))


def d(i, country):
    return o(i, country, flag=DEF)


class Step10(unittest.TestCase):
    def test_filters_are_book_from_de_and_international(self):
        self.assertEqual(sorted(p.STEP10_FILTERS), ["Booking Flags: Book from DE", "Shipping Methods: International"])

    def test_each_of_the_seven_countries_is_a_violation_for_manual_review(self):
        names = ("United Kingdom", "United States", "Canada", "Ireland", "Sweden", "Switzerland", "Malta")
        r = p.check_step10(f10([d(i, c) for i, c in enumerate(names)] + [d(99, "Germany"), d(98, "Austria")]))
        self.assertEqual(len(r["violations"]), 7)
        self.assertEqual({v["id"] for v in r["violations"]}, {"MOCK-%d" % i for i in range(7)})
        self.assertTrue(all(v["action"] == "MANUAL REVIEW" for v in r["violations"]))
        self.assertEqual(sorted(r["clean"]), ["MOCK-98", "MOCK-99"])
        self.assertFalse(r["pass"])
        self.assertEqual((r["orders_changed"], r["moves_executed"]), (0, 0))
        self.assertEqual(set(r["manual_review"]), {"MOCK-%d" % i for i in range(7)})

    def test_clean_list_passes(self):
        r = p.check_step10(f10([d(1, "Germany"), d(2, "Deutschland"), d(3, "Austria")]))
        self.assertTrue(r["pass"])
        self.assertEqual(r["manual_review"], [])

    def test_a_violation_is_reported_even_when_others_are_uncertain(self):
        r = p.check_step10(f10([d(1, "Malta"), d(2, "Eire")]))
        self.assertEqual([v["id"] for v in r["violations"]], ["MOCK-1"])
        self.assertEqual([u["id"] for u in r["uncertain"]], ["MOCK-2"])

    def test_unknown_missing_lookalike_or_conflicting_country_is_uncertain_and_blocks_pass(self):
        row = d(5, "Germany")
        row["country_conflict"] = True
        r = p.check_step10(f10([d(1, "Eire"), d(2, None), d(3, "Republic of Ireland"), d(4, "malta"), row]))
        self.assertEqual(len(r["uncertain"]), 5)
        self.assertEqual(r["violations"], [])
        self.assertFalse(r["pass"])

    def test_a_row_whose_flag_is_not_book_from_de_is_uncertain(self):
        r = p.check_step10(f10([o(1, "Germany", flag="Book from UK"), o(2, "Malta", flag=None)]))
        self.assertEqual(len(r["uncertain"]), 2)
        self.assertEqual(r["violations"], [])
        self.assertFalse(r["pass"])

    def test_duplicates_are_uncertain_not_counted_twice(self):
        r = p.check_step10(f10([d(1, "Malta"), d(1, "Malta")]))
        self.assertEqual((r["violations"], len(r["uncertain"])), ([], 1))

    def test_exact_filters_are_required(self):
        for bad in (["Book from DE", "International"], ["Countries: Deutschland", "Shipping Methods: International"],
                    ["Booking Flags: Book from DE"], ["Booking Flags: Book from UK", "Shipping Methods: International"],
                    ["Warehouses: Duisburg warehouse", "Shipping Methods: International"], [], None):
            self.assertEqual(p.check_step10(snap([d(1, "Germany")], om_filters=bad))["status"], "STOP")

    def test_filter_order_does_not_matter(self):
        self.assertTrue(p.check_step10(f10([d(1, "Germany")], filters=list(reversed(p.STEP10_FILTERS))))["pass"])

    def test_unexpected_page_wrong_queue_and_count_drift_stop(self):
        ok = f10([d(1, "Germany")])
        self.assertEqual(p.check_step10(dict(ok, page_state="login"))["status"], "STOP")
        self.assertEqual(p.check_step10(dict(ok, queue="Hold"))["status"], "STOP")
        self.assertEqual(p.check_step10(dict(ok, count=9))["status"], "STOP")

    def test_it_never_reports_itself_as_verified_and_is_only_assist(self):
        r = p.check_step10(f10([d(1, "Germany")]))
        self.assertFalse(r["filters_verified"])
        self.assertFalse(r["rule_verified"])
        self.assertEqual(r["label"], "Assist")

    def test_it_does_not_modify_its_input(self):
        import copy
        snapshot = f10([d(1, "Malta"), d(2, "Germany")])
        before = copy.deepcopy(snapshot)
        p.check_step10(snapshot)
        self.assertEqual(snapshot, before)


class Step11(unittest.TestCase):
    def test_never_automated(self):
        for g in list(p.ROUTES) + ["mystery"]:
            self.assertFalse(p.route_step11(g)["automated"])
        self.assertEqual(p.route_step11("mystery")["status"], "UNKNOWN_GROUP")



# ----- reader + real-structure mock (fabricated; structure verified read-only 2027-01-01)
import phase2_reader as pr


def _row(i, skus, country="Germany", flag="Book from DE", titles=None):
    badges = "".join("<span class='badge ms-2 om-sku bg-dark'> %s </span>" % s for s in skus)
    imgs = "".join("<img class='zoom' title='%s'>" % t for t in (skus if titles is None else titles))
    return ("<li class='row pt-2 pb-2 border-bottom list'><div class='col-4'><a class='small' href='/order/%s'>NO-%s</a>%s</div>"
            "<div>%s</div><div>%s</div>%s</li>" % (i, i, badges, country, country, imgs) +
            "") .replace("</li>", "<span class='list-flags'>%s</span></li>" % flag)


def _page(rows):
    tabs = "".join("<div class='col tap %s fw-bold%s'>%s <span class='badge'>1</span></div>" % (c, " active" if c == "in-progress" else "", n)
                   for n, c in (("New", "new"), ("Queue", "queue"), ("In Progress", "in-progress"), ("Packing", "booking"),
                                ("Hold", "hold"), ("Don't send", "nosend")))
    return "<html><body><div class='row listing-tap'>%s</div><span>Showing %d orders</span><ul>%s</ul></body></html>" % (tabs, len(rows), "".join(rows))


class Reader(unittest.TestCase):
    def test_parses_padded_skus_and_flags_conflicts(self):
        d = pr.parse_orders(_page([_row("9300001", ["CRSF1204YB"]), _row("9300002", ["A", "B"]),
                                   _row("9300003", ["X"], titles=["Y"])]), "In Progress")
        by = {o["id"]: o for o in d["orders"]}
        self.assertEqual(by["9300001"]["skus"], ["CRSF1204YB"])       # padding stripped
        self.assertEqual(by["9300002"]["skus"], ["A", "B"])
        self.assertTrue(by["9300003"]["sku_conflict"])
        self.assertEqual(by["9300001"]["country"], "Germany")

    def test_end_to_end_step6_uncertain_on_conflict(self):
        d = pr.parse_orders(_page([_row("9300001", ["BAD"]), _row("9300003", ["X"], titles=["Y"])]), "In Progress")
        d["om_source_filter"] = "WITHOUT REPLACEMENT"
        r = p.plan_step6(d, CAT)
        self.assertEqual([c["id"] for c in r["hold_candidates"]], ["9300001"])
        self.assertEqual(r["uncertain"][0]["id"], "9300003")

    def test_row_count_mismatch_fails_closed(self):
        with self.assertRaises(Exception):
            pr.parse_orders(_page([_row("9300001", ["A"])]).replace("href='/order/9300001'", "href='/x'"), "In Progress")


class GermanyStock(unittest.TestCase):
    def test_decisions(self):
        g = p.germany_not_sending
        self.assertEqual(g("M", None, False, True)["decision"], "PERSON")
        self.assertEqual(g("M", True, True, True)["decision"], "NO_ACTION")
        self.assertEqual(g("M", True, False, None)["decision"], "PERSON")
        r = g("M", True, False, True)
        self.assertEqual(r["decision"], "CANDIDATE_BOOK_FROM_UK")
        self.assertFalse(r["executed"])


if __name__ == "__main__":
    unittest.main()
