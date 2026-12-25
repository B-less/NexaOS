"""Contacts, messages, the calendar and alarms, without a screen.
python3 phone-apps/tests/test_pocket.py"""
import datetime as dt
import os
import stat
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
tmp = tempfile.mkdtemp()
os.environ.update(XDG_DATA_HOME=tmp + "/data", XDG_CONFIG_HOME=tmp + "/conf", XDG_CACHE_HOME=tmp + "/cache")
from nexa_pocket import alarms, data, sound  # noqa: E402

bad = 0


def check(ok, what, got=""):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + what + ("" if ok else f"  ({got})"))


def refuses(fn, *a):
    try:
        fn(*a)
    except ValueError as e:
        return str(e)
    return ""


ama = data.save_contact({"name": " Ama  Mensah ", "mobile": "024 123 4567", "email": "ama@example.com", "birthday": "24/05/1998", "star": True})
data.save_contact({"name": "Émile, Jr", "work": "+33 6 12 34 56 78", "note": "two\nlines; and, commas"})
data.save_contact({"mobile": "0302000000"})
check([c["name"] for c in data.contacts()][:1] == ["030 200 0000"], "a contact without a name goes by the number", data.contacts())
check(data.contact(ama)["name"] == "Ama Mensah" and data.contact(ama)["birthday"] == "1998-05-24", "names and birthdays are tidied")
check(stat.S_IMODE(os.stat(data.folder() + "/pocket.db").st_mode) == 0o600, "only the person can read the file")
check(data.name_of("+233241234567") == "Ama Mensah" and data.name_of("0241234567") == "Ama Mensah", "024... and +233 24... are the same person")
check(data.name_of("0241234568") == "024 123 4568", "a stranger's number is shown readably", data.name_of("0241234568"))
check([data.pretty(n) for n in ("+233241234567", "+442079460000", "+12025550123", "*124#")] == ["+233 24 123 4567", "+44 207 946 0000", "+1 202 555 0123", "*124#"], "numbers from abroad", data.pretty("+442079460000"))
check(data.who("") is None and data.who("MTN") is None, "no number, no person")
check([c["name"] for c in data.contacts("0241 234")] == ["Ama Mensah"] and len(data.contacts("ama@")) == 1 and not data.contacts("zzz"), "search by number and email")
check("name or a number" in refuses(data.save_contact, {}) and "digits" in refuses(data.save_contact, {"name": "x", "home": "abc"})
      and "date" in refuses(data.save_contact, {"name": "x", "birthday": "soon"}), "mistakes are explained")

text = data.to_vcf(data.contacts())
back = data.from_vcf(text)
check(len(back) == 3 and any(c["name"] == "Émile, Jr" and c["note"] == "two\nlines; and, commas" and c["work"] == "+33612345678" for c in back), "a .vcf file has everything", back)
check(data.add_people(back) == 0, "the same people aren't added twice")
old = ("BEGIN:VCARD\r\nVERSION:2.1\r\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Bo=C3=A9;Zo=\r\n=C3=A9;;;\r\nTEL;CELL:020 111 2222\r\nTEL;HOME:0302 11\r\nEND:VCARD\r\n"
       "BEGIN:VCARD\r\nitem1.TEL;TYPE=WORK:tel:+4420\r\n 79460000\r\nFN:Long\r\nEND:VCARD\r\nBEGIN:VCARD\r\nEND:VCARD\r\nrubbish\r\n")
got = data.from_vcf(old)
check([c["name"] for c in got] == ["Zoé Boé", "Long"] and got[0]["mobile"] == "020 111 2222" and got[1]["work"] == "+442079460000", "old and folded .vcf files are read", got)
check(data.from_vcf("\x00\xff not a card") == [], "another file has nobody in it")

data.add_message("+233241234567", "Hi", False, at=100)
m = data.add_message("0241234567", "Hello", True, "sending", at=200)
data.add_message("MTN", "Bundle", False, at=150)
t = data.talks()
check([(x["text"], x["new"]) for x in t] == [("Hello", 1), ("Bundle", 1)], "one conversation for each person, newest first", t)
data.seen("024 123 4567")
data.message_state(m, "sent")
check([x["text"] for x in data.talk("0241234567")] == ["Hi", "Hello"] and data.talk("0241234567")[1]["state"] == "sent" and data.talks()[0]["new"] == 0, "read and sent are remembered")
data.delete_talk("0241234567")
check(len(data.talks()) == 1, "a conversation can be deleted")
data.end_call(data.add_call("0241234567", "out", 5), "out", 61)
check(data.calls()[0]["seconds"] == 61, "calls are kept")

