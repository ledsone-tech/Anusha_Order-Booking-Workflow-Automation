"""AVASAM "Cancelled" orders: PLANNER and GUARDED EXECUTOR for the OM's red-X cancel action. Local and mock-tested.

NOTHING HERE CLICKS ANYTHING. `OMCanceller` is a stub that raises: the live click (forbidden-word guard, driver whitelist) is
not built and needs its own approval. A future live cancel needs, per order, the person's exact text `approved-cancel:<order number>`.

What the OM does (read from its page script and list DOM, read-only, 2026-12-31): each row has a red X (`span[title=cancel]`,
seen on In Progress rows). It opens an "Are you sure?" dialog with a required "Cancellation Reason" (a fixed list; no
AVASAM-specific reason exists), and a Cancel Order button; that posts `/cancel-order` {prime_order, order_items, full_cancel,
order_merge, reason}. For merged / multi-line orders the person ticks which lines to cancel. Not verified: which queues allow it
besides In Progress, how a labelled order behaves (the Don't send queue holds "cancelled orders that already have a label"),
and how an already-cancelled order is shown. So every such condition goes to a person (fail closed).

Rules (confirmed by Lakshi): CSV "Order Id" = OM order number; CSV status "Cancelled" = cancel that exact OM order.
"""
import json
import os

CANCELLABLE_FROM = ("In Progress",)            # the only queue where the red X was seen on rows
REASONS = {67: "Out of stock", 68: "Low price", 69: "Low shipping cost", 70: "Customer cancel",
           71: "Address issues(restricted country)", 72: "Shopify Cancelled", 73: "eBay Cancelled",
           75: "Already booked from another warehouse", 76: "Original order received", 79: "Amazon Cancelled",
           86: "Wayfair Cancelled"}              # the OM's own list (reason_type Cancel); none is chosen by default
QUEUES = ("New", "Queue", "In Progress", "Packing", "Hold", "Don't send")


class CancelError(Exception):
    """A refusal. Stop; a person decides. Never retried."""


def approval_for(number):
    return "approved-cancel:%s" % number


def plan(cancelled_numbers, rows, reason=None, ledger=None):
    """Classify each CSV-cancelled order against the OM rows (all six queues).

    rows: dicts with id, number, status (the queue) and, only when VERIFIED from the order itself, the booleans
    labelled / shipped / cancelled / merged (None or missing = not verified).
    Result per order: CANCEL (eligible), SKIP_ALREADY_CANCELLED, SKIP_ALREADY_ACTIONED, or MANUAL_REVIEW with a reason."""
    if isinstance(cancelled_numbers, str) or len(set(cancelled_numbers)) != len(list(cancelled_numbers)):
        raise CancelError("the cancelled order list must be a list without duplicates")
    if reason is not None and reason not in REASONS:
        raise CancelError("the cancellation reason is not one of the OM's own reasons")
    by_number = {}
    for r in rows:
        by_number.setdefault(str(r.get("number", "")), []).append(r)
    claimed = set(ledger.claimed()) if ledger is not None else set()
    items = []
    for n in cancelled_numbers:
        m = by_number.get(n, [])
        item = {"number": n, "matches": len(m), "queue": None, "id": None}
        if n in claimed:
            item.update(decision="SKIP_ALREADY_ACTIONED", why="a cancel for this order was already started by this tool")
        elif not m:
            item.update(decision="MANUAL_REVIEW", why="not found in the OM (not imported yet, already cancelled or dispatched): a person checks")
        elif len(m) > 1:
            item.update(decision="MANUAL_REVIEW", why="%d OM orders carry this number: ambiguous" % len(m))
        else:
            r = m[0]
            item.update(queue=r.get("status"), id=r.get("id"))
            if r.get("cancelled") is True:
                item.update(decision="SKIP_ALREADY_CANCELLED", why="the order is already cancelled")
            elif r.get("status") not in CANCELLABLE_FROM:
                item.update(decision="MANUAL_REVIEW", why="in %s: cancelling is only verified for %s" % (r.get("status"), "/".join(CANCELLABLE_FROM)))
            elif r.get("labelled") is not False or r.get("shipped") is not False or r.get("cancelled") is not False:
                item.update(decision="MANUAL_REVIEW", why="label, shipped or cancelled state is not verified as clear (labelled/shipped orders go to a person)")
            elif r.get("merged") is not False:
                item.update(decision="MANUAL_REVIEW", why="a merged or multi-line order needs a person to choose the lines")
            elif not r.get("id"):
                item.update(decision="MANUAL_REVIEW", why="the OM row has no internal id")
            else:
                item.update(decision="CANCEL", why="exact match, not labelled, shipped or cancelled")
        items.append(item)
    cancel = [i for i in items if i["decision"] == "CANCEL"]
    return {"items": items, "cancel": cancel, "reason": reason,
            "live_ready": bool(cancel) and reason is not None,          # still needs the person's exact approval per order
            "counts": {d: sum(1 for i in items if i["decision"] == d) for d in
                       ("CANCEL", "SKIP_ALREADY_CANCELLED", "SKIP_ALREADY_ACTIONED", "MANUAL_REVIEW")}}


