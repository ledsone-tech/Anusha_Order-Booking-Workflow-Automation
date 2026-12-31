"""OMMoveDriver + hold_move.execute against a FAKE Chrome (no real browser, no network). Live use stays disabled."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "workflows"))
import hold_move as hm  # noqa: E402
import om_driver as dr  # noqa: E402
import om_transport as tr  # noqa: E402
import step02_plan as s2  # noqa: E402
import step05_plan as s5  # noqa: E402
from test_step0z_driver import FakeConn, ORIGIN, ser  # noqa: E402

ENV = {"OM_READER_LIVE": "1", "OM_MOVE_LIVE": "1"}
DEST = ["Inprogress", "Hold", "Dispatched"]


class MovePage:
    """A list page with rows, a toolbar Move button, and the Move dialog. `faults` break one behaviour at a time."""

    def __init__(self, refs, faults=()):
        self.rows = [{"ref": r, "n": int(r), "checked": False, "queue": "New"} for r in refs]          # identity = internal id
        self.faults = set(faults)
        self.dialog, self.dest, self.focused = False, 0, None
        self.confirms, self.html, self.tree, self.nodes, self.rev, self.down = 0, "", None, {}, {}, None
        if "preselected" in self.faults:
            self.rows[0]["checked"] = True

    # ----- rendering
    def render(self):
        n = sum(r["checked"] for r in self.rows)
        rows = "".join("<li class='row list'><input type='checkbox'><a class='small' href='/order/%d'>ORD-%s</a><span>x</span></li>"
                       % (r["n"], r["ref"]) for r in self.rows if r["queue"] == "New")
        moves = "" if "no_move_button" in self.faults else "<button title='Move'></button>"
        if "two_move_buttons" in self.faults:
            moves += "<button>Move</button>"
        dialog = ""
        if self.dialog:
            dialog = ("<div class='modal'><span>%d Selected</span><h2>Are you sure ?</h2><select>%s</select>"
                      "<button>Cancel</button><button>Move</button></div>"
                      % (2 if "dialog_count" in self.faults else n, "".join("<option>%s</option>" % d for d in DEST)))
        return ("<html><body><div class='toolbar'><span>Selected %d</span>%s<button>More</button></div>"
                "<ul class='list-group'>%s</ul>%s</body></html>" % (n, moves, rows, dialog))

    # ----- protocol
    def handle(self, method, p):
        if method == "DOM.getDocument":
            self.html = self.render()
            self.tree = tr.parse_tree(self.html)
            nodes = list(tr._all_nodes(self.tree))
            self.nodes = {i + 2: x for i, x in enumerate(nodes)}
            self.rev = {id(x): i for i, x in self.nodes.items()}
            return {"root": {"nodeId": 1}}
        if method == "DOM.querySelectorAll":
            if p["selector"] == "html":
                return {"nodeIds": [i for i, x in self.nodes.items() if x.tag == "html"]}
            return {"nodeIds": [self.rev[id(x)] for x in tr.find(self.tree, tr.Target(p["selector"]))]}
        if method == "DOM.getOuterHTML":
            x = self.nodes[p["nodeId"]]
            return {"outerHTML": self.html if x.tag == "html" else ser(x)}
        if method == "DOM.scrollIntoViewIfNeeded":
            self.nodes[p["nodeId"]]
            return {}
        if method == "DOM.getBoxModel":
            i = p["nodeId"]
            x, y = 20 + (i % 40) * 24, 20 + (i // 40) * 24
            return {"model": {"content": [x, y, x + 20, y, x + 20, y + 20, x, y + 20]}}
        if method == "DOM.focus":
            self.focused = self.nodes[p["nodeId"]]
            return {}
        if method == "Accessibility.getPartialAXTree":
            assert p["fetchRelatives"] is False
            x = self.nodes[p["nodeId"]]
            if x.tag == "input":
                row = self.row_of(x)
                return {"nodes": [{"role": {"value": "checkbox"}, "properties": [{"name": "checked", "value": {"value": row["checked"]}}]}]}
            return {"nodes": [{"role": {"value": "combobox"}, "value": {"value": DEST[self.dest]}}]}
        if method == "Input.dispatchMouseEvent":
            if p["type"] == "mousePressed":
                self.down = (p["x"], p["y"])
            elif p["type"] == "mouseReleased" and self.down == (p["x"], p["y"]):
                self.react(self.nodes[int((p["y"] - 20) // 24) * 40 + int((p["x"] - 20) // 24)])
            return {}
        if method == "Input.dispatchKeyEvent":
            if p["type"] == "keyDown" and p["key"] == "Escape":
                self.dialog = False
            if p["type"] == "keyDown" and p["key"] == "ArrowDown" and self.focused is not None and "dest_stuck" not in self.faults:
                self.dest = min(self.dest + 1, len(DEST) - 1)
            return {}
        raise AssertionError("the driver sent a method it must not: %s" % method)

    def row_of(self, box):
        href = next(c.attrs["href"] for c in box.parent.children if c.tag == "a")
        return next(r for r in self.rows if "/order/%d" % r["n"] == href)

    def react(self, node):
        if node.tag == "input":
            row = self.row_of(node)
            if "checkbox_selects_other" in self.faults and len(self.rows) > 1:
                row = next(r for r in self.rows if r is not row)
            row["checked"] = not row["checked"]
        elif node.tag == "button" and node.attrs.get("title") == "Move":
            self.dialog, self.dest = True, 0
        elif node.tag == "button" and node.text() == "Move" and self.dialog:
            self.confirms += 1
            if "confirm_noop" not in self.faults:
                for r in self.rows:
                    if r["checked"]:
                        r["queue"] = "Hold"
                        r["checked"] = False
            self.dialog = False
        elif node.tag == "button" and node.text() == "Cancel":
            self.dialog = False
        else:
            raise AssertionError("unexpected click on %s %r" % (node.tag, node.text()))


def build(refs=("9300001",), faults=(), env=ENV, allow_live=True):
    page = MovePage(refs, faults)
    log = []
    tabs = [{"id": "L1", "type": "page", "url": ORIGIN + "/", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/L1"}]

    def http(method, path):
        return (200, json.dumps(tabs)) if (method, path) == ("GET", "/json") else (404, "")

    endpoint = dr.ChromeEndpoint("127.0.0.1", 9222, http_call=http)
    rows_fn = lambda: [{"ref": r["ref"], "status": "Hold" if r["queue"] == "Hold" else "New", "source": "AVASAM"} for r in page.rows]  # noqa: E731
    driver = dr.OMMoveDriver(endpoint, ORIGIN, lambda h, pt, path: FakeConn(page.handle, log), allow_live=allow_live, env=env,
                             fresh_rows_fn=rows_fn)
    return page, log, driver


def plan5(refs):
    orders = [{"ref": r, "source": "AVASAM", "status": "New", "country": "UK", "created_at": "2026-12-30T10:05:00"} for r in refs]
    return orders, s5.plan({"page_state": "queue", "queue_count": len(orders), "orders": orders, "captured_at": "2026-12-30T10:29:30",
                            "activation": {"activated_at": "2026-12-30T10:00:00", "baseline_refs": ["MOCK-OLD"], "handled_refs": []},
                            "uploaded_refs": list(refs)}, __import__("datetime").datetime(2026, 12, 30, 10, 30, 0))


def run(page_refs=("9300001",), faults=(), dry_run=False):
    page, log, driver = build(page_refs, faults)
    orders, plan = plan5(["9300001"])
    fresh = [{"ref": "9300001", "source": "AVASAM", "status": "New", "country": "UK"}]
    approval = hm.approval_for(["9300001"])
    return page, log, driver, lambda: hm.execute(5, plan, fresh, ["AVASAM"], ["AVASAM"], driver, dry_run=dry_run, allow_live=True,
                                                 env={hm.LIVE_ENV: "1"}, approval=approval)


class Gate(unittest.TestCase):
    def test_off_unless_allow_live_and_both_environment_variables(self):
        for kw in ({"allow_live": False, "env": ENV}, {"allow_live": True, "env": {"OM_READER_LIVE": "1"}},
                   {"allow_live": True, "env": {"OM_MOVE_LIVE": "1"}}, {"allow_live": 1, "env": ENV}, {"allow_live": True, "env": {}}):
            with self.subTest(kw=kw):
                with self.assertRaises(dr.DriverError):
                    build(**kw)

    def test_the_move_only_protocol_surface_is_refused_to_every_other_session(self):
        for method, params in (("DOM.focus", {"nodeId": 3}), ("Accessibility.getPartialAXTree", {"nodeId": 3, "fetchRelatives": False}),
                               ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "ArrowDown", "code": "ArrowDown", "windowsVirtualKeyCode": 40}),
                               ("DOM.querySelectorAll", {"nodeId": 1, "selector": "select"}),
                               ("DOM.querySelectorAll", {"nodeId": 1, "selector": dr.ROW_CHECKBOX_CSS})):
            with self.subTest(method=method):
                with self.assertRaises(dr.DriverError):
                    dr._validate(method, params)
                dr._validate(method, params, allow_move=True)

    def test_even_a_move_session_refuses_anything_beyond_its_exact_surface(self):
        for method, params in (("Accessibility.getPartialAXTree", {"nodeId": 3, "fetchRelatives": True}),
                               ("Accessibility.getPartialAXTree", {"nodeId": 3}),
                               ("Accessibility.getFullAXTree", {}), ("DOM.focus", {"nodeId": True}), ("Runtime.evaluate", {}),
                               ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}),
                               ("Input.dispatchKeyEvent", {"type": "keyDown", "key": "ArrowDown", "code": "ArrowDown", "windowsVirtualKeyCode": 38}),
                               ("DOM.querySelectorAll", {"nodeId": 1, "selector": "input"})):
            with self.subTest(method=method, params=params):
                with self.assertRaises(dr.DriverError):
                    dr._validate(method, params, allow_move=True)


class Flow(unittest.TestCase):
    def test_dry_run_through_the_real_driver_presses_nothing(self):
        page, log, driver, go = run(dry_run=True)
        before = len(log)
        self.assertEqual(go()["status"], "VERIFIED_DRY_RUN")
        self.assertEqual((len(log), page.confirms), (before, 0))

    def test_happy_path_selects_one_sets_hold_reads_it_back_confirms_once_and_verifies(self):
        page, log, driver, go = run()
        self.assertEqual(page.dest, 0)                                          # the OM default is Inprogress, not Hold
        r = go()
        self.assertEqual((r["status"], r["moved"], r["verified"]), ("MOVED", ["9300001"], ["9300001"]))
        self.assertEqual((page.confirms, page.rows[0]["queue"]), (1, "Hold"))
        self.assertIn("DOM.focus", log)
        self.assertEqual(log.count("Input.dispatchKeyEvent"), 2)                # one ArrowDown: down and up

    def test_every_pre_confirm_fault_stops_without_confirming_and_cleans_up(self):
        for fault, refs in (("checkbox_selects_other", ("9300001", "9300002")), ("preselected", ("9300001", "9300002")),
                            ("dest_stuck", ("9300001",)), ("dialog_count", ("9300001",)), ("no_move_button", ("9300001",)),
                            ("two_move_buttons", ("9300001",))):
            with self.subTest(fault):
                page, log, driver, go = run(refs, (fault,))
                with self.assertRaises(Exception) as ctx:
                    go()
                self.assertIsInstance(ctx.exception, (hm.MoveRefused, dr.DriverError))
                self.assertEqual(page.confirms, 0)
                self.assertEqual([r["queue"] for r in page.rows], ["New"] * len(refs))
                if fault in ("dest_stuck", "dialog_count", "no_move_button", "two_move_buttons"):
                    self.assertFalse(any(r["checked"] for r in page.rows))      # cleanup ran: nothing left selected
                    self.assertFalse(page.dialog)                               # and the dialog is closed

    def test_a_confirm_with_no_effect_is_a_failure_pressed_once_and_never_retried(self):
        page, log, driver, go = run(faults=("confirm_noop",))
        with self.assertRaises(hm.MoveRefused) as ctx:
            go()
        self.assertIn("no retry", str(ctx.exception))
        self.assertEqual(page.confirms, 1)

    def test_a_row_that_is_not_unique_is_never_selected(self):
        page, log, driver = build(("9300001", "9300001"))
        with self.assertRaises(dr.DriverError):
            driver.select_order("9300001")
        self.assertFalse(any(r["checked"] for r in page.rows))

    def test_nothing_is_added_to_an_existing_selection(self):
        page, log, driver = build(("9300001", "9300002"), ("preselected",))
        with self.assertRaises(dr.DriverError):
            driver.select_order("9300002")
        self.assertEqual([r["checked"] for r in page.rows], [True, False])        # untouched

    def test_a_dropdown_already_past_hold_is_refused_not_wrapped_around(self):
        page, log, driver = build()
        driver.select_order("9300001")
        driver.open_move_dialog()
        page.dest = 2                                                           # Dispatched
        with self.assertRaises(dr.DriverError):
            driver.set_destination("Hold")
        self.assertEqual((page.dest, "DOM.focus" in log), (2, False))

    def test_the_destination_is_only_ever_hold(self):
        page, log, driver = build()
        driver.select_order("9300001")
        driver.open_move_dialog()
        for bad in ("Dispatched", "Inprogress", "hold", None):
            with self.assertRaises(dr.DriverError):
                driver.set_destination(bad)
        self.assertEqual(page.dest, 0)

    def test_confirm_refuses_unless_the_dialog_still_reads_one_selected_and_hold(self):
        page, log, driver = build()
        driver.select_order("9300001")
        driver.open_move_dialog()
        with self.assertRaises(dr.DriverError):                                  # destination is still Inprogress
            driver.confirm()
        self.assertEqual(page.confirms, 0)

    def test_the_read_back_must_be_set_and_must_be_a_function(self):
        page, log, driver = build()
        driver._fresh_rows_fn = None
        with self.assertRaises(dr.DriverError):
            driver.fresh_rows()
        with self.assertRaises(dr.DriverError):
            driver.set_readback("rows")
        driver.set_readback(lambda: [{"ref": "9300001", "status": "Hold"}])
        self.assertEqual(driver.fresh_rows()[0]["status"], "Hold")

    def test_real_mover_replaces_the_stub_only_through_the_gated_driver(self):
        with self.assertRaises(hm.MoveRefused):
            hm.OMMover()


if __name__ == "__main__":
    unittest.main()
