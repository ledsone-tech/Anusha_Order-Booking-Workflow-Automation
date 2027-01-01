"""The real-OM entry point for Phase 1 (Steps 2, 4, 5): wires the existing driver, transport, reader and `phase1_run`.

NOT RUN by this project. A person launches Chrome with `--remote-debugging-port=9222`, signs in, leaves a list page open,
and sets the environment. Every default is OFF:

  OM_BASE_URL      the OM origin (https://host), never stored in code
  OM_READER_LIVE=1 allows reading through the driver
  OM_MOVE_LIVE=1   allows the Move driver (only with --live)

  python phase1_live.py <2|4|5> [--numbers-file F] [--max-moves N]                  DRY RUN (default): reads, verifies, presses nothing
  python phase1_live.py <2|4|5> --live --approval approved:<ID> [--full-activation T]   one guarded live move (see phase1_run)
  python phase1_live.py 3 [--faire-file F] [--avasam-file F | --avasam-csv F --avasam-column NAME [--avasam-lines --avasam-allow-status A,B [--avasam-ledger F]]]     STEP 3 sync check: READ-ONLY, never moves

Step 3 (intake): a person uploads the Avasam CSV and accepts the Faire orders (both MANUAL, nothing here does either). This then
reads all six queues and reports, per listed order number, whether it has reached the OM and where (SYNCED / NOT_YET /
WRONG_STATUS / DUPLICATE_IN_OM), and which numbers are ready for Step 4 (Faire, in New) and Step 5 (Avasam, in In Progress).
From a CSV only the ONE named column is read, in memory; nothing else from the file is printed or kept.

Steps 4 and 5 need the person's order-number list (`--numbers-file`: one order number per line: the Faire numbers the person
accepted, or the Avasam numbers from the uploaded CSV). Faire Accept and the Avasam upload stay MANUAL.
"""
import csv
import os
import sys
import time
from datetime import datetime

import activation_store as st
import avasam_import as ai
import avasam_cancel as ac
import integration as it
import om_driver as dr
import om_reader as rd
import om_transport as tr
import phase1_run as pr


def build_stack(origin, port=9222, host="127.0.0.1", allow_live=False, env=None, move=False, sleep=time.sleep,
                clock=datetime.now, value_probe=None, endpoint=None, ws_factory=None):
    """(reader, driver). `driver` is also the mover when move=True. Raises DriverError unless every gate is set."""
    endpoint = endpoint or dr.ChromeEndpoint(host, port)
    ws_factory = ws_factory or (lambda h, p, path: dr.WebSocket.connect(h, p, path))
    if move:
        driver = dr.OMMoveDriver(endpoint, origin, ws_factory, allow_live=allow_live, env=env, sleep=sleep)
    else:
        driver = dr.OMBrowserDriver(endpoint, origin, ws_factory, allow_live=allow_live, env=env)
    reader = rd.OMReader(tr.OMTransport(driver, sleep), clock, sleep, value_probe=value_probe, max_polls=15, max_detail_reads=60)   # the real OM's tab badges lag a few seconds after a filter (seen live)
    return reader, driver


def read_numbers(path):
    """A person's order-number list: one per line, no blanks or duplicates."""
    if not isinstance(path, str) or "://" in path:
        raise ValueError("a local file only")
    with open(path, "r", encoding="utf-8") as fh:
        nums = [line.strip() for line in fh if line.strip()]
    if not nums or len(set(nums)) != len(nums):
        raise ValueError("the order-number list must be non-empty and without duplicates")
    return nums


# What the OM's own "Upload CSV" -> "Import file" dialog does for Avasam (read from the page script, 2026-12-31; NOTHING here uploads).
# Only the Booking Flag is required for Avasam; the dialog's defaults are Book from UK, Subsource 6, Warehouse 1, Marketplace All.
AVASAM_IMPORT = {"menu": "Upload CSV", "dialog": "Import file", "endpoint": "/upload/csv-file", "accept": ".csv",
                 "required_choice": "booking_flag", "flag_options": ("Book from CA", "Book from DE", "Book from FR",
                                                                    "Book from NL", "Book from UK", "Book from US"),
                 "default_flag": "Book from UK"}


