"""--export / --import: song lists as text."""

import os
import re
import shutil
import sys
import tempfile
import time

from .i18n import _, _n
from .library import Failed, find_songs, install_hint, other_instance, safe_filename, short_path
from .meta import norm, song_meta
from .youtube import yt_download, YT_NOT_OUTDATED, ytdlp_update_cmd, YtDlpError
from .player import ALL, fmt, Player, UNLISTED, UNLISTED_NAME


# --- --export / --import: song lists as text ---
# Format (one song per line; lines with # are comments):
#   # playlist: Playlist name        <- the following lines belong to this playlist (until the next "# playlist:")
#   Artist - Album - Song [5:31]    <- the album and duration are optional ("Artist - Song" also works)
#   # file: Song.mp3                <- (exported with the songs) the next song's file, next to the list
# Old files, with "# faixa:", still work.
LIST_HEAD = re.compile(r"#\s*(?:playlist|faixa)\s*:\s*(.+)$", re.I)
LIST_FILE = re.compile(r"#\s*file\s*:\s*(.+)$", re.I)
LIST_DUR = re.compile(r"\s*\[(\d+):(\d{2})\]\s*$")


UNLISTED_KEYS = ("unlisted", "semfaixa", norm(UNLISTED_NAME))  # names of "Songs without a playlist"


def export_songs(pl, target):
    """(header title, playlist name or None, songs) for 'all'/'tudo', 'unlisted' (the songs without a playlist),
    a playlist, an album or an artist."""
    t = norm(target)
    if t in ("all", "tudo", norm(ALL)):
        out = []
        for b in sorted(pl.bands(), key=lambda g: g["name"].lower()):
            out += pl.view_songs(("artist", b["key"]))
        rest = sorted((i for i in pl.manual if not pl.song_key(i, "artist")), key=lambda i: pl.name(i).lower())
        return _("all songs"), None, out + rest
    lists = [n for n in pl.lists if n.lower() == target.lower()] or [n for n in pl.lists if norm(n) == t]
    if lists:
        return _("playlist {name}", name=lists[0]), lists[0], list(pl.lists[lists[0]])
    if t in UNLISTED_KEYS:  # after the playlists: one with this name wins. No "# playlist:" header, so
        # importing the list doesn't create a playlist out of the songs that had none
        songs = pl.view_songs(UNLISTED) if pl.lists else list(pl.manual)
        if not songs:
            raise Failed(_("Every song is already in some playlist — “{name}” is empty.", name=UNLISTED_NAME))
        return UNLISTED_NAME.lower(), None, songs
    albums = [g for g in pl.albums() if t in (norm(g["name"]), norm(g["artist"] + g["name"]))]
    if len(albums) > 1:
        names = "\n  ".join(f"{g['artist']} - {g['name']}" for g in albums)
        raise Failed(_("There is more than one album with that name. Say which one, with the artist first:\n  {names}",
                       names=names))
    if albums:
        g = albums[0]
        return _("album {artist} - {name}", artist=g["artist"], name=g["name"]), None, \
            pl.view_songs(("album", g["key"]))
    bands = [g for g in pl.bands() if norm(g["name"]) == t]
    if bands:
        return _("artist {name}", name=bands[0]["name"]), None, pl.view_songs(("artist", bands[0]["key"]))
    msg = _("Nothing found named '{target}'. Use all, unlisted (the songs without a playlist), the name of a playlist, an album or an artist.",
            target=target)
    if pl.lists:
        msg += "\n" + _("Your playlists: ") + ", ".join(sorted(pl.lists, key=str.lower))
    raise Failed(msg)


def song_line(pl, i, dur):
    m = pl.meta.get(i) or {}
    parts = [p for p in (m.get("artist"), m.get("album"), pl.name(i)) if p]
    return " - ".join(parts) + (f" [{fmt(dur)}]" if dur else "")


def export_text(pl, target, files=None):
    """(text of the list, what was exported, number of songs) for --export and :export. files: {song: name of
    its file next to the list} when the music files go along."""
    title, playlist, members = export_songs(pl, target)
    return list_text(pl, title, playlist, members, files)


def list_text(pl, title, playlist, members, files=None):
    if not members:
        raise Failed(_("There are no songs to export."))
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(8) as ex:  # duration of each song (helps --import find the right one)
        durs = list(ex.map(lambda i: song_meta(pl.songs[i])[3], members))
    lines = ["# sarau · " + title + " · " + _n("{n} song", "{n} songs", len(members))
             + " · " + _("exported on {date}", date=time.strftime(_("%Y-%m-%d"))),
             _("# One song per line: Artist - Album - Song [duration]. Import with: sarau --import FILE")]
    if playlist:
        lines.append(f"# playlist: {playlist}")
    for i, d in zip(members, durs):
        if files and i in files:
            lines.append("# file: " + files[i])
        lines.append(song_line(pl, i, d))
    return "\n".join(lines) + "\n", title, len(members)


