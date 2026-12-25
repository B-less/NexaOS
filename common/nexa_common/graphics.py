"""How much of the desktop's graphics NexaOS uses, and why (written by
nexa-session-guard at each start); a report of the last failure to send to
whoever can fix it."""
import glob
import os
import platform
import re
import subprocess
import time

FULL, SIMPLE, BASIC = 0, 1, 2
NAMES = {FULL: "Full effects", SIMPLE: "Simpler graphics", BASIC: "Basic desktop"}


def _dir():
    return os.path.expanduser("~/.cache/nexa")


def _read(name):
    try:
        with open(os.path.join(_dir(), name), errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def level():
    """0, 1 or 2; None where the full desktop isn't used at all (no graphics
    card it can use, a phone)."""
    first = _read("desktop-level").split("\n", 1)[0].strip()
    return int(first) if first in ("0", "1", "2") else None


def why():
    """What made NexaOS step down, or ""."""
    return _read("desktop-why").strip() if level() else ""


def crashes():
    """Folders with the logs of the last failures, the newest first."""
    return sorted(glob.glob(os.path.join(_dir(), "desktop-crashes", "*", "")), reverse=True)


def retry():
    """The next start uses the full effects again."""
    subprocess.run(["nexa-session-guard", "retry"], check=True, timeout=10)


def cards():
    out = []
    for drv in sorted(glob.glob("/sys/class/drm/card[0-9]*/device/driver")):
        dev = os.path.dirname(drv)
        ids = []
        for part in ("vendor", "device"):
            try:
                with open(os.path.join(dev, part)) as f:
                    ids.append(f.read().strip().removeprefix("0x"))
            except OSError:
                ids.append("?")
        text = f"{os.path.basename(os.path.realpath(drv))} {':'.join(ids)}"
        if text not in out:
            out.append(text)
    return out


def _private(text):
    """Without the account's name and the computer's."""
    home, host = os.path.expanduser("~"), platform.node()
    text = text.replace(home, "~")
    return re.sub(rf"\b{re.escape(host)}\b", "(computer)", text) if len(host) > 2 else text


def report():
    lines = ["NexaOS graphics report", time.strftime("%Y-%m-%d %H:%M"), ""]
    n = level()
    lines += [f"Now: {NAMES.get(n, 'no full desktop here')}", f"Why: {why() or 'nothing went wrong'}",
              f"Graphics card: {', '.join(cards()) or 'none found'}", f"Kernel: {platform.release()}"]
    lines += ["Started as: " + " ".join(_read("desktop-level").split("\n")[1:]).strip()]
    for folder in crashes()[:3]:
        for path in sorted(glob.glob(folder + "*")):
            try:
                with open(path, errors="replace") as f:
                    body = f.read()
            except OSError:
                continue
            # The start says what card and driver it found, the end why it stopped.
            if len(body) > 60000:
                body = body[:15000] + "\n\n[...]\n\n" + body[-45000:]
            lines += ["", f"==== {os.path.basename(folder.rstrip('/'))}  {os.path.basename(path)} ====", body.rstrip()]
    if not crashes():
        lines += ["", "No crash was recorded."]
    return _private("\n".join(lines) + "\n")


def save_report():
    """Write the report to Documents (or home); returns its path."""
    docs = os.path.expanduser("~/Documents")
    where = docs if os.path.isdir(docs) else os.path.expanduser("~")
    path = os.path.join(where, time.strftime("NexaOS graphics report %Y-%m-%d %H.%M.txt"))
    with open(path, "w") as f:
        f.write(report())
    return path
