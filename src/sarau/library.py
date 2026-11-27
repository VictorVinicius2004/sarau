"""A pasta de músicas: escolha da pasta, busca das músicas e o arquivo de estado (ordem, faixas)."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import EXTS, load_config, save_config, STATE_DIR, UTF8
from .i18n import _


def install_hint(*pkgs):
    """Comando que instala os pacotes nesta distribuição (para as mensagens de erro)."""
    names = {"dnf": {"ffmpeg": "ffmpeg-free"}}  # nome do pacote em cada gerenciador, quando é diferente
    for pm, cmd in (("pacman", "sudo pacman -S"), ("apt", "sudo apt install"), ("dnf", "sudo dnf install"),
                    ("zypper", "sudo zypper install"), ("xbps-install", "sudo xbps-install -S"),
                    ("apk", "sudo apk add"), ("emerge", "sudo emerge")):
        if shutil.which(pm):
            return f"{cmd} " + " ".join(names.get(pm, {}).get(p, p) for p in pkgs)
    return _("your distribution's package manager (package: {pkgs})",
             pkgs=", ".join(pkgs))


def suggested_music_dir():
    """Sugestão para a primeira abertura: a pasta de músicas do xdg-user-dirs (Músicas, Music, Musique…),
    senão ~/Músicas ou ~/Music."""
    conf = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "user-dirs.dirs")
    try:
        with open(conf, encoding="utf-8") as f:
            for line in f:
                m = re.match(r'\s*XDG_MUSIC_DIR="(.*)"', line)
                if m:
                    path = m.group(1).replace("$HOME", os.path.expanduser("~"))
                    if path.rstrip("/") != os.path.expanduser("~") and os.path.isdir(path):
                        return path
    except OSError:
        pass
    for name in ("~/Músicas", "~/Music"):
        if os.path.isdir(os.path.expanduser(name)):
            return os.path.expanduser(name)
    return os.path.expanduser("~/Music")


def short_path(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def saved_music_dir():
    return load_config().get("music_dir")


def set_music_dir(path):
    cfg = load_config()
    cfg["music_dir"] = path
    save_config(cfg)


def make_music_dir(path):
    """Cria a pasta se ela não existe. Devolve uma mensagem de erro ou None."""
    if os.path.isdir(path):
        return None
    if os.path.exists(path):
        return _("{dir} is a file, not a folder.", dir=short_path(path))
    try:
        os.makedirs(path)
    except OSError as e:
        return _("Could not create {dir}: {err}", dir=short_path(path),
                 err=e.strerror or e)
    print(_("Folder created: {dir}", dir=short_path(path)))
    return None


def ask_music_dir():
    """Primeira abertura: pergunta onde ficam as músicas e guarda a resposta."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit(_("No music folder chosen yet. Choose one with: sarau --music-dir FOLDER"))
    sug = short_path(suggested_music_dir())
    print(_("Welcome to sarau!"))
    print(_("Which folder should hold your music? sarau plays the songs in it and saves the downloads there."))
    print(_("(You can change it later with: sarau --music-dir FOLDER)"))
    while True:
        try:
            sys.stdout.write(_("Music folder [{dir}]: ", dir=sug))
            sys.stdout.flush()
            ans = input().strip()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(1)
        path = os.path.abspath(os.path.expanduser(ans or sug))
        err = make_music_dir(path)
        if err:
            print(err)
            continue
        set_music_dir(path)
        print(_("Music folder saved: {dir}", dir=short_path(path)))
        return path


def find_songs(folder):
    songs = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            if os.path.splitext(f)[1].lower() in EXTS:
                songs.append(os.path.join(root, f))
    songs.sort(key=lambda p: os.path.relpath(p, folder).lower())
    return songs


# --- arquivo de estado (ordem manual + faixas), um por pasta ---
def state_file(folder):
    h = hashlib.sha1(folder.encode()).hexdigest()[:16]
    return os.path.join(STATE_DIR, h + ".json")


def load_state(folder, songs):
    try:
        with open(state_file(folder), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    rel = {os.path.relpath(p, folder): i for i, p in enumerate(songs)}
    # ordem manual: conhecidas na ordem salva, novas no fim (A-Z)
    known = [rel[r] for r in data.get("order", []) if r in rel]
    seen = set(known)
    manual = known + [i for i in range(len(songs)) if i not in seen]
    # faixas: só músicas que ainda existem
    lists = {}
    for name, items in data.get("playlists", {}).items():
        idx = [rel[r] for r in items if r in rel]
        if idx:
            lists[name] = idx
    # banda/álbum de cada música
    meta = {rel[r]: m for r, m in data.get("meta", {}).items() if r in rel}
    return manual, lists, meta


def save_state(folder, songs, manual, lists, meta):
    os.makedirs(STATE_DIR, exist_ok=True)
    r = lambda i: os.path.relpath(songs[i], folder)
    data = {
        "folder": folder,
        "order": [r(i) for i in manual],
        "playlists": {name: [r(i) for i in idx] for name, idx in lists.items()},
        "meta": {r(i): m for i, m in sorted(meta.items())},
    }
    tmp = state_file(folder) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, state_file(folder))


def move_to_trash(path):
    """Manda o arquivo para a lixeira do sistema (a mesma do gerenciador de arquivos)."""
    if shutil.which("gio"):
        res = subprocess.run(["gio", "trash", path], capture_output=True, **UTF8)
        if res.returncode == 0:
            return
    # sem gio: lixeira no padrão freedesktop (~/.local/share/Trash)
    trash = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "Trash")
    os.makedirs(os.path.join(trash, "files"), exist_ok=True)
    os.makedirs(os.path.join(trash, "info"), exist_ok=True)
    base, n = os.path.basename(path), 1
    name = base
    while os.path.exists(os.path.join(trash, "files", name)):
        n += 1
        stem, ext = os.path.splitext(base)
        name = f"{stem}.{n}{ext}"
    with open(os.path.join(trash, "info", name + ".trashinfo"), "w", encoding="utf-8") as f:
        f.write(f"[Trash Info]\nPath={urllib.parse.quote(os.path.abspath(path))}\n"
                f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
    shutil.move(path, os.path.join(trash, "files", name))


def safe_filename(s):
    return re.sub(r'[\\/:*?"<>|]', "-", s).strip(" .")


def pid_file(folder):
    return os.path.splitext(state_file(folder))[0] + ".pid"


def other_instance(folder):
    """PID de um sarau aberto nesta pasta (ou None)."""
    try:
        pid = int(open(pid_file(folder)).read().strip())
        os.kill(pid, 0)
        return pid if pid != os.getpid() else None
    except (OSError, ValueError):
        return None
