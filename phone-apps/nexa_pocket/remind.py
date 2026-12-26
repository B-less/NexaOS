"""nexa-remind: runs in the background so that things happen while the apps
are closed. It rings alarms and the timer (nexa-ring), shows the
calendar's reminders, takes the texts and the calls the modem brings, and
keeps the list of calls. The lock screen shows calls and alarms through it
(desk.py): answered, hung up, stopped and put off without unlocking.

No window and no GTK here: it sleeps until the next thing is due, and looks
at the clock at least twice a minute, since a sleeping device's timers
stand still."""
import datetime as dt
import os
import signal
import sys
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from . import alarms, data, desk, sound, telephony

LATE = 10 * 60  # an alarm that came while the device slept still rings, this long after


def start(*argv):
    try:
        GLib.spawn_async(list(argv), flags=GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.STDOUT_TO_DEV_NULL)
        return True
    except GLib.Error as e:
        print(f"nexa-remind: {argv[0]}: {e.message}", file=sys.stderr)
        return False


def wake():
    """The screen comes on for a call or an alarm: a key that types nothing
    counts as somebody being there, so it also goes off again by itself."""
    if os.environ.get("NEXA_PHONE") == "1":
        start("wtype", "-k", "Shift_L")


class Notes:
    """Notifications that open an app when they are tapped."""

    def __init__(self):
        self.does = {}
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self.bus.signal_subscribe(None, "org.freedesktop.Notifications", "ActionInvoked", None, None, Gio.DBusSignalFlags.NONE, self._tapped)
        except GLib.Error:
            self.bus = None

    def _tapped(self, _b, _s, _p, _i, _n, args):
        do = self.does.pop(args.unpack()[0], None)
        if do:
            start(*do)

    def show(self, app, icon, title, text, do, urgent=False):
        if self.bus is None:
            return
        hints = {"urgency": GLib.Variant("y", 2 if urgent else 1), "desktop-entry": GLib.Variant("s", icon)}
        try:
            r = self.bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
                                   GLib.Variant("(susssasa{sv}i)", (app, 0, icon, title, text, ["default", "Open"], hints, -1)), None, Gio.DBusCallFlags.NONE, 5000, None)
        except GLib.Error as e:
            print(f"nexa-remind: no notification: {e.message}", file=sys.stderr)
            return
        self.does[r.unpack()[0]] = do
        while len(self.does) > 50:
            self.does.pop(next(iter(self.does)))


