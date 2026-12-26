"""GTK 4 for apps written for GTK 3 (Hexa 2 phase 3).

    from nexa_common import gtk4compat  # first, before `from gi.repository import Gtk`
    from gi.repository import Gtk       # GTK 4, answering to the GTK 3 names these apps use

Loads GTK 4 and gives it the handful of GTK 3 calls NexaOS's apps were
written with, done the GTK 4 way: box.pack_start/pack_end, container.add,
get_children, show_all, widget.destroy, dialog.run, label.set_line_wrap,
button.set_relief, set_border_width, the "draw" and "key-press-event"
signals, Gtk.main and Gtk.events_pending, icon sizes and the screen-wide
style providers. So an app moves to GTK 4 (drawn on the graphics card, or
with GTK 4's light CPU renderer without one: scripts/bench-gtk4.sh) a page
at a time, without a rewrite. What GTK 4 does differently enough to need
thought (window sizing, title bars) is done in the shared code itself
(titlebar.py: `GTK4`).

Shared modules check `GTK4` (below) or `Gtk.get_major_version()`.
"""
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango  # noqa: E402

GTK4 = True
_done = False


def _children(w):
    c = w.get_first_child()
    while c is not None:
        nxt = c.get_next_sibling()
        yield c
        c = nxt


def _spacer(box):
    return getattr(box, "_nexa_end_spacer", None)


def _horizontal(box):
    return box.get_orientation() == Gtk.Orientation.HORIZONTAL


def _place(box, child, expand, fill, padding):
    if _horizontal(box):
        child.set_hexpand(bool(expand) or child.get_hexpand())
        if expand and not fill and child.get_halign() == Gtk.Align.FILL:
            child.set_halign(Gtk.Align.CENTER)
        if padding:
            child.set_margin_start(child.get_margin_start() + padding)
            child.set_margin_end(child.get_margin_end() + padding)
    else:
        child.set_vexpand(bool(expand) or child.get_vexpand())
        if expand and not fill and child.get_valign() == Gtk.Align.FILL:
            child.set_valign(Gtk.Align.CENTER)
        if padding:
            child.set_margin_top(child.get_margin_top() + padding)
            child.set_margin_bottom(child.get_margin_bottom() + padding)


def _fix_spacer(box):
    """The space between the start and the end children: it takes the room
    only when no child does (GTK 3: an expanding child keeps the end ones
    at the end by itself)."""
    sp = _spacer(box)
    if sp is None:
        return
    horiz = _horizontal(box)
    other = any((c.get_hexpand() if horiz else c.get_vexpand()) for c in _children(box) if c is not sp and c.get_visible())
    sp.set_hexpand(horiz and not other)
    sp.set_vexpand((not horiz) and not other)


def _pack_start(self, child, expand=False, fill=True, padding=0):
    if child.get_parent() is not None:
        return
    _place(self, child, expand, fill, padding)
    sp = _spacer(self)
    if sp is None:
        self.append(child)
    else:
        self.insert_child_after(child, sp.get_prev_sibling())
    _fix_spacer(self)


def _pack_end(self, child, expand=False, fill=True, padding=0):
    if child.get_parent() is not None:
        return
    _place(self, child, expand, fill, padding)
    sp = _spacer(self)
    if sp is None:
        sp = Gtk.Box()
        sp.set_can_target(False)
        self.append(sp)
        self._nexa_end_spacer = sp
    # GTK 3: each pack_end child goes before (inside) the ones already packed
    self.insert_child_after(child, sp)
    _fix_spacer(self)


def _box_get_children(self):
    sp = _spacer(self)
    return [c for c in _children(self) if c is not sp]


def _add(self, child):
    if isinstance(self, Gtk.Box):
        self.pack_start(child, False, True, 0)
    elif isinstance(self, Gtk.Stack):
        self.add_child(child)
    elif isinstance(self, Gtk.Grid):
        self.attach(child, 0, len(list(_children(self))), 1, 1)
    elif hasattr(self, "append"):
        self.append(child)
    elif hasattr(self, "set_child"):
        self.set_child(child)
    else:
        raise TypeError(f"{type(self).__name__} takes no children")


