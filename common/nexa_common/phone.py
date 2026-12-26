"""NexaOS's apps on a phone (Nexa Mobile): their own look, and room for it.

An app is the same program on both, but it isn't laid out the same. On a
phone (nexa-desktop sets NEXA_PHONE=1 there; the screen is 360 units wide):

  - a large title at the top left, no title bar, no window buttons;
  - the actions in a row of pills at the bottom, by the thumb; a row that
    is longer than the screen slides;
  - a side list becomes a row of pills to slide (rail) or, when it is long,
    the first page of the app (list_first), with a way back;
  - rows and buttons as tall as a finger, and the night sky of nexa-hive's
    home behind them;
  - whatever still is wider than the screen (a dialog written for a PC) is
    folded until it fits (fit).

titlebar.attach_titlebar() calls window() for every app, so an app gets all
of this without knowing about phones. An app with a side list says what it
should become; everything here does nothing on a PC.
"""
import math
import os
import sys
import time

import gi
if not gi.get_required_version("Gtk"):  # an app on GTK 4 (gtk4compat) loaded it first
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango

GTK4 = Gtk.get_major_version() >= 4
WIDTH = 360          # what apps are laid out for (docs/WRITING_NEXA_APPS.md)
SLOP = 10            # a finger that moves more than this drags


def here():
    """What NexaOS runs on, for sentences: "this computer" or "this phone"."""
    return "phone" if on() else "computer"


def on():
    """The session runs on a phone's screen."""
    return os.environ.get("NEXA_PHONE") == "1"


