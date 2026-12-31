"""Automatic execution for Steps 2, 4 and 5: ONE pass per call, DISABLED unless a person has switched it on.

Nothing here schedules, loops or deploys: a person (or a scheduler a person sets up and approves separately) calls `run_once`.
It is disabled by default and never creates its own switch. It does NOTHING (not even a read of the OM) unless
`state/auto.json` exists and says exactly:

    {"enabled": "PHASE1_AUTO_ENABLED_BY_PERSON", "pilot_passed": true, "max_moves_per_run": <1..5>}

`pilot_passed` is written by the person after the one-order pilot passed. `max_moves_per_run` above 1 additionally needs
the full-activation token (`phase1_run.FULL_ACTIVATION_TOKEN`) passed by the caller. Even when enabled, `dry_run=True` is
the default: a live pass needs dry_run=False, allow_live=True and OM_MOVE_LIVE=1, and its per-order approval text is
derived from the dry run's verified ids ONLY because the switch file is the person's standing approval. Any failure in a
step stops the remaining steps (no retry). Steps 1 and 3 are not automated (Assist and Manual).
"""
import json
import os

import activation_store as st
import hold_move as hm
import phase1_run as pr

AUTO_FILE = os.path.join(st.DEFAULT_ROOT, "state", "auto.json")
SWITCH = "PHASE1_AUTO_ENABLED_BY_PERSON"
STEP_ORDER = (2, 4, 5)


def switch_state(path=AUTO_FILE):
    """(enabled, max_moves, why). Anything unreadable, missing or partial is DISABLED."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError):
        return False, 0, "no switch file"
    if not isinstance(cfg, dict):
        return False, 0, "switch file unreadable"
    if cfg.get("enabled") != SWITCH:
        return False, 0, "not enabled"
    if cfg.get("pilot_passed") is not True:
        return False, 0, "the pilot has not been recorded as passed"
    mx = cfg.get("max_moves_per_run")
    if not isinstance(mx, int) or isinstance(mx, bool) or not 1 <= mx <= 5:
        return False, 0, "max_moves_per_run must be 1 to 5"
    return True, mx, "enabled"


def run_once(reader, mover=None, *, numbers_by_step=None, auto_path=AUTO_FILE, path=st.DEFAULT_PATH, root=st.DEFAULT_ROOT,
             dry_run=True, allow_live=False, env=None, full_activation=None):
    enabled, mx, why = switch_state(auto_path)
    if not enabled:
        return {"status": "DISABLED", "reason": why, "steps": {}}
    if mx > 1 and full_activation != pr.FULL_ACTIVATION_TOKEN:
        return {"status": "DISABLED", "reason": "more than one move per run needs the full-activation token", "steps": {}}
    results = {}
    for step in STEP_ORDER:
        numbers = (numbers_by_step or {}).get(step)
        if step in (4, 5) and not numbers:
            results[step] = {"status": "SKIPPED", "reason": "no order-number list for this step"}
            continue
        try:
            plan = pr.run_step(step, reader, None, path=path, root=root, numbers=numbers, dry_run=True, max_moves=mx)
            if dry_run or plan.get("status") != "VERIFIED_DRY_RUN":
                results[step] = plan
                continue
            results[step] = pr.run_step(step, reader, mover, path=path, root=root, numbers=numbers, dry_run=False,
                                        allow_live=allow_live, env=env, approval=hm.approval_for(plan["orders"]),
                                        full_activation=full_activation, max_moves=mx)
        except Exception as e:                                # a failed step stops the rest; nothing is retried
            results[step] = {"status": "STOPPED", "reason": str(e)}
            return {"status": "STOPPED", "reason": "step %d: %s" % (step, e), "steps": results}
    return {"status": "DONE", "reason": "enabled", "steps": results}
