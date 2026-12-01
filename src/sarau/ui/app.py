"""The App: sarau's screen. It owns the services the views share (Screen, cover Images, the lyrics index,
the Downloads, the spectrum) and the views themselves, runs the main loop, and handles what works the same
on every view: tabs, help, messages, questions on the bottom line, the mouse and the playback keys.

Everything specific to one screen lives in its view (queue.py, menus.py, stats.py, download.py, lyrics.py)."""

import subprocess
import textwrap
import threading
import time

import curses

from .. import commands
from ..audio import Spectrum
from ..downloads import Downloads
from ..i18n import _, _n, is_yes
from ..library import install_hint
from ..lyrics import LyricsIndex
from ..catalog import ALL
from ..meta import song_meta
from .card import Card
from .download import AlbumView, YoutubeView
from .images import Images
from .lyrics import SearchView, SyncView
from .menus import AddView, AlbumsView, ArtistsView, EditView, KeepView, PlaylistsView
from .queue import QueueView
from .screen import plain_len, Screen
from .songs import TotalTime
from .stats import StatsView
from .texts import HELP_GENERAL, TABS

ENTER = (10, 13, curses.KEY_ENTER)
# views where space, n/p, s, r and +/- control playback as in the queue
PLAYBACK_VIEWS = ("playlists", "artists", "albums", "youtube", "album", "stats")


