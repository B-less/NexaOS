//! The initramfs's part: each NexaOS image has its own layer of system
//! changes on the saved-files partition (system-<id>, see
//! common/nexa_common/persist.py). A newer image starts a new layer; what the
//! person set up is carried into it from the one before, which is kept so
//! going back to the older NexaOS finds everything as it was.

use std::collections::BTreeSet;
use std::fs;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};

/// Settings people change, copied from the old layer if they changed them.
pub const CARRY: &[&str] = &[
    "etc/hostname", "etc/hosts", "etc/timezone", "etc/localtime", "etc/adjtime", "etc/conf.d/hwclock",
    "etc/nexa-ai", "etc/nexa/keys", "etc/nexa/login-required", "etc/wireguard", "var/lib/iwd", "var/lib/bluetooth", "root",
];

/// Choose (and make) the layer for image `id`; returns its folder.
pub fn open(persist: &Path, id: &str, lower: &Path) -> Result<PathBuf, String> {
    if id.is_empty() || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') {
        return Err("bad image id".into());
    }
    let name = format!("system-{id}");
    let dir = persist.join(&name);
    let fresh = !dir.join("upper").is_dir();
    let read = |f: &str| fs::read_to_string(persist.join(f)).map(|s| s.trim().to_string()).unwrap_or_default();
    let mut last = read("last-system");
    if !persist.join(&last).join("upper").is_dir() || !last.starts_with("system-") {
        last = newest_other(persist, &name).unwrap_or_default();
    }
    for sub in ["upper", "work"] {
        fs::create_dir_all(dir.join(sub)).map_err(|e| format!("couldn't make {name}: {e}"))?;
    }
    let mut previous = read("previous-system");
    if !last.is_empty() && last != name {
        if fresh {
            for problem in carry(&persist.join(&last).join("upper"), lower, &dir.join("upper")) {
                eprintln!("nexa-update: {problem}");
            }
        }
        previous = last;
        let _ = fs::write(persist.join("previous-system"), &previous);
    }
    let _ = fs::write(persist.join("last-system"), &name);
    for entry in fs::read_dir(persist).into_iter().flatten().flatten() {
        let n = entry.file_name().to_string_lossy().into_owned();
        if n.starts_with("system-") && n != name && n != previous {
            let _ = fs::remove_dir_all(entry.path());
        }
    }
    Ok(dir)
}

fn newest_other(persist: &Path, name: &str) -> Option<String> {
    fs::read_dir(persist).ok()?.flatten()
        .filter_map(|e| {
            let n = e.file_name().to_string_lossy().into_owned();
            let t = e.path().join("upper").metadata().ok()?.modified().ok()?;
            (n.starts_with("system-") && n != name).then_some((t, n))
        })
        .max()
        .map(|(_, n)| n)
}

/// Copy what the person set up from the old layer (`old`, over an older
/// image) into the new one (`new`, over `lower`). Returns what failed.
pub fn carry(old: &Path, lower: &Path, new: &Path) -> Vec<String> {
    let mut problems = Vec::new();
    let mut note = |r: std::io::Result<()>, what: &str| {
        if let Err(e) = r {
            problems.push(format!("couldn't carry over {what}: {e}"));
        }
    };
    for rel in CARRY {
        note(copy(&old.join(rel), &new.join(rel), lower, rel), rel);
    }
    // Services switched on since: links in runlevels, if the service still exists.
    for level in ["boot", "default", "sysinit"] {
        for e in fs::read_dir(old.join("etc/runlevels").join(level)).into_iter().flatten().flatten() {
            let n = e.file_name();
            if e.path().is_symlink() && lower.join("etc/init.d").join(&n).exists() {
                let rel = format!("etc/runlevels/{level}/{}", n.to_string_lossy());
                note(copy(&e.path(), &new.join(&rel), lower, &rel), &rel);
            }
        }
    }
    // Apps installed from a file or the store (their registry lists every file).
    for e in fs::read_dir(old.join("var/lib/nexa-packages")).into_iter().flatten().flatten() {
        let rel = format!("var/lib/nexa-packages/{}", e.file_name().to_string_lossy());
        if lower.join(&rel).exists() {
            continue; // part of NexaOS itself: the new image's version
        }
        let paths: Vec<String> = fs::read(e.path()).ok()
            .and_then(|b| serde_json::from_slice::<serde_json::Value>(&b).ok())
            .and_then(|v| v["paths"].as_array().map(|a| a.iter().filter_map(|p| p.as_str().map(String::from)).collect()))
            .unwrap_or_default();
        for p in paths.iter().filter(|p| !p.split('/').any(|c| c == "..")) {
            let p = p.trim_start_matches('/');
            note(copy(&old.join(p), &new.join(p), lower, p), p);
        }
        note(copy(&e.path(), &new.join(&rel), lower, &rel), &rel);
    }
    note(users(old, lower, new), "users and passwords");
    note(packages(old, lower, new), "the list of installed packages");
    problems
}

