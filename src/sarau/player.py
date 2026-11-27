"""Tocador: o mpv, a fila e o espectro."""

import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

try:  # para as barras que acompanham a música (opcional)
    import numpy as np
except ImportError:
    np = None

from .config import STATE_DIR
from .i18n import _, _n
from .library import load_state, move_to_trash, safe_filename, save_state
from .meta import _meta_cache, norm
from .lyrics import lyrics_path
from .musicbrainz import identify
from .stats import MAX_STEP, Stats


REPEAT_MODES = ["desligado", "fila", "música"]  # valores internos (salvos); o texto na tela é REPEAT_LABELS
REPEAT_LABELS = [_("off"), _("queue"), _("song")]
ALL = _("All songs")


class Spectrum:
    """Barras do analisador: o ffmpeg lê o som da música (mono, qualidade reduzida) e, para cada
    instante, a FFT separa a intensidade dos graves aos agudos. Não depende da saída de áudio."""
    RATE, WIN = 11025, 1024

    def __init__(self):
        self.path, self.pcm, self.top = None, None, -10.0
        self.win = np.hanning(self.WIN).astype(np.float32)
        self.norm = 2 / self.win.sum()
        self.freqs = np.fft.rfftfreq(self.WIN, 1 / self.RATE)
        self.layouts = {}

    def load(self, path):
        """Começa a ler a música em segundo plano (uma vez por música)."""
        if path != self.path:
            self.path, self.pcm = path, None
            threading.Thread(target=self.decode, args=(path,), daemon=True).start()

    def decode(self, path):
        try:
            raw = subprocess.run(["ffmpeg", "-v", "quiet", "-i", path, "-ac", "1", "-ar", str(self.RATE),
                                  "-f", "s16le", "-"], capture_output=True, timeout=120).stdout
        except (OSError, subprocess.TimeoutExpired):
            return
        pcm = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
        if len(pcm) < self.WIN * 4:
            return
        # sensibilidade automática: o topo das barras é o volume forte desta música
        sample = [self.levels(pcm, t, 16) for t in np.linspace(self.WIN, len(pcm) - self.WIN, 120).astype(int)]
        top = float(np.percentile(sample, 97)) + 2
        if self.path == path:
            self.pcm, self.top = pcm, top

    def layout(self, n):
        """Faixas de frequência espaçadas como o ouvido percebe (40 Hz a 5 kHz)."""
        if n not in self.layouts:
            edges = np.geomspace(40, 5000, n + 1)
            idx = []
            for a, b in zip(edges, edges[1:]):
                i = max(1, int(np.searchsorted(self.freqs, a)))
                idx.append((i, max(i + 1, int(np.searchsorted(self.freqs, b)))))
            tilt = 3 * np.log2(np.sqrt(edges[:-1] * edges[1:]) / 200)  # agudos têm menos energia
            self.layouts[n] = (idx, tilt)
        return self.layouts[n]

    def levels(self, pcm, start, n):
        idx, tilt = self.layout(n)
        mag = np.abs(np.fft.rfft(pcm[start:start + self.WIN] * self.win)) * self.norm
        return 20 * np.log10(np.array([mag[a:b].max() for a, b in idx]) + 1e-9) + tilt

    def bands(self, t, n):
        """Altura de cada barra (0 a 1) no instante t, ou None se ainda não leu a música."""
        pcm = self.pcm
        if pcm is None:
            return None
        start = int(t * self.RATE) - self.WIN // 2
        if start < 0 or start + self.WIN > len(pcm):
            return np.zeros(n)
        v = np.clip((self.levels(pcm, start, n) - (self.top - 30)) / 30, 0, 1)
        return v * v  # curva: o som médio fica no meio e só os picos chegam ao topo


