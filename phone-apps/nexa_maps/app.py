"""Nexa Maps: a map to look around on, places by name, the ones you keep, and
the way there by car. Everything comes from OpenStreetMap while it is open
(world.py); what you have looked at stays for later without internet."""
import math
import threading

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from nexa_common import phone
from nexa_pocket import ui
from nexa_maps import world

CSS = """
.mp-bar { background-color: @nexa_bg_deep; border-radius: 26px; padding: 5px; box-shadow: 0 2px 10px rgba(0,0,0,0.35); }
.mp-bar entry { background: none; background-color: transparent; border: none; box-shadow: none; min-height: 42px; }
.mp-card { background-color: @nexa_bg_deep; border-radius: 28px; padding: 14px 16px; box-shadow: 0 2px 14px rgba(0,0,0,0.4); }
.mp-round { background-image: none; background-color: @nexa_bg_deep; color: @nexa_text_strong; border: none; border-radius: 999px; min-width: 46px; min-height: 46px; padding: 0; box-shadow: 0 2px 8px rgba(0,0,0,0.35); }
.mp-whose { background-color: rgba(255,255,255,0.82); border-radius: 8px; padding: 2px 7px; margin: 0; min-height: 0; border: none; box-shadow: none; background-image: none; }
.mp-whose label { color: #333333; font-size: 11px; font-weight: 500; }
"""
SQUARE = 256
LAND = (0.949, 0.937, 0.914)
BLUE, RED, GREEN = (0.12, 0.42, 0.95), (0.90, 0.20, 0.27), (0.13, 0.62, 0.38)


