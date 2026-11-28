"""Languages: choosing the language and translated texts (_ and _n)."""

import json
import os
import sys

from .config import PROGRAM_DIR, load_config


# --- languages ---
# The program's texts are in English in the code. Translations live in lang/<code>.json:
#   {"English text": "translation", "English singular": ["singular", "plural"]}
# and are looked up next to the program, in ~/.local/share/sarau/lang and in /usr/(local/)share/sarau/lang.
def lang_dirs():
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return [os.path.join(PROGRAM_DIR, "lang"), os.path.join(data, "sarau", "lang"),
            "/usr/local/share/sarau/lang", "/usr/share/sarau/lang"]


def available_langs():
    """{code: file} of the installed languages (English is built in, with no file)."""
    found = {"en": None}
    for d in lang_dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for f in names:
            if f.endswith(".json"):
                found.setdefault(f[:-5], os.path.join(d, f))
    return found


def match_lang(code):
    """'pt', 'pt-br', 'PT_BR' -> 'pt_BR' (the closest installed language), or None."""
    code = (code or "").replace("-", "_").split(".")[0].strip()
    langs = available_langs()
    for c in langs:
        if c.lower() == code.lower():
            return c
    for c in langs:
        if c.split("_")[0].lower() == code.split("_")[0].lower() and code:
            return c
    return None


def cli_lang():
    """Value of --lang on the command line (read before argparse, which already needs the translated texts)."""
    args = sys.argv[1:]
    for n, a in enumerate(args):
        if a == "--lang" and n + 1 < len(args):
            return args[n + 1]
        if a.startswith("--lang="):
            return a.split("=", 1)[1]
    return None


def pick_lang():
    for code in (cli_lang(), os.environ.get("SARAU_LANG") or os.environ.get("TOCAR_LANG"), load_config().get("lang")):
        if code and code != "list":
            found = match_lang(code)
            if found:
                return found
    return "en"


LANG = pick_lang()
CATALOG = {}
if available_langs().get(LANG):
    try:
        with open(available_langs()[LANG], encoding="utf-8") as _f:
            CATALOG = {k: v for k, v in json.load(_f).items() if not k.startswith("_")}
    except (OSError, ValueError) as _e:
        print(f"sarau: could not read the {LANG} translation ({_e}); using English.", file=sys.stderr)
        LANG = "en"


def _(text, **kw):
    """Translated text. With arguments, fills in the text's {names}."""
    kw.pop("pt", None)
    t = CATALOG.get(text, text)
    if isinstance(t, list):
        t = t[0]
    return t.format(**kw) if kw else t


def _n(one, many, n, **kw):
    """Singular or plural depending on n ({n} in the text becomes the number)."""
    kw.pop("pt", None)
    t = CATALOG.get(one)
    forms = t if isinstance(t, list) and len(t) >= 2 else [one, many]
    return (forms[0] if n == 1 else forms[1]).format(n=n, **kw)


def decimal(x):
    """0.25 -> '0.25' (or '0,25', depending on the language), with no trailing zeros."""
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", _("."))


def is_yes(ans):
    """Yes answer: 'y' always works, and so does the initial of the language's word for "yes"."""
    a = (ans or "").strip().lower()[:1]
    return bool(a) and a in {"y", _("y").lower()[:1]}
