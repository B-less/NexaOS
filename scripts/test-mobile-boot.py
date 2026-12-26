#!/usr/bin/env python3
"""Start the phone image (scripts/build-mobile.sh) in QEMU as an ARM machine
and check that NexaOS's desktop comes up; saves screenshots of the screen.

Usage: python3 scripts/test-mobile-boot.py [IMAGE.qcow2] [--shots DIR] [--run 'shell command'] [--keep SECONDS]
--run also runs that command as root and prints its output; --keep leaves the
machine running (monitor and serial sockets are printed). Changes made by the
run are thrown away. Emulated on a PC it takes about ten minutes.
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from importlib import import_module  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
live = import_module("test-live-boot")
LIMIT = int(os.environ.get("NEXA_TEST_LIMIT", "1500"))
DARK = 8  # pictures (0.5 s each): Sway taking the screen, on an imitated processor

# name, command, what its output has to match
CHECKS = [
    ("processor", "uname -m", r"^aarch64$"),
    ("desktop", "pgrep -u user -x sway | wc -l", r"^1$"),
    ("phone interface", "pgrep -u user -x nexa-hive | wc -l", r"^1$"),
    ("on-screen keyboard", "pgrep -u user -x wvkbd-mobintl | wc -l", r"^1$"),
    ("none of the PC's desktop", "pgrep -u user 'waybar|nexa-orbit|nexa-signals|nexa-living' | wc -l", r"^0$"),
    ("notifications", "pgrep -u user -x nexa-signald | wc -l", r"^[1-9]"),
    ("lock screen", "pgrep -u user -x nexa-locker | wc -l", r"^2$"),  # it, and its watcher
    ("system broker", "su user -c 'nexa-brokerd call set_timezone \"{\\\"zone\\\":\\\"Africa/Accra\\\"}\"'", r'"ok":\s*true'),
    ("broker says no to others", "su nexa-mind -s /bin/sh -c 'nexa-brokerd call set_brightness {}'", r"only administrators"),
    ("app sandbox", "dmesg | grep -ci 'landlock: Up and running'", r"^1$"),
    ("firewall", "nft list ruleset | grep -c 'policy drop'", r"^[1-9]"),
    ("network", "ip -4 addr show | grep -c 'inet 10.0.2'", r"^1$"),
    ("programs reach each other", "ping -c1 -W5 127.0.0.1", r" 0% packet loss"),
    ("program groups", "grep -c '^cgroup2 /sys/fs/cgroup ' /proc/mounts; ls /sys/fs/cgroup | grep -c '^cgroup.controllers$'", r"^1\n1$"),
    ("Android would get the internet", "w=/usr/lib/waydroid/data/scripts/waydroid-net.sh; $w start >/dev/null 2>&1; echo started $?; ip -4 -br a show waydroid0; $w stop >/dev/null 2>&1",
     r"started 0[\s\S]*192\.168\.240\.1"),
    ("files are saved", "grep -c ' /mnt/nexa-persist ext4 rw' /proc/mounts", r"^1$"),
    ("your files are encrypted", "grep -c '^/dev/mapper/nexa-private /mnt/nexa-private ext4 rw' /proc/mounts; blkid -t TYPE=crypto_LUKS | wc -l", r"^1\n1$"),
    ("apps that come with it", "ls /var/lib/nexa-packages | tr '\\n' ' '", r"^backup.json mail.json"),
    ("the Store has apps", "su user -c 'nexa-store refresh >/dev/null; nexa-store list' | grep -c video-player", r"^[1-9]"),
    ("...and one of them installs", """printf '{"action":"install_app","args":{"path":"%s","allow_unverified":false},"caller":{"uid":0,"user":"root"}}' """
     "$(ls /usr/share/nexa-store/repo/packages/focus-timer-*.nexa) | nexa-brokerd exec; ls /usr/local/libexec/nexa-apps/focus-timer", r'"ok":\s*true[\s\S]*libexec/nexa-apps/focus-timer'),
    ("updates can be installed", "nexa-update check", r'"blocked":\s*null'),
    ("memory swap", "grep -c zram /proc/swaps", r"^1$"),
    # Bluetooth can't run here: Alpine's kernel for virtual machines has none.
    ("failed services", "rc-status --crashed 2>/dev/null | grep -vc bluetooth", r"^0$"),
]


class Machine:
    def __init__(self, image):
        self.work = tempfile.mkdtemp(prefix="nexa-mobile-")
        self.mon_path, self.ser_path = (os.path.join(self.work, n) for n in ("mon.sock", "ser.sock"))
        qmp_path = os.path.join(self.work, "qmp.sock")
        self.err = os.path.join(self.work, "qemu.err")
        # A window on a PC gives the phone a wide screen (seen with QEMU's GTK
        # window on Windows): it has to become a phone all the same.
        wide = dict(os.environ, NEXA_SCREEN_W="1280", NEXA_SCREEN_H="800")
        self.proc = subprocess.Popen(
            ["sh", os.path.join(REPO, "scripts", "run-mobile.sh"), image, "-snapshot", "-display", "none",
             "-serial", f"unix:{self.ser_path},server,nowait", "-monitor", f"unix:{self.mon_path},server,nowait",
             "-qmp", f"unix:{qmp_path},server,nowait"],
            env=wide, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(self.err, "w"))
        self.mon, self.ser = self.connect(self.mon_path), self.connect(self.ser_path)
        self.ser.settimeout(0.5)
        self.qmp, self.pressed = self.connect(qmp_path), False
        self.qmp.recv(65536)
        self.qmp.sendall(b'{"execute": "qmp_capabilities"}')
        self.qmp.recv(65536)
        self.buf = b""
        self.started = time.time()
        self.n = 0

    def connect(self, path):
        for _ in range(100):
            sock = socket.socket(socket.AF_UNIX)
            try:
                sock.connect(path)
                return sock
            except OSError:
                sock.close()
                if self.proc.poll() is not None:
                    raise SystemExit("QEMU ended: " + open(self.err).read().strip())
                time.sleep(0.1)
        raise SystemExit(f"QEMU never opened {path}")

    def wait(self, pattern, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if re.search(pattern, self.buf):
                return True
            try:
                self.buf += self.ser.recv(65536)
            except socket.timeout:
                if self.proc.poll() is not None:
                    raise SystemExit("QEMU ended: " + open(self.err).read().strip())
        return False

    def run(self, command, seconds=120):
        """A root shell command's output (None: it never finished)."""
        self.n += 1
        a, b = f"<<{self.n}", f"{self.n}>>"
        self.buf = b""
        # The markers are split in what is typed, so the echo can't match.
        self.ser.sendall(f"echo '<''<{self.n}'; {command}; echo '{self.n}>''>'\n".encode())
        if not self.wait(re.escape(b).encode() + rb"\r?\n", seconds):
            return None
        text = self.buf.decode(errors="replace").replace("\r", "")
        return text.split(a + "\n", 1)[-1].rsplit(b, 1)[0].strip()

    def shot(self, path):
        ppm = os.path.join(self.work, "screen.ppm")
        self.mon.sendall(f"screendump {ppm}\n".encode())
        time.sleep(2)
        live.ppm_to_png(ppm, path, half=False)

    def light(self, path):
        """How bright the middle of the screen is, 0 to 255; its picture is kept."""
        ppm = os.path.join(self.work, "light.ppm")
        self.mon.sendall(f"screendump {ppm}\n".encode())
        time.sleep(0.5)
        try:
            with open(ppm, "rb") as f:
                w, h = map(int, re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", f.read(32)).groups())
                f.seek(-w * h * 3, 2)
                px = f.read()
        except (OSError, AttributeError, ValueError):
            return 0
        live.ppm_to_png(ppm, path)
        some = [px[(y * w + x) * 3 + c] for y in range(h * 3 // 5, h, 16) for x in range(w // 3, w * 2 // 3, 8) for c in range(3)]
        return sum(some) // max(len(some), 1)

    def finger(self, x, y, down):
        """The QEMU tablet's pointer, over QMP (positions are 0-32767)."""
        ev = [{"type": "abs", "data": {"axis": a, "value": int(v * 32767 / n)}} for a, v, n in (("x", x, 720), ("y", y, 1440))]
        if down != self.pressed:
            ev.append({"type": "btn", "data": {"button": "left", "down": down}})
            self.pressed = down
        self.qmp.sendall(json.dumps({"execute": "input-send-event", "arguments": {"events": ev}}).encode())
        self.qmp.recv(65536)

    def slide(self, a, b, steps=20, seconds=1.0):
        self.finger(*a, False)
        time.sleep(1)
        for i in range(steps + 1):
            self.finger(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps, True)
            time.sleep(seconds / steps)
        self.finger(*b, False)

    def tap(self, x, y):
        self.finger(x, y, False)
        time.sleep(0.5)
        self.finger(x, y, True)
        time.sleep(0.4)
        self.finger(x, y, False)
        time.sleep(0.6)

    def key(self, name):
        self.mon.sendall(f"sendkey {name}\n".encode())


def option(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


# Settings' "Search settings", on the screen of 720x1440.
SEARCH = (360, 225)

# Prints the left and right edge of the window of the app named; 1 without one.
# A second word: "high" for its height, else the title it must have (the id
# comes from what was started, the title from the app that is really there).
WINDOW = """
import json, sys
def look(n):
    if n.get("app_id") == sys.argv[1] and (len(sys.argv) < 3 or sys.argv[2] == n.get("name")):
        r = n["rect"]; print(r["height"] if sys.argv[3:] == ["high"] else str(r["x"]) + " " + str(r["x"] + r["width"])); sys.exit(0)
    for k in n.get("nodes", []) + n.get("floating_nodes", []): look(k)
look(json.load(sys.stdin)); sys.exit(1)
""".strip()

# Whether any window of the app named is on the screen.
SEEN = """
import json, sys
def look(n):
    return n.get("app_id") == sys.argv[1] and bool(n.get("visible")) or any(look(k) for k in n.get("nodes", []) + n.get("floating_nodes", []))
print(look(json.load(sys.stdin)))
""".strip()


def as_user(command):
    return f'su user -c "XDG_RUNTIME_DIR=/run/user/1000 SWAYSOCK=$(ls /run/user/1000/sway-ipc.*) {command}"'


def main(argv):
    images = [a for a in argv if a.endswith(".qcow2")]
    image = images[0] if images else os.path.join(REPO, "dist", "mobile", f"NexaOS-Mobile-{live.project_version()}.qcow2")
    shots = option(argv, "--shots", os.path.join(REPO, "dist", "mobile"))
    os.makedirs(shots, exist_ok=True)
    vm = Machine(image)
    failed = 0
    try:
        print(f"monitor {vm.mon_path}\nserial  {vm.ser_path}", flush=True)
        # The boot animation: its sky comes up, and nothing dark after it.
        seen, ready = [], False
        while not ready and time.time() - vm.started < LIMIT:
            ready = vm.wait(rb"login:", 1.5)
            seen.append(vm.light(os.path.join(shots, f"boot-{len(seen):03d}.png")))
        if not ready:
            vm.shot(os.path.join(shots, "failed.png"))
            print(f"FAIL: no login prompt after {LIMIT} s; the end of the serial port:\n" + vm.buf[-2500:].decode(errors="replace"))
            return 1
        print(f"login prompt after {time.time() - vm.started:.0f} s", flush=True)
        vm.ser.sendall(b"root\n")
        vm.wait(rb"# $", 60)
        # The desktop, then its lock screen
        # On through Sway taking the screen, to the lock screen and a bit more.
        end = time.time() + LIMIT
        while time.time() < end:
            for _ in range(4):
                seen.append(vm.light(os.path.join(shots, f"boot-{len(seen):03d}.png")))
            if end - time.time() > 12 and vm.run("pgrep -x nexa-locker | wc -l") not in (None, "", "0"):
                end = time.time() + 12
        up = vm.run(f"for i in $(seq {LIMIT // 2}); do pgrep -u user -x nexa-hive >/dev/null && break; sleep 2; done; "
                    "sleep 10; cut -d. -f1 /proc/uptime", LIMIT)
        print(f"desktop after {up} s" if up else "FAIL: no desktop", flush=True)
        up = next((i for i, v in enumerate(seen) if v > 40), None)
        dark = [i for i, v in enumerate(seen) if up is not None and i > up and v < 15]
        ok = up is not None and len(dark) <= DARK
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} the boot animation leads to the lock screen; {len(dark)} of "
              f"{len(seen) - (up or 0)} pictures on the way were dark {dark}", flush=True)
        vm.shot(os.path.join(shots, "lock.png"))
        for name, command, want in CHECKS:
            got = vm.run(command)
            ok = got is not None and re.search(want, got, re.M)
            failed += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": {got!r}, wanted {want}"), flush=True)
        # The demo account has no password: a slide up opens the phone. (The
        # tablet's pointer is the finger, as with a mouse on the QEMU window.)
        vm.slide((360, 1300), (360, 600))
        left = vm.run("for i in $(seq 60); do pgrep -x nexa-locker >/dev/null || break; sleep 1; done; pgrep -x nexa-locker | wc -l", 200)
        ok = left == "0"
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} a slide up opens the phone", flush=True)
        time.sleep(15)
        vm.shot(os.path.join(shots, "home.png"))
        # Nobody touches this phone: without this it locks after 5 minutes and
        # the pictures show the lock screen.
        vm.run("pkill -u user -x swayidle")
        # An app fills the screen between the status line and the Cell.
        # (The first setup, "Welcome", is a window of Settings' program too.)
        for app, title in (("nexa-files", "Files"), ("nexa-settings", "Settings")):
            vm.run(as_user(f"swaymsg exec {app}"))
            where = vm.run(f"for i in $(seq 60); do {as_user('swaymsg -t get_tree')} | python3 -c '{WINDOW}' {app} {title} && break; sleep 2; done", 300)
            ok = where == "0 360"
            failed += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {app} fills the screen" + ("" if ok else f": {where!r}"), flush=True)
            time.sleep(10)
            vm.shot(os.path.join(shots, f"{app}.png"))
            if app == "nexa-files":
                # Its previews are made once, not again and again.
                calm = vm.run("n=0; for i in $(seq 60); do if pgrep -x nexa-thumb > /dev/null; then n=0; else n=$((n+1)); fi; [ $n = 6 ] && break; sleep 1; done; echo $n", 200)
                ok = calm == "6"
                failed += not ok
                print(f"{'ok  ' if ok else 'FAIL'} Files comes to rest" + ("" if ok else f": {calm!r}"), flush=True)
        # A tap in Settings' search opens the keyboard, and the app makes room.
        def height():
            return int(vm.run(f"{as_user('swaymsg -t get_tree')} | python3 -c '{WINDOW}' nexa-settings Settings high") or 0)
        before = height()
        vm.tap(*SEARCH)
        for _ in range(20):
            after = height()
            if after < before - 100:
                break
            time.sleep(1)
        ok = 0 < after < before - 100
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} the keyboard opens for a text field" + ("" if ok else f": {before} units high, then {after}"), flush=True)
        time.sleep(3)
        vm.shot(os.path.join(shots, "keyboard.png"))
        # The phone's own apps, one at a time; alarms and calls have their listener.
        got = vm.run("for i in $(seq 60); do pgrep -u user -f '[n]exa_pocket.remind' | wc -l | grep -v '^0' && break; sleep 1; done", 100)
        ok = bool(got and got.strip().isdigit())
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} nexa-remind runs" + ("" if ok else f": {got!r}"), flush=True)
        for app in ("phone", "messages", "contacts", "clock", "calendar", "camera", "recorder", "weather", "maps", "androidapps"):
            vm.run(as_user(f"swaymsg exec nexa-{app}"))
            where = vm.run(f"for i in $(seq 60); do {as_user('swaymsg -t get_tree')} | python3 -c '{WINDOW}' nexa-{app} {app.capitalize() if app != 'androidapps' else "'Android Apps'"} && break; sleep 1; done", 200)
            ok = where == "0 360"
            failed += not ok
            print(f"{'ok  ' if ok else 'FAIL'} nexa-{app} fills the screen" + ("" if ok else f": {where!r}"), flush=True)
            time.sleep(4)
            vm.shot(os.path.join(shots, f"nexa-{app}.png"))
            vm.run(f"pkill -u user -f '[n]exa_{app}'")
        for page in ("wi-fi", "battery", "display"):
            vm.run("pkill -u user -f '[n]exa.settings'; sleep 3")
            vm.run(as_user(f"swaymsg exec 'nexa-settings {page}'"))
            vm.run("sleep 45", 200)
            vm.shot(os.path.join(shots, f"settings-{page}.png"))
        # A swipe from the edge: from a Settings page to the list of pages, and
        # from there home. (One that did nothing would leave Settings open.)
        got = []
        for _ in range(2):
            vm.slide((4, 700), (320, 700), seconds=0.5)
            got.append(vm.run(f"sleep 8; {as_user('swaymsg -t get_tree')} | python3 -c '{SEEN}' nexa-settings"))
        ok = got == ["True", "False"]
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} a swipe from the edge goes back a page, the next one home" + ("" if ok else f": {got!r}"), flush=True)
        # The app that came from the Store's catalogue, started confined.
        vm.run(as_user("swaymsg exec mail"))
        where = vm.run(f"for i in $(seq 60); do {as_user('swaymsg -t get_tree')} | python3 -c '{WINDOW}' mail && break; sleep 1; done", 200)
        ok = where == "0 360"
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} mail fills the screen" + ("" if ok else f": {where!r}"), flush=True)
        time.sleep(6)
        vm.shot(os.path.join(shots, "mail.png"))
        # A choice from Settings > Keyboard reaches the running keyboard.
        conf = "/home/user/.config/nexa/phone-keyboard"
        vm.run(as_user(f"echo size=l > {conf}"))
        got = vm.run("for i in $(seq 30); do tr '\\0' ' ' < /proc/$(pgrep -x wvkbd-mobintl)/cmdline | grep -c -- '-H 250 ' && break; sleep 1; done", 100)
        ok = got is not None and got.strip().endswith("1")
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} the keyboard follows Settings" + ("" if ok else f": {got!r}"), flush=True)
        vm.run(f"rm -f {conf}")
        # A PIN set in Settings (this is what it asks nexa-brokerd): the phone
        # locks, a slide brings the keys, and only the PIN opens it.
        got = vm.run("su user -c 'nexa-brokerd call change_password \"{\\\"new_password\\\":\\\"2580\\\"}\"'")
        vm.run(as_user("swaymsg exec nexa-lock"))
        time.sleep(20)
        vm.slide((360, 1300), (360, 600))
        time.sleep(10)
        vm.shot(os.path.join(shots, "pin.png"))
        there = vm.run("pgrep -x nexa-locker | wc -l")
        ok = there not in (None, "0") and "changed" in (got or "")
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} with a new PIN the phone stays locked after a slide" + ("" if ok else f": {got!r}, {there!r}"), flush=True)
        for key in ((360, 728), (360, 888), (360, 1048), (360, 1208), (360, 1360)):
            vm.tap(*key)
        left = vm.run("for i in $(seq 40); do pgrep -x nexa-locker >/dev/null || break; sleep 1; done; pgrep -x nexa-locker | wc -l", 200)
        ok = left == "0"
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} the PIN opens it", flush=True)
        time.sleep(5)
        # The Cell: a slide up shows the open apps, a tap goes home.
        vm.slide((360, 1425), (360, 900))
        time.sleep(6)
        vm.shot(os.path.join(shots, "open-apps.png"))
        vm.slide((360, 6), (360, 800))
        time.sleep(6)
        vm.shot(os.path.join(shots, "sheet.png"))
        print(f"screenshots: {shots}/lock.png, home.png, open-apps.png, sheet.png")
        extra = option(argv, "--run")
        if extra:
            print("--- --run output\n" + str(vm.run(extra, 600)), flush=True)
        if "--keep" in argv:
            time.sleep(int(option(argv, "--keep")))
        print("all checks passed" if not failed else f"{failed} failed")
        return 1 if failed else 0
    finally:
        vm.proc.terminate()
        vm.proc.wait()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
