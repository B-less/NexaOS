"""The windows of the everyday apps: pages that slide in, rows, faces
(round on a phone, hexagons on a PC), a row of tabs by the thumb. Laid out for 360 units; on a PC the
same window is a narrow one with a back button of its own."""
import colorsys
import math
import sys
import zlib

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from nexa_common import design, phone, singleton
from nexa_common.titlebar import attach_titlebar

CSS = """
window.pocket { background-image: none; background-color: @nexa_bg; }
button.pk-row { background: none; background-color: transparent; border: none; box-shadow: none; border-radius: 18px; padding: 6px 10px; min-height: 48px; }
button.pk-row:hover { background-color: alpha(@nexa_text_strong, 0.07); }
button.pk-row:active { background-color: alpha(@nexa_text_strong, 0.13); }
button.pk-row label { color: @nexa_text; }
.pk-name { font-size: 16px; font-weight: 600; color: @nexa_text_strong; }
.pk-sub { font-size: 13px; color: @nexa_muted; }
.pk-section { font-size: 13px; font-weight: 700; color: @nexa_muted; }
.pk-big { font-family: "Inter Display", "Inter", sans-serif; font-size: 30px; font-weight: 800; color: @nexa_text_strong; }
.pk-huge { font-family: "Inter Display", "Inter", sans-serif; font-size: 58px; font-weight: 200; color: @nexa_text_strong; font-feature-settings: "tnum"; }
.pk-crit { color: @nexa_crit; }
.pk-accent { color: @nexa_accent; }
.pk-card { background-color: alpha(@nexa_text_strong, 0.07); border-radius: 26px; padding: 14px 16px; }
.pk-mine { background-color: @nexa_accent; border-radius: 20px; padding: 9px 14px; }
.pk-mine label { color: @nexa_on_accent; }
.pk-theirs { background-color: alpha(@nexa_text_strong, 0.10); border-radius: 20px; padding: 9px 14px; }
.pk-dot { background-color: @nexa_accent; border-radius: 11px; padding: 0 7px; min-height: 22px; }
.pk-dot label { color: @nexa_on_accent; font-size: 12px; font-weight: 700; }
.pk-tabs { background-color: alpha(@nexa_text_strong, 0.05); padding: 6px 8px; }
button.pk-tab { background: none; background-color: transparent; border: none; box-shadow: none; border-radius: 20px; padding: 4px 6px; min-height: 46px; }
button.pk-tab label, button.pk-tab image { color: @nexa_muted; font-size: 12px; font-weight: 600; }
button.pk-tab:checked { background-color: alpha(@nexa_text_strong, 0.12); }
button.pk-tab:checked label, button.pk-tab:checked image { color: @nexa_text_strong; }
button.pk-key { background: none; background-color: transparent; border: none; box-shadow: none; min-height: 0; min-width: 0; padding: 0; }
button.pk-key label { color: @nexa_text_strong; }
button.pk-key.side:disabled { opacity: 0; }
button.pk-key:active, button.pk-key.pk-yes, button.pk-key.pk-yes:active { background-color: transparent; }
.pk-digit { font-size: 28px; font-weight: 500; }
.pk-letters { font-size: 10px; font-weight: 600; opacity: 0.6; }
button.pk-day { background: none; background-color: transparent; border: none; box-shadow: none; border-radius: 16px; min-height: 42px; min-width: 0; padding: 0; }
button.pk-day label { color: @nexa_text; font-size: 15px; }
button.pk-day label.pk-dots { font-size: 9px; min-height: 0; }
button.pk-day.other label { color: alpha(@nexa_muted, 0.45); }
button.pk-day.today label { color: @nexa_accent; font-weight: 800; }
button.pk-day.picked { background-color: @nexa_accent; }
button.pk-day.picked label { color: @nexa_on_accent; font-weight: 800; }
button.pk-flat { background: none; background-color: transparent; border: none; box-shadow: none; padding: 0 8px; min-width: 28px; }
button.pk-flat:hover { background-color: alpha(@nexa_text_strong, 0.08); }
button.pk-pick { border-radius: 999px; min-width: 0; padding: 0 4px; }
button.pk-pick:checked { background-color: @nexa_accent; }
button.pk-pick:checked label { color: @nexa_on_accent; }
button.pk-yes { background-image: none; background-color: #46d58c; }
button.pk-yes label, button.pk-yes image { color: #08301c; font-weight: 700; }
.pk-toast { background-color: @nexa_text_strong; border-radius: 22px; padding: 11px 18px; margin: 12px 12px 84px 12px; }
.pk-toast label { color: @nexa_bg_deep; font-weight: 600; font-size: 14px; }
textview.pk-text, textview.pk-text text { background-color: transparent; color: @nexa_text_strong; font-size: 15px; }
.pk-field { background-color: alpha(@nexa_text_strong, 0.10); border-radius: 20px; padding: 10px 14px; }
"""

