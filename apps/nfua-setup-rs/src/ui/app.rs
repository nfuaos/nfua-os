//! The wizard window: X11 setup, the event loop, input, and the install worker thread.

use super::keys::*;
use super::pages::{self, Action, Frame, Scroll, WIN_H, WIN_W};
use super::paint::{Painter, Palette};
use super::state::*;
use super::{display, WizardOptions};
use crate::runner::{self, ProgressEvent, RunOptions};
use nfua_common_rs::shm_surface::{self, ShmSurface};
use nfua_common_rs::text::TextEngine;
use nfua_common_rs::window_geom;
use std::os::fd::AsRawFd;
use std::sync::mpsc::{Receiver, TryRecvError};
use std::time::Duration;
use x11rb::connection::Connection;
use x11rb::protocol::xproto::{ConfigureWindowAux, ConnectionExt as _, EventMask, Window};
use x11rb::protocol::Event;
use x11rb::rust_connection::RustConnection;

const APP: &str = "nfua-setup";

struct App {
    conn: RustConnection,
    win: Window,
    gc: u32,
    depth: u8,
    wm_delete: u32,
    surf: ShmSurface,
    text: TextEngine,
    wiz: Wizard,
    frame: Frame,
    /// Device pixels per logical pixel right now.
    s: f32,
    /// The monitor workarea the window sits inside (device pixels: taskbar already subtracted).
    mon: (i32, i32, i32, i32),
    /// Full primary monitor height (to detect whether workarea already excluded a taskbar).
    mon_full_h: i32,
    pointer: Option<(f32, f32)>,
    hover_idx: Option<usize>,
    dragging_slider: bool,
    keymap: Keymap,
    worker: Option<Receiver<ProgressEvent>>,
    /// Real live ISO session (the layouts can be applied to the live X server for typing tests).
    live_iso: bool,
    demo: bool,
    quit: Option<i32>,
}

/// Reserve logical height for WM titlebar/borders (`48 lpx` scaled) + horizontal padding (`16 lpx` scaled).
const WM_FRAME_H_LPX: f32 = 48.0;
const WM_FRAME_W_LPX: f32 = 16.0;
/// Fallback taskbar height when `_NET_WORKAREA` did not subtract it yet.
const FALLBACK_TASKBAR_LPX: f32 = 52.0;

/// Compute usable workarea rectangle `(x, y, w, h)` on primary monitor `m` from `_NET_WORKAREA`.
fn workarea_on_monitor(m: nfua_common_rs::x11::Rect, raw_wa: nfua_common_rs::x11::Rect) -> (i32, i32, i32, i32) {
    let x0 = m.x.max(raw_wa.x);
    let y0 = m.y.max(raw_wa.y);
    let x1 = (m.x + m.width).min(raw_wa.x + raw_wa.width);
    let y1 = (m.y + m.height).min(raw_wa.y + raw_wa.height);
    if x1 - x0 >= 400 && y1 - y0 >= 400 {
        (x0, y0, x1 - x0, y1 - y0)
    } else {
        (m.x, m.y, m.width, m.height)
    }
}

/// The scale the window can use inside a usable workarea `wa_w × wa_h` device pixels, reserving
/// properly scaled WM titlebar + bottom border (plus fallback taskbar room when `_NET_WORKAREA`
/// equals the full monitor height) so the Next/Install footer never tucks under the taskbar at
/// `1920x1200 @ 1.75x` or `1366x768 @ 1.0x`.
pub fn fit_scale_in_workarea(want: f64, wa_w: i32, wa_h: i32, full_mon_h: i32) -> f32 {
    let avail_h = if wa_h < full_mon_h {
        wa_h as f32
    } else {
        (wa_h as f32 - FALLBACK_TASKBAR_LPX * (want as f32).max(1.0)).max(0.0)
    };
    let fit_w = wa_w as f32 / (WIN_W as f32 + WM_FRAME_W_LPX);
    let fit_h = avail_h / (WIN_H as f32 + WM_FRAME_H_LPX);
    let fit = fit_w.min(fit_h);
    (want as f32).min(fit).max(0.75)
}

