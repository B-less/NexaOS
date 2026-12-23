//! What is on an app's window, read from its accessibility tree, in a few
//! short lines a small model can read quickly:
//!
//!   [3] switch "Dark mode" off
//!   [4] text field "Search" = "milk"
//!   [5] button "Save" (disabled)
//!
//! Numbers point at the objects (kept in $XDG_RUNTIME_DIR/nexa-screen/
//! elements.json until the next read), so `press 5` needs no pixels.

use crate::atspi::{Bus, Obj};
use std::time::{Duration, Instant};

/// AT-SPI roles (atspi-constants.h, AtspiRole) that matter here.
pub mod role {
    pub const CHECK_BOX: u32 = 7;
    pub const CHECK_MENU_ITEM: u32 = 8;
    pub const COMBO_BOX: u32 = 11;
    pub const ICON: u32 = 26;
    pub const LABEL: u32 = 29;
    pub const LIST_ITEM: u32 = 32;
    pub const MENU: u32 = 33;
    pub const MENU_ITEM: u32 = 35;
    pub const PAGE_TAB: u32 = 37;
    pub const PASSWORD_TEXT: u32 = 40;
    pub const PUSH_BUTTON: u32 = 43;
    pub const RADIO_BUTTON: u32 = 44;
    pub const RADIO_MENU_ITEM: u32 = 45;
    pub const SLIDER: u32 = 51;
    pub const SPIN_BUTTON: u32 = 52;
    pub const STATUS_BAR: u32 = 54;
    pub const TABLE_CELL: u32 = 56;
    pub const TEXT: u32 = 61;
    pub const TOGGLE_BUTTON: u32 = 62;
    pub const PARAGRAPH: u32 = 73;
    pub const ENTRY: u32 = 79;
    pub const HEADING: u32 = 83;
    pub const LINK: u32 = 88;
    pub const TREE_ITEM: u32 = 91;
    pub const STATIC: u32 = 116;
    pub const PUSH_BUTTON_MENU: u32 = 129;
    pub const SWITCH: u32 = 130;
}

/// AT-SPI states (AtspiStateType), as bits of the 64-bit mask.
pub mod state {
    pub const ACTIVE: u64 = 1 << 1;
    pub const CHECKED: u64 = 1 << 4;
    pub const EDITABLE: u64 = 1 << 7;
    pub const ENABLED: u64 = 1 << 8;
    pub const EXPANDED: u64 = 1 << 10;
    pub const FOCUSED: u64 = 1 << 12;
    pub const PRESSED: u64 = 1 << 20;
    pub const SELECTABLE: u64 = 1 << 22;
    pub const SELECTED: u64 = 1 << 23;
    pub const SENSITIVE: u64 = 1 << 24;
    pub const SHOWING: u64 = 1 << 25;
}

/// What an object is to a user, or None when it's only layout.
pub fn kind(role: u32, states: u64, has_action: bool, editable: bool) -> Option<&'static str> {
    use role::*;
    Some(match role {
        PUSH_BUTTON | PUSH_BUTTON_MENU => "button",
        TOGGLE_BUTTON => "toggle",
        SWITCH => "switch",
        CHECK_BOX | CHECK_MENU_ITEM => "checkbox",
        RADIO_BUTTON | RADIO_MENU_ITEM => "option",
        MENU_ITEM | MENU => "menu item",
        COMBO_BOX => "dropdown",
        PAGE_TAB => "tab",
        LINK => "link",
        SLIDER => "slider",
        SPIN_BUTTON => "number field",
        PASSWORD_TEXT => "password field",
        TEXT | ENTRY if editable || states & state::EDITABLE != 0 => "text field",
        LIST_ITEM | TABLE_CELL | TREE_ITEM if has_action || states & state::SELECTABLE != 0 => "item",
        ICON if has_action => "icon",
        _ if has_action => "control",
        _ => return None,
    })
}

