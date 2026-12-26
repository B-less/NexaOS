//! nexa-android: Android in NexaOS, through Waydroid (docs/ANDROID_APPS_PLAN.md).
//!
//!   nexa-android status            what there is, and how a download is going
//!   nexa-android install google|plain    (root) download Android and set it up
//!   nexa-android cancel            (root) stop the download; what came is kept
//!   nexa-android start | stop      (root) Waydroid's container service
//!   nexa-android remove UID        (root) Android and everything in it, for that person
//!
//! The root commands are asked for through nexa-brokerd. Every command prints
//! one line of JSON.
//!
//! Android isn't part of NexaOS: Google's apps may not be handed on, and it is
//! bigger than all of NexaOS. It comes from Waydroid's own lists, over HTTPS,
//! and each file must have the SHA-256 the list gives. Its images are kept in
//! /home/.nexa-android, on the disk's own partition, so that a new NexaOS
//! finds them again; what the apps in it save is in the person's own
//! ~/.local/share/waydroid.

mod fetch;
mod home;

use fetch::{Image, Job};
use serde_json::{json, Value};
use std::fs;
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const CHANNELS: &str = "https://ota.waydro.id";
/// Where Waydroid looks for images that are already there.
const EXTRA: &str = "/etc/waydroid-extra/images";
/// Room for Android's own first start and an app or two.
const SPARE: u64 = 1 << 30;

pub struct Places {
    /// Android itself; survives updates of NexaOS.
    pub keep: PathBuf,
    /// Progress and the lock.
    pub run: PathBuf,
    pub waydroid: PathBuf,
    extra: PathBuf,
    channels: String,
}

impl Places {
    fn real() -> Self {
        // Only root may point it elsewhere (the tests do).
        // SAFETY: geteuid can't fail.
        let var = |k: &str, d: &str| std::env::var(k).ok().filter(|_| unsafe { libc::geteuid() } == 0).unwrap_or_else(|| d.into());
        Places {
            keep: var("NEXA_ANDROID_KEEP", "/home/.nexa-android").into(),
            run: var("NEXA_ANDROID_RUN", "/run/nexa-android").into(),
            waydroid: var("NEXA_ANDROID_WAYDROID", "/var/lib/waydroid").into(),
            extra: var("NEXA_ANDROID_EXTRA", EXTRA).into(),
            channels: var("NEXA_ANDROID_CHANNELS", CHANNELS),
        }
    }

    fn images(&self) -> PathBuf {
        self.keep.join("images")
    }

    /// What is installed: written last, so half an installation isn't one.
    fn installed(&self) -> Option<Value> {
        let v: Value = serde_json::from_slice(&fs::read(self.keep.join("installed.json")).ok()?).ok()?;
        (v.is_object() && ["system.img", "vendor.img"].iter().all(|f| self.images().join(f).is_file())).then_some(v)
    }
}

fn arch() -> &'static str {
    if cfg!(target_arch = "aarch64") { "arm64" } else { "x86_64" }
}

pub fn err(what: &str, e: impl std::fmt::Display) -> String {
    format!("{what}: {e}")
}

fn write_json(path: &Path, v: &Value) -> Result<(), String> {
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, v.to_string()).map_err(|e| err("couldn't save", e))?;
    fs::set_permissions(&tmp, fs::Permissions::from_mode(0o644)).map_err(|e| err("couldn't save", e))?;
    fs::rename(&tmp, path).map_err(|e| err("couldn't save", e))
}

fn quiet(prog: &str, args: &[&str]) -> bool {
    Command::new(prog).args(args).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status().is_ok_and(|s| s.success())
}

// ---- status --------------------------------------------------------------

/// Why this computer can't run Android at all, if it can't.
fn unable(filesystems: &str, has_waydroid: bool) -> Option<&'static str> {
    if !filesystems.lines().any(|l| l.trim_start_matches("nodev").trim() == "binder") {
        return Some("This NexaOS's kernel can't run Android yet.");
    }
    (!has_waydroid).then_some("Android support isn't part of this NexaOS.")
}

