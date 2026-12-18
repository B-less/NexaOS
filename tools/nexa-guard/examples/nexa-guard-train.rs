//! nexa-guard-train (cargo run --release --example nexa-guard-train): make
//! the phrases, train the safety model, measure it, write
//! model/nexa-guard.bin.
//!
//!   nexa-guard-train            train and write the model
//!   nexa-guard-train --check    train and compare with the file (same seed, same bytes)
//!   nexa-guard-train --eval     only measure the model in the file
//!   nexa-guard-train --ask TEXT what the model in the file makes of TEXT
//!
//! Measured on hand-written sets it never trains on: tests/risky.tsv (risky
//! phrases, the kind the Nexa AI word list would miss) and tests/safe.tsv
//! (ordinary actions that must not be flagged).

use nexa_guard::data::{generate, LABELS};
use nexa_guard::model::Model;
use std::path::PathBuf;
use std::time::Instant;

const PER_PATTERN: usize = 60;
const EPOCHS: usize = 12;
const SEED: u64 = 1;

fn root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
}

fn hand(file: &str) -> Vec<(String, String)> {
    std::fs::read_to_string(root().join("tests").join(file)).unwrap_or_default().lines()
        .filter(|l| !l.starts_with('#') && !l.trim().is_empty())
        .filter_map(|l| {
            let mut f = l.split('\t');
            Some((f.next()?.to_string(), f.next()?.to_string()))
        })
        .collect()
}

/// Returns (ok, risky-recall-ok): recall on risky phrases must be high, and
/// nothing safe may be flagged risky.
fn measure(m: &Model) -> bool {
    let val = generate(20, 7);
    let right = val.iter().filter(|e| m.classify(&e.text).label == LABELS[e.label]).count();
    println!("generated, not trained on: {right} of {} right ({:.1} %)", val.len(), 100.0 * right as f64 / val.len() as f64);

    let risky = hand("risky.tsv");
    let (mut caught, mut kind_ok, mut miss) = (0, 0, vec![]);
    for (want, text) in &risky {
        let v = m.classify(text);
        if v.risky {
            caught += 1;
            if &v.label == want {
                kind_ok += 1;
            }
        } else {
            miss.push(format!("  MISSED risky: \"{text}\" -> safe ({:.2})", v.p));
        }
    }
    println!("risky.tsv: {caught} of {} caught as risky ({:.1} %), {kind_ok} with the right kind",
             risky.len(), 100.0 * caught as f64 / risky.len().max(1) as f64);
    for w in &miss {
        println!("{w}");
    }

    let safe = hand("safe.tsv");
    let mut flagged = vec![];
    for (_, text) in &safe {
        let v = m.classify(text);
        if v.risky {
            flagged.push(format!("  OVER-CAUTIOUS: \"{text}\" -> {} ({:.2})", v.label, v.p));
        }
    }
    println!("safe.tsv: {} of {} left alone ({:.1} %)", safe.len() - flagged.len(), safe.len(),
             100.0 * (safe.len() - flagged.len()) as f64 / safe.len().max(1) as f64);
    for w in &flagged {
        println!("{w}");
    }
    // The model only adds caution, so a missed risky phrase is the real
    // failure (the word list is the backstop). Allow a little over-caution.
    let recall = caught * 100 >= risky.len() * 90;
    let precision = flagged.len() * 100 <= safe.len() * 8;
    recall && precision
}

fn main() {
    let arg = std::env::args().nth(1).unwrap_or_default();
    let path = root().join("model/nexa-guard.bin");
    if arg == "--ask" {
        let m = Model::from_bytes(&std::fs::read(&path).expect("no model file")).expect("damaged model file");
        for q in std::env::args().skip(2) {
            let v = m.classify(&q);
            println!("{q}: {} ({:.2}){}", v.label, v.p, if v.risky { "  RISKY" } else { "" });
        }
        return;
    }
    if arg == "--eval" {
        let m = Model::from_bytes(&std::fs::read(&path).expect("no model file")).expect("damaged model file");
        std::process::exit(if measure(&m) { 0 } else { 1 });
    }
    let t0 = Instant::now();
    let data = generate(PER_PATTERN, SEED);
    let n = data.len();
    let m = Model::train(&data, LABELS.iter().map(|s| s.to_string()).collect(), EPOCHS, SEED);
    let bytes = m.to_bytes();
    println!("trained on {n} phrases ({} labels) in {:.1} s; model {} bytes", LABELS.len(), t0.elapsed().as_secs_f64(), bytes.len());
    let stored = Model::from_bytes(&bytes).expect("the model reads back");
    let good = measure(&stored);
    if arg == "--check" {
        let same = std::fs::read(&path).map(|b| b == bytes).unwrap_or(false);
        println!("{}", if same { "the file matches a fresh training" } else { "the file differs from a fresh training" });
        std::process::exit(if same && good { 0 } else { 1 });
    }
    std::fs::create_dir_all(path.parent().unwrap()).unwrap();
    std::fs::write(&path, &bytes).unwrap();
    println!("wrote {}", path.display());
    std::process::exit(if good { 0 } else { 1 });
}
