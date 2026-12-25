"""Settings > Users, Updates and Startup. The work is done by the system
broker (nexa-brokerd, Rust): these pages only show what is there and ask.
Every request runs off the GTK thread; the broker asks for the password
itself when an action needs one (we show the prompt)."""
import json
import os
import subprocess
import threading
import time

import gi
from nexa_common import gtk4compat  # noqa: F401,E402  GTK 4, answering to the GTK 3 names used here
from gi.repository import GLib, Gtk, Pango

from nexa_common import accounts, actionui, askpass, broker, phone, sessions

CSS = b"""
.nx-intro { color: @nexa_muted; }
.nx-tag { color: @nexa_muted; border: 1px solid @nexa_border; border-radius: 10px; padding: 0 8px; font-size: 8.5pt; }
.nx-tag.accent { color: @nexa_accent; border-color: alpha(@nexa_accent, 0.5); }
.nx-tag.ok { color: @nexa_ok; border-color: alpha(@nexa_ok, 0.5); }
.nx-row { padding: 8px 4px; border-bottom: 1px solid alpha(@nexa_border, 0.6); }
.nx-mono { font-family: "JetBrains Mono", monospace; font-size: 9pt; color: @nexa_text; }
"""
_css_done = set()


def _setup_css(window):
    actionui.ensure_css()
    screen = window.get_screen()
    if id(screen) not in _css_done:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        _css_done.add(id(screen))


def _label(text, *classes, wrap=True):
    lbl = Gtk.Label(label=text, xalign=0)
    lbl.set_line_wrap(wrap)
    lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    for c in classes:
        lbl.get_style_context().add_class(c)
    return lbl


def _button(text, *classes):
    b = Gtk.Button(label=text)
    for c in ("nx-btn",) + classes:
        b.get_style_context().add_class(c)
    return b


def ask_broker(window, action, args, done, why=None):
    """broker.run on a thread; done(result, error) on the GTK thread."""
    def ask_password(what, error):
        return askpass.ask(why or f"{what or 'This change'} needs your password.", window)(error is not None)

    def work():
        try:
            result, error = broker.run(action, args, ask_password), None
        except broker.BrokerError as e:
            result, error = None, ("" if str(e) == "cancelled" else str(e))
        GLib.idle_add(lambda: done(result, error) and False)
    threading.Thread(target=work, daemon=True).start()


def _form_dialog(window, title, fields, check, ok_label):
    """A small form. fields: [(key, label, secret)] plus ("admin", label,
    "check") for a checkbox. Returns the values or None."""
    dlg = Gtk.Dialog(title=title, transient_for=window, modal=True)
    dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, ok_label, Gtk.ResponseType.OK)
    dlg.set_default_response(Gtk.ResponseType.OK)
    box = dlg.get_content_area()
    box.set_spacing(8)
    box.set_border_width(16)
    widgets = {}
    for key, label, kind in fields:
        if kind == "check":
            w = Gtk.CheckButton(label=label)
        else:
            box.pack_start(_label(label, "nx-card-status"), False, False, 0)
            w = Gtk.Entry()
            w.set_visibility(kind != "secret")
            w.set_activates_default(True)
        box.pack_start(w, False, False, 0)
        widgets[key] = w
    problem = _label("", "nx-card-status", "bad")
    box.pack_start(problem, False, False, 0)
    dlg.show_all()
    while True:
        if dlg.run() != Gtk.ResponseType.OK:
            dlg.destroy()
            return None
        values = {k: (w.get_active() if isinstance(w, Gtk.CheckButton) else w.get_text()) for k, w in widgets.items()}
        msg = check(values)
        if not msg:
            dlg.destroy()
            return values
        problem.set_text(msg)


def _confirm(window, title, text, ok_label, danger=False):
    dlg = Gtk.MessageDialog(transient_for=window, modal=True, message_type=Gtk.MessageType.OTHER,
                            buttons=Gtk.ButtonsType.NONE, text=title)
    dlg.format_secondary_text(text)
    dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, ok_label, Gtk.ResponseType.OK)
    ok = dlg.get_widget_for_response(Gtk.ResponseType.OK)
    ok.get_style_context().add_class("nx-btn")
    ok.get_style_context().add_class("danger" if danger else "primary")
    answer = dlg.run() == Gtk.ResponseType.OK
    dlg.destroy()
    return answer


# ---- Users -------------------------------------------------------------------

