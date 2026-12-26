"""Settings on a phone (nexa_common/phone.py): which pages there are, and
the ones a PC doesn't have. A phone has no pointer, top bar, wallpaper,
layers, services to manage or second person, so those pages aren't built;
it has a home, a screen lock, a battery and an on-screen keyboard instead.
What is chosen here is read by nexa-hive (nexa_common/phoneconf.py)."""
import os
import subprocess

from nexa_common import gtk4compat  # noqa: F401  GTK 4, answering to the GTK 3 names used here
from gi.repository import GLib, Gtk

from nexa_common import accounts, bluetooth, brain, broker, persist, phone, phoneconf, sysconf, themes, wifi

from . import privileged
from .device_pages import DisplayPage, WifiPage, _Page, _bg, _combo, _label, _row, _slider, _switch
from .system_pages import _form_dialog, ask_broker

# name, icon, colour, words people search for; None starts a new group.
PHONE_PAGES = (
    ("Wi-Fi", "network-wireless-symbolic", "#2f9bff", "internet network airplane aeroplane flight mode radio"),
    ("Bluetooth", "bluetooth-active-symbolic", "#4a74ff", "headphones speaker watch pair"),
    ("Nexa Link", "phone-symbolic", "#22b59a", "share send files computer pc pair drop nearby"),
    ("VPN", "network-vpn-symbolic", "#2b9f7f", "wireguard private network tunnel"),
    None,
    ("Home screen", "view-grid-symbolic", "#ee4579", "icons size sky background wallpaper theme colours colors apps top"),
    ("Display", "video-display-symbolic", "#3d8bff", "brightness night light warm screen timeout turn off"),
    ("Sound", "audio-volume-high-symbolic", "#ff7a59", "volume speaker headphones microphone mute"),
    ("Notifications", "preferences-system-notifications-symbolic", "#ff9f43", "do not disturb quiet banner apps lock screen"),
    None,
    ("Screen lock", "system-lock-screen-symbolic", "#8a63f0", "pin password security unlock lock change code"),
    ("Battery", "battery-good-symbolic", "#45b04c", "power charge saver saving health"),
    ("Storage", "drive-harddisk-symbolic", "#5f6fd8", "space full free files trash pictures keep my files backup restore copy drive old phone"),
    ("Keyboard", "input-keyboard-symbolic", "#4aa3a8", "typing language layout keys size arabic greek cyrillic"),
    ("Date & time", "preferences-system-time-symbolic", "#e68a2e", "clock timezone time zone 24-hour 12-hour"),
    ("Default Apps", "view-app-grid-symbolic", "#5f6fd8", "open browser email with links"),
    None,
    ("Privacy", "security-high-symbolic", "#3f7fd0", "permissions apps camera microphone learning patterns"),
    ("Accessibility", "preferences-desktop-accessibility-symbolic", "#2d8fe8", "text size bigger contrast motion transparency"),
    ("Assistant", "audio-input-microphone-symbolic", "#b45cf0", "nexa ai voice claude model talk"),
    ("Updates", "software-update-available-symbolic", "#33b26b", "upgrade new version software"),
    ("About phone", "help-about-symbolic", "#7d7894", "name version memory processor information system"),
)
# What the PC calls a page (`nexa-settings power`, links between pages).
OTHER_NAMES = {"power": "Battery", "personalization": "Home screen", "appearance": "Home screen", "system": "About phone",
               "about": "About phone", "time": "Date & time", "users": "Screen lock", "lock": "Screen lock", "overview": None}


def names():
    return [p[0] for p in PHONE_PAGES if p]


def find(word):
    """The page `nexa-settings WORD` means here, or None."""
    word = word.lower()
    if word in OTHER_NAMES:
        return OTHER_NAMES[word]
    return next((n for n in names() if word in (n.lower(), n.lower().split()[0])), None)


