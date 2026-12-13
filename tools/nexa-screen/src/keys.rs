//! "ctrl+s", "enter", "alt+left" -> wtype's arguments. Super (logo) is
//! refused: those shortcuts drive the desktop itself (close, log out), and
//! Nexa AI has its own tools for that.

fn key_name(k: &str) -> Result<String, String> {
    let lower = k.to_ascii_lowercase();
    let named = match lower.as_str() {
        "enter" | "return" => "Return",
        "esc" | "escape" => "Escape",
        "tab" => "Tab",
        "backspace" => "BackSpace",
        "delete" | "del" => "Delete",
        "space" => "space",
        "up" => "Up",
        "down" => "Down",
        "left" => "Left",
        "right" => "Right",
        "pageup" | "page_up" => "Page_Up",
        "pagedown" | "page_down" => "Page_Down",
        "home" => "Home",
        "end" => "End",
        "insert" => "Insert",
        _ => "",
    };
    if !named.is_empty() {
        return Ok(named.into());
    }
    if let Some(n) = lower.strip_prefix('f').and_then(|n| n.parse::<u8>().ok()).filter(|n| (1..=12).contains(n)) {
        return Ok(format!("F{n}"));
    }
    let mut chars = k.chars();
    if let (Some(c), None) = (chars.next(), chars.next()) {
        if c.is_ascii_alphanumeric() {
            return Ok(c.to_ascii_lowercase().to_string());
        }
        return Ok(match c {
            '-' => "minus", '=' => "equal", '+' => "plus", ',' => "comma", '.' => "period", '/' => "slash",
            _ => return Err(format!("unknown key '{k}'")),
        }.into());
    }
    Err(format!("unknown key '{k}'"))
}

pub fn wtype_args(combo: &str) -> Result<Vec<String>, String> {
    let parts: Vec<&str> = combo.split('+').map(str::trim).collect();
    let (key, mods) = parts.split_last().filter(|(k, _)| !k.is_empty()).ok_or("say which key, e.g. \"ctrl+s\"")?;
    let mut held = Vec::new();
    for m in mods {
        let m = match m.to_ascii_lowercase().as_str() {
            "ctrl" | "control" => "ctrl",
            "alt" => "alt",
            "shift" => "shift",
            "super" | "logo" | "win" | "meta" | "cmd" => {
                return Err("Super shortcuts control the desktop; Nexa AI uses its own tools for that".into())
            }
            other => return Err(format!("unknown modifier '{other}'")),
        };
        if !held.contains(&m) {
            held.push(m);
        }
    }
    let mut argv = Vec::new();
    for m in &held {
        argv.extend(["-M".to_string(), m.to_string()]);
    }
    argv.extend(["-k".to_string(), key_name(key)?]);
    for m in held.iter().rev() {
        argv.extend(["-m".to_string(), m.to_string()]);
    }
    Ok(argv)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn combos_become_wtype_arguments() {
        assert_eq!(wtype_args("ctrl+s").unwrap(), ["-M", "ctrl", "-k", "s", "-m", "ctrl"]);
        assert_eq!(wtype_args("Enter").unwrap(), ["-k", "Return"]);
        assert_eq!(wtype_args("ctrl + shift + T").unwrap(), ["-M", "ctrl", "-M", "shift", "-k", "t", "-m", "shift", "-m", "ctrl"]);
        assert_eq!(wtype_args("alt+F4").unwrap(), ["-M", "alt", "-k", "F4", "-m", "alt"]);
        assert_eq!(wtype_args("ctrl+-").unwrap()[3], "minus");
    }

    #[test]
    fn desktop_shortcuts_and_nonsense_are_refused() {
        assert!(wtype_args("super+shift+e").unwrap_err().contains("Super"));
        assert!(wtype_args("ctrl+").is_err());
        assert!(wtype_args("hyper+x").is_err());
        assert!(wtype_args("rm -rf").is_err());
        assert!(wtype_args("f13").is_err());
    }
}
