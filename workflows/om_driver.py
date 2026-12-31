"""Real OM browser driver: Chrome DevTools Protocol over LOOPBACK (built and tested locally; NEVER run by this project).

WHAT IT IS
The six primitives `om_transport.OMTransport` needs (snapshot, click, key, open_order_tab, order_snapshot,
close_order_tab), implemented against a Chrome that a PERSON launched with a remote-debugging port on this machine,
logged in to the OM, and left on a list page. It is pure standard library (socket + http.client): there is no browser
automation library, and no way to run a script in the page.

OFF BY DEFAULT, FAIL CLOSED
- It refuses to be built unless `allow_live=True` AND the environment variable OM_READER_LIVE is "1".
- It only talks to a loopback address (127.0.0.1, localhost, ::1); the OM itself is reached only by the browser.
- It attaches only to a tab whose address is on the configured origin, on one of the six verified list paths, with
  no sign-in page showing. Zero or several such tabs: refused.
- Exactly SEVEN protocol methods may ever be sent (ALLOWED_CDP). No page navigation, script evaluation, network access,
  storage, DOM editing or browser control is on the list, and every parameter is validated:
    DOM.getDocument, DOM.querySelectorAll (only a selector from the transport's closed set, or "html"),
    DOM.getOuterHTML, DOM.scrollIntoViewIfNeeded, DOM.getBoxModel,
    Input.dispatchMouseEvent (move / left press / left release, one click, inside the page),
    Input.dispatchKeyEvent (the Escape key only).
- To click, the driver re-reads the page, resolves the target itself with the transport's matcher (exactly one match,
  not disabled), maps it to the live element, re-checks that element's tag and text, scrolls it into view and clicks the
  centre of its box. Any mismatch (the page changed between two reads) raises DriverError and nothing is clicked.
- A new tab is opened ONLY for `<origin>/order/<7 digits>` (the browser's own endpoint for a new tab) and closed again.
  The list tab is never navigated, so its filters survive.
- It has no way to press Save Filter, Move, Delete or any other control: only targets from the transport's closed set can
  be resolved, and the transport already refuses everything else.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import socket
import struct
import sys

import om_reader as rd
import om_transport as tr

LIVE_ENV = "OM_READER_LIVE"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 16 * 1024 * 1024
ALLOWED_CDP = frozenset(["DOM.getDocument", "DOM.querySelectorAll", "DOM.getOuterHTML", "DOM.scrollIntoViewIfNeeded",
                         "DOM.getBoxModel", "Input.dispatchMouseEvent", "Input.dispatchKeyEvent"])
ALLOWED_SELECTORS = frozenset(tr.ALLOWED_CSS | {"html"})
# Move -> Hold support (OMMoveDriver ONLY; OFF unless the session was built with allow_move). Three more read/focus methods,
# two more selectors and one more key. Nothing else is added: still no navigation, script evaluation or network access.
MOVE_ENV = "OM_MOVE_LIVE"
MOVE_CDP = frozenset(["DOM.focus", "Accessibility.getPartialAXTree"])
ROW_CHECKBOX_CSS = 'li.row.list input[type="checkbox"]'
SELECT_CSS = "select"
MOVE_SELECTORS = frozenset([ROW_CHECKBOX_CSS, SELECT_CSS])
DESTINATIONS = ["Inprogress", "Hold", "Dispatched"]     # the Move dialog's dropdown, in order (read 2026-12-31)
_ORIGIN = re.compile(r"https?://[A-Za-z0-9.-]+(?::\d+)?")
_URL = re.compile(r"(https?://[^/?#]+)(/[^?#]*)?")
_WS_URL = re.compile(r"ws://(127\.0\.0\.1|localhost|\[::1\]):(\d+)(/devtools/page/[A-Za-z0-9-]+)")
_TAB_ID = re.compile(r"[A-Za-z0-9-]+")


class DriverError(tr.TransportError):
    """The driver refused or could not do something. Nothing was clicked. Never retried."""


def _loopback(host):
    if host not in LOOPBACK:
        raise DriverError("only a loopback address may be used")


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")


# ----------------------------------------------------------------------------- a minimal WebSocket client
class WebSocket:
    """Client side of RFC 6455 for text messages. Plain ws:// to loopback only."""

    def __init__(self, sock):
        self.sock = sock

    @classmethod
    def connect(cls, host, port, path, timeout=10.0, sock=None):
        _loopback(host)
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise DriverError("invalid port")
        if not re.fullmatch(r"/devtools/page/[A-Za-z0-9-]+", path or ""):
            raise DriverError("only a DevTools page endpoint may be opened")
        if sock is None:
            try:
                sock = socket.create_connection((host.strip("[]"), port), timeout=timeout)
            except OSError:
                raise DriverError("cannot reach the browser's debugging port")
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key))
        try:
            sock.sendall(request.encode("ascii"))
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = sock.recv(4096)
                if not chunk or len(head) > 65536:
                    raise DriverError("the browser closed the connection during the handshake")
                head += chunk
        except OSError:
            raise DriverError("the handshake failed")
        text = head.split(b"\r\n\r\n")[0].decode("latin-1")
        if " 101 " not in text.split("\r\n")[0]:
            raise DriverError("the browser did not accept the WebSocket upgrade")
        match = re.search(r"(?im)^sec-websocket-accept:\s*(\S+)\s*$", text)
        if not match or match.group(1) != accept_key(key):
            raise DriverError("the handshake answer is wrong")
        ws = cls(sock)
        ws._pending = head.split(b"\r\n\r\n", 1)[1]
        return ws

    _pending = b""

    def _read(self, n):
        data = self._pending[:n]
        self._pending = self._pending[n:]
        try:
            while len(data) < n:
                chunk = self.sock.recv(n - len(data))
                if not chunk:
                    raise DriverError("the browser closed the connection")
                data += chunk
        except OSError:
            raise DriverError("the connection failed or timed out")
        return data

    def _send_frame(self, opcode, payload):
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        try:
            self.sock.sendall(header + mask + masked)
        except OSError:
            raise DriverError("the connection failed")

    def send_text(self, text):
        data = text.encode("utf-8")
        if len(data) > MAX_MESSAGE:
            raise DriverError("message too large")
        self._send_frame(0x1, data)

    def recv_text(self):
        message, started = b"", False
        while True:
            b0, b1 = self._read(2)
            fin, opcode = bool(b0 & 0x80), b0 & 0x0F
            if b0 & 0x70:
                raise DriverError("unsupported WebSocket extension")
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            if n > MAX_MESSAGE or len(message) + n > MAX_MESSAGE:
                raise DriverError("message too large")
            masked = bool(b1 & 0x80)
            mask = self._read(4) if masked else b""
            payload = self._read(n)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise DriverError("the browser closed the connection")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            if opcode == 0x2:
                raise DriverError("binary messages are not expected")
            if opcode == 0x1:
                message, started = payload, True
            elif opcode == 0x0 and started:
                message += payload
            else:
                raise DriverError("unexpected WebSocket frame")
            if fin:
                try:
                    return message.decode("utf-8")
                except UnicodeDecodeError:
                    raise DriverError("the message is not valid text")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