/// Read-only words that help the model know where it is ("Appearance",
/// "Battery 82 %").
pub fn is_text(role: u32) -> bool {
    use role::*;
    matches!(role, LABEL | HEADING | STATIC | STATUS_BAR | PARAGRAPH)
}

fn has(states: u64, s: u64) -> bool {
    states & s != 0
}

/// The words after an element's name: on/off, checked, disabled...
pub fn state_words(kind: &str, states: u64) -> Vec<&'static str> {
    let mut w = Vec::new();
    match kind {
        "switch" | "toggle" => w.push(if has(states, state::CHECKED) || has(states, state::PRESSED) { "on" } else { "off" }),
        "checkbox" | "option" => w.push(if has(states, state::CHECKED) { "checked" } else { "not checked" }),
        "tab" | "item" if has(states, state::SELECTED) => w.push("selected"),
        "dropdown" | "menu item" if has(states, state::EXPANDED) => w.push("open"),
        _ => {}
    }
    // GTK 4 never sets ENABLED; SENSITIVE is what every toolkit sets.
    if !has(states, state::SENSITIVE) {
        w.push("disabled");
    }
    if has(states, state::FOCUSED) {
        w.push("focused");
    }
    w
}

/// Squash whitespace and cut long text (a page's paragraph is no name).
pub fn clean(s: &str, max: usize) -> String {
    let s = s.split_whitespace().collect::<Vec<_>>().join(" ");
    if s.chars().count() <= max {
        return s;
    }
    let mut t: String = s.chars().take(max.saturating_sub(1)).collect();
    t.push('…');
    t
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct Element {
    pub n: usize,
    pub kind: String,
    pub name: String,
    #[serde(skip_serializing_if = "Vec::is_empty", default)]
    pub state: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none", default)]
    pub value: Option<String>,
    /// A dropdown's choices.
    #[serde(skip_serializing_if = "Vec::is_empty", default)]
    pub options: Vec<String>,
    pub obj: Obj,
    pub role: u32,
}

impl Element {
    pub fn line(&self) -> String {
        let mut s = format!("[{}] {} \"{}\"", self.n, self.kind, self.name);
        if let Some(v) = &self.value {
            s += &format!(" = \"{v}\"");
        }
        if !self.state.is_empty() {
            let (plain, extra): (Vec<&String>, Vec<&String>) =
                self.state.iter().partition(|w| ["on", "off", "checked", "not checked", "selected", "open"].contains(&w.as_str()));
            for w in plain {
                s += &format!(" {w}");
            }
            if !extra.is_empty() {
                s += &format!(" ({})", extra.iter().map(|w| w.as_str()).collect::<Vec<_>>().join(", "));
            }
        }
        if !self.options.is_empty() {
            s += &format!(" options: {}", self.options.join(" | "));
        }
        s
    }
}

pub struct Found {
    pub elements: Vec<Element>,
    pub text: Vec<String>,
    /// Some of the window wasn't read (too many objects or too slow).
    pub cut: bool,
    pub focused_password: bool,
}

pub const MAX_ELEMENTS: usize = 80;
const MAX_TEXT: usize = 30;
const MAX_VISITS: usize = 2500;
const DEADLINE: Duration = Duration::from_secs(5);

/// The app on the accessibility bus behind a window, by its process id.
pub fn app_for_pid(bus: &Bus, pid: u32) -> Option<Obj> {
    bus.apps().into_iter().find(|a| bus.pid_of(&a.bus) == Some(pid))
}

/// The app's object for this window: the one titled like it, else the
/// active one, else the first shown.
pub fn frame_for(bus: &Bus, app: &Obj, title: &str) -> Option<Obj> {
    let tops = bus.children(app);
    let named = tops.iter().find(|f| !title.is_empty() && bus.name(f) == title);
    let active = || tops.iter().find(|f| has(bus.states(f), state::ACTIVE));
    let shown = || tops.iter().find(|f| has(bus.states(f), state::SHOWING));
    named.or_else(active).or_else(shown).or(tops.first()).cloned()
}

pub fn read(bus: &Bus, frame: &Obj) -> Found {
    let mut f = Found { elements: Vec::new(), text: Vec::new(), cut: false, focused_password: false };
    let start = Instant::now();
    let mut visits = 0;
    // The last label seen nearby names the switch or field after it, as a
    // person reading the window would pair them.
    let mut last_label = String::new();
    visit(bus, frame, 0, &mut f, &mut visits, start, &mut last_label);
    drop_window_controls(&mut f.elements);
    f
}

/// The window's own Minimize / Maximize / Close (its title bar, first in
/// the tree) are left out: Nexa AI has its own window tools, and a small
/// model that presses "the first button" must not hide the window.
pub fn drop_window_controls(els: &mut Vec<Element>) {
    const CONTROLS: &[&str] = &["minimize", "minimise", "maximize", "maximise", "restore", "close"];
    let lead = els.iter().take_while(|e| e.kind == "button" && CONTROLS.contains(&e.name.to_lowercase().as_str())).count();
    els.drain(..lead);
    for (i, e) in els.iter_mut().enumerate() {
        e.n = i + 1;
    }
}

fn norm(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase()
        .trim_matches(|c: char| c.is_ascii_punctuation() || c == '"').to_string()
}

fn names_match(name: &str, want: &str) -> bool {
    let (n, w) = (norm(name), norm(want));
    !w.is_empty() && (n == w || n.strip_prefix(&w).map_or(false, |rest| rest.starts_with([' ', ':', ',', '(', '.'])))
}

/// The element named `want`: its whole name (any case), else the only one
/// whose name starts with it as words ("Glass windows" for "Glass windows:
/// let the desktop..."). Never a match in the middle of a name: "account"
/// must not find "Delete account".
pub fn by_name<'a>(els: &'a [Element], want: &str) -> Result<&'a Element, String> {
    let w = norm(want);
    if w.is_empty() {
        return Err("say which element".into());
    }
    if let Some(e) = els.iter().find(|e| norm(&e.name) == w) {
        return Ok(e);
    }
    let starts: Vec<&Element> = els.iter().filter(|e| names_match(&e.name, want)).collect();
    match starts.as_slice() {
        [e] => Ok(e),
        [] => Err(format!("nothing is named \"{want}\" on the page shown; if it is on another page of the app, \
                           press that page's name first. This page has: {}",
                          els.iter().take(15).map(|e| format!("\"{}\"", e.name)).collect::<Vec<_>>().join(", "))),
        many => Err(format!("\"{want}\" could be {}; say which by its whole name or number",
                            many.iter().map(|e| e.line()).collect::<Vec<_>>().join(" or "))),
    }
}

