"""Step 11: the three confirmed operational workflows, as DRY-RUN plans. LOCAL, READ-ONLY. Nothing here executes anything.

  1. msg_post   MSG / Post requests (cancel, address change, alternative)      document: "do that"
  2. packlist   Packlist label issue                                           document: Hold the order -> change the warehouse -> OK
  3. germany    Germany not sending                                            document: check stock in the OM, then book from UK

For each request it produces an ordered list of steps. Every step says WHO does it and what STATE it is in:
  READY                            automation can do it locally (a read-only lookup or a check on supplied values); it is done in the dry run
  PERSON                           only a person can do it (we have no Teams/Discord access and must not send messages)
  NEEDS_INPUT                      a value or snapshot a person must supply first
  KNOWN_CONTROL_NOT_CONFIGURED     the OM control was seen working once, but no guarded executor exists for this workflow
  SCREEN_IDENTIFIED_RULE_MISSING   the screen is identified from the document (stock: the Products page) but the rule for using it is not given
  CONTROL_DOCUMENTED_NOT_IDENTIFIED the workflow document describes the action as existing, but no OM screen or control has been identified
  CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN  the owner confirmed the control exists (Cancel = red X); what it does after the click, and what a
                                   label or shipment changes, is not known and is not guessed
  MISSING_CONTROL                  no OM control was found in the read-only inspections: NOT guessed
  MISSING_RULE                     the business rule is not given: NOT guessed
A plan can NEVER be executed from here (`can_execute` is always False, `executed` always 0). It lists the blockers by their rule id
(documentation/unclear-rules.md) so Lakshi and the OM owner know exactly what is needed. The evidence for each "missing" claim is in
OM_EVIDENCE: what the earlier read-only inspections showed, nothing more.
"""
import datetime
import json
import os
import sys

import phase2_plan as p2
import step11_plan as s11

WORKFLOW_OF_KIND = {"cancel": "msg_post", "address_change": "msg_post", "alternative": "msg_post",
                    "warehouse_change": "packlist", "no_german_stock": "germany"}
MAX_REQUESTS = 25

# What the read-only OM inspections showed (2026-12-30 .. 2027-01-01). Anything not listed here was NOT seen.
OM_EVIDENCE = {
    "order_page_buttons": ["Amazon Buy Shipping", "Create shipment", "Leave"],          # one order page, read-only
    "order_page_edit_icons": ["customer email"],                                        # static page only; nothing was hovered or clicked (U37)
    "list_toolbar": ["Shipment", "Move", "Shiped", "Soldlist", "Packlist", "Instruction/Jobsheet", "Delete", "Rule Run", "Update Inventory",
                     "Refresh Selro Orders"],
    "move_dialog_destinations": ["Inprogress", "Hold", "Dispatched"],                  # Hold verified ONCE on a New order (U18, Steps 2/4/5)
    "warehouse_options": ["UK Unit3", "France1", "Netherlands1", "Canada1", "Duisburg warehouse", "UK Unit18", "Trossingen schmutter str", "UK Unit4",
                          "Trossingen kronen str", "US1", "F2&F3", "No Warehouse"],       # a FILTER group; no control to change a warehouse was seen
    "booking_flags": ["Book from CA", "Book from DE", "Book from FR", "Book from NL", "Book from UK", "Book from US"],   # shown as plain badges
    "info_flags": ["DE out of stock → UK"],                                        # meaning unverified (U32, U34)
    "warehouse_change_in_document": "Steps 14, 20 and 34 describe changing/choosing a warehouse on a filtered selection, with a confirm step (no control identified in the OM)",
    "in_progress_subtabs": ["All", "Not labelled", "Labelled"],                       # 'Labelled' = has a label: waiting to be picked and moved to Dispatched
    "stock_screen": "Products page of the LEDSone app (Step 15 screenshot): German Inv, DE Location, UK Stock Total / Unit 1, 2, 3, 5 / Supply, 30 days sales; URL unknown (U31)",
    "flag_change_in_document": "Steps 9 and 14 describe changing the booking flag (DE / UK) on a filtered list (no control identified in the OM)",
    "products_page_red_x": "the Products page has its own red X action: a different page and a different action from the order list's Cancel (U36); never conflate them",
    "views": ["Wrong Sku", "Amazon Cancel Request"],                                    # 'Some Filters' entries; what they select is unverified
    # OWNER-CONFIRMED from an OM screenshot (2027-01-01); we have not clicked or inspected either control ourselves:
    "cancel_control": "the red X is the Cancel button",
    "delete_control": "the red trash-bin is a separate Delete action (never to be used for a cancellation request)",
}
INFO_FLAG_DE_OUT = "DE out of stock → UK"
WAREHOUSE_TARGETS = s11.OM_WAREHOUSES                      # the OM's options without "No Warehouse" (a filter value, not a place)
EXTRA_KEYS = ("requested_warehouse", "current_warehouse", "stock")   # the only values a person may add to a request
SNAPSHOT_MAX_AGE_S = 1800

