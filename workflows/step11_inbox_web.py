"""Step 11 inbox web viewer: a READ-ONLY page on the loopback address only. LOCAL, started by a person, never deployed.

Usable inbox: one list of every stored Teams and Discord message with search (text, sender, since), platform / channel filters,
pagination, a message page showing its conversation (Teams parent and replies, Discord thread or forum post) and a status page
(per-channel sync state, notes, last runs, integrity). It cannot change anything:
  * the database is opened with SQLite mode=ro (a bug cannot write);
  * only GET and HEAD are answered; every other method gets 405;
  * it binds 127.0.0.1 only (there is no host option), and a request whose Host header is not 127.0.0.1:<port> or localhost:<port>
    is refused (DNS-rebinding protection);
  * every value is HTML-escaped; no script, no external resource, strict Content-Security-Policy, no cookies, no caching;
  * it logs nothing (search text can be customer data).
It shows customer data: run it only on the machine and account that may read the inbox.
"""
import html
import http.server
import sys
import urllib.parse

import step11_connectors as sc
import step11_inbox as ib

PER_PAGE = 50
PLATFORMS = ("Teams", "Discord")
HEADERS = {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
           "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'"}
STYLE = ("body{font:14px system-ui,sans-serif;margin:16px;color:#222}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:4px 6px;"
         "vertical-align:top;text-align:left}th{background:#f3f3f3}.m{white-space:pre-wrap}.del{color:#a00}.b{display:inline-block;padding:0 6px;border-radius:8px;"
         "background:#eee;font-size:12px}.err{color:#a00}.warn{background:#fff6d6;padding:6px}nav a{margin-right:12px}")


def e(value):
    return html.escape(ib._clean(str(value if value is not None else "")), quote=True)


def _page(title, body, status=200):
    doc = ("<!doctype html><html><head><meta charset='utf-8'><meta name='robots' content='noindex'><title>%s</title><style>%s</style></head><body>"
           "<nav><a href='/'>Inbox</a><a href='/status'>Status</a></nav><p class='warn'>Read-only. Contains customer data.</p>%s</body></html>" % (e(title), STYLE, body))
    return status, dict(HEADERS), doc.encode("utf-8")


def _err(status, text):
    return _page("Error", "<h1>%d</h1><p>%s</p>" % (status, e(text)), status)


def _link(params, **over):
    p = {k: v for k, v in dict(params, **over).items() if v not in (None, "", "0")}
    return "/?" + urllib.parse.urlencode(p)


def _row(m):
    who = m.get("sender_name") or m.get("sender_id") or "?"
    flags = ("<span class='b del'>deleted at source</span> " if m.get("deleted_seen_at") else "") + ("<span class='b'>reply</span> " if m.get("parent_id") else "")
    return ("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class='m'>%s%s <a href='/m?%s'>open</a></td></tr>" % (
        e(m["created_at"][:19]), e(m["platform"]), e(ib._where_label(m)), e(who), flags, e(m["content"][:300]),
        urllib.parse.urlencode({"p": m["platform"], "id": m["message_id"]})))


