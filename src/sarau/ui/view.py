"""What every screen ("view") of sarau has in common.

Each tab or mode (queue, playlists, artists, albums, the playlist editor, stats, downloads, lyrics search…)
is a View: it draws its own area, answers its own keys and keeps its own state. The App (app.py) only
decides which view is on screen and handles what works everywhere. To add a new screen: subclass View,
set `mode`, `tab`, `help` and `footer`, write draw() and key(), and register it in App.__init__."""

try:
    import curses
except ImportError:  # (screen.py explains)
    curses = None

from ..meta import norm

ENTER = (10, 13, getattr(curses, "KEY_ENTER", 343))


class View:
    mode = ""               # name of this view (App.go(mode) shows it)
    tab = "queue"           # tab highlighted while it's on screen
    help = []               # lines of the help (? key)
    footer = ""             # shortcut line at the bottom
    filterable = False      # / filters its list
    in_tabs = False         # one of the tabs (Tab/Shift+Tab, :, y and the playback keys work on it)

    def __init__(self, app):
        self.app, self.pl, self.lib = app, app.pl, app.pl.lib
        self.s = app.screen

    @property
    def P(self):
        return self.s.P

    def say(self, text):
        self.app.say(text)

    # --- drawing ---
    def draw(self, y, x, h, w):
        pass

    def side_width(self, w):
        """Width of the right panel (0: none)."""
        return 0

    def draw_side(self, y, x, h, w):
        pass

    def footer_text(self):
        return self.footer

    def busy(self):
        """Work in progress to show at the bottom ("⟳ lyrics 3/10"…)."""
        return []

    def animated(self):
        """Something moving on screen (it needs frequent redraws)."""
        return False

    def tick(self):
        """Redraw interval this view needs (ms)."""
        return 250

    # --- keys and mouse ---
    def key(self, k):
        pass

    def select(self, i):
        """The mouse picked row i of this view's list."""

    def cursor_index(self):
        """Row of the list that is selected (for the mouse wheel)."""
        return 0

    def activate(self):
        """Double click on a row: what Enter does."""
        self.key(10)


class ListView(View):
    """A list with a cursor and a filter (/): subclasses say what the items are (items) and which match
    a normalized text (matches); the cursor is the item's position in items()."""
    filterable = True

    def __init__(self, app):
        super().__init__(app)
        self.filter = ""
        self.cur = 0

    def items(self):
        return []

    def matches(self, item, f):
        return True

    def get_cur(self):
        return self.cur

    def set_cur(self, i):
        self.cur = i

    def visible(self, items=None):
        """Positions of the items that match the filter."""
        items = self.items() if items is None else items
        f = norm(self.filter)
        if not f:
            return list(range(len(items)))
        return [n for n, item in enumerate(items) if self.matches(item, f)]

    def fix_cursor(self, items=None):
        """Keeps the cursor on an item that the filter shows; returns the visible positions."""
        vis = self.visible(items)
        if vis and self.get_cur() not in vis:
            self.set_cur(vis[0])
        return vis

    def nav(self, delta, to=None):
        """Moves the cursor within what's visible (respects the filter)."""
        vis = self.visible()
        if not vis:
            return
        cur = self.get_cur()
        i = vis.index(cur) if cur in vis else 0
        if to == "first":
            i = 0
        elif to == "last":
            i = len(vis) - 1
        else:
            i = max(0, min(len(vis) - 1, i + delta))
        self.set_cur(vis[i])

    def nav_key(self, k):
        """Arrows, j/k, Home/End, PgUp/PgDn. Returns True if k was one of them."""
        if k in (curses.KEY_UP, ord("k")):
            self.nav(-1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.nav(1)
        elif k == curses.KEY_HOME:
            self.nav(0, "first")
        elif k == curses.KEY_END:
            self.nav(0, "last")
        elif k == curses.KEY_PPAGE:
            self.nav(-10)
        elif k == curses.KEY_NPAGE:
            self.nav(10)
        else:
            return False
        return True

    def select(self, i):
        vis = self.visible()
        if 0 <= i < len(vis):
            self.set_cur(vis[i])

    def cursor_index(self):
        vis, cur = self.visible(), self.get_cur()
        return vis.index(cur) if cur in vis else 0

    def filter_label(self, n, total):
        from ..i18n import _
        return _("filter: “{f}” · {n} of {total}", f=self.filter, n=n, total=total)


class SimpleList(View):
    """A list with only a cursor (attribute `cur`) over `count()` rows."""

    def __init__(self, app):
        super().__init__(app)
        self.cur = 0

    def count(self):
        return 0

    def select(self, i):
        self.cur = i

    def cursor_index(self):
        return self.cur

    def move(self, k):
        """↑/↓ (and j/k). Returns True if k was one of them."""
        n = self.count()
        if k in (curses.KEY_UP, ord("k")):
            self.cur = max(0, self.cur - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.cur = min(max(0, n - 1), self.cur + 1)
        else:
            return False
        return True
