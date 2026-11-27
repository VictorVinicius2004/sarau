#!/bin/sh
# sarau installer: installs the dependencies with your distribution's package manager
# and puts the "sarau" command in ~/.local/bin (sarau itself needs no root).
#
#   ./install.sh               install the dependencies and sarau
#   ./install.sh --link        use a link to this file (for people who edit the code and use git pull)
#   ./install.sh --no-deps     only install sarau
#   ./install.sh --dry-run     show what it would do, without changing anything
#   ./install.sh -y            don't ask, answer yes to everything
#   ./install.sh --uninstall   remove the sarau command (your music and sarau's data stay)
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
SRC="$HERE/sarau"
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
DEST="$BIN/sarau"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/sarau"
LANG_DST="$DATA/lang"   # translations (the program also looks next to itself, for --link)
YTDLP_URL="https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"

LINK=0 DEPS=1 DRY=0 YES=0
for arg in "$@"; do
    case "$arg" in
        --link) LINK=1 ;;
        --no-deps|--sem-dependencias) DEPS=0 ;;
        --dry-run|--simular) DRY=1 ;;
        -y|--yes|--sim) YES=1 ;;
        --uninstall|--desinstalar)
            if [ -e "$DEST" ] || [ -L "$DEST" ]; then
                rm -f "$DEST"
                echo "Removed: $DEST"
            else
                echo "sarau is not installed in $DEST."
            fi
            for f in "$HERE"/lang/*.json; do  # only the translations that came with sarau
                [ -f "$f" ] && rm -f "$LANG_DST/$(basename "$f")"
            done
            rmdir "$LANG_DST" 2>/dev/null || true
            echo "Your music and sarau's data ($DATA) stay where they are."
            echo "To also remove the playlists, lyrics, covers and settings, use: sarau --uninstall (before this one)"
            exit 0 ;;
        -h|--help|--ajuda) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg (see ./install.sh --help)" >&2; exit 2 ;;
    esac
done

say() { printf '%s\n' "$*"; }
run() {  # show and run (or only show, with --dry-run)
    say "  \$ $*"
    [ "$DRY" = 1 ] || "$@"
}
ask() {  # y/n question (yes with -y)
    [ "$YES" = 1 ] && return 0
    [ "$DRY" = 1 ] && return 0
    printf '%s (y/n) ' "$1"
    read -r ans </dev/tty || return 1
    case "$ans" in [yYsS]*) return 0 ;; *) return 1 ;; esac
}
have() { command -v "$1" >/dev/null 2>&1; }

[ -f "$SRC" ] && [ -f "$HERE/src/sarau/__main__.py" ] ||
    { say "Could not find sarau's code next to install.sh ($SRC and $HERE/src/sarau)." >&2; exit 1; }
# builds the zipapp: python3 -c "$ZIPAPP" SOURCE_FOLDER OUTPUT_FILE
ZIPAPP='import sys, zipapp
zipapp.create_archive(sys.argv[1], sys.argv[2], interpreter="/usr/bin/env python3", main="sarau.__main__:main",
                      filter=lambda p: "__pycache__" not in p.parts, compressed=True)'

# --- Python ---
if ! have python3; then
    say "sarau needs Python 3 (3.9 or newer). Install your distribution's python3 package." >&2
    exit 1
fi
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    say "sarau needs Python 3.9 or newer (this is $(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])'))." >&2
    exit 1
fi

# --- dependencies ---
SUDO=""
if [ "$(id -u)" != 0 ]; then
    if have sudo; then SUDO=sudo; elif have doas; then SUDO=doas; fi
fi

# PM = package manager; PKGS = packages; YT_OWN = 1 when the distribution's yt-dlp is usually too old
PM="" PKGS="" YT_OWN=0
if have pacman; then
    PM="pacman -S --needed"; PKGS="mpv ffmpeg yt-dlp python-pillow python-numpy python-dbus python-gobject"
elif have apt-get; then
    PM="apt-get install -y"; PKGS="mpv ffmpeg python3-pil python3-numpy python3-dbus python3-gi"; YT_OWN=1
elif have dnf; then
    PM="dnf install -y"; PKGS="mpv /usr/bin/ffprobe yt-dlp python3-pillow python3-numpy python3-dbus python3-gobject"
elif have zypper; then
    PM="zypper install -y"; PKGS="mpv /usr/bin/ffprobe yt-dlp python3-Pillow python3-numpy python3-dbus-python python3-gobject"
elif have xbps-install; then
    PM="xbps-install -Sy"; PKGS="mpv ffmpeg yt-dlp python3-Pillow python3-numpy python3-dbus python3-gobject"
elif have apk; then
    PM="apk add"; PKGS="mpv ffmpeg yt-dlp py3-pillow py3-numpy py3-dbus py3-gobject3 ncurses-terminfo-base"
elif have emerge; then
    PM="emerge --noreplace"; PKGS="media-video/mpv media-video/ffmpeg net-misc/yt-dlp dev-python/pillow dev-python/numpy dev-python/dbus-python dev-python/pygobject"
fi

if [ "$DEPS" = 1 ]; then
    say "== Dependencies"
    say "   mpv (plays the songs), ffmpeg (durations and audio bars), yt-dlp (downloads from YouTube),"
    say "   Pillow (album covers), numpy (audio bars), and dbus-python and PyGObject (media keys,"
    say "   headphone buttons and the player in the taskbar and lock screen)."
    if ! python3 -c 'import curses' 2>/dev/null; then
        say "   Warning: this system's Python has no curses module. Install it with your package manager."
    fi
    if [ -z "$PM" ]; then
        say "   Unknown package manager. Install these yourself: mpv, ffmpeg, yt-dlp,"
        say "   and Pillow and numpy for Python 3 (the last three are optional)."
    elif [ "$(id -u)" != 0 ] && [ -z "$SUDO" ]; then
        say "   No sudo/doas: run as root, or install these yourself: $PKGS"
    elif ask "   Install with: $SUDO ${PM%% *} $PKGS ?"; then
        if [ "$PM" = "apt-get install -y" ]; then run $SUDO apt-get update; fi
        # shellcheck disable=SC2086
        run $SUDO $PM $PKGS || say "   Some package could not be installed; sarau works without the optional ones."
    fi
    # yt-dlp: Debian/Ubuntu's is usually too old for today's YouTube; the official build goes to
    # ~/.local/bin and sarau itself updates it when YouTube changes
    if [ "$YT_OWN" = 1 ] || ! have yt-dlp; then
        if ask "   Download the newest official yt-dlp to $BIN?"; then
            run mkdir -p "$BIN"
            ok=0
            if have curl; then
                run curl -fL --progress-bar -o "$BIN/yt-dlp.tmp" "$YTDLP_URL" && ok=1
            elif have wget; then
                run wget -q -O "$BIN/yt-dlp.tmp" "$YTDLP_URL" && ok=1
            else
                say "   No curl or wget: download $YTDLP_URL to $BIN/yt-dlp yourself."
            fi
            if [ "$ok" = 1 ]; then
                run mv "$BIN/yt-dlp.tmp" "$BIN/yt-dlp"
                run chmod +x "$BIN/yt-dlp"
            else
                rm -f "$BIN/yt-dlp.tmp"
                say "   Could not download yt-dlp (no internet?). sarau works, it just can't download songs."
            fi
        fi
    fi
fi

# --- sarau ---
say "== sarau"
run mkdir -p "$BIN"
if [ -L "$DEST" ] && [ "$(readlink -f "$DEST")" = "$(readlink -f "$SRC")" ]; then
    say "   $DEST is already a link to this file (left as it is)."
elif [ "$LINK" = 1 ]; then
    run ln -sf "$SRC" "$DEST"
else
    # the code is in src/sarau/; it goes into one executable file (a zipapp: a .zip that Python runs)
    say "  \$ (zipapp) $HERE/src -> $DEST"
    [ "$DRY" = 1 ] || python3 -c "$ZIPAPP" "$HERE/src" "$DEST.new"
    run chmod 755 "$DEST.new"
    run mv -f "$DEST.new" "$DEST"
    # translations: a copied sarau can't see the lang/ folder next to it, so they go to the data folder
    if ls "$HERE"/lang/*.json >/dev/null 2>&1; then
        run mkdir -p "$LANG_DST"
        run cp "$HERE"/lang/*.json "$LANG_DST/"
    fi
fi
[ "$DRY" = 1 ] || chmod +x "$SRC" 2>/dev/null || true

# --- PATH ---
case ":$PATH:" in
    *":$BIN:"*) ;;
    *)
        say ""
        say "Warning: $BIN is not in your PATH, so the sarau command can't be found yet."
        case "$(basename "${SHELL:-sh}")" in
            fish) say "   Run once:  fish_add_path $BIN" ;;
            zsh) say "   Run:  echo 'export PATH=\"$BIN:\$PATH\"' >> ~/.zshrc  and open a new terminal" ;;
            *) say "   Run:  echo 'export PATH=\"$BIN:\$PATH\"' >> ~/.bashrc  and open a new terminal" ;;
        esac ;;
esac

# --- final check ---
say ""
missing=""
for c in mpv ffprobe yt-dlp; do have "$c" || [ -x "$BIN/$c" ] || missing="$missing $c"; done
python3 -c 'import PIL' 2>/dev/null || missing="$missing Pillow"
python3 -c 'import numpy' 2>/dev/null || missing="$missing numpy"
python3 -c 'import dbus, gi' 2>/dev/null || missing="$missing dbus-python/PyGObject"
if [ "$DRY" = 1 ]; then
    say "Dry run: nothing was changed."
elif "$DEST" --help >/dev/null 2>&1; then
    say "Done! Open it with: sarau   (or sarau FOLDER). Inside it, press ? to see the shortcuts."
    say "The interface is in English; for Portuguese run once: sarau --lang pt   (sarau --lang list shows them all)"
else
    say "sarau was copied, but I could not run it: see the error with  $DEST --help" >&2
fi
if [ -n "$missing" ]; then
    case "$missing" in
        *mpv*) say "mpv is missing; without it sarau plays nothing:$missing" ;;
        *) say "Not installed yet (optional):$missing" ;;
    esac
fi
