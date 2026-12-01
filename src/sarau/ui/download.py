"""The Download tab: searching YouTube (y, /), pasting a song or playlist link, and downloading a whole
album found on MusicBrainz (A). The downloading itself is downloads.Downloads."""

import re
import shutil
import subprocess
import threading

from ..catalog import ALL
from ..i18n import _, _n, is_yes
from ..library import install_hint
from ..meta import norm
from ..musicbrainz import album_search, album_tracks
from ..player import fmt
from ..transfer import owned_songs
from ..youtube import chan_norm, is_playlist_link, yt_official, yt_playlist, yt_search, yt_song_name, YtDlpError
from .screen import fit
from .texts import FOOTER, HELP
from .view import ENTER, SimpleList


def downloads_panel(view, y, x, h, w):
    """The right panel of both download screens: what is downloading, queued and done."""
    s, P, d = view.s, view.P, view.app.downloads
    s.box(y, x, h, w, _("Downloads"), focus=False)
    lines = []
    cur = d.cur
    if cur:
        lines.append(("⇩ ", cur["name"], f"  {d.pct}", P["acc"]))
    for it in list(d.queue):
        lines.append(("· ", it["name"], "  " + _("queued"), P["dim"]))
    for ok, name in reversed(d.done[-12:]):
        lines.append(("✔ " if ok else "✘ ", name, "" if ok else "  " + _("error"), P["green"] if ok else P["red"]))
    if not lines:
        s.center(y + h // 2, x + 1, w - 2, _("nothing downloaded yet"), s.col(P["faint"]))
    for n, (icon, name, extra, c) in enumerate(lines[:h - 2]):
        s.put(y + 1 + n, x + 2, icon, s.col(c, bold=True))
        s.put(y + 1 + n, x + 4, fit(name, w - 8 - len(extra)) + extra, s.col(P["text"]), maxw=w - 6)


def has_ytdlp(view):
    if shutil.which("yt-dlp"):
        return True
    view.say(_("yt-dlp was not found. Install it with: {hint}", hint=install_hint("yt-dlp")))
    return False


class YoutubeView(SimpleList):
    mode = tab = "youtube"
    in_tabs = True
    help, footer = HELP["youtube"], FOOTER["youtube"]

    def __init__(self, app):
        super().__init__(app)
        self.query, self.res, self.state = "", [], ""
        app.downloads.on_retry_search = self.retry

    def count(self):
        return len(self.res)

    def side_width(self, w):
        return max(34, w * 2 // 5) if w >= 90 else 0

    def draw_side(self, y, x, h, w):
        downloads_panel(self, y, x, h, w)

    def retry(self, query):
        """yt-dlp was updated: the search that failed runs again (if it's still the one on screen)."""
        if self.app.mode == self.mode and self.query == query:
            self.search(query)

    def search(self, query=None):
        if not has_ytdlp(self):
            return
        app = self.app
        if query is None:
            query = app.prompt(_("Search YouTube (artist and song, or paste a link; Esc cancels): "))
            if not query:
                return
        if re.match(r"https?://", query) and is_playlist_link(query):  # a whole playlist: all its songs
            self.playlist_link(query)
            return
        if re.match(r"https?://", query):  # direct link: download without searching
            app.downloads.enqueue({"id": query, "url": query, "name": _("song from the link"), "title": None,
                                   "channel": None})
            return
        self.query, self.res, self.cur = query, [], 0
        self.state = _("Searching YouTube…")
        app.go(self.mode)

        def work():
            try:
                res, err = yt_search(query), ""
            except YtDlpError as e:
                res, err = [], _("Search error: {err}", err=e)
                app.downloads.failed(str(e), query=query)
            except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                res, err = [], _("Search error: {err}", err=e)
            if not res and not err:
                err = _("Nothing found. Press / to try another text.")
            if self.query == query:
                self.res, self.cur, self.state = res, 0, err
        threading.Thread(target=work, daemon=True).start()

    def draw(self, y, x, h, w):
        s, P = self.s, self.P
        s.box(y, x, h, w, _("Download") + (f" · “{self.query}”" if self.query else ""),
              right=_n("{n} result", "{n} results", len(self.res)) if self.res else "")
        if not self.query:
            s.center(y + h // 2 - 1, x + 1, w - 2, _("Search for a song to download"), s.col(P["white"], bold=True))
            s.center(y + h // 2 + 1, x + 1, w - 2, _("press / and type the artist and song (or paste a link)"),
                     s.col(P["dim"]))
            s.center(y + h // 2 + 2, x + 1, w - 2, _("or A to download a whole album"), s.col(P["dim"]))
            return
        if self.state:
            s.center(y + h // 2, x + 1, w - 2, self.state, s.col(P["dim"]))
            return
        iw = w - 4
        tw = max(10, iw - 40)
        d = self.app.downloads

        def row(n):
            e = self.res[n]
            official = yt_official(e, self.query)
            return [(" ★ " if n == 0 else "   ", P["yel"], True),
                    (fit(e.get("title"), tw) + "  ", P["white"], n == 0),
                    (fit(e.get("channel") or "?", 20) + " ", P["dim"], False),
                    (fmt(e.get("duration")).rjust(5) + "  ", P["faint"], False),
                    ("oficial " if official else "        ", P["green"], True),
                    ("⇩" if d.has(e["id"]) else " ", P["acc"], True)]
        s.draw_rows(y + 1, x + 2, h - 2, iw, len(self.res), row, self.cur, self.mode)

    def key(self, k):
        app = self.app
        if k in (27, ord("f")):
            app.go("queue")
        elif k == ord("y") or (k == ord("/") and not self.query):
            self.search()
        elif k == ord("A"):
            app.views["album"].find()
        elif self.move(k):
            pass
        elif k == ord("/"):
            q = app.prompt(_("Search YouTube (Esc cancels): "), self.query)
            if q:
                self.search(q)
        elif k in ENTER and self.res and not self.state:
            e = self.res[self.cur]
            name = yt_song_name(e.get("title"), e.get("channel") or "", self.query)
            app.downloads.enqueue({"id": e["id"], "url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                                   "name": name, "title": e.get("title"), "channel": e.get("channel"),
                                   "query": self.query, "official": yt_official(e, self.query)})

    # --- downloading a whole YouTube / YouTube Music playlist ---
    def playlist_link(self, url):
        """Reads the playlist (without downloading) and asks, on the bottom line, whether to download it."""
        app = self.app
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
                owned = owned_songs(self.lib)
            for s in songs:
                s["name"] = yt_song_name(s["title"], s["channel"])
                s["idx"] = owned.get((norm(s["channel"]), norm(s["name"]))) if s["channel"] else None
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
            app.ask(question, lambda: self.playlist_download(title, songs))
        threading.Thread(target=work, daemon=True).start()

    def playlist_download(self, title, songs):
        """Downloads the songs you don't have; if you give a name, they all (the ones you already had too)
        go into that sarau playlist, in the YouTube order."""
        pl, app = self.pl, self.app
        todo = [s for s in songs if s["idx"] is None]
        while True:
            name = app.prompt(_("Make a sarau playlist with them? Name (Enter confirms, erase it or Esc for no "
                                "playlist): "), title)
            if name != ALL:
                break
            self.say(_("'{all}' can't be used as a playlist name.", all=ALL))
        if not name and not todo:
            self.say(_("Ok, nothing to do."))
            return
        exists = bool(name) and name in self.lib.lists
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
                          name=name, n=len(self.lib.lists.get(name, [])))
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
            if not app.downloads.enqueue(item, quiet=True):  # already in the download queue
                fail(None)
        where = (_(" — they go into the playlist “{name}” as they download", name=name) if name and not exists else
                 _(" — the missing ones go into the playlist “{name}” as they download", name=name) if name else "")
        if todo:
            self.say(_n("{n} song from “{title}” joined the download queue", "{n} songs from “{title}” joined the "
                        "download queue", len(todo), title=title) + where + ".")
        else:
            self.say(_("Playlist “{name}” saved ({n} songs).", name=name, n=len(self.lib.lists.get(name, []))))


class AlbumView(SimpleList):
    """A: finds an album on MusicBrainz and downloads the songs of it you don't have."""
    mode, tab = "album", "youtube"
    help, footer = HELP["album"], FOOTER["album"]

    def __init__(self, app):
        super().__init__(app)
        # search, its state, the albums found, the open album (with its tracks) and the album list's cursor
        self.query, self.state, self.res, self.pick, self.back = "", "", [], None, 0

    def count(self):
        return len(self.pick.get("tracks") or []) if self.pick else len(self.res)

    def side_width(self, w):
        return max(34, w * 2 // 5) if w >= 90 else 0

    def draw_side(self, y, x, h, w):
        downloads_panel(self, y, x, h, w)

    def find(self, query=None):
        if not has_ytdlp(self):
            return
        app = self.app
        if query is None:
            query = app.prompt(_("Download album — type the artist and the album name (Esc cancels): "),
                               self.query if app.mode == self.mode else "")
            if not query:
                return
        app.go(self.mode)
        self.query, self.res, self.cur, self.pick = query, [], 0, None
        self.state = _("Looking for the album on MusicBrainz…")

        def work():
            try:
                res, err = album_search(query), ""
            except (OSError, ValueError) as e:
                res, err = [], _("Search error: {err}", err=e)
            if not res and not err:
                err = _("No album found. Press / and try with the artist and the album name.")
            if self.query == query and self.pick is None:
                self.res, self.cur, self.state = res, 0, err
        threading.Thread(target=work, daemon=True).start()

    def open(self, cand):
        a = self.pick = dict(cand, tracks=None)
        self.back, self.cur = self.cur, 0
        self.state = _("Getting the album's songs…")

        def work():
            try:
                tracks, err = album_tracks(a["rgid"], a["album"]), ""
            except (OSError, ValueError) as e:
                tracks, err = [], _("Error getting the songs: {err}", err=e)
            if not tracks and not err:
                err = _("MusicBrainz doesn't have this album's song list. Esc goes back.")
            if self.pick is a:
                a["tracks"], self.state = tracks, err
        threading.Thread(target=work, daemon=True).start()

    def status(self, a, t):
        """'have' (already in the library), 'queued', 'downloading' or None (missing)."""
        key = (norm(a["artist"]), norm(t["title"]))
        if key in self.lib.owned():
            return "have"
        d = self.app.downloads
        if (d.cur or {}).get("akey") == key:
            return "downloading"
        return "queued" if any(x.get("akey") == key for x in list(d.queue)) else None

    def draw(self, y, x, h, w):
        s, P, a = self.s, self.P, self.pick
        if a:
            tracks = a.get("tracks") or []
            have = sum(1 for t in tracks if self.status(a, t) == "have")
            s.box(y, x, h, w, f"{a['credit']} · {a['album']}" + (f" ({a['year']})" if a.get("year") else ""),
                  right=_("{have} of {n} already downloaded", have=have, n=len(tracks)) if tracks else "")
        else:
            s.box(y, x, h, w, _("Download album · “{q}”", q=self.query),
                  right=_n("{n} album", "{n} albums", len(self.res)) if self.res else "")
        if self.state:
            s.center(y + h // 2, x + 1, w - 2, self.state, s.col(P["dim"]))
            return
        iw = w - 4
        if a:
            def row(n):
                t = a["tracks"][n]
                st = self.status(a, t)
                mark = {"have": ("✔ " + _("have it"), P["green"]),
                        "queued": ("⇩ " + _("queued"), P["acc"]),
                        "downloading": ("⇩ " + _("downloading"), P["acc"])}.get(st, ("", P["dim"]))
                return [(f" {t['pos']:>2}. ", P["faint"], False),
                        (fit(t["title"], max(10, iw - 24)) + "  ", P["dim"] if st else P["white"], not st),
                        (fmt(t["dur"]).rjust(5) + "  " if t["dur"] else "       ", P["faint"], False),
                        (mark[0], mark[1], True)]
            n = len(a["tracks"])
        else:
            def row(n):
                r = self.res[n]
                info = " · ".join(v for v in (r["credit"], r["year"], r["kind"]) if v)
                return [(" ★ " if n == 0 else "   ", P["yel"], True),
                        (fit(r["album"], max(10, (iw - 6) // 2)) + "  ", P["white"], n == 0),
                        (info, P["dim"], False)]
            n = len(self.res)
        s.draw_rows(y + 1, x + 2, h - 2, iw, n, row, self.cur, self.mode)

    def download(self):
        a, app = self.pick, self.app
        todo = [t for t in a["tracks"] if self.status(a, t) is None]
        have = sum(1 for t in a["tracks"] if self.status(a, t) == "have")
        if not todo:
            self.say(_("Nothing to download: all songs on this album are already downloaded or queued."))
            return
        skip = _(" ({n} you already have are left out)", n=have) if have else ""
        ans = app.prompt(_n("Download {n} song from “{album}”{skip}? (y/n): ",
                            "Download {n} songs from “{album}”{skip}? (y/n): ",
                            len(todo), album=a["album"], skip=skip))
        if not is_yes(ans):
            return
        for t in todo:
            app.downloads.enqueue({"id": f"mb:{a['rgid']}:{t['pos']}", "url": None, "name": t["title"],
                                   "search": f"{a['artist']} {t['title']}", "dur": t["dur"], "mbtitle": t["title"],
                                   "akey": (norm(a["artist"]), norm(t["title"])), "title": None, "channel": None,
                                   "meta": {"artist": a["artist"], "album": a["album"], "year": a.get("year"),
                                            "date": a.get("date"), "track": t["pos"], "rgid": a["rgid"],
                                            "src": "auto"}},
                                  quiet=True)
        self.say(_n("{n} song from “{album}” joined the download queue{skip}.",
                    "{n} songs from “{album}” joined the download queue{skip}.", len(todo), album=a["album"], skip=skip))

    def key(self, k):
        if k in (27, ord("f")):
            if self.pick:  # back to the album list
                self.pick, self.cur, self.state = None, self.back, ""
            else:
                self.app.go("youtube")
        elif k in (ord("/"), ord("A")):
            self.find()
        elif self.move(k):
            pass
        elif k in ENTER and not self.state:
            if self.pick:
                self.download()
            elif self.res:
                self.open(self.res[self.cur])