/// Convenience wrapper matching monitor-only dimensions (`fit_scale(want, mw, mh)`).
#[cfg(test)]
pub fn fit_scale(want: f64, mw: i32, mh: i32) -> f32 {
    fit_scale_in_workarea(want, mw, mh, mh)
}

/// Center `(w, h)` client area cleanly inside workarea `(wx, wy, ww, wh)` leaving room for scaled
/// WM titlebar + frame so bottom buttons remain above the taskbar.
pub fn place_window_in_workarea(wa: (i32, i32, i32, i32), full_mon_h: i32, w: u32, h: u32, s: f32) -> (i32, i32) {
    let frame_h = (WM_FRAME_H_LPX * s).round() as i32;
    let taskbar_reserve = if wa.3 < full_mon_h { 0 } else { (FALLBACK_TASKBAR_LPX * s).round() as i32 };
    let usable_h = (wa.3 - taskbar_reserve - frame_h).max(h as i32);
    let x = (wa.0 + (wa.2 - w as i32) / 2).max(wa.0);
    let y = (wa.1 + (usable_h - h as i32) / 2).max(wa.1);
    (x, y)
}

pub fn run(opts: WizardOptions) -> Result<i32, String> {
    shm_surface::configure_glibc_allocator();
    let (conn, screen_num) = RustConnection::connect(None).map_err(|e| format!("cannot connect to the X display: {e}"))?;
    let screen = conn.setup().roots[screen_num].clone();
    let root = screen.root;
    let detected = shm_surface::detect_scale_strict(Some(&conn), screen_num) as f64;
    let monitors = display::detect_monitors(&conn, root);
    let demo = opts.probe.is_some();
    let probe = match opts.probe.clone() {
        Some(p) => p,
        None => crate::probe::probe_system()?,
    };
    let live_locale = nfua_common_rs::i18n::reload_active_locale();
    let mut wiz = Wizard::new(probe, opts.dry_run, monitors, detected);
    if !demo {
        wiz.set_locale(&live_locale);
    }
    let full = nfua_common_rs::x11::Rect { x: 0, y: 0, width: i32::from(screen.width_in_pixels), height: i32::from(screen.height_in_pixels) };
    let (m, _) = nfua_common_rs::x11::primary_monitor(&conn, root, full);
    let raw_wa = nfua_common_rs::x11::workarea(&conn, root, m);
    let mon = workarea_on_monitor(m, raw_wa);
    let mon_full_h = m.height;
    // an explicitly forced scale (NFUA_SCALE_FACTOR) wins for the window itself
    let forced = ["NFUA_SCALE_FACTOR", "NFUA_SCALE"].iter().any(|v| std::env::var(v).is_ok_and(|x| x.parse::<f64>().is_ok_and(|f| f > 0.0)));
    let want = if forced { detected } else { wiz.scale };
    if forced {
        wiz.scale = nearest_pill(detected);
    }
    let s = fit_scale_in_workarea(want, mon.2, mon.3, mon_full_h);
    let (w, h) = ((WIN_W as f32 * s).round() as u32, (WIN_H as f32 * s).round() as u32);
    let (x, y) = place_window_in_workarea(mon, mon_full_h, w, h, s);
    let mask = EventMask::EXPOSURE
        | EventMask::STRUCTURE_NOTIFY
        | EventMask::KEY_PRESS
        | EventMask::BUTTON_PRESS
        | EventMask::BUTTON_RELEASE
        | EventMask::POINTER_MOTION
        | EventMask::LEAVE_WINDOW;
    let zw = window_geom::create_zero_flicker_window(&conn, screen_num, x.max(0), y.max(0), w, h, w, h, Some((w, h)), mask)?;
    window_geom::set_window_title(&conn, zw.window, "Install NFUA OS");
    window_geom::set_wm_class(&conn, zw.window, APP, APP);
    // XKB: key events then carry the active layout group, so Ukrainian types as Ukrainian
    {
        use x11rb::protocol::xkb::{self as xkbp, ConnectionExt as _};
        if conn.xkb_use_extension(1, 0).ok().and_then(|c| c.reply().ok()).is_some_and(|r| r.supported) {
            let ev = xkbp::EventType::NEW_KEYBOARD_NOTIFY | xkbp::EventType::MAP_NOTIFY;
            let _ = conn.xkb_select_events(xkbp::ID::USE_CORE_KBD.into(), xkbp::EventType::from(0u16), ev, xkbp::MapPart::KEY_SYMS, xkbp::MapPart::KEY_SYMS, &xkbp::SelectEventsAux::new());
        }
    }
    let text = TextEngine::new(None).ok_or("no fonts: the text engine could not start (FreeType / Fontconfig)")?;
    let mut surf = ShmSurface::new(&conn);
    surf.ensure_size(&conn, w, h);
    let keymap = Keymap::from_connection(&conn);
    let mut app = App {
        win: zw.window,
        gc: zw.gc,
        depth: zw.depth,
        wm_delete: zw.wm_delete_window,
        surf,
        text,
        wiz,
        frame: Frame::default(),
        s,
        mon,
        mon_full_h,
        pointer: None,
        hover_idx: None,
        dragging_slider: false,
        keymap,
        worker: None,
        live_iso: !demo && std::path::Path::new(runner::STEP_COMMAND).exists(),
        demo,
        quit: None,
        conn,
    };
    app.draw();
    app.conn.map_window(app.win).map_err(|e| e.to_string())?;
    app.conn.flush().map_err(|e| e.to_string())?;
    app.present();
    app.event_loop()
}

