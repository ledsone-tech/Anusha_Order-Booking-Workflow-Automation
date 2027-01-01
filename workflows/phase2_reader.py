"""Phase 2 list-row SKU extraction. OFFLINE parser: takes page HTML a person/approved reader already captured.
Reuses om_reader.parse_list_page (Phase 1, unchanged) for id/country/flag and adds the SKU lines.
Real-OM finding (2027-01-01): SKU = span.badge.om-sku in each li.row.list (space padded), cross-checked by the
product image title (class zoom). Disagreement -> sku_conflict, never guessed."""
from html.parser import HTMLParser

import om_reader as rd


class _Skus(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._cur, self._li, self._sku = [], None, 0, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "li":
            if self._cur is None and {"row", "list"} <= set(cls):
                self._cur, self._li = {"badges": [], "titles": [], "qty": None}, 1
            elif self._cur is not None:
                self._li += 1
        elif self._cur is None:
            return
        elif tag == "span" and "om-sku" in cls:
            self._sku = []
        elif tag == "img" and "zoom" in cls and "title" in a:
            self._cur["titles"].append(a["title"].strip())

    def handle_data(self, data):
        if self._sku is not None:
            self._sku.append(data)

    def handle_endtag(self, tag):
        if tag == "span" and self._sku is not None:
            self._cur["badges"].append("".join(self._sku).strip())
            self._sku = None
        elif tag == "li" and self._cur is not None:
            self._li -= 1
            if self._li == 0:
                self.rows.append(self._cur)
                self._cur = None


def parse_orders(html, queue):
    """-> {"queue","count","orders":[{"id","status","country","flag","skus","sku_conflict"}]}. id = internal 7-digit id."""
    page = rd.parse_list_page(html)
    sk = _Skus()
    sk.feed(html)
    sk.close()
    if len(sk.rows) != len(page["rows"]):
        raise rd.ReaderError("SKU parser saw %d rows, row parser %d" % (len(sk.rows), len(page["rows"])))
    orders = []
    for r, s in zip(page["rows"], sk.rows):
        orders.append({"id": r["id"], "status": queue, "country": r["country"], "country_conflict": r["country_conflict"],
                       "flag": r["flag"], "skus": s["badges"],
                       "sku_conflict": s["badges"] != s["titles"]})
    return {"queue": queue, "count": len(orders), "showing": page["showing"], "orders": orders, "chips": page["chips"]}
