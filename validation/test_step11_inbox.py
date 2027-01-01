"""Step 11 inbox tests: a FAKE Teams + Discord server (paging, cursors, edits, failures) and temp databases outside the repo.
All ids, names, tokens and texts are fabricated. Nothing contacts Microsoft or Discord; no OM is touched."""
import datetime
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows"))
import step11_connectors as sc  # noqa: E402
import step11_inbox as ib  # noqa: E402
import step11_intake as si  # noqa: E402

UTC = datetime.timezone.utc
NOW = datetime.datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
TENANT, CLIENT, TEAM = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"
TCH = {"msg": "19:aaaa1111@thread.tacv2", "post": "19:bbbb2222@thread.tacv2", "packlist": "19:cccc3333@thread.tacv2", "germany": "19:dddd4444@thread.tacv2"}
DCH = {"msg": "100000000000000001", "post": "100000000000000002", "packlist": "100000000000000003", "germany": "100000000000000004"}


def env(**extra):
    e = {"STEP11_TEAMS_TENANT_ID": TENANT, "STEP11_TEAMS_CLIENT_ID": CLIENT, "STEP11_TEAMS_CLIENT_SECRET": "FAKE-SECRET",
         "STEP11_TEAMS_TEAM_ID": TEAM, "STEP11_TEAMS_CHANNELS": ",".join("%s=%s" % kv for kv in TCH.items()),
         "STEP11_DISCORD_BOT_TOKEN": "FAKE.BOT.TOKEN", "STEP11_DISCORD_CHANNELS": ",".join("%s=%s" % kv for kv in DCH.items())}
    e.update(extra)
    return e


def fully_approved(**extra):
    e = env(**extra)
    cfg = sc.load_config(e)
    e["STEP11_FEEDS_APPROVAL"], e["STEP11_INBOX_APPROVAL"] = sc.approval_for(cfg), ib.inbox_approval_for(cfg)
    e.setdefault("STEP11_INBOX_DISK_ENCRYPTED", "yes")
    return e


def t_at(days_ago=0, minutes=0):
    return NOW - datetime.timedelta(days=days_ago) + datetime.timedelta(minutes=minutes)


def tm(when, text, who="Test Person A", uid="u-1", mtype="message", deleted=None, app=False, edited=None):
    ms = int(when.timestamp() * 1000)
    frm = {"application": {"id": "app-1", "displayName": who}} if app else {"user": {"id": uid, "displayName": who}}
    iso = when.isoformat()
    return {"id": str(ms), "messageType": mtype, "deletedDateTime": deleted, "createdDateTime": iso,
            "lastModifiedDateTime": edited or iso, "from": frm, "body": {"contentType": "html", "content": text}, "attachments": []}


def dm(when, text, who="Test Person B", uid="5", typ=0):
    return {"id": str(sc.snowflake_for(when)), "type": typ, "content": text, "timestamp": when.isoformat(), "edited_timestamp": None,
            "author": {"id": uid, "username": who.lower().replace(" ", ""), "global_name": who}, "attachments": []}


