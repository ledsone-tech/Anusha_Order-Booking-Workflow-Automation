"""Step 11 end-to-end DRY RUN: messages -> intake queue -> mock/captured OM lists -> workflow plans -> a checklist for a person.

    feeds (Teams + Discord, MOCK only until separately approved)  -> step11_intake.run_intake  -> ReviewQueue (ids, refs, kinds; no text)
    OM list pages (captured by a person or the read-only reader)  -> phase2_reader.parse_orders -> usable snapshots
    queue entries + snapshots + a person's typed extras           -> step11_workflows.plan_from_queue -> dry-run plans
    plans                                                         -> render_text: what a person must do, and what is BLOCKED and why

Nothing is executed, sent or changed anywhere (the report says so with zero counters). Failures are reported, never hidden: a feed that
fails, a page that cannot be parsed, a filtered / stale / incomplete snapshot, an order that is missing or appears twice.
`python step11_pipeline.py demo [--json]` runs the whole thing on fabricated mock data.
"""
import datetime
import json
import os
import sys

import om_reader as rd
import phase2_reader as pr
import step11_intake as si
import step11_workflows as wf


def _count(items):
    out = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return dict(sorted(out.items()))


def run_pipeline(feeds, queue, group_map, pages, now, extras=None, max_age_s=wf.SNAPSHOT_MAX_AGE_S):
    """One dry run. `pages` = [{"queue", "html", "captured_at"}]. Returns a report dict; raises nothing."""
    rep = {"status": "OK", "errors": [], "warnings": [], "executed": 0, "messages_sent": 0, "orders_changed": 0, "dry_run": True}
    intake = si.run_intake(feeds, queue, group_map)
    rep["intake"] = {k: intake.get(k) for k in ("status", "new", "merged", "seen", "uncertain", "refused", "errors", "warnings")}
    if intake["status"] == "STOP":
        rep.update(status="STOP", plans=[], needs_person=[], refused=[], skipped=[])
        rep["errors"].append("intake stopped: %s" % intake.get("reason"))
        return rep
    if intake["status"] == "PARTIAL":
        rep["errors"] += ["a message feed failed: %s" % e for e in intake["errors"]]
    rep["warnings"] += list(intake.get("warnings") or [])
    snaps = []
    for p in pages or []:
        try:
            sn = pr.parse_orders(p["html"], p["queue"])
            sn["captured_at"] = p.get("captured_at")
            snaps.append(sn)
        except (rd.ReaderError, KeyError, TypeError, ValueError) as e:
            rep["errors"].append("the %s list could not be read (%s)" % (p.get("queue") if isinstance(p, dict) else "?", type(e).__name__))
    usable, rejected = wf.usable_snapshots(snaps, now, max_age_s)
    rep["snapshots"] = {"usable": [{"queue": s["queue"], "orders": s["count"], "complete": s["complete"]} for s in usable], "rejected": rejected}
    for r in rejected:
        rep["warnings"].append("list %s not used: %s" % (r["queue"], r["reason"]))
    for s in usable:
        if not s["complete"]:
            rep["warnings"].append("list %s is incomplete (%s of %s orders): 'not found' is inconclusive" % (s["queue"], s["count"], s["queue_count"]))
    res = wf.plan_from_queue(queue, usable, extras=extras)
    if res["status"] != "OK":
        rep.update(status="STOP", plans=[], needs_person=[], refused=[], skipped=[])
        rep["errors"].append("planning stopped: %s" % res.get("reason"))
        return rep
    rep.update(plans=res["plans"], needs_person=res["needs_person"], refused=res["refused"], skipped=res["skipped"])
    rep["by_workflow"] = _count(p["workflow"] for p in res["plans"])
    rep["blocked_by"] = _count(b for p in res["plans"] for b in p["blocked_by"])
    if rep["errors"] or rejected or intake["status"] == "PARTIAL":
        rep["status"] = "PARTIAL"
    return rep