class UI:
    def __init__(self, scr, pl):
        self.scr, self.pl, self.lib = scr, pl, pl.lib
        self.screen = Screen(scr)
        self.images = Images(self.screen)
        self.lyrics = LyricsIndex(pl.folder)       # which songs have lyrics (the ♫/♪ marks)
        self.downloads = Downloads(pl, self.say)
        self.spec = Spectrum() if Spectrum.available() else None  # the bars and the animations read it
        self.total_time = TotalTime(pl.lib)
        self.card = Card(self)
        self.views = {}
        for View in (QueueView, PlaylistsView, ArtistsView, AlbumsView, StatsView, YoutubeView, AlbumView,
                     SearchView, SyncView, AddView, EditView, KeepView):
            self.views[View.mode] = View(self)
        self.mode = "youtube" if not pl.lib.manual else "playlists" if pl.stopped else "queue"
        self.filter_typing = False  # typing the filter (/) of the view's list
        self.help_open = False
        self.msg, self.msg_t = "", 0
        self.task = None        # command running in the background (: commands): {"label", "progress"}
        self.report = None      # (title, lines) of a finished command, shown until a key is pressed
        self.question = None    # (question, what to do on yes) asked by a background command, see ask()

    @property
    def view(self):
        return self.views[self.mode]

    def go(self, mode):
        self.mode = mode

    # ================= messages and questions =================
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

    def enqueue(self, item, quiet=False):
        """A download (used by the : commands)."""
        return self.downloads.enqueue(item, quiet)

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
                self.screen.put(h - 1, 1, label + text, curses.A_BOLD)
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
        if name == ALL or (name in self.lib.lists and name != current):
            self.say(_("There is already a playlist called '{name}'.", name=name))
            return None
        return name

    def run_outside(self, cmd):
        """Runs a program that takes over the terminal (the text editor) and comes back."""
        self.images.clear()
        curses.def_prog_mode()
        curses.endwin()
        try:
            subprocess.call(cmd)
        finally:
            curses.reset_prog_mode()
            self.scr.clear()
            curses.curs_set(0)

    # ================= shared between views =================
    def new_playlist(self):
        name = self.ask_name(_("Name of the new playlist (Esc cancels): "))
        if name:
            self.views["edit"].start(name, set())
            self.say(_("Mark the songs with space and press Enter to save."))

    def current_item(self):
        """What's playing, as an item of the Playlists/Artists/Albums tabs."""
        pl = self.pl
        if pl.view:
            return pl.view
        return ("playlist", pl.active) if pl.active else ("all", None)

    def open_menu_for_current(self):
        """f: opens the tab of the playlist/artist/album that's playing, with it already selected."""
        cur = self.current_item()
        self.views[{"artist": "artists", "album": "albums"}.get(cur[0], "playlists")].show(cur)

    def start_filter(self):
        self.filter_typing = True

    def playback_key(self, k, queue=False):
        """Pause, next/previous, shuffle, repeat and volume (and, in the queue, seeking). Returns True if k was one."""
        pl = self.pl
        if k == ord(" "):
            pl.toggle_pause()
        elif k == ord("n"):
            pl.advance()
        elif k == ord("p"):
            pl.previous()
        elif k == ord("s"):
            pl.toggle_shuffle()
        elif k == ord("r"):
            pl.cycle_repeat()
        elif k in (ord("+"), ord("=")):
            pl.change_volume(5)
        elif k == ord("-"):
            pl.change_volume(-5)
        elif not queue:
            return False
        elif k == curses.KEY_RIGHT:
            pl.seek(5)
        elif k == curses.KEY_LEFT:
            pl.seek(-5)
        elif k in (ord("."), ord(">")):
            pl.seek(30)
        elif k in (ord(","), ord("<")):
            pl.seek(-30)
        elif ord("0") <= k <= ord("9"):
            pl.seek_percent((k - ord("0")) * 10)
        else:
            return False
        return True

    # ================= screen =================
    def draw(self):
        s, pl = self.screen, self.pl
        h, w = s.begin()
        self.images.begin()
        self.card.viz_on_screen = False
        while pl.notices:
            self.say(pl.notices.pop(0))
        queue = self.views["queue"]
        if self.mode == "queue" and queue.full_screen():
            self.draw_full_screen(h, w, queue)
        elif h < 14 or w < 60:
            for n, line in enumerate((_("Window too small."), _("Make it at least"), _("60×14."))):
                s.put(n, 0, line)
        else:
            view = self.view
            with pl.lock:
                self.draw_tabs(w)
                card_h = self.card.draw(1, w, h)
                top, bottom = 1 + card_h, h - 2
                rw = view.side_width(w)
                view.draw(top, 0, bottom - top, w - rw)
                if rw:
                    view.draw_side(top, w - rw, bottom - top, rw)
            self.draw_footer(h, w)
            self.draw_overlays(h, w)
        self.images.no_scroll(h)
        s.scr.refresh()
        self.images.sync()

    def draw_overlays(self, h, w):
        if self.help_open:
            self.draw_help(h, w)
            self.images.hide()  # the image would be on top of the help
        elif self.report:
            self.draw_report(h, w)
            self.images.hide()

    def draw_full_screen(self, h, w, queue):
        """The animation over the whole screen (F): no tabs, card or footer; the messages still show up at the
        bottom for a few seconds, and ? still opens the help."""
        s = self.screen
        with self.pl.lock:
            queue.draw_anim_inner(0, 0, h, w)
        if self.msg and time.time() - self.msg_t < 4:
            s.put(h - 1, 0, " " * (w - 1))
            s.put(h - 1, 1, self.msg, s.col(s.P["yel"], bold=True), maxw=w - 2)
        self.draw_overlays(h, w)
        self.images.hide()

    def draw_tabs(self, w):
        s = self.screen
        P = s.P
        s.put(0, 0, " " * w, s.col(-1, P["tabbg"]))
        s.put(0, 1, " ♫ sarau ", s.col(P["tabfg"], P["acc"], bold=True))
        x = 12
        active = self.view.tab
        for key, label in TABS:
            t = f" {label} "
            attr = s.col(P["acc"], P["selbg"], bold=True) if key == active else s.col(P["dim"], P["tabbg"])
            s.put(0, x, t, attr)
            s.hit("tab", 0, 0, x, x + len(t) - 1, key)
            x += len(t) + 1
        for hint in (_("{Tab} switch tab   {?} help "), _("{?} help ")):  # the longest hint that fits
            hw = plain_len(hint)
            if x + 2 + hw <= w:
                s.put_help(0, w - hw - 1, hint, bg=P["tabbg"])
                break

    def busy(self):
        out = list(self.views["queue"].busy())
        ident = self.pl.ident
        if ident:
            out.append("⟳ " + _("artist/album {done}/{total}", done=ident["done"], total=ident["total"]))
        task = self.task
        if task:
            out.append("⟳ " + task["label"] + (" — " + task["progress"] if task["progress"] else "…"))
        d = self.downloads
        cur = d.cur
        if cur:
            more = len(d.queue)
            out.append(f"⇩ {cur['name']} {d.pct}" + (f" (+{more})" if more else ""))
        return out

    def draw_footer(self, h, w):
        s = self.screen
        P = s.P
        x = 1
        busy = self.busy()
        if busy:
            t = "   ".join(busy)
            s.put(h - 2, x, t, s.col(P["acc"]))
            x += len(t) + 3
        if self.msg and time.time() - self.msg_t < 8:
            s.put(h - 2, x, self.msg, s.col(P["yel"], bold=True), maxw=w - x - 1)
        if self.filter_typing:
            s.put(h - 1, 0, " " * (w - 1))
            label = _("{/} filter: ")
            fx = 1 + plain_len(label)
            s.put_help(h - 1, 1, label)
            text = self.view.filter
            s.put(h - 1, fx, text + "▏", s.col(P["white"], bold=True))
            s.put_help(h - 1, fx + len(text) + 1, _("   {Enter} confirm   {Esc} clear   {↑}/{↓} choose"))
            return
        s.put_help(h - 1, 1, self.view.footer_text())

    def draw_help(self, h, w):
        s = self.screen
        lines = list(self.view.help) + [""] + HELP_GENERAL
        bw = min(w - 4, max(plain_len(line) for line in lines) + 6)
        bh = min(h - 2, len(lines) + 4)
        y, x = (h - bh) // 2, (w - bw) // 2
        s.fill(y, x, bh, bw, s.P["tabbg"])
        s.box(y, x, bh, bw, _("Help — {tab}", tab=dict(TABS).get(self.view.tab, "")), right=_("any key closes"))
        for n, line in enumerate(lines[:bh - 4]):
            s.put_help(y + 2 + n, x + 3, line, maxw=bw - 6, bg=s.P["tabbg"])

    def draw_report(self, h, w):
        """Result of a : command (what was imported, restored…)."""
        s = self.screen
        title, text = self.report
        bw = min(w - 4, max(60, max(len(line) for line in text) + 6))
        lines = []
        for line in text:
            ind = len(line) - len(line.lstrip(" "))
            lines += textwrap.wrap(line, bw - 6, subsequent_indent=" " * (ind + 2)) or [""]
        bh = min(h - 2, len(lines) + 4)
        y, x = (h - bh) // 2, (w - bw) // 2
        s.fill(y, x, bh, bw, s.P["tabbg"])
        s.box(y, x, bh, bw, title, right=_("any key closes"))
        for n, line in enumerate(lines[:bh - 4]):
            s.put(y + 2 + n, x + 3, line, s.col(s.P["text"], s.P["tabbg"]), maxw=bw - 6)

    def tick(self):
        """Redraw interval: fast while something moves (bars, animation), a bit less with lyrics on screen
        (they follow the music), slow otherwise."""
        if self.card.viz_on_screen or self.view.animated():
            return 40
        return self.view.tick()

    # ================= input =================
    def on_mouse(self, mx, my, bs):
        pl = self.pl
        if self.help_open or self.report:
            self.help_open, self.report = False, None
            return
        up = bs & curses.BUTTON4_PRESSED
        down = bs & getattr(curses, "BUTTON5_PRESSED", 0)
        click = bs & (curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED)
        double = bs & curses.BUTTON1_DOUBLE_CLICKED
        for hit in reversed(self.screen.hits):
            kind, y0, y1, x0, x1 = hit[:5]
            if not (y0 <= my <= y1 and x0 <= mx <= x1):
                continue
            if kind == "list":
                key, sc, n = hit[5:]
                view = self.views[key]
                i = sc + (my - y0)
                if up or down:
                    view.select(max(0, min(n - 1, view.cursor_index() + (-3 if up else 3))))
                elif i < n and (click or double):
                    view.select(i)
                    if double and key == self.mode:  # double click = Enter (in the editor, mark)
                        view.activate()
            elif kind == "stats_period":
                if not (click or double):
                    continue
                self.views["stats"].pick(hit[5], hit[6])
            elif kind == "stats":
                if not (up or down):
                    continue
                self.views["stats"].wheel(-3 if up else 3)
            elif not (click or double):
                continue
            elif kind == "tab" and self.mode not in ("sync", "edit", "keep"):
                self.go(hit[5])
                self.filter_typing = False
            elif kind == "seek" and pl.duration:
                pl.seek_percent(100 * (mx - x0) / max(1, x1 - x0))
            elif kind == "pause":
                pl.toggle_pause()
            elif kind == "shuffle":
                pl.toggle_shuffle()
            elif kind == "repeat":
                pl.cycle_repeat()
            return

    def filter_key(self, ch, k):
        """Typing the filter (/) of the view's list (queue, playlists/artists/albums, song editor)."""
        view = self.view
        if not view.filterable:
            self.filter_typing = False
            return
        text = view.filter
        if k == 27:
            text, self.filter_typing = "", False
        elif k in ENTER:
            self.filter_typing = False
        elif k in (curses.KEY_BACKSPACE, 127, 8):
            if not text:
                self.filter_typing = False
            text = text[:-1]
        elif k in (curses.KEY_UP, curses.KEY_DOWN):
            view.nav(-1 if k == curses.KEY_UP else 1)
            return
        elif isinstance(ch, str) and ch.isprintable():
            text += ch
        view.filter = text
        vis = view.fix_cursor()
        if k in ENTER and text and not vis:
            self.say(_("Nothing matches the filter."))

    def ask_yt_fix(self):
        """yt-dlp failed: asks (on the bottom line) whether to update it and try again."""
        d = self.downloads
        fix = d.fix
        cmd = d.update_cmd()
        if cmd is None:
            d.decline()
            self.say(_("yt-dlp failed ({err}). It seems to come from the system: update it with the package manager "
                       "({hint}) or install the newest version with install.sh.",
                       err=fix["err"], hint=install_hint("yt-dlp")))
            return
        n = len(fix["items"])
        again = _(" and ").join(([_n("downloading {n} song", "downloading {n} songs", n)] if n else [])
                                + ([_("searching")] if fix["search"] else []))
        self.say(_("yt-dlp error: {err}", err=fix["err"]))
        self.draw()
        ans = self.prompt(_("yt-dlp failed and may be outdated. Update it and try {what} again? (y/n): ", what=again))
        if not is_yes(ans):
            d.decline()
            self.say(_("Ok, yt-dlp was not updated (I won't ask again until sarau is reopened)."))
            return
        self.say(_("Updating yt-dlp…"))
        d.update(cmd)

    def load_durations(self):
        """Reads each song's duration (ffprobe) in the background, for the 'Time' column."""
        for path in list(self.lib.songs):
            song_meta(path)

    def global_key(self, ch, k):
        """Keys that work the same on every view. Returns "quit", True (handled) or False."""
        view = self.view
        if k == ord("?"):
            self.help_open = True
        elif k == ord(":") and view.in_tabs:
            self.command()
        elif k in (9, curses.KEY_BTAB) and view.in_tabs:
            order = [t for t, _label in TABS]
            self.go(order[(order.index(self.mode) + (1 if k == 9 else -1)) % len(order)])
        elif k == ord("y") and view.in_tabs and self.mode != "queue":
            self.views["youtube"].search()  # searching YouTube works on any tab
        elif self.mode in PLAYBACK_VIEWS and (k in (ord(" "), ord("s"), ord("r"), ord("+"), ord("="), ord("-")) or
                                              (k in (ord("n"), ord("p")) and self.mode != "stats")):
            self.playback_key(k)  # (p is the period on Stats)
        elif k in (ord("q"), ord("Q")) and self.mode not in ("edit", "keep", "sync"):
            if self.task:
                ans = self.prompt(_("“{task}” is still running and will stop halfway. Quit anyway? (y/n): ",
                                    task=self.task["label"]))
                return "quit" if is_yes(ans) else True
            if self.downloads.running:
                ans = self.prompt(_("Downloads are in progress and will be lost. Quit anyway? (y/n): "))
                return "quit" if is_yes(ans) else True
            return "quit"
        else:
            return False
        return True

    def run(self):
        self.screen.setup()
        self.images.setup()
        if not self.lib.manual:
            self.say(_("Your music folder is empty. Press / to search YouTube or A to download a whole album."))
        threading.Thread(target=self.load_durations, daemon=True).start()
        while True:
            self.scr.timeout(self.tick())
            self.draw()
            if self.downloads.needs_answer() and not self.help_open:
                self.ask_yt_fix()
                continue
            if self.question and not self.task and not self.help_open:
                self.ask_question()
                continue
            try:
                ch = self.scr.get_wch()
            except curses.error:
                continue  # no key in time: just redraw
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
                self.images.resized()
                continue
            if self.filter_typing:
                self.filter_key(ch, k)
                continue
            done = self.global_key(ch, k)
            if done == "quit":
                break
            if not done:
                self.view.key(k)

