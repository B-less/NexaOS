//! The whole download, as root in a container, from a small server on this
//! computer: `sh scripts/test-android.sh`. Skipped elsewhere: it needs root,
//! and a pretend `waydroid` and `rc-service` in the PATH.
use serde_json::Value;
use std::io::{BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, atomic::{AtomicUsize, Ordering}};
use std::{fs, thread, time::Duration};

/// Files of `dir`, with byte ranges; the first big one stops half-way.
fn serve(dir: PathBuf, cuts: Arc<AtomicUsize>) -> u16 {
    let l = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = l.local_addr().unwrap().port();
    thread::spawn(move || for mut s in l.incoming().flatten() {
        let (dir, cuts) = (dir.clone(), cuts.clone());
        thread::spawn(move || {
            let mut r = BufReader::new(s.try_clone().unwrap());
            let (mut path, mut from, mut line) = (String::new(), 0u64, String::new());
            while r.read_line(&mut line).unwrap_or(0) > 2 {
                if let Some(p) = line.strip_prefix("GET ") { path = p.split(' ').next().unwrap().into(); }
                if let Some(x) = line.to_lowercase().strip_prefix("range: bytes=") { from = x.trim().trim_end_matches('-').parse().unwrap(); }
                line.clear();
            }
            let Ok(mut f) = fs::File::open(dir.join(path.trim_start_matches('/'))) else {
                let _ = s.write_all(b"HTTP/1.1 404 No\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                return;
            };
            let n = f.metadata().unwrap().len();
            let head = if from > 0 { format!("HTTP/1.1 206 P\r\nContent-Range: bytes {from}-{}/{n}\r\n", n - 1) } else { "HTTP/1.1 200 OK\r\n".into() };
            let _ = write!(s, "{head}Content-Length: {}\r\nConnection: close\r\n\r\n", n - from);
            f.seek(SeekFrom::Start(from)).unwrap();
            let mut left = n - from;
            if path.ends_with("system.zip") && cuts.load(Ordering::SeqCst) > 0 {
                cuts.fetch_sub(1, Ordering::SeqCst);
                left /= 2;
            }
            let mut buf = vec![0; 1 << 16];
            while left > 0 {
                let want = buf.len().min(left as usize);
                let got = f.read(&mut buf[..want]).unwrap();
                if s.write_all(&buf[..got]).is_err() { return; }
                left -= got as u64;
                thread::sleep(Duration::from_millis(5));
            }
        });
    });
    port
}

fn android(root: &Path, port: u16, args: &[&str]) -> (bool, Value) {
    let o = Command::new(env!("CARGO_BIN_EXE_nexa-android")).args(args)
        .env("NEXA_ANDROID_KEEP", root.join("keep")).env("NEXA_ANDROID_RUN", root.join("run")).env("NEXA_ANDROID_WAYDROID", root.join("waydroid"))
        .env("NEXA_ANDROID_EXTRA", root.join("extra/images")).env("NEXA_ANDROID_CHANNELS", format!("http://127.0.0.1:{port}")).output().unwrap();
    (o.status.success(), serde_json::from_slice(&o.stdout).unwrap_or_else(|_| panic!("{}", String::from_utf8_lossy(&o.stderr))))
}

fn sha(p: &Path) -> String {
    String::from_utf8(Command::new("sha256sum").arg(p).output().unwrap().stdout).unwrap()[..64].into()
}

#[test]
fn download_resume_refuse_remove() {
    if std::env::var_os("NEXA_ANDROID_E2E").is_none() { return; }
    let root = std::env::temp_dir().join("nexa-android-e2e");
    let www = root.join("www");
    let _ = fs::remove_dir_all(&root);
    let arch = if cfg!(target_arch = "aarch64") { "arm64" } else { "x86_64" };
    let lists = [www.join(format!("system/lineage/waydroid_{arch}")), www.join(format!("vendor/waydroid_{arch}"))];
    for d in &lists { fs::create_dir_all(d).unwrap(); }
    let cuts = Arc::new(AtomicUsize::new(1));
    let port = serve(www.clone(), cuts.clone());
    let zip = |name: &str, bytes: usize, list: PathBuf| {
        let mut noise = vec![0; bytes];
        fs::File::open("/dev/urandom").unwrap().read_exact(&mut noise).unwrap();
        fs::write(www.join(format!("{name}.img")), &noise).unwrap();
        let z = www.join(format!("{name}.zip"));
        assert!(Command::new("zip").arg("-jq").arg(&z).arg(www.join(format!("{name}.img"))).status().unwrap().success());
        let sum = sha(&z);
        fs::write(&list, format!(r#"{{"response":[{{"datetime":7,"filename":"x","id":"{sum}","size":{},"url":"http://127.0.0.1:{port}/{name}.zip","version":"20.0"}}]}}"#, fs::metadata(&z).unwrap().len())).unwrap();
    };
    zip("system", 24 << 20, lists[0].join("VANILLA.json"));
    zip("vendor", 2 << 20, lists[1].join("MAINLINE.json"));

    // The line goes dead half-way (curl itself doesn't try a cut one again).
    let (ok, v) = android(&root, port, &["install", "plain"]);
    assert!(!ok && v["error"].as_str().unwrap().contains("continues where it left off"), "{v}");
    let part = fs::read_dir(root.join("keep/download")).unwrap().next().unwrap().unwrap().metadata().unwrap().len();
    assert!(part > 1 << 20, "what came is kept: {part}");
    let (_, v) = android(&root, port, &["status"]);
    assert!(v["installed"] == false && v["work"]["state"] == "failed" && v["work"]["running"] == false, "{v}");

    // Paused by the owner.
    let r2 = root.clone();
    let t = thread::spawn(move || android(&r2, port, &["install", "plain"]));
    let mut seen = Value::Null;
    for _ in 0..200 {
        seen = android(&root, port, &["status"]).1["work"].clone();
        if seen["state"] == "downloading" && seen["done"].as_u64() > Some(part) { break; }
        thread::sleep(Duration::from_millis(20));
    }
    assert!(seen["running"] == true && seen["total"].as_u64() > Some(20 << 20), "progress: {seen}");
    android(&root, port, &["cancel"]);
    let (ok, _) = t.join().unwrap();
    assert!(!ok);
    assert_eq!(android(&root, port, &["status"]).1["work"]["state"], "cancelled");

    // And on, to the end.
    let (ok, v) = android(&root, port, &["install", "plain"]);
    assert!(ok, "{v}");
    for n in ["system", "vendor"] {
        assert_eq!(sha(&root.join(format!("keep/images/{n}.img"))), sha(&www.join(format!("{n}.img"))));
    }
    assert!(!root.join("keep/download").exists());
    let (_, v) = android(&root, port, &["status"]);
    assert!(v["installed"] == true && v["google"] == false && v["size"].as_u64() == Some(26 << 20), "{v}");
    assert!(!android(&root, port, &["install", "google"]).0, "the two kinds aren't mixed");

    // Gone, but not the owner's files beside it.
    fs::create_dir_all(root.join("waydroid/images")).unwrap();
    let (ok, v) = android(&root, port, &["remove", "0"]);
    assert!(ok, "{v}");
    assert!(!root.join("keep").exists() && !root.join("waydroid").exists() && www.exists());

    // Not what the list describes: refused and deleted.
    fs::write(www.join("vendor.zip"), vec![7u8; fs::metadata(www.join("vendor.zip")).unwrap().len() as usize]).unwrap();
    let (ok, v) = android(&root, port, &["install", "plain"]);
    assert!(!ok && v["error"].as_str().unwrap().contains("damaged"), "{v}");
    assert!(!root.join("keep/images/vendor.img").exists());
    fs::remove_dir_all(&root).unwrap();
}
