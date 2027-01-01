"""Step 11 (messages & posts check) - LOCAL, READ-ONLY planning. Label: Manual (+ Assist for the stock check).

Document (Step 11, Teams & Discord):
  * MSG and Post groups: Cancel, address change and alternative messages arrive; "do that".
  * Packlist label issue group: a message asks to change the warehouse and book. Hold the order -> change the warehouse -> OK.
  * Germany not sending group: no German stock. Check in the OM, then book from UK.
The document gives NO mechanics for any of them (how to cancel, where an address is changed, what an "alternative" is, which
warehouse, how stock is checked). Those are open rules U36-U40 and are NOT guessed here.

This module never reads Teams or Discord, never opens the OM, never replies, never changes an order. It takes message RECORDS a
person typed or pasted (source, group, kind, order_ref, message_id) and returns a checklist per message. It never reads or echoes
the message text (it can hold customer addresses); the kind is chosen by the person, not guessed from the text.
"""
import phase2_plan as p2

SOURCES = ("Teams", "Discord")
# The warehouse names in the OM's Filter panel (read-only inspection 2027-01-01). "No Warehouse" is a filter value, not a place.
OM_WAREHOUSES = ("UK Unit3", "France1", "Netherlands1", "Canada1", "Duisburg warehouse", "UK Unit18", "Trossingen schmutter str", "UK Unit4",
                 "Trossingen kronen str", "US1", "F2&F3")
GROUP_ALIASES = {"msg": "msg_post", "post": "msg_post", "msg_post": "msg_post",
                 "packlist_label_issue": "packlist_label_issue", "germany_not_sending": "germany_not_sending"}
KINDS = {"msg_post": ("cancel", "address_change", "alternative"),
         "packlist_label_issue": ("warehouse_change",),
         "germany_not_sending": ("no_german_stock",)}
MAX_MESSAGES = 25

# What the document says, word for word in effect. Anything beyond it is listed under `unclear`, never as a step.
DOCUMENTED = {
    "cancel": ["Do what the cancel message asks"],
    "address_change": ["Do what the address-change message asks"],
    "alternative": ["Do what the alternative message asks"],
    "warehouse_change": ["Hold the order", "Change the warehouse", "OK"],
    "no_german_stock": ["Check the stock in the OM", "Book from UK"],
}
UNCLEAR = {
    "cancel": ["U36: the Cancel control (red X) is confirmed; still unknown: what to do when a label or shipment exists, what happens after the click, how the requester is verified"],
    "address_change": ["U37: where the address is changed, who confirms it, and what to do when a label is already printed"],
    "alternative": ["U38: what an 'alternative' is (another product/SKU, a replacement order, a shipping service or a warehouse: none is confirmed), how the replacement item is identified, who approves it"],
    "warehouse_change": ["U39: which warehouse to change to, what 'OK' is, and how the order leaves Hold afterwards"],
    "no_german_stock": ["U40: how German and UK stock are checked, and how 'Book from UK' relates to the info flag 'DE out of stock -> UK' (U32)"],
}
# Irreversible or costly kinds: never auto-approved under CLAUDE.md section 7.
IRREVERSIBLE = {"cancel"}

_HINTS = {"cancel": ("cancel", "stornier", "annul"), "address_change": ("address", "adresse"),
          "alternative": ("alternative", "alternativ", "replace with")}


def suggest_kind(text):
    """A HINT for the person only (never used to decide): the kind whose keywords appear, if exactly one family matches."""
    if not isinstance(text, str):
        return None
    low = text.lower()
    hits = [k for k, words in _HINTS.items() if any(w in low for w in words)]
    return hits[0] if len(hits) == 1 else None


def _bad(reason, msg_id=None):
    return {"message_id": msg_id, "status": "REFUSED", "reason": reason, "executed": False}


def _valid_ref(ref):
    return isinstance(ref, str) and 1 <= len(ref) <= 40 and "://" not in ref and not any(c.isspace() for c in ref)


