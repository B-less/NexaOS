"""Settings > Assistant > Using apps: how Nexa AI works inside app windows
(nexa-screen). Pressing buttons by name needs nothing; clicking by sight
needs the vision model (UGround), downloaded through nexa-mindd and checked
against its SHA-256 like the others."""
import gi
from nexa_common import gtk4compat  # noqa: F401,E402  GTK 4, answering to the GTK 3 names used here
from gi.repository import Gtk, GLib

from nexa_common import phone

from .voice_section import ModelRows

MODELS = (
    ("uground-2b", "Clicking by sight", "finds buttons on web pages and in apps that don't list them"),
)


class SightSection(Gtk.Box):
    def __init__(self, field_label, set_label):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.pack_start(field_label("Using apps: Nexa can press buttons and fill in forms for you"), False, False, 0)
        intro = Gtk.Label(label="Nexa reads an app's buttons by their names and presses them; it asks first before "
                                "anything that deletes, buys or sends, and never types passwords. "
                                + ("" if phone.on() else "Press Super+Escape to stop it at any time. ")
                                + "For web pages it looks at the window with a vision model "
                                f"that runs on this {phone.here()}: no screenshot leaves it.", xalign=0)
        intro.set_line_wrap(True)
        intro.set_name("value")
        self.pack_start(intro, False, False, 0)
        self.models = ModelRows(MODELS, set_label)
        self.pack_start(self.models, False, False, 0)
        self.models.refresh()
        self._timer = GLib.timeout_add_seconds(2, self._tick)
        self.connect("destroy", lambda _w: GLib.source_remove(self._timer))

    def _tick(self):
        if self.get_mapped():
            self.models.refresh()
        return True
