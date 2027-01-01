"""AVASAM CSV import into the OM: PLANNER and GUARDED EXECUTOR. Local and mock-tested. OFF BY DEFAULT.

NOTHING HERE CLICKS OR UPLOADS ANYTHING. `OMImporter` is a stub that raises: the live upload needs `DOM.setFileInputFiles`, a
select-option method and a click on `button[title="Upload CSV"]` / the dialog's Upload button, none of which is on the driver's
closed CDP list. Adding them is a permission change that needs its own approval. Until then a person uploads by hand.

Dialog structure READ-ONLY on the real OM (2027-01-01, In Progress list; opened by the unique `button[title="Upload CSV"]`,
nothing chosen, closed with Escape, file input stayed empty):
  modal `#Confirm-all`, title "Import file", NOT a <form> element; controls in order:
  select Booking Flag (Book from CA/DE/FR/NL/UK/US; default Book from UK), select Subsource (default "amazon Dcvoltage"),
  select Marketplace (default All), select Warehouse (default UK Unit3), `input#upload-files-platform[type=file][accept=.csv]`,
  `button[type=submit]` "Upload". No close button; Escape closes it. The toolbar's `button[title="Upload CSV"]` exists only on
  the In Progress page (not on New), sits among Delete / Rule Run / Shipment / Move buttons (so it is found by title, never by position).

Rules: CSV "Order Id" = the OM order number. The Booking Flag is NEVER inferred: the country-to-flag mapping is not confirmed
(open: Lakshi), so a person names it per file. The other three selects are not required for Avasam and stay at their defaults.
"""
import os

import avasam_import as ai

UPLOAD_BUTTON_CSS = 'button[title="Upload CSV"]'      # unique on the In Progress list; absent on New
MODAL_ID = "Confirm-all"
FILE_INPUT_ID = "upload-files-platform"
FILE_ACCEPT = ".csv"
SUBMIT_TEXT = "Upload"
BOOKING_FLAGS = ("Book from CA", "Book from DE", "Book from FR", "Book from NL", "Book from UK", "Book from US")
DEFAULTS = {"Subsource": "amazon Dcvoltage", "Marketplace": "All", "Warehouse": "UK Unit3"}
IMPORT_FROM_QUEUE = "In Progress"                     # the page whose toolbar carries the Upload CSV button
LIVE_ENV = "OM_IMPORT_LIVE"


class ImportRunError(Exception):
    """A refusal. Stop; a person decides. Never retried."""


def approval_for(path):
    """The exact text a person must give for THIS file: bound to its content hash, so an edited file needs a new approval."""
    return "approved-import:%s" % ai.file_hash(path)[:12]


def plan(path, column, booking_flag, allowed_statuses, ledger, om_numbers):
    """Validate one file for import. Returns a dict; raises ImportRunError on any unsafe condition.
    `om_numbers` = the set of order numbers already in ANY OM queue (read-only read)."""
    if not isinstance(path, str) or not path.lower().endswith(FILE_ACCEPT):
        raise ImportRunError("the OM accepts .csv only")
    if booking_flag is None:
        raise ImportRunError("a person must name the Booking Flag for this file (the country rule is not confirmed)")
    if booking_flag not in BOOKING_FLAGS:
        raise ImportRunError("unknown Booking Flag %r (options: %s)" % (booking_flag, ", ".join(BOOKING_FLAGS)))
    if not allowed_statuses:
        raise ImportRunError("a person must name the allowed Order Status values")
    try:
        batch = ai.read_batch(path, column, allowed_statuses=allowed_statuses, ledger=ledger)
        ledger.check(path, batch["orders"])
    except ai.ImportError_ as e:
        raise ImportRunError(str(e))
    dup = sorted(set(batch["orders"]) & set(om_numbers))
    if dup:
        raise ImportRunError("%d order(s) are already in the OM (e.g. %s): importing again could duplicate them" % (len(dup), dup[0]))
    return {"file_hash": ai.file_hash(path), "orders": batch["orders"], "count": len(batch["orders"]), "lines": batch["lines"],
            "excluded": batch["excluded"], "booking_flag": booking_flag, "defaults": dict(DEFAULTS),
            "approval": approval_for(path)}


class OMImporter:
    """The live upload is NOT built (needs driver permissions that are not approved)."""

    def upload(self, path, booking_flag):
        raise ImportRunError("live import is not built: it needs DOM.setFileInputFiles, a select method and the Upload click, "
                             "which are not on the driver's closed list, and its own approval")


def verify(expected, numbers_after_by_queue):
    """After an upload a person confirms, compare a fresh read-only OM read with the batch. Never retries or re-uploads.
    Every expected order must appear exactly once, in In Progress."""
    seen = {}
    for q, nums in numbers_after_by_queue.items():
        for n in nums:
            seen.setdefault(n, []).append(q)
    missing = [n for n in expected if n not in seen]
    doubled = [n for n in expected if len(seen.get(n, [])) > 1]
    elsewhere = [n for n in expected if seen.get(n) and seen[n] != [IMPORT_FROM_QUEUE]]
    ok = not (missing or doubled or elsewhere)
    return {"result": "IMPORT_VERIFIED" if ok else "IMPORT_UNCONFIRMED", "expected": len(expected), "missing": len(missing),
            "duplicated": len(doubled), "not_in_progress": len(elsewhere)}


def execute(path, column, booking_flag, allowed_statuses, ledger, om_numbers, importer, read_after, approval=None,
            dry_run=True, allow_live=False, env=None):
    """ONE file. Dry run (default) uploads nothing. Live needs allow_live, OM_IMPORT_LIVE=1 and the exact approval text.
    The ledger is recorded BEFORE the upload (claim-before-press): a failed or unconfirmed upload stays claimed for a person
    and is never retried."""
    env = os.environ if env is None else env
    p = plan(path, column, booking_flag, allowed_statuses, ledger, om_numbers)
    if dry_run:
        return {"result": "VERIFIED_DRY_RUN", "count": p["count"], "booking_flag": booking_flag, "uploaded": False}
    if not (allow_live and env.get(LIVE_ENV) == "1"):
        raise ImportRunError("live import is not enabled")
    if approval != p["approval"]:
        raise ImportRunError("approval must be exactly %s" % p["approval"])
    ledger.record(path, p["orders"])
    importer.upload(path, booking_flag)                  # pressed once; any error propagates and the claim stays
    out = verify(p["orders"], read_after())
    out["uploaded"] = True
    return out
