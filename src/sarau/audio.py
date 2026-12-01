"""Audio: the mpv process (plays the songs) and the spectrum (the bars and animations that follow the music).

Nothing here knows about the queue or the screen: the Player drives Mpv, and the screen reads Spectrum."""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time

try:  # for the bars that follow the music (optional)
    import numpy as np
except ImportError:
    np = None


class Mpv:
    """mpv running in the background, controlled over its JSON socket. on_event gets each event (a dict)."""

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
                chunk = self.sock.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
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
    """Stands in for mpv when sarau runs without playing anything (--export / --import)."""

    def cmd(self, *args):
        pass

    def close(self):
        pass


class Spectrum:
    """Analyzer bars: ffmpeg reads the song's audio (mono, reduced quality) and, for each
    instant, the FFT splits the intensity from bass to treble. Doesn't depend on the audio output.

    Memory: the song stays as the 16-bit samples ffmpeg wrote (about 1.3 MB per minute), never as a float
    copy; only the 1024-sample window being analyzed is converted. Skipping songs quickly stops the decoding
    of the ones left behind, so at most one ffmpeg runs at a time."""
    RATE, WIN = 11025, 1024

    def __init__(self):
        self.path, self.pcm, self.top = None, None, -10.0
        self.win = np.hanning(self.WIN).astype(np.float32)
        self.norm = 2 / self.win.sum() / 32768  # the samples are int16: scaled here, once per window
        self.freqs = np.fft.rfftfreq(self.WIN, 1 / self.RATE)
        self.layouts = {}
        self.proc = None  # the ffmpeg decoding right now
        self.lock = threading.Lock()

    @staticmethod
    def available():
        return np is not None and shutil.which("ffmpeg") is not None

    def load(self, path):
        """Starts reading the song in the background (once per song)."""
        if path == self.path:
            return
        with self.lock:
            self.path, self.pcm = path, None
            if self.proc and self.proc.poll() is None:  # a song no longer needed: stop reading it
                try:
                    self.proc.kill()
                except OSError:
                    pass
        threading.Thread(target=self.decode, args=(path,), daemon=True).start()

    def decode(self, path):
        try:
            proc = subprocess.Popen(["ffmpeg", "-v", "quiet", "-i", path, "-ac", "1", "-ar", str(self.RATE),
                                     "-f", "s16le", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL)
        except OSError:
            return
        with self.lock:
            if self.path != path:  # another song was chosen meanwhile
                proc.kill()
                proc.wait()
                return
            self.proc = proc
        try:
            raw, _err = proc.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            return
        if self.path != path or proc.returncode:
            return
        pcm = np.frombuffer(raw[:len(raw) // 2 * 2], np.int16)
        if len(pcm) < self.WIN * 4:
            return
        # automatic sensitivity: the top of the bars is this song's loud volume
        sample = [self.levels(pcm, t, 16) for t in np.linspace(self.WIN, len(pcm) - self.WIN, 120).astype(int)]
        top = float(np.percentile(sample, 97)) + 2
        with self.lock:
            if self.path == path:
                self.pcm, self.top = pcm, top

    def layout(self, n):
        """Frequency bands spaced the way the ear perceives them (40 Hz to 5 kHz)."""
        if n not in self.layouts:
            edges = np.geomspace(40, 5000, n + 1)
            idx = []
            for a, b in zip(edges, edges[1:]):
                i = max(1, int(np.searchsorted(self.freqs, a)))
                idx.append((i, max(i + 1, int(np.searchsorted(self.freqs, b)))))
            tilt = 3 * np.log2(np.sqrt(edges[:-1] * edges[1:]) / 200)  # treble has less energy
            starts = np.array([a for a, _b in idx])
            self.layouts[n] = (starts, max(b for _a, b in idx), tilt)
        return self.layouts[n]

    def levels(self, pcm, start, n):
        starts, end, tilt = self.layout(n)
        mag = np.abs(np.fft.rfft(pcm[start:start + self.WIN] * self.win)) * self.norm
        peaks = np.maximum.reduceat(mag[:end], starts)  # the loudest frequency of each band
        return 20 * np.log10(peaks + 1e-9) + tilt

    def bands(self, t, n):
        """Height of each bar (0 to 1) at instant t, or None if the song hasn't been read yet."""
        pcm = self.pcm
        if pcm is None:
            return None
        start = int(t * self.RATE) - self.WIN // 2
        if start < 0 or start + self.WIN > len(pcm):
            return np.zeros(n)
        v = np.clip((self.levels(pcm, start, n) - (self.top - 30)) / 30, 0, 1)
        return v * v  # curve: average sound sits in the middle and only the peaks reach the top