def _remove(self, child):
    if hasattr(self, "set_child") and getattr(self, "get_child", lambda: None)() is child:
        self.set_child(None)
    else:
        child.unparent()


def _destroy(self):
    p = self.get_parent()
    if p is None:
        return
    if isinstance(p, Gtk.ListBoxRow) and isinstance(p.get_parent(), Gtk.ListBox):
        p.get_parent().remove(p)
    elif isinstance(p, Gtk.FlowBoxChild) and isinstance(p.get_parent(), Gtk.FlowBox):
        p.get_parent().remove(p)
    elif hasattr(p, "remove"):
        p.remove(self)
    else:
        _remove(p, self)
    if isinstance(p, Gtk.Box):
        _fix_spacer(p)


def _show_all(self):
    if isinstance(self, Gtk.Window):
        self.present()
        # Like GTK 3: focus rings once the keyboard is used, not on opening.
        GLib.idle_add(lambda: self.set_focus_visible(False) and False)
    else:
        self.set_visible(True)


def _border(self, n):
    for side in ("top", "bottom", "start", "end"):
        getattr(self, "set_margin_" + side)(n)


def _relief(self, style):
    self.set_has_frame(style != Gtk.ReliefStyle.NONE)


def _connect(self, signal, handler, *args):
    """GTK 3 signals that are event controllers or draw functions in GTK 4."""
    if signal == "draw" and isinstance(self, Gtk.DrawingArea):
        self.set_draw_func(lambda area, cr, _w, _h: handler(area, cr, *args))
        return 0
    if signal in ("key-press-event", "key-release-event"):
        ctl = Gtk.EventControllerKey()

        class _Event:
            pass

        def on_key(_c, keyval, keycode, state):
            ev = _Event()
            ev.keyval, ev.hardware_keycode, ev.state = keyval, keycode, state
            ev.string = chr(Gdk.keyval_to_unicode(keyval)) if Gdk.keyval_to_unicode(keyval) else ""
            ev.get_keyval = lambda: (True, keyval)
            ev.get_state = lambda: (True, state)
            return bool(handler(self, ev, *args))

        ctl.connect("key-pressed" if signal == "key-press-event" else "key-released", on_key)
        self.add_controller(ctl)
        self._nexa_controllers = getattr(self, "_nexa_controllers", []) + [ctl]
        return 0
    if signal in ("focus-in-event", "focus-out-event"):
        ctl = Gtk.EventControllerFocus()
        ctl.connect("enter" if signal == "focus-in-event" else "leave", lambda _c: handler(self, None, *args))
        self.add_controller(ctl)
        return 0
    if signal in ("enter-notify-event", "leave-notify-event"):
        ctl = Gtk.EventControllerMotion()
        if signal == "enter-notify-event":
            ctl.connect("enter", lambda _c, _x, _y: handler(self, None, *args))
        else:
            ctl.connect("leave", lambda _c: handler(self, None, *args))
        self.add_controller(ctl)
        return 0
    if signal == "format-value" and isinstance(self, Gtk.Scale):
        def fmt(scale, value):
            text = handler(scale, value, *args)
            # GTK 3 showed the value as text beside the slider, which is
            # how Nexa AI and screen readers named it; GTK 4 only draws it.
            if text and text != getattr(scale, "_nexa_value_text", None):
                scale._nexa_value_text = text
                scale.update_property([Gtk.AccessibleProperty.LABEL], [text])
            return text
        self.set_format_value_func(fmt)
        return 0
    if signal == "destroy" and isinstance(self, Gtk.Window):
        # GTK 4 says "destroy" once nobody holds the window any more, and the
        # program that waits for it (Gtk.main_quit) does. A closed window is
        # unrealized, a hidden one isn't.
        return GObject.Object.connect(self, "unrealize", lambda w: handler(w, *args))
    if signal == "map-event":
        return GObject.Object.connect(self, "map", lambda w: handler(w, None, *args))
    return GObject.Object.connect(self, signal, handler, *args)


