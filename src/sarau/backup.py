"""--backup / --restore: everything sarau saved about a music folder, in a single file.

The file is a tar archive with:
  manifest.json   format version, date, original folder, language, whether it has the songs
  state.json      song order, playlists and each song's artist/album (paths relative to the folder)
  session.json    each queue's order and where it stopped
  stats.json      listening stats
  lyrics/...      the saved lyrics, by the song's path in the folder
  covers/...      the downloaded album covers
  songs/...       the music files themselves (only with --with-songs)
(backups of format 1 used the Portuguese names letras/, capas/ and musicas/; they still restore)

Restoring merges with what's already there (nothing is overwritten): it goes into the default
music folder, which has to be chosen first (sarau --music-dir FOLDER). The songs of the backup that are not in
the folder (a backup without --with-songs) can then be downloaded from YouTube, each one to the path it had, so
its playlists, artist/album and lyrics find it again."""

import contextlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time

from .config import EXTS, load_config, save_config, STATE_DIR
from .covers import COVER_DIR
from .i18n import _, _n, is_yes
from .library import (Failed, find_songs, install_hint, migrate_session, other_instance, saved_music_dir,
                      session_file, short_path, state_file)
from .lyrics import lyrics_path
from .stats import STATS_FILE, Stats
from .youtube import yt_download, YT_NOT_OUTDATED, ytdlp_update_cmd, YtDlpError

FORMAT = 2
OLD_PREFIX = {"songs": "musicas", "lyrics": "letras", "covers": "capas"}  # format 1


def default_name(with_songs):
    return "sarau-backup-" + time.strftime("%Y-%m-%d") + (".tar" if with_songs else ".tar.gz")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", _("."))
        n /= 1024


def add_bytes(tar, name, data):
    info = tarfile.TarInfo(name)
    info.size, info.mtime = len(data), int(time.time())
    tar.addfile(info, io.BytesIO(data))


def add_json(tar, name, data):
    add_bytes(tar, name, json.dumps(data, ensure_ascii=False, indent=1).encode())


def tty_progress(text):
    """Progress on the terminal's line (for the command line); None clears it."""
    if sys.stderr.isatty():
        sys.stderr.write("\r\033[K" + (text or ""))
        sys.stderr.flush()


def run_backup(folder, output, with_songs):
    if other_instance(folder):
        print(_("Note: sarau is open on this folder; the backup has what it saved up to now "
                "(inside sarau, :backup has everything)."), file=sys.stderr)
    try:
        lines = make_backup(folder, output, with_songs, tty_progress)
    except Failed as e:
        sys.exit(str(e))
    print("\n".join(lines))


def make_backup(folder, output, with_songs, progress=lambda text: None):
    """Creates the backup. Returns the lines saying what is in it."""
    output = os.path.abspath(os.path.expanduser(output or default_name(with_songs)))
    if os.path.isdir(output):
        output = os.path.join(output, default_name(with_songs))
    songs = find_songs(folder) if with_songs else []
    lyr_dir = os.path.dirname(lyrics_path(folder, os.path.join(folder, "x")))
    count = {"lyrics": 0, "covers": 0}
    tmp = output + ".tmp"
    try:
        with tarfile.open(tmp, "w" if with_songs else "w:gz") as tar:  # songs are already compressed
            add_json(tar, "manifest.json", {"sarau_backup": FORMAT, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                                            "folder": folder, "lang": load_config().get("lang"),
                                            "with_songs": with_songs})
            for name, path in (("state.json", state_file(folder)), ("session.json", session_file(folder)),
                               ("stats.json", STATS_FILE)):
                if os.path.isfile(path):
                    tar.add(path, name)
            for base, prefix, kind in ((lyr_dir, "lyrics", "lyrics"), (COVER_DIR, "covers", "covers")):
                for root, _dirs, files in os.walk(base):
                    for f in sorted(files):
                        if f.endswith(".tmp"):
                            continue
                        p = os.path.join(root, f)
                        tar.add(p, prefix + "/" + os.path.relpath(p, base).replace(os.sep, "/"))
                        count[kind] += 1
            try:
                for n, p in enumerate(songs, 1):
                    progress(_("Adding the songs: {n} of {total}", n=n, total=len(songs)))
                    tar.add(p, "songs/" + os.path.relpath(p, folder).replace(os.sep, "/"))
            finally:
                if songs:
                    progress(None)
        os.replace(tmp, output)
    except (OSError, tarfile.TarError) as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise Failed(_("Could not create the backup: {err}", err=getattr(e, "strerror", None) or e))
    state = read_json(state_file(folder))
    parts = [_n("{n} playlist", "{n} playlists", len(state.get("playlists", {}))),
             _n("{n} lyrics file", "{n} lyrics files", count["lyrics"]),
             _n("{n} cover", "{n} covers", count["covers"])]
    if with_songs:
        parts.insert(0, _n("{n} song", "{n} songs", len(songs)))
    lines = [_("Backup saved to {file} ({size}): {what}, the listening stats and where each queue stopped.",
               file=short_path(output), size=human(os.path.getsize(output)), what=", ".join(parts))]
    if not with_songs:
        lines.append(_("The music files are not in it (add --with-songs to take them along)."))
    return lines


