"""A pretend ModemManager on the session bus. Files in $MOCK_DIR steer it:
`ring` (a number calls), `text` (number|words arrives), `pickup`, `drop`
(the other side answers, hangs up); what it was asked is added to `log`.
$MOCK_STATE: the modem's state (2: the SIM is locked)."""
import os

from gi.repository import Gio, GLib

BUS = "org.freedesktop.ModemManager1"
ROOT = "/org/freedesktop/ModemManager1"
M = ROOT + "/Modem/0"
XML = f"""<node>
<interface name="org.freedesktop.DBus.ObjectManager"><method name="GetManagedObjects"><arg direction="out" type="a{{oa{{sa{{sv}}}}}}"/></method></interface>
<interface name="{BUS}.Modem.Voice">
 <method name="CreateCall"><arg direction="in" type="a{{sv}}"/><arg direction="out" type="o"/></method>
 <method name="ListCalls"><arg direction="out" type="ao"/></method>
 <signal name="CallAdded"><arg type="o"/></signal><signal name="CallDeleted"><arg type="o"/></signal></interface>
<interface name="{BUS}.Modem.Messaging">
 <method name="Create"><arg direction="in" type="a{{sv}}"/><arg direction="out" type="o"/></method>
 <method name="List"><arg direction="out" type="ao"/></method><method name="Delete"><arg direction="in" type="o"/></method>
 <signal name="Added"><arg type="o"/><arg type="b"/></signal></interface>
<interface name="{BUS}.Call"><method name="Start"/><method name="Accept"/><method name="Hangup"/><method name="SendDtmf"><arg direction="in" type="s"/></method>
 <property name="State" type="i" access="read"/><property name="Direction" type="i" access="read"/><property name="Number" type="s" access="read"/>
 <signal name="StateChanged"><arg type="i"/><arg type="i"/><arg type="u"/></signal></interface>
<interface name="{BUS}.Sms"><method name="Send"/>
 <property name="State" type="u" access="read"/><property name="Number" type="s" access="read"/><property name="Text" type="s" access="read"/></interface>
<interface name="org.freedesktop.Notifications"><method name="Notify"><arg direction="in" type="s"/><arg direction="in" type="u"/><arg direction="in" type="s"/>
 <arg direction="in" type="s"/><arg direction="in" type="s"/><arg direction="in" type="as"/><arg direction="in" type="a{{sv}}"/><arg direction="in" type="i"/><arg direction="out" type="u"/></method></interface>
</node>"""
info = {i.name: i for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces}
d = os.environ["MOCK_DIR"]
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
calls, texts, n = {}, {}, [0]


def log(t):
    with open(d + "/log", "a") as f:
        f.write(t + "\n")


def emit(path, iface, name, sig, *args):
    bus.emit_signal(None, path, iface, name, GLib.Variant(sig, args))


def put(kind, store, iface, props):
    n[0] += 1
    path = f"{ROOT}/{kind}/{n[0]}"
    store[path] = props
    bus.register_object(path, info[iface], lambda *a: asked(path, *a[3:]), lambda _c, _s, _p, _i, name: GLib.Variant({"Number": "s", "Text": "s", "Direction": "i"}.get(name, "i" if store is calls else "u"), store[path][name]), None)
    return path


def state(path, new):
    old, calls[path]["State"] = calls[path]["State"], new
    emit(path, BUS + ".Call", "StateChanged", "(iiu)", old, new, 0)
    if new == 7:
        emit(M, BUS + ".Modem.Voice", "CallDeleted", "(o)", path)


def asked(path, _iface, method, args, inv):
    a = args.unpack()
    if method == "GetManagedObjects":
        inv.return_value(GLib.Variant("(a{oa{sa{sv}}})", ({M: {BUS + ".Modem": {"State": GLib.Variant("i", int(os.environ.get("MOCK_STATE", "8")))}, BUS + ".Modem.Voice": {}, BUS + ".Modem.Messaging": {}}},)))
        return
    if method == "CreateCall":
        p = put("Call", calls, BUS + ".Call", {"State": 0, "Direction": 2, "Number": a[0]["number"]})
        inv.return_value(GLib.Variant("(o)", (p,)))
        emit(M, BUS + ".Modem.Voice", "CallAdded", "(o)", p)
        return
    if method == "Create":
        inv.return_value(GLib.Variant("(o)", (put("SMS", texts, BUS + ".Sms", {"State": 0, "Number": a[0]["number"], "Text": a[0]["text"]}),)))
        return
    if method in ("ListCalls", "List"):
        inv.return_value(GLib.Variant("(ao)", ([p for p, c in calls.items() if c["State"] != 7] if method == "ListCalls" else list(texts),)))
        return
    if method == "Send" and texts[path]["Text"] == "fail":
        inv.return_dbus_error("org.freedesktop.ModemManager1.Error.Core.WrongState", "not registered")
        return
    inv.return_value(None)
    if method == "Delete":
        texts.pop(a[0], None)
        log("deleted")
    elif method == "Send":
        log(f"sent {texts[path]['Number']} {texts[path]['Text']}")
    elif method == "Start":
        log(f"call {calls[path]['Number']}")
        state(path, 2)
    elif method == "Accept":
        log("answer")
        state(path, 4)
    elif method == "Hangup":
        log("hangup")
        state(path, 7)
    elif method == "SendDtmf":
        log(f"tone {a[0]}")


def look():
    for name in ("ring", "text", "pickup", "drop"):
        p = f"{d}/{name}"
        if not os.path.exists(p):
            continue
        with open(p) as f:
            t = f.read().strip()
        os.unlink(p)
        live = [c for c, x in calls.items() if x["State"] != 7]
        if name == "ring":
            emit(M, BUS + ".Modem.Voice", "CallAdded", "(o)", put("Call", calls, BUS + ".Call", {"State": 3, "Direction": 1, "Number": t}))
        elif name == "text":
            who, words = t.split("|", 1)
            emit(M, BUS + ".Modem.Messaging", "Added", "(ob)", put("SMS", texts, BUS + ".Sms", {"State": 3, "Number": who, "Text": words}), True)
        elif live:
            state(live[-1], 4 if name == "pickup" else 7)
    return True


bus.register_object(ROOT, info["org.freedesktop.DBus.ObjectManager"], lambda *a: asked(ROOT, *a[3:]), None, None)
for i in (".Modem.Voice", ".Modem.Messaging"):
    bus.register_object(M, info[BUS + i], lambda *a: asked(M, *a[3:]), None, None)
# Notifications too: what was shown is added to `notes`.
def shown(_c, _s, _p, _i, _m, args, inv):
    a = args.unpack()
    with open(d + "/notes", "a") as f:
        f.write(f"{a[0]}|{a[3]}|{a[4]}\n")
    inv.return_value(GLib.Variant("(u)", (7,)))


bus.register_object("/org/freedesktop/Notifications", info["org.freedesktop.Notifications"], shown, None, None)
Gio.bus_own_name_on_connection(bus, "org.freedesktop.Notifications", Gio.BusNameOwnerFlags.NONE, None, None)
Gio.bus_own_name_on_connection(bus, BUS, Gio.BusNameOwnerFlags.NONE, None, None)
GLib.timeout_add(80, look)
GLib.MainLoop().run()
