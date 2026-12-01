"""Player: what is playing, the queue and where each queue stopped.

The library (songs, artist/album, playlists) is the Catalog in `lib`; mpv is driven through audio.Mpv;
identifying artists/albums online is the Identifier. The Player ties them together: when the library
changes, it keeps the queue that's playing consistent."""

import random
import sys
import threading
import time

from .audio import Mpv, NullMpv
from .catalog import ALL, Catalog, LOOSE_SORTS, NO_ALBUM, UNLISTED, UNLISTED_NAME
from .i18n import _
from .identify import Identifier
from .library import load_session, save_session
from .meta import norm
from .stats import MAX_STEP, Stats

RESTART_AT = 1.0  # going back to before this second of the song counts as playing it again
SESSION_EVERY = 15.0  # seconds between saves of where each queue stopped

REPEAT_MODES = ["off", "queue", "track"]  # internal (saved) values; the text on screen is REPEAT_LABELS
REPEAT_LABELS = [_("off"), _("queue"), _("song")]


class Player:
    def __init__(self, folder, songs, shuffle, playlist=None, artist=None, album=None, headless=False, idle=False):
        self.folder = folder
        self.lock = threading.RLock()
        self.notices = []       # messages for the interface to show
        self.stats = Stats()    # time listened and most listened
        self.lib = Catalog(folder, songs, self.stats)
        self.lib.notices = self.notices
        self.session = load_session(folder)  # each queue's order and where it stopped
        self.lib.loose_sort, self.lib.loose_rev = self._loose_from_session()
        self.identifier = Identifier(self.lib, self.lock, self._identified, self.notices.append)
        self.active = playlist if playlist in self.lib.lists else None  # your active playlist (None = none)
        self.view = None        # ("artist", key) or ("album", key) when playing an artist/album
        self.view_cache = {}    # order of each artist/album in this session
        if not headless:
            self.lib.rename_all()  # songs already identified get the artist and album in the file name
        if artist or album:
            self.view = self._find_view("artist" if artist else "album", artist or album)
        self.order = list(self.base())  # current queue: indices into lib.songs
        # songs added to the queue (a key, on the Playlists/Artists/Albums tabs) that aren't part of what's
        # playing: they only live in the queue and never change a playlist
        self.added = []
        self.pos = 0
        self.cursor = 0
        self.shuffle = False
        self.repeat = 1                 # starts repeating the queue
        self.paused = False
        self.time = 0.0
        self.time_wall = time.monotonic()
        self.duration = 0.0
        self.volume = 100
        self.finished = False
        self.stopped = False    # opened without playing anything (until a song or playlist is chosen)
        self.resume_at = None   # position to seek to once the resumed song loads
        self.session_at = time.monotonic()
        self.mpv = NullMpv() if headless else Mpv(self.on_event)
        if headless:
            return
        for n, prop in enumerate(("time-pos", "duration", "pause", "volume"), 1):
            self.mpv.cmd("observe_property", n, prop)
        # picks up where it stopped (paused): the last queue, or the one asked for with -f/-b/-l.
        # -a asks for a new shuffle, so it starts over.
        if not shuffle and (self.resume_last() if idle else self.resume(play=False)):
            if self.session.get("repeat") in range(len(REPEAT_MODES)):
                self.repeat = self.session["repeat"]
            if isinstance(self.session.get("volume"), int):
                self.mpv.cmd("set_property", "volume", self.session["volume"])
        else:
            if shuffle:  # on start, shuffles the whole queue (including the first song)
                random.shuffle(self.order)
                self.shuffle = True
            if idle or not self.order:
                self.stopped = True
            else:
                self.play_pos(0)
        todo = [i for i in range(len(songs)) if i not in self.lib.meta]
        if todo:  # new songs: identify artist/album in the background
            self.start_identify(todo)

    def _find_view(self, kind, text):
        """-b/-l: the artist/album whose name best matches text (exits if there's none)."""
        groups = self.lib.bands() if kind == "artist" else self.lib.albums()
        want = norm(text)
        hits = [g for g in groups if want in norm(g["name"])]
        # prefers an exact name, then one that starts with the text, then one that contains it
        hits.sort(key=lambda g: (norm(g["name"]) != want, not norm(g["name"]).startswith(want)))
        if not hits:
            sys.exit((_("Artist '{text}' not found", text=text) if kind == "artist" else
                      _("Album '{text}' not found", text=text))
                     + _(" (have the songs been identified? open sarau once without options)."))
        return (kind, hits[0]["key"])

    # --- mpv events ---
    def on_event(self, ev):
        with self.lock:
            name = ev.get("event")
            if name == "property-change":
                v = ev.get("data")
                p = ev.get("name")
                if p == "time-pos":
                    if self.resume_at is not None:  # resumed song still loading: keep showing where it stopped
                        return
                    v = v or 0.0
                    if v < RESTART_AT and self.time - v > MAX_STEP:  # went back to the start: a new play
                        self.stats.new_play()
                    self.count_listened(v - self.time)
                    self.time = v
                    self.time_wall = time.monotonic()
                elif p == "duration":
                    self.duration = v or 0.0
                elif p == "pause":
                    self.paused = bool(v)
                elif p == "volume" and v is not None:
                    self.volume = int(round(v))
            elif name == "file-loaded" and self.resume_at is not None:
                self.mpv.cmd("seek", self.resume_at, "absolute")
                self.resume_at = None
            elif name == "end-file" and ev.get("reason") in ("eof", "error"):
                self.advance(auto=True)
            if (ev.get("name") == "pause" or time.monotonic() - self.session_at > SESSION_EVERY) \
                    and not self.stopped:
                self.save_session()
            self.lib.flush()  # a deferred save of the library, once it has waited enough

    def count_listened(self, step):
        """The position moved step seconds: adds it to the stats (jumps with seek don't count)."""
        cur = self.current()
        if self.paused or self.stopped or self.finished or cur is None or not 0 < step <= MAX_STEP:
            return
        lib = self.lib
        self.stats.add(step, lib.name(cur), lib.artist(cur), lib.album(cur), self.duration, key=lib.stats_key(cur))

    # --- playback ---
    def current(self):
        """Song at the current queue position (None with an empty queue)."""
        return self.order[self.pos] if 0 <= self.pos < len(self.order) else None

    def stop(self):
        """Empty queue (no songs in the folder, or the last one was deleted): nothing playing."""
        self.pos = self.cursor = 0
        self.stopped, self.finished = True, False
        self.time = self.duration = 0.0
        self.mpv.cmd("stop")

    def play_pos(self, pos):
        with self.lock:
            if not self.order:
                return self.stop()
            self.pos = pos
            self.finished = self.stopped = False
            self.time = self.duration = 0.0
            self.time_wall = time.monotonic()
            self.resume_at = None
            self.stats.new_play()
            self.mpv.cmd("loadfile", self.lib.path(self.current()), "replace")
            self.mpv.cmd("set_property", "pause", False)

    def load_paused(self, pos, at):
        """Loads the song at queue position pos, paused at second 'at' (to continue where it stopped)."""
        with self.lock:
            self.pos = self.cursor = pos
            self.finished = self.stopped = False
            self.time, self.duration, self.paused = at, 0.0, True
            self.time_wall = time.monotonic()
            self.resume_at = at if at > 0 else None
            self.stats.new_play()
            self.mpv.cmd("set_property", "pause", True)
            self.mpv.cmd("loadfile", self.lib.path(self.current()), "replace")

    def toggle_pause(self):
        """Space: pause/resume; if nothing has played yet, plays the song selected in the queue."""
        with self.lock:
            if self.stopped:
                return self.play_pos(self.cursor if 0 <= self.cursor < len(self.order) else 0)
            self.mpv.cmd("cycle", "pause")

    def set_paused(self, paused):
        if not self.stopped:
            self.mpv.cmd("set_property", "pause", bool(paused))

    def play(self):
        """Play (media keys): starts the queue if nothing is playing, resumes if paused."""
        if self.stopped or self.finished:
            self.play_pos(self.pos if self.finished else (self.cursor if 0 <= self.cursor < len(self.order) else 0))
        elif self.paused:
            self.set_paused(False)

    def seek(self, secs, absolute=False):
        self.mpv.cmd("seek", secs, "absolute" if absolute else "relative")

    def seek_percent(self, pct):
        self.mpv.cmd("seek", max(0, min(100, pct)), "absolute-percent")

    def change_volume(self, delta):
        self.mpv.cmd("add", "volume", delta)

    def set_volume(self, percent):
        self.mpv.cmd("set_property", "volume", percent)

    def cycle_repeat(self):
        self.repeat = (self.repeat + 1) % len(REPEAT_MODES)

    def repeat_mode(self):
        return REPEAT_MODES[self.repeat]

    def advance(self, auto=False):
        with self.lock:
            if self.stopped:
                return self.play_pos(self.pos)
            if auto and REPEAT_MODES[self.repeat] == "track":
                return self.play_pos(self.pos)
            nxt = self.pos + 1
            if nxt >= len(self.order):
                if REPEAT_MODES[self.repeat] == "off" and auto:
                    self.finished = True
                    return
                if self.shuffle:  # new shuffled round
                    random.shuffle(self.order)
                nxt = 0
            self.play_pos(nxt)

    def position(self):
        """Precise current position: between one mpv update and the next, adds the time that has passed."""
        if self.paused or self.finished or self.stopped or not self.duration:
            return self.time
        return self.time + min(1.0, time.monotonic() - self.time_wall)

    def previous(self):
        with self.lock:
            if not self.order:
                return
            if self.stopped:
                return self.play_pos(self.pos)
            if self.time > 3:
                self.seek(0, absolute=True)
            else:
                self.play_pos((self.pos - 1) % len(self.order))

    # --- queue order ---
    def base(self):
        """Order of the active playlist, of the artist/album, or of all songs."""
        if self.view == UNLISTED:  # follows the playlists as they change, keeping this session's order
            fresh = self.lib.view_songs(UNLISTED)
            inside = set(fresh)
            kept = [i for i in self.view_cache.get(UNLISTED, []) if i in inside]
            had = set(kept)
            self.view_cache[UNLISTED] = kept + [i for i in fresh if i not in had]
            return self.view_cache[UNLISTED]
        if self.view:
            if self.view not in self.view_cache:
                self.view_cache[self.view] = self.lib.view_songs(self.view)
            return self.view_cache[self.view]
        return self.lib.manual if self.active is None else self.lib.lists[self.active]

    def set_base(self, order):
        if self.view:  # artist/album order only lasts for this session
            self.view_cache[self.view] = order
        elif self.active is None:
            self.lib.set_manual_order(order)
        else:
            self.lib.set_playlist_order(self.active, order)

    def toggle_shuffle(self):
        with self.lock:
            if not self.order:
                self.shuffle = not self.shuffle
                return
            cur = self.current()
            cur_cursor = self.order[self.cursor]
            if not self.shuffle:
                rest = [i for i in self.order if i != cur]
                random.shuffle(rest)
                self.order = [cur] + rest
                self.shuffle = True
            else:
                self.order = self.plain_order()
                self.shuffle = False
            self.pos = self.order.index(cur)
            self.cursor = self.pos if self.shuffle else self.order.index(cur_cursor)

    def sort_queue(self, by="name"):
        """Reorders the queue (saved, like K/J): by="name" (A-Z), "plays" (most played first) or
        "reverse" (the current order the other way around: Z-A, least played first...)."""
        with self.lock:
            if not self.order:
                return
            cur = self.current()
            base = self.base()
            if by == "plays":
                new = self.lib.most_played(base)
            elif by == "reverse":
                new = base[::-1]
            else:
                new = sorted(base, key=lambda i: self.lib.name(i).lower())
            self.set_base(new)
            self.order = self.plain_order()
            self.shuffle = False
            self.pos = self.order.index(cur)
            self.cursor = self.pos

    def move(self, delta):
        with self.lock:
            a, b = self.cursor, self.cursor + delta
            if not 0 <= b < len(self.order):
                return
            self.order[a], self.order[b] = self.order[b], self.order[a]
            if self.pos == a:
                self.pos = b
            elif self.pos == b:
                self.pos = a
            self.cursor = b
            if not self.shuffle:  # in normal mode, moving changes the saved order (of the playlist's own songs)
                added = set(self.added)
                self.set_base([i for i in self.order if i not in added])
                self.added = [i for i in self.order if i in added]

    def sync_unlisted(self):
        """Playing "Songs without a playlist" and a playlist changed: the songs that joined a playlist leave
        the queue (the one playing stays, as a song only added to it, so playback isn't cut), the ones the
        user added to the queue stay, and the ones that left every playlist join the queue."""
        if self.view != UNLISTED:
            return
        base = self.base()
        inside = set(base)
        cur = self.current()
        cur_cursor = self.order[self.cursor] if 0 <= self.cursor < len(self.order) else None
        extra = set(self.added)
        self.order = [i for i in self.order if i in inside or i in extra or i == cur]
        self.added = [i for i in self.order if i not in inside]
        queued = set(self.order)
        self.order += [i for i in base if i not in queued]
        if cur is not None:
            self.pos = self.order.index(cur)
        if cur_cursor in self.order:
            self.cursor = self.order.index(cur_cursor)
        else:
            self.cursor = max(0, min(self.cursor, len(self.order) - 1))

    def plain_order(self):
        """The queue without shuffle: what's playing, then the songs added to the queue."""
        base = list(self.base())
        inside = set(base)
        self.added = [i for i in self.added if i not in inside and i not in self.lib.deleted]
        return base + self.added

    def add_to_queue(self, songs):
        """Adds songs (of a playlist, an artist, an album…) to the end of the queue, without changing any
        playlist; the ones already in the queue are skipped. Returns how many were added."""
        with self.lock:
            queued = set(self.order)
            new = []
            for i in songs:
                if i not in queued and i not in self.lib.deleted:
                    queued.add(i)
                    new.append(i)
            self.order += new
            self.added += new
            if new and self.finished:  # the queue had ended: the new songs play next
                self.play_pos(len(self.order) - len(new))
            return len(new)

    def drop_from_queue(self, qpos):
        """Takes the song at queue position qpos out of the queue (only the queue)."""
        idx = self.order.pop(qpos)
        if idx in self.added:
            self.added.remove(idx)
        self.cursor = max(0, min(self.cursor, len(self.order) - 1))
        if qpos < self.pos:
            self.pos -= 1
        elif not self.order:
            self.stop()
        elif qpos == self.pos:
            if self.stopped:  # nothing playing: just adjust the position, without starting playback
                self.pos %= len(self.order)
            else:
                self.play_pos(self.pos % len(self.order))
        return idx

    # --- saving ---
    def save(self):
        """Writes the library state (order, playlists, artist/album of each song)."""
        with self.lock:
            self.lib.save()

    def queue_key(self):
        """Name of the current queue in the session file."""
        if self.view:
            kind, key = self.view
            return kind + ":" + ("\t".join(key) if kind == "album" else key)
        return "playlist:" + self.active if self.active is not None else "all"

    def remember(self):
        """Notes the current queue's order and position in memory (save_session writes it to disk)."""
        with self.lock:
            cur = self.current()
            if self.stopped or cur is None:
                return
            if self.finished:  # reached the end: next time it starts from the beginning
                cur, at = self.order[0], 0.0
            else:
                at = round(self.position(), 1)
            rel = self.lib.rel
            key = self.queue_key()
            self.session["queues"][key] = {
                "active": self.active, "view": list(self.view) if self.view else None,
                "order": [rel(i) for i in self.order], "song": rel(cur),
                "time": at, "shuffle": self.shuffle, "added": [rel(i) for i in self.added]}
            self.session.update(last=key, repeat=self.repeat, volume=self.volume)

    def save_session(self):
        with self.lock:
            self.remember()
            self.session_at = time.monotonic()
            try:
                save_session(self.folder, self.session)
            except OSError:
                pass

    def close(self):
        """Closing sarau: everything that is only in memory goes to disk, and mpv quits."""
        self.save_session()
        self.lib.flush(force=True)
        self.mpv.close()
        self.stats.save()

    def resume(self, play=False):
        """Puts back the current queue's saved order and song, at the second where it stopped.
        play=False leaves it paused. Returns False when this queue has nothing saved."""
        with self.lock:
            entry = self.session["queues"].get(self.queue_key())
            if not isinstance(entry, dict):
                return False
            lib = self.lib
            rel = {lib.rel(i): i for i in range(len(lib.songs)) if i not in lib.deleted}
            base = list(self.base())
            inside = set(base)
            added = list(dict.fromkeys(rel[r] for r in entry.get("added") or [] if rel.get(r) is not None
                                       and rel[r] not in inside))
            if self.view == UNLISTED:  # a song kept (as added) only because it was playing when it joined a
                # playlist leaves "Songs without a playlist" from the next time on
                added = [i for i in added if not lib.in_playlist(i)]
            members = inside | set(added)
            saved = [rel[r] for r in entry.get("order", []) if rel.get(r) in members]
            if entry.get("shuffle"):  # songs that joined the queue since then go at the end
                kept = set(saved)
                order = saved + [i for i in base + added if i not in kept]
            elif self.view:  # artist/album: its order (moved with J/K) only lasts while sarau is open
                kept = set(saved)
                in_view = [i for i in saved if i in inside]
                self.view_cache[self.view] = in_view + [i for i in base if i not in kept]
                order = saved + [i for i in base + added if i not in kept]
            else:
                order = base + added
            self.added = added
            if not order:
                return False
            self.order = list(order)
            self.shuffle = bool(entry.get("shuffle"))
            song = rel.get(entry.get("song"))
            if song in self.order:
                pos, at = self.order.index(song), float(entry.get("time") or 0)
            else:  # the song left the queue (deleted or removed from the playlist): starts from the top
                pos, at = 0, 0.0
            self.load_paused(pos, at)
            if play:
                self.set_paused(False)
            return True

    def resume_last(self):
        """On opening sarau: the queue that was playing last time, paused where it stopped."""
        entry = self.session["queues"].get(self.session.get("last"))
        if not isinstance(entry, dict):
            return False
        view = entry.get("view")
        if view:
            view = (view[0], tuple(view[1]) if view[0] == "album" else view[1])
            if self.lib.group(view) is None:  # artist/album no longer in the library
                return False
            self.active, self.view = None, view
        elif entry.get("active") is not None:
            if entry["active"] not in self.lib.lists:
                return False
            self.active, self.view = entry["active"], None
        if self.resume():
            return True
        self.active, self.view, self.added = None, None, []
        self.order = list(self.base())
        return False

    def switch(self, name, view=None):
        """Plays one of your playlists (name), an artist/album (view) or all songs (both None).
        A queue that was already played continues where it stopped."""
        with self.lock:
            self.remember()
            self.active, self.view = (None, view) if view else (name, None)
            if self.resume(play=True):
                return
            self.added = []
            self.order = list(self.base())
            if self.shuffle:
                random.shuffle(self.order)
            self.cursor = 0
            self.play_pos(0)

    # --- playlists (the library changes; the queue follows) ---
    def save_playlist(self, name, members):
        """Creates or updates a playlist; keeps the order of the songs that were already in it.
        Doesn't start playing it: if it's the one playing, the queue just gains/loses those songs."""
        with self.lock:
            old, new = self.lib.save_playlist(name, members)
            self.sync_unlisted()
            if self.active != name or self.view:
                return
            # edited the playlist that's playing: keeps the queue (and the current song), new songs at the end
            cur = self.current()
            gone = set(old) - members
            queued = set(self.order)
            self.order = [i for i in self.order if i not in gone] + [i for i in new if i not in queued]
            self.added = [i for i in self.added if i not in members]  # added songs that joined the playlist
            if cur in self.order:
                self.pos = self.order.index(cur)
                self.cursor = min(self.cursor, len(self.order) - 1)
            else:  # the current song left the playlist
                self.cursor = 0
                if not self.stopped:
                    self.play_pos(min(self.pos, len(self.order) - 1))

    def add_to_playlist(self, name, idx):
        with self.lock:
            if not self.lib.add_to_playlist(name, idx):
                return False
            if self.active == name and not self.view:
                self.into_active(idx)
            self.sync_unlisted()
            return True

    def insert_in_playlist(self, name, idx, after=(), before=()):
        """Puts the song in the playlist keeping the order of an imported list (see Catalog.insert_in_playlist).
        Returns False if it was already there."""
        with self.lock:
            if not self.lib.insert_in_playlist(name, idx, after, before):
                return False
            if self.active == name and not self.view:
                self.into_active(idx)
            self.sync_unlisted()
            return True

    def into_active(self, idx):
        """A song joined the playlist that's playing: it goes into the queue (if it was only added to the
        queue, it now belongs to the playlist)."""
        if idx in self.added:
            self.added.remove(idx)
        elif idx not in self.order:
            self.order.append(idx)

    def remove_from_active(self, qpos):
        """Removes the song at queue position qpos from the active playlist. Returns a message."""
        with self.lock:
            name = self.lib.name
            if 0 <= qpos < len(self.order) and self.order[qpos] in self.added:
                idx = self.drop_from_queue(qpos)
                return _("'{song}' removed from the queue (no playlist changed).", song=name(idx))
            if self.view == UNLISTED:
                return _("“{name}” is automatic — a song leaves it when it joins a playlist (f, then e).",
                         name=UNLISTED_NAME)
            if self.view:
                return _("Artists and albums are automatic — to change them, edit the song with i.")
            if self.active is None:
                return _("In '{all}', x does nothing — to delete the file from the computer use Del.", all=ALL)
            if len(self.order) == 1:
                return _("It's the last song in the playlist — to delete the playlist use f and then d.")
            idx = self.order[qpos]
            self.lib.remove_from_playlist(self.active, idx)
            self.drop_from_queue(qpos)
            return _("'{song}' removed from the playlist '{pl}' (the file stays on the computer).",
                     song=name(idx), pl=self.active)

    def rename_playlist(self, old, new):
        with self.lock:
            self.lib.rename_playlist(old, new)
            if self.active == old:
                self.active = new
            q = self.session["queues"]
            if "playlist:" + old in q:  # where it stopped goes along with the new name
                q["playlist:" + new] = dict(q.pop("playlist:" + old), active=new)
            if self.session.get("last") == "playlist:" + old:
                self.session["last"] = "playlist:" + new

    def delete_playlist(self, name):
        with self.lock:
            self.lib.delete_playlist(name)
            if self.active == name:
                self.switch(None)
            self.sync_unlisted()
            self.session["queues"].pop("playlist:" + name, None)

    # --- songs ---
    def delete_song(self, idx, delete_lyrics=False):
        """Sends the file (and, if asked, the lyrics) to the trash and removes the song from everything. Returns a message."""
        with self.lock:
            name = self.lib.name(idx)
            try:
                lyr_note, emptied = self.lib.delete_song(idx, delete_lyrics)
            except OSError as e:
                return _("Could not delete '{name}': {err}", name=name, err=e)
            for lst in self.view_cache.values():
                lst[:] = [x for x in lst if x != idx]
            for pname in emptied:
                self.session["queues"].pop("playlist:" + pname, None)
            self.sync_unlisted()  # songs of a playlist that became empty may have no playlist now
            # removes it from the queue that's playing
            if self.active in emptied or (self.view and not self.base()):
                self.switch(None)
            elif idx in self.order:
                self.drop_from_queue(self.order.index(idx))
            self.cursor = max(0, min(self.cursor, len(self.order) - 1))
            msg = _("'{name}' went to the trash (it can be restored from the file manager).", name=name) + lyr_note
            if emptied:
                msg += _(" Empty playlist deleted: {names}.", names=", ".join(emptied))
            return msg

    def set_meta(self, idx, artist, album, title=None):
        with self.lock:
            self.lib.set_meta(idx, artist, album, title)
            self.forget_other_views()
            self.queue_if_in_view(idx)

    def add_song(self, path, hint=None):
        """Adds a new (downloaded) song to the library and identifies its artist/album."""
        with self.lock:
            idx = self.lib.add_song(path)
            if self.view is None and self.active is None:  # playing all songs: it goes straight into the queue
                self.order.append(idx)
            if hint:
                self.identifier.hints[idx] = hint
        self.start_identify([idx])
        return idx

    def reload(self):
        """Reads the folder and the saved state again (a backup was restored while sarau is open)."""
        with self.lock:
            _new, gone = self.lib.reload()
            self.session = load_session(self.folder)
            self.lib.loose_sort, self.lib.loose_rev = self._loose_from_session()
            if self.active is not None and self.active not in self.lib.lists:
                self.lib.lists[self.active] = [i for i in self.order if i not in gone]
                self.lib.changed(save=False)
            self.added = [i for i in self.added if i not in gone]
            if self.view is None:  # playing all songs or a playlist: its new songs go into the queue
                queued = set(self.order)
                self.order += [i for i in self.base() if i not in queued]
                inside = set(self.base())
                self.added = [i for i in self.added if i not in inside]
            self.sync_unlisted()
            self.forget_other_views()
        todo = [i for i in self.lib.manual if i not in self.lib.meta]
        if todo:
            self.start_identify(todo)

    def _identified(self, idx):
        """A song got its artist/album online (called by the Identifier, with the lock held)."""
        self.forget_other_views()
        self.queue_if_in_view(idx)

    def forget_other_views(self):
        """Artist/album orders kept for this session are rebuilt (the songs' artist/album changed), except the
        one playing, which keeps its order."""
        for k in list(self.view_cache):
            if k != self.view:
                del self.view_cache[k]

    # --- what's playing, artist and album ---
    def label(self):
        """Name of what's playing: playlist, artist, album or all."""
        if self.view:
            g = self.lib.group(self.view)
            if not g:
                return ALL
            if self.view == UNLISTED:
                return UNLISTED_NAME
            if self.view[0] == "artist":
                return _("Artist: {name}", name=g["name"])
            if self.view[1] == NO_ALBUM:
                return _("Songs without an album")
            return _("Album: {name} — {artist}", name=g["name"], artist=g["artist"])
        return _("Playlist: {name}", name=self.active) if self.active else ALL

    def _loose_from_session(self):
        mode = self.session.get("loose_sort")
        return (mode if mode in LOOSE_SORTS else LOOSE_SORTS[0]), bool(self.session.get("loose_rev"))

    def toggle_loose_sort(self, reverse=False):
        """o on "No album": switches between by artist, by modification date and most played; O turns the
        order around (both saved for next time). If it's what's playing, the queue is reordered too,
        keeping the current song (unless shuffled). Returns the label of the new order."""
        with self.lock:
            lib = self.lib
            if reverse:
                lib.loose_rev = not lib.loose_rev
            else:
                lib.loose_sort = LOOSE_SORTS[(LOOSE_SORTS.index(lib.loose_sort) + 1) % len(LOOSE_SORTS)]
            self.session.update(loose_sort=lib.loose_sort, loose_rev=lib.loose_rev)
            view = ("album", NO_ALBUM)
            self.view_cache.pop(view, None)
            if self.view == view and not self.shuffle:
                cur, songs = self.current(), lib.view_songs(view)
                self.view_cache[view] = songs
                inside = set(songs)
                self.order = songs + [i for i in self.order if i not in inside]  # added songs stay at the end
                if cur in self.order:
                    self.pos = self.cursor = self.order.index(cur)
            self.save_session()
            return lib.loose_label()

    def queue_if_in_view(self, idx):
        """A song that now belongs to the artist/album playing (just downloaded and identified, or edited
        with i) goes to the end of the queue."""
        if not self.view or idx in self.lib.deleted:
            return
        if self.lib.song_key(idx, self.view[0]) != self.view[1]:
            return
        if idx in self.added:
            self.added.remove(idx)
        elif idx in self.order:
            return
        else:
            self.order.append(idx)
        cache = self.view_cache.get(self.view)
        if cache is not None and idx not in cache:
            cache.append(idx)

    # --- identifying artist/album online ---
    @property
    def ident(self):
        """Progress of the identification (None when idle)."""
        return self.identifier.state

    def start_identify(self, todo):
        self.identifier.start(todo)

    def cancel_identify(self):
        self.identifier.cancel()


def fmt(t):
    t = int(t or 0)
    return f"{t // 60}:{t % 60:02d}"
