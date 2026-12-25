"""The phone's home (nexa-hive) on a 720x1440 headless Sway at scale 2 (as nexa-desktop
sets on a phone), used with a
pointer (nexa-vpointer) as the finger. Run by scripts/test-hive.sh;
screenshots go to $OUT."""
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time

HIVE, VP, OUT = "/tmp/bin/nexa-hive", "/src/build/test/nexa-vpointer", os.environ.get("OUT", "/tmp")
STATE = "/tmp/hive.state"
W, H = 720, 1440
U = W / 360   # pixels to one of the phone's units (the output's scale): the finger moves in pixels
HERE = os.path.dirname(os.path.abspath(__file__))
CELL = (W / 2, H - 20)
fails = 0


def check(ok, what, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + what + ("" if ok or detail == "" else f"  ({detail})"), flush=True)
    fails += not ok


def st():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def wait(cond, secs=6.0):
    end = time.time() + secs
    while time.time() < end:
        try:
            if cond():
                return True
        except (KeyError, TypeError, IndexError, StopIteration):
            pass
        time.sleep(0.08)
    return False


def finger(*args):
    subprocess.run([VP, str(W), str(H), *map(str, args)], check=True, timeout=20)


def tap(x, y):
    finger("move", x, y, "wait", 60, "click", "wait", 60)


def swipe(x, y, x2, y2):
    finger("move", x, y, "wait", 60, "press", "drag", x2, y2, "release", "wait", 60)


def shot(name):
    subprocess.run(["grim", os.path.join(OUT, name)], check=False)


def notify(app, title, body, desktop=""):
    hints = "{'desktop-entry': <'%s'>}" % desktop if desktop else "{}"
    subprocess.run(["gdbus", "call", "--session", "-d", "org.freedesktop.Notifications", "-o", "/org/freedesktop/Notifications",
                    "-m", "org.freedesktop.Notifications.Notify", app, "0", "", title, body, "[]", hints, "9000"], check=True, capture_output=True)


def at(t):
    return [t[0], t[1] * U, t[2] * U, t[3]]


def tile(app):
    return at(next(t for t in st()["tiles"] if t[0] == app))


def toggle(name):
    return at(next(t for t in st()["toggles"] if t[0] == name))


def tap_tile(app):
    while tile(app)[1] > W and st()["scroll"] < st()["scroll_max"]:  # on a later page
        swipe(600, 800, 200, 800)
        time.sleep(0.9)
    _, x, y, _ = tile(app)
    tap(x, y)


def workspaces():
    tree = json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True).stdout)
    out = {}

    def walk(n, ws):
        ws = n.get("num", ws) if n.get("type") == "workspace" else ws
        if n.get("app_id"):
            out.setdefault(n["app_id"], []).append((ws, {k: v * U for k, v in n["rect"].items()}))
        for c in n.get("nodes", []) + n.get("floating_nodes", []):
            walk(c, ws)
    walk(tree, None)
    return out


# The system's own desktop files, each starting a stand-in window.
apps = os.path.expanduser("~/.local/share/applications")
os.makedirs(apps, exist_ok=True)
for path in sorted(glob.glob("/desktop/*.desktop")):
    text, base = open(path).read(), os.path.basename(path)[:-8]
    text = re.sub(r"(?m)^(TryExec|DBusActivatable)=.*\n", "", text)
    text = re.sub(r"(?m)^Terminal=.*$", "Terminal=false", text)
    with open(os.path.join(apps, base + ".desktop"), "w") as f:
        f.write(re.sub(r"(?m)^Exec=.*$", f"Exec=python3 {HERE}/fakeapp.py {base}", text))

env = dict(os.environ, NEXA_HIVE_STATE=STATE, NEXA_HIVE_HOUR="18")
hive = subprocess.Popen(["nexa-hive"], executable=HIVE, env=env, stderr=open("/tmp/hive.err", "w"))

check(wait(lambda: len(st()["tiles"]) >= 10), "home shows a tile for every app", str(st())[:300])
ids = [t[0] for t in st().get("tiles", [])]
check(ids[:4] == ["nexa-phone", "nexa-messages", "nexa-browser", "nexa-camera"], "the four used most come first", str(ids))
check(not {"nexa-power", "nexa-nexus", "foot-server", "footclient", "nexa-volume"} & set(ids), "PC panels aren't on it", str(ids))
dock, first = st()["tiles"][:4], [t for t in st()["tiles"][4:] if t[1] < W / U]
check(all(20 < t[1] < W / U - 20 for t in dock + first), "no icon is cut by the screen's edge")
check(len({t[2] for t in dock}) == 1 and all(dock[0][2] > t[2] + 40 for t in first), "they are in the dock, under the others", str(dock))
check(st()["across"] == 4 and len({t[2] for t in first[:4]}) == 1 and [t[1] for t in first[4:8]] == [t[1] for t in first[:4]],
      "four icons in a row, and the next row straight under them", str(first[:5]))
