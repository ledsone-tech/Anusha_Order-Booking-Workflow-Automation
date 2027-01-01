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
CONFIRMED_MODE = "country_only_and_source"   # Lakshi (2026-12-31, final): Country UK/DE/FR/NL + WITHOUT REPLACEMENT; the Booking Flag is NOT required
MODES = (
    "flag_only_and_source",
    "country_only_and_source",
    "flag_and_country_and_source",
    "flag_or_country_and_source",
)


MAX_SNAPSHOT_AGE_SECONDS = 600   # reading ~30 order pages takes minutes; phase1_run re-reads the list fresh right before any move, so an old first snapshot can only cause a refusal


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
        raise ValueError("Refused: Step 2 mock planner accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _source_proven(snapshot):
    c = snapshot.get("source_checks")
    return isinstance(c, dict) and c.get("chip_signature") is True and c.get("replacement_disjoint") is True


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
    activation = snapshot.get("activation")
    problem = _activation_problem(activation)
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
        if (mode == "country_only_and_source" and o.get("status") == "New"
                and COUNTRY_ALIASES.get(o.get("country"), o.get("country")) not in COUNTRIES):
            # In this mode a country outside UK/DE/FR/NL is excluded whatever else is true, so its arrival time is not needed
            # (the reader does not open the detail page of such orders).
            out["excluded"].append({"id": o["id"], "reason": "country does not match (country=%s)" % o.get("country")})
            continue
        kind, why = _arrival(o, "id", activation)
        if kind == "historical":
            out["excluded"].append({"id": o["id"], "reason": "historical: " + why})
            continue
        if kind == "unverified":
            out["ambiguous"].append({"id": o["id"], "reason": "arrival not confirmed: " + why})
            continue
        bucket, reason = _classify(o, mode, source_filtered)
        key = {"move": "to_move", "excluded": "excluded", "ambiguous": "ambiguous"}[bucket]
        out[key].append({"id": o["id"], "reason": reason})
    out.update({"status": "OK", "mode": mode, "mode_verified": False,
                "duplicates": duplicates, "moves_executed": 0, "age_checked": now is not None,
                "arrival_guard": "ON" if activation else "OFF",
                "live_ready": activation is not None and now is not None,
                "source_verified": bool(source_filtered and _source_proven(snapshot)),
                "source_basis": ("OM filter verified (chip signature, REPLACEMENT disjoint)" if source_filtered and _source_proven(snapshot)
                                 else "OM filter declared (UNVERIFIED)" if source_filtered else "row source field")})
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
    if r.get("arrival_guard") != "ON":
        lines.append("  NOTE: arrival guard OFF: this plan is NOT limited to orders that arrived after activation; never for live use")
    if not r.get("age_checked"):
        lines.append("  NOTE: snapshot age NOT checked (offline run); live use must pass `now`")
    return "\n".join(lines)


def main(argv):
    if len(argv) == 2:
        argv = list(argv) + [CONFIRMED_MODE]                 # the confirmed rule is the default; other modes stay explicit
    if len(argv) != 3 or argv[2] not in MODES:
        print("usage: step02_plan.py <local mock json> [mode: %s] (default %s)" % (" | ".join(MODES), CONFIRMED_MODE))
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
