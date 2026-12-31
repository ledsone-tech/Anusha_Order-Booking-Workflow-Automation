"""Persistent activation baseline and handled-order tracking (local files only).

This module NEVER touches the OM: no network, no browser, no login. It only reads and writes one
local JSON state file inside the project (default `state/activation.json`, git-ignored because it
holds real order references). The planners stay write-free and read the result through
`activation_for_snapshot()`.

Fail-closed rules:
- The baseline is written once and never overwritten or edited (a SHA-256 digest detects tampering).
- An order must be CLAIMED before a person presses Move and CONFIRMED after the read-back. A claim
  that is never confirmed (a crash, a doubt) still counts as handled, so it is never re-planned:
  no blind retry (CLAUDE.md section 4.4). `pending_claims()` lists them for a person.
- A baseline order can never be claimed. An order can be claimed only once.
- Any unreadable, inconsistent or locked state raises StoreError; callers must stop.
- Times are naive OM local times (no timezone), the same as the planners compare.
"""
import hashlib
import json
import os
import re
import sys
from datetime import datetime

VERSION = 1
# Queues the planners act on or can move orders into. Dispatched (over a million orders) is not
# listed: an old dispatched order that reappeared would be caught by the created_at check instead.
REQUIRED_QUEUES = ("New", "Queue", "In Progress", "Packing", "Hold", "Don't send")
ALLOWED_STEPS = (2, 4, 5)                  # the steps that move orders
BASELINE_MAX_SPAN_SECONDS = 900            # captures must be taken within 15 min before activation
_ID = re.compile(r"\d{7}")                # OM internal order id, as in /order/<id>
DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(DEFAULT_ROOT, "state", "activation.json")


class StoreError(Exception):
    """Anything uncertain. Stop; a person decides."""


# --------------------------------------------------------------------------- helpers
def _safe_path(path, root):
    if "://" in str(path):
        raise StoreError("local files only (no URLs)")
    try:
        root_real = os.path.realpath(root)
        full = os.path.realpath(path)
        if os.path.commonpath([root_real, full]) != root_real:
            raise StoreError("path is outside the allowed folder")
    except ValueError:
        raise StoreError("path is outside the allowed folder")
    return full


def _time(raw, what):
    try:
        t = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        raise StoreError("%s is missing or unreadable" % what)
    if t.tzinfo is not None:
        raise StoreError("%s must be a naive OM local time (no timezone)" % what)
    return t


def _check_refs(refs, what):
    if not isinstance(refs, list) or not refs:
        raise StoreError("%s must be a non-empty list" % what)
    for r in refs:
        if not isinstance(r, str) or not r or r != r.strip():
            raise StoreError("%s holds an invalid reference" % what)
    if len(set(refs)) != len(refs):
        raise StoreError("%s holds duplicates" % what)


def _check_kind(refs, kind, mx):
    """ref_kind 'internal_id': refs are 7-digit OM ids and max_id (the high-water mark) is at least
    the largest baseline id. 'opaque': any reference, used by tests."""
    if kind not in ("opaque", "internal_id"):
        raise StoreError("ref_kind is missing or unknown")
    if mx is not None and (not isinstance(mx, int) or isinstance(mx, bool) or mx < 0):
        raise StoreError("max_id is invalid")
    if kind == "internal_id":
        if mx is None or any(not _ID.fullmatch(r) for r in refs) or mx < max(int(r) for r in refs):
            raise StoreError("internal-id baseline is inconsistent (ids or high-water mark)")


def _digest(activated_at, refs, max_id=None, ref_kind="opaque"):
    blob = json.dumps({"activated_at": activated_at, "baseline_refs": sorted(refs),
                       "max_id": max_id, "ref_kind": ref_kind},
                      sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class _Lock:
    """One writer at a time. An existing lock (even a stale one) refuses: a person must look."""

    def __init__(self, full):
        self.path = full + ".lock"
        self.fd = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        try:
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise StoreError("state is locked by another run (or a crashed one): a person must check")
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
        if os.path.exists(self.path):
            os.remove(self.path)
        return False


def _write_atomic(full, data):
    tmp = full + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, full)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# --------------------------------------------------------------------------- load