def write_text(path, text):
    try:
        with open(os.path.expanduser(path), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        raise Failed(_("Could not write {file}: {err}", file=path, err=e.strerror or e))


def write_export(pl, target, output):
    """Saves the list to the file output. Returns the message saying what was saved."""
    text, title, n = export_text(pl, target)
    write_text(output, text)
    return _n("{n} song exported ({what}) to {file}", "{n} songs exported ({what}) to {file}", n, what=title,
              file=output)


def export_folder(output):
    """With the songs, the export is a folder (output, without a .txt at the end) holding the list, which has
    the folder's name. Returns (folder, list file)."""
    out = os.path.abspath(os.path.expanduser(output))
    if out.lower().endswith(".txt"):
        out = out[:-4]
    return out, os.path.join(out, os.path.basename(out) + ".txt")


def write_export_with_songs(pl, target, output, progress=lambda text: None):
    """Saves the list and copies the songs' files into the folder output (see export_folder); a file that is
    already there (exported before) isn't copied again. Returns the message saying what was saved."""
    title, playlist, members = export_songs(pl, target)
    if not members:
        raise Failed(_("There are no songs to export."))
    folder, list_file = export_folder(output)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        raise Failed(_("Could not write {file}: {err}", file=short_path(folder), err=e.strerror or e))
    files, taken, size = {}, {os.path.basename(list_file).lower()}, 0
    for n, i in enumerate(members, 1):
        src = pl.songs[i]
        stem, ext = os.path.splitext(os.path.basename(src))
        name, k = stem + ext, 2
        while name.lower() in taken:  # two songs with the same file name (from different subfolders)
            name, k = f"{stem} ({k}){ext}", k + 1
        taken.add(name.lower())
        dest = os.path.join(folder, name)
        progress(_("copying {n} of {total}: {name}", n=n, total=len(members), name=name))
        try:
            if not (os.path.isfile(dest) and os.path.getsize(dest) == os.path.getsize(src)):
                shutil.copy2(src, dest)
            size += os.path.getsize(dest)
        except OSError as e:
            raise Failed(_("Could not copy {file}: {err}", file=name, err=e.strerror or e))
        files[i] = name
    progress(_("writing the list"))
    text, title, n = list_text(pl, title, playlist, members, files)
    write_text(list_file, text)
    return _n("{n} song exported ({what}) to the folder {dir}: the list {file} and the music file ({size}).",
              "{n} songs exported ({what}) to the folder {dir}: the list {file} and the music files ({size}).",
              n, what=title, dir=short_path(folder), file=os.path.basename(list_file), size=human(size)) + " " + \
        _("On another computer, import the list and the songs are copied from the folder instead of downloaded.")


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def run_export(folder, target, output, with_songs=False):
    songs = find_songs(folder)
    pl = Player(folder, songs, False, headless=True)
    try:
        if with_songs:
            tty = sys.stderr.isatty()
            show = (lambda text: sys.stderr.write("\r\033[K" + text) or sys.stderr.flush()) if tty else \
                (lambda text: None)
            msg = write_export_with_songs(pl, target, output or safe_filename(target), show)
            if tty:
                sys.stderr.write("\r\033[K")
            print(msg, file=sys.stderr)
            return
        if output in (None, "-"):
            sys.stdout.write(export_text(pl, target)[0])
            return
        print(write_export(pl, target, output), file=sys.stderr)
    except Failed as e:
        sys.exit(str(e))


def parse_list(path):
    """[(playlist or None, [entry])], entry = {artist, album, title, dur, line}."""
    try:
        with open(os.path.expanduser(path), encoding="utf-8-sig") as f:
            raw = f.read().splitlines()
    except OSError as e:
        raise Failed(_("Could not read {file}: {err}", file=path, err=e.strerror or e))
    sections, cur, file = [], (None, []), None
    here = os.path.dirname(os.path.abspath(os.path.expanduser(path)))
    for n, line in enumerate(raw, 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = LIST_FILE.match(line)
            if m:
                name = os.path.basename(m.group(1).strip())  # only files right next to the list
                file = os.path.join(here, name) if name else None
                continue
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
            cur[1].append({"artist": artist, "album": album, "title": title, "dur": dur, "line": line.strip(), "n": n,
                           "file": file if file and os.path.isfile(file) else None})
        file = None
    if cur[1] or cur[0]:
        sections.append(cur)
    return sections


def read_list(path):
    """parse_list, but a list with no songs is an error."""
    sections = parse_list(path)
    if not sum(len(e) for _, e in sections):
        raise Failed(_("No songs in {file} (one per line: Artist - Album - Song).", file=path))
    return sections


def owned_songs(pl):
    """{(artist, song): index} of the songs already in the folder ((None, song) also finds them by name alone)."""
    owned = {}
    for i in pl.manual:
        m = pl.meta.get(i) or {}
        artist = m.get("artist") or (pl.file_stem(i).split(" - ") + [""])[0]
        owned.setdefault((norm(artist), norm(pl.name(i))), i)
        owned.setdefault((None, norm(pl.name(i))), i)
    return owned


def entry_key(e):
    return (norm(e["artist"]) if e["artist"] else None, norm(e["title"]))


def entry_item(e):
    """Download of a line of the list (searched on YouTube by artist and name)."""
    key = entry_key(e)
    return {"id": f"list:{key[0]}:{key[1]}", "url": None, "name": e["title"], "mbtitle": e["title"],
            "search": " ".join(p for p in (e["artist"], e["title"]) if p), "dur": e["dur"],
            "title": None, "channel": None,
            "file": e.get("file"),
            "hint": ({"artist": e["artist"]} if e["artist"] else {})
            | ({"album": e["album"], "album_fixo": True} if e["album"] else {})}


def get_song(item, folder, tmp, progress=lambda txt: None):
    """A song of an imported list: copied from the file next to the list (exported with the songs) or
    downloaded from YouTube. Returns (path, artist/album hints)."""
    src = item.get("file")
    if not src or not os.path.isfile(src):
        return yt_download(item, folder, tmp, progress)
    progress(_("copying"))
    stem, ext = os.path.splitext(os.path.basename(src))
    dest, k = os.path.join(folder, stem + ext), 2
    while os.path.exists(dest):
        dest, k = os.path.join(folder, f"{stem} ({k}){ext}"), k + 1
    shutil.copy2(src, dest)
    return dest, dict(item.get("hint") or {})


def run_import(folder, path):
    try:
        sections = read_list(path)
    except Failed as e:
        sys.exit(str(e))
    total = sum(len(e) for _, e in sections)
    pid = other_instance(folder)
    if pid:
        sys.exit(_("sarau is open on this folder. Import inside it, with :import FILE "
                   "(or close it before importing here)."))
    if not all(e["file"] for _, es in sections for e in es) and not shutil.which("yt-dlp"):
        sys.exit(_("Error: yt-dlp is not installed (it is what downloads the songs). Install it with: {hint}",
                   hint=install_hint("yt-dlp")))
    os.makedirs(folder, exist_ok=True)
    pl = Player(folder, find_songs(folder), False, headless=True)
    owned = owned_songs(pl)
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
        for playlist, entries in sections:
            if playlist:
                status(_("Playlist “{name}”", name=playlist)
                       + (_(" (already exists: only the missing songs are added to it)") if playlist in pl.lists
                          else _(" (new)")), end=True)
            for e in entries:
                n += 1
                key = entry_key(e)
                label = " - ".join(p for p in (e["artist"], e["title"]) if p)
                idx = owned.get(key)
                if idx is not None:
                    have += 1
                    status(f"[{n}/{total}] ✔ {label} — " + _("already downloaded"), end=True)
                else:
                    item = entry_item(e)
                    tmp = tempfile.mkdtemp(prefix="sarau-dl-")
                    try:
                        dest, hint = get_song(item, folder, tmp,
                                              lambda txt: status(f"[{n}/{total}] ⇩ {label} — {txt}"))
                        idx = pl.add_song(dest, hint)
                        owned[key] = owned[(None, key[1])] = idx
                        got += 1
                        status(f"[{n}/{total}] ⇩ {label} — " + (_("copied from the list's folder") if item["file"]
                                                                else _("downloaded")), end=True)
                    except Exception as err:  # video not found, network, yt-dlp…
                        failed.append((e, str(err)))
                        status(f"[{n}/{total}] ✘ {label} — {err}", end=True)
                        if isinstance(err, YtDlpError) and not YT_NOT_OUTDATED.search(str(err)):
                            cmd = ytdlp_update_cmd()
                            status("   " + _("yt-dlp may be outdated; update it with: {cmd}",
                                             cmd=" ".join(cmd) if cmd else install_hint("yt-dlp")), end=True)
                    finally:
                        shutil.rmtree(tmp, ignore_errors=True)
                if playlist and idx is not None:
                    with pl.lock:
                        if playlist not in pl.lists:
                            pl.lists[playlist] = []
                            lists_new.append(playlist)
                        if idx not in pl.lists[playlist]:
                            pl.lists[playlist].append(idx)
                            if playlist not in lists_new:
                                lists_more[playlist] = lists_more.get(playlist, 0) + 1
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
