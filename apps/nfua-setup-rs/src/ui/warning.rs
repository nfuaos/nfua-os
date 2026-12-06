//! The installer's warning window (`nfua-setup --warning TITLE TEXT`, and the live session's
//! graphics notice `--check-nvidia-warning`): a small fixed-size dialog on the wizard's
//! drawing stack (HiDPI, NFUA emblem, the dark palette).
//!
//! Answers: [`CONTINUE`] (the default button, Return, Escape and closing the window),
//! [`STOP`] (only the explicit "Stop installing" button), [`NO_WINDOW`] (no display / no fonts:
//! the caller falls back).

use super::paint::{hex, mix, Painter, Palette, Rect};
use nfua_common_rs::shm_surface::{self, ShmSurface};
use nfua_common_rs::text::TextEngine;
use nfua_common_rs::window_geom;
use x11rb::connection::Connection;
use x11rb::protocol::xproto::{ConnectionExt as _, EventMask};
use x11rb::protocol::Event;
use x11rb::rust_connection::RustConnection;

pub const CONTINUE: i32 = 0;
pub const STOP: i32 = 3;
pub const NO_WINDOW: i32 = 4;

/// Logical width of the dialog.
pub const DLG_W: i32 = 560;
const PAD: i32 = 24;
const EMBLEM: i32 = 30;
const TITLE_SIZE: f32 = 15.5;
const TITLE_LH: i32 = 21;
const BODY_SIZE: f32 = 13.0;
const BODY_LH: i32 = 19;
const NOTE_TITLE_SIZE: f32 = 13.5;
const NOTE_SIZE: f32 = 12.5;
const NOTE_LH: i32 = 18;
const BTN_H: i32 = 36;
/// The banner's warning colour (left bar and icon).
const AMBER: (u8, u8, u8) = hex(0xffb900);

/// What the dialog shows.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Dialog {
    pub title: String,
    pub text: String,
    /// A second, highlighted notice under the text (title, body).
    pub note: Option<(String, String)>,
    /// One "OK" button instead of "Stop installing" / "Continue installing".
    pub notice_only: bool,
}

impl Dialog {
    pub fn continue_label(&self) -> &'static str {
        if self.notice_only {
            "OK"
        } else {
            "Continue installing"
        }
    }
}

/// The laid-out dialog (logical pixels).
#[derive(Debug, Clone, Default)]
pub struct Layout {
    pub h: i32,
    title: Vec<String>,
    body: Vec<String>,
    note_title: Vec<String>,
    note_body: Vec<String>,
    note: Option<Rect>,
    pub stop: Option<Rect>,
    pub cont: Rect,
}

fn line_h(l: &str, lh: i32) -> i32 {
    if l.is_empty() {
        lh / 2
    } else {
        lh
    }
}

/// Wrap every text and place the parts.
pub fn layout(p: &mut Painter, d: &Dialog) -> Layout {
    let tx = PAD + EMBLEM + 14;
    let title = p.wrap(d.title.trim(), TITLE_SIZE, true, (DLG_W - tx - PAD) as f32);
    let body = p.wrap(d.text.trim_end(), BODY_SIZE, false, (DLG_W - 2 * PAD) as f32);
    let mut y = PAD + (title.len() as i32 * TITLE_LH).max(EMBLEM) + 16;
    y += body.iter().map(|l| line_h(l, BODY_LH)).sum::<i32>();
    let (mut note_title, mut note_body, mut note) = (Vec::new(), Vec::new(), None);
    if let Some((nt, nb)) = &d.note {
        y += 14;
        let inner = (DLG_W - 2 * PAD - 4 - 2 * 14 - 26) as f32;
        note_title = p.wrap(nt, NOTE_TITLE_SIZE, true, inner);
        note_body = p.wrap(nb, NOTE_SIZE, false, inner);
        let h = 12 + note_title.len() as i32 * NOTE_LH + 4 + note_body.iter().map(|l| line_h(l, NOTE_LH)).sum::<i32>() + 12;
        note = Some(Rect::new(PAD, y, DLG_W - 2 * PAD, h));
        y += h;
    }
    y += 22;
    let bw = |p: &mut Painter, t: &str| (p.text_w(t, 13.5, true).ceil() as i32 + 40).max(120);
    let cw = bw(p, d.continue_label());
    let cont = Rect::new(DLG_W - PAD - cw, y, cw, BTN_H);
    let stop = (!d.notice_only).then(|| {
        let sw = bw(p, "Stop installing");
        Rect::new(cont.x - 10 - sw, y, sw, BTN_H)
    });
    Layout { h: y + BTN_H + PAD, title, body, note_title, note_body, note, stop, cont }
}

