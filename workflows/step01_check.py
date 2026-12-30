"""Step 1 - New Orders check (read-only, mock data only).

Design: workflows/step-01-new-orders-check.md
Reads one or more snapshots of the New / In Progress queues from a LOCAL JSON
file and prints a report. It changes nothing: no file is written, no network
call is made, and live URLs are refused.

Mock snapshot shape (an assumption for testing, not the real OMS schema):
  {"page_state": "queue",          # anything else -> STOP
   "new_count": 3,                 # the count the page displays; missing -> STOP
   "new": [{"id","country","source"}, ...],
   "in_progress": [{"id","country","source"}, ...]}
Values use the OM filter labels recorded in data-maps/om-filter-ui.md.
"""
import json
import sys

# Step 2 filter, as stated in the booking document: DE, FR, NL, UK + Without Replacement.
# Country labels are the confirmed OM UI labels (data-maps/om-filter-ui.md).
STEP2_COUNTRIES = {"United Kingdom", "Deutschland", "France métropolitaine", "Netherlands"}
STEP2_SOURCE = "WITHOUT REPLACEMENT"
# Country names as the OM ROWS display them (seen live in L1/L2: "Germany", "France") differ from
# the filter-chip labels ("Deutschland", "France métropolitaine"; those two chips returned 0 orders).
# A captured row may carry either spelling. Whether "France" equals "France métropolitaine" is UNVERIFIED.
COUNTRY_ALIASES = {"Germany": "Deutschland", "France": "France métropolitaine"}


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
        raise ValueError("Refused: Step 1 mock check accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _stop(reason, **extra):
    out = {"status": "STOP", "reason": reason}
    out.update(extra)
    return out


def _verify(snap):
    """Return a STOP dict if the snapshot cannot be trusted, else None."""
    if snap.get("page_state") != "queue":
        return _stop("unexpected page: " + str(snap.get("page_state")))
    if "new_count" not in snap:
        return _stop("cannot verify: New count missing")
    problem = _count_problem(snap["new_count"], len(snap.get("new", [])), snap.get("page_limit"))
    if problem:
        return _stop(problem)
    return None


def _tag(order, source_filtered=False):
    # source_filtered: the list was captured with the OM Source filter applied (unverified claim)
    country = COUNTRY_ALIASES.get(order.get("country"), order.get("country"))
    if country in STEP2_COUNTRIES and (source_filtered or order.get("source") == STEP2_SOURCE):
        return "matches Step 2 filter"
    return "outside Step 2 filter"


def check(snapshots):
    """Pure function: snapshots in, report out. Inputs are never modified."""
    if not snapshots:
        return _stop("no snapshot")
    for snap in snapshots:
        bad = _verify(snap)
        if bad:
            return bad

    first, last = snapshots[0], snapshots[-1]
    seen, dupes, orders = set(), [], []
    for o in last["new"]:
        if o["id"] in seen:
            if o["id"] not in dupes:
                dupes.append(o["id"])
            continue
        seen.add(o["id"])
        orders.append({"id": o["id"], "country": o.get("country"),
                       "source": o.get("source"), "tag": _tag(o, last.get("om_source_filter") == STEP2_SOURCE)})

    first_ids = {o["id"] for o in first["new"]}
    last_ids = {o["id"] for o in last["new"]}
    return {
        "status": "OK",
        "new_count": len(orders),
        "orders": orders,
        "duplicates": dupes,
        "arrived": sorted(last_ids - first_ids),
        "left": sorted(first_ids - last_ids),
        "in_progress_count": len(last.get("in_progress", [])),
        "snapshots": len(snapshots),
        "changes_made": 0,
    }


def format_report(name, r):
    if r["status"] == "STOP":
        return "[%s] STOP - %s (no action taken)" % (name, r["reason"])
    lines = ["[%s] New: %d | In Progress: %d | snapshots: %d | changes made: 0"
             % (name, r["new_count"], r["in_progress_count"], r["snapshots"])]
    for o in r["orders"]:
        lines.append("  %s | %s | %s | %s" % (o["id"], o["country"], o["source"], o["tag"]))
    if r["duplicates"]:
        lines.append("  DUPLICATE ids: " + ", ".join(r["duplicates"]))
    if r["arrived"]:
        lines.append("  Arrived during check: " + ", ".join(r["arrived"]))
    if r["left"]:
        lines.append("  Left New during check: " + ", ".join(r["left"]))
    return "\n".join(lines)


def main(argv):
    if len(argv) != 2:
        print("usage: step01_check.py <local mock json>")
        return 2
    try:
        cases = load_cases(argv[1])
    except ValueError as e:
        print(e)
        return 2
    for name, snaps in cases.items():
        print(format_report(name, check(snaps)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
