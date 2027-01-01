"""Step 11 connectors: READ-ONLY Microsoft Teams and Discord feeds, built but NOT ENABLED.

Nothing here runs by itself. Reading real messages needs ALL of:
  1. credentials in environment variables set by a person (never files, never the repo, never output);
  2. the channel list in environment variables;
  3. an approval string bound to that exact platform/channel list (STEP11_FEEDS_APPROVAL), printed by `approval`;
  4. an explicit `poll --live` on the command line.
Without them every entry point refuses before any network object exists.

Read-only by construction:
  * a feed offers fetch() and nothing else (`step11_intake.check_feed` also enforces it);
  * every HTTP request passes `check_request`: GET on exactly the two list-messages endpoints (Graph channel messages,
    Discord channel messages) and ONE token POST to the Microsoft login endpoint. Sending, replying, reacting, editing,
    deleting, pinning, webhooks and every other path or host are refused before the network is touched;
  * no retry, no redirect following, no loop or scheduling (one poll per run), bounded response size and time;
  * secrets are wrapped (`Secret`) and never appear in repr, errors, queue files or CLI output.
Tested only with fake transports. It has NEVER talked to Microsoft or Discord (status: UNTESTED-LIVE).
"""
import datetime
import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import step11_intake as si

CONNECTORS_BUILT = True
LIVE_READS_APPROVED_BY_DEFAULT = False
APPROVAL_PREFIX = "APPROVED-STEP11-READONLY-FEEDS:"
LOGICAL_CHANNELS = ("msg", "post", "packlist", "germany")          # = the keys of the intake group map
TEAMS_PAGE = 50
DISCORD_PAGE = 100
MAX_BODY = 2_000_000
TIMEOUT = 15

_GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
_TEAMS_CHANNEL = re.compile(r"19:[A-Za-z0-9_\-]+@thread\.[A-Za-z0-9]+")
_SNOWFLAKE = re.compile(r"\d{17,20}")
_GUID_PATH = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
_CHANNEL_PATH = r"19(?:%3[Aa]|:)[A-Za-z0-9_\-]+(?:%40|@)thread\.[A-Za-z0-9]+"          # a Teams channel id, URL-encoded or not
_GRAPH_MSGS = re.compile(r"https://graph\.microsoft\.com/v1\.0/teams/%s/channels/%s/messages" % (_GUID_PATH, _CHANNEL_PATH))
_DISCORD_MSGS = re.compile(r"https://discord\.com/api/v10/channels/\d{17,20}/messages")
_DISCORD_ACTIVE = re.compile(r"https://discord\.com/api/v10/guilds/\d{17,20}/threads/active")
_DISCORD_ARCHIVED = re.compile(r"https://discord\.com/api/v10/channels/\d{17,20}/threads/archived/public")
_GRAPH_REPLIES = re.compile(r"https://graph\.microsoft\.com/v1\.0/teams/%s/channels/%s/messages/\d{10,20}/replies" % (_GUID_PATH, _CHANNEL_PATH))
_TOKEN = re.compile(r"https://login\.microsoftonline\.com/[0-9a-fA-F-]{36}/oauth2/v2\.0/token")


class ConfigError(Exception):
    """Configuration is missing or malformed. The message names variables, never values."""


class NotApproved(Exception):
    """The live-read approval is missing or does not match this exact configuration."""


class FeedError(Exception):
    """A request failed. Carries a status code or a short reason only: never a body, header or token."""


class Secret:
    """Holds a credential. Its repr/str never show it."""
    __slots__ = ("_v",)

    def __init__(self, value):
        self._v = value

    def reveal(self):
        return self._v

    def __repr__(self):
        return "Secret(***)"

    __str__ = __repr__


