"""Back with a swipe from the screen's edge (nexa-hive, phone.py's go_back), in
GTK 3 and GTK 4 apps, and the screenshot in the sheet. Run by
scripts/test-hive.sh; screenshots go to $OUT."""
from hivetest import *  # noqa: F401,F403
import hivetest

wait(lambda: len(st()["tiles"]) >= 10)
os.environ.update(PYTHONPATH="/src/common", NEXA_PHONE="1", GSK_RENDERER="cairo")


def app():
    try:
        return json.load(open("/tmp/backapp.json"))
    except (OSError, ValueError):
        return {}


def do(what):
    open("/tmp/backapp.do", "w").write(what)


for gtk in ("3", "4"):
    p = subprocess.Popen(["python3", f"{HERE}/backapp.py", f"nexa-pages{gtk}", gtk], stderr=open("/tmp/backapp.err", "a"))
    check(wait(lambda: st()["front"] == f"nexa-pages{gtk}" and "page" in app(), 15), f"GTK {gtk}: the app is there", str(st())[:200])
    time.sleep(1)
    do("page")
    check(wait(lambda: app()["page"]), "its second page")
    time.sleep(0.5)
    swipe(6, 700, 60, 700)
    time.sleep(0.6)
    check(app()["page"], "a short swipe from the edge does nothing")
    finger("move", 6, 700, "wait", 60, "press", "drag", 130, 720, "wait", 500, "release", "wait", 60)
    check(wait(lambda: not app()["page"]), "one from the left edge goes back a page")
    check(st()["front"] == f"nexa-pages{gtk}", "...and stays in the app", st().get("front"))
    do("page")
    wait(lambda: app()["page"])
    time.sleep(0.5)
    v = subprocess.Popen([VP, str(W), str(H), "move", str(W - 6), "900", "wait", "60", "press", "drag", str(W - 130), "900", "wait", "1500", "release"])
    time.sleep(1.2)
    shot(f"back-{gtk}.png")
    v.wait()
    check(wait(lambda: not app()["page"]), "one from the right edge too")
    do("dialog")
    wait(lambda: app()["dialog"])
    time.sleep(1)
    swipe(6, 700, 200, 700)
    check(wait(lambda: not app()["dialog"]) and st()["front"] == f"nexa-pages{gtk}", "a dialog is closed first", str(app()))
    time.sleep(0.8)
    was = app()["taps"]
    tap(60, 700)
    check(wait(lambda: app()["taps"] == was + 1), "a tap beside the edge is the app's", str(app()))
    swipe(6, 700, 200, 700)
    check(wait(lambda: st()["home"] == 1), "on the first page it goes home")
    check(st()["windows"] == 1, "...and the app stays open", str(st().get("windows")))
    p.kill()
    p.wait()
    os.remove("/tmp/backapp.json")
    wait(lambda: st()["windows"] == 0)

subprocess.Popen(["python3", f"{HERE}/fakeapp.py", "org.other.App"])
check(wait(lambda: st()["front"] == "org.other.app", 12), "an app that isn't NexaOS's")
time.sleep(0.5)
swipe(6, 700, 200, 700)
check(wait(lambda: st()["home"] == 1), "...goes home: it has no page of ours to go back to")
time.sleep(0.4)
swipe(6, 700, 600, 700)
check(wait(lambda: st()["home"] == 1 and st()["scroll"] == 0), "at home the edges are the pages'", str(st()["scroll"]))

# The screenshot
swipe(300, 700, 300, 1300)
wait(lambda: st()["sheet"] == "quick" and st()["pull"] > 0.98)
time.sleep(0.5)
shot("back-sheet.png")
_, x, y, _ = toggle("Screenshot")
tap(x, y)
shots = os.path.expanduser("~/Pictures/Screenshots/*.png")
check(wait(lambda: glob.glob(shots), 8), "the sheet's button takes a picture of the screen", open("/tmp/hive.err").read()[-300:] + subprocess.run("nexa-screenshot", shell=True, capture_output=True, text=True).stderr)
check(wait(lambda: st()["banner"] == "shown", 5), "...and says where it is")
time.sleep(0.8)
shot("back-saved.png")
for f in glob.glob(shots):
    subprocess.run(["cp", f, os.path.join(OUT, "back-taken.png")], check=False)
check(st()["sheet"] == "", "...of what was under the sheet")

err = open("/tmp/hive.err").read() + open("/tmp/backapp.err").read()
check("CRITICAL" not in err and "Traceback" not in err, "nothing went wrong on the way", err[-500:])
print(f"{hivetest.fails} failed" if hivetest.fails else "all passed")
sys.exit(bool(hivetest.fails))
