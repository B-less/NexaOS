//! nexa-screen: Nexa AI's eyes and fingers on the desktop. One request per
//! run, as the user, in their Sway session:
//!
//!   echo '{"tool": "elements", "args": {"app": "settings"}}' | nexa-screen
//!
//! Prints {"ok": true, "result": {...}} or {"ok": false, "error": "..."}.
//!
//! By name, through the accessibility tree (fast, exact, no model):
//!   elements {window?, app?}      the window's buttons, switches, fields
//!   press {n} | {name, app?}      press / toggle / open element n, or the
//!                                 one named so (its label, or its start)
//!   find {n} | {name, app?}       which element that is, doing nothing
//!   choose {n|name, option}       pick a dropdown's option by its name
//!   set_text {n|name, text}       replace what a text field holds
//!   set_value {n|name, value}     move a slider
//! By sight, for windows that don't describe themselves (web pages,
//! other toolkits), with Nexa Mind's vision model (UGround, on device):
//!   click {target, window?, app?, right?, double?}
//! Keyboard, to the window (it is focused first):
//!   type {text, window?, app?}    keys {keys: "ctrl+s"}
//! Control:
//!   stop | resume | status        Super+Escape runs `nexa-screen stop`
//!   done                          the request is over: the border and pointer go
//! While it acts, nexa-presence (tools-c) shows a border, a label and Nexa's
//! own pointer gliding to each thing before it is pressed (presence.rs).
//!
//! It never acts while the screen is locked or after Super+Escape, never
//! reads or types into password fields, never touches Nexa AI's own
//! window, and never sends Super shortcuts (those drive the desktop).
//! A window is the most recently used app unless `window` (an id from
//! list_open_windows) or `app` (part of its name) says otherwise.

mod atspi;
mod elements;
mod guard;
mod keys;
mod presence;
mod sway;
mod vision;

use elements::{Element, Found};
use serde_json::{json, Value};
use std::io::Read;
use std::process::Command;
use std::time::{Duration, Instant};

const MAX_REQUEST: u64 = 64 * 1024;
const MAX_TYPED: usize = 2000;

#[derive(serde::Serialize, serde::Deserialize)]
struct Cache {
    window: i64,
    pid: u32,
    app_id: String,
    items: Vec<Element>,
}

fn cache_path() -> Result<std::path::PathBuf, String> {
    Ok(guard::dir()?.join("elements.json"))
}

fn target(args: &Value) -> Result<sway::Window, String> {
    let wins = sway::windows()?;
    // A window id of 0 or less is no id (small models fill optional numbers with 0).
    let w = sway::pick(&wins, args["window"].as_i64().filter(|&i| i > 0), args["app"].as_str())?;
    Ok(w.clone())
}

fn window_json(w: &sway::Window) -> Value {
    json!({"id": w.id, "app_id": w.app_id, "title": w.title})
}

fn no_a11y(w: &sway::Window) -> String {
    format!("{} ({}) doesn't describe its buttons to the system; use click_on with a description of what to click instead",
            w.title, w.app_id)
}

fn read_window(bus: &atspi::Bus, w: &sway::Window) -> Result<Found, String> {
    let app = elements::app_for_pid(bus, w.pid).ok_or_else(|| no_a11y(w))?;
    let frame = elements::frame_for(bus, &app, &w.title).ok_or_else(|| no_a11y(w))?;
    Ok(elements::read(bus, &frame))
}

/// Reads the window and keeps its elements for `press n` and the like.
fn read_and_keep(bus: &atspi::Bus, w: &sway::Window) -> Result<Found, String> {
    let found = read_window(bus, w)?;
    if found.elements.is_empty() && found.text.is_empty() {
        return Err(no_a11y(w));
    }
    let cache = Cache { window: w.id, pid: w.pid, app_id: w.app_id.clone(), items: found.elements.clone() };
    std::fs::write(cache_path()?, serde_json::to_vec(&cache).unwrap()).map_err(|e| e.to_string())?;
    Ok(found)
}

fn elements_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let w = target(args)?;
    let bus = atspi::Bus::connect()?;
    let started = Instant::now();
    let found = read_and_keep(&bus, &w)?;
    let lines: Vec<String> = found.elements.iter().map(Element::line).collect();
    Ok(json!({
        "window": window_json(&w),
        "elements": lines,
        "text": found.text,
        "cut": found.cut,
        "ms": started.elapsed().as_millis() as u64,
    }))
}

