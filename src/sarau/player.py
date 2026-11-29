"""Player: mpv, the queue and the spectrum."""

import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

try:  # for the bars that follow the music (optional)
    import numpy as np
except ImportError:
    np = None

from .config import STATE_DIR
from .i18n import _, _n
from .library import find_songs, load_session, load_state, move_to_trash, safe_filename, save_session, save_state
from .meta import _meta_cache, norm, song_meta
from .lyrics import lyrics_path
from .musicbrainz import identify
from .stats import MAX_STEP, Stats

SESSION_EVERY = 15.0  # seconds between saves of where each queue stopped


REPEAT_MODES = ["off", "queue", "track"]  # internal (saved) values; the text on screen is REPEAT_LABELS
REPEAT_LABELS = [_("off"), _("queue"), _("song")]
ALL = _("All songs")
NO_ALBUM = ("", "")  # key of the "No album" entry: songs without an artist or album
NO_ALBUM_NAME = _("No album")
UNLISTED = ("unlisted", "")  # automatic list of the songs that aren't in any playlist
UNLISTED_NAME = _("Songs without a playlist")
LOOSE_SORTS = ["artist", "mtime", "plays"]  # orders of the "No album" list: by artist, newest file first, most played
LOOSE_SORT_LABELS = {"artist": _("by artist"), "mtime": _("newest first"), "plays": _("most played first")}
# the same orders the other way around (O key)
LOOSE_SORT_REV_LABELS = {"artist": _("by artist (Z-A)"), "mtime": _("oldest first"), "plays": _("least played first")}


class Spectrum:
    """Analyzer bars: ffmpeg reads the song's audio (mono, reduced quality) and, for each
    instant, the FFT splits the intensity from bass to treble. Doesn't depend on the audio output."""
    RATE, WIN = 11025, 1024

    def __init__(self):
        self.path, self.pcm, self.top = None, None, -10.0
        self.win = np.hanning(self.WIN).astype(np.float32)
        self.norm = 2 / self.win.sum()
        self.freqs = np.fft.rfftfreq(self.WIN, 1 / self.RATE)
        self.layouts = {}

    def load(self, path):
        """Starts reading the song in the background (once per song)."""
        if path != self.path:
            self.path, self.pcm = path, None
            threading.Thread(target=self.decode, args=(path,), daemon=True).start()

    def decode(self, path):
        try:
            raw = subprocess.run(["ffmpeg", "-v", "quiet", "-i", path, "-ac", "1", "-ar", str(self.RATE),
                                  "-f", "s16le", "-"], capture_output=True, timeout=120).stdout
        except (OSError, subprocess.TimeoutExpired):
            return
        pcm = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
        if len(pcm) < self.WIN * 4:
            return
        # automatic sensitivity: the top of the bars is this song's loud volume
        sample = [self.levels(pcm, t, 16) for t in np.linspace(self.WIN, len(pcm) - self.WIN, 120).astype(int)]
        top = float(np.percentile(sample, 97)) + 2
        if self.path == path:
            self.pcm, self.top = pcm, top

    def layout(self, n):
        """Frequency bands spaced the way the ear perceives them (40 Hz to 5 kHz)."""
        if n not in self.layouts:
            edges = np.geomspace(40, 5000, n + 1)
            idx = []
            for a, b in zip(edges, edges[1:]):
                i = max(1, int(np.searchsorted(self.freqs, a)))
                idx.append((i, max(i + 1, int(np.searchsorted(self.freqs, b)))))
            tilt = 3 * np.log2(np.sqrt(edges[:-1] * edges[1:]) / 200)  # treble has less energy
            self.layouts[n] = (idx, tilt)
        return self.layouts[n]

    def levels(self, pcm, start, n):
        idx, tilt = self.layout(n)
        mag = np.abs(np.fft.rfft(pcm[start:start + self.WIN] * self.win)) * self.norm
        return 20 * np.log10(np.array([mag[a:b].max() for a, b in idx]) + 1e-9) + tilt

    def bands(self, t, n):
        """Height of each bar (0 to 1) at instant t, or None if the song hasn't been read yet."""
        pcm = self.pcm
        if pcm is None:
            return None
        start = int(t * self.RATE) - self.WIN // 2
        if start < 0 or start + self.WIN > len(pcm):
            return np.zeros(n)
        v = np.clip((self.levels(pcm, start, n) - (self.top - 30)) / 30, 0, 1)
        return v * v  # curve: average sound sits in the middle and only the peaks reach the top


