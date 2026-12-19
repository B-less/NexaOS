#!/usr/bin/env python3
"""Boot the live ISO in QEMU (UEFI, as a USB stick), wait for the desktop,
save a screenshot, log in on the serial console and print a health report.

Usage: python3 scripts/test-live-boot.py [ISO] [--shot desktop.png] [--run 'shell command']
--run also runs that command as root on the booted system and prints its output.
--no-checks skips the health report (only --run / --fetch / the screenshot).
--fetch REMOTE LOCAL copies a file off the booted system after 85 s of uptime
(used by `make preload-map` for the boot readahead map).
NEXA_TEST_NVME / NEXA_TEST_USB2 attach extra disk images (see extra_drives).
--disk FILE boots a writable USB-stick image (e.g. the ISO written into a bigger
file) instead of the read-only ISO; used by scripts/test-persistence.py.
NEXA_TEST_DISK_BUS=nvme|sata attaches that disk as an internal NVMe/SATA disk
instead of USB (the NexaOS Windows installer writes the ISO to a spare internal
disk). Without /dev/kvm QEMU emulates the CPU in software and every wait is
NEXA_TEST_SLOW times longer (default 4).
Defaults: dist/NexaOS-<PROJECT_VERSION>.iso, screenshot to dist/live-desktop.png.
Needs qemu-system-x86_64 and OVMF (/usr/share/qemu/OVMF.fd); KVM if available.
A VM has no real GPU, so this exercises the Sway session.
"""
import base64
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVMF = "/usr/share/qemu/OVMF.fd"
KVM = os.path.exists("/dev/kvm")
SLOW = 1 if KVM else int(os.environ.get("NEXA_TEST_SLOW", "4"))
ACCEL = ["-enable-kvm", "-cpu", "host"] if KVM else ["-accel", "tcg,thread=multi", "-cpu", "max"]


def boot_drive(disk, iso):
    """The boot medium: the ISO (read-only USB stick), or a writable disk
    image on the bus NEXA_TEST_DISK_BUS names (usb, nvme or sata)."""
    if not disk:
        return ["-drive", f"file={iso},format=raw,if=none,id=u,readonly=on", "-device", "qemu-xhci",
                "-device", "usb-storage,drive=u"]
    bus = os.environ.get("NEXA_TEST_DISK_BUS", "usb")
    drive = ["-drive", f"file={disk},format=raw,if=none,id=u"]
    if bus == "nvme":
        return drive + ["-device", "nvme,drive=u,serial=NEXABOOT", "-device", "qemu-xhci"]
    if bus == "sata":
        return drive + ["-device", "ahci,id=ahci", "-device", "ide-hd,drive=u,bus=ahci.0", "-device", "qemu-xhci"]
    return drive + ["-device", "qemu-xhci", "-device", "usb-storage,drive=u"]