class Server:
    """The fake Teams + Discord services behind one transport. Every request passes the real read-only gate."""

    def __init__(self):
        self.teams = {c: [] for c in TCH.values()}
        self.replies = {}
        self.discord = {c: [] for c in DCH.values()}
        self.log, self.fail = [], {}
        self.active_threads, self.archived_threads = [], []      # Discord thread objects as the API returns them

    def add_thread(self, parent_id, tid, name, archived=False, archive_ts=None):
        obj = {"id": tid, "parent_id": parent_id, "name": name, "thread_metadata": {"archived": archived, "archive_timestamp": archive_ts}}
        (self.archived_threads if archived else self.active_threads).append(obj)
        self.discord.setdefault(tid, [])
        return obj

    def request(self, method, url, headers=None, data=None):
        sc.check_request(method, url)
        self.log.append((method, url))
        for part, status in self.fail.items():
            if part in url:
                return status, None
        if method == "POST":
            return 200, {"access_token": "FAKE-ACCESS"}
        return self._teams(url) if "graph.microsoft.com" in url else self._discord(url)

    @staticmethod
    def _params(url):
        base, _, q = url.partition("?")
        return base, dict(p.split("=", 1) for p in q.split("&") if "=" in p)

    def _teams(self, url):
        base, p = self._params(url)
        m = re.search(r"/channels/([^/]+)/messages(?:/(\d+)/replies)?$", base)
        cid, pid = urllib.parse.unquote(m.group(1)), m.group(2)
        items = self.replies.get((cid, pid), []) if pid else sorted(self.teams[cid], key=lambda x: x["createdDateTime"], reverse=True)
        top, skip = int(p["$top"]), int(p.get("$skiptoken", 0))
        out = {"value": items[skip:skip + top]}
        if skip + top < len(items):
            out["@odata.nextLink"] = "%s?$top=%d&$skiptoken=%d" % (base, top, skip + top)
        return 200, out

    def _discord(self, url):
        base, p = self._params(url)
        if "/threads/active" in base:
            return 200, {"threads": list(self.active_threads), "members": []}
        if "/threads/archived/public" in base:
            cid = base.split("/channels/")[1].split("/")[0]
            ths = sorted((t for t in self.archived_threads if t["parent_id"] == cid), key=lambda t: t["thread_metadata"]["archive_timestamp"], reverse=True)
            if "before" in p:
                ths = [t for t in ths if t["thread_metadata"]["archive_timestamp"] < urllib.parse.unquote(p["before"])]
            page = ths[:int(p.get("limit", 100))]
            return 200, {"threads": page, "has_more": len(ths) > len(page)}
        cid = base.split("/channels/")[1].split("/")[0]
        items = sorted(self.discord[cid], key=lambda m: int(m["id"]))
        limit = int(p["limit"])
        if "after" in p:
            sel = [m for m in items if int(m["id"]) > int(p["after"])][:limit]
        elif "before" in p:
            sel = [m for m in items if int(m["id"]) < int(p["before"])][-limit:]
        else:
            sel = items[-limit:]
        return 200, sorted(sel, key=lambda m: int(m["id"]), reverse=True)

    def gets(self):
        return [u for m, u in self.log if m == "GET"]


class Base(unittest.TestCase):
    def setUp(self):
        self._pages = (sc.TEAMS_PAGE, sc.DISCORD_PAGE)
        sc.TEAMS_PAGE, sc.DISCORD_PAGE = 3, 3
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = os.path.join(self.tmp.name, "inbox.db")
        self.server = Server()
        self.store = ib.InboxStore(self.db_path)
        self.addCleanup(lambda: self.store.close())        # whichever store the test ended with

    def tearDown(self):
        sc.TEAMS_PAGE, sc.DISCORD_PAGE = self._pages

    ENV_EXTRA = {}

    def feeds(self, teams=True, discord=True):
        cfg = sc.load_config(env(**self.ENV_EXTRA))
        out = []
        if teams:
            out.append(sc.TeamsFeed(cfg["teams"], self.server))
        if discord:
            out.append(sc.DiscordFeed(cfg["discord"], self.server))
        return out

    def sync(self, **kw):
        return ib.sync(self.store, self.feeds(), now=NOW, **kw)

    def count(self, platform=None):
        return len(self.store.list(platform=platform, limit=500))


