"""Step 11 connector tests: FAKE transports only. Nothing here contacts Microsoft or Discord; all ids/tokens are fabricated
(example values, obviously fake). The real network class is only ever given a fake opener."""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows"))
import step11_connectors as sc  # noqa: E402
import step11_intake as si  # noqa: E402

TENANT = "11111111-1111-1111-1111-111111111111"
CLIENT = "22222222-2222-2222-2222-222222222222"
TEAM = "33333333-3333-3333-3333-333333333333"
SECRET = "FAKE-CLIENT-SECRET-do-not-use"
BOT = "FAKE.BOT.TOKEN-do-not-use"
TCH = {"msg": "19:aaaa1111@thread.tacv2", "post": "19:bbbb2222@thread.tacv2", "packlist": "19:cccc3333@thread.tacv2",
       "germany": "19:dddd4444@thread.tacv2"}
DCH = {"msg": "100000000000000001", "post": "100000000000000002", "packlist": "100000000000000003", "germany": "100000000000000004"}
AMZ = "111-0000001-0000001"


def env(**extra):
    e = {"STEP11_TEAMS_TENANT_ID": TENANT, "STEP11_TEAMS_CLIENT_ID": CLIENT, "STEP11_TEAMS_CLIENT_SECRET": SECRET,
         "STEP11_TEAMS_TEAM_ID": TEAM, "STEP11_TEAMS_CHANNELS": ",".join("%s=%s" % kv for kv in TCH.items()),
         "STEP11_DISCORD_BOT_TOKEN": BOT, "STEP11_DISCORD_CHANNELS": ",".join("%s=%s" % kv for kv in DCH.items())}
    e.update(extra)
    return e


def approved(**extra):
    e = env(**extra)
    e["STEP11_FEEDS_APPROVAL"] = sc.approval_for(sc.load_config(e))
    return e


class FakeTransport:
    """Records every request and answers from canned data. Any method other than GET/token-POST would be visible in .log."""

    def __init__(self, teams=None, discord=None, status=200, token_status=200):
        self.log, self.teams, self.discord, self.status, self.token_status = [], teams or {}, discord or {}, status, token_status

    def request(self, method, url, headers=None, data=None):
        sc.check_request(method, url)                                      # the real gate, exactly as the real transport uses it
        self.log.append((method, url, dict(headers or {}), data))
        if method == "POST":
            return self.token_status, {"access_token": "FAKE-ACCESS-TOKEN", "expires_in": 3600}
        if self.status != 200:
            return self.status, None
        if "graph.microsoft.com" in url:
            cid = next(c for c in TCH.values() if c.replace(":", "%3A").replace("@", "%40") in url)
            return 200, {"value": self.teams.get(cid, [])}
        cid = url.split("/channels/")[1].split("/")[0]
        return 200, self.discord.get(cid, [])


def tmsg(i, text, kind="message", deleted=None, ctype="html"):
    return {"id": "T%d" % i, "messageType": kind, "deletedDateTime": deleted, "createdDateTime": "2027-01-01T10:%02d:00Z" % i,
            "body": {"contentType": ctype, "content": text}}


def dmsg(i, text, typ=0):
    return {"id": "100000000000001%03d" % i, "type": typ, "content": text, "timestamp": "2027-01-01T10:%02d:00+00:00" % i,
            "author": {"id": "5", "bot": False}}


