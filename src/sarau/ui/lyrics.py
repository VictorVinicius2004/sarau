"""Lyrics on the screen: the karaoke panel next to the queue (l), searching lyrics online (b, B), writing them
in a text editor (L), shifting their timing (( and )) and syncing them by hand (t)."""

import os
import re
import shutil
import textwrap
import threading
import time

import curses

from ..i18n import _, _n, decimal, is_yes
from ..lyrics import (LRC_OFFSET, LRC_TAG, lyrics_candidates, LYRICS_LEAD, lyrics_offset, lyrics_path,
                      parse_lyrics, read_lyrics, write_lyrics)
from ..meta import clean_title
from ..player import fmt
from .screen import fit, plain_len
from .texts import FOOTER, HELP
from .view import ENTER, SimpleList, View


def result_text(r):
    return (r.get("syncedLyrics") or r.get("plainLyrics") or "").strip()


class LyricsPanel:
    """The lyrics of the playing song, next to the queue: current line in the middle and highlighted."""

    def __init__(self, app):
        self.app, self.pl, self.lib, self.s = app, app.pl, app.pl.lib, app.screen
        self.shown = False
        self.song = None        # song whose lyrics are loaded
        self.lines = ([], False)  # (lines, synced?)
        self.scroll = 0
        self.offset = 0.0       # timing offset of the displayed lyrics (s; positive = earlier)
        self.batch = None       # batch search in progress (dict) or None

    def reload(self, song=None):
        """The lyrics changed on disk: read them again (and the marks in the lists)."""
        self.song = None
        self.app.lyrics.forget(self.lib.path(song) if song is not None else None)

    def load(self, idx, force=False):
        if idx != self.song or force:
            lines = read_lyrics(self.lib.folder, self.lib.path(idx))
            self.lines = parse_lyrics(lines) if lines else ([], False)
            self.offset = lyrics_offset(lines or [])
            self.song = idx
            self.scroll = 0

    def draw(self, y, x, h, w):
        """Karaoke-style lyrics: current line in the middle and highlighted."""
        pl, s = self.pl, self.s
        P = s.P
        if pl.stopped:
            s.box(y, x, h, w, _("Lyrics"), focus=False)
            s.center(y + h // 2, x + 2, w - 4, _("No song playing"), s.col(P["dim"]))
            return
        cur, t = pl.current(), pl.position() + LYRICS_LEAD
        self.load(cur)
        entries, synced = self.lines
        title = _("Lyrics") + (" ♫" if synced else (" ♪ · " + _("no timing") if entries else ""))
        if synced and self.offset:
            title += " · " + (_("{s} s earlier", s=decimal(abs(self.offset))) if self.offset > 0
                              else _("{s} s later", s=decimal(abs(self.offset))))
        s.box(y, x, h, w, title, focus=False)
        ix, iw, ih = x + 2, w - 4, h - 2
        if not entries:
            s.center(y + h // 2 - 1, ix, iw, _("This song has no saved lyrics"), s.col(P["dim"]))
            hint = _("{b} search online   {L} write")
            s.put_help(y + h // 2 + 1, ix + max(0, (iw - plain_len(hint)) // 2), hint)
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
                    attr = s.col(P["white"], bold=True)
                elif 0 < dist <= 2:
                    attr = s.col(P["text"])
                elif dist < 0:
                    attr = s.col(P["faint"])
                else:
                    attr = s.col(P["dim"])
                s.center(y + 1 + r, ix, iw, part, attr)
            if now < 0:
                s.center(y + 1 + ih // 2 - 2, ix, iw, "♪  ♪  ♪", s.col(P["faint"]))
        else:
            start = self.scroll = max(0, min(self.scroll, len(rows) - ih))
            for r in range(ih):
                if start + r < len(rows):
                    s.center(y + 1 + r, ix, iw, rows[start + r][1], s.col(P["text"]))
            s.put_help(y + h - 1, x + 2, _(" {t} sync by hand · {B} search for a synced version "), maxw=w - 10)
            if len(rows) > ih:
                pct = f" {int(100 * min(1, (start + ih) / len(rows)))}% "
                s.put(y + h - 1, x + w - 2 - len(pct), pct, s.col(P["dim"]))

    def toggle(self):
        """l: shows/hides the lyrics of the playing song."""
        pl, say = self.pl, self.app.say
        if self.shown:
            self.shown = False
        elif pl.stopped:
            say(_("No song playing."))
        elif self.app.lyrics.has(self.lib.path(pl.current())):
            self.shown = True
        else:
            say(_("The playing song has no saved lyrics — select it and press L to add them."))

    def adjust(self, delta):
        """( and ): moves the playing song's lyrics earlier/later by 0.25 s and saves the offset in the file."""
        pl, say, lib = self.pl, self.app.say, self.lib
        if pl.stopped:
            return say(_("No song playing."))
        idx = pl.current()
        path = lyrics_path(lib.folder, lib.path(idx))
        lines = read_lyrics(lib.folder, lib.path(idx)) or []
        if not parse_lyrics(lines)[1]:
            say(_("These lyrics have no timing — sync them with t or search for a synced version with B."))
            return
        ms = round((lyrics_offset(lines) + delta) * 1000)
        lines = [l for l in lines if not LRC_OFFSET.match(l.strip())]
        if ms:
            lines.insert(0, f"[offset:{ms:+d}]")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self.app.lyrics.forget(lib.path(idx))
        self.load(idx, force=True)
        if not ms:
            say(_("Lyrics back to their original timing."))
        elif ms > 0:
            say(_("Lyrics {s} s earlier (saved for this song).", s=decimal(abs(ms) / 1000)))
        else:
            say(_("Lyrics {s} s later (saved for this song).", s=decimal(abs(ms) / 1000)))

    def edit(self, idx):
        """L: writes/edits the song's lyrics in the text editor."""
        lib, say = self.lib, self.app.say
        path = lyrics_path(lib.folder, lib.path(idx))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        existed = os.path.exists(path)
        old = read_lyrics(lib.folder, lib.path(idx)) or []
        with open(path, "w", encoding="utf-8") as f:  # clean file, without instructions
            f.write("\n".join(old) + ("\n" if old else ""))
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or \
            next((e for e in ("nano", "micro", "vim", "nvim", "vi") if shutil.which(e)), None)
        if not editor:
            say(_("No text editor found. Write the lyrics in: {path}", path=path))
            return
        self.app.run_outside(editor.split() + [path])
        if read_lyrics(lib.folder, lib.path(idx)) is None:
            os.remove(path)
            say(_("Lyrics deleted.") if existed else _("No lyrics saved."))
        else:
            say(_("Lyrics for '{song}' saved. Press l to see them.", song=lib.name(idx)))
        self.app.lyrics.forget(lib.path(idx))
        if self.pl.current() is not None:
            self.load(self.pl.current(), force=True)

    def busy(self):
        b = self.batch
        if not b:
            return []
        return ["⟳ " + _("lyrics {done}/{total} ({found} found, B cancels)",
                         done=b["done"], total=b["total"], found=b["found"])]

    def start_batch(self):
        """B: searches online the lyrics missing in the queue (and a synced version of the untimed ones)."""
        pl, lib, app = self.pl, self.lib, self.app
        if self.batch:
            self.batch["cancel"] = True
            return
        has, synced = app.lyrics.has, app.lyrics.synced
        missing = [i for i in pl.order if not has(lib.path(i))]
        plain = [i for i in pl.order if has(lib.path(i)) and not synced(lib.path(i))]
        if not missing and not plain:
            app.say(_("All songs in '{what}' already have synced lyrics.", what=pl.label()))
            return
        parts = []
        if missing:
            parts.append(_n("the lyrics of {n} song without lyrics", "the lyrics of {n} songs without lyrics", len(missing)))
        if plain:
            parts.append(_n("the synced version of {n} untimed lyric", "the synced version of {n} untimed lyrics", len(plain)))
        ans = app.prompt(_("Search online for {what}? (y/n): ", what=_(" and ").join(parts)))
        if not is_yes(ans):
            return
        todo = missing + plain
        plain_set = set(plain)
        b = self.batch = {"total": len(todo), "done": 0, "found": 0, "synced": 0, "missing": [], "cancel": False}

        def work():
            for i in todo:
                if b["cancel"]:
                    break
                path = lib.path(i)
                upgrade = i in plain_set  # already has lyrics, only the timing is missing
                try:
                    res = lyrics_candidates(path, artist=lib.artist(i), title=lib.name(i))
                except (OSError, ValueError):
                    res = []
                if upgrade:  # only replaces them if it finds a timed version
                    res = [x for x in res if x.get("syncedLyrics")]
                if res:
                    write_lyrics(lib.folder, path, result_text(res[0]))
                    b["synced" if upgrade else "found"] += 1
                    self.reload(i)  # forces the displayed lyrics to reload
                else:
                    b["missing"].append(lib.name(i))
                b["done"] += 1
                time.sleep(0.2)  # be nice to the server
            self.batch = None
            text = _("Lyrics: {n} found", n=b["found"])
            if b["synced"]:
                text += _(", {n} replaced by the synced version", n=b["synced"])
            if b["missing"]:
                text += _("; no result: {names} (try b, or t to sync by hand)", names=", ".join(b["missing"]))
            if b["cancel"]:
                text = _("Search cancelled. ") + text
            app.say(text)
        threading.Thread(target=work, daemon=True).start()


class SearchView(SimpleList):
    """b: the results of searching one song's lyrics online, with a preview on the right."""
    mode, tab = "search", "queue"
    help, footer = HELP["search"], FOOTER["search"]

    def __init__(self, app):
        super().__init__(app)
        self.song, self.res, self.state = None, [], ""

    def count(self):
        return len(self.res)

    def start(self, song, query=None):
        """Single search in the background; results show up in this view."""
        lib = self.lib
        self.song, self.res, self.cur = song, [], 0
        self.state = _("Searching online…")
        self.app.go(self.mode)

        def work():
            try:
                res = lyrics_candidates(lib.path(song), query, lib.artist(song), lib.name(song))[:20]
            except (OSError, ValueError) as e:
                res, err = [], _("Search error (no internet?): {err}", err=e)
            else:
                err = "" if res else _("No lyrics found. Press / to search another text.")
            if self.song == song and self.app.mode == self.mode:
                self.res, self.cur, self.state = res, 0, err
        threading.Thread(target=work, daemon=True).start()

    def draw(self, y, x, h, w):
        s, P = self.s, self.P
        s.box(y, x, h, w, _("Lyrics for “{song}”", song=self.lib.name(self.song)))
        if self.state:
            s.center(y + h // 2, x + 1, w - 2, self.state, s.col(P["dim"]))
            return

        def row(n):
            res = self.res[n]
            synced = bool(res.get("syncedLyrics"))
            return [(" ★ " if n == 0 else "   ", P["yel"], True),
                    (fit(f"{res.get('artistName')} — {res.get('trackName')}", w - 30) + "  ", P["white"], n == 0),
                    (fmt(res.get("duration")).rjust(5) + "  ", P["faint"], False),
                    ("♫ " + _("synced") if synced else "♪ " + _("text only"), P["acc"] if synced else P["dim"], False)]
        s.draw_rows(y + 1, x + 2, h - 2, w - 4, len(self.res), row, self.cur, self.mode)

    def side_width(self, w):
        return max(34, min(w // 2, w - 44))

    def draw_side(self, y, x, h, w):
        s = self.s
        s.box(y, x, h, w, _("Preview"), focus=False)
        if self.state or not self.res:
            return
        lines, _synced = parse_lyrics(result_text(self.res[self.cur]).splitlines())
        rows = []
        for _t, text in lines:
            rows += textwrap.wrap(text, max(10, w - 4)) or [""]
        for r, line in enumerate(rows[:max(0, h - 2)]):
            s.center(y + 1 + r, x + 2, w - 4, line, s.col(self.P["text"]))

    def key(self, k):
        lib, app = self.lib, self.app
        if k == 27:
            app.go("queue")
        elif self.move(k):
            pass
        elif k == ord("/"):
            title = clean_title(lib.name(self.song))
            artist = lib.artist(self.song)
            q = app.prompt(_("Search (e.g. artist and song name; Esc cancels): "),
                           f"{artist} {title}" if artist else title)
            if q:
                self.start(self.song, q)
        elif k in ENTER and self.res and not self.state:
            res = self.res[self.cur]
            had = app.lyrics.has(lib.path(self.song))
            write_lyrics(lib.folder, lib.path(self.song), result_text(res))
            app.lyrics_panel.reload(self.song)
            app.go("queue")
            app.say((_("Lyrics for '{song}' replaced ({artist}). Press l to see them.",
                       song=lib.name(self.song), artist=res.get("artistName")) if had else
                     _("Lyrics for '{song}' saved ({artist}). Press l to see them.",
                       song=lib.name(self.song), artist=res.get("artistName"))))


class SyncView(View):
    """t: syncing the playing song's lyrics by hand, pressing Enter when each line starts."""
    mode, tab = "sync", "queue"
    help, footer = HELP["sync"], FOOTER["sync"]

    def __init__(self, app):
        super().__init__(app)
        self.sync = None

    def start(self):
        pl, lib, app = self.pl, self.lib, self.app
        if pl.stopped:
            return app.say(_("Play the song before syncing its lyrics."))
        idx = pl.current()
        lines = [l for l in (read_lyrics(lib.folder, lib.path(idx)) or []) if l.strip()]
        lines = [LRC_TAG.sub("", l).strip() for l in lines]
        lines = [l for l in lines if l and not re.match(r"^\[[a-z]+:.*\]$", l, re.I)]
        if not lines:
            app.say(_("The playing song has no saved lyrics — use b to search or L to write them."))
            return
        if app.lyrics.synced(lib.path(idx)):
            ans = app.prompt(_("These lyrics are already synced. Sync them again by hand? (y/n): "))
            if not is_yes(ans):
                return
        self.sync = {"song": idx, "lines": lines, "times": []}
        pl.seek(0, absolute=True)
        pl.set_paused(False)
        app.go(self.mode)
        app.say(_("The song went back to the start. Press Enter when each line begins."))

    def tick(self):
        return 80  # follows the music

    def draw(self, y, x, h, w):
        self.app.views["queue"].draw(y, x, h, w)

    def side_width(self, w):
        return max(34, min(w // 2, w - 44))

    def draw_side(self, y, x, h, w):
        sy, s, P = self.sync, self.s, self.P
        done = len(sy["times"])
        s.box(y, x, h, w, _("Syncing · {done}/{n} lines", done=done, n=len(sy["lines"])))
        ih = h - 2
        start = max(0, min(done - ih // 2, len(sy["lines"]) - ih))
        for r in range(ih):
            i = start + r
            if i >= len(sy["lines"]):
                break
            if i < done:
                stamp, attr = fmt(sy["times"][i]).rjust(5) + "  ", s.col(P["green"])
            elif i == done:
                stamp, attr = "  ▶    ", s.col(P["white"], P["selbg"], bold=True)
            else:
                stamp, attr = "       ", s.col(P["dim"])
            s.put(y + 1 + r, x + 2, fit(stamp + sy["lines"][i], w - 4), attr)

    def key(self, k):
        sy, pl, app = self.sync, self.pl, self.app
        if pl.current() != sy["song"]:
            app.go("queue")
            app.say(_("The song changed — syncing cancelled."))
            return
        if k == 27:
            app.go("queue")
            app.say(_("Syncing cancelled (the lyrics stayed as they were)."))
        elif k in ENTER:
            t = pl.time
            if sy["times"] and t < sy["times"][-1]:
                t = sy["times"][-1] + 0.1  # keeps the order if you went back in the song
            sy["times"].append(t)
            if len(sy["times"]) == len(sy["lines"]):
                text = "\n".join(f"[{int(t // 60):02d}:{t % 60:05.2f}]{line}"
                                 for t, line in zip(sy["times"], sy["lines"]))
                write_lyrics(self.lib.folder, self.lib.path(sy["song"]), text)
                app.lyrics_panel.reload(sy["song"])
                app.lyrics_panel.shown = True
                app.go("queue")
                app.say(_("Lyrics for '{song}' synced and saved — now they follow the music.",
                          song=self.lib.name(sy["song"])))
        elif k in (curses.KEY_BACKSPACE, 127, 8):
            if sy["times"]:
                back = sy["times"].pop()
                prev = sy["times"][-1] if sy["times"] else 0
                pl.seek(max(prev, back - 3), absolute=True)  # goes back a bit to mark again
        elif k == ord(" "):
            pl.toggle_pause()
        elif k == curses.KEY_RIGHT:
            pl.seek(5)
        elif k == curses.KEY_LEFT:
            pl.seek(-5)
