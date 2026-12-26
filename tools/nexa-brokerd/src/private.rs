//! A phone's encrypted partition (power/nexa-open-private): the PIN that
//! opens the phone also opens its files when it starts, so a new PIN has to
//! become one of the partition's keys. It is added with the key the open
//! partition is already running on, which only root can read, so the old PIN
//! isn't needed here; and the old one stays until the new one is in place
//! everywhere, so a phone that loses power halfway still opens.

use serde_json::Value;
use std::fs;
use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const NAME: &str = "nexa-private";
const MAPPER: &str = "/dev/mapper/nexa-private";
/// A new phone's key, before it has a PIN.
const OPEN_KEY: &str = "/mnt/nexa-persist/nexaos/open.key";
const SLOTS: u32 = 8;

fn partition(sys: &Path) -> Option<PathBuf> {
    fs::read_dir(sys.join("class/block")).ok()?.flatten().find_map(|e| {
        let u = fs::read_to_string(e.path().join("uevent")).ok()?;
        u.lines().any(|l| l == "PARTNAME=nexa-private").then(|| Path::new("/dev").join(e.file_name()))
    })
}

/// The partition, on a phone that runs from one.
fn in_use() -> Option<PathBuf> {
    Path::new(MAPPER).exists().then(|| partition(Path::new("/sys"))).flatten()
}

/// What changing the PIN writes to (the worker's sandbox).
pub fn paths() -> Vec<&'static str> {
    let Some(dev) = in_use() else { return vec![] };
    let dev: &'static str = Box::leak(dev.to_string_lossy().into_owned().into_boxed_str());
    vec![dev, "/dev/mapper/control", "/dev/random", "/dev/urandom", "/run", "/mnt/nexa-persist/nexaos"]
}

fn run(prog: &str, args: &[&str]) -> Result<String, String> {
    let out = Command::new(prog).args(args).env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin").stdin(Stdio::null()).output()
        .map_err(|e| format!("couldn't run {prog}: {e}"))?;
    if out.status.success() {
        return Ok(String::from_utf8_lossy(&out.stdout).into_owned());
    }
    Err(format!("{prog}: {}", String::from_utf8_lossy(&out.stderr).trim().lines().last().unwrap_or("failed")))
}

/// The key in `dmsetup table --showkeys`: "0 N crypt CIPHER KEY ...".
fn key_in(table: &str) -> Option<Vec<u8>> {
    let f: Vec<&str> = table.split_whitespace().collect();
    let hex = (f.len() > 5 && f[2] == "crypt").then(|| f[4])?;
    if hex.len() < 32 || hex.len() % 2 != 0 || !hex.is_ascii() {
        return None;
    }
    (0..hex.len()).step_by(2).map(|i| u8::from_str_radix(&hex[i..i + 2], 16).ok()).collect()
}

fn slots_in(dump: &str) -> Option<Vec<u32>> {
    let v: Value = serde_json::from_str(dump).ok()?;
    v["keyslots"].as_object()?.keys().map(|k| k.parse().ok()).collect()
}

/// Files that are gone, whatever happens: they hold keys. /run is memory.
struct Secrets(PathBuf);

impl Secrets {
    fn new() -> Result<Self, String> {
        let dir = PathBuf::from(format!("/run/nexa-private-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::DirBuilder::new().mode(0o700).create(&dir).map_err(|e| format!("couldn't prepare the new PIN: {e}"))?;
        Ok(Secrets(dir))
    }
    fn file(&self, name: &str, what: &[u8]) -> Result<String, String> {
        let p = self.0.join(name);
        fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&p).and_then(|mut f| f.write_all(what))
            .map_err(|e| format!("couldn't prepare the new PIN: {e}"))?;
        Ok(p.to_string_lossy().into_owned())
    }
}

impl Drop for Secrets {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// `set` changes the account's password; on an encrypted phone the partition's
/// key changes with it, or neither does.
pub fn change(pin: &str, set: impl FnOnce() -> Result<(), String>) -> Result<(), String> {
    let Some(dev) = in_use() else { return set() };
    let dev = dev.to_string_lossy().into_owned();
    let table = run("dmsetup", &["table", "--showkeys", NAME])?;
    let key = key_in(&table).ok_or("this phone's encryption can't be changed while it runs; nothing was changed")?;
    let old = slots_in(&run("cryptsetup", &["luksDump", "--dump-json-metadata", &dev])?).ok_or("couldn't read the encryption's settings")?;
    let slot = (0..SLOTS).find(|n| !old.contains(n)).ok_or("the encryption has no room for another PIN")?.to_string();
    let secrets = Secrets::new()?;
    let (key, new) = (secrets.file("key", &key)?, secrets.file("pin", pin.as_bytes())?);
    // As much work as this phone does in a second, to slow down guessing.
    run("cryptsetup", &["luksAddKey", "-q", "--volume-key-file", &key, "--new-key-slot", &slot, "--pbkdf", "argon2id",
                        "--pbkdf-memory", "262144", "--iter-time", "1000", &dev, &new])?;
    if let Err(e) = set() {
        let _ = run("cryptsetup", &["luksKillSlot", "-q", &dev, &slot]);
        return Err(e);
    }
    let mut left = None;
    for s in old {
        if let Err(e) = run("cryptsetup", &["luksKillSlot", "-q", &dev, &s.to_string()]) {
            left = Some(e);
        }
    }
    if let Ok(m) = fs::metadata(OPEN_KEY) {
        let _ = fs::OpenOptions::new().write(true).open(OPEN_KEY).and_then(|mut f| {
            f.write_all(&vec![0; m.len() as usize])?;
            f.sync_all()
        });
        fs::remove_file(OPEN_KEY).map_err(|e| format!("the PIN is set, but the phone still starts without it: {e}"))?;
        // SAFETY: no arguments; waits until it is on the disk.
        unsafe { libc::sync() };
    }
    left.map_or(Ok(()), |e| Err(format!("the PIN is set, but the old one still opens the files: {e}")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_what_the_tools_say() {
        let hex = "00ff".repeat(32);
        assert_eq!(key_in(&format!("0 20926464 crypt aes-xts-plain64 {hex} 0 254:4 32768 1 allow_discards\n")).unwrap().len(), 64);
        // The kernel's keyring has it: nothing to work with.
        assert!(key_in("0 20926464 crypt aes-xts-plain64 :64:logon:cryptsetup:abc 0 254:4 32768").is_none());
        assert!(key_in("0 100 linear 8:1 0").is_none());
        assert!(key_in("").is_none());
        assert_eq!(slots_in(r#"{"keyslots": {"0": {}, "3": {}}, "tokens": {}}"#).unwrap(), vec![0, 3]);
        assert!(slots_in("no").is_none());
    }

    #[test]
    fn finds_the_partition() {
        let d = std::env::temp_dir().join(format!("nexa-broker-private-{}", std::process::id()));
        for (n, name) in [("vda3", "nexa-saved"), ("vda4", "nexa-private")] {
            fs::create_dir_all(d.join("class/block").join(n)).unwrap();
            fs::write(d.join("class/block").join(n).join("uevent"), format!("DEVTYPE=partition\nPARTNAME={name}\n")).unwrap();
        }
        assert_eq!(partition(&d).unwrap(), Path::new("/dev/vda4"));
        fs::remove_dir_all(d.join("class/block/vda4")).unwrap();
        assert!(partition(&d).is_none());
        fs::remove_dir_all(&d).unwrap();
    }
}