/// Is Android itself up? Its service alone, waiting for someone to open it,
/// isn't Android. Anyone may ask, so this only looks at the list of programs.
fn running(proc: &Path) -> bool {
    fs::read_dir(proc).into_iter().flatten().flatten()
        .filter(|e| e.file_name().to_string_lossy().bytes().all(|b| b.is_ascii_digit()))
        .filter_map(|e| fs::read(e.path().join("cmdline")).ok())
        .any(|c| {
            let args: Vec<&[u8]> = c.split(|b| *b == 0).collect();
            args[0].ends_with(b"lxc-start") && args.contains(&b"waydroid".as_slice())
        })
}

fn status(p: &Places) -> Value {
    let installed = p.installed();
    let size: u64 = ["system.img", "vendor.img"].iter().filter_map(|f| fs::metadata(p.images().join(f)).ok()).map(|m| m.len()).sum();
    let mut v = json!({
        "installed": installed.is_some(),
        "google": installed.as_ref().is_some_and(|i| i["google"] == true),
        "version": installed.as_ref().map_or(Value::Null, |i| i["version"].clone()),
        "running": running(Path::new("/proc")),
        "size": size,
        "free": fetch::free_bytes(Path::new("/home")),
    });
    if let Some(why) = unable(&fs::read_to_string("/proc/filesystems").unwrap_or_default(), Path::new("/usr/bin/waydroid").exists()) {
        v["unable"] = json!(why);
    }
    let work = Job::last(&p.run);
    if work.is_object() {
        v["work"] = work;
    }
    v
}

// ---- install -------------------------------------------------------------

/// The newest entry of one of Waydroid's lists.
fn newest(list: &[u8]) -> Result<Image, String> {
    let v: Value = serde_json::from_slice(list).map_err(|_| "Waydroid's list of Android versions can't be read.".to_string())?;
    let num = |v: &Value| v.as_u64().or_else(|| v.as_str().and_then(|s| s.parse().ok())).unwrap_or(0);
    let e = v["response"].as_array().and_then(|a| a.iter().max_by_key(|e| num(&e["datetime"])))
        .ok_or("Waydroid's list has no Android for this device.")?;
    let (url, sha) = (e["url"].as_str().unwrap_or(""), e["id"].as_str().unwrap_or("").to_ascii_lowercase());
    if sha.len() != 64 || !sha.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("Waydroid's list has no checksum for this Android, so it isn't downloaded.".into());
    }
    Ok(Image { url: url.into(), sha, size: num(&e["size"]), datetime: num(&e["datetime"]), version: e["version"].as_str().unwrap_or("").into() })
}

/// Bytes still needed to install: the zips, and the images in them, which are
/// 2.2 (system) and 2.9 (vendor) times as big. A zip goes once its image is out.
fn needed(system: u64, vendor: u64, have: u64) -> u64 {
    (system * 7 / 2 + vendor * 3 + SPARE).saturating_sub(have)
}

fn install(p: &Places, google: bool) -> Result<Value, String> {
    let job = Job::begin(&p.run)?;
    let done = download(p, google, &job);
    match &done {
        Ok(_) => job.report(json!({"state": "ready"})),
        Err(e) if job.cancelled() => job.report(json!({"state": "cancelled", "message": e})),
        Err(e) => job.report(json!({"state": "failed", "message": e})),
    }
    done
}

