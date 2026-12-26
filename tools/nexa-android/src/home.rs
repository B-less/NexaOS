//! Removing Android from someone's home, as root (Android's files belong to
//! users that only exist inside it). Their home is theirs to rearrange, so no
//! step of the way there may be a link: otherwise `~/.local/share` pointing
//! at a folder of the system would have root empty that.

use crate::err;
use std::ffi::CString;
use std::fs;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::path::{Path, PathBuf};

/// A mount at or below `dir`.
pub fn mounted_under(mounts: &str, dir: &str) -> Option<String> {
    let dir = dir.trim_end_matches('/');
    mounts.lines().filter_map(|l| l.split_whitespace().nth(1)).map(|m| m.replace("\\040", " "))
        .find(|m| m == dir || m.strip_prefix(dir).is_some_and(|r| r.starts_with('/')))
}

/// `dir`/a/b/c opened one real folder at a time. None: it isn't there.
fn walk(dir: &Path, steps: &[&str]) -> Result<Option<OwnedFd>, String> {
    let c = |s: &str| CString::new(s).map_err(|e| e.to_string());
    let flags = libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC | libc::O_RDONLY;
    let mut at: Option<OwnedFd> = None;
    for step in std::iter::once(&*dir.to_string_lossy()).chain(steps.iter().copied()) {
        let name = c(step)?;
        // SAFETY: openat with a valid path; the descriptor is owned right away.
        let fd = unsafe { libc::openat(at.as_ref().map_or(libc::AT_FDCWD, |f| f.as_raw_fd()), name.as_ptr(), flags) };
        if fd < 0 {
            let e = std::io::Error::last_os_error();
            return if e.kind() == std::io::ErrorKind::NotFound { Ok(None) } else { Err(err(&format!("{step} isn't an ordinary folder"), e)) };
        }
        at = Some(unsafe { OwnedFd::from_raw_fd(fd) });
    }
    Ok(at)
}

fn home_of(uid: u32, passwd: &str) -> Option<PathBuf> {
    passwd.lines().map(|l| l.split(':').collect::<Vec<_>>())
        .find(|f| f.len() > 5 && f[2].parse() == Ok(uid)).map(|f| PathBuf::from(f[5])).filter(|h| h.is_absolute())
}

pub fn forget(uid: u32, mounts: &str) -> Result<(), String> {
    let passwd = fs::read_to_string("/etc/passwd").map_err(|e| e.to_string())?;
    clear(&home_of(uid, &passwd).ok_or("there's no such person")?, mounts)
}

/// What the apps saved, and their icons on the home screen.
fn clear(home: &Path, mounts: &str) -> Result<(), String> {
    if let Some(m) = mounted_under(mounts, &home.join(".local/share/waydroid").to_string_lossy()) {
        return Err(format!("Android is still running ({m}). Restart, then remove it."));
    }
    let Some(share) = walk(home, &[".local", "share"])? else { return Ok(()) };
    // Through the folder we hold, not its name, which may point elsewhere by now.
    let here = PathBuf::from(format!("/proc/self/fd/{}", share.as_raw_fd()));
    match fs::remove_dir_all(here.join("waydroid")) {
        Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(err("couldn't remove what the Android apps saved", e)),
        _ => {}
    }
    if let Some(apps) = walk(home, &[".local", "share", "applications"])? {
        let here = PathBuf::from(format!("/proc/self/fd/{}", apps.as_raw_fd()));
        for e in fs::read_dir(&here).into_iter().flatten().flatten() {
            let n = e.file_name().to_string_lossy().into_owned();
            if n == "Waydroid.desktop" || (n.starts_with("waydroid.") && n.ends_with(".desktop")) {
                let _ = fs::remove_file(here.join(n));
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    fn dir(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("nexa-android-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn android_goes_and_the_rest_stays() {
        let d = dir("home");
        let share = d.join(".local/share");
        for p in ["waydroid/data/app", "applications", "notes"] {
            fs::create_dir_all(share.join(p)).unwrap();
        }
        for f in ["waydroid/data/app/x", "applications/waydroid.org.a.desktop", "applications/Waydroid.desktop", "applications/mine.desktop", "notes/n"] {
            fs::write(share.join(f), "").unwrap();
        }
        clear(&d, "").unwrap();
        assert!(!share.join("waydroid").exists());
        assert_eq!(fs::read_dir(share.join("applications")).unwrap().count(), 1);
        assert!(share.join("applications/mine.desktop").exists() && share.join("notes/n").exists());
        clear(&d, "").unwrap();
        fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn a_link_on_the_way_is_refused() {
        let (d, system) = (dir("link"), dir("system"));
        fs::create_dir_all(system.join("share/waydroid")).unwrap();
        fs::write(system.join("share/waydroid/important"), "").unwrap();
        symlink(&system, d.join(".local")).unwrap();
        assert!(clear(&d, "").is_err());
        assert!(system.join("share/waydroid/important").exists());
        // and a link in place of Android's own folder is only unlinked
        fs::remove_file(d.join(".local")).unwrap();
        fs::create_dir_all(d.join(".local/share")).unwrap();
        symlink(system.join("share/waydroid"), d.join(".local/share/waydroid")).unwrap();
        let _ = clear(&d, "");
        assert!(system.join("share/waydroid/important").exists());
        fs::remove_dir_all(&d).unwrap();
        fs::remove_dir_all(&system).unwrap();
    }

    #[test]
    fn nothing_under_a_mount() {
        let m = "/dev/loop1 /var/lib/waydroid/rootfs ext4 ro 0 0\n";
        assert!(mounted_under(m, "/var/lib/waydroid").is_some());
        assert!(mounted_under(m, "/var/lib/way").is_none());
        assert!(clear(Path::new("/home/x"), "a /home/x/.local/share/waydroid/data ext4 rw 0 0\n").is_err());
    }

    #[test]
    fn whose_home() {
        let p = "root:x:0:0:root:/root:/bin/sh\nuser:x:1000:1000:Ama:/home/user:/bin/bash\n";
        assert_eq!(home_of(1000, p), Some("/home/user".into()));
        assert_eq!(home_of(1001, p), None);
    }
}
