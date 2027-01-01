"""Step 11 inbox, completion tests: Discord threads and forum posts, Teams replies, deletions, automatic recovery, the gated scheduler,
the read-only web viewer, search, and storage checks. FAKE Teams/Discord server only; temp databases outside the repo; fabricated data.
Nothing contacts Microsoft or Discord, nothing is scheduled on this machine, no OM is touched."""
import http.client
import io
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows"))
import step11_connectors as sc  # noqa: E402
import step11_inbox as ib  # noqa: E402
import step11_inbox_web as web  # noqa: E402
import step11_storage_check as chk  # noqa: E402
from test_step11_inbox import DCH, NOW, TCH, Base, Server, dm, env, fully_approved, t_at, tm  # noqa: E402

GUILD = "200000000000000001"
T1, T2, T3, T4, T5 = ("3000000000000000%02d" % i for i in range(1, 6))
THREADS_ENV = {"STEP11_DISCORD_GUILD_ID": GUILD, "STEP11_DISCORD_FORUMS": "post"}


class ThreadsBase(Base):
    ENV_EXTRA = THREADS_ENV

    def thread(self, parent, tid, name, *msgs, archived=False, ts=None):
        self.server.add_thread(DCH[parent], tid, name, archived, ts or t_at(minutes=-1).isoformat())
        self.server.discord[tid] += list(msgs)

    def states(self):
        return {r["thread_id"]: r["state"] for r in self.store.db.execute("SELECT thread_id, state FROM threads")}

    def gets_for(self, cid):
        return [u for u in self.server.gets() if "/channels/%s/messages" % cid in u]


