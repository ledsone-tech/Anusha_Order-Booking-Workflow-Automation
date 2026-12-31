"""Guarded Move -> Hold for Steps 2, 4 and 5. LOCAL ONLY: live execution is DISABLED and nothing here is wired to the browser driver.

WHAT IT IS
A fail-closed executor that takes the output of the existing planners (step02_plan / step04_plan / step05_plan) and a
`mover` object offering the on-screen primitives, and moves orders to Hold only if EVERY check passes. The real OM mover
does not exist yet (`OMMover` refuses everything), the driver's click whitelist is unchanged, and `execute` is a dry run
unless a person supplies all of: allow_live=True, OM_MOVE_LIVE=1, and an approval string naming the exact order IDs.

CHECKS BEFORE ANY PRESS (each failure raises MoveRefused; nothing is retried)
1. The plan is OK, not WAIT/REVIEW-blocked, and its `moves_executed` is 0; at most MAX_MOVES orders (default 1: the pilot).
2. Each order has a verified ID, appears EXACTLY once in a FRESH read, in the expected queue, with the expected source:
   Step 2: New, source WITHOUT REPLACEMENT, country UK/DE/FR/NL (Lakshi's final rule: no Booking Flag needed; a contradicting flag still stops it) (step02_plan rule);
   Step 4: New, source FAIRE;  Step 5: source AVASAM, in the queue the plan recorded (`from_status`, New or In Progress).
3. The page's active filter chips are EXACTLY STEP_CHIPS[step] (Step 2: one empty-label chip = WITHOUT REPLACEMENT, whose
   Source was proven by integration.step2_inputs; its flag and country conditions are checked on every row). Any other chip
   stops the run.
4. The selection holds exactly that one order; the Move dialog says 1 selected; the destination is SET to Hold explicitly
   (the OM default is Inprogress) and READ BACK as Hold before the confirm button is pressed.
5. After the press the order is read back: it must be in Hold and gone from its source queue. If not, the run stops and
   reports FAIL. No retry, ever.
Any failure before the confirm: the dialog is cancelled and the selection cleared. After the confirm: stop and report.
"""
import os

import step02_plan as s2
import step04_plan as s4
import step05_plan as s5

LIVE_ENV = "OM_MOVE_LIVE"
MAX_MOVES = 1
DESTINATION = "Hold"
STEP_CHIPS = {2: [""], 4: ["FAIRE"], 5: ["AVASAM"]}   # the active chips the OM view must show. Step 2: only the Source chip (WITHOUT
# REPLACEMENT shows an EMPTY label, U24); its Booking Flag and Country conditions are verified ON EVERY ROW, not as OM chips.
STEPS = {
    2: {"key": "id", "source": s2.SOURCE, "queues": ("New",)},
    4: {"key": "ref", "source": s4.SOURCE, "queues": (s4.STATUS,)},
    5: {"key": "ref", "source": s5.SOURCE, "queues": s5.MOVABLE_FROM},
}


class MoveRefused(Exception):
    """A check failed. Nothing further is pressed and nothing is retried."""


class OMMover:
    """The real OM mover. NOT IMPLEMENTED on purpose: live execution stays disabled until a separately approved change."""

    def __init__(self, *a, **kw):
        raise MoveRefused("use om_driver.OMMoveDriver (gated by allow_live, OM_READER_LIVE=1 and OM_MOVE_LIVE=1); this stub never moves anything")


def approval_for(refs):
    """The exact text a person must supply to allow a live run for exactly these order IDs."""
    return "approved:" + ",".join(sorted(refs))


def _live_gate(allow_live, env, approval, refs):
    if allow_live is not True or (os.environ if env is None else env).get(LIVE_ENV) != "1":
        raise MoveRefused("live moves are off: need allow_live=True and %s=1, set by a person" % LIVE_ENV)
    if approval != approval_for(refs):
        raise MoveRefused("the approval text does not name exactly these orders")


def require_live(plan, ids, allow_live, env, approval):
    """Every live gate in one place, checkable BEFORE anything is claimed or pressed. Raises MoveRefused."""
    if not plan.get("live_ready"):
        raise MoveRefused("the plan has no arrival guard or age check (live_ready is false)")
    _live_gate(allow_live, env, approval, ids)


