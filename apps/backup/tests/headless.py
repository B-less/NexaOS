"""Backup in a headless Sway (scripts/test-backup-app.sh), started the way an
installed app is: through nexa-run, confined to files.home and files.drives.
Real drives: tmpfs filesystems mounted under /media (one big, one too
small, one read-only), and a stand-in broker that opens a drive that isn't
open yet. Driven through BACKUP_TEST; screenshots go to $OUT."""
from backuptest import *  # noqa: F401,F403
import backuptest

if SMOKE:
    check(start(), "from the package: it starts and finds the drives")
    send(f"drive {drive_index('BACKUPS')}")
    check(backup(30) and state()["snaps"] == 1, "and backs up", state().get("result"))
    subprocess.run(["grim", os.path.join(OUT, "backup-from-package.png")])
    stop()
    print(f"{backuptest.fails} failed")
    sys.exit(1 if backuptest.fails else 0)

explain = subprocess.run(["nexa-run", "--explain", "backup"], capture_output=True, text=True).stdout
check("files.home" in explain and "files.drives" in explain and "no internet" in explain,
      "nexa-run: Backup may use the home folder and USB drives, no internet", explain)
check(start(), "starts, confined")
s = state()
labels = [d["label"] for d in s["drives"]]
check({"BACKUPS", "TINY", "LOCKED", "NEW STICK"} <= set(labels), "every drive under /media, and one not open yet", labels)
check(next(d for d in s["drives"] if d["label"] == "LOCKED")["ro"] and not next(d for d in s["drives"] if d["label"] == "NEW STICK")["mounted"],
      "the read-only one and the closed one are told apart")
send(f"drive {drive_index('BACKUPS')}")
check(wait(lambda s: s["head"] == "No backup on BACKUPS yet" and s["can_back_up"]), "BACKUPS chosen: no backup yet", state().get("head"))
shot("backup-start.png")

# ---- what to back up
send("page 1")
time.sleep(1.5)  # the sizes are measured meanwhile
send("off Downloads")
check(wait(lambda s: s["off"] == ["Downloads"]), "What to Back Up: Downloads switched off")
shot("backup-choice.png")
send("page 0")

# ---- the first backup
check(backup(60), "Back Up Now: it runs and finishes", state().get("result"))
s = state()
check(s["result"].startswith("Backed up.") and s["snaps"] == 1 and s["status"] == 1 and s["head"].startswith("Last backup: today"),
      "backed up: today, with the hexagon's tick", f"{s['result']} / {s['head']}")
root = "/media/BACKUPS/NexaOS Backup/root"
snaps = os.listdir(os.path.join(root, "snapshots"))
listing = open(os.path.join(root, "snapshots", snaps[0])).read()
check("Documents/cv.txt" in listing and ".config/someapp/settings.conf" in listing and "Desktop/it" in listing,
      "files, settings and odd names in the backup")
check(".ssh" not in listing and ".cache" not in listing and "Downloads" not in listing,
      "no secret key, no cache, not the switched-off Downloads")
secret_copied = subprocess.run(["grep", "-rl", "SECRET KEY DO NOT COPY", "/media/BACKUPS"], capture_output=True).stdout
check(not secret_copied, "the secret key's contents are nowhere on the drive")
shot("backup-done.png")

# ---- the next one copies only what changed
time.sleep(1.1)
put("Documents/cv.txt", "my cv, version 2!")
put("Documents/new.txt", "new")
check(backup(30) and state()["snaps"] == 2, "a second backup")
check("Copied 2 new or changed files" in state()["result"], "copies only the 2 changed files", state()["result"])

# ---- stopping halfway
put("Videos/long.bin", os.urandom(1_000_000) * 130)
n = state()["runs"]
send("backup")
wait(lambda s: s["busy"], 3)
send("stop")  # at once: a fast disk is soon done
check(wait(lambda s: s["runs"] == n + 1, 30) and state()["result"].startswith("Stopped") and state()["snaps"] == 2,
      "Stop: no half backup, the others stay", state().get("result"))
