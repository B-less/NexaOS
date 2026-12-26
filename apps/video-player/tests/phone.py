"""Video Player on a phone: the list, a video, its buttons and the swipe back,
moved with a finger, with nexa-hive around it. (scripts/test-video-app.sh)"""
import json
import subprocess
import sys

sys.path[:0] = ["/src/tools-c/nexa-hive/tests"]
from hivetest import *  # noqa: F401,F403,E402


def title():
    """The window's title: the list is Video Player, a video its name."""
    todo = [json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True).stdout)]
    while todo:
        n = todo.pop()
        if n.get("app_id") == "video-player":
            return n["name"]
        todo += n.get("nodes", []) + n.get("floating_nodes", [])
    return None


def back():
    swipe(6, 900, 220, 900)
    time.sleep(0.6)


wait(lambda: "tiles" in st(), 10)
app = subprocess.Popen(["/tmp/bin/video-player"], stderr=open("/tmp/vp.log", "w"))
check(wait(lambda: title() == "Video Player", 10), "it starts with the list", str(title()))
check(wait(lambda: st()["front"] == "video-player"), "it is the app in front", str(st().get("front")))
time.sleep(1.5)
shot("video-phone.png")
tap(360, 330)
check(wait(lambda: title() not in (None, "Video Player"), 8), "a tap on a video plays it", str(title()))
time.sleep(1.5)
shot("video-phone-playing.png")
time.sleep(4)
shot("video-phone-alone.png")
tap(360, 600)
time.sleep(0.8)
shot("video-phone-buttons.png")
back()
check(wait(lambda: title() == "Video Player") and st()["front"] == "video-player", "a swipe from the edge goes back to the list", str(title()))
back()
check(wait(lambda: st()["home"] == 1), "...and then home")
check(app.poll() is None, "it is still running")
app.terminate()
print(open("/tmp/vp.log").read()[-1500:])
sys.exit(end())
