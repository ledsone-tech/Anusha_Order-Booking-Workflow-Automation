"""Tests for the real OM browser driver (workflows/om_driver.py): a Chrome DevTools Protocol client over LOOPBACK.
NOTHING here touches the live OM or any real browser. A FAKE CHROME models the DOM protocol and reacts to the mouse at
WHATEVER ELEMENT'S CENTRE was clicked, so the tests prove the driver clicks the right element and never a forbidden one.
The WebSocket and HTTP code is exercised over in-process socket pairs and a loopback server on 127.0.0.1 (a localhost stub).
Fake ids and fake names only."""
import json
import os
import re
import socket
import struct
import sys
import threading
import unittest
from datetime import datetime, timedelta
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import baseline_capture as cap  # noqa: E402
import integration as it  # noqa: E402
import om_driver as dr  # noqa: E402
import om_reader as rd  # noqa: E402
import om_transport as tr  # noqa: E402
import step02_plan as s2  # noqa: E402
from test_step0z_om_reader import MockBrowser, TABCLS, Clock, base_ids, detail  # noqa: E402

ORIGIN = "https://om.example.test"
ENV_ON = {"OM_READER_LIVE": "1"}
CLASS_QUEUE = {v: k for k, v in TABCLS.items()}
FORBIDDEN_TITLES = ("Save Filter", "Cancel")
FORBIDDEN_TEXTS = ("Move", "Move all to In Progress", "Mark selected as resolved", "Delete", "Rule Run", "Shipment", "Shiped",
                   "Update Inventory", "<<", ">>", "<", "x")


def ser(node):
    attrs = "".join(' %s="%s"' % (k, v.replace('"', "&quot;")) for k, v in node.attrs.items())
    return "<%s%s>%s%s</%s>" % (node.tag, attrs, " ".join(node.own), "".join(ser(c) for c in node.children), node.tag)


class FakeConn:
    """A DevTools websocket to one tab. Records every method sent; sends an event before each reply (to be skipped)."""

    def __init__(self, handler, log):
        self.handler, self.log, self.out, self.closed = handler, log, [], False

    def send_text(self, text):
        msg = json.loads(text)
        self.log.append(msg["method"])
        self.out.append(json.dumps({"method": "DOM.documentUpdated", "params": {}}))
        try:
            self.out.append(json.dumps({"id": msg["id"], "result": self.handler(msg["method"], msg.get("params", {}))}))
        except KeyError as e:
            self.out.append(json.dumps({"id": msg["id"], "error": {"code": -32000, "message": "no such node %s" % e}}))

    def recv_text(self):
        return self.out.pop(0)

    def close(self):
        self.closed = True


