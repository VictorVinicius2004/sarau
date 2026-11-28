"""Animations that follow the music, shown in place of the queue (V key; e changes the effect).

They use the same audio that the card's bars read (player.Spectrum: the song decoded by ffmpeg),
so they react to the song itself: its frequency bands and its beats. The calm ones at the end (aurora, lava
lamp, fireflies, moon) don't: they move slowly and steadily, in soft purples, whatever the song does.

Except for the mirror, they are drawn in halftone: each character is a dot whose size shows how bright that
spot is ( ·∙•●), over a faint grid of dots."""

import math
import random
import time

import numpy as np

from .i18n import _
from .player import Spectrum

STEPS_BARS = " ▁▂▃▄▅▆▇█"
DOTS = " ·∙•●"                      # halftone: from no dot to the biggest one
DOTS_ARR = np.array(list(DOTS))
GRID_ARR = np.array(["·"] + list(DOTS[1:]))   # the same, with the grid's dot in the empty cells
NONE = -9                           # "no color" in the color arrays (-1 is the terminal's color)


def grad(pal, v):
    """Color at position v (0 to 1) of a list of colors."""
    return pal[int(min(0.999, max(0.0, v)) * len(pal))]


def part(pal, a, b):
    """The stretch of a list of colors from position a to b (0 to 1), never empty: works for the long palettes
    and for the short ones of terminals with few colors."""
    n = len(pal)
    i = min(n - 1, int(a * n))
    return pal[i:max(i + 1, int(round(b * n)))]


