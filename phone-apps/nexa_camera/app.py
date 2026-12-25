"""Nexa Camera: photos and videos with the device's camera."""
import os
import time

import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
import cairo
from gi.repository import GdkPixbuf, GLib, Gst, GstApp, Gtk  # noqa: F401

from nexa_common import design, phone
from nexa_pocket import ui

LIMIT = 1280  # the picture on the screen; photos are as big as the camera gives


def cameras():
    """[(name, source description)] of what can film."""
    if os.environ.get("NEXA_CAMERA") == "test":
        return [("Test picture", "videotestsrc is-live=true pattern=ball"), ("Test bars", "videotestsrc is-live=true pattern=smpte")]
    mon = Gst.DeviceMonitor.new()
    mon.add_filter("Video/Source", None)
    out, seen = [], set()
    if mon.start():
        for d in mon.get_devices():
            p = d.get_properties()
            path = p and (p.get_string("api.v4l2.path") or p.get_string("device.path"))
            if path and path not in seen:
                seen.add(path)
                out.append((d.get_display_name(), f"v4l2src device={path}"))
        mon.stop()
    return out


def folder(kind):
    which = GLib.UserDirectory.DIRECTORY_VIDEOS if kind == "video" else GLib.UserDirectory.DIRECTORY_PICTURES
    return os.path.join(GLib.get_user_special_dir(which) or os.path.expanduser("~/Videos" if kind == "video" else "~/Pictures"), "Camera")


def new_file(kind):
    d = folder(kind)
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, time.strftime("%Y-%m-%d %H.%M.%S"))
    end = ".webm" if kind == "video" else ".jpg"
    n, path = 1, base + end
    while os.path.exists(path):
        n += 1
        path = f"{base} ({n}){end}"
    return path


