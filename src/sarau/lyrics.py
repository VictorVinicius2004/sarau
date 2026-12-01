"""Lyrics: local .lrc files and searching on lrclib.net."""

import collections
import functools
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import STATE_DIR
from .meta import clean_title, norm, NOT_ORIGINAL, song_meta, USER_AGENT


LRC_TAG = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
# instruction lines that old versions wrote into the lyrics file (they get removed)
OLD_HEADER = (
    "# Cole ou digite a letra abaixo, salve e feche o editor.",
    "# (no nano: Ctrl+O, Enter, Ctrl+X). Linhas que começam com # são ignoradas.",
    "# Deixe vazio para apagar a letra. Marcações [mm:ss] no início das linhas",
    "# (formato .lrc) fazem a letra acompanhar a música.",
)


def strip_old_header(lines):
    lines = [l for l in lines if l not in OLD_HEADER and not l.startswith("# Letra de: ")]
    while lines and not lines[0].strip():
        lines.pop(0)
    return lines


@functools.lru_cache(maxsize=8)
def _folder_hash(folder):
    return hashlib.sha1(folder.encode()).hexdigest()[:16]


def lyrics_path(folder, song):
    h = _folder_hash(folder)
    rel = os.path.splitext(os.path.relpath(song, folder))[0]
    return os.path.join(STATE_DIR, "lyrics", h, rel + ".txt")


def read_lyrics(folder, song):
    try:
        with open(lyrics_path(folder, song), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    lines = strip_old_header([l.rstrip() for l in text.splitlines()])
    while lines and not lines[-1]:
        lines.pop()
    return lines or None


LRC_OFFSET = re.compile(r"^\[offset:\s*([+-]?\d+)\]$", re.I)
LYRICS_LEAD = 0.15  # shows the line a tiny bit early, like karaoke apps


def lyrics_offset(lines):
    """Offset saved in the lyrics, in seconds (positive = lyrics earlier)."""
    for line in lines:
        m = LRC_OFFSET.match(line.strip())
        if m:
            return int(m.group(1)) / 1000
    return 0.0


def parse_lyrics(lines):
    """Returns [(time or None, text)]. Lines with several timestamps become several entries."""
    out, synced = [], False
    shift = lyrics_offset(lines)
    for line in lines:
        tags = LRC_TAG.findall(line)
        text = LRC_TAG.sub("", line).strip()
        if tags:
            synced = True
            for m, sec in tags:
                out.append((int(m) * 60 + float(sec.replace(":", ".")) - shift, text))
        elif not re.match(r"^\[[a-z]+:.*\]$", line.strip(), re.I):  # ignores [ar:...], [ti:...]
            out.append((None, line))
    if synced:
        timed = [e for e in out if e[0] is not None]
        timed.sort(key=lambda e: e[0])
        return timed, True
    return out, False


# --- searching lyrics online (lrclib.net, free, no sign-up) ---
LRCLIB = "https://lrclib.net/api/search?"


def lrclib_search(**params):
    url = LRCLIB + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


def lyrics_candidates(path, query=None, artist=None, title=None):
    """Results with lyrics, from most to least likely.

    Without artist tags, decides by the file's title + duration, preferring the artist
    that shows up most among the results with a similar duration (usually the original).
    """
    tag_title, tag_artist, _album, dur = song_meta(path)
    title = clean_title(title) if title else tag_title  # the file name may contain the artist and album
    artist = artist or tag_artist
    if query:
        res = lrclib_search(q=query)
    else:
        res = lrclib_search(track_name=title, **({"artist_name": artist} if artist else {}))
        if not res and artist:
            res = lrclib_search(track_name=title)
    res = [r for r in res if (r.get("syncedLyrics") or r.get("plainLyrics")) and not r.get("instrumental")]
    for r in res:  # some results come with badly read tags, like "Time\x00﻿Time": keep only the first part
        for k in ("trackName", "artistName", "albumName"):
            if isinstance(r.get(k), str):
                r[k] = r[k].split("\0")[0].replace("﻿", "").strip()
    if not query:
        res = [r for r in res if norm(r.get("trackName")).startswith(norm(title))]
    originals = [r for r in res if not NOT_ORIGINAL.search(f"{r.get('artistName')} {r.get('albumName')}")]
    res = originals or res
    diff = lambda r: abs((r.get("duration") or 0) - dur) if dur else 0
    near = [r for r in res if diff(r) <= 15]
    count = collections.Counter(norm(r.get("artistName")) for r in near)
    want = norm(artist) if artist else None
    near.sort(key=lambda r: (norm(r.get("artistName")) != want if want else False,
                             -count[norm(r.get("artistName"))], not r.get("syncedLyrics"), diff(r)))
    far = sorted((r for r in res if diff(r) > 15), key=diff)
    out, seen = [], set()
    for r in (near + far if query else near):  # removes duplicates (same artist, title and lyrics type)
        key = (norm(r.get("artistName")), norm(r.get("trackName")), bool(r.get("syncedLyrics")))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def write_lyrics(folder, song, text):
    path = lyrics_path(folder, song)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.rstrip() + "\n")


class LyricsIndex:
    """Which songs have saved lyrics, and whether they are synced, for the marks in the song lists.

    The lists used to ask the disk (stat, and reading the file) for every song on every frame. Here each answer
    is kept for a few seconds (lyrics may also change outside sarau), and forget() drops it right away when sarau
    itself writes or deletes lyrics."""
    TTL = 3.0

    def __init__(self, folder):
        self.folder = folder
        self.cache = {}  # song path -> (checked at, modification time or None, synced? or None if not read yet)

    def _info(self, song):
        c, now = self.cache.get(song), time.monotonic()
        if c and now - c[0] < self.TTL:
            return c
        try:
            mtime = os.stat(lyrics_path(self.folder, song)).st_mtime
        except OSError:
            mtime = None
        c = self.cache[song] = (now, mtime, c[2] if c and c[1] == mtime else None)
        return c

    def has(self, song):
        return self._info(song)[1] is not None

    def synced(self, song):
        """Do the saved lyrics have line timings?"""
        at, mtime, synced = self._info(song)
        if mtime is None:
            return False
        if synced is None:
            synced = parse_lyrics(read_lyrics(self.folder, song) or [])[1]
            self.cache[song] = (at, mtime, synced)
        return synced

    def mark(self, song):
        """' ♫' synced lyrics, ' ♪' text only, '  ' none."""
        if not self.has(song):
            return "  "
        return " ♫" if self.synced(song) else " ♪"

    def forget(self, song=None):
        if song is None:
            self.cache.clear()
        else:
            self.cache.pop(song, None)
