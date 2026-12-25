"""Nexa Calendar: a month, the day under it, and events that remind you."""
import calendar
import datetime as dt

from gi.repository import GLib, Gtk

from nexa_pocket import data, people, ui


def month_grid(year, month):
    """The weeks of a month from Monday, with the days around it."""
    return calendar.Calendar(0).monthdatescalendar(year, month)


class Calendar(ui.Window):
    def __init__(self):
        super().__init__("Calendar", "nexa-calendar")
        today = dt.date.today()
        self.day, self.month, self.today = today, today.replace(day=1), today
        page = ui.column(4)
        page.set_border_width(8)
        head = Gtk.Box(spacing=2)
        self.name = ui.label("", "pk-name")
        self.name.set_margin_start(8)
        head.pack_start(self.name, True, True, 0)
        head.pack_start(ui.button("Today", None, self.now, "pk-flat"), False, False, 0)
        head.pack_start(ui.button("", "go-previous-symbolic", lambda: self.turn(-1), "pk-flat", tip="Month before"), False, False, 0)
        head.pack_start(ui.button("", "go-next-symbolic", lambda: self.turn(1), "pk-flat", tip="Next month"), False, False, 0)
        page.pack_start(head, False, False, 0)
        self.grid = Gtk.Grid(column_homogeneous=True)
        page.pack_start(self.grid, False, False, 0)
        # A finger that slides along the month turns the page.
        swipe = Gtk.GestureSwipe.new(self.grid)
        swipe.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        swipe.connect("swipe", lambda _g, vx, vy: self.turn(-1 if vx > 0 else 1) if abs(vx) > 400 and abs(vx) > abs(vy) * 2 else None)
        self._swipe = swipe
        self.list = ui.column(6, 6)
        page.pack_start(ui.scroll(self.list), True, True, 0)
        b = ui.primary("New event", "list-add-symbolic", self.edit)
        b.set_halign(Gtk.Align.CENTER)
        page.pack_end(b, False, False, 6)
        self.home(page)
        self.fill()
        self._seen = data.version()
        self.every(5, self._look)

    def _look(self):
        v = data.version()
        if v != self._seen or dt.date.today() != self.today:
            self._seen, self.today = v, dt.date.today()
            self.fill()
        return True

    def open(self, args):
        try:
            self.go(data.parse_day(args[0]))
        except ValueError:
            pass

    def go(self, day):
        self.day, self.month = day, day.replace(day=1)
        self.fill()

    def now(self):
        self.go(dt.date.today())

    def turn(self, by):
        n = self.month.year * 12 + self.month.month - 1 + by
        if not 12 <= n < 9999 * 12:
            return
        self.month = dt.date(n // 12, n % 12 + 1, 1)
        self.day = self.today if self.today.replace(day=1) == self.month else self.month
        self.fill()

    def fill(self):
        self.name.set_text(f"{self.month:%B %Y}")
        ui.clear(self.grid)
        weeks = month_grid(self.month.year, self.month.month)
        has = data.events_between(weeks[0][0], weeks[-1][-1])
        for i, n in enumerate(("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")):
            self.grid.attach(ui.label(n, "pk-sub", x=0.5), i, 0, 1, 1)
        for y, week in enumerate(weeks):
            for x, d in enumerate(week):
                b = Gtk.Button()
                inner = ui.column(0)
                inner.set_valign(Gtk.Align.CENTER)
                inner.pack_start(Gtk.Label(label=str(d.day)), False, False, 0)
                dots = Gtk.Label(label="•" * min(3, len(has.get(d, []))) or " ")
                ui.style(dots, "pk-dots")
                inner.pack_start(dots, False, False, 0)
                b.add(inner)
                b.get_accessible().set_name(f"{d.day} {d:%B}" + (f", {len(has[d])} events" if d in has else ""))
                ui.style(b, "pk-day", *(["other"] if d.month != self.month.month else []), *(["today"] if d == self.today else []), *(["picked"] if d == self.day else []))
                b.connect("clicked", lambda _b, d=d: self.go(d))
                self.grid.attach(b, x, y + 1, 1, 1)
        self.grid.show_all()
        ui.clear(self.list)
        self.list.pack_start(ui.section("Today" if self.day == self.today else f"{self.day:%A}, {self.day.day} {self.day:%B}"), False, False, 0)
        found = data.events_between(self.day, self.day).get(self.day, [])
        for e in found:
            at = e["start"] or "All day"
            if e["start"] and e["minutes"]:
                at += f" to {(dt.datetime.combine(self.day, dt.time.fromisoformat(e['start'])) + dt.timedelta(minutes=e['minutes'])):%H:%M}"
            sub = at + (f", {e['place']}" if e["place"] else "")
            icon = ui.hexagon(None, "avatar-default-symbolic" if e.get("contact") else "x-office-calendar-symbolic", 40, ui.colour(e["title"]))
            do = (lambda c=e["contact"]: people.show(self, c, self.fill)) if e.get("contact") else (lambda e=e: self.edit(e))
            self.list.pack_start(ui.row(e["title"], sub, icon, do=do), False, False, 0)
        if not found:
            t = ui.label("Nothing on this day.", "pk-sub", x=0.5)
            t.set_margin_top(14)
            self.list.pack_start(t, False, False, 0)
        self.list.show_all()

    def edit(self, e=None):
        page = ui.column(4, 14)
        e = e or {}
        title = ui.entry(e.get("title", ""), "What is it?", name="Title")
        page.pack_start(ui.section("Title"), False, False, 0)
        page.pack_start(title, False, False, 0)
        first = data.parse_day(e["day"]) if e else self.day
        page.pack_start(ui.section("Day"), False, False, 0)
        day = ui.entry(f"{first:%d/%m/%Y}", "24/05/2027", name="Day")
        page.pack_start(day, False, False, 0)
        whole = Gtk.Switch(active=bool(e) and not e["start"], valign=Gtk.Align.CENTER)
        whole.get_accessible().set_name("All day")
        w = ui.line(ui.label("All day", "pk-name"), whole, grow=0)
        w.set_margin_top(10)
        w.set_margin_start(12)
        page.pack_start(w, False, False, 0)
        h, m = (int(x) for x in e["start"].split(":")) if e.get("start") else (9, 0)
        pick = ui.TimePick(h, m)
        long = ui.choice(((15, "15 minutes"), (30, "30 minutes"), (60, "1 hour"), (90, "1½ hours"), (120, "2 hours"), (180, "3 hours"), (480, "8 hours")), e.get("minutes", 60))
        timed = Gtk.Revealer(reveal_child=not whole.get_active())
        t = ui.column(4)
        t.pack_start(pick, False, False, 0)
        t.pack_start(ui.section("How long"), False, False, 0)
        t.pack_start(long, False, False, 0)
        timed.add(t)
        page.pack_start(timed, False, False, 0)
        whole.connect("notify::active", lambda s, _p: timed.set_reveal_child(not s.get_active()))
        repeat = ui.choice(data.REPEATS, e.get("repeat", ""))
        alert = ui.choice(data.ALERTS, e.get("alert", 10))
        place, note = ui.entry(e.get("place", ""), "", name="Place"), ui.entry(e.get("note", ""), "", name="Note")
        for name, w in (("Repeat", repeat), ("Remind me", alert), ("Place", place), ("Note", note)):
            page.pack_start(ui.section(name), False, False, 0)
            page.pack_start(w, False, False, 0)

        def save():
            try:
                data.save_event({"id": e.get("id"), "title": title.get_text(), "day": day.get_text(), "start": "" if whole.get_active() else pick.text(),
                                 "minutes": 0 if whole.get_active() else long.value(), "repeat": repeat.value(), "alert": alert.value(),
                                 "place": place.get_text(), "note": note.get_text()})
                at = data.parse_day(day.get_text())
            except ValueError as err:
                self.say(err)
                return
            self.back()
            self.go(at)

        def delete():
            if not e["repeat"] or self.sure("Delete this event on every day it repeats?", "Delete"):
                data.delete_event(e["id"])
                self.back()
                self.fill()
        b = ui.primary("Save", "emblem-ok-symbolic", save)
        b.set_margin_top(12)
        page.pack_start(b, False, False, 0)
        if e.get("id"):
            page.pack_start(ui.button("Delete", "edit-delete-symbolic", delete, "destructive-action"), False, False, 6)
        self.show_page(ui.scroll(page), "Event" if e else "New event")
        if not e:
            title.grab_focus()


def main():
    ui.main("nexa-calendar", Calendar)
