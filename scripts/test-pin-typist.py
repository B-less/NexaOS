#!/usr/bin/env python3
"""Works the screen that asks an encrypted phone's PIN before it starts
(nexa-locker --disk), in QEMU: for scripts/test-update-boot.sh.
Usage: test-pin-typist.py WORKDIR WRONG RIGHT   (WORKDIR/mon and WORKDIR/qmp)
Types WRONG on the keyboard, then RIGHT with a finger. Pictures: pin-*.ppm.
"""
import json
import os
import re
import socket
import sys
import time

work, wrong, right = sys.argv[1:4]
PAD = {str(n + 1): (82 + 98 * (n % 3), 360 + 82 * (n // 3)) for n in range(9)}
PAD.update({"0": (180, 606), "open": (180, 680)})  # on a screen of 360 x 720


def connect(name, seconds=60):
    for _ in range(seconds * 5):
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(os.path.join(work, name))
            return s
        except OSError:
            s.close()
            time.sleep(0.2)
    sys.exit(f"no {name}")


mon, qmp = connect("mon"), connect("qmp")
qmp.recv(65536)
qmp.sendall(b'{"execute": "qmp_capabilities"}')
qmp.recv(65536)


def picture(name):
    path = os.path.join(work, name + ".ppm")
    mon.sendall(f"screendump {path}\n".encode())
    time.sleep(1.5)
    try:
        with open(path, "rb") as f:
            data = f.read()
        m = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", data)
        return int(m[1]), int(m[2]), data[m.end():]
    except (OSError, TypeError):
        return 0, 0, b""


def asking(name="pin-now"):
    """The time stands at the top of the PIN screen; the boot animation has nothing there."""
    w, h, px = picture(name)
    if not w:
        return False
    rows = (px[(y * w + x) * 3:(y * w + x) * 3 + 3] for y in range(h * 4 // 100, h * 7 // 100) for x in range(w * 4 // 10, w * 6 // 10))
    return sum(len(p) == 3 and min(p) > 235 for p in rows) > 20


def finger(x, y, w, h):
    phone = h // 2 if h * 10 < w * 17 else w
    px, py = (w - phone) / 2 + x * phone / 360, y * h / 720
    at = [{"type": "abs", "data": {"axis": a, "value": int(v * 32767 / n)}} for a, v, n in (("x", px, w), ("y", py, h))]
    for down in (None, True, False):
        ev = at + ([] if down is None else [{"type": "btn", "data": {"button": "left", "down": down}}])
        qmp.sendall(json.dumps({"execute": "input-send-event", "arguments": {"events": ev}}).encode())
        qmp.recv(65536)
        time.sleep(0.4)


end = time.time() + 400
while not asking():
    if time.time() > end:
        sys.exit("the phone never asked for the PIN")
    time.sleep(1)
print("it asks for the PIN", flush=True)
time.sleep(2)
picture("pin-asks")
for k in [*wrong, "ret"]:
    mon.sendall(f"sendkey {k}\n".encode())
    time.sleep(0.4)
time.sleep(25)
if not asking("pin-wrong"):
    sys.exit("a wrong PIN: the screen is gone")
print("wrong PIN: still asking", flush=True)
w, h, _ = picture("pin-now")
for k in right:
    finger(*PAD[k], w, h)
picture("pin-typed")
finger(*PAD["open"], w, h)
end = time.time() + 90
while asking():
    if time.time() > end:
        sys.exit("the right PIN didn't open it")
print("the right PIN: it goes on", flush=True)
for i in range(6):
    picture(f"pin-after-{i}")