check(st()["scroll_max"] >= W / U and any(t[1] > W / U for t in st()["tiles"]), "those that don't fit are on the next page", str(st()["scroll_max"]))
check(wait(lambda: 40 < st()["glyph_px"] < 90), "glyphs are drawn at the screen's own pixels", str(st()["glyph_px"]))
time.sleep(0.8)
shot("hive-1-home.png")

swipe(600, 800, 200, 800)
check(wait(lambda: st()["scroll"] == W / U), "a swipe turns the page", str(st().get("scroll")))
time.sleep(0.3)
shot("hive-2-page.png")
check(st()["windows"] == 0 and not st()["starting"], "a swipe that starts on an icon doesn't open it")
swipe(300, 800, 360, 800)
check(wait(lambda: st()["scroll"] == W / U), "a small one lets it fall back")
swipe(200, 800, 600, 800)
check(wait(lambda: st()["scroll"] == 0), "and one the other way turns it back", str(st().get("scroll")))
swipe(200, 800, 700, 800)
check(wait(lambda: st()["scroll"] == 0), "there is nothing before the first page", str(st().get("scroll")))

# Starting an app
_, fx, fy, _ = tile("nexa-files")
tap(fx, fy)
check(wait(lambda: st()["starting"] == "nexa-files" or st()["front"] == "nexa-files", 3), "a tap on Files starts it")
time.sleep(0.25)
shot("hive-3-starting.png")
check(wait(lambda: st()["front"] == "nexa-files", 12), "its window comes to the front", str(st())[:200])
r = workspaces().get("nexa-files", [(0, {})])[0][1]
check(r.get("x") == 0 and r.get("width") == W and r.get("y") == round(26 * U) and r.get("height") == H - round(26 * U) - round(28 * U),
      "it has the whole screen between the line and the Cell", str(r))
time.sleep(0.4)
shot("hive-4-app.png")

full = workspaces()["nexa-files"][0][1]["height"]
tap(W - 32 * U, H - 28)
check(wait(lambda: workspaces()["nexa-files"][0][1]["height"] < full - 300, 4), "the keyboard key brings the on-screen keyboard, and the app makes room",
      str(workspaces()["nexa-files"]))
time.sleep(0.5)
shot("hive-4b-keyboard.png")
tap(W - 32 * U, H - 28)
check(wait(lambda: workspaces()["nexa-files"][0][1]["height"] == full, 4), "and puts it away")

tap(*CELL)
check(wait(lambda: st()["home"] == 1 and st()["windows"] == 1), "the Cell goes home; Files stays open")
check(tile("nexa-files")[3] == 1 and tile("nexa-notes")[3] == 0, "its tile shows it is open")
tap_tile("nexa-notes")
check(wait(lambda: st()["front"] == "nexa-notes", 12), "Notes opens")
ws = workspaces()
check(ws["nexa-files"][0][0] != ws["nexa-notes"][0][0], "each app has a workspace of its own", str(ws))
swipe(360, H - 20, 200, H - 20)
check(wait(lambda: st()["front"] == "nexa-files"), "a drag along the Cell goes to the other app", st().get("front"))
swipe(360, H - 20, 520, H - 20)
check(wait(lambda: st()["front"] == "nexa-notes"), "and back", st().get("front"))
subprocess.Popen(["python3", f"{HERE}/fakeapp.py", "nexa-calc"])
check(wait(lambda: st()["front"] == "nexa-calc" and len({workspaces()[a][0][0] for a in ("nexa-files", "nexa-notes", "nexa-calc")}) == 3, 12),
      "an app opened by another app gets its own workspace too", str(workspaces()))

# Open apps
swipe(360, H - 20, 360, H - 300)
check(wait(lambda: st()["sheet"] == "open" and st()["pull"] > 0.98), "a drag up from the Cell shows the open apps", str(st())[:250])
time.sleep(1.8)
shot("hive-5-open.png")
swipe(360, 700, 360, 200)
check(wait(lambda: st()["windows"] == 2), "a card thrown up closes its app", str(st().get("windows")))
time.sleep(0.8)
tap(360, 700)
check(wait(lambda: st()["sheet"] == "" and st()["front"] == "nexa-notes"), "a tap on a card brings its app back", str(st())[:200])