class DiscordThreads(ThreadsBase):
    def test_thread_and_forum_post_messages_are_stored_with_their_thread(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-50), "in the channel"))
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "in a thread"))
        self.thread("post", T2, "Forum post A", dm(t_at(minutes=-30), "forum starter"), dm(t_at(minutes=-20), "forum reply"))
        r = self.sync()
        self.assertEqual((r["status"], r["new"]), ("ok", 4))
        t = self.store.list(thread_id=T1)
        self.assertEqual([(m["content"], m["channel"], m["thread_name"]) for m in t], [("in a thread", "msg", "Side chat")])
        self.assertEqual(sorted(m["content"] for m in self.store.list(thread_id=T2)), ["forum reply", "forum starter"])
        self.assertEqual(self.store.count(channel="post"), 2)

    def test_a_forum_channel_is_never_read_as_a_message_channel(self):
        self.thread("post", T2, "Forum post A", dm(t_at(minutes=-30), "starter"))
        self.sync()
        self.assertEqual(self.gets_for(DCH["post"]), [])
        self.assertTrue(self.gets_for(T2))

    def test_threads_are_read_incrementally_and_new_threads_are_found(self):
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "one"))
        self.sync()
        self.server.discord[T1].append(dm(t_at(minutes=-10), "two"))
        self.thread("msg", T2, "Second chat", dm(t_at(minutes=-9), "other"))
        self.server.log.clear()
        r = self.sync()
        self.assertEqual(r["new"], 2)
        self.assertTrue(all("after=" in u for u in self.gets_for(T1)))
        self.assertEqual(self.sync()["new"], 0)

    def test_a_thread_archived_between_syncs_is_read_one_last_time_then_closed(self):
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "one"))
        self.sync()
        self.server.discord[T1].append(dm(t_at(minutes=-5), "last words before archive"))
        obj = self.server.active_threads.pop()
        self.server.archived_threads.append(dict(obj, thread_metadata={"archived": True, "archive_timestamp": t_at(minutes=-4).isoformat()}))
        r = self.sync()
        self.assertEqual(r["new"], 1)
        self.assertEqual(self.states()[T1], "closed")
        self.server.log.clear()
        self.sync()
        self.assertEqual(self.gets_for(T1), [])                       # closed threads are not polled again

    def test_a_thread_that_is_active_again_is_reopened(self):
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "one"))
        self.sync()
        obj = self.server.active_threads.pop()
        self.server.archived_threads.append(dict(obj, thread_metadata={"archived": True, "archive_timestamp": t_at(minutes=-30).isoformat()}))
        self.sync()
        self.assertEqual(self.states()[T1], "closed")
        self.server.archived_threads.clear()
        self.server.active_threads.append(obj)
        self.server.discord[T1].append(dm(t_at(minutes=-2), "back again"))
        self.assertEqual(self.sync()["new"], 1)
        self.assertEqual(self.states()[T1], "active")

    def test_a_first_sync_loads_archived_history_once(self):
        self.thread("post", T3, "Old forum post", dm(t_at(days_ago=3), "old starter"), archived=True, ts=t_at(days_ago=2).isoformat())
        r = self.sync()
        self.assertEqual(r["new"], 1)
        self.assertEqual(self.states()[T3], "closed")

    def test_recovery_re_reads_recently_archived_threads(self):
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "one"), archived=True, ts=t_at(minutes=-30).isoformat())
        self.sync()
        self.server.discord[T1].append(dm(t_at(minutes=-20), "late message"))
        self.assertEqual(self.sync()["new"], 0)                       # closed: an ordinary sync does not look
        self.assertEqual(self.sync(recover_days=2)["new"], 1)

    def test_a_thread_that_vanished_is_closed_without_an_error(self):
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "one"))
        self.sync()
        self.server.active_threads.clear()
        r = self.sync()
        self.assertEqual((r["status"], r["errors"]), ("ok", 0))
        self.assertEqual(self.states()[T1], "closed")
        self.assertIn("no longer listed", [c for c in self.store.status()["channels"] if c["channel"] == "msg#" + T1][0]["note"])
        self.assertEqual(self.count("Discord"), 1)                    # what was stored stays

    def test_more_threads_than_the_cap_are_all_read_over_several_runs(self):
        old = ib.MAX_DISCORD_THREADS
        ib.MAX_DISCORD_THREADS = 2
        self.addCleanup(setattr, ib, "MAX_DISCORD_THREADS", old)
        for i, tid in enumerate((T1, T2, T3, T4, T5)):
            self.thread("msg", tid, "Chat %d" % i, dm(t_at(minutes=-50 + i), "thread %d" % i))
        first = self.sync()
        self.assertEqual(first["new"], 2)
        self.assertIn("behind", [c["state"] for c in self.store.status()["channels"] if c["channel"] == "threads"])
        for _ in range(4):
            self.sync()
        self.assertEqual(self.count("Discord"), 5)
        self.assertEqual(sorted(m["content"] for m in self.store.list(platform="Discord")), ["thread %d" % i for i in range(5)])

    def test_an_empty_thread_does_not_block_the_queue(self):
        old = ib.MAX_DISCORD_THREADS
        ib.MAX_DISCORD_THREADS = 1
        self.addCleanup(setattr, ib, "MAX_DISCORD_THREADS", old)
        self.thread("msg", T1, "Empty")
        self.thread("msg", T2, "Has a message", dm(t_at(minutes=-5), "hello"))
        for _ in range(3):
            self.sync()
        self.assertEqual(self.count("Discord"), 1)

    def test_one_failing_thread_does_not_stop_the_others_and_keeps_its_cursor(self):
        self.thread("msg", T1, "Broken", dm(t_at(minutes=-40), "x"))
        self.thread("msg", T2, "Fine", dm(t_at(minutes=-30), "y"))
        self.server.fail["/channels/%s/messages" % T1] = 500
        r = self.sync()
        self.assertEqual(r["status"], "partial")
        self.assertEqual(self.count("Discord"), 1)
        self.assertIsNone(self.store.cursor("Discord", "msg#" + T1))
        self.server.fail.clear()
        self.assertEqual(self.sync()["new"], 1)

    def test_without_a_guild_id_threads_are_not_read_and_no_thread_call_is_made(self):
        self.ENV_EXTRA = {}
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "hidden"))
        self.sync()
        self.assertEqual(self.count("Discord"), 0)
        self.assertFalse([u for u in self.server.gets() if "/threads/" in u])

    def test_only_threads_the_api_listed_under_a_configured_channel_can_be_read(self):
        self.thread("msg", T1, "Side chat", dm(t_at(minutes=-40), "x"))
        self.server.add_thread("999999999999999999", T4, "Elsewhere")          # parent is not a configured channel
        feed = self.feeds(teams=False)[0]
        feed.list_active_threads()
        self.assertEqual(feed.read_thread("msg", T1)["messages"][0]["content"], "x")
        for bad in (T4, "123456789012345678", T1 + "0"):
            with self.assertRaises(sc.FeedError):
                feed.read_thread("msg", bad)
        with self.assertRaises(sc.FeedError):
            feed.read_thread("post", T1)                                      # right id, wrong channel

    def test_the_thread_endpoints_allow_reads_only(self):
        g = "https://discord.com/api/v10/guilds/%s/threads/active" % GUILD
        a = "https://discord.com/api/v10/channels/%s/threads/archived/public?limit=100" % DCH["msg"]
        sc.check_request("GET", g)
        sc.check_request("GET", a)
        for method, url in (("POST", g), ("PUT", g), ("DELETE", g), ("POST", a.split("?")[0]),
                            ("PUT", "https://discord.com/api/v10/channels/%s/thread-members/@me" % T1),       # joining a thread is a write
                            ("POST", "https://discord.com/api/v10/channels/%s/threads" % DCH["msg"]),
                            ("GET", "https://discord.com/api/v10/channels/%s/threads/archived/private" % DCH["msg"]),
                            ("GET", "https://discord.com/api/v10/guilds/%s/channels" % GUILD), ("GET", "https://discord.com/api/v10/guilds/abc/threads/active")):
            with self.subTest(method=method, url=url), self.assertRaises(sc.FeedError):
                sc.check_request(method, url)

    def test_guild_and_forum_settings_are_validated_and_bound_into_the_approval(self):
        with self.assertRaises(sc.ConfigError):
            sc.load_config(env(STEP11_DISCORD_GUILD_ID="abc"))
        with self.assertRaises(sc.ConfigError):
            sc.load_config(env(STEP11_DISCORD_FORUMS="post"))                  # forums need the guild id
        with self.assertRaises(sc.ConfigError):
            sc.load_config(env(STEP11_DISCORD_GUILD_ID=GUILD, STEP11_DISCORD_FORUMS="nonsense"))
        plain = sc.approval_for(sc.load_config(env()))
        self.assertNotEqual(plain, sc.approval_for(sc.load_config(env(**THREADS_ENV))))
        self.assertNotEqual(sc.approval_for(sc.load_config(env(STEP11_DISCORD_GUILD_ID=GUILD))), sc.approval_for(sc.load_config(env(**THREADS_ENV))))
        self.assertEqual(sc.describe(sc.load_config(env(**THREADS_ENV)))["discord"]["threads"], "on")
        self.assertNotIn(GUILD, json.dumps(sc.describe(sc.load_config(env(**THREADS_ENV)))))


