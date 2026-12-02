//! nexa-boottime: how long each step of a boot took, and how long apps take
//! to open. Every later speed-up is measured with it instead of guessed.
//!
//!   nexa-boottime mark NAME     note that the boot reached NAME, now. As
//!       root the mark goes into the kernel log (timestamped by the kernel,
//!       like the initramfs's own `echo "nexa-boot: NAME" > /dev/kmsg`); as
//!       a user into $XDG_RUNTIME_DIR/nexa-boot.marks.
//!   nexa-boottime collect       (root) copy the boot's marks out of the
//!       kernel log, with the firmware's own timings (ACPI FPDT, UEFI PCs),
//!       into /run/nexa-boot.json, which everyone can read. The kernel log
//!       itself is root-only (dmesg_restrict).
//!   nexa-boottime save [SECS]   (the user's session) wait until the boot is
//!       complete (collected, lock screen up) and add it to the history in
//!       ~/.local/state/nexa/boot-history.jsonl (once per boot)
//!   nexa-boottime report [--json]   this boot's steps, recent boots, and
//!       app start times (the Dock records those in
//!       ~/.local/state/nexa/app-starts.tsv)
//!
//! The steps, from power on:
//!   firmware     the PC's own start-up, until it loads GRUB    (FPDT)
//!   loader       GRUB, reading the kernel and initramfs        (FPDT)
//!   kernel       the kernel, until it runs /init               (kernel log)
//!   find         the initramfs finding and opening the system  (marks)
//!   services     services, until the desktop starts            (marks)
//!   desktop      the desktop drawing its first frame           (marks)
//!   lock         the lock screen coming up                     (marks)
//! Marks: initramfs, root-found, switch-root (initramfs); desktop-starting
//! (the sway service); services-done (the last service); desktop-drawn
//! (nexa-boot-finish), lock-screen (nexa-login-lock).

use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::fs::{self, OpenOptions};
use std::io::{ErrorKind, Read, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const MARK_PREFIX: &str = "nexa-boot: ";
const HISTORY_KEEP: usize = 30;
const APP_STARTS_KEEP: usize = 400;

/// Where things live; a test points these into a temporary folder.
pub struct Paths {
    pub kmsg: PathBuf,
    pub fpdt: PathBuf,
    pub boot_json: PathBuf,
    pub boot_id: PathBuf,
    pub user_marks: PathBuf,
    pub state: PathBuf,
}

impl Paths {
    fn system() -> Paths {
        let home = std::env::var("HOME").unwrap_or_else(|_| "/root".into());
        let state = std::env::var("XDG_STATE_HOME").map(PathBuf::from)
            .unwrap_or_else(|_| Path::new(&home).join(".local/state")).join("nexa");
        let run = std::env::var("XDG_RUNTIME_DIR").unwrap_or_else(|_| format!("/run/user/{}", unsafe { libc::getuid() }));
        Paths {
            kmsg: "/dev/kmsg".into(),
            fpdt: "/sys/firmware/acpi/fpdt/boot".into(),
            boot_json: "/run/nexa-boot.json".into(),
            boot_id: "/proc/sys/kernel/random/boot_id".into(),
            user_marks: Path::new(&run).join("nexa-boot.marks"),
            state,
        }
    }
}

/// Seconds since the kernel started, on the clock the kernel log uses.
fn now_s() -> f64 {
    let mut ts = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: a valid timespec to fill.
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut ts) };
    ts.tv_sec as f64 + ts.tv_nsec as f64 / 1e9
}

fn epoch_s() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

fn valid_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 40 && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

// ---------- the kernel log ----------

/// One /dev/kmsg record ("6,1234,5678901,-;text") -> (seconds, text).
pub fn parse_kmsg_record(rec: &str) -> Option<(f64, &str)> {
    let (head, text) = rec.split_once(';')?;
    let usec: u64 = head.split(',').nth(2)?.parse().ok()?;
    Some((usec as f64 / 1e6, text.lines().next().unwrap_or("")))
}

/// The marks in a run of kernel log records: "nexa-boot: NAME" lines, and
/// the kernel's own "Run /init as init process" as "init".
pub fn marks_from_kmsg<'a>(records: impl Iterator<Item = &'a str>) -> BTreeMap<String, f64> {
    let mut marks = BTreeMap::new();
    for rec in records {
        let Some((t, text)) = parse_kmsg_record(rec) else { continue };
        let name = if let Some(name) = text.trim().strip_prefix(MARK_PREFIX) {
            name.trim().to_string()
        } else if text.starts_with("Run /") && text.contains(" as init process") {
            "init".to_string()
        } else {
            continue;
        };
        if valid_name(&name) {
            marks.entry(name).or_insert(t);  // the first time counts
        }
    }
    marks
}