# ----------------------------------------------------------------------------- the read-only request gate
def check_request(method, url):
    """Raises FeedError unless this is one of the three allowed requests. Called before ANY network use."""
    if not isinstance(url, str) or not isinstance(method, str) or not url.startswith("https://"):
        raise FeedError("request refused: https only")
    base = url.split("?", 1)[0]
    if method == "GET" and (_GRAPH_MSGS.fullmatch(base) or _GRAPH_REPLIES.fullmatch(base) or _DISCORD_MSGS.fullmatch(base)
                            or _DISCORD_ACTIVE.fullmatch(base) or _DISCORD_ARCHIVED.fullmatch(base)):
        return
    if method == "POST" and _TOKEN.fullmatch(url):
        return
    raise FeedError("request refused: only reading channel messages and the token request are allowed")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class UrllibTransport:
    """The only code that touches the network. `opener(request, timeout)` is injectable so tests never do."""

    def __init__(self, opener=None):
        self._opener = opener or urllib.request.build_opener(_NoRedirect).open

    def request(self, method, url, headers=None, data=None):
        check_request(method, url)
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, method=method, headers=dict(headers or {}))
        try:
            resp = self._opener(req, TIMEOUT)
        except urllib.error.HTTPError as e:
            return e.code, None
        except Exception as e:
            raise FeedError("network error: %s" % type(e).__name__)
        try:
            status = getattr(resp, "status", 200)
            raw = resp.read(MAX_BODY + 1)
        finally:
            close = getattr(resp, "close", None)
            if close:
                close()
        if len(raw) > MAX_BODY:
            raise FeedError("response too large")
        try:
            return status, json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            raise FeedError("response is not JSON")


# ----------------------------------------------------------------------------- configuration from the environment only
def _channels(env, name, pattern, errors):
    raw = (env.get(name) or "").strip()
    out = {}
    for part in [p for p in raw.split(",") if p.strip()]:
        key, _, cid = part.strip().partition("=")
        if key not in LOGICAL_CHANNELS:
            errors.append("%s: unknown channel name (allowed: %s)" % (name, ", ".join(LOGICAL_CHANNELS)))
        elif not pattern.fullmatch(cid):
            errors.append("%s: the id for '%s' is not valid" % (name, key))
        elif key in out or cid in out.values():
            errors.append("%s: duplicate channel" % name)
        else:
            out[key] = cid
    if not out:
        errors.append("%s is missing" % name)
    return out


def load_config(env):
    """-> {"teams": {...}|None, "discord": {...}|None}. A platform is configured only if ALL its variables are present."""
    errors, cfg = [], {"teams": None, "discord": None}
    tv = {n: (env.get(n) or "").strip() for n in ("STEP11_TEAMS_TENANT_ID", "STEP11_TEAMS_CLIENT_ID", "STEP11_TEAMS_CLIENT_SECRET",
                                                    "STEP11_TEAMS_TEAM_ID", "STEP11_TEAMS_CHANNELS")}
    if any(tv.values()):
        e = []
        for n in ("STEP11_TEAMS_TENANT_ID", "STEP11_TEAMS_CLIENT_ID", "STEP11_TEAMS_TEAM_ID"):
            if not _GUID.fullmatch(tv[n]):
                e.append("%s is missing or not a GUID" % n)
        if not tv["STEP11_TEAMS_CLIENT_SECRET"]:
            e.append("STEP11_TEAMS_CLIENT_SECRET is missing")
        ch = _channels(env, "STEP11_TEAMS_CHANNELS", _TEAMS_CHANNEL, e)
        errors += e
        if not e:
            cfg["teams"] = {"tenant": tv["STEP11_TEAMS_TENANT_ID"], "client": tv["STEP11_TEAMS_CLIENT_ID"], "team": tv["STEP11_TEAMS_TEAM_ID"],
                            "secret": Secret(tv["STEP11_TEAMS_CLIENT_SECRET"]), "channels": ch}
    dv = {n: (env.get(n) or "").strip() for n in ("STEP11_DISCORD_BOT_TOKEN", "STEP11_DISCORD_CHANNELS")}
    if any(dv.values()):
        e = []
        if not dv["STEP11_DISCORD_BOT_TOKEN"]:
            e.append("STEP11_DISCORD_BOT_TOKEN is missing")
        ch = _channels(env, "STEP11_DISCORD_CHANNELS", _SNOWFLAKE, e)
        guild = (env.get("STEP11_DISCORD_GUILD_ID") or "").strip()
        forums = [f.strip() for f in (env.get("STEP11_DISCORD_FORUMS") or "").split(",") if f.strip()]
        if guild and not _SNOWFLAKE.fullmatch(guild):
            e.append("STEP11_DISCORD_GUILD_ID is not valid")
        if forums and not guild:
            e.append("STEP11_DISCORD_FORUMS needs STEP11_DISCORD_GUILD_ID (forum posts are threads)")
        if any(f not in ch for f in forums):
            e.append("STEP11_DISCORD_FORUMS names a channel that is not in STEP11_DISCORD_CHANNELS")
        errors += e
        if not e:
            cfg["discord"] = {"token": Secret(dv["STEP11_DISCORD_BOT_TOKEN"]), "channels": ch, "guild": guild or None,
                              "forums": sorted(set(forums))}
    if errors:
        raise ConfigError("; ".join(errors))
    if not cfg["teams"] and not cfg["discord"]:
        raise ConfigError("no platform is configured (set the STEP11_TEAMS_* and/or STEP11_DISCORD_* variables)")
    return cfg


