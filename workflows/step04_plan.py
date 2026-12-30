"""Step 4 - Faire orders to Hold: PLANNER (mock only; moves nothing).

Design: workflows/step-04-faire-to-hold.md

Takes a snapshot of the New queue from a LOCAL JSON file and lists which
FAIRE orders WOULD be moved to Hold. It executes no move, clicks nothing,
writes no file, uses no network, and refuses live URLs.

Which Faire orders count (all FAIRE in New, or only the ones a person accepted
today) is UNVERIFIED, so `scope` is a required argument with no default.

Mock shapes (assumptions, not the real OMS schema; see U-3.5 / U-4.4):
  snapshot: {"page_state": "queue", "new_count": N,
             "orders": [{"ref","source","status","country"}]}
  expected: [{"source": "FAIRE", "ref": "..."}]   # person's accepted list (Step 3)
"""
import json
import sys

SOURCE = "FAIRE"   # verified Source option (data-maps/om-filter-ui.md)
STATUS = "New"     # stated in the booking document: accepted Faire orders stay in New

SCOPES = (
    "all_faire_in_new",         # every FAIRE order currently in New
    "expected_list_only",       # only the orders a person accepted (from Step 3)
)


def refuse_if_live(path):
    if "://" in str(path):
        raise ValueError("Refused: Step 4 mock planner accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _stop(reason):
    return {"status": "STOP", "reason": reason, "moves_executed": 0}


def plan(snapshot, scope, expected=None):
    """Pure function: nothing passed in is modified; nothing is executed."""
    if scope not in SCOPES:
        raise ValueError("scope must be chosen by a person from %s" % (SCOPES,))
    if snapshot.get("page_state") != "queue":
        return _stop("unexpected page: %s" % snapshot.get("page_state"))
    if "new_count" not in snapshot:
        return _stop("cannot verify: New count missing")
    orders = snapshot.get("orders", [])
    if snapshot["new_count"] != len(orders):
        return _stop("cannot verify: displayed count %s != rows read %s"
                     % (snapshot["new_count"], len(orders)))
    if scope == "expected_list_only" and expected is None:
        return _stop("expected list required for scope expected_list_only")
    expected = expected or []
    for e in expected:
        if e.get("source") != SOURCE:
            return _stop("unsupported source in expected list: %s" % e.get("source"))

    exp_refs, exp_dupes = [], []
    for e in expected:
        if e["ref"] in exp_refs:
            if e["ref"] not in exp_dupes:
                exp_dupes.append(e["ref"])
        else:
            exp_refs.append(e["ref"])

    # count FAIRE rows per ref to spot duplicate imports
    faire_rows = {}
    for o in orders:
        if o.get("source") == SOURCE:
            faire_rows.setdefault(o.get("ref"), []).append(o)

    to_move, excluded, ambiguous, seen = [], [], [], set()
    for o in orders:
        ref = o.get("ref")
        if o.get("source") != SOURCE:
            excluded.append({"ref": ref, "reason": "source is %s, not FAIRE" % o.get("source")})
        elif o.get("status") != STATUS:
            excluded.append({"ref": ref, "reason": "not in New (%s)" % o.get("status")})
        elif ref in seen:
            continue
        elif len(faire_rows[ref]) > 1:
            seen.add(ref)
            ambiguous.append({"ref": ref, "reason": "duplicate FAIRE rows in OM; person decides"})
        else:
            seen.add(ref)
            if scope == "expected_list_only" and ref not in exp_refs:
                excluded.append({"ref": ref, "reason": "FAIRE in New but not in accepted list"})
            else:
                to_move.append({"ref": ref, "reason": "FAIRE in New"})

    extras = sorted(x["ref"] for x in excluded if x["reason"].startswith("FAIRE in New but not"))
    not_yet, wrong_status = [], []
    if scope == "expected_list_only":
        amb_refs = {a["ref"] for a in ambiguous}
        for r in exp_refs:
            if r in amb_refs:
                continue
            rows = faire_rows.get(r, [])
            if not rows:
                not_yet.append(r)            # absent from the OM entirely: still syncing
            elif not any(x.get("status") == STATUS for x in rows):
                wrong_status.append(r)       # present, but not in New: a person must look

    held_back = []
    if not_yet:
        # Document says move AFTER sync. Until every accepted order has synced, withhold the plan.
        # (Design choice, UNVERIFIED: see U-4.5.)
        held_back, to_move = to_move, []
    if wrong_status or ambiguous or extras:
        overall = "REVIEW"
    elif not_yet:
        overall = "WAIT"
    elif to_move:
        overall = "READY_TO_PLAN"
    else:
        overall = "NOTHING_TO_MOVE"

    return {
        "status": "OK", "scope": scope, "scope_verified": False, "overall": overall,
        "to_move": to_move, "held_back_until_synced": held_back, "not_yet_synced": not_yet,
        "wrong_status": wrong_status, "ambiguous": ambiguous, "excluded": excluded, "extra": extras,
        "expected_duplicates": exp_dupes, "moves_executed": 0,
    }


def format_report(name, r):
    if r["status"] == "STOP":
        return "[%s] STOP - %s (moves executed: 0)" % (name, r["reason"])
    lines = ["[%s] %s | scope=%s (UNVERIFIED) | would move: %d | ambiguous: %d | excluded: %d | moves executed: 0"
             % (name, r["overall"], r["scope"], len(r["to_move"]), len(r["ambiguous"]), len(r["excluded"]))]
    for key, label in (("to_move", "MOVE"), ("held_back_until_synced", "HELD-BACK"),
                       ("ambiguous", "AMBIGUOUS"), ("excluded", "EXCLUDED")):
        for o in r[key]:
            lines.append("  %-9s %s - %s" % (label, o["ref"], o.get("reason", "synced; waiting for the rest")))
    if r["not_yet_synced"]:
        lines.append("  NOT YET SYNCED (absent from OM): " + ", ".join(r["not_yet_synced"]))
    if r["wrong_status"]:
        lines.append("  ACCEPTED BUT NOT IN NEW (review): " + ", ".join(r["wrong_status"]))
    if r["expected_duplicates"]:
        lines.append("  Duplicate in accepted list: " + ", ".join(r["expected_duplicates"]))
    return "\n".join(lines)


def main(argv):
    if len(argv) != 3 or argv[2] not in SCOPES:
        print("usage: step04_plan.py <local mock json> <scope: %s>" % " | ".join(SCOPES))
        return 2
    try:
        cases = load_cases(argv[1])
    except ValueError as e:
        print(e)
        return 2
    for name, c in cases.items():
        print(format_report(name, plan(c["snapshot"], argv[2], c.get("expected"))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
