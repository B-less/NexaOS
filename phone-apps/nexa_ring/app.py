"""What rings: nexa-remind starts this for an alarm or the timer. Sound
until it is stopped (or put off), at most RINGS seconds."""
import signal
import sys
import time

from gi.repository import GLib, Gtk

from nexa_pocket import alarms, sound, ui

RINGS = 300


class Ring(ui.Window):
    def __init__(self, kind, alarm=None):
        super().__init__("Alarm" if kind == "alarm" else "Timer", "nexa-clock")
        self.alarm, self.noise = alarm, sound.Loop("alarm" if kind == "alarm" else "timer")
        page = ui.column(16, 20)
        page.set_valign(Gtk.Align.CENTER)
        page.pack_start(ui.face(None, "alarm-symbolic" if kind == "alarm" else "nexa-timer-symbolic", 130, (0.95, 0.44, 0.42)), False, False, 0)
        page.pack_start(ui.label(time.strftime("%H:%M") if kind == "alarm" else "Time's up", "pk-huge" if kind == "alarm" else "pk-big", x=0.5), False, False, 0)
        if alarm and alarm["label"]:
            page.pack_start(ui.label(alarm["label"], "pk-name", x=0.5, wrap=True), False, False, 0)
        page.pack_start(ui.primary("Stop", None, lambda: self.end(False)), False, False, 10)
        if alarm:
            page.pack_start(ui.button(f"{alarms.SNOOZE} more minutes", None, lambda: self.end(True)), False, False, 0)
        self.home(page)
        self.connect("delete-event", lambda *_a: self.end(False))
        self.noise.start()
        # Stopped from the lock screen: nexa-remind has seen to the alarm.
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.hush)
        # Nobody there: it rings again later rather than all day.
        GLib.timeout_add_seconds(RINGS, lambda: self.end(bool(alarm)) or False)

    def hush(self):
        self.noise.stop()
        Gtk.main_quit()
        return False

    def end(self, snooze):
        self.noise.stop()
        if self.alarm:
            alarms.rang(self.alarm["id"], snooze)
        Gtk.main_quit()
        return False


def main():
    args = sys.argv[1:] or ["timer"]
    alarm = None
    if args[0] == "alarm":
        want = args[1] if len(args) > 1 else ""
        alarm = next((a for a in alarms.load()["alarms"] if str(a["id"]) == want), None)
        if alarm is None:
            return
    w = Ring(args[0], alarm)
    w.show_all()
    w._head()
    w.present()
    Gtk.main()
