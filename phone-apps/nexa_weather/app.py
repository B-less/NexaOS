"""Nexa Weather: now and the next days, for the places you choose. It asks
wttr.in (through nexa-tools, like Nexa AI) only while it is open."""
import datetime as dt
import json
import os
import re
import threading
import time

from gi.repository import GLib, Gtk

from nexa_common import hands
from nexa_pocket import ui

FRESH = 30 * 60


def cache():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nexa", "weather.json")


def places_file():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "nexa", "weather-places")


def places():
    try:
        with open(places_file()) as f:
            return [p.strip() for p in f if p.strip()][:20]
    except OSError:
        return []


def save_places(new):
    os.makedirs(os.path.dirname(places_file()), exist_ok=True)
    with open(places_file(), "w") as f:
        f.write("".join(p + "\n" for p in new))


def read(got):
    """nexa-tools' lines as numbers: (now, days); None when they don't fit."""
    m = re.match(r"(.*): (.*?), (-?\d+)°C \(feels like (-?\d+)°C\), humidity (\d+)%, wind (\d+) km/h$", got.get("summary") or "")
    if not m:
        return None
    days = []
    for line in got.get("forecast") or []:
        d = re.match(r"(\d{4}-\d\d-\d\d): (-?\d+) to (-?\d+)°C, (.*), (\d+)% chance of rain$", line)
        if d:
            days.append({"day": d[1], "low": int(d[2]), "high": int(d[3]), "sky": d[4].strip(), "rain": int(d[5])})
    return {"place": m[1], "sky": m[2], "now": int(m[3]), "feels": int(m[4]), "damp": int(m[5]), "wind": int(m[6]), "days": days}


def sky_icon(sky, night=False):
    s = sky.lower()
    if "thunder" in s:
        return "nexa-weather-storm-symbolic"
    if any(w in s for w in ("rain", "drizzle", "shower", "sleet", "snow", "ice", "blizzard")):
        return "nexa-weather-rain-symbolic"
    if any(w in s for w in ("cloud", "overcast", "mist", "fog", "haze")):
        return "nexa-weather-cloud-symbolic"
    return "weather-clear-night-symbolic" if night else "display-brightness-symbolic"


def ask(place):
    """What nexa-tools says about a place; raises OSError with a plain reason."""
    try:
        return hands.call("weather", {"place": place})
    except hands.HandsError as e:
        text = str(e)
        if "couldn't find" in text or "connect" in text:
            text = "No internet right now."
        raise OSError(text[:1].upper() + text[1:]) from None