def handle_request(store, method, target, host, port):
    """(status, headers, body bytes). Pure apart from reading the store."""
    if method not in ("GET", "HEAD"):
        status, h, b = _err(405, "read-only viewer: only GET and HEAD")
        h["Allow"] = "GET, HEAD"
        return status, h, b
    if host not in ("127.0.0.1:%d" % port, "localhost:%d" % port):
        return _err(403, "unexpected Host header")
    if not isinstance(target, str) or len(target) > 2000:
        return _err(414, "request too long")
    url = urllib.parse.urlsplit(target)
    q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=False, max_num_fields=20).items()}
    if url.path == "/":
        plat, chan = q.get("platform", ""), q.get("channel", "")
        if plat and plat not in PLATFORMS:
            return _err(400, "unknown platform")
        if chan and chan not in sc.LOGICAL_CHANNELS:
            return _err(400, "unknown channel")
        if q.get("since") and sc.parse_ts(q["since"]) is None:
            return _err(400, "the date is not readable (use 2027-01-31 or 2027-01-31T10:00:00Z)")
        try:
            page = max(1, min(int(q.get("page", 1)), 10000))
        except ValueError:
            return _err(400, "bad page")
        flt = dict(platform=plat or None, channel=chan or None, q=(q.get("q") or "")[:200] or None, sender=(q.get("sender") or "")[:100] or None,
                   since=q.get("since") or None, hide_deleted=q.get("hide_deleted") == "1")
        total = store.count(**flt)
        rows = store.list(limit=PER_PAGE, offset=(page - 1) * PER_PAGE, **flt)
        params = {"platform": plat, "channel": chan, "q": q.get("q"), "sender": q.get("sender"), "since": q.get("since"), "hide_deleted": q.get("hide_deleted")}
        sel = lambda name, vals, cur: "<select name='%s'><option value=''>all</option>%s</select>" % (name, "".join(  # noqa: E731
            "<option%s>%s</option>" % (" selected" if v == cur else "", e(v)) for v in vals))
        form = ("<form method='get' action='/'>Platform %s Channel %s Text <input name='q' value='%s'> Sender <input name='sender' value='%s'> "
                "Since <input name='since' value='%s' size='12'> <label><input type='checkbox' name='hide_deleted' value='1'%s> hide deleted</label> "
                "<button>Search</button></form>" % (sel("platform", PLATFORMS, plat), sel("channel", sc.LOGICAL_CHANNELS, chan), e(q.get("q", "")),
                                                   e(q.get("sender", "")), e(q.get("since", "")), " checked" if flt["hide_deleted"] else ""))
        nav = ""
        if page > 1:
            nav += "<a href='%s'>&laquo; newer</a> " % e(_link(params, page=page - 1))
        if page * PER_PAGE < total:
            nav += "<a href='%s'>older &raquo;</a>" % e(_link(params, page=page + 1))
        body = ("<h1>Message inbox</h1>%s<p>%d messages (page %d)</p><table><tr><th>Time (UTC)</th><th>Platform</th><th>Channel</th><th>Sender</th>"
                "<th>Message</th></tr>%s</table><p>%s</p>" % (form, total, page, "".join(_row(m) for m in rows), nav))
        return _page("Message inbox", body)
    if url.path == "/m":
        if q.get("p") not in PLATFORMS or not q.get("id"):
            return _err(400, "a platform and a message id are needed")
        c = store.context(q["p"], q["id"][:80])
        if c is None:
            return _err(404, "no such message")
        m = c["message"]

        def block(x, title):
            return ("<h3>%s</h3><p><b>%s</b> &middot; %s &middot; %s &middot; %s%s</p><p class='m'>%s</p>" % (
                e(title), e(x.get("sender_name") or x.get("sender_id") or "?"), e(x["platform"]), e(ib._where_label(x)), e(x["created_at"]),
                " &middot; <span class='del'>deleted at source %s</span>" % e(x["deleted_seen_at"]) if x.get("deleted_seen_at") else "", e(x["content"])))
        body = "<h1>Message</h1>" + block(m, "This message")
        if m.get("edited_at") or c["message"]["history"]:
            body += "<h3>Edit history</h3>" + "".join("<p class='m'>%s<br><i>%s</i></p>" % (e(h["content"]), e(h["seen_at"])) for h in m["history"])
        if c["parent"]:
            body += block(c["parent"], "In reply to")
        if c["replies"]:
            body += "<h3>Replies (%d)</h3>" % len(c["replies"]) + "".join(block(r, "Reply") for r in c["replies"])
        if c["thread"]:
            body += "<h3>Thread: %s (%d messages)</h3>" % (e(m.get("thread_name") or m["thread_id"]), len(c["thread"])) + "".join(
                block(r, "Thread message") for r in c["thread"] if r["message_id"] != m["message_id"])
        return _page("Message", body)
    if url.path == "/status":
        s = store.status()
        rows = "".join("<tr><td>%s</td><td>%s</td><td class='%s'>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            e(c["platform"]), e(c["channel"]), "err" if c["state"] in ("error", "behind") else "", e(c["state"]), e(c["last_ok_at"]), e(c["last_attempt_at"]),
            e(c["note"])) for c in s["channels"])
        runs = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            e(r["started_at"]), e(r["mode"]), e(r["status"]), e(r["new_count"]), e(r["updated_count"]), e(r["error_count"])) for r in s["last_runs"])
        body = ("<h1>Sync status</h1><p>%d messages, %d threads, database integrity: %s</p><h2>Channels and threads</h2><table><tr><th>Platform</th><th>Unit</th>"
                "<th>State</th><th>Last OK</th><th>Last attempt</th><th>Note</th></tr>%s</table><h2>Last runs</h2><table><tr><th>Started</th><th>Mode</th>"
                "<th>Status</th><th>New</th><th>Updated</th><th>Errors</th></tr>%s</table>" % (s["total"], s["threads"], e(s["integrity"]), rows, runs))
        return _page("Sync status", body)
    return _err(404, "not found")


class _Handler(http.server.BaseHTTPRequestHandler):
    store = None
    server_version = "InboxViewer"

    def _answer(self, head_only=False):
        port = self.server.server_address[1]
        status, headers, body = handle_request(self.store, self.command, self.path, self.headers.get("Host", ""), port)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def do_GET(self):
        self._answer()

    def do_HEAD(self):
        self._answer(head_only=True)

    def _refuse(self):
        """405 for every write-like method. The (bounded) request body is read and thrown away first, otherwise the client can be
        reset while it is still sending; the connection is then closed. Nothing in the body is looked at or stored."""
        try:
            left = min(int(self.headers.get("Content-Length") or 0), 65536)
            while left > 0:
                chunk = self.rfile.read(min(left, 8192))
                if not chunk:
                    break
                left -= len(chunk)
        except (ValueError, OSError):
            pass
        self.close_connection = True
        self._answer()

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _refuse

    def log_message(self, *a, **k):
        pass


def make_server(db_path, port=0):
    """(server, store). Binds 127.0.0.1 ONLY; the database is opened read-only."""
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
        raise ib.InboxError("bad port")
    store = ib.InboxStore(db_path, readonly=True, check_same_thread=False)    # one request at a time: the server is single-threaded
    handler = type("Handler", (_Handler,), {"store": store})
    return http.server.HTTPServer(("127.0.0.1", port), handler), store


def serve(db_path, port=0, out=sys.stdout):
    server, store = make_server(db_path, port)
    print("read-only inbox viewer at http://127.0.0.1:%d/  (Ctrl+C to stop)" % server.server_address[1], file=out)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()
