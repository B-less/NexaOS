"""Choosing a file on a phone.

GTK's own chooser is laid out for a PC: a side list, columns and grey bars.
On a phone, phone.window() puts these two in the place of
Gtk.FileChooserDialog and Gtk.FileChooserNative, so an app opens a file the
way it always did and gets this page:

  - the usual folders in a row of pills, then what is in the folder, the
    newest file first, with small pictures of pictures;
  - a tap on a file is the choice; with set_select_multiple, taps mark files
    and the button at the bottom takes them;
  - saving asks for a name at the bottom, and twice before replacing a file.
"""
import datetime as dt
import fnmatch
import os

from . import phone  # picks the GTK version
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

MOST = 300  # rows at a time; the search finds the others
PLACES = (("Home", ""), ("Downloads", "Downloads"), ("Pictures", "Pictures"), ("Documents", "Documents"), ("Music", "Music"),
          ("Videos", "Videos"))
CLOSED = (Gtk.ResponseType.CANCEL, Gtk.ResponseType.CLOSE, Gtk.ResponseType.DELETE_EVENT)


def size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if n >= 10 or unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000


def day(t):
    d = dt.date.fromtimestamp(t)
    ago = (dt.date.today() - d).days
    return "today" if ago == 0 else "yesterday" if ago == 1 else f"{d.day} {d:%B}" + ("" if d.year == dt.date.today().year else f" {d.year}")


def matches(filt, name):
    """Does a Gtk.FileFilter (None: everything) want a file of this name?"""
    if filt is None:
        return True
    rules = filt.to_gvariant().unpack()[1]
    kind = Gio.content_type_guess(name, None)[0]
    return not rules or any(fnmatch.fnmatchcase(name.lower(), r.lower()) if how == 0 else Gio.content_type_is_a(kind, r) for how, r in rules)


def look(folder, filt=None, folders_only=False):
    """What is in a folder: (name, path, is a folder, time, size), folders by
    name and then files by age. Raises OSError."""
    dirs, files = [], []
    with os.scandir(folder) as entries:
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                st = e.stat()
                if e.is_dir():
                    dirs.append((e.name, e.path, True, st.st_mtime, 0))
                elif e.is_file() and not folders_only and matches(filt, e.name):
                    files.append((e.name, e.path, False, st.st_mtime, st.st_size))
            except OSError:  # a broken link, or gone meanwhile
                continue
    return sorted(dirs, key=lambda x: x[0].lower()) + sorted(files, key=lambda x: (-x[3], x[0].lower()))


def _label(text, name=None, **props):
    w = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, **props)
    if name:
        phone._class(w, name)
    return w


