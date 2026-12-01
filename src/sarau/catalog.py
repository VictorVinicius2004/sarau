"""The library: the songs of the music folder, their artist/album/name, the playlists, and what is derived from
them (artists, albums, "No album", "Songs without a playlist", sorted song lists).

The Catalog doesn't play anything and doesn't know about the queue or the screen. Everything derived is
computed once and kept until something changes: every change goes through a method here (or calls
changed()), which bumps `version` and drops the derived data. Before, the screen recomputed the artists
and albums (normalizing every song's names) many times per frame.

Songs are numbered by their position in `songs` (the index never changes while sarau is open; a deleted
song keeps its number and goes into `deleted`)."""

import os
import time

from .config import STATE_DIR
from .i18n import _
from .library import find_songs, load_state, move_to_trash, safe_filename, save_state
from .lyrics import lyrics_path
from .meta import forget_meta, norm, probe_later
from .stats import Stats

ALL = _("All songs")
NO_ALBUM = ("", "")  # key of the "No album" entry: songs without an artist or album
NO_ALBUM_NAME = _("No album")
UNLISTED = ("unlisted", "")  # automatic list of the songs that aren't in any playlist
UNLISTED_NAME = _("Songs without a playlist")
LOOSE_SORTS = ["artist", "mtime", "plays"]  # orders of the "No album" list: by artist, newest file first, most played
LOOSE_SORT_LABELS = {"artist": _("by artist"), "mtime": _("newest first"), "plays": _("most played first")}
# the same orders the other way around (O key)
LOOSE_SORT_REV_LABELS = {"artist": _("by artist (Z-A)"), "mtime": _("oldest first"), "plays": _("least played first")}
SAVE_LATER = 5.0  # seconds a deferred save waits (identifying 1000 songs used to rewrite the state 1000 times)


