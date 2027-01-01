"""Step 11 MOCK data: fabricated Teams/Discord messages and fabricated OM list pages in the REAL list structure. For dry-runs and tests only.

Nothing here is real: order numbers are 111-000000N-000000N, names are absent, and the pages are built by `mock_page` so the real parsers
(`om_reader.parse_list_page`, `phase2_reader.parse_orders`) read them exactly as they read the live OM. No network, no OM, no files.
"""
import datetime

UTC = datetime.timezone.utc
CANCEL, ADDRESS, ALT, PACK, PACK2, GERMANY, GERMANY2 = ("111-000000%d-000000%d" % (i, i) for i in range(1, 8))
GROUP_MAP = {"msg": "msg_post", "post": "msg_post", "packlist": "packlist_label_issue", "germany": "germany_not_sending"}
_TAB = (("New", "new"), ("Queue", "queue"), ("In Progress", "in-progress"), ("Packing", "booking"), ("Hold", "hold"), ("Don't send", "nosend"))


def mock_page(rows, queue="In Progress", total=None, chip=None):
    """A list page. rows: dicts with id, number, country, flags (badge texts), and optional labelled / shipped / merged.
    total = the queue's badge count (more than len(rows) makes the page incomplete); chip = a filter chip label (a filtered view)."""
    cls = dict(_TAB)[queue]
    count = len(rows) if total is None else total
    tabs = "".join("<div class='tap %s%s'>%s <span class='badge'>%d</span></div>" % (c, " active" if c == cls else "", n, count if c == cls else 0) for n, c in _TAB)
    chips = ("<div class='d-flex flex-wrap mb-1 mt-2'><span class='alert alert-primary p-1 rounded-1 me-2 mb-1 small select'>%s "
             "<i class='glyphicon glyphicon-remove'></i></span></div>" % chip) if chip else ""
    body = ""
    for r in rows:
        badges = "".join("<span class='ms-2'><span class='alert small fw-bold list-flags'>%s<i class='glyphicon glyphicon-remove'></i></span></span>" % f
                         for f in r.get("flags", []))
        marks = ("<a title='Download the label (PDF)' class='om-label-pdf'>label</a>" if r.get("labelled") else "") + \
                ("<span title='The channel has this order as shipped'>shipped</span>" if r.get("shipped") else "")
        merged = "<span class='small'>Multi Line</span>" if r.get("merged") else ""
        body += ("<li class='row pt-2 pb-2 border-bottom list'><label class='col-1'><input type='checkbox' value='%s'></label><div class='col-11'><div class='row'>"
                 "<div class='col-4'><a href='/order/%s' class='small' target='_blank'>%s</a><span class='badge om-sku'> MOCK-SKU </span></div>"
                 "<div class='col text-end'>%s%s%s</div></div><div class='col'><ul><li class='small'>%s</li></ul></div></div></li>"
                 % (r["id"], r["id"], r["number"], badges, marks, merged, r.get("country", "Germany")))
    return ("<html><body><div class='row listing-tap'>%s</div>%s<span class='om-showing'>Showing %d orders</span>"
            "<div class='VuePagination'><ul class='pagination'><li class='page-item active'><a class='page-link active'>1</a></li></ul></div><ul>%s</ul></body></html>"
            % (tabs, chips, len(rows), body))


def msg(i, text, channel, minute=None):
    return {"message_id": "MOCK-M%d" % i, "channel": channel, "timestamp": "2027-01-01T10:%02d:00" % (i if minute is None else minute), "text": text}


def mock_feeds():
    """Teams and Discord mock messages covering the three workflows, duplicates across platforms and the uncertain cases."""
    import step11_intake as si
    teams = [
        msg(1, "Customer asks to cancel order %s" % CANCEL, "msg"),                              # MSG: cancel (also on Discord below)
        msg(2, "new address needed for order %s" % ADDRESS, "post"),                             # Post: address change, order already labelled
        msg(3, "please change the warehouse for order %s to Duisburg warehouse" % PACK, "packlist"),      # Packlist, one warehouse named
        msg(4, "Germany not sending order %s, no German stock" % GERMANY, "germany"),            # Germany not sending
        msg(5, "can you cancel and also change the address", "msg"),                             # uncertain: two types, no reference
    ]
    discord = [
        msg(6, "cancel %s asap" % CANCEL, "post"),                                               # the same cancel on the other platform
        msg(7, "alternative product instead please, order %s" % ALT, "msg"),                     # Post/MSG: alternative
        msg(8, "change the warehouse of %s from UK Unit3 to F2&F3" % PACK2, "packlist"),        # Packlist: two warehouses named (from/to unclear)
        msg(9, "no stock in Germany for %s" % GERMANY2, "germany"),                              # Germany, order carries the info flag
        msg(10, "thanks everyone", "msg"),                                                       # nothing to do
    ]
    return [si.MockFeed("Teams", teams), si.MockFeed("Discord", discord)]


def mock_pages(now, minutes_old=2):
    """The mock OM: three queue pages in the real structure, captured `minutes_old` minutes ago."""
    at = (now - datetime.timedelta(minutes=minutes_old)).isoformat()
    inprog = [
        {"id": "9000001", "number": CANCEL, "country": "Germany", "flags": ["Book from DE"]},
        {"id": "9000002", "number": ADDRESS, "country": "Germany", "flags": ["Book from DE"], "labelled": True},
        {"id": "9000003", "number": ALT, "country": "France", "flags": ["Book from FR"]},
        {"id": "9000004", "number": GERMANY, "country": "Germany", "flags": ["Book from DE"]},
        {"id": "9000005", "number": GERMANY2, "country": "Germany", "flags": ["Book from DE", "DE out of stock → UK"]},
    ]
    hold = [{"id": "9000006", "number": PACK, "country": "Germany", "flags": ["Book from DE"]},
            {"id": "9000007", "number": PACK2, "country": "Germany", "flags": ["Book from DE"], "merged": True}]
    return [{"queue": "In Progress", "html": mock_page(inprog, "In Progress"), "captured_at": at},
            {"queue": "Hold", "html": mock_page(hold, "Hold"), "captured_at": at},
            {"queue": "New", "html": mock_page([], "New"), "captured_at": at}]


def mock_extras():
    """What a person types in after checking: the current warehouse and the stock values. Nothing here comes from a message."""
    return {GERMANY.upper(): {"stock": {"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": True}},
            GERMANY2.upper(): {"stock": {"de_stock_known": True, "de_stock_ok": False, "uk_stock_ok": False}},
            PACK.upper(): {"current_warehouse": "UK Unit3"}}
