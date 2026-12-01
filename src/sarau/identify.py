"""Identifying the artist and album of songs online (MusicBrainz), one at a time, in the background."""

import subprocess
import threading

from .i18n import _, _n
from .musicbrainz import identify


class Identifier:
    """Works through a list of songs of the Catalog. `state` is the progress shown on screen (None when
    idle): {"todo", "total", "done", "found", "errors", "cancel"}.

    on_identified(idx) runs (with the lock held) after each song gets its artist/album; notify(text) gets
    the summary at the end."""

    def __init__(self, lib, lock, on_identified=lambda idx: None, notify=lambda text: None):
        self.lib, self.lock = lib, lock
        self.on_identified, self.notify = on_identified, notify
        self.state = None
        self.hints = {}  # YouTube hints (artist/album) for downloaded songs

    def cancel(self):
        if self.state:
            self.state["cancel"] = True

    def start(self, todo):
        """Identifies the songs in todo (added to the end of the list if a run is already going)."""
        with self.lock:
            if self.state:
                new = [i for i in todo if i not in self.state["todo"]]
                self.state["todo"] += new
                self.state["total"] += len(new)
                return
            st = self.state = {"todo": list(todo), "total": len(todo), "done": 0, "found": 0, "errors": 0,
                               "cancel": False}
        threading.Thread(target=self._work, args=(st,), daemon=True).start()

    def _next(self, st):
        """The next song to identify and what is known about it (or None when the list is over)."""
        lib = self.lib
        with self.lock:
            while True:
                if st["cancel"] or not st["todo"]:
                    self.state = None
                    lib.flush(force=True)
                    return None
                i = st["todo"].pop(0)
                if i not in lib.deleted:
                    break
                st["done"] += 1
            known = lib.known_artists()
            title = lib.name(i)
            hint = dict(self.hints.get(i, {}))
            parts = lib.file_stem(i).split(" - ")
            if not (lib.meta.get(i) or {}).get("title") and len(parts) >= 3:
                # the file already came as "Artist - Album - Song"
                hint.setdefault("artist", parts[0])
                hint.setdefault("album", parts[1])
            return i, lib.path(i), title, hint, known

    def _work(self, st):
        lib = self.lib
        while True:
            job = self._next(st)
            if job is None:
                break
            i, path, title, hint, known = job
            try:
                info = dict(hint["meta"]) if hint.get("meta") else identify(path, known, {**hint, "title": title})
            except (OSError, ValueError, subprocess.TimeoutExpired):
                st["errors"] += 1  # network failure: don't mark anything, try again on the next run
                st["done"] += 1
                continue
            with self.lock:
                lib.set_identified(i, info, title)
                self.on_identified(i)
                lib.flush()
            if info and info.get("album"):
                st["found"] += 1
            st["done"] += 1
        missing = st["done"] - st["found"] - st["errors"]
        self.notify(_n("Artist and album identified: {found} of {n} song",
                       "Artist and album identified: {found} of {n} songs", st["done"], found=st["found"])
                    + (_(" ({n} without album — edit with i)", n=missing) if missing else "")
                    + (_(" ({n} with connection errors — I'll try again next time)", n=st["errors"])
                       if st["errors"] else "")
                    + (_(" — cancelled") if st["cancel"] else ""))