def css():
    """One level above every app's own stylesheet (titlebar.py)."""
    drop = "" if GTK4 else "-gtk-icon-shadow: none;"
    return f"""
window.background {{ background-image: none; background-color: @nexa_bg_deep; }}
dialog.background {{ background-image: none; background-color: @nexa_bg_deep; }}
dialog.background > box {{ background-color: transparent; }}
{"window.background.csd, dialog.background.csd { box-shadow: none; border-radius: 0; }" if GTK4 else
 "window.background > decoration, dialog.background > decoration { box-shadow: none; border: none; border-radius: 0; margin: 0; }"}
window.background *:focus, window.background *:focus-visible {{ outline: none; }}
headerbar.nexa-titlebar {{ background-image: none; background-color: @nexa_bg_deep; border: none; box-shadow: none;
    min-height: 56px; padding: 4px 14px 0 18px; border-radius: 0; }}
.nexa-phone-title {{ font-family: "Inter Display", "Inter", sans-serif; font-weight: 800; font-size: 30px; letter-spacing: -0.7px;
    color: @nexa_text_strong; }}
.nexa-phone-title.small {{ font-size: 19px; font-weight: 700; letter-spacing: -0.2px; }}
#pagetitle, #page-title {{ font-size: 22px; font-weight: 800; }}
#fieldlabel, #status, #error, #sidehead, #panel-muted, .nexa-caption {{ font-size: 13px; }}

/* Buttons: pills, as tall as a finger */
button {{ min-height: 42px; min-width: 24px; padding: 0 17px; border-radius: 999px; border: none; box-shadow: none;
    background-image: none; background-color: alpha(@nexa_text_strong, 0.11); color: @nexa_text_strong; text-shadow: none; {drop} }}
button:hover {{ background-color: alpha(@nexa_text_strong, 0.15); }}
button:active, button:checked {{ background-color: @nexa_text_strong; color: @nexa_bg_deep; box-shadow: none; }}
button:active label, button:checked label {{ color: @nexa_bg_deep; }}
button:disabled {{ background-color: alpha(@nexa_text_strong, 0.05); color: alpha(@nexa_text_strong, 0.34); }}
button:disabled label {{ color: alpha(@nexa_text_strong, 0.34); }}
button.suggested-action, #actionbtn, #primary, #send {{ background-color: @nexa_accent; color: @nexa_on_accent; font-weight: 700; }}
button.suggested-action label, #actionbtn label, #primary label, #send label {{ color: @nexa_on_accent; font-weight: 700; }}
button.nx-btn {{ border-radius: 999px; border: none; padding: 0 17px; }}
#hexplay {{ padding: 0; background-color: transparent; }}
button.destructive-action {{ background-color: @nexa_crit; color: @nexa_on_accent; }}
button.suggested-action:disabled, #actionbtn:disabled, #primary:disabled {{ background-color: alpha(@nexa_text_strong, 0.05); }}
button.suggested-action:disabled label {{ color: alpha(@nexa_text_strong, 0.34); }}
spinbutton button, notebook tab button, treeview button {{ min-height: 0; border-radius: 0; background-color: transparent; }}
spinbutton button {{ min-width: 30px; padding: 0 6px; }}
notebook tab button {{ padding: 0 4px; }}
combobox button, dropdown > button {{ border-radius: 16px; }}
headerbar.nexa-titlebar button.nexa-hexbtn {{ padding: 0; min-width: 42px; }}
button.nexa-phone-back {{ padding: 0; min-width: 40px; min-height: 40px; background-color: transparent; color: @nexa_accent; }}
button.nexa-phone-back label {{ color: @nexa_accent; }}

.nexa-phone-tight {{ padding: 10px; }}
.nexa-phone-tight button {{ padding: 0 6px; }}
#themecard, #layercard {{ border-radius: 24px; padding: 8px; }}
button.lf-cell {{ background-color: transparent; border-radius: 24px; padding: 0; }}
.lf-panel {{ background-color: transparent; border: none; }}

/* A row of pills */
.nexa-phone-strip {{ background-color: transparent; background-image: none; border: none; }}
.nexa-phone-strip > * {{ background-color: transparent; background-image: none; border: none; }}
.nexa-phone-bottom {{ background-color: @nexa_bg_deep; border-radius: 0; box-shadow: inset 0 1px alpha(@nexa_text_strong, 0.10); }}
button.nexa-phone-tab {{ background-color: transparent; padding: 0 15px; }}
button.nexa-phone-tab label {{ color: @nexa_muted; font-weight: 600; font-size: 15px; }}
button.nexa-phone-tab:checked {{ background-color: @nexa_text_strong; }}
button.nexa-phone-tab:checked label {{ color: @nexa_bg_deep; }}
#toolbar, #findbar, #statusbar, #statusrow, #store-top, #header {{ background-color: transparent; background-image: none; border: none; box-shadow: none; }}

/* Rows in one card: cells() says which are its ends */
.nexa-cell {{ min-height: 40px; padding: 7px 14px 7px 16px; border-radius: 0; background-color: alpha(@nexa_text_strong, 0.08);
    background-image: linear-gradient(to right, transparent 16px, alpha(@nexa_text_strong, 0.12) 16px); background-size: 100% 1px;
    background-position: 0 100%; background-repeat: no-repeat; }}
.nexa-cell.first {{ border-top-left-radius: 22px; border-top-right-radius: 22px; }}
.nexa-cell.last {{ border-bottom-left-radius: 22px; border-bottom-right-radius: 22px; background-image: none; }}
button.nexa-cell {{ min-height: 40px; color: @nexa_text_strong; }}
button.nexa-cell label {{ font-size: 16px; }}
button.nexa-cell.sign {{ background-image: linear-gradient(to right, transparent 64px, alpha(@nexa_text_strong, 0.12) 64px); }}
button.nexa-cell.sign.last {{ background-image: none; }}
button.nexa-cell:hover {{ background-color: alpha(@nexa_text_strong, 0.10); }}
button.nexa-cell:active {{ background-color: alpha(@nexa_text_strong, 0.20); color: @nexa_text_strong; }}
button.nexa-cell:active label {{ color: @nexa_text_strong; }}

/* Lists: every row a finger tall */
list, list > row, #sidebar, #nav {{ background-color: transparent; background-image: none; }}
list > row {{ min-height: 48px; border-radius: 16px; border: none; padding: 2px 8px; }}
list > row:selected {{ background-color: alpha(@nexa_text_strong, 0.12); color: @nexa_text_strong; }}
treeview.view {{ min-height: 44px; font-size: 14.5px; }}
#menuitem {{ min-height: 52px; border-radius: 18px; padding: 0 16px; background-color: alpha(@nexa_text_strong, 0.07);
    color: @nexa_text_strong; }}
menu menuitem, .menu menuitem {{ min-height: 40px; padding: 2px 16px; }}
menu, .menu, popover.background, popover > contents {{ border-radius: 20px; }}

/* Fields */
entry {{ min-height: 42px; border-radius: 14px; padding: 0 14px; border: none; background-color: alpha(@nexa_text_strong, 0.10); font-size: 15px; }}
entry:focus{", entry:focus-within" if GTK4 else ""} {{ outline: none; box-shadow: inset 0 0 0 2px @nexa_accent; }}
spinbutton, spinbutton entry {{ min-height: 42px; border-radius: 16px; }}
scale {{ min-height: 40px; }}
scale trough {{ min-height: 8px; }}
scale slider {{ min-width: 26px; min-height: 26px; margin: -9px; }}
switch {{ min-width: 26px; min-height: 28px; }}
switch slider {{ min-width: 24px; min-height: 24px; }}
check, radio {{ min-width: 22px; min-height: 22px; }}
notebook > header {{ background-color: transparent; background-image: none; }}
notebook > header.top > tabs {{ background-color: transparent; padding: 0; }}
notebook > header tab {{ min-height: 40px; padding: 0 16px; border-radius: 999px; font-size: 15px; }}
notebook > header tab:checked {{ background-color: @nexa_text_strong; box-shadow: none; }}
notebook > header tab:checked label {{ color: @nexa_bg_deep; }}
notebook > stack:not(:only-child) {{ background-color: transparent; border: none; }}

/* The Calculator: the number is the page */
#display {{ font-family: "Inter Display", "Inter", sans-serif; font-size: 54px; font-weight: 300; background-color: transparent; }}
#opdisplay {{ font-size: 17px; background-color: transparent; }}
#calcbtn, #calcbtn label {{ font-size: 24px; font-weight: 500; }}
#clearbtn label {{ font-size: 19px; color: @nexa_crit; }}
#opbtn label {{ font-size: 25px; color: @nexa_accent; }}
button.nexa-hex, button.nexa-hex:hover, button.nexa-hex:active {{ background-color: transparent; background-image: none; border: none; box-shadow: none; min-width: 0; min-height: 0; padding: 0; }}
#eqbtn label {{ font-size: 25px; color: @nexa_on_accent; }}
"""