CHECKS = (
    'echo ALPINE=$(cat /etc/alpine-release)',
    'echo FIREWALL=$(nft list ruleset 2>/dev/null | grep -c "policy drop")',
    'echo KPTR=$(sysctl -n kernel.kptr_restrict)',
    'echo PTRACE_SCOPE=$(sysctl -n kernel.yama.ptrace_scope 2>&1)',
    'echo SSHD=$(rc-service sshd status 2>&1 | grep -o "started\\|stopped")',
    'echo FW_ERRORS=$(dmesg | grep -ciE "firmware.*(fail|error)")',
    # [x]-bracketed patterns can't match this command line itself.
    'for p in "[s]way -c" "[H]yprland" "[w]aybar" "[n]exa-signald" "[n]exa-signals" "[n]exa-orbit" "[s]waybg" "[n]exa_shell parts"; do '
    'pgrep -f "$p" >/dev/null && echo "RUN:$p" || echo "NOT:$p"; done',
    'echo ICON_THEME=$(test -f /usr/share/icons/hicolor/index.theme && echo ok || echo missing)',
    # The live account has no password: Enter (empty) must unlock the lock screen.
    ': > /tmp/empty; chmod 644 /tmp/empty; echo UNLOCK_EMPTY=$(su user -s /bin/sh -c "/usr/sbin/unix_chkpwd user nullok < /tmp/empty"; echo $?)',
    'echo BROWSER_SANDBOX=$(grep -c "NEXA_BROWSER_SANDBOX:-1" /usr/local/bin/nexa-browser)',
    'echo BLUETOOTHD=$(rc-service bluetooth status 2>&1 | grep -o "started\\|stopped\\|crashed")',
    # Wi-Fi's daemon must be up and answer the desktop user (it once quit at
    # every boot, racing D-Bus: "Permission denied" for the user).
    # One seatd and one system bus, from OpenRC (the session once started
    # its own copies when it came up before them).
    'echo SEATD=$(rc-service seatd status 2>&1 | grep -o "started\\|stopped\\|crashed"),$(pidof seatd | wc -w),dbus:$(pgrep -x dbus-daemon | wc -l)',
    'echo IWD=$(rc-service iwd status 2>&1 | grep -o "started\\|stopped\\|crashed"),$(su user -c "iwctl device list" >/dev/null 2>&1 && echo user-ok || echo user-refused)',
    'echo WIREGUARD=$(ip link add nexatest type wireguard 2>&1 && ip link del nexatest && echo ok)',
    'echo POLICY_ROUTING=$(ip rule show | grep -c .)',
    # The assistant's hands: a sandboxed (Landlock) write as the desktop user.
    """printf '%s' '{"tool":"write_text","args":{"path":"~/.cache/nexa-tools-check","content":"hi","mode":"overwrite"}}' > /tmp/hreq; """
    'chmod 644 /tmp/hreq; echo HANDS=$(su user -s /bin/sh -c "nexa-tools < /tmp/hreq" 2>&1 | grep -o "\\"ok\\":[a-z]*")',
    # A signed .nexa from ~/Downloads installs through the system broker.
    """P=$(ls /home/user/Downloads/*.nexa 2>/dev/null | head -1); [ -n "$P" ] && printf '{"path":"%s"}' "$P" > /tmp/ireq && """
    """echo NEXA_INSTALL=$(nexa-brokerd call install_app "$(cat /tmp/ireq)" | grep -o '"ok":[a-z]*' | tr -d '"')$(command -v $(basename ${P%%-[0-9]*}) >/dev/null && echo ',command')$(test -f /usr/share/applications/nexa-$(basename ${P%%-[0-9]*}).desktop && echo ',menu')$(test "$(readlink /usr/local/bin/$(basename ${P%%-[0-9]*}))" = nexa-run && echo ',confined')""",
    # The system broker: the desktop user changes a setting through it; a
    # non-administrator account is refused.
    """printf '%s' '{"zone":"Africa/Accra"}' > /tmp/breq; chmod 644 /tmp/breq; """
    r'echo BROKER=$(su user -s /bin/sh -c "nexa-brokerd call set_timezone \"\$(cat /tmp/breq)\"" | grep -o "\"ok\":[a-z]*")$(grep -q Africa/Accra /etc/timezone && echo ,applied)',
    'echo BROKER_DENY=$(su nexa-mind -s /bin/sh -c "nexa-brokerd call set_brightness {}" | grep -o "only administrators")',
    # The Files app's engine (Rust, Landlock) as the desktop user: Delete = Trash.
    r"""su user -s /bin/sh -c 'echo hi > $HOME/fo-check; printf "{\"op\":\"trash\",\"paths\":[\"%s/fo-check\"]}" $HOME | nexa-fileops' > /tmp/fo; """
    r"""echo FILEOPS=$(grep -o '"ok":[a-z]*' /tmp/fo | tr -d '"')$(test -f /home/user/.local/share/Trash/info/fo-check.trashinfo && echo ,trashed)""",
    # Nexa Mind's kernel link: which kernel interfaces it got (PSI triggers,
    # process connector, OOM log, RAPL, uclamp, the AI's cgroup).
    r"""echo KERNELD=$(nexa-kerneld status 2>&1 | tr -d ' \n' | grep -o '"can":{[^}]*}')""",
    # The stick NexaOS runs from is never auto-mounted, offered or ejected
    # (ejecting it pulled the system out from under itself).
    r'L=$(basename $(cat /sys/block/loop1/loop/backing_file)); echo LIVE_STICK=listed:$(nexa-brokerd call list_drives {} | grep -c "\"name\":\"$L"),'
    r'mounted:$(grep -c "^/dev/$L.* /media/" /proc/mounts)$(nexa-brokerd call eject_drive "{\"name\":\"${L}1\"}" | grep -q "using this drive itself" && echo ,eject_refused)',
    # No root shell on the screen: tty1 belongs to the desktop, tty2 asks for a login.
    # Exactly one desktop session (a launcher name clash once started a second
    # whole session nested in a window).
    'echo SESSIONS=$(( $(pgrep -x sway | wc -l) + $(pgrep -x Hyprland | wc -l) ))',
    'echo CONSOLE=tty1_root:$(ps -o tty,user,comm | grep -c "^tty1 *root")$(pgrep -f "getty 38400 tty2" >/dev/null && echo ,tty2_login)',
    'echo APPS=$(for c in nexa-pulse nexadark tor wg-quick nexa-pack nexa-mindd nexa-tools nexa-brokerd llama-server; do command -v $c >/dev/null && printf "%s," $c; done)',
    # Nexa Mind runs at boot and the desktop user can reach it (group nexa-mind).
    'echo MIND=$(su user -s /bin/sh -c "nexa-mindd status" 2>&1 | grep -o "\\"state\\": *\\"[a-z]*\\"" | tr -d " \\"")',
    # Switch person on real VTs (nexa-sessiond + seatd): a second person's
    # desktop starts on VT 7, the first one is locked and paused, and coming
    # back resumes the same desktop (same sway process). Last: it waits for
    # the desktop. Expect USERSWITCH=ok started 7|7|ama2_sway:1|user_locked:1|ok switched 1|1|same:yes
    'adduser -D -g "Second Person" ama2 >/dev/null 2>&1; addgroup ama2 seat >/dev/null 2>&1; echo ama2:Nexa-2 | chpasswd >/dev/null 2>&1; '
    'for i in $(seq 90); do pgrep -u user -x sway >/dev/null && break; sleep 1; done; sleep 8; P1=$(pgrep -u user -x sway | head -1); '
    'R1=$(nexa-sessiond switch ama2 | head -1); for i in $(seq 40); do pgrep -u ama2 -x sway >/dev/null && break; sleep 1; done; sleep 4; '
    'V1=$(cut -c4- /sys/class/tty/tty0/active); S2=$(pgrep -u ama2 -x sway | wc -l); L1=$(pgrep -u user -x nexa-locker | wc -l); '
    'R2=$(nexa-sessiond switch user | head -1); sleep 3; V2=$(cut -c4- /sys/class/tty/tty0/active); P2=$(pgrep -u user -x sway | head -1); '
    'echo "USERSWITCH=$R1|$V1|ama2_sway:$S2|user_locked:$L1|$R2|$V2|same:$([ -n "$P1" ] && [ "$P1" = "$P2" ] && echo yes || echo no)"',
    # Boot timing as the desktop user sees it (Pulse > Startup): the steps
    # measured this boot and the total. Expect kernel,find,services,desktop,lock
    # (QEMU's OVMF has no ACPI FPDT, so no firmware,loader steps here).
    r"""echo BOOTTIME=$(su user -s /bin/sh -c 'XDG_RUNTIME_DIR=/run/user/1000 nexa-boottime report --json' | python3 -c 'import json,sys; b=json.load(sys.stdin)["boot"]; print(",".join(s["step"] for s in b["steps"]), b["total_seconds"])')""",
)


