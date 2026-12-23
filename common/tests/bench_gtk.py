"""The same Settings-like window in GTK 3 and GTK 4, timed (scripts/bench-gtk4.sh).

python3 bench_gtk.py 3|4 OUT.json

Measures, in one run:
- start: from the process starting to the first frame on screen (imports,
  building the window, the first paint), in ms;
- memory: the process's own memory (private RSS) once it has settled, in MB;
- pages: page changes with a 300 ms slide (Gtk.Stack), 6 of them: the time
  between frames during the slides (median, 95th percentile, longest) and
  how many frames took longer than 1/30 s;
- scroll: a 240-row list scrolled top to bottom and back, frame by frame,
  the same frame times.

Frame times come from the window's frame clock (after each paint), the way
GTK itself paces drawing.
"""

import json
import os
import statistics
import sys
import time

T0 = time.monotonic()
GTK = sys.argv[1]
OUT = sys.argv[2]

import gi  # noqa: E402

gi.require_version("Gtk", GTK + ".0")
from gi.repository import GLib, Gtk  # noqa: E402

CSS = b"""
.side row { padding: 8px 12px; }
.card { background: alpha(#ffffff, 0.06); border-radius: 12px; padding: 12px; }
.title { font-size: 22px; font-weight: 700; }
"""


def box(orient, spacing=0):
    return Gtk.Box(orientation=orient, spacing=spacing)


def add(parent, child):
    if GTK == "4":
        parent.append(child)
    else:
        parent.pack_start(child, False, False, 0)


def add_fill(parent, child):
    if GTK == "4":
        child.set_hexpand(True)
        child.set_vexpand(True)
        parent.append(child)
    else:
        parent.pack_start(child, True, True, 0)


def css_class(w, name):
    if GTK == "4":
        w.add_css_class(name)
    else:
        w.get_style_context().add_class(name)


def page(n):
    """One page of settings: a title, rows of switches, sliders and fields."""
    p = box(Gtk.Orientation.VERTICAL, 10)
    for m in ("top", "bottom", "start", "end"):
        getattr(p, "set_margin_" + m)(18)
    t = Gtk.Label(label=f"Settings page {n}")
    t.set_xalign(0)
    css_class(t, "title")
    add(p, t)
    for i in range(10):
        row = box(Gtk.Orientation.HORIZONTAL, 12)
        css_class(row, "card")
        lab = Gtk.Label(label=f"Option {n}.{i}")
        lab.set_xalign(0)
        lab.set_hexpand(True)
        add(row, lab)
        if i % 3 == 0:
            w = Gtk.Switch()
            w.set_active(i % 2 == 0)
        elif i % 3 == 1:
            w = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
            w.set_value(30 + i * 5)
            w.set_size_request(220, -1)
        else:
            w = Gtk.Entry()
            w.set_text(f"value {i}")
        w.set_valign(Gtk.Align.CENTER)
        add(row, w)
        add(p, row)
    return p


def cpu_ms():
    t = os.times()
    return (t.user + t.system) * 1000


def frame_stats(times, cpu=None):
    gaps = [(b - a) / 1000.0 for a, b in zip(times, times[1:])]
    gaps = [g for g in gaps if g < 1000]
    if not gaps:
        return {"frames": 0}
    gaps.sort()
    return {
        "frames": len(gaps) + 1,
        "median_ms": round(statistics.median(gaps), 2),
        "p95_ms": round(gaps[int(len(gaps) * 0.95) - 1 if len(gaps) > 1 else 0], 2),
        "max_ms": round(gaps[-1], 2),
        "slow": sum(1 for g in gaps if g > 1000 / 30),
        "cpu_ms_per_frame": round(cpu / (len(gaps) + 1), 2) if cpu is not None else None,
    }