fn visit(bus: &Bus, o: &Obj, depth: usize, f: &mut Found, visits: &mut usize, start: Instant, last_label: &mut String) {
    if *visits >= MAX_VISITS || start.elapsed() > DEADLINE || depth > 60 {
        f.cut = true;
        return;
    }
    *visits += 1;
    let states = bus.states(o);
    if depth > 0 && !has(states, state::SHOWING) {
        return;
    }
    let Some(role) = bus.role(o) else { return };
    if has(states, state::FOCUSED) && role == role::PASSWORD_TEXT {
        f.focused_password = true;
    }
    let name = clean(&bus.name(o), 80);
    if is_text(role) {
        if !name.is_empty() {
            *last_label = name.clone();
            if f.text.len() < MAX_TEXT && f.text.last() != Some(&name) {
                f.text.push(name);
            }
        }
    } else if depth > 0 {
        let ifaces = bus.interfaces(o);
        let editable = ifaces.iter().any(|i| i == "org.a11y.atspi.EditableText");
        let has_action = ifaces.iter().any(|i| i == "org.a11y.atspi.Action") && !bus.actions(o).is_empty();
        if let Some(k) = kind(role, states, has_action, editable) {
            if f.elements.len() >= MAX_ELEMENTS {
                f.cut = true;
                return;
            }
            let mut label = name;
            let mut value = None;
            let mut opts = Vec::new();
            if k == "dropdown" {
                // A dropdown's own name is its current choice; the label
                // before it says what it is for.
                opts = options(bus, o).into_iter().map(|(n, _)| n).collect();
                if opts.is_empty() {
                    opts = described_choices(&bus.description(o));
                }
                if !last_label.is_empty() {
                    value = Some(std::mem::replace(&mut label, short_label(last_label)));
                }
            }
            if label.is_empty() {
                label = clean(without_choices(&bus.description(o)), 80);
            }
            if label.is_empty() {
                label = last_label.clone();
            }
            let value = value.or_else(|| match k {
                // Never read what a password field holds.
                "password field" => None,
                "text field" | "number field" | "dropdown" => bus.text(o).map(|t| clean(&t, 60)),
                "slider" => bus.value(o).map(|v| format!("{v}")),
                _ => None,
            });
            f.elements.push(Element {
                n: f.elements.len() + 1,
                kind: k.to_string(),
                name: label,
                state: state_words(k, states).into_iter().map(String::from).collect(),
                value: value.filter(|v| !v.is_empty() || k != "dropdown"),
                options: opts,
                obj: o.clone(),
                role,
            });
            // A control's insides (a button's own label) say nothing new,
            // except for containers people open (menus, dropdowns).
            if !matches!(role, role::MENU | role::COMBO_BOX) {
                return;
            }
        }
    }
    for c in bus.children(o) {
        visit(bus, &c, depth + 1, f, visits, start, last_label);
        if f.cut {
            return;
        }
    }
}

