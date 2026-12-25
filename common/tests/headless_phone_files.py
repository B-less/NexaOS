"""Choosing a file on a phone (nexa_common/phone_files.py), used as an app
uses GTK's chooser. Usage: headless_phone_files.py 3|4 (the GTK version);
run by scripts/test-phone-files.sh."""
import os
import subprocess
import sys
import tempfile
import time

import gi

FOUR = sys.argv[1] == "4"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if FOUR:
    from nexa_common import gtk4compat
    gtk4compat.install()
else:
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

from nexa_common import phone, phone_files  # noqa: E402
from nexa_common.titlebar import attach_titlebar  # noqa: E402

failed = 0
OUT = os.environ.get("OUT", "/tmp")
home = os.environ["HOME"] = tempfile.mkdtemp()


def check(ok, what, more=""):
    global failed
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'} GTK {sys.argv[1]}: {what}" + ("" if ok else f"  ({more})"), flush=True)


for d in ("Music/Albums", "Pictures", "Documents", "Downloads", "Music/.hidden"):
    os.makedirs(os.path.join(home, d))
for i, n in enumerate(("old.mp3", "new.MP3", "words.txt", ".secret.mp3")):
    p = os.path.join(home, "Music", n)
    open(p, "w").write("x" * 2100)
    os.utime(p, (time.time() - 9e5 + i * 1e5,) * 2)
for i in range(40):
    open(os.path.join(home, "Downloads", f"file {i}.pdf"), "w").close()
pic = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 300, 200)
pic.fill(0x46D58CFF)
pic.savev(os.path.join(home, "Pictures", "green.png"), "png", [], [])

win = Gtk.Window(title="App")
attach_titlebar(win, "App")
win.add(Gtk.Label(label="The app"))
win.show_all()
if not FOUR:
    win.present()
until = time.monotonic() + 5
while time.monotonic() < until and not (win.get_mapped() and time.monotonic() > until - 4):
    GLib.MainContext.default().iteration(False)
    time.sleep(0.01)
check(Gtk.FileChooserDialog is phone_files.Chooser and Gtk.FileChooserNative is phone_files.Native, "apps get the phone's page")

songs = Gtk.FileFilter()
songs.set_name("Songs")
songs.add_pattern("*.mp3")
pdfs = Gtk.FileFilter()
pdfs.set_name("PDF documents")
pdfs.add_mime_type("application/pdf")
check([phone_files.matches(songs, n) for n in ("a.mp3", "A.MP3", "a.txt")] == [True, True, False], "a filter by name")
check([phone_files.matches(pdfs, n) for n in ("a.pdf", "a.mp3")] == [True, False], "a filter by kind")


def names(d):
    return [r.entry[0] for r in d.list.get_children() if r.entry]


def use(d, *steps):
    """run() with steps done one after the other while it waits."""
    todo = list(steps)

    def step():
        if not todo:
            return False
        try:
            todo.pop(0)()
        except Exception as e:  # noqa: BLE001
            check(False, "a step of the test", repr(e))
            d.response(Gtk.ResponseType.CANCEL)
            return False
        return bool(todo)
    GLib.timeout_add(450, step)
    late = GLib.timeout_add_seconds(20, lambda: (check(False, "the page closes"), d.response(Gtk.ResponseType.CANCEL)) and False)
    r = d.run()
    GLib.source_remove(late)
    return r


def picture(d, name):
    need, wide = phone._min_width(d.get_child()), d.get_width() if FOUR else d.get_allocated_width()
    tall = d.get_height() if FOUR else d.get_allocated_height()
    check(need <= 360 and wide == 360, f"{name}: as wide as the phone", (need, wide))
    check(tall <= 720 - 26 - 28, f"{name}: between the status line and the Cell", tall)
    subprocess.run(["grim", f"{OUT}/files-{sys.argv[1]}-{name}.png"], check=False)


def chooser(action, ok, title, filt=None):
    d = Gtk.FileChooserDialog(title=title, transient_for=win, action=action)
    d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, ok, Gtk.ResponseType.OK)
    if filt:
        d.add_filter(filt)
    return d