d = dt.date
data.save_event({"title": "Rent", "day": "31/01/2027", "start": "", "repeat": "month", "alert": 0})
data.save_event({"title": "Class", "day": "2027-02-01", "start": "8:30", "repeat": "week", "alert": 10})
data.save_event({"title": "Trip", "day": "2027-02-03", "start": "14.00", "alert": 1440})
ev = data.events_between(d(2027, 2, 1), d(2027, 2, 28))
check([e["title"] for e in ev[d(2027, 2, 28)]] == ["Rent"] and d(2027, 2, 27) not in ev, "every month on the 31st is the last day of February", ev.keys())
check(sum(e["title"] == "Class" for x in ev.values() for e in x) == 4 and ev[d(2027, 2, 1)][0]["start"] == "08:30", "every week")
check(data.events_between(d(2027, 5, 24), d(2027, 5, 24))[d(2027, 5, 24)][0]["title"] == "Ama Mensah's birthday (29)", "birthdays come from Contacts")
al = data.alerts_between(dt.datetime(2027, 2, 1, 8, 0), dt.datetime(2027, 2, 2, 14, 0))
check([(a.isoformat(), e["title"]) for a, e in al] == [("2027-02-01T08:20:00", "Class"), ("2027-02-02T14:00:00", "Trip")], "reminders come before the event", al)
check("title" in refuses(data.save_event, {"day": d(2027, 1, 1)}) and "time" in refuses(data.save_event, {"title": "x", "day": d(2027, 1, 1), "start": "25:00"}), "a wrong event is refused")
check(data.happens(d(2024, 2, 29), "year", d(2027, 2, 28)) and data.happens(d(2024, 2, 29), "year", d(2028, 2, 29)), "born on 29 February")

now = dt.datetime(2027, 3, 1, 7, 30)  # a Monday
a = {"id": 1, "time": "07:00", "days": [], "label": "", "on": True, "snoozed": 0, "set": 0}
check(alarms.next_ring(a, now) == dt.datetime(2027, 3, 2, 7), "an alarm for earlier today rings tomorrow")
check(alarms.next_ring({**a, "days": [4]}, now) == dt.datetime(2027, 3, 5, 7) and alarms.next_ring({**a, "days": [0]}, now) == dt.datetime(2027, 3, 8, 7), "alarms on days of the week")
check(alarms.next_ring({**a, "on": False}, now) is None, "one that is off doesn't ring")
sn = {**a, "days": [4], "snoozed": dt.datetime(2027, 3, 1, 7, 39).timestamp()}
check(alarms.next_ring(sn, now) == dt.datetime(2027, 3, 1, 7, 39), "nine more minutes")
st = {"alarms": [{**a, "time": "07:30"}]}
check(len(alarms.due(st, now - dt.timedelta(seconds=30), now)) == 1 and not alarms.due(st, now, now + dt.timedelta(seconds=30)), "it rings once")
late = [{**a, "time": "07:30", "set": (now + dt.timedelta(seconds=5)).timestamp()}]
check(not alarms.due({"alarms": late}, now - dt.timedelta(seconds=30), now + dt.timedelta(seconds=10)), "one set just after its minute waits for tomorrow")
alarms.save({"alarms": [a, {"id": "x"}, {"id": 2, "time": "99:99"}], "timer": 0, "cities": ["Africa/Accra"]})
check([x["id"] for x in alarms.load()["alarms"]] == [1], "a broken alarm file does no harm")
alarms.rang(1, True)
check(alarms.load()["alarms"][0]["snoozed"] > time.time() + 500 and alarms.load()["alarms"][0]["on"], "put off")
alarms.rang(1)
check(not alarms.load()["alarms"][0]["on"], "a single alarm is off after it rang")
check(alarms.left_text(26400) == "in 7 h 20 min" and alarms.left_text(3) == "in 1 min", "how long until it rings")
for name in sound.TUNES:
    check(os.path.getsize(sound.make(name)) > 20000, f"the {name} tune is made")
print("ALL PASS" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