def _translate(self, dest, x, y):
    """GTK 3's answer: (x, y), or None when the two aren't on one window."""
    r = Gtk.Widget.translate_coordinates_4(self, dest, x, y)
    if isinstance(r, tuple) and len(r) == 3:
        return (r[1], r[2]) if r[0] else None
    return r


def _run(self):
    """A dialog's answer, waiting for it like GTK 3's run()."""
    loop = GLib.MainLoop()
    answer = [Gtk.ResponseType.NONE]

    def on_response(_d, rid):
        answer[0] = rid
        if loop.is_running():
            loop.quit()

    def on_close(_d):
        if loop.is_running():
            answer[0] = Gtk.ResponseType.DELETE_EVENT
            loop.quit()
        return False

    h1 = GObject.Object.connect(self, "response", on_response)
    h2 = GObject.Object.connect(self, "close-request", on_close)
    self.set_modal(True)
    from . import phone  # it needs this module first
    if phone.on():
        phone._writing(self)  # the keyboard, and the swipe back
    self.present()
    loop.run()
    self.disconnect(h1)
    self.disconnect(h2)
    return answer[0]


class _Accessible:
    """GTK 3's widget.get_accessible().set_name(): GTK 4's accessible label
    (what screen readers, and Nexa AI using apps, read)."""

    def __init__(self, widget):
        self.widget = widget

    def set_name(self, name):
        self.widget._nexa_a11y_name = name
        self.widget.update_property([Gtk.AccessibleProperty.LABEL], [name])

    def get_name(self):
        return getattr(self.widget, "_nexa_a11y_name", "")

    def set_description(self, text):
        self.widget.update_property([Gtk.AccessibleProperty.DESCRIPTION], [text])


# ---- dropdowns: GTK 4 keeps a ComboBoxText's choices out of the
# accessibility tree (they're drawn in a popup only while it's open), so
# Nexa AI and screen readers couldn't read them. Each dropdown's name is
# its current choice (as in GTK 3) and its description ends with
# CHOICES + the choices, separated by CHOICE_SEP; AT-SPI's
# Selection.SelectChild(i) picks the i-th (tools/nexa-screen reads both).
CHOICES = "Choices: "
CHOICE_SEP = "; "


def _combo_items(self):
    items = getattr(self, "_nexa_items", None)
    if items is None:
        items = self._nexa_items = []
        if os.environ.get("NEXA_PHONE") == "1":
            # As wide as its longest choice otherwise (nexa_common/phone.py);
            # GTK only honours this before anything has been measured.
            for cell in self.get_cells():
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
        GObject.Object.connect(self, "changed", lambda c: _combo_a11y(c))
    return items


def _combo_a11y(self):
    items = _combo_items(self)
    active = self.get_active()
    name = items[active] if 0 <= active < len(items) else ""
    tip = self.get_tooltip_text() or ""
    desc = (tip + " " if tip else "") + CHOICES + CHOICE_SEP.join(items)
    self.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION], [name, desc])


def _combo_wrap(name, where):
    orig = getattr(Gtk.ComboBoxText, name)

    def call(self, *a):
        items = _combo_items(self)
        text = a[-1]
        if where == "end":
            items.append(text)
        elif where == "start":
            items.insert(0, text)
        else:  # insert(position, [id,] text)
            pos = a[0]
            items.insert(len(items) if pos < 0 else pos, text)
        orig(self, *a)
        _combo_a11y(self)
    return call


def _combo_remove(self, pos):
    items = _combo_items(self)
    if 0 <= pos < len(items):
        del items[pos]
    Gtk.ComboBoxText.remove_4(self, pos)
    _combo_a11y(self)


def _combo_remove_all(self):
    _combo_items(self).clear()
    Gtk.ComboBoxText.remove_all_4(self)
    _combo_a11y(self)


def _combo_set_active(self, i):
    Gtk.ComboBox.set_active_4(self, i)
    if isinstance(self, Gtk.ComboBoxText):
        _combo_a11y(self)