/// The element a request means: by `name` (read fresh from the window), or
/// number n from the last `elements`, still on the same window and still
/// the same kind of thing (the screen may have changed since).
fn element(bus: &atspi::Bus, args: &Value) -> Result<(Element, sway::Window), String> {
    if let Some(name) = args["name"].as_str().filter(|n| !n.trim().is_empty()) {
        if args["n"].as_u64().is_none() {
            let w = target(args)?;
            let found = read_and_keep(bus, &w)?;
            let e = elements::by_name(&found.elements, name)?.clone();
            return Ok((e, w));
        }
    }
    let n = args["n"].as_u64().ok_or("say which element: its name, or n from screen_elements")? as usize;
    let raw = std::fs::read(cache_path()?).map_err(|_| "read the screen first (screen_elements)".to_string())?;
    let cache: Cache = serde_json::from_slice(&raw).map_err(|_| "read the screen first (screen_elements)".to_string())?;
    let wins = sway::windows()?;
    let w = wins.iter().find(|w| w.id == cache.window && w.pid == cache.pid)
        .ok_or("that window has closed; read the screen again")?;
    let e = cache.items.into_iter().find(|e| e.n == n).ok_or_else(|| format!("there is no element {n}; read the screen again"))?;
    if bus.role(&e.obj) != Some(e.role) {
        return Err("the window has changed since it was read; read the screen again".into());
    }
    Ok((e, w.clone()))
}

fn state_now(bus: &atspi::Bus, e: &Element) -> Vec<&'static str> {
    std::thread::sleep(Duration::from_millis(300));
    elements::state_words(&e.kind, bus.states(&e.obj))
}

/// Which element a request means, without doing anything (Nexa AI checks
/// its words before asking to press it).
fn find_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let bus = atspi::Bus::connect()?;
    let (e, w) = element(&bus, args)?;
    let at = place(&bus, &e, &w).map(|r| [r.x, r.y, r.w, r.h]);
    Ok(json!({"element": e.line(), "n": e.n, "at": at, "window": window_json(&w)}))
}

/// Where an element is on the screen. Apps give its place counted from the
/// corner of their window frame, and GTK's frame includes an invisible
/// shadow around the window (20 px on each side in Nexa's apps, none when
/// tiled by some compositors). Where the frame's own children start is
/// where the window really starts, whatever the shadow.
fn place(bus: &atspi::Bus, e: &Element, w: &sway::Window) -> Option<sway::Rect> {
    let (x, y, ew, eh) = bus.extents(&e.obj)?;
    let frame = elements::app_for_pid(bus, w.pid).and_then(|app| elements::frame_for(bus, &app, &w.title));
    let corners: Vec<(i32, i32)> = frame.map(|f| bus.children(&f)).unwrap_or_default().iter()
        .filter_map(|c| bus.extents(c)).map(|(cx, cy, _, _)| (cx, cy)).collect();
    let fx = corners.iter().map(|c| c.0).min().unwrap_or(0).clamp(0, 100);
    let fy = corners.iter().map(|c| c.1).min().unwrap_or(0).clamp(0, 100);
    presence::element_rect(Some((x - fx, y - fy, ew, eh)), w)
}

/// The border and label, then Nexa's pointer gliding to the element (when
/// its window is on screen), so you see what is about to be pressed.
fn show_and_point(bus: &atspi::Bus, e: &Element, w: &sway::Window) {
    presence::show(w);
    if let Some(r) = place(bus, e, w) {
        presence::point(&r);
    }
}

fn press_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let bus = atspi::Bus::connect()?;
    let (e, w) = element(&bus, args)?;
    guard::announce(&w.title);
    show_and_point(&bus, &e, &w);
    let actions = bus.actions(&e.obj);
    match elements::press_action(&actions) {
        Some(i) => {
            if !bus.do_action(&e.obj, i as i32)? {
                return Err(format!("{} \"{}\" didn't respond", e.kind, e.name));
            }
        }
        // Fields and list rows without an action: put the focus there.
        None => {
            bus.grab_focus(&e.obj)?;
        }
    }
    presence::tap();
    Ok(json!({"pressed": e.line(), "now": state_now(&bus, &e), "window": window_json(&w)}))
}

