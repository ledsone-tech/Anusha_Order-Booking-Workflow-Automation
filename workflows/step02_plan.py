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

# Lakshi's instruction: Booking Flags and Countries (DE/FR/NL/UK) + WITHOUT REPLACEMENT.
MARKETS = {  # booking flag label -> country label
    "Book from DE": "Deutschland",
    "Book from FR": "France métropolitaine",
    "Book from NL": "Netherlands",
    "Book from UK": "UK",
}
COUNTRIES = set(MARKETS.values())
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


def refuse_if_live(path):
    if "://" in str(path):
        raise ValueError("Refused: Step 2 mock planner accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _classify(order, mode):
    """Return (bucket, reason). bucket in {move, excluded, ambiguous}."""
    if order.get("status") != "New":
        return "excluded", "not in New (%s)" % order.get("status")
    if order.get("source") != SOURCE:
        return "excluded", "source is not WITHOUT REPLACEMENT"
    flag_ok = order.get("flag") in FLAGS
    country_ok = order.get("country") in COUNTRIES
    # Conservative safety choice (not a verified OM rule): if flag and country point to
    # different markets, a person decides, in every mode.
    if flag_ok and country_ok and MARKETS[order["flag"]] != order["country"]:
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


def plan(snapshot, mode):
    """Pure function: nothing in `snapshot` is modified; nothing is executed."""
    if mode not in MODES:
        raise ValueError("mode must be chosen by a person from %s" % (MODES,))
    if snapshot.get("page_state", "queue") != "queue":
        return {"status": "STOP", "reason": "unexpected page: %s" % snapshot.get("page_state"),
                "moves_executed": 0}
    orders = snapshot.get("orders", [])
    if "new_count" not in snapshot:
        return {"status": "STOP", "reason": "cannot verify: New count missing", "moves_executed": 0}
    if snapshot["new_count"] != len(orders):
        return {"status": "STOP",
                "reason": "cannot verify: displayed count %s != rows read %s"
                          % (snapshot["new_count"], len(orders)),
                "moves_executed": 0}

    seen, duplicates = set(), []
    out = {"to_move": [], "excluded": [], "ambiguous": []}
    for o in orders:
        if o["id"] in seen:
            if o["id"] not in duplicates:
                duplicates.append(o["id"])
            continue
        seen.add(o["id"])
        bucket, reason = _classify(o, mode)
        key = {"move": "to_move", "excluded": "excluded", "ambiguous": "ambiguous"}[bucket]
        out[key].append({"id": o["id"], "reason": reason})
    out.update({"status": "OK", "mode": mode, "mode_verified": False,
                "duplicates": duplicates, "moves_executed": 0})
    return out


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
