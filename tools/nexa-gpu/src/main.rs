//! nexa-gpu: the graphics cards, for Nexa Pulse.
//!
//!   nexa-gpu status            one reading, as JSON (samples for 0.5 s)
//!   nexa-gpu watch [MS]        a JSON line every MS milliseconds (1000)
//!
//! Everything comes from the kernel: /sys/class/drm (the cards and their
//! drivers), the card's hwmon (temperature, fan, power), the driver's own
//! files where it has them (amdgpu: how busy, video memory, clock; i915/xe:
//! clock), and /proc/<pid>/fdinfo (DRM's per-app counters: time on each
//! engine, memory), for the apps this user may look at. Each driver offers
//! different things: what one doesn't is left out (null), never guessed.
//! nouveau, for one, reports temperature, fan and power but not how busy
//! the card is.

mod gpu;

use std::time::Duration;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let roots = gpu::Roots::from_env();
    match args.first().map(String::as_str) {
        Some("status") => {
            let mut s = gpu::Sampler::new(roots);
            s.sample();
            std::thread::sleep(Duration::from_millis(500));
            println!("{}", s.sample());
        }
        Some("watch") => {
            let ms = args.get(1).and_then(|a| a.parse().ok()).unwrap_or(1000u64).clamp(200, 60_000);
            let mut s = gpu::Sampler::new(roots);
            s.sample();
            loop {
                std::thread::sleep(Duration::from_millis(ms));
                use std::io::Write;
                let line = s.sample().to_string();
                let mut out = std::io::stdout().lock();
                if writeln!(out, "{line}").and_then(|_| out.flush()).is_err() {
                    return; // the reader (Pulse) went away
                }
            }
        }
        _ => {
            eprintln!("usage: nexa-gpu status | nexa-gpu watch [MS]");
            std::process::exit(2);
        }
    }
}
