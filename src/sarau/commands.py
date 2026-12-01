"""Commands typed inside sarau after ":" — the same ones as on the command line (--export, --import,
--backup, --restore, --lang), without having to close sarau.

  :export TARGET [-o FILE] [--with-songs]   a song list (all, unlisted, a playlist, an album or an artist); with
                               --with-songs, a folder with the list and the music files
  :import FILE                 downloads the missing songs (in the Download queue) and fills in the playlists
  :backup [FILE] [--with-songs]
  :restore FILE                into the open music folder; what is open is merged, nothing is overwritten
                               (then offers to download from YouTube the songs that are not in the folder)
  :lang CODE                   the language for the next time sarau opens ("list" shows the installed ones)
  :help

Paths are relative to the folder sarau was opened from, like on the command line. Quotes are optional
("My playlist" or My playlist), and Tab completes the command and the file names."""

import glob
import os
import shlex
import shutil
import threading

from .backup import default_name, download_question, fetch_missing, make_backup, restore
from .config import load_config, save_config
from .i18n import _, _n, available_langs, is_yes, LANG, match_lang
from .library import Failed, install_hint, safe_filename, short_path
from .transfer import (entry_item, entry_key, export_folder, owned_songs, read_list, write_export,
                       write_export_with_songs)

COMMANDS = {  # name: (how to use it, what it does)
    "export": (_(":export TARGET [-o FILE] [--with-songs]"),
               _("saves a song list to a text file: all, unlisted (the songs without a playlist), or the name of a "
                 "playlist, album or artist "
                 "(--with-songs: a folder with the list and the music files)")),
    "import": (_(":import FILE"),
               _("downloads the songs on a list that you don't have yet and creates/completes its playlists")),
    "backup": (_(":backup [FILE] [--with-songs]"),
               _("saves playlists, stats, lyrics, covers and where each queue stopped in one file "
                 "(--with-songs: the music files too)")),
    "restore": (_(":restore FILE"),
                _("puts a backup back into this music folder, without overwriting what is already here")),
    "lang": (_(":lang CODE"), _("interface language for the next time sarau opens (list shows the installed ones)")),
    "help": (_(":help"), _("shows this list")),
}
ALIASES = {"exportar": "export", "importar": "import", "restaurar": "restore", "idioma": "lang",
           "language": "lang", "ajuda": "help", "?": "help"}


def split(text):
    """The words of the command; quotes group words ("My playlist"), even without the closing one."""
    for t in (text, text + '"', text + "'"):
        try:
            return shlex.split(t)
        except ValueError:
            pass
    return text.split()


def may_write(ui, path):
    """False if the file already exists and the user doesn't want to replace it."""
    if not os.path.exists(path):
        return True
    if is_yes(ui.prompt(_("{file} already exists. Replace it? (y/n): ", file=short_path(path)))):
        return True
    ui.say(_("Cancelled: {file} stays as it was.", file=short_path(path)))
    return False


def path_arg(words, usage):
    if not words:
        raise Failed(_("Say which file: {usage}", usage=usage))
    return os.path.abspath(os.path.expanduser(" ".join(words)))


def run(ui, text):
    words = split(text.strip().lstrip(":"))
    if not words:
        return
    name = words[0].lstrip("-").lower()
    name = ALIASES.get(name, name)
    if name not in COMMANDS:
        ui.say(_("Unknown command: {name}. Commands: {names} (:help explains them).",
                 name=words[0], names=", ".join(COMMANDS)))
        return
    try:
        globals()["cmd_" + name](ui, words[1:])
    except Failed as e:
        ui.say(str(e))


def background(ui, label, work):
    """Runs work(progress) without freezing the screen; its lines show up when it finishes."""
    if ui.task:
        raise Failed(_("Wait for “{task}” to finish first.", task=ui.task["label"]))
    task = ui.task = {"label": label, "progress": ""}

    def go():
        try:
            lines = work(lambda text: task.__setitem__("progress", text or ""))
        except Failed as e:
            lines = [str(e)]
        except Exception as e:  # disk full, no permission…
            lines = [_("{task} failed: {err}", task=label, err=getattr(e, "strerror", None) or e)]
        ui.show_report(label, lines)
        ui.task = None  # after the report, so a question the command left (ui.ask) comes with its result on screen
    threading.Thread(target=go, daemon=True).start()


# --- the commands ---
def cmd_help(ui, words):
    lines = [_("Type : and one of these commands (Tab completes the command and file names; Esc cancels):"), ""]
    for usage, what in COMMANDS.values():
        lines += [usage, "    " + what]
    lines += ["", _("Relative paths start at the folder sarau was opened from ({dir}).", dir=short_path(os.getcwd()))]
    ui.show_report(_("Commands"), lines)