# --- restoring ---
def safe_member(name, prefix):
    """The path inside prefix/ (or None if it isn't there or tries to leave it)."""
    if not name.startswith(prefix + "/"):
        return None
    rel = name[len(prefix) + 1:]
    parts = rel.split("/")
    if not rel or rel.startswith("/") or any(p in ("", ".", "..") for p in parts) or "\\" in rel:
        return None
    return os.path.join(*parts)


def write_new(tar, member, dest):
    """Extracts a file to dest, unless it already exists. Returns True if it was written."""
    if os.path.lexists(dest):
        return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    src = tar.extractfile(member)
    tmp = dest + ".sarau-tmp"
    with open(tmp, "wb") as f:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    os.replace(tmp, dest)
    if member.mtime:
        os.utime(dest, (member.mtime, member.mtime))
    return True


def merge_list(mine, theirs):
    """mine, plus what only theirs has, each one right after the song that comes before it in theirs
    (with nothing in common, they go at the end)."""
    have, seen, after, anchor = set(mine), set(), {}, None
    for r in theirs:
        if r in have:
            anchor = r
        elif r not in seen:
            seen.add(r)
            after.setdefault(anchor, []).append(r)
    if not have.intersection(theirs):
        return list(mine) + after.get(None, [])
    out = list(after.pop(None, []))
    for r in mine:
        out.append(r)
        out += after.pop(r, [])
    return out


def merge_state(mine, theirs, folder):
    """What's already here wins; the backup fills in what's missing."""
    order = merge_list(mine.get("order", []), theirs.get("order", []))
    lists = {k: list(v) for k, v in mine.get("playlists", {}).items()}
    for name, items in theirs.get("playlists", {}).items():
        lists[name] = merge_list(lists.get(name, []), items)
    meta = dict(theirs.get("meta", {}))
    for r, m in mine.get("meta", {}).items():
        if m.get("src") != "none" or r not in meta:  # songs not identified here take the backup's artist/album
            meta[r] = m
    return {"folder": folder, "order": order, "playlists": lists, "meta": meta}


def merge_session(mine, theirs):
    queues = dict(theirs.get("queues", {}))
    queues.update(mine.get("queues", {}))
    out = dict(theirs, **{k: v for k, v in mine.items() if k != "queues"})
    out["queues"] = queues
    return out


def merge_stats(mine, theirs):
    """Day by day, the larger value: restoring the same backup twice doesn't count anything twice."""
    for k, t in theirs.tracks.items():
        mt = mine.tracks.setdefault(k, {"title": t.get("title"), "artist": t.get("artist"),
                                        "album": t.get("album"), "days": {}})
        for day, (secs, plays) in t["days"].items():
            cur = mt["days"].get(day, [0.0, 0])
            mt["days"][day] = [max(cur[0], secs), max(cur[1], plays)]
    mine.since = min(mine.since, theirs.since)
    mine.dirty = True
    mine.version += 1  # the totals on screen are computed again
    mine.save()


