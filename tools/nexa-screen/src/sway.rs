//! Sway's IPC socket ($SWAYSOCK): the window list, focus, and the pointer
//! (`seat <name> cursor set|press|release`, so clicks need no extra
//! protocol or helper program).

use serde_json::Value;
use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::time::Duration;

const RUN_COMMAND: u32 = 0;
const GET_TREE: u32 = 4;
const GET_SEATS: u32 = 101;
const MAGIC: &[u8] = b"i3-ipc";

fn request(kind: u32, payload: &str) -> Result<Value, String> {
    let path = std::env::var_os("SWAYSOCK").ok_or("not in a Sway session (SWAYSOCK is not set)")?;
    let mut s = UnixStream::connect(&path).map_err(|e| format!("can't reach Sway: {e}"))?;
    s.set_read_timeout(Some(Duration::from_secs(5))).ok();
    let mut msg = MAGIC.to_vec();
    msg.extend((payload.len() as u32).to_ne_bytes());
    msg.extend(kind.to_ne_bytes());
    msg.extend(payload.as_bytes());
    s.write_all(&msg).map_err(|e| format!("Sway: {e}"))?;
    let mut head = [0u8; 14];
    s.read_exact(&mut head).map_err(|e| format!("Sway: {e}"))?;
    if &head[..6] != MAGIC {
        return Err("Sway sent something unexpected".into());
    }
    let len = u32::from_ne_bytes(head[6..10].try_into().unwrap()) as usize;
    if len > 64 << 20 {
        return Err("Sway's answer is too large".into());
    }
    let mut body = vec![0; len];
    s.read_exact(&mut body).map_err(|e| format!("Sway: {e}"))?;
    serde_json::from_slice(&body).map_err(|e| format!("Sway: {e}"))
}

pub fn command(cmd: &str) -> Result<(), String> {
    let v = request(RUN_COMMAND, cmd)?;
    for r in v.as_array().into_iter().flatten() {
        if r["success"] != Value::Bool(true) {
            return Err(r["error"].as_str().unwrap_or("Sway refused the command").to_string());
        }
    }
    Ok(())
}

#[derive(Clone, Debug, PartialEq, serde::Serialize)]
pub struct Rect {
    pub x: i64,
    pub y: i64,
    pub w: i64,
    pub h: i64,
}

#[derive(Clone, Debug, serde::Serialize)]
pub struct Window {
    pub id: i64,
    pub pid: u32,
    pub app_id: String,
    pub title: String,
    pub rect: Rect,
    /// The app's own area inside the border and title bar.
    pub content: Rect,
    /// The monitor (output) it is on.
    pub output: Rect,
    pub visible: bool,
    pub focused: bool,
}

fn rect(v: &Value) -> Rect {
    let n = |k: &str| v[k].as_i64().unwrap_or(0);
    Rect { x: n("x"), y: n("y"), w: n("width"), h: n("height") }
}

/// Every app window, the most recently focused first. Sway keeps each
/// container's children in focus order ("focus": [ids]), so walking the
/// tree in that order gives recency without watching events.
pub fn windows_in(tree: &Value) -> Vec<Window> {
    fn walk(node: &Value, output: &Rect, out: &mut Vec<Window>) {
        let here = if node["type"] == "output" { rect(&node["rect"]) } else { output.clone() };
        let app_id = node["app_id"].as_str().map(String::from)
            .or_else(|| node["window_properties"]["class"].as_str().map(String::from));
        if let (Some(app_id), Some(pid)) = (app_id, node["pid"].as_u64()) {
            let r = rect(&node["rect"]);
            // window_rect is relative to rect; missing (old Sway): the whole rect.
            let content = match node.get("window_rect") {
                Some(wr) if wr["width"].as_i64().unwrap_or(0) > 0 => {
                    let wr = rect(wr);
                    Rect { x: r.x + wr.x, y: r.y + wr.y, w: wr.w, h: wr.h }
                }
                _ => r.clone(),
            };
            out.push(Window {
                id: node["id"].as_i64().unwrap_or(0),
                pid: pid as u32,
                app_id,
                title: node["name"].as_str().unwrap_or("").to_string(),
                rect: r,
                content,
                output: here,
                visible: node["visible"].as_bool().unwrap_or(false),
                focused: node["focused"].as_bool().unwrap_or(false),
            });
            return;
        }
        // The scratchpad holds hidden windows; they can't be seen or clicked.
        if node["name"] == "__i3_scratch" {
            return;
        }
        let mut kids: Vec<&Value> = node["nodes"].as_array().into_iter().flatten()
            .chain(node["floating_nodes"].as_array().into_iter().flatten()).collect();
        let order: Vec<i64> = node["focus"].as_array().into_iter().flatten().filter_map(Value::as_i64).collect();
        kids.sort_by_key(|k| {
            let id = k["id"].as_i64().unwrap_or(-1);
            order.iter().position(|&o| o == id).unwrap_or(usize::MAX)
        });
        for k in kids {
            walk(k, &here, out);
        }
    }
    let mut out = Vec::new();
    walk(tree, &Rect { x: 0, y: 0, w: 0, h: 0 }, &mut out);
    out
}

pub fn windows() -> Result<Vec<Window>, String> {
    Ok(windows_in(&request(GET_TREE, "")?))
}

/// Windows Nexa AI must never act on: its own.
pub const SELF_APPS: &[&str] = &["nexa-ai"];

