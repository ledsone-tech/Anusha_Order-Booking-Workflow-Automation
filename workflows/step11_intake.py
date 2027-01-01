"""Step 11 intake: detect, classify and QUEUE Teams + Discord requests for a person to review. LOCAL, READ-ONLY.

Nothing here executes a customer request. An entry in the review queue means "a person must look at this", never "do this".
Message text is UNTRUSTED DATA: it is matched against fixed keyword patterns and never followed, echoed or stored. The queue
keeps only platform, message id, group, kind, order references, a short text fingerprint and flags.

Feeds are an interface with ONE method, fetch(): no send, reply, react, edit, delete or mark-read. Only mock feeds exist.
The real Teams and Discord feeds are NOT built (LIVE_FEEDS_BUILT = False) and refuse to start: they need a separate approval
(CLAUDE.md sections 1.2, 1.5 and 5) and read-only credentials entered by a person. See workflows/step-06-11-sku-country.md.
"""
import hashlib
import json
import os
import re
import unicodedata

import step11_plan as s11

LIVE_FEEDS_BUILT = False
PLATFORMS = ("Teams", "Discord")
MAX_PER_RUN = 100
MAX_TEXT = 5000
FORBIDDEN_FEED_METHODS = ("send", "post", "reply", "react", "edit", "delete", "ack", "mark_read", "write", "upload", "join")

# ----------------------------------------------------------------------------- classification (fixed patterns, no free-text judgement)
_KIND_PATTERNS = {
    "cancel": re.compile(r"\bcancel(?:l?ed|l?ation|l?ing)?\b|\bstornier\w*|\bannul\w*", re.I),
    "address_change": re.compile(r"\baddress\b|\badresse\b|\banschrift\b|\bpost ?code\b|\bzip ?code\b|\bpostleitzahl\b", re.I),
    "alternative": re.compile(r"\balternativ\w*|\balternate\b|\binstead\b|\bsubstitut\w*", re.I),
    "warehouse_change": re.compile(r"\bwarehouse\b|\blager\b", re.I),
    "no_german_stock": re.compile(r"\b(?:german|germany|deutschland|de)\b.{0,30}\bstock\b|\bstock\b.{0,30}\b(?:german|germany|deutschland|de)\b"
                                  r"|\bgermany not sending\b", re.I),
}
KIND_DEFAULT_GROUP = {"cancel": "msg_post", "address_change": "msg_post", "alternative": "msg_post",
                      "warehouse_change": "packlist_label_issue", "no_german_stock": "germany_not_sending"}
GROUP_DEFAULT_KIND = {"packlist_label_issue": "warehouse_change", "germany_not_sending": "no_german_stock"}   # the channel alone implies it

_AMAZON = re.compile(r"(?<!\d)\d{3}-\d{7}-\d{7}(?!\d)")
_URL_ORDER = re.compile(r"/order/(\d{7})(?!\d)")
_PREFIXED = re.compile(r"\border\s*(?:no\.?|number|nr\.?|#|id)?\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-]{5,30})", re.I)
_BARE = re.compile(r"(?<![\d-])\d{7}(?![\d-])")


def _norm(text):
    return unicodedata.normalize("NFKC", text)


def fingerprint(text):
    t = re.sub(r"[^0-9a-z]+", " ", _norm(text).casefold()).strip()
    return hashlib.sha256(t.encode("utf-8")).hexdigest()[:16]


def extract_refs(text):
    """-> (strong refs, weak refs). Strong: an Amazon order number, 'order <ref>' with a digit in it, or an OM /order/<id> path.
    Weak: a bare 7-digit number (could be anything). Never returns URLs."""
    t = _norm(text)
    strong = set(_AMAZON.findall(t)) | set(_URL_ORDER.findall(t))
    for m in _PREFIXED.findall(t):
        if any(c.isdigit() for c in m):
            strong.add(m.upper())
    weak = set(_BARE.findall(t)) - strong
    strong = {r for r in strong if not any(r != o and r in o for o in strong)}      # an id inside a longer ref is not a second order
    return sorted(strong), sorted(weak - {w for w in weak if any(w in s for s in strong)})


