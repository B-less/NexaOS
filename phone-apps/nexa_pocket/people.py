"""The list of contacts and a person's page, for Contacts and for Phone."""
import os

from gi.repository import Gio, GLib, Gtk

from . import data, ui


class People(Gtk.Box):
    """A search field and everyone, by letter. pick(contact) on a tap."""

    def __init__(self, win, pick, extra=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.win, self.pick, self.extra = win, pick, extra
        self.find = Gtk.SearchEntry(placeholder_text="Name or number")
        self.find.set_width_chars(8)
        self.find.connect("search-changed", lambda _e: self.fill())
        top = ui.line(self.find, grow=0)
        top.set_border_width(10)
        self.pack_start(top, False, False, 0)
        self.top = top
        self.list = ui.column(0, 6)
        self.pack_start(ui.scroll(self.list), True, True, 0)
        self.fill()

    def fill(self):
        ui.clear(self.list)
        find = self.find.get_text()
        everyone = data.contacts(find)
        if not everyone:
            if find.strip():
                page = ui.empty("system-search-symbolic", "Nobody found", f"No name or number has “{find.strip()[:30]}” in it.")
            else:
                page = ui.empty("avatar-default-symbolic", "No contacts yet", "Add the people you call and write to, or bring them from another phone as a .vcf file.",
                                *(self.extra() if self.extra else ()))
            self.list.pack_start(page, True, True, 0)
        letter = None
        starred = [] if find.strip() else [c for c in everyone if c["star"]]
        if starred:
            self.list.pack_start(ui.section("Favourites"), False, False, 0)
            for c in starred:
                self.list.pack_start(self._row(c), False, False, 0)
        for c in everyone:
            first = c["name"][:1].upper()
            first = first if first.isalpha() else "#"
            if first != letter:
                letter = first
                self.list.pack_start(ui.section(letter), False, False, 0)
            self.list.pack_start(self._row(c), False, False, 0)
        self.list.show_all()

    def _row(self, c):
        number = next((data.pretty(c[k]) for k, _l in data.PHONES if c[k]), c["email"])
        return ui.row(c["name"], number, ui.face(c["name"]), do=lambda: self.pick(c))


def show(win, cid, changed=lambda: None):
    """A person's page: call, write, change, delete."""
    c = data.contact(cid)
    if c is None:
        return
    page = ui.column(10, 14)

    def again():
        changed()
        win.back()
        show(win, cid, changed)

    page.pack_start(ui.face(c["name"], size=112), False, False, 4)
    page.pack_start(ui.label(c["name"], "pk-big", x=0.5, wrap=True, lines=2), False, False, 0)
    first = next((c[k] for k, _l in data.PHONES if c[k]), "")
    acts = Gtk.Box(spacing=8, homogeneous=True)
    phone = ui.has("nexa-phone")  # a PC has no Phone app
    if first and phone:
        acts.pack_start(ui.primary("Call", "nexa-call-symbolic", lambda: ui.start("nexa-phone", first)), True, True, 0)
        acts.pack_start(ui.button("Message", "nexa-message-symbolic", lambda: ui.start("nexa-messages", first)), True, True, 0)
    if c["email"] and Gio.AppInfo.get_default_for_uri_scheme("mailto"):
        acts.pack_start(ui.button("Mail", "mail-unread-symbolic", lambda: Gio.AppInfo.launch_default_for_uri(f"mailto:{c['email']}", None)), True, True, 0)
    if acts.get_children():
        page.pack_start(acts, False, False, 4)
    facts = ui.style(ui.column(12), "pk-card")
    for k, name in data.PHONES:
        if c[k]:
            n = c[k]
            line = ui.row(data.pretty(n), name, do=(lambda n=n: ui.start("nexa-phone", n)) if phone else None)
            facts.pack_start(line, False, False, 0)
    for text, name in ((c["email"], "Email"), (_day(c["birthday"]), "Birthday"), (c["address"], "Address"), (c["note"], "Note")):
        if text:
            b = ui.column(0)
            b.set_margin_start(10)
            b.pack_start(ui.label(text, wrap=True), False, False, 0)
            b.pack_start(ui.label(name, "pk-sub"), False, False, 0)
            if name == "Address" and ui.has("nexa-maps"):
                go = ui.button("", "find-location-symbolic", lambda t=text: ui.start("nexa-maps", t), "pk-flat", tip="Show on the map")
                b = ui.line(b, go, grow=0)
            facts.pack_start(b, False, False, 0)
    if facts.get_children():
        page.pack_start(facts, False, False, 0)

    def star():
        data.save_contact({**c, "star": not c["star"]})
        again()

    def share():
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or os.path.expanduser("~/Documents")
        name = "".join(ch for ch in c["name"] if ch.isalnum() or ch in " -_").strip() or "contact"
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, f"{name}.vcf"), "w") as f:
                f.write(data.to_vcf([c]))
            win.say(f"Saved as {name}.vcf in Documents.")
        except OSError as e:
            win.say(f"It couldn't be saved: {e.strerror}.")

    def delete():
        if win.sure(f"Delete {c['name']}?", "Delete"):
            data.delete_contact(cid)
            changed()
            win.back()

    more = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, min_children_per_line=2, homogeneous=True, column_spacing=6, row_spacing=6)
    for b in (ui.button("Change", "document-edit-symbolic", lambda: edit(win, c, again)),
              ui.button("Unfavourite" if c["star"] else "Favourite", "starred-symbolic", star),
              ui.button("Save as file", "document-share-symbolic", share),
              ui.button("Delete", "edit-delete-symbolic", delete, "destructive-action")):
        more.add(b)
    page.pack_start(more, False, False, 6)
    win.show_page(ui.scroll(page), "Contact")


def _day(iso):
    if not iso:
        return ""
    d = data.parse_day(iso)
    return f"{d.day} {d:%B %Y}"


def edit(win, c=None, done=lambda: None):
    """Add or change a person."""
    c = c or {}
    page = ui.column(4, 14)
    fields = {}
    for k, name, hint in (("name", "Name", "First and last name"), ("mobile", "Mobile", "024 123 4567"), ("home", "Home", ""), ("work", "Work", ""),
                          ("email", "Email", "name@example.com"), ("birthday", "Birthday", "24/05/1998"), ("address", "Address", ""), ("note", "Note", "")):
        page.pack_start(ui.section(name), False, False, 0)
        text = c.get(k, "")
        if k == "birthday" and text:
            text = f"{data.parse_day(text):%d/%m/%Y}"
        fields[k] = ui.entry(text, hint, numbers=k in dict(data.PHONES), name=name)
        page.pack_start(fields[k], False, False, 0)

    def save():
        try:
            data.save_contact({**c, **{k: e.get_text() for k, e in fields.items()}})
        except ValueError as e:
            win.say(e)
            return
        win.back()
        done()
    for e in fields.values():
        e.connect("activate", lambda _e: save())
    b = ui.primary("Save", "emblem-ok-symbolic", save)
    b.set_margin_top(12)
    page.pack_start(b, False, False, 0)
    win.show_page(ui.scroll(page), "Change contact" if c.get("id") else "New contact")
    win.fields = fields
    fields["name"].grab_focus()
