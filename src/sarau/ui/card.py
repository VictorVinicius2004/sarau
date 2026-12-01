"""The "Now playing" card at the top: cover, name, artist/album, progress, status and the bars that follow
the music."""

import time

try:
    import numpy as np
except ImportError:
    np = None

from ..i18n import _
from ..player import fmt, REPEAT_LABELS


class Card:
    def __init__(self, app):
        self.app, self.pl, self.lib, self.s = app, app.pl, app.pl.lib, app.screen
        self.show_viz = True    # bars that follow the music (v key)
        self.viz, self.viz_at, self.viz_on_screen = None, 0.0, False

    def draw(self, y, w, h):
        """Draws the card; returns its height."""
        pl, lib, s = self.pl, self.lib, self.s
        P = s.P
        compact = h < 26
        art = self.app.images.ok and not compact and w >= 80
        ch = 10 if art else (5 if compact else 7)
        cur = pl.current()
        m = lib.meta.get(cur) or {}
        icon, icol = (("■", P["dim"]) if pl.stopped or pl.finished else ("⏸", P["yel"]) if pl.paused
                      else ("▶", P["green"]))
        state = _("Nothing playing") if pl.stopped else _("Paused") if pl.paused else \
            (_("End of queue") if pl.finished else _("Now playing"))
        s.box(y, 0, ch, w, state, right="" if pl.stopped else
              _("song {pos} of {total}", pos=pl.pos + 1, total=len(pl.order)))
        x = 2
        if art:
            self.app.images.draw(y + 1, 2, 16, 8, None if pl.stopped else self.app.images.cover_for(m))
            x = 20
        iw = w - x - 2
        self.viz_on_screen = False
        vw = self.draw_viz(y + 1, x + iw, 3 if art else 2, iw, cur) if not (compact or pl.stopped) else 0
        tw = iw - vw  # width for the name and the artist
        sub = "  ·  ".join(v for v in (lib.artist(cur), lib.album(cur), m.get("year")) if v) or \
            _("unknown artist and album")
        if pl.stopped:
            sub = _("choose a playlist, artist or album and press Enter (or space to play the queue)") if lib.manual \
                else _("no songs yet — download some on the Download tab")
        lines = {"title": 1, "sub": 2, "bar": 4, "chips": 6, "src": 7} if art else \
            ({"title": 1, "sub": 1, "bar": 2, "chips": 3, "src": 3} if compact else
             {"title": 1, "sub": 2, "bar": 3, "chips": 4, "src": 5})
        s.put(y + lines["title"], x, f"{icon} ", s.col(icol, bold=True))
        s.hit("pause", y + lines["title"], y + lines["title"], x, x + 1)
        title = _("No song playing") if pl.stopped else lib.name(cur)
        s.put(y + lines["title"], x + 2, title, s.col(P["white"], bold=True), maxw=tw - 2)
        if compact:
            s.put(y + 1, x + 4 + len(title), "  " + sub, s.col(P["acc"]), maxw=max(0, iw - len(title) - 4))
        else:
            s.put(y + lines["sub"], x + 2, sub, s.col(P["acc"]), maxw=tw - 2)
        # progress bar
        by = y + lines["bar"]
        t0, t1 = fmt(pl.time), fmt(pl.duration)
        bw = max(10, iw - len(t0) - len(t1) - 6)
        frac = min(1, pl.time / pl.duration) if pl.duration else 0
        filled = int(bw * frac)
        bx = x + 2 + len(t0) + 1
        s.put(by, x + 2, t0, s.col(P["text"]))
        s.put(by, bx, "━" * filled, s.col(P["acc"], bold=True))
        s.put(by, bx + filled, "●", s.col(P["white"], bold=True))
        s.put(by, bx + filled + 1, "─" * max(0, bw - filled - 1), s.col(P["faint"]))
        s.put(by, bx + bw + 1, t1, s.col(P["dim"]))
        s.hit("seek", by, by, bx, bx + bw - 1)
        # status: shuffle, repeat, volume
        cy, cx = y + lines["chips"], x + 2
        chips = [("shuffle", "⇄ " + _("shuffle"), pl.shuffle),
                 ("repeat", "↻ " + _("repeat {mode}", mode=REPEAT_LABELS[pl.repeat]), pl.repeat_mode() != "off")]
        for (name, text, on), key in zip(chips, ("s", "r")):
            s.put(cy, cx, text, s.col(P["acc"] if on else P["faint"], bold=on))
            s.hit(name, cy, cy, cx, cx + len(text) - 1)
            s.put_help(cy, cx + len(text) + 1, "{" + key + "}")  # the key that toggles it
            cx += len(text) + 6
        vol = max(0, min(100, pl.volume))
        n = round(vol / 10)
        s.put(cy, cx, "vol ", s.col(P["dim"]))
        s.put(cy, cx + 4, "▮" * n, s.col(P["acc"]))
        s.put(cy, cx + 4 + n, "▯" * (10 - n), s.col(P["faint"]))
        s.put(cy, cx + 15, f"{pl.volume}%", s.col(P["dim"]))
        s.put_help(cy, cx + 17 + len(str(pl.volume)), "{-}/{+}")
        src = "" if pl.stopped else _("from: {what}", what=pl.label())
        if compact:
            s.put(cy, cx + 24 + len(str(pl.volume)), "   " + src, s.col(P["dim"]),
                  maxw=max(0, w - cx - 27 - len(str(pl.volume))))
        else:
            s.put(y + lines["src"], x + 2, src, s.col(P["dim"]), maxw=iw - 2)
        return ch

    def draw_viz(self, y, right, rows, iw, cur):
        """Bars from bass (left) to treble (right), ending at column 'right'.
        Returns the width taken (0 if nothing was drawn)."""
        pl, s, spec = self.pl, self.s, self.app.spec
        self.viz_on_screen = False
        if not (spec and self.show_viz) or iw < 70:
            return 0
        n = min(24, (iw // 3) // 2)
        vw = n * 2
        spec.load(self.lib.path(cur))
        now = time.monotonic()
        dt, self.viz_at = min(0.2, now - self.viz_at), now
        playing = not (pl.paused or pl.finished)
        target = spec.bands(pl.position(), n) if playing else None
        if target is None:
            target = np.zeros(n)
        prev = self.viz if self.viz is not None and len(self.viz) == n else np.zeros(n)
        self.viz = np.maximum(target, prev - dt * 1.6)  # rises instantly and falls gradually
        self.viz_on_screen = playing or self.viz.any()
        steps, total = " ▁▂▃▄▅▆▇█", rows * 8
        x0 = right - vw + 1
        attr = s.col(s.P["acc"])
        for i, v in enumerate(self.viz.tolist()):
            fill = round(v * total)
            for r in range(rows):  # r = 0 is the bottom row
                part = max(0, min(8, fill - 8 * r))
                if part:
                    s.put(y + rows - 1 - r, x0 + 2 * i, steps[part], attr)
        return vw + 2
