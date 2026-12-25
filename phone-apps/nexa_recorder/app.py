"""Nexa Recorder: record a voice or a sound, and listen to it again."""
import os
import time

import gi
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst, Gtk

from nexa_pocket import ui


def folder():
    music = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC) or os.path.expanduser("~/Music")
    return os.path.join(music, "Recordings")


def has_microphone():
    """A source that isn't only the speakers' own sound."""
    if os.environ.get("NEXA_CAMERA") == "test":
        return True
    mon = Gst.DeviceMonitor.new()
    mon.add_filter("Audio/Source", None)
    if not mon.start():
        return False
    found = [d for d in mon.get_devices() if (d.get_properties() and d.get_properties().get_string("device.class")) != "monitor"]
    mon.stop()
    return bool(found)


def span(s):
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


class Recorder(ui.Window):
    def __init__(self):
        super().__init__("Recorder", "nexa-recorder")
        self.pipe, self.path, self.levels, self.since = None, None, [0.0] * 60, 0
        self.player, self.playing = None, None
        page = ui.column(8, 10)
        self.wave = Gtk.DrawingArea()
        self.wave.set_size_request(-1, 110)
        self.wave.connect("draw", self._draw)
        page.pack_start(self.wave, False, False, 0)
        self.time = ui.label("0:00", "pk-huge", x=0.5)
        page.pack_start(self.time, False, False, 0)
        self.b = ui.primary("Record", "audio-input-microphone-symbolic", self.toggle)
        self.b.set_halign(Gtk.Align.CENTER)
        page.pack_start(self.b, False, False, 6)
        self.list = ui.column(4)
        page.pack_start(ui.scroll(self.list), True, True, 0)
        self.home(page)
        self.connect("destroy", lambda _w: (self.finish(), self.silence()))
        self.fill()

    def _draw(self, w, cr):
        a = w.get_allocation()
        c = w.get_style_context().lookup_color("nexa_accent")[1]
        cr.set_source_rgba(c.red, c.green, c.blue, 1)
        cr.set_line_cap(1)
        cr.set_line_width(3)
        step = a.width / len(self.levels)
        for i, v in enumerate(self.levels):
            half = max(1, v * (a.height / 2 - 4))
            cr.move_to((i + 0.5) * step, a.height / 2 - half)
            cr.line_to((i + 0.5) * step, a.height / 2 + half)
        cr.stroke()
        return False

    # -- recording

    def toggle(self):
        self.finish() if self.pipe else self.record()

    def record(self):
        self.silence()
        if not has_microphone():
            self.say("No microphone found on this device.")
            return
        src = "audiotestsrc is-live=true wave=ticks" if os.environ.get("NEXA_CAMERA") == "test" else "autoaudiosrc"
        try:
            os.makedirs(folder(), exist_ok=True)
            base = time.strftime("%-d %B %H.%M")
            self.path, n = os.path.join(folder(), base + ".ogg"), 1
            while os.path.exists(self.path):
                n += 1
                self.path = os.path.join(folder(), f"{base} ({n}).ogg")
            self.pipe = Gst.parse_launch(f"{src} ! audioconvert ! audioresample ! level interval=60000000 ! opusenc bitrate=64000 ! oggmux ! filesink name=file")
            self.pipe.get_by_name("file").set_property("location", self.path)
        except (OSError, GLib.Error) as e:
            self.pipe = None
            self.say(f"It can't record: {getattr(e, 'strerror', None) or getattr(e, 'message', '')}")
            return
        bus = self.pipe.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._heard)
        self.pipe.set_state(Gst.State.PLAYING)
        self.since = time.monotonic()
        self._button("Stop", "media-playback-stop-symbolic")
        GLib.timeout_add(250, self._count)

    def _count(self):
        if self.pipe:
            self.time.set_text(span(time.monotonic() - self.since))
        return bool(self.pipe)

    def _button(self, text, icon):
        im, lab = self.b.get_child().get_children()
        im.set_from_icon_name(icon, Gtk.IconSize.BUTTON)
        im.set_pixel_size(20)
        lab.set_text(text)
        self.b.get_accessible().set_name(text)

    def _heard(self, _bus, m):
        s = m.get_structure()
        if m.type == Gst.MessageType.ELEMENT and s and s.get_name() == "level":
            db = max(s.get_value("peak"))
            self.levels = self.levels[1:] + [max(0.0, min(1.0, 1 + db / 50))]
            self.wave.queue_draw()
        elif m.type == Gst.MessageType.ERROR:
            path = self.path
            self._over()
            try:
                if os.path.getsize(path) < 300:
                    os.unlink(path)
            except OSError:
                pass
            self.say("The microphone can't be used.")

    def finish(self):
        """Ends the file properly before it is shown."""
        if not self.pipe:
            return
        self.pipe.send_event(Gst.Event.new_eos())
        self.pipe.get_bus().timed_pop_filtered(3 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        self._over()

    def _over(self):
        self.pipe.set_state(Gst.State.NULL)
        self.pipe.get_bus().remove_signal_watch()
        self.pipe = None
        self.levels = [0.0] * 60
        self.wave.queue_draw()
        self.time.set_text("0:00")
        self._button("Record", "audio-input-microphone-symbolic")
        self.fill()

    # -- the recordings

    def fill(self):
        ui.clear(self.list)
        try:
            found = sorted((e for e in os.scandir(folder()) if e.name.endswith(".ogg") and e.path != (self.path if self.pipe else None)), key=lambda e: -e.stat().st_mtime)
        except OSError:
            found = []
        if not found:
            t = ui.label("Recordings are kept in Music > Recordings.", "pk-sub", x=0.5, wrap=True)
            t.set_margin_top(20)
            self.list.pack_start(t, False, False, 0)
        for e in found:
            st = e.stat()
            on = self.playing == e.path
            lead = ui.hexagon(None, "media-playback-stop-symbolic" if on else "media-playback-start-symbolic", 42)
            sub = "Playing" if on else f"{time.strftime('%-d %B, %H:%M', time.localtime(st.st_mtime))}, {max(1, st.st_size // 1024)} KB"
            r = ui.row(e.name[:-4], sub, lead, do=lambda p=e.path: self.play(p))
            more = ui.button("", "view-more-symbolic", lambda p=e.path: self.change(p), "pk-flat", tip=f"Change {e.name[:-4]}")
            self.list.pack_start(ui.line(r, more, grow=0), False, False, 0)
        self.list.show_all()

    def play(self, path):
        was = self.playing
        self.silence()
        if was != path:
            self.player = Gst.ElementFactory.make("playbin")
            self.player.set_property("uri", GLib.filename_to_uri(path))
            bus = self.player.get_bus()
            bus.add_signal_watch()
            bus.connect("message", lambda _b, m: (self.silence(), self.fill()) if m.type in (Gst.MessageType.EOS, Gst.MessageType.ERROR) else None)
            self.player.set_state(Gst.State.PLAYING)
            self.playing = path
        self.fill()

    def silence(self):
        if self.player:
            self.player.set_state(Gst.State.NULL)
            self.player.get_bus().remove_signal_watch()
        self.player, self.playing = None, None

    def change(self, path):
        page = ui.column(8, 14)
        old = os.path.basename(path)[:-4]
        name = ui.entry(old, name="Name")
        page.pack_start(ui.section("Name"), False, False, 0)
        page.pack_start(name, False, False, 0)

        def save():
            new = name.get_text().strip().replace("/", "-").lstrip(".")[:120]
            to = os.path.join(folder(), new + ".ogg")
            if not new or (new != old and os.path.exists(to)):
                self.say("Choose another name." if new else "Write a name first.")
                return
            try:
                os.rename(path, to)
            except OSError as e:
                self.say(f"It couldn't be renamed: {e.strerror}")
            self.back()
            self.fill()

        def delete():
            if self.sure(f"Delete “{old}”?", "Delete"):
                self.silence()
                try:
                    os.unlink(path)
                except OSError as e:
                    self.say(f"It couldn't be deleted: {e.strerror}")
                self.back()
                self.fill()
        name.connect("activate", lambda _e: save())
        page.pack_start(ui.primary("Save", "emblem-ok-symbolic", save), False, False, 6)
        page.pack_start(ui.button("Delete", "edit-delete-symbolic", delete, "destructive-action"), False, False, 0)
        self.show_page(page, "Recording")


def main():
    Gst.init(None)
    ui.main("nexa-recorder", Recorder)
