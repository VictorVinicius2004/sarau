"""Busca e download no YouTube (via yt-dlp)."""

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
    """Nome do canal sem 'Official', 'VEVO', '- Topic'…: 'Queen Official' -> 'queen'."""
    c = re.sub(r"\b(official|oficial|vevo|music|musica|band|banda|tv|channel|canal|topic)\b", "",
               channel or "", flags=re.I)
    return norm(c)


class YtDlpError(OSError):
    """O próprio yt-dlp falhou (e não a rede do lado de cá, o disco etc.)."""


# erros que atualizar o yt-dlp não resolve: vídeo fora do ar, sem internet…
YT_NOT_OUTDATED = re.compile(r"video unavailable|private video|has been removed|terminated|not available in your "
                             r"country|copyright|members.only|age.restricted|name resolution|network is unreachable|"
                             r"timed out|connection (refused|reset)|no space left", re.I)


def ytdlp_version():
    try:
        return subprocess.run(["yt-dlp", "--version"], capture_output=True, **UTF8, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ytdlp_update_cmd():
    """Comando que atualiza o yt-dlp do jeito que ele foi instalado, ou None se for pelo sistema."""
    path = os.path.realpath(shutil.which("yt-dlp") or "")
    if not path or path.startswith("/usr/"):
        return None  # pacote do sistema: só o gerenciador de pacotes (com senha) atualiza
    if "/pipx/venvs/" in path:
        return ["pipx", "upgrade", "yt-dlp"] if shutil.which("pipx") else None
    try:
        with open(path, "rb") as f:
            first = f.readline(200)
    except OSError:
        return None
    if first.startswith(b"#!") and b"python" in first:  # instalado com pip
        python = first[2:].decode(errors="replace").strip().split()[0]
        return [python, "-m", "pip", "install", "-U", "yt-dlp"]
    return [path, "-U"]  # executável baixado do GitHub: atualiza a si mesmo


def yt_search(query, n=12):
    """Busca no YouTube. Acrescentar 'topic' faz aparecer os uploads de áudio oficiais das bandas."""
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
        clean = " - " not in title and " – " not in title  # título só com o nome = áudio oficial
        song = norm(clean_title(yt_song_name(title, chan, query)))
        match = bool(song) and song in q  # é a música buscada (e não outra da mesma banda)
        return (bool(bad), not match, bool(YT_VIDEO.search(title)), not (official and clean), not official, n)
    return [e for _, e in sorted(enumerate(entries), key=rank)]


def yt_pick(results, dur):
    """O melhor resultado com a duração da faixa do disco (até ~7% de diferença); senão o melhor de todos."""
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
            t = right                     # "Banda - Música" no canal da banda
        elif c and norm(right) in c:
            t = left                      # "Música - Banda"
        elif q and q.startswith(norm(right)) and not q.startswith(norm(left)):
            t = left                      # "Música - Banda": a banda foi digitada primeiro na busca
        else:
            t = right                     # o costume é "Banda - Música"
    t = YT_JUNK.sub("", t).strip(" -–—|")
    return re.sub(r'[\\/:*?"<>|]', "-", t).strip() or _("Downloaded song")


def yt_resolve(item, progress=lambda txt: None):
    """Item sem link (faixa de álbum ou de lista importada): acha o vídeo pelo nome e pela duração."""
    if item.get("url"):
        return
    progress(_("searching YouTube"))
    e = yt_pick(yt_search(item["search"]), item.get("dur"))
    if not e:
        raise OSError(_("not found on YouTube"))
    item.update(url=e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                title=e.get("title"), channel=e.get("channel"), query=item["search"])


def yt_download(item, folder, tmp, progress=lambda txt: None):
    """Baixa o áudio como mp3 para a pasta. Devolve (caminho, dicas de banda/álbum)."""
    yt_resolve(item, progress)
    fields = "%(filepath)s\t%(track)s\t%(artist)s\t%(album)s\t%(title)s\t%(channel)s"
    cmd = ["yt-dlp", "-x", "--audio-format", "mp3", "--audio-quality", "0", "--no-playlist",
           "--newline", "--no-warnings", "--no-simulate", "-o", os.path.join(tmp, "%(id)s.%(ext)s"),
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
    # nome do arquivo: nome da música informado pelo YouTube Music, senão o título limpo do vídeo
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
    if item.get("meta"):  # faixa de um álbum escolhido: banda, álbum e número já são conhecidos
        hint = {"meta": item["meta"]}
    elif item.get("hint"):  # veio de uma lista importada: banda (e álbum) da lista valem mais
        hint = dict(item["hint"])
    return dest, hint