def plan_message(msg, order=None):
    """One message record -> one checklist. Pure: reads nothing, sends nothing, changes nothing."""
    if not isinstance(msg, dict):
        return _bad("not a message record")
    mid = msg.get("message_id")
    if not isinstance(mid, str) or not 1 <= len(mid) <= 60 or "://" in mid:
        return _bad("message_id missing or invalid (it is needed to detect a repeated message)")
    if msg.get("source") not in SOURCES:
        return _bad("source must be Teams or Discord", mid)
    group = GROUP_ALIASES.get(msg.get("group"))
    if group is None:
        return _bad("unknown group %r: a person decides" % (msg.get("group"),), mid)
    kind = msg.get("kind")
    if kind not in KINDS[group]:
        return _bad("kind %r is not valid for group %s (valid: %s)" % (kind, group, ", ".join(KINDS[group])), mid)
    if not _valid_ref(msg.get("order_ref")):
        return _bad("order_ref missing or invalid", mid)
    item = {"message_id": mid, "status": "PLAN", "source": msg["source"], "group": group, "kind": kind,
            "order_ref": msg["order_ref"], "documented_steps": list(DOCUMENTED[kind]), "unclear": list(UNCLEAR[kind]),
            "label": "Manual", "automated": False, "executed": False, "needs_person": True,
            "irreversible": kind in IRREVERSIBLE, "order_verified": False,
            "handling": p2.route_step11(group)["handling"]}
    if order is None:
        item["order_note"] = "order not supplied: a person finds and checks it in the OM before acting"
    elif not isinstance(order, dict) or order.get("order_ref") != msg["order_ref"]:
        return _bad("the supplied order does not match order_ref", mid)
    else:
        item["order_verified"] = True
        item["order_state"] = {k: order.get(k) for k in ("queue", "flag") if k in order}
        if order.get("label_printed") is True or order.get("shipped") is True:
            item["warning"] = "a label or shipment already exists: a person decides (not in the document)"
    if kind == "no_german_stock":
        d = p2.germany_not_sending(msg["order_ref"], (order or {}).get("de_stock_known"), (order or {}).get("de_stock_ok"),
                                   (order or {}).get("uk_stock_ok"))
        item["stock_decision"] = d["decision"]
        item["stock_reason"] = d["reason"]
        item["label"] = "Assist"
    return item


def plan_step11(messages, orders=None):
    """A batch of message records -> {plans, refused, duplicates}. Capped; a repeated message_id is never planned twice."""
    if not isinstance(messages, list):
        return {"status": "STOP", "reason": "messages must be a list", "actions_executed": 0}
    if len(messages) > MAX_MESSAGES:
        return {"status": "STOP", "reason": "%d messages exceed the cap of %d: split the batch" % (len(messages), MAX_MESSAGES),
                "actions_executed": 0}
    by_ref = {o.get("order_ref"): o for o in (orders or []) if isinstance(o, dict)}
    seen, plans, refused, dups = set(), [], [], []
    for m in messages:
        mid = m.get("message_id") if isinstance(m, dict) else None
        if isinstance(mid, str) and mid in seen:
            dups.append(mid)
            continue
        item = plan_message(m, by_ref.get(m.get("order_ref") if isinstance(m, dict) else None))
        if isinstance(mid, str):
            seen.add(mid)
        (plans if item["status"] == "PLAN" else refused).append(item)
    # a second DIFFERENT message about the same order and kind is a possible double request: flagged for the person
    pairs = {}
    for it in plans:
        pairs.setdefault((it["order_ref"], it["kind"]), []).append(it["message_id"])
    for ids in pairs.values():
        if len(ids) > 1:
            for it in plans:
                if it["message_id"] in ids:
                    it["warning"] = "several messages ask for the same thing on this order: do it once, and check"
    return {"status": "OK", "plans": plans, "refused": refused, "duplicates": dups, "actions_executed": 0,
            "messages_sent": 0, "orders_changed": 0, "label": "Manual"}