impl App {
    fn draw(&mut self) {
        let pal = Palette::new(self.wiz.light);
        self.surf.clear(pal.bg);
        let mut p = Painter { surf: &mut self.surf, text: &mut self.text, s: self.s, pal, modern: self.wiz.modern, pointer: self.pointer, clip_y: None };
        self.frame = pages::render(&self.wiz, &mut p);
        self.hover_idx = self.hit_index();
    }

    fn present(&mut self) {
        let _ = self.surf.present(&self.conn, self.win, self.gc, self.depth);
    }

    fn redraw(&mut self) {
        self.draw();
        self.present();
    }

    fn hit_index(&self) -> Option<usize> {
        let (x, y) = self.pointer?;
        self.frame.hits.iter().rposition(|(r, _)| r.contains(x, y))
    }

    fn event_loop(&mut self) -> Result<i32, String> {
        let fd = self.conn.stream().as_raw_fd();
        loop {
            if let Some(c) = self.quit {
                return Ok(c);
            }
            let mut dirty = false;
            while let Some(ev) = self.conn.poll_for_event().map_err(|e| format!("X connection lost: {e}"))? {
                dirty |= self.on_event(ev);
            }
            dirty |= self.pump_worker();
            if dirty {
                self.redraw();
            }
            if self.quit.is_some() {
                continue;
            }
            let timeout = if self.worker.is_some() { 33 } else { -1 };
            let mut pfd = libc::pollfd { fd, events: libc::POLLIN, revents: 0 };
            // SAFETY: one valid pollfd for the duration of the call.
            unsafe { libc::poll(&mut pfd, 1, timeout) };
        }
    }

