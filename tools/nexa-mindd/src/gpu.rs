//! Which graphics card the models run on.
//!
//! llama.cpp's Vulkan backend works on Intel, AMD and NVIDIA (Mesa's anv,
//! radv and nvk drivers). At first use we ask llama-server which devices it
//! can offload to; with at least one real GPU the model runs there
//! (llama-server's own `--fit` sizes the offload to the card's memory),
//! otherwise on the CPU. A software "GPU" (llvmpipe and friends) is never
//! used: it is the CPU again, only slower.
//!
//! If the model server ever fails to load on the GPU (a driver bug, a card
//! too old for Vulkan compute), nexa-mindd writes `gpu-failed` in its state
//! folder and uses the CPU from then on, until llama.cpp or the Vulkan
//! driver is updated (the file records what was installed when it failed).
//! `NEXA_MIND_GPU=off` (in /etc/conf.d/nexa-mind) turns the GPU off.

use crate::config::Config;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::time::{Duration, Instant};

#[derive(Clone, Debug, PartialEq, serde::Serialize)]
pub struct Device {
    /// llama.cpp's name for it, e.g. "Vulkan0" (what `--device` takes).
    pub id: String,
    pub name: String,
    pub memory_mb: u64,
}

/// Backends that are a real accelerator (not "CPU" or "BLAS").
const GPU_BACKENDS: [&str; 5] = ["Vulkan", "CUDA", "ROCm", "SYCL", "Metal"];
/// Device names of software renderers, which only pretend to be a GPU.
const SOFTWARE: [&str; 4] = ["llvmpipe", "lavapipe", "swiftshader", "softpipe"];

/// Parses `llama-server --list-devices`:
///   Available devices:
///     BLAS: OpenBLAS (0 MiB, 0 MiB free)
///     Vulkan0: Intel(R) UHD Graphics 620 (KBL GT2) (7865 MiB, 7865 MiB free)
pub fn parse(out: &str) -> Vec<Device> {
    let mut devices = Vec::new();
    for line in out.lines() {
        let line = line.trim();
        let Some((id, rest)) = line.split_once(": ") else { continue };
        if id.contains(' ') || !GPU_BACKENDS.iter().any(|b| id.starts_with(b)) {
            continue;
        }
        // The memory is the last "(... MiB, ... MiB free)" group.
        let (name, memory_mb) = match rest.rfind(" (") {
            Some(i) if rest.ends_with("free)") => {
                let mem = rest[i + 2..].split(' ').next().and_then(|n| n.parse().ok()).unwrap_or(0);
                (rest[..i].trim().to_string(), mem)
            }
            _ => (rest.trim().to_string(), 0),
        };
        let lower = name.to_lowercase();
        if SOFTWARE.iter().any(|s| lower.contains(s)) && std::env::var_os("NEXA_MIND_GPU_ALLOW_SOFTWARE").is_none() {
            continue;
        }
        devices.push(Device { id: id.to_string(), name, memory_mb });
    }
    devices
}

/// Runs `llama-server --list-devices` (initialising Vulkan takes a moment;
/// a hung driver is given 30 seconds).
fn list(llama_server: &Path) -> Vec<Device> {
    // Test hooks (scripts/test-nexa-mind-gpu.sh): a made-up device list, and
    // letting a software renderer count, for machines without a GPU.
    if let Ok(fake) = std::env::var("NEXA_MIND_GPU_FAKE_LIST") {
        return parse(&fake.replace("\\n", "\n"));
    }
    let Ok(mut child) = Command::new(llama_server)
        .arg("--list-devices")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
    else {
        return Vec::new();
    };
    let started = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) if started.elapsed() < Duration::from_secs(30) => std::thread::sleep(Duration::from_millis(50)),
            _ => {
                child.kill().ok();
                child.wait().ok();
                return Vec::new();
            }
        }
    }
    let mut out = String::new();
    if let Some(mut stdout) = child.stdout.take() {
        use std::io::Read;
        stdout.read_to_string(&mut out).ok();
    }
    parse(&out)
}

static DEVICES: OnceLock<Vec<Device>> = OnceLock::new();

/// The GPUs llama-server can use (asked once per service start).
pub fn devices(cfg: &Config) -> &'static [Device] {
    DEVICES.get_or_init(|| if enabled(cfg) { list(&cfg.llama_server) } else { Vec::new() })
}

/// Whether the GPU is allowed at all (NEXA_MIND_GPU=off turns it off).
pub fn enabled(cfg: &Config) -> bool {
    cfg.gpu
}

