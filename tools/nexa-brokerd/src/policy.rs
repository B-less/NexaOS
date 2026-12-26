//! Every system change the broker will make, with its arguments checked
//! field by field. Anything not listed here can't be asked for at all.
//!
//! Each action also says:
//! - who must confirm it: `Allow` (the person at the computer, already
//!   asked by the app's own approval card) or `Password` (their password,
//!   checked against /etc/shadow; the live USB has none, so it allows);
//! - how its worker is confined (Landlock), and how long it may take.
//!   Starting services and mounting drives run unconfined on purpose: a
//!   Landlock domain is inherited for life (a service started inside one
//!   couldn't open its ports), and Landlock forbids mount(2) altogether.
//!   For those, the checks here are the guard.

use serde_json::Value;
use std::path::Path;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Level {
    Allow,
    Password,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Action {
    // power
    Reboot,
    Poweroff,
    Suspend,
    // hardware and settings
    SetGovernor(String),
    SetBrightness(u32),
    SetTimezone(String),
    /// The clock, as seconds since 1970 (UTC), when it isn't set automatically.
    SetTime(i64),
    SetHostname(String),
    BluetoothUnblock,
    /// Wi-Fi radio on and the adapter's driver re-attached (Nexa Doctor's fix).
    RepairWifi,
    HardwareLog,
    WriteAiConfig(serde_json::Map<String, Value>),
    // services
    Service { verb: String, name: String },
    ServiceAtBoot { name: String, enable: bool },
    ListServices,
    // software
    UpdateIndex,
    SystemUpdate,
    /// Download and set up a signed NexaOS release (tools/nexa-update).
    OsUpdate,
    /// The update this system started from works: keep it.
    OsUpdateConfirm,
    /// Android (tools/nexa-android), with or without Google's apps.
    AndroidInstall { google: bool },
    AndroidCancel,
    AndroidStart,
    AndroidStop,
    /// Android, and everything the person asking has in it.
    AndroidRemove,
    InstallPackages(Vec<String>),
    RemovePackages(Vec<String>),
    InstallApp { path: String, allow_unverified: bool },
    UninstallApp(String),
    // VPN (WireGuard)
    VpnList,
    VpnImport { name: String, config: String },
    VpnUp(String),
    VpnDown(String),
    VpnRemove(String),
    // removable drives
    ListDrives,
    MountDrive(String),
    UnmountDrive(String),
    EjectDrive(String),
    // people
    ChangePassword { new_password: String },
    SetFullName(String),
    AddUser { name: String, full_name: String, password: String, admin: bool },
    RemoveUser(String),
}

/// How the worker is confined.
pub struct Access {
    /// false: no Landlock (see the module comment for which and why).
    pub sandbox: bool,
    pub write: Vec<&'static str>,
    pub exec: bool,
    pub net: Vec<u16>,
    pub timeout_s: u64,
}

pub const GOVERNORS: &[&str] = &["performance", "powersave", "ondemand", "conservative", "schedutil", "userspace"];

/// Never started, stopped, restarted or switched off at boot from here.
/// (sshd may be started, but only with a password.)
pub const PROTECTED_SERVICES: &[&str] = &[
    "dbus", "seatd", "udev", "udev-trigger", "udev-settle", "udev-postmount", "mdev", "devfs", "dmesg", "sysfs",
    "procfs", "localmount", "root", "fsck", "hwdrivers", "modules", "bootmisc", "hostname", "sysctl", "hwclock",
    "killprocs", "mount-ro", "savecache", "nexa-broker", "nexa-session", "sway", "networking", "firewall",
    "nftables", "syslog", "netdhcp", "zram", "bootsplash",
];

/// Removing these would break the system.
pub const PROTECTED_PACKAGES: &[&str] = &[
    "alpine-base", "busybox", "musl", "apk-tools", "openrc", "alpine-baselayout", "alpine-keys", "libc-utils",
    "doas", "linux-firmware", "sway", "swaybg", "waybar", "mako", "gtk+3.0", "python3", "py3-gobject3", "dbus",
    "seatd", "eudev", "iwd", "bluez", "nftables", "pipewire", "wireplumber", "ca-certificates", "tzdata", "curl",
    "mesa", "font-inter", "llama-server", "llama.cpp-cpu", "wireguard-tools", "shadow",
];

pub const RESERVED_USERS: &[&str] = &[
    "root", "bin", "daemon", "adm", "lp", "sync", "shutdown", "halt", "mail", "news", "uucp", "operator", "man",
    "postmaster", "cron", "ftp", "sshd", "at", "squid", "xfs", "games", "cyrus", "vpopmail", "ntp", "smmsp",
    "guest", "nobody", "messagebus", "seatd", "seat", "wheel", "video", "audio", "input", "admin", "nexa-mind",
    "shadow",
];
pub const MIN_PASSWORD: usize = 4;

/// "2026-10-29 14:05" for seconds since 1970 (UTC), without a date library.
pub fn utc_text(t: i64) -> String {
    let (days, secs) = (t.div_euclid(86_400), t.rem_euclid(86_400));
    // Howard Hinnant's civil_from_days.
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + if m <= 2 { 1 } else { 0 };
    format!("{y:04}-{m:02}-{d:02} {:02}:{:02}", secs / 3600, secs % 3600 / 60)
}

fn str_arg<'a>(args: &'a Value, key: &str) -> Result<&'a str, String> {
    args.get(key).and_then(Value::as_str).ok_or_else(|| format!("missing '{key}'"))
}

