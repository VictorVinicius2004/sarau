"""Album covers on the screen: downloading them in the background, drawing them with '▀' half blocks or as
real images (kitty graphics protocol), and keeping those images in place.

The prepared images are kept in small LRU caches: each real image is a few hundred KB of base64 text, and
browsing the albums used to keep one for every album seen, until sarau was closed."""

import collections
import os
import sys
import threading
import time

try:  # to draw the album cover in the terminal (optional)
    from PIL import Image
except ImportError:
    Image = None

from ..covers import cell_pixels, cover_path, cover_small, fetch_cover, graphics_supported, KITTY_CLEAR, kitty_image
from ..meta import norm
from .screen import rgb256

KEEP_IMAGES = 12    # real images (kitty) kept ready
KEEP_CELLS = 64     # covers drawn with characters kept ready


class LRU(collections.OrderedDict):
    def __init__(self, size):
        super().__init__()
        self.size = size

    def get(self, key, default=None):
        if key in self:
            self.move_to_end(key)
            return self[key]
        return default

    def put(self, key, value):
        self[key] = value
        self.move_to_end(key)
        while len(self) > self.size:
            self.popitem(last=False)


class Images:
    def __init__(self, screen):
        self.s = screen
        self.gfx = Image is not None and graphics_supported()  # cover as a real image
        self.ok = False                 # covers at all (256 colors and Pillow); set by setup()
        self.covers = {}                # (artist, album) normalized -> path, "pending" or missing (not tried)
        self.jobs, self.busy = collections.deque(), False
        self.stale = collections.deque()  # covers replaced by a larger version: their prepared images are old
        self.cells = LRU(KEEP_CELLS)    # (path, cols, rows) -> colors of each cell
        self.seq = LRU(KEEP_IMAGES)     # (path, cols, rows) -> kitty escape sequence
        self.want, self.shown = [], None
        self.cell_px = cell_pixels() if self.gfx else None
        self.edge = None

    def setup(self):
        self.ok = self.s.rich and Image is not None

    # --- which cover ---
    def cover_for(self, meta):
        """Path of the cover of the album in meta (the song's artist/album; requests the download in the
        background if it's not there yet), or None."""
        if not self.ok or not meta.get("artist") or not meta.get("album"):
            return None
        key = (norm(meta["artist"]), norm(meta["album"]))
        st = self.covers.get(key)
        if st is None and key not in self.covers:
            path = cover_path(meta["artist"], meta["album"])
            if os.path.exists(path):
                self.covers[key] = path
                if cover_small(path):  # old small cover: replace it with the larger one in the background
                    self.fetch((key, meta["artist"], meta["album"], meta.get("rgid"), True))
                return path
            self.covers[key] = "pending"
            self.fetch((key, meta["artist"], meta["album"], meta.get("rgid"), False))
            return None
        return st if st not in (None, "pending") else None

    def fetch(self, job):
        self.jobs.append(job)
        if not self.busy:
            self.busy = True
            threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        while self.jobs:
            key, artist, album, rgid, upgrade = self.jobs.pop()  # the most recent request first
            try:
                path = fetch_cover(artist, album, rgid, upgrade)
            except (OSError, ValueError):
                if not upgrade:
                    self.covers.pop(key, None)  # network error: try again later
                time.sleep(5)
                continue
            if upgrade:
                if not path:  # no larger version: the cover already there stays
                    continue
                self.stale.append(path)  # the image changed: the versions already prepared are old
            self.covers[key] = path
        self.busy = False

    # --- drawing ---
    def begin(self):
        """Start of a frame: no image requested yet."""
        while self.stale:
            path = self.stale.popleft()
            for cache in (self.seq, self.cells):
                for k in [k for k in cache if k[0] == path]:
                    del cache[k]
            self.shown = None
        self.want = []

    def draw(self, y, x, cols, rows, path):
        """Cover as a real image, if the terminal supports it; otherwise with '▀' half blocks
        (each cell = 2 pixels: top and bottom)."""
        s, P = self.s, self.s.P
        if self.gfx and path and path != "pending" and os.path.isfile(path):
            s.fill(y, x, rows, cols, P["artbg"])
            self.want.append((path, y, x, cols, rows))
            return
        cells = self._cells(path, cols, rows) if path else None
        if not cells:
            s.fill(y, x, rows, cols, P["artbg"])
            s.put(y + rows // 2, x + cols // 2 - 1, "♫", s.col(P["faint"], P["artbg"], bold=True))
            return
        for r, row in enumerate(cells):
            for c, (top, bot) in enumerate(row):
                s.put(y + r, x + c, "▀", s.col(top, bot))

    def _cells(self, path, cols, rows):
        key = (path, cols, rows)
        if key not in self.cells:
            try:
                im = Image.open(path).convert("RGB").resize((cols, rows * 2), Image.LANCZOS)
                im = im.quantize(colors=8).convert("RGB")  # few colors: they fit in the terminal's pairs
                px = im.load()
                cells = [[(rgb256(px[c, 2 * r]), rgb256(px[c, 2 * r + 1])) for c in range(cols)]
                         for r in range(rows)]
            except Exception:  # corrupted image etc.
                cells = None
            self.cells.put(key, cells)
        return self.cells.get(key)

    def hide(self):
        """Nothing should show over this frame (help or a report is open)."""
        self.want = []

    def no_scroll(self, h):
        """Keeps curses from scrolling the screen. When lines just move up or down (the lyrics advancing, a list
        scrolling), curses scrolls that part of the terminal instead of redrawing it, and the terminal takes the
        cover image along (it goes up and only gets back in place when it is placed again). idlok(False)
        doesn't turn this off in ncurses; what does is making no line on screen equal to a new one: redrawwin
        of a 1-column window blanks that column in curses' copy of the screen, so the lines never match
        (and curses only rewrites that one cell on the lines that changed)."""
        if not self.gfx:
            return
        if self.edge is None or self.edge.getmaxyx()[0] != h:
            self.edge = self.s.scr.derwin(h, 1, 0, 0)
        self.edge.redrawwin()

    def sync(self):
        """Shows the covers requested in this frame (only when something changed: no_scroll keeps them in place)."""
        if not self.gfx or (not self.want and not self.shown):
            return
        if self.want == self.shown:
            return
        out = [KITTY_CLEAR]
        for path, y, x, cols, rows in self.want:
            key = (path, cols, rows)
            if key not in self.seq:
                try:
                    self.seq.put(key, kitty_image(path, cols, rows, self.cell_px))
                except Exception:  # corrupted image etc.
                    self.seq.put(key, None)
            seq = self.seq.get(key)
            if seq:
                out.append(f"\0337\033[{y + 1};{x + 1}H" + seq)
        sys.stdout.write("".join(out))
        sys.stdout.flush()
        self.shown = self.want

    def clear(self):
        """Clears the images (before quitting or opening another program) and forces a redraw afterwards."""
        if self.gfx:
            sys.stdout.write(KITTY_CLEAR)
            sys.stdout.flush()
        self.shown = None

    def resized(self):
        self.shown = None  # positions changed: redraw the covers
        if self.gfx and cell_pixels() != self.cell_px:  # font changed (zoom): redo the images
            self.cell_px = cell_pixels()
            self.seq.clear()
