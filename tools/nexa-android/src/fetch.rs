//! Downloading an image that takes an hour on a slow line: it goes on where
//! it stopped, says how far it is, can be cancelled, and is only used when it
//! is exactly the file the list describes.

use crate::err;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::Read;
use std::os::fd::AsRawFd;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

pub struct Image {
    pub url: String,
    pub sha: String,
    /// 0: the list doesn't say.
    pub size: u64,
    pub datetime: u64,
    pub version: String,
}

/// The one thing going on; others wait for its lock.
pub struct Job {
    run: PathBuf,
    _lock: fs::File,
}

fn lock(f: &fs::File, how: i32) -> bool {
    // SAFETY: flock on a descriptor we own.
    unsafe { libc::flock(f.as_raw_fd(), how | libc::LOCK_NB) == 0 }
}

impl Job {
    pub fn begin(run: &Path) -> Result<Job, String> {
        fs::create_dir_all(run).map_err(|e| e.to_string())?;
        fs::set_permissions(run, fs::Permissions::from_mode(0o755)).map_err(|e| e.to_string())?;
        let f = fs::File::create(run.join("lock")).map_err(|e| e.to_string())?;
        if !lock(&f, libc::LOCK_EX) {
            return Err("Android is already being downloaded.".into());
        }
        let _ = fs::remove_file(run.join("cancel"));
        let job = Job { run: run.into(), _lock: f };
        job.report(json!({"state": "looking"}));
        Ok(job)
    }

    pub fn report(&self, v: Value) {
        let _ = crate::write_json(&self.run.join("status.json"), &v);
    }

