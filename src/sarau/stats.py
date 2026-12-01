"""Listening stats: time listened (all time, in the year, in the month and in the day) and the most listened songs, artists and albums.

They live in a single file (stats.json), shared by all music folders. Each song is stored by its
artist, album and name (not by the file), so it keeps counting after the file is renamed."""

import json
import os
import time

from .config import STATE_DIR
from .meta import norm

STATS_FILE = os.path.join(STATE_DIR, "stats.json")
MAX_STEP = 2.0      # jumps in the song's position larger than this are seeks, not time listened
SAVE_EVERY = 30.0   # seconds between writes to disk
PLAY_AFTER = 30.0   # time listened to count as one play (or half the song, if it's shorter)
FRESH = 1.0         # while a song plays, the totals and rankings shown are recomputed at most once per second


class Stats:
    """For each song: {"title", "artist", "album", "days": {"2026-11-27": [seconds, times played]}}.
    Storing by day gives the all-time, year, month and day totals by adding up the right days."""

    def __init__(self, path=STATS_FILE):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        self.since = data.get("since") or time.strftime("%Y-%m-%d")
        self.tracks = data.get("tracks", {})
        for t in self.tracks.values():
            if "days" in t:
                continue
            if "months" in t:  # old format, by month: each month goes to its first day (or the starting day,
                # if counting started in that month: nothing was listened before it)
                t["days"] = {max(m + "-01", self.since): sp for m, sp in t.pop("months").items()}
            else:  # older format, with only totals: everything goes to the starting day
                t["days"] = {self.since: [t.pop("seconds", 0.0), t.pop("plays", 0)]}
        self.dirty, self.saved_at = False, time.monotonic()
        self.play_key, self.play_secs, self.play_counted = None, 0.0, False
        self.version = 0     # grows with every second added
        self._memo = {}      # (what, period) -> (version, when, result)

    def _cached(self, key, compute):
        """The result of compute(), recomputed only when the stats changed and the last one is older than
        FRESH seconds (the screen asks for the same totals many times per second)."""
        hit, now = self._memo.get(key), time.monotonic()
        if hit and (hit[0] == self.version or now - hit[1] < FRESH):
            return hit[2]
        if len(self._memo) > 64:
            self._memo.clear()
        value = compute()
        self._memo[key] = (self.version, now, value)
        return value

    @staticmethod
    def key(title, artist, album):
        return "\t".join((norm(artist), norm(album), norm(title)))

    def new_play(self):
        """A song started playing (or the same one again): the next listen counts as another play."""
        self.play_key, self.play_secs, self.play_counted = None, 0.0, False

    def add(self, secs, title, artist, album, duration, key=None):
        """Adds secs seconds listened to the song, in the current day (key: the song's key, if already known)."""
        if not title or secs <= 0:
            return
        k = key or self.key(title, artist, album)
        self.version += 1
        t = self.tracks.setdefault(k, {"days": {}})
        t.update(title=title, artist=artist, album=album)  # names as they appear now
        day = t["days"].setdefault(time.strftime("%Y-%m-%d"), [0.0, 0])
        day[0] += secs
        if k != self.play_key:
            self.play_key, self.play_secs, self.play_counted = k, 0.0, False
        self.play_secs += secs
        need = min(PLAY_AFTER, duration / 2) if duration else PLAY_AFTER
        if not self.play_counted and self.play_secs >= need:
            day[1] += 1
            self.play_counted = True
        self.dirty = True
        if time.monotonic() - self.saved_at > SAVE_EVERY:
            self.save()

    def save(self):
        if not self.dirty:
            return
        self.saved_at = time.monotonic()
        data = {"since": self.since,
                "tracks": {k: dict(v, days={d: [round(sp[0], 1), sp[1]] for d, sp in sorted(v["days"].items())})
                           for k, v in self.tracks.items()}}
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            self.dirty = False
        except OSError:
            pass

    # --- totals and rankings for a period ---
    # The period is the prefix of the day keys it includes: "" (everything), "2025" (a year), "2025-03" (a month)
    # or "2025-03-14" (a day).
    @staticmethod
    def _sum(t, prefix):
        secs = plays = 0
        for d, (s, p) in list(t["days"].items()):
            if d.startswith(prefix):
                secs += s
                plays += p
        return secs, plays

    def song_totals(self):
        """All-time (times played, seconds listened) of each song, by its key (see key)."""
        return self._cached(("songs",), self._song_totals)

    def _song_totals(self):
        out = {}
        for k, t in list(self.tracks.items()):  # copy: the player thread may add a song meanwhile
            secs, plays = self._sum(t, "")
            out[k] = (plays, secs)
        return out

    def totals(self, prefix=""):
        """(seconds listened, times played, distinct songs) in the period."""
        return self._cached(("totals", prefix), lambda: self._totals(prefix))

    def _totals(self, prefix):
        secs, plays, n = 0.0, 0, 0
        for t in list(self.tracks.values()):
            s, p = self._sum(t, prefix)
            secs, plays, n = secs + s, plays + p, n + (s > 0)
        return secs, plays, n

    def first_month(self):
        """First month with any listening ('2025-03'), or the current month."""
        return self.first_day()[:7]

    def first_day(self):
        """First day with any listening ('2025-03-14'), or today."""
        return self._cached(("first",), lambda: min(
            (d for t in list(self.tracks.values()) for d, (s, _p) in list(t["days"].items()) if s > 0),
            default=time.strftime("%Y-%m-%d")))

    def series(self, prefix, size):
        """Seconds listened per year (size=4: {'2025': s}), per month (size=7: {'2025-03': s}) or per day
        (size=10: {'2025-03-14': s}) within the period."""
        return self._cached(("series", prefix, size), lambda: self._series(prefix, size))

    def _series(self, prefix, size):
        out = {}
        for t in list(self.tracks.values()):
            for d, (s, _p) in list(t["days"].items()):
                if d.startswith(prefix):
                    out[d[:size]] = out.get(d[:size], 0.0) + s
        return out

    def top_tracks(self, prefix=""):
        return self._cached(("tracks", prefix), lambda: self._top_tracks(prefix))

    def _top_tracks(self, prefix):
        rows = []
        for t in list(self.tracks.values()):
            secs, plays = self._sum(t, prefix)
            if secs > 0:
                rows.append({"name": t["title"], "artist": t.get("artist"), "album": t.get("album"),
                             "seconds": secs, "plays": plays})
        return sorted(rows, key=lambda r: (-r["seconds"], r["name"].lower()))

    def _group(self, kind, prefix):
        groups = {}
        for t in self.top_tracks(prefix):
            artist, album = t["artist"], t["album"]
            if not artist or (kind == "album" and not album):
                continue
            k = (norm(artist), norm(album)) if kind == "album" else norm(artist)
            g = groups.setdefault(k, {"name": album if kind == "album" else artist, "artist": artist,
                                      "seconds": 0.0, "plays": 0})
            g["seconds"] += t["seconds"]
            g["plays"] += t["plays"]
        return sorted(groups.values(), key=lambda g: (-g["seconds"], g["name"].lower()))

    def top_artists(self, prefix=""):
        return self._cached(("artists", prefix), lambda: self._group("artist", prefix))

    def top_albums(self, prefix=""):
        return self._cached(("albums", prefix), lambda: self._group("album", prefix))


def fmt_hours(secs):
    """Time listened: '42min', '3h 05min', '1234h'."""
    secs = int(secs or 0)
    h, m = secs // 3600, (secs % 3600) // 60
    if h >= 100:
        return f"{h}h"
    if h:
        return f"{h}h {m:02d}min"
    return f"{m}min" if m else f"{secs}s"