fn read_kmsg(path: &Path) -> std::io::Result<Vec<String>> {
    use std::os::unix::fs::FileTypeExt;
    if !fs::metadata(path)?.file_type().is_char_device() {
        // A saved log (tests): records one per line.
        return Ok(fs::read_to_string(path)?.lines().map(str::to_string).collect());
    }
    let mut f = OpenOptions::new().read(true).custom_flags(libc::O_NONBLOCK).open(path)?;
    let mut out = Vec::new();
    let mut buf = vec![0u8; 8192];
    loop {
        match f.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => out.push(String::from_utf8_lossy(&buf[..n]).into_owned()),
            Err(e) if e.kind() == ErrorKind::WouldBlock => break,
            Err(e) if e.raw_os_error() == Some(libc::EPIPE) => continue,  // overwritten while reading
            Err(e) => return Err(e),
        }
    }
    Ok(out)
}

// ---------- firmware (ACPI FPDT) ----------

/// The firmware's boot record, in seconds since power on: when GRUB was
/// loaded and when the firmware handed over to the kernel. None on BIOS
/// PCs, VMs without it, or a kernel without ACPI_FPDT.
pub fn read_fpdt(dir: &Path) -> Option<BTreeMap<String, f64>> {
    let get = |name: &str| -> Option<f64> {
        let v: u64 = fs::read_to_string(dir.join(name)).ok()?.trim().parse().ok()?;
        Some(v as f64 / 1e9)
    };
    let start = get("firmware_start_ns").unwrap_or(0.0);
    let load = get("bootloader_load_ns")?;
    let handover = get("exitbootservice_end_ns")?;
    if load <= 0.0 || handover <= load {
        return None;
    }
    let mut m = BTreeMap::new();
    m.insert("firmware".into(), load - start);
    m.insert("loader".into(), handover - load);
    Some(m)
}

// ---------- marks from the user's session ----------

pub fn read_user_marks(path: &Path) -> BTreeMap<String, f64> {
    let mut marks = BTreeMap::new();
    for line in fs::read_to_string(path).unwrap_or_default().lines() {
        let mut it = line.split_whitespace();
        if let (Some(t), Some(name)) = (it.next().and_then(|t| t.parse::<f64>().ok()), it.next()) {
            if valid_name(name) {
                marks.entry(name.to_string()).or_insert(t);
            }
        }
    }
    marks
}

fn mark(p: &Paths, name: &str) -> Result<(), String> {
    if !valid_name(name) {
        return Err(format!("'{name}' isn't a mark name (letters, digits, - and _)"));
    }
    // Root: into the kernel log, where the kernel timestamps it.
    if let Ok(mut k) = OpenOptions::new().write(true).open(&p.kmsg) {
        if k.write_all(format!("{MARK_PREFIX}{name}\n").as_bytes()).is_ok() {
            return Ok(());
        }
    }
    let mut f = OpenOptions::new().create(true).append(true).mode(0o600).open(&p.user_marks)
        .map_err(|e| format!("{}: {e}", p.user_marks.display()))?;
    writeln!(f, "{:.3} {name}", now_s()).map_err(|e| e.to_string())
}

// ---------- putting a boot together ----------

pub const STEPS: &[(&str, &str)] = &[
    ("firmware", "The PC's own start-up"),
    ("loader", "Boot loader (GRUB)"),
    ("kernel", "Linux kernel"),
    ("find", "Finding the system"),
    ("services", "Starting services"),
    ("desktop", "Drawing the desktop"),
    ("lock", "Lock screen"),
];

/// Each step's duration, from the marks (seconds since the kernel started)
/// and the firmware's record. A step whose ends are missing is left out
/// rather than guessed.
pub fn steps(marks: &BTreeMap<String, f64>, fpdt: Option<&BTreeMap<String, f64>>) -> Vec<(&'static str, f64)> {
    let m = |k: &str| marks.get(k).copied();
    let span = |a: Option<f64>, b: Option<f64>| match (a, b) {
        (Some(a), Some(b)) if b >= a => Some(b - a),
        _ => None,
    };
    let pre = |k: &str| fpdt.and_then(|f| f.get(k).copied());
    let found = m("switch-root").or(m("root-found"));
    [
        ("firmware", pre("firmware")),
        ("loader", pre("loader")),
        ("kernel", m("init")),
        ("find", span(m("init"), found)),
        ("services", span(found, m("desktop-starting"))),
        ("desktop", span(m("desktop-starting"), m("desktop-drawn"))),
        ("lock", span(m("desktop-drawn"), m("lock-screen"))),
    ]
    .into_iter()
    .filter_map(|(k, v)| v.map(|v| (k, v)))
    .collect()
}