def approval_for(cfg):
    """The exact string a person must set as STEP11_FEEDS_APPROVAL. It binds platform, tenant/team and channel ids, never secrets."""
    body = {}
    if cfg.get("teams"):
        t = cfg["teams"]
        body["teams"] = [t["tenant"].lower(), t["team"].lower(), sorted(t["channels"].items())]
    if cfg.get("discord"):
        d = cfg["discord"]
        body["discord"] = (sorted(d["channels"].items()) if not d.get("guild")
                           else {"channels": sorted(d["channels"].items()), "guild": d["guild"], "forums": sorted(d.get("forums", []))})
    return APPROVAL_PREFIX + hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]


def describe(cfg):
    """A masked, safe summary for a person checking the setup."""
    out = {}
    if cfg.get("teams"):
        out["teams"] = {"tenant": "set", "client": "set", "client_secret": "***", "team": "set", "channels": sorted(cfg["teams"]["channels"])}
    if cfg.get("discord"):
        out["discord"] = {"bot_token": "***", "channels": sorted(cfg["discord"]["channels"]),
                          "threads": "on" if cfg["discord"].get("guild") else "off", "forums": sorted(cfg["discord"].get("forums", []))}
    return out


# ----------------------------------------------------------------------------- the feeds (fetch() only)
def _strip(content, content_type):
    text = content or ""
    if content_type == "html":
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", text).strip()


def _get(transport, url, headers):
    status, data = transport.request("GET", url, headers=headers)
    if status != 200 or not isinstance(data, (dict, list)):
        raise FeedError("request failed with status %s" % status)        # no body, no headers, no token
    return data


DISCORD_EPOCH_MS = 1420070400000


def parse_ts(value):
    """ISO time (with Z or an offset) -> aware datetime, or None when it cannot be read."""
    if not isinstance(value, str) or not value:
        return None
    try:
        d = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def snowflake_for(dt):
    """The smallest Discord message id for a time (used to ask for messages after a moment)."""
    return max(0, (int(dt.timestamp() * 1000) - DISCORD_EPOCH_MS) << 22)


def _same_base(url, base):
    return isinstance(url, str) and url.split("?", 1)[0] == base