class Weather(ui.Window):
    def __init__(self):
        super().__init__("Weather", "nexa-weather")
        try:
            with open(cache()) as f:
                self.kept = json.load(f)
        except (OSError, ValueError):
            self.kept = {}
        if not isinstance(self.kept, dict):
            self.kept = {}
        self.busy = set()
        self.page = ui.column(8, 12)
        self.home(ui.scroll(self.page))
        self.fill()

    def open(self, args):
        self.also(args[0])

    def also(self, name):
        name = name.strip()[:80]
        if name:
            save_places([p for p in places() if p.lower() != name.lower()] + [name])
            self.fill()

    def fill(self):
        ui.clear(self.page)
        mine = places()
        if not mine:
            find = ui.entry("", "Accra", name="Place")
            find.connect("activate", lambda e: self.also(e.get_text()))
            self.page.pack_start(ui.empty("display-brightness-symbolic", "Where are you?", "Write a town or city. Its name is sent to the weather service (wttr.in) while Weather is open."), False, False, 20)
            self.page.pack_start(ui.line(find, ui.primary("Show", None, lambda: self.also(find.get_text())), grow=0), False, False, 0)
        for p in mine:
            got = self.kept.get(p)
            if not got or time.time() - got.get("at", 0) > FRESH:
                self._get(p)
            self.page.pack_start(self._card(p, got), False, False, 0)
        if mine:
            find = ui.entry("", "Another place", name="Another place")
            find.connect("activate", lambda e: self.also(e.get_text()))
            self.page.pack_start(ui.line(find, ui.button("", "list-add-symbolic", lambda: self.also(find.get_text()), tip="Add this place"),
                                         ui.button("", "view-refresh-symbolic", self.again, tip="Ask again"), grow=0), False, False, 6)
        self.page.show_all()

    def again(self):
        for p in places():
            self._get(p)
        self.fill()

    def _get(self, place):
        if place in self.busy or time.time() - self.kept.get(place, {}).get("tried", 0) < 5:
            return
        self.busy.add(place)

        def work():
            try:
                got = read(ask(place)) or {"error": "The weather service sent something unexpected."}
            except OSError as e:
                got = {"error": str(e)}
            GLib.idle_add(done, got)

        def done(got):
            self.busy.discard(place)
            old = self.kept.get(place) or {}
            # Without internet the last answer stays, with its age.
            self.kept[place] = {**old, "error": got["error"], "tried": time.time(), "at": time.time() - FRESH + 60 if old.get("sky") else time.time() - FRESH + 30} \
                if "error" in got else {**got, "at": time.time(), "told": time.time()}
            try:
                os.makedirs(os.path.dirname(cache()), exist_ok=True)
                with open(cache(), "w") as f:
                    json.dump(self.kept, f)
            except OSError:
                pass
            self.fill()
            return False
        threading.Thread(target=work, daemon=True).start()

    def _card(self, place, got):
        box = ui.style(ui.column(6), "pk-card")
        gone = ui.button("", "window-close-symbolic", lambda: (save_places([p for p in places() if p != place]), self.fill()), "pk-flat", tip=f"Remove {place}")
        name = (got or {}).get("place") or place
        box.pack_start(ui.line(ui.label(name, "pk-name"), gone, grow=0), False, False, 0)
        if not got or not got.get("sky"):
            why = (got or {}).get("error") if place not in self.busy else None
            box.pack_start(ui.label(why or "Asking…", "pk-sub", wrap=True), False, False, 0)
            return box
        night = not 6 <= time.localtime().tm_hour < 19
        icon = ui.hexagon(None, sky_icon(got["sky"], night), 74, (0.96, 0.62, 0.22) if sky_icon(got["sky"]) == "display-brightness-symbolic" and not night else (0.33, 0.42, 0.72))
        facts = ui.column(0)
        facts.pack_start(ui.label(got["sky"], "pk-name", wrap=True, lines=2), False, False, 0)
        facts.pack_start(ui.label(f"Feels like {got['feels']}°", "pk-sub"), False, False, 0)
        facts.pack_start(ui.label(f"Humidity {got['damp']}%, wind {got['wind']} km/h", "pk-sub", wrap=True, lines=2), False, False, 0)
        facts.set_valign(Gtk.Align.CENTER)
        box.pack_start(ui.line(icon, ui.label(f"{got['now']}°", "pk-huge"), facts, spacing=12, grow=2), False, False, 0)
        for d in got["days"]:
            day = dt.date.fromisoformat(d["day"])
            when = "Today" if day == dt.date.today() else f"{day:%A}"
            side = ui.line(ui.image(sky_icon(d["sky"])), ui.label(f"{d['low']}° to {d['high']}°", "pk-name"), spacing=10)
            box.pack_start(ui.line(ui.label(when), ui.label(f"{d['rain']}% rain", "pk-sub"), side, spacing=10, grow=0), False, False, 2)
        if got.get("error") and time.time() - got.get("told", 0) > FRESH:
            box.pack_start(ui.label(f"From {time.strftime('%A %H:%M', time.localtime(got['told']))}. {got['error']}", "pk-sub", wrap=True), False, False, 0)
        return box


def main():
    ui.main("nexa-weather", Weather)