A = Gtk.FileChooserAction
music = os.path.join(home, "Music")

d = chooser(A.OPEN, "Open", "Open a song", songs)
r = use(d, lambda: check(names(d) == ["Albums", "new.MP3", "old.mp3"], "starts where songs are: folders, then the newest", names(d)),
        lambda: picture(d, "one"), lambda: d.tap(d.list.get_children()[0].entry),
        lambda: check(d.folder == music + "/Albums" and d.nothing.get_visible() and d._nexa_back.get_visible(), "into an empty folder, and it says so"),
        lambda: picture(d, "empty"), lambda: d._nexa_back.emit("clicked"),
        lambda: d.list.emit("row-activated", d.list.get_children()[2]))
check(r == Gtk.ResponseType.OK and d.get_filename() == music + "/old.mp3", "a tap is the choice", (r, d.get_filename()))
d.destroy()

d = chooser(A.OPEN, "Play", "Play songs", songs)
d.set_select_multiple(True)
d.set_current_folder(music)
r = use(d, lambda: check(not d.take.get_sensitive(), "nothing marked: no Play yet"), lambda: d.tap(d.list.get_children()[1].entry),
        lambda: d.tap(d.list.get_children()[2].entry), lambda: check(d.take.get_label() == "Play (2)", "two are marked", d.take.get_label()),
        lambda: picture(d, "many"), lambda: d.tap(d.list.get_children()[1].entry), lambda: d.take.emit("clicked"))
check(r == Gtk.ResponseType.OK and d.get_filenames() == [music + "/old.mp3"], "the marked ones are taken", d.get_filenames())
d.destroy()

d = chooser(A.SAVE, "Save", "Save as")
d.set_do_overwrite_confirmation(True)
d.set_current_folder(music)
d.set_current_name("words.txt")
r = use(d, lambda: d.take.emit("clicked"), lambda: check(d.take.get_label() == "Replace “words.txt”", "asks before replacing", d.take.get_label()),
        lambda: picture(d, "save"), lambda: d.name.set_text("a/b"), lambda: check(not d.take.get_sensitive(), "no name with a slash"),
        lambda: d.name.set_text("fresh.txt"), lambda: check(d.take.get_label() == "Save", "a new name: Save again"), lambda: d.take.emit("clicked"))
check(r == Gtk.ResponseType.OK and d.get_filename() == music + "/fresh.txt", "saves under the new name", d.get_filename())
d.destroy()

d = chooser(A.SELECT_FOLDER, "Add", "Add a folder")
r = use(d, lambda: d.go(music), lambda: check(names(d) == ["Albums"], "only folders", names(d)), lambda: picture(d, "folder"), lambda: d.take.emit("clicked"))
check(r == Gtk.ResponseType.OK and d.get_filename() == music, "the folder shown is the choice", d.get_filename())
d.destroy()

d = Gtk.FileChooserNative(title="Choose a PDF", transient_for=win, action=A.OPEN)
d.add_filter(pdfs)
r = use(d, lambda: d.go(os.path.join(home, "Downloads")), lambda: check(d.find.get_visible(), "a long folder can be searched"),
        lambda: d.find.set_text("file 39"), lambda: check(names(d) == ["file 39.pdf"], "and is", names(d)), lambda: picture(d, "find"),
        lambda: d.tap(d.list.get_children()[0].entry))
check(r == Gtk.ResponseType.ACCEPT and d.get_filename().endswith("file 39.pdf"), "the native kind answers ACCEPT", r)

d = chooser(A.OPEN, "Open", "Open a picture")
d.set_current_folder(os.path.join(home, "Pictures"))
r = use(d, lambda: None, lambda: picture(d, "picture"), lambda: d.close())
check(r in (Gtk.ResponseType.DELETE_EVENT, Gtk.ResponseType.CANCEL) and d.get_filename() is None, "closing it chooses nothing", r)
print("all passed" if not failed else f"{failed} failed")
sys.stdout.flush()
os._exit(1 if failed else 0)
