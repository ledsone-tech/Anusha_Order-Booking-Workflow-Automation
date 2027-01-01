"""Step 9 Book-from-DE flag update: LOCAL, dry-run by default, MOCK executor only.

LIVE_WRITES_BUILT is False and stays False: no real executor exists. The OM control that sets a Booking Flag has NOT been
found (the list page only has a remove icon on a flag badge; see unclear-rules U33), so nothing here can touch the OM.
The module imports no transport or driver. It takes two injected callables:
  read_order(order_id) -> {"flag": str, "country": str}      a fresh read of the order
  executor.set_flag(order_id, flag)                          the write (tests: a mock with is_mock=True)

Guards, all fail-closed (any doubt -> the order is refused or the whole run STOPS, nothing is retried):
  * dry-run is the default and calls neither read_order nor the executor;
  * executing needs (a) an executor marked is_mock (while LIVE_WRITES_BUILT is False), (b) an approval string bound to the
    EXACT plan (its run id), (c) a ledger;
  * the planned orders come only from `phase2_plan.plan_step9` output, are re-checked (country not one of the six, not
    unknown; flag is exactly Book from UK), have valid ids, no duplicates, and at most MAX_PER_RUN;
  * just before each write the order is re-read and must still match the plan; after it, it is read back and must show
    Book from DE; any mismatch STOPS the run;
  * the ledger records `attempted` BEFORE the write and `done` after the read-back, so a crash or a repeat run never
    writes the same order twice (an `attempted` entry without `done` needs a person).
"""
import hashlib
import json
import os
import re

import phase2_plan as p2

LIVE_WRITES_BUILT = False
TARGET_FLAG = "Book from DE"
ALLOWED_FROM_FLAGS = ("Book from UK",)          # the Step 9 list holds UK bookings; any other source flag goes to a person
MAX_PER_RUN = 10
APPROVAL_PREFIX = "APPROVED-STEP9-FLAG-UPDATE:"
_LIVE_ID = re.compile(r"\d{7}")
_MOCK_ID = re.compile(r"MOCK-\d{1,6}")


class Stop(Exception):
    """The run stops. Nothing further is attempted."""


def _stop(reason):
    return {"status": "STOP", "reason": reason, "writes_executed": 0}