class TeamsFeed:
    platform = "Teams"

    def __init__(self, cfg, transport):
        self._cfg, self._transport, self.last_warnings = cfg, transport, []

    def channels(self):
        return list(self._cfg["channels"])

    def _headers(self):
        return {"Authorization": "Bearer " + self._token(), "Accept": "application/json"}

    @staticmethod
    def _normal(m, name, parent=None):
        body = m.get("body") or {}
        frm = m.get("from") or {}
        who = frm.get("user") or frm.get("application") or {}
        created, edited = str(m.get("createdDateTime", "")), m.get("lastModifiedDateTime")
        return {"message_id": str(m.get("id")), "parent_id": parent, "channel": name, "sender_id": who.get("id"),
                "sender_name": who.get("displayName"), "content": _strip(body.get("content"), body.get("contentType")),
                "created_at": created, "edited_at": edited if edited and edited != created else None,
                "attachments": len(m.get("attachments") or [])}

    def read_channel(self, name, cursor=None, since=None, max_pages=5, overlap_hours=24):
        """Newest-first paging of one channel's top-level messages. Stops at the cursor (minus an overlap that catches recent
        edits) or at `since`. -> {"messages", "cursor", "complete", "pages"}. `complete` is False when the page cap was hit
        before the stopping point: the caller must NOT advance its cursor then."""
        if name not in self._cfg["channels"]:
            raise FeedError("unknown channel")
        headers = self._headers()
        base = "https://graph.microsoft.com/v1.0/teams/%s/channels/%s/messages" % (
            urllib.parse.quote(self._cfg["team"], safe=""), urllib.parse.quote(self._cfg["channels"][name], safe=""))
        stop = None
        if cursor and parse_ts(cursor):
            stop = parse_ts(cursor) - datetime.timedelta(hours=overlap_hours)
        elif since is not None:
            stop = since
        url, pages, msgs, newest, complete = "%s?$top=%d" % (base, TEAMS_PAGE), 0, [], parse_ts(cursor), False
        while url and pages < max_pages:
            data = _get(self._transport, url, headers)
            pages += 1
            hit = False
            for m in (data.get("value", []) if isinstance(data, dict) else []):
                if not isinstance(m, dict) or m.get("messageType") != "message" or m.get("deletedDateTime"):
                    continue
                created = parse_ts(m.get("createdDateTime"))
                if created is None:
                    raise FeedError("a message has no readable time")
                if stop is not None and created < stop:
                    hit = True
                    break
                msgs.append(self._normal(m, name))
                if newest is None or created > newest:
                    newest = created
            if hit:
                complete = True
                break
            nxt = data.get("@odata.nextLink") if isinstance(data, dict) else None
            if nxt is not None and not _same_base(nxt, base):
                raise FeedError("unexpected paging link")
            url = nxt
            if not url:
                complete = True
        return {"messages": msgs, "cursor": newest.isoformat() if newest else None, "complete": complete, "pages": pages}

    def read_replies(self, name, parent_ids, max_calls=50):
        """Replies to the given top-level messages (one call each, two pages at most). -> list of normalised replies."""
        if name not in self._cfg["channels"]:
            raise FeedError("unknown channel")
        headers = self._headers()
        out = []
        for pid in list(parent_ids)[:max_calls]:
            if not re.fullmatch(r"\d{10,20}", str(pid)):
                continue
            base = "https://graph.microsoft.com/v1.0/teams/%s/channels/%s/messages/%s/replies" % (
                urllib.parse.quote(self._cfg["team"], safe=""), urllib.parse.quote(self._cfg["channels"][name], safe=""), pid)
            url, pages = base + "?$top=%d" % TEAMS_PAGE, 0
            while url and pages < 2:
                data = _get(self._transport, url, headers)
                pages += 1
                for m in (data.get("value", []) if isinstance(data, dict) else []):
                    if isinstance(m, dict) and m.get("messageType") == "message" and not m.get("deletedDateTime"):
                        out.append(self._normal(m, name, parent=str(pid)))
                nxt = data.get("@odata.nextLink") if isinstance(data, dict) else None
                if nxt is not None and not _same_base(nxt, base):
                    raise FeedError("unexpected paging link")
                url = nxt
        return out

    def _token(self):
        c = self._cfg
        status, data = self._transport.request(
            "POST", "https://login.microsoftonline.com/%s/oauth2/v2.0/token" % c["tenant"],
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "client_id": c["client"], "client_secret": c["secret"].reveal(),
                  "scope": "https://graph.microsoft.com/.default"})
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get("access_token"), str):
            raise FeedError("token request failed with status %s" % status)
        return data["access_token"]

    def fetch(self):
        self.last_warnings = []
        headers = {"Authorization": "Bearer " + self._token(), "Accept": "application/json"}
        out = []
        for name, cid in self._cfg["channels"].items():
            url = "https://graph.microsoft.com/v1.0/teams/%s/channels/%s/messages?$top=%d" % (
                urllib.parse.quote(self._cfg["team"], safe=""), urllib.parse.quote(cid, safe=""), TEAMS_PAGE)
            data = _get(self._transport, url, headers)
            items = data.get("value", []) if isinstance(data, dict) else []
            if len(items) >= TEAMS_PAGE:
                self.last_warnings.append("Teams %s returned a full page: older messages may be missed, poll more often" % name)
            for m in items:
                if not isinstance(m, dict) or m.get("messageType") != "message" or m.get("deletedDateTime"):
                    continue
                body = m.get("body") or {}
                out.append({"message_id": str(m.get("id")), "channel": name, "timestamp": str(m.get("createdDateTime", "")),
                            "text": _strip(body.get("content"), body.get("contentType"))})
        return out