def _verify_row(step, item, rows):
    cfg = STEPS[step]
    key = cfg["key"]
    ident = item.get(key)
    if not isinstance(ident, str) or not ident.strip():
        raise MoveRefused("a planned order has no verified ID")
    hits = [r for r in rows if r.get(key) == ident]
    if len(hits) != 1:
        raise MoveRefused("%s: expected exactly one fresh row, found %d" % (ident, len(hits)))
    row = hits[0]
    expected_queue = item.get("from_status") if step == 5 else cfg["queues"][0]
    if row.get("status") not in cfg["queues"] or row.get("status") != expected_queue:
        raise MoveRefused("%s: queue is %s, expected %s" % (ident, row.get("status"), expected_queue))
    if row.get("source") != cfg["source"]:
        raise MoveRefused("%s: source is %s, expected %s" % (ident, row.get("source"), cfg["source"]))
    if step == 2:
        bucket, why = s2._classify(row, s2.CONFIRMED_MODE)
        if bucket != "move":
            raise MoveRefused("%s: not eligible under the confirmed rule (%s)" % (ident, why))
    return ident


def _check_plan(step, plan):
    if step not in STEPS:
        raise MoveRefused("only Steps 2, 4 and 5 may move orders")
    if not isinstance(plan, dict) or plan.get("status") != "OK":
        raise MoveRefused("the plan is not OK")
    if plan.get("moves_executed") != 0:
        raise MoveRefused("the plan claims moves were already executed")
    if step == 2 and plan.get("mode") != s2.CONFIRMED_MODE:
        raise MoveRefused("Step 2 plan was not made with the confirmed rule")
    if step == 2 and plan.get("source_verified") is not True:
        raise MoveRefused("Step 2's WITHOUT REPLACEMENT Source was not verified (chip signature and REPLACEMENT exclusion)")
    if step in (4, 5) and plan.get("overall") not in ("READY_TO_PLAN",):
        raise MoveRefused("the plan is not ready (%s)" % plan.get("overall"))
    if not plan.get("to_move"):
        raise MoveRefused("nothing to move")
    if plan.get("ambiguous") or plan.get("review"):
        raise MoveRefused("the plan still has ambiguous or review orders; a person must settle them first")
    return plan["to_move"]


def execute(step, plan, fresh_rows, chips, expected_chips=None, mover=None, dry_run=True, allow_live=False,
            env=None, approval=None, max_moves=MAX_MOVES):
    """Move the planned orders to Hold, one at a time, or (default) only verify and describe. Returns a report dict."""
    items = _check_plan(step, plan)
    if not isinstance(max_moves, int) or isinstance(max_moves, bool) or not 1 <= max_moves <= 5:
        raise MoveRefused("max_moves must be 1 to 5")
    if len(items) > max_moves:
        raise MoveRefused("%d orders planned, the cap is %d" % (len(items), max_moves))
    ids = [_verify_row(step, it, fresh_rows) for it in items]
    if len(set(ids)) != len(ids):
        raise MoveRefused("an order is planned twice")
    if expected_chips is not None and list(expected_chips) != STEP_CHIPS[step]:
        raise MoveRefused("expected chips %s are not the ones this step requires (%s)" % (list(expected_chips), STEP_CHIPS[step]))
    if list(chips) != STEP_CHIPS[step]:
        raise MoveRefused("the active filters are %s, expected %s" % (list(chips), STEP_CHIPS[step]))
    report = {"step": step, "orders": ids, "destination": DESTINATION, "mode": "DRY RUN" if dry_run else "LIVE",
              "moved": [], "verified": [], "status": "VERIFIED_DRY_RUN"}
    if dry_run:
        return report
    require_live(plan, ids, allow_live, env, approval)
    if mover is None:
        raise MoveRefused("no mover supplied")
    report["status"] = "MOVED"
    for ident in ids:
        _move_one(step, ident, mover, report)
    return report


def _clean_up(mover):
    for fn in ("cancel_dialog", "clear_selection"):
        try:
            getattr(mover, fn)()
        except Exception:
            pass


def _move_one(step, ident, mover, report):
    key = STEPS[step]["key"]
    try:
        mover.select_order(ident)
        if list(mover.selected_orders()) != [ident]:
            raise MoveRefused("%s: the selection is not exactly this one order" % ident)
        mover.open_move_dialog()
        dialog = mover.read_dialog()
        if dialog.get("selected_count") != 1:
            raise MoveRefused("%s: the Move dialog does not show exactly 1 selected" % ident)
        mover.set_destination(DESTINATION)
        if mover.read_destination() != DESTINATION:
            raise MoveRefused("%s: the destination did not read back as Hold" % ident)
    except Exception:
        _clean_up(mover)
        raise
    mover.confirm()                                        # the only data-changing press; never repeated
    report["moved"].append(ident)
    after = [r for r in mover.fresh_rows() if r.get(key) == ident]
    if len(after) != 1 or after[0].get("status") != "Hold":
        report["status"] = "FAIL"
        raise MoveRefused("%s: read-back does not show it in Hold; STOP, no retry, a person checks the OM" % ident)
    report["verified"].append(ident)
