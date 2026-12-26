"""Backup on a phone: its three pages and what is in a backup, moved with a
finger, with nexa-hive around it, through nexa-run. (scripts/test-backup-app.sh)"""
import os
import sys

sys.path[:0] = ["/src/tools-c/nexa-hive/tests", "/src/apps/backup/tests"]
from hivetest import *  # noqa: F401,F403,E402
import backuptest as bk  # noqa: E402

state, send = bk.state, bk.send


def back():
    swipe(6, 900, 220, 900)
    time.sleep(0.5)


wait(lambda: "tiles" in st(), 10)
check(bk.start(), "it starts, confined, and finds the drives")
check(wait(lambda: st()["front"] == "backup"), "it is the app in front", str(st().get("front")))
time.sleep(1)
send(f"drive {bk.drive_index('BACKUPS')}")
check(bk.backup(40) and state()["snaps"] == 1, "it backs up", str(state().get("result")))
shot("backup-phone.png")
tap(360, 180)
time.sleep(0.8)
shot("backup-phone-choice.png")
check(state()["page"] == "choice", "a tap on Folders: what to back up", state()["page"])
tap(590, 180)
time.sleep(0.8)
check(state()["page"] == "put", "a tap on Put Back: the backups", state()["page"])
shot("backup-phone-backups.png")
tap(360, 360)
check(wait(lambda: state()["snap"]), "a tap on one shows what is in it", str(state())[:300])
time.sleep(0.5)
shot("backup-phone-inside.png")
send("folder Documents/School")
time.sleep(0.3)
back()
check(wait(lambda: state()["folder"] == "Documents"), "a swipe from the edge goes to the folder above", state().get("folder"))
back()
back()
check(wait(lambda: not state()["snap"]) and st()["front"] == "backup", "...and then to the backups")
back()
check(wait(lambda: st()["home"] == 1), "...and then home")
bk.stop()
sys.exit(end())