fn button(p: &mut Painter, r: Rect, t: &str, primary: bool) {
    let pal = p.pal;
    let hov = p.hovered(r);
    let rad = p.r(8);
    let (fill, fg, border) = if primary {
        (if hov { mix(pal.accent, hex(0xffffff), 0.12) } else { pal.accent }, pal.on_accent, pal.accent)
    } else {
        (if hov { pal.card_hover } else { pal.card }, pal.text, pal.border_strong)
    };
    p.rfill(r, rad, border);
    p.rfill(Rect::new(r.x + 1, r.y + 1, r.w - 2, r.h - 2), (rad - 1).max(0), fill);
    p.text_center(r, t, 13.5, true, fg);
}

/// A warning triangle with an exclamation mark in the square `(x, y, size)`.
fn warn_icon(p: &mut Painter, x: f32, y: f32, size: f32) {
    let (l, r, top, bot) = (x + 1.0, x + size - 1.0, y + 1.5, y + size - 2.0);
    let cx = x + size / 2.0;
    p.line(l, bot, cx, top, 2.0, AMBER);
    p.line(cx, top, r, bot, 2.0, AMBER);
    p.line(l, bot, r, bot, 2.0, AMBER);
    p.line(cx, y + size * 0.38, cx, y + size * 0.62, 1.8, AMBER);
    p.circle(cx, y + size * 0.76, 1.1, AMBER);
}

/// Draw the dialog (the surface is `DLG_W × l.h` logical pixels).
pub fn render(p: &mut Painter, d: &Dialog, l: &Layout) {
    let pal = p.pal;
    p.surf.clear(pal.bg);
    p.emblem(PAD, PAD, EMBLEM);
    let tx = (PAD + EMBLEM + 14) as f32;
    let tw = (DLG_W - PAD) as f32 - tx;
    let title_h = l.title.len() as i32 * TITLE_LH;
    let mut cy = PAD as f32 + ((EMBLEM - title_h).max(0) / 2) as f32 + TITLE_LH as f32 / 2.0;
    for t in &l.title {
        p.text(tx, cy, t, TITLE_SIZE, true, pal.text, tw);
        cy += TITLE_LH as f32;
    }
    let mut y = PAD + title_h.max(EMBLEM) + 16;
    for b in &l.body {
        let h = line_h(b, BODY_LH);
        p.text(PAD as f32, y as f32 + h as f32 / 2.0, b, BODY_SIZE, false, mix(pal.text, pal.dim, 0.35), (DLG_W - 2 * PAD) as f32);
        y += h;
    }
    if let (Some(r), Some(_)) = (l.note, &d.note) {
        p.rfill(r, p.r(6), pal.warn_bg);
        p.fill(r.x, r.y, 4, r.h, AMBER);
        let ix = (r.x + 4 + 14) as f32;
        warn_icon(p, ix, (r.y + 12) as f32, 18.0);
        let x = ix + 26.0;
        let w = (r.x + r.w - 14) as f32 - x;
        let mut y = r.y + 12;
        for t in &l.note_title {
            p.text(x, y as f32 + NOTE_LH as f32 / 2.0, t, NOTE_TITLE_SIZE, true, pal.text, w);
            y += NOTE_LH;
        }
        y += 4;
        for b in &l.note_body {
            let h = line_h(b, NOTE_LH);
            p.text(x, y as f32 + h as f32 / 2.0, b, NOTE_SIZE, false, mix(pal.text, pal.dim, 0.35), w);
            y += h;
        }
    }
    if let Some(s) = l.stop {
        button(p, s, "Stop installing", false);
    }
    button(p, l.cont, d.continue_label(), true);
}

/// The answer to a click at logical `(x, y)`, if it hit a button.
pub fn hit(l: &Layout, x: f32, y: f32) -> Option<i32> {
    if l.cont.contains(x, y) {
        Some(CONTINUE)
    } else if l.stop.is_some_and(|s| s.contains(x, y)) {
        Some(STOP)
    } else {
        None
    }
}

