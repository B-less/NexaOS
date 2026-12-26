"""Calls and texts through the phone's modem: ModemManager on the system
bus. Without it, or without a modem or a SIM, `Line.problem` says so and
nothing pretends to have been sent."""
import os

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

BUS = "org.freedesktop.ModemManager1"
ROOT = "/org/freedesktop/ModemManager1"
MODEM, VOICE, TEXTS = BUS + ".Modem", BUS + ".Modem.Voice", BUS + ".Modem.Messaging"
CALL, SMS = BUS + ".Call", BUS + ".Sms"
PROPS = "org.freedesktop.DBus.Properties"
CALL_STATES = {0: "starting", 1: "calling", 2: "ringing", 3: "incoming", 4: "active", 5: "held", 6: "incoming", 7: "ended"}
RECEIVED = 3
# May be called without unlocking. The network sends 112 and 911 to the right
# place almost everywhere; the rest are the numbers people know at home.
EMERGENCY = {"112", "911", "999", "000", "08", "110", "111", "118", "119", "100", "101", "102", "108", "122", "123",
             "15", "17", "18", "115", "117", "190", "191", "192", "193", "194", "197", "198", "199", "995", "997", "998",
             "10111", "10177"}
NO_MODEM = "This device has no modem for calls and texts."


class LineError(Exception):
    pass


def bus():
    kind = Gio.BusType.SESSION if os.environ.get("NEXA_MODEM_BUS") == "session" else Gio.BusType.SYSTEM  # tests
    return Gio.bus_get_sync(kind, None)


def _plain(e):
    text = e.message or ""
    if any(t in text for t in ("ServiceUnknown", "Spawn.", "NameHasNoOwner", "not provided by any .service", "No such file")):
        return NO_MODEM
    if "NotAuthorized" in text or "AccessDenied" in text or "Unauthorized" in text:
        return "NexaOS isn't allowed to use the modem."
    if "WrongState" in text or "NotRegistered" in text or "NoNetwork" in text:
        return "There's no mobile network here right now."
    return text.split(": ")[-1].strip() or "The modem didn't answer."