class DiscordFeed:
    platform = "Discord"

    def __init__(self, cfg, transport):
        self._cfg, self._transport, self.last_warnings = cfg, transport, []
        self._threads = {}          # thread id -> logical channel. Only ids the API LISTED under a configured channel can be read.

    def channels(self):
        return list(self._cfg["channels"])

    def forums(self):
        return list(self._cfg.get("forums", []))

    def threads_enabled(self):
        return bool(self._cfg.get("guild"))

    def _headers(self):
        return {"Authorization": "Bot " + self._cfg["token"].reveal(), "Accept": "application/json"}

    def _note_text(self, m, name):
        if not _strip(m.get("content"), "text") and not m.get("attachments"):
            w = "Discord %s: a message had no text (is the Message Content intent enabled?)" % name
            if w not in self.last_warnings:
                self.last_warnings.append(w)

    @staticmethod
    def _normal(m, name, thread_id=None):
        a = m.get("author") or {}
        return {"message_id": str(m.get("id")), "parent_id": None, "thread_id": thread_id, "channel": name, "sender_id": a.get("id"),
                "sender_name": a.get("global_name") or a.get("username"), "content": _strip(m.get("content"), "text"),
                "created_at": str(m.get("timestamp", "")), "edited_at": m.get("edited_timestamp"),
                "attachments": len(m.get("attachments") or [])}

    # ---------------------------------------------------------------- threads and forum posts (they are channels of their own)
    def list_active_threads(self):
        """Active threads and forum posts under the configured channels (one call per guild). Needs STEP11_DISCORD_GUILD_ID."""
        if not self.threads_enabled():
            return []
        data = _get(self._transport, "https://discord.com/api/v10/guilds/%s/threads/active" % self._cfg["guild"], self._headers())
        parents = {cid: name for name, cid in self._cfg["channels"].items()}
        out = []
        for t in (data.get("threads", []) if isinstance(data, dict) else []):
            if isinstance(t, dict) and str(t.get("parent_id")) in parents and str(t.get("id", "")).isdigit():
                name = parents[str(t["parent_id"])]
                self._threads[str(t["id"])] = name
                out.append({"thread_id": str(t["id"]), "name": str(t.get("name", ""))[:200], "channel": name, "archived": False})
        return out

    def list_archived_threads(self, name, since=None, max_pages=3):
        """Public archived threads of one channel, newest archived first, down to `since` (all, up to the cap, when None).
        Private archived threads need the Manage Threads permission and are not read."""
        if name not in self._cfg["channels"] or not self.threads_enabled():
            return []
        cid, before, out = self._cfg["channels"][name], None, []
        for _ in range(max_pages):
            url = "https://discord.com/api/v10/channels/%s/threads/archived/public?limit=100" % cid
            if before:
                url += "&before=" + urllib.parse.quote(before, safe="")
            data = _get(self._transport, url, self._headers())
            ths = [t for t in (data.get("threads", []) if isinstance(data, dict) else []) if isinstance(t, dict)]
            if not ths:
                break
            stop = False
            for t in ths:
                ats = (t.get("thread_metadata") or {}).get("archive_timestamp")
                if since is not None and (parse_ts(ats) is None or parse_ts(ats) < since):
                    stop = True
                    break
                if str(t.get("id", "")).isdigit():
                    self._threads[str(t["id"])] = name
                    out.append({"thread_id": str(t["id"]), "name": str(t.get("name", ""))[:200], "channel": name, "archived": True})
            last = (ths[-1].get("thread_metadata") or {}).get("archive_timestamp")
            if stop or not (isinstance(data, dict) and data.get("has_more")) or not last:
                break
            before = last
        return out

    def read_thread(self, name, thread_id, cursor=None, since=None, max_pages=5):
        """Messages of one thread or forum post. Only ids listed by list_*_threads under a configured channel are readable."""
        if self._threads.get(str(thread_id)) != name:
            raise FeedError("unknown thread")
        return self._read(name, str(thread_id), str(thread_id), cursor, since, max_pages)

    # ---------------------------------------------------------------- messages
    def read_channel(self, name, cursor=None, since=None, max_pages=5):
        """Forward paging with `after=<id>` (oldest block first, so the cursor advances without gaps). With no cursor and no
        `since`: the newest 100, then `before=` pages back up to the cap. -> {"messages", "cursor", "complete", "pages", "resumable"}."""
        if name not in self._cfg["channels"]:
            raise FeedError("unknown channel")
        if name in self.forums():
            raise FeedError("a forum channel has no messages of its own: read its posts (threads)")
        return self._read(name, self._cfg["channels"][name], None, cursor, since, max_pages)

    def _read(self, name, channel_id, thread_id, cursor, since, max_pages):
        base = "https://discord.com/api/v10/channels/%s/messages" % channel_id
        after = int(cursor) if cursor and str(cursor).isdigit() else (snowflake_for(since) if since is not None else None)
        resume = after is not None
        before, pages, msgs, top, complete = None, 0, [], int(cursor) if cursor and str(cursor).isdigit() else 0, False
        while pages < max_pages:
            q = "?limit=%d" % DISCORD_PAGE + ("&after=%d" % after if after is not None else "") + ("&before=%d" % before if before else "")
            items = _get(self._transport, base + q, self._headers())
            pages += 1
            if not isinstance(items, list):
                raise FeedError("unexpected response")
            ids = [int(m["id"]) for m in items if isinstance(m, dict) and str(m.get("id", "")).isdigit()]
            if not ids:
                complete = True
                break
            top = max(top, max(ids))
            for m in items:
                if isinstance(m, dict) and m.get("type") in (0, 19) and str(m.get("id", "")).isdigit():
                    self._note_text(m, name)
                    msgs.append(self._normal(m, name, thread_id))
            if len(items) < DISCORD_PAGE:
                complete = True
                break
            if after is not None:
                after = max(ids)
            else:
                before = min(ids)
        return {"messages": msgs, "cursor": str(top) if top else None, "complete": complete, "pages": pages,
                "resumable": resume}   # forward paging: what was read is contiguous, so the cursor may advance even when incomplete

    def fetch(self):
        """The newest page of each (non-forum) channel, for the review-queue pipeline."""
        self.last_warnings = []
        out = []
        for name, cid in self._cfg["channels"].items():
            if name in self.forums():
                continue
            data = _get(self._transport, "https://discord.com/api/v10/channels/%s/messages?limit=%d" % (cid, DISCORD_PAGE), self._headers())
            items = data if isinstance(data, list) else []
            if len(items) >= DISCORD_PAGE:
                self.last_warnings.append("Discord %s returned a full page: older messages may be missed, poll more often" % name)
            for m in items:
                if not isinstance(m, dict) or m.get("type") not in (0, 19):
                    continue
                self._note_text(m, name)
                out.append({"message_id": str(m.get("id")), "channel": name, "timestamp": str(m.get("timestamp", "")),
                            "text": _strip(m.get("content"), "text")})
        return out


