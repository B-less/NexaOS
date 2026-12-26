"""A new phone's first minute (`nexa-settings --hello`): where you are, Wi-Fi,
your name, a PIN. Every step can be passed over, and all of it is in Settings
later. Started with the phone (scripts/generate-configs.sh) until DONE is
there."""
import os

from nexa_common import gtk4compat  # noqa: F401  GTK 4, answering to the GTK 3 names used here
from gi.repository import GLib, Gdk, Gtk

from nexa_common import accounts, design, phone, phoneconf, sysconf
from nexa_common.titlebar import attach_titlebar

from . import phone_pages, privileged
from .device_pages import _bg, _label, _row, _switch
from .system_pages import ask_broker
from .window import CSS, SettingsWindow

DONE = os.path.expanduser("~/.config/nexa/phone-setup-done")
MORE_CSS = b"""
.hello-title { font-size: 20pt; font-weight: 800; color: @nexa_text_strong; }
.hello-big { font-size: 34pt; font-weight: 800; color: @nexa_text_strong; }
.hello-go { min-height: 38px; border-radius: 14px; font-size: 12.5pt; font-weight: 700; }
.hello-skip { background: none; border: none; box-shadow: none; color: @nexa_muted; font-size: 11pt; }
.hello-pin { font-size: 20pt; font-weight: 700; }
"""
SHOWN = 6  # cities in the list at once


def mark_done():
    os.makedirs(os.path.dirname(DONE), exist_ok=True)
    with open(DONE, "w"):
        pass


def core(size=84):
    """The Nexa Core, as at the start of the phone."""
    area = Gtk.DrawingArea()
    area.set_size_request(size, size)
    area.set_halign(Gtk.Align.CENTER)

    def draw(w, cr):
        c = w.get_color()
        cr.set_source_rgba(c.red, c.green, c.blue, 1)
        r = size * 0.46
        cr.set_line_join(1)
        cr.set_line_width(r * 0.12)
        for i, p in enumerate(design.hex_points(size / 2, size / 2, r)):
            (cr.line_to if i else cr.move_to)(*p)
        cr.close_path()
        cr.stroke()
        cr.arc(size / 2, size / 2, r * 0.42, 0, 7)
        cr.stroke()
        cr.arc(size / 2, size / 2, r * 0.13, 0, 7)
        cr.fill()
        return False
    area.connect("draw", draw)
    return area


def city(zone):
    return zone.rsplit("/", 1)[-1].replace("_", " ")