class Config(unittest.TestCase):
    def test_a_complete_environment_loads_and_secrets_are_wrapped(self):
        cfg = sc.load_config(env())
        self.assertEqual(sorted(cfg["teams"]["channels"]), sorted(sc.LOGICAL_CHANNELS))
        self.assertEqual(cfg["teams"]["secret"].reveal(), SECRET)
        for blob in (repr(cfg["teams"]["secret"]), str(cfg["discord"]["token"]), json.dumps(sc.describe(cfg))):
            self.assertNotIn("FAKE", blob)

    def test_each_platform_can_be_configured_alone(self):
        only_d = {k: v for k, v in env().items() if k.startswith("STEP11_DISCORD")}
        cfg = sc.load_config(only_d)
        self.assertEqual((cfg["teams"], bool(cfg["discord"])), (None, True))

    def test_nothing_configured_or_partly_configured_is_refused(self):
        with self.assertRaises(sc.ConfigError):
            sc.load_config({})
        for drop in ("STEP11_TEAMS_CLIENT_SECRET", "STEP11_TEAMS_TEAM_ID", "STEP11_TEAMS_TENANT_ID", "STEP11_TEAMS_CHANNELS",
                     "STEP11_DISCORD_BOT_TOKEN", "STEP11_DISCORD_CHANNELS"):
            e = env()
            del e[drop]
            with self.subTest(drop=drop), self.assertRaises(sc.ConfigError) as cm:
                sc.load_config(e)
            self.assertIn(drop, str(cm.exception))
            self.assertNotIn("FAKE", str(cm.exception))

    def test_bad_ids_and_channel_names_are_refused(self):
        bad = [{"STEP11_TEAMS_TENANT_ID": "not-a-guid"}, {"STEP11_TEAMS_CHANNELS": "msg=19:x"}, {"STEP11_TEAMS_CHANNELS": "other=" + TCH["msg"]},
               {"STEP11_DISCORD_CHANNELS": "msg=12345"}, {"STEP11_DISCORD_CHANNELS": "msg=100000000000000001,post=100000000000000001"},
               {"STEP11_DISCORD_CHANNELS": "msg=abc"}, {"STEP11_DISCORD_CHANNELS": "bogus=100000000000000001"}]
        for extra in bad:
            with self.subTest(extra=extra), self.assertRaises(sc.ConfigError):
                sc.load_config(env(**extra))

    def test_the_approval_is_bound_to_the_exact_configuration_and_never_contains_secrets(self):
        a = sc.approval_for(sc.load_config(env()))
        self.assertTrue(a.startswith(sc.APPROVAL_PREFIX))
        self.assertNotIn("FAKE", a)
        self.assertNotEqual(a, sc.approval_for(sc.load_config(env(STEP11_DISCORD_CHANNELS="msg=100000000000000009"))))
        self.assertNotEqual(a, sc.approval_for(sc.load_config(env(STEP11_TEAMS_TEAM_ID="44444444-4444-4444-4444-444444444444"))))
        self.assertEqual(a, sc.approval_for(sc.load_config(env(STEP11_TEAMS_CLIENT_SECRET="rotated-secret"))))   # a rotated secret keeps the approval


class Approval(unittest.TestCase):
    def test_no_or_wrong_approval_builds_nothing_and_touches_no_transport(self):
        t = FakeTransport()
        for bad in (None, "", "approved", sc.APPROVAL_PREFIX + "000000000000"):
            e = env()
            if bad is not None:
                e["STEP11_FEEDS_APPROVAL"] = bad
            with self.subTest(bad=bad), self.assertRaises(sc.NotApproved):
                sc.build_feeds(e, t)
        self.assertEqual(t.log, [])

    def test_the_default_is_not_approved(self):
        self.assertFalse(sc.LIVE_READS_APPROVED_BY_DEFAULT)

    def test_a_changed_channel_list_invalidates_the_approval(self):
        e = approved()
        e["STEP11_DISCORD_CHANNELS"] = "msg=100000000000000099"
        with self.assertRaises(sc.NotApproved):
            sc.build_feeds(e, FakeTransport())

    def test_the_approval_error_names_the_needed_string_but_no_secret(self):
        with self.assertRaises(sc.NotApproved) as cm:
            sc.build_feeds(env(), FakeTransport())
        self.assertIn(sc.approval_for(sc.load_config(env())), str(cm.exception))
        self.assertNotIn("FAKE", str(cm.exception))

    def test_the_cli_refuses_to_poll_without_approval_and_prints_no_secret(self):
        out = io.StringIO()
        t = FakeTransport()
        self.assertEqual(sc.main(["x", "poll", "--live"], dict(env(), STEP11_QUEUE_FILE="q.json"), out, t), 1)
        self.assertEqual(t.log, [])
        self.assertNotIn("FAKE", out.getvalue())

    def test_the_cli_needs_an_explicit_live_flag_and_a_queue_file(self):
        out = io.StringIO()
        self.assertEqual(sc.main(["x", "poll"], approved(), out, FakeTransport()), 2)
        self.assertEqual(sc.main(["x", "poll", "--live"], approved(), out, FakeTransport()), 1)     # no STEP11_QUEUE_FILE

    def test_check_config_and_approval_commands_use_no_network(self):
        out = io.StringIO()
        self.assertEqual(sc.main(["x", "check-config"], env(), out), 0)
        self.assertNotIn("FAKE", out.getvalue())
        self.assertNotIn(TEAM, out.getvalue())
        out = io.StringIO()
        self.assertEqual(sc.main(["x", "approval"], env(), out), 0)
        self.assertTrue(out.getvalue().startswith(sc.APPROVAL_PREFIX))