def load(path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """Read and fully validate the state. Raises StoreError on anything off."""
    full = _safe_path(path, root)
    if not os.path.isfile(full):
        raise StoreError("no activation state: nothing may be processed")
    try:
        with open(full, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        raise StoreError("state file unreadable")
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise StoreError("state file has an unknown format or version")
    activated = _time(data.get("activated_at"), "activated_at")
    _check_refs(data.get("baseline_refs"), "baseline_refs")
    kind, mx = data.get("ref_kind"), data.get("max_id")
    _check_kind(data["baseline_refs"], kind, mx)
    if data.get("baseline_sha256") != _digest(data["activated_at"], data["baseline_refs"], mx, kind):
        raise StoreError("baseline digest mismatch: the baseline was edited")
    if not isinstance(data.get("approved_by"), str) or not data["approved_by"].strip():
        raise StoreError("approved_by is missing")
    handled = data.get("handled")
    if not isinstance(handled, dict):
        raise StoreError("handled record is missing")
    base = set(data["baseline_refs"])
    for ref, e in handled.items():
        if not isinstance(ref, str) or not ref or ref in base:
            raise StoreError("handled record holds an invalid or historical reference")
        if kind == "internal_id" and (not _ID.fullmatch(ref) or int(ref) <= mx):
            raise StoreError("handled record holds an id at or below the high-water mark")
        if not isinstance(e, dict) or e.get("state") not in ("claimed", "confirmed") \
                or e.get("step") not in ALLOWED_STEPS:
            raise StoreError("handled record holds an invalid entry")
        if _time(e.get("claimed_at"), "claimed_at") < activated:
            raise StoreError("a claim is dated before activation")
        if e["state"] == "confirmed" and _time(e.get("confirmed_at"), "confirmed_at") < _time(e["claimed_at"], "claimed_at"):
            raise StoreError("a confirmation is dated before its claim")
    return data


# --------------------------------------------------------------------------- baseline
def build_baseline(captures, activated_at):
    """captures: one per required queue, each {"queue","count","refs","captured_at"}, read by a person
    from the OM across ALL pages. Returns the baseline. Raises if a capture could be incomplete."""
    act = _time(activated_at, "activated_at")
    if not isinstance(captures, list):
        raise StoreError("captures must be a list")
    seen_queues, union, overlap, sizes, earliest = [], set(), set(), {}, act
    for c in captures:
        if not isinstance(c, dict):
            raise StoreError("a capture is malformed")
        q = c.get("queue")
        if q not in REQUIRED_QUEUES:
            raise StoreError("unknown queue in captures: %s" % (q,))
        if q in seen_queues:
            raise StoreError("queue captured twice: %s" % q)
        seen_queues.append(q)
        refs = c.get("refs")
        if not isinstance(refs, list):
            raise StoreError("refs missing for %s" % q)
        if refs:
            _check_refs(refs, "refs of %s" % q)
        if c.get("count") != len(refs):
            raise StoreError("%s: displayed count %s != refs read %s (a page may be missing)"
                             % (q, c.get("count"), len(refs)))
        taken = _time(c.get("captured_at"), "captured_at of %s" % q)
        if taken > act:
            raise StoreError("%s was captured after activation" % q)
        earliest = min(earliest, taken)
        for r in refs:
            (overlap if r in union else union).add(r)
        sizes[q] = len(refs)
    missing = [q for q in REQUIRED_QUEUES if q not in seen_queues]
    if missing:
        raise StoreError("queues not captured: %s" % ", ".join(missing))
    if (act - earliest).total_seconds() > BASELINE_MAX_SPAN_SECONDS:
        raise StoreError("captures are older than %d s before activation" % BASELINE_MAX_SPAN_SECONDS)
    if not union:
        raise StoreError("the captured baseline is empty")
    return {"baseline_refs": sorted(union), "queues": sizes, "moved_during_capture": sorted(overlap)}


def create_activation(baseline_refs, activated_at, approved_by, path=DEFAULT_PATH, root=DEFAULT_ROOT,
                      *, max_id=None, ref_kind="opaque"):
    """Write the baseline ONCE. Refuses if a state already exists (never overwritten)."""
    full = _safe_path(path, root)
    _time(activated_at, "activated_at")
    _check_refs(baseline_refs, "baseline_refs")
    _check_kind(baseline_refs, ref_kind, max_id)
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise StoreError("approved_by (the person who approved activation) is required")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with _Lock(full):
        if os.path.exists(full):
            raise StoreError("an activation state already exists: it is never overwritten")
        data = {"version": VERSION, "activated_at": activated_at, "approved_by": approved_by.strip(),
                "baseline_refs": sorted(baseline_refs), "ref_kind": ref_kind, "max_id": max_id,
                "baseline_sha256": _digest(activated_at, baseline_refs, max_id, ref_kind),
                "handled": {}}
        _write_atomic(full, data)
    return load(path, root)


def create_from_capture(result, activated_at, approved_by, path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """Create the activation from a validated `baseline_capture.build_baseline_from_passes()` result.
    Internal-id mode: the high-water mark is the largest id seen in either pass."""
    if not isinstance(result, dict) or "baseline_refs" not in result or "max_id" not in result:
        raise StoreError("not a validated capture result")
    return create_activation(result["baseline_refs"], activated_at, approved_by, path, root,
                             max_id=result["max_id"], ref_kind="internal_id")


# --------------------------------------------------------------------------- handled tracking
def claim(ref, step, at, path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """Record an order as handled BEFORE a person presses Move. Once only; never a baseline order."""
    full = _safe_path(path, root)
    if not isinstance(ref, str) or not ref or ref != ref.strip():
        raise StoreError("invalid reference")
    if step not in ALLOWED_STEPS:
        raise StoreError("step must be one of %s" % (ALLOWED_STEPS,))
    t = _time(at, "claim time")
    with _Lock(full):
        data = load(path, root)
        if data["ref_kind"] == "internal_id" and (not _ID.fullmatch(ref) or int(ref) <= data["max_id"]):
            raise StoreError("not a valid new internal id (at or below the high-water mark means historical)")
        if ref in data["baseline_refs"]:
            raise StoreError("historical order (in the baseline): never handled")
        if ref in data["handled"]:
            raise StoreError("already claimed or handled: never retried")
        if t < _time(data["activated_at"], "activated_at"):
            raise StoreError("claim time is before activation")
        before = dict(data["handled"])
        data["handled"][ref] = {"state": "claimed", "step": step, "claimed_at": at}
        if any(data["handled"].get(k) != v for k, v in before.items()):
            raise StoreError("handled record must be append-only")
        _write_atomic(full, data)


def confirm(ref, at, path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """Mark a claimed order confirmed, after the person has read it back in the OM."""
    full = _safe_path(path, root)
    t = _time(at, "confirmation time")
    with _Lock(full):
        data = load(path, root)
        e = data["handled"].get(ref)
        if e is None or e["state"] != "claimed":
            raise StoreError("only a claimed, unconfirmed order can be confirmed")
        if t < _time(e["claimed_at"], "claimed_at"):
            raise StoreError("confirmation is before its claim")
        e["state"] = "confirmed"
        e["confirmed_at"] = at
        _write_atomic(full, data)


# --------------------------------------------------------------------------- read side
def handled_refs(path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """Claimed AND confirmed: an unconfirmed claim is still handled (fail closed)."""
    return sorted(load(path, root)["handled"])


def pending_claims(path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """Claimed but never confirmed: a person must check these in the OM. Never retried."""
    return sorted(r for r, e in load(path, root)["handled"].items() if e["state"] == "claimed")


def activation_for_snapshot(path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """The `activation` block the planners read from a snapshot."""
    d = load(path, root)
    out = {"activated_at": d["activated_at"], "baseline_refs": list(d["baseline_refs"]),
           "handled_refs": sorted(d["handled"])}
    if d["max_id"] is not None:
        out["max_id"] = d["max_id"]
    return out


def unsafe_to_move(refs, path=DEFAULT_PATH, root=DEFAULT_ROOT):
    """Last check before a person presses Move: any ref that is historical or already handled."""
    d = load(path, root)
    base = set(d["baseline_refs"])
    problems = []
    for r in refs:
        if r in base:
            problems.append({"ref": r, "problem": "historical: in the activation baseline"})
        elif d["max_id"] is not None and r.isdigit() and int(r) <= d["max_id"]:
            problems.append({"ref": r, "problem": "historical: id at or below the high-water mark"})
        elif r in d["handled"]:
            problems.append({"ref": r, "problem": "already %s" % d["handled"][r]["state"]})
    return problems


# --------------------------------------------------------------------------- read-only status
def main(argv):
    if len(argv) not in (2, 3) or argv[1] != "status":
        print("usage: activation_store.py status [state file]   (read-only; prints counts only)")
        return 2
    try:
        d = load(argv[2]) if len(argv) == 3 else load()
    except StoreError as e:
        print("STATE NOT USABLE: %s" % e)
        return 2
    pending = [r for r, x in d["handled"].items() if x["state"] == "claimed"]
    print("activated_at: %s | approved_by: %s | baseline orders: %d | handled: %d | unconfirmed claims: %d"
          % (d["activated_at"], d["approved_by"], len(d["baseline_refs"]), len(d["handled"]), len(pending)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
