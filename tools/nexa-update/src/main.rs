//! nexa-update: NexaOS updates itself from signed releases.
//!
//!   nexa-update check     is there a newer NexaOS? (JSON; any user)
//!   nexa-update install   download, verify and set it to start next (root)
//!   nexa-update confirm   the update reached the desktop: keep it
//!   nexa-update status    what's running and what's waiting (JSON)
//!   nexa-update release   write a release's manifest (the build server)
//!   nexa-update layers PERSIST IMAGE LOWER   (the initramfs)
//!
//! A release is three files: manifest.json, its signature
//! (manifest.json.sig, `ssh-keygen -Y sign -n nexaos-update`) and the ISO,
//! xz-compressed. The manifest is checked against the public key built into
//! this system before anything it names is downloaded, and it pins the size
//! and SHA-256 of what follows. The ISO is saved on the saved-files
//! partition; the boot menu starts NexaOS from inside it, and goes back to
//! the one before if it doesn't reach the desktop twice
//! (scripts/build-iso.sh, docs/UPDATES.md).

mod grubenv;
mod layers;

use grubenv::Env;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::{Read, Write};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::io::AsRawFd;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const IDENTITY: &str = "nexaos-update";
const SPARE: u64 = 256 * 1024 * 1024;

/// Where things are. The overrides are for tests: the broker starts its
/// worker with an empty environment, so nothing a user sets reaches root.
struct Places {
    url: String,
    keys: PathBuf,
    build: PathBuf,
    persist: PathBuf,
    medium: PathBuf,
    run: PathBuf,
    cmdline: PathBuf,
    efi: PathBuf,
    /// Whose releases this system takes: "pc" or "phone".
    device: &'static str,
    installed: PathBuf,
    reinstall: PathBuf,
}

/// Where the newest release's description is. GitHub's "latest" is the PC's;
/// the phone's is kept in a release of its own, named "phone".
const PC_URL: &str = "https://github.com/B-less/NexaOS/releases/latest/download/";
const PHONE_URL: &str = "https://github.com/B-less/NexaOS/releases/download/phone/";

/// The folder with the release `tag` itself, next to that of its description.
fn release_url(url: &str, tag: &str) -> String {
    let there = format!("/releases/download/{tag}/");
    url.replace("/releases/latest/download/", &there).replace("/releases/download/phone/", &there)
}

impl Places {
    fn new() -> Places {
        let p = |var: &str, or: &str| PathBuf::from(std::env::var(var).unwrap_or_else(|_| or.into()));
        let phone = p("NEXA_UPDATE_PHONE", "/etc/nexa/phone").exists();
        Places {
            url: std::env::var("NEXA_UPDATE_URL").unwrap_or_else(|_| if phone { PHONE_URL } else { PC_URL }.into()),
            device: if phone { "phone" } else { "pc" },
            keys: p("NEXA_UPDATE_KEYS", "/usr/share/nexaos/update-keys/allowed_signers"),
            build: p("NEXA_UPDATE_BUILD", "/etc/nexaos-build"),
            persist: p("NEXA_UPDATE_PERSIST", "/mnt/nexa-persist"),
            medium: p("NEXA_UPDATE_MEDIUM", "/mnt/nexa-live"),
            run: p("NEXA_UPDATE_RUN", "/run/nexa-update"),
            cmdline: p("NEXA_UPDATE_CMDLINE", "/proc/cmdline"),
            efi: p("NEXA_UPDATE_EFI", "/sys/firmware/efi"),
            installed: p("NEXA_UPDATE_INSTALLED", "/lib/apk/db/installed"),
            reinstall: p("NEXA_UPDATE_REINSTALL", "/var/lib/nexa-update/reinstall"),
        }
    }

    fn dir(&self) -> PathBuf {
        self.persist.join("nexaos/updates")
    }

    fn env(&self) -> PathBuf {
        self.dir().join("grubenv")
    }

    fn cmdline_words(&self) -> Vec<String> {
        fs::read_to_string(&self.cmdline).unwrap_or_default().split_whitespace().map(String::from).collect()
    }

    /// The update this system was started from, if any.
    fn booted(&self) -> Option<String> {
        self.cmdline_words().iter().find_map(|w| w.strip_prefix("nexa.update=").filter(|n| safe(n)).map(String::from))
    }