# On a phone: lines between the rows, and a tab bar that lights the one chosen.
PHONE_CSS = """
window.pocket { background-color: @nexa_bg_deep; }
button.pk-row { border-radius: 0; padding: 6px 8px; background-image: linear-gradient(to right, transparent 62px, alpha(@nexa_text_strong, 0.12) 62px);
    background-size: 100% 1px; background-position: 0 100%; background-repeat: no-repeat; }
button.pk-row:last-child, .pk-card button.pk-row { background-image: none; }
.pk-card { border-radius: 22px; }
.pk-field { border-radius: 14px; }
.pk-tabs { background-color: transparent; box-shadow: inset 0 1px alpha(@nexa_text_strong, 0.10); padding: 4px 8px 0 8px; }
button.pk-tab:checked, button.pk-tab:active { background-color: transparent; }
button.pk-tab:checked label, button.pk-tab:checked image { color: @nexa_accent; }
"""


def style(w, *names, there=True):
    for n in names:
        (w.get_style_context().add_class if there else w.get_style_context().remove_class)(n)
    return w


def key(b, *names):
    """A keypad's key: a hexagon. "pk-yes": the green one; "side": only seen
    while pressed."""
    if "pk-yes" in names:
        phone.hex_key(b, (0.27, 0.84, 0.55), 1, 0.8)
    else:
        phone.hex_key(b, light=0 if "side" in names else 0.10)
    return style(b, "pk-key", *names)


def label(text="", *names, wrap=False, x=0.0, lines=0):
    w = Gtk.Label(label=text, xalign=x)
    if wrap:
        w.set_line_wrap(True)
        w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(34)
        if lines:
            w.set_lines(lines)
            w.set_ellipsize(Pango.EllipsizeMode.END)
    else:
        w.set_ellipsize(Pango.EllipsizeMode.END)
    return style(w, *names)


def image(name, size=20):
    w = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.BUTTON)
    w.set_pixel_size(size)
    return w


def button(text="", icon=None, do=None, *names, tip=None):
    b = Gtk.Button()
    inner = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
    if icon:
        inner.pack_start(image(icon), False, False, 0)
    if text:
        inner.pack_start(Gtk.Label(label=text), False, False, 0)
    b.add(inner)
    if tip or not text:
        b.set_tooltip_text(tip or text)
        b.get_accessible().set_name(tip or text)
    if do:
        b.connect("clicked", lambda _b: do())
    return style(b, *names)


def primary(text, icon=None, do=None):
    return button(text, icon, do, "suggested-action")


def clear(box):
    for c in box.get_children():
        box.remove(c)
        c.destroy()


def column(spacing=8, margin=0):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    b.set_border_width(margin)
    return b


def line(*widgets, spacing=8, grow=None):
    b = Gtk.Box(spacing=spacing)
    for i, w in enumerate(widgets):
        b.pack_start(w, i == grow, True, 0)
    return b


def scroll(child):
    s = Gtk.ScrolledWindow()
    s.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    s.add(child)
    return s


def empty(icon, title, text, *actions):
    """A page with nothing on it yet says what to do."""
    b = column(10, 28)
    b.set_valign(Gtk.Align.CENTER)
    b.pack_start(face(None, icon, 84), False, False, 0)
    b.pack_start(label(title, "pk-name", x=0.5, wrap=True), False, False, 0)
    t = label(text, "pk-sub", x=0.5, wrap=True)
    t.set_justify(Gtk.Justification.CENTER)
    b.pack_start(t, False, False, 0)
    for a in actions:
        a.set_halign(Gtk.Align.CENTER)
        b.pack_start(a, False, False, 6)
    return b


