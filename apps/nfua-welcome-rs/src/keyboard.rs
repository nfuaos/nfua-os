//! Step 1: keyboard layouts, switch key, autostart switcher detection, and `org.freedesktop.locale1`.
//!
//! The layouts are kept in `~/.config/nfua/session/keyboard.json`; `nfua-sessiond` sets them at every
//! sign-in and switches on the release of Ctrl+Shift / Alt+Shift itself (no XKB `grp:` option then).

use crate::safety::{self, Refused};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::env;
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use zbus::blocking::{Connection as DbusConnection, Proxy};
use zbus::proxy::MethodFlags;

pub const RULES: &str = "/usr/share/X11/xkb/rules/evdev.lst";
pub const SYSTEM_KEYBOARD: &str = "/etc/default/keyboard";
pub const CTRL_SHIFT_RELEASE: &str = "ctrl_shift_release";
pub const ALT_SHIFT_RELEASE: &str = "alt_shift_release";

pub const KEEP: &str = "keep";
pub const NONE: &str = "none";

/// Switch keys offered, the recommended one first. The `*_release` ones are done by the session on
/// key release, so Ctrl+Shift+<key> shortcuts of programs keep working.
pub const SWITCH_KEYS: &[(&str, &str)] = &[
    (CTRL_SHIFT_RELEASE, "Ctrl+Shift (on release)"),
    (ALT_SHIFT_RELEASE, "Alt+Shift (on release)"),
    ("grp:win_space_toggle", "Win+Space"),
    ("grp:caps_toggle", "Caps Lock"),
    ("grp:alt_shift_toggle", "Alt+Shift (XKB)"),
    ("grp:ctrl_shift_toggle", "Ctrl+Shift (XKB)"),
];

pub const KNOWN_SWITCHERS: &[&str] = &[
    "gxkb",
    "xxkb",
    "kbdd",
    "xkb-switch",
    "sbxkb",
    "xneur",
    "gxneur",
    "fcitx",
    "fcitx5",
    "ibus-daemon",
    "keyboard-switcher",
];

