"""Phase 1 (Steps 2, 4, 5) end to end: read -> plan -> verify in the filtered view -> claim -> guarded Move -> read back -> confirm.

Everything here is a library built from the existing, tested pieces. It does not open a browser or a socket itself: the
caller supplies a read-only `OMReader` and (for a live run) a mover. LIVE WRITES ARE OFF BY DEFAULT: `dry_run=True` presses
nothing, and a live run needs ALL of: dry_run=False, allow_live=True, OM_MOVE_LIVE=1, `approval == approved:<exact ids>`,
and, for more than ONE order, `full_activation == FULL_ACTIVATION_TOKEN` (the pilot is always one order). The activation
record (`state/activation.json`) is only a baseline for the arrival guard and the handled-order store: nothing in this
module, or in `hold_move`, reads it to switch anything on.

ORDER OF A RUN
 1. inputs and plan: Step 2 `integration.step2_inputs` + `step02_plan`; Step 4/5 `integration.plan_inputs` + planners.
 2. every planned id must pass `activation_store.unsafe_to_move` (not baseline, not handled).
 3. the view is filtered to the step's Source (verified chip), the rows are read FRESH, and the planner's own re-read check
    must show every planned order still exactly once in its queue.
 4. `hold_move.execute` is run as a DRY RUN first (all checks, no press).
 5. live only: each order is CLAIMED in the store (append-only, once), then `hold_move.execute` presses.
 6. the filter is cleared (verified) and `integration.confirm_moves` confirms only orders now in Hold and gone from the source.
A claim whose move cannot be proven stays claimed for a person; nothing is ever retried.
"""
import os
from datetime import datetime, timedelta

import activation_store as st
import hold_move as hm
import integration as it
import om_reader as rd
import step02_plan as s2
import step04_plan as s4
import step05_plan as s5

FULL_ACTIVATION_TOKEN = "FULL_PHASE1_ACTIVATION_APPROVED"
STEP_SOURCE = {2: "WITHOUT REPLACEMENT", 4: "FAIRE", 5: "AVASAM"}


# The OM shows times in UTC (seen 2026-12-31: an order first listed at 10:57 local was "Created At" 05:10 on this PC, whose zone is
# UTC+5:30, and the next one 05:30 = 11:00 local, listed at 11:08). The activation time is recorded on THIS machine's clock, so the
# planners get it converted into OM time; otherwise every new order looks "created before activation". Set OM_UTC_OFFSET_MINUTES to
# change the OM's zone (default 0 = UTC).
PC_UTC_OFFSET_MINUTES = None          # None = this machine's current offset; tests pin it