    /// How the last one is going, or went. "running" is whether it is alive.
    pub fn last(run: &Path) -> Value {
        let mut v: Value = fs::read(run.join("status.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        if v.is_object() {
            v["running"] = json!(fs::File::open(run.join("lock")).is_ok_and(|f| !lock(&f, libc::LOCK_SH)));
        }
        v
    }

    pub fn cancel(run: &Path) -> Result<Value, String> {
        if Job::last(run)["running"] == true {
            fs::write(run.join("cancel"), "").map_err(|e| e.to_string())?;
        }
        Ok(json!({"done": "Stopped"}))
    }

    pub fn cancelled(&self) -> bool {
        self.run.join("cancel").exists()
    }

    /// Run `cmd` until it ends, or it is cancelled; `tell` about it meanwhile.
    fn watch(&self, mut cmd: Command, tell: impl Fn()) -> Result<bool, String> {
        let mut child = cmd.spawn().map_err(|e| err("couldn't start the download", e))?;
        loop {
            if let Some(s) = child.try_wait().map_err(|e| e.to_string())? {
                return Ok(s.success());
            }
            if self.cancelled() {
                let _ = child.kill();
                let _ = child.wait();
                return Err("Stopped. What was downloaded is kept.".into());
            }
            tell();
            std::thread::sleep(Duration::from_millis(500));
        }
    }
}

pub fn free_bytes(path: &Path) -> u64 {
    let c = std::ffi::CString::new(path.to_string_lossy().as_bytes()).unwrap_or_default();
    // SAFETY: statvfs fills the zeroed struct.
    let mut s: libc::statvfs = unsafe { std::mem::zeroed() };
    if unsafe { libc::statvfs(c.as_ptr(), &mut s) } != 0 {
        return 0;
    }
    s.f_bavail as u64 * s.f_frsize as u64
}

fn curl(url: &str) -> Result<Command, String> {
    // Plain HTTP only from this computer itself, for the tests.
    let local = url.starts_with("http://127.0.0.1:");
    if !url.starts_with("https://") && !local {
        return Err("Waydroid's list points somewhere that isn't secure, so nothing was downloaded.".into());
    }
    let mut c = Command::new("curl");
    c.args(["-fsSL", "--proto", if local { "=http" } else { "=https" }, "--proto-redir", if local { "=http" } else { "=https" },
            "--connect-timeout", "20", "--retry", "3"]).stdin(Stdio::null());
    Ok(c)
}

pub fn get(url: &str) -> Result<Vec<u8>, String> {
    let out = curl(url)?.args(["--max-time", "60", "--max-filesize", "4000000", "--", url]).output().map_err(|e| err("couldn't start curl", e))?;
    if out.status.success() { Ok(out.stdout) } else { Err("Can't reach Waydroid's server. Check the internet connection, then try again.".into()) }
}

fn size(path: &Path) -> u64 {
    fs::metadata(path).map(|m| m.len()).unwrap_or(0)
}

fn sha_of(path: &Path) -> Result<String, String> {
    let mut f = fs::File::open(path).map_err(|e| e.to_string())?;
    let (mut h, mut buf) = (Sha256::new(), vec![0u8; 1 << 20]);
    loop {
        match f.read(&mut buf).map_err(|e| err("couldn't read the download back", e))? {
            0 => break,
            n => h.update(&buf[..n]),
        }
    }
    Ok(h.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

/// Download `img` to `zip`, continuing one that is partly there.
pub fn image(job: &Job, img: &Image, zip: &Path, before: u64, total: u64) -> Result<(), String> {
    if img.size == 0 || size(zip) < img.size {
        let mut c = curl(&img.url)?;
        c.args(["-C", "-", "--speed-limit", "1", "--speed-time", "120", "-o"]).arg(zip).args(["--", &img.url]);
        let tell = || job.report(json!({"state": "downloading", "done": before + size(zip), "total": total}));
        if !job.watch(c, tell)? {
            return Err("The download stopped. Try again: it continues where it left off.".into());
        }
    }
    job.report(json!({"state": "checking"}));
    if sha_of(zip)? != img.sha {
        let _ = fs::remove_file(zip);
        return Err("The download arrived damaged and was removed. Try again.".into());
    }
    Ok(())
}

/// The length of `name` in `unzip -l`'s output.
fn listed(text: &str, name: &str) -> u64 {
    text.lines().filter(|l| l.trim_end().ends_with(name)).filter_map(|l| l.split_whitespace().next()?.parse().ok()).next().unwrap_or(0)
}

/// `name` out of `zip`, into `dir`; the image that is there is only replaced
/// by a whole one.
pub fn unpack(job: &Job, zip: &Path, name: &str, dir: &Path) -> Result<(), String> {
    let part = dir.join(format!("{name}.part"));
    let list = Command::new("unzip").arg("-l").arg(zip).output().map_err(|e| err("couldn't start unzip", e))?;
    let total = listed(&String::from_utf8_lossy(&list.stdout), name);
    if total == 0 {
        return Err("The download isn't an Android system.".into());
    }
    if free_bytes(dir) + size(&part) < total {
        return Err("Not enough room to unpack Android.".into());
    }
    let out = fs::File::create(&part).map_err(|e| err("couldn't unpack Android", e))?;
    let mut c = Command::new("unzip");
    // To its output: the names inside a zip never become paths here.
    c.args(["-p"]).arg(zip).arg(name).stdin(Stdio::null()).stdout(out).stderr(Stdio::null());
    let ok = job.watch(c, || job.report(json!({"state": "unpacking", "done": size(&part), "total": total})))
        .inspect_err(|_| drop(fs::remove_file(&part)))?;
    if !ok || size(&part) != total {
        let _ = fs::remove_file(&part);
        return Err("Couldn't unpack Android.".into());
    }
    fs::File::open(&part).and_then(|f| f.sync_all()).and_then(|_| fs::rename(&part, dir.join(name))).map_err(|e| err("couldn't save Android", e))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_secure_addresses() {
        assert!(curl("https://a/b").is_ok());
        for bad in ["http://a/b", "ftp://a", "file:///etc/shadow", "", "-o/etc/passwd", "http://127.0.0.1.evil/x"] {
            assert!(curl(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn the_size_inside_a_zip() {
        let l = "Archive:  a.zip\n  Length      Date    Time    Name\n---------  ---------- -----   ----\n  1990000  2026-09-27 04:53   system.img\n---------                     -------\n  1990000                     1 file\n";
        assert_eq!(listed(l, "system.img"), 1_990_000);
        assert_eq!(listed(l, "vendor.img"), 0);
    }

    #[test]
    fn one_job_at_a_time() {
        let d = std::env::temp_dir().join(format!("nexa-android-{}", std::process::id()));
        let a = Job::begin(&d).unwrap();
        assert!(Job::begin(&d).is_err());
        assert_eq!(Job::last(&d)["running"], true);
        Job::cancel(&d).unwrap();
        assert!(a.cancelled());
        drop(a);
        assert_eq!(Job::last(&d)["running"], false);
        assert!(!Job::begin(&d).unwrap().cancelled(), "a new one starts fresh");
        fs::remove_dir_all(&d).unwrap();
    }
}