def fill_list(window, box):
    """The front page: a search, then the pages in groups. Returns {name: button}."""
    search = Gtk.Entry()
    search.set_placeholder_text("Search settings")
    box.pack_start(search, False, False, 0)
    buttons, words, gaps = {}, {}, []
    for page in PHONE_PAGES:
        if page is None:
            gap = Gtk.Box()
            gap.set_name("nexa-gap")
            gap.set_size_request(-1, 1)
            box.pack_start(gap, False, False, 0)
            gaps.append(gap)
            continue
        name, icon, colour, extra = page
        b = phone.nav_button(name, (icon, colour))
        b.set_name("navbtn")
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.connect("clicked", window._on_nav, name)
        box.pack_start(b, False, False, 0)
        buttons[name], words[name] = b, f"{name} {extra}".lower()
    nothing = _label("No setting like that.", dim=True)
    nothing.set_visible(False)
    box.pack_start(nothing, False, False, 8)

    def filter_list(_e):
        wanted = search.get_text().lower().split()
        found = 0
        for name, b in buttons.items():
            on = all(w in words[name] for w in wanted)
            b.set_visible(on)
            found += on
        for gap in gaps:
            gap.set_visible(not wanted)
        nothing.set_visible(not found)

    def first(_e):
        name = next((n for n, b in buttons.items() if b.get_visible()), None)
        if name and search.get_text().strip():
            window._on_nav(None, name)
    phone.cells(box)
    search.connect("changed", filter_list)
    search.connect("activate", first)
    window.search = search
    return buttons


def _minutes(now, on_change):
    """How long until something happens, as a short list instead of a number."""
    choices = [1, 2, 5, 10, 15, 30, 0]
    if now not in choices:
        choices.insert(-1, now)
    return _combo([(m, "Never" if not m else f"{m} minute" + "s" * (m != 1)) for m in choices], now, lambda v: on_change(int(v)))


class _PhonePage(_Page):
    def save_idle(self, **changes):
        """Lock and screen-off times; swayidle starts again with them."""
        now = {**sysconf.read_idle(), **changes}
        try:
            sysconf.write_idle(now["lock_minutes"], now["blank_minutes"])
        except OSError as e:
            self.say(f"Couldn't save: {e}", error=True)
            return
        self.win._restart_background("swayidle", ["nexa-idle"])
        self.say("Saved.")

    def keep(self, fn, *args, **kw):
        """Save a choice; nexa-hive follows by itself."""
        try:
            fn(*args, **kw)
        except OSError as e:
            self.say(f"Couldn't save: {e}", error=True)
            return
        self.say("Saved.")


class HomeScreenPage(_PhonePage):
    title = "Home screen"

    def __init__(self, win):
        super().__init__(win)
        self.size = _combo(phoneconf.SIZES, phoneconf.icon_size(), lambda v: self.keep(phoneconf.set_icon_size, v))
        self.add(_row("Icon size", self.size))
        self.sky = _combo(phoneconf.SKIES, phoneconf.sky(), lambda v: self.keep(phoneconf.set_sky, v))
        self.add(_row("Sky", self.sky, "Behind the home and the lock screen"))
        looks = [(k, themes.look(k)["label"]) for k in themes.THEMES if k != "contrast"]
        saved = themes.load_settings()["theme"]
        if saved == "contrast":
            looks.append((saved, themes.THEMES[saved]["label"]))
        self.colours = _combo(looks, saved, self.set_theme)
        self.add(_row("Colours of apps", self.colours))
        self.add(self.status)
        self.heading("Apps at the front")
        self.add(_label("Hold an app on the home screen to keep it at the front, or to let it go back to its place.", dim=True))

    def reload(self):
        # The home may have changed it meanwhile.
        if self.size.get_active_id() != phoneconf.icon_size():
            self.size.set_active_id(phoneconf.icon_size())

    def set_theme(self, name):
        self.say("Changing…")
        _bg(lambda: themes.apply(name), lambda _r, e: self.say(f"Couldn't change it: {e}" if e else "Changed.", error=bool(e)))


class PhoneDisplayPage(DisplayPage, _PhonePage):
    """Brightness, when the screen turns off, night light. The panel's own
    size, rate and place aren't a choice on a phone."""

    def __init__(self, win):
        _Page.__init__(self, win)
        now = phoneconf.backlight()
        self.brightness = None
        if now is None:
            self.add(_row("Brightness", _label("Can't be set here", dim=True, wrap=False)))
        else:
            self.brightness = _slider(1, 100, now, self.set_brightness)
            self.add(_row("Brightness", self.brightness))
        self.blank = _minutes(sysconf.read_idle()["blank_minutes"], lambda v: self.save_idle(blank_minutes=v))
        self.add(_row("Turn the screen off after", self.blank))
        self.add(self.status)
        self._night()

    def reload(self):
        now = phoneconf.backlight()
        if self.brightness and now is not None and abs(self.brightness.get_value() - now) > 1:
            self.brightness.set_value(now)

    def set_brightness(self, v):
        _bg(lambda: broker.run("set_brightness", {"percent": max(1, round(v))}),
            lambda _r, e: e and self.say(f"Couldn't set the brightness: {e}", error=True))


