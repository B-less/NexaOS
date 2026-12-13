//! When nexa-screen must not act: the screen is locked, or the user
//! pressed Super+Escape ("stop") since Nexa AI's current task began. And
//! the one notice per task that Nexa AI is using the screen.

use std::path::{Path, PathBuf};

pub fn dir() -> Result<PathBuf, String> {
    let run = std::env::var_os("XDG_RUNTIME_DIR").ok_or("XDG_RUNTIME_DIR is not set")?;
    let d = Path::new(&run).join("nexa-screen");
    std::fs::create_dir_all(&d).map_err(|e| format!("{}: {e}", d.display()))?;
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&d, std::fs::Permissions::from_mode(0o700)).ok();
    Ok(d)
}

pub fn stopped() -> bool {
    dir().map(|d| d.join("stopped").exists()).unwrap_or(false)
}

pub fn stop() -> Result<(), String> {
    std::fs::write(dir()?.join("stopped"), b"").map_err(|e| e.to_string())
}

/// A new task: Super+Escape from before doesn't count, and the next action
/// shows the notice again.
pub fn resume() -> Result<(), String> {
    let d = dir()?;
    for f in ["stopped", "announced"] {
        std::fs::remove_file(d.join(f)).ok();
    }
    Ok(())
}

/// A lock screen is up (ours, or swaylock as its fallback): nothing may
/// look at or touch the desktop under it.
pub fn locked_in(proc_root: &Path) -> bool {
    const LOCKERS: &[&str] = &["nexa-locker", "swaylock", "hyprlock"];
    let Ok(rd) = std::fs::read_dir(proc_root) else { return false };
    // A locker that has exited but not been reaped yet (a zombie, "Z" in
    // its stat) no longer covers the screen.
    let zombie = |p: &Path| std::fs::read_to_string(p.join("stat")).ok()
        .and_then(|st| st.rsplit_once(')').map(|(_, rest)| rest.trim_start().starts_with('Z')))
        .unwrap_or(false);
    rd.flatten()
        .filter(|e| e.file_name().to_string_lossy().bytes().all(|b| b.is_ascii_digit()))
        .any(|e| std::fs::read_to_string(e.path().join("comm")).map_or(false, |c| LOCKERS.contains(&c.trim()))
             && !zombie(&e.path()))
}

pub fn check() -> Result<(), String> {
    if locked_in(Path::new("/proc")) {
        return Err("the screen is locked; nothing on it can be read or used".into());
    }
    if stopped() {
        return Err("stopped: you pressed Super+Escape. Ask again to continue".into());
    }
    Ok(())
}

/// Tell the user, once per task, that Nexa AI is using the screen and how
/// to stop it.
pub fn announce(app: &str) {
    let Ok(d) = dir() else { return };
    let marker = d.join("announced");
    if marker.exists() {
        return;
    }
    std::fs::write(&marker, b"").ok();
    let Ok(conn) = dbus::blocking::Connection::new_session() else { return };
    let p = conn.with_proxy("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                            std::time::Duration::from_secs(2));
    let hints: std::collections::HashMap<&str, dbus::arg::Variant<Box<dyn dbus::arg::RefArg>>> = Default::default();
    let body = format!("Nexa AI is using {app} for you. Press Super+Escape to stop it.");
    let _: Result<(u32,), _> = p.method_call("org.freedesktop.Notifications", "Notify",
        ("Nexa AI", 0u32, "nexa-ai", "Nexa AI is using the screen", body.as_str(), Vec::<String>::new(), hints, 6000i32));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_lock_screen_is_noticed() {
        let root = std::env::temp_dir().join(format!("nexa-screen-proc-{}", std::process::id()));
        std::fs::create_dir_all(root.join("12")).unwrap();
        std::fs::write(root.join("12/comm"), "sway\n").unwrap();
        std::fs::create_dir_all(root.join("self")).unwrap();
        assert!(!locked_in(&root));
        std::fs::create_dir_all(root.join("40")).unwrap();
        std::fs::write(root.join("40/comm"), "nexa-locker\n").unwrap();
        assert!(locked_in(&root));
        std::fs::write(root.join("40/stat"), "40 (nexa-locker) Z 1 40 40 0 -1").unwrap();
        assert!(!locked_in(&root), "an exited locker no longer counts");
        std::fs::write(root.join("40/stat"), "40 (nexa-locker) S 1 40 40 0 -1").unwrap();
        assert!(locked_in(&root));
        std::fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn stop_lasts_until_the_next_task() {
        let run = std::env::temp_dir().join(format!("nexa-screen-run-{}", std::process::id()));
        std::fs::create_dir_all(&run).unwrap();
        std::env::set_var("XDG_RUNTIME_DIR", &run);
        resume().unwrap();
        assert!(!stopped());
        stop().unwrap();
        assert!(stopped() && check().unwrap_err().starts_with("stopped"));
        resume().unwrap();
        assert!(!stopped());
        std::fs::remove_dir_all(&run).ok();
    }
}
