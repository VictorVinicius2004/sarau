"""--uninstall: remove o sarau e o que ele criou (as músicas ficam)."""

import json
import os
import shutil
import sys

from .config import CONFIG_FILE, PROGRAM, STATE_DIR
from .i18n import _, is_yes, _n
from .library import other_instance, saved_music_dir, short_path
from .covers import COVER_DIR


# --- --uninstall: remove o sarau e o que ele criou (as músicas ficam) ---
def tree_size(path):
    if os.path.islink(path) or os.path.isfile(path):
        return os.lstat(path).st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", _("."))
        n /= 1024


def in_git_checkout(path):
    d = os.path.dirname(os.path.realpath(path))
    while d and d != os.path.dirname(d):
        if os.path.isdir(os.path.join(d, ".git")):
            return d
        d = os.path.dirname(d)
    return None


def program_paths():
    """(caminhos do comando a apagar, pasta do código-fonte que fica, se for um clone do git)."""
    me = os.path.realpath(PROGRAM)
    found, keep_src = [], None
    for c in {shutil.which("sarau"), os.path.abspath(sys.argv[0])}:
        if not c or not os.path.lexists(c):
            continue
        real = os.path.realpath(c)
        if real != me:
            continue  # outro programa com o mesmo nome: não é este
        src = in_git_checkout(real)
        if os.path.islink(c):
            found.append(c)  # o link sai; o arquivo apontado só sai se não for um clone do git
            if not src:
                found.append(real)
        elif src:
            keep_src = src  # rodando direto do clone: o código fica
        else:
            found.append(c)
        keep_src = keep_src or src
    return sorted(set(found)), keep_src


def run_uninstall(opts):
    data = STATE_DIR
    groups = []  # (rótulo, [caminhos], manter?)

    def add(label, paths, keep):
        paths = [x for x in paths if os.path.lexists(x)]
        if paths:
            groups.append((label, paths, keep))

    prog, src = program_paths()
    add(_("the sarau command"), prog, opts.keep_program)
    add(_("translations"), [os.path.join(data, "lang")], opts.keep_program)
    library = [os.path.join(data, f) for f in (os.listdir(data) if os.path.isdir(data) else [])
               if f.endswith((".json", ".pid", ".log", ".tmp"))]
    add(_("playlists, song order, the artist/album of each song and the listening stats"), library, opts.keep_playlists)
    add(_("lyrics"), [os.path.join(data, "letras")], opts.keep_lyrics)
    add(_("album covers"), [COVER_DIR], opts.keep_covers)
    add(_("settings (language and music folder)"),
        [os.path.dirname(CONFIG_FILE)], opts.keep_settings)
    ytdlp = shutil.which("yt-dlp")
    if ytdlp and not os.path.realpath(ytdlp).startswith("/usr/"):  # o que o install.sh baixou, não o do sistema
        add(_("yt-dlp (it is a separate program; only with --remove-yt-dlp)"), [ytdlp], not opts.remove_yt_dlp)

    # pastas de músicas conhecidas (para dizer que elas ficam)
    folders = set()
    if saved_music_dir():
        folders.add(saved_music_dir())
    for f in library:
        try:
            with open(f, encoding="utf-8") as fh:
                folder = json.load(fh).get("folder")
            if folder and os.path.isdir(folder):
                folders.add(folder)
        except (OSError, ValueError, AttributeError):
            pass

    gone = [g for g in groups if not g[2]]
    kept = [g for g in groups if g[2]]
    if not gone:
        print(_("Nothing to remove."))
        return 0
    for folder in folders:
        if os.path.isdir(folder) and other_instance(folder):
            sys.exit(_("sarau is open (on {dir}). Close it before uninstalling.",
                       dir=short_path(folder)))
    print(_("These will be deleted:"))
    for label, paths, _keep in gone:
        print(f"  ✘ {label} — {human_size(sum(tree_size(x) for x in paths))}")
        for x in sorted(paths):
            print(f"      {short_path(x)}")
    if kept:
        print(_("These stay:"))
        for label, paths, _keep in kept:
            print(f"  ✔ {label}")
    print(_("Your music files stay where they are:"))
    for folder in sorted(folders) or [_("(no music folder known)")]:
        print(f"  ♫ {short_path(folder)}")
    if src:
        print(_("The source code in {dir} stays (it is a git clone; delete that folder yourself if you want).",
                dir=short_path(src)))
    if not opts.keep_playlists and any(f.endswith(".json") for f in library):
        print(_("Tip: to keep your playlists in a file before, use: sarau --export all -o songs.txt"))
    if opts.dry_run:
        print(_("Dry run: nothing was deleted."))
        return 0
    if not opts.yes:
        if not sys.stdin.isatty():
            sys.exit(_("Confirm with -y to uninstall without a terminal."))
        sys.stdout.write(_("Delete them? This can't be undone. (y/n): "))
        sys.stdout.flush()
        try:
            ans = input()
        except (EOFError, KeyboardInterrupt):
            ans = ""
        if not is_yes(ans):
            print(_("Nothing was deleted."))
            return 1
    errors = 0
    for label, paths, _keep in gone:
        for x in paths:
            try:
                if os.path.isdir(x) and not os.path.islink(x):
                    shutil.rmtree(x)
                else:
                    os.remove(x)
            except OSError as e:
                errors += 1
                print(_("Could not delete {path}: {err}",
                        path=short_path(x), err=e.strerror or e), file=sys.stderr)
    for d in (data, os.path.dirname(CONFIG_FILE)):  # pastas que ficaram vazias
        try:
            os.rmdir(d)
        except OSError:
            pass
    if errors:
        print(_n("Done, with {n} error.", "Done, with {n} errors.", errors))
        return 1
    print(_("Done. sarau was removed; your music stays.")
          if not opts.keep_program else _("Done."))
    return 0