    fn pump_worker(&mut self) -> bool {
        let Some(rx) = &self.worker else { return false };
        let mut changed = false;
        let mut lost = false;
        let mut evs = Vec::new();
        loop {
            match rx.try_recv() {
                Ok(ev) => evs.push(ev),
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) => {
                    lost = true;
                    break;
                }
            }
        }
        for ev in &evs {
            self.wiz.apply_event(ev);
            changed = true;
        }
        if lost {
            self.wiz.worker_lost();
            self.worker = None;
            changed = true;
        }
        if let Phase::Failed { error, .. } = &self.wiz.install.phase {
            if self.worker.is_some() || lost {
                println!("nfua-setup: FAILED: {}", error.replace('\n', " "));
            }
            self.worker = None;
        } else if self.wiz.install.phase == Phase::Done {
            self.worker = None;
        }
        changed
    }

    fn on_event(&mut self, ev: Event) -> bool {
        match ev {
            Event::Expose(e) if e.count == 0 => {
                self.present();
                false
            }
            Event::ConfigureNotify(e) if e.window == self.win => {
                let (w, h) = (u32::from(e.width), u32::from(e.height));
                if w != self.surf.width() || h != self.surf.height() {
                    self.surf.ensure_size(&self.conn, w, h);
                    return true;
                }
                false
            }
            Event::MotionNotify(e) => {
                let x = f32::from(e.event_x) / self.s;
                let y = f32::from(e.event_y) / self.s;
                self.pointer = Some((x, y));
                if self.dragging_slider {
                    self.update_slider_from_x(x);
                    return true;
                }
                self.hit_index() != self.hover_idx
            }
            Event::LeaveNotify(_) => {
                self.pointer = None;
                true
            }
            Event::ButtonRelease(e) if e.detail == 1 => {
                if self.dragging_slider {
                    self.dragging_slider = false;
                    true
                } else {
                    false
                }
            }
            Event::ButtonPress(e) => {
                let (x, y) = (f32::from(e.event_x) / self.s, f32::from(e.event_y) / self.s);
                self.pointer = Some((x, y));
                match e.detail {
                    1 => {
                        let a = self.frame.action_at(x, y).cloned();
                        match a {
                            Some(a) => self.act(a),
                            None => {
                                self.wiz.focus = None;
                                self.wiz.dropdown = None;
                            }
                        }
                        true
                    }
                    4 | 5 => self.scroll(x, y, if e.detail == 4 { -1 } else { 1 }),
                    _ => false,
                }
            }
            Event::KeyPress(e) => self.key(e.detail, e.state.into()),
            Event::MappingNotify(_) | Event::XkbMapNotify(_) | Event::XkbNewKeyboardNotify(_) => {
                self.keymap = Keymap::from_connection(&self.conn);
                false
            }
            Event::ClientMessage(e) if e.data.as_data32()[0] == self.wm_delete => {
                if self.wiz.install.phase == Phase::Running {
                    // never close in the middle of writing a disk
                    eprintln!("{APP}: the install is running: the window stays open until it ends");
                } else {
                    self.quit = Some(0);
                }
                false
            }
            _ => false,
        }
    }

    fn scroll(&mut self, x: f32, y: f32, dir: i32) -> bool {
        let Some((target, max)) = self.frame.scroll_at(x, y) else { return false };
        let step = |cur: usize, n: usize| -> usize {
            let c = cur.min(max) as i64 + dir as i64 * n as i64;
            c.clamp(0, max as i64) as usize
        };
        match target {
            Scroll::Lang => self.wiz.lang_scroll = step(self.wiz.lang_scroll, 2),
            Scroll::Tz => self.wiz.tz_scroll = step(self.wiz.tz_scroll, 3),
            Scroll::Dropdown => self.wiz.dd_scroll = step(self.wiz.dd_scroll, 2),
            Scroll::Review => self.wiz.review_scroll = step(self.wiz.review_scroll, 1),
            Scroll::Log => {
                // log offset counts up from the newest line: wheel up = older
                let c = self.wiz.install.log_scroll.min(max) as i64 - dir as i64 * 3;
                self.wiz.install.log_scroll = c.clamp(0, max as i64) as usize;
            }
        }
        true
    }

    /// Resize the window for a new scale, centred on its monitor workarea.
    fn rescale(&mut self) {
        let s = fit_scale_in_workarea(self.wiz.scale, self.mon.2, self.mon.3, self.mon_full_h);
        if (s - self.s).abs() < 0.001 {
            return;
        }
        self.s = s;
        let (w, h) = ((WIN_W as f32 * s).round() as u32, (WIN_H as f32 * s).round() as u32);
        let (x, y) = place_window_in_workarea(self.mon, self.mon_full_h, w, h, s);
        window_geom::apply_normal_hints(&self.conn, self.win, x, y, w, h, w, h, Some((w, h)));
        let _ = self.conn.configure_window(self.win, &ConfigureWindowAux::new().x(x).y(y).width(w).height(h));
        self.surf.ensure_size(&self.conn, w, h);
        let _ = self.conn.flush();
        self.pointer = None;
    }

    /// Typing test on the live ISO: the chosen layouts on the live X server (no grp: option,
    /// the live session's own switcher keeps working).
    fn apply_live_layouts(&mut self) {
        if !self.live_iso {
            return;
        }
        let (l, v, _) = crate::postinstall::xkb_settings(&self.wiz.region());
        let _ = std::process::Command::new("setxkbmap").args(["-layout", &l, "-variant", &v]).status();
        self.keymap = Keymap::from_connection(&self.conn);
    }

    /// Update X11 window title and live ISO keyboard layouts after a language change.
    fn sync_locale_chrome_and_kb(&mut self) {
        let title = self.wiz.tr(nfua_common_rs::i18n::MsgKey::InstallNfua);
        window_geom::set_window_title(&self.conn, self.win, title);
        self.apply_live_layouts();
    }

    fn start_worker(&mut self, plan: crate::plan::InstallPlan) {
        let probe = self.wiz.probe.clone();
        if !self.demo && !self.wiz.dry_run {
            if let Err(e) = crate::probe::probe_system()
                .and_then(|live| crate::probe::verify_target_disk_unchanged(&probe, &live, &plan.mode))
            {
                self.wiz.install.phase = Phase::Failed { stage: "Checking the plan".into(), error: e.clone() };
                println!("nfua-setup: FAILED: {}", e.replace('\n', " "));
                return;
            }
        }
        let mut opts = RunOptions { dry_run: self.wiz.dry_run, ..RunOptions::default() };
        if opts.dry_run && opts.dry_step_delay.is_zero() {
            // a dry run in the window animates like a real one
            opts.dry_step_delay = Duration::from_millis(70);
        }
        let (tx, rx) = std::sync::mpsc::channel();
        let spawned = std::thread::Builder::new().name("nfua-setup-install".into()).spawn(move || {
            let _ = runner::run_install_with(&plan, &probe, &opts, tx);
        });
        match spawned {
            Ok(_) => self.worker = Some(rx),
            Err(e) => {
                self.wiz.install.phase = Phase::Failed { stage: "Preparing".into(), error: format!("could not start the install: {e}") };
                println!("nfua-setup: FAILED: could not start the install: {e}");
            }
        }
    }

    fn update_slider_from_x(&mut self, x: f32) {
        if let Some(bar) = self.frame.shrink_slider {
            let frac = ((x - bar.x as f32) / bar.w.max(1) as f32).clamp(0.0, 1.0);
            self.wiz.set_shrink_ratio(frac);
        }
    }

    fn act(&mut self, a: Action) {
        let w = &mut self.wiz;
        if !matches!(a, Action::Focus(_) | Action::ToggleShowPassword | Action::ToggleShowLuks | Action::None) {
            w.focus = None;
        }
        match a {
            Action::None => {}
            Action::GoStep(i) => w.go(i),
            Action::Next => {
                w.next();
            }
            Action::Back => w.back(),
            Action::SetScale(s) => {
                w.scale = s;
                self.rescale();
            }
            Action::SetLight(b) => w.light = b,
            Action::SetModern(b) => w.modern = b,
            Action::ToggleLiveDisplay => w.apply_live_display = !w.apply_live_display,
            Action::SetLocale(c) => {
                w.set_locale(c);
                self.sync_locale_chrome_and_kb();
            }
            Action::ToggleLangExtras => w.toggle_lang_extras(),
            Action::OpenDropdown(d) => {
                w.dropdown = Some(d);
                let sel = pages::dropdown_items(w, d).iter().position(|i| i.2).unwrap_or(0);
                w.dd_scroll = sel.saturating_sub(3);
            }
            Action::CloseDropdown => w.dropdown = None,
            Action::Pick(d, i) => {
                pages::pick_dropdown(w, d, i);
                if d == Dropdown::Language {
                    self.sync_locale_chrome_and_kb();
                } else if matches!(d, Dropdown::KbMain | Dropdown::KbExtra) {
                    self.apply_live_layouts();
                }
            }
            Action::Focus(f) => {
                w.dropdown = None;
                w.focus = Some(f);
                w.field_mut(f).end();
                if f == Field::TestTyping {
                    self.apply_live_layouts();
                }
            }
            Action::SetTz(z) => w.set_timezone(&z),
            Action::KbPreset(i) => {
                w.set_kb_preset(i);
                self.apply_live_layouts();
            }
            Action::SetSwitch(v) => {
                w.kb_switch = v.into();
                w.region_touched = true;
            }
            Action::SelectDisk(d) => w.select_disk(&d),
            Action::SetMode(m) => w.set_mode(m),
            Action::SetFs(fs) => {
                w.root_fs = fs;
                w.confirm_erase = false;
            }
            Action::ShrinkDragStart => {
                self.dragging_slider = true;
                if let Some((x, _)) = self.pointer {
                    self.update_slider_from_x(x);
                }
            }
            Action::ShrinkPreset(p) => w.apply_shrink_preset(p),
            Action::ToggleLuks2 => w.toggle_luks2(),
            Action::ToggleShowLuks => w.show_luks_passphrase = !w.show_luks_passphrase,
            Action::SelectReplace(p) => w.select_replace(p),
            Action::ToggleFormat(s) => w.toggle_manual_format(s),
            Action::OpenDiskMgmt => {
                let argv = super::diskmgmt::command_for_this_session();
                w.disk_status = Some(if self.demo || w.dry_run {
                    println!("nfua-setup: dry run: would open the partition editor: {}", argv.join(" "));
                    "Dry run: the partition editor is not opened. Click Refresh after editing partitions.".into()
                } else {
                    match super::diskmgmt::spawn_detached(&argv) {
                        Ok(()) => "Partition editor opened. When you are done, click Refresh to see the changes.".into(),
                        Err(e) => format!("Could not open the partition editor: {e}"),
                    }
                });
            }
            Action::RefreshDisks => {
                let fresh = if self.demo { Ok(w.probe.clone()) } else { crate::probe::probe_system() };
                w.disk_status = Some(match fresh {
                    Ok(p) => {
                        w.refresh_probe(p);
                        "Disks refreshed.".into()
                    }
                    Err(e) => format!("Could not read the disks again: {e}"),
                });
            }
            Action::ToggleShowPassword => w.show_password = !w.show_password,
            Action::ToggleAutologin => w.autologin = !w.autologin,
            Action::ToggleConfirm => w.confirm_erase = !w.confirm_erase,
            Action::Install => {
                if let Some(plan) = w.start_install() {
                    self.start_worker(plan);
                }
            }
            Action::ToggleLog => {
                w.install.show_log = !w.install.show_log;
                w.install.log_scroll = 0;
            }
            Action::Retry => {
                if !self.demo {
                    // the disks may have changed (partitions made before the failure)
                    if let Ok(p) = crate::probe::probe_system() {
                        w.probe = p;
                    }
                }
                w.back_to_review();
                w.confirm_erase = true;
                if let Some(plan) = w.start_install() {
                    self.start_worker(plan);
                } else {
                    w.confirm_erase = false;
                }
            }
            Action::BackToReview => w.back_to_review(),
            Action::Restart => {
                if w.dry_run {
                    println!("nfua-setup: dry run: would restart now (systemctl -i reboot)");
                } else {
                    let _ = std::process::Command::new("systemctl").args(["-i", "reboot"]).status();
                }
                self.quit = Some(0);
            }
            Action::KeepLive => self.quit = Some(0),
        }
    }

    fn key(&mut self, code: u8, state: u16) -> bool {
        let sym = self.keymap.keysym(code, state & !STATE_LOCK);
        let ctrl = state & STATE_CONTROL != 0;
        let w = &mut self.wiz;
        if sym == XK_ESCAPE {
            if w.dropdown.is_some() {
                w.dropdown = None;
            } else {
                w.focus = None;
            }
            return true;
        }
        if w.dropdown.is_some() {
            return false;
        }
        let Some(f) = w.focus else {
            return match sym {
                XK_RETURN | XK_KP_ENTER if w.step < STEP_REVIEW => w.next(),
                XK_TAB if w.step == STEP_WELCOME => {
                    w.focus = Some(Field::LangFilter);
                    true
                }
                XK_TAB if w.step == STEP_DISK && w.encrypt_luks2 => {
                    w.focus = Some(Field::LuksPassphrase);
                    true
                }
                XK_TAB if w.step == STEP_ACCOUNT => {
                    w.focus = Some(Field::FullName);
                    true
                }
                XK_UP | XK_DOWN if w.step == STEP_WELCOME => {
                    move_lang(w, if sym == XK_UP { -1 } else { 1 });
                    self.sync_locale_chrome_and_kb();
                    true
                }
                XK_UP | XK_DOWN if w.step == STEP_REGION => {
                    move_tz(w, if sym == XK_UP { -1 } else { 1 });
                    true
                }
                _ => false,
            };
        };
        match sym {
            XK_TAB | XK_ISO_LEFT_TAB => {
                let ring: Option<&[Field]> = if ACCOUNT_FIELDS.contains(&f) {
                    Some(&ACCOUNT_FIELDS)
                } else if DISK_LUKS_FIELDS.contains(&f) {
                    Some(&DISK_LUKS_FIELDS)
                } else {
                    None
                };
                if let Some(fields) = ring {
                    if let Some(i) = fields.iter().position(|x| *x == f) {
                        let back = sym == XK_ISO_LEFT_TAB || state & STATE_SHIFT != 0;
                        let n = fields.len();
                        let next = fields[(i + if back { n - 1 } else { 1 }) % n];
                        w.focus = Some(next);
                        w.field_mut(next).end();
                    }
                }
            }
            XK_RETURN | XK_KP_ENTER => match f {
                Field::LangFilter => {
                    if let Some(code) = w.languages_filtered().first().map(|m| m.code) {
                        w.set_locale(code);
                        self.sync_locale_chrome_and_kb();
                    }
                }
                Field::TzFilter => {
                    if let Some(z) = w.zones_filtered().first().map(|z| z.to_string()) {
                        w.set_timezone(&z);
                    }
                }
                _ if DISK_LUKS_FIELDS.contains(&f) => {
                    if w.blocker(STEP_DISK).is_none() {
                        w.next();
                    } else if f == Field::LuksPassphrase {
                        w.focus = Some(Field::LuksConfirm);
                    }
                }
                _ if ACCOUNT_FIELDS.contains(&f) => {
                    if w.blocker(STEP_ACCOUNT).is_none() {
                        w.next();
                    } else if let Some(i) = ACCOUNT_FIELDS.iter().position(|x| *x == f) {
                        let next = ACCOUNT_FIELDS[(i + 1) % ACCOUNT_FIELDS.len()];
                        w.focus = Some(next);
                    }
                }
                _ => {}
            },
            XK_BACKSPACE => w.edit(f, TextField::backspace),
            XK_DELETE => w.edit(f, TextField::delete),
            XK_LEFT => w.edit(f, TextField::left),
            XK_RIGHT => w.edit(f, TextField::right),
            XK_HOME => w.edit(f, TextField::home),
            XK_END => w.edit(f, TextField::end),
            XK_UP | XK_DOWN if f == Field::LangFilter => {
                move_lang(w, if sym == XK_UP { -1 } else { 1 });
                self.sync_locale_chrome_and_kb();
            }
            XK_UP | XK_DOWN if f == Field::TzFilter => move_tz(w, if sym == XK_UP { -1 } else { 1 }),
            _ if ctrl => {
                if self.keymap.keysym(code, 0) == u32::from(b'a') {
                    w.field_mut(f).select_all();
                } else {
                    return false;
                }
            }
            _ => match self.keymap.char_of(code, state) {
                Some(ch) => w.edit(f, |t| t.insert(ch)),
                None => return false,
            },
        }
        true
    }
}