class Receiving(Base):
    def test_first_sync_stores_content_sender_channel_platform_and_times(self):
        self.server.teams[TCH["msg"]].append(tm(t_at(minutes=-30), "<p>Hello <b>team</b></p>", who="Test Person A", uid="u-9"))
        self.server.discord[DCH["post"]].append(dm(t_at(minutes=-20), "a post from discord", who="Test Person B", uid="77"))
        r = self.sync()
        self.assertEqual((r["status"], r["new"], r["errors"]), ("ok", 2, 0))
        t = self.store.list(platform="Teams")[0]
        self.assertEqual((t["content"], t["sender_name"], t["sender_id"], t["channel"], t["platform"]), ("Hello team", "Test Person A", "u-9", "msg", "Teams"))
        self.assertTrue(t["created_at"].startswith("2027-01-01T11:30"))
        d = self.store.list(platform="Discord")[0]
        self.assertEqual((d["content"], d["sender_name"], d["sender_id"], d["channel"]), ("a post from discord", "Test Person B", "77", "post"))

    def test_both_platforms_appear_in_one_inbox_newest_first(self):
        self.server.teams[TCH["msg"]].append(tm(t_at(minutes=-50), "first"))
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-10), "second"))
        self.sync()
        self.assertEqual([m["content"] for m in self.store.list()], ["second", "first"])

    def test_teams_replies_are_stored_with_their_parent(self):
        top = tm(t_at(minutes=-60), "question")
        self.server.teams[TCH["msg"]].append(top)
        self.server.replies[(TCH["msg"], top["id"])] = [tm(t_at(minutes=-50), "answer", who="Test Person C", uid="u-3")]
        self.sync()
        rep = [m for m in self.store.list(platform="Teams") if m["parent_id"]]
        self.assertEqual([(m["content"], m["parent_id"]) for m in rep], [("answer", top["id"])])

    def test_bots_system_events_and_deleted_messages(self):
        self.server.teams[TCH["msg"]] += [tm(t_at(minutes=-5), "from an app", who="Test Bot", app=True),
                                          tm(t_at(minutes=-4), "system", mtype="systemEventMessage"),
                                          tm(t_at(minutes=-3), "gone", deleted="2027-01-01T11:59:00Z")]
        self.server.discord[DCH["msg"]] += [dm(t_at(minutes=-2), "join", typ=7), dm(t_at(minutes=-1), "a reply", typ=19)]
        self.sync()
        self.assertEqual(sorted(m["content"] for m in self.store.list()), ["a reply", "from an app"])
        self.assertEqual(self.store.list(platform="Teams")[0]["sender_name"], "Test Bot")


class Incremental(Base):
    def test_a_second_sync_adds_nothing_and_a_third_adds_only_the_new(self):
        self.server.discord[DCH["msg"]] += [dm(t_at(minutes=-30 + i), "d%d" % i) for i in range(2)]
        self.server.teams[TCH["msg"]] += [tm(t_at(minutes=-20 + i), "t%d" % i) for i in range(2)]
        self.assertEqual(self.sync()["new"], 4)
        again = self.sync()
        self.assertEqual((again["new"], again["updated"], again["status"]), (0, 0, "ok"))
        self.assertGreater(again["duplicates"], 0)
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "d-new"))
        self.server.teams[TCH["msg"]].append(tm(t_at(minutes=-4), "t-new"))
        third = self.sync()
        self.assertEqual(third["new"], 2)
        self.assertEqual(self.count(), 6)

    def test_discord_asks_only_for_messages_after_the_cursor(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-30), "one"))
        self.sync()
        self.server.log.clear()
        self.sync()
        d = [u for u in self.server.gets() if "discord.com" in u and DCH["msg"] in u]
        self.assertTrue(d and all("after=" in u for u in d))

    def test_cursors_are_stored_per_platform_and_channel(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-30), "one"))
        self.server.teams[TCH["post"]].append(tm(t_at(minutes=-30), "two"))
        self.sync()
        self.assertTrue(self.store.cursor("Discord", "msg").isdigit())
        self.assertIsNotNone(sc.parse_ts(self.store.cursor("Teams", "post")))
        self.assertIsNone(self.store.cursor("Discord", "germany"))


class Duplicates(Base):
    def test_the_same_message_is_stored_once_even_if_the_server_repeats_it(self):
        m = dm(t_at(minutes=-30), "same")
        self.server.discord[DCH["msg"]] += [m, dict(m)]
        self.sync()
        self.sync()
        self.assertEqual(self.count("Discord"), 1)

    def test_the_same_id_on_two_platforms_is_two_messages(self):
        a = tm(t_at(minutes=-30), "teams text")
        b = dict(dm(t_at(minutes=-30), "discord text"), id=a["id"])
        self.server.teams[TCH["msg"]].append(a)
        self.server.discord[DCH["msg"]].append(b)
        self.sync()
        self.assertEqual((self.count("Teams"), self.count("Discord")), (1, 1))

    def test_the_database_itself_refuses_a_second_row(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-30), "x"))
        self.sync()
        row = self.store.list()[0]
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.db.execute("INSERT INTO messages (platform,message_id,channel,content,content_hash,created_at,received_at) VALUES (?,?,?,?,?,?,?)",
                                  (row["platform"], row["message_id"], "msg", "y", "h", "t", "t"))