def base_css():
    """Below the apps' stylesheets: sizes they may change."""
    return "label { font-size: 14.5px; }\n"


# ---- small helpers that hold for GTK 3 and 4 -------------------------------

def _children(w):
    if GTK4:
        c, out = w.get_first_child(), []
        while c is not None:
            out.append(c)
            c = c.get_next_sibling()
        return out
    out = []
    if isinstance(w, Gtk.Container):
        w.forall(out.append)  # a dialog's inside too, not only what was add()ed
    return out


def _class(w, name, there=True):
    ctx = w.get_style_context()
    ctx.add_class(name) if there else ctx.remove_class(name)


def _min_width(w):
    if not w.get_visible():
        return 0
    return w.measure(Gtk.Orientation.HORIZONTAL, -1)[0] if GTK4 else w.get_preferred_width()[0]


def _horizontal(w):
    return w.get_orientation() == Gtk.Orientation.HORIZONTAL


def swap(old, new, first=None, last=False):
    """Put `new` where `old` is, in its parent (which may be a box, a stack
    or hold one child); `last` moves it to the end of its box."""
    parent = old.get_parent()
    if parent is None:
        return False
    if isinstance(parent, Gtk.Stack):
        if GTK4:
            page = parent.get_page(old)
            name, title = page.get_name(), page.get_title()
        else:
            name, title = (parent.child_get_property(old, p) for p in ("name", "title"))
        shown = parent.get_visible_child() is old
        parent.remove(old)
        parent.add_titled(new, name, title or name)
        new.show()
        if shown:
            parent.set_visible_child(new)
    elif isinstance(parent, Gtk.Box):
        if GTK4:
            before = old.get_prev_sibling()
            new.set_hexpand(old.get_hexpand())
            new.set_vexpand(old.get_vexpand())
            parent.remove(old)
            parent.insert_child_after(new, parent.get_last_child() if last else before)
        else:
            at = parent.child_get_property(old, "position")
            q = parent.query_child_packing(old)
            expand, fill, pad, kind = q[-4:]
            parent.remove(old)
            (parent.pack_end if kind == Gtk.PackType.END else parent.pack_start)(new, expand, fill, pad)
            parent.reorder_child(new, -1 if last else at)
    elif GTK4:
        parent.set_child(new)
    elif isinstance(parent, Gtk.Bin):
        parent.remove(old)
        parent.add(new)
    else:
        return False
    return True


def _put(parent, child):
    parent.set_child(child) if GTK4 else parent.add(child)


# ---- dragging ---------------------------------------------------------------

def drag_scroll(scroller):
    """Slide the contents with the finger anywhere on them, the way GTK does
    it for touch screens only: in QEMU (and with a mouse on the phone's dock)
    the pointer is the finger."""
    if getattr(scroller, "_nexa_drag", None):
        return
    g = Gtk.GestureDrag() if GTK4 else Gtk.GestureDrag.new(scroller)
    g.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    if GTK4:
        scroller.add_controller(g)
    scroller._nexa_drag = g
    at = {}

    def _touch():
        if GTK4:
            d = g.get_current_event_device()
            return d is not None and d.get_source() == Gdk.InputSource.TOUCHSCREEN
        e = g.get_last_event(g.get_current_sequence())
        d = e.get_source_device() if e is not None else None
        return d is not None and d.get_source() == Gdk.InputSource.TOUCHSCREEN

    def begin(_g, x, y):
        at.clear()
        if _touch():
            g.set_state(Gtk.EventSequenceState.DENIED)
            return
        h, v = scroller.get_hadjustment(), scroller.get_vadjustment()
        at.update(h=h.get_value(), v=v.get_value(), on=False, t=time.monotonic(), dx=0, dy=0, vx=0.0, vy=0.0)
        scroller._nexa_fling = None

    def update(_g, dx, dy):
        if not at:
            return
        h, v = scroller.get_hadjustment(), scroller.get_vadjustment()
        if not at["on"]:
            if max(abs(dx), abs(dy)) < SLOP:
                return
            adj = h if abs(dx) > abs(dy) else v
            if adj.get_upper() - adj.get_page_size() <= adj.get_lower() + 0.5:
                at.clear()  # nothing to slide this way: another scroller around it may
                return
            at["on"] = True
            g.set_state(Gtk.EventSequenceState.CLAIMED)
        h.set_value(at["h"] - dx)
        v.set_value(at["v"] - dy)
        now = time.monotonic()
        dt = max(now - at["t"], 0.004)
        at["vx"] = 0.6 * at["vx"] + 0.4 * (dx - at["dx"]) / dt
        at["vy"] = 0.6 * at["vy"] + 0.4 * (dy - at["dy"]) / dt
        at.update(t=now, dx=dx, dy=dy)

    def end(_g, _dx, _dy):
        if not at.get("on") or time.monotonic() - at["t"] > 0.12:
            return
        speed = [at["vx"], at["vy"]]
        token = scroller._nexa_fling = object()
        last = [time.monotonic()]

        def step():
            if scroller._nexa_fling is not token:
                return False
            now = time.monotonic()
            dt, last[0] = min(now - last[0], 0.05), now
            for adj, i in ((scroller.get_hadjustment(), 0), (scroller.get_vadjustment(), 1)):
                adj.set_value(adj.get_value() - speed[i] * dt)
                speed[i] *= 0.02 ** dt
            return max(map(abs, speed)) > 25
        GLib.timeout_add(16, step)
    g.connect("drag-begin", begin)
    g.connect("drag-update", update)
    g.connect("drag-end", end)


