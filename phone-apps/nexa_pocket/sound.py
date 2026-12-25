"""NexaOS's own rings, made here (no sound files): soft bell notes in a
short tune, played with aplay until stopped."""
import array
import math
import os
import subprocess
import wave

RATE = 22050
TUNES = {  # (when, note) in seconds and half steps from A4; how long one round lasts
    "alarm": (((0, 3), (.18, 7), (.36, 10), (.54, 15), (1.0, 10), (1.18, 15)), 2.2),
    "timer": (((0, 15), (.16, 15), (.32, 15)), 1.2),
    "call": (((0, 0), (.22, 5), (.44, 9), (.66, 5), (.88, 12)), 2.6),
    "note": (((0, 10), (.12, 17)), 0.9),
}


def make(name):
    """The WAV of a tune, made once (~/.cache/nexa/sounds)."""
    d = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nexa", "sounds")
    path = os.path.join(d, f"{name}-1.wav")
    if os.path.exists(path):
        return path
    notes, long = TUNES[name]
    mix = [0.0] * int(RATE * long)
    for at, half in notes:
        f, start = 440 * 2 ** (half / 12), int(at * RATE)
        for i in range(min(int(RATE * 0.8), len(mix) - start)):
            t = i / RATE
            ring = math.exp(-t * 6) * min(1, t * 300)
            mix[start + i] += ring * (math.sin(2 * math.pi * f * t) + 0.35 * math.sin(4 * math.pi * f * t) + 0.12 * math.sin(6.02 * math.pi * f * t))
    top = max(abs(v) for v in mix) or 1
    os.makedirs(d, exist_ok=True)
    with wave.open(path + ".new", "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(array.array("h", (int(v / top * 26000) for v in mix)).tobytes())
    os.replace(path + ".new", path)
    return path


def _player(path):
    try:
        return subprocess.Popen(["aplay", "-q", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None


def once(name):
    p = _player(make(name))
    if p:
        from gi.repository import GLib
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, p.pid, lambda *_a: None)


class Loop:
    """A tune over and over, until stop()."""

    def __init__(self, name):
        self.name, self.child, self.timer = name, None, 0

    def start(self):
        from gi.repository import GLib
        if self.timer:
            return
        path, long = make(self.name), TUNES[self.name][1]

        def again():
            if self.child and self.child.poll() is None:
                return True
            self.child = _player(path)
            return True
        again()
        self.timer = GLib.timeout_add(int(long * 1000) + 60, again)

    def stop(self):
        if self.timer:
            from gi.repository import GLib
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.child:
            if self.child.poll() is None:
                self.child.terminate()
            self.child.wait()
            self.child = None