pub fn boot_summary(marks: &BTreeMap<String, f64>, fpdt: Option<&BTreeMap<String, f64>>) -> Value {
    let st = steps(marks, fpdt);
    let firmware: f64 = fpdt.map(|f| f.values().sum()).unwrap_or(0.0);
    // Power on (or, without FPDT, the kernel starting) to the lock screen;
    // to the desktop if the lock screen didn't mark.
    let end = marks.get("lock-screen").or(marks.get("desktop-drawn")).copied();
    json!({
        "steps": st.iter().map(|(k, v)| json!({
            "step": k, "label": STEPS.iter().find(|s| s.0 == *k).map(|s| s.1).unwrap_or(k),
            "seconds": (v * 100.0).round() / 100.0})).collect::<Vec<_>>(),
        "total_seconds": end.map(|e| ((e + firmware) * 100.0).round() / 100.0),
        "includes_firmware": fpdt.is_some(),
        "services_done": marks.get("services-done").map(|t| (t * 100.0).round() / 100.0),
        "marks": marks,
    })
}

fn collected(p: &Paths) -> (BTreeMap<String, f64>, Option<BTreeMap<String, f64>>) {
    let root: Value = fs::read_to_string(&p.boot_json).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(Value::Null);
    let mut marks: BTreeMap<String, f64> = serde_json::from_value(root["marks"].clone()).unwrap_or_default();
    let fpdt: Option<BTreeMap<String, f64>> = serde_json::from_value(root["fpdt"].clone()).ok();
    for (k, v) in read_user_marks(&p.user_marks) {
        marks.entry(k).or_insert(v);
    }
    (marks, fpdt)
}

fn collect(p: &Paths) -> Result<(), String> {
    let records = read_kmsg(&p.kmsg).map_err(|e| format!("{}: {e}", p.kmsg.display()))?;
    let marks = marks_from_kmsg(records.iter().map(String::as_str));
    let out = json!({
        "boot_id": fs::read_to_string(&p.boot_id).unwrap_or_default().trim(),
        "marks": marks,
        "fpdt": read_fpdt(&p.fpdt),
    });
    let tmp = p.boot_json.with_extension("tmp");
    fs::write(&tmp, serde_json::to_string_pretty(&out).unwrap()).map_err(|e| format!("{}: {e}", tmp.display()))?;
    fs::set_permissions(&tmp, std::os::unix::fs::PermissionsExt::from_mode(0o644)).ok();
    fs::rename(&tmp, &p.boot_json).map_err(|e| e.to_string())
}

fn read_jsonl(path: &Path) -> Vec<Value> {
    fs::read_to_string(path).unwrap_or_default().lines().filter_map(|l| serde_json::from_str(l).ok()).collect()
}

fn write_lines(path: &Path, lines: &[String]) -> Result<(), String> {
    if let Some(d) = path.parent() {
        fs::create_dir_all(d).map_err(|e| format!("{}: {e}", d.display()))?;
    }
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, lines.iter().map(|l| format!("{l}\n")).collect::<String>()).map_err(|e| e.to_string())?;
    fs::rename(&tmp, path).map_err(|e| e.to_string())
}

/// Adds this boot to the history once it is complete; Ok(false) if it
/// isn't complete (yet).
fn save(p: &Paths) -> Result<bool, String> {
    let root: Value = fs::read_to_string(&p.boot_json).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(Value::Null);
    let id = root["boot_id"].as_str().unwrap_or("").to_string();
    let (marks, fpdt) = collected(p);
    if id.is_empty() || !marks.contains_key("lock-screen") && !marks.contains_key("desktop-drawn") {
        return Ok(false);
    }
    let path = p.state.join("boot-history.jsonl");
    let mut history = read_jsonl(&path);
    if history.iter().any(|h| h["boot_id"] == id.as_str()) {
        return Ok(true);
    }
    let mut entry = boot_summary(&marks, fpdt.as_ref());
    entry.as_object_mut().unwrap().remove("marks");
    entry["boot_id"] = json!(id);
    entry["time"] = json!(epoch_s());
    history.push(entry);
    let skip = history.len().saturating_sub(HISTORY_KEEP);
    write_lines(&path, &history[skip..].iter().map(|v| v.to_string()).collect::<Vec<_>>())?;
    Ok(true)
}

