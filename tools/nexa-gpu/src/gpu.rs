//! Reading the graphics cards from /sys and /proc (see main.rs).

use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;

/// Where to read from: the real system, or a made-up tree in the tests.
pub struct Roots {
    pub sys: PathBuf,
    pub proc_: PathBuf,
    pub pci_ids: PathBuf,
    pub dri: PathBuf,
}

impl Roots {
    pub fn from_env() -> Roots {
        let var = |k: &str, d: &str| PathBuf::from(std::env::var(k).unwrap_or_else(|_| d.to_string()));
        Roots {
            sys: var("NEXA_GPU_SYS", "/sys"),
            proc_: var("NEXA_GPU_PROC", "/proc"),
            pci_ids: var("NEXA_GPU_PCI_IDS", "/usr/share/hwdata/pci.ids"),
            dri: var("NEXA_GPU_DRI", "/usr/lib/dri"),
        }
    }
}

fn read(p: &Path) -> Option<String> {
    fs::read_to_string(p).ok().map(|s| s.trim().to_string())
}

fn num(p: &Path) -> Option<f64> {
    read(p)?.parse().ok()
}

/// One graphics card (a /sys/class/drm/cardN that is a whole card, not a
/// connector such as card0-HDMI-A-1).
#[derive(Debug, Clone)]
pub struct Card {
    pub card: String,
    pub slot: String,
    pub device: PathBuf,
    pub driver: String,
    pub vendor_id: u32,
    pub device_id: u32,
    pub primary: bool,
}

pub fn cards(r: &Roots) -> Vec<Card> {
    let mut out = Vec::new();
    let Ok(rd) = fs::read_dir(r.sys.join("class/drm")) else { return out };
    let mut names: Vec<String> = rd.flatten().map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|n| n.strip_prefix("card").is_some_and(|d| !d.is_empty() && d.chars().all(|c| c.is_ascii_digit())))
        .collect();
    names.sort_by_key(|n| n[4..].parse::<u32>().unwrap_or(0));
    for name in names {
        let device = r.sys.join("class/drm").join(&name).join("device");
        let real = fs::canonicalize(&device).unwrap_or_else(|_| device.clone());
        let slot = real.file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        let driver = fs::read_link(device.join("driver")).ok()
            .and_then(|p| p.file_name().map(|s| s.to_string_lossy().into_owned())).unwrap_or_default();
        let hex = |f: &str| read(&device.join(f)).and_then(|v| u32::from_str_radix(v.trim_start_matches("0x"), 16).ok()).unwrap_or(0);
        out.push(Card {
            card: name,
            slot,
            driver,
            vendor_id: hex("vendor"),
            device_id: hex("device"),
            primary: read(&device.join("boot_vga")).as_deref() == Some("1"),
            device,
        });
    }
    out
}

/// "NVIDIA", "GeForce GTX 970" from pci.ids ("10de  NVIDIA Corporation",
/// "\t13c2  GM204 [GeForce GTX 970]"): the part in brackets is the name
/// people know.
pub fn names(pci_ids: &str, vendor: u32, device: u32) -> (String, Option<String>) {
    let (v, d) = (format!("{vendor:04x}"), format!("{device:04x}"));
    let mut vendor_name = None;
    for line in pci_ids.lines() {
        if vendor_name.is_none() {
            if let Some(rest) = line.strip_prefix(&v) {
                if rest.starts_with("  ") {
                    vendor_name = Some(rest.trim().to_string());
                }
            }
            continue;
        }
        if !line.starts_with('\t') && !line.starts_with('#') && !line.is_empty() {
            break; // the next vendor
        }
        if let Some(rest) = line.strip_prefix('\t').and_then(|l| l.strip_prefix(&d)) {
            if rest.starts_with("  ") {
                let full = rest.trim();
                let short = match (full.find('['), full.rfind(']')) {
                    (Some(a), Some(b)) if b > a + 1 => full[a + 1..b].to_string(),
                    _ => full.to_string(),
                };
                return (short_vendor(vendor, vendor_name.as_deref()), Some(short));
            }
        }
    }
    (short_vendor(vendor, vendor_name.as_deref()), None)
}