def project_version():
    with open(os.path.join(REPO, "build.conf")) as f:
        for line in f:
            if line.startswith("PROJECT_VERSION="):
                return line.split("=", 1)[1].strip()
    return "unknown"


def ppm_to_png(ppm_path, png_path, half=True):
    data = open(ppm_path, "rb").read()
    header = data.split(b"\n", 3)
    w, h = map(int, header[1].split())
    px = header[3]
    step = 2 if half else 1
    W, H = w // step, h // step
    rows = []
    for y in range(H):
        row = px[(y * step) * w * 3:(y * step + 1) * w * 3]
        rows.append(b"\x00" + b"".join(row[x * step * 3:x * step * 3 + 3] for x in range(W)))

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xffffffff)

    open(png_path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
                               + chunk(b"IDAT", zlib.compress(b"".join(rows), 6)) + chunk(b"IEND", b""))


def extra_drives():
    """NEXA_TEST_NVME=FILE (and NEXA_TEST_NVME2) add internal NVMe disks, NEXA_TEST_USB2=FILE a
    second USB stick (raw images, writable)."""
    out = []
    if os.environ.get("NEXA_TEST_NVME"):
        out += ["-drive", f"file={os.environ['NEXA_TEST_NVME']},format=raw,if=none,id=nv", "-device", "nvme,drive=nv,serial=NEXATEST"]
    if os.environ.get("NEXA_TEST_NVME2"):
        out += ["-drive", f"file={os.environ['NEXA_TEST_NVME2']},format=raw,if=none,id=nv2", "-device", "nvme,drive=nv2,serial=NEXALOST"]
    if os.environ.get("NEXA_TEST_USB2"):
        out += ["-drive", f"file={os.environ['NEXA_TEST_USB2']},format=raw,if=none,id=u2", "-device", "usb-storage,drive=u2"]
    return out


