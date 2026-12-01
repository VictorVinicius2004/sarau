"""The Playlists, Artists and Albums tabs, and the screens that come from them: choosing a playlist's songs
(edit), choosing which songs stay when deleting a playlist (keep) and adding songs to a playlist (add)."""

import time

import curses

from ..catalog import ALL, NO_ALBUM, NO_ALBUM_NAME, UNLISTED
from ..i18n import _, _n, is_yes
from ..meta import norm
from .screen import fit
from .songs import song_cols, song_segments
from .texts import ESORT, ESORT_LABELS, ESORT_REV_LABELS, FOOTER, HELP
from .view import ENTER, ListView, SimpleList


class MenuView(ListView):
    """A list of playlists, artists or albums: Enter plays one, a adds it to the queue, the panel on the
    right shows its songs."""
    in_tabs = True
    title = ""

    def __init__(self, app):
        super().__init__(app)
        self._items, self._texts, self._ver = [], {}, None

    @property
    def help(self):
        return HELP[self.mode]

    @property
    def footer(self):
        return FOOTER[self.mode]

    # --- the items: ("all", None), ("unlisted", ""), ("playlist", name), ("artist", key) or ("album", key) ---
    def build(self):
        return []

    def items(self):
        ver = self.lib.version
        if ver != self._ver:
            self._items, self._texts, self._ver = self.build(), {}, ver
        return self._items

    def texts(self, item):
        """The item's names the filter looks at."""
        return (self.item_name(item),)

    def matches(self, item, f):
        t = self._texts.get(item)
        if t is None:
            t = self._texts[item] = "\n".join(norm(x or "") for x in self.texts(item))
        return f in t

    def item_name(self, item):
        kind, key = item
        if kind == "all":
            return ALL
        if kind == "playlist":
            return key
        g = self.lib.group(item)
        return g["name"] if g else ""

    def item_songs(self, item):
        kind, key = item
        if kind == "all":
            return self.lib.library()
        if kind == "playlist":
            return self.lib.lists.get(key, [])
        return self.lib.view_songs(item)

    def item_info(self, item, count):
        """(main text, info after it) of the item's row."""
        return self.item_name(item), count

    # --- drawing ---
    def draw(self, y, x, h, w):
        pl, s, P = self.pl, self.s, self.P
        items = self.items()
        self.cur = max(0, min(self.cur, len(items) - 1))
        vis = self.fix_cursor(items) if items else []
        right = self.filter_label(len(vis), len(items)) if self.filter else f"{len(items)}"
        s.box(y, x, h, w, self.title, right=right)
        if not items:
            msg = (_("identifying artists and albums…") if pl.ident else
                   _("none yet — the songs need an artist and album (press I in the queue)"))
            s.center(y + h // 2, x + 1, w - 2, msg, s.col(P["dim"]))
            return
        if not vis:
            s.center(y + 3, x + 1, w - 2, _("nothing matches the filter"), s.col(P["dim"]))
            return
        cur_item = self.app.current_item()
        mw = max(10, (w - 8) // 2)

        def row(r):
            item = items[vis[r]]
            active = item == cur_item and not pl.stopped
            songs = self.item_songs(item)
            count = _n("{n} song", "{n} songs", len(songs)) + f" · {self.app.total_time(item, songs)}"
            main, info = self.item_info(item, count)
            return [(" ▶ " if active else "   ", P["green"], True),
                    (fit(main, mw) + "  ", P["green"] if active else P["white"], True), (info, P["dim"], False)]
        s.draw_rows(y + 1, x + 2, h - 2, w - 4, len(vis), row, vis.index(self.cur), self.mode)
        self.after_rows(y, x, h, w, items)

    def after_rows(self, y, x, h, w, items):
        pass

    def side_width(self, w):
        return max(34, w * 2 // 5) if w >= 90 else 0

    def draw_side(self, y, x, h, w):
        """The songs of the selected item (and the album's cover)."""
        lib, s, P = self.lib, self.s, self.P
        items = self.items()
        if not items or self.cur not in self.visible(items):
            s.box(y, x, h, w, "", focus=False)
            return
        item = items[self.cur]
        songs = self.item_songs(item)
        real_album = item[0] == "album" and item[1] != NO_ALBUM
        loose = item == ("album", NO_ALBUM)
        by_date = loose and lib.loose_sort == "mtime"
        right = f"{len(songs)} · {self.app.total_time(item, songs)}"
        if loose:
            right += " · " + lib.loose_label()
        s.box(y, x, h, w, _("Songs"), right=right, focus=False)
        ty = y + 1
        images = self.app.images
        if real_album and images.ok and songs and h >= 18:
            images.draw(ty + 1, x + (w - 24) // 2, 24, 12, images.cover_for(lib.meta.get(songs[0]) or {}))
            ty += 14
        for n, i in enumerate(songs[:max(0, y + h - 1 - ty)]):
            m = lib.meta.get(i) or {}
            num = f"{m['track']:>2}." if real_album and m.get("track") else f"{n + 1:>2}."
            s.put(ty + n, x + 2, num + " ", s.col(P["faint"]))
            name = lib.name(i) if real_album or not lib.artist(i) else f"{lib.name(i)} — {lib.artist(i)}"
            date = time.strftime("%Y-%m-%d", time.localtime(lib.mtime(i))) if by_date else ""
            s.put(ty + n, x + 6, name, s.col(P["text"]), maxw=w - 8 - (len(date) + 2 if date else 0))
            if date:
                s.put(ty + n, x + w - 2 - len(date), date, s.col(P["faint"]))

    # --- keys ---
    def key(self, k):
        app = self.app
        if k == 27 and self.filter:
            self.filter = ""
            self.say(_("Filter cleared."))
            return
        if k in (27, ord("f")):
            app.go("queue")
            return
        if k == ord("N") and self.mode == "playlists":
            app.new_playlist()
            return
        if k == ord("/"):
            app.start_filter()
            return
        items = self.items()
        if not items:
            return
        vis = self.fix_cursor(items)
        if not vis:
            if self.filter:
                self.say(_("Nothing matches the filter."))
            return
        item = items[self.cur]
        if self.nav_key(k):
            return
        if k in ENTER:
            self.play(item)
        elif k == ord("a"):
            self.add_to_queue(item)
        else:
            self.item_key(k, item)

    def item_key(self, k, item):
        """Keys that change the item (e, R, d; o/O on albums)."""
        kind, _key = item
        if k not in (ord("e"), ord("R"), ord("d")):
            return
        if kind == "all":
            self.say(_("'{all}' can't be edited — create a playlist with N.", all=ALL))
        elif kind == "unlisted":
            self.say(_("“{name}” is automatic — a song leaves it when you add it to a playlist (e on the playlist).",
                       name=self.item_name(item)))
        elif kind in ("artist", "album"):
            self.say(_("Artists and albums are automatic — to change them, edit the song in the queue with i."))

    def play(self, item):
        pl, app = self.pl, self.app
        if not self.item_songs(item):
            self.say(_("No songs here yet — download some on the Download tab (y)."))
            return
        kind, sel = item
        if kind in ("artist", "album", "unlisted"):
            pl.switch(None, (kind, sel))
        else:
            pl.switch(sel)
        app.views["queue"].filter = ""
        app.go("queue")
        self.say(_("Playing: {what}.", what=pl.label()))

    def add_to_queue(self, item):
        """a: the songs of the playlist, artist or album go to the end of the queue; no playlist changes
        (adding two playlists doesn't join them)."""
        songs, name = self.item_songs(item), self.item_name(item)
        if not songs:
            self.say(_("No songs here yet — download some on the Download tab (y)."))
            return
        n = self.pl.add_to_queue(songs)
        if not n:
            self.say(_("The songs of '{name}' are already in the queue.", name=name))
        else:
            self.say(_n("{n} song of '{name}' added to the end of the queue (no playlist changed).",
                        "{n} songs of '{name}' added to the end of the queue (no playlist changed).", n, name=name))

    def show(self, item):
        """Opens this tab with item selected (clearing the filter if it would hide it)."""
        items = self.items()
        self.cur = items.index(item) if item in items else 0
        if self.cur not in self.visible(items):
            self.filter = ""
        self.app.go(self.mode)


class PlaylistsView(MenuView):
    mode = tab = "playlists"
    title = _("My playlists")

    def build(self):
        # right after all songs, the ones that aren't in any playlist (automatic, only when there are some)
        return [("all", None)] + ([UNLISTED] if self.lib.unlisted() else []) + \
            [("playlist", n) for n in self.lib.playlist_names()]

    def item_info(self, item, count):
        if item[0] == "unlisted":
            return self.lib.unlisted()["name"], count + " · " + _("automatic — press e on a playlist to add them")
        return super().item_info(item, count)

    def after_rows(self, y, x, h, w, items):
        if len(items) == 1:
            self.s.center(y + 4, x + 1, w - 2, _("press N to create your first playlist"), self.s.col(self.P["dim"]))

    def item_key(self, k, item):
        kind, sel = item
        if kind != "playlist" or k not in (ord("e"), ord("R"), ord("d")):
            return super().item_key(k, item)
        if k == ord("e"):
            self.app.views["edit"].start(sel, set(self.lib.lists[sel]))
        elif k == ord("R"):
            new = self.app.ask_name(_("New name (Esc cancels): "), sel, current=sel)
            if new and new != sel:
                self.pl.rename_playlist(sel, new)
                self.cur = self.items().index(("playlist", new))
                self.say(_("Playlist renamed to '{name}'.", name=new))
        else:
            self.delete_ask(sel)

    def select_playlist(self, name):
        self.cur = self.items().index(("playlist", name))

    # --- deleting a playlist ---
    def delete_ask(self, name):
        """d: deletes the playlist and, if asked, also its songs (to the trash) and their lyrics.
        Songs that are also in other playlists can all go, be picked one by one (keep) or cancel everything."""
        lib, app = self.lib, self.app
        if not is_yes(app.prompt(_("Delete the playlist '{name}'? (y/n): ", name=name))):
            return
        songs = list(lib.lists.get(name, []))
        ans = app.prompt(_n("Also send its {n} song to the trash? (y/n, Esc cancels everything): ",
                            "Also send its {n} songs to the trash? (y/n, Esc cancels everything): ", len(songs)))
        if ans is None:
            return self.say(_("Deletion cancelled."))
        if not is_yes(ans):
            return self.finish_delete(name, [])
        shared = [i for i in songs if lib.other_lists(i, name)]
        if not shared:
            return self.finish_delete(name, songs)
        all_k, pick_k = _("a").lower()[:1], _("c").lower()[:1]
        while True:
            ans = app.prompt(_n("{n} of them is also in other playlists. Delete everything (a), choose what stays (c) "
                                "or cancel (Esc)? ",
                                "{n} of them are also in other playlists. Delete everything (a), choose what stays (c) "
                                "or cancel (Esc)? ", len(shared)))
            a = (ans or "").strip().lower()[:1]
            if ans is None:
                return self.say(_("Deletion cancelled."))
            if a in ("a", all_k):
                return self.finish_delete(name, songs)
            if a in ("c", pick_k):
                break
        app.views["keep"].start(name, shared, [i for i in songs if i not in shared])

    def finish_delete(self, name, to_delete, kept=0):
        """Deletes the playlist and sends the songs in to_delete to the trash (asks about the lyrics first)."""
        pl, app = self.pl, self.app
        lyr = app.views["queue"].ask_lyrics_too(to_delete)
        if lyr is None:
            return self.say(_("Deletion cancelled."))
        errors = []
        for i in to_delete:
            msg = pl.delete_song(i, delete_lyrics=lyr)
            if i not in self.lib.deleted:
                errors.append(msg)
        app.lyrics.forget()
        if name in self.lib.lists:  # without its songs it may already be gone (an empty playlist is deleted automatically)
            pl.delete_playlist(name)
        self.cur = 0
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


class ArtistsView(MenuView):
    mode = tab = "artists"
    title = _("Artists")

    def build(self):
        return [("artist", g["key"]) for g in self.lib.bands()]

    def item_info(self, item, count):
        g = self.lib.band_index()[item[1]]
        return g["name"], count + " · " + _n("{n} album", "{n} albums", self.lib.albums_of(item[1]))


class AlbumsView(MenuView):
    mode = tab = "albums"
    title = _("Albums")

    def build(self):  # the songs without an album come last, so they don't get forgotten
        lib = self.lib
        return [("album", g["key"]) for g in lib.albums()] + ([("album", NO_ALBUM)] if lib.loose() else [])

    def texts(self, item):
        g = self.lib.album_index().get(item[1])
        return (g["name"], g["artist"]) if g else (self.item_name(item),)

    def item_info(self, item, count):
        lib = self.lib
        if item[1] == NO_ALBUM:
            return lib.loose()["name"], (count + " · " + lib.loose_label() + " (o/O) · " +
                                         _("press i in the queue to set the album"))
        g = lib.album_index()[item[1]]
        return g["name"], count + f" · {g['artist']}" + (f" · {g['year']}" if g["year"] else "")

    def item_key(self, k, item):
        if k not in (ord("o"), ord("O")):
            return super().item_key(k, item)
        if item[1] == NO_ALBUM:
            how = self.pl.toggle_loose_sort(reverse=k == ord("O"))
            self.say(_("“{name}” now sorted: {how}.", name=NO_ALBUM_NAME, how=how))
        else:
            self.say(_("Albums keep the disc order — o and O only sort “{name}”.", name=NO_ALBUM_NAME))


class EditView(ListView):
    """Choosing a playlist's songs: all songs, with the playlist's ones marked."""
    mode, tab = "edit", "playlists"
    help, footer = HELP["edit"], FOOTER["edit"]

    def __init__(self, app):
        super().__init__(app)
        self.name = None        # playlist being edited
        self.sel = set()        # songs marked
        self.sort = "name"      # "name" (A-Z), "artist", "album", "date" or "plays"
        self.rev = False        # the order reversed (O)

    def start(self, name, sel):
        self.name, self.sel, self.cur, self.filter = name, sel, 0, ""
        self.app.go(self.mode)

    def items(self):
        return self.lib.library(self.sort, self.rev)

    def matches(self, i, f):
        return self.lib.matches(i, f)

    def sort_label(self):
        return (ESORT_REV_LABELS if self.rev else ESORT_LABELS)[self.sort]

    def draw(self, y, x, h, w):
        lib, s, P = self.lib, self.s, self.P
        songs = self.items()
        vis = self.fix_cursor(songs)
        right = self.sort_label() + " · " + _n("{n} marked", "{n} marked", len(self.sel))
        if self.filter:
            right = self.filter_label(len(vis), len(songs)) + " · " + right
        s.box(y, x, h, w, _("Songs in the playlist “{name}”", name=self.name), right=right)
        if songs and not vis:
            s.center(y + 3, x + 1, w - 2, _("no song matches the filter"), s.col(P["dim"]))
            return
        bw = song_cols(w - 4)[2]
        tot = self.pl.stats.song_totals() if self.sort == "plays" else {}

        def row(r):
            i = songs[vis[r]]
            on = i in self.sel
            segs = song_segments(self.app, i, w - 4, " ✔ " if on else " · ", "", on)
            if self.sort == "date" and bw:  # by date, the album column shows each file's date
                date = time.strftime("%Y-%m-%d", time.localtime(lib.mtime(i)))
                segs[4] = (fit(date, bw) + "  ", P["dim"], False)
            elif self.sort == "plays" and bw:  # most played, it shows how many times each was played
                n = tot.get(lib.stats_key(i), (0, 0.0))[0]
                segs[4] = (fit(_n("{n} play", "{n} plays", n), bw) + "  ", P["dim"], False)
            return segs
        s.draw_rows(y + 1, x + 2, h - 2, w - 4, len(vis), row, vis.index(self.cur) if self.cur in vis else 0,
                    self.mode)

    def activate(self):
        self.key(ord(" "))  # double click marks

    def key(self, k):
        pl, app = self.pl, self.app
        items = self.items()
        vis = self.fix_cursor(items)
        if k == 27 and self.filter:
            self.filter = ""
            self.say(_("Filter cleared (the marks stay)."))
        elif k == 27:
            app.go("playlists")
            self.say(_("Editing cancelled."))
        elif k == ord("/"):
            app.start_filter()
        elif self.nav_key(k):
            pass
        elif k in (ord(" "), ord("m")) and vis:
            self.sel ^= {items[self.cur]}
            self.nav(1)
        elif k in (ord("o"), ord("O")) and items:  # changes (o) or reverses (O) the order, staying on the same song
            cur = items[self.cur]
            if k == ord("O"):
                self.rev = not self.rev
            else:
                self.sort = ESORT[(ESORT.index(self.sort) + 1) % len(ESORT)]
            self.cur = self.items().index(cur)
            self.say(_("Songs sorted {how}.", how=self.sort_label()))
        elif k in ENTER:
            if not self.sel:
                self.say(_("Mark at least one song (space)."))
                return
            pl.save_playlist(self.name, set(self.sel))
            app.go("playlists")
            app.views["playlists"].select_playlist(self.name)
            self.say(_n("Playlist '{name}' saved with {n} song — Enter plays it.",
                        "Playlist '{name}' saved with {n} songs — Enter plays it.", len(self.sel), name=self.name))


class KeepView(SimpleList):
    """Deleting a playlist whose songs are also in other playlists: which ones stay."""
    mode, tab = "keep", "playlists"
    help, footer = HELP["keep"], FOOTER["keep"]

    def __init__(self, app):
        super().__init__(app)
        self.name, self.shared, self.rest, self.sel = None, [], [], set()

    def start(self, name, shared, rest):
        self.name, self.shared, self.rest = name, shared, rest
        self.sel, self.cur = set(), 0
        self.app.go(self.mode)
        self.say(_("Mark with space the songs that stay (they leave only this playlist) and press Enter."))

    def count(self):
        return len(self.shared)

    def draw(self, y, x, h, w):
        lib, s, P = self.lib, self.s, self.P
        s.box(y, x, h, w, _("Which songs stay? (deleting the playlist “{name}”)", name=self.name),
              right=_n("{n} stays", "{n} stay", len(self.sel)) + " · " +
              _n("{n} goes to the trash", "{n} go to the trash", len(self.shared) - len(self.sel) + len(self.rest)))
        iw = w - 4
        nw = max(10, int(iw * 0.38))
        aw = max(8, int(iw * 0.2))

        def row(r):
            i = self.shared[r]
            on = i in self.sel
            also = _("also in: {names}", names=", ".join(lib.other_lists(i, self.name)))
            return [(" ✔ " if on else " ✗ ", P["green"] if on else P["faint"], True),
                    (fit(lib.name(i), nw) + "  ", P["white"] if on else P["text"], on),
                    (fit(lib.artist(i) or "—", aw) + "  ", P["dim"], False),
                    (also, P["faint"], False)]
        s.draw_rows(y + 1, x + 2, h - 2, iw, len(self.shared), row, self.cur, self.mode)

    def activate(self):
        self.key(ord(" "))

    def key(self, k):
        items, n = self.shared, len(self.shared)
        if k == 27:
            self.app.go("playlists")
            self.say(_("Deletion cancelled."))
        elif self.move(k):
            pass
        elif k == curses.KEY_PPAGE:
            self.cur = max(0, self.cur - 10)
        elif k == curses.KEY_NPAGE:
            self.cur = min(n - 1, self.cur + 10)
        elif k == curses.KEY_HOME:
            self.cur = 0
        elif k == curses.KEY_END:
            self.cur = n - 1
        elif k in (ord(" "), ord("m")):
            self.sel ^= {items[self.cur]}
            self.cur = min(n - 1, self.cur + 1)
        elif k == ord("A"):  # all stay / none stays
            self.sel = set() if len(self.sel) == n else set(items)
        elif k in ENTER:
            self.app.go("playlists")
            gone = [i for i in self.lib.lists.get(self.name, []) if i not in self.sel]
            self.app.views["playlists"].finish_delete(self.name, gone, kept=len(self.sel))


class AddView(SimpleList):
    """a in the queue: which playlist the selected (or marked) songs go into."""
    mode, tab = "add", "queue"
    help, footer = HELP["add"], FOOTER["add"]

    def __init__(self, app):
        super().__init__(app)
        self.songs = []

    def start(self, songs):
        self.songs, self.cur = songs, 0
        self.app.go(self.mode)

    def names(self):
        return self.lib.playlist_names() + [None]

    def count(self):
        return len(self.names())

    def draw(self, y, x, h, w):
        lib, s, P = self.lib, self.s, self.P
        songs = self.songs
        what = f"“{lib.name(songs[0])}”" if len(songs) == 1 else _n("{n} song", "{n} songs", len(songs))
        s.box(y, x, h, w, _("Add {what} to a playlist", what=what))
        names = self.names()

        def row(r):
            name = names[r]
            if name is None:
                return [("   + " + _("New playlist…"), P["yel"], True)]
            members = lib.lists[name]
            have = sum(1 for i in songs if i in members)
            full = have == len(songs)
            note = ("  · " + (_("already in this playlist") if len(songs) == 1 else
                              _("all of them are already in it"))) if full else \
                ("  · " + _("{have} of {n} are already in it", have=have, n=len(songs)) if have else "")
            return [("   " + fit(name, w - 50) + "  ", P["dim"] if full else P["white"], not full),
                    (_n("{n} song", "{n} songs", len(members)) + note, P["faint"], False)]
        s.draw_rows(y + 1, x + 2, h - 2, w - 4, len(names), row, self.cur, self.mode)

    def key(self, k):
        pl, lib, app = self.pl, self.lib, self.app
        names = self.names()
        if k == 27:
            app.go("queue")
        elif self.move(k):
            pass
        elif k in ENTER:
            name = names[self.cur]
            if name is None:
                name = app.ask_name(_("Name of the new playlist (Esc cancels): "))
                if not name:
                    return
            added = sum(1 for i in self.songs if pl.add_to_playlist(name, i))
            skipped = len(self.songs) - added
            if len(self.songs) == 1:
                song = lib.name(self.songs[0])
                self.say(_("'{song}' added to the playlist '{name}'.", song=song, name=name) if added else
                         _("'{song}' is already in the playlist '{name}'.", song=song, name=name))
            else:
                self.say(_n("{n} song added to the playlist '{name}'", "{n} songs added to the playlist '{name}'",
                            added, name=name)
                         + (_n(" ({n} was already in it).", " ({n} were already in it).", skipped) if skipped else "."))
            if added or skipped:
                app.views["queue"].marked.clear()
            app.go("queue")
