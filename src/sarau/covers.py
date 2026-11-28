"""Album covers (Cover Art Archive) and drawing them in the terminal (kitty protocol)."""

import base64
import fcntl
import io
import os
import struct
import sys
import termios
import time
import urllib.error
import urllib.parse
import urllib.request

try:  # to draw the album cover in the terminal (optional)
    from PIL import Image
except ImportError:
    Image = None

from .config import STATE_DIR
from .meta import http_get, norm
from .musicbrainz import mb_search


# --- album covers (Cover Art Archive, linked to MusicBrainz) ---
COVER_DIR = os.path.join(STATE_DIR, "covers")


def cover_path(artist, album):
    return os.path.join(COVER_DIR, f"{norm(artist)}-{norm(album)}.jpg")


COVER_PX = 500  # size of the downloaded cover (the 250 px ones looked jagged when scaled up)


def cover_small(path):
    """Is the cover one of the old low-resolution ones that hasn't tried to be replaced by the larger one yet?"""
    if os.path.exists(path + ".hd"):
        return False
    try:
        with Image.open(path) as im:
            return max(im.size) < COVER_PX * 0.8
    except Exception:
        return False


def fetch_cover(artist, album, rgid=None, upgrade=False):
    """Downloads the cover (once) and returns its path, or None if the album has no cover.
    With upgrade=True, replaces an old small cover with the larger version (keeps the old one if it fails)."""
    path = cover_path(artist, album)
    if not upgrade and os.path.exists(path):
        return path
    miss = path + ".no-cover"
    if os.path.exists(miss) and time.time() - os.path.getmtime(miss) < 7 * 86400:
        # already tried this week; when upgrading, the cover there is still good: keep it
        return path if upgrade else None
    os.makedirs(COVER_DIR, exist_ok=True)
    if not rgid:
        q = lambda s: s.replace('"', "").replace("’", "'")
        found = mb_search(f'releasegroup:"{q(album)}" AND artist:"{q(artist)}" AND primarytype:album',
                          "release-group").get("release-groups", [])
        found = [g for g in found if (g.get("score") or 0) >= 90] or found[:1]
        same = [g for g in found if norm(g.get("title")) == norm(album)]
        rgid = (same or found or [{}])[0].get("id")
    if rgid:
        try:
            data = http_get(f"https://coverartarchive.org/release-group/{rgid}/front-{COVER_PX}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        else:
            with open(path + ".tmp", "wb") as f:
                f.write(data)
            os.replace(path + ".tmp", path)
            if os.path.exists(miss):  # a "no cover" from an earlier try no longer holds
                os.remove(miss)
            if upgrade:
                open(path + ".hd", "w").close()
            return path
    if upgrade:  # there's no larger version: keep the current one and don't try again
        open(path + ".hd", "w").close()
        return path
    open(miss, "w").close()
    return None


def graphics_supported():
    """Does the terminal show real images (kitty graphics protocol)?
    SARAU_IMAGES=1 forces it on and SARAU_IMAGES=0 forces it off (the old names SARAU_IMAGENS and TOCAR_IMAGENS
    also work)."""
    force = os.environ.get("SARAU_IMAGES") or os.environ.get("SARAU_IMAGENS") or os.environ.get("TOCAR_IMAGENS")
    if force in ("0", "1"):
        return force == "1"
    if os.environ.get("TMUX") or os.environ.get("STY") or os.environ.get("TERM", "").startswith(("screen", "tmux")):
        return False  # tmux/screen don't pass the images through
    return bool(os.environ.get("KONSOLE_VERSION") or os.environ.get("KITTY_WINDOW_ID")
                or os.environ.get("TERM") == "xterm-kitty"
                or os.environ.get("TERM_PROGRAM") in ("WezTerm", "ghostty"))


def cell_pixels():
    """Size of a terminal cell in pixels (width, height), or None if the terminal doesn't report it."""
    try:
        r, c, xp, yp = struct.unpack("HHHH", fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8))
    except OSError:
        return None
    return (xp / c, yp / r) if r and c and xp and yp else None


def kitty_image(path, cols, rows, cell=None):
    """Sequence that draws the image at the cursor position, taking up cols×rows cells.
    The image is sent at the exact size in pixels (resized with smoothing): if the terminal
    had to scale it up by itself, it would look jagged.
    Restores the cursor saved before (with ESC 7), so curses doesn't get lost."""
    cw, ch = cell or (10, 20)
    im = Image.open(path).convert("RGB").resize((round(cols * cw), round(rows * ch)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    data = base64.standard_b64encode(buf.getvalue()).decode()
    parts = [data[i:i + 4096] for i in range(0, len(data), 4096)]
    out = []
    for n, part in enumerate(parts):
        head = f"a=T,f=100,c={cols},r={rows},C=1,q=2," if n == 0 else "q=2,"
        out.append(f"\033_G{head}m={int(n < len(parts) - 1)};{part}\033\\")
    out.append("\0338")
    return "".join(out)


KITTY_CLEAR = "\033_Ga=d,d=A,q=2\033\\"  # clears all images from the screen