fn short_vendor(id: u32, from_ids: Option<&str>) -> String {
    match id {
        0x10de => "NVIDIA".into(),
        0x1002 => "AMD".into(),
        0x8086 => "Intel".into(),
        0x1af4 => "Virtio".into(),
        0x1234 => "QEMU".into(),
        0x15ad => "VMware".into(),
        _ => from_ids.unwrap_or("Unknown").to_string(),
    }
}

/// The card's hwmon: temperature (°C), fan (rpm), power (W).
fn hwmon(device: &Path) -> (Option<f64>, Option<f64>, Option<f64>) {
    let Ok(rd) = fs::read_dir(device.join("hwmon")) else { return (None, None, None) };
    for h in rd.flatten() {
        let p = h.path();
        let temp = num(&p.join("temp1_input")).map(|m| m / 1000.0);
        let fan = num(&p.join("fan1_input"));
        let power = num(&p.join("power1_average")).or_else(|| num(&p.join("power1_input"))).map(|uw| uw / 1e6);
        if temp.is_some() || fan.is_some() || power.is_some() {
            return (temp, fan, power);
        }
    }
    (None, None, None)
}

/// The current and highest clock in MHz, where the driver says.
fn clock(c: &Card, r: &Roots) -> (Option<f64>, Option<f64>) {
    match c.driver.as_str() {
        "amdgpu" | "radeon" => {
            // "0: 300Mhz\n1: 1300Mhz *"
            let Some(t) = read(&c.device.join("pp_dpm_sclk")) else { return (None, None) };
            let mhz = |l: &str| l.split_whitespace().nth(1).and_then(|v| v.to_ascii_lowercase().trim_end_matches("mhz").parse::<f64>().ok());
            let cur = t.lines().find(|l| l.trim_end().ends_with('*')).and_then(mhz);
            let max = t.lines().filter_map(mhz).fold(None, |m: Option<f64>, v| Some(m.map_or(v, |m| m.max(v))));
            (cur, max)
        }
        "i915" => {
            let d = r.sys.join("class/drm").join(&c.card);
            (num(&d.join("gt_act_freq_mhz")).or_else(|| num(&d.join("gt_cur_freq_mhz"))), num(&d.join("gt_RP0_freq_mhz")))
        }
        "xe" => {
            let f = c.device.join("tile0/gt0/freq0");
            (num(&f.join("act_freq")).or_else(|| num(&f.join("cur_freq"))), num(&f.join("rp0_freq")))
        }
        _ => (None, None),
    }
}

/// Whether videos can be decoded on this card (VA-API), and if not, why.
fn video(c: &Card, r: &Roots) -> (bool, &'static str) {
    let has = |f: &str| r.dri.join(f).exists();
    match c.driver.as_str() {
        "amdgpu" | "radeon" if has("radeonsi_drv_video.so") => (true, "on the graphics card"),
        "i915" | "xe" if has("iHD_drv_video.so") || has("i965_drv_video.so") => (true, "on the graphics card"),
        "nouveau" => (false, "the open NVIDIA driver can't decode video on this card, so videos use the processor"),
        "amdgpu" | "radeon" | "i915" | "xe" => (false, "the video driver for this card isn't installed"),
        _ => (false, "this card has no video decoder NexaOS can use"),
    }
}

/// One app's DRM client, from /proc/<pid>/fdinfo/<fd>.
#[derive(Debug, Default, Clone, PartialEq)]
pub struct Client {
    pub driver: String,
    pub pdev: String,
    pub id: String,
    pub engines: HashMap<String, u64>,
    pub memory_kib: u64,
}

