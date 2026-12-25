"""Choices that only a phone has, made in Settings and read by nexa-hive
(tools-c/nexa-hive), which notices changes at once. In ~/.config/nexa:

    phone-tiles     icons in a row on the home: 3, 4 or 5
    phone-sky       auto, dawn, day, dusk or night
    phone-home      the apps kept at the front of the home, one id a line
    phone-keyboard  size=s|m|l and layouts=greek,arabic,...
    clock           12h or 24h
"""
import os

SIZES = (("5", "Small"), ("4", "Medium"), ("3", "Large"))
SKIES = (("auto", "By the hour"), ("dawn", "Dawn"), ("day", "Day"), ("dusk", "Dusk"), ("night", "Night"))
KEYBOARD_SIZES = (("s", "Small"), ("m", "Medium"), ("l", "Large"))
# id, name, the language a font has to have for it (fontconfig's :lang=)
LAYOUTS = (("cyrillic", "Cyrillic", "ru"), ("greek", "Greek", "el"), ("arabic", "Arabic", "ar"),
           ("persian", "Persian", "fa"), ("hebrew", "Hebrew", "he"), ("georgian", "Georgian", "ka"))


def path(name):
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "nexa", name)


def _read(name):
    try:
        with open(path(name)) as f:
            return f.read()
    except OSError:
        return ""


def _write(name, text):
    os.makedirs(os.path.dirname(path(name)), exist_ok=True)
    tmp = path(name) + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path(name))


def _one_of(value, pairs, default):
    return value if value in dict(pairs) else default


def icon_size():
    return _one_of(_read("phone-tiles").strip(), SIZES, "4")


def set_icon_size(n):
    _write("phone-tiles", _one_of(n, SIZES, "4") + "\n")


def sky():
    return _one_of(_read("phone-sky").strip(), SKIES, "auto")


def set_sky(kind):
    _write("phone-sky", _one_of(kind, SKIES, "auto") + "\n")


def clock24():
    return _read("clock").strip() != "12h"


def set_clock24(on):
    _write("clock", "24h\n" if on else "12h\n")


def keyboard():
    """{"size": "m", "layouts": ["greek"]}"""
    out = {"size": "m", "layouts": []}
    for line in _read("phone-keyboard").splitlines():
        key, _, value = line.partition("=")
        if key == "size":
            out["size"] = _one_of(value.strip(), KEYBOARD_SIZES, "m")
        elif key == "layouts":
            chosen = value.strip().split(",")
            out["layouts"] = [i for i, _n, _l in LAYOUTS if i in chosen]
    return out


def set_keyboard(**changes):
    k = {**keyboard(), **changes}
    _write("phone-keyboard", f"size={k['size']}\nlayouts={','.join(k['layouts'])}\n")


def battery(base="/sys/class/power_supply"):
    """{percent, status, health, cycles} of the phone's battery, or None.
    health: percent of what it held when new; None where it doesn't say."""
    def read(folder, name):
        try:
            with open(os.path.join(base, folder, name)) as f:
                return f.read().strip()
        except OSError:
            return ""
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    for n in names:
        if read(n, "type") != "Battery" or read(n, "scope") == "Device" or not read(n, "capacity").isdigit():
            continue  # scope Device: a mouse's or a headset's own
        health = None
        for full, new in (("energy_full", "energy_full_design"), ("charge_full", "charge_full_design")):
            a, b = read(n, full), read(n, new)
            if a.isdigit() and b.isdigit() and int(b) > 0:
                health = min(100, round(int(a) * 100 / int(b)))
                break
        cycles = read(n, "cycle_count")
        return {"percent": min(100, int(read(n, "capacity"))), "status": read(n, "status") or "Unknown", "health": health,
                "cycles": int(cycles) if cycles.isdigit() and int(cycles) > 0 else None}
    return None


def backlight(base="/sys/class/backlight"):
    """The screen's brightness in percent; None when it can't be set."""
    try:
        for n in sorted(os.listdir(base)):
            with open(os.path.join(base, n, "brightness")) as f, open(os.path.join(base, n, "max_brightness")) as m:
                now, top = int(f.read()), int(m.read())
            if top > 0:
                return round(now * 100 / top)
    except (OSError, ValueError):
        pass
    return None


STORAGE = (("Pictures", "Pictures"), ("Videos", "Videos"), ("Music", "Music"), ("Documents", "Documents"),
           ("Downloads", "Downloads"), ("Trash", ".local/share/Trash"), ("Apps' own files", ".local/share"))


def folder_size(folder, skip=()):
    """Bytes the files in `folder` take up; links aren't followed."""
    total, todo = 0, [folder]
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for e in entries:
                    if e.path in skip:
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_blocks * 512
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def storage(home=None):
    """{total, free, parts: [(name, bytes)]}; the last part is NexaOS and
    everything else."""
    home = home or os.path.expanduser("~")
    st = os.statvfs(home)
    total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
    trash = os.path.join(home, ".local/share/Trash")
    parts = [(name, folder_size(os.path.join(home, sub), skip=(trash,) if sub == ".local/share" else ()))
             for name, sub in STORAGE]
    rest = total - free - sum(b for _n, b in parts)
    return {"total": total, "free": free, "parts": parts + [("NexaOS and the rest", max(0, rest))]}