def colour(name):
    """A colour of one's own for each name."""
    h = (zlib.crc32(name.lower().encode()) % 360) / 360
    return colorsys.hls_to_rgb(h, 0.46, 0.55)


def initials(name):
    words = [w for w in name.split() if w[:1].isalpha()]
    return (words[0][0] + (words[-1][0] if len(words) > 1 else "")).upper() if words else ""


def face(name=None, icon=None, size=42, rgb=None):
    """A face: the initials, or an icon. On a phone people are round and
    things are hexagons, as the apps' icons; on a PC both are."""
    text = initials(name) if name else ""
    over = Gtk.Overlay(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    area = Gtk.DrawingArea()
    area.set_size_request(size, size)
    fill = rgb or (colour(name) if name else (0.36, 0.30, 0.60))

    def draw(_w, cr):
        if phone.on():
            if name or icon in (None, "avatar-default-symbolic"):
                cr.arc(size / 2, size / 2, size / 2, 0, 7)
            else:
                phone.hexagon(cr, 0, 0, size)
            cr.set_source_rgb(*fill)
            cr.fill()
            return False
        pts = design.hex_points(size / 2, size / 2, size / 2 - size * 0.09)
        cr.set_line_join(1)
        cr.set_line_width(size * 0.14)
        cr.set_source_rgb(*fill)
        cr.move_to(*pts[0])
        for p in pts[1:]:
            cr.line_to(*p)
        cr.close_path()
        cr.stroke_preserve()
        cr.fill()
        return False
    area.connect("draw", draw)
    over.add(area)
    if text:
        inner = Gtk.Label()
        inner.set_markup(f'<span foreground="#ffffff" weight="bold" size="{int(size * 0.34 * 0.75 * 1024)}">{GLib.markup_escape_text(text)}</span>')
    else:
        inner = image(icon or "avatar-default-symbolic", round(size * 0.48))
        inner.override_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(1, 1, 1, 1))
    over.add_overlay(inner)
    return over


def row(title, sub="", lead=None, trail=None, do=None, title_class="pk-name"):
    """One line of a list."""
    b = Gtk.Button()
    inner = Gtk.Box(spacing=12)
    if lead is not None:
        inner.pack_start(lead, False, False, 0)
    texts = column(1)
    texts.set_valign(Gtk.Align.CENTER)
    texts.pack_start(label(title, title_class), False, False, 0)
    if sub:
        texts.pack_start(label(sub, "pk-sub"), False, False, 0)
    inner.pack_start(texts, True, True, 0)
    if trail is not None:
        trail.set_valign(Gtk.Align.CENTER)
        inner.pack_end(trail, False, False, 0)
    b.add(inner)
    if do:
        b.connect("clicked", lambda _b: do())
    b.get_accessible().set_name(f"{title}, {sub}" if sub else title)
    return style(b, "pk-row")


def section(text):
    w = label(text, "pk-section")
    w.set_margin_start(12)
    w.set_margin_top(10)
    return w


def entry(text="", hint="", numbers=False, name=None):
    e = Gtk.Entry(text=text)
    e.set_width_chars(6)
    if hint:
        e.set_placeholder_text(hint)
    if numbers:
        e.set_input_purpose(Gtk.InputPurpose.PHONE)
    e.get_accessible().set_name(name or hint)
    return e


def choice(options, now, do=None):
    """A drop-down of (value, text)."""
    c = Gtk.ComboBoxText()
    for _v, t in options:
        c.append_text(t)
    values = [v for v, _t in options]
    c.set_active(values.index(now) if now in values else 0)
    c.value = lambda: values[c.get_active()]
    if do:
        c.connect("changed", lambda _c: do(c.value()))
    return c