    /// (version, build number) of the running system.
    fn running(&self) -> (String, u64) {
        let v: Value = fs::read(&self.build).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        (v["version"].as_str().unwrap_or("?").to_string(), v["build"].as_u64().unwrap_or(0))
    }
}

/// A plain file or tag name: nothing that could leave a folder or a URL.
fn safe(name: &str) -> bool {
    !name.is_empty() && name.len() < 100 && !name.starts_with('.') && !name.starts_with('-')
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}

fn mounted(path: &Path) -> bool {
    // Tests point at ordinary folders.
    if std::env::var_os("NEXA_UPDATE_PERSIST").is_some() {
        return path.is_dir();
    }
    let want = path.to_string_lossy().into_owned();
    fs::read_to_string("/proc/mounts").unwrap_or_default().lines().any(|l| l.split(' ').nth(1) == Some(&want))
}

#[derive(Debug, Clone)]
struct Manifest {
    version: String,
    build: u64,
    date: String,
    notes: String,
    tag: String,
    iso_size: u64,
    iso_sha: String,
    xz_name: String,
    xz_size: u64,
    xz_sha: String,
}

fn parse_manifest(data: &[u8], device: &str) -> Result<Manifest, String> {
    let v: Value = serde_json::from_slice(data).map_err(|_| "the release's description is damaged".to_string())?;
    if v["format"].as_u64() != Some(1) {
        return Err("this release needs a newer updater; write it with the NexaOS installer".into());
    }
    // Phones and PCs trust the same key: never start the other one's system.
    if v["for"].as_str().unwrap_or("pc") != device {
        return Err("this release is for another kind of device, so it was not used".into());
    }
    let text = |x: &Value| x.as_str().unwrap_or("").to_string();
    let sha = |x: &Value| Some(text(x)).filter(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()));
    let size = |x: &Value| x.as_u64().filter(|&n| n > 0 && n < 64 << 30);
    let m = (|| {
        Some(Manifest {
            version: text(&v["version"]),
            build: v["build"].as_u64()?,
            date: text(&v["date"]),
            notes: text(&v["notes"]).chars().take(2000).collect(),
            tag: Some(text(&v["tag"])).filter(|t| safe(t))?,
            iso_size: size(&v["iso"]["size"])?,
            iso_sha: sha(&v["iso"]["sha256"])?,
            xz_name: Some(text(&v["xz"]["name"])).filter(|t| safe(t))?,
            xz_size: size(&v["xz"]["size"])?,
            xz_sha: sha(&v["xz"]["sha256"])?,
        })
    })();
    m.ok_or_else(|| "the release's description is incomplete".into())
}

/// curl, fetching `url` into `to`; options go before the address.
fn curl(url: &str, to: &Path, options: &[&str]) -> Command {
    let mut c = Command::new("curl");
    // Only https (file:// for tests), including after redirects.
    let proto = if url.starts_with("file://") { "=file" } else { "=https" };
    c.args(["-fsSL", "--proto", proto, "--proto-redir", "=https", "--connect-timeout", "20", "--retry", "3", "-o"])
        .arg(to).args(options).arg("--").arg(url);
    c
}

/// The bytes checked are the bytes used: they go to ssh-keygen from memory.
fn verify(keys: &Path, manifest: &[u8], sig: &Path) -> Result<(), String> {
    let failed = |e: std::io::Error| format!("couldn't check the signature: {e}");
    let mut child = Command::new("ssh-keygen").args(["-Y", "verify", "-I", IDENTITY, "-n", IDENTITY, "-f"]).arg(keys)
        .arg("-s").arg(sig).stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::null())
        .spawn().map_err(failed)?;
    let _ = child.stdin.take().map(|mut i| i.write_all(manifest));
    if child.wait().map_err(failed)?.success() {
        Ok(())
    } else {
        Err("The release isn't signed with NexaOS's update key, so it was not used.".into())
    }
}

