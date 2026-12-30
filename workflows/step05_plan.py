"""Step 5 - Avasam orders to Hold: PLANNER (mock only; moves nothing).

Design: workflows/step-05-avasam-to-hold.md

Takes a snapshot of the In Progress queue from a LOCAL JSON file and lists which
AVASAM orders WOULD be moved to Hold. It executes no move, clicks nothing,
writes no file, uses no network, and refuses live URLs.

Mock shape (an assumption, not the real OMS schema; see U-5.3):
  snapshot: {"page_state": "queue", "queue_count": N, "uploaded_refs": [refs from this upload],
             "orders": [{"ref","source","status","country"}]}
"""
import json
import sys

SOURCE = "AVASAM"        # verified Source option (data-maps/om-filter-ui.md)
STATUS = "In Progress"   # stated in the booking document: the uploaded file lands in In Progress


def refuse_if_live(path):
    if "://" in str(path):
        raise ValueError("Refused: Step 5 mock planner accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _stop(reason):
    return {"status": "STOP", "reason": reason, "moves_executed": 0}


def plan(snapshot):
    """Pure function: nothing passed in is modified; nothing is executed.

    Scope (approved by Lakshi): only AVASAM orders from THIS upload. The upload's
    references come from the snapshot ("uploaded_refs", typed or exported by a person).
    If they are missing the scope is unknown, so the planner stops (no guessing).
    """
    if snapshot.get("page_state") != "queue":
        return _stop("unexpected page: %s" % snapshot.get("page_state"))
    if "queue_count" not in snapshot:
        return _stop("cannot verify: queue count missing")
    orders = snapshot.get("orders", [])
    if snapshot["queue_count"] != len(orders):
        return _stop("cannot verify: displayed count %s != rows read %s"
                     % (snapshot["queue_count"], len(orders)))
    if not snapshot.get("uploaded_refs"):
        return _stop("cannot verify: list of uploaded Avasam refs missing; scope unknown")
    uploaded = set(snapshot["uploaded_refs"])

    rows = {}
    for o in orders:
        if o.get("source") == SOURCE:
            rows.setdefault(o.get("ref"), []).append(o)

    to_move, excluded, ambiguous, review, seen = [], [], [], [], set()
    for o in orders:
        ref = o.get("ref")
        if o.get("source") != SOURCE:
            excluded.append({"ref": ref, "reason": "source is %s, not AVASAM" % o.get("source")})
        elif ref not in uploaded:
            # Not in this upload: out of scope, never moved (scope per Lakshi).
            excluded.append({"ref": ref, "reason": "AVASAM but not in this upload"})
        elif ref in seen:
            continue
        elif len(rows[ref]) > 1:
            seen.add(ref)
            ambiguous.append({"ref": ref, "reason": "duplicate AVASAM rows in OM; person decides"})
        elif o.get("status") == STATUS:
            seen.add(ref)
            to_move.append({"ref": ref, "reason": "uploaded AVASAM in In Progress"})
        elif o.get("status") == "Hold":
            seen.add(ref)
            excluded.append({"ref": ref, "reason": "already in Hold"})
        else:
            seen.add(ref)
            review.append({"ref": ref, "reason": "uploaded AVASAM in %s, not In Progress; person decides" % o.get("status")})

    not_yet = sorted(r for r in uploaded if r not in rows)
    held = []
    if not_yet:
        # Upload not fully visible in the OM yet: withhold the plan (design choice, see U-5.4).
        overall = "WAIT"
        held = [dict(m, reason="held back: upload not fully in OM") for m in to_move]
        to_move = []
    elif ambiguous or review:
        overall = "REVIEW"
    elif to_move:
        overall = "READY_TO_PLAN"
    else:
        overall = "NOTHING_TO_MOVE"

    return {"status": "OK", "overall": overall, "to_move": to_move, "held_back": held,
            "not_yet_in_om": not_yet, "ambiguous": ambiguous, "review": review,
            "excluded": excluded, "moves_executed": 0}


def format_report(name, r):
    if r["status"] == "STOP":
        return "[%s] STOP - %s (moves executed: 0)" % (name, r["reason"])
    lines = ["[%s] %s | would move: %d | ambiguous: %d | review: %d | excluded: %d | moves executed: 0"
             % (name, r["overall"], len(r["to_move"]), len(r["ambiguous"]), len(r["review"]), len(r["excluded"]))]
    for key, label in (("to_move", "MOVE"), ("held_back", "HELD-BACK"), ("ambiguous", "AMBIGUOUS"),
                       ("review", "REVIEW"), ("excluded", "EXCLUDED")):
        for o in r[key]:
            lines.append("  %-9s %s - %s" % (label, o["ref"], o["reason"]))
    if r["not_yet_in_om"]:
        lines.append("  NOT YET IN OM: " + ", ".join(r["not_yet_in_om"]))
    return "\n".join(lines)


def main(argv):
    if len(argv) != 2:
        print("usage: step05_plan.py <local mock json>")
        return 2
    try:
        cases = load_cases(argv[1])
    except ValueError as e:
        print(e)
        return 2
    for name, c in cases.items():
        print(format_report(name, plan(c["snapshot"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