# ---- rows of pills ----------------------------------------------------------

def strip(box, bottom=False):
    """Let a row slide sideways instead of forcing the window wider. With
    `bottom`, it moves to the end of its (vertical) parent: the actions are
    by the thumb. Returns what now stands in its place."""
    if not on() or getattr(box, "_nexa_strip", None):
        return box
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
    _class(scroller, "nexa-phone-strip")
    if bottom:
        _class(scroller, "nexa-phone-bottom")
    shown = box.get_visible()
    if not swap(box, scroller, last=bottom):
        return box
    _put(scroller, box)
    box._nexa_strip = scroller
    # Hidden and shown with the row it holds. (Not no_show_all by itself: the
    # window's show_all() would then never reach the row.)
    if not GTK4:
        scroller.set_no_show_all(box.get_no_show_all())
        scroller.get_child().show()
        box.connect("show", lambda _w: scroller.show())
        box.connect("hide", lambda _w: scroller.hide())
    scroller.set_visible(shown)

    def wheel(dx, dy):
        adj = scroller.get_hadjustment()
        adj.set_value(adj.get_value() + (dx or dy) * 48)
        return True
    if GTK4:
        c = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        c.connect("scroll", lambda _c, dx, dy: wheel(dx, dy))
        scroller.add_controller(c)
    else:
        def on_wheel(_w, e):
            ok, dx, dy = e.get_scroll_deltas()
            if not ok:
                dy = {Gdk.ScrollDirection.UP: -1, Gdk.ScrollDirection.LEFT: -1}.get(e.direction, 1)
                dx = 0
            return wheel(dx, dy)
        scroller.connect("scroll-event", on_wheel)
    drag_scroll(scroller)
    return scroller


def _row_text(row):
    todo = [row]
    while todo:
        w = todo.pop(0)
        if isinstance(w, Gtk.Label) and w.get_text().strip():
            return w.get_text().strip()
        todo[:0] = _children(w)
    return ""


def show_pill(scroller, b):
    """Slide a row of pills until this one is seen."""
    if isinstance(scroller, Gtk.ScrolledWindow) and b.get_parent() is not None:
        a = b.get_allocation()
        scroller.get_hadjustment().clamp_page(a.x - 40, a.x + a.width + 40)
    return False


def rail(listbox, holder=None):
    """A side list as a row of pills. `listbox` keeps working (and keeps the
    app's handlers); `holder` is what it sits in on a PC, hidden here.
    Returns the row, for the app to put at the top of its page; None on a PC."""
    if not on():
        return None
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
    row.set_margin_start(10)
    row.set_margin_end(10)
    row.set_margin_bottom(4)
    state = {"busy": False, "id": 0}

    def fill():
        state["id"] = 0
        state["busy"] = True
        for c in list(row.get_children()):
            row.remove(c)
        chosen = listbox.get_selected_row()
        for r in listbox.get_children():
            if not r.get_selectable() and not r.get_activatable():
                continue  # a heading
            name = _row_text(r)
            if not name:
                continue
            b = Gtk.ToggleButton(label=name)
            _class(b, "nexa-phone-tab")
            b.set_active(r is chosen)
            b.row = r
            b.connect("toggled", pick)
            row.pack_start(b, False, False, 0)
            b.show()
        state["busy"] = False
        return False

    def later(*_a):
        if not state["id"]:
            state["id"] = GLib.idle_add(fill)

    def pick(b):
        if state["busy"]:
            return
        listbox.select_row(b.row)
        b.row.activate() if GTK4 else listbox.emit("row-activated", b.row)
        mark()

    def mark(*_a):
        chosen = listbox.get_selected_row()
        state["busy"] = True
        for b in row.get_children():
            b.set_active(b.row is chosen)
            if b.row is chosen:
                GLib.idle_add(show_pill, getattr(row, "_nexa_strip", None), b)
        state["busy"] = False

    if holder is not None:
        holder.set_no_show_all(True)
        holder.hide()
        holder.connect("show", lambda w: w.hide())
    listbox.connect("row-selected", mark)
    if not GTK4:
        listbox.connect("add", later)
        listbox.connect("remove", later)
    fill()
    row.refill = fill
    return row


