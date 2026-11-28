"""Animations that follow the music, shown in place of the queue (V key; e changes the effect).

They use the same audio that the card's bars read (player.Spectrum: the song decoded by ffmpeg),
so they react to the song itself: its frequency bands and its beats."""

import math
import random
import time

import numpy as np

from .i18n import _
from .player import Spectrum

STEPS_FIRE = " .,:;=+*#%@"
STEPS_PLASMA = " .:-=+*#%@"
STEPS_BARS = " ▁▂▃▄▅▆▇█"


def grad(pal, v):
    """Color at position v (0 to 1) of a list of colors."""
    return pal[int(min(0.999, max(0.0, v)) * len(pal))]


class Palette:
    def __init__(self, rich):
        self.rich = rich
        if rich:  # 256 colors
            self.cool = [23, 24, 25, 31, 32, 38, 39, 45, 51, 87, 123, 159, 195]
            self.cool_dark = [17, 17, 18, 23, 24, 24, 30]
            self.fire = [52, 88, 124, 160, 196, 202, 208, 214, 220, 226, 228, 230, 231]
            self.gray = [237, 239, 241, 243, 245, 247, 249, 251, 253, 255]
            self.hue = [196, 208, 220, 226, 154, 82, 46, 48, 50, 51, 39, 27, 21, 93, 129, 165, 201, 198]
            self.dancers = [81, 213, 221, 114, 208, 141]
            self.white, self.faint, self.dim = 231, 239, 245
        else:
            self.cool, self.fire, self.gray = [4, 6, 6, 7], [1, 1, 3, 3, 7], [7]
            self.cool_dark = [4]
            self.hue = [1, 3, 2, 6, 4, 5]
            self.dancers = [6, 5, 3, 2, 1, 4]
            self.white, self.faint, self.dim = 7, -1, -1


class Onset:
    """Beat in one band: energy above its recent average."""

    def __init__(self, k, cool):
        self.k, self.cool, self.avg, self.last = k, cool, 0.0, -9.0

    def update(self, e, t, dt):
        if t < self.last:  # went back in the song
            self.last = -9.0
        hit = e > self.avg * self.k + 0.04 and t - self.last > self.cool
        self.avg += (e - self.avg) * min(1.0, dt * 3)
        if hit:
            self.last = t
        return hit


class Frame:
    """What the effects get on each frame: the moment in the song and how it sounds."""


class Canvas:
    """Drawing on sarau's screen with a foreground color (the background stays the terminal's)."""

    def __init__(self, ui):
        self.ui = ui

    def put(self, y, x, s, color, bold=False):
        self.ui.put(y, x, s, self.ui.col(color, bold=bold))

    def row(self, y, x, chars, colors):
        """A line of characters, each with its color (None = empty); one put per run of the same color."""
        i, n = 0, len(chars)
        while i < n:
            c, j = colors[i], i
            while j < n and colors[j] == c:
                j += 1
            if c is not None:
                self.put(y, x + i, "".join(chars[i:j]), c)
            i = j


# ================= the effects =================

