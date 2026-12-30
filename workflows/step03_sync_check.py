"""Step 3 - Avasam / Faire sync CHECK (read-only, mock only).

Design: workflows/step-03-avasam-faire-intake.md

Logging in, uploading the Avasam CSV and accepting Faire orders are MANUAL and
are deliberately NOT implemented here. This module only compares a person's
list of expected orders with a snapshot of the OM and reports. It moves,
uploads, accepts and clicks nothing, writes no file, uses no network, and
refuses live URLs.

Mock shapes (assumptions, not the real OMS schema; see U-3.5):
  expected: [{"source": "FAIRE" | "AVASAM", "ref": "..."}]
  om:       {"page_state": "queue", "order_count": N,
             "orders": [{"source", "ref", "status"}]}
"""
import json
import sys

# Stated in the booking document (Steps 4 and 5)
EXPECTED_STATUS = {"FAIRE": "New", "AVASAM": "In Progress"}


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
        raise ValueError("Refused: Step 3 mock check accepts local files only (no URLs).")


def load_cases(path):
    refuse_if_live(path)
    with open(path, "r", encoding="utf-8") as fh:  # read-only
        return json.load(fh)


def _stop(reason):
    return {"status": "STOP", "reason": reason, "changes_made": 0}


def check(expected, om):
    """Pure function: nothing passed in is modified; nothing is executed."""
    if om.get("page_state") != "queue":
        return _stop("unexpected page: %s" % om.get("page_state"))
    if "order_count" not in om:
        return _stop("cannot verify: order count missing")
    orders = om.get("orders", [])
    problem = _count_problem(om["order_count"], len(orders), om.get("page_limit"))
    if problem:
        return _stop(problem)
    for e in expected:
        if e.get("source") not in EXPECTED_STATUS:
            return _stop("unsupported source in expected list: %s" % e.get("source"))

    # de-duplicate the person's expected list
    exp_seen, exp_dupes, exp = set(), [], []
    for e in expected:
        key = (e["source"], e["ref"])
        if key in exp_seen:
            if key not in exp_dupes:
                exp_dupes.append(key)
            continue
        exp_seen.add(key)
        exp.append(key)

    by_key = {}
    for o in orders:
        by_key.setdefault((o.get("source"), o.get("ref")), []).append(o)

    results = []
    for key in exp:
        found = by_key.get(key, [])
        if not found:
            res = "NOT_YET"
        elif len(found) > 1:
            res = "DUPLICATE_IN_OM"
        elif found[0].get("status") == EXPECTED_STATUS[key[0]]:
            res = "SYNCED"
        else:
            res = "WRONG_STATUS"
        results.append({"source": key[0], "ref": key[1], "result": res,
                        "status": found[0].get("status") if len(found) == 1 else None})

    # EXTRA: informational only. Older orders legitimately sit in these statuses (In Progress holds
    # hundreds), so extras never force REVIEW. Step 5 narrows scope to the upload; Step 4 has its own scope.
    extras = sorted(
        "%s/%s" % k for k, v in by_key.items()
        if k[0] in EXPECTED_STATUS and k not in exp_seen
        and any(o.get("status") == EXPECTED_STATUS[k[0]] for o in v))

    counts = {r: sum(1 for x in results if x["result"] == r)
              for r in ("SYNCED", "NOT_YET", "WRONG_STATUS", "DUPLICATE_IN_OM")}
    if not exp:
        overall = "NOTHING_EXPECTED"
    elif counts["WRONG_STATUS"] or counts["DUPLICATE_IN_OM"]:
        overall = "REVIEW"
    elif counts["NOT_YET"]:
        overall = "WAIT"
    else:
        overall = "READY"

    synced = [x for x in results if x["result"] == "SYNCED"]
    return {
        "status": "OK", "overall": overall, "results": results, "counts": counts,
        "extra": extras, "expected_duplicates": ["%s/%s" % k for k in exp_dupes],
        # lists only; nothing is moved (Steps 4 and 5 have their own approval gates)
        "step4_candidates": sorted(x["ref"] for x in synced if x["source"] == "FAIRE"),
        "step5_candidates": sorted(x["ref"] for x in synced if x["source"] == "AVASAM"),
        "changes_made": 0,
    }


def format_report(name, r):
    if r["status"] == "STOP":
        return "[%s] STOP - %s (no action taken)" % (name, r["reason"])
    c = r["counts"]
    lines = ["[%s] %s | synced %d, not yet %d, wrong status %d, duplicate %d | changes made: 0"
             % (name, r["overall"], c["SYNCED"], c["NOT_YET"], c["WRONG_STATUS"], c["DUPLICATE_IN_OM"])]
    for x in r["results"]:
        if x["result"] != "SYNCED":
            lines.append("  %-15s %s/%s%s" % (x["result"], x["source"], x["ref"],
                                              " (status %s)" % x["status"] if x["status"] else ""))
    if r["extra"]:
        lines.append("  EXTRA (not in this list; informational only): " + ", ".join(r["extra"]))
    if r["expected_duplicates"]:
        lines.append("  Duplicate in expected list: " + ", ".join(r["expected_duplicates"]))
    lines.append("  Step 4 candidates (list only): %s | Step 5 candidates (list only): %s"
                 % (", ".join(r["step4_candidates"]) or "-", ", ".join(r["step5_candidates"]) or "-"))
    return "\n".join(lines)


def main(argv):
    if len(argv) != 2:
        print("usage: step03_sync_check.py <local mock json>")
        return 2
    try:
        cases = load_cases(argv[1])
    except ValueError as e:
        print(e)
        return 2
    for name, c in cases.items():
        print(format_report(name, check(c["expected"], c["om"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