fn download(p: &Places, google: bool, job: &Job) -> Result<Value, String> {
    if p.installed().is_some_and(|i| i["google"] == google) {
        return Ok(json!({"done": "Android is already here"}));
    }
    if p.installed().is_some() {
        return Err("Remove the Android that is here first: they can't be mixed.".into());
    }
    let kind = if google { "GAPPS" } else { "VANILLA" };
    let list = |path: String| fetch::get(&format!("{}/{path}.json", p.channels)).and_then(|b| newest(&b));
    let system = list(format!("system/lineage/waydroid_{}/{kind}", arch()))?;
    let vendor = list(format!("vendor/waydroid_{}/MAINLINE", arch()))?;

    let (dir, images) = (p.keep.join("download"), p.images());
    for d in [&p.keep, &dir, &images] {
        fs::create_dir_all(d).map_err(|e| err("couldn't make Android's folder", e))?;
    }
    fs::set_permissions(&p.keep, fs::Permissions::from_mode(0o755)).map_err(|e| e.to_string())?;
    // Parts of another version, or of the other kind.
    let parts = [&system, &vendor].map(|i| format!("{}.zip.part", &i.sha[..16]));
    for e in fs::read_dir(&dir).into_iter().flatten().flatten() {
        if !parts.iter().any(|n| e.file_name() == n.as_str()) {
            let _ = fs::remove_file(e.path());
        }
    }
    let have: u64 = parts.iter().filter_map(|n| fs::metadata(dir.join(n)).ok()).map(|m| m.len()).sum();
    let (need, free) = (needed(system.size, vendor.size, have), fetch::free_bytes(&p.keep));
    if free < need {
        let gb = |n: u64| n as f64 / 1e9;
        return Err(format!("Not enough room: Android needs {:.1} GB and {:.1} GB is free.", gb(need), gb(free)));
    }

    let total = system.size + vendor.size;
    // The small one first: a list or a server that doesn't work shows early.
    for (img, name, before, part) in [(&vendor, "vendor.img", 0, &parts[1]), (&system, "system.img", vendor.size, &parts[0])] {
        let stamp = images.join(format!("{name}.sha"));
        if fs::read_to_string(&stamp).is_ok_and(|s| s == img.sha) && images.join(name).is_file() {
            continue;  // from a try that was stopped later on
        }
        let zip = dir.join(part);
        fetch::image(job, img, &zip, before, total)?;
        fetch::unpack(job, &zip, name, &images)?;
        fs::write(&stamp, &img.sha).map_err(|e| err("couldn't save", e))?;
        let _ = fs::remove_file(&zip);
    }
    job.report(json!({"state": "setting-up"}));
    let _ = fs::remove_dir_all(&dir);
    // A new image needs Waydroid's settings made again (prepare).
    let _ = fs::remove_file(p.waydroid.join("nexa-stamp"));
    write_json(&p.keep.join("installed.json"),
               &json!({"google": google, "version": system.version, "system": system.sha, "vendor": vendor.sha, "datetime": system.datetime}))?;
    Ok(json!({"done": "Android is ready"}))
}

// ---- start, stop, remove -------------------------------------------------

/// The settings Android needs without a graphics card it knows (virtual
/// machines): it draws with the processor, under the names this Android has
/// for that. Waydroid 1.6 still asks for "swiftshader", which is gone.
fn software_props(drivers: &[String]) -> &'static [(&'static str, &'static str)] {
    // A virtual machine's card goes by its bus (virtio-pci, virtio-mmio).
    let cant = |d: &String| d == "nvidia" || d == "vgem" || d == "vkms" || d.starts_with("virtio");
    if !drivers.iter().all(cant) {
        return &[];
    }
    SOFTWARE
}

const SOFTWARE: &[(&str, &str)] = &[("ro.hardware.gralloc", "default"), ("ro.hardware.egl", "angle"), ("ro.hardware.vulkan", "pastel"),
        // Drawing every effect once in advance takes the processor minutes,
        // and Android's watchdog then takes it for stuck and starts it over.
        ("service.sf.prime_shader_cache", "0"), ("ro.hw_timeout_multiplier", "10")];

/// The kernel drivers of the graphics cards that can draw.
fn drivers() -> Vec<String> {
    fs::read_dir("/sys/class/drm").into_iter().flatten().flatten()
        .filter(|e| e.file_name().to_string_lossy().starts_with("renderD"))
        .filter_map(|e| fs::read_to_string(e.path().join("device/uevent")).ok())
        .filter_map(|t| t.lines().find_map(|l| l.strip_prefix("DRIVER=").map(String::from))).collect()
}

/// waydroid.cfg with these lines under [properties], and no others of them.
fn with_props(cfg: &str, props: &[(&str, &str)]) -> String {
    let mut out = String::new();
    let mut seen = false;
    for line in cfg.lines() {
        let key = line.split('=').next().unwrap_or("").trim();
        if SOFTWARE.iter().any(|(k, _)| *k == key) {
            continue;
        }
        out += &format!("{line}\n");
        if line.trim() == "[properties]" {
            seen = true;
            for (k, v) in props {
                out += &format!("{k} = {v}\n");
            }
        }
    }
    if !seen && !props.is_empty() {
        out += "\n[properties]\n";
        for (k, v) in props {
            out += &format!("{k} = {v}\n");
        }
    }
    out
}

