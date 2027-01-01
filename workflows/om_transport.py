"""Rendered-browser transport for the read-only OM reader (local; tested against a MOCK DRIVER only).

WHAT IT IS
The reader (`om_reader.OMReader`) needs a transport with nine view actions. This is that transport. It sits
between the reader and a browser DRIVER and turns each action into clicks on a CLOSED set of verified targets.
LIVE_BROWSER_DRIVER_BUILT is False: no real driver exists in this project, and nothing here can reach the OM by
itself. A real driver would be a separate, explicitly approved step with a person-only login.

THE DRIVER (duck-typed; six primitives, nothing else)
  snapshot()               the rendered HTML of the LIST tab
  click(target)            click the single element described by a Target
  key("Escape")            press Escape (closes the filter panel without applying)
  open_order_tab(path)     open `/order/<7 digits>` in a NEW tab (the list tab is untouched)
  order_snapshot()         the rendered HTML of that order tab
  close_order_tab()
There is deliberately NO navigate: a page navigation drops the filters and reloads the list, so the transport can
never cause one. The driver does the login and the first page load; the transport only checks it sees the OM.

THE CLOSED SET OF CLICKABLE TARGETS (all verified read-only on the real OM, 2026-12-30)
  a queue tab        div.listing-tap div.tap.<new|queue|in-progress|booking|hold|nosend>
  a page number      div.VuePagination ul.pagination li.page-item a.page-link   (text = the number)
  the next page      ... li.VuePagination__pagination-item-next-page a.page-link (text exactly ">" , never ">>")
  the Filter button  button                                                       (text exactly "Filter")
  a Source option    ul.list-unstyled li.col-4 div.ptb-1-custom                  (text = the source, inside the
                                                                                   "Sources" section only)
  Apply Filter       button[title="Apply Filter"]
  Clear All          div.d-flex.flex-wrap.mb-1.mt-2 span.select                  (text exactly "Clear All")
Nothing else can be clicked: not Save Filter, Cancel, Move, Move all to In Progress, Mark selected as resolved,
Delete, Rule Run, Shipment, Shiped, Update Inventory, a row, an order link, a chunk jump ("<<", ">>").

BEFORE EVERY CLICK the transport re-reads the page, refuses a sign-in page, finds the target itself and requires
EXACTLY ONE match that is not disabled, a css string from the closed set, and no forbidden word in its text or
title. Anything else raises TransportError (a ReaderError) and nothing is clicked.
"""
import re
import sys
from html.parser import HTMLParser

import om_reader as rd
from om_reader import ReaderError, is_loading, looks_like_sign_in

LIVE_BROWSER_DRIVER_BUILT = False

PATH_CLASS = {"/": "new", "/queue": "queue", "/inprogress": "in-progress", "/booking": "booking",
              "/hold": "hold", "/nosend": "nosend"}
CSS_TAB = "div.listing-tap div.tap.%s"
CSS_PAGE = "div.VuePagination ul.pagination li.page-item a.page-link"
CSS_NEXT = "div.VuePagination ul.pagination li.VuePagination__pagination-item-next-page a.page-link"
CSS_FILTER = "button"
CSS_OPTION = "ul.list-unstyled li.col-4 div.ptb-1-custom"
# Step 9 view filter (user-approved 2027-01-01). These two options are marked up differently from Sources (read live 2027-01-01):
# Warehouses are `li.col-6` items, Shipping Methods are bare spans. Each selector is valid for ONE option in ONE section.
CSS_OPTION_WH = "ul.list-unstyled li.col-6 div.ptb-1-custom"
CSS_OPTION_SM = "span.ptb-1-custom.list.select"
CSS_APPLY = 'button[title="Apply Filter"]'
CSS_CLEAR = "div.d-flex.flex-wrap.mb-1.mt-2 span.select"
ALLOWED_CSS = frozenset([CSS_TAB % c for c in PATH_CLASS.values()] +
                        [CSS_PAGE, CSS_NEXT, CSS_FILTER, CSS_OPTION, CSS_OPTION_WH, CSS_OPTION_SM, CSS_APPLY, CSS_CLEAR])