def cmd_export(ui, words):
    with_songs = "--with-songs" in words
    words = [w for w in words if w != "--with-songs"]
    target, output, n = [], None, 0
    while n < len(words):
        w = words[n]
        if w in ("-o", "--output"):
            output = " ".join(words[n + 1:]) or None
            break
        if w.startswith("--output="):
            output = " ".join([w.split("=", 1)[1]] + words[n + 1:])
            break
        target.append(w)
        n += 1
    target = " ".join(target)
    if not target:
        raise Failed(_("Say what to export: {usage}  (TARGET: all, unlisted, a playlist, an album or an artist)",
                       usage=COMMANDS["export"][0]))
    pl = ui.pl
    if with_songs:
        folder, list_file = export_folder(output or safe_filename(target))
        if not may_write(ui, list_file):
            return
        background(ui, _("Export"), lambda progress: [write_export_with_songs(pl.lib, target, folder, progress)])
        return
    output = os.path.abspath(os.path.expanduser(output or safe_filename(target) + ".txt"))
    if not may_write(ui, output):
        return
    background(ui, _("Export"), lambda progress: [write_export(pl.lib, target, short_path(output))])


def cmd_backup(ui, words):
    with_songs = any(w == "--with-songs" for w in words)
    rest = [w for w in words if w != "--with-songs"]
    output = path_arg(rest, "") if rest else os.path.abspath(default_name(with_songs))
    if os.path.isdir(output):
        output = os.path.join(output, default_name(with_songs))
    if not may_write(ui, output):
        return
    pl = ui.pl
    with pl.lock:  # what is only in memory (the queue's position, the stats) goes into the backup too
        pl.save()
        pl.save_session()
        pl.stats.save()
    background(ui, _("Backup"), lambda progress: make_backup(pl.folder, output, with_songs, progress))


def cmd_restore(ui, words):
    path = path_arg(words, COMMANDS["restore"][0])
    if not os.path.isfile(path):
        raise Failed(_("{file} does not exist.", file=short_path(path)))
    pl = ui.pl

    def work(progress):
        lines, pending = restore(path, pl.folder, progress, live=pl)
        if pending and shutil.which("yt-dlp"):  # asked once the restore is done (ui.ask waits for the task)
            ui.ask(download_question(pending), lambda: background(
                ui, _("Download of the missing songs"),
                lambda progress: fetch_missing(pl.folder, pending, progress, live=pl)))
        elif pending:
            lines.append(_("To download the missing songs from YouTube, install yt-dlp ({hint}) and restore again.",
                           hint=install_hint("yt-dlp")))
        return lines
    background(ui, _("Restore"), work)


def cmd_lang(ui, words):
    langs = available_langs()
    code = " ".join(words)
    if not code or code == "list":
        ui.show_report(_("Languages"), [f"{'*' if c == LANG else ' '} {c:8} {p or _('(built in)')}"
                                        for c, p in sorted(langs.items())]
                       + ["", _("Choose one with: {usage}", usage=COMMANDS["lang"][0])])
        return
    found = match_lang(code)
    if not found:
        raise Failed(_("Language '{code}' is not installed. Installed: {langs}", code=code,
                       langs=", ".join(sorted(langs))))
    cfg = load_config()
    cfg["lang"] = found
    try:
        save_config(cfg)
    except OSError as e:
        raise Failed(_("Could not save the language choice: {err}", err=e))
    ui.say(_("Language saved: {code}. It changes the next time sarau opens.", code=found) if found != LANG else
           _("Language saved: {code}.", code=found))


def cmd_import(ui, words):
    path = path_arg(words, COMMANDS["import"][0])
    sections = read_list(path)
    pl = ui.pl
    with pl.lock:
        owned = owned_songs(pl.lib)
    job = {"file": os.path.basename(path), "total": sum(len(e) for _, e in sections), "have": 0, "got": 0,
           "failed": [], "new": [], "more": {}, "busy": 0, "waiting": {}, "pending": 0}
    placed, todo = [], []
    for playlist, entries in sections:
        slots = [None] * len(entries)
        for pos, e in enumerate(entries):
            key = entry_key(e)
            idx = owned.get(key)
            if idx is not None:
                job["have"] += 1
                slots[pos] = idx
                if playlist:
                    placed.append((playlist, slots, pos))
            else:
                waiting = job["waiting"].setdefault(key, [])
                if not waiting:
                    todo.append(e)
                waiting.append((playlist, slots, pos))
    if any(not e["file"] for e in todo) and not shutil.which("yt-dlp"):
        raise Failed(_("Error: yt-dlp is not installed (it is what downloads the songs). Install it with: {hint}",
                       hint=install_hint("yt-dlp")))
    for playlist, slots, pos in placed:  # the songs already downloaded go into the playlists now
        place(pl, job, playlist, slots, pos)
    with pl.lock:
        job["pending"] = len(todo)
    for e in todo:
        item = entry_item(e)
        key = entry_key(e)
        item["on_done"] = lambda idx, key=key: done(ui, job, key, idx)
        item["on_fail"] = lambda err, e=e, key=key: fail(ui, job, key, e, err)
        if not ui.enqueue(item, quiet=True):  # already in the download queue (another :import)
            fail(ui, job, key, e, _("it was already in the download queue"))
    if todo:
        ui.say(_n("{n} song from {file} joined the download queue", "{n} songs from {file} joined the download queue",
                  len(todo), file=job["file"])
               + (_n(" ({n} was already downloaded)", " ({n} were already downloaded)", job["have"])
                  if job["have"] else "")
               + _(" — the playlists fill in as they download."))
    else:
        finish(ui, job)


