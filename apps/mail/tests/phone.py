"""Mail on a phone: its panes as pages, moved with a finger, with nexa-hive
around it (the way back from the edge, the keyboard), through nexa-run and
against the same servers as headless.py. (scripts/test-mail-app.sh)"""
import os
import sys

sys.path[:0] = ["/src/tools-c/nexa-hive/tests", "/src/apps/mail/tests"]
from hivetest import *  # noqa: F401,F403,E402
import mailtest as mail  # noqa: E402

state, send = mail.state, mail.send


def says(cond, secs=15):
    return wait(lambda: cond(state()), secs)


def back():
    swipe(6, 700, 220, 700)
    time.sleep(0.5)


wait(lambda: "tiles" in st(), 10)
with open(os.path.expanduser("~/Pictures/Beach.jpg"), "wb") as f:
    f.write(b"\xff\xd8\xff\xe0" + b"0" * 4000)
mail.seed_all()
check(mail.start(), "it starts, confined")
check(wait(lambda: st()["front"] == "mail"), "it is the app in front", str(st().get("front")))
time.sleep(1)
check(state()["page"] == "setup" and st()["keyboard"] == 0, "it asks for the account, without the keyboard at once", str(st().get("keyboard")))
shot("mail-phone-setup.png")
send("setup Ama|ama@test.local|hunter2", "server localhost|993|0|localhost|587|1", "signin")
check(says(lambda s: s["page"] == "mail" and len(s["list"]) == 5, 25), "signing in shows the messages", str(state())[:300])
time.sleep(0.6)
shot("mail-phone-list.png")
tap(360, 420)
check(says(lambda s: s["reading"] and s["reading"]["text"] not in ("", "Fetching…")), "a tap opens a message", str(state())[:300])
time.sleep(0.5)
shot("mail-phone-read.png")
back()
check(state()["reading"] is None, "a swipe from the edge goes back to the messages", str(state()["reading"]))
check(st()["front"] == "mail", "...in Mail")
tap(600, 110)
time.sleep(0.6)
shot("mail-phone-folders.png")
back()
back()
check(wait(lambda: st()["home"] == 1), "from the messages it goes home")
check(st()["windows"] == 1, "...and Mail stays open")
swipe(CELL[0], CELL[1], CELL[0], 700)
time.sleep(1)
tap(360, 700)
check(wait(lambda: st()["front"] == "mail"), "and back into it", str(st())[:200])
time.sleep(0.6)
tap(300, H - 28 * U - 60)
check(says(lambda s: s["composes"] == 1), "Write opens a new message", str(state())[:200])
check(wait(lambda: st()["keyboard"] == 1), "...with the keyboard, for To")
time.sleep(0.8)
tap(300, 640)
time.sleep(0.6)
check(st()["keyboard"] == 1, "it stays for the message itself")
send("to kofi@test.local", "subject Hello from the phone", "body It works.")
time.sleep(0.8)
shot("mail-phone-write.png")
tap(112, 896)  # Attach, over the keyboard
time.sleep(1.2)
shot("mail-phone-attach.png")
tap(360, 270)
check(says(lambda s: s["compose"]["attachments"] == 1), "a file is attached by tapping it", str(state().get("compose")))
time.sleep(0.6)
shot("mail-phone-attached.png")
mail.stop()
sys.exit(end())