/// The newest release's manifest, only if its signature holds.
fn latest(places: &Places) -> Result<Manifest, String> {
    if !places.keys.is_file() {
        return Err("This NexaOS was built without an update key, so it can't check for updates safely.".into());
    }
    // A folder only we can write: root's in /run, anyone else's new in /tmp.
    // SAFETY: geteuid has no preconditions.
    let base = if unsafe { libc::geteuid() } == 0 { places.run.clone() } else { std::env::temp_dir() };
    fs::create_dir_all(&base).map_err(|e| e.to_string())?;
    let tmp = base.join(format!("nexa-update-{}", std::process::id()));
    let _ = fs::remove_dir_all(&tmp);
    std::os::unix::fs::DirBuilderExt::mode(&mut fs::DirBuilder::new(), 0o700).create(&tmp).map_err(|e| e.to_string())?;
    let result = (|| {
        let (manifest, sig) = (tmp.join("manifest.json"), tmp.join("manifest.json.sig"));
        for file in [&manifest, &sig] {
            let name = file.file_name().unwrap().to_string_lossy().into_owned();
            let out = curl(&format!("{}{name}", places.url), file, &["--max-time", "60"])
                .stderr(Stdio::piped()).output().map_err(|e| format!("couldn't run curl: {e}"))?;
            if !out.status.success() {
                let why = String::from_utf8_lossy(&out.stderr);
                return Err(if why.contains("404") || why.contains("Couldn't open file") {
                    "No updates have been published yet.".into()
                } else {
                    "Couldn't reach the update server. Check the internet connection.".to_string()
                });
            }
        }
        let data = fs::read(&manifest).map_err(|e| e.to_string())?;
        verify(&places.keys, &data, &sig)?;
        parse_manifest(&data, places.device)
    })();
    let _ = fs::remove_dir_all(&tmp);
    result
}

/// Why an update can't be installed on this computer (None: it can).
fn blocked(places: &Places) -> Option<String> {
    let menu = fs::read_to_string(places.medium.join("boot/grub/grub.cfg")).unwrap_or_default();
    if menu.is_empty() {
        return Some("This system isn't running from a NexaOS disk or stick.".into());
    }
    if !menu.contains("nexa_start_update") {
        return Some("This disk was written with an older NexaOS. Write the newest one to it once with the NexaOS \
                     installer (this erases it); after that, updates keep your files.".into());
    }
    // On a BIOS computer: only through GRUB, the menu that can start an update.
    if !places.efi.is_dir() {
        if places.cmdline_words().iter().any(|w| w == "nexa.menu=isolinux") {
            return Some("This stick's start menu can't start updates on this computer. Write NexaOS to it with the \
                         NexaOS installer (this erases it); after that, updates keep your files.".into());
        }
        if !places.medium.join("boot/grub/bios.img").is_file() {
            return Some("This disk was written with an older NexaOS, which can't update itself on this computer. Write \
                         the newest one to it once with the NexaOS installer (this erases it); after that, updates keep \
                         your files.".into());
        }
    }
    if !mounted(&places.persist) || places.cmdline_words().iter().any(|w| w == "nexa.nopersist") {
        return Some("Turn on Settings > System > Keep my files on this disk first; updates are saved there.".into());
    }
    None
}

fn reinstall_list(places: &Places) -> Vec<String> {
    let installed = fs::read_to_string(&places.installed).unwrap_or_default();
    fs::read_to_string(&places.reinstall).unwrap_or_default().split_whitespace()
        .filter(|p| safe(p) && !installed.lines().any(|l| l.strip_prefix("P:") == Some(p)))
        .map(String::from).collect()
}

fn status(places: &Places) -> Value {
    let env = Env::load(&places.env());
    let booted = places.booted();
    let (version, build) = places.running();
    let waiting = env.get("nexa_state") == "new" && Some(env.get("nexa_iso")) != booted.as_deref()
        && places.dir().join(env.get("nexa_iso")).is_file();
    json!({
        "current": {"version": version, "build": build},
        "from_update": booted.is_some(),
        "waiting_for_restart": waiting,
        "rolled_back": env.get("nexa_state") == "failed",
        "reinstall": reinstall_list(places),
        "download": downloading(places),
    })
}

fn check(places: &Places) -> Value {
    let mut out = status(places);
    out["blocked"] = json!(blocked(places));
    match latest(places) {
        Ok(m) => {
            out["available"] = json!(m.build > places.running().1);
            out["latest"] = json!({"version": m.version, "build": m.build, "date": m.date, "notes": m.notes,
                                   "download": m.xz_size});
        }
        Err(e) => {
            out["available"] = json!(false);
            out["error"] = json!(e);
        }
    }
    out
}