class Edits(Base):
    def test_an_edit_updates_the_text_and_keeps_the_old_one(self):
        m = tm(t_at(minutes=-30), "first text")
        self.server.teams[TCH["msg"]].append(m)
        self.sync()
        self.server.teams[TCH["msg"]][0] = dict(m, body={"contentType": "html", "content": "second text"}, lastModifiedDateTime="2027-01-01T11:45:00+00:00")
        r = self.sync()
        self.assertEqual((r["updated"], r["new"]), (1, 0))
        got = self.store.get("Teams", m["id"])
        self.assertEqual((got["content"], got["revisions"], [h["content"] for h in got["history"]]), ("second text", 1, ["first text"]))
        self.assertIsNotNone(got["edited_at"])


class Catching_up(Base):
    def test_teams_cap_hit_keeps_the_cursor_and_loses_nothing(self):
        old = [tm(t_at(days_ago=5, minutes=i), "old%d" % i) for i in range(4)]
        self.server.teams[TCH["msg"]] += old
        self.sync()                                                    # first sync: everything fits
        before = self.store.cursor("Teams", "msg")
        new = [tm(t_at(minutes=-60 + i), "new%d" % i) for i in range(7)]
        self.server.teams[TCH["msg"]] += new
        r = self.sync(max_pages=2)                                     # 2 pages x 3 = 6 of the 7 new ones
        ch = [c for c in r["channels"] if c["platform"] == "Teams" and c["channel"] == "msg"][0]
        self.assertEqual(ch["state"], "behind")
        self.assertEqual(self.store.cursor("Teams", "msg"), before)    # NOT advanced
        self.assertEqual(r["status"], "partial")
        r2 = self.sync(max_pages=5)
        self.assertEqual([c for c in r2["channels"] if c["platform"] == "Teams" and c["channel"] == "msg"][0]["state"], "ok")
        self.assertEqual(sorted(m["content"] for m in self.store.list(platform="Teams", channel="msg", limit=500) if m["content"].startswith("new")),
                         sorted(m["body"]["content"] for m in new))

    def test_discord_backlog_is_read_in_contiguous_blocks_with_no_gap_and_no_repeat(self):
        first = dm(t_at(minutes=-300), "seed")
        self.server.discord[DCH["msg"]].append(first)
        self.sync()
        backlog = [dm(t_at(minutes=-200 + i), "b%02d" % i) for i in range(10)]
        self.server.discord[DCH["msg"]] += backlog
        seen_new = []
        for _ in range(6):
            r = self.sync(max_pages=1)                                 # 3 messages per run
            seen_new.append(r["new"])
            if r["status"] == "ok" and r["new"] == 0:
                break
        self.assertEqual(sum(seen_new), 10)
        self.assertEqual(sorted(m["content"] for m in self.store.list(platform="Discord", limit=500) if m["content"].startswith("b")),
                         ["b%02d" % i for i in range(10)])

    def test_first_sync_with_more_history_than_the_cap_says_partial_history(self):
        self.server.discord[DCH["msg"]] += [dm(t_at(minutes=-300 + i), "h%02d" % i) for i in range(10)]
        r = self.sync(max_pages=2)
        ch = [c for c in r["channels"] if c["platform"] == "Discord" and c["channel"] == "msg"][0]
        self.assertEqual(ch["state"], "partial_history")
        self.assertEqual(self.count("Discord"), 6)
        self.assertIn("older history", [c for c in self.store.status()["channels"] if c["channel"] == "msg" and c["platform"] == "Discord"][0]["note"])