def place(pl, job, playlist, slots, pos):
    """Puts the song of slots[pos] in the playlist, in the order it has on the list."""
    new = playlist not in pl.lib.lists
    if pl.insert_in_playlist(playlist, slots[pos], after=[i for i in slots[:pos] if i is not None],
                             before=[i for i in slots[pos + 1:] if i is not None]):
        if new and playlist not in job["new"]:
            job["new"].append(playlist)
        elif playlist not in job["new"]:
            job["more"][playlist] = job["more"].get(playlist, 0) + 1


def done(ui, job, key, idx):
    pl = ui.pl
    with pl.lock:
        job["got"] += 1
        for n, (playlist, slots, pos) in enumerate(job["waiting"].pop(key, [])):
            slots[pos] = idx
            if n:  # the same song a second time on the list
                job["have"] += 1
            if playlist:
                place(pl, job, playlist, slots, pos)
        job["pending"] -= 1
        last = not job["pending"]
    if last:
        finish(ui, job)


def fail(ui, job, key, e, err):
    with ui.pl.lock:
        job["waiting"].pop(key, None)
        job["failed"].append((e, err))
        job["pending"] -= 1
        last = not job["pending"]
    if last:
        finish(ui, job)


def finish(ui, job):
    pl = ui.pl
    failed = job["failed"]
    lines = [_n("{n} song on the list: ", "{n} songs on the list: ", job["total"])
             + _n("{n} downloaded", "{n} downloaded", job["got"]) + ", "
             + _n("{n} was already downloaded", "{n} were already downloaded", job["have"])
             + (_(", {n} with errors", n=len(failed)) if failed else "") + "."]
    for name in job["new"]:
        k = len(pl.lib.lists.get(name, []))
        lines.append(_n("Playlist created: “{name}” ({n} song).", "Playlist created: “{name}” ({n} songs).", k,
                        name=name))
    for name, k in job["more"].items():
        lines.append(_n("Playlist “{name}”: {n} new song.", "Playlist “{name}”: {n} new songs.", k, name=name))
    if failed:
        lines.append(_("Could not download (fix the name in the file and import again; downloaded songs are skipped):"))
        lines += ["  " + _("line {n}: {text}  ({err})", n=e["n"], text=e["line"], err=err) for e, err in failed]
    title = _("Import of {file}", file=job["file"])
    if failed:
        ui.show_report(title, lines)
    else:
        ui.say(" ".join(lines))


# --- Tab completion ---
def complete(text):
    """Completes the command name (first word) or the file name being typed (the last word, or what comes
    after a quote that is still open)."""
    lead = len(text) - len(text.lstrip(": "))
    body = text[lead:]
    if " " not in body:
        hits = [c for c in COMMANDS if c.startswith(body.lower())]
        if len(hits) == 1:
            return text[:lead] + hits[0] + " "
        start = os.path.commonprefix(hits)
        return text[:lead] + (start if len(start) > len(body) else body)
    if body.count('"') % 2:
        cut = body.rindex('"')
        head, last, quoted = body[:cut], body[cut + 1:], True
    else:
        head, last = body.rsplit(" ", 1)
        head, quoted = head + " ", False
    typed = os.path.expanduser(last)
    hits = sorted(glob.glob(glob.escape(typed) + "*"))
    if not hits:
        return text
    if len(hits) == 1:
        new = hits[0] + ("/" if os.path.isdir(hits[0]) else "")
    else:
        new = os.path.commonprefix(hits)
        if len(new) <= len(typed):
            return text
    finished = len(hits) == 1 and not os.path.isdir(hits[0])
    if last.startswith("~"):  # keeps the ~ that was typed
        new = short_path(new)
    if quoted or " " in new:
        return text[:lead] + head + '"' + new + ('" ' if finished else "")
    return text[:lead] + head + new + (" " if finished else "")