/// Parses one fdinfo file; None if it isn't a DRM client.
pub fn parse_fdinfo(text: &str) -> Option<Client> {
    let mut c = Client::default();
    let mut resident = 0u64;
    let mut memory = 0u64;
    for line in text.lines() {
        let Some((k, v)) = line.split_once(':') else { continue };
        let v = v.trim();
        let kib = || -> u64 {
            let mut it = v.split_whitespace();
            let n: u64 = it.next().and_then(|n| n.parse().ok()).unwrap_or(0);
            match it.next() { Some("MiB") => n * 1024, Some("GiB") => n * 1024 * 1024, Some("KiB") => n, _ => n / 1024 }
        };
        match k {
            "drm-driver" => c.driver = v.to_string(),
            "drm-pdev" => c.pdev = v.to_string(),
            "drm-client-id" => c.id = v.to_string(),
            _ => {
                if let Some(e) = k.strip_prefix("drm-engine-") {
                    if !e.starts_with("capacity") {
                        let ns = v.split_whitespace().next().and_then(|n| n.parse().ok()).unwrap_or(0);
                        c.engines.insert(e.to_string(), ns);
                    }
                } else if let Some(region) = k.strip_prefix("drm-resident-") {
                    if region.contains("vram") || region.contains("local") {
                        resident += kib();
                    }
                } else if let Some(region) = k.strip_prefix("drm-memory-") {
                    if region.contains("vram") || region.contains("local") {
                        memory += kib();
                    }
                }
            }
        }
    }
    if c.driver.is_empty() {
        return None;
    }
    c.memory_kib = if resident > 0 { resident } else { memory };
    Some(c)
}

/// Every DRM client of the processes this user may read: (pid, name, client).
fn clients(r: &Roots) -> Vec<(u32, String, Client)> {
    let mut out = Vec::new();
    let Ok(rd) = fs::read_dir(&r.proc_) else { return out };
    for p in rd.flatten() {
        let Some(pid) = p.file_name().to_str().and_then(|s| s.parse::<u32>().ok()) else { continue };
        let Ok(fds) = fs::read_dir(p.path().join("fdinfo")) else { continue };
        let mut seen = Vec::new();
        for fd in fds.flatten() {
            let Ok(text) = fs::read_to_string(fd.path()) else { continue };
            if let Some(c) = parse_fdinfo(&text) {
                // The same client can be open on several descriptors.
                if !c.id.is_empty() && seen.contains(&c.id) {
                    continue;
                }
                seen.push(c.id.clone());
                let name = read(&p.path().join("comm")).unwrap_or_default();
                out.push((pid, name, c));
            }
        }
    }
    out
}

/// How the desktop draws: "gpu" (Sway with gles2 or vulkan, Hyprland),
/// "cpu" (pixman), or None when it can't be told.
fn desktop_renderer(r: &Roots) -> Option<&'static str> {
    let rd = fs::read_dir(&r.proc_).ok()?;
    for p in rd.flatten() {
        if p.file_name().to_str().and_then(|s| s.parse::<u32>().ok()).is_none() {
            continue;
        }
        let comm = read(&p.path().join("comm")).unwrap_or_default();
        if comm == "Hyprland" {
            return Some("gpu");
        }
        if comm != "sway" {
            continue;
        }
        let env = fs::read(p.path().join("environ")).ok()?;
        let renderer = env.split(|b| *b == 0).find_map(|kv| kv.strip_prefix(b"WLR_RENDERER=")).map(|v| String::from_utf8_lossy(v).into_owned());
        return Some(match renderer.as_deref() {
            Some("pixman") => "cpu",
            Some(_) => "gpu",
            None => "gpu", // wlroots' own default is the GPU
        });
    }
    None
}

/// Busy nanoseconds per (pid, client id, engine), from DRM fdinfo.
type EngineTimes = HashMap<(u32, String, String), u64>;

/// Keeps the previous reading, for how busy each engine was in between.
pub struct Sampler {
    roots: Roots,
    pci_ids: Option<String>,
    last: Option<(Instant, EngineTimes)>,
}

impl Sampler {
    pub fn new(roots: Roots) -> Sampler {
        let pci_ids = fs::read_to_string(&roots.pci_ids).ok();
        Sampler { roots, pci_ids, last: None }
    }

