"""The everyday apps on a phone's screen, used like a person would: run by
scripts/test-pocket-apps.sh inside a headless Sway. Pictures in $OUT."""
import datetime as dt
import glob
import json
import os
import subprocess
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst, Gtk

from nexa_common import themes  # noqa: F401
from nexa_pocket import alarms, data, telephony, ui

OUT, MOCK = os.environ["OUT"], os.environ["MOCK_DIR"]
WIDE = 360
HIGH = 720 - 26 - 28  # between the status line and the Cell
bad = 0


def check(ok, what, got=""):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + what + ("" if ok else f"  ({got})"), flush=True)


def pump(seconds=0.3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)


def until(what, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        pump(0.05)
    return bool(what())


def everything(w):
    out = [w]
    if isinstance(w, Gtk.Container):
        for c in w.get_children():
            out += everything(c)
    return out


def words(win):
    return " | ".join(w.get_text() for w in everything(win) if isinstance(w, (Gtk.Label, Gtk.Entry)) and w.get_mapped())


def press(win, name):
    """A tap on the button that says (or is called) this."""
    for w in everything(win):
        if isinstance(w, Gtk.Button) and w.get_mapped() and w.get_sensitive():
            t = [x.get_text() for x in everything(w) if isinstance(x, Gtk.Label)]
            if name in t or (w.get_accessible().get_name() or "").startswith(name):
                w.clicked()
                pump(0.35)
                return True
    check(False, f"there is a “{name}” button", words(win)[:300])
    return False


def shot(win, name):
    pump(0.35)
    need = win.get_child().get_preferred_width()[0]
    check(need <= WIDE, f"{name} fits the phone", need)
    tall = win.get_child().get_preferred_height_for_width(WIDE)[0]
    check(tall <= HIGH, f"{name}: nothing is cut off below", tall)
    subprocess.run(["grim", f"{OUT}/{name}.png"], check=False)


def show(cls):
    win = cls()
    win.show_all()
    win._head()
    win.present()
    until(win.is_active, 4)
    pump(0.4)
    return win


def end(win):
    win.destroy()
    pump(0.2)


def steer(name, text=""):
    with open(f"{MOCK}/{name}", "w") as f:
        f.write(text)


def notes():
    try:
        with open(f"{MOCK}/notes") as f:
            return f.read()
    except OSError:
        return ""


def said():
    try:
        with open(f"{MOCK}/log") as f:
            return f.read()
    except OSError:
        return ""


def contacts():
    from nexa_contacts.app import Contacts
    w = show(Contacts)
    shot(w, "contacts-0-empty")
    press(w, "New contact")
    for k, v in (("name", "Ama Mensah"), ("mobile", "024 123 4567"), ("email", "ama@example.com"), ("birthday", f"{dt.date.today():%d/%m}/1998")):
        w.fields[k].set_text(v)
    shot(w, "contacts-1-new")
    press(w, "Save")
    check([c["name"] for c in data.contacts()] == ["Ama Mensah"], "Contacts: one is added")
    with open("/tmp/more.vcf", "w") as f:
        f.write("".join(f"BEGIN:VCARD\nFN:{n}\nTEL;CELL:{t}\nEND:VCARD\n" for n, t in (
            ("Kofi Boateng", "0201112222"), ("Efua Owusu", "0265550101"), ("Yaw Asante", "0277001122"), ("Akosua Frimpong", "0244009988"),
            ("Dr. Kwame Nkansah-Agyeman the Second", "+442079460000"), ("Zainab", "0500123456"))))
    w.open(["/tmp/more.vcf"])
    pump()
    check(len(data.contacts()) == 7, "Contacts: a .vcf file brings the rest")
    w.toast.set_reveal_child(False)
    shot(w, "contacts-2-list")
    press(w, "Ama Mensah")
    press(w, "Favourite")
    check(data.contacts("ama")[0]["star"], "Contacts: a favourite")
    shot(w, "contacts-3-person")
    w.back()
    w.people.find.set_text("0201")
    pump(0.5)
    check("Kofi Boateng" in words(w) and "Zainab" not in words(w), "Contacts: search by number")
    end(w)


def phone():
    from nexa_phone.app import Phone
    w = show(Phone)
    check(w.line.problem == "", "Phone: the modem is there", w.line.problem)
    for k in "0241234567":
        press(w, k)
    check("Ama Mensah" in words(w), "Phone: the keypad knows whose number it is")
    shot(w, "phone-1-keypad")
    at = {}
    for b in everything(w):
        if isinstance(b, Gtk.Button) and b.get_style_context().has_class("pk-key") and b.get_mapped():
            a = b.get_allocation()
            at[b.get_accessible().get_name()] = (a.x + a.width / 2, a.width, a.height)
    check(len(at) == 15 and all(v[1] == v[2] for v in at.values()), "Phone: the keys are round", at)
    check(at["Call"][0] == at["0"][0] == at["2"][0], "Phone: Call is under the 0", at)
    press(w, "Call")
    check("call 0241234567" in said() and "Ringing…" in words(w), "Phone: it calls", said())
    steer("pickup")
    check(until(lambda: "0:0" in words(w)), "Phone: the time runs once answered", words(w))
    press(w, "Keypad")
    press(w, "5")
    shot(w, "phone-2-call")
    check("tone 5" in said(), "Phone: tones during a call", said())
    press(w, "Hang up")
    check(until(lambda: w.live is None and not w.pages, 4), "Phone: hanging up goes back", w.pages)
    check(until(lambda: data.calls() and data.calls()[0]["kind"] == "out", 4), "nexa-remind lists the call", data.calls())
    steer("ring", "0201112222")
    check(until(lambda: "is calling you" in words(w), 4), "Phone: someone calls", words(w))
    check(not any(isinstance(b, Gtk.ToggleButton) and b.get_mapped() and b.get_label() in ("Mute", "Keypad") for b in everything(w)),
          "Mute and Keypad wait for the answer")
    shot(w, "phone-3-incoming")
    press(w, "Answer")
    check("answer" in said(), "Phone: answered")
    steer("drop")
    until(lambda: w.live is None and not w.pages, 4)
    steer("ring", "0999888777")
    until(lambda: "is calling you" in words(w), 4)
    steer("drop")
    until(lambda: len(data.calls()) == 3, 4)
    check(until(lambda: "Phone|099 988 8777|Missed call" in notes(), 3), "a missed call is told", notes())
    check([c["kind"] for c in data.calls()] == ["missed", "in", "out"], "a missed call is listed as missed", data.calls())
    until(lambda: not w.pages, 4)
    w.tab("Recent")
    check("Kofi Boateng" in words(w), "Phone: recent calls have names")
    shot(w, "phone-4-recent")
    w.tab("Contacts")
    shot(w, "phone-5-contacts")
    w.open(["tel:+44-20-7946;ext=1"])
    check(w.number == "+44207946" and said().count("call ") == 1, "a tel: link fills the keypad and doesn't call", w.number)
    end(w)


def messages():
    from nexa_messages.app import Messages
    w = show(Messages)
    shot(w, "messages-0-empty")
    steer("text", "0265550101|Are you coming on Saturday? We start at four and there will be jollof.")
    check(until(lambda: data.talks(), 5), "nexa-remind keeps a text that arrives")
    check(until(lambda: "deleted" in said(), 3), "and makes room on the modem")
    pump(1.2)
    check("Messages|Efua Owusu|Are you coming" in notes(), "a text that arrives is told", notes())
    check("Efua Owusu" in words(w), "Messages: it's in the list", words(w))
    steer("text", "MTN|Your bundle ends tomorrow.")
    until(lambda: len(data.talks()) == 2)
    pump(1.2)
    shot(w, "messages-1-list")
    press(w, "Efua Owusu")
    w.text.set_text("Yes! I'll bring drinks.")
    w.send()
    check(until(lambda: "sent 0265550101 Yes! I'll bring drinks." in said()), "Messages: it sends", said())
    until(lambda: data.talk("0265550101")[-1]["state"] == "sent")
    w.text.set_text("fail")
    w.send()
    check(until(lambda: data.talk("0265550101")[-1]["state"] == "failed"), "Messages: one that isn't sent says so")
    pump(0.4)
    check("Not sent" in words(w) and "no mobile network" in words(w), "Messages: and why", words(w))
    shot(w, "messages-2-talk")
    check(data.talks()[0]["new"] == 0, "Messages: read ones aren't new")
    w.back()
    press(w, "New message")
    shot(w, "messages-3-new")
    end(w)


def clock():
    from nexa_clock.app import Clock
    w = show(Clock)
    press(w, "New alarm")
    press(w, "Mon")
    shot(w, "clock-1-new")
    press(w, "Save")
    a = alarms.load()["alarms"]
    check(len(a) == 1 and a[0]["days"] == [0] and a[0]["on"], "Clock: an alarm is set", a)
    w.toast.set_reveal_child(False)
    shot(w, "clock-2-alarms")
    w.tab("World")
    check("Accra" in words(w), "Clock: other cities")
    shot(w, "clock-3-world")
    press(w, "Add a city")
    pump(0.5)
    check("Ghana" in words(w) and "ACT" not in words(w), "Clock: cities with their country, no old names", words(w)[:200])
    shot(w, "clock-4-city")
    w.back()
    w.tab("Stopwatch")
    press(w, "Start")
    pump(1.1)
    press(w, "Lap")
    press(w, "Stop")
    check(1 < w._watch() < 3 and "Lap 1" in words(w), "Clock: the stopwatch", w._watch())
    shot(w, "clock-5-stopwatch")
    w.tab("Timer")
    press(w, "5 min")
    shot(w, "clock-6-timer")
    check(alarms.load()["timer"] > time.time() + 290, "Clock: the timer")
    w.timer_start(1)
    end(w)
    # The Clock is closed now: nexa-remind rings.
    check(until(lambda: subprocess.run(["pgrep", "-f", "nexa_ring"], capture_output=True).returncode == 0, 8), "the timer rings with the Clock closed")
    pump(2.5)
    subprocess.run(["grim", f"{OUT}/clock-7-ring.png"], check=False)
    subprocess.run(["pkill", "-f", "nexa_ring"], check=False)
    pump(0.5)
    soon = dt.datetime.now() + dt.timedelta(seconds=1)
    state = alarms.load()
    state["alarms"] = [{"id": 9, "time": f"{soon:%H:%M}", "days": [], "label": "Wake up", "on": True, "snoozed": time.time() + 2, "set": 0}]
    alarms.save(state)
    check(until(lambda: subprocess.run(["pgrep", "-f", "nexa_ring alarm 9"], capture_output=True).returncode == 0, 8), "an alarm rings with the Clock closed")
    pump(2.5)
    subprocess.run(["grim", f"{OUT}/clock-8-alarm.png"], check=False)
    subprocess.run(["pkill", "-f", "nexa_ring"], check=False)
    pump(0.5)


def calendar():
    from nexa_calendar.app import Calendar
    w = show(Calendar)
    check("Ama Mensah's birthday" in words(w), "Calendar: birthdays from Contacts", words(w)[-200:])
    press(w, "New event")
    for e in everything(w):
        if isinstance(e, Gtk.Entry) and e.get_accessible().get_name() == "Title":
            e.set_text("Dinner with Kofi")
    shot(w, "calendar-1-new")
    press(w, "Save")
    check("Dinner with Kofi" in words(w), "Calendar: an event is added")
    shot(w, "calendar-2-month")
    press(w, "Next month")
    press(w, "Today")
    check(w.day == dt.date.today(), "Calendar: back to today")
    press(w, "Dinner with Kofi")
    press(w, "Delete")
    check("Dinner with Kofi" not in words(w), "Calendar: and deleted")
    at = dt.datetime.now() + dt.timedelta(minutes=11)
    data.save_event({"title": "Soon", "day": at.date(), "start": f"{at:%H:%M}", "alert": 10})
    check(until(lambda: "Calendar|Soon|" in notes(), 65), "nexa-remind reminds of an event", notes())
    end(w)


def camera():
    from nexa_camera.app import Camera
    w = show(Camera)
    check(until(lambda: w.frame, 8), "Camera: there's a picture")
    press(w, "Take a photo")
    got = glob.glob(os.path.expanduser("~/Pictures/Camera/*.jpg"))
    check(len(got) == 1 and os.path.getsize(got[0]) > 1000, "Camera: a photo is saved", got)
    w.toast.set_reveal_child(False)
    shot(w, "camera-1")
    press(w, "Video")
    press(w, "Film")
    pump(1.5)
    shot(w, "camera-2-film")
    press(w, "Film")
    check(until(lambda: w.film is None and w.pipe, 8), "Camera: filming stops")
    got = glob.glob(os.path.expanduser("~/Videos/Camera/*.webm"))
    long = subprocess.run(["gst-discoverer-1.0", *got], capture_output=True, text=True).stdout if got else ""
    check("Duration: 0:00:0" in long and "video" in long and "audio" in long, "Camera: the video has sound and an end", long[-400:])
    end(w)
    os.environ["NEXA_CAMERA"] = ""
    w = show(Camera)
    check("No camera found" in words(w), "Camera: without one it says so")
    shot(w, "camera-3-none")
    end(w)
    os.environ["NEXA_CAMERA"] = "test"


def recorder():
    from nexa_recorder.app import Recorder
    w = show(Recorder)
    press(w, "Record")
    pump(1.6)
    check(max(w.levels) > 0.05, "Recorder: the sound is seen", max(w.levels))
    shot(w, "recorder-1")
    press(w, "Stop")
    got = glob.glob(os.path.expanduser("~/Music/Recordings/*.ogg"))
    check(len(got) == 1 and os.path.getsize(got[0]) > 1000, "Recorder: it's saved", got)
    shot(w, "recorder-2-list")
    press(w, "Change ")
    for e in everything(w):
        if isinstance(e, Gtk.Entry) and e.get_mapped():
            e.set_text("My song")
    press(w, "Save")
    check(os.path.exists(os.path.expanduser("~/Music/Recordings/My song.ogg")), "Recorder: a new name")
    end(w)


def weather():
    from nexa_weather import app
    lines = {"summary": "Accra, Ghana: Partly cloudy, 31°C (feels like 36°C), humidity 70%, wind 15 km/h",
             "forecast": [f"{dt.date.today() + dt.timedelta(days=i)}: {24 + i} to {31 + i}°C, {s}, {r}% chance of rain" for i, (s, r) in enumerate((("sunny", 0), ("patchy rain nearby", 80), ("thundery outbreaks", 90)))]}
    w = show(app.Weather)
    shot(w, "weather-0-empty")
    real, app.ask = app.ask, lambda _p: lines
    w.also("Accra")
    check(until(lambda: "31°" in words(w)), "Weather: now", words(w))
    shot(w, "weather-1")
    app.ask = real
    w.kept["Accra"].update(at=0, told=time.time() - 7200)
    w.fill()
    check(until(lambda: "From " in words(w), 45), "Weather: without internet the last one stays, with its time", words(w))
    end(w)


def programs():
    """Each as the real program, started twice: the second only shows the first."""
    apps = ["contacts", "phone", "messages", "clock", "calendar", "camera", "recorder", "weather"]
    run = {a: subprocess.Popen([sys.executable, "-m", f"nexa_{a}"], stderr=subprocess.PIPE, text=True) for a in apps}

    def up():
        tree = subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True).stdout
        return [a for a in apps if f'"app_id": "nexa-{a}"' in tree]
    until(lambda: len(up()) == len(apps), 25)
    for a in apps:
        check(a in up() and run[a].poll() is None, f"nexa-{a} starts")
    again = subprocess.run([sys.executable, "-m", "nexa_clock"], timeout=20)
    check(again.returncode == 0 and run["clock"].poll() is None, "a second start shows the first")
    for a, p in run.items():
        p.terminate()
        err = p.communicate()[1]
        check("Traceback" not in err, f"nexa-{a} has no errors", err[-500:])