fn progress(places: &Places, state: &str, done: u64, total: u64) {
    report(places, json!({"state": state, "done": done, "total": total}));
}

fn report(places: &Places, what: Value) {
    let tmp = places.run.join("status.tmp");
    if fs::write(&tmp, what.to_string()).is_ok() {
        let _ = fs::set_permissions(&tmp, fs::Permissions::from_mode(0o644));
        let _ = fs::rename(&tmp, places.run.join("status.json"));
    }
}

/// The download in progress (or how the last one ended), for Settings.
fn downloading(places: &Places) -> Value {
    let mut v: Value = fs::read(places.run.join("status.json")).ok()
        .and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    if v.is_object() {
        // It holds the lock while it works; a stopped one leaves it free.
        let running = fs::File::open(places.run.join("lock"))
            // SAFETY: flock on a descriptor closed right after.
            .is_ok_and(|f| unsafe { libc::flock(f.as_raw_fd(), libc::LOCK_SH | libc::LOCK_NB) } != 0);
        v["running"] = json!(running);
    }
    v
}

fn hash_file(path: &Path) -> Result<(u64, String), String> {
    let mut f = fs::File::open(path).map_err(|e| e.to_string())?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut n = 0u64;
    loop {
        let got = f.read(&mut buf).map_err(|e| format!("couldn't read back the download: {e}"))?;
        if got == 0 {
            break;
        }
        h.update(&buf[..got]);
        n += got as u64;
    }
    Ok((n, h.finalize().iter().map(|b| format!("{b:02x}")).collect()))
}

/// Run `cmd`, reporting the size of `file` as progress until it ends.
fn watch(mut cmd: Command, places: &Places, state: &str, file: &Path, total: u64) -> Result<bool, String> {
    let mut child = cmd.spawn().map_err(|e| format!("couldn't start {state}: {e}"))?;
    loop {
        if let Some(s) = child.try_wait().map_err(|e| e.to_string())? {
            return Ok(s.success());
        }
        progress(places, state, fs::metadata(file).map(|m| m.len()).unwrap_or(0), total);
        std::thread::sleep(std::time::Duration::from_millis(500));
    }
}

fn free_bytes(path: &Path) -> u64 {
    let c = std::ffi::CString::new(path.to_string_lossy().as_bytes()).unwrap_or_default();
    // SAFETY: statvfs fills the zeroed struct for a path we own.
    let mut s: libc::statvfs = unsafe { std::mem::zeroed() };
    if unsafe { libc::statvfs(c.as_ptr(), &mut s) } != 0 {
        return 0;
    }
    s.f_bavail as u64 * s.f_frsize as u64
}

/// Delete downloaded ISOs other than the ones in `keep`.
fn prune(dir: &Path, keep: &[&str]) {
    for e in fs::read_dir(dir).into_iter().flatten().flatten() {
        let n = e.file_name().to_string_lossy().into_owned();
        if (n.ends_with(".iso") || n.ends_with(".part")) && !keep.contains(&n.as_str()) {
            let _ = fs::remove_file(e.path());
        }
    }
}

fn install(places: &Places) -> Result<Value, String> {
    fs::create_dir_all(&places.run).map_err(|e| e.to_string())?;
    fs::set_permissions(&places.run, fs::Permissions::from_mode(0o755)).map_err(|e| e.to_string())?;
    let lock = fs::File::create(places.run.join("lock")).map_err(|e| e.to_string())?;
    // SAFETY: flock on a descriptor we hold until the end.
    if unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err("An update is already being downloaded.".into());
    }
    progress(places, "checking", 0, 0);
    let done = download(places);
    match &done {
        Ok(v) => report(places, json!({"state": "ready", "message": v["done"]})),
        Err(e) => report(places, json!({"state": "failed", "message": e})),
    }
    done
}

