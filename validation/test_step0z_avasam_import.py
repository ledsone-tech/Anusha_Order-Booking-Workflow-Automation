"""Local AVASAM import helpers (MOCK data only: MOCK- ids, example.test). Nothing here touches a network or the OM."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "workflows"))
import avasam_import as ai  # noqa: E402

NL = chr(10)
CT = '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def make_xlsx(path, rows, sheets=("Orders",), date_col=None, formula=False, merged=False):
    """A tiny valid .xlsx. rows: list of lists of str/int. Strings go inline."""
    def cell(r, c, v):
        ref = "%s%d" % (chr(65 + c), r + 1)
        if formula and r == 1 and c == 0:
            return '<c r="%s"><f>1+1</f><v>2</v></c>' % ref
        if isinstance(v, int):
            s = ' s="1"' if (date_col is not None and c == date_col and r > 0) else ""
            return '<c r="%s"%s><v>%d</v></c>' % (ref, s, v)
        return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, v)

    def sheet(rws):
        body = "".join('<row r="%d">%s</row>' % (r + 1, "".join(cell(r, c, v) for c, v in enumerate(row))) for r, row in enumerate(rws))
        mc = '<mergeCells count="1"><mergeCell ref="A1:B1"/></mergeCells>' if merged else ""
        return '<worksheet xmlns="%s"><sheetData>%s</sheetData>%s</worksheet>' % (M, body, mc)

    wb = ('<workbook xmlns="%s" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>%s</sheets></workbook>'
          % (M, "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (n, i + 1, i + 1) for i, n in enumerate(sheets))))
    rel = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>'
           % "".join('<Relationship Id="rId%d" Type="x" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1) for i in range(len(sheets))))
    styles = '<styleSheet xmlns="%s"><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>' % M
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rel)
        z.writestr("xl/styles.xml", styles)
        for i, _ in enumerate(sheets):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), sheet(rows))
    return path


ROWS = [["Order No", "Customer", "Qty"], ["MOCK-A1", "Jane Example", 2], ["MOCK-A2", "Joe Example", 1]]


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def p(self, n):
        return os.path.join(self.d, n)

    def test_inspect_shows_structure_and_never_a_data_value(self):
        info = ai.inspect_file(make_xlsx(self.p("a.xlsx"), ROWS))
        self.assertEqual((info["kind"], info["columns"], info["data_rows"]), ("xlsx", ["Order No", "Customer", "Qty"], 2))
        self.assertNotIn("MOCK-A1", json.dumps(info))
        self.assertNotIn("Jane", json.dumps(info))
        csvp = self.p("a.csv")
        with open(csvp, "w", encoding="utf-8") as fh:
            fh.write("Order No,Customer" + NL + "MOCK-A1,Jane Example" + NL)
        self.assertNotIn("Jane", json.dumps(ai.inspect_file(csvp)))

    def test_one_column_is_read_and_bad_files_fail_closed(self):
        x = make_xlsx(self.p("a.xlsx"), ROWS)
        self.assertEqual(ai.read_column(x, "Order No"), ["MOCK-A1", "MOCK-A2"])
        cases = ((x, "Nope"), (x, ""), (make_xlsx(self.p("d.xlsx"), [["Order No"], ["X"], ["X"]]), "Order No"),
                 (make_xlsx(self.p("h.xlsx"), [["A", "A"], ["1", "2"]]), "A"), (self.p("missing.xlsx"), "A"),
                 ("https://example.test/a.xlsx", "A"))
        for path, col in cases:
            with self.subTest(col=col, path=path):
                with self.assertRaises(ai.ImportError_):
                    ai.read_column(path, col)
        old = self.p("old.xls")
        with open(old, "w") as fh:
            fh.write("x")
        with self.assertRaises(ai.ImportError_):
            ai.read_column(old, "A")

    def test_several_sheets_need_a_named_sheet(self):
        x = make_xlsx(self.p("s.xlsx"), ROWS, sheets=("Orders", "Other"))
        with self.assertRaises(ai.ImportError_):
            ai.read_column(x, "Order No")
        self.assertEqual(ai.read_column(x, "Order No", sheet="Orders"), ["MOCK-A1", "MOCK-A2"])

    def test_conversion_is_exact_and_never_overwrites(self):
        x = make_xlsx(self.p("a.xlsx"), ROWS)
        info = ai.xlsx_to_csv(x, self.p("out.csv"))
        self.assertEqual((info["columns"], info["data_rows"]), (3, 2))
        with open(self.p("out.csv"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines(), ["Order No,Customer,Qty", "MOCK-A1,Jane Example,2", "MOCK-A2,Joe Example,1"])
        with self.assertRaises(ai.ImportError_):
            ai.xlsx_to_csv(x, self.p("out.csv"))
        for dst in (self.p("out.txt"), "https://example.test/o.csv"):
            with self.assertRaises(ai.ImportError_):
                ai.xlsx_to_csv(x, dst)

    def test_conversion_refuses_what_it_cannot_copy_exactly(self):
        for name, kw in (("date", {"date_col": 2}), ("formula", {"formula": True}), ("merged", {"merged": True})):
            with self.subTest(name):
                with self.assertRaises(ai.ImportError_):
                    ai.xlsx_to_csv(make_xlsx(self.p(name + ".xlsx"), ROWS, **kw), self.p(name + ".csv"))
                self.assertFalse(os.path.exists(self.p(name + ".csv")))

    def test_the_ledger_stops_a_second_upload_of_the_same_file_or_orders(self):
        x = make_xlsx(self.p("a.xlsx"), ROWS)
        led = ai.ImportLedger(os.path.join(self.p("state"), "led.json"))
        nums = ai.read_column(x, "Order No")
        led.check(x, nums)
        led.check(x, nums)                       # checking records nothing
        led.record(x, nums)
        with self.assertRaises(ai.ImportError_):
            led.check(x, nums)
        y = make_xlsx(self.p("b.xlsx"), [["Order No"], ["MOCK-A2"], ["MOCK-B1"]])
        with self.assertRaises(ai.ImportError_) as cm:
            led.check(y, ["MOCK-A2", "MOCK-B1"])  # a different file with one repeated order
        self.assertIn("already imported", str(cm.exception))
        led.check(make_xlsx(self.p("c.xlsx"), [["Order No"], ["MOCK-C1"]]), ["MOCK-C1"])
        with self.assertRaises(ai.ImportError_):
            led.record(x, nums)                  # recording twice is refused
        with open(led.path, "w") as fh:
            fh.write("[1]")
        with self.assertRaises(ai.ImportError_):
            led.check(x, nums)                   # a damaged ledger stops, never resets

    def test_an_export_with_one_row_per_order_line_gives_each_order_once(self):
        import phase1_live as lv
        lines = [["Order Id", "Channel order reference", "SKU"], ["MOCK-1", "#1", "S1"], ["MOCK-1", "#1", "S2"], ["MOCK-2", "#2", "S3"]]
        x = make_xlsx(self.p("l.xlsx"), lines)
        with self.assertRaises(ai.ImportError_):
            ai.read_column(x, "Order Id")                                  # repeats are refused unless asked for
        self.assertEqual(ai.read_column(x, "Order Id", allow_repeats=True), ["MOCK-1", "MOCK-2"])
        csvp = self.p("l.csv")
        with open(csvp, "w", encoding="utf-8", newline="") as fh:
            fh.write(NL.join(",".join(r) for r in lines) + NL)
        seen = []
        sync = lambda reader, expected: (seen.append(expected), {"sync": {"status": "OK", "overall": "READY", "counts": {"SYNCED": 0, "NOT_YET": 2, "WRONG_STATUS": 0, "DUPLICATE_IN_OM": 0}, "step4_candidates": [], "step5_candidates": []}})[1]
        run = lambda extra: lv.main(["phase1_live.py", "3", "--avasam-csv", csvp, "--avasam-column", "Order Id"] + extra,
                                    env={"OM_BASE_URL": "https://x.test"}, build=lambda o, **k: ("R", mock.Mock()), sync=sync, out=[].append)
        self.assertEqual(run([]), 1)                                       # default: duplicates stop the run
        self.assertEqual(run(["--avasam-lines"]), 0)
        self.assertEqual([e["ref"] for e in seen[0]], ["MOCK-1", "MOCK-2"])

    def test_the_batch_filter_fails_closed_until_the_eligible_statuses_are_named(self):
        lines = [["Order Id", "Order Status", "SKU"], ["MOCK-1", "Dispatch", "S1"], ["MOCK-1", "Dispatch", "S2"],
                 ["MOCK-2", "RETURN", "S3"], ["MOCK-3", "Cancelled", "S4"], ["MOCK-4", "Dispatch", "S5"]]
        x = make_xlsx(self.p("b.xlsx"), lines)
        with self.assertRaises(ai.ImportError_) as cm:
            ai.read_batch(x, "Order Id")                                  # no status rule confirmed: nothing is chosen for the person
        self.assertIn("no eligible status is confirmed", str(cm.exception))
        self.assertIn("Dispatch=2", str(cm.exception))                    # counts per status help the decision; no order data
        got = ai.read_batch(x, "Order Id", allowed_statuses=["Dispatch"])
        self.assertEqual((got["orders"], got["lines"]), (["MOCK-1", "MOCK-4"], 5))
        self.assertEqual(got["excluded"], {"status": {"RETURN": 1, "Cancelled": 1}, "already_imported": 0})
        for bad in (["Nope"], ["Dispatch", "Typo"]):
            with self.assertRaises(ai.ImportError_):
                ai.read_batch(x, "Order Id", allowed_statuses=bad)        # an allowed status that is not in the file: a typo stops
        with self.assertRaises(ai.ImportError_):
            ai.read_batch(make_xlsx(self.p("m.xlsx"), [["Order Id", "Order Status"], ["M-1", "Dispatch"], ["M-1", "RETURN"]]),
                          "Order Id", allowed_statuses=["Dispatch"])      # one order, two statuses

    def test_historical_orders_in_the_ledger_cannot_enter_the_new_batch(self):
        lines = [["Order Id", "Order Status"], ["MOCK-1", "Dispatch"], ["MOCK-2", "Dispatch"]]
        x = make_xlsx(self.p("h.xlsx"), lines)
        led = ai.ImportLedger(os.path.join(self.p("state"), "led.json"))
        led.record(make_xlsx(self.p("old.xlsx"), [["Order Id"], ["MOCK-1"]]), ["MOCK-1"])
        got = ai.read_batch(x, "Order Id", allowed_statuses=["Dispatch"], ledger=led)
        self.assertEqual((got["orders"], got["excluded"]["already_imported"]), (["MOCK-2"], 1))
        led.record(make_xlsx(self.p("old2.xlsx"), [["Order Id"], ["MOCK-2"]]), ["MOCK-2"])
        with self.assertRaises(ai.ImportError_):
            ai.read_batch(x, "Order Id", allowed_statuses=["Dispatch"], ledger=led)   # nothing new is left

    def test_step3_cli_needs_the_status_rule_and_reports_what_was_left_out(self):
        import phase1_live as lv
        csvp = self.p("e.csv")
        with open(csvp, "w", encoding="utf-8", newline="") as fh:
            fh.write(NL.join(["Order Id,Order Status", "MOCK-1,Dispatch", "MOCK-2,RETURN", "MOCK-3,Cancelled"]) + NL)
        seen, out = [], []
        sync = lambda reader, expected: (seen.append(expected), {"sync": {"status": "OK", "overall": "READY", "counts": {"SYNCED": 0, "NOT_YET": 1, "WRONG_STATUS": 0, "DUPLICATE_IN_OM": 0}, "step4_candidates": [], "step5_candidates": []}})[1]
        run = lambda extra: lv.main(["phase1_live.py", "3", "--avasam-csv", csvp, "--avasam-column", "Order Id", "--avasam-lines"] + extra,
                                    env={"OM_BASE_URL": "https://x.test"}, build=lambda o, **k: ("R", mock.Mock()), sync=sync, out=out.append)
        self.assertEqual(run([]), 1)
        self.assertEqual(seen, [])                                         # stopped before the OM was contacted
        self.assertEqual(run(["--avasam-allow-status", "Dispatch"]), 0)
        self.assertEqual([e["ref"] for e in seen[0]], ["MOCK-1"])
        self.assertIn("left out by status", " ".join(out))

    def test_step3_reads_an_xlsx_list_without_printing_other_columns(self):
        import phase1_live as lv
        x = make_xlsx(self.p("a.xlsx"), ROWS)
        out, seen = [], []

        def sync(reader, expected):
            seen.append(expected)
            return {"sync": {"status": "OK", "overall": "READY",
                             "counts": {"SYNCED": 2, "NOT_YET": 0, "WRONG_STATUS": 0, "DUPLICATE_IN_OM": 0},
                             "step4_candidates": [], "step5_candidates": ["MOCK-A1"]}}
        code = lv.main(["phase1_live.py", "3", "--avasam-csv", x, "--avasam-column", "Order No"],
                       env={"OM_BASE_URL": "https://x.test"}, build=lambda o, **k: ("R", mock.Mock()), sync=sync, out=out.append)
        self.assertEqual(code, 0)
        self.assertEqual([e["ref"] for e in seen[0]], ["MOCK-A1", "MOCK-A2"])
        self.assertNotIn("Jane", " ".join(out))


if __name__ == "__main__":
    unittest.main()
