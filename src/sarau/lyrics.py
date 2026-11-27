"""Letras: arquivos .lrc locais e busca no lrclib.net."""

import collections
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .config import STATE_DIR
from .meta import clean_title, norm, NOT_ORIGINAL, song_meta, USER_AGENT


LRC_TAG = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
# linhas de instrução que versões antigas escreviam no arquivo da letra (são removidas)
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


def lyrics_path(folder, song):
    h = hashlib.sha1(folder.encode()).hexdigest()[:16]
    rel = os.path.splitext(os.path.relpath(song, folder))[0]
    return os.path.join(STATE_DIR, "letras", h, rel + ".txt")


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
LYRICS_LEAD = 0.15  # mostra a linha um tiquinho antes, como os apps de karaokê


def lyrics_offset(lines):
    """Ajuste salvo na letra, em segundos (positivo = letra mais cedo)."""
    for line in lines:
        m = LRC_OFFSET.match(line.strip())
        if m:
            return int(m.group(1)) / 1000
    return 0.0


def parse_lyrics(lines):
    """Retorna [(tempo ou None, texto)]. Linhas com várias marcações viram várias entradas."""
    out, synced = [], False
    shift = lyrics_offset(lines)
    for line in lines:
        tags = LRC_TAG.findall(line)
        text = LRC_TAG.sub("", line).strip()
        if tags:
            synced = True
            for m, sec in tags:
                out.append((int(m) * 60 + float(sec.replace(":", ".")) - shift, text))
        elif not re.match(r"^\[[a-z]+:.*\]$", line.strip(), re.I):  # ignora [ar:...], [ti:...]
            out.append((None, line))
    if synced:
        timed = [e for e in out if e[0] is not None]
        timed.sort(key=lambda e: e[0])
        return timed, True
    return out, False


# --- busca de letras na internet (lrclib.net, gratuito, sem cadastro) ---
LRCLIB = "https://lrclib.net/api/search?"


def lrclib_search(**params):
    url = LRCLIB + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


def lyrics_candidates(path, query=None, artist=None, title=None):
    """Resultados com letra, do mais provável ao menos provável.

    Sem tags de artista, decide pelo título + duração do arquivo, preferindo o artista
    que mais aparece entre os resultados de duração parecida (normalmente o original).
    """
    tag_title, tag_artist, _album, dur = song_meta(path)
    title = clean_title(title) if title else tag_title  # o nome do arquivo pode ter banda e álbum
    artist = artist or tag_artist
    if query:
        res = lrclib_search(q=query)
    else:
        res = lrclib_search(track_name=title, **({"artist_name": artist} if artist else {}))
        if not res and artist:
            res = lrclib_search(track_name=title)
    res = [r for r in res if (r.get("syncedLyrics") or r.get("plainLyrics")) and not r.get("instrumental")]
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
    for r in (near + far if query else near):  # tira repetidos (mesmo artista, título e tipo de letra)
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
