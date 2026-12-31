"""Activation baseline capture: validate a reading of the OM queues and build the baseline (local only).

This module never touches the OM: no network, no browser, no login, no writes. A person (or a
separately approved read-only tool) reads each queue page by page and the order links' targets
(`/order/<7-digit internal id>`, verified read-only on the New, Hold and In Progress lists). That
reading is passed here as local JSON. Two passes are required.

A pass (JSON):
  {"captured_from": ISO, "captured_to": ISO,
   "queues": {"New": {"badge": 57, "pages": [{"page": 1, "pages_total": 2, "showing": 50,
                                               "hrefs": ["/order/9100001", ...]}, ...]}, ...}}

Fail closed. Nothing is accepted if:
- a queue is missing or unknown, a badge is not a whole number, or a page is missing, repeated, or
  disagrees about the number of pages;
- a full page does not hold exactly 50 links, or the last page does not hold the remainder, or the
  total does not equal the queue's displayed count (a page was cut short or the queue changed);
- a link is not exactly `/order/<7 digits>` (full URLs, other paths, other lengths), or an id repeats
  inside a queue;
- the second pass reveals an order OLDER than the newest one the first pass saw: the first pass
  missed an existing order (ids rise with creation; this assumption is checked this way, not trusted);
- the passes are too long, out of order, not before activation, or span more than 20 minutes.
Orders that arrive or leave between the passes are expected: the baseline is the UNION of both, so
anything seen in either pass counts as existing.
"""
import json
import math
import re
import sys
from datetime import datetime

# Must equal activation_store.REQUIRED_QUEUES (a test checks it).
REQUIRED_QUEUES = ("New", "Queue", "In Progress", "Packing", "Hold", "Don't send")
PAGE_SIZE = 50                    # the OM page holds 50 orders (seen live: badge 52, "Showing 50")
PASS_MAX_SECONDS = 600
TOTAL_SPAN_SECONDS = 1200
_HREF = re.compile(r"/order/(\d{7})")


class CaptureError(Exception):
    """The reading cannot be trusted. Capture again; do not activate."""


def _time(raw, what):
    try:
        t = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        raise CaptureError("%s is missing or unreadable" % what)
    if t.tzinfo is not None:
        raise CaptureError("%s must be a naive OM local time (no timezone)" % what)
    return t


def parse_href(href):
    """'/order/1234567' -> '1234567'. Anything else is refused."""
    if not isinstance(href, str) or "://" in href:
        raise CaptureError("a link is not a relative /order/<id> path")
    m = _HREF.fullmatch(href)
    if not m:
        raise CaptureError("a link is not of the form /order/<7 digits>")
    return m.group(1)


def _whole(n):
    return isinstance(n, int) and not isinstance(n, bool) and n >= 0


def _assemble_queue(name, q):
    if not isinstance(q, dict) or not _whole(q.get("badge")):
        raise CaptureError("%s: the displayed count is missing or not a whole number" % name)
    badge, pages = q["badge"], q.get("pages")
    if not isinstance(pages, list):
        raise CaptureError("%s: pages missing" % name)
    if badge == 0:
        if any(p.get("hrefs") for p in pages if isinstance(p, dict)):
            raise CaptureError("%s: displayed count is 0 but links were read" % name)
        return []
    need = math.ceil(badge / PAGE_SIZE)
    numbers = []
    for p in pages:
        if not isinstance(p, dict) or not isinstance(p.get("page"), int) or isinstance(p.get("page"), bool):
            raise CaptureError("%s: a page is malformed" % name)
        if p.get("pages_total") != need:
            raise CaptureError("%s: a page reports %s pages, the count needs %d" % (name, p.get("pages_total"), need))
        numbers.append(p["page"])
    if sorted(numbers) != list(range(1, need + 1)):
        raise CaptureError("%s: pages must be exactly 1..%d, each once (a page is missing or repeated)" % (name, need))
    ids = []
    for p in sorted(pages, key=lambda x: x["page"]):
        hrefs = p.get("hrefs")
        if not isinstance(hrefs, list):
            raise CaptureError("%s page %d: links missing" % (name, p["page"]))
        want = PAGE_SIZE if p["page"] < need else badge - PAGE_SIZE * (need - 1)
        if len(hrefs) != want:
            raise CaptureError("%s page %d: %d links read, %d expected (page cut short or the queue changed)"
                               % (name, p["page"], len(hrefs), want))
        if "showing" in p and p["showing"] != len(hrefs):
            raise CaptureError("%s page %d: 'Showing' says %s, %d links read" % (name, p["page"], p["showing"], len(hrefs)))
        ids.extend(parse_href(h) for h in hrefs)
    if len(set(ids)) != len(ids):
        raise CaptureError("%s: an order id repeats inside the queue" % name)
    return ids