RULES = {   # every blocker id used below -> what is needed (the same text lives in documentation/unclear-rules.md)
    "U33": "The booking-flag change is documented as an existing action (Steps 9, 14) but the OM control is not identified: button/dialog, one order or a selection, confirm, undo, side effects, whether a UK warehouse choice follows.",
    "U36": "Cancellation: the Cancel control (red X) is confirmed; UNKNOWN: what to do when a label or shipment exists, what happens after the click, how the requester is verified.",
    "U37": "Address change: where the address is changed in the OM, who confirms it, what if a label is printed.",
    "U38": "Alternative: alternative what (product/SKU, shipping service, warehouse), who approves it, how it is recorded.",
    "U39": "Packlist label issue: how the warehouse change is done in the OM (button/dialog, one order or a selection, confirm), how document names map to OM warehouses, the target rule, what 'OK' is, how the order leaves Hold.",
    "U40": "Germany not sending: the stock screen is the Products page; unknown which figures are German/UK stock, quantity and combo handling, who confirms, and what if neither has stock.",
    "U56": "Hold for Step 11: which queues a packlist-issue order can be in (In Progress 'Labelled' and Packing are unconfirmed candidates), and the filter chips to require (hold_move is fixed to Steps 2, 4, 5).",
    "U57": "Finding the order: which reference the message gives (Amazon order number, our number, internal id) and which queues to look in.",
}


def _step(n, name, who, state, documented=False, blockers=(), detail=None):
    return {"n": n, "name": name, "who": who, "state": state, "documented": documented, "blockers": list(blockers), "detail": detail}


