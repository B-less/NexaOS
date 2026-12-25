"""Nexa Phone: the keypad, the last calls and the people."""
import time

from gi.repository import Gdk, GLib, Gtk

from nexa_pocket import data, people, telephony, ui

KEYS = (("1", ""), ("2", "ABC"), ("3", "DEF"), ("4", "GHI"), ("5", "JKL"), ("6", "MNO"), ("7", "PQRS"), ("8", "TUV"), ("9", "WXYZ"), ("*", ""), ("0", "+"), ("#", ""))
KINDS = {"out": ("Called", "go-up-symbolic"), "in": ("Answered", "go-down-symbolic"), "missed": ("Missed", "nexa-call-end-symbolic")}


def ago(at):
    t, now = time.localtime(at), time.localtime()
    if t[:3] == now[:3]:
        return time.strftime("%H:%M", t)
    if (time.time() - at) < 6 * 86400:
        return time.strftime("%a %H:%M", t)
    return time.strftime("%-d %b", t)


def lasted(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m // 60}:{m % 60:02}:{s:02}" if m >= 60 else f"{m}:{s:02}"


KEY, GAP = 72, (26, 8)  # round keys, and the space between them (across, down)


class Phone(ui.Window):
    def __init__(self):
        super().__init__("Phone", "nexa-phone")
        self.number = ""
        self.live = None         # the call on the screen
        self.recent = ui.column(0, 6)
        self.people = people.People(self, lambda c: people.show(self, c["id"], self.people.fill))
        self.people.top.pack_start(ui.button("", "list-add-symbolic", lambda: people.edit(self, None, self.people.fill), tip="New contact"), False, False, 0)
        self.tabs((("Keypad", "view-grid-symbolic", self._keypad()), ("Recent", "document-open-recent-symbolic", ui.scroll(self.recent)),
                   ("Contacts", "avatar-default-symbolic", self.people)))
        self.on_tab = lambda n: self.fill() if n == "Recent" else self.people.fill() if n == "Contacts" else None
        self.connect("key-press-event", self._typed)
        self.line = telephony.Line(self._call, None, self._line)
        self._line()
        self.fill()
        self._seen = data.version()
        self.every(2, self._look)
        for c in self.line.now():
            self._call(c)

    def _look(self):
        v = data.version()
        if v != self._seen:
            self._seen = v
            self.fill()
        return True

    # -- the keypad

    def _keypad(self):
        page = ui.column(8, 14)
        self.note = ui.label("", "pk-sub", x=0.5, wrap=True)
        self.note.set_justify(Gtk.Justification.CENTER)
        page.pack_start(self.note, False, False, 0)
        self.shown = ui.label("", "pk-big", x=0.5)
        self.shown.set_ellipsize(1)  # the end of a long number stays in view
        self.match = ui.label("", "pk-sub", x=0.5)
        middle = ui.column(2)
        middle.set_valign(Gtk.Align.CENTER)
        middle.pack_start(self.shown, False, False, 0)
        middle.pack_start(self.match, False, False, 0)
        page.pack_start(middle, True, True, 0)
        # Call stands under the 0, in the same columns as the keys.
        keys = self._keys(self.press)
        page.pack_start(keys, False, False, 0)
        self.add_b = ui.button("", "list-add-symbolic", self.keep, tip="Add to contacts")
        self.del_b = ui.button("", "nexa-backspace-symbolic", lambda: self.show_number(self.number[:-1]), tip="Delete the last digit")
        hold = Gtk.GestureLongPress.new(self.del_b)
        hold.connect("pressed", lambda *_a: self.show_number(""))
        self._hold = hold
        go = ui.button("", "nexa-call-symbolic", self.dial, "pk-yes", tip="Call")
        go.get_child().get_children()[0].set_pixel_size(30)
        for x, b in enumerate((self.add_b, go, self.del_b)):
            b.set_size_request(KEY, KEY)
            keys.attach(ui.style(b, "pk-key", *([] if b is go else ["side"])), x, 4, 1, 1)
        return page

    def _keys(self, press, size=KEY):
        grid = Gtk.Grid(row_spacing=GAP[1], column_spacing=GAP[0], halign=Gtk.Align.CENTER)
        for i, (k, letters) in enumerate(KEYS):
            b = Gtk.Button()
            box = ui.column(0)
            box.set_valign(Gtk.Align.CENTER)
            box.pack_start(ui.label(k, "pk-digit", x=0.5), False, False, 0)
            if letters:
                box.pack_start(ui.label(letters, "pk-letters", x=0.5), False, False, 0)
            b.add(box)
            b.set_size_request(size, size)
            b.get_accessible().set_name(k)
            b.connect("clicked", lambda _b, k=k: press(k))
            if k == "0":
                h = Gtk.GestureLongPress.new(b)
                h.connect("pressed", lambda g, *_a: (g.set_state(Gtk.EventSequenceState.CLAIMED), press("+")))
                b._hold = h
            grid.attach(ui.style(b, "pk-key"), i % 3, i // 3, 1, 1)
        return grid

    def _typed(self, _w, e):
        if self.live or self.pages or self.first != "Keypad":
            return False
        ch = chr(Gdk.keyval_to_unicode(e.keyval) or 0)
        if ch in "0123456789*#+" and ch != "\0" and not e.state & Gdk.ModifierType.CONTROL_MASK:
            self.press(ch)
        elif e.keyval == Gdk.KEY_BackSpace:
            self.show_number(self.number[:-1])
        elif e.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.dial()
        else:
            return False
        return True

    def press(self, k):
        if len(self.number) < 40 and (k != "+" or not self.number):
            self.show_number(self.number + k)

    def show_number(self, n):
        self.number = n
        self.shown.set_text(data.pretty(n))
        c = data.who(n) if len(n) > 5 else None
        self.match.set_text(c["name"] if c else "")
        self.add_b.set_sensitive(bool(n) and not c)
        self.del_b.set_sensitive(bool(n))

    def keep(self):
        people.edit(self, {"mobile": self.number}, lambda: self.show_number(self.number))

    def _line(self):
        p = self.line.problem if hasattr(self, "line") else ""
        self.note.set_text(p + (" You can still keep your contacts here." if p == telephony.NO_MODEM else "") if p else "")
        self.show_number(self.number)

    def open(self, args):
        """A number to put on the keypad (tel: links too); nothing is called
        before the person presses Call."""
        if args[0] == "--call":  # nexa-remind: a call is coming in or was answered
            for c in self.line.now():
                self._call(c)
            return
        if args[0] == "--recent":
            self.tab("Recent")
            return
        n = args[0][4:] if args[0].lower().startswith("tel:") else args[0]
        n = data.dial(n.split(";")[0])
        if n:
            self.tab("Keypad")
            self.show_number(n)

    def dial(self):
        n = data.dial(self.number)
        if not n:
            last = next((c for c in data.calls() if c["kind"] == "out"), None)
            if last:
                self.show_number(last["number"])
            return
        try:
            self.line.call(n)
            self.show_number("")
        except telephony.LineError as e:
            self.say(e)

    # -- a call

    def _call(self, c):
        """Something changed about a call."""
        if self.live and self.live["path"] != c["path"]:
            if c["state"] == "incoming":
                self.say(f"{data.name_of(c['number'])} is calling too.")
            return
        if self.live is None:
            if c["state"] == "ended":
                return
            self.live = {"since": 0}
            self._call_page(c)
        self.live.update(c)
        if c["state"] == "active" and not self.live["since"]:
            self.live["since"] = time.monotonic()
        self._call_text()
        if c["state"] == "ended":
            live, self.live = self.live, None
            GLib.source_remove(live["tick"])
            GLib.timeout_add(900, lambda: self.pages and self.pages[-1][0] is live["page"] and self.back() and False)

    def _call_page(self, c):
        page = ui.column(10, 18)
        name = data.name_of(c["number"])
        face = Gtk.Revealer(reveal_child=True)
        face.add(ui.hexagon(name if data.who(c["number"]) else None, size=130))
        page.pack_start(face, False, False, 10)
        page.pack_start(ui.label(name, "pk-big", x=0.5, wrap=True, lines=2), False, False, 0)
        how = ui.label("", "pk-sub", x=0.5)
        page.pack_start(how, False, False, 0)
        keys = Gtk.Revealer()
        keys.add(self._keys(self._tone, 66))
        page.pack_start(keys, True, True, 0)
        self.live.update(page=page, how=how)
        tools = Gtk.Box(spacing=8, homogeneous=True)
        mute = Gtk.ToggleButton(label="Mute")
        mute.connect("toggled", lambda b: ui.start("wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "1" if b.get_active() else "0"))
        pad = Gtk.ToggleButton(label="Keypad")
        pad.connect("toggled", lambda b: (keys.set_reveal_child(b.get_active()), face.set_reveal_child(not b.get_active())))
        for b in (mute, pad):
            tools.pack_start(b, True, True, 0)
        page.pack_start(tools, False, False, 0)
        bar = Gtk.Box(spacing=10, homogeneous=True)
        path = c["path"]
        self.live["tools"] = tools
        self.live["answer"] = ui.button("Answer", "nexa-call-symbolic", lambda: self._do(self.line.answer, path), "pk-yes")
        bar.pack_start(ui.button("Hang up", "nexa-call-end-symbolic", lambda: self._do(self.line.hang_up, path), "destructive-action"), True, True, 0)
        bar.pack_start(self.live["answer"], True, True, 0)
        page.pack_start(bar, False, False, 6)

        def left():  # the back button: the call goes on, the microphone isn't left muted
            if mute.get_active():
                mute.set_active(False)
        self.show_page(page, "Call", left)
        self.live["tick"] = GLib.timeout_add(500, lambda: self._call_text() or True)

    def _call_text(self):
        c = self.live
        text = {"starting": "Calling…", "calling": "Calling…", "ringing": "Ringing…", "incoming": "is calling you", "held": "On hold", "ended": "Call ended"}.get(c.get("state"), "")
        if c.get("state") == "active":
            text = lasted(time.monotonic() - c["since"])
        c["how"].set_text(text)
        c["answer"].set_visible(c.get("state") == "incoming")
        c["tools"].set_visible(c.get("state") != "incoming")

    def _tone(self, k):
        if self.live and self.live.get("state") == "active":
            self._do(self.line.tone, self.live["path"], k)

    def _do(self, what, *args):
        try:
            what(*args)
        except telephony.LineError as e:
            self.say(e)

    # -- the last calls

    def fill(self):
        ui.clear(self.recent)
        found = data.calls()
        if not found:
            self.recent.pack_start(ui.empty("document-open-recent-symbolic", "No calls yet", "Calls you make, take and miss are listed here."), True, True, 0)
        for c in found:
            kind, icon = KINDS.get(c["kind"], KINDS["out"])
            name = data.name_of(c["number"])
            sub = f"{kind}, {ago(c['at'])}" + (f", {lasted(c['seconds'])}" if c["seconds"] else "")
            lead = ui.hexagon(name if data.who(c["number"]) else None)
            mark = ui.style(ui.image(icon, 16), "pk-crit" if c["kind"] == "missed" else "pk-sub")
            r = ui.row(name, sub, lead, mark, lambda n=c["number"]: self.open([n]))
            self.recent.pack_start(r, False, False, 0)
        if found:
            b = ui.button("Clear the list", "edit-delete-symbolic", self._clear)
            b.set_halign(Gtk.Align.CENTER)
            b.set_margin_top(10)
            self.recent.pack_start(b, False, False, 0)
        self.recent.show_all()

    def _clear(self):
        if self.sure("Clear the list of calls?", "Clear"):
            data.clear_calls()
            self.fill()


def main():
    ui.main("nexa-phone", Phone)