PRIVATE = "/mnt/nexa-private"  # the encrypted files (power/nexa-open-private)


class ScreenLockPage(_PhonePage):
    title = "Screen lock"

    def __init__(self, win, skip_file):
        super().__init__(win)
        self.skip_file = skip_file
        pin = Gtk.Button(label="Set or change the PIN…")
        pin.set_name("actionbtn")
        pin.set_halign(Gtk.Align.START)
        pin.connect("clicked", self.change_pin)
        self.add(pin)
        now = Gtk.Button(label="Lock now")
        now.set_name("actionbtn")
        now.set_halign(Gtk.Align.START)
        now.connect("clicked", self.lock_now)
        self.add(now)
        sealed = os.path.ismount(PRIVATE)
        self.add(_label("At least 4 digits, or a password with letters. It opens the phone, and NexaOS asks for it "
                        "before big changes. There's no way back in without it, so keep it somewhere safe.", dim=True))
        if sealed:
            self.add(_label("Your files on this phone are encrypted: when it starts, nothing can read them before the PIN. "
                            "A longer PIN, or a password, is much harder to guess.", dim=True))
        self.lock = _minutes(sysconf.read_idle()["lock_minutes"], lambda v: self.save_idle(lock_minutes=v))
        self.add(_row("Lock by itself after", self.lock, "When nobody touches it"))
        self.start = _switch(not os.path.exists(skip_file), self.set_start)
        # An encrypted phone with a PIN always asks for it when it starts.
        if not (sealed and os.path.exists("/etc/nexa/login-required")):
            self.add(_row("Lock screen when the phone starts", self.start))
        self.add(self.status)
        self.add(_label("What the lock screen shows of your notifications is under Notifications.", dim=True))

    def change_pin(self, _b):
        v = _form_dialog(self.win, "New PIN", [("new", "New PIN or password", "secret"), ("again", "The same again", "secret")],
                         lambda v: accounts.check_new_account("me", v["new"], v["again"]), "Set")
        if not v:
            return

        def done(_r, error):
            if error is None:
                self.say("Your phone now opens with the new PIN. Tap Lock now to try it.")
            elif error:  # empty: cancelled
                self.say(f"Not changed: {error}", error=True)
        ask_broker(self.win, "change_password", {"new_password": v["new"]}, done, why="First enter your PIN or password of now.")

    def lock_now(self, _b):
        try:
            subprocess.Popen(["nexa-lock"])
        except OSError as e:
            self.say(f"Couldn't lock: {e}", error=True)

    def set_start(self, on):
        try:
            if on and os.path.exists(self.skip_file):
                os.remove(self.skip_file)
            elif not on:
                os.makedirs(os.path.dirname(self.skip_file), exist_ok=True)
                open(self.skip_file, "w").close()
        except OSError as e:
            self.say(f"Couldn't save: {e}", error=True)
            return
        self.say("The phone starts on the lock screen." if on else "The phone starts on the home screen: anyone can open it.")


class BatteryPage(_PhonePage):
    title = "Battery"
    WORDS = {"Charging": "charging", "Discharging": "in use", "Full": "full", "Not charging": "plugged in, not charging"}

    def __init__(self, win):
        super().__init__(win)
        self.level = _label("", wrap=True)
        self.level.set_name("wordmark")
        self.add(self.level)
        self.bar = Gtk.ProgressBar()
        self.add(self.bar)
        self.about = _label("", dim=True)
        self.add(self.about)
        self.saver = Gtk.Switch()
        self.handler = self.saver.connect("notify::active", lambda s, _p: self.set_saver(s.get_active()))
        self.add(_row("Battery saver", self.saver, "Less work in the background"))
        self.add(self.status)
        self.reload()

    def reload(self):
        b = phoneconf.battery()
        self.bar.set_visible(bool(b))
        if b:
            self.level.set_text(f"{b['percent']} %")
            self.bar.set_fraction(b["percent"] / 100)
            text = "It's " + self.WORDS.get(b["status"], b["status"].lower()) + "."
            if b["health"]:
                text += f" When full it holds {b['health']} % of what it did when new."
            if b["cycles"]:
                text += f" Charged {b['cycles']} times."
            self.about.set_text(text)
        else:
            self.level.set_text("No battery")
            self.about.set_text("This device doesn't say it has one.")
        _bg(lambda: brain.request("mode", timeout=2).get("mode"), self._mode)

    def _mode(self, mode, error):
        self.saver.set_sensitive(not error)
        self.saver.handler_block(self.handler)
        self.saver.set_active(mode == "battery-saver")
        self.saver.handler_unblock(self.handler)

    def set_saver(self, on):
        _bg(lambda: brain.request("mode", mode="battery-saver" if on else "auto"),
            lambda _r, e: self.say(f"Couldn't change it: {e}" if e else "Battery saver is " + ("on." if on else "off."), error=bool(e)))


