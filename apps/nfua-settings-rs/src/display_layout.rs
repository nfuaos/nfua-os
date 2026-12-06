//! Per-monitor scale on X11: layout math, `display-mode.json` and the commands that apply it.
//!
//! X11 has one scale for the whole session. Everything is drawn at the largest scale any monitor wants
//! (the *global* scale), and a monitor that wants less shows a proportionally larger part of the
//! framebuffer, shrunk by the GPU (`xrandr --scale`, or `ViewPortIn` with the NVIDIA driver). The monitor
//! with the largest scale, and every single monitor, stays at 1x1: native pixels, no cost.
//!
//! Only [`live_run`] starts anything. It refuses in unit tests, harnesses and automation sessions; the
//! functions here take the runner as an argument so that tests hand in a stand-in.

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use nfua_common_rs::{config, paths, shm_surface};
use serde_json::{json, Map, Value};

use crate::adv_display::{self, AdvancedDisplayInfo, DisplayOutput};
use crate::{backends, sys_backends};

/// Scales offered for each monitor.
pub const SCALES: [f64; 8] = [1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 3.0];
/// How long a change waits for "Keep changes".
pub const REVERT_AFTER: Duration = Duration::from_secs(15);
/// Largest framebuffer side the X protocol can address.
const MAX_SIDE: i64 = 32767;
/// Two rates this close are the same mode.
const RATE_SLACK: f64 = 0.5;
/// A live rate this close to the saved one needs no mode switch at sign-in (59.94 vs 60.00 and the
/// like: switching would only re-sync the monitor for a rounding difference).
const SIGN_IN_RATE_SLACK: f64 = 0.6;
/// The Xorg snippet the helper keeps (`io.github.nfuaos.Gpu1.ApplyDisplayXorg`).
pub const XORG_FILE: &str = "/etc/X11/xorg.conf.d/25-nfua-display.conf";
const XORG_HEADER: &str = "# Managed by NFUA OS Display Initializer";

pub type CmdResult = Option<(i32, String, String)>;
/// Starts a program with arguments; `None` when it is not installed.
pub type Run<'a> = dyn FnMut(&str, &[String]) -> CmdResult + 'a;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl Rect {
    pub fn right(self) -> i32 {
        self.x + self.w
    }
    pub fn bottom(self) -> i32 {
        self.y + self.h
    }
    /// Shared length along x and y; negative is the gap between the two.
    fn shared(self, o: Rect) -> (i32, i32) {
        (
            self.right().min(o.right()) - self.x.max(o.x),
            self.bottom().min(o.bottom()) - self.y.max(o.y),
        )
    }
    pub fn overlaps(self, o: Rect) -> bool {
        let (x, y) = self.shared(o);
        x > 0 && y > 0
    }
}

/// One monitor: its panel mode, the scale wanted for it and its part of the framebuffer.
#[derive(Debug, Clone, PartialEq)]
pub struct Monitor {
    pub output: String,
    pub w: u32,
    pub h: u32,
    pub rate: f64,
    pub rotation: String,
    pub primary: bool,
    pub scale: f64,
    pub rect: Rect,
}

impl Monitor {
    fn portrait(&self) -> bool {
        matches!(self.rotation.as_str(), "left" | "right")
    }

    /// The mode the way the monitor stands.
    fn upright(&self) -> (u32, u32) {
        if self.portrait() { (self.h, self.w) } else { (self.w, self.h) }
    }

    /// Framebuffer pixels per panel pixel, across and down. They differ by rounding only.
    fn ratio(&self) -> (f64, f64) {
        let (w, h) = self.upright();
        let of = |fb: i32, panel: u32| if panel == 0 { 1.0 } else { f64::from(fb) / f64::from(panel) };
        (of(self.rect.w, w), of(self.rect.h, h))
    }

    pub fn scaled(&self) -> bool {
        (self.rect.w as u32, self.rect.h as u32) != self.upright()
    }

    /// Its part of the framebuffer is its mode, pixel for pixel.
    pub fn fit_native(&mut self) {
        let (w, h) = self.upright();
        (self.rect.w, self.rect.h) = (w as i32, h as i32);
    }

    /// Size its part of the framebuffer needs when the session draws at `global`.
    fn fit(&mut self, global: f64) {
        let (w, h) = self.upright();
        let ratio = global / self.scale;
        (self.rect.w, self.rect.h) = (framebuffer_len(w, ratio), framebuffer_len(h, ratio));
    }

    /// Same picture on the screen, whatever the scale bookkeeping says.
    fn shows_same(&self, o: &Monitor) -> bool {
        self.output == o.output
            && (self.w, self.h, self.rect) == (o.w, o.h, o.rect)
            && self.rotation == o.rotation
            && (self.rate - o.rate).abs() <= RATE_SLACK
    }
}

// ------------------------------------------------------------------------------ layout math

/// The offered scale closest to `v`.
pub fn snap_scale(v: f64) -> f64 {
    SCALES
        .into_iter()
        .min_by(|a, b| (a - v).abs().total_cmp(&(b - v).abs()))
        .unwrap_or(1.0)
}

/// The scale the session draws at.
pub fn global_scale_of(monitors: &[Monitor]) -> f64 {
    monitors.iter().map(|m| m.scale).fold(1.0, f64::max)
}

/// Framebuffer pixels behind `panel` pixels. X keeps the factor as 16.16 fixed point and rounds the
/// transformed size up, so the same is done here; an edge off by one would be a gap or an overlap.
pub fn framebuffer_len(panel: u32, ratio: f64) -> i32 {
    let fixed = (ratio * 65536.0) as u64;
    ((u64::from(panel) * fixed).div_ceil(65536)) as i32
}

#[derive(Clone, Copy, PartialEq)]
enum Side {
    Right,
    Left,
    Below,
    Above,
}

/// On which side of `j` monitor `i` stands.
fn side_of(i: Rect, j: Rect) -> Side {
    let (sx, sy) = i.shared(j);
    let dx = i64::from(2 * i.x + i.w) - i64::from(2 * j.x + j.w);
    let dy = i64::from(2 * i.y + i.h) - i64::from(2 * j.y + j.h);
    // The axis with the smaller shared length is the one that separates them.
    if sx <= sy {
        if dx >= 0 { Side::Right } else { Side::Left }
    } else if dy >= 0 {
        Side::Below
    } else {
        Side::Above
    }
}

/// Start of a monitor along the edge it shares with its neighbour. `(start, length)` before, lengths
/// after. Aligned edges and centres stay aligned, anything else moves in proportion.
fn along(i: (i32, i32), j: (i32, i32), new_i: i32, new_j: i32) -> i32 {
    let off = i.0 - j.0;
    let want = if off == 0 {
        0
    } else if i.0 + i.1 == j.0 + j.1 {
        new_j - new_i
    } else if (2 * i.0 + i.1 - 2 * j.0 - j.1).abs() <= 1 && (new_i, new_j) != (i.1, j.1) {
        (new_j - new_i) / 2
    } else {
        let (new, old) = if off > 0 { (new_j, j.1) } else { (new_i, i.1) };
        (i64::from(off) * i64::from(new) / i64::from(old.max(1))) as i32
    };
    // At least one shared pixel, or the pointer could not cross. A zero-sized output (no mode
    // reported yet) has no pixel to share: keep the edges aligned instead of panicking on an
    // inverted `clamp` range.
    let (lo, hi) = (1 - new_i, new_j - 1);
    if lo > hi {
        return 0;
    }
    want.clamp(lo, hi)
}

/// Give every monitor the framebuffer part its scale needs and close the arrangement up again: touching
/// edges, no gaps, no overlaps. `rect` holds where each one is now. An arrangement that already fits
/// comes back unchanged.
pub fn plan(monitors: &[Monitor]) -> Result<Vec<Monitor>, String> {
    let global = global_scale_of(monitors);
    let old: Vec<Rect> = monitors.iter().map(|m| m.rect).collect();
    let mut out = monitors.to_vec();
    for m in &mut out {
        if m.w == 0 || m.h == 0 || !SCALES.contains(&m.scale) {
            return Err(format!("{}: invalid mode or scale", m.output));
        }
        m.fit(global);
    }
    let Some(first) = (0..out.len()).min_by_key(|&i| (old[i].x, old[i].y)) else {
        return Ok(out);
    };
    (out[first].rect.x, out[first].rect.y) = (0, 0);
    let mut placed = vec![first];
    while placed.len() < out.len() {
        // The closest pair first; of several touching ones that with the longest common edge.
        let Some((i, j)) = (0..out.len())
            .filter(|i| !placed.contains(i))
            .flat_map(|i| placed.iter().map(move |&j| (i, j)))
            .min_by_key(|&(i, j)| {
                let (sx, sy) = old[i].shared(old[j]);
                let gap = i64::from((-sx).max(0)) + i64::from((-sy).max(0));
                (gap, -i64::from(sx.max(sy)), i, j)
            })
        else {
            break;
        };
        let (oi, oj, nj) = (old[i], old[j], out[j].rect);
        let mut r = out[i].rect;
        let side = side_of(oi, oj);
        match side {
            Side::Right | Side::Left => {
                r.x = if side == Side::Right { nj.right() } else { nj.x - r.w };
                r.y = nj.y + along((oi.y, oi.h), (oj.y, oj.h), r.h, nj.h);
            }
            Side::Below | Side::Above => {
                r.y = if side == Side::Below { nj.bottom() } else { nj.y - r.h };
                r.x = nj.x + along((oi.x, oi.w), (oj.x, oj.w), r.w, nj.w);
            }
        }
        // A third monitor may have grown into this place: move on past it.
        while let Some(k) = placed.iter().map(|&k| out[k].rect).find(|k| k.overlaps(r)) {
            match side {
                Side::Right => r.x = k.right(),
                Side::Left => r.x = k.x - r.w,
                Side::Below => r.y = k.bottom(),
                Side::Above => r.y = k.y - r.h,
            }
        }
        out[i].rect = r;
        placed.push(i);
    }
    let x0 = out.iter().map(|m| m.rect.x).min().unwrap_or(0);
    let y0 = out.iter().map(|m| m.rect.y).min().unwrap_or(0);
    for m in &mut out {
        m.rect.x -= x0;
        m.rect.y -= y0;
        if i64::from(m.rect.right()) > MAX_SIDE || i64::from(m.rect.bottom()) > MAX_SIDE {
            return Err("These scales need a larger desktop than X11 supports.".into());
        }
    }
    Ok(out)
}

