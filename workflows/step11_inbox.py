"""Step 11 unified Teams + Discord message INBOX: receive, store and show every message. LOCAL, READ-ONLY, NOT ENABLED.

What it is: a persistent local store of every message the read-only connectors return (content, sender, channel, platform,
timestamps, Teams replies, Discord threads and forum posts), an incremental sync with per-channel cursors, sync status, error
handling, missed-message recovery (manual and automatic), a gated foreground scheduler, and read-only viewers (CLI, escaped HTML
export and a loopback web page in `step11_inbox_web.py`). What it is NOT: no classification, no replies, no order action, no
review-queue entries (`step11_intake` does classification separately and is untouched). It never writes to Teams, Discord or the
OM; the connectors' request allowlist (`step11_connectors.check_request`) permits only reads.

Storage: one SQLite file (stdlib) that must live OUTSIDE the repository (customer data). Duplicate prevention is a primary key
(platform, message id); an edit keeps the old text in a revisions table; a message that disappears from a COMPLETE re-read is
flagged `deleted_seen_at` (kept, never silently removed). A channel's messages, cursor and status are written in ONE transaction,
so a crash can never advance a cursor past unsaved messages. Message text is untrusted data: control characters are removed and
it is exported only after HTML escaping; it is never executed and never sent anywhere.

Live use needs the connector gates (credentials in environment variables + STEP11_FEEDS_APPROVAL), its own STEP11_INBOX_APPROVAL
(it stores message content), STEP11_INBOX_DISK_ENCRYPTED=yes (a person's statement that the folder is on an encrypted disk with
restricted access; the application does not encrypt) and an explicit `sync --live`. Scheduling additionally needs
STEP11_SCHEDULE_APPROVAL and is a foreground loop the person starts (no service is installed). Tested only with fake transports;
NEVER run against Microsoft or Discord.
"""
import datetime
import hashlib
import html
import json
import os
import re
import sqlite3
import sys

import step11_connectors as sc

INBOX_BUILT = True
INBOX_APPROVAL_PREFIX = "APPROVED-STEP11-INBOX:"
SCHEDULE_APPROVAL_PREFIX = "APPROVED-STEP11-SCHEDULE:"
REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
THREAD_WINDOW_HOURS = 72          # Teams replies are re-read for top-level messages this young ...
MAX_THREAD_CALLS = 50             # ... at most this many per run
MAX_RECOVER_THREAD_CALLS = 200
MAX_DISCORD_THREADS = 50          # Discord threads / forum posts read per run
MAX_PAGES = 5
MAX_CONTENT = 20000
MIN_INTERVAL, MAX_INTERVAL, MAX_SCHEDULED_RUNS, MAX_FAILURES, MAX_RECOVER_DAYS = 300, 86400, 2000, 5, 14
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_LIKE = re.compile(r"([\\%_])")

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  platform TEXT NOT NULL, message_id TEXT NOT NULL, channel TEXT NOT NULL, parent_id TEXT, thread_id TEXT,
  sender_id TEXT, sender_name TEXT, content TEXT NOT NULL, content_hash TEXT NOT NULL,
  created_at TEXT NOT NULL, edited_at TEXT, attachments INTEGER NOT NULL DEFAULT 0,
  received_at TEXT NOT NULL, revisions INTEGER NOT NULL DEFAULT 0, deleted_seen_at TEXT,
  PRIMARY KEY (platform, message_id));
CREATE INDEX IF NOT EXISTS ix_messages_created ON messages(created_at);
CREATE TABLE IF NOT EXISTS revisions (
  platform TEXT NOT NULL, message_id TEXT NOT NULL, content TEXT NOT NULL, content_hash TEXT NOT NULL, seen_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS threads (platform TEXT NOT NULL, channel TEXT NOT NULL, thread_id TEXT NOT NULL, name TEXT,
  state TEXT NOT NULL, last_seen_at TEXT NOT NULL, PRIMARY KEY (platform, thread_id));
CREATE TABLE IF NOT EXISTS cursors (platform TEXT NOT NULL, channel TEXT NOT NULL, cursor TEXT, updated_at TEXT NOT NULL,
  PRIMARY KEY (platform, channel));
CREATE TABLE IF NOT EXISTS channel_status (platform TEXT NOT NULL, channel TEXT NOT NULL, state TEXT NOT NULL, note TEXT,
  last_ok_at TEXT, last_attempt_at TEXT NOT NULL, PRIMARY KEY (platform, channel));
CREATE TABLE IF NOT EXISTS sync_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, finished_at TEXT,
  mode TEXT NOT NULL, status TEXT, new_count INTEGER DEFAULT 0, updated_count INTEGER DEFAULT 0, duplicate_count INTEGER DEFAULT 0,
  error_count INTEGER DEFAULT 0, note TEXT);
