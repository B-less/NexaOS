"""nexa-screen end to end in a headless Sway: real NexaOS apps (Settings,
Calculator) read and used through the accessibility bus, typing with
wtype, the refusals (password fields, a lock screen, Super+Escape, Super
shortcuts, no pointer), what you see while it works (the border, Nexa's
pointer on the pressed button, your click getting through, gone when done),
and, when the UGround model is there, clicks by
sight through the real Nexa Mind. Run by scripts/test-nexa-screen.sh;
screenshots go to $OUT."""
import json
import os
import subprocess
import sys
import time

X = "/src/build/test/nexa-screen"
VP = "/src/build/test/nexa-vpointer"
OUT = os.environ.get("OUT", "/tmp")
fails = 0


def check(ok, what, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + what + ("" if ok or not detail else f"  ({detail})"))
    fails += not ok


def q(tool, **args):
    p = subprocess.run([X], input=json.dumps({"tool": tool, "args": args}).encode(), capture_output=True, timeout=400)
    return json.loads(p.stdout)


def lines(app):
    r = q("elements", app=app)
    return r.get("result", {}).get("elements", []) if r["ok"] else []


def line_with(app, words):
    return next((l for l in lines(app) if words in l), "")


def start(app_dir, module, title):
    env = dict(os.environ, PYTHONPATH=f"/src/{app_dir}:/src/common")
    p = subprocess.Popen(["python3", "-m", module], env=env, stdout=subprocess.DEVNULL, stderr=open(f"/tmp/{module}.log", "w"))
    for _ in range(60):
        tree = subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True).stdout
        if f'"name": "{title}"' in tree:
            time.sleep(1.5)
            return p
        time.sleep(0.25)
    return p


def shot(name):
    subprocess.run(["grim", os.path.join(OUT, name)])


def frame():
    """The screen as (width, height, RGB bytes)."""
    raw = subprocess.run(["grim", "-t", "ppm", "-"], capture_output=True).stdout
    head = raw.split(b"\n", 3)
    w, h = map(int, head[1].split())
    return w, h, head[3]


def px(f, x, y):
    i = (y * f[0] + x) * 3
    return tuple(f[2][i:i + 3])


def bluish(c):
    """Nexa's accent (#4da3ff), solid or see-through over anything here."""
    return c[2] - c[0] > 90


def accent(c):
    return all(abs(a - b) <= 30 for a, b in zip(c, (0x4d, 0xa3, 0xff)))


# ---- Settings, by name and by number
start("settings-app", "nexa_settings", "Settings")
t0 = time.time()
r = q("elements", app="settings")
ms = int((time.time() - t0) * 1000)
els = r.get("result", {}).get("elements", [])
check(r["ok"] and any('button "Personalization"' in l for l in els), "Settings' buttons are read by name",
      json.dumps(r)[:300])
check(els and "Minimize" not in els[0] and not any(l.endswith('"Close"') for l in els[:2]),
      "the title bar's own buttons are left out", str(els[:3]))
check(ms < 3000, f"reading the window is quick ({ms} ms in all, {r.get('result', {}).get('ms')} ms reading)")

r = q("press", name="Glass windows", app="settings")
check(not r["ok"] and "another page" in r["error"] and '"Personalization"' in r["error"],
      "a switch on another page: it says to open the page, and which pages there are", r.get("error", ""))
r = q("press", name="Personalization", app="settings")
check(r["ok"], "press by name: Personalization", str(r))
before = line_with("settings", "Glass windows")
r = q("press", name="Glass windows", app="settings")
after = line_with("settings", "Glass windows")
check(r["ok"] and before.endswith(" on") and after.endswith(" off") and r["result"]["now"] == ["off"],
      "a toggle is switched off, and says so", f"{before} -> {after} {r}")
r = q("press", name="account", app="settings")
check(not r["ok"], "a name never matches the middle of a label")

top = line_with("settings", 'dropdown "Top bar"')
n = int(top.split("]")[0][1:]) if top else 0
r = q("choose", n=n, option="hide")
check(r["ok"] and r["result"]["now"] == "Hide when not in use" and "Hide when not in use" in line_with("settings", "Top bar"),
      "a dropdown's option is chosen by part of its name", f"{top} {r}")
r = q("set_value", name="28% see-through", value=40)
check(r["ok"] and abs(r["result"]["now"] - 40) < 0.01, "a slider is moved", str(r))
shot("screen-1-settings.png")

# ---- refusals
# A process named as the lock screen is (its comm), alive while we look.
lp = subprocess.Popen(["python3", "-c", "import ctypes, time; ctypes.CDLL(None).prctl(15, b'nexa-locker'); time.sleep(60)"])
time.sleep(0.5)
r = q("elements", app="settings")
check(not r["ok"] and "locked" in r["error"], "nothing is read while the screen is locked", str(r))
lp.kill()
lp.wait()
r = q("elements", app="settings")
check(r["ok"], "...and read again once it is gone", str(r)[:200])

subprocess.run([X, "stop"], capture_output=True)
r = q("press", name="Overview", app="settings")
check(not r["ok"] and r["error"].startswith("stopped:"), "after Super+Escape nothing is pressed", str(r))
subprocess.run([X, "resume"], capture_output=True)
r = q("press", name="Overview", app="settings")
check(r["ok"], "a new task resumes", str(r))
r = q("set_text", name="Search", app="settings", text="wifi")
check(r["ok"] and r["result"]["now"] == "wifi", "a text field is filled (Overview's search)", str(r))