fn valid_service_name(n: &str) -> bool {
    !n.is_empty() && n.len() <= 64 && n.chars().all(|c| c.is_ascii_alphanumeric() || "-_.".contains(c)) && !n.starts_with('.')
}

/// Alpine package names: letters, digits and + - _ . (no options, no paths).
pub fn valid_package_name(n: &str) -> bool {
    !n.is_empty() && n.len() <= 100 && n.chars().next().map_or(false, |c| c.is_ascii_alphanumeric())
        && n.chars().all(|c| c.is_ascii_alphanumeric() || "+-_.".contains(c))
}

/// .nexa package ids: lowercase, digits, - _ (they become command names).
pub fn valid_app_id(n: &str) -> bool {
    !n.is_empty() && n.len() <= 64 && n.chars().next().map_or(false, |c| c.is_ascii_lowercase())
        && n.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || "-_".contains(c))
}

/// RFC 1123 host name label.
pub fn valid_hostname(n: &str) -> bool {
    !n.is_empty() && n.len() <= 63 && !n.starts_with('-') && !n.ends_with('-')
        && n.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
}

/// "Africa/Accra": letters, digits, + - _ and / between parts, no "..".
pub fn valid_zone(z: &str, zoneinfo: &Path) -> bool {
    !z.is_empty() && z.len() <= 64 && !z.starts_with('/') && !z.split('/').any(|p| p.is_empty() || p == "." || p == "..")
        && z.chars().all(|c| c.is_ascii_alphanumeric() || "+-_/".contains(c))
        && zoneinfo.join(z).is_file()
}

/// Linux interface-name rules (a tunnel is an interface).
pub fn valid_tunnel_name(n: &str) -> bool {
    !n.is_empty() && n.len() <= 15 && n.chars().all(|c| c.is_ascii_alphanumeric() || "_=+.-".contains(c))
}

pub fn valid_username(n: &str) -> bool {
    !n.is_empty() && n.len() <= 31 && n.chars().next().map_or(false, |c| c.is_ascii_lowercase())
        && n.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || "-_".contains(c))
        && !RESERVED_USERS.contains(&n)
}

pub fn check_new_password(p: &str) -> Result<(), String> {
    if p.chars().count() < MIN_PASSWORD {
        return Err(format!("the password must be at least {MIN_PASSWORD} characters"));
    }
    if p.contains(['\n', '\r', '\0', ':']) {
        return Err("the password can't contain line breaks or ':'".into());
    }
    Ok(())
}

/// sda1, mmcblk0p1: the only device names the drive actions accept.
pub fn valid_kname(n: &str) -> bool {
    let sd = n.strip_prefix("sd").map_or(false, |r| {
        let letters = r.chars().take_while(|c| c.is_ascii_lowercase()).count();
        letters > 0 && r[letters..].chars().all(|c| c.is_ascii_digit())
    });
    let mmc = n.strip_prefix("mmcblk").map_or(false, |r| {
        let (disk, part) = r.split_once('p').unwrap_or((r, ""));
        !disk.is_empty() && disk.chars().all(|c| c.is_ascii_digit()) && part.chars().all(|c| c.is_ascii_digit())
            && (r.contains('p') == !part.is_empty())
    });
    n.len() <= 16 && (sd || mmc)
}

fn packages(args: &Value) -> Result<Vec<String>, String> {
    let list: Vec<String> = match args.get("names").or_else(|| args.get("name")) {
        Some(Value::Array(a)) => a.iter().filter_map(Value::as_str).map(str::to_string).collect(),
        Some(Value::String(s)) => s.split_whitespace().map(str::to_string).collect(),
        _ => return Err("missing 'names'".into()),
    };
    if list.is_empty() || list.len() > 20 {
        return Err("between 1 and 20 packages".into());
    }
    if let Some(bad) = list.iter().find(|n| !valid_package_name(n)) {
        return Err(format!("'{bad}' isn't a valid package name"));
    }
    Ok(list)
}

fn ai_config(args: &Value) -> Result<serde_json::Map<String, Value>, String> {
    let data = args.get("data").and_then(Value::as_object).ok_or("missing 'data'")?;
    for (k, v) in data {
        let ok = match k.as_str() {
            "api_key" | "model" => v.as_str().map_or(false, |s| s.len() <= 512 && !s.contains(['\n', '\0'])),
            "backend" => matches!(v.as_str(), Some("auto" | "local" | "claude")),
            "allow_control" | "require_confirmation" => v.is_boolean(),
            _ => return Err(format!("unexpected field '{k}' in the assistant settings")),
        };
        if !ok {
            return Err(format!("'{k}' has the wrong kind of value"));
        }
    }
    Ok(data.clone())
}