def om_activation(activation, env=None):
    e = os.environ if env is None else env
    try:
        om = int(e.get("OM_UTC_OFFSET_MINUTES", "0"))
    except ValueError:
        raise RunRefused("OM_UTC_OFFSET_MINUTES must be a whole number of minutes")
    pc = PC_UTC_OFFSET_MINUTES
    if pc is None:
        pc = int(datetime.now().astimezone().utcoffset().total_seconds() // 60)
    shifted = datetime.fromisoformat(activation["activated_at"]) - timedelta(minutes=pc - om)
    return dict(activation, activated_at=shifted.isoformat(timespec="seconds"))


class RunRefused(hm.MoveRefused):
    """A Phase 1 precondition failed. Nothing was pressed by this run."""


def readback_rows_fn(reader, queue):
    """For the mover's read-back: the order ids now in Hold and in the source queue, one row per appearance."""
    def rows():
        out = []
        for q in (queue, "Hold"):                    # source first: a lone moved order would otherwise look like a stale copy of the source page
            out += [{"id": r["id"], "ref": r["id"], "status": q} for r in reader.read_rows(q)[1]]
        return out
    return rows


def _plan(step, reader, activation, numbers):
    if step == 2:
        snap = it.step2_inputs(reader, activation)
        return s2.plan(snap, s2.CONFIRMED_MODE, reader.clock()), "New"
    if step in (4, 5):
        snap, expected, _ = it.plan_inputs(reader, step, numbers, activation)
        if step == 4:
            return s4.plan(snap, "expected_list_only", expected, now=reader.clock()), "New"
        plan = s5.plan(snap, reader.clock())
        queues = {m["from_status"] for m in plan.get("to_move", [])}
        if len(queues) > 1:
            raise RunRefused("planned orders sit in different queues; a pilot handles one queue at a time")
        return plan, (queues.pop() if queues else "In Progress")
    raise RunRefused("only Steps 2, 4 and 5 move orders")


def _key(step):
    return hm.STEPS[step]["key"]


def run_step(step, reader, mover=None, *, path=st.DEFAULT_PATH, root=st.DEFAULT_ROOT, numbers=None, dry_run=True,
             allow_live=False, env=None, approval=None, full_activation=None, max_moves=1):
    if step not in STEP_SOURCE:
        raise RunRefused("only Steps 2, 4 and 5 move orders")
    if not dry_run and max_moves != 1 and full_activation != FULL_ACTIVATION_TOKEN:
        raise RunRefused("more than one live move needs the separate full-activation approval")
    activation = om_activation(st.activation_for_snapshot(path, root), env)       # planners compare in OM time
    plan, queue = _plan(step, reader, activation, numbers)
    if plan.get("status") != "OK":
        raise RunRefused("the plan is not OK: %s" % plan.get("reason"))
    key = _key(step)
    ids = [m[key] for m in plan.get("to_move", [])]
    if not ids:
        return {"step": step, "status": "NOTHING_TO_MOVE", "overall": plan.get("overall"), "orders": [], "moved": []}
    bad = st.unsafe_to_move(ids, path, root)
    if bad:
        raise RunRefused("unsafe to move: %s" % bad)
    source = STEP_SOURCE[step]
    reader.apply_source_filter(source, queue)               # the move happens in this verified, filtered view
    try:
        _, rows = reader.read_rows(queue)
        fresh = [{"id": r["id"], "ref": r["id"], "status": queue, "source": source, "country": r["country"], "flag": r["flag"]}
                 for r in rows]
        planner_check = {2: s2.reread_check, 4: s4.reread_check, 5: s5.reread_check}[step]
        problems = planner_check(plan["to_move"], fresh, key=key)
        if problems:
            raise RunRefused("the fresh read disagrees with the plan: %s" % problems)
        chips = [rd.source_chip_label(source)]               # apply_source_filter has just verified exactly this chip
        hm.execute(step, plan, fresh, chips, dry_run=True, max_moves=max_moves)           # every check, no press
        if dry_run:
            report = {"step": step, "status": "VERIFIED_DRY_RUN", "orders": ids, "moved": [], "queue": queue}
        else:
            if mover is None:
                raise RunRefused("no mover supplied")
            hm.require_live(plan, ids, allow_live, env, approval)      # the gates BEFORE any claim is recorded
            if hasattr(mover, "set_readback"):
                mover.set_readback(readback_rows_fn(reader, queue))    # the read-back must exist BEFORE the press
            at = reader.clock().isoformat(timespec="seconds")
            for i in ids:
                st.claim(i, step, at, path, root)             # recorded BEFORE the press; never retried
            report = hm.execute(step, plan, fresh, chips, mover=mover, dry_run=False, allow_live=allow_live, env=env,
                                approval=approval, max_moves=max_moves)
            report["queue"] = queue
    finally:
        try:
            try:
                reader.read_rows(queue)                       # back to the source list (the read-back left the view on Hold)
            except rd.ReaderError:
                pass                                          # clear_filters below then reports what it cannot verify
            reader.clear_filters(queue)                       # verified; if it cannot be, the reader stays dirty and says so
        except rd.ReaderError:
            if reader._filter is not None:
                raise
    if not dry_run:
        report["confirmed"] = it.confirm_moves(reader, ids, "Hold", queue, reader.clock().isoformat(timespec="seconds"), path, root)
    return report