class ListPage:
    """The list tab's DOM as the browser exposes it, plus what a click on each element does (via the MockBrowser model)."""

    def __init__(self, site):
        self.site = site
        site.target, site.mode = ("New", 1), "list"
        self.html = self.tree = None
        self.nodes, self.rev = {}, {}
        self.down = None
        self.clicked = []                       # descriptors of every element actually clicked
        self.pressed_forbidden, self.pressed_other, self.decoy_clicked, self.disabled_clicked = [], [], [], []
        self.tamper = self.text_mismatch = self.bad_box = False
        self.signed_out = False

    # ----- DOM
    def get_document(self):
        self.html = "<html><body><h1>Welcome Back</h1><p>Sign in to continue</p></body></html>" if self.signed_out else self.site._view()
        if self.site.pending > 0:
            self.site.pending -= 1
        self.tree = tr.parse_tree(self.html)
        nodes = list(tr._all_nodes(self.tree))
        self.nodes = {i + 2: n for i, n in enumerate(nodes)}
        self.rev = {id(n): i for i, n in self.nodes.items()}
        return {"root": {"nodeId": 1}}

    def query(self, node_id, selector):
        if selector == "html":
            return {"nodeIds": [i for i, n in self.nodes.items() if n.tag == "html"]}
        ids = [self.rev[id(n)] for n in tr.find(self.tree, tr.Target(selector))]
        if self.tamper and selector != "html":
            ids.append(99999)
        return {"nodeIds": ids}

    def outer(self, node_id):
        n = self.nodes[node_id]
        if n.tag == "html":
            return {"outerHTML": self.html}
        if self.text_mismatch:
            return {"outerHTML": "<%s>something else</%s>" % (n.tag, n.tag)}
        return {"outerHTML": ser(n)}

    def box(self, node_id):
        self.nodes[node_id]
        x, y = 20 + (node_id % 40) * 24, 20 + (node_id // 40) * 24
        if self.bad_box:
            return {"model": {"content": [x, y, x, y, x, y, x, y]}}
        return {"model": {"content": [x, y, x + 20, y, x + 20, y + 20, x, y + 20]}}

    # ----- input
    def mouse(self, p):
        if p["type"] == "mousePressed":
            self.down = (p["x"], p["y"])
        elif p["type"] == "mouseReleased" and self.down == (p["x"], p["y"]):
            nid = int((p["y"] - 20) // 24) * 40 + int((p["x"] - 20) // 24)
            self.react(self.nodes[nid])
        return {}

    def react(self, node):
        s, classes, text, tag = self.site, node.classes, node.text(), node.tag
        desc = (tag, text, node.attrs.get("title", ""))
        self.clicked.append(desc)
        if node.attrs.get("title") in FORBIDDEN_TITLES or text in FORBIDDEN_TEXTS or "move" in classes:
            self.pressed_forbidden.append(desc)
        elif tag == "div" and "tap" in classes and any("listing-tap" in a.classes for a in tr._ancestors(node)):
            s._begin("list", (next(CLASS_QUEUE[c] for c in classes if c in CLASS_QUEUE), 1))
        elif tag == "a" and "page-link" in classes:
            li = node.parent
            if "disabled" in li.classes:
                self.disabled_clicked.append(desc)
            elif text.isdigit():
                if s.lose_filter_on_page == int(text):
                    s.filter = None
                s._begin("list", (s.target[0], 1 if s.stuck_on_page_1 else int(text)))
            elif text == ">":
                s._begin("list", (s.target[0], 1 if s.stuck_on_page_1 else s.target[1] + 1))
            else:
                self.pressed_forbidden.append(desc)
        elif tag == "button" and text == "Filter":
            s.panel, s.selected = True, None
        elif tag == "div" and "ptb-1-custom" in classes:
            if tr._in_section(node, "Sources"):
                s.selected = "AMAZON" if s.select_wrong else text
            else:
                self.decoy_clicked.append(desc)
        elif tag == "button" and node.attrs.get("title") == "Apply Filter":
            s.panel = False
            if not s.ignore_apply:
                s.filter = s.selected
            s._begin("list", (s.target[0], 1))
        elif tag == "span" and "select" in classes and text == "Clear All":
            if not s.clear_fails:
                s.filter = None
            s.panel, s.selected = False, None
            s._begin("list", (s.target[0], 1))
        else:
            self.pressed_other.append(desc)

    def key(self, p):
        if p["type"] == "keyDown" and p["key"] == "Escape":
            self.site.panel, self.site.selected = False, None
        return {}

    def handle(self, method, p):
        if method == "DOM.getDocument":
            return self.get_document()
        if method == "DOM.querySelectorAll":
            return self.query(p["nodeId"], p["selector"])
        if method == "DOM.getOuterHTML":
            return self.outer(p["nodeId"])
        if method == "DOM.scrollIntoViewIfNeeded":
            self.nodes[p["nodeId"]]
            return {}
        if method == "DOM.getBoxModel":
            return self.box(p["nodeId"])
        if method == "Input.dispatchMouseEvent":
            return self.mouse(p)
        if method == "Input.dispatchKeyEvent":
            return self.key(p)
        raise AssertionError("the driver sent a method it must not: %s" % method)


class OrderPage:
    def __init__(self, site, order_id):
        self.site, self.order_id, self.pending = site, order_id, site.load_polls

    def handle(self, method, p):
        if method == "DOM.getDocument":
            return {"root": {"nodeId": 1}}
        if method == "DOM.querySelectorAll":
            return {"nodeIds": [2]}
        if method == "DOM.getOuterHTML":
            if self.pending > 0:
                self.pending -= 1
                return {"outerHTML": "<html><body><div>Processing...</div></body></html>"}
            return {"outerHTML": self.site.details.get(self.order_id, "<html><body>no such order</body></html>")}
        raise AssertionError("the order tab was sent a method it must not receive: %s" % method)


class FakeChrome:
    def __init__(self, site):
        self.site, self.http_log, self.conns, self.cdp_log = site, [], [], []
        self.page = ListPage(site)
        self.tabs = [{"id": "LIST1", "type": "page", "url": ORIGIN + "/", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/LIST1"}]
        self.order_tabs, self.n = {}, 0

    def http(self, method, path):
        self.http_log.append((method, path))
        if method == "GET" and path == "/json":
            return 200, json.dumps(self.tabs)
        if method == "PUT" and path.startswith("/json/new?"):
            url = path[len("/json/new?"):]
            self.n += 1
            tab = {"id": "ORDER%d" % self.n, "type": "page", "url": url,
                   "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/ORDER%d" % self.n}
            self.order_tabs[tab["id"]] = OrderPage(self.site, url.rsplit("/", 1)[1])
            self.tabs.append(tab)
            return 200, json.dumps(tab)
        if method == "GET" and path.startswith("/json/close/"):
            tid = path[len("/json/close/"):]
            self.order_tabs.pop(tid, None)
            self.tabs = [t for t in self.tabs if t["id"] != tid]
            return 200, "Target is closing"
        return 404, ""

    def ws(self, host, port, path):
        tid = path.rsplit("/", 1)[1]
        handler = self.page.handle if tid == "LIST1" else self.order_tabs[tid].handle
        conn = FakeConn(handler, self.cdp_log)
        self.conns.append(conn)
        return conn


def build(site=None, **kw):
    site = site or MockBrowser(**kw)
    chrome = FakeChrome(site)
    endpoint = dr.ChromeEndpoint("127.0.0.1", 9222, http_call=chrome.http)
    driver = dr.OMBrowserDriver(endpoint, ORIGIN, chrome.ws, allow_live=True, env=ENV_ON)
    return site, chrome, driver


def stack(site=None, **kw):
    site, chrome, driver = build(site, **kw)
    sleeps = []
    transport = tr.OMTransport(driver, sleeps.append, poll_delay=0)
    reader = rd.OMReader(transport, Clock(), sleeps.append, delay=0, poll_delay=0)
    return site, chrome, driver, transport, reader


def filter_site(n_wr=6, n_av=2, **kw):
    wr = [str(9310000 + i) for i in range(n_wr)]
    av = [str(9320000 + i) for i in range(n_av)]
    q = dict(base_ids(), New=base_ids()["New"] + wr + av)
    meta = {i: {"source": "WITHOUT REPLACEMENT"} for i in wr}
    meta.update({i: {"source": "AVASAM"} for i in av})
    return MockBrowser(queues=q, meta=meta, **kw), wr, av


# =============================================================================== the off-by-default gate
class LiveGate(unittest.TestCase):
    def test_refuses_without_the_flag_and_the_environment_variable(self):
        site = MockBrowser()
        chrome = FakeChrome(site)
        endpoint = dr.ChromeEndpoint("127.0.0.1", 9222, http_call=chrome.http)
        for allow, env in ((False, ENV_ON), (None, ENV_ON), ("yes", ENV_ON), (1, ENV_ON), (True, {}), (True, {"OM_READER_LIVE": "0"}),
                           (True, {"OM_READER_LIVE": "true"}), (True, {"OM_READER_LIVE": " 1"}), (False, {})):
            with self.subTest(allow=allow, env=env):
                with self.assertRaises(dr.DriverError):
                    dr.OMBrowserDriver(endpoint, ORIGIN, chrome.ws, allow_live=allow, env=env)
        self.assertEqual((chrome.http_log, chrome.cdp_log), ([], []))              # refused before anything was asked of the browser

    def test_the_default_environment_is_off(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OM_READER_LIVE", None)
            site = MockBrowser()
            chrome = FakeChrome(site)
            with self.assertRaises(dr.DriverError):
                dr.OMBrowserDriver(dr.ChromeEndpoint("127.0.0.1", 9222, http_call=chrome.http), ORIGIN, chrome.ws, allow_live=True)

    def test_connect_touches_no_socket_unless_a_person_switched_live_use_on(self):
        with mock.patch("socket.create_connection", side_effect=AssertionError("no socket may be opened")):
            with self.assertRaises(dr.DriverError):
                dr.connect(ORIGIN)
            with self.assertRaises(dr.DriverError):
                dr.connect(ORIGIN, allow_live=True, env={})
            with self.assertRaises(dr.DriverError):
                dr.connect(ORIGIN, host="192.168.0.9", allow_live=True, env=ENV_ON)       # not loopback

    def test_only_loopback_hosts_and_valid_ports_are_accepted(self):
        for host in ("192.168.0.9", "example.com", "0.0.0.0", "10.0.0.1", "127.0.0.2", "", None, "order.example.test"):
            with self.subTest(host=host):
                with self.assertRaises(dr.DriverError):
                    dr.ChromeEndpoint(host, 9222)
                with self.assertRaises(dr.DriverError):
                    dr.WebSocket.connect(host, 9222, "/devtools/page/x")
        for port in (0, -1, 70000, "9222", None, True):
            with self.subTest(port=port):
                with self.assertRaises(dr.DriverError):
                    dr.ChromeEndpoint("127.0.0.1", port)
        for host in dr.LOOPBACK:
            dr.ChromeEndpoint(host, 9222)

    def test_it_attaches_only_to_exactly_one_om_list_tab(self):
        site = MockBrowser()

        def attempt(tabs):
            chrome = FakeChrome(site)
            chrome.tabs = tabs
            return dr.OMBrowserDriver(dr.ChromeEndpoint("127.0.0.1", 9222, http_call=chrome.http), ORIGIN, chrome.ws, allow_live=True, env=ENV_ON)
        ws = "ws://127.0.0.1:9222/devtools/page/LIST1"
        ok = {"id": "LIST1", "type": "page", "url": ORIGIN + "/", "webSocketDebuggerUrl": ws}
        attempt([ok])
        attempt([dict(ok, url=ORIGIN + "/hold")])
        for name, tabs in (("none", []), ("two", [ok, dict(ok, id="LIST2")]), ("other origin", [dict(ok, url="https://elsewhere.example.test/")]),
                           ("a settings page", [dict(ok, url=ORIGIN + "/settings/store")]), ("an order page", [dict(ok, url=ORIGIN + "/order/1234567")]),
                           ("not a page", [dict(ok, type="service_worker")]), ("lookalike origin", [dict(ok, url=ORIGIN + ".evil.test/")]),
                           ("no debugger url", [dict(ok, webSocketDebuggerUrl="")]),
                           ("remote debugger url", [dict(ok, webSocketDebuggerUrl="ws://10.0.0.5:9222/devtools/page/LIST1")]),
                           ("odd debugger path", [dict(ok, webSocketDebuggerUrl="ws://127.0.0.1:9222/devtools/browser/LIST1")])):
            with self.subTest(case=name):
                with self.assertRaises(dr.DriverError):
                    attempt(tabs)

    def test_a_sign_in_page_or_a_bad_origin_is_refused(self):
        site = MockBrowser()
        chrome = FakeChrome(site)
        chrome.page.signed_out = True
        endpoint = dr.ChromeEndpoint("127.0.0.1", 9222, http_call=chrome.http)
        with self.assertRaises(dr.DriverError):
            dr.OMBrowserDriver(endpoint, ORIGIN, chrome.ws, allow_live=True, env=ENV_ON)
        chrome.page.signed_out = False
        for bad in ("", "om.example.test", "ftp://om.example.test", ORIGIN + "/", ORIGIN + "/x", None, 7, "https://"):
            with self.subTest(origin=bad):
                with self.assertRaises(dr.DriverError):
                    dr.OMBrowserDriver(endpoint, bad, chrome.ws, allow_live=True, env=ENV_ON)


# =============================================================================== the protocol whitelist
class Whitelist(unittest.TestCase):
    def session(self):
        log = []
        conn = FakeConn(lambda m, p: {}, log)
        return dr.CDPSession(conn), log

    def test_the_whitelist_is_exactly_seven_read_and_input_methods(self):
        self.assertEqual(dr.ALLOWED_CDP, frozenset(["DOM.getDocument", "DOM.querySelectorAll", "DOM.getOuterHTML", "DOM.scrollIntoViewIfNeeded",
                                                    "DOM.getBoxModel", "Input.dispatchMouseEvent", "Input.dispatchKeyEvent"]))

    def test_everything_else_is_refused_before_it_is_sent(self):
        session, log = self.session()
        for method in ("Page.navigate", "Page.reload", "Runtime.evaluate", "Runtime.callFunctionOn", "Network.enable", "Network.setCookie",
                       "DOM.setOuterHTML", "DOM.removeNode", "DOM.setAttributeValue", "DOM.setNodeValue", "DOM.querySelector",
                       "Browser.close", "Target.createTarget", "Target.closeTarget", "Input.insertText", "Input.dispatchTouchEvent",
                       "Fetch.enable", "Storage.clearDataForOrigin", "Emulation.setScriptExecutionDisabled", "", None, "dom.getDocument"):
            with self.subTest(method=method):
                with self.assertRaises(dr.DriverError):
                    session.call(method, {})
        self.assertEqual(log, [])

    def test_a_forbidden_method_is_refused_even_with_perfectly_valid_escape_key_parameters(self):
        session, log = self.session()
        valid_key = {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27}
        for method in ("Page.navigate", "Runtime.evaluate", "DOM.setOuterHTML", "Input.insertText", "Browser.close", "Network.enable"):
            with self.subTest(method=method):
                with self.assertRaises(dr.DriverError):
                    session.call(method, dict(valid_key))
        self.assertEqual(log, [])

    def test_parameters_are_validated_too(self):
        session, log = self.session()
        bad = [
            ("DOM.getDocument", {"depth": -1}), ("DOM.getDocument", {"depth": 1}), ("DOM.getDocument", {"pierce": True}),
            ("DOM.querySelectorAll", {"nodeId": 1, "selector": "a"}), ("DOM.querySelectorAll", {"nodeId": 1, "selector": "*"}),
            ("DOM.querySelectorAll", {"nodeId": 1, "selector": "button.move"}), ("DOM.querySelectorAll", {"nodeId": "1", "selector": "html"}),
            ("DOM.querySelectorAll", {"selector": "html"}), ("DOM.getOuterHTML", {"nodeId": True}), ("DOM.getOuterHTML", {"nodeId": 1, "x": 1}),
            ("DOM.getBoxModel", {}), ("DOM.scrollIntoViewIfNeeded", {"nodeId": "1"}),
            ("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 5, "y": 5, "button": "right", "clickCount": 1}),
            ("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 5, "y": 5, "button": "left", "clickCount": 2}),
            ("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 5, "y": 5}),
            ("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": 5, "y": 5}),
            ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": -1, "y": 5}), ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 5, "y": 99999}),
            ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": "5", "y": 5}), ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": True, "y": 5}),
            ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}),
            ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Delete", "code": "Delete", "windowsVirtualKeyCode": 46}),
            ("Input.dispatchKeyEvent", {"type": "char", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27}),
            ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27, "text": "x"}),
            ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape"}),
            # crafted so that only ONE layer can stop each of them
            ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 5, "y": 5, "button": "right"}),
            ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 5, "y": 5, "button": "middle"}),
            ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Escape", "windowsVirtualKeyCode": 27}),
            ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "KeyA", "windowsVirtualKeyCode": 27}),
        ]
        for method, params in bad:
            with self.subTest(method=method, params=params):
                with self.assertRaises(dr.DriverError):
                    session.call(method, params)
        self.assertEqual(log, [])
        for s in sorted(tr.ALLOWED_CSS) + ["html"]:                              # every closed-set selector is accepted
            session.call("DOM.querySelectorAll", {"nodeId": 1, "selector": s})

    def test_replies_are_matched_by_id_events_are_skipped_and_errors_raise(self):
        log = []
        conn = FakeConn(lambda m, p: {"ok": True}, log)
        session = dr.CDPSession(conn)
        self.assertEqual(session.call("DOM.getDocument", {"depth": 0}), {"ok": True})
        conn.out = [json.dumps({"id": 999, "result": {"stale": True}}), "not json"]
        conn2 = FakeConn(lambda m, p: {}, log)
        s2_ = dr.CDPSession(conn2)
        conn2.send_text = lambda text: conn2.out.extend([json.dumps({"id": 999, "result": {}}), "not json"])
        with self.assertRaises(dr.DriverError):
            s2_.call("DOM.getDocument", {"depth": 0})
        conn3 = FakeConn(None, log)
        conn3.send_text = lambda text: conn3.out.append(json.dumps({"id": 1, "error": {"message": "nope"}}))
        with self.assertRaises(dr.DriverError):
            dr.CDPSession(conn3).call("DOM.getDocument", {"depth": 0})
        quiet = FakeConn(None, log)
        quiet.send_text = lambda text: quiet.out.extend(json.dumps({"method": "Event"}) for _ in range(5))
        with self.assertRaises(dr.DriverError):
            dr.CDPSession(quiet, max_messages=3).call("DOM.getDocument", {"depth": 0})


