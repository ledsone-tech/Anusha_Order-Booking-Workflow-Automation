"""Integration of the read-only reader with Step 3 (sync), Steps 4 and 5 (plans from a person's order-number
lists) and the handled-order store (read-back confirmation). Local library: it has no OM access of its own and
no way to press anything; every OM read goes through an `OMReader` (the read-only gate), and every record goes
through `activation_store`.

WHY ORDER NUMBERS
The person's lists are what they have: the Avasam CSV's order numbers, the Faire orders they accepted. The OM row
shows that same number as its order-link text, and the internal id (the reference the planners and the store use)
in the link target. This module matches the two, so a list of numbers becomes a list of internal ids, and the
SOURCE of a row comes from that attested list, not from a filter (a row never shows its Source). An order whose
number is not found exactly once is never guessed: it stays an absent reference, which the planners treat as
"not synced yet" (WAIT).

Not done here: moving anything. Faire's order-number format has not been seen (no Faire order existed), so Faire
matching is by exact text equality only.
"""
import activation_store as st
import step03_sync_check as s3
from om_reader import REQUIRED_QUEUES, ReaderError

STEP_SOURCE = {4: ("FAIRE", "New"), 5: ("AVASAM", "In Progress")}      # step -> (Source, queue the orders sit in)
DESTINATION = {2: "Hold", 4: "Hold", 5: "Hold"}                          # where Steps 2, 4 and 5 move orders


UNMATCHED = "unmatched:"        # prefix for a listed number with no single match; never equal to a 7-digit internal id


def _index(rows_by_queue):
    """order number -> [(queue, internal id), ...] across every queue read."""
    idx = {}
    for queue, (_, rows) in rows_by_queue.items():
        for r in rows:
            idx.setdefault(r["number"], []).append((queue, r["id"]))
    return idx


def _check_expected(expected, allowed_sources):
    seen = set()
    for e in expected:
        if not isinstance(e, dict) or e.get("source") not in allowed_sources or not isinstance(e.get("ref"), str) or not e["ref"].strip():
            raise ValueError("each expected entry needs a source in %s and a non-empty order number" % (sorted(allowed_sources),))
        seen.add((e["source"], e["ref"]))
    return seen


def sync_report(reader, expected, queues=None):
    """Step 3: which of the person's orders have reached the OM, and where. `expected` is
    [{"source": "FAIRE"|"AVASAM", "ref": "<order number as shown>"}]. All six queues are read by default so that
    an order sitting in a queue the checker does not expect is reported as WRONG_STATUS, not as missing."""
    keys = _check_expected(expected, set(s3.EXPECTED_STATUS))
    by_number = {}
    for src, num in keys:
        by_number.setdefault(num, set()).add(src)
    data = reader.read_all_rows(tuple(queues) if queues else REQUIRED_QUEUES)
    orders = []
    for queue, (_, rows) in data.items():
        for r in rows:
            srcs = by_number.get(r["number"], set())
            source = next(iter(srcs)) if len(srcs) == 1 else ("AMBIGUOUS" if srcs else "UNKNOWN")
            orders.append({"source": source, "ref": r["number"], "status": queue, "id": r["id"]})
    om = {"page_state": "queue", "order_count": len(orders), "orders": orders}
    return {"sync": s3.check(expected, om), "where": {n: v for n, v in _index(data).items() if n in by_number}}


def plan_inputs(reader, step, numbers, activation=None):
    """Steps 4 and 5: build the planner's inputs from a person's order-number list.
    Returns (snapshot, expected, report). `expected` is the accepted list for Step 4 (None for Step 5, whose list
    is `uploaded_refs` inside the snapshot). Orders matched exactly once get their Source from the list; every other
    row has none, so the planner excludes it. An order not found exactly once in the step's queue is carried as
    `unmatched:<number>`, which no row has: the planner reports it as not yet synced and withholds the plan."""
    if step not in STEP_SOURCE:
        raise ValueError("only steps 4 and 5 take an order-number list")
    if not isinstance(numbers, list) or not numbers or len(set(numbers)) != len(numbers) \
            or any(not isinstance(n, str) or not n.strip() for n in numbers):
        raise ValueError("the order-number list must be non-empty, without duplicates or blanks")
    source, queue = STEP_SOURCE[step]
    started = reader.clock().isoformat(timespec="seconds")
    data = reader.read_all_rows(REQUIRED_QUEUES)
    idx = _index(data)
    wanted = set(numbers)
    refs, ambiguous, elsewhere, missing = [], [], {}, []
    for n in numbers:
        hits = idx.get(n, [])
        if len(hits) > 1:
            ambiguous.append(n)
            refs.append(UNMATCHED + n)
        elif len(hits) == 1 and hits[0][0] == queue:
            refs.append(hits[0][1])
        elif len(hits) == 1:
            elsewhere[n] = hits[0][0]
            refs.append(UNMATCHED + n)
        else:
            missing.append(n)
            refs.append(UNMATCHED + n)
    badge, rows = data[queue]
    unique_ok = {n for n in numbers if len(idx.get(n, [])) == 1}
    orders = [{"ref": r["id"], "status": queue, "country": r["country"], "flag": r["flag"],
               "source": source if r["number"] in wanted and r["number"] in unique_ok else None} for r in rows]
    if activation is not None:                                    # only the listed orders are ever opened for Created At
        listed = [o for o in orders if o["source"]]
        enriched = {o["ref"]: o for o in reader.with_created_at(listed, activation, key="ref")}
        orders = [enriched.get(o["ref"], o) for o in orders]
    snap = {"page_state": "queue", "orders": orders, "captured_at": started, "page_limit": 50}
    if step == 4:
        snap["new_count"] = badge
        expected = [{"source": source, "ref": r} for r in refs]
    else:
        snap["queue_count"] = badge
        snap["uploaded_refs"] = refs
        expected = None
    if activation is not None:
        snap["activation"] = activation
    return snap, expected, {"ambiguous": ambiguous, "elsewhere": elsewhere, "missing": missing}