def hexagon(cr, x, y, size):
    """The path of an icon's shape, as nexa-hive draws it: NexaOS's hexagon, a
    point up, its corners rounded, as tall as size."""
    r = size / 2
    corner = 0.29 * r
    d = r - corner  # its points are the corners' arcs
    cr.new_path()
    for i in range(6):
        a = (i * 2 - 3) * math.pi / 6
        cr.arc(x + r + d * math.cos(a), y + r + d * math.sin(a), corner, a - math.pi / 6, a + math.pi / 6)
    cr.close_path()


def hex_key(b, fill="nexa_text_strong", light=0.10, down=0.24):
    """A keypad's key (GTK 3): a hexagon behind what the button shows, filled
    with a theme colour's name or an (r, g, b), as strong as light says, or
    down while it is pressed."""
    def draw(w, cr):
        a, held = w.get_allocation(), bool(w.get_state_flags() & Gtk.StateFlags.ACTIVE)
        size = min(a.width * 1.08, a.height) * (0.95 if held else 1)
        hexagon(cr, (a.width - size) / 2, (a.height - size) / 2, size)
        rgb = fill
        if isinstance(fill, str):
            there, c = w.get_style_context().lookup_color(fill)
            rgb = (c.red, c.green, c.blue) if there else (1, 1, 1)
        cr.set_source_rgba(*rgb, down if held else light)
        cr.fill()
        return False
    b.connect("draw", draw)
    _class(b, "nexa-hex")
    return b


def round_square(cr, x, y, size, power=0.4):
    """A square whose sides run into its corners without a seam."""
    r = size / 2
    cr.new_path()
    for i in range(64):
        a = i * math.pi / 32
        c, s = math.cos(a), math.sin(a)
        cr.line_to(x + r + r * math.copysign(abs(c) ** power, c), y + r + r * math.copysign(abs(s) ** power, s))
    cr.close_path()


def _is_cell(w):
    """Words and a control side by side."""
    if w.get_style_context().has_class("nexa-cell"):
        return True
    if type(w) is not Gtk.Box or not _horizontal(w):
        return False
    inside = _children(w)
    return len(inside) > 1 and isinstance(inside[0], Gtk.Label) and bool(inside[0].get_text())


def cells(box):
    """The rows in `box` that follow each other become one rounded card with
    lines between them, now and whenever rows come, go or hide (GTK 3 doesn't
    say when a row is packed: call it again after filling). What stands
    between them (headings, explanations) keeps its distance."""
    if not on() or box is None:
        return
    if getattr(box, "_nexa_cells", None):
        box._nexa_cells["lay"]()
        return
    box._nexa_cells = state = {"id": 0, "seen": set()}
    box.set_spacing(0)

    def lay():
        state["id"] = 0
        before, last = None, None  # the kind and the widget above
        for w in _children(box):
            if isinstance(w, Gtk.Separator):
                w.set_visible(False)  # the cards show where a part ends
                continue
            if w not in state["seen"]:
                state["seen"].add(w)
                w.connect("notify::visible", later)
            if not w.get_visible():
                continue
            if w.get_name() == "nexa-gap":  # a new card, no words between them
                if last is not None and before == "cell":
                    _class(last, "last")
                w.set_margin_top(20)
                before, last = None, None
                continue
            kind = "cell" if _is_cell(w) else "words" if isinstance(w, Gtk.Label) else "other"
            if last is not None and before == "cell":
                _class(last, "last", kind != "cell")
            if kind == "cell":
                _class(w, "nexa-cell")
                _class(w, "first", before != "cell")
            elif kind == "words":
                w.set_margin_start(16)
                w.set_margin_end(12)
            elif isinstance(w, Gtk.Button) and w.get_halign() == Gtk.Align.START:
                w.set_halign(Gtk.Align.FILL)
            w.set_margin_top(0 if before is None or before == kind == "cell" else 7 if before == "words" or kind == "words" and w.get_name() != "fieldlabel" else 20)
            before, last = kind, w
        if last is not None and before == "cell":
            _class(last, "last")
        return False

    def later(*_a):
        if not state["id"]:
            state["id"] = GLib.idle_add(lay)
    state["lay"] = lay
    if GTK4:
        state["model"] = box.observe_children()
        state["model"].connect("items-changed", later)
    else:
        box.connect("add", later)
        box.connect("remove", lambda _b, w: (state["seen"].discard(w), later()))
    lay()