/// The window a request means: an id, else an app (app id or title,
/// any case), else the most recently used window that isn't Nexa AI's own.
pub fn pick<'a>(wins: &'a [Window], id: Option<i64>, app: Option<&str>) -> Result<&'a Window, String> {
    let others = || wins.iter().filter(|w| !SELF_APPS.contains(&w.app_id.as_str()));
    if let Some(id) = id {
        return others().find(|w| w.id == id).ok_or_else(|| format!("no window with id {id}"));
    }
    if let Some(app) = app.map(str::to_lowercase).filter(|a| !a.trim().is_empty()) {
        let app = app.trim();
        return others()
            .find(|w| w.app_id.to_lowercase() == app)
            .or_else(|| others().find(|w| w.app_id.to_lowercase().contains(app) || w.title.to_lowercase().contains(app)))
            .ok_or_else(|| format!("no open window matches '{app}'"));
    }
    others().next().ok_or_else(|| "no app window is open".to_string())
}

pub fn focus(w: &Window) -> Result<(), String> {
    command(&format!("[con_id={}] focus", w.id))
}

/// wl_seat's capability bit for a pointer (mouse, touchpad, tablet).
const POINTER: u64 = 1;

/// The seat to click with. Sway can only click through a seat that has a
/// pointer: every laptop does (its touchpad), a bare tablet may not.
fn seat() -> Result<String, String> {
    let v = request(GET_SEATS, "")?;
    let s = v.as_array().and_then(|a| a.iter().find(|s| s["capabilities"].as_u64().unwrap_or(0) & POINTER != 0))
        .ok_or("this computer has no mouse or touchpad, so Nexa AI can't click; it can still press buttons by name")?;
    let name = s["name"].as_str().unwrap_or("seat0");
    if !name.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        return Err("unexpected seat name".into());
    }
    Ok(name.to_string())
}

/// Checked before the slow look at the screen, not after it.
pub fn can_click() -> Result<(), String> {
    seat().map(|_| ())
}

/// A real pointer click at layout coordinates (what the app receives is
/// the same as from a mouse).
pub fn click(x: i64, y: i64, right: bool, double: bool) -> Result<(), String> {
    let seat = seat()?;
    let button = if right { "button3" } else { "button1" };
    command(&format!("seat {seat} cursor set {x} {y}"))?;
    std::thread::sleep(Duration::from_millis(60));
    for i in 0..if double { 2 } else { 1 } {
        if i > 0 {
            std::thread::sleep(Duration::from_millis(80));
        }
        command(&format!("seat {seat} cursor press {button}"))?;
        std::thread::sleep(Duration::from_millis(40));
        command(&format!("seat {seat} cursor release {button}"))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn view(id: i64, app: &str, title: &str) -> Value {
        json!({"id": id, "type": "con", "app_id": app, "pid": 100 + id, "name": title, "visible": true,
               "rect": {"x": 10, "y": 20, "width": 300, "height": 200}, "nodes": [], "floating_nodes": []})
    }

    fn tree() -> Value {
        // Workspace 1 holds Files (5) and Nexa AI (6, focused last); Settings
        // (7) floats; workspace 2 holds the Browser (8), focused before them.
        json!({"id": 1, "focus": [2], "nodes": [{"id": 2, "type": "output", "rect": {"x": 1920, "y": 0, "width": 1280, "height": 800},
                 "focus": [3, 4], "nodes": [
            {"id": 4, "name": "2", "focus": [8], "nodes": [view(8, "nexa-browser", "News")], "floating_nodes": []},
            {"id": 3, "name": "1", "focus": [6, 7, 5], "nodes": [view(5, "nexa-files", "Home"), view(6, "nexa-ai", "Nexa AI")],
             "floating_nodes": [view(7, "nexa-settings", "Settings")]},
        ]}, {"id": 9, "name": "__i3_scratch", "nodes": [view(10, "hidden", "x")]}]})
    }

    #[test]
    fn windows_come_most_recent_first() {
        let ids: Vec<i64> = windows_in(&tree()).iter().map(|w| w.id).collect();
        assert_eq!(ids, [6, 7, 5, 8], "focus order within each container; scratchpad left out");
        let w = &windows_in(&tree())[1];
        assert_eq!((w.pid, w.app_id.as_str(), &w.rect), (107, "nexa-settings", &Rect { x: 10, y: 20, w: 300, h: 200 }));
        assert_eq!(w.content, w.rect, "no window_rect: the whole rect");
        assert_eq!(w.output, Rect { x: 1920, y: 0, w: 1280, h: 800 }, "the monitor it is on");
    }

    #[test]
    fn the_app_area_is_inside_border_and_title() {
        let mut v = view(5, "nexa-files", "Home");
        v["window_rect"] = json!({"x": 2, "y": 24, "width": 296, "height": 174});
        let w = &windows_in(&json!({"nodes": [v]}))[0];
        assert_eq!(w.content, Rect { x: 12, y: 44, w: 296, h: 174 });
    }

    #[test]
    fn picking_a_window_skips_nexa_ai() {
        let wins = windows_in(&tree());
        assert_eq!(pick(&wins, None, None).unwrap().app_id, "nexa-settings", "the last one used that isn't Nexa AI");
        assert_eq!(pick(&wins, None, Some("Files")).unwrap().id, 5);
        assert_eq!(pick(&wins, None, Some("news")).unwrap().id, 8, "by title too");
        assert_eq!(pick(&wins, Some(8), None).unwrap().app_id, "nexa-browser");
        assert!(pick(&wins, Some(6), None).is_err(), "never Nexa AI's own window");
        assert!(pick(&wins, None, Some("nexa-ai")).is_err());
        assert!(pick(&wins, None, Some("mail")).is_err());
        assert_eq!(pick(&wins, None, Some("  ")).unwrap().id, 7, "a blank app is no filter");
    }
}