class Mpv:
    def __init__(self, on_event):
        self.dir = tempfile.mkdtemp(prefix="sarau-")
        self.path = os.path.join(self.dir, "mpv.sock")
        self.proc = subprocess.Popen(
            ["mpv", "--idle=yes", "--no-video", "--no-terminal", "--load-scripts=no",
             "--input-ipc-server=" + self.path],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _try in range(100):
            if os.path.exists(self.path):
                break
            time.sleep(0.05)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(self.path)
        self.wlock = threading.Lock()
        self.on_event = on_event
        threading.Thread(target=self._reader, daemon=True).start()

    def cmd(self, *args):
        data = json.dumps({"command": list(args)}) + "\n"
        with self.wlock:
            try:
                self.sock.sendall(data.encode())
            except OSError:
                pass

    def _reader(self):
        buf = b""
        while True:
            try:
                chunk = self.sock.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    self.on_event(json.loads(line))
                except ValueError:
                    pass

    def close(self):
        self.cmd("quit")
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


class NullMpv:
    """No lugar do mpv quando o sarau roda sem tocar nada (--export / --import)."""
    def cmd(self, *args):
        pass

    def close(self):
        pass


class Player:
    def __init__(self, folder, songs, shuffle, faixa=None, banda=None, album=None, headless=False, idle=False):
        self.folder = folder
        self.songs = songs
        self.manual, self.lists, self.meta = load_state(folder, songs)
        self.active = faixa if faixa in self.lists else None  # faixa sua ativa (None = nenhuma)
        self.view = None        # ("banda", chave) ou ("album", chave) quando tocando uma banda/álbum
        self.view_cache = {}    # ordem de cada banda/álbum nesta sessão
        self.ident = None       # progresso da identificação de banda/álbum
        self.notices = []       # mensagens para a interface mostrar
        self.hints = {}         # dicas do YouTube (banda/álbum) para músicas baixadas
        self.deleted = set()    # músicas excluídas nesta sessão (foram para a lixeira)
        self.meta_ver = 0       # muda sempre que banda/álbum/nome de alguma música muda
        self.lock = threading.RLock()
        if not headless:
            self.rename_all()  # músicas já identificadas ganham banda e álbum no nome do arquivo
        if banda or album:
            kind, text = ("banda", banda) if banda else ("album", album)
            groups = self.bands() if kind == "banda" else self.albums()
            want = norm(text)
            hits = [g for g in groups if want in norm(g["name"])]
            # prefere nome igual, depois o que começa com o texto, depois o que contém
            hits.sort(key=lambda g: (norm(g["name"]) != want, not norm(g["name"]).startswith(want)))
            match = hits[0] if hits else None
            if not match:
                sys.exit((_("Artist '{text}' not found", text=text) if banda else
                          _("Album '{text}' not found", text=text))
                         + _(" (have the songs been identified? open sarau once without options)."))
            self.view = (kind, match["key"])
        self.order = list(self.base())  # fila atual: índices em self.songs
        self.pos = 0
        self.cursor = 0
        self.shuffle = False
        self.repeat = 1                 # começa repetindo a fila
        self.paused = False
        self.time = 0.0
        self.duration = 0.0
        self.volume = 100
        self.finished = False
        self.stopped = False    # abriu sem tocar nada (até escolher uma música ou faixa)
        self.stats = Stats()    # tempo ouvido e mais ouvidas
        self.mpv = NullMpv() if headless else Mpv(self.on_event)
        if headless:
            return
        for n, prop in enumerate(("time-pos", "duration", "pause", "volume"), 1):
            self.mpv.cmd("observe_property", n, prop)
        if shuffle:  # ao abrir, embaralha a fila inteira (inclusive a primeira música)
            random.shuffle(self.order)
            self.shuffle = True
        if idle or not self.order:
            self.stopped = True
        else:
            self.play_pos(0)
        todo = [i for i in range(len(songs)) if i not in self.meta]
        if todo:  # músicas novas: identifica banda/álbum em segundo plano
            self.start_identify(todo)

    # --- eventos do mpv ---
    def on_event(self, ev):
        with self.lock:
            name = ev.get("event")
            if name == "property-change":
                v = ev.get("data")
                p = ev.get("name")
                if p == "time-pos":
                    self.count_listened((v or 0.0) - self.time)
                    self.time = v or 0.0
                    self.time_wall = time.monotonic()
                elif p == "duration":
                    self.duration = v or 0.0
                elif p == "pause":
                    self.paused = bool(v)
                elif p == "volume" and v is not None:
                    self.volume = int(round(v))
            elif name == "end-file" and ev.get("reason") in ("eof", "error"):
                self.advance(auto=True)

    def count_listened(self, step):
        """A posição andou step segundos: soma às estatísticas (pulos com seek não contam)."""
        cur = self.current()
        if self.paused or self.stopped or self.finished or cur is None or not 0 < step <= MAX_STEP:
            return
        self.stats.add(step, self.name(cur), self.artist(cur), self.album(cur), self.duration)

    # --- reprodução ---
    def current(self):
        """Música da posição atual da fila (None com a fila vazia)."""
        return self.order[self.pos] if 0 <= self.pos < len(self.order) else None

    def stop(self):
        """Fila vazia (nenhuma música na pasta, ou a última foi excluída): nada tocando."""
        self.pos = self.cursor = 0
        self.stopped, self.finished = True, False
        self.time = self.duration = 0.0
        self.mpv.cmd("stop")

    def play_pos(self, pos):
        with self.lock:
            if not self.order:
                return self.stop()
            self.pos = pos
            self.finished = self.stopped = False
            self.time = self.duration = 0.0
            self.time_wall = time.monotonic()
            self.stats.new_play()
            self.mpv.cmd("loadfile", self.songs[self.current()], "replace")
            self.mpv.cmd("set_property", "pause", False)

    def toggle_pause(self):
        """Espaço: pausa/continua; se nada tocou ainda, toca a música selecionada na fila."""
        with self.lock:
            if self.stopped:
                return self.play_pos(self.cursor if 0 <= self.cursor < len(self.order) else 0)
            self.mpv.cmd("cycle", "pause")

    def advance(self, auto=False):
        with self.lock:
            if self.stopped:
                return self.play_pos(self.pos)
            if auto and REPEAT_MODES[self.repeat] == "música":
                return self.play_pos(self.pos)
            nxt = self.pos + 1
            if nxt >= len(self.order):
                if REPEAT_MODES[self.repeat] == "desligado" and auto:
                    self.finished = True
                    return
                if self.shuffle:  # nova rodada embaralhada
                    random.shuffle(self.order)
                nxt = 0
            self.play_pos(nxt)

    def position(self):
        """Posição atual com precisão: entre um aviso do mpv e outro, soma o tempo que passou."""
        if self.paused or self.finished or self.stopped or not self.duration:
            return self.time
        return self.time + min(1.0, time.monotonic() - getattr(self, "time_wall", time.monotonic()))

    def previous(self):
        with self.lock:
            if not self.order:
                return
            if self.stopped:
                return self.play_pos(self.pos)
            if self.time > 3:
                self.mpv.cmd("seek", 0, "absolute")
            else:
                self.play_pos((self.pos - 1) % len(self.order))

    # --- ordem da fila ---
    def base(self):
        """Ordem da faixa ativa, da banda/álbum, ou de todas as músicas."""
        if self.view:
            if self.view not in self.view_cache:
                self.view_cache[self.view] = self.view_songs(self.view)
            return self.view_cache[self.view]
        return self.manual if self.active is None else self.lists[self.active]

    def set_base(self, order):
        if self.view:  # ordem de banda/álbum vale só nesta sessão
            self.view_cache[self.view] = order
            return
        if self.active is None:
            self.manual = order
        else:
            self.lists[self.active] = order
        self.save()

    def toggle_shuffle(self):
        with self.lock:
            if not self.order:
                self.shuffle = not self.shuffle
                return
            cur = self.current()
            cur_cursor = self.order[self.cursor]
            if not self.shuffle:
                rest = [i for i in self.order if i != cur]
                random.shuffle(rest)
                self.order = [cur] + rest
                self.shuffle = True
            else:
                self.order = list(self.base())
                self.shuffle = False
            self.pos = self.order.index(cur)
            self.cursor = self.pos if self.shuffle else self.order.index(cur_cursor)

    def sort_az(self):
        with self.lock:
            if not self.order:
                return
            cur = self.current()
            self.set_base(sorted(self.base(), key=lambda i: self.name(i).lower()))
            self.order = list(self.base())
            self.shuffle = False
            self.pos = self.order.index(cur)
            self.cursor = self.pos

    def move(self, delta):
        with self.lock:
            a, b = self.cursor, self.cursor + delta
            if not 0 <= b < len(self.order):
                return
            self.order[a], self.order[b] = self.order[b], self.order[a]
            if self.pos == a:
                self.pos = b
            elif self.pos == b:
                self.pos = a
            self.cursor = b
            if not self.shuffle:  # no modo normal, mover altera a ordem salva
                self.set_base(list(self.order))

    # --- faixas ---
    def save(self):
        with self.lock:
            try:
                save_state(self.folder, self.songs, self.manual, self.lists, self.meta)
            except OSError:
                pass

    def switch(self, name, view=None):
        """Toca uma faixa sua (name), uma banda/álbum (view) ou todas as músicas (ambos None)."""
        with self.lock:
            self.active, self.view = (None, view) if view else (name, None)
            self.order = list(self.base())
            if self.shuffle:
                random.shuffle(self.order)
            self.cursor = 0
            self.play_pos(0)

    def save_playlist(self, name, members):
        """Cria ou atualiza uma faixa; mantém a ordem das músicas que já estavam nela."""
        with self.lock:
            old = self.lists.get(name, [])
            kept = [i for i in old if i in members]
            new = sorted(members - set(kept))
            self.lists[name] = kept + new
            self.save()
            if self.active != name:
                return self.switch(name)
            # editou a faixa que está tocando: tenta não interromper a música atual
            cur = self.current()
            self.order = list(self.base())
            if self.shuffle:
                random.shuffle(self.order)
            if cur in self.order:
                self.pos = self.order.index(cur)
                self.cursor = min(self.cursor, len(self.order) - 1)
            else:
                self.cursor = 0
                self.play_pos(0)

    def add_to_playlist(self, name, idx):
        with self.lock:
            lst = self.lists.setdefault(name, [])
            if idx in lst:
                return False
            lst.append(idx)
            if self.active == name:
                self.order.append(idx)
            self.save()
            return True

    def remove_from_active(self, qpos):
        """Tira a música na posição qpos da fila da faixa ativa. Retorna mensagem."""
        with self.lock:
            if self.view:
                return _("Artists and albums are automatic — to change them, edit the song with i.")
            if self.active is None:
                return _("In '{all}', x does nothing — to delete the file from the computer use Del.",
                         all=ALL)
            if len(self.order) == 1:
                return _("It's the last song in the playlist — to delete the playlist use f and then d.")
            idx = self.order.pop(qpos)
            self.lists[self.active].remove(idx)
            self.save()
            self.cursor = min(self.cursor, len(self.order) - 1)
            if qpos < self.pos:
                self.pos -= 1
            elif qpos == self.pos:
                if self.stopped:  # nada tocando: só ajusta a posição, sem começar a tocar
                    self.pos %= len(self.order)
                else:
                    self.play_pos(self.pos % len(self.order))
            return _("'{song}' removed from the playlist '{pl}' (the file stays on the computer).",
                     song=self.name(idx), pl=self.active)

    def library(self):
        """Todas as músicas (menos as excluídas), em ordem alfabética."""
        return sorted(self.manual, key=lambda i: self.name(i).lower())

    def delete_song(self, idx, delete_lyrics=False):
        """Manda o arquivo (e, se pedido, a letra) para a lixeira e tira a música de tudo. Retorna mensagem."""
        with self.lock:
            name = self.name(idx)
            try:
                move_to_trash(self.songs[idx])
            except OSError as e:
                return _("Could not delete '{name}': {err}", name=name, err=e)
            lyr_note = ""
            lyr = lyrics_path(self.folder, self.songs[idx])
            if delete_lyrics and os.path.exists(lyr):
                try:
                    move_to_trash(lyr)
                    lyr_note = _(" The lyrics went to the trash too.")
                except OSError as e:
                    lyr_note = _(" (The lyrics could not be deleted: {err})", err=e)
            self.deleted.add(idx)
            self.manual.remove(idx)
            emptied = []
            for pname, lst in list(self.lists.items()):
                if idx in lst:
                    lst[:] = [x for x in lst if x != idx]
                    if not lst:  # faixa ficou vazia
                        del self.lists[pname]
                        emptied.append(pname)
            for lst in self.view_cache.values():
                lst[:] = [x for x in lst if x != idx]
            self.meta.pop(idx, None)
            self.save()
            # tira da fila que está tocando
            if self.active in emptied or (self.view and not self.base()):
                self.switch(None)
            elif idx in self.order:
                qpos = self.order.index(idx)
                self.order.pop(qpos)
                if qpos < self.pos:
                    self.pos -= 1
                elif not self.order:  # era a última música da pasta
                    self.stop()
                elif qpos == self.pos:
                    if self.stopped:  # nada tocando: só ajusta a posição, sem começar a tocar
                        self.pos %= len(self.order)
                    else:
                        self.play_pos(self.pos % len(self.order))
            self.cursor = max(0, min(self.cursor, len(self.order) - 1))
            msg = _("'{name}' went to the trash (it can be restored from the file manager).",
                    name=name) + lyr_note
            if emptied:
                msg += _(" Empty playlist deleted: {names}.", names=", ".join(emptied))
            return msg

    def rename_playlist(self, old, new):
        with self.lock:
            self.lists = {(new if k == old else k): v for k, v in self.lists.items()}
            if self.active == old:
                self.active = new
            self.save()

    def delete_playlist(self, name):
        with self.lock:
            del self.lists[name]
            self.save()
            if self.active == name:
                self.switch(None)

    def name(self, idx):
        """Nome da música (sem banda/álbum, que ficam no nome do arquivo)."""
        title = (self.meta.get(idx) or {}).get("title")
        if title:
            return title
        parts = self.file_stem(idx).split(" - ")  # "Banda - Álbum - Música" -> "Música"
        return " - ".join(parts[2:]) if len(parts) >= 3 else self.file_stem(idx)

    def title(self, idx):
        return self.name(idx)

    def file_stem(self, idx):
        return os.path.splitext(os.path.basename(self.songs[idx]))[0]

    def wanted_filename(self, idx):
        """'Banda - Álbum - Música.mp3' (ou 'Banda - Música.mp3' sem álbum)."""
        m = self.meta.get(idx) or {}
        if not m.get("artist"):
            return None
        parts = [m["artist"], m.get("album"), self.name(idx)]
        ext = os.path.splitext(self.songs[idx])[1]
        return " - ".join(safe_filename(p) for p in parts if p) + ext

    def rename_file(self, idx):
        """Renomeia o arquivo para o formato com banda e álbum; leva a letra junto."""
        with self.lock:
            m = self.meta.get(idx)
            if m is None or idx in self.deleted:
                return
            m.setdefault("title", self.name(idx))  # guarda o nome antes de mudar o arquivo
            want = self.wanted_filename(idx)
            old = self.songs[idx]
            if not want or os.path.basename(old) == want:
                return
            stem, ext = os.path.splitext(want)
            new, n = os.path.join(os.path.dirname(old), want), 2
            while os.path.exists(new):
                new = os.path.join(os.path.dirname(old), f"{stem} ({n}){ext}")
                n += 1
            try:
                os.rename(old, new)
            except OSError as e:
                self.notices.append(_("Could not rename '{name}': {err}",
                                      name=os.path.basename(old), err=e))
                return
            old_lyr, new_lyr = lyrics_path(self.folder, old), lyrics_path(self.folder, new)
            if os.path.exists(old_lyr):
                os.makedirs(os.path.dirname(new_lyr), exist_ok=True)
                os.replace(old_lyr, new_lyr)
            self.songs[idx] = new
            _meta_cache.pop(old, None)
            try:  # registro para poder desfazer
                os.makedirs(STATE_DIR, exist_ok=True)
                with open(os.path.join(STATE_DIR, "renomeacoes.log"), "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{old}\t{new}\n")
            except OSError:
                pass
            self.save()

    def rename_all(self):
        for i in range(len(self.songs)):
            self.rename_file(i)

    # --- banda e álbum ---
    def artist(self, idx):
        return (self.meta.get(idx) or {}).get("artist")

    def album(self, idx):
        return (self.meta.get(idx) or {}).get("album")

    def label(self):
        """Nome do que está tocando: faixa, banda, álbum ou todas."""
        if self.view:
            g = self.group(self.view)
            if not g:
                return ALL
            return _("Artist: {name}", name=g["name"]) if self.view[0] == "banda" else \
                _("Album: {name} — {artist}", name=g["name"], artist=g["artist"])
        return _("Playlist: {name}", name=self.active) if self.active else ALL

    def song_key(self, idx, kind):
        a, b = norm(self.artist(idx)), norm(self.album(idx))
        if kind == "banda":
            return a or None
        return (a, b) if a and b else None

    def bands(self):
        groups = {}
        for i in self.manual:
            k = self.song_key(i, "banda")
            if k:
                g = groups.setdefault(k, {"key": k, "name": self.artist(i), "count": 0})
                g["count"] += 1
        # mais músicas primeiro; empate em ordem alfabética
        return sorted(groups.values(), key=lambda g: (-g["count"], g["name"].lower()))

    def albums(self):
        groups = {}
        for i in self.manual:
            k = self.song_key(i, "album")
            if k:
                m = self.meta[i]
                g = groups.setdefault(k, {"key": k, "name": m["album"], "artist": m["artist"],
                                          "year": m.get("year"), "count": 0})
                g["count"] += 1
                g["year"] = g["year"] or m.get("year")
        # mais músicas primeiro; empate por banda, ano e nome
        return sorted(groups.values(), key=lambda g: (-g["count"], g["artist"].lower(), g["year"] or "9999",
                                                      g["name"].lower()))

    def group(self, view):
        kind, key = view
        groups = self.bands() if kind == "banda" else self.albums()
        return next((g for g in groups if g["key"] == key), None)

    def view_songs(self, view):
        """Músicas da banda/álbum: por ano do álbum e número da faixa no disco."""
        kind, key = view
        members = [i for i in self.manual if self.song_key(i, kind) == key]
        # data do álbum = a mais antiga entre as músicas dele (umas podem ter só o ano, outras a data completa)
        first = {}
        for i in members:
            m = self.meta.get(i) or {}
            d, k = m.get("date") or m.get("year") or "9999", norm(m.get("album"))
            first[k] = min(first.get(k, d), d)

        def order(i):
            m = self.meta.get(i) or {}
            return (first[norm(m.get("album"))], norm(m.get("album")), m.get("track") or 999)
        return sorted(members, key=order)

    def meta_changed(self):
        self.meta_ver += 1
        for k in list(self.view_cache):
            if k != self.view:
                del self.view_cache[k]
        self.save()

    def set_meta(self, idx, artist, album, title=None):
        with self.lock:
            old = self.meta.get(idx) or {}
            title = title or self.name(idx)
            same_album = norm(old.get("album")) == norm(album) and norm(old.get("artist")) == norm(artist)
            self.meta[idx] = {"artist": artist, "album": album,
                              "year": old.get("year") if same_album else None,
                              "date": old.get("date") if same_album else None,
                              "track": old.get("track") if same_album else None, "src": "manual",
                              "title": title}
            self.meta_changed()
            self.rename_file(idx)

    def add_song(self, path, hint=None):
        """Coloca uma música nova (baixada) na biblioteca e identifica banda/álbum."""
        with self.lock:
            self.songs.append(path)
            idx = len(self.songs) - 1
            self.manual.append(idx)
            if self.view is None and self.active is None:  # tocando todas: já entra na fila
                self.order.append(idx)
            if hint:
                self.hints[idx] = hint
            self.save()
        self.start_identify([idx])
        return idx

    def start_identify(self, todo):
        with self.lock:
            if self.ident:  # já está identificando: entra no fim da lista
                new = [i for i in todo if i not in self.ident["todo"]]
                self.ident["todo"] += new
                self.ident["total"] += len(new)
                return True
            st = self.ident = {"todo": list(todo), "total": len(todo), "done": 0, "found": 0, "errors": 0, "cancel": False}

        def work():
            while True:
                with self.lock:
                    if st["cancel"] or not st["todo"]:
                        self.ident = None
                        break
                    i = st["todo"].pop(0)
                    if i in self.deleted:
                        st["done"] += 1
                        continue
                with self.lock:
                    known = {norm(m["artist"]): m["artist"] for m in self.meta.values()
                             if m.get("artist") and m.get("album") and m.get("src") == "auto"}
                    title = self.name(i)
                    hint = dict(self.hints.get(i, {}))
                    parts = self.file_stem(i).split(" - ")
                    if not (self.meta.get(i) or {}).get("title") and len(parts) >= 3:
                        # arquivo já chegou como "Banda - Álbum - Música"
                        hint.setdefault("artist", parts[0])
                        hint.setdefault("album", parts[1])
                try:
                    info = dict(hint["meta"]) if hint.get("meta") else \
                        identify(self.songs[i], known, {**hint, "title": title})
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    st["errors"] += 1  # falha de rede: não marca nada, tenta de novo na próxima abertura
                    st["done"] += 1
                    continue
                with self.lock:
                    if i in self.deleted:
                        pass
                    elif (self.meta.get(i) or {}).get("src") != "manual":  # não sobrescreve edição à mão
                        self.meta[i] = dict(info or {"src": "none"}, title=title)
                    self.meta_changed()
                    self.rename_file(i)
                if info and info.get("album"):
                    st["found"] += 1
                st["done"] += 1
            missing = st["done"] - st["found"] - st["errors"]
            self.notices.append(_n("Artist and album identified: {found} of {n} song",
                                   "Artist and album identified: {found} of {n} songs", st["done"], found=st["found"])
                                + (_(" ({n} without album — edit with i)", n=missing)
                                   if missing else "")
                                + (_(" ({n} with connection errors — I'll try again next time)",
                                     n=st["errors"])
                                   if st["errors"] else "")
                                + (_(" — cancelled") if st["cancel"] else ""))
        threading.Thread(target=work, daemon=True).start()
        return True


def fmt(t):
    t = int(t or 0)
    return f"{t // 60}:{t % 60:02d}"
