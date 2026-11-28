"""sarau's folders and config file, and constants used throughout the program."""

import json
import os

# Where the sarau command is. Installed, it's a zipapp (an executable .zip file with this package inside);
# in a git clone, it's the "sarau" file at the root, which runs the code in src/.
_TOP = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))  # the zipapp, or the src/ folder
PROGRAM = _TOP if os.path.isfile(_TOP) else os.path.join(os.path.dirname(_TOP), "sarau")
PROGRAM_DIR = os.path.dirname(PROGRAM)  # where a clone's lang/ folder is


def migrate_old_name():
    """The program used to be called "tocar": the first time, the old data and config folders
    get the new name (playlists, lyrics, covers and settings keep working)."""
    for base in (os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                 os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")):
        old, new = os.path.join(base, "tocar"), os.path.join(base, "sarau")
        if os.path.isdir(old) and not os.path.exists(new):
            try:
                os.rename(old, new)
            except OSError:
                pass


migrate_old_name()
CONFIG_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "sarau", "config.json")


def load_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)


UTF8 = {"text": True, "encoding": "utf-8", "errors": "replace"}  # output of programs, whatever the locale
EXTS = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".wma", ".webm", ".mka"}
STATE_DIR = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "sarau")
