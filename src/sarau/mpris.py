"""System media controls (MPRIS, over D-Bus)."""

import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .meta import duration
from .covers import cover_path
from .player import REPEAT_MODES


# --- system media controls (MPRIS, over D-Bus) ---
# With this, the media keys, the wireless headphones' buttons, the taskbar's media control and the
# lock screen's (with the cover) control sarau. Needs dbus-python and PyGObject; without them (or outside
# a graphical session), sarau works normally, just without these controls. SARAU_MPRIS=0 turns it off.
MPRIS_PATH = "/org/mpris/MediaPlayer2"
MPRIS_ROOT = "org.mpris.MediaPlayer2"
MPRIS_PLAYER = "org.mpris.MediaPlayer2.Player"
NO_TRACK = "/org/mpris/MediaPlayer2/TrackList/NoTrack"
LOOP_OF = {"off": "None", "queue": "Playlist", "track": "Track"}


def start_mpris(pl):
    """Publishes sarau as a media player on D-Bus, in its own thread. Returns True if it succeeded."""
    if os.environ.get("SARAU_MPRIS") == "0" or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False
    try:
        import dbus
        import dbus.service
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib
    except ImportError:
        return False

    class Mpris(dbus.service.Object):
        def __init__(self, bus):
            super().__init__(bus, MPRIS_PATH)
            self.last = {}
            self.last_pos = 0.0
            self.last_at = time.monotonic()

        # --- what the system sees ---
        def track_id(self, idx):
            return dbus.ObjectPath(f"/io/github/VictorVinicius2004/sarau/track/{idx}" if idx is not None else NO_TRACK)

        def status(self):
            if pl.stopped or pl.finished:
                return "Stopped"
            return "Paused" if pl.paused else "Playing"

        def metadata(self):
            idx = None if pl.stopped else pl.current()
            meta = {"mpris:trackid": self.track_id(idx)}
            if idx is None:
                return dbus.Dictionary(meta, signature="sv")
            lib = pl.lib
            m = lib.meta.get(idx) or {}
            path = lib.path(idx)
            meta["xesam:title"] = lib.name(idx)
            if lib.artist(idx):
                meta["xesam:artist"] = dbus.Array([lib.artist(idx)], signature="s")
            if lib.album(idx):
                meta["xesam:album"] = lib.album(idx)
                cover = cover_path(lib.artist(idx) or "", lib.album(idx))
                if os.path.isfile(cover):
                    meta["mpris:artUrl"] = "file://" + urllib.parse.quote(cover)
            if m.get("track"):
                meta["xesam:trackNumber"] = dbus.Int32(m["track"])
            dur = pl.duration or duration(path)
            if dur:
                meta["mpris:length"] = dbus.Int64(int(dur * 1e6))
            meta["xesam:url"] = "file://" + urllib.parse.quote(path)
            return dbus.Dictionary(meta, signature="sv")

        def props(self, iface):
            if iface == MPRIS_ROOT:
                return {"CanQuit": False, "CanRaise": False, "HasTrackList": False, "Identity": "sarau",
                        "SupportedUriSchemes": dbus.Array([], signature="s"),
                        "SupportedMimeTypes": dbus.Array([], signature="s")}
            if iface == MPRIS_PLAYER:
                has = bool(pl.order)
                return {"PlaybackStatus": self.status(), "LoopStatus": LOOP_OF[REPEAT_MODES[pl.repeat]],
                        "Rate": 1.0, "MinimumRate": 1.0, "MaximumRate": 1.0, "Shuffle": bool(pl.shuffle),
                        "Metadata": self.metadata(), "Volume": max(0.0, pl.volume / 100),
                        "Position": dbus.Int64(int(pl.position() * 1e6)),
                        "CanGoNext": has, "CanGoPrevious": has, "CanPlay": has, "CanPause": has,
                        "CanSeek": has and not pl.stopped, "CanControl": True}
            return {}

        # --- org.freedesktop.DBus.Properties ---
        @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ss", out_signature="v")
        def Get(self, iface, name):
            return self.props(iface)[name]

        @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
        def GetAll(self, iface):
            return self.props(iface)

        @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ssv")
        def Set(self, iface, name, value):
            if iface != MPRIS_PLAYER:
                return
            if name == "Volume":
                pl.set_volume(max(0.0, min(1.3, float(value))) * 100)
            elif name == "Shuffle" and bool(value) != pl.shuffle:
                pl.toggle_shuffle()
            elif name == "LoopStatus":
                mode = {v: k for k, v in LOOP_OF.items()}.get(str(value))
                if mode:
                    pl.repeat = REPEAT_MODES.index(mode)
            self.check()

        @dbus.service.signal(dbus.PROPERTIES_IFACE, signature="sa{sv}as")
        def PropertiesChanged(self, iface, changed, invalidated):
            pass

        # --- org.mpris.MediaPlayer2 ---
        @dbus.service.method(MPRIS_ROOT)
        def Raise(self):
            pass

        @dbus.service.method(MPRIS_ROOT)
        def Quit(self):
            pass

        # --- org.mpris.MediaPlayer2.Player ---
        @dbus.service.method(MPRIS_PLAYER)
        def Next(self):
            pl.advance()
            self.check()

        @dbus.service.method(MPRIS_PLAYER)
        def Previous(self):
            pl.previous()
            self.check()

        @dbus.service.method(MPRIS_PLAYER)
        def PlayPause(self):
            pl.toggle_pause()
            self.check()

        @dbus.service.method(MPRIS_PLAYER)
        def Play(self):
            pl.play()
            self.check()

        @dbus.service.method(MPRIS_PLAYER)
        def Pause(self):
            pl.set_paused(True)
            self.check()

        @dbus.service.method(MPRIS_PLAYER)
        def Stop(self):
            self.Pause()

        @dbus.service.method(MPRIS_PLAYER, in_signature="x")
        def Seek(self, offset):
            if not pl.stopped:
                pl.seek(offset / 1e6)

        @dbus.service.method(MPRIS_PLAYER, in_signature="ox")
        def SetPosition(self, track, position):
            if not pl.stopped and track == self.track_id(pl.current()) and 0 <= position:
                pl.seek(position / 1e6, absolute=True)

        @dbus.service.method(MPRIS_PLAYER, in_signature="s")
        def OpenUri(self, uri):
            pass

        @dbus.service.signal(MPRIS_PLAYER, signature="x")
        def Seeked(self, position):
            pass

        # --- tells the system what changed (checking the state every half second) ---
        def check(self):
            try:
                now = self.props(MPRIS_PLAYER)
            except Exception:  # the state changed in the middle of reading: try on the next round
                return True
            watch = ("PlaybackStatus", "LoopStatus", "Shuffle", "Metadata", "Volume", "CanGoNext", "CanSeek")
            changed = {k: now[k] for k in watch if self.last.get(k) != now[k]}
            if changed:
                self.PropertiesChanged(MPRIS_PLAYER, changed, dbus.Array([], signature="s"))
            # jump in the song (numbers, arrows, mouse…): the position moved differently from the time that passed
            pos, at = pl.position(), time.monotonic()
            expected = self.last_pos + (at - self.last_at if now["PlaybackStatus"] == "Playing" else 0)
            same_track = self.last.get("Metadata", {}).get("mpris:trackid") == now["Metadata"]["mpris:trackid"]
            if same_track and abs(pos - expected) > 1.5:
                self.Seeked(dbus.Int64(int(pos * 1e6)))
            self.last, self.last_pos, self.last_at = now, pos, at
            return True

    def run():
        try:
            DBusGMainLoop(set_as_default=True)
            bus = dbus.SessionBus()
            name = "org.mpris.MediaPlayer2.sarau"
            if bus.name_has_owner(name):  # another sarau open: each one with its own name
                name += f".instance{os.getpid()}"
            keep = dbus.service.BusName(name, bus)  # noqa: F841 (the name is held while this exists)
            player = Mpris(bus)
            GLib.timeout_add(500, player.check)
            GLib.MainLoop().run()
        except Exception:  # no D-Bus session etc.: carry on without the media controls
            return
    threading.Thread(target=run, daemon=True).start()
    return True