/// "Glass look: clear and frosted, or tinted" -> "Glass look".
pub fn short_label(label: &str) -> String {
    let head = label.split(':').next().unwrap_or(label).trim();
    clean(if head.is_empty() { label } else { head }, 40)
}

const MAX_OPTIONS: usize = 20;

/// A dropdown's choices (its menu's items), shown or not.
pub fn options(bus: &Bus, o: &Obj) -> Vec<(String, Obj)> {
    let mut out = Vec::new();
    let mut level = vec![o.clone()];
    for _ in 0..3 {
        let mut next = Vec::new();
        for p in &level {
            for c in bus.children(p) {
                match bus.role(&c) {
                    Some(role::MENU_ITEM | role::LIST_ITEM | role::CHECK_MENU_ITEM | role::RADIO_MENU_ITEM) => {
                        let n = clean(&bus.name(&c), 60);
                        if !n.is_empty() && out.len() < MAX_OPTIONS {
                            out.push((n, c));
                        }
                    }
                    _ => next.push(c),
                }
            }
        }
        level = next;
    }
    out
}

/// GTK 4 keeps a dropdown's choices out of the tree (they're drawn in a
/// popup only while it's open), so NexaOS apps (common/nexa_common/
/// gtk4compat.py) end its description with "Choices: " and the choices,
/// "; " between them; Selection.SelectChild(i) picks the i-th.
const CHOICES: &str = "Choices: ";
const CHOICE_SEP: &str = "; ";

pub fn described_choices(description: &str) -> Vec<String> {
    match description.rfind(CHOICES) {
        Some(i) => description[i + CHOICES.len()..].split(CHOICE_SEP)
            .map(|c| clean(c, 60)).filter(|c| !c.is_empty()).take(MAX_OPTIONS).collect(),
        None => Vec::new(),
    }
}

/// A description without its list of choices.
pub fn without_choices(description: &str) -> &str {
    description.rfind(CHOICES).map_or(description, |i| description[..i].trim_end())
}