def assemble_pass(raw):
    """One validated pass -> {"queues": {name: [ids]}, "from": datetime, "to": datetime, "moved": [ids]}."""
    if not isinstance(raw, dict) or not isinstance(raw.get("queues"), dict):
        raise CaptureError("a pass must hold queues")
    t_from, t_to = _time(raw.get("captured_from"), "captured_from"), _time(raw.get("captured_to"), "captured_to")
    if t_to < t_from:
        raise CaptureError("captured_to is before captured_from")
    if (t_to - t_from).total_seconds() > PASS_MAX_SECONDS:
        raise CaptureError("a pass took longer than %d s: the queues moved under it" % PASS_MAX_SECONDS)
    names = set(raw["queues"])
    if names != set(REQUIRED_QUEUES):
        missing, extra = sorted(set(REQUIRED_QUEUES) - names), sorted(names - set(REQUIRED_QUEUES))
        raise CaptureError("queues must be exactly the required six (missing %s, unknown %s)" % (missing, extra))
    queues = {n: _assemble_queue(n, raw["queues"][n]) for n in REQUIRED_QUEUES}
    seen, moved = {}, set()
    for n, ids in queues.items():
        for i in ids:
            if i in seen and seen[i] != n:
                moved.add(i)          # seen in two queues: the order was moved while the pass ran
            seen[i] = n
    return {"queues": queues, "from": t_from, "to": t_to, "moved": sorted(moved)}


def build_baseline_from_passes(pass1, pass2, activated_at):
    """Validate two passes taken before activation and return the baseline for `create_from_capture`."""
    act = _time(activated_at, "activated_at")
    a, b = assemble_pass(pass1), assemble_pass(pass2)
    if b["from"] < a["to"]:
        raise CaptureError("the second pass must start after the first has ended")
    if b["to"] > act:
        raise CaptureError("the second pass ended after activation")
    if (act - a["from"]).total_seconds() > TOTAL_SPAN_SECONDS:
        raise CaptureError("the first pass started more than %d s before activation" % TOTAL_SPAN_SECONDS)
    set1 = {i for ids in a["queues"].values() for i in ids}
    set2 = {i for ids in b["queues"].values() for i in ids}
    if not set1 and not set2:
        raise CaptureError("both passes are empty: a real baseline is never empty")
    top1 = max((int(i) for i in set1), default=-1)
    older = sorted(i for i in set2 - set1 if int(i) < top1)
    if older:
        raise CaptureError("%d order(s) older than the first pass's newest appeared only in the second pass: "
                           "the first pass was incomplete" % len(older))
    union = sorted(set1 | set2)
    return {"baseline_refs": union, "max_id": max(int(i) for i in union),
            "queues": {n: len(a["queues"][n]) for n in REQUIRED_QUEUES},
            "arrived_between_passes": len(set2 - set1), "left_between_passes": len(set1 - set2),
            "moved_during_capture": sorted(set(a["moved"]) | set(b["moved"]))}


def main(argv):
    if len(argv) != 4 or argv[1] != "check":
        print("usage: baseline_capture.py check <pass1.json> <pass2.json>   (read-only; prints counts only)")
        return 2
    try:
        if any("://" in a for a in argv[2:]):
            raise CaptureError("local files only (no URLs)")
        with open(argv[2], "r", encoding="utf-8") as f1, open(argv[3], "r", encoding="utf-8") as f2:
            p1, p2 = json.load(f1), json.load(f2)
        t2 = _time(p2.get("captured_to"), "captured_to")
        r = build_baseline_from_passes(p1, p2, t2.isoformat())
    except (CaptureError, OSError, ValueError, AttributeError) as e:
        print("CAPTURE NOT USABLE: %s" % e)
        return 2
    print("baseline orders: %d | per queue: %s | arrived between passes: %d | left: %d | moved during capture: %d"
          % (len(r["baseline_refs"]), r["queues"], r["arrived_between_passes"], r["left_between_passes"],
             len(r["moved_during_capture"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
