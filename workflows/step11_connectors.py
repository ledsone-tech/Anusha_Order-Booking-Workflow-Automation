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
    if method == "GET" and (_GRAPH_MSGS.fullmatch(base) or _DISCORD_MSGS.fullmatch(base)):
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
        errors += e
        if not e:
            cfg["discord"] = {"token": Secret(dv["STEP11_DISCORD_BOT_TOKEN"]), "channels": ch}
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
        body["discord"] = sorted(cfg["discord"]["channels"].items())
    return APPROVAL_PREFIX + hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]


def describe(cfg):
    """A masked, safe summary for a person checking the setup."""
    out = {}
    if cfg.get("teams"):
        out["teams"] = {"tenant": "set", "client": "set", "client_secret": "***", "team": "set", "channels": sorted(cfg["teams"]["channels"])}
    if cfg.get("discord"):
        out["discord"] = {"bot_token": "***", "channels": sorted(cfg["discord"]["channels"])}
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


class TeamsFeed:
    platform = "Teams"

    def __init__(self, cfg, transport):
        self._cfg, self._transport, self.last_warnings = cfg, transport, []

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

    def fetch(self):
        self.last_warnings = []
        headers = {"Authorization": "Bot " + self._cfg["token"].reveal(), "Accept": "application/json"}
        out = []
        for name, cid in self._cfg["channels"].items():
            data = _get(self._transport, "https://discord.com/api/v10/channels/%s/messages?limit=%d" % (cid, DISCORD_PAGE), headers)
            items = data if isinstance(data, list) else []
            if len(items) >= DISCORD_PAGE:
                self.last_warnings.append("Discord %s returned a full page: older messages may be missed, poll more often" % name)
            for m in items:
                if not isinstance(m, dict) or m.get("type") not in (0, 19):
                    continue
                text = _strip(m.get("content"), "text")
                if not text:
                    self.last_warnings.append("Discord %s: a message had no text (is the Message Content intent enabled?)" % name)
                out.append({"message_id": str(m.get("id")), "channel": name, "timestamp": str(m.get("timestamp", "")), "text": text})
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
