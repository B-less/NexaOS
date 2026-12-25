"""Contacts, calls, messages and events: one SQLite file that only the
person can read (~/.local/share/nexa-pocket/pocket.db)."""
import calendar
import datetime as dt
import json
import os
import quopri
import re
import sqlite3
import time

PHONES = (("mobile", "Mobile"), ("home", "Home"), ("work", "Work"))
FIELDS = ("name", "mobile", "home", "work", "email", "birthday", "address", "note")
MAX_FIELD = 2000
# Country codes of two digits; +1 and +7 have one, all others three.
TWO_DIGITS = set("20 27 30 31 32 33 34 36 39 40 41 43 44 45 46 47 48 49 51 52 53 54 55 56 57 58 60 61 62 63 64 65 66 81 82 84 86 90 91 92 93 94 95 98".split())

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (id INTEGER PRIMARY KEY, name TEXT NOT NULL, star INTEGER NOT NULL DEFAULT 0, fields TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, number TEXT NOT NULL, kind TEXT NOT NULL, at REAL NOT NULL, seconds INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, number TEXT NOT NULL, key TEXT NOT NULL, mine INTEGER NOT NULL,
    text TEXT NOT NULL, at REAL NOT NULL, state TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS messages_key ON messages (key, at);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, title TEXT NOT NULL, day TEXT NOT NULL, start TEXT NOT NULL DEFAULT '',
    minutes INTEGER NOT NULL DEFAULT 60, place TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    repeat TEXT NOT NULL DEFAULT '', alert INTEGER);
"""


def folder():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "nexa-pocket")


_db = None


def db():
    global _db
    if _db is None:
        os.makedirs(folder(), mode=0o700, exist_ok=True)
        path = os.path.join(folder(), "pocket.db")
        if not os.path.exists(path):
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        _db = sqlite3.connect(path, timeout=5, isolation_level=None)
        _db.row_factory = sqlite3.Row
        _db.executescript(SCHEMA)
    return _db


def version():
    """Changes when another program (nexa-remind, another app) wrote something."""
    return db().execute("PRAGMA data_version").fetchone()[0]


# ---- numbers -----------------------------------------------------------------

def dial(number):
    """What to send to the modem: digits, a leading +, * and #."""
    number = str(number or "").strip()
    plus = "+" if number.startswith("+") else ""
    return plus + re.sub(r"[^0-9*#]", "", number)


def key(number):
    """The same for 024 123 4567 and +233 24 123 4567: the last nine digits.
    A sender that is a name (a bank) is its own key."""
    digits = re.sub(r"\D", "", str(number or ""))
    if len(digits) < 3 and re.search(r"[^\W\d]", str(number or "")):
        return str(number).strip().lower()
    return digits[-9:]


def pretty(number):
    """0241234567 -> 024 123 4567 (as typed when it has another shape)."""
    n = dial(number)
    if not n:
        return str(number or "")
    if re.fullmatch(r"\+\d{8,14}", n):
        cc = 2 if n[1] in "17" else 3 if n[1:3] in TWO_DIGITS else 4
        rest = n[cc:]
        parts = [rest[-4:], rest[-7:-4], rest[:-7]]
        return " ".join([n[:cc]] + [p for p in reversed(parts) if p])
    if re.fullmatch(r"\d{10}", n):
        return f"{n[:3]} {n[3:6]} {n[6:]}"
    return n


# ---- contacts ----------------------------------------------------------------

def _contact(row):
    return {**{f: "" for f in FIELDS}, **json.loads(row["fields"]), "id": row["id"], "name": row["name"], "star": bool(row["star"])}


def contacts(find=""):
    """All, by name; or those whose name, number or email has `find`."""
    out = [_contact(r) for r in db().execute("SELECT * FROM contacts ORDER BY name COLLATE NOCASE, id")]
    find = find.strip().lower()
    if not find:
        return out
    digits = re.sub(r"\D", "", find)
    return [c for c in out if find in c["name"].lower() or find in c["email"].lower()
            or (digits and any(digits in re.sub(r"\D", "", c[k]) for k, _l in PHONES))]