def run_id(actions):
    body = json.dumps([[a["id"], a["from_flag"], TARGET_FLAG] for a in actions], separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def approval_for(actions):
    """The exact string a person must supply to execute THIS plan. Any change to the plan changes it."""
    return APPROVAL_PREFIX + run_id(actions)


def build_actions(step9, mock=False):
    """phase2_plan.plan_step9 output -> {"actions": [...], "refused": [...]} or a STOP. Pure; reads nothing."""
    if not isinstance(step9, dict) or step9.get("status") != "OK":
        return _stop("the Step 9 plan is not OK")
    if step9.get("flag_changes_executed") != 0 or step9.get("moves_executed") != 0:
        return _stop("the Step 9 plan reports executed changes")
    idre = _MOCK_ID if mock else _LIVE_ID
    seen, actions, refused = set(), [], [{"id": u["id"], "reason": "planner: " + u["reason"]} for u in step9.get("uncertain", [])]
    for c in step9.get("would_flag_to_DE", []):
        oid = c.get("id")
        kind, code = p2.norm_country(c.get("country"))
        if not isinstance(oid, str) or not idre.fullmatch(oid):
            refused.append({"id": oid, "reason": "not a valid order id"})
        elif oid in seen:
            refused.append({"id": oid, "reason": "duplicate in the plan"})
        elif kind in ("exception", "unknown"):
            refused.append({"id": oid, "reason": "country %r is excluded or unreadable" % c.get("country")})
        elif c.get("from_flag") not in ALLOWED_FROM_FLAGS:
            refused.append({"id": oid, "reason": "current flag %r is not %s: a person decides" % (c.get("from_flag"), ALLOWED_FROM_FLAGS)})
        else:
            actions.append({"id": oid, "country": c["country"], "from_flag": c["from_flag"]})
        seen.add(oid)
    dup = {r["id"] for r in refused if r["reason"] == "duplicate in the plan"}
    if dup:                                                         # a duplicated id is never written, not even once
        actions = [a for a in actions if a["id"] not in dup]
    if len(actions) > MAX_PER_RUN:
        return _stop("%d actions exceed the cap of %d per run: split the plan with a person" % (len(actions), MAX_PER_RUN))
    return {"status": "OK", "actions": actions, "refused": refused}


class Ledger:
    """Which orders were attempted / done, in a local JSON file (None = memory only). Never holds anything but ids."""

    def __init__(self, path=None):
        if path is not None and (not isinstance(path, str) or "://" in path):
            raise Stop("the ledger must be a local file")
        self.path, self.data = path, {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.data = json.load(fh)
            if not isinstance(self.data, dict) or any(v not in ("attempted", "done") for v in self.data.values()):
                raise Stop("the ledger file is not readable: a person must check it")

    def mark(self, oid, state):
        self.data[oid] = state
        if self.path:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh)
            os.replace(tmp, self.path)


def run(step9, *, mode="dry-run", executor=None, read_order=None, approval=None, ledger=None, sleep=None, mock=False, delay=2.0):
    """Dry-run by default. mode='execute' needs every guard in the module docstring."""
    built = build_actions(step9, mock=mock)
    if built["status"] != "OK":
        return built
    actions = built["actions"]
    out = {"status": "OK", "mode": mode, "run_id": run_id(actions), "planned": [dict(a, to_flag=TARGET_FLAG) for a in actions],
           "refused": built["refused"], "writes_executed": 0, "done": [], "skipped": []}
    if mode == "dry-run":
        out["approval_needed"] = approval_for(actions)
        return out
    if mode != "execute":
        return _stop("unknown mode")
    if not actions:
        return dict(out, status="OK", note="nothing to do")
    if not (callable(read_order) and executor is not None and callable(getattr(executor, "set_flag", None)) and ledger is not None):
        return _stop("execute needs read_order, an executor and a ledger")
    if not LIVE_WRITES_BUILT and getattr(executor, "is_mock", False) is not True:
        return _stop("live writes are not built: only a mock executor is accepted")
    if approval != approval_for(actions):
        return _stop("the approval string does not match this exact plan")
    if not isinstance(ledger, Ledger):
        return _stop("the ledger must be a Ledger")
    for a in actions:
        if ledger.data.get(a["id"]) == "attempted":
            return _stop("order %s was attempted before and is not confirmed: a person must check it" % a["id"])
    for n, a in enumerate(actions):
        oid = a["id"]
        if ledger.data.get(oid) == "done":
            out["skipped"].append({"id": oid, "reason": "already done (ledger)"})
            continue
        try:
            cur = read_order(oid)
            kind, _ = p2.norm_country(cur.get("country"))
            if cur.get("flag") != a["from_flag"] or cur.get("country") != a["country"] or kind in ("exception", "unknown"):
                raise Stop("order %s changed since the plan: flag %r country %r" % (oid, cur.get("flag"), cur.get("country")))
            ledger.mark(oid, "attempted")                            # BEFORE the write: a crash can never cause a second write
            executor.set_flag(oid, TARGET_FLAG)
            out["writes_executed"] += 1
            after = read_order(oid)
            if after.get("flag") != TARGET_FLAG:
                raise Stop("order %s read back as %r, not %s" % (oid, after.get("flag"), TARGET_FLAG))
            ledger.mark(oid, "done")
            out["done"].append(oid)
        except Stop as e:
            return dict(out, status="STOP", reason=str(e), not_attempted=[x["id"] for x in actions[n + 1:]])
        except Exception as e:                                       # any surprise: stop, never retry
            return dict(out, status="STOP", reason="unexpected %s: %s" % (type(e).__name__, e), not_attempted=[x["id"] for x in actions[n + 1:]])
        if sleep and n < len(actions) - 1:
            sleep(delay)
    return out