def main(argv):
    extra = argv[argv.index("--run") + 1] if "--run" in argv else None
    disk = argv[argv.index("--disk") + 1] if "--disk" in argv else None
    shot = argv[argv.index("--shot") + 1] if "--shot" in argv else os.path.join(REPO, "dist", "live-desktop.png")
    fetch = argv[argv.index("--fetch") + 1:argv.index("--fetch") + 3] if "--fetch" in argv else None
    no_checks = "--no-checks" in argv
    argv = [a for i, a in enumerate(argv)
            if not (a in ("--run", "--disk", "--shot", "--fetch") or (i and argv[i - 1] in ("--run", "--disk", "--shot", "--fetch"))
                    or (i > 1 and argv[i - 2] == "--fetch"))]
    args = [a for a in argv if not a.startswith("--")]
    iso = args[0] if args else os.path.join(REPO, "dist", f"NexaOS-{project_version()}.iso")
    work = tempfile.mkdtemp(prefix="nexa-live-")
    mon, ser = os.path.join(work, "mon.sock"), os.path.join(work, "ser.sock")
    qemu = subprocess.Popen(
        ["qemu-system-x86_64"] + ACCEL + ["-m", "4G", "-smp", "2" if KVM else str(min(os.cpu_count() or 2, 4)),
         "-bios", OVMF] + boot_drive(disk, iso) + extra_drives() + ["-nic", "user,model=virtio", "-display", "none",
         "-serial", f"unix:{ser},server,nowait", "-monitor", f"unix:{mon},server,nowait"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(os.path.join(work, "qemu.err"), "w"))
    try:
        for _ in range(100):
            if os.path.exists(mon) and os.path.exists(ser):
                break
            time.sleep(0.1)
        def connect(path):
            # The socket file appears a moment before QEMU listens on it.
            for _ in range(50):
                sock = socket.socket(socket.AF_UNIX)
                try:
                    sock.connect(path)
                    return sock
                except (ConnectionRefusedError, FileNotFoundError):
                    sock.close()
                    if qemu.poll() is not None:
                        raise SystemExit(f"QEMU exited with code {qemu.returncode}: "
                                         + open(os.path.join(work, "qemu.err")).read().strip())
                    time.sleep(0.1)
            raise SystemExit(f"QEMU never accepted connections on {path}")

        m = connect(mon)
        s = connect(ser)
        s.settimeout(0.5)
        buf = b""

        def pump(seconds):
            nonlocal buf
            end = time.time() + seconds
            while time.time() < end:
                try:
                    buf += s.recv(65536)
                except socket.timeout:
                    pass

        started = time.time()
        while b"login:" not in buf and time.time() - started < 180 * SLOW:
            pump(1)
        if b"login:" not in buf:
            print(f"FAIL: no login prompt within {3 * SLOW} minutes")
            return 1
        print(f"login prompt after {time.time() - started:.0f}s")
        s.sendall(b"root\n")
        pump(3)
        marker = "NEXA_CHECKS_DONE"
        checks = ([] if no_checks else list(CHECKS)) + ([f"echo EXTRA_BEGIN; {extra}; echo EXTRA_END"] if extra else [])
        # One command per line: BusyBox's line editor stops at ~2 KB.
        s.sendall(("\n".join(checks) + f"\necho {marker}\n").encode())
        # --run may wait for the desktop; so does the last check (USERSWITCH).
        end = time.time() + (int(os.environ.get("NEXA_RUN_WAIT", "300")) if extra else 180) * SLOW
        while time.time() < end and buf.count(marker.encode()) < 2 and b"\n" + marker.encode() + b"\r" not in buf:
            pump(1)
        text = buf.decode(errors="replace").replace("\r", "")
        report = [l for l in text.rsplit(marker, 1)[0].splitlines()
                  if l.startswith(("ALPINE=", "FIREWALL=", "KPTR=", "PTRACE_SCOPE=", "SSHD=", "FW_ERRORS=", "RUN:", "NOT:",
                                   "ICON_THEME=", "UNLOCK_EMPTY=", "BROWSER_SANDBOX=", "BLUETOOTHD=", "IWD=", "SEATD=",
                                   "WIREGUARD=", "POLICY_ROUTING=", "APPS=", "MIND=", "HANDS=", "NEXA_INSTALL=", "BROKER=", "BROKER_DENY=", "LIVE_STICK=", "FILEOPS=", "KERNELD=", "SESSIONS=", "CONSOLE=", "USERSWITCH=", "BOOTTIME="))] if (text.count(marker) >= 2 or "\n" + marker + "\n" in text) else []
        if not no_checks:
            print("\n".join(report) if report else "no report (serial login failed?)\n--- serial tail\n" + text[-1500:])
        # Match the markers as whole output lines: the console wraps the
        # echoed command at 80 columns, which can split a marker in two.
        lines = text.splitlines()
        ends = [i for i, l in enumerate(lines) if l.strip() == "EXTRA_END"]
        begins = [i for i, l in enumerate(lines) if l.strip() == "EXTRA_BEGIN"]
        if extra and ends and any(b < ends[-1] for b in begins):
            b = max(i for i in begins if i < ends[-1])
            print("--- --run output\n" + "\n".join(lines[b + 1:ends[-1]]).strip())
        elif extra:
            print("--run did not finish; serial tail:\n" + text[-2500:])

        if fetch:
            remote, local = fetch
            buf = b""
            # From 85 s of uptime, and until the file is there (a recording
            # finishes 75 s after its service starts), at most until 200 s.
            # A file that never appears is a failure, not data: once the
            # error message "base64: ... No such file" was saved as the map.
            s.sendall(f'while [ $(cut -d. -f1 /proc/uptime) -lt 85 ] || {{ [ ! -f {remote} ] && [ $(cut -d. -f1 /proc/uptime) -lt 200 ]; }}; do sleep 1; done; '
                      f'echo FETCH_BEGIN; if [ -f {remote} ]; then base64 {remote} | tr -d "\\n"; else echo FETCH_MISSING; fi; echo; echo FETCH_END\n'.encode())
            end = time.time() + 260 * SLOW
            while time.time() < end and buf.count(b"FETCH_END") < 2:
                pump(1)
            text = buf.decode(errors="replace").replace("\r", "")
            data = "".join(text.split("FETCH_BEGIN")[-1].split("FETCH_END")[0].split()) if text.count("FETCH_END") >= 2 else ""
            if not data or data == "FETCH_MISSING":
                print(f"FAIL: couldn't fetch {remote}")
                return 1
            with open(local, "wb") as f:
                f.write(base64.b64decode(data + "=" * (-len(data) % 4)))
            print(f"fetched {remote} -> {local} ({os.path.getsize(local)} bytes)")

        # Screenshot from inside the session with grim: QEMU's own screendump
        # comes out black under Sway here. Without a GPU the bar and Dock
        # appear ~45 s after the login prompt, so wait for 80 s of uptime.
        buf = b""
        s.sendall(b'while [ $(cut -d. -f1 /proc/uptime) -lt 80 ]; do sleep 1; done; R=/run/user/1000; '
                  b'W=$(basename $(ls $R/wayland-? | head -1)); su user -s /bin/sh -c '
                  b'"XDG_RUNTIME_DIR=$R WAYLAND_DISPLAY=$W grim -t png /tmp/shot.png"; '
                  b'echo SHOT_BEGIN; base64 /tmp/shot.png | tr -d "\\n"; echo; echo SHOT_END\n')
        end = time.time() + 120 * SLOW
        while time.time() < end and buf.count(b"SHOT_END") < 2:
            pump(1)
        text = buf.decode(errors="replace").replace("\r", "")
        if text.count("SHOT_END") >= 2:
            data = "".join(text.split("SHOT_BEGIN")[-1].split("SHOT_END")[0].split())
            with open(shot, "wb") as f:
                f.write(base64.b64decode(data + "=" * (-len(data) % 4)))
            print(f"screenshot: {shot}")
        else:
            ppm = os.path.join(work, "desktop.ppm")
            m.sendall(f"screendump {ppm}\n".encode())
            time.sleep(1)
            ppm_to_png(ppm, shot)
            print(f"screenshot (QEMU screendump; grim failed): {shot}")
        return 0
    finally:
        qemu.terminate()
        qemu.wait()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
