"""An app with a second page and a dialog, for the test of going back:
    python3 backapp.py APP_ID 3|4   (GTK 3, or GTK 4 as Settings)
Reads /tmp/backapp.do (page, dialog); what it shows goes to /tmp/backapp.json."""
import json
import os
import sys

from gi.repository import GLib
GLib.set_prgname(sys.argv[1])  # the Wayland app_id
import gi
if sys.argv[2] == "4":
    from nexa_common import gtk4compat  # noqa: F401
else:
    gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from nexa_common import phone
from nexa_common.titlebar import attach_titlebar

win = Gtk.Window(title="Pages")
attach_titlebar(win, "Pages")
root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
taps = [0]
first, second = Gtk.Button(label="First page"), Gtk.Label(label="Second page")
first.connect("clicked", lambda _b: taps.__setitem__(0, taps[0] + 1))
root.pack_start(first, True, True, 0)
root.pack_start(second, True, True, 0)
win.add(root)
show_list, show_page = phone.list_first(win, root, first, second)
win.connect("destroy", lambda *_a: os._exit(0))
win.show_all()
show_list()
dialog = [None]


def ask():
    dialog[0] = d = Gtk.Dialog(title="Sure?", transient_for=win, modal=True)
    d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Yes", Gtk.ResponseType.OK)
    d.show_all()
    d.run()
    dialog[0] = None
    d.destroy()


def look():
    with open("/tmp/backapp.tmp", "w") as f:
        json.dump({"page": bool(win._nexa_back_fn), "dialog": bool(dialog[0]), "taps": taps[0]}, f)
    os.rename("/tmp/backapp.tmp", "/tmp/backapp.json")
    try:
        do = open("/tmp/backapp.do").read().strip()
        os.remove("/tmp/backapp.do")
    except OSError:
        return True
    if do == "dialog":
        GLib.idle_add(lambda: ask() and False)
    else:
        show_page("Second")
    return True


GLib.timeout_add(100, look)
Gtk.main()
