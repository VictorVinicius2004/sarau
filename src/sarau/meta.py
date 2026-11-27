"""Metadados das músicas (ffprobe) e utilidades de rede compartilhadas."""

import json
import os
import re
import subprocess
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from .config import UTF8


USER_AGENT = "sarau/1.0 (+https://github.com/VictorVinicius2004/sarau)"
NOT_ORIGINAL = re.compile(r"karaoke|tribute|cover|instrumental|piano|lullaby|made famous|8-bit|acoustic", re.I)
_meta_cache = {}


def clean_title(t):
    """Tira '(2009 Remaster)', '(Original)', '(Live)' etc. do nome."""
    return re.sub(r"\s*[\(\[][^)\]]*(remaster|original|live|version|edit|mix|mono|stereo|\d{4})[^)\]]*[\)\]]",
                  "", t, flags=re.I).strip()


def norm(s):
    """Só letras e números, sem acentos: 'Legião Urbana' -> 'legiaourbana'."""
    s = unicodedata.normalize("NFKD", clean_title(s or "").lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def song_meta(path):
    """(título, artista, álbum, duração) pelas tags do arquivo; sem tags, título = nome do arquivo."""
    if path in _meta_cache:
        return _meta_cache[path]
    title, artist, album, dur = None, None, None, 0.0
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", path],
                             capture_output=True, **UTF8, timeout=10).stdout
        fmt_ = json.loads(out).get("format", {})
        tags = {k.lower(): v for k, v in fmt_.get("tags", {}).items()}
        title, artist, album = tags.get("title"), tags.get("artist"), tags.get("album")
        dur = float(fmt_.get("duration") or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    title = clean_title(title or os.path.splitext(os.path.basename(path))[0])
    _meta_cache[path] = (title, artist, album, dur)
    return _meta_cache[path]


def http_get(url, tries=5):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 502, 503) or attempt == tries - 1:
                raise
            time.sleep(3 + 2 * attempt)