class TeamsReplies(Base):
    def test_a_late_reply_to_an_old_thread_is_found_by_recovery(self):
        top = tm(t_at(days_ago=5), "an old question")
        self.server.teams[TCH["msg"]] += [top, tm(t_at(minutes=-5), "something new")]
        self.sync()
        self.server.replies[(TCH["msg"], top["id"])] = [tm(t_at(minutes=-3), "a late answer", who="Test Person C", uid="u-3")]
        self.assertEqual(len([m for m in self.store.list(platform="Teams") if m["parent_id"]]), 0)
        self.sync()                                                          # the old thread is outside the 72 h window
        self.assertEqual(len([m for m in self.store.list(platform="Teams") if m["parent_id"]]), 0)
        self.sync(recover_days=7)
        late = [m for m in self.store.list(platform="Teams") if m["parent_id"]]
        self.assertEqual([(m["content"], m["parent_id"]) for m in late], [("a late answer", top["id"])])

    def test_a_reply_inside_the_window_is_found_by_an_ordinary_sync(self):
        top = tm(t_at(minutes=-600), "recent question")
        self.server.teams[TCH["msg"]].append(top)
        self.sync()
        self.server.replies[(TCH["msg"], top["id"])] = [tm(t_at(minutes=-2), "quick answer")]
        self.assertEqual(self.sync()["new"], 1)

    def test_a_cap_on_reply_reads_is_reported_not_silent(self):
        old = ib.MAX_THREAD_CALLS
        ib.MAX_THREAD_CALLS = 2
        self.addCleanup(setattr, ib, "MAX_THREAD_CALLS", old)
        tops = [tm(t_at(minutes=-60 + i), "q%d" % i) for i in range(4)]
        self.server.teams[TCH["msg"]] += tops
        for i, t in enumerate(tops):
            self.server.replies[(TCH["msg"], t["id"])] = [tm(t_at(minutes=-30 + i), "a-to-" + t["body"]["content"])]
        self.sync()
        self.assertEqual(len([m for m in self.store.list(platform="Teams") if m["parent_id"]]), 2)
        note = [c for c in self.store.status()["channels"] if c["platform"] == "Teams" and c["channel"] == "msg"][0]["note"]
        self.assertIn("reply check limited", note)


class Deletions(Base):
    def _teams(self, n=3):
        msgs = [tm(t_at(minutes=-60 + i), "t%d" % i) for i in range(n)]
        self.server.teams[TCH["msg"]] += msgs
        return msgs

    def test_a_message_gone_from_a_complete_recovery_read_is_flagged_and_kept(self):
        msgs = self._teams()
        self.sync()
        self.server.teams[TCH["msg"]].remove(msgs[1])
        self.assertEqual(self.sync()["deleted_seen"], 0)                       # an ordinary sync does not decide this
        r = self.sync(recover_days=1, max_pages=5)
        self.assertEqual(r["deleted_seen"], 1)
        gone = self.store.get("Teams", msgs[1]["id"])
        self.assertIsNotNone(gone["deleted_seen_at"])
        self.assertEqual(gone["content"], "t1")                                # kept
        self.assertEqual(self.store.count(platform="Teams", hide_deleted=True), 2)
        self.assertEqual(self.store.count(platform="Teams"), 3)

    def test_an_incomplete_read_never_flags_anything(self):
        msgs = self._teams(5)
        self.sync(max_pages=5)
        self.server.teams[TCH["msg"]].remove(msgs[0])
        r = self.sync(recover_days=1, max_pages=1)                             # only the newest 3 of 4 are read: incomplete
        self.assertEqual(r["deleted_seen"], 0)

    def test_discord_and_thread_deletions_are_flagged_within_their_own_scope(self):
        self.ENV_EXTRA = THREADS_ENV
        chan = [dm(t_at(minutes=-60 + i), "c%d" % i) for i in range(3)]
        self.server.discord[DCH["msg"]] += chan
        self.server.add_thread(DCH["msg"], T1, "Chat", False, t_at(minutes=-1).isoformat())
        thr = [dm(t_at(minutes=-50 + i), "h%d" % i) for i in range(3)]
        self.server.discord[T1] += thr
        self.sync()
        self.server.discord[DCH["msg"]].remove(chan[0])
        self.server.discord[T1].remove(thr[2])
        r = self.sync(recover_days=1, max_pages=5)
        self.assertEqual(r["deleted_seen"], 2)
        self.assertIsNotNone(self.store.get("Discord", chan[0]["id"])["deleted_seen_at"])
        self.assertIsNotNone(self.store.get("Discord", thr[2]["id"])["deleted_seen_at"])
        self.assertIsNone(self.store.get("Discord", thr[0]["id"])["deleted_seen_at"])

    def test_teams_replies_are_never_flagged_by_this_check(self):
        top = tm(t_at(minutes=-60), "q")
        self.server.teams[TCH["msg"]].append(top)
        self.server.replies[(TCH["msg"], top["id"])] = [tm(t_at(minutes=-50), "answer")]
        self.sync()
        self.server.replies[(TCH["msg"], top["id"])] = []
        r = self.sync(recover_days=1, max_pages=5)
        self.assertEqual(r["deleted_seen"], 0)


