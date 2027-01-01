"""Local, offline helpers for the person-run AVASAM import (Step 3). NOTHING here uploads, contacts the OM or opens a browser.

The OM's "Upload CSV" -> "Import file" dialog takes `.csv` only (read from its page script), while staff export Excel from
AVASAM. This module (stdlib only):

  inspect_file(path)            headers + structure only (sheet names, column names, row count): never a data value
  read_column(path, column)     the values of ONE named column from a .csv or .xlsx (in memory), for the Step 3 sync check
  xlsx_to_csv(src, dst, sheet)  a faithful local copy as .csv; fails closed on anything it cannot copy exactly (dates, formulas,
                                merged or duplicate headers). The result holds customer data: write it only where the person says.
  ImportLedger                  duplicate-upload prevention on OUR side: a file hash and the order numbers already imported

It never picks the Booking Flag, the order-number column or any other business choice: the person names them.
The ledger holds order numbers and file hashes only, in a git-ignored file (default state/avasam_imports.json).
"""
import csv
import hashlib
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
MAX_ROWS = 20000
MAX_XML = 50 * 1024 * 1024
_BUILTIN_DATE_FORMATS = set(range(14, 23)) | set(range(45, 48))
_DATE_CODE = re.compile(r"[dmyhs]", re.I)


class ImportError_(ValueError):
    """A refusal: the message says what a person has to decide or fix."""


def _local(path):
    if not isinstance(path, str) or "://" in path or not os.path.isfile(path):
        raise ImportError_("a local file is required")
    return path


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref or "")
    if not letters:
        raise ImportError_("a cell has no column reference")
    n = 0
    for ch in letters.group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xml(z, name):
    info = z.getinfo(name)
    if info.file_size > MAX_XML:
        raise ImportError_("the workbook part %s is too large" % name)
    return ET.fromstring(z.read(name))


def _sheets(z):
    wb = _xml(z, "xl/workbook.xml")
    rels = {r.get("Id"): r.get("Target") for r in _xml(z, "xl/_rels/workbook.xml.rels")}
    out = []
    for s in wb.find("m:sheets", NS):
        target = rels.get(s.get("{%s}id" % NS["r"]), "")
        out.append((s.get("name"), "xl/" + target.lstrip("/").replace("xl/", "", 1)))
    return out


def _shared(z):
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    return ["".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])) for si in _xml(z, "xl/sharedStrings.xml")]


def _date_styles(z):
    """Indexes of cell styles that are dates (a date would reach the CSV as a serial number, so we refuse those)."""
    if "xl/styles.xml" not in z.namelist():
        return set()
    root = _xml(z, "xl/styles.xml")
    custom = {int(n.get("numFmtId")): n.get("formatCode", "") for n in root.iter("{%s}numFmt" % NS["m"])}
    xfs = root.find("m:cellXfs", NS)
    out = set()
    for i, xf in enumerate(xfs if xfs is not None else []):
        fid = int(xf.get("numFmtId", "0"))
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", custom.get(fid, ""))
        if fid in _BUILTIN_DATE_FORMATS or (fid in custom and _DATE_CODE.search(code)):
            out.add(i)
    return out


def _xlsx_rows(path, sheet=None):
    """(sheet name, [sheet names], rows as lists of str). Refuses dates, formulas and merged cells."""
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ImportError_("not a valid .xlsx file")
    with z:
        sheets = _sheets(z)
        names = [n for n, _ in sheets]
        if sheet is None:
            if len(sheets) != 1:
                raise ImportError_("the workbook has %d sheets (%s): name the sheet" % (len(sheets), ", ".join(names)))
            sheet = names[0]
        if sheet not in names:
            raise ImportError_("no sheet named %r (sheets: %s)" % (sheet, ", ".join(names)))
        part = dict(sheets)[sheet]
        shared, date_styles = _shared(z), _date_styles(z)
        root = _xml(z, part)
        if root.find("m:mergeCells", NS) is not None:
            raise ImportError_("the sheet has merged cells: it cannot be copied to CSV exactly")
        rows = []
        for row in root.iter("{%s}row" % NS["m"]):
            cells = {}
            for c in row.findall("m:c", NS):
                if c.find("m:f", NS) is not None:
                    raise ImportError_("the sheet has formulas: save the values first")
                t, v = c.get("t"), c.find("m:v", NS)
                if t == "inlineStr":
                    text = "".join(x.text or "" for x in c.iter("{%s}t" % NS["m"]))
                elif v is None or v.text is None:
                    text = ""
                elif t == "s":
                    text = shared[int(v.text)]
                elif t == "b":
                    text = "TRUE" if v.text == "1" else "FALSE"
                elif t == "e":
                    raise ImportError_("the sheet has an error cell")
                else:
                    text = v.text
                    if int(c.get("s", "0")) in date_styles and text:
                        raise ImportError_("the sheet has date cells: a person must choose how dates are written")
                cells[_col_index(c.get("r"))] = text
            width = max(cells) + 1 if cells else 0
            rows.append([cells.get(i, "") for i in range(width)])
            if len(rows) > MAX_ROWS:
                raise ImportError_("too many rows")
    while rows and not any(x.strip() for x in rows[-1]):
        rows.pop()
    return sheet, names, rows