def strength(c):
    """How much a color of the 256-color palette shows on a black background (0 to 255): its strongest
    channel, so a pure red or blue counts as strong as it looks."""
    if c < 16:
        return 255 if c > 8 or c == 7 else 0 if c in (0, 8) else 205
    if c >= 232:
        return 8 + 10 * (c - 232)
    c -= 16
    levels = (0, 95, 135, 175, 215, 255)
    return max(levels[c // 36], levels[c // 6 % 6], levels[c % 6])


def is_gray(c):
    """Is this color of the 256-color palette a gray (or black or white)?"""
    if c < 16:
        return c in (0, 7, 8, 15)
    if c >= 232:
        return True
    c -= 16
    return c // 36 == c // 6 % 6 == c % 6


def ramp(pal, v):
    """grad for a whole array: the color of each value."""
    pal = np.asarray(pal)
    return pal[np.clip((np.asarray(v) * len(pal)).astype(int), 0, len(pal) - 1)]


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
            self.purple = [17, 54, 55, 56, 57, 93, 99, 135, 141, 183]
            self.pink = [53, 89, 125, 132, 168, 175, 211, 218]
            self.blue = [17, 18, 19, 20, 26, 62, 68, 69]
            self.planets = [246, 222, 39, 203, 216, 229, 117]
            self.white, self.faint, self.dim, self.grid = 231, 239, 245, 235
            # the calm effects' soft tones: lavender, dusk (deep violet to rose) and mint
            self.lavender = [54, 55, 61, 97, 98, 104, 140, 141, 146, 183, 189]
            self.dusk = [17, 54, 90, 96, 132, 133, 169, 175, 182, 218]
            self.mint = [23, 29, 30, 36, 37, 43, 79, 115, 122, 158]
        else:
            self.cool, self.fire, self.gray = [4, 6, 6, 7], [1, 1, 3, 3, 7], [7]
            self.cool_dark = [4]
            self.hue = [1, 3, 2, 6, 4, 5]
            self.dancers = [6, 5, 3, 2, 1, 4]
            self.purple, self.pink, self.blue = [4, 5, 5, 7], [5, 5, 1, 7], [4]
            self.planets = [7, 3, 4, 1, 3, 3, 6]
            self.white, self.faint, self.dim = 7, -1, -1
            self.grid = None  # without dark grays the grid would be as bright as the drawing
            self.lavender, self.dusk, self.mint = [5, 5, 7], [4, 5, 5, 7], [6, 6, 2, 7]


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
    """Drawing on sarau's screen with a foreground color (the background stays the terminal's), only inside
    the animation's area."""

    def __init__(self, ui, y, x, h, w):
        self.ui, self.area = ui, (y, x, h, w)

    def put(self, y, x, s, color, bold=False):
        ay, ax, ah, aw = self.area
        if not ay <= y < ay + ah:
            return
        if x < ax:
            s, x = s[ax - x:], ax
        s = s[:max(0, ax + aw - x)]
        if s:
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

    def dots(self, v, color, grid=None):
        """Halftone over the whole area: v (h × w, 0 to 1) is the size of each dot and color the color of each
        one (an array of the same shape or a single color); empty cells get the grid's faint dot (if any)."""
        ay, ax, h, w = self.area
        n = len(DOTS)
        idx = np.minimum(n - 1, (np.clip(v, 0, 1) * n).astype(int))
        chars = (GRID_ARR if grid is not None else DOTS_ARR)[idx]
        cols = np.where(idx > 0, color, NONE)
        for r in range(h):
            self.row(ay + r, ax, chars[r].tolist(), [grid if c == NONE else c for c in cols[r].tolist()])


class Field:
    """An image of the area to draw in halftone: brightness (v) and color of each cell. Coordinates in
    "pixels": a character is 1 wide and 2 tall, so circles come out round."""

    def __init__(self, h, w):
        self.h, self.w = h, w
        self.v = np.zeros((h, w))
        self.c = np.full((h, w), NONE)
        self.X, self.Y = coords(h, w)

    def plot(self, px, py, val, pal):
        """Points (pixel coordinates) with their brightness, colored by pal according to the brightness;
        each cell keeps the brightest point."""
        col = np.asarray(px).astype(int)
        row = (np.asarray(py) / 2).astype(int)
        ok = (col >= 0) & (col < self.w) & (row >= 0) & (row < self.h)
        tmp = np.zeros((self.h, self.w))
        np.maximum.at(tmp, (row[ok], col[ok]), np.broadcast_to(val, col.shape)[ok])
        self.layer(tmp, ramp(pal, tmp))

    def layer(self, v, c, mask=None):
        """Lays v/c over what is already there: wins where it is brighter (or wherever mask says)."""
        m = v > self.v if mask is None else mask
        self.v = np.where(m, v, self.v)
        self.c = np.where(m, c, self.c)

    def disc(self, cx, cy, r, val, color, light=None):
        """A filled ball of radius r (pixels); light = (dx, dy) toward the light: the lit side is brighter."""
        X, Y = self.X, self.Y
        d = np.sqrt((X - cx) ** 2 + (Y - cy) ** 2)
        m = d <= r + 0.5
        if not m.any():
            return
        if light is not None:
            shade = 0.55 + 0.45 * np.clip(((X - cx) * light[0] + (Y - cy) * light[1]) / max(r, 1) + 0.3, 0, 1)
        else:
            shade = 1.0 - 0.35 * np.clip(d / max(r, 1), 0, 1)
        self.layer(val * shade, color, mask=m)

    def draw(self, cv, grid):
        cv.dots(self.v, self.c, grid)


_COORDS = {}


def coords(h, w):
    """Pixel coordinates of the center of each cell (cached per size)."""
    if (h, w) not in _COORDS:
        if len(_COORDS) > 8:
            _COORDS.clear()
        X, Y = np.meshgrid(np.arange(w) + 0.5, (np.arange(h) + 0.5) * 2.0)
        _COORDS[(h, w)] = (X, Y)
    return _COORDS[(h, w)]


class Noise:
    """Smooth value noise (a grid of random values, interpolated), repeating every n units."""

    def __init__(self, rng, n=64):
        self.t, self.m = rng.random((n, n)), n - 1

    def __call__(self, X, Y):
        xi, yi = np.floor(X), np.floor(Y)
        fx, fy = X - xi, Y - yi
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        x0, y0 = xi.astype(int) & self.m, yi.astype(int) & self.m
        x1, y1 = (x0 + 1) & self.m, (y0 + 1) & self.m
        t = self.t
        a = t[y0, x0] + (t[y0, x1] - t[y0, x0]) * fx
        b = t[y1, x0] + (t[y1, x1] - t[y1, x0]) * fx
        return a + (b - a) * fy

    def fbm(self, X, Y, octaves=4):
        """Layers of noise, each twice as fine and half as strong: clouds. Still repeats every n units in X."""
        s, amp, tot = 0.0, 0.5, 0.0
        for _o in range(octaves):
            s = s + amp * self(X, Y)
            tot += amp
            X, Y, amp = X * 2 + 17, Y * 2.03 + 9.7, amp * 0.5
        return s / tot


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
        self.level, self.flare = 0.0, 0.0
        self.sparks = np.zeros((0, 4))  # x, y (in lines), vertical speed, life

    def draw(self, cv, y, x, h, w, f):
        """The "Doom fire", following the song: the bottom line is the spectrum (bass on the left), so the strong
        frequencies make columns of flame; how loud the music is sets how high the flame climbs (embers when it's
        quiet, up to the top in a loud part) and each beat makes it flare up and throws sparks, more with more
        bass, from where the spectrum is strongest."""
        if self.heat is None or self.heat.shape != (h + 1, w):
            self.heat = np.zeros((h + 1, w))
            self.sparks = np.zeros((0, 4))
        heat, rng = self.heat, self.rng
        self.level = max(min(1.0, f.energy * 1.5), self.level - f.dt * 1.5)  # rises at once, falls quickly
        if f.beat:
            self.flare = 1.0
        self.flare = max(0.0, self.flare - f.dt * 2.5)
        spec = f.bands(w)
        base = np.clip(spec ** 0.8 * 1.3 + f.bass * 0.3 + self.flare * 0.5, 0, 1)
        if not f.playing:
            base = base + 0.25  # paused: a few embers stay lit
        # how far the heat travels before cooling down: low embers when quiet, high when loud, and part of the
        # height kept for the beats, so each one makes the flame jump
        reach = 0.12 + 0.5 * self.level + 0.55 * self.flare
        cool = 1.4 / (max(4, h) * reach)
        cols = np.arange(w)
        for _step in range(2):  # the heat rises two lines per frame, so the flame answers the music at once
            heat[h] = base * (0.65 + 0.35 * rng.random(w))
            for r in range(h):
                heat[r, np.clip(cols + rng.integers(-1, 2, w), 0, w - 1)] = \
                    np.maximum(0, heat[r + 1] - rng.random(w) * cool)
        if f.beat:  # sparks, from the top of the flame where the spectrum is strongest
            n = int(4 + f.bass * 30)
            weight = base + 1e-3
            col = rng.choice(w, n, p=weight / weight.sum())
            hot = heat[:h, col] > 0.3
            top = np.where(hot.any(axis=0), hot.argmax(axis=0), h - 1).astype(float)
            new = np.column_stack([col + rng.uniform(-0.5, 0.5, n), top, rng.uniform(h * 0.5, h * 1.2, n),
                                   rng.uniform(0.6, 1, n)])
            self.sparks = np.vstack([self.sparks, new])[-300:]
        sp = self.sparks
        if len(sp):
            sp[:, 1] -= sp[:, 2] * f.dt
            sp[:, 0] += rng.uniform(-1, 1, len(sp)) * f.dt * 8  # they flicker sideways
            sp[:, 2] *= 1 - f.dt * 0.8  # and slow down
            sp[:, 3] -= f.dt * 0.9
            self.sparks = sp = sp[(sp[:, 3] > 0) & (sp[:, 1] >= 0)]
        show = heat[:h].copy()
        if len(sp):
            ok = (sp[:, 0] >= 0) & (sp[:, 0] < w)
            np.maximum.at(show, (sp[ok, 1].astype(int), sp[ok, 0].astype(int)), 0.45 + sp[ok, 3] * 0.55)
        cv.dots(show, ramp(self.P.fire, show), self.P.grid)


class Stars:
    name = _("stars")

    def __init__(self, P, n=150):
        self.P, self.rng, self.boost, self.level, self.phase = P, np.random.default_rng(), 0.0, 0.0, 0.0
        self.x, self.y = self.rng.uniform(-1, 1, n), self.rng.uniform(-1, 1, n)
        self.z = self.rng.uniform(0.05, 1, n)
        self.noise = Noise(self.rng)

    def draw(self, cv, y, x, h, w, f):
        """Flying through a starfield: the speed follows the music's energy and each beat is a jump to warp,
        with the stars stretching into streaks; purple clouds rush past and the glow at the center pulses
        with the bass."""
        P = self.P
        if f.beat:
            self.boost = 1.4
        self.boost = max(0.0, self.boost - f.dt * 3)
        self.level = max(f.bass, self.level - f.dt * 1.5)
        speed = (0.12 if f.playing else 0.02) + f.energy * 1.4 + self.boost
        self.z -= speed * f.dt
        F = Field(h, w)
        cx, cy, size = w / 2, h, min(w, 2 * h)
        # the clouds: noise in polar coordinates, moving outward (the angle goes around the noise exactly once)
        self.phase += f.dt * (0.2 + speed * 1.5)
        dx, dy = F.X - cx, F.Y - cy
        R = np.sqrt(dx * dx + dy * dy)
        A = (np.arctan2(dy, dx) / (2 * math.pi) + 0.5) * 64
        cloud = self.noise.fbm(A, np.log1p(R) * 2.2 - self.phase, 3)
        cloud = np.clip((cloud - 0.56) * 3.5, 0, 1) * np.clip(R / (size * 0.12), 0, 1) * (0.55 + 0.6 * self.level)
        core = np.exp(-(R / (size * (0.06 + 0.05 * self.level))) ** 2) * (0.7 + 0.6 * self.level)
        purple = np.maximum(cloud * 0.85, core)
        F.layer(purple, ramp(P.purple, purple * 0.8 + 0.2))
        # the stars: each one a streak from where it is to where it was a moment ago (longer at warp speed)
        zt = self.z[:, None] + np.linspace(0, speed * 0.1, 8)[None, :]
        sx = cx + self.x[:, None] / zt * size * 0.5
        sy = cy + self.y[:, None] / zt * size * 0.5
        z = self.z
        gone = (z <= 0.02) | (sx[:, 0] < 0) | (sx[:, 0] >= w) | (sy[:, 0] < 0) | (sy[:, 0] >= 2 * h)
        bright = np.clip(1.15 - z, 0.2, 1)[:, None] * np.linspace(1, 0.2, 8)[None, :]
        keep = ~gone
        F.plot(sx[keep].ravel(), sy[keep].ravel(), bright[keep].ravel(),
               part(P.cool, 0.25, 1) if self.boost > 0.5 else P.gray)
        k = int(gone.sum())
        if k:  # new stars far away
            self.x[gone], self.y[gone] = self.rng.uniform(-1, 1, k), self.rng.uniform(-1, 1, k)
            self.z[gone] = self.rng.uniform(0.7, 1, k)
        F.draw(cv, P.grid)


# the dancers' poses: 5 × 5 dots, the number is the size of the dot (4 = the head)
POSES = [
    ["2 4 2", " 232 ", "  3  ", " 2 2 ", "2   2"],  # 0 arms up
    ["  4  ", "23332", "  3  ", " 2 2 ", " 2 2 "],  # 1 arms out
    ["  4  ", " 232 ", "2 3 2", " 2 2 ", " 2 2 "],  # 2 arms down
    ["2 4  ", " 2332", "  3  ", " 2 2 ", " 2  2"],  # 3 one arm up, kicking
    ["     ", "2 4 2", " 232 ", " 2 2 ", "2   2"],  # 4 crouched
    ["  4 2", " 23  ", "2 3  ", " 2 22", " 2   "],  # 5 knee up
]
POSES += [[line[::-1] for line in p] for p in (POSES[3], POSES[5])]  # 6, 7: the same, mirrored
FIGURES = [[0, 1, 2, 1], [3, 6, 3, 4], [1, 0, 4, 0], [5, 7, 2, 0]]  # the dance of each kind of dancer


class Dancers:
    name = _("dancers")
    BANDS = ["bass", "mid", "treble", "bass", "treble", "mid"]  # what each dancer dances to

    def __init__(self, P):
        self.P, self.d, self.bubbles, self.beats = P, [], [], 0

    def draw(self, cv, y, x, h, w, f):
        """A little party: each dancer changes pose on the beats of their band (bass, mids or treble),
        the speakers pulse with the bass, bubbles float up and the dance floor lights up with the spectrum."""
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
            cv.put(y, x + 1 + i * 3, "●" if lit else "·", P.hue[(i * 2 + self.beats * 3) % len(P.hue)] if lit
                   else P.faint)
        if side and h >= 8:
            for sx in (x + 1, x + w - 6):  # speakers: a box of dots, the tweeter and the woofer
                top = floor - 5
                for r in range(5):
                    for c in range(5):
                        if r in (0, 4) or c in (0, 4):
                            cv.put(top + r, sx + c, "·", P.faint)
                cv.put(top + 1, sx + 2, "●" if f.onsets["treble"] else "∙", P.white if f.onsets["treble"] else P.dim)
                for c in (1, 2, 3):
                    v = f.bass * 1.5 - (0.45 if c != 2 else 0)
                    i = int(min(4, max(1, v * 5)))
                    cv.put(top + 2, sx + c, DOTS[i], grad(P.cool, 0.72) if f.bass > 0.25 else P.dim,
                           bold=f.bass > 0.55)
                    cv.put(top + 3, sx + c, DOTS[max(1, i - 1)], grad(P.cool, 0.64) if f.bass > 0.25 else P.dim)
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
                        self.bubbles.append([cx + random.choice((-1, 1)), floor - 6.0, random.uniform(4, 8), 0.0,
                                             d["color"]])
            d["flash"] -= f.dt
            d["jump"] -= f.dt
            flash = d["flash"] > 0
            top = floor - 5 - (1 if d["jump"] > 0 else 0)
            for r, line in enumerate(POSES[FIGURES[d["fig"]][d["pose"]]]):
                for c, ch in enumerate(line):
                    if ch != " ":
                        cv.put(top + r, cx - 2 + c, DOTS[min(4, int(ch) + flash)], P.white if flash else d["color"],
                               bold=flash)
        for b in self.bubbles:  # bubbles floating up, swaying and shrinking
            b[1] -= b[2] * f.dt
            b[3] += f.dt
        self.bubbles = [b for b in self.bubbles if b[1] > y + 1 and b[3] < 2.5]
        for bx, by, _speed, age, color in self.bubbles:
            cv.put(int(by), int(bx + math.sin(age * 5) * 1.5), DOTS[max(1, 4 - int(age * 1.4))], color)
        tiles = max(1, w // 4)  # dance floor: the dots grow and light up where the spectrum is strong
        vals = f.bands(tiles)
        chars, colors = [], []
        for i in range(tiles):
            lit = vals[i] > 0.3
            chars += [DOTS[min(4, 1 + int(vals[i] * 4))]] * 4
            colors += [P.hue[(i * 3 + self.beats * 5) % len(P.hue)] if lit else P.faint] * 4
        chars += ["·"] * (w - len(chars))
        colors += [P.faint] * (w - len(colors))
        cv.row(floor, x, chars[:w], colors[:w])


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
        pal = np.asarray(f.colors or self.P.hue)
        hi = (((v + 4) / 8 + ph * 0.03) % 1 * len(pal)).astype(int) % len(pal)
        cv.dots(bright, pal[hi], self.P.grid)


class Planets:
    name = _("planets")
    # distance (fraction of the biggest orbit), size, band that makes it grow, has rings
    PLANETS = [(0.2, 0.8, 15, False), (0.32, 1.1, 12, False), (0.45, 1.2, 9, False), (0.57, 1.0, 7, False),
               (0.72, 2.2, 3, False), (0.86, 1.8, 5, True), (1.0, 1.4, 1, False)]
    TILT = 0.4  # how flat the orbits look

    def __init__(self, P):
        self.P, self.rng, self.boost, self.level = P, np.random.default_rng(), 0.0, 0.0
        self.angle = self.rng.uniform(0, 2 * math.pi, len(self.PLANETS))
        self.stars = None

    def draw(self, cv, y, x, h, w, f):
        """A solar system: the sun pulses with the bass, the planets speed up with the music and each beat
        pushes them; each planet swells with its own band and Saturn's rings shine with the treble."""
        P = self.P
        if f.beat:
            self.boost = 1.0
        self.boost = max(0.0, self.boost - f.dt * 2)
        self.level = max(f.bass, self.level - f.dt * 2)
        F = Field(h, w)
        if self.stars is None or self.stars[0].shape != (h, w):
            self.stars = (self.rng.random((h, w)) < 0.012, self.rng.random((h, w)))
        cx, cy = w / 2, h
        big = min(w / 2 - 4, (h - 2) / self.TILT)
        scale = max(0.6, min(w, 2 * h) / 60)
        sky, phase = self.stars
        tw = 0.22 + 0.2 * (np.sin(f.t * 2 + phase * 40) > 0.6)  # twinkling
        F.layer(np.where(sky, tw, 0), grad(P.gray, 0.25))
        bands = f.bands(16)
        speed = (0.25 if f.playing else 0.05) + f.energy * 1.6 + self.boost * 1.2
        for i, (dist, _size, _band, _ring) in enumerate(self.PLANETS):  # the orbits: rings of tiny dots
            self.angle[i] += f.dt * speed * 0.35 / dist ** 1.5
            th = np.linspace(0, 2 * math.pi, int(big * dist * 7) + 8)
            F.plot(cx + np.cos(th) * big * dist, cy + np.sin(th) * big * dist * self.TILT, 0.21, [grad(P.gray, 0.25)])
        order = sorted(range(len(self.PLANETS)), key=lambda i: math.sin(self.angle[i]))
        sun_drawn = False
        for i in order:
            dist, size, band, ring = self.PLANETS[i]
            s = math.sin(self.angle[i])
            if s > 0 and not sun_drawn:  # the planets behind first, then the sun, then the ones in front
                self.sun(F, cx, cy, scale)
                sun_drawn = True
            px = cx + math.cos(self.angle[i]) * big * dist
            py = cy + s * big * dist * self.TILT
            r = scale * (0.7 + 0.9 * size) * (1 + 0.45 * bands[band]) * (1 + 0.15 * s)
            light = (cx - px, cy - py)
            n = math.hypot(*light) or 1
            if ring:
                self.ring(F, px, py, r, f.treble, back=True)
            F.disc(px, py, r, 0.95, P.planets[i], light=(light[0] / n, light[1] / n))
            if ring:
                self.ring(F, px, py, r, f.treble, back=False)
        if not sun_drawn:
            self.sun(F, cx, cy, scale)
        F.draw(cv, P.grid)

    def sun(self, F, cx, cy, scale):
        R = scale * 5 * (1 + 0.35 * self.level + 0.15 * self.boost)
        d = np.sqrt((F.X - cx) ** 2 + (F.Y - cy) ** 2)
        a = np.arctan2(F.Y - cy, F.X - cx)
        flick = 0.6 + 0.4 * np.sin(a * 7 + time.monotonic() * 3) * np.sin(a * 3 - time.monotonic() * 2)
        corona = np.clip((R * 1.9 - d) / (R * 0.9), 0, 1) * 0.55 * flick * (0.6 + 0.6 * self.level)
        v = np.where(d <= R, 1.05 - 0.45 * (d / R) ** 2, corona)
        F.layer(v, ramp(part(self.P.fire, 0.33, 1), v), mask=v > 0.05)

    def ring(self, F, px, py, r, treble, back):
        th = np.linspace(math.pi if back else 0, 2 * math.pi if back else math.pi, 40)
        for k in (1.7, 2.1):
            F.plot(px + np.cos(th) * r * k, py + np.sin(th) * r * k * 0.3, 0.45 + 0.5 * min(1, treble * 2),
                   part(self.P.gray, 0.3, 1))


def figure_eight(n=1200, sub=8):
    """The figure-eight orbit of three equal masses (Chenciner and Montgomery): the positions of the three
    bodies over one period, n samples."""
    T = 6.32591398
    p = [[0.97000436, -0.24308753], [-0.97000436, 0.24308753], [0.0, 0.0]]
    v3 = [-0.93240737, -0.86473146]
    v = [[-v3[0] / 2, -v3[1] / 2], [-v3[0] / 2, -v3[1] / 2], list(v3)]

    def acc():
        a = [[0.0, 0.0], [0.0, 0.0], [0.0, 0.0]]
        for i in range(3):
            for j in range(i + 1, 3):
                dx, dy = p[j][0] - p[i][0], p[j][1] - p[i][1]
                r3 = (dx * dx + dy * dy) ** 1.5
                a[i][0] += dx / r3
                a[i][1] += dy / r3
                a[j][0] -= dx / r3
                a[j][1] -= dy / r3
        return a

    dt = T / (n * sub)
    out = np.zeros((n, 3, 2))
    a = acc()
    for s in range(n * sub):  # leapfrog: keeps the orbit's energy, so it doesn't drift
        if s % sub == 0:
            out[s // sub] = p
        for i in range(3):
            v[i][0] += a[i][0] * dt / 2
            v[i][1] += a[i][1] * dt / 2
            p[i][0] += v[i][0] * dt
            p[i][1] += v[i][1] * dt
        a = acc()
        for i in range(3):
            v[i][0] += a[i][0] * dt / 2
            v[i][1] += a[i][1] * dt / 2
    return out


class Gravity:
    name = _("gravity")
    BANDS = ["bass", "mid", "treble"]

    def __init__(self, P):
        self.P, self.orbit, self.phase, self.boost = P, None, 0.0, 0.0
        self.level = [0.0, 0.0, 0.0]
        self.pals = [part(P.fire, 0.4, 0.8), part(P.cool, 0.25, 1), part(P.pink, 0.25, 1)]

    def draw(self, cv, y, x, h, w, f):
        """Three bodies pulling on each other, chasing each other along a figure eight (a real solution of
        the three-body problem): the music's energy sets the speed and the length of their trails, and each
        body glows on the beats of its band (bass, mids, treble)."""
        P = self.P
        if self.orbit is None:
            self.orbit = figure_eight()
        Q, n = self.orbit, len(self.orbit)
        if f.beat:
            self.boost = 1.0
        self.boost = max(0.0, self.boost - f.dt * 2.5)
        self.phase = (self.phase + f.dt / 7 * ((0.3 if f.playing else 0.05) + f.energy * 2.2 + self.boost)) % 1
        F = Field(h, w)
        ext = np.abs(Q).max(axis=(0, 1))
        s = min((w - 6) / (2 * ext[0]), (2 * h - 6) / (2 * ext[1]))
        cx, cy = w / 2, h
        F.plot(cx + Q[:, 0, 0] * s, cy - Q[:, 0, 1] * s, 0.21, [grad(P.gray, 0.15)])  # the path, faint
        i0 = int(self.phase * n)
        L = int(n * (0.06 + min(0.14, f.energy * 0.3)))
        idx = (i0 - np.arange(L)) % n
        fade = (1 - np.arange(L) / L) ** 1.3
        for b in range(3):
            e = getattr(f, self.BANDS[b])
            self.level[b] = max(e + (0.5 if f.onsets[self.BANDS[b]] else 0), self.level[b] - f.dt * 2)
            px, py = cx + Q[idx, b, 0] * s, cy - Q[idx, b, 1] * s
            val = fade * (0.6 + 0.4 * min(1, self.level[b]))
            wide = fade > 0.5  # the newest part of the trail is thicker
            F.plot(np.concatenate([px, px[wide] - 1, px[wide] + 1]),
                   np.concatenate([py, py[wide], py[wide]]),
                   np.concatenate([val, val[wide] * 0.6, val[wide] * 0.6]), self.pals[b])
            F.disc(px[0], py[0], 1.5 + 2.5 * min(1, self.level[b]), 1.0,
                   P.white if self.level[b] > 0.8 else self.pals[b][-1])
        F.draw(cv, P.grid)


class Nebula:
    name = _("nebula")

    def __init__(self, P):
        self.P, self.rng, self.t, self.level, self.size = P, np.random.default_rng(), 0.0, 0.0, None
        self.noise = Noise(self.rng)
        self.flash = 0.0

    def stars_for(self, h, w):
        """Small stars (position, phase, brightness) and a few big young ones, for this size."""
        r = self.rng
        n = max(10, h * w // 25)
        self.small = (r.integers(0, h, n), r.integers(0, w, n), r.uniform(0, 2 * math.pi, n), r.random(n))
        self.big = [(int(r.integers(2, max(3, h - 2))), int(r.integers(4, max(5, w - 4))), r.uniform(0, 2 * math.pi))
                    for _k in range(max(2, min(6, h * w // 600)))]
        self.size = (h, w)

    def draw(self, cv, y, x, h, w, f):
        """A teal, magenta and gold nebula swirling slowly around its center, faster near the middle, with
        young stars glowing inside it: the music's energy sets how fast it swirls, the bass makes the gas
        thicker and brighter, and the stars twinkle and the big ones flare on the treble."""
        P = self.P
        if self.size != (h, w):
            self.stars_for(h, w)
        self.level = max(f.bass * 1.3, self.level - f.dt * 0.8)
        if f.onsets["treble"]:
            self.flash = 1.0
        self.flash = max(0.0, self.flash - f.dt * 2.5)
        self.t += f.dt * ((1.0 if f.playing else 0.3) + f.energy * 5)
        t, nz = self.t, self.noise
        X, Y = coords(h, w)
        dx, dy = (X - w / 2) / w, (Y - h) / w
        rr = np.sqrt(dx * dx + dy * dy)
        a = t * 0.02 + 0.5 * math.sin(t * 0.09) / (0.3 + rr)  # the swirl: turns more near the middle
        ca, sa = np.cos(a), np.sin(a)
        px, py = (dx * ca - dy * sa) * 5 + t * 0.03, (dx * sa + dy * ca) * 5
        qx, qy = nz.fbm(px, py, 3), nz.fbm(px + 5.2, py + 1.3, 3)  # bends the gas into wisps…
        d = nz.fbm(px + 3 * qx + 11, py + 3 * qy, 4)
        hsel = nz.fbm(px * 0.6 + qx * 1.5 + 9, py * 0.6 + 4, 2)  # …and the colors follow the same wisps
        lv = min(1.0, self.level)
        dens = np.clip((d - (0.36 - 0.08 * lv)) * 2.1, 0, 1)
        v = np.clip(dens * (0.8 + qy * 0.5) * (0.7 + 0.35 * lv), 0, 1)
        teal, mag, gold = ramp(part(P.cool, 0.1, 1), v), ramp(P.pink, v), ramp(part(P.fire, 0.3, 0.9), v)
        F = Field(h, w)
        F.layer(v, np.where(hsel < 0.42, teal, np.where(hsel < 0.56, mag, gold)))
        sy, sx, ph, br = self.small  # small stars twinkle, hidden where the gas is dense
        tw = 0.5 + 0.5 * np.sin(t * (0.8 + br * 2) + ph)
        sv = np.where(tw > 0.3, 0.22 + 0.25 * tw + 0.4 * self.flash * (br > 0.5), 0)
        ok = (sv > 0) & (F.v[sy, sx] < 0.5)
        F.v[sy[ok], sx[ok]] = sv[ok]
        F.c[sy[ok], sx[ok]] = np.where(br[ok] > 0.5, P.white, grad(P.gray, 0.6))
        for by, bx, bph in self.big:  # big young stars with a flaring cross
            p = 0.6 + 0.4 * math.sin(t * 1.1 + bph) + 0.4 * self.flash
            cells = [(by, bx, 1.0)]
            if p > 0.45:
                cells += [(by, bx - 1, 0.5), (by, bx + 1, 0.5), (by - 1, bx, 0.4), (by + 1, bx, 0.4)]
            if p > 0.8:
                cells += [(by, bx - 2, 0.25), (by, bx + 2, 0.25)]
            for cy_, cx_, val in cells:
                if 0 <= cy_ < h and 0 <= cx_ < w:
                    F.v[cy_, cx_], F.c[cy_, cx_] = val, P.white if val > 0.8 else grad(P.cool, 0.9)
        F.draw(cv, P.grid)


class City:
    name = _("city")
    STREET, EYE, FAR = 3.0, 1.6, 70.0  # half the street's width, eye height and how far one sees

    def __init__(self, P):
        self.P, self.rng, self.z, self.boost, self.glow = P, np.random.default_rng(), 0.0, 0.0, 0.0
        self.clock = 0.0
        self.b = {-1: [], 1: []}  # buildings on each side: [start, end, distance from the middle, height, seed]

    def build(self):
        for side, lst in self.b.items():
            while not lst or lst[-1][1] < self.z + self.FAR:
                z = (lst[-1][1] if lst else self.z - 5) + self.rng.choice([0, 0, 0.6, 2.5])
                lst.append([z, z + self.rng.uniform(4, 12), self.STREET + self.rng.choice([0, 0, 0.8, 2.0]),
                            self.rng.uniform(3, 14), int(self.rng.integers(1 << 20))])
            while lst and lst[0][1] < self.z - 1:
                lst.pop(0)

    def draw(self, cv, y, x, h, w, f):
        """Flying down a street between buildings, swaying and bobbing a little: the music's energy sets the
        speed and each beat pushes forward; the windows light up with the spectrum, the buildings' edges glow
        cyan or magenta and the glow at the end of the street pulses with the bass."""
        P = self.P
        if f.beat:
            self.boost = 1.0
        self.boost = max(0.0, self.boost - f.dt * 2.5)
        self.glow = max(f.bass, self.glow - f.dt * 1.5)
        self.z += f.dt * ((1.0 if f.playing else 0.2) + f.energy * 16 + self.boost * 8)
        self.build()
        self.clock += f.dt
        cam = 0.8 * math.sin(self.clock * 0.3)  # the camera sways sideways and bobs up and down
        eye = self.EYE + 0.4 * math.sin(self.clock * 0.4)
        fl, hz = w * 0.5, h * 2 * 0.42  # focal length and horizon, in pixels
        U = (np.arange(w) + 0.5 - w / 2) / fl
        B = np.array([[side] + b for side in (-1, 1) for b in self.b[side]])
        side, z0, z1, x0, H, seed = B.T
        z0, z1, nb = z0 - self.z, z1 - self.z, len(B)
        x0 = x0 - side * cam  # distance from the camera, which is off the middle of the street
        magenta = seed % 10 < 3
        su = side[None, :] * U[:, None]  # > 0 where the column looks toward that building's side
        with np.errstate(divide="ignore", invalid="ignore"):
            zs = np.where(su > 1e-6, x0[None, :] / su, np.inf)
        zs = np.where((zs >= z0) & (zs <= z1) & (zs > 0.3), zs, np.inf)  # hits the wall along the street
        xf = su * z0[None, :]
        zf = np.where((z0 > 0.3) & (xf >= x0) & (xf <= x0 + 12), z0[None, :] + 0 * xf, np.inf)  # the front
        allz = np.concatenate([zs, zf], axis=1)
        k = allz.argmin(axis=1)
        zh = allz[np.arange(w), k]
        hit = np.isfinite(zh)
        bi, front = k % nb, k >= nb
        zh = np.where(hit, zh, 1e9)
        top = hz - (H[bi] - eye) * fl / zh
        bot = hz + eye * fl / zh
        along = np.where(front, xf[np.arange(w), bi], zh + self.z)  # where on the wall, for the windows
        X, Y = coords(h, w)
        wall = hit[None, :] & (Y >= top[None, :]) & (Y <= bot[None, :])
        yw = eye - (Y - hz) * zh[None, :] / fl  # height of each cell on the wall
        fog = np.clip(1.15 - zh / self.FAR * 1.2, 0.3, 1)[None, :]
        floor_n, wcol = np.floor(yw), np.floor(along / 1.3)[None, :]
        window = wall & ((yw % 1) > 0.35) & ((yw % 1) < 0.75) & ((along / 1.3 % 1) > 0.2)[None, :] \
            & ((along / 1.3 % 1) < 0.8)[None, :] & (yw > 0.7)
        hsh = (seed[bi][None, :] + floor_n * 7919 + wcol * 104729).astype(np.int64)
        bands = f.bands(16)
        lit = window & (hsh % 3 == 0) & (bands[hsh % 16] > 0.35)
        key = np.where(hit, bi * 2 + front, -1)  # an edge where one building or face gives way to another
        diff = key[1:] != key[:-1]
        left = zh[:-1] <= zh[1:]
        edge_col = np.zeros(w, bool)
        edge_col[:-1] |= diff & left
        edge_col[1:] |= diff & ~left
        edge = wall & (edge_col[None, :] | (Y - top[None, :] < 2.2))
        F = Field(h, w)
        face = np.where(front, 0.75, 0.55)[None, :] * fog
        v = np.where(window, 0.22, face)
        c = np.where(window, grad(P.blue, 0.15), ramp(P.blue, fog))
        v = np.where(lit, 0.95, np.where(edge, np.maximum(fog, 0.6), v))
        edge_c = np.where(magenta[bi][None, :], ramp(part(P.pink, 0.4, 1), fog), ramp(part(P.cool, 0.4, 1), fog))
        c = np.where(lit, grad(P.fire, 0.65), np.where(edge, edge_c, c))
        F.layer(np.where(wall, v, 0), c, mask=wall)
        below = ~wall & (Y > hz + 0.5)  # the street: lines across and along it
        with np.errstate(divide="ignore"):
            zr = np.where(below, eye * fl / np.maximum(Y - hz, 1e-3), 1e9)
        xr, zw, px = U[None, :] * zr + cam, zr + self.z, zr / fl  # px: how much of the street one pixel covers
        across = np.abs((zw / 4 + 0.5) % 1 - 0.5) * 4 < px * 1.6
        grid = (np.abs(np.abs(xr) - 1.5) < px * 0.8) | (np.abs(np.abs(xr) - self.STREET) < px * 0.8)  # lanes, curbs
        middle = (np.abs(xr) < px * 0.8) & (zw % 3 < 1.5)  # the dashed line in the middle, in magenta
        sfog = np.clip(1.2 - zr / self.FAR * 1.4, 0, 1)
        sv = np.where(below & (across | grid | middle), sfog * (0.6 + 0.4 * self.boost * across), 0)
        F.layer(sv, np.where(middle, ramp(part(P.pink, 0.4, 1), sfog), ramp(part(P.cool, 0.15, 0.7), sfog)),
                mask=sv > 0.05)
        above = ~wall & (Y <= hz + 0.5)
        sky = np.clip(1 - (hz - Y) / (h * 0.7), 0, 1) * 0.4  # the sky gets lighter toward the horizon
        F.layer(np.where(above, sky, 0), ramp(part(P.purple, 0, 0.6), sky * 2.5), mask=above & (sky > 0.05))
        # the glow at the end of the street
        d = np.sqrt((X - w / 2) ** 2 + (Y - hz) ** 2)
        g = np.exp(-(d / (min(w, 2 * h) * (0.1 + 0.06 * self.glow))) ** 2) * (0.6 + 0.7 * self.glow)
        F.layer(np.where(above, g, 0), ramp(P.purple, g * 0.8 + 0.2), mask=above & (g > 0.05))
        F.draw(cv, P.grid)


class Pool:
    name = _("pool")

    def __init__(self, P):
        self.P, self.noise, self.t, self.level, self.wave = P, Noise(np.random.default_rng()), 0.0, 0.0, 0.0

    def ridge(self, X, Y, seed):
        """Light gathers where the noise crosses its middle: thin bright lines."""
        n = self.noise(X + seed * 7.3, Y + seed * 3.1) * 0.8 + self.noise(X * 2.1 + seed * 5.7, Y * 2.1) * 0.2
        return (1 - np.minimum(1, np.abs(n - 0.5) * 2.5)) ** 7

    def draw(self, cv, y, x, h, w, f):
        """The bottom of a tiled pool with the light dancing on it (caustics): the music's energy sets how fast
        the water moves, the bass makes the light brighter and each beat makes a wave that bends the tiles."""
        P = self.P
        self.level = max(f.bass * 1.4, self.level - f.dt * 1.2)
        if f.beat:
            self.wave = 1.0
        self.wave = max(0.0, self.wave - f.dt * 1.5)
        self.t += f.dt * ((0.35 if f.playing else 0.15) + f.energy * 2.2)
        t = self.t
        X, Y = coords(h, w)
        xs, ys = X - 0.5, Y / 2 - 0.5  # column and line
        wx, wy = xs * 0.09, ys * 0.19
        w1, w2 = np.sin(wy * 1.3 + t * 0.9) * 0.35, np.cos(wx * 1.1 - t * 0.7) * 0.35
        L = self.ridge(wx + w1 + t * 0.12, wy + w2 - t * 0.05, 3) \
            + self.ridge(wx * 1.3 - w2 - t * 0.09, wy * 1.3 + w1 + t * 0.1, 11) * 0.8
        base = 0.3 + 0.08 * np.sin(wx * 0.8 + wy * 1.3 + t * 0.3)
        v = np.minimum(0.999, base + L * (0.3 + 0.35 * min(1.0, self.level)))
        amp = 0.35 + 0.5 * self.wave
        ripple = np.sin(xs * 0.2 + t * 1.5) * amp + np.sin(ys * 0.45 - t * 1.1) * amp
        grout = ((np.floor(xs + ripple) % 8 == 0) | (np.floor(ys + ripple * 0.5) % 4 == 0)) & (v < 0.42)
        cv.dots(np.where(grout, 0.42, v), np.where(grout, grad(P.cool_dark, 0.99), ramp(P.cool, v)))


class Waves:
    name = _("waves")

    def __init__(self, P):
        self.P, self.rng, self.phase, self.hue, self.level, self.rings = P, np.random.default_rng(), 0.0, 0.0, 0.0, []

    def palette(self, vivid):
        """The cover's most striking colors, there and back (so the bands don't jump from the last to the
        first). A black-and-white cover gets its own tones, grays up to white; without a cover, sarau's
        own calm cyans."""
        P = self.P
        if vivid and all(is_gray(c) for c in vivid):
            vivid = part(P.gray, 0.3, 1) if P.rich else vivid
        elif not vivid:
            vivid = part(P.cool, 0.3, 1)
        return np.array(vivid + vivid[-2:0:-1] if len(vivid) > 2 else vivid)

    def draw(self, cv, y, x, h, w, f):
        """Waves spreading from the center, in bands of the album cover's main colors (calm cyans when there's
        no cover): the music's energy sets how fast they travel and the bass makes them taller. Each beat throws
        a strong ring of its own color (the mids and the treble throw thinner ones) and the center pulses with
        the bass."""
        P = self.P
        self.level = max(f.bass * 1.3, self.level - f.dt * 1.2)
        self.phase += f.dt * ((0.8 if f.playing else 0.2) + f.energy * 5)
        self.hue = (self.hue + f.dt * (0.03 + f.energy * 0.15)) % 1
        X, Y = coords(h, w)
        size = min(w, 2 * h)
        R = np.sqrt((X - w / 2) ** 2 + (Y - h) ** 2)
        far = math.hypot(w / 2, h) + size * 0.1
        # the steady ripples: their color follows the distance, so the bands of color travel outward too
        k = 2 * math.pi / (size * 0.11)
        env = (0.35 + 0.45 * min(1.0, self.level)) * np.exp(-R / (size * 0.9))
        v = (0.5 + 0.5 * np.sin(R * k - self.phase * 4)) * env
        pal = self.palette(getattr(f, "vivid", None))
        band = ((R / size * 0.9 - self.hue - self.phase * 0.05) % 1 * len(pal)).astype(int) % len(pal)
        c = pal[band]
        for band_name, strength, width in (("bass", 1.0, 0.035), ("mid", 0.65, 0.02), ("treble", 0.5, 0.012)):
            if f.onsets[band_name]:
                self.rings.append([0.0, (self.hue + self.rng.random() * 0.5) % 1,
                                   strength * (0.6 + min(1.0, getattr(f, band_name) * 1.5)), width * size])
        speed = size * (0.35 + f.energy * 0.8)
        for ring in self.rings:
            ring[0] += f.dt * speed
        self.rings = [r for r in self.rings if r[0] < far]
        for rad, hue, strength, width in self.rings:  # the rings thrown by the beats
            rv = strength * np.exp(-((R - rad) / max(1.0, width)) ** 2) * (1 - rad / far)
            win = rv > v
            v = np.where(win, rv, v)
            c = np.where(win, pal[int(hue * len(pal)) % len(pal)], c)
        core = np.exp(-(R / (size * (0.03 + 0.03 * self.level))) ** 2) * (0.6 + 0.5 * self.level)
        win = core > v
        cv.dots(np.where(win, core, v), np.where(win, P.white, c), P.grid)


# ================= the calm effects =================
# They don't follow the music: slow, steady movements in soft purples, lavenders and mints, for when one
# wants something to look at that doesn't shake. They keep moving at the same pace when the song is paused.

class Aurora:
    name = _("aurora")
    calm = True

    def __init__(self, P):
        self.P, self.rng, self.t, self.size = P, np.random.default_rng(), 0.0, None
        self.noise = Noise(self.rng)

    def draw(self, cv, y, x, h, w, f):
        """Northern lights: curtains of mint light turning lavender as they rise, waving slowly over a sky of
        faint stars that twinkle gently."""
        P, nz = self.P, self.noise
        self.t += f.dt
        t = self.t
        if self.size != (h, w):
            r = self.rng
            n = max(8, h * w // 45)
            self.stars = (r.integers(0, h, n), r.integers(0, w, n), r.uniform(0, 2 * math.pi, n))
            self.size = (h, w)
        X, Y = coords(h, w)
        H = 2.0 * h
        F = Field(h, w)
        sy, sx, ph = self.stars
        sv = np.zeros((h, w))
        sv[sy, sx] = 0.22 + 0.16 * np.sin(t * 0.5 + ph)
        F.layer(sv, grad(P.gray, 0.45))
        glow = np.clip(Y / H - 0.6, 0, 1) * 0.7  # a violet glow low in the sky
        F.layer(glow, ramp(part(P.lavender, 0, 0.35), glow * 2.5), mask=glow > 0.2)
        xs = X[0]
        for i, (low, reach, power) in enumerate(((0.68, 0.6, 1.3), (0.8, 0.35, 0.85))):
            # where each curtain hangs, how bright each stretch of it is and its fine vertical rays, all drifting
            base = H * (low + 0.16 * (nz(xs * 0.012 + t * 0.025 + i * 13, i * 7 + t * 0.008) - 0.5)
                        + 0.04 * np.sin(xs * 0.045 + t * 0.15 + i * 2))
            patch = np.clip((nz(xs * 0.025 - t * 0.04 + i * 5, 3 + i + t * 0.015) - 0.1) * 1.8, 0, 1)
            rays = 0.6 + 0.4 * nz(xs * 0.3 + t * 0.12, 20 + i * 9)
            above = base[None, :] - Y
            length = H * reach
            prof = np.where(above >= 0, np.exp(-above / length), np.exp(-(above / 2.5) ** 2))
            v = np.minimum(1, prof * (patch * rays * power)[None, :])
            q = np.clip(above / length, 0, 1)
            c = np.where(q < 0.4, ramp(part(P.mint, 0.3, 1), v), ramp(part(P.lavender, 0.35, 1), v))
            F.layer(v, c)
        F.draw(cv, P.grid)


class Lava:
    name = _("lava lamp")
    calm = True

    def __init__(self, P, n=7):
        r = np.random.default_rng()
        self.P, self.t = P, r.uniform(0, 100)
        # each blob: place across, size, speed, phase of its rise and fall and of its sway
        self.blobs = np.column_stack([r.uniform(0.15, 0.85, n), r.uniform(0.6, 1.1, n), r.uniform(0.05, 0.1, n),
                                      r.uniform(0, 2 * math.pi, n), r.uniform(0, 2 * math.pi, n)])

    def draw(self, cv, y, x, h, w, f):
        """A lava lamp: blobs of rose-violet wax rising and sinking slowly, merging and coming apart, with a
        pool of wax resting at the bottom."""
        P = self.P
        self.t += f.dt
        t = self.t
        X, Y = coords(h, w)
        W, H = float(w), 2.0 * h
        size = min(W, H)
        fld = np.zeros((h, w))
        for bx, rs, sp, ph, ph2 in self.blobs:
            cx = W * (bx + 0.07 * math.sin(t * sp * 1.7 + ph2))
            cy = H * (0.5 - 0.45 * math.cos(t * sp + ph))
            r = size * 0.13 * rs * (1 + 0.12 * math.sin(t * 0.25 + ph2))
            fld += r * r / ((X - cx) ** 2 + (Y - cy) ** 2 + 1)
        fld += 1.3 * np.exp(-(H - Y) / (size * 0.07))  # the pool at the bottom
        body = fld >= 1
        v = np.where(body, 0.6 + 0.4 * np.clip((fld - 1) / 2.5, 0, 1), np.clip((fld - 0.45) * 0.8, 0, 0.42))
        c = np.where(body, ramp(part(P.dusk, 0.45, 1), v), ramp(part(P.lavender, 0, 0.45), v / 0.42))
        cv.dots(v, c, P.grid)


class Fireflies:
    name = _("fireflies")
    calm = True

    def __init__(self, P, n=36):
        r = np.random.default_rng()
        self.P, self.t, self.noise = P, 0.0, Noise(r)
        self.x, self.y = r.random(n), r.random(n)
        self.ph, self.sp = r.uniform(0, 2 * math.pi, n), r.uniform(0.5, 1.0, n)
        self.kind = r.integers(0, 3, n)

    def draw(self, cv, y, x, h, w, f):
        """Fireflies of lavender, mint and rose drifting slowly upward through a violet mist, each one glowing
        and dimming at its own gentle pace."""
        P, nz = self.P, self.noise
        self.t += f.dt
        t = self.t
        X, Y = coords(h, w)
        W, H = float(w), 2.0 * h
        size = min(W, H)
        F = Field(h, w)
        mist = np.clip((nz.fbm(X * 0.02 + t * 0.015, Y * 0.03 - t * 0.01, 3) - 0.45) * 1.6, 0, 1) * 0.42
        F.layer(mist, ramp(part(P.lavender, 0, 0.4), mist / 0.42), mask=mist > 0.2)
        pals = (part(P.lavender, 0.5, 1), part(P.mint, 0.5, 1), part(P.dusk, 0.6, 1))
        px = W * ((self.x + 0.05 * np.sin(t * 0.11 * self.sp + self.ph)) % 1)
        py = H * ((self.y - t * 0.01 * self.sp) % 1.1) - H * 0.05
        glow = 0.5 + 0.5 * np.sin(t * 0.45 * self.sp + self.ph * 3)
        for i in range(len(px)):
            r = size * (0.03 + 0.03 * glow[i])
            d2 = (X - px[i]) ** 2 + (Y - py[i]) ** 2
            if d2.min() > (3 * r) ** 2:
                continue
            v = (0.3 + 0.7 * glow[i]) * np.exp(-d2 / (r * r))
            F.layer(v, np.where(v > 0.85, P.white, ramp(pals[self.kind[i]], v)))
        F.draw(cv, P.grid)


class Moon:
    name = _("moon")
    calm = True

    def __init__(self, P):
        r = np.random.default_rng()
        self.P, self.t, self.noise = P, r.uniform(0, 100), Noise(r)

    def draw(self, cv, y, x, h, w, f):
        """The moon over a calm sea at night: thin clouds drift slowly past it, and its light trembles on the
        water in a path of glints."""
        P, nz = self.P, self.noise
        self.t += f.dt
        t = self.t
        X, Y = coords(h, w)
        W, H = float(w), 2.0 * h
        size = min(W, H * 1.6)
        hz = H * 0.6
        cx, cy, r = W * 0.68, hz * 0.42, size * 0.12
        F = Field(h, w)
        sky = Y < hz
        dusk = np.clip(Y / hz - 0.6, 0, 1) * 1.0  # rose light low in the sky
        F.layer(np.where(sky, dusk, 0), ramp(part(P.dusk, 0.2, 0.8), dusk / 0.4), mask=sky & (dusk > 0.15))
        d = np.sqrt((X - cx) ** 2 + (Y - cy) ** 2)
        halo = np.where(d > r, 0.5 * np.exp(-(d - r) / (size * 0.12)), 0)
        F.layer(halo, ramp(part(P.lavender, 0.2, 0.8), halo * 2))
        face = 0.6 + 0.4 * nz(X * 0.2 + 40, Y * 0.2 + 40)  # the moon's darker seas
        F.layer(np.where(d <= r + 0.5, face, 0), ramp(part(P.lavender, 0.6, 1), (face - 0.6) / 0.4), mask=d <= r + 0.5)
        cloud = np.clip((nz.fbm(X * 0.018 + t * 0.012, Y * 0.04 + 3, 3) - 0.56) * 3, 0, 1)
        cl = sky & (cloud > 0.15)
        F.layer(np.where(cl, 0.4 + 0.25 * cloud, 0), ramp(part(P.lavender, 0.15, 0.6), cloud))  # thin: the moon shows
        sea = ~sky
        p = np.clip((Y - hz) / (H - hz), 0, 1)  # 0 at the horizon, 1 at the bottom
        k = 1 / (p + 0.08)  # perspective: the waves look smaller far away
        wave = nz(X * 0.15 / k + t * 0.03, Y * 0.09 * k - t * 0.12)
        lines = np.where(wave > 0.58, 0.42 + 0.2 * p, 0)
        path = np.exp(-((X - cx) / (r * (0.5 + 1.6 * p))) ** 2)
        glint = np.clip((nz(X * 0.4 + t * 0.05, Y * 0.15 * k - t * 0.25 + 7) - 0.45) * 3, 0, 1) * path
        v = np.where(sea, np.maximum(lines, glint), 0)
        c = np.where(glint >= lines, ramp(part(P.lavender, 0.5, 1), glint), ramp(part(P.blue, 0.3, 1), lines * 2))
        F.layer(v, c, mask=sea & (v > 0.1))
        F.draw(cv, P.grid)


EFFECTS = [Mirror, Fire, Stars, Dancers, Plasma, Planets, Gravity, Nebula, City, Pool, Waves,
           Aurora, Lava, Fireflies, Moon]


class Visualizer:
    def __init__(self, rich):
        self.P = Palette(rich)
        self.effects = [E(self.P) for E in EFFECTS]
        self.cur = 0
        self.onsets = {"bass": Onset(1.35, 0.16), "mid": Onset(1.3, 0.2), "treble": Onset(1.3, 0.12)}
        self.at = 0.0
        self.cover = (None, None, None)  # (cover path, colors for the plasma, vivid colors for the waves)

    @property
    def name(self):
        return self.effects[self.cur].name

    def next(self, step=1):
        self.cur = (self.cur + step) % len(self.effects)

    def cover_colors(self, path, rgb256):
        """The cover's colors: a cycle of its main colors (dark → light → dark), for the plasma, and its most
        striking colors (see vivid), for the waves."""
        if path == self.cover[0]:
            return self.cover[1:]
        colors = vivid = None
        try:
            from PIL import Image
            small = Image.open(path).convert("RGB").resize((48, 48))
            im = small.quantize(colors=6).convert("RGB")
            rgbs = sorted({c for _n, c in im.getcolors(48 * 48)}, key=lambda c: sum(c))
            ramp_ = [rgb256(c) for c in rgbs]
            if len(set(ramp_)) >= 3:
                colors = ramp_ + ramp_[-2:0:-1]
            vivid = self.vivid(small.quantize(colors=16).convert("RGB").getcolors(48 * 48), rgb256)
        except Exception:  # no Pillow, corrupted image…
            colors = vivid = None
        self.cover = (path, colors, vivid)
        return colors, vivid

    @staticmethod
    def vivid(counted, rgb256, n=6):
        """Up to n colors that stand out in the cover: each one weighed by how much of the cover it takes and by
        how saturated and bright it is, without the ones too dark to see on the black background; in the
        order of the rainbow, so the bands go smoothly from one to the next. None if there's none."""
        import colorsys
        scored = []
        for count, rgb in counted:
            hh, ll, ss = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
            c256 = rgb256(rgb)
            if strength(c256) < 130:
                continue
            scored.append((count * (0.15 + ss) * (0.3 + ll), hh, c256))
        out, seen = [], set()
        top = max((sc for sc, _hh, _c in scored), default=0)
        for score, hh, c in sorted(scored, reverse=True):
            if score < top * 0.15:  # a sliver: the blur between two colors, not a color of the cover
                break
            if c not in seen:
                seen.add(c)
                out.append((hh, c))
            if len(out) == n:
                break
        return [c for _hh, c in sorted(out)] or None

    def draw(self, ui, y, x, h, w, spec, t, playing, cover=None, rgb256=None):
        """Draws the current effect in the area; returns False if the song's audio hasn't been read yet."""
        now = time.monotonic()
        dt, self.at = min(0.2, now - self.at), now
        effect = self.effects[self.cur]
        if getattr(effect, "calm", False):  # the calm effects don't need the song's audio
            f = Frame()
            f.t, f.dt, f.playing = t, dt, playing
            effect.draw(Canvas(ui, y, x, h, w), y, x, h, w, f)
            return True
        if spec.pcm is None:
            return False
        f = Frame()
        f.t, f.dt, f.playing = t, dt, playing
        f.bands = (lambda n: spec.bands(t, n)) if playing else (lambda n: np.zeros(n))
        b = f.bands(16)
        f.bass, f.mid, f.treble, f.energy = b[:3].mean(), b[5:10].mean(), b[11:].mean(), b.mean()
        f.onsets = {k: playing and o.update(getattr(f, k), t, dt) for k, o in self.onsets.items()}
        f.beat = f.onsets["bass"]
        f.colors, f.vivid = self.cover_colors(cover, rgb256) if cover and self.P.rich else (None, None)
        self.effects[self.cur].draw(Canvas(ui, y, x, h, w), y, x, h, w, f)
        return True
