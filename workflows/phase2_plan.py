"""Phase 2 (Steps 6-11) PLANNERS: SKU and country verification. Mock/local only.

Design: workflows/step-06-11-sku-country.md
Pure functions over a LOCAL snapshot. They execute nothing, write nothing, call no network, refuse URLs.
Every plan is advisory: the only "action" it can name is a CANDIDATE for a person; moves_executed is always 0.
Anything not provably matched is UNCERTAIN and goes to a person. No fuzzy matching of SKUs or countries.

Snapshot shape (mock assumption, not the real OM schema):
  {"page_state","queue","count","orders":[{"id","status","country","source","flag","skus":[...]}]}
Catalog shape (from the OM Products page / Combo Products page, see Step 7 screenshot in 1st Booking.docx):
  {"products": ["SKU",...], "combos": {"ENC4660": "CRSF1204YB+PHSH2PBRYB4PK+..."}}
Reuses Phase 1 country tables (step02_plan) so the two phases cannot disagree about country names.
"""
import json
import sys

import step02_plan as p1   # read-only reuse: COUNTRIES, COUNTRY_ALIASES, MARKETS, SOURCE

MOVES_EXECUTED = 0
PHASE2_COUNTRIES = set(p1.COUNTRIES)

# Steps 9/10 exception list (document: US, Canada, Ireland, Sweden, Switzerland, Malta; Step 10 adds UK).
# Spellings are explicit; an unlisted spelling is NEVER treated as "not an exception" (see classify_country).
EXCEPTION_ALIASES = {
    "US": ("United States", "USA", "US", "United States of America"),
    "CA": ("Canada",),
    "IE": ("Ireland",),
    "SE": ("Sweden",),
    "CH": ("Switzerland",),
    "MT": ("Malta",),
}
_EXC_LOOKUP = {name: code for code, names in EXCEPTION_ALIASES.items() for name in names}
# Countries positively known to be OUTSIDE the exception list (a flag change to DE is then documented).
# Deliberately explicit: an unknown spelling must not be changed by guess.
KNOWN_NON_EXCEPTION = {
    "Germany", "Deutschland", "France", "France métropolitaine", "Netherlands", "Belgium", "Austria",
    "Italy", "Spain", "Portugal", "Poland", "Denmark", "Norway", "Finland", "Luxembourg", "Czechia",
    "Australia", "New Zealand", "Japan",
}
UK_NAMES = {"United Kingdom", "UK", "Great Britain"}
DE_NAMES = {"Germany", "Deutschland"}


def refuse_if_live(path):
    if "://" in str(path):
        raise ValueError("Refused: Phase 2 planners accept local files only (no URLs).")


