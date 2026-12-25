"""Nexa Contacts: the people you call and write to."""
import os

from gi.repository import GLib, Gtk

from nexa_pocket import data, people, ui


class Contacts(ui.Window):
    def __init__(self):
        super().__init__("Contacts", "nexa-contacts")
        self.people = people.People(self, lambda c: people.show(self, c["id"], self.people.fill), self._ways)
        self.people.top.pack_start(ui.button("", "list-add-symbolic", self.new, tip="New contact"), False, False, 0)
        more = Gtk.MenuButton(tooltip_text="More")
        more.add(ui.image("view-more-symbolic"))
        menu = Gtk.Menu()
        for text, do in (("Bring from a .vcf file…", self.bring), ("Save all to a file", self.save_all)):
            i = Gtk.MenuItem(label=text)
            i.connect("activate", lambda _i, do=do: do())
            menu.append(i)
        menu.show_all()
        more.set_popup(menu)
        self.people.top.pack_start(more, False, False, 0)
        self.home(self.people)
        self._seen = data.version()
        self.every(3, self._look)

    def _look(self):
        v = data.version()
        if v != self._seen:
            self._seen = v
            self.people.fill()
        return True

    def _ways(self):
        return ui.primary("New contact", "list-add-symbolic", self.new), ui.button("Bring from a file", "document-open-symbolic", self.bring)

    def new(self, start=None):
        people.edit(self, start, self.people.fill)

    def open(self, args):
        """A .vcf file, or --new and a number."""
        if args[0] == "--new":
            self.new({"mobile": args[1] if len(args) > 1 else ""})
        elif args[0].lower().endswith(".vcf"):
            self.take(args[0])

    def bring(self):
        d = Gtk.FileChooserDialog(title="Bring contacts", transient_for=self, action=Gtk.FileChooserAction.OPEN)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        f = Gtk.FileFilter()
        f.set_name("Contacts (.vcf)")
        f.add_pattern("*.vcf")
        f.add_pattern("*.VCF")
        d.add_filter(f)
        path = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        if path:
            self.take(path)

    def take(self, path):
        try:
            if os.path.getsize(path) > 50 << 20:
                self.say("That file is too big to be a list of contacts.")
                return
            with open(path, encoding="utf-8", errors="replace") as f:
                found = data.from_vcf(f.read())
        except OSError as e:
            self.say(f"The file can't be read: {e.strerror}.")
            return
        n = data.add_people(found)
        self.people.fill()
        self.say("There are no contacts in that file." if not found else f"{n} added." if n == len(found) else f"{n} added, {len(found) - n} were already here.")

    def save_all(self):
        everyone = data.contacts()
        if not everyone:
            self.say("There's nobody to save yet.")
            return
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or os.path.expanduser("~/Documents")
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "Contacts.vcf"), "w") as f:
                f.write(data.to_vcf(everyone))
            self.say(f"{len(everyone)} saved as Contacts.vcf in Documents.")
        except OSError as e:
            self.say(f"They couldn't be saved: {e.strerror}.")


def main():
    ui.main("nexa-contacts", Contacts)