class RequestGate(unittest.TestCase):
    OK = [("GET", "https://graph.microsoft.com/v1.0/teams/%s/channels/19%%3Aaaaa%%40thread.tacv2/messages?$top=50" % TEAM),
          ("GET", "https://discord.com/api/v10/channels/100000000000000001/messages?limit=100"),
          ("POST", "https://login.microsoftonline.com/%s/oauth2/v2.0/token" % TENANT)]

    def test_exactly_the_three_read_requests_pass(self):
        for m, u in self.OK:
            sc.check_request(m, u)

    def test_every_write_or_other_request_is_refused(self):
        g = "https://graph.microsoft.com/v1.0/teams/%s/channels/19%%3Aaaaa%%40thread.tacv2" % TEAM
        d = "https://discord.com/api/v10/channels/100000000000000001"
        bad = [("POST", g + "/messages"), ("PUT", g + "/messages"), ("PATCH", g + "/messages/1"), ("DELETE", g + "/messages/1"),
               ("POST", g + "/messages/1/replies"), ("POST", g + "/messages/1/softDelete"), ("GET", g + "/messages/1/replies"),
               ("GET", g + "/members"), ("GET", g + "/filesFolder"), ("GET", "https://graph.microsoft.com/v1.0/me"),
               ("GET", "https://graph.microsoft.com/v1.0/teams/%s/channels/x/messages" % TEAM),
               ("POST", d + "/messages"), ("PUT", d + "/messages/5/reactions/x/@me"), ("PATCH", d + "/messages/5"),
               ("DELETE", d + "/messages/5"), ("PUT", d + "/pins/5"), ("POST", d + "/webhooks"), ("GET", d + "/pins"),
               ("GET", d + "/messages/5/reactions/x"), ("POST", d + "/typing"), ("GET", "https://discord.com/api/v10/users/@me"),
               ("GET", "https://discord.com/api/v10/channels/abc/messages"),
               ("GET", "http://graph.microsoft.com/v1.0/teams/%s/channels/19%%3Aa%%40thread.tacv2/messages" % TEAM),
               ("GET", "https://evil.example.test/v1.0/teams/%s/channels/19%%3Aa%%40thread.tacv2/messages" % TEAM),
               ("GET", "https://graph.microsoft.com.evil.example.test/v1.0/teams/x/channels/y/messages"),
               ("POST", "https://login.microsoftonline.com/common/oauth2/v2.0/token"),
               ("POST", "https://login.microsoftonline.com/%s/oauth2/v2.0/authorize" % TENANT),
               ("GET", "https://login.microsoftonline.com/%s/oauth2/v2.0/token" % TENANT), ("post", self.OK[0][1]), (None, None)]
        for m, u in bad:
            with self.subTest(m=m, u=u), self.assertRaises(sc.FeedError):
                sc.check_request(m, u)

    def test_the_real_transport_checks_before_it_touches_the_network(self):
        called = []
        t = sc.UrllibTransport(opener=lambda *a, **k: called.append(a))
        for m, u in (("POST", "https://discord.com/api/v10/channels/100000000000000001/messages"), ("DELETE", self.OK[1][1])):
            with self.assertRaises(sc.FeedError):
                t.request(m, u)
        self.assertEqual(called, [])