class Mirror:
    name = _("mirror")

    def __init__(self, P):
        self.P, self.v, self.peak, self.hold = P, None, None, None

    def draw(self, cv, y, x, h, w, f):
        """Big bars from bass (left) to treble (right), reflected below as if on a glossy floor; a line marks
        each bar's peak, holds it for a moment and then falls slowly."""
        P = self.P
        n = max(4, min(64, (w + 1) // 3))  # bars 2 columns wide, 1 apart
        if self.v is None or len(self.v) != n:
            self.v, self.peak, self.hold = np.zeros(n), np.zeros(n), np.zeros(n)
        self.v = np.maximum(f.bands(n), self.v - f.dt * 1.6)  # rises instantly and falls gradually
        up = self.v >= self.peak
        self.peak = np.where(up, self.v, self.peak)
        self.hold = np.where(up, 0.35, self.hold - f.dt)
        self.peak = np.where(self.hold < 0, np.maximum(self.v, self.peak - f.dt * 0.5), self.peak)
        half = max(1, h * 2 // 3)
        low, total = h - half, half * 8
        off = (w - (3 * n - 1)) // 2
        for r in range(half):  # r = 0 is the line just above the floor
            chars, colors = [" "] * w, [None] * w
            color = grad(P.cool, (r + 0.5) / half)
            for i in range(n):
                xx = off + 3 * i
                part = int(min(8, max(0, round(self.v[i] * total) - 8 * r)))
                if part:
                    chars[xx] = chars[xx + 1] = STEPS_BARS[part]
                    colors[xx] = colors[xx + 1] = color
                elif self.peak[i] > 0.02 and int(self.peak[i] * total) // 8 == r:
                    chars[xx] = chars[xx + 1] = "▁"
                    colors[xx] = colors[xx + 1] = P.white
            cv.row(y + half - 1 - r, x, chars, colors)
        for r in range(low):  # the reflection, shorter and darker
            chars, colors = [" "] * w, [None] * w
            color = grad(P.cool_dark, 1 - r / max(1, low))
            for i in range(n):
                xx = off + 3 * i
                part = int(min(8, max(0, round(self.v[i] * total * 0.5) - 8 * r)))
                if part:
                    chars[xx] = chars[xx + 1] = "█" if part >= 8 else "▀" if part >= 4 else "▔"
                    colors[xx] = colors[xx + 1] = color
            cv.row(y + half + r, x, chars, colors)


class Fire:
    name = _("fire")

    def __init__(self, P):
        self.P, self.heat, self.rng = P, None, np.random.default_rng()

    def draw(self, cv, y, x, h, w, f):
        """The "Doom fire": the bottom line is the spectrum (bass on the left) and each beat stokes the
        flame; the heat rises line by line, drifting sideways and cooling down."""
        if self.heat is None or self.heat.shape != (h + 1, w):
            self.heat = np.zeros((h + 1, w))
        heat, rng = self.heat, self.rng
        base = np.clip(f.bands(w) * 1.3 + f.bass * 0.4 + (0.3 if f.beat else 0), 0, 1)
        heat[h] = base * (0.6 + 0.4 * rng.random(w))
        cool = 1.3 / max(4, h)
        cols = np.arange(w)
        for r in range(h):
            heat[r, np.clip(cols + rng.integers(-1, 2, w), 0, w - 1)] = \
                np.maximum(0, heat[r + 1] - rng.random(w) * cool)
        n = len(STEPS_FIRE)
        for r in range(h):
            idx = np.minimum(n - 1, (heat[r] * n).astype(int))
            cv.row(y + r, x, [STEPS_FIRE[i] for i in idx],
                   [grad(self.P.fire, v) if i else None for v, i in zip(heat[r], idx)])


class Stars:
    name = _("stars")

    def __init__(self, P, n=320):
        self.P, self.rng, self.boost = P, np.random.default_rng(), 0.0
        self.x, self.y = self.rng.uniform(-1, 1, n), self.rng.uniform(-1, 1, n)
        self.z = self.rng.uniform(0.05, 1, n)

    def draw(self, cv, y, x, h, w, f):
        """Flying through a starfield: the speed follows the music's energy and each beat is a jolt."""
        P = self.P
        if f.beat:
            self.boost = 1.4
        self.boost = max(0.0, self.boost - f.dt * 4)
        self.z -= ((0.12 if f.playing else 0.0) + f.energy * 1.4 + self.boost) * f.dt
        sx = x + w / 2 + self.x / self.z * w * 0.25
        sy = y + h / 2 + self.y / self.z * h * 0.25
        gone = (self.z <= 0.02) | (sx < x) | (sx >= x + w) | (sy < y) | (sy >= y + h)
        k = int(gone.sum())
        if k:  # new stars far away
            self.x[gone], self.y[gone] = self.rng.uniform(-1, 1, k), self.rng.uniform(-1, 1, k)
            self.z[gone] = self.rng.uniform(0.7, 1, k)
        tint = self.boost > 0.5
        for i in np.argsort(-self.z):  # the far ones first, the near ones on top
            if gone[i]:
                continue
            z = self.z[i]
            ch = "✦" if z < 0.15 else "*" if z < 0.3 else "+" if z < 0.5 else "·" if z < 0.75 else "."
            cv.put(int(sy[i]), int(sx[i]), ch, grad(P.cool if tint and z < 0.5 else P.gray, 1 - z))


FIGURES = [  # 4 poses for each kind of dancer (3 lines of 5 characters)
    [[" \\o/ ", "  |  ", " / \\ "], [" _o_ ", "  |  ", " / \\ "], ["  o  ", " /|\\ ", " / \\ "],
     [" \\o_ ", "  |  ", " / > "]],
    [["  o/ ", " /|  ", " / \\ "], [" \\o  ", "  |\\ ", " / \\ "], ["  o/ ", " /|  ", " < \\ "],
     [" \\o  ", "  |\\ ", " / > "]],
    [["  o  ", " <|> ", " / \\ "], [" \\o/ ", "  |  ", " / \\ "], ["  o  ", " <|> ", " | | "],
     [" \\o/ ", "  |  ", "  |\\ "]],
    [["  o  ", " /|\\ ", " / \\ "], ["  o_ ", " /|  ", " / \\ "], [" _o  ", "  |\\ ", " / \\ "],
     [" \\o/ ", "  |  ", " / \\ "]],
]


class Dancers:
    name = _("dancers")
    BANDS = ["bass", "mid", "treble", "bass", "treble", "mid"]  # what each dancer dances to

    def __init__(self, P):
        self.P, self.d, self.notes, self.beats = P, [], [], 0

    def draw(self, cv, y, x, h, w, f):
        """A little party: each dancer changes pose on the beats of their band (bass, mids or treble),
        the speakers pulse with the bass, notes float up and the dance floor lights up with the spectrum."""
        P = self.P
        floor = y + h - 1
        side = 7 if w >= 50 else 0  # room for the speakers
        n = max(1, min(6, (w - 2 * side) // 10))
        if len(self.d) != n:
            self.d = [dict(fig=i % 4, pose=0, band=self.BANDS[i], color=P.dancers[i], flash=0.0, jump=0.0,
                           last=0.0) for i in range(n)]
        if f.beat:
            self.beats += 1
        for i in range(w // 3):  # string of lights on top
            lit = f.playing and (i + self.beats) % 3 == 0
            cv.put(y, x + 1 + i * 3, "•", P.hue[(i * 2 + self.beats * 3) % len(P.hue)] if lit else P.faint)
        if side and h >= 7:
            cone = "(●)" if f.bass > 0.55 else " ● " if f.bass > 0.25 else " • " if f.bass > 0.05 else " · "
            tweeter = "◉" if f.onsets["treble"] else "○"
            for sx in (x + 1, x + w - 6):
                for r, line in enumerate(("┌───┐", f"│ {tweeter} │", "│   │", "│   │", "└───┘")):
                    cv.put(floor - 5 + r, sx, line, P.dim)
                cv.put(floor - 2, sx + 1, cone, P.cool[-4] if f.bass > 0.25 else P.dim, bold=f.bass > 0.55)
        area = w - 2 * side
        for i, d in enumerate(self.d):
            cx = x + side + int((i + 0.5) * area / n)
            hit = f.onsets[d["band"]]
            # on the beat; or, if the band is quiet, slowly, so nobody stands still while the song plays
            if hit or (f.playing and f.energy > 0.08 and f.t - d["last"] > 0.9) or f.t < d["last"]:
                d["pose"] = (d["pose"] + 1) % len(FIGURES[d["fig"]])
                d["last"] = f.t
                if hit:
                    d["flash"] = 0.15
                    if d["band"] == "bass":
                        d["jump"] = 0.14
                    if random.random() < 0.5:
                        self.notes.append([cx, floor - 5.0, random.uniform(4, 8), random.choice("♪♫♬"), 0.0])
            d["flash"] -= f.dt
            d["jump"] -= f.dt
            top = floor - 3 - (1 if d["jump"] > 0 else 0)
            for r, line in enumerate(FIGURES[d["fig"]][d["pose"]]):
                cv.put(top + r, cx - 2, line, P.white if d["flash"] > 0 else d["color"], bold=d["flash"] > 0)
        for note in self.notes:  # notes floating up, swaying
            note[1] -= note[2] * f.dt
            note[4] += f.dt
        self.notes = [note for note in self.notes if note[1] > y + 1]
        for nx, ny, _speed, ch, age in self.notes:
            cv.put(int(ny), int(nx + math.sin(age * 5) * 1.5), ch, grad(P.gray, 1 - (floor - ny) / h * 0.8))
        tiles = max(1, w // 4)  # dance floor: tiles light up where the spectrum is strong
        vals = f.bands(tiles)
        colors = []
        for i in range(tiles):
            colors += [P.hue[(i * 3 + self.beats * 5) % len(P.hue)] if vals[i] > 0.3 else P.faint] * 4
        cv.row(floor, x, ["▀"] * w, colors[:w] + [P.faint] * (w - len(colors[:w])))


class Plasma:
    name = _("plasma")

    def __init__(self, P):
        self.P, self.phase, self.level, self.grid = P, 0.0, 0.0, None

    def draw(self, cv, y, x, h, w, f):
        """The demoscene plasma, in the album cover's colors: the music's energy sets its speed and
        brightness."""
        if self.grid is None or self.grid[0].shape != (h, w):
            X, Y = np.meshgrid(np.arange(w), np.arange(h) * 2.0)  # a character is about twice as tall as wide
            self.grid = (X, Y, np.sqrt((X - w / 2) ** 2 + (Y - h) ** 2))
        X, Y, R = self.grid
        self.level = max(f.energy * 1.6, self.level - f.dt * 0.8)
        self.phase += f.dt * (0.4 + self.level * 2.5)
        ph = self.phase
        v = (np.sin(X * 0.06 + ph) + np.sin(Y * 0.07 - ph * 0.7) + np.sin((X + Y) * 0.04 + ph * 1.3)
             + np.sin(R * 0.08 - ph * 1.8))
        bright = (np.sin(v * math.pi) + 1) / 2 * (0.3 + 0.7 * min(1.0, self.level))
        pal = f.colors or self.P.hue
        n, pn = len(STEPS_PLASMA), len(pal)
        ci = np.minimum(n - 1, (bright * n).astype(int))
        hi = (((v + 4) / 8 + ph * 0.03) % 1 * pn).astype(int) % pn
        for r in range(h):
            cv.row(y + r, x, [STEPS_PLASMA[i] for i in ci[r]],
                   [pal[j] if i else None for i, j in zip(ci[r], hi[r])])


EFFECTS = [Mirror, Fire, Stars, Dancers, Plasma]


class Visualizer:
    def __init__(self, rich):
        self.P = Palette(rich)
        self.effects = [E(self.P) for E in EFFECTS]
        self.cur = 0
        self.onsets = {"bass": Onset(1.35, 0.16), "mid": Onset(1.3, 0.2), "treble": Onset(1.3, 0.12)}
        self.at = 0.0
        self.cover = (None, None)     # (cover path, colors for the plasma)

    @property
    def name(self):
        return self.effects[self.cur].name

    def next(self, step=1):
        self.cur = (self.cur + step) % len(self.effects)

    def cover_colors(self, path, rgb256):
        """A cycle of the cover's main colors (dark → light → dark), for the plasma."""
        if path == self.cover[0]:
            return self.cover[1]
        colors = None
        try:
            from PIL import Image
            im = Image.open(path).convert("RGB").resize((48, 48)).quantize(colors=6).convert("RGB")
            rgbs = sorted({c for _n, c in im.getcolors(48 * 48)}, key=lambda c: sum(c))
            ramp = [rgb256(c) for c in rgbs]
            if len(set(ramp)) >= 3:
                colors = ramp + ramp[-2:0:-1]
        except Exception:  # no Pillow, corrupted image…
            colors = None
        self.cover = (path, colors)
        return colors

    def draw(self, ui, y, x, h, w, spec, t, playing, cover=None, rgb256=None):
        """Draws the current effect in the area; returns False if the song's audio hasn't been read yet."""
        now = time.monotonic()
        dt, self.at = min(0.2, now - self.at), now
        if spec.pcm is None:
            return False
        f = Frame()
        f.t, f.dt, f.playing = t, dt, playing
        f.bands = (lambda n: spec.bands(t, n)) if playing else (lambda n: np.zeros(n))
        b = f.bands(16)
        f.bass, f.mid, f.treble, f.energy = b[:3].mean(), b[5:10].mean(), b[11:].mean(), b.mean()
        f.onsets = {k: playing and o.update(getattr(f, k), t, dt) for k, o in self.onsets.items()}
        f.beat = f.onsets["bass"]
        f.colors = self.cover_colors(cover, rgb256) if cover and self.P.rich else None
        self.effects[self.cur].draw(Canvas(ui), y, x, h, w, f)
        return True
