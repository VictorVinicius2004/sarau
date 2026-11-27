"""--export / --import: listas de músicas em texto."""

import os
import re
import shutil
import sys
import tempfile
import time

from .i18n import _, _n
from .library import find_songs, install_hint, other_instance
from .meta import norm, song_meta
from .youtube import yt_download, YT_NOT_OUTDATED, ytdlp_update_cmd, YtDlpError
from .player import ALL, fmt, Player


# --- --export / --import: listas de músicas em texto ---
# Formato (uma música por linha; linhas com # são comentários):
#   # playlist: Nome da faixa     <- as linhas seguintes são dessa faixa (até o próximo "# playlist:")
#   Banda - Álbum - Música [5:31]  <- o álbum e a duração são opcionais ("Banda - Música" também vale)
# Arquivos antigos, com "# faixa:", continuam valendo.
LIST_HEAD = re.compile(r"#\s*(?:playlist|faixa)\s*:\s*(.+)$", re.I)
LIST_DUR = re.compile(r"\s*\[(\d+):(\d{2})\]\s*$")


def export_songs(pl, target):
    """(título do cabeçalho, nome da faixa ou None, músicas) para 'all'/'tudo', uma faixa, um álbum ou uma banda."""
    t = norm(target)
    if t in ("all", "tudo", norm(ALL)):
        out = []
        for b in sorted(pl.bands(), key=lambda g: g["name"].lower()):
            out += pl.view_songs(("banda", b["key"]))
        rest = sorted((i for i in pl.manual if not pl.song_key(i, "banda")), key=lambda i: pl.name(i).lower())
        return _("all songs"), None, out + rest
    lists = [n for n in pl.lists if n.lower() == target.lower()] or [n for n in pl.lists if norm(n) == t]
    if lists:
        return _("playlist {name}", name=lists[0]), lists[0], list(pl.lists[lists[0]])
    albums = [g for g in pl.albums() if t in (norm(g["name"]), norm(g["artist"] + g["name"]))]
    if len(albums) > 1:
        names = "\n  ".join(f"{g['artist']} - {g['name']}" for g in albums)
        sys.exit(_("There is more than one album with that name. Say which one, with the artist first:\n  {names}",
                   names=names))
    if albums:
        g = albums[0]
        return _("album {artist} - {name}", artist=g["artist"], name=g["name"]), None, \
            pl.view_songs(("album", g["key"]))
    bands = [g for g in pl.bands() if norm(g["name"]) == t]
    if bands:
        return _("artist {name}", name=bands[0]["name"]), None, pl.view_songs(("banda", bands[0]["key"]))
    msg = _("Nothing found named '{target}'. Use all, the name of a playlist, an album or an artist.",
            target=target)
    if pl.lists:
        msg += "\n" + _("Your playlists: ") + ", ".join(sorted(pl.lists, key=str.lower))
    sys.exit(msg)


def song_line(pl, i, dur):
    m = pl.meta.get(i) or {}
    parts = [p for p in (m.get("artist"), m.get("album"), pl.name(i)) if p]
    return " - ".join(parts) + (f" [{fmt(dur)}]" if dur else "")


def run_export(folder, target, output):
    songs = find_songs(folder)
    pl = Player(folder, songs, False, headless=True)
    title, faixa, members = export_songs(pl, target)
    if not members:
        sys.exit(_("There are no songs to export."))
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(8) as ex:  # duração de cada música (ajuda o --import a achar a certa)
        durs = list(ex.map(lambda i: song_meta(pl.songs[i])[3], members))
    lines = ["# sarau · " + title + " · " + _n("{n} song", "{n} songs", len(members))
             + " · " + _("exported on {date}", date=time.strftime(_("%Y-%m-%d"))),
             _("# One song per line: Artist - Album - Song [duration]. Import with: sarau --import FILE")]
    if faixa:
        lines.append(f"# playlist: {faixa}")
    lines += [song_line(pl, i, d) for i, d in zip(members, durs)]
    text = "\n".join(lines) + "\n"
    if output in (None, "-"):
        sys.stdout.write(text)
        return
    with open(os.path.expanduser(output), "w", encoding="utf-8") as f:
        f.write(text)
    print(_n("{n} song exported ({what}) to {file}", "{n} songs exported ({what}) to {file}", len(members), what=title,
             file=output),
          file=sys.stderr)


