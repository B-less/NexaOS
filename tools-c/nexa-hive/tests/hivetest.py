"""What the tests of nexa-hive share: a pointer (nexa-vpointer) as the finger
on a 720x1440 headless Sway at scale 2 (as nexa-desktop sets on a phone), what
nexa-hive says it shows, and nexa-hive itself with stand-in apps."""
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


def end():
    """Stop nexa-hive; the test's exit status."""
    hive.send_signal(signal.SIGTERM)
    hive.wait(5)
    print("all passed" if not fails else f"{fails} failed")
    return 1 if fails else 0