"""


class InboxError(Exception):
    """A storage or sync rule was broken. The message never carries message text or a secret."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _clean(text):
    return _CTRL.sub("", text if isinstance(text, str) else "")


def _norm_ts(value):
    """A time as UTC ISO with milliseconds (so text order = time order); an unreadable value is kept as it was."""
    d = sc.parse_ts(value)
    return d.astimezone(datetime.timezone.utc).isoformat(timespec="milliseconds") if d else value


def check_local_path(path, what="inbox file"):
    """A local absolute file path outside the repository. Raises InboxError otherwise."""
    if not isinstance(path, str) or not path.strip() or "://" in path or "\x00" in path:
        raise InboxError("the %s must be a local file path" % what)
    full = os.path.realpath(os.path.abspath(path))
    try:
        inside = os.path.commonpath([full, REPO_ROOT]) == REPO_ROOT
    except ValueError:
        inside = False                                        # different drive: certainly outside
    if inside:
        raise InboxError("the %s must be OUTSIDE the repository (it holds customer data)" % what)
    if not os.path.isdir(os.path.dirname(full)):
        raise InboxError("the folder of the %s does not exist" % what)
    return full


class InboxStore:
    def __init__(self, path, readonly=False, check_same_thread=True):
        self.path = check_local_path(path)
        self.readonly, self.last_marked_deleted = readonly, 0
        if readonly:
            if not os.path.isfile(self.path):
                raise InboxError("the inbox database does not exist")
            uri = "file:%s?mode=ro" % self.path.replace("\\", "/").replace("?", "%3f").replace("#", "%23")
            self.db = sqlite3.connect(uri, uri=True, isolation_level=None, check_same_thread=check_same_thread)
            self.db.row_factory = sqlite3.Row
            return
        fresh = not os.path.exists(self.path)
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=check_same_thread)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA secure_delete=ON")
            self.db.executescript(SCHEMA)
            have = {r["name"] for r in self.db.execute("PRAGMA table_info(messages)")}
            for col in ("thread_id", "deleted_seen_at"):                  # databases made by an earlier version
                if col not in have:
                    self.db.execute("ALTER TABLE messages ADD COLUMN %s TEXT" % col)
        except Exception:
            self.db.close()                                               # a corrupt file must not leave a handle open
            raise
        if fresh:
            try:
                os.chmod(self.path, 0o600)                    # best effort; on Windows rely on the folder ACL / disk encryption
            except OSError:
                pass

    def close(self):
        self.db.close()

    def _write_guard(self):
        if self.readonly:
            raise InboxError("this store was opened read-only")

    # ---------------------------------------------------------------- writing (sync only)
    def save_channel(self, platform, channel, msgs, cursor, state, note, now=None, key=None, window=None):
        """All of one unit's messages, its cursor and its status in ONE transaction. -> (new, updated, duplicate).
        `key` is the cursor/status key (a thread uses "channel#threadid"). `window` = {"since": datetime, "seen": set, "thread_id": id|None}
        marks stored top-level messages that a COMPLETE re-read no longer returns as deleted at the source."""
        self._write_guard()
        now, key = now or _now(), key or channel
        new = upd = dup = 0
        self.last_marked_deleted = 0
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for m in msgs:
                h = hashlib.sha256(m["content"].encode("utf-8")).hexdigest()[:32]
                created, edited = _norm_ts(m["created_at"]), (_norm_ts(m.get("edited_at")) if m.get("edited_at") else None)
                row = self.db.execute("SELECT content, content_hash FROM messages WHERE platform=? AND message_id=?",
                                      (platform, m["message_id"])).fetchone()
                if row is None:
                    self.db.execute("INSERT INTO messages (platform,message_id,channel,parent_id,thread_id,sender_id,sender_name,content,content_hash,"
                                    "created_at,edited_at,attachments,received_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                    (platform, m["message_id"], channel, m.get("parent_id"), m.get("thread_id"), m.get("sender_id"), m.get("sender_name"),
                                     m["content"], h, created, edited, int(m.get("attachments") or 0), now))
                    new += 1
                elif row["content_hash"] != h:
                    self.db.execute("INSERT INTO revisions VALUES (?,?,?,?,?)", (platform, m["message_id"], row["content"], row["content_hash"], now))
                    self.db.execute("UPDATE messages SET content=?, content_hash=?, edited_at=?, revisions=revisions+1 WHERE platform=? AND message_id=?",
                                    (m["content"], h, edited, platform, m["message_id"]))
                    upd += 1
                else:
                    dup += 1
            if cursor is not None:
                self.db.execute("INSERT INTO cursors VALUES (?,?,?,?) ON CONFLICT(platform,channel) DO UPDATE SET cursor=excluded.cursor, updated_at=excluded.updated_at",
                                (platform, key, cursor, now))
            if window is not None:
                tid = window.get("thread_id")
                for r in self.db.execute("SELECT message_id, created_at FROM messages WHERE platform=? AND channel=? AND IFNULL(thread_id,'')=? "
                                         "AND parent_id IS NULL AND deleted_seen_at IS NULL", (platform, channel, tid or "")).fetchall():
                    t = sc.parse_ts(r["created_at"])
                    if t is not None and t >= window["since"] and r["message_id"] not in window["seen"]:
                        self.db.execute("UPDATE messages SET deleted_seen_at=? WHERE platform=? AND message_id=?", (now, platform, r["message_id"]))
                        self.last_marked_deleted += 1
            self.set_status(platform, key, state, note, now, ok=state in ("ok", "partial_history"))
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        return new, upd, dup

    def set_status(self, platform, channel, state, note, now=None, ok=False):
        self._write_guard()
        now = now or _now()
        self.db.execute("INSERT INTO channel_status (platform,channel,state,note,last_ok_at,last_attempt_at) VALUES (?,?,?,?,?,?) "
                        "ON CONFLICT(platform,channel) DO UPDATE SET state=excluded.state, note=excluded.note, last_attempt_at=excluded.last_attempt_at, "
                        "last_ok_at=CASE WHEN ? THEN excluded.last_attempt_at ELSE channel_status.last_ok_at END",
                        (platform, channel, state, note, now if ok else None, now, 1 if ok else 0))

    def upsert_thread(self, platform, channel, thread_id, name, state, now=None):
        self._write_guard()
        self.db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?) ON CONFLICT(platform,thread_id) DO UPDATE SET name=excluded.name, "
                        "state=excluded.state, last_seen_at=excluded.last_seen_at", (platform, channel, thread_id, name, state, now or _now()))

    def set_thread_state(self, platform, thread_id, state):
        self._write_guard()
        self.db.execute("UPDATE threads SET state=? WHERE platform=? AND thread_id=?", (state, platform, thread_id))

    def thread(self, platform, thread_id):
        r = self.db.execute("SELECT * FROM threads WHERE platform=? AND thread_id=?", (platform, thread_id)).fetchone()
        return dict(r) if r else None

    def threads(self, platform, states=("active", "pending")):
        q = ",".join("?" * len(states))
        return [dict(r) for r in self.db.execute("SELECT * FROM threads WHERE platform=? AND state IN (%s) ORDER BY state, last_seen_at DESC" % q, (platform, *states))]

    def start_run(self, mode):
        self._write_guard()
        return self.db.execute("INSERT INTO sync_runs (started_at, mode) VALUES (?,?)", (_now(), mode)).lastrowid

    def finish_run(self, run_id, status, new, upd, dup, errors, note=None):
        self._write_guard()
        self.db.execute("UPDATE sync_runs SET finished_at=?, status=?, new_count=?, updated_count=?, duplicate_count=?, error_count=?, note=? WHERE id=?",
                        (_now(), status, new, upd, dup, errors, note, run_id))

    def purge(self, days, now=None):
        """Retention: delete messages (and their revisions) created more than `days` ago. -> number of messages removed."""
        self._write_guard()
        if not isinstance(days, int) or isinstance(days, bool) or days < 1:
            raise InboxError("days must be a whole number of at least 1")
        cut = (now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(days=days)
        rows = [(r["platform"], r["message_id"]) for r in self.db.execute("SELECT platform, message_id, created_at FROM messages")
                if (sc.parse_ts(r["created_at"]) or datetime.datetime.max.replace(tzinfo=datetime.timezone.utc)) < cut]
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for p, i in rows:
                self.db.execute("DELETE FROM revisions WHERE platform=? AND message_id=?", (p, i))
                self.db.execute("DELETE FROM messages WHERE platform=? AND message_id=?", (p, i))
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        return len(rows)

    # ---------------------------------------------------------------- reading (viewers)
    def cursor(self, platform, channel):
        r = self.db.execute("SELECT cursor FROM cursors WHERE platform=? AND channel=?", (platform, channel)).fetchone()
        return r["cursor"] if r else None

    def cursor_age(self, platform, channel):
        """When this unit's cursor was last saved ('' when it never was): used to read the least recently read threads first."""
        r = self.db.execute("SELECT updated_at FROM cursors WHERE platform=? AND channel=?", (platform, channel)).fetchone()
        return r["updated_at"] if r else ""

    def recent_top_level_ids(self, platform, channel, hours=THREAD_WINDOW_HOURS, cap=MAX_THREAD_CALLS, now=None):
        cut = ((now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(hours=hours))
        ids = [(sc.parse_ts(r["created_at"]), r["message_id"]) for r in self.db.execute(
            "SELECT message_id, created_at FROM messages WHERE platform=? AND channel=? AND parent_id IS NULL AND thread_id IS NULL", (platform, channel))]
        return [i for t, i in sorted((x for x in ids if x[0] and x[0] >= cut), key=lambda x: x[0], reverse=True)][:cap]

    @staticmethod
    def _where(platform, channel, q, sender, since, thread_id, hide_deleted):
        sql, args = " WHERE 1=1", []
        for col, val in (("m.platform", platform), ("m.channel", channel), ("m.thread_id", thread_id)):
            if val:
                sql, args = sql + " AND %s=?" % col, args + [val]
        if q:
            sql, args = sql + " AND m.content LIKE ? ESCAPE '\\'", args + ["%" + _LIKE.sub(r"\\\1", q) + "%"]
        if sender:
            sql, args = sql + " AND (m.sender_name LIKE ? ESCAPE '\\' OR m.sender_id=?)", args + ["%" + _LIKE.sub(r"\\\1", sender) + "%", sender]
        if since:
            sql, args = sql + " AND m.created_at >= ?", args + [_norm_ts(since)]
        if hide_deleted:
            sql += " AND m.deleted_seen_at IS NULL"
        return sql, args

    def list(self, platform=None, channel=None, limit=50, offset=0, q=None, sender=None, since=None, thread_id=None, hide_deleted=False):
        where, args = self._where(platform, channel, q, sender, since, thread_id, hide_deleted)
        sql = ("SELECT m.*, t.name AS thread_name FROM messages m LEFT JOIN threads t ON t.platform=m.platform AND t.thread_id=m.thread_id"
               + where + " ORDER BY m.created_at DESC, m.message_id DESC LIMIT ? OFFSET ?")
        return [dict(r) for r in self.db.execute(sql, args + [max(1, min(int(limit), 500)), max(0, int(offset))])]

    def count(self, platform=None, channel=None, q=None, sender=None, since=None, thread_id=None, hide_deleted=False):
        where, args = self._where(platform, channel, q, sender, since, thread_id, hide_deleted)
        return self.db.execute("SELECT COUNT(*) FROM messages m" + where, args).fetchone()[0]

    def get(self, platform, message_id):
        r = self.db.execute("SELECT m.*, t.name AS thread_name FROM messages m LEFT JOIN threads t ON t.platform=m.platform AND t.thread_id=m.thread_id "
                            "WHERE m.platform=? AND m.message_id=?", (platform, message_id)).fetchone()
        if r is None:
            return None
        d = dict(r)
        d["history"] = [dict(x) for x in self.db.execute("SELECT content, seen_at FROM revisions WHERE platform=? AND message_id=? ORDER BY seen_at", (platform, message_id))]
        return d

    def context(self, platform, message_id):
        """A message with its place in a conversation: the parent (Teams reply), its replies, and the other messages of its thread."""
        m = self.get(platform, message_id)
        if m is None:
            return None
        out = {"message": m, "parent": self.get(platform, m["parent_id"]) if m["parent_id"] else None,
               "replies": [dict(r) for r in self.db.execute("SELECT * FROM messages WHERE platform=? AND parent_id=? ORDER BY created_at", (platform, message_id))],
               "thread": []}
        if m["thread_id"]:
            out["thread"] = [dict(r) for r in self.db.execute("SELECT * FROM messages WHERE platform=? AND thread_id=? ORDER BY created_at LIMIT 500", (platform, m["thread_id"]))]
        return out

    def status(self):
        counts = [dict(r) for r in self.db.execute("SELECT platform, channel, COUNT(*) AS n, MAX(created_at) AS newest, "
                                                   "SUM(deleted_seen_at IS NOT NULL) AS deleted_seen FROM messages GROUP BY platform, channel")]
        chans = [dict(r) for r in self.db.execute("SELECT * FROM channel_status ORDER BY platform, channel")]
        runs = [dict(r) for r in self.db.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 5")]
        return {"messages": counts, "channels": chans, "last_runs": runs, "threads": self.db.execute("SELECT COUNT(*) FROM threads").fetchone()[0],
                "total": self.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], "integrity": self.db.execute("PRAGMA integrity_check").fetchone()[0]}


# ----------------------------------------------------------------------------- the sync engine
def _is_auth(e):
    return isinstance(e, sc.FeedError) and any(("status %s" % c) in str(e) for c in (401, 403))


def _decide(res, cur, recover, max_pages):
    """(cursor to store, state, note). The cursor never passes messages that were not read."""
    new_cursor, state, note = res["cursor"], "ok", None
    if not res["complete"]:
        if cur is None or recover:
            state, note = "partial_history", "older history was not loaded (page cap %d); use --recover-days N" % max_pages
        elif res.get("resumable"):
            state, note = "behind", "page cap %d hit: read part of the backlog, the next sync continues from the cursor" % max_pages
        else:
            state, note, new_cursor = "behind", "page cap %d hit before catching up: cursor not advanced; sync again or recover" % max_pages, None
    if recover:
        if res["complete"] is False:
            new_cursor = None
        elif cur is not None and new_cursor is not None and new_cursor.isdigit() and cur.isdigit():
            new_cursor = max(new_cursor, cur)
    return new_cursor, state, note


def sync(store, feeds, recover_days=None, max_pages=MAX_PAGES, now=None):
    """ONE read-only incremental pass over every channel (and Discord thread / forum post) of every feed. Sends and changes nothing.
    * cursor present -> only what is new (Teams re-reads the last 24 h too, to catch edits); dedupe makes repeats harmless;
    * page cap hit before catching up -> `behind`; the cursor is NOT advanced when that could skip messages (Teams), and advances
      in contiguous blocks when it cannot (Discord forward paging);
    * first sync with more history than the cap -> `partial_history` (older messages are not loaded; use --recover-days);
    * recover_days=N -> ignore cursors, re-read the last N days (fills gaps, picks up edits, flags messages deleted at the source);
    * an auth failure (401/403) stops that platform; any other failure stops that unit only; a cursor never moves on failure."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    since = now - datetime.timedelta(days=recover_days) if recover_days else None
    run = store.start_run("recover" if recover_days else "incremental")
    stamp = now.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat()
    tot = {"new": 0, "updated": 0, "duplicates": 0, "errors": 0, "deleted_seen": 0}
    report = []

    def do_unit(feed, ch, key, reader, thread=None):
        """Read and save ONE unit (a channel or a thread). Returns (state, complete)."""
        cur = None if recover_days else store.cursor(feed.platform, key)
        res = reader(cur)
        msgs, notes = list(res["messages"]), []
        if hasattr(feed, "read_replies") and thread is None:
            hours, cap = (recover_days * 24, MAX_RECOVER_THREAD_CALLS) if recover_days else (THREAD_WINDOW_HOURS, MAX_THREAD_CALLS)
            ids = {m["message_id"] for m in msgs if not m.get("parent_id")} | set(store.recent_top_level_ids(feed.platform, ch, hours=hours, cap=cap, now=now))
            if len(ids) > cap:
                notes.append("reply check limited to the newest %d top-level messages" % cap)
            msgs += feed.read_replies(ch, sorted(ids)[-cap:], max_calls=cap)
        for m in msgs:
            m["content"] = _clean(m["content"])[:MAX_CONTENT]
        new_cursor, state, note = _decide(res, cur, bool(recover_days), max_pages)
        if thread is not None and new_cursor is None and cur is None and res["complete"]:
            new_cursor = "0"                                           # an empty thread counts as read, so it does not stay first in the queue
        window = None
        if recover_days and res["complete"]:
            window = {"since": since, "seen": {m["message_id"] for m in msgs if not m.get("parent_id")}, "thread_id": thread}
        n, u, d = store.save_channel(feed.platform, ch, msgs, new_cursor, state, "; ".join(x for x in [note] + notes if x) or None, now=stamp, key=key, window=window)
        tot["new"], tot["updated"], tot["duplicates"], tot["deleted_seen"] = tot["new"] + n, tot["updated"] + u, tot["duplicates"] + d, tot["deleted_seen"] + store.last_marked_deleted
        report.append({"platform": feed.platform, "channel": key, "state": state, "new": n, "updated": u, "duplicates": d})
        if state == "behind":
            tot["errors"] += 1
        return state, res["complete"]

    def fail(feed, key, e):
        tot["errors"] += 1
        store.set_status(feed.platform, key, "error", "%s: %s" % (type(e).__name__, str(e)[:120] if isinstance(e, sc.FeedError) else "see the log"), now=stamp)
        report.append({"platform": feed.platform, "channel": key, "state": "error", "error": type(e).__name__})
        return _is_auth(e)

    for feed in feeds:
        platform, halted = feed.platform, False
        forums = set(feed.forums()) if hasattr(feed, "forums") else set()
        for ch in feed.channels():
            if ch in forums:
                continue
            if halted:
                store.set_status(platform, ch, "error", "skipped after an access failure on this platform", now=stamp)
                report.append({"platform": platform, "channel": ch, "state": "error"})
                tot["errors"] += 1
                continue
            try:
                do_unit(feed, ch, ch, lambda cur, ch=ch, feed=feed: feed.read_channel(ch, cursor=cur, since=since, max_pages=max_pages))
            except Exception as e:
                halted = fail(feed, ch, e) or halted
        if hasattr(feed, "list_active_threads") and feed.threads_enabled() and not halted:
            try:
                _sync_threads(store, feed, since, now, max_pages, do_unit, fail, recover_days, report, tot, stamp)
            except Exception as e:
                fail(feed, "threads", e)
    status = "ok" if tot["errors"] == 0 else ("failed" if not any(r["state"] in ("ok", "partial_history") for r in report) else "partial")
    store.finish_run(run, status, tot["new"], tot["updated"], tot["duplicates"], tot["errors"])
    return {"status": status, "run_id": run, **tot, "channels": report, "messages_sent": 0, "orders_changed": 0, "actions_executed": 0}


def _sync_threads(store, feed, since, now, max_pages, do_unit, fail, recover_days, report, tot, stamp):
    """Discord threads and forum posts. A thread is `active` while the API lists it, `pending` once it no longer is (it was archived
    or deleted: read one last time to catch what it received before it closed), and `closed` after that read."""
    platform = feed.platform
    first = {ch: store.cursor(platform, ch) is None and not store.threads(platform, ("active", "pending", "closed")) for ch in feed.channels()}
    active = feed.list_active_threads()
    seen = {t["thread_id"] for t in active}
    for t in active:
        store.upsert_thread(platform, t["channel"], t["thread_id"], t["name"], "active", stamp)
    for t in store.threads(platform, ("active",)):
        if t["thread_id"] not in seen:
            store.set_thread_state(platform, t["thread_id"], "pending")
    for ch in feed.channels():                                        # archived threads: history on a first sync, a window on recovery
        need = first[ch] or recover_days or any(t["channel"] == ch for t in store.threads(platform, ("pending",)))
        if need:
            lookback = since if recover_days else (None if first[ch] else now - datetime.timedelta(days=7))
            for t in feed.list_archived_threads(ch, since=lookback):
                old = store.thread(platform, t["thread_id"])
                if old is None or (recover_days and old["state"] == "closed"):
                    store.upsert_thread(platform, ch, t["thread_id"], t["name"], "pending", stamp)
    work = sorted(store.threads(platform, ("active", "pending")), key=lambda t: store.cursor_age(platform, "%s#%s" % (t["channel"], t["thread_id"])))
    if len(work) > MAX_DISCORD_THREADS:
        store.set_status(platform, "threads", "behind", "%d threads to read, %d per run: the rest continue next run" % (len(work), MAX_DISCORD_THREADS), now=stamp)
        tot["errors"] += 1
        work = work[:MAX_DISCORD_THREADS]
    else:
        store.set_status(platform, "threads", "ok", None, now=stamp, ok=True)
    for t in work:
        key = "%s#%s" % (t["channel"], t["thread_id"])
        try:
            state, complete = do_unit(feed, t["channel"], key, lambda cur, t=t: feed.read_thread(t["channel"], t["thread_id"], cursor=cur, since=since, max_pages=max_pages),
                                      thread=t["thread_id"])
            if t["state"] == "pending" and complete:
                store.set_thread_state(platform, t["thread_id"], "closed")
        except sc.FeedError as e:
            if str(e) == "unknown thread":                              # no longer listed anywhere: deleted, private or out of reach
                store.set_thread_state(platform, t["thread_id"], "closed")
                store.set_status(platform, key, "closed", "the thread is no longer listed (deleted or private)", now=stamp)
                report.append({"platform": platform, "channel": key, "state": "closed"})
            elif fail(feed, key, e):
                break
        except Exception as e:
            if fail(feed, key, e):
                break


# ----------------------------------------------------------------------------- automatic recovery and scheduling (disabled)
def plan_recovery(store, now, interval_s):
    """How many days to re-read, or None. Decided from what the last runs recorded: a unit that errored, is behind, or has not been
    read OK for much longer than the interval means messages may have been missed while it was down."""
    worst = None
    for c in store.status()["channels"]:
        if c["state"] in ("error", "behind"):
            t = sc.parse_ts(c["last_ok_at"]) or sc.parse_ts(c["last_attempt_at"])
        else:
            t = sc.parse_ts(c["last_ok_at"])
            if t is None or (now - t).total_seconds() <= max(3 * interval_s, 7200):
                continue
        if t is not None and (worst is None or t < worst):
            worst = t
    if worst is None:
        return None
    days = int((now - worst).total_seconds() // 86400) + 1
    return min(MAX_RECOVER_DAYS, max(1, days))


def inbox_approval_for(cfg):
    """A separate approval for STORING message content, bound to the same platforms/channels as the read approval."""
    return INBOX_APPROVAL_PREFIX + hashlib.sha256(("inbox|" + sc.approval_for(cfg)).encode()).hexdigest()[:12]


def schedule_approval_for(cfg, interval_s):
    return SCHEDULE_APPROVAL_PREFIX + hashlib.sha256(("schedule|%d|%s" % (interval_s, inbox_approval_for(cfg))).encode()).hexdigest()[:12]


def _gates(env):
    cfg = sc.load_config(env)
    need = inbox_approval_for(cfg)
    if (env.get("STEP11_INBOX_APPROVAL") or "") != need:
        raise sc.NotApproved("storing messages is not approved for this exact configuration (the approval must be %s)" % need)
    if (env.get("STEP11_INBOX_DISK_ENCRYPTED") or "").strip().lower() != "yes":
        raise sc.NotApproved("a person must confirm the database folder is on an encrypted disk with restricted access "
                             "(STEP11_INBOX_DISK_ENCRYPTED=yes): the application does not encrypt")
    return cfg


def sync_live(env, db_path, transport=None, recover_days=None, max_pages=MAX_PAGES):
    _gates(env)
    feeds = sc.build_feeds(env, transport)                     # also needs STEP11_FEEDS_APPROVAL
    store = InboxStore(db_path)
    try:
        return sync(store, feeds, recover_days=recover_days, max_pages=max_pages)
    finally:
        store.close()


def run_scheduler(env, db_path, interval_s, max_runs, transport=None, sleep=None, now_fn=None, max_pages=MAX_PAGES):
    """A FOREGROUND loop a person starts: one sync every `interval_s`, automatic recovery after outages, exponential back-off, a
    single-instance lock, a stop file (`<db>.stop`), a hard cap of runs and a halt after repeated failures or any access failure.
    It installs no service and starts nothing by itself. Needs every sync gate plus STEP11_SCHEDULE_APPROVAL."""
    import time
    sleep = sleep or time.sleep
    now_fn = now_fn or (lambda: datetime.datetime.now(datetime.timezone.utc))
    if not isinstance(interval_s, int) or isinstance(interval_s, bool) or not MIN_INTERVAL <= interval_s <= MAX_INTERVAL:
        raise InboxError("the interval must be between %d and %d seconds" % (MIN_INTERVAL, MAX_INTERVAL))
    if not isinstance(max_runs, int) or isinstance(max_runs, bool) or not 1 <= max_runs <= MAX_SCHEDULED_RUNS:
        raise InboxError("max runs must be between 1 and %d" % MAX_SCHEDULED_RUNS)
    cfg = _gates(env)
    need = schedule_approval_for(cfg, interval_s)
    if (env.get("STEP11_SCHEDULE_APPROVAL") or "") != need:
        raise sc.NotApproved("scheduling is not approved for this configuration and interval (the approval must be %s)" % need)
    feeds = sc.build_feeds(env, transport)
    db = check_local_path(db_path)
    lock, stop = db + ".lock", db + ".stop"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise InboxError("another scheduler is running or died without cleaning up: a person must check and delete %s" % os.path.basename(lock))
    os.close(fd)
    out = {"runs": 0, "halted": None, "results": []}
    failures = 0
    try:
        store = InboxStore(db)
        try:
            while out["runs"] < max_runs:
                if os.path.exists(stop):
                    out["halted"] = "stop file found"
                    break
                now = now_fn()
                days = plan_recovery(store, now, interval_s)
                res = sync(store, feeds, recover_days=days, max_pages=max_pages, now=now)
                out["runs"] += 1
                out["results"].append({"status": res["status"], "new": res["new"], "errors": res["errors"], "recover_days": days})
                if any(("401" in (c["note"] or "") or "403" in (c["note"] or "")) for c in store.status()["channels"] if c["state"] == "error"):
                    out["halted"] = "access failure (401/403): a person must check the credentials and permissions"
                    break
                failures = failures + 1 if res["status"] == "failed" else 0
                if failures >= MAX_FAILURES:
                    out["halted"] = "%d failed runs in a row: a person must look" % failures
                    break
                if out["runs"] < max_runs:
                    wait = min(3600, interval_s * 2 ** failures) if failures else interval_s
                    waited = 0
                    while waited < wait and not os.path.exists(stop):
                        step = min(30, wait - waited)
                        sleep(step)
                        waited += step
        finally:
            store.close()
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass
    return out


# ----------------------------------------------------------------------------- viewer (read-only)
def _where_label(m):
    return m["channel"] + ("/" + (m.get("thread_name") or "thread") if m.get("thread_id") else "")


def _line(m):
    who = _clean(m.get("sender_name") or m.get("sender_id") or "?")
    text = _clean(m["content"]).replace("\n", " ")
    flag = "[deleted at source] " if m.get("deleted_seen_at") else ""
    return "%s | %-7s | %s | %s | %s%s%s" % (m["created_at"][:19], m["platform"], _where_label(m), _clean(who), flag,
                                              "(reply) " if m.get("parent_id") else "", text[:160])


def export_html(messages):
    """A static page (no script, no external load, strict CSP). Every value is escaped."""
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % tuple(
        html.escape(_clean(str(v))) for v in (m["created_at"], m["platform"], _where_label(m), m.get("sender_name") or m.get("sender_id") or "",
                                              ("[deleted at source] " if m.get("deleted_seen_at") else "") + ("(reply) " if m.get("parent_id") else "") + m["content"]))
        for m in messages)
    return ("<!doctype html><html><head><meta charset='utf-8'><meta name='robots' content='noindex'>"
            "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            "<title>Message inbox (read-only)</title><style>body{font:14px sans-serif}td,th{border:1px solid #ccc;padding:4px;vertical-align:top}"
            "td:last-child{white-space:pre-wrap}</style></head><body><h1>Message inbox (read-only, contains customer data)</h1>"
            "<table><tr><th>Time</th><th>Platform</th><th>Channel</th><th>Sender</th><th>Message</th></tr>%s</table></body></html>" % rows)


USAGE = ("usage: step11_inbox.py {status | list [--platform P] [--channel C] [--q TEXT] [--sender S] [--since ISO] [--limit N] | show PLATFORM ID | "
         "export-html FILE | approval | schedule-approval SECONDS | check-security | serve [--port N] | purge --days N --yes | "
         "sync --live [--recover-days N] [--max-pages N] | schedule --live --interval SECONDS --max-runs N}   (database: STEP11_INBOX_DB)")


def main(argv, env, out=sys.stdout, transport=None, sleep=None):
    args = argv[1:]
    cmd = args[0] if args else ""
    opts = dict(zip(args[1:], args[2:]))
    try:
        if cmd == "approval":
            print(inbox_approval_for(sc.load_config(env)), file=out)
            return 0
        if cmd == "schedule-approval":
            print(schedule_approval_for(sc.load_config(env), int(args[1])), file=out)
            return 0
        if cmd not in ("status", "list", "show", "export-html", "purge", "sync", "schedule", "check-security", "serve"):
            print(USAGE, file=out)
            return 2
        db = env.get("STEP11_INBOX_DB") or ""
        if cmd == "sync":
            if "--live" not in args:
                print(USAGE, file=out)
                return 2
            rec = int(opts["--recover-days"]) if "--recover-days" in opts else None
            print(json.dumps(sync_live(env, db, transport, rec, int(opts.get("--max-pages", MAX_PAGES))), indent=2), file=out)
            return 0
        if cmd == "schedule":
            if "--live" not in args or "--interval" not in opts or "--max-runs" not in opts:
                print(USAGE, file=out)
                return 2
            print(json.dumps(run_scheduler(env, db, int(opts["--interval"]), int(opts["--max-runs"]), transport, sleep), indent=2), file=out)
            return 0
        if cmd == "check-security":
            import step11_storage_check as chk
            rep = chk.check(db, env=env)
            print(json.dumps(rep, indent=2), file=out)
            return 0 if rep["ok"] else 1
        if cmd == "serve":
            import step11_inbox_web as web
            web.serve(db, int(opts.get("--port", 0)), out=out)
            return 0
        store = InboxStore(db, readonly=cmd in ("status", "list", "show", "export-html"))
        try:
            if cmd == "status":
                print(json.dumps(store.status(), indent=2), file=out)
            elif cmd == "list":
                for m in store.list(opts.get("--platform"), opts.get("--channel"), int(opts.get("--limit", 50)), q=opts.get("--q"),
                                    sender=opts.get("--sender"), since=opts.get("--since")):
                    print(_line(m), file=out)
            elif cmd == "show":
                c = store.context(args[1], args[2]) if len(args) == 3 else None
                if not c:
                    raise InboxError("no such message")
                for m in [c["message"]] + ([c["parent"]] if c["parent"] else []) + c["replies"] + c["thread"]:
                    m["content"] = _clean(m["content"])
                for h in c["message"]["history"]:
                    h["content"] = _clean(h["content"])
                print(json.dumps(c, indent=2, ensure_ascii=False), file=out)
            elif cmd == "export-html":
                target = check_local_path(args[1] if len(args) == 2 else "", "export file")
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write(export_html(store.list(limit=500)))
                print("wrote %s" % target, file=out)
            elif cmd == "purge":
                if "--yes" not in args or "--days" not in opts:
                    raise InboxError("purge needs --days N and --yes")
                print("removed %d messages" % store.purge(int(opts["--days"])), file=out)
        finally:
            store.close()
        return 0
    except (InboxError, sc.ConfigError, sc.NotApproved, sc.FeedError, ValueError, IndexError) as e:
        print("STOP: %s" % e, file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv, os.environ))