/// The option the user means: exactly its name, else the only one that
/// contains it (any case).
pub fn pick_option<'a, T>(opts: &'a [(String, T)], want: &str) -> Result<&'a T, String> {
    let w = want.trim().to_lowercase();
    if let Some((_, o)) = opts.iter().find(|(n, _)| n.to_lowercase() == w) {
        return Ok(o);
    }
    let like: Vec<&(String, T)> = opts.iter().filter(|(n, _)| n.to_lowercase().contains(&w)).collect();
    match like.as_slice() {
        [(_, o)] => Ok(o),
        [] => Err(format!("no option \"{want}\"; the options are: {}",
                          opts.iter().map(|(n, _)| n.as_str()).collect::<Vec<_>>().join(", "))),
        _ => Err(format!("\"{want}\" matches several options: {}",
                         like.iter().map(|(n, _)| n.as_str()).collect::<Vec<_>>().join(", "))),
    }
}

/// The action that "presses" this element, by AT-SPI's action names.
pub fn press_action(names: &[String]) -> Option<usize> {
    const PREFERRED: &[&str] = &["click", "press", "activate", "toggle", "jump", "open", "select", "expand or contract"];
    PREFERRED.iter()
        .find_map(|want| names.iter().position(|n| n.eq_ignore_ascii_case(want)))
        .or(if names.is_empty() { None } else { Some(0) })
}

#[cfg(test)]
mod tests {
    use super::*;

    const ON: u64 = state::ENABLED | state::SENSITIVE | state::SHOWING;

    #[test]
    fn kinds_of_things_people_use() {
        assert_eq!(kind(role::PUSH_BUTTON, ON, true, false), Some("button"));
        assert_eq!(kind(role::SWITCH, ON, true, false), Some("switch"));
        assert_eq!(kind(role::TEXT, ON | state::EDITABLE, false, true), Some("text field"));
        assert_eq!(kind(role::TEXT, ON, false, false), None, "read-only text is not a field");
        assert_eq!(kind(role::PASSWORD_TEXT, ON, false, true), Some("password field"));
        assert_eq!(kind(role::LIST_ITEM, ON, false, false), None);
        assert_eq!(kind(role::LIST_ITEM, ON | state::SELECTABLE, false, false), Some("item"));
        assert_eq!(kind(23, ON, false, false), None, "layout");
        assert_eq!(kind(999, ON, true, false), Some("control"), "unknown roles with an action can still be pressed");
    }

    #[test]
    fn states_read_like_a_person_would_say_them() {
        assert_eq!(state_words("switch", ON | state::CHECKED), ["on"]);
        assert_eq!(state_words("toggle", ON), ["off"]);
        assert_eq!(state_words("checkbox", ON), ["not checked"]);
        assert_eq!(state_words("button", state::SHOWING), ["disabled"]);
        assert_eq!(state_words("tab", ON | state::SELECTED | state::FOCUSED), ["selected", "focused"]);
        assert!(state_words("button", ON).is_empty());
    }

    #[test]
    fn lines_are_short() {
        let e = Element { n: 3, kind: "switch".into(), name: "Dark mode".into(), state: vec!["off".into(), "disabled".into()],
                          value: None, options: vec![], obj: Obj { bus: ":1.2".into(), path: "/x".into() }, role: role::SWITCH };
        assert_eq!(e.line(), "[3] switch \"Dark mode\" off (disabled)");
        let t = Element { n: 4, kind: "text field".into(), name: "Search".into(), state: vec![], value: Some("milk".into()), ..e };
        assert_eq!(t.line(), "[4] text field \"Search\" = \"milk\"");
        assert_eq!(clean("  a \n b  ", 10), "a b");
        assert_eq!(clean("abcdefghijkl", 5), "abcd…");
        let d = Element { n: 5, kind: "dropdown".into(), name: "Glass look".into(), state: vec![], value: Some("Tinted".into()),
                          options: vec!["Clear".into(), "Tinted".into()], obj: Obj { bus: ":1.2".into(), path: "/y".into() }, role: role::COMBO_BOX };
        assert_eq!(d.line(), "[5] dropdown \"Glass look\" = \"Tinted\" options: Clear | Tinted");
        assert_eq!(short_label("Glass look: clear and frosted, or tinted"), "Glass look");
        assert_eq!(short_label(": odd"), ": odd");
    }

