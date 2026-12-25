"""Nexa Clock: alarms, the time in other cities, a stopwatch and a timer.
nexa-remind rings; this window only sets."""
import datetime as dt
import time
import zoneinfo

from gi.repository import GLib, Gtk

from nexa_common import design, phone
from nexa_pocket import alarms, ui


ZONES = "/usr/share/zoneinfo"


def city(zone):
    return zone.rsplit("/", 1)[-1].replace("_", " ")


def cities():
    """{zone: country or part of the world} of real places: the list of zones
    by country, without the old and short names ("ACT", "Brazil/Acre")."""
    def table(name):
        with open(f"{ZONES}/{name}", encoding="utf-8") as f:
            return [line.rstrip("\n").split("\t") for line in f if not line.startswith("#")]
    try:
        land = {r[0]: r[1] for r in table("iso3166.tab")}
        return {r[2]: land.get(r[0], r[2].split("/")[0]) for r in table("zone.tab")}
    except (OSError, IndexError):
        parts = ("Africa", "America", "Antarctica", "Asia", "Atlantic", "Australia", "Europe", "Indian", "Pacific")
        return {z: z.split("/")[0] for z in zoneinfo.available_timezones() if z.split("/")[0] in parts and "/" in z}


class Clock(ui.Window):
    def __init__(self):
        super().__init__("Clock", "nexa-clock")
        self.alarm_list, self.world_list = ui.column(4, 10), ui.column(4, 10)
        self.watch_from, self.watch_had, self.laps = 0, 0, []
        self.tabs((("Alarm", "alarm-symbolic", self._with_button(self.alarm_list, "New alarm", self.edit)),
                   ("World", "find-location-symbolic", self._world()),
                   ("Stopwatch", "media-playback-start-symbolic", self._stopwatch()),
                   ("Timer", "nexa-timer-symbolic", self._timer())))
        self.on_tab = lambda _n: self.fill()
        self.fill()
        self._was = None
        self._fast = 0
        self.every(1, self._tick)

    def open(self, args):
        name = {"--timer": "Timer", "--stopwatch": "Stopwatch", "--world": "World"}.get(args[0], "Alarm")
        self.tab(name)

    def _with_button(self, inner, text, do):
        page = ui.column(0)
        page.pack_start(ui.scroll(inner), True, True, 0)
        b = ui.primary(text, "list-add-symbolic", do)
        b.set_halign(Gtk.Align.CENTER)
        b.set_margin_top(8)
        b.set_margin_bottom(8)
        page.pack_end(b, False, False, 0)
        return page

    def _tick(self):
        now = time.localtime()
        state = alarms.load()
        if (now.tm_min, state) != self._was:  # rung, snoozed, or a new minute
            self._was = (now.tm_min, state)
            self.fill()
        self.face.queue_draw()
        self._timer_text()
        return True

    # -- alarms

    def fill(self):
        ui.clear(self.alarm_list)
        state = alarms.load()
        found = sorted(state["alarms"], key=lambda a: a["time"])
        if not found:
            self.alarm_list.pack_start(ui.empty("alarm-symbolic", "No alarms", "An alarm rings even when the Clock is closed, as long as the device is on."), True, True, 0)
        for a in found:
            on = Gtk.Switch(active=a["on"], valign=Gtk.Align.CENTER)
            on.get_accessible().set_name(f"Alarm at {a['time']}")
            on.connect("notify::active", lambda w, _p, a=a: self.switch(a, w.get_active()))
            again = f"Rings again at {time.strftime('%H:%M', time.localtime(a['snoozed']))}" if a["on"] and a["snoozed"] > time.time() else ""
            sub = again or alarms.when_text(a) + (f", {a['label']}" if a["label"] else "")
            r = ui.row(a["time"], sub, do=lambda a=a: self.edit(a), title_class="pk-big")
            box = ui.style(ui.line(r, on, grow=0), "pk-card")
            self.alarm_list.pack_start(box, False, False, 0)
        self.alarm_list.show_all()
        self._fill_world(state)

    def switch(self, a, on):
        state = alarms.load()
        for x in state["alarms"]:
            if x["id"] == a["id"]:
                x.update(on=on, snoozed=0, set=time.time())
                a = x
        alarms.save(state)
        if on:
            self._said(a)
        self.fill()

    def _said(self, a):
        now = dt.datetime.now()
        self.say("It rings " + alarms.left_text((alarms.next_ring(a, now) - now).total_seconds()) + ".")

    def edit(self, a=None):
        page = ui.column(10, 16)
        soon = dt.datetime.now() + dt.timedelta(hours=1)
        h, m = (int(x) for x in a["time"].split(":")) if a else (soon.hour, 0)
        pick = ui.TimePick(h, m)
        page.pack_start(pick, False, False, 0)
        page.pack_start(ui.section("Repeat"), False, False, 0)
        days, row = [], Gtk.Box(spacing=4, homogeneous=True)
        for i, name in enumerate(alarms.DAYS):
            b = Gtk.ToggleButton(label=name[:2], active=bool(a and i in a["days"]))
            b.get_accessible().set_name(name)
            days.append(b)
            row.pack_start(ui.style(b, "pk-pick"), True, True, 0)
        page.pack_start(row, False, False, 0)
        page.pack_start(ui.section("Name"), False, False, 0)
        label = ui.entry(a["label"] if a else "", "Wake up", name="Name")
        page.pack_start(label, False, False, 0)

        def save():
            state = alarms.load()
            new = {"id": a["id"] if a else max([x["id"] for x in state["alarms"]] or [0]) + 1, "time": pick.text(),
                   "days": [i for i, b in enumerate(days) if b.get_active()], "label": label.get_text().strip()[:100], "on": True, "snoozed": 0, "set": time.time()}
            state["alarms"] = [x for x in state["alarms"] if x["id"] != new["id"]] + [new]
            alarms.save(state)
            self.back()
            self.fill()
            self._said(new)

        def delete():
            state = alarms.load()
            state["alarms"] = [x for x in state["alarms"] if x["id"] != a["id"]]
            alarms.save(state)
            self.back()
            self.fill()
        b = ui.primary("Save", "emblem-ok-symbolic", save)
        b.set_margin_top(12)
        page.pack_start(b, False, False, 0)
        if a:
            page.pack_start(ui.button("Delete", "edit-delete-symbolic", delete, "destructive-action"), False, False, 0)
        self.show_page(ui.scroll(page), "Alarm" if a else "New alarm")

    # -- the world

    def _world(self):
        page = ui.column(0)
        self.face = Gtk.DrawingArea()
        self.face.set_size_request(200, 210)
        self.face.connect("draw", self._draw_face)
        page.pack_start(self.face, False, False, 8)
        page.pack_start(self._with_button(self.world_list, "Add a city", self.add_city), True, True, 0)
        return page

    def _draw_face(self, w, cr):
        """A dial with the time here: round on a phone, a hexagon on a PC."""
        a = w.get_allocation()
        ink, mark = ((c.red, c.green, c.blue) for c in (w.get_style_context().lookup_color(n)[1] for n in ("nexa_text_strong", "nexa_accent")))
        cx, cy, r = a.width / 2, a.height / 2, min(a.width, a.height) / 2 - 6
        pts = design.hex_points(cx, cy, r - 8)
        cr.set_line_join(1)
        cr.set_line_width(16)
        cr.set_source_rgba(*ink, 0.09)
        if phone.on():
            cr.arc(cx, cy, r, 0, 7)
        else:
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            cr.close_path()
        cr.fill()
        now = time.localtime()
        for i in range(12):
            cr.arc(*ui.polar(cx, cy, r * 0.74, i / 12), 2.6 if i % 3 == 0 else 1.4, 0, 7)
            cr.set_source_rgba(*ink, 0.8 if i % 3 == 0 else 0.4)
            cr.fill()
        cr.set_line_cap(1)
        for turn, length, width, c in (((now.tm_hour % 12 + now.tm_min / 60) / 12, 0.42, 6, ink), ((now.tm_min + now.tm_sec / 60) / 60, 0.62, 4, ink), (now.tm_sec / 60, 0.66, 1.8, mark)):
            cr.set_source_rgb(*c)
            cr.set_line_width(width)
            cr.move_to(cx, cy)
            cr.line_to(*ui.polar(cx, cy, r * length, turn))
            cr.stroke()
        cr.arc(cx, cy, 5, 0, 7)
        cr.set_source_rgb(*mark)
        cr.fill()
        return False

    def _fill_world(self, state):
        ui.clear(self.world_list)
        here = dt.datetime.now().astimezone()
        for z in state["cities"]:
            try:
                there = here.astimezone(zoneinfo.ZoneInfo(z))
            except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
                continue
            off = (there.utcoffset() - here.utcoffset()).total_seconds() / 3600
            day = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get((there.date() - here.date()).days, "")
            far = "same time" if not off else f"{abs(off):g} h {'ahead' if off > 0 else 'behind'}"
            gone = ui.button("", "window-close-symbolic", lambda z=z: self._drop(z), "pk-flat", tip=f"Remove {city(z)}")
            side = ui.line(ui.label(there.strftime("%H:%M"), "pk-big"), gone, spacing=4)
            self.world_list.pack_start(ui.style(ui.line(_two(city(z), f"{day}, {far}"), side, grow=0), "pk-card"), False, False, 0)
        self.world_list.show_all()

    def _drop(self, zone):
        state = alarms.load()
        state["cities"] = [z for z in state["cities"] if z != zone]
        alarms.save(state)
        self.fill()

    def add_city(self):
        page = ui.column(6, 10)
        find = Gtk.SearchEntry(placeholder_text="City")
        found = ui.column(0)
        where = cities()
        zones = sorted(where, key=city)

        def pick(z):
            state = alarms.load()
            if z not in state["cities"]:
                state["cities"].append(z)
                alarms.save(state)
            self.back()
            self.fill()

        def fill(*_a):
            ui.clear(found)
            want = find.get_text().strip().lower()
            for z in [z for z in zones if want in city(z).lower() or want in where[z].lower()][:40]:
                found.pack_start(ui.row(city(z), where[z], do=lambda z=z: pick(z)), False, False, 0)
            if not found.get_children():
                found.pack_start(ui.label("No city with that name. Try a bigger one near it.", "pk-sub", wrap=True), False, False, 10)
            found.show_all()
        find.connect("search-changed", fill)
        page.pack_start(find, False, False, 0)
        page.pack_start(ui.scroll(found), True, True, 0)
        fill()
        self.show_page(page, "Add a city")
        find.grab_focus()

    # -- the stopwatch

    def _stopwatch(self):
        page = ui.column(10, 16)
        self.watch_text = ui.label("0:00.0", "pk-huge", x=0.5)
        self.watch_text.set_margin_top(40)
        page.pack_start(self.watch_text, False, False, 20)
        self.go = ui.primary("Start", None, self.watch_go)
        self.lap = ui.button("Reset", None, self.watch_lap)
        page.pack_start(ui.style(Gtk.Box(spacing=10, homogeneous=True)), False, False, 0)
        page.get_children()[-1].pack_start(self.lap, True, True, 0)
        page.get_children()[-1].pack_start(self.go, True, True, 0)
        self.lap_list = ui.column(4)
        page.pack_start(ui.scroll(self.lap_list), True, True, 0)
        return page

    def _watch(self):
        return self.watch_had + (time.monotonic() - self.watch_from if self.watch_from else 0)

    @staticmethod
    def _span(s):
        m, s = divmod(s, 60)
        h, m = divmod(int(m), 60)
        return f"{h}:{m:02}:{s:04.1f}" if h else f"{m}:{s:04.1f}"

    def watch_go(self):
        if self.watch_from:
            self.watch_had, self.watch_from = self._watch(), 0
        else:
            self.watch_from = time.monotonic()
            self._fast = GLib.timeout_add(100, self._watch_tick)
        self._watch_look()

    def watch_lap(self):
        if self.watch_from:
            self.laps.append(self._watch())
            before = self.laps[-2] if len(self.laps) > 1 else 0
            r = ui.line(ui.label(f"Lap {len(self.laps)}", "pk-sub"), ui.label(self._span(self.laps[-1] - before), "pk-name"), grow=0)
            self.lap_list.pack_start(r, False, False, 0)
            self.lap_list.reorder_child(r, 0)
            r.show_all()
        else:
            self.watch_had, self.laps = 0, []
            ui.clear(self.lap_list)
        self._watch_look()

    def _watch_look(self):
        self.go.get_child().get_children()[0].set_text("Stop" if self.watch_from else "Start")
        self.lap.get_child().get_children()[0].set_text("Lap" if self.watch_from else "Reset")
        self.watch_text.set_text(self._span(self._watch()))

    def _watch_tick(self):
        self.watch_text.set_text(self._span(self._watch()))
        return bool(self.watch_from)

    # -- the timer

    def _timer(self):
        page = ui.column(10, 16)
        self.timer_left = ui.label("", "pk-huge", x=0.5)
        self.timer_left.set_margin_top(60)
        self.timer_pick = ui.TimePick(0, 5)
        for name, w in zip(("hours", "min"), self.timer_pick.get_children()[::2]):
            w.pack_end(ui.label(name, "pk-sub", x=0.5), False, False, 0)
        self.timer_stack = Gtk.Stack()
        self.timer_stack.add_named(self.timer_pick, "pick")
        self.timer_stack.add_named(self.timer_left, "left")
        page.pack_start(self.timer_stack, False, False, 10)
        quick = Gtk.Box(spacing=6, homogeneous=True)
        for m in (1, 3, 5, 10, 30):
            quick.pack_start(ui.style(ui.button(f"{m} min", None, lambda m=m: self.timer_start(m * 60)), "pk-pick"), True, True, 0)
        page.pack_start(quick, False, False, 0)
        self.timer_b = ui.primary("Start", None, lambda: self.timer_stop() if alarms.load()["timer"] > time.time() else self.timer_start((self.timer_pick.at[0] * 60 + self.timer_pick.at[1]) * 60))
        page.pack_start(self.timer_b, False, False, 0)
        note = ui.label("It rings even when the Clock is closed.", "pk-sub", x=0.5, wrap=True)
        page.pack_start(note, False, False, 0)
        return page

    def timer_start(self, seconds):
        if seconds < 1:
            self.say("Choose how long first.")
            return
        state = alarms.load()
        state.update(timer=time.time() + seconds, timer_for=seconds)
        alarms.save(state)
        self._timer_text()

    def timer_stop(self):
        state = alarms.load()
        state["timer"] = 0
        alarms.save(state)
        self._timer_text()

    def _timer_text(self):
        left = alarms.load()["timer"] - time.time()
        on = left > 0
        if on:
            m, s = divmod(int(left + 0.999), 60)
            self.timer_left.set_text(f"{m // 60}:{m % 60:02}:{s:02}" if m >= 60 else f"{m}:{s:02}")
        self.timer_stack.set_visible_child_name("left" if on else "pick")
        self.timer_b.get_child().get_children()[0].set_text("Stop" if on else "Start")


def _two(title, sub):
    b = ui.column(1)
    b.pack_start(ui.label(title, "pk-name"), False, False, 0)
    b.pack_start(ui.label(sub, "pk-sub"), False, False, 0)
    return b


def main():
    ui.main("nexa-clock", Clock)