def nav_button(name, sign=None):
    """A row of the list a phone's app starts with: a sign in its colour,
    the name, an arrow. sign: (icon name, "#rrggbb"). See cells()."""
    icon, colour = sign or ("go-next-symbolic", "#7a5cff")
    rgb = tuple(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    b = Gtk.Button()
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
    chip = Gtk.Overlay()
    area = Gtk.DrawingArea()
    area.set_size_request(34, 34)

    def draw(_w, cr, *_a):
        hexagon(cr, 0, 0, 34)
        cr.set_source_rgb(*rgb)
        cr.fill()
        return False
    img = Gtk.Image()
    img.set_from_icon_name(icon) if GTK4 else img.set_from_icon_name(icon, Gtk.IconSize.BUTTON)
    img.set_pixel_size(17)
    if GTK4:
        area.set_draw_func(draw)
        chip.set_child(area)
    else:
        area.connect("draw", draw)
        chip.add(area)
    chip.add_overlay(img)
    chip.set_valign(Gtk.Align.CENTER)
    label = Gtk.Label(label=name, xalign=0)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    label.set_hexpand(True)
    arrow = Gtk.Image()
    arrow.set_from_icon_name("go-next-symbolic") if GTK4 else arrow.set_from_icon_name("go-next-symbolic", Gtk.IconSize.MENU)
    arrow.set_opacity(0.5)
    for w, wide in ((chip, False), (label, True), (arrow, False)):
        row.pack_start(w, wide, True, 0)
    _put(b, row)
    _class(b, "nexa-cell")
    _class(b, "sign")
    if not GTK4:
        row.show_all()
    return b


# ---- the list first, then one page ------------------------------------------

def list_first(window, root, pane, content):
    """`pane` (the side list) fills the screen; picking something shows
    `content`, and the arrow in the title goes back. Call it once both are
    in `root` (a horizontal box). Returns (show_list, show_content)."""
    stack = Gtk.Stack()
    stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
    stack.set_transition_duration(220)
    stack.set_hhomogeneous(False)
    for w in (pane, content):
        root.remove(w)
        w.set_size_request(-1, -1)
        w.set_hexpand(True)
        w.show()
    stack.add_named(pane, "list")
    stack.add_named(content, "page")
    stack.set_hexpand(True)
    root.pack_start(stack, True, True, 0)
    stack.show()

    def show_list(*_a):
        stack.set_visible_child_name("list")
        set_back(window, None)

    def show_content(title=None):
        stack.set_visible_child_name("page")
        set_back(window, show_list, title)
    return show_list, show_content


# ---- the window -------------------------------------------------------------

def _short(title):
    for lead in ("NexaOS ", "Nexa "):
        if title.startswith(lead) and len(title) > len(lead):
            return title[len(lead):]
    return title


def set_back(window, fn, title=None):
    """Show the arrow in the title (fn: what it does), or take it away (None)."""
    if not hasattr(window, "_nexa_back"):
        return
    window._nexa_back_fn = fn
    window._nexa_back.set_visible(fn is not None)
    window._nexa_here = title if fn is not None else None
    _show_title(window)


def _show_title(window, *_a):
    label = window._nexa_title
    label.set_text(getattr(window, "_nexa_here", None) or _short(window._nexa_name))
    _class(label, "small", bool(window.get_transient_for() or window.get_modal()))


def window(win, bar, title, close_btn):
    """An app's window on a phone; called by titlebar.attach_titlebar()."""
    _hook_dialogs()
    from . import phone_files
    phone_files.install()
    label = Gtk.Label(label=_short(title), xalign=0)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    _class(label, "nexa-phone-title")
    back = Gtk.Button(label="‹") if GTK4 else Gtk.Button.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
    if GTK4:
        back = Gtk.Button.new_from_icon_name("go-previous-symbolic")
    back.set_tooltip_text("Back")
    _class(back, "nexa-phone-back")
    back.set_no_show_all(True)
    back.set_visible(False)
    back.connect("clicked", lambda *_a: win._nexa_back_fn and win._nexa_back_fn())
    if not GTK4:
        back.get_child().show()
    win._nexa_title, win._nexa_name, win._nexa_back, win._nexa_back_fn = label, title, back, None
    nothing = Gtk.Box()
    bar.set_title_widget(nothing) if GTK4 else bar.set_custom_title(nothing)
    bar.pack_start(back)
    bar.pack_start(label)
    label.show()
    if not GTK4:
        def renamed(*_a):
            win._nexa_name = bar.get_title() or title
            _show_title(win)
        bar.connect("notify::title", renamed)
    # A dialog keeps its close button: nothing else would dismiss it.
    bar.pack_end(close_btn)
    close_btn.set_no_show_all(True)
    close_btn.get_child().show()
    close_btn.set_visible(False)

    def shown(w, *_a):
        close_btn.set_visible(bool(w.get_modal() or w.get_transient_for()))
        _show_title(w)
        fit(w)
    win.connect("map", shown)
    _writing(win)
    if not GTK4:
        # The Calculator and others of a fixed size would float in the middle.
        win.connect("realize", lambda w: w.get_modal() or w.get_transient_for() or w.set_resizable(True))
        win.connect("size-allocate", _too_wide)
    else:
        GLib.timeout_add(700, _watch4, GLib_ref(win))


def GLib_ref(obj):
    import weakref
    return weakref.ref(obj)


def _watch4(ref):
    """GTK 4 has no size-allocate signal: look now and then."""
    w = ref()
    if w is None:
        return False
    if w.get_mapped() and (w.get_width() > _room(w) or w.get_child() is not None and _min_width(w.get_child()) > _room(w)):
        fit(w)
    return True


def _too_wide(w, _a):
    """What a page shows can grow later (a text that arrives): look at what
    it needs, not at the window, which stays as wide as the screen."""
    child = w.get_child()
    need = _min_width(child) if child is not None else 0
    if need > _room(w) and need != getattr(w, "_nexa_stuck", None) and not getattr(w, "_nexa_fit_id", 0):
        def again():
            w._nexa_fit_id = 0
            fit(w)
            return False
        w._nexa_fit_id = GLib.idle_add(again)


def _screen():
    d = Gdk.Display.get_default()
    return (d.get_monitors().get_item(0) if GTK4 else d.get_monitor(0)).get_geometry()


def _room(w):
    try:
        return _screen().width
    except (AttributeError, TypeError):
        return WIDTH


_hooked = False


def _hook_dialogs():
    """Dialogs GTK makes itself (messages, choosing a file) go through no
    title bar of ours: fit each window as it appears."""
    global _hooked
    if _hooked or GTK4:
        return
    _hooked = True

    def appeared(w, *_a):
        if isinstance(w, Gtk.Dialog):
            if not getattr(w, "_nexa_phone", False):
                w._nexa_phone = True
                w.connect("size-allocate", _too_wide)
                _writing(w)
            fit(w)
        return True
    GObject.add_emission_hook(Gtk.Dialog, "map", appeared)


# ---- writing ----------------------------------------------------------------
# nexa-hive shows the on-screen keyboard while a text field has the cursor.

def _field(win):
    """The text field with the cursor in it, or None."""
    w = win.get_focus()
    return w if isinstance(w, (Gtk.TextView, Gtk.Text if GTK4 else Gtk.Entry)) else None


def stop_writing(win):
    """Take the cursor out of the text field: the keyboard goes."""
    if on() and _field(win) is not None:
        win.set_focus(None)
    return False


def _place(w, x, y, other):
    """A point of w as one of other, or None."""
    at = w.translate_coordinates(other, x, y)
    return tuple(at[-2:]) if at and (len(at) == 2 or at[0]) else None


def _show_field(win):
    """The keyboard has made the window lower: slide to where the cursor is."""
    w = _field(win)
    if w is None:
        return False
    if isinstance(w, Gtk.TextView):
        w.scroll_mark_onscreen(w.get_buffer().get_insert())
    high = w.get_height() if GTK4 else w.get_allocated_height()
    up = w.get_parent()
    while up is not None:
        if isinstance(up, Gtk.ScrolledWindow) and not isinstance(up.get_child(), Gtk.TextView):
            page = up.get_child()
            if isinstance(page, Gtk.Viewport):
                page = page.get_child()
            at = _place(w, 0, 0, page) if page is not None else None
            if at:
                up.get_vadjustment().clamp_page(at[1] - 28, at[1] + min(high, 120) + 28)
        up = up.get_parent()
    return False


def _writing(win):
    """What a phone does around its text fields, for one window."""
    if getattr(win, "_nexa_writing", None):
        return
    win._nexa_writing = state = {"high": 0, "seen": set(), "used": False}

    def focused(*_a):
        w = _field(win)
        if w is None:
            return
        # An app opens to be looked at: its first field waits for a tap (or
        # for somebody typing on a real keyboard).
        if waits():
            if GTK4 and not win.is_active():
                state["late"] = True  # when it is (active): GTK forgets to tell the keyboard otherwise
            else:
                GLib.idle_add(lambda: not state["used"] and stop_writing(win) and False)
            return
        GLib.idle_add(_show_field, win)
        if w not in state["seen"]:
            state["seen"].add(w)
            # Its page went away: the keyboard isn't for anything any more.
            w.connect("unmap", lambda w: win.get_focus() is w and win.set_focus(None))
            w.connect("destroy", lambda w: state["seen"].discard(w))

    def tapped(_g, _n, x, y):
        w = _field(win)
        if w is None:
            return
        box = w.get_parent() if GTK4 and isinstance(w, Gtk.Text) else w
        at = _place(win, int(x), int(y), box)
        wide, high = (box.get_width(), box.get_height()) if GTK4 else (box.get_allocated_width(), box.get_allocated_height())
        if at and not (0 <= at[0] < wide and 0 <= at[1] < high):
            GLib.idle_add(lambda: _field(win) is w and win.set_focus(None) and False)

    def lower(high):
        if high < state["high"]:
            GLib.idle_add(_show_field, win)
        state["high"] = high

    def used(*_a):
        state["used"] = True
        return False

    def waits():
        return not state["used"] and not win.get_modal() and not win.get_transient_for()

    def mapped(_w):
        # GTK 4 is about to give the first field the cursor: the page has it.
        page = win.get_child()
        if waits() and page is not None and win.get_focus() is None:
            page.set_focusable(True)
            win.set_focus(page)
            # GTK tells the compositor about text fields from the first one on
            # that gets the cursor, and that has to be before the window is
            # active: this stands in for it.
            win._nexa_im = im = Gtk.IMMulticontext()
            im.set_client_widget(win)
            im.focus_in()
            win.get_display().sync()  # it ignores the end of what isn't set up yet
            im.focus_out()

    def active(*_a):
        if win.is_active() and state.pop("late", False) and waits():
            GLib.idle_add(stop_writing, win)
    if GTK4:
        win.connect("map", mapped)
        win.connect("notify::is-active", active)
        g = Gtk.GestureClick()
        win.add_controller(g)
        k = Gtk.EventControllerKey()
        k.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        k.connect("key-pressed", used)
        win.add_controller(k)
        win.connect("notify::focus-widget", focused)
        win.connect("realize", lambda w: w.get_surface().connect("layout", lambda _s, _w, h: lower(h)))
    else:
        g = win._nexa_tap = Gtk.GestureMultiPress.new(win)
        win.connect("key-press-event", used)
        win.connect_after("set-focus", focused)
        win.connect("size-allocate", lambda _w, a: lower(a.height))
    g.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    g.connect("pressed", used)
    g.connect("released", tapped)


# ---- making room --------------------------------------------------------------

def fit(win):
    """Fold what is wider than the screen, until the window fits."""
    if not on():
        return
    room = _room(win)
    child = win.get_child()
    if child is None:
        return
    if win.get_size_request()[0] > room:
        win.set_size_request(-1, win.get_size_request()[1])
    _scrollers(child)
    if _min_width(child) == getattr(win, "_nexa_stuck", None):
        return  # it was tried, and nothing has changed since
    win._nexa_stuck = None
    for _ in range(4):
        if _min_width(child) <= room:
            return
        _fold(child, room)
    if _min_width(child) <= room:
        return
    win._nexa_stuck = _min_width(child)
    if os.environ.get("NEXA_DEBUG"):
        chain, w = [], child
        while w is not None:
            chain.append(f"{type(w).__name__}{'#' + w.get_name() if w.get_name() else ''}={_min_width(w)}")
            kids = [c for c in _children(w) if _min_width(c) > room]
            w = max(kids, key=_min_width) if kids else None
        print(f"phone: still {_min_width(child)} wide, room for {room}: {' > '.join(chain)}", file=sys.stderr)


def _scrollers(w):
    if isinstance(w, Gtk.ScrolledWindow):
        drag_scroll(w)
    for c in _children(w):
        _scrollers(c)


def _fold(w, room):
    if not w.get_visible() or _min_width(w) <= room:
        return
    rw, rh = w.get_size_request()
    if rw > room:
        w.set_size_request(-1, rh)
    if isinstance(w, Gtk.ScrolledWindow) and w.get_min_content_width() > room:
        w.set_min_content_width(-1)
    if isinstance(w, Gtk.Label):
        w.set_width_chars(-1)
        if w.get_ellipsize() == Pango.EllipsizeMode.NONE:
            if GTK4:
                w.set_wrap(True)
                w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            else:
                w.set_line_wrap(True)
                w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        return
    if isinstance(w, (Gtk.Entry, Gtk.SearchEntry)):
        w.set_width_chars(4)
        return
    if isinstance(w, Gtk.ComboBox) and not w.get_has_entry():
        # As wide as its longest choice otherwise (GTK 4: see gtk4compat).
        for cell in w.get_cells():
            if isinstance(cell, Gtk.CellRendererText):
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
        return
    if isinstance(w, Gtk.Notebook):
        w.set_scrollable(True)
    if isinstance(w, Gtk.Paned) and _horizontal(w):
        w.set_orientation(Gtk.Orientation.VERTICAL)
    kids = [c for c in _children(w) if c.get_visible()]
    if isinstance(w, Gtk.FlowBox):
        w.set_min_children_per_line(1)
        kids = kids[:]
    if isinstance(w, Gtk.Box) and _horizontal(w) and len(kids) > 1 and not isinstance(w, Gtk.StackSwitcher):
        # First what can shrink: words wrap, fields narrow.
        for c in kids:
            if isinstance(c, (Gtk.Label, Gtk.Entry, Gtk.SearchEntry)) or c.get_size_request()[0] > 0:
                _fold(c, room // len(kids))
        if _min_width(w) <= room:
            return
        buttons = sum(isinstance(c, (Gtk.Button, Gtk.MenuButton)) for c in kids)
        if buttons >= 3 and not getattr(w, "_nexa_strip", None):
            strip(w)
        else:
            w.set_orientation(Gtk.Orientation.VERTICAL)
            for c in kids:
                _fold(c, room)
        return
    if isinstance(w, Gtk.StackSwitcher) and not getattr(w, "_nexa_strip", None):
        strip(w)
        return
    widest = max([_min_width(c) for c in kids] or [0])
    own = max(0, _min_width(w) - widest)  # margins and borders around them
    if isinstance(w, Gtk.Grid):
        for c in kids:
            _fold(c, max(120, room // 2 - 16))
        return
    for c in kids:
        _fold(c, max(120, room - min(own, 80)))
    if isinstance(w, Gtk.ScrolledWindow) and isinstance(w.get_child(), Gtk.TreeView) and _min_width(w) > room \
            and w.get_policy()[0] == Gtk.PolicyType.NEVER:
        w.set_policy(Gtk.PolicyType.AUTOMATIC, w.get_policy()[1])  # a table: it slides