class Teams(unittest.TestCase):
    def feed(self, t):
        return sc.TeamsFeed(sc.load_config(env())["teams"], t)

    def test_token_then_one_get_per_channel_with_a_bearer_token(self):
        t = FakeTransport()
        self.feed(t).fetch()
        self.assertEqual([m for m, *_ in t.log], ["POST"] + ["GET"] * 4)
        self.assertEqual(t.log[0][1], "https://login.microsoftonline.com/%s/oauth2/v2.0/token" % TENANT)
        self.assertEqual(t.log[0][3]["grant_type"], "client_credentials")
        self.assertEqual(t.log[0][3]["scope"], "https://graph.microsoft.com/.default")
        self.assertTrue(all(h["Authorization"] == "Bearer FAKE-ACCESS-TOKEN" for _, _, h, _ in t.log[1:]))
        self.assertTrue(all("$top=50" in u for _, u, _, _ in t.log[1:]))

    def test_messages_are_normalised_html_is_stripped_and_system_or_deleted_are_skipped(self):
        t = FakeTransport(teams={TCH["msg"]: [tmsg(1, "<p>Please <b>cancel</b> order " + AMZ + "</p>"), tmsg(2, "x", kind="systemEventMessage"),
                                              tmsg(3, "gone", deleted="2027-01-01T10:00:00Z"), tmsg(4, "plain &amp; simple", ctype="text")]})
        out = self.feed(t).fetch()
        self.assertEqual([(m["message_id"], m["channel"]) for m in out], [("T1", "msg"), ("T4", "msg")])
        self.assertEqual(out[0]["text"], "Please cancel order " + AMZ)
        self.assertEqual(out[1]["text"], "plain &amp; simple")        # text bodies are left alone

    def test_a_full_page_warns_that_older_messages_may_be_missed(self):
        t = FakeTransport(teams={TCH["post"]: [tmsg(i, "hi") for i in range(sc.TEAMS_PAGE)]})
        f = self.feed(t)
        f.fetch()
        self.assertTrue(any("older messages" in w for w in f.last_warnings))

    def test_http_errors_stop_the_feed_without_retry_and_without_leaking(self):
        for status in (401, 403, 429, 500):
            t = FakeTransport(status=status)
            with self.subTest(status=status), self.assertRaises(sc.FeedError) as cm:
                self.feed(t).fetch()
            self.assertIn(str(status), str(cm.exception))
            for bad in ("FAKE", "Bearer"):
                self.assertNotIn(bad, str(cm.exception))
            self.assertEqual(len(t.log), 2)                           # the token, then ONE failed get: no retry

    def test_a_failed_token_stops_before_any_message_request(self):
        t = FakeTransport(token_status=401)
        with self.assertRaises(sc.FeedError):
            self.feed(t).fetch()
        self.assertEqual([m for m, *_ in t.log], ["POST"])


