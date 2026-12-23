"""Hexa gallery: one window with every common control in the shared style,
to check the look in both themes (and before/after a design change).

    PYTHONPATH=common python3 -m nexa_common.gallery
    sh scripts/test-app-headless.sh common nexa_common.gallery out.png
"""
import gi
if not gi.get_required_version("Gtk"):  # an app on GTK 4 (gtk4compat) loaded it first
    gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from . import titlebar


def _label(text, cls=None, xalign=0):
    lab = Gtk.Label(label=text, xalign=xalign)
    if cls:
        lab.get_style_context().add_class(cls)
    return lab


def _group(title, rows):
    """A titled card of rows (the inset grouped list)."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.pack_start(_label(title, "nexa-headline"), False, False, 0)
    lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    lst.get_style_context().add_class("nexa-group")
    for text, widget in rows:
        row = Gtk.Box(spacing=12, margin=10)
        row.pack_start(_label(text), True, True, 0)
        widget.set_valign(Gtk.Align.CENTER)
        row.pack_start(widget, False, False, 0)
        lst.add(row)
    box.pack_start(lst, False, False, 0)
    return box


def build():
    win = Gtk.Window(title="Hexa gallery")
    titlebar.attach_titlebar(win, "Hexa gallery")
    win.set_default_size(1000, 680)

    side = Gtk.ListBox()
    side.get_style_context().add_class("nexa-sidebar")
    for name in ("Overview", "Controls", "Lists", "Text"):
        side.add(Gtk.Label(label=name, xalign=0, margin=8))
    side.select_row(side.get_row_at_index(1))
    side.set_size_request(180, -1)

    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin=24)
    page.pack_start(_label("Controls", "nexa-large-title"), False, False, 0)
    page.pack_start(_label("Every common control in the shared NexaOS style.", "nexa-subtitle"), False, False, 0)

    buttons = Gtk.Box(spacing=8)
    buttons.pack_start(Gtk.Button(label="Button"), False, False, 0)
    ok = Gtk.Button(label="Suggested")
    ok.get_style_context().add_class("suggested-action")
    buttons.pack_start(ok, False, False, 0)
    bad = Gtk.Button(label="Destructive")
    bad.get_style_context().add_class("destructive-action")
    buttons.pack_start(bad, False, False, 0)
    flat = Gtk.Button(label="Flat")
    flat.set_relief(Gtk.ReliefStyle.NONE)
    buttons.pack_start(flat, False, False, 0)
    off = Gtk.Button(label="Disabled", sensitive=False)
    buttons.pack_start(off, False, False, 0)
    page.pack_start(buttons, False, False, 0)

    fields = Gtk.Box(spacing=8)
    entry = Gtk.Entry(placeholder_text="Search", width_chars=24)
    entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "edit-find-symbolic")
    fields.pack_start(entry, False, False, 0)
    combo = Gtk.ComboBoxText()
    for item in ("Tinted", "Clear"):
        combo.append_text(item)
    combo.set_active(0)
    fields.pack_start(combo, False, False, 0)
    fields.pack_start(Gtk.SpinButton.new_with_range(0, 100, 1), False, False, 0)
    page.pack_start(fields, False, False, 0)

    cols = Gtk.Box(spacing=18, homogeneous=True)
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
    scale.set_value(62)
    scale.set_draw_value(False)
    scale.set_size_request(180, -1)
    progress = Gtk.ProgressBar(fraction=0.45)
    progress.set_size_request(180, -1)
    cols.pack_start(_group("Settings", [
        ("Wi-Fi", Gtk.Switch(active=True)),
        ("Bluetooth", Gtk.Switch(active=False)),
        ("Brightness", scale),
        ("Downloading", progress),
    ]), True, True, 0)
    radio_a = Gtk.RadioButton.new_with_label(None, "Light")
    radio_b = Gtk.RadioButton.new_with_label_from_widget(radio_a, "Dark")
    radio_b.set_active(True)
    cols.pack_start(_group("Choices", [
        ("Show hidden files", Gtk.CheckButton(active=True)),
        ("Open in new window", Gtk.CheckButton(active=False)),
        ("Appearance", radio_a),
        ("", radio_b),
    ]), True, True, 0)
    page.pack_start(cols, False, False, 0)

    tabs = Gtk.Notebook()
    for name in ("General", "Sharing", "Advanced"):
        tabs.append_page(Gtk.Label(label=f"{name} options go here.", margin=12), Gtk.Label(label=name))
    page.pack_start(tabs, False, False, 0)
    page.pack_start(_label("Caption: last changed today at 09:41", "nexa-caption"), False, False, 0)

    scroll = Gtk.ScrolledWindow()
    scroll.add(page)
    split = Gtk.Box()
    split.pack_start(side, False, False, 0)
    split.pack_start(scroll, True, True, 0)
    win.add(split)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    return win


def main():
    build()
    Gtk.main()


if __name__ == "__main__":
    main()