pub const POPULAR_LAYOUTS: &[&str] = &[
    "us", "ua", "gb", "de", "fr", "es", "it", "pl", "pt", "nl", "tr", "jp", "kr", "cn", "br",
    "ca", "se", "no", "dk", "fi", "cz", "ro", "hu", "gr", "il", "ara", "ch", "at", "be", "ie",
    "au", "in",
];

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct XkbCatalog {
    pub layouts: Vec<(String, String)>,
    pub variants: HashMap<String, Vec<(String, String)>>,
    pub switch: Vec<(String, String)>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SessionXkb {
    pub model: String,
    pub layouts: Vec<String>,
    pub variants: Vec<String>,
    pub options: Vec<String>,
    pub ok: bool,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SystemXkb {
    pub model: String,
    pub layouts: Vec<String>,
    pub variants: Vec<String>,
    pub options: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OtherTool {
    pub kind: String,
    pub where_from: String,
    pub name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub file: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pid: Option<u32>,
}

/// `~/.config/nfua/session/keyboard.json`.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct SavedKeyboard {
    #[serde(default)]
    pub layouts: Vec<String>,
    #[serde(default)]
    pub variants: Vec<String>,
    /// Missing in the file means the session's default, Ctrl+Shift on release.
    #[serde(default = "default_switch")]
    pub switch: String,
    /// Missing: the session keeps the options the X server has.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub options: Option<Vec<String>>,
    #[serde(default)]
    pub model: String,
}

fn default_switch() -> String {
    CTRL_SHIFT_RELEASE.to_string()
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct KeyboardState {
    pub session: SessionXkb,
    /// keyboard.json, when there is one.
    pub saved: Option<SavedKeyboard>,
    pub system: SystemXkb,
    pub switch: String,
    pub others: Vec<OtherTool>,
    pub other_switcher: Vec<OtherTool>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KeyboardChoice {
    pub layouts: Vec<String>,
    pub variants: Vec<String>,
    pub switch: String,
    pub system: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PlanStep {
    pub what: String,
    pub argv: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dbus: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub args: Option<Vec<String>>,
    /// Write this as keyboard.json (atomically) instead of running a program.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub save: Option<Value>,
    /// A failure is only noted (the session may not be running).
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub best_effort: bool,
}

impl PlanStep {
    fn run(what: String, argv: Vec<String>) -> Self {
        Self { what, argv, dbus: None, args: None, save: None, best_effort: false }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KeyboardPlan {
    pub steps: Vec<PlanStep>,
    pub notes: Vec<String>,
    pub red: Vec<String>,
    pub switch: String,
    pub layouts: Vec<String>,
    pub variants: Vec<String>,
    pub system: bool,
}

/// `~/.config/nfua/session/keyboard.json`.
pub fn keyboard_json_path() -> PathBuf {
    nfua_common_rs::paths::xdg_base(nfua_common_rs::paths::XdgKind::Config)
        .join(nfua_common_rs::paths::ROOT)
        .join("session")
        .join("keyboard.json")
}

/// keyboard.json, `None` when missing or unreadable.
pub fn saved_now(path_override: Option<&Path>) -> Option<SavedKeyboard> {
    let p = path_override.map(Path::to_path_buf).unwrap_or_else(keyboard_json_path);
    let text = fs::read_to_string(p).ok()?;
    let mut k: SavedKeyboard = serde_json::from_str(&text).ok()?;
    k.layouts.retain(|l| !l.trim().is_empty());
    k.variants.resize(k.layouts.len(), String::new());
    Some(k)
}

/// The XKB option the sign-in screen uses for a switch value (it has no release switch).
pub fn system_switch_option(sw: &str) -> String {
    match sw {
        CTRL_SHIFT_RELEASE => "grp:ctrl_shift_toggle".to_string(),
        ALT_SHIFT_RELEASE => "grp:alt_shift_toggle".to_string(),
        s if s.starts_with("grp:") => s.to_string(),
        _ => String::new(),
    }
}

pub fn rules_path() -> PathBuf {
    safety::test_env("NFUA_WELCOME_XKB_RULES")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(RULES))
}

pub fn system_keyboard_path() -> PathBuf {
    safety::test_env("NFUA_WELCOME_SYSTEM_KEYBOARD")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(SYSTEM_KEYBOARD))
}

pub fn ordered_layouts(layouts: &[(String, String)]) -> Vec<(String, String)> {
    let rank: HashMap<&str, usize> = POPULAR_LAYOUTS
        .iter()
        .enumerate()
        .map(|(i, &id)| (id, i))
        .collect();
    let mut pop: Vec<(String, String)> = layouts
        .iter()
        .filter(|(id, _)| rank.contains_key(id.as_str()))
        .cloned()
        .collect();
    pop.sort_by_key(|(id, _)| rank.get(id.as_str()).copied().unwrap_or(usize::MAX));
    let mut rest: Vec<(String, String)> = layouts
        .iter()
        .filter(|(id, _)| !rank.contains_key(id.as_str()))
        .cloned()
        .collect();
    rest.sort_by(|a, b| a.1.to_ascii_lowercase().cmp(&b.1.to_ascii_lowercase()));
    pop.extend(rest);
    pop
}

/// NFUA OS ships no Russian (user rule): Russian-language layouts / variants are not offered
/// in the picker. Other languages that XKB files under `ru` (Tatar, Bashkir, ...) are not
/// Russian, but they become unreachable with the hidden `ru` base layout, which is accepted.
pub fn is_russian_language(name: &str) -> bool {
    name.trim_start()
        .get(..7)
        .map(|w| w.eq_ignore_ascii_case("russian"))
        .unwrap_or(false)
}

pub fn catalog(path_override: Option<&Path>) -> XkbCatalog {
    let mut out = XkbCatalog::default();
    let p = path_override
        .map(Path::to_path_buf)
        .unwrap_or_else(rules_path);
    let Ok(content) = fs::read_to_string(&p) else {
        return out;
    };
    let mut sect = String::new();
    for raw in content.lines() {
        if let Some(rest) = raw.strip_prefix("! ") {
            sect = rest.trim().to_string();
            continue;
        }
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            continue;
        }
        let Some(split_pos) = trimmed.find(|c: char| c.is_whitespace()) else {
            continue;
        };
        let key = &trimmed[..split_pos];
        let text = trimmed[split_pos..].trim();
        if text.is_empty() {
            continue;
        }
        match sect.as_str() {
            "layout" => {
                if key == "custom"
                    || text.to_ascii_lowercase().contains("user-defined custom")
                    || is_russian_language(text)
                {
                    continue;
                }
                out.layouts.push((key.to_string(), text.to_string()));
            }
            "variant" => {
                if let Some((lay_raw, name_raw)) = text.split_once(':') {
                    let lay = lay_raw.trim();
                    let name = name_raw.trim();
                    if lay == "custom"
                        || name.to_ascii_lowercase().contains("user-defined custom")
                        || is_russian_language(name)
                    {
                        continue;
                    }
                    out.variants
                        .entry(lay.to_string())
                        .or_default()
                        .push((key.to_string(), name.to_string()));
                }
            }
            "option" => {
                if key.starts_with("grp:") {
                    out.switch.push((key.to_string(), text.to_string()));
                }
            }
            _ => {}
        }
    }
    out
}

pub fn layout_name(lay: &str, var: &str, cat: &XkbCatalog) -> String {
    if !var.is_empty() {
        if let Some(vars) = cat.variants.get(lay) {
            for (k, n) in vars {
                if k == var {
                    return n.clone();
                }
            }
        }
    }
    for (k, n) in &cat.layouts {
        if k == lay {
            return n.clone();
        }
    }
    if var.is_empty() {
        lay.to_string()
    } else {
        format!("{lay}({var})")
    }
}

pub fn switch_label(opt: &str) -> String {
    if opt.is_empty() || opt == NONE {
        return "none".to_string();
    }
    for &(k, n) in SWITCH_KEYS {
        if k == opt {
            return n.to_string();
        }
    }
    opt.to_string()
}

pub fn session_now() -> SessionXkb {
    let mut d = SessionXkb::default();
    let Ok(r) = safety::run(&["setxkbmap", "-query"], 5, true) else {
        return d;
    };
    d.ok = r.code == 0;
    if r.code != 0 {
        return d;
    }
    for line in r.stdout.lines() {
        if let Some((k_raw, v_raw)) = line.split_once(':') {
            let k = k_raw.trim();
            let v = v_raw.trim();
            match k {
                "model" => d.model = v.to_string(),
                "layout" => {
                    d.layouts = v.split(',').map(|s| s.trim().to_string()).collect();
                }
                "variant" => {
                    d.variants = v.split(',').map(|s| s.trim().to_string()).collect();
                }
                "options" => {
                    d.options = v
                        .split(',')
                        .map(str::trim)
                        .filter(|s| !s.is_empty())
                        .map(str::to_string)
                        .collect();
                }
                _ => {}
            }
        }
    }
    d.variants.resize(d.layouts.len(), String::new());
    d
}

pub fn system_default(path_override: Option<&Path>) -> SystemXkb {
    let p = path_override
        .map(Path::to_path_buf)
        .unwrap_or_else(system_keyboard_path);
    let mut vals: HashMap<String, String> = HashMap::new();
    if let Ok(text) = fs::read_to_string(&p) {
        for raw in text.lines() {
            let line = raw.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            if let Some((k, v_raw)) = line.split_once('=') {
                let mut v = v_raw.trim();
                if v.len() >= 2
                    && ((v.starts_with('"') && v.ends_with('"'))
                        || (v.starts_with('\'') && v.ends_with('\'')))
                {
                    v = &v[1..v.len() - 1];
                }
                vals.insert(k.trim().to_string(), v.to_string());
            }
        }
    }
    let lays: Vec<String> = vals
        .get("XKBLAYOUT")
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .map(|s| s.split(',').map(|x| x.trim().to_string()).collect())
        .unwrap_or_default();
    let mut vars: Vec<String> = vals
        .get("XKBVARIANT")
        .map(|s| s.split(',').map(|x| x.trim().to_string()).collect())
        .unwrap_or_default();
    vars.resize(lays.len(), String::new());
    let options: Vec<String> = vals
        .get("XKBOPTIONS")
        .map(|s| {
            s.split(',')
                .map(str::trim)
                .filter(|x| !x.is_empty())
                .map(str::to_string)
                .collect()
        })
        .unwrap_or_default();
    SystemXkb {
        model: vals.remove("XKBMODEL").unwrap_or_default(),
        layouts: lays,
        variants: vars,
        options,
    }
}

/// The layouts to start from: the saved ones, else those in use now, else the system default.
pub fn start_layouts(st: &KeyboardState) -> (Vec<String>, Vec<String>) {
    let pick = |lays: &[String], vars: &[String]| {
        let mut vars = vars.to_vec();
        vars.resize(lays.len(), String::new());
        (lays.to_vec(), vars)
    };
    if let Some(k) = st.saved.as_ref().filter(|k| !k.layouts.is_empty()) {
        return pick(&k.layouts, &k.variants);
    }
    if st.session.layouts.iter().any(|l| !l.is_empty()) {
        return pick(&st.session.layouts, &st.session.variants);
    }
    if !st.system.layouts.is_empty() {
        return pick(&st.system.layouts, &st.system.variants);
    }
    (vec!["us".to_string()], vec![String::new()])
}

/// The switch in force: keyboard.json's, else a live `grp:` option, else the session's default.
pub fn current_switch(saved: Option<&SavedKeyboard>, session: &SessionXkb) -> String {
    if let Some(k) = saved {
        return k.switch.trim().to_string();
    }
    session
        .options
        .iter()
        .find(|o| o.starts_with("grp:"))
        .cloned()
        .unwrap_or_else(default_switch)
}

fn desktop_keys(path: &Path) -> HashMap<String, String> {
    let mut keys = HashMap::new();
    let Ok(text) = fs::read_to_string(path) else {
        return keys;
    };
    let mut in_entry = false;
    for raw in text.lines() {
        let line = raw.trim();
        if line.starts_with('[') {
            in_entry = line == "[Desktop Entry]";
            continue;
        }
        if in_entry && !line.starts_with('#') {
            if let Some((k, v)) = line.split_once('=') {
                keys.entry(k.trim().to_string())
                    .or_insert_with(|| v.trim().to_string());
            }
        }
    }
    keys
}

fn autostart_dirs() -> Vec<PathBuf> {
    let home_cfg = env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| nfua_common_rs::paths::home_dir().join(".config"));
    let mut dirs = vec![home_cfg.join("autostart")];
    let sys = env::var("XDG_CONFIG_DIRS").unwrap_or_else(|_| "/etc/xdg".to_string());
    for d in sys.split(':') {
        if !d.is_empty() {
            dirs.push(PathBuf::from(d).join("autostart"));
        }
    }
    dirs
}

fn starts_in_xfce(keys: &HashMap<String, String>) -> bool {
    if keys
        .get("Hidden")
        .map(|v| v.eq_ignore_ascii_case("true"))
        .unwrap_or(false)
    {
        return false;
    }
    if let Some(only) = keys.get("OnlyShowIn") {
        if !only.is_empty() && !only.to_ascii_uppercase().split(';').any(|x| x == "XFCE") {
            return false;
        }
    }
    if let Some(not_in) = keys.get("NotShowIn") {
        if not_in
            .to_ascii_uppercase()
            .split(';')
            .any(|x| x == "XFCE")
        {
            return false;
        }
    }
    true
}

fn matches_switcher_pattern(text: &str) -> bool {
    let low = text.to_ascii_lowercase();
    for &sw in KNOWN_SWITCHERS {
        if contains_word(&low, sw) {
            return true;
        }
    }
    let verbs = ["switch", "toggle", "shift", "swap"];
    let nouns = ["layout", "xkb", "kbd", "keymap"];
    for v in verbs {
        if let Some(vp) = low.find(v) {
            let after = &low[vp + v.len()..low.len().min(vp + v.len() + 28)];
            if nouns.iter().any(|n| after.contains(n)) {
                return true;
            }
        }
    }
    for n in nouns {
        if let Some(np) = low.find(n) {
            let after = &low[np + n.len()..low.len().min(np + n.len() + 28)];
            if ["switch", "toggle"].iter().any(|v| after.contains(v)) {
                return true;
            }
        }
    }
    false
}

fn matches_tool_pattern(text: &str) -> bool {
    let low = text.to_ascii_lowercase();
    ["layout", "xkb", "keymap", "setxkbmap"]
        .iter()
        .any(|k| low.contains(k))
}

fn contains_word(haystack: &str, needle: &str) -> bool {
    let bytes = haystack.as_bytes();
    let mut start = 0;
    while let Some(pos) = haystack[start..].find(needle) {
        let abs = start + pos;
        let before_ok = abs == 0
            || !(bytes[abs - 1].is_ascii_alphanumeric() || bytes[abs - 1] == b'_');
        let after_idx = abs + needle.len();
        let after_ok = after_idx >= bytes.len()
            || !(bytes[after_idx].is_ascii_alphanumeric() || bytes[after_idx] == b'_');
        if before_ok && after_ok {
            return true;
        }
        start = abs + 1;
    }
    false
}

pub fn switchers() -> Vec<OtherTool> {
    let mut seen: HashMap<String, PathBuf> = HashMap::new();
    for dir in autostart_dirs() {
        let Ok(rd) = fs::read_dir(&dir) else { continue };
        let mut names: Vec<String> = rd
            .filter_map(|e| e.ok())
            .filter_map(|e| e.file_name().into_string().ok())
            .filter(|n| n.ends_with(".desktop"))
            .collect();
        names.sort();
        for n in names {
            seen.entry(n.clone()).or_insert_with(|| dir.join(&n));
        }
    }
    let mut found = Vec::new();
    let mut entries: Vec<(String, PathBuf)> = seen.into_iter().collect();
    entries.sort_by(|a, b| a.0.cmp(&b.0));
    for (n, path) in entries {
        if n.starts_with("nfua-welcome") {
            continue;
        }
        let k = desktop_keys(&path);
        if !starts_in_xfce(&k) {
            continue;
        }
        let text = format!(
            "{} {} {}",
            n,
            k.get("Name").map(String::as_str).unwrap_or(""),
            k.get("Exec").map(String::as_str).unwrap_or("")
        );
        if matches_switcher_pattern(&text) {
            found.push(OtherTool {
                kind: "switcher".to_string(),
                where_from: "autostart".to_string(),
                name: k.get("Name").cloned().unwrap_or(n),
                file: Some(path.to_string_lossy().into_owned()),
                pid: None,
            });
        } else if matches_tool_pattern(&text) {
            found.push(OtherTool {
                kind: "tool".to_string(),
                where_from: "autostart".to_string(),
                name: k.get("Name").cloned().unwrap_or(n),
                file: Some(path.to_string_lossy().into_owned()),
                pid: None,
            });
        }
    }

    let proc_root = safety::test_env("NFUA_WELCOME_PROC")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/proc"));
    let uid = nfua_common_rs::paths::real_uid();
    if let Ok(rd) = fs::read_dir(&proc_root) {
        for entry in rd.flatten() {
            let name = entry.file_name();
            let Some(ns) = name.to_str() else { continue };
            let Ok(pid) = ns.parse::<u32>() else { continue };
            let p = entry.path();
            let Ok(meta) = fs::metadata(&p) else { continue };
            if meta.uid() != uid {
                continue;
            }
            let Ok(comm_raw) = fs::read_to_string(p.join("comm")) else {
                continue;
            };
            let comm = comm_raw.trim().to_string();
            if KNOWN_SWITCHERS.contains(&comm.as_str()) || matches_switcher_pattern(&comm) {
                found.push(OtherTool {
                    kind: "switcher".to_string(),
                    where_from: "running".to_string(),
                    name: comm,
                    file: None,
                    pid: Some(pid),
                });
            }
        }
    }
    found
}

pub fn now() -> KeyboardState {
    let s = session_now();
    let saved = saved_now(None);
    let sw = switchers();
    let grp = current_switch(saved.as_ref(), &s);
    let other_switcher: Vec<OtherTool> = sw
        .iter()
        .filter(|o| o.kind == "switcher")
        .cloned()
        .collect();
    KeyboardState {
        session: s,
        saved,
        system: system_default(None),
        switch: grp,
        others: sw,
        other_switcher,
    }
}

fn is_valid_layout_token(v: &str) -> bool {
    !v.is_empty()
        && v.len() <= 40
        && v.chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '(' | ')' | '+' | '-'))
}

fn is_valid_switch_opt(v: &str) -> bool {
    if matches!(v, KEEP | NONE | CTRL_SHIFT_RELEASE | ALT_SHIFT_RELEASE) {
        return true;
    }
    let Some(rest) = v.strip_prefix("grp:") else {
        return false;
    };
    !rest.is_empty()
        && rest.len() <= 40
        && rest
            .chars()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
}

pub fn normal(choice: &KeyboardChoice) -> Result<KeyboardChoice, String> {
    let lays: Vec<String> = choice
        .layouts
        .iter()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .collect();
    if lays.is_empty() || lays.len() > 4 {
        return Err("between 1 and 4 layouts".to_string());
    }
    let mut vars: Vec<String> = choice
        .variants
        .iter()
        .map(|s| s.trim().to_string())
        .collect();
    vars.resize(lays.len(), String::new());
    for v in lays.iter().chain(vars.iter().filter(|s| !s.is_empty())) {
        if !is_valid_layout_token(v) {
            return Err(format!("not a layout name: {v:?}"));
        }
    }
    let sw = if choice.switch.trim().is_empty() {
        KEEP.to_string()
    } else {
        choice.switch.trim().to_string()
    };
    if !is_valid_switch_opt(&sw) {
        return Err(format!("not a switch key option: {sw:?}"));
    }
    Ok(KeyboardChoice {
        layouts: lays,
        variants: vars,
        switch: sw,
        system: choice.system,
    })
}

pub fn plan(choice: &KeyboardChoice, state_opt: Option<&KeyboardState>) -> Result<KeyboardPlan, String> {
    let c = normal(choice)?;
    let owned_st;
    let st = match state_opt {
        Some(s) => s,
        None => {
            owned_st = now();
            &owned_st
        }
    };
    let s = &st.session;
    let mut notes = Vec::new();
    let mut red = Vec::new();
    let mut steps = Vec::new();

    let current = st.switch.clone();
    let switch = if !st.other_switcher.is_empty() {
        if c.switch != KEEP {
            let names = st
                .other_switcher
                .iter()
                .map(|o| o.name.as_str())
                .collect::<Vec<_>>()
                .join(", ");
            notes.push(format!(
                "The switch key is left alone: {names} already switches layouts."
            ));
        }
        current
    } else if c.switch == KEEP {
        current
    } else if c.switch == NONE {
        String::new()
    } else {
        c.switch.clone()
    };
    let grp = if switch.starts_with("grp:") { switch.clone() } else { String::new() };

    if c.layouts.len() > 1 && switch.is_empty() && st.other_switcher.is_empty() {
        notes.push(
            "No switch key: the layouts can only be changed from the taskbar's layout button."
                .to_string(),
        );
    }

    let lay = c.layouts.join(",");
    let var = c.variants.join(",");
    let model = st.saved.as_ref().map(|k| k.model.clone()).unwrap_or_default();

    // keyboard.json: the session sets it at every sign-in. Saved options stay; without any, the
    // session keeps what the X server has.
    let saved = SavedKeyboard {
        layouts: c.layouts.clone(),
        variants: c.variants.clone(),
        switch: switch.clone(),
        options: st.saved.as_ref().and_then(|k| k.options.clone()),
        model: model.clone(),
    };
    let variants_text = if c.variants.iter().all(|v| v.is_empty()) {
        "the standard ones".to_string()
    } else {
        c.variants
            .iter()
            .map(|v| if v.is_empty() { "standard" } else { v.as_str() })
            .collect::<Vec<_>>()
            .join(", ")
    };
    steps.push(PlanStep {
        what: format!(
            "Layouts for every sign-in: {lay} (variants: {variants_text}; switch key: {})",
            switch_label(&switch)
        ),
        argv: Vec::new(),
        dbus: None,
        args: None,
        save: serde_json::to_value(&saved).ok(),
        best_effort: false,
    });

    let others: Vec<String> = match &saved.options {
        Some(list) => list.iter().filter(|o| !o.starts_with("grp:")).cloned().collect(),
        None => s.options.iter().filter(|o| !o.starts_with("grp:")).cloned().collect(),
    };
    let mut live: Vec<String> = vec!["setxkbmap".into()];
    let live_model = if model.is_empty() { s.model.clone() } else { model };
    if !live_model.is_empty() {
        live.push("-model".into());
        live.push(live_model.clone());
    }
    live.extend([
        "-layout".into(),
        lay.clone(),
        "-variant".into(),
        var.clone(),
        "-option".into(),
        String::new(),
    ]);
    let mut opts = others;
    if !grp.is_empty() {
        opts.push(grp.clone());
    }
    if !opts.is_empty() {
        live.push("-option".into());
        live.push(opts.join(","));
    }
    steps.push(PlanStep::run("Use the layouts now, in this session".to_string(), live));
    steps.push(PlanStep {
        best_effort: true,
        ..PlanStep::run(
            "Tell the session about the new switch key".to_string(),
            vec!["nfua-sessiond".into(), "--reload-keyboard".into()],
        )
    });

    if c.system {
        let model = if live_model.is_empty() {
            "pc105".to_string()
        } else {
            live_model
        };
        let args = vec![lay, model, var, system_switch_option(&switch)];
        let mut argv = vec![
            "org.freedesktop.locale1".to_string(),
            "SetX11Keyboard".to_string(),
        ];
        argv.extend(args.clone());
        steps.push(PlanStep {
            what: "System default for the sign-in screen and new users (administrator password)"
                .to_string(),
            argv,
            dbus: Some("locale1.SetX11Keyboard".to_string()),
            args: Some(args),
            save: None,
            best_effort: false,
        });
        red.push(
            "The system default changes the keyboard of the sign-in screen and of every new user on \
             this computer. It asks for the administrator password."
                .to_string(),
        );
    }

    let tools: Vec<&str> = st
        .others
        .iter()
        .filter(|o| o.kind == "tool")
        .map(|o| o.name.as_str())
        .collect();
    if !tools.is_empty() {
        notes.push(format!(
            "Other keyboard programs start at sign-in and may set the layouts again: {}.",
            tools.join(", ")
        ));
    }

    Ok(KeyboardPlan {
        steps,
        notes,
        red,
        switch,
        layouts: c.layouts,
        variants: c.variants,
        system: c.system,
    })
}

/// Call `org.freedesktop.locale1.SetX11Keyboard(layout, model, variant, options, false, true)`
/// over `zbus` with `ALLOW_INTERACTIVE_AUTHORIZATION`.
pub fn locale1_set_x11_keyboard(
    layout: &str,
    model: &str,
    variant: &str,
    options: &str,
) -> Result<(String, String), Refused> {
    safety::require()?;
    if safety::in_harness() {
        let addr = env::var("DBUS_SYSTEM_BUS_ADDRESS").unwrap_or_default();
        if addr.is_empty() || addr.contains("/run/dbus/") || addr.contains("/var/run/dbus/") {
            return Err(Refused(
                "test harness without a stand-in system bus: org.freedesktop.locale1 is not called"
                    .to_string(),
            ));
        }
    }
    let conn = if let Ok(addr) = env::var("DBUS_SYSTEM_BUS_ADDRESS") {
        if !addr.is_empty() {
            match zbus::blocking::connection::Builder::address(addr.as_str())
                .and_then(|b| b.build())
            {
                Ok(c) => c,
                Err(e) => {
                    return Ok((
                        "error".to_string(),
                        format!("The system default was not changed: {e}"),
                    ));
                }
            }
        } else {
            match DbusConnection::system() {
                Ok(c) => c,
                Err(e) => {
                    return Ok((
                        "error".to_string(),
                        format!("The system default was not changed: {e}"),
                    ));
                }
            }
        }
    } else {
        match DbusConnection::system() {
            Ok(c) => c,
            Err(e) => {
                return Ok((
                    "error".to_string(),
                    format!("The system default was not changed: {e}"),
                ));
            }
        }
    };

    let proxy = match Proxy::new(
        &conn,
        "org.freedesktop.locale1",
        "/org/freedesktop/locale1",
        "org.freedesktop.locale1",
    ) {
        Ok(p) => p,
        Err(e) => {
            return Ok((
                "error".to_string(),
                format!("The system default was not changed: {e}"),
            ));
        }
    };

    let res: Result<Option<()>, zbus::Error> = proxy.call_with_flags(
        "SetX11Keyboard",
        MethodFlags::AllowInteractiveAuth.into(),
        &(layout, model, variant, options, false, true),
    );

    match res {
        Ok(_) => Ok(("ok".to_string(), String::new())),
        Err(zbus::Error::MethodError(name, msg, _)) => {
            let n = name.as_str();
            if matches!(
                n,
                "org.freedesktop.DBus.Error.AccessDenied"
                    | "org.freedesktop.PolicyKit1.Error.NotAuthorized"
                    | "org.freedesktop.PolicyKit1.Error.Cancelled"
            ) {
                Ok((
                    "denied".to_string(),
                    "The system default was not changed: the administrator password was not given (the password dialog was closed or the password was not accepted), or this account may not change it.".to_string(),
                ))
            } else if n == "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired" {
                Ok((
                    "noagent".to_string(),
                    "The system default was not changed: no password dialog could be shown (no authentication agent runs in this session).".to_string(),
                ))
            } else {
                let detail = msg.unwrap_or_else(|| n.to_string());
                Ok((
                    "error".to_string(),
                    format!("The system default was not changed: {detail} ({n})"),
                ))
            }
        }
        Err(e) => Ok((
            "error".to_string(),
            format!("The system default was not changed: {e}"),
        )),
    }
}

pub fn apply<F>(choice: &KeyboardChoice, state_opt: Option<&KeyboardState>, mut on_step: F) -> Result<Value, Refused>
where
    F: FnMut(&str),
{
    safety::require()?;
    let p = match plan(choice, state_opt) {
        Ok(p) => p,
        Err(e) => {
            return Ok(json!({
                "ok": false,
                "done": [],
                "failed": [{ "what": "Keyboard", "error": e }],
            }));
        }
    };
    let mut ok = true;
    let mut done: Vec<String> = Vec::new();
    let mut failed: Vec<Value> = Vec::new();
    let mut sys_kind: Option<String> = None;
    let mut notes: Vec<String> = Vec::new();

    for st in &p.steps {
        on_step(&st.what);
        if let Some(doc) = &st.save {
            let path = keyboard_json_path();
            match write_saved(&path, doc) {
                Ok(()) => done.push(st.what.clone()),
                Err(e) => {
                    ok = false;
                    failed.push(json!({ "what": st.what, "error": format!("{}: {e}", path.display()) }));
                }
            }
            continue;
        }
        if st.dbus.as_deref() == Some("locale1.SetX11Keyboard") {
            let args = st.args.as_deref().unwrap_or(&[]);
            let lay = args.first().map(String::as_str).unwrap_or("");
            let model = args.get(1).map(String::as_str).unwrap_or("pc105");
            let var = args.get(2).map(String::as_str).unwrap_or("");
            let opts = args.get(3).map(String::as_str).unwrap_or("");
            let (kind, text) = match locale1_set_x11_keyboard(lay, model, var, opts) {
                Ok(pair) => pair,
                Err(e) => ("error".to_string(), e.0),
            };
            sys_kind = Some(kind.clone());
            if kind == "ok" {
                done.push(st.what.clone());
            } else {
                ok = false;
                failed.push(json!({
                    "what": st.what,
                    "error": &text[..text.len().min(300)],
                    "kind": kind,
                }));
            }
            continue;
        }
        let argv_ref: Vec<&str> = st.argv.iter().map(String::as_str).collect();
        if st.best_effort {
            match safety::run(&argv_ref, 5, false) {
                Ok(r) if r.code == 0 => done.push(st.what.clone()),
                // Without a running session the file is read at the next sign-in.
                _ => notes.push("The session was not told; the switch key works from the next sign-in.".to_string()),
            }
            continue;
        }
        match safety::run(&argv_ref, 20, false) {
            Ok(r) if r.code == 0 => done.push(st.what.clone()),
            Ok(r) => {
                ok = false;
                let msg = if !r.stderr.trim().is_empty() {
                    r.stderr.trim().to_string()
                } else {
                    format!("exit {}", r.code)
                };
                failed.push(json!({
                    "what": st.what,
                    "error": &msg[..msg.len().min(300)],
                }));
            }
            Err(e) => {
                ok = false;
                failed.push(json!({ "what": st.what, "error": e.0 }));
            }
        }
    }
    let mut out = json!({
        "ok": ok,
        "done": done,
        "failed": failed,
    });
    if !notes.is_empty() {
        out["notes"] = json!(notes);
    }
    if let Some(sk) = sys_kind {
        out["system"] = json!(sk);
    }
    Ok(out)
}

/// Write keyboard.json in one step (a reader sees the old or the new contents, never half).
fn write_saved(path: &Path, doc: &Value) -> std::io::Result<()> {
    let text = serde_json::to_string_pretty(doc).map_err(std::io::Error::other)?;
    nfua_common_rs::config::atomic_write_text(path, &format!("{text}\n"))
}