class Discord(unittest.TestCase):
    def feed(self, t):
        return sc.DiscordFeed(sc.load_config(env())["discord"], t)

    def test_one_get_per_channel_with_the_bot_header(self):
        t = FakeTransport()
        self.feed(t).fetch()
        self.assertEqual([m for m, *_ in t.log], ["GET"] * 4)
        self.assertTrue(all(h["Authorization"] == "Bot " + BOT for _, _, h, _ in t.log))
        self.assertTrue(all(u.endswith("messages?limit=100") for _, u, _, _ in t.log))

    def test_normalised_messages_keep_replies_and_skip_other_types(self):
        t = FakeTransport(discord={DCH["germany"]: [dmsg(1, "no German stock"), dmsg(2, "re: that", typ=19), dmsg(3, "user joined", typ=7)]})
        out = self.feed(t).fetch()
        self.assertEqual([(m["channel"], m["text"]) for m in out], [("germany", "no German stock"), ("germany", "re: that")])

    def test_empty_text_warns_about_the_message_content_intent(self):
        t = FakeTransport(discord={DCH["msg"]: [dmsg(1, "")]})
        f = self.feed(t)
        f.fetch()
        self.assertTrue(any("Message Content" in w for w in f.last_warnings))

    def test_errors_stop_without_retry_and_without_the_token(self):
        for status in (401, 403, 429, 500):
            t = FakeTransport(status=status)
            with self.subTest(status=status), self.assertRaises(sc.FeedError) as cm:
                self.feed(t).fetch()
            self.assertNotIn("FAKE", str(cm.exception))
            self.assertEqual(len(t.log), 1)


class Integration(unittest.TestCase):
    def test_both_feeds_go_through_the_existing_intake_queue_and_dedupe(self):
        t = FakeTransport(teams={TCH["msg"]: [tmsg(1, "<p>Please cancel order %s</p>" % AMZ)],
                                 TCH["packlist"]: [tmsg(2, "please change the warehouse for order 111-0000002-0000002")]},
                          discord={DCH["post"]: [dmsg(1, "cancel %s asap" % AMZ)]})
        with tempfile.TemporaryDirectory() as d:
            qp = os.path.join(d, "queue.json")
            out = io.StringIO()
            code = sc.main(["x", "poll", "--live"], dict(approved(), STEP11_QUEUE_FILE=qp), out, t)
            self.assertEqual(code, 0, out.getvalue())
            res = json.loads(out.getvalue())
            self.assertEqual((res["new"], res["merged"]), (2, 1))                 # same cancel on Teams + Discord = one entry
            q = si.ReviewQueue(qp)
            kinds = sorted(e["kind"] for e in q.entries.values())
            self.assertEqual(kinds, ["cancel", "warehouse_change"])
            self.assertTrue(all(e["executed"] is False and e["automated"] is False for e in q.entries.values()))
            cancel = next(e for e in q.entries.values() if e["kind"] == "cancel")
            self.assertEqual(sorted(cancel["platforms"]), ["Discord", "Teams"])
            # a second poll re-fetches the same messages: nothing new
            out2 = io.StringIO()
            sc.main(["x", "poll", "--live"], dict(approved(), STEP11_QUEUE_FILE=qp), out2, t)
            again = json.loads(out2.getvalue())
            self.assertEqual((again["new"], again["merged"], again["seen"]), (0, 0, 3))
            with open(qp, encoding="utf-8") as fh:
                blob = fh.read() + out.getvalue() + out2.getvalue()
            for leak in ("FAKE", "Please cancel", "change the warehouse"):
                self.assertNotIn(leak, blob)

    def test_only_reads_and_the_token_request_ever_reach_the_transport(self):
        t = FakeTransport(discord={DCH["msg"]: [dmsg(1, "cancel %s" % AMZ)]})
        with tempfile.TemporaryDirectory() as d:
            sc.main(["x", "poll", "--live"], dict(approved(), STEP11_QUEUE_FILE=os.path.join(d, "q.json")), io.StringIO(), t)
        self.assertEqual({m for m, *_ in t.log}, {"GET", "POST"})
        self.assertEqual([u for m, u, *_ in t.log if m == "POST"], ["https://login.microsoftonline.com/%s/oauth2/v2.0/token" % TENANT])

    def test_one_platform_failing_is_partial_and_the_other_is_still_queued(self):
        class Half(FakeTransport):
            def request(self, method, url, headers=None, data=None):
                if "graph.microsoft.com" in url or "login.microsoftonline" in url:
                    return 403, None
                return super().request(method, url, headers, data)
        t = Half(discord={DCH["msg"]: [dmsg(1, "cancel %s" % AMZ)]})
        with tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            sc.main(["x", "poll", "--live"], dict(approved(), STEP11_QUEUE_FILE=os.path.join(d, "q.json")), out, t)
            res = json.loads(out.getvalue())
        self.assertEqual((res["status"], res["new"], len(res["errors"])), ("PARTIAL", 1, 1))

    def test_feeds_pass_the_read_only_interface_check(self):
        t = FakeTransport()
        for feed in sc.build_feeds(approved(), t):
            self.assertIs(si.check_feed(feed), feed)
            public = [n for n in dir(feed) if not n.startswith("_")]
            self.assertLessEqual(set(public), {"channels", "fetch", "last_warnings", "platform", "read_channel", "read_replies", "forums", "threads_enabled",
                                               "list_active_threads", "list_archived_threads", "read_thread"})
            self.assertTrue({"fetch", "platform"} <= set(public))