    pub fn sample(&mut self) -> Value {
        let r = &self.roots;
        let now = Instant::now();
        let all = clients(r);
        let mut times = HashMap::new();
        for (pid, _, c) in &all {
            for (e, ns) in &c.engines {
                times.insert((*pid, c.id.clone(), e.clone()), *ns);
            }
        }
        let elapsed_ns = self.last.as_ref().map(|(t, _)| now.duration_since(*t).as_nanos() as f64);
        // Busy % per (pid, client, engine) since the last reading.
        let busy = |pid: u32, id: &str, e: &str, ns: u64| -> Option<f64> {
            let (_, prev) = self.last.as_ref()?;
            let before = *prev.get(&(pid, id.to_string(), e.to_string()))?;
            let dt = elapsed_ns?;
            (dt > 0.0).then(|| (ns.saturating_sub(before) as f64 / dt * 100.0).clamp(0.0, 100.0))
        };

        let mut cards_out = Vec::new();
        let mut apps_out = Vec::new();
        for c in cards(r) {
            let (vendor, name) = match &self.pci_ids {
                Some(ids) => names(ids, c.vendor_id, c.device_id),
                None => (short_vendor(c.vendor_id, None), None),
            };
            let name = name.unwrap_or_else(|| format!("graphics card {:04x}:{:04x}", c.vendor_id, c.device_id));
            let (temp, fan, power) = hwmon(&c.device);
            let (clock_mhz, clock_max_mhz) = clock(&c, r);
            let (video_ok, video_why) = video(&c, r);
            let mine: Vec<&(u32, String, Client)> = all.iter().filter(|(_, _, cl)| cl.pdev == c.slot || (cl.pdev.is_empty() && cl.driver == c.driver)).collect();

            // How busy: the driver's own figure (amdgpu), else the busiest
            // engine summed over the apps we can see.
            let mut per_engine: HashMap<&str, f64> = HashMap::new();
            let mut any_engine = false;
            for (pid, pname, cl) in &mine {
                let mut app_busy: Option<f64> = None;
                for (e, ns) in &cl.engines {
                    any_engine = true;
                    if let Some(b) = busy(*pid, &cl.id, e, *ns) {
                        *per_engine.entry(e.as_str()).or_default() += b;
                        app_busy = Some(app_busy.map_or(b, |a: f64| a.max(b)));
                    }
                }
                apps_out.push(json!({
                    "pid": pid, "name": pname, "card": c.card,
                    "busy_percent": app_busy.map(round1),
                    "memory_mb": (cl.memory_kib > 0).then(|| round1(cl.memory_kib as f64 / 1024.0)),
                }));
            }
            let from_driver = num(&c.device.join("gpu_busy_percent"));
            let (busy_percent, busy_source) = match from_driver {
                Some(b) => (Some(b), Some("driver")),
                None if any_engine && self.last.is_some() => (Some(per_engine.values().fold(0.0f64, |m, v| m.max(*v)).min(100.0)), Some("apps")),
                None => (None, None),
            };
            let vram_total = num(&c.device.join("mem_info_vram_total")).map(|b| b / 1048576.0);
            let vram_used = num(&c.device.join("mem_info_vram_used")).map(|b| b / 1048576.0);
            cards_out.push(json!({
                "card": c.card, "slot": c.slot, "driver": c.driver, "vendor": vendor, "name": name,
                "primary": c.primary,
                "busy_percent": busy_percent.map(round1), "busy_source": busy_source,
                "vram_used_mb": vram_used.map(round1), "vram_total_mb": vram_total.map(round1),
                "temperature_c": temp.map(round1), "fan_rpm": fan, "power_w": power.map(round1),
                "clock_mhz": clock_mhz, "clock_max_mhz": clock_max_mhz,
                "video_decode": video_ok, "video_decode_why": video_why,
            }));
        }
        self.last = Some((now, times));
        json!({"cards": cards_out, "apps": apps_out, "desktop": desktop_renderer(r)})
    }
}

fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    fn tree() -> (tempdir::Dir, Roots) {
        let d = tempdir::Dir::new();
        let w = |rel: &str, text: &str| {
            let p = d.0.join(rel);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(p, text).unwrap();
        };
        // A GTX 970 on nouveau (hwmon only) and an AMD card on amdgpu.
        let nv = "sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0";
        w(&format!("{nv}/vendor"), "0x10de\n");
        w(&format!("{nv}/device"), "0x13c2\n");
        w(&format!("{nv}/boot_vga"), "1\n");
        w(&format!("{nv}/hwmon/hwmon3/temp1_input"), "54000\n");
        w(&format!("{nv}/hwmon/hwmon3/fan1_input"), "1180\n");
        w(&format!("{nv}/hwmon/hwmon3/power1_input"), "38500000\n");
        fs::create_dir_all(d.0.join("sys/bus/pci/drivers/nouveau")).unwrap();
        symlink(d.0.join("sys/bus/pci/drivers/nouveau"), d.0.join(nv).join("driver")).unwrap();
        let amd = "sys/devices/pci0000:00/0000:00:02.0/0000:03:00.0";
        w(&format!("{amd}/vendor"), "0x1002\n");
        w(&format!("{amd}/device"), "0x73ff\n");
        w(&format!("{amd}/gpu_busy_percent"), "37\n");
        w(&format!("{amd}/mem_info_vram_used"), "1073741824\n");
        w(&format!("{amd}/mem_info_vram_total"), "8589934592\n");
        w(&format!("{amd}/pp_dpm_sclk"), "0: 500Mhz\n1: 1800Mhz *\n2: 2491Mhz\n");
        fs::create_dir_all(d.0.join("sys/bus/pci/drivers/amdgpu")).unwrap();
        symlink(d.0.join("sys/bus/pci/drivers/amdgpu"), d.0.join(amd).join("driver")).unwrap();
        fs::create_dir_all(d.0.join("sys/class/drm")).unwrap();
        for (card, dev) in [("card0", nv), ("card1", amd)] {
            fs::create_dir_all(d.0.join("sys/class/drm").join(card)).unwrap();
            symlink(d.0.join(dev), d.0.join("sys/class/drm").join(card).join("device")).unwrap();
        }
        fs::create_dir_all(d.0.join("sys/class/drm/card0-HDMI-A-1")).unwrap();
        w("pci.ids", "10de  NVIDIA Corporation\n\t13c2  GM204 [GeForce GTX 970]\n\t13c3  GM204\n1002  Advanced Micro Devices, Inc. [AMD/ATI]\n\t73ff  Navi 23 [Radeon RX 6600/6600 XT/6600M]\n");
        w("dri/radeonsi_drv_video.so", "");
        // Sway drawing with the GPU, and a game on the AMD card.
        w("proc/100/comm", "sway\n");
        w("proc/100/environ", "HOME=/home/u\0WLR_RENDERER=gles2\0");
        w("proc/200/comm", "game\n");
        w("proc/200/fdinfo/5", "pos:\t0\ndrm-driver:\tamdgpu\ndrm-pdev:\t0000:03:00.0\ndrm-client-id:\t7\ndrm-engine-gfx:\t1000000 ns\ndrm-memory-vram:\t262144 KiB\n");
        w("proc/200/fdinfo/6", "pos:\t0\ndrm-driver:\tamdgpu\ndrm-pdev:\t0000:03:00.0\ndrm-client-id:\t7\ndrm-engine-gfx:\t1000000 ns\n");
        w("proc/200/fdinfo/1", "pos:\t0\nflags:\t02\n");
        let r = Roots { sys: d.0.join("sys"), proc_: d.0.join("proc"), pci_ids: d.0.join("pci.ids"), dri: d.0.join("dri") };
        (d, r)
    }

    mod tempdir {
        pub struct Dir(pub std::path::PathBuf);
        impl Dir {
            pub fn new() -> Dir {
                let p = std::env::temp_dir().join(format!("nexa-gpu-test-{}-{:?}", std::process::id(), std::thread::current().id()));
                let _ = std::fs::remove_dir_all(&p);
                std::fs::create_dir_all(&p).unwrap();
                Dir(p)
            }
        }
        impl Drop for Dir {
            fn drop(&mut self) {
                let _ = std::fs::remove_dir_all(&self.0);
            }
        }
    }

    #[test]
    fn names_from_pci_ids() {
        let ids = "10de  NVIDIA Corporation\n\t13c2  GM204 [GeForce GTX 970]\n\t1c82  GP107 [GeForce GTX 1050 Ti]\n8086  Intel Corporation\n\t3e92  CoffeeLake-S GT2 [UHD Graphics 630]\n\t5917  UHD Graphics 620\n";
        assert_eq!(names(ids, 0x10de, 0x13c2), ("NVIDIA".into(), Some("GeForce GTX 970".into())));
        assert_eq!(names(ids, 0x8086, 0x5917).1.as_deref(), Some("UHD Graphics 620"), "no brackets: the whole name");
        assert_eq!(names(ids, 0x10de, 0x9999).1, None);
        assert_eq!(names(ids, 0x8086, 0x13c2).1, None, "a device id of another vendor doesn't match");
    }

    #[test]
    fn fdinfo_is_parsed() {
        let c = parse_fdinfo("pos:\t0\ndrm-driver:\ti915\ndrm-pdev:\t0000:00:02.0\ndrm-client-id:\t12\ndrm-engine-render:\t5000 ns\ndrm-engine-capacity-video:\t2\ndrm-resident-local0:\t2 MiB\ndrm-total-system0:\t9 MiB\n").unwrap();
        assert_eq!(c.driver, "i915");
        assert_eq!(c.engines.get("render"), Some(&5000));
        assert!(!c.engines.contains_key("capacity-video"));
        assert_eq!(c.memory_kib, 2048);
        assert!(parse_fdinfo("pos:\t0\nflags:\t0100002\n").is_none(), "not a DRM file");
    }

    #[test]
    fn a_nouveau_card_and_an_amd_card() {
        let (_d, r) = tree();
        let cs = cards(&r);
        assert_eq!(cs.len(), 2, "connectors such as card0-HDMI-A-1 are not cards");
        assert_eq!(cs[0].driver, "nouveau");
        assert_eq!(cs[0].slot, "0000:01:00.0");
        let mut s = Sampler::new(r);
        s.sample();
        let v = s.sample();
        let nv = &v["cards"][0];
        assert_eq!(nv["name"], "GeForce GTX 970");
        assert_eq!(nv["vendor"], "NVIDIA");
        assert_eq!(nv["temperature_c"], 54.0);
        assert_eq!(nv["fan_rpm"], 1180.0);
        assert_eq!(nv["power_w"], 38.5);
        assert!(nv["busy_percent"].is_null(), "nouveau doesn't say how busy it is: not guessed");
        assert_eq!(nv["video_decode"], false);
        assert_eq!(nv["primary"], true);
        let amd = &v["cards"][1];
        assert_eq!(amd["name"], "Radeon RX 6600/6600 XT/6600M");
        assert_eq!(amd["busy_percent"], 37.0);
        assert_eq!(amd["busy_source"], "driver");
        assert_eq!(amd["vram_used_mb"], 1024.0);
        assert_eq!(amd["vram_total_mb"], 8192.0);
        assert_eq!(amd["clock_mhz"], 1800.0);
        assert_eq!(amd["clock_max_mhz"], 2491.0);
        assert_eq!(amd["video_decode"], true);
        let apps = v["apps"].as_array().unwrap();
        assert_eq!(apps.len(), 1, "one client on two descriptors is one app");
        assert_eq!(apps[0]["name"], "game");
        assert_eq!(apps[0]["memory_mb"], 256.0);
        assert_eq!(apps[0]["busy_percent"], 0.0, "no engine time between the readings");
        assert_eq!(v["desktop"], "gpu");
    }

    #[test]
    fn busy_from_the_apps_engine_time() {
        let (d, r) = tree();
        // An Intel card without a driver figure: busy comes from fdinfo.
        let card = d.0.join("sys/devices/pci0000:00/0000:00:02.0/0000:03:00.0");
        fs::remove_file(card.join("gpu_busy_percent")).unwrap();
        let mut s = Sampler::new(r);
        s.sample();
        std::thread::sleep(std::time::Duration::from_millis(100));
        // 50 ms of engine time later, in ~100 ms: about half busy.
        fs::write(d.0.join("proc/200/fdinfo/5"), "drm-driver:\tamdgpu\ndrm-pdev:\t0000:03:00.0\ndrm-client-id:\t7\ndrm-engine-gfx:\t51000000 ns\n").unwrap();
        fs::write(d.0.join("proc/200/fdinfo/6"), "drm-driver:\tamdgpu\ndrm-pdev:\t0000:03:00.0\ndrm-client-id:\t7\ndrm-engine-gfx:\t51000000 ns\n").unwrap();
        let v = s.sample();
        let b = v["cards"][1]["busy_percent"].as_f64().unwrap();
        assert_eq!(v["cards"][1]["busy_source"], "apps");
        assert!(b > 20.0 && b <= 50.5, "about half busy, got {b}");
    }

    #[test]
    fn a_desktop_drawn_by_the_processor() {
        let (d, r) = tree();
        fs::write(d.0.join("proc/100/environ"), "WLR_RENDERER=pixman\0").unwrap();
        assert_eq!(desktop_renderer(&r), Some("cpu"));
    }
}
