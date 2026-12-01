"""Drawing on the terminal with curses: colors, text, boxes and scrolling lists, plus the areas the mouse can
click (hits). It knows nothing about songs: the views use it to draw."""

import re

try:
    import curses
except ImportError:
    import sys
    sys.exit("This system's Python has no curses module (sarau's screen). "
             "Install your distribution's Python curses package (e.g. python3-curses).")


def rgb256(rgb):
    """RGB color -> closest color in the terminal's 256-color palette."""
    levels = (0, 95, 135, 175, 215, 255)
    idx = [min(range(6), key=lambda i: abs(levels[i] - c)) for c in rgb]
    cube = tuple(levels[i] for i in idx)
    gray_i = max(0, min(23, round((sum(rgb) / 3 - 8) / 10)))
    gray = 8 + 10 * gray_i
    dist = lambda a: sum((x - y) ** 2 for x, y in zip(a, rgb))
    if dist((gray,) * 3) < dist(cube):
        return 232 + gray_i
    return 16 + 36 * idx[0] + 6 * idx[1] + idx[2]


def fit(s, n):
    """s cut (with …) or padded to exactly n columns."""
    s = s or ""
    if n <= 0:
        return ""
    return (s if len(s) <= n else s[:max(0, n - 1)] + "…").ljust(n)


def plain_len(text):
    """Width of a shortcut line once its {braces} are gone."""
    return len(re.sub(r"[{}]", "", text))


class Screen:
    def __init__(self, scr):
        self.scr = scr
        self.P = {}
        self.rich = False
        self.hits = []          # clickable areas of the last drawn screen
        self.scroll = {}        # scroll position of each list, by its key

    def setup(self):
        curses.curs_set(0)
        curses.use_default_colors()
        self.rich = curses.COLORS >= 256
        if self.rich:
            self.P = dict(acc=81, green=114, yel=221, red=203, text=252, white=231, dim=245,
                          faint=241, border=239, selbg=237, tabbg=236, tabfg=16, artbg=235)
        else:  # terminal with few colors
            self.P = dict(acc=curses.COLOR_CYAN, green=curses.COLOR_GREEN, yel=curses.COLOR_YELLOW,
                          red=curses.COLOR_RED, text=-1, white=curses.COLOR_WHITE, dim=-1, faint=-1,
                          border=-1, selbg=curses.COLOR_BLUE, tabbg=-1, tabfg=curses.COLOR_BLACK, artbg=-1)
        self.pairs, self.next_pair, self.pairs_full = {}, 1, False
        try:
            curses.mousemask(curses.ALL_MOUSE_EVENTS)
            curses.mouseinterval(180)
        except curses.error:
            pass

    def begin(self):
        """Start of a frame: blank screen, no clickable areas yet."""
        if self.pairs_full:
            self.pairs, self.next_pair, self.pairs_full = {}, 1, False
        self.scr.erase()
        self.hits = []
        return self.scr.getmaxyx()

    def size(self):
        return self.scr.getmaxyx()

    def hit(self, *area):
        """A clickable area: (kind, y0, y1, x0, x1, extra…)."""
        self.hits.append(area)

    def col(self, fg=-1, bg=-1, bold=False):
        """Color attribute (fg, bg) — creates the color pair the first time (max. 255 pairs)."""
        n = self.pairs.get((fg, bg))
        if n is None:
            if self.next_pair > 255:
                self.pairs_full, n = True, 0
            else:
                n = self.next_pair
                try:
                    curses.init_pair(n, fg, bg)
                except curses.error:
                    n = 0
                self.pairs[(fg, bg)] = n
                self.next_pair += 1
        return curses.color_pair(n) | (curses.A_BOLD if bold else 0)

    def put(self, y, x, s, a=0, maxw=None):
        h, w = self.scr.getmaxyx()
        if not 0 <= y < h or x >= w or x < 0:
            return
        n = w - x - (1 if y == h - 1 else 0)  # the bottom-right corner can't be written
        if maxw is not None:
            n = min(n, maxw)
        if n > 0:
            try:
                # a null character makes curses raise ValueError (and close the program)
                self.scr.addnstr(y, x, s.replace("\0", ""), n, a)
            except curses.error:
                pass

    def put_help(self, y, x, text, maxw=None, bg=-1):
        """Shortcut line: {key} highlighted, description dimmer."""
        h, w = self.scr.getmaxyx()
        limit = x + (maxw if maxw is not None else w - x - 1)
        for n, part in enumerate(re.split(r"\{([^}]*)\}", text)):
            if x >= limit:
                break
            attr = self.col(self.P["acc"], bg, bold=True) if n % 2 else self.col(self.P["dim"], bg)
            self.put(y, x, part, attr, maxw=limit - x)
            x += len(part)

    def box(self, y, x, h, w, title="", right="", focus=True):
        if h < 2 or w < 4:
            return
        b = self.col(self.P["acc"] if focus else self.P["border"])
        self.put(y, x, "╭" + "─" * (w - 2) + "╮", b)
        for r in range(1, h - 1):
            self.put(y + r, x, "│", b)
            self.put(y + r, x + w - 1, "│", b)
        self.put(y + h - 1, x, "╰" + "─" * (w - 2) + "╯", b)
        if title:
            self.put(y, x + 2, f" {title} ", self.col(self.P["white"] if focus else self.P["dim"], bold=True),
                     maxw=w - 4)
        if right:
            rt = f" {right} "
            if len(rt) < w - len(title) - 8:
                self.put(y, x + w - 2 - len(rt), rt, self.col(self.P["dim"]))

    def fill(self, y, x, h, w, bg):
        for r in range(h):
            self.put(y + r, x, " " * w, self.col(-1, bg))

    def center(self, y, x, w, text, attr):
        text = text[:w]
        self.put(y, x + max(0, (w - len(text)) // 2), text, attr)

    def draw_rows(self, y, x, h, w, n, row, cursor, key):
        """Scrolling list of n rows; row(i) gives the segments [(text, color, bold), …] of row i, and is only
        called for the rows that fit on the screen. Saves the area for the mouse."""
        sc = self.scroll.get(key, 0)
        if cursor < sc:
            sc = cursor
        elif cursor >= sc + h:
            sc = cursor - h + 1
        sc = max(0, min(sc, max(0, n - h)))
        self.scroll[key] = sc
        self.hit("list", y, y + h - 1, x, x + w - 1, key, sc, n)
        for r in range(h):
            i = sc + r
            if i >= n:
                break
            bg = self.P["selbg"] if i == cursor else -1
            cx = x
            for text, fg, bold in row(i):
                if cx >= x + w:
                    break
                self.put(y + r, cx, text, self.col(fg, bg, bold), maxw=x + w - cx)
                cx += len(text)
            if bg != -1 and cx < x + w:
                self.put(y + r, cx, " " * (x + w - cx), self.col(-1, bg))
        if n > h:  # scroll bar
            bar_y = y + int((h - 1) * sc / max(1, n - h))
            for r in range(h):
                self.put(y + r, x + w, "┃" if y + r == bar_y else "│",
                         self.col(self.P["acc"] if y + r == bar_y else self.P["border"]))