    fn el(n: usize, kind: &str, name: &str) -> Element {
        Element { n, kind: kind.into(), name: name.into(), state: vec![], value: None, options: vec![],
                  obj: Obj { bus: ":1.1".into(), path: format!("/{n}") }, role: role::PUSH_BUTTON }
    }

    #[test]
    fn the_title_bar_is_left_out() {
        let mut v = vec![el(1, "button", "Minimize"), el(2, "button", "Close"), el(3, "button", "Save"), el(4, "button", "Close")];
        drop_window_controls(&mut v);
        assert_eq!(v.iter().map(|e| (e.n, e.name.as_str())).collect::<Vec<_>>(), [(1, "Save"), (2, "Close")],
                   "only the leading ones; a dialog's own Close stays");
    }

    #[test]
    fn elements_by_name() {
        let v = vec![el(1, "button", "Personalization"), el(2, "toggle", "Glass windows: let the desktop show through"),
                     el(3, "button", "Delete account"), el(4, "button", "Sign out"), el(5, "button", "Sign in"),
                     el(6, "button", "Save")];
        assert_eq!(by_name(&v, "personalization").unwrap().n, 1);
        assert_eq!(by_name(&v, " \"Glass windows\" ").unwrap().n, 2, "the start of a label, as words");
        assert!(by_name(&v, "account").is_err(), "never from the middle of a name");
        assert!(by_name(&v, "Glass win").is_err(), "whole words only");
        assert!(by_name(&v, "sign").unwrap_err().contains("could be"), "two buttons start with it");
        assert_eq!(by_name(&v, "Sign in").unwrap().n, 5);
        assert!(by_name(&v, "Open").unwrap_err().contains("\"Save\""), "says what is there");
    }

    #[test]
    fn choices_in_the_description() {
        assert_eq!(described_choices("Choices: Always shown; Hidden until you point"),
                   ["Always shown", "Hidden until you point"]);
        assert_eq!(described_choices("Needs the icons. Choices: Colour; Dark"), ["Colour", "Dark"]);
        assert!(described_choices("Just a tooltip").is_empty());
        assert_eq!(without_choices("Needs the icons. Choices: Colour; Dark"), "Needs the icons.");
        assert_eq!(without_choices("Choices: Colour"), "");
        assert_eq!(without_choices("Just a tooltip"), "Just a tooltip");
    }

    #[test]
    fn gtk4_sets_no_enabled_state() {
        assert!(state_words("button", state::SENSITIVE | state::SHOWING).is_empty());
    }

    #[test]
    fn options_by_name() {
        let o = vec![("Always shown".to_string(), 1), ("Hidden until you point".to_string(), 2), ("Hidden on full screen".to_string(), 3)];
        assert_eq!(pick_option(&o, "always SHOWN"), Ok(&1));
        assert_eq!(pick_option(&o, "point"), Ok(&2));
        assert!(pick_option(&o, "hidden").unwrap_err().contains("several"));
        assert!(pick_option(&o, "never").unwrap_err().contains("Always shown, Hidden until"));
    }

    #[test]
    fn the_press_action() {
        let v = |a: &[&str]| a.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert_eq!(press_action(&v(&["activate", "click"])), Some(1), "click is the press");
        assert_eq!(press_action(&v(&["toggle"])), Some(0));
        assert_eq!(press_action(&v(&["something"])), Some(0), "the first action otherwise");
        assert_eq!(press_action(&[]), None);
    }
}