FORBIDDEN_TEXT = ("save", "move", "delete", "rule", "ship", "update", "create", "upload", "label", "accept", "cancel",
                  "download", "print", "logout", "signout", "settings", "resolve", "export", "inventory")


class TransportError(ReaderError):
    """The transport refused or could not do something. Nothing was (or will be) clicked. Never retried."""


class Target:
    """Describes ONE element: a selector (descendant combinators only), optional exact text, optional section."""
    __slots__ = ("css", "text", "section")

    def __init__(self, css, text=None, section=None):
        self.css, self.text, self.section = css, text, section

    def __repr__(self):
        return "Target(%r, text=%r, section=%r)" % (self.css, self.text, self.section)


# ----------------------------------------------------------------------------- a tiny DOM and selector engine
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class _Node:
    __slots__ = ("tag", "attrs", "classes", "children", "parent", "own")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.classes = set((attrs.get("class") or "").split())
        self.children, self.own = [], []

    def text(self):
        parts = list(self.own)
        for c in self.children:
            parts.append(c.text())
        return re.sub(r"\s+", " ", " ".join(parts)).strip()


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", {}, None)
        self.cur = self.root
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
            return
        node = _Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if tag not in _VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        if tag in ("script", "style"):
            return
        self.cur.children.append(_Node(tag, {k: (v or "") for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
            return
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.cur.own.append(data)


def parse_tree(html):
    b = _Builder()
    b.feed(html)
    b.close()
    return b.root


_COMPOUND = re.compile(r'^([a-z0-9]+)?((?:\.[A-Za-z0-9_-]+)*)((?:\[[a-z-]+="[^"]*"\])*)$')


def _compound(token):
    m = _COMPOUND.match(token)
    if not m:
        raise TransportError("unsupported selector part: %s" % token)
    tag = m.group(1)
    classes = [c for c in m.group(2).split(".") if c]
    attrs = re.findall(r'\[([a-z-]+)="([^"]*)"\]', m.group(3))
    return tag, classes, attrs


def _matches(node, comp):
    tag, classes, attrs = comp
    if tag and node.tag != tag:
        return False
    if any(c not in node.classes for c in classes):
        return False
    return all(node.attrs.get(k) == v for k, v in attrs)


def _all_nodes(root):
    stack = list(reversed(root.children))
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def find(root, target):
    """Every element that matches the target (selector, exact text, section). Used to demand exactly one."""
    comps = [_compound(t) for t in re.findall(r'(?:[^\s\[]|\[[^\]]*\])+', target.css)]     # split on spaces, but not inside [...]
    out = []
    for node in _all_nodes(root):
        if not _matches(node, comps[-1]):
            continue
        anc, ok = node.parent, True
        for comp in reversed(comps[:-1]):
            while anc is not None and not _matches(anc, comp):
                anc = anc.parent
            if anc is None:
                ok = False
                break
            anc = anc.parent
        if not ok:
            continue
        if target.text is not None and node.text() != target.text:
            continue
        if target.section is not None and not _in_section(node, target.section):
            continue
        out.append(node)
    return out


def find_unique(root, target):
    """`find`, except that the long-queue pager the OM draws TWICE counts as one: for a page-number or next-page target,
    exactly two matches in two different pagination lists with the same text and state collapse to the first one.
    Anything else (3 matches, two in one list, different text or state) is returned as found and is refused by the caller."""
    hits = find(root, target)
    if target.css in (CSS_PAGE, CSS_NEXT) and len(hits) == 2:
        uls = [next((p for p in _ancestors(h) if p.tag == "ul" and "pagination" in p.classes), None) for h in hits]
        if (all(uls) and uls[0] is not uls[1] and hits[0].text() == hits[1].text() and _disabled(hits[0]) == _disabled(hits[1])):
            return hits[:1]
    return hits


def _in_section(node, heading):
    """The nearest ancestor div that has a direct h6 child is the section; its heading must equal `heading`."""
    anc = node.parent
    while anc is not None:
        h = [c for c in anc.children if c.tag == "h6"]
        if h:
            return any(c.text() == heading for c in h)
        anc = anc.parent
    return False


def _disabled(node):
    n = node
    while n is not None:
        if "disabled" in n.classes or "disabled" in n.attrs:
            return True
        n = n.parent
    return False


# ----------------------------------------------------------------------------- target builders (the closed set)
def tab_target(qclass):
    return Target(CSS_TAB % qclass)


def page_target(n):
    return Target(CSS_PAGE, text=str(n))


def next_target():
    return Target(CSS_NEXT, text=">")


def filter_button_target():
    return Target(CSS_FILTER, text="Filter")


def option_target(source):
    if source == "F2&F3":
        return Target(CSS_OPTION_WH, text=source, section="Warehouses")
    if source == "International":
        return Target(CSS_OPTION_SM, text=source, section="Shipping Methods")
    return Target(CSS_OPTION, text=source, section="Sources")


def apply_target():
    return Target(CSS_APPLY)


def clear_target():
    return Target(CSS_CLEAR, text="Clear All")


class OMTransport:
    """Implements the reader's nine view actions on top of a driver, clicking only the closed set of targets."""

    ACTIONS = rd.OMReader.ACTIONS

    def __init__(self, driver, sleep, poll_delay=1.0, max_polls=8, max_pager_steps=12):
        for name in ("snapshot", "click", "key", "open_order_tab", "order_snapshot", "close_order_tab"):
            if not callable(getattr(driver, name, None)):
                raise TransportError("the driver must offer %s" % name)
        self.driver, self.sleep, self.poll_delay = driver, sleep, poll_delay
        self.max_polls, self.max_pager_steps = max_polls, max_pager_steps
        self._order_open = False

    # ---------------------------------------------------------------- guarded clicking
    def _tree(self, wait_for=None):
        """The list tab as a tree, waiting (bounded) while the page is loading or `wait_for(tree)` is false."""
        for attempt in range(self.max_polls + 1):
            html = self.driver.snapshot()
            if looks_like_sign_in(html):
                raise TransportError("sign-in page: nothing is clicked; a person must sign in")
            if isinstance(html, str) and html.strip() and not is_loading(html):
                tree = parse_tree(html)
                if wait_for is None or wait_for(tree):
                    return tree
            if attempt == self.max_polls:
                break
            self.sleep(self.poll_delay)
        raise TransportError("the page did not reach the state needed for the next click")

    @staticmethod
    def _shape_ok(target):
        """Each selector in the closed set also has ONE allowed shape (text and section)."""
        css, text, section = target.css, target.text, target.section
        if css.startswith("div.listing-tap div.tap."):
            return text is None and section is None
        if css == CSS_PAGE:                                        # a page NUMBER only: never "<<" or ">>"
            return isinstance(text, str) and text.isdigit() and 1 <= int(text) <= rd.MAX_PAGE and section is None
        if css == CSS_NEXT:
            return text == ">" and section is None
        if css == CSS_FILTER:
            return text == "Filter" and section is None
        if css == CSS_OPTION:
            return text in rd.FILTER_SOURCES and section == "Sources"
        if css == CSS_OPTION_WH:
            return text == "F2&F3" and section == "Warehouses"
        if css == CSS_OPTION_SM:
            return text == "International" and section == "Shipping Methods"
        if css == CSS_APPLY:
            return text is None and section is None
        if css == CSS_CLEAR:
            return text == "Clear All" and section is None
        return False

    def _click(self, target, wait_for=None):
        if target.css not in ALLOWED_CSS or not self._shape_ok(target):
            raise TransportError("target is not in the closed set of clickable targets")
        for word in FORBIDDEN_TEXT:
            if word in (target.text or "").lower():
                raise TransportError("target text names a forbidden action")
        tree = self._tree(wait_for)
        hits = find_unique(tree, target)
        if len(hits) != 1:
            raise TransportError("expected exactly one element for the click, found %d" % len(hits))
        node = hits[0]
        if _disabled(node):
            raise TransportError("the element is disabled")
        title = (node.attrs.get("title") or "").lower()
        if not target.css.startswith("div.listing-tap div.tap.") and any(word in title for word in FORBIDDEN_TEXT):   # a queue tab's tooltip is prose ("Move them to In Progress..."), seen live 2026-12-31
            raise TransportError("the element's title names a forbidden action")
        self.driver.click(target)

    def _leave_order(self):
        if self._order_open:
            self.driver.close_order_tab()
            self._order_open = False

    # ---------------------------------------------------------------- the reader's actions
    def open_list(self, path):
        qclass = PATH_CLASS.get(path)
        if qclass is None:
            raise TransportError("not a verified list path")
        self._leave_order()
        self._click(tab_target(qclass))
        return self.driver.snapshot()

    def _pager(self, tree):
        pagers = {}
        for n in _all_nodes(tree):
            if n.tag == "li" and "page-item" in n.classes:
                ul = next((p for p in _ancestors(n) if p.tag == "ul" and "pagination" in p.classes), None)
                if ul is not None:
                    pagers.setdefault(id(ul), []).append((n.text(), "active" in n.classes))
        lists = [[(int(t), act) for t, act in items if t.isdigit()] for items in pagers.values()]
        lists = [pg for pg in lists if pg]
        if len({tuple(pg) for pg in lists}) > 1:
            raise TransportError("the pager cannot be read")                  # two pagers that disagree
        nums = lists[0] if lists else []                                      # a long queue shows the same pager twice (seen live)
        active = [k for k, act in nums if act]
        if not nums or len(active) != 1:
            raise TransportError("the pager cannot be read")
        return [k for k, _ in nums], active[0]

    def goto_page(self, n):
        if not isinstance(n, int) or isinstance(n, bool) or not 2 <= n <= rd.MAX_PAGE:
            raise TransportError("page number out of range")
        self._leave_order()
        for _ in range(self.max_pager_steps + 1):
            shown, active = self._pager(self._tree())
            if n in shown:
                if active != n:
                    self._click(page_target(n))
                return self.driver.snapshot()
            if n < min(shown):
                raise TransportError("only forward paging is allowed")
            before = active
            self._click(next_target())
            for _poll in range(self.max_polls):
                self.sleep(self.poll_delay)
                _, now = self._pager(self._tree())
                if now != before:
                    break
            else:
                raise TransportError("the pager did not advance")
        raise TransportError("page %d is not reachable within %d steps" % (n, self.max_pager_steps))

    def current(self):
        return self.driver.order_snapshot() if self._order_open else self.driver.snapshot()

    def open_order(self, internal_id):
        if not isinstance(internal_id, str) or not re.fullmatch(r"\d{7}", internal_id):
            raise TransportError("not a 7-digit internal order id")
        self._leave_order()
        self.driver.open_order_tab("/order/%s" % internal_id)
        self._order_open = True
        return self.driver.order_snapshot()

    def open_filter_panel(self):
        self._leave_order()
        self._click(filter_button_target())
        return self.driver.snapshot()

    def select_source(self, name):
        if name not in rd.FILTER_SOURCES and name not in rd.VIEW_FILTER_OPTIONS:
            raise TransportError("source not allowed for filtering")
        self._click(option_target(name))
        return self.driver.snapshot()

    def apply_filter(self):
        self._click(apply_target())
        return self.driver.snapshot()

    def clear_filters(self):
        self._leave_order()
        self._click(clear_target())
        return self.driver.snapshot()

    def close_filter_panel(self):
        self.driver.key("Escape")                     # verified: closes the panel without applying anything
        return self.driver.snapshot()


def _ancestors(node):
    n = node.parent
    while n is not None:
        yield n
        n = n.parent


def main(argv):
    print("om_transport.py has no command line: it is a library. No browser driver is built "
          "(LIVE_BROWSER_DRIVER_BUILT = %s)." % LIVE_BROWSER_DRIVER_BUILT)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