class Camera(ui.Window):
    def __init__(self):
        super().__init__("Camera", "nexa-camera")
        self.pipe, self.frame, self.which, self.film, self.after = None, None, 0, None, 0
        self.found = cameras()
        page = ui.column(8)
        self.view = Gtk.DrawingArea()
        self.view.connect("draw", self._draw)
        self.sight = Gtk.Stack()
        self.sight.add_named(self.view, "view")
        again = ui.button("Look again", "view-refresh-symbolic", self.look)
        self.sight.add_named(ui.empty("camera-photo-symbolic", "No camera found", "This device has no camera, or NexaOS doesn't have a driver for it yet.", again), "none")
        page.pack_start(self.sight, True, True, 0)
        self.how = ui.label("", "pk-name", x=0.5)
        page.pack_start(self.how, False, False, 0)
        kinds = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        self.kind = "photo"
        first = None
        for k, name in (("photo", "Photo"), ("video", "Video")):
            b = Gtk.RadioButton.new_with_label_from_widget(first, name)
            first = first or b
            b.set_mode(False)
            b.connect("toggled", lambda b, k=k: b.get_active() and self._kind(k))
            kinds.pack_start(ui.style(b, "pk-pick"), False, False, 0)
        page.pack_start(kinds, False, False, 0)
        self.kinds = kinds
        bar = Gtk.Box(homogeneous=True)
        bar.set_margin_bottom(14)
        self.last = Gtk.Button(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, tooltip_text="Last picture")
        self.last.connect("clicked", lambda _b: self._show_last())
        ui.style(self.last, "pk-flat")
        self.last.get_accessible().set_name("Last picture")
        self.last_file = None
        self.shutter = Gtk.Button(halign=Gtk.Align.CENTER, tooltip_text="Take a photo")
        self.dial = Gtk.DrawingArea()
        self.dial.set_size_request(84, 84)
        self.dial.connect("draw", self._draw_shutter)
        self.shutter.add(self.dial)
        ui.style(self.shutter, "pk-flat")
        self.shutter.get_accessible().set_name("Take a photo")
        self.shutter.connect("clicked", lambda _b: self.shoot())
        side = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.turn = ui.button("", "view-refresh-symbolic", self.next, "pk-flat", tip="Other camera")
        self.wait = ui.style(Gtk.ToggleButton(tooltip_text="Wait 3 seconds first"), "pk-pick")
        self.wait.get_accessible().set_name("Wait 3 seconds first")
        self.wait.add(ui.image("nexa-timer-symbolic"))
        side.pack_start(self.wait, False, False, 0)
        side.pack_start(self.turn, False, False, 0)
        for w in (self.last, self.shutter, side):
            bar.pack_start(w, True, True, 0)
        page.pack_start(bar, False, False, 0)
        self.bar = bar
        self.home(page)
        self._thumb(self._newest())
        self.connect("destroy", lambda _w: self.stop())
        self.connect("window-state-event", lambda *_a: False)
        self.connect("map", lambda _w: self.look())

    # -- the picture

    def look(self):
        self.found = cameras()
        self.which = 0
        self.sight.set_visible_child_name("view" if self.found else "none")
        self.bar.set_sensitive(bool(self.found))
        self.dial.queue_draw()
        self.kinds.set_visible(bool(self.found))
        self.turn.set_sensitive(len(self.found) > 1)
        if self.found:
            self.start()

    def next(self):
        if self.film:
            return
        self.which = (self.which + 1) % len(self.found)
        self.start()

    def stop(self):
        if self.pipe:
            self.pipe.set_state(Gst.State.NULL)
            self.pipe.get_bus().remove_signal_watch()
            self.pipe = None

    def start(self, film=None):
        self.stop()
        src = self.found[self.which][1]
        show = "videoconvert ! video/x-raw,format=BGRx ! appsink name=out emit-signals=true max-buffers=1 drop=true sync=false"
        if film:
            # Sound too, when there's something to hear with.
            mic = "autoaudiosrc" if os.environ.get("NEXA_CAMERA") != "test" else "audiotestsrc is-live=true volume=0.1"
            sound = f"{mic} ! queue ! audioconvert ! audioresample ! opusenc ! mux. " if film["sound"] else ""
            text = (f"{src} ! videoconvert ! tee name=t t. ! queue leaky=downstream ! {show} "
                    f"t. ! queue ! videoconvert ! vp8enc deadline=1 cpu-used=8 target-bitrate=4000000 threads=4 ! webmmux name=mux ! filesink name=file {sound}")
        else:
            text = f"{src} ! {show}"
        try:
            self.pipe = Gst.parse_launch(text)
        except GLib.Error as e:
            self.pipe = None
            self.say(f"The camera can't be used: {e.message}")
            return False
        if film:
            self.pipe.get_by_name("file").set_property("location", film["path"])
        self.pipe.get_by_name("out").connect("new-sample", self._sample)
        bus = self.pipe.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._message)
        self.pipe.set_state(Gst.State.PLAYING)
        return True

    def _sample(self, sink):
        s = sink.emit("pull-sample")
        c = s.get_caps().get_structure(0)
        w, h = c.get_value("width"), c.get_value("height")
        ok, m = s.get_buffer().map(Gst.MapFlags.READ)
        if ok:
            data = bytearray(m.data)
            s.get_buffer().unmap(m)
            self.frame = (data, w, h, len(data) // h)
            GLib.idle_add(self.view.queue_draw)
        return Gst.FlowReturn.OK

    def _message(self, _bus, m):
        if m.type == Gst.MessageType.ERROR:
            e, _d = m.parse_error()
            film, self.film = self.film, None
            self.stop()
            if film and film["sound"]:  # most likely the microphone: film without it
                self.say("There's no microphone: this video has no sound.")
                self._film(False)
                return
            self.say("Another app uses the camera." if "busy" in e.message.lower() else f"The camera stopped: {e.message}", 6)
            self.dial.queue_draw()
        elif m.type == Gst.MessageType.EOS and self.film:
            path = self.film["path"]
            self.film = None
            self.start()
            self._done(path)

    def _draw(self, w, cr):
        a = w.get_allocation()
        f = self.frame
        if not f:
            return False
        data, fw, fh, stride = f
        k = min(a.width / fw, a.height / fh)
        x, y = (a.width - fw * k) / 2, (a.height - fh * k) / 2
        r = 22
        cr.new_sub_path()
        for cx, cy, a0 in ((x + fw * k - r, y + r, -1.5708), (x + fw * k - r, y + fh * k - r, 0), (x + r, y + fh * k - r, 1.5708), (x + r, y + r, 3.1416)):
            cr.arc(cx, cy, r, a0, a0 + 1.5708)
        cr.close_path()
        cr.clip()
        cr.translate(x, y)
        cr.scale(k, k)
        cr.set_source_surface(cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, fw, fh, stride), 0, 0)
        cr.paint()
        return False

    def _draw_shutter(self, _w, cr):
        def shape(r):
            if phone.on():
                if self.film and r < 20:  # stop
                    phone.round_square(cr, 42 - r, 42 - r, 2 * r)
                    return
                cr.new_path()
                cr.arc(42, 42, r, 0, 7)
                return
            pts = design.hex_points(42, 42, r)
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            cr.close_path()
        cr.set_line_join(1)
        there = 1 if self.found else 0.25  # nothing to take a photo with
        cr.set_source_rgba(1, 1, 1, there)
        cr.set_line_width(4)
        shape(37)
        cr.stroke()
        cr.set_source_rgba(*((0.95, 0.26, 0.32) if self.kind == "video" else (1, 1, 1)), there)
        shape(16 if self.film else 28)
        cr.fill()
        return False

    # -- taking

    def _kind(self, k):
        self.kind = k
        self.shutter.set_tooltip_text("Take a photo" if k == "photo" else "Film")
        self.shutter.get_accessible().set_name("Take a photo" if k == "photo" else "Film")
        self.dial.queue_draw()

    def shoot(self):
        if self.film:
            self._film_stop()
            return
        if self.after:
            GLib.source_remove(self.after)
            self.after = 0
            self.how.set_text("")
            return
        do = self._photo if self.kind == "photo" else lambda: self._film(True)
        if not self.wait.get_active():
            do()
            return
        left = [3]

        def tick():
            left[0] -= 1
            self.how.set_text(str(left[0]) if left[0] else "")
            if left[0]:
                return True
            self.after = 0
            do()
            return False
        self.how.set_text("3")
        self.after = GLib.timeout_add(1000, tick)

    def _photo(self):
        if not self.frame:
            self.say("The camera isn't ready yet.")
            return
        data, w, h, stride = self.frame
        surface = cairo.ImageSurface.create_for_data(bytearray(data), cairo.FORMAT_RGB24, w, h, stride)
        from gi.repository import Gdk
        try:
            path = new_file("photo")
            Gdk.pixbuf_get_from_surface(surface, 0, 0, w, h).savev(path, "jpeg", ["quality"], ["92"])
        except (OSError, GLib.Error) as e:
            self.say(f"The photo couldn't be saved: {getattr(e, 'strerror', None) or getattr(e, 'message', '')}")
            return
        self._done(path)

    def _film(self, sound):
        try:
            path = new_file("video")
        except OSError as e:
            self.say(f"The video can't be saved: {e.strerror}")
            return
        self.film = {"path": path, "sound": sound, "from": time.monotonic()}
        if not self.start(self.film):
            self.film = None
            return
        self.kinds.set_sensitive(False)
        self.turn.set_sensitive(False)
        self.dial.queue_draw()
        GLib.timeout_add(300, self._film_text)

    def _film_text(self):
        if not self.film:
            self.how.set_text("")
            self.kinds.set_sensitive(True)
            self.turn.set_sensitive(len(self.found) > 1)
            self.dial.queue_draw()
            return False
        s = int(time.monotonic() - self.film["from"])
        self.how.set_text(f"● {s // 60}:{s % 60:02}")
        return True

    def _film_stop(self):
        """The file is finished (its index written) before it counts as done."""
        self.pipe.send_event(Gst.Event.new_eos())

    def _done(self, path):
        self._thumb(path)
        self.say(f"Saved in {os.path.basename(os.path.dirname(os.path.dirname(path)))} > Camera.", 2)

    # -- the last one

    def _newest(self):
        best = (0, None)
        for kind in ("photo", "video"):
            try:
                for e in os.scandir(folder(kind)):
                    if e.name.endswith((".jpg", ".webm")):
                        best = max(best, (e.stat().st_mtime, e.path))
            except OSError:
                pass
        return best[1]

    def _thumb(self, path):
        self.last_file = path
        if self.last.get_child():
            self.last.remove(self.last.get_child())
        w = ui.image("video-x-generic-symbolic" if path and path.endswith(".webm") else "image-x-generic-symbolic", 30)
        if path and path.endswith(".jpg"):
            try:
                k = self.get_scale_factor()
                p = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 52 * k, 52 * k, True)
                from gi.repository import Gdk
                w = Gtk.Image.new_from_surface(Gdk.cairo_surface_create_from_pixbuf(p, k, None))
            except GLib.Error:
                pass
        self.last.add(w)
        self.last.set_sensitive(bool(path))
        self.last.show_all()

    def _show_last(self):
        if self.last_file and os.path.exists(self.last_file):
            from gi.repository import Gio
            try:
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(self.last_file).get_uri(), None)
            except GLib.Error:
                self.say("No app can open it.")


def main():
    Gst.init(None)
    ui.main("nexa-camera", Camera)