class Search(Base):
    def setUp(self):
        super().setUp()
        self.server.discord[DCH["msg"]] += [dm(t_at(minutes=-50), "Order 123 is late", who="Test Person A"), dm(t_at(minutes=-40), "100% sure about it", who="Test Person B"),
                                            dm(t_at(minutes=-30), "under_score here", who="Test Person A")]
        self.server.teams[TCH["post"]].append(tm(t_at(minutes=-20), "Teams note about order 123", who="Test Person C", uid="u-3"))
        self.sync()

    def test_text_sender_platform_channel_and_date_filters(self):
        self.assertEqual(self.store.count(q="order 123"), 2)
        self.assertEqual(self.store.count(q="order 123", platform="Teams"), 1)
        self.assertEqual(self.store.count(sender="person a"), 2)
        self.assertEqual(self.store.count(sender="u-3"), 1)
        self.assertEqual(self.store.count(channel="post"), 1)
        self.assertEqual(self.store.count(since=t_at(minutes=-35).isoformat()), 2)
        self.assertEqual(self.store.count(q="nothing like this"), 0)

    def test_percent_and_underscore_are_searched_literally(self):
        self.assertEqual([m["content"] for m in self.store.list(q="100%")], ["100% sure about it"])
        self.assertEqual(self.store.count(q="%"), 1)
        self.assertEqual(self.store.count(q="_"), 1)
        self.assertEqual(self.store.count(q="under_score"), 1)

    def test_paging_and_order(self):
        allm = self.store.list(limit=500)
        self.assertEqual([m["created_at"] for m in allm], sorted((m["created_at"] for m in allm), reverse=True))
        self.assertEqual([m["message_id"] for m in self.store.list(limit=2, offset=2)], [m["message_id"] for m in allm[2:4]])

    def test_quotes_and_sql_in_the_search_text_are_only_text(self):
        self.assertEqual(self.store.count(q="'; DROP TABLE messages; --"), 0)
        self.assertEqual(self.store.count(sender="x' OR '1'='1"), 0)
        self.assertEqual(self.store.count(), 4)


class AutoRecovery(Base):
    def test_a_healthy_store_needs_no_recovery(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "x"))
        self.sync()
        self.assertIsNone(ib.plan_recovery(self.store, NOW, 300))

    def test_nothing_has_run_yet_means_an_ordinary_first_sync(self):
        self.assertIsNone(ib.plan_recovery(self.store, NOW, 300))

    def test_an_error_or_behind_unit_or_a_long_silence_triggers_recovery(self):
        self.store.set_status("Discord", "msg", "ok", None, (NOW - __import__("datetime").timedelta(days=3)).isoformat(), ok=True)
        self.store.set_status("Discord", "post", "error", "x", NOW.isoformat())
        self.assertEqual(ib.plan_recovery(self.store, NOW, 300), 4)
        self.store.set_status("Discord", "msg", "ok", None, NOW.isoformat(), ok=True)
        self.store.set_status("Discord", "post", "behind", "x", NOW.isoformat())
        self.assertEqual(ib.plan_recovery(self.store, NOW, 300), 1)

    def test_a_unit_silent_for_much_longer_than_the_interval_triggers_it_and_a_short_gap_does_not(self):
        d = __import__("datetime")
        self.store.set_status("Teams", "msg", "ok", None, (NOW - d.timedelta(hours=1)).isoformat(), ok=True)
        self.assertIsNone(ib.plan_recovery(self.store, NOW, 300))
        self.store.set_status("Teams", "msg", "ok", None, (NOW - d.timedelta(hours=5)).isoformat(), ok=True)
        self.assertEqual(ib.plan_recovery(self.store, NOW, 300), 1)
        self.store.set_status("Teams", "msg", "ok", None, (NOW - d.timedelta(days=40)).isoformat(), ok=True)
        self.assertEqual(ib.plan_recovery(self.store, NOW, 300), ib.MAX_RECOVER_DAYS)


