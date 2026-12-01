"""The download queue (YouTube, or files next to an imported list), one song at a time in the background,
and updating yt-dlp when it fails because it is outdated.

No screen here: progress is in the attributes, messages go to say(text), and the question "update yt-dlp?"
is asked by the interface (see `fix` and update())."""

import shutil
import subprocess
import tempfile
import threading

from .catalog import ALL
from .config import UTF8
from .i18n import _
from .youtube import YT_NOT_OUTDATED, ytdlp_update_cmd, ytdlp_version, YtDlpError


class Downloads:
    def __init__(self, pl, say):
        self.pl, self.say = pl, say
        self.queue = []         # items waiting
        self.cur = None         # the item downloading now
        self.pct = ""           # its progress
        self.running = False
        self.done = []          # (ok?, name) of the ones finished
        # yt-dlp failed: ask whether to update. "ask" asks; "updating" updating;
        # "no" the user declined or it didn't help; "done" already updated in this session.
        self.fix, self.fix_state = None, "ask"
        self.on_retry_search = lambda query: None  # a YouTube search to repeat after updating yt-dlp

    def has(self, item_id):
        return any(x["id"] == item_id for x in self.queue) or (self.cur or {}).get("id") == item_id

    def enqueue(self, item, quiet=False):
        """Puts an item in the queue ({"id", "url", "name", …; "on_done"(idx), "on_fail"(err)}). Returns False if
        it was already there."""
        if self.has(item["id"]):
            if not quiet:
                self.say(_("'{name}' is already being downloaded.", name=item["name"]))
            return False
        self.queue.append(item)
        if not quiet:
            self.say(_("'{name}' joined the download queue — keep choosing or press Esc to go back.",
                       name=item["name"]))
        if not self.running:
            self.running = True
            threading.Thread(target=self._worker, daemon=True).start()
        return True

    def _worker(self):
        from .transfer import get_song  # an imported list's song may come from a file next to the list
        pl = self.pl
        while self.queue:
            item = self.cur = self.queue.pop(0)
            self.pct = _("starting")
            tmp = tempfile.mkdtemp(prefix="sarau-dl-")
            try:
                path, info = get_song(item, pl.folder, tmp, lambda txt: setattr(self, "pct", txt))
                idx = pl.add_song(path, info)
                self.done.append((True, pl.lib.name(idx)))
                self.say(_("Downloaded: '{name}' — it's already in {all} (a to add it to a playlist, b to search its lyrics).",
                           name=pl.lib.name(idx), all=ALL))
            except Exception as e:  # network error, unavailable video etc.
                if not (isinstance(e, YtDlpError) and self.failed(str(e), item=item)):
                    self.say(_("Could not download '{name}': {err}", name=item["name"], err=e))
                    if item.get("on_fail"):  # (an imported list keeps track of what failed)
                        item["on_fail"](str(e))
                self.done.append((False, item["name"]))
            else:
                if item.get("on_done"):  # an imported list puts the song in its playlist
                    item["on_done"](idx)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        self.cur, self.running = None, False

    # --- yt-dlp outdated ---
    def failed(self, err, query=None, item=None):
        """Called when yt-dlp fails. Saves what to retry after updating and returns True if the user is going
        to be asked (or the update is already in progress)."""
        if self.fix_state not in ("ask", "updating") or YT_NOT_OUTDATED.search(err):
            return False
        fix = self.fix or {"err": err, "search": None, "items": []}
        if query:
            fix["search"] = query
        if item:
            fix["items"].append(item)
        self.fix = fix
        return True

    def needs_answer(self):
        """A failure is waiting for the question "update yt-dlp?"."""
        return bool(self.fix) and self.fix_state == "ask"

    def decline(self):
        fix, self.fix, self.fix_state = self.fix, None, "no"
        self.give_up(fix)

    def update(self, cmd):
        """Updates yt-dlp in the background and then retries what failed."""
        self.fix_state = "updating"
        threading.Thread(target=self._update, args=(cmd,), daemon=True).start()

    def _update(self, cmd):
        before = ytdlp_version()
        try:
            out = subprocess.run(cmd, capture_output=True, **UTF8, timeout=300)
            ok, msg = out.returncode == 0, (out.stderr.strip() or out.stdout.strip()).splitlines()
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, msg = False, [str(e)]
        after = ytdlp_version()
        updated = ok and after != before
        self.fix_state = "done" if updated else "no"  # before taking the list: nothing new gets into it
        fix, self.fix = self.fix, None
        if not ok or not updated:
            self.give_up(fix)
        if not ok:
            self.say(_("Could not update yt-dlp: {err}", err=(msg or [_("unknown error")])[-1]))
            return
        if not updated:
            self.say(_("yt-dlp is already the newest version ({ver}), so the problem is something else: {err}",
                       ver=after, err=fix["err"]))
            return
        self.say(_("yt-dlp updated ({old} → {new}). Trying again…", old=before, new=after))
        for item in fix["items"]:
            self.enqueue(item)
        if fix["search"]:
            self.on_retry_search(fix["search"])

    @staticmethod
    def give_up(fix):
        """The downloads waiting for yt-dlp to be updated won't be retried."""
        for item in (fix or {}).get("items", []):
            if item.get("on_fail"):
                item["on_fail"](fix["err"])

    @staticmethod
    def update_cmd():
        return ytdlp_update_cmd()