def extract_warehouses(text):
    """The OM warehouse names (exact spelling and case, as in the OM's Filter panel) that a message contains. Only these names are ever
    kept from a message: they are public option labels, not customer text. Case or spelling variants are NOT matched (a person reads them)."""
    t = _norm(text)
    return sorted(w for w in s11.OM_WAREHOUSES if re.search(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", t))


def classify(text, channel_group=None):
    """-> {"kind", "group", "confidence", "flags"}. kind is None when it cannot be decided safely."""
    hits = [k for k, rx in _KIND_PATTERNS.items() if rx.search(text)]
    flags = []
    if len(hits) > 1:
        return {"kind": None, "group": channel_group, "confidence": "none", "flags": ["several request types in one message: " + ", ".join(sorted(hits))]}
    if len(hits) == 1:
        kind, confidence = hits[0], "keyword"
    elif channel_group in GROUP_DEFAULT_KIND:
        kind, confidence = GROUP_DEFAULT_KIND[channel_group], "channel"
        flags.append("kind taken from the channel, not the text")
    else:
        return {"kind": None, "group": channel_group, "confidence": "none", "flags": ["no request type recognised"]}
    group = channel_group
    if group is None:
        group = KIND_DEFAULT_GROUP[kind]
        flags.append("channel not mapped: group inferred from the text")
    elif kind not in s11.KINDS[group]:
        return {"kind": None, "group": channel_group, "confidence": "none",
                "flags": ["the text looks like '%s' but the channel is %s" % (kind, group)]}
    return {"kind": kind, "group": group, "confidence": confidence, "flags": flags}


# ----------------------------------------------------------------------------- feeds (read-only interface)
class FeedNotApproved(Exception):
    """A real feed was requested. None is built; a person must approve and build one separately."""


class MockFeed:
    """A fabricated feed. fetch() returns raw message dicts: message_id, channel, timestamp (sortable str), text."""

    def __init__(self, platform, messages, fail=False):
        if platform not in PLATFORMS:
            raise ValueError("platform must be Teams or Discord")
        self.platform, self._messages, self._fail = platform, list(messages), fail

    def fetch(self):
        if self._fail:
            raise RuntimeError("mock feed unavailable")
        return [dict(m) if isinstance(m, dict) else m for m in self._messages]


class LiveTeamsFeed:
    def __init__(self, *a, **k):
        raise FeedNotApproved("the Teams feed is not built: it needs separate approval and read-only access entered by a person")


class LiveDiscordFeed:
    def __init__(self, *a, **k):
        raise FeedNotApproved("the Discord feed is not built: it needs separate approval and read-only access entered by a person")


def check_feed(feed):
    """A feed must offer fetch() and nothing that could send, reply, react, edit, delete or mark messages read."""
    if not callable(getattr(feed, "fetch", None)) or getattr(feed, "platform", None) not in PLATFORMS:
        raise ValueError("a feed needs fetch() and a platform of Teams or Discord")
    for name in dir(feed):
        if not name.startswith("_") and any(w in name.lower() for w in FORBIDDEN_FEED_METHODS):
            raise ValueError("the feed offers %r: feeds must be read-only" % name)
    return feed


# ----------------------------------------------------------------------------- the review queue
class ReviewQueue:
    """Entries a person reviews. Holds ids, refs, kinds, fingerprints and flags only. Nothing in it is ever executed."""

    def __init__(self, path=None):
        if path is not None and (not isinstance(path, str) or "://" in path):
            raise ValueError("the queue must be a local file")
        self.path, self.entries, self._src, self._fp = path, {}, set(), {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
                raise ValueError("the queue file is not readable: a person must check it")
            self.entries = data["entries"]
            for key, e in self.entries.items():
                self._fp[e.get("fingerprint")] = key
                self._src.update(e.get("sources", []))

    def _save(self):
        if self.path:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"entries": self.entries}, fh, sort_keys=True)
            os.replace(tmp, self.path)

    def add(self, rec):
        """-> ("new"|"merged"|"seen", key). `rec` carries no text."""
        src = rec["source"]
        if src in self._src:
            return "seen", None                                          # the same platform message re-fetched
        key = rec["key"]
        if key not in self.entries and rec["fingerprint"] in self._fp:
            key = self._fp[rec["fingerprint"]]                           # identical text, even if the reference could not be read twice
        if key in self.entries:
            e = self.entries[key]
            e["sources"].append(src)
            if rec["platform"] not in e["platforms"]:
                e["platforms"].append(rec["platform"])
            e["flags"] = sorted(set(e["flags"]) | set(rec["flags"]) | {"same request seen more than once: do it once"})
            e["warehouses"] = sorted(set(e.get("warehouses", [])) | set(rec.get("warehouses", [])))
            if e.get("review") == "REVIEWED":                                # a new message about something already reviewed: a person looks again
                e["review"] = "PENDING"
                e["flags"] = sorted(set(e["flags"]) | {"a new message arrived after this was reviewed: check whether it is a repeat"})
            self._src.add(src)
            self._save()
            return "merged", key
        self.entries[key] = {"status": rec["status"], "kind": rec["kind"], "group": rec["group"], "order_refs": rec["order_refs"],
                             "weak_refs": rec["weak_refs"], "warehouses": list(rec.get("warehouses", [])), "platforms": [rec["platform"]], "sources": [src],
                             "fingerprint": rec["fingerprint"], "flags": sorted(rec["flags"]), "review": "PENDING",
                             "executed": False, "automated": False}
        self._fp[rec["fingerprint"]] = key
        self._src.add(src)
        self._save()
        return "new", key

    def mark_reviewed(self, key):
        """A person has looked at the entry. This records nothing but that: it never executes the request."""
        if key not in self.entries:
            raise KeyError(key)
        self.entries[key]["review"] = "REVIEWED"
        self._save()


# ----------------------------------------------------------------------------- one message -> one record
def process(platform, raw, group_map):
    """A raw feed message -> a queue record (never text), or a refusal. Pure."""
    if not isinstance(raw, dict) or not isinstance(raw.get("message_id"), str) or not 1 <= len(raw["message_id"]) <= 80:
        return None, "message without a usable id"
    text = raw.get("text")
    if not isinstance(text, str) or not text.strip():
        return None, "message without text"
    src = "%s:%s" % (platform, raw["message_id"])
    flags, status = [], "CLASSIFIED"
    if len(text) > MAX_TEXT:
        text, flags = text[:MAX_TEXT], ["text longer than %d characters was cut" % MAX_TEXT]
    channel_group = (group_map or {}).get(raw.get("channel"))
    c = classify(text, channel_group)
    flags += c["flags"]
    strong, weak = extract_refs(text)
    if c["kind"] is None:
        status = "UNCERTAIN"
    if not strong and not weak:
        status, flags = "UNCERTAIN", flags + ["no order reference found: a person finds the order"]
    elif not strong:
        status, flags = "UNCERTAIN", flags + ["only a bare 7-digit number found: a person verifies it is an order"]
    elif len(strong) > 1:
        status, flags = "UNCERTAIN", flags + ["several order references: a person decides which"]
    if channel_group is None and c["kind"] is not None:
        status = "UNCERTAIN"
    if c["confidence"] == "channel":
        status = "UNCERTAIN"
    fp = fingerprint(text)
    refs = strong
    key = ("ref:%s|%s" % (refs[0], c["kind"])) if (len(refs) == 1 and c["kind"]) else "fp:" + fp
    return {"source": src, "platform": platform, "key": key, "fingerprint": fp, "status": status, "kind": c["kind"],
            "group": c["group"], "order_refs": refs, "weak_refs": weak, "warehouses": extract_warehouses(text), "flags": flags}, None


def run_intake(feeds, queue, group_map=None):
    """Fetch every feed (read-only), classify, and add to the queue. Returns counts; executes and sends nothing."""
    out = {"status": "OK", "new": 0, "merged": 0, "seen": 0, "refused": [], "errors": [], "warnings": [], "uncertain": 0,
           "actions_executed": 0, "messages_sent": 0, "orders_changed": 0}
    if not isinstance(queue, ReviewQueue):
        return {"status": "STOP", "reason": "a ReviewQueue is needed", "actions_executed": 0}
    batch = []
    for feed in feeds:
        try:
            check_feed(feed)
            msgs = feed.fetch()
        except Exception as e:                                           # one feed failing never stops the others
            out["errors"].append("%s: %s" % (getattr(feed, "platform", "?"), type(e).__name__))
            out["status"] = "PARTIAL"
            continue
        if not isinstance(msgs, list):
            out["errors"].append("%s: feed returned a non-list" % feed.platform)
            out["status"] = "PARTIAL"
            continue
        out["warnings"] += list(getattr(feed, "last_warnings", []) or [])
        batch += [(feed.platform, m) for m in msgs]
    if len(batch) > MAX_PER_RUN:
        return {"status": "STOP", "reason": "%d messages exceed the cap of %d" % (len(batch), MAX_PER_RUN), "actions_executed": 0}
    batch.sort(key=lambda pm: (str(pm[1].get("timestamp", "")) if isinstance(pm[1], dict) else "", pm[0]))
    for platform, raw in batch:
        rec, why = process(platform, raw, group_map)
        if rec is None:
            out["refused"].append(why)
            continue
        state, _ = queue.add(rec)
        out[state] += 1
        if state == "new" and rec["status"] == "UNCERTAIN":
            out["uncertain"] += 1
    return out