/// Monitors showing the same or overlapping parts of the desktop ("Duplicate").
pub fn duplicated(monitors: &[Monitor]) -> bool {
    monitors
        .iter()
        .enumerate()
        .any(|(i, a)| monitors[i + 1..].iter().any(|b| a.rect.overlaps(b.rect)))
}

// ------------------------------------------------------------------------------ live state

/// The scale the session draws at now.
pub fn session_scale() -> f64 {
    config::read(&paths::shell_file("scale.json"))
        .get("scale")
        .and_then(|v| v.as_f64().or_else(|| v.as_str()?.trim().parse().ok()))
        .filter(|s| s.is_finite() && (1.0..=4.0).contains(s))
        .unwrap_or_else(|| f64::from(shm_surface::detect_scale_strict(None, 0)))
}

/// A connected monitor as a [`Monitor`]; one that is off gets its best mode.
fn monitor_of(o: &DisplayOutput, global: f64) -> Option<Monitor> {
    let mode = o
        .current
        .as_ref()
        .or_else(|| o.modes.iter().find(|m| m.preferred))
        .or_else(|| o.modes.first())?;
    let mut m = Monitor {
        output: o.output.clone(),
        w: mode.w,
        h: mode.h,
        rate: mode.rate,
        rotation: o.rotation.clone(),
        primary: o.primary,
        scale: 1.0,
        rect: Rect { x: o.x, y: o.y, w: o.fb_w as i32, h: o.fb_h as i32 },
    };
    if m.rect.w == 0 || m.rect.h == 0 {
        m.fit_native();
    }
    m.scale = snap_scale(global / m.ratio().0);
    Some(m)
}

/// Every monitor that shows a picture now.
pub fn active_monitors(outputs: &[DisplayOutput], global: f64) -> Vec<Monitor> {
    outputs
        .iter()
        .filter(|o| o.current.is_some())
        .filter_map(|o| monitor_of(o, global))
        .collect()
}

// ------------------------------------------------------------------------------ commands

fn factor_text(v: f64) -> String {
    let s = format!("{v:.9}");
    s.trim_end_matches('0').trim_end_matches('.').to_string()
}

/// One `xrandr` call for the whole arrangement, so the monitors never pass through a broken one.
pub fn xrandr_args(want: &[Monitor], now: &[Monitor]) -> Vec<String> {
    let mut a: Vec<String> = Vec::new();
    for m in want {
        let was = now.iter().find(|n| n.output == m.output);
        let r = m.rect;
        let (fx, fy) = m.ratio();
        let mut opt = |name: &str, value: String| a.extend([name.to_string(), value]);
        opt("--output", m.output.clone());
        opt("--mode", format!("{}x{}", m.w, m.h));
        opt("--rate", format!("{:.2}", m.rate));
        if was.map_or("normal", |n| n.rotation.as_str()) != m.rotation {
            opt("--rotate", m.rotation.clone());
        }
        opt("--scale", format!("{}x{}", factor_text(fx), factor_text(fy)));
        opt("--pos", format!("{}x{}", r.x, r.y));
        if m.scaled() {
            // Exactly its own part: the pointer reaches every pixel and nothing scrolls.
            opt("--panning", format!("{}x{}+{}+{}", r.w, r.h, r.x, r.y));
        } else if was.is_some_and(Monitor::scaled) {
            opt("--panning", "0x0".into());
        }
    }
    a
}

/// `(program, arguments)` that bring up `want`.
fn command_for(info: &AdvancedDisplayInfo, want: &[Monitor], now: &[Monitor]) -> (String, Vec<String>) {
    if info.backend == "nvidia" && info.has_nvidia_settings {
        // RandR calls would make the driver forget the variable refresh setting of the mode.
        let meta = adv_display::build_nvidia_layout(live_metamode(info), want, now, keeps_vrr_off(info));
        return ("nvidia-settings".into(), vec!["-a".into(), format!("CurrentMetaMode={meta}")]);
    }
    ("xrandr".into(), xrandr_args(want, now))
}

fn keeps_vrr_off(info: &AdvancedDisplayInfo) -> bool {
    !info.vrr_on || info.xorg_vrr_blocked
}

fn live_metamode(info: &AdvancedDisplayInfo) -> &str {
    match info.row_value("metamode") {
        adv_display::NA_TEXT => "",
        m => m,
    }
}

/// Why the displays must not be touched here, if so.
pub fn refusal() -> Option<String> {
    (cfg!(test) || backends::is_sandboxed() || paths::in_test() || paths::in_automation())
        .then(|| "Dry-run: blocked display change in automation/sandbox session.".into())
}

/// The only runner that starts real programs.
pub fn live_run(prog: &str, args: &[String]) -> CmdResult {
    if let Some(why) = refusal() {
        return Some((1, String::new(), why));
    }
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    adv_display::run_cmd_c(prog, &args)
}

fn run_checked(run: &mut Run<'_>, (prog, args): &(String, Vec<String>)) -> Result<(), String> {
    let (rc, out, err) = run(prog, args).ok_or_else(|| format!("{prog} is not installed"))?;
    // nvidia-settings reports a refused mode with exit code 0.
    if rc == 0 && !(prog == "nvidia-settings" && (out.contains("ERROR") || err.contains("ERROR"))) {
        return Ok(());
    }
    let why = err.lines().chain(out.lines()).rev().find(|l| !l.trim().is_empty());
    Err(format!("Could not apply the display settings: {}", why.unwrap_or("refused").trim()))
}

/// A change that is on the screen and waits for "Keep changes".
#[derive(Debug, Clone)]
pub struct Pending {
    undo: (String, Vec<String>),
    pub monitors: Vec<Monitor>,
    backend: String,
    deadline: Instant,
}

impl Pending {
    /// Whole seconds left, 0 when time is up.
    pub fn seconds_left(&self, now: Instant) -> u64 {
        self.deadline.saturating_duration_since(now).as_millis().div_ceil(1000) as u64
    }

    /// Put the previous arrangement back. Nothing was saved, so nothing else has to change.
    pub fn revert(&self, run: &mut Run<'_>) -> Result<(), String> {
        run_checked(run, &self.undo)
    }

    /// Make the change the one restored at sign-in. Returns the new global scale.
    pub fn keep(&self, file: &Path) -> Result<f64, String> {
        save(file, &self.backend, &self.monitors)?;
        Ok(global_scale_of(&self.monitors))
    }
}

/// Show `want` (as [`plan`] made it). `Ok(None)` when it is on the screen already.
pub fn apply(
    info: &AdvancedDisplayInfo,
    want: &[Monitor],
    now: &[Monitor],
    run: &mut Run<'_>,
    at: Instant,
) -> Result<Option<Pending>, String> {
    if matches(want, now) {
        return Ok(None);
    }
    let nvidia = info.backend == "nvidia" && info.has_nvidia_settings;
    let undo = match live_metamode(info) {
        meta if nvidia && !meta.is_empty() => {
            let meta = adv_display::metamode_again(meta, keeps_vrr_off(info));
            ("nvidia-settings".into(), vec!["-a".into(), format!("CurrentMetaMode={meta}")])
        }
        _ => command_for(info, now, want),
    };
    run_checked(run, &command_for(info, want, now))?;
    Ok(Some(Pending {
        undo,
        monitors: want.to_vec(),
        backend: info.backend.clone(),
        deadline: at + REVERT_AFTER,
    }))
}

/// Whether `want` is what is shown.
pub fn matches(want: &[Monitor], now: &[Monitor]) -> bool {
    want.iter().all(|m| now.iter().any(|n| n.shows_same(m)))
}

// ------------------------------------------------------------------------------ display-mode.json

/// `~/.config/nfua/settings/display-mode.json`.
pub fn mode_file() -> PathBuf {
    std::env::var_os("NFUA_SETTINGS_DISPLAY_MODE")
        .filter(|s| !s.is_empty())
        .map_or_else(|| backends::app_cfg_path("settings", "display-mode.json"), PathBuf::from)
}

/// A monitor in `display-mode.json`.
#[derive(Debug, Clone, PartialEq)]
pub struct Saved {
    pub output: String,
    pub w: u32,
    pub h: u32,
    pub rate: f64,
    /// Missing in files from before per-monitor scales.
    pub layout: Option<(f64, String, i32, i32)>,
    /// Missing in older files.
    pub primary: Option<bool>,
}

fn parse_saved(v: &Value) -> Option<Saved> {
    let side = |k: &str| v.get(k)?.as_u64().filter(|n| (1..=16384).contains(n)).map(|n| n as u32);
    let coord = |k: &str| v.get(k)?.as_i64().filter(|n| (0..=MAX_SIDE).contains(n)).map(|n| n as i32);
    let layout = || {
        let scale = v.get("scale")?.as_f64().filter(|s| SCALES.contains(s))?;
        let rotation = v.get("rotation").and_then(Value::as_str).unwrap_or("normal");
        let known = matches!(rotation, "normal" | "left" | "right" | "inverted");
        Some((scale, if known { rotation } else { "normal" }.to_string(), coord("x")?, coord("y")?))
    };
    Some(Saved {
        output: v.get("output")?.as_str().map(str::trim).filter(|s| !s.is_empty())?.to_string(),
        w: side("w")?,
        h: side("h")?,
        rate: v.get("rate")?.as_f64().filter(|r| r.is_finite() && *r > 0.0)?,
        layout: layout(),
        primary: v.get("primary").and_then(Value::as_bool),
    })
}