class Line:
    """on_call(call) for each change of a call: {path, number, state,
    incoming}; on_text(number, text) for a text that arrived; on_change()
    when a modem comes or goes."""

    def __init__(self, on_call=None, on_text=None, on_change=None):
        self.on_call, self.on_text, self.on_change = on_call or (lambda c: None), on_text, on_change or (lambda: None)
        self.modem = None
        self.problem = NO_MODEM
        self.calls = {}
        try:
            self.bus = bus()
        except GLib.Error:
            self.bus = None
            return
        self.bus.signal_subscribe(BUS, None, None, None, None, Gio.DBusSignalFlags.NONE, self._signal)
        self.look()
        Gio.bus_watch_name_on_connection(self.bus, BUS, Gio.BusNameWatcherFlags.NONE,
                                         lambda *_a: self.look(), lambda *_a: self.look())

    def _ask(self, path, iface, method, args=None, wait=10000):
        try:
            r = self.bus.call_sync(BUS, path, iface, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, wait, None)
        except GLib.Error as e:
            raise LineError(_plain(e)) from None
        return r.unpack() if r is not None else ()

    def _all(self, path, iface):
        return self._ask(path, PROPS, "GetAll", GLib.Variant("(s)", (iface,)))[0]

    def look(self):
        """Is there a modem that can call?"""
        was = (self.modem, self.problem)
        try:
            found = self._ask(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]
            self.modem = next((p for p, i in sorted(found.items()) if VOICE in i), None)
            self.problem = "" if self.modem else NO_MODEM
            if self.modem:
                state = found[self.modem].get(MODEM, {}).get("State", 8)
                self.problem = {-1: "The modem isn't working. Is there a SIM in the phone?", 2: "The SIM is locked. It needs its PIN."}.get(state, "")
        except LineError as e:
            self.modem, self.problem = None, str(e)
        if (self.modem, self.problem) != was:
            self.on_change()

    # -- calls

    def emergency(self, number):
        """One of the numbers above, or one the SIM names."""
        if number in EMERGENCY:
            return True
        try:
            sim = self._ask(self.modem, PROPS, "Get", GLib.Variant("(ss)", (MODEM, "Sim")))[0] if self.modem else "/"
            return sim != "/" and number in self._all(sim, BUS + ".Sim").get("EmergencyNumbers", [])
        except LineError:
            return False

    def call(self, number, sos=False):
        """sos: tried even with a locked SIM; networks take emergency calls without one."""
        if self.problem and not (sos and self.modem):
            raise LineError(self.problem)
        path = self._ask(self.modem, VOICE, "CreateCall", GLib.Variant("(a{sv})", ({"number": GLib.Variant("s", number)},)))[0]
        self._ask(path, CALL, "Start", wait=30000)
        return self._heard(path)

    def answer(self, path):
        self._ask(path, CALL, "Accept", wait=30000)

    def hang_up(self, path):
        self._ask(path, CALL, "Hangup")

    def tone(self, path, key):
        self._ask(path, CALL, "SendDtmf", GLib.Variant("(s)", (key,)))

    def _heard(self, path):
        try:
            p = self._all(path, CALL)
        except LineError:
            p = {"State": 7, "Number": self.calls.get(path, {}).get("number", "")}
        was = self.calls.get(path, {})
        state = CALL_STATES.get(p.get("State", 0), "starting")
        c = {"path": path, "number": p.get("Number") or was.get("number", ""), "state": state,
             "incoming": p.get("Direction") == 1 or was.get("incoming", False)}
        if c == was or was.get("state") == "ended":
            return c
        self.calls[path] = c
        self.on_call(dict(c))
        return c

    def now(self):
        """The calls going on (the app may have opened during one)."""
        if not self.modem:
            return []
        try:
            paths = self._ask(self.modem, VOICE, "ListCalls")[0]
        except LineError:
            return []
        return [c for c in (self._heard(p) for p in paths) if c["state"] != "ended"]

    # -- texts

    def send(self, number, text):
        if self.problem:
            raise LineError(self.problem)
        what = {"number": GLib.Variant("s", number), "text": GLib.Variant("s", text)}
        path = self._ask(self.modem, TEXTS, "Create", GLib.Variant("(a{sv})", (what,)))[0]
        self._ask(path, SMS, "Send", wait=60000)

    def _text(self, path):
        """A text on the modem: hand it over, then make room for the next.
        Only nexa-remind asks for texts, so each is taken once."""
        if self.on_text is None:
            return
        try:
            p = self._all(path, SMS)
        except LineError:
            return
        if p.get("State") != RECEIVED:
            return  # still coming in parts: PropertiesChanged tells
        self.on_text(p.get("Number") or "Unknown", p.get("Text") or "")
        try:
            self._ask(self.modem, TEXTS, "Delete", GLib.Variant("(o)", (path,)))
        except LineError:
            pass

    def waiting_texts(self):
        """Those that came while nothing listened."""
        if not self.modem:
            return
        try:
            for path in self._ask(self.modem, TEXTS, "List")[0]:
                self._text(path)
        except LineError:
            pass

    # -- the modem speaks

    def _signal(self, _bus, _who, path, iface, name, args):
        if name in ("InterfacesAdded", "InterfacesRemoved"):
            self.look()
        elif iface == VOICE and name == "CallAdded":
            self._heard(args.unpack()[0])
        elif iface == VOICE and name == "CallDeleted":
            p = args.unpack()[0]
            if p in self.calls and self.calls[p]["state"] != "ended":
                self.calls[p]["state"] = "ended"
                self.on_call(dict(self.calls[p]))
        elif iface == CALL and name == "StateChanged":
            self._heard(path)
        elif iface == TEXTS and name == "Added":
            sms, received = args.unpack()
            if received:
                self._text(sms)
        elif iface == PROPS and name == "PropertiesChanged" and args.unpack()[0] == SMS:
            if args.unpack()[1].get("State") == RECEIVED:
                self._text(path)
        elif iface == MODEM and name == "StateChanged":
            self.look()