fn failed_marker(cfg: &Config) -> PathBuf {
    cfg.state_dir.join("gpu-failed")
}

/// What is installed: llama-server and the Vulkan pieces, by size and time.
/// An update changes it, which gives the GPU another chance.
fn fingerprint(cfg: &Config) -> String {
    let mut parts = Vec::new();
    let mut paths = vec![cfg.llama_server.clone(), PathBuf::from("/usr/lib/llama.cpp/libggml-vulkan.so")];
    if let Ok(rd) = std::fs::read_dir("/usr/share/vulkan/icd.d") {
        let mut icds: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
        icds.sort();
        paths.extend(icds);
    }
    for p in paths {
        if let Ok(md) = std::fs::metadata(&p) {
            let t = md.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs());
            parts.push(format!("{}:{}:{}", p.display(), md.len(), t));
        }
    }
    parts.join(";")
}

/// The reason the GPU was given up on, if it was (and nothing changed since).
pub fn failure(cfg: &Config) -> Option<String> {
    let text = std::fs::read_to_string(failed_marker(cfg)).ok()?;
    let (fp, reason) = text.split_once('\n').unwrap_or((text.as_str(), ""));
    if fp != fingerprint(cfg) {
        std::fs::remove_file(failed_marker(cfg)).ok();
        return None;
    }
    Some(reason.trim().to_string())
}

pub fn record_failure(cfg: &Config, reason: &str) {
    std::fs::write(failed_marker(cfg), format!("{}\n{}\n", fingerprint(cfg), reason)).ok();
}

/// The devices to load the next model on: empty means the CPU.
pub fn to_use(cfg: &Config) -> Vec<Device> {
    if !enabled(cfg) || failure(cfg).is_some() {
        return Vec::new();
    }
    devices(cfg).to_vec()
}

/// What /v1/status reports.
pub fn status(cfg: &Config) -> serde_json::Value {
    let failed = failure(cfg);
    let found: Vec<Device> = DEVICES.get().cloned().unwrap_or_default();
    let using = if !enabled(cfg) || failed.is_some() || found.is_empty() { "cpu" } else { "gpu" };
    serde_json::json!({
        "enabled": enabled(cfg),
        "devices": found,
        "checked": DEVICES.get().is_some(),
        "failed": failed,
        "using": using,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn real_gpus_are_found_and_software_ones_skipped() {
        let out = "Available devices:\n  BLAS: OpenBLAS (0 MiB, 0 MiB free)\n  \
                   Vulkan0: Intel(R) UHD Graphics 620 (KBL GT2) (7865 MiB, 7800 MiB free)\n  \
                   Vulkan1: NVIDIA GeForce GTX 1650 (NVK TU117) (4096 MiB, 4000 MiB free)\n  \
                   Vulkan2: llvmpipe (LLVM 22.1.3, 256 bits) (16087 MiB, 15394 MiB free)\n";
        let d = parse(out);
        assert_eq!(d.len(), 2, "{d:?}");
        assert_eq!(d[0], Device { id: "Vulkan0".into(), name: "Intel(R) UHD Graphics 620 (KBL GT2)".into(), memory_mb: 7865 });
        assert_eq!(d[1].id, "Vulkan1");
        assert_eq!(d[1].memory_mb, 4096);
    }

    #[test]
    fn no_gpu_means_no_devices() {
        assert!(parse("Available devices:\n  BLAS: OpenBLAS (0 MiB, 0 MiB free)\n").is_empty());
        assert!(parse("").is_empty());
        assert!(parse("load_backend: loaded CPU backend from /usr/lib/llama.cpp/libggml-cpu-haswell.so\n").is_empty());
    }

    #[test]
    fn a_failure_sticks_until_something_is_updated() {
        let dir = std::env::temp_dir().join(format!("nexa-gpu-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let mut cfg = Config::from_env();
        cfg.state_dir = dir.clone();
        cfg.llama_server = dir.join("llama-server");
        std::fs::write(&cfg.llama_server, b"v1").unwrap();
        assert!(failure(&cfg).is_none());
        record_failure(&cfg, "vk::DeviceLostError");
        assert_eq!(failure(&cfg).as_deref(), Some("vk::DeviceLostError"));
        assert!(to_use(&cfg).is_empty(), "a failed GPU is not used again");
        std::fs::write(&cfg.llama_server, b"version two").unwrap(); // an update
        assert!(failure(&cfg).is_none(), "an update gives the GPU another chance");
        std::fs::remove_dir_all(&dir).ok();
    }
}
