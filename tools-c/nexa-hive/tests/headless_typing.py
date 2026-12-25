"""The on-screen keyboard comes where there is a cursor and goes when it leaves
(nexa-hive's typing.c, nexa_common/phone.py), in GTK 3 and GTK 4 apps. Run by
scripts/test-hive.sh; screenshots go to $OUT."""
from hivetest import *  # noqa: F401,F403
import hivetest

wait(lambda: len(st()["tiles"]) >= 10)

def field():
    try:
        return json.load(open("/tmp/fieldapp.json"))
    except (OSError, ValueError):
        return {}


def do(what):
    open("/tmp/fieldapp.do", "w").write(what)


def kbd(on, secs=5):
    return wait(lambda: st()["keyboard"] == on, secs)


def key(col, row):
    """A key of wvkbd, 210 units high over the Cell: 4 rows, 10 to the first."""
    x, y = (col + 0.5) * W / 10, H - (28 + 210) * U + (row + 0.5) * 52.5 * U
    finger("move", x - 6, y, "move", x, y, "wait", 60, "click", "wait", 60)  # it reads the place from a movement


TOP = 26 * U  # of the app's window
for gtk in "3", "4":
    tag = f"GTK {gtk}: "
    for f in glob.glob("/tmp/fieldapp.*"):
        os.remove(f)
    app = subprocess.Popen(["python3", f"{HERE}/fieldapp.py", f"fields{gtk}", gtk], stderr=open(f"/tmp/fields{gtk}.err", "w"),
                           env=dict(os.environ, NEXA_PHONE="1", GTK_IM_MODULE="wayland", PYTHONPATH="/src/common"))
    check(wait(lambda: st()["front"] == f"fields{gtk}" and field()["high"] > 500, 20), tag + "the app with text fields opens", str(st().get("front")))
    time.sleep(1.2)
    check(st()["keyboard"] == 0, tag + "no keyboard before a field is tapped")
    high = field()["high"]
    tap(W / 2, TOP + field()["top_y"] * U)
    check(kbd(1), tag + "a tap in a field opens the keyboard")
    check(wait(lambda: field()["high"] < high - 150), tag + "and the app makes room", str(field()))
    time.sleep(0.6)
    shot(f"hive-4b-keyboard-gtk{gtk}.png")
    key(3, 0)
    check(wait(lambda: len(field()["top"]) == 1), tag + "its keys write in the field", str(field()))
    tap(W / 2, TOP + (field()["top_y"] + 120) * U)
    check(kbd(0), tag + "a tap beside the field puts it away")
    check(wait(lambda: field()["high"] == high), tag + "and the app has the whole screen again")
    # A slow phone: the keyboard only gets to look after both were said.
    pid = int(subprocess.run(["pgrep", "-x", "wvkbd-mobintl"], capture_output=True, text=True).stdout)
    os.kill(pid, signal.SIGSTOP)
    tap(W / 2, TOP + field()["top_y"] * U)
    kbd(1)
    tap(W / 2, TOP + (field()["top_y"] + 120) * U)
    kbd(0)
    os.kill(pid, signal.SIGCONT)
    time.sleep(3.5)
    check(field()["high"] == high, tag + "a keyboard that is late still ends up away", str(field()))
    do("low")
    check(kbd(1), tag + "the cursor in a field far down opens it too")
    check(wait(lambda: 60 < field()["low_y"] < field()["high"] - 10), tag + "and that field slides above the keyboard", str(field()))
    swipe(360, 6, 360, 900)
    check(kbd(0), tag + "quick settings put it away")
    swipe(360, 1200, 360, 300)
    check(wait(lambda: st()["mode"] == "closed") if "mode" in st() else True, tag + "the sheet closes")
    check(kbd(1), tag + "and it is back with the cursor after them")
    do("other")
    check(kbd(0), tag + "another page of the app: it goes")
    do("fields")
    do("dialog")
    check(kbd(1), tag + "a dialog that asks for a PIN opens it", str(st())[-300:])
    time.sleep(0.8)
    shot(f"hive-4c-dialog-gtk{gtk}.png")
    r = [v for v in workspaces().get(f"fields{gtk}", []) if v[1]["height"] < 500 * U]
    check(all(v[1]["y"] >= TOP and v[1]["y"] + v[1]["height"] <= H - (28 + 210) * U + 2 for v in r), tag + "and is all above it", str(r))
    key(3, 0)
    check(wait(lambda: len(field()["secret"] or "") == 1), tag + "its keys write the PIN", str(field()))
    app.terminate()
    app.wait(5)
    check(kbd(0), tag + "the app ends: the keyboard goes with it")
sys.exit(hivetest.end())
