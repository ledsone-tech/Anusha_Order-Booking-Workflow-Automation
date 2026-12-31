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
from datetime import datetime

SOURCE = "AVASAM"        # verified Source option (data-maps/om-filter-ui.md)
STATUS = "In Progress"   # stated in the booking document: the uploaded file lands in In Progress
# Lakshi's confirmed rule: move the current upload's AVASAM orders to Hold from the queue they are VERIFIED to be in.
# Only the two queues where the Move dialog was verified to offer Hold for pending orders are accepted; Queue, Packing,
# Don't send and Dispatched still go to a person.
MOVABLE_FROM = ("In Progress", "New")


MAX_SNAPSHOT_AGE_SECONDS = 120   # staff work in the same queues; an old list is not trusted


def _stale_problem(snapshot, now):
    """`now` is a datetime given by the caller. None = offline/mock run: age is NOT checked."""
    if now is None:
        return None
    raw = snapshot.get("captured_at")
    if not raw:
        return "cannot verify: snapshot has no captured_at, so its age is unknown"
    try:
        age = (now - datetime.fromisoformat(raw)).total_seconds()
    except (ValueError, TypeError):
        return "cannot verify: captured_at unreadable or in a different timezone"
    if age < 0:
        return "cannot verify: captured_at is in the future"
    if age > MAX_SNAPSHOT_AGE_SECONDS:
        return "snapshot is %d s old (max %d s); re-read the list" % (age, MAX_SNAPSHOT_AGE_SECONDS)
    return None


def _count_problem(count, rows_read, page_limit):
    """Return a STOP reason if the list cannot be trusted, else None.
    The OM page shows at most `page_limit` rows (seen live: badge 52, "Showing 50"),
    so a full page with a bigger count means the list is incomplete."""
    if count == rows_read:
        return None
    if page_limit is not None and rows_read >= page_limit and count > rows_read:
        return ("list truncated: page shows %s of %s orders; narrow the filter until it fits one page"
                % (rows_read, count))
    return "cannot verify: displayed count %s != rows read %s" % (count, rows_read)


def _in_source(order, snapshot):
    """True if the order counts as SOURCE. The OM row shows the marketplace, not the Source
    filter value, so a list captured WITH the OM Source filter applied declares it in
    `om_source_filter` and that filter decides. The declaration is person-attested and
    UNVERIFIED. Without it, the row's own `source` field must match."""
    if snapshot.get("om_source_filter") == SOURCE:
        return True
    return order.get("source") == SOURCE


def _activation_problem(activation):
    """None = guard off (offline run) or valid. Fail closed on anything half-formed.
    activation = {"activated_at": ISO time, "baseline_refs": [every order that existed then],
                  "handled_refs": [orders already handled] (optional)}"""
    if activation is None:
        return None
    try:
        datetime.fromisoformat(activation["activated_at"])
    except (KeyError, TypeError, ValueError):
        return "activation.activated_at missing or unreadable"
    base = activation.get("baseline_refs")
    if not isinstance(base, list) or not base:
        return "activation.baseline_refs missing or empty: cannot tell existing orders from new ones"
    mx = activation.get("max_id")
    if mx is not None and (not isinstance(mx, int) or isinstance(mx, bool) or mx < 0):
        return "activation.max_id must be a whole number"
    return None


def _arrival(order, key, activation):
    """('new' | 'historical' | 'unverified', reason). Only an order that is NOT in the activation
    baseline AND was created in the OM at or after activation counts as 'new'. `created_at` is the
    OM "Created At" field (not the order date shown in the list, which is the marketplace order time)."""
    if activation is None:
        return "new", "arrival guard off"
    ref = order.get(key)
    if ref in activation["baseline_refs"] or ref in activation.get("handled_refs", []):
        return "historical", "existed at activation or already handled"
    mx = activation.get("max_id")
    if mx is not None and isinstance(ref, str) and ref.isdigit() and int(ref) <= mx:
        return "historical", "id at or below the highest id at activation"
    raw = order.get("created_at")
    if not raw:
        return "unverified", "not in the baseline but no created_at to confirm it arrived after activation"
    try:
        late = datetime.fromisoformat(raw) >= datetime.fromisoformat(activation["activated_at"])
    except (ValueError, TypeError):
        return "unverified", "created_at unreadable or in a different timezone"
    if not late:
        return "unverified", "not in the baseline but created before activation: the baseline may be incomplete"
    return "new", "created after activation and not in the baseline"


