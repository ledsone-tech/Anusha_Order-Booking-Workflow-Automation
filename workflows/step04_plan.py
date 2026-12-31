"""Step 4 - Faire orders to Hold: PLANNER (mock only; moves nothing).

Design: workflows/step-04-faire-to-hold.md

Takes a snapshot of the New queue from a LOCAL JSON file and lists which
FAIRE orders WOULD be moved to Hold. It executes no move, clicks nothing,
writes no file, uses no network, and refuses live URLs.

Scope follows the document: only the order(s) a person ACCEPTED in Faire, after they
have synced. The scope "all_faire_in_new" is NOT in the document and is REFUSED (fail
closed: plan() returns STOP, no plan is produced). `scope` has no default.

Mock shapes (assumptions, not the real OMS schema; see U-3.5 / U-4.4):
  snapshot: {"page_state": "queue", "new_count": N,
             "orders": [{"ref","source","status","country"}]}
  expected: [{"source": "FAIRE", "ref": "..."}]   # person's accepted list (Step 3)
"""
import json
import sys
from datetime import datetime

SOURCE = "FAIRE"   # verified Source option (data-maps/om-filter-ui.md)
STATUS = "New"     # stated in the booking document: accepted Faire orders stay in New

SCOPES = ("expected_list_only",)   # only the orders a person accepted in Faire (from Step 3)
REFUSED_SCOPES = ("all_faire_in_new",)   # not in the document: never planned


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
        raise ValueError("Refused: Step 4 mock planner accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _stop(reason):
    return {"status": "STOP", "reason": reason, "moves_executed": 0}


def plan(snapshot, scope, expected=None, now=None):
    """Pure function: nothing passed in is modified; nothing is executed."""
    if scope in REFUSED_SCOPES:
        return _stop("scope %s refused: the document moves only the orders accepted in Faire" % scope)
    if scope not in SCOPES:
        raise ValueError("scope must be chosen by a person from %s" % (SCOPES,))
    if snapshot.get("page_state") != "queue":
        return _stop("unexpected page: %s" % snapshot.get("page_state"))
    if "new_count" not in snapshot:
        return _stop("cannot verify: New count missing")
    orders = snapshot.get("orders", [])
    problem = _count_problem(snapshot["new_count"], len(orders), snapshot.get("page_limit"))
    if problem:
        return _stop(problem)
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
        if _in_source(o, snapshot):
            faire_rows.setdefault(o.get("ref"), []).append(o)

    to_move, excluded, ambiguous, seen = [], [], [], set()
    for o in orders:
        ref = o.get("ref")
        kind, why = _arrival(o, "ref", activation)
        if not _in_source(o, snapshot):
            excluded.append({"ref": ref, "reason": "source is %s, not FAIRE" % o.get("source")})
        elif o.get("status") != STATUS:
            excluded.append({"ref": ref, "reason": "not in New (%s)" % o.get("status")})
        elif ref in seen:
            continue
        elif kind == "historical":
            seen.add(ref)
            excluded.append({"ref": ref, "reason": "historical: " + why})
        elif kind == "unverified":
            seen.add(ref)
            ambiguous.append({"ref": ref, "reason": "arrival not confirmed: " + why})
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
        "expected_duplicates": exp_dupes, "moves_executed": 0, "age_checked": now is not None,
        "arrival_guard": "ON" if activation else "OFF",
        "live_ready": activation is not None and now is not None,

    }


def reread_check(to_move, fresh_orders, key="ref", expected_status="New"):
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
        elif rows[0].get("status") != expected_status:
            problems.append({key: m[key], "problem": "status is now %s" % rows[0].get("status")})
    return problems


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
    if r.get("arrival_guard") != "ON":
        lines.append("  NOTE: arrival guard OFF: this plan is NOT limited to orders that arrived after activation; never for live use")
    if not r.get("age_checked"):
        lines.append("  NOTE: snapshot age NOT checked (offline run); live use must pass `now`")
    return "\n".join(lines)


def main(argv):
    if len(argv) == 3 and argv[2] in REFUSED_SCOPES:
        print("Refused: scope %s is not in the document (accepted Faire orders only)" % argv[2])
        return 2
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
