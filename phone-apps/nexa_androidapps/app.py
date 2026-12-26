"""Android Apps: Android inside NexaOS (Waydroid), for apps that only exist
there. Downloads it when asked, opens it, turns it off, removes it. The work
is nexa-android's (Rust), asked for through the system broker."""
import json
import os
import subprocess
import threading
import time

from gi.repository import Gdk, GLib, Gtk

from nexa_common import askpass, broker
from nexa_pocket import ui

GREEN = (0.45, 0.68, 0.25)
HELPER = os.environ.get("NEXA_ANDROID", "nexa-android")
KINDS = ((True, "With the Play Store", "Needs a Google account. 1.5 GB to download.", "folder-download-symbolic", (0.38, 0.35, 0.88)),
         (False, "Without Google", "More private. You add apps from files. 1.1 GB to download.", "system-lock-screen-symbolic", (0.15, 0.62, 0.42)))
# What nexa-android says it is doing, in the owner's words.
DOING = {"looking": "Looking for the newest Android", "checking": "Checking that it arrived whole", "unpacking": "Unpacking Android",
         "setting-up": "Setting Android up"}


CSS = """
.pk-card button.pk-row.aa-flush { padding: 6px 0; }
button.aa-kind { background: none; background-color: alpha(@nexa_text_strong, 0.07); border: 2px solid transparent; box-shadow: none; border-radius: 26px; padding: 12px 14px; }
button.aa-kind:checked { border-color: @nexa_accent; background-color: alpha(@nexa_text_strong, 0.07); }
"""


def size(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{round(n / 1e6)} MB"


def left(seconds):
    if seconds < 60:
        return "less than a minute left"
    m = round(seconds / 60)
    if m < 90:
        return f"about {m} minute{'s' * (m != 1)} left"
    h = round(m / 60)
    return f"about {h} hours left"


def status():
    try:
        out = subprocess.run([HELPER, "status"], capture_output=True, text=True, timeout=30).stdout
        v = json.loads(out)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"unable": "Android support isn't part of this NexaOS."}


def showing():
    """Is Android's own window there (not only one of its apps')?"""
    try:
        out = subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return '"app_id": "waydroid"' in out.lower()


def forward():
    """Android's window in front: it may have been open behind others."""
    user_command("swaymsg", '[app_id="(?i)^waydroid$"] focus')