class Hello(SettingsWindow):
    """The steps, one at a time; SettingsWindow for what its pages ask of it."""

    def __init__(self):
        Gtk.Window.__init__(self, title="Welcome")
        self.set_icon_name("nexa-settings")
        attach_titlebar(self, "Welcome")
        self.set_default_size(360, 660)
        self._build_ui()

    def _build_ui(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS + MORE_CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.device_pages = {}
        self.name = ""
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.add(self.stack)
        self.steps = [self.hello, self.place, self.wifi, self.who, self.pin, self.ready]
        self.at = -1
        self.go(0)

    # -- one step to the next

    def go(self, n):
        old, self.at = self.stack.get_visible_child(), n
        page = self.steps[n]()
        self.stack.add_named(page, f"{n}-{GLib.get_monotonic_time()}")
        page.show_all()
        self.stack.set_visible_child(page)
        if old:
            GLib.timeout_add(500, lambda: self.stack.remove(old) or False)
        phone.set_back(self, (lambda *_a: self.go(n - 1)) if 0 < n < len(self.steps) - 1 else None, "Welcome")

    def next(self, *_a):
        self.go(self.at + 1)

    def leave(self, *_a):
        try:
            mark_done()
        except OSError:
            pass  # it asks once more at the next start
        self.close()

    def step(self, title, text, body, go="Continue", then=None, skip="Not now"):
        """A page: the title, what it is for, `body`, and the way on."""
        out = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        out.set_border_width(20)
        head = _label(title)
        head.get_style_context().add_class("hello-title")
        out.pack_start(head, False, False, 0)
        out.pack_start(_label(text, dim=True), False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for w in body:
            inner.pack_start(w, False, False, 0)
        self.problem = _label("")
        self.problem.set_name("error")
        self.problem.set_no_show_all(True)
        self.problem.set_visible(False)
        inner.pack_start(self.problem, False, False, 0)
        scroll.add(inner)
        out.pack_start(scroll, True, True, 0)
        self._way_on(out, go, then or self.next, skip)
        return out

    def _way_on(self, out, go, then, skip=None, skip_to=None):
        self.go_btn = Gtk.Button(label=go)
        self.go_btn.set_name("actionbtn")
        self.go_btn.get_style_context().add_class("hello-go")
        self.go_btn.connect("clicked", then)
        out.pack_start(self.go_btn, False, False, 0)
        if skip:
            b = Gtk.Button(label=skip)
            b.get_style_context().add_class("hello-skip")
            b.connect("clicked", skip_to or self.next)
            out.pack_start(b, False, False, 0)

    def wrong(self, text):
        self.problem.set_text(text)
        self.problem.set_visible(bool(text))

    def _middle(self, big, text, go, then, skip=None, skip_to=None):
        out = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        out.set_border_width(20)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        mid.set_valign(Gtk.Align.CENTER)
        mid.pack_start(core(), False, False, 0)
        head = _label(big, xalign=0.5)
        head.get_style_context().add_class("hello-big")
        head.set_justify(Gtk.Justification.CENTER)
        line = _label(text, xalign=0.5)
        line.set_justify(Gtk.Justification.CENTER)
        mid.pack_start(head, False, False, 0)
        mid.pack_start(line, False, False, 0)
        out.pack_start(mid, True, True, 0)
        self._way_on(out, go, then, skip, skip_to)
        return out

    # -- the steps

    def hello(self):
        return self._middle("Hello", "Let's make this phone yours. It takes a minute, and you can change all of it later in Settings.",
                            "Start", self.next, "Set up later", self.leave)

    def place(self):
        self.zone = sysconf.current_zone()
        zones = sysconf.list_zones()
        self.find = Gtk.Entry()
        self.find.set_name("entry")
        self.find.set_placeholder_text("Search for a city")
        self.cities = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        def fill(*_a):
            for c in self.cities.get_children():
                self.cities.remove(c)
            want = self.find.get_text().strip().lower()
            if want:
                near = [z for z in zones if want in city(z).lower()]
                near.sort(key=lambda z: (not city(z).lower().startswith(want), city(z)))
            else:
                near = [z for z in (self.zone, "Africa/Accra", "Africa/Lagos", "Europe/London", "America/New_York", "Asia/Dubai") if z in zones]
            for z in list(dict.fromkeys(near))[:SHOWN]:
                b = Gtk.Button()
                b.set_name("rowbtn")
                line = Gtk.Box(spacing=8)
                line.pack_start(_label(city(z)), True, True, 0)
                if z == self.zone:
                    line.pack_start(Gtk.Image.new_from_icon_name("object-select-symbolic", Gtk.IconSize.MENU), False, False, 0)
                b.add(line)
                b.connect("clicked", lambda _b, z=z: choose(z))
                self.cities.pack_start(b, False, False, 0)
            if not near:
                self.cities.pack_start(_label("No city like that. Try a bigger one near you.", dim=True), False, False, 0)
            self.cities.show_all()

        def choose(z):
            self.zone = z
            self.find.set_text("")
            fill()
        self.find.connect("changed", fill)
        fill()
        self.clock = _switch(phoneconf.clock24(), phoneconf.set_clock24)
        return self.step("Where are you?", "So the time and your alarms are right.",
                         [self.find, self.cities, _row("24-hour clock", self.clock)], then=self.save_place)

    def save_place(self, _b):
        if self.zone == sysconf.current_zone() or not self.zone:
            self.next()
            return
        self.go_btn.set_sensitive(False)

        def done(_r, error):
            self.go_btn.set_sensitive(True)
            if error:
                self.wrong(f"The time zone couldn't be set: {error}")
                return
            phoneconf.set_clock24(phoneconf.clock24())  # the home looks at the clock again
            self.next()
        _bg(lambda: privileged.call("set_timezone", zone=self.zone), done)

    def wifi(self):
        self.net = phone_pages.PhoneWifiPage(self)
        return self.step("Wi-Fi", "For the browser, the weather, updates and apps.", [self.net.page])

    def who(self):
        self.entry = Gtk.Entry()
        self.entry.set_name("entry")
        self.entry.set_placeholder_text("Your name")
        self.entry.set_text(self.name)
        self.entry.connect("activate", self.save_name)
        return self.step("What's your name?", "The lock screen greets you with it. It stays on this phone.", [self.entry], then=self.save_name)

    def save_name(self, _w):
        name = " ".join(self.entry.get_text().split())
        if not name or name == self.name:
            self.next()
            return
        self.go_btn.set_sensitive(False)

        def done(_r, error):
            self.go_btn.set_sensitive(True)
            if error:
                self.wrong(f"Not saved: {error}")
                return
            self.name = name
            self.next()
        _bg(lambda: privileged.call("set_full_name", full_name=name), done)

    def pin(self):
        self.new, self.again = Gtk.Entry(), Gtk.Entry()
        for e, text in ((self.new, "New PIN"), (self.again, "The same again")):
            e.set_name("entry")
            e.set_visibility(False)
            e.set_placeholder_text(text)
            e.get_style_context().add_class("hello-pin")
            e.set_input_purpose(Gtk.InputPurpose.PIN)
        self.new.connect("activate", lambda *_a: self.again.grab_focus())
        self.again.connect("activate", self.save_pin)
        return self.step("Choose a PIN", "At least 4 digits; 6 or more are safer. It opens the phone, and there's no way in without it.",
                         [self.new, self.again], then=self.save_pin)

    def save_pin(self, _w):
        new = self.new.get_text()
        problem = accounts.check_new_account("me", new, self.again.get_text())
        if problem:
            self.wrong(problem.replace("The two passwords aren't", "The two PINs aren't").replace("password", "PIN"))
            return
        self.go_btn.set_sensitive(False)

        def done(_r, error):
            self.go_btn.set_sensitive(True)
            if error is None:
                self.new.set_text("")
                self.again.set_text("")
                self.next()
            elif error:  # empty: cancelled
                self.wrong(f"Not set: {error}")
        ask_broker(self, "change_password", {"new_password": new}, done, why="This phone already has a PIN or password. Enter that one first.")

    def ready(self):
        first = self.name.split()[0] if self.name else ""
        return self._middle(f"Hi, {first}" if first else "All set", "Your phone is ready.\nThe hexagon in the dock finds your apps. Hold it to talk to Nexa AI.",
                            "Open my phone", self.leave)
