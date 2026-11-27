"""Idiomas: escolha do idioma e textos traduzidos (_ e _n)."""

import json
import os
import sys

from .config import PROGRAM_DIR, load_config


# --- idiomas ---
# Os textos do programa estão em inglês no código. As traduções ficam em lang/<código>.json:
#   {"texto em inglês": "tradução", "singular em inglês": ["singular", "plural"]}
# e são procuradas ao lado do programa, em ~/.local/share/sarau/lang e em /usr/(local/)share/sarau/lang.
def lang_dirs():
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return [os.path.join(PROGRAM_DIR, "lang"), os.path.join(data, "sarau", "lang"),
            "/usr/local/share/sarau/lang", "/usr/share/sarau/lang"]


def available_langs():
    """{código: arquivo} dos idiomas instalados (o inglês vem embutido, sem arquivo)."""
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
    """'pt', 'pt-br', 'PT_BR' -> 'pt_BR' (o idioma instalado mais parecido), ou None."""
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
    """Valor de --lang na linha de comando (lido antes do argparse, que já precisa dos textos traduzidos)."""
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
    """Texto traduzido. Com argumentos, preenche os {nomes} do texto."""
    kw.pop("pt", None)
    t = CATALOG.get(text, text)
    if isinstance(t, list):
        t = t[0]
    return t.format(**kw) if kw else t


def _n(one, many, n, **kw):
    """Singular ou plural conforme n ({n} no texto vira o número)."""
    kw.pop("pt", None)
    t = CATALOG.get(one)
    forms = t if isinstance(t, list) and len(t) >= 2 else [one, many]
    return (forms[0] if n == 1 else forms[1]).format(n=n, **kw)


def decimal(x):
    """0.25 -> '0.25' (ou '0,25', conforme o idioma), sem zeros sobrando."""
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", _("."))


def is_yes(ans):
    """Resposta afirmativa: 'y' sempre vale, e também a inicial do 'sim' do idioma."""
    a = (ans or "").strip().lower()[:1]
    return bool(a) and a in {"y", _("y").lower()[:1]}