class Mpv:
    def __init__(self, on_event):
        self.dir = tempfile.mkdtemp(prefix="sarau-")
        self.path = os.path.join(self.dir, "mpv.sock")
        self.proc = subprocess.Popen(
            ["mpv", "--idle=yes", "--no-video", "--no-terminal", "--load-scripts=no",
             "--input-ipc-server=" + self.path],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _try in range(100):
            if os.path.exists(self.path):
                break
            time.sleep(0.05)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(self.path)
        self.wlock = threading.Lock()
        self.on_event = on_event
        threading.Thread(target=self._reader, daemon=True).start()

    def cmd(self, *args):
        data = json.dumps({"command": list(args)}) + "\n"
        with self.wlock:
            try:
                self.sock.sendall(data.encode())
            except OSError:
                pass

    def _reader(self):
        buf = b""
        while True:
            try:
                chunk = self.sock.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    self.on_event(json.loads(line))
                except ValueError:
                    pass

    def close(self):
        self.cmd("quit")
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


class NullMpv:
    """Stands in for mpv when sarau runs without playing anything (--export / --import)."""
    def cmd(self, *args):
        pass

    def close(self):
        pass


def probe_later(path):
    """Reads the song's tags and duration (ffprobe) in the background, leaving them in the cache."""
    threading.Thread(target=song_meta, args=(path,), daemon=True).start()


class Player:
    def __init__(self, folder, songs, shuffle, playlist=None, artist=None, album=None, headless=False, idle=False):
        self.folder = folder
        self.songs = songs
        self.manual, self.lists, self.meta = load_state(folder, songs)
        self.active = playlist if playlist in self.lists else None  # your active playlist (None = none)
        self.view = None        # ("artist", key) or ("album", key) when playing an artist/album
        self.view_cache = {}    # order of each artist/album in this session
        self.ident = None       # progress of the artist/album identification
        self.notices = []       # messages for the interface to show
        self.hints = {}         # YouTube hints (artist/album) for downloaded songs
        self.deleted = set()    # songs deleted in this session (they went to the trash)
        self.meta_ver = 0       # changes whenever any song's artist/album/name changes
        self.lock = threading.RLock()
        if not headless:
            self.rename_all()  # songs already identified get the artist and album in the file name
        if artist or album:
            kind, text = ("artist", artist) if artist else ("album", album)
            groups = self.bands() if kind == "artist" else self.albums()
            want = norm(text)
            hits = [g for g in groups if want in norm(g["name"])]
            # prefers an exact name, then one that starts with the text, then one that contains it
            hits.sort(key=lambda g: (norm(g["name"]) != want, not norm(g["name"]).startswith(want)))
            match = hits[0] if hits else None
            if not match:
                sys.exit((_("Artist '{text}' not found", text=text) if artist else
                          _("Album '{text}' not found", text=text))
                         + _(" (have the songs been identified? open sarau once without options)."))
            self.view = (kind, match["key"])
        self.order = list(self.base())  # current queue: indices into self.songs
        # songs added to the queue (a key, on the Playlists/Artists/Albums tabs) that aren't part of what's
        # playing: they only live in the queue and never change a playlist
        self.added = []
        self.pos = 0
        self.cursor = 0
        self.shuffle = False
        self.repeat = 1                 # starts repeating the queue
        self.paused = False
        self.time = 0.0
        self.duration = 0.0
        self.volume = 100
        self.finished = False
        self.stopped = False    # opened without playing anything (until a song or playlist is chosen)
        self.stats = Stats()    # time listened and most listened
        self.resume_at = None   # position to seek to once the resumed song loads
        self.session = load_session(folder)  # each queue's order and where it stopped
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
        todo = [i for i in range(len(songs)) if i not in self.meta]
        if todo:  # new songs: identify artist/album in the background
            self.start_identify(todo)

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
                    self.count_listened((v or 0.0) - self.time)
                    self.time = v or 0.0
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

    def count_listened(self, step):
        """The position moved step seconds: adds it to the stats (jumps with seek don't count)."""
        cur = self.current()
        if self.paused or self.stopped or self.finished or cur is None or not 0 < step <= MAX_STEP:
            return
        self.stats.add(step, self.name(cur), self.artist(cur), self.album(cur), self.duration)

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
            self.mpv.cmd("loadfile", self.songs[self.current()], "replace")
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
            self.mpv.cmd("loadfile", self.songs[self.current()], "replace")

    def toggle_pause(self):
        """Space: pause/resume; if nothing has played yet, plays the song selected in the queue."""
        with self.lock:
            if self.stopped:
                return self.play_pos(self.cursor if 0 <= self.cursor < len(self.order) else 0)
            self.mpv.cmd("cycle", "pause")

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
        return self.time + min(1.0, time.monotonic() - getattr(self, "time_wall", time.monotonic()))

    def previous(self):
        with self.lock:
            if not self.order:
                return
            if self.stopped:
                return self.play_pos(self.pos)
            if self.time > 3:
                self.mpv.cmd("seek", 0, "absolute")
            else:
                self.play_pos((self.pos - 1) % len(self.order))

    # --- queue order ---
    def base(self):
        """Order of the active playlist, of the artist/album, or of all songs."""
        if self.view == UNLISTED:  # follows the playlists as they change, keeping this session's order
            fresh = self.view_songs(UNLISTED)
            inside = set(fresh)
            kept = [i for i in self.view_cache.get(UNLISTED, []) if i in inside]
            had = set(kept)
            self.view_cache[UNLISTED] = kept + [i for i in fresh if i not in had]
            return self.view_cache[UNLISTED]
        if self.view:
            if self.view not in self.view_cache:
                self.view_cache[self.view] = self.view_songs(self.view)
            return self.view_cache[self.view]
        return self.manual if self.active is None else self.lists[self.active]

    def set_base(self, order):
        if self.view:  # artist/album order only lasts for this session
            self.view_cache[self.view] = order
            return
        if self.active is None:
            self.manual = order
        else:
            self.lists[self.active] = order
        self.save()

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

    def most_played(self, songs):
        """The songs from the most to the least played (all time; ties by time listened, then by name)."""
        tot = self.stats.song_totals()

        def key(i):
            plays, secs = tot.get(Stats.key(self.name(i), self.artist(i), self.album(i)), (0, 0.0))
            return (-plays, -secs, self.name(i).lower())
        return sorted(songs, key=key)

    def sort_queue(self, by="name"):
        """Reorders the queue (saved, like K/J): by="name" (A-Z), "plays" (most played first) or
        "reverse" (the current order the other way around: Z-A, least played first...)."""
        with self.lock:
            if not self.order:
                return
            cur = self.current()
            base = self.base()
            if by == "plays":
                new = self.most_played(base)
            elif by == "reverse":
                new = base[::-1]
            else:
                new = sorted(base, key=lambda i: self.name(i).lower())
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
        self.added = [i for i in self.added if i not in inside and i not in self.deleted]
        return base + self.added

    def add_to_queue(self, songs):
        """Adds songs (of a playlist, an artist, an album…) to the end of the queue, without changing any
        playlist; the ones already in the queue are skipped. Returns how many were added."""
        with self.lock:
            queued = set(self.order)
            new = []
            for i in songs:
                if i not in queued and i not in self.deleted:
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

    # --- playlists ---
    def save(self):
        with self.lock:
            try:
                save_state(self.folder, self.songs, self.manual, self.lists, self.meta)
            except OSError:
                pass

    # --- saved session: each queue's order and where it stopped ---
    def queue_key(self):
        """Name of the current queue in the session file."""
        if self.view:
            kind, key = self.view
            return kind + ":" + ("\t".join(key) if kind == "album" else key)
        return "playlist:" + self.active if self.active is not None else "all"

    def rel(self, idx):
        return os.path.relpath(self.songs[idx], self.folder)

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
            key = self.queue_key()
            self.session["queues"][key] = {
                "active": self.active, "view": list(self.view) if self.view else None,
                "order": [self.rel(i) for i in self.order], "song": self.rel(cur),
                "time": at, "shuffle": self.shuffle, "added": [self.rel(i) for i in self.added]}
            self.session.update(last=key, repeat=self.repeat, volume=self.volume)

    def save_session(self):
        with self.lock:
            self.remember()
            self.session_at = time.monotonic()
            try:
                save_session(self.folder, self.session)
            except OSError:
                pass

    def resume(self, play=False):
        """Puts back the current queue's saved order and song, at the second where it stopped.
        play=False leaves it paused. Returns False when this queue has nothing saved."""
        with self.lock:
            entry = self.session["queues"].get(self.queue_key())
            if not isinstance(entry, dict):
                return False
            rel = {self.rel(i): i for i in range(len(self.songs)) if i not in self.deleted}
            base = list(self.base())
            inside = set(base)
            added = list(dict.fromkeys(rel[r] for r in entry.get("added") or [] if rel.get(r) is not None
                                       and rel[r] not in inside))
            if self.view == UNLISTED:  # a song kept (as added) only because it was playing when it joined a
                # playlist leaves "Songs without a playlist" from the next time on
                added = [i for i in added if not self.in_playlist(i)]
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
                self.mpv.cmd("set_property", "pause", False)
            return True

    def resume_last(self):
        """On opening sarau: the queue that was playing last time, paused where it stopped."""
        entry = self.session["queues"].get(self.session.get("last"))
        if not isinstance(entry, dict):
            return False
        view = entry.get("view")
        if view:
            view = (view[0], tuple(view[1]) if view[0] == "album" else view[1])
            if self.group(view) is None:  # artist/album no longer in the library
                return False
            self.active, self.view = None, view
        elif entry.get("active") is not None:
            if entry["active"] not in self.lists:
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

    def save_playlist(self, name, members):
        """Creates or updates a playlist; keeps the order of the songs that were already in it.
        Doesn't start playing it: if it's the one playing, the queue just gains/loses those songs."""
        with self.lock:
            old = self.lists.get(name, [])
            kept = [i for i in old if i in members]
            new = sorted(members - set(kept))
            self.lists[name] = kept + new
            self.save()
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
            lst = self.lists.setdefault(name, [])
            if idx in lst:
                return False
            lst.append(idx)
            if self.active == name and not self.view:
                self.into_active(idx)
            self.sync_unlisted()
            self.save()
            return True

    def into_active(self, idx):
        """A song joined the playlist that's playing: it goes into the queue (if it was only added to the
        queue, it now belongs to the playlist)."""
        if idx in self.added:
            self.added.remove(idx)
        elif idx not in self.order:
            self.order.append(idx)

    def insert_in_playlist(self, name, idx, after=(), before=()):
        """Puts the song in the playlist (created if needed) right after the last of after that is in it
        (or before the first of before), so it keeps the order of an imported list. Returns False if it was already there."""
        with self.lock:
            lst = self.lists.setdefault(name, [])
            if idx in lst:
                return False
            at = next((lst.index(i) + 1 for i in reversed(after) if i in lst), None)
            if at is None:
                at = next((lst.index(i) for i in before if i in lst), len(lst))
            lst.insert(at, idx)
            if self.active == name and not self.view:
                self.into_active(idx)
            self.sync_unlisted()
            self.save()
            return True

    def reload(self):
        """Reads the folder and the saved state again (a backup was restored while sarau is open).
        The songs already loaded keep their numbers; the new ones go at the end."""
        with self.lock:
            known = set(self.songs)
            new = [p for p in find_songs(self.folder) if p not in known]
            self.songs.extend(new)
            manual, lists, meta = load_state(self.folder, self.songs)
            gone = self.deleted | {i for i, p in enumerate(self.songs) if not os.path.exists(p)}
            self.manual = [i for i in manual if i not in gone]
            self.lists = {k: v for k, v in ((k, [i for i in v if i not in gone]) for k, v in lists.items()) if v}
            self.meta = {i: m for i, m in meta.items() if i not in gone}
            self.session = load_session(self.folder)
            if self.active is not None and self.active not in self.lists:
                self.lists[self.active] = [i for i in self.order if i not in gone]
            self.added = [i for i in self.added if i not in gone]
            if self.view is None:  # playing all songs or a playlist: its new songs go into the queue
                queued = set(self.order)
                self.order += [i for i in self.base() if i not in queued]
                inside = set(self.base())
                self.added = [i for i in self.added if i not in inside]
            self.sync_unlisted()
            self.meta_changed()
        for p in new:
            probe_later(p)
        todo = [i for i in self.manual if i not in self.meta]
        if todo:
            self.start_identify(todo)

    def remove_from_active(self, qpos):
        """Removes the song at queue position qpos from the active playlist. Returns a message."""
        with self.lock:
            if 0 <= qpos < len(self.order) and self.order[qpos] in self.added:
                idx = self.drop_from_queue(qpos)
                return _("'{song}' removed from the queue (no playlist changed).", song=self.name(idx))
            if self.view == UNLISTED:
                return _("“{name}” is automatic — a song leaves it when it joins a playlist (f, then e).",
                         name=UNLISTED_NAME)
            if self.view:
                return _("Artists and albums are automatic — to change them, edit the song with i.")
            if self.active is None:
                return _("In '{all}', x does nothing — to delete the file from the computer use Del.",
                         all=ALL)
            if len(self.order) == 1:
                return _("It's the last song in the playlist — to delete the playlist use f and then d.")
            idx = self.order[qpos]
            self.lists[self.active].remove(idx)
            self.save()
            self.drop_from_queue(qpos)
            return _("'{song}' removed from the playlist '{pl}' (the file stays on the computer).",
                     song=self.name(idx), pl=self.active)

    def library(self, by="name", reverse=False):
        """All songs (except the deleted ones): by name (A-Z), by artist, by album, by date (the file
        modified most recently first) or most played first. By artist and by album, an album's songs stay
        in disc order; those without artist/album go at the end. reverse turns the order around (Z-A,
        oldest first, least played first...), but an album's songs keep the disc order and those without
        artist/album stay at the end."""
        out = self._library(by)
        if not reverse:
            return out
        if by not in ("artist", "album"):
            return out[::-1]

        def group(i):
            m = self.meta.get(i) or {}
            return norm(m.get(by))
        # sorting with reverse=True stays stable: inside each artist/album the order above is kept
        return sorted((i for i in out if group(i)), key=group, reverse=True) + [i for i in out if not group(i)]

    def _library(self, by):
        if by == "name":
            return sorted(self.manual, key=lambda i: self.name(i).lower())
        if by == "date":
            return sorted(self.manual, key=lambda i: (-self.mtime(i), self.name(i).lower()))
        if by == "plays":
            return self.most_played(self.manual)
        first = {}  # each album's date = the earliest among its songs
        for i in self.manual:
            m = self.meta.get(i) or {}
            k = (norm(m.get("artist")), norm(m.get("album")))
            d = m.get("date") or m.get("year") or "9999"
            first[k] = min(first.get(k, d), d)

        def key(i):
            m = self.meta.get(i) or {}
            a, b = norm(m.get("artist")), norm(m.get("album"))
            disc = (m.get("track") or 999, self.name(i).lower())
            if by == "artist":  # artist, then their albums from oldest to newest
                return (not a, a, not b, first[(a, b)], b) + disc
            return (not b, b, a) + disc
        return sorted(self.manual, key=key)

    def delete_song(self, idx, delete_lyrics=False):
        """Sends the file (and, if asked, the lyrics) to the trash and removes the song from everything. Returns a message."""
        with self.lock:
            name = self.name(idx)
            try:
                move_to_trash(self.songs[idx])
            except OSError as e:
                return _("Could not delete '{name}': {err}", name=name, err=e)
            lyr_note = ""
            lyr = lyrics_path(self.folder, self.songs[idx])
            if delete_lyrics and os.path.exists(lyr):
                try:
                    move_to_trash(lyr)
                    lyr_note = _(" The lyrics went to the trash too.")
                except OSError as e:
                    lyr_note = _(" (The lyrics could not be deleted: {err})", err=e)
            self.deleted.add(idx)
            self.manual.remove(idx)
            emptied = []
            for pname, lst in list(self.lists.items()):
                if idx in lst:
                    lst[:] = [x for x in lst if x != idx]
                    if not lst:  # the playlist became empty
                        del self.lists[pname]
                        emptied.append(pname)
            for lst in self.view_cache.values():
                lst[:] = [x for x in lst if x != idx]
            self.meta.pop(idx, None)
            for pname in emptied:
                self.session["queues"].pop("playlist:" + pname, None)
            self.save()
            self.sync_unlisted()  # songs of a playlist that became empty may have no playlist now
            # removes it from the queue that's playing
            if self.active in emptied or (self.view and not self.base()):
                self.switch(None)
            elif idx in self.order:
                self.drop_from_queue(self.order.index(idx))
            self.cursor = max(0, min(self.cursor, len(self.order) - 1))
            msg = _("'{name}' went to the trash (it can be restored from the file manager).",
                    name=name) + lyr_note
            if emptied:
                msg += _(" Empty playlist deleted: {names}.", names=", ".join(emptied))
            return msg

    def rename_playlist(self, old, new):
        with self.lock:
            self.lists = {(new if k == old else k): v for k, v in self.lists.items()}
            if self.active == old:
                self.active = new
            q = self.session["queues"]
            if "playlist:" + old in q:  # where it stopped goes along with the new name
                q["playlist:" + new] = dict(q.pop("playlist:" + old), active=new)
            if self.session.get("last") == "playlist:" + old:
                self.session["last"] = "playlist:" + new
            self.save()

    def delete_playlist(self, name):
        with self.lock:
            del self.lists[name]
            self.save()
            if self.active == name:
                self.switch(None)
            self.sync_unlisted()
            self.session["queues"].pop("playlist:" + name, None)

    def name(self, idx):
        """Song name (without artist/album, which are in the file name)."""
        title = (self.meta.get(idx) or {}).get("title")
        if title:
            return title
        parts = self.file_stem(idx).split(" - ")  # "Artist - Album - Song" -> "Song"
        return " - ".join(parts[2:]) if len(parts) >= 3 else self.file_stem(idx)

    def title(self, idx):
        return self.name(idx)

    def file_stem(self, idx):
        return os.path.splitext(os.path.basename(self.songs[idx]))[0]

    def wanted_filename(self, idx):
        """'Artist - Album - Song.mp3' (or 'Artist - Song.mp3' without an album)."""
        m = self.meta.get(idx) or {}
        if not m.get("artist"):
            return None
        parts = [m["artist"], m.get("album"), self.name(idx)]
        ext = os.path.splitext(self.songs[idx])[1]
        return " - ".join(safe_filename(p) for p in parts if p) + ext

    def rename_file(self, idx):
        """Renames the file to the format with artist and album; takes the lyrics along."""
        with self.lock:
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
                self.notices.append(_("Could not rename '{name}': {err}",
                                      name=os.path.basename(old), err=e))
                return
            old_lyr, new_lyr = lyrics_path(self.folder, old), lyrics_path(self.folder, new)
            if os.path.exists(old_lyr):
                os.makedirs(os.path.dirname(new_lyr), exist_ok=True)
                os.replace(old_lyr, new_lyr)
            self.songs[idx] = new
            _meta_cache.pop(old, None)
            probe_later(new)  # the queue's 'Time' column reads the duration from the cache, by file name
            try:  # log so it can be undone
                os.makedirs(STATE_DIR, exist_ok=True)
                with open(os.path.join(STATE_DIR, "renames.log"), "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{old}\t{new}\n")
            except OSError:
                pass
            self.save()

    def rename_all(self):
        for i in range(len(self.songs)):
            self.rename_file(i)

    # --- artist and album ---
    def artist(self, idx):
        return (self.meta.get(idx) or {}).get("artist")

    def album(self, idx):
        return (self.meta.get(idx) or {}).get("album")

    def label(self):
        """Name of what's playing: playlist, artist, album or all."""
        if self.view:
            g = self.group(self.view)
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

    def in_playlist(self, idx):
        return any(idx in lst for lst in self.lists.values())

    def song_key(self, idx, kind):
        if kind == "unlisted":
            return None if self.in_playlist(idx) else ""
        a, b = norm(self.artist(idx)), norm(self.album(idx))
        if kind == "artist":
            return a or None
        return (a, b) if a and b else NO_ALBUM

    def bands(self):
        groups = {}
        for i in self.manual:
            k = self.song_key(i, "artist")
            if k:
                g = groups.setdefault(k, {"key": k, "name": self.artist(i), "count": 0})
                g["count"] += 1
        # most songs first; ties in alphabetical order
        return sorted(groups.values(), key=lambda g: (-g["count"], g["name"].lower()))

    def albums(self):
        groups = {}
        for i in self.manual:
            k = self.song_key(i, "album")
            if k != NO_ALBUM:
                m = self.meta[i]
                g = groups.setdefault(k, {"key": k, "name": m["album"], "artist": m["artist"],
                                          "year": m.get("year"), "count": 0})
                g["count"] += 1
                g["year"] = g["year"] or m.get("year")
        # most songs first; ties by artist, year and name
        return sorted(groups.values(), key=lambda g: (-g["count"], g["artist"].lower(), g["year"] or "9999",
                                                      g["name"].lower()))

    def loose(self):
        """The "No album" entry: songs without an artist or album, so they don't get forgotten (None if there are none)."""
        n = sum(1 for i in self.manual if self.song_key(i, "album") == NO_ALBUM)
        return {"key": NO_ALBUM, "name": NO_ALBUM_NAME, "artist": "", "year": None, "count": n} if n else None

    def mtime(self, idx):
        try:
            return os.path.getmtime(self.songs[idx])
        except OSError:
            return 0.0

    def loose_sort(self):
        mode = self.session.get("loose_sort")
        return mode if mode in LOOSE_SORTS else LOOSE_SORTS[0]

    def loose_reversed(self):
        return bool(self.session.get("loose_rev"))

    def loose_label(self):
        return (LOOSE_SORT_REV_LABELS if self.loose_reversed() else LOOSE_SORT_LABELS)[self.loose_sort()]

    def toggle_loose_sort(self, reverse=False):
        """o on "No album": switches between by artist, by modification date and most played; O turns the
        order around (both saved for next time). If it's what's playing, the queue is reordered too,
        keeping the current song (unless shuffled). Returns the label of the new order."""
        with self.lock:
            if reverse:
                self.session["loose_rev"] = not self.loose_reversed()
            else:
                modes = LOOSE_SORTS
                self.session["loose_sort"] = modes[(modes.index(self.loose_sort()) + 1) % len(modes)]
            view = ("album", NO_ALBUM)
            self.view_cache.pop(view, None)
            if self.view == view and not self.shuffle:
                cur, songs = self.current(), self.view_songs(view)
                self.view_cache[view] = songs
                self.order = songs + [i for i in self.order if i not in set(songs)]  # added songs stay at the end
                if cur in self.order:
                    self.pos = self.cursor = self.order.index(cur)
            self.save_session()
            return self.loose_label()

    def unlisted(self):
        """The "Songs without a playlist" entry (None if every song is in some playlist, or there are no
        playlists yet — then it would be the same as all songs)."""
        if not self.lists:
            return None
        n = len(self.view_songs(UNLISTED))
        return {"key": UNLISTED[1], "name": UNLISTED_NAME, "count": n} if n else None

    def group(self, view):
        kind, key = view
        if kind == "unlisted":
            return self.unlisted()
        if kind == "album" and key == NO_ALBUM:
            return self.loose()
        groups = self.bands() if kind == "artist" else self.albums()
        return next((g for g in groups if g["key"] == key), None)

    def view_songs(self, view):
        """Songs of the artist/album: by album year and track number on the disc."""
        kind, key = view
        if kind == "unlisted":  # in the order of all songs
            listed = set().union(*self.lists.values())
            return [i for i in self.manual if i not in listed]
        members = [i for i in self.manual if self.song_key(i, kind) == key]
        if kind == "album" and key == NO_ALBUM:
            how, rev = self.loose_sort(), self.loose_reversed()
            if how == "mtime":  # the file modified (downloaded) most recently first
                return sorted(members, key=lambda i: self.mtime(i), reverse=not rev)
            if how == "plays":
                out = self.most_played(members)
                return out[::-1] if rev else out
            # by artist (the ones without one always last), then by name
            has = sorted((i for i in members if self.artist(i)), key=lambda i: (norm(self.artist(i)), self.name(i).lower()))
            if rev:  # artists Z-A, each one's songs still A-Z (sorting stays stable with reverse)
                has = sorted(has, key=lambda i: norm(self.artist(i)), reverse=True)
            return has + sorted((i for i in members if not self.artist(i)), key=lambda i: self.name(i).lower())
        # album date = the earliest among its songs (some may have only the year, others the full date)
        first = {}
        for i in members:
            m = self.meta.get(i) or {}
            d, k = m.get("date") or m.get("year") or "9999", norm(m.get("album"))
            first[k] = min(first.get(k, d), d)

        def order(i):
            m = self.meta.get(i) or {}
            return (first[norm(m.get("album"))], norm(m.get("album")), m.get("track") or 999)
        return sorted(members, key=order)

    def queue_if_in_view(self, idx):
        """A song that now belongs to the artist/album playing (just downloaded and identified, or edited
        with i) goes to the end of the queue."""
        if not self.view or idx in self.deleted:
            return
        if self.song_key(idx, self.view[0]) != self.view[1]:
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

    def meta_changed(self):
        self.meta_ver += 1
        for k in list(self.view_cache):
            if k != self.view:
                del self.view_cache[k]
        self.save()

    def set_meta(self, idx, artist, album, title=None):
        with self.lock:
            old = self.meta.get(idx) or {}
            title = title or self.name(idx)
            same_album = norm(old.get("album")) == norm(album) and norm(old.get("artist")) == norm(artist)
            self.meta[idx] = {"artist": artist, "album": album,
                              "year": old.get("year") if same_album else None,
                              "date": old.get("date") if same_album else None,
                              "track": old.get("track") if same_album else None, "src": "manual",
                              "title": title}
            self.meta_changed()
            self.queue_if_in_view(idx)
            self.rename_file(idx)

    def add_song(self, path, hint=None):
        """Adds a new (downloaded) song to the library and identifies its artist/album."""
        with self.lock:
            self.songs.append(path)
            idx = len(self.songs) - 1
            self.manual.append(idx)
            if self.view is None and self.active is None:  # playing all songs: it goes straight into the queue
                self.order.append(idx)
            if hint:
                self.hints[idx] = hint
            self.save()
        probe_later(path)  # duration for the 'Time' column (otherwise it only showed up after reopening the program)
        self.start_identify([idx])
        return idx

    def start_identify(self, todo):
        with self.lock:
            if self.ident:  # already identifying: goes to the end of the list
                new = [i for i in todo if i not in self.ident["todo"]]
                self.ident["todo"] += new
                self.ident["total"] += len(new)
                return True
            st = self.ident = {"todo": list(todo), "total": len(todo), "done": 0, "found": 0, "errors": 0, "cancel": False}

        def work():
            while True:
                with self.lock:
                    if st["cancel"] or not st["todo"]:
                        self.ident = None
                        break
                    i = st["todo"].pop(0)
                    if i in self.deleted:
                        st["done"] += 1
                        continue
                with self.lock:
                    known = {norm(m["artist"]): m["artist"] for m in self.meta.values()
                             if m.get("artist") and m.get("album") and m.get("src") == "auto"}
                    title = self.name(i)
                    hint = dict(self.hints.get(i, {}))
                    parts = self.file_stem(i).split(" - ")
                    if not (self.meta.get(i) or {}).get("title") and len(parts) >= 3:
                        # the file already came as "Artist - Album - Song"
                        hint.setdefault("artist", parts[0])
                        hint.setdefault("album", parts[1])
                try:
                    info = dict(hint["meta"]) if hint.get("meta") else \
                        identify(self.songs[i], known, {**hint, "title": title})
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    st["errors"] += 1  # network failure: don't mark anything, try again on the next run
                    st["done"] += 1
                    continue
                with self.lock:
                    if i in self.deleted:
                        pass
                    elif (self.meta.get(i) or {}).get("src") != "manual":  # doesn't overwrite manual edits
                        self.meta[i] = dict(info or {"src": "none"}, title=title)
                    self.meta_changed()
                    self.queue_if_in_view(i)
                    self.rename_file(i)
                if info and info.get("album"):
                    st["found"] += 1
                st["done"] += 1
            missing = st["done"] - st["found"] - st["errors"]
            self.notices.append(_n("Artist and album identified: {found} of {n} song",
                                   "Artist and album identified: {found} of {n} songs", st["done"], found=st["found"])
                                + (_(" ({n} without album — edit with i)", n=missing)
                                   if missing else "")
                                + (_(" ({n} with connection errors — I'll try again next time)",
                                     n=st["errors"])
                                   if st["errors"] else "")
                                + (_(" — cancelled") if st["cancel"] else ""))
        threading.Thread(target=work, daemon=True).start()
        return True


def fmt(t):
    t = int(t or 0)
    return f"{t // 60}:{t % 60:02d}"