def _hint_names(cls, fixed=None):
    """GTK 3 named a search field "Search", and screen readers read a
    field's hint; GTK 4 does neither, so a field is named by its hint (a
    search field "Search", with the hint as its description)."""
    orig = cls.__init__

    def init(self, *a, **kw):
        orig(self, *a, **kw)

        def hint(*_):
            text = self.get_placeholder_text() or ""
            if getattr(self, "_nexa_a11y_name", ""):
                return
            if fixed:
                self.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION], [fixed, text])
            elif text:
                self.update_property([Gtk.AccessibleProperty.LABEL], [text])
        GObject.Object.connect(self, "notify::placeholder-text", hint)
        hint()
    return init


class _ReliefStyle:
    NORMAL = 0
    NONE = 2


def _image_from_icon_name(name, size=None):
    img = Gtk.Image.new_from_icon_name_4(name)
    if size in (Gtk.IconSize.LARGE, getattr(Gtk.IconSize, "DIALOG", None)):
        img.set_icon_size(Gtk.IconSize.LARGE)
    return img


def _image_from_pixbuf(pixbuf):
    img = Gtk.Image.new_from_pixbuf_4(pixbuf)
    img._nexa_pixbuf = pixbuf
    if pixbuf is not None:
        img.set_pixel_size(max(pixbuf.get_width(), pixbuf.get_height()))
    return img


def _image_set_from_pixbuf(self, pixbuf):
    Gtk.Image.set_from_pixbuf_4(self, pixbuf)
    self._nexa_pixbuf = pixbuf
    if pixbuf is not None:
        self.set_pixel_size(max(pixbuf.get_width(), pixbuf.get_height()))


def _set_from_icon_name(self, name, size=None):
    self._nexa_pixbuf = None
    Gtk.Image.set_from_icon_name_4(self, name)


def _button_set_image(self, image):
    label = self.get_label()
    if label:
        box = Gtk.Box(spacing=6)
        box.append(image)
        box.append(Gtk.Label(label=label, use_underline=self.get_use_underline()))
        self.set_child(box)
    else:
        self.set_child(image)


def _css_load(self, data, length=-1):
    if isinstance(data, (bytes, bytearray)):
        data = bytes(data).decode()
    self.load_from_string(data) if hasattr(self, "load_from_string") else Gtk.CssProvider.load_from_data_4(self, data, -1)


def _provider_for_screen(_screen, provider, priority):
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, priority)


def _remove_provider_for_screen(_screen, provider):
    Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), provider)


_loops = []


def _main():
    loop = GLib.MainLoop()
    _loops.append(loop)
    loop.run()
    _loops.remove(loop)


def _main_quit(*_a):
    if _loops:
        _loops[-1].quit()


def _filename(self):
    f = self.get_file()
    return f.get_path() if f else None


def _set_current_folder(self, path):
    from gi.repository import Gio
    if isinstance(path, str):
        path = Gio.File.new_for_path(path)
    return Gtk.FileChooser.set_current_folder_4(self, path)