# =============================================================================== the driver's primitives
class Primitives(unittest.TestCase):
    def test_snapshot_is_the_rendered_page_and_costs_only_reads(self):
        site, chrome, driver = build()
        html = driver.snapshot()
        self.assertIn("Showing", html)
        self.assertTrue(set(chrome.cdp_log) <= {"DOM.getDocument", "DOM.querySelectorAll", "DOM.getOuterHTML"})

    def test_a_click_resolves_the_element_and_clicks_its_centre_with_the_right_events(self):
        site, chrome, driver = build()
        driver.click(tr.tab_target("hold"))
        self.assertEqual(chrome.page.clicked, [("div", "Hold 1", "")])
        self.assertEqual(site.target, ("Hold", 1))
        self.assertEqual(chrome.cdp_log[-10:], ["DOM.getDocument", "DOM.querySelectorAll", "DOM.getOuterHTML",     # the page snapshot
                                                "DOM.querySelectorAll", "DOM.getOuterHTML",                       # the live element, re-checked
                                                "DOM.scrollIntoViewIfNeeded", "DOM.getBoxModel"] + ["Input.dispatchMouseEvent"] * 3)
        self.assertEqual(chrome.cdp_log.count("Input.dispatchMouseEvent"), 3)               # moved, pressed, released
        self.assertEqual(chrome.cdp_log.count("DOM.scrollIntoViewIfNeeded"), 1)

    def test_a_decoy_with_the_same_text_in_another_section_is_never_clicked(self):
        site, chrome, driver = build(filter_site()[0])
        driver.click(tr.filter_button_target())
        driver.click(tr.option_target("AVASAM"))
        self.assertEqual(site.selected, "AVASAM")
        self.assertEqual(chrome.page.decoy_clicked, [])
        self.assertEqual(chrome.page.clicked[-1], ("div", "AVASAM", ""))

    def test_nothing_outside_the_closed_set_ever_reaches_the_browser(self):
        site, chrome, driver = build()
        before = len(chrome.cdp_log)
        T = tr.Target
        for t in (T('button[title="Save Filter"]'), T("button", text="Save Filter"), T("button", text="Move"), T(tr.CSS_PAGE, text="<<"),
                  T(tr.CSS_PAGE, text=">>"), T(tr.CSS_NEXT, text=">>"), T(tr.CSS_OPTION, text="AMAZON", section="Sources"),
                  T(tr.CSS_OPTION, text="AVASAM"), T("a", text="x"), "button", None, 7):
            with self.subTest(target=repr(t)):
                with self.assertRaises(dr.DriverError):
                    driver.click(t)
        self.assertEqual(len(chrome.cdp_log), before)                                      # not one protocol call was made
        self.assertEqual(chrome.page.clicked, [])

    def test_every_mismatch_clicks_nothing(self):
        for name, setup, target in (
                ("the page changed between two reads", lambda c: setattr(c.page, "tamper", True), tr.tab_target("hold")),
                ("the live element is not the snapshot's", lambda c: setattr(c.page, "text_mismatch", True), tr.page_target(2)),
                ("the box is empty", lambda c: setattr(c.page, "bad_box", True), tr.tab_target("hold")),
                ("signed out at click time", lambda c: setattr(c.page, "signed_out", True), tr.tab_target("hold")),
                ("no such element", lambda c: None, tr.apply_target())):
            with self.subTest(case=name):
                site, chrome, driver = build(MockBrowser())
                setup(chrome)
                with self.assertRaises(dr.DriverError):
                    driver.click(target)
                self.assertEqual(chrome.cdp_log.count("Input.dispatchMouseEvent"), 0)
                self.assertEqual(chrome.page.clicked, [])

    def test_the_driver_itself_refuses_a_forbidden_word_in_the_title_or_text(self):
        site, chrome, driver = build(MockBrowser())
        real = site._view
        site._view = lambda: real().replace("<button class='btn btn-primary btn-sm'>Filter</button>",
                                             "<button class='btn btn-primary btn-sm' title='Move all to In Progress'>Filter</button>", 1)
        self.assertIn("Move all to In Progress", site._view())
        with self.assertRaises(dr.DriverError):                                    # a BUTTON whose title names an action is refused
            driver.click(tr.filter_button_target())
        self.assertEqual(chrome.cdp_log.count("Input.dispatchMouseEvent"), 0)
        self.assertEqual(chrome.page.clicked, [])
        site3, chrome3, driver3 = build(MockBrowser())                              # but a queue TAB's tooltip is prose (seen live)
        real3 = site3._view
        site3._view = lambda: real3().replace("tap hold fw-bold", "tap hold fw-bold' title='Move them to In Progress. Take the label off", 1)
        driver3.click(tr.tab_target("hold"))
        self.assertEqual(len(chrome3.page.clicked), 1)
        site2, chrome2, driver2 = build(MockBrowser())
        with mock.patch.object(tr, "FORBIDDEN_TEXT", ("filter",)):
            with self.assertRaises(dr.DriverError):
                driver2.click(tr.filter_button_target())
        self.assertEqual(chrome2.cdp_log.count("Input.dispatchMouseEvent"), 0)
        self.assertEqual(chrome2.page.clicked, [])

    def test_a_node_that_goes_stale_between_reads_is_retried_with_a_fresh_read_and_clicks_once(self):
        site, chrome, driver = build(MockBrowser())
        chrome.page.tamper = True
        real_query = chrome.page.query

        def query(node_id, selector):
            out = real_query(node_id, selector)
            if selector != "html":
                chrome.page.tamper = False                                  # the list re-rendered: the second read is consistent
            return out
        chrome.page.query = query
        driver.click(tr.tab_target("hold"))
        self.assertEqual(len(chrome.page.clicked), 1)                       # retried before any mouse event; clicked exactly once
        self.assertEqual(chrome.cdp_log.count("Input.dispatchMouseEvent"), 3)

    def test_a_sign_in_notice_stops_the_click_even_when_the_target_is_still_on_the_page(self):
        site, chrome, driver = build()
        orig = site._view
        site._view = lambda: orig().replace("<body>", "<body><h1>Welcome Back</h1><p>Sign in to continue</p>", 1)
        with self.assertRaises(dr.DriverError) as ctx:
            driver.click(tr.tab_target("hold"))
        self.assertIn("sign-in", str(ctx.exception))
        self.assertEqual((chrome.cdp_log.count("Input.dispatchMouseEvent"), chrome.page.clicked), (0, []))

    def test_a_disabled_next_page_is_not_clicked(self):
        site, chrome, driver = build(MockBrowser(queues=dict(base_ids(), New=base_ids()["New"][:30])))
        with self.assertRaises(dr.DriverError):
            driver.click(tr.next_target())
        self.assertEqual((chrome.page.clicked, chrome.page.disabled_clicked), ([], []))

    def test_escape_is_the_only_key(self):
        site, chrome, driver = build()
        driver.click(tr.filter_button_target())
        self.assertTrue(site.panel)
        driver.key("Escape")
        self.assertFalse(site.panel)
        self.assertEqual(chrome.cdp_log[-2:], ["Input.dispatchKeyEvent"] * 2)
        before = len(chrome.cdp_log)
        for bad in ("Enter", "Delete", "escape", "", None, "Tab"):
            with self.assertRaises(dr.DriverError):
                driver.key(bad)
        self.assertEqual(len(chrome.cdp_log), before)

    def test_order_tabs(self):
        site, chrome, driver = build(MockBrowser(details={"9300001": detail("Dec 30, 2026, 10:05 AM"), "9300002": detail()}))
        list_calls = len(chrome.cdp_log)
        driver.open_order_tab("/order/9300001")
        self.assertIn(("PUT", "/json/new?" + ORIGIN + "/order/9300001"), chrome.http_log)
        self.assertIn("Created At", driver.order_snapshot())
        with self.assertRaises(dr.DriverError):
            driver.open_order_tab("/order/9300002")                                        # one at a time
        driver.close_order_tab()
        self.assertIn(("GET", "/json/close/ORDER1"), chrome.http_log)
        self.assertTrue(chrome.conns[-1].closed)
        driver.close_order_tab()                                                           # closing again is harmless
        with self.assertRaises(dr.DriverError):
            driver.order_snapshot()
        driver.open_order_tab("/order/9300002")
        driver.close_order_tab()
        self.assertEqual(site.target, ("New", 1))                                          # the list tab never moved

    def test_bad_order_paths_never_reach_the_browser(self):
        site, chrome, driver = build()
        before = list(chrome.http_log)
        for bad in ("/order/123", "/order/12345678", "/order/9300001/delete", "/hold", "order/9300001", "", None, "https://x.test/order/9300001",
                    "/order/9300001?x=1", "../order/9300001"):
            with self.subTest(path=bad):
                with self.assertRaises(dr.DriverError):
                    driver.open_order_tab(bad)
        self.assertEqual(chrome.http_log, before)
        endpoint = dr.ChromeEndpoint("127.0.0.1", 9222, http_call=chrome.http)
        for url in (ORIGIN + "/hold", "https://x.test/other", ORIGIN + "/order/9300001/x", "javascript:alert(1)"):
            with self.assertRaises(dr.DriverError):
                endpoint.new_tab(url)
        for bad in ("../x", "a b", "", None, "ORDER1/../LIST1"):
            with self.assertRaises(dr.DriverError):
                endpoint.close_tab(bad)

    def test_an_order_tab_with_an_unusable_debugger_address_is_closed_again(self):
        site, chrome, driver = build()
        orig = chrome.http

        def http(method, path):
            status, body = orig(method, path)
            if method == "PUT":
                tab = json.loads(body)
                tab["webSocketDebuggerUrl"] = "ws://10.0.0.9:9222/devtools/page/ORDER1"
                return status, json.dumps(tab)
            return status, body
        driver.endpoint._http = http
        with self.assertRaises(dr.DriverError):
            driver.open_order_tab("/order/9300001")
        self.assertIn(("GET", "/json/close/ORDER1"), chrome.http_log)