def no_modem():
    line = telephony.Line()
    check(line.problem == telephony.NO_MODEM, "without a modem that is said", line.problem)
    try:
        line.send("1", "x")
        check(False, "and nothing is sent")
    except telephony.LineError:
        check(True, "and nothing is sent")
    from nexa_phone.app import Phone
    w = show(Phone)
    check("no modem" in words(w), "the keypad says it too", words(w))
    for k in "0241234567":
        press(w, k)
    shot(w, "phone-0-no-modem")
    end(w)


import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(100, exit=True)
Gst.init(None)
Gtk.main_quit = lambda *_a: None  # each window ends "its" program
if not {"contacts", "no_modem"} & set(sys.argv[1:]):  # someone, for the apps that need people
    data.save_contact({"name": "Ama Mensah", "mobile": "0241234567", "birthday": f"{dt.date.today():%d/%m}/1998"})
want = sys.argv[1:]
for name in want:
    GLib.set_prgname(f"nexa-{name}")
    try:
        globals()[name]()
    except Exception as e:  # noqa: BLE001 - the next app is still tested
        import traceback
        traceback.print_exc()
        check(False, f"{name} runs to the end", repr(e))
print("ALL PASS" if not bad else f"{bad} FAILED")
sys.stdout.flush()
os._exit(bool(bad))