def user_command(*args):
    """A program of the owner's that goes on when this window closes."""
    return subprocess.Popen(list(args), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


class AndroidApps(ui.Window):
    def __init__(self):
        super().__init__("Android Apps", "nexa-androidapps")
        css = Gtk.CssProvider()
        css.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 5)
        self.v, self.page_now, self.google, self.busy = None, None, True, False
        self.since, self.starting, self.program, self.trouble = None, 0, None, None
        self.box = ui.column(0)
        self.home(self.box)
        self.connect("destroy", lambda _w: setattr(self, "v", None))
        self.look(first=True)
        self.every(1.5, self.look)

    # -- what there is

    def look(self, first=False):
        """Ask nexa-android, off to the side, and show what it says."""
        if self.busy:
            return
        self.busy = True

        def work():
            v = status()
            up = bool(self.starting) and showing()
            GLib.idle_add(self.told, v, up, first)
        threading.Thread(target=work, daemon=True).start()

    def told(self, v, up, first=False):
        self.busy = False
        self.v = v
        job = v.get("work") or {}
        if self.starting and (up or time.monotonic() - self.starting > 900):
            self.starting = 0
            if up:
                forward()
        # Waydroid's program goes on for as long as Android is there. Ended
        # with nothing to show: Android couldn't start, and never will by waiting.
        if self.starting and self.program and self.program.poll() is not None and not v.get("running"):
            self.starting, self.program = 0, None
            self.trouble = "Android didn't start. Try again, or restart NexaOS if it keeps happening."
        if job.get("running"):
            self.working(job)
        elif v.get("installed"):
            # Tapped on the home screen: Android is what was wanted.
            if first and not v.get("unable"):
                self.launch()
            self.page("starting" if self.starting else ("ready", v.get("running"), v.get("size"), self.trouble))
        elif v.get("unable"):
            self.page("unable")
        else:
            # Something went wrong while this window watched, or before.
            self.page(("choose", job.get("message") if job.get("state") == "failed" else None))
        return False

    def page(self, what):
        """Build a page, unless it is the one there."""
        if what == self.page_now:
            return
        self.page_now = what
        ui.clear(self.box)
        name, *more = what if isinstance(what, tuple) else (what,)
        self.box.pack_start(getattr(self, f"page_{name}")(*more), True, True, 0)
        self.box.show_all()

    # -- pages

    def page_unable(self):
        return ui.empty("nexa-android-symbolic", "Android can't run here", self.v["unable"])

    def top(self, title, pixels=84):
        b = ui.column(10)
        b.pack_start(ui.face(None, "nexa-android-symbolic", pixels, GREEN), False, False, 0)
        t = ui.label(title, "pk-name", x=0.5, wrap=True)
        t.set_justify(Gtk.Justification.CENTER)
        b.pack_start(t, False, False, 0)
        return b

    def page_choose(self, failed=None):
        page = ui.column(12, 12)
        page.pack_start(self.top("Use Android apps beside your Nexa apps"), False, False, 0)
        if failed:
            page.pack_start(ui.label(failed, "pk-crit", wrap=True, x=0.5), False, False, 0)
        self.kinds = {}
        group = None
        for google, title, text, icon, rgb in KINDS:
            b = Gtk.RadioButton.new_from_widget(group)
            group = group or b
            b.set_mode(False)
            texts = ui.column(2)
            texts.pack_start(ui.label(title, "pk-name", wrap=True), False, False, 0)
            texts.pack_start(ui.label(text, "pk-sub", wrap=True), False, False, 0)
            b.add(ui.line(ui.face(None, icon, 40, rgb), texts, spacing=12, grow=1))
            b.get_accessible().set_name(title)
            b.set_active(google == self.google)
            b.connect("toggled", lambda b, g=google: b.get_active() and setattr(self, "google", g))
            self.kinds[google] = b
            page.pack_start(ui.style(b, "aa-kind"), False, False, 0)
        page.pack_start(ui.label("Android can't see your files, contacts or messages. Some apps, such as banking apps and WhatsApp, may refuse to work.",
                                 "pk-sub", wrap=True), False, False, 0)
        page.pack_start(ui.primary("Download", None, self.download), False, False, 4)
        return ui.scroll(page)

    def page_working(self):
        page = ui.column(12, 24)
        page.set_valign(Gtk.Align.CENTER)
        page.pack_start(self.top("Getting Android", 110), False, False, 0)
        self.how = ui.label("", "pk-sub", x=0.5, wrap=True)
        self.bar = Gtk.ProgressBar()
        page.pack_start(self.how, False, False, 0)
        page.pack_start(self.bar, False, False, 0)
        note = ui.label("You can leave this page. If the internet stops, the download goes on later from where it was.", "pk-sub", x=0.5, wrap=True)
        note.set_justify(Gtk.Justification.CENTER)
        page.pack_start(note, False, False, 6)
        page.pack_start(ui.button("Pause", None, self.pause), False, False, 6)
        return page

    def working(self, job):
        self.page("working")
        done, total = job.get("done") or 0, job.get("total") or 0
        if job.get("state") == "downloading" and total:
            now = time.monotonic()
            if not self.since or done < self.since[1]:
                self.since = (now, done)
            text, (t0, d0) = f"{size(done)} of {size(total)}", self.since
            if now - t0 > 8 and done > d0:
                text += " · " + left((total - done) * (now - t0) / (done - d0))
            self.how.set_text(text)
        else:
            self.how.set_text(DOING.get(job.get("state"), "Working"))
        if total:
            self.bar.set_fraction(min(1.0, done / total))
        else:
            self.bar.pulse()

    def page_starting(self):
        page = ui.column(12, 24)
        page.set_valign(Gtk.Align.CENTER)
        page.pack_start(self.top("Starting Android", 110), False, False, 0)
        spin = Gtk.Spinner()
        spin.set_size_request(28, 28)
        spin.start()
        page.pack_start(spin, False, False, 0)
        note = ui.label("The first time takes a few minutes.", "pk-sub", x=0.5, wrap=True)
        page.pack_start(note, False, False, 0)
        return page

    def page_ready(self, on, taken, trouble=None):
        page = ui.column(12, 12)
        page.pack_start(self.top("Android with the Play Store" if self.v.get("google") else "Android without Google"), False, False, 0)
        if trouble:
            t = ui.label(trouble, "pk-crit", x=0.5, wrap=True)
            t.set_justify(Gtk.Justification.CENTER)
            page.pack_start(t, False, False, 0)
        page.pack_start(ui.primary("Open Android", None, self.launch), False, False, 0)
        card = ui.style(ui.column(0), "pk-card")
        self.on = Gtk.Switch(active=bool(on), valign=Gtk.Align.CENTER)
        self.on.get_accessible().set_name("Android")
        self.on.connect("notify::active", lambda s, _p: self.launch() if s.get_active() else self.off())
        card.pack_start(ui.line(ui.face(None, "nexa-android-symbolic", 34, GREEN), ui.label("Android is on" if on else "Android is off", "pk-name"), self.on, spacing=12, grow=1), False, False, 6)
        page.pack_start(card, False, False, 0)
        page.pack_start(ui.section("Space"), False, False, 0)
        card = ui.style(ui.column(0), "pk-card")
        if taken:
            card.pack_start(ui.line(ui.face(None, "drive-harddisk-symbolic", 34, (0.37, 0.44, 0.85)), ui.label("Android itself", "pk-name"),
                                    ui.label(size(taken), "pk-sub"), spacing=12, grow=1), False, False, 6)
        card.pack_start(ui.style(ui.row("Remove Android…", "", ui.face(None, "user-trash-symbolic", 34, (0.78, 0.25, 0.30)), do=self.ask_remove), "aa-flush"), False, False, 0)
        page.pack_start(card, False, False, 0)
        page.pack_start(ui.label("Android rests while none of its apps is open, to save power. Messages for them come when you open one." if on else
                                 "It starts again when you open an Android app. Until then, they get no messages.", "pk-sub", wrap=True), False, False, 0)
        return ui.scroll(page)

    # -- doing

    def ask(self, action, args, then=None):
        """Something of the broker's, off to the side: it may ask for the password."""
        def password(what, error):
            return askpass.ask(f"{what or 'This'} needs your password.", self)(error is not None)

        def work():
            try:
                said = broker.run(action, args, password)
            except broker.BrokerError as e:
                GLib.idle_add(self.refused, str(e))
                return
            if then:
                GLib.idle_add(lambda: then(said) and False)
        threading.Thread(target=work, daemon=True).start()

    def refused(self, why):
        self.starting = 0
        if why != "cancelled":
            self.say(why, 6)
        self.page_now = None    # a switch may show what didn't happen
        self.look()
        return False

    def download(self):
        self.since = None
        self.ask("android_install", {"google": self.google}, lambda _s: self.look())

    def pause(self):
        self.ask("android_cancel", {}, lambda _s: self.look())

    def launch(self):
        if self.starting:
            return
        self.starting, self.program, self.trouble = time.monotonic(), None, None
        self.page("starting")

        def show(_said):
            self.program = user_command("waydroid", "show-full-ui")
        self.ask("android_start", {}, show)

    def end_session(self, then):
        """The owner's half of Android first: its windows and its sound."""
        self.starting = 0

        def work():
            try:
                subprocess.run(["waydroid", "session", "stop"], capture_output=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                pass
            GLib.idle_add(lambda: then() and False)
        threading.Thread(target=work, daemon=True).start()

    def off(self):
        self.end_session(lambda: self.ask("android_stop", {}, lambda _s: self.look()))

    def ask_remove(self):
        page = ui.column(12, 20)
        page.set_valign(Gtk.Align.CENTER)
        page.pack_start(ui.face(None, "user-trash-symbolic", 84, (0.78, 0.25, 0.30)), False, False, 0)
        page.pack_start(ui.label("Remove Android?", "pk-name", x=0.5), False, False, 0)
        t = ui.label("This deletes Android, every app in it, and everything those apps saved on this device. It can't be undone.", "pk-sub", x=0.5, wrap=True)
        t.set_justify(Gtk.Justification.CENTER)
        page.pack_start(t, False, False, 0)
        page.pack_start(ui.button("Remove", None, self.remove_all, "destructive-action"), False, False, 0)
        page.pack_start(ui.button("Keep it", None, self.back), False, False, 0)
        self.show_page(page, "Remove Android")

    def remove_all(self):
        self.back()

        def gone(_s):
            self.say("Android is gone.")
            self.look()
        self.end_session(lambda: self.ask("android_remove", {}, gone))


def main():
    ui.main("nexa-androidapps", AndroidApps)
