"""An app with text fields for the keyboard's test, made as NexaOS's apps are:
    python3 fieldapp.py APP_ID 3|4   (GTK 3, or GTK 4 as Settings)
Fields: one at the top, one far down (it has to slide into view above the
keyboard), a password in a dialog. What happens goes to /tmp/fieldapp.json."""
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

win = Gtk.Window(title="Fields")
attach_titlebar(win, "Fields")
stack = Gtk.Stack()
page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
top, low = Gtk.Entry(), Gtk.Entry()
page.pack_start(top, False, False, 0)
gap = Gtk.Label(label="Words to tap beside the fields")
gap.set_size_request(-1, 440)
page.pack_start(gap, False, False, 0)
page.pack_start(low, False, False, 0)
end = Gtk.Label(label="The end")
end.set_size_request(-1, 200)
page.pack_start(end, False, False, 0)
scroll = Gtk.ScrolledWindow()
scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
scroll.add(page)
stack.add_named(scroll, "fields")
stack.add_named(Gtk.Label(label="Another page"), "other")
win.add(stack)
win.connect("destroy", lambda *_a: os._exit(0))
win.show_all()
secret = {"w": None}


def ask():
    d = Gtk.Dialog(title="New PIN", transient_for=win, modal=True)
    d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Set", Gtk.ResponseType.OK)
    for i in range(2):
        e = Gtk.Entry()
        e.set_visibility(False)
        d.get_content_area().pack_start(e, False, False, 6)
        secret["w"] = secret["w"] if i else e
    d.show_all()
    d.run()
    secret["w"] = None
    d.destroy()


def middle(w):
    at = w.translate_coordinates(win, 0, 0)[-2:] if w.get_mapped() else (0, -99)
    high = w.get_height() if phone.GTK4 else w.get_allocated_height()
    return at[1] + high / 2


def look():
    got = {"top": top.get_text(), "low": low.get_text(), "secret": secret["w"].get_text() if secret["w"] else None,
           "top_y": middle(top), "low_y": middle(low), "high": win.get_height() if phone.GTK4 else win.get_allocated_height()}
    with open("/tmp/fieldapp.tmp", "w") as f:
        json.dump(got, f)
    os.rename("/tmp/fieldapp.tmp", "/tmp/fieldapp.json")
    try:
        do = open("/tmp/fieldapp.do").read().strip()
        os.remove("/tmp/fieldapp.do")
    except OSError:
        return True
    if do == "dialog":
        GLib.idle_add(lambda: ask() and False)
    elif do == "low":
        low.grab_focus()
    elif do in ("other", "fields"):
        stack.set_visible_child_name(do)
    return True


GLib.timeout_add(100, look)
Gtk.main()
