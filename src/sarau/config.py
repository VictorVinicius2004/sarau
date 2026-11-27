"""Pastas e arquivo de configuração do sarau, e constantes usadas em todo o programa."""

import json
import os

# Onde está o comando sarau. Instalado, ele é um zipapp (um arquivo .zip executável com este pacote dentro);
# num clone do git, é o arquivo "sarau" na raiz, que roda o código de src/.
_TOP = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))  # o zipapp, ou a pasta src/
PROGRAM = _TOP if os.path.isfile(_TOP) else os.path.join(os.path.dirname(_TOP), "sarau")
PROGRAM_DIR = os.path.dirname(PROGRAM)  # onde fica a pasta lang/ de um clone


def migrate_old_name():
    """O programa se chamava "tocar": na primeira vez, as pastas de dados e de configuração antigas
    passam a ter o nome novo (as faixas, letras, capas e escolhas continuam valendo)."""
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


UTF8 = {"text": True, "encoding": "utf-8", "errors": "replace"}  # saída de programas, qualquer que seja o locale
EXTS = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".wma", ".webm", ".mka"}
STATE_DIR = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "sarau")
