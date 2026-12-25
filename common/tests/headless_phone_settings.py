"""Settings on a phone: only the phone's pages, and every switch there
changes something real: the files nexa-hive and swayidle read, the radios
(mock_iwd.py, mock_bluez.py) and the requests to nexa-brokerd and the
MicroBrain. Run with scripts/test-phone-settings.sh; screenshots: $OUT."""
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for sub in ("common", "settings-app"):
    sys.path.insert(0, os.path.join(REPO, sub))

from nexa_common import gtk4compat  # noqa: F401,E402
from gi.repository import Gio, Gtk  # noqa: E402

from nexa_common import bluetooth, brain, broker, phone, phoneconf, themes, wifi  # noqa: E402

wifi._bus_factory = bluetooth._bus_factory = lambda: Gio.bus_get_sync(Gio.BusType.SESSION, None)
from nexa_settings import phone_pages, system_pages, window as SW  # noqa: E402

OUT = os.environ.get("OUT", "/tmp")
CONF = os.path.expanduser("~/.config/nexa")
failures = []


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


def conf(name):
    try:
        return open(os.path.join(CONF, name)).read()
    except OSError:
        return ""


def words(w, out=None):
    """Every text on a page that shows."""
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


# What Settings asks of the services that aren't here.
asked, mode = [], ["auto"]
broker.run = lambda action, args=None, ask_password=None: asked.append((action, args)) or {"done": True}
phone_pages.privileged.call = lambda action, **args: asked.append((action, args)) or {}


def fake_brain(cmd, **args):
    if cmd != "mode":
        raise brain.BrainError("not here")
    if args.get("mode"):
        mode[0] = args["mode"]
    return {"ok": True, "mode": mode[0]}


brain.request = fake_brain
restarted = []
SW.SettingsWindow._restart_background = lambda self, name, cmd: restarted.append(name)

win = SW.SettingsWindow()
win.show_all()
pump(1.0)

names = list(win.nav_buttons)
gone = {"Overview", "Personalization", "Layers", "Magic Layer", "Mouse & Touchpad", "System", "Users", "Startup", "Power", "Time & Keyboard"}
check("no page of the PC's is left", not gone & set(names), str(gone & set(names)))
check("the phone's own pages are there", {"Home screen", "Screen lock", "Battery", "Storage", "Keyboard", "Date & time", "About phone"} <= set(names), str(names))
check("nothing is built before it's opened", not win.device_pages)

# ---- search ----
win.search.set_text("pin")
pump(0.1)
check("searching \"pin\" finds Screen lock", win.nav_buttons["Screen lock"].get_visible() and not win.nav_buttons["Wi-Fi"].get_visible())
win.search.set_text("xyzzy")
pump(0.1)
check("a word that's nowhere finds nothing, and says so", not any(b.get_visible() for b in win.nav_buttons.values())
      and any("No setting" in t for t in words(win)))
win.search.set_text("")
pump(0.1)
check("an empty search shows all again", all(b.get_visible() for b in win.nav_buttons.values()))
for word, page in (("wi-fi", "Wi-Fi"), ("power", "Battery"), ("personalization", "Home screen"), ("users", "Screen lock"),
                   ("about", "About phone"), ("time", "Date & time"), ("default apps", "Default Apps"), ("nexa link", "Nexa Link"),
                   ("bluetooth", "Bluetooth"), ("vpn", "VPN"), ("privacy", "Privacy"), ("overview", None), ("startup", None)):
    check(f"nexa-settings {word}: {page or 'the list'}", phone_pages.find(word) == page, str(phone_pages.find(word)))

# ---- no word about computers ----
for name in names:
    win._on_nav(None, name)
    pump(0.5)
    text = " ".join(words(win.stack.get_visible_child()))
    bad = [w for w in ("computer", "desktop", "Deck", "Nexus", "Super+", "Ctrl+", "Pointer", "USB stick") if w in text]
    check(f"{name}: speaks of a phone", text and not bad, f"{bad} in {text[:900]}")


def page(name):
    win._on_nav(None, name)
    pump(0.4)
    return win.device_pages[name]


# ---- Home screen ----
p = page("Home screen")
p.size.set_active_id("3")
p.sky.set_active_id("night")
pump(0.2)
check("icon size and sky are saved for the home", (conf("phone-tiles"), conf("phone-sky")) == ("3\n", "night\n"), conf("phone-tiles") + conf("phone-sky"))
other = next(k for k in themes.THEMES if k not in ("contrast", themes.load_settings()["theme"]))
p.colours.set_active_id(other)
check("the colours change", pump(8, until=lambda: themes.load_settings()["theme"] == other and p.status.get_text() == "Changed."), p.status.get_text())



def bars(n):
    """Heights of the title bars Sway draws."""
    out = [n["deco_rect"]["height"]] if n.get("app_id") else []
    for c in n.get("nodes", []) + n.get("floating_nodes", []):
        out += bars(c)
    return out


pump(1.0)
tree = json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True).stdout)
check("...without a title bar over the app", bars(tree) == [0], str(bars(tree)))

# ---- Display ----
p = page("Display")
p.blank.set_active_id("2")
pump(0.2)
check("the screen turns off after 2 minutes, from now on", "blank_minutes=2" in conf("idle.conf") and restarted[-1:] == ["swayidle"], conf("idle.conf"))
check("no resolution or rotation to choose", not hasattr(p, "cards"))