def read_csv_column(path, column):
    """The values of ONE named column of a person's CSV (e.g. the Avasam order numbers). Nothing else is read out of the file."""
    if not isinstance(path, str) or "://" in path or not isinstance(column, str) or not column.strip():
        raise ValueError("a local CSV file and a column name are required")
    if not path.lower().endswith(AVASAM_IMPORT["accept"]):
        raise ValueError("the OM import takes .csv only: save the AVASAM Excel export as CSV first (nothing converts it here)")
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rd_ = csv.DictReader(fh)
        if column not in (rd_.fieldnames or []):
            raise ValueError("the CSV has no column named %r (columns: %s)" % (column, ", ".join(rd_.fieldnames or [])))
        vals = [(row.get(column) or "").strip() for row in rd_]
    vals = [v for v in vals if v]
    if not vals or len(set(vals)) != len(vals):
        raise ValueError("the column must hold at least one order number, with no duplicates")
    return vals


def expected_list(faire=None, avasam=None):
    """The person's intake lists as the sync check wants them."""
    out = [{"source": "FAIRE", "ref": n} for n in (faire or [])] + [{"source": "AVASAM", "ref": n} for n in (avasam or [])]
    if not out:
        raise ValueError("no order numbers were given")
    return out


def _parse(argv):
    args = {"step": None, "numbers_file": None, "live": False, "approval": None, "full": None, "max_moves": 1,
            "faire_file": None, "avasam_file": None, "avasam_csv": None, "avasam_column": None, "avasam_lines": False, "avasam_allow_status": None, "avasam_ledger": None}
    it_ = iter(argv[1:])
    try:
        for a in it_:
            if a in ("2", "3", "4", "5") and args["step"] is None:
                args["step"] = int(a)
            elif a == "cancel" and args["step"] is None:
                args["step"] = "cancel"
            elif a == "--numbers-file":
                args["numbers_file"] = next(it_)
            elif a == "--faire-file":
                args["faire_file"] = next(it_)
            elif a == "--avasam-file":
                args["avasam_file"] = next(it_)
            elif a == "--avasam-csv":
                args["avasam_csv"] = next(it_)
            elif a == "--avasam-column":
                args["avasam_column"] = next(it_)
            elif a == "--avasam-allow-status":
                args["avasam_allow_status"] = [x for x in next(it_).split(",") if x]
            elif a == "--avasam-ledger":
                args["avasam_ledger"] = next(it_)
            elif a == "--avasam-lines":
                args["avasam_lines"] = True
            elif a == "--live":
                args["live"] = True
            elif a == "--approval":
                args["approval"] = next(it_)
            elif a == "--full-activation":
                args["full"] = next(it_)
            elif a == "--max-moves":
                args["max_moves"] = int(next(it_))
            else:
                return None
    except (StopIteration, ValueError):
        return None
    return args if args["step"] else None


