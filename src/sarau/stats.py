"""Estatísticas de escuta: tempo ouvido (total, no ano e no mês) e as músicas, bandas e álbuns mais ouvidos.

Ficam num arquivo só (stats.json), valendo para todas as pastas de músicas. Cada música é guardada pela
banda, álbum e nome (e não pelo arquivo), para continuar contando depois que o arquivo é renomeado."""

import json
import os
import time

from .config import STATE_DIR
from .meta import norm

STATS_FILE = os.path.join(STATE_DIR, "stats.json")
MAX_STEP = 2.0      # avanços maiores que isso na posição da música são pulos (seek), não tempo ouvido
SAVE_EVERY = 30.0   # segundos entre gravações no disco
PLAY_AFTER = 30.0   # tempo ouvido para contar uma vez tocada (ou metade da música, se ela for mais curta)


class Stats:
    """Para cada música: {"title", "artist", "album", "months": {"2026-11": [segundos, vezes tocada]}}.
    Guardar por mês dá o total, o do ano e o do mês somando os meses certos."""

    def __init__(self, path=STATS_FILE):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        self.since = data.get("since") or time.strftime("%Y-%m-%d")
        self.tracks = data.get("tracks", {})
        for t in self.tracks.values():  # formato antigo, sem os meses: tudo vai para o mês do começo
            if "months" not in t:
                t["months"] = {self.since[:7]: [t.pop("seconds", 0.0), t.pop("plays", 0)]}
        self.dirty, self.saved_at = False, time.monotonic()
        self.play_key, self.play_secs, self.play_counted = None, 0.0, False

    @staticmethod
    def key(title, artist, album):
        return "\t".join((norm(artist), norm(album), norm(title)))

    def new_play(self):
        """Começou a tocar uma música (ou a mesma de novo): a próxima escuta conta como outra vez."""
        self.play_key, self.play_secs, self.play_counted = None, 0.0, False

    def add(self, secs, title, artist, album, duration):
        """Soma secs segundos ouvidos à música, no mês de agora."""
        if not title or secs <= 0:
            return
        k = self.key(title, artist, album)
        t = self.tracks.setdefault(k, {"months": {}})
        t.update(title=title, artist=artist, album=album)  # nomes como aparecem agora
        month = t["months"].setdefault(time.strftime("%Y-%m"), [0.0, 0])
        month[0] += secs
        if k != self.play_key:
            self.play_key, self.play_secs, self.play_counted = k, 0.0, False
        self.play_secs += secs
        need = min(PLAY_AFTER, duration / 2) if duration else PLAY_AFTER
        if not self.play_counted and self.play_secs >= need:
            month[1] += 1
            self.play_counted = True
        self.dirty = True
        if time.monotonic() - self.saved_at > SAVE_EVERY:
            self.save()

    def save(self):
        if not self.dirty:
            return
        self.saved_at = time.monotonic()
        data = {"since": self.since,
                "tracks": {k: dict(v, months={m: [round(sp[0], 1), sp[1]] for m, sp in sorted(v["months"].items())})
                           for k, v in self.tracks.items()}}
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            self.dirty = False
        except OSError:
            pass

    # --- totais e rankings de um período ---
    # O período é o começo das chaves de mês que entram nele: "" (tudo), "2025" (um ano) ou "2025-03" (um mês).
    @staticmethod
    def _sum(t, prefix):
        secs = plays = 0
        for m, (s, p) in t["months"].items():
            if m.startswith(prefix):
                secs += s
                plays += p
        return secs, plays

    def totals(self, prefix=""):
        """(segundos ouvidos, vezes tocadas, músicas diferentes) no período."""
        secs, plays, n = 0.0, 0, 0
        for t in self.tracks.values():
            s, p = self._sum(t, prefix)
            secs, plays, n = secs + s, plays + p, n + (s > 0)
        return secs, plays, n

    def first_month(self):
        """Primeiro mês com alguma escuta ('2025-03'), ou o mês de agora."""
        months = [m for t in self.tracks.values() for m, (s, _p) in t["months"].items() if s > 0]
        return min(months, default=time.strftime("%Y-%m"))

    def series(self, prefix, size):
        """Segundos ouvidos por ano (size=4: {'2025': s}) ou por mês (size=7: {'2025-03': s}) dentro do período."""
        out = {}
        for t in self.tracks.values():
            for m, (s, _p) in t["months"].items():
                if m.startswith(prefix):
                    out[m[:size]] = out.get(m[:size], 0.0) + s
        return out

    def top_tracks(self, prefix=""):
        rows = []
        for t in self.tracks.values():
            secs, plays = self._sum(t, prefix)
            if secs > 0:
                rows.append({"name": t["title"], "artist": t.get("artist"), "album": t.get("album"),
                             "seconds": secs, "plays": plays})
        return sorted(rows, key=lambda r: (-r["seconds"], r["name"].lower()))

    def _group(self, kind, prefix):
        groups = {}
        for t in self.top_tracks(prefix):
            artist, album = t["artist"], t["album"]
            if not artist or (kind == "album" and not album):
                continue
            k = (norm(artist), norm(album)) if kind == "album" else norm(artist)
            g = groups.setdefault(k, {"name": album if kind == "album" else artist, "artist": artist,
                                      "seconds": 0.0, "plays": 0})
            g["seconds"] += t["seconds"]
            g["plays"] += t["plays"]
        return sorted(groups.values(), key=lambda g: (-g["seconds"], g["name"].lower()))

    def top_artists(self, prefix=""):
        return self._group("artist", prefix)

    def top_albums(self, prefix=""):
        return self._group("album", prefix)


def fmt_hours(secs):
    """Tempo ouvido: '42min', '3h 05min', '1234h'."""
    secs = int(secs or 0)
    h, m = secs // 3600, (secs % 3600) // 60
    if h >= 100:
        return f"{h}h"
    if h:
        return f"{h}h {m:02d}min"
    return f"{m}min" if m else f"{secs}s"
