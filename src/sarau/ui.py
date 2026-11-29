"""The screen (curses)."""

import calendar
import collections
import datetime
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time

try:
    import curses
except ImportError:
    sys.exit("This system's Python has no curses module (sarau's screen). "
             "Install your distribution's Python curses package (e.g. python3-curses).")

try:  # for the bars that follow the music (optional)
    import numpy as np
except ImportError:
    np = None

try:  # to draw the album cover in the terminal (optional)
    from PIL import Image
except ImportError:
    Image = None

from .config import UTF8
from .i18n import _, decimal, is_yes, _n
from .library import install_hint
from .meta import clean_title, _meta_cache, norm, song_meta
from .lyrics import (
    LRC_OFFSET,
    LRC_TAG,
    lyrics_candidates,
    LYRICS_LEAD,
    lyrics_offset,
    lyrics_path,
    parse_lyrics,
    read_lyrics,
    write_lyrics,
)
from .musicbrainz import album_search, album_tracks
from .youtube import (
    chan_norm,
    is_playlist_link,
    yt_download,
    YT_NOT_OUTDATED,
    yt_official,
    yt_playlist,
    yt_search,
    yt_song_name,
    ytdlp_update_cmd,
    ytdlp_version,
    YtDlpError,
)
from .covers import cell_pixels, cover_path, cover_small, fetch_cover, graphics_supported, KITTY_CLEAR, kitty_image
from .player import (ALL, NO_ALBUM, NO_ALBUM_NAME, fmt, REPEAT_LABELS, REPEAT_MODES, Spectrum,
                     UNLISTED)
from .stats import Stats, fmt_hours
from .transfer import owned_songs
try:  # animations in place of the queue (need numpy, like the bars)
    from .visualizer import Visualizer
except ImportError:
    Visualizer = None
from . import commands


# {key} is highlighted; the rest is the description
HELP = {
    "queue": [
        _("{space} pause   {n}/{p} next/previous   {←}/{→} -/+5s   {,}/{.} -/+30s   {0}-{9} jump to 0%-90%   {+}/{-} volume"),
        _("{↑}/{↓} move   {Enter} play   {K}/{J} move song (saved)   {s} shuffle   {r} repeat"),
        _("{o} sort the queue A-Z / most played first (each press switches)   {O} reverse the order (Z-A, least played first...)"),
        _("{m} mark/unmark song   {M} mark all visible   {a} add to playlist (the selected or the marked ones)"),
        _("{x} remove from playlist (a song marked + was only added to the queue: it just leaves the queue)"),
        _("{Del} delete from the computer (the selected or the marked ones; they go to the trash)"),
        _("{Esc} clears filter / marks   (tip: {/} filters, {M} marks everything left and {Del} deletes them at once)"),
        _("{f} playlists, artists and albums   {N} new playlist"),
        _("{i} edit song name/artist/album   {I} identify artist/album online"),
        _("{L} write/edit lyrics   {b} search lyrics online   {B} search all missing lyrics in the playlist"),
        _("{y} search and download from YouTube   {l} show lyrics (♫ synced, ♪ text only)   {t} sync lyrics"),
        _("{/} filter the queue by name, artist or album ({Esc} clears the filter)   {c} back to the playing song"),
        _("{(}/{)} lyrics late/early: shifts 0.25 s per press (saved for the song)"),
        _("{v} turns the bars that follow the music on/off (in the top card)"),
        _("{V} shows an animation that follows the music in place of the queue   {e}/{E} changes the effect"),
    ],
    "artists": [
        _("{↑}/{↓} choose   {Enter} play all songs by the artist (in release order)"),
        _("{a} add the artist's songs to the end of the queue (no playlist changes)"),
        _("The list on the right shows the selected artist's songs   {Esc} or {f} back to the queue"),
    ],
    "albums": [
        _("{↑}/{↓} choose   {Enter} play the album (in disc order)"),
        _("{a} add the album to the end of the queue (no playlist changes)"),
        _("The cover and songs of the selected album appear on the right   {Esc} or {f} back to the queue"),
        _("{o} on “No album”: sort its songs by artist, by modification date (newest first) or most played first"),
        _("{O} on “No album”: reverse that order (Z-A, oldest first, least played first)"),
    ],
    "add": [
        _("{↑}/{↓} move   {Enter} add   {Esc} cancel"),
    ],
    "youtube": [
        _("{↑}/{↓} choose   {Enter} download (you can queue several, one after another)   {/} new search   {Esc} back"),
        _("★ = best result (official audio when there is one)"),
        _("{A} download a whole album: finds the album and downloads only the songs you don't have yet"),
        _("{y} and paste a playlist link (YouTube or YouTube Music): downloads all its songs, and you choose "
          "whether they also become a playlist"),
    ],
    "album": [
        _("Choose the album with {↑}/{↓} and {Enter}: its songs appear, with ✔ on the ones you already have"),
        _("{Enter} on the song list downloads all missing ones   {/} search another album   {Esc} back"),
    ],
    "sync": [
        _("{Enter} marks the start of the highlighted line   {Backspace} undo   {space} pause   {←}/{→} -/+5s   {Esc} cancel"),
        _("Tip: press Enter when the singer starts the line; at the end the lyrics are saved automatically"),
    ],
    "search": [
        _("{↑}/{↓} choose result (preview on the right)   {Enter} save these lyrics   {/} search another text"),
        _("{Esc} cancel"),
    ],
    "playlists": [
        _("{↑}/{↓} move   {Enter} play   {N} new playlist   (on your playlists: {e} choose songs   {R} rename   {d} delete)"),
        _("{a} add the playlist to the end of the queue: it only changes the queue, so adding two playlists doesn't join them"),
        _("Artists and albums are created automatically from the songs' information   {Esc} back to the queue"),
    ],
    "edit": [
        _("{↑}/{↓} move   {space} or {m} mark/unmark   {Enter} save   {Esc} cancel"),
        _("{o} sort by name (A-Z), artist, album, date (newest first) or most played first (by artist and album, "
          "each album's songs stay in disc order)"),
        _("{O} reverse the order (Z-A, oldest first, least played first...)"),
    ],
    "keep": [
        _("These songs are also in other playlists. Mark with {space} or {m} the ones that stay:"),
        _("✔ stays on the computer and in the other playlists (it only leaves this one)   ✗ goes to the trash"),
        _("{A} marks all / none   {Enter} deletes the playlist and the unmarked songs   {Esc} cancels everything"),
    ],
    "stats": [
        _("Time listened (all time, per year, per month, per day) and the most listened songs, artists and albums"),
        _("A song counts as played after 30 s (or half of it, if it is shorter); skipping ahead doesn't count"),
        _("{p} switches the period: all time, a year, a month or a day   {[}/{]} goes to the earlier/later year, month or day"),
        _("The bars are the retrospective: year by year (all time), month by month or day by day (in a day) — click one to open it"),
        _("{↑}/{↓} scroll   {←}/{→} other list (when they don't all fit)   {Esc} back to the queue"),
    ],
}


TABS = [("queue", _("Queue")), ("playlists", _("Playlists")), ("artists", _("Artists")),
        ("albums", _("Albums")), ("stats", _("Stats")), ("youtube", _("Download"))]
TAB_OF = {"queue": "queue", "search": "queue", "sync": "queue", "add": "queue", "playlists": "playlists",
          "edit": "playlists", "keep": "playlists", "artists": "artists", "albums": "albums", "youtube": "youtube", "album": "youtube",
          "stats": "stats"}
MONTHS = [_("January"), _("February"), _("March"), _("April"), _("May"), _("June"), _("July"), _("August"),
          _("September"), _("October"), _("November"), _("December")]  # the first 3 letters are the abbreviation


def shift_month(ym, delta):
    """'2025-03' plus delta months."""
    n = int(ym[:4]) * 12 + int(ym[5:7]) - 1 + delta
    return f"{n // 12}-{n % 12 + 1:02d}"


def with_day(ym, day):
    """'2025-02' with the day number day ('2025-02-28' if the month is shorter)."""
    return f"{ym}-{min(day, calendar.monthrange(int(ym[:4]), int(ym[5:7]))[1]):02d}"


ESORT = ["name", "artist", "album", "date", "plays"]  # orders of the song list when choosing a playlist's songs (o key)
ESORT_LABELS = {"name": _("by name"), "artist": _("by artist"), "album": _("by album"), "date": _("newest first"),
                "plays": _("most played first")}
ESORT_REV_LABELS = {"name": _("by name (Z-A)"), "artist": _("by artist (Z-A)"), "album": _("by album (Z-A)"),
                    "date": _("oldest first"), "plays": _("least played first")}  # the same, reversed (O key)

EQ_FRAMES = [" ▁▃", " ▃▅", " ▅▂", " ▂▆", " ▆▃", " ▃▁", " ▄▆", " ▆▄"]  # icon of the playing song

# shortcut line in the footer (the rest is in the help, ? key)
FOOTER = {
    "queue": _("{space} pause  {n}/{p} next/prev.  {←}/{→} -/+5s  {/} filter  {m} mark  {a} to playlist  {l} lyrics  {f} playlists  {?} help  {q} quit"),
    "playlists": _("{↑}/{↓} choose  {Enter} play  {a} add to queue  {N} new playlist  {e} choose songs  {R} rename  {d} delete  {?} help"),
    "artists": _("{↑}/{↓} choose  {Enter} play this artist  {a} add to queue  {y} download  {Tab} other tab  {Esc} queue  {?} help"),
    "albums": _("{↑}/{↓} choose  {Enter} play this album  {a} add to queue  {y} download  {Tab} other tab  {Esc} queue  {?} help"),
    "youtube": _("{/} search  {A} download album  {↑}/{↓} choose  {Enter} download  {Tab} other tab  {Esc} queue  {?} help"),
    "album": _("{↑}/{↓} choose  {Enter} open album / download the missing ones  {/} another album  {Esc} back  {?} help"),
    "search": _("{↑}/{↓} choose  {Enter} save these lyrics  {/} search another text  {Esc} cancel"),
    "sync": _("{Enter} marks the line  {Backspace} undo  {space} pause  {←}/{→} -/+5s  {Esc} cancel"),
    "add": _("{↑}/{↓} choose  {Enter} add  {Esc} cancel"),
    "edit": _("{↑}/{↓} move  {space} mark/unmark  {o}/{O} sort/reverse  {Enter} save  {Esc} cancel"),
    "keep": _("{↑}/{↓} move  {space} stays/goes  {A} all/none  {Enter} delete the rest  {Esc} cancel"),
    "stats": _("{p} period  {[}/{]} earlier/later  {↑}/{↓} scroll  {←}/{→} other list  {y} download  {Tab} other tab  {Esc} queue  {?} help"),
}
ANIM_FOOTER = _("{space} pause  {n}/{p} next/prev.  {←}/{→} -/+5s  {e} other effect  {V} back to the queue  {l} lyrics  {?} help  {q} quit")
LYRICS_FOOTER = _("{l} close lyrics  {(} lyrics earlier  {)} later  {t} sync by hand  {u}/{d} scroll  {b} search  {?} help")
HELP_GENERAL = [
    _("{Tab}/{Shift+Tab} switch tab   {?} open/close this help   {q} quit"),
    _("{space} pause   {n}/{p} next/previous   {s} shuffle   {r} repeat   {+}/{-} volume   (on any tab)"),
    _("{:} commands without closing sarau: export, import, backup, restore, lang   ({:}help lists them)"),
    _("Mouse: click selects · double click plays · wheel scrolls the list · click on the progress bar seeks"),
    _("       click ⇄ / ↻ toggles shuffle / changes repeat · click ▶ pauses"),
]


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


def result_text(r):
    return (r.get("syncedLyrics") or r.get("plainLyrics") or "").strip()