/// The saved monitors; a file without a list has the one at its top level.
pub fn parse_file(data: &Map<String, Value>) -> Vec<Saved> {
    let list: Vec<Saved> = data
        .get("monitors")
        .and_then(Value::as_array)
        .map(|l| l.iter().filter_map(parse_saved).collect())
        .unwrap_or_default();
    if list.is_empty() {
        parse_saved(&Value::Object(data.clone())).into_iter().collect()
    } else {
        list
    }
}

/// Write the mode, refresh rate, scale and place of every active monitor. Monitors that are not
/// connected now keep their entries (a docked laptop's settings survive a trip). The top level repeats
/// the main monitor for programs that know only one.
pub fn save(file: &Path, backend: &str, monitors: &[Monitor]) -> Result<(), String> {
    let Some(main) = monitors.iter().find(|m| m.primary).or(monitors.first()) else {
        return Err("no active display to save".into());
    };
    let rate = |m: &Monitor| (m.rate * 100.0).round() / 100.0;
    let old = config::read(file);
    let mut absent: Vec<Value> = Vec::new();
    for v in old.get("monitors").and_then(Value::as_array).into_iter().flatten() {
        if parse_saved(v).is_some_and(|s| monitors.iter().all(|m| m.output != s.output)) {
            absent.push(v.clone());
        }
    }
    // With a monitor missing the places now are not those of the full arrangement.
    let place = |m: &Monitor| {
        let known = || {
            let list = old.get("monitors")?.as_array()?;
            let (_, _, x, y) = list.iter().filter_map(parse_saved).find(|s| s.output == m.output)?.layout?;
            Some((x, y))
        };
        if absent.is_empty() { None } else { known() }.unwrap_or((m.rect.x, m.rect.y))
    };
    let mut list: Vec<Value> = monitors
        .iter()
        .map(|m| {
            let (x, y) = place(m);
            json!({
                "output": m.output, "w": m.w, "h": m.h, "rate": rate(m), "scale": m.scale,
                "rotation": m.rotation, "x": x, "y": y, "primary": m.primary,
            })
        })
        .collect();
    list.extend(absent);
    let mut ch = Map::new();
    ch.insert("backend".into(), json!(backend));
    ch.insert("output".into(), json!(main.output));
    ch.insert("w".into(), json!(main.w));
    ch.insert("h".into(), json!(main.h));
    ch.insert("rate".into(), json!(rate(main)));
    ch.insert("global_scale".into(), json!(global_scale_of(monitors)));
    ch.insert("monitors".into(), Value::Array(list));
    // "metamode" described the mode saved before.
    config::merge_write(file, &ch, &["metamode"], true).map(|_| ())
}

/// Save the scale the session draws at, unless it is that already.
pub fn set_session_scale(scale: f64) -> Result<(), String> {
    if (session_scale() - scale).abs() < 0.001 {
        return Ok(());
    }
    backends::write_dotted(&paths::shell_file("scale.json"), "scale", json!(scale))?;
    sys_backends::propagate_scale_env(scale).map(|_| ())
}

/// What `--apply-display-mode` has to do.
#[derive(Debug, PartialEq)]
pub struct Restore {
    pub want: Vec<Monitor>,
    pub now: Vec<Monitor>,
    /// Set when the file describes several monitors: the session scale that goes with `want`.
    pub scale: Option<f64>,
}

/// Work out the arrangement to restore from the saved one and what is connected. `Err` says why nothing
/// is to be done.
pub fn plan_restore(saved: &[Saved], outputs: &[DisplayOutput], global: f64) -> Result<Restore, String> {
    let now = active_monitors(outputs, global);
    let mut want = now.clone();
    if saved.iter().all(|s| now.iter().all(|m| m.output != s.output)) {
        // None of them shows a picture: wake those that are connected.
        let off = outputs.iter().filter(|o| o.current.is_none() && saved.iter().any(|s| s.output == o.output));
        want.extend(off.filter_map(|o| monitor_of(o, global)).map(|mut m| {
            m.rect.x = now.iter().map(|n| n.rect.right()).max().unwrap_or(0);
            m
        }));
    }
    let hits: Vec<&Saved> = saved.iter().filter(|s| want.iter().any(|m| m.output == s.output)).collect();
    if hits.is_empty() {
        let names: Vec<&str> = saved.iter().map(|s| s.output.as_str()).collect();
        return Err(format!("Saved output {} is disconnected; nothing changed.", names.join(", ")));
    }
    for s in &hits {
        let Some(m) = want.iter_mut().find(|m| m.output == s.output) else { continue };
        let modes = outputs.iter().filter(|o| o.output == s.output).flat_map(|o| &o.modes);
        let best = modes
            .filter(|c| (c.w, c.h) == (s.w, s.h) && (c.rate - s.rate).abs() <= RATE_SLACK)
            .min_by(|a, b| (a.rate - s.rate).abs().total_cmp(&(b.rate - s.rate).abs()));
        let Some(best) = best else {
            return Err(format!(
                "Saved mode {}x{} at {} is not offered by {}; nothing changed.",
                s.w, s.h, adv_display::format_rate(s.rate), s.output
            ));
        };
        (m.w, m.h, m.rate) = (best.w, best.h, best.rate);
        if let Some((scale, rotation, _, _)) = s.layout.as_ref() {
            // One monitor alone always follows scale.json.
            if saved.len() > 1 {
                m.scale = *scale;
            }
            m.rotation = rotation.clone();
        }
    }
    if want.len() > 1 && duplicated(&now) {
        // Mirrored: only modes are restored, the pictures stay on top of each other.
        let same = |m: &Monitor| now.iter().any(|n| {
            n.output == m.output && (n.w, n.h) == (m.w, m.h) && (n.rate - m.rate).abs() <= RATE_SLACK
        });
        return if want.iter().all(same) {
            Ok(Restore { want: now.clone(), now, scale: None })
        } else {
            Err("The displays are duplicated; nothing changed.".into())
        };
    }
    // Saved places only fit the same set of monitors.
    if hits.len() == want.len() && hits.len() == saved.len() && saved.iter().all(|s| s.layout.is_some()) {
        let mut placed = want.clone();
        let top = global_scale_of(&placed);
        for m in &mut placed {
            let Some((_, _, x, y)) = hits.iter().find(|s| s.output == m.output).and_then(|s| s.layout.clone()) else {
                continue;
            };
            m.fit(top);
            (m.rect.x, m.rect.y) = (x, y);
        }
        if !duplicated(&placed) {
            want = placed;
        }
    }
    let want = plan(&want)?;
    let scale = (saved.len() > 1 && saved.iter().all(|s| s.layout.is_some())).then(|| global_scale_of(&want));
    Ok(Restore { want, now, scale })
}

/// `3840x2160 at 144 Hz (200%) on HDMI-0, …`
pub fn describe(monitors: &[Monitor]) -> String {
    let one = |m: &Monitor| {
        let rate = adv_display::format_rate(m.rate);
        format!("{}x{} at {rate} ({:.0}%) on {}", m.w, m.h, m.scale * 100.0, m.output)
    };
    monitors.iter().map(one).collect::<Vec<_>>().join(", ")
}

/// Restore the kept display mode at sign-in or after a monitor came back. Never touches a display when
/// `plan_only`, in tests or in automation sessions, nor when everything is as saved already.
pub fn apply_saved(plan_only: bool) -> String {
    if let (false, Some(why)) = (plan_only, refusal()) {
        return format!("Refused: {why}");
    }
    let file = mode_file();
    if !file.is_file() {
        return "No saved display mode.".into();
    }
    let saved = match config::read_checked(&file) {
        Ok(data) => parse_file(&data),
        Err(_) => return "Saved display mode could not be read; nothing changed.".into(),
    };
    if saved.is_empty() {
        return "Saved display mode is incomplete or invalid; nothing changed.".into();
    }
    let global = session_scale();
    // Zero-handshake fast path: one cheap read-only `xrandr --current` (no output probe, no driver
    // queries). When Xorg already started in the saved mode, nothing else runs.
    if let Some(msg) = fast_path(&saved, &probe_current(), global, plan_only, &mut set_session_scale) {
        return msg;
    }
    let info = AdvancedDisplayInfo::collect();
    restore(&info, &saved, global, plan_only, &mut live_run, &mut set_session_scale)
}

/// What is on the screen now, read from the server's current state only. Empty when unknown.
fn probe_current() -> Vec<DisplayOutput> {
    if cfg!(test) {
        return Vec::new();
    }
    match adv_display::run_cmd_c("xrandr", &["--verbose", "--current"]) {
        Some((0, out, _)) => adv_display::parse_xrandr(&out),
        _ => Vec::new(),
    }
}

/// The live monitors when they show exactly the saved arrangement, and the session scale that goes
/// with it (`Some` only when the file sets one: several monitors with their places). Every saved monitor
/// is connected and on, at its exact size, within [`SIGN_IN_RATE_SLACK`] of its rate, at its place and
/// rotation, with its primary flag and scale, and no other monitor is on.
pub fn already_saved(saved: &[Saved], outputs: &[DisplayOutput], global: f64) -> Option<(Vec<Monitor>, Option<f64>)> {
    let several = saved.len() > 1 && saved.iter().all(|s| s.layout.is_some());
    let expect = if several {
        saved.iter().filter_map(|s| s.layout.as_ref().map(|l| l.0)).fold(1.0, f64::max)
    } else {
        global
    };
    let now = active_monitors(outputs, expect);
    if now.is_empty() || now.len() != saved.len() || now.iter().any(|m| saved.iter().all(|s| s.output != m.output)) {
        return None;
    }
    let same = |s: &Saved| {
        let Some(m) = now.iter().find(|m| m.output == s.output) else { return false };
        if (m.w, m.h) != (s.w, s.h) || (m.rate - s.rate).abs() > SIGN_IN_RATE_SLACK {
            return false;
        }
        if let Some((scale, rotation, x, y)) = &s.layout {
            if (m.rect.x, m.rect.y) != (*x, *y) || m.rotation != *rotation {
                return false;
            }
            if several && (m.scale - scale).abs() > 0.001 {
                return false;
            }
        }
        // One monitor alone is always drawn 1:1; the primary flag only matters among several.
        (several || !m.scaled()) && (now.len() == 1 || s.primary.is_none_or(|p| p == m.primary))
    };
    if !saved.iter().all(same) || (now.len() > 1 && duplicated(&now)) {
        return None;
    }
    Some((now, several.then_some(expect)))
}