class CancelLedger:
    """Append-only record of cancels STARTED (a claim is written before the press and never removed or retried)."""

    def __init__(self, path):
        self.path = path

    def _load(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list):
            raise CancelError("the cancel ledger is damaged: a person must look at it")
        return data

    def claimed(self):
        return {c["number"] for c in self._load()}

    def claim(self, number, reason):
        data = self._load()
        if number in {c["number"] for c in data}:
            raise CancelError("already claimed")
        data.append({"number": number, "reason": reason, "state": "claimed"})
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.path)


class OMCanceller:
    """The live red-X press is NOT built (needs the driver click guard changed and its own approval)."""

    def cancel(self, order_id, reason):
        raise CancelError("live cancel is not built: it needs the driver changes and a separate approval")


def execute(number, cancelled_numbers, fresh_rows, reason, canceller, ledger, approval=None, dry_run=True, allow_live=False,
            env=None):
    """ONE order. Re-plans from rows read just now (`fresh_rows`), so an order that changed since the plan is not cancelled.
    Dry run (default) presses nothing. Live needs allow_live, OM_CANCEL_LIVE=1, a reason, and approval == approved-cancel:<number>."""
    env = os.environ if env is None else env
    if number not in cancelled_numbers:
        raise CancelError("this order is not in the CSV's cancelled list")
    p = plan([number], fresh_rows, reason, ledger)
    item = p["items"][0]
    if item["decision"] != "CANCEL":
        return {"result": item["decision"], "why": item["why"], "pressed": False}
    if dry_run:
        return {"result": "VERIFIED_DRY_RUN", "order": number, "queue": item["queue"], "reason": REASONS.get(reason), "pressed": False}
    if reason is None:
        raise CancelError("a person must name the cancellation reason")
    if not (allow_live and env.get("OM_CANCEL_LIVE") == "1"):
        raise CancelError("live cancelling is not enabled")
    if approval != approval_for(number):
        raise CancelError("approval must be exactly %s" % approval_for(number))
    ledger.claim(number, reason)                         # the claim is recorded BEFORE the press and is never retried
    canceller.cancel(item["id"], reason)                 # pressed once; any error propagates and the claim stays
    return {"result": "CANCEL_PRESSED_UNCONFIRMED", "order": number, "pressed": True}


def plan_from_reader(reader, cancelled_numbers, reason=None, ledger=None):
    """Read all six queues (read-only) and classify the CSV-cancelled orders. Row states come from `om_reader` (what the
    row visibly shows); anything it cannot show stays None and the order goes to a person."""
    rows = []
    for queue, (badge, qrows) in reader.read_all_rows().items():
        rows.extend(qrows)
    return plan(cancelled_numbers, rows, reason, ledger)
