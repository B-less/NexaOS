"""Alarms and the timer: what the Clock sets and nexa-remind rings
(~/.config/nexa/alarms.json)."""
import datetime as dt
import json
import os
import time

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SNOOZE = 9  # minutes


def path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "nexa", "alarms.json")


def load():
    """{"alarms": [{id, time, days, label, on, snoozed}], "timer": seconds since 1970 or 0, "cities": [...]}"""
    try:
        with open(path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = {}
    if not isinstance(got, dict):
        got = {}
    out = {"alarms": [], "timer": 0, "timer_for": 0, "cities": ["Africa/Accra", "Europe/London", "America/New_York"]}
    for a in got.get("alarms") if isinstance(got.get("alarms"), list) else []:
        try:
            dt.time.fromisoformat(a["time"])
            out["alarms"].append({"id": int(a["id"]), "time": a["time"][:5], "days": sorted({int(d) for d in a.get("days", []) if 0 <= int(d) < 7}),
                                  "label": str(a.get("label", ""))[:100], "on": bool(a.get("on")), "snoozed": float(a.get("snoozed") or 0),
                                  "set": float(a.get("set") or 0)})
        except (KeyError, TypeError, ValueError):
            pass
    for k in ("timer", "timer_for"):
        if isinstance(got.get(k), (int, float)):
            out[k] = got[k]
    if isinstance(got.get("cities"), list):
        out["cities"] = [str(c) for c in got["cities"]][:20]
    return out


def save(state):
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    tmp = f"{path()}.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path())


def next_ring(alarm, now):
    """When it rings next after `now` (datetime), or None when it is off."""
    if not alarm["on"]:
        return None
    at = dt.time.fromisoformat(alarm["time"])
    ring = None
    for ahead in range(8):
        day = now.date() + dt.timedelta(days=ahead)
        when = dt.datetime.combine(day, at)
        if when > now and (not alarm["days"] or day.weekday() in alarm["days"]):
            ring = when
            break
    if alarm.get("snoozed"):
        again = dt.datetime.fromtimestamp(alarm["snoozed"])
        if again > now and (ring is None or again < ring):
            return again
    return ring


def due(state, since, now):
    """The alarms that ring in (since, now]."""
    out = []
    for a in state["alarms"]:
        # One set (or switched on) after `since` counts from then.
        t = next_ring(a, max(since, dt.datetime.fromtimestamp(a["set"])) if a["set"] else since)
        if t is not None and t <= now:
            out.append(a)
    return out


def rang(alarm_id, snooze=False):
    """Stopped, or once more in SNOOZE minutes. One without days is then off."""
    state = load()
    for a in state["alarms"]:
        if a["id"] == alarm_id:
            a["snoozed"] = time.time() + SNOOZE * 60 if snooze else 0
            if not snooze and not a["days"]:
                a["on"] = False
    save(state)


def when_text(alarm):
    """"Tomorrow", "Mon Wed Fri", "Every day"..."""
    d = alarm["days"]
    if len(d) == 7:
        return "Every day"
    if d == [0, 1, 2, 3, 4]:
        return "Weekdays"
    if d == [5, 6]:
        return "Weekends"
    if d:
        return " ".join(DAYS[i] for i in d)
    now = dt.datetime.now()
    t = next_ring({**alarm, "on": True, "snoozed": 0}, now)
    return "Today" if t.date() == now.date() else "Tomorrow"


def left_text(seconds):
    """"in 7 h 20 min" for the alarm just set."""
    m = max(1, round(seconds / 60))
    d, m = divmod(m, 1440)
    h, m = divmod(m, 60)
    parts = [f"{d} d" if d else "", f"{h} h" if h else "", f"{m} min" if m and not d else ""]
    return "in " + " ".join(p for p in parts if p)