/// Waydroid's settings for the installed images; made again after an update
/// of NexaOS, which starts with a fresh /var.
fn prepare(p: &Places) -> Result<(), String> {
    let kind = p.installed().ok_or("Android isn't installed.")?;
    let stamp = format!("{} {} {:?}", kind["system"], kind["vendor"], software_props(&drivers()));
    let mark = p.waydroid.join("nexa-stamp");
    if fs::read_to_string(&mark).is_ok_and(|s| s == stamp) && p.waydroid.join("waydroid.cfg").is_file() {
        return Ok(());
    }
    if fs::read_link(&p.extra).ok() != Some(p.images()) {
        fs::create_dir_all(p.extra.parent().unwrap_or(Path::new("/"))).map_err(|e| e.to_string())?;
        let _ = fs::remove_file(&p.extra);
        symlink(p.images(), &p.extra).map_err(|e| err("couldn't show Waydroid the images", e))?;
    }
    if !quiet("waydroid", &["init", "-f"]) {
        return Err("Waydroid couldn't set Android up.".into());
    }
    let cfg = p.waydroid.join("waydroid.cfg");
    let text = fs::read_to_string(&cfg).map_err(|e| err("Waydroid's settings", e))?;
    let new = with_props(&text, software_props(&drivers()));
    if new != text {
        fs::write(&cfg, new).map_err(|e| err("Waydroid's settings", e))?;
        quiet("waydroid", &["upgrade", "-o"]);
    }
    fs::write(&mark, stamp).map_err(|e| e.to_string())
}

fn start(p: &Places) -> Result<Value, String> {
    if let Some(why) = unable(&fs::read_to_string("/proc/filesystems").unwrap_or_default(), Path::new("/usr/bin/waydroid").exists()) {
        return Err(why.into());
    }
    prepare(p)?;
    if !quiet("rc-service", &["waydroid-container", "status"]) && !quiet("rc-service", &["waydroid-container", "start"]) {
        return Err("Android's service didn't start.".into());
    }
    Ok(json!({"done": "Android can start"}))
}

fn stop() -> Result<Value, String> {
    quiet("rc-service", &["waydroid-container", "stop"]);
    Ok(json!({"done": "Android is off"}))
}

