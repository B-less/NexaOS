"""Settings > Display, Sound, Mouse & Touchpad, Wi-Fi, Notifications,
Default Apps, Accessibility and Time & Keyboard, opened like a person
would in a headless Sway: the Display page changes the real screen through
nexa-display (keep and put back), the other pages write what the session
reads. Run with scripts/test-settings-devices.sh. Screenshots go to $OUT."""
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for sub in ("common", "settings-app"):
    sys.path.insert(0, os.path.join(REPO, sub))

import gi  # noqa: E402
from nexa_common import gtk4compat  # noqa: F401,E402  Settings is on GTK 4
from gi.repository import Gtk  # noqa: E402

from nexa_common import displays  # noqa: E402
from nexa_settings import window as SW  # noqa: E402

OUT = os.environ.get("OUT", "/tmp")
HOME = os.environ["HOME"]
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


def shot(name):
    subprocess.run(["grim", os.path.join(OUT, name + ".png")], check=False)


def conf(*parts):
    try:
        with open(os.path.join(HOME, ".config", *parts)) as f:
            return f.read()
    except OSError:
        return ""


# ---- Display > Graphics, after a start that crashed ----
cache = os.path.expanduser("~/.cache/nexa")
os.makedirs(cache + "/desktop-crashes/20261225-120000")
with open(cache + "/desktop-level", "w") as f:
    f.write("1\nnouveau 6.18.58\n")
with open(cache + "/desktop-why", "w") as f:
    f.write("Hyprland ended with status 134 after 3 s\n")
with open(cache + "/desktop-crashes/20261225-120000/nexa-hyprland.log", "w") as f:
    f.write("EGL lost its context in " + os.path.expanduser("~/thing") + "\n")

win = SW.SettingsWindow()
win.set_default_size(1100, 760)
win.show_all()
pump(1.0)

# ---- the sidebar has every new page ----
for name in ("Display", "Sound", "Mouse & Touchpad", "Wi-Fi", "Notifications", "Default Apps", "Accessibility"):
    check(f"sidebar: {name}", name in win.nav_buttons and win.stack.get_child_by_name(name) is not None)

# ---- Display: the real screen, through nexa-display ----
win._on_nav(None, "Display")
page = win.device_pages["Display"]
pump(6, until=lambda: page.screens and not page.loading)
check("Display lists the screen", [s["name"] for s in page.screens] == ["HEADLESS-1"], str(page.screens))
w = page.widgets.get("HEADLESS-1", {})
check("...with resolution, refresh, scale and rotation", {"res", "rate", "scale", "rot"} <= set(w), str(w.keys()))
pump(0.3)
shot("settings-display")
w["scale"].set_active_id("1.5")
page.keep_dialog = lambda: True
page.apply()
pump(8, until=lambda: abs(displays.screens()[0]["scale"] - 1.5) < 0.01 and os.path.exists(displays.saved_path()))
check("Apply + Keep: the screen is at 150 % now", abs(displays.screens()[0]["scale"] - 1.5) < 0.01,
      f"{page.status.get_text()} {displays.screens()[0]['scale']}")
check("...and saved for the next sign-in", json.loads(conf("nexa", "displays.json"))["heads"][0]["scale"] == 1.5)
pump(1, until=lambda: page.widgets.get("HEADLESS-1"))
page.widgets["HEADLESS-1"]["rot"].set_active_id("90")
page.keep_dialog = lambda: False
page.apply()
pump(8, until=lambda: "Put back" in page.status.get_text())
pump(3, until=lambda: displays.screens()[0]["transform"] == "normal")
check("Apply + Put back (or the 15 s running out): as it was", displays.screens()[0]["transform"] == "normal"
      and abs(displays.screens()[0]["scale"] - 1.5) < 0.01, str(displays.screens()))
page.night_on.set_active(True)
page.night_from.set_text("21:00")
page.save_night()
check("Graphics says that simpler graphics are used", page.graphics_now.get_text().startswith("Simpler graphics."), page.graphics_now.get_text())
page.graphics_save.emit("clicked")
pump(4, until=lambda: "Saved as" in page.graphics_said.get_text())
from nexa_common import graphics
text = open(graphics.save_report()).read()
check("...Save a report writes the reason and the log, without the home folder's name",
      "Saved as" in page.graphics_said.get_text() and "status 134" in text and "EGL lost its context in ~/thing" in text,
      page.graphics_said.get_text())
shot("settings-graphics")
page.graphics_retry.emit("clicked")
pump(4, until=lambda: graphics.level() == 0)
check("...Try again: full effects at the next start", graphics.level() == 0 and "next starts" in page.graphics_said.get_text(),
      page.graphics_said.get_text())