class TimePick(Gtk.Box):
    """Two big numbers with an arrow above and below each."""

    def __init__(self, hour=7, minute=0, tops=(24, 60), changed=None):
        super().__init__(spacing=6, halign=Gtk.Align.CENTER)
        self.tops, self.at, self.shown, self.changed = tops, [hour, minute], [], changed
        for i, name in enumerate(("Hour", "Minute")):
            if i:
                self.pack_start(label(":", "pk-huge"), False, False, 0)
            col = column(0)
            step = 1
            up = button("", "go-up-symbolic", lambda i=i: self.move(i, step), "pk-flat", tip=f"{name} up")
            down = button("", "go-down-symbolic", lambda i=i: self.move(i, -step), "pk-flat", tip=f"{name} down")
            n = label("", "pk-huge", x=0.5)
            n.set_size_request(92, -1)
            box = Gtk.EventBox()
            box.add(n)
            box.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.BUTTON1_MOTION_MASK)
            box.connect("scroll-event", lambda _w, e, i=i: self.move(i, 1 if e.direction == Gdk.ScrollDirection.UP else -1) or True)
            box.connect("button-press-event", lambda _w, e: setattr(self, "_y", e.y_root) or True)
            box.connect("motion-notify-event", self._drag, i)
            for w in (up, box, down):
                col.pack_start(w, False, False, 0)
            self.shown.append(n)
            self.pack_start(col, False, False, 0)
        self._y = 0
        self.move(0, 0)

    def _drag(self, _w, e, i):
        steps = int((self._y - e.y_root) / 16)
        if steps:
            self._y -= steps * 16
            self.move(i, steps)
        return True

    def move(self, i, by):
        self.at[i] = (self.at[i] + by) % self.tops[i]
        for w, n in zip(self.shown, self.at):
            w.set_text(f"{n:02}")
        if self.changed:
            self.changed()

    def text(self):
        return f"{self.at[0]:02}:{self.at[1]:02}"