def build_feeds(env, transport=None):
    """Config -> feeds, ONLY with the matching approval. Raises ConfigError / NotApproved before any network object exists."""
    cfg = load_config(env)
    need = approval_for(cfg)
    if (env.get("STEP11_FEEDS_APPROVAL") or "") != need:
        raise NotApproved("live reads are not approved for this exact configuration (the approval must be %s)" % need)
    transport = transport or UrllibTransport()
    feeds = []
    if cfg["teams"]:
        feeds.append(TeamsFeed(cfg["teams"], transport))
    if cfg["discord"]:
        feeds.append(DiscordFeed(cfg["discord"], transport))
    return feeds


GROUP_MAP = {"msg": "msg_post", "post": "msg_post", "packlist": "packlist_label_issue", "germany": "germany_not_sending"}


def poll(env, queue_path, transport=None):
    """ONE read-only poll of every configured feed into the review queue. Returns the intake counts. No loop."""
    feeds = build_feeds(env, transport)
    return si.run_intake(feeds, si.ReviewQueue(queue_path), GROUP_MAP)


def main(argv, env, out=sys.stdout, transport=None):
    usage = "usage: step11_connectors.py {check-config | approval | poll --live}"
    cmd = argv[1] if len(argv) > 1 else ""
    try:
        if cmd == "check-config" and len(argv) == 2:
            print(json.dumps(describe(load_config(env)), indent=2), file=out)
            return 0
        if cmd == "approval" and len(argv) == 2:
            print(approval_for(load_config(env)), file=out)
            return 0
        if cmd == "poll" and argv[2:] == ["--live"]:
            qp = (env.get("STEP11_QUEUE_FILE") or "").strip()
            if not qp:
                raise ConfigError("STEP11_QUEUE_FILE is missing (a local file outside the repo)")
            print(json.dumps(poll(env, qp, transport), indent=2, default=str), file=out)
            return 0
    except (ConfigError, NotApproved, FeedError, ValueError) as e:
        print("STOP: %s" % e, file=out)
        return 1
    print(usage, file=out)
    return 2


if __name__ == "__main__":
    import os
    sys.exit(main(sys.argv, os.environ))