class Failures(Base):
    def test_one_channel_failing_does_not_stop_the_others_and_is_recovered_next_time(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-30), "ok-one"))
        self.server.discord[DCH["post"]].append(dm(t_at(minutes=-29), "lost-for-now"))
        self.server.fail[DCH["post"]] = 500
        r = self.sync()
        self.assertEqual((r["status"], r["errors"]), ("partial", 1))
        self.assertEqual(self.count("Discord"), 1)
        st = {(c["platform"], c["channel"]): c for c in self.store.status()["channels"]}
        self.assertEqual(st[("Discord", "post")]["state"], "error")
        self.assertIsNone(self.store.cursor("Discord", "post"))
        self.server.fail.clear()
        self.assertEqual(self.sync()["new"], 1)
        self.assertEqual(self.count("Discord"), 2)

    def test_an_access_failure_stops_that_platform_only(self):
        self.server.teams[TCH["msg"]].append(tm(t_at(minutes=-30), "teams"))
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-30), "discord"))
        self.server.fail["login.microsoftonline"] = 401
        r = self.sync()
        self.assertEqual(self.count("Teams"), 0)
        self.assertEqual(self.count("Discord"), 1)
        self.assertEqual(r["status"], "partial")
        teams_states = {c["channel"]: c["state"] for c in r["channels"] if c["platform"] == "Teams"}
        self.assertEqual(set(teams_states.values()), {"error"})
        self.assertEqual(len(self.server.gets()), 4)                   # Discord only: the halted platform made no further calls

    def test_everything_failing_is_reported_as_failed_and_leaks_nothing(self):
        self.server.fail["graph.microsoft.com"] = 429
        self.server.fail["discord.com"] = 403
        r = self.sync()
        self.assertEqual(r["status"], "failed")
        blob = json.dumps(r) + json.dumps(self.store.status())
        for leak in ("FAKE", "Bearer", "Bot "):
            self.assertNotIn(leak, blob)

    def test_a_crash_while_saving_rolls_back_the_messages_and_the_cursor(self):
        good = {"message_id": "1", "parent_id": None, "channel": "msg", "sender_id": "1", "sender_name": "x", "content": "ok", "created_at": "2027-01-01T10:00:00+00:00"}
        bad = {"message_id": "2"}                                       # missing keys: blows up mid-transaction
        with self.assertRaises(KeyError):
            self.store.save_channel("Discord", "msg", [good, bad], "999", "ok", None)
        self.assertEqual((self.count(), self.store.cursor("Discord", "msg")), (0, None))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM channel_status").fetchone()[0], 0)

    def test_sync_runs_are_recorded(self):
        self.sync()
        run = self.store.status()["last_runs"][0]
        self.assertEqual((run["status"], run["mode"]), ("ok", "incremental"))
        self.assertIsNotNone(run["finished_at"])


class Recovery(Base):
    def test_recover_refills_a_message_that_is_missing_and_never_moves_the_cursor_back(self):
        msgs = [dm(t_at(minutes=-100 + i), "m%d" % i) for i in range(5)]
        self.server.discord[DCH["msg"]] += msgs
        self.sync()
        cursor = self.store.cursor("Discord", "msg")
        lost = msgs[2]
        self.store.db.execute("DELETE FROM messages WHERE platform='Discord' AND message_id=?", (lost["id"],))
        self.assertEqual(self.count("Discord"), 4)
        self.assertEqual(self.sync()["new"], 0)                        # an incremental sync does not notice
        r = self.sync(recover_days=1, max_pages=5)
        self.assertEqual(r["new"], 1)
        self.assertEqual(self.count("Discord"), 5)
        self.assertEqual(self.store.cursor("Discord", "msg"), cursor)
        self.assertEqual(self.store.status()["last_runs"][0]["mode"], "recover")

    def test_recover_loads_history_older_than_a_partial_first_sync(self):
        self.server.teams[TCH["msg"]] += [tm(t_at(days_ago=2, minutes=i), "h%d" % i) for i in range(8)]
        self.sync(max_pages=1)                                         # 3 of 8 (partial history)
        self.assertEqual(self.count("Teams"), 3)
        self.sync(recover_days=5, max_pages=5)
        self.assertEqual(self.count("Teams"), 8)


