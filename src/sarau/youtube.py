"""YouTube search and download (via yt-dlp)."""

import json
import os
import re
import shutil
import subprocess

from .config import UTF8
from .i18n import _
from .library import safe_filename
from .meta import clean_title, norm


# --- YouTube (via yt-dlp) ---
YT_BAD = re.compile(r"\b(live|ao vivo|en vivo|demo|remix|cover|karaoke|lyrics?|letra|legendad[oa]|tradu[cç][aã]o|"
                    r"8d|slowed|sped up|nightcore|instrumental|rough mix|work in progress|reaction|react|"
                    r"tutorial|aula|bass boosted|radio edit|acoustic|ac[uú]stico|clean|censored|edited|mix|extended)\b", re.I)
YT_VIDEO = re.compile(r"official (music )?video|videoclipe|\bclipe\b|\bmv\b|music video|visualizer", re.I)
YT_JUNK = re.compile(r"\s*[\(\[][^)\]]*(official|oficial|video|v[ií]deo|audio|áudio|lyric|letra|hd|hq|4k|"
                     r"remaster|clipe|visualizer|upgrade|explicit|uncensored)[^)\]]*[\)\]]", re.I)


def chan_norm(channel):
    """Channel name without 'Official', 'VEVO', '- Topic'…: 'Queen Official' -> 'queen'."""
    c = re.sub(r"\b(official|oficial|vevo|music|musica|band|banda|tv|channel|canal|topic)\b", "",
               channel or "", flags=re.I)
    return norm(c)


class YtDlpError(OSError):
    """yt-dlp itself failed (and not the network on our side, the disk etc.)."""


# errors that updating yt-dlp doesn't fix: video taken down, no internet…
YT_NOT_OUTDATED = re.compile(r"video unavailable|private video|has been removed|terminated|not available in your "
                             r"country|copyright|members.only|age.restricted|name resolution|network is unreachable|"
                             r"timed out|connection (refused|reset)|no space left", re.I)


