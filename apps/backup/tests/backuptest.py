"""What Backup's window tests share (headless.py on a PC, phone.py on a phone)."""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

OUT = os.environ.get("OUT", "/tmp")
SMOKE = bool(os.environ.get("SMOKE"))
HOME = os.environ["HOME"]
T = "/tmp/bt"
STATE, CMD = os.path.join(T, "state.json"), os.path.join(T, "cmd")
DRIVES_JSON, BROKER = "/tmp/drives.json", "/tmp/broker.sock"
fails = 0
proc = None


def check(ok, what, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + what + ("" if ok or not detail else f"  ({detail})"), flush=True)
    fails += not ok


def state():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def wait(cond, secs=10.0):
    end = time.time() + secs
    while time.time() < end:
        try:
            if cond(state()):
                return True
        except (KeyError, TypeError, IndexError):
            pass
        time.sleep(0.05)
    return False


def send(*lines):
    with open(CMD, "w") as f:
        for line in lines:
            f.write(line + "\n")
    time.sleep(0.2)


def shot(name):
    time.sleep(0.5)
    subprocess.run(["grim", os.path.join(OUT, name)], check=False)


def put(rel, data):
    p = os.path.join(HOME, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def mount(name, size, ro=False):
    d = f"/media/{name}"
    os.makedirs(d, exist_ok=True)
    subprocess.run(["mount", "-t", "tmpfs", "-o", f"size={size}" + (",ro" if ro else ""), "tmpfs", d], check=True)


def drive_index(label):
    return next(i for i, d in enumerate(state()["drives"]) if d["label"] == label)


def done(s):
    return not s.get("busy") and s.get("result")


def backup(secs=60):
    """Back up and wait for that run to finish."""
    n = state().get("runs", 0)
    send("backup")
    return wait(lambda s: s["runs"] == n + 1 and not s["busy"], secs)


def put_and_wait(*cmds, secs=30):
    n = state().get("puts", 0)
    send(*cmds)
    return wait(lambda s: s["puts"] == n + 1 and not s["busy"], secs)


# ---- a stand-in broker: mount_drive opens the stick
def broker():
    srv = socket.socket(socket.AF_UNIX)
    if os.path.exists(BROKER):
        os.remove(BROKER)
    srv.bind(BROKER)
    os.chmod(BROKER, 0o666)
    srv.listen(4)
    while True:
        c, _ = srv.accept()
        req = json.loads(c.makefile().readline())
        if req.get("action") == "mount_drive" and req["args"]["name"] == "sdc1":
            mount("NEW_STICK", "64m")
            json.dump({"drives": [{"name": "sdc1", "label": "NEW STICK", "size_bytes": 1, "mountpoint": "/media/NEW_STICK", "fstype": "vfat"}]},
                      open(DRIVES_JSON, "w"))
            c.sendall(b'{"ok": true, "result": {"mountpoint": "/media/NEW_STICK"}}\n')
        else:
            c.sendall(b'{"ok": false, "error": "no"}\n')
        c.close()


threading.Thread(target=broker, daemon=True).start()
os.makedirs(T, exist_ok=True)
if not os.path.exists(CMD):
    os.mkfifo(CMD)

# ---- the drives and the home
mount("BACKUPS", "200m")
mount("TINY", "1m")
mount("LOCKED", "16m", ro=True)
json.dump({"drives": [{"name": "sdc1", "label": "NEW STICK", "size_bytes": 1, "mountpoint": None, "fstype": "vfat"}]}, open(DRIVES_JSON, "w"))
put("Documents/cv.txt", "my cv, version 1")
put("Documents/notes.md", "# notes\n")
put("Documents/School/essay.txt", "an essay")
put("Pictures/beach.jpg", os.urandom(300_000))
put("Music/song.flac", os.urandom(4_000_000))
put("Downloads/big.iso", os.urandom(3_000_000))
put(".config/someapp/settings.conf", "dark=yes")
put(".ssh/id_ed25519", "SECRET KEY DO NOT COPY")
put(".cache/junk.bin", os.urandom(100_000))
put("Desktop/it's \"odd\" & spaced.txt", "odd")


def start():
    global proc
    if os.path.exists(STATE):
        os.remove(STATE)
    proc = subprocess.Popen(["nexa-run", "backup"], env=dict(os.environ, BACKUP_TEST=T, BACKUP_DRIVES_JSON=DRIVES_JSON,
                                                             NEXA_BROKER_SOCKET=BROKER), stderr=open("/tmp/backup.err", "a"))
    return wait(lambda s: s.get("drives"), 15)


def stop():
    proc.terminate()
    proc.wait(5)