// ---------- app starts (written by the Dock) ----------

/// ~/.local/state/nexa/app-starts.tsv: "epoch<TAB>app<TAB>ms<TAB>first"
/// (first = 1 for the app's first start in this session, when its files
/// may still have to come from the disk).
pub fn app_stats(text: &str) -> Vec<Value> {
    let mut by_app: BTreeMap<&str, (Vec<u64>, Vec<u64>)> = BTreeMap::new();
    for line in text.lines() {
        let f: Vec<&str> = line.split('\t').collect();
        if f.len() < 4 { continue; }
        let Ok(ms) = f[2].parse::<u64>() else { continue };
        let e = by_app.entry(f[1]).or_default();
        if f[3] == "1" { e.0.push(ms) } else { e.1.push(ms) }
    }
    let median = |v: &[u64]| -> Option<u64> {
        if v.is_empty() { return None; }
        let mut s = v.to_vec();
        s.sort_unstable();
        Some(s[s.len() / 2])
    };
    let mut out: Vec<Value> = by_app.into_iter().map(|(app, (first, again))| json!({
        "app": app,
        "first_ms": median(&first), "again_ms": median(&again),
        "last_first_ms": first.last(), "starts": first.len() + again.len(),
    })).collect();
    let key = |v: &Value| v["first_ms"].as_u64().or(v["again_ms"].as_u64()).unwrap_or(0);
    out.sort_by(|a, b| key(b).cmp(&key(a)));
    out
}

fn report(p: &Paths) -> Value {
    let (marks, fpdt) = collected(p);
    let mut history = read_jsonl(&p.state.join("boot-history.jsonl"));
    history.reverse();
    let apps = app_stats(&fs::read_to_string(p.state.join("app-starts.tsv")).unwrap_or_default());
    json!({
        "boot": boot_summary(&marks, fpdt.as_ref()),
        "collected": p.boot_json.exists(),
        "history": history,
        "apps": apps,
    })
}

fn secs(v: &Value) -> String {
    v.as_f64().map(|s| format!("{s:.1} s")).unwrap_or_else(|| "-".into())
}

fn print_report(r: &Value) {
    let b = &r["boot"];
    match b["total_seconds"].as_f64() {
        Some(t) => println!("This boot: {t:.1} s from {} to the lock screen", if b["includes_firmware"] == true { "power on" } else { "the kernel starting" }),
        None => println!("This boot: not complete yet{}", if r["collected"] == true { "" } else { " (the boot's marks are collected once the services have started)" }),
    }
    for s in b["steps"].as_array().into_iter().flatten() {
        println!("  {:<24} {:>7}", s["label"].as_str().unwrap_or(""), secs(&s["seconds"]));
    }
    if let Some(t) = b["services_done"].as_f64() {
        println!("  (all background services were up {t:.1} s after the kernel started)");
    }
    let hist: Vec<String> = r["history"].as_array().into_iter().flatten().take(10).map(|h| secs(&h["total_seconds"])).collect();
    if !hist.is_empty() {
        println!("Recent boots, newest first: {}", hist.join(", "));
    }
    let apps = r["apps"].as_array().cloned().unwrap_or_default();
    if !apps.is_empty() {
        println!("App starts from the Dock (first start in a session / later starts):");
        for a in apps.iter().take(12) {
            let ms = |k: &str| a[k].as_u64().map(|m| format!("{:.1} s", m as f64 / 1000.0)).unwrap_or_else(|| "-".into());
            let n = a["starts"].as_u64().unwrap_or(0);
            println!("  {:<28} {:>7} / {:>7}  ({n} start{})", a["app"].as_str().unwrap_or(""), ms("first_ms"), ms("again_ms"),
                     if n == 1 { "" } else { "s" });
        }
    }
}