def merge_all(tar, members, load, folder, live):
    """Merges the backup's playlists, queues and stats with the ones here.
    Returns (backup's state, playlists changed, new queues?, new stats?)."""
    theirs = load("state.json")
    if live:  # what the open sarau has in memory goes to disk first, to be merged too
        live.save()
        live.save_session()
    os.makedirs(STATE_DIR, exist_ok=True)
    old_lists = read_json(state_file(folder)).get("playlists", {})
    merged = merge_state(read_json(state_file(folder)), theirs, folder)
    new_lists = sum(1 for k, v in merged["playlists"].items() if old_lists.get(k) != v)
    with open(state_file(folder) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=1)
    os.replace(state_file(folder) + ".tmp", state_file(folder))
    old_sess = read_json(session_file(folder))
    sess = merge_session(old_sess, migrate_session(load("session.json")))
    new_queues = set(sess.get("queues", {})) != set(old_sess.get("queues", {}))
    if new_queues:
        with open(session_file(folder) + ".tmp", "w", encoding="utf-8") as f:
            json.dump(sess, f, ensure_ascii=False, indent=1)
        os.replace(session_file(folder) + ".tmp", session_file(folder))
    new_stats = False
    if "stats.json" in members:
        tmp = os.path.join(STATE_DIR, "stats-backup.json.tmp")
        with open(tmp, "wb") as f:
            f.write(tar.extractfile(members["stats.json"]).read())
        try:
            mine = live.stats if live else Stats()
            before = json.dumps(mine.tracks, sort_keys=True)
            merge_stats(mine, Stats(tmp))
            new_stats = json.dumps(mine.tracks, sort_keys=True) != before
        finally:
            os.remove(tmp)
    if live:
        live.reload()
    return theirs, new_lists, new_queues, new_stats


def run_restore(path):
    folder = saved_music_dir()
    if not folder:
        sys.exit(_("Choose the default music folder before restoring: sarau --music-dir FOLDER"))
    if other_instance(folder):
        sys.exit(_("sarau is open on this folder. Restore inside it, with :restore FILE "
                   "(or close it before restoring here)."))
    try:
        lines, pending = restore(path, folder, tty_progress)
    except Failed as e:
        sys.exit(str(e))
    print("\n".join(lines))
    if not pending or not sys.stdin.isatty():
        return
    if not shutil.which("yt-dlp"):
        print(_("To download the missing songs from YouTube, install yt-dlp ({hint}) and restore again.",
                hint=install_hint("yt-dlp")))
        return
    try:
        ans = input(download_question(pending))
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if is_yes(ans):
        print("\n".join(fetch_missing(folder, pending, tty_progress)))


def download_question(pending):
    n = len(pending["missing"])
    return _n("Download the {n} missing song from YouTube? (y/n): ",
              "Download the {n} missing songs from YouTube? (y/n): ", n)


def song_title(rel):
    """Song name from the file name, like the player does ("Artist - Album - Song" -> "Song")."""
    stem = os.path.splitext(os.path.basename(rel))[0]
    parts = stem.split(" - ")
    return " - ".join(parts[2:]) if len(parts) >= 3 else stem


def free_path(folder, rel):
    """rel with .mp3 (what is downloaded), or "name (2).mp3"… if that one is taken."""
    stem = os.path.splitext(rel)[0]
    new, n = stem + ".mp3", 2
    while os.path.lexists(os.path.join(folder, new)):
        new, n = f"{stem} ({n}).mp3", n + 1
    return new


def renamed_state(data, renamed):
    """The state with each song's path changed according to renamed."""
    r = lambda rel: renamed.get(rel, rel)
    return dict(data, order=[r(x) for x in data.get("order", [])],
                playlists={k: [r(x) for x in v] for k, v in data.get("playlists", {}).items()},
                meta={r(k): v for k, v in data.get("meta", {}).items()})