def render_text(rep):
    """A plain-text checklist for a person. It never contains message text (none is stored): only references, kinds, states and rule ids."""
    L = ["STEP 11 DRY RUN (nothing was executed, sent or changed): status %s" % rep["status"]]
    it = rep.get("intake") or {}
    L.append("messages: %s new, %s merged duplicates, %s seen before, %s uncertain, %s refused" % (
        it.get("new"), it.get("merged"), it.get("seen"), it.get("uncertain"), len(it.get("refused") or [])))
    for e in rep["errors"]:
        L.append("ERROR: %s" % e)
    for w in rep["warnings"]:
        L.append("WARNING: %s" % w)
    for p in rep.get("plans", []):
        L.append("")
        L.append("[%s] %s  order %s  (%s)%s" % (p["workflow"], p["kind"], p["order_ref"], ", ".join(m for m in p["message_ids"] if m),
                                                 "  IRREVERSIBLE" if p["irreversible"] else ""))
        loc = p["located"]
        L.append("  in the OM: %s" % (("%s, flag %s" % (loc["queue"], loc["flag"])) if loc.get("found") else loc.get("reason", "not looked up")))
        for s in p["steps"]:
            tag = "%s%s" % (s["state"], " " + "/".join(s["blockers"]) if s["blockers"] else "")
            L.append("  %d. %-52s %s" % (s["n"], s["name"], tag))
        for n in p["notes"]:
            L.append("  note: %s" % n)
    if rep.get("needs_person"):
        L.append("")
        L.append("A PERSON MUST CLASSIFY FIRST:")
        for n in rep["needs_person"]:
            L.append("  %s: %s" % (n["entry"], n["reason"]))
    if rep.get("refused"):
        L.append("")
        L.append("REFUSED REQUESTS: %d (%s)" % (len(rep["refused"]), "; ".join(sorted({r["reason"] for r in rep["refused"]}))))
    if rep.get("blocked_by"):
        L.append("")
        L.append("BLOCKED BY (ask Lakshi / the OM owner): %s" % ", ".join("%s x%d" % kv for kv in rep["blocked_by"].items()))
        seen = {}
        for p in rep["plans"]:
            for line in p["next_for_person"]:
                seen[line.split(":")[0]] = line
        for k in sorted(seen):
            L.append("  " + seen[k])
    return "\n".join(L)


def demo(now=None):
    import step11_mock as mk
    now = now or datetime.datetime.now(datetime.timezone.utc)
    q = si.ReviewQueue()
    rep = run_pipeline(mk.mock_feeds(), q, mk.GROUP_MAP, mk.mock_pages(now), now, extras=mk.mock_extras())
    return rep, q


def _load(path):
    if not isinstance(path, str) or "://" in path or not os.path.isfile(path):
        raise ValueError("a local file is needed: %s" % os.path.basename(str(path)))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def run_files(messages_path, pages_path, extras_path=None, now=None):
    """The same dry run on LOCAL FILES a person prepared (nothing is fetched): messages {"Teams": [...], "Discord": [...]} with raw records
    (message_id, channel, timestamp, text), pages [{"queue", "html", "captured_at"}], extras {ORDER_NUMBER: {requested_warehouse |
    current_warehouse | stock}}. The queue lives in memory only. Returns (report, queue)."""
    msgs, pages = _load(messages_path), _load(pages_path)
    extras = {str(k).strip().upper(): v for k, v in (_load(extras_path) or {}).items()} if extras_path else None
    if not isinstance(msgs, dict) or set(msgs) - set(si.PLATFORMS) or any(not isinstance(v, list) for v in msgs.values()):
        raise ValueError("the messages file must be an object with only Teams and/or Discord lists")
    feeds = [si.MockFeed(p, msgs[p]) for p in si.PLATFORMS if p in msgs]      # a feed object over a local list: no service is contacted
    import step11_mock as mk
    q = si.ReviewQueue()
    return run_pipeline(feeds, q, mk.GROUP_MAP, pages, now or datetime.datetime.now(datetime.timezone.utc), extras=extras), q


def main(argv, out=sys.stdout):
    if len(argv) >= 2 and argv[1] == "demo" and (len(argv) == 2 or argv[2:] == ["--json"]):
        rep, _ = demo()
        print(json.dumps(rep, indent=2, ensure_ascii=False, default=str) if len(argv) == 3 else render_text(rep), file=out)
        return 0
    if len(argv) >= 4 and argv[1] == "run":
        as_json = argv[-1] == "--json"
        files = [a for a in argv[2:] if a != "--json"]
        try:
            if len(files) not in (2, 3):
                raise ValueError("run needs MESSAGES.json PAGES.json [EXTRAS.json]")
            rep, _ = run_files(*files)
        except (ValueError, OSError) as e:
            print("STOP: %s" % e, file=out)
            return 1
        print(json.dumps(rep, indent=2, ensure_ascii=False, default=str) if as_json else render_text(rep), file=out)
        return 0 if rep["status"] != "STOP" else 1
    print("usage: step11_pipeline.py {demo [--json] | run MESSAGES.json PAGES.json [EXTRAS.json] [--json]}   (local files only; a dry run)", file=out)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