def contact(cid):
    row = db().execute("SELECT * FROM contacts WHERE id = ?", (cid,)).fetchone()
    return _contact(row) if row else None


def save_contact(c):
    """Add (no id) or change one; returns its id. Raises ValueError."""
    fields = {f: str(c.get(f) or "").strip()[:MAX_FIELD] for f in FIELDS}
    fields["name"] = " ".join(fields["name"].split())
    name = fields["name"] or next((pretty(fields[k]) for k, _l in PHONES if fields[k]), "") or fields["email"]
    if not name:
        raise ValueError("Write a name or a number first.")
    for k, label in PHONES:
        if fields[k] and not re.search(r"\d", fields[k]):
            raise ValueError(f"The {label.lower()} number has no digits.")
    if fields["birthday"]:
        fields["birthday"] = parse_day(fields["birthday"]).isoformat()
    del fields["name"]
    if c.get("id"):
        db().execute("UPDATE contacts SET name = ?, star = ?, fields = ? WHERE id = ?", (name, int(bool(c.get("star"))), json.dumps(fields), c["id"]))
        return c["id"]
    return db().execute("INSERT INTO contacts (name, star, fields) VALUES (?, ?, ?)", (name, int(bool(c.get("star"))), json.dumps(fields))).lastrowid


def delete_contact(cid):
    db().execute("DELETE FROM contacts WHERE id = ?", (cid,))


def who(number):
    """The contact with this number, or None."""
    k = key(number)
    if not k:
        return None
    return next((c for c in contacts() if any(c[p] and key(c[p]) == k for p, _l in PHONES)), None)


def name_of(number):
    c = who(number)
    return c["name"] if c else pretty(number) or "Unknown"


def parse_day(text):
    text = str(text).strip()
    for form in ("%Y-%m-%d", "%Y%m%d", "%d/%m/%Y", "%d.%m.%Y", "%d %B %Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(text, form).date()
        except ValueError:
            pass
    raise ValueError(f"“{text[:30]}” isn't a date. Write it like 24/05/1998.")


# vCard: the file every other phone can read and write

def _esc(s):
    return s.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def _unesc(s):
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), s)


def to_vcf(people):
    out = []
    for c in people:
        out += ["BEGIN:VCARD", "VERSION:3.0", f"FN:{_esc(c['name'])}", f"N:{';'.join(reversed([_esc(p) for p in _split_name(c['name'])]))};;;"]
        out += [f"TEL;TYPE={t}:{dial(c[k])}" for k, t in (("mobile", "CELL"), ("home", "HOME"), ("work", "WORK")) if c.get(k)]
        if c.get("email"):
            out.append(f"EMAIL:{_esc(c['email'])}")
        if c.get("birthday"):
            out.append(f"BDAY:{c['birthday']}")
        if c.get("address"):
            out.append(f"ADR:;;{_esc(c['address'])};;;;")
        if c.get("note"):
            out.append(f"NOTE:{_esc(c['note'])}")
        out.append("END:VCARD")
    return "\r\n".join(out) + "\r\n" if out else ""


def _split_name(name):
    first, _sp, last = name.rpartition(" ")
    return (first, last) if first else (last, "")