class UsersPage:
    def __init__(self, window, etc="/etc"):
        self.window, self.etc = window, etc
        _setup_css(window)
        self.page = window._page("Users")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        head.pack_start(_label("The people who use this computer. Administrators can change the system "
                               "(software, startup, other people).", "nx-intro"), True, True, 0)
        add = _button("Add a person…", "primary")
        add.set_valign(Gtk.Align.CENTER)
        add.connect("clicked", self._add)
        head.pack_start(add, False, False, 0)
        self.page.pack_start(head, False, False, 0)
        self.status = _label("", "nx-card-status")
        self.page.pack_start(self.status, False, False, 0)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.page.pack_start(self.list, False, False, 0)
        self.reload()

    def reload(self):
        for c in self.list.get_children():
            c.destroy()
        # Who nexa-sessiond would switch to, and who is signed in now.
        self._sessions = {p["name"]: p for p in sessions.people()}
        for person in accounts.list_people(self.etc):
            self.list.pack_start(self._card(person), False, False, 0)
        self.list.show_all()

    def _card(self, p):
        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        card.get_style_context().add_class("nx-card")
        badge = actionui.HexBadge(p["full_name"][:1].upper() or "?", "change" if p["you"] else "muted", size=40)
        card.pack_start(badge, False, False, 0)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.pack_start(body, True, True, 0)
        title = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title.pack_start(_label(p["full_name"], "nx-card-title", wrap=False), False, False, 0)
        if p["you"]:
            title.pack_start(_label("You", "nx-tag", "accent", wrap=False), False, False, 0)
        if p["admin"]:
            title.pack_start(_label("Administrator", "nx-tag", wrap=False), False, False, 0)
        live = self._sessions.get(p["name"])
        if live and live["signed_in"] and not p["you"]:
            title.pack_start(_label("Signed in", "nx-tag", "accent", wrap=False), False, False, 0)
        body.pack_start(title, False, False, 0)
        body.pack_start(_label(f"Signs in as {p['name']}", "nx-card-status"), False, False, 0)
        if p["you"]:
            b = _button("Change my password…")
            b.connect("clicked", self._change_password)
        else:
            b = _button("Remove…")
            b.connect("clicked", self._remove, p)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if live and not p["you"]:
            sw = _button("Switch to " + p["full_name"].split()[0], "primary")
            sw.set_tooltip_text("Locks your desktop and puts theirs on screen (they sign in with their password). "
                                "Your windows stay as they are.")
            sw.connect("clicked", self._switch, p)
            row.pack_start(sw, False, False, 0)
        row.pack_start(b, False, False, 0)
        row.set_halign(Gtk.Align.START)
        body.pack_start(row, False, False, 6)
        return card

    def _switch(self, _b, p):
        error = sessions.switch_to(p["name"])
        if error:
            self.status.set_text(f"Couldn't switch: {error}")

    def _done(self, ok_text):
        def done(result, error):
            if error is None:
                self.status.set_text((result or {}).get("done", ok_text) if isinstance(result, dict) else ok_text)
                self.reload()
            elif error:
                self.status.set_text(f"Couldn't do that: {error}")
        return done

    def _change_password(self, _b):
        v = _form_dialog(self.window, "Change my password",
                         [("new", "New password", "secret"), ("again", "New password again", "secret")],
                         lambda v: accounts.check_new_account("me", v["new"], v["again"]), "Change")
        if v:
            ask_broker(self.window, "change_password", {"new_password": v["new"]}, self._done("Your password was changed"),
                       why="To change your password, first enter your current one.")

    def _add(self, _b):
        v = _form_dialog(self.window, "Add a person",
                         [("name", "User name (to sign in)", "text"), ("full_name", "Full name", "text"),
                          ("password", "Password", "secret"), ("again", "Password again", "secret"),
                          ("admin", "Administrator (can change the system)", "check")],
                         lambda v: accounts.check_new_account(v["name"], v["password"], v["again"]), "Add")
        if v:
            ask_broker(self.window, "add_user", {"name": v["name"], "full_name": v["full_name"], "password": v["password"],
                                                 "admin": v["admin"]}, self._done(f"Added {v['name']}"))

    def _remove(self, _b, p):
        if _confirm(self.window, f"Remove {p['full_name']}?",
                    f"They won't be able to sign in any more. Their files stay in /home/{p['name']}.", "Remove", danger=True):
            ask_broker(self.window, "remove_user", {"name": p["name"]}, self._done(f"Removed {p['name']}"))


# ---- Updates -----------------------------------------------------------------