/// Parse and check a request. `root` prefixes system paths (tests).
pub fn parse(action: &str, args: &Value, root: &Path) -> Result<Action, String> {
    let tunnel = |args: &Value| -> Result<String, String> {
        let n = str_arg(args, "name")?;
        if valid_tunnel_name(n) { Ok(n.to_string()) } else { Err("VPN names use letters, digits and - _ . (up to 15)".into()) }
    };
    let drive = |args: &Value| -> Result<String, String> {
        let n = str_arg(args, "name")?;
        if valid_kname(n) { Ok(n.to_string()) } else { Err("that isn't a removable drive".into()) }
    };
    Ok(match action {
        "reboot" => Action::Reboot,
        "poweroff" => Action::Poweroff,
        "suspend" => Action::Suspend,
        "set_governor" => {
            let g = str_arg(args, "governor")?;
            if !GOVERNORS.contains(&g) {
                return Err(format!("'{g}' isn't a CPU governor ({})", GOVERNORS.join(", ")));
            }
            Action::SetGovernor(g.into())
        }
        "set_brightness" => {
            let p = args.get("percent").and_then(Value::as_f64).ok_or("missing 'percent'")?;
            if !(0.0..=100.0).contains(&p) {
                return Err("brightness is 0 to 100 percent".into());
            }
            Action::SetBrightness(p.round() as u32)
        }
        "set_time" => {
            let t = args.get("unix").and_then(Value::as_i64).ok_or("missing 'unix'")?;
            // 2020-01-01 .. 2100-01-01: anything else is a typo, not a date.
            if !(1_577_836_800..4_102_444_800).contains(&t) {
                return Err("that date is out of range (2020 to 2099)".into());
            }
            Action::SetTime(t)
        }
        "set_timezone" => {
            let z = str_arg(args, "zone")?;
            if !valid_zone(z, &root.join("usr/share/zoneinfo")) {
                return Err(format!("'{z}' isn't a known time zone (like Africa/Accra or Europe/London)"));
            }
            Action::SetTimezone(z.into())
        }
        "set_hostname" => {
            let n = str_arg(args, "name")?.to_ascii_lowercase();
            if !valid_hostname(&n) {
                return Err(format!("'{n}' isn't a valid computer name (letters, digits and -, up to 63)"));
            }
            Action::SetHostname(n)
        }
        "bluetooth_unblock" => Action::BluetoothUnblock,
        "repair_wifi" => Action::RepairWifi,
        "hardware_log" => Action::HardwareLog,
        "write_ai_config" => Action::WriteAiConfig(ai_config(args)?),
        "start_service" | "stop_service" | "restart_service" | "enable_service" | "disable_service" => {
            let name = str_arg(args, "name")?;
            if !valid_service_name(name) || !root.join("etc/init.d").join(name).is_file() {
                return Err(format!("there is no service called '{name}'"));
            }
            if PROTECTED_SERVICES.contains(&name) {
                return Err(format!("'{name}' is part of the system itself and can't be changed from here"));
            }
            match action {
                "enable_service" => Action::ServiceAtBoot { name: name.into(), enable: true },
                "disable_service" => Action::ServiceAtBoot { name: name.into(), enable: false },
                _ => Action::Service { verb: action.trim_end_matches("_service").into(), name: name.into() },
            }
        }
        "list_services" => Action::ListServices,
        "update_index" => Action::UpdateIndex,
        "system_update" => Action::SystemUpdate,
        "os_update" => Action::OsUpdate,
        "update_confirm" => Action::OsUpdateConfirm,
        "android_install" => Action::AndroidInstall {
            google: args.get("google").and_then(Value::as_bool).ok_or("missing 'google' (true or false)")?,
        },
        "android_cancel" => Action::AndroidCancel,
        "android_start" => Action::AndroidStart,
        "android_stop" => Action::AndroidStop,
        "android_remove" => Action::AndroidRemove,
        "install_packages" => Action::InstallPackages(packages(args)?),
        "remove_packages" => {
            let list = packages(args)?;
            if let Some(p) = list.iter().find(|n| PROTECTED_PACKAGES.contains(&n.as_str()) || n.starts_with("linux-firmware")) {
                return Err(format!("'{p}' is part of NexaOS itself and can't be removed"));
            }
            Action::RemovePackages(list)
        }
        "install_app" => {
            let path = str_arg(args, "path")?;
            if !path.starts_with('/') || !path.ends_with(".nexa") || path.contains('\0') || path.len() > 4096 {
                return Err("give the full path of a .nexa file".into());
            }
            Action::InstallApp { path: path.into(), allow_unverified: args.get("allow_unverified") == Some(&Value::Bool(true)) }
        }
        "uninstall_app" => {
            let id = str_arg(args, "id")?;
            if !valid_app_id(id) {
                return Err("invalid app id".into());
            }
            Action::UninstallApp(id.into())
        }
        "vpn_list" => Action::VpnList,
        "vpn_import" => {
            let config = str_arg(args, "config")?;
            if config.len() > 64 * 1024 {
                return Err("that VPN file is too big".into());
            }
            Action::VpnImport { name: tunnel(args)?, config: config.into() }
        }
        "vpn_up" => Action::VpnUp(tunnel(args)?),
        "vpn_down" => Action::VpnDown(tunnel(args)?),
        "vpn_remove" => Action::VpnRemove(tunnel(args)?),
        "list_drives" => Action::ListDrives,
        "mount_drive" => Action::MountDrive(drive(args)?),
        "unmount_drive" => Action::UnmountDrive(drive(args)?),
        "eject_drive" => Action::EjectDrive(drive(args)?),
        "change_password" => {
            let p = str_arg(args, "new_password")?;
            check_new_password(p)?;
            Action::ChangePassword { new_password: p.into() }
        }
        "set_full_name" => {
            let full = str_arg(args, "full_name")?.trim();
            if full.is_empty() || !valid_full_name(full) {
                return Err("that name is too long or has characters that aren't allowed".into());
            }
            Action::SetFullName(full.into())
        }
        "add_user" => {
            let name = str_arg(args, "name")?;
            if !valid_username(name) {
                return Err("user names start with a lowercase letter and use a-z, 0-9, - and _ (up to 31)".into());
            }
            let full = args.get("full_name").and_then(Value::as_str).unwrap_or("");
            if !valid_full_name(full) {
                return Err("that full name has characters that aren't allowed".into());
            }
            let password = str_arg(args, "password")?;
            check_new_password(password)?;
            Action::AddUser { name: name.into(), full_name: full.into(), password: password.into(),
                              admin: args.get("admin") == Some(&Value::Bool(true)) }
        }
        "remove_user" => {
            let name = str_arg(args, "name")?;
            if !valid_username(name) {
                return Err("invalid user name".into());
            }
            Action::RemoveUser(name.into())
        }
        other => return Err(format!("'{other}' isn't something the system broker does")),
    })
}

