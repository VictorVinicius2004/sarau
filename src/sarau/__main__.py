"""sarau — terminal music player: queue, playlists, artists, albums, covers, lyrics and YouTube.

Usage: sarau [FOLDER] [-a] [-f NAME | -b ARTIST | -l ALBUM] [--lang CODE]
       sarau [FOLDER] --export TARGET [-o FILE] [--with-songs]   (TARGET: all, unlisted, a playlist, an album or an artist;
                                                    --with-songs: a folder with the list and the music files)
       sarau [FOLDER] --import FILE
       sarau [FOLDER] --backup [FILE] [--with-songs]   (everything saved, in one file)
       sarau --restore FILE                            (into the default music folder)
       (inside sarau, : runs export, import, backup and restore without closing it; :help lists them)
       -a   start in shuffle mode (also --shuffle)
       -f   start playing a saved playlist (also --playlist)
       -b   play only one artist, e.g.: sarau -b "system of"  (also --artist)
       -l   play only one album, e.g.: sarau -l toxicity      (also --album)
       --lang CODE   interface language (e.g. en, pt_BR; "list" shows the installed ones); it is remembered
       --music-dir FOLDER   choose the default music folder (it is remembered; asked on the first run)
       (FOLDER uses another folder only this time; without -f/-b/-l, continues the last queue, paused)

Uses mpv to play, MusicBrainz for artist/album, the Cover Art Archive for covers,
lrclib.net for lyrics and yt-dlp to download from YouTube. MIT license.
"""
import sys

if sys.version_info < (3, 9):
    sys.exit("sarau needs Python 3.9 or newer (this is %d.%d)." % sys.version_info[:2])

import argparse
import os
import shutil
import signal

try:
    import curses
except ImportError:
    sys.exit("This system's Python has no curses module (sarau's screen). "
             "Install your distribution's Python curses package (e.g. python3-curses).")

try:  # to draw the album cover in the terminal (optional)
    from PIL import Image
except ImportError:
    Image = None

from .config import load_config, save_config, STATE_DIR
from .i18n import _, available_langs, LANG, match_lang
from .library import (
    ask_music_dir,
    find_songs,
    install_hint,
    load_state,
    make_music_dir,
    other_instance,
    pid_file,
    saved_music_dir,
    set_music_dir,
    short_path,
)
from .covers import graphics_supported, KITTY_CLEAR
from .player import Player
from .ui import UI
from .transfer import run_export, run_import
from .mpris import start_mpris
from .uninstall import run_uninstall
from .backup import run_backup, run_restore