/// Keeps the newest APP_STARTS_KEEP lines (the Dock only ever appends).
fn trim_app_starts(p: &Paths) {
    let path = p.state.join("app-starts.tsv");
    let text = fs::read_to_string(&path).unwrap_or_default();
    let lines: Vec<String> = text.lines().map(str::to_string).collect();
    if lines.len() > APP_STARTS_KEEP {
        let _ = write_lines(&path, &lines[lines.len() - APP_STARTS_KEEP..]);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let p = Paths::system();
    let fail = |e: String| -> ! {
        eprintln!("nexa-boottime: {e}");
        std::process::exit(1)
    };
    match args.first().map(String::as_str) {
        Some("mark") => mark(&p, args.get(1).map(String::as_str).unwrap_or("")).unwrap_or_else(|e| fail(e)),
        Some("collect") => collect(&p).unwrap_or_else(|e| fail(e)),
        Some("save") => {
            let wait: u64 = args.get(1).and_then(|s| s.parse().ok()).unwrap_or(180);
            trim_app_starts(&p);
            for _ in 0..wait {
                if save(&p).unwrap_or_else(|e| fail(e)) {
                    return;
                }
                std::thread::sleep(Duration::from_secs(1));
            }
        }
        Some("report") => {
            let r = report(&p);
            if args.iter().any(|a| a == "--json") {
                println!("{r}");
            } else {
                print_report(&r);
            }
        }
        _ => {
            eprintln!("usage: nexa-boottime mark NAME | collect | save [SECONDS] | report [--json]");
            std::process::exit(2);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("nexa-boottime-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn paths(d: &Path) -> Paths {
        Paths {
            kmsg: d.join("kmsg"), fpdt: d.join("fpdt"), boot_json: d.join("nexa-boot.json"),
            boot_id: d.join("boot_id"), user_marks: d.join("user.marks"), state: d.join("state"),
        }
    }

    const KMSG: &str = "\
6,1,0,-;Linux version 6.18.58 (nexa@build)
5,410,812345,-;Freeing unused kernel image (initmem) memory: 3000K
6,411,812900,-;Run /init as init process
12,412,815000,-;nexa-boot: initramfs
12,500,2100000,-;nexa-boot: root-found
12,501,2350000,-;nexa-boot: switch-root
6,502,2400000,-;random: crng init done
12,700,5100000,-;nexa-boot: desktop-starting
12,701,5200000,-;nexa-boot: desktop-starting
12,900,9000000,-;nexa-boot: services-done
12,901,9100000,-;nexa-boot: bad name with spaces";

    #[test]
    fn reads_kernel_log_records() {
        assert_eq!(parse_kmsg_record("6,411,812900,-;Run /init as init process"), Some((0.8129, "Run /init as init process")));
        assert_eq!(parse_kmsg_record("6,411,812900,c,more;text\n SUBSYSTEM=x"), Some((0.8129, "text")));
        assert_eq!(parse_kmsg_record("garbage"), None);
        let m = marks_from_kmsg(KMSG.lines());
        assert_eq!(m.get("init"), Some(&0.8129));
        assert_eq!(m.get("switch-root"), Some(&2.35));
        assert_eq!(m.get("desktop-starting"), Some(&5.1), "the first time counts");
        assert!(!m.keys().any(|k| k.contains(' ')), "{m:?}");
    }

    #[test]
    fn steps_from_marks_and_firmware() {
        let mut m = marks_from_kmsg(KMSG.lines());
        m.insert("desktop-drawn".into(), 6.3);
        m.insert("lock-screen".into(), 6.8);
        let mut f = BTreeMap::new();
        f.insert("firmware".to_string(), 4.0);
        f.insert("loader".to_string(), 1.5);
        let st: BTreeMap<_, _> = steps(&m, Some(&f)).into_iter().collect();
        let near = |a: f64, b: f64| (a - b).abs() < 1e-6;
        assert!(near(st["kernel"], 0.8129) && near(st["find"], 2.35 - 0.8129) && near(st["services"], 5.1 - 2.35));
        assert!(near(st["desktop"], 1.2) && near(st["lock"], 0.5) && near(st["firmware"], 4.0) && near(st["loader"], 1.5));
        let s = boot_summary(&m, Some(&f));
        assert_eq!(s["total_seconds"], json!(12.3), "power on to lock screen: 5.5 + 6.8");
        assert_eq!(s["steps"].as_array().unwrap().len(), 7);
        // Without firmware data or later marks: those steps are left out, not guessed.
        let only_kernel: BTreeMap<String, f64> = [("init".to_string(), 0.9)].into();
        assert_eq!(steps(&only_kernel, None), vec![("kernel", 0.9)]);
        assert_eq!(boot_summary(&only_kernel, None)["total_seconds"], Value::Null);
    }

    #[test]
    fn firmware_record() {
        let d = tmp("fpdt");
        let f = d.join("fpdt");
        fs::create_dir_all(&f).unwrap();
        assert_eq!(read_fpdt(&f), None, "no record: no firmware step");
        for (k, v) in [("firmware_start_ns", "0"), ("bootloader_load_ns", "3200000000"), ("bootloader_launch_ns", "3300000000"),
                       ("exitbootservice_start_ns", "4100000000"), ("exitbootservice_end_ns", "4150000000")] {
            fs::write(f.join(k), format!("{v}\n")).unwrap();
        }
        let r = read_fpdt(&f).unwrap();
        assert!((r["firmware"] - 3.2).abs() < 1e-9 && (r["loader"] - 0.95).abs() < 1e-9, "{r:?}");
        fs::write(f.join("exitbootservice_end_ns"), "0").unwrap();
        assert_eq!(read_fpdt(&f), None, "a zeroed record is ignored");
    }

    #[test]
    fn mark_collect_save_report() {
        let d = tmp("flow");
        let p = paths(&d);
        fs::write(&p.kmsg, KMSG).unwrap();
        fs::write(&p.boot_id, "1234-abcd\n").unwrap();
        // As a user (kmsg here is a read-only file): marks go to the user's file.
        fs::set_permissions(&p.kmsg, std::os::unix::fs::PermissionsExt::from_mode(0o444)).unwrap();
        let root = unsafe { libc::geteuid() } == 0;
        if !root {
            mark(&p, "desktop-drawn").unwrap();
            assert!(read_user_marks(&p.user_marks).contains_key("desktop-drawn"));
        }
        fs::write(&p.user_marks, "6.300 desktop-drawn\n6.800 lock-screen\nnot a line\n").unwrap();
        assert!(mark(&p, "../evil").is_err());
        assert!(!save(&p).unwrap(), "not collected yet: nothing saved");
        collect(&p).unwrap();
        let j: Value = serde_json::from_str(&fs::read_to_string(&p.boot_json).unwrap()).unwrap();
        assert_eq!(j["boot_id"], "1234-abcd");
        assert_eq!(j["marks"]["switch-root"], json!(2.35));
        assert!(save(&p).unwrap());
        assert!(save(&p).unwrap(), "saving again is fine");
        assert_eq!(read_jsonl(&p.state.join("boot-history.jsonl")).len(), 1, "once per boot");
        fs::write(p.state.join("app-starts.tsv"),
                  "1\tnexa-files\t2400\t1\n2\tnexa-files\t600\t0\n3\tnexa-files\t500\t0\n4\tnexa-store\t3100\t1\nbroken line\n").unwrap();
        let r = report(&p);
        assert_eq!(r["boot"]["total_seconds"], json!(6.8));
        assert_eq!(r["history"][0]["boot_id"], "1234-abcd");
        assert_eq!(r["apps"][0]["app"], "nexa-store", "slowest first");
        assert_eq!(r["apps"][1]["first_ms"], json!(2400));
        assert_eq!(r["apps"][1]["again_ms"], json!(600));
        assert_eq!(r["apps"][1]["starts"], json!(3));
    }

    #[test]
    fn history_and_app_log_stay_small() {
        let d = tmp("trim");
        let p = paths(&d);
        fs::create_dir_all(&p.state).unwrap();
        let lines: String = (0..APP_STARTS_KEEP + 50).map(|i| format!("{i}\tx\t100\t0\n")).collect();
        fs::write(p.state.join("app-starts.tsv"), lines).unwrap();
        trim_app_starts(&p);
        let kept = fs::read_to_string(p.state.join("app-starts.tsv")).unwrap();
        assert_eq!(kept.lines().count(), APP_STARTS_KEEP);
        assert!(kept.starts_with("50\t"), "the newest are kept");
        fs::write(&p.kmsg, KMSG).unwrap();
        fs::write(&p.user_marks, "6.8 lock-screen\n").unwrap();
        for i in 0..HISTORY_KEEP + 5 {
            fs::write(&p.boot_id, format!("boot-{i}")).unwrap();
            collect(&p).unwrap();
            save(&p).unwrap();
        }
        let h = read_jsonl(&p.state.join("boot-history.jsonl"));
        assert_eq!(h.len(), HISTORY_KEEP);
        assert_eq!(h.last().unwrap()["boot_id"], format!("boot-{}", HISTORY_KEEP + 4));
    }
}