/// What goes into /etc/passwd's name field.
fn valid_full_name(n: &str) -> bool {
    n.len() <= 64 && !n.contains([':', ',']) && !n.chars().any(char::is_control)
}

impl Action {
    pub fn level(&self) -> Level {
        use Action::*;
        match self {
            SetHostname(_) | SetTime(_) | InstallPackages(_) | RemovePackages(_) | SystemUpdate | OsUpdate | AndroidInstall { .. } | AndroidRemove | InstallApp { .. } | UninstallApp(_)
            | ServiceAtBoot { .. } | ChangePassword { .. } | AddUser { .. } | RemoveUser(_) => Level::Password,
            Service { name, verb } if name == "sshd" || verb == "stop" => Level::Password,
            _ => Level::Allow,
        }
    }

    pub fn access(&self) -> Access {
        use Action::*;
        let a = |sandbox: bool, write: Vec<&'static str>, exec: bool, net: Vec<u16>, timeout_s: u64| Access { sandbox, write, exec, net, timeout_s };
        match self {
            // Unconfined: reboot/poweroff work by signalling init (PID 1),
            // which Landlock signal scoping forbids from inside a domain.
            // The worker runs only the fixed program, with no arguments.
            Reboot | Poweroff => a(false, vec![], true, vec![], 20),
            Suspend => a(true, vec!["/sys/power"], false, vec![], 24 * 3600),
            SetGovernor(_) => a(true, vec!["/sys/devices/system/cpu"], false, vec![], 10),
            SetBrightness(_) => a(true, vec!["/sys/devices", "/sys/class/backlight"], false, vec![], 10),
            BluetoothUnblock => a(true, vec!["/sys/devices", "/sys/class/rfkill"], false, vec![], 10),
            RepairWifi => a(true, vec!["/sys/devices", "/sys/class/rfkill", "/sys/bus/pci", "/sys/bus/sdio", "/sys/bus/usb"], false, vec![], 30),
            HardwareLog => a(true, vec![], false, vec![], 10),
            SetTimezone(_) => a(true, vec!["/etc"], false, vec![], 10),
            // clock_settime needs no files; hwclock writes the RTC.
            SetTime(_) => a(true, vec!["/dev/rtc0", "/dev/rtc"], true, vec![], 10),
            SetHostname(_) => a(true, vec!["/etc", "/proc/sys/kernel"], true, vec![], 10),
            WriteAiConfig(_) => a(true, vec!["/etc/nexa-ai"], false, vec![], 10),
            // Unconfined: started services would inherit the domain for life.
            Service { .. } => a(false, vec![], true, vec![], 120),
            ServiceAtBoot { .. } => a(true, vec!["/etc/runlevels"], true, vec![], 30),
            // apk writes all over the system and fetches over HTTPS.
            UpdateIndex => a(true, vec!["/var/cache/apk", "/lib/apk", "/etc/apk"], true, vec![80, 443], 300),
            SystemUpdate | InstallPackages(_) | RemovePackages(_) => a(true, vec!["/"], true, vec![80, 443], 3600),
            // Writes only the saved-files partition; checks the release itself.
            OsUpdate => a(true, vec!["/mnt/nexa-persist", "/run"], true, vec![443], 6 * 3600),
            OsUpdateConfirm => a(true, vec!["/mnt/nexa-persist"], true, vec![], 30), // runs nexa-update
            // Downloads into /home/.nexa-android; checks what arrives itself.
            AndroidInstall { .. } => a(true, vec!["/home", "/run"], true, vec![443], 60),
            AndroidCancel => a(true, vec!["/run"], true, vec![], 10),
            // Unconfined: a service and its mounts.
            AndroidStart | AndroidStop | AndroidRemove => a(false, vec![], true, vec![], 300),
            // Installing an app may install its Alpine dependencies too.
            InstallApp { .. } | UninstallApp(_) => a(true, vec!["/"], true, vec![80, 443], 1800),
            VpnList => a(true, vec![], true, vec![], 15),
            ListServices => a(true, vec![], false, vec![], 10),
            VpnImport { .. } | VpnUp(_) | VpnDown(_) | VpnRemove(_) => a(true, vec!["/etc", "/run"], true, vec![], 45),
            // Unconfined: Landlock forbids mount(2).
            ListDrives | MountDrive(_) | UnmountDrive(_) | EjectDrive(_) => a(false, vec![], true, vec![], 60),
            SetFullName(_) => a(true, vec!["/etc"], false, vec![], 10),
            ChangePassword { .. } => a(true, [vec!["/etc", "/home"], crate::private::paths()].concat(), true, vec![], 120),
            AddUser { .. } | RemoveUser(_) => a(true, vec!["/etc", "/home"], true, vec![], 60),
        }
    }