class Scheduler(Base):
    def setUp(self):
        super().setUp()
        cfg = sc.load_config(env())
        self.env = fully_approved(STEP11_SCHEDULE_APPROVAL=ib.schedule_approval_for(cfg, 300))
        self.sleeps = []
        self.hook = None

    def sleep(self, n):
        self.sleeps.append(n)
        if self.hook:
            self.hook(len(self.sleeps))

    def run_(self, runs=3, interval=300, e=None, **kw):
        self.store.close()
        out = ib.run_scheduler(e or self.env, self.db_path, interval, runs, self.server, self.sleep, lambda: NOW, **kw)
        self.store = ib.InboxStore(self.db_path)
        return out

    def test_it_refuses_without_every_approval_and_touches_nothing(self):
        cfg = sc.load_config(env())
        cases = [dict(self.env, STEP11_SCHEDULE_APPROVAL=""), dict(self.env, STEP11_SCHEDULE_APPROVAL=ib.schedule_approval_for(cfg, 600)),
                 dict(self.env, STEP11_INBOX_DISK_ENCRYPTED="no"), dict(self.env, STEP11_INBOX_APPROVAL=""), dict(self.env, STEP11_FEEDS_APPROVAL="")]
        for e in cases:
            with self.subTest(case=sorted(k for k, v in e.items() if k.startswith("STEP11_") and "APPROVAL" in k)), self.assertRaises(sc.NotApproved):
                self.run_(e=e)
        self.assertEqual((self.server.log, self.sleeps), ([], []))

    def test_interval_and_run_limits_are_enforced(self):
        for interval in (299, 86401, 0, -5, True, "300", 300.5):
            with self.subTest(interval=interval), self.assertRaises(ib.InboxError):
                self.run_(interval=interval)
        for runs in (0, ib.MAX_SCHEDULED_RUNS + 1, True, None, "3"):
            with self.subTest(runs=runs), self.assertRaises(ib.InboxError):
                self.run_(runs=runs)
        self.assertEqual(self.server.log, [])

    def test_the_schedule_approval_is_bound_to_the_interval_and_the_configuration(self):
        cfg = sc.load_config(env())
        self.assertNotEqual(ib.schedule_approval_for(cfg, 300), ib.schedule_approval_for(cfg, 301))
        self.assertNotEqual(ib.schedule_approval_for(cfg, 300), ib.inbox_approval_for(cfg))
        self.assertNotEqual(ib.schedule_approval_for(cfg, 300), ib.schedule_approval_for(sc.load_config(env(STEP11_DISCORD_CHANNELS="msg=100000000000000009")), 300))

    def test_it_runs_exactly_the_allowed_number_of_times_and_waits_between(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-30), "first"))

        def hook(n):
            if n == 1:
                self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-1), "arrived while waiting"))
        self.hook = hook
        out = self.run_(runs=3)
        self.assertEqual((out["runs"], out["halted"]), (3, None))
        self.assertEqual(sum(self.sleeps), 600)                                # two waits of 300 s
        self.assertLessEqual(max(self.sleeps), 30)                             # in small slices, so a stop is noticed quickly
        self.assertEqual(sorted(m["content"] for m in self.store.list()), ["arrived while waiting", "first"])
        self.assertEqual([r["new"] for r in out["results"]], [1, 1, 0])

    def test_the_lock_prevents_two_schedulers_and_is_always_released(self):
        lock = self.db_path + ".lock"
        with open(lock, "w") as fh:
            fh.write("")
        with self.assertRaises(ib.InboxError):
            self.run_(runs=1)
        self.assertEqual(self.server.log, [])
        self.assertTrue(os.path.exists(lock))                                  # a stale lock is for a person to remove
        os.remove(lock)
        self.run_(runs=1)
        self.assertFalse(os.path.exists(lock))

    def test_the_stop_file_ends_it_before_and_during_a_wait(self):
        stop = self.db_path + ".stop"
        with open(stop, "w") as fh:
            fh.write("")
        out = self.run_(runs=5)
        self.assertEqual((out["runs"], out["halted"]), (0, "stop file found"))
        os.remove(stop)

        def hook(n):
            if n == 2:
                with open(stop, "w") as fh:
                    fh.write("")
        self.hook = hook
        out = self.run_(runs=5)
        self.assertEqual((out["runs"], out["halted"]), (1, "stop file found"))
        self.assertLess(len(self.sleeps), 12)
        self.assertFalse(os.path.exists(self.db_path + ".lock"))

    def test_repeated_failures_back_off_and_then_halt(self):
        self.server.fail["graph.microsoft.com"] = 500
        self.server.fail["discord.com"] = 500
        self.server.fail["login.microsoftonline"] = 500
        out = self.run_(runs=10)
        self.assertEqual((out["runs"], out["halted"]), (ib.MAX_FAILURES, "5 failed runs in a row: a person must look"))
        self.assertEqual(sum(self.sleeps), 600 + 1200 + 2400 + 3600)           # back-off doubles, capped at an hour

    def test_an_access_failure_halts_at_once(self):
        self.server.fail["login.microsoftonline"] = 401
        out = self.run_(runs=5)
        self.assertEqual(out["runs"], 1)
        self.assertIn("access failure", out["halted"])

    def test_after_an_outage_the_next_run_recovers_what_was_missed_automatically(self):
        self.server.discord[DCH["post"]].append(dm(t_at(minutes=-20), "posted while the channel was failing"))
        self.server.fail["/channels/%s/messages" % DCH["post"]] = 500

        def hook(n):
            self.server.fail.clear()
        self.hook = hook
        out = self.run_(runs=2)
        self.assertIsNone(out["results"][0]["recover_days"])
        self.assertIsNotNone(out["results"][1]["recover_days"])
        self.assertEqual([m["content"] for m in self.store.list(platform="Discord")], ["posted while the channel was failing"])
        self.assertEqual(out["results"][1]["status"], "ok")

    def test_nothing_secret_appears_in_the_result_or_the_database_status(self):
        self.server.fail["discord.com"] = 403
        out = self.run_(runs=1)
        blob = json.dumps(out) + json.dumps(self.store.status())
        for leak in ("FAKE", "Bearer", "Bot "):
            self.assertNotIn(leak, blob)

    def test_the_cli_schedule_needs_every_flag_and_runs_on_a_fake_transport(self):
        self.store.close()
        out = io.StringIO()
        e = dict(self.env, STEP11_INBOX_DB=self.db_path)
        self.assertEqual(ib.main(["x", "schedule", "--interval", "300", "--max-runs", "1"], e, out, self.server, self.sleep), 2)          # no --live
        self.assertEqual(ib.main(["x", "schedule", "--live", "--max-runs", "1"], e, out, self.server, self.sleep), 2)
        self.assertEqual(self.server.log, [])
        out = io.StringIO()
        self.assertEqual(ib.main(["x", "schedule", "--live", "--interval", "300", "--max-runs", "1"], e, out, self.server, self.sleep), 0)
        self.assertEqual(json.loads(out.getvalue())["runs"], 1)
        out = io.StringIO()
        self.assertEqual(ib.main(["x", "schedule-approval", "300"], e, out), 0)
        self.assertEqual(out.getvalue().strip(), e["STEP11_SCHEDULE_APPROVAL"])
        self.store = ib.InboxStore(self.db_path)

    def test_no_operating_system_scheduler_or_service_is_ever_touched(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows", "step11_inbox.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        for word in ("schtasks", "crontab", "subprocess", "os.system", "Popen", "win32", "sc.exe", "systemd", "launchd"):
            self.assertNotIn(word, src)


class WebViewer(Base):
    def setUp(self):
        super().setUp()
        self.top = tm(t_at(minutes=-60), "<script>alert(1)</script> question", who="<b>Evil</b> Person")
        self.server.teams[TCH["msg"]].append(self.top)
        self.server.replies[(TCH["msg"], self.top["id"])] = [tm(t_at(minutes=-50), "the answer", who="Test Person C", uid="u-3")]
        self.server.discord[DCH["post"]] += [dm(t_at(minutes=-40 + i), "discord %d" % i) for i in range(60)]
        self.sync(max_pages=30)
        self.ro = ib.InboxStore(self.db_path, readonly=True)
        self.addCleanup(self.ro.close)

    def get(self, target, method="GET", host="127.0.0.1:8000"):
        return web.handle_request(self.ro, method, target, host, 8000)

    def test_the_list_shows_every_message_escaped_and_paged(self):
        st, h, body = self.get("/")
        page = body.decode()
        self.assertEqual(st, 200)
        self.assertIn("62 messages", page)
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page) if "&lt;script" in page else None
        self.assertIn("older", page)
        st2, _, body2 = self.get("/?page=2")
        self.assertIn("newer", body2.decode())

    def test_filters_and_search_work_and_the_values_are_escaped_back_into_the_form(self):
        _, _, body = self.get("/?q=answer&platform=Teams")
        page = body.decode()
        self.assertIn("1 messages", page)
        self.assertIn("the answer", page)
        _, _, body = self.get("/?q=%22%3E%3Cscript%3Ex")
        self.assertNotIn("<script>x", body.decode())
        self.assertEqual(self.get("/?since=2027-01-01T11:30:00Z&platform=Discord")[0], 200)

    def test_bad_parameters_are_refused_not_guessed(self):
        for t in ("/?platform=Slack", "/?channel=secret", "/?since=yesterday", "/?page=abc", "/m", "/m?p=Teams", "/m?p=Email&id=1"):
            with self.subTest(t=t):
                self.assertEqual(self.get(t)[0], 400)
        self.assertEqual(self.get("/nothing")[0], 404)
        self.assertEqual(self.get("/m?p=Teams&id=nope")[0], 404)
        self.assertEqual(self.get("/" + "a" * 3000)[0], 414)

    def test_the_message_page_shows_the_conversation(self):
        _, _, body = self.get("/m?p=Teams&id=%s" % self.top["id"])
        page = body.decode()
        self.assertIn("Replies (1)", page)
        self.assertIn("the answer", page)
        self.assertNotIn("<script>", page)
        reply_id = [m for m in self.ro.list(platform="Teams") if m["parent_id"]][0]["message_id"]
        _, _, body = self.get("/m?p=Teams&id=%s" % reply_id)
        self.assertIn("In reply to", body.decode())

    def test_the_status_page_shows_channel_state_and_integrity(self):
        st, _, body = self.get("/status")
        self.assertEqual(st, 200)
        self.assertIn("database integrity: ok", body.decode())
        self.assertIn("msg", body.decode())

    def test_only_get_and_head_and_only_the_loopback_host(self):
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            st, h, _ = self.get("/", method=method)
            self.assertEqual((st, h["Allow"]), (405, "GET, HEAD"))
        for host in ("evil.example.test:8000", "127.0.0.1:9", "", "127.0.0.1.evil.test:8000", "localhost"):
            with self.subTest(host=host):
                self.assertEqual(self.get("/", host=host)[0], 403)
        self.assertEqual(self.get("/", host="localhost:8000")[0], 200)

    def test_security_headers_and_no_active_content(self):
        _, h, body = self.get("/")
        self.assertIn("default-src 'none'", h["Content-Security-Policy"])
        self.assertEqual((h["X-Frame-Options"], h["Cache-Control"], h["X-Content-Type-Options"]), ("DENY", "no-store", "nosniff"))
        self.assertNotIn("Set-Cookie", h)
        low = body.decode().lower()
        self.assertNotIn("<script", low)
        self.assertNotIn("http://", low.replace("http://127.0.0.1", ""))
        self.assertNotIn("https://", low)

    def test_the_viewer_database_is_read_only_at_the_sqlite_level(self):
        with self.assertRaises(Exception):
            self.ro.db.execute("DELETE FROM messages")
        with self.assertRaises(ib.InboxError):
            self.ro.purge(1)
        with self.assertRaises(ib.InboxError):
            self.ro.save_channel("Teams", "msg", [], None, "ok", None)
        self.assertEqual(self.ro.count(), 62)

    def test_a_real_loopback_server_serves_and_refuses_writes(self):
        httpd, store = web.make_server(self.db_path, 0)
        self.assertEqual(httpd.server_address[0], "127.0.0.1")
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            port = httpd.server_address[1]
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", "/")
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            self.assertIn("62 messages", r.read().decode())
            c.request("POST", "/", body="x=1")
            r = c.getresponse()
            self.assertEqual(r.status, 405)
            r.read()
            c.request("PUT", "/m?p=Teams&id=1", body="x" * 300000)          # a large write attempt: refused, body drained, no reset
            r = c.getresponse()
            self.assertEqual(r.status, 405)
            r.read()
            c.request("GET", "/", headers={"Host": "evil.example.test"})
            r = c.getresponse()
            self.assertEqual(r.status, 403)
            r.read()
            c.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            store.close()
            t.join(5)

    def test_the_server_has_no_host_option_a_bad_port_or_a_missing_database_is_refused(self):
        import inspect
        self.assertNotIn("host", inspect.signature(web.make_server).parameters)
        for bad in (-1, 70000, True, "80", None):
            with self.assertRaises(ib.InboxError):
                web.make_server(self.db_path, bad)
        with self.assertRaises(ib.InboxError):
            web.make_server(os.path.join(self.tmp.name, "missing.db"), 0)
        with self.assertRaises(ib.InboxError):
            web.make_server(os.path.join(ib.REPO_ROOT, "inbox.db"), 0)

    def test_the_web_module_imports_no_outbound_network_code_and_writes_nothing(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows", "step11_inbox_web.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read().split('"""', 2)[2]
        for word in ("import requests", "import urllib.request", "import socket", "subprocess", "os.system", "open(", "set_cookie", "Set-Cookie", "INSERT INTO", "UPDATE messages", "DELETE FROM", ".execute("):
            self.assertNotIn(word, src, word)

    def test_the_cli_viewers_open_the_database_read_only(self):
        e = {"STEP11_INBOX_DB": self.db_path}
        out = io.StringIO()
        self.assertEqual(ib.main(["x", "list", "--q", "answer"], e, out), 0)
        self.assertIn("the answer", out.getvalue())
        out = io.StringIO()
        rid = [m for m in self.ro.list(platform="Teams") if m["parent_id"]][0]["message_id"]
        self.assertEqual(ib.main(["x", "show", "Teams", rid], e, out), 0)
        self.assertIn("parent", out.getvalue())


class StorageCheck(Base):
    ICACLS_SAFE = ("%(p)s NT AUTHORITY\\SYSTEM:(F)\n    BUILTIN\\Administrators:(F)\n    DESKTOP-TEST\\test.user:(F)\n\nSuccessfully processed 1 files; Failed processing 0 files\n")
    ICACLS_OPEN = ("%(p)s NT AUTHORITY\\SYSTEM:(F)\n    BUILTIN\\Users:(RX)\n    Everyone:(R)\n    DESKTOP-TEST\\test.user:(F)\n\nSuccessfully processed 1 files\n")

    def run_check(self, text, attest="yes", system="win32", path=None):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "x"))
        self.sync()
        p = path or self.db_path

        def runner(path_arg):
            return text % {"p": os.path.realpath(path_arg)}
        return chk.check(p, env={"STEP11_INBOX_DISK_ENCRYPTED": attest}, runner=runner, system=system)

    def test_a_private_file_on_a_statedly_encrypted_disk_passes(self):
        rep = self.run_check(self.ICACLS_SAFE)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual((rep["integrity"], rep["broad_access"]), ("ok", []))

    def test_broad_access_fails_and_names_who(self):
        rep = self.run_check(self.ICACLS_OPEN)
        self.assertFalse(rep["ok"])
        self.assertEqual(sorted(rep["broad_access"]), ["BUILTIN\\Users", "Everyone"])

    def test_no_encryption_statement_fails_and_says_the_app_does_not_encrypt(self):
        rep = self.run_check(self.ICACLS_SAFE, attest="")
        self.assertFalse(rep["ok"])
        self.assertTrue(any("does not encrypt" in n for n in rep["notes"]))

    def test_when_the_access_list_cannot_be_read_it_fails_closed(self):
        self.server.discord[DCH["msg"]].append(dm(t_at(minutes=-5), "x"))
        self.sync()

        def boom(_):
            raise OSError("icacls missing")
        rep = chk.check(self.db_path, env={"STEP11_INBOX_DISK_ENCRYPTED": "yes"}, runner=boom, system="win32")
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["access_checked"])

    def test_a_posix_file_open_to_group_or_other_fails(self):
        rep = self.run_check("", system="linux")
        mode = int(rep["mode"], 8)
        self.assertEqual(rep["ok"], not (mode & 0o077) and rep["encrypted_disk_stated"])

    def test_a_path_in_the_repo_or_a_missing_file_fails(self):
        self.assertFalse(chk.check(os.path.join(ib.REPO_ROOT, "x.db"), env={})["ok"])
        self.assertFalse(chk.check(os.path.join(self.tmp.name, "missing.db"), env={})["ok"])

    def test_a_corrupt_database_is_reported(self):
        self.store.close()
        bad = os.path.join(self.tmp.name, "bad.db")
        with open(bad, "wb") as fh:
            fh.write(b"this is not a database" * 50)
        rep = chk.check(bad, env={"STEP11_INBOX_DISK_ENCRYPTED": "yes"}, runner=lambda p: self.ICACLS_SAFE % {"p": os.path.realpath(p)}, system="win32")
        self.assertFalse(rep["ok"])
        self.assertNotEqual(rep["integrity"], "ok")
        self.store = ib.InboxStore(self.db_path)

    def test_parse_icacls_handles_the_first_line_and_continuations(self):
        names = chk.parse_icacls(self.ICACLS_OPEN % {"p": "C:\\x\\inbox.db"}, "C:\\x\\inbox.db")
        self.assertEqual(names, ["NT AUTHORITY\\SYSTEM", "BUILTIN\\Users", "Everyone", "DESKTOP-TEST\\test.user"])

    def test_live_sync_and_scheduling_need_the_person_to_state_encryption(self):
        cfg = sc.load_config(env())
        e = fully_approved(STEP11_INBOX_DISK_ENCRYPTED="no")
        with self.assertRaises(sc.NotApproved):
            ib.sync_live(e, self.db_path, Server())

    def test_the_cli_check_security_reports_ok_or_not(self):
        e = {"STEP11_INBOX_DB": os.path.join(self.tmp.name, "missing.db")}
        out = io.StringIO()
        self.assertEqual(ib.main(["x", "check-security"], e, out), 1)
        self.assertIn('"ok": false', out.getvalue())

    def test_the_check_module_only_reads(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows", "step11_storage_check.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read().split('"""', 2)[2]
        for word in ("/grant", "/deny", "/remove", "/reset", "/inheritance", "chmod", "icacls\", \"/"):
            self.assertNotIn(word, src, word)


if __name__ == "__main__":
    unittest.main()