# The sheet
tap(*CELL)
wait(lambda: st()["front"] == "" and st()["sheet"] == "")
time.sleep(0.4)
swipe(300, 700, 300, 1300)
check(wait(lambda: st()["sheet"] == "quick" and st()["pull"] > 0.98), "a drag down on the home brings the sheet")
swipe(300, 1300, 300, 500)
wait(lambda: st()["sheet"] == "")
tap_tile("nexa-notes")
wait(lambda: st()["front"] == "nexa-notes")
swipe(300, 20, 300, 900)
check(wait(lambda: st()["sheet"] == "quick" and st()["pull"] > 0.98), "the line pulls down the sheet", str(st())[:250])
notify("Nexa Mail", "Kofi", "Are we still on for Saturday?")
notify("Files", "Copy finished", "24 photos are in Pictures")
check(wait(lambda: st()["notes"] == 2), "notifications are listed", str(st().get("notes")))
time.sleep(0.8)
shot("hive-6-sheet.png")
_, qx, qy, _ = toggle("Quiet")
tap(qx, qy)
check(wait(lambda: st()["quiet"] == 1 and "do-not-disturb" in subprocess.run(["nexa-signalctl", "mode"], capture_output=True, text=True).stdout),
      "Quiet turns notifications' sounds and banners off")
tap(qx, qy)
check(wait(lambda: st()["quiet"] == 0), "and on again")
ny = st()["notes_y"] * U
swipe(200, ny + 30 * U + 60, 620, ny + 30 * U + 60)
check(wait(lambda: st()["notes"] == 1), "a note thrown aside goes away", str(st().get("notes")))
tap(W - 60, ny + 10 * U)
check(wait(lambda: st()["notes"] == 0), "Clear clears the rest", str(st().get("notes")))
vx, vy, vw, vh = (v * U for v in st()["volume_at"])
check(vh > 2 * vw * 0.9 and vx + vw < W, "the volume is a tall slider", str(st()["volume_at"]))
_, px, py, _ = toggle("Power")
tap(px, py)
time.sleep(0.5)
shot("hive-7-power.png")
swipe(300, 1350, 300, 500)
check(wait(lambda: st()["sheet"] == ""), "a drag up puts the sheet away", str(st())[:200])

# A banner
notify("Nexa Mail", "Ama", "I sent you the pictures from Kumasi", "nexa-ai")
check(wait(lambda: st()["banner"] == "shown"), "a notification comes down as a banner")
time.sleep(0.7)
shot("hive-8-banner.png")
swipe(360, 80, 360, 10)
check(wait(lambda: st()["banner"] == ""), "a drag on it sends it away")

# Hold a tile
tap(*CELL)
wait(lambda: st()["home"] == 1)
_, x, y, _ = tile("nexa-ai")
finger("move", x, y, "wait", 60, "press", "wait", 700, "release")
check(wait(lambda: st()["menu"] == "nexa-ai"), "holding a tile opens its choices")
time.sleep(0.3)
shot("hive-9-menu.png")
for letter, n in (("L", 3), ("S", 5), ("M", 4)):
    tap(W - 122 * U + (n - 4) * -66 * U, H - (28 + 160) * U)
    check(wait(lambda: st()["across"] == n and st()["menu"] == "nexa-ai"), f"{letter} puts {n} tiles in a row, and the choices stay")
    check(open(os.path.expanduser("~/.config/nexa/phone-tiles")).read() == f"{n}\n", "and is remembered")
    check(len({t[2] for t in st()["tiles"][4:4 + n]}) == 1 and st()["tiles"][4 + n][2] > st()["tiles"][4][2], "the icons are laid out again")
    time.sleep(0.3)
    shot(f"hive-9-size-{letter}.png")
tap(360, H - 118 * U)
check(wait(lambda: st()["menu"] == "" and [t[0] for t in st()["tiles"]].index("nexa-ai") > 5), "no longer kept, it moves down among the others",
      str([t[0] for t in st()["tiles"]]))

swipe(600, 800, 200, 800)
wait(lambda: st()["scroll"] > 0)
tap(*CELL)
check(wait(lambda: st()["scroll"] == 0), "a tap on the bar goes back to the first page", str(st().get("scroll")))

# Search
tap(360, st()["core_y"] * U)
check(wait(lambda: st()["searching"] == 1 and st()["keyboard"] == 1), "the Core starts a search and calls the keyboard")
subprocess.run(["wtype", "-d", "60", " se"], check=False)  # wtype's first key is lost
check(wait(lambda: st()["query"].strip() == "se" and st()["tiles"][0][0] == "nexa-settings"), "typing finds Settings", str(st())[:400])
time.sleep(0.3)
shot("hive-10-search.png")
subprocess.run(["wtype", "-d", "60", " \n"], check=False)
check(wait(lambda: st()["front"] == "nexa-settings" and st()["searching"] == 0, 12), "Enter opens the first one", str(st())[:200])