check("night light saved", "enabled=1" in conf("nexa", "nightlight.conf") and "from=21:00" in conf("nexa", "nightlight.conf"))

# ---- Sound: no sound server in the test box: says so, doesn't crash ----
win._on_nav(None, "Sound")
pump(4, until=lambda: win.device_pages["Sound"].status.get_text())
check("Sound without a sound server explains itself", "isn't available" in win.device_pages["Sound"].status.get_text(),
      win.device_pages["Sound"].status.get_text())

# ---- Mouse & Touchpad ----
win._on_nav(None, "Mouse & Touchpad")
inp = win.device_pages["Mouse & Touchpad"]
inp.set(tap_to_click=False, left_handed=True)
check("touchpad and mouse choices written for Sway", "tap disabled" in conf("sway", "config.d", "30-nexa-input.conf")
      and "left_handed enabled" in conf("sway", "config.d", "30-nexa-input.conf"))
check("...and for Hyprland", "tap-to-click = false" in conf("hypr", "nexa-input.conf"))
pump(0.3)
shot("settings-input")

# ---- Wi-Fi: no iwd here ----
win._on_nav(None, "Wi-Fi")
pump(4, until=lambda: win.device_pages["Wi-Fi"].status.get_text())
check("Wi-Fi without iwd explains itself", "isn't available" in win.device_pages["Wi-Fi"].status.get_text(),
      win.device_pages["Wi-Fi"].status.get_text())

# ---- Notifications ----
win._on_nav(None, "Notifications")
nt = win.device_pages["Notifications"]
nt.set(position="bottom-right", timeout=10)
nt.mute("Chat", True)
saved = json.loads(conf("nexa", "notifications.json"))
check("notifications: position, time and a muted app are saved for Signals",
      saved == {"timeout": 10, "position": "bottom-right", "muted_apps": ["Chat"], "lock_screen": "apps"}, str(saved))
nt.set(lock_screen="hidden")
check("...and what the lock screen may show", json.loads(conf("nexa", "notifications.json"))["lock_screen"] == "hidden")
pump(0.3)
shot("settings-notifications")

# ---- Default Apps ----
win._on_nav(None, "Default Apps")
pump(0.3)
check("Default Apps builds (with whatever apps are installed)", win.device_pages["Default Apps"].page.get_children())

# ---- Accessibility ----
win._on_nav(None, "Accessibility")
acc = win.device_pages["Accessibility"]
acc.set(text_scale=1.3, cursor_size=32)
pump(6, until=lambda: "Applied" in acc.status.get_text() or "Couldn't" in acc.status.get_text())
check("bigger text and pointer reach GTK's settings", "Noto Sans 13" in conf("gtk-3.0", "settings.ini")
      and "gtk-cursor-theme-size=32" in conf("gtk-3.0", "settings.ini"), acc.status.get_text())
check("...and Sway's pointer", "Adwaita 32" in conf("sway", "config.d", "31-nexa-access.conf"))
acc.set(high_contrast=True)
pump(6, until=lambda: "Applied" in acc.status.get_text())
check("High contrast switches to the High Contrast theme", json.loads(conf("nexa", "theme.json"))["theme"] == "contrast")
acc.set(high_contrast=False)
pump(6, until=lambda: json.loads(conf("nexa", "theme.json"))["theme"] != "contrast")
check("...and off puts the previous theme back", json.loads(conf("nexa", "theme.json"))["theme"] == "horizon",
      conf("nexa", "theme.json"))
pump(0.3)
shot("settings-accessibility")

# ---- Time & Keyboard: 12-hour clock ----
win._on_nav(None, "Time & Keyboard")
win.clock24_switch.set_active(False)
pump(0.3)
check("12-hour clock saved for the top bar", conf("nexa", "clock").strip() == "12h")
check("the manual time is there and usable while automatic time is off",
      win.set_time_btn.get_sensitive() == (not win.ntp_switch.get_active()))

# ---- Overview: Display and Sound objects ----
win._on_nav(None, "Overview")
win.field.refresh()
cell = win.field.cells.get("display")
pump(8, until=lambda: cell is not None and "night light" in cell.summary)
check("Overview: a Display object with the screen's size", cell is not None and "1280 × 800" in cell.summary
      and "150 %" in cell.summary and "night light" in cell.summary, getattr(cell, "summary", None))