def main():
    ap = argparse.ArgumentParser(prog="sarau", description=_("Plays the songs in a folder as a queue."))
    saved = saved_music_dir()
    ap.add_argument("music_folder", nargs="?", default=None, metavar=_("FOLDER"),
                    help=_("use another music folder, only this time (the saved one is: {dir})",
                           dir=short_path(saved))
                    if saved else _("music folder (the first one you use is saved as the default)"))
    ap.add_argument("--music-dir", metavar=_("FOLDER"),
                    help=_("choose the default music folder (it is remembered)"))
    # the old Portuguese names still work (without showing up in the help)
    old = {"--aleatorio": "--shuffle", "--faixa": "--playlist", "--banda": "--artist"}
    sys.argv[1:] = [next((new + a[len(o):] for o, new in old.items() if a == o or a.startswith(o + "=")), a)
                    for a in sys.argv[1:]]
    ap.add_argument("-a", "--shuffle", dest="shuffle", action="store_true",
                    help=_("start in shuffle mode"))
    ap.add_argument("-f", "--playlist", dest="playlist", metavar=_("NAME"),
                    help=_("start playing a saved playlist"))
    ap.add_argument("-b", "--artist", dest="artist", metavar=_("NAME"),
                    help=_("play only one artist's songs (part of the name is enough)"))
    ap.add_argument("-l", "--album", dest="album", metavar=_("NAME"),
                    help=_("play only one album's songs (part of the name is enough)"))
    ap.add_argument("--export", metavar=_("TARGET"),
                    help=_("save the song list to a text file: all, unlisted (the songs without a playlist), or the name "
                           "of a playlist, album or artist"))
    ap.add_argument("-o", "--output", metavar=_("FILE"),
                    help=_("file for --export (default: print on the screen); with --with-songs, the folder"))
    ap.add_argument("--import", dest="import_list", metavar=_("FILE"),
                    help=_("download the songs on a list (skips the ones already downloaded); creates/completes its playlists"))
    bk = ap.add_argument_group(_("backup"),
                               _("--backup saves in a single file everything sarau keeps about the music folder: "
                                 "playlists, song order, artist/album of each song, listening stats, where each "
                                 "queue stopped, lyrics and covers. --restore puts it back into the default music "
                                 "folder (choose it first with --music-dir), without overwriting what is already there."))
    bk.add_argument("--backup", nargs="?", const="", metavar=_("FILE"),
                    help=_("create the backup (default: sarau-backup-DATE.tar.gz in the current folder)"))
    bk.add_argument("--with-songs", action="store_true",
                    help=_("also take the music files: in the backup (it gets as big as the folder) or, with "
                           "--export, in a folder together with the list"))
    bk.add_argument("--restore", metavar=_("FILE"), help=_("restore a backup made with --backup"))
    un = ap.add_argument_group(_("uninstalling"),
                               _("--uninstall removes sarau and everything it created, except your music files. "
                                 "The --keep-* options keep parts of it."))
    un.add_argument("--uninstall", action="store_true",
                    help=_("remove sarau, its data and settings (your music files are never deleted)"))
    un.add_argument("--keep-playlists", action="store_true",
                    help=_("keep playlists, song order, the artist/album of each song and the listening stats"))
    un.add_argument("--keep-lyrics", action="store_true", help=_("keep the saved lyrics"))
    un.add_argument("--keep-covers", action="store_true", help=_("keep the downloaded album covers"))
    un.add_argument("--keep-settings", action="store_true",
                    help=_("keep the settings (language and music folder)"))
    un.add_argument("--keep-program", action="store_true",
                    help=_("keep the sarau command itself (to only reset its data)"))
    un.add_argument("--remove-yt-dlp", action="store_true",
                    help=_("also remove the yt-dlp in ~/.local/bin (the one install.sh downloads)"))
    un.add_argument("--dry-run", action="store_true", help=_("only show what would be deleted"))
    un.add_argument("-y", "--yes", action="store_true", help=_("don't ask for confirmation"))
    ap.add_argument("--lang", metavar=_("CODE"),
                    help=_("interface language (e.g. en, pt_BR) — it is remembered; \"list\" shows the installed ones "
                           "(now: {lang})", lang=LANG))
    opts = ap.parse_args()
    if opts.lang:
        langs = available_langs()
        if opts.lang == "list":
            for code, path in sorted(langs.items()):
                print(f"{'*' if code == LANG else ' '} {code:8} {path or _('(built in)')}")
            sys.exit(0)
        found = match_lang(opts.lang)
        if not found:
            sys.exit(_("Language '{code}' is not installed. Installed: {langs}",
                       code=opts.lang, langs=", ".join(sorted(langs))))
        cfg = load_config()
        if cfg.get("lang") != found:
            cfg["lang"] = found
            try:
                save_config(cfg)
            except OSError as e:
                print(_("Could not save the language choice: {err}",
                        err=e), file=sys.stderr)
    keep_opts = (opts.keep_playlists, opts.keep_lyrics, opts.keep_covers, opts.keep_settings, opts.keep_program,
                 opts.remove_yt_dlp, opts.dry_run, opts.yes)
    if any(keep_opts) and not opts.uninstall:
        sys.exit(_("The --keep-*, --remove-yt-dlp, --dry-run and -y options only work together with --uninstall."))
    if opts.uninstall:
        sys.exit(run_uninstall(opts))
    if opts.with_songs and opts.backup is None and not opts.export:
        sys.exit(_("--with-songs only works together with --backup or --export."))
    if opts.restore is not None:
        if opts.backup is not None or opts.export or opts.import_list:
            sys.exit(_("Use --restore alone (not with --backup, --export or --import)."))
        if opts.music_folder:
            sys.exit(_("--restore always goes into the default music folder; to use another one, "
                       "choose it first with: sarau --music-dir FOLDER"))
    if opts.restore is not None and not opts.music_dir:
        sys.exit(run_restore(opts.restore))
    if opts.music_dir:
        folder = os.path.abspath(os.path.expanduser(opts.music_dir))
        err = make_music_dir(folder)
        if err:
            sys.exit(err)
        try:
            set_music_dir(folder)
        except OSError as e:
            sys.exit(_("Could not save the music folder: {err}", err=e))
        print(_("Default music folder: {dir}", dir=short_path(folder)))
        if opts.restore is not None:
            sys.exit(run_restore(opts.restore))
    elif opts.music_folder:
        folder = os.path.abspath(os.path.expanduser(opts.music_folder))
        if not saved and not os.path.isfile(folder) and not make_music_dir(folder):
            set_music_dir(folder)  # first time: the given folder becomes the default
    elif saved:
        folder = saved
    elif opts.export or opts.backup is not None:
        sys.exit(_("No music folder chosen yet. Choose one with: sarau --music-dir FOLDER"))
    else:
        folder = ask_music_dir()
    if not os.path.isdir(folder):
        sys.exit(_("The music folder {dir} does not exist (was it moved, or is the drive not mounted?). "
                   "Choose another one with: sarau --music-dir FOLDER",
                   dir=short_path(folder)))
    if opts.backup is not None:
        if opts.export or opts.import_list:
            sys.exit(_("Use --backup alone (not with --export or --import)."))
        sys.exit(run_backup(folder, opts.backup, opts.with_songs))
    if opts.export and opts.import_list:
        sys.exit(_("Use --export or --import, not both."))
    if opts.output and not opts.export:
        sys.exit(_("-o/--output only works together with --export."))
    if opts.export:
        run_export(folder, opts.export, opts.output, opts.with_songs)
        sys.exit(0)
    if opts.import_list:
        run_import(folder, opts.import_list)
    if not shutil.which("mpv"):
        sys.exit(_("Error: mpv (which plays the songs) is not installed. Install it with: {hint}",
                   hint=install_hint("mpv")))
    songs = find_songs(folder)
    if sum(bool(x) for x in (opts.playlist, opts.artist, opts.album)) > 1:
        sys.exit(_("Use only one of these options: --playlist, --artist or --album."))
    if opts.playlist and opts.playlist not in load_state(folder, songs)[1]:
        sys.exit(_("Playlist '{name}' not found.", name=opts.playlist))
    os.environ.setdefault("ESCDELAY", "25")
    import locale
    if "utf" not in (locale.setlocale(locale.LC_CTYPE) or "").lower().replace("-", ""):
        # "C"/"POSIX" locale (servers, containers): without UTF-8 the screen turns accents and symbols into garbage
        for loc in ("C.UTF-8", "C.utf8", "en_US.UTF-8", "pt_BR.UTF-8"):
            try:
                locale.setlocale(locale.LC_CTYPE, loc)
                break
            except locale.Error:
                pass
    # with -f/-b/-l it opens what was asked; without them, the last queue (or Playlists, the first time).
    # A queue that was played before comes back paused at the song and second where it stopped
    pl = Player(folder, songs, opts.shuffle, opts.playlist, opts.artist, opts.album,
                idle=not (opts.playlist or opts.artist or opts.album))
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(pid_file(folder), "w") as f:  # --import sees that sarau is open
            f.write(str(os.getpid()))
    except OSError:
        pass
    # terminal closed or system shutting down: still save where the queue stopped (the finally below)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, lambda *_a: sys.exit(0))
    start_mpris(pl)  # media keys, wireless headphones, taskbar and lock screen
    try:
        curses.wrapper(lambda scr: UI(scr, pl).run())
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if other_instance(folder) is None:
                os.remove(pid_file(folder))
        except OSError:
            pass
        if Image is not None and graphics_supported():
            sys.stdout.write(KITTY_CLEAR)
            sys.stdout.flush()
        pl.save_session()  # the queue's order and position, to continue from here next time
        pl.mpv.close()
        pl.stats.save()


if __name__ == "__main__":
    main()