# ---- Screen lock ----
p = page("Screen lock")
p.lock.set_active_id("1")
pump(0.2)
check("it locks after 1 minute, and the screen's time stays", "lock_minutes=1" in conf("idle.conf") and "blank_minutes=2" in conf("idle.conf"), conf("idle.conf"))
p.start.set_active(False)
pump(0.1)
off = os.path.exists(os.path.join(CONF, "skip-login-lock"))
p.start.set_active(True)
pump(0.1)
check("the lock screen at the start goes off and on", off and not os.path.exists(os.path.join(CONF, "skip-login-lock")))
said = []
phone_pages._form_dialog = lambda window, title, fields, ok, label: (said.append(ok({"new": "12", "again": "12"})), said.append(ok({"new": "4821", "again": "4812"})),
                                                                     said.append(ok({"new": "4821", "again": "4821"})), {"new": "4821", "again": "4821"})[-1]
p.change_pin(None)
pump(3, until=lambda: any(a[0] == "change_password" for a in asked))
pump(0.2)
check("a PIN of 2 digits, or two that differ, is refused; 4 are fine", bool(said[0]) and bool(said[1]) and not said[2], str(said))
check("the new PIN goes to nexa-brokerd", ("change_password", {"new_password": "4821"}) in asked and "new PIN" in p.status.get_text(), str(asked))

# ---- Battery ----
p = page("Battery")
pump(0.5)
p.saver.set_active(True)
check("battery saver reaches the MicroBrain", pump(3, until=lambda: mode[0] == "battery-saver"), mode[0])
p.saver.set_active(False)
check("...and goes off again", pump(3, until=lambda: mode[0] == "auto"), mode[0])

# ---- Storage ----
os.makedirs(os.path.expanduser("~/Pictures"), exist_ok=True)
with open(os.path.expanduser("~/Pictures/a.jpg"), "wb") as f:
    f.write(b"x" * 5_000_000)
p = page("Storage")
check("Storage counts the pictures", pump(10, until=lambda: "5.0 MB" in words(p.parts)), str(words(p.parts)))

# ---- Keyboard ----
p = page("Keyboard")
p.size.set_active_id("l")
layout = next(iter(p.layouts), None)
check("there's an alphabet to add", layout is not None)
if layout:
    p.layouts[layout].set_active(True)
pump(0.2)
check("the keyboard's size and alphabets are saved", phoneconf.keyboard() == {"size": "l", "layouts": [layout]}, conf("phone-keyboard"))

# ---- Date & time ----
p = page("Date & time")
p.clock.set_active(False)
pump(0.2)
check("the 12-hour clock is saved", conf("clock") == "12h\n", conf("clock"))
win._select_zone("Africa/Accra")
win._on_apply_zone(None)
check("the time zone goes to nexa-brokerd", pump(4, until=lambda: any(a[0] == "set_timezone" for a in asked)) or os.environ.get("NO_ZONES"), str(asked[-2:]))

# ---- About ----
p = page("About phone")
p.name.set_text("nexa-phone")
p.rename(None)
check("the phone's name is changed", pump(3, until=lambda: ("set_hostname", {"name": "nexa-phone"}) in asked), str(asked[-1:]))

# ---- airplane mode, with the real calls to iwd and BlueZ ----
HERE = os.path.join(REPO, "common", "tests")
mocks = [subprocess.Popen([sys.executable, os.path.join(HERE, f)]) for f in ("mock_iwd.py", "mock_bluez.py")]
state = phone_pages.Radios.state
try:
    check("Wi-Fi and Bluetooth are both there", pump(8, until=lambda: None not in state()), str(state()))
    if state()[1] is False:
        bluetooth.set_powered(True)
    p = page("Wi-Fi")
    r = p.radios
    pump(3, until=lambda: r.wifi.get_active() and r.air.get_sensitive())
    check("both are on: airplane mode is off", r.wifi.get_active() and not r.air.get_active(), str(state()))
    pump(2.0, until=lambda: phone._min_width(win.get_child()) <= 360 and any("SavedNet" in t for t in words(p.list)))
    pump(0.4)
    check("the networks fit the screen, a saved one too", phone._min_width(win.get_child()) <= 360, str(phone._min_width(win.get_child())))
    subprocess.run(["grim", os.path.join(OUT, "phone-wifi.png")])
    r.air.set_active(True)
    check("airplane mode turns both off", pump(4, until=lambda: state() == (False, False)), str(state()))
    pump(2, until=lambda: not r.wifi.get_active())
    check("...and the Wi-Fi switch follows", not r.wifi.get_active() and r.air.get_active())
    check("...and the page says so, without an error", pump(4, until=lambda: p.current.get_text() == "Wi-Fi is off." and not p.status.get_text()),
          p.current.get_text() + "/" + p.status.get_text())
    subprocess.run(["grim", os.path.join(OUT, "phone-airplane.png")])
    r.wifi.set_active(True)
    check("Wi-Fi alone can be on again", pump(4, until=lambda: state() == (True, False)), str(state()))
    pump(2, until=lambda: not r.air.get_active())
    check("...which ends airplane mode", not r.air.get_active())
finally:
    for m in mocks:
        m.kill()

print(f"{len(failures)} failed" if failures else "all passed")
sys.stdout.flush()
os._exit(bool(failures))
