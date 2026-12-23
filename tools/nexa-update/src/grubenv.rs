//! GRUB's environment block, the one thing the boot menu (scripts/build-iso.sh)
//! and the running system both write: which update to start, the one before
//! it, and how the last tries went. Exactly 1024 bytes, as grub-editenv makes
//! it, so GRUB can rewrite it in place.
//!
//!   nexa_iso    the update to start ("" none: what's on the boot medium)
//!   nexa_prev   what to go back to if it doesn't start ("" the boot medium)
//!   nexa_state  new -> try1 -> try2 -> failed (GRUB, one step each start),
//!               or good (the running system, once the desktop is up)

use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::Path;

const HEADER: &str = "# GRUB Environment Block\n";
const SIZE: usize = 1024;

#[derive(Debug, Default, PartialEq, Clone)]
pub struct Env(pub BTreeMap<String, String>);

impl Env {
    pub fn get(&self, key: &str) -> &str {
        self.0.get(key).map(String::as_str).unwrap_or("")
    }

    pub fn set(&mut self, key: &str, value: &str) {
        self.0.insert(key.into(), value.into());
    }

    pub fn parse(text: &str) -> Env {
        let mut env = Env::default();
        for line in text.lines().filter(|l| !l.starts_with('#')) {
            if let Some((k, v)) = line.split_once('=') {
                env.set(k, v);
            }
        }
        env
    }

    pub fn render(&self) -> Result<Vec<u8>, String> {
        let mut out = HEADER.to_string();
        for (k, v) in &self.0 {
            // Only what GRUB reads back unchanged: names and file names.
            let plain = |s: &str| s.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b));
            if !plain(k) || !plain(v) {
                return Err(format!("can't keep '{k}={v}' in the boot settings"));
            }
            out.push_str(&format!("{k}={v}\n"));
        }
        if out.len() > SIZE {
            return Err("the boot settings don't fit".into());
        }
        let mut bytes = out.into_bytes();
        bytes.resize(SIZE, b'#');
        Ok(bytes)
    }

    pub fn load(path: &Path) -> Env {
        fs::read(path).map(|b| Env::parse(&String::from_utf8_lossy(&b))).unwrap_or_default()
    }

    /// Replaced in one step: a power cut leaves the old one or the new one.
    pub fn save(&self, path: &Path) -> Result<(), String> {
        let tmp = path.with_extension("tmp");
        let write = || -> std::io::Result<()> {
            let mut f = fs::File::create(&tmp)?;
            f.write_all(&self.render().map_err(std::io::Error::other)?)?;
            f.sync_all()?;
            fs::rename(&tmp, path)?;
            fs::File::open(path.parent().unwrap_or(Path::new(".")))?.sync_all()
        };
        write().map_err(|e| format!("couldn't save the boot settings: {e}"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trip_is_a_grub_block() {
        let mut e = Env::default();
        e.set("nexa_iso", "NexaOS-42.iso");
        e.set("nexa_prev", "");
        e.set("nexa_state", "new");
        let b = e.render().unwrap();
        assert_eq!(b.len(), 1024);
        assert!(b.starts_with(b"# GRUB Environment Block\n") && b.ends_with(b"###"));
        assert_eq!(Env::parse(std::str::from_utf8(&b).unwrap()), e);
        e.set("nexa_iso", "a b;reboot");
        assert!(e.render().is_err(), "nothing GRUB could read as more than a name");
    }
}