def from_vcf(text):
    """The people in a .vcf file (vCard 2.1 to 4.0); bad ones are left out."""
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].split(":", 1)[0].upper():
            lines[-1] = lines[-1][:-1] + raw
        else:
            lines.append(raw)
    out, c = [], None
    for line in lines:
        head, colon, value = line.partition(":")
        params = head.upper().split(";")
        prop = params[0].rsplit(".", 1)[-1]
        if prop == "BEGIN" and value.strip().upper() == "VCARD":
            c = {}
            continue
        if c is None or not colon:
            continue
        if any("QUOTED-PRINTABLE" in p for p in params):
            value = quopri.decodestring(value.encode("utf-8", "replace")).decode("utf-8", "replace")
        if prop == "END":
            if not c.get("name") and c.get("_n"):
                c["name"] = c["_n"]
            c.pop("_n", None)
            if c.get("name") or any(c.get(k) for k, _l in PHONES):
                out.append(c)
            c = None
        elif prop == "FN":
            c["name"] = _unesc(value).strip()
        elif prop == "N":
            parts = [_unesc(p).strip() for p in re.split(r"(?<!\\);", value)] + ["", ""]
            c["_n"] = " ".join(p for p in (parts[1], parts[0]) if p)
        elif prop == "TEL":
            number = value.split(":")[-1] if value.lower().startswith("tel:") else value
            where = "work" if any("WORK" in p for p in params) else "home" if any("HOME" in p for p in params) else "mobile"
            slot = next((s for s in (where, "mobile", "home", "work") if not c.get(s)), None)
            if slot and re.search(r"\d", number):
                c[slot] = number.strip()
        elif prop == "EMAIL" and not c.get("email"):
            c["email"] = _unesc(value).strip()
        elif prop == "BDAY":
            try:
                c["birthday"] = parse_day(value[:10]).isoformat()
            except ValueError:
                pass
        elif prop == "ADR":
            c["address"] = ", ".join(p for p in (_unesc(x).strip() for x in re.split(r"(?<!\\);", value)) if p)
        elif prop == "NOTE":
            c["note"] = _unesc(value).strip()
    return out


def add_people(people):
    """Imported ones, without those already here (same name and number)."""
    have = {(c["name"].lower(), key(c[k])) for c in contacts() for k, _l in PHONES if c[k]}
    n = 0
    db().execute("BEGIN")
    try:
        for c in people:
            if any((c.get("name", "").lower(), key(c[k])) in have for k, _l in PHONES if c.get(k)):
                continue
            try:
                save_contact(c)
                n += 1
            except ValueError:
                pass
    finally:
        db().execute("COMMIT")
    return n


# ---- calls and messages --------------------------------------------------------

def add_call(number, kind, at=None, seconds=0):
    """kind: out, in or missed."""
    return db().execute("INSERT INTO calls (number, kind, at, seconds) VALUES (?, ?, ?, ?)",
                        (str(number)[:60], kind, at or time.time(), int(seconds))).lastrowid


def end_call(cid, kind, seconds):
    db().execute("UPDATE calls SET kind = ?, seconds = ? WHERE id = ?", (kind, int(seconds), cid))


def calls(limit=200):
    return [dict(r) for r in db().execute("SELECT * FROM calls ORDER BY at DESC, id DESC LIMIT ?", (limit,))]


def clear_calls():
    db().execute("DELETE FROM calls")