def _size(n):
    for unit, step in (("GB", 1e9), ("MB", 1e6)):
        if n >= step * 0.95:
            return f"{n / step:.1f} {unit}"
    return f"{n / 1e3:.0f} kB"


class StoragePage(_PhonePage):
    title = "Storage"

    def __init__(self, win):
        super().__init__(win)
        self.free = _label("", wrap=True)
        self.free.set_name("wordmark")
        self.add(self.free)
        self.bar = Gtk.ProgressBar()
        self.add(self.bar)
        self.parts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(self.parts)
        files = Gtk.Button(label="Open Files")
        files.set_name("actionbtn")
        files.set_halign(Gtk.Align.START)
        files.connect("clicked", lambda _b: brain.launch("nexa-files"))
        self.add(files)
        self.add(self.status)
        self.add(_label("Backup keeps copies of your files on a USB drive, and puts them back, also on a new phone.", dim=True))
        there = GLib.find_program_in_path("backup")  # a Store app; it comes installed
        copies = Gtk.Button(label="Back up or put files back" if there else "Get Backup from the Store")
        copies.set_name("actionbtn")
        copies.set_halign(Gtk.Align.START)
        copies.connect("clicked", lambda _b: brain.launch("backup" if there else "nexa-store-app"))
        self.add(copies)
        self.loading = False
        st = persist.status()
        if st["live"]:
            win._build_persist_section(self.page, st)
        self.reload()

    def reload(self):
        if self.loading:
            return
        self.loading = True
        self.say("Counting…")
        _bg(phoneconf.storage, self._loaded)

    def _loaded(self, s, error):
        self.loading = False
        self.say(f"Couldn't look: {error}" if error else "", error=bool(error))
        if error:
            return
        self.free.set_text(f"{_size(s['free'])} free")
        self.bar.set_fraction(1 - s["free"] / s["total"] if s["total"] else 0)
        for c in self.parts.get_children():
            self.parts.remove(c)
        for name, size in s["parts"] + [("All together", s["total"])]:
            self.parts.pack_start(_row(name, _label(_size(size), dim=True, wrap=False)), False, False, 0)
        self.parts.show_all()