def load(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def norm_country(name):
    """Exact-name normalisation only. Returns (kind, code). kind: 'market' | 'exception' | 'uk' | 'known' | 'unknown'."""
    if not isinstance(name, str) or not name.strip():
        return "unknown", None
    n = name.strip()
    if n in UK_NAMES:
        return "uk", "UK"
    canon = p1.COUNTRY_ALIASES.get(n, n)
    if canon in PHASE2_COUNTRIES:
        return "market", canon
    if n in _EXC_LOOKUP:
        return "exception", _EXC_LOOKUP[n]
    if n in KNOWN_NON_EXCEPTION:
        return "known", n
    return "unknown", n          # includes look-alikes such as "Republic of Ireland": person decides


def _stop(reason):
    return {"status": "STOP", "reason": reason, "moves_executed": MOVES_EXECUTED}


def _precheck(snapshot, queue, source_filtered_ok=True):
    if snapshot.get("page_state", "queue") != "queue":
        return _stop("unexpected page: %s" % snapshot.get("page_state"))
    if snapshot.get("queue") != queue:
        return _stop("snapshot is queue %r, expected %r" % (snapshot.get("queue"), queue))
    orders = snapshot.get("orders")
    if not isinstance(orders, list) or "count" not in snapshot:
        return _stop("cannot verify: orders or count missing")
    if snapshot["count"] != len(orders):
        return _stop("count drift: page says %s, read %d rows" % (snapshot["count"], len(orders)))
    ids = [o.get("id") for o in orders]
    if any(i is None for i in ids):
        return _stop("a row has no id")
    return None


def _dedupe(orders):
    counts = {}
    for o in orders:
        counts[o["id"]] = counts.get(o["id"], 0) + 1
    dup = sorted(i for i, c in counts.items() if c > 1)
    return dup, [o for o in orders if counts[o["id"]] == 1]


# ----------------------------------------------------------------------------- Step 7 helper
def resolve_sku(sku, catalog):
    """-> (state, detail). state: 'product' | 'combo' | 'unknown' | 'uncertain'.
    Exact string match only. A match that differs only by case/whitespace is 'uncertain', never accepted."""
    if not isinstance(sku, str) or not sku:
        return "uncertain", "empty SKU"
    products, combos = set(catalog.get("products", [])), catalog.get("combos", {})
    if sku in products:
        return "product", sku
    if sku in combos:
        return "combo", combos[sku]
    loose = sku.strip().casefold()
    near = sorted({s for s in list(products) + list(combos) if s.strip().casefold() == loose})
    if near:
        return "uncertain", "differs only by case/whitespace from %s" % near
    return "unknown", None


def _catalog_problem(catalog):
    if not isinstance(catalog, dict) or not (catalog.get("products") or catalog.get("combos")):
        return "no SKU catalog supplied: 'wrong SKU' cannot be decided"
    return None


# ----------------------------------------------------------------------------- Step 6
def plan_step6(snapshot, catalog):
    """In Progress, UK/DE/FR/NL, WITHOUT REPLACEMENT: orders whose SKU is not in the catalog -> Hold CANDIDATES.
    OPEN RULE (U27): the document does not define 'wrong SKU'. Assumption used here, labelled in the output: a SKU is
    wrong only if it is in neither the Products list nor the Combo list. Without a catalog nothing is decided."""
    bad = _precheck(snapshot, "In Progress")
    if bad:
        return bad
    if snapshot.get("om_source_filter") != p1.SOURCE:
        return _stop("list was not filtered by Source %s" % p1.SOURCE)
    problem = _catalog_problem(catalog)
    if problem:
        return _stop(problem)
    dup, orders = _dedupe(snapshot["orders"])
    out = {"hold_candidates": [], "ok": [], "excluded": [], "uncertain": [{"id": i, "reason": "duplicate rows"} for i in dup]}
    for o in orders:
        kind, _ = norm_country(o.get("country"))
        if o.get("status") != "In Progress":
            out["excluded"].append({"id": o["id"], "reason": "not In Progress (%s)" % o.get("status")})
        elif kind != "market":
            out["excluded" if kind in ("exception", "uk", "known") else "uncertain"].append(
                {"id": o["id"], "reason": "country is not UK/DE/FR/NL (%s)" % o.get("country")})
        else:
            skus = o.get("skus")
            if o.get("sku_conflict") or o.get("country_conflict"):
                out["uncertain"].append({"id": o["id"], "reason": "SKU badge and image title disagree, or country conflicts"})
                continue
            if not skus or not isinstance(skus, list):
                out["uncertain"].append({"id": o["id"], "reason": "no SKU read for this order"})
                continue
            states = [(s, *resolve_sku(s, catalog)) for s in skus]
            if any(st == "uncertain" for _, st, _ in states):
                out["uncertain"].append({"id": o["id"], "reason": "; ".join("%s: %s" % (s, d) for s, st, d in states if st == "uncertain")})
            elif any(st == "unknown" for _, st, _ in states):
                out["hold_candidates"].append({"id": o["id"], "wrong_skus": [s for s, st, _ in states if st == "unknown"]})
            else:
                out["ok"].append({"id": o["id"]})
    out.update({"status": "OK", "moves_executed": MOVES_EXECUTED, "rule": "ASSUMED (U27): wrong = SKU in neither Products nor Combo list",
                "rule_verified": False, "label": "Assist"})
    return out


# ----------------------------------------------------------------------------- Step 7
def plan_step7(wrong_orders, catalog):
    """Suggestion for a person per wrong SKU: the exact combo/product lookup. Never auto-corrects, never fuzzy.
    wrong_orders: [{"id","wrong_skus":[...]}] (e.g. Step 6 hold_candidates)."""
    problem = _catalog_problem(catalog)
    if problem:
        return _stop(problem)
    res = []
    for o in wrong_orders:
        for s in o.get("wrong_skus", []):
            st, detail = resolve_sku(s, catalog)
            if st == "combo":
                res.append({"id": o["id"], "sku": s, "suggestion": "SKU is a combo of %s" % detail, "confidence": "exact"})
            elif st == "product":
                res.append({"id": o["id"], "sku": s, "suggestion": "SKU exists as a product", "confidence": "exact"})
            else:
                res.append({"id": o["id"], "sku": s, "suggestion": None, "confidence": "none",
                            "reason": detail or "not in catalog: a person searches the SKU link"})
    return {"status": "OK", "suggestions": res, "corrections_applied": 0, "moves_executed": MOVES_EXECUTED, "label": "Assist"}


# ----------------------------------------------------------------------------- Step 9
# Rule (user, 2027-01-01): filter Warehouse = F2&F3 AND Shipping Method = International. Orders to US, Canada, Ireland,
# Sweden, Switzerland or Malta KEEP Book from UK. Every other destination country is a candidate for Book from DE.
STEP9_FILTERS = ["Warehouses: F2&F3", "Shipping Methods: International"]   # both read in the OM filter panel
KEEP_FLAG = "Book from UK"


def plan_step9(snapshot):
    """ADVISORY ONLY (enabled=False, no flag is changed). Decision uses each order's own destination country."""
    bad = _precheck(snapshot, "In Progress")
    if bad:
        return bad
    f = snapshot.get("om_filters")
    if not isinstance(f, list) or sorted(f) != sorted(STEP9_FILTERS):
        return _stop("list filters are not exactly %r: %r" % (STEP9_FILTERS, f))
    dup, orders = _dedupe(snapshot["orders"])
    out = {"would_flag_to_DE": [], "keep": [], "uncertain": [{"id": i, "reason": "duplicate rows"} for i in dup]}
    for o in orders:
        kind, code = norm_country(o.get("country"))
        if o.get("country_conflict"):
            out["uncertain"].append({"id": o["id"], "reason": "row shows conflicting countries"})
        elif kind == "unknown":
            out["uncertain"].append({"id": o["id"], "reason": "country %r is missing or not recognised" % o.get("country")})
        elif kind == "exception":
            if o.get("flag") == KEEP_FLAG:
                out["keep"].append({"id": o["id"], "reason": "excluded country %s keeps %s" % (code, KEEP_FLAG)})
            else:
                out["uncertain"].append({"id": o["id"], "reason": "excluded country %s but flag is %r, not %s: a person decides" % (code, o.get("flag"), KEEP_FLAG)})
        elif o.get("flag") == "Book from DE":
            out["keep"].append({"id": o["id"], "reason": "already Book from DE"})
        else:
            out["would_flag_to_DE"].append({"id": o["id"], "country": o.get("country"), "from_flag": o.get("flag")})
    out.update({"status": "OK", "moves_executed": MOVES_EXECUTED, "flag_changes_executed": 0, "enabled": False,
                "needs_confirmation": "live read-only check of the F2&F3 + International list", "label": "Automate (gated, DISABLED)",
                "rule_verified": False})
    return out


# ----------------------------------------------------------------------------- Step 10
# Document: "German International: check that no orders to UK, US, Canada, Ireland, Sweden, Switzerland or Malta are there."
# The document never names the controls. READING (inferred, U35): "German" = Booking Flags: Book from DE (the document says
# "Book from DE filter" for German work in Steps 27 and 44), "International" = Shipping Methods: International (confirmed in
# the OM panel). Both options exist in the panel; that "German" means this flag, not a German warehouse, is NOT confirmed.
STEP10_FILTERS = ["Booking Flags: Book from DE", "Shipping Methods: International"]
STEP10_GERMAN_FLAG = "Book from DE"
FORBIDDEN_IN_DE_INTERNATIONAL = {"UK", "US", "CA", "IE", "SE", "CH", "MT"}


def check_step10(snapshot):
    """Report-only. Orders going to UK/US/Canada/Ireland/Sweden/Switzerland/Malta in the German International list are
    VIOLATIONS marked for MANUAL REVIEW; nothing is changed and no corrective action is taken (U29). Anything the code cannot
    read with certainty (unknown or conflicting country, a row whose flag is not Book from DE, duplicates) is UNCERTAIN and
    also goes to a person. `pass` is True only when every row was read with certainty and none is a violation."""
    bad = _precheck(snapshot, "In Progress")
    if bad:
        return bad
    f = snapshot.get("om_filters")
    if not isinstance(f, list) or sorted(f) != sorted(STEP10_FILTERS):
        return _stop("list filters are not exactly %r: %r" % (STEP10_FILTERS, f))
    dup, orders = _dedupe(snapshot["orders"])
    violations, uncertain, clean = [], [{"id": i, "reason": "duplicate rows"} for i in dup], []
    for o in orders:
        kind, code = norm_country(o.get("country"))
        if o.get("country_conflict"):
            uncertain.append({"id": o["id"], "reason": "row shows conflicting countries"})
        elif kind == "unknown":
            uncertain.append({"id": o["id"], "reason": "country not recognised: %r" % o.get("country")})
        elif o.get("flag") != STEP10_GERMAN_FLAG:
            uncertain.append({"id": o["id"], "reason": "row flag is %r, not %s: the list does not match the filter" % (o.get("flag"), STEP10_GERMAN_FLAG)})
        elif code in FORBIDDEN_IN_DE_INTERNATIONAL:
            violations.append({"id": o["id"], "country": o.get("country"), "action": "MANUAL REVIEW"})
        else:
            clean.append(o["id"])
    return {"status": "OK", "violations": violations, "uncertain": uncertain, "clean": clean,
            "manual_review": [v["id"] for v in violations] + [u["id"] for u in uncertain],
            "pass": not violations and not uncertain, "orders_changed": 0, "moves_executed": MOVES_EXECUTED,
            "filters_verified": False, "filters_note": "German = Book from DE is inferred, not confirmed (U35)",
            "rule_verified": False, "label": "Assist"}


# ----------------------------------------------------------------------------- Step 11
ROUTES = {
    "msg_post": ("Cancel / address change / alternative message", "MANUAL: a person reads and acts; nothing automated"),
    "packlist_label_issue": ("Packlist label issue", "MANUAL order: Hold the order -> change warehouse -> OK (person, in the OM)"),
    "germany_not_sending": ("Germany not sending (no German stock)", "ASSIST: check stock in the OM, then a person books from UK"),
}


def germany_not_sending(order_id, de_stock_known, de_stock_ok, uk_stock_ok):
    """Step 11 'Germany not sending': a person books from UK only if German stock is confirmed absent AND UK stock is
    confirmed present. Stock values come from a person/approved read; unknown -> person. Never performs the booking."""
    if de_stock_known is not True:
        return {"id": order_id, "decision": "PERSON", "reason": "German stock not verified"}
    if de_stock_ok:
        return {"id": order_id, "decision": "NO_ACTION", "reason": "German stock exists"}
    if uk_stock_ok is True:
        return {"id": order_id, "decision": "CANDIDATE_BOOK_FROM_UK", "reason": "no German stock, UK stock present", "executed": False}
    return {"id": order_id, "decision": "PERSON", "reason": "UK stock absent or unknown"}


def route_step11(group):
    """Routes a Teams/Discord group to the documented handling text. Never performs it. Unknown group -> person."""
    r = ROUTES.get(group)
    if r is None:
        return {"status": "UNKNOWN_GROUP", "handling": "a person decides", "automated": False}
    return {"status": "OK", "topic": r[0], "handling": r[1], "automated": False}


def main(argv):
    if len(argv) != 4 or argv[1] not in ("6", "9", "10"):
        print("usage: phase2_plan.py {6|9|10} SNAPSHOT.json CATALOG.json|-   (local files only; plans only)")
        return 2
    snap = load(argv[2])
    cat = load(argv[3]) if argv[3] != "-" else {}
    r = {"6": lambda: plan_step6(snap, cat), "9": lambda: plan_step9(snap), "10": lambda: check_step10(snap)}[argv[1]]()
    print(json.dumps(r, indent=2, ensure_ascii=False))
    return 0 if r.get("status") == "OK" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