def step_table(kind):
    """The static steps of a workflow (no request data)."""
    wf = WORKFLOW_OF_KIND[kind]
    read = _step(1, "Read the request in Teams/Discord", "person", "PERSON", detail="no Teams/Discord access is built or approved; nothing is sent")
    find = _step(2, "Find the order in the OM (read-only)", "automation", "READY", blockers=(), detail="looked up by order number in supplied list snapshots")
    if wf == "msg_post":
        act = {
            "cancel": _step(3, "Cancel the order as requested", "blocked", "CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN", True, ["U36"],
                            "the Cancel control is the red X (confirmed by the owner from a screenshot); the red trash-bin is a separate Delete and is never used. "
                            "UNKNOWN: what a label or shipment changes, what happens after the click (confirmation, status), who verifies the requester. "
                            "No selector is recorded: red X icons also appear on flag badges in the list rows, so the control must be identified from the "
                            "owner's screenshot, never by the icon alone"),
            "address_change": _step(3, "Change the address as requested", "blocked", "MISSING_CONTROL", True, ["U37"],
                                    "no address control was found (evidence review 2027-01-01): the address is plain text on the order page and the only edit icon is for the customer "
                                    "email; no document screenshot shows an address screen; a control that appears only on interaction, elsewhere, or on the sales channel "
                                    "would not have shown"),
            "alternative": _step(3, "Handle the alternative as requested", "blocked", "MISSING_RULE", True, ["U38"],
                                 "the meaning of 'alternative' is not defined anywhere (evidence review 2027-01-01): the document's only mention is the Step 11 line. NOT confirmed, "
                                 "for Lakshi to choose from: a different product/SKU (the only documented item change is Step 7, wrong-SKU correction via the SKU search link, "
                                 "U27/U31), a replacement order (the OM has Sources REPLACEMENT and RESEND), a different shipping service, a different warehouse. "
                                 "Unknown: how the replacement item is identified, who approves it, and the control (none seen on the order page). No meaning is assumed"),
        }[kind]
        return [read, find, act, _step(4, "Tell the requester what was done", "person", "PERSON",
                                       detail="automation never replies; a person answers in Teams/Discord")]
    if wf == "packlist":
        return [read, find,
                _step(3, "Hold the order", "blocked", "KNOWN_CONTROL_NOT_CONFIGURED", True, ["U56"],
                      "Move > destination Hold was verified once on a New order; the guarded executor (hold_move) exists only for Steps 2, 4, 5. The source queue for a "
                      "packlist issue is NOT stated. Evidence only, not confirmed: In Progress has a 'Labelled' sub-tab (has a label, waiting to be picked), Packing is another candidate"),
                _step(4, "Check the requested warehouse is a real OM warehouse", "automation", "NEEDS_INPUT",
                      detail="a person types the warehouse named in the message (text is never read by automation)"),
                _step(5, "Change the warehouse", "blocked", "CONTROL_DOCUMENTED_NOT_IDENTIFIED", True, ["U39"],
                      "the workflow document describes a warehouse change as an existing OM action (Step 14 choose the warehouse and confirm; Step 20 select the filtered orders "
                      "and change the warehouse name to Unit 3; Step 34 the same), so it EXISTS; NOT identified in the OM: which button or dialog, whether it works on one order, "
                      "the confirm step (the order page and the list toolbar show no control named for it). The document's names (Unit 3, Unit 4, Schmutter, Kronen) differ from "
                      "the OM's (UK Unit3, UK Unit4, Trossingen schmutter str, Trossingen kronen str): the mapping is not confirmed"),
                _step(6, "OK", "blocked", "MISSING_RULE", True, ["U39"],
                      "what 'OK' is is not stated. NOT confirmed, for Lakshi: the confirm step of the warehouse choice; a Move out of Hold (the Move dialog offers Inprogress, "
                      "Hold, Dispatched); booking after the change (the group's message says 'change the warehouse and book')"),
                _step(7, "Tell the requester what was done", "person", "PERSON", detail="automation never replies")]
    return [read, find,
            _step(3, "Check German and UK stock in the OM", "blocked", "SCREEN_IDENTIFIED_RULE_MISSING", True, ["U40"],
                  "the document's stock screen is the Products page (Step 15, screenshot; the LEDSone app, not the order list): per SKU it shows German Inv, DE Location, "
                  "UK Stock (Total, Unit 1/2/3/5, Supply) and 30 days sales. Its URL is unknown (U31) and reading it is not approved. UNKNOWN: which figures count as German "
                  "and UK stock, how the order quantity and combo SKUs (components) are handled, who confirms. The values are supplied by a person who checked"),
            _step(4, "Decide from the checked stock values", "automation", "NEEDS_INPUT",
                  detail="CANDIDATE_BOOK_FROM_UK only if German stock is verified absent AND UK stock verified present"),
            _step(5, "Book from UK", "blocked", "CONTROL_DOCUMENTED_NOT_IDENTIFIED", True, ["U33"],
                  "the document describes a booking-flag change as an existing OM action on a filtered list (Step 9 change to DE; Step 14 change orders without German stock to "
                  "the UK flag), so it EXISTS; NOT identified in the OM: which button or dialog, one order or a selection, confirm, undo (the order page and list toolbar show none; "
                  "flag badges have only a remove icon). Unknown whether a UK warehouse choice follows (Step 14). No executor exists (step09_flag_update is Book from DE only, disabled)"),
            _step(6, "Tell the requester what was done", "person", "PERSON", detail="automation never replies")]