os.remove(os.path.join(HOME, "Videos/long.bin"))

# ---- a drive too small, a read-only one, one not open yet
send(f"drive {drive_index('TINY')}")
check(backup(30) and "There isn't room on the drive" in state()["result"], "a drive too small: said so before starting",
      state().get("result"))
shot("backup-full.png")
send(f"drive {drive_index('LOCKED')}")
time.sleep(0.5)
check(not state()["can_back_up"], "a read-only drive can't be backed up to")
send(f"drive {drive_index('NEW STICK')}")
check(wait(lambda s: any(d["label"] == "NEW_STICK" and d["mounted"] for d in s["drives"]), 8),
      "a drive not open yet: opened through the broker", [d["label"] for d in state()["drives"]])

# ---- putting back
send(f"drive {drive_index('BACKUPS')}", "page 2")
check(wait(lambda s: s["page"] == "put" and s["snaps"] == 2), "Put Back: the two backups")
send("snap 1")  # the older one
check(wait(lambda s: s["snap"] and "Documents" in s["entries"]), "its folders", state().get("entries"))
send("folder Documents")
check(wait(lambda s: "Documents/cv.txt" in s["entries"] and "Documents/School" in s["entries"]), "inside a folder", str(state()))
send("tick Documents/cv.txt")
check(wait(lambda s: s["put_btn"] == "Put Back Ticked"), "ticking a file: Put Back Ticked")
check(put_and_wait("where 0", "put") and state()["put_msg"].startswith("Put back 1 item where"), "put back where it was", str(state()))
check(open(os.path.join(HOME, "Documents/cv.txt")).read() == "my cv, version 2!" and
      open(os.path.join(HOME, "Documents/cv (restored).txt")).read() == "my cv, version 1",
      "the changed one kept, the old one beside it")
shot("backup-putback.png")
os.remove(os.path.join(HOME, "Documents/School/essay.txt"))
check(put_and_wait("snap 0", "where 1", "put") and state()["put_msg"].startswith("Put back") and "into" in state()["put_msg"], "everything into a new folder", state().get("put_msg"))
restored = [d for d in os.listdir(HOME) if d.startswith("Restored ")]
check(restored and open(os.path.join(HOME, restored[0], "Documents/School/essay.txt")).read() == "an essay"
      and open(os.path.join(HOME, restored[0], "Music/song.flac"), "rb").read() == open(os.path.join(HOME, "Music/song.flac"), "rb").read(),
      "it's all there, byte for byte", restored)
send("search essay")
check(wait(lambda s: s["entries"] == ["Documents/School/essay.txt"]), "find a file in a backup", state().get("entries"))
send("search ")

# ---- checking, and damage
check(put_and_wait("check") and "every file in this backup reads back exactly" in state()["put_msg"], "Check: all fine", state().get("put_msg"))
objs = os.path.join(root, "objects")
newest = max(os.listdir(os.path.join(root, "snapshots")))
h = next(l.split("\t")[4] for l in open(os.path.join(root, "snapshots", newest)) if l.startswith("F\t") and "Documents/notes.md" in l)
victim = os.path.join(objs, h[:2], h)
with open(victim, "r+b") as f:
    f.write(b"XX")
check(put_and_wait("check") and "damaged or missing" in state()["put_msg"], "Check finds a damaged copy", state().get("put_msg"))

# ---- deleting a backup
send("snap 1", "delete")
check(wait(lambda s: s["snaps"] == 1 and "deleted" in s["put_msg"]), "Delete This Backup", state().get("put_msg"))
check(backuptest.proc.poll() is None, "still running after all of it")
stop()

err = open("/tmp/backup.err").read()
bad = [l for l in err.splitlines() if ("CRITICAL" in l or "WARNING" in l) and "Glycin" not in l]
check(not bad, "no GTK warnings or criticals", "\n".join(bad[:5]))
print(f"{backuptest.fails} failed")
sys.exit(1 if backuptest.fails else 0)