fn choose_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let want = args["option"].as_str().ok_or("option is missing: which choice to pick")?;
    let bus = atspi::Bus::connect()?;
    let (e, w) = element(&bus, args)?;
    if e.kind != "dropdown" {
        return Err(format!("element {} is a {}, not a dropdown", e.n, e.kind));
    }
    let opts = elements::options(&bus, &e.obj);
    if opts.is_empty() {
        // GTK 4: the choices are in the description, picked by number.
        let named: Vec<(String, usize)> = elements::described_choices(&bus.description(&e.obj))
            .into_iter().enumerate().map(|(i, n)| (n, i)).collect();
        let &i = elements::pick_option(&named, want)?;
        guard::announce(&w.title);
        show_and_point(&bus, &e, &w);
        if !bus.select_child(&e.obj, i as i32)? {
            return Err(format!("dropdown \"{}\" didn't take that choice", e.name));
        }
        presence::tap();
        std::thread::sleep(Duration::from_millis(300));
        return Ok(json!({"dropdown": e.name, "now": elements::clean(&bus.name(&e.obj), 60), "window": window_json(&w)}));
    }
    let item = elements::pick_option(&opts, want)?;
    guard::announce(&w.title);
    show_and_point(&bus, &e, &w);
    let i = elements::press_action(&bus.actions(item)).ok_or("that option can't be chosen")?;
    bus.do_action(item, i as i32)?;
    presence::tap();
    std::thread::sleep(Duration::from_millis(300));
    Ok(json!({"dropdown": e.name, "now": elements::clean(&bus.name(&e.obj), 60), "window": window_json(&w)}))
}

fn set_text_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let text = args["text"].as_str().ok_or("text is missing")?;
    if text.chars().count() > MAX_TYPED {
        return Err(format!("that is more than {MAX_TYPED} characters"));
    }
    let bus = atspi::Bus::connect()?;
    let (e, w) = element(&bus, args)?;
    if e.role == elements::role::PASSWORD_TEXT {
        return Err("Nexa AI never types into password fields; please type it yourself".into());
    }
    if e.kind != "text field" && e.kind != "number field" {
        return Err(format!("element {} is a {}, not a text field", e.n, e.kind));
    }
    guard::announce(&w.title);
    show_and_point(&bus, &e, &w);
    if !bus.set_text(&e.obj, text)? {
        return Err(format!("\"{}\" didn't accept the text (it may be read-only)", e.name));
    }
    let now = bus.text(&e.obj).map(|t| elements::clean(&t, 60));
    Ok(json!({"field": e.name, "now": now, "window": window_json(&w)}))
}

fn set_value_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let v = args["value"].as_f64().ok_or("value must be a number")?;
    let bus = atspi::Bus::connect()?;
    let (e, w) = element(&bus, args)?;
    if e.kind != "slider" && e.kind != "number field" {
        return Err(format!("element {} is a {}, not a slider", e.n, e.kind));
    }
    guard::announce(&w.title);
    show_and_point(&bus, &e, &w);
    bus.set_value(&e.obj, v)?;
    presence::tap();
    Ok(json!({"slider": e.name, "now": bus.value(&e.obj), "window": window_json(&w)}))
}

/// The window to the front, as a person would before typing or clicking.
fn bring_forward(w: &sway::Window) -> Result<sway::Window, String> {
    sway::focus(w)?;
    std::thread::sleep(Duration::from_millis(150));
    // Where it is now (focusing can move a window to the front workspace).
    sway::windows()?.into_iter().find(|x| x.id == w.id).ok_or_else(|| "the window closed".to_string())
}

fn click_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let what = args["target"].as_str().map(str::trim).filter(|t| !t.is_empty())
        .ok_or("target is missing: say what to click, e.g. \"the blue Sign in button\"")?;
    if what.chars().count() > 300 {
        return Err("describe the target in fewer words".into());
    }
    let w = bring_forward(&target(args)?)?;
    if !w.visible || w.rect.w < 4 || w.rect.h < 4 {
        return Err(format!("{} isn't on screen", w.title));
    }
    guard::announce(&w.title);
    sway::can_click()?;
    // The border and pointer must not be in the picture the model looks at.
    presence::hide();
    let shot = vision::screenshot(&w.rect);
    presence::show(&w);
    let p = vision::ground(&shot?, what)?;
    // The model took a while: the user may have pressed stop or locked up.
    guard::check()?;
    let now = sway::windows()?.into_iter().find(|x| x.id == w.id).ok_or("the window closed")?;
    if now.rect != w.rect {
        return Err("the window moved while looking at it; try again".into());
    }
    let (x, y) = vision::to_screen(&w.rect, p.x, p.y);
    presence::point(&sway::Rect { x, y, w: 0, h: 0 });
    sway::click(x, y, args["right"].as_bool().unwrap_or(false), args["double"].as_bool().unwrap_or(false))?;
    presence::tap();
    Ok(json!({"clicked": what, "at": [x, y], "seconds": (p.ms as f64 / 100.0).round() / 10.0, "window": window_json(&w)}))
}

