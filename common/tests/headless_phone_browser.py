"""Nexa Browser on a phone's screen (scripts/test-phone-browser.sh): sites
take it for a phone, pages fit, one page has no row of tabs. With LIVE=url
that page is opened too. Pictures in $OUT."""
import http.server
import os
import subprocess
import threading
import time

os.environ["XDG_DATA_HOME"] = "/tmp/browser-data"
from nexa_browser import window as nb  # noqa: E402  (picks GTK's version)
from gi.repository import GLib, Gtk  # noqa: E402

OUT = os.environ["OUT"]
bad, agents = 0, []


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/fits", "/wide"):
            agents.append(self.headers["User-Agent"])
        body = {"/fits": "<h1>A page that fits</h1><p>" + "words " * 60,
                "/wide": "<div style='width:620px;background:linear-gradient(90deg,#fc6,#6cf)'><h1>A page of 620 pixels</h1></div>"}.get(self.path, "")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(f"<!doctype html><title>{self.path}</title>{body}".encode())

    def log_message(self, *_a):
        pass


def check(ok, what, got=""):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + what + ("" if ok else f"  ({got})"), flush=True)


def until(what, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not what():
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)
    return bool(what())


def ask(view, js):
    got = []
    view.evaluate_javascript(js, -1, None, None, None, lambda v, r: got.append(v.evaluate_javascript_finish(r).to_string()))
    until(lambda: got, 8)
    return got[0] if got else ""


def sizes(view):
    room, wide = (float(n) for n in (ask(view, "innerWidth + ' ' + document.scrollingElement.scrollWidth") or "0 0").split())
    return room, wide


def go(w, uri):
    w.load(uri)
    until(lambda: not w.view().is_loading() and (w.view().get_uri() or "").startswith(uri.rstrip("/")), 40)
    until(lambda: False, 1.2)


def shot(name):
    until(lambda: False, 0.5)
    subprocess.run(["grim", f"{OUT}/browser-{name}.png"])


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=server.serve_forever, daemon=True).start()
site = f"http://127.0.0.1:{server.server_port}"
w = nb.BrowserWindow(restore=False)
w.show_all()
until(lambda: w.view() and not w.view().is_loading())
go(w, site + "/fits")
check(agents and "Mobile" in agents[-1], "a site is told that this is a phone", agents)
check(not w.notebook.get_show_tabs(), "one page has no row of tabs")
check(w.view().get_zoom_level() == 1, "a page that fits stays as it is", w.view().get_zoom_level())
shot("fits")
go(w, site + "/wide")
room, wide = sizes(w.view())
check(wide <= room * 1.04 and w.view().get_zoom_level() < 1, "a page that is too wide is shown smaller", (room, wide, w.view().get_zoom_level()))
shot("wide")
go(w, site + "/fits")
check(w.view().get_zoom_level() == 1, "...only that one", w.view().get_zoom_level())
w._pc_pages()
until(lambda: "Mobile" not in agents[-1], 10)
check("Mobile" not in agents[-1] and w.pc_label.get_text() == "Phone pages", "PC pages: the site is told that this is a PC", agents[-1])
w._pc_pages()
until(lambda: "Mobile" in agents[-1], 10)
check("Mobile" in agents[-1] and w.pc_label.get_text() == "PC pages", "...and a phone again")
w.menu_btn.set_active(True)
shot("menu")
menu = w.menu_btn.get_popover()
height = menu.get_allocated_height()
check(0 < height <= 560, "the menu fits over its button", height)
w.menu_btn.get_popover().popdown()
until(lambda: False, 0.4)
w.new_tab(site + "/wide")
check(w.notebook.get_show_tabs(), "two pages have their tabs")
shot("tabs")
plus = w.notebook.get_action_widget(Gtk.PackType.END)
x, _y = plus.translate_coordinates(w, plus.get_allocated_width(), 0)
check(x <= 360, "...and the whole + button", x)
w.close_tab(w.current())
until(lambda: not w.notebook.get_show_tabs(), 3)
check(not w.notebook.get_show_tabs(), "closing one hides them again")
if os.environ.get("LIVE"):
    go(w, os.environ["LIVE"])
    until(lambda: False, 2)
    room, wide = sizes(w.view())
    check(wide <= room * 1.04 and w.view().get_zoom_level() == 1, f"{os.environ['LIVE']}: its page for phones, which fits", (room, wide, w.view().get_zoom_level()))
    shot("live")
print("all passed" if not bad else f"{bad} failed", flush=True)
os._exit(bool(bad))