check("Overview: Network opens the Wi-Fi page now", SW.LivingField and __import__("nexa_settings.field", fromlist=["BY_KEY"]).BY_KEY["network"][4] == "Wi-Fi")
pump(0.3)
shot("settings-overview")
# ---- Updates: NexaOS itself (a stand-in nexa-update and broker) ----
import socket  # noqa: E402
import threading  # noqa: E402
from nexa_common import broker  # noqa: E402
from nexa_settings import system_pages  # noqa: E402

fake = "/tmp/fake-update"
os.makedirs(fake, exist_ok=True)


def answer(cmd, data):
    with open(f"{fake}/{cmd}.json", "w") as f:
        json.dump(data, f)


with open(f"{fake}/nexa-update", "w") as f:
    f.write(f'#!/bin/sh\ncat {fake}/$1.json\n')
os.chmod(f"{fake}/nexa-update", 0o755)
os.environ["NEXA_UPDATE_BIN"] = f"{fake}/nexa-update"
os.environ["NEXA_UPDATE_POLL"] = "0.2"
asked = []


def serve(sock):
    while True:
        conn, _ = sock.accept()
        asked.append(json.loads(conn.makefile().readline())["action"])
        conn.sendall(b'{"ok": true, "result": {"done": "Downloading the update"}}\n')
        conn.close()


srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(f"{fake}/broker.sock")
srv.listen()
threading.Thread(target=serve, args=(srv,), daemon=True).start()
broker.SOCKET = f"{fake}/broker.sock"
system_pages._confirm = lambda *a, **k: True

current = {"version": "3.2.0", "build": 41}
answer("status", {"current": current, "reinstall": [], "download": None})
answer("check", {"current": current, "available": True, "blocked": "Turn on Keep my files first.",
                 "latest": {"version": "3.2.0", "build": 42, "date": "2026-12-23", "notes": "New lock screen.",
                            "download": 873_000_000}, "reinstall": [], "download": None})
win._on_nav(None, "Updates")
up = win.updates_page
pump(3, until=lambda: "build 41" in up.os_version.get_text())
check("Updates says which NexaOS this is", up.os_version.get_text() == "NexaOS 3.2.0 · build 41", up.os_version.get_text())
up._os_check()
pump(5, until=lambda: "available" in up.os_status.get_text())
check("a newer NexaOS is offered, with its size", "build 42" in up.os_status.get_text() and "873 MB" in up.os_status.get_text(),
      up.os_status.get_text())
check("...but not installable while something is in the way, which it says",
      not up.os_install_btn.get_visible() and "Keep my files" in up.os_status.get_text(), up.os_status.get_text())
answer("check", {"current": current, "available": True, "blocked": None,
                 "latest": {"version": "3.2.0", "build": 42, "date": "2026-12-23", "notes": "New lock screen.",
                            "download": 873_000_000}, "reinstall": [], "download": None})
up._os_check()
pump(5, until=lambda: up.os_install_btn.get_visible())
check("with nothing in the way: Download and install", up.os_install_btn.get_visible()
      and up.os_notes.get_text() == "New lock screen.", up.os_notes.get_text())
shot("settings-updates-available")
answer("status", {"current": current, "download": {"state": "downloading", "done": 300_000_000,
                                                    "total": 873_000_000, "running": True}})
up._os_install()
pump(8, until=lambda: "300 MB" in up.os_status.get_text())
check("installing asks the broker", asked == ["os_update"], str(asked))
check("the download's progress shows", up.os_bar.get_visible() and "300 MB of 873 MB" in up.os_status.get_text()
      and 0.3 < up.os_bar.get_fraction() < 0.4, up.os_status.get_text())
shot("settings-updates-downloading")
answer("status", {"current": current, "waiting_for_restart": True,
                  "download": {"state": "ready", "message": "NexaOS 3.2.0 (build 42) is ready. Restart to finish."}})
pump(8, until=lambda: up.restart_btn.get_visible())
check("when it's ready: restart to finish", up.restart_btn.get_visible() and not up.os_bar.get_visible()
      and "Restart to finish" in up.os_status.get_text(), up.os_status.get_text())
shot("settings-updates-ready")
up._restart()
pump(5, until=lambda: "reboot" in asked)
check("Restart now restarts", asked[-1] == "reboot", str(asked))
answer("status", {"current": current, "rolled_back": True, "reinstall": ["gimp"], "download": None})
up.restart_btn.set_visible(False)
up.reload()
pump(5, until=lambda: up.reinstall_row.get_visible())
check("a failed update is explained, and lost packages offered again",
      "went back" in up.os_status.get_text() and "gimp" in up.reinstall_label.get_text(), up.os_status.get_text())
up._reinstall()
pump(5, until=lambda: "install_packages" in asked)
check("...through the broker", asked[-1] == "install_packages", str(asked))
win.destroy()
print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