def _has_font(lang):
    try:
        return bool(subprocess.run(["fc-list", f":lang={lang}", "family"], capture_output=True, text=True, timeout=5).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return True


class KeyboardPage(_PhonePage):
    title = "Keyboard"

    def __init__(self, win):
        super().__init__(win)
        k = phoneconf.keyboard()
        self.size = _combo(phoneconf.KEYBOARD_SIZES, k["size"], lambda v: self.keep(phoneconf.set_keyboard, size=v))
        self.add(_row("Size of the keys", self.size))
        self.heading("Other alphabets")
        self.add(_label("Latin letters, numbers, signs and emoji are always there. The key at the bottom left of "
                        "the keyboard goes from one to the next.", dim=True))
        self.layouts = {}
        for key, name, lang in phoneconf.LAYOUTS:
            if _has_font(lang):
                self.layouts[key] = _switch(key in k["layouts"], lambda on, i=key: self.set_layout(i, on))
                self.add(_row(name, self.layouts[key]))
        self.add(self.status)
        self.heading("Try it")
        entry = Gtk.Entry()
        entry.set_name("entry")
        entry.set_placeholder_text("Type here")
        self.add(entry)
        self.add(_label("The keyboard opens when you tap where you can write. Tap beside it to put it away.", dim=True))

    def set_layout(self, key, on):
        now = set(phoneconf.keyboard()["layouts"])
        (now.add if on else now.discard)(key)
        self.keep(phoneconf.set_keyboard, layouts=[i for i, _n, _l in phoneconf.LAYOUTS if i in now])


class DateTimePage(_PhonePage):
    title = "Date & time"

    def __init__(self, win):
        super().__init__(win)
        self.clock = _switch(phoneconf.clock24(), lambda on: self.keep(phoneconf.set_clock24, on))
        self.add(_row("24-hour clock", self.clock))
        win.time_status = self.status
        self.add(win._ntp_row())
        self.add(win._manual_time_row())
        self.heading("Time zone")
        self.add(win._zone_row())
        self.add(self.status)


class AboutPhonePage(_PhonePage):
    title = "About phone"

    def __init__(self, win, info):
        super().__init__(win)
        mark = _label("NexaOS")
        mark.set_name("wordmark")
        self.add(mark)
        self.add(_label("A phone system, built from scratch."))
        self.heading("Name of this phone")
        row = Gtk.Box(spacing=10)
        self.name = Gtk.Entry(text=os.uname().nodename)
        self.name.set_name("entry")
        save = Gtk.Button(label="Save")
        save.set_name("actionbtn")
        save.connect("clicked", self.rename)
        row.pack_start(self.name, True, True, 0)
        row.pack_start(save, False, False, 0)
        self.add(row)
        self.add(_label("What other devices see: letters, digits and - only.", dim=True))
        self.add(self.status)
        for title, value in info:
            if title in ("Hostname", "Disk"):
                continue  # above, and under Storage
            v = _label(value, dim=True, xalign=1)
            v.set_justify(Gtk.Justification.RIGHT)
            self.add(_row({"Architecture": "Processor type", "Kernel": "Linux"}.get(title, title), v))

    def rename(self, _b):
        name = self.name.get_text().strip()

        def done(_r, error):
            self.say(f"Not changed: {error}" if error else "Saved. Every app has the new name after a restart.", error=bool(error))
        _bg(lambda: privileged.call("set_hostname", name=name), done)


class PhoneWifiPage(WifiPage):
    def __init__(self, win):
        super().__init__(win)
        self.radios = Radios(self)
        self.page.pack_start(self.radios, False, False, 0)
        self.page.reorder_child_after(self.radios, self.page.get_first_child())  # under the title

    def reload(self, scan=False):
        super().reload(scan)
        if hasattr(self, "radios"):
            self.radios.read()

    def _loaded(self, data, error):
        off = "Wi-Fi is off" in str(error)
        super()._loaded(data, error)
        self.scan_btn.get_parent().set_visible(not error)
        if off:
            self.current.set_text("Wi-Fi is off.")
            self.say("")
        phone.fit(self.win)  # now, not a moment after the list is seen too wide


class Radios(Gtk.Box):
    """Airplane mode and the Wi-Fi switch, above the Wi-Fi page's networks."""

    def __init__(self, page):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.page_ = page
        self.air, self.wifi = Gtk.Switch(), Gtk.Switch()
        self.ids = {self.air: self.air.connect("notify::active", lambda s, _p: self.set_air(s.get_active())),
                    self.wifi: self.wifi.connect("notify::active", lambda s, _p: self.set_wifi(s.get_active()))}
        self.pack_start(_row("Airplane mode", self.air, "Wi-Fi and Bluetooth off"), False, False, 0)
        self.pack_start(_row("Wi-Fi", self.wifi), False, False, 0)
        self.read()

    @staticmethod
    def state():
        """(Wi-Fi, Bluetooth): on, off, or None where there's no such radio."""
        out = []
        for ask in (wifi.radio, lambda: (bluetooth.adapter() or {}).get("powered")):
            try:
                out.append(ask())
            except (wifi.WifiError, bluetooth.BluetoothError):
                out.append(None)
        return tuple(out)

    def read(self):
        _bg(self.state, self.show_state)

    def show_state(self, st, error):
        w, b = st if not error else (None, None)
        there = [r for r in (w, b) if r is not None]
        for switch, on, can in ((self.air, bool(there) and not any(there), bool(there)), (self.wifi, bool(w), w is not None)):
            switch.set_sensitive(can)
            switch.handler_block(self.ids[switch])
            switch.set_active(on)
            switch.handler_unblock(self.ids[switch])

    def _do(self, work):
        def done(_r, error):
            if error:
                self.page_.say(error, error=True)
            GLib.timeout_add(1200, lambda: self.page_.reload() and False)  # iwd takes a moment
            self.read()
        _bg(work, done)

    def set_wifi(self, on):
        self._do(lambda: wifi.set_radio(on))

    def set_air(self, on):
        w, b = self.state()

        def work():
            if w is not None:
                wifi.set_radio(not on)
            if b is not None:
                bluetooth.set_powered(not on)
        self._do(work)