def _csv_rows(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    return rows


def _table(path, sheet=None):
    _local(path)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xlsx":
        name, names, rows = _xlsx_rows(path, sheet)
        return {"kind": "xlsx", "sheet": name, "sheets": names, "rows": rows}
    if ext == ".csv":
        return {"kind": "csv", "sheet": None, "sheets": [], "rows": _csv_rows(path)}
    raise ImportError_("only .xlsx or .csv files are handled (an old .xls must be re-saved as .xlsx or .csv by a person)")


def _header(rows):
    if not rows or not any(h.strip() for h in rows[0]):
        raise ImportError_("the first row must hold the column names")
    head = [h.strip() for h in rows[0]]
    if len(set(head)) != len(head) or "" in head:
        raise ImportError_("the column names are empty or duplicated: it cannot be read safely")
    return head


def inspect_file(path, sheet=None):
    """Structure only: kind, sheet names, column names, number of data rows. Never a cell value from a data row."""
    t = _table(path, sheet)
    head = _header(t["rows"])
    return {"kind": t["kind"], "sheet": t["sheet"], "sheets": t["sheets"], "columns": head, "data_rows": len(t["rows"]) - 1}


def read_column(path, column, sheet=None, allow_repeats=False):
    """The values of ONE named column (in memory), non-empty. A repeated value is refused unless allow_repeats is set: the
    AVASAM export has one row per order LINE, so an order with several lines repeats its id; then each order comes back
    once, in first-seen order."""
    t = _table(path, sheet)
    head = _header(t["rows"])
    if not isinstance(column, str) or column not in head:
        raise ImportError_("no column named %r (columns: %s)" % (column, ", ".join(head)))
    i = head.index(column)
    vals = [(r[i] if i < len(r) else "").strip() for r in t["rows"][1:]]
    vals = [v for v in vals if v]
    if allow_repeats:
        vals = list(dict.fromkeys(vals))
    if not vals or len(set(vals)) != len(vals):
        raise ImportError_("the column must hold at least one order number, with no duplicates")
    return vals


STATUS_COLUMN = "Order Status"


def read_batch(path, column, sheet=None, allowed_statuses=None, ledger=None, status_column=STATUS_COLUMN):
    """The new-import batch: each order ONCE (the export has one row per order line), filtered by confirmed rules only.

    - If the file has an Order Status column, `allowed_statuses` MUST be given by a person: there is no default, because
      whether Dispatch, RETURN or Cancelled orders belong in a new import is a business decision that is not confirmed.
      Anything else is excluded, and the exclusions are returned as counts per status (never order data).
    - All lines of an order must carry the same status, else the whole run stops.
    - Orders recorded in the import ledger (already imported) are excluded as historical, counted separately.
    Returns {"orders": [...], "excluded": {"status": {value: n}, "already_imported": n}, "lines": n}."""
    t = _table(path, sheet)
    head = _header(t["rows"])
    if column not in head:
        raise ImportError_("no column named %r (columns: %s)" % (column, ", ".join(head)))
    i = head.index(column)
    si = head.index(status_column) if status_column in head else None
    seen_status, order_of, lines = {}, [], 0
    for r in t["rows"][1:]:
        num = (r[i] if i < len(r) else "").strip()
        if not num:
            continue
        lines += 1
        st = (r[si] if si is not None and si < len(r) else "").strip() if si is not None else None
        if num in seen_status:
            if seen_status[num] != st:
                raise ImportError_("the lines of one order carry different statuses: a person must look at the file")
        else:
            seen_status[num] = st
            order_of.append(num)
    if not order_of:
        raise ImportError_("the column must hold at least one order number")
    allowed = None
    if si is not None:
        counts = {}
        for n in order_of:
            counts[seen_status[n]] = counts.get(seen_status[n], 0) + 1
        if not allowed_statuses:
            raise ImportError_("the file has an %r column (orders per status: %s) and no eligible status is confirmed: "
                               "a person must name the allowed status values" % (status_column, ", ".join("%s=%d" % kv for kv in sorted(counts.items()))))
        allowed = set(allowed_statuses)
        unknown = allowed - set(counts)
        if unknown:
            raise ImportError_("an allowed status does not occur in the file: %s" % ", ".join(sorted(unknown)))
    excluded = {"status": {}, "already_imported": 0}
    done = set()
    if ledger is not None:
        done = set(ledger._load()["orders"])
    kept = []
    for n in order_of:
        if allowed is not None and seen_status[n] not in allowed:
            excluded["status"][seen_status[n]] = excluded["status"].get(seen_status[n], 0) + 1
        elif n in done:
            excluded["already_imported"] += 1
        else:
            kept.append(n)
    if not kept:
        raise ImportError_("no order is left after the filters")
    return {"orders": kept, "excluded": excluded, "lines": lines}


def xlsx_to_csv(src, dst, sheet=None):
    """Copy a .xlsx sheet to a new .csv exactly (text as stored, UTF-8, comma-separated). Never overwrites, never uploads."""
    _local(src)
    if os.path.splitext(src)[1].lower() != ".xlsx":
        raise ImportError_("the source must be a .xlsx file")
    if not isinstance(dst, str) or not dst.lower().endswith(".csv") or "://" in dst:
        raise ImportError_("the destination must be a local .csv path")
    if os.path.exists(dst):
        raise ImportError_("the destination already exists: nothing was overwritten")
    name, _, rows = _xlsx_rows(src, sheet)
    _header(rows)
    width = len(rows[0])
    if any(len(r) > width and any(x.strip() for x in r[width:]) for r in rows):
        raise ImportError_("a row has data beyond the last named column")
    with open(dst, "x", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        for r in rows:
            w.writerow((r + [""] * width)[:width])
    return {"sheet": name, "columns": width, "data_rows": len(rows) - 1, "bytes": os.path.getsize(dst)}


def file_hash(path):
    h = hashlib.sha256()
    with open(_local(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class ImportLedger:
    """What a person has already imported, so the same file or the same order numbers are not offered twice.
    The OM's behaviour on a double upload is unknown (U-3.7), so this guard is ours and does not replace it."""

    def __init__(self, path):
        self.path = path

    def _load(self):
        if not os.path.exists(self.path):
            return {"files": [], "orders": []}
        with open(self.path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("files"), list) or not isinstance(data.get("orders"), list):
            raise ImportError_("the import ledger is damaged: a person must look at it")
        return data

    def check(self, path, numbers):
        """Raises if this file or any of these order numbers was recorded before. Returns None when it is new."""
        data = self._load()
        if file_hash(path) in data["files"]:
            raise ImportError_("this exact file was already imported")
        seen = sorted(set(numbers) & set(data["orders"]))
        if seen:
            raise ImportError_("%d order number(s) were already imported (e.g. %s)" % (len(seen), seen[0]))

    def record(self, path, numbers):
        """Call ONLY after a person confirms the upload happened. Append-only; re-checks first."""
        self.check(path, numbers)
        data = self._load()
        data["files"].append(file_hash(path))
        data["orders"].extend(sorted(set(numbers)))
        tmp = self.path + ".tmp"
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.path)


if __name__ == "__main__":
    import sys
    usage = "usage: avasam_import.py inspect <file> [sheet]  |  convert <file.xlsx> <new.csv> [sheet]   (local only; never uploads)"
    a = sys.argv[1:]
    try:
        if len(a) >= 2 and a[0] == "inspect":
            print(json.dumps(inspect_file(a[1], a[2] if len(a) > 2 else None)))
        elif len(a) >= 3 and a[0] == "convert":
            print(json.dumps(xlsx_to_csv(a[1], a[2], a[3] if len(a) > 3 else None)))
        else:
            print(usage)
            sys.exit(2)
    except (ImportError_, OSError) as e:
        print("STOPPED: %s" % e)
        sys.exit(1)