def _nexa_update(*args):
    """Run tools/nexa-update (it reads and checks; installing goes through
    the broker). Returns its JSON, or {"error": why}."""
    try:
        r = subprocess.run([os.environ.get("NEXA_UPDATE_BIN", "nexa-update"), *args],
                           capture_output=True, text=True, timeout=180)
        return json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {"error": "The updater couldn't run."}


def _size(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(1, round(n / 1e6))} MB"


class UpdatesPage:
    """Two kinds of updates: NexaOS itself (signed releases, nexa-update,
    docs/UPDATES.md) and the packages underneath (apk, through the broker)."""

    def __init__(self, window):
        self.window = window
        _setup_css(window)
        self.page = window._page("Updates")
        self._polling = False
        self._build_nexaos()
        self.page.pack_start(_label("Apps and system packages", "nx-card-title"), False, False, 8)
        self.page.pack_start(_label("Security fixes and new versions of the software underneath NexaOS and of "
                                    "your apps, from Alpine's signed servers.", "nx-intro"), False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.check_btn = _button("Check for updates")
        self.check_btn.connect("clicked", self._check)
        self.update_btn = _button("Update now", "primary")
        self.update_btn.set_sensitive(False)
        self.update_btn.connect("clicked", self._update)
        self.spinner = Gtk.Spinner()
        for w in (self.check_btn, self.update_btn, self.spinner):
            row.pack_start(w, False, False, 0)
        self.page.pack_start(row, False, False, 0)
        self.status = _label("Not checked yet.", "nx-card-line")
        self.page.pack_start(self.status, False, False, 0)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.page.pack_start(self.list, False, False, 0)

    # ---- NexaOS itself ----

    def _build_nexaos(self):
        self.page.pack_start(_label("NexaOS", "nx-card-title"), False, False, 0)
        self.os_version = _label("", "nx-mono")
        self.page.pack_start(self.os_version, False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.os_check_btn = _button("Check for a new NexaOS")
        self.os_check_btn.connect("clicked", self._os_check)
        self.os_install_btn = _button("Download and install", "primary")
        self.os_install_btn.connect("clicked", self._os_install)
        self.restart_btn = _button("Restart now", "primary")
        self.restart_btn.connect("clicked", self._restart)
        self.os_spinner = Gtk.Spinner()
        for w in (self.os_check_btn, self.os_install_btn, self.restart_btn, self.os_spinner):
            row.pack_start(w, False, False, 0)
        self.page.pack_start(row, False, False, 0)
        self.os_bar = Gtk.ProgressBar()
        self.page.pack_start(self.os_bar, False, False, 4)
        self.os_status = _label("", "nx-card-line")
        self.page.pack_start(self.os_status, False, False, 0)
        self.os_notes = _label("", "nx-card-status")
        self.page.pack_start(self.os_notes, False, False, 0)
        extra = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.reinstall_label = _label("", "nx-card-line")
        self.reinstall_btn = _button("Install again")
        self.reinstall_btn.connect("clicked", self._reinstall)
        extra.pack_start(self.reinstall_label, True, True, 0)
        extra.pack_start(self.reinstall_btn, False, False, 0)
        self.reinstall_row = extra
        self.page.pack_start(extra, False, False, 0)
        self.reinstall_names = []
        for w in (self.os_install_btn, self.restart_btn, self.os_bar, self.reinstall_row):
            w.set_visible(False)

    def reload(self):
        """What's installed and waiting (no network)."""
        def work():
            st = _nexa_update("status")
            GLib.idle_add(lambda: self._show_status(st) and False)
        threading.Thread(target=work, daemon=True).start()

    def _show_status(self, st):
        cur = st.get("current") or {}
        if cur:
            build = f" · build {cur['build']}" if cur.get("build") else ""
            self.os_version.set_text(f"NexaOS {cur.get('version', '?')}{build}")
        self.reinstall_names = st.get("reinstall") or []
        self.reinstall_row.set_visible(bool(self.reinstall_names))
        self.reinstall_label.set_text("Installed before the NexaOS update: " + ", ".join(self.reinstall_names[:12]))
        dl = st.get("download") or {}
        if dl.get("running") and not self._polling:
            self._poll()
        elif st.get("waiting_for_restart"):
            self.os_status.set_text("A new NexaOS is ready. Restart to finish.")
            self.restart_btn.set_visible(True)
        elif st.get("rolled_back"):
            self.os_status.set_text("The last update didn't start, so NexaOS went back to the version before. "
                                    "You can try it again.")

    def _os_check(self, _b=None):
        self.os_check_btn.set_sensitive(False)
        self.os_spinner.start()
        self.os_status.set_text("Checking…")

        def work():
            result = _nexa_update("check")
            GLib.idle_add(lambda: self._os_checked(result) and False)
        threading.Thread(target=work, daemon=True).start()

    def _os_checked(self, result):
        self.os_spinner.stop()
        self.os_check_btn.set_sensitive(True)
        self._show_status(result)
        latest = result.get("latest") or {}
        available, blocked = result.get("available"), result.get("blocked")
        self.os_install_btn.set_visible(bool(available and not blocked) and not result.get("waiting_for_restart"))
        self.os_notes.set_text(latest.get("notes", "") if available else "")
        if result.get("error"):
            self.os_status.set_text(result["error"])
        elif result.get("waiting_for_restart"):
            pass  # said above
        elif not available:
            self.os_status.set_text(f"NexaOS is up to date · checked at {time.strftime('%H:%M')}")
        else:
            what = (f"NexaOS {latest.get('version')} (build {latest.get('build')}, {latest.get('date')}) "
                    f"is available: {_size(latest.get('download', 0))} to download.")
            self.os_status.set_text(what + (" " + blocked if blocked else " Your files and settings are kept."))

    def _os_install(self, _b=None):
        if not _confirm(self.window, "Download and install the new NexaOS?",
                        "It downloads while you keep working, and takes over when you restart. Your files, "
                        "settings and Wi-Fi networks are kept. If it doesn't start, NexaOS goes back to this "
                        "version by itself.", "Download"):
            return
        self.os_install_btn.set_visible(False)
        self.os_check_btn.set_sensitive(False)
        self.os_status.set_text("Starting the download…")

        def done(result, error):
            if error is None:
                self._poll()
            else:
                self.os_check_btn.set_sensitive(True)
                self.os_install_btn.set_visible(True)
                self.os_status.set_text(error or "Not downloaded.")
        ask_broker(self.window, "os_update", {}, done)

    def _poll(self):
        self._polling, self._misses = True, 0
        self.os_bar.set_visible(True)
        self.os_check_btn.set_sensitive(False)
        self.os_install_btn.set_visible(False)

        def work():
            while True:
                time.sleep(float(os.environ.get("NEXA_UPDATE_POLL", "1")))
                st = _nexa_update("status")
                if not self._ask_idle(st):
                    return
        threading.Thread(target=work, daemon=True).start()

    def _ask_idle(self, st):
        """Show one step on the GTK thread; False once it has ended."""
        answer, seen = [True], threading.Event()

        def show():
            answer[0] = self._show_progress(st)
            seen.set()
            return False
        GLib.idle_add(show)
        seen.wait(30)
        return answer[0]

    def _show_progress(self, st):
        dl = st.get("download") or {}
        state = dl.get("state")
        if state in ("ready", "failed"):
            self.os_status.set_text(dl.get("message") or ("Restart to finish." if state == "ready" else
                                                          "The update didn't finish."))
            self.restart_btn.set_visible(state == "ready")
        elif dl.get("running"):
            done, total = dl.get("done", 0), dl.get("total", 0)
            words = {"downloading": "Downloading", "unpacking": "Unpacking"}.get(state, "Checking")
            if total:
                self.os_bar.set_fraction(min(1.0, done / total))
                self.os_status.set_text(f"{words}… {_size(done)} of {_size(total)}")
            else:
                self.os_status.set_text(words + "…")
            return True
        else:
            self._misses += 1  # not started yet, or stopped without a word
            if self._misses < 10:
                return True
            self.os_status.set_text("The download stopped. Try again: it continues where it left off.")
        self._polling = False
        self.os_bar.set_visible(False)
        self.os_check_btn.set_sensitive(True)
        return False

    def _restart(self, _b=None):
        if _confirm(self.window, "Restart now?", "Save your work first.", "Restart"):
            ask_broker(self.window, "reboot", {},
                       lambda _r, e: self.os_status.set_text(e) if e else None)

    def _reinstall(self, _b=None):
        names = list(self.reinstall_names)
        self.reinstall_btn.set_sensitive(False)

        def done(_result, error):
            self.reinstall_btn.set_sensitive(True)
            if error:
                self.os_status.set_text(f"Couldn't install them: {error}")
            self.reload()
        ask_broker(self.window, "install_packages", {"names": names}, done)

    # ---- the packages underneath ----

    def _busy(self, on, text=None):
        self.check_btn.set_sensitive(not on)
        self.update_btn.set_sensitive(False)
        (self.spinner.start if on else self.spinner.stop)()
        if text:
            self.status.set_text(text)

    def _check(self, _b=None):
        self._busy(True, "Checking…")
        ask_broker(self.window, "update_index", {}, self._checked)

    def _checked(self, result, error):
        self._busy(False)
        for c in self.list.get_children():
            c.destroy()
        if error is not None:
            self.status.set_text(f"Couldn't check: {error}" if error else "Not checked.")
            return
        pkgs = result.get("packages", [])
        self.status.set_text(f"{result.get('done', '')} · checked at {time.strftime('%H:%M')}")
        for p in pkgs[:60]:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.get_style_context().add_class("nx-row")
            row.pack_start(_label(p["name"], "nx-card-line", wrap=False), True, True, 0)
            row.pack_start(_label(f"{p['from']}  →  {p['to']}", "nx-mono", wrap=False), False, False, 0)
            self.list.pack_start(row, False, False, 0)
        if len(pkgs) > 60:
            self.list.pack_start(_label(f"and {len(pkgs) - 60} more", "nx-card-status"), False, False, 6)
        self.list.show_all()
        self.update_btn.set_sensitive(bool(pkgs))

    def _update(self, _b):
        if not _confirm(self.window, "Update now?", f"This can take a few minutes. Keep the {phone.here()} on and "
                        "plugged in; some apps may need restarting afterwards.", "Update"):
            return
        self._busy(True, "Updating… this can take a few minutes.")
        ask_broker(self.window, "system_update", {}, self._updated)

    def _updated(self, result, error):
        self._busy(False)
        if error is not None:
            self.status.set_text(f"The update didn't finish: {error}" if error else "Not updated.")
            return
        self.status.set_text(result.get("done", "The system is up to date") + ". Restart apps to use their new versions.")
        for c in self.list.get_children():
            c.destroy()


# ---- Startup -----------------------------------------------------------------

class StartupPage:
    def __init__(self, window):
        self.window = window
        _setup_css(window)
        self.page = window._page("Startup")
        self.page.pack_start(_label("Services that start with the computer. A switch changes the next start; "
                                    "it doesn't stop or start anything now. Parts of the system itself aren't listed.",
                                    "nx-intro"), False, False, 0)
        self.status = _label("", "nx-card-status")
        self.page.pack_start(self.status, False, False, 0)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.page.pack_start(self.list, False, False, 0)
        self._updating = False

    def reload(self):
        self.status.set_text("Loading…")
        ask_broker(self.window, "list_services", {}, self._show)

    def _show(self, result, error):
        for c in self.list.get_children():
            c.destroy()
        if error is not None:
            self.status.set_text(f"Couldn't list services: {error}")
            return
        services = [s for s in result.get("services", []) if not s.get("protected")]
        hidden = len(result.get("services", [])) - len(services)
        self.status.set_text((f"{hidden} system service is" if hidden == 1 else f"{hidden} system services are")
                             + " always on and not shown." if hidden else "")
        for s in services:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.get_style_context().add_class("nx-row")
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            text.pack_start(_label(s["name"], "nx-card-line", wrap=False), False, False, 0)
            if s.get("description"):
                text.pack_start(_label(s["description"], "nx-card-status"), False, False, 0)
            row.pack_start(text, True, True, 0)
            state = _label("running" if s.get("running") else "stopped", "nx-tag", *(["ok"] if s.get("running") else []), wrap=False)
            row.pack_start(state, False, False, 0)
            sw = Gtk.Switch()
            sw.set_active(bool(s.get("at_startup")))
            sw.set_valign(Gtk.Align.CENTER)
            sw.connect("notify::active", self._toggled, s)
            row.pack_start(sw, False, False, 0)
            self.list.pack_start(row, False, False, 0)
        self.list.show_all()

    def _toggled(self, sw, _pspec, s):
        if self._updating:
            return
        on = sw.get_active()

        def done(result, error):
            if error is None:
                verb = "will" if on else "won't"
                self.status.set_text(f"{s['name']} {verb} start with the computer.")
                s["at_startup"] = on
            else:
                self._updating = True
                sw.set_active(not on)  # put the switch back
                self._updating = False
                self.status.set_text(f"Couldn't change {s['name']}: {error}" if error else "Not changed.")
        ask_broker(self.window, "enable_service" if on else "disable_service", {"name": s["name"]}, done)