# Hold the Core in the dock: Nexa AI
tap(*CELL)
wait(lambda: st()["front"] == "")
core = (360, st()["core_y"] * U)
finger("move", *core, "wait", 60, "press", "wait", 700, "release")
check(wait(lambda: st()["front"] == "nexa-ai", 12), "holding the Core opens Nexa AI", str(st())[:200])
tap(*CELL)
wait(lambda: st()["front"] == "")
# Hold the Cell: Nexa AI
finger("move", *CELL, "wait", 60, "press", "wait", 700, "release")
check(wait(lambda: st()["front"] == "nexa-ai", 12), "holding the Cell opens Nexa AI", str(st())[:200])
finger("move", 360, H - 20, "wait", 60)
swipe(360, H - 20, 360, H - 300)
wait(lambda: st()["sheet"] == "open" and st()["pull"] > 0.98)
tap(360, H - 74 * U)
check(wait(lambda: st()["windows"] == 0 and st()["sheet"] == ""), "Close all closes them all", str(st())[:200])

# Settings writes these; the home follows at once.
nexa = os.path.expanduser("~/.config/nexa")


def choose(name, text):
    with open(os.path.join(nexa, name + ".new"), "w") as f:
        f.write(text)
    os.replace(os.path.join(nexa, name + ".new"), os.path.join(nexa, name))


choose("phone-tiles", "5\n")
check(wait(lambda: st()["across"] == 5), "Settings > Home screen: small icons", str(st().get("across")))
for i, kind in enumerate(("dawn", "day", "dusk", "night")):
    choose("phone-sky", kind + "\n")
    check(wait(lambda: st()["sky"] == i), f"...the sky of {kind}", str(st().get("sky")))
choose("phone-sky", "auto\n")
check(wait(lambda: st()["sky"] == 2), "...and the hour's own again (18:00: dusk)", str(st().get("sky")))
choose("clock", "12h\n")
hour12 = str((time.localtime().tm_hour + 11) % 12 + 1)
check(wait(lambda: st()["clock"].split(":")[0] == hour12), "Settings > Date & time: a 12-hour clock", st().get("clock", ""))
time.sleep(0.4)
shot("hive-11-chosen.png")
choose("clock", "24h\n")
check(wait(lambda: st()["clock"].split(":")[0] == time.strftime("%H")), "...and 24 hours again", st().get("clock", ""))
was = st()["kbd_pid"]
choose("phone-keyboard", "size=l\nlayouts=greek,nonsense\n")
check(wait(lambda: st()["kbd_pid"] not in (0, was) and st()["kbd"] == "l simple,special,emoji,greek", 10),
      "Settings > Keyboard: it starts again, large and with Greek", str((was, st().get("kbd_pid"), st().get("kbd"))))
time.sleep(1)
cmd = open(f"/proc/{st()['kbd_pid']}/cmdline").read().split("\0")
check("250" in cmd and "simple,special,emoji,greek" in cmd, "...which the running keyboard has", str(cmd))
choose("accessibility.json", '{\n "reduce_motion": true\n}\n')
check(wait(lambda: st()["animations"] == 0), "Settings > Accessibility: Reduce motion stops the springs")

check(hive.poll() is None, "nexa-hive is still running", open("/tmp/hive.err").read()[-300:])
rss = int(next(l for l in open(f"/proc/{hive.pid}/status") if l.startswith("VmRSS")).split()[1]) / 1024
print(f"     {rss:.0f} MB")
t0 = sum(map(int, open(f"/proc/{hive.pid}/stat").read().split()[13:15]))
time.sleep(3)
t1 = sum(map(int, open(f"/proc/{hive.pid}/stat").read().split()[13:15]))
check(t1 - t0 <= 3, "it uses no processor time while nothing moves", f"{t1 - t0} ticks in 3 s")
hive.terminate()
hive.wait(5)
for hour, name in ((12, "day"),):  # nexa-locker's test and the choice above show the others
    env["NEXA_HIVE_HOUR"] = str(hour)
    h = subprocess.Popen(["nexa-hive"], executable=HIVE, env=env, stderr=open("/tmp/hive.err", "a"))
    time.sleep(2)
    shot(f"hive-sky-{name}.png")
    h.terminate()
    h.wait(5)
err = open("/tmp/hive.err").read()
check("CRITICAL" not in err and "Gtk-WARNING" not in err and "Gdk" not in err, "no GTK warnings", err[-400:])
print(f"{fails} failed" if fails else "all passed")
sys.exit(bool(fails))