class Remind:
    def __init__(self, now=dt.datetime.now):
        self.now = now
        self.since = now()
        self.notes = Notes()
        self.ringing = {}       # path of a call: when it was answered (0: not yet)
        self.bell = sound.Loop("call")
        self.timer = 0
        self.calls = {}         # path: the call as it is now
        self.ring = None        # {"kind", "id", "label", "pid"} while nexa-ring rings
        self.said = (0, "")     # the last word to the lock screen, counted
        self.desk = desk.Desk(self.asked)
        os.makedirs(os.path.dirname(alarms.path()), exist_ok=True)
        os.makedirs(data.folder(), mode=0o700, exist_ok=True)
        data.db()
        # A new alarm or event counts from the moment it's saved.
        self.watch = []
        for d in (os.path.dirname(alarms.path()), data.folder()):
            m = Gio.File.new_for_path(d).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            m.connect("changed", self._file)
            self.watch.append(m)
        self.line = telephony.Line(self.call, self.text, lambda: self.line.waiting_texts() if hasattr(self, "line") else None)
        self.line.waiting_texts()
        self.show()
        for c in self.line.now():
            self.call(c)
        self.tick()

    def _file(self, _m, f, other, _what):
        if any(x and x.get_basename().startswith(("alarms.json", "pocket.db")) for x in (f, other)):
            self.plan()

    # -- the clock

    def tick(self):
        self.timer = 0
        now = self.now()
        if now < self.since:  # the clock was set back
            self.since = now
        first = max(self.since, now - dt.timedelta(seconds=LATE))
        state = alarms.load()
        for a in alarms.due(state, first, now):
            self.rings("alarm", a["id"], a["label"])
        if state["timer"] and state["timer"] <= now.timestamp():
            state["timer"] = 0
            alarms.save(state)
            self.rings("timer")
        for at, e in data.alerts_between(max(self.since, now - dt.timedelta(hours=12)), now):
            day = dt.date.fromisoformat(e["on"])
            when = "Today" if day == now.date() else "Tomorrow" if (day - now.date()).days == 1 else f"{day:%A}, {day.day} {day:%B}"
            text = when + (f" at {e['start']}" if e["start"] else "") + (f", {e['place']}" if e["place"] else "")
            self.notes.show("Calendar", "nexa-calendar", e["title"], text, ["nexa-calendar", e["on"]])
            sound.once("note")
        self.since = now
        self.plan()
        return False

    def rings(self, kind, alarm=0, label=""):
        """nexa-ring makes the noise and has the window; the lock screen shows it too."""
        self.hush()
        argv = ["nexa-ring", kind] + ([str(alarm)] if kind == "alarm" else [])
        try:
            pid = GLib.spawn_async(argv, flags=GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.STDOUT_TO_DEV_NULL | GLib.SpawnFlags.DO_NOT_REAP_CHILD)[0]
        except GLib.Error as e:
            print(f"nexa-remind: nexa-ring: {e.message}", file=sys.stderr)
            return
        self.ring = {"kind": kind, "id": alarm, "label": label, "pid": pid}
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid, self._quiet)
        wake()
        self.show()

    def _quiet(self, pid, _status):
        if self.ring and self.ring["pid"] == pid:
            self.ring = None
            self.show()

    def hush(self, snooze=None):
        """Stop what rings; True or False: also put it off, or not."""
        r, self.ring = self.ring, None
        if not r:
            return
        if r["kind"] == "alarm" and snooze is not None:
            alarms.rang(r["id"], snooze)
        try:
            os.kill(r["pid"], signal.SIGTERM)
        except OSError:
            pass
        self.show()

    # -- the lock screen

    def show(self):
        live = [c for c in self.calls.values() if c["state"] != "ended"]
        c = next((c for c in live if c["state"] in ("active", "held")), live[-1] if live else None)
        out = {"call": 0, "name": "", "number": "", "from": 0, "ring": 0, "label": "", "say": self.said[0], "note": self.said[1]}
        if c:
            name, number = data.name_of(c["number"]), data.pretty(c["number"])
            out.update(call={"incoming": 1, "active": 3, "held": 3}.get(c["state"], 2), name=name or "Unknown number", number=number if number != name else "",
                       **{"from": int(self.ringing.get(c["path"], {}).get("answered", 0))})
        if self.ring:
            out.update(ring=1 if self.ring["kind"] == "alarm" else 2, label=self.ring["label"])
        self.desk.push(out)

    def say(self, text):
        self.said = (self.said[0] + 1, text)
        self.show()

    def asked(self, words):
        """A tap on the lock screen. Nobody has unlocked the phone: only what
        rings or is on the line, and calls to emergency numbers."""
        what = words[0]
        live = [c for c in self.calls.values() if c["state"] != "ended"]
        try:
            if what in ("stop", "snooze"):
                self.hush(what == "snooze")
            elif what == "answer":
                c = next((c for c in live if c["state"] == "incoming"), None)
                if c:
                    self.bell.stop()
                    self.line.answer(c["path"])
            elif what == "end":
                for c in live:
                    self.line.hang_up(c["path"])
            elif what == "sos" and len(words) == 2:
                if not self.line.emergency(words[1]):
                    self.say(f"{words[1][:15]} isn't an emergency number. Try 112.")
                    return
                self.say(f"Calling {words[1]}")
                self.line.call(words[1], sos=True)
                start("nexa-phone", "--call")
        except telephony.LineError as e:
            self.say(str(e))

    def plan(self):
        """Sleep until the next thing, 30 seconds at most."""
        now = self.now()
        state = alarms.load()
        nexts = [(t - now).total_seconds() for t in (alarms.next_ring(a, now) for a in state["alarms"]) if t]
        if state["timer"]:
            nexts.append(state["timer"] - now.timestamp())
        wait = max(0.05, min(nexts + [30]))
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(int(wait * 1000) + 20, self.tick)

    # -- the modem

    def text(self, number, text):
        data.add_message(number, text, False)
        self.notes.show("Messages", "nexa-messages", data.name_of(number), text[:300], ["nexa-messages", number])
        sound.once("note")

    def call(self, c):
        path, state = c["path"], c["state"]
        self.calls[path] = c
        if path not in self.ringing:
            if state == "ended":
                self.calls.pop(path, None)
                return
            self.ringing[path] = {"from": time.time(), "answered": 0}
            if c["incoming"]:
                start("nexa-phone", "--call")
                wake()
        r = self.ringing[path]
        if state == "active" and not r["answered"]:
            r["answered"] = time.time()
        if state == "ended":
            del self.ringing[path]
            del self.calls[path]
            kind = "out" if not c["incoming"] else "in" if r["answered"] else "missed"
            data.add_call(c["number"], kind, r["from"], time.time() - r["answered"] if r["answered"] else 0)
            if kind == "missed":
                self.notes.show("Phone", "nexa-phone", data.name_of(c["number"]), "Missed call", ["nexa-phone", "--recent"])
        if any(not x["answered"] for x in self.ringing.values()) and state == "incoming":
            self.bell.start()
        else:
            self.bell.stop()
        self.show()


def main():
    if not desk.only():  # the lock screen starts it early for an emergency call
        return
    Remind()
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