class Catalog:
    def __init__(self, folder, songs, stats=None):
        self.folder = folder
        self.songs = songs                      # path of each song (index = song number)
        self.manual, self.lists, self.meta = load_state(folder, songs)
        self.deleted = set()                    # songs deleted in this session (they went to the trash)
        self.stats = stats or Stats()           # for "most played first"
        self.notices = []                       # messages for the interface (renames that failed…)
        self.loose_sort, self.loose_rev = LOOSE_SORTS[0], False  # order of "No album" (the Player keeps it saved)
        self.version = 0                        # changes whenever anything in the library changes
        self._cache, self._cache_ver = {}, 0
        self._mtimes = {}
        self.dirty_since = None                 # a deferred save is pending since then
        self._known = None                      # see known_artists

    # ================= changes =================
    def changed(self, save=True):
        """Something in the library changed: derived data is recomputed when next asked for.
        save=True writes the state now; "later" groups many changes into one write (see flush)."""
        self.version += 1
        if save == "later":
            if self.dirty_since is None:
                self.dirty_since = time.monotonic()
        elif save:
            self.save()

    def save(self):
        self.dirty_since = None
        try:
            save_state(self.folder, self.songs, self.manual, self.lists, self.meta)
        except OSError:
            pass

    def flush(self, force=False):
        """Writes a deferred save once it has waited long enough (or now, with force)."""
        if self.dirty_since is not None and (force or time.monotonic() - self.dirty_since > SAVE_LATER):
            self.save()

    def _memo(self, key, compute):
        if self._cache_ver != self.version:
            self._cache, self._cache_ver = {}, self.version
        if key not in self._cache:
            self._cache[key] = compute()
        return self._cache[key]

    # ================= one song =================
    def path(self, idx):
        return self.songs[idx]

    def rel(self, idx):
        return os.path.relpath(self.songs[idx], self.folder)

    def file_stem(self, idx):
        return os.path.splitext(os.path.basename(self.songs[idx]))[0]

    def name(self, idx):
        """Song name (without artist/album, which are in the file name)."""
        title = (self.meta.get(idx) or {}).get("title")
        if title:
            return title
        parts = self.file_stem(idx).split(" - ")  # "Artist - Album - Song" -> "Song"
        return " - ".join(parts[2:]) if len(parts) >= 3 else self.file_stem(idx)

    def artist(self, idx):
        return (self.meta.get(idx) or {}).get("artist")

    def album(self, idx):
        return (self.meta.get(idx) or {}).get("album")

    def mtime(self, idx):
        """When the file was last modified (cached: the "newest first" orders read it for every song)."""
        path = self.songs[idx]
        if path not in self._mtimes:
            try:
                self._mtimes[path] = os.path.getmtime(path)
            except OSError:
                self._mtimes[path] = 0.0
        return self._mtimes[path]

    def keys(self, idx):
        """(normalized artist, normalized album) of the song, computed once per library version."""
        cache = self._memo("keys", dict)
        k = cache.get(idx)
        if k is None:
            k = cache[idx] = (norm(self.artist(idx)), norm(self.album(idx)))
        return k

    def song_key(self, idx, kind):
        """Which artist ("artist"), album ("album") or "unlisted" entry the song belongs to."""
        if kind == "unlisted":
            return None if self.in_playlist(idx) else ""
        a, b = self.keys(idx)
        if kind == "artist":
            return a or None
        return (a, b) if a and b else NO_ALBUM

    def stats_key(self, idx):
        """The song's key in the listening stats (by artist, album and name, not by file)."""
        cache = self._memo("stats_keys", dict)
        k = cache.get(idx)
        if k is None:
            k = cache[idx] = Stats.key(self.name(idx), self.artist(idx), self.album(idx))
        return k

    def search_text(self, idx):
        """Normalized name, artist, album and file name of the song, for the filters (/)."""
        cache = self._memo("search", dict)
        t = cache.get(idx)
        if t is None:
            t = cache[idx] = "\n".join((norm(self.name(idx)), norm(self.artist(idx)), norm(self.album(idx)),
                                        norm(self.file_stem(idx))))
        return t

    def matches(self, idx, f):
        """f (already normalized) is in the song's name, artist, album or file name."""
        return f in self.search_text(idx)

    def wanted_filename(self, idx):
        """'Artist - Album - Song.mp3' (or 'Artist - Song.mp3' without an album)."""
        m = self.meta.get(idx) or {}
        if not m.get("artist"):
            return None
        parts = [m["artist"], m.get("album"), self.name(idx)]
        ext = os.path.splitext(self.songs[idx])[1]
        return " - ".join(safe_filename(p) for p in parts if p) + ext

    # ================= playlists =================
    def listed(self):
        """Every song that is in some playlist."""
        return self._memo("listed", lambda: set().union(*self.lists.values()) if self.lists else set())

    def in_playlist(self, idx):
        return idx in self.listed()

    def other_lists(self, idx, name):
        """The other playlists (besides name) that have the song idx."""
        return [p for p, lst in self.lists.items() if p != name and idx in lst]

    def playlist_names(self):
        return self._memo("names", lambda: sorted(self.lists, key=str.lower))

    def save_playlist(self, name, members):
        """Creates or updates a playlist; keeps the order of the songs that were already in it.
        Returns (old songs, new songs)."""
        old = self.lists.get(name, [])
        kept = [i for i in old if i in members]
        new = sorted(members - set(kept))
        self.lists[name] = kept + new
        self.changed()
        return old, new

    def add_to_playlist(self, name, idx):
        lst = self.lists.setdefault(name, [])
        if idx in lst:
            return False
        lst.append(idx)
        self.changed()
        return True

    def insert_in_playlist(self, name, idx, after=(), before=()):
        """Puts the song in the playlist (created if needed) right after the last of after that is in it
        (or before the first of before), so it keeps the order of an imported list. Returns False if it was
        already there."""
        lst = self.lists.setdefault(name, [])
        if idx in lst:
            return False
        at = next((lst.index(i) + 1 for i in reversed(after) if i in lst), None)
        if at is None:
            at = next((lst.index(i) for i in before if i in lst), len(lst))
        lst.insert(at, idx)
        self.changed()
        return True

    def remove_from_playlist(self, name, idx):
        self.lists[name].remove(idx)
        self.changed()

    def set_playlist_order(self, name, order):
        self.lists[name] = order
        self.changed()

    def set_manual_order(self, order):
        self.manual = order
        self.changed()

    def rename_playlist(self, old, new):
        self.lists = {(new if k == old else k): v for k, v in self.lists.items()}
        self.changed()

    def delete_playlist(self, name):
        del self.lists[name]
        self.changed()

    # ================= artists and albums =================
    def bands(self):
        """Artists: most songs first; ties in alphabetical order."""
        def compute():
            groups = {}
            for i in self.manual:
                k = self.song_key(i, "artist")
                if k:
                    g = groups.setdefault(k, {"key": k, "name": self.artist(i), "count": 0})
                    g["count"] += 1
            return sorted(groups.values(), key=lambda g: (-g["count"], g["name"].lower()))
        return self._memo("bands", compute)

    def albums(self):
        """Albums: most songs first; ties by artist, year and name."""
        def compute():
            groups = {}
            for i in self.manual:
                k = self.song_key(i, "album")
                if k != NO_ALBUM:
                    m = self.meta[i]
                    g = groups.setdefault(k, {"key": k, "name": m["album"], "artist": m["artist"],
                                              "year": m.get("year"), "count": 0})
                    g["count"] += 1
                    g["year"] = g["year"] or m.get("year")
            return sorted(groups.values(), key=lambda g: (-g["count"], g["artist"].lower(), g["year"] or "9999",
                                                          g["name"].lower()))
        return self._memo("albums", compute)

    def band_index(self):
        return self._memo("band_index", lambda: {g["key"]: g for g in self.bands()})

    def album_index(self):
        return self._memo("album_index", lambda: {g["key"]: g for g in self.albums()})

    def albums_of(self, artist_key):
        """How many albums the artist has."""
        def compute():
            count = {}
            for a, _b in self.album_index():
                count[a] = count.get(a, 0) + 1
            return count
        return self._memo("albums_of", compute).get(artist_key, 0)

    def loose(self):
        """The "No album" entry: songs without an artist or album, so they don't get forgotten (None if there
        are none)."""
        def compute():
            n = sum(1 for i in self.manual if self.song_key(i, "album") == NO_ALBUM)
            return {"key": NO_ALBUM, "name": NO_ALBUM_NAME, "artist": "", "year": None, "count": n} if n else None
        return self._memo("loose", compute)

    def unlisted(self):
        """The "Songs without a playlist" entry (None if every song is in some playlist, or there are no
        playlists yet — then it would be the same as all songs)."""
        if not self.lists:
            return None
        n = len(self._view_songs(UNLISTED))
        return {"key": UNLISTED[1], "name": UNLISTED_NAME, "count": n} if n else None

    def group(self, view):
        kind, key = view
        if kind == "unlisted":
            return self.unlisted()
        if kind == "album" and key == NO_ALBUM:
            return self.loose()
        return (self.band_index() if kind == "artist" else self.album_index()).get(key)

    def loose_label(self):
        return (LOOSE_SORT_REV_LABELS if self.loose_rev else LOOSE_SORT_LABELS)[self.loose_sort]

    def view_songs(self, view):
        """Songs of an artist/album (by album year and track number on the disc), of "No album" (in its
        chosen order) or of "Songs without a playlist". A new list: the caller may change it."""
        return list(self._view_songs(view))

    def _view_songs(self, view):
        kind, key = view
        if kind == "album" and key == NO_ALBUM:  # its order depends on the stats and the files' dates
            return self._loose_songs()
        return self._memo(("view", view), lambda: self._compute_view(kind, key))

    def _compute_view(self, kind, key):
        if kind == "unlisted":  # in the order of all songs
            listed = self.listed()
            return [i for i in self.manual if i not in listed]
        members = [i for i in self.manual if self.song_key(i, kind) == key]
        # album date = the earliest among its songs (some may have only the year, others the full date)
        first = {}
        for i in members:
            m = self.meta.get(i) or {}
            d, k = m.get("date") or m.get("year") or "9999", self.keys(i)[1]
            first[k] = min(first.get(k, d), d)

        def order(i):
            m = self.meta.get(i) or {}
            b = self.keys(i)[1]
            return (first[b], b, m.get("track") or 999)
        return sorted(members, key=order)

    def _loose_songs(self):
        members = self._memo("loose_members", lambda: [i for i in self.manual
                                                       if self.song_key(i, "album") == NO_ALBUM])
        how, rev = self.loose_sort, self.loose_rev
        if how == "mtime":  # the file modified (downloaded) most recently first
            return sorted(members, key=self.mtime, reverse=not rev)
        if how == "plays":
            out = self.most_played(members)
            return out[::-1] if rev else out

        def by_artist():  # by artist (the ones without one always last), then by name
            has = sorted((i for i in members if self.artist(i)), key=lambda i: (self.keys(i)[0], self.name(i).lower()))
            if rev:  # artists Z-A, each one's songs still A-Z (sorting stays stable with reverse)
                has = sorted(has, key=lambda i: self.keys(i)[0], reverse=True)
            return has + sorted((i for i in members if not self.artist(i)), key=lambda i: self.name(i).lower())
        return self._memo(("loose_artist", rev), by_artist)

    # ================= whole library =================
    def most_played(self, songs):
        """The songs from the most to the least played (all time; ties by time listened, then by name)."""
        tot = self.stats.song_totals()

        def key(i):
            plays, secs = tot.get(self.stats_key(i), (0, 0.0))
            return (-plays, -secs, self.name(i).lower())
        return sorted(songs, key=key)

    def library(self, by="name", reverse=False):
        """All songs (except the deleted ones): by name (A-Z), by artist, by album, by date (the file
        modified most recently first) or most played first. By artist and by album, an album's songs stay
        in disc order; those without artist/album go at the end. reverse turns the order around (Z-A,
        oldest first, least played first...), but an album's songs keep the disc order and those without
        artist/album stay at the end. A new list: the caller may change it."""
        if by == "plays":  # follows the stats, which change while a song plays
            out = self.most_played(self.manual)
            return out[::-1] if reverse else out
        return list(self._memo(("library", by, reverse), lambda: self._library(by, reverse)))

    def _library(self, by, reverse):
        out = self._sorted(by)
        if not reverse:
            return out
        if by not in ("artist", "album"):
            return out[::-1]
        pos = 0 if by == "artist" else 1
        group = lambda i: self.keys(i)[pos]
        # sorting with reverse=True stays stable: inside each artist/album the order above is kept
        return sorted((i for i in out if group(i)), key=group, reverse=True) + [i for i in out if not group(i)]

    def _sorted(self, by):
        if by == "name":
            return sorted(self.manual, key=lambda i: self.name(i).lower())
        if by == "date":
            return sorted(self.manual, key=lambda i: (-self.mtime(i), self.name(i).lower()))
        first = {}  # each album's date = the earliest among its songs
        for i in self.manual:
            m = self.meta.get(i) or {}
            k = self.keys(i)
            d = m.get("date") or m.get("year") or "9999"
            first[k] = min(first.get(k, d), d)

        def key(i):
            m = self.meta.get(i) or {}
            a, b = self.keys(i)
            disc = (m.get("track") or 999, self.name(i).lower())
            if by == "artist":  # artist, then their albums from oldest to newest
                return (not a, a, not b, first[(a, b)], b) + disc
            return (not b, b, a) + disc
        return sorted(self.manual, key=key)

    def known_artists(self):
        """{normalized artist: spelling} of the songs identified automatically, so the identification
        writes an artist the same way every time. Kept up to date song by song while identifying (rebuilding
        it for each song made identifying n songs cost n² name normalizations)."""
        if self._known is None:
            self._known = {}
            for m in self.meta.values():
                self._learn(m)
        return self._known

    def _learn(self, m):
        if m.get("artist") and m.get("album") and m.get("src") == "auto":
            self._known[norm(m["artist"])] = m["artist"]

    def owned(self):
        """(normalized artist, normalized name) of everything in the library, so it isn't downloaded again."""
        def compute():
            out = set()
            for i in self.manual:
                artist = self.artist(i) or (self.file_stem(i).split(" - ") + [""])[0]
                out.add((norm(artist), norm(self.name(i))))
            return out
        return self._memo("owned", compute)

    # ================= songs: adding, deleting, renaming =================
    def add_song(self, path):
        """A new (downloaded) song. Returns its number."""
        self.songs.append(path)
        idx = len(self.songs) - 1
        self.manual.append(idx)
        self.changed()
        probe_later(path)  # duration for the 'Time' column (otherwise it only showed up after reopening)
        return idx

    def delete_song(self, idx, delete_lyrics=False):
        """Sends the file (and, if asked, the lyrics) to the trash and removes the song from every playlist.
        Returns (lyrics note, emptied playlists); raises OSError if the file could not be deleted."""
        move_to_trash(self.songs[idx])
        note = ""
        lyr = lyrics_path(self.folder, self.songs[idx])
        if delete_lyrics and os.path.exists(lyr):
            try:
                move_to_trash(lyr)
                note = _(" The lyrics went to the trash too.")
            except OSError as e:
                note = _(" (The lyrics could not be deleted: {err})", err=e)
        self.deleted.add(idx)
        self.manual.remove(idx)
        emptied = []
        for pname, lst in list(self.lists.items()):
            if idx in lst:
                lst[:] = [x for x in lst if x != idx]
                if not lst:  # the playlist became empty
                    del self.lists[pname]
                    emptied.append(pname)
        self.meta.pop(idx, None)
        self.changed()
        return note, emptied

    def set_meta(self, idx, artist, album, title=None):
        """Artist, album and name edited by hand (kept even when identifying again)."""
        old = self.meta.get(idx) or {}
        title = title or self.name(idx)
        same_album = norm(old.get("album")) == norm(album) and norm(old.get("artist")) == norm(artist)
        self.meta[idx] = {"artist": artist, "album": album,
                          "year": old.get("year") if same_album else None,
                          "date": old.get("date") if same_album else None,
                          "track": old.get("track") if same_album else None, "src": "manual",
                          "title": title}
        self.changed()
        self.rename_file(idx)

    def set_identified(self, idx, info, title):
        """What the identification found (doesn't overwrite manual edits). Saved a bit later."""
        if idx in self.deleted:
            return
        if (self.meta.get(idx) or {}).get("src") != "manual":
            self.meta[idx] = dict(info or {"src": "none"}, title=title)
            if self._known is not None:
                self._learn(self.meta[idx])
        self.changed(save="later")
        self.rename_file(idx, save="later")

    def rename_file(self, idx, save=True):
        """Renames the file to the format with artist and album; takes the lyrics along."""
        m = self.meta.get(idx)
        if m is None or idx in self.deleted:
            return
        m.setdefault("title", self.name(idx))  # keeps the name before changing the file
        want = self.wanted_filename(idx)
        old = self.songs[idx]
        if not want or os.path.basename(old) == want:
            return
        stem, ext = os.path.splitext(want)
        new, n = os.path.join(os.path.dirname(old), want), 2
        while os.path.exists(new):
            new = os.path.join(os.path.dirname(old), f"{stem} ({n}){ext}")
            n += 1
        try:
            os.rename(old, new)
        except OSError as e:
            self.notices.append(_("Could not rename '{name}': {err}", name=os.path.basename(old), err=e))
            return
        old_lyr, new_lyr = lyrics_path(self.folder, old), lyrics_path(self.folder, new)
        if os.path.exists(old_lyr):
            os.makedirs(os.path.dirname(new_lyr), exist_ok=True)
            os.replace(old_lyr, new_lyr)
        self.songs[idx] = new
        self._mtimes.pop(old, None)
        forget_meta(old)
        probe_later(new)  # the queue's 'Time' column reads the duration from the cache, by file name
        try:  # log so it can be undone
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(os.path.join(STATE_DIR, "renames.log"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{old}\t{new}\n")
        except OSError:
            pass
        self.changed(save)

    def rename_all(self):
        for i in range(len(self.songs)):
            self.rename_file(i, save="later")
        self.flush(force=True)

    def reload(self):
        """Reads the folder and the saved state again (a backup was restored while sarau is open).
        The songs already loaded keep their numbers; the new ones go at the end. Returns (new paths, songs
        that are gone)."""
        known = set(self.songs)
        new = [p for p in find_songs(self.folder) if p not in known]
        self.songs.extend(new)
        manual, lists, meta = load_state(self.folder, self.songs)
        gone = self.deleted | {i for i, p in enumerate(self.songs) if not os.path.exists(p)}
        self.manual = [i for i in manual if i not in gone]
        self.lists = {k: v for k, v in ((k, [i for i in v if i not in gone]) for k, v in lists.items()) if v}
        self.meta = {i: m for i, m in meta.items() if i not in gone}
        self._mtimes.clear()
        self._known = None
        self.changed()
        for p in new:
            probe_later(p)
        return new, gone