fn measure(text: &mut TextEngine, s: f32, d: &Dialog) -> Layout {
    let mut tiny = ShmSurface::new_offscreen(1, 1);
    let mut p = Painter { surf: &mut tiny, text, s, pal: Palette::new(false), modern: false, pointer: None, clip_y: None };
    layout(&mut p, d)
}

/// Render the dialog offscreen into a PNG (no display needed).
pub fn screenshot(d: &Dialog, s: f32, file: &std::path::Path) -> Result<(), String> {
    let mut text = TextEngine::new(None).ok_or("no fonts: the text engine could not start")?;
    let l = measure(&mut text, s, d);
    let mut surf = ShmSurface::new_offscreen((DLG_W as f32 * s).round() as u32, (l.h as f32 * s).round() as u32);
    let mut p = Painter { surf: &mut surf, text: &mut text, s, pal: Palette::new(false), modern: false, pointer: None, clip_y: None };
    render(&mut p, d, &l);
    surf.save_png(file).map_err(|e| format!("{}: {e}", file.display()))
}

/// Show the dialog and wait for the answer. Never fails: no window = [`NO_WINDOW`].
pub fn show(d: &Dialog) -> i32 {
    match run(d) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("nfua-setup: the warning window could not be shown: {e}");
            NO_WINDOW
        }
    }
}