fn download(places: &Places) -> Result<Value, String> {
    if let Some(why) = blocked(places) {
        return Err(why);
    }
    let m = latest(places)?;
    if m.build <= places.running().1 {
        return Err("NexaOS is already up to date.".into());
    }
    let dir = places.dir();
    fs::create_dir_all(&dir).map_err(|e| format!("couldn't make the updates folder: {e}"))?;
    let name = format!("NexaOS-{}.iso", m.build);
    let part = dir.join(format!("NexaOS-{}.iso.xz.part", m.build));
    let unpacked = dir.join(format!("{name}.part"));
    let booted = places.booted().unwrap_or_default();
    let part_name = part.file_name().unwrap().to_string_lossy().into_owned();
    prune(&dir, &[&booted, Env::load(&places.env()).get("nexa_prev"), &part_name]);
    let have = fs::metadata(&part).map(|x| x.len()).unwrap_or(0).min(m.xz_size);
    let need = m.xz_size - have + m.iso_size + SPARE;
    let free = free_bytes(&dir);
    if free < need {
        let gb = |n: u64| n as f64 / 1e9;
        return Err(format!("Not enough room: the update needs {:.1} GB and {:.1} GB is free.", gb(need), gb(free)));
    }

    let base = release_url(&places.url, &m.tag);
    if have < m.xz_size {
        // Resumes a part already there; gives up after two silent minutes.
        let get = curl(&format!("{base}{}", m.xz_name), &part, &["-C", "-", "--speed-limit", "1", "--speed-time", "120"]);
        if !watch(get, places, "downloading", &part, m.xz_size)? {
            return Err("The download stopped. Try again: it continues where it left off.".into());
        }
    }
    progress(places, "checking", m.xz_size, m.xz_size);
    if hash_file(&part)? != (m.xz_size, m.xz_sha.clone()) {
        let _ = fs::remove_file(&part);
        return Err("The download arrived damaged and was removed. Try again.".into());
    }
    let out = fs::File::create(&unpacked).map_err(|e| e.to_string())?;
    let mut xz = Command::new("xz");
    xz.args(["-dc"]).arg(&part).stdout(out);
    if !watch(xz, places, "unpacking", &unpacked, m.iso_size)? {
        let _ = fs::remove_file(&unpacked);
        return Err("Couldn't unpack the update.".into());
    }
    progress(places, "checking", m.iso_size, m.iso_size);
    if hash_file(&unpacked)? != (m.iso_size, m.iso_sha.clone()) {
        let _ = fs::remove_file(&unpacked);
        let _ = fs::remove_file(&part);
        return Err("The unpacked update doesn't match its signature and was removed.".into());
    }
    let finish = || -> std::io::Result<()> {
        fs::File::open(&unpacked)?.sync_all()?;
        fs::rename(&unpacked, dir.join(&name))?;
        fs::remove_file(&part)
    };
    finish().map_err(|e| format!("couldn't save the update: {e}"))?;

    let mut env = Env::load(&places.env());
    env.set("nexa_iso", &name);
    env.set("nexa_prev", &booted);
    env.set("nexa_state", "new");
    env.save(&places.env())?;
    Ok(json!({"done": format!("NexaOS {} (build {}) is ready. Restart to finish.", m.version, m.build),
              "build": m.build}))
}

/// Root: the running update works; don't go back from it.
fn confirm(places: &Places) -> Result<Value, String> {
    let Some(booted) = places.booted() else { return Ok(json!({"done": "Not started from an update"})) };
    let mut env = Env::load(&places.env());
    if env.get("nexa_iso") != booted || env.get("nexa_state") == "good" {
        return Ok(json!({"done": "Nothing to confirm"}));
    }
    env.set("nexa_state", "good");
    env.save(&places.env())?;
    let prev = env.get("nexa_prev").to_string();
    prune(&places.dir(), &[&booted, &prev]);
    Ok(json!({"done": "This update is kept"}))
}

/// The desktop's call: ask the system broker (root) to confirm, waiting for
/// it to be up.
fn confirm_through_broker() -> Result<Value, String> {
    let socket = std::env::var("NEXA_BROKER_SOCKET").unwrap_or_else(|_| "/run/nexa-broker.sock".into());
    let token = fs::read_to_string("/var/lib/nexa-broker/token").unwrap_or_default();
    let request = json!({"action": "update_confirm", "args": {}, "token": token.trim()}).to_string() + "\n";
    let mut last = String::new();
    for _ in 0..30 {
        let answer = std::os::unix::net::UnixStream::connect(&socket).and_then(|mut s| {
            s.write_all(request.as_bytes())?;
            let mut text = String::new();
            s.read_to_string(&mut text)?;
            Ok(text)
        });
        match answer {
            Ok(text) => {
                let v: Value = serde_json::from_str(text.trim()).unwrap_or_default();
                if v["ok"] == true {
                    return Ok(v["result"].clone());
                }
                last = v["error"].as_str().unwrap_or("no answer").to_string();
            }
            Err(e) => last = e.to_string(),
        }
        std::thread::sleep(std::time::Duration::from_secs(2));
    }
    Err(format!("couldn't confirm the update: {last}"))
}

