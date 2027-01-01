"""Phase 2 list-row SKU extraction. OFFLINE parser: takes page HTML a person/approved reader already captured.
Reuses om_reader.parse_list_page (Phase 1, unchanged) for id/country/flag and adds the SKU lines.
Real-OM finding (2027-01-01): SKU = span.badge.om-sku in each li.row.list (space padded), cross-checked by the
product image title (class zoom). Disagreement -> sku_conflict, never guessed."""
from html.parser import HTMLParser

import om_reader as rd


class _Skus(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._cur, self._li, self._sku, self._fl = [], None, 0, None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "li":
            if self._cur is None and {"row", "list"} <= set(cls):
                self._cur, self._li = {"badges": [], "titles": [], "qty": None, "list_flags": []}, 1
            elif self._cur is not None:
                self._li += 1
        elif self._cur is None:
            return
        elif tag == "span" and "om-sku" in cls:
            self._sku = []
        elif tag == "span" and "list-flags" in cls:
            self._fl = []                                   # every flag badge of the row: Booking Flags, info flags, labels
        elif tag == "img" and "zoom" in cls and "title" in a:
            self._cur["titles"].append(a["title"].strip())

    def handle_data(self, data):
        if self._sku is not None:
            self._sku.append(data)
        elif self._fl is not None:
            self._fl.append(data)

    def handle_endtag(self, tag):
        if tag == "span" and self._fl is not None:
            text = " ".join("".join(self._fl).split())
            if text and self._cur is not None:
                self._cur["list_flags"].append(text)
            self._fl = None
        elif tag == "span" and self._sku is not None:
            self._cur["badges"].append("".join(self._sku).strip())
            self._sku = None
        elif tag == "li" and self._cur is not None:
            self._li -= 1
            if self._li == 0:
                self.rows.append(self._cur)
                self._cur = None


def parse_orders(html, queue):
    """-> {"queue","count","orders":[...],"chips","queue_count","complete","filtered"}. id = internal 7-digit id; number = the order number
    shown as the row's link text; list_flags = every flag badge text of the row; labelled/shipped/merged = the row's states (None = unknown).
    complete = the rows read equal the queue's badge count (one page holds 50); filtered = a filter chip is active (the view may hide orders)."""
    page = rd.parse_list_page(html)
    sk = _Skus()
    sk.feed(html)
    sk.close()
    if len(sk.rows) != len(page["rows"]):
        raise rd.ReaderError("SKU parser saw %d rows, row parser %d" % (len(sk.rows), len(page["rows"])))
    orders = []
    for r, s in zip(page["rows"], sk.rows):
        orders.append({"id": r["id"], "number": r["number"], "status": queue, "country": r["country"], "country_conflict": r["country_conflict"],
                       "flag": r["flag"], "list_flags": s["list_flags"], "labelled": r.get("labelled"), "shipped": r.get("shipped"),
                       "merged": r.get("merged"), "skus": s["badges"],
                       "sku_conflict": s["badges"] != s["titles"]})
    badge = page["badges"].get(queue)
    return {"queue": queue, "count": len(orders), "showing": page["showing"], "orders": orders, "chips": page["chips"],
            "queue_count": badge, "complete": badge is not None and badge == len(orders), "filtered": bool(page["chips"])}