class Chooser(Gtk.Dialog):
    OK = None  # what a choice answers when the app added no button for it

    def __init__(self, title="", transient_for=None, action=Gtk.FileChooserAction.OPEN, **_other):
        super().__init__(title=title, transient_for=transient_for, modal=True)
        self.action = action
        self.many = False
        self.sure = False       # ask before replacing a file
        self.filt = None
        self.folder = None
        self.picked = []
        self.ok = ("Open", self.OK if self.OK is not None else Gtk.ResponseType.OK)
        self.home = os.path.expanduser("~")
        self.busy = False
        self.told = title or "Choose a file"
        from .titlebar import attach_titlebar
        attach_titlebar(self, self.told)
        self._build()
        self.connect("map", self._pill)

    # ---- what apps call on GTK's

    def add_button(self, label, response):
        if response not in CLOSED:
            self.ok = (label.replace("_", ""), response)
            self._button()

    def add_buttons(self, *args):
        for label, response in zip(args[::2], args[1::2]):
            self.add_button(label, response)

    def set_select_multiple(self, many):
        self.many = bool(many)
        self._button()

    def set_do_overwrite_confirmation(self, sure):
        self.sure = bool(sure)

    def add_filter(self, filt):
        if self.filt is None:
            self.set_filter(filt)

    def set_filter(self, filt):
        self.filt = filt
        if self.folder:
            self.fill()

    def set_current_folder(self, path):
        path = path.get_path() if hasattr(path, "get_path") else path
        if path and os.path.isdir(path):
            self.go(os.path.abspath(path))
            return True
        return False

    def set_current_name(self, name):
        self.name.set_text(name)

    def get_filenames(self):
        return list(self.picked)

    def get_filename(self):
        return self.picked[0] if self.picked else None

    def get_file(self):
        return Gio.File.new_for_path(self.picked[0]) if self.picked else None

    def get_uri(self):
        return self.get_file().get_uri() if self.picked else None

    def get_current_folder(self):
        return self.folder

    def run(self):
        if self.folder is None:
            self.go(self._start())
        self.show_all()
        self._button()
        self._shown()
        return super().run()

    # ---- the page

    def _build(self):
        try:
            tall = phone._screen().height
        except (AttributeError, TypeError):
            tall = 720
        # The whole page, between the status line and the Cell: GTK 3 counts
        # the title apart, and a PC's margin round windows (titlebar.py) isn't wanted.
        title = 0
        if not phone.GTK4:
            self.get_titlebar().show()  # hidden, it has no height
            title = self.get_titlebar().get_preferred_height()[1]
        self.set_default_size(phone._room(self), max(tall - 54 - title, 320))
        self._nexa_fitted = True
        box = self.get_content_area()
        box.set_border_width(0)
        box.set_spacing(0)
        self.places = Gtk.Box(spacing=2)
        self.places.set_border_width(6)
        self.tabs = {}
        for name, sub in PLACES:
            path = os.path.join(self.home, sub) if sub else self.home
            if os.path.isdir(path):
                b = Gtk.ToggleButton(label=name)
                phone._class(b, "nexa-phone-tab")
                b.connect("toggled", lambda _b, p=path: self.busy or self.go(p))
                self.tabs[path] = b
                self.places.pack_start(b, False, False, 0)
        box.pack_start(self.places, False, False, 0)
        self.strip = phone.strip(self.places)
        self.find = Gtk.Entry(placeholder_text="Find by name", margin_start=12, margin_end=12, margin_bottom=6)
        self.find.connect("changed", lambda _e: self.busy or self._rows())
        box.pack_start(self.find, False, False, 0)
        self.list = Gtk.ListBox(margin_start=8, margin_end=8)
        self.list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list.connect("row-activated", lambda _l, row: self.tap(row.entry))
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.add(self.list)
        box.pack_start(self.scroll, True, True, 0)
        self.nothing = Gtk.Label(label="", margin_start=24, margin_end=24, margin_bottom=40, justify=Gtk.Justification.CENTER)
        self.nothing.set_line_wrap(True)
        phone._class(self.nothing, "nexa-caption")
        box.pack_start(self.nothing, True, True, 0)
        foot = self.foot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        foot.set_border_width(12)
        self.name = Gtk.Entry(placeholder_text="Name")
        self.name.connect("changed", lambda _e: self._button())
        self.name.connect("activate", lambda _e: self._take())
        foot.pack_start(self.name, False, False, 0)
        self.take = Gtk.Button(label="")
        phone._class(self.take, "suggested-action")
        self.take.connect("clicked", lambda _b: self._take())
        foot.pack_start(self.take, False, False, 0)
        box.pack_start(foot, False, False, 0)
        self.replace = None

    def _start(self):
        """Where to begin when the app doesn't say: where such files are."""
        name = {"image": "Pictures", "audio": "Music", "video": "Videos"}
        if self.filt is not None:
            for how, r in self.filt.to_gvariant().unpack()[1]:
                kind = r if how else (Gio.content_type_guess(r.replace("*", "x"), None)[0] or "")
                path = os.path.join(self.home, name.get(kind.split("/")[0], "Downloads"))
                if os.path.isdir(path):
                    return path
        return self.home

    def go(self, folder):
        self.folder = folder
        if self.action != Gtk.FileChooserAction.OPEN or not self.many:
            self.picked = []
        self.busy = True
        for path, b in self.tabs.items():
            b.set_active(path == folder)
        self.find.set_text("")
        self.busy = False
        self._pill()
        up = os.path.dirname(folder)
        root = folder in self.tabs or up == folder
        phone.set_back(self, None if root else lambda: self.go(up), self.told if root else os.path.basename(folder))
        self.fill()

    def _pill(self, *_a):
        """The folder's pill in sight, once there is a page to see it on."""
        GLib.timeout_add(250, lambda: self.folder in self.tabs and phone.show_pill(self.strip, self.tabs[self.folder]))

    def fill(self):
        self.why = ""
        try:
            self.entries = look(self.folder, self.filt, self.action == Gtk.FileChooserAction.SELECT_FOLDER)
        except OSError as e:
            self.entries, self.why = [], f"This folder can't be opened: {e.strerror}."
        self._rows()
        self.scroll.get_vadjustment().set_value(0)

    def _rows(self):
        for row in list(self.list.get_children()):
            self.list.remove(row)
        want = self.find.get_text().strip().lower()
        found = [e for e in self.entries if want in e[0].lower()]
        self.small = []
        for e in found[:MOST]:
            self.list.add(self._row(e))
        if len(found) > MOST:
            self.why = ""
            more = Gtk.ListBoxRow()
            more.entry = None
            more.add(_label(f"And {len(found) - MOST} more: find them by name.", "nexa-caption"))
            self.list.add(more)
        what = "folders" if self.action == Gtk.FileChooserAction.SELECT_FOLDER else (self.filt.get_name() if self.filt else "") or "files"
        self.nothing.set_text(self.why or (f"Nothing here is called “{want}”." if want else f"Nothing to choose in this folder.\nLooking for: {what}."))
        self.list.show_all()
        self._shown()
        self._button()
        if self.small:
            GLib.idle_add(self._picture, self.small, priority=GLib.PRIORITY_LOW)

    def _row(self, e):
        name, path, folder, when, n = e
        kind = "" if folder else Gio.content_type_guess(name, None)[0].split("/")[0]
        icon = Gtk.Image.new_from_icon_name(
            "folder-symbolic" if folder else {"image": "image-x-generic-symbolic", "audio": "audio-x-generic-symbolic",
                                              "video": "video-x-generic-symbolic"}.get(kind, "text-x-generic-symbolic"), Gtk.IconSize.LARGE_TOOLBAR)
        icon.set_pixel_size(26)
        icon.set_size_request(46, 46)
        if kind == "image" and n < 30_000_000:
            self.small.append((icon, path))
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        words.pack_start(_label(name), False, False, 0)
        if not folder:
            words.pack_start(_label(f"{size(n)}, {day(when)}", "nexa-caption"), False, False, 0)
        line = Gtk.Box(spacing=12)
        line.pack_start(icon, False, False, 0)
        line.pack_start(words, True, True, 0)
        sign = Gtk.Image.new_from_icon_name("go-next-symbolic" if folder else "object-select-symbolic", Gtk.IconSize.BUTTON)
        sign.set_opacity(0.5 if folder else float(path in self.picked))
        line.pack_start(sign, False, False, 6)
        row = Gtk.ListBoxRow()
        row.entry, row.sign = e, sign
        row.add(line)
        return row

    def _picture(self, small):
        """One small picture at a time, while nothing else happens."""
        if small is not self.small or not small:
            return False
        icon, path = small.pop(0)
        try:
            k = icon.get_scale_factor()
            pic = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 44 * k, 44 * k, True)
            if phone.GTK4:
                icon.set_from_paintable(Gdk.Texture.new_for_pixbuf(pic))
                icon.set_pixel_size(44)
            else:
                icon.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pic, k, None))
        except GLib.Error:
            pass  # not a picture after all: its icon stays
        return bool(small)

    def _shown(self):
        some = bool(self.entries)
        self.find.set_visible(len(self.entries) > 12)
        any_row = bool(self.list.get_children())
        self.scroll.set_visible(any_row)
        self.nothing.set_visible(not any_row)
        save = self.action == Gtk.FileChooserAction.SAVE
        self.name.set_visible(save)
        self.foot.set_visible(save or self.many or self.action == Gtk.FileChooserAction.SELECT_FOLDER)
        return some

    def _button(self):
        label, on = self.ok[0], True
        if self.action == Gtk.FileChooserAction.SAVE:
            path = self._target()
            on = path is not None
            if path != self.replace:
                self.replace = None
            elif path:
                label = f"Replace “{os.path.basename(path)}”"
        elif self.action == Gtk.FileChooserAction.SELECT_FOLDER:
            label = f"{label} “{os.path.basename(self.folder or '') or '/'}”"
        elif self.many:
            on = bool(self.picked)
            label += f" ({len(self.picked)})" if self.picked else ""
        self.take.set_label(label)
        self.take.set_sensitive(on)

    # ---- choosing

    def _target(self):
        name = self.name.get_text().strip()
        if not name or "/" in name or name in (".", "..") or not self.folder:
            return None
        return os.path.join(self.folder, name)

    def tap(self, e):
        if e is None:
            return
        name, path, folder = e[:3]
        if folder:
            self.go(path)
        elif self.action == Gtk.FileChooserAction.SAVE:
            self.name.set_text(name)
        elif self.many:
            self.picked.remove(path) if path in self.picked else self.picked.append(path)
            for row in self.list.get_children():
                if row.entry and row.entry[1] == path:
                    row.sign.set_opacity(float(path in self.picked))
            self._button()
        else:
            self.picked = [path]
            self.response(self.ok[1])

    def _take(self):
        if self.action == Gtk.FileChooserAction.SAVE:
            path = self._target()
            if path is None:
                return
            if self.sure and os.path.lexists(path) and self.replace != path:
                self.replace = path
                self._button()
                return
            self.picked = [path]
        elif self.action == Gtk.FileChooserAction.SELECT_FOLDER:
            self.picked = [self.folder]
        if self.picked:
            self.response(self.ok[1])


class Native(Chooser):
    """Gtk.FileChooserNative: it answers ACCEPT and is gone after run()."""
    OK = Gtk.ResponseType.ACCEPT

    def run(self):
        answer = super().run()
        self.destroy()
        return answer


def install():
    Gtk.FileChooserDialog = Chooser
    Gtk.FileChooserNative = Native