# =============================================================================== the whole stack on the fake browser
class FullStack(unittest.TestCase):
    def check_clean(self, chrome):
        p = chrome.page
        self.assertEqual((p.pressed_forbidden, p.pressed_other, p.decoy_clicked, p.disabled_clicked), ([], [], [], []))
        self.assertTrue(set(chrome.cdp_log) <= dr.ALLOWED_CDP)

    def test_the_baseline_through_the_driver_equals_the_direct_baseline(self):
        direct = rd.OMReader(MockBrowser(), Clock(), lambda s: None, delay=0, poll_delay=0)
        plain = cap.build_baseline_from_passes(*direct.read_two_passes(), "2026-12-30T09:55:00")
        for kw in ({}, {"load_polls": 2}, {"load_polls": 3, "stale": True}):
            with self.subTest(mode=kw):
                _, chrome, _, _, reader = stack(**kw)
                got = cap.build_baseline_from_passes(*reader.read_two_passes(), "2026-12-30T09:55:00")
                self.assertEqual((got["baseline_refs"], got["max_id"], got["queues"]), (plain["baseline_refs"], plain["max_id"], plain["queues"]))
                self.check_clean(chrome)
                self.assertTrue(all(c[0] in ("div", "a") for c in chrome.page.clicked))          # tabs and page links only

    def test_a_source_filtered_snapshot_through_the_driver(self):
        site, wr, _ = filter_site(n_wr=60, load_polls=2, stale=True)
        _, chrome, driver, _, reader = stack(site)
        snap = reader.snapshot_for(2, apply_source="WITHOUT REPLACEMENT")
        self.assertEqual((snap["om_source_filter"], snap["new_count"]), ("WITHOUT REPLACEMENT", 60))
        self.assertEqual(sorted(o["id"] for o in snap["orders"]), sorted(wr))
        self.assertIsNone(site.filter)
        self.check_clean(chrome)
        descs = chrome.page.clicked
        self.assertIn(("button", "Filter", ""), descs)
        self.assertIn(("button", "", "Apply Filter"), descs)
        self.assertIn(("span", "Clear All", ""), descs)
        plan = s2.plan(snap, "flag_or_country_and_source", now=datetime.fromisoformat(snap["captured_at"]) + timedelta(seconds=30))
        self.assertEqual((plan["status"], plan["moves_executed"]), ("OK", 0))

    def test_filter_failures_restore_the_view_through_the_driver(self):
        cases = {"apply did nothing": lambda s: setattr(s, "ignore_apply", True), "wrong option selected": lambda s: setattr(s, "select_wrong", True)}
        for name, setup in cases.items():
            with self.subTest(case=name):
                site, _, _ = filter_site()
                setup(site)
                _, chrome, _, _, reader = stack(site)
                with self.assertRaises(rd.ReaderError):
                    reader.apply_source_filter("AVASAM", "New")
                self.assertEqual((site.filter, site.panel, reader._filter), (None, False, None))
                self.check_clean(chrome)
        site, _, _ = filter_site()
        site.select_wrong = True
        _, chrome, _, _, reader = stack(site)
        with self.assertRaises(rd.ReaderError):
            reader.apply_source_filter("AVASAM", "New")
        self.assertNotIn(("button", "", "Apply Filter"), chrome.page.clicked)                  # Apply was never pressed

    def test_created_at_and_the_integration_through_the_driver(self):
        q = base_ids()
        q["New"] = q["New"] + ["9300001"]
        site = MockBrowser(queues=q, meta={"9300001": {"number": "FAKE-FAIRE-0001"}}, details={"9300001": detail("Dec 30, 2026, 10:05 AM")})
        _, chrome, driver, _, reader = stack(site)
        self.assertEqual(reader.read_created_at("9300001"), "2026-12-30T10:05:00")
        rep = it.sync_report(reader, [{"source": "FAIRE", "ref": "FAKE-FAIRE-0001"}])
        self.assertEqual((rep["sync"]["overall"], rep["sync"]["counts"]["SYNCED"]), ("READY", 1))
        self.check_clean(chrome)

    def test_a_sign_in_page_mid_run_stops_the_stack_with_no_further_clicks(self):
        site, chrome, driver, _, reader = stack()
        reader.read_queue("New")
        chrome.page.signed_out = True
        clicks = len(chrome.page.clicked)
        with self.assertRaises(rd.ReaderError):
            reader.read_queue("Hold")
        self.assertEqual(len(chrome.page.clicked), clicks)

    def test_the_driver_plugs_into_the_transport_as_a_real_driver(self):
        site, chrome, driver = build()
        transport = tr.OMTransport(driver, lambda s: None, poll_delay=0)
        self.assertIn("Showing", transport.open_list("/hold"))
        self.assertEqual(site.target[0], "Hold")


