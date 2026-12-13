//! Finding something on screen by its look: a screenshot of one window
//! (grim, scaled down to at most MAX_PIXELS), sent to Nexa Mind's vision
//! model (UGround, on this computer: POST /v1/vision/ground on mind.sock),
//! which answers with a point. Nothing leaves the machine.

use crate::sway::Rect;
use serde_json::{json, Value};
use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::process::Command;
use std::time::Duration;

/// About 960 x 600: measured on NexaOS screenshots, the first answer about a
/// new screenshot takes ~23 s on a 4-core CPU and stays accurate; half that
/// (640 x 400) is ~9 s but picked the neighbouring button.
pub const MAX_PIXELS: f64 = 600_000.0;

pub fn scale_for(r: &Rect) -> f64 {
    let px = (r.w.max(1) * r.h.max(1)) as f64;
    let s = (MAX_PIXELS / px).sqrt().min(1.0);
    (s * 100.0).floor() / 100.0
}

/// The point the model gave (0..1000 across the picture each way) on the
/// desktop.
pub fn to_screen(r: &Rect, x: f64, y: f64) -> (i64, i64) {
    let clamp = |v: f64| v.clamp(0.0, 999.0);
    (r.x + (clamp(x) * r.w as f64 / 1000.0).round() as i64, r.y + (clamp(y) * r.h as f64 / 1000.0).round() as i64)
}

pub fn screenshot(r: &Rect) -> Result<Vec<u8>, String> {
    let geometry = format!("{},{} {}x{}", r.x, r.y, r.w, r.h);
    let out = Command::new("grim")
        .args(["-s", &format!("{:.2}", scale_for(r)), "-g", &geometry, "-t", "jpeg", "-q", "85", "-"])
        .output()
        .map_err(|e| format!("grim (screenshots): {e}"))?;
    if !out.status.success() || out.stdout.is_empty() {
        return Err(format!("couldn't take a screenshot: {}", String::from_utf8_lossy(&out.stderr).trim()));
    }
    Ok(out.stdout)
}

pub fn base64(data: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut s = String::with_capacity(data.len().div_ceil(3) * 4);
    for c in data.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        for i in 0..4 {
            if i <= c.len() {
                s.push(T[(n >> (18 - 6 * i) & 63) as usize] as char);
            } else {
                s.push('=');
            }
        }
    }
    s
}

fn mind_socket() -> String {
    std::env::var("NEXA_MIND_SOCKET").unwrap_or_else(|_| "/run/nexa-mind/mind.sock".into())
}

/// One request to Nexa Mind (HTTP/1.1 over its Unix socket).
pub fn post(path: &str, body: &Value) -> Result<(u16, Value), String> {
    let sock = mind_socket();
    let mut s = UnixStream::connect(&sock).map_err(|e| format!("Nexa Mind isn't running ({sock}: {e})"))?;
    // The first look at a new screenshot can take a minute on a slow CPU.
    s.set_read_timeout(Some(Duration::from_secs(300))).ok();
    let body = body.to_string();
    write!(s, "POST {path} HTTP/1.1\r\nHost: nexa-mind\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
           body.len()).map_err(|e| e.to_string())?;
    let mut raw = Vec::new();
    s.read_to_end(&mut raw).map_err(|e| format!("Nexa Mind: {e}"))?;
    let split = raw.windows(4).position(|w| w == b"\r\n\r\n").ok_or("Nexa Mind sent a broken answer")?;
    let head = String::from_utf8_lossy(&raw[..split]);
    let code = head.split_whitespace().nth(1).and_then(|c| c.parse().ok()).unwrap_or(0);
    Ok((code, serde_json::from_slice(&raw[split + 4..]).unwrap_or(Value::Null)))
}

pub struct Point {
    pub x: f64,
    pub y: f64,
    pub ms: u64,
}

pub fn ground(image: &[u8], target: &str) -> Result<Point, String> {
    let (code, v) = post("/v1/vision/ground", &json!({"image": base64(image), "mime": "image/jpeg", "target": target}))?;
    if code != 200 {
        let e = v["error"].as_str().unwrap_or("the vision model failed");
        return Err(if code == 409 {
            format!("{e}. Download \"UGround\" in Settings > Nexa Mind to click by sight")
        } else {
            e.to_string()
        });
    }
    match (v["x"].as_f64(), v["y"].as_f64()) {
        (Some(x), Some(y)) => Ok(Point { x, y, ms: v["ms"].as_u64().unwrap_or(0) }),
        _ => Err("the vision model didn't give a point".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn screenshots_are_kept_small() {
        let full = Rect { x: 0, y: 0, w: 1280, h: 800 };
        assert_eq!(scale_for(&full), 0.76);
        assert_eq!(scale_for(&Rect { x: 0, y: 0, w: 500, h: 400 }), 1.0, "small windows stay sharp");
        assert_eq!(scale_for(&Rect { x: 0, y: 0, w: 3840, h: 2160 }), 0.26);
    }

    #[test]
    fn points_land_inside_the_window() {
        let r = Rect { x: 100, y: 50, w: 800, h: 600 };
        assert_eq!(to_screen(&r, 500.0, 500.0), (500, 350));
        assert_eq!(to_screen(&r, 0.0, 0.0), (100, 50));
        assert_eq!(to_screen(&r, 5000.0, -3.0), (899, 50), "a wild answer stays on the window");
    }

    #[test]
    fn base64_matches_the_standard() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foo"), "Zm9v");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
        assert_eq!(base64(&[0xff, 0xfe, 0x00]), "//4A");
    }
}
