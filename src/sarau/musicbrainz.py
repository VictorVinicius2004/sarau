"""Artist and album from MusicBrainz."""

import collections
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .i18n import _
from .meta import clean_title, norm, song_meta, USER_AGENT
from .lyrics import lyrics_candidates


# --- artist and album (musicbrainz.org, open discography database) ---
MUSICBRAINZ = "https://musicbrainz.org/ws/2/"
_mb_lock = threading.Lock()
_mb_last = [0.0]


def mb_search(query, entity="recording"):
    return mb_get(entity, query=query, limit=100)


def mb_get(entity, **params):
    """Makes at most 1 request per second (MusicBrainz rule) and retries if it asks us to slow down."""
    url = MUSICBRAINZ + entity + "?" + urllib.parse.urlencode(dict(params, fmt="json"))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(5):
        with _mb_lock:
            wait = _mb_last[0] + 1.2 - time.time()
            if wait > 0:
                time.sleep(wait)
            _mb_last[0] = time.time()
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503):
                raise
            time.sleep(2 + 2 * attempt)
    return {}


def album_lookup(title, artist, dur):
    """Oldest official studio album that has this song: dict(album, year, track, artist) or None."""
    q = lambda s: s.replace('"', "").replace("’", "'")
    base = f'recording:"{q(title)}" AND artist:"{q(artist)}" AND primarytype:album AND status:official'
    queries = [base + f" AND dur:[{int(dur * 1000) - 6000} TO {int(dur * 1000) + 6000}]"] if dur else []
    for query in queries + [base]:
        best = None
        for rec in mb_search(query).get("recordings", []):
            if norm(rec.get("title")) != norm(title):
                continue
            for rel in rec.get("releases", []):
                rg = rel.get("release-group", {})
                if rg.get("primary-type") != "Album" or rg.get("secondary-types") or rel.get("status") != "Official":
                    continue
                date = rel.get("date") or "9999"
                if best and date >= best[0]:
                    continue
                track = None
                media = rel.get("media") or [{}]
                num = ((media[0].get("track") or [{}])[0]).get("number", "")
                if str(num).isdigit():
                    track = int(num)
                elif media[0].get("track-offset") is not None:
                    track = media[0]["track-offset"] + 1
                album = rg.get("title") or rel.get("title")
                if album.startswith("[") and album.endswith("]"):  # albums without an official title
                    album = album[1:-1]
                credit = rec.get("artist-credit") or [{}]
                best = (date, {"album": album, "year": date[:4] if date != "9999" else None,
                               "date": date if date != "9999" else None,
                               "track": track, "artist": credit[0].get("name") or artist,
                               "rgid": rg.get("id")})
        if best:
            return best[1]
    return None


MB_KINDS = {"Live": _("live"), "Compilation": _("compilation"),
            "Remix": _("remixes"), "Soundtrack": _("soundtrack"),
            "Demo": _("demo"), "DJ-mix": _("DJ mix"), "Interview": _("interview")}


def album_search(text):
    """MusicBrainz albums for 'artist and album' typed together, the most likely first."""
    words = re.sub(r"[^\w\s']", " ", text).lower().strip()  # lowercase: 'and'/'or' don't become operators
    if not words:
        return []
    query = (f'((releasegroup:({words}) AND artist:({words})) OR releasegroup:"{words}") '
             f'AND primarytype:album')
    nq, out = norm(text), []
    for g in mb_get("release-group", query=query, limit=25).get("release-groups", []):
        credit = g.get("artist-credit") or [{}]
        artist = "".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in credit).strip() or "?"
        album, date = g.get("title") or "?", g.get("first-release-date") or ""
        sec = g.get("secondary-types") or []
        na, nt = norm(credit[0].get("name")), norm(album)
        both = na in nq and nt in nq  # artist and album are in what was typed
        rest = len(nq.replace(na, "", 1).replace(nt, "", 1)) if both else len(nq)  # what's left of the text
        out.append(((not both, rest, bool(sec), -(g.get("score") or 0), date or "9999"),
                    {"rgid": g.get("id"), "album": album, "artist": credit[0].get("name") or artist,
                     "credit": artist, "year": date[:4] or None, "date": date or None,
                     "kind": ", ".join(MB_KINDS.get(t, t.lower()) for t in sec)}))
    return [a for _, a in sorted(out, key=lambda x: x[0])]


def album_tracks(rgid, title):
    """The album's tracks, in disc order: [{pos, title, dur}]. Uses the most common edition
    (the one with the track count most editions have), not the 'deluxe' ones."""
    rels = mb_get("release", **{"release-group": rgid, "inc": "recordings+media", "status": "official",
                                "limit": 100}).get("releases", [])
    audio = lambda r: [m for m in r.get("media") or []
                       if not re.search(r"dvd|blu-ray|video", m.get("format") or "", re.I)]
    size = lambda r: sum(len(m.get("tracks") or []) for m in audio(r))
    rels = [r for r in rels if size(r)]
    if not rels:
        return []
    common = collections.Counter(size(r) for r in rels if norm(r.get("title")) == norm(title)).most_common(1)
    common = common[0][0] if common else None
    rel = min(rels, key=lambda r: (norm(r.get("title")) != norm(title), size(r) != common, r.get("date") or "9999"))
    tracks = []
    for m in audio(rel):
        for t in m.get("tracks") or []:
            rec = t.get("recording") or {}
            tracks.append({"pos": len(tracks) + 1, "title": t.get("title") or rec.get("title") or "?",
                           "dur": (t.get("length") or rec.get("length") or 0) / 1000})
    return tracks


def identify(path, known=None, hint=None):
    """Finds artist and album: file tags > lyrics (lrclib) for the artist > MusicBrainz for the album.

    known: {normalized artist: official spelling} from songs already identified, to try again
    when the artist was written another way (e.g.: "Guns'n' Roses" -> "Guns N’ Roses").
    """
    title, artist, album, dur = song_meta(path)
    hint = hint or {}  # song name and what YouTube reported about it
    if hint.get("title"):
        title = clean_title(hint["title"])
    if artist and album:
        return {"artist": artist, "album": album, "year": None, "track": None, "src": "tags"}
    artist = artist or hint.get("artist")
    if not artist:
        cands = lyrics_candidates(path, title=title)
        artist = cands[0].get("artistName") if cands else None
    if not artist:
        return None
    info = album_lookup(title, artist, dur)
    official = (known or {}).get(norm(artist))
    if not info and official and official != artist:
        info = album_lookup(title, official, dur)
        artist = official
    if info and hint.get("album_fixo") and norm(info["album"]) != norm(hint.get("album")):
        info = None  # MusicBrainz found the song on another record: keep the album from the list, without year/track
    if info:
        return {"artist": info["artist"], "album": album or info["album"], "year": info["year"],
                "date": info["date"], "rgid": info.get("rgid"),
                "track": info["track"], "src": "auto"}
    return {"artist": artist, "album": album or hint.get("album"), "year": None, "track": None, "src": "auto"}