class Bench:
    def __init__(self, app):
        self.app = app
        self.res = {"gtk": GTK, "gtk_version": f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}"}
        self.frames = None
        self.first = None
        prov = Gtk.CssProvider()
        if GTK == "4":
            from gi.repository import Gdk

            if hasattr(prov, "load_from_string"):
                prov.load_from_string(CSS.decode())
            else:
                prov.load_from_data(CSS, -1)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, 600)
        else:
            from gi.repository import Gdk

            prov.load_from_data(CSS)
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov, 600)

        win = Gtk.ApplicationWindow(application=app, title="bench")
        win.set_default_size(1000, 680)
        self.win = win
        outer = box(Gtk.Orientation.HORIZONTAL)
        side = Gtk.ListBox()
        css_class(side, "side")
        for i in range(24):
            lab = Gtk.Label(label=f"Section {i}")
            lab.set_xalign(0)
            if GTK == "4":
                side.append(lab)
            else:
                side.add(lab)
        sw_side = Gtk.ScrolledWindow()
        sw_side.set_size_request(220, -1)
        if GTK == "4":
            sw_side.set_child(side)
        else:
            sw_side.add(side)
        add(outer, sw_side)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(300)
        for n in range(3):
            self.stack.add_named(page(n), f"p{n}")
        # a long list, for scrolling
        lst = Gtk.ListBox()
        for i in range(240):
            r = box(Gtk.Orientation.HORIZONTAL, 8)
            for m in ("top", "bottom", "start", "end"):
                getattr(r, "set_margin_" + m)(6)
            add(r, Gtk.Label(label=f"Item {i}"))
            add(r, Gtk.Switch())
            if GTK == "4":
                lst.append(r)
            else:
                lst.add(r)
        self.scroller = Gtk.ScrolledWindow()
        if GTK == "4":
            self.scroller.set_child(lst)
        else:
            self.scroller.add(lst)
        self.stack.add_named(self.scroller, "list")
        add_fill(outer, self.stack)
        if GTK == "4":
            win.set_child(outer)
            win.present()
        else:
            win.add(outer)
            win.show_all()
        GLib.timeout_add(50, self.hook)

    def hook(self):
        clock = self.win.get_frame_clock()
        if not clock:
            return True
        clock.connect("after-paint", self.painted)
        return False

    def painted(self, clock):
        now = clock.get_frame_time()
        if self.first is None:
            self.first = now
            self.res["start_ms"] = round((time.monotonic() - T0) * 1000, 1)
            GLib.timeout_add(2000, self.settle)
        if self.frames is not None:
            self.frames.append(now)

    def tick_forever(self, clock):
        """Keeps frames coming while measuring (a slide asks for its own)."""
        return True

    def settle(self):
        priv = 0
        with open("/proc/self/smaps_rollup") as f:
            for line in f:
                if line.startswith(("Private_Clean", "Private_Dirty")):
                    priv += int(line.split()[1])
        self.res["memory_mb"] = round(priv / 1024, 1)
        if GTK == "4":
            self.res["renderer_used"] = type(self.win.get_renderer()).__name__
        self.slides = 0
        self.frames = []
        self.cpu0 = cpu_ms()
        self.next_slide()
        return False

    def next_slide(self):
        if self.slides == 6:
            self.res["pages"] = frame_stats(self.frames, cpu_ms() - self.cpu0)
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self.stack.set_visible_child_name("list")
            GLib.timeout_add(500, self.start_scroll)
            return False
        self.stack.set_visible_child_name(f"p{(self.slides + 1) % 3}")
        self.slides += 1
        GLib.timeout_add(450, self.next_slide)
        return False

    def start_scroll(self):
        self.frames = []
        self.cpu0 = cpu_ms()
        self.adj = self.scroller.get_vadjustment()
        self.dir = 1
        self.win.add_tick_callback(self.scroll_tick)
        return False

    def scroll_tick(self, widget, clock):
        adj = self.adj
        top = adj.get_upper() - adj.get_page_size()
        v = adj.get_value() + self.dir * 40
        if v >= top:
            v, self.dir = top, -1
        adj.set_value(max(0, v))
        if self.dir == -1 and v <= 0:
            self.res["scroll"] = frame_stats(self.frames, cpu_ms() - self.cpu0)
            with open(OUT, "w") as f:
                json.dump(self.res, f)
            self.app.quit()
            return False
        return True


def main():
    app = Gtk.Application(application_id=f"org.nexaos.bench{GTK}")
    holder = {}
    app.connect("activate", lambda a: holder.setdefault("b", Bench(a)))
    GLib.timeout_add_seconds(60, app.quit)
    app.run([])


main()