class Window(Gtk.Window):
    """An app's window: pages on top of each other. show_page() slides one
    in; back() returns. Tabs are pages of the first level."""

    def __init__(self, title, icon, size=(420, 760)):
        super().__init__(title=title)
        self.set_icon_name(icon)
        attach_titlebar(self, title)
        self.set_default_size(*size)
        style(self, "pocket")
        css = Gtk.CssProvider()
        css.load_from_data((CSS + (PHONE_CSS if phone.on() else "")).encode())
        # Above the phone's own rules for buttons (titlebar.py: +3).
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 4)
        over = Gtk.Overlay()
        self.add(over)
        root = column(0)
        over.add(root)
        self.back_bar = Gtk.Box(spacing=6)
        self.back_bar.set_border_width(8)
        self.back_name = label("", "pk-name")
        self.back_bar.pack_start(button("", "go-previous-symbolic", self.back, "pk-flat", tip="Back"), False, False, 0)
        self.back_bar.pack_start(self.back_name, True, True, 0)
        self.back_bar.show_all()
        self.back_bar.set_no_show_all(True)
        self.back_bar.hide()
        root.pack_start(self.back_bar, False, False, 0)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=180)
        self.stack.set_vhomogeneous(False)
        root.pack_start(self.stack, True, True, 0)
        self.tab_bar = None
        self._root = root
        self.pages = []          # those above the first: (widget, title, on_back)
        self.first = None
        self.toast = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP, halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
        said = Gtk.Box()
        self.said = label("", wrap=True, x=0.5)
        said.add(self.said)
        self.toast.add(style(said, "pk-toast"))
        over.add_overlay(self.toast)
        over.set_overlay_pass_through(self.toast, True)
        self._toast_id = 0
        self.connect("key-press-event", self._key)
        self.connect("destroy", Gtk.main_quit)

    def _key(self, _w, e):
        if e.keyval == Gdk.KEY_Escape and self.pages:
            self.back()
            return True
        if e.keyval == Gdk.KEY_q and e.state & Gdk.ModifierType.CONTROL_MASK:
            self.close()
            return True
        return False

    def say(self, text, seconds=3.5):
        self.said.set_text(str(text))
        self.toast.show_all()
        self.toast.set_reveal_child(True)
        if self._toast_id:
            GLib.source_remove(self._toast_id)

        def gone():
            self._toast_id = 0
            self.toast.set_reveal_child(False)
            return False
        self._toast_id = GLib.timeout_add(int(seconds * 1000), gone)

    def every(self, seconds, look):
        """look() again and again, for as long as the window is there."""
        t = GLib.timeout_add(int(seconds * 1000), lambda: look() or True)
        self.connect("destroy", lambda _w: GLib.source_remove(t))

    # -- pages

    def tabs(self, items):
        """[(name, icon, widget)]: the first level."""
        self.tab_bar = style(Gtk.Box(homogeneous=True, spacing=4), "pk-tabs")
        self.tab_buttons, group = {}, None
        for name, icon, w in items:
            self.stack.add_named(w, name)
            b = Gtk.RadioButton.new_from_widget(group)
            group = group or b
            b.set_mode(False)
            inner = column(2)
            inner.pack_start(image(icon, 20), False, False, 0)
            inner.pack_start(Gtk.Label(label=name), False, False, 0)
            b.add(style(inner))
            b.get_accessible().set_name(name)
            b.connect("toggled", lambda b, n=name: b.get_active() and self._tab(n))
            self.tab_bar.pack_start(style(b, "pk-tab"), True, True, 0)
            self.tab_buttons[name] = b
        self._root.pack_end(self.tab_bar, False, False, 0)
        self.first = items[0][0]
        self.on_tab = lambda name: None

    def _tab(self, name):
        self.first = name
        if not self.pages:
            self.stack.set_visible_child_name(name)
        self.on_tab(name)

    def tab(self, name):
        while self.pages:
            self.back()
        self.tab_buttons[name].set_active(True)

    def home(self, w):
        self.stack.add_named(w, "home")
        self.first = "home"

    def show_page(self, w, title, on_back=None):
        w.show_all()
        name = f"page{len(self.pages)}-{id(w)}"
        self.stack.add_named(w, name)
        self.stack.set_visible_child(w)
        self.pages.append((w, title, on_back))
        self._head()

    def back(self, *_a):
        if not self.pages:
            return
        w, _t, on_back = self.pages.pop()
        self.stack.set_visible_child(self.pages[-1][0]) if self.pages else self.stack.set_visible_child_name(self.first)
        self._head()
        GLib.timeout_add(260, lambda: w.destroy() and False)
        if on_back:
            on_back()

    def _head(self):
        on = bool(self.pages)
        title = self.pages[-1][1] if on else None
        phone.set_back(self, self.back if on else None, title)
        self.back_bar.set_visible(on and not phone.on())
        self.back_name.set_text(title or "")
        if self.tab_bar:
            self.tab_bar.set_visible(not on)
        phone.fit(self)

    def sure(self, question, yes):
        """Ask before something that can't be undone."""
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION, text=question)
        d.add_button("Cancel", Gtk.ResponseType.CANCEL)
        style(d.add_button(yes, Gtk.ResponseType.OK), "destructive-action")
        ok = d.run() == Gtk.ResponseType.OK
        d.destroy()
        return ok


def has(program):
    return GLib.find_program_in_path(program) is not None


def start(*argv):
    """Another app, on its own."""
    try:
        GLib.spawn_async(list(argv), flags=GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.STDOUT_TO_DEV_NULL | GLib.SpawnFlags.STDERR_TO_DEV_NULL)
        return True
    except GLib.Error:
        return False


def main(app_id, make, args=None):
    """One window for each app: a second start hands its arguments over."""
    args = sys.argv[1:] if args is None else args
    inst = singleton.claim(app_id, args or [""], files=False)
    if inst is None:
        return
    win = make()
    win.show_all()
    win._head()

    def opened(given):
        given = [g for g in given if g]
        if given and hasattr(win, "open"):
            win.open(given)
        win.present()
    opened(args)
    singleton.serve(inst, opened)
    Gtk.main()


def polar(cx, cy, r, turn):
    """A point on a dial, 0 = top, clockwise."""
    a = 2 * math.pi * turn - math.pi / 2
    return cx + r * math.cos(a), cy + r * math.sin(a)