class Security(Base):
    def test_the_database_must_be_local_outside_the_repo_and_in_an_existing_folder(self):
        repo_file = os.path.join(ib.REPO_ROOT, "state", "inbox.db")
        for bad in (repo_file, os.path.join(ib.REPO_ROOT, "inbox.db"), "https://example.test/inbox.db", "", None,
                    os.path.join(self.tmp.name, "no-such-folder", "inbox.db")):
            with self.subTest(bad=bad), self.assertRaises(ib.InboxError):
                ib.InboxStore(bad)
        self.assertFalse(os.path.exists(repo_file))

    def test_control_characters_are_removed_before_storage_and_in_the_viewer(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "red\x1b[31m text \x07 bell\x00"))
        self.sync()
        self.assertEqual(self.store.list()[0]["content"], "red[31m text  bell")
        out = io.StringIO()
        ib.main(["x", "list"], {"STEP11_INBOX_DB": self.db_path}, out)
        self.assertNotIn("\x1b", out.getvalue())

    def test_oversized_text_is_cut(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "x" * (ib.MAX_CONTENT + 50)))
        self.sync()
        self.assertEqual(len(self.store.list()[0]["content"]), ib.MAX_CONTENT)

    def test_html_export_escapes_everything_and_has_no_script(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "<script>alert(1)</script><img src=x onerror=1>", who="<b>Name</b>"))
        self.sync()
        page = ib.export_html(self.store.list())
        self.assertNotIn("<script", page.lower().replace("default-src 'none'", ""))
        self.assertNotIn("<img", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("&lt;b&gt;Name", page)
        self.assertIn("Content-Security-Policy", page)

    def test_export_refuses_the_repo_and_writes_outside(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "hello"))
        self.sync()
        e = {"STEP11_INBOX_DB": self.db_path}
        self.assertEqual(ib.main(["x", "export-html", os.path.join(ib.REPO_ROOT, "out.html")], e, io.StringIO()), 1)
        self.assertFalse(os.path.exists(os.path.join(ib.REPO_ROOT, "out.html")))
        target = os.path.join(self.tmp.name, "out.html")
        self.assertEqual(ib.main(["x", "export-html", target], e, io.StringIO()), 0)
        self.assertTrue(os.path.exists(target))

    def test_retention_purge_removes_old_messages_only(self):
        self.server.discord[DCH["msg"]] += [dm(t_at(days_ago=40), "old"), dm(t_at(minutes=-5), "recent")]
        self.sync(max_pages=5)
        self.assertEqual(self.store.purge(30, now=NOW), 1)
        self.assertEqual([m["content"] for m in self.store.list()], ["recent"])
        for bad in (0, -1, "3", True, None):
            with self.assertRaises(ib.InboxError):
                self.store.purge(bad)

    def test_the_viewer_cannot_change_anything_it_only_reads(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "keep me"))
        self.sync()
        before = self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        e = {"STEP11_INBOX_DB": self.db_path}
        for argv in (["x", "status"], ["x", "list"], ["x", "list", "--platform", "Discord"]):
            self.assertEqual(ib.main(argv, e, io.StringIO()), 0)
        m = self.store.list()[0]
        self.assertEqual(ib.main(["x", "show", "Discord", m["message_id"]], e, io.StringIO()), 0)
        self.assertEqual(ib.main(["x", "show", "Discord", "nope"], e, io.StringIO()), 1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], before)