class RealTransportWithFakeOpener(unittest.TestCase):
    """The network class is exercised ONLY through an injected fake opener: still no network."""

    class Resp:
        def __init__(self, body, status=200):
            self.status, self._b = status, body

        def read(self, n=-1):
            return self._b[:n] if n >= 0 else self._b

        def close(self):
            pass

    def test_get_returns_parsed_json_and_sends_the_headers(self):
        seen = []

        def opener(req, timeout):
            seen.append((req.get_method(), req.full_url, dict(req.header_items()), timeout))
            return self.Resp(b'{"value": []}')
        status, data = sc.UrllibTransport(opener).request("GET", "https://discord.com/api/v10/channels/100000000000000001/messages?limit=100",
                                                           headers={"Authorization": "Bot x"})
        self.assertEqual((status, data), (200, {"value": []}))
        self.assertEqual((seen[0][0], seen[0][3]), ("GET", sc.TIMEOUT))

    def test_http_errors_oversize_bad_json_and_network_errors_are_contained(self):
        url = "https://discord.com/api/v10/channels/100000000000000001/messages"

        def http_error(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {}, io.BytesIO(b"secret body"))
        self.assertEqual(sc.UrllibTransport(http_error).request("GET", url), (429, None))
        with self.assertRaises(sc.FeedError):
            sc.UrllibTransport(lambda r, t: self.Resp(b"x" * (sc.MAX_BODY + 5))).request("GET", url)
        with self.assertRaises(sc.FeedError):
            sc.UrllibTransport(lambda r, t: self.Resp(b"<html>")).request("GET", url)

        def boom(req, timeout):
            raise OSError("dns fail with FAKE-TOKEN inside")
        with self.assertRaises(sc.FeedError) as cm:
            sc.UrllibTransport(boom).request("GET", url)
        self.assertNotIn("FAKE", str(cm.exception))


class Hygiene(unittest.TestCase):
    def test_the_module_offers_no_send_and_imports_no_third_party_sdk(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows", "step11_connectors.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        for word in ("import requests", "import discord", "import msal", "import aiohttp", "subprocess", "webbrowser", "om_driver",
                     "om_transport", "om_reader", "time.sleep", "while True", "schedule"):
            self.assertNotIn(word, src)
        for name in dir(sc):
            if not name.startswith("_"):
                self.assertFalse(any(w in name.lower() for w in ("send", "reply", "react", "delete", "edit")), name)

    def test_secrets_are_read_only_from_the_environment_dictionary(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflows", "step11_connectors.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("open(", src.replace("def main", ""))            # no file is ever opened by the connector
        self.assertNotIn("dotenv", src)


if __name__ == "__main__":
    unittest.main()