def parse_list(path):
    """[(faixa ou None, [entrada])], entrada = {artist, album, title, dur, line}."""
    try:
        with open(os.path.expanduser(path), encoding="utf-8-sig") as f:
            raw = f.read().splitlines()
    except OSError as e:
        sys.exit(_("Could not read {file}: {err}", file=path, err=e.strerror or e))
    sections, cur = [], (None, [])
    for n, line in enumerate(raw, 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = LIST_HEAD.match(line)
            if m:
                if cur[1] or cur[0]:
                    sections.append(cur)
                cur = (m.group(1).strip(), [])
            continue
        dur = None
        m = LIST_DUR.search(line)
        if m:
            dur, line = int(m.group(1)) * 60 + int(m.group(2)), line[:m.start()]
        parts = [p.strip() for p in line.split(" - ", 2)]
        artist, album, title = (parts[0], None, parts[1]) if len(parts) == 2 else \
            (parts[0], parts[1], parts[2]) if len(parts) == 3 else (None, None, parts[0])
        if title:
            cur[1].append({"artist": artist, "album": album, "title": title, "dur": dur, "line": line.strip(), "n": n})
    if cur[1] or cur[0]:
        sections.append(cur)
    return sections


def run_import(folder, path):
    sections = parse_list(path)
    total = sum(len(e) for _, e in sections)
    if not total:
        sys.exit(_("No songs in {file} (one per line: Artist - Album - Song).",
                   file=path))
    pid = other_instance(folder)
    if pid:
        sys.exit(_("sarau is open on this folder. Close it before importing (otherwise it would overwrite the imported playlists)."))
    if not shutil.which("yt-dlp"):
        sys.exit(_("Error: yt-dlp is not installed (it is what downloads the songs). Install it with: {hint}",
                   hint=install_hint("yt-dlp")))
    os.makedirs(folder, exist_ok=True)
    pl = Player(folder, find_songs(folder), False, headless=True)
    owned = {}
    for i in pl.manual:
        m = pl.meta.get(i) or {}
        artist = m.get("artist") or (pl.file_stem(i).split(" - ") + [""])[0]
        owned.setdefault((norm(artist), norm(pl.name(i))), i)
        owned.setdefault((None, norm(pl.name(i))), i)
    tty = sys.stderr.isatty()

    def status(text, end=False):
        if tty:
            sys.stderr.write("\r\033[K" + text + ("\n" if end else ""))
        elif end:
            sys.stderr.write(text + "\n")
        sys.stderr.flush()

    have, got, failed, lists_new, lists_more = 0, 0, [], [], {}
    n = 0
    try:
        for faixa, entries in sections:
            if faixa:
                status(_("Playlist “{name}”", name=faixa)
                       + (_(" (already exists: only the missing songs are added to it)") if faixa in pl.lists
                          else _(" (new)")), end=True)
            for e in entries:
                n += 1
                key = (norm(e["artist"]) if e["artist"] else None, norm(e["title"]))
                label = " - ".join(p for p in (e["artist"], e["title"]) if p)
                idx = owned.get(key)
                if idx is not None:
                    have += 1
                    status(f"[{n}/{total}] ✔ {label} — " + _("already downloaded"), end=True)
                else:
                    item = {"id": f"lista:{n}", "url": None, "name": e["title"], "mbtitle": e["title"],
                            "search": " ".join(p for p in (e["artist"], e["title"]) if p), "dur": e["dur"],
                            "title": None, "channel": None,
                            "hint": ({"artist": e["artist"]} if e["artist"] else {})
                            | ({"album": e["album"], "album_fixo": True} if e["album"] else {})}
                    tmp = tempfile.mkdtemp(prefix="sarau-dl-")
                    try:
                        dest, hint = yt_download(item, folder, tmp,
                                                 lambda txt: status(f"[{n}/{total}] ⇩ {label} — {txt}"))
                        idx = pl.add_song(dest, hint)
                        owned[key] = owned[(None, key[1])] = idx
                        got += 1
                        status(f"[{n}/{total}] ⇩ {label} — " + _("downloaded"), end=True)
                    except Exception as err:  # vídeo não achado, rede, yt-dlp…
                        failed.append((e, str(err)))
                        status(f"[{n}/{total}] ✘ {label} — {err}", end=True)
                        if isinstance(err, YtDlpError) and not YT_NOT_OUTDATED.search(str(err)):
                            cmd = ytdlp_update_cmd()
                            status("   " + _("yt-dlp may be outdated; update it with: {cmd}",
                                             cmd=" ".join(cmd) if cmd else install_hint("yt-dlp")), end=True)
                    finally:
                        shutil.rmtree(tmp, ignore_errors=True)
                if faixa and idx is not None:
                    with pl.lock:
                        if faixa not in pl.lists:
                            pl.lists[faixa] = []
                            lists_new.append(faixa)
                        if idx not in pl.lists[faixa]:
                            pl.lists[faixa].append(idx)
                            if faixa not in lists_new:
                                lists_more[faixa] = lists_more.get(faixa, 0) + 1
                        pl.save()
    except KeyboardInterrupt:
        status(_("Interrupted — what was already downloaded stays saved."),
               end=True)
    if pl.ident:
        status(_("Identifying the artist and album of the downloaded songs…"))
        while pl.ident:
            time.sleep(0.3)
        status("", end=False)
    pl.save()
    lines = [_n("{done} of {n} song on the list: ", "{done} of {n} songs on the list: ", total, done=n)
             + _n("{n} downloaded", "{n} downloaded", got) + ", "
             + _n("{n} was already downloaded", "{n} were already downloaded", have)
             + (_(", {n} with errors", n=len(failed)) if failed else "") + "."]
    for name in lists_new:
        k = len(pl.lists.get(name, []))
        lines.append(_n("Playlist created: “{name}” ({n} song).", "Playlist created: “{name}” ({n} songs).", k, name=name))
    for name, k in lists_more.items():
        lines.append(_n("Playlist “{name}”: {n} new song.", "Playlist “{name}”: {n} new songs.", k, name=name))
    if failed:
        lines.append(_("Could not download (fix the name in the file and import again; downloaded songs are skipped):"))
        lines += ["  " + _("line {n}: {text}  ({err})", n=e["n"], text=e["line"], err=err)
                  for e, err in failed]
    status("\n".join(lines), end=True)
    sys.exit(1 if failed else 0)