def add_message(number, text, mine, state="", at=None):
    """state of one of mine: sending, sent or failed."""
    return db().execute("INSERT INTO messages (number, key, mine, text, at, state, seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (str(number).strip()[:60], key(number), int(mine), str(text)[:10000], at or time.time(), state, int(mine))).lastrowid


def message_state(mid, state):
    db().execute("UPDATE messages SET state = ? WHERE id = ?", (state, mid))


def talks():
    """The last message with each number, newest first, and how many are new."""
    return [dict(r) for r in db().execute(
        "SELECT m.*, (SELECT COUNT(*) FROM messages u WHERE u.key = m.key AND NOT u.seen) AS new FROM messages m "
        "WHERE m.id = (SELECT id FROM messages l WHERE l.key = m.key ORDER BY at DESC, id DESC LIMIT 1) ORDER BY at DESC, id DESC")]


def talk(number, limit=300):
    rows = db().execute("SELECT * FROM messages WHERE key = ? ORDER BY at DESC, id DESC LIMIT ?", (key(number), limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def seen(number):
    if db().execute("SELECT 1 FROM messages WHERE key = ? AND NOT seen LIMIT 1", (key(number),)).fetchone():
        db().execute("UPDATE messages SET seen = 1 WHERE key = ?", (key(number),))


def delete_talk(number):
    db().execute("DELETE FROM messages WHERE key = ?", (key(number),))


# ---- the calendar ----------------------------------------------------------------

REPEATS = (("", "Never"), ("day", "Every day"), ("week", "Every week"), ("month", "Every month"), ("year", "Every year"))
ALERTS = ((None, "None"), (0, "When it starts"), (10, "10 minutes before"), (30, "30 minutes before"), (60, "1 hour before"), (1440, "1 day before"))


def save_event(e):
    """title, day (date or text), start ("HH:MM", "" for all day), minutes,
    place, note, repeat, alert (minutes before, None for no alert)."""
    title = str(e.get("title") or "").strip()[:300]
    if not title:
        raise ValueError("Write a title first.")
    day = e["day"] if isinstance(e["day"], dt.date) else parse_day(e["day"])
    start = str(e.get("start") or "").strip()
    if start:
        m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", start)
        if not m or int(m[1]) > 23 or int(m[2]) > 59:
            raise ValueError("The time isn't right. Write it like 14:30.")
        start = f"{int(m[1]):02}:{m[2]}"
    repeat = e.get("repeat") if e.get("repeat") in dict(REPEATS) else ""
    alert = e.get("alert")
    row = (title, day.isoformat(), start, max(0, min(int(e.get("minutes", 60)), 7 * 1440)), str(e.get("place") or "").strip()[:300],
           str(e.get("note") or "").strip()[:MAX_FIELD], repeat, None if alert is None else int(alert))
    if e.get("id"):
        db().execute("UPDATE events SET title=?, day=?, start=?, minutes=?, place=?, note=?, repeat=?, alert=? WHERE id=?", row + (e["id"],))
        return e["id"]
    return db().execute("INSERT INTO events (title, day, start, minutes, place, note, repeat, alert) VALUES (?,?,?,?,?,?,?,?)", row).lastrowid


def delete_event(eid):
    db().execute("DELETE FROM events WHERE id = ?", (eid,))


def happens(first, repeat, day):
    """Does something that began on `first` happen on `day`?"""
    if day < first:
        return False
    if repeat == "day":
        return True
    if repeat == "week":
        return (day - first).days % 7 == 0
    last = calendar.monthrange(day.year, day.month)[1]
    if repeat == "month":  # the 31st is the last day of a shorter month
        return day.day == min(first.day, last)
    if repeat == "year":
        return day.month == first.month and day.day == min(first.day, last)
    return day == first


def events_between(a, b):
    """{date: [event]} for a..b (both in it), the timed ones by the clock,
    with the birthdays in Contacts."""
    out = {}
    rows = [dict(r) for r in db().execute("SELECT * FROM events WHERE day <= ? AND (repeat != '' OR day >= ?)", (b.isoformat(), a.isoformat()))]
    born = [(c, dt.date.fromisoformat(c["birthday"])) for c in contacts() if c["birthday"]]
    day = a
    while day <= b:
        found = [r for r in rows if happens(dt.date.fromisoformat(r["day"]), r["repeat"], day)]
        for c, first in born:
            if happens(first, "year", day):
                age = day.year - first.year
                found.append({"id": None, "title": f"{c['name']}'s birthday" + (f" ({age})" if age else ""), "day": day.isoformat(), "start": "",
                              "minutes": 0, "place": "", "note": "", "repeat": "year", "alert": None, "contact": c["id"]})
        if found:
            out[day] = sorted(found, key=lambda e: (e["start"], e["title"].lower()))
        day += dt.timedelta(days=1)
    return out


def alerts_between(t0, t1):
    """[(when, event)] of the reminders due in (t0, t1], as datetimes."""
    out = []
    a, b = t0.date(), t1.date() + dt.timedelta(days=2)
    for day, found in events_between(a, b).items():
        for e in found:
            if e["alert"] is None:
                continue
            # Something that lasts all day: reminded at nine in the morning.
            at = dt.datetime.combine(day, dt.time.fromisoformat(e["start"] or "09:00")) - dt.timedelta(minutes=e["alert"])
            if t0 < at <= t1:
                out.append((at, {**e, "on": day.isoformat()}))
    return sorted(out, key=lambda x: x[0])