/// Copy a file, link or folder that exists in the old layer. Overlay
/// deletion marks (character devices) are left behind.
fn copy(from: &Path, to: &Path, lower: &Path, rel: &str) -> std::io::Result<()> {
    let Ok(meta) = from.symlink_metadata() else { return Ok(()) };
    let kind = meta.file_type();
    if !(kind.is_dir() || kind.is_file() || kind.is_symlink()) {
        return Ok(());
    }
    parents(to, lower, rel)?;
    if kind.is_dir() {
        fs::create_dir_all(to)?;
        attributes(to, &meta)?;
        for e in fs::read_dir(from)? {
            let n = e?.file_name();
            copy(&from.join(&n), &to.join(&n), lower, &format!("{rel}/{}", n.to_string_lossy()))?;
        }
        return Ok(());
    }
    if to.symlink_metadata().is_ok() {
        fs::remove_file(to)?;
    }
    if kind.is_symlink() {
        std::os::unix::fs::symlink(fs::read_link(from)?, to)?;
        std::os::unix::fs::lchown(to, Some(meta.uid()), Some(meta.gid())).or_else(ignore_unprivileged)
    } else {
        fs::copy(from, to)?;
        attributes(to, &meta)
    }
}

/// Folders above `to`, with the owner and mode the image gives them.
fn parents(to: &Path, lower: &Path, rel: &str) -> std::io::Result<()> {
    let parts: Vec<&str> = rel.split('/').collect();
    let mut root = to.to_path_buf();
    for _ in 0..parts.len() {
        root.pop();
    }
    let mut dir = PathBuf::new();
    for part in &parts[..parts.len() - 1] {
        dir.push(part);
        let target = root.join(&dir);
        if !target.is_dir() {
            fs::create_dir(&target)?;
            if let Ok(meta) = lower.join(&dir).metadata() {
                attributes(&target, &meta)?;
            }
        }
    }
    Ok(())
}

fn ignore_unprivileged(e: std::io::Error) -> std::io::Result<()> {
    // Tests run as an ordinary user; the initramfs runs as root.
    if e.kind() == std::io::ErrorKind::PermissionDenied { Ok(()) } else { Err(e) }
}

fn attributes(path: &Path, meta: &fs::Metadata) -> std::io::Result<()> {
    std::os::unix::fs::chown(path, Some(meta.uid()), Some(meta.gid())).or_else(ignore_unprivileged)?;
    fs::set_permissions(path, fs::Permissions::from_mode(meta.mode() & 0o7777))
}

fn name_of(line: &str) -> &str {
    line.split(':').next().unwrap_or("")
}

fn field(line: &str, i: usize) -> &str {
    line.split(':').nth(i).unwrap_or("")
}