r = q("keys", keys="super+shift+e")
check(not r["ok"] and "Super" in r["error"], "Super shortcuts (the desktop's) are refused")

# A window with a password field, focused.
pw = subprocess.Popen(["python3", "-c", """
import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk, GLib
GLib.set_prgname("pw-test")
w = Gtk.Window(title="Sign in"); b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
u = Gtk.Entry(); u.set_placeholder_text("Name"); p = Gtk.Entry(); p.set_visibility(False); p.set_text("hunter2")
b.add(u); b.add(p); w.add(b); w.connect("destroy", Gtk.main_quit); w.show_all(); p.grab_focus(); Gtk.main()
"""])
time.sleep(3)
r = q("elements", app="pw-test")
els = r.get("result", {}).get("elements", [])
pf = next((l for l in els if "password field" in l), "")
check(pf and "hunter2" not in json.dumps(r), "a password field is listed, never what it holds", json.dumps(r)[:300])
n = int(pf.split("]")[0][1:]) if pf else 0
r = q("set_text", n=n, text="x")
check(not r["ok"] and "password" in r["error"], "filling a password field is refused", str(r))
r = q("type", app="pw-test", text="secret")
check(not r["ok"] and "password" in r["error"], "typing while the cursor is in a password field is refused", str(r))
pw.kill()

# ---- no pointer on the seat: refused before the slow look
r = q("click", target="the 9 button", app="settings")
check(not r["ok"] and "no mouse or touchpad" in r["error"], "no pointer: clicking by sight says why at once", str(r))

# ---- Calculator: typing and keys (wtype)
start("calculator", "nexa_calc", "Calculator")
r = q("type", app="calculator", text="12+30")
r2 = q("keys", app="calculator", keys="enter")
display = q("elements", app="calculator").get("result", {}).get("text", [])
check(r["ok"] and r2["ok"] and "42" in display, "typing 12+30 and Enter into the Calculator gives 42", f"{r} {r2} {display}")
r = q("press", name="C", app="calculator")
check(r["ok"], "press by name: C clears", str(r))

# ---- what you see while Nexa AI works: the border, label and Nexa's
# pointer on what it presses; clicks still reach the app; gone when done
EDGES = ((1, 400), (1278, 400), (640, 1), (640, 798))
q("done")
off = frame()
seven = q("find", name="7", app="calculator").get("result", {}).get("at")
r = q("press", name="7", app="calculator")
on = frame()
shot("screen-2-overlay.png")
check(r["ok"] and all(bluish(px(on, x, y)) for x, y in EDGES) and not any(bluish(px(off, x, y)) for x, y in EDGES),
      "while it works, a border in the accent colour runs round the screen",
      f"{[px(on, x, y) for x, y in EDGES]} before {[px(off, x, y) for x, y in EDGES]}")
if seven:
    x, y, w, h = seven
    tip = (x + w // 2 + 3, y + h // 2 + 10)
    ring = (x - 4, y + h // 2)
    check(accent(px(on, *tip)) and px(on, *tip) != px(off, *tip),
          "Nexa's pointer has glided onto the button it pressed", f"{seven} {px(on, *tip)} before {px(off, *tip)}")
    check(bluish(px(on, *ring)) and not bluish(px(off, *ring)),
          "the pressed button is outlined", f"{px(on, *ring)} before {px(off, *ring)}")
else:
    check(False, "find gives where the 7 button is", str(seven))
eight = q("find", name="8", app="calculator").get("result", {}).get("at")
if eight:
    x, y, w, h = eight
    subprocess.run([VP, "1280", "800", "move", str(x + w // 2), str(y + h // 2), "click", "wait", "300"], timeout=20)
display = q("elements", app="calculator").get("result", {}).get("text", [])
check(any("78" in t for t in display), "with the border up, your own click still reaches the app (7 then a click on 8)",
      f"{eight} {display}")
r = q("done")
gone = frame()
check(r["ok"] and not any(bluish(px(gone, x, y)) for x, y in EDGES), "when the task is done the border and pointer go",
      str([px(gone, x, y) for x, y in EDGES]))
q("press", name="C", app="calculator")
q("stop")
stopped = frame()
check(not any(bluish(px(stopped, x, y)) for x, y in EDGES), "Super+Escape takes the border away at once")
q("resume")

# ---- by sight (needs the UGround model and a pointer)
if os.path.exists("/var/lib/nexa-mind/models/UGround-V1-2B.Q4_K_M.gguf"):
    vp = subprocess.Popen([VP, "1280", "800", "wait", "900000"])
    time.sleep(1)
    times = []
    for target in ("the 9 button", "the × button", "the 4 button", "the = button"):
        r = q("click", target=target, app="calculator")
        if r["ok"]:
            times.append(r["result"]["seconds"])
        else:
            check(False, f"click by sight: {target}", str(r))
    display = q("elements", app="calculator").get("result", {}).get("text", [])
    check("36" in display, f"by sight: 9 × 4 = clicked, the display shows 36 (seconds per look: {times})", str(display))
    shot("screen-3-calculator.png")
    vp.kill()
else:
    print("SKIP clicks by sight (no UGround model in /var/lib/nexa-mind/models)")

print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
