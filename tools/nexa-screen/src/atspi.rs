//! The accessibility bus (AT-SPI): every GTK app on the desktop describes
//! its window there as a tree of objects (buttons, switches, text fields)
//! with names, states and actions. Screen readers use the same tree; here
//! it lets Nexa AI press a button by its name instead of guessing pixels.
//!
//! The bus's address comes from org.a11y.Bus on the session bus. Every
//! call has a short timeout: a hung app must not hang the assistant.

use dbus::blocking::stdintf::org_freedesktop_dbus::Properties;
use dbus::blocking::{Connection, Proxy};
use dbus::channel::Channel;
use dbus::Path;
use std::time::Duration;

const ACCESSIBLE: &str = "org.a11y.atspi.Accessible";
const ROOT: &str = "/org/a11y/atspi/accessible/root";
const TIMEOUT: Duration = Duration::from_millis(800);

#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Obj {
    pub bus: String,
    pub path: String,
}

pub struct Bus {
    conn: Connection,
}

fn err(e: dbus::Error) -> String {
    e.message().unwrap_or("accessibility bus error").to_string()
}

impl Bus {
    pub fn connect() -> Result<Bus, String> {
        let session = Connection::new_session().map_err(|e| format!("no session bus: {}", err(e)))?;
        let a11y = session.with_proxy("org.a11y.Bus", "/org/a11y/bus", Duration::from_secs(3));
        // Some toolkits only describe themselves while this is on (as with a
        // screen reader running); GTK does it anyway.
        let _ = a11y.set("org.a11y.Status", "IsEnabled", true);
        let (addr,): (String,) = a11y.method_call("org.a11y.Bus", "GetAddress", ())
            .map_err(|e| format!("the accessibility bus isn't running: {}", err(e)))?;
        let mut ch = Channel::open_private(&addr).map_err(|e| format!("accessibility bus: {}", err(e)))?;
        ch.register().map_err(|e| format!("accessibility bus: {}", err(e)))?;
        Ok(Bus { conn: Connection::from(ch) })
    }

    fn proxy<'a>(&'a self, o: &'a Obj) -> Proxy<'a, &'a Connection> {
        self.conn.with_proxy(o.bus.as_str(), o.path.as_str(), TIMEOUT)
    }

    /// The apps on the bus (one root object each).
    pub fn apps(&self) -> Vec<Obj> {
        let reg = Obj { bus: "org.a11y.atspi.Registry".into(), path: ROOT.into() };
        self.children(&reg)
    }

    pub fn pid_of(&self, bus: &str) -> Option<u32> {
        let p = self.conn.with_proxy("org.freedesktop.DBus", "/org/freedesktop/DBus", TIMEOUT);
        p.method_call("org.freedesktop.DBus", "GetConnectionUnixProcessID", (bus,)).ok().map(|(pid,): (u32,)| pid)
    }

    pub fn children(&self, o: &Obj) -> Vec<Obj> {
        let r: Result<(Vec<(String, Path<'static>)>,), _> = self.proxy(o).method_call(ACCESSIBLE, "GetChildren", ());
        r.map(|(v,)| v.into_iter().map(|(bus, path)| Obj { bus, path: path.to_string() }).collect())
            .unwrap_or_default()
    }

    pub fn role(&self, o: &Obj) -> Option<u32> {
        self.proxy(o).method_call(ACCESSIBLE, "GetRole", ()).ok().map(|(r,): (u32,)| r)
    }

    pub fn name(&self, o: &Obj) -> String {
        self.proxy(o).get(ACCESSIBLE, "Name").unwrap_or_default()
    }

    pub fn description(&self, o: &Obj) -> String {
        self.proxy(o).get(ACCESSIBLE, "Description").unwrap_or_default()
    }

    /// The state set as one 64-bit mask (AT-SPI sends two 32-bit words).
    pub fn states(&self, o: &Obj) -> u64 {
        let r: Result<(Vec<u32>,), _> = self.proxy(o).method_call(ACCESSIBLE, "GetState", ());
        r.map(|(w,)| w.first().copied().unwrap_or(0) as u64 | (w.get(1).copied().unwrap_or(0) as u64) << 32)
            .unwrap_or(0)
    }

    pub fn interfaces(&self, o: &Obj) -> Vec<String> {
        self.proxy(o).method_call(ACCESSIBLE, "GetInterfaces", ()).map(|(v,): (Vec<String>,)| v).unwrap_or_default()
    }

    /// The action names, in AT-SPI's order (DoAction takes the index).
    pub fn actions(&self, o: &Obj) -> Vec<String> {
        let r: Result<(Vec<(String, String, String)>,), _> = self.proxy(o).method_call("org.a11y.atspi.Action", "GetActions", ());
        r.map(|(v,)| v.into_iter().map(|(name, _, _)| name).collect()).unwrap_or_default()
    }

    pub fn do_action(&self, o: &Obj, index: i32) -> Result<bool, String> {
        self.proxy(o).method_call("org.a11y.atspi.Action", "DoAction", (index,)).map(|(ok,): (bool,)| ok).map_err(err)
    }

    pub fn text(&self, o: &Obj) -> Option<String> {
        self.proxy(o).method_call("org.a11y.atspi.Text", "GetText", (0i32, -1i32)).ok().map(|(t,): (String,)| t)
    }

    pub fn set_text(&self, o: &Obj, text: &str) -> Result<bool, String> {
        self.proxy(o).method_call("org.a11y.atspi.EditableText", "SetTextContents", (text,))
            .map(|(ok,): (bool,)| ok).map_err(err)
    }

    pub fn value(&self, o: &Obj) -> Option<f64> {
        self.proxy(o).get("org.a11y.atspi.Value", "CurrentValue").ok()
    }

    pub fn set_value(&self, o: &Obj, v: f64) -> Result<(), String> {
        self.proxy(o).set("org.a11y.atspi.Value", "CurrentValue", v).map_err(err)
    }

    /// Where it is inside its window (x, y, width, height). On Wayland apps
    /// don't know where their window is on the screen, so window
    /// coordinates are the only ones that mean anything.
    pub fn extents(&self, o: &Obj) -> Option<(i32, i32, i32, i32)> {
        const WINDOW: u32 = 1;
        self.proxy(o).method_call("org.a11y.atspi.Component", "GetExtents", (WINDOW,)).ok()
            .map(|(r,): ((i32, i32, i32, i32),)| r)
            .filter(|r| r.2 > 0 && r.3 > 0)
    }

    /// Selection.SelectChild: picks a dropdown's i-th choice (GTK 4).
    pub fn select_child(&self, o: &Obj, index: i32) -> Result<bool, String> {
        self.proxy(o).method_call("org.a11y.atspi.Selection", "SelectChild", (index,)).map(|(ok,): (bool,)| ok).map_err(err)
    }

    pub fn grab_focus(&self, o: &Obj) -> Result<bool, String> {
        self.proxy(o).method_call("org.a11y.atspi.Component", "GrabFocus", ()).map(|(ok,): (bool,)| ok).map_err(err)
    }
}
