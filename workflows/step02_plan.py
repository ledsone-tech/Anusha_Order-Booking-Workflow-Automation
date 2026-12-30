"""Step 2 - New to Hold PLANNER (mock only, plans nothing live, moves nothing).

Design: workflows/step-02-new-to-hold.md
Takes a list of New orders from a LOCAL JSON file and returns which orders
WOULD be moved to Hold. It executes no move, writes no file, makes no network
call, and refuses live URLs.

How Booking Flag, Country and Source combine in the real OM is UNVERIFIED.
The mode is therefore a required argument that a person must choose; there is
no default. Both modes below are candidates for testing only.

Mock order shape (an assumption, not the real OMS schema):
  {"id","status","country","flag","source"}
Labels follow data-maps/om-filter-ui.md.
"""
import json
import sys
from datetime import datetime

# Lakshi's instruction: Booking Flags and Countries (DE/FR/NL/UK) + WITHOUT REPLACEMENT.
MARKETS = {  # booking flag label -> country label
    "Book from DE": "Deutschland",
    "Book from FR": "France métropolitaine",
    "Book from NL": "Netherlands",
    "Book from UK": "United Kingdom",
}
COUNTRIES = set(MARKETS.values())
# Country names as the OM ROWS display them (seen live in L1/L2: "Germany", "France") differ from
# the filter-chip labels ("Deutschland", "France métropolitaine"; those two chips returned 0 orders).
# A captured row may carry either spelling. Whether "France" equals "France métropolitaine" is UNVERIFIED.
COUNTRY_ALIASES = {"Germany": "Deutschland", "France": "France métropolitaine"}
FLAGS = set(MARKETS)
SOURCE = "WITHOUT REPLACEMENT"

# UNVERIFIED candidates. Whether both groups (Booking Flag, Country) are required,
# and how they combine, is not known. WITHOUT REPLACEMENT is required in all modes
# (stated in the instruction). A person must choose the mode.
MODES = (
    "flag_only_and_source",
    "country_only_and_source",
    "flag_and_country_and_source",
    "flag_or_country_and_source",
)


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


def refuse_if_live(path):
    if "://" in str(path):
        raise ValueError("Refused: Step 2 mock planner accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _classify(order, mode, source_filtered=False):
    """Return (bucket, reason). bucket in {move, excluded, ambiguous}."""
    if order.get("status") != "New":
        return "excluded", "not in New (%s)" % order.get("status")
    if not (source_filtered or order.get("source") == SOURCE):
        return "excluded", "source is not WITHOUT REPLACEMENT"
    flag_ok = order.get("flag") in FLAGS
    country = COUNTRY_ALIASES.get(order.get("country"), order.get("country"))
    country_ok = country in COUNTRIES
    # Conservative safety choice (not a verified OM rule): if flag and country point to
    # different markets, a person decides, in every mode.
    if flag_ok and country_ok and MARKETS[order["flag"]] != country:
        return "ambiguous", "flag and country point to different markets"
    if mode == "flag_only_and_source":
        hit, why = flag_ok, "booking flag"
    elif mode == "country_only_and_source":
        hit, why = country_ok, "country"
    elif mode == "flag_and_country_and_source":
        hit, why = flag_ok and country_ok, "booking flag and country (both)"
    else:  # flag_or_country_and_source
        hit, why = flag_ok or country_ok, "booking flag or country"
    if hit:
        return "move", "%s matches" % why
    return "excluded", "%s does not match (flag=%s, country=%s)" % (why, flag_ok, country_ok)


def plan(snapshot, mode, now=None):
    """Pure function: nothing in `snapshot` is modified; nothing is executed.
    `now`: datetime from the caller to enforce snapshot age (None = offline run, age NOT checked)."""
    if mode not in MODES:
        raise ValueError("mode must be chosen by a person from %s" % (MODES,))
    if snapshot.get("page_state", "queue") != "queue":
        return {"status": "STOP", "reason": "unexpected page: %s" % snapshot.get("page_state"),
                "moves_executed": 0}
    orders = snapshot.get("orders", [])
    if "new_count" not in snapshot:
        return {"status": "STOP", "reason": "cannot verify: New count missing", "moves_executed": 0}
    problem = _count_problem(snapshot["new_count"], len(orders), snapshot.get("page_limit"))
    if problem:
        return {"status": "STOP", "reason": problem, "moves_executed": 0}
    declared = snapshot.get("om_source_filter")
    if declared is not None and declared != SOURCE:
        return {"status": "STOP", "moves_executed": 0,
                "reason": "list was filtered by Source %s, not %s" % (declared, SOURCE)}
    problem = _stale_problem(snapshot, now)
    if problem:
        return {"status": "STOP", "reason": problem, "moves_executed": 0}
    source_filtered = declared == SOURCE

    id_counts = {}
    for o in orders:
        id_counts[o["id"]] = id_counts.get(o["id"], 0) + 1

    seen, duplicates = set(), []
    out = {"to_move": [], "excluded": [], "ambiguous": []}
    for o in orders:
        if o["id"] in seen:
            continue
        seen.add(o["id"])
        if id_counts[o["id"]] > 1:
            # Same id twice: never moved, as in Steps 4 and 5. A person decides.
            duplicates.append(o["id"])
            out["ambiguous"].append({"id": o["id"], "reason": "duplicate rows in OM; person decides"})
            continue
        bucket, reason = _classify(o, mode, source_filtered)
        key = {"move": "to_move", "excluded": "excluded", "ambiguous": "ambiguous"}[bucket]
        out[key].append({"id": o["id"], "reason": reason})
    out.update({"status": "OK", "mode": mode, "mode_verified": False,
                "duplicates": duplicates, "moves_executed": 0, "age_checked": now is not None,
                "source_basis": "OM filter declared (UNVERIFIED)" if source_filtered else "row source field"})
    return out




def reread_check(to_move, fresh_orders, key="id", expected_status="New"):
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
    lines = ["[%s] mode=%s (UNVERIFIED) | would move: %d | ambiguous: %d | excluded: %d | moves executed: 0"
             % (name, r["mode"], len(r["to_move"]), len(r["ambiguous"]), len(r["excluded"]))]
    for key, label in (("to_move", "MOVE"), ("ambiguous", "AMBIGUOUS"), ("excluded", "EXCLUDED")):
        for o in r[key]:
            lines.append("  %-9s %s - %s" % (label, o["id"], o["reason"]))
    if r["duplicates"]:
        lines.append("  DUPLICATE ids: " + ", ".join(r["duplicates"]))
    if not r.get("age_checked"):
        lines.append("  NOTE: snapshot age NOT checked (offline run); live use must pass `now`")
    return "\n".join(lines)


def main(argv):
    if len(argv) != 3 or argv[2] not in MODES:
        print("usage: step02_plan.py <local mock json> <mode: %s>" % " | ".join(MODES))
        return 2
    try:
        cases = load_cases(argv[1])
    except ValueError as e:
        print(e)
        return 2
    for name, snap in cases.items():
        print(format_report(name, plan(snap, argv[2])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