def install():
    global _done
    if _done:
        return
    _done = True
    Gtk.Box.pack_start = _pack_start
    Gtk.Box.pack_end = _pack_end
    Gtk.Box.get_children = _box_get_children
    Gtk.Widget.add = _add
    Gtk.Widget.remove = _remove
    Gtk.Widget.get_children = lambda self: list(_children(self))
    Gtk.Widget.foreach = lambda self, fn, *a: [fn(c, *a) for c in list(_children(self))] and None
    Gtk.Widget.destroy = _destroy
    Gtk.Widget.show_all = _show_all
    Gtk.Widget.set_no_show_all = lambda self, v: None
    Gtk.Widget.set_border_width = _border
    Gtk.Widget.connect = _connect
    Gtk.Widget.get_toplevel = lambda self: self.get_root() or self
    Gtk.Widget.get_screen = lambda self: Gdk.Display.get_default()
    Gtk.Widget.get_accessible = lambda self: _Accessible(self)
    Gtk.Widget.translate_coordinates_4 = Gtk.Widget.translate_coordinates
    Gtk.Widget.translate_coordinates = _translate
    Gtk.Widget.set_has_window = lambda self, v: None
    Gtk.Overlay.set_overlay_pass_through = lambda self, child, through: child.set_can_target(not through)
    Gtk.Label.set_line_wrap = Gtk.Label.set_wrap
    Gtk.Label.set_line_wrap_mode = Gtk.Label.set_wrap_mode
    Gtk.Button.set_relief = _relief
    Gtk.Button.clicked = lambda self: self.emit("clicked")
    Gtk.Button.set_image = _button_set_image
    Gtk.Button.set_always_show_image = lambda self, v: None
    Gtk.ReliefStyle = _ReliefStyle
    Gtk.Dialog.run = _run
    for name, where in (("append_text", "end"), ("append", "end"), ("prepend_text", "start"),
                        ("prepend", "start"), ("insert_text", "at"), ("insert", "at")):
        setattr(Gtk.ComboBoxText, name, _combo_wrap(name, where))
    Gtk.ComboBoxText.remove_4 = Gtk.ComboBoxText.remove
    Gtk.ComboBoxText.remove = _combo_remove
    Gtk.ComboBoxText.remove_all_4 = Gtk.ComboBoxText.remove_all
    Gtk.ComboBoxText.remove_all = _combo_remove_all
    Gtk.ComboBox.set_active_4 = Gtk.ComboBox.set_active
    Gtk.ComboBox.set_active = _combo_set_active
    Gtk.Entry.__init__ = _hint_names(Gtk.Entry)
    Gtk.SearchEntry.__init__ = _hint_names(Gtk.SearchEntry, "Search")
    Gtk.Window.iconify = Gtk.Window.minimize
    Gtk.Window.set_wmclass = lambda self, *a: None
    for old in ("MENU", "SMALL_TOOLBAR", "LARGE_TOOLBAR", "BUTTON", "DND"):
        setattr(Gtk.IconSize, old, Gtk.IconSize.NORMAL)
    Gtk.IconSize.DIALOG = Gtk.IconSize.LARGE
    Gtk.Image.new_from_icon_name_4 = Gtk.Image.new_from_icon_name
    Gtk.Image.new_from_icon_name = staticmethod(_image_from_icon_name)
    new_button = Gtk.Button.new_from_icon_name
    Gtk.Button.new_from_icon_name = staticmethod(lambda name, _size=None: new_button(name))
    Gtk.Image.set_from_icon_name_4 = Gtk.Image.set_from_icon_name
    Gtk.Image.set_from_icon_name = _set_from_icon_name
    Gtk.Image.new_from_pixbuf_4 = Gtk.Image.new_from_pixbuf
    Gtk.Image.new_from_pixbuf = staticmethod(_image_from_pixbuf)
    Gtk.Image.set_from_pixbuf_4 = Gtk.Image.set_from_pixbuf
    Gtk.Image.set_from_pixbuf = _image_set_from_pixbuf
    Gtk.Image.get_pixbuf = lambda self: getattr(self, "_nexa_pixbuf", None)
    Gtk.Container = Gtk.Widget  # every GTK 4 widget can hold others
    Gtk.CssProvider.load_from_data_4 = Gtk.CssProvider.load_from_data
    Gtk.CssProvider.load_from_data = _css_load
    Gtk.StyleContext.add_provider_for_screen = staticmethod(_provider_for_screen)
    Gtk.StyleContext.remove_provider_for_screen = staticmethod(_remove_provider_for_screen)
    Gdk.Screen = type("Screen", (), {"get_default": staticmethod(Gdk.Display.get_default)})
    Gtk.FileChooser.get_filename = _filename
    Gtk.FileChooser.set_current_folder_4 = Gtk.FileChooser.set_current_folder
    Gtk.FileChooser.set_current_folder = _set_current_folder
    Gtk.main = _main
    Gtk.main_quit = _main_quit
    Gtk.events_pending = lambda: GLib.MainContext.default().pending()
    Gtk.main_iteration_do = lambda blocking=True: GLib.MainContext.default().iteration(blocking)
    Gtk.main_iteration = lambda: GLib.MainContext.default().iteration(True)


install()
