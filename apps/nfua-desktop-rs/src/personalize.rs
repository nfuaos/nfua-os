//! Built-in `Personalization` dialog for `nfua-desktop-rs`.
//!
//! Styled with the official NFUA OS **C6 — Titanium Neon** (Code C Shapes) design
//! system via `nfua_common_rs::modern_ui` at 100–200% HiDPI in both Dark and Light themes
//! (`840×620` Fitts's-law landscape studio, single-column fallback below `700` logical px):
//! - Tab 1 (`Themes`): Curated 1-click Themes Gallery (`All (10)` | `Signature` | `Cozy Warm` |
//!   `Soft Pastel` | `Dark` | `Classic`) with live miniature desktop previews, mood & `Active`
//!   badges, and instant full-shell live application.
//! - Tab 2 (`Background`): `Background & Source` (`Picture` / `Solid color` / `Slideshow` /
//!   `Live wallpaper`, scene & colour theme pills) + `Motion, Fit & Power` (speed, 5–500 FPS
//!   cap with custom stepper/input, auto-pause toggles).
//! - Tab 3 (`Colors`):
//!   - Left card (`Appearance & Preview`, ~40%): `Appearance` (`Light` | `Dark` | `Custom` with
//!     shell/app split), `Accent colour on taskbar and title bars` toggle, and a live miniature
//!     desktop preview mirroring theme, accent, window frames, taskbar, corners & alignment.
//!   - Right card (`Color & Palette`, ~60%): unified color-picking zone with `Colour palette
//!     target` (`Accent colour` | `Window frames` | `Taskbar`), compact status readout, 37-swatch
//!     grid (`8×4` hues + full-width neutral row) immediately below, and `Custom colour...` /
//!     `Follow accent` / `Reset to default` actions right below the swatches.
//! - Tab 4 (`Layout & Style`): `Shell Layout` (`Taskbar alignment`, `Corners`, `Shell UI style`,
//!   `Start menu style`) + `Window Frames & Taskbar` (`Taskbar look`, button side/style,
//!   `Window physics`, `More color settings`).
//! - Tab 5 (`Desktop & Icons`): `Icons & Folders` (`Icon & folder style`, `Icon size`, toggles)
//!   + `Desktop System Icons` (`Desktop icon settings`, related Studio/Settings links).
//! - Sleek pinned bottom footer with right-aligned full-pill `Close` button.

use std::borrow::Cow;
use std::collections::{HashMap, HashSet};
use std::env;
use std::fs::{self, File};
use std::io::BufWriter;
use std::os::fd::AsRawFd;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

use crate::keytext::TextKeymap;
use nfua_common_rs::config;
use nfua_common_rs::i18n::{self, MsgKey};
use nfua_common_rs::icon_loader::{decode_png_bytes, IconLoader, IconPixmap};
use nfua_common_rs::ipc;
use nfua_common_rs::modern_ui::{
    draw_card, draw_toggle_switch, fill_rounded_rect, fill_rounded_rect_alpha, mix_rgb,
    stroke_rounded_rect, ModernTokens,
};
use nfua_common_rs::paths::{self, XdgKind};
use nfua_common_rs::shm_surface::{
    self, detect_scale_strict, PhysicalKeys, ShmSurface, NFUA_LOGO_BLUE, NFUA_LOGO_YELLOW, XK_DOWN,
    XK_ESCAPE, XK_LEFT, XK_RETURN, XK_RIGHT, XK_TAB, XK_UP,
};
use nfua_common_rs::text::{FontRole, TextEngine, TextMode};
use nfua_common_rs::theme::{self, FontSmoothing, ThemeMode, UiStyle, DEFAULT_ACCENT};
use nfua_common_rs::themes_gallery::{
    self, all_themes, CustomTheme, ThemeCategory, ThemePreset, WallpaperPresetHint,
};
use nfua_common_rs::wheel::WheelCoalescer;
use nfua_common_rs::window_geom;
use nfua_common_rs::window_icon;
use nfua_common_rs::xcursor::{CursorKind, CursorManager};
use serde_json::{json, Map, Value};
use x11rb::connection::Connection;
use x11rb::protocol::xproto::{AtomEnum, ConnectionExt, EventMask, PropMode, Window};
use x11rb::protocol::Event;
use x11rb::rust_connection::RustConnection;
use x11rb::wrapper::ConnectionExt as WrapperConnectionExt;

const XK_BACKSPACE: u32 = 0xff08;
const XK_KP_ENTER: u32 = 0xff8d;

/// Exact 24 solid background swatches (8x3 grid), matching `wallpaper.py` `COLORS`.
pub const BG_COLORS: [&str; 24] = [
    "#ff8c00", "#e81123", "#d13438", "#c30052", "#bf0077", "#9a0089", "#881798", "#744da9",
    "#10893e", "#107c10", "#018574", "#2d7d9a", "#0063b1", "#6b69d6", "#8e8cd8", "#8764b8",
    "#038387", "#486860", "#525e54", "#7e735f", "#4c4a48", "#515c6b", "#4a5459", "#000000",
];

/// Exact 37 unified color palette swatches (9x4 + Pure Black), matching `colours.py` `SWATCHES`.
pub const PALETTE_SWATCHES: [&str; 37] = [
    "#0078d7", "#0063b1", "#8e8cd8", "#6b69d6", "#8764b8", "#744da9", "#b146c2", "#881798",
    "#e3008c", "#bf0077", "#c30052", "#e81123", "#ea005e", "#d13438", "#ca5010", "#da3b01",
    "#ef6950", "#ff8c00", "#f7630c", "#ffb900", "#10893e", "#107c10", "#00cc6a", "#00b294",
    "#018574", "#038387", "#00b7c3", "#0099bc", "#2d7d9a", "#567c73", "#486860", "#498205",
    "#69797e", "#515c6b", "#4c4a48", "#7a7574", "#000000",
];

pub const WP_MODES: [(&str, &str); 4] = [
    ("picture", "Picture"),
    ("color", "Solid color"),
    ("slideshow", "Slideshow"),
    ("live", "Live wallpaper"),
];

/// Localized label for a background mode key (`picture`, `color`, `slideshow`, `live`).
pub fn wp_mode_label(key: &str) -> &'static str {
    match key {
        "picture" => i18n::t(MsgKey::StaticWallpaper),
        "color" => i18n::t(MsgKey::SolidColor),
        "live" => i18n::t(MsgKey::LiveWallpaper),
        _ => i18n::tr("Slideshow"),
    }
}

pub const WP_STYLES: [(&str, &str); 6] = [
    ("fill", "Fill"),
    ("fit", "Fit"),
    ("stretch", "Stretch"),
    ("tile", "Tile"),
    ("center", "Center"),
    ("span", "Span"),
];

pub const SLIDE_INTERVALS: [(u32, &str); 6] = [
    (1, "1 minute"),
    (10, "10 minutes"),
    (30, "30 minutes"),
    (60, "1 hour"),
    (360, "6 hours"),
    (1440, "1 day"),
];

pub const HUE_SHIFT_MODES: [(&str, &str); 4] = [
    ("off", "Off"),
    ("slow", "Slow"),
    ("medium", "Medium"),
    ("fast", "Fast"),
];

/// `Live wallpaper scene` pills, three balanced rows of four. `hue-shift` is a shortcut to the
/// picture's ambient hue shift (it animates the picture, see `HUE_SHIFT_MODES`); the retired
/// `starfield` is no pill but still runs when a config names it.
pub const LIVE_PRESETS: [(&str, &str); 13] = [
    ("off", "Off"),
    ("hue-shift", "Ambient Hue-Shift"),
    ("aurora-silk", "Aurora Silk"),
    ("polyhedra", "Polyhedra"),
    ("midnight-rain", "Midnight Rain"),
    ("sakura-night", "Sakura Night"),
    ("twilight-comets", "Twilight Comets"),
    ("cozy-embers", "Cozy Embers"),
    ("synthwave-grid", "Synthwave Grid"),
    ("bioluminescent", "Bioluminescent"),
    ("digital-rain", "Digital Rain"),
    ("constellation", "Constellation"),
    ("solar-system", "Solar System"),
];

/// Scene pills per row in the `Background` tab.
const LIVE_PRESETS_PER_ROW: usize = 4;

/// Localize a UI string via `i18n::tr`, with fallback Ukrainian entries for newly added scenes.
fn tr_personalize(raw: &'static str) -> &'static str {
    let translated = i18n::tr(raw);
    if !std::ptr::eq(translated.as_ptr(), raw.as_ptr()) {
        return translated;
    }
    if i18n::current_locale() == "uk" {
        match raw {
            "Solar System" => return "Сонячна система",
            "Solar System: all 8 spinning NASA-mapped planets plus Pluto orbiting an animated Sun." => {
                return "Сонячна система: усі 8 обертових планет із картами NASA та Плутон на орбіті навколо анімованого Сонця.";
            }
            _ => {}
        }
    }
    translated
}

/// `wallpaper.live` values of the procedural scenes (they take a `Color theme`).
pub fn is_procedural_live_scene(key: &str) -> bool {
    matches!(
        key,
        "aurora-silk"
            | "polyhedra"
            | "midnight-rain"
            | "sakura-night"
            | "twilight-comets"
            | "cozy-embers"
            | "synthwave-grid"
            | "bioluminescent"
            | "digital-rain"
            | "constellation"
            | "solar-system"
            | "starfield"
    )
}

/// One-line description under the scene pills.
fn live_scene_blurb(key: &str) -> &'static str {
    let raw = match key {
        "aurora-silk" => "Aurora Silk: ribbons of light; Northern Lights theme hangs real auroral curtains.",
        "polyhedra" => "Polyhedra: glowing wireframe solids turning in space.",
        "midnight-rain" => "Midnight Rain: neon bokeh and slanted rain over a wet midnight street.",
        "sakura-night" => "Sakura Night: cherry blossom petals tumbling under a full moon.",
        "twilight-comets" => "Twilight Comets: a glowing comet glides across a starry dusk sky.",
        "cozy-embers" => "Cozy Embers: warm hearth glow, rising sparks, and soft bokeh that swirl gently around your cursor.",
        "synthwave-grid" => "Synthwave Grid: sliced retro sunset sun, 4K starfield, and a glowing perspective neon grid.",
        "bioluminescent" => "Bioluminescent: deep ocean caustic rays and luminous plankton reacting to pointer motion.",
        "digital-rain" => "Digital Rain: ultra-crisp 4K cascading cipher glyphs with glowing heads and fading trails.",
        "constellation" => "Constellation: cursor-reactive neon star web with distance-faded threads and light ripple rings.",
        "solar-system" => "Solar System: all 8 spinning NASA-mapped planets plus Pluto orbiting an animated Sun.",
        "starfield" => "Starfield: a calm flight through softly twinkling stars.",
        _ => "Pick a scene to bring the desktop to life; it costs nothing while paused.",
    };
    tr_personalize(raw)
}

/// Size + FNV-1a hash of the first 64 KiB: the same picture copied under another name.
fn picture_identity(p: &Path) -> Option<(u64, u64)> {
    use std::io::Read;
    let f = File::open(p).ok()?;
    let len = f.metadata().ok()?.len();
    let mut head = Vec::with_capacity(64 * 1024);
    f.take(64 * 1024).read_to_end(&mut head).ok()?;
    let mut h: u64 = 0xcbf29ce484222325;
    for b in head {
        h ^= u64::from(b);
        h = h.wrapping_mul(0x100000001b3);
    }
    Some((len, h))
}

/// Existing picture files in order, each file once (same path, symlink, or identical copy), at most `max`.
fn dedup_pictures(candidates: impl IntoIterator<Item = PathBuf>, max: usize) -> Vec<PathBuf> {
    let mut out = Vec::new();
    let mut seen_paths = HashSet::new();
    let mut seen_files = HashSet::new();
    for p in candidates {
        if out.len() >= max {
            break;
        }
        if !p.is_file() {
            continue;
        }
        let canon = fs::canonicalize(&p).unwrap_or_else(|_| p.clone());
        if !seen_paths.insert(canon) {
            continue;
        }
        if let Some(id) = picture_identity(&p) {
            if !seen_files.insert(id) {
                continue;
            }
        }
        out.push(p);
    }
    out
}

/// Whether `a` and `b` name the same picture file (symlinks and `..` resolved when they exist).
fn same_picture(a: &Path, b: &Path) -> bool {
    a == b || matches!((fs::canonicalize(a), fs::canonicalize(b)), (Ok(x), Ok(y)) if x == y)
}

/// Animation speed pills (`wallpaper.live_speed`, multiplier of the procedural scenes' clock).
pub const LIVE_SPEEDS: [(f64, &str); 4] = [
    (0.25, "Zen (0.25\u{d7})"),
    (0.5, "Calm (0.5\u{d7})"),
    (1.0, "Normal (1\u{d7})"),
    (2.0, "Fast (2\u{d7})"),
];

/// One `Color theme` pill: config value, label, dot colour (`None` = the shell accent).
pub type LiveColorPill = (&'static str, &'static str, Option<(u8, u8, u8)>);

/// Colour theme pills of the procedural scenes (`wallpaper.live_color`), in two rows of four:
/// config value, label, and the dot colour that previews it (`None` = the shell accent).
pub const LIVE_COLORS: [LiveColorPill; 8] = [
    ("default", "Default", Some((0, 200, 255))),
    ("borealis", "Northern Lights", Some((0x14, 0xf1, 0x95))),
    ("accent", "Follow Accent", None),
    ("hue_shift", "Hue Shift", Some((0xff, 0x6e, 0xc8))),
    ("crimson", "Crimson", Some((0xff, 0x2e, 0x63))),
    ("emerald", "Emerald", Some((0x10, 0xe8, 0x7a))),
    ("violet", "Violet", Some((0xb0, 0x4c, 0xff))),
    ("gold", "Solar Gold", Some((0xff, 0xb7, 0x03))),
];

/// Frame rate cap pills (`wallpaper.live_fps`). A trailing `Custom` pill opens the stepper /
/// typed field for any cap in `MIN_LIVE_FPS..=MAX_LIVE_FPS`.
pub const LIVE_FPS_CAPS: [(i32, &str); 4] = [(20, "20 FPS"), (30, "30 FPS"), (60, "60 FPS"), (144, "144 FPS")];

/// Accepted `wallpaper.live_fps` range (shared with the desktop daemon's key table).
pub const MIN_LIVE_FPS: i32 = crate::MIN_LIVE_FPS;
pub const MAX_LIVE_FPS: i32 = crate::MAX_LIVE_FPS;

/// Stops the custom `−` / `+` stepper walks through: common display refresh rates plus round
/// numbers, so 160/165/240/360 Hz panels are one or two clicks away. Any other value can be typed.
pub const LIVE_FPS_STEPS: [i32; 28] = [
    5, 10, 15, 20, 24, 25, 30, 40, 48, 50, 60, 72, 75, 90, 100, 120, 144, 160, 165, 180, 200, 240,
    280, 300, 360, 400, 480, 500,
];

/// Whether `fps` is one of the fixed `LIVE_FPS_CAPS` presets.
pub fn is_preset_live_fps(fps: i32) -> bool {
    LIVE_FPS_CAPS.iter().any(|(v, _)| *v == fps)
}

/// Next stepper stop strictly above (`dir > 0`) or below (`dir < 0`) `cur`, clamped to the range.
pub fn step_live_fps_value(cur: i32, dir: i32) -> i32 {
    let cur = cur.clamp(MIN_LIVE_FPS, MAX_LIVE_FPS);
    let next = if dir > 0 {
        LIVE_FPS_STEPS.iter().copied().find(|&v| v > cur)
    } else if dir < 0 {
        LIVE_FPS_STEPS.iter().rev().copied().find(|&v| v < cur)
    } else {
        None
    };
    next.unwrap_or(cur).clamp(MIN_LIVE_FPS, MAX_LIVE_FPS)
}

/// Parse a typed custom FPS (digits, optional ` FPS` suffix); out-of-range values are clamped,
/// empty / non-numeric input yields `None`.
pub fn parse_custom_live_fps(input: &str) -> Option<i32> {
    let t = input.trim();
    let t = t
        .strip_suffix("FPS")
        .or_else(|| t.strip_suffix("fps"))
        .unwrap_or(t)
        .trim();
    if t.is_empty() || !t.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    // Saturate absurdly long digit strings instead of failing.
    let n = t.parse::<i64>().unwrap_or(i64::MAX);
    Some(crate::clamp_live_fps(n))
}

pub const ICON_SIZES: [(i32, &str); 3] = [
    (96, "Large icons"),
    (48, "Medium icons"),
    (32, "Small icons"),
];

pub const FOLDER_STYLES: [(&str, &str); 2] = [
    ("classic", "Classic / Rounded"),
    ("esports", "Esports"),
];

const BUNDLED_NAMES: [&str; 5] = [
    "nfua-crimson-chevron-4k",
    "nfua-midnight-silk-4k",
    "nfua-ember-ridge-4k",
    "nfua-emerald-blade-4k",
    "nfua-amethyst-eclipse-4k",
];

const BUNDLED_EXTS: [&str; 5] = [".jpg", ".jpeg", ".png", ".webp", ".bmp"];

/// Category filter pills shown at the top of the `Themes` gallery tab.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ThemeFilter {
    All,
    Signature,
    CozyWarm,
    SoftPastel,
    Dark,
    Classic,
    Custom,
}

impl ThemeFilter {
    pub const ALL: [Self; 7] = [
        Self::All,
        Self::Signature,
        Self::CozyWarm,
        Self::SoftPastel,
        Self::Dark,
        Self::Classic,
        Self::Custom,
    ];

    pub fn label(self) -> &'static str {
        let raw = match self {
            Self::All => "All (10)",
            Self::Signature => "Signature",
            Self::CozyWarm => "Cozy Warm",
            Self::SoftPastel => "Soft Pastel",
            Self::Dark => return i18n::t(MsgKey::Dark),
            Self::Classic => "Classic",
            Self::Custom => return i18n::t(MsgKey::Custom),
        };
        i18n::tr(raw)
    }

    pub const fn matches(self, preset: &ThemePreset) -> bool {
        match self {
            Self::All => true,
            Self::Signature => matches!(preset.category, ThemeCategory::Signature),
            Self::CozyWarm => matches!(preset.category, ThemeCategory::CozyWarm),
            Self::SoftPastel => matches!(preset.category, ThemeCategory::PastelSoft),
            Self::Dark => preset.dark_mode,
            Self::Classic => !preset.rounded_corners,
            Self::Custom => false,
        }
    }

    pub fn matches_custom(self, custom: &CustomTheme) -> bool {
        match self {
            Self::All | Self::Custom => true,
            Self::Signature => matches!(custom.category, ThemeCategory::Signature),
            Self::CozyWarm => matches!(custom.category, ThemeCategory::CozyWarm),
            Self::SoftPastel => matches!(custom.category, ThemeCategory::PastelSoft),
            Self::Dark => custom.dark_mode,
            Self::Classic => !custom.rounded_corners,
        }
    }
}

/// Community themes showcase URL opened by the `Community Themes` link.
pub const COMMUNITY_THEMES_URL: &str = "https://nfuaos.org/themes";

/// Return `(global_index, preset)` pairs matching `filter`, preserving gallery order.
pub fn filtered_themes(filter: ThemeFilter) -> Vec<(usize, &'static ThemePreset)> {
    all_themes()
        .iter()
        .enumerate()
        .filter(|(_, p)| filter.matches(p))
        .collect()
}

/// Compact mood pill label displayed on each curated theme card.
pub fn theme_badge_label(preset: &ThemePreset) -> &'static str {
    if !preset.rounded_corners {
        i18n::tr("Sharp")
    } else if matches!(preset.category, ThemeCategory::PastelSoft) {
        i18n::tr("Pastel")
    } else if !preset.dark_mode {
        i18n::tr("Warm Light")
    } else {
        i18n::t(MsgKey::Dark)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PaletteTarget {
    Accent,
    Frames,
    Taskbar,
}

impl PaletteTarget {
    pub fn label(self) -> &'static str {
        match self {
            Self::Accent => i18n::t(MsgKey::AccentColor),
            Self::Frames => i18n::tr("Window frames"),
            Self::Taskbar => i18n::tr("Taskbar"),
        }
    }
}

/// Returns `true` when external helper commands (`nfua-theme`, `nfua-taskbar`, `nfua-wm`, etc.)
/// must NOT be spawned (unit tests, `NFUA_DESKTOP_TEST=1`, or automated agent session).
pub fn is_external_spawn_blocked() -> bool {
    cfg!(test)
        || env::var("NFUA_DESKTOP_TEST").ok().as_deref() == Some("1")
        || paths::in_automation()
}

fn app_cfg_path(app_id: &str) -> PathBuf {
    if app_id == "desktop" {
        if let Ok(s) = env::var("NFUA_DESKTOP_CONFIG_DIR") {
            if !s.is_empty() {
                return PathBuf::from(s).join("config.json");
            }
        }
    }
    paths::app_dir(XdgKind::Config, app_id)
        .unwrap_or_else(|_| paths::xdg_base(XdgKind::Config).join("nfua").join(app_id))
        .join("config.json")
}

/// Window button styles: stored word and label.
pub const BUTTON_STYLES: [(&str, &str); 3] = [("classic", "Classic"), ("modern", "Modern Pills"), ("dots", "Color Dots")];

/// A known button style word, else `classic`.
pub fn normalize_button_style(s: &str) -> &'static str {
    let s = s.trim().to_ascii_lowercase();
    BUTTON_STYLES.iter().map(|(id, _)| *id).find(|id| *id == s).unwrap_or("classic")
}

/// Window physics modes: stored word and label.
pub const WINDOW_PHYSICS_MODES: [(&str, &str); 3] = [
    ("off", "Instant (Off)"),
    ("springs", "Crisp Springs"),
    ("elastic", "Elastic"),
];

/// A known window physics mode, else `off`.
pub fn normalize_window_physics(s: &str) -> &'static str {
    let s = s.trim().to_ascii_lowercase();
    WINDOW_PHYSICS_MODES.iter().map(|(id, _)| *id).find(|id| *id == s).unwrap_or("off")
}

/// Control 1 — taskbar alignment (`taskbar/config.json` `alignment`): stored word and label.
pub const TASKBAR_ALIGNMENTS: [(&str, &str); 2] = [("left", "Left"), ("center", "Centered")];

/// Control 2 — window corners (`frames/config.json` `corner_radius`, logical px): value and label.
/// Same steps as the Settings `Window frames` page.
pub const CORNER_SIZES: [(i32, &str); 4] = [(0, "Sharp (Square)"), (4, "Small"), (8, "Medium"), (12, "Large")];

/// Control 3 — shell UI style (`theme.json` `ui_style`): value and label.
pub const SHELL_UI_STYLES: [(UiStyle, &str); 2] = [(UiStyle::Classic, "Classic"), (UiStyle::Modern, "Titanium Neon")];

/// Control 4 — Start menu layout (`startmenu/config.json` `layout`): stored word and label.
pub const START_MENU_LAYOUTS: [(&str, &str); 2] = [("classic", "Classic (2-column)"), ("modern", "Modern (Grid)")];

/// The `CORNER_SIZES` step closest to `radius` (ties go to the smaller step; any rounding at all
/// never reads as `Sharp`).
pub fn corner_size_index(radius: i32) -> usize {
    if radius <= 0 {
        return 0;
    }
    CORNER_SIZES
        .iter()
        .enumerate()
        .skip(1)
        .min_by_key(|(_, (v, _))| (v - radius).abs())
        .map(|(i, _)| i)
        .unwrap_or(0)
}

/// A known Start menu layout word, else `classic` (the Start menu's own default).
pub fn normalize_startmenu_layout(s: &str) -> &'static str {
    if s.trim().eq_ignore_ascii_case("modern") {
        "modern"
    } else {
        "classic"
    }
}

fn write_dotted(path: &Path, key: &str, val: Value) -> Result<(), String> {
    let mut root = config::read(path);
    config::set_in(&mut root, key, val);
    config::atomic_write_json(path, &root).map_err(|e| e.to_string())
}

fn write_dotted_batch(path: &Path, pairs: &[(&str, Value)]) -> Result<(), String> {
    let mut root = config::read(path);
    for (k, v) in pairs {
        config::set_in(&mut root, k, v.clone());
    }
    config::atomic_write_json(path, &root).map_err(|e| e.to_string())
}

fn spawn_detached_safe(prog: &str, args: &[&str]) {
    if is_external_spawn_blocked() {
        return;
    }
    let _ = paths::spawn_reaped(
        Command::new(prog)
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null()),
    );
}

/// `prog` is an executable file in one of the `$PATH` folders.
fn on_path(prog: &str) -> bool {
    env::var_os("PATH").is_some_and(|dirs| {
        env::split_paths(&dirs).any(|d| {
            let f = d.join(prog);
            fs::metadata(&f).is_ok_and(|m| {
                use std::os::unix::fs::PermissionsExt;
                m.is_file() && m.permissions().mode() & 0o111 != 0
            })
        })
    })
}

/// The commands that make window frames show a frames-settings change: `nfua-wm --reload` (the window
/// manager reads `frames/config.json` itself), plus the older frames tool with its own arguments only
/// where it is still installed.
pub fn frames_reload_commands(legacy_args: &[&str], legacy_installed: bool) -> Vec<(String, Vec<String>)> {
    let mut out = vec![("nfua-wm".to_string(), vec!["--reload".to_string()])];
    if legacy_installed && !legacy_args.is_empty() {
        out.push(("nfua-frames".to_string(), legacy_args.iter().map(|a| (*a).to_string()).collect()));
    }
    out
}

/// Ask the window manager to show the frames settings that were just written.
fn notify_frames(legacy_args: &[&str]) {
    if is_external_spawn_blocked() {
        return;
    }
    for (prog, args) in frames_reload_commands(legacy_args, on_path("nfua-frames")) {
        let args: Vec<&str> = args.iter().map(String::as_str).collect();
        spawn_detached_safe(&prog, &args);
    }
}

/// Icon names for the Personalization window, best first. Only NFUA names: `nfua-personalize`
/// always resolves (an installed NFUA file, else the built-in native vector icon), so the window
/// never inherits a wallpaper / theme / desktop icon from the active third-party icon theme.
pub const PERSONALIZE_ICON_KEYS: &[&str] = &["nfua-personalize", "nfua-settings-cp-personalization"];

/// `WM_CLASS` instance of the Personalization window. The taskbar groups and picks button icons by
/// the `nfua-*` instance, so this must name the personalization icon, not the desktop's.
pub const PERSONALIZE_WM_INSTANCE: &str = "nfua-personalize";

/// `_NET_WM_ICON` sizes: up to 128 px so the title bar and the task switcher stay sharp at 200 %+.
pub const PERSONALIZE_ICON_SIZES: &[u32] = &[16, 24, 32, 48, 64, 96, 128];

/// The first of `keys` that `has(key)` finds; one name for every size, so all sizes show the same icon.
pub fn pick_icon_key<'a>(keys: &[&'a str], mut has: impl FnMut(&str) -> bool) -> Option<&'a str> {
    keys.iter().copied().find(|k| has(k))
}

/// `_NET_WM_PID` and a crisp multi-size `_NET_WM_ICON` for the Personalization window.
fn set_personalize_icon(conn: &RustConnection, win: Window) {
    let mut loader = IconLoader::new();
    let Some(key) = pick_icon_key(PERSONALIZE_ICON_KEYS, |k| loader.load(k, 64).is_some()) else {
        window_geom::set_wm_pid(conn, win);
        return;
    };
    let icons: Vec<IconPixmap> =
        PERSONALIZE_ICON_SIZES.iter().filter_map(|&sz| loader.load(key, sz).cloned()).collect();
    let refs: Vec<&IconPixmap> = icons.iter().collect();
    let payload = window_icon::encode_net_wm_icon(&refs);
    window_geom::set_wm_pid(conn, win);
    if payload.is_empty() {
        return;
    }
    let atom = conn.intern_atom(false, b"_NET_WM_ICON").ok().and_then(|c| c.reply().ok());
    if let Some(a) = atom {
        let _ = conn.change_property32(PropMode::REPLACE, win, a.atom, AtomEnum::CARDINAL, &payload);
    }
}

fn notify_desktop_daemon_reload() {
    if is_external_spawn_blocked() {
        return;
    }
    let sock = crate::socket_path();
    let _ = ipc::ask(&sock, "reload", Duration::from_millis(200));
}

pub fn discover_bundled_wallpapers() -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    if let Ok(d) = env::var("NFUA_DESKTOP_BACKGROUNDS_DIR") {
        if !d.is_empty() {
            dirs.push(PathBuf::from(d));
        }
    }
    dirs.push(PathBuf::from("/usr/share/backgrounds/nfua"));
    dirs.push(paths::xdg_base(XdgKind::Data).join("backgrounds/nfua"));
    if let Ok(exe) = env::current_exe() {
        for anc in exe.ancestors().take(5) {
            dirs.push(anc.join("nfua-backgrounds/artwork"));
        }
    }
    for d in dirs {
        if !d.is_dir() {
            continue;
        }
        let mut found = Vec::new();
        let mut seen = HashSet::new();
        for stem in BUNDLED_NAMES {
            for ext in BUNDLED_EXTS {
                let p = d.join(format!("{stem}{ext}"));
                if p.is_file() {
                    if let Some(bn) = p.file_name().and_then(|s| s.to_str()) {
                        seen.insert(bn.to_ascii_lowercase());
                    }
                    found.push(p);
                    break;
                }
            }
        }
        if !found.is_empty() {
            if let Ok(rd) = fs::read_dir(&d) {
                let mut extra: Vec<PathBuf> = rd
                    .flatten()
                    .map(|e| e.path())
                    .filter(|p| {
                        p.is_file()
                            && p.file_name()
                                .and_then(|s| s.to_str())
                                .map(|n| {
                                    let low = n.to_ascii_lowercase();
                                    !n.starts_with('.')
                                        && !seen.contains(&low)
                                        && BUNDLED_EXTS.iter().any(|e| low.ends_with(e))
                                })
                                .unwrap_or(false)
                    })
                    .collect();
                extra.sort();
                found.extend(extra);
            }
            return found;
        }
    }
    Vec::new()
}

// ---------------------------------------------------------------------------
// PersonalizeState (100% pure & unit-testable state + config writers)
// ---------------------------------------------------------------------------

fn color_is_light(rgb: (u8, u8, u8)) -> bool {
    (u32::from(rgb.0) * 299 + u32::from(rgb.1) * 587 + u32::from(rgb.2) * 114) >= 128_000
}

fn resolve_mode_tokens(is_light: bool, accent_hex: &str) -> ModernTokens {
    let palette = nfua_common_rs::modern_ui::current_palette_id();
    let mut tok = ModernTokens::for_palette(palette, is_light, accent_hex);
    let overrides = nfua_common_rs::modern_ui::current_custom_colors();
    if overrides.is_empty() {
        return tok;
    }
    let get = |k: &str| {
        overrides
            .get(k)
            .and_then(Value::as_str)
            .and_then(theme::hex_to_rgb)
    };
    let override_light = get("canvas")
        .or_else(|| get("card"))
        .map(color_is_light);
    if is_light {
        if override_light == Some(true) {
            if let Some(c) = get("canvas") { tok.canvas = c; }
            if let Some(c) = get("sidebar") { tok.sidebar = c; }
            if let Some(c) = get("card") { tok.card = c; }
            if let Some(c) = get("card2") { tok.card2 = c; }
            if let Some(c) = get("hover") { tok.hover = c; }
            if let Some(c) = get("border") { tok.border = c; }
            if let Some(c) = get("border_strong") { tok.border_strong = c; }
            if let Some(c) = get("text") { tok.text = c; }
            if let Some(c) = get("muted") { tok.muted = c; }
            if let Some(c) = get("success") { tok.success = c; }
            if let Some(c) = get("warning") { tok.warning = c; }
            if let Some(c) = get("danger") { tok.danger = c; }
            tok.accent = theme::ensure_visible_on_bg(tok.accent, tok.card, 3.5);
            if theme::contrast_ratio_rgb(tok.accent, tok.canvas) < 3.5 {
                tok.accent = theme::ensure_visible_on_bg(tok.accent, tok.canvas, 3.5);
            }
            tok.accent_ink = theme::contrast_ink(tok.accent);
            tok.accent_soft = mix_rgb(tok.card, tok.accent, 0.14);
            tok.text = theme::ensure_visible_on_bg(tok.text, tok.card, 4.5);
            tok.muted = theme::ensure_visible_on_bg(tok.muted, tok.card, 4.5);
        }
    } else if override_light != Some(true) {
        tok.apply_overrides(&overrides);
    }
    tok
}

fn resolve_studio_tokens(st: &PersonalizeState) -> ModernTokens {
    resolve_mode_tokens(st.is_light(), &st.accent)
}

#[derive(Debug, Clone)]
pub struct PersonalizeState {
    // Section 1: Background
    pub wp_mode: String,
    pub wp_color: String,
    pub wp_image: String,
    pub wp_style: String,
    pub wp_history: Vec<String>,
    pub slide_folder: String,
    pub slide_interval_min: u32,
    pub slide_shuffle: bool,
    pub hue_shift: String,
    pub live_mode: String,
    /// `wallpaper.live_speed` (default 0.5) and `wallpaper.live_fps` (default: monitor Hz, else 60).
    pub live_speed: f64,
    pub live_fps: i32,
    /// `wallpaper.live_color` (one of `LIVE_COLORS`, default `"default"`).
    pub live_color: String,
    /// UI-only: the `Custom` FPS pill is selected (stepper row visible) even if the value
    /// currently matches a preset.
    pub fps_custom_open: bool,
    /// UI-only: digits being typed into the custom FPS field (`Some` while it has focus).
    pub fps_edit: Option<String>,
    pub pause_on_covered: bool,
    pub pause_on_battery: bool,
    pub avail_pictures: Vec<PathBuf>,

    // Section 2: Colors & Shell Style
    pub apps_mode: ThemeMode,
    pub shell_mode: ThemeMode,
    pub ui_style: UiStyle,
    pub custom_mode_open: bool,
    pub accent: String,
    pub palette_target: PaletteTarget,
    pub frames_title_active: String,
    pub frames_follow_accent: bool,
    pub frames_corner_radius: i32,
    pub frames_button_side: String,
    /// `classic`, `modern` or `dots` (frames `button_style`).
    pub frames_button_style: String,
    /// `off`, `springs` or `elastic` (frames `window_physics`).
    pub frames_window_physics: String,
    pub taskbar_accent_on: bool,
    pub taskbar_accent_color: Option<String>,
    pub taskbar_style: String,
    pub taskbar_alignment: String,
    /// `classic` or `modern` (`startmenu/config.json` `layout`).
    pub startmenu_layout: String,

    // Section 3: Desktop icons
    pub icon_size: i32,
    pub show_icons: bool,
    pub auto_arrange: bool,
    pub align_to_grid: bool,
    pub folder_style: String,
    pub special_pc: bool,
    pub special_home: bool,
    pub special_trash: bool,
    pub special_network: bool,
    pub special_control_panel: bool,
    pub hide_duplicates: bool,
    pub shortcut_arrow: bool,

    // Section 0: Curated Themes Gallery & User Custom Themes
    pub active_theme_id: Option<String>,
    pub theme_filter: ThemeFilter,
    pub user_themes: Vec<CustomTheme>,

    // Transient UI status message
    pub status_msg: String,
}

impl PersonalizeState {
    pub fn load() -> Self {
        let _ = i18n::reload_active_locale();
        let dmap = config::read(&app_cfg_path("desktop"));
        let get_s = |m: &Map<String, Value>, k: &str, def: &str| -> String {
            config::get_in(m, k)
                .and_then(Value::as_str)
                .unwrap_or(def)
                .to_string()
        };
        let get_b = |m: &Map<String, Value>, k: &str, def: bool| -> bool {
            config::get_in(m, k).and_then(Value::as_bool).unwrap_or(def)
        };
        let get_i = |m: &Map<String, Value>, k: &str, def: i32| -> i32 {
            config::get_in(m, k)
                .and_then(|v| v.as_i64().or_else(|| v.as_f64().map(|f| f.round() as i64)))
                .map(|n| n as i32)
                .unwrap_or(def)
        };

        let mut wp_image = get_s(&dmap, "wallpaper.image", "");
        let wp_color = theme::parse_hex(&get_s(&dmap, "wallpaper.color", "#000000"))
            .unwrap_or_else(|| "#000000".into());
        let wp_style = get_s(&dmap, "wallpaper.style", "fill");
        let hue_shift = get_s(&dmap, "wallpaper_hue_shift", "off");
        let live_mode = get_s(&dmap, "wallpaper.live", "off");
        let raw_mode = get_s(&dmap, "wallpaper.mode", "");
        if raw_mode.is_empty() && wp_image.is_empty() && (live_mode.is_empty() || live_mode == "off") {
            if let Some(def) = crate::default_system_wallpaper() {
                wp_image = def;
            }
        }
        let wp_mode = if live_mode != "off" && !live_mode.is_empty() && live_mode != "hue-shift" {
            "live".to_string()
        } else if !raw_mode.is_empty() {
            raw_mode
        } else if !wp_image.is_empty() {
            "picture".to_string()
        } else {
            "color".to_string()
        };

        let wp_history: Vec<String> = config::get_in(&dmap, "wallpaper_history")
            .and_then(Value::as_array)
            .map(|a| {
                a.iter()
                    .filter_map(Value::as_str)
                    .map(String::from)
                    .collect()
            })
            .unwrap_or_default();

        // Available pictures (bundled + current + history, deduplicated, max 10)
        let mut candidates = discover_bundled_wallpapers();
        if !wp_image.is_empty() {
            candidates.push(PathBuf::from(&wp_image));
        }
        candidates.extend(wp_history.iter().map(PathBuf::from));
        let avail_pictures = dedup_pictures(candidates, 10);

        // Theme & global shell UI style
        let th = theme::current_theme();
        let ui_style = theme::ui_style();
        let custom_mode_open = th.apps_mode != th.shell_mode;

        // Window frames config
        let fmap = config::read(&app_cfg_path("frames"));
        let frames_follow_accent = get_b(&fmap, "title_follow_accent", false);
        let raw_title = get_s(&fmap, "title_active", "#000000");
        let frames_title_active = if raw_title == "default" || raw_title.is_empty() {
            "#000000".to_string()
        } else {
            theme::parse_hex(&raw_title).unwrap_or_else(|| "#000000".into())
        };
        let frames_corner_radius = get_i(&fmap, "corner_radius", 0).clamp(0, 24);
        let frames_button_side = {
            let s = get_s(&fmap, "button_side", "right");
            if s == "left" {
                "left".to_string()
            } else {
                "right".to_string()
            }
        };
        let frames_button_style = normalize_button_style(&get_s(&fmap, "button_style", "classic")).to_string();
        let frames_window_physics = normalize_window_physics(&get_s(&fmap, "window_physics", "off")).to_string();

        // Taskbar config
        let tmap = config::read(&app_cfg_path("taskbar"));
        let taskbar_accent_on = get_b(&tmap, "accent", false);
        let taskbar_accent_color = config::get_in(&tmap, "colors.accent")
            .and_then(Value::as_str)
            .and_then(theme::parse_hex);
        let taskbar_style = {
            let s = get_s(&tmap, "style", "classic");
            if s == "modern" {
                "modern".to_string()
            } else {
                "classic".to_string()
            }
        };
        let taskbar_alignment = {
            let s = get_s(&tmap, "alignment", "center");
            if s == "left" {
                "left".to_string()
            } else {
                "center".to_string()
            }
        };

        // Start menu layout
        let smap = config::read(&app_cfg_path("startmenu"));
        let startmenu_layout = normalize_startmenu_layout(&get_s(&smap, "layout", "classic")).to_string();

        // Explorer folder style
        let emap = config::read(&app_cfg_path("explorer"));
        let folder_style = {
            let s = get_s(&emap, "folder_icons", "esports");
            if s == "classic" {
                "classic".to_string()
            } else {
                "esports".to_string()
            }
        };

        Self {
            wp_mode,
            wp_color,
            wp_image,
            wp_style,
            wp_history,
            slide_folder: get_s(&dmap, "wallpaper.slideshow.folder", ""),
            slide_interval_min: get_i(&dmap, "wallpaper.slideshow.interval_min", 30).clamp(1, 1440)
                as u32,
            slide_shuffle: get_b(&dmap, "wallpaper.slideshow.shuffle", false),
            hue_shift,
            live_mode,
            live_speed: config::get_in(&dmap, "wallpaper.live_speed")
                .and_then(|v| v.as_f64().or_else(|| v.as_str().and_then(|s| s.trim().parse::<f64>().ok())))
                .filter(|v| v.is_finite())
                .unwrap_or(0.5)
                .clamp(0.1, 4.0),
            live_fps: crate::clamp_live_fps(get_i(&dmap, "wallpaper.live_fps", crate::default_live_fps()) as i64),
            live_color: crate::live_engine::LiveColor::parse(&get_s(&dmap, "wallpaper.live_color", "default"))
                .key()
                .to_string(),
            fps_custom_open: false,
            fps_edit: None,
            pause_on_covered: get_b(&dmap, "wallpaper.pause_on_covered", true),
            pause_on_battery: get_b(&dmap, "wallpaper.pause_on_battery", true),
            avail_pictures,
            apps_mode: th.apps_mode,
            shell_mode: th.shell_mode,
            ui_style,
            custom_mode_open,
            accent: th.accent,
            palette_target: PaletteTarget::Accent,
            frames_title_active,
            frames_follow_accent,
            frames_corner_radius,
            frames_button_side,
            frames_button_style,
            frames_window_physics,
            taskbar_accent_on,
            taskbar_accent_color,
            taskbar_style,
            taskbar_alignment,
            startmenu_layout,
            icon_size: get_i(&dmap, "icon_size", 48).clamp(8, 512),
            show_icons: get_b(&dmap, "show_icons", true),
            auto_arrange: get_b(&dmap, "auto_arrange", false),
            align_to_grid: get_b(&dmap, "align_to_grid", true),
            folder_style,
            special_pc: get_b(&dmap, "special.pc", true),
            special_home: get_b(&dmap, "special.home", true),
            special_trash: get_b(&dmap, "special.trash", true),
            special_network: get_b(&dmap, "special.network", false),
            special_control_panel: get_b(&dmap, "special.control_panel", false),
            hide_duplicates: get_b(&dmap, "hide_duplicates", true),
            shortcut_arrow: get_b(&dmap, "shortcut_arrow", true),
            active_theme_id: themes_gallery::active_theme_id(),
            theme_filter: ThemeFilter::All,
            user_themes: themes_gallery::load_user_themes(),
            status_msg: String::new(),
        }
    }

    pub fn is_light(&self) -> bool {
        self.apps_mode == ThemeMode::Light
    }

    pub fn color_mode_index(&self) -> usize {
        if self.custom_mode_open || self.apps_mode != self.shell_mode {
            2
        } else if self.apps_mode == ThemeMode::Light {
            0
        } else {
            1
        }
    }

    pub fn target_bar_color(&self, target: PaletteTarget) -> (u8, u8, u8) {
        let hex = match target {
            PaletteTarget::Accent => self.accent.as_str(),
            PaletteTarget::Frames => {
                if self.frames_follow_accent {
                    self.accent.as_str()
                } else {
                    self.frames_title_active.as_str()
                }
            }
            PaletteTarget::Taskbar => {
                if !self.taskbar_accent_on {
                    "#000000"
                } else if let Some(ref c) = self.taskbar_accent_color {
                    c.as_str()
                } else {
                    self.accent.as_str()
                }
            }
        };
        theme::hex_to_rgb(hex).unwrap_or((0, 0, 0))
    }

    pub fn target_current_color(&self) -> Option<String> {
        match self.palette_target {
            PaletteTarget::Accent => Some(self.accent.clone()),
            PaletteTarget::Frames => Some(if self.frames_follow_accent {
                self.accent.clone()
            } else {
                self.frames_title_active.clone()
            }),
            PaletteTarget::Taskbar => {
                if !self.taskbar_accent_on {
                    None
                } else if let Some(ref c) = self.taskbar_accent_color {
                    Some(c.clone())
                } else {
                    Some(self.accent.clone())
                }
            }
        }
    }

    pub fn can_follow_target(&self) -> bool {
        match self.palette_target {
            PaletteTarget::Accent => false,
            PaletteTarget::Frames => !self.frames_follow_accent,
            PaletteTarget::Taskbar => !(self.taskbar_accent_on && self.taskbar_accent_color.is_none()),
        }
    }

    pub fn can_reset_target(&self) -> bool {
        match self.palette_target {
            PaletteTarget::Accent => self.accent != DEFAULT_ACCENT,
            PaletteTarget::Frames => self.frames_follow_accent || self.frames_title_active != "#000000",
            PaletteTarget::Taskbar => self.taskbar_accent_on || self.taskbar_accent_color.is_some(),
        }
    }

    /// `Accent colour on taskbar and title bars` reads as on only when both surfaces use it.
    pub fn accent_on_bars(&self) -> bool {
        self.taskbar_accent_on && self.frames_follow_accent
    }

    // ---- Section 0 mutations (Curated Themes Gallery) ----

    pub fn set_theme_filter(&mut self, filter: ThemeFilter) {
        self.theme_filter = filter;
    }

    /// Apply a curated theme preset atomically across shell/frames/taskbar/desktop configs,
    /// reload `PersonalizeState`, and notify live shell daemons via existing IPC hooks.
    pub fn apply_theme_preset(&mut self, preset: &ThemePreset) -> Result<(), String> {
        themes_gallery::apply_theme(preset)?;
        let prev_filter = self.theme_filter;
        let prev_target = self.palette_target;
        *self = Self::load();
        self.theme_filter = prev_filter;
        self.palette_target = prev_target;
        self.status_msg = format!("Applied theme: {}", preset.name);
        spawn_detached_safe("nfua-theme", &["--apply"]);
        notify_frames(&["--sync-accent"]);
        notify_desktop_daemon_reload();
        Ok(())
    }

    /// Reload saved user/community `.nfua-theme.json` themes from `$XDG_CONFIG_HOME/nfua/themes`.
    pub fn reload_user_themes(&mut self) {
        self.user_themes = themes_gallery::load_user_themes();
    }

    /// Snapshot the user's current live desktop configuration into `$XDG_CONFIG_HOME/nfua/themes`
    /// so they can safely test themes and revert in one click.
    pub fn save_current_as_custom(&mut self) -> Result<CustomTheme, String> {
        let mut captured = themes_gallery::CustomTheme::capture_current("My Custom Look", "User");
        let existing = themes_gallery::load_user_themes();
        if existing.iter().any(|t| t.id == captured.id) {
            for n in 2u32..=999 {
                let cand_name = format!("My Custom Look {n}");
                let cand_id = themes_gallery::slugify_theme_id(&cand_name);
                if !existing.iter().any(|t| t.id == cand_id) {
                    captured.name = cand_name;
                    captured.id = cand_id;
                    break;
                }
            }
        }
        themes_gallery::save_user_theme(&captured)?;
        self.reload_user_themes();
        if !self.theme_filter.matches_custom(&captured) {
            self.theme_filter = ThemeFilter::All;
        }
        self.status_msg = format!("Saved current look as \"{}\"", captured.name);
        Ok(captured)
    }

    /// Apply a saved or created [`CustomTheme`] across all shell configs and reload live daemons.
    pub fn apply_custom_theme(&mut self, custom: &CustomTheme) -> Result<(), String> {
        themes_gallery::apply_custom_theme(custom)?;
        let prev_filter = self.theme_filter;
        let prev_target = self.palette_target;
        *self = Self::load();
        self.theme_filter = prev_filter;
        self.palette_target = prev_target;
        self.status_msg = format!("Applied theme: {}", custom.name);
        spawn_detached_safe("nfua-theme", &["--apply"]);
        notify_frames(&["--sync-accent"]);
        notify_desktop_daemon_reload();
        Ok(())
    }

    /// Validate, save, and apply a custom theme created or edited in the Theme Creator.
    pub fn save_and_apply_custom_theme(&mut self, mut custom: CustomTheme) -> Result<CustomTheme, String> {
        if custom.id.trim().is_empty() {
            let mut slug = themes_gallery::slugify_theme_id(&custom.name);
            if slug.is_empty() {
                slug = "custom-theme".to_string();
            }
            custom.id = slug;
        }
        if themes_gallery::find_theme(&custom.id).is_some() {
            let trimmed = custom.id.trim_end_matches('-');
            let mut next_id = format!("{trimmed}-custom");
            if next_id.len() > 48 {
                next_id.truncate(48);
                next_id = next_id.trim_end_matches('-').to_string();
            }
            custom.id = next_id;
        }
        themes_gallery::validate_custom_theme(&custom)?;
        themes_gallery::save_user_theme(&custom)?;
        self.apply_custom_theme(&custom)?;
        Ok(custom)
    }

    /// Delete a saved user custom theme by index in `self.user_themes`.
    pub fn delete_custom_theme(&mut self, idx: usize) -> Result<bool, String> {
        let Some(entry) = self.user_themes.get(idx).cloned() else {
            return Ok(false);
        };
        let deleted = themes_gallery::delete_user_theme(&entry.id)?;
        self.reload_user_themes();
        if deleted {
            if self.active_theme_id.as_deref() == Some(entry.id.as_str()) {
                self.active_theme_id = None;
                let _ = config::merge_write(&theme::theme_file(), &Map::new(), &["active_preset"], true);
            }
            self.status_msg = format!("Deleted custom theme: {}", entry.name);
        }
        Ok(deleted)
    }

    /// Parse, validate, import into `$XDG_CONFIG_HOME/nfua/themes`, and apply a `.nfua-theme.json` file.
    pub fn import_and_apply_theme_file(&mut self, src_path: &Path) -> Result<CustomTheme, String> {
        let config_root = paths::xdg_base(XdgKind::Config);
        let imported = themes_gallery::import_theme_file_into(src_path, &config_root)?;
        self.apply_custom_theme(&imported)?;
        self.status_msg = format!("Imported & applied: {}", imported.name);
        Ok(imported)
    }

    /// Open `https://nfuaos.org/themes` in the user's browser (skipped in test/automation sandboxes).
    pub fn open_community_themes(&mut self) {
        self.status_msg = format!("Opening {COMMUNITY_THEMES_URL}...");
        if !is_external_spawn_blocked() {
            let _ = paths::spawn_reaped(Command::new("xdg-open").arg(COMMUNITY_THEMES_URL));
        }
    }

    // ---- Section 1 mutations ----

    pub fn set_wp_mode(&mut self, mode: &str) {
        self.wp_mode = mode.to_string();
        let dpath = app_cfg_path("desktop");
        match mode {
            "color" => {
                self.live_mode = "off".into();
                self.hue_shift = "off".into();
                let _ = write_dotted_batch(
                    &dpath,
                    &[
                        ("wallpaper.mode", json!("color")),
                        ("wallpaper.image", json!("")),
                        ("wallpaper.live", json!("off")),
                        ("wallpaper_hue_shift", json!("off")),
                    ],
                );
            }
            "picture" => {
                self.live_mode = "off".into();
                self.hue_shift = "off".into();
                if self.wp_image.is_empty() {
                    if let Some(first) = self.avail_pictures.first() {
                        self.wp_image = first.to_string_lossy().to_string();
                    }
                }
                let _ = write_dotted_batch(
                    &dpath,
                    &[
                        ("wallpaper.mode", json!("picture")),
                        ("wallpaper.image", json!(self.wp_image)),
                        ("wallpaper.live", json!("off")),
                        ("wallpaper_hue_shift", json!("off")),
                    ],
                );
            }
            "slideshow" => {
                self.live_mode = "off".into();
                self.hue_shift = "off".into();
                let _ = write_dotted_batch(
                    &dpath,
                    &[
                        ("wallpaper.mode", json!("slideshow")),
                        ("wallpaper.live", json!("off")),
                        ("wallpaper_hue_shift", json!("off")),
                    ],
                );
            }
            "live" => {
                if !is_procedural_live_scene(&self.live_mode) {
                    self.live_mode = "aurora-silk".into();
                }
                self.hue_shift = "off".into();
                let _ = write_dotted_batch(
                    &dpath,
                    &[
                        ("wallpaper.live", json!(self.live_mode)),
                        ("wallpaper_hue_shift", json!("off")),
                    ],
                );
            }
            _ => {}
        }
        notify_desktop_daemon_reload();
    }

    pub fn set_bg_color(&mut self, hex: &str) {
        if let Some(norm) = theme::parse_hex(hex) {
            self.wp_color = norm.clone();
            self.wp_mode = "color".into();
            self.live_mode = "off".into();
            self.hue_shift = "off".into();
            let _ = write_dotted_batch(
                &app_cfg_path("desktop"),
                &[
                    ("wallpaper.color", json!(norm)),
                    ("wallpaper.mode", json!("color")),
                    ("wallpaper.image", json!("")),
                    ("wallpaper.live", json!("off")),
                    ("wallpaper_hue_shift", json!("off")),
                ],
            );
            notify_desktop_daemon_reload();
        }
    }

    pub fn set_picture(&mut self, path: &str) {
        self.wp_image = path.to_string();
        self.wp_mode = "picture".into();
        self.live_mode = "off".into();
        self.hue_shift = "off".into();
        let pbuf = PathBuf::from(path);
        self.wp_history.retain(|p| !same_picture(Path::new(p), &pbuf));
        self.wp_history.insert(0, path.to_string());
        self.wp_history.truncate(5);
        if pbuf.is_file() && !self.avail_pictures.iter().any(|x| same_picture(x, &pbuf)) {
            let mut all = std::mem::take(&mut self.avail_pictures);
            all.push(pbuf);
            self.avail_pictures = dedup_pictures(all, 10);
        }
        let _ = write_dotted_batch(
            &app_cfg_path("desktop"),
            &[
                ("wallpaper.mode", json!("picture")),
                ("wallpaper.image", json!(path)),
                ("wallpaper.live", json!("off")),
                ("wallpaper_hue_shift", json!("off")),
                ("wallpaper_history", json!(self.wp_history)),
            ],
        );
        notify_desktop_daemon_reload();
    }

    pub fn set_wp_style(&mut self, style: &str) {
        self.wp_style = style.to_string();
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.style", json!(style));
        notify_desktop_daemon_reload();
    }

    /// One click on `Ambient hue shift` (under Picture): the desktop shows the picture again
    /// (any procedural scene stops) and the hue shift animates it in place.
    pub fn set_hue_shift(&mut self, mode: &str) {
        self.hue_shift = mode.to_string();
        let live_val = if mode == "off" { "off" } else { "hue-shift" };
        self.live_mode = live_val.into();
        self.wp_mode = "picture".into();
        if self.wp_image.is_empty() {
            if let Some(first) = self.avail_pictures.first() {
                self.wp_image = first.to_string_lossy().to_string();
            }
        }
        let _ = write_dotted_batch(
            &app_cfg_path("desktop"),
            &[
                ("wallpaper.mode", json!("picture")),
                ("wallpaper.image", json!(self.wp_image)),
                ("wallpaper_hue_shift", json!(mode)),
                ("wallpaper.live", json!(live_val)),
            ],
        );
        notify_desktop_daemon_reload();
    }

    /// One click on a `Live wallpaper scene` pill. A scene switches the background to Live at
    /// once (a picture hue shift stops); `Ambient Hue-Shift` animates the picture instead (at
    /// its current speed, `slow` when it was off); `Off` from Live goes back to the picture.
    pub fn set_live_mode(&mut self, preset: &str) {
        if preset == "hue-shift" {
            let speed = if self.hue_shift == "off" || self.hue_shift.is_empty() { "slow".to_string() } else { self.hue_shift.clone() };
            self.set_hue_shift(&speed);
            return;
        }
        if !is_procedural_live_scene(preset) {
            // `off` (or a stale value): no procedural scene.
            if self.wp_mode == "live" {
                self.set_wp_mode("picture");
                return;
            }
            self.live_mode = "off".into();
            self.hue_shift = "off".into();
            let _ = write_dotted_batch(
                &app_cfg_path("desktop"),
                &[("wallpaper.live", json!("off")), ("wallpaper_hue_shift", json!("off"))],
            );
            notify_desktop_daemon_reload();
            return;
        }
        self.live_mode = preset.to_string();
        self.wp_mode = "live".into();
        self.hue_shift = "off".into();
        let _ = write_dotted_batch(
            &app_cfg_path("desktop"),
            &[("wallpaper.live", json!(preset)), ("wallpaper_hue_shift", json!("off"))],
        );
        notify_desktop_daemon_reload();
    }

    pub fn set_slide_folder(&mut self, folder: &str) {
        self.slide_folder = folder.to_string();
        self.wp_mode = "slideshow".into();
        let _ = write_dotted_batch(
            &app_cfg_path("desktop"),
            &[
                ("wallpaper.mode", json!("slideshow")),
                ("wallpaper.slideshow.folder", json!(folder)),
                ("wallpaper.slideshow.source", json!("folder")),
            ],
        );
        notify_desktop_daemon_reload();
    }

    pub fn set_slide_interval(&mut self, mins: u32) {
        self.slide_interval_min = mins.clamp(1, 1440);
        let _ = write_dotted(
            &app_cfg_path("desktop"),
            "wallpaper.slideshow.interval_min",
            json!(self.slide_interval_min),
        );
        notify_desktop_daemon_reload();
    }

    pub fn set_slide_shuffle(&mut self, on: bool) {
        self.slide_shuffle = on;
        let _ = write_dotted(
            &app_cfg_path("desktop"),
            "wallpaper.slideshow.shuffle",
            json!(on),
        );
        notify_desktop_daemon_reload();
    }

    pub fn set_live_speed(&mut self, speed: f64) {
        self.live_speed = speed.clamp(0.1, 4.0);
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_speed", json!(self.live_speed));
        notify_desktop_daemon_reload();
    }

    /// Pick the live scenes' colour theme; unknown values fall back to `"default"`.
    pub fn set_live_color(&mut self, key: &str) {
        self.live_color = crate::live_engine::LiveColor::parse(key).key().to_string();
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_color", json!(self.live_color));
        notify_desktop_daemon_reload();
    }

    pub fn set_live_fps(&mut self, fps: i32) {
        self.live_fps = fps.clamp(MIN_LIVE_FPS, MAX_LIVE_FPS);
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_fps", json!(self.live_fps));
        notify_desktop_daemon_reload();
    }

    /// `Custom` pill shown as active: explicitly opened, or the saved cap isn't a preset.
    pub fn live_fps_custom_active(&self) -> bool {
        self.fps_custom_open || !is_preset_live_fps(self.live_fps)
    }

    /// Preset pill clicked: leave custom mode and apply the preset.
    pub fn choose_preset_live_fps(&mut self, fps: i32) {
        self.fps_custom_open = false;
        self.fps_edit = None;
        self.set_live_fps(fps);
    }

    /// `Custom` pill clicked: show the stepper and focus the typed field with the current cap.
    pub fn open_custom_live_fps(&mut self) {
        self.fps_custom_open = true;
        self.fps_edit = Some(self.live_fps.to_string());
    }

    /// `−` / `+` stepper (also Up/Down while typing). Commits any pending typed value first.
    pub fn step_live_fps(&mut self, dir: i32) {
        self.commit_fps_edit();
        self.fps_custom_open = true;
        let next = step_live_fps_value(self.live_fps, dir);
        if next != self.live_fps {
            self.set_live_fps(next);
        }
    }

    /// Append a typed digit to the focused custom FPS field (max 3 digits: `500`).
    pub fn fps_edit_push(&mut self, c: char) -> bool {
        match self.fps_edit.as_mut() {
            Some(buf) if c.is_ascii_digit() && buf.len() < 3 => {
                buf.push(c);
                true
            }
            _ => false,
        }
    }

    pub fn fps_edit_backspace(&mut self) -> bool {
        self.fps_edit.as_mut().map(|b| b.pop().is_some()).unwrap_or(false)
    }

    /// Unfocus the typed field, applying its value (clamped to `5..=500`). Returns `true` when
    /// the saved cap changed. Empty input simply restores the current value.
    pub fn commit_fps_edit(&mut self) -> bool {
        let Some(buf) = self.fps_edit.take() else {
            return false;
        };
        match parse_custom_live_fps(&buf) {
            Some(v) if v != self.live_fps => {
                self.fps_custom_open = true;
                self.set_live_fps(v);
                true
            }
            _ => false,
        }
    }

    pub fn set_pause_on_covered(&mut self, on: bool) {
        self.pause_on_covered = on;
        let _ = write_dotted(
            &app_cfg_path("desktop"),
            "wallpaper.pause_on_covered",
            json!(on),
        );
        notify_desktop_daemon_reload();
    }

    pub fn set_pause_on_battery(&mut self, on: bool) {
        self.pause_on_battery = on;
        let _ = write_dotted(
            &app_cfg_path("desktop"),
            "wallpaper.pause_on_battery",
            json!(on),
        );
        notify_desktop_daemon_reload();
    }

    // ---- Section 2 mutations ----

    fn write_theme_file(&self) {
        let mut obj = Map::new();
        obj.insert("apps".into(), json!(self.apps_mode.as_str()));
        obj.insert("shell".into(), json!(self.shell_mode.as_str()));
        obj.insert("accent".into(), json!(self.accent));
        let _ = config::merge_write(&theme::theme_file(), &obj, &[], true);
        spawn_detached_safe("nfua-theme", &["--apply"]);
    }

    /// Atomically update `"ui_style"` (`"classic"` | `"modern"`) in `theme.json`,
    /// preserving `apps`, `shell`, `accent`, and any sibling keys, then notify live daemons.
    pub fn set_ui_style(&mut self, style: UiStyle) {
        self.ui_style = style;
        let mut obj = Map::new();
        obj.insert("ui_style".into(), json!(style.as_str()));
        let _ = config::merge_write(&theme::theme_file(), &obj, &[], true);
        spawn_detached_safe("nfua-theme", &["--apply"]);
        notify_frames(&["--sync-accent"]);
        notify_desktop_daemon_reload();
    }

    pub fn set_color_mode(&mut self, idx: usize) {
        match idx {
            0 => {
                self.custom_mode_open = false;
                self.apps_mode = ThemeMode::Light;
                self.shell_mode = ThemeMode::Light;
                self.write_theme_file();
            }
            1 => {
                self.custom_mode_open = false;
                self.apps_mode = ThemeMode::Dark;
                self.shell_mode = ThemeMode::Dark;
                self.write_theme_file();
            }
            _ => {
                self.custom_mode_open = true;
            }
        }
    }

    pub fn set_shell_mode(&mut self, mode: ThemeMode) {
        self.custom_mode_open = true;
        self.shell_mode = mode;
        self.write_theme_file();
    }

    pub fn set_apps_mode(&mut self, mode: ThemeMode) {
        self.custom_mode_open = true;
        self.apps_mode = mode;
        self.write_theme_file();
    }

    pub fn set_palette_target(&mut self, target: PaletteTarget) {
        self.palette_target = target;
        self.status_msg.clear();
    }

    /// Pick a color for the active `palette_target`:
    /// - `None` => Reset to default
    /// - `Some("follow")` => Follow shell accent (Frames / Taskbar)
    /// - `Some("#rrggbb")` => Set explicit hex color
    pub fn pick_palette_color(&mut self, choice: Option<&str>) {
        match self.palette_target {
            PaletteTarget::Accent => {
                let next = choice
                    .and_then(theme::parse_hex)
                    .unwrap_or_else(|| DEFAULT_ACCENT.to_string());
                self.accent = next;
                self.write_theme_file();
                notify_frames(&["--sync-accent"]);
            }
            PaletteTarget::Frames => {
                let fpath = app_cfg_path("frames");
                match choice {
                    Some("follow") => {
                        self.frames_follow_accent = true;
                        let _ = write_dotted(&fpath, "title_follow_accent", json!(true));
                        notify_frames(&["--set", "title_follow_accent", "true"]);
                    }
                    None => {
                        self.frames_follow_accent = false;
                        self.frames_title_active = "#000000".into();
                        let _ = write_dotted_batch(
                            &fpath,
                            &[
                                ("title_follow_accent", json!(false)),
                                ("title_active", json!("#000000")),
                            ],
                        );
                        notify_frames(&["--set", "title_follow_accent", "false", "title_active", "default"]);
                    }
                    Some(hex) => {
                        if let Some(norm) = theme::parse_hex(hex) {
                            self.frames_follow_accent = false;
                            self.frames_title_active = norm.clone();
                            let _ = write_dotted_batch(
                                &fpath,
                                &[
                                    ("title_follow_accent", json!(false)),
                                    ("title_active", json!(norm)),
                                ],
                            );
                            notify_frames(&[
                                "--set",
                                "title_follow_accent",
                                "false",
                                "title_active",
                                &self.frames_title_active,
                            ]);
                        }
                    }
                }
            }
            PaletteTarget::Taskbar => {
                let tpath = app_cfg_path("taskbar");
                match choice {
                    None => {
                        self.taskbar_accent_on = false;
                        self.taskbar_accent_color = None;
                        let _ = write_dotted_batch(
                            &tpath,
                            &[("accent", json!(false)), ("colors.accent", Value::Null)],
                        );
                        spawn_detached_safe(
                            "nfua-taskbar",
                            &["--set", "accent=false", "colors.accent=null"],
                        );
                    }
                    Some("follow") => {
                        self.taskbar_accent_on = true;
                        self.taskbar_accent_color = None;
                        let _ = write_dotted_batch(
                            &tpath,
                            &[("accent", json!(true)), ("colors.accent", Value::Null)],
                        );
                        spawn_detached_safe(
                            "nfua-taskbar",
                            &["--set", "accent=true", "colors.accent=null"],
                        );
                    }
                    Some(hex) => {
                        if let Some(norm) = theme::parse_hex(hex) {
                            self.taskbar_accent_on = true;
                            self.taskbar_accent_color = Some(norm.clone());
                            let _ = write_dotted_batch(
                                &tpath,
                                &[("accent", json!(true)), ("colors.accent", json!(norm))],
                            );
                            let arg = format!("colors.accent={norm}");
                            spawn_detached_safe("nfua-taskbar", &["--set", "accent=true", &arg]);
                        }
                    }
                }
            }
        }
    }

    /// Turn `Accent colour on taskbar and title bars` on or off. Writes only the taskbar `accent`
    /// flag (a custom taskbar colour stays stored) and the frames `title_follow_accent` flag.
    pub fn set_accent_on_bars(&mut self, on: bool) {
        self.taskbar_accent_on = on;
        self.frames_follow_accent = on;
        let _ = write_dotted(&app_cfg_path("taskbar"), "accent", json!(on));
        let _ = write_dotted(&app_cfg_path("frames"), "title_follow_accent", json!(on));
        let targ = format!("accent={on}");
        spawn_detached_safe("nfua-taskbar", &["--set", &targ]);
        let fval = if on { "true" } else { "false" };
        notify_frames(&["--set", "title_follow_accent", fval]);
    }

    /// Control 2: window corner radius. Writes only frames `corner_radius`.
    pub fn set_corner_radius(&mut self, radius: i32) {
        let val = radius.clamp(0, 24);
        self.frames_corner_radius = val;
        let _ = write_dotted(&app_cfg_path("frames"), "corner_radius", json!(val));
        let s = val.to_string();
        notify_frames(&["--set", "corner_radius", &s]);
    }

    pub fn set_buttons_left(&mut self, on: bool) {
        let side = if on { "left" } else { "right" };
        self.frames_button_side = side.into();
        let _ = write_dotted(&app_cfg_path("frames"), "button_side", json!(side));
        notify_frames(&["--set", "button_side", side]);
    }

    pub fn set_button_style(&mut self, style: &str) {
        let style = normalize_button_style(style);
        self.frames_button_style = style.into();
        let _ = write_dotted(&app_cfg_path("frames"), "button_style", json!(style));
        // Only the window manager knows the button styles: no arguments for the older frames tool.
        notify_frames(&[]);
    }

    pub fn set_window_physics(&mut self, mode: &str) {
        let mode = normalize_window_physics(mode);
        self.frames_window_physics = mode.into();
        let _ = write_dotted(&app_cfg_path("frames"), "window_physics", json!(mode));
        notify_frames(&[]);
    }

    pub fn set_taskbar_style(&mut self, style: &str) {
        if style != "classic" && style != "modern" {
            return;
        }
        self.taskbar_style = style.into();
        let _ = write_dotted(&app_cfg_path("taskbar"), "style", json!(style));
        let arg = format!("style={style}");
        spawn_detached_safe("nfua-taskbar", &["--set", &arg]);
    }

    pub fn set_taskbar_alignment(&mut self, align: &str) {
        if align != "left" && align != "center" {
            return;
        }
        self.taskbar_alignment = align.into();
        let _ = write_dotted(&app_cfg_path("taskbar"), "alignment", json!(align));
        let arg = format!("alignment={align}");
        spawn_detached_safe("nfua-taskbar", &["--set", &arg]);
    }

    /// Control 4: Start menu layout. Writes only startmenu `layout`.
    pub fn set_startmenu_layout(&mut self, layout: &str) {
        let layout = layout.trim();
        if layout != "classic" && layout != "modern" {
            return;
        }
        self.startmenu_layout = layout.into();
        let _ = write_dotted(&app_cfg_path("startmenu"), "layout", json!(layout));
        let arg = format!("layout={layout}");
        spawn_detached_safe("nfua-startmenu", &["--set", &arg]);
    }

    // ---- Section 3 mutations ----

    pub fn set_icon_size(&mut self, px: i32) {
        self.icon_size = px.clamp(8, 512);
        let _ = write_dotted(&app_cfg_path("desktop"), "icon_size", json!(self.icon_size));
        notify_desktop_daemon_reload();
    }

    pub fn set_show_icons(&mut self, on: bool) {
        self.show_icons = on;
        let _ = write_dotted(&app_cfg_path("desktop"), "show_icons", json!(on));
        notify_desktop_daemon_reload();
    }

    pub fn set_auto_arrange(&mut self, on: bool) {
        self.auto_arrange = on;
        let _ = write_dotted(&app_cfg_path("desktop"), "auto_arrange", json!(on));
        notify_desktop_daemon_reload();
    }

    pub fn set_align_to_grid(&mut self, on: bool) {
        self.align_to_grid = on;
        let _ = write_dotted(&app_cfg_path("desktop"), "align_to_grid", json!(on));
        notify_desktop_daemon_reload();
    }

    pub fn set_folder_style(&mut self, style: &str) {
        if style != "classic" && style != "esports" {
            return;
        }
        self.folder_style = style.into();
        let _ = write_dotted(&app_cfg_path("explorer"), "folder_icons", json!(style));
        let settings_icon = if style == "esports" { "sharp" } else { "line" };
        let _ = write_dotted(&app_cfg_path("settings"), "icon_style", json!(settings_icon));
        let earg = format!("folder_icons={style}");
        spawn_detached_safe("nfua-explorer", &["--set", &earg]);
        let sarg = format!("icon_style={settings_icon}");
        spawn_detached_safe("nfua-settings", &["--set", &sarg]);
        notify_desktop_daemon_reload();
    }

    #[allow(clippy::too_many_arguments)]
    pub fn set_desktop_icon_settings(
        &mut self,
        pc: bool,
        home: bool,
        trash: bool,
        network: bool,
        control_panel: bool,
        hide_duplicates: bool,
        shortcut_arrow: bool,
    ) {
        self.special_pc = pc;
        self.special_home = home;
        self.special_trash = trash;
        self.special_network = network;
        self.special_control_panel = control_panel;
        self.hide_duplicates = hide_duplicates;
        self.shortcut_arrow = shortcut_arrow;
        let _ = write_dotted_batch(
            &app_cfg_path("desktop"),
            &[
                ("special.pc", json!(pc)),
                ("special.home", json!(home)),
                ("special.trash", json!(trash)),
                ("special.network", json!(network)),
                ("special.control_panel", json!(control_panel)),
                ("hide_duplicates", json!(hide_duplicates)),
                ("shortcut_arrow", json!(shortcut_arrow)),
            ],
        );
        notify_desktop_daemon_reload();
    }
}

// ---------------------------------------------------------------------------
// Modern Design Tokens (C6 — Titanium Neon) & Code C Drawing Primitives
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, Default)]
struct Rect {
    x: i32,
    y: i32,
    w: i32,
    h: i32,
}

impl Rect {
    fn new(x: i32, y: i32, w: i32, h: i32) -> Self {
        Self { x, y, w, h }
    }
    fn contains(self, px: i32, py: i32) -> bool {
        px >= self.x && px < self.x + self.w && py >= self.y && py < self.y + self.h
    }
}

fn sp(logical: i32, scale: f32) -> i32 {
    ((logical as f32) * scale).round() as i32
}

fn clamp_hit(r: Rect, top: i32, bot: i32) -> Option<Rect> {
    let y0 = r.y.max(top);
    let y1 = (r.y + r.h).min(bot);
    if y1 > y0 && r.w > 0 {
        Some(Rect::new(r.x, y0, r.w, y1 - y0))
    } else {
        None
    }
}

fn push_hit(hits: &mut Vec<(HitId, Rect)>, id: HitId, r: Rect, view_h: i32, dry_run: bool) {
    if !dry_run {
        if let Some(cr) = clamp_hit(r, 0, view_h) {
            hits.push((id, cr));
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DropdownKind {
    WpStyle,
    SlideInterval,
    IconSize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum HitId {
    ThemeFilter(ThemeFilter),
    ThemeCard(usize),
    ThemesSaveCurrent,
    ThemesCreateOpen,
    ThemesImport,
    ThemesCommunityLink,
    CustomThemeCard(usize),
    CustomThemeDelete(usize),
    CreatorCancel,
    CreatorNameField,
    CreatorMode(usize),
    CreatorCorners(usize),
    CreatorColorSlot(usize),
    CreatorHexField,
    CreatorSwatch(usize),
    CreatorWpMode(usize),
    CreatorWpScene(usize),
    CreatorWpColor(usize),
    CreatorWpAsset(usize),
    CreatorWpSolid(usize),
    CreatorAutoFixInk,
    CreatorSaveApply,
    CreatorExport,
    Dropdown(DropdownKind),
    PopupOption(DropdownKind, usize),
    BgMode(usize),
    BgSwatch(usize),
    BgCustomColor,
    PictureThumb(usize),
    PictureBrowse,
    HueShift(usize),
    SlideBrowseFolder,
    SlideShuffle,
    SlideNext,
    LivePreset(usize),
    LiveSpeed(usize),
    LiveColor(usize),
    LiveFps(usize),
    LiveFpsCustom,
    LiveFpsDec,
    LiveFpsInc,
    LiveFpsField,
    PauseCovered,
    PauseBattery,
    ColorMode(usize),
    ShellMode(usize),
    AppsMode(usize),
    PaletteTarget(PaletteTarget),
    PaletteSwatch(usize),
    PaletteCustom,
    PaletteFollow,
    PaletteReset,
    AccentOnBars,
    UiStyle(usize),
    CornerSize(usize),
    StartLayout(usize),
    ButtonsLeft,
    ButtonStyle(usize),
    WindowPhysics(usize),
    TaskbarStyle(usize),
    TaskbarAlign(usize),
    MoreColorSettings,
    Tab(usize),
    ShowIcons,
    AutoArrange,
    AlignGrid,
    FolderStyle(usize),
    DesktopIconSettings,
    FooterLink(usize),
    CloseBtn,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CreatorTextField {
    Name,
    CanvasHex,
    CardHex,
    AccentHex,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CreatorColorSlot {
    Canvas,
    Card,
    Accent,
}

impl CreatorColorSlot {
    pub const ALL: [Self; 3] = [Self::Canvas, Self::Card, Self::Accent];

    pub fn label(self) -> &'static str {
        match self {
            Self::Canvas => i18n::tr("Canvas"),
            Self::Card => i18n::tr("Card"),
            Self::Accent => i18n::tr("Accent"),
        }
    }

    pub const fn text_field(self) -> CreatorTextField {
        match self {
            Self::Canvas => CreatorTextField::CanvasHex,
            Self::Card => CreatorTextField::CardHex,
            Self::Accent => CreatorTextField::AccentHex,
        }
    }
}

pub const CREATOR_CANVAS_SWATCHES: [&str; 10] = [
    "#07090c", "#0b1018", "#0a0b16", "#1c232b", "#1c1714", "#181818", "#faf5eb", "#f3ece1",
    "#fdf5f7", "#f2f7fc",
];

pub const CREATOR_CARD_SWATCHES: [&str; 10] = [
    "#14181f", "#101826", "#131528", "#252e38", "#26201b", "#222222", "#fffdf8", "#fcf8f2",
    "#ffffff", "#eef4fc",
];

pub const CREATOR_ACCENT_SWATCHES: [&str; 10] = [
    "#0078d7", "#00d4ff", "#14f195", "#64b5f6", "#c85a32", "#5e7a52", "#d96b90", "#e53935",
    "#f59e0b", "#8b5cf6",
];

pub const CREATOR_LIVE_SCENES: [(&str, &str); 11] = [
    ("aurora-silk", "Aurora Silk"),
    ("polyhedra", "Polyhedra"),
    ("cozy-embers", "Cozy Embers"),
    ("digital-rain", "Digital Rain"),
    ("midnight-rain", "Midnight Rain"),
    ("sakura-night", "Sakura Night"),
    ("twilight-comets", "Twilight Comets"),
    ("synthwave-grid", "Synthwave Grid"),
    ("bioluminescent", "Bioluminescent"),
    ("constellation", "Constellation"),
    ("solar-system", "Solar System"),
];

pub const CREATOR_STATIC_ASSETS: [(&str, &str); 5] = [
    ("nfua-crimson-chevron-4k.jpg", "Crimson Chevron"),
    ("nfua-midnight-silk-4k.jpg", "Midnight Silk"),
    ("nfua-ember-ridge-4k.jpg", "Ember Ridge"),
    ("nfua-emerald-blade-4k.jpg", "Emerald Blade"),
    ("nfua-amethyst-eclipse-4k.jpg", "Amethyst Eclipse"),
];

pub const CREATOR_SOLID_COLORS: [&str; 8] = [
    "#07090c", "#0b1526", "#1b2432", "#2b1c14", "#4a372d", "#3e4a3c", "#334e73", "#181818",
];

/// Interactive state for the inline/modal Custom Theme Creator inside Personalization.
#[derive(Debug, Clone)]
pub struct ThemeCreatorState {
    pub theme: CustomTheme,
    pub focused_field: Option<CreatorTextField>,
    pub active_color_slot: CreatorColorSlot,
    pub hex_buf: String,
    pub saved_live_scene: String,
    pub saved_live_color: String,
    pub saved_static_asset: String,
    pub saved_solid_hex: String,
    pub status_msg: String,
    pub is_error: bool,
}

impl ThemeCreatorState {
    /// Seed a new Custom Theme Creator session from the user's current live desktop setup.
    pub fn from_current(st: &PersonalizeState) -> Self {
        let mut theme = CustomTheme::capture_current("My Custom Theme", "User");
        let existing_ids: HashSet<&str> = st.user_themes.iter().map(|t| t.id.as_str()).collect();
        let mut initial_name = theme.name.clone();
        if existing_ids.contains(theme.id.as_str()) {
            for n in 2u32..=999 {
                let cand_name = format!("My Custom Theme {n}");
                let cand_id = themes_gallery::slugify_theme_id(&cand_name);
                if !existing_ids.contains(cand_id.as_str()) {
                    initial_name = cand_name;
                    break;
                }
            }
        }
        theme.tagline = "Custom theme designed in Personalization Studio".to_string();

        let saved_live_scene = if theme.wallpaper_mode == "live" {
            theme
                .wallpaper_scene
                .clone()
                .filter(|s| is_procedural_live_scene(s))
                .unwrap_or_else(|| "aurora-silk".to_string())
        } else if is_procedural_live_scene(&st.live_mode) {
            st.live_mode.clone()
        } else {
            "aurora-silk".to_string()
        };
        let saved_live_color = if theme.wallpaper_mode == "live" {
            theme
                .wallpaper_color
                .clone()
                .unwrap_or_else(|| st.live_color.clone())
        } else {
            st.live_color.clone()
        };
        let saved_static_asset = if theme.wallpaper_mode == "static" {
            theme
                .wallpaper_scene
                .clone()
                .unwrap_or_else(|| "nfua-crimson-chevron-4k.jpg".to_string())
        } else {
            "nfua-crimson-chevron-4k.jpg".to_string()
        };
        let saved_solid_hex = if theme.wallpaper_mode == "color" {
            theme
                .wallpaper_color
                .clone()
                .unwrap_or_else(|| st.wp_color.clone())
        } else {
            themes_gallery::rgb_to_hex(theme.surface_bg)
        };

        let hex_buf = themes_gallery::rgb_to_hex(theme.surface_bg);
        let mut s = Self {
            theme,
            focused_field: None,
            active_color_slot: CreatorColorSlot::Canvas,
            hex_buf,
            saved_live_scene,
            saved_live_color,
            saved_static_asset,
            saved_solid_hex,
            status_msg: String::new(),
            is_error: false,
        };
        s.set_name(&initial_name);
        s.sync_derived();
        s
    }

    pub fn contrast_report(&self) -> themes_gallery::ThemeContrastReport {
        themes_gallery::contrast_report(&self.theme)
    }

    pub fn min_primary_contrast(&self) -> f64 {
        let rep = self.contrast_report();
        rep.surface_contrast.min(rep.card_contrast)
    }

    pub fn slot_rgb(&self, slot: CreatorColorSlot) -> (u8, u8, u8) {
        match slot {
            CreatorColorSlot::Canvas => self.theme.surface_bg,
            CreatorColorSlot::Card => self.theme.card_bg,
            CreatorColorSlot::Accent => theme::hex_to_rgb(&self.theme.accent_hex).unwrap_or((0, 120, 215)),
        }
    }

    pub fn slot_hex(&self, slot: CreatorColorSlot) -> String {
        match slot {
            CreatorColorSlot::Canvas => themes_gallery::rgb_to_hex(self.theme.surface_bg),
            CreatorColorSlot::Card => themes_gallery::rgb_to_hex(self.theme.card_bg),
            CreatorColorSlot::Accent => self.theme.accent_hex.clone(),
        }
    }

    pub fn slot_swatches(&self) -> [&'static str; 10] {
        match self.active_color_slot {
            CreatorColorSlot::Canvas => CREATOR_CANVAS_SWATCHES,
            CreatorColorSlot::Card => CREATOR_CARD_SWATCHES,
            CreatorColorSlot::Accent => CREATOR_ACCENT_SWATCHES,
        }
    }

    fn sync_derived(&mut self) {
        let accent_rgb = theme::hex_to_rgb(&self.theme.accent_hex).unwrap_or((0, 120, 215));
        let wp_rgb = match self.theme.wallpaper_mode.as_str() {
            "color" => self
                .theme
                .wallpaper_color
                .as_deref()
                .and_then(theme::hex_to_rgb)
                .unwrap_or(self.theme.surface_bg),
            "live" => LIVE_COLORS
                .iter()
                .find(|(k, _, _)| Some(*k) == self.theme.wallpaper_color.as_deref())
                .and_then(|(_, _, dot)| *dot)
                .unwrap_or(accent_rgb),
            _ => mix_rgb(self.theme.surface_bg, accent_rgb, 0.35),
        };
        self.theme.preview_swatches = [wp_rgb, self.theme.surface_bg, self.theme.card_bg, accent_rgb];
        self.theme.category = if !self.theme.rounded_corners {
            if self.theme.dark_mode && self.theme.surface_bg.0 <= 0x12 {
                ThemeCategory::EsportsDark
            } else {
                ThemeCategory::ClassicCrisp
            }
        } else if !self.theme.dark_mode {
            if self.theme.surface_bg.0 > self.theme.surface_bg.2.saturating_add(6) {
                ThemeCategory::CozyWarm
            } else {
                ThemeCategory::PastelSoft
            }
        } else {
            ThemeCategory::Signature
        };
    }

    fn refresh_slug(&mut self) {
        let mut slug = themes_gallery::slugify_theme_id(&self.theme.name);
        if slug.is_empty() {
            slug = "custom-theme".to_string();
        }
        if themes_gallery::find_theme(&slug).is_some() {
            let trimmed = slug.trim_end_matches('-');
            let mut next = format!("{trimmed}-custom");
            if next.len() > 48 {
                next.truncate(48);
                next = next.trim_end_matches('-').to_string();
            }
            slug = next;
        }
        self.theme.id = slug;
    }

    pub fn set_name(&mut self, name: &str) {
        let mut clean = String::new();
        for ch in name.chars() {
            if ch.is_control()
                || matches!(ch, '<' | '>')
                || ('\u{202A}'..='\u{202E}').contains(&ch)
                || ('\u{2066}'..='\u{2069}').contains(&ch)
            {
                continue;
            }
            if clean.chars().count() >= 40 {
                break;
            }
            clean.push(ch);
        }
        self.theme.name = clean;
        self.refresh_slug();
        self.status_msg.clear();
        self.is_error = false;
    }

    pub fn push_name_char(&mut self, ch: char) -> bool {
        if ch.is_control()
            || matches!(ch, '<' | '>')
            || ('\u{202A}'..='\u{202E}').contains(&ch)
            || ('\u{2066}'..='\u{2069}').contains(&ch)
            || self.theme.name.chars().count() >= 40
        {
            return false;
        }
        self.theme.name.push(ch);
        self.refresh_slug();
        self.status_msg.clear();
        self.is_error = false;
        true
    }

    pub fn backspace_name(&mut self) -> bool {
        let popped = self.theme.name.pop().is_some();
        if popped {
            self.refresh_slug();
            self.status_msg.clear();
            self.is_error = false;
        }
        popped
    }

    pub fn focus_name(&mut self) {
        self.focused_field = Some(CreatorTextField::Name);
    }

    pub fn focus_hex(&mut self) {
        self.hex_buf = self.slot_hex(self.active_color_slot);
        self.focused_field = Some(self.active_color_slot.text_field());
    }

    pub fn select_slot(&mut self, slot: CreatorColorSlot) {
        self.active_color_slot = slot;
        self.hex_buf = self.slot_hex(slot);
        if matches!(
            self.focused_field,
            Some(CreatorTextField::CanvasHex | CreatorTextField::CardHex | CreatorTextField::AccentHex)
        ) {
            self.focused_field = Some(slot.text_field());
        }
    }

    pub fn set_slot_hex(&mut self, slot: CreatorColorSlot, hex: &str) -> bool {
        let Some(norm) = theme::parse_hex(hex) else {
            return false;
        };
        let Some(rgb) = theme::hex_to_rgb(&norm) else {
            return false;
        };
        match slot {
            CreatorColorSlot::Canvas => self.theme.surface_bg = rgb,
            CreatorColorSlot::Card => self.theme.card_bg = rgb,
            CreatorColorSlot::Accent => self.theme.accent_hex = norm.clone(),
        }
        if slot == self.active_color_slot {
            self.hex_buf = norm;
        }
        self.sync_derived();
        self.status_msg.clear();
        self.is_error = false;
        true
    }

    pub fn push_hex_char(&mut self, ch: char) -> bool {
        if !matches!(
            self.focused_field,
            Some(CreatorTextField::CanvasHex | CreatorTextField::CardHex | CreatorTextField::AccentHex)
        ) {
            return false;
        }
        if ch == '#' {
            if self.hex_buf.is_empty() {
                self.hex_buf.push('#');
                return true;
            }
            return false;
        }
        if !ch.is_ascii_hexdigit() || self.hex_buf.len() >= 7 {
            return false;
        }
        if self.hex_buf.is_empty() {
            self.hex_buf.push('#');
        }
        self.hex_buf.push(ch.to_ascii_lowercase());
        if self.hex_buf.len() == 7 {
            let candidate = self.hex_buf.clone();
            self.set_slot_hex(self.active_color_slot, &candidate);
        }
        true
    }

    pub fn backspace_hex(&mut self) -> bool {
        if !matches!(
            self.focused_field,
            Some(CreatorTextField::CanvasHex | CreatorTextField::CardHex | CreatorTextField::AccentHex)
        ) {
            return false;
        }
        if self.hex_buf.len() > 1 {
            self.hex_buf.pop();
            true
        } else {
            false
        }
    }

    pub fn set_dark_mode(&mut self, dark: bool) {
        if self.theme.dark_mode != dark {
            self.theme.dark_mode = dark;
            if dark {
                if color_is_light(self.theme.surface_bg) {
                    self.theme.surface_bg = (0x0b, 0x10, 0x18);
                }
                if color_is_light(self.theme.card_bg) {
                    self.theme.card_bg = (0x12, 0x18, 0x26);
                }
                self.theme.frame_tint_hex = None;
                self.theme.taskbar_tint_hex = None;
            } else {
                if !color_is_light(self.theme.surface_bg) {
                    self.theme.surface_bg = (0xf5, 0xf6, 0xf9);
                }
                if !color_is_light(self.theme.card_bg) {
                    self.theme.card_bg = (0xff, 0xff, 0xff);
                }
                let frame_tint = mix_rgb(self.theme.surface_bg, (0x00, 0x00, 0x00), 0.05);
                let tb_tint = mix_rgb(self.theme.surface_bg, (0x00, 0x00, 0x00), 0.04);
                self.theme.frame_tint_hex = Some(themes_gallery::rgb_to_hex(frame_tint));
                self.theme.taskbar_tint_hex = Some(themes_gallery::rgb_to_hex(tb_tint));
            }
            themes_gallery::auto_fix_ink(&mut self.theme);
            self.hex_buf = self.slot_hex(self.active_color_slot);
            self.sync_derived();
        }
        self.status_msg.clear();
        self.is_error = false;
    }

    pub fn set_rounded_corners(&mut self, rounded: bool) {
        self.theme.rounded_corners = rounded;
        self.sync_derived();
        self.status_msg.clear();
        self.is_error = false;
    }

    pub fn set_wallpaper_mode(&mut self, mode: &str) {
        match mode {
            "live" => {
                self.theme.wallpaper_mode = "live".to_string();
                self.theme.wallpaper_scene = Some(self.saved_live_scene.clone());
                self.theme.wallpaper_color = Some(self.saved_live_color.clone());
            }
            "static" => {
                self.theme.wallpaper_mode = "static".to_string();
                self.theme.wallpaper_scene = Some(self.saved_static_asset.clone());
                self.theme.wallpaper_color = None;
            }
            _ => {
                self.theme.wallpaper_mode = "color".to_string();
                self.theme.wallpaper_scene = None;
                self.theme.wallpaper_color = Some(self.saved_solid_hex.clone());
            }
        }
        self.sync_derived();
        self.status_msg.clear();
        self.is_error = false;
    }

    pub fn set_live_scene(&mut self, scene: &str) {
        self.saved_live_scene = scene.to_string();
        self.theme.wallpaper_mode = "live".to_string();
        self.theme.wallpaper_scene = Some(self.saved_live_scene.clone());
        self.theme.wallpaper_color = Some(self.saved_live_color.clone());
        self.sync_derived();
        self.status_msg.clear();
        self.is_error = false;
    }

    pub fn set_live_color(&mut self, color_key: &str) {
        self.saved_live_color = color_key.to_string();
        if self.theme.wallpaper_mode == "live" {
            self.theme.wallpaper_color = Some(self.saved_live_color.clone());
            self.sync_derived();
        }
        self.status_msg.clear();
        self.is_error = false;
    }

    pub fn set_static_asset(&mut self, asset: &str) {
        self.saved_static_asset = asset.to_string();
        self.theme.wallpaper_mode = "static".to_string();
        self.theme.wallpaper_scene = Some(self.saved_static_asset.clone());
        self.theme.wallpaper_color = None;
        self.sync_derived();
        self.status_msg.clear();
        self.is_error = false;
    }

    pub fn set_solid_color(&mut self, hex: &str) {
        if let Some(norm) = theme::parse_hex(hex) {
            self.saved_solid_hex = norm.clone();
            self.theme.wallpaper_mode = "color".to_string();
            self.theme.wallpaper_scene = None;
            self.theme.wallpaper_color = Some(norm);
            self.sync_derived();
            self.status_msg.clear();
            self.is_error = false;
        }
    }

    pub fn auto_fix_ink(&mut self) {
        themes_gallery::auto_fix_ink(&mut self.theme);
        self.status_msg = "Adjusted text & muted ink to pass WCAG AA (>= 4.5:1)".to_string();
        self.is_error = false;
    }

    pub fn export_to_path(&mut self, dst: &Path) -> Result<(), String> {
        self.refresh_slug();
        themes_gallery::export_theme_file(&self.theme, dst)?;
        self.status_msg = format!("Exported to {}", dst.display());
        self.is_error = false;
        Ok(())
    }
}

#[derive(Debug, Clone)]
struct OpenDropdown {
    kind: DropdownKind,
    anchor: Rect,
    options: Vec<String>,
    selected: usize,
}

#[derive(Clone, Copy)]
struct FrameStyle<'a> {
    tok: &'a ModernTokens,
    scale: f32,
    view_h: i32,
    hover: Option<HitId>,
    open_dd: Option<&'a OpenDropdown>,
}

struct SegItem<'a> {
    label: &'a str,
    hit: HitId,
    active: bool,
    dot: Option<(u8, u8, u8)>,
}

fn draw_chevron(surf: &mut ShmSurface, cx: i32, cy: i32, scale: f32, col: (u8, u8, u8), up: bool) {
    let half = (3.5 * scale).round().max(2.0) as i32;
    for d in 0..=half {
        let span = if up { d } else { half - d };
        let w = span * 2 + 1;
        surf.fill_rect(cx - span, cy - half / 2 + d, w.max(1), 1, col);
    }
}

#[allow(clippy::too_many_arguments)]
fn draw_swatch_dot(
    surf: &mut ShmSurface,
    cx: i32,
    cy: i32,
    diam: i32,
    dot: (u8, u8, u8),
    bg_is_accent: bool,
    tok: &ModernTokens,
    scale: f32,
) {
    let r = diam / 2;
    let dx = cx - r;
    let dy = cy - r;
    fill_rounded_rect(surf, dx, dy, diam, diam, r, dot);
    let t1 = sp(1, scale).max(1);
    let ring = if bg_is_accent {
        Some(tok.accent_ink)
    } else {
        swatch_outline(dot, tok.is_light, false, scale).map(|(c, _)| c)
    };
    if let Some(rc) = ring {
        stroke_rounded_rect(surf, dx, dy, diam, diam, r, t1, rc);
    }
}

#[allow(clippy::too_many_arguments)]
fn draw_label_line(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    x: i32,
    y: i32,
    max_w: i32,
    lpx: f32,
    role: FontRole,
    s: &str,
    col: (u8, u8, u8),
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> i32 {
    let (asc, _, lh) = text.line_metrics(lpx, fs.scale, role);
    if !dry_run && y + lh > 0 && y < fs.view_h {
        let el = text.elide_right(s, max_w, lpx, fs.scale, role);
        surf.draw_text(text, x, y + asc, x + max_w, &el, lpx, fs.scale, role, col);
    }
    lh
}

/// Muted paragraph wrapped at word boundaries to `max_w` (an over-long word is elided).
/// Returns the total height of its lines.
#[allow(clippy::too_many_arguments)]
fn draw_wrapped_lines(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    x: i32,
    y: i32,
    max_w: i32,
    lpx: f32,
    s: &str,
    col: (u8, u8, u8),
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> i32 {
    let role = FontRole::UiRegular;
    let mut lines: Vec<String> = Vec::new();
    let mut cur = String::new();
    for word in s.split_whitespace() {
        let cand = if cur.is_empty() { word.to_string() } else { format!("{cur} {word}") };
        if cur.is_empty() || text.measure_width(&cand, lpx, fs.scale, role) <= max_w {
            cur = cand;
        } else {
            lines.push(std::mem::replace(&mut cur, word.to_string()));
        }
    }
    if !cur.is_empty() {
        lines.push(cur);
    }
    let mut h = 0;
    for line in &lines {
        h += draw_label_line(surf, text, x, y + h, max_w, lpx, role, line, col, fs, dry_run);
    }
    h
}

#[allow(clippy::too_many_arguments)]
fn draw_card_header(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    x: i32,
    y: i32,
    inner_w: i32,
    title: &str,
    subtitle: &str,
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let bar_w = sp(3, scale).max(2);
    let bar_gap = sp(9, scale);
    let (asc, _, title_lh) = text.line_metrics(14.5, scale, FontRole::UiBold);
    if !dry_run && y + title_lh > 0 && y < fs.view_h {
        let bar_h = (title_lh - sp(4, scale)).max(sp(12, scale));
        let bar_y = y + (title_lh - bar_h) / 2;
        fill_rounded_rect(surf, x, bar_y, bar_w, bar_h, bar_w / 2, fs.tok.accent);
        let tx = x + bar_w + bar_gap;
        let el = text.elide_right(title, inner_w - bar_w - bar_gap, 14.5, scale, FontRole::UiBold);
        surf.draw_text(
            text,
            tx,
            y + asc,
            x + inner_w,
            &el,
            14.5,
            scale,
            FontRole::UiBold,
            fs.tok.text,
        );
    }
    let sub_y = y + title_lh + sp(2, scale);
    let sub_lh = draw_label_line(
        surf,
        text,
        x + bar_w + bar_gap,
        sub_y,
        inner_w - bar_w - bar_gap,
        11.0,
        FontRole::UiRegular,
        subtitle,
        fs.tok.muted,
        fs,
        dry_run,
    );
    title_lh + sp(2, scale) + sub_lh + sp(10, scale)
}

fn draw_divider(
    surf: &mut ShmSurface,
    x: i32,
    y: i32,
    w: i32,
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> i32 {
    let h = sp(14, fs.scale);
    let t1 = sp(1, fs.scale).max(1);
    let ly = y + h / 2;
    if !dry_run && ly + t1 > 0 && ly < fs.view_h {
        surf.fill_rect(x, ly, w, t1, fs.tok.border);
    }
    h
}

#[allow(clippy::too_many_arguments)]
fn draw_modern_combo(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    r: Rect,
    value: &str,
    fs: &FrameStyle<'_>,
    hovered: bool,
    open: bool,
    dry_run: bool,
) {
    if dry_run || r.y + r.h <= 0 || r.y >= fs.view_h {
        return;
    }
    let scale = fs.scale;
    let tok = fs.tok;
    let rad = ModernTokens::radius_px(tok.r_input, r.w, r.h, scale);
    let t1 = sp(1, scale).max(1);
    let t2 = sp(2, scale).max(2);
    let bg = if hovered || open { tok.hover } else { tok.card2 };
    let bdr = if open {
        tok.accent
    } else if hovered {
        tok.border_strong
    } else {
        tok.border
    };
    let bw = if open { t2 } else { t1 };
    fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bg);
    stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bw, bdr);

    let (asc, desc, _) = text.line_metrics(12.0, scale, FontRole::UiRegular);
    let ty = r.y + (r.h + asc - desc) / 2;
    let pad_l = sp(12, scale);
    let pad_r = sp(28, scale);
    let el = text.elide_right(value, (r.w - pad_l - pad_r).max(16), 12.0, scale, FontRole::UiRegular);
    surf.draw_text(
        text,
        r.x + pad_l,
        ty,
        r.x + r.w - pad_r + sp(4, scale),
        &el,
        12.0,
        scale,
        FontRole::UiRegular,
        tok.text,
    );
    draw_chevron(
        surf,
        r.x + r.w - sp(14, scale),
        r.y + r.h / 2,
        scale,
        if open { tok.accent } else { tok.muted },
        open,
    );
}

#[allow(clippy::too_many_arguments)]
fn draw_pill_button(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    r: Rect,
    label: &str,
    tok: &ModernTokens,
    scale: f32,
    hovered: bool,
    active: bool,
    enabled: bool,
    dot_col: Option<(u8, u8, u8)>,
    clip_top: i32,
    clip_bot: i32,
    dry_run: bool,
) {
    if dry_run || r.y + r.h <= clip_top || r.y >= clip_bot {
        return;
    }
    let rad = ModernTokens::radius_px(tok.r_pill, r.w, r.h, scale);
    let t1 = sp(1, scale).max(1);
    let (bg, bdr, fg) = if !enabled {
        (
            mix_rgb(tok.card, tok.canvas, 0.35),
            tok.border,
            mix_rgb(tok.muted, tok.card, 0.45),
        )
    } else if active {
        let fill = if hovered {
            mix_rgb(tok.accent, (255, 255, 255), 0.14)
        } else {
            tok.accent
        };
        (fill, fill, tok.accent_ink)
    } else if hovered {
        (tok.hover, tok.border_strong, tok.text)
    } else {
        (tok.card2, tok.border, tok.text)
    };

    fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bg);
    if !active || !enabled {
        stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t1, bdr);
    }

    let role = if active && enabled {
        FontRole::UiBold
    } else {
        FontRole::UiRegular
    };
    let (asc, desc, _) = text.line_metrics(11.5, scale, role);
    let tw = text.measure_width(label, 11.5, scale, role);
    let diam = sp(10, scale);
    let dot_gap = sp(7, scale);
    let content_w = tw + if dot_col.is_some() { diam + dot_gap } else { 0 };
    let mut cx = r.x + ((r.w - content_w) / 2).max(sp(10, scale));
    if let Some(dc) = dot_col {
        draw_swatch_dot(surf, cx + diam / 2, r.y + r.h / 2, diam, dc, active && enabled, tok, scale);
        cx += diam + dot_gap;
    }
    let ty = r.y + (r.h + asc - desc) / 2;
    let el = text.elide_right(label, (r.x + r.w - sp(8, scale) - cx).max(12), 11.5, scale, role);
    surf.draw_text(
        text,
        cx,
        ty,
        r.x + r.w - sp(6, scale),
        &el,
        11.5,
        scale,
        role,
        fg,
    );
}

#[allow(clippy::too_many_arguments)]
fn draw_segmented_pills(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<(HitId, Rect)>,
    x: i32,
    y: i32,
    max_w: i32,
    items: &[SegItem<'_>],
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> (i32, i32) {
    let scale = fs.scale;
    let tok = fs.tok;
    let seg_h = sp(26, scale);
    let pad = sp(3, scale);

    let mut measure_row = |side_pad: i32, gap: i32, diam: i32, dot_gap: i32, min_w: i32| -> (Vec<i32>, i32) {
        let widths: Vec<i32> = items
            .iter()
            .map(|it| {
                let tw = text.measure_width(it.label, 11.5, scale, FontRole::UiBold);
                let extra = if it.dot.is_some() { diam + dot_gap } else { 0 };
                (tw + extra + side_pad).max(min_w)
            })
            .collect();
        let total = pad * 2 + widths.iter().sum::<i32>() + gap * (items.len().saturating_sub(1) as i32);
        (widths, total)
    };

    let (mut widths, mut total_w) = measure_row(
        sp(22, scale),
        sp(3, scale),
        sp(10, scale),
        sp(6, scale),
        sp(46, scale),
    );
    let mut gap = sp(3, scale);
    let mut diam = sp(10, scale);
    let mut dot_gap = sp(6, scale);

    // If normal horizontal padding just barely exceeds `max_w`, tighten pill side padding cleanly
    // before wrapping so 4-pill rows stay aligned on one horizontal track.
    if total_w > max_w && items.len() <= 5 {
        let c_gap = sp(2, scale);
        let c_diam = sp(9, scale);
        let c_dgap = sp(5, scale);
        let (cw, ct) = measure_row(sp(14, scale), c_gap, c_diam, c_dgap, sp(38, scale));
        if ct <= max_w {
            widths = cw;
            total_w = ct;
            gap = c_gap;
            diam = c_diam;
            dot_gap = c_dgap;
        } else if items.len() <= 5 {
            let (uw, ut) = measure_row(sp(10, scale), c_gap, c_diam, c_dgap, sp(34, scale));
            if ut <= max_w {
                widths = uw;
                total_w = ut;
                gap = c_gap;
                diam = c_diam;
                dot_gap = c_dgap;
            }
        }
    }

    if total_w <= max_w {
        let track_h = seg_h + pad * 2;
        let track_r = Rect::new(x, y, total_w, track_h);
        if !dry_run && track_r.y + track_r.h > 0 && track_r.y < fs.view_h {
            let rad = ModernTokens::radius_px(tok.r_pill, track_r.w, track_r.h, scale);
            let track_bg = if tok.is_light { tok.card2 } else { tok.sidebar };
            let t1 = sp(1, scale).max(1);
            fill_rounded_rect(surf, track_r.x, track_r.y, track_r.w, track_r.h, rad, track_bg);
            stroke_rounded_rect(surf, track_r.x, track_r.y, track_r.w, track_r.h, rad, t1, tok.border);
        }
        let mut sx = x + pad;
        let sy = y + pad;
        for (it, &sw) in items.iter().zip(widths.iter()) {
            let sr = Rect::new(sx, sy, sw, seg_h);
            let is_hov = fs.hover == Some(it.hit);
            if !dry_run && sr.y + sr.h > 0 && sr.y < fs.view_h {
                let srad = ModernTokens::radius_px(tok.r_pill, sr.w, sr.h, scale);
                if it.active {
                    let fill = if is_hov {
                        mix_rgb(tok.accent, (255, 255, 255), 0.12)
                    } else {
                        tok.accent
                    };
                    fill_rounded_rect(surf, sr.x, sr.y, sr.w, sr.h, srad, fill);
                } else if is_hov {
                    fill_rounded_rect(surf, sr.x, sr.y, sr.w, sr.h, srad, tok.hover);
                }
                let role = if it.active {
                    FontRole::UiBold
                } else {
                    FontRole::UiRegular
                };
                let fg = if it.active {
                    tok.accent_ink
                } else if is_hov || it.dot.is_some() {
                    tok.text
                } else {
                    tok.muted
                };
                let (asc, desc, _) = text.line_metrics(11.5, scale, role);
                let tw = text.measure_width(it.label, 11.5, scale, role);
                let cw = tw + if it.dot.is_some() { diam + dot_gap } else { 0 };
                let mut cx = sr.x + ((sr.w - cw) / 2).max(sp(6, scale));
                if let Some(dc) = it.dot {
                    draw_swatch_dot(surf, cx + diam / 2, sr.y + sr.h / 2, diam, dc, it.active, tok, scale);
                    cx += diam + dot_gap;
                }
                surf.draw_text(
                    text,
                    cx,
                    sr.y + (sr.h + asc - desc) / 2,
                    sr.x + sr.w - sp(5, scale),
                    it.label,
                    11.5,
                    scale,
                    role,
                    fg,
                );
            }
            push_hit(hits, it.hit, sr, fs.view_h, dry_run);
            sx += sw + gap;
        }
        (total_w, track_h)
    } else {
        // Wrap cleanly onto multiple rows of full-pill buttons when narrow
        let btn_h = sp(28, scale);
        let wgap = sp(6, scale);
        let mut rx = x;
        let mut ry = y;
        let mut max_rx = x;
        for (it, &bw) in items.iter().zip(widths.iter()) {
            let clamped_w = bw.min(max_w);
            if rx > x && rx + clamped_w > x + max_w {
                rx = x;
                ry += btn_h + wgap;
            }
            let r = Rect::new(rx, ry, clamped_w, btn_h);
            draw_pill_button(
                surf,
                text,
                r,
                it.label,
                tok,
                scale,
                fs.hover == Some(it.hit),
                it.active,
                true,
                it.dot,
                0,
                fs.view_h,
                dry_run,
            );
            push_hit(hits, it.hit, r, fs.view_h, dry_run);
            rx += clamped_w + wgap;
            max_rx = max_rx.max(rx - wgap);
        }
        (max_rx - x, (ry - y) + btn_h)
    }
}

/// `−  [ 160 FPS ]  +` row under the `Custom` FPS pill. The field accepts typed digits while
/// focused (`st.fps_edit`), showing a caret; returns the row height.
#[allow(clippy::too_many_arguments)]
fn draw_custom_fps_stepper(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<(HitId, Rect)>,
    st: &PersonalizeState,
    fs: &FrameStyle<'_>,
    x: i32,
    y: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let h = sp(28, scale);
    let btn_w = sp(32, scale);
    let gap = sp(6, scale);
    let field_w = sp(96, scale).min((inner_w - 2 * (btn_w + gap)).max(sp(48, scale)));

    let dec_r = Rect::new(x, y, btn_w, h);
    let field_r = Rect::new(x + btn_w + gap, y, field_w, h);
    let inc_r = Rect::new(field_r.x + field_w + gap, y, btn_w, h);
    let dec_enabled = st.live_fps > MIN_LIVE_FPS;
    let inc_enabled = st.live_fps < MAX_LIVE_FPS;

    draw_pill_button(
        surf,
        text,
        dec_r,
        "\u{2212}",
        tok,
        scale,
        fs.hover == Some(HitId::LiveFpsDec),
        false,
        dec_enabled,
        None,
        0,
        fs.view_h,
        dry_run,
    );
    draw_pill_button(
        surf,
        text,
        inc_r,
        "+",
        tok,
        scale,
        fs.hover == Some(HitId::LiveFpsInc),
        false,
        inc_enabled,
        None,
        0,
        fs.view_h,
        dry_run,
    );
    push_hit(hits, HitId::LiveFpsDec, dec_r, fs.view_h, dry_run);
    push_hit(hits, HitId::LiveFpsInc, inc_r, fs.view_h, dry_run);
    push_hit(hits, HitId::LiveFpsField, field_r, fs.view_h, dry_run);

    if !dry_run && field_r.y + field_r.h > 0 && field_r.y < fs.view_h {
        let editing = st.fps_edit.is_some();
        let rad = ModernTokens::radius_px(tok.r_pill, field_r.w, field_r.h, scale);
        let t1 = sp(1, scale).max(1);
        let bg = if editing { tok.card } else { tok.card2 };
        let bdr = if editing {
            tok.accent
        } else if fs.hover == Some(HitId::LiveFpsField) {
            tok.border_strong
        } else {
            tok.border
        };
        fill_rounded_rect(surf, field_r.x, field_r.y, field_r.w, field_r.h, rad, bg);
        stroke_rounded_rect(surf, field_r.x, field_r.y, field_r.w, field_r.h, rad, t1, bdr);
        if editing {
            stroke_rounded_rect(surf, field_r.x, field_r.y, field_r.w, field_r.h, rad, t1 * 2, bdr);
        }

        let role = FontRole::UiBold;
        let num = match &st.fps_edit {
            Some(buf) => buf.clone(),
            None => st.live_fps.to_string(),
        };
        let suffix = " FPS";
        let (asc, desc, _) = text.line_metrics(11.5, scale, role);
        let nw = text.measure_width(&num, 11.5, scale, role);
        let sw = text.measure_width(suffix, 11.5, scale, FontRole::UiRegular);
        let caret_w = if editing { t1 + sp(2, scale) } else { 0 };
        let mut cx = field_r.x + ((field_r.w - (nw + caret_w + sw)) / 2).max(sp(6, scale));
        let ty = field_r.y + (field_r.h + asc - desc) / 2;
        let clip_r = field_r.x + field_r.w - sp(4, scale);
        surf.draw_text(text, cx, ty, clip_r, &num, 11.5, scale, role, tok.text);
        cx += nw;
        if editing {
            let ch = asc + desc;
            surf.fill_rect(cx + sp(1, scale), ty - asc, t1, ch.max(1), tok.accent);
            cx += caret_w;
        }
        surf.draw_text(text, cx, ty, clip_r, suffix, 11.5, scale, FontRole::UiRegular, tok.muted);

        // Range hint to the right of the stepper when there is room.
        let hint = format!("{MIN_LIVE_FPS}\u{2013}{MAX_LIVE_FPS} FPS");
        let hx = inc_r.x + inc_r.w + sp(10, scale);
        let hw = text.measure_width(&hint, 11.0, scale, FontRole::UiRegular);
        if hx + hw <= x + inner_w {
            let (ha, hd, _) = text.line_metrics(11.0, scale, FontRole::UiRegular);
            surf.draw_text(
                text,
                hx,
                y + (h + ha - hd) / 2,
                x + inner_w,
                &hint,
                11.0,
                scale,
                FontRole::UiRegular,
                tok.muted,
            );
        }
    }
    h
}

#[allow(clippy::too_many_arguments)]
fn draw_toggle_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<(HitId, Rect)>,
    x: i32,
    y: i32,
    w: i32,
    label: &str,
    on: bool,
    hit: HitId,
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let sw_w = sp(38, scale);
    let sw_h = sp(20, scale);
    let max_tw = (w - sw_w - sp(12, scale)).max(40);
    let role = FontRole::UiRegular;
    let (asc, desc, lh) = text.line_metrics(12.0, scale, role);

    // Wrap cleanly to 2 lines if a long label would otherwise truncate inside narrow cards.
    let mut lines: Vec<String> = Vec::new();
    if text.measure_width(label, 12.0, scale, role) <= max_tw {
        lines.push(label.to_string());
    } else {
        let mut cur = String::new();
        for word in label.split_whitespace() {
            let cand = if cur.is_empty() { word.to_string() } else { format!("{cur} {word}") };
            if cur.is_empty() || text.measure_width(&cand, 12.0, scale, role) <= max_tw {
                cur = cand;
            } else {
                lines.push(std::mem::replace(&mut cur, word.to_string()));
            }
        }
        if !cur.is_empty() {
            lines.push(cur);
        }
        if lines.len() > 2 {
            let rest = lines.split_off(1).join(" ");
            lines.push(text.elide_right(&rest, max_tw, 12.0, scale, role));
        }
    }

    let text_h = (lines.len() as i32) * lh;
    let row_h = if lines.len() > 1 {
        sp(30, scale).max(text_h + sp(6, scale))
    } else {
        sp(28, scale)
    };
    let row_r = Rect::new(x, y, w, row_h);
    let is_hov = fs.hover == Some(hit);

    if !dry_run && row_r.y + row_r.h > 0 && row_r.y < fs.view_h {
        if is_hov {
            let rad = ModernTokens::radius_px(8, row_r.w, row_r.h, scale);
            let hbg = mix_rgb(tok.card, tok.hover, 0.72);
            fill_rounded_rect(
                surf,
                row_r.x - sp(6, scale),
                row_r.y,
                row_r.w + sp(12, scale),
                row_r.h,
                rad,
                hbg,
            );
        }
        let block_y = row_r.y + (row_r.h - text_h) / 2;
        for (li, line) in lines.iter().enumerate() {
            let el = text.elide_right(line, max_tw, 12.0, scale, role);
            let baseline = if lines.len() == 1 {
                row_r.y + (row_r.h + asc - desc) / 2
            } else {
                block_y + (li as i32) * lh + asc
            };
            surf.draw_text(
                text,
                x,
                baseline,
                x + max_tw,
                &el,
                12.0,
                scale,
                role,
                tok.text,
            );
        }
        let sx = x + w - sw_w;
        let sy = row_r.y + (row_r.h - sw_h) / 2;
        draw_toggle_switch(surf, sx, sy, sw_w, sw_h, on, tok);
    }
    push_hit(hits, hit, row_r, fs.view_h, dry_run);
    row_h
}

/// Outline of a swatch that would melt into the page: near-black ones (`R+G+B < 75`, Pure Black
/// included) on a dark page get a light slate ring, near-white ones on a light page a dark slate
/// ring, a bit stronger under the pointer. `(colour, width in px)`, at least 2 px (3 px at 200 %).
pub fn swatch_outline(rgb: (u8, u8, u8), page_is_light: bool, hovered: bool, scale: f32) -> Option<((u8, u8, u8), i32)> {
    let sum = u32::from(rgb.0) + u32::from(rgb.1) + u32::from(rgb.2);
    let width = ((1.5 * scale).round() as i32).max(2);
    if !page_is_light && sum < 75 {
        Some((if hovered { (0xc4, 0xce, 0xdc) } else { (0x9a, 0xa6, 0xb8) }, width))
    } else if page_is_light && sum > 3 * 230 {
        Some((if hovered { (0x2d, 0x37, 0x48) } else { (0x5a, 0x67, 0x7a) }, width))
    } else {
        None
    }
}

#[allow(clippy::too_many_arguments)]
fn draw_color_swatch(
    surf: &mut ShmSurface,
    r: Rect,
    rgb: (u8, u8, u8),
    is_cur: bool,
    is_hov: bool,
    fs: &FrameStyle<'_>,
    dry_run: bool,
) {
    if dry_run || r.y + r.h <= 0 || r.y >= fs.view_h {
        return;
    }
    let scale = fs.scale;
    let tok = fs.tok;
    let t1 = sp(1, scale).max(1);
    let t2 = sp(2, scale).max(2);
    let rad = ModernTokens::radius_px(6, r.w, r.h, scale);
    let outline = swatch_outline(rgb, tok.is_light, is_hov, scale);

    if is_cur {
        // Outer accent ring + crisp bright white inner halo + rounded swatch fill
        stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t2, tok.accent);
        let mid_in = t2;
        let mid_r = (rad - mid_in).max(2);
        stroke_rounded_rect(
            surf,
            r.x + mid_in,
            r.y + mid_in,
            r.w - mid_in * 2,
            r.h - mid_in * 2,
            mid_r,
            t1,
            (255, 255, 255),
        );
        let fill_in = t2 + t1;
        let fill_r = (rad - fill_in).max(1);
        fill_rounded_rect(
            surf,
            r.x + fill_in,
            r.y + fill_in,
            r.w - fill_in * 2,
            r.h - fill_in * 2,
            fill_r,
            rgb,
        );
    } else {
        fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, rgb);
        if let Some((ring, w)) = outline {
            stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, w, ring);
        } else if is_hov {
            let hov_ring = if tok.is_light { tok.text } else { (255, 255, 255) };
            stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t2, hov_ring);
        }
    }
}

fn blit_thumb_rounded(
    surf: &mut ShmSurface,
    r: Rect,
    rad: i32,
    pix: &IconPixmap,
    view_h: i32,
) {
    if pix.w == 0 || pix.h == 0 || r.w <= 0 || r.h <= 0 {
        return;
    }
    let sw = surf.width() as i32;
    let sh = surf.height() as i32;
    let max_y = view_h.min(sh);
    let rf = rad.clamp(0, (r.w.min(r.h) / 2).max(0)) as f32;
    let cx_l = r.x as f32 + rf;
    let cx_r = (r.x + r.w) as f32 - rf;
    let cy_t = r.y as f32 + rf;
    let cy_b = (r.y + r.h) as f32 - rf;
    let dst = surf.pixels_mut();

    // Aspect-fill (center-crop) so 16:9, 4:3, and portrait wallpapers never stretch or distort
    let src_w = pix.w as f32;
    let src_h = pix.h as f32;
    let dst_aspect = r.w as f32 / r.h as f32;
    let src_aspect = src_w / src_h;
    let (crop_x, crop_y, crop_w, crop_h) = if src_aspect > dst_aspect {
        let cw = src_h * dst_aspect;
        ((src_w - cw) * 0.5, 0.0, cw, src_h)
    } else {
        let ch = src_w / dst_aspect;
        (0.0, (src_h - ch) * 0.5, src_w, ch)
    };

    for dy in 0..r.h {
        let py = r.y + dy;
        if py < 0 || py >= max_y {
            continue;
        }
        let fy = py as f32 + 0.5;
        let cdy = if fy < cy_t {
            cy_t - fy
        } else if fy > cy_b {
            fy - cy_b
        } else {
            0.0
        };
        let sy = (crop_y + ((dy as f32 + 0.5) / r.h as f32) * crop_h)
            .clamp(0.0, src_h - 1.0) as u32;
        for dx in 0..r.w {
            let px = r.x + dx;
            if px < 0 || px >= sw {
                continue;
            }
            if cdy > 0.0 {
                let fx = px as f32 + 0.5;
                let cdx = if fx < cx_l {
                    cx_l - fx
                } else if fx > cx_r {
                    fx - cx_r
                } else {
                    0.0
                };
                if cdx > 0.0 && (cdx * cdx + cdy * cdy).sqrt() > rf {
                    continue;
                }
            }
            let sx = (crop_x + ((dx as f32 + 0.5) / r.w as f32) * crop_w)
                .clamp(0.0, src_w - 1.0) as u32;
            let si = ((sy * pix.w + sx) * 4) as usize;
            let di = ((py as usize) * (sw as usize) + (px as usize)) * 4;
            if di + 3 < dst.len() && si + 3 < pix.rgba.len() {
                dst[di] = pix.rgba[si + 2];
                dst[di + 1] = pix.rgba[si + 1];
                dst[di + 2] = pix.rgba[si];
                dst[di + 3] = 255;
            }
        }
    }
}

fn load_thumb_cached<'a>(
    cache: &'a mut HashMap<PathBuf, Option<IconPixmap>>,
    path: &Path,
    w: u32,
    h: u32,
) -> Option<&'a IconPixmap> {
    if !cache.contains_key(path) {
        let target = w.max(h).max(64);
        let pix = fs::read(path)
            .ok()
            .and_then(|bytes| decode_png_bytes(&bytes, target))
            .or_else(|| {
                crate::wallpaper::decode_thumbnail_rgba(path, target).map(|(pw, ph, rgba)| {
                    IconPixmap {
                        w: pw,
                        h: ph,
                        rgba,
                    }
                })
            });
        cache.insert(path.to_path_buf(), pix);
    }
    cache.get(path).and_then(|o| o.as_ref())
}

// ---------------------------------------------------------------------------
// 4 Elevated Cards (Dry-Run Measure + Crisp Render)
// ---------------------------------------------------------------------------

#[allow(clippy::too_many_arguments)]
fn draw_card_background(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    thumbs: &mut HashMap<PathBuf, Option<IconPixmap>>,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let mut y = y_start;

    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Background & Source"),
        i18n::tr("Pick a picture, colour, slideshow, or live scene in one click"),
        fs,
        dry_run,
    );

    let combo_h = sp(30, scale);
    let btn_h = sp(28, scale);

    // Background mode 1-click segmented pills
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Background mode"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(6, scale);

    let bg_mode_items: Vec<SegItem<'_>> = WP_MODES
        .iter()
        .enumerate()
        .map(|(idx, (k, _))| SegItem {
            label: wp_mode_label(k),
            hit: HitId::BgMode(idx),
            active: st.wp_mode == *k,
            dot: None,
        })
        .collect();
    let (_, bg_seg_h) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &bg_mode_items, fs, dry_run);
    y += bg_seg_h + sp(8, scale);

    match st.wp_mode.as_str() {
        "color" => {
            y += draw_label_line(
                surf,
                text,
                x,
                y,
                inner_w,
                11.5,
                FontRole::UiRegular,
                i18n::tr("Choose your background color"),
                tok.muted,
                fs,
                dry_run,
            ) + sp(6, scale);

            let sw_gap = sp(5, scale);
            let sw_sz = sp(26, scale).min((inner_w - 7 * sw_gap) / 8).max(sp(20, scale));
            for (i, hex) in BG_COLORS.iter().enumerate() {
                let col_i = (i % 8) as i32;
                let row_i = (i / 8) as i32;
                let r = Rect::new(
                    x + col_i * (sw_sz + sw_gap),
                    y + row_i * (sw_sz + sw_gap),
                    sw_sz,
                    sw_sz,
                );
                let chosen = st.wp_color.eq_ignore_ascii_case(hex);
                let is_hov = fs.hover == Some(HitId::BgSwatch(i));
                let rgb = theme::hex_to_rgb(hex).unwrap_or((0, 0, 0));
                draw_color_swatch(surf, r, rgb, chosen, is_hov, fs, dry_run);
                push_hit(hits, HitId::BgSwatch(i), r, fs.view_h, dry_run);
            }
            y += 3 * sw_sz + 2 * sw_gap + sp(10, scale);

            let cc_lbl = i18n::tr("Custom color...");
            let btn_w = (text.measure_width(cc_lbl, 11.5, scale, FontRole::UiRegular) + sp(42, scale))
                .clamp(sp(124, scale), inner_w);
            let btn_r = Rect::new(x, y, btn_w, btn_h);
            draw_pill_button(
                surf,
                text,
                btn_r,
                cc_lbl,
                tok,
                scale,
                fs.hover == Some(HitId::BgCustomColor),
                false,
                true,
                theme::hex_to_rgb(&st.wp_color),
                0,
                fs.view_h,
                dry_run,
            );
            push_hit(hits, HitId::BgCustomColor, btn_r, fs.view_h, dry_run);
            y += btn_h + sp(6, scale);
        }
        "picture" => {
            y += draw_label_line(
                surf,
                text,
                x,
                y,
                inner_w,
                11.5,
                FontRole::UiRegular,
                i18n::tr("Choose your picture"),
                tok.muted,
                fs,
                dry_run,
            ) + sp(6, scale);

            let tgap = sp(6, scale);
            let tw = ((inner_w - 4 * tgap) / 5).clamp(sp(60, scale), sp(128, scale));
            let th_px = (tw * 9 / 16).max(sp(44, scale));
            let count = st.avail_pictures.len().min(10);
            if count > 0 {
                let rows = count.div_ceil(5) as i32;
                let t1 = sp(1, scale).max(1);
                let t2 = sp(2, scale).max(2);
                let rad = ModernTokens::radius_px(8, tw, th_px, scale);
                for (idx, p) in st.avail_pictures.iter().take(10).enumerate() {
                    let c = (idx % 5) as i32;
                    let rw = (idx / 5) as i32;
                    let r = Rect::new(x + c * (tw + tgap), y + rw * (th_px + tgap), tw, th_px);
                    let chosen = !st.wp_image.is_empty() && Path::new(&st.wp_image) == p.as_path();
                    let is_hov = fs.hover == Some(HitId::PictureThumb(idx));
                    if !dry_run && r.y + r.h > 0 && r.y < fs.view_h {
                        fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, tok.card2);
                        if let Some(pix) = load_thumb_cached(thumbs, p, tw as u32, th_px as u32) {
                            blit_thumb_rounded(surf, r, rad, pix, fs.view_h);
                        } else {
                            let stem = p
                                .file_stem()
                                .and_then(|s| s.to_str())
                                .unwrap_or(i18n::tr("Image"));
                            let el = text.elide_right(stem, r.w - sp(10, scale), 9.5, scale, FontRole::UiRegular);
                            let (a, d, _) = text.line_metrics(9.5, scale, FontRole::UiRegular);
                            surf.draw_text(
                                text,
                                r.x + sp(5, scale),
                                r.y + (r.h + a - d) / 2,
                                r.x + r.w - sp(5, scale),
                                &el,
                                9.5,
                                scale,
                                FontRole::UiRegular,
                                tok.muted,
                            );
                        }
                        if chosen {
                            stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t2, tok.accent);
                            stroke_rounded_rect(
                                surf,
                                r.x + t2,
                                r.y + t2,
                                r.w - t2 * 2,
                                r.h - t2 * 2,
                                (rad - t2).max(2),
                                t1,
                                (255, 255, 255),
                            );
                        } else if is_hov {
                            let hc = if tok.is_light { tok.text } else { (255, 255, 255) };
                            stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t2, hc);
                        } else {
                            stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t1, tok.border);
                        }
                    }
                    push_hit(hits, HitId::PictureThumb(idx), r, fs.view_h, dry_run);
                }
                y += rows * th_px + (rows - 1).max(0) * tgap + sp(10, scale);
            }

            let br_lbl = i18n::tr("Browse...");
            let br_w = (text.measure_width(br_lbl, 11.5, scale, FontRole::UiRegular) + sp(28, scale))
                .clamp(sp(104, scale), inner_w);
            let br_r = Rect::new(x, y, br_w, combo_h);
            draw_pill_button(
                surf,
                text,
                br_r,
                br_lbl,
                tok,
                scale,
                fs.hover == Some(HitId::PictureBrowse),
                false,
                true,
                None,
                0,
                fs.view_h,
                dry_run,
            );
            push_hit(hits, HitId::PictureBrowse, br_r, fs.view_h, dry_run);
            y += combo_h + sp(10, scale);
        }
        "slideshow" => {
            let folder_txt = if st.slide_folder.is_empty() {
                i18n::tr("No folder selected")
            } else {
                st.slide_folder.as_str()
            };
            let fb_lbl = i18n::tr("Browse folder...");
            let btn_w = (text.measure_width(fb_lbl, 11.5, scale, FontRole::UiRegular) + sp(26, scale))
                .clamp(sp(124, scale), (inner_w - sp(120, scale)).max(sp(124, scale)));
            let path_r = Rect::new(x, y, (inner_w - btn_w - sp(8, scale)).max(sp(120, scale)), combo_h);
            if !dry_run && path_r.y + path_r.h > 0 && path_r.y < fs.view_h {
                let rad = ModernTokens::radius_px(tok.r_input, path_r.w, path_r.h, scale);
                let t1 = sp(1, scale).max(1);
                fill_rounded_rect(surf, path_r.x, path_r.y, path_r.w, path_r.h, rad, tok.card2);
                stroke_rounded_rect(surf, path_r.x, path_r.y, path_r.w, path_r.h, rad, t1, tok.border);
                let (a, d, _) = text.line_metrics(11.5, scale, FontRole::UiRegular);
                let el = text.elide_right(folder_txt, path_r.w - sp(18, scale), 11.5, scale, FontRole::UiRegular);
                surf.draw_text(
                    text,
                    path_r.x + sp(10, scale),
                    path_r.y + (path_r.h + a - d) / 2,
                    path_r.x + path_r.w - sp(8, scale),
                    &el,
                    11.5,
                    scale,
                    FontRole::UiRegular,
                    tok.muted,
                );
            }
            let fb_r = Rect::new(x + inner_w - btn_w, y, btn_w, combo_h);
            draw_pill_button(
                surf,
                text,
                fb_r,
                fb_lbl,
                tok,
                scale,
                fs.hover == Some(HitId::SlideBrowseFolder),
                false,
                true,
                None,
                0,
                fs.view_h,
                dry_run,
            );
            push_hit(hits, HitId::SlideBrowseFolder, fb_r, fs.view_h, dry_run);
            y += combo_h + sp(10, scale);

            // Interval dropdown + Next picture pill
            let np_lbl = i18n::tr("Next picture");
            let np_w = (text.measure_width(np_lbl, 11.5, scale, FontRole::UiRegular) + sp(26, scale))
                .clamp(sp(112, scale), (inner_w - sp(110, scale)).max(sp(112, scale)));
            let iv_w = sp(148, scale).min((inner_w - np_w - sp(8, scale)).max(sp(96, scale)));
            let iv_r = Rect::new(x, y, iv_w, combo_h);
            let iv_lbl = SLIDE_INTERVALS
                .iter()
                .find(|(m, _)| *m == st.slide_interval_min)
                .map(|(_, l)| i18n::tr(l).to_string())
                .unwrap_or_else(|| format!("{} min", st.slide_interval_min));
            draw_modern_combo(
                surf,
                text,
                iv_r,
                &iv_lbl,
                fs,
                fs.hover == Some(HitId::Dropdown(DropdownKind::SlideInterval)),
                fs.open_dd.is_some_and(|d| d.kind == DropdownKind::SlideInterval),
                dry_run,
            );
            push_hit(hits, HitId::Dropdown(DropdownKind::SlideInterval), iv_r, fs.view_h, dry_run);

            let np_r = Rect::new(iv_r.x + iv_r.w + sp(8, scale), y, np_w, combo_h);
            draw_pill_button(
                surf,
                text,
                np_r,
                np_lbl,
                tok,
                scale,
                fs.hover == Some(HitId::SlideNext),
                false,
                !st.slide_folder.is_empty(),
                None,
                0,
                fs.view_h,
                dry_run,
            );
            if !st.slide_folder.is_empty() {
                push_hit(hits, HitId::SlideNext, np_r, fs.view_h, dry_run);
            }
            y += combo_h + sp(8, scale);

            // Shuffle toggle row
            y += draw_toggle_row(
                surf,
                text,
                hits,
                x,
                y,
                inner_w,
                i18n::tr("Shuffle slideshow order"),
                st.slide_shuffle,
                HitId::SlideShuffle,
                fs,
                dry_run,
            ) + sp(6, scale);
        }
        _ => {}
    }

    // Live wallpaper scene selector & auto-pause pill toggles (always accessible inside Card 1)
    if st.wp_mode != "live" {
        y += draw_divider(surf, x, y, inner_w, fs, dry_run);
    }

    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Live wallpaper scene"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(6, scale);

    let live_items: Vec<SegItem<'_>> = LIVE_PRESETS
        .iter()
        .enumerate()
        .map(|(idx, (k, lbl))| SegItem {
            label: tr_personalize(lbl),
            hit: HitId::LivePreset(idx),
            active: st.live_mode == *k,
            dot: None,
        })
        .collect();
    // Two balanced rows (4 + 3), like the colour theme pills.
    for (i, row) in live_items.chunks(LIVE_PRESETS_PER_ROW).enumerate() {
        if i > 0 {
            y += sp(4, scale);
        }
        let (_, rh) = draw_segmented_pills(surf, text, hits, x, y, inner_w, row, fs, dry_run);
        y += rh;
    }
    if st.wp_mode == "live" {
        y += sp(10, scale);
        y += draw_wrapped_lines(surf, text, x, y, inner_w, 11.0, live_scene_blurb(&st.live_mode), tok.muted, fs, dry_run);
        if is_procedural_live_scene(&st.live_mode) {
            y += sp(10, scale);
            y += draw_live_color_pills(surf, text, st, hits, fs, x, y, inner_w, dry_run);
        }
    }

    y - y_start
}

/// `Color theme` of the procedural scenes: two rows of four pills, each with a dot previewing
/// its colour (the accent pill shows the live shell accent). Returns the height used.
#[allow(clippy::too_many_arguments)]
fn draw_live_color_pills(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let mut y = y_start;
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Color theme"),
        fs.tok.muted,
        fs,
        dry_run,
    ) + sp(6, scale);
    let items: Vec<SegItem<'_>> = LIVE_COLORS
        .iter()
        .enumerate()
        .map(|(idx, (k, lbl, dot))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::LiveColor(idx),
            active: st.live_color == *k,
            dot: Some(dot.unwrap_or(fs.tok.accent)),
        })
        .collect();
    for (i, row) in items.chunks(4).enumerate() {
        if i > 0 {
            y += sp(4, scale);
        }
        let (_, rh) = draw_segmented_pills(surf, text, hits, x, y, inner_w, row, fs, dry_run);
        y += rh;
    }
    y - y_start
}

/// Right half of the `Background` tab: picture hue shift plus the live scene motion, frame rate,
/// and power controls (always reachable, so a scene is tuned before it is switched on).
#[allow(clippy::too_many_arguments)]
fn draw_card_bg_motion(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let mut y = y_start;

    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Motion, Fit & Power"),
        i18n::tr("Live scene speed, frame rate cap, and automatic pausing"),
        fs,
        dry_run,
    );

    if matches!(st.wp_mode.as_str(), "picture" | "slideshow") {
        y += draw_label_line(
            surf,
            text,
            x,
            y,
            inner_w,
            11.5,
            FontRole::UiRegular,
            i18n::tr("Choose a fit"),
            tok.muted,
            fs,
            dry_run,
        ) + sp(4, scale);
        let combo_h = sp(28, scale);
        let fit_r = Rect::new(x, y, sp(200, scale).min(inner_w), combo_h);
        let fit_lbl = WP_STYLES
            .iter()
            .find(|(k, _)| *k == st.wp_style.as_str())
            .map(|(_, l)| i18n::tr(l))
            .unwrap_or_else(|| i18n::tr("Fill"));
        draw_modern_combo(
            surf,
            text,
            fit_r,
            fit_lbl,
            fs,
            fs.hover == Some(HitId::Dropdown(DropdownKind::WpStyle)),
            fs.open_dd.is_some_and(|d| d.kind == DropdownKind::WpStyle),
            dry_run,
        );
        push_hit(hits, HitId::Dropdown(DropdownKind::WpStyle), fit_r, fs.view_h, dry_run);
        y += combo_h + sp(6, scale);
    }
    if st.wp_mode == "picture" {
        // Ambient hue shift pill bar
        y += draw_label_line(
            surf,
            text,
            x,
            y,
            inner_w,
            11.5,
            FontRole::UiRegular,
            i18n::tr("Ambient hue shift"),
            tok.muted,
            fs,
            dry_run,
        ) + sp(3, scale);
        let hue_items: Vec<SegItem<'_>> = HUE_SHIFT_MODES
            .iter()
            .enumerate()
            .map(|(idx, (k, lbl))| SegItem {
                label: i18n::tr(lbl),
                hit: HitId::HueShift(idx),
                active: st.hue_shift == *k,
                dot: None,
            })
            .collect();
        let (_, sh) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &hue_items, fs, dry_run);
        y += sh + sp(2, scale);
    }
    if st.wp_mode != "live" {
        if matches!(st.wp_mode.as_str(), "picture" | "slideshow") {
            y += draw_divider(surf, x, y, inner_w, fs, dry_run);
        }
        y += draw_wrapped_lines(
            surf,
            text,
            x,
            y,
            inner_w,
            11.0,
            i18n::tr("Live scene controls apply when a scene is active."),
            tok.muted,
            fs,
            dry_run,
        ) + sp(4, scale);
    }

    // Animation speed + frame rate cap of the procedural scenes.
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Animation speed"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(4, scale);
    let speed_items: Vec<SegItem<'_>> = LIVE_SPEEDS
        .iter()
        .enumerate()
        .map(|(idx, (v, lbl))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::LiveSpeed(idx),
            active: (st.live_speed - v).abs() < 1e-6,
            dot: None,
        })
        .collect();
    let (_, sh_seg) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &speed_items, fs, dry_run);
    y += sh_seg + sp(5, scale);

    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Frame rate cap"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(4, scale);
    let custom_fps = st.live_fps_custom_active();
    let mut fps_items: Vec<SegItem<'_>> = LIVE_FPS_CAPS
        .iter()
        .enumerate()
        .map(|(idx, (v, lbl))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::LiveFps(idx),
            active: !custom_fps && st.live_fps == *v,
            dot: None,
        })
        .collect();
    fps_items.push(SegItem {
        label: i18n::t(MsgKey::Custom),
        hit: HitId::LiveFpsCustom,
        active: custom_fps,
        dot: None,
    });
    let (_, fh_seg) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &fps_items, fs, dry_run);
    y += fh_seg + sp(4, scale);
    if custom_fps {
        y += draw_custom_fps_stepper(surf, text, hits, st, fs, x, y, inner_w, dry_run) + sp(5, scale);
    }

    y += draw_toggle_row(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        i18n::tr("Pause when covered"),
        st.pause_on_covered,
        HitId::PauseCovered,
        fs,
        dry_run,
    ) + sp(2, scale);

    y += draw_toggle_row(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        i18n::tr("Pause on battery"),
        st.pause_on_battery,
        HitId::PauseBattery,
        fs,
        dry_run,
    ) + sp(2, scale);

    y += draw_wrapped_lines(
        surf,
        text,
        x,
        y,
        inner_w,
        10.5,
        i18n::tr("Auto-pauses at 0.00% CPU in fullscreen, Game Mode, Lock Screen, or covered windows."),
        tok.muted,
        fs,
        dry_run,
    );

    y - y_start
}

/// Live miniature NFUA desktop preview reflecting `apps_mode`, `shell_mode`, `accent`,
/// `frames_title_active` / `frames_follow_accent`, `taskbar_accent_on` / `taskbar_accent_color`,
/// `frames_corner_radius`, `frames_button_side`, `frames_button_style`, `taskbar_alignment`,
/// and background wallpaper state.
#[allow(clippy::too_many_arguments)]
fn draw_live_desktop_preview(
    surf: &mut ShmSurface,
    st: &PersonalizeState,
    thumbs: &mut HashMap<PathBuf, Option<IconPixmap>>,
    fs: &FrameStyle<'_>,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
) {
    if w < 24 || h < 24 || y + h <= 0 || y >= fs.view_h {
        return;
    }
    let scale = fs.scale;
    let tok = fs.tok;
    let t1 = sp(1, scale).max(1);
    let r = Rect::new(x, y, w, h);
    let rad = ModernTokens::radius_px(8, w, h, scale);

    // 1. Desktop backdrop (solid color, picture thumbnail, or live theme tint)
    let mut painted_thumb = false;
    if st.wp_mode == "color" {
        let col = theme::hex_to_rgb(&st.wp_color).unwrap_or((14, 18, 28));
        fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, col);
    } else if (st.wp_mode == "picture" || st.wp_mode == "slideshow") && !st.wp_image.is_empty() {
        let img_path = Path::new(&st.wp_image);
        if let Some(pix) = load_thumb_cached(thumbs, img_path, w as u32, h as u32) {
            blit_thumb_rounded(surf, r, rad, pix, fs.view_h);
            painted_thumb = true;
        }
    }
    if st.wp_mode != "color" && !painted_thumb {
        let tint = if st.wp_mode == "live" {
            LIVE_COLORS
                .iter()
                .find(|(k, _, _)| *k == st.live_color.as_str())
                .and_then(|(_, _, dot)| *dot)
                .unwrap_or(tok.accent)
        } else {
            tok.accent
        };
        let bg_base = mix_rgb((14, 18, 30), tint, 0.22);
        fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bg_base);
        let glow_h = (h * 45 / 100).max(10);
        let glow_r = rad.min(glow_h / 2);
        let glow_col = mix_rgb((22, 28, 46), tint, 0.36);
        fill_rounded_rect(
            surf,
            r.x + sp(6, scale),
            r.y + h / 4,
            (w - sp(12, scale)).max(4),
            glow_h,
            glow_r,
            glow_col,
        );
    }

    let app_tok = resolve_mode_tokens(st.apps_mode == ThemeMode::Light, &st.accent);
    let shell_tok = resolve_mode_tokens(st.shell_mode == ThemeMode::Light, &st.accent);

    // 2. Tiny desktop icons on the left when desktop icons are enabled
    let tb_h = (h / 6).clamp(sp(18, scale), sp(24, scale));
    let work_h = (h - tb_h).max(16);
    if st.show_icons {
        let ic_sz = sp(10, scale).max(6);
        let ic_x = r.x + sp(9, scale);
        for idx in 0..3 {
            let ic_y = r.y + sp(10, scale) + idx * (ic_sz + sp(11, scale));
            if ic_y + ic_sz + sp(5, scale) >= r.y + work_h {
                break;
            }
            let ic_col = match idx {
                0 => (0x38, 0xbd, 0xf8),
                1 => (0xf5, 0xb9, 0x42),
                _ => (0x94, 0xa3, 0xb8),
            };
            let irad = sp(2, scale).max(1);
            fill_rounded_rect(surf, ic_x, ic_y, ic_sz, ic_sz, irad, ic_col);
            let lbl_w = ic_sz + sp(4, scale);
            fill_rounded_rect(
                surf,
                ic_x - sp(2, scale),
                ic_y + ic_sz + sp(2, scale),
                lbl_w,
                sp(2, scale).max(1),
                1,
                (235, 240, 248),
            );
        }
    }

    // Scaled corner radius mirroring `frames_corner_radius` (`0` -> sharp 90deg corners)
    let win_r = if st.frames_corner_radius <= 0 {
        0
    } else {
        sp((st.frames_corner_radius * 2 / 3).max(3), scale)
    };

    // 3. Secondary background window (adds layered depth)
    let bw_x = r.x + (w * 20 / 100);
    let bw_y = r.y + sp(10, scale);
    let bw_w = (w * 54 / 100).max(24);
    let bw_h = (work_h * 58 / 100).max(20);
    fill_rounded_rect(surf, bw_x, bw_y, bw_w, bw_h, win_r, app_tok.sidebar);
    stroke_rounded_rect(surf, bw_x, bw_y, bw_w, bw_h, win_r, t1, app_tok.border);

    // 4. Foreground active app window (shows apps_mode, window frame tint, corner radius & accent)
    let wx = r.x + (w * 28 / 100);
    let wy = r.y + sp(22, scale);
    let ww = (w - (wx - r.x) - sp(10, scale)).max(36);
    let wh = (work_h - sp(30, scale)).max(28);
    fill_rounded_rect(surf, wx, wy, ww, wh, win_r, app_tok.card);

    let title_h = sp(17, scale).min(wh / 2);
    let title_bg = st.target_bar_color(PaletteTarget::Frames);
    let title_ink = theme::contrast_ink(title_bg);
    if win_r > 0 {
        fill_rounded_rect(surf, wx, wy, ww, title_h, win_r, title_bg);
        let sq = win_r.min(title_h / 2);
        surf.fill_rect(wx, wy + title_h - sq, ww, sq, title_bg);
    } else {
        surf.fill_rect(wx, wy, ww, title_h, title_bg);
    }

    // Window buttons (left or right, classic / modern / dots) + mini title bar line
    let btn_sz = sp(5, scale).max(3);
    let btn_gap = sp(3, scale).max(2);
    let btns_w = btn_sz * 3 + btn_gap * 2;
    let btns_y = wy + (title_h - btn_sz) / 2;
    let left_btns = st.frames_button_side == "left";
    let btns_x0 = if left_btns {
        wx + sp(6, scale)
    } else {
        wx + ww - sp(6, scale) - btns_w
    };
    let bar_x = if left_btns {
        btns_x0 + btns_w + sp(7, scale)
    } else {
        wx + sp(8, scale)
    };
    let bar_w = (ww - btns_w - sp(22, scale)).clamp(8, sp(46, scale));
    let bar_h = sp(3, scale).max(2);
    fill_rounded_rect(
        surf,
        bar_x,
        wy + (title_h - bar_h) / 2,
        bar_w,
        bar_h,
        bar_h / 2,
        mix_rgb(title_bg, title_ink, 0.72),
    );
    for bi in 0..3 {
        let bx = btns_x0 + bi * (btn_sz + btn_gap);
        let is_close = if left_btns { bi == 0 } else { bi == 2 };
        let col = if st.frames_button_style == "dots" {
            let idx = if left_btns { bi } else { 2 - bi };
            match idx {
                0 => (0xef, 0x44, 0x44),
                1 => (0xf5, 0x9e, 0x0b),
                _ => (0x22, 0xc5, 0x5e),
            }
        } else if is_close {
            (0xe8, 0x3b, 0x48)
        } else {
            mix_rgb(title_bg, title_ink, 0.65)
        };
        let brad = if st.frames_button_style == "dots" || st.frames_button_style == "modern" {
            btn_sz / 2
        } else {
            0
        };
        fill_rounded_rect(surf, bx, btns_y, btn_sz, btn_sz, brad, col);
    }

    // Active window body: mini sidebar + card + accent pill & toggle
    let body_y = wy + title_h + sp(5, scale);
    let body_h = (wh - title_h - sp(10, scale)).max(8);
    let side_w = (ww * 27 / 100).max(12);
    let side_x = wx + sp(5, scale);
    let card_r = win_r.min(sp(4, scale));
    fill_rounded_rect(surf, side_x, body_y, side_w, body_h, card_r, app_tok.sidebar);
    let nav_h = sp(7, scale).max(4);
    if body_h > nav_h + sp(6, scale) {
        fill_rounded_rect(
            surf,
            side_x + sp(3, scale),
            body_y + sp(4, scale),
            (side_w - sp(6, scale)).max(4),
            nav_h,
            card_r.min(nav_h / 2),
            app_tok.accent,
        );
        if body_h > nav_h * 2 + sp(12, scale) {
            fill_rounded_rect(
                surf,
                side_x + sp(3, scale),
                body_y + sp(4, scale) + nav_h + sp(4, scale),
                (side_w - sp(8, scale)).max(4),
                sp(4, scale).max(2),
                1,
                app_tok.border_strong,
            );
        }
    }

    let c_x = side_x + side_w + sp(5, scale);
    let c_w = (wx + ww - sp(5, scale) - c_x).max(12);
    fill_rounded_rect(surf, c_x, body_y, c_w, body_h, card_r, app_tok.card2);
    if c_w > sp(16, scale) && body_h > sp(20, scale) {
        let sk_x = c_x + sp(6, scale);
        let sk_w = (c_w - sp(12, scale)).max(6);
        let line_h = sp(3, scale).max(2);
        fill_rounded_rect(surf, sk_x, body_y + sp(6, scale), (sk_w * 3 / 4).max(6), line_h, 1, app_tok.text);
        fill_rounded_rect(surf, sk_x, body_y + sp(13, scale), sk_w, line_h, 1, app_tok.muted);
        let pill_y = body_y + body_h - sp(14, scale);
        if pill_y > body_y + sp(18, scale) {
            let pw = (sk_w / 2).clamp(sp(16, scale), sp(32, scale));
            let ph = sp(8, scale).max(5);
            fill_rounded_rect(surf, sk_x, pill_y, pw, ph, ph / 2, app_tok.accent);
            let tw = sp(14, scale);
            if sk_w > pw + tw + sp(6, scale) {
                draw_toggle_switch(surf, c_x + c_w - sp(6, scale) - tw, pill_y, tw, ph, true, &app_tok);
            }
        }
    }
    stroke_rounded_rect(surf, wx, wy, ww, wh, win_r, t1, app_tok.border_strong);

    // 5. Taskbar at bottom (reflects shell_mode, taskbar_accent_on/color, and alignment)
    let tb_y = r.y + r.h - tb_h;
    let tb_bg = if st.taskbar_accent_on {
        st.target_bar_color(PaletteTarget::Taskbar)
    } else {
        shell_tok.sidebar
    };
    fill_rounded_rect(surf, r.x, tb_y, r.w, tb_h, rad, tb_bg);
    if rad > 0 {
        surf.fill_rect(r.x, tb_y, r.w, rad.min(tb_h / 2), tb_bg);
    }
    let tb_sep = if st.taskbar_accent_on {
        mix_rgb(tb_bg, (255, 255, 255), 0.20)
    } else {
        shell_tok.border
    };
    surf.fill_rect(r.x, tb_y, r.w, t1, tb_sep);

    // NFUA 3x3 square-grid Start logo (Iron Rule #1: strict 90deg sharp corners!) + 3 app tiles
    let sq = sp(2, scale).max(2);
    let sq_gap = sp(1, scale).max(1);
    let logo_sz = sq * 3 + sq_gap * 2;
    let item_sz = logo_sz + sp(3, scale);
    let item_gap = sp(5, scale);
    let group_w = logo_sz + item_gap + 3 * item_sz + 2 * item_gap;
    let gx = if st.taskbar_alignment == "center" {
        r.x + (r.w - group_w) / 2
    } else {
        r.x + sp(8, scale)
    };
    let ly = tb_y + (tb_h - logo_sz) / 2;

    if nfua_common_rs::theme::contrast_ratio_rgb(NFUA_LOGO_BLUE, tb_bg) < 2.2 {
        let pad = sp(2, scale).max(1);
        surf.fill_rect(gx - pad, ly - pad, logo_sz + pad * 2, logo_sz + pad * 2, (0x0c, 0x10, 0x18));
    }
    for row in 0..3 {
        for col_i in 0..3 {
            let c = if row == 1 && col_i == 1 {
                NFUA_LOGO_YELLOW
            } else {
                NFUA_LOGO_BLUE
            };
            surf.fill_rect(
                gx + col_i * (sq + sq_gap),
                ly + row * (sq + sq_gap),
                sq,
                sq,
                c,
            );
        }
    }

    let tb_ink = theme::contrast_ink(tb_bg);
    let ind_col = if st.taskbar_accent_on { tb_ink } else { shell_tok.accent };
    let mut ax = gx + logo_sz + item_gap;
    let ay = tb_y + (tb_h - item_sz) / 2;
    for ai in 0..3 {
        let fill = if ai == 0 {
            mix_rgb(tb_bg, tb_ink, 0.24)
        } else {
            mix_rgb(tb_bg, tb_ink, 0.12)
        };
        let ir = sp(3, scale).max(1);
        fill_rounded_rect(surf, ax, ay, item_sz, item_sz, ir, fill);
        if ai == 0 {
            let ind_h = sp(2, scale).max(1);
            surf.fill_rect(
                ax + sp(2, scale),
                tb_y + tb_h - ind_h - t1,
                (item_sz - sp(4, scale)).max(3),
                ind_h,
                ind_col,
            );
        }
        ax += item_sz + item_gap;
    }

    let clk_w = sp(18, scale);
    let clk_h = sp(4, scale).max(2);
    fill_rounded_rect(
        surf,
        r.x + r.w - sp(8, scale) - clk_w,
        tb_y + (tb_h - clk_h) / 2,
        clk_w,
        clk_h,
        clk_h / 2,
        mix_rgb(tb_bg, tb_ink, 0.55),
    );

    // 6. Outer preview bezel border
    stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t1, tok.border_strong);
}

#[allow(clippy::too_many_arguments)]
fn draw_card_colors(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    thumbs: &mut HashMap<PathBuf, Option<IconPixmap>>,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let mut y = y_start;

    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Appearance & Preview"),
        i18n::tr("Theme mode, bar tint, and live desktop look"),
        fs,
        dry_run,
    );

    // Light | Dark | Custom segmented selector
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::t(MsgKey::Appearance),
        tok.muted,
        fs,
        dry_run,
    ) + sp(5, scale);

    let light_lbl = i18n::t(MsgKey::Light);
    let dark_lbl = i18n::t(MsgKey::Dark);
    let custom_lbl = i18n::t(MsgKey::Custom);
    let cm_idx = st.color_mode_index();
    let mode_items = [
        SegItem {
            label: light_lbl,
            hit: HitId::ColorMode(0),
            active: cm_idx == 0,
            dot: None,
        },
        SegItem {
            label: dark_lbl,
            hit: HitId::ColorMode(1),
            active: cm_idx == 1,
            dot: None,
        },
        SegItem {
            label: custom_lbl,
            hit: HitId::ColorMode(2),
            active: cm_idx == 2,
            dot: None,
        },
    ];
    let (_, mh) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &mode_items, fs, dry_run);
    y += mh + sp(8, scale);

    if st.custom_mode_open {
        let shell_items = [
            SegItem {
                label: light_lbl,
                hit: HitId::ShellMode(0),
                active: st.shell_mode == ThemeMode::Light,
                dot: None,
            },
            SegItem {
                label: dark_lbl,
                hit: HitId::ShellMode(1),
                active: st.shell_mode == ThemeMode::Dark,
                dot: None,
            },
        ];
        let apps_items = [
            SegItem {
                label: light_lbl,
                hit: HitId::AppsMode(0),
                active: st.apps_mode == ThemeMode::Light,
                dot: None,
            },
            SegItem {
                label: dark_lbl,
                hit: HitId::AppsMode(1),
                active: st.apps_mode == ThemeMode::Dark,
                dot: None,
            },
        ];

        let mut scratch = Vec::new();
        for (lbl, items) in [
            (i18n::tr("Choose your default shell mode"), &shell_items[..]),
            (i18n::tr("Choose your default app mode"), &apps_items[..]),
        ] {
            let lw = text.measure_width(lbl, 11.5, scale, FontRole::UiRegular);
            let (seg_w, _) = draw_segmented_pills(surf, text, &mut scratch, 0, 0, inner_w, items, fs, true);
            if lw + sp(10, scale) + seg_w <= inner_w {
                let seg_x = x + inner_w - seg_w;
                let (_, sh) = draw_segmented_pills(
                    surf,
                    text,
                    hits,
                    seg_x,
                    y,
                    seg_w,
                    items,
                    fs,
                    dry_run,
                );
                let (a, d, _) = text.line_metrics(11.5, scale, FontRole::UiRegular);
                if !dry_run && y + sh > 0 && y < fs.view_h {
                    surf.draw_text(
                        text,
                        x,
                        y + (sh + a - d) / 2,
                        seg_x - sp(6, scale),
                        lbl,
                        11.5,
                        scale,
                        FontRole::UiRegular,
                        tok.text,
                    );
                }
                y += sh + sp(6, scale);
            } else {
                y += draw_label_line(surf, text, x, y, inner_w, 11.5, FontRole::UiRegular, lbl, tok.text, fs, dry_run)
                    + sp(4, scale);
                let (_, sh) = draw_segmented_pills(surf, text, hits, x, y, inner_w, items, fs, dry_run);
                y += sh + sp(6, scale);
            }
        }
        y += sp(2, scale);
    }

    y += draw_toggle_row(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        i18n::tr("Accent colour on taskbar and title bars"),
        st.accent_on_bars(),
        HitId::AccentOnBars,
        fs,
        dry_run,
    ) + sp(4, scale);

    y += draw_divider(surf, x, y, inner_w, fs, dry_run);

    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Live desktop preview"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(5, scale);

    let prev_h = if st.custom_mode_open {
        (inner_w * 9 / 16).clamp(sp(112, scale), sp(148, scale))
    } else {
        (inner_w * 5 / 8).clamp(sp(144, scale), sp(192, scale))
    };
    if !dry_run {
        draw_live_desktop_preview(surf, st, thumbs, fs, x, y, inner_w, prev_h);
    }
    y += prev_h + sp(8, scale);

    // Compact live spec summary under preview
    let shell_lbl = if st.shell_mode == ThemeMode::Light {
        i18n::t(MsgKey::Light)
    } else {
        i18n::t(MsgKey::Dark)
    };
    let apps_lbl = if st.apps_mode == ThemeMode::Light {
        i18n::t(MsgKey::Light)
    } else {
        i18n::t(MsgKey::Dark)
    };
    let corner_lbl = i18n::tr(CORNER_SIZES[corner_size_index(st.frames_corner_radius)].1);
    let align_lbl = if st.taskbar_alignment == "left" {
        i18n::tr("Left")
    } else {
        i18n::tr("Centered")
    };
    let line1 = format!(
        "{}: {shell_lbl}  \u{b7}  {}: {apps_lbl}",
        i18n::tr("Shell"),
        i18n::tr("Apps"),
    );
    let line2 = format!(
        "{}: {corner_lbl}  \u{b7}  {}: {align_lbl}",
        i18n::tr("Corners"),
        i18n::tr("Taskbar"),
    );
    y += draw_label_line(surf, text, x, y, inner_w, 11.0, FontRole::UiRegular, &line1, tok.text, fs, dry_run)
        + sp(2, scale);
    y += draw_label_line(surf, text, x, y, inner_w, 10.5, FontRole::UiRegular, &line2, tok.muted, fs, dry_run);

    y - y_start
}

/// Palette grid geometry: the 32 hues sit in an even 8 x 4 block and the five neutrals (ending
/// with pure black) form one full-width row of wider chips under it, so nothing hangs alone.
/// Returns one rect per `PALETTE_SWATCHES` entry and the block height.
fn palette_swatch_rects(x: i32, y: i32, inner_w: i32, scale: f32) -> (Vec<Rect>, i32) {
    const COLS: i32 = 8;
    const HUES: usize = 32;
    let gap = sp(7, scale).max(1);
    let cell = ((inner_w - (COLS - 1) * gap) / COLS).clamp(sp(16, scale).max(4), sp(50, scale));
    let grid_w = COLS * cell + (COLS - 1) * gap;
    let mut rects = Vec::with_capacity(PALETTE_SWATCHES.len());
    for i in 0..HUES {
        let (c, r) = ((i as i32) % COLS, (i as i32) / COLS);
        rects.push(Rect::new(x + c * (cell + gap), y + r * (cell + gap), cell, cell));
    }
    let rows = (HUES as i32) / COLS;
    let ny = y + rows * (cell + gap) + sp(4, scale);
    let n = (PALETTE_SWATCHES.len() - HUES) as i32;
    let chip_h = (cell * 3 / 4).max(sp(14, scale).max(4));
    let chip_w = (grid_w - (n - 1) * gap) / n;
    for j in 0..n {
        // The last chip absorbs rounding so the neutral row ends flush with the hue block.
        let w = if j == n - 1 { grid_w - j * (chip_w + gap) } else { chip_w };
        rects.push(Rect::new(x + j * (chip_w + gap), ny, w, chip_h));
    }
    (rects, ny + chip_h - y)
}

/// Right primary card of the `Colors` tab: unified Fitts's-law color picker placing target
/// selector, live status readout, 37-swatch grid, and action pills in one tight zone.
#[allow(clippy::too_many_arguments)]
fn draw_card_color_swatches(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let mut y = y_start;

    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Color & Palette"),
        i18n::tr("Pick a target below, then click any swatch immediately beneath"),
        fs,
        dry_run,
    );

    // 1. Colour palette target segmented pill right at the top of the Swatches card
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Colour palette target"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(5, scale);

    let tgt_items = [
        SegItem {
            label: i18n::t(MsgKey::AccentColor),
            hit: HitId::PaletteTarget(PaletteTarget::Accent),
            active: st.palette_target == PaletteTarget::Accent,
            dot: Some(st.target_bar_color(PaletteTarget::Accent)),
        },
        SegItem {
            label: i18n::tr("Window frames"),
            hit: HitId::PaletteTarget(PaletteTarget::Frames),
            active: st.palette_target == PaletteTarget::Frames,
            dot: Some(st.target_bar_color(PaletteTarget::Frames)),
        },
        SegItem {
            label: i18n::tr("Taskbar"),
            hit: HitId::PaletteTarget(PaletteTarget::Taskbar),
            active: st.palette_target == PaletteTarget::Taskbar,
            dot: Some(st.target_bar_color(PaletteTarget::Taskbar)),
        },
    ];
    let (_, th) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &tgt_items, fs, dry_run);
    y += th + sp(4, scale);

    // 2. Compact status line (hovered swatch preview or current target hex) — ~24px bridge to swatches
    let cur_col = st.target_current_color();
    let hovered_hex = match fs.hover {
        Some(HitId::PaletteSwatch(i)) => PALETTE_SWATCHES.get(i).map(|h| (*h).to_string()),
        _ => None,
    };
    let (prefix, shown) = match (&hovered_hex, &cur_col) {
        (Some(h), _) => (i18n::tr("Preview"), Some(h.clone())),
        (None, Some(c)) => (i18n::tr("Current"), Some(c.clone())),
        (None, None) => (i18n::tr("Current"), None),
    };
    let follow_suffix = if hovered_hex.is_none()
        && ((st.palette_target == PaletteTarget::Frames && st.frames_follow_accent)
            || (st.palette_target == PaletteTarget::Taskbar
                && st.taskbar_accent_on
                && st.taskbar_accent_color.is_none()))
    {
        format!(" ({})", i18n::tr("Accent"))
    } else {
        String::new()
    };
    let readout = match &shown {
        Some(hex) => format!(
            "{prefix} {}: {}{follow_suffix}",
            st.palette_target.label().to_lowercase(),
            hex.to_uppercase()
        ),
        None => format!(
            "{prefix} {}: {}",
            st.palette_target.label().to_lowercase(),
            i18n::tr("Default").to_lowercase()
        ),
    };
    let row_h = sp(20, scale);
    let chip = sp(14, scale);
    if !dry_run && y + row_h > 0 && y < fs.view_h {
        let rgb = shown
            .as_deref()
            .and_then(theme::hex_to_rgb)
            .unwrap_or_else(|| st.target_bar_color(st.palette_target));
        let cy = y + (row_h - chip) / 2;
        let rad = ModernTokens::radius_px(4, chip, chip, scale);
        fill_rounded_rect(surf, x, cy, chip, chip, rad, rgb);
        stroke_rounded_rect(surf, x, cy, chip, chip, rad, sp(1, scale).max(1), tok.border_strong);
        let (a, d, _) = text.line_metrics(11.5, scale, FontRole::UiBold);
        let tx = x + chip + sp(8, scale);
        let el = text.elide_right(&readout, (x + inner_w - tx).max(12), 11.5, scale, FontRole::UiBold);
        surf.draw_text(text, tx, y + (row_h + a - d) / 2, x + inner_w, &el, 11.5, scale, FontRole::UiBold, tok.text);
    }
    y += row_h + sp(6, scale);

    // 3. Color Swatches (8x4 chromatic grid + full-width neutral/black row) immediately below
    let (rects, grid_h) = palette_swatch_rects(x, y, inner_w, scale);
    for (i, (hex, r)) in PALETTE_SWATCHES.iter().zip(rects).enumerate() {
        let is_cur = cur_col.as_deref().is_some_and(|c| c.eq_ignore_ascii_case(hex));
        let is_hov = fs.hover == Some(HitId::PaletteSwatch(i));
        let rgb = theme::hex_to_rgb(hex).unwrap_or((0, 0, 0));
        draw_color_swatch(surf, r, rgb, is_cur, is_hov, fs, dry_run);
        push_hit(hits, HitId::PaletteSwatch(i), r, fs.view_h, dry_run);
    }
    y += grid_h + sp(10, scale);

    // 4. Custom colour..., [Follow accent], Reset to default immediately below the swatches
    let btn_h = sp(28, scale);
    let bgap = sp(8, scale);
    type Action<'a> = (&'a str, HitId, bool, Option<(u8, u8, u8)>);
    let mut actions: Vec<Action<'_>> = vec![(
        i18n::tr("Custom colour..."),
        HitId::PaletteCustom,
        true,
        Some(st.target_bar_color(st.palette_target)),
    )];
    if st.palette_target != PaletteTarget::Accent {
        actions.push((i18n::tr("Follow accent"), HitId::PaletteFollow, st.can_follow_target(), None));
    }
    actions.push((i18n::t(MsgKey::Reset), HitId::PaletteReset, st.can_reset_target(), None));

    let mut bx = x;
    let mut by = y;
    for (lbl, hid, en, dot) in actions {
        let extra = if dot.is_some() { sp(16, scale) } else { 0 };
        let bw = (text.measure_width(lbl, 11.5, scale, FontRole::UiRegular) + sp(26, scale) + extra)
            .min(inner_w);
        if bx > x && bx + bw > x + inner_w {
            bx = x;
            by += btn_h + bgap;
        }
        let r = Rect::new(bx, by, bw, btn_h);
        draw_pill_button(
            surf,
            text,
            r,
            lbl,
            tok,
            scale,
            fs.hover == Some(hid),
            false,
            en,
            dot,
            0,
            fs.view_h,
            dry_run,
        );
        if en {
            push_hit(hits, hid, r, fs.view_h, dry_run);
        }
        bx += bw + bgap;
    }
    y = by + btn_h + sp(8, scale);

    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        10.5,
        FontRole::UiRegular,
        i18n::tr("Bottom row: neutral greys and pure black."),
        tok.muted,
        fs,
        dry_run,
    );

    y - y_start
}

/// One labelled control of the `Layout & Style` card: a muted caption over a segmented pill row.
/// Returns the height used, including the gap below.
#[allow(clippy::too_many_arguments)]
fn draw_labelled_segments(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<(HitId, Rect)>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    label: &str,
    items: &[SegItem<'_>],
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let mut y = y_start;
    y += draw_label_line(surf, text, x, y, inner_w, 11.5, FontRole::UiRegular, label, fs.tok.muted, fs, dry_run)
        + sp(6, scale);
    let (_, h) = draw_segmented_pills(surf, text, hits, x, y, inner_w, items, fs, dry_run);
    y += h + sp(12, scale);
    y - y_start
}

/// Card 1: four independent, live-applying controls. Each one shows its own config value and
/// writes only its own key, so any mix works (e.g. Centered + Sharp + Classic + Classic).
#[allow(clippy::too_many_arguments)]
fn draw_card_layout_style(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let mut y = y_start;
    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Shell Layout"),
        i18n::tr("Each choice applies at once and changes nothing else"),
        fs,
        dry_run,
    );

    // 1. Taskbar alignment
    let align_items: Vec<SegItem<'_>> = TASKBAR_ALIGNMENTS
        .iter()
        .enumerate()
        .map(|(i, (id, lbl))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::TaskbarAlign(i),
            active: st.taskbar_alignment == *id,
            dot: None,
        })
        .collect();
    y += draw_labelled_segments(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        i18n::tr("Taskbar alignment"),
        &align_items,
        fs,
        dry_run,
    );

    // 2. Corners
    let corner_idx = corner_size_index(st.frames_corner_radius);
    let corner_items: Vec<SegItem<'_>> = CORNER_SIZES
        .iter()
        .enumerate()
        .map(|(i, (_, lbl))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::CornerSize(i),
            active: i == corner_idx,
            dot: None,
        })
        .collect();
    y += draw_labelled_segments(surf, text, hits, x, y, inner_w, i18n::tr("Corners"), &corner_items, fs, dry_run);

    // 3. Shell UI style
    let style_items: Vec<SegItem<'_>> = SHELL_UI_STYLES
        .iter()
        .enumerate()
        .map(|(i, (style, lbl))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::UiStyle(i),
            active: st.ui_style == *style,
            dot: None,
        })
        .collect();
    y += draw_labelled_segments(surf, text, hits, x, y, inner_w, i18n::tr("Shell UI style"), &style_items, fs, dry_run);

    // 4. Start menu style
    let start_items: Vec<SegItem<'_>> = START_MENU_LAYOUTS
        .iter()
        .enumerate()
        .map(|(i, (id, lbl))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::StartLayout(i),
            active: st.startmenu_layout == *id,
            dot: None,
        })
        .collect();
    y += draw_labelled_segments(surf, text, hits, x, y, inner_w, i18n::tr("Start menu style"), &start_items, fs, dry_run);

    // No trailing gap below the last row.
    y - y_start - sp(12, fs.scale)
}

#[allow(clippy::too_many_arguments)]
fn draw_card_shell_style(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let mut y = y_start;

    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Window Frames & Taskbar"),
        i18n::tr("Title bar buttons, window motion, and the taskbar's own look"),
        fs,
        dry_run,
    );

    // Taskbar look: Classic | Modern (bar surface only; alignment lives in Layout & Style)
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Taskbar look"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(6, scale);
    let tb_style_items = [
        SegItem {
            label: i18n::tr("Classic"),
            hit: HitId::TaskbarStyle(0),
            active: st.taskbar_style == "classic",
            dot: None,
        },
        SegItem {
            label: i18n::tr("Modern"),
            hit: HitId::TaskbarStyle(1),
            active: st.taskbar_style == "modern",
            dot: None,
        },
    ];
    let (_, h1) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &tb_style_items, fs, dry_run);
    y += h1 + sp(12, scale);

    let btn_h = sp(28, scale);
    let bgap = sp(8, scale);

    y += draw_toggle_row(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        i18n::tr("Window buttons on left"),
        st.frames_button_side == "left",
        HitId::ButtonsLeft,
        fs,
        dry_run,
    ) + sp(6, scale);

    // Window button style: Classic | Modern Pills | Color Dots
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Window button style"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(6, scale);
    let mut px = x;
    let mut py = y;
    for (idx, (sid, lbl)) in BUTTON_STYLES.iter().enumerate() {
        let lbl = i18n::tr(lbl);
        let bw = (text.measure_width(lbl, 11.5, scale, FontRole::UiBold) + sp(26, scale)).min(inner_w);
        if px > x && px + bw > x + inner_w {
            px = x;
            py += btn_h + bgap;
        }
        let r = Rect::new(px, py, bw, btn_h);
        draw_pill_button(
            surf,
            text,
            r,
            lbl,
            tok,
            scale,
            fs.hover == Some(HitId::ButtonStyle(idx)),
            st.frames_button_style == *sid,
            true,
            None,
            0,
            fs.view_h,
            dry_run,
        );
        push_hit(hits, HitId::ButtonStyle(idx), r, fs.view_h, dry_run);
        px += bw + bgap;
    }
    y = py + btn_h + sp(10, scale);

    // Window physics: Instant (Off) | Crisp Springs | Elastic
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Window physics"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(6, scale);
    let mut px = x;
    let mut py = y;
    for (idx, (pid, lbl)) in WINDOW_PHYSICS_MODES.iter().enumerate() {
        let lbl = i18n::tr(lbl);
        let bw = (text.measure_width(lbl, 11.5, scale, FontRole::UiBold) + sp(26, scale)).min(inner_w);
        if px > x && px + bw > x + inner_w {
            px = x;
            py += btn_h + bgap;
        }
        let r = Rect::new(px, py, bw, btn_h);
        draw_pill_button(
            surf,
            text,
            r,
            lbl,
            tok,
            scale,
            fs.hover == Some(HitId::WindowPhysics(idx)),
            st.frames_window_physics == *pid,
            true,
            None,
            0,
            fs.view_h,
            dry_run,
        );
        push_hit(hits, HitId::WindowPhysics(idx), r, fs.view_h, dry_run);
        px += bw + bgap;
    }
    y = py + btn_h + sp(10, scale);

    // Pill button: More color settings
    let mcs_lbl = i18n::tr("More color settings");
    let mcs_w = (text.measure_width(mcs_lbl, 11.5, scale, FontRole::UiRegular) + sp(28, scale)).min(inner_w);
    let mcs_r = Rect::new(x, y, mcs_w, btn_h);
    draw_pill_button(
        surf,
        text,
        mcs_r,
        mcs_lbl,
        tok,
        scale,
        fs.hover == Some(HitId::MoreColorSettings),
        false,
        true,
        None,
        0,
        fs.view_h,
        dry_run,
    );
    push_hit(hits, HitId::MoreColorSettings, mcs_r, fs.view_h, dry_run);
    y += btn_h;

    y - y_start
}

#[allow(clippy::too_many_arguments)]
fn draw_card_desktop_icons(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let mut y = y_start;

    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Icons & Folders"),
        i18n::tr("Folder artwork, icon sizing, and grid behaviour"),
        fs,
        dry_run,
    );

    // Icon & folder style full-pill segmented toggle: Classic | Esports
    let folder_items: Vec<SegItem<'_>> = FOLDER_STYLES
        .iter()
        .enumerate()
        .map(|(idx, (k, lbl))| SegItem {
            label: i18n::tr(lbl),
            hit: HitId::FolderStyle(idx),
            active: st.folder_style == *k,
            dot: None,
        })
        .collect();
    y += draw_labelled_segments(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        i18n::tr("Icon & folder style"),
        &folder_items,
        fs,
        dry_run,
    );

    // Icon size dropdown
    let combo_h = sp(30, scale);
    let sz_w = sp(200, scale).min(inner_w);
    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Icon size"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(5, scale);

    let sz_r = Rect::new(x, y, sz_w, combo_h);
    let sz_lbl = ICON_SIZES
        .iter()
        .find(|(px, _)| *px == st.icon_size)
        .map(|(_, l)| i18n::tr(l).to_string())
        .unwrap_or_else(|| format!("{} px", st.icon_size));
    draw_modern_combo(
        surf,
        text,
        sz_r,
        &sz_lbl,
        fs,
        fs.hover == Some(HitId::Dropdown(DropdownKind::IconSize)),
        fs.open_dd.is_some_and(|d| d.kind == DropdownKind::IconSize),
        dry_run,
    );
    push_hit(hits, HitId::Dropdown(DropdownKind::IconSize), sz_r, fs.view_h, dry_run);
    y += combo_h + sp(12, scale);

    // Modern pill toggle switches
    let toggles = [
        (i18n::tr("Show desktop icons"), st.show_icons, HitId::ShowIcons),
        (i18n::tr("Auto arrange"), st.auto_arrange, HitId::AutoArrange),
        (i18n::tr("Align to grid"), st.align_to_grid, HitId::AlignGrid),
    ];
    let last = toggles.len() - 1;
    for (i, (lbl, on, hid)) in toggles.into_iter().enumerate() {
        y += draw_toggle_row(surf, text, hits, x, y, inner_w, lbl, on, hid, fs, dry_run);
        if i < last {
            y += sp(2, scale);
        }
    }

    y - y_start
}

/// Wrapped row of plain pill buttons; returns the height used.
#[allow(clippy::too_many_arguments)]
fn draw_pill_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<(HitId, Rect)>,
    x: i32,
    y: i32,
    inner_w: i32,
    items: &[(&str, HitId)],
    fs: &FrameStyle<'_>,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let btn_h = sp(28, scale);
    let bgap = sp(8, scale);
    let mut bx = x;
    let mut by = y;
    for &(lbl, hid) in items {
        let bw = (text.measure_width(lbl, 11.5, scale, FontRole::UiRegular) + sp(26, scale)).min(inner_w);
        if bx > x && bx + bw > x + inner_w {
            bx = x;
            by += btn_h + bgap;
        }
        let r = Rect::new(bx, by, bw, btn_h);
        draw_pill_button(
            surf,
            text,
            r,
            lbl,
            fs.tok,
            scale,
            fs.hover == Some(hid),
            false,
            true,
            None,
            0,
            fs.view_h,
            dry_run,
        );
        push_hit(hits, hid, r, fs.view_h, dry_run);
        bx += bw + bgap;
    }
    by + btn_h - y
}

/// Right half of the `Desktop & Icons` tab: the system icon picker and related pages.
#[allow(clippy::too_many_arguments)]
fn draw_card_desktop_links(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let mut y = y_start;

    y += draw_card_header(
        surf,
        text,
        x,
        y,
        inner_w,
        i18n::tr("Desktop System Icons"),
        i18n::tr("Choose which system icons sit on the desktop"),
        fs,
        dry_run,
    );

    let mut shown_sys = Vec::new();
    if st.special_pc { shown_sys.push(i18n::tr("My PC")); }
    if st.special_home { shown_sys.push(i18n::tr("User's Files")); }
    if st.special_trash { shown_sys.push(i18n::tr("Recycle Bin")); }
    if st.special_network { shown_sys.push(i18n::t(MsgKey::Network)); }
    if st.special_control_panel { shown_sys.push(i18n::tr("Control Panel")); }
    let active_hdr = i18n::tr("Active");
    let sys_summary = if shown_sys.is_empty() {
        format!("{active_hdr}: {}", i18n::tr("None"))
    } else {
        format!("{active_hdr}: {}", shown_sys.join(" \u{b7} "))
    };
    y += draw_wrapped_lines(
        surf,
        text,
        x,
        y,
        inner_w,
        11.0,
        &sys_summary,
        tok.text,
        fs,
        dry_run,
    ) + sp(4, scale);

    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.0,
        FontRole::UiRegular,
        i18n::tr("Computer, user files, Recycle Bin, Network, and Control Panel."),
        tok.muted,
        fs,
        dry_run,
    ) + sp(10, scale);
    y += draw_pill_row(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        &[(i18n::tr("Desktop icon settings"), HitId::DesktopIconSettings)],
        fs,
        dry_run,
    );
    y += sp(8, scale);
    y += draw_divider(surf, x, y, inner_w, fs, dry_run);

    y += draw_label_line(
        surf,
        text,
        x,
        y,
        inner_w,
        11.5,
        FontRole::UiRegular,
        i18n::tr("Related pages"),
        tok.muted,
        fs,
        dry_run,
    ) + sp(6, scale);
    y += draw_pill_row(
        surf,
        text,
        hits,
        x,
        y,
        inner_w,
        &[
            (i18n::tr("NFUA Studio"), HitId::FooterLink(0)),
            (i18n::tr("Start button & wheel"), HitId::FooterLink(1)),
            (i18n::tr("Lock screen background"), HitId::FooterLink(2)),
        ],
        fs,
        dry_run,
    );

    y - y_start
}

// ---------------------------------------------------------------------------
// Curated 1-Click Themes Gallery Card & Miniature Live Preview
// ---------------------------------------------------------------------------

#[derive(Clone, Copy)]
enum MiniWpKind {
    Live,
    Static,
    Solid,
}

#[derive(Clone, Copy)]
struct ThemeCardSpec<'a> {
    id: &'a str,
    name: &'a str,
    tagline: &'a str,
    category: ThemeCategory,
    dark_mode: bool,
    frame_tint_hex: Option<&'a str>,
    taskbar_tint_hex: Option<&'a str>,
    text_fg: (u8, u8, u8),
    muted_fg: (u8, u8, u8),
    accent_on_bars: bool,
    rounded_corners: bool,
    preview_swatches: [(u8, u8, u8); 4],
    wp_kind: MiniWpKind,
    is_custom: bool,
    preset_badge: Option<&'static str>,
}

impl<'a> ThemeCardSpec<'a> {
    fn from_preset(p: &'a ThemePreset) -> Self {
        let wp_kind = match p.wallpaper_hint {
            WallpaperPresetHint::LiveScene { .. } => MiniWpKind::Live,
            WallpaperPresetHint::StaticAsset(_) => MiniWpKind::Static,
            WallpaperPresetHint::SolidColor(_) => MiniWpKind::Solid,
        };
        Self {
            id: p.id,
            name: p.name,
            tagline: p.tagline,
            category: p.category,
            dark_mode: p.dark_mode,
            frame_tint_hex: p.frame_tint_hex,
            taskbar_tint_hex: p.taskbar_tint_hex,
            text_fg: p.text_fg,
            muted_fg: p.muted_fg,
            accent_on_bars: p.accent_on_bars,
            rounded_corners: p.rounded_corners,
            preview_swatches: p.preview_swatches,
            wp_kind,
            is_custom: false,
            preset_badge: Some(theme_badge_label(p)),
        }
    }

    fn from_custom(c: &'a CustomTheme) -> Self {
        let wp_kind = match c.wallpaper_mode.as_str() {
            "live" => MiniWpKind::Live,
            "color" => MiniWpKind::Solid,
            _ => MiniWpKind::Static,
        };
        Self {
            id: &c.id,
            name: &c.name,
            tagline: &c.tagline,
            category: c.category,
            dark_mode: c.dark_mode,
            frame_tint_hex: c.frame_tint_hex.as_deref(),
            taskbar_tint_hex: c.taskbar_tint_hex.as_deref(),
            text_fg: c.text_fg,
            muted_fg: c.muted_fg,
            accent_on_bars: c.accent_on_bars,
            rounded_corners: c.rounded_corners,
            preview_swatches: c.preview_swatches,
            wp_kind,
            is_custom: true,
            preset_badge: None,
        }
    }
}

/// Render a miniature live-styled desktop preview for any theme spec using
/// `preview_swatches`, frame/taskbar tints, corner style, and the strict 90° 3×3
/// NFUA Start mark.
#[allow(clippy::too_many_arguments)]
fn draw_theme_mini_preview_spec(
    surf: &mut ShmSurface,
    spec: &ThemeCardSpec<'_>,
    r: Rect,
    is_active: bool,
    scale: f32,
    tok: &ModernTokens,
) {
    if r.w < 16 || r.h < 12 {
        return;
    }
    let t1 = sp(1, scale).max(1);
    let sw_bg = spec.preview_swatches[0];
    let sw_surface = spec.preview_swatches[1];
    let sw_card = spec.preview_swatches[2];
    let sw_accent = spec.preview_swatches[3];
    let sw_text = spec.text_fg;
    let sw_muted = spec.muted_fg;
    let frame_bg = spec
        .frame_tint_hex
        .and_then(theme::hex_to_rgb)
        .unwrap_or(sw_surface);
    let tb_bg = spec
        .taskbar_tint_hex
        .and_then(theme::hex_to_rgb)
        .unwrap_or_else(|| mix_rgb(sw_surface, (0, 0, 0), if spec.dark_mode { 0.22 } else { 0.05 }));

    let prev_rad = if spec.rounded_corners {
        ModernTokens::radius_px(6, r.w, r.h, scale)
    } else {
        0
    };
    let win_rad = if spec.rounded_corners {
        sp(4, scale).min(r.h / 6).max(2)
    } else {
        0
    };

    // 1. Wallpaper backdrop + scene atmospheric highlight
    fill_rounded_rect(surf, r.x, r.y, r.w, r.h, prev_rad, sw_bg);
    match spec.wp_kind {
        MiniWpKind::Live => {
            let gw = (r.w - sp(8, scale)).max(6);
            let gh = (r.h * 38 / 100).clamp(6, (r.h / 2).max(6));
            let gr = prev_rad.min(gh / 2);
            fill_rounded_rect(
                surf,
                r.x + sp(4, scale),
                r.y + sp(4, scale),
                gw,
                gh,
                gr,
                mix_rgb(sw_bg, sw_accent, 0.34),
            );
            let gw2 = (r.w * 58 / 100).max(4);
            let gh2 = (gh * 55 / 100).max(4);
            fill_rounded_rect(
                surf,
                r.x + sp(6, scale),
                r.y + sp(6, scale),
                gw2,
                gh2,
                prev_rad.min(gh2 / 2),
                mix_rgb(sw_bg, sw_accent, 0.54),
            );
            let dot = sp(2, scale).max(1);
            surf.fill_rect(r.x + sp(9, scale), r.y + sp(8, scale), dot, dot, sw_accent);
            surf.fill_rect(
                r.x + r.w - sp(12, scale),
                r.y + sp(11, scale),
                dot,
                dot,
                mix_rgb(sw_accent, (255, 255, 255), 0.45),
            );
        }
        MiniWpKind::Static => {
            let rw = (r.w * 64 / 100).max(6);
            let rh = (r.h * 44 / 100).max(6);
            fill_rounded_rect(
                surf,
                r.x + sp(4, scale),
                r.y + sp(4, scale),
                rw,
                rh,
                win_rad.min(rh / 2),
                mix_rgb(sw_bg, sw_accent, 0.30),
            );
        }
        MiniWpKind::Solid => {
            let rw = (r.w - sp(8, scale)).max(4);
            let rh = (r.h * 35 / 100).max(4);
            fill_rounded_rect(
                surf,
                r.x + sp(4, scale),
                r.y + sp(4, scale),
                rw,
                rh,
                win_rad.min(rh / 2),
                mix_rgb(sw_bg, sw_text, if spec.dark_mode { 0.05 } else { 0.03 }),
            );
        }
    }

    // 2. Bottom taskbar with strict 90deg sharp 3x3 NFUA Start logo + accent pill tile
    let tb_h = (r.h * 23 / 100).clamp(sp(11, scale), sp(15, scale)).min(r.h / 2);
    let work_h = (r.h - tb_h).max(10);
    let tb_y = r.y + r.h - tb_h;
    fill_rounded_rect(surf, r.x, tb_y, r.w, tb_h, prev_rad, tb_bg);
    if prev_rad > 0 {
        surf.fill_rect(r.x, tb_y, r.w, prev_rad.min(tb_h / 2), tb_bg);
    }
    surf.fill_rect(r.x, tb_y, r.w, t1, mix_rgb(tb_bg, sw_text, 0.16));

    let sq = ((tb_h - sp(4, scale)).max(5) / 4).clamp(1, sp(2, scale).max(2));
    let sq_gap = if sq >= 3 { sp(1, scale).max(1) } else { 1 };
    let logo_sz = sq * 3 + sq_gap * 2;
    let tile_sz = (logo_sz + sp(1, scale)).min((tb_h - sp(3, scale)).max(logo_sz));
    let item_gap = sp(4, scale);
    let group_w = logo_sz + item_gap + 2 * tile_sz + item_gap;
    let gx = r.x + ((r.w - group_w) / 2).max(sp(4, scale));
    let ly = tb_y + (tb_h - logo_sz) / 2;

    if theme::contrast_ratio_rgb(NFUA_LOGO_BLUE, tb_bg) < 2.2 {
        let pad = sp(1, scale).max(1);
        surf.fill_rect(
            gx - pad,
            ly - pad,
            logo_sz + pad * 2,
            logo_sz + pad * 2,
            (0x0c, 0x10, 0x18),
        );
    }
    // Iron Rule #1: strict 90deg sharp corners (`fill_rect`) for every 3x3 NFUA logo.
    for row in 0..3 {
        for col_i in 0..3 {
            let c = if row == 1 && col_i == 1 {
                NFUA_LOGO_YELLOW
            } else {
                NFUA_LOGO_BLUE
            };
            surf.fill_rect(
                gx + col_i * (sq + sq_gap),
                ly + row * (sq + sq_gap),
                sq,
                sq,
                c,
            );
        }
    }

    let tb_ink = theme::contrast_ink(tb_bg);
    let mut ax = gx + logo_sz + item_gap;
    let ay = tb_y + (tb_h - tile_sz) / 2;
    let tile_r = if spec.rounded_corners { sp(2, scale).max(1) } else { 0 };
    for ai in 0..2 {
        if ax + tile_sz > r.x + r.w - sp(4, scale) {
            break;
        }
        let tile_col = mix_rgb(tb_bg, tb_ink, if ai == 0 { 0.22 } else { 0.11 });
        fill_rounded_rect(surf, ax, ay, tile_sz, tile_sz, tile_r, tile_col);
        if ai == 0 {
            let ind_h = sp(2, scale).max(1);
            let ind_w = (tile_sz - sp(2, scale)).max(3);
            let ind_col = if spec.accent_on_bars { tb_ink } else { sw_accent };
            surf.fill_rect(
                ax + (tile_sz - ind_w) / 2,
                tb_y + tb_h - ind_h - t1,
                ind_w,
                ind_h,
                ind_col,
            );
        }
        ax += tile_sz + item_gap;
    }

    let clk_w = sp(10, scale);
    let clk_h = sp(3, scale).max(2);
    if r.w > group_w + clk_w + sp(14, scale) {
        fill_rounded_rect(
            surf,
            r.x + r.w - sp(5, scale) - clk_w,
            tb_y + (tb_h - clk_h) / 2,
            clk_w,
            clk_h,
            if spec.rounded_corners { clk_h / 2 } else { 0 },
            mix_rgb(tb_bg, tb_ink, 0.48),
        );
    }

    // 3. Background secondary window for depth
    let bw_x = r.x + (r.w * 10 / 100).max(sp(4, scale));
    let bw_y = r.y + sp(4, scale);
    let bw_w = (r.w * 54 / 100).max(18);
    let bw_h = (work_h * 58 / 100).max(12);
    let bw_col = mix_rgb(sw_surface, sw_bg, 0.22);
    fill_rounded_rect(surf, bw_x, bw_y, bw_w, bw_h, win_rad, bw_col);
    stroke_rounded_rect(
        surf,
        bw_x,
        bw_y,
        bw_w,
        bw_h,
        win_rad,
        t1,
        mix_rgb(sw_surface, sw_text, 0.20),
    );

    // 4. Foreground miniature window frame + card + accent CTA pill
    let wx = r.x + (r.w * 20 / 100).max(sp(8, scale));
    let wy = r.y + sp(7, scale);
    let ww = (r.w - (wx - r.x) - sp(6, scale)).max(22);
    let wh = (work_h - sp(10, scale)).max(14);
    fill_rounded_rect(surf, wx, wy, ww, wh, win_rad, sw_surface);

    let title_h = sp(8, scale).min(wh / 2).max(5);
    let title_col = if spec.accent_on_bars { sw_accent } else { frame_bg };
    let title_ink = theme::contrast_ink(title_col);
    if win_rad > 0 {
        fill_rounded_rect(surf, wx, wy, ww, title_h, win_rad, title_col);
        let sq_h = win_rad.min(title_h / 2);
        surf.fill_rect(wx, wy + title_h - sq_h, ww, sq_h, title_col);
    } else {
        surf.fill_rect(wx, wy, ww, title_h, title_col);
    }

    let tbar_line_h = sp(2, scale).max(1);
    let tbar_line_w = (ww * 34 / 100).clamp(6, sp(28, scale));
    fill_rounded_rect(
        surf,
        wx + sp(5, scale),
        wy + (title_h - tbar_line_h) / 2,
        tbar_line_w,
        tbar_line_h,
        if spec.rounded_corners { tbar_line_h / 2 } else { 0 },
        mix_rgb(title_col, title_ink, 0.65),
    );

    let btn_sz = sp(3, scale).max(2);
    let btn_gap = sp(2, scale).max(1);
    let btn_r = if spec.rounded_corners { btn_sz / 2 } else { 0 };
    let bx0 = wx + ww - sp(4, scale) - (btn_sz * 3 + btn_gap * 2);
    let by0 = wy + (title_h - btn_sz) / 2;
    for bi in 0..3 {
        let col = if bi == 2 {
            (0xe8, 0x3b, 0x48)
        } else {
            mix_rgb(title_col, title_ink, 0.55)
        };
        fill_rounded_rect(surf, bx0 + bi * (btn_sz + btn_gap), by0, btn_sz, btn_sz, btn_r, col);
    }

    // Inner card inside foreground window
    let body_y = wy + title_h + sp(3, scale);
    let body_h = (wh - title_h - sp(6, scale)).max(6);
    let cx = wx + sp(4, scale);
    let cw = (ww - sp(8, scale)).max(10);
    let card_r = (win_rad / 2).max(0);
    fill_rounded_rect(surf, cx, body_y, cw, body_h, card_r, sw_card);
    if cw > sp(12, scale) && body_h > sp(10, scale) {
        let sk_x = cx + sp(4, scale);
        let sk_w = (cw - sp(8, scale)).max(6);
        let lh = sp(2, scale).max(1);
        fill_rounded_rect(surf, sk_x, body_y + sp(3, scale), (sk_w * 58 / 100).max(5), lh, 1, sw_text);
        if body_h > sp(15, scale) {
            fill_rounded_rect(surf, sk_x, body_y + sp(7, scale), (sk_w * 84 / 100).max(6), lh, 1, sw_muted);
        }
        let ph = sp(5, scale).max(3);
        let pw = (sk_w * 42 / 100).clamp(sp(10, scale), sp(24, scale));
        let py = body_y + body_h - ph - sp(3, scale);
        if py > body_y + sp(8, scale) {
            fill_rounded_rect(
                surf,
                sk_x,
                py,
                pw,
                ph,
                if spec.rounded_corners { ph / 2 } else { 0 },
                sw_accent,
            );
        }
    }
    let win_bdr = if spec.accent_on_bars {
        sw_accent
    } else {
        mix_rgb(sw_surface, sw_text, 0.28)
    };
    stroke_rounded_rect(surf, wx, wy, ww, wh, win_rad, t1, win_bdr);

    // 5. Outer preview bezel border
    let bezel = if is_active {
        mix_rgb(tok.accent, sw_accent, 0.35)
    } else {
        tok.border_strong
    };
    stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, prev_rad, t1, bezel);
}

#[allow(clippy::too_many_arguments)]
fn draw_small_badge_pill(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    x: i32,
    y: i32,
    h: i32,
    label: &str,
    bg: (u8, u8, u8),
    bdr: Option<(u8, u8, u8)>,
    fg: (u8, u8, u8),
    role: FontRole,
    scale: f32,
    view_h: i32,
    dry_run: bool,
) -> i32 {
    let tw = text.measure_width(label, 9.5, scale, role);
    let w = tw + sp(12, scale);
    if !dry_run && y + h > 0 && y < view_h {
        let rad = ModernTokens::radius_px(999, w, h, scale);
        fill_rounded_rect(surf, x, y, w, h, rad, bg);
        if let Some(bc) = bdr {
            stroke_rounded_rect(surf, x, y, w, h, rad, sp(1, scale).max(1), bc);
        }
        let (asc, desc, _) = text.line_metrics(9.5, scale, role);
        surf.draw_text(
            text,
            x + sp(6, scale),
            y + (h + asc - desc) / 2,
            x + w - sp(4, scale),
            label,
            9.5,
            scale,
            role,
            fg,
        );
    }
    w
}

/// Draw a built-in or user custom theme card and register its non-overlapping hit rects
/// (custom cards place a dedicated `×` delete button at the top-right; built-in 10 never do).
#[allow(clippy::too_many_arguments)]
fn draw_theme_card_spec(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    spec: &ThemeCardSpec<'_>,
    card_hit: HitId,
    delete_hit: Option<HitId>,
    r: Rect,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    dry_run: bool,
) {
    let scale = fs.scale;
    let tok = fs.tok;
    let pad = sp(8, scale);
    let del_sz = sp(19, scale);
    let del_gap = sp(4, scale);
    let del_rect = delete_hit.map(|_| {
        Rect::new(
            (r.x + r.w - pad - del_sz).max(r.x + pad),
            r.y + pad,
            del_sz,
            del_sz,
        )
    });

    // Keep card hit rect strictly disjoint from the delete button rect so hits never overlap.
    let card_hit_r = if let Some(dr) = del_rect {
        Rect::new(r.x, r.y, (dr.x - r.x - del_gap).max(1), r.h)
    } else {
        r
    };
    push_hit(hits, card_hit, card_hit_r, fs.view_h, dry_run);
    if let (Some(dh), Some(dr)) = (delete_hit, del_rect) {
        push_hit(hits, dh, dr, fs.view_h, dry_run);
    }

    if dry_run || r.y + r.h <= 0 || r.y >= fs.view_h || r.w <= 8 || r.h <= 8 {
        return;
    }

    let t1 = sp(1, scale).max(1);
    let t2 = sp(2, scale).max(2);
    let is_active = st
        .active_theme_id
        .as_deref()
        .is_some_and(|id| id.eq_ignore_ascii_case(spec.id));
    let is_hov = fs.hover == Some(card_hit);
    let del_hov = delete_hit.is_some_and(|dh| fs.hover == Some(dh));

    let rad = ModernTokens::radius_px(tok.r_tile, r.w, r.h, scale);
    let bg = if is_active {
        mix_rgb(tok.card2, tok.accent, if tok.is_light { 0.11 } else { 0.17 })
    } else if is_hov || del_hov {
        tok.hover
    } else {
        tok.card2
    };
    let bdr = if is_active {
        tok.accent
    } else if is_hov || del_hov {
        tok.border_strong
    } else {
        tok.border
    };
    let bw = if is_active { t2 } else { t1 };
    fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bg);
    stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bw, bdr);

    let prev_h = (r.h - pad * 2).max(sp(24, scale));
    let prev_w = (prev_h * 16 / 9)
        .clamp(sp(68, scale), sp(114, scale))
        .min((r.w * 36 / 100).max(sp(32, scale)));
    let prev_r = Rect::new(r.x + pad, r.y + (r.h - prev_h) / 2, prev_w, prev_h);
    draw_theme_mini_preview_spec(surf, spec, prev_r, is_active, scale, tok);

    let tx = prev_r.x + prev_r.w + sp(10, scale);
    let right_edge = r.x + r.w - pad;
    let tw = right_edge - tx;
    if tw < sp(36, scale) {
        return;
    }

    let badge_h = sp(17, scale);
    let row_y = r.y + pad;
    let (_, _, name_lh) = text.line_metrics(12.5, scale, FontRole::UiBold);
    let row_h = name_lh.max(badge_h);
    let badge_y = row_y + (row_h - badge_h) / 2;

    let mut badges_left = if let Some(dr) = del_rect {
        let dr_rad = ModernTokens::radius_px(999, dr.w, dr.h, scale);
        let (dbg, dbdr, dfg) = if del_hov {
            (tok.danger, tok.danger, (255, 255, 255))
        } else {
            (mix_rgb(bg, tok.card, 0.55), tok.border, tok.muted)
        };
        fill_rounded_rect(surf, dr.x, dr.y, dr.w, dr.h, dr_rad, dbg);
        stroke_rounded_rect(surf, dr.x, dr.y, dr.w, dr.h, dr_rad, t1, dbdr);
        let (da, dd, _) = text.line_metrics(11.5, scale, FontRole::UiBold);
        let xw = text.measure_width("\u{d7}", 11.5, scale, FontRole::UiBold);
        surf.draw_text(
            text,
            dr.x + (dr.w - xw) / 2,
            dr.y + (dr.h + da - dd) / 2,
            dr.x + dr.w,
            "\u{d7}",
            11.5,
            scale,
            FontRole::UiBold,
            dfg,
        );
        dr.x - sp(5, scale)
    } else {
        right_edge
    };

        let name_shown: Cow<'_, str> = if spec.is_custom {
            Cow::Borrowed(spec.name)
        } else {
            i18n::tr_dyn(spec.name)
        };
        let tagline_shown: Cow<'_, str> = if spec.is_custom {
            Cow::Borrowed(spec.tagline)
        } else {
            i18n::tr_dyn(spec.tagline)
        };
    if is_active {
        let active_lbl = i18n::tr("Active");
        let active_w = text.measure_width(active_lbl, 9.5, scale, FontRole::UiBold) + sp(12, scale);
        let ax = badges_left - active_w;
        if ax > tx + sp(40, scale) {
            draw_small_badge_pill(
                surf,
                text,
                ax,
                badge_y,
                badge_h,
                active_lbl,
                tok.accent,
                None,
                tok.accent_ink,
                FontRole::UiBold,
                scale,
                fs.view_h,
                false,
            );
            badges_left = ax - sp(5, scale);
        }
    }

    let mood_lbl = if spec.is_custom {
        i18n::t(MsgKey::Custom)
    } else if spec.dark_mode && spec.rounded_corners && !matches!(spec.category, ThemeCategory::PastelSoft) {
        i18n::t(MsgKey::Dark)
    } else {
        spec.preset_badge.unwrap_or_else(|| i18n::t(MsgKey::Custom))
    };
    let mood_w = text.measure_width(mood_lbl, 9.5, scale, FontRole::UiRegular) + sp(12, scale);
    let mx = badges_left - mood_w;
    if mx > tx + sp(46, scale) {
        let mood_bg = mix_rgb(bg, tok.card, 0.50);
        let mood_bdr = if is_active {
            mix_rgb(tok.border, tok.accent, 0.35)
        } else {
            tok.border
        };
        draw_small_badge_pill(
            surf,
            text,
            mx,
            badge_y,
            badge_h,
            mood_lbl,
            mood_bg,
            Some(mood_bdr),
            tok.muted,
            FontRole::UiRegular,
            scale,
            fs.view_h,
            false,
        );
        badges_left = mx - sp(6, scale);
    }

    let name_max_w = (badges_left - tx).max(sp(24, scale));
    let (name_asc, name_desc, _) = text.line_metrics(12.5, scale, FontRole::UiBold);
    let el_name = text.elide_right(&name_shown, name_max_w, 12.5, scale, FontRole::UiBold);
    surf.draw_text(
        text,
        tx,
        row_y + (row_h + name_asc - name_desc) / 2,
        tx + name_max_w,
        &el_name,
        12.5,
        scale,
        FontRole::UiBold,
        tok.text,
    );

    // Wrapped tagline strictly budgeted so text never touches the card's bottom border.
    let tag_y = row_y + row_h + sp(3, scale);
    let max_tag_bot = r.y + r.h - pad + sp(1, scale);
    let (tag_asc, _, tag_lh) = text.line_metrics(10.5, scale, FontRole::UiRegular);
    let max_lines = ((max_tag_bot - tag_y) / tag_lh.max(1)).clamp(0, 2) as usize;
    if max_lines > 0 {
        let mut lines: Vec<String> = Vec::new();
        let mut cur = String::new();
        for word in tagline_shown.split_whitespace() {
            let cand = if cur.is_empty() {
                word.to_string()
            } else {
                format!("{cur} {word}")
            };
            if cur.is_empty() || text.measure_width(&cand, 10.5, scale, FontRole::UiRegular) <= tw {
                cur = cand;
            } else {
                lines.push(std::mem::replace(&mut cur, word.to_string()));
            }
        }
        if !cur.is_empty() {
            lines.push(cur);
        }
        if lines.len() > max_lines {
            let keep_head = max_lines - 1;
            let rest = lines.split_off(keep_head).join(" ");
            lines.push(text.elide_right(&rest, tw, 10.5, scale, FontRole::UiRegular));
        }
        for (li, line) in lines.iter().enumerate() {
            let ly = tag_y + (li as i32) * tag_lh;
            if ly + tag_lh > 0 && ly < fs.view_h {
                let el = text.elide_right(line, tw, 10.5, scale, FontRole::UiRegular);
                surf.draw_text(
                    text,
                    tx,
                    ly + tag_asc,
                    right_edge,
                    &el,
                    10.5,
                    scale,
                    FontRole::UiRegular,
                    tok.muted,
                );
            }
        }
    }
}

/// Draw the compact Themes action bar (`Save Current`, `+ Create Theme`, `Import .nfua-theme.json`,
/// and right-aligned `Community Themes ↗`) and return the total height consumed.
#[allow(clippy::too_many_arguments)]
fn draw_themes_action_bar(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y: i32,
    inner_w: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let tok = fs.tok;
    let btn_h = sp(26, scale);
    let gap = sp(6, scale);

    let save_cur_lbl = i18n::tr("Save Current");
    let create_lbl = i18n::tr("+ Create Theme");
    let import_lbl = i18n::tr("Import Theme");
    let left_actions = [
        (save_cur_lbl, HitId::ThemesSaveCurrent, false),
        (create_lbl, HitId::ThemesCreateOpen, true),
        (import_lbl, HitId::ThemesImport, false),
    ];
    let right_lbl = format!("{} \u{2197}", i18n::tr("Community Themes"));

    let left_widths: [i32; 3] = [
        (text.measure_width(left_actions[0].0, 11.5, scale, FontRole::UiRegular) + sp(22, scale)).min(inner_w),
        (text.measure_width(left_actions[1].0, 11.5, scale, FontRole::UiBold) + sp(22, scale)).min(inner_w),
        (text.measure_width(left_actions[2].0, 11.5, scale, FontRole::UiRegular) + sp(22, scale)).min(inner_w),
    ];
    let left_total: i32 = left_widths.iter().sum::<i32>() + gap * (left_actions.len() as i32 - 1);
    let right_w = (text.measure_width(&right_lbl, 11.5, scale, FontRole::UiRegular) + sp(22, scale)).min(inner_w);

    if left_total + gap + right_w <= inner_w {
        let mut bx = x;
        for ((lbl, hid, accent), bw) in left_actions.iter().zip(left_widths.iter()) {
            let r = Rect::new(bx, y, *bw, btn_h);
            draw_pill_button(
                surf,
                text,
                r,
                lbl,
                tok,
                scale,
                fs.hover == Some(*hid),
                *accent,
                true,
                None,
                0,
                fs.view_h,
                dry_run,
            );
            push_hit(hits, *hid, r, fs.view_h, dry_run);
            bx += *bw + gap;
        }
        let comm_r = Rect::new(x + inner_w - right_w, y, right_w, btn_h);
        draw_subtle_link_pill(surf, text, comm_r, &right_lbl, tok, scale, fs.hover == Some(HitId::ThemesCommunityLink), fs.view_h, dry_run);
        push_hit(hits, HitId::ThemesCommunityLink, comm_r, fs.view_h, dry_run);
        btn_h
    } else {
        let mut bx = x;
        let mut by = y;
        let all = [
            (save_cur_lbl, HitId::ThemesSaveCurrent, false, false, left_widths[0]),
            (create_lbl, HitId::ThemesCreateOpen, true, false, left_widths[1]),
            (import_lbl, HitId::ThemesImport, false, false, left_widths[2]),
            (right_lbl.as_str(), HitId::ThemesCommunityLink, false, true, right_w),
        ];
        for (lbl, hid, accent, subtle, bw) in all {
            if bx > x && bx + bw > x + inner_w {
                bx = x;
                by += btn_h + gap;
            }
            let r = Rect::new(bx, by, bw, btn_h);
            if subtle {
                draw_subtle_link_pill(surf, text, r, lbl, tok, scale, fs.hover == Some(hid), fs.view_h, dry_run);
            } else {
                draw_pill_button(
                    surf,
                    text,
                    r,
                    lbl,
                    tok,
                    scale,
                    fs.hover == Some(hid),
                    accent,
                    true,
                    None,
                    0,
                    fs.view_h,
                    dry_run,
                );
            }
            push_hit(hits, hid, r, fs.view_h, dry_run);
            bx += bw + gap;
        }
        by + btn_h - y
    }
}

#[allow(clippy::too_many_arguments)]
fn draw_subtle_link_pill(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    r: Rect,
    label: &str,
    tok: &ModernTokens,
    scale: f32,
    hovered: bool,
    view_h: i32,
    dry_run: bool,
) {
    if dry_run || r.y + r.h <= 0 || r.y >= view_h {
        return;
    }
    let rad = ModernTokens::radius_px(tok.r_pill, r.w, r.h, scale);
    let t1 = sp(1, scale).max(1);
    let bg = if hovered { tok.hover } else { tok.card };
    let bdr = if hovered { tok.accent } else { tok.border };
    fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bg);
    stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, t1, bdr);
    let (asc, desc, _) = text.line_metrics(11.5, scale, FontRole::UiRegular);
    let tw = text.measure_width(label, 11.5, scale, FontRole::UiRegular);
    let tx = r.x + ((r.w - tw) / 2).max(sp(8, scale));
    let el = text.elide_right(label, (r.x + r.w - sp(6, scale) - tx).max(12), 11.5, scale, FontRole::UiRegular);
    surf.draw_text(
        text,
        tx,
        r.y + (r.h + asc - desc) / 2,
        r.x + r.w - sp(6, scale),
        &el,
        11.5,
        scale,
        FontRole::UiRegular,
        tok.accent,
    );
}

#[allow(clippy::too_many_arguments)]
fn draw_card_themes(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y_start: i32,
    inner_w: i32,
    two_col: bool,
    avail_inner_h: i32,
    dry_run: bool,
) -> i32 {
    let scale = fs.scale;
    let mut y = y_start;

    let all_ten_lbl = i18n::tr("All (10)");
    let all_label = if st.user_themes.is_empty() {
        all_ten_lbl.to_string()
    } else {
        let all_word = all_ten_lbl.split(" (").next().unwrap_or("All");
        format!("{all_word} ({})", all_themes().len() + st.user_themes.len())
    };
    let custom_label = if st.user_themes.is_empty() {
        i18n::t(MsgKey::Custom).to_string()
    } else {
        format!("{} ({})", i18n::t(MsgKey::Custom), st.user_themes.len())
    };
    let filter_label_strings: Vec<String> = ThemeFilter::ALL
        .iter()
        .map(|&f| match f {
            ThemeFilter::All => all_label.clone(),
            ThemeFilter::Dark => i18n::t(MsgKey::Dark).to_string(),
            ThemeFilter::Custom => custom_label.clone(),
            _ => f.label().to_string(),
        })
        .collect();
    let filter_items: Vec<SegItem<'_>> = ThemeFilter::ALL
        .iter()
        .zip(filter_label_strings.iter())
        .map(|(&f, lbl)| SegItem {
            label: lbl.as_str(),
            hit: HitId::ThemeFilter(f),
            active: st.theme_filter == f,
            dot: None,
        })
        .collect();

    let mut scratch = Vec::new();
    let (fw, fh) = draw_segmented_pills(
        surf,
        text,
        &mut scratch,
        0,
        0,
        i32::MAX / 4,
        &filter_items,
        fs,
        true,
    );
    let title_str = i18n::tr("Themes Gallery");
    let sub_str = i18n::tr("1-click complete desktop themes");
    let bar_w = sp(3, scale).max(2) + sp(9, scale);
    let title_block_w = bar_w
        + text
            .measure_width(title_str, 14.5, scale, FontRole::UiBold)
            .max(text.measure_width(sub_str, 11.0, scale, FontRole::UiRegular));

    if title_block_w + sp(14, scale) + fw <= inner_w {
        let hdr_w = (inner_w - fw - sp(14, scale)).max(sp(100, scale));
        let hdr_full = draw_card_header(surf, text, x, y, hdr_w, title_str, sub_str, fs, dry_run);
        let hdr_text_h = (hdr_full - sp(10, scale)).max(fh);
        let fy = y + ((hdr_text_h - fh) / 2).max(0);
        let _ = draw_segmented_pills(
            surf,
            text,
            hits,
            x + inner_w - fw,
            fy,
            fw,
            &filter_items,
            fs,
            dry_run,
        );
        y += hdr_text_h.max(fh) + sp(8, scale);
    } else {
        y += draw_card_header(surf, text, x, y, inner_w, title_str, sub_str, fs, dry_run);
        let (_, f_h) = draw_segmented_pills(surf, text, hits, x, y, inner_w, &filter_items, fs, dry_run);
        y += f_h + sp(8, scale);
    }

    let action_h = draw_themes_action_bar(surf, text, hits, fs, x, y, inner_w, dry_run);
    y += action_h + sp(10, scale);

    enum GalleryEntry<'a> {
        Custom(usize, &'a CustomTheme),
        Builtin(usize, &'a ThemePreset),
    }

    let mut entries: Vec<GalleryEntry<'_>> = Vec::new();
    for (ci, ct) in st.user_themes.iter().enumerate() {
        if st.theme_filter.matches_custom(ct) {
            entries.push(GalleryEntry::Custom(ci, ct));
        }
    }
    for (bi, preset) in filtered_themes(st.theme_filter) {
        entries.push(GalleryEntry::Builtin(bi, preset));
    }

    if entries.is_empty() {
        let empty_msg = format!(
            "{}  \"{}\"  \u{b7}  \"{}\"  \u{b7}  \"{}\"",
            i18n::tr("None"),
            i18n::tr("Save Current"),
            i18n::tr("+ Create Theme"),
            i18n::tr("Import Theme"),
        );
        y += draw_wrapped_lines(
            surf,
            text,
            x,
            y + sp(8, scale),
            inner_w,
            11.5,
            &empty_msg,
            fs.tok.muted,
            fs,
            dry_run,
        ) + sp(16, scale);
        return y - y_start;
    }

    let cols = if two_col { 2 } else { 1 };
    let col_gap = sp(10, scale);
    let row_gap = sp(8, scale);
    let lw = if cols == 2 {
        ((inner_w - col_gap) / 2).max(sp(120, scale))
    } else {
        inner_w
    };
    let rw = if cols == 2 {
        (inner_w - col_gap - lw).max(sp(120, scale))
    } else {
        inner_w
    };
    let rows = entries.len().div_ceil(cols).max(1) as i32;
    let card_h = if two_col {
        let rem_h = (avail_inner_h - (y - y_start)).max(sp(60, scale));
        let fit = (rem_h - (rows - 1) * row_gap) / rows;
        fit.clamp(sp(62, scale), sp(82, scale))
    } else {
        sp(78, scale)
    };

    for (vis_i, entry) in entries.iter().enumerate() {
        let c = (vis_i % cols) as i32;
        let row_i = (vis_i / cols) as i32;
        let cx = if cols == 2 && c == 1 {
            x + lw + col_gap
        } else {
            x
        };
        let cw = if cols == 2 && c == 1 { rw } else { lw };
        let cy = y + row_i * (card_h + row_gap);
        let cr = Rect::new(cx, cy, cw, card_h);
        match entry {
            GalleryEntry::Custom(ci, ct) => {
                let spec = ThemeCardSpec::from_custom(ct);
                draw_theme_card_spec(
                    surf,
                    text,
                    st,
                    &spec,
                    HitId::CustomThemeCard(*ci),
                    Some(HitId::CustomThemeDelete(*ci)),
                    cr,
                    hits,
                    fs,
                    dry_run,
                );
            }
            GalleryEntry::Builtin(bi, preset) => {
                let spec = ThemeCardSpec::from_preset(preset);
                draw_theme_card_spec(
                    surf,
                    text,
                    st,
                    &spec,
                    HitId::ThemeCard(*bi),
                    None,
                    cr,
                    hits,
                    fs,
                    dry_run,
                );
            }
        }
    }

    y += rows * card_h + (rows - 1).max(0) * row_gap;

    y - y_start
}

// ---------------------------------------------------------------------------
// Core Layout + Renderer (used by both live dialog and deterministic PNG tests)
// ---------------------------------------------------------------------------

struct RenderOut {
    hits: Vec<(HitId, Rect)>,
    content_h: i32,
    sb_track: Option<Rect>,
    sb_thumb: Option<Rect>,
}

const FOOTER_LPX: i32 = 48;

/// Default and minimum logical window size of the Fitts's-law landscape studio.
const STUDIO_W_LPX: i32 = 840;
const STUDIO_H_LPX: i32 = 620;
const STUDIO_MIN_W_LPX: i32 = 560;
const STUDIO_MIN_H_LPX: i32 = 460;
/// At or above this logical width each tab shows its two cards side by side.
const TWO_COLUMN_MIN_LPX: i32 = 700;

/// The five category tabs in the header.
pub const PERSONALIZE_TABS: [&str; 5] = [
    "Themes",
    "Background",
    "Colors",
    "Layout & Style",
    "Desktop & Icons",
];

/// Message keys for the five category tabs in the header.
pub const PERSONALIZE_TAB_KEYS: [MsgKey; 5] = [
    MsgKey::Themes,
    MsgKey::Background,
    MsgKey::Colors,
    MsgKey::LayoutAndStyle,
    MsgKey::DesktopAndIcons,
];

/// Next tab for `Ctrl+Tab` / `Right` (`dir > 0`) or `Ctrl+Shift+Tab` / `Left` (`dir < 0`), wrapping.
pub fn step_tab(cur: usize, dir: i32) -> usize {
    let n = PERSONALIZE_TABS.len() as i32;
    ((cur.min(PERSONALIZE_TABS.len() - 1) as i32 + dir).rem_euclid(n)) as usize
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum CardKind {
    ThemesGallery,
    BgSource,
    BgMotion,
    ColorsTheme,
    ColorsSwatches,
    LayoutStyle,
    ShellStyle,
    DesktopIcons,
    DesktopLinks,
}

/// The (left, right) cards of a two-card tab (`1..=4`) and the left card's share of the row width in percent.
fn tab_cards(tab: usize) -> (CardKind, CardKind, i32) {
    match tab {
        2 => (CardKind::ColorsTheme, CardKind::ColorsSwatches, 40),
        3 => (CardKind::LayoutStyle, CardKind::ShellStyle, 50),
        4 => (CardKind::DesktopIcons, CardKind::DesktopLinks, 50),
        _ => (CardKind::BgSource, CardKind::BgMotion, 55),
    }
}

#[allow(clippy::too_many_arguments)]
fn draw_card_body(
    kind: CardKind,
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    thumbs: &mut HashMap<PathBuf, Option<IconPixmap>>,
    hits: &mut Vec<(HitId, Rect)>,
    fs: &FrameStyle<'_>,
    x: i32,
    y: i32,
    inner_w: i32,
    two_col: bool,
    avail_inner_h: i32,
    dry_run: bool,
) -> i32 {
    match kind {
        CardKind::ThemesGallery => {
            draw_card_themes(surf, text, st, hits, fs, x, y, inner_w, two_col, avail_inner_h, dry_run)
        }
        CardKind::BgSource => draw_card_background(surf, text, st, thumbs, hits, fs, x, y, inner_w, dry_run),
        CardKind::BgMotion => draw_card_bg_motion(surf, text, st, hits, fs, x, y, inner_w, dry_run),
        CardKind::ColorsTheme => draw_card_colors(surf, text, st, thumbs, hits, fs, x, y, inner_w, dry_run),
        CardKind::ColorsSwatches => draw_card_color_swatches(surf, text, st, hits, fs, x, y, inner_w, dry_run),
        CardKind::LayoutStyle => draw_card_layout_style(surf, text, st, hits, fs, x, y, inner_w, dry_run),
        CardKind::ShellStyle => draw_card_shell_style(surf, text, st, hits, fs, x, y, inner_w, dry_run),
        CardKind::DesktopIcons => draw_card_desktop_icons(surf, text, st, hits, fs, x, y, inner_w, dry_run),
        CardKind::DesktopLinks => draw_card_desktop_links(surf, text, st, hits, fs, x, y, inner_w, dry_run),
    }
}

#[allow(clippy::too_many_arguments)]
fn draw_text_input_box(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    r: Rect,
    val: &str,
    placeholder: &str,
    focused: bool,
    hovered: bool,
    dot: Option<(u8, u8, u8)>,
    tok: &ModernTokens,
    scale: f32,
) {
    if r.w <= 8 || r.h <= 8 {
        return;
    }
    let rad = ModernTokens::radius_px(tok.r_input, r.w, r.h, scale);
    let t1 = sp(1, scale).max(1);
    let t2 = sp(2, scale).max(2);
    let bg = if focused {
        tok.card
    } else if hovered {
        tok.hover
    } else {
        tok.card2
    };
    let bdr = if focused {
        tok.accent
    } else if hovered {
        tok.border_strong
    } else {
        tok.border
    };
    fill_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, bg);
    stroke_rounded_rect(surf, r.x, r.y, r.w, r.h, rad, if focused { t2 } else { t1 }, bdr);

    let mut tx = r.x + sp(10, scale);
    if let Some(dc) = dot {
        let diam = sp(12, scale);
        draw_swatch_dot(surf, tx + diam / 2, r.y + r.h / 2, diam, dc, false, tok, scale);
        tx += diam + sp(7, scale);
    }
    let clip_r = r.x + r.w - sp(8, scale);
    let max_w = (clip_r - tx).max(12);
    let shown = if val.is_empty() && !focused { placeholder } else { val };
    let fg = if val.is_empty() && !focused { tok.muted } else { tok.text };
    let (asc, desc, _) = text.line_metrics(11.5, scale, FontRole::UiRegular);
    let ty = r.y + (r.h + asc - desc) / 2;
    let disp = if focused {
        format!("{shown}|")
    } else {
        shown.to_string()
    };
    let el = text.elide_right(&disp, max_w, 11.5, scale, FontRole::UiRegular);
    surf.draw_text(text, tx, ty, clip_r, &el, 11.5, scale, FontRole::UiRegular, fg);
}

/// Render the inline/modal Custom Theme Creator overlay centered over the Personalization window.
#[allow(clippy::too_many_arguments)]
fn draw_theme_creator_overlay(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    cr: &ThemeCreatorState,
    hits: &mut Vec<(HitId, Rect)>,
    scale: f32,
    tok: &ModernTokens,
    hover: Option<HitId>,
) {
    let w = surf.width() as i32;
    let h = surf.height() as i32;
    if w < 32 || h < 32 {
        return;
    }
    hits.clear();

    // Scrim backdrop
    fill_rounded_rect_alpha(
        surf,
        0,
        0,
        w,
        h,
        0,
        (0, 0, 0),
        if tok.is_light { 0.36 } else { 0.56 },
    );

    let t1 = sp(1, scale).max(1);
    let mw = (w - sp(40, scale)).min(sp(784, scale)).max(sp(240, scale));
    let mh = (h - sp(28, scale)).min(sp(584, scale)).max(sp(220, scale));
    let mx = (w - mw) / 2;
    let my = (h - mh) / 2;
    let mrad = ModernTokens::radius_px(tok.r_card, mw, mh, scale);
    draw_card(surf, mx, my, mw, mh, scale, tok);
    stroke_rounded_rect(surf, mx, my, mw, mh, mrad, t1, tok.border_strong);

    let pad = sp(16, scale);
    let ix = mx + pad;
    let inner_w = (mw - pad * 2).max(sp(160, scale));
    let mfooter_h = sp(46, scale).min((mh / 4).max(sp(30, scale)));
    let mfooter_y = my + mh - mfooter_h;

    // Header
    let mut y = my + sp(12, scale);
    let close_sz = sp(26, scale);
    let close_x_r = Rect::new((mx + mw - pad - close_sz).max(ix), y, close_sz, close_sz);
    let hdr_fs = FrameStyle {
        tok,
        scale,
        view_h: h,
        hover,
        open_dd: None,
    };
    let hdr_w = (close_x_r.x - ix - sp(10, scale)).max(sp(80, scale));
    let hdr_h = draw_card_header(
        surf,
        text,
        ix,
        y,
        hdr_w,
        i18n::tr("Custom Theme Creator"),
        i18n::tr("Design your palette, check WCAG AA contrast, save & apply, or export"),
        &hdr_fs,
        false,
    );
    draw_pill_button(
        surf,
        text,
        close_x_r,
        "\u{d7}",
        tok,
        scale,
        hover == Some(HitId::CreatorCancel),
        false,
        true,
        None,
        0,
        h,
        false,
    );
    hits.push((HitId::CreatorCancel, close_x_r));
    y += hdr_h - sp(4, scale);
    y += draw_divider(surf, ix, y, inner_w, &hdr_fs, false);

    let body_top = y;
    let body_bot = (mfooter_y - sp(6, scale)).max(body_top + 16);
    let fs = FrameStyle {
        tok,
        scale,
        view_h: body_bot,
        hover,
        open_dd: None,
    };

    let two_col = mw >= sp(620, scale);
    let col_gap = sp(16, scale);
    let (lx, lw, rx, ry0, rw) = if two_col {
        let lw = (inner_w * 58 / 100).max(sp(240, scale));
        let rw = (inner_w - lw - col_gap).max(sp(180, scale));
        (ix, lw, ix + lw + col_gap, body_top, rw)
    } else {
        (ix, inner_w, ix, body_top, inner_w)
    };

    // ---- Left Column: Name, Mode/Corners, Canvas/Card/Accent, Wallpaper ----
    let mut ly = body_top;
    let slug_lbl = format!("id: {}", cr.theme.id);
    let slug_w = text.measure_width(&slug_lbl, 10.5, scale, FontRole::UiRegular);
    let name_lbl_w = (lw - slug_w - sp(8, scale)).max(sp(60, scale));
    let _ = draw_label_line(
        surf,
        text,
        lx,
        ly,
        name_lbl_w,
        11.0,
        FontRole::UiRegular,
        i18n::tr("Theme name"),
        tok.muted,
        &fs,
        false,
    );
    let slug_x = (lx + lw - slug_w).max(lx + name_lbl_w + sp(4, scale));
    let _ = draw_label_line(
        surf,
        text,
        slug_x,
        ly,
        (lx + lw - slug_x).max(20),
        10.5,
        FontRole::UiRegular,
        &slug_lbl,
        tok.muted,
        &fs,
        false,
    );
    let (_, _, lbl_lh) = text.line_metrics(11.0, scale, FontRole::UiRegular);
    ly += lbl_lh + sp(4, scale);

    let inp_h = sp(28, scale);
    let name_r = Rect::new(lx, ly, lw, inp_h);
    if name_r.y + name_r.h <= body_bot {
        draw_text_input_box(
            surf,
            text,
            name_r,
            &cr.theme.name,
            i18n::tr("Enter theme name..."),
            cr.focused_field == Some(CreatorTextField::Name),
            hover == Some(HitId::CreatorNameField),
            None,
            tok,
            scale,
        );
        push_hit(hits, HitId::CreatorNameField, name_r, body_bot, false);
    }
    ly += inp_h + sp(8, scale);

    // Mode (Dark | Light) + Corners (Rounded | Sharp) side-by-side
    let dark_lbl = i18n::t(MsgKey::Dark);
    let light_lbl = i18n::t(MsgKey::Light);
    let mode_items = [
        SegItem {
            label: dark_lbl,
            hit: HitId::CreatorMode(0),
            active: cr.theme.dark_mode,
            dot: None,
        },
        SegItem {
            label: light_lbl,
            hit: HitId::CreatorMode(1),
            active: !cr.theme.dark_mode,
            dot: None,
        },
    ];
    let corner_items = [
        SegItem {
            label: i18n::tr("Rounded"),
            hit: HitId::CreatorCorners(0),
            active: cr.theme.rounded_corners,
            dot: None,
        },
        SegItem {
            label: i18n::tr("Sharp"),
            hit: HitId::CreatorCorners(1),
            active: !cr.theme.rounded_corners,
            dot: None,
        },
    ];
    let mut scratch = Vec::new();
    let (mw_seg, mh_seg) = draw_segmented_pills(surf, text, &mut scratch, 0, 0, lw, &mode_items, &fs, true);
    let (cw_seg, ch_seg) = draw_segmented_pills(surf, text, &mut scratch, 0, 0, lw, &corner_items, &fs, true);
    if mw_seg + sp(12, scale) + cw_seg <= lw {
        let mode_x = lx;
        let corn_x = lx + mw_seg + sp(12, scale);
        let _ = draw_label_line(surf, text, mode_x, ly, mw_seg, 11.0, FontRole::UiRegular, i18n::t(MsgKey::Appearance), tok.muted, &fs, false);
        let _ = draw_label_line(surf, text, corn_x, ly, lw - (corn_x - lx), 11.0, FontRole::UiRegular, i18n::tr("Corners"), tok.muted, &fs, false);
        ly += lbl_lh + sp(4, scale);
        let (_, h1) = draw_segmented_pills(surf, text, hits, mode_x, ly, mw_seg, &mode_items, &fs, false);
        let (_, h2) = draw_segmented_pills(surf, text, hits, corn_x, ly, lw - (corn_x - lx), &corner_items, &fs, false);
        ly += h1.max(h2) + sp(9, scale);
    } else {
        ly += draw_label_line(surf, text, lx, ly, lw, 11.0, FontRole::UiRegular, i18n::t(MsgKey::Appearance), tok.muted, &fs, false) + sp(4, scale);
        let (_, h1) = draw_segmented_pills(surf, text, hits, lx, ly, lw, &mode_items, &fs, false);
        ly += h1 + sp(6, scale);
        ly += draw_label_line(surf, text, lx, ly, lw, 11.0, FontRole::UiRegular, i18n::tr("Corners"), tok.muted, &fs, false) + sp(4, scale);
        let (_, h2) = draw_segmented_pills(surf, text, hits, lx, ly, lw, &corner_items, &fs, false);
        let _ = (mh_seg, ch_seg);
        ly += h2 + sp(9, scale);
    }

    // Palette slot selector (Canvas | Card | Accent) + Hex input + 10 quick swatches
    ly += draw_label_line(
        surf,
        text,
        lx,
        ly,
        lw,
        11.0,
        FontRole::UiRegular,
        i18n::tr("Palette colors"),
        tok.muted,
        &fs,
        false,
    ) + sp(4, scale);
    let slot_items = [
        SegItem {
            label: CreatorColorSlot::Canvas.label(),
            hit: HitId::CreatorColorSlot(0),
            active: cr.active_color_slot == CreatorColorSlot::Canvas,
            dot: Some(cr.slot_rgb(CreatorColorSlot::Canvas)),
        },
        SegItem {
            label: CreatorColorSlot::Card.label(),
            hit: HitId::CreatorColorSlot(1),
            active: cr.active_color_slot == CreatorColorSlot::Card,
            dot: Some(cr.slot_rgb(CreatorColorSlot::Card)),
        },
        SegItem {
            label: CreatorColorSlot::Accent.label(),
            hit: HitId::CreatorColorSlot(2),
            active: cr.active_color_slot == CreatorColorSlot::Accent,
            dot: Some(cr.slot_rgb(CreatorColorSlot::Accent)),
        },
    ];
    let (_, slot_h) = draw_segmented_pills(surf, text, hits, lx, ly, lw, &slot_items, &fs, false);
    ly += slot_h + sp(6, scale);

    let hex_h = sp(26, scale);
    let hex_w = sp(132, scale).min(lw);
    let hex_r = Rect::new(lx, ly, hex_w, hex_h);
    let hex_focused = matches!(
        cr.focused_field,
        Some(CreatorTextField::CanvasHex | CreatorTextField::CardHex | CreatorTextField::AccentHex)
    );
    let hex_val = if hex_focused {
        cr.hex_buf.clone()
    } else {
        cr.slot_hex(cr.active_color_slot)
    };
    if hex_r.y + hex_r.h <= body_bot {
        draw_text_input_box(
            surf,
            text,
            hex_r,
            &hex_val,
            "#rrggbb",
            hex_focused,
            hover == Some(HitId::CreatorHexField),
            Some(cr.slot_rgb(cr.active_color_slot)),
            tok,
            scale,
        );
        push_hit(hits, HitId::CreatorHexField, hex_r, body_bot, false);
    }
    let hex_hint_x = hex_r.x + hex_r.w + sp(10, scale);
    if hex_hint_x + sp(60, scale) <= lx + lw {
        let slot_hint = format!("{} hex", cr.active_color_slot.label());
        let (ha, hd, _) = text.line_metrics(10.5, scale, FontRole::UiRegular);
        let el = text.elide_right(&slot_hint, lx + lw - hex_hint_x, 10.5, scale, FontRole::UiRegular);
        surf.draw_text(
            text,
            hex_hint_x,
            ly + (hex_h + ha - hd) / 2,
            lx + lw,
            &el,
            10.5,
            scale,
            FontRole::UiRegular,
            tok.muted,
        );
    }
    ly += hex_h + sp(6, scale);

    let sw_gap = sp(5, scale).max(1);
    let sw_w = ((lw - 9 * sw_gap) / 10).clamp(sp(16, scale), sp(32, scale));
    let sw_h = sp(22, scale);
    let cur_slot_hex = cr.slot_hex(cr.active_color_slot);
    for (si, shex) in cr.slot_swatches().iter().enumerate() {
        let sr = Rect::new(lx + (si as i32) * (sw_w + sw_gap), ly, sw_w, sw_h);
        if sr.y + sr.h <= body_bot {
            let rgb = theme::hex_to_rgb(shex).unwrap_or((0, 0, 0));
            let is_cur = cur_slot_hex.eq_ignore_ascii_case(shex);
            let is_hov = hover == Some(HitId::CreatorSwatch(si));
            draw_color_swatch(surf, sr, rgb, is_cur, is_hov, &fs, false);
            push_hit(hits, HitId::CreatorSwatch(si), sr, body_bot, false);
        }
    }
    ly += sw_h + sp(9, scale);

    // Wallpaper mode + sub-picker
    ly += draw_label_line(
        surf,
        text,
        lx,
        ly,
        lw,
        11.0,
        FontRole::UiRegular,
        i18n::tr("Wallpaper"),
        tok.muted,
        &fs,
        false,
    ) + sp(4, scale);
    let wp_mode_items = [
        SegItem {
            label: i18n::tr("Live Scene"),
            hit: HitId::CreatorWpMode(0),
            active: cr.theme.wallpaper_mode == "live",
            dot: None,
        },
        SegItem {
            label: i18n::tr("Static 4K"),
            hit: HitId::CreatorWpMode(1),
            active: cr.theme.wallpaper_mode == "static",
            dot: None,
        },
        SegItem {
            label: i18n::t(MsgKey::SolidColor),
            hit: HitId::CreatorWpMode(2),
            active: cr.theme.wallpaper_mode == "color",
            dot: None,
        },
    ];
    let (_, wpm_h) = draw_segmented_pills(surf, text, hits, lx, ly, lw, &wp_mode_items, &fs, false);
    ly += wpm_h + sp(6, scale);

    match cr.theme.wallpaper_mode.as_str() {
        "live" => {
            let active_scene = cr.theme.wallpaper_scene.as_deref().unwrap_or("aurora-silk");
            let scene_items: Vec<SegItem<'_>> = CREATOR_LIVE_SCENES
                .iter()
                .enumerate()
                .map(|(i, (k, lbl))| SegItem {
                    label: tr_personalize(lbl),
                    hit: HitId::CreatorWpScene(i),
                    active: active_scene == *k,
                    dot: None,
                })
                .collect();
            let row_slices: [&[SegItem<'_>]; 3] = [
                &scene_items[..4],
                &scene_items[4..8],
                &scene_items[8..],
            ];
            for (ri, slice) in row_slices.iter().enumerate() {
                if ri > 0 {
                    ly += sp(4, scale);
                }
                let (_, rh) = draw_segmented_pills(surf, text, hits, lx, ly, lw, slice, &fs, false);
                ly += rh;
            }
            ly += sp(6, scale);
            let dot_sz = sp(18, scale);
            let dot_gap = sp(6, scale);
            let active_lcol = cr.theme.wallpaper_color.as_deref().unwrap_or("default");
            for (ci, (ck, _, dot)) in LIVE_COLORS.iter().enumerate() {
                let dr = Rect::new(lx + (ci as i32) * (dot_sz + dot_gap), ly, dot_sz, dot_sz);
                if dr.x + dr.w <= lx + lw && dr.y + dr.h <= body_bot {
                    let accent_rgb = theme::hex_to_rgb(&cr.theme.accent_hex).unwrap_or(tok.accent);
                    let rgb = dot.unwrap_or(accent_rgb);
                    draw_color_swatch(
                        surf,
                        dr,
                        rgb,
                        active_lcol == *ck,
                        hover == Some(HitId::CreatorWpColor(ci)),
                        &fs,
                        false,
                    );
                    push_hit(hits, HitId::CreatorWpColor(ci), dr, body_bot, false);
                }
            }
            ly += dot_sz;
        }
        "static" => {
            let active_asset = cr
                .theme
                .wallpaper_scene
                .as_deref()
                .unwrap_or("nfua-crimson-chevron-4k.jpg");
            let asset_items: Vec<SegItem<'_>> = CREATOR_STATIC_ASSETS
                .iter()
                .enumerate()
                .map(|(i, (file, lbl))| SegItem {
                    label: i18n::tr(lbl),
                    hit: HitId::CreatorWpAsset(i),
                    active: active_asset.eq_ignore_ascii_case(file),
                    dot: None,
                })
                .collect();
            for (ri, slice) in asset_items.chunks(3).enumerate() {
                if ri > 0 {
                    ly += sp(4, scale);
                }
                let (_, rh) = draw_segmented_pills(surf, text, hits, lx, ly, lw, slice, &fs, false);
                ly += rh;
            }
        }
        _ => {
            let cur_solid = cr.theme.wallpaper_color.as_deref().unwrap_or("#07090c");
            let s_gap = sp(6, scale);
            let s_sz = sp(26, scale).min((lw - 7 * s_gap) / 8).max(sp(16, scale));
            for (si, hex) in CREATOR_SOLID_COLORS.iter().enumerate() {
                let sr = Rect::new(lx + (si as i32) * (s_sz + s_gap), ly, s_sz, s_sz);
                if sr.y + sr.h <= body_bot {
                    let rgb = theme::hex_to_rgb(hex).unwrap_or((0, 0, 0));
                    draw_color_swatch(
                        surf,
                        sr,
                        rgb,
                        cur_solid.eq_ignore_ascii_case(hex),
                        hover == Some(HitId::CreatorWpSolid(si)),
                        &fs,
                        false,
                    );
                    push_hit(hits, HitId::CreatorWpSolid(si), sr, body_bot, false);
                }
            }
            ly += s_sz;
        }
    }

    // ---- Right Column: Live Miniature Preview + WCAG AA Contrast Audit + Auto-Fix Ink ----
    let mut ry = if two_col { ry0 } else { ly + sp(12, scale) };
    ry += draw_label_line(
        surf,
        text,
        rx,
        ry,
        rw,
        11.0,
        FontRole::UiRegular,
        i18n::tr("Live theme preview"),
        tok.muted,
        &fs,
        false,
    ) + sp(5, scale);

    let prev_h = if two_col {
        (rw * 9 / 16).clamp(sp(120, scale), sp(166, scale))
    } else {
        sp(120, scale)
    };
    let prev_r = Rect::new(rx, ry, rw, prev_h);
    let preview_spec = ThemeCardSpec::from_custom(&cr.theme);
    if prev_r.y + prev_r.h <= body_bot {
        draw_theme_mini_preview_spec(surf, &preview_spec, prev_r, true, scale, tok);
    }
    ry += prev_h + sp(10, scale);

    // WCAG 2.1 Contrast Panel
    let rep = cr.contrast_report();
    let min_aa = cr.min_primary_contrast();
    let status_badge = if rep.passes_aa {
        format!("{min_aa:.1}:1 AA \u{2713}")
    } else {
        format!("{min_aa:.1}:1 AA \u{2717}")
    };
    let panel_h = sp(142, scale).min((body_bot - ry).max(sp(60, scale)));
    let panel_r = Rect::new(rx, ry, rw, panel_h);
    if panel_r.h >= sp(76, scale) {
        let p_rad = ModernTokens::radius_px(tok.r_tile, panel_r.w, panel_r.h, scale);
        let p_bdr = if rep.passes_aa { tok.success } else { tok.danger };
        fill_rounded_rect(surf, panel_r.x, panel_r.y, panel_r.w, panel_r.h, p_rad, tok.card2);
        stroke_rounded_rect(surf, panel_r.x, panel_r.y, panel_r.w, panel_r.h, p_rad, t1, p_bdr);

        let ppad = sp(10, scale);
        let px = panel_r.x + ppad;
        let pw = (panel_r.w - ppad * 2).max(40);
        let mut py = panel_r.y + ppad;

        let badge_h = sp(20, scale);
        let badge_col = if rep.passes_aa { tok.success } else { tok.danger };
        let badge_ink = theme::contrast_ink(badge_col);
        let bw = text.measure_width(&status_badge, 10.5, scale, FontRole::UiBold) + sp(14, scale);
        let bx = (px + pw - bw).max(px + sp(60, scale));
        let (wa, wd, _) = text.line_metrics(12.0, scale, FontRole::UiBold);
        let el_wtitle = text.elide_right(i18n::tr("WCAG AA Contrast"), (bx - px - sp(6, scale)).max(24), 12.0, scale, FontRole::UiBold);
        surf.draw_text(
            text,
            px,
            py + (badge_h + wa - wd) / 2,
            bx - sp(4, scale),
            &el_wtitle,
            12.0,
            scale,
            FontRole::UiBold,
            tok.text,
        );
        let brad = ModernTokens::radius_px(999, bw, badge_h, scale);
        fill_rounded_rect(surf, bx, py, bw, badge_h, brad, badge_col);
        let (ba, bd, _) = text.line_metrics(10.5, scale, FontRole::UiBold);
        surf.draw_text(
            text,
            bx + sp(7, scale),
            py + (badge_h + ba - bd) / 2,
            bx + bw - sp(5, scale),
            &status_badge,
            10.5,
            scale,
            FontRole::UiBold,
            badge_ink,
        );
        py += badge_h + sp(8, scale);

        // Live ink sample bar (Canvas vs Card)
        let samp_h = sp(26, scale);
        let half_w = ((pw - sp(6, scale)) / 2).max(20);
        let s1_r = Rect::new(px, py, half_w, samp_h);
        let s2_r = Rect::new(px + half_w + sp(6, scale), py, pw - half_w - sp(6, scale), samp_h);
        let srad = ModernTokens::radius_px(6, half_w, samp_h, scale);
        fill_rounded_rect(surf, s1_r.x, s1_r.y, s1_r.w, s1_r.h, srad, cr.theme.surface_bg);
        stroke_rounded_rect(surf, s1_r.x, s1_r.y, s1_r.w, s1_r.h, srad, t1, tok.border);
        fill_rounded_rect(surf, s2_r.x, s2_r.y, s2_r.w, s2_r.h, srad, cr.theme.card_bg);
        stroke_rounded_rect(surf, s2_r.x, s2_r.y, s2_r.w, s2_r.h, srad, t1, tok.border);
        let (sa, sd, _) = text.line_metrics(10.5, scale, FontRole::UiBold);
        let s_ty = py + (samp_h + sa - sd) / 2;
        surf.draw_text(text, s1_r.x + sp(8, scale), s_ty, s1_r.x + s1_r.w - sp(4, scale), i18n::tr("Aa Canvas"), 10.5, scale, FontRole::UiBold, cr.theme.text_fg);
        surf.draw_text(text, s2_r.x + sp(8, scale), s_ty, s2_r.x + s2_r.w - sp(4, scale), i18n::tr("Aa Card"), 10.5, scale, FontRole::UiBold, cr.theme.text_fg);
        py += samp_h + sp(8, scale);

        let detail = format!(
            "{} {:.1}:1  \u{b7}  {} {:.1}:1  \u{b7}  Muted {:.1}:1",
            i18n::tr("Canvas"),
            rep.surface_contrast,
            i18n::tr("Card"),
            rep.card_contrast,
            rep.muted_contrast
        );
        py += draw_label_line(surf, text, px, py, pw, 10.5, FontRole::UiRegular, &detail, tok.muted, &fs, false)
            + sp(8, scale);

        let fix_lbl = i18n::tr("Auto-Fix Ink");
        let fix_w = (text.measure_width(fix_lbl, 11.5, scale, FontRole::UiBold) + sp(24, scale)).min(pw);
        let fix_h = sp(26, scale);
        if py + fix_h <= panel_r.y + panel_r.h - ppad + sp(2, scale) {
            let fix_r = Rect::new(px, py, fix_w, fix_h);
            draw_pill_button(
                surf,
                text,
                fix_r,
                fix_lbl,
                tok,
                scale,
                hover == Some(HitId::CreatorAutoFixInk),
                !rep.passes_aa,
                true,
                None,
                0,
                body_bot,
                false,
            );
            push_hit(hits, HitId::CreatorAutoFixInk, fix_r, body_bot, false);

            let req_lbl = if rep.passes_aa {
                i18n::tr("Passes WCAG AA (>= 4.5:1)")
            } else {
                i18n::tr("Needs >= 4.5:1 for AA")
            };
            let rx_hint = fix_r.x + fix_r.w + sp(8, scale);
            if rx_hint + sp(40, scale) <= px + pw {
                let (ra, rd, _) = text.line_metrics(10.5, scale, FontRole::UiRegular);
                let el = text.elide_right(req_lbl, px + pw - rx_hint, 10.5, scale, FontRole::UiRegular);
                surf.draw_text(
                    text,
                    rx_hint,
                    py + (fix_h + ra - rd) / 2,
                    px + pw,
                    &el,
                    10.5,
                    scale,
                    FontRole::UiRegular,
                    if rep.passes_aa { tok.success } else { tok.danger },
                );
            }
        }
    }
    ry += panel_h + sp(8, scale);

    if !cr.status_msg.is_empty() && ry + sp(14, scale) <= body_bot {
        let msg_col = if cr.is_error { tok.danger } else { tok.success };
        let _ = draw_wrapped_lines(surf, text, rx, ry, rw, 10.5, &cr.status_msg, msg_col, &fs, false);
    }

    // ---- Modal Pinned Bottom Footer ----
    surf.fill_rect(mx + t1, mfooter_y, (mw - t1 * 2).max(1), mfooter_h - t1, tok.sidebar);
    if mrad > 0 {
        let bot_rad = mrad.min(mfooter_h / 2);
        fill_rounded_rect(surf, mx, mfooter_y, mw, mfooter_h, bot_rad, tok.sidebar);
        surf.fill_rect(mx, mfooter_y, mw, bot_rad, tok.sidebar);
        stroke_rounded_rect(surf, mx, my, mw, mh, mrad, t1, tok.border_strong);
    }
    surf.fill_rect(mx + t1, mfooter_y, (mw - t1 * 2).max(1), t1, tok.border);

    let fbtn_h = sp(28, scale);
    let fbtn_y = mfooter_y + (mfooter_h - fbtn_h) / 2;
    let export_lbl = i18n::tr("Export Theme");
    let cancel_lbl = i18n::t(MsgKey::Cancel);
    let save_lbl = i18n::tr("Save & Apply");

    let export_w = (text.measure_width(export_lbl, 11.5, scale, FontRole::UiRegular) + sp(24, scale))
        .min(inner_w / 2);
    let save_w = (text.measure_width(save_lbl, 11.5, scale, FontRole::UiBold) + sp(26, scale))
        .min(inner_w / 3);
    let cancel_w = (text.measure_width(cancel_lbl, 11.5, scale, FontRole::UiRegular) + sp(24, scale))
        .min(inner_w / 4);

    let export_r = Rect::new(ix, fbtn_y, export_w, fbtn_h);
    let save_r = Rect::new(ix + inner_w - save_w, fbtn_y, save_w, fbtn_h);
    let cancel_r = Rect::new((save_r.x - sp(8, scale) - cancel_w).max(export_r.x + export_r.w + sp(6, scale)), fbtn_y, cancel_w, fbtn_h);

    draw_pill_button(
        surf,
        text,
        export_r,
        export_lbl,
        tok,
        scale,
        hover == Some(HitId::CreatorExport),
        false,
        true,
        None,
        0,
        h,
        false,
    );
    draw_pill_button(
        surf,
        text,
        cancel_r,
        cancel_lbl,
        tok,
        scale,
        hover == Some(HitId::CreatorCancel),
        false,
        true,
        None,
        0,
        h,
        false,
    );
    draw_pill_button(
        surf,
        text,
        save_r,
        save_lbl,
        tok,
        scale,
        hover == Some(HitId::CreatorSaveApply),
        true,
        true,
        None,
        0,
        h,
        false,
    );
    hits.push((HitId::CreatorExport, export_r));
    hits.push((HitId::CreatorCancel, cancel_r));
    hits.push((HitId::CreatorSaveApply, save_r));
}

#[allow(clippy::too_many_arguments)]
fn render_personalize_frame(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    thumbs: &mut HashMap<PathBuf, Option<IconPixmap>>,
    scale: f32,
    scroll_y: i32,
    tab: usize,
    hover: Option<HitId>,
    open_dd: Option<&OpenDropdown>,
) -> RenderOut {
    render_personalize_frame_with_creator(surf, text, st, thumbs, scale, scroll_y, tab, hover, open_dd, None)
}

#[allow(clippy::too_many_arguments)]
fn render_personalize_frame_with_creator(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    st: &PersonalizeState,
    thumbs: &mut HashMap<PathBuf, Option<IconPixmap>>,
    scale: f32,
    scroll_y: i32,
    tab: usize,
    hover: Option<HitId>,
    open_dd: Option<&OpenDropdown>,
    creator: Option<&ThemeCreatorState>,
) -> RenderOut {
    let w = surf.width() as i32;
    let h = surf.height() as i32;
    let tok = resolve_studio_tokens(st);
    let t1 = sp(1, scale).max(1);
    let tab = tab.min(PERSONALIZE_TABS.len() - 1);

    let footer_h = sp(FOOTER_LPX, scale);
    let view_h = (h - footer_h).max(sp(80, scale));
    let sb_w = sp(10, scale);
    let pad_x = sp(16, scale);
    let full_row_w = (w - pad_x * 2).max(sp(240, scale));
    let card_pad_x = sp(16, scale);
    let card_pad_y = sp(14, scale);
    let card_gap = sp(12, scale);

    surf.fill_rect(0, 0, w, h, tok.canvas);

    // Header geometry (measured first; painted after the body so it pins over scrolled content).
    let head_top = sp(10, scale);
    let (h_asc, _, h_lh) = text.line_metrics(20.0, scale, FontRole::UiBold);
    let title_str = i18n::t(MsgKey::Personalize);
    let title_w = text.measure_width(title_str, 20.0, scale, FontRole::UiBold);
    let tab_items: Vec<SegItem<'_>> = PERSONALIZE_TAB_KEYS
        .iter()
        .enumerate()
        .map(|(i, &key)| SegItem {
            label: i18n::t(key),
            hit: HitId::Tab(i),
            active: i == tab,
            dot: None,
        })
        .collect();
    let head_w = full_row_w;
    let measure_fs = FrameStyle {
        tok: &tok,
        scale,
        view_h,
        hover,
        open_dd,
    };
    let mut scratch = Vec::new();
    let (tabs_w, tabs_h) =
        draw_segmented_pills(surf, text, &mut scratch, 0, 0, i32::MAX / 4, &tab_items, &measure_fs, true);
    let title_right = pad_x + sp(2, scale) + title_w;
    let inline_tabs = title_right + sp(18, scale) + tabs_w <= pad_x + head_w;
    let (tabs_x, tabs_y, title_y, header_h) = if inline_tabs {
        let row_h = h_lh.max(tabs_h);
        let hh = head_top + row_h + sp(10, scale);
        let min_tabs_x = title_right + sp(18, scale);
        let max_tabs_x = (pad_x + head_w - tabs_w).max(min_tabs_x);
        let cx = ((w - tabs_w) / 2).clamp(min_tabs_x, max_tabs_x);
        (cx, head_top + (row_h - tabs_h) / 2, head_top + (row_h - h_lh) / 2, hh)
    } else {
        // Narrow: tabs wrap onto their own row(s) under the title.
        let (_, wrapped_h) =
            draw_segmented_pills(surf, text, &mut scratch, 0, 0, head_w, &tab_items, &measure_fs, true);
        let ty = head_top + h_lh + sp(8, scale);
        (pad_x, ty, head_top, ty + wrapped_h + sp(10, scale))
    };
    let header_h = header_h.min(view_h);

    let fs = FrameStyle {
        tok: &tok,
        scale,
        view_h,
        hover,
        open_dd,
    };

    // Body: measure at full symmetric width first; reserve `sb_w` only if scrolling is needed.
    let mut body_hits: Vec<(HitId, Rect)> = Vec::with_capacity(96);
    let y0 = header_h + sp(4, scale) - scroll_y;
    let (left, right, left_pct) = tab_cards(tab);
    let two_col = w >= sp(TWO_COLUMN_MIN_LPX, scale);
    let fill_h = view_h - y0 - sp(14, scale) - scroll_y;
    let avail_inner_h = (fill_h - card_pad_y * 2).max(sp(120, scale));

    struct PlannedCard {
        kind: CardKind,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        inner_w: i32,
    }

    let mut plan_cards = |rw_avail: i32| -> (Vec<PlannedCard>, i32) {
        let mut out = Vec::with_capacity(2);
        let mut cy = y0;
        let mut dry_hits = Vec::new();
        if tab == 0 {
            let inner_w = (rw_avail - card_pad_x * 2).max(sp(120, scale));
            let ih = draw_card_body(
                CardKind::ThemesGallery,
                surf,
                text,
                st,
                thumbs,
                &mut dry_hits,
                &fs,
                pad_x + card_pad_x,
                cy + card_pad_y,
                inner_w,
                two_col,
                avail_inner_h,
                true,
            );
            let ch = ih + card_pad_y * 2;
            let row_h = if two_col { ch.max(fill_h) } else { ch };
            out.push(PlannedCard {
                kind: CardKind::ThemesGallery,
                x: pad_x,
                y: cy,
                w: rw_avail,
                h: row_h,
                inner_w,
            });
            cy += row_h;
        } else if two_col {
            let lw = ((rw_avail - card_gap) * left_pct / 100).max(sp(160, scale));
            let rw = (rw_avail - card_gap - lw).max(sp(160, scale));
            let mut max_h = 0;
            for (kind, cx, cw) in [(left, pad_x, lw), (right, pad_x + lw + card_gap, rw)] {
                let inner_w = (cw - card_pad_x * 2).max(sp(120, scale));
                let ih = draw_card_body(
                    kind,
                    surf,
                    text,
                    st,
                    thumbs,
                    &mut dry_hits,
                    &fs,
                    cx + card_pad_x,
                    cy + card_pad_y,
                    inner_w,
                    two_col,
                    avail_inner_h,
                    true,
                );
                max_h = max_h.max(ih + card_pad_y * 2);
                out.push(PlannedCard { kind, x: cx, y: cy, w: cw, h: 0, inner_w });
            }
            // Both cards share one height and stretch to the bottom of the view, like a studio panel.
            let row_h = max_h.max(fill_h);
            for c in &mut out {
                c.h = row_h;
            }
            cy += row_h;
        } else {
            let inner_w = (rw_avail - card_pad_x * 2).max(sp(120, scale));
            for (i, kind) in [left, right].into_iter().enumerate() {
                if i > 0 {
                    cy += card_gap;
                }
                let ih = draw_card_body(
                    kind,
                    surf,
                    text,
                    st,
                    thumbs,
                    &mut dry_hits,
                    &fs,
                    pad_x + card_pad_x,
                    cy + card_pad_y,
                    inner_w,
                    two_col,
                    avail_inner_h,
                    true,
                );
                let ch = ih + card_pad_y * 2;
                out.push(PlannedCard { kind, x: pad_x, y: cy, w: rw_avail, h: ch, inner_w });
                cy += ch;
            }
        }
        let content_h = (cy + sp(14, scale) - y0 + header_h + sp(4, scale)).max(view_h);
        (out, content_h)
    };

    let (mut cards, mut content_h) = plan_cards(full_row_w);
    let row_w = if content_h > view_h {
        let rw = (full_row_w - sb_w).max(sp(240, scale));
        let (c2, ch2) = plan_cards(rw);
        cards = c2;
        content_h = ch2;
        rw
    } else {
        full_row_w
    };

    for c in cards {
        if c.y + c.h > header_h && c.y < view_h {
            draw_card(surf, c.x, c.y, c.w, c.h, scale, &tok);
            let _ = draw_card_body(
                c.kind,
                surf,
                text,
                st,
                thumbs,
                &mut body_hits,
                &fs,
                c.x + card_pad_x,
                c.y + card_pad_y,
                c.inner_w,
                two_col,
                avail_inner_h,
                false,
            );
        }
    }

    // Body controls are only clickable where they show between the header and the footer.
    let mut hits: Vec<(HitId, Rect)> = body_hits
        .into_iter()
        .filter_map(|(id, r)| clamp_hit(r, header_h, view_h).map(|cr| (id, cr)))
        .collect();

    // Pinned header: title + segmented category tabs.
    surf.fill_rect(0, 0, w, header_h, tok.canvas);
    if scroll_y > 0 {
        surf.fill_rect(0, header_h - t1, w, t1, tok.border);
    }
    if h_lh > 0 && title_y < header_h {
        let max_title = if inline_tabs { tabs_x - sp(16, scale) } else { pad_x + head_w };
        let el = text.elide_right(title_str, (max_title - pad_x).max(12), 20.0, scale, FontRole::UiBold);
        surf.draw_text(
            text,
            pad_x + sp(2, scale),
            title_y + h_asc,
            max_title,
            &el,
            20.0,
            scale,
            FontRole::UiBold,
            tok.text,
        );
    }
    let mut tab_hits = Vec::with_capacity(PERSONALIZE_TABS.len());
    let tabs_max_w = if inline_tabs { tabs_w } else { head_w };
    let _ = draw_segmented_pills(surf, text, &mut tab_hits, tabs_x, tabs_y, tabs_max_w, &tab_items, &fs, false);
    hits.extend(
        tab_hits
            .into_iter()
            .filter_map(|(id, r)| clamp_hit(r, 0, header_h).map(|cr| (id, cr))),
    );

    // Sleek pill-rounded right scrollbar (when content exceeds viewport)
    let (sb_track, sb_thumb) = if content_h > view_h {
        let track_y = header_h + sp(4, scale);
        let track = Rect::new(w - sb_w, track_y, sb_w, (view_h - track_y - sp(6, scale)).max(sp(24, scale)));
        let max_scroll = (content_h - view_h).max(1);
        let body_view = (view_h - header_h).max(1);
        let body_total = (content_h - header_h).max(1);
        let thumb_h = ((track.h as i64 * body_view as i64) / body_total as i64)
            .clamp(0, i64::from(i32::MAX)) as i32;
        // A short window gives a track below the 30 px minimum thumb: never `min > max`.
        let thumb_h = nfua_common_rs::scrollbar::clamp_len(thumb_h, sp(30, scale), track.h);
        let thumb_y =
            track.y + ((scroll_y.clamp(0, max_scroll) as i64 * (track.h - thumb_h) as i64) / max_scroll as i64) as i32;
        let thumb_w = sp(6, scale).max(4);
        let thumb = Rect::new(
            track.x + (track.w - thumb_w) / 2,
            thumb_y,
            thumb_w,
            thumb_h,
        );
        fill_rounded_rect(surf, thumb.x, thumb.y, thumb.w, thumb.h, thumb_w / 2, tok.border_strong);
        (Some(track), Some(thumb))
    } else {
        (None, None)
    };

    // Sleek pinned bottom footer (occludes scrolled overflow cleanly)
    surf.fill_rect(0, view_h, w, footer_h, tok.sidebar);
    surf.fill_rect(0, view_h, w, t1, tok.border);

    let close_lbl = i18n::t(MsgKey::Close);
    let close_w = (text.measure_width(close_lbl, 11.5, scale, FontRole::UiRegular) + sp(28, scale))
        .max(sp(92, scale));
    let close_h = sp(30, scale);
    let close_r = Rect::new(
        (pad_x + row_w - close_w).min(w - pad_x - close_w),
        view_h + (footer_h - close_h) / 2,
        close_w,
        close_h,
    );

    if !st.status_msg.is_empty() {
        let (a, d, _) = text.line_metrics(11.0, scale, FontRole::UiRegular);
        let max_sw = (close_r.x - pad_x - sp(12, scale)).max(40);
        let el = text.elide_right(&st.status_msg, max_sw, 11.0, scale, FontRole::UiRegular);
        surf.draw_text(
            text,
            pad_x,
            view_h + (footer_h + a - d) / 2,
            pad_x + max_sw,
            &el,
            11.0,
            scale,
            FontRole::UiRegular,
            tok.muted,
        );
    }

    draw_pill_button(
        surf,
        text,
        close_r,
        close_lbl,
        &tok,
        scale,
        hover == Some(HitId::CloseBtn),
        false,
        true,
        None,
        0,
        h,
        false,
    );
    hits.push((HitId::CloseBtn, close_r));

    // Open dropdown popup overlay (Code C rounded card on top of everything, zero extra X11 window)
    if let Some(dd) = open_dd {
        let pad_pop = sp(4, scale);
        let item_h = sp(28, scale);
        let pop_h = (dd.options.len() as i32) * item_h + pad_pop * 2;
        let mut pop_y = dd.anchor.y + dd.anchor.h + sp(4, scale);
        if pop_y + pop_h > h - sp(8, scale) {
            pop_y = (dd.anchor.y - pop_h - sp(4, scale)).max(sp(4, scale));
        }
        let pop_r = Rect::new(dd.anchor.x, pop_y, dd.anchor.w, pop_h);
        let pop_rad = ModernTokens::radius_px(tok.r_input, pop_r.w, pop_r.h, scale);
        fill_rounded_rect(surf, pop_r.x, pop_r.y, pop_r.w, pop_r.h, pop_rad, tok.card);
        stroke_rounded_rect(surf, pop_r.x, pop_r.y, pop_r.w, pop_r.h, pop_rad, t1, tok.border_strong);

        let item_rad = ModernTokens::radius_px(7, pop_r.w - pad_pop * 2, item_h, scale);
        for (idx, opt) in dd.options.iter().enumerate() {
            let ir = Rect::new(
                pop_r.x + pad_pop,
                pop_r.y + pad_pop + (idx as i32) * item_h,
                pop_r.w - pad_pop * 2,
                item_h,
            );
            let is_hov = hover == Some(HitId::PopupOption(dd.kind, idx));
            let is_sel = idx == dd.selected;
            if is_sel {
                let bg = if is_hov {
                    mix_rgb(tok.accent, (255, 255, 255), 0.12)
                } else {
                    tok.accent
                };
                fill_rounded_rect(surf, ir.x, ir.y, ir.w, ir.h, item_rad, bg);
            } else if is_hov {
                fill_rounded_rect(surf, ir.x, ir.y, ir.w, ir.h, item_rad, tok.hover);
            }
            let role = if is_sel {
                FontRole::UiBold
            } else {
                FontRole::UiRegular
            };
            let tc = if is_sel { tok.accent_ink } else { tok.text };
            let (a, d, _) = text.line_metrics(12.0, scale, role);
            surf.draw_text(
                text,
                ir.x + sp(10, scale),
                ir.y + (ir.h + a - d) / 2,
                ir.x + ir.w - sp(8, scale),
                opt,
                12.0,
                scale,
                role,
                tc,
            );
            hits.push((HitId::PopupOption(dd.kind, idx), ir));
        }
    }

    if let Some(cr) = creator {
        draw_theme_creator_overlay(surf, text, cr, &mut hits, scale, &tok, hover);
    }

    RenderOut {
        hits,
        content_h,
        sb_track,
        sb_thumb,
    }
}

// ---------------------------------------------------------------------------
// Built-in Sub-Dialogs: Hex Color Picker & Desktop Icon Settings
// ---------------------------------------------------------------------------

#[allow(clippy::too_many_arguments)]
fn show_hex_color_dialog(
    conn: &RustConnection,
    screen_num: usize,
    parent: Window,
    text: &mut TextEngine,
    scale: f32,
    title: &str,
    initial_hex: &str,
    tok: &ModernTokens,
    repaint_parent: &mut dyn FnMut(),
) -> Option<String> {
    let screen = &conn.setup().roots[screen_num];
    let w_req = sp(368, scale) as u32;
    let h_req = sp(196, scale) as u32;
    let cx = (screen.width_in_pixels as i32 - w_req as i32) / 2;
    let cy = (screen.height_in_pixels as i32 - h_req as i32) / 2;
    let (x, y, cw, ch) = window_geom::clamp_client_to_workarea(conn, screen_num, cx, cy, w_req, h_req, w_req, h_req);
    let Ok(zfw) = window_geom::create_zero_flicker_window(
        conn,
        screen_num,
        x,
        y,
        cw,
        ch,
        cw,
        ch,
        Some((cw, ch)),
        EventMask::EXPOSURE
            | EventMask::KEY_PRESS
            | EventMask::BUTTON_PRESS
            | EventMask::BUTTON_RELEASE
            | EventMask::POINTER_MOTION
            | EventMask::STRUCTURE_NOTIFY,
    ) else {
        return None;
    };
    let win = zfw.window;
    let gc = zfw.gc;
    let depth = zfw.depth;
    let wm_delete = zfw.wm_delete_window;
    window_geom::set_window_title(conn, win, title);
    window_geom::set_wm_class(conn, win, "nfua-desktop", "NfuaDesktopDialog");
    let _ = conn.change_property32(
        PropMode::REPLACE,
        win,
        AtomEnum::WM_TRANSIENT_FOR,
        AtomEnum::WINDOW,
        &[parent],
    );

    let mut surf = ShmSurface::new(conn);
    surf.ensure_size(conn, cw, ch);
    let pkeys = PhysicalKeys::from_connection(conn);

    let mut input = theme::parse_hex(initial_hex).unwrap_or_else(|| "#0078d7".into());
    let mut hover_btn: u8 = 0;
    let mut mapped = false;
    let mut need_draw = true;
    let mut result: Option<String> = None;

    let t1 = sp(1, scale).max(1);
    let t2 = sp(2, scale).max(2);

    'dlg: loop {
        let w = cw as i32;
        let h = ch as i32;
        let pad = sp(14, scale);
        let footer_h = sp(50, scale);
        let ok_lbl = i18n::t(MsgKey::Ok);
        let cancel_lbl = i18n::t(MsgKey::Cancel);
        let btn_w = text
            .measure_width(ok_lbl, 11.5, scale, FontRole::UiBold)
            .max(text.measure_width(cancel_lbl, 11.5, scale, FontRole::UiRegular))
            + sp(28, scale);
        let btn_w = btn_w.clamp(sp(88, scale), sp(132, scale));
        let btn_h = sp(30, scale);
        let btn_y = h - footer_h + (footer_h - btn_h) / 2;
        let cancel_r = Rect::new(w - pad - btn_w, btn_y, btn_w, btn_h);
        let ok_r = Rect::new(cancel_r.x - sp(8, scale) - btn_w, btn_y, btn_w, btn_h);
        let parsed = theme::parse_hex(&input);

        if need_draw {
            need_draw = false;
            surf.fill_rect(0, 0, w, h, tok.canvas);

            let card_h = (h - footer_h - pad * 2).max(sp(80, scale));
            draw_card(&mut surf, pad, pad, w - pad * 2, card_h, scale, tok);

            let ix = pad + sp(14, scale);
            let iw = w - pad * 2 - sp(28, scale);
            let iy = pad + sp(14, scale);
            let (a, _, lh) = text.line_metrics(12.5, scale, FontRole::UiBold);
            surf.draw_text(
                text,
                ix,
                iy + a,
                ix + iw,
                i18n::tr("Enter a hex color (#rrggbb)"),
                12.5,
                scale,
                FontRole::UiBold,
                tok.text,
            );

            let sw_r = Rect::new(ix, iy + lh + sp(12, scale), sp(48, scale), sp(34, scale));
            let preview_rgb = parsed
                .as_deref()
                .and_then(theme::hex_to_rgb)
                .unwrap_or(tok.card2);
            let sw_rad = ModernTokens::radius_px(8, sw_r.w, sw_r.h, scale);
            fill_rounded_rect(&mut surf, sw_r.x, sw_r.y, sw_r.w, sw_r.h, sw_rad, preview_rgb);
            stroke_rounded_rect(&mut surf, sw_r.x, sw_r.y, sw_r.w, sw_r.h, sw_rad, t1, tok.border_strong);

            let inp_r = Rect::new(
                sw_r.x + sw_r.w + sp(10, scale),
                sw_r.y,
                (iw - sw_r.w - sp(10, scale)).max(sp(120, scale)),
                sw_r.h,
            );
            let inp_rad = ModernTokens::radius_px(tok.r_input, inp_r.w, inp_r.h, scale);
            fill_rounded_rect(&mut surf, inp_r.x, inp_r.y, inp_r.w, inp_r.h, inp_rad, tok.card2);
            stroke_rounded_rect(&mut surf, inp_r.x, inp_r.y, inp_r.w, inp_r.h, inp_rad, t2, tok.accent);
            let disp = format!("{input}|");
            let (ia, id, _) = text.line_metrics(12.5, scale, FontRole::UiRegular);
            surf.draw_text(
                text,
                inp_r.x + sp(10, scale),
                inp_r.y + (inp_r.h + ia - id) / 2,
                inp_r.x + inp_r.w - sp(8, scale),
                &disp,
                12.5,
                scale,
                FontRole::UiRegular,
                tok.text,
            );

            let hint = if parsed.is_some() {
                i18n::tr("Press Enter or OK to apply.")
            } else {
                i18n::tr("Format: #rrggbb (e.g. #0078d7)")
            };
            let (ha, _, _) = text.line_metrics(10.5, scale, FontRole::UiRegular);
            surf.draw_text(
                text,
                ix,
                sw_r.y + sw_r.h + sp(10, scale) + ha,
                ix + iw,
                hint,
                10.5,
                scale,
                FontRole::UiRegular,
                tok.muted,
            );

            // Pinned bottom bar
            surf.fill_rect(0, h - footer_h, w, footer_h, tok.sidebar);
            surf.fill_rect(0, h - footer_h, w, t1, tok.border);

            draw_pill_button(
                &mut surf,
                text,
                ok_r,
                i18n::t(MsgKey::Ok),
                tok,
                scale,
                hover_btn == 1,
                parsed.is_some(),
                parsed.is_some(),
                None,
                0,
                h,
                false,
            );
            draw_pill_button(
                &mut surf,
                text,
                cancel_r,
                i18n::t(MsgKey::Cancel),
                tok,
                scale,
                hover_btn == 2,
                false,
                true,
                None,
                0,
                h,
                false,
            );

            let _ = surf.present(conn, win, gc, depth);
            if !mapped {
                let _ = conn.map_window(win);
                let _ = surf.present(conn, win, gc, depth);
                mapped = true;
            }
            let _ = conn.flush();
        }

        while let Ok(Some(ev)) = conn.poll_for_event() {
            match ev {
                Event::Expose(ex) => {
                    if ex.window == win {
                        let _ = surf.present(conn, win, gc, depth);
                        let _ = conn.flush();
                    } else if ex.window == parent {
                        repaint_parent();
                    }
                }
                Event::ClientMessage(cm) if cm.window == win && cm.data.as_data32()[0] == wm_delete => {
                    break 'dlg;
                }
                Event::MotionNotify(m) if m.event == win => {
                    let (mx, my) = (m.event_x as i32, m.event_y as i32);
                    let nh = if ok_r.contains(mx, my) {
                        1
                    } else if cancel_r.contains(mx, my) {
                        2
                    } else {
                        0
                    };
                    if nh != hover_btn {
                        hover_btn = nh;
                        need_draw = true;
                    }
                }
                Event::ButtonRelease(b) if b.event == win && b.detail == 1 => {
                    let (mx, my) = (b.event_x as i32, b.event_y as i32);
                    if ok_r.contains(mx, my) {
                        if let Some(norm) = theme::parse_hex(&input) {
                            result = Some(norm);
                            break 'dlg;
                        }
                    } else if cancel_r.contains(mx, my) {
                        break 'dlg;
                    }
                }
                Event::KeyPress(k) if k.event == win => {
                    let kc = k.detail;
                    let shift = (u16::from(k.state) & 1) != 0;
                    let sym0 = pkeys.group0_keysym(kc);
                    let sym_s = pkeys.shifted_keysym(kc, shift);
                    if pkeys.is_keycode(kc, XK_ESCAPE) {
                        break 'dlg;
                    } else if pkeys.is_keycode(kc, XK_RETURN) || sym0 == XK_KP_ENTER {
                        if let Some(norm) = theme::parse_hex(&input) {
                            result = Some(norm);
                            break 'dlg;
                        }
                    } else if sym0 == XK_BACKSPACE {
                        if input.len() > 1 {
                            input.pop();
                            need_draw = true;
                        }
                    } else {
                        let ch = match sym_s {
                            0x23 => Some('#'),
                            0x30..=0x39 => Some((sym_s as u8) as char),
                            0x41..=0x46 => Some(((sym_s as u8) + 32) as char),
                            0x61..=0x66 => Some((sym_s as u8) as char),
                            _ => None,
                        };
                        if let Some(c) = ch {
                            if c == '#' {
                                if input.is_empty() {
                                    input.push('#');
                                    need_draw = true;
                                }
                            } else if input.len() < 7 {
                                if input.is_empty() {
                                    input.push('#');
                                }
                                input.push(c);
                                need_draw = true;
                            }
                        }
                    }
                }
                _ => {}
            }
        }
        if need_draw {
            continue;
        }
        let xfd = conn.stream().as_raw_fd();
        let mut pfd = libc::pollfd {
            fd: xfd,
            events: libc::POLLIN,
            revents: 0,
        };
        unsafe {
            libc::poll(&mut pfd, 1, 100);
        }
    }

    surf.release(conn);
    let _ = conn.destroy_window(win);
    let _ = conn.free_gc(gc);
    let _ = conn.flush();
    result
}

#[allow(clippy::too_many_arguments)]
fn show_icon_settings_dialog(
    conn: &RustConnection,
    screen_num: usize,
    parent: Window,
    text: &mut TextEngine,
    scale: f32,
    st: &mut PersonalizeState,
    repaint_parent: &mut dyn FnMut(),
) -> bool {
    let screen = &conn.setup().roots[screen_num];
    let w_req = sp(468, scale) as u32;
    let h_req = sp(372, scale) as u32;
    let cx = (screen.width_in_pixels as i32 - w_req as i32) / 2;
    let cy = (screen.height_in_pixels as i32 - h_req as i32) / 2;
    let (x, y, cw, ch) = window_geom::clamp_client_to_workarea(conn, screen_num, cx, cy, w_req, h_req, w_req, h_req);
    let Ok(zfw) = window_geom::create_zero_flicker_window(
        conn,
        screen_num,
        x,
        y,
        cw,
        ch,
        cw,
        ch,
        Some((cw, ch)),
        EventMask::EXPOSURE
            | EventMask::KEY_PRESS
            | EventMask::BUTTON_PRESS
            | EventMask::BUTTON_RELEASE
            | EventMask::POINTER_MOTION
            | EventMask::STRUCTURE_NOTIFY,
    ) else {
        return false;
    };
    let win = zfw.window;
    let gc = zfw.gc;
    let depth = zfw.depth;
    let wm_delete = zfw.wm_delete_window;
    window_geom::set_window_title(conn, win, i18n::tr("Desktop Icon Settings"));
    window_geom::set_wm_class(conn, win, "nfua-desktop", "NfuaDesktopDialog");
    let _ = conn.change_property32(
        PropMode::REPLACE,
        win,
        AtomEnum::WM_TRANSIENT_FOR,
        AtomEnum::WINDOW,
        &[parent],
    );

    let mut surf = ShmSurface::new(conn);
    surf.ensure_size(conn, cw, ch);
    let pkeys = PhysicalKeys::from_connection(conn);
    let tok = resolve_studio_tokens(st);

    let mut vals = [
        st.special_pc,
        st.special_home,
        st.special_trash,
        st.special_network,
        st.special_control_panel,
        st.hide_duplicates,
        st.shortcut_arrow,
    ];
    let labels = [
        i18n::tr("Computer (My PC)"),
        i18n::tr("User's Files"),
        i18n::tr("Recycle Bin"),
        i18n::t(MsgKey::Network),
        i18n::tr("Control Panel"),
        i18n::tr("Hide launcher files matching system icons"),
        i18n::tr("Show shortcut arrow on links & launchers"),
    ];

    let mut hover_btn: u8 = 0;
    let mut hover_row: Option<usize> = None;
    let mut mapped = false;
    let mut need_draw = true;
    let mut accepted = false;
    let t1 = sp(1, scale).max(1);

    'dlg: loop {
        let w = cw as i32;
        let h = ch as i32;
        let pad = sp(14, scale);
        let footer_h = sp(50, scale);
        let row_h = sp(30, scale);
        let btn_w = text
            .measure_width(i18n::t(MsgKey::Ok), 11.5, scale, FontRole::UiBold)
            .max(text.measure_width(i18n::t(MsgKey::Cancel), 11.5, scale, FontRole::UiRegular))
            .saturating_add(sp(28, scale))
            .clamp(sp(88, scale), sp(132, scale));
        let btn_h = sp(30, scale);
        let btn_y = h - footer_h + (footer_h - btn_h) / 2;
        let cancel_r = Rect::new(w - pad - btn_w, btn_y, btn_w, btn_h);
        let ok_r = Rect::new(cancel_r.x - sp(8, scale) - btn_w, btn_y, btn_w, btn_h);

        let card_x = pad;
        let card_y = pad;
        let card_w = w - pad * 2;
        let card_h = (h - footer_h - pad * 2).max(sp(120, scale));
        let ix = card_x + sp(14, scale);
        let iw = card_w - sp(28, scale);
        let (hdr_a, _, hdr_lh) = text.line_metrics(13.5, scale, FontRole::UiBold);
        let rows_y0 = card_y + sp(14, scale) + hdr_lh + sp(10, scale);

        let mut cb_rects = [Rect::default(); 7];
        {
            let mut cy = rows_y0;
            for (i, slot) in cb_rects.iter_mut().enumerate() {
                if i == 5 {
                    cy += sp(12, scale);
                }
                *slot = Rect::new(ix, cy, iw, row_h);
                cy += row_h + sp(2, scale);
            }
        }

        if need_draw {
            need_draw = false;
            surf.fill_rect(0, 0, w, h, tok.canvas);
            draw_card(&mut surf, card_x, card_y, card_w, card_h, scale, &tok);

            let bar_w = sp(3, scale).max(2);
            let bar_h = (hdr_lh - sp(4, scale)).max(sp(12, scale));
            fill_rounded_rect(
                &mut surf,
                ix,
                card_y + sp(14, scale) + (hdr_lh - bar_h) / 2,
                bar_w,
                bar_h,
                bar_w / 2,
                tok.accent,
            );
            surf.draw_text(
                text,
                ix + bar_w + sp(8, scale),
                card_y + sp(14, scale) + hdr_a,
                ix + iw,
                i18n::tr("Desktop Icons"),
                13.5,
                scale,
                FontRole::UiBold,
                tok.text,
            );

            let sw_w = sp(38, scale);
            let sw_h = sp(20, scale);
            let (la, ld, _) = text.line_metrics(12.0, scale, FontRole::UiRegular);
            for (i, r) in cb_rects.iter().enumerate() {
                if i == 5 {
                    let div_y = r.y - sp(6, scale);
                    surf.fill_rect(ix, div_y, iw, t1, tok.border);
                }
                if hover_row == Some(i) {
                    let rad = ModernTokens::radius_px(8, r.w, r.h, scale);
                    let hbg = mix_rgb(tok.card, tok.hover, 0.72);
                    fill_rounded_rect(
                        &mut surf,
                        r.x - sp(6, scale),
                        r.y,
                        r.w + sp(12, scale),
                        r.h,
                        rad,
                        hbg,
                    );
                }
                let max_tw = (r.w - sw_w - sp(12, scale)).max(40);
                let el = text.elide_right(labels[i], max_tw, 12.0, scale, FontRole::UiRegular);
                surf.draw_text(
                    text,
                    r.x,
                    r.y + (r.h + la - ld) / 2,
                    r.x + max_tw,
                    &el,
                    12.0,
                    scale,
                    FontRole::UiRegular,
                    tok.text,
                );
                draw_toggle_switch(
                    &mut surf,
                    r.x + r.w - sw_w,
                    r.y + (r.h - sw_h) / 2,
                    sw_w,
                    sw_h,
                    vals[i],
                    &tok,
                );
            }

            surf.fill_rect(0, h - footer_h, w, footer_h, tok.sidebar);
            surf.fill_rect(0, h - footer_h, w, t1, tok.border);
            draw_pill_button(&mut surf, text, ok_r, i18n::t(MsgKey::Ok), &tok, scale, hover_btn == 1, true, true, None, 0, h, false);
            draw_pill_button(&mut surf, text, cancel_r, i18n::t(MsgKey::Cancel), &tok, scale, hover_btn == 2, false, true, None, 0, h, false);

            let _ = surf.present(conn, win, gc, depth);
            if !mapped {
                let _ = conn.map_window(win);
                let _ = surf.present(conn, win, gc, depth);
                mapped = true;
            }
            let _ = conn.flush();
        }

        while let Ok(Some(ev)) = conn.poll_for_event() {
            match ev {
                Event::Expose(ex) => {
                    if ex.window == win {
                        let _ = surf.present(conn, win, gc, depth);
                        let _ = conn.flush();
                    } else if ex.window == parent {
                        repaint_parent();
                    }
                }
                Event::ClientMessage(cm) if cm.window == win && cm.data.as_data32()[0] == wm_delete => {
                    break 'dlg;
                }
                Event::MotionNotify(m) if m.event == win => {
                    let (mx, my) = (m.event_x as i32, m.event_y as i32);
                    let nh = if ok_r.contains(mx, my) {
                        1
                    } else if cancel_r.contains(mx, my) {
                        2
                    } else {
                        0
                    };
                    let nr = cb_rects.iter().position(|r| r.contains(mx, my));
                    if nh != hover_btn || nr != hover_row {
                        hover_btn = nh;
                        hover_row = nr;
                        need_draw = true;
                    }
                }
                Event::ButtonRelease(b) if b.event == win && b.detail == 1 => {
                    let (mx, my) = (b.event_x as i32, b.event_y as i32);
                    if ok_r.contains(mx, my) {
                        accepted = true;
                        break 'dlg;
                    } else if cancel_r.contains(mx, my) {
                        break 'dlg;
                    } else if let Some(i) = cb_rects.iter().position(|r| r.contains(mx, my)) {
                        vals[i] = !vals[i];
                        need_draw = true;
                    }
                }
                Event::KeyPress(k) if k.event == win => {
                    if pkeys.is_keycode(k.detail, XK_ESCAPE) {
                        break 'dlg;
                    } else if pkeys.is_keycode(k.detail, XK_RETURN) || pkeys.group0_keysym(k.detail) == XK_KP_ENTER {
                        accepted = true;
                        break 'dlg;
                    }
                }
                _ => {}
            }
        }
        if need_draw {
            continue;
        }
        let xfd = conn.stream().as_raw_fd();
        let mut pfd = libc::pollfd {
            fd: xfd,
            events: libc::POLLIN,
            revents: 0,
        };
        unsafe {
            libc::poll(&mut pfd, 1, 100);
        }
    }

    surf.release(conn);
    let _ = conn.destroy_window(win);
    let _ = conn.free_gc(gc);
    let _ = conn.flush();

    if accepted {
        st.set_desktop_icon_settings(
            vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], vals[6],
        );
    }
    accepted
}

fn pick_path_via_filedialog(folder: bool, start_dir: &str) -> Option<String> {
    if is_external_spawn_blocked() {
        return None;
    }
    let mut cmd = Command::new("nfua-filedialog");
    if folder {
        cmd.args(["--open", "--folder"]);
    } else {
        cmd.arg("--open");
    }
    if !start_dir.is_empty() && Path::new(start_dir).is_dir() {
        cmd.args(["--dir", start_dir]);
    }
    let out = cmd
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let s = String::from_utf8_lossy(&out.stdout).trim().to_string();
    if s.is_empty() {
        None
    } else {
        Some(s)
    }
}

/// Fallback text-path prompt modal when `nfua-filedialog` is unavailable on `$PATH`.
#[allow(clippy::too_many_arguments)]
fn show_path_input_dialog(
    conn: &RustConnection,
    screen_num: usize,
    parent: Window,
    text: &mut TextEngine,
    scale: f32,
    title: &str,
    prompt_label: &str,
    initial_path: &str,
    tok: &ModernTokens,
) -> Option<String> {
    let screen = &conn.setup().roots[screen_num];
    let w_req = sp(468, scale) as u32;
    let h_req = sp(196, scale) as u32;
    let cx = (screen.width_in_pixels as i32 - w_req as i32) / 2;
    let cy = (screen.height_in_pixels as i32 - h_req as i32) / 2;
    let (x, y, cw, ch) = window_geom::clamp_client_to_workarea(conn, screen_num, cx, cy, w_req, h_req, w_req, h_req);
    let Ok(zfw) = window_geom::create_zero_flicker_window(
        conn,
        screen_num,
        x,
        y,
        cw,
        ch,
        cw,
        ch,
        Some((cw, ch)),
        EventMask::EXPOSURE
            | EventMask::KEY_PRESS
            | EventMask::BUTTON_PRESS
            | EventMask::BUTTON_RELEASE
            | EventMask::POINTER_MOTION
            | EventMask::STRUCTURE_NOTIFY,
    ) else {
        return None;
    };
    let win = zfw.window;
    let gc = zfw.gc;
    let depth = zfw.depth;
    let wm_delete = zfw.wm_delete_window;
    window_geom::set_window_title(conn, win, title);
    window_geom::set_wm_class(conn, win, "nfua-desktop", "NfuaDesktopDialog");
    let _ = conn.change_property32(
        PropMode::REPLACE,
        win,
        AtomEnum::WM_TRANSIENT_FOR,
        AtomEnum::WINDOW,
        &[parent],
    );

    let mut surf = ShmSurface::new(conn);
    surf.ensure_size(conn, cw, ch);
    let pkeys = PhysicalKeys::from_connection(conn);
    let mut text_km = TextKeymap::from_connection(conn);
    let mut input = initial_path.to_string();
    let mut hover_btn: u8 = 0;
    let mut mapped = false;
    let mut need_draw = true;
    let mut result: Option<String> = None;
    let t1 = sp(1, scale).max(1);

    'dlg: loop {
        let w = cw as i32;
        let h = ch as i32;
        let pad = sp(14, scale);
        let footer_h = sp(50, scale);
        let btn_w = text
            .measure_width(i18n::t(MsgKey::Ok), 11.5, scale, FontRole::UiBold)
            .max(text.measure_width(i18n::t(MsgKey::Cancel), 11.5, scale, FontRole::UiRegular))
            .saturating_add(sp(28, scale))
            .clamp(sp(88, scale), sp(132, scale));
        let btn_h = sp(30, scale);
        let btn_y = h - footer_h + (footer_h - btn_h) / 2;
        let cancel_r = Rect::new(w - pad - btn_w, btn_y, btn_w, btn_h);
        let ok_r = Rect::new(cancel_r.x - sp(8, scale) - btn_w, btn_y, btn_w, btn_h);
        let valid = !input.trim().is_empty();

        if need_draw {
            need_draw = false;
            surf.fill_rect(0, 0, w, h, tok.canvas);
            let card_h = (h - footer_h - pad * 2).max(sp(80, scale));
            draw_card(&mut surf, pad, pad, w - pad * 2, card_h, scale, tok);

            let ix = pad + sp(14, scale);
            let iw = w - pad * 2 - sp(28, scale);
            let iy = pad + sp(14, scale);
            let (a, _, lh) = text.line_metrics(12.5, scale, FontRole::UiBold);
            let el_lbl = text.elide_right(prompt_label, iw, 12.5, scale, FontRole::UiBold);
            surf.draw_text(text, ix, iy + a, ix + iw, &el_lbl, 12.5, scale, FontRole::UiBold, tok.text);

            let inp_r = Rect::new(ix, iy + lh + sp(12, scale), iw, sp(34, scale));
            draw_text_input_box(
                &mut surf,
                text,
                inp_r,
                &input,
                "/path/to/theme.nfua-theme.json",
                true,
                false,
                None,
                tok,
                scale,
            );

            let (ha, _, _) = text.line_metrics(10.5, scale, FontRole::UiRegular);
            surf.draw_text(
                text,
                ix,
                inp_r.y + inp_r.h + sp(10, scale) + ha,
                ix + iw,
                i18n::tr("Press Enter or OK to confirm."),
                10.5,
                scale,
                FontRole::UiRegular,
                tok.muted,
            );

            surf.fill_rect(0, h - footer_h, w, footer_h, tok.sidebar);
            surf.fill_rect(0, h - footer_h, w, t1, tok.border);
            draw_pill_button(&mut surf, text, ok_r, i18n::t(MsgKey::Ok), tok, scale, hover_btn == 1, valid, valid, None, 0, h, false);
            draw_pill_button(&mut surf, text, cancel_r, i18n::t(MsgKey::Cancel), tok, scale, hover_btn == 2, false, true, None, 0, h, false);

            let _ = surf.present(conn, win, gc, depth);
            if !mapped {
                let _ = conn.map_window(win);
                let _ = surf.present(conn, win, gc, depth);
                mapped = true;
            }
            let _ = conn.flush();
        }

        while let Ok(Some(ev)) = conn.poll_for_event() {
            if crate::keytext::is_keymap_change(&ev) {
                text_km = TextKeymap::from_connection(conn);
                continue;
            }
            match ev {
                Event::Expose(ex) if ex.window == win => {
                    let _ = surf.present(conn, win, gc, depth);
                    let _ = conn.flush();
                }
                Event::ClientMessage(cm) if cm.window == win && cm.data.as_data32()[0] == wm_delete => {
                    break 'dlg;
                }
                Event::MotionNotify(m) if m.event == win => {
                    let (mx, my) = (m.event_x as i32, m.event_y as i32);
                    let nh = if ok_r.contains(mx, my) { 1 } else if cancel_r.contains(mx, my) { 2 } else { 0 };
                    if nh != hover_btn {
                        hover_btn = nh;
                        need_draw = true;
                    }
                }
                Event::ButtonRelease(b) if b.event == win && b.detail == 1 => {
                    let (mx, my) = (b.event_x as i32, b.event_y as i32);
                    if ok_r.contains(mx, my) && valid {
                        result = Some(input.trim().to_string());
                        break 'dlg;
                    } else if cancel_r.contains(mx, my) {
                        break 'dlg;
                    }
                }
                Event::KeyPress(k) if k.event == win => {
                    let kc = k.detail;
                    let sym0 = pkeys.group0_keysym(kc);
                    if pkeys.is_keycode(kc, XK_ESCAPE) {
                        break 'dlg;
                    } else if pkeys.is_keycode(kc, XK_RETURN) || sym0 == XK_KP_ENTER {
                        if valid {
                            result = Some(input.trim().to_string());
                            break 'dlg;
                        }
                    } else if sym0 == XK_BACKSPACE {
                        if input.pop().is_some() {
                            need_draw = true;
                        }
                    } else if let Some(ch) = text_km.typed_char(kc, u16::from(k.state)) {
                        if !ch.is_control() && input.chars().count() < 512 {
                            input.push(ch);
                            need_draw = true;
                        }
                    }
                }
                _ => {}
            }
        }
        if need_draw {
            continue;
        }
        let xfd = conn.stream().as_raw_fd();
        let mut pfd = libc::pollfd {
            fd: xfd,
            events: libc::POLLIN,
            revents: 0,
        };
        unsafe {
            libc::poll(&mut pfd, 1, 100);
        }
    }

    surf.release(conn);
    let _ = conn.destroy_window(win);
    let _ = conn.free_gc(gc);
    let _ = conn.flush();
    result
}

#[allow(clippy::too_many_arguments)]
fn pick_theme_import_path(
    conn: &RustConnection,
    screen_num: usize,
    parent: Window,
    text: &mut TextEngine,
    scale: f32,
    tok: &ModernTokens,
) -> Option<PathBuf> {
    if is_external_spawn_blocked() {
        return None;
    }
    let start_dir = paths::home_dir();
    let mut cmd = Command::new("nfua-filedialog");
    cmd.args([
        "--open",
        "--title",
        i18n::tr("Import NFUA Theme"),
        "--dir",
        &start_dir.to_string_lossy(),
        "--filter",
        "NFUA Theme (*.nfua-theme.json)|*.nfua-theme.json;*.json",
    ]);
    match cmd.stdin(Stdio::null()).stderr(Stdio::null()).output() {
        Ok(out) => {
            if !out.status.success() {
                return None;
            }
            let s = String::from_utf8_lossy(&out.stdout).trim().to_string();
            (!s.is_empty()).then(|| PathBuf::from(s))
        }
        Err(_) => {
            let init = start_dir.join("theme.nfua-theme.json").to_string_lossy().into_owned();
            show_path_input_dialog(
                conn,
                screen_num,
                parent,
                text,
                scale,
                i18n::tr("Import Theme"),
                i18n::tr("Enter path to .nfua-theme.json file"),
                &init,
                tok,
            )
            .map(PathBuf::from)
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn pick_theme_export_path(
    conn: &RustConnection,
    screen_num: usize,
    parent: Window,
    text: &mut TextEngine,
    scale: f32,
    theme_id: &str,
    tok: &ModernTokens,
) -> Option<PathBuf> {
    if is_external_spawn_blocked() {
        return None;
    }
    let start_dir = paths::home_dir();
    let def_name = format!(
        "{}{}",
        if theme_id.is_empty() { "custom-theme" } else { theme_id },
        themes_gallery::THEME_FILE_EXT
    );
    let ensure_ext = |raw: &str| -> Option<PathBuf> {
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            return None;
        }
        let s = if trimmed.ends_with(themes_gallery::THEME_FILE_EXT) {
            trimmed.to_string()
        } else {
            format!("{trimmed}{}", themes_gallery::THEME_FILE_EXT)
        };
        Some(PathBuf::from(s))
    };
    let mut cmd = Command::new("nfua-filedialog");
    cmd.args([
        "--save",
        "--title",
        i18n::tr("Export NFUA Theme"),
        "--dir",
        &start_dir.to_string_lossy(),
        "--name",
        &def_name,
        "--filter",
        "NFUA Theme (*.nfua-theme.json)|*.nfua-theme.json",
    ]);
    match cmd.stdin(Stdio::null()).stderr(Stdio::null()).output() {
        Ok(out) => {
            if !out.status.success() {
                return None;
            }
            let line = String::from_utf8_lossy(&out.stdout)
                .lines()
                .next()
                .unwrap_or("")
                .to_string();
            ensure_ext(&line)
        }
        Err(_) => {
            let init = start_dir.join(&def_name).to_string_lossy().into_owned();
            show_path_input_dialog(
                conn,
                screen_num,
                parent,
                text,
                scale,
                i18n::tr("Export Theme"),
                i18n::tr("Save .nfua-theme.json file to"),
                &init,
                tok,
            )
            .and_then(|s| ensure_ext(&s))
        }
    }
}

// ---------------------------------------------------------------------------
// Public Interactive Window Entry Points + Deterministic Screenshot Helper
// ---------------------------------------------------------------------------

fn write_surface_png(surf: &ShmSurface, out_path: &Path) -> Result<(), String> {
    if let Some(parent) = out_path.parent() {
        if !parent.as_os_str().is_empty() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
    }
    let w = surf.width();
    let h = surf.height();
    let file = File::create(out_path).map_err(|e| e.to_string())?;
    let mut enc = png::Encoder::new(BufWriter::new(file), w, h);
    enc.set_color(png::ColorType::Rgba);
    enc.set_depth(png::BitDepth::Eight);
    let mut writer = enc.write_header().map_err(|e| e.to_string())?;
    let src = surf.pixels();
    let mut rgba = vec![0u8; (w as usize) * (h as usize) * 4];
    for (s, d) in src.as_chunks::<4>().0.iter().zip(rgba.as_chunks_mut::<4>().0.iter_mut()) {
        d[0] = s[2];
        d[1] = s[1];
        d[2] = s[0];
        d[3] = 255;
    }
    writer.write_image_data(&rgba).map_err(|e| e.to_string())
}

/// Render an offscreen deterministic screenshot of any `Personalization` tab (`0..5`) to `out_path`.
#[cfg(test)]
fn save_offscreen_tab_png(
    text: &mut TextEngine,
    st: &PersonalizeState,
    scale: f32,
    tab: usize,
    out_path: &Path,
) -> Result<(), String> {
    let w = sp(STUDIO_W_LPX, scale) as u32;
    let h = sp(STUDIO_H_LPX, scale) as u32;
    let mut surf = ShmSurface::new_offscreen(w, h);
    let mut thumbs = HashMap::new();
    let _ = render_personalize_frame(&mut surf, text, st, &mut thumbs, scale, 0, tab, None, None);
    write_surface_png(&surf, out_path)
}

/// Render a deterministic screenshot of the `Personalization` dialog to `out_path`.
pub fn save_personalize_png(
    conn: &RustConnection,
    text: &mut TextEngine,
    st: &PersonalizeState,
    scale: f32,
    out_path: &Path,
) -> Result<(), String> {
    let w = sp(STUDIO_W_LPX, scale) as u32;
    let h = sp(STUDIO_H_LPX, scale) as u32;
    let mut surf = ShmSurface::new(conn);
    surf.ensure_size(conn, w, h);
    let mut thumbs = HashMap::new();
    let _ = render_personalize_frame(&mut surf, text, st, &mut thumbs, scale, 0, 0, None, None);
    let res = write_surface_png(&surf, out_path);
    surf.release(conn);
    res
}

/// Applies a click on a plain setting control (pills, swatches, toggles) to `st`, writing its
/// config key at once. Returns `Some(desktop_changed)` when handled, `None` for controls that open
/// a dialog, a dropdown, another app, or switch tabs.
fn apply_setting_hit(st: &mut PersonalizeState, hid: HitId) -> Option<bool> {
    let desktop_changed = match hid {
        HitId::ThemeFilter(filter) => {
            st.set_theme_filter(filter);
            false
        }
        HitId::ThemeCard(idx) => {
            let preset = all_themes().get(idx)?;
            let _ = st.apply_theme_preset(preset);
            true
        }
        HitId::ThemesSaveCurrent => {
            if let Err(e) = st.save_current_as_custom() {
                st.status_msg = format!("{}: {e}", i18n::tr("Save failed"));
            }
            false
        }
        HitId::ThemesCommunityLink => {
            st.open_community_themes();
            false
        }
        HitId::CustomThemeCard(idx) => {
            let custom = st.user_themes.get(idx)?.clone();
            let _ = st.apply_custom_theme(&custom);
            true
        }
        HitId::CustomThemeDelete(idx) => {
            let _ = st.delete_custom_theme(idx);
            false
        }
        HitId::BgSwatch(idx) => {
            st.set_bg_color(BG_COLORS.get(idx)?);
            true
        }
        HitId::PictureThumb(idx) => {
            let p = st.avail_pictures.get(idx)?.clone();
            st.set_picture(&p.to_string_lossy());
            true
        }
        HitId::HueShift(idx) => {
            st.set_hue_shift(HUE_SHIFT_MODES.get(idx)?.0);
            true
        }
        HitId::SlideShuffle => {
            st.set_slide_shuffle(!st.slide_shuffle);
            true
        }
        HitId::BgMode(idx) => {
            st.set_wp_mode(WP_MODES.get(idx)?.0);
            true
        }
        HitId::LivePreset(idx) => {
            st.set_live_mode(LIVE_PRESETS.get(idx)?.0);
            true
        }
        HitId::LiveSpeed(idx) => {
            st.set_live_speed(LIVE_SPEEDS.get(idx)?.0);
            true
        }
        HitId::LiveColor(idx) => {
            st.set_live_color(LIVE_COLORS.get(idx)?.0);
            true
        }
        HitId::LiveFps(idx) => {
            st.choose_preset_live_fps(LIVE_FPS_CAPS.get(idx)?.0);
            true
        }
        HitId::LiveFpsCustom | HitId::LiveFpsField => {
            if st.fps_edit.is_none() {
                st.open_custom_live_fps();
            }
            false
        }
        HitId::LiveFpsDec | HitId::LiveFpsInc => {
            st.step_live_fps(if hid == HitId::LiveFpsInc { 1 } else { -1 });
            true
        }
        HitId::PauseCovered => {
            st.set_pause_on_covered(!st.pause_on_covered);
            true
        }
        HitId::PauseBattery => {
            st.set_pause_on_battery(!st.pause_on_battery);
            true
        }
        HitId::ColorMode(idx) => {
            st.set_color_mode(idx);
            true
        }
        HitId::ShellMode(idx) => {
            st.set_shell_mode(if idx == 0 { ThemeMode::Light } else { ThemeMode::Dark });
            true
        }
        HitId::AppsMode(idx) => {
            st.set_apps_mode(if idx == 0 { ThemeMode::Light } else { ThemeMode::Dark });
            true
        }
        HitId::PaletteTarget(tgt) => {
            st.set_palette_target(tgt);
            false
        }
        HitId::PaletteSwatch(idx) => {
            st.pick_palette_color(Some(PALETTE_SWATCHES.get(idx)?));
            true
        }
        HitId::PaletteFollow => {
            st.pick_palette_color(Some("follow"));
            true
        }
        HitId::PaletteReset => {
            st.pick_palette_color(None);
            true
        }
        HitId::UiStyle(idx) => {
            st.set_ui_style(SHELL_UI_STYLES.get(idx).map_or(UiStyle::Classic, |(s, _)| *s));
            true
        }
        HitId::CornerSize(idx) => {
            st.set_corner_radius(CORNER_SIZES.get(idx)?.0);
            false
        }
        HitId::StartLayout(idx) => {
            st.set_startmenu_layout(START_MENU_LAYOUTS.get(idx)?.0);
            false
        }
        HitId::AccentOnBars => {
            st.set_accent_on_bars(!st.accent_on_bars());
            false
        }
        HitId::ButtonsLeft => {
            st.set_buttons_left(st.frames_button_side != "left");
            false
        }
        HitId::ButtonStyle(idx) => {
            st.set_button_style(BUTTON_STYLES.get(idx)?.0);
            false
        }
        HitId::WindowPhysics(idx) => {
            st.set_window_physics(WINDOW_PHYSICS_MODES.get(idx)?.0);
            false
        }
        HitId::TaskbarStyle(idx) => {
            st.set_taskbar_style(if idx == 0 { "classic" } else { "modern" });
            false
        }
        HitId::TaskbarAlign(idx) => {
            st.set_taskbar_alignment(TASKBAR_ALIGNMENTS.get(idx)?.0);
            false
        }
        HitId::ShowIcons => {
            st.set_show_icons(!st.show_icons);
            true
        }
        HitId::AutoArrange => {
            st.set_auto_arrange(!st.auto_arrange);
            true
        }
        HitId::AlignGrid => {
            st.set_align_to_grid(!st.align_to_grid);
            true
        }
        HitId::FolderStyle(idx) => {
            st.set_folder_style(FOLDER_STYLES.get(idx)?.0);
            true
        }
        _ => return None,
    };
    Some(desktop_changed)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum CreatorAction {
    Redraw,
    Close,
    SavedAndApplied,
    Export,
}

fn apply_creator_hit(
    st: &mut PersonalizeState,
    cr: &mut ThemeCreatorState,
    hid: HitId,
) -> Option<CreatorAction> {
    match hid {
        HitId::CreatorCancel => Some(CreatorAction::Close),
        HitId::CreatorNameField => {
            cr.focus_name();
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorHexField => {
            cr.focus_hex();
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorMode(idx) => {
            cr.set_dark_mode(idx == 0);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorCorners(idx) => {
            cr.set_rounded_corners(idx == 0);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorColorSlot(idx) => {
            let slot = *CreatorColorSlot::ALL.get(idx)?;
            cr.select_slot(slot);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorSwatch(idx) => {
            let hex = *cr.slot_swatches().get(idx)?;
            cr.set_slot_hex(cr.active_color_slot, hex);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorWpMode(idx) => {
            let mode = match idx {
                0 => "live",
                1 => "static",
                _ => "color",
            };
            cr.set_wallpaper_mode(mode);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorWpScene(idx) => {
            let (scene, _) = CREATOR_LIVE_SCENES.get(idx)?;
            cr.set_live_scene(scene);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorWpColor(idx) => {
            let (ck, _, _) = LIVE_COLORS.get(idx)?;
            cr.set_live_color(ck);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorWpAsset(idx) => {
            let (file, _) = CREATOR_STATIC_ASSETS.get(idx)?;
            cr.set_static_asset(file);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorWpSolid(idx) => {
            let hex = CREATOR_SOLID_COLORS.get(idx)?;
            cr.set_solid_color(hex);
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorAutoFixInk => {
            cr.auto_fix_ink();
            Some(CreatorAction::Redraw)
        }
        HitId::CreatorSaveApply => {
            cr.refresh_slug();
            match st.save_and_apply_custom_theme(cr.theme.clone()) {
                Ok(_) => Some(CreatorAction::SavedAndApplied),
                Err(e) => {
                    cr.status_msg = e;
                    cr.is_error = true;
                    Some(CreatorAction::Redraw)
                }
            }
        }
        HitId::CreatorExport => Some(CreatorAction::Export),
        _ => None,
    }
}

/// Callback events emitted by [`show_personalize_dialog`] to the hosting desktop window.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PersonalizeEvent {
    /// Desktop wallpaper, icon size/flags, or theme changed on disk -> reload & repaint live.
    DesktopChanged,
    /// Parent desktop window received an `Expose` event while the dialog was open -> re-present.
    RepaintParent,
}

/// Open the built-in `Personalization` dialog inside `nfua-desktop-rs`.
#[allow(clippy::too_many_arguments)]
pub fn show_personalize_dialog(
    conn: &RustConnection,
    screen_num: usize,
    parent: Option<Window>,
    text: &mut TextEngine,
    scale: f32,
    on_event: &mut dyn FnMut(PersonalizeEvent, &mut TextEngine),
) {
    let mut st = PersonalizeState::load();
    let screen = &conn.setup().roots[screen_num];
    let w_req = sp(STUDIO_W_LPX, scale) as u32;
    let h_req = sp(STUDIO_H_LPX, scale) as u32;
    let min_w = sp(STUDIO_MIN_W_LPX, scale) as u32;
    let min_h = sp(STUDIO_MIN_H_LPX, scale) as u32;
    let cx = (screen.width_in_pixels as i32 - w_req as i32) / 2;
    let cy = (screen.height_in_pixels as i32 - h_req as i32) / 2;
    let (x, y, mut cw, mut ch) =
        window_geom::clamp_client_to_workarea(conn, screen_num, cx, cy, w_req, h_req, min_w, min_h);

    let Ok(zfw) = window_geom::create_zero_flicker_window(
        conn,
        screen_num,
        x,
        y,
        cw,
        ch,
        min_w,
        min_h,
        None,
        EventMask::EXPOSURE
            | EventMask::KEY_PRESS
            | EventMask::BUTTON_PRESS
            | EventMask::BUTTON_RELEASE
            | EventMask::POINTER_MOTION
            | EventMask::STRUCTURE_NOTIFY,
    ) else {
        return;
    };
    let win = zfw.window;
    let gc = zfw.gc;
    let depth = zfw.depth;
    let wm_delete = zfw.wm_delete_window;
    window_geom::set_window_title(conn, win, i18n::t(MsgKey::Personalize));
    window_geom::set_wm_class(conn, win, PERSONALIZE_WM_INSTANCE, "NfuaDesktopPersonalize");
    set_personalize_icon(conn, win);
    if let Some(p) = parent {
        let _ = conn.change_property32(
            PropMode::REPLACE,
            win,
            AtomEnum::WM_TRANSIENT_FOR,
            AtomEnum::WINDOW,
            &[p],
        );
    }

    let mut surf = ShmSurface::new(conn);
    surf.ensure_size(conn, cw, ch);
    let mut cursors = CursorManager::new(conn, screen_num, scale);
    let pkeys = PhysicalKeys::from_connection(conn);
    crate::keytext::announce_xkb(conn);
    let mut text_km = TextKeymap::from_connection(conn);
    let mut wheel = WheelCoalescer::new();
    let mut thumbs: HashMap<PathBuf, Option<IconPixmap>> = HashMap::new();

    let mut scroll_y: i32 = 0;
    let mut tab: usize = 0;
    let mut hover: Option<HitId> = None;
    let mut open_dd: Option<OpenDropdown> = None;
    let mut creator: Option<ThemeCreatorState> = None;
    let mut last_render = RenderOut {
        hits: Vec::new(),
        content_h: ch as i32,
        sb_track: None,
        sb_thumb: None,
    };
    let mut dragging_sb: Option<(i32, i32)> = None;
    let mut mapped = false;
    let mut need_draw = true;
    let locale_path = i18n::locale_file();
    let mut locale_mtime = fs::metadata(&locale_path).and_then(|m| m.modified()).ok();
    let mut last_locale_check = std::time::Instant::now();

    'dlg: loop {
        if last_locale_check.elapsed() >= Duration::from_secs(1) {
            last_locale_check = std::time::Instant::now();
            let cur_mtime = fs::metadata(&locale_path).and_then(|m| m.modified()).ok();
            if cur_mtime != locale_mtime {
                locale_mtime = cur_mtime;
                let _ = i18n::reload_active_locale();
                window_geom::set_window_title(conn, win, i18n::t(MsgKey::Personalize));
                need_draw = true;
            }
        }
        let footer_h = sp(FOOTER_LPX, scale);
        let view_h = (ch as i32 - footer_h).max(sp(80, scale));
        let max_scroll = (last_render.content_h - view_h).max(0);
        scroll_y = scroll_y.clamp(0, max_scroll);

        if need_draw {
            need_draw = false;
            surf.ensure_size(conn, cw, ch);
            last_render = render_personalize_frame_with_creator(
                &mut surf,
                text,
                &st,
                &mut thumbs,
                scale,
                scroll_y,
                tab,
                hover,
                open_dd.as_ref(),
                creator.as_ref(),
            );
            let _ = surf.present(conn, win, gc, depth);
            if !mapped {
                let _ = conn.map_window(win);
                let _ = surf.present(conn, win, gc, depth);
                mapped = true;
            }
            let _ = conn.flush();
        }

        let mut pending_motion: Option<(i32, i32)> = None;
        while let Ok(Some(ev)) = conn.poll_for_event() {
            if crate::keytext::is_keymap_change(&ev) {
                text_km = TextKeymap::from_connection(conn);
                continue;
            }
            match ev {
                Event::Expose(ex) => {
                    if ex.window == win {
                        let _ = surf.present(conn, win, gc, depth);
                        let _ = conn.flush();
                    } else if parent == Some(ex.window) {
                        on_event(PersonalizeEvent::RepaintParent, text);
                    }
                }
                Event::ConfigureNotify(cfg) if cfg.window == win => {
                    let nw = (cfg.width as u32).max(1);
                    let nh = (cfg.height as u32).max(1);
                    if nw != cw || nh != ch {
                        cw = nw;
                        ch = nh;
                        open_dd = None;
                        need_draw = true;
                    }
                }
                Event::ClientMessage(cm) if cm.window == win && cm.data.as_data32()[0] == wm_delete => {
                    break 'dlg;
                }
                Event::MotionNotify(m) if m.event == win => {
                    pending_motion = Some((m.event_x as i32, m.event_y as i32));
                }
                Event::ButtonPress(b) if b.event == win => {
                    let (mx, my) = (b.event_x as i32, b.event_y as i32);
                    if let Some(dir) = WheelCoalescer::dir_from_button(b.detail) {
                        let _ = &mut wheel;
                        open_dd = None;
                        // dir > 0 = wheel UP (Button 4) -> scroll up (-step);
                        // dir < 0 = wheel DOWN (Button 5) -> scroll down (+step).
                        // Process every event so system 3x scroll bursts (nfua-scroll) apply at full 3x speed.
                        let step = sp(38, scale);
                        let max_s = (last_render.content_h - view_h).max(0);
                        scroll_y = (scroll_y + if dir > 0 { -step } else { step }).clamp(0, max_s);
                        need_draw = true;
                    } else if b.detail == 1 {
                        if let Some(thumb) = last_render.sb_thumb {
                            if thumb.contains(mx, my) {
                                dragging_sb = Some((my, scroll_y));
                                continue;
                            }
                        }
                        if let Some(track) = last_render.sb_track {
                            if track.contains(mx, my) {
                                let max_s = (last_render.content_h - view_h).max(0);
                                let frac = ((my - track.y) as f32 / track.h.max(1) as f32).clamp(0.0, 1.0);
                                scroll_y = (frac * max_s as f32).round() as i32;
                                need_draw = true;
                                continue;
                            }
                        }
                    }
                }
                Event::ButtonRelease(b) if b.event == win && b.detail == 1 => {
                    if dragging_sb.take().is_some() {
                        continue;
                    }
                    let (mx, my) = (b.event_x as i32, b.event_y as i32);
                    // Search hits in reverse so popup overlay options win over underlying widgets!
                    let hit = last_render
                        .hits
                        .iter()
                        .rev()
                        .find(|(_, r)| r.contains(mx, my))
                        .map(|(id, r)| (*id, *r));

                    if open_dd.is_some() {
                        match hit {
                            Some((HitId::PopupOption(kind, idx), _)) => {
                                open_dd = None;
                                match kind {
                                    DropdownKind::WpStyle => {
                                        if let Some((k, _)) = WP_STYLES.get(idx) {
                                            st.set_wp_style(k);
                                            on_event(PersonalizeEvent::DesktopChanged, text);
                                        }
                                    }
                                    DropdownKind::SlideInterval => {
                                        if let Some((m, _)) = SLIDE_INTERVALS.get(idx) {
                                            st.set_slide_interval(*m);
                                            on_event(PersonalizeEvent::DesktopChanged, text);
                                        }
                                    }
                                    DropdownKind::IconSize => {
                                        if let Some((px, _)) = ICON_SIZES.get(idx) {
                                            st.set_icon_size(*px);
                                            on_event(PersonalizeEvent::DesktopChanged, text);
                                        }
                                    }
                                }
                                need_draw = true;
                                continue;
                            }
                            _ => {
                                open_dd = None;
                                need_draw = true;
                                continue;
                            }
                        }
                    }

                    // Clicking anywhere outside the custom FPS field commits what was typed.
                    if st.fps_edit.is_some()
                        && !matches!(
                            hit,
                            Some((HitId::LiveFpsField | HitId::LiveFpsDec | HitId::LiveFpsInc, _))
                        )
                    {
                        if st.commit_fps_edit() {
                            on_event(PersonalizeEvent::DesktopChanged, text);
                        }
                        need_draw = true;
                    }

                    let Some((hid, hrect)) = hit else {
                        if let Some(ref mut cr) = creator {
                            cr.focused_field = None;
                            need_draw = true;
                        }
                        continue;
                    };
                    if let Some(ref mut cr) = creator {
                        if !matches!(hid, HitId::CreatorNameField | HitId::CreatorHexField) {
                            cr.focused_field = None;
                        }
                        if let Some(act) = apply_creator_hit(&mut st, cr, hid) {
                            match act {
                                CreatorAction::Redraw => {}
                                CreatorAction::Close => {
                                    creator = None;
                                    hover = None;
                                }
                                CreatorAction::SavedAndApplied => {
                                    creator = None;
                                    hover = None;
                                    on_event(PersonalizeEvent::DesktopChanged, text);
                                }
                                CreatorAction::Export => {
                                    cr.refresh_slug();
                                    if let Err(e) = themes_gallery::validate_custom_theme(&cr.theme) {
                                        cr.status_msg = e;
                                        cr.is_error = true;
                                    } else {
                                        let tok = resolve_studio_tokens(&st);
                                        if let Some(dst) = pick_theme_export_path(
                                            conn,
                                            screen_num,
                                            win,
                                            text,
                                            scale,
                                            &cr.theme.id,
                                            &tok,
                                        ) {
                                            if let Err(e) = cr.export_to_path(&dst) {
                                                cr.status_msg = e;
                                                cr.is_error = true;
                                            }
                                        }
                                    }
                                }
                            }
                            need_draw = true;
                        }
                        continue;
                    }
                    if let Some(changed) = apply_setting_hit(&mut st, hid) {
                        if changed {
                            on_event(PersonalizeEvent::DesktopChanged, text);
                        }
                        need_draw = true;
                        continue;
                    }
                    match hid {
                        HitId::CloseBtn => break 'dlg,
                        HitId::ThemesCreateOpen => {
                            creator = Some(ThemeCreatorState::from_current(&st));
                            hover = None;
                            need_draw = true;
                        }
                        HitId::ThemesImport => {
                            let tok = resolve_studio_tokens(&st);
                            if let Some(src) = pick_theme_import_path(conn, screen_num, win, text, scale, &tok) {
                                match st.import_and_apply_theme_file(&src) {
                                    Ok(_) => on_event(PersonalizeEvent::DesktopChanged, text),
                                    Err(e) => st.status_msg = format!("{}: {e}", i18n::tr("Import failed")),
                                }
                                need_draw = true;
                            }
                        }
                        HitId::Tab(idx) => {
                            if idx != tab {
                                tab = idx;
                                scroll_y = 0;
                                hover = None;
                            }
                            need_draw = true;
                        }
                        HitId::Dropdown(kind) => {
                            let (opts, sel) = match kind {
                                DropdownKind::WpStyle => (
                                    WP_STYLES.iter().map(|(_, l)| i18n::tr(l).to_string()).collect(),
                                    WP_STYLES
                                        .iter()
                                        .position(|(k, _)| *k == st.wp_style.as_str())
                                        .unwrap_or(0),
                                ),
                                DropdownKind::SlideInterval => (
                                    SLIDE_INTERVALS.iter().map(|(_, l)| i18n::tr(l).to_string()).collect(),
                                    SLIDE_INTERVALS
                                        .iter()
                                        .position(|(m, _)| *m == st.slide_interval_min)
                                        .unwrap_or(2),
                                ),
                                DropdownKind::IconSize => (
                                    ICON_SIZES.iter().map(|(_, l)| i18n::tr(l).to_string()).collect(),
                                    ICON_SIZES
                                        .iter()
                                        .position(|(px, _)| *px == st.icon_size)
                                        .unwrap_or(1),
                                ),
                            };
                            open_dd = Some(OpenDropdown {
                                kind,
                                anchor: hrect,
                                options: opts,
                                selected: sel,
                            });
                            need_draw = true;
                        }
                        HitId::PopupOption(_, _) => {}
                        HitId::BgCustomColor => {
                            let tok = resolve_studio_tokens(&st);
                            let mut noop = || {};
                            if let Some(hex) = show_hex_color_dialog(
                                conn,
                                screen_num,
                                win,
                                text,
                                scale,
                                i18n::tr("Pick a background color"),
                                &st.wp_color,
                                &tok,
                                &mut noop,
                            ) {
                                st.set_bg_color(&hex);
                                on_event(PersonalizeEvent::DesktopChanged, text);
                            }
                            need_draw = true;
                        }
                        HitId::PictureBrowse => {
                            let start = Path::new(&st.wp_image)
                                .parent()
                                .map(|p| p.to_string_lossy().to_string())
                                .unwrap_or_else(|| {
                                    paths::home_dir().join("Pictures").to_string_lossy().to_string()
                                });
                            if let Some(picked) = pick_path_via_filedialog(false, &start) {
                                st.set_picture(&picked);
                                on_event(PersonalizeEvent::DesktopChanged, text);
                                need_draw = true;
                            }
                        }
                        HitId::SlideBrowseFolder => {
                            let start = if !st.slide_folder.is_empty() {
                                st.slide_folder.clone()
                            } else {
                                paths::home_dir().join("Pictures").to_string_lossy().to_string()
                            };
                            if let Some(folder) = pick_path_via_filedialog(true, &start) {
                                st.set_slide_folder(&folder);
                                on_event(PersonalizeEvent::DesktopChanged, text);
                                need_draw = true;
                            }
                        }
                        HitId::SlideNext => {
                            if !is_external_spawn_blocked() {
                                let _ = ipc::ask(&crate::socket_path(), "nextbg", Duration::from_millis(200));
                            }
                            on_event(PersonalizeEvent::DesktopChanged, text);
                            need_draw = true;
                        }
                        HitId::PaletteCustom => {
                            let init = st
                                .target_current_color()
                                .unwrap_or_else(|| st.accent.clone());
                            let title = format!("{} {}", i18n::t(MsgKey::Custom), st.palette_target.label().to_lowercase());
                            let tok = resolve_studio_tokens(&st);
                            let mut noop = || {};
                            if let Some(hex) = show_hex_color_dialog(
                                conn,
                                screen_num,
                                win,
                                text,
                                scale,
                                &title,
                                &init,
                                &tok,
                                &mut noop,
                            ) {
                                st.pick_palette_color(Some(&hex));
                                on_event(PersonalizeEvent::DesktopChanged, text);
                            }
                            need_draw = true;
                        }
                        HitId::MoreColorSettings => {
                            spawn_detached_safe("nfua-settings", &["--page", "colours"]);
                        }
                        HitId::DesktopIconSettings => {
                            let mut noop = || {};
                            if show_icon_settings_dialog(
                                conn,
                                screen_num,
                                win,
                                text,
                                scale,
                                &mut st,
                                &mut noop,
                            ) {
                                on_event(PersonalizeEvent::DesktopChanged, text);
                            }
                            need_draw = true;
                        }
                        HitId::FooterLink(idx) => match idx {
                            0 => spawn_detached_safe("nfua-studio", &[]),
                            1 => spawn_detached_safe("nfua-settings", &["--page", "start"]),
                            _ => spawn_detached_safe("nfua-settings", &["--page", "lockscreen"]),
                        },
                        _ => {}
                    }
                }
                Event::KeyPress(k) if k.event == win && creator.is_some() => {
                    let kc = k.detail;
                    let sym0 = pkeys.group0_keysym(kc);
                    let state = u16::from(k.state);
                    let mut close_creator = false;
                    if let Some(ref mut cr) = creator {
                        if pkeys.is_keycode(kc, XK_ESCAPE) {
                            if cr.focused_field.take().is_none() {
                                close_creator = true;
                            }
                        } else if pkeys.is_keycode(kc, XK_RETURN) || sym0 == XK_KP_ENTER {
                            cr.focused_field = None;
                        } else if pkeys.is_keycode(kc, XK_TAB) {
                            cr.focused_field = match cr.focused_field {
                                Some(CreatorTextField::Name) => {
                                    cr.hex_buf = cr.slot_hex(cr.active_color_slot);
                                    Some(cr.active_color_slot.text_field())
                                }
                                Some(_) => Some(CreatorTextField::Name),
                                None => Some(CreatorTextField::Name),
                            };
                        } else if let Some(field) = cr.focused_field {
                            if sym0 == XK_BACKSPACE {
                                match field {
                                    CreatorTextField::Name => {
                                        cr.backspace_name();
                                    }
                                    _ => {
                                        cr.backspace_hex();
                                    }
                                }
                            } else if let Some(ch) = text_km.typed_char(kc, state) {
                                match field {
                                    CreatorTextField::Name => {
                                        cr.push_name_char(ch);
                                    }
                                    _ => {
                                        cr.push_hex_char(ch);
                                    }
                                }
                            }
                        }
                    }
                    if close_creator {
                        creator = None;
                        hover = None;
                    }
                    need_draw = true;
                }
                Event::KeyPress(k) if k.event == win && st.fps_edit.is_some() => {
                    // Typing into the custom FPS field.
                    let kc = k.detail;
                    let sym0 = pkeys.group0_keysym(kc);
                    let sym_s = pkeys.shifted_keysym(kc, (u16::from(k.state) & 1) != 0);
                    if pkeys.is_keycode(kc, XK_ESCAPE) {
                        st.fps_edit = None;
                    } else if pkeys.is_keycode(kc, XK_RETURN) || sym0 == XK_KP_ENTER {
                        if st.commit_fps_edit() {
                            on_event(PersonalizeEvent::DesktopChanged, text);
                        }
                    } else if pkeys.is_keycode(kc, XK_UP) || pkeys.is_keycode(kc, XK_DOWN) {
                        st.step_live_fps(if pkeys.is_keycode(kc, XK_UP) { 1 } else { -1 });
                        st.fps_edit = Some(st.live_fps.to_string());
                        on_event(PersonalizeEvent::DesktopChanged, text);
                    } else if sym0 == XK_BACKSPACE {
                        st.fps_edit_backspace();
                    } else {
                        let digit = match sym_s {
                            0x30..=0x39 => Some((sym_s as u8) as char),
                            0xffb0..=0xffb9 => Some((b'0' + (sym_s - 0xffb0) as u8) as char),
                            _ => None,
                        };
                        if let Some(c) = digit {
                            st.fps_edit_push(c);
                        }
                    }
                    need_draw = true;
                }
                Event::KeyPress(k) if k.event == win => {
                    let kc = k.detail;
                    if pkeys.is_keycode(kc, XK_ESCAPE) {
                        if open_dd.take().is_some() {
                            need_draw = true;
                        } else {
                            break 'dlg;
                        }
                    } else if open_dd.is_none() {
                        let state = u16::from(k.state);
                        let ctrl = state & 4 != 0;
                        let shift = state & 1 != 0;
                        let sym = pkeys.group0_keysym(kc);
                        let next = if pkeys.is_keycode(kc, XK_TAB) && ctrl {
                            Some(step_tab(tab, if shift { -1 } else { 1 }))
                        } else if pkeys.is_keycode(kc, XK_LEFT) {
                            Some(step_tab(tab, -1))
                        } else if pkeys.is_keycode(kc, XK_RIGHT) {
                            Some(step_tab(tab, 1))
                        } else {
                            match sym {
                                0x31..=0x35 => Some((sym - 0x31) as usize),
                                0xffb1..=0xffb5 => Some((sym - 0xffb1) as usize),
                                _ => None,
                            }
                        };
                        if let Some(nt) = next {
                            if nt != tab {
                                tab = nt;
                                scroll_y = 0;
                                hover = None;
                                need_draw = true;
                            }
                        }
                    } else if let Some(ref mut dd) = open_dd {
                        if pkeys.is_keycode(kc, XK_UP) {
                            dd.selected = dd.selected.saturating_sub(1);
                            need_draw = true;
                        } else if pkeys.is_keycode(kc, XK_DOWN) {
                            dd.selected = (dd.selected + 1).min(dd.options.len().saturating_sub(1));
                            need_draw = true;
                        } else if pkeys.is_keycode(kc, XK_RETURN) || pkeys.group0_keysym(kc) == XK_KP_ENTER {
                            let kind = dd.kind;
                            let idx = dd.selected;
                            open_dd = None;
                            match kind {
                                DropdownKind::WpStyle => {
                                    if let Some((k, _)) = WP_STYLES.get(idx) {
                                        st.set_wp_style(k);
                                        on_event(PersonalizeEvent::DesktopChanged, text);
                                    }
                                }
                                DropdownKind::SlideInterval => {
                                    if let Some((m, _)) = SLIDE_INTERVALS.get(idx) {
                                        st.set_slide_interval(*m);
                                        on_event(PersonalizeEvent::DesktopChanged, text);
                                    }
                                }
                                DropdownKind::IconSize => {
                                    if let Some((px, _)) = ICON_SIZES.get(idx) {
                                        st.set_icon_size(*px);
                                        on_event(PersonalizeEvent::DesktopChanged, text);
                                    }
                                }
                            }
                            need_draw = true;
                        }
                    }
                }
                _ => {}
            }
        }

        if let Some((mx, my)) = pending_motion {
            if let Some((drag_y0, start_scroll)) = dragging_sb {
                if let (Some(track), Some(thumb)) = (last_render.sb_track, last_render.sb_thumb) {
                    let max_s = (last_render.content_h - view_h).max(1);
                    let avail = (track.h - thumb.h).max(1);
                    let dy = my - drag_y0;
                    scroll_y = (start_scroll + (dy as i64 * max_s as i64 / avail as i64) as i32)
                        .clamp(0, max_s);
                    need_draw = true;
                }
            } else {
                let nh = last_render
                    .hits
                    .iter()
                    .rev()
                    .find(|(_, r)| r.contains(mx, my))
                    .map(|(id, _)| *id);
                if nh != hover {
                    hover = nh;
                    cursors.set(
                        conn,
                        win,
                        if nh.is_some() {
                            CursorKind::Pointer
                        } else {
                            CursorKind::Arrow
                        },
                    );
                    need_draw = true;
                }
            }
        }

        if need_draw {
            continue;
        }
        let xfd = conn.stream().as_raw_fd();
        let mut pfd = libc::pollfd {
            fd: xfd,
            events: libc::POLLIN,
            revents: 0,
        };
        unsafe {
            libc::poll(&mut pfd, 1, 100);
        }
    }

    cursors.release(conn);
    surf.release(conn);
    let _ = conn.destroy_window(win);
    let _ = conn.free_gc(gc);
    let _ = conn.flush();
    shm_surface::trim_heap();
}

/// Standalone entry point for `nfua-desktop --personalize` (and optional `--personalize-shot FILE`).
pub fn run_personalize_standalone(shot_path: Option<&Path>) -> i32 {
    let Ok((conn, screen_num)) = RustConnection::connect(None) else {
        eprintln!("nfua-desktop: cannot connect to X11 display");
        return 1;
    };
    let scale = detect_scale_strict(Some(&conn), screen_num);
    let mode = match theme::font_smoothing() {
        FontSmoothing::Off => TextMode::HardPixel,
        FontSmoothing::On => TextMode::Smooth,
    };
    let Some(mut text) = TextEngine::new(None) else {
        eprintln!("nfua-desktop: failed to initialize text engine");
        return 1;
    };
    text.set_mode(mode);

    if let Some(out) = shot_path {
        let st = PersonalizeState::load();
        if let Err(e) = save_personalize_png(&conn, &mut text, &st, scale, out) {
            eprintln!("nfua-desktop: personalize shot failed: {e}");
            return 1;
        }
        return 0;
    }

    let mut noop = |_ev: PersonalizeEvent, _text: &mut TextEngine| {};
    show_personalize_dialog(
        &conn,
        screen_num,
        None,
        &mut text,
        scale,
        &mut noop,
    );
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::I18N_TEST_LOCK as ENV_LOCK;

    struct SandboxEnv {
        root: PathBuf,
        old_xdg: Option<String>,
        old_desk: Option<String>,
        old_theme: Option<String>,
        old_accent: Option<String>,
        old_shell_theme: Option<String>,
        old_ui_style: Option<String>,
        old_locale_file: Option<String>,
        old_nfua_lang: Option<String>,
    }

    impl SandboxEnv {
        fn new(tag: &str) -> Self {
            let root = env::temp_dir().join(format!(
                "nfua-rust-lab-pers-{tag}-{}",
                std::process::id()
            ));
            let _ = fs::remove_dir_all(&root);
            fs::create_dir_all(&root).unwrap();
            let old_xdg = env::var("XDG_CONFIG_HOME").ok();
            let old_desk = env::var("NFUA_DESKTOP_CONFIG_DIR").ok();
            let old_theme = env::var("NFUA_SHELL_THEME_FILE").ok();
            let old_accent = env::var("NFUA_SHELL_ACCENT").ok();
            let old_shell_theme = env::var("NFUA_SHELL_THEME").ok();
            let old_ui_style = env::var("NFUA_SHELL_UI_STYLE").ok();
            let old_locale_file = env::var("NFUA_LOCALE_FILE").ok();
            let old_nfua_lang = env::var("NFUA_LANG").ok();
            env::set_var("XDG_CONFIG_HOME", &root);
            env::remove_var("NFUA_DESKTOP_CONFIG_DIR");
            env::set_var("NFUA_SHELL_THEME_FILE", root.join("nfua/shell/theme.json"));
            env::remove_var("NFUA_SHELL_ACCENT");
            env::remove_var("NFUA_SHELL_THEME");
            env::remove_var("NFUA_SHELL_UI_STYLE");
            env::set_var("NFUA_LOCALE_FILE", root.join("nfua/locale.json"));
            env::set_var("NFUA_LANG", "en");
            let _ = i18n::reload_active_locale();
            Self {
                root,
                old_xdg,
                old_desk,
                old_theme,
                old_accent,
                old_shell_theme,
                old_ui_style,
                old_locale_file,
                old_nfua_lang,
            }
        }
    }

    impl Drop for SandboxEnv {
        fn drop(&mut self) {
            match &self.old_xdg {
                Some(v) => env::set_var("XDG_CONFIG_HOME", v),
                None => env::remove_var("XDG_CONFIG_HOME"),
            }
            match &self.old_desk {
                Some(v) => env::set_var("NFUA_DESKTOP_CONFIG_DIR", v),
                None => env::remove_var("NFUA_DESKTOP_CONFIG_DIR"),
            }
            match &self.old_theme {
                Some(v) => env::set_var("NFUA_SHELL_THEME_FILE", v),
                None => env::remove_var("NFUA_SHELL_THEME_FILE"),
            }
            match &self.old_accent {
                Some(v) => env::set_var("NFUA_SHELL_ACCENT", v),
                None => env::remove_var("NFUA_SHELL_ACCENT"),
            }
            match &self.old_shell_theme {
                Some(v) => env::set_var("NFUA_SHELL_THEME", v),
                None => env::remove_var("NFUA_SHELL_THEME"),
            }
            match &self.old_ui_style {
                Some(v) => env::set_var("NFUA_SHELL_UI_STYLE", v),
                None => env::remove_var("NFUA_SHELL_UI_STYLE"),
            }
            match &self.old_locale_file {
                Some(v) => env::set_var("NFUA_LOCALE_FILE", v),
                None => env::remove_var("NFUA_LOCALE_FILE"),
            }
            match &self.old_nfua_lang {
                Some(v) => env::set_var("NFUA_LANG", v),
                None => env::remove_var("NFUA_LANG"),
            }
            let _ = i18n::reload_active_locale();
            let _ = fs::remove_dir_all(&self.root);
        }
    }

    #[test]
    fn test_personalize_frame_renders_tiny_windows_dark_and_light_without_panic() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("tiny");
        let Some(mut text) = TextEngine::new(None) else {
            return; // no fonts on this machine: nothing to render with
        };
        let mut st = PersonalizeState::load();
        for mode in [ThemeMode::Dark, ThemeMode::Light] {
            st.apps_mode = mode;
            for scale in [1.0f32, 2.0] {
                for (w, h) in [(1u32, 1u32), (24, 16), (120, 90), (588, 200)] {
                    let mut surf = ShmSurface::new_offscreen(w, h);
                    let mut thumbs = HashMap::new();
                    for (scroll, tab) in [0, 10_000].into_iter().flat_map(|s| (0..PERSONALIZE_TABS.len()).map(move |t| (s, t))) {
                        let _ = render_personalize_frame(&mut surf, &mut text, &st, &mut thumbs, scale, scroll, tab, None, None);
                    }
                }
            }
        }
    }

    #[test]
    fn test_polyhedra_live_pill_persists_and_reloads() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("polyhedra");
        let idx = LIVE_PRESETS.iter().position(|(k, _)| *k == "polyhedra").expect("Polyhedra pill");
        assert_eq!(LIVE_PRESETS[idx].1, "Polyhedra");
        assert_eq!(LIVE_PRESETS[idx - 1].0, "aurora-silk", "sits right after Aurora Silk");
        let mut st = PersonalizeState::load();
        st.set_live_mode(LIVE_PRESETS[idx].0);
        assert_eq!(st.wp_mode, "live");
        let raw = fs::read_to_string(app_cfg_path("desktop")).unwrap();
        let v: serde_json::Value = serde_json::from_str(&raw).unwrap();
        assert_eq!(v["wallpaper"]["live"], json!("polyhedra"));
        assert_eq!(PersonalizeState::load().live_mode, "polyhedra");
        assert_eq!(
            crate::live_engine::LiveScene::parse("polyhedra", "off"),
            crate::live_engine::LiveScene::Polyhedra
        );
    }

    #[test]
    fn test_live_speed_and_fps_pills_persist_and_reload() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("live-speed");
        let st0 = PersonalizeState::load();
        assert_eq!(st0.live_speed, 0.5, "calm by default");
        assert_eq!(st0.live_fps, 60);
        assert_eq!(LIVE_SPEEDS.map(|(v, _)| v), [0.25, 0.5, 1.0, 2.0]);
        assert_eq!(LIVE_FPS_CAPS.map(|(v, _)| v), [20, 30, 60, 144]);
        let mut st = st0;
        st.set_live_speed(LIVE_SPEEDS[3].0);
        st.set_live_fps(LIVE_FPS_CAPS[3].0);
        let raw = fs::read_to_string(app_cfg_path("desktop")).unwrap();
        let v: serde_json::Value = serde_json::from_str(&raw).unwrap();
        assert_eq!(v["wallpaper"]["live_speed"], json!(2.0));
        assert_eq!(v["wallpaper"]["live_fps"], json!(144));
        let back = PersonalizeState::load();
        assert_eq!((back.live_speed, back.live_fps), (2.0, 144));
        // Out-of-range / junk values are clamped or ignored on load.
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_speed", json!("fast"));
        assert_eq!(PersonalizeState::load().live_speed, 0.5);
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_speed", json!(99));
        assert_eq!(PersonalizeState::load().live_speed, 4.0);
    }

    #[test]
    fn test_custom_live_fps_round_trips_and_clamps() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("live-fps-custom");
        let mut st = PersonalizeState::load();
        assert!(!st.live_fps_custom_active(), "60 FPS preset by default in headless tests");
        for fps in [160, 165, 240, 360, 500, 5] {
            st.set_live_fps(fps);
            let raw = fs::read_to_string(app_cfg_path("desktop")).unwrap();
            let v: serde_json::Value = serde_json::from_str(&raw).unwrap();
            assert_eq!(v["wallpaper"]["live_fps"], json!(fps));
            let back = PersonalizeState::load();
            assert_eq!(back.live_fps, fps);
            assert_eq!(back.live_fps_custom_active(), !is_preset_live_fps(fps), "{fps}");
        }
        // Setter and loader clamp to 5..=500.
        st.set_live_fps(2);
        assert_eq!(st.live_fps, 5);
        st.set_live_fps(9000);
        assert_eq!(st.live_fps, 500);
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_fps", json!(1));
        assert_eq!(PersonalizeState::load().live_fps, 5);
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_fps", json!(720));
        assert_eq!(PersonalizeState::load().live_fps, 500);

        // Custom pill -> typed digits -> commit.
        st.choose_preset_live_fps(60);
        assert!(!st.live_fps_custom_active());
        st.open_custom_live_fps();
        assert!(st.live_fps_custom_active());
        assert_eq!(st.fps_edit.as_deref(), Some("60"));
        assert!(st.fps_edit_backspace() && st.fps_edit_backspace());
        for c in ['2', '4', '0', '9'] {
            st.fps_edit_push(c);
        }
        assert_eq!(st.fps_edit.as_deref(), Some("240"), "max 3 digits");
        assert!(!st.fps_edit_push('x'));
        assert!(st.commit_fps_edit());
        assert_eq!((st.live_fps, st.fps_edit.is_none()), (240, true));
        assert_eq!(PersonalizeState::load().live_fps, 240);
        // Empty input keeps the current cap; out-of-range typing clamps.
        st.open_custom_live_fps();
        st.fps_edit = Some(String::new());
        assert!(!st.commit_fps_edit());
        assert_eq!(st.live_fps, 240);
        st.fps_edit = Some("3".into());
        assert!(st.commit_fps_edit());
        assert_eq!(st.live_fps, 5);
        // Stepping onto a preset keeps the Custom pill selected.
        st.set_live_fps(120);
        st.step_live_fps(1);
        assert_eq!(st.live_fps, 144);
        assert!(st.live_fps_custom_active());
        st.step_live_fps(1);
        assert_eq!(st.live_fps, 160);
        st.step_live_fps(1);
        assert_eq!(st.live_fps, 165);
    }

    #[test]
    fn test_live_fps_stepper_and_parser() {
        assert_eq!(step_live_fps_value(144, 1), 160);
        assert_eq!(step_live_fps_value(160, 1), 165);
        assert_eq!(step_live_fps_value(165, 1), 180);
        assert_eq!(step_live_fps_value(240, 1), 280);
        assert_eq!(step_live_fps_value(360, -1), 300);
        assert_eq!(step_live_fps_value(161, -1), 160, "off-grid values snap to the next stop");
        assert_eq!(step_live_fps_value(500, 1), 500);
        assert_eq!(step_live_fps_value(5, -1), 5);
        assert_eq!(step_live_fps_value(1, 0), 5);
        assert!(LIVE_FPS_STEPS.windows(2).all(|w| w[0] < w[1]));
        assert_eq!((LIVE_FPS_STEPS[0], LIVE_FPS_STEPS[LIVE_FPS_STEPS.len() - 1]), (MIN_LIVE_FPS, MAX_LIVE_FPS));

        assert_eq!(parse_custom_live_fps("160"), Some(160));
        assert_eq!(parse_custom_live_fps(" 240 FPS "), Some(240));
        assert_eq!(parse_custom_live_fps("360fps"), Some(360));
        assert_eq!(parse_custom_live_fps("4"), Some(5));
        assert_eq!(parse_custom_live_fps("501"), Some(500));
        assert_eq!(parse_custom_live_fps("99999999999999999999999"), Some(500));
        assert_eq!(parse_custom_live_fps(""), None);
        assert_eq!(parse_custom_live_fps("-5"), None);
        assert_eq!(parse_custom_live_fps("abc"), None);
    }

    #[test]
    fn test_personalize_swatch_counts_and_exact_colors() {
        assert_eq!(BG_COLORS.len(), 24);
        assert_eq!(BG_COLORS[0], "#ff8c00");
        assert_eq!(BG_COLORS[23], "#000000");
        assert_eq!(PALETTE_SWATCHES.len(), 37);
        assert_eq!(PALETTE_SWATCHES[0], "#0078d7");
        assert_eq!(PALETTE_SWATCHES[36], "#000000");
    }

    #[test]
    fn test_frames_changes_reload_the_window_manager_not_the_old_tool() {
        let cmds = frames_reload_commands(&["--set", "corner_radius", "8"], false);
        assert_eq!(cmds, vec![("nfua-wm".to_string(), vec!["--reload".to_string()])]);
        let both = frames_reload_commands(&["--set", "button_side", "left"], true);
        assert_eq!(both[0], ("nfua-wm".to_string(), vec!["--reload".to_string()]));
        assert_eq!(both[1].0, "nfua-frames", "the old tool only where it is still installed");
        assert_eq!(both[1].1, ["--set", "button_side", "left"]);
        assert_eq!(frames_reload_commands(&[], true).len(), 1);
        assert!(!on_path("nfua-surely-not-installed-anywhere"));
    }

    #[test]
    fn test_personalize_icon_is_native_nfua_on_title_bar_and_taskbar() {
        // Only NFUA icon names: no theme wallpaper / desktop / folder icon can ever be picked.
        assert!(PERSONALIZE_ICON_KEYS.iter().all(|k| k.starts_with("nfua-")), "{PERSONALIZE_ICON_KEYS:?}");
        assert!(!PERSONALIZE_ICON_KEYS.contains(&"nfua-desktop"), "the desktop's own icon is not ours");
        assert_eq!(pick_icon_key(PERSONALIZE_ICON_KEYS, |_| true), Some("nfua-personalize"));
        assert_eq!(pick_icon_key(PERSONALIZE_ICON_KEYS, |_| false), None);
        assert!(PERSONALIZE_ICON_SIZES.contains(&32) && PERSONALIZE_ICON_SIZES.contains(&64));
        assert!(*PERSONALIZE_ICON_SIZES.iter().max().unwrap() >= 96, "sharp at 200 % and above");

        // Title bar (`_NET_WM_ICON`): every size resolves to the built-in native icon.
        let mut loader = IconLoader::new();
        let key = pick_icon_key(PERSONALIZE_ICON_KEYS, |k| loader.load(k, 64).is_some());
        assert_eq!(key, Some("nfua-personalize"), "the native icon always resolves");
        let icons: Vec<IconPixmap> =
            PERSONALIZE_ICON_SIZES.iter().filter_map(|&sz| loader.load("nfua-personalize", sz).cloned()).collect();
        assert_eq!(icons.len(), PERSONALIZE_ICON_SIZES.len());
        let refs: Vec<&IconPixmap> = icons.iter().collect();
        let payload = window_icon::encode_net_wm_icon(&refs);
        let expected: usize = PERSONALIZE_ICON_SIZES.iter().map(|&s| 2 + (s * s) as usize).sum();
        assert_eq!(payload.len(), expected);
        assert_eq!(&payload[..2], &[16, 16]);

        // Taskbar: the window's WM_CLASS instance is the same native icon name.
        assert_eq!(PERSONALIZE_WM_INSTANCE, "nfua-personalize");
        assert!(PERSONALIZE_ICON_KEYS.contains(&PERSONALIZE_WM_INSTANCE));
        assert!(nfua_common_rs::native_icons::native_svg(PERSONALIZE_WM_INSTANCE).is_some());
    }

    #[test]
    fn test_personalize_frames_corners_and_buttons_land_in_frames_config() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let env = SandboxEnv::new("frames-wm");
        let mut st = PersonalizeState::load();
        st.set_corner_radius(8);
        st.set_buttons_left(true);
        let path = env.root.join("nfua/frames/config.json");
        let m = config::read(&path);
        assert_eq!(m.get("button_side").and_then(Value::as_str), Some("left"));
        assert!(m.get("corner_radius").and_then(Value::as_i64).is_some_and(|r| r > 0 && r <= 24));
        assert!(!env.root.join("nfua/frames/settings.json").exists(), "one file for Welcome, Personalization, Settings");
        st.set_corner_radius(0);
        st.set_buttons_left(false);
        let m = config::read(&path);
        assert_eq!(m.get("corner_radius").and_then(Value::as_i64), Some(0));
        assert_eq!(m.get("button_side").and_then(Value::as_str), Some("right"));
    }

    #[test]
    fn live_presets_offer_the_new_scenes_and_retire_starfield() {
        let keys: Vec<&str> = LIVE_PRESETS.iter().map(|(k, _)| *k).collect();
        assert_eq!(
            keys,
            [
                "off",
                "hue-shift",
                "aurora-silk",
                "polyhedra",
                "midnight-rain",
                "sakura-night",
                "twilight-comets",
                "cozy-embers",
                "synthwave-grid",
                "bioluminescent",
                "digital-rain",
                "constellation",
                "solar-system",
            ]
        );
        let labels: Vec<&str> = LIVE_PRESETS.iter().map(|(_, l)| *l).collect();
        assert_eq!(
            labels,
            [
                "Off",
                "Ambient Hue-Shift",
                "Aurora Silk",
                "Polyhedra",
                "Midnight Rain",
                "Sakura Night",
                "Twilight Comets",
                "Cozy Embers",
                "Synthwave Grid",
                "Bioluminescent",
                "Digital Rain",
                "Constellation",
                "Solar System",
            ]
        );
        // Starfield is no pill any more, but a config naming it still runs it.
        assert!(!keys.contains(&"starfield"));
        assert!(is_procedural_live_scene("starfield"));
        assert_eq!(crate::live_engine::LiveScene::parse("starfield", "off"), crate::live_engine::LiveScene::Starfield);
        // Every pill but Off / hue shift is a procedural scene the engine parses back.
        for k in keys.iter().filter(|k| !matches!(**k, "off" | "hue-shift")) {
            assert!(is_procedural_live_scene(k), "{k}");
            let scene = crate::live_engine::LiveScene::parse(k, "off");
            assert!(scene.is_procedural() && scene.label() == *k, "{k}");
            assert!(!live_scene_blurb(k).starts_with("Pick"), "{k} has its own blurb");
        }
        assert!(live_scene_blurb("constellation").contains("cursor-reactive"));
        assert!(live_scene_blurb("solar-system").contains("NASA-mapped planets"));
        // The hue speeds still live once, under Picture.
        let hue: Vec<&str> = HUE_SHIFT_MODES.iter().map(|(_, l)| *l).collect();
        assert_eq!(hue, ["Off", "Slow", "Medium", "Fast"]);
        let mut seen = HashSet::new();
        assert!(LIVE_PRESETS.iter().all(|(k, _)| seen.insert(*k)));
    }

    #[test]
    fn ambient_hue_shift_pill_animates_the_picture() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("hue-pill");
        let dpath = sb.root.join("nfua/desktop/config.json");
        let cfg = |k: &str| config::get_in(&config::read(&dpath), k).cloned();
        let mut st = PersonalizeState::load();
        st.set_live_mode("sakura-night");
        assert_eq!(st.wp_mode, "live");
        // From a scene: back to the picture, hue shift at `slow`.
        st.set_live_mode("hue-shift");
        assert_eq!((st.wp_mode.as_str(), st.live_mode.as_str(), st.hue_shift.as_str()), ("picture", "hue-shift", "slow"));
        assert_eq!(cfg("wallpaper.live"), Some(json!("hue-shift")));
        assert_eq!(cfg("wallpaper_hue_shift"), Some(json!("slow")));
        // A speed already chosen is kept.
        st.set_hue_shift("fast");
        st.set_live_mode("hue-shift");
        assert_eq!(st.hue_shift, "fast");
        assert_eq!(crate::live_engine::LiveScene::parse(&st.live_mode, &st.hue_shift), crate::live_engine::LiveScene::HueShift);
    }

    #[test]
    fn one_click_switches_between_live_scenes_and_picture() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("oneclick");
        let dpath = sb.root.join("nfua/desktop/config.json");
        let pic = sb.root.join("wall.png");
        fs::write(&pic, b"not really a png").unwrap();
        let pic_s = pic.to_string_lossy().to_string();
        let cfg = |k: &str| config::get_in(&config::read(&dpath), k).cloned();
        let mut st = PersonalizeState::load();
        st.set_picture(&pic_s);

        // Picture + hue shift, then one click on a scene: Live, scene on, hue shift off.
        st.set_hue_shift("medium");
        for scene in [
            "aurora-silk",
            "polyhedra",
            "midnight-rain",
            "sakura-night",
            "twilight-comets",
            "cozy-embers",
            "synthwave-grid",
            "bioluminescent",
            "digital-rain",
            "constellation",
            "solar-system",
            "starfield",
        ] {
            st.set_live_mode(scene);
            assert_eq!((st.wp_mode.as_str(), st.live_mode.as_str(), st.hue_shift.as_str()), ("live", scene, "off"));
            assert_eq!(cfg("wallpaper.live"), Some(json!(scene)));
            assert_eq!(cfg("wallpaper_hue_shift"), Some(json!("off")));
            assert_eq!(crate::live_engine::LiveScene::parse(scene, &st.hue_shift).label(), scene);
        }

        // One click on a hue speed: back to the picture, procedural scene off, hue shift on.
        st.set_hue_shift("fast");
        assert_eq!((st.wp_mode.as_str(), st.live_mode.as_str(), st.hue_shift.as_str()), ("picture", "hue-shift", "fast"));
        assert_eq!(cfg("wallpaper.mode"), Some(json!("picture")));
        assert_eq!(cfg("wallpaper.image"), Some(json!(pic_s)));
        assert_eq!(cfg("wallpaper.live"), Some(json!("hue-shift")));
        assert_eq!(
            crate::live_engine::LiveScene::parse("hue-shift", &st.hue_shift),
            crate::live_engine::LiveScene::HueShift
        );
        let reloaded = PersonalizeState::load();
        assert_eq!((reloaded.wp_mode.as_str(), reloaded.hue_shift.as_str()), ("picture", "fast"));

        // One click on a thumbnail from Live: picture, live off.
        st.set_live_mode("polyhedra");
        st.set_picture(&pic_s);
        assert_eq!((st.wp_mode.as_str(), st.live_mode.as_str()), ("picture", "off"));
        assert_eq!(cfg("wallpaper.live"), Some(json!("off")));
        assert_eq!(cfg("wallpaper.mode"), Some(json!("picture")));

        // `Off` while Live: back to the picture, not a "live" mode with nothing running.
        st.set_live_mode("starfield");
        st.set_live_mode("off");
        assert_eq!((st.wp_mode.as_str(), st.live_mode.as_str()), ("picture", "off"));
        assert_eq!(cfg("wallpaper.live"), Some(json!("off")));

        // The Live mode pill after a picture hue shift starts a real scene, never "hue-shift".
        st.set_hue_shift("slow");
        st.set_wp_mode("live");
        assert_eq!((st.live_mode.as_str(), st.hue_shift.as_str()), ("aurora-silk", "off"));
        assert_eq!(cfg("wallpaper.live"), Some(json!("aurora-silk")));
    }

    #[test]
    fn picture_strip_lists_each_file_once() {
        let dir = env::temp_dir().join(format!("nfua-rust-lab-pers-dedup-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("sub")).unwrap();
        let a = dir.join("a.png");
        let b = dir.join("b.png");
        let copy_of_a = dir.join("a-copy.png");
        fs::write(&a, b"picture a").unwrap();
        fs::write(&b, b"picture b").unwrap();
        fs::write(&copy_of_a, b"picture a").unwrap();
        let via_dotdot = dir.join("sub/../a.png");
        let link = dir.join("link.png");
        std::os::unix::fs::symlink(&b, &link).unwrap();
        let missing = dir.join("gone.png");
        let got = dedup_pictures(
            [a.clone(), via_dotdot, b.clone(), a.clone(), link, copy_of_a, missing],
            10,
        );
        assert_eq!(got, [a.clone(), b.clone()]);
        assert_eq!(dedup_pictures([a.clone(), b], 1), std::slice::from_ref(&a));

        // Picking the same file under another spelling does not add a second thumbnail.
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("dedupstrip");
        let mut st = PersonalizeState::load();
        st.avail_pictures = vec![a.clone()];
        st.wp_history.clear();
        st.set_picture(&dir.join("sub/../a.png").to_string_lossy());
        assert_eq!(st.avail_pictures, std::slice::from_ref(&a));
        st.set_picture(&a.to_string_lossy());
        assert_eq!(st.wp_history.len(), 1, "history holds the file once");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn picking_solid_picture_or_slideshow_clears_a_leftover_hue_shift() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("hueleftover");
        let dpath = sb.root.join("nfua/desktop/config.json");
        let hue = |p: &std::path::Path| config::get_in(&config::read(p), "wallpaper_hue_shift").cloned();
        let mut st = PersonalizeState::load();
        for pick in ["color", "picture", "slideshow", "bg", "pic"] {
            // The live report: Solid colour, live "off", but a leftover "fast" hue shift.
            st.set_hue_shift("fast");
            write_dotted(&dpath, "wallpaper.live", json!("off")).unwrap();
            assert_eq!(hue(&dpath), Some(json!("fast")));
            match pick {
                "bg" => st.set_bg_color("#112233"),
                "pic" => st.set_picture("/nonexistent/wall.png"),
                m => st.set_wp_mode(m),
            }
            assert_eq!(hue(&dpath), Some(json!("off")), "{pick} keeps a hue-shift leftover");
            assert_eq!(st.hue_shift, "off");
            assert_eq!(
                crate::live_engine::LiveScene::parse("off", &st.hue_shift),
                crate::live_engine::LiveScene::Off
            );
        }
    }

    #[test]
    fn test_personalize_writes_desktop_theme_frames_taskbar_configs() {
        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("writes");
        let mut st = PersonalizeState::load();

        // 1. Background solid color -> desktop/config.json
        st.set_bg_color("#0063b1");
        let dcfg = config::read(&sb.root.join("nfua/desktop/config.json"));
        assert_eq!(config::get_in(&dcfg, "wallpaper.color"), Some(&json!("#0063b1")));
        assert_eq!(config::get_in(&dcfg, "wallpaper.mode"), Some(&json!("color")));

        // 2. Dark / Light + Accent -> shell/theme.json
        st.set_color_mode(0); // Light
        st.pick_palette_color(Some("#e81123"));
        let tcfg = config::read(&sb.root.join("nfua/shell/theme.json"));
        assert_eq!(tcfg.get("apps"), Some(&json!("light")));
        assert_eq!(tcfg.get("shell"), Some(&json!("light")));
        assert_eq!(tcfg.get("accent"), Some(&json!("#e81123")));

        // 3. Window frames target -> frames/config.json
        st.set_palette_target(PaletteTarget::Frames);
        st.pick_palette_color(Some("#107c10"));
        st.set_corner_radius(8);
        st.set_buttons_left(true);
        let fcfg = config::read(&sb.root.join("nfua/frames/config.json"));
        assert_eq!(fcfg.get("title_active"), Some(&json!("#107c10")));
        assert_eq!(fcfg.get("title_follow_accent"), Some(&json!(false)));
        assert_eq!(fcfg.get("corner_radius"), Some(&json!(8)));
        assert_eq!(fcfg.get("button_side"), Some(&json!("left")));

        // 4. Taskbar target + Classic/Modern & Left/Centered -> taskbar/config.json
        st.set_palette_target(PaletteTarget::Taskbar);
        st.pick_palette_color(Some("follow"));
        st.set_taskbar_style("modern");
        st.set_taskbar_alignment("center");
        let tbcfg = config::read(&sb.root.join("nfua/taskbar/config.json"));
        assert_eq!(tbcfg.get("accent"), Some(&json!(true)));
        assert_eq!(tbcfg.get("style"), Some(&json!("modern")));
        assert_eq!(tbcfg.get("alignment"), Some(&json!("center")));

        // 5. Start menu style -> startmenu/config.json
        st.set_startmenu_layout("modern");
        let smcfg = config::read(&sb.root.join("nfua/startmenu/config.json"));
        assert_eq!(smcfg.get("layout"), Some(&json!("modern")));
        st.set_startmenu_layout("tiles");
        assert_eq!(st.startmenu_layout, "modern", "unknown words are ignored");

        // 6. Desktop icon size, flags, and Desktop Icon Settings -> desktop/config.json
        st.set_icon_size(96);
        st.set_show_icons(false);
        st.set_auto_arrange(true);
        st.set_align_to_grid(false);
        st.set_desktop_icon_settings(true, true, true, true, false, true, false);
        let dcfg2 = config::read(&sb.root.join("nfua/desktop/config.json"));
        assert_eq!(dcfg2.get("icon_size"), Some(&json!(96)));
        assert_eq!(dcfg2.get("show_icons"), Some(&json!(false)));
        assert_eq!(dcfg2.get("auto_arrange"), Some(&json!(true)));
        assert_eq!(dcfg2.get("align_to_grid"), Some(&json!(false)));
        assert_eq!(config::get_in(&dcfg2, "special.network"), Some(&json!(true)));
        assert_eq!(dcfg2.get("shortcut_arrow"), Some(&json!(false)));

        // 7. Folder style -> explorer/config.json + settings/config.json
        st.set_folder_style("esports");
        let ecfg = config::read(&sb.root.join("nfua/explorer/config.json"));
        let scfg = config::read(&sb.root.join("nfua/settings/config.json"));
        assert_eq!(ecfg.get("folder_icons"), Some(&json!("esports")));
        assert_eq!(scfg.get("icon_style"), Some(&json!("sharp")));
    }

    #[test]
    fn test_personalize_ui_style_roundtrip_and_modern_tokens() {
        use nfua_common_rs::theme::ThemeTarget;

        let _guard = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("ui_style");
        let mut st = PersonalizeState::load();
        assert_eq!(st.ui_style, UiStyle::Classic);

        // Set dark theme + accent first, then switch Menu & Flyout Style -> Modern
        st.set_color_mode(1); // Dark
        st.pick_palette_color(Some("#3898ff"));
        st.set_ui_style(UiStyle::Modern);
        assert_eq!(st.ui_style, UiStyle::Modern);
        assert_eq!(theme::ui_style(), UiStyle::Modern);

        // Verify theme.json atomically updated ui_style while preserving apps, shell, accent
        let tcfg = config::read(&sb.root.join("nfua/shell/theme.json"));
        assert_eq!(tcfg.get("ui_style"), Some(&json!("modern")));
        assert_eq!(tcfg.get("apps"), Some(&json!("dark")));
        assert_eq!(tcfg.get("shell"), Some(&json!("dark")));
        assert_eq!(tcfg.get("accent"), Some(&json!("#3898ff")));

        // Verify C6 Titanium Neon tokens from ModernTokens::current(ThemeTarget::Apps)
        let dark_tok = ModernTokens::current(ThemeTarget::Apps);
        assert_eq!(dark_tok.canvas, (0x06, 0x07, 0x09));
        assert_eq!(dark_tok.card, (0x12, 0x15, 0x1c));
        assert_eq!(dark_tok.r_card, 12);
        assert_eq!(dark_tok.r_input, 10);
        assert_eq!(dark_tok.r_pill, 999);

        // Switch to Light + back to Classic and verify sibling keys remain intact
        st.set_color_mode(0); // Light
        let light_tok = ModernTokens::current(ThemeTarget::Apps);
        assert_eq!(light_tok.canvas, (0xf5, 0xf6, 0xf9));
        assert_eq!(light_tok.card, (0xff, 0xff, 0xff));
        let tcfg_after_light = config::read(&sb.root.join("nfua/shell/theme.json"));
        assert_eq!(tcfg_after_light.get("ui_style"), Some(&json!("modern")));

        st.set_ui_style(UiStyle::Classic);
        assert_eq!(theme::ui_style(), UiStyle::Classic);
        let tcfg2 = config::read(&sb.root.join("nfua/shell/theme.json"));
        assert_eq!(tcfg2.get("ui_style"), Some(&json!("classic")));
        assert_eq!(tcfg2.get("apps"), Some(&json!("light")));
        assert_eq!(tcfg2.get("shell"), Some(&json!("light")));
        assert_eq!(tcfg2.get("accent"), Some(&json!("#3898ff")));
    }

    #[test]
    fn test_personalize_button_style_and_corners_land_in_frames_config() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let env = SandboxEnv::new("button-style");
        let path = env.root.join("nfua/frames/config.json");
        let mut st = PersonalizeState::load();
        assert_eq!(st.frames_button_style, "classic", "unset reads as classic");
        st.set_button_style("dots");
        assert_eq!(config::read(&path).get("button_style"), Some(&json!("dots")));
        st.set_button_style("bubbles");
        assert_eq!(config::read(&path).get("button_style"), Some(&json!("classic")), "unknown words fall back");
        st.set_button_style("modern");
        assert_eq!(PersonalizeState::load().frames_button_style, "modern", "read back from frames/config.json");
        assert_eq!(BUTTON_STYLES.map(|(_, l)| l), ["Classic", "Modern Pills", "Color Dots"]);
        // Corners never touch the button style or side.
        st.set_buttons_left(true);
        for (rad, _) in CORNER_SIZES {
            st.set_corner_radius(rad);
            let m = config::read(&path);
            assert_eq!(m.get("corner_radius"), Some(&json!(rad)));
            assert_eq!(m.get("button_style"), Some(&json!("modern")));
            assert_eq!(m.get("button_side"), Some(&json!("left")));
        }
    }

    #[test]
    fn test_personalize_pure_black_swatch_gets_a_visible_outline_on_dark_pages() {
        // Pure Black and other near-black swatches on a dark page: light slate, at least 2 px.
        for rgb in [(0, 0, 0), (0x10, 0x10, 0x10), (24, 24, 26)] {
            let (c, w) = swatch_outline(rgb, false, false, 2.0).expect("outlined");
            assert_eq!(c, (0x9a, 0xa6, 0xb8));
            assert_eq!(w, 3, "1.5 logical px at 200 %");
            let (hc, _) = swatch_outline(rgb, false, true, 2.0).unwrap();
            assert!(u32::from(hc.0) + u32::from(hc.1) + u32::from(hc.2) > u32::from(c.0) + u32::from(c.1) + u32::from(c.2), "brighter on hover");
        }
        assert_eq!(swatch_outline((0, 0, 0), false, false, 1.0).unwrap().1, 2, "never thinner than 2 px");
        assert!(swatch_outline((0x00, 0x63, 0xb1), false, false, 2.0).is_none(), "coloured swatches stand out alone");
        assert!(swatch_outline((0, 0, 0), true, false, 2.0).is_none(), "black on a light page is plain to see");
        // Near-white on a light page: dark slate.
        let (c, _) = swatch_outline((0xff, 0xff, 0xff), true, false, 2.0).unwrap();
        assert!(u32::from(c.0) + u32::from(c.1) + u32::from(c.2) < 3 * 0x80);
        assert!(swatch_outline((0xff, 0xff, 0xff), false, false, 2.0).is_none());

        // Rendered: the ring of a Pure Black swatch on the dark Titanium Neon page is light and clearly
        // apart from both the page and the swatch.
        use nfua_common_rs::modern_ui::ModernPaletteId;
        let tok = ModernTokens::for_palette(ModernPaletteId::TitaniumNeon, false, "#38bdf8");
        let fs = FrameStyle { tok: &tok, scale: 2.0, view_h: 200, hover: None, open_dd: None };
        let mut surf = ShmSurface::new_offscreen(100, 100);
        surf.clear(tok.canvas);
        draw_color_swatch(&mut surf, Rect::new(20, 20, 68, 68), (0, 0, 0), false, false, &fs, false);
        let px = |x: u32, y: u32| {
            let o = ((y * surf.width() + x) * 4) as usize;
            let p = surf.pixels();
            (p[o + 2], p[o + 1], p[o])
        };
        // Middle of the left edge, 1 px in from the outside: ring colour; deep inside: black.
        assert_eq!(px(21, 54), (0x9a, 0xa6, 0xb8));
        assert_eq!(px(54, 54), (0, 0, 0));
        assert!(theme::contrast_ratio_rgb(px(21, 54), tok.canvas) >= 3.0, "ring stands out from the page");
        assert!(theme::contrast_ratio_rgb(px(21, 54), (0, 0, 0)) >= 3.0, "ring stands out from the swatch");
    }
    /// Seed every config file the four `Layout & Style` controls touch, with sibling keys that
    /// must survive.
    fn seed_layout_configs(root: &Path) {
        let w = |rel: &str, v: Value| {
            let p = root.join(rel);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(&p, serde_json::to_string_pretty(&v).unwrap()).unwrap();
        };
        w("nfua/taskbar/config.json", json!({"style": "modern", "alignment": "left", "accent": false, "tasks": {"pinned": ["a"]}}));
        w("nfua/frames/config.json", json!({"corner_radius": 12, "button_side": "left", "button_style": "dots"}));
        w("nfua/shell/theme.json", json!({"apps": "dark", "shell": "dark", "accent": "#3898ff", "ui_style": "modern"}));
        w("nfua/startmenu/config.json", json!({"layout": "modern", "width": 500, "modern_show_recent": false}));
    }

    fn layout_files(root: &Path) -> [Map<String, Value>; 4] {
        [
            config::read(&root.join("nfua/taskbar/config.json")),
            config::read(&root.join("nfua/frames/config.json")),
            config::read(&root.join("nfua/shell/theme.json")),
            config::read(&root.join("nfua/startmenu/config.json")),
        ]
    }

    #[test]
    fn test_layout_controls_read_live_state_and_write_only_their_own_key() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("layout-orthogonal");
        seed_layout_configs(&sb.root);

        // Each control reads its real value from its own app's config.
        let mut st = PersonalizeState::load();
        assert_eq!(st.taskbar_alignment, "left");
        assert_eq!(st.frames_corner_radius, 12);
        assert_eq!(corner_size_index(st.frames_corner_radius), 3, "Large");
        assert_eq!(st.ui_style, UiStyle::Modern);
        assert_eq!(st.startmenu_layout, "modern");

        // Changing one control changes exactly one key in exactly one file.
        let check = |before: &[Map<String, Value>; 4], file: usize, key: &str, val: Value| {
            let after = layout_files(&sb.root);
            for (i, (b, a)) in before.iter().zip(after.iter()).enumerate() {
                if i == file {
                    let mut expect = b.clone();
                    expect.insert(key.to_string(), val.clone());
                    assert_eq!(a, &expect, "{key}: only that key changes");
                } else {
                    assert_eq!(a, b, "{key}: file {i} untouched");
                }
            }
        };

        let before = layout_files(&sb.root);
        st.set_taskbar_alignment("center");
        check(&before, 0, "alignment", json!("center"));

        let before = layout_files(&sb.root);
        st.set_corner_radius(CORNER_SIZES[0].0);
        check(&before, 1, "corner_radius", json!(0));

        let before = layout_files(&sb.root);
        st.set_ui_style(UiStyle::Classic);
        check(&before, 2, "ui_style", json!("classic"));

        let before = layout_files(&sb.root);
        st.set_startmenu_layout("classic");
        check(&before, 3, "layout", json!("classic"));

        // The mix sticks: Centered taskbar + Sharp corners + Classic shell + Classic Start menu,
        // with the taskbar look, button side/style and Start menu siblings untouched.
        let back = PersonalizeState::load();
        assert_eq!(back.taskbar_alignment, "center");
        assert_eq!(back.frames_corner_radius, 0);
        assert_eq!(back.ui_style, UiStyle::Classic);
        assert_eq!(back.startmenu_layout, "classic");
        assert_eq!(back.taskbar_style, "modern");
        assert_eq!(back.frames_button_side, "left");
        assert_eq!(back.frames_button_style, "dots");
        let sm = config::read(&sb.root.join("nfua/startmenu/config.json"));
        assert_eq!(sm.get("width"), Some(&json!(500)));

        // Every other combination round-trips too.
        for (align, _) in TASKBAR_ALIGNMENTS {
            for (ci, (radius, _)) in CORNER_SIZES.iter().enumerate() {
                for (ui, _) in SHELL_UI_STYLES {
                    for (li, _) in START_MENU_LAYOUTS {
                        st.set_taskbar_alignment(align);
                        st.set_corner_radius(*radius);
                        st.set_ui_style(ui);
                        st.set_startmenu_layout(li);
                        let r = PersonalizeState::load();
                        assert_eq!(r.taskbar_alignment, align);
                        assert_eq!(corner_size_index(r.frames_corner_radius), ci);
                        assert_eq!(r.ui_style, ui);
                        assert_eq!(r.startmenu_layout, li);
                    }
                }
            }
        }
    }

    #[test]
    fn test_layout_defaults_and_corner_steps() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("layout-defaults");
        let st = PersonalizeState::load();
        assert_eq!(st.taskbar_alignment, "center");
        assert_eq!(st.frames_corner_radius, 0);
        assert_eq!(st.ui_style, UiStyle::Classic);
        assert_eq!(st.startmenu_layout, "classic");
        assert_eq!(st.folder_style, "esports");

        assert_eq!(CORNER_SIZES.map(|(r, _)| r), [0, 4, 8, 12], "same steps as Settings");
        assert_eq!(corner_size_index(-3), 0);
        assert_eq!(corner_size_index(0), 0);
        assert_eq!(corner_size_index(1), 1, "any rounding is never Sharp");
        assert_eq!(corner_size_index(6), 1, "tie goes to the smaller step");
        assert_eq!(corner_size_index(7), 2);
        assert_eq!(corner_size_index(10), 2);
        assert_eq!(corner_size_index(11), 3);
        assert_eq!(corner_size_index(24), 3);
        assert_eq!(normalize_startmenu_layout(" Modern "), "modern");
        assert_eq!(normalize_startmenu_layout("tiles"), "classic");
    }

    #[test]
    fn test_accent_on_bars_toggle_writes_only_accent_flags() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("accent-bars");
        seed_layout_configs(&sb.root);
        let mut st = PersonalizeState::load();
        assert!(!st.accent_on_bars());
        st.set_accent_on_bars(true);
        let [tb, fr, th, sm] = layout_files(&sb.root);
        assert_eq!(tb.get("accent"), Some(&json!(true)));
        assert_eq!(tb.get("alignment"), Some(&json!("left")));
        assert_eq!(fr.get("title_follow_accent"), Some(&json!(true)));
        assert_eq!(fr.get("corner_radius"), Some(&json!(12)));
        assert_eq!(th.get("ui_style"), Some(&json!("modern")));
        assert_eq!(sm.get("layout"), Some(&json!("modern")));
        assert!(PersonalizeState::load().accent_on_bars());
        st.set_accent_on_bars(false);
        assert!(!PersonalizeState::load().accent_on_bars());
    }

    fn render_tab(text: &mut TextEngine, st: &PersonalizeState, w: i32, h: i32, scale: f32, tab: usize) -> RenderOut {
        let mut surf = ShmSurface::new_offscreen(w as u32, h as u32);
        let mut thumbs = HashMap::new();
        render_personalize_frame(&mut surf, text, st, &mut thumbs, scale, 0, tab, None, None)
    }

    fn assert_no_overlap(hits: &[(HitId, Rect)], w: i32, h: i32, ctx: &str) {
        for (id, r) in hits {
            assert!(r.w > 0 && r.h > 0, "{id:?} empty ({ctx})");
            assert!(r.x >= 0 && r.y >= 0 && r.x + r.w <= w && r.y + r.h <= h, "{id:?} {r:?} off-window ({ctx})");
        }
        for (i, (ia, a)) in hits.iter().enumerate() {
            for (ib, b) in &hits[i + 1..] {
                let apart = a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y;
                assert!(apart, "{ia:?} {a:?} overlaps {ib:?} {b:?} ({ctx})");
            }
        }
    }

    /// A control of each tab's left card and one of its right card.
    type HitPred = fn(HitId) -> bool;

    fn tab_markers(tab: usize) -> (HitPred, HitPred) {
        match tab {
            0 => (
                |id| matches!(id, HitId::ThemeCard(i) if i % 2 == 0),
                |id| matches!(id, HitId::ThemeCard(i) if i % 2 == 1),
            ),
            1 => (|id| matches!(id, HitId::BgMode(_)), |id| matches!(id, HitId::LiveSpeed(_))),
            2 => (|id| matches!(id, HitId::ColorMode(_)), |id| matches!(id, HitId::PaletteSwatch(_))),
            3 => (|id| matches!(id, HitId::TaskbarAlign(_)), |id| matches!(id, HitId::TaskbarStyle(_))),
            _ => (|id| matches!(id, HitId::FolderStyle(_)), |id| matches!(id, HitId::DesktopIconSettings)),
        }
    }

    #[test]
    fn test_studio_tabs_render_side_by_side_without_overlap_at_100_and_200_percent() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("studio-tabs");
        let Some(mut text) = TextEngine::new(None) else {
            return; // no fonts on this machine: nothing to measure with
        };
        let mut st = PersonalizeState::load();
        for wp_mode in ["picture", "color", "slideshow", "live"] {
            st.wp_mode = wp_mode.to_string();
            for mode in [ThemeMode::Dark, ThemeMode::Light] {
                st.apps_mode = mode;
                for scale in [1.0f32, 2.0] {
                    let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
                    for tab in 0..PERSONALIZE_TABS.len() {
                        let out = render_tab(&mut text, &st, w, h, scale, tab);
                        let ctx = format!("tab {tab} {wp_mode} {w}x{h} @ {scale}x {mode:?}");
                        assert_no_overlap(&out.hits, w, h, &ctx);

                        // All five tab pills sit on one header row above every body control.
                        let tabs: Vec<Rect> = out.hits.iter().filter(|(id, _)| matches!(id, HitId::Tab(_))).map(|(_, r)| *r).collect();
                        assert_eq!(tabs.len(), PERSONALIZE_TABS.len(), "{ctx}");
                        assert!(tabs.iter().all(|r| r.y == tabs[0].y), "tabs on one row ({ctx})");
                        let tabs_bottom = tabs.iter().map(|r| r.y + r.h).max().unwrap();
                        for (id, r) in &out.hits {
                            if !matches!(id, HitId::Tab(_) | HitId::CloseBtn) {
                                assert!(r.y >= tabs_bottom, "{id:?} under the header ({ctx})");
                            }
                        }

                        // Two columns: the left card's controls end before the right card's begin.
                        let (is_left, is_right) = tab_markers(tab);
                        let lx = out.hits.iter().filter(|(id, _)| is_left(*id)).map(|(_, r)| r.x + r.w).max();
                        let rx = out.hits.iter().filter(|(id, _)| is_right(*id)).map(|(_, r)| r.x).min();
                        let (lx, rx) = (lx.unwrap_or_else(|| panic!("left drawn ({ctx})")), rx.unwrap_or_else(|| panic!("right drawn ({ctx})")));
                        assert!(lx < rx, "left card ends at {lx}, right starts at {rx} ({ctx})");
                    }
                }
            }
        }
    }

    #[test]
    fn test_studio_default_size_fits_every_tab_without_scrolling() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("studio-fit");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let mut st = PersonalizeState::load();
        for scale in [1.0f32, 1.25, 2.0] {
            let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
            let view_h = h - sp(FOOTER_LPX, scale);
            for wp_mode in ["picture", "color", "slideshow", "live"] {
                st.wp_mode = wp_mode.to_string();
                for tab in 0..PERSONALIZE_TABS.len() {
                    let out = render_tab(&mut text, &st, w, h, scale, tab);
                    let overflow = out.content_h - view_h;
                    assert!(overflow <= 0, "tab {tab} {wp_mode} @ {scale}x overflows by {overflow}px");
                    assert!(out.sb_thumb.is_none(), "no scrollbar at the default size");
                }
            }
        }
    }

    #[test]
    fn test_live_color_pills_fit_the_background_tab_without_scroll_or_overlap() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("studio-live-color");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let mut st = PersonalizeState::load();
        st.set_wp_mode("live");
        for scene in [
            "aurora-silk",
            "polyhedra",
            "midnight-rain",
            "sakura-night",
            "twilight-comets",
            "cozy-embers",
            "synthwave-grid",
            "bioluminescent",
            "digital-rain",
            "constellation",
            "solar-system",
            "starfield",
        ] {
            st.set_live_mode(scene);
            for (color, _, _) in LIVE_COLORS {
                st.live_color = color.to_string();
                for mode in [ThemeMode::Dark, ThemeMode::Light] {
                    st.apps_mode = mode;
                    for scale in [1.0f32, 1.25, 2.0] {
                        let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
                        let view_h = h - sp(FOOTER_LPX, scale);
                        let ctx = format!("{scene} {color} @ {scale}x {mode:?}");
                        let out = render_tab(&mut text, &st, w, h, scale, 1);
                        assert!(out.content_h <= view_h, "overflows by {}px ({ctx})", out.content_h - view_h);
                        assert!(out.sb_thumb.is_none(), "no scrollbar ({ctx})");
                        assert_no_overlap(&out.hits, w, h, &ctx);
                        // All eight pills, two rows of four, in the left card.
                        let pills: Vec<Rect> = (0..LIVE_COLORS.len())
                            .map(|i| out.hits.iter().find(|(id, _)| *id == HitId::LiveColor(i)).map(|(_, r)| *r).unwrap_or_else(|| panic!("pill {i} ({ctx})")))
                            .collect();
                        assert!(pills[..4].iter().all(|r| r.y == pills[0].y) && pills[4..].iter().all(|r| r.y == pills[4].y), "{ctx}");
                        assert!(pills[4].y >= pills[0].y + pills[0].h, "second row below the first ({ctx})");
                        let right = out.hits.iter().filter(|(id, _)| matches!(id, HitId::LiveSpeed(_))).map(|(_, r)| r.x).min().unwrap();
                        assert!(pills.iter().all(|r| r.x + r.w < right), "left card ({ctx})");
                    }
                }
            }
        }
        // Picture mode (no procedural scene running): no colour pills.
        st.set_wp_mode("picture");
        let out = render_tab(&mut text, &st, sp(STUDIO_W_LPX, 1.0), sp(STUDIO_H_LPX, 1.0), 1.0, 1);
        assert!(!out.hits.iter().any(|(id, _)| matches!(id, HitId::LiveColor(_))));
    }

    #[test]
    fn test_live_scene_pills_sit_in_three_rows_without_scroll_or_overlap() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("studio-live-scenes");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let mut st = PersonalizeState::load();
        let mut modes: Vec<(&str, &str)> = LIVE_PRESETS.iter().map(|(k, _)| ("live", *k)).collect();
        modes.extend([("picture", "off"), ("color", "off"), ("slideshow", "off")]);
        for (wp_mode, scene) in modes {
            st.wp_mode = wp_mode.to_string();
            st.live_mode = scene.to_string();
            st.live_color = "borealis".into();
            for mode in [ThemeMode::Dark, ThemeMode::Light] {
                st.apps_mode = mode;
                for scale in [1.0f32, 1.25, 2.0] {
                    let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
                    let view_h = h - sp(FOOTER_LPX, scale);
                    let ctx = format!("{wp_mode}/{scene} @ {scale}x {mode:?}");
                    let out = render_tab(&mut text, &st, w, h, scale, 1);
                    assert!(out.content_h <= view_h, "overflows by {}px ({ctx})", out.content_h - view_h);
                    assert!(out.sb_thumb.is_none(), "no scrollbar ({ctx})");
                    assert_no_overlap(&out.hits, w, h, &ctx);
                    let pills: Vec<Rect> = (0..LIVE_PRESETS.len())
                        .map(|i| out.hits.iter().find(|(id, _)| *id == HitId::LivePreset(i)).map(|(_, r)| *r).unwrap_or_else(|| panic!("scene pill {i} ({ctx})")))
                        .collect();
                    // Balanced rows of up to 4 pills each, stacked downward inside the left card.
                    let n = LIVE_PRESETS_PER_ROW;
                    assert_eq!(pills.len(), 13, "{ctx}");
                    let rows: Vec<&[Rect]> = pills.chunks(n).collect();
                    assert_eq!(rows.len(), LIVE_PRESETS.len().div_ceil(n), "rows of 4 ({ctx})");
                    for (ri, row) in rows.iter().enumerate() {
                        assert!(row.iter().all(|r| r.y == row[0].y), "row {ri} aligned ({ctx})");
                        assert!(row.windows(2).all(|w| w[0].x + w[0].w < w[1].x), "row {ri} ordered ({ctx})");
                    }
                    for pair in rows.windows(2) {
                        assert!(pair[1][0].y >= pair[0][0].y + pair[0][0].h, "next row below previous ({ctx})");
                    }
                    let right = out.hits.iter().filter(|(id, _)| matches!(id, HitId::LiveSpeed(_))).map(|(_, r)| r.x).min().unwrap();
                    assert!(pills.iter().all(|r| r.x + r.w < right), "left card ({ctx})");
                    // The colour theme follows every procedural scene while Live is on.
                    let colors = out.hits.iter().any(|(id, _)| matches!(id, HitId::LiveColor(_)));
                    assert_eq!(colors, wp_mode == "live" && is_procedural_live_scene(scene), "colour theme ({ctx})");
                }
            }
        }
    }

    #[test]
    fn test_live_color_pills_persist_validate_and_reload() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("live-color");
        assert_eq!(PersonalizeState::load().live_color, "default", "default theme");
        assert_eq!(LIVE_COLORS.map(|c| c.0), ["default", "borealis", "accent", "hue_shift", "crimson", "emerald", "violet", "gold"]);
        for (idx, (key, _, _)) in LIVE_COLORS.iter().enumerate() {
            let mut st = PersonalizeState::load();
            assert!(apply_setting_hit(&mut st, HitId::LiveColor(idx)).is_some());
            let v: Value = serde_json::from_str(&fs::read_to_string(app_cfg_path("desktop")).unwrap()).unwrap();
            assert_eq!(v["wallpaper"]["live_color"], json!(key));
            assert_eq!(PersonalizeState::load().live_color, *key, "round-trip");
            assert_eq!(crate::live_engine::LiveColor::parse(key).key(), *key);
        }
        let _ = write_dotted(&app_cfg_path("desktop"), "wallpaper.live_color", json!("plaid"));
        assert_eq!(PersonalizeState::load().live_color, "default", "unknown value");
        let mut st = PersonalizeState::load();
        st.set_live_color("Hue-Shift");
        assert_eq!(PersonalizeState::load().live_color, "hue_shift");
    }

    #[test]
    fn test_studio_narrow_window_stacks_cards_in_one_column() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("studio-narrow");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let st = PersonalizeState::load();
        for scale in [1.0f32, 2.0] {
            let w = sp(580, scale);
            let tall = sp(4000, scale);
            for tab in 0..PERSONALIZE_TABS.len() {
                let ctx = format!("tab {tab} @ {scale}x");
                let out = render_tab(&mut text, &st, w, tall, scale, tab);
                assert_no_overlap(&out.hits, w, tall, &ctx);
                if tab == 0 {
                    let cards: Vec<Rect> = (0..all_themes().len())
                        .map(|i| {
                            out.hits
                                .iter()
                                .find(|(id, _)| *id == HitId::ThemeCard(i))
                                .map(|(_, r)| *r)
                                .unwrap_or_else(|| panic!("theme card {i} ({ctx})"))
                        })
                        .collect();
                    assert!(cards.windows(2).all(|w| w[0].y + w[0].h <= w[1].y), "theme cards stack vertically ({ctx})");
                } else {
                    let (is_left, is_right) = tab_markers(tab);
                    let left_bottom = out.hits.iter().filter(|(id, _)| is_left(*id)).map(|(_, r)| r.y + r.h).max().unwrap();
                    let right_top = out.hits.iter().filter(|(id, _)| is_right(*id)).map(|(_, r)| r.y).min().unwrap();
                    assert!(left_bottom <= right_top, "right card stacks below the left one ({ctx})");
                }
                assert_eq!(
                    out.hits.iter().filter(|(id, _)| matches!(id, HitId::Tab(_))).count(),
                    PERSONALIZE_TABS.len(),
                    "{ctx}"
                );

                // At a real 680 px height the body scrolls instead of clipping.
                let h = sp(680, scale);
                let out = render_tab(&mut text, &st, w, h, scale, tab);
                assert_no_overlap(&out.hits, w, h, &ctx);
                let view_h = h - sp(FOOTER_LPX, scale);
                if out.content_h > view_h {
                    assert!(out.sb_thumb.is_some(), "scrollbar when content overflows ({ctx})");
                }
                let mut surf = ShmSurface::new_offscreen(w as u32, h as u32);
                let mut thumbs = HashMap::new();
                let end = render_personalize_frame(&mut surf, &mut text, &st, &mut thumbs, scale, out.content_h - view_h, tab, None, None);
                assert_no_overlap(&end.hits, w, h, &ctx);
                let check_reach = if tab == 0 {
                    end.hits.iter().any(|(id, _)| *id == HitId::ThemeCard(all_themes().len() - 1))
                } else {
                    let (_, is_right) = tab_markers(tab);
                    end.hits.iter().any(|(id, _)| is_right(*id))
                };
                assert!(check_reach, "bottom control reachable by scrolling ({ctx})");
            }
        }
    }

    #[test]
    fn test_tab_keys_step_and_wrap() {
        assert_eq!(PERSONALIZE_TABS, ["Themes", "Background", "Colors", "Layout & Style", "Desktop & Icons"]);
        assert_eq!(step_tab(0, 1), 1);
        assert_eq!(step_tab(4, 1), 0);
        assert_eq!(step_tab(0, -1), 4);
        assert_eq!(step_tab(2, -1), 1);
        assert_eq!(step_tab(99, 1), 0, "out-of-range clamps to the last tab first");
        assert_eq!(tab_cards(1).0, CardKind::BgSource);
        assert_eq!(tab_cards(2).1, CardKind::ColorsSwatches);
        assert_eq!(tab_cards(3), (CardKind::LayoutStyle, CardKind::ShellStyle, 50));
        assert_eq!(tab_cards(4).1, CardKind::DesktopLinks);
    }

    #[test]
    fn test_palette_grid_is_an_even_block_with_a_full_width_neutral_row() {
        for scale in [1.0f32, 2.0] {
            for inner_w in [sp(200, scale), sp(480, scale)] {
                let (rects, h) = palette_swatch_rects(0, 0, inner_w, scale);
                assert_eq!(rects.len(), PALETTE_SWATCHES.len());
                let hue = &rects[..32];
                let right = hue.iter().map(|r| r.x + r.w).max().unwrap();
                assert!(right <= inner_w);
                for row in hue.chunks(8) {
                    assert!(row.iter().all(|r| r.y == row[0].y && r.w == hue[0].w));
                    assert_eq!(row[7].x + row[7].w, right, "every hue row is full");
                }
                let neutrals = &rects[32..];
                assert!(neutrals.iter().all(|r| r.y == neutrals[0].y && r.y > hue[31].y));
                assert_eq!(neutrals[0].x, 0);
                assert_eq!(neutrals[4].x + neutrals[4].w, right, "neutral row ends flush, black is no orphan");
                assert_eq!(neutrals[0].y + neutrals[0].h, h);
                for (i, a) in rects.iter().enumerate() {
                    for b in &rects[i + 1..] {
                        assert!(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y);
                    }
                }
            }
        }
    }

    /// Every config file under the sandbox, flattened to `file:dotted.key -> value`.
    fn config_snapshot(root: &Path) -> HashMap<String, Value> {
        fn walk(prefix: &str, v: &Value, out: &mut HashMap<String, Value>) {
            match v {
                Value::Object(m) => {
                    for (k, sub) in m {
                        walk(&format!("{prefix}.{k}"), sub, out);
                    }
                }
                _ => {
                    out.insert(prefix.to_string(), v.clone());
                }
            }
        }
        let mut out = HashMap::new();
        let mut stack = vec![root.to_path_buf()];
        while let Some(d) = stack.pop() {
            let Ok(rd) = fs::read_dir(&d) else { continue };
            for e in rd.flatten() {
                let p = e.path();
                if p.is_dir() {
                    stack.push(p);
                } else if let Ok(txt) = fs::read_to_string(&p) {
                    let rel = p.strip_prefix(root).unwrap().to_string_lossy().to_string();
                    let v = serde_json::from_str(&txt).unwrap_or(Value::String(txt));
                    walk(&rel, &v, &mut out);
                }
            }
        }
        out
    }

    /// The config file and key a setting control must write.
    fn expected_key(id: HitId) -> Option<(&'static str, &'static str)> {
        Some(match id {
            HitId::ThemeCard(_) => ("theme.json", "active_preset"),
            // Live wallpaper keeps the underlying mode and only switches the scene on.
            HitId::BgMode(3) => ("desktop", "wallpaper.live"),
            HitId::BgMode(_) | HitId::BgSwatch(_) | HitId::PictureThumb(_) => ("desktop", "wallpaper.mode"),
            HitId::HueShift(_) => ("desktop", "wallpaper_hue_shift"),
            HitId::SlideShuffle => ("desktop", "wallpaper.slideshow.shuffle"),
            HitId::LivePreset(_) => ("desktop", "wallpaper.live"),
            HitId::LiveSpeed(_) => ("desktop", "wallpaper.live_speed"),
            HitId::LiveColor(_) => ("desktop", "wallpaper.live_color"),
            HitId::LiveFps(_) | HitId::LiveFpsDec | HitId::LiveFpsInc => ("desktop", "wallpaper.live_fps"),
            HitId::PauseCovered => ("desktop", "wallpaper.pause_on_covered"),
            HitId::PauseBattery => ("desktop", "wallpaper.pause_on_battery"),
            HitId::ColorMode(_) | HitId::ShellMode(_) | HitId::AppsMode(_) => ("theme.json", ""),
            HitId::PaletteSwatch(_) | HitId::PaletteFollow | HitId::PaletteReset => ("", ""),
            HitId::UiStyle(_) => ("theme.json", "ui_style"),
            HitId::CornerSize(_) => ("frames", "corner_radius"),
            HitId::StartLayout(_) => ("startmenu", "layout"),
            HitId::AccentOnBars => ("taskbar", "accent"),
            HitId::ButtonsLeft => ("frames", "button_side"),
            HitId::ButtonStyle(_) => ("frames", "button_style"),
            HitId::WindowPhysics(_) => ("frames", "window_physics"),
            HitId::TaskbarStyle(_) => ("taskbar", "style"),
            HitId::TaskbarAlign(_) => ("taskbar", "alignment"),
            HitId::ShowIcons => ("desktop", "show_icons"),
            HitId::AutoArrange => ("desktop", "auto_arrange"),
            HitId::AlignGrid => ("desktop", "align_to_grid"),
            HitId::FolderStyle(_) => ("explorer", "folder_icons"),
            _ => return None,
        })
    }

    #[test]
    fn test_every_setting_click_on_every_tab_writes_its_config_key() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("studio-clicks");
        seed_layout_configs(&sb.root);
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let scale = 1.0;
        let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
        let mut clicked: HashSet<std::mem::Discriminant<HitId>> = HashSet::new();
        for (tab, wp_mode, custom_open) in [
            (1, "picture", false),
            (1, "slideshow", false),
            (1, "color", false),
            (1, "live", true),
            (2, "picture", true),
            (3, "picture", false),
            (4, "picture", false),
            (0, "picture", false),
        ] {
            let mut st = PersonalizeState::load();
            st.set_wp_mode(wp_mode);
            st.custom_mode_open = custom_open;
            if custom_open && tab == 1 {
                st.set_live_fps(160);
            }
            let out = render_tab(&mut text, &st, w, h, scale, tab);
            for &(id, _) in &out.hits {
                let Some((file, key)) = expected_key(id) else { continue };
                // Pick the inactive choice so the click really changes something.
                let mut st = PersonalizeState::load();
                st.custom_mode_open = custom_open;
                if matches!(id, HitId::PaletteFollow) {
                    st.set_palette_target(PaletteTarget::Frames);
                    st.pick_palette_color(Some("#e81123"));
                }
                let before = config_snapshot(&sb.root);
                let res = apply_setting_hit(&mut st, id);
                assert!(res.is_some(), "{id:?} handled (tab {tab})");
                let after = config_snapshot(&sb.root);
                let changed: Vec<&String> = after.keys().filter(|k| before.get(*k) != after.get(*k)).collect();
                let wrote = |k: &str| k.contains(file) && k.ends_with(key);
                // Clicking an already-active choice may leave its key as it was, but then it must not
                // touch any other file either; every other click changes its own key on disk.
                let already = after.keys().any(|k| wrote(k)) && changed.iter().all(|k| k.contains(file));
                assert!(already || changed.iter().any(|k| wrote(k)), "{id:?} on tab {tab} wrote {changed:?}, wanted {file}:{key}");
                clicked.insert(std::mem::discriminant(&id));
            }
        }
        for sample in [
            HitId::ThemeCard(0),
            HitId::BgMode(0),
            HitId::LivePreset(0),
            HitId::LiveSpeed(0),
            HitId::LiveColor(0),
            HitId::LiveFps(0),
            HitId::LiveFpsInc,
            HitId::PauseCovered,
            HitId::ColorMode(0),
            HitId::AppsMode(0),
            HitId::PaletteSwatch(0),
            HitId::PaletteReset,
            HitId::UiStyle(0),
            HitId::CornerSize(0),
            HitId::StartLayout(0),
            HitId::AccentOnBars,
            HitId::ButtonStyle(0),
            HitId::WindowPhysics(0),
            HitId::TaskbarStyle(0),
            HitId::TaskbarAlign(0),
            HitId::ShowIcons,
            HitId::AlignGrid,
            HitId::FolderStyle(0),
            HitId::SlideShuffle,
            HitId::BgSwatch(0),
            HitId::HueShift(0),
        ] {
            assert!(clicked.contains(&std::mem::discriminant(&sample)), "{sample:?} was on some tab");
        }
    }

    #[test]
    fn test_colors_tab_fitts_law_unified_zone_and_expanded_zero_scroll() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("fitts-colors");
        assert_eq!((STUDIO_W_LPX, STUDIO_H_LPX, TWO_COLUMN_MIN_LPX), (840, 620, 700));
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };

        for scale in [1.0f32, 1.25, 2.0] {
            let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
            let view_h = h - sp(FOOTER_LPX, scale);

            // Even with Custom theme split open on Tab 2 and Custom FPS stepper open on Tab 1,
            // every tab fits at 840x620 with zero scrollbar and zero overlapping hits.
            for tab in 0..PERSONALIZE_TABS.len() {
                let mut st = PersonalizeState::load();
                st.custom_mode_open = true;
                st.fps_custom_open = true;
                st.wp_mode = "picture".into();
                let ctx = format!("expanded tab {tab} @ {scale}x");
                let out = render_tab(&mut text, &st, w, h, scale, tab);
                assert!(out.content_h <= view_h, "overflows by {}px ({ctx})", out.content_h - view_h);
                assert!(out.sb_thumb.is_none(), "no scrollbar ({ctx})");
                assert_no_overlap(&out.hits, w, h, &ctx);
            }

            // Tab 2 (`Colors`): all color-picking controls live together in the right card
            // with tight vertical proximity (~24-34 lpx from target pills to swatches).
            for target in [PaletteTarget::Accent, PaletteTarget::Frames, PaletteTarget::Taskbar] {
                let mut st = PersonalizeState::load();
                st.custom_mode_open = true;
                st.palette_target = target;
                let out = render_tab(&mut text, &st, w, h, scale, 2);
                let ctx = format!("colors {target:?} @ {scale}x");
                assert_no_overlap(&out.hits, w, h, &ctx);

                let left_max_x = out
                    .hits
                    .iter()
                    .filter(|(id, _)| {
                        matches!(
                            id,
                            HitId::ColorMode(_) | HitId::ShellMode(_) | HitId::AppsMode(_) | HitId::AccentOnBars
                        )
                    })
                    .map(|(_, r)| r.x + r.w)
                    .max()
                    .expect("left card hits");
                let right_hits: Vec<Rect> = out
                    .hits
                    .iter()
                    .filter(|(id, _)| {
                        matches!(
                            id,
                            HitId::PaletteTarget(_)
                                | HitId::PaletteSwatch(_)
                                | HitId::PaletteCustom
                                | HitId::PaletteReset
                        )
                    })
                    .map(|(_, r)| *r)
                    .collect();
                assert!(
                    right_hits.iter().all(|r| r.x > left_max_x),
                    "target pills, swatches, and buttons all sit in right card ({ctx})"
                );

                let target_bot = out
                    .hits
                    .iter()
                    .filter(|(id, _)| matches!(id, HitId::PaletteTarget(_)))
                    .map(|(_, r)| r.y + r.h)
                    .max()
                    .unwrap();
                let swatch_top = out
                    .hits
                    .iter()
                    .filter(|(id, _)| matches!(id, HitId::PaletteSwatch(_)))
                    .map(|(_, r)| r.y)
                    .min()
                    .unwrap();
                let swatch_bot = out
                    .hits
                    .iter()
                    .filter(|(id, _)| matches!(id, HitId::PaletteSwatch(_)))
                    .map(|(_, r)| r.y + r.h)
                    .max()
                    .unwrap();
                let custom_top = out
                    .hits
                    .iter()
                    .find(|(id, _)| *id == HitId::PaletteCustom)
                    .map(|(_, r)| r.y)
                    .unwrap();
                assert!(
                    swatch_top > target_bot && swatch_top - target_bot <= sp(38, scale),
                    "swatches sit immediately below target pills ({}px, {ctx})",
                    swatch_top - target_bot
                );
                assert!(
                    custom_top > swatch_bot && custom_top - swatch_bot <= sp(18, scale),
                    "action buttons sit immediately below swatches ({}px, {ctx})",
                    custom_top - swatch_bot
                );
            }
        }
    }

    #[test]
    fn test_studio_700px_two_column_threshold_and_centered_header_tabs() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("threshold-700");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let st = PersonalizeState::load();

        for scale in [1.0f32, 2.0] {
            // Exactly 700 lpx: two-column side-by-side without overlap across all tabs.
            let (w700, h) = (sp(700, scale), sp(STUDIO_H_LPX, scale));
            for tab in 0..PERSONALIZE_TABS.len() {
                let ctx = format!("700px tab {tab} @ {scale}x");
                let out = render_tab(&mut text, &st, w700, h, scale, tab);
                assert_no_overlap(&out.hits, w700, h, &ctx);
                let (is_left, is_right) = tab_markers(tab);
                let lx = out.hits.iter().filter(|(id, _)| is_left(*id)).map(|(_, r)| r.x + r.w).max().unwrap();
                let rx = out.hits.iter().filter(|(id, _)| is_right(*id)).map(|(_, r)| r.x).min().unwrap();
                assert!(lx < rx, "two columns at 700px ({ctx})");
            }

            // 699 lpx: stacks cleanly in one column.
            let w699 = sp(699, scale);
            let tall = sp(2400, scale);
            let out699 = render_tab(&mut text, &st, w699, tall, scale, 2);
            assert_no_overlap(&out699.hits, w699, tall, "699px stack");
            let (is_left, is_right) = tab_markers(2);
            let lb = out699.hits.iter().filter(|(id, _)| is_left(*id)).map(|(_, r)| r.y + r.h).max().unwrap();
            let rt = out699.hits.iter().filter(|(id, _)| is_right(*id)).map(|(_, r)| r.y).min().unwrap();
            assert!(lb <= rt, "stacks below left card under 700px");

            // At default 840 lpx, header tabs are centered cleanly near title (not pinned to far-right).
            let (w840, h840) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
            let out840 = render_tab(&mut text, &st, w840, h840, scale, 2);
            let tabs: Vec<Rect> = out840
                .hits
                .iter()
                .filter(|(id, _)| matches!(id, HitId::Tab(_)))
                .map(|(_, r)| *r)
                .collect();
            let tabs_left = tabs.iter().map(|r| r.x).min().unwrap();
            let tabs_right = tabs.iter().map(|r| r.x + r.w).max().unwrap();
            assert!(
                w840 - tabs_right >= sp(120, scale),
                "tabs not pushed to far-right corner: right margin {}px",
                w840 - tabs_right
            );
            assert!(tabs_left < w840 / 3, "tabs start near the Personalization title ({tabs_left})");
        }
    }

    #[test]
    fn test_themes_tab_all_10_cards_layout_zero_overlap_and_active_badge() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("themes-layout");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };

        for scale in [1.0f32, 1.25, 2.0] {
            let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
            let view_h = h - sp(FOOTER_LPX, scale);

            for preset in all_themes() {
                let mut st = PersonalizeState::load();
                st.apply_theme_preset(preset).unwrap();
                let ctx = format!("themes {} @ {scale}x", preset.id);
                let out = render_tab(&mut text, &st, w, h, scale, 0);
                assert!(out.content_h <= view_h, "overflows by {}px ({ctx})", out.content_h - view_h);
                assert!(out.sb_thumb.is_none(), "no scrollbar at 840x620 ({ctx})");
                assert_no_overlap(&out.hits, w, h, &ctx);

                // All 7 filter pills present and on a single row, plus sleek action bar
                let filters: Vec<Rect> = ThemeFilter::ALL
                    .iter()
                    .map(|f| {
                        out.hits
                            .iter()
                            .find(|(id, _)| *id == HitId::ThemeFilter(*f))
                            .map(|(_, r)| *r)
                            .unwrap_or_else(|| panic!("filter {f:?} missing ({ctx})"))
                    })
                    .collect();
                assert!(filters.iter().all(|r| r.y == filters[0].y), "filter pills on one row ({ctx})");

                let actions: Vec<Rect> = [
                    HitId::ThemesSaveCurrent,
                    HitId::ThemesCreateOpen,
                    HitId::ThemesImport,
                    HitId::ThemesCommunityLink,
                ]
                .into_iter()
                .map(|hid| {
                    out.hits
                        .iter()
                        .find(|(id, _)| *id == hid)
                        .map(|(_, r)| *r)
                        .unwrap_or_else(|| panic!("action button {hid:?} missing ({ctx})"))
                })
                .collect();
                assert!(actions.iter().all(|r| r.y == actions[0].y), "action bar fits on one row ({ctx})");
                assert!(actions[0].y >= filters[0].y + filters[0].h, "action bar below filters ({ctx})");

                // All 10 theme cards present in a crisp 2-column x 5-row grid
                let cards: Vec<Rect> = (0..all_themes().len())
                    .map(|i| {
                        out.hits
                            .iter()
                            .find(|(id, _)| *id == HitId::ThemeCard(i))
                            .map(|(_, r)| *r)
                            .unwrap_or_else(|| panic!("theme card {i} missing ({ctx})"))
                    })
                    .collect();
                assert_eq!(cards.len(), 10);
                for row in cards.chunks(2) {
                    assert_eq!(row[0].y, row[1].y, "pair sits on same row ({ctx})");
                    assert_eq!(row[0].h, row[1].h, "pair shares height ({ctx})");
                    assert!(row[0].x + row[0].w < row[1].x, "left col before right col ({ctx})");
                }
                for pair in cards.chunks(2).collect::<Vec<_>>().windows(2) {
                    assert!(pair[0][0].y + pair[0][0].h < pair[1][0].y, "row gap preserved ({ctx})");
                }
            }
        }
    }

    #[test]
    fn test_themes_category_filtering_and_one_click_apply_round_trip() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("themes-apply");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };

        assert_eq!(filtered_themes(ThemeFilter::All).len(), 10);
        assert_eq!(filtered_themes(ThemeFilter::Signature).len(), 3);
        assert_eq!(filtered_themes(ThemeFilter::CozyWarm).len(), 3);
        assert_eq!(filtered_themes(ThemeFilter::SoftPastel).len(), 2);
        assert_eq!(filtered_themes(ThemeFilter::Dark).len(), 6);
        assert_eq!(filtered_themes(ThemeFilter::Classic).len(), 2);

        let mut st = PersonalizeState::load();
        assert!(st.active_theme_id.is_none());

        let (w, h) = (sp(STUDIO_W_LPX, 2.0), sp(STUDIO_H_LPX, 2.0));
        for &filter in &ThemeFilter::ALL {
            assert_eq!(apply_setting_hit(&mut st, HitId::ThemeFilter(filter)), Some(false));
            assert_eq!(st.theme_filter, filter);
            let out = render_tab(&mut text, &st, w, h, 2.0, 0);
            let ctx = format!("filter {filter:?}");
            assert_no_overlap(&out.hits, w, h, &ctx);
            assert!(out.sb_thumb.is_none(), "no scrollbar ({ctx})");
            let card_hits: Vec<HitId> = out
                .hits
                .iter()
                .filter_map(|(id, _)| matches!(id, HitId::ThemeCard(_)).then_some(*id))
                .collect();
            let expected: Vec<HitId> = filtered_themes(filter)
                .into_iter()
                .map(|(i, _)| HitId::ThemeCard(i))
                .collect();
            assert_eq!(card_hits, expected, "{ctx}");
        }

        // Click Warm Cream while Cozy Warm filter is active -> applies full theme, updates tokens, preserves filter
        assert_eq!(apply_setting_hit(&mut st, HitId::ThemeFilter(ThemeFilter::CozyWarm)), Some(false));
        let warm_idx = all_themes().iter().position(|p| p.id == "warm-cream").expect("warm-cream");
        assert_eq!(apply_setting_hit(&mut st, HitId::ThemeCard(warm_idx)), Some(true));
        assert_eq!(st.theme_filter, ThemeFilter::CozyWarm, "category filter preserved on apply");
        assert_eq!(st.active_theme_id.as_deref(), Some("warm-cream"));
        assert_eq!(themes_gallery::active_theme_id().as_deref(), Some("warm-cream"));
        assert_eq!(st.apps_mode, ThemeMode::Light);
        assert_eq!(st.shell_mode, ThemeMode::Light);
        assert_eq!(st.accent, "#c85a32");
        assert_eq!(st.ui_style, UiStyle::Modern);
        assert_eq!(st.frames_corner_radius, 12);
        assert_eq!(st.wp_mode, "color");
        assert_eq!(st.wp_color, "#4a372d");
        let warm_tok = resolve_studio_tokens(&st);
        assert!(warm_tok.is_light);
        assert_eq!(warm_tok.canvas, (0xfa, 0xf5, 0xeb));
        assert_eq!(warm_tok.card, (0xff, 0xfd, 0xf8));

        // Click Amber Dusk -> switches to dark cozy theme, live scene, and dark tokens
        let amber_idx = all_themes().iter().position(|p| p.id == "amber-dusk").expect("amber-dusk");
        assert_eq!(apply_setting_hit(&mut st, HitId::ThemeCard(amber_idx)), Some(true));
        assert_eq!(st.active_theme_id.as_deref(), Some("amber-dusk"));
        assert_eq!(st.apps_mode, ThemeMode::Dark);
        assert_eq!(st.accent, "#f59e0b");
        assert_eq!(st.wp_mode, "live");
        assert_eq!(st.live_mode, "twilight-comets");
        assert_eq!(st.live_color, "gold");
        let amber_tok = resolve_studio_tokens(&st);
        assert!(!amber_tok.is_light);
        assert_eq!(amber_tok.canvas, (0x1c, 0x17, 0x14));
        assert_eq!(amber_tok.card, (0x26, 0x20, 0x1b));

        // Click Classic Sharp -> sharp 90-degree corners, classic style, static wallpaper
        let classic_idx = all_themes().iter().position(|p| p.id == "classic-sharp").expect("classic-sharp");
        assert_eq!(apply_setting_hit(&mut st, HitId::ThemeCard(classic_idx)), Some(true));
        assert_eq!(st.active_theme_id.as_deref(), Some("classic-sharp"));
        assert_eq!(st.ui_style, UiStyle::Classic);
        assert_eq!(st.frames_corner_radius, 0);
        assert_eq!(st.taskbar_style, "classic");
        assert_eq!(st.wp_mode, "picture");
        let fr = config::read(&sb.root.join("nfua/frames/config.json"));
        assert_eq!(fr.get("corner_radius"), Some(&json!(0)));
    }

    #[test]
    fn test_personalize_themes_preview_png_render() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("themes-preview");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let mut st = PersonalizeState::load();
        let obsidian = themes_gallery::find_theme("nfua-obsidian").expect("nfua-obsidian");
        st.apply_theme_preset(obsidian).unwrap();

        let scale = 2.0f32;
        let w = sp(STUDIO_W_LPX, scale) as u32;
        let h = sp(STUDIO_H_LPX, scale) as u32;
        let mut surf = ShmSurface::new_offscreen(w, h);
        let mut thumbs = HashMap::new();
        let out = render_personalize_frame(&mut surf, &mut text, &st, &mut thumbs, scale, 0, 0, None, None);
        assert!(out.sb_thumb.is_none());
        assert_no_overlap(&out.hits, w as i32, h as i32, "themes preview 200%");
        assert!(surf.pixels().iter().any(|&b| b != 0), "rendered non-empty frame");

        if let Ok(path) = env::var("NFUA_PERSONALIZE_THEMES_PREVIEW_PNG") {
            if !path.is_empty() {
                save_offscreen_tab_png(&mut text, &st, scale, 0, Path::new(&path))
                    .expect("write personalize themes preview png");
            }
        }
    }

    #[test]
    fn test_personalize_colors_preview_png_render() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("colors-preview");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };
        let mut st = PersonalizeState::load();
        st.apps_mode = ThemeMode::Dark;
        st.shell_mode = ThemeMode::Dark;
        st.accent = "#0078d7".into();
        st.wp_mode = "live".into();
        st.live_mode = "aurora-silk".into();
        st.live_color = "default".into();
        st.palette_target = PaletteTarget::Accent;
        st.frames_follow_accent = true;
        st.taskbar_accent_on = true;
        st.frames_corner_radius = 8;
        st.taskbar_alignment = "center".into();

        let scale = 2.0f32;
        let w = sp(STUDIO_W_LPX, scale) as u32;
        let h = sp(STUDIO_H_LPX, scale) as u32;
        let mut surf = ShmSurface::new_offscreen(w, h);
        let mut thumbs = HashMap::new();
        let out = render_personalize_frame(&mut surf, &mut text, &st, &mut thumbs, scale, 0, 2, None, None);
        assert!(out.sb_thumb.is_none());
        assert_no_overlap(&out.hits, w as i32, h as i32, "colors preview 200%");
        assert!(surf.pixels().iter().any(|&b| b != 0), "rendered non-empty frame");

        if let Ok(path) = env::var("NFUA_PERSONALIZE_PREVIEW_PNG") {
            if !path.is_empty() {
                save_offscreen_tab_png(&mut text, &st, scale, 2, Path::new(&path))
                    .expect("write personalize colors preview png");
            }
        }
    }

    #[test]
    fn test_personalize_i18n_renders_uk_and_de_cleanly_without_overflow() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("i18n-uk-de");
        let Some(mut text) = TextEngine::new(None) else {
            return; // no fonts on this machine: nothing to render with
        };

        // English baseline verification
        let _ = PersonalizeState::load();
        assert_eq!(i18n::active_locale(), "en");
        assert_eq!(i18n::t(MsgKey::Personalize), "Personalize");
        assert_eq!(
            PERSONALIZE_TAB_KEYS.map(i18n::t),
            ["Themes", "Background", "Colors", "Layout & Style", "Desktop & Icons"]
        );
        assert_eq!(
            [wp_mode_label("picture"), wp_mode_label("color"), wp_mode_label("live")],
            ["Static Wallpaper", "Solid Color", "Live Wallpaper"]
        );
        assert_eq!(PaletteTarget::Accent.label(), "Accent color");

        let locale_cfg = sb.root.join("nfua/locale.json");
        for (lang, expected_title, expected_close, expected_reset) in [
            ("uk", "Персоналізація", "Закрити", "Скинути"),
            ("de", "Personalisieren", "Schließen", "Zurücksetzen"),
        ] {
            // Simulate Settings switching the persisted locale file; PersonalizeState::load()
            // must call reload_active_locale() and reflect the new language immediately.
            i18n::save_locale_to(&locale_cfg, lang).expect("persist locale");
            let mut st = PersonalizeState::load();
            assert_eq!(i18n::active_locale(), lang);
            assert_eq!(i18n::t(MsgKey::Personalize), expected_title);
            assert_eq!(i18n::t(MsgKey::Close), expected_close);
            assert_eq!(i18n::t(MsgKey::Reset), expected_reset);
            assert_eq!(PaletteTarget::Accent.label(), i18n::t(MsgKey::AccentColor));
            assert_eq!(wp_mode_label("picture"), i18n::t(MsgKey::StaticWallpaper));
            assert_eq!(wp_mode_label("color"), i18n::t(MsgKey::SolidColor));
            assert_eq!(wp_mode_label("live"), i18n::t(MsgKey::LiveWallpaper));

            for scale in [1.0f32, 2.0] {
                let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
                let view_h = h - sp(FOOTER_LPX, scale);
                for wp_mode in ["picture", "color", "slideshow", "live"] {
                    st.wp_mode = wp_mode.to_string();
                    st.custom_mode_open = true;
                    st.fps_custom_open = true;
                    for mode in [ThemeMode::Dark, ThemeMode::Light] {
                        st.apps_mode = mode;
                        for tab in 0..PERSONALIZE_TAB_KEYS.len() {
                            let ctx = format!("locale={lang} tab={tab} {wp_mode} {mode:?} @ {scale}x");
                            let out = render_tab(&mut text, &st, w, h, scale, tab);
                            assert_no_overlap(&out.hits, w, h, &ctx);
                            assert!(
                                out.content_h <= view_h,
                                "overflows by {}px ({ctx}); content_h={} view_h={view_h}",
                                out.content_h - view_h,
                                out.content_h
                            );
                            assert!(out.sb_thumb.is_none(), "no scrollbar at 840x620 ({ctx})");
                            let tab_count = out
                                .hits
                                .iter()
                                .filter(|(id, _)| matches!(id, HitId::Tab(_)))
                                .count();
                            assert_eq!(tab_count, PERSONALIZE_TAB_KEYS.len(), "all 5 tabs visible ({ctx})");
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn test_wave6_five_new_live_scenes_render_and_click_roundtrip() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("wave6-live-roundtrip");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };

        let expected_wave6 = [
            ("cozy-embers", "Cozy Embers"),
            ("synthwave-grid", "Synthwave Grid"),
            ("bioluminescent", "Bioluminescent"),
            ("digital-rain", "Digital Rain"),
            ("constellation", "Constellation"),
            ("solar-system", "Solar System"),
        ];

        for scale in [1.0f32, 2.0] {
            let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
            let view_h = h - sp(FOOTER_LPX, scale);
            let mut st = PersonalizeState::load();
            for &(key, label) in &expected_wave6 {
                let idx = LIVE_PRESETS
                    .iter()
                    .position(|(k, l)| *k == key && *l == label)
                    .unwrap_or_else(|| panic!("missing Wave 6 preset {key} ({label})"));
                let out = render_tab(&mut text, &st, w, h, scale, 1);
                let ctx = format!("wave6 {key} @ {scale}x");
                assert!(out.sb_thumb.is_none(), "no scrollbar ({ctx})");
                assert_no_overlap(&out.hits, w, h, &ctx);
                let pill_r = out
                    .hits
                    .iter()
                    .find(|(id, _)| *id == HitId::LivePreset(idx))
                    .map(|(_, r)| *r)
                    .unwrap_or_else(|| panic!("pill {idx} ({key}) rendered ({ctx})"));
                assert!(pill_r.y + pill_r.h <= view_h, "pill above footer ({ctx})");

                assert_eq!(apply_setting_hit(&mut st, HitId::LivePreset(idx)), Some(true));
                assert_eq!(st.wp_mode, "live");
                assert_eq!(st.live_mode, key);
                let dcfg = config::read(&sb.root.join("nfua/desktop/config.json"));
                assert_eq!(config::get_in(&dcfg, "wallpaper.live"), Some(&json!(key)));
                assert_eq!(PersonalizeState::load().live_mode, key);
                assert_eq!(crate::live_engine::LiveScene::parse(key, "off").label(), key);
            }
        }
    }

    #[test]
    fn test_save_current_as_custom_theme_roundtrip_and_delete() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("save-current-theme");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };

        let mut st = PersonalizeState::load();
        st.set_color_mode(1); // Dark
        st.pick_palette_color(Some("#ff2e63"));
        st.set_live_mode("cozy-embers");
        st.set_live_color("gold");
        st.set_corner_radius(12);
        st.set_ui_style(UiStyle::Modern);

        // Save Current snapshots exclusively into sandbox XDG_CONFIG_HOME/nfua/themes/
        // without altering live desktop/theme config files on disk.
        assert_eq!(apply_setting_hit(&mut st, HitId::ThemesSaveCurrent), Some(false));
        assert_eq!(st.user_themes.len(), 1);
        assert_eq!(st.user_themes[0].name, "My Custom Look");
        assert_eq!(st.user_themes[0].author, "User");
        assert_eq!(st.user_themes[0].id, "my-custom-look");
        assert!(st.active_theme_id.is_none());
        assert!(st.status_msg.contains("My Custom Look"));
        let theme_file = sb.root.join("nfua/themes/my-custom-look.nfua-theme.json");
        assert!(theme_file.is_file(), "saved theme file exists in sandboxed XDG_CONFIG_HOME");

        // Second Save Current never clobbers the first one
        st.pick_palette_color(Some("#14f195"));
        let second = st.save_current_as_custom().expect("second save current");
        assert_eq!(second.id, "my-custom-look-2");
        assert_eq!(st.user_themes.len(), 2);

        // Built-in cards have zero delete buttons; custom cards have dedicated delete buttons
        let (w, h) = (sp(STUDIO_W_LPX, 2.0), sp(STUDIO_H_LPX, 2.0));
        let mut surf = ShmSurface::new_offscreen(w as u32, h as u32);
        let mut thumbs = HashMap::new();
        let out = render_personalize_frame(&mut surf, &mut text, &st, &mut thumbs, 2.0, 0, 0, None, None);
        assert_no_overlap(&out.hits, w, h, "themes with 2 saved custom cards");
        let del_hits: Vec<HitId> = out
            .hits
            .iter()
            .filter_map(|(id, _)| matches!(id, HitId::CustomThemeDelete(_)).then_some(*id))
            .collect();
        assert_eq!(del_hits.len(), st.user_themes.len(), "only custom cards expose delete buttons");

        // Switch away to built-in obsidian, then apply custom theme card back
        let obsidian = themes_gallery::find_theme("nfua-obsidian").expect("nfua-obsidian");
        st.apply_theme_preset(obsidian).unwrap();
        assert_eq!(st.active_theme_id.as_deref(), Some("nfua-obsidian"));

        let first_idx = st
            .user_themes
            .iter()
            .position(|t| t.id == "my-custom-look")
            .expect("first saved theme");
        assert_eq!(apply_setting_hit(&mut st, HitId::CustomThemeCard(first_idx)), Some(true));
        assert_eq!(st.active_theme_id.as_deref(), Some("my-custom-look"));
        assert_eq!(st.accent, "#ff2e63");
        assert_eq!(st.wp_mode, "live");
        assert_eq!(st.live_mode, "cozy-embers");
        assert_eq!(st.live_color, "gold");

        // Deleting removes only that custom theme from disk and state
        let del_idx = st
            .user_themes
            .iter()
            .position(|t| t.id == "my-custom-look")
            .unwrap();
        assert_eq!(apply_setting_hit(&mut st, HitId::CustomThemeDelete(del_idx)), Some(false));
        assert!(!theme_file.exists());
        assert!(st.active_theme_id.is_none());
        assert!(PersonalizeState::load().active_theme_id.is_none());
        assert_eq!(st.user_themes.len(), 1);
        assert_eq!(st.user_themes[0].id, "my-custom-look-2");
        assert_eq!(themes_gallery::all_themes().len(), 10);
    }

    #[test]
    fn test_theme_creator_wcag_contrast_and_auto_fix_ink_and_export_import() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let sb = SandboxEnv::new("theme-creator-wcag");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };

        let mut st = PersonalizeState::load();
        st.set_color_mode(1); // Start from dark look
        let mut cr = ThemeCreatorState::from_current(&st);
        cr.set_name("Neon Ocean 4K");
        assert_eq!(cr.theme.id, "neon-ocean-4k");

        // Collision against a built-in theme ID gets `-custom` suffix
        cr.set_name("NFUA Obsidian");
        assert_eq!(cr.theme.id, "nfua-obsidian-custom");
        cr.set_name("Neon Ocean");
        assert_eq!(cr.theme.name, "Neon Ocean");

        // Deliberately pick a bright Canvas/Card against light text -> WCAG AA fails (< 4.5:1)
        assert!(cr.theme.dark_mode);
        cr.theme.text_fg = (0xf4, 0xf6, 0xfb);
        cr.theme.muted_fg = (0xc8, 0xd0, 0xdd);
        assert!(cr.set_slot_hex(CreatorColorSlot::Canvas, "#f4f6f9"));
        assert!(cr.set_slot_hex(CreatorColorSlot::Card, "#ffffff"));
        assert!(cr.min_primary_contrast() < 4.5, "bright surface + light ink fails WCAG AA");
        assert!(!cr.contrast_report().passes_aa);

        // Render failing overlay across 1.0x and 2.0x -> zero overlap
        for scale in [1.0f32, 2.0] {
            let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
            let mut surf = ShmSurface::new_offscreen(w as u32, h as u32);
            let mut thumbs = HashMap::new();
            let out = render_personalize_frame_with_creator(
                &mut surf,
                &mut text,
                &st,
                &mut thumbs,
                scale,
                0,
                0,
                None,
                None,
                Some(&cr),
            );
            assert_no_overlap(&out.hits, w, h, &format!("creator fail @ {scale}x"));
            for required in [
                HitId::CreatorCancel,
                HitId::CreatorSaveApply,
                HitId::CreatorExport,
                HitId::CreatorAutoFixInk,
                HitId::CreatorNameField,
                HitId::CreatorHexField,
            ] {
                assert!(out.hits.iter().any(|(id, _)| *id == required), "{required:?} missing @ {scale}x");
            }
            assert!(
                !out.hits.iter().any(|(id, _)| matches!(id, HitId::ThemeCard(_) | HitId::ThemesSaveCurrent)),
                "modal overlay replaces background hits"
            );
        }

        // Click 1-click Auto-Fix Ink -> contrast rises above 4.5:1 & WCAG AA passes
        assert_eq!(
            apply_creator_hit(&mut st, &mut cr, HitId::CreatorAutoFixInk),
            Some(CreatorAction::Redraw)
        );
        let fixed = cr.contrast_report();
        assert!(fixed.passes_aa, "Auto-Fix Ink restores WCAG AA: {fixed:?}");
        assert!(cr.min_primary_contrast() >= 4.5);

        // Inverse: Light mode with near-black canvas + dark ink -> Auto-Fix Ink picks readable light ink
        assert_eq!(
            apply_creator_hit(&mut st, &mut cr, HitId::CreatorMode(1)),
            Some(CreatorAction::Redraw)
        );
        assert!(!cr.theme.dark_mode);
        cr.theme.text_fg = (0x12, 0x16, 0x1e);
        assert!(cr.set_slot_hex(CreatorColorSlot::Canvas, "#07090d"));
        assert!(cr.set_slot_hex(CreatorColorSlot::Card, "#0e1218"));
        assert!(!cr.contrast_report().passes_aa);
        assert_eq!(
            apply_creator_hit(&mut st, &mut cr, HitId::CreatorAutoFixInk),
            Some(CreatorAction::Redraw)
        );
        assert!(cr.contrast_report().passes_aa);
        assert!(cr.min_primary_contrast() >= 4.5);

        // Configure Dark dark/sharp palette via UI hits + typed Accent Hex + Constellation live scene
        assert_eq!(apply_creator_hit(&mut st, &mut cr, HitId::CreatorMode(0)), Some(CreatorAction::Redraw));
        assert_eq!(apply_creator_hit(&mut st, &mut cr, HitId::CreatorCorners(1)), Some(CreatorAction::Redraw));
        assert!(!cr.theme.rounded_corners);
        assert_eq!(apply_creator_hit(&mut st, &mut cr, HitId::CreatorColorSlot(2)), Some(CreatorAction::Redraw));
        assert_eq!(apply_creator_hit(&mut st, &mut cr, HitId::CreatorHexField), Some(CreatorAction::Redraw));
        for _ in 0..7 {
            cr.backspace_hex();
        }
        for c in ['1', '4', 'f', '1', '9', '5'] {
            assert!(cr.push_hex_char(c));
        }
        assert_eq!(cr.theme.accent_hex, "#14f195");

        // Exercise all 3 wallpaper modes inside the creator renderer (`live`, `static`, `color`)
        for (mode_idx, expected_mode) in [(1, "static"), (2, "color"), (0, "live")] {
            assert_eq!(apply_creator_hit(&mut st, &mut cr, HitId::CreatorWpMode(mode_idx)), Some(CreatorAction::Redraw));
            assert_eq!(cr.theme.wallpaper_mode, expected_mode);
            let (w, h) = (sp(STUDIO_W_LPX, 2.0), sp(STUDIO_H_LPX, 2.0));
            let mut surf = ShmSurface::new_offscreen(w as u32, h as u32);
            let mut thumbs = HashMap::new();
            let out = render_personalize_frame_with_creator(
                &mut surf,
                &mut text,
                &st,
                &mut thumbs,
                2.0,
                0,
                0,
                None,
                None,
                Some(&cr),
            );
            assert_no_overlap(&out.hits, w, h, &format!("creator wp_mode={expected_mode} @ 2.0x"));
        }

        // Select Wave 6 Constellation scene & Northern Lights color in Creator
        let const_idx = CREATOR_LIVE_SCENES
            .iter()
            .position(|(k, _)| *k == "constellation")
            .expect("constellation in CREATOR_LIVE_SCENES");
        assert_eq!(
            apply_creator_hit(&mut st, &mut cr, HitId::CreatorWpScene(const_idx)),
            Some(CreatorAction::Redraw)
        );
        assert_eq!(cr.theme.wallpaper_scene.as_deref(), Some("constellation"));
        assert_eq!(apply_creator_hit(&mut st, &mut cr, HitId::CreatorAutoFixInk), Some(CreatorAction::Redraw));
        assert!(cr.contrast_report().passes_aa);

        // Save & Apply
        assert_eq!(
            apply_creator_hit(&mut st, &mut cr, HitId::CreatorSaveApply),
            Some(CreatorAction::SavedAndApplied)
        );
        assert_eq!(st.active_theme_id.as_deref(), Some("neon-ocean"));
        assert_eq!(st.accent, "#14f195");
        assert_eq!(st.wp_mode, "live");
        assert_eq!(st.live_mode, "constellation");
        assert_eq!(st.frames_corner_radius, 0);
        assert_eq!(PersonalizeState::load().live_mode, "constellation");

        // Export to file -> delete saved copy -> Import .nfua-theme.json -> re-applied and restored
        let export_path = sb.root.join("exported-neon-ocean.nfua-theme.json");
        cr.export_to_path(&export_path).expect("export theme json");
        assert!(export_path.is_file());

        let idx = st.user_themes.iter().position(|t| t.id == "neon-ocean").unwrap();
        st.delete_custom_theme(idx).unwrap();
        assert!(st.user_themes.is_empty());

        let imported = st.import_and_apply_theme_file(&export_path).expect("import & apply theme");
        assert_eq!(imported.id, "neon-ocean");
        assert_eq!(st.user_themes.len(), 1);
        assert_eq!(st.active_theme_id.as_deref(), Some("neon-ocean"));
        assert_eq!(st.live_mode, "constellation");
    }

    #[test]
    fn test_themes_gallery_with_custom_cards_zero_overlap_and_custom_filter() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("themes-custom-layout");
        let Some(mut text) = TextEngine::new(None) else {
            return;
        };

        let mut st = PersonalizeState::load();
        st.set_color_mode(1);
        st.pick_palette_color(Some("#38bdf8"));
        st.save_current_as_custom().unwrap();
        st.pick_palette_color(Some("#f59e0b"));
        st.save_current_as_custom().unwrap();
        assert_eq!(st.user_themes.len(), 2);

        for scale in [1.0f32, 2.0] {
            let (w, h) = (sp(STUDIO_W_LPX, scale), sp(STUDIO_H_LPX, scale));
            // Custom filter fits cleanly at 840x620 with zero scroll, zero overlap, and delete buttons only on custom cards
            st.theme_filter = ThemeFilter::Custom;
            let out_custom = render_tab(&mut text, &st, w, h, scale, 0);
            let ctx = format!("custom filter @ {scale}x");
            assert!(out_custom.sb_thumb.is_none(), "custom filter has no scrollbar ({ctx})");
            assert_no_overlap(&out_custom.hits, w, h, &ctx);
            assert!(
                !out_custom.hits.iter().any(|(id, _)| matches!(id, HitId::ThemeCard(_))),
                "no built-in card under Custom filter ({ctx})"
            );
            for ci in 0..2 {
                let card_r = out_custom
                    .hits
                    .iter()
                    .find(|(id, _)| *id == HitId::CustomThemeCard(ci))
                    .map(|(_, r)| *r)
                    .unwrap();
                let del_r = out_custom
                    .hits
                    .iter()
                    .find(|(id, _)| *id == HitId::CustomThemeDelete(ci))
                    .map(|(_, r)| *r)
                    .unwrap();
                assert!(card_r.x + card_r.w <= del_r.x, "card and delete rects strictly disjoint ({ctx})");
            }

            // All filter with custom themes present + scroll to bottom: zero overlap everywhere
            st.theme_filter = ThemeFilter::All;
            let out_all = render_tab(&mut text, &st, w, h, scale, 0);
            assert_no_overlap(&out_all.hits, w, h, &format!("all top @ {scale}x"));
            let view_h = h - sp(FOOTER_LPX, scale);
            let scroll = (out_all.content_h - view_h).max(0);
            let mut surf = ShmSurface::new_offscreen(w as u32, h as u32);
            let mut thumbs = HashMap::new();
            let out_bot = render_personalize_frame(&mut surf, &mut text, &st, &mut thumbs, scale, scroll, 0, None, None);
            assert_no_overlap(&out_bot.hits, w, h, &format!("all bottom @ {scale}x"));
        }
    }

    #[test]
    fn test_theme_mini_preview_3x3_logo_has_strict_90_degree_corners() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let _sb = SandboxEnv::new("logo-sharp-90");
        let tok = ModernTokens::for_palette(nfua_common_rs::modern_ui::ModernPaletteId::TitaniumNeon, false, "#38bdf8");
        let scale = 2.0f32;
        let r = Rect::new(20, 20, 140, 120);

        for rounded in [false, true] {
            let mut ct = CustomTheme::capture_current("Sharp Logo Test", "User");
            ct.rounded_corners = rounded;
            ct.preview_swatches = [(0x06, 0x07, 0x09), (0x12, 0x15, 0x1c), (0x1a, 0x1f, 0x29), (0x38, 0xbd, 0xf8)];
            ct.taskbar_tint_hex = Some("#0c1018".to_string());
            let spec = ThemeCardSpec::from_custom(&ct);

            let mut surf = ShmSurface::new_offscreen(180, 160);
            surf.clear(tok.card);
            draw_theme_mini_preview_spec(&mut surf, &spec, r, false, scale, &tok);

            // Mirror the exact 3x3 logo cell geometry from `draw_theme_mini_preview_spec`
            let tb_h = (r.h * 23 / 100).clamp(sp(11, scale), sp(15, scale)).min(r.h / 2);
            let tb_y = r.y + r.h - tb_h;
            let sq = ((tb_h - sp(4, scale)).max(5) / 4).clamp(1, sp(2, scale).max(2));
            let sq_gap = if sq >= 3 { sp(1, scale).max(1) } else { 1 };
            let logo_sz = sq * 3 + sq_gap * 2;
            let tile_sz = (logo_sz + sp(1, scale)).min((tb_h - sp(3, scale)).max(logo_sz));
            let item_gap = sp(4, scale);
            let group_w = logo_sz + item_gap + 2 * tile_sz + item_gap;
            let gx = r.x + ((r.w - group_w) / 2).max(sp(4, scale));
            let ly = tb_y + (tb_h - logo_sz) / 2;

            let px = |x: i32, y: i32| -> (u8, u8, u8) {
                let o = ((y as u32 * surf.width() + x as u32) * 4) as usize;
                let p = surf.pixels();
                (p[o + 2], p[o + 1], p[o])
            };

            assert!(sq >= 3, "logo tiles large enough to inspect corners");
            for row in 0..3 {
                for col_i in 0..3 {
                    let expected = if row == 1 && col_i == 1 {
                        NFUA_LOGO_YELLOW
                    } else {
                        NFUA_LOGO_BLUE
                    };
                    let sx = gx + col_i * (sq + sq_gap);
                    let sy = ly + row * (sq + sq_gap);
                    // All 4 exact 90-degree outer corners of every 3x3 square must be solid, un-rounded
                    for (cx, cy) in [
                        (sx, sy),
                        (sx + sq - 1, sy),
                        (sx, sy + sq - 1),
                        (sx + sq - 1, sy + sq - 1),
                    ] {
                        assert_eq!(px(cx, cy), expected, "rounded={rounded} cell ({row},{col_i}) corner ({cx},{cy})");
                    }
                }
            }
        }
    }
}
