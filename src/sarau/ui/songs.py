"""Pieces of screen about songs that several views share: a song's line in a list and the total duration
of a list of songs."""

from ..meta import duration, durations_version
from ..player import fmt
from .screen import fit


def song_cols(w):
    """Column widths: name, artist, album."""
    room = w - 3 - 5 - 6 - 3 - 4
    if room < 40:
        return int(room * 0.6), room - int(room * 0.6), 0
    nw, aw = int(room * 0.42), int(room * 0.28)
    return nw, aw, room - nw - aw


def song_segments(app, idx, w, lead, num="", playing=False, marked=False):
    """A song's line: lead, number (or ✔ if marked), name, artist, album, duration and lyrics mark."""
    P, lib = app.screen.P, app.lib
    nw, aw, bw = song_cols(w)
    m = lib.meta.get(idx)
    artist, album = (lib.artist(idx) or "—", lib.album(idx) or "—") if m is not None else ("…", "…")
    path = lib.path(idx)
    dur = duration(path)
    mark = app.lyrics.mark(path)
    g = P["green"] if playing else None  # the playing song's whole line is green
    segs = [(lead, P["green"], True),
            (("✔".rjust(4) if marked else num.rjust(4)) + " ",
             P["yel"] if marked else g or P["faint"], marked),
            (fit(lib.name(idx), nw) + "  ", g or P["text"], playing),
            (fit(artist, aw) + "  ", g or P["dim"], False)]
    if bw:
        segs.append((fit(album, bw) + "  ", g or P["dim"], False))
    segs.append(((fmt(dur) if dur else "").rjust(5), g or P["faint"], False))
    segs.append((mark, g or P["acc"], False))
    return segs


class TotalTime:
    """Total duration of lists of songs ('42min', '2h 05min'; '…' while the durations load), kept until the
    library or the known durations change."""

    def __init__(self, lib):
        self.lib, self.cache, self.ver = lib, {}, None

    def __call__(self, key, songs):
        ver = (self.lib.version, durations_version())
        if ver != self.ver:
            self.cache, self.ver = {}, ver
        if key not in self.cache:
            self.cache[key] = self.compute(songs)
        return self.cache[key]

    def compute(self, songs):
        total = 0
        for i in songs:
            dur = duration(self.lib.path(i))
            if not dur:
                return "…"
            total += dur
        total = int(round(total))
        h, m = total // 3600, (total % 3600) // 60
        if h:
            return f"{h}h {m:02d}min"
        return f"{m}min" if m else f"{total}s"