    /// One line for the audit log and the approval card. Never includes a password.
    pub fn describe(&self) -> String {
        use Action::*;
        match self {
            Reboot => "Restart the computer".into(),
            Poweroff => "Shut down the computer".into(),
            Suspend => "Put the computer to sleep".into(),
            SetGovernor(g) => format!("Set the CPU to {g} mode"),
            SetBrightness(p) => format!("Set the screen brightness to {p}%"),
            SetTimezone(z) => format!("Set the time zone to {z}"),
            SetTime(t) => format!("Set the clock to {} (UTC)", utc_text(*t)),
            SetHostname(n) => format!("Rename this computer to {n}"),
            BluetoothUnblock => "Turn the Bluetooth radio on".into(),
            RepairWifi => "Repair the Wi-Fi adapter".into(),
            HardwareLog => "Read the kernel's Wi-Fi, firmware and driver messages".into(),
            WriteAiConfig(d) => format!("Change the assistant settings ({})", d.keys().cloned().collect::<Vec<_>>().join(", ")),
            Service { verb, name } => format!("{} the {name} service", capitalise(verb)),
            ServiceAtBoot { name, enable } => format!("{} {name} at startup", if *enable { "Start" } else { "Don't start" }),
            UpdateIndex => "Check for new software".into(),
            SystemUpdate => "Update the system".into(),
            OsUpdate => "Download and install a new NexaOS".into(),
            OsUpdateConfirm => "Keep the NexaOS update".into(),
            AndroidInstall { google } => format!("Download Android {}", if *google { "with Google Play" } else { "without Google" }),
            AndroidCancel => "Stop downloading Android".into(),
            AndroidStart => "Start Android".into(),
            AndroidStop => "Turn Android off".into(),
            AndroidRemove => "Remove Android and everything in it".into(),
            InstallPackages(p) => format!("Install {}", p.join(", ")),
            RemovePackages(p) => format!("Remove {}", p.join(", ")),
            InstallApp { path, .. } => format!("Install the app {}", path.rsplit('/').next().unwrap_or(path)),
            UninstallApp(id) => format!("Uninstall the app {id}"),
            VpnList => "List VPNs".into(),
            ListServices => "List services".into(),
            VpnImport { name, .. } => format!("Add the VPN {name}"),
            VpnUp(n) => format!("Connect the VPN {n}"),
            VpnDown(n) => format!("Disconnect the VPN {n}"),
            VpnRemove(n) => format!("Remove the VPN {n}"),
            ListDrives => "List removable drives".into(),
            MountDrive(n) => format!("Open the drive {n}"),
            UnmountDrive(n) => format!("Close the drive {n}"),
            EjectDrive(n) => format!("Eject the drive {n}"),
            ChangePassword { .. } => "Change your password".into(),
            SetFullName(n) => format!("Call you {n}"),
            AddUser { name, admin, .. } => format!("Add the {} {name}", if *admin { "administrator" } else { "user" }),
            RemoveUser(n) => format!("Remove the user {n}"),
        }
    }
}