# ----------------------------------------------------------------------------- a whitelisted DevTools session
def _num(v, lo=0, hi=20000):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _key_ok(params, allow_move):
    base = {"type", "key", "code", "windowsVirtualKeyCode"}
    if not (params.get("type") in ("keyDown", "keyUp") and set(params) <= base):
        return False
    if params.get("key") == "Escape":
        return params.get("code") == "Escape" and params.get("windowsVirtualKeyCode") == 27
    return bool(allow_move) and params.get("key") == "ArrowDown" and params.get("code") == "ArrowDown" and params.get("windowsVirtualKeyCode") == 40


def _validate(method, params, allow_move=False):
    if method not in ALLOWED_CDP and not (allow_move and method in MOVE_CDP):
        raise DriverError("protocol method not allowed")
    nid_ok = isinstance(params.get("nodeId"), int) and not isinstance(params.get("nodeId"), bool)
    if method == "DOM.getDocument":
        ok = set(params) <= {"depth"} and params.get("depth", 0) == 0
    elif method == "DOM.querySelectorAll":
        ok = (set(params) == {"nodeId", "selector"} and isinstance(params["nodeId"], int)
              and (params["selector"] in ALLOWED_SELECTORS or (allow_move and params["selector"] in MOVE_SELECTORS)))
    elif method in ("DOM.getOuterHTML", "DOM.scrollIntoViewIfNeeded", "DOM.getBoxModel", "DOM.focus"):
        ok = set(params) == {"nodeId"} and nid_ok
    elif method == "Accessibility.getPartialAXTree":
        ok = set(params) == {"nodeId", "fetchRelatives"} and nid_ok and params["fetchRelatives"] is False
    elif method == "Input.dispatchMouseEvent":
        ok = (set(params) <= {"type", "x", "y", "button", "clickCount"} and params.get("type") in ("mouseMoved", "mousePressed", "mouseReleased")
              and _num(params.get("x")) and _num(params.get("y")) and params.get("button", "none") in ("none", "left")
              and params.get("clickCount", 0) in (0, 1) and (params.get("type") == "mouseMoved" or (params.get("button") == "left" and params.get("clickCount") == 1)))
    else:                                                          # Input.dispatchKeyEvent: Escape (and ArrowDown for moves)
        ok = _key_ok(params, allow_move)
    if not ok:
        raise DriverError("protocol parameters not allowed")