/// `Some(message)` when the saved mode is on the screen already: no `xrandr` / `nvidia-settings` call at
/// all, only the session scale is kept in step (that never switches a mode).
fn fast_path(
    saved: &[Saved],
    outputs: &[DisplayOutput],
    global: f64,
    plan_only: bool,
    set_scale: &mut dyn FnMut(f64) -> Result<(), String>,
) -> Option<String> {
    let (now, scale) = already_saved(saved, outputs, global)?;
    let what = describe(&now);
    if plan_only {
        return Some(format!("Dry run: already at saved display mode ({what}) — zero HDMI re-sync; no mode switch."));
    }
    let done = format!("Already at saved display mode ({what}) — zero HDMI re-sync; nothing changed.");
    Some(match scale.map(set_scale) {
        Some(Err(e)) => format!("{done} Scale not saved: {e}"),
        _ => done,
    })
}

fn restore(
    info: &AdvancedDisplayInfo,
    saved: &[Saved],
    global: f64,
    plan_only: bool,
    run: &mut Run<'_>,
    set_scale: &mut dyn FnMut(f64) -> Result<(), String>,
) -> String {
    if let Some(msg) = fast_path(saved, &info.outputs, global, plan_only, set_scale) {
        return msg;
    }
    let Restore { want, now, scale } = match plan_restore(saved, &info.outputs, global) {
        Ok(r) => r,
        Err(why) => return why,
    };
    let what = describe(&want);
    if plan_only {
        if matches(&want, &now) {
            return format!("Already shown: {what}; nothing to change.");
        }
        let (prog, args) = command_for(info, &want, &now);
        return format!("Dry run: would apply {what} ({})\n{prog} {}", info.backend, args.join(" "));
    }
    let done = match apply(info, &want, &now, run, Instant::now()) {
        Ok(Some(_)) => format!("Applied {what}."),
        Ok(None) => format!("Already shown: {what}; nothing changed."),
        Err(e) => return format!("Display mode not applied: {e}"),
    };
    match scale.map(set_scale) {
        Some(Err(e)) => format!("{done} Scale not saved: {e}"),
        _ => done,
    }
}

// ------------------------------------------------------------------------------ Xorg initializer

/// Output names only the proprietary NVIDIA X driver uses: numbered from 0 with these prefixes
/// (`HDMI-0`, `DP-0`, `DVI-D-0`). Modesetting and Intel count from 1 (`HDMI-1`, `HDMI-A-1`), the AMD X
/// driver says `HDMI-A-0` / `DisplayPort-0`.
fn nvidia_style_name(output: &str) -> bool {
    ["HDMI-", "DP-", "DVI-D-", "DVI-I-", "USB-C-"].iter().any(|p| output.strip_prefix(p) == Some("0"))
}

/// The kernel driver of the screen, as `ApplyDisplayXorg` names it, for `outputs` under `root` (`/` live, a temp dir in tests). The NVIDIA X driver names its
/// outputs `HDMI-0` / `DP-0` / `DP-2`, which match no `/sys/class/drm/card*-HDMI-A-1` connector, and
/// `nvidia_drm` may not be loaded at all without kernel modesetting. So the loaded `nvidia` module, its
/// `/proc/driver/nvidia` entry, or the X driver's naming are what count; before this fix only
/// `/sys/module/nvidia_drm` did, and a fresh install without it got a `modesetting` snippet whose
/// `Monitor` sections the NVIDIA driver never reads.
pub fn driver_for_output(backend: &str, outputs: &[&str], root: &Path) -> &'static str {
    let module = |m: &str| root.join("sys/module").join(m).exists();
    let nvidia = backend == "nvidia"
        || module("nvidia_drm")
        || module("nvidia")
        || root.join("proc/driver/nvidia/version").exists()
        || outputs.iter().any(|o| nvidia_style_name(o));
    if nvidia {
        "nvidia"
    } else if module("amdgpu") || module("radeon") {
        "amd"
    } else if module("i915") || module("xe") {
        "intel"
    } else {
        "modesetting"
    }
}

/// The `ApplyDisplayXorg` list for an arrangement. `Err` when Xorg cannot start in it by itself: a
/// monitor shown scaled (the GPU scaler is set by the session) or duplicated pictures.
pub fn xorg_spec(monitors: &[Monitor], driver: &str, gsync_off: bool) -> Result<Value, String> {
    if monitors.is_empty() {
        return Err("no active display".into());
    }
    if monitors.iter().any(Monitor::scaled) {
        return Err("a monitor is shown scaled; the session sets that up at sign-in".into());
    }
    if monitors.len() > 1 && duplicated(monitors) {
        return Err("the displays are duplicated".into());
    }
    let primary = monitors.iter().position(|m| m.primary).unwrap_or(0);
    let list: Vec<Value> = monitors
        .iter()
        .enumerate()
        .map(|(i, m)| {
            json!({
                "output": m.output, "width": m.w, "height": m.h, "rate": (m.rate * 100.0).round() / 100.0,
                "x": m.rect.x, "y": m.rect.y, "primary": i == primary, "rotation": m.rotation,
            })
        })
        .collect();
    let mut spec = json!({"driver": driver, "monitors": list});
    if driver == "nvidia" && gsync_off {
        spec["allow_gsync_compatible"] = json!(false);
    }
    Ok(spec)
}

/// The saved arrangement as monitors (old files without places: one monitor at 0,0). Several monitors
/// with different scales come out scaled, the way the session shows them.
pub fn monitors_of_saved(saved: &[Saved]) -> Vec<Monitor> {
    let first_primary = !saved.iter().any(|s| s.primary == Some(true));
    let several = saved.len() > 1;
    let global = saved.iter().filter_map(|s| s.layout.as_ref().map(|l| l.0)).fold(1.0, f64::max);
    saved
        .iter()
        .enumerate()
        .map(|(i, s)| {
            let (scale, rotation, x, y) = s.layout.clone().unwrap_or((1.0, "normal".into(), 0, 0));
            let mut m = Monitor {
                output: s.output.clone(),
                w: s.w,
                h: s.h,
                rate: s.rate,
                rotation,
                primary: s.primary.unwrap_or(first_primary && i == 0),
                scale,
                rect: Rect { x, y, w: 0, h: 0 },
            };
            if several { m.fit(global) } else { m.fit_native() }
            m
        })
        .collect()
}

/// Where the last synced list is remembered, so an unchanged mode never asks for a password again.
fn xorg_synced_file() -> PathBuf {
    mode_file().with_file_name("display-xorg-synced.json")
}

/// The snippet is there, written by the helper, and was written from `spec`.
fn xorg_in_step(spec: &Value) -> bool {
    let ours = std::fs::read_to_string(XORG_FILE).is_ok_and(|t| t.starts_with(XORG_HEADER));
    ours && std::fs::read_to_string(xorg_synced_file())
        .ok()
        .and_then(|t| serde_json::from_str::<Value>(&t).ok())
        .is_some_and(|v| v == *spec)
}

/// `'…'` for `gdbus call`: a GVariant string.
fn gvariant_text(s: &str) -> String {
    format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
}

/// Write the snippet through `io.github.nfuaos.Gpu1.ApplyDisplayXorg` (polkit may ask: blocks, run it
/// in a thread). Refused in tests and automation sessions: there only the request is described.
pub fn sync_xorg(spec: &Value, dry_run: bool) -> Result<String, String> {
    let text = spec.to_string();
    if dry_run || refusal().is_some() {
        return Ok(format!("Dry-run: would call io.github.nfuaos.Gpu1.ApplyDisplayXorg('{text}')"));
    }
    if xorg_in_step(spec) {
        return Ok(format!("{XORG_FILE} already starts Xorg in this mode."));
    }
    let arg = gvariant_text(&text);
    let call = [
        "call", "--system", "--timeout", "180", "--dest", "io.github.nfuaos.Gpu1", "--object-path",
        "/io/github/nfuaos/Gpu1", "--method", "io.github.nfuaos.Gpu1.ApplyDisplayXorg", arg.as_str(),
    ];
    let Some((rc, out, err)) = sys_backends::run_capture("gdbus", &call) else {
        return Err("gdbus is not installed".into());
    };
    if rc != 0 {
        let src = if err.trim().is_empty() { &out } else { &err };
        let line = src.lines().rev().find(|l| !l.trim().is_empty()).unwrap_or("failed").trim();
        let line = line.rsplit("GDBus.Error:").next().unwrap_or(line).trim();
        let hint = if line.contains("UnknownMethod") || line.contains("No such method") {
            " (the installed helper is older: update it)"
        } else if line.contains("ServiceUnknown") || line.contains("not provided by any .service") {
            " (the helper is not installed)"
        } else if line.contains("NotAuthorized") || line.contains("Dismissed") || line.contains("dismissed") {
            " (authentication was cancelled)"
        } else {
            ""
        };
        return Err(format!("Display initializer: {line}{hint}"));
    }
    if let Some(dir) = xorg_synced_file().parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let _ = std::fs::write(xorg_synced_file(), &text);
    Ok(format!("{XORG_FILE} updated: Xorg starts in this mode from the next start."))
}