def fetch_missing(folder, pending, progress=lambda text: None, live=None):
    """Downloads from YouTube the backup's songs that are not in the folder, each one to the path it had in the
    backup (as .mp3), and puts them back in the backup's order and playlists. Returns the lines saying what happened."""
    theirs, missing = pending["theirs"], pending["missing"]
    meta = theirs.get("meta", {})
    renamed, got, failed, outdated = {}, 0, [], False
    try:
        for n, rel in enumerate(missing, 1):
            m = meta.get(rel) or {}
            title, artist = m.get("title") or song_title(rel), m.get("artist")
            label = " - ".join(p for p in (artist, title) if p)
            item = {"id": "backup:" + rel, "url": None, "name": title, "mbtitle": title, "dur": None,
                    "search": " ".join(p for p in (artist, title) if p), "title": None, "channel": None}
            tmp = tempfile.mkdtemp(prefix="sarau-dl-")
            try:
                dest, _hint = yt_download(item, tmp, tmp,
                                          lambda txt: progress(f"[{n}/{len(missing)}] {label} — {txt}"))
                new = free_path(folder, rel)
                os.makedirs(os.path.dirname(os.path.join(folder, new)), exist_ok=True)
                shutil.move(dest, os.path.join(folder, new))
                if new != rel:
                    renamed[rel] = new
                got += 1
            except Exception as err:  # not found, network, yt-dlp…
                failed.append((label, str(err)))
                outdated = outdated or (isinstance(err, YtDlpError) and not YT_NOT_OUTDATED.search(str(err)))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    except KeyboardInterrupt:
        failed.append((_("the rest"), _("interrupted")))
    finally:
        progress(None)
    if got:
        with live.lock if live else contextlib.nullcontext():
            if live:  # what is in memory goes to disk first, to be merged too
                live.save()
                live.save_session()
            mine = renamed_state(read_json(state_file(folder)), renamed)
            merged = merge_state(mine, renamed_state(theirs, renamed), folder)
            with open(state_file(folder) + ".tmp", "w", encoding="utf-8") as f:
                json.dump(merged, f, ensure_ascii=False, indent=1)
            os.replace(state_file(folder) + ".tmp", state_file(folder))
            sess = read_json(session_file(folder))
            if renamed and sess.get("queues"):
                for q in sess["queues"].values():
                    q["order"] = [renamed.get(r, r) for r in q.get("order", [])]
                    q["song"] = renamed.get(q.get("song"), q.get("song"))
                with open(session_file(folder) + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(sess, f, ensure_ascii=False, indent=1)
                os.replace(session_file(folder) + ".tmp", session_file(folder))
            if live:
                live.reload()
    lines = [_n("{got} of {n} missing song downloaded, back in its playlists.",
                "{got} of {n} missing songs downloaded, back in their playlists.", len(missing),
                got=got)]
    if failed:
        lines.append(_("Could not download:"))
        lines += [f"  {label}  ({err})" for label, err in failed]
    if outdated:
        cmd = ytdlp_update_cmd()
        lines.append(_("yt-dlp may be outdated; update it with: {cmd}",
                       cmd=" ".join(cmd) if cmd else install_hint("yt-dlp")))
    return lines


def restore(path, folder, progress=lambda text: None, live=None):
    """Restores the backup into folder. Returns (the lines saying what was restored, pending), pending being
    what fetch_missing needs to download the backup's songs that are not in the folder (None if there are none).
    live is the Player of the sarau that is open on folder: what it has in memory is saved first and the
    restored playlists, stats and queues go straight into it (otherwise it would overwrite them when saving)."""
    path = os.path.expanduser(path)
    try:
        tar = tarfile.open(path, "r:*")
    except OSError as e:
        raise Failed(_("Could not read {file}: {err}", file=path, err=e.strerror or e))
    except tarfile.TarError:
        raise Failed(_("{file} is not a sarau backup (made with sarau --backup).", file=path))
    with tar:
        members = {m.name: m for m in tar.getmembers() if m.isfile()}

        def load(name):
            if name not in members:
                return {}
            try:
                data = json.load(tar.extractfile(members[name]))
                return data if isinstance(data, dict) else {}
            except ValueError:
                return {}
        manifest = load("manifest.json")
        if not manifest.get("sarau_backup"):
            raise Failed(_("{file} is not a sarau backup (made with sarau --backup).", file=path))
        if manifest["sarau_backup"] > FORMAT:
            raise Failed(_("This backup was made by a newer sarau. Update sarau to restore it."))
        os.makedirs(folder, exist_ok=True)
        lyr_dir = os.path.dirname(lyrics_path(folder, os.path.join(folder, "x")))
        got = {"songs": 0, "songs_had": 0, "lyrics": 0, "covers": 0}
        old = manifest["sarau_backup"] < 2
        pre = lambda kind: OLD_PREFIX[kind] if old else kind
        total = sum(1 for n in members if n.startswith(pre("songs") + "/"))
        n = 0
        try:
            for name, m in members.items():
                for base, kind in ((folder, "songs"), (lyr_dir, "lyrics"), (COVER_DIR, "covers")):
                    rel = safe_member(name, pre(kind))
                    if rel is None:
                        continue
                    if kind == "songs":
                        if os.path.splitext(rel)[1].lower() not in EXTS:
                            break
                        n += 1
                        progress(_("Restoring the songs: {n} of {total}", n=n, total=total))
                    if write_new(tar, m, os.path.join(base, rel)):
                        got[kind] += 1
                    elif kind == "songs":
                        got["songs_had"] += 1
                    break
        except (OSError, tarfile.TarError) as e:
            raise Failed(_("Could not restore: {err}", err=getattr(e, "strerror", None) or e))
        finally:
            if total:
                progress(None)
        with live.lock if live else contextlib.nullcontext():
            theirs, new_lists, new_queues, new_stats = merge_all(tar, members, load, folder, live)
    cfg = load_config()
    if manifest.get("lang") and not cfg.get("lang"):
        cfg["lang"] = manifest["lang"]
        try:
            save_config(cfg)
        except OSError:
            pass
    have = {os.path.relpath(p, folder) for p in find_songs(folder)}
    missing = list(dict.fromkeys(r for r in theirs.get("order", []) if r not in have))
    parts = [text for k, text in (
        (got["songs"], _n("{n} song", "{n} songs", got["songs"])),
        (new_lists, _n("{n} playlist", "{n} playlists", new_lists)),
        (got["lyrics"], _n("{n} lyrics file", "{n} lyrics files", got["lyrics"])),
        (got["covers"], _n("{n} cover", "{n} covers", got["covers"])),
        (new_stats, _("the listening stats")),
        (new_queues, _("where each queue stopped"))) if k]
    lines = [_("Restored into {dir}: {what}.", dir=short_path(folder), what=", ".join(parts)) if parts else
             _("Nothing new to restore: everything in the backup is already in {dir}.", dir=short_path(folder))]
    if got["songs_had"]:
        lines.append(_n("{n} song was already in the folder and was kept as it was.",
                        "{n} songs were already in the folder and were kept as they were.", got["songs_had"]))
    if missing:
        missing_n = len(missing)
        lines.append(_n("{n} song from the backup is not in the folder (the backup has no music files: copy them into "
                        "the folder with the same names, or make the backup with --with-songs).",
                        "{n} songs from the backup are not in the folder (the backup has no music files: copy them into "
                        "the folder with the same names, or make the backup with --with-songs).", missing_n)
                        if not total else
                        _n("{n} song from the backup is not in the folder.", "{n} songs from the backup are not in the folder.",
                           missing_n))
    return lines, ({"theirs": theirs, "missing": missing} if missing else None)