class CDPSession:
    def __init__(self, ws, max_messages=500, allow_move=False):
        self.ws, self.max_messages, self._id, self.allow_move = ws, max_messages, 0, allow_move

    def call(self, method, params=None):
        params = {} if params is None else params
        _validate(method, params, self.allow_move)
        self._id += 1
        self.ws.send_text(json.dumps({"id": self._id, "method": method, "params": params}))
        for _ in range(self.max_messages):                         # events and stale replies are skipped
            try:
                reply = json.loads(self.ws.recv_text())
            except ValueError:
                raise DriverError("the browser sent something that is not JSON")
            if isinstance(reply, dict) and reply.get("id") == self._id:
                if "error" in reply:
                    raise DriverError("the browser refused: %s" % str(reply["error"].get("message", ""))[:60])
                return reply.get("result", {})
        raise DriverError("no answer from the browser")


# ----------------------------------------------------------------------------- the browser's own tab endpoints (HTTP)
class ChromeEndpoint:
    def __init__(self, host, port, http_call=None):
        _loopback(host)
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise DriverError("invalid port")
        self.host, self.port = host, port
        self._http = http_call or self._real_http

    def _real_http(self, method, path):
        try:
            conn = http.client.HTTPConnection(self.host.strip("[]"), self.port, timeout=10)
            conn.request(method, path)
            resp = conn.getresponse()
            body = resp.read(MAX_MESSAGE).decode("utf-8", "replace")
            conn.close()
            return resp.status, body
        except (OSError, http.client.HTTPException):
            raise DriverError("cannot reach the browser's debugging port")

    def _json(self, method, path):
        status, body = self._http(method, path)
        if status != 200:
            raise DriverError("the browser answered %s" % status)
        try:
            return json.loads(body)
        except ValueError:
            raise DriverError("the browser sent something that is not JSON")

    def tabs(self):
        data = self._json("GET", "/json")
        if not isinstance(data, list):
            raise DriverError("unexpected tab list")
        return [t for t in data if isinstance(t, dict) and t.get("type") == "page"]

    def new_tab(self, url):
        if not re.fullmatch(_ORIGIN.pattern + r"/order/\d{7}", url):
            raise DriverError("a new tab may only open an order detail page")
        tab = self._json("PUT", "/json/new?" + url)
        if not isinstance(tab, dict) or not isinstance(tab.get("id"), str):
            raise DriverError("unexpected new-tab answer")
        return tab

    def close_tab(self, tab_id):
        if not isinstance(tab_id, str) or not _TAB_ID.fullmatch(tab_id):
            raise DriverError("invalid tab id")
        status, _ = self._http("GET", "/json/close/" + tab_id)
        if status != 200:
            raise DriverError("the tab could not be closed")


def _live_gate(allow_live, env):
    if allow_live is not True or (os.environ if env is None else env).get(LIVE_ENV) != "1":
        raise DriverError("live use is off: it needs allow_live=True and %s=1, set by a person" % LIVE_ENV)


