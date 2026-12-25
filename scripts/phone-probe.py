#!/usr/bin/env python3
"""Run one app as on a phone and measure it (scripts/test-phone-apps.sh).

Usage: phone-probe.py MODULE OUT_DIR [PAGE...]
Every window of the app has to fit 360 units; prints PASS/FAIL lines. Pages
of Settings and tabs of a notebook are opened one after the other.
"""
import os
import runpy
import subprocess
import sys

ROOM = 360
module, out = sys.argv[1], sys.argv[2]
only = sys.argv[3:]
sys.argv = [module]

from gi.repository import GLib  # noqa: E402  (no GTK: the app picks its version)

failed = []


def tops():
    from gi.repository import Gtk
    return [w for w in Gtk.Window.list_toplevels() if w.get_mapped()]


def measure(where):
    from nexa_common import phone
    from gi.repository import Gtk
    for w in tops():
        child = w.get_child()
        if child is None or not getattr(w, "_nexa_title", None) and not isinstance(w, Gtk.Dialog):
            continue
        need = phone._min_width(child)
        ok = need <= ROOM
        print(f"{'PASS' if ok else 'FAIL'} {module} {where}: {need} of {ROOM} units", flush=True)
        if not ok:
            failed.append(where)
            os.environ["NEXA_DEBUG"] = "1"
            w._nexa_stuck = None
            phone.fit(w)
        inside = []
        cut(child, phone, Gtk, inside)
        for need, have in inside:
            print(f"FAIL {module} {where}: contents {need} wide in a page of {have}", flush=True)
            failed.append(where)
    if not tops():
        print(f"FAIL {module} {where}: no window", flush=True)
        failed.append(where)


def cut(w, phone, Gtk, out):
    """Pages that scroll up and down whose contents are wider than they are
    (a row of pills, a table, text and web pages slide sideways on purpose)."""
    if isinstance(w, Gtk.ScrolledWindow) and w.get_mapped():
        kid = w.get_child()
        inner = kid.get_child() if isinstance(kid, Gtk.Viewport) else kid
        sideways = w.get_style_context().has_class("nexa-phone-strip")
        table = isinstance(inner, (Gtk.TreeView, Gtk.IconView, Gtk.TextView)) or type(inner).__name__ in ("WebView", "View")
        have = w.get_width() if phone.GTK4 else w.get_allocated_width()
        if inner is not None and not sideways and not table and phone._min_width(inner) > have:
            out.append((phone._min_width(inner), have))
    for c in phone._children(w):
        cut(c, phone, Gtk, out)


def shot(name):
    name = "".join(c if c.isalnum() else "-" for c in name).strip("-").lower()
    subprocess.run(["grim", os.path.join(out, f"{module.split('.')[0]}{'-' + name if name else ''}.png")])


def win_first_note():
    folder = os.path.expanduser("~/.local/share/nexa-notes")
    return os.path.join(folder, sorted(os.listdir(folder))[0])


def steps():
    """The pages to open: (name, function)."""
    from gi.repository import Gtk
    win = next((w for w in tops() if getattr(w, "_nexa_title", None)), None)
    if win is None:
        return []
    # What a tap in each app leads to; dialogs that wait run from an idle, so
    # that this script goes on beside them.
    taps = {
        "nexa_files": [("Folder", lambda: win._navigate(os.path.expanduser("~/Documents"))),
                       ("Back", lambda: win._nexa_back_fn())],
        "nexa_notes": [("Note", lambda: win._on_select(None, win_first_note()) or win._show_note()),
                       ("Back", lambda: win._nexa_back_fn())],
        "nexa_music": [("Choose", lambda: GLib.idle_add(lambda: win.on_open() and False))],
        "nexa_viewer": [("Choose", lambda: GLib.idle_add(lambda: win.on_open() and False))],
        "nexa_pdf": [("Choose", lambda: GLib.idle_add(lambda: win.on_open() and False))],
        "nexa_archive": [("Choose", lambda: GLib.idle_add(lambda: win._on_open(None) and False))],
    }.get(module)
    if taps:
        return taps
    if hasattr(win, "nav_buttons") and hasattr(win, "_on_nav"):
        return [(p, lambda p=p: win._on_nav(None, p)) for p, b in win.nav_buttons.items() if not only or p in only]
    book = getattr(win, "notebook", None)
    if isinstance(book, Gtk.Notebook) and book.get_n_pages() > 1:
        return [(book.get_tab_label_text(book.get_nth_page(i)) or str(i), lambda i=i: book.set_current_page(i))
                for i in range(1, book.get_n_pages())]
    return []


def run():
    for _ in range(100):  # wait for the window
        if tops():
            break
        yield 100
    yield 1200
    measure("start")
    shot("")
    for name, fn in steps():
        fn()
        yield 700
        measure(name)
        shot(name)
    done()


def done():
    sys.stdout.flush()
    os._exit(1 if failed else 0)


def drive(gen):
    try:
        wait = next(gen)
    except StopIteration:
        return False
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc(file=sys.stdout)
        failed.append("probe")
        done()
    GLib.timeout_add(wait, drive, gen)
    return False


GLib.timeout_add(100, drive, run())
runpy.run_module(module, run_name="__main__")