/// Accounts, passwords and groups: the new image's, plus the people added,
/// their passwords (and root's) and their groups.
fn users(old: &Path, lower: &Path, new: &Path) -> std::io::Result<()> {
    if !["etc/passwd", "etc/shadow", "etc/group"].iter().any(|f| old.join(f).is_file()) {
        return Ok(());
    }
    let read = |root: &Path, f: &str| -> Vec<String> {
        fs::read_to_string(root.join(f)).unwrap_or_default().lines().map(String::from).collect()
    };
    // What the old system saw: its layer's copy, else the new image's.
    let was = |f: &str| if old.join(f).is_file() { read(old, f) } else { read(lower, f) };
    let person = |line: &str| field(line, 2).parse::<u32>().is_ok_and(|uid| (1000..60000).contains(&uid));
    let old_passwd = was("etc/passwd");
    let people: BTreeSet<String> = old_passwd.iter().filter(|l| person(l)).map(|l| name_of(l).to_string()).collect();

    let merge = |base: Vec<String>, theirs: Vec<String>, keep_theirs: &dyn Fn(&str) -> bool| {
        let mut out: Vec<String> = base.iter()
            .map(|l| match theirs.iter().find(|t| name_of(t) == name_of(l)) {
                Some(t) if keep_theirs(name_of(l)) => t.clone(),
                _ => l.clone(),
            })
            .collect();
        out.extend(theirs.into_iter().filter(|t| !base.iter().any(|b| name_of(b) == name_of(t))));
        out
    };
    let passwd = merge(read(lower, "etc/passwd"), old_passwd, &|n| people.contains(n) || n == "root");
    let shadow = merge(read(lower, "etc/shadow"), was("etc/shadow"), &|n| people.contains(n) || n == "root");

    let base_group = read(lower, "etc/group");
    let old_group = was("etc/group");
    let mut group: Vec<String> = base_group.iter()
        .map(|l| {
            let Some(t) = old_group.iter().find(|t| name_of(t) == name_of(l)) else { return l.clone() };
            // A person's own group keeps its number; the others only gain people.
            if people.contains(name_of(l)) {
                return t.clone();
            }
            let mut members: Vec<&str> = field(l, 3).split(',').filter(|m| !m.is_empty()).collect();
            for m in field(t, 3).split(',').filter(|m| people.contains(*m)) {
                if !members.contains(&m) {
                    members.push(m);
                }
            }
            format!("{}:{}:{}:{}", name_of(l), field(l, 1), field(l, 2), members.join(","))
        })
        .collect();
    group.extend(old_group.iter().filter(|t| !base_group.iter().any(|b| name_of(b) == name_of(t))).cloned());

    for (file, lines) in [("etc/passwd", passwd), ("etc/shadow", shadow), ("etc/group", group)] {
        let to = new.join(file);
        parents(&to, lower, file)?;
        fs::write(&to, lines.join("\n") + "\n")?;
        if let Ok(meta) = lower.join(file).metadata() {
            attributes(&to, &meta)?;
        }
    }
    Ok(())
}

/// Packages added with apk aren't in the new image: their names are listed
/// for Settings > Updates to install again (that needs the internet).
fn packages(old: &Path, lower: &Path, new: &Path) -> std::io::Result<()> {
    let words = |p: PathBuf| -> BTreeSet<String> {
        fs::read_to_string(p).unwrap_or_default().split_whitespace().map(String::from).collect()
    };
    let base = words(lower.join("etc/apk/world"));
    let mut extra: BTreeSet<String> = words(old.join(REINSTALL));
    extra.extend(words(old.join("etc/apk/world")));
    let extra: Vec<String> = extra.into_iter().filter(|p| !base.contains(p)).collect();
    if extra.is_empty() {
        return Ok(());
    }
    let to = new.join(REINSTALL);
    parents(&to, lower, REINSTALL)?;
    fs::write(to, extra.join("\n") + "\n")
}

pub const REINSTALL: &str = "var/lib/nexa-update/reinstall";

#[cfg(test)]
mod tests {
    use super::*;