def refuse_if_live(path):
    if "://" in str(path):
        raise ValueError("Refused: Step 5 mock planner accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _stop(reason):
    return {"status": "STOP", "reason": reason, "moves_executed": 0}


def plan(snapshot, now=None):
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
    problem = _count_problem(snapshot["queue_count"], len(orders), snapshot.get("page_limit"))
    if problem:
        return _stop(problem)
    if not snapshot.get("uploaded_refs"):
        return _stop("cannot verify: list of uploaded Avasam refs missing; scope unknown")
    uploaded = set(snapshot["uploaded_refs"])

    declared = snapshot.get("om_source_filter")
    if declared is not None and declared != SOURCE:
        return _stop("list was filtered by Source %s, not %s" % (declared, SOURCE))
    problem = _stale_problem(snapshot, now)
    if problem:
        return _stop(problem)

    activation = snapshot.get("activation")
    problem = _activation_problem(activation)
    if problem:
        return _stop(problem)

    rows = {}
    for o in orders:
        if _in_source(o, snapshot):
            rows.setdefault(o.get("ref"), []).append(o)

    to_move, excluded, ambiguous, review, seen = [], [], [], [], set()
    for o in orders:
        ref = o.get("ref")
        kind, why = _arrival(o, "ref", activation)
        if not _in_source(o, snapshot):
            excluded.append({"ref": ref, "reason": "source is %s, not AVASAM" % o.get("source")})
        elif ref not in uploaded:
            # Not in this upload: out of scope, never moved (scope per Lakshi).
            excluded.append({"ref": ref, "reason": "AVASAM but not in this upload"})
        elif ref in seen:
            continue
        elif kind == "historical":
            seen.add(ref)
            excluded.append({"ref": ref, "reason": "historical: " + why})
        elif kind == "unverified":
            seen.add(ref)
            review.append({"ref": ref, "reason": "arrival not confirmed: " + why})
        elif len(rows[ref]) > 1:
            seen.add(ref)
            ambiguous.append({"ref": ref, "reason": "duplicate AVASAM rows in OM; person decides"})
        elif o.get("status") in MOVABLE_FROM:
            seen.add(ref)
            to_move.append({"ref": ref, "from_status": o["status"], "reason": "uploaded AVASAM in %s (verified queue)" % o["status"]})
        elif o.get("status") == "Hold":
            seen.add(ref)
            excluded.append({"ref": ref, "reason": "already in Hold"})
        else:
            seen.add(ref)
            review.append({"ref": ref, "reason": "uploaded AVASAM in %s, not a queue it may be moved from; person decides" % o.get("status")})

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
            "excluded": excluded, "moves_executed": 0,
            "age_checked": now is not None,
            "arrival_guard": "ON" if activation else "OFF",
            "live_ready": activation is not None and now is not None}


def reread_check(to_move, fresh_orders, key="ref", expected_status="In Progress"):
    """Run just before pressing Move, on a FRESH read of the list: every planned order must
    still appear exactly once, in the expected status. Returns problems (empty = still safe).
    Orders that arrived since the plan are ignored. Any other change: stop and re-plan."""
    problems = []
    for m in to_move:
        rows = [o for o in fresh_orders if o.get(key) == m[key]]
        if not rows:
            problems.append({key: m[key], "problem": "no longer in the list (someone moved or changed it)"})
        elif len(rows) > 1:
            problems.append({key: m[key], "problem": "now appears more than once"})
        elif rows[0].get("status") != m.get("from_status", expected_status):
            problems.append({key: m[key], "problem": "status is now %s" % rows[0].get("status")})
    return problems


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
    if r.get("arrival_guard") != "ON":
        lines.append("  NOTE: arrival guard OFF: this plan is NOT limited to orders that arrived after activation; never for live use")
    if not r.get("age_checked"):
        lines.append("  NOTE: snapshot age NOT checked (offline run); live use must pass `now`")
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