class Map(Gtk.DrawingArea):
    """The map itself: x, y (0 to 1, world.flat) in the middle, at a zoom."""

    def __init__(self, tapped, held, moved, state):
        super().__init__()
        self.x, self.y, self.z = 0.5, 0.42, 2.0
        self.tapped, self.held, self.moved = tapped, held, moved
        self.pins, self.line = [], None      # [(lat, lon, colour)], [(x, y)]
        self.seen, self.order = {}, []       # key -> pixbuf; the last used last
        self.pictures = world.Pictures(lambda k, p: GLib.idle_add(self._got, k, p), lambda why: GLib.idle_add(state, why))
        self._drag = self._pinch = None
        self._hold_id = self._fly_id = 0
        self._speed = (0.0, 0.0)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_can_focus(True)
        self.get_accessible().set_name("Map")
        M = Gdk.EventMask
        self.add_events(M.BUTTON_PRESS_MASK | M.BUTTON_RELEASE_MASK | M.BUTTON1_MOTION_MASK | M.SCROLL_MASK | M.SMOOTH_SCROLL_MASK | M.TOUCH_MASK | M.KEY_PRESS_MASK)
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._press)
        self.connect("motion-notify-event", self._motion)
        self.connect("button-release-event", self._release)
        self.connect("scroll-event", self._scroll)
        self.connect("key-press-event", self._key)
        self.connect("size-allocate", lambda *_a: self.ask())
        self.two = Gtk.GestureZoom.new(self)
        self.two.connect("begin", self._two_begin)
        self.two.connect("scale-changed", self._two)
        self.two.connect("end", lambda *_a: setattr(self, "_pinch", None))

    # -- where things are on the screen

    def size(self):
        return max(1, self.get_allocated_width()), max(1, self.get_allocated_height())

    def world_px(self):
        return SQUARE * 2 ** self.z

    def at(self, sx, sy):
        """The (lat, lon) under a point of the screen."""
        w, h = self.size()
        return world.round_(self.x + (sx - w / 2) / self.world_px(), self.y + (sy - h / 2) / self.world_px())

    def on_screen(self, x, y):
        w, h = self.size()
        dx = (x - self.x + 0.5) % 1 - 0.5   # the shorter way round
        return w / 2 + dx * self.world_px(), h / 2 + (y - self.y) * self.world_px()

    # -- moving

    def put(self, x, y, z=None):
        if z is not None:
            self.z = max(1.0, min(float(world.LAST), z))
        self.x, self.y = x % 1, max(0.0, min(1.0, y))
        self.queue_draw()
        self.ask()
        self.moved()

    def fly(self, x, y, z):
        """Go there, in a third of a second."""
        self.stop()
        if not self.get_mapped():
            return self.put(x, y, z)
        x0, y0, z0, start = self.x, self.y, self.z, GLib.get_monotonic_time()
        dx = (x - x0 + 0.5) % 1 - 0.5
        near = max(abs(dx), abs(y - y0)) * SQUARE * 2 ** min(z0, z) < 3000

        def step(_w, _clock):
            t = min(1.0, (GLib.get_monotonic_time() - start) / 340000)
            e = 1 - (1 - t) ** 3
            if near:
                # As fast on the screen at every zoom.
                a = e if abs(z - z0) < 0.01 else (1 - 2 ** (-(z - z0) * e)) / (1 - 2 ** -(z - z0))
                self.put(x0 + dx * a, y0 + (y - y0) * a, z0 + (z - z0) * e)
            if t >= 1:
                self._fly_id = 0
                self.put(x, y, z)
                return False
            return True
        self._fly_id = self.add_tick_callback(step)

    def stop(self):
        if self._fly_id:
            self.remove_tick_callback(self._fly_id)
            self._fly_id = 0

    def zoom(self, by, sx=None, sy=None, soft=True):
        """Closer or further; the point under (sx, sy) stays where it is."""
        w, h = self.size()
        sx, sy = w / 2 if sx is None else sx, h / 2 if sy is None else sy
        z = max(1.0, min(float(world.LAST), self.z + by))
        gone = (1 / self.world_px() - 1 / (SQUARE * 2 ** z))
        (self.fly if soft else self.put)(self.x + (sx - w / 2) * gone, self.y + (sy - h / 2) * gone, z)

    def _press(self, _w, e):
        self.grab_focus()
        self.stop()
        if e.button != 1:
            if e.button == 3:
                self.held(*self.at(e.x, e.y))
            return True
        if e.type == Gdk.EventType._2BUTTON_PRESS:
            self.zoom(1, e.x, e.y)
            self._drag = None
        elif e.type == Gdk.EventType.BUTTON_PRESS:
            self._drag = [e.x, e.y, e.x, e.y, False]
            self._speed, self._last = (0.0, 0.0), e.time
            self._unhold()
            self._hold_id = GLib.timeout_add(550, self._hold)
        return True

    def _hold(self):
        self._hold_id = 0
        if self._drag and not self._drag[4] and not self._pinch:
            sx, sy = self._drag[:2]
            self._drag = None
            self.held(*self.at(sx, sy))
        return False

    def _unhold(self):
        if self._hold_id:
            GLib.source_remove(self._hold_id)
            self._hold_id = 0

    def _motion(self, _w, e):
        d = self._drag
        if not d or self._pinch:
            return True
        if not d[4] and math.hypot(e.x - d[0], e.y - d[1]) < 8:
            return True
        if not d[4]:
            d[4] = True
            self._unhold()
        dt = max(1, e.time - self._last)
        now = ((e.x - d[2]) / dt, (e.y - d[3]) / dt)
        self._speed = tuple(0.6 * a + 0.4 * b for a, b in zip(now, self._speed))
        self._last = e.time
        px = self.world_px()
        self.put(self.x - (e.x - d[2]) / px, self.y - (e.y - d[3]) / px)
        d[2], d[3] = e.x, e.y
        return True

    def _release(self, _w, e):
        self._unhold()
        d, self._drag = self._drag, None
        if not d or self._pinch or e.button != 1:
            return True
        if not d[4]:
            self.tapped(e.x, e.y)
        elif e.time - self._last < 60 and math.hypot(*self._speed) > 0.25:
            # Thrown: it glides on and comes to rest.
            px = self.world_px()
            self.fly(self.x - self._speed[0] * 150 / px, self.y - self._speed[1] * 150 / px, self.z)
        return True

    def _scroll(self, _w, e):
        ok, _dx, dy = e.get_scroll_deltas()
        by = -dy * 0.5 if ok else {Gdk.ScrollDirection.UP: 0.5, Gdk.ScrollDirection.DOWN: -0.5}.get(e.direction, 0)
        if by:
            self.stop()
            self.zoom(by, e.x, e.y, soft=False)
        return True

    def _two_begin(self, g, _seq):
        ok, cx, cy = g.get_bounding_box_center()
        if ok:
            self.stop()
            self._unhold()
            self._drag, self._pinch = None, (self.z, cx, cy)

    def _two(self, g, scale):
        if not self._pinch or scale <= 0:
            return
        ok, cx, cy = g.get_bounding_box_center()
        z, ox, oy = self._pinch
        if ok:  # both fingers moving take the map along
            px = self.world_px()
            self.x, self.y = self.x - (cx - ox) / px, self.y - (cy - oy) / px
            self._pinch = (z, cx, cy)
            self.zoom(z + math.log2(scale) - self.z, cx, cy, soft=False)

    def _key(self, _w, e):
        step = 80 / self.world_px()
        go = {Gdk.KEY_Left: (-step, 0), Gdk.KEY_Right: (step, 0), Gdk.KEY_Up: (0, -step), Gdk.KEY_Down: (0, step)}.get(e.keyval)
        if go:
            self.put(self.x + go[0], self.y + go[1])
        elif e.keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom(1)
        elif e.keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom(-1)
        elif e.keyval in (Gdk.KEY_Return, Gdk.KEY_space):  # what is in the middle
            self.held(*world.round_(self.x, self.y))
        else:
            return False
        return True

    # -- the pictures

    def squares(self):
        """[(key, x, y, side)] on the screen now, the middle first."""
        z = max(0, min(world.LAST, round(self.z)))
        n, side = 2 ** z, self.world_px() / 2 ** z
        w, h = self.size()
        left, top = self.x * n - w / 2 / side, self.y * n - h / 2 / side
        out = []
        for ty in range(max(0, math.floor(top)), min(n, math.ceil(top + h / side))):
            for tx in range(math.floor(left), math.ceil(left + w / side)):
                out.append(((z, tx % n, ty), (tx - left) * side, (ty - top) * side, side))
        out.sort(key=lambda s: math.hypot(s[1] + side / 2 - w / 2, s[2] + side / 2 - h / 2))
        return out

    def ask(self):
        """Those not here yet, once the map has rested a moment."""
        if not getattr(self, "_ask_id", 0):
            self._ask_id = GLib.timeout_add(120, self._ask)

    def _ask(self):
        self._ask_id = 0
        if self.get_mapped() and not self._fly_id:
            self.pictures.want(list(dict.fromkeys(k for k, *_r in self.squares() if self._picture(k) is None or self.pictures.old(k))))
        elif self._fly_id:
            self.ask()
        return False

    def _picture(self, key):
        got = self.seen.get(key)
        if got is None:
            got = self._load(key, self.pictures.path(key))
        return got

    def _load(self, key, path):
        try:
            got = GdkPixbuf.Pixbuf.new_from_file(path)
        except GLib.Error:
            return None
        if key not in self.seen:
            self.order.append(key)
        self.seen[key] = got
        while len(self.order) > 160:
            self.seen.pop(self.order.pop(0), None)
        return got

    def _got(self, key, path):
        self._load(key, path)
        self.queue_draw()
        return False

    def _draw(self, _w, cr):
        cr.set_source_rgb(*LAND)
        cr.paint()
        for key, x, y, side in self.squares():
            pic = self._picture(key)
            cut = 1
            up = key
            while pic is None and up[0] > 0 and cut < 32:  # a piece of the one further out, meanwhile
                up, cut = (up[0] - 1, up[1] // 2, up[2] // 2), cut * 2
                pic = self.seen.get(up)
            if pic is None:
                continue
            cr.save()
            # Whole pixels: no lines between the squares.
            x0, y0, x1, y1 = math.floor(x), math.floor(y), math.ceil(x + side), math.ceil(y + side)
            cr.rectangle(x0, y0, x1 - x0, y1 - y0)
            cr.clip()
            big = side * cut / pic.get_width()
            cr.translate(x - (key[1] % cut) * side, y - (key[2] % cut) * side)
            cr.scale(big, big)
            Gdk.cairo_set_source_pixbuf(cr, pic, 0, 0)
            cr.get_source().set_extend(3)  # the edge's own colour outside it
            cr.paint()
            cr.restore()
        if self.line:
            pts = [self.on_screen(*p) for p in self.line]
            cr.set_line_join(1)
            cr.set_line_cap(1)
            for width, rgb in ((9, (1, 1, 1)), (5.5, BLUE)):
                cr.move_to(*pts[0])
                for p in pts[1:]:
                    cr.line_to(*p)
                cr.set_source_rgb(*rgb)
                cr.set_line_width(width)
                cr.stroke()
        for lat, lon, rgb in self.pins:
            px, py = self.on_screen(*world.flat(lat, lon))
            pin(cr, px, py, rgb)
        return False


def pin(cr, x, y, rgb):
    """A hexagon on a point."""
    r = 15
    cy = y - 27
    pts = [(x + r * math.sin(math.pi / 3 * i), cy - r * math.cos(math.pi / 3 * i)) for i in range(6)]
    cr.set_line_join(1)
    cr.move_to(x, y)
    cr.line_to(*pts[2])
    cr.line_to(*pts[1])
    cr.line_to(*pts[0])
    cr.line_to(*pts[5])
    cr.line_to(*pts[4])
    cr.close_path()
    cr.set_source_rgb(1, 1, 1)
    cr.set_line_width(5)
    cr.stroke_preserve()
    cr.set_source_rgb(*rgb)
    cr.set_line_width(2)
    cr.stroke_preserve()
    cr.fill()
    cr.arc(x, cy, 5, 0, 2 * math.pi)
    cr.set_source_rgb(1, 1, 1)
    cr.fill()


class Maps(ui.Window):
    def __init__(self):
        self.card = None      # what is open at the bottom: a function that closes it
        super().__init__("Maps", "nexa-maps")
        css = Gtk.CssProvider()
        css.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 5)
        self.kept = world.load()
        self.turn = 0         # an answer that comes after another question is dropped
        self.why = None
        over = Gtk.Overlay()
        self.map = Map(self._tapped, self._what, self._moved, self._state)
        over.add(self.map)

        bar = ui.style(Gtk.Box(spacing=2, valign=Gtk.Align.START, margin=10), "mp-bar")
        self.find = ui.entry("", "Search for a place", name="Search for a place")
        self.find.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic")
        self.find.connect("activate", lambda e: self.search(e.get_text()))
        bar.pack_start(self.find, True, True, 0)
        bar.pack_start(ui.button("", "starred-symbolic", self.saved, "pk-flat", tip="Your places"), False, False, 4)
        over.add_overlay(bar)

        near = ui.column(8)
        near.set_halign(Gtk.Align.END)
        near.set_valign(Gtk.Align.CENTER)
        near.set_margin_end(10)
        near.pack_start(ui.button("", "list-add-symbolic", lambda: self.map.zoom(1), "mp-round", tip="Closer"), False, False, 0)
        near.pack_start(ui.button("", "list-remove-symbolic", lambda: self.map.zoom(-1), "mp-round", tip="Further away"), False, False, 0)
        over.add_overlay(near)

        foot = ui.column(6)
        foot.set_valign(Gtk.Align.END)
        whose = ui.button(world.WHOSE, None, lambda: ui.start("nexa-browser", "https://www.openstreetmap.org/copyright"), "mp-whose")
        whose.set_halign(Gtk.Align.END)
        whose.set_margin_end(8)
        whose.set_margin_bottom(6)
        foot.pack_start(whose, False, False, 0)
        self.sheet = ui.style(ui.column(8), "mp-card")
        self.sheet.set_margin_start(8)
        self.sheet.set_margin_end(8)
        self.sheet.set_margin_bottom(8)
        self.sheet.set_no_show_all(True)
        foot.pack_start(self.sheet, False, False, 0)
        over.add_overlay(foot)
        over.set_overlay_pass_through(foot, True)
        self.home(over)
        self.toast.set_valign(Gtk.Align.START)  # not over the card
        self.toast.set_margin_top(62)

        if self.kept["at"]:
            self.map.put(*self.kept["at"])
        else:
            here = world.zone_place()
            if here:
                self.map.put(*world.flat(*here), 11)
        self.connect("delete-event", lambda *_a: self._keep() and False)
        self.connect("map", lambda *_a: self.map.grab_focus())
        self._pins()

    def open(self, args):
        """A place another app hands over (geo:...), or its name."""
        got = world.geo(args[0])
        if isinstance(got, dict):
            self.show_place(got)
        elif got:
            self.search(got)

    # -- the first page and what lies over it

    def _head(self):
        super()._head()
        if self.card and not self.pages:
            phone.set_back(self, self.back, None)

    def back(self, *a):
        if self.pages:
            super().back(*a)
        elif self.card:
            self.card()

    def _key(self, w, e):
        if e.keyval == Gdk.KEY_Escape and self.card and not self.pages:
            self.back()
            return True
        return super()._key(w, e)

    def _put_card(self, *widgets, close=None):
        ui.clear(self.sheet)
        for x in widgets:
            self.sheet.pack_start(x, False, False, 0)
            x.show_all()
        self.sheet.show()
        self.card = close or self._no_card
        self._head()

    def _no_card(self):
        self.turn += 1
        ui.clear(self.sheet)
        self.sheet.hide()
        self.card = None
        self.map.line = None
        self.place = None
        self._pins()
        self._head()

    def _pins(self, *more):
        self.map.pins = [(p["lat"], p["lon"], GREEN) for p in self.kept["saved"]] + list(more)
        self.map.queue_draw()

    def _moved(self):
        self.kept["at"] = [self.map.x, self.map.y, self.map.z]

    def _keep(self):
        try:
            world.save(self.kept)
        except OSError:
            self.say("That couldn't be saved.")
        return True

    def _state(self, why):
        """The pictures stopped coming, or come again."""
        if why and why != self.why:
            self.say(why + (" You can look at what was opened before." if why == world.NOBODY else ""))
        self.why = why
        return False

    def ask(self, work, then, fail=None):
        """work() on a thread, then its answer here, unless something else was asked since."""
        self.turn += 1
        mine = self.turn

        def run():
            try:
                got, why = work(), None
            except world.MapError as e:
                got, why = None, str(e)

            def done():
                if mine == self.turn:
                    then(got) if why is None else (fail or self.say)(why)
                return False
            GLib.idle_add(done)
        threading.Thread(target=run, daemon=True).start()

    # -- places

    def search(self, words, title=None, picked=None):
        """A page of the places with this name."""
        words = words.strip()
        if not words:
            return
        picked = picked or self.show_place
        page = ui.column(0, 8)
        page.pack_start(ui.label("Looking…", "pk-sub", x=0.5), False, False, 24)
        self.show_page(ui.scroll(page), title or words, on_back=self._forget)

        def found(places):
            ui.clear(page)
            for p in places:
                page.pack_start(ui.row(p["name"], p["where"], ui.face(None, "find-location-symbolic", 42, (0.80, 0.24, 0.33)), do=lambda p=p: self._pick(p, picked)), False, False, 0)
            if not places:
                page.pack_start(ui.empty("system-search-symbolic", "Nothing with that name", "Try fewer words, or add the town."), False, False, 30)
            page.show_all()

        def failed(why):
            ui.clear(page)
            page.pack_start(ui.empty("system-search-symbolic", "That didn't work", why, ui.button("Try again", None, lambda: (self.back(), self.search(words, title, picked)))), False, False, 30)
            page.show_all()
        near = world.round_(self.map.x, self.map.y) if self.map.z > 7 else None
        self.ask(lambda: world.find(words, near), found, failed)

    def _forget(self):
        self.turn += 1

    def _pick(self, p, then):
        while self.pages:
            super().back()
        then(p)

    def show_place(self, p):
        """On the map, with what can be done with it."""
        self.place = p
        self.find.set_text("")
        self.map.line = None
        w, h = self.map.size()
        x, y, z = world.fit(p["box"], w * 0.8, h * 0.45) if p.get("box") else (*world.flat(p["lat"], p["lon"]), max(15.0, self.map.z))
        if p.get("box"):
            x, y = world.flat(p["lat"], p["lon"])
        self.map.fly(x, y + h * 0.10 / (SQUARE * 2 ** z), z)
        self._place_card(p)

    def _place_card(self, p):
        self._pins((p["lat"], p["lon"], RED))
        saved = self._saved(p)
        save = ui.button("Remove" if saved else "Save", "starred-symbolic", lambda: self._save(p))
        self._put_card(
            ui.line(ui.label(p["name"], "pk-name", wrap=True, lines=2), ui.button("", "window-close-symbolic", self._no_card, "pk-flat", tip="Close"), grow=0),
            ui.label(p["where"], "pk-sub", wrap=True, lines=3),
            ui.line(ui.primary("Directions", "go-next-symbolic", lambda: self.start_from(p)), save, spacing=8, grow=0))

    def _saved(self, p):
        return next((s for s in self.kept["saved"] if abs(s["lat"] - p["lat"]) < 1e-5 and abs(s["lon"] - p["lon"]) < 1e-5), None)

    def _save(self, p):
        there = self._saved(p)
        if there:
            self.kept["saved"].remove(there)
        else:
            self.kept["saved"].insert(0, {k: p[k] for k in ("name", "where", "lat", "lon")})
        self._keep()
        self.say("Removed from your places" if there else "Saved. The star at the top has your places.")
        self._place_card(p)

    def saved(self):
        page = ui.column(0, 8)
        for p in self.kept["saved"]:
            page.pack_start(ui.row(p["name"], p["where"], ui.face(None, "starred-symbolic", 42, GREEN), do=lambda p=p: self._pick(p, self.show_place)), False, False, 0)
        if not self.kept["saved"]:
            page.pack_start(ui.empty("starred-symbolic", "No saved places yet", "Search for a place, or hold a finger on the map, then choose Save."), False, False, 30)
        self.show_page(ui.scroll(page), "Saved places")

    def _tapped(self, sx, sy):
        """A saved place's pin opens it; anywhere else closes what is open."""
        for p in self.kept["saved"]:
            x, y = self.map.on_screen(*world.flat(p["lat"], p["lon"]))
            if abs(sx - x) < 22 and -8 < y - sy < 50:
                self.place = p
                self._place_card(p)
                return
        if self.card and not self.map.line:
            self._no_card()

    def _what(self, lat, lon):
        """A finger held on the map: what is there?"""
        spot = {"name": "This spot", "where": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon}
        self.map.line = None
        self.place = spot
        self._place_card(spot)

        def named(p):
            self.place = p
            self._place_card(p)
        self.ask(lambda: world.what_is(lat, lon), named)

    # -- the way there

    def start_from(self, to):
        """There is no GPS yet: you say where you start."""
        page = ui.column(6, 12)
        page.pack_start(ui.section("Where do you start?"), False, False, 0)
        e = ui.entry("", "A place, street or town", name="Where do you start?")
        look = lambda: self.search(e.get_text(), "Start from", lambda a: self.way(a, to))  # noqa: E731
        e.connect("activate", lambda _e: look())
        page.pack_start(ui.line(e, ui.primary("Search", None, look), grow=0), False, False, 0)
        last = self.kept["start"]
        picks = ([last] if last else []) + [p for p in self.kept["saved"] if not last or p["name"] != last["name"]]
        for p in [p for p in picks if abs(p["lat"] - to["lat"]) + abs(p["lon"] - to["lon"]) > 1e-5]:
            page.pack_start(ui.row(p["name"], p["where"], ui.face(None, "document-open-recent-symbolic" if p is last else "starred-symbolic", 42, BLUE if p is last else GREEN),
                                   do=lambda p=p: self._pick(p, lambda a: self.way(a, to))), False, False, 0)
        self.show_page(ui.scroll(page), f"To {to['name']}")
        e.grab_focus()

    def way(self, a, to):
        self.kept["start"] = {k: a[k] for k in ("name", "where", "lat", "lon")}
        self._keep()
        self._put_card(ui.label("Looking for the way…", "pk-name"), ui.label(f"{a['name']} to {to['name']}", "pk-sub", wrap=True, lines=2), close=lambda: self._back_to(to))

        def failed(why):
            self._put_card(ui.label(why, "pk-name", wrap=True), ui.button("Back", None, lambda: self._back_to(to)), close=lambda: self._back_to(to))
        self.ask(lambda: world.way(a, to), lambda r: self._show_way(r, a, to), failed)

    def _back_to(self, to):
        self.turn += 1
        self.show_place(to)

    def _show_way(self, r, a, to):
        self.route = r
        self.map.line = [world.flat(*p) for p in r["line"]]
        self._pins((a["lat"], a["lon"], BLUE), (to["lat"], to["lon"], RED))
        self._put_card(
            ui.line(ui.label(r["long"], "pk-big"), ui.label(r["far"], "pk-name"), ui.button("", "window-close-symbolic", self._no_card, "pk-flat", tip="Close"), spacing=12, grow=1),
            ui.label(f"By car, {a['name']} to {to['name']}. Traffic isn't counted.", "pk-sub", wrap=True, lines=3),
            ui.line(ui.primary("Steps", "view-list-symbolic", lambda: self.steps(r, to)), ui.button("Other way round", None, lambda: self.way(to, a)), spacing=8, grow=0),
            close=lambda: self._back_to(to))
        w, h = self.map.size()
        x, y, z = world.fit(r["line"], w * 0.80, h * 0.42)
        self.map.fly(x, y + h * 0.10 / (SQUARE * 2 ** z), z)

    def steps(self, r, to):
        page = ui.column(0, 8)
        for s in r["steps"]:
            page.pack_start(ui.row(s["text"], s["far"], ui.face(None, s["icon"], 42, BLUE), do=lambda s=s: self._step(s), whole=True), False, False, 0)
        self.show_page(ui.scroll(page), f"To {to['name']}")

    def _step(self, s):
        super().back()
        x, y = world.flat(s["lat"], s["lon"])
        self.map.fly(x, y + self.map.size()[1] * 0.10 / (SQUARE * 2 ** 17), 17)


def main():
    ui.main("nexa-maps", Maps)