def _step3(args, env, build, sync, out):
    if args["live"] or args["approval"] or args["full"]:
        out("Step 3 only reads: --live, --approval and --full-activation are not accepted: nothing was contacted.")
        return 2
    if args["avasam_file"] and args["avasam_csv"]:
        out("give the Avasam numbers either as --avasam-file or as --avasam-csv with --avasam-column, not both.")
        return 2
    if bool(args["avasam_csv"]) != bool(args["avasam_column"]):
        out("--avasam-csv needs --avasam-column NAME (and the other way round): nothing was contacted.")
        return 2
    try:
        faire = read_numbers(args["faire_file"]) if args["faire_file"] else None
        avasam = ((ai.read_batch(args["avasam_csv"], args["avasam_column"], allowed_statuses=args["avasam_allow_status"],
                                 ledger=ai.ImportLedger(args["avasam_ledger"]) if args["avasam_ledger"] else None)
                   if args["avasam_lines"] or args["avasam_allow_status"] or args["avasam_csv"].lower().endswith(".xlsx")
                   else read_csv_column(args["avasam_csv"], args["avasam_column"])) if args["avasam_csv"]
                  else read_numbers(args["avasam_file"]) if args["avasam_file"] else None)
        if isinstance(avasam, dict):                                   # a batch: orders plus counts of what was left out
            out("AVASAM batch: %d orders from %d lines | left out by status: %s | already imported: %d"
                % (len(avasam["orders"]), avasam["lines"], avasam["excluded"]["status"] or "none", avasam["excluded"]["already_imported"]))
            avasam = avasam["orders"]
        expected = expected_list(faire, avasam)
    except (ValueError, OSError) as e:
        out("STOPPED: %s" % e)
        return 1
    reader, driver = build(env["OM_BASE_URL"], allow_live=True, env=env, move=False)
    try:
        res = sync(reader, expected)["sync"]
    except Exception as e:
        out("STOPPED: %s" % e)
        return 1
    finally:
        getattr(driver, "close", lambda: None)()
    if res.get("status") != "OK":
        out("STOPPED: %s" % res.get("reason"))
        return 1
    c = res["counts"]
    out("STEP 3 SYNC: %s | SYNCED %d, NOT_YET %d, WRONG_STATUS %d, DUPLICATE %d | Step 4 ready: %s | Step 5 ready: %s | changes made: 0"
        % (res["overall"], c["SYNCED"], c["NOT_YET"], c["WRONG_STATUS"], c["DUPLICATE_IN_OM"],
           ", ".join(res["step4_candidates"]) or "-", ", ".join(res["step5_candidates"]) or "-"))
    return 0


def _cancel(args, env, build, out):
    """AVASAM cancellation PLAN only (read-only). Exact Order Id match; unsafe/unknown cases stay manual. Never presses."""
    if args["live"] or args["approval"] or args["full"]:
        out("cancel only plans: --live, --approval and --full-activation are not accepted: nothing was contacted.")
        return 2
    if not args["numbers_file"]:
        out("cancel needs --numbers-file (the CSV's cancelled order ids): nothing was contacted.")
        return 2
    try:
        numbers = read_numbers(args["numbers_file"])
        reader, driver = build(env["OM_BASE_URL"], allow_live=True, env=env, move=False)
        try:
            plan = ac.plan_from_reader(reader, numbers)
        finally:
            getattr(driver, "close", lambda: None)()
    except Exception as e:
        out("STOPPED: %s" % e)
        return 1
    out("CANCEL PLAN (read-only, nothing cancelled): %s" % plan)
    return 0


def main(argv, env=None, build=build_stack, run=pr.run_step, out=print, sync=it.sync_report):
    env = os.environ if env is None else env
    args = _parse(argv)
    if args is None:
        out(__doc__.split("\n\n")[1] if "\n\n" in __doc__ else "usage: phase1_live.py <2|4|5> [options]")
        return 2
    origin = env.get("OM_BASE_URL")
    if not origin:
        out("OM_BASE_URL is not set: nothing was contacted.")
        return 2
    if args["step"] == "cancel":
        return _cancel(args, env, build, out)
    if args["step"] == 3:
        return _step3(args, env, build, sync, out)
    if args["live"] and not args["approval"]:
        out("--live needs --approval approved:<ID>: nothing was contacted.")
        return 2
    try:
        numbers = read_numbers(args["numbers_file"]) if args["numbers_file"] else None
        if args["step"] in (4, 5) and numbers is None:
            out("Steps 4 and 5 need --numbers-file: nothing was contacted.")
            return 2
        reader, driver = build(origin, allow_live=True, env=env, move=args["live"])
        try:
            report = run(args["step"], reader, driver if args["live"] else None, numbers=numbers, dry_run=not args["live"],
                         allow_live=args["live"], env=env, approval=args["approval"], full_activation=args["full"],
                         max_moves=args["max_moves"])
        finally:
            getattr(driver, "close", lambda: None)()
    except Exception as e:                                   # every refusal is a clean stop, never a retry
        out("STOPPED: %s" % e)
        return 1
    out("RESULT: %s" % report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