fn run(d: &Dialog) -> Result<i32, String> {
    shm_surface::configure_glibc_allocator();
    let (conn, screen_num) = RustConnection::connect(None).map_err(|e| format!("cannot connect to the X display: {e}"))?;
    let mut text = TextEngine::new(None).ok_or("no fonts: the text engine could not start")?;
    let screen = conn.setup().roots[screen_num].clone();
    let root = screen.root;
    let full = nfua_common_rs::x11::Rect { x: 0, y: 0, width: i32::from(screen.width_in_pixels), height: i32::from(screen.height_in_pixels) };
    let (m, _) = nfua_common_rs::x11::primary_monitor(&conn, root, full);
    let want = shm_surface::detect_scale_strict(Some(&conn), screen_num).max(0.75);
    // the wrapped height depends on the scale only through rounding: fit by width first
    let s = want.min((m.width as f32 - 16.0) / DLG_W as f32).max(0.75);
    let l = measure(&mut text, s, d);
    let (w, h) = ((DLG_W as f32 * s).round() as u32, (l.h as f32 * s).round() as u32);
    let (x, y) = ((m.x + (m.width - w as i32) / 2).max(0), (m.y + (m.height - h as i32) / 2).max(0));
    let mask = EventMask::EXPOSURE | EventMask::STRUCTURE_NOTIFY | EventMask::KEY_PRESS | EventMask::BUTTON_PRESS | EventMask::POINTER_MOTION | EventMask::LEAVE_WINDOW;
    let zw = window_geom::create_zero_flicker_window(&conn, screen_num, x, y, w, h, w, h, Some((w, h)), mask)?;
    window_geom::set_window_title(&conn, zw.window, &d.title);
    window_geom::set_wm_class(&conn, zw.window, "nfua-setup-warning", "nfua-setup");
    window_geom::set_always_on_top(&conn, root, zw.window, true);
    let mut surf = ShmSurface::new(&conn);
    surf.ensure_size(&conn, w, h);
    let mut pointer: Option<(f32, f32)> = None;
    let draw = |surf: &mut ShmSurface, text: &mut TextEngine, pointer: Option<(f32, f32)>| {
        let mut p = Painter { surf, text, s, pal: Palette::new(false), modern: false, pointer, clip_y: None };
        render(&mut p, d, &l);
    };
    draw(&mut surf, &mut text, pointer);
    conn.map_window(zw.window).map_err(|e| e.to_string())?;
    conn.flush().map_err(|e| e.to_string())?;
    let _ = surf.present(&conn, zw.window, zw.gc, zw.depth);
    window_geom::raise_and_activate(&conn, root, zw.window);
    let keymap = super::keys::Keymap::from_connection(&conn);
    loop {
        let ev = conn.wait_for_event().map_err(|e| format!("X connection lost: {e}"))?;
        let mut dirty = false;
        match ev {
            Event::Expose(e) if e.count == 0 => {
                let _ = surf.present(&conn, zw.window, zw.gc, zw.depth);
            }
            Event::MotionNotify(e) => {
                let np = Some((f32::from(e.event_x) / s, f32::from(e.event_y) / s));
                let over = |p: Option<(f32, f32)>| p.and_then(|(x, y)| hit(&l, x, y));
                dirty = over(np) != over(pointer);
                pointer = np;
            }
            Event::LeaveNotify(_) => {
                dirty = pointer.is_some();
                pointer = None;
            }
            Event::ButtonPress(e) if e.detail == 1 => {
                if let Some(a) = hit(&l, f32::from(e.event_x) / s, f32::from(e.event_y) / s) {
                    return Ok(a);
                }
            }
            Event::KeyPress(e) => {
                use super::keys::{XK_ESCAPE, XK_KP_ENTER, XK_RETURN};
                let sym = keymap.keysym(e.detail, 0);
                if [XK_RETURN, XK_KP_ENTER, XK_ESCAPE].contains(&sym) {
                    return Ok(CONTINUE);
                }
            }
            Event::ClientMessage(e) if e.data.as_data32()[0] == zw.wm_delete_window => return Ok(CONTINUE),
            _ => {}
        }
        if dirty {
            draw(&mut surf, &mut text, pointer);
            let _ = surf.present(&conn, zw.window, zw.gc, zw.depth);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dlg(notice_only: bool, note: bool) -> Dialog {
        Dialog {
            title: "This EFI partition is shared with another system".into(),
            text: "NFUA OS is about to use the EFI partition /dev/sda1.\n\nTo keep the two systems apart, stop here.".into(),
            note: note.then(|| ("NVIDIA graphics driver is not active".into(), "Detected NVIDIA graphics device(s).".into())),
            notice_only,
        }
    }

    #[test]
    fn layout_buttons_and_answers() {
        let Some(mut text) = TextEngine::new(None) else { return };
        for s in [1.0, 1.5, 2.0] {
            let d = dlg(false, true);
            let l = measure(&mut text, s, &d);
            let stop = l.stop.expect("stop button");
            assert!(stop.x + stop.w <= l.cont.x, "stop left of continue");
            assert_eq!(l.cont.x + l.cont.w, DLG_W - PAD);
            assert!(l.note.is_some_and(|n| n.y + n.h <= l.cont.y));
            assert_eq!(l.h, l.cont.y + BTN_H + PAD);
            assert_eq!(hit(&l, (l.cont.x + 5) as f32, (l.cont.y + 5) as f32), Some(CONTINUE));
            assert_eq!(hit(&l, (stop.x + 5) as f32, (stop.y + 5) as f32), Some(STOP));
            assert_eq!(hit(&l, 2.0, 2.0), None);
            // the notice has one OK button and no Stop
            let n = dlg(true, false);
            let ln = measure(&mut text, s, &n);
            assert!(ln.stop.is_none() && ln.note.is_none());
            assert_eq!(n.continue_label(), "OK");
            assert!(ln.h < l.h);
        }
    }

    #[test]
    fn renders_offscreen_at_200_percent() {
        let Some(mut text) = TextEngine::new(None) else { return };
        let d = dlg(false, true);
        let s = 2.0;
        let l = measure(&mut text, s, &d);
        let mut surf = ShmSurface::new_offscreen((DLG_W as f32 * s) as u32, (l.h as f32 * s) as u32);
        let mut p = Painter { surf: &mut surf, text: &mut text, s, pal: Palette::new(false), modern: false, pointer: None, clip_y: None };
        render(&mut p, &d, &l);
        // the emblem's centre tile is gold, the continue button accent blue
        let px = |surf: &ShmSurface, x: i32, y: i32| {
            let o = ((y as u32 * surf.width() + x as u32) * 4) as usize;
            let b = &surf.pixels()[o..o + 3];
            (b[2], b[1], b[0])
        };
        let c = ((PAD + EMBLEM / 2) as f32 * s) as i32;
        assert_eq!(px(&surf, c, c), hex(0xffd700));
        let bx = ((l.cont.x + 4) as f32 * s) as i32;
        let by = ((l.cont.y + 4) as f32 * s) as i32;
        assert_eq!(px(&surf, bx, by), Palette::new(false).accent);
    }
}