fn capitalise(s: &str) -> String {
    let mut c = s.chars();
    c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::fs;

    fn root() -> std::path::PathBuf {
        // Per thread: tests run in parallel and must not share files.
        let r = std::env::temp_dir().join(format!("nexa-broker-policy-{}-{:?}", std::process::id(), std::thread::current().id())
            .replace(['(', ')'], ""));
        fs::create_dir_all(r.join("etc/init.d")).unwrap();
        fs::create_dir_all(r.join("usr/share/zoneinfo/Africa")).unwrap();
        fs::write(r.join("usr/share/zoneinfo/Africa/Accra"), "TZif").unwrap();
        for s in ["bluetooth", "sshd", "dbus", "tor"] {
            fs::write(r.join("etc/init.d").join(s), "#!/sbin/openrc-run").unwrap();
        }
        r
    }

    #[test]
    fn only_known_actions_with_valid_arguments() {
        let r = root();
        assert!(parse("rm_rf", &json!({}), &r).is_err());
        assert_eq!(parse("set_governor", &json!({"governor": "powersave"}), &r).unwrap(), Action::SetGovernor("powersave".into()));
        assert!(parse("set_governor", &json!({"governor": "turbo; reboot"}), &r).is_err());
        assert_eq!(parse("set_brightness", &json!({"percent": 42.4}), &r).unwrap(), Action::SetBrightness(42));
        assert!(parse("set_brightness", &json!({"percent": 140}), &r).is_err());
        assert!(parse("set_timezone", &json!({"zone": "Africa/Accra"}), &r).is_ok());
        for z in ["../../etc/shadow", "/etc/passwd", "Africa/../../x", "Mars/Olympus"] {
            assert!(parse("set_timezone", &json!({"zone": z}), &r).is_err(), "{z}");
        }
        assert_eq!(parse("set_hostname", &json!({"name": "Nexa-Laptop"}), &r).unwrap(), Action::SetHostname("nexa-laptop".into()));
        for n in ["-x", "a b", "a.b", "x;reboot", &"a".repeat(64)] {
            assert!(parse("set_hostname", &json!({"name": n}), &r).is_err(), "{n}");
        }
    }

    #[test]
    fn set_time_is_checked_and_needs_the_password() {
        let r = root();
        let a = parse("set_time", &json!({"unix": 1_793_000_000}), &r).unwrap();
        assert_eq!(a, Action::SetTime(1_793_000_000));
        assert_eq!(a.level(), Level::Password);
        assert!(parse("set_time", &json!({"unix": 0}), &r).is_err());
        assert!(parse("set_time", &json!({"unix": "soon"}), &r).is_err());
        assert_eq!(utc_text(1_761_696_300), "2025-10-29 00:05");
        assert_eq!(utc_text(951_782_400), "2000-02-29 00:00");
    }

    #[test]
    fn services_exist_and_the_system_is_off_limits() {
        let r = root();
        assert!(parse("restart_service", &json!({"name": "bluetooth"}), &r).is_ok());
        assert!(parse("stop_service", &json!({"name": "dbus"}), &r).unwrap_err().contains("part of the system"));
        assert!(parse("disable_service", &json!({"name": "dbus"}), &r).is_err());
        assert!(parse("start_service", &json!({"name": "nope"}), &r).unwrap_err().contains("no service"));
        assert!(parse("start_service", &json!({"name": "../../bin/sh"}), &r).is_err());
        assert_eq!(parse("restart_service", &json!({"name": "tor"}), &r).unwrap().level(), Level::Allow);
        assert_eq!(parse("stop_service", &json!({"name": "tor"}), &r).unwrap().level(), Level::Password);
        assert_eq!(parse("start_service", &json!({"name": "sshd"}), &r).unwrap().level(), Level::Password);
        assert_eq!(parse("enable_service", &json!({"name": "tor"}), &r).unwrap(), Action::ServiceAtBoot { name: "tor".into(), enable: true });
        assert!(!parse("restart_service", &json!({"name": "tor"}), &r).unwrap().access().sandbox, "services start unconfined");
    }

    #[test]
    fn power_off_and_restart_can_signal_init() {
        // Landlock signal scoping would stop poweroff/reboot from reaching
        // PID 1 ("Operation not permitted"), so they must run unconfined.
        let r = Path::new("/");
        for act in ["poweroff", "reboot"] {
            assert!(!parse(act, &json!({}), r).unwrap().access().sandbox, "{act} must run unconfined");
        }
    }

    #[test]
    fn packages_and_apps() {
        let r = root();
        assert_eq!(parse("install_packages", &json!({"names": ["vlc", "gimp"]}), &r).unwrap(),
                   Action::InstallPackages(vec!["vlc".into(), "gimp".into()]));
        for bad in ["--allow-untrusted", "-X", "http://evil/x.apk", "../x", "a b;c", ""] {
            assert!(parse("install_packages", &json!({"names": [bad]}), &r).is_err(), "{bad}");
        }
        assert!(parse("remove_packages", &json!({"names": ["musl"]}), &r).unwrap_err().contains("part of NexaOS"));
        assert!(parse("remove_packages", &json!({"names": ["linux-firmware-intel"]}), &r).is_err());
        assert!(parse("install_app", &json!({"path": "/home/user/Downloads/x.nexa"}), &r).is_ok());
        for p in ["x.nexa", "/etc/shadow", "/home/user/x.nexa\u{0}"] {
            assert!(parse("install_app", &json!({"path": p}), &r).is_err(), "{p}");
        }
        assert!(parse("uninstall_app", &json!({"id": "../../bin/sh"}), &r).is_err());
        assert_eq!(parse("system_update", &json!({}), &r).unwrap().level(), Level::Password);
    }

    #[test]
    fn android_is_installed_and_removed_with_the_password() {
        let r = root();
        assert_eq!(parse("android_install", &json!({"google": true}), &r).unwrap(), Action::AndroidInstall { google: true });
        assert!(parse("android_install", &json!({}), &r).is_err());
        assert!(parse("android_install", &json!({"google": "yes"}), &r).is_err());
        for (act, level) in [("android_install", Level::Password), ("android_remove", Level::Password),
                             ("android_start", Level::Allow), ("android_stop", Level::Allow), ("android_cancel", Level::Allow)] {
            assert_eq!(parse(act, &json!({"google": false}), &r).unwrap().level(), level, "{act}");
        }
        let a = parse("android_install", &json!({"google": false}), &r).unwrap().access();
        assert!(a.sandbox && a.net == [443] && !a.write.contains(&"/"));
    }

    #[test]
    fn settings_vpn_drives_people() {
        let r = root();
        assert!(parse("write_ai_config", &json!({"data": {"backend": "local", "allow_control": true}}), &r).is_ok());
        assert!(parse("write_ai_config", &json!({"data": {"backend": "evil"}}), &r).is_err());
        assert!(parse("write_ai_config", &json!({"data": {"shell": "/bin/sh"}}), &r).is_err());
        assert!(parse("vpn_up", &json!({"name": "home-vpn"}), &r).is_ok());
        assert!(parse("vpn_up", &json!({"name": "../wg0"}), &r).is_err());
        assert!(parse("vpn_up", &json!({"name": "a-name-much-too-long"}), &r).is_err());
        for k in ["sda", "sdb1", "mmcblk0", "mmcblk0p2"] {
            assert!(valid_kname(k), "{k}");
        }
        for k in ["nvme0n1", "sda/../x", "loop0", "mmcblk0p", "sd1", "vda"] {
            assert!(!valid_kname(k), "{k}");
        }
        assert!(parse("add_user", &json!({"name": "ama", "password": "longenough"}), &r).is_ok());
        assert!(parse("add_user", &json!({"name": "root", "password": "longenough"}), &r).is_err());
        assert!(parse("add_user", &json!({"name": "ama", "password": "x"}), &r).is_err());
        assert!(parse("add_user", &json!({"name": "ama", "full_name": "A:B", "password": "longenough"}), &r).is_err());
        assert!(parse("change_password", &json!({"new_password": "line\nbreak"}), &r).is_err());
        assert_eq!(parse("set_full_name", &json!({"full_name": " Ama Mensah "}), &r).unwrap(), Action::SetFullName("Ama Mensah".into()));
        for n in ["", "  ", "a:b", "a\nroot::0:0::/:/bin/sh", "a,b", "\u{1b}[31m"] {
            assert!(parse("set_full_name", &json!({"full_name": n}), &r).is_err(), "{n:?}");
        }
        assert!(!parse("change_password", &json!({"new_password": "secret1"}), &r).unwrap().describe().contains("secret1"));
    }

    /// A tiny deterministic RNG, so a failure is reproducible from the seed.
    struct Rng(u64);
    impl Rng {
        fn next(&mut self) -> u64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            self.0
        }
        fn below(&mut self, n: usize) -> usize {
            (self.next() % n as u64) as usize
        }
    }

    /// A hostile JSON value: odd scalars, huge/odd strings, nested arrays/objects.
    fn nasty(rng: &mut Rng, depth: u32) -> Value {
        match rng.below(15) {
            0 => Value::Null,
            1 => json!(rng.next() % 2 == 0),
            2 => json!(i64::MIN),
            3 => json!(i64::MAX),
            4 => json!(u64::MAX),
            5 => json!(-1),
            6 => json!(1e308),
            7 => json!(0.5),
            8 => Value::String(String::new()),
            9 => Value::String("../".repeat(1 + rng.below(300))),
            10 => Value::String(format!("x\u{0}y\n\r\t;|&$`{}", rng.next())),
            11 => Value::String("💥🚀ä".repeat(1 + rng.below(200))),
            12 => Value::String("a".repeat(1 + rng.below(5000))),
            13 => {
                if depth > 6 {
                    return Value::Null;
                }
                Value::Array((0..rng.below(5)).map(|_| nasty(rng, depth + 1)).collect())
            }
            _ => {
                if depth > 6 {
                    return Value::Null;
                }
                const KEYS: &[&str] = &["name", "names", "zone", "governor", "percent", "unix", "path", "id",
                    "data", "config", "new_password", "password", "full_name", "admin", "allow_unverified",
                    "backend", "model", "api_key", "allow_control", "require_confirmation", "x", ""];
                let mut m = serde_json::Map::new();
                for _ in 0..rng.below(6) {
                    m.insert(KEYS[rng.below(KEYS.len())].to_string(), nasty(rng, depth + 1));
                }
                Value::Object(m)
            }
        }
    }

    /// The broker runs parse(), then describe()/level()/access() on the result,
    /// in its MAIN process (main.rs `handle`) before spawning any worker. A
    /// panic there crashes the whole privilege service -- a DoS any caller could
    /// trigger with one crafted request. Throw 100k mutated and random argument
    /// shapes at that whole path and assert it only ever returns Ok/Err.
    #[test]
    fn fuzz_parse_never_panics() {
        let r = root();
        const ACTIONS: &[&str] = &["reboot", "poweroff", "suspend", "set_governor", "set_brightness",
            "set_time", "set_timezone", "set_hostname", "bluetooth_unblock", "repair_wifi", "hardware_log",
            "write_ai_config", "start_service", "stop_service", "restart_service", "enable_service",
            "disable_service", "list_services", "update_index", "system_update", "os_update", "update_confirm", "install_packages",
            "remove_packages", "install_app", "uninstall_app", "vpn_list", "vpn_import", "vpn_up", "vpn_down",
            "vpn_remove", "list_drives", "mount_drive", "unmount_drive", "eject_drive", "change_password", "set_full_name",
            "add_user", "remove_user", "not_an_action", "", "set_brightness\u{0}"];
        let seeds = [
            json!({}),
            json!({"governor": "powersave"}),
            json!({"percent": 42.4}),
            json!({"unix": 1_793_000_000}),
            json!({"zone": "Africa/Accra"}),
            json!({"name": "bluetooth"}),
            json!({"names": ["vlc", "gimp"]}),
            json!({"path": "/home/user/x.nexa", "allow_unverified": true}),
            json!({"id": "demo"}),
            json!({"data": {"backend": "local", "model": "m", "api_key": "k", "allow_control": true, "require_confirmation": false}}),
            json!({"name": "home-vpn", "config": "[Interface]\n"}),
            json!({"new_password": "longenough"}),
            json!({"name": "ama", "full_name": "Ama", "password": "longenough", "admin": true}),
        ];

        // Silence the panic hook during the run; capture a message if one fires.
        let caught: std::sync::Arc<std::sync::Mutex<Option<String>>> = Default::default();
        let sink = caught.clone();
        let prev = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |info| {
            *sink.lock().unwrap() = Some(info.to_string());
        }));

        let mut rng = Rng(0x9E3779B97F4A7C15);
        let mut worst: Option<(String, Value)> = None;
        for _ in 0..100_000 {
            let action = ACTIONS[rng.below(ACTIONS.len())].to_string();
            // Half the time mutate a real seed; half the time a fully random object.
            let args = if rng.below(2) == 0 {
                let mut a = seeds[rng.below(seeds.len())].clone();
                if let Value::Object(m) = &mut a {
                    let keys: Vec<String> = m.keys().cloned().collect();
                    if !keys.is_empty() {
                        let k = keys[rng.below(keys.len())].clone();
                        m.insert(k, nasty(&mut rng, 0));
                    } else {
                        m.insert("name".into(), nasty(&mut rng, 0));
                    }
                }
                a
            } else {
                nasty(&mut rng, 0)
            };
            let a2 = args.clone();
            let act = action.clone();
            let rr = r.clone();
            let ok = std::panic::catch_unwind(std::panic::AssertUnwindSafe(move || {
                if let Ok(parsed) = parse(&act, &a2, &rr) {
                    let _ = parsed.describe();
                    let _ = parsed.level();
                    let _ = parsed.access();
                }
            }));
            if ok.is_err() {
                worst = Some((action, args));
                break;
            }
        }
        std::panic::set_hook(prev);
        if let Some((action, args)) = worst {
            panic!("policy::parse path PANICKED on action {action:?} args {args}\n  panic: {:?}", caught.lock().unwrap());
        }
    }

    /// The raw decode layer (what a socket byte stream hits first) must reject
    /// hostile input without panicking or overflowing the stack.
    #[test]
    fn decoder_rejects_hostile_bytes_without_panicking() {
        for bad in [&b"{"[..], b"\xff\xfe", b"[1,2,3", b"\"\x00\"", b"{\"a\":", b"nul", b"1e999999"] {
            let _: Result<Value, _> = serde_json::from_slice(bad); // must not panic
        }
        // Deep nesting must hit serde's recursion limit (Err), not a stack overflow.
        let deep = "[".repeat(100_000);
        assert!(serde_json::from_str::<Value>(&deep).is_err());
    }
}