# =============================================================================== the WebSocket client
def server_frame(opcode, payload, fin=True, masked=False):
    first = (0x80 if fin else 0) | opcode
    n = len(payload)
    if n < 126:
        head = bytes([first, (0x80 if masked else 0) | n])
    elif n < 65536:
        head = bytes([first, (0x80 if masked else 0) | 126]) + struct.pack(">H", n)
    else:
        head = bytes([first, (0x80 if masked else 0) | 127]) + struct.pack(">Q", n)
    if masked:
        mask = b"\x01\x02\x03\x04"
        return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return head + payload


def read_client_frame(sock):
    def rn(n):
        d = b""
        while len(d) < n:
            d += sock.recv(n - len(d))
        return d
    b0, b1 = rn(2)
    n = b1 & 0x7F
    n = struct.unpack(">H", rn(2))[0] if n == 126 else struct.unpack(">Q", rn(8))[0] if n == 127 else n
    assert b1 & 0x80, "a client frame must be masked"
    mask = rn(4)
    return b0 & 0x0F, bytes(b ^ mask[i % 4] for i, b in enumerate(rn(n)))


class WebSocketClient(unittest.TestCase):
    def pair(self):
        a, b = socket.socketpair()
        a.settimeout(2)
        b.settimeout(2)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        return dr.WebSocket(a), b

    def test_the_accept_key_matches_the_rfc_example(self):
        self.assertEqual(dr.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_client_frames_are_masked_and_decode_for_every_length_class(self):
        ws, srv = self.pair()
        for text in ("hi", "x" * 200, "y" * 70000, "umläut ✖"):
            ws.send_text(text)
            op, payload = read_client_frame(srv)
            self.assertEqual((op, payload.decode("utf-8")), (1, text))

    def test_server_frames_of_every_length_class_and_fragments(self):
        ws, srv = self.pair()
        for text in ("hi", "x" * 200, "y" * 70000):
            threading.Thread(target=srv.sendall, args=(server_frame(1, text.encode()),)).start()
            self.assertEqual(ws.recv_text(), text)
        srv.sendall(server_frame(1, b"frag", fin=False) + server_frame(0, b"ment", fin=False) + server_frame(0, b"ed"))
        self.assertEqual(ws.recv_text(), "fragmented")
        srv.sendall(server_frame(1, b"masked", masked=True))
        self.assertEqual(ws.recv_text(), "masked")

    def test_a_ping_is_answered_with_a_pong_and_skipped(self):
        ws, srv = self.pair()
        srv.sendall(server_frame(9, b"abc") + server_frame(10, b"") + server_frame(1, b"after"))
        self.assertEqual(ws.recv_text(), "after")
        op, payload = read_client_frame(srv)
        self.assertEqual((op, payload), (10, b"abc"))

    def test_close_binary_extension_oversize_and_stray_frames_raise(self):
        for frame, why in ((server_frame(8, b""), "close"), (server_frame(2, b"\x00"), "binary"),
                           (bytes([0xC1, 1]) + b"x", "extension bits"), (server_frame(0, b"x"), "stray continuation"),
                           (bytes([0x81, 127]) + struct.pack(">Q", dr.MAX_MESSAGE + 1), "oversize"), (server_frame(1, b"\xff\xfe"), "bad utf-8")):
            with self.subTest(case=why):
                ws, srv = self.pair()
                srv.sendall(frame)
                with self.assertRaises(dr.DriverError):
                    ws.recv_text()

    def test_an_oversize_message_is_refused_from_its_header_without_reading_the_payload(self):
        class Feed:
            def __init__(self, data):
                self.data = data

            def recv(self, n):
                if not self.data:
                    raise AssertionError("the client tried to read a payload it should have refused")
                chunk, self.data = self.data[:n], self.data[n:]
                return chunk
        header = bytes([0x81, 127]) + struct.pack(">Q", dr.MAX_MESSAGE + 1)
        with self.assertRaises(dr.DriverError):
            dr.WebSocket(Feed(header)).recv_text()
        frag = server_frame(1, b"a" * 10, fin=False) + bytes([0x00, 127]) + struct.pack(">Q", dr.MAX_MESSAGE)
        with self.assertRaises(dr.DriverError):
            dr.WebSocket(Feed(frag)).recv_text()

    def test_a_silent_or_closed_peer_is_an_error_not_a_hang(self):
        ws, srv = self.pair()
        ws.sock.settimeout(0.05)
        with self.assertRaises(dr.DriverError):
            ws.recv_text()
        srv.close()
        with self.assertRaises(dr.DriverError):
            ws.recv_text()

    def test_the_handshake_is_verified(self):
        def run(reply):
            a, b = socket.socketpair()
            a.settimeout(2)
            b.settimeout(2)
            self.addCleanup(a.close)
            self.addCleanup(b.close)

            def server():
                data = b""
                while b"\r\n\r\n" not in data:
                    data += b.recv(4096)
                key = re.search(rb"Sec-WebSocket-Key: (\S+)", data).group(1).decode()
                b.sendall(reply(key).encode("ascii"))
            threading.Thread(target=server, daemon=True).start()
            return dr.WebSocket.connect("127.0.0.1", 9222, "/devtools/page/abc", sock=a)
        ok = run(lambda k: "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % dr.accept_key(k))
        self.assertIsInstance(ok, dr.WebSocket)
        for name, reply in (("403 even with a correct accept", lambda k: "HTTP/1.1 403 Forbidden\r\nSec-WebSocket-Accept: %s\r\n\r\n" % dr.accept_key(k)),
                            ("wrong accept", lambda k: "HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: AAAA\r\n\r\n"),
                            ("no accept", lambda k: "HTTP/1.1 101 Switching Protocols\r\n\r\n"),
                            ("not 101", lambda k: "HTTP/1.1 403 Forbidden\r\n\r\n")):
            with self.subTest(case=name):
                with self.assertRaises(dr.DriverError):
                    run(reply)

    def test_only_a_devtools_page_endpoint_can_be_opened(self):
        for path in ("/", "/devtools/browser/abc", "/devtools/page/", "/devtools/page/a/b", "/json", "/devtools/page/a b", "", None):
            with self.subTest(path=path):
                with self.assertRaises(dr.DriverError):
                    dr.WebSocket.connect("127.0.0.1", 9222, path, sock=object())


class LoopbackServer(unittest.TestCase):
    """The real socket code against a stub listening on 127.0.0.1 (a localhost stub, never the OM)."""

    def serve(self, handler):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        srv.settimeout(5)
        self.addCleanup(srv.close)
        threading.Thread(target=handler, args=(srv,), daemon=True).start()
        return srv.getsockname()[1]

    def test_websocket_round_trip_over_a_real_loopback_socket(self):
        def handler(srv):
            conn, _ = srv.accept()
            conn.settimeout(5)
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(4096)
            key = re.search(rb"Sec-WebSocket-Key: (\S+)", data).group(1).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n"
                          % dr.accept_key(key)).encode())
            op, payload = read_client_frame(conn)
            conn.sendall(server_frame(1, json.dumps({"id": json.loads(payload)["id"], "result": {"echo": json.loads(payload)["method"]}}).encode()))
            conn.close()
        port = self.serve(handler)
        ws = dr.WebSocket.connect("127.0.0.1", port, "/devtools/page/abc", timeout=5)
        reply = dr.CDPSession(ws).call("DOM.getDocument", {"depth": 0})
        self.assertEqual(reply, {"echo": "DOM.getDocument"})
        ws.close()

    def test_http_tab_endpoints_over_a_real_loopback_socket(self):
        seen = []

        def handler(srv):
            for _ in range(3):
                conn, _ = srv.accept()
                conn.settimeout(5)
                data = conn.recv(8192).decode()
                line = data.split("\r\n")[0]
                seen.append(line)
                if line.startswith("GET /json "):
                    body = json.dumps([{"id": "T1", "type": "page", "url": ORIGIN + "/", "webSocketDebuggerUrl": "ws://127.0.0.1:1/devtools/page/T1"},
                                       {"id": "S1", "type": "service_worker", "url": "x"}])
                elif line.startswith("PUT /json/new?"):
                    body = json.dumps({"id": "T2"})
                else:
                    body = "Target is closing"
                conn.sendall(("HTTP/1.1 200 OK\r\nContent-Length: %d\r\nContent-Type: text/plain\r\n\r\n%s" % (len(body), body)).encode())
                conn.close()
        port = self.serve(handler)
        ep = dr.ChromeEndpoint("127.0.0.1", port)
        self.assertEqual([t["id"] for t in ep.tabs()], ["T1"])                                 # only real pages
        self.assertEqual(ep.new_tab(ORIGIN + "/order/9300001")["id"], "T2")
        ep.close_tab("T2")
        self.assertEqual([s.split(" HTTP")[0] for s in seen], ["GET /json", "PUT /json/new?" + ORIGIN + "/order/9300001", "GET /json/close/T2"])

    def test_an_unreachable_port_is_a_driver_error(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        with self.assertRaises(dr.DriverError):
            dr.ChromeEndpoint("127.0.0.1", port).tabs()
        with self.assertRaises(dr.DriverError):
            dr.WebSocket.connect("127.0.0.1", port, "/devtools/page/abc", timeout=1)


class Module(unittest.TestCase):
    def test_source_has_no_automation_library_no_script_evaluation_and_no_page_navigation(self):
        with open(os.path.join(HERE, "..", "workflows", "om_driver.py"), encoding="utf-8") as fh:
            src = fh.read()
        for banned in ("selenium", "playwright", "import requests", "urllib", "subprocess", "webbrowser", "smtplib", "password",
                       "Page.navigate", "Page.reload", "Runtime.", "Network.", "Fetch.", "Browser.", "Target.", "Storage.", "Emulation.",
                       "DOM.setOuterHTML", "DOM.removeNode", "DOM.setAttributeValue", "DOM.setNodeValue", "Input.insertText", "Input.dispatchTouchEvent",
                       "eval(", "exec(", "execute_script", "evaluate", "os.remove", ".navigate", "fetch("):
            self.assertNotIn(banned, src)
        self.assertNotRegex(src, r"\bopen\(")
        methods = set(re.findall(r'"((?:DOM|Input|Accessibility)\.[A-Za-z]+)"', src))
        self.assertEqual(methods, set(dr.ALLOWED_CDP) | set(dr.MOVE_CDP))                       # the seven, plus the two Move-only ones
        self.assertEqual(set(dr.MOVE_CDP), {"DOM.focus", "Accessibility.getPartialAXTree"})
        self.assertEqual(len(dr.ALLOWED_CDP), 7)                                                # the reader's own set is unchanged

    def test_the_driver_exposes_exactly_the_six_primitives_plus_close(self):
        public = {n for n in dir(dr.OMBrowserDriver) if not n.startswith("_")}
        self.assertEqual(public, {"snapshot", "click", "key", "open_order_tab", "order_snapshot", "close_order_tab", "close"})
        for bad in ("navigate", "goto", "evaluate", "execute_script", "type", "fill", "submit", "post"):
            self.assertFalse(hasattr(dr.OMBrowserDriver, bad), bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
