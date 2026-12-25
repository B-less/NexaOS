"""Nexa Messages: texts (SMS), as conversations."""
import threading
import time

from gi.repository import Gdk, GLib, Gtk

from nexa_phone.app import ago
from nexa_pocket import data, people, telephony, ui


class Messages(ui.Window):
    def __init__(self):
        super().__init__("Messages", "nexa-messages")
        self.number = None      # the conversation on the screen
        page = ui.column(0)
        self.note = ui.label("", "pk-sub", wrap=True)
        self.note.set_no_show_all(True)
        self.note.set_margin_start(14)
        self.note.set_margin_end(14)
        self.note.set_margin_top(10)
        page.pack_start(self.note, False, False, 0)
        self.list = ui.column(0, 6)
        page.pack_start(ui.scroll(self.list), True, True, 0)
        b = ui.primary("New message", "nexa-message-symbolic", self.new)
        b.set_margin_top(8)
        b.set_margin_bottom(8)
        b.set_halign(Gtk.Align.CENTER)
        page.pack_end(b, False, False, 0)
        self.home(page)
        self.line = telephony.Line(on_change=self._line)
        self._line()
        self.fill()
        self._seen = data.version()
        self.every(1, self._look)

    def _line(self):
        p = self.line.problem if hasattr(self, "line") else ""
        self.note.set_text(p)
        self.note.set_visible(bool(p))

    def _look(self):
        v = data.version()
        if v != self._seen:
            self._seen = v
            self.fill()
            if self.number:
                self._bubbles()
        return True

    def open(self, args):
        """A number (sms: links too), or --new."""
        n = args[0]
        if n == "--new":
            self.new()
            return
        for start in ("sms:", "smsto:"):
            if n.lower().startswith(start):
                n = n[len(start):].split("?")[0]
        if n:
            while self.pages:
                self.back()
            self.talk(n)

    def fill(self):
        ui.clear(self.list)
        found = data.talks()
        if not found:
            self.list.pack_start(ui.empty("nexa-message-symbolic", "No messages yet", "Texts you send and get are kept here, by person."), True, True, 0)
        for m in found:
            name = data.name_of(m["number"])
            text = ("You: " if m["mine"] else "") + " ".join(m["text"].split())
            side = ui.column(3)
            side.pack_start(ui.label(ago(m["at"]), "pk-sub", x=1.0), False, False, 0)
            if m["new"]:
                dot = ui.style(Gtk.Box(halign=Gtk.Align.END), "pk-dot")
                dot.add(Gtk.Label(label=str(m["new"])))
                side.pack_start(dot, False, False, 0)
            r = ui.row(name, text, ui.face(name if data.who(m["number"]) else None), side, lambda n=m["number"]: self.talk(n))
            self.list.pack_start(r, False, False, 0)
        self.list.show_all()

    def new(self):
        """To whom? A number, or someone from Contacts."""
        page = ui.column(0)

        def pick(c):
            n = next((c[k] for k, _l in data.PHONES if c[k]), "")
            if not n:
                self.say(f"{c['name']} has no number.")
                return
            self.back()
            self.talk(n)

        def typed(_e):
            n = data.dial(who.find.get_text())
            if len(n) >= 3:
                self.back()
                self.talk(n)
            else:
                self.say("Write a number, or pick someone.")
        who = people.People(self, pick)
        who.find.connect("activate", typed)
        who.top.pack_start(ui.button("", "go-next-symbolic", lambda: typed(None), tip="Write to this number"), False, False, 0)
        page.pack_start(who, True, True, 0)
        self.show_page(page, "New message")
        who.find.grab_focus()

    # -- a conversation

    def talk(self, number):
        self.number = number
        page = ui.column(0)
        self.bubbles = ui.column(4, 12)
        self.bubbles.set_valign(Gtk.Align.END)
        self.scroller = ui.scroll(self.bubbles)
        self.scroller.get_vadjustment().connect("changed", lambda a: a.set_value(a.get_upper()))
        page.pack_start(self.scroller, True, True, 0)
        bar = Gtk.Box(spacing=8)
        bar.set_border_width(10)
        self.text = ui.entry("", "Write a message", name="Message")
        self.text.connect("activate", lambda _e: self.send())
        bar.pack_start(self.text, True, True, 0)
        bar.pack_start(ui.primary("", "go-up-symbolic", self.send), False, False, 0)
        bar.get_children()[-1].get_accessible().set_name("Send")
        page.pack_end(bar, False, False, 0)
        can_reply = len(data.dial(number)) >= 3
        if not can_reply:  # a bank or a shop that writes with a name
            bar.set_sensitive(False)
            self.text.set_placeholder_text("This sender can't be answered")
        acts = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        acts.set_margin_top(6)
        if can_reply:
            acts.pack_start(ui.button("Call", "nexa-call-symbolic", lambda: ui.start("nexa-phone", number)), False, False, 0)
            if not data.who(number):
                acts.pack_start(ui.button("Add", "list-add-symbolic", lambda: people.edit(self, {"mobile": number}, self.fill)), False, False, 0)
        acts.pack_start(ui.button("Delete", "edit-delete-symbolic", self.delete), False, False, 0)
        page.pack_start(acts, False, False, 0)
        page.reorder_child(acts, 0)

        def left():
            self.number = None
            self.fill()
        self.show_page(page, data.name_of(number), left)
        self._bubbles()

    def _bubbles(self):
        data.seen(self.number)
        ui.clear(self.bubbles)
        day = None
        for m in data.talk(self.number):
            t = time.localtime(m["at"])
            if t[:3] != day:
                day = t[:3]
                self.bubbles.pack_start(ui.label(time.strftime("%A, %-d %B", t), "pk-sub", x=0.5), False, False, 8)
            b = Gtk.EventBox()
            inner = ui.style(Gtk.Box(), "pk-mine" if m["mine"] else "pk-theirs")
            words = ui.label(m["text"], wrap=True)
            words.set_max_width_chars(26)
            words.set_selectable(True)
            words.set_can_focus(False)
            inner.add(words)
            b.add(inner)
            b.set_halign(Gtk.Align.END if m["mine"] else Gtk.Align.START)
            self.bubbles.pack_start(b, False, False, 0)
            foot = {"sending": "Sending…", "sent": time.strftime("%H:%M", t), "failed": "Not sent. Tap to try again."}.get(m["state"], time.strftime("%H:%M", t))
            f = ui.style(ui.label(foot, "pk-sub", x=1.0 if m["mine"] else 0.0), *(["pk-crit"] if m["state"] == "failed" else []))
            if m["state"] == "failed":
                tap = Gtk.EventBox()
                tap.add(f)
                tap.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
                tap.connect("button-release-event", lambda _w, _e, m=m: self._go(m["id"], m["number"], m["text"]) or True)
                f = tap
            self.bubbles.pack_start(f, False, False, 0)
        self.bubbles.show_all()

    def send(self):
        text = self.text.get_text().strip()
        if not text:
            return
        self.text.set_text("")
        self.text.grab_focus()  # the keyboard stays for the next one
        self._go(data.add_message(self.number, text, True, "sending"), self.number, text)

    def _go(self, mid, number, text):
        """Sending can take half a minute: not on the window's own thread."""
        data.message_state(mid, "sending")
        self._bubbles()

        def work():
            try:
                self.line.send(data.dial(number), text)
                state, why = "sent", ""
            except telephony.LineError as e:
                state, why = "failed", str(e)
            GLib.idle_add(done, state, why)

        def done(state, why):
            data.message_state(mid, state)
            if self.number:
                self._bubbles()
            if why:
                self.say(why)
            return False
        threading.Thread(target=work, daemon=True).start()

    def delete(self):
        if self.sure(f"Delete all messages with {data.name_of(self.number)}?", "Delete"):
            data.delete_talk(self.number)
            self.back()


def main():
    ui.main("nexa-messages", Messages)