/// Up / Down in the language list.
fn move_lang(w: &mut Wizard, d: i32) {
    let list = w.languages_filtered();
    if list.is_empty() {
        return;
    }
    let i = list
        .iter()
        .position(|m| m.code == w.locale_code)
        .map_or(0, |i| (i as i32 + d).clamp(0, list.len() as i32 - 1) as usize);
    if let Some(m) = list.get(i) {
        w.set_locale(m.code);
    }
}

/// Up / Down in the time zone list.
fn move_tz(w: &mut Wizard, d: i32) {
    let list = w.zones_filtered();
    let i = list.iter().position(|z| *z == w.timezone).map_or(0, |i| (i as i32 + d).clamp(0, list.len() as i32 - 1) as usize);
    if let Some(z) = list.get(i).map(|z| z.to_string()) {
        w.set_timezone(&z);
        if i < w.tz_scroll {
            w.tz_scroll = i;
        } else if i >= w.tz_scroll + 10 {
            w.tz_scroll = i - 9;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn window_fits_the_monitor() {
        assert_eq!(fit_scale(2.0, 3840, 2160), 2.0);
        assert_eq!(fit_scale(1.0, 1920, 1080), 1.0);
        assert_eq!(fit_scale(1.25, 1920, 1080), 1.25);
        let s = fit_scale(2.0, 1920, 1080);
        assert!(s < 1.6 && WIN_H as f32 * s <= 1080.0 - 112.0, "{s}");
        assert!(WIN_H as f32 * fit_scale(1.25, 1366, 768) <= 768.0 - 112.0);
        assert_eq!(fit_scale(1.0, 640, 480), 0.75);

        // 1920x1200 @ 1.75x with 70px taskbar (workarea height = 1130 px, 646 lpx @ 1.75x):
        // client height + scaled WM frame fits strictly inside workarea so footer buttons stay visible.
        let s_175 = fit_scale_in_workarea(1.75, 1920, 1130, 1200);
        let h_175 = (WIN_H as f32 * s_175).round() as i32;
        let frame_175 = (WM_FRAME_H_LPX * s_175).round() as i32;
        assert!(h_175 + frame_175 <= 1130, "s={s_175} h={h_175} frame={frame_175}");
        let (px, py) = place_window_in_workarea((0, 0, 1920, 1130), 1200, (WIN_W as f32 * s_175).round() as u32, h_175 as u32, s_175);
        assert!(px >= 0 && py >= 0 && py + h_175 + frame_175 <= 1130);

        // 1366x768 @ 1.0x keeps 1.00 scale while fitting cleanly inside workarea (720 px).
        let s_1366 = fit_scale_in_workarea(1.0, 1366, 720, 768);
        assert_eq!(s_1366, 1.0);
        assert!((WIN_H as f32 * s_1366).round() as i32 + WM_FRAME_H_LPX as i32 <= 720);
    }
}
