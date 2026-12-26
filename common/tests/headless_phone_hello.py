"""A new phone's first setup (nexa_settings/phone_setup.py), step by step,
with pretend services. Run with scripts/test-phone-settings.sh; pictures: $OUT."""
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for sub in ("common", "settings-app"):
    sys.path.insert(0, os.path.join(REPO, sub))

from nexa_common import gtk4compat  # noqa: F401,E402
from gi.repository import Gio, Gtk  # noqa: E402

from nexa_common import bluetooth, broker, sysconf, wifi  # noqa: E402

wifi._bus_factory = bluetooth._bus_factory = lambda: Gio.bus_get_sync(Gio.BusType.SESSION, None)
from nexa_settings import phone_setup  # noqa: E402

OUT = os.environ.get("OUT", "/tmp")
failures, asked, zone, refuse = [], [], ["UTC"], []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""), flush=True)
    if not cond:
        failures.append(label)


def pump(seconds=0.2, until=None):
    end = time.time() + seconds
    while True:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if until and until():
            return True
        if time.time() > end:
            return bool(until and until())
        time.sleep(0.02)


def words(w, out=None):
    out = [] if out is None else out
    if not w.get_visible():
        return out
    if isinstance(w, Gtk.Label):
        out.append(w.get_text())
    c = w.get_first_child()
    while c is not None:
        words(c, out)
        c = c.get_next_sibling()
    return out


def button(w, text):
    if isinstance(w, Gtk.Button) and w.get_visible() and text in words(w):
        return w
    c = w.get_first_child()
    while c is not None:
        got = button(c, text)
        if got:
            return got
        c = c.get_next_sibling()
    return None


def here():
    return " | ".join(words(win.stack.get_visible_child()))


def press(text):
    b = button(win.stack.get_visible_child(), text)
    check(f"there is a {text} button", b is not None, here())
    if b:
        b.emit("clicked")
        pump(0.7)


def shot(name):
    pump(0.5)
    subprocess.run(["grim", f"{OUT}/{name}.png"], check=False)
    check(f"{name} fits the screen", win.get_width() <= 360, win.get_width())


def call(action, args=None, ask_password=None):
    asked.append((action, args))
    if refuse:
        raise broker.BrokerError(refuse.pop())
    if action == "set_timezone":
        zone[0] = args["zone"]
    return {"done": True}


broker.run = call
phone_setup.privileged.call = lambda action, **args: call(action, args)
sysconf.current_zone = lambda *a, **k: zone[0]
win = phone_setup.Hello()
gone = []
win.connect("destroy", lambda *_a: gone.append(1))
win.show_all()
pump(1.5)
check("it says hello", "Hello" in here(), here())
shot("hello-1")
press("Start")
check("then: where", "Where are you?" in here(), here())
win.find.set_text("kumasi")
pump(0.4)
check("a city that isn't there is said", "No city like that" in here(), here())
win.find.set_text("accr")
pump(0.4)
press("Accra")
shot("hello-2-place")
press("Continue")
check("the time zone is set", ("set_timezone", {"zone": "Africa/Accra"}) in asked, asked)
check("then: Wi-Fi", "Wi-Fi" in here(), here())
shot("hello-3-wifi")
press("Continue")
win.entry.set_text("  Ama   Mensah ")
shot("hello-4-name")
refuse.append("the accounts are busy")
press("Continue")
pump(1, lambda: "Not saved" in here())
check("a problem is said, and stays there", "Not saved: the accounts are busy" in here(), here())
press("Continue")
check("the name is set", asked[-1] == ("set_full_name", {"full_name": "Ama Mensah"}), asked[-1])
check("then: a PIN", "Choose a PIN" in here(), here())
win.new.set_text("25")
win.again.set_text("25")
press("Continue")
check("a short PIN isn't taken", "at least 4" in here(), here())
win.new.set_text("258025")
win.again.set_text("258024")
press("Continue")
check("nor two that differ", "aren't the same" in here(), here())
shot("hello-5-pin")
win.again.set_text("258025")
press("Continue")
check("the PIN is set", asked[-1] == ("change_password", {"new_password": "258025"}), asked[-1][0])
check("it greets by name", "Hi, Ama" in here(), here())
shot("hello-6-ready")
press("Open my phone")
check("it goes, and doesn't come back", bool(gone) and os.path.exists(phone_setup.DONE))

os.remove(phone_setup.DONE)
win, before = phone_setup.Hello(), len(asked)
win.show_all()
pump(0.6)
for step in ("Start", "Not now", "Not now", "Not now", "Not now"):
    press(step)
check("every step can be passed over", "All set" in here() and len(asked) == before, here())
win.destroy()
win = phone_setup.Hello()
win.show_all()
pump(0.5)
press("Set up later")
check("or all of it", os.path.exists(phone_setup.DONE))
print("ALL PASS" if not failures else f"{len(failures)} FAILED: {failures}")
sys.exit(bool(failures))
