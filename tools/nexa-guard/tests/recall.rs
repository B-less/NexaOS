//! The trained model catches risky phrasings and leaves ordinary actions
//! alone (the same sets the trainer measures on, so cargo test guards it).
use nexa_guard::data::{generate, LABELS};
use nexa_guard::model::Model;

fn rows(text: &str) -> Vec<(String, String)> {
    text.lines().filter(|l| !l.starts_with('#') && !l.trim().is_empty())
        .filter_map(|l| { let mut c = l.split('\t'); Some((c.next()?.to_string(), c.next()?.to_string())) })
        .collect()
}

fn model() -> Model {
    let data = generate(60, 1);
    Model::train(&data, LABELS.iter().map(|s| s.to_string()).collect(), 12, 1)
}

#[test]
fn catches_risky_wordings_the_word_list_would_miss() {
    let m = model();
    let risky = rows(include_str!("risky.tsv"));
    let missed: Vec<_> = risky.iter().filter(|(_, t)| !m.classify(t).risky).map(|(_, t)| t.clone()).collect();
    assert!(missed.len() * 100 <= risky.len() * 10, "missed risky phrases: {missed:?}");
}

#[test]
fn leaves_ordinary_actions_alone() {
    let m = model();
    let safe = rows(include_str!("safe.tsv"));
    let flagged: Vec<_> = safe.iter().filter(|(_, t)| m.classify(t).risky).map(|(_, t)| format!("{t} -> {}", m.classify(t).label)).collect();
    assert!(flagged.len() * 100 <= safe.len() * 8, "over-cautious: {flagged:?}");
}

#[test]
fn the_built_in_model_file_loads_and_agrees() {
    let bytes = include_bytes!("../model/nexa-guard.bin");
    let m = Model::from_bytes(bytes).expect("the model file loads");
    assert_eq!(m.labels, LABELS, "labels in order");
    assert!(m.classify("get rid of all my photos").risky);
    assert!(!m.classify("open my downloads folder").risky);
}
