//! nexa-guard: NexaOS's tiny safety model. Given a short phrase — a
//! request, or the label of a button Nexa AI is about to press — it says
//! whether the action would spend money, send a message to others, delete
//! data, or change a security setting, and which of those. About 0.5 MB, a
//! fraction of a millisecond, no download.
//!
//! It never decides on its own to let something through: Nexa AI asks the
//! user before a risky action whenever EITHER its own word list OR this
//! model says risky, so the model only ever adds caution.

pub mod data;
pub mod model;

pub use model::{Model, Verdict};

#[cfg(feature = "builtin")]
pub fn builtin() -> &'static Model {
    use std::sync::OnceLock;
    static M: OnceLock<Model> = OnceLock::new();
    M.get_or_init(|| Model::from_bytes(include_bytes!("../model/nexa-guard.bin")).expect("the built-in safety model is damaged"))
}
