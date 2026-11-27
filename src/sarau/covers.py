"""Capas de álbum (Cover Art Archive) e o desenho delas no terminal (protocolo do kitty)."""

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

try:  # para desenhar a capa do álbum no terminal (opcional)
    from PIL import Image
except ImportError:
    Image = None

from .config import STATE_DIR
from .meta import http_get, norm
from .musicbrainz import mb_search


# --- capas de álbum (Cover Art Archive, ligado ao MusicBrainz) ---
COVER_DIR = os.path.join(STATE_DIR, "capas")


def cover_path(artist, album):
    return os.path.join(COVER_DIR, f"{norm(artist)}-{norm(album)}.jpg")


COVER_PX = 500  # tamanho da capa baixada (as de 250 px ficavam serrilhadas quando ampliadas)


def cover_small(path):
    """A capa é uma das antigas, de baixa resolução, que ainda não tentou trocar pela maior?"""
    if os.path.exists(path + ".hd"):
        return False
    try:
        with Image.open(path) as im:
            return max(im.size) < COVER_PX * 0.8
    except Exception:
        return False


def fetch_cover(artist, album, rgid=None, upgrade=False):
    """Baixa a capa (uma vez) e devolve o caminho, ou None se o álbum não tem capa.
    Com upgrade=True troca uma capa antiga pequena pela versão maior (mantém a antiga se falhar)."""
    path = cover_path(artist, album)
    if not upgrade and os.path.exists(path):
        return path
    miss = path + ".sem-capa"
    if os.path.exists(miss) and time.time() - os.path.getmtime(miss) < 7 * 86400:
        return None  # já tentou nesta semana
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
            if upgrade:
                open(path + ".hd", "w").close()
            return path
    if upgrade:  # não há versão maior: fica com a que tem e não tenta de novo
        open(path + ".hd", "w").close()
        return path
    open(miss, "w").close()
    return None


def graphics_supported():
    """O terminal mostra imagens de verdade (protocolo gráfico do kitty)?
    SARAU_IMAGENS=1 força ligado e SARAU_IMAGENS=0 força desligado (TOCAR_IMAGENS, o nome antigo, também vale)."""
    force = os.environ.get("SARAU_IMAGENS") or os.environ.get("TOCAR_IMAGENS")
    if force in ("0", "1"):
        return force == "1"
    if os.environ.get("TMUX") or os.environ.get("STY") or os.environ.get("TERM", "").startswith(("screen", "tmux")):
        return False  # tmux/screen não repassam as imagens
    return bool(os.environ.get("KONSOLE_VERSION") or os.environ.get("KITTY_WINDOW_ID")
                or os.environ.get("TERM") == "xterm-kitty"
                or os.environ.get("TERM_PROGRAM") in ("WezTerm", "ghostty"))


def cell_pixels():
    """Tamanho de uma célula do terminal em pixels (largura, altura), ou None se ele não informa."""
    try:
        r, c, xp, yp = struct.unpack("HHHH", fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8))
    except OSError:
        return None
    return (xp / c, yp / r) if r and c and xp and yp else None


def kitty_image(path, cols, rows, cell=None):
    """Sequência que desenha a imagem na posição do cursor, ocupando cols×rows células.
    A imagem já vai no tamanho exato em pixels (redimensionada com suavização): se o terminal
    tivesse que ampliá-la sozinho, ela ficaria serrilhada.
    Restaura o cursor salvo antes (com ESC 7), para o curses não se perder."""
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


KITTY_CLEAR = "\033_Ga=d,d=A,q=2\033\\"  # apaga todas as imagens da tela
