"""The Queue tab: the songs that are playing, the lyrics next to them (l) or an animation in their place (V)."""

import os
import time

import curses

from ..i18n import _, _n, is_yes
from .lyrics import LyricsPanel
from .screen import rgb256
from .songs import song_cols, song_segments
from .texts import ANIM_FOOTER, EQ_FRAMES, FOOTER, HELP, LYRICS_FOOTER
from .view import ENTER, ListView

try:  # animations in place of the queue (need numpy, like the bars)
    from ..visualizer import Visualizer
except ImportError:
    Visualizer = None


class QueueView(ListView):
    mode, tab, in_tabs = "queue", "queue", True
    help = HELP["queue"]

    def __init__(self, app):
        super().__init__(app)
        self.marked = set()     # songs marked (m / M)
        self.qsort = None       # last order chosen with o ("name" or "plays")
        self.anim, self.anim_on, self.anim_full, self.anim_on_screen = None, False, False, False
        self.panel = app.lyrics_panel = LyricsPanel(app)

    # --- the list: the queue's positions; the cursor lives in the Player ---
    def items(self):
        return self.pl.order

    def matches(self, s, f):
        return self.lib.matches(s, f)

    def get_cur(self):
        return self.pl.cursor

    def set_cur(self, i):
        self.pl.cursor = i

    # --- drawing ---
    def footer_text(self):
        if self.panel.shown:
            return LYRICS_FOOTER
        if self.anim_on:
            return ANIM_FOOTER
        return FOOTER["queue"]

    def busy(self):
        return self.panel.busy()

    def animated(self):
        return self.anim_on_screen

    def tick(self):
        return 80 if self.panel.shown else 250  # the lyrics follow the music

    def side_width(self, w):
        return max(34, min(w // 2, w - 44)) if self.panel.shown else 0

    def draw_side(self, y, x, h, w):
        self.panel.draw(y, x, h, w)

    def draw(self, y, x, h, w):
        pl, s = self.pl, self.s
        P = s.P
        self.anim_on_screen = False
        if self.anim_on and self.app.mode == self.mode:
            self.draw_anim(y, x, h, w)
            return
        vis = self.fix_cursor()
        right = self.filter_label(len(vis), len(pl.order)) if self.filter else \
            _n("{n} song", "{n} songs", len(pl.order))
        if self.marked:
            self.marked &= set(pl.order)  # marks on songs that left the queue no longer count
        if self.marked:
            right = "✔ " + _n("{n} marked", "{n} marked", len(self.marked)) + " · " + right
        what = pl.label()
        if pl.added:  # songs added to the queue with a, beyond what's playing
            what += " " + _n("+ {n} added", "+ {n} added", len(pl.added))
        s.box(y, x, h, w, _("Queue · {what}", what=what), right=right)
        iw = w - 4
        nw, aw, bw = song_cols(iw)
        head = "     #  " + _("Song").ljust(nw + 2) + _("Artist").ljust(aw + 2) + \
            (_("Album").ljust(bw + 2) if bw else "") + " " + _("Time")
        s.put(y + 1, x + 2, head, s.col(P["faint"], bold=True), maxw=iw)
        eq = EQ_FRAMES[int(time.time() * 4) % len(EQ_FRAMES)] if not pl.paused else " ⏸ "
        added = set(pl.added) if pl.added else ()

        def row(r):
            q = vis[r]
            song = pl.order[q]
            playing = q == pl.pos
            lead = eq if playing else " + " if song in added else "   "
            return song_segments(self.app, song, iw, lead, str(q + 1), playing, song in self.marked)
        if not vis:
            s.center(y + 3, x + 1, w - 2, _("no song matches the filter"), s.col(P["dim"]))
        cur = vis.index(pl.cursor) if pl.cursor in vis else 0
        s.draw_rows(y + 2, x + 2, h - 3, iw, len(vis), row, cur, self.mode)

    # --- the animation (V, e/E, F) ---
    def full_screen(self):
        return self.anim_full and self.anim_on

    def draw_anim(self, y, x, h, w):
        """The animation that follows the music, in place of the queue (V key; e changes the effect)."""
        anim = self.anim
        self.s.box(y, x, h, w, _("Animation · {effect}", effect=anim.name), right=f"{anim.cur + 1}/{len(anim.effects)}")
        iy, ix, ih, iw = y + 1, x + 2, h - 2, w - 4
        if ih < 3 or iw < 10:
            return
        self.draw_anim_inner(iy, ix, ih, iw)

    def draw_anim_inner(self, iy, ix, ih, iw):
        """The animation itself (or a notice while there's nothing to show) in the given area."""
        pl, s, anim = self.pl, self.s, self.anim
        self.anim_on_screen = False
        if pl.stopped:
            s.center(iy + ih // 2, ix, iw, _("No song playing."), s.col(self.P["dim"]))
            return
        cur = pl.current()
        self.app.spec.load(self.lib.path(cur))
        playing = not (pl.paused or pl.finished)
        images = self.app.images
        cover = images.cover_for(self.lib.meta.get(cur) or {}) if images.ok else None
        if not anim.draw(s, iy, ix, ih, iw, self.app.spec, pl.position(), playing, cover, rgb256):
            s.center(iy + ih // 2, ix, iw, _("reading the song…"), s.col(self.P["dim"]))
        self.anim_on_screen = True  # (while reading: redraws soon, to start as soon as it's read)

    def anim_key(self, k):
        if not (self.app.spec and Visualizer):
            self.say(_("The animations need ffmpeg and numpy (python-numpy)."))
            return
        if self.anim is None:
            self.anim = Visualizer(curses.COLORS >= 256)
        if k == ord("F"):
            self.anim_full = not (self.anim_full and self.anim_on)
            self.anim_on = True
        elif k == ord("V"):
            self.anim_on = not self.anim_on
            self.anim_full = False
        elif self.anim_on:
            self.anim.next(1 if k == ord("e") else -1)
        else:
            self.anim_on = True
        if self.anim_full:
            self.say(_("Full screen: {effect} (e changes it, F or Esc leaves).", effect=self.anim.name))
        elif self.anim_on:
            self.say(_("Animation: {effect} (e changes it, V goes back to the queue).", effect=self.anim.name))

    # --- keys ---
    def start_filter(self):
        self.anim_on = self.anim_full = False  # the filter is for the queue: show it

    def selected(self):
        return self.pl.order[self.pl.cursor]

    def key(self, k):
        pl, app, panel = self.pl, self.app, self.panel
        n = len(pl.order)
        if not n and k not in (ord("y"), ord("f"), ord("N"), ord("s"), ord("r"), ord("v"), ord("/"), ord("+"), ord("="),
                               ord("-"), 27):
            self.say(_("No songs here yet — download some on the Download tab (y)."))
            return
        if app.playback_key(k, queue=True) or self.nav_key(k):
            return
        if k == ord("c"):
            self.filter = ""
            pl.cursor = pl.pos
        elif k == ord("/"):
            self.start_filter()
            app.start_filter()
        elif k == 27:
            if self.anim_full and self.anim_on:
                self.anim_full = False
            elif self.filter:
                self.filter = ""
                self.say(_("Filter cleared."))
            elif self.marked:
                self.marked.clear()
                self.say(_("Marks cleared."))
            elif panel.shown:
                panel.shown = False
            elif self.anim_on:
                self.anim_on = False
        elif k in ENTER:
            pl.play_pos(pl.cursor)
        elif k in (ord("K"), ord("["), ord("J"), ord("]")):
            if self.filter:
                self.say(_("To move songs, clear the filter first (Esc)."))
            else:
                pl.move(-1 if k in (ord("K"), ord("[")) else 1)
        elif k == ord("o") and pl.order:  # A-Z, then most played first, then A-Z again...
            self.qsort = "plays" if self.qsort == "name" else "name"
            pl.sort_queue(self.qsort)
            self.say(_("Queue sorted: {how}.", how=_("A-Z") if self.qsort == "name" else _("most played first")))
        elif k == ord("O") and pl.order:
            pl.sort_queue("reverse")
            self.say(_("Queue order reversed."))
        elif k == ord("a"):
            # the marked ones (in queue order) or, if none, the selected one
            app.views["add"].start([s for s in pl.order if s in self.marked] or [self.selected()])
        elif k == ord("m"):
            self.marked ^= {self.selected()}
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
            self.delete_one(self.selected())
        elif k == ord("L"):
            panel.edit(self.selected())
        elif k == ord("b"):
            app.views["search"].start(self.selected())
        elif k == ord("B"):
            panel.start_batch()
        elif k == ord("l"):
            panel.toggle()
        elif k == ord("v"):
            if not app.spec:
                self.say(_("The bars need ffmpeg and numpy (python-numpy)."))
            else:
                app.card.show_viz = not app.card.show_viz
                self.say(_("Bars on.") if app.card.show_viz else _("Bars off."))
        elif k in (ord("V"), ord("e"), ord("E"), ord("F")):
            self.anim_key(k)
        elif k == ord("t"):
            app.views["sync"].start()
        elif k in (ord("("), ord(")")):
            panel.adjust(0.25 if k == ord("(") else -0.25)
        elif k == ord("u"):
            panel.scroll = max(0, panel.scroll - 3)
        elif k == ord("d"):
            panel.scroll += 3
        elif k == ord("y"):
            app.views["youtube"].search()
        elif k == ord("i"):
            self.edit_info(self.selected())
        elif k == ord("I"):
            self.identify_again()
        elif k == ord("f"):
            app.open_menu_for_current()
        elif k == ord("N"):
            app.new_playlist()

    # --- deleting songs ---
    def ask_lyrics_too(self, songs):
        """Asks whether the songs' lyrics go to the trash too: True/False, or None if cancelled."""
        has = self.app.lyrics.has
        with_lyr = sum(1 for i in songs if has(self.lib.path(i)))
        if not with_lyr:
            return False
        ans = self.app.prompt(_n("{n} of them has saved lyrics. Delete the lyrics too? (y/n, Esc cancels everything): ",
                                 "{n} of them have saved lyrics. Delete the lyrics too? (y/n, Esc cancels everything): ",
                                 with_lyr))
        return None if ans is None else is_yes(ans)

    def delete_one(self, idx):
        pl, app, lib = self.pl, self.app, self.lib
        ans = app.prompt(_("Delete '{song}' from the computer? The file goes to the trash. (y/n): ", song=lib.name(idx)))
        if not is_yes(ans):
            return
        lyr = False
        if app.lyrics.has(lib.path(idx)):
            ans = app.prompt(_("Delete the lyrics of '{song}' too? (y/n, Esc cancels everything): ", song=lib.name(idx)))
            if ans is None:
                self.say(_("Deletion cancelled."))
                return
            lyr = is_yes(ans)
        self.say(pl.delete_song(idx, delete_lyrics=lyr))
        app.lyrics.forget()

    def delete_marked(self):
        """Deletes (sends to the trash) all marked songs, with a single confirmation."""
        pl, app = self.pl, self.app
        todo = [s for s in pl.order if s in self.marked]
        n = len(todo)
        hidden = len(set(todo) - {pl.order[q] for q in self.visible()})
        note = _n(" ({n} of them is hidden by the current filter)", " ({n} of them are hidden by the current filter)", hidden) \
            if hidden else ""
        ans = app.prompt(_n("Delete {n} marked song from the computer{note}? The file goes to the trash. (y/n): ",
                            "Delete {n} marked songs from the computer{note}? The files go to the trash. (y/n): ", n, note=note))
        if not is_yes(ans):
            self.say(_("Deletion cancelled."))
            return
        lyr = self.ask_lyrics_too(todo)
        if lyr is None:
            self.say(_("Deletion cancelled."))
            return
        lists_before = set(self.lib.lists)
        errors = []
        for i in todo:
            msg = pl.delete_song(i, delete_lyrics=lyr)
            if i not in self.lib.deleted:
                errors.append(msg)
        app.lyrics.forget()
        self.marked.clear()
        done = n - len(errors)
        msg = _n("{n} song went to the trash (it can be restored from the file manager).",
                 "{n} songs went to the trash (they can be restored from the file manager).", done)
        if lyr and done:
            msg += _(" The lyrics too.")
        emptied = sorted(lists_before - set(self.lib.lists))
        if emptied:
            msg += _n(" Empty playlist deleted: {names}.", " Empty playlists deleted: {names}.", len(emptied),
                      names=", ".join(emptied))
        if errors:
            msg += _n(" {n} could not be deleted: {err}", " {n} could not be deleted: {err}", len(errors), err=errors[0])
        self.say(msg)

    # --- artist, album and name ---
    def edit_info(self, idx):
        pl, lib, app = self.pl, self.lib, self.app
        artist = app.prompt(_("Artist of '{song}' (Esc cancels): ", song=lib.name(idx)), lib.artist(idx) or "")
        if artist is None:
            return
        album = app.prompt(_("Album of '{song}' (Esc cancels): ", song=lib.name(idx)), lib.album(idx) or "")
        if album is None:
            return
        title = app.prompt(_("Song name (Esc cancels): "), lib.name(idx))
        if not title:
            return
        pl.set_meta(idx, artist or None, album or None, title)
        app.lyrics.forget(lib.path(idx))
        self.say(_("Saved: '{title}' — {artist} — {album} (file: {file}).",
                   title=title, artist=artist or "—", album=album or "—", file=os.path.basename(lib.path(idx))))

    def identify_again(self):
        pl, lib = self.pl, self.lib
        if pl.ident:
            pl.cancel_identify()
            return
        auto = [i for i in pl.order if (lib.meta.get(i) or {}).get("src") != "manual"]
        todo = [i for i in auto if not lib.album(i) or not lib.artist(i)]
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
        if is_yes(self.app.prompt(q)):
            pl.start_identify(todo)