class ReadOnlyAndGates(Base):
    def test_only_get_requests_and_the_token_post_ever_leave(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "x"))
        self.server.teams[TCH["msg"]].append(tm(t_at(minutes=-5), "y"))
        self.sync()
        self.sync(recover_days=2)
        self.assertEqual({m for m, _ in self.server.log}, {"GET", "POST"})
        self.assertEqual([u for m, u in self.server.log if m == "POST"].count("https://login.microsoftonline.com/%s/oauth2/v2.0/token" % TENANT),
                         len([1 for m, _ in self.server.log if m == "POST"]))

    def test_the_request_gate_allows_the_replies_read_but_no_reply_write(self):
        g = "https://graph.microsoft.com/v1.0/teams/%s/channels/19%%3Aaaaa%%40thread.tacv2/messages/1735725600000/replies" % TEAM
        sc.check_request("GET", g + "?$top=50")
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.assertRaises(sc.FeedError):
                sc.check_request(method, g)
        with self.assertRaises(sc.FeedError):
            sc.check_request("GET", g.replace("1735725600000", "5"))

    def test_a_paging_link_to_another_place_is_refused(self):
        class Evil(Server):
            def _teams(self, url):
                status, data = super()._teams(url)
                data["@odata.nextLink"] = "https://graph.microsoft.com/v1.0/me/messages"
                return status, data
        self.server = Evil()
        self.server.teams[TCH["msg"]] += [tm(t_at(minutes=-i), "t%d" % i) for i in range(5)]
        r = self.sync()
        self.assertEqual([c["state"] for c in r["channels"] if c["platform"] == "Teams" and c["channel"] == "msg"], ["error"])

    def test_live_sync_needs_both_approvals_and_touches_nothing_without_them(self):
        for extra in ({}, {"STEP11_FEEDS_APPROVAL": sc.approval_for(sc.load_config(env()))},
                      {"STEP11_INBOX_APPROVAL": ib.inbox_approval_for(sc.load_config(env()))}):
            with self.subTest(extra=sorted(extra)):
                s = Server()
                with self.assertRaises(sc.NotApproved):
                    ib.sync_live(env(**extra), self.db_path, s)
                self.assertEqual(s.log, [])

    def test_the_inbox_approval_is_its_own_string_bound_to_the_channels(self):
        cfg = sc.load_config(env())
        a = ib.inbox_approval_for(cfg)
        self.assertNotEqual(a, sc.approval_for(cfg))
        self.assertTrue(a.startswith(ib.INBOX_APPROVAL_PREFIX))
        self.assertNotEqual(a, ib.inbox_approval_for(sc.load_config(env(STEP11_DISCORD_CHANNELS="msg=100000000000000009"))))
        self.assertNotIn("FAKE", a)

    def test_live_sync_with_both_approvals_works_on_a_fake_transport(self):
        self.server.discord[DCH["germany"]].append(dm(t_at(minutes=-5), "no german stock"))
        r = ib.sync_live(fully_approved(), self.db_path, self.server)
        self.assertEqual((r["status"], r["new"]), ("ok", 1))
        self.assertEqual((r["messages_sent"], r["orders_changed"], r["actions_executed"]), (0, 0, 0))

    def test_cli_sync_needs_the_live_flag_and_a_database(self):
        out = io.StringIO()
        self.assertEqual(ib.main(["x", "sync"], fully_approved(STEP11_INBOX_DB=self.db_path), out, self.server), 2)
        self.assertEqual(ib.main(["x", "sync", "--live"], fully_approved(), out, self.server), 1)          # no STEP11_INBOX_DB
        self.assertEqual(self.server.log, [])
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "hi"))
        out = io.StringIO()
        self.assertEqual(ib.main(["x", "sync", "--live", "--max-pages", "2"], fully_approved(STEP11_INBOX_DB=self.db_path), out, self.server), 0)
        self.assertEqual(json.loads(out.getvalue())["new"], 1)
        out2 = io.StringIO()
        self.assertEqual(ib.main(["x", "purge", "--days", "1"], {"STEP11_INBOX_DB": self.db_path}, out2), 1)   # needs --yes

    def test_feeds_still_pass_the_read_only_interface_check(self):
        for f in self.feeds():
            self.assertIs(si.check_feed(f), f)

    def test_the_inbox_classifies_nothing_replies_to_nothing_and_has_no_network_code(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows", "step11_inbox.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        body = src.split('"""', 2)[2]
        for word in ("step11_intake", "step11_plan", "classify", "ReviewQueue", "import socket", "import urllib", "import requests", "import http",
                     "om_driver", "om_reader", "om_transport", "subprocess", "while True", "threading", "os.system", "Popen"):
            self.assertNotIn(word, body, word)
        for name in dir(ib):
            self.assertFalse(any(w in name.lower() for w in ("send", "reply", "react", "classif")), name)

    def test_the_review_queue_and_intake_are_untouched_by_the_inbox(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "cancel order 111-0000001-0000001"))
        q = si.ReviewQueue()
        self.sync()
        self.assertEqual(q.entries, {})

    def test_the_live_constants_stay_off(self):
        self.assertFalse(si.LIVE_FEEDS_BUILT)
        self.assertFalse(sc.LIVE_READS_APPROVED_BY_DEFAULT)
        with self.assertRaises(sc.ConfigError):
            sc.build_feeds({})


if __name__ == "__main__":
    unittest.main()