/// What [`sync_xorg_in_background`] asks the helper for: `Ok(Some(spec))` when the snippet has to be
/// written, `Ok(None)` when it already starts Xorg this way, `Err` when Xorg cannot start in this
/// arrangement by itself (scaled or duplicated pictures: the session sets those up).
pub fn plan_xorg_sync(monitors: &[Monitor], info: &AdvancedDisplayInfo, root: &Path) -> Result<Option<Value>, String> {
    let gsync_off = info.backend == "nvidia" && keeps_vrr_off(info);
    let names: Vec<&str> = monitors.iter().map(|m| m.output.as_str()).collect();
    let spec = xorg_spec(monitors, driver_for_output(&info.backend, &names, root), gsync_off)?;
    Ok((!xorg_in_step(&spec)).then_some(spec))
}

/// The last result of a background sync for the window to show (the thread has no window of its own).
static XORG_NOTE: std::sync::Mutex<Option<String>> = std::sync::Mutex::new(None);

/// The result of the last background sync, once.
pub fn take_xorg_note() -> Option<String> {
    XORG_NOTE.lock().ok()?.take()
}

/// Keep the snippet in step with a kept arrangement, in the background and best-effort: the display
/// mode is saved whatever happens here (no helper, password cancelled, automation session). Called for
/// every kept mode: a single monitor's plain mode change and "Keep changes" of an arrangement. The
/// outcome (written, or why not: no helper, an older helper, cancelled password) is left for
/// [`take_xorg_note`] and `woke` runs once it is there; before, a failure only went to stderr and the
/// file silently stayed missing.
pub fn sync_xorg_in_background(monitors: &[Monitor], info: &AdvancedDisplayInfo, woke: impl FnOnce() + Send + 'static) {
    if refusal().is_some() {
        return;
    }
    let spec = match plan_xorg_sync(monitors, info, Path::new("/")) {
        Ok(Some(spec)) => spec,
        Ok(None) | Err(_) => return,
    };
    let _ = std::thread::Builder::new().name("xorg-sync".into()).spawn(move || {
        let note = match sync_xorg(&spec, false) {
            Ok(m) => m,
            Err(e) => {
                eprintln!("nfua-settings: {e}");
                format!("Xorg start mode not saved: {e}")
            }
        };
        if let Ok(mut g) = XORG_NOTE.lock() {
            *g = Some(note);
        }
        woke();
    });
}

