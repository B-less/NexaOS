//! What you see while Nexa AI uses an app: nexa-presence (C,
//! tools-c/nexa-presence) draws a border and a label, and Nexa's own
//! pointer glides to each thing before it is pressed. This side starts it
//! when needed and tells it where things are, over a socket in this
//! user's private folder.
//!
//! Showing is best effort: if nexa-presence can't start (not installed, no
//! layer-shell), Nexa AI still works and says what it did; the notification
//! from guard::announce still appears. Set NEXA_PRESENCE=off to turn it off.

use crate::sway::{Rect, Window};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

fn off() -> bool {
    std::env::var_os("NEXA_PRESENCE").is_some_and(|v| v == "off")
}

fn connect(start: bool) -> Option<UnixStream> {
    if off() {
        return None;
    }
    let path = crate::guard::dir().ok()?.join("presence.sock");
    if let Ok(s) = UnixStream::connect(&path) {
        return Some(s);
    }
    if !start {
        return None;
    }
    // Its own process group: it outlives this command and isn't stopped with it.
    Command::new("nexa-presence").stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .process_group(0).spawn().ok()?;
    let t = Instant::now();
    while t.elapsed() < Duration::from_millis(2500) {
        std::thread::sleep(Duration::from_millis(50));
        if let Ok(s) = UnixStream::connect(&path) {
            return Some(s);
        }
    }
    None
}

/// One line out, one back (or None when it isn't there or doesn't answer in time).
fn send(line: &str, start: bool, wait: Duration) -> Option<String> {
    let mut s = connect(start)?;
    s.set_write_timeout(Some(Duration::from_millis(500))).ok();
    s.set_read_timeout(Some(wait)).ok();
    s.write_all(format!("{line}\n").as_bytes()).ok()?;
    let mut answer = String::new();
    BufReader::new(s).read_line(&mut answer).ok()?;
    Some(answer.trim().to_string())
}

/// The label: "Nexa AI is using <title>", one short line of plain text.
pub fn label(w: &Window) -> String {
    let title: String = w.title.chars().map(|c| if c.is_control() { ' ' } else { c }).collect();
    let title = title.trim();
    let short: String = title.chars().take(40).collect();
    let short = if title.chars().count() > 40 { format!("{}\u{2026}", short.trim_end()) } else { short };
    if short.is_empty() { "Nexa AI is using an app".into() } else { format!("Nexa AI is using {short}") }
}

/// The border and the label, on the monitor `w` is on.
pub fn show(w: &Window) {
    let o = &w.output;
    send(&format!("show\t{}\t{}\t{}\t{}\t{}", o.x, o.y, o.w, o.h, label(w)), true, Duration::from_secs(1));
}

/// Glide to a rectangle (global coordinates) and wait until the pointer is there.
pub fn point(r: &Rect) {
    send(&format!("point\t{}\t{}\t{}\t{}", r.x, r.y, r.w, r.h), false, Duration::from_secs(2));
}

/// The ripple of a press, where the pointer is.
pub fn tap() {
    send("tap", false, Duration::from_millis(500));
}

/// Off the screen until shown again (for a screenshot); returns once it's gone.
pub fn hide() {
    send("hide", false, Duration::from_secs(1));
}

/// The task is over (or stopped): everything goes.
pub fn end() {
    send("end", false, Duration::from_secs(1));
}

/// Where an element is on the screen: its place in the window (from the
/// app) moved to where the window's own area is (from Sway). None for a
/// window that isn't on screen, or an element that doesn't say.
pub fn element_rect(ext: Option<(i32, i32, i32, i32)>, w: &Window) -> Option<Rect> {
    let (x, y, ew, eh) = ext?;
    if !w.visible || x < -4 || y < -4 || x as i64 > w.content.w || y as i64 > w.content.h {
        return None;
    }
    Some(Rect { x: w.content.x + x as i64, y: w.content.y + y as i64, w: ew as i64, h: eh as i64 })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn win(title: &str) -> Window {
        Window { id: 5, pid: 1, app_id: "nexa-settings".into(), title: title.into(),
                 rect: Rect { x: 0, y: 0, w: 800, h: 600 }, content: Rect { x: 2, y: 26, w: 796, h: 572 },
                 output: Rect { x: 0, y: 0, w: 1280, h: 800 }, visible: true, focused: true }
    }

    #[test]
    fn the_label_is_one_short_plain_line() {
        assert_eq!(label(&win("Settings")), "Nexa AI is using Settings");
        assert_eq!(label(&win("a\tb\nc")), "Nexa AI is using a b c", "no tabs or new lines (they end the command)");
        let long = label(&win(&"x".repeat(100)));
        assert!(long.ends_with('\u{2026}') && long.chars().count() < 60);
        assert_eq!(label(&win("  ")), "Nexa AI is using an app");
    }

    #[test]
    fn an_element_moves_with_its_window() {
        let w = win("Settings");
        assert_eq!(element_rect(Some((100, 40, 80, 30)), &w), Some(Rect { x: 102, y: 66, w: 80, h: 30 }));
        assert_eq!(element_rect(None, &w), None, "an element that doesn't say where it is");
        assert_eq!(element_rect(Some((5000, 40, 80, 30)), &w), None, "outside its window: not believed");
        let mut hidden = w.clone();
        hidden.visible = false;
        assert_eq!(element_rect(Some((100, 40, 80, 30)), &hidden), None, "a window on another workspace");
    }

    #[test]
    fn switched_off_it_does_nothing() {
        std::env::set_var("NEXA_PRESENCE", "off");
        assert!(connect(true).is_none());
        std::env::remove_var("NEXA_PRESENCE");
    }
}