fn refuse_password_focus(w: &sway::Window) -> Result<(), String> {
    // Only knowable for apps on the accessibility bus; others are let through.
    if let Ok(bus) = atspi::Bus::connect() {
        if let Ok(found) = read_window(&bus, w) {
            if found.focused_password {
                return Err("the cursor is in a password field; Nexa AI never types passwords".into());
            }
        }
    }
    Ok(())
}

fn wtype(argv: &[String]) -> Result<(), String> {
    let out = Command::new("wtype").args(argv).output().map_err(|e| format!("wtype (keyboard): {e}"))?;
    if !out.status.success() {
        return Err(format!("couldn't type: {}", String::from_utf8_lossy(&out.stderr).trim()));
    }
    Ok(())
}

fn type_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let text = args["text"].as_str().ok_or("text is missing")?;
    if text.is_empty() || text.chars().count() > MAX_TYPED {
        return Err(format!("text must be 1 to {MAX_TYPED} characters"));
    }
    let w = bring_forward(&target(args)?)?;
    refuse_password_focus(&w)?;
    guard::announce(&w.title);
    presence::show(&w);
    wtype(&["--".to_string(), text.to_string()])?;
    Ok(json!({"typed": text.chars().count(), "window": window_json(&w)}))
}

fn keys_tool(args: &Value) -> Result<Value, String> {
    guard::check()?;
    let combo = args["keys"].as_str().ok_or("keys is missing, e.g. \"ctrl+s\" or \"enter\"")?;
    let argv = keys::wtype_args(combo)?;
    let w = bring_forward(&target(args)?)?;
    guard::announce(&w.title);
    presence::show(&w);
    wtype(&argv)?;
    Ok(json!({"pressed": combo, "window": window_json(&w)}))
}

fn handle(input: &[u8]) -> Result<Value, String> {
    let req: Value = serde_json::from_slice(input).map_err(|e| format!("bad request: {e}"))?;
    let tool = req["tool"].as_str().ok_or("missing 'tool'")?;
    let args = req.get("args").cloned().unwrap_or_else(|| json!({}));
    match tool {
        "elements" => elements_tool(&args),
        "find" => find_tool(&args),
        "press" => press_tool(&args),
        "choose" => choose_tool(&args),
        "set_text" => set_text_tool(&args),
        "set_value" => set_value_tool(&args),
        "click" => click_tool(&args),
        "type" => type_tool(&args),
        "keys" => keys_tool(&args),
        "stop" => guard::stop().map(|_| {
            presence::end();
            json!({"stopped": true})
        }),
        // The task is over: the border and pointer go.
        "done" => {
            presence::end();
            Ok(json!({"done": true}))
        }
        "resume" => guard::resume().map(|_| json!({"stopped": false})),
        "status" => Ok(json!({"stopped": guard::stopped(), "locked": guard::locked_in(std::path::Path::new("/proc"))})),
        _ => Err(format!("unknown tool '{tool}'")),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    // Shortcuts for keybindings: `nexa-screen stop`.
    let input = match args.first().map(String::as_str) {
        Some(t @ ("stop" | "resume" | "status" | "done")) => json!({"tool": t}).to_string().into_bytes(),
        Some(_) => {
            eprintln!("usage: echo '{{\"tool\": ..., \"args\": {{...}}}}' | nexa-screen   |   nexa-screen stop|resume|status|done");
            std::process::exit(2);
        }
        None => {
            let mut v = Vec::new();
            if let Err(e) = std::io::stdin().take(MAX_REQUEST).read_to_end(&mut v) {
                println!("{}", json!({"ok": false, "error": e.to_string()}));
                std::process::exit(1);
            }
            v
        }
    };
    match handle(&input) {
        Ok(result) => println!("{}", json!({"ok": true, "result": result})),
        Err(error) => {
            println!("{}", json!({"ok": false, "error": error}));
            std::process::exit(1);
        }
    }
}