# ----------------------------------------------------------------------------- the driver
class OMBrowserDriver:
    """The six primitives. `ws_factory(host, port, path)` returns an object with send_text / recv_text / close."""

    def __init__(self, endpoint, origin, ws_factory, allow_live=False, env=None):
        _live_gate(allow_live, env)
        if not isinstance(origin, str) or not _ORIGIN.fullmatch(origin):
            raise DriverError("invalid origin")
        self.endpoint, self.origin, self.ws_factory = endpoint, origin, ws_factory
        allowed_paths = {p for p in rd.QUEUE_PATHS.values() if p}
        mine = []
        for t in endpoint.tabs():
            m = _URL.fullmatch(t.get("url", "")) if isinstance(t.get("url"), str) else None
            if m and m.group(1) == origin and (m.group(2) or "/") in allowed_paths:
                mine.append(t)
        if len(mine) != 1:
            raise DriverError("expected exactly one OM list tab on %s, found %d" % (origin, len(mine)))
        self._list = self._session(self._open_ws(mine[0]))
        self._order = None                   # (tab id, session)
        first = self.snapshot()
        if not first or rd.looks_like_sign_in(first):
            raise DriverError("the list tab shows no list or a sign-in page")

    _ALLOW_MOVE = False

    def _session(self, ws):
        return CDPSession(ws, allow_move=self._ALLOW_MOVE)

    def _open_ws(self, tab):
        m = _WS_URL.fullmatch(tab.get("webSocketDebuggerUrl", "") if isinstance(tab.get("webSocketDebuggerUrl"), str) else "")
        if not m:
            raise DriverError("the tab has no usable DevTools address")
        return self.ws_factory(m.group(1).strip("[]"), int(m.group(2)), m.group(3))

    # ---------------------------------------------------------------- reading
    @staticmethod
    def _html(session):
        root = session.call("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        ids = session.call("DOM.querySelectorAll", {"nodeId": root, "selector": "html"}).get("nodeIds", [])
        if len(ids) != 1:
            raise DriverError("the document has no single html element")
        return root, session.call("DOM.getOuterHTML", {"nodeId": ids[0]}).get("outerHTML", "")

    def snapshot(self):
        return self._html(self._list)[1]

    # ---------------------------------------------------------------- clicking
    def click(self, target):
        """One click on a closed-set target. The OM re-renders its lists constantly (seen live 2026-12-31), so a node id can
        go stale between the reads that resolve the target. That is retried (up to 3 times) ONLY while no mouse event has
        been sent, with a fresh read every time; once the mouse has moved, any error is final."""
        for attempt in range(3):
            self._mouse_sent = False
            try:
                return self._click_once(target)
            except DriverError as e:
                if self._mouse_sent or attempt == 2 or not ("Could not find node" in str(e) or "changed between two reads" in str(e)):
                    raise

    def _click_once(self, target):
        if not isinstance(target, tr.Target) or target.css not in tr.ALLOWED_CSS or not tr.OMTransport._shape_ok(target):
            raise DriverError("not a target of the closed set")
        if any(word in (target.text or "").lower() for word in tr.FORBIDDEN_TEXT):
            raise DriverError("target text names a forbidden action")
        session = self._list
        root, html = self._html(session)
        if rd.looks_like_sign_in(html):
            raise DriverError("sign-in page: nothing is clicked")
        tree = tr.parse_tree(html)
        hits = tr.find_unique(tree, target)
        if len(hits) != 1 or tr._disabled(hits[0]):
            raise DriverError("the target is not a single enabled element")
        node = hits[0]
        if not target.css.startswith("div.listing-tap div.tap.") and any(word in (node.attrs.get("title") or "").lower() for word in tr.FORBIDDEN_TEXT):
            raise DriverError("the element's title names a forbidden action")      # (a queue tab's tooltip is prose, seen live 2026-12-31)
        self._press(session, root, tree, node, target.css, target.text)

    def _live_id(self, session, root, tree, node, css, text=None):
        """The live DevTools node id of `node` (found in the parsed snapshot), re-checked against the live element."""
        same_css = tr.find(tree, tr.Target(css))
        index = next(i for i, n in enumerate(same_css) if n is node)
        live = session.call("DOM.querySelectorAll", {"nodeId": root, "selector": css}).get("nodeIds", [])
        if len(live) != len(same_css):
            raise DriverError("the page changed between two reads")
        nid = live[index]
        outer = session.call("DOM.getOuterHTML", {"nodeId": nid}).get("outerHTML", "")
        top = [c for c in tr.parse_tree(outer).children]
        if len(top) != 1 or top[0].tag != node.tag or (text is not None and top[0].text() != text):
            raise DriverError("the live element is not the one the page snapshot showed")
        return nid

    def _press(self, session, root, tree, node, css, text):
        nid = self._live_id(session, root, tree, node, css, text)
        session.call("DOM.scrollIntoViewIfNeeded", {"nodeId": nid})
        quad = session.call("DOM.getBoxModel", {"nodeId": nid}).get("model", {}).get("content", [])
        if len(quad) != 8 or not all(_num(v, -20000, 20000) for v in quad):
            raise DriverError("the element has no usable box")
        xs, ys = quad[0::2], quad[1::2]
        if max(xs) - min(xs) <= 0 or max(ys) - min(ys) <= 0:
            raise DriverError("the element is not visible")
        x, y = sum(xs) / 4.0, sum(ys) / 4.0
        if not (_num(x) and _num(y)):
            raise DriverError("the element is outside the page")
        self._mouse_sent = True                                    # from here on nothing is retried
        session.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        session.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        session.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})

    def key(self, name):
        if name != "Escape":
            raise DriverError("only Escape may be pressed")
        for kind in ("keyDown", "keyUp"):
            self._list.call("Input.dispatchKeyEvent", {"type": kind, "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})

    # ---------------------------------------------------------------- order tabs
    def open_order_tab(self, path):
        if not isinstance(path, str) or not re.fullmatch(r"/order/\d{7}", path):
            raise DriverError("only an order detail path may be opened")
        if self._order is not None:
            raise DriverError("an order tab is already open")
        tab = self.endpoint.new_tab(self.origin + path)
        try:
            session = self._session(self._open_ws(tab))
        except DriverError:
            self.endpoint.close_tab(tab["id"])
            raise
        self._order = (tab["id"], session)

    def order_snapshot(self):
        if self._order is None:
            raise DriverError("no order tab is open")
        return self._html(self._order[1])[1]

    def close_order_tab(self):
        if self._order is None:
            return
        tab_id, session = self._order
        self._order = None
        try:
            getattr(session.ws, "close", lambda: None)()
        finally:
            self.endpoint.close_tab(tab_id)

    def close(self):
        self.close_order_tab()
        getattr(self._list.ws, "close", lambda: None)()


def connect(origin, port=9222, host="127.0.0.1", allow_live=False, env=None):
    """Attach to the person's Chrome. Refuses unless live use was switched on by a person; touches no socket before that."""
    _live_gate(allow_live, env)
    endpoint = ChromeEndpoint(host, port)
    return OMBrowserDriver(endpoint, origin, lambda h, p, path: WebSocket.connect(h, p, path), allow_live=allow_live, env=env)


# ----------------------------------------------------------------------------- Move -> Hold (LOCAL ONLY, never run live by this project)
class OMMoveDriver(OMBrowserDriver):
    """The on-screen primitives the guarded executor (`hold_move.execute`) needs: select ONE order's row checkbox, read the
    selection, open the Move dialog, SET the destination to Hold and read it back, confirm, cancel, clear.

    OFF BY DEFAULT: it needs allow_live=True AND OM_READER_LIVE=1 AND OM_MOVE_LIVE=1. Its own extra whitelist is exactly
    DOM.focus, Accessibility.getPartialAXTree (read-only, never with relatives), the ArrowDown key, and two more selectors
    (the row checkbox, `select`). Every element is resolved structurally from a fresh read and must be unique:
      row       `li.row.list` holding exactly one order link `/order/<7-digit internal id>`; the id is the order's identity (the
                same id the planners use), and it must appear on exactly one row of the page
      checkbox  the one `input[type=checkbox]` in that row
      Move      the one `button` whose text, title or aria-label is exactly "Move" (and no Move dialog is open)
      dialog    the one `select` whose options are exactly Inprogress / Hold / Dispatched, plus the nearest ancestor that
                holds exactly one "Cancel" and one "Move" button and a "<n> Selected" label
    UNVERIFIED AGAINST THE REAL OM: these structural assumptions and the select's keyboard behaviour were only exercised
    against a fake Chrome. Anything not unique or not as described raises DriverError and nothing is pressed.
    """
    _ALLOW_MOVE = True
    MAX_SELECTED = 5

    def __init__(self, endpoint, origin, ws_factory, allow_live=False, env=None, fresh_rows_fn=None, sleep=None):
        e = os.environ if env is None else env
        if allow_live is not True or e.get(MOVE_ENV) != "1":
            raise DriverError("live moves are off: need allow_live=True and %s=1, set by a person" % MOVE_ENV)
        self._fresh_rows_fn = fresh_rows_fn
        self._sleep = sleep or (lambda s: None)
        super().__init__(endpoint, origin, ws_factory, allow_live=allow_live, env=env)

    # ---------------------------------------------------------------- reading helpers
    def _read(self):
        root, html = self._html(self._list)
        if rd.looks_like_sign_in(html):
            raise DriverError("sign-in page: nothing is pressed")
        return root, tr.parse_tree(html)

    @staticmethod
    def _desc(node):
        return list(tr._all_nodes(node))

    @classmethod
    def _order_links(cls, row):
        return [n for n in cls._desc(row) if n.tag == "a" and re.fullmatch(r"/order/\d{7}", n.attrs.get("href", ""))]

    def _rows(self, tree):
        out = []
        for row in tr.find(tree, tr.Target("li.row.list")):
            links = self._order_links(row)
            boxes = [n for n in self._desc(row) if n.tag == "input" and n.attrs.get("type") == "checkbox"]
            if len(links) != 1 or len(boxes) != 1:
                raise DriverError("a row does not hold exactly one order link and one checkbox")
            out.append((links[0].attrs["href"].rsplit("/", 1)[1], row, boxes[0]))     # the INTERNAL id, as the planners use
        return out

    def _ax(self, session, nid):
        nodes = session.call("Accessibility.getPartialAXTree", {"nodeId": nid, "fetchRelatives": False}).get("nodes")
        if not isinstance(nodes, list) or not nodes or not isinstance(nodes[0], dict):
            raise DriverError("no accessibility information for the element")
        return nodes[0]

    @staticmethod
    def _checked(ax):
        for p in ax.get("properties") or []:
            if p.get("name") == "checked":
                v = (p.get("value") or {}).get("value")
                if v in (True, "true"):
                    return True
                if v in (False, "false"):
                    return False
        raise DriverError("the checkbox state could not be read")

    def _box_ids(self, session, root, tree, rows):
        boxes = tr.find(tree, tr.Target(ROW_CHECKBOX_CSS))
        live = session.call("DOM.querySelectorAll", {"nodeId": root, "selector": ROW_CHECKBOX_CSS}).get("nodeIds", [])
        if len(boxes) != len(rows) or len(live) != len(rows):
            raise DriverError("the page changed between two reads")
        return {id(b): nid for b, nid in zip(boxes, live)}

    def selected_orders(self):
        root, tree = self._read()
        rows = self._rows(tree)
        ids = self._box_ids(self._list, root, tree, rows)
        return [ref for ref, _, box in rows if self._checked(self._ax(self._list, ids[id(box)]))]

    # ---------------------------------------------------------------- selection
    def select_order(self, ref):
        if not isinstance(ref, str) or not re.fullmatch(r"\d{7}", ref):
            raise DriverError("an order is identified by its 7-digit internal id")
        if self.selected_orders():
            raise DriverError("something is already selected; nothing is added to it")
        root, tree = self._read()
        hits = [(r, row, box) for r, row, box in self._rows(tree) if r == ref]
        if len(hits) != 1:
            raise DriverError("expected exactly one row for the order, found %d" % len(hits))
        if tr._disabled(hits[0][2]):
            raise DriverError("the checkbox is disabled")
        self._press(self._list, root, tree, hits[0][2], ROW_CHECKBOX_CSS, None)

    def clear_selection(self):
        for _ in range(self.MAX_SELECTED):
            root, tree = self._read()
            rows = self._rows(tree)
            ids = self._box_ids(self._list, root, tree, rows)
            on = [(ref, box) for ref, _, box in rows if self._checked(self._ax(self._list, ids[id(box)]))]
            if not on:
                return
            self._press(self._list, root, tree, on[0][1], ROW_CHECKBOX_CSS, None)
        raise DriverError("the selection could not be cleared")

    # ---------------------------------------------------------------- the Move dialog
    def _dialog(self, tree):
        """(select node, dialog root, Move-confirm button) when the Move dialog is open, else None. Fails on ambiguity."""
        sels = [n for n in tr.find(tree, tr.Target(SELECT_CSS))
                if [o.text() for o in self._desc(n) if o.tag == "option"] == DESTINATIONS]
        if not sels:
            return None
        if len(sels) != 1:
            raise DriverError("more than one Move destination dropdown")
        n = sels[0].parent
        while n is not None:
            btns = [b for b in self._desc(n) if b.tag == "button"]
            move = [b for b in btns if b.text() == "Move"]
            cancel = [b for b in btns if b.text() == "Cancel"]
            if len(move) == 1 and len(cancel) == 1 and re.search(r"\d+\s+Selected", n.text()):
                return sels[0], n, move[0]
            n = n.parent
        raise DriverError("the Move dialog could not be identified")

    def open_move_dialog(self):
        root, tree = self._read()
        if self._dialog(tree) is not None:
            raise DriverError("a Move dialog is already open")
        cand = [b for b in tr.find(tree, tr.Target("button"))
                if "Move" in (b.text(), b.attrs.get("title"), b.attrs.get("aria-label"))]
        if len(cand) != 1 or tr._disabled(cand[0]):
            raise DriverError("expected exactly one enabled toolbar Move button, found %d" % len(cand))
        self._press(self._list, root, tree, cand[0], "button", None)
        for _ in range(5):
            self._sleep(0.5)
            _, tree = self._read()
            if self._dialog(tree) is not None:
                return
        raise DriverError("the Move dialog did not open")

    def read_dialog(self):
        _, tree = self._read()
        found = self._dialog(tree)
        if found is None:
            raise DriverError("no Move dialog is open")
        m = re.search(r"(\d+)\s+Selected", found[1].text())
        return {"selected_count": int(m.group(1)), "destination": self.read_destination()}

    def _select_id(self, root, tree, node):
        return self._live_id(self._list, root, tree, node, SELECT_CSS, None)

    def read_destination(self):
        root, tree = self._read()
        found = self._dialog(tree)
        if found is None:
            raise DriverError("no Move dialog is open")
        value = (self._ax(self._list, self._select_id(root, tree, found[0])).get("value") or {}).get("value")
        if value not in DESTINATIONS:
            raise DriverError("the destination could not be read")
        return value

    def set_destination(self, name):
        if name != "Hold":
            raise DriverError("only Hold may be set")
        root, tree = self._read()
        found = self._dialog(tree)
        if found is None:
            raise DriverError("no Move dialog is open")
        nid = self._select_id(root, tree, found[0])
        current = (self._ax(self._list, nid).get("value") or {}).get("value")
        if current not in DESTINATIONS:
            raise DriverError("the destination could not be read")
        steps = DESTINATIONS.index("Hold") - DESTINATIONS.index(current)
        if steps < 0:
            raise DriverError("the dropdown is already past Hold; nothing is changed")
        if steps:
            self._list.call("DOM.focus", {"nodeId": nid})
            for _ in range(steps):
                for kind in ("keyDown", "keyUp"):
                    self._list.call("Input.dispatchKeyEvent", {"type": kind, "key": "ArrowDown", "code": "ArrowDown",
                                                               "windowsVirtualKeyCode": 40})
        if self.read_destination() != "Hold":
            raise DriverError("the destination did not change to Hold")

    def confirm(self):
        """The ONE data-changing press. Re-reads the dialog first: exactly 1 selected, destination Hold, a unique button."""
        root, tree = self._read()
        found = self._dialog(tree)
        if found is None:
            raise DriverError("no Move dialog is open")
        m = re.search(r"(\d+)\s+Selected", found[1].text())
        if not m or int(m.group(1)) != 1:
            raise DriverError("the dialog does not show exactly 1 selected")
        if (self._ax(self._list, self._select_id(root, tree, found[0])).get("value") or {}).get("value") != "Hold":
            raise DriverError("the destination is not Hold; nothing is confirmed")
        if len(self.selected_orders()) != 1:
            raise DriverError("the selection is not exactly one order; nothing is confirmed")
        self._press(self._list, root, tree, found[2], "button", "Move")

    def cancel_dialog(self):
        self.key("Escape")
        _, tree = self._read()
        if self._dialog(tree) is not None:
            raise DriverError("the Move dialog is still open after Escape")

    def set_readback(self, fn):
        """The read-back function (a fresh read of the source queue and Hold). Must be set before any live press."""
        if not callable(fn):
            raise DriverError("the read-back must be a function")
        self._fresh_rows_fn = fn

    def fresh_rows(self):
        if self._fresh_rows_fn is None:
            raise DriverError("no read-back function was supplied")
        return self._fresh_rows_fn()


def main(argv):
    print("om_driver.py has no command line: it is a library, off by default (needs allow_live=True and %s=1 set by a person)." % LIVE_ENV)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