/// `--sync-display-xorg [--dry-run]`: the saved arrangement (else what is shown now) to the snippet.
/// Saved monitors that are not connected now (a docked laptop's other desk) are left out.
pub fn sync_xorg_cli(dry_run: bool) -> Result<String, String> {
    let file = mode_file();
    let mut saved = config::read_checked(&file).map(|d| parse_file(&d)).unwrap_or_default();
    let backend = config::read(&file).get("backend").and_then(Value::as_str).unwrap_or("").to_string();
    let outputs = probe_current();
    // `xrandr` lists connected outputs only.
    let connected = |name: &str| outputs.iter().any(|o| o.output == name);
    if !outputs.is_empty() && saved.iter().any(|s| connected(&s.output)) {
        saved.retain(|s| connected(&s.output));
    }
    let monitors =
        if saved.is_empty() { active_monitors(&outputs, session_scale()) } else { monitors_of_saved(&saved) };
    let names: Vec<&str> = monitors.iter().map(|m| m.output.as_str()).collect();
    let spec = xorg_spec(&monitors, driver_for_output(&backend, &names, Path::new("/")), false)?;
    sync_xorg(&spec, dry_run)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::adv_display::DisplayModeEntry;
    use std::fs;

    #[test]
    fn along_never_panics_on_zero_sized_outputs() {
        // `1 - new_i > new_j - 1` used to panic inside `clamp` for a mode-less (0 px) output.
        assert_eq!(along((0, 0), (0, 1080), 0, 0), 0);
        assert_eq!(along((100, 0), (0, 1080), 0, 1), 0);
        assert!((-1079..=-1).contains(&along((500, 1080), (0, 1080), 1080, 0)));
        // Normal sizes still keep at least one shared pixel.
        let v = along((5000, 1080), (0, 1080), 1080, 1080);
        assert!((1 - 1080..=1080 - 1).contains(&v));
    }

    fn mon(output: &str, (w, h): (u32, u32), scale: f64, (x, y): (i32, i32)) -> Monitor {
        Monitor {
            output: output.into(),
            w,
            h,
            rate: 60.0,
            rotation: "normal".into(),
            primary: x == 0 && y == 0,
            scale,
            rect: Rect { x, y, w: w as i32, h: h as i32 },
        }
    }

    fn rects(l: &[Monitor]) -> Vec<(i32, i32, i32, i32)> {
        l.iter().map(|m| (m.rect.x, m.rect.y, m.rect.w, m.rect.h)).collect()
    }

    fn output(m: &Monitor, modes: &[(u32, u32, f64)]) -> DisplayOutput {
        let entry = |&(w, h, rate): &(u32, u32, f64)| DisplayModeEntry {
            w,
            h,
            rate,
            pixel_clock_mhz: 0.0,
            current: false,
            preferred: false,
        };
        DisplayOutput {
            output: m.output.clone(),
            primary: m.primary,
            connection: String::new(),
            rotation: m.rotation.clone(),
            x: m.rect.x,
            y: m.rect.y,
            fb_w: m.rect.w as u32,
            fb_h: m.rect.h as u32,
            width_mm: 0,
            height_mm: 0,
            name: String::new(),
            vrr_range: None,
            edid_bytes: Vec::new(),
            props: Default::default(),
            modes: modes.iter().map(entry).collect(),
            current: Some(entry(&(m.w, m.h, m.rate))),
        }
    }

    fn off(mut o: DisplayOutput) -> DisplayOutput {
        o.current = None;
        (o.x, o.y, o.fb_w, o.fb_h) = (0, 0, 0, 0);
        o
    }

    fn info(backend: &str, metamode: &str, outputs: Vec<DisplayOutput>) -> AdvancedDisplayInfo {
        AdvancedDisplayInfo {
            backend: backend.into(),
            has_nvidia_settings: backend == "nvidia",
            outputs,
            rows: vec![adv_display::AdvDisplayRow {
                key: "metamode",
                value: metamode.into(),
                ..Default::default()
            }],
            ..Default::default()
        }
    }

    const UHD: (u32, u32) = (3840, 2160);
    const FHD: (u32, u32) = (1920, 1080);

    fn fake_root(tag: &str, entries: &[&str]) -> PathBuf {
        let root = std::env::temp_dir().join(format!("nfua-settings-drv-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        for e in entries {
            let p = root.join(e);
            if e.ends_with("version") {
                std::fs::create_dir_all(p.parent().unwrap()).unwrap();
                std::fs::write(&p, "driver version: test\n").unwrap();
            } else {
                std::fs::create_dir_all(&p).unwrap();
            }
        }
        root
    }

    #[test]
    fn nvidia_output_names_mean_the_nvidia_driver_without_nvidia_drm() {
        // A fresh install: no nvidia-settings (backend "xrandr"), no nvidia_drm module.
        let bare = fake_root("bare", &[]);
        assert_eq!(driver_for_output("xrandr", &["HDMI-0"], &bare), "nvidia");
        assert_eq!(driver_for_output("xrandr", &["DP-0"], &bare), "nvidia");
        assert_eq!(driver_for_output("xrandr", &["DP-2", "DP-0"], &bare), "nvidia");
        assert_eq!(driver_for_output("xrandr", &["DVI-D-0"], &bare), "nvidia");
        // Other drivers' names alone say nothing about the vendor.
        assert_eq!(driver_for_output("xrandr", &["HDMI-1"], &bare), "modesetting");
        assert_eq!(driver_for_output("xrandr", &["HDMI-A-0", "DisplayPort-0"], &bare), "modesetting");
        assert_eq!(driver_for_output("xrandr", &["HDMI-10"], &bare), "modesetting");
        assert_eq!(driver_for_output("nvidia", &[], &bare), "nvidia", "the metamode backend");
        // DP-2 alone is ambiguous: the loaded module or the proc entry decides.
        assert_eq!(driver_for_output("xrandr", &["DP-2"], &bare), "modesetting");
        for (tag, entry) in [
            ("mod", "sys/module/nvidia"),
            ("drm", "sys/module/nvidia_drm"),
            ("proc", "proc/driver/nvidia/version"),
        ] {
            let root = fake_root(tag, &[entry]);
            assert_eq!(driver_for_output("xrandr", &["DP-2"], &root), "nvidia", "{entry}");
            let _ = std::fs::remove_dir_all(&root);
        }
        let amd = fake_root("amd", &["sys/module/amdgpu"]);
        assert_eq!(driver_for_output("xrandr", &["HDMI-A-0"], &amd), "amd");
        let intel = fake_root("intel", &["sys/module/i915"]);
        assert_eq!(driver_for_output("xrandr", &["HDMI-1"], &intel), "intel");
        for r in [bare, amd, intel] {
            let _ = std::fs::remove_dir_all(r);
        }
    }

    #[test]
    fn a_single_monitor_mode_change_asks_for_the_nvidia_xorg_snippet() {
        let bare = fake_root("single", &[]);
        let mut m = mon("HDMI-0", UHD, 2.0, (0, 0));
        m.rate = 144.0;
        m.primary = true;
        m.fit_native();
        let i = info("xrandr", "", vec![output(&m, &[(3840, 2160, 144.0)])]);
        let spec = plan_xorg_sync(std::slice::from_ref(&m), &i, &bare).unwrap().expect("a snippet to write");
        assert_eq!(spec["driver"], "nvidia", "HDMI-0 is the NVIDIA X driver's name");
        let list = spec["monitors"].as_array().unwrap();
        assert_eq!(list.len(), 1);
        assert_eq!(
            (&list[0]["output"], &list[0]["width"], &list[0]["height"], &list[0]["rate"], &list[0]["primary"]),
            (&json!("HDMI-0"), &json!(3840), &json!(2160), &json!(144.0), &json!(true))
        );
        // A scaled picture is set up by the session, Xorg cannot start in it.
        let mut scaled = m.clone();
        scaled.rect.w = 1920;
        assert!(plan_xorg_sync(&[scaled], &i, &bare).is_err());
        let _ = std::fs::remove_dir_all(bare);
    }

    #[test]
    fn every_kept_mode_keeps_the_xorg_snippet_in_step() {
        let src = include_str!("lib.rs");
        // Single monitor: the plain mode change.
        let single = src.split("adv_display::apply_display_mode(&info, &o.output, w, h, rate)").nth(1).unwrap();
        let single = &single[..single.find("match result").unwrap()];
        assert!(single.contains("display_layout::sync_xorg_in_background("), "single-monitor apply syncs Xorg");
        // Several monitors or scaled: "Keep changes".
        let keep = src.split("fn finish_display(&mut self, keep: bool)").nth(1).unwrap();
        let keep = &keep[..keep.find("    fn ").unwrap()];
        assert!(keep.contains("display_layout::sync_xorg_in_background("), "Keep changes syncs Xorg");
        // And what the helper said reaches the window.
        let tick = src.split("fn tick_display(&mut self, now: Instant) -> bool {").nth(1).unwrap();
        assert!(tick[..tick.find("    fn ").unwrap()].contains("display_layout::take_xorg_note()"));
    }

    #[test]
    fn the_background_sync_never_runs_in_tests_and_leaves_no_note() {
        let m = mon("HDMI-0", UHD, 1.0, (0, 0));
        let i = info("xrandr", "", vec![output(&m, &[(3840, 2160, 60.0)])]);
        let woke = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let w2 = std::sync::Arc::clone(&woke);
        sync_xorg_in_background(&[m], &i, move || w2.store(true, std::sync::atomic::Ordering::SeqCst));
        assert!(!woke.load(std::sync::atomic::Ordering::SeqCst));
        assert!(refusal().is_some());
    }

    #[test]
    fn uhd_at_200_beside_full_hd_at_100() {
        let now = [mon("HDMI-0", UHD, 2.0, (0, 0)), mon("DP-0", FHD, 1.0, (3840, 0))];
        let want = plan(&now).unwrap();
        assert_eq!(global_scale_of(&want), 2.0);
        assert_eq!(rects(&want), [(0, 0, 3840, 2160), (3840, 0, 3840, 2160)]);
        assert_eq!(
            xrandr_args(&want, &now).join(" "),
            "--output HDMI-0 --mode 3840x2160 --rate 60.00 --scale 1x1 --pos 0x0 \
             --output DP-0 --mode 1920x1080 --rate 60.00 --scale 2x2 --pos 3840x0 --panning 3840x2160+3840+0"
        );
        // The way back switches the panning off again.
        assert!(xrandr_args(&now, &want).join(" ").ends_with("--scale 1x1 --pos 3840x0 --panning 0x0"));
    }

    #[test]
    fn the_small_monitor_may_stand_on_any_side() {
        let uhd = |x, y| mon("A", UHD, 2.0, (x, y));
        let fhd = |x, y| mon("B", FHD, 1.0, (x, y));
        let case = |a, b| rects(&plan(&[a, b]).unwrap());
        assert_eq!(case(uhd(1920, 0), fhd(0, 0)), [(3840, 0, 3840, 2160), (0, 0, 3840, 2160)], "left");
        assert_eq!(case(uhd(0, 0), fhd(0, 2160)), [(0, 0, 3840, 2160), (0, 2160, 3840, 2160)], "below");
        assert_eq!(case(uhd(0, 1080), fhd(0, 0)), [(0, 2160, 3840, 2160), (0, 0, 3840, 2160)], "above");
        assert_eq!(case(uhd(0, 0), fhd(3840, 1080)), [(0, 0, 3840, 2160), (3840, 0, 3840, 2160)], "bottoms aligned");
        assert_eq!(case(uhd(0, 0), fhd(5000, 0)), [(0, 0, 3840, 2160), (3840, 0, 3840, 2160)], "gap closed");
    }

    #[test]
    fn one_monitor_and_equal_scales_stay_native() {
        for s in SCALES {
            let one = plan(&[mon("A", (2560, 1440), s, (0, 0))]).unwrap();
            assert_eq!(rects(&one), [(0, 0, 2560, 1440)]);
            assert!(!one[0].scaled());
            let two = plan(&[mon("A", UHD, s, (0, 0)), mon("B", FHD, s, (3840, 0))]).unwrap();
            assert_eq!(rects(&two), [(0, 0, 3840, 2160), (3840, 0, 1920, 1080)]);
            assert!(!xrandr_args(&two, &two).join(" ").contains("panning"));
        }
    }

    /// Every monitor touches another one along a real edge, none overlap, all start at 0,0.
    fn check_closed(l: &[Monitor], what: &str) {
        assert!(!duplicated(l), "overlap: {what} {:?}", rects(l));
        assert_eq!(l.iter().map(|m| m.rect.x).min(), Some(0), "{what}");
        assert_eq!(l.iter().map(|m| m.rect.y).min(), Some(0), "{what}");
        let mut seen = vec![0];
        while let Some(i) = (0..l.len()).find(|&i| {
            !seen.contains(&i)
                && seen.iter().any(|&j| {
                    let (x, y) = l[i].rect.shared(l[j].rect);
                    (x == 0 && y > 0) || (y == 0 && x > 0)
                })
        }) {
            seen.push(i);
        }
        assert_eq!(seen.len(), l.len(), "unreachable: {what} {:?}", rects(l));
    }

    #[test]
    fn no_gaps_or_overlaps_in_any_combination() {
        // Row, column, L, middle one shifted, 2x2; each with every combination of scales.
        type LayoutSet<'a> = &'a [((u32, u32), (i32, i32))];
        let sets: [LayoutSet<'_>; 6] = [
            &[(UHD, (0, 0)), (FHD, (3840, 300))],
            &[(FHD, (0, 0)), ((2560, 1440), (1920, -200)), ((1366, 768), (4480, 100))],
            &[(FHD, (0, 0)), (FHD, (0, 1080)), (FHD, (0, 2160))],
            &[(FHD, (0, 0)), (FHD, (1920, 0)), ((1280, 1024), (500, 1080))],
            &[((1280, 1024), (0, 0)), (UHD, (1280, 500)), (FHD, (5120, 900))],
            &[(FHD, (0, 0)), (FHD, (1920, 0)), (FHD, (0, 1080)), (FHD, (1920, 1080))],
        ];
        for set in sets {
            let n = SCALES.len().pow(set.len() as u32);
            for combo in (0..n).step_by(if set.len() > 3 { 7 } else { 1 }) {
                let mut c = combo;
                let mut l: Vec<Monitor> = Vec::new();
                for (i, (mode, pos)) in set.iter().enumerate() {
                    l.push(mon(&format!("O{i}"), *mode, SCALES[c % SCALES.len()], *pos));
                    c /= SCALES.len();
                }
                let what = format!("{:?}", l.iter().map(|m| m.scale).collect::<Vec<_>>());
                let done = plan(&l).unwrap();
                check_closed(&done, &what);
                assert_eq!(plan(&done).unwrap(), done, "planning again moves nothing: {what}");
            }
        }
    }

    #[test]
    fn the_written_factor_gives_exactly_the_planned_size() {
        // What the X server makes of the text: 16.16 fixed point, the size rounded up.
        for panel in [720, 768, 800, 900, 1024, 1050, 1080, 1200, 1280, 1366, 1440, 1600, 1680, 1920, 2160, 2560, 3440, 3840] {
            for g in SCALES {
                for s in SCALES.into_iter().filter(|s| *s <= g) {
                    let fb = framebuffer_len(panel, g / s);
                    let exact = f64::from(panel) * g / s;
                    assert!((f64::from(fb) - exact).abs() < 1.0, "{panel} {g}/{s}: {fb}");
                    let text: f64 = factor_text(f64::from(fb) / f64::from(panel)).parse().unwrap();
                    assert_eq!(framebuffer_len(panel, text), fb, "{panel} {g}/{s}");
                }
            }
        }
        assert_eq!(framebuffer_len(1920, 2.0 / 1.5), 2560);
        assert_eq!(framebuffer_len(1080, 2.0 / 1.25), 1728);
    }

    #[test]
    fn rotated_monitors_swap_their_sides() {
        let mut b = mon("B", FHD, 1.0, (3840, 0));
        b.rotation = "left".into();
        (b.rect.w, b.rect.h) = (1080, 1920);
        let want = plan(&[mon("A", UHD, 2.0, (0, 0)), b.clone()]).unwrap();
        assert_eq!(rects(&want)[1], (3840, 0, 2160, 3840));
        let args = xrandr_args(&want, &[mon("B", FHD, 1.0, (3840, 0))]).join(" ");
        assert!(args.contains("--mode 1920x1080 --rate 60.00 --rotate left --scale 2x2"), "{args}");
        assert!(!xrandr_args(&want, &[b]).join(" ").contains("--rotate"), "only when it changes");
    }

    #[test]
    fn impossible_requests_are_refused() {
        assert!(plan(&[mon("A", FHD, 1.1, (0, 0))]).is_err());
        assert!(plan(&[mon("A", (0, 0), 1.0, (0, 0))]).is_err());
        let wide = [mon("A", (7680, 4320), 3.0, (0, 0)), mon("B", (7680, 4320), 1.0, (7680, 0)), mon("C", (7680, 4320), 1.0, (15360, 0))];
        assert!(plan(&wide).unwrap_err().contains("larger desktop"));
        assert!(plan(&[]).unwrap().is_empty());
    }

    #[test]
    fn live_scales_are_read_back_from_the_framebuffer() {
        let want = plan(&[mon("A", UHD, 2.0, (0, 0)), mon("B", FHD, 1.25, (3840, 0))]).unwrap();
        let outs: Vec<_> = want.iter().map(|m| output(m, &[(m.w, m.h, 60.0)])).collect();
        assert_eq!(active_monitors(&outs, 2.0), want);
        let text = "Screen 0: minimum 8 x 8, current 7680 x 2160, maximum 32767 x 32767\n\
                    DP-0 connected 3840x2160+3840+0 (0x1c0) normal (normal left inverted right x axis y axis) 530mm x 300mm\n\
                    \x20 1920x1080 (0x1c0) 148.500MHz +HSync +VSync *current +preferred\n\
                    \x20       h: width  1920 start 2008 end 2052 total 2200 skew    0 clock  67.50KHz\n\
                    \x20       v: height 1080 start 1084 end 1089 total 1125           clock  60.00Hz\n";
        let live = active_monitors(&adv_display::parse_xrandr(text), 2.0);
        assert_eq!((live[0].scale, live[0].rect), (1.0, Rect { x: 3840, y: 0, w: 3840, h: 2160 }));
    }

    #[test]
    fn nvidia_metamode_scales_with_the_viewport_and_keeps_options() {
        let now = [mon("HDMI-0", UHD, 2.0, (0, 0)), mon("DP-0", FHD, 1.0, (3840, 0))];
        let want = plan(&now).unwrap();
        let live = "id=50, switchable=no, source=nv-control :: DPY-0: 3840x2160_60 @3840x2160 +0+0 \
                    {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0, AllowGSYNCCompatible=Off}, \
                    DPY-3: 1920x1080_60 @1920x1080 +3840+0 {ViewPortIn=1920x1080, ForceCompositionPipeline=On}";
        let i = info("nvidia", live, Vec::new());
        let (prog, args) = command_for(&i, &want, &now);
        assert_eq!((prog.as_str(), args[0].as_str()), ("nvidia-settings", "-a"));
        assert_eq!(
            args[1],
            "CurrentMetaMode=HDMI-0: 3840x2160_60 @3840x2160 +0+0 {ViewPortIn=3840x2160, \
             ViewPortOut=3840x2160+0+0, AllowGSYNCCompatible=Off}, DP-0: 1920x1080_60 @3840x2160 +3840+0 \
             {ViewPortIn=3840x2160, ViewPortOut=1920x1080+0+0, AllowGSYNCCompatible=Off, ForceCompositionPipeline=On}"
        );
        // The way back is the driver's own text, with variable refresh still off everywhere.
        let mut calls = Vec::new();
        let mut run = |p: &str, a: &[String]| {
            calls.push(format!("{p} {}", a.join(" ")));
            Some((0, String::new(), String::new()))
        };
        let p = apply(&i, &want, &now, &mut run, Instant::now()).unwrap().unwrap();
        p.revert(&mut run).unwrap();
        assert!(calls[1].starts_with("nvidia-settings -a CurrentMetaMode=DPY-0: 3840x2160_60"), "{}", calls[1]);
        assert_eq!(calls[1].matches("AllowGSYNCCompatible=Off").count(), 2);
    }

    #[test]
    fn countdown_reverts_and_keeping_saves() {
        let dir = std::env::temp_dir().join(format!("nfua-layout-keep-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let file = dir.join("display-mode.json");
        let now = [mon("A", UHD, 2.0, (0, 0)), mon("B", FHD, 2.0, (3840, 0))];
        let mut pick = now.to_vec();
        pick[1].scale = 1.0;
        let want = plan(&pick).unwrap();
        let mut calls = Vec::new();
        let mut run = |p: &str, a: &[String]| {
            calls.push(format!("{p} {}", a.join(" ")));
            Some((0, String::new(), String::new()))
        };
        let t = Instant::now();
        let p = apply(&info("xrandr", "", Vec::new()), &want, &now, &mut run, t).unwrap().unwrap();
        assert_eq!(p.seconds_left(t), 15);
        assert_eq!(p.seconds_left(t + Duration::from_millis(14_001)), 1);
        assert_eq!(p.seconds_left(t + REVERT_AFTER), 0);
        assert!(!file.exists(), "nothing is saved before the answer");
        p.revert(&mut run).unwrap();
        assert_eq!(calls.len(), 2);
        assert!(calls[1].contains("--output B --mode 1920x1080 --rate 60.00 --scale 1x1 --pos 3840x0 --panning 0x0"));
        assert_eq!(p.keep(&file).unwrap(), 2.0);
        assert_eq!(parse_file(&config::read(&file)).len(), 2);
        // Shown already, refused and missing programs.
        let i = info("xrandr", "", Vec::new());
        let mut never = |_: &str, _: &[String]| -> CmdResult { panic!("nothing to run") };
        assert!(apply(&i, &now, &now, &mut never, t).unwrap().is_none());
        assert!(apply(&i, &want, &now, &mut |_, _| Some((1, String::new(), "xrandr: bad\n".into())), t)
            .is_err_and(|e| e.ends_with("xrandr: bad")));
        assert!(apply(&i, &want, &now, &mut |_, _| None, t).is_err_and(|e| e.contains("not installed")));
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn the_real_runner_is_off_in_tests() {
        assert!(refusal().is_some());
        let (rc, _, why) = live_run("xrandr", &["--version".into()]).unwrap();
        assert!(rc != 0 && why.starts_with("Dry-run"));
        assert!(apply_saved(false).starts_with("Refused: Dry-run"));
    }

    #[test]
    fn saved_file_round_trip_old_format_and_absent_monitors() {
        let dir = std::env::temp_dir().join(format!("nfua-layout-save-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let file = dir.join("display-mode.json");
        fs::write(&file, r#"{"backend":"nvidia","output":"HDMI-0","w":3840,"h":2160,"rate":144.0,"metamode":"DPY-0: x","mine":1}"#).unwrap();
        let old = parse_file(&config::read(&file));
        assert_eq!((old.len(), &old[0].layout, old[0].rate), (1, &None, 144.0));

        let want = plan(&[mon("HDMI-0", UHD, 2.0, (0, 0)), mon("DP-0", FHD, 1.0, (3840, 0))]).unwrap();
        save(&file, "nvidia", &want).unwrap();
        let data = config::read(&file);
        assert_eq!((&data["output"], &data["w"], &data["rate"], &data["global_scale"]), (&json!("HDMI-0"), &json!(3840), &json!(60.0), &json!(2.0)));
        assert!(!data.contains_key("metamode"), "it described the old mode");
        assert_eq!(data["mine"], 1);
        assert_eq!(parse_file(&data)[1].layout, Some((1.0, "normal".into(), 3840, 0)));

        // Undocked: the other monitor alone, at the origin. The docked places survive.
        let mut alone = want[1].clone();
        (alone.rect, alone.scale, alone.primary) = (Rect { x: 0, y: 0, w: 1920, h: 1080 }, 1.25, true);
        save(&file, "xrandr", &[alone]).unwrap();
        let data = config::read(&file);
        assert_eq!(data["output"], "DP-0");
        let l = parse_file(&data);
        assert_eq!(l.iter().find(|s| s.output == "DP-0").unwrap().layout, Some((1.25, "normal".into(), 3840, 0)));
        assert_eq!(l.iter().find(|s| s.output == "HDMI-0").unwrap().layout, Some((2.0, "normal".into(), 0, 0)));
        assert!(save(&file, "xrandr", &[]).is_err());

        for bad in [r#"{"output":"A","w":0,"h":1,"rate":60}"#, r#"{"output":" ","w":1,"h":1,"rate":60}"#, r#"{"w":1}"#] {
            assert!(parse_file(serde_json::from_str::<Value>(bad).unwrap().as_object().unwrap()).is_empty(), "{bad}");
        }
        fs::remove_dir_all(&dir).unwrap();
    }

    fn saved(m: &Monitor) -> Saved {
        Saved {
            output: m.output.clone(),
            w: m.w,
            h: m.h,
            rate: m.rate,
            layout: Some((m.scale, m.rotation.clone(), m.rect.x, m.rect.y)),
            primary: Some(m.primary),
        }
    }

    #[test]
    fn restore_brings_back_the_layout_once() {
        let (a, b) = (mon("A", UHD, 2.0, (0, 0)), mon("B", FHD, 1.0, (3840, 0)));
        let kept = plan(&[a.clone(), b.clone()]).unwrap();
        let file: Vec<Saved> = kept.iter().map(saved).collect();
        // Freshly started X server: 60 Hz, everything 1x1.
        let outs = vec![output(&a, &[(3840, 2160, 60.0)]), output(&b, &[(1920, 1080, 60.0), (1920, 1080, 144.0)])];
        let r = plan_restore(&file, &outs, 2.0).unwrap();
        assert_eq!((&r.want, r.scale), (&kept, Some(2.0)));

        let mut calls = Vec::new();
        let mut scales = Vec::new();
        let mut run = |_: &str, a: &[String]| {
            calls.push(a.join(" "));
            Some((0, String::new(), String::new()))
        };
        let mut set = |s: f64| {
            scales.push(s);
            Ok(())
        };
        let i = info("xrandr", "", outs);
        assert!(restore(&i, &file, 2.0, true, &mut run, &mut set).contains("xrandr --output A"));
        assert!(restore(&i, &file, 2.0, false, &mut run, &mut set).starts_with("Applied 3840x2160"));
        // Now everything matches: not one more call.
        let i = info("xrandr", "", kept.iter().map(|m| output(m, &[(m.w, m.h, 60.0)])).collect());
        assert!(restore(&i, &file, 2.0, false, &mut run, &mut set).starts_with("Already at saved display mode"));
        assert_eq!((calls.len(), scales), (1, vec![2.0, 2.0]));
    }

    #[test]
    fn restore_with_other_monitors_connected() {
        let (a, b) = (mon("A", UHD, 2.0, (0, 0)), mon("B", FHD, 1.0, (3840, 0)));
        let file: Vec<Saved> = plan(&[a.clone(), b.clone()]).unwrap().iter().map(saved).collect();
        let fhd = [(1920, 1080, 60.0)];
        // Only the small one is left: native pixels and its own scale for the session.
        let mut alone = b.clone();
        alone.rect.x = 0;
        let r = plan_restore(&file, &[output(&alone, &fhd)], 2.0).unwrap();
        assert_eq!((rects(&r.want), r.scale), (vec![(0, 0, 1920, 1080)], Some(1.0)));
        // Nobody known is connected.
        let c = mon("C", FHD, 2.0, (0, 0));
        assert!(plan_restore(&file, &[output(&c, &fhd)], 2.0).unwrap_err().contains("A, B is disconnected"));
        // A mode the monitor does not have.
        assert!(plan_restore(&file[..1], &[output(&a, &fhd)], 2.0).unwrap_err().contains("not offered by A"));
        // One monitor saved, a new one on its left: only the refresh rate of the saved one changes.
        let (new, mut a2) = (mon("N", FHD, 2.0, (0, 0)), a.clone());
        a2.rect.x = 1920;
        let mut one = saved(&a);
        one.rate = 144.0;
        let r = plan_restore(&[one.clone()], &[output(&new, &fhd), output(&a2, &[(3840, 2160, 144.0)])], 2.0).unwrap();
        assert_eq!(rects(&r.want), rects(&r.now));
        assert_eq!((r.want[1].rate, r.scale), (144.0, None));
        // The saved monitor is connected but off, and nothing else is there.
        let r = plan_restore(&[one], &[off(output(&a, &[(3840, 2160, 144.0)]))], 2.0).unwrap();
        assert_eq!((rects(&r.want), r.now.len()), (vec![(0, 0, 3840, 2160)], 0));
        // Duplicated displays are left on top of each other.
        let twin = mon("B", FHD, 2.0, (0, 0));
        let first = mon("A", FHD, 2.0, (0, 0));
        let outs = [output(&first, &fhd), output(&twin, &fhd)];
        let r = plan_restore(&[saved(&first), saved(&twin)], &outs, 2.0).unwrap();
        assert!(matches(&r.want, &r.now) && r.scale.is_none());
    }

    #[test]
    fn a_single_monitor_follows_scale_json() {
        let mut s = saved(&mon("A", UHD, 1.5, (0, 0)));
        s.rate = 60.0;
        let r = plan_restore(&[s], &[output(&mon("A", UHD, 2.0, (0, 0)), &[(3840, 2160, 60.0)])], 2.0).unwrap();
        assert_eq!((r.want[0].scale, r.scale), (2.0, None));
        assert!(matches(&r.want, &r.now), "no call at all");
    }

    #[test]
    fn xorg_already_at_144_means_no_xrandr_call_at_all() {
        // Xorg started at 143.99 Hz from 25-nfua-display.conf; the file says 144.
        let mut a = mon("HDMI-0", UHD, 2.0, (0, 0));
        a.rate = 143.99;
        let mut s = saved(&a);
        s.rate = 144.0;
        let outs = vec![output(&a, &[(3840, 2160, 60.0), (3840, 2160, 143.99)])];
        let mut calls = 0;
        let mut run = |_: &str, _: &[String]| {
            calls += 1;
            Some((0, String::new(), String::new()))
        };
        let mut scales = Vec::new();
        let mut set = |v: f64| {
            scales.push(v);
            Ok(())
        };
        for nv in ["nvidia", "xrandr"] {
            let i = info(nv, "HDMI-0: 3840x2160_144 +0+0", outs.clone());
            let msg = restore(&i, std::slice::from_ref(&s), 2.0, false, &mut run, &mut set);
            assert!(msg.starts_with("Already at saved display mode (3840x2160 at") && msg.contains("zero HDMI re-sync"), "{msg}");
            let dry = restore(&i, std::slice::from_ref(&s), 2.0, true, &mut run, &mut set);
            assert!(dry.starts_with("Dry run: already at saved display mode"), "{dry}");
        }
        assert_eq!((calls, scales.len()), (0, 0), "one monitor alone never touches scale.json either");
        // Within 0.6 Hz only: Xorg at 60 Hz still gets the switch.
        a.rate = 60.0;
        assert!(already_saved(std::slice::from_ref(&s), &[output(&a, &[(3840, 2160, 60.0)])], 2.0).is_none());
        a.rate = 144.55;
        assert!(already_saved(std::slice::from_ref(&s), &[output(&a, &[(3840, 2160, 144.55)])], 2.0).is_some());
    }

    #[test]
    fn the_fast_path_needs_every_detail_to_match() {
        let (a, b) = (mon("A", UHD, 2.0, (0, 0)), mon("B", FHD, 1.0, (3840, 0)));
        let kept = plan(&[a.clone(), b.clone()]).unwrap();
        let file: Vec<Saved> = kept.iter().map(saved).collect();
        let live = |l: &[Monitor]| -> Vec<DisplayOutput> { l.iter().map(|m| output(m, &[(m.w, m.h, m.rate)])).collect() };
        // All as kept: the scale of the file is set (no mode switch), even from another session scale.
        let (now, scale) = already_saved(&file, &live(&kept), 1.0).unwrap();
        assert_eq!((now.len(), scale), (2, Some(2.0)));
        let mut set_to = Vec::new();
        let mut set = |v: f64| {
            set_to.push(v);
            Ok(())
        };
        assert!(fast_path(&file, &live(&kept), 1.0, false, &mut set).is_some());
        assert_eq!(set_to, vec![2.0]);
        // Each difference sends it down the normal path.
        let differ = |f: &dyn Fn(&mut Vec<Monitor>)| {
            let mut l = kept.clone();
            f(&mut l);
            already_saved(&file, &live(&l), 2.0).is_none()
        };
        assert!(differ(&|l| l[1].rect.x += 1));
        assert!(differ(&|l| l[0].rect.y = 10));
        assert!(differ(&|l| l[1].rate = 144.0));
        assert!(differ(&|l| (l[0].w, l[0].h) = (2560, 1440)));
        assert!(differ(&|l| (l[0].primary, l[1].primary) = (false, true)));
        assert!(differ(&|l| l[1].rotation = "left".into()));
        assert!(differ(&|l| l[1].fit_native())); // B no longer scaled
        assert!(differ(&|l| {
            l.pop();
        }));
        assert!(differ(&|l| l.push(mon("C", FHD, 1.0, (0, 2160)))));
        // A saved monitor that is connected but off.
        let mut outs = live(&kept);
        outs[1] = off(outs[1].clone());
        assert!(already_saved(&file, &outs, 2.0).is_none());
        // A single monitor shown scaled is not "as saved".
        let mut one = mon("A", UHD, 2.0, (0, 0));
        let s = saved(&one);
        one.rect.w = 1920;
        one.rect.h = 1080;
        assert!(already_saved(&[s], &live(&[one]), 2.0).is_none());
        // Old files without primary flags or places still match.
        let mut old = saved(&a);
        (old.layout, old.primary) = (None, None);
        assert!(already_saved(&[old], &live(&[a]), 2.0).is_some());
    }

    #[test]
    fn xorg_spec_lists_native_monitors_only() {
        let (a, mut b) = (mon("HDMI-0", UHD, 2.0, (0, 0)), mon("DP-2", FHD, 2.0, (3840, 0)));
        b.rate = 143.996;
        b.rotation = "left".into();
        b.fit_native();
        let v = xorg_spec(&[a.clone(), b.clone()], "nvidia", true).unwrap();
        assert_eq!(v, json!({
            "driver": "nvidia", "allow_gsync_compatible": false,
            "monitors": [
                {"output": "HDMI-0", "width": 3840, "height": 2160, "rate": 60.0, "x": 0, "y": 0, "primary": true, "rotation": "normal"},
                {"output": "DP-2", "width": 1920, "height": 1080, "rate": 144.0, "x": 3840, "y": 0, "primary": false, "rotation": "left"},
            ],
        }));
        // G-SYNC is never forced on, and only NVIDIA hears about it.
        assert!(xorg_spec(std::slice::from_ref(&a), "amd", true).unwrap().get("allow_gsync_compatible").is_none());
        assert!(xorg_spec(std::slice::from_ref(&a), "nvidia", false).unwrap().get("allow_gsync_compatible").is_none());
        // Without a primary the first one is.
        let mut c = b.clone();
        c.primary = false;
        let mut d = a.clone();
        d.primary = false;
        assert_eq!(xorg_spec(&[d, c], "intel", false).unwrap()["monitors"][0]["primary"], json!(true));
        // Scaled or duplicated arrangements stay with the session.
        let kept = plan(&[mon("A", UHD, 2.0, (0, 0)), mon("B", FHD, 1.0, (3840, 0))]).unwrap();
        assert!(xorg_spec(&kept, "nvidia", false).unwrap_err().contains("scaled"));
        assert!(xorg_spec(&[mon("A", FHD, 1.0, (0, 0)), mon("B", FHD, 1.0, (0, 0))], "amd", false).is_err());
        assert!(xorg_spec(&[], "amd", false).is_err());
        // The saved file gives the same list.
        let file: Vec<Saved> = [a.clone(), b.clone()].iter().map(saved).collect();
        assert_eq!(monitors_of_saved(&file), vec![a.clone(), b.clone()]);
        let mixed: Vec<Saved> = kept.iter().map(saved).collect();
        assert!(xorg_spec(&monitors_of_saved(&mixed), "nvidia", false).unwrap_err().contains("scaled"));
        let mut old = saved(&a);
        (old.layout, old.primary) = (None, None);
        assert!(monitors_of_saved(&[old])[0].primary);
    }

    #[test]
    fn xorg_sync_never_calls_the_helper_in_tests() {
        let v = xorg_spec(&[mon("HDMI-0", UHD, 2.0, (0, 0))], "nvidia", true).unwrap();
        let msg = sync_xorg(&v, false).unwrap();
        assert!(msg.starts_with("Dry-run: would call io.github.nfuaos.Gpu1.ApplyDisplayXorg("), "{msg}");
        assert!(msg.contains(r#""output":"HDMI-0""#));
        assert_eq!(gvariant_text(r#"{"a":"it's \ ok"}"#), r#"'{"a":"it\'s \\ ok"}'"#);
    }
}