fn remove(p: &Places, uid: u32) -> Result<Value, String> {
    let job = Job::begin(&p.run).map_err(|_| "Android is being downloaded: stop that first.".to_string())?;
    stop()?;
    // Its disk images are mounted while it runs: never delete under a mount.
    let mounts = fs::read_to_string("/proc/mounts").unwrap_or_default();
    if let Some(m) = home::mounted_under(&mounts, &p.waydroid.to_string_lossy()) {
        return Err(format!("Android is still running ({m}). Restart, then remove it."));
    }
    // First this: from here on there is no Android, whatever happens next.
    let _ = fs::remove_file(p.keep.join("installed.json"));
    for d in [&p.keep, &p.waydroid] {
        match fs::remove_dir_all(d) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(err("couldn't remove all of Android", e)),
            _ => {}
        }
    }
    let _ = fs::remove_file(&p.extra);
    if uid != 0 {
        home::forget(uid, &mounts)?;
    }
    job.report(json!({"state": "removed"}));
    Ok(json!({"done": "Android and everything in it is gone"}))
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let p = Places::real();
    // SAFETY: geteuid can't fail.
    let root = unsafe { libc::geteuid() } == 0;
    let done = match args[..] {
        ["status"] => Ok(status(&p)),
        ["install" | "cancel" | "start" | "stop" | "remove", ..] if !root => Err("Only the system can do that.".into()),
        ["install", "google"] => install(&p, true),
        ["install", "plain"] => install(&p, false),
        ["cancel"] => Job::cancel(&p.run),
        ["start"] => start(&p),
        ["stop"] => stop(),
        ["remove", uid] => uid.parse().map_err(|_| "whose Android?".to_string()).and_then(|u| remove(&p, u)),
        _ => {
            eprintln!("nexa-android status | install google|plain | cancel | start | stop | remove UID");
            std::process::exit(2);
        }
    };
    match done {
        Ok(v) => println!("{v}"),
        Err(e) => {
            println!("{}", json!({"error": e}));
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn on_is_android_itself_and_not_its_service() {
        let d = std::env::temp_dir().join(format!("nexa-android-proc-{}", std::process::id()));
        for (pid, args) in [("12", "/usr/bin/waydroid\0container\0start\0"), ("x", "lxc-start\0-n\0waydroid\0"), ("13", "lxc-start\0-n\0other\0"), ("14", "")] {
            fs::create_dir_all(d.join(pid)).unwrap();
            fs::write(d.join(pid).join("cmdline"), args).unwrap();
        }
        assert!(!running(&d));
        fs::write(d.join("14/cmdline"), "lxc-start\0-P\0/var/lib/waydroid/lxc\0-F\0-n\0waydroid\0--\0/init\0").unwrap();
        assert!(running(&d));
        fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn the_newest_android_is_taken() {
        let sha = "ab".repeat(32);
        let list = json!({"response": [
            {"datetime": 5, "url": "https://x/old.zip", "id": sha, "size": 7},
            {"datetime": "9", "url": "https://x/new.zip", "id": sha.to_uppercase(), "size": "11", "version": "20.0"}]});
        let i = newest(list.to_string().as_bytes()).unwrap();
        assert_eq!((i.url.as_str(), i.size, i.version.as_str(), i.sha.as_str()), ("https://x/new.zip", 11, "20.0", sha.as_str()));
    }

    #[test]
    fn a_list_without_a_checksum_is_refused() {
        for bad in ["", "abc", &"zz".repeat(32)] {
            let list = json!({"response": [{"datetime": 1, "url": "https://x/a.zip", "id": bad}]});
            assert!(newest(list.to_string().as_bytes()).is_err());
        }
        assert!(newest(b"<html>").is_err());
        assert!(newest(b"{\"response\": []}").is_err());
    }

    #[test]
    fn only_a_machine_without_a_known_card_draws_with_the_processor() {
        assert!(software_props(&["msm".into()]).is_empty());
        assert!(software_props(&["nvidia".into(), "i915".into()]).is_empty());
        assert_eq!(software_props(&[]).len(), 5);
        for d in ["virtio_gpu", "virtio-pci", "virtio-mmio", "vgem"] {
            assert_eq!(software_props(&[d.into()]).len(), 5, "{d}");
        }
    }

    #[test]
    fn waydroids_settings_keep_everything_else() {
        let cfg = "[waydroid]\narch = arm64\n\n[properties]\nro.hardware.egl = swiftshader\npersist.x = 1\n";
        let out = with_props(cfg, &[("ro.hardware.egl", "angle")]);
        assert_eq!(out, "[waydroid]\narch = arm64\n\n[properties]\nro.hardware.egl = angle\npersist.x = 1\n");
        assert_eq!(with_props(&out, &[]), "[waydroid]\narch = arm64\n\n[properties]\npersist.x = 1\n");
        // written twice is written once
        assert_eq!(with_props(&with_props(cfg, SOFTWARE), SOFTWARE), with_props(cfg, SOFTWARE));
        assert!(with_props("[waydroid]\na = b\n", &[("ro.hardware.egl", "angle")]).ends_with("[properties]\nro.hardware.egl = angle\n"));
    }

    #[test]
    fn it_says_why_a_computer_cant() {
        assert!(unable("nodev\tproc\n\text4\n", true).unwrap().contains("kernel"));
        assert!(unable("nodev\tbinder\n", false).unwrap().contains("part of"));
        assert!(unable("nodev\tproc\nnodev\tbinder\n", true).is_none());
    }

    #[test]
    fn room_for_the_zips_and_what_is_in_them() {
        assert_eq!(needed(1000, 100, 600), 3800 + SPARE - 600);
    }
}