def ytdlp_version():
    try:
        return subprocess.run(["yt-dlp", "--version"], capture_output=True, **UTF8, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ytdlp_update_cmd():
    """Command that updates yt-dlp the way it was installed, or None if it came from the system."""
    path = os.path.realpath(shutil.which("yt-dlp") or "")
    if not path or path.startswith("/usr/"):
        return None  # system package: only the package manager (with a password) updates it
    if "/pipx/venvs/" in path:
        return ["pipx", "upgrade", "yt-dlp"] if shutil.which("pipx") else None
    try:
        with open(path, "rb") as f:
            first = f.readline(200)
    except OSError:
        return None
    if first.startswith(b"#!") and b"python" in first:  # installed with pip
        python = first[2:].decode(errors="replace").strip().split()[0]
        return [python, "-m", "pip", "install", "-U", "yt-dlp"]
    return [path, "-U"]  # executable downloaded from GitHub: updates itself


def yt_search(query, n=12):
    """YouTube search. Adding 'topic' brings up the artists' official audio uploads."""
    out = subprocess.run(["yt-dlp", "--flat-playlist", "-J", "--no-warnings", f"ytsearch{n}:{query} topic"],
                         capture_output=True, **UTF8, timeout=90)
    if out.returncode != 0:
        raise YtDlpError((out.stderr.strip().splitlines() or [_("yt-dlp failed")])[-1])
    entries = [e for e in json.loads(out.stdout).get("entries", []) if e.get("id")]
    q = norm(query)

    def rank(n_e):
        n, e = n_e
        title, chan = e.get("title") or "", e.get("channel") or e.get("uploader") or ""
        bad = [m.lower() for m in YT_BAD.findall(title) if m.lower() not in query.lower()]
        official = bool(chan_norm(chan)) and chan_norm(chan) in q
        clean = " - " not in title and " – " not in title  # title with just the name = official audio
        song = norm(clean_title(yt_song_name(title, chan, query)))
        match = bool(song) and song in q  # it's the song searched for (and not another one by the same artist)
        return (bool(bad), not match, bool(YT_VIDEO.search(title)), not (official and clean), not official, n)
    return [e for _, e in sorted(enumerate(entries), key=rank)]


def is_playlist_link(url):
    """Link of a whole playlist or album (YouTube or YouTube Music), not of a single song: has list= and
    no v= (a song opened from inside a playlist, watch?v=…&list=…, stays a single song)."""
    from urllib.parse import parse_qs, urlparse
    u = urlparse(url)
    q = parse_qs(u.query)
    return "youtube.com" in u.netloc and bool(q.get("list")) and not q.get("v")


YT_GONE = re.compile(r"^\[(private|deleted|unavailable)[^\]]*\]$", re.I)


def yt_playlist(url):
    """(title, songs) of a YouTube / YouTube Music playlist, without downloading anything.
    Each song: {id, url, title, channel, duration}; private and deleted videos are left out."""
    out = subprocess.run(["yt-dlp", "--flat-playlist", "-J", "--no-warnings", url],
                         capture_output=True, **UTF8, timeout=180)
    if out.returncode != 0:
        raise YtDlpError((out.stderr.strip().splitlines() or [_("yt-dlp failed")])[-1])
    data = json.loads(out.stdout)
    songs = []
    for e in data.get("entries") or []:
        if not e or not e.get("id") or YT_GONE.match(e.get("title") or ""):
            continue
        chan = e.get("channel") or e.get("uploader") or ""
        chan = re.sub(r"\s*-\s*topic$", "", chan, flags=re.I)  # "Artist - Topic" -> "Artist"
        songs.append({"id": e["id"], "url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                      "title": e.get("title") or "", "channel": chan, "duration": e.get("duration")})
    return data.get("title") or _("YouTube playlist"), songs


def yt_pick(results, dur):
    """The best result with the album track's duration (up to ~7% difference); otherwise the best of all."""
    for e in results[:6]:
        if dur and e.get("duration") and abs(e["duration"] - dur) <= max(10, dur * 0.07):
            return e
    return results[0] if results else None


def yt_official(e, query):
    title, chan = e.get("title") or "", e.get("channel") or ""
    return bool(chan_norm(chan)) and chan_norm(chan) in norm(query) and " - " not in title and not YT_VIDEO.search(title)


def yt_song_name(title, channel, query=""):
    """'System Of A Down - Sugar (Official HD Video)' -> 'Sugar'."""
    t = YT_JUNK.sub("", title or "").strip()
    c, q = norm(channel), norm(query)
    parts = re.split(r"\s*[-–—|]\s+|\s+[-–—|]\s*", t, maxsplit=1)  # "A - B", "A- B", "A -B"
    if len(parts) == 2:
        left, right = parts
        if c and (norm(left) in c or c in norm(left)):
            t = right                     # "Artist - Song" on the artist's channel
        elif c and (norm(right) in c or c in norm(right)):
            t = left                      # "Song - Artist" (or "Song - Artist, Guest")
        elif q and q.startswith(norm(right)) and not q.startswith(norm(left)):
            t = left                      # "Song - Artist": the artist was typed first in the search
        else:
            t = right                     # the usual is "Artist - Song"
    t = YT_JUNK.sub("", t).strip(" -–—|")
    return re.sub(r'[\\/:*?"<>|]', "-", t).strip() or _("Downloaded song")


def yt_resolve(item, progress=lambda txt: None):
    """Item without a link (album track or from an imported list): finds the video by name and duration."""
    if item.get("url"):
        return
    progress(_("searching YouTube"))
    e = yt_pick(yt_search(item["search"]), item.get("dur"))
    if not e:
        raise OSError(_("not found on YouTube"))
    item.update(url=e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                title=e.get("title"), channel=e.get("channel"), query=item["search"])


def yt_download(item, folder, tmp, progress=lambda txt: None):
    """Downloads the audio as mp3 into the folder. Returns (path, artist/album hints)."""
    yt_resolve(item, progress)
    fields = "%(filepath)s\t%(track)s\t%(artist)s\t%(album)s\t%(title)s\t%(channel)s"
    cmd = ["yt-dlp", "-x", "--audio-format", "mp3", "--audio-quality", "0", "--no-playlist",
           "--no-mtime", "--newline", "--no-warnings", "--no-simulate", "-o", os.path.join(tmp, "%(id)s.%(ext)s"),
           "--print", "after_move:" + fields, item["url"]]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **UTF8)
    result = None
    for line in proc.stdout:
        m = re.search(r"\[download\]\s+([\d.]+)%", line)
        if m:
            progress(f"{float(m.group(1)):.0f}%")
        elif "[ExtractAudio]" in line:
            progress(_("converting to mp3"))
        elif "\t" in line:
            result = line.rstrip("\n").split("\t")
    err = proc.stderr.read()
    if proc.wait() != 0 or not result or not os.path.exists(result[0]):
        raise YtDlpError((err.strip().splitlines() or [_("yt-dlp failed")])[-1])
    src, track, artist, album, title, channel = (None if v == "NA" else v for v in result)
    # file name: song name reported by YouTube Music, otherwise the cleaned video title
    name = safe_filename(item["mbtitle"]) if item.get("mbtitle") else \
        re.sub(r'[\\/:*?"<>|]', "-", track) if track else \
        yt_song_name(title, channel or "", item.get("query", ""))
    dest = os.path.join(folder, name + ".mp3")
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(folder, f"{name} ({n}).mp3")
        n += 1
    shutil.move(src, dest)
    hint = {}
    if artist:
        hint["artist"] = artist.split(",")[0].strip()
    elif item.get("official") and channel:
        hint["artist"] = channel
    if album:
        hint["album"] = album
    if item.get("meta"):  # track of a chosen album: artist, album and number are already known
        hint = {"meta": item["meta"]}
    elif item.get("hint"):  # came from an imported list: the list's artist (and album) take priority
        hint = dict(item["hint"])
    return dest, hint