# ----------------------------------------------------------------------------- finding the order (read-only, on supplied snapshots)
def _parse_ts(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        d = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def usable_snapshots(snapshots, now=None, max_age_s=SNAPSHOT_MAX_AGE_S):
    """-> (usable, rejected). A snapshot is refused when it is not a list snapshot, when a filter chip was active (a filtered view can
    hide the order or a duplicate), or, when `now` is given, when its `captured_at` is missing or older than `max_age_s` (an order may have
    moved since). Incomplete snapshots (page 1 of several) are kept but make 'not found' inconclusive (see locate_order)."""
    usable, rejected = [], []
    for sn in snapshots or []:
        q = sn.get("queue") if isinstance(sn, dict) else None
        if not isinstance(sn, dict) or not isinstance(sn.get("orders"), list):
            rejected.append({"queue": q, "reason": "not a list snapshot"})
        elif sn.get("filtered"):
            rejected.append({"queue": q, "reason": "a filter chip was active: the view can hide orders"})
        elif now is not None:
            t = _parse_ts(sn.get("captured_at"))
            if t is None:
                rejected.append({"queue": q, "reason": "no capture time: the snapshot cannot be trusted"})
            elif (now - t).total_seconds() > max_age_s:
                rejected.append({"queue": q, "reason": "older than %d minutes: recapture the list" % (max_age_s // 60)})
            else:
                usable.append(sn)
        else:
            usable.append(sn)
    return usable, rejected


def locate_order(order_ref, snapshots):
    """Exactly one row whose order number equals `order_ref` in the supplied queue snapshots (phase2_reader.parse_orders output)."""
    if not isinstance(snapshots, list):
        return {"found": None, "reason": "no list snapshots were supplied"}
    hits = []
    for snap in snapshots:
        for o in (snap.get("orders") or []):
            if isinstance(o, dict) and str(o.get("number", "")).strip().upper() == str(order_ref).strip().upper():
                hits.append((snap.get("queue") or o.get("status"), o))
    if not hits:
        if any(isinstance(sn, dict) and sn.get("complete") is False for sn in snapshots):
            return {"found": False, "incomplete": True,
                    "reason": "not in the supplied lists, but they are incomplete (one page of several): this is not proof that it does not exist"}
        return {"found": False, "reason": "no row with that order number in the supplied lists"}
    if len(hits) > 1:
        return {"found": False, "ambiguous": True, "reason": "%d rows carry that order number: a person decides" % len(hits)}
    queue, o = hits[0]
    return {"found": True, "id": o.get("id"), "queue": queue, "country": o.get("country"), "flag": o.get("flag"),
            "list_flags": list(o.get("list_flags") or []), "warehouse": o.get("warehouse"),
            "labelled": o.get("labelled"), "shipped": o.get("shipped"), "merged": o.get("merged")}


# ----------------------------------------------------------------------------- planning one request
def _bad(reason, ref=None):
    return {"status": "REFUSED", "reason": reason, "order_ref": ref, "executed": 0, "can_execute": False}


def plan_request(req, snapshots=None):
    """One request -> one dry-run plan. Pure: reads nothing, sends nothing, changes nothing."""
    if not isinstance(req, dict):
        return _bad("not a request")
    kind, ref = req.get("kind"), req.get("order_ref")
    if kind not in WORKFLOW_OF_KIND:
        return _bad("kind %r is not one of %s" % (kind, ", ".join(sorted(WORKFLOW_OF_KIND))), ref)
    if req.get("workflow") not in (None, WORKFLOW_OF_KIND[kind]):
        return _bad("the workflow does not match the kind", ref)
    if not s11._valid_ref(ref):
        return _bad("order_ref missing or invalid", ref)
    steps, wf = step_table(kind), WORKFLOW_OF_KIND[kind]
    loc = locate_order(ref, snapshots)
    by_n = {s["n"]: s for s in steps}
    f = by_n[2]
    if loc["found"] is None:
        f["state"], f["detail"] = "NEEDS_INPUT", loc["reason"]
    elif loc["found"]:
        f["state"], f["detail"] = "DRY_RUN_OK", "found in %s (internal id %s)" % (loc["queue"], loc["id"])
    else:
        f["state"], f["blockers"], f["detail"] = "NOT_FOUND", ["U57"], loc["reason"]
    notes = []
    if loc.get("found"):
        if kind in ("cancel", "address_change", "warehouse_change") and (loc.get("labelled") or loc.get("shipped")):
            notes.append("a %s exists on this order: the documents do not say what to do then (%s)" % (
                "label" if loc.get("labelled") else "shipment", {"cancel": "U36", "address_change": "U37", "warehouse_change": "U39"}[kind]))
        if loc.get("merged"):
            notes.append("this is a merged order: several orders share it, a person checks before anything is done")
    if wf == "packlist":
        v, named = by_n[4], list(req.get("warehouses_named") or [])
        want, how = req.get("requested_warehouse"), "typed by a person"
        if want is None and len(named) == 1:
            want, how = named[0], "named once in the message with the exact OM spelling; a person confirms it"
        if loc.get("found") and loc["queue"] == "Hold":
            notes.append("the order is already in Hold: a person decides whether the request is already partly done")
        if want is None:
            if len(named) > 1:
                v["detail"] = "the message names several warehouses (%s): from and to are unclear, a person picks" % ", ".join(named)
        elif want not in WAREHOUSE_TARGETS:
            v["state"], v["detail"] = "REFUSED", "%r is not an OM warehouse name (exact match only); a person checks the message" % (want,)
        elif (req.get("current_warehouse") or loc.get("warehouse")) == want:
            v["state"], v["detail"] = "ALREADY_THERE", "the order already shows this warehouse: a person decides"
        else:
            v["state"], v["detail"] = "DRY_RUN_OK", "%r is a warehouse option in the OM panel (%s; U39 still decides whether it is the right target)" % (want, how)
    if wf == "germany":
        st = req.get("stock") or {}
        d = p2.germany_not_sending(ref, st.get("de_stock_known"), st.get("de_stock_ok"), st.get("uk_stock_ok"))
        outcome, reason = d["decision"], d["reason"]
        if loc.get("found") and loc["flag"] == "Book from UK":
            outcome, reason = "NO_ACTION", "the order is already Book from UK"
        if loc.get("found") and INFO_FLAG_DE_OUT in loc["list_flags"]:
            notes.append("the order carries the info flag '%s' (meaning unverified, U32/U34): evidence only, it does not replace the stock check" % INFO_FLAG_DE_OUT)
        s4, s5 = by_n[4], by_n[5]
        s4["state"] = "DRY_RUN_OK" if req.get("stock") is not None or outcome == "NO_ACTION" else "NEEDS_INPUT"
        s4["detail"] = "%s: %s" % (outcome, reason)
        if outcome != "CANDIDATE_BOOK_FROM_UK":
            s5["state"], s5["detail"] = "NOT_APPLICABLE", "nothing to book: %s" % reason
            s5["blockers"] = []
        else:
            s5["detail"] += ". Would book %s from UK once U33 and U40 are answered" % ref
    blocked = sorted({b for s in steps for b in s["blockers"]})
    return {"status": "PLAN", "workflow": wf, "kind": kind, "order_ref": ref, "message_id": req.get("message_id"),
            "message_ids": list(req.get("message_ids") or [req.get("message_id")]), "steps": steps,
            "located": loc, "notes": notes, "blocked_by": blocked, "irreversible": kind == "cancel", "dry_run": True,
            "can_execute": False, "executed": 0, "messages_sent": 0,
            "next_for_person": ["%s: %s" % (b, RULES[b]) for b in blocked]}


# ----------------------------------------------------------------------------- integration with the intake queue
def request_from_queue_entry(entry):
    """A step11_intake ReviewQueue entry -> a request, or (None, reason). Only a CLASSIFIED entry with ONE strong reference qualifies;
    everything else stays with the person who must classify it first."""
    if not isinstance(entry, dict):
        return None, "not a queue entry"
    if entry.get("status") != "CLASSIFIED":
        return None, "the entry is %s: a person classifies it first" % entry.get("status")
    refs = entry.get("order_refs") or []
    if len(refs) != 1:
        return None, "the entry has %d order references" % len(refs)
    if entry.get("kind") not in WORKFLOW_OF_KIND:
        return None, "the entry has no usable kind"
    srcs = list(entry.get("sources") or [])
    return {"kind": entry["kind"], "order_ref": refs[0], "message_id": (srcs or [None])[0], "message_ids": srcs or [None],
            "warehouses_named": list(entry.get("warehouses") or [])}, None


def _with_extras(r, extras):
    """A person's typed values for an order (requested warehouse, current warehouse, checked stock) added to a request. Nothing else."""
    if not isinstance(r, dict) or not extras or not isinstance(r.get("order_ref"), str):
        return r
    extra = extras.get(r["order_ref"].strip().upper())
    if not isinstance(extra, dict):
        return r
    return dict(r, **{k: v for k, v in extra.items() if k in EXTRA_KEYS})


def plan_batch(requests, snapshots=None, handled=(), extras=None):
    """Many requests -> plans. The same workflow, kind and order in several requests (for example Teams AND Discord) is planned once;
    keys in `handled` (a person's list of "workflow|kind|ORDER_REF") are skipped."""
    if not isinstance(requests, list):
        return {"status": "STOP", "reason": "requests must be a list", "executed": 0}
    if len(requests) > MAX_REQUESTS:
        return {"status": "STOP", "reason": "%d requests exceed the cap of %d" % (len(requests), MAX_REQUESTS), "executed": 0}
    plans, refused, skipped, seen = [], [], [], {}
    for r in requests:
        p = plan_request(_with_extras(r, extras), snapshots)
        if p["status"] != "PLAN":
            refused.append(p)
            continue
        key = "%s|%s|%s" % (p["workflow"], p["kind"], p["order_ref"].upper())      # a cancel and an address change on one order are TWO requests
        if key in handled:
            skipped.append({"key": key, "reason": "marked handled by a person"})
        elif key in seen:
            seen[key]["message_ids"] += [m for m in p["message_ids"] if m not in seen[key]["message_ids"]]
            seen[key]["notes"].append("the same request was received more than once: do it once")
        else:
            seen[key] = p
            plans.append(p)
    return {"status": "OK", "plans": plans, "refused": refused, "skipped": skipped, "executed": 0, "messages_sent": 0, "orders_changed": 0}


def plan_from_queue(queue, snapshots=None, handled=(), extras=None):
    """Every PENDING entry of a step11_intake ReviewQueue -> dry-run plans; uncertain entries are listed for a person."""
    reqs, needs_person = [], []
    for key, e in sorted(queue.entries.items()):
        if e.get("review") != "PENDING":
            continue
        r, why = request_from_queue_entry(e)
        if r is None:
            needs_person.append({"entry": key, "reason": why})
        else:
            reqs.append(r)
    out = plan_batch(reqs, snapshots, handled, extras)
    out["needs_person"] = needs_person
    return out


# ----------------------------------------------------------------------------- what is done and what is missing
def completion_status():
    """A machine-readable status of the three workflows: which steps are automated locally, which are for a person, and exactly which
    OM controls and Lakshi rules are missing."""
    out, controls, confirmed, documented, screens, rules = {}, [], [], [], [], {}
    for wf, kinds in (("msg_post", ("cancel", "address_change", "alternative")), ("packlist", ("warehouse_change",)), ("germany", ("no_german_stock",))):
        rows = []
        for k in kinds:
            steps = step_table(k)
            for s in steps:
                rows.append({"kind": k, "n": s["n"], "name": s["name"], "state": s["state"], "blockers": s["blockers"]})
                if s["state"] in ("MISSING_CONTROL", "KNOWN_CONTROL_NOT_CONFIGURED"):
                    controls.append({"workflow": wf, "kind": k, "step": s["name"], "state": s["state"], "rules": s["blockers"]})
                if s["state"] == "CONTROL_CONFIRMED_BEHAVIOUR_UNKNOWN":
                    confirmed.append({"workflow": wf, "kind": k, "step": s["name"], "rules": s["blockers"]})
                if s["state"] == "CONTROL_DOCUMENTED_NOT_IDENTIFIED":
                    documented.append({"workflow": wf, "kind": k, "step": s["name"], "rules": s["blockers"]})
                if s["state"] == "SCREEN_IDENTIFIED_RULE_MISSING":
                    screens.append({"workflow": wf, "kind": k, "step": s["name"], "rules": s["blockers"]})
                for b in s["blockers"]:
                    rules[b] = RULES[b]
        out[wf] = rows
    count = {}
    for rows in out.values():
        for r in rows:
            count[r["state"]] = count.get(r["state"], 0) + 1
    return {"workflows": out, "state_counts": count, "missing_om_controls": controls, "confirmed_controls_behaviour_unknown": confirmed, "documented_controls_not_identified": documented, "screens_identified_rule_missing": screens, "rules_for_lakshi": dict(sorted(rules.items())),
            "can_execute_anything": False}


def main(argv, out=sys.stdout):
    cmd = argv[1] if len(argv) > 1 else ""
    try:
        if cmd == "status" and len(argv) == 2:
            print(json.dumps(completion_status(), indent=2, ensure_ascii=False), file=out)
            return 0
        if cmd == "plan" and len(argv) in (3, 4):
            for p in argv[2:]:
                if "://" in p or not os.path.isfile(p):
                    raise ValueError("a local file is needed: %s" % os.path.basename(p))
            with open(argv[2], encoding="utf-8") as fh:
                reqs = json.load(fh)
            snaps = None
            if len(argv) == 4:
                with open(argv[3], encoding="utf-8") as fh:
                    snaps = json.load(fh)
            res = plan_batch(reqs, snaps)
            print(json.dumps(res, indent=2, ensure_ascii=False), file=out)
            return 0 if res["status"] == "OK" else 1
    except (ValueError, OSError) as e:
        print("STOP: %s" % e, file=out)
        return 1
    print("usage: step11_workflows.py {status | plan REQUESTS.json [SNAPSHOTS.json]}   (local files only; dry run only)", file=out)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