    fn tree(name: &str, files: &[(&str, &str)]) -> PathBuf {
        let d = std::env::temp_dir().join(format!("nexa-update-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        for (f, text) in files {
            let p = d.join(f);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(p, text).unwrap();
        }
        d
    }

    #[test]
    fn what_was_set_up_moves_to_the_new_image() {
        let lower = tree("lower", &[
            ("etc/passwd", "root:x:0:0::/root:/bin/sh\nuser:x:1000:1000::/home/user:/bin/sh\nnewsvc:x:90:90::/:/sbin/nologin\n"),
            ("etc/shadow", "root:*:1::::::\nuser::1::::::\nnewsvc:!:1::::::\n"),
            ("etc/group", "root:x:0:\nwheel:x:10:user\nvideo:x:27:user\nuser:x:1000:\nnewsvc:x:90:\n"),
            ("etc/apk/world", "alpine-base\nsway\n"),
            ("etc/hostname", "nexaos\n"),
        ]);
        let old = tree("old", &[
            ("etc/passwd", "root:x:0:0::/root:/bin/sh\nuser:x:1000:1000:Kofi:/home/user:/bin/sh\nama:x:1001:1001::/home/ama:/bin/sh\n"),
            ("etc/shadow", "root:$6$r:1::::::\nuser:$6$k:1::::::\nama:$6$a:1::::::\n"),
            ("etc/group", "root:x:0:\nwheel:x:10:user,ama\nuser:x:1000:\nama:x:1001:\n"),
            ("etc/apk/world", "alpine-base\ngimp\nsway\n"),
            ("etc/hostname", "kofis-pc\n"),
            ("var/lib/iwd/Home.psk", "[Security]\nPassphrase=secret\n"),
            ("etc/fstab", "not carried\n"),
            ("var/lib/nexa-packages/calc.json", r#"{"paths": ["/usr/local/bin/calc", "/usr/local/lib/nexa-calc", "/../etc/evil"]}"#),
            ("usr/local/bin/calc", "#!/bin/sh\n"),
            ("usr/local/lib/nexa-calc/main", "x"),
        ]);
        let new = tree("new", &[]);
        assert_eq!(carry(&old, &lower, &new), Vec::<String>::new());
        let read = |f: &str| fs::read_to_string(new.join(f)).unwrap_or_default();
        assert_eq!(read("etc/hostname"), "kofis-pc\n");
        assert!(read("var/lib/iwd/Home.psk").contains("secret"));
        assert!(!new.join("etc/fstab").exists(), "only what people set up");
        assert!(read("etc/passwd").contains("Kofi") && read("etc/passwd").contains("ama:x:1001") && read("etc/passwd").contains("newsvc"));
        assert!(read("etc/shadow").contains("user:$6$k") && read("etc/shadow").contains("root:$6$r") && read("etc/shadow").contains("ama:$6$a") && read("etc/shadow").contains("newsvc:!"));
        assert!(read("etc/group").contains("wheel:x:10:user,ama\n") && read("etc/group").contains("video:x:27:user\n") && read("etc/group").contains("newsvc"));
        assert_eq!(read(REINSTALL), "gimp\n");
        assert_eq!(read("usr/local/lib/nexa-calc/main"), "x");
        assert!(new.join("usr/local/bin/calc").exists() && new.join("var/lib/nexa-packages/calc.json").exists());
    }

    #[test]
    fn a_layer_per_image_keeping_the_one_before() {
        let lower = tree("lower2", &[("etc/hostname", "nexaos\n")]);
        let persist = tree("persist", &[("system-1-1/upper/etc/hostname", "mine\n"), ("system-0-0/upper/x", "")]);
        fs::write(persist.join("last-system"), "system-1-1").unwrap();
        let two = open(&persist, "2-2", &lower).unwrap();
        assert_eq!(fs::read_to_string(two.join("upper/etc/hostname")).unwrap(), "mine\n");
        assert!(persist.join("system-1-1").exists(), "kept to go back to");
        assert!(!persist.join("system-0-0").exists(), "older ones go");
        // a second start of the same image keeps the one before
        fs::write(two.join("upper/etc/hostname"), "renamed\n").unwrap();
        open(&persist, "2-2", &lower).unwrap();
        assert!(persist.join("system-1-1").exists());
        // going back: the old layer as it was, nothing copied over it
        let one = open(&persist, "1-1", &lower).unwrap();
        assert_eq!(fs::read_to_string(one.join("upper/etc/hostname")).unwrap(), "mine\n");
        assert!(persist.join("system-2-2").exists());
        assert!(open(&persist, "../x", &lower).is_err());
    }
}