/// The build server's part: describe an ISO and its .xz.
fn release(args: &[String]) -> Result<Value, String> {
    let get = |k: &str| args.iter().position(|a| a == k).and_then(|i| args.get(i + 1)).cloned()
        .ok_or(format!("release needs {k}"));
    let (iso, xz) = (PathBuf::from(get("--iso")?), PathBuf::from(get("--xz")?));
    let (iso_size, iso_sha) = hash_file(&iso)?;
    let (xz_size, xz_sha) = hash_file(&xz)?;
    let device = get("--for").unwrap_or_else(|_| "pc".into());
    let v = json!({
        "format": 1,
        "for": device,
        "version": get("--version")?,
        "build": get("--build")?.parse::<u64>().map_err(|_| "--build must be a number")?,
        "date": get("--date")?,
        "tag": get("--tag")?,
        "notes": get("--notes").unwrap_or_default(),
        "iso": {"size": iso_size, "sha256": iso_sha},
        "xz": {"name": xz.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default(),
               "size": xz_size, "sha256": xz_sha},
    });
    parse_manifest(v.to_string().as_bytes(), &device)?;
    Ok(v)
}

fn main() {
    // Whatever starts us, Settings (not root) must be able to read the state.
    // SAFETY: umask only changes this process's file mode mask.
    unsafe { libc::umask(0o022) };
    let args: Vec<String> = std::env::args().skip(1).collect();
    let places = Places::new();
    // SAFETY: geteuid has no preconditions.
    let root = unsafe { libc::geteuid() } == 0;
    let result = match args.first().map(String::as_str) {
        Some("check") => Ok(check(&places)),
        Some("status") => Ok(status(&places)),
        Some("install") => install(&places),
        Some("confirm") if root || places.booted().is_none() => confirm(&places),
        Some("confirm") => confirm_through_broker(),
        Some("release") => release(&args[1..]),
        Some("layers") if args.len() == 4 => {
            match layers::open(Path::new(&args[1]), &args[2], Path::new(&args[3])) {
                Ok(dir) => {
                    println!("{}", dir.display());
                    return;
                }
                Err(e) => Err(e),
            }
        }
        _ => Err("usage: nexa-update check | install | confirm | status | release ... | layers PERSIST IMAGE LOWER".into()),
    };
    match result {
        Ok(v) => println!("{v}"),
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn each_kind_of_device_takes_only_its_own_releases() {
        let sha = "a".repeat(64);
        let m = |kind: &str| format!(
            "{{\"format\":1{kind},\"version\":\"3.2.0\",\"build\":7,\"tag\":\"t\",\"iso\":{{\"size\":5,\"sha256\":\"{sha}\"}},\
             \"xz\":{{\"name\":\"a.xz\",\"size\":3,\"sha256\":\"{sha}\"}}}}");
        let ok = |kind: &str, device: &str| parse_manifest(m(kind).as_bytes(), device).is_ok();
        assert!(ok("", "pc") && ok(",\"for\":\"pc\"", "pc") && ok(",\"for\":\"phone\"", "phone"));
        assert!(!ok("", "phone") && !ok(",\"for\":\"pc\"", "phone") && !ok(",\"for\":\"phone\"", "pc"));
    }

    #[test]
    fn the_download_is_in_the_release_the_description_names() {
        assert_eq!(release_url(PC_URL, "v1"), "https://github.com/B-less/NexaOS/releases/download/v1/");
        assert_eq!(release_url(PHONE_URL, "phone-v1"), "https://github.com/B-less/NexaOS/releases/download/phone-v1/");
        assert_eq!(release_url("file:///r/", "v1"), "file:///r/");
    }
}