def step2_inputs(reader, activation=None):
    """Step 2: the planner's snapshot for New orders in the confirmed WITHOUT REPLACEMENT Source filter, with the Source
    PROVEN as far as the page allows. The OM's WITHOUT REPLACEMENT option is synthetic (filter value 9999, chip label
    empty), so this does not trust the chip alone:
      1. the REPLACEMENT list of New is read first (a real Source with its own chip), then cleared (verified);
      2. WITHOUT REPLACEMENT is applied through the reader's exact signature (panel shows only that option, one empty
         `alert-primary` chip, and the internal value 9999 if a `value_probe` was given), read, and cleared (verified);
      3. an order in BOTH lists stops the run: REPLACEMENT orders must be excluded.
    Country is NOT applied as an OM filter; the planner checks it on every row (UK/DE/FR/NL; the Booking Flag is not
    required, but a contradicting one stops the order), so the Source proof above plus the country check is the rule. Nothing is moved. `source_checks` records what was proven."""
    reader.apply_source_filter("REPLACEMENT", "New")
    try:
        _, repl_rows = reader.read_rows("New")
    except Exception:
        reader._abort_filter("New")
        raise
    reader.clear_filters("New")
    repl = {r["id"] for r in repl_rows}
    snap = reader.snapshot_for(2, apply_source="WITHOUT REPLACEMENT", activation=activation)
    overlap = sorted(repl & {o["id"] for o in snap["orders"]})
    if overlap:
        raise ReaderError("%d order(s) are in both REPLACEMENT and WITHOUT REPLACEMENT; the Source filter cannot be trusted"
                          % len(overlap))
    snap["source_checks"] = {"chip_signature": True, "replacement_disjoint": True, "replacement_seen": len(repl),
                             "internal_value_checked": reader.value_probe is not None}
    return snap


def stamp_source(snap):
    """The snapshot's orders with their Source set from the VERIFIED filter (rows never show a Source), for the executor's
    fresh-row checks. Refuses a snapshot whose Source was not proven."""
    checks = snap.get("source_checks") or {}
    if snap.get("om_source_filter") != "WITHOUT REPLACEMENT" or not (checks.get("chip_signature") and checks.get("replacement_disjoint")):
        raise ReaderError("the snapshot's Source was not verified")
    return [dict(o, source="WITHOUT REPLACEMENT") for o in snap["orders"]]


def confirm_moves(reader, refs, to_queue, from_queue, at, path=st.DEFAULT_PATH, root=st.DEFAULT_ROOT):
    """Read-back after a person has moved orders: confirm a claim ONLY if the order is now in `to_queue` and no
    longer in `from_queue`. Anything else (still in the source, in both, in neither) stays claimed and is reported
    for a person; it is never confirmed or retried. A read error propagates and nothing is confirmed."""
    if to_queue not in DESTINATION.values():
        raise ValueError("unexpected destination queue")
    if from_queue not in ("New", "In Progress"):
        raise ValueError("unexpected source queue")
    claimed = set(st.handled_refs(path, root)) & set(refs)
    unknown = [r for r in refs if r not in claimed]
    if unknown:
        raise ValueError("only claimed orders can be confirmed: %s" % ", ".join(sorted(unknown)))
    pending = set(st.pending_claims(path, root))
    dest = {r["id"] for r in reader.read_rows(to_queue)[1]}
    src = {r["id"] for r in reader.read_rows(from_queue)[1]}
    result = {}
    for ref in refs:
        if ref not in pending:
            result[ref] = "already confirmed"
        elif ref in dest and ref not in src:
            st.confirm(ref, at, path, root)
            result[ref] = "confirmed"
        elif ref in src and ref in dest:
            result[ref] = "in both queues: a person checks"
        elif ref in src:
            result[ref] = "still in %s: not moved" % from_queue
        else:
            result[ref] = "in neither queue: a person checks"
    return result