class UI:
    def __init__(self, scr, pl):
        self.scr, self.pl = scr, pl
        self.mcur = {"playlists": 0, "artists": 0, "albums": 0}  # cursor of each menu tab
        self.help_open = False
        self.filter, self.filter_typing = "", False  # queue filter (/)
        self.vis = []           # queue positions visible with the filter
        self.hits = []          # clickable areas of the last drawn screen
        self.covers, self.cover_queue, self.cover_busy = {}, collections.deque(), False
        self.art_cache = {}
        self.gfx = Image is not None and graphics_supported()  # cover as a real image
        self.img_want, self.img_shown, self.img_seq = [], None, {}
        self.cell_px = cell_pixels() if self.gfx else None
        self.spec = Spectrum() if np is not None and shutil.which("ffmpeg") else None
        self.show_viz = True    # bars that follow the music, in the card (v key)
        self.viz, self.viz_at, self.viz_on_screen = None, 0.0, False
        self.anim, self.anim_on, self.anim_on_screen = None, False, False  # animation in place of the queue (V)
        self.mode = "youtube" if not pl.manual else "playlists" if pl.stopped else "queue"
        self.scroll = {"queue": 0, "playlists": 0, "edit": 0, "add": 0, "search": 0, "youtube": 0,
                       "sync": 0, "album": 0}
        # download album: search, results, cursor, open album (with its tracks) and album list cursor
        self.alq, self.alstate, self.alres, self.alcur, self.alpick, self.alback = "", "", [], 0, None, 0
        self.ecur = 0           # cursor in the editor
        self.esort = "name"     # order of the list in the editor: "name" (A-Z), "artist", "album", "date" or "plays"
        self.erev = False       # the editor's order reversed (O)
        self.qsort = None       # last order chosen with o in the queue ("name" or "plays")
        self.st_list, self.st_scroll = 0, 0  # stats: list shown (narrow screen) and scrolling
        self.st_kind = "all"    # stats: period "all" (all time), "year", "month" or "day"
        self.st_at = time.strftime("%Y-%m-%d")  # stats: the chosen day (and its month and year)
        self.esel = set()       # songs marked in the editor
        self.ename = None       # playlist being edited
        self.kname, self.kshared, self.krest = None, [], []  # deleting a playlist: songs also in other playlists
        self.ksel, self.kcur = set(), 0  # ...the ones marked to stay, and the cursor
        self.msg, self.msg_t = "", 0
        self.acur = 0           # cursor in the "add to playlist" menu
        self.asongs = []        # songs being added to a playlist
        self.marked = set()     # songs marked in the queue (m / M)
        self.show_lyrics = False
        self.lyr_song = None    # song whose lyrics are loaded
        self.lyr = ([], False)  # (lines, synced?)
        self.lyr_scroll = 0
        self.lyr_offset = 0.0   # timing offset of the displayed lyrics (s; positive = earlier)
        self.bsong = None       # song of the single search
        self.bres = []          # search results
        self.bcur = 0
        self.bstate = ""        # "searching", error message, or ""
        self.batch = None       # batch search in progress (dict) or None
        self.sync = None        # manual lyrics syncing
        self.yquery = ""        # YouTube search
        self.yres = []
        self.ycur = 0
        self.ystate = ""
        self.dl = {"queue": [], "cur": None, "pct": "", "running": False, "done": []}  # downloads
        # yt-dlp failed: ask whether to update. "ask" asks; "updating" updating;
        # "no" the user declined or it didn't help; "done" already updated in this session.
        self.yt_fix, self.yt_fix_state = None, "ask"
        self.task = None        # command running in the background (: commands): {"label", "progress"}
        self.report = None      # (title, lines) of a finished command, shown until a key is pressed
        self.question = None    # (question, what to do on yes) asked by a background command, see ask()

    def say(self, text):
        self.msg, self.msg_t = text, time.time()

    def ask(self, question, on_yes):
        """A yes/no question from a background command: asked on the bottom line once no command is running."""
        self.question = (question, on_yes)

    def ask_question(self):
        question, on_yes = self.question
        self.question = None
        if is_yes(self.prompt(question)):
            try:
                on_yes()
            except commands.Failed as e:
                self.say(str(e))

    def show_report(self, title, lines):
        """Shows the result of a command in a window (any key closes it); a single line that fits goes to the bottom."""
        if len(lines) == 1 and len(lines[0]) < self.scr.getmaxyx()[1] - 40:
            self.say(lines[0])
        else:
            self.report = (title, lines)

    def command(self):
        """: — a command line inside sarau (export, import, backup, restore…; see commands.py)."""
        text = self.prompt(":", complete=commands.complete)
        if text:
            commands.run(self, text)

    # ================= appearance =================
    def setup_colors(self):
        curses.curs_set(0)
        curses.use_default_colors()
        rich = curses.COLORS >= 256
        if rich:
            self.P = dict(acc=81, green=114, yel=221, red=203, text=252, white=231, dim=245,
                          faint=241, border=239, selbg=237, tabbg=236, tabfg=16, artbg=235)
        else:  # terminal with few colors
            self.P = dict(acc=curses.COLOR_CYAN, green=curses.COLOR_GREEN, yel=curses.COLOR_YELLOW,
                          red=curses.COLOR_RED, text=-1, white=curses.COLOR_WHITE, dim=-1, faint=-1,
                          border=-1, selbg=curses.COLOR_BLUE, tabbg=-1, tabfg=curses.COLOR_BLACK, artbg=-1)
        self.art_ok = rich and Image is not None
        self.pairs, self.next_pair, self.pairs_full = {}, 1, False
        try:
            curses.mousemask(curses.ALL_MOUSE_EVENTS)
            curses.mouseinterval(180)
        except curses.error:
            pass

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

    def center(self, y, x, w, text, attr):
        text = text[:w]
        self.put(y, x + max(0, (w - len(text)) // 2), text, attr)

    @staticmethod
    def fit(s, n):
        s = s or ""
        if n <= 0:
            return ""
        return (s if len(s) <= n else s[:max(0, n - 1)] + "…").ljust(n)

    def draw_rows(self, y, x, h, w, rows, cursor, key):
        """Scrolling list. rows: [[(text, color, bold), ...], ...]. Saves the area for the mouse."""
        sc = self.scroll.get(key, 0)
        if cursor < sc:
            sc = cursor
        elif cursor >= sc + h:
            sc = cursor - h + 1
        sc = max(0, min(sc, max(0, len(rows) - h)))
        self.scroll[key] = sc
        self.hits.append(("list", y, y + h - 1, x, x + w - 1, key, sc, len(rows)))
        for r in range(h):
            i = sc + r
            if i >= len(rows):
                break
            bg = self.P["selbg"] if i == cursor else -1
            cx = x
            for text, fg, bold in rows[i]:
                if cx >= x + w:
                    break
                self.put(y + r, cx, text, self.col(fg, bg, bold), maxw=x + w - cx)
                cx += len(text)
            if bg != -1 and cx < x + w:
                self.put(y + r, cx, " " * (x + w - cx), self.col(-1, bg))
        if len(rows) > h:  # scroll bar
            bar_y = y + int((h - 1) * sc / max(1, len(rows) - h))
            for r in range(h):
                self.put(y + r, x + w, "┃" if y + r == bar_y else "│",
                         self.col(self.P["acc"] if y + r == bar_y else self.P["border"]))

    # ================= screen =================
    def body_mode(self):
        return {"sync": "queue", "artists": "menu", "albums": "menu", "playlists": "menu"}.get(self.mode, self.mode)

    def draw(self):
        scr, pl = self.scr, self.pl
        if self.pairs_full:
            self.pairs, self.next_pair, self.pairs_full = {}, 1, False
        scr.erase()
        h, w = scr.getmaxyx()
        self.hits = []
        self.img_want = []
        self.anim_on_screen = False
        if h < 14 or w < 60:
            for n, line in enumerate((_("Window too small."),
                                      _("Make it at least"), _("60×14."))):
                self.put(n, 0, line)
            scr.refresh()
            self.sync_images()
            return
        while pl.notices:
            self.say(pl.notices.pop(0))
        with pl.lock:
            self.draw_tabs(w)
            card_h = self.draw_card(1, w, h)
            top, bottom = 1 + card_h, h - 2
            main_h = bottom - top
            side = ((self.mode == "queue" and self.show_lyrics) or self.mode in ("search", "sync")
                    or (self.mode in ("playlists", "artists", "albums", "youtube", "album") and w >= 90))
            rw = 0
            if side:
                rw = max(34, min(w // 2, w - 44)) if self.mode in ("queue", "search", "sync") else max(34, w * 2 // 5)
            lw = w - rw
            getattr(self, "body_" + self.body_mode())(top, 0, main_h, lw)
            if side:
                self.draw_side(top, lw, main_h, rw)
        self.draw_footer(h, w)
        if self.help_open:
            self.draw_help_overlay(h, w)
            self.img_want = []  # the image would be on top of the help
        elif self.report:
            self.draw_report(h, w)
            self.img_want = []
        self.no_scroll(h)
        scr.refresh()
        self.sync_images()

    def no_scroll(self, h):
        """Keeps curses from scrolling the screen. When lines just move up or down (the lyrics advancing, a list
        scrolling), curses scrolls that part of the terminal instead of redrawing it, and the terminal takes the
        cover image along (it goes up and only gets back in place when it is placed again). idlok(False)
        doesn't turn this off in ncurses; what does is making no line on screen equal to a new one: redrawwin
        of a 1-column window blanks that column in curses' copy of the screen, so the lines never match
        (and curses only rewrites that one cell on the lines that changed)."""
        if not self.gfx:
            return
        if getattr(self, "edge", None) is None or self.edge.getmaxyx()[0] != h:
            self.edge = self.scr.derwin(h, 1, 0, 0)
        self.edge.redrawwin()

    def sync_images(self):
        """Shows the covers requested in this draw (only when something changed: no_scroll keeps them in place)."""
        if not self.gfx or (not self.img_want and not self.img_shown):
            return
        if self.img_want == self.img_shown:
            return
        out = [KITTY_CLEAR]
        for path, y, x, cols, rows in self.img_want:
            key = (path, cols, rows)
            if key not in self.img_seq:
                try:
                    self.img_seq[key] = kitty_image(path, cols, rows, self.cell_px)
                except Exception:  # corrupted image etc.
                    self.img_seq[key] = None
            if self.img_seq[key]:
                out.append(f"\0337\033[{y + 1};{x + 1}H" + self.img_seq[key])
        sys.stdout.write("".join(out))
        sys.stdout.flush()
        self.img_shown = self.img_want

    def clear_images(self):
        """Clears the images (before quitting or opening another program) and forces a redraw afterwards."""
        if self.gfx:
            sys.stdout.write(KITTY_CLEAR)
            sys.stdout.flush()
        self.img_shown = None

    def draw_tabs(self, w):
        P = self.P
        self.put(0, 0, " " * w, self.col(-1, P["tabbg"]))
        self.put(0, 1, " ♫ sarau ", self.col(P["tabfg"], P["acc"], bold=True))
        x = 12
        active = TAB_OF.get(self.mode, "queue")
        for key, label in TABS:
            t = f" {label} "
            attr = self.col(P["acc"], P["selbg"], bold=True) if key == active else self.col(P["dim"], P["tabbg"])
            self.put(0, x, t, attr)
            self.hits.append(("tab", 0, 0, x, x + len(t) - 1, key))
            x += len(t) + 1
        for hint in (_("{Tab} switch tab   {?} help "),
                     _("{?} help ")):  # the longest hint that fits
            hw = len(re.sub(r"[{}]", "", hint))
            if x + 2 + hw <= w:
                self.put_help(0, w - hw - 1, hint, bg=P["tabbg"])
                break

    def draw_card(self, y, w, h):
        """'Now playing' card: cover, name, artist/album, progress and status."""
        pl, P = self.pl, self.P
        compact = h < 26
        art = self.art_ok and not compact and w >= 80
        ch = 10 if art else (5 if compact else 7)
        cur = pl.current()
        m = pl.meta.get(cur) or {}
        icon, icol = (("■", P["dim"]) if pl.stopped or pl.finished else ("⏸", P["yel"]) if pl.paused
                      else ("▶", P["green"]))
        state = _("Nothing playing") if pl.stopped else _("Paused") if pl.paused else \
            (_("End of queue") if pl.finished else _("Now playing"))
        self.box(y, 0, ch, w, state, right="" if pl.stopped else
                 _("song {pos} of {total}", pos=pl.pos + 1, total=len(pl.order)))
        x = 2
        if art:
            self.draw_art(y + 1, 2, 16, 8, None if pl.stopped else self.cover_for(cur))
            x = 20
        iw = w - x - 2
        self.viz_on_screen = False
        vw = self.draw_viz(y + 1, x + iw, 3 if art else 2, iw, cur) if not (compact or pl.stopped) else 0
        tw = iw - vw  # width for the name and the artist
        sub = "  ·  ".join(v for v in (pl.artist(cur), pl.album(cur), m.get("year")) if v) or \
            _("unknown artist and album")
        if pl.stopped:
            sub = _("choose a playlist, artist or album and press Enter (or space to play the queue)") if pl.manual else \
                _("no songs yet — download some on the Download tab")
        lines = {"title": 1, "sub": 2, "bar": 4, "chips": 6, "src": 7} if art else \
            ({"title": 1, "sub": 1, "bar": 2, "chips": 3, "src": 3} if compact else
             {"title": 1, "sub": 2, "bar": 3, "chips": 4, "src": 5})
        self.put(y + lines["title"], x, f"{icon} ", self.col(icol, bold=True))
        self.hits.append(("pause", y + lines["title"], y + lines["title"], x, x + 1))
        title = _("No song playing") if pl.stopped else pl.name(cur)
        self.put(y + lines["title"], x + 2, title, self.col(P["white"], bold=True), maxw=tw - 2)
        if compact:
            self.put(y + 1, x + 4 + len(title), "  " + sub, self.col(P["acc"]), maxw=max(0, iw - len(title) - 4))
        else:
            self.put(y + lines["sub"], x + 2, sub, self.col(P["acc"]), maxw=tw - 2)
        # progress bar
        by = y + lines["bar"]
        t0, t1 = fmt(pl.time), fmt(pl.duration)
        bw = max(10, iw - len(t0) - len(t1) - 6)
        frac = min(1, pl.time / pl.duration) if pl.duration else 0
        filled = int(bw * frac)
        bx = x + 2 + len(t0) + 1
        self.put(by, x + 2, t0, self.col(P["text"]))
        self.put(by, bx, "━" * filled, self.col(P["acc"], bold=True))
        self.put(by, bx + filled, "●", self.col(P["white"], bold=True))
        self.put(by, bx + filled + 1, "─" * max(0, bw - filled - 1), self.col(P["faint"]))
        self.put(by, bx + bw + 1, t1, self.col(P["dim"]))
        self.hits.append(("seek", by, by, bx, bx + bw - 1))
        # status: shuffle, repeat, volume
        cy, cx = y + lines["chips"], x + 2
        chips = [("shuffle", "⇄ " + _("shuffle"), pl.shuffle),
                 ("repeat", "↻ " + _("repeat {mode}", mode=REPEAT_LABELS[pl.repeat]),
                  REPEAT_MODES[pl.repeat] != "off")]
        for (name, text, on), key in zip(chips, ("s", "r")):
            self.put(cy, cx, text, self.col(P["acc"] if on else P["faint"], bold=on))
            self.hits.append((name, cy, cy, cx, cx + len(text) - 1))
            self.put_help(cy, cx + len(text) + 1, "{" + key + "}")  # the key that toggles it
            cx += len(text) + 6
        vol = max(0, min(100, pl.volume))
        n = round(vol / 10)
        self.put(cy, cx, "vol ", self.col(P["dim"]))
        self.put(cy, cx + 4, "▮" * n, self.col(P["acc"]))
        self.put(cy, cx + 4 + n, "▯" * (10 - n), self.col(P["faint"]))
        self.put(cy, cx + 15, f"{pl.volume}%", self.col(P["dim"]))
        self.put_help(cy, cx + 17 + len(str(pl.volume)), "{-}/{+}")
        src = "" if pl.stopped else _("from: {what}", what=pl.label())
        if compact:
            self.put(cy, cx + 24 + len(str(pl.volume)), "   " + src, self.col(P["dim"]),
                     maxw=max(0, w - cx - 27 - len(str(pl.volume))))
        else:
            self.put(y + lines["src"], x + 2, src, self.col(P["dim"]), maxw=iw - 2)
        return ch

    def draw_viz(self, y, right, rows, iw, cur):
        """Bars from bass (left) to treble (right), ending at column 'right'.
        Returns the width taken (0 if nothing was drawn)."""
        pl, P = self.pl, self.P
        self.viz_on_screen = False
        if not (self.spec and self.show_viz) or iw < 70:
            return 0
        n = min(24, (iw // 3) // 2)
        vw = n * 2
        self.spec.load(pl.songs[cur])
        now = time.monotonic()
        dt, self.viz_at = min(0.2, now - self.viz_at), now
        playing = not (pl.paused or pl.finished)
        target = self.spec.bands(pl.position(), n) if playing else None
        if target is None:
            target = np.zeros(n)
        prev = self.viz if self.viz is not None and len(self.viz) == n else np.zeros(n)
        self.viz = np.maximum(target, prev - dt * 1.6)  # rises instantly and falls gradually
        self.viz_on_screen = playing or self.viz.any()
        steps, total = " ▁▂▃▄▅▆▇█", rows * 8
        x0 = right - vw + 1
        for i, v in enumerate(self.viz):
            fill = round(v * total)
            for r in range(rows):  # r = 0 is the bottom row
                part = max(0, min(8, fill - 8 * r))
                if part:
                    self.put(y + rows - 1 - r, x0 + 2 * i, steps[part], self.col(P["acc"]))
        return vw + 2

    def draw_art(self, y, x, cols, rows, path):
        """Cover as a real image, if the terminal supports it; otherwise with '▀' half blocks
        (each cell = 2 pixels: top and bottom)."""
        if self.gfx and path and path != "pending" and os.path.isfile(path):
            for r in range(rows):
                self.put(y + r, x, " " * cols, self.col(-1, self.P["artbg"]))
            self.img_want.append((path, y, x, cols, rows))
            return
        cells = self.art_cells(path, cols, rows) if path else None
        if not cells:
            for r in range(rows):
                self.put(y + r, x, " " * cols, self.col(-1, self.P["artbg"]))
            self.put(y + rows // 2, x + cols // 2 - 1, "♫", self.col(self.P["faint"], self.P["artbg"], bold=True))
            return
        for r, row in enumerate(cells):
            for c, (top, bot) in enumerate(row):
                self.put(y + r, x + c, "▀", self.col(top, bot))

    def art_cells(self, path, cols, rows):
        key = (path, cols, rows)
        if key not in self.art_cache:
            try:
                im = Image.open(path).convert("RGB").resize((cols, rows * 2), Image.LANCZOS)
                im = im.quantize(colors=8).convert("RGB")  # few colors: they fit in the terminal's pairs
                px = im.load()
                self.art_cache[key] = [[(rgb256(px[c, 2 * r]), rgb256(px[c, 2 * r + 1])) for c in range(cols)]
                                       for r in range(rows)]
            except Exception:  # corrupted image etc.
                self.art_cache[key] = None
        return self.art_cache[key]

    def cover_for(self, idx):
        """Path of the song's album cover (requests the download in the background if it's not there yet)."""
        m = self.pl.meta.get(idx) or {}
        if not self.art_ok or not m.get("artist") or not m.get("album"):
            return None
        key = (norm(m["artist"]), norm(m["album"]))
        st = self.covers.get(key)
        if st is None and key not in self.covers:
            path = cover_path(m["artist"], m["album"])
            if os.path.exists(path):
                self.covers[key] = path
                if cover_small(path):  # old small cover: replace it with the larger one in the background
                    self.queue_cover((key, m["artist"], m["album"], m.get("rgid"), True))
                return path
            self.covers[key] = "pending"
            self.queue_cover((key, m["artist"], m["album"], m.get("rgid"), False))
            return None
        return st if st not in (None, "pending") else None

    def queue_cover(self, job):
        self.cover_queue.append(job)
        if not self.cover_busy:
            self.cover_busy = True
            threading.Thread(target=self.cover_worker, daemon=True).start()

    def cover_worker(self):
        while self.cover_queue:
            key, artist, album, rgid, upgrade = self.cover_queue.pop()  # the most recent request first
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
                # the image changed: discard the versions of it already prepared
                self.img_seq = {k: v for k, v in self.img_seq.items() if k[0] != path}
                self.art_cache = {k: v for k, v in self.art_cache.items() if k[0] != path}
                self.img_shown = None
            self.covers[key] = path
        self.cover_busy = False

    def draw_footer(self, h, w):
        pl, P = self.pl, self.P
        busy = []
        if self.batch:
            b = self.batch
            busy.append("⟳ " + _("lyrics {done}/{total} ({found} found, B cancels)",
                                 done=b["done"], total=b["total"], found=b["found"]))
        if pl.ident:
            busy.append("⟳ " + _("artist/album {done}/{total}",
                                 done=pl.ident["done"], total=pl.ident["total"]))
        if self.task:
            busy.append("⟳ " + self.task["label"] + (" — " + self.task["progress"] if self.task["progress"] else "…"))
        if self.dl["cur"]:
            more = len(self.dl["queue"])
            busy.append(f"⇩ {self.dl['cur']['name']} {self.dl['pct']}" + (f" (+{more})" if more else ""))
        x = 1
        if busy:
            t = "   ".join(busy)
            self.put(h - 2, x, t, self.col(P["acc"]))
            x += len(t) + 3
        if self.msg and time.time() - self.msg_t < 8:
            self.put(h - 2, x, self.msg, self.col(P["yel"], bold=True), maxw=w - x - 1)
        if self.filter_typing:
            self.put(h - 1, 0, " " * (w - 1))
            label = "{/} filtrar: "
            fx = 1 + len(label) - 2  # the braces don't show up
            self.put_help(h - 1, 1, label)
            self.put(h - 1, fx, self.filter + "▏", self.col(P["white"], bold=True))
            self.put_help(h - 1, fx + len(self.filter) + 1, "   {Enter} confirma   {Esc} limpa   {↑}/{↓} escolhe")
            return
        text = FOOTER.get(self.mode, "")
        if self.mode == "queue" and self.show_lyrics:
            text = LYRICS_FOOTER
        elif self.mode == "queue" and self.anim_on:
            text = ANIM_FOOTER
        self.put_help(h - 1, 1, text)

    def draw_help_overlay(self, h, w):
        tab = TAB_OF.get(self.mode, "queue")
        lines = HELP.get(self.mode, []) + [""] + HELP_GENERAL
        bw = min(w - 4, max(len(re.sub(r"[{}]", "", l)) for l in lines) + 6)
        bh = min(h - 2, len(lines) + 4)
        y, x = (h - bh) // 2, (w - bw) // 2
        for r in range(bh):
            self.put(y + r, x, " " * bw, self.col(-1, self.P["tabbg"]))
        self.box(y, x, bh, bw, _("Help — {tab}", tab=dict(TABS).get(tab, "")),
                 right=_("any key closes"))
        for n, line in enumerate(lines[:bh - 4]):
            self.put_help(y + 2 + n, x + 3, line, maxw=bw - 6, bg=self.P["tabbg"])

    def draw_report(self, h, w):
        """Result of a : command (what was imported, restored…)."""
        title, text = self.report
        bw = min(w - 4, max(60, max(len(l) for l in text) + 6))
        lines = []
        for l in text:
            ind = len(l) - len(l.lstrip(" "))
            lines += textwrap.wrap(l, bw - 6, subsequent_indent=" " * (ind + 2)) or [""]
        bh = min(h - 2, len(lines) + 4)
        y, x = (h - bh) // 2, (w - bw) // 2
        for r in range(bh):
            self.put(y + r, x, " " * bw, self.col(-1, self.P["tabbg"]))
        self.box(y, x, bh, bw, title, right=_("any key closes"))
        for n, line in enumerate(lines[:bh - 4]):
            self.put(y + 2 + n, x + 3, line, self.col(self.P["text"], self.P["tabbg"]), maxw=bw - 6)

    # ---------- body of each mode ----------
    def song_cols(self, w):
        """Column widths: name, artist, album."""
        room = w - 3 - 5 - 6 - 3 - 4
        if room < 40:
            return int(room * 0.6), room - int(room * 0.6), 0
        nw, aw = int(room * 0.42), int(room * 0.28)
        return nw, aw, room - nw - aw

    def song_segments(self, idx, w, lead, num="", playing=False, marked=False):
        P, pl = self.P, self.pl
        nw, aw, bw = self.song_cols(w)
        m = pl.meta.get(idx)
        artist, album = (pl.artist(idx) or "—", pl.album(idx) or "—") if m is not None else ("…", "…")
        dur = (_meta_cache.get(pl.songs[idx]) or (0, 0, 0, 0))[3]
        mark = self.lyrics_mark(idx)
        g = P["green"] if playing else None  # the playing song's whole line is green
        segs = [(lead, P["green"], True),
                (("✔".rjust(4) if marked else num.rjust(4)) + " ",
                 P["yel"] if marked else g or P["faint"], marked),
                (self.fit(pl.name(idx), nw) + "  ", g or P["text"], playing),
                (self.fit(artist, aw) + "  ", g or P["dim"], False)]
        if bw:
            segs.append((self.fit(album, bw) + "  ", g or P["dim"], False))
        segs.append(((fmt(dur) if dur else "").rjust(5), g or P["faint"], False))
        segs.append((mark, g or P["acc"], False))
        return segs

    def body_queue(self, y, x, h, w):
        pl, P = self.pl, self.P
        if self.anim_on and self.mode == "queue":
            self.draw_anim(y, x, h, w)
            return
        vis = self.visible()
        if pl.cursor not in vis and vis:
            pl.cursor = vis[0]
        right = _("filter: “{f}” · {n} of {total}", f=self.filter, n=len(vis),
                  total=len(pl.order)) if self.filter else \
            _n("{n} song", "{n} songs", len(pl.order))
        self.marked &= set(pl.order)  # marks on songs that left the queue no longer count
        if self.marked:
            right = "✔ " + _n("{n} marked", "{n} marked", len(self.marked)) + " · " + right
        what = pl.label()
        if pl.added:  # songs added to the queue with a, beyond what's playing
            what += " " + _n("+ {n} added", "+ {n} added", len(pl.added))
        self.box(y, x, h, w, _("Queue · {what}", what=what), right=right)
        iw = w - 4
        nw, aw, bw = self.song_cols(iw)
        head = "     #  " + _("Song").ljust(nw + 2) + _("Artist").ljust(aw + 2) + \
            (_("Album").ljust(bw + 2) if bw else "") + " " + _("Time")
        self.put(y + 1, x + 2, head, self.col(P["faint"], bold=True), maxw=iw)
        eq = EQ_FRAMES[int(time.time() * 4) % len(EQ_FRAMES)] if not pl.paused else " ⏸ "
        added = set(pl.added)
        rows = []
        for q in vis:
            s = pl.order[q]
            playing = q == pl.pos
            lead = eq if playing else " + " if s in added else "   "
            rows.append(self.song_segments(s, iw, lead, str(q + 1), playing, s in self.marked))
        self.vis = vis
        if not rows:
            self.center(y + 3, x + 1, w - 2, _("no song matches the filter"),
                        self.col(P["dim"]))
        cur = vis.index(pl.cursor) if pl.cursor in vis else 0
        self.draw_rows(y + 2, x + 2, h - 3, iw, rows, cur, "queue")

    def draw_anim(self, y, x, h, w):
        """The animation that follows the music, in place of the queue (V key; e changes the effect)."""
        pl, P, anim = self.pl, self.P, self.anim
        self.box(y, x, h, w, _("Animation · {effect}", effect=anim.name),
                 right=f"{anim.cur + 1}/{len(anim.effects)}")
        iy, ix, ih, iw = y + 1, x + 2, h - 2, w - 4
        if ih < 3 or iw < 10:
            return
        if pl.stopped:
            self.center(iy + ih // 2, ix, iw, _("No song playing."), self.col(P["dim"]))
            return
        cur = pl.current()
        self.spec.load(pl.songs[cur])
        playing = not (pl.paused or pl.finished)
        cover = self.cover_for(cur) if self.art_ok else None
        if anim.draw(self, iy, ix, ih, iw, self.spec, pl.position(), playing, cover, rgb256):
            self.anim_on_screen = True
        else:
            self.center(iy + ih // 2, ix, iw, _("reading the song…"), self.col(P["dim"]))
            self.anim_on_screen = True  # redraws soon, to start as soon as it's read

    def visible(self):
        pl = self.pl
        if not self.filter:
            return list(range(len(pl.order)))
        f = norm(self.filter)
        return [q for q, s in enumerate(pl.order)
                if f in norm(pl.name(s)) or f in norm(pl.artist(s)) or f in norm(pl.album(s))
                or f in norm(pl.file_stem(s))]

    def menu_items(self, mode=None):
        pl = self.pl
        mode = mode or self.mode
        if mode == "artists":
            return [("artist", g["key"]) for g in pl.bands()]
        if mode == "albums":  # the songs without an album come last, so they don't get forgotten
            return [("album", g["key"]) for g in pl.albums()] + ([("album", NO_ALBUM)] if pl.loose() else [])
        # right after all songs, the ones that aren't in any playlist (automatic, only when there are some)
        return [("all", None)] + ([UNLISTED] if pl.unlisted() else []) + \
            [("playlist", n) for n in sorted(pl.lists, key=str.lower)]

    def current_item(self):
        pl = self.pl
        if pl.view:
            return pl.view
        return ("playlist", pl.active) if pl.active else ("all", None)

    def total_time(self, songs):
        """Total duration of the songs: '42min', '2h 05min' (… while the durations load)."""
        total = 0
        for i in songs:
            dur = (_meta_cache.get(self.pl.songs[i]) or (0, 0, 0, 0))[3]
            if not dur:
                return "…"
            total += dur
        total = int(round(total))
        h, m = total // 3600, (total % 3600) // 60
        if h:
            return f"{h}h {m:02d}min"
        return f"{m}min" if m else f"{total}s"

    def item_songs(self, item):
        pl = self.pl
        kind, key = item
        if kind == "all":
            return pl.library()
        if kind == "playlist":
            return pl.lists.get(key, [])
        return pl.view_songs(item)

    def body_menu(self, y, x, h, w):
        pl, P = self.pl, self.P
        mode = self.mode
        items = self.menu_items(mode)
        title = {"playlists": _("My playlists"), "artists": _("Artists"),
                 "albums": _("Albums")}[mode]
        self.box(y, x, h, w, title, right=f"{len(items)}")
        if not items:
            msg = (_("identifying artists and albums…") if pl.ident else
                   _("none yet — the songs need an artist and album (press I in the queue)"))
            self.center(y + h // 2, x + 1, w - 2, msg, self.col(P["dim"]))
            return
        self.mcur[mode] = max(0, min(self.mcur[mode], len(items) - 1))
        bands = {g["key"]: g for g in pl.bands()}
        albums = {g["key"]: g for g in pl.albums()}
        cur_item = self.current_item()
        rows = []
        for item in items:
            kind, key = item
            active = item == cur_item and not pl.stopped
            lead = (" ▶ " if active else "   ", P["green"], True)
            songs = self.item_songs(item)
            count = _n("{n} song", "{n} songs", len(songs)) + \
                f" · {self.total_time(songs)}"
            if kind == "all":
                main, info = ALL, count
            elif kind == "playlist":
                main, info = key, count
            elif kind == "unlisted":
                main = pl.unlisted()["name"]
                info = count + " · " + _("automatic — press e on a playlist to add them")
            elif kind == "artist":
                n_alb = len({a for a in albums if a[0] == key})
                main, info = bands[key]["name"], count + " · " + _n("{n} album", "{n} albums", n_alb)
            elif key == NO_ALBUM:
                main = pl.loose()["name"]
                info = count + " · " + pl.loose_label() + " (o/O) · " + \
                    _("press i in the queue to set the album")
            else:
                g = albums[key]
                main = g["name"]
                info = count + f" · {g['artist']}" + (f" · {g['year']}" if g["year"] else "")
            mw = max(10, (w - 8) // 2)
            rows.append([lead, (self.fit(main, mw) + "  ", P["green"] if active else P["white"], True),
                         (info, P["dim"], False)])
        self.draw_rows(y + 1, x + 2, h - 2, w - 4, rows, self.mcur[mode], mode)
        if mode == "playlists" and len(items) == 1:
            self.center(y + 4, x + 1, w - 2, _("press N to create your first playlist"),
                        self.col(P["dim"]))

    def body_youtube(self, y, x, h, w):
        P = self.P
        self.box(y, x, h, w, _("Download") + (f" · “{self.yquery}”" if self.yquery else ""),
                 right=_n("{n} result", "{n} results", len(self.yres)) if self.yres else "")
        if not self.yquery:
            self.center(y + h // 2 - 1, x + 1, w - 2, _("Search for a song to download"),
                        self.col(P["white"], bold=True))
            self.center(y + h // 2 + 1, x + 1, w - 2, _("press / and type the artist and song (or paste a link)"),
                        self.col(P["dim"]))
            self.center(y + h // 2 + 2, x + 1, w - 2, _("or A to download a whole album"),
                        self.col(P["dim"]))
            return
        if self.ystate:
            self.center(y + h // 2, x + 1, w - 2, self.ystate, self.col(P["dim"]))
            return
        iw = w - 4
        rows = []
        for n, e in enumerate(self.yres):
            official = yt_official(e, self.yquery)
            queued = any(d["id"] == e["id"] for d in self.dl["queue"]) or (self.dl["cur"] or {}).get("id") == e["id"]
            tw = max(10, iw - 40)
            rows.append([(" ★ " if n == 0 else "   ", P["yel"], True),
                         (self.fit(e.get("title"), tw) + "  ", P["white"], n == 0),
                         (self.fit(e.get("channel") or "?", 20) + " ", P["dim"], False),
                         (fmt(e.get("duration")).rjust(5) + "  ", P["faint"], False),
                         ("oficial " if official else "        ", P["green"], True),
                         ("⇩" if queued else " ", P["acc"], True)])
        self.draw_rows(y + 1, x + 2, h - 2, iw, rows, self.ycur, "youtube")

    def body_album(self, y, x, h, w):
        P, a = self.P, self.alpick
        if a:
            tracks = a.get("tracks") or []
            have = sum(1 for t in tracks if self.album_status(a, t) == "have")
            self.box(y, x, h, w, f"{a['credit']} · {a['album']}" + (f" ({a['year']})" if a.get("year") else ""),
                     right=_("{have} of {n} already downloaded", have=have, n=len(tracks))
                     if tracks else "")
        else:
            self.box(y, x, h, w, _("Download album · “{q}”", q=self.alq),
                     right=_n("{n} album", "{n} albums", len(self.alres)) if self.alres else "")
        if self.alstate:
            self.center(y + h // 2, x + 1, w - 2, self.alstate, self.col(P["dim"]))
            return
        iw, rows = w - 4, []
        if a:
            for t in a["tracks"]:
                st = self.album_status(a, t)
                mark = {"have": ("✔ " + _("have it"), P["green"]),
                        "queued": ("⇩ " + _("queued"), P["acc"]),
                        "downloading": ("⇩ " + _("downloading"), P["acc"])}.get(st, ("", P["dim"]))
                rows.append([(f" {t['pos']:>2}. ", P["faint"], False),
                             (self.fit(t["title"], max(10, iw - 24)) + "  ", P["dim"] if st else P["white"], not st),
                             (fmt(t["dur"]).rjust(5) + "  " if t["dur"] else "       ", P["faint"], False),
                             (mark[0], mark[1], True)])
        else:
            for n, r in enumerate(self.alres):
                info = " · ".join(v for v in (r["credit"], r["year"], r["kind"]) if v)
                rows.append([(" ★ " if n == 0 else "   ", P["yel"], True),
                             (self.fit(r["album"], max(10, (iw - 6) // 2)) + "  ", P["white"], n == 0),
                             (info, P["dim"], False)])
        self.draw_rows(y + 1, x + 2, h - 2, iw, rows, self.alcur, "album")

    def body_search(self, y, x, h, w):
        pl, P = self.pl, self.P
        self.box(y, x, h, w, _("Lyrics for “{song}”", song=pl.name(self.bsong)))
        if self.bstate:
            self.center(y + h // 2, x + 1, w - 2, self.bstate, self.col(P["dim"]))
            return
        rows = []
        for n, res in enumerate(self.bres):
            synced = bool(res.get("syncedLyrics"))
            rows.append([(" ★ " if n == 0 else "   ", P["yel"], True),
                         (self.fit(f"{res.get('artistName')} — {res.get('trackName')}", w - 30) + "  ", P["white"], n == 0),
                         (fmt(res.get("duration")).rjust(5) + "  ", P["faint"], False),
                         ("♫ " + _("synced") if synced else "♪ " + _("text only"),
                          P["acc"] if synced else P["dim"], False)])
        self.draw_rows(y + 1, x + 2, h - 2, w - 4, rows, self.bcur, "search")

    def body_add(self, y, x, h, w):
        pl, P = self.pl, self.P
        songs = self.asongs
        what = f"“{pl.name(songs[0])}”" if len(songs) == 1 else \
            _n("{n} song", "{n} songs", len(songs))
        self.box(y, x, h, w, _("Add {what} to a playlist", what=what))
        rows = []
        for name in self.add_items():
            if name is None:
                rows.append([("   + " + _("New playlist…"), P["yel"], True)])
            else:
                have = sum(1 for i in songs if i in pl.lists[name])
                full = have == len(songs)
                note = ("  · " + (_("already in this playlist") if len(songs) == 1 else
                                  _("all of them are already in it"))) if full else \
                    ("  · " + _("{have} of {n} are already in it", have=have, n=len(songs))
                     if have else "")
                rows.append([("   " + self.fit(name, w - 50) + "  ", P["dim"] if full else P["white"], not full),
                             (_n("{n} song", "{n} songs", len(pl.lists[name])) + note,
                              P["faint"], False)])
        self.draw_rows(y + 1, x + 2, h - 2, w - 4, rows, self.acur, "add")

    def esort_label(self):
        return (ESORT_REV_LABELS if self.erev else ESORT_LABELS)[self.esort]

    def body_edit(self, y, x, h, w):
        pl, P = self.pl, self.P
        self.box(y, x, h, w, _("Songs in the playlist “{name}”", name=self.ename),
                 right=self.esort_label() + " · " + _n("{n} marked", "{n} marked", len(self.esel)))
        rows = []
        bw = self.song_cols(w - 4)[2]
        tot = pl.stats.song_totals() if self.esort == "plays" else {}
        for i in pl.library(self.esort, self.erev):
            on = i in self.esel
            segs = self.song_segments(i, w - 4, " ✔ " if on else " · ", "", on)
            if self.esort == "date" and bw:  # by date, the album column shows each file's date
                date = time.strftime("%Y-%m-%d", time.localtime(pl.mtime(i)))
                segs[4] = (self.fit(date, bw) + "  ", P["dim"], False)
            elif self.esort == "plays" and bw:  # most played, it shows how many times each was played
                n = tot.get(Stats.key(pl.name(i), pl.artist(i), pl.album(i)), (0, 0.0))[0]
                segs[4] = (self.fit(_n("{n} play", "{n} plays", n), bw) + "  ", P["dim"], False)
            rows.append(segs)
        self.draw_rows(y + 1, x + 2, h - 2, w - 4, rows, self.ecur, "edit")

    def body_keep(self, y, x, h, w):
        pl, P = self.pl, self.P
        self.box(y, x, h, w, _("Which songs stay? (deleting the playlist “{name}”)", name=self.kname),
                 right=_n("{n} stays", "{n} stay", len(self.ksel)) + " · " +
                 _n("{n} goes to the trash", "{n} go to the trash", len(self.kshared) - len(self.ksel) + len(self.krest)))
        iw = w - 4
        nw = max(10, int(iw * 0.38))
        aw = max(8, int(iw * 0.2))
        rows = []
        for i in self.kshared:
            on = i in self.ksel
            also = _("also in: {names}", names=", ".join(self.other_lists(i, self.kname)))
            rows.append([(" ✔ " if on else " ✗ ", P["green"] if on else P["faint"], True),
                         (self.fit(pl.name(i), nw) + "  ", P["white"] if on else P["text"], on),
                         (self.fit(pl.artist(i) or "—", aw) + "  ", P["dim"], False),
                         (also, P["faint"], False)])
        self.draw_rows(y + 1, x + 2, h - 2, iw, rows, self.kcur, "keep")

    def st_prefix(self):
        """Period chosen in the stats: "" (all time), "2025" (year), "2025-03" (month) or "2025-03-14" (day)."""
        return {"all": "", "year": self.st_at[:4], "month": self.st_at[:7], "day": self.st_at}[self.st_kind]

    def st_label(self, kind, at):
        if kind == "all":
            return _("All time")
        if kind == "year":
            return at[:4]
        if kind == "month":
            return _("{month} {year}", month=MONTHS[int(at[5:7]) - 1], year=at[:4])
        return _("{day} {month} {year}", day=int(at[8:10]), month=MONTHS[int(at[5:7]) - 1], year=at[:4])

    def st_move(self, delta):
        """[ / ]: previous/next year, month or day (between the first day with listening and today)."""
        if self.st_kind == "all":
            self.st_kind = "year"
            return
        first, today = self.pl.stats.first_day(), time.strftime("%Y-%m-%d")
        if self.st_kind == "day":
            new = (datetime.date.fromisoformat(self.st_at) + datetime.timedelta(days=delta)).isoformat()
            if not first <= new <= today:
                return
        else:  # the same day number in the other month (or its last day)
            ym = shift_month(self.st_at[:7], delta * (12 if self.st_kind == "year" else 1))
            if self.st_kind == "year":  # year: any day of it works, as long as the year has listening
                ym = min(ym, today[:7])
                if ym[:4] < first[:4]:
                    return
            elif not first[:7] <= ym <= today[:7]:
                return
            new = min(with_day(ym, int(self.st_at[8:10])), today)
        self.st_at, self.st_scroll = new, 0

    def draw_stats_chart(self, y, x, w):
        """Retrospective: bars per year (all time), month by month (in the year and in the month) or day by day
        (in the day). Clicking picks the period."""
        P, st = self.P, self.pl.stats
        now = time.strftime("%Y-%m-%d")  # also compares with years and months: '2026-11' < '2026-11-27'
        days = self.st_kind == "day"
        if self.st_kind == "all":
            first = int(st.first_month()[:4])
            keys = [str(a) for a in range(first, int(now[:4]) + 1)]
            values, labels = st.series("", 4), keys
        elif days:
            ym = self.st_at[:7]
            keys = [with_day(ym, d) for d in range(1, calendar.monthrange(int(ym[:4]), int(ym[5:7]))[1] + 1)]
            values, labels = st.series(ym, 10), [str(int(k[8:])) for k in keys]
        else:
            keys = [f"{self.st_at[:4]}-{m:02d}" for m in range(1, 13)]
            values, labels = st.series(self.st_at[:4], 7), [MONTHS[m][:3] for m in range(12)]
        top = max(values.values(), default=0) or 1
        sw = max(3 if days else 5, min(9, w // len(keys)))
        fit = max(1, w // sw)
        if days:  # the days that fit around the chosen one
            start = max(0, min(keys.index(self.st_at) - fit // 2, len(keys) - fit))
        else:  # many years: the most recent ones
            start = max(0, len(keys) - fit)
        keys, labels = keys[start:start + fit], labels[start:start + fit]
        steps, rows = " ▁▂▃▄▅▆▇█", 3
        for n, (k, label) in enumerate(zip(keys, labels)):
            cx = x + n * sw
            v = values.get(k, 0)
            fill = max(1, round(v / top * rows * 8)) if v > 0 else 0
            sel = k == self.st_prefix() and self.st_kind in ("month", "day")
            fg = P["white"] if sel else P["acc"] if self.st_kind in ("all", "year") else P["dim"]
            bw = sw - 2 if sw >= 5 else sw - 1
            for r in range(rows):
                part = max(0, min(8, fill - 8 * r))
                if part:
                    self.put(y + rows - 1 - r, cx, steps[part] * bw, self.col(fg))
            if not v and k <= now:
                self.put(y + rows - 1, cx, "·".center(bw), self.col(P["faint"]))
            self.put(y + rows, cx, label.center(bw)[:bw],
                     self.col(P["white"] if sel else P["faint"] if k > now else P["dim"], P["selbg"] if sel else -1,
                              bold=sel))
            if self.st_kind == "all":
                kind, at = "year", min(k + "-12-31", now)
            elif days:
                kind, at = "day", k
            else:
                kind, at = "month", min(with_day(k, int(self.st_at[8:10])), now)
            if k <= now:
                self.hits.append(("stats_period", y, y + rows, cx, cx + bw - 1, kind, at))

    def body_stats(self, y, x, h, w):
        """Stats: time listened (all time, in a year or in a month, past ones too), a retrospective in
        bars and the most listened songs, artists and albums in the chosen period."""
        P, st = self.P, self.pl.stats
        per = self.st_prefix()
        self.box(y, x, h, w, _("Listening statistics") + " · " + self.st_label(self.st_kind, self.st_at),
                 right=_("since {date}", date=st.since))
        cx = x + 3
        for kind, prefix in (("all", ""), ("year", self.st_at[:4]), ("month", self.st_at[:7]), ("day", self.st_at)):
            on = kind == self.st_kind
            chip = f" {self.st_label(kind, self.st_at)}: ⏱ {fmt_hours(st.totals(prefix)[0])} "
            self.put(y + 1, cx, chip, self.col(P["white"] if on else P["dim"], P["selbg"] if on else -1, bold=on))
            self.hits.append(("stats_period", y + 1, y + 1, cx, cx + len(chip) - 1, kind, self.st_at))
            cx += len(chip) + 2
        hint = _("{p} period  {[}/{]} earlier/later")
        if cx + len(re.sub(r"[{}]", "", hint)) < x + w - 1:  # only if it fits entirely (it's also in the footer)
            self.put_help(y + 1, cx, hint)
        secs, plays, n_songs = st.totals(per)
        self.put(y + 2, x + 4, _n("{n} play", "{n} plays", plays) + "  ·  " +
                 _n("{n} different song", "{n} different songs", n_songs), self.col(P["faint"]), maxw=w - 8)
        ly, lh = y + 4, h - 5
        if h >= 18:  # the retrospective bars fit
            self.draw_stats_chart(y + 4, x + 4, w - 8)
            ly, lh = y + 9, h - 10
        lists = [(_("Most listened songs"), st.top_tracks(per)), (_("Most listened artists"), st.top_artists(per)),
                 (_("Most listened albums"), st.top_albums(per))]
        cols = 3 if w >= 120 else 1
        self.st_list %= len(lists)
        shown = lists if cols == 3 else [lists[self.st_list]]
        longest = max(len(rows) for _t, rows in shown)
        self.st_scroll = max(0, min(self.st_scroll, longest - (lh - 1)))
        cw = (w - 4) // cols
        self.hits.append(("stats", ly, ly + lh - 1, x, x + w - 1))  # mouse wheel scrolls the lists
        for n, (title, rows) in enumerate(shown):
            cx = x + 2 + n * cw
            head = title if cols == 3 else f"‹ {title} ›  ({self.st_list + 1}/{len(lists)})"
            self.put(ly, cx + 1, head, self.col(P["acc"], bold=True), maxw=cw - 2)
            if not rows:
                if n == 0 or cols == 1:
                    self.put(ly + 2, cx + 1, _("nothing yet — play some music"), self.col(P["faint"]), maxw=cw - 2)
                continue
            for r, g in enumerate(rows[self.st_scroll:self.st_scroll + lh - 1]):
                rank = self.st_scroll + r + 1
                right = fmt_hours(g["seconds"]).rjust(10) + f"{g['plays']:>6}×"
                tw = max(4, cw - 5 - len(right) - 2)
                sub = g.get("artist") if g["name"] != g.get("artist") else ""
                main = self.fit(g["name"], tw)
                if sub and len(g["name"]) + 3 < tw:
                    main = g["name"] + " · "
                    self.put(ly + 1 + r, cx + 5 + len(main), self.fit(sub, tw - len(main)), self.col(P["dim"]))
                self.put(ly + 1 + r, cx, f"{rank:>3}. ", self.col(P["yel"] if rank <= 3 else P["faint"], bold=rank <= 3))
                self.put(ly + 1 + r, cx + 5, main, self.col(P["white"] if rank <= 3 else P["text"], bold=rank <= 3),
                         maxw=tw)
                self.put(ly + 1 + r, cx + cw - len(right) - 1, right, self.col(P["dim"]))

    # ---------- right panel ----------
    def draw_side(self, y, x, h, w):
        mode = self.mode
        if mode == "queue":
            self.draw_lyrics(y, x, h, w)
        elif mode == "search":
            self.draw_preview(y, x, h, w)
        elif mode == "sync":
            self.draw_sync(y, x, h, w)
        elif mode in ("youtube", "album"):
            self.draw_downloads(y, x, h, w)
        else:
            self.draw_item_preview(y, x, h, w)

    def draw_item_preview(self, y, x, h, w):
        pl, P = self.pl, self.P
        items = self.menu_items()
        if not items:
            self.box(y, x, h, w, "", focus=False)
            return
        item = items[max(0, min(self.mcur[self.mode], len(items) - 1))]
        songs = self.item_songs(item)
        real_album = item[0] == "album" and item[1] != NO_ALBUM
        by_date = item == ("album", NO_ALBUM) and pl.loose_sort() == "mtime"
        right = f"{len(songs)} · {self.total_time(songs)}"
        if item == ("album", NO_ALBUM):
            right += " · " + pl.loose_label()
        self.box(y, x, h, w, _("Songs"), right=right, focus=False)
        ty = y + 1
        if real_album and self.art_ok and songs and h >= 18:
            self.draw_art(ty + 1, x + (w - 24) // 2, 24, 12, self.cover_for(songs[0]))
            ty += 14
        for n, s in enumerate(songs[:max(0, y + h - 1 - ty)]):
            m = pl.meta.get(s) or {}
            num = f"{m['track']:>2}." if real_album and m.get("track") else f"{n + 1:>2}."
            self.put(ty + n, x + 2, num + " ", self.col(P["faint"]))
            name = pl.name(s) if real_album or not pl.artist(s) else f"{pl.name(s)} — {pl.artist(s)}"
            date = time.strftime("%Y-%m-%d", time.localtime(pl.mtime(s))) if by_date else ""
            self.put(ty + n, x + 6, name, self.col(P["text"]), maxw=w - 8 - (len(date) + 2 if date else 0))
            if date:
                self.put(ty + n, x + w - 2 - len(date), date, self.col(P["faint"]))

    def draw_downloads(self, y, x, h, w):
        P, d = self.P, self.dl
        self.box(y, x, h, w, _("Downloads"), focus=False)
        lines = []
        if d["cur"]:
            lines.append(("⇩ ", d["cur"]["name"], f"  {d['pct']}", P["acc"]))
        for it in d["queue"]:
            lines.append(("· ", it["name"], "  " + _("queued"), P["dim"]))
        for ok, name in reversed(d["done"][-12:]):
            lines.append(("✔ " if ok else "✘ ", name, "" if ok else "  " + _("error"), P["green"] if ok else P["red"]))
        if not lines:
            self.center(y + h // 2, x + 1, w - 2, _("nothing downloaded yet"), self.col(P["faint"]))
        for n, (icon, name, extra, c) in enumerate(lines[:h - 2]):
            self.put(y + 1 + n, x + 2, icon, self.col(c, bold=True))
            self.put(y + 1 + n, x + 4, self.fit(name, w - 8 - len(extra)) + extra, self.col(P["text"]), maxw=w - 6)

    def draw_lyrics(self, y, x, h, w):
        """Karaoke-style lyrics: current line in the middle and highlighted."""
        pl, P = self.pl, self.P
        if pl.stopped:
            self.box(y, x, h, w, _("Lyrics"), focus=False)
            self.center(y + h // 2, x + 2, w - 4, _("No song playing"), self.col(P["dim"]))
            return
        cur, t = pl.current(), pl.position() + LYRICS_LEAD
        self.load_lyrics(cur)
        entries, synced = self.lyr
        title = _("Lyrics") + (" ♫" if synced else (" ♪ · " + _("no timing") if entries else ""))
        if synced and self.lyr_offset:
            title += " · " + (_("{s} s earlier", s=decimal(abs(self.lyr_offset))) if self.lyr_offset > 0
                              else _("{s} s later", s=decimal(abs(self.lyr_offset))))
        self.box(y, x, h, w, title, focus=False)
        ix, iw, ih = x + 2, w - 4, h - 2
        if not entries:
            self.center(y + h // 2 - 1, ix, iw, _("This song has no saved lyrics"),
                        self.col(P["dim"]))
            hint = _("{b} search online   {L} write")
            self.put_help(y + h // 2 + 1, ix + max(0, (iw - len(re.sub(r"[{}]", "", hint))) // 2), hint)
            return
        rows = []
        for n, (_t, text) in enumerate(entries):
            for part in (textwrap.wrap(text, max(10, iw)) or [""]):
                rows.append((n, part))
        if synced:
            now = -1
            for n, (ts, _t) in enumerate(entries):
                if ts <= t:
                    now = n
            first = next((i for i, r in enumerate(rows) if r[0] == now), 0)
            start = first - ih // 2 if now >= 0 else -ih // 2
            for r in range(ih):
                i = start + r
                if not 0 <= i < len(rows):
                    continue
                n, part = rows[i]
                dist = n - now
                if dist == 0:
                    attr = self.col(P["white"], bold=True)
                elif 0 < dist <= 2:
                    attr = self.col(P["text"])
                elif dist < 0:
                    attr = self.col(P["faint"])
                else:
                    attr = self.col(P["dim"])
                self.center(y + 1 + r, ix, iw, part, attr)
            if now < 0:
                self.center(y + 1 + ih // 2 - 2, ix, iw, "♪  ♪  ♪", self.col(P["faint"]))
        else:
            start = self.lyr_scroll = max(0, min(self.lyr_scroll, len(rows) - ih))
            for r in range(ih):
                if start + r < len(rows):
                    self.center(y + 1 + r, ix, iw, rows[start + r][1], self.col(P["text"]))
            self.put_help(y + h - 1, x + 2, _(" {t} sync by hand · {B} search for a synced version "), maxw=w - 10)
            if len(rows) > ih:
                pct = f" {int(100 * min(1, (start + ih) / len(rows)))}% "
                self.put(y + h - 1, x + w - 2 - len(pct), pct, self.col(P["dim"]))

    def draw_preview(self, y, x, h, w):
        P = self.P
        self.box(y, x, h, w, _("Preview"), focus=False)
        if self.bstate or not self.bres:
            return
        lines, _synced = parse_lyrics(result_text(self.bres[self.bcur]).splitlines())
        rows = []
        for _t, text in lines:
            rows += textwrap.wrap(text, max(10, w - 4)) or [""]
        for r, line in enumerate(rows[:max(0, h - 2)]):
            self.center(y + 1 + r, x + 2, w - 4, line, self.col(P["text"]))

    def draw_sync(self, y, x, h, w):
        sy, P = self.sync, self.P
        done = len(sy["times"])
        self.box(y, x, h, w, _("Syncing · {done}/{n} lines", done=done, n=len(sy["lines"])))
        ih = h - 2
        start = max(0, min(done - ih // 2, len(sy["lines"]) - ih))
        for r in range(ih):
            i = start + r
            if i >= len(sy["lines"]):
                break
            if i < done:
                stamp, attr = fmt(sy["times"][i]).rjust(5) + "  ", self.col(P["green"])
            elif i == done:
                stamp, attr = "  ▶    ", self.col(P["white"], P["selbg"], bold=True)
            else:
                stamp, attr = "       ", self.col(P["dim"])
            self.put(y + 1 + r, x + 2, self.fit(stamp + sy["lines"][i], w - 4), attr)

    # ---------- mouse ----------
    def select(self, key, i):
        if key == "queue":
            if 0 <= i < len(self.vis):
                self.pl.cursor = self.vis[i]
        elif key in ("playlists", "artists", "albums"):
            self.mcur[key] = i
        else:
            setattr(self, {"youtube": "ycur", "search": "bcur", "add": "acur", "edit": "ecur", "keep": "kcur", "album": "alcur"}[key], i)

    def on_mouse(self, mx, my, bs):
        pl = self.pl
        if self.help_open or self.report:
            self.help_open, self.report = False, None
            return
        up = bs & curses.BUTTON4_PRESSED
        down = bs & getattr(curses, "BUTTON5_PRESSED", 0)
        click = bs & (curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED)
        double = bs & curses.BUTTON1_DOUBLE_CLICKED
        for hit in reversed(self.hits):
            kind, y0, y1, x0, x1 = hit[:5]
            if not (y0 <= my <= y1 and x0 <= mx <= x1):
                continue
            if kind == "list":
                key, sc, n = hit[5:]
                i = sc + (my - y0)
                cur = self.cursor_index(key)
                if up or down:
                    self.select(key, max(0, min(n - 1, cur + (-3 if up else 3))))
                elif i < n and (click or double):
                    self.select(key, i)
                    if double and key == self.mode:  # double click = Enter (in the editor, mark)
                        getattr(self, "key_" + self.mode)(ord(" ") if key in ("edit", "keep") else 10)
            elif kind == "stats_period":
                if not (click or double):
                    continue
                self.st_kind, self.st_at, self.st_scroll = hit[5], hit[6], 0
            elif kind == "stats":
                if not (up or down):
                    continue
                self.st_scroll = max(0, self.st_scroll + (-3 if up else 3))
            elif not (click or double):
                continue
            elif kind == "tab" and self.mode in TAB_OF and self.mode not in ("sync", "edit", "keep"):
                self.mode = hit[5]
            elif kind == "seek" and pl.duration:
                pct = 100 * (mx - x0) / max(1, x1 - x0)
                pl.mpv.cmd("seek", max(0, min(100, pct)), "absolute-percent")
            elif kind == "pause":
                pl.toggle_pause()
            elif kind == "shuffle":
                pl.toggle_shuffle()
            elif kind == "repeat":
                pl.repeat = (pl.repeat + 1) % len(REPEAT_MODES)
            return

    def cursor_index(self, key):
        if key == "queue":
            return self.vis.index(self.pl.cursor) if self.pl.cursor in self.vis else 0
        if key in ("playlists", "artists", "albums"):
            return self.mcur[key]
        return getattr(self, {"youtube": "ycur", "search": "bcur", "add": "acur", "edit": "ecur", "keep": "kcur", "album": "alcur"}[key])

    # ---------- queue filter ----------
    def filter_key(self, ch, k):
        pl = self.pl
        if k == 27:
            self.filter, self.filter_typing = "", False
        elif k in (10, 13, curses.KEY_ENTER):
            self.filter_typing = False
            if not self.filter:
                return
            if not self.visible():
                self.say(_("Nothing matches the filter."))
        elif k in (curses.KEY_BACKSPACE, 127, 8):
            if not self.filter:
                self.filter_typing = False
            self.filter = self.filter[:-1]
        elif k in (curses.KEY_UP, curses.KEY_DOWN):
            self.nav(-1 if k == curses.KEY_UP else 1)
            return
        elif isinstance(ch, str) and ch.isprintable():
            self.filter += ch
        vis = self.visible()
        if vis and pl.cursor not in vis:
            pl.cursor = vis[0]

    def nav(self, delta, to=None):
        """Moves the queue cursor within the visible songs (respects the filter)."""
        pl = self.pl
        vis = self.visible()
        if not vis:
            return
        i = vis.index(pl.cursor) if pl.cursor in vis else 0
        if to == "first":
            i = 0
        elif to == "last":
            i = len(vis) - 1
        else:
            i = max(0, min(len(vis) - 1, i + delta))
        pl.cursor = vis[i]

    # ---------- menus: playlists, artists, albums ----------
    def key_menu(self, k):
        pl = self.pl
        mode = self.mode
        items = self.menu_items(mode)
        if k in (27, ord("f")):
            self.mode = "queue"
            return
        if k == ord("N") and mode == "playlists":
            self.new_playlist()
            return
        if not items:
            return
        n = len(items)
        c = self.mcur[mode] = max(0, min(self.mcur[mode], n - 1))
        kind, sel = items[c]
        if k in (curses.KEY_UP, ord("k")):
            self.mcur[mode] = max(0, c - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.mcur[mode] = min(n - 1, c + 1)
        elif k == curses.KEY_HOME:
            self.mcur[mode] = 0
        elif k == curses.KEY_END:
            self.mcur[mode] = n - 1
        elif k == curses.KEY_PPAGE:
            self.mcur[mode] = max(0, c - 10)
        elif k == curses.KEY_NPAGE:
            self.mcur[mode] = min(n - 1, c + 10)
        elif k in (10, 13, curses.KEY_ENTER) and not self.item_songs(items[c]):
            self.say(_("No songs here yet — download some on the Download tab (y)."))
        elif k in (10, 13, curses.KEY_ENTER):
            if kind in ("artist", "album", "unlisted"):
                pl.switch(None, (kind, sel))
            else:
                pl.switch(sel)
            self.filter = ""
            self.mode = "queue"
            self.say(_("Playing: {what}.", what=pl.label()))
        elif k == ord("a"):
            self.add_item_to_queue(items[c])
        elif k in (ord("o"), ord("O")) and mode == "albums":
            if sel == NO_ALBUM:
                how = pl.toggle_loose_sort(reverse=k == ord("O"))
                self.say(_("“{name}” now sorted: {how}.", name=NO_ALBUM_NAME, how=how))
            else:
                self.say(_("Albums keep the disc order — o and O only sort “{name}”.", name=NO_ALBUM_NAME))
        elif k in (ord("e"), ord("R"), ord("d")):
            if kind == "all":
                self.say(_("'{all}' can't be edited — create a playlist with N.",
                           all=ALL))
            elif kind == "unlisted":
                self.say(_("“{name}” is automatic — a song leaves it when you add it to a playlist (e on the playlist).",
                           name=self.item_name(items[c])))
            elif kind in ("artist", "album"):
                self.say(_("Artists and albums are automatic — to change them, edit the song in the queue with i."))
            elif k == ord("e"):
                self.ename, self.esel, self.ecur = sel, set(pl.lists[sel]), 0
                self.mode = "edit"
            elif k == ord("R"):
                new = self.ask_name(_("New name (Esc cancels): "), sel, current=sel)
                if new and new != sel:
                    pl.rename_playlist(sel, new)
                    self.mcur["playlists"] = self.menu_items("playlists").index(("playlist", new))
                    self.say(_("Playlist renamed to '{name}'.", name=new))
            else:
                self.delete_playlist_ask(sel)

    key_playlists = key_artists = key_albums = key_menu

    def item_name(self, item):
        kind, key = item
        if kind == "all":
            return ALL
        if kind == "playlist":
            return key
        g = self.pl.group(item)
        return g["name"] if g else ""

    def add_item_to_queue(self, item):
        """a on the Playlists/Artists/Albums tabs: the songs of the playlist, artist or album go to the end of
        the queue; no playlist changes (adding two playlists doesn't join them)."""
        pl, songs, name = self.pl, self.item_songs(item), self.item_name(item)
        if not songs:
            self.say(_("No songs here yet — download some on the Download tab (y)."))
            return
        n = pl.add_to_queue(songs)
        if not n:
            self.say(_("The songs of '{name}' are already in the queue.", name=name))
        else:
            self.say(_n("{n} song of '{name}' added to the end of the queue (no playlist changed).",
                        "{n} songs of '{name}' added to the end of the queue (no playlist changed).", n, name=name))

    def key_stats(self, k):
        if k in (27, ord("f")):
            self.mode = "queue"
        elif k in (curses.KEY_UP, ord("k")):
            self.st_scroll = max(0, self.st_scroll - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.st_scroll += 1  # the limit is adjusted when drawing
        elif k == curses.KEY_PPAGE:
            self.st_scroll = max(0, self.st_scroll - 10)
        elif k == curses.KEY_NPAGE:
            self.st_scroll += 10
        elif k == curses.KEY_HOME:
            self.st_scroll = 0
        elif k == ord("p"):
            order = ["all", "year", "month", "day"]
            self.st_kind, self.st_scroll = order[(order.index(self.st_kind) + 1) % len(order)], 0
        elif k in (ord("["), ord("]")):
            self.st_move(-1 if k == ord("[") else 1)
        elif k in (curses.KEY_LEFT, curses.KEY_RIGHT, ord("h"), ord("l")):
            self.st_list += -1 if k in (curses.KEY_LEFT, ord("h")) else 1
            self.st_scroll = 0

    def open_menu_for_current(self):
        """f: opens the tab of the playlist/artist/album that's playing, with it already selected."""
        cur = self.current_item()
        mode = {"artist": "artists", "album": "albums"}.get(cur[0], "playlists")
        items = self.menu_items(mode)
        self.mcur[mode] = items.index(cur) if cur in items else 0
        self.mode = mode

    def run(self):
        self.setup_colors()
        if not self.pl.manual:
            self.say(_("Your music folder is empty. Press / to search YouTube or A to download a whole album."))
        threading.Thread(target=self.load_durations, daemon=True).start()
        while True:
            self.scr.timeout(self.tick())
            self.draw()
            if self.yt_fix and self.yt_fix_state == "ask" and not self.help_open:
                self.ask_yt_fix()
                continue
            if self.question and not self.task and not self.help_open:
                self.ask_question()
                continue
            try:
                ch = self.scr.get_wch()
            except curses.error:
                continue  # no key in 250 ms: just redraw
            k = ord(ch) if isinstance(ch, str) else ch
            if self.help_open or self.report:
                self.help_open, self.report = False, None
                if k != curses.KEY_MOUSE:
                    continue
            if k == curses.KEY_MOUSE:
                try:
                    _id, mx, my, _z, bs = curses.getmouse()
                except curses.error:
                    continue
                self.on_mouse(mx, my, bs)
                continue
            if k == curses.KEY_RESIZE:
                self.img_shown = None  # positions changed: redraw the covers
                if self.gfx and cell_pixels() != self.cell_px:  # font changed (zoom): redo the images
                    self.cell_px, self.img_seq = cell_pixels(), {}
                continue
            if self.filter_typing:
                self.filter_key(ch, k)
                continue
            if k == ord("?"):
                self.help_open = True
                continue
            if k == ord(":") and self.mode in [t for t, _ in TABS]:
                self.command()
                continue
            if k in (9, curses.KEY_BTAB) and self.mode in [t for t, _ in TABS]:
                order = [t for t, _ in TABS]
                self.mode = order[(order.index(self.mode) + (1 if k == 9 else -1)) % len(order)]
                continue
            if k == ord("y") and self.mode in [t for t, _ in TABS] and self.mode != "queue":
                self.youtube()  # searching YouTube works on any tab
                continue
            if self.mode in ("playlists", "artists", "albums", "youtube", "album", "stats") and \
                    (k in (ord(" "), ord("s"), ord("r"), ord("+"), ord("="), ord("-")) or
                     (k in (ord("n"), ord("p")) and self.mode != "stats")):  # p is the period on Stats
                # pause, next/previous, shuffle, repeat and volume work on any tab (as in the queue)
                if k == ord(" "):
                    self.pl.toggle_pause()
                elif k == ord("n"):
                    self.pl.advance()
                elif k == ord("p"):
                    self.pl.previous()
                elif k == ord("s"):
                    self.pl.toggle_shuffle()
                elif k == ord("r"):
                    self.pl.repeat = (self.pl.repeat + 1) % len(REPEAT_MODES)
                else:
                    self.pl.mpv.cmd("add", "volume", -5 if k == ord("-") else 5)
                continue
            if k in (ord("q"), ord("Q")) and self.mode not in ("edit", "keep", "sync"):
                if self.task:
                    ans = self.prompt(_("“{task}” is still running and will stop halfway. Quit anyway? (y/n): ",
                                        task=self.task["label"]))
                    if not is_yes(ans):
                        continue
                elif self.dl["running"]:
                    ans = self.prompt(_("Downloads are in progress and will be lost. Quit anyway? (y/n): "))
                    if not is_yes(ans):
                        continue
                break
            getattr(self, "key_" + self.mode)(k)

    def tick(self):
        """Redraw interval: faster with lyrics on screen, so they follow the music."""
        lyrics = (self.mode == "queue" and self.show_lyrics) or self.mode == "sync"
        if self.viz_on_screen or self.anim_on_screen:
            return 40  # animated bars or animation
        return 80 if lyrics else 250

    def load_durations(self):
        """Reads each song's duration (ffprobe) in the background, for the 'Time' column."""
        for path in list(self.pl.songs):
            song_meta(path)

    # --- lyrics ---
    def is_synced(self, idx):
        """Do the saved lyrics have line timings? (cached by the file's modification time)"""
        path = lyrics_path(self.pl.folder, self.pl.songs[idx])
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return False
        cache = self.__dict__.setdefault("_sync_cache", {})
        if cache.get(path, (None,))[0] != mtime:
            lines = read_lyrics(self.pl.folder, self.pl.songs[idx]) or []
            cache[path] = (mtime, parse_lyrics(lines)[1])
        return cache[path][1]

    def lyrics_mark(self, idx):
        if not self.has_lyrics(idx):
            return "  "
        return " ♫" if self.is_synced(idx) else " ♪"

    def has_lyrics(self, idx):
        return os.path.exists(lyrics_path(self.pl.folder, self.pl.songs[idx]))

    def load_lyrics(self, idx, force=False):
        if idx != self.lyr_song or force:
            lines = read_lyrics(self.pl.folder, self.pl.songs[idx])
            self.lyr = parse_lyrics(lines) if lines else ([], False)
            self.lyr_offset = lyrics_offset(lines or [])
            self.lyr_song = idx
            self.lyr_scroll = 0

    def adjust_lyrics(self, delta):
        """( and ): moves the playing song's lyrics earlier/later by 0.25 s and saves the offset in the file."""
        pl = self.pl
        if pl.stopped:
            return self.say(_("No song playing."))
        idx = pl.current()
        path = lyrics_path(pl.folder, pl.songs[idx])
        lines = read_lyrics(pl.folder, pl.songs[idx]) or []
        if not parse_lyrics(lines)[1]:
            self.say(_("These lyrics have no timing — sync them with t or search for a synced version with B."))
            return
        ms = round((lyrics_offset(lines) + delta) * 1000)
        lines = [l for l in lines if not LRC_OFFSET.match(l.strip())]
        if ms:
            lines.insert(0, f"[offset:{ms:+d}]")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self.load_lyrics(idx, force=True)
        if not ms:
            self.say(_("Lyrics back to their original timing."))
        elif ms > 0:
            self.say(_("Lyrics {s} s earlier (saved for this song).",
                       s=decimal(abs(ms) / 1000)))
        else:
            self.say(_("Lyrics {s} s later (saved for this song).",
                       s=decimal(abs(ms) / 1000)))

    def edit_lyrics(self, idx):
        pl = self.pl
        path = lyrics_path(pl.folder, pl.songs[idx])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        existed = os.path.exists(path)
        old = read_lyrics(pl.folder, pl.songs[idx]) or []
        with open(path, "w", encoding="utf-8") as f:  # clean file, without instructions
            f.write("\n".join(old) + ("\n" if old else ""))
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or \
            next((e for e in ("nano", "micro", "vim", "nvim", "vi") if shutil.which(e)), None)
        if not editor:
            self.say(_("No text editor found. Write the lyrics in: {path}",
                       path=path))
            return
        self.clear_images()
        curses.def_prog_mode()
        curses.endwin()
        try:
            subprocess.call(editor.split() + [path])
        finally:
            curses.reset_prog_mode()
            self.scr.clear()
            curses.curs_set(0)
        if read_lyrics(pl.folder, pl.songs[idx]) is None:
            os.remove(path)
            self.say(_("Lyrics deleted.") if existed else _("No lyrics saved."))
        else:
            self.say(_("Lyrics for '{song}' saved. Press l to see them.",
                       song=pl.name(idx)))
        self.load_lyrics(pl.current(), force=True)

    def start_search(self, song, query=None):
        """Single search in the background; results show up in 'search' mode."""
        self.bsong, self.bres, self.bcur = song, [], 0
        self.bstate = _("Searching online…")
        self.mode = "search"

        def work():
            try:
                res = lyrics_candidates(self.pl.songs[song], query, self.pl.artist(song), self.pl.name(song))[:20]
            except (OSError, ValueError) as e:
                res, err = [], _("Search error (no internet?): {err}", err=e)
            else:
                err = "" if res else _("No lyrics found. Press / to search another text.")
            if self.bsong == song and self.mode == "search":
                self.bres, self.bcur, self.bstate = res, 0, err
        threading.Thread(target=work, daemon=True).start()

    def start_batch(self):
        pl = self.pl
        if self.batch:
            self.batch["cancel"] = True
            return
        missing = [i for i in pl.order if not self.has_lyrics(i)]
        plain = [i for i in pl.order if self.has_lyrics(i) and not self.is_synced(i)]
        if not missing and not plain:
            self.say(_("All songs in '{what}' already have synced lyrics.",
                       what=pl.label()))
            return
        parts = []
        if missing:
            parts.append(_n("the lyrics of {n} song without lyrics", "the lyrics of {n} songs without lyrics", len(missing)))
        if plain:
            parts.append(_n("the synced version of {n} untimed lyric", "the synced version of {n} untimed lyrics", len(plain)))
        ans = self.prompt(_("Search online for {what}? (y/n): ",
                            what=_(" and ").join(parts)))
        if not is_yes(ans):
            return
        todo = missing + plain
        b = self.batch = {"total": len(todo), "done": 0, "found": 0, "synced": 0, "missing": [],
                          "cancel": False}

        def work():
            for i in todo:
                if b["cancel"]:
                    break
                path = pl.songs[i]
                upgrade = i in plain  # already has lyrics, only the timing is missing
                try:
                    res = lyrics_candidates(path, artist=pl.artist(i), title=pl.name(i))
                except (OSError, ValueError):
                    res = []
                if upgrade:  # only replaces them if it finds a timed version
                    res = [x for x in res if x.get("syncedLyrics")]
                if res:
                    write_lyrics(pl.folder, path, result_text(res[0]))
                    b["synced" if upgrade else "found"] += 1
                    self.lyr_song = None  # forces the displayed lyrics to reload
                else:
                    b["missing"].append(pl.name(i))
                b["done"] += 1
                time.sleep(0.2)  # be nice to the server
            self.batch = None
            text = _("Lyrics: {n} found", n=b["found"])
            if b["synced"]:
                text += _(", {n} replaced by the synced version", n=b["synced"])
            if b["missing"]:
                text += _("; no result: {names} (try b, or t to sync by hand)",
                          names=", ".join(b["missing"]))
            if b["cancel"]:
                text = _("Search cancelled. ") + text
            self.say(text)
        threading.Thread(target=work, daemon=True).start()

    # --- syncing lyrics by hand ---
    def start_sync(self):
        pl = self.pl
        if pl.stopped:
            return self.say(_("Play the song before syncing its lyrics."))
        idx = pl.current()
        lines = [l for l in (read_lyrics(pl.folder, pl.songs[idx]) or []) if l.strip()]
        lines = [LRC_TAG.sub("", l).strip() for l in lines]
        lines = [l for l in lines if l and not re.match(r"^\[[a-z]+:.*\]$", l, re.I)]
        if not lines:
            self.say(_("The playing song has no saved lyrics — use b to search or L to write them."))
            return
        if self.is_synced(idx):
            ans = self.prompt(_("These lyrics are already synced. Sync them again by hand? (y/n): "))
            if not is_yes(ans):
                return
        self.sync = {"song": idx, "lines": lines, "times": []}
        pl.mpv.cmd("seek", 0, "absolute")
        pl.mpv.cmd("set_property", "pause", False)
        self.mode = "sync"
        self.say(_("The song went back to the start. Press Enter when each line begins."))

    def key_sync(self, k):
        sy, pl = self.sync, self.pl
        if pl.current() != sy["song"]:
            self.mode = "queue"
            self.say(_("The song changed — syncing cancelled."))
            return
        if k == 27:
            self.mode = "queue"
            self.say(_("Syncing cancelled (the lyrics stayed as they were)."))
        elif k in (10, 13, curses.KEY_ENTER):
            t = pl.time
            if sy["times"] and t < sy["times"][-1]:
                t = sy["times"][-1] + 0.1  # keeps the order if you went back in the song
            sy["times"].append(t)
            if len(sy["times"]) == len(sy["lines"]):
                text = "\n".join(f"[{int(t // 60):02d}:{t % 60:05.2f}]{line}"
                                 for t, line in zip(sy["times"], sy["lines"]))
                write_lyrics(pl.folder, pl.songs[sy["song"]], text)
                self.lyr_song = None
                self.show_lyrics = True
                self.mode = "queue"
                self.say(_("Lyrics for '{song}' synced and saved — now they follow the music.",
                           song=pl.name(sy["song"])))
        elif k in (curses.KEY_BACKSPACE, 127, 8):
            if sy["times"]:
                back = sy["times"].pop()
                prev = sy["times"][-1] if sy["times"] else 0
                pl.mpv.cmd("seek", max(prev, back - 3), "absolute")  # goes back a bit to mark again
        elif k == ord(" "):
            pl.toggle_pause()
        elif k == curses.KEY_RIGHT:
            pl.mpv.cmd("seek", 5)
        elif k == curses.KEY_LEFT:
            pl.mpv.cmd("seek", -5)

    def key_search(self, k):
        pl = self.pl
        if k == 27:
            self.mode = "queue"
        elif k in (curses.KEY_UP, ord("k")):
            self.bcur = max(0, self.bcur - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.bcur = min(max(0, len(self.bres) - 1), self.bcur + 1)
        elif k == ord("/"):
            title = clean_title(pl.name(self.bsong))
            artist = pl.artist(self.bsong)
            q = self.prompt(_("Search (e.g. artist and song name; Esc cancels): "),
                            f"{artist} {title}" if artist else title)
            if q:
                self.start_search(self.bsong, q)
        elif k in (10, 13, curses.KEY_ENTER) and self.bres and not self.bstate:
            res = self.bres[self.bcur]
            had = self.has_lyrics(self.bsong)
            write_lyrics(pl.folder, pl.songs[self.bsong], result_text(res))
            self.lyr_song = None
            self.mode = "queue"
            self.say((_("Lyrics for '{song}' replaced ({artist}). Press l to see them.",
                        song=pl.name(self.bsong), artist=res.get("artistName")) if had else
                      _("Lyrics for '{song}' saved ({artist}). Press l to see them.",
                        song=pl.name(self.bsong), artist=res.get("artistName"))))

    def edit_info(self, idx):
        pl = self.pl
        artist = self.prompt(_("Artist of '{song}' (Esc cancels): ",
                               song=pl.name(idx)), pl.artist(idx) or "")
        if artist is None:
            return
        album = self.prompt(_("Album of '{song}' (Esc cancels): ",
                              song=pl.name(idx)), pl.album(idx) or "")
        if album is None:
            return
        title = self.prompt(_("Song name (Esc cancels): "), pl.name(idx))
        if not title:
            return
        pl.set_meta(idx, artist or None, album or None, title)
        self.say(_("Saved: '{title}' — {artist} — {album} (file: {file}).",
                   title=title, artist=artist or "—",
                   album=album or "—", file=os.path.basename(pl.songs[idx])))

    def identify_again(self):
        pl = self.pl
        if pl.ident:
            pl.ident["cancel"] = True
            return
        auto = [i for i in pl.order if (pl.meta.get(i) or {}).get("src") != "manual"]
        todo = [i for i in auto if not pl.album(i) or not pl.artist(i)]
        if todo:
            q = _n("Identify online the artist/album of {n} song without information? (y/n): ",
                   "Identify online the artist/album of {n} songs without information? (y/n): ", len(todo))
        else:
            todo = auto
            if not todo:
                self.say(_("All songs in this queue were edited by hand — nothing to identify."))
                return
            q = _n("All of them already have an artist and album. Identify the {n} song again? "
                   "(the ones edited by hand with i stay as they are) (y/n): ",
                   "All of them already have an artist and album. Identify the {n} songs again? "
                   "(the ones edited by hand with i stay as they are) (y/n): ", len(todo))
        ans = self.prompt(q)
        if is_yes(ans):
            pl.start_identify(todo)

    # --- YouTube ---
    def youtube(self, query=None):
        if not shutil.which("yt-dlp"):
            self.say(_("yt-dlp was not found. Install it with: {hint}", hint=install_hint("yt-dlp")))
            return
        if query is None:
            query = self.prompt(_("Search YouTube (artist and song, or paste a link; Esc cancels): "))
            if not query:
                return
        if re.match(r"https?://", query) and is_playlist_link(query):  # a whole playlist: all its songs
            self.playlist_link(query)
            return
        if re.match(r"https?://", query):  # direct link: download without searching
            self.enqueue({"id": query, "url": query, "name": _("song from the link"), "title": None, "channel": None})
            return
        self.yquery, self.yres, self.ycur = query, [], 0
        self.ystate = _("Searching YouTube…")
        self.mode = "youtube"

        def work():
            try:
                res, err = yt_search(query), ""
            except YtDlpError as e:
                res, err = [], _("Search error: {err}", err=e)
                self.yt_failed(str(e), query=query)
            except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                res, err = [], _("Search error: {err}", err=e)
            if not res and not err:
                err = _("Nothing found. Press / to try another text.")
            if self.yquery == query:
                self.yres, self.ycur, self.ystate = res, 0, err
        threading.Thread(target=work, daemon=True).start()

    def key_youtube(self, k):
        if k in (27, ord("f")):
            self.mode = "queue"
        elif k == ord("y") or (k == ord("/") and not self.yquery):
            self.youtube()
        elif k == ord("A"):
            self.album_find()
        elif k in (curses.KEY_UP, ord("k")):
            self.ycur = max(0, self.ycur - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.ycur = min(max(0, len(self.yres) - 1), self.ycur + 1)
        elif k == ord("/"):
            q = self.prompt(_("Search YouTube (Esc cancels): "), self.yquery)
            if q:
                self.youtube(q)
        elif k in (10, 13, curses.KEY_ENTER) and self.yres and not self.ystate:
            e = self.yres[self.ycur]
            name = yt_song_name(e.get("title"), e.get("channel") or "", self.yquery)
            self.enqueue({"id": e["id"], "url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                          "name": name, "title": e.get("title"), "channel": e.get("channel"), "query": self.yquery,
                          "official": yt_official(e, self.yquery)})

    # --- downloading a whole YouTube / YouTube Music playlist ---
    def playlist_link(self, url):
        """Reads the playlist (without downloading) and asks, on the bottom line, whether to download it."""
        self.say(_("Reading the playlist…"))

        def work():
            try:
                title, songs = yt_playlist(url)
            except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                self.say(_("Could not read the playlist: {err}", err=e))
                return
            if not songs:
                self.say(_("This playlist has no songs that can be downloaded."))
                return
            music = "music.youtube.com" in url
            with self.pl.lock:
                owned = owned_songs(self.pl)
            for s in songs:
                s["name"] = yt_song_name(s["title"], s["channel"])
                s["idx"] = owned.get((norm(s["channel"]), norm(s["name"]))) \
                    if s["channel"] else None
                if s["idx"] is None and s["channel"]:
                    s["idx"] = owned.get((chan_norm(s["channel"]), norm(s["name"])))
                s["official"] = music  # on YouTube Music the channel is the artist
            todo = [s for s in songs if s["idx"] is None]
            have = len(songs) - len(todo)
            if todo:
                skip = _(" ({n} you already have are left out)", n=have) if have else ""
                question = _n("Download {n} song from the playlist “{name}”{skip}? (y/n): ",
                              "Download {n} songs from the playlist “{name}”{skip}? (y/n): ",
                              len(todo), name=title, skip=skip)
            else:
                question = _n("You already have the {n} song of “{name}”. Make a playlist with it? (y/n): ",
                              "You already have all {n} songs of “{name}”. Make a playlist with them? (y/n): ",
                              len(songs), name=title)
            self.ask(question, lambda: self.playlist_download(title, songs))
        threading.Thread(target=work, daemon=True).start()

    def playlist_download(self, title, songs):
        """Downloads the songs you don't have; if you give a name, they all (the ones you already had too)
        go into that sarau playlist, in the YouTube order."""
        pl = self.pl
        todo = [s for s in songs if s["idx"] is None]
        while True:
            name = self.prompt(_("Make a sarau playlist with them? Name (Enter confirms, erase it or Esc for no "
                                 "playlist): "), title)
            if name != ALL:
                break
            self.say(_("'{all}' can't be used as a playlist name.", all=ALL))
        if not name and not todo:
            self.say(_("Ok, nothing to do."))
            return
        exists = bool(name) and name in pl.lists
        slots = [s["idx"] for s in songs]
        job = {"pending": len(todo), "got": 0, "failed": 0}

        def place(pos):
            if name:
                pl.insert_in_playlist(name, slots[pos], after=[i for i in slots[:pos] if i is not None],
                                      before=[i for i in slots[pos + 1:] if i is not None])

        def finish():
            text = _("Playlist “{name}” from YouTube: ", name=title) + \
                _n("{n} song downloaded", "{n} songs downloaded", job["got"])
            if job["failed"]:
                text += _(", {n} with errors", n=job["failed"])
            if name:
                text += _(" — saved in the sarau playlist “{name}” ({n} songs).",
                          name=name, n=len(pl.lists.get(name, [])))
            self.say(text)

        def done(idx, pos):
            with pl.lock:
                slots[pos] = idx
                place(pos)
                job["got"] += 1
                job["pending"] -= 1
                last = not job["pending"]
            if last:
                finish()

        def fail(_err):
            with pl.lock:
                job["failed"] += 1
                job["pending"] -= 1
                last = not job["pending"]
            if last:
                finish()

        with pl.lock:
            for pos, s in enumerate(songs):  # the ones you already have go into the playlist now
                if s["idx"] is not None:
                    place(pos)
        for pos, s in enumerate(songs):
            if s["idx"] is not None:
                continue
            item = {"id": s["id"], "url": s["url"], "name": s["name"], "title": s["title"],
                    "channel": s["channel"], "query": "", "official": s["official"], "dur": s["duration"],
                    "on_done": lambda idx, pos=pos: done(idx, pos), "on_fail": fail}
            if not self.enqueue(item, quiet=True):  # already in the download queue
                fail(None)
        where = (_(" — they go into the playlist “{name}” as they download", name=name) if name and not exists else
                 _(" — the missing ones go into the playlist “{name}” as they download", name=name) if name else "")
        if todo:
            self.say(_n("{n} song from “{title}” joined the download queue", "{n} songs from “{title}” joined the "
                        "download queue", len(todo), title=title) + where + ".")
        else:
            self.say(_("Playlist “{name}” saved ({n} songs).", name=name, n=len(pl.lists.get(name, []))))
            pl.save()

    # --- downloading a whole album ---
    def album_find(self, query=None):
        if not shutil.which("yt-dlp"):
            self.say(_("yt-dlp was not found. Install it with: {hint}", hint=install_hint("yt-dlp")))
            return
        if query is None:
            query = self.prompt(_("Download album — type the artist and the album name (Esc cancels): "),
                                self.alq if self.mode == "album" else "")
            if not query:
                return
        self.mode, self.alq, self.alres, self.alcur, self.alpick = "album", query, [], 0, None
        self.alstate = _("Looking for the album on MusicBrainz…")

        def work():
            try:
                res, err = album_search(query), ""
            except (OSError, ValueError) as e:
                res, err = [], _("Search error: {err}", err=e)
            if not res and not err:
                err = _("No album found. Press / and try with the artist and the album name.")
            if self.alq == query and self.alpick is None:
                self.alres, self.alcur, self.alstate = res, 0, err
        threading.Thread(target=work, daemon=True).start()

    def album_open(self, cand):
        a = self.alpick = dict(cand, tracks=None)
        self.alback, self.alcur = self.alcur, 0
        self.alstate = _("Getting the album's songs…")

        def work():
            try:
                tracks, err = album_tracks(a["rgid"], a["album"]), ""
            except (OSError, ValueError) as e:
                tracks, err = [], _("Error getting the songs: {err}", err=e)
            if not tracks and not err:
                err = _("MusicBrainz doesn't have this album's song list. Esc goes back.")
            if self.alpick is a:
                a["tracks"], self.alstate = tracks, err
        threading.Thread(target=work, daemon=True).start()

    def album_status(self, a, t):
        """'have' (already in the library), 'queued', 'downloading' or None (missing)."""
        key = (norm(a["artist"]), norm(t["title"]))
        if key in self.album_owned():
            return "have"
        if (self.dl["cur"] or {}).get("akey") == key:
            return "downloading"
        return "queued" if any(d.get("akey") == key for d in self.dl["queue"]) else None

    def album_owned(self):
        """(artist, song) of everything in the library, so it isn't downloaded again."""
        pl = self.pl
        sig = (len(pl.songs), len(pl.deleted), len(pl.manual), pl.meta_ver)
        if getattr(self, "_owned_sig", None) != sig:
            owned = set()
            for i in pl.library():
                m = pl.meta.get(i) or {}
                artist = m.get("artist") or (pl.file_stem(i).split(" - ") + [""])[0]
                owned.add((norm(artist), norm(pl.name(i))))
            self._owned, self._owned_sig = owned, sig
        return self._owned

    def album_download(self):
        a = self.alpick
        todo = [t for t in a["tracks"] if self.album_status(a, t) is None]
        have = sum(1 for t in a["tracks"] if self.album_status(a, t) == "have")
        if not todo:
            self.say(_("Nothing to download: all songs on this album are already downloaded or queued."))
            return
        skip = _(" ({n} you already have are left out)", n=have) if have else ""
        ans = self.prompt(_n("Download {n} song from “{album}”{skip}? (y/n): ", "Download {n} songs from “{album}”{skip}? (y/n): ",
                             len(todo), album=a["album"], skip=skip))
        if not is_yes(ans):
            return
        for t in todo:
            self.enqueue({"id": f"mb:{a['rgid']}:{t['pos']}", "url": None, "name": t["title"],
                          "search": f"{a['artist']} {t['title']}", "dur": t["dur"], "mbtitle": t["title"],
                          "akey": (norm(a["artist"]), norm(t["title"])), "title": None, "channel": None,
                          "meta": {"artist": a["artist"], "album": a["album"], "year": a.get("year"),
                                   "date": a.get("date"), "track": t["pos"], "rgid": a["rgid"], "src": "auto"}},
                         quiet=True)
        self.say(_n("{n} song from “{album}” joined the download queue{skip}.",
                    "{n} songs from “{album}” joined the download queue{skip}.", len(todo), album=a["album"], skip=skip))

    def key_album(self, k):
        if k in (27, ord("f")):
            if self.alpick:  # back to the album list
                self.alpick, self.alcur, self.alstate = None, self.alback, ""
            else:
                self.mode = "youtube"
        elif k in (ord("/"), ord("A")):
            self.album_find()
        elif k in (curses.KEY_UP, ord("k")):
            self.alcur = max(0, self.alcur - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            n = len(self.alpick.get("tracks") or []) if self.alpick else len(self.alres)
            self.alcur = min(max(0, n - 1), self.alcur + 1)
        elif k in (10, 13, curses.KEY_ENTER) and not self.alstate:
            if self.alpick:
                self.album_download()
            elif self.alres:
                self.album_open(self.alres[self.alcur])

    def yt_failed(self, err, query=None, item=None):
        """Called when yt-dlp fails. Saves what to retry after updating
        and returns True if the user is going to be asked (or the update is already in progress)."""
        if self.yt_fix_state not in ("ask", "updating") or YT_NOT_OUTDATED.search(err):
            return False
        fix = self.yt_fix or {"err": err, "search": None, "items": []}
        if query:
            fix["search"] = query
        if item:
            fix["items"].append(item)
        self.yt_fix = fix
        return True

    def ask_yt_fix(self):
        """Asks (on the bottom line) whether to update yt-dlp and try again."""
        fix = self.yt_fix
        cmd = ytdlp_update_cmd()
        if cmd is None:
            self.yt_fix, self.yt_fix_state = None, "no"
            self.give_up(fix)
            self.say(_("yt-dlp failed ({err}). It seems to come from the system: update it with the package manager "
                       "({hint}) or install the newest version with install.sh.",
                       err=fix["err"], hint=install_hint("yt-dlp")))
            return
        n = len(fix["items"])
        again = _(" and ").join(
            ([_n("downloading {n} song", "downloading {n} songs", n)] if n else [])
            + ([_("searching")] if fix["search"] else []))
        self.say(_("yt-dlp error: {err}", err=fix["err"]))
        self.draw()
        ans = self.prompt(_("yt-dlp failed and may be outdated. Update it and try {what} again? (y/n): ",
                            what=again))
        if not is_yes(ans):
            self.yt_fix, self.yt_fix_state = None, "no"
            self.give_up(fix)
            self.say(_("Ok, yt-dlp was not updated (I won't ask again until sarau is reopened)."))
            return
        self.yt_fix_state = "updating"
        self.say(_("Updating yt-dlp…"))
        threading.Thread(target=self.update_ytdlp, args=(cmd,), daemon=True).start()

    def update_ytdlp(self, cmd):
        before = ytdlp_version()
        try:
            out = subprocess.run(cmd, capture_output=True, **UTF8, timeout=300)
            ok, msg = out.returncode == 0, (out.stderr.strip() or out.stdout.strip()).splitlines()
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, msg = False, [str(e)]
        after = ytdlp_version()
        updated = ok and after != before
        self.yt_fix_state = "done" if updated else "no"  # before taking the list: nothing new gets into it
        fix, self.yt_fix = self.yt_fix, None
        if not ok or not updated:
            self.give_up(fix)
        if not ok:
            self.say(_("Could not update yt-dlp: {err}",
                       err=(msg or [_("unknown error")])[-1]))
            return
        if not updated:
            self.say(_("yt-dlp is already the newest version ({ver}), so the problem is something else: {err}",
                       ver=after, err=fix["err"]))
            return
        self.say(_("yt-dlp updated ({old} → {new}). Trying again…",
                   old=before, new=after))
        for item in fix["items"]:
            self.enqueue(item)
        if fix["search"] and self.mode == "youtube" and self.yquery == fix["search"]:
            self.youtube(fix["search"])

    @staticmethod
    def give_up(fix):
        """The downloads waiting for yt-dlp to be updated won't be retried."""
        for item in fix["items"]:
            if item.get("on_fail"):
                item["on_fail"](fix["err"])

    def enqueue(self, item, quiet=False):
        d = self.dl
        if any(x["id"] == item["id"] for x in d["queue"]) or (d["cur"] or {}).get("id") == item["id"]:
            if not quiet:
                self.say(_("'{name}' is already being downloaded.", name=item["name"]))
            return False
        d["queue"].append(item)
        if not quiet:
            self.say(_("'{name}' joined the download queue — keep choosing or press Esc to go back.",
                       name=item["name"]))
        if not d["running"]:
            d["running"] = True
            threading.Thread(target=self.download_worker, daemon=True).start()
        return True

    def download_worker(self):
        d, pl = self.dl, self.pl
        while d["queue"]:
            item = d["cur"] = d["queue"].pop(0)
            d["pct"] = _("starting")
            tmp = tempfile.mkdtemp(prefix="sarau-dl-")
            try:
                path, info = self.download(item, tmp)
                idx = pl.add_song(path, info)
                d["done"].append((True, pl.name(idx)))
                self.say(_("Downloaded: '{name}' — it's already in {all} (a to add it to a playlist, b to search its lyrics).",
                           name=pl.name(idx), all=ALL))
            except Exception as e:  # network error, unavailable video etc.
                if not (isinstance(e, YtDlpError) and self.yt_failed(str(e), item=item)):
                    self.say(_("Could not download '{name}': {err}",
                               name=item["name"], err=e))
                    if item.get("on_fail"):  # (an imported list keeps track of what failed)
                        item["on_fail"](str(e))
                d["done"].append((False, item["name"]))
            else:
                if item.get("on_done"):  # an imported list puts the song in its playlist
                    item["on_done"](idx)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        d["cur"], d["running"] = None, False

    def download(self, item, tmp):
        from .transfer import get_song  # an imported list's song may come from a file next to the list
        return get_song(item, self.pl.folder, tmp, lambda txt: self.dl.__setitem__("pct", txt))

    def add_items(self):
        return sorted(self.pl.lists, key=str.lower) + [None]

    def prompt(self, label, initial="", complete=None):
        """Reads text on the last line. Returns None if cancelled with Esc. complete(text) is what Tab does."""
        scr = self.scr
        text = initial
        scr.timeout(-1)
        curses.curs_set(1)
        try:
            while True:
                h, w = scr.getmaxyx()
                scr.move(h - 1, 0)
                scr.clrtoeol()
                self.put(h - 1, 1, label + text, curses.A_BOLD)
                scr.refresh()
                ch = scr.get_wch()
                if ch in ("\n", "\r", curses.KEY_ENTER):
                    return text.strip()
                if ch == "\x1b":
                    return None
                if ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                    text = text[:-1]
                elif ch == "\t" and complete:
                    text = complete(text)
                elif isinstance(ch, str) and ch.isprintable():
                    text += ch
        finally:
            curses.curs_set(0)
            scr.timeout(self.tick())

    def ask_name(self, label, initial="", current=None):
        name = self.prompt(label, initial)
        if not name:
            return None
        if name == ALL or (name in self.pl.lists and name != current):
            self.say(_("There is already a playlist called '{name}'.", name=name))
            return None
        return name

    def new_playlist(self):
        name = self.ask_name(_("Name of the new playlist (Esc cancels): "))
        if name:
            self.ename, self.esel, self.ecur = name, set(), 0
            self.mode = "edit"
            self.say(_("Mark the songs with space and press Enter to save."))

    # --- keys ---
    def delete_playlist_ask(self, name):
        """d on playlists: deletes the playlist and, if asked, also its songs (to the trash) and their lyrics.
        Songs that are also in other playlists can all go, be picked one by one (keep mode) or cancel everything."""
        pl = self.pl
        if not is_yes(self.prompt(_("Delete the playlist '{name}'? (y/n): ", name=name))):
            return
        songs = list(pl.lists.get(name, []))
        ans = self.prompt(_n("Also send its {n} song to the trash? (y/n, Esc cancels everything): ",
                             "Also send its {n} songs to the trash? (y/n, Esc cancels everything): ", len(songs)))
        if ans is None:
            return self.say(_("Deletion cancelled."))
        if not is_yes(ans):
            return self.finish_delete_playlist(name, [])
        shared = [i for i in songs if self.other_lists(i, name)]
        if not shared:
            return self.finish_delete_playlist(name, songs)
        all_k, pick_k = _("a").lower()[:1], _("c").lower()[:1]
        while True:
            ans = self.prompt(_n("{n} of them is also in other playlists. Delete everything (a), choose what stays (c) "
                                 "or cancel (Esc)? ",
                                 "{n} of them are also in other playlists. Delete everything (a), choose what stays (c) "
                                 "or cancel (Esc)? ", len(shared)))
            a = (ans or "").strip().lower()[:1]
            if ans is None:
                return self.say(_("Deletion cancelled."))
            if a in ("a", all_k):
                return self.finish_delete_playlist(name, songs)
            if a in ("c", pick_k):
                break
        self.kname, self.kshared, self.krest = name, shared, [i for i in songs if i not in shared]
        self.ksel, self.kcur = set(), 0
        self.mode = "keep"
        self.say(_("Mark with space the songs that stay (they leave only this playlist) and press Enter."))

    def other_lists(self, idx, name):
        """The other playlists (besides name) that have the song idx."""
        return [p for p, lst in self.pl.lists.items() if p != name and idx in lst]

    def finish_delete_playlist(self, name, to_delete, kept=0):
        """Deletes the playlist and sends the songs in to_delete to the trash (asks about the lyrics first)."""
        pl = self.pl
        lyr = False
        with_lyr = sum(1 for i in to_delete if self.has_lyrics(i))
        if with_lyr:
            ans = self.prompt(_n("{n} of them has saved lyrics. Delete the lyrics too? (y/n, Esc cancels everything): ",
                                 "{n} of them have saved lyrics. Delete the lyrics too? (y/n, Esc cancels everything): ",
                                 with_lyr))
            if ans is None:
                return self.say(_("Deletion cancelled."))
            lyr = is_yes(ans)
        errors = []
        for i in to_delete:
            msg = pl.delete_song(i, delete_lyrics=lyr)
            if i not in pl.deleted:
                errors.append(msg)
        if name in pl.lists:  # without its songs it may already be gone (an empty playlist is deleted automatically)
            pl.delete_playlist(name)
        self.mcur["playlists"] = 0
        if not to_delete:
            return self.say(_("Playlist '{name}' deleted (the songs stay in the folder).", name=name))
        done = len(to_delete) - len(errors)
        msg = _n("Playlist '{name}' deleted, and its {n} song went to the trash",
                 "Playlist '{name}' deleted, and its {n} songs went to the trash", done, name=name)
        msg += (_(" (with the lyrics)") if lyr else "") + "."
        if kept:
            msg += _n(" {n} stayed in the other playlists.", " {n} stayed in the other playlists.", kept)
        if errors:
            msg += _n(" {n} could not be deleted: {err}", " {n} could not be deleted: {err}", len(errors), err=errors[0])
        self.say(msg)

    def delete_marked(self):
        """Deletes (sends to the trash) all marked songs, with a single confirmation."""
        pl = self.pl
        todo = [s for s in pl.order if s in self.marked]
        n = len(todo)
        hidden = len(set(todo) - {pl.order[q] for q in self.visible()})
        note = _n(" ({n} of them is hidden by the current filter)", " ({n} of them are hidden by the current filter)", hidden) \
            if hidden else ""
        ans = self.prompt(_n("Delete {n} marked song from the computer{note}? The file goes to the trash. (y/n): ",
                             "Delete {n} marked songs from the computer{note}? The files go to the trash. (y/n): ", n, note=note))
        if not is_yes(ans):
            self.say(_("Deletion cancelled."))
            return
        lyr = False
        with_lyr = sum(1 for i in todo if self.has_lyrics(i))
        if with_lyr:
            ans = self.prompt(_n("{n} of them has saved lyrics. Delete the lyrics too? (y/n, Esc cancels everything): ",
                                 "{n} of them have saved lyrics. Delete the lyrics too? (y/n, Esc cancels everything): ", with_lyr))
            if ans is None:
                self.say(_("Deletion cancelled."))
                return
            lyr = is_yes(ans)
        lists_before = set(pl.lists)
        errors = []
        for i in todo:
            msg = pl.delete_song(i, delete_lyrics=lyr)
            if i not in pl.deleted:
                errors.append(msg)
        self.marked.clear()
        done = n - len(errors)
        msg = _n("{n} song went to the trash (it can be restored from the file manager).",
                 "{n} songs went to the trash (they can be restored from the file manager).", done)
        if lyr and done:
            msg += _(" The lyrics too.")
        emptied = sorted(lists_before - set(pl.lists))
        if emptied:
            msg += _n(" Empty playlist deleted: {names}.", " Empty playlists deleted: {names}.", len(emptied),
                      names=", ".join(emptied))
        if errors:
            msg += _n(" {n} could not be deleted: {err}", " {n} could not be deleted: {err}", len(errors), err=errors[0])
        self.say(msg)

    def key_queue(self, k):
        pl = self.pl
        n = len(pl.order)
        if not n and k not in (ord("y"), ord("f"), ord("N"), ord("s"), ord("r"), ord("v"), ord("/"), ord("+"), ord("="),
                               ord("-"), 27):
            self.say(_("No songs here yet — download some on the Download tab (y)."))
            return
        if k == ord(" "):
            pl.toggle_pause()
        elif k == ord("n"):
            pl.advance()
        elif k == ord("p"):
            pl.previous()
        elif k == curses.KEY_RIGHT:
            pl.mpv.cmd("seek", 5)
        elif k == curses.KEY_LEFT:
            pl.mpv.cmd("seek", -5)
        elif k in (ord("."), ord(">")):
            pl.mpv.cmd("seek", 30)
        elif k in (ord(","), ord("<")):
            pl.mpv.cmd("seek", -30)
        elif ord("0") <= k <= ord("9"):
            pl.mpv.cmd("seek", (k - ord("0")) * 10, "absolute-percent")
        elif k in (ord("+"), ord("=")):
            pl.mpv.cmd("add", "volume", 5)
        elif k == ord("-"):
            pl.mpv.cmd("add", "volume", -5)
        elif k in (curses.KEY_UP, ord("k")):
            self.nav(-1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.nav(1)
        elif k == curses.KEY_PPAGE:
            self.nav(-10)
        elif k == curses.KEY_NPAGE:
            self.nav(10)
        elif k == curses.KEY_HOME:
            self.nav(0, "first")
        elif k == curses.KEY_END:
            self.nav(0, "last")
        elif k == ord("c"):
            self.filter = ""
            pl.cursor = pl.pos
        elif k == ord("/"):
            self.filter_typing = True
            self.anim_on = False  # the filter is for the queue: show it
        elif k == 27:
            if self.filter:
                self.filter = ""
                self.say(_("Filter cleared."))
            elif self.marked:
                self.marked.clear()
                self.say(_("Marks cleared."))
            elif self.show_lyrics:
                self.show_lyrics = False
            elif self.anim_on:
                self.anim_on = False
        elif k in (10, 13, curses.KEY_ENTER):
            pl.play_pos(pl.cursor)
        elif k in (ord("K"), ord("["), ord("J"), ord("]")):
            if self.filter:
                self.say(_("To move songs, clear the filter first (Esc)."))
            else:
                pl.move(-1 if k in (ord("K"), ord("[")) else 1)
        elif k == ord("s"):
            pl.toggle_shuffle()
        elif k == ord("o") and pl.order:  # A-Z, then most played first, then A-Z again...
            self.qsort = "plays" if self.qsort == "name" else "name"
            pl.sort_queue(self.qsort)
            self.say(_("Queue sorted: {how}.", how=_("A-Z") if self.qsort == "name" else _("most played first")))
        elif k == ord("O") and pl.order:
            pl.sort_queue("reverse")
            self.say(_("Queue order reversed."))
        elif k == ord("r"):
            pl.repeat = (pl.repeat + 1) % len(REPEAT_MODES)
        elif k == ord("a"):
            # the marked ones (in queue order) or, if none, the selected one
            self.asongs = [s for s in pl.order if s in self.marked] or [pl.order[pl.cursor]]
            self.acur = 0
            self.mode = "add"
        elif k == ord("m"):
            s = pl.order[pl.cursor]
            self.marked ^= {s}
            self.nav(1)
        elif k == ord("M"):
            vis = {pl.order[q] for q in self.visible()}
            if not vis:
                self.say(_("No visible song to mark."))
            elif vis <= self.marked:
                self.marked -= vis
                self.say(_("Marks removed from the visible songs."))
            else:
                self.marked |= vis
                self.say(_n("{n} song marked — a adds it to a playlist, Del deletes it (Esc clears).",
                            "{n} songs marked — a adds them to a playlist, Del deletes them (Esc clears).", len(vis)))
        elif k == ord("x"):
            self.say(pl.remove_from_active(pl.cursor))
        elif k in (curses.KEY_DC, ord("X")) and self.marked:
            self.delete_marked()
        elif k in (curses.KEY_DC, ord("X")):
            idx = pl.order[pl.cursor]
            ans = self.prompt(_("Delete '{song}' from the computer? The file goes to the trash. (y/n): ",
                                song=pl.name(idx)))
            if is_yes(ans):
                lyr = False
                if self.has_lyrics(idx):
                    ans = self.prompt(_("Delete the lyrics of '{song}' too? (y/n, Esc cancels everything): ",
                                        song=pl.name(idx)))
                    if ans is None:
                        self.say(_("Deletion cancelled."))
                        return
                    lyr = is_yes(ans)
                self.say(pl.delete_song(idx, delete_lyrics=lyr))
        elif k == ord("L"):
            self.edit_lyrics(pl.order[pl.cursor])
        elif k == ord("b"):
            self.start_search(pl.order[pl.cursor])
        elif k == ord("B"):
            self.start_batch()
        elif k == ord("l"):
            if self.show_lyrics:
                self.show_lyrics = False
            elif pl.stopped:
                self.say(_("No song playing."))
            elif self.has_lyrics(pl.current()):
                self.show_lyrics = True
            else:
                self.say(_("The playing song has no saved lyrics — select it and press L to add them."))
        elif k == ord("v"):
            if not self.spec:
                self.say(_("The bars need ffmpeg and numpy (python-numpy)."))
            else:
                self.show_viz = not self.show_viz
                self.say(_("Bars on.") if self.show_viz else _("Bars off."))
        elif k in (ord("V"), ord("e"), ord("E")):
            if not (self.spec and Visualizer):
                self.say(_("The animations need ffmpeg and numpy (python-numpy)."))
                return
            if self.anim is None:
                self.anim = Visualizer(curses.COLORS >= 256)
            if k == ord("V"):
                self.anim_on = not self.anim_on
            elif self.anim_on:
                self.anim.next(1 if k == ord("e") else -1)
            else:
                self.anim_on = True
            if self.anim_on:
                self.say(_("Animation: {effect} (e changes it, V goes back to the queue).", effect=self.anim.name))
        elif k == ord("t"):
            self.start_sync()
        elif k in (ord("("), ord(")")):
            self.adjust_lyrics(0.25 if k == ord("(") else -0.25)
        elif k == ord("u"):
            self.lyr_scroll = max(0, self.lyr_scroll - 3)
        elif k == ord("d"):
            self.lyr_scroll += 3
        elif k == ord("y"):
            self.youtube()
        elif k == ord("i"):
            self.edit_info(pl.order[pl.cursor])
        elif k == ord("I"):
            self.identify_again()
        elif k == ord("f"):
            self.open_menu_for_current()
        elif k == ord("N"):
            self.new_playlist()

    def key_add(self, k):
        pl = self.pl
        items = self.add_items()
        if k == 27:
            self.mode = "queue"
        elif k in (curses.KEY_UP, ord("k")):
            self.acur = max(0, self.acur - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.acur = min(len(items) - 1, self.acur + 1)
        elif k in (10, 13, curses.KEY_ENTER):
            name = items[self.acur]
            if name is None:
                name = self.ask_name(_("Name of the new playlist (Esc cancels): "))
                if not name:
                    return
            added = sum(1 for i in self.asongs if pl.add_to_playlist(name, i))
            skipped = len(self.asongs) - added
            if len(self.asongs) == 1:
                song = pl.name(self.asongs[0])
                self.say(_("'{song}' added to the playlist '{name}'.", song=song, name=name)
                         if added else
                         _("'{song}' is already in the playlist '{name}'.", song=song, name=name))
            else:
                self.say(_n("{n} song added to the playlist '{name}'", "{n} songs added to the playlist '{name}'", added, name=name)
                         + (_n(" ({n} was already in it).", " ({n} were already in it).", skipped) if skipped else "."))
            if added or skipped:
                self.marked.clear()
            self.mode = "queue"

    def key_keep(self, k):
        items = self.kshared
        n = len(items)
        if k == 27:
            self.mode = "playlists"
            self.say(_("Deletion cancelled."))
        elif k in (curses.KEY_UP, ord("k")):
            self.kcur = max(0, self.kcur - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.kcur = min(n - 1, self.kcur + 1)
        elif k == curses.KEY_PPAGE:
            self.kcur = max(0, self.kcur - 10)
        elif k == curses.KEY_NPAGE:
            self.kcur = min(n - 1, self.kcur + 10)
        elif k == curses.KEY_HOME:
            self.kcur = 0
        elif k == curses.KEY_END:
            self.kcur = n - 1
        elif k in (ord(" "), ord("m")):
            self.ksel ^= {items[self.kcur]}
            self.kcur = min(n - 1, self.kcur + 1)
        elif k == ord("A"):  # all stay / none stays
            self.ksel = set() if len(self.ksel) == n else set(items)
        elif k in (10, 13, curses.KEY_ENTER):
            self.mode = "playlists"
            gone = [i for i in self.pl.lists.get(self.kname, []) if i not in self.ksel]
            self.finish_delete_playlist(self.kname, gone, kept=len(self.ksel))

    def key_edit(self, k):
        pl = self.pl
        items = pl.library(self.esort, self.erev)
        n = len(items)
        if k == 27:
            self.mode = "playlists"
            self.say(_("Editing cancelled."))
        elif k in (curses.KEY_UP, ord("k")):
            self.ecur = max(0, self.ecur - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.ecur = min(n - 1, self.ecur + 1)
        elif k == curses.KEY_PPAGE:
            self.ecur = max(0, self.ecur - 10)
        elif k == curses.KEY_NPAGE:
            self.ecur = min(n - 1, self.ecur + 10)
        elif k == curses.KEY_HOME:
            self.ecur = 0
        elif k == curses.KEY_END:
            self.ecur = n - 1
        elif k in (ord(" "), ord("m")):
            self.esel ^= {items[self.ecur]}
            self.ecur = min(n - 1, self.ecur + 1)
        elif k in (ord("o"), ord("O")) and items:  # changes (o) or reverses (O) the order, staying on the same song
            cur = items[self.ecur]
            if k == ord("O"):
                self.erev = not self.erev
            else:
                self.esort = ESORT[(ESORT.index(self.esort) + 1) % len(ESORT)]
            self.ecur = pl.library(self.esort, self.erev).index(cur)
            self.say(_("Songs sorted {how}.", how=self.esort_label()))
        elif k in (10, 13, curses.KEY_ENTER):
            if not self.esel:
                self.say(_("Mark at least one song (space)."))
                return
            pl.save_playlist(self.ename, set(self.esel))
            self.mode = "playlists"
            self.mcur["playlists"] = self.menu_items("playlists").index(("playlist", self.ename))
            self.say(_n("Playlist '{name}' saved with {n} song — Enter plays it.", "Playlist '{name}' saved with {n} songs — Enter plays it.",
                        len(self.esel), name=self.ename))
