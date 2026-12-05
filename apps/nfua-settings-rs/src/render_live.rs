//! Live system-backed custom widgets for `nfua-settings-rs`.
//!
//! Renders real-time interactive controls and telemetry cards for Mouse, Update Auto,
//! Display Brightness, GPU Tuning (NVIDIA / AMD / Intel), CPU clocks, Sound (pactl), Visual Effects & Accessibility
//! (live xfconf), AutoPlay, Battery, Laptop, Performance (Mitigations + Memory/ZRAM), Accounts,
//! Time & Language, Default Apps, Network Status, Gaming Live Status, Touchpad, and Bluetooth.

use nfua_common_rs::shm_surface::ShmSurface;
use nfua_common_rs::text::{FontRole, TextEngine};
use nfua_common_rs::theme;
use nfua_common_rs::xcursor::CursorKind;

use crate::assets::{draw_radio_circle, draw_toggle_switch, fill_round_rect};
use crate::backends;
use crate::catalog::CustomKind;
use crate::render::{
    blend_rgb, draw_flat_btn, draw_live_toggle_block, draw_styled_btn, draw_styled_card,
    draw_styled_combo, draw_wrapped_dim, sc, wrap_lines, AdvTheme, HitRect, Palette, RenderView,
    SliderTrack,
};
use crate::sys_backends;

#[allow(clippy::too_many_arguments)]
fn draw_live_slider_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    sliders: &mut Vec<SliderTrack>,
    pal: &Palette,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    key: &str,
    label: &str,
    val: i64,
    min: i64,
    max: i64,
    step: i64,
    val_label: &str,
    desc: &str,
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let vis = |yy: i32, hh: i32| yy + hh > 0 && yy < ph;
    y += s(8);
    let (la, _, llh) = text.line_metrics(15.0, scale, FontRole::UiRegular);
    if vis(y, llh) {
        surf.draw_text(text, x, y + la, x + w, label, 15.0, scale, FontRole::UiRegular, pal.text);
    }
    y += llh + s(8);

    let max = max.max(min);
    let clamped = val.clamp(min, max);
    let tw = s(300).min(w - s(110)).max(s(140));
    let th = s(24);
    if vis(y, th) {
        let frac = if max > min {
            ((clamped - min) as f32 / (max - min) as f32).clamp(0.0, 1.0)
        } else {
            0.0
        };
        let cy = y + th / 2;
        let fill_w = ((tw as f32) * frac).round() as i32;
        surf.fill_rect(x, cy - s(1).max(1), tw, s(2).max(2), pal.groove);
        surf.fill_rect(x, cy - s(1).max(1), fill_w, s(2).max(2), pal.accent);
        let kx = x + fill_w;
        fill_round_rect(surf, kx - s(4), cy - s(11), s(8), s(22), s(4) as f32, pal.accent, 255);
        let (va, _, vlh) = text.line_metrics(13.5, scale, FontRole::UiRegular);
        surf.draw_text(
            text,
            x + tw + s(14),
            y + (th - vlh) / 2 + va,
            x + w,
            val_label,
            13.5,
            scale,
            FontRole::UiRegular,
            pal.dim,
        );
        hits.push(HitRect {
            id: format!("slider:{key}"),
            x: x - s(6),
            y,
            w: tw + s(12),
            h: th,
            cursor: CursorKind::Pointer,
        });
        sliders.push(SliderTrack {
            key: key.to_string(),
            x,
            w: tw,
            min,
            max,
            step,
        });
    }
    y += th + s(6);
    if !desc.is_empty() {
        y = draw_wrapped_dim(surf, text, x, y, w, ph, desc, 13.0, pal.dim, scale);
    }
    y + s(8)
}

#[allow(clippy::too_many_arguments)]
fn draw_live_combo_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    pal: &Palette,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    choice_key: &str,
    label: &str,
    current_label: &str,
    desc: &str,
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let vis = |yy: i32, hh: i32| yy + hh > 0 && yy < ph;
    y += s(8);
    let (la, _, llh) = text.line_metrics(15.0, scale, FontRole::UiRegular);
    if vis(y, llh) {
        surf.draw_text(text, x, y + la, x + w, label, 15.0, scale, FontRole::UiRegular, pal.text);
    }
    y += llh + s(6);
    let cw = s(340).min(w);
    let ch = s(32);
    let hid = format!("choice:{choice_key}");
    if vis(y, ch) {
        draw_styled_combo(
            surf,
            text,
            at,
            x,
            y,
            cw,
            ch,
            current_label,
            view.hover_id == Some(hid.as_str()),
            scale,
        );
        hits.push(HitRect {
            id: hid,
            x,
            y,
            w: cw,
            h: ch,
            cursor: CursorKind::Pointer,
        });
    }
    y += ch + s(6);
    if !desc.is_empty() {
        y = draw_wrapped_dim(surf, text, x, y, w, ph, desc, 13.0, pal.dim, scale);
    }
    y + s(6)
}

/// The numbered active layouts (↑ / ↓ / × per row, all on release) and the searchable Add picker.
#[allow(clippy::too_many_arguments)]
fn draw_layout_list(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    pal: &Palette,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    pairs: &[sys_backends::LayoutPair],
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let vis = |yy: i32, hh: i32| yy + hh > 0 && yy < ph;
    y += s(8);
    let (la, _, llh) = text.line_metrics(15.0, scale, FontRole::UiRegular);
    if vis(y, llh) {
        surf.draw_text(text, x, y + la, x + w, "Active keyboard layouts", 15.0, scale, FontRole::UiRegular, pal.text);
    }
    y += llh + s(4);
    y = draw_wrapped_dim(
        surf, text, x, y, w, ph,
        "Up to 4 layouts. The first one is the default; the switch key goes through them in this order. Every change applies at once and is kept for every sign-in (~/.config/nfua/session/keyboard.json).",
        13.0, pal.dim, scale,
    );
    y += s(6);

    let n = pairs.len();
    let cw = s(560).min(w);
    let row_h = s(40);
    let card_h = (n.max(1) as i32) * row_h + s(2);
    if vis(y, card_h) {
        draw_styled_card(surf, at, x, y, cw, card_h, at.card_bg, at.border);
    }
    let (ra, _, rlh) = text.line_metrics(14.0, scale, FontRole::UiRegular);
    let (bw, bh, gap) = (s(30), s(28), s(6));
    let btn_x0 = x + cw - s(10) - 3 * bw - 2 * gap;
    if n == 0 && vis(y, row_h) {
        surf.draw_text(text, x + s(14), y + s(1) + (row_h - rlh) / 2 + ra, x + cw, "No layouts reported by the X server", 14.0, scale, FontRole::UiRegular, at.dim);
    }
    for (i, pair) in pairs.iter().enumerate() {
        let ry = y + s(1) + (i as i32) * row_h;
        if !vis(ry, row_h) {
            continue;
        }
        let row_bg = if i % 2 == 1 { at.card_alt } else { at.card_bg };
        if i % 2 == 1 {
            surf.fill_rect(x + 1, ry, cw - 2, row_h, row_bg);
        }
        let ink = theme::ensure_visible_on_bg(at.text, row_bg, 4.5);
        let label = sys_backends::layout_row_label(i, pair);
        let mut tx_max = btn_x0 - s(10);
        if i == 0 {
            let tag = "Default";
            let tw = text.measure_width(tag, 12.0, scale, FontRole::UiRegular);
            let (ta, _, tlh) = text.line_metrics(12.0, scale, FontRole::UiRegular);
            let tag_x = btn_x0 - s(12) - tw;
            let dim = theme::ensure_visible_on_bg(at.dim, row_bg, 3.5);
            surf.draw_text(text, tag_x, ry + (row_h - tlh) / 2 + ta, btn_x0, tag, 12.0, scale, FontRole::UiRegular, dim);
            tx_max = tag_x - s(10);
        }
        let el = text.elide_right(&label, tx_max - x - s(14), 14.0, scale, FontRole::UiRegular);
        surf.draw_text(text, x + s(14), ry + (row_h - rlh) / 2 + ra, tx_max, &el, 14.0, scale, FontRole::UiRegular, ink);
        let by = ry + (row_h - bh) / 2;
        let btns = [
            (format!("live:kbl_up:{i}"), "\u{2191}", i > 0),
            (format!("live:kbl_down:{i}"), "\u{2193}", i + 1 < n),
            (format!("live:kbl_rm:{i}"), "\u{00d7}", n > 1),
        ];
        for (k, (id, glyph, enabled)) in btns.iter().enumerate() {
            let bx = btn_x0 + (k as i32) * (bw + gap);
            draw_styled_btn(surf, text, hits, at, id, glyph, bx, by, bw, bh, false, *enabled, view.hover_id, scale);
        }
    }
    y += card_h + s(10);

    let full = n >= sys_backends::MAX_XKB_GROUPS;
    let combo_w = s(340).min(w);
    let ch = s(32);
    if vis(y, ch) {
        if full {
            draw_styled_btn(surf, text, hits, at, "choice:live_xkb_add", "+ Add layout\u{2026}", x, y, combo_w, ch, false, false, view.hover_id, scale);
        } else {
            let hid = "choice:live_xkb_add";
            draw_styled_combo(surf, text, at, x, y, combo_w, ch, "+ Add layout\u{2026}", view.hover_id == Some(hid), scale);
            hits.push(HitRect { id: hid.into(), x, y, w: combo_w, h: ch, cursor: CursorKind::Pointer });
        }
    }
    y += ch + s(6);
    let hint = if full {
        "X11 keeps at most 4 layouts at once: remove one to add another."
    } else {
        "Search by language or code, for example: ger or de, pol or pl, sp or es."
    };
    y = draw_wrapped_dim(surf, text, x, y, w, ph, hint, 13.0, pal.dim, scale);
    y + s(6)
}

#[allow(clippy::too_many_arguments)]
fn draw_kv_card(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    at: &AdvTheme,
    x: i32,
    y: i32,
    w: i32,
    ph: i32,
    rows: &[(&str, String)],
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let vis = |yy: i32, hh: i32| yy + hh > 0 && yy < ph;
    if rows.is_empty() {
        return y;
    }
    let label_w = s(188).min(w / 2);
    let val_x = x + s(16) + label_w;
    let val_w = (w - label_w - s(32)).max(s(100));
    let (ra, _, rlh) = text.line_metrics(13.0, scale, FontRole::UiRegular);
    let v_step = rlh + s(2);

    let mut wrapped_rows: Vec<(&str, Vec<String>, i32)> = Vec::with_capacity(rows.len());
    let mut card_h = s(12);
    for (lbl, val) in rows {
        let mut lines = wrap_lines(text, val, val_w, 13.0, scale, FontRole::UiRegular, 3);
        if lines.is_empty() {
            lines.push("—".into());
        }
        let rh = ((lines.len() as i32) * v_step - s(2) + s(10)).max(s(26));
        card_h += rh;
        wrapped_rows.push((*lbl, lines, rh));
    }

    if vis(y, card_h) {
        draw_styled_card(surf, at, x, y, w, card_h, at.card_bg, at.border);
        let mut ry = y + s(6);
        for (idx, (lbl, lines, rh)) in wrapped_rows.iter().enumerate() {
            let row_bg = if idx % 2 == 1 { at.card_alt } else { at.card_bg };
            if idx % 2 == 1 && ry + rh > 0 && ry < ph {
                surf.fill_rect(x + 1, ry, w - 2, *rh, row_bg);
            }
            if ry + rh > 0 && ry < ph {
                let l_col = theme::ensure_visible_on_bg(at.dim, row_bg, 3.5);
                let v_col = theme::ensure_visible_on_bg(at.text, row_bg, 4.5);
                let lel = text.elide_right(lbl, label_w - s(10), 13.0, scale, FontRole::UiRegular);
                surf.draw_text(
                    text,
                    x + s(14),
                    ry + s(5) + ra,
                    val_x - s(8),
                    &lel,
                    13.0,
                    scale,
                    FontRole::UiRegular,
                    l_col,
                );
                let mut ly = ry + s(5);
                for ln in lines {
                    let vel = text.elide_right(ln, val_w, 13.0, scale, FontRole::UiRegular);
                    surf.draw_text(
                        text,
                        val_x,
                        ly + ra,
                        x + w - s(14),
                        &vel,
                        13.0,
                        scale,
                        FontRole::UiRegular,
                        v_col,
                    );
                    ly += v_step;
                }
            }
            ry += *rh;
        }
    }
    y + card_h + s(12)
}

#[allow(clippy::too_many_arguments)]
fn draw_loading_card(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    at: &AdvTheme,
    x: i32,
    y: i32,
    w: i32,
    ph: i32,
    msg: &str,
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let ch = s(46);
    if y + ch > 0 && y < ph {
        draw_styled_card(surf, at, x, y, w, ch, at.card_bg, at.border);
        let (a, _, lh) = text.line_metrics(13.5, scale, FontRole::UiRegular);
        let col = theme::ensure_visible_on_bg(at.dim, at.card_bg, 3.5);
        surf.draw_text(
            text,
            x + s(14),
            y + (ch - lh) / 2 + a,
            x + w - s(14),
            msg,
            13.5,
            scale,
            FontRole::UiRegular,
            col,
        );
    }
    y + ch + s(10)
}

/// A bold sub-heading inside a live widget.
#[allow(clippy::too_many_arguments)]
fn draw_live_subhead(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    pal: &Palette,
    x: i32,
    y: i32,
    w: i32,
    ph: i32,
    title: &str,
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let y = y + s(12);
    let (a, _, lh) = text.line_metrics(16.0, scale, FontRole::UiBold);
    if y + lh > 0 && y < ph {
        surf.draw_text(text, x, y + a, x + w, title, 16.0, scale, FontRole::UiBold, pal.text);
    }
    y + lh + s(4)
}

/// One row of 1-click choice buttons; the active one is filled with the accent colour. Wraps when
/// the row is too narrow. `items` = `(hit id, label, active)`.
#[allow(clippy::too_many_arguments)]
fn draw_live_pill_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    y: i32,
    w: i32,
    ph: i32,
    items: &[(String, String, bool)],
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let bh = s(32);
    let gap = s(8);
    let (mut cx, mut cy) = (x, y + s(6));
    for (id, label, active) in items {
        let bw = (text.measure_width(label, 13.5, scale, FontRole::UiRegular) + s(32)).max(s(84)).min(w);
        if cx > x && cx + bw > x + w {
            cx = x;
            cy += bh + gap;
        }
        if cy + bh > 0 && cy < ph {
            draw_styled_btn(surf, text, hits, at, id, label, cx, cy, bw, bh, *active, true, view.hover_id, scale);
        }
        cx += bw + gap;
    }
    cy + bh + s(8)
}

/// `[−] [value] [+]` nudge buttons around a read-only value box.
#[allow(clippy::too_many_arguments)]
fn draw_nudge_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    y: i32,
    ph: i32,
    dec: (&str, &str),
    value: &str,
    inc: (&str, &str),
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let bh = s(30);
    if y + bh > 0 && y < ph {
        let bw = |t: &mut TextEngine, l: &str| (t.measure_width(l, 13.5, scale, FontRole::UiRegular) + s(24)).max(s(76));
        let mut cx = x;
        let dw = bw(text, dec.1);
        draw_styled_btn(surf, text, hits, at, dec.0, dec.1, cx, y, dw, bh, false, true, view.hover_id, scale);
        cx += dw + s(6);
        let box_w = (text.measure_width(value, 13.5, scale, FontRole::UiRegular) + s(24)).max(s(100));
        if at.modern {
            fill_round_rect(surf, cx, y, box_w, bh, at.r_input, at.field_bg, 255);
            crate::assets::stroke_round_rect(surf, cx, y, box_w, bh, at.r_input, 1.0, at.field_border);
        } else {
            surf.fill_rect(cx, y, box_w, bh, at.field_bg);
            surf.stroke_rect(cx, y, box_w, bh, 1, at.field_border);
        }
        let ink = theme::ensure_visible_on_bg(at.text, at.field_bg, 4.5);
        let (va, _, vlh) = text.line_metrics(13.5, scale, FontRole::UiRegular);
        let tw = text.measure_width(value, 13.5, scale, FontRole::UiRegular);
        surf.draw_text(text, cx + (box_w - tw) / 2, y + (bh - vlh) / 2 + va, cx + box_w, value, 13.5, scale, FontRole::UiRegular, ink);
        cx += box_w + s(6);
        let iw = bw(text, inc.1);
        draw_styled_btn(surf, text, hits, at, inc.0, inc.1, cx, y, iw, bh, false, true, view.hover_id, scale);
    }
    y + bh + s(8)
}

/// A status line in a card with a coloured edge: green = done, red = error, accent = waiting.
#[allow(clippy::too_many_arguments)]
fn draw_status_banner(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    at: &AdvTheme,
    x: i32,
    y: i32,
    w: i32,
    ph: i32,
    msg: &str,
    edge: (u8, u8, u8),
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let lines = wrap_lines(text, msg, w - s(36), 13.0, scale, FontRole::UiRegular, 4);
    let (a, _, lh) = text.line_metrics(13.0, scale, FontRole::UiRegular);
    let h = (lines.len().max(1) as i32) * (lh + s(2)) + s(16);
    if y + h > 0 && y < ph {
        draw_styled_card(surf, at, x, y, w, h, at.card_bg, at.border);
        surf.fill_rect(x + 1, y + 1, s(4).max(3), h - 2, edge);
        let ink = theme::ensure_visible_on_bg(at.text, at.card_bg, 4.5);
        let mut ly = y + s(8);
        for ln in &lines {
            surf.draw_text(text, x + s(18), ly + a, x + w - s(12), ln, 13.0, scale, FontRole::UiRegular, ink);
            ly += lh + s(2);
        }
    }
    y + h + s(10)
}

/// Small non-clickable chips (the GPU Tuning header badges).
#[allow(clippy::too_many_arguments)]
fn draw_badge_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    at: &AdvTheme,
    x: i32,
    y: i32,
    w: i32,
    ph: i32,
    badges: &[(String, bool)],
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let bh = s(26);
    let gap = s(8);
    let (a, _, lh) = text.line_metrics(12.5, scale, FontRole::UiRegular);
    let (mut cx, mut cy) = (x, y + s(4));
    for (label, accent) in badges {
        let bw = (text.measure_width(label, 12.5, scale, FontRole::UiRegular) + s(24)).min(w);
        if cx > x && cx + bw > x + w {
            cx = x;
            cy += bh + gap;
        }
        if cy + bh > 0 && cy < ph {
            let edge = if *accent { at.accent } else { at.border };
            draw_styled_card(surf, at, cx, cy, bw, bh, at.card_alt, edge);
            let ink = theme::ensure_visible_on_bg(at.text, at.card_alt, 4.5);
            let lbl = text.elide_right(label, bw - s(20), 12.5, scale, FontRole::UiRegular);
            surf.draw_text(text, cx + s(12), cy + (bh - lh) / 2 + a, cx + bw - s(8), &lbl, 12.5, scale, FontRole::UiRegular, ink);
        }
        cx += bw + gap;
    }
    cy + bh + s(10)
}

/// A row of plain action buttons `(id, label, primary, enabled)`; disabled ones get no hit.
#[allow(clippy::too_many_arguments)]
fn draw_action_row(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    y: i32,
    w: i32,
    ph: i32,
    buttons: &[(&str, &str, bool, bool)],
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let bh = s(32);
    let gap = s(8);
    let (mut cx, mut cy) = (x, y);
    for (id, lbl, primary, enabled) in buttons {
        let bw = (text.measure_width(lbl, 13.5, scale, FontRole::UiRegular) + s(32)).max(s(110)).min(w);
        if cx > x && cx + bw > x + w {
            cx = x;
            cy += bh + gap;
        }
        if cy + bh > 0 && cy < ph {
            draw_styled_btn(surf, text, hits, at, id, lbl, cx, cy, bw, bh, *primary && *enabled, *enabled, view.hover_id, scale);
        }
        cx += bw + gap;
    }
    cy + bh + s(10)
}

/// GPU Power Limit (NVIDIA): `−10 W` / value / `+10 W` / Apply / Default.
#[allow(clippy::too_many_arguments)]
fn draw_gpu_power_limit(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    sliders: &mut Vec<SliderTrack>,
    pal: &Palette,
    at: &AdvTheme,
    view: &RenderView<'_>,
    gpu: &sys_backends::GpuPowerLimitState,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let vis = |yy: i32, hh: i32| yy + hh > 0 && yy < ph;
    y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Power Limit (Watts)", scale);
    let target_w = view
        .gpu_pl_draft
        .unwrap_or_else(|| gpu.current_w.round() as u32)
        .clamp(gpu.min_w.ceil() as u32, (gpu.max_w.floor() as u32).max(gpu.min_w.ceil() as u32));
    let boot_s = gpu
        .boot_w
        .map(|w| format!("{w:.0} W (gpu-power-limit.service)"))
        .unwrap_or_else(|| "Not persisted at boot".into());
    let rows = vec![
        ("Active limit", format!("{:.0} W (default {:.0} W)", gpu.current_w, gpu.default_w)),
        ("Allowed range", format!("{:.0} W – {:.0} W", gpu.min_w, gpu.max_w)),
        ("Boot persistence", boot_s),
    ];
    y = draw_kv_card(surf, text, at, x, y, w, ph, &rows, scale);

    let lo_w = gpu.min_w.ceil() as i64;
    let hi_w = gpu.max_w.floor() as i64;
    if hi_w > lo_w {
        let sl_lbl = format!("{target_w} W");
        y = draw_live_slider_row(
            surf, text, hits, sliders, pal, x, y, w, ph,
            "live_gpu_pl",
            "Target power limit",
            i64::from(target_w),
            lo_w,
            hi_w,
            1,
            &sl_lbl,
            "",
            scale,
        );
    }

    let bh = s(30);
    if vis(y, bh) {
        let mut cx = x;
        draw_styled_btn(surf, text, hits, at, "live:gpu_pl_dec", "−10 W", cx, y, s(66), bh, false, true, view.hover_id, scale);
        cx += s(72);
        let box_w = s(84);
        if at.modern {
            fill_round_rect(surf, cx, y, box_w, bh, at.r_input, at.field_bg, 255);
            crate::assets::stroke_round_rect(surf, cx, y, box_w, bh, at.r_input, 1.0, at.field_border);
        } else {
            surf.fill_rect(cx, y, box_w, bh, at.field_bg);
            surf.stroke_rect(cx, y, box_w, bh, 1, at.field_border);
        }
        let txt_s = format!("{target_w} W");
        let ink = theme::ensure_visible_on_bg(at.text, at.field_bg, 4.5);
        let (va, _, vlh) = text.line_metrics(13.5, scale, FontRole::UiRegular);
        let tw = text.measure_width(&txt_s, 13.5, scale, FontRole::UiRegular);
        surf.draw_text(text, cx + (box_w - tw) / 2, y + (bh - vlh) / 2 + va, cx + box_w, &txt_s, 13.5, scale, FontRole::UiRegular, ink);
        cx += box_w + s(6);
        draw_styled_btn(surf, text, hits, at, "live:gpu_pl_inc", "+10 W", cx, y, s(66), bh, false, true, view.hover_id, scale);
        cx += s(74);
        let changed = target_w != gpu.current_w.round() as u32;
        draw_styled_btn(surf, text, hits, at, "live:gpu_pl_apply", "Apply", cx, y, s(86), bh, changed, true, view.hover_id, scale);
        cx += s(92);
        draw_styled_btn(surf, text, hits, at, "live:gpu_pl_reset", "Default", cx, y, s(86), bh, false, true, view.hover_id, scale);
    }
    y + bh + s(8)
}

/// The GPU helper result / busy line shared by every vendor section.
#[allow(clippy::too_many_arguments)]
fn draw_gpu_result(surf: &mut ShmSurface, text: &mut TextEngine, at: &AdvTheme, view: &RenderView<'_>, x: i32, mut y: i32, w: i32, ph: i32, scale: f32) -> i32 {
    if view.gpu_clk_busy {
        y = draw_status_banner(
            surf, text, at, x, y, w, ph,
            "Applying GPU settings… confirm the password prompt (Polkit) if one appears.",
            at.accent,
            scale,
        );
    } else if let Some((ok, msg)) = view.gpu_clk_result {
        y = draw_status_banner(surf, text, at, x, y, w, ph, msg, if *ok { at.ok } else { at.err }, scale);
    }
    y
}

/// NVIDIA: telemetry, Power Limit, VRAM Idle Floor (anti-jelly), Core Clock Cap, PowerMizer, boot step.
#[allow(clippy::too_many_arguments)]
fn draw_gpu_clocks(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    sliders: &mut Vec<SliderTrack>,
    pal: &Palette,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    scale: f32,
) -> i32 {
    use crate::gpu_clocks::{self, ClockDraft, ClockMode};
    let Some(gc) = view.gpu_clocks else {
        if let Some(gpu) = view.gpu_power {
            return draw_gpu_power_limit(surf, text, hits, sliders, pal, at, view, gpu, x, y, w, ph, scale);
        }
        return draw_loading_card(surf, text, at, x, y, w, ph, "Reading GPU telemetry and clocks (GPU helper / nvidia-smi)…", scale);
    };

    let rows = gpu_clocks::telemetry_rows(gc);
    y = draw_kv_card(surf, text, at, x, y, w, ph, &rows, scale);
    if let Some(gpu) = view.gpu_power {
        y = draw_gpu_power_limit(surf, text, hits, sliders, pal, at, view, gpu, x, y, w, ph, scale);
    }

    let clocks = gc.clocks.as_ref();
    let draft = clocks.map(|c| view.gpu_clk_draft.unwrap_or_else(|| ClockDraft::from_info(c)));
    if let (Some(c), Some(d)) = (clocks, draft) {
        // VRAM idle floor presets.
        y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Desktop Snappiness — VRAM Idle Floor (Anti-Jelly)", scale);
        let pills: Vec<(String, String, bool)> = ClockMode::ALL
            .iter()
            .map(|m| (format!("live:gpuclk_mode:{}", m.as_str()), m.button_label().to_string(), d.mode == *m))
            .collect();
        y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &pills, scale);
        let note = match d.mode {
            ClockMode::Stock => "The driver lowers VRAM clocks freely when idle (lowest power).".to_string(),
            ClockMode::Snappy => format!(
                "Keeps VRAM at {} MHz or more. Prevents VRAM from dropping to {} MHz (P8) on high-Hz/4K displays — kills 1-second window-drag lag at ~19 W & 0% fan.",
                c.recommended_vram_floor_mhz, c.min_mem_mhz
            ),
            ClockMode::Max => format!("VRAM stays at its full {} MHz all the time (most power, no downclock).", c.max_mem_mhz),
            ClockMode::Custom => format!("Pick the lowest VRAM clock allowed, {} – {} MHz.", c.min_mem_mhz, c.max_mem_mhz),
        };
        y = draw_wrapped_dim(surf, text, x, y, w, ph, &note, 13.0, pal.dim, scale);
        if d.mode == ClockMode::Custom && c.max_mem_mhz > c.min_mem_mhz {
            let v = d.vram_floor.clamp(c.min_mem_mhz, c.max_mem_mhz);
            let lbl = format!("{v} MHz");
            y = draw_live_slider_row(
                surf, text, hits, sliders, pal, x, y, w, ph,
                "live_gpuclk_floor",
                "VRAM idle floor",
                i64::from(v),
                i64::from(c.min_mem_mhz),
                i64::from(c.max_mem_mhz),
                1,
                &lbl,
                "",
                scale,
            );
            y = draw_nudge_row(
                surf, text, hits, at, view, x, y, ph,
                ("live:gpuclk_floor_dec", "−250 MHz"),
                &lbl,
                ("live:gpuclk_floor_inc", "+250 MHz"),
                scale,
            );
        } else {
            y += sc(6, scale);
        }

        // Core clock cap.
        y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Core Clock Cap (Optional Efficiency / Cool & Quiet)", scale);
        let cap_pills = vec![
            ("live:gpuclk_cap:off".to_string(), "Unlimited (Stock)".to_string(), !d.cap_on),
            ("live:gpuclk_cap:on".to_string(), "Cap Max Core".to_string(), d.cap_on),
        ];
        y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &cap_pills, scale);
        if d.cap_on && c.max_gr_mhz > c.min_gr_mhz {
            let v = d.core_cap.clamp(c.min_gr_mhz, c.max_gr_mhz);
            let lbl = format!("{v} MHz");
            y = draw_live_slider_row(
                surf, text, hits, sliders, pal, x, y, w, ph,
                "live_gpuclk_cap",
                "Maximum core clock",
                i64::from(v),
                i64::from(c.min_gr_mhz),
                i64::from(c.max_gr_mhz),
                1,
                &lbl,
                "",
                scale,
            );
            y = draw_nudge_row(
                surf, text, hits, at, view, x, y, ph,
                ("live:gpuclk_cap_dec", "−50 MHz"),
                &lbl,
                ("live:gpuclk_cap_inc", "+50 MHz"),
                scale,
            );
        } else {
            y = draw_wrapped_dim(surf, text, x, y, w, ph, "The core boosts as high as the card allows.", 13.0, pal.dim, scale);
        }
    }

    // PowerMizer (live, no password).
    y = draw_live_subhead(surf, text, pal, x, y, w, ph, "PowerMizer Mode (Zero-Root, On the Fly)", scale);
    let active = gc.powermizer_active();
    let pm_pills: Vec<(String, String, bool)> = [2u8, 0, 1]
        .iter()
        .map(|m| {
            let lbl = if *m == 1 { "Prefer Max Performance (1)".to_string() } else { gpu_clocks::powermizer_label(*m).to_string() };
            (format!("live:pmz_mode:{m}"), lbl, active == *m)
        })
        .collect();
    y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &pm_pills, scale);
    y = draw_wrapped_dim(
        surf, text, x, y, w, ph,
        "Applies at once through nvidia-settings (no password). Max Performance keeps clocks high while apps run.",
        13.0, pal.dim, scale,
    );
    y = draw_live_toggle_block(
        surf, text, hits, pal, x, y, w, ph,
        "live:pmz_follow",
        "Follow Power Plan automatically",
        gc.powermizer.follow_plan,
        "Saved for the power plan switch: Power saver → Adaptive, Balanced → Auto, High performance → Max Performance.",
        Some("Stored in: ~/.config/nfua/settings/gpu.json → powermizer_mode, powermizer_follow_plan"),
        view.show_details,
        scale,
    );

    if let (Some(c), Some(d)) = (clocks, draft) {
        let can_write = gc.helper_clocks && !view.gpu_clk_busy;
        y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Boot Persistence", scale);
        y = draw_live_toggle_block(
            surf, text, hits, pal, x, y, w, ph,
            "live:gpuclk_persist",
            "Apply at boot (AC power only — skips automatically on laptop battery)",
            d.persist,
            "",
            Some("Stored by the GPU helper (io.github.nfuaos.Gpu1) as a boot step."),
            view.show_details,
            scale,
        );
        y = draw_action_row(
            surf, text, hits, at, view, x, y, w, ph,
            &[
                ("live:gpuclk_apply", "Apply Clocks", d.differs(c), can_write),
                ("live:gpuclk_reset", "Reset to Stock", false, can_write),
                ("live:gpuclk_refresh", "Refresh", false, !view.gpu_clk_busy),
            ],
            scale,
        );
        if !gc.helper_clocks {
            y = draw_status_banner(
                surf, text, at, x, y, w, ph,
                "Read-only: the GPU helper (io.github.nfuaos.Gpu1) is not installed or does not support clocks yet. Live numbers come from nvidia-smi; PowerMizer above still works.",
                at.warn,
                scale,
            );
        }
    }
    draw_gpu_result(surf, text, at, view, x, y, w, ph, scale)
}

/// Settings → System → GPU Tuning: the header badges, the GPU switcher and the selected card's cockpit.
#[allow(clippy::too_many_arguments)]
fn draw_gpu_tuning(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    sliders: &mut Vec<SliderTrack>,
    pal: &Palette,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    scale: f32,
) -> i32 {
    use crate::gpu_tuning::{self, GpuVendor};
    let Some(gt) = view.gpu_tuning else {
        return draw_loading_card(surf, text, at, x, y, w, ph, "Detecting graphics cards (sysfs, no card is woken up)…", scale);
    };
    let count = match gt.gpus.len() {
        0 => "No GPU detected".to_string(),
        1 => "1 GPU detected".to_string(),
        n => format!("{n} GPUs detected"),
    };
    let mut badges = vec![(gt.form_factor.label().to_string(), true), (count, false)];
    if gt.gpus.iter().any(|g| g.card.suspended_rtd3) {
        badges.push(("Hybrid graphics · RTD3-safe".to_string(), false));
    }
    y = draw_badge_row(surf, text, at, x, y, w, ph, &badges, scale);
    let Some((sel, e)) = gt.selected(view.gpu_sel) else {
        let rows = vec![("Graphics", "No graphics card was found under /sys/class/drm.".to_string())];
        return draw_kv_card(surf, text, at, x, y, w, ph, &rows, scale);
    };
    if gt.gpus.len() > 1 {
        let pills: Vec<(String, String, bool)> =
            gt.gpus.iter().enumerate().map(|(i, g)| (format!("live:gput_sel:{i}"), g.card.pill_label(), i == sel)).collect();
        y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &pills, scale);
    }
    let c = &e.card;
    let refresh = [("live:gput_refresh", "Refresh", false, !view.gpu_clk_busy)];

    if c.suspended_rtd3 {
        let rows = vec![("GPU", c.display_name()), gpu_tuning::device_row(c), ("Power State", gpu_tuning::SUSPENDED_BADGE.to_string())];
        y = draw_kv_card(surf, text, at, x, y, w, ph, &rows, scale);
        y = draw_wrapped_dim(
            surf, text, x, y, w, ph,
            "The kernel has put this card to sleep to save battery. Settings does not wake it just to read numbers; start a game or app on it, then press Refresh.",
            13.0, pal.dim, scale,
        );
        return draw_action_row(surf, text, hits, at, view, x, y + sc(6, scale), w, ph, &refresh, scale);
    }

    match c.vendor {
        GpuVendor::Nvidia if view.gpu_clocks.is_some() || view.gpu_power.is_some() => {
            draw_gpu_clocks(surf, text, hits, sliders, pal, at, view, x, y, w, ph, scale)
        }
        GpuVendor::Amd if e.amd.is_some() => {
            let t = e.amd.as_ref().map(|t| (*t).clone()).unwrap_or_default();
            y = draw_kv_card(surf, text, at, x, y, w, ph, &gpu_tuning::amd_rows(c, &t), scale);
            y = draw_live_subhead(surf, text, pal, x, y, w, ph, "DPM Performance Mode", scale);
            let active = gpu_tuning::amd_active_plan(&t.perf_level);
            let pills: Vec<(String, String, bool)> = gpu_tuning::AMD_PLANS
                .iter()
                .map(|(plan, lbl, _)| (format!("live:gput_amd:{plan}"), lbl.to_string(), active == Some(*plan)))
                .collect();
            y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &pills, scale);
            let mut note = "Sets power_dpm_force_performance_level through the GPU helper (io.github.nfuaos.Gpu1.ApplyPowerPlan, password prompt). On battery the driver keeps auto.".to_string();
            if t.cap_w.is_none() {
                note.push_str(" This card does not expose a manual power cap.");
            } else {
                note.push_str(" The power cap is shown read-only.");
            }
            if gt.has_vendor(GpuVendor::Nvidia) {
                note.push_str(" With an NVIDIA card present, the helper applies power plans to the NVIDIA card first.");
            }
            y = draw_wrapped_dim(surf, text, x, y, w, ph, &note, 13.0, pal.dim, scale);
            y = draw_action_row(surf, text, hits, at, view, x, y + sc(6, scale), w, ph, &refresh, scale);
            draw_gpu_result(surf, text, at, view, x, y, w, ph, scale)
        }
        GpuVendor::Intel if e.intel.is_some() => {
            let t = e.intel.clone().unwrap_or_default();
            y = draw_kv_card(surf, text, at, x, y, w, ph, &gpu_tuning::intel_rows(c, &t), scale);
            y = draw_wrapped_dim(
                surf, text, x, y, w, ph,
                "Intel GT clocks are shown read-only. The driver scales them between the allowed range on its own; the power plan (Power & sleep) decides how eagerly the whole chip boosts.",
                13.0, pal.dim, scale,
            );
            draw_action_row(surf, text, hits, at, view, x, y + sc(6, scale), w, ph, &refresh, scale)
        }
        _ => {
            let rows = vec![("GPU", c.display_name()), gpu_tuning::device_row(c), ("Power State", gpu_tuning::power_state_text(c))];
            y = draw_kv_card(surf, text, at, x, y, w, ph, &rows, scale);
            let msg = if c.vendor == GpuVendor::Nvidia {
                "No live numbers: the GPU helper and nvidia-smi did not answer."
            } else {
                "This card has no tuning controls here; its driver manages the clocks."
            };
            y = draw_wrapped_dim(surf, text, x, y, w, ph, msg, 13.0, pal.dim, scale);
            draw_action_row(surf, text, hits, at, view, x, y + sc(6, scale), w, ph, &refresh, scale)
        }
    }
}

/// Settings → System → Performance → CPU Clocks & Downclock Control.
#[allow(clippy::too_many_arguments)]
fn draw_cpu_clocks(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    sliders: &mut Vec<SliderTrack>,
    pal: &Palette,
    at: &AdvTheme,
    view: &RenderView<'_>,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    scale: f32,
) -> i32 {
    use crate::cpu_clocks::{self, CpuDraft, CpuMode};
    let Some(cc) = view.cpu_clocks else {
        return draw_loading_card(surf, text, at, x, y, w, ph, "Reading CPU clocks (helper / sysfs)…", scale);
    };
    y = draw_kv_card(surf, text, at, x, y, w, ph, &cpu_clocks::telemetry_rows(cc), scale);
    let c = &cc.info;
    if !c.available {
        return draw_action_row(surf, text, hits, at, view, x, y, w, ph, &[("live:cpuclk_refresh", "Refresh", false, !view.cpu_busy)], scale);
    }
    let d = view.cpu_draft.cloned().unwrap_or_else(|| CpuDraft::from_info(c));
    let (floor, cap, gov, epp, turbo) = d.resolve(c);

    y = draw_live_subhead(surf, text, pal, x, y, w, ph, "CPU Downclock Presets", scale);
    let pills: Vec<(String, String, bool)> = CpuMode::ALL
        .iter()
        .map(|m| (format!("live:cpuclk_mode:{}", m.as_str()), m.button_label().to_string(), d.mode == *m))
        .collect();
    y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &pills, scale);
    let note = match d.mode {
        CpuMode::Stock => "Stock: the driver's own range and defaults.".to_string(),
        CpuMode::PowerSaver => "Lowest floor, power-saving EPP and Turbo off: coolest and quietest.".to_string(),
        CpuMode::Balanced => format!("Keeps every core at {floor} MHz or more so the desktop never feels sluggish after idle."),
        CpuMode::High => format!("Keeps every core at {floor} MHz or more with a performance-leaning EPP."),
        CpuMode::Max => format!("Every core stays at {cap} MHz: zero downclock (most power and heat)."),
        CpuMode::Custom => "Your own floor, cap, governor, EPP and Turbo.".to_string(),
    };
    y = draw_wrapped_dim(surf, text, x, y, w, ph, &note, 13.0, pal.dim, scale);

    let (lo, hi) = (i64::from(c.hw_min_mhz), i64::from(c.hw_max_mhz));
    let floor_lbl = format!("{floor} MHz");
    y = draw_live_slider_row(surf, text, hits, sliders, pal, x, y, w, ph, "live_cpuclk_floor", "Minimum clock floor", i64::from(floor), lo, hi, 1, &floor_lbl, "", scale);
    y = draw_nudge_row(surf, text, hits, at, view, x, y, ph, ("live:cpuclk_floor_dec", "−100 MHz"), &floor_lbl, ("live:cpuclk_floor_inc", "+100 MHz"), scale);
    let cap_lbl = format!("{cap} MHz");
    y = draw_live_slider_row(surf, text, hits, sliders, pal, x, y, w, ph, "live_cpuclk_cap", "Maximum clock cap", i64::from(cap), lo, hi, 1, &cap_lbl, "", scale);
    y = draw_nudge_row(surf, text, hits, at, view, x, y, ph, ("live:cpuclk_cap_dec", "−100 MHz"), &cap_lbl, ("live:cpuclk_cap_inc", "+100 MHz"), scale);
    if c.turbo_supported {
        y = draw_live_toggle_block(
            surf, text, hits, pal, x, y, w, ph,
            "live:cpuclk_turbo",
            "Turbo Boost",
            turbo,
            "Lets the cores run above their base clock when there is thermal headroom.",
            None,
            view.show_details,
            scale,
        );
    }
    if d.mode == CpuMode::Custom {
        if !c.available_governors.is_empty() {
            y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Governor", scale);
            let pills: Vec<(String, String, bool)> =
                c.available_governors.iter().map(|g| (format!("live:cpuclk_gov:{g}"), g.clone(), *g == gov)).collect();
            y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &pills, scale);
        }
        if !c.available_epp.is_empty() {
            y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Energy Performance Preference (EPP)", scale);
            let pills: Vec<(String, String, bool)> =
                c.available_epp.iter().map(|e| (format!("live:cpuclk_epp:{e}"), e.clone(), *e == epp)).collect();
            y = draw_live_pill_row(surf, text, hits, at, view, x, y, w, ph, &pills, scale);
        }
    } else {
        let g = if gov.is_empty() { "—" } else { &gov };
        let e = if epp.is_empty() { "not exposed" } else { &epp };
        y = draw_wrapped_dim(surf, text, x, y, w, ph, &format!("Governor {g} · EPP {e} (pick Custom to choose them yourself)."), 13.0, pal.dim, scale);
    }
    y = draw_live_toggle_block(
        surf, text, hits, pal, x, y, w, ph,
        "live:cpuclk_persist",
        "Apply at boot (AC power only — skips automatically on laptop battery)",
        d.persist,
        "",
        Some("Stored by the helper (io.github.nfuaos.Gpu1.SetCpuClockPolicy) as a boot step."),
        view.show_details,
        scale,
    );
    let can_write = cc.can_write() && !view.cpu_busy;
    y = draw_action_row(
        surf, text, hits, at, view, x, y, w, ph,
        &[
            ("live:cpuclk_apply", "Apply CPU Clocks", d.differs(c), can_write),
            ("live:cpuclk_reset", "Reset to Stock", false, can_write),
            ("live:cpuclk_refresh", "Refresh", false, !view.cpu_busy),
        ],
        scale,
    );
    if !cc.can_write() {
        y = draw_status_banner(
            surf, text, at, x, y, w, ph,
            "Read-only: the helper (io.github.nfuaos.Gpu1) does not offer CPU clock control yet. Live numbers come straight from sysfs.",
            at.warn,
            scale,
        );
    }
    if view.cpu_busy {
        y = draw_status_banner(surf, text, at, x, y, w, ph, "Applying CPU clocks… confirm the password prompt (Polkit) if one appears.", at.accent, scale);
    } else if let Some((ok, msg)) = view.cpu_result {
        y = draw_status_banner(surf, text, at, x, y, w, ph, msg, if *ok { at.ok } else { at.err }, scale);
    }
    y
}

/// Dispatch rendering for all live system-backed custom widgets.
#[allow(clippy::too_many_arguments)]
pub fn render_live_custom(
    surf: &mut ShmSurface,
    text: &mut TextEngine,
    hits: &mut Vec<HitRect>,
    sliders: &mut Vec<SliderTrack>,
    pal: &Palette,
    view: &RenderView<'_>,
    kind: CustomKind,
    x: i32,
    mut y: i32,
    w: i32,
    ph: i32,
    scale: f32,
) -> i32 {
    let s = |v: i32| sc(v, scale);
    let vis = |yy: i32, hh: i32| yy + hh > 0 && yy < ph;
    let at = AdvTheme::from_view(pal, view, scale);

    match kind {
        CustomKind::MouseControls => {
            let Some(m) = view.mouse_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Loading mouse and scroll settings…", scale);
            };
            let primary_lbl = if m.left_handed { "Right" } else { "Left" };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_mouse_primary",
                "Select your primary button",
                primary_lbl,
                "Switches the primary and secondary mouse buttons right away.",
                scale,
            );

            let spd_lbl = format!(
                "{} / 11  ({:+.1}, {})",
                m.notch,
                m.speed,
                if m.adaptive_profile { "Adaptive" } else { "Flat" }
            );
            y = draw_live_slider_row(
                surf, text, hits, sliders, pal, x, y, w, ph,
                "live_mouse_speed",
                "Cursor speed",
                m.notch,
                1,
                sys_backends::MOUSE_NOTCHES,
                1,
                &spd_lbl,
                "Adjusts how fast the mouse pointer moves across the screen.",
                scale,
            );

            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:mouse_middle_paste",
                "Middle-click paste",
                m.middle_paste,
                "Off: middle-click does not paste highlighted text into terminals or apps.",
                Some("Stored in: session XSETTINGS Gtk/EnablePrimaryPaste + ~/.config/gtk-3.0 and gtk-4.0 settings.ini"),
                view.show_details,
                scale,
            );

            // Scroll wheel section (nfua-scroll)
            let (ha, _, hlh) = text.line_metrics(18.0, scale, FontRole::UiRegular);
            y += s(8);
            if vis(y, hlh) {
                surf.draw_text(text, x, y + ha, x + w, "Scroll wheel (nfua-scroll)", 18.0, scale, FontRole::UiRegular, pal.text);
            }
            y += hlh + s(4);
            if !m.scroll_status.is_empty() {
                y = draw_wrapped_dim(surf, text, x, y, w, ph, &m.scroll_status, 13.0, pal.dim, scale);
            }

            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:scroll_enabled",
                "Enable custom wheel scroll scaling",
                m.scroll_enabled,
                "When on, nfua-scroll scales each mouse wheel notch by the line count below.",
                Some("Applied via: nfua-scroll --enable | --disable"),
                view.show_details,
                scale,
            );

            let lines_lbl = format!("{} lines", m.scroll_lines);
            y = draw_live_slider_row(
                surf, text, hits, sliders, pal, x, y, w, ph,
                "live_scroll_lines",
                "Choose how many lines to scroll each time",
                m.scroll_lines,
                1,
                10,
                1,
                &lines_lbl,
                "Applied immediately via nfua-scroll --set lines=N.",
                scale,
            );

            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:scroll_mod_once",
                "One step per notch while holding Ctrl / Alt / Shift",
                m.scroll_modifier_once,
                "Keeps Ctrl+wheel zoom and Shift+wheel stepping precise (1 notch = 1 step).",
                Some("Applied via: nfua-scroll --set modifier_once=true|false"),
                view.show_details,
                scale,
            );

            if !m.mouse_names.is_empty() {
                let rows = vec![("Detected pointer(s)", m.mouse_names.join(", "))];
                y = draw_kv_card(surf, text, &at, x, y + s(4), w, ph, &rows, scale);
            }
            y
        }

        CustomKind::UpdateAutoOptions => {
            let Some(ua) = view.update_auto else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading nfua-install --updates list --json…", scale);
            };
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:upd_auto_toggle",
                "Automatic updates",
                ua.enabled,
                "Managed by nfua-install --updates auto on|off. Waits during Game Mode, battery, or metered connections.",
                Some("Backed by: nfua-install --updates auto on|off"),
                view.show_details,
                scale,
            );

            let sched_lbl = if ua.schedule == "weekly" { "Once a week" } else { "Every day" };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_upd_schedule",
                "How often",
                sched_lbl,
                "",
                scale,
            );

            if ua.schedule == "weekly" {
                let days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
                let day_lbl = days.get(ua.day.clamp(0, 6) as usize).copied().unwrap_or("Monday");
                y = draw_live_combo_row(
                    surf, text, hits, pal, &at, view, x, y, w, ph,
                    "live_upd_day",
                    "Day (weekly)",
                    day_lbl,
                    "",
                    scale,
                );
            }

            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_upd_time",
                "Time",
                &ua.time,
                "Local time for scheduled checks (nfua-install --updates auto set time=HH:MM).",
                scale,
            );

            let what_lbl = if ua.what == "all" { "All updates" } else { "Security updates only" };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_upd_what",
                "What to include",
                what_lbl,
                "",
                scale,
            );

            let mode_lbl = if ua.mode == "install" { "Check and install" } else { "Check and tell me" };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_upd_mode",
                "Then",
                mode_lbl,
                "",
                scale,
            );

            // Advanced APT::Periodic & release upgrade status card
            let periodic = view
                .updates
                .map(|u| u.apt_periodic_summary.clone())
                .unwrap_or_else(|| "Reading…".into());
            let prompt = view
                .updates
                .map(|u| u.release_upgrade_prompt.clone())
                .unwrap_or_else(|| "never".into());
            let rows = vec![
                ("APT::Periodic switches", periodic),
                ("Release upgrade prompt", format!("{prompt} (manual only)")),
                (
                    "Auto-update timer",
                    if ua.installed { "Installed" } else { "Not installed (manual)" }.into(),
                ),
            ];
            draw_kv_card(surf, text, &at, x, y + s(4), w, ph, &rows, scale)
        }

        CustomKind::DisplayBrightness => {
            let Some(br) = view.brightness else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading display brightness…", scale);
            };
            if let Some(lvl) = br.level {
                let lbl = format!("{lvl}%");
                draw_live_slider_row(
                    surf, text, hits, sliders, pal, x, y, w, ph,
                    "live_disp_brightness",
                    "Change brightness",
                    lvl,
                    br.min_pct,
                    100,
                    5,
                    &lbl,
                    &br.label,
                    scale,
                )
            } else {
                // Still show a slider starting at 80% if brightness-toggle or nfua-osd exists, with clear note
                let rows = vec![("Monitor brightness", br.label.clone())];
                y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
                draw_live_slider_row(
                    surf, text, hits, sliders, pal, x, y, w, ph,
                    "live_disp_brightness",
                    "Set monitor brightness (DDC/CI)",
                    80,
                    0,
                    100,
                    5,
                    "DDC/CI",
                    "Sends brightness via brightness-toggle / nfua-osd when DDC/CI is available.",
                    scale,
                )
            }
        }

        CustomKind::DisplayVrrAndGpu => {
            let Some(info) = view.adv_display else {
                return y;
            };
            if info.vrr_supported {
                let vrr_det = if info.xorg_vrr_blocked {
                    "Stored in: X server state (blocked at startup by xorg.conf.d) · Applied by: gsync on | off"
                } else {
                    "Stored in: X server / display driver VRR state · Applied at once"
                };
                y = draw_live_toggle_block(
                    surf, text, hits, pal, x, y, w, ph,
                    "advdisp:toggle_vrr",
                    "Variable refresh rate (Adaptive-Sync / VRR)",
                    info.vrr_on,
                    "Match your monitor OSD setting. Tip: on uncomposited Linux with stable high FPS, keeping VRR Off (here and in your monitor OSD) usually feels just as smooth with the lowest possible input lag.",
                    Some(vrr_det),
                    view.show_details,
                    scale,
                );
            }

            y
        }

        CustomKind::GpuTuning => draw_gpu_tuning(surf, text, hits, sliders, pal, &at, view, x, y, w, ph, scale),
        CustomKind::PerfCpuClocks => draw_cpu_clocks(surf, text, hits, sliders, pal, &at, view, x, y, w, ph, scale),

        CustomKind::SoundControls => {
            let Some(snd) = view.sound_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading PipeWire / PulseAudio devices (pactl)…", scale);
            };
            if !snd.error.is_empty() {
                let rows = vec![("Audio server", snd.error.clone())];
                return draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            }

            // Output section
            let out_cur = snd.current_output();
            let out_title = out_cur.map(|d| d.title.as_str()).unwrap_or("No output devices found");
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_sound_out_dev",
                "Choose your output device",
                out_title,
                if !snd.server.is_empty() { &snd.server } else { "" },
                scale,
            );
            if let Some(od) = out_cur {
                let vlbl = if od.mute {
                    format!("{}% (Muted)", od.volume)
                } else {
                    format!("{}%", od.volume)
                };
                y = draw_live_slider_row(
                    surf, text, hits, sliders, pal, x, y, w, ph,
                    "live_sound_out_vol",
                    "Master volume",
                    od.volume,
                    0,
                    100,
                    2,
                    &vlbl,
                    "",
                    scale,
                );
                y = draw_live_toggle_block(
                    surf, text, hits, pal, x, y, w, ph,
                    "live:sound_out_mute",
                    "Mute output",
                    od.mute,
                    "Mutes the active default playback sink via pactl set-sink-mute.",
                    None,
                    false,
                    scale,
                );
            }

            // Input section
            let (ha, _, hlh) = text.line_metrics(18.0, scale, FontRole::UiRegular);
            y += s(8);
            if vis(y, hlh) {
                surf.draw_text(text, x, y + ha, x + w, "Input", 18.0, scale, FontRole::UiRegular, pal.text);
            }
            y += hlh + s(4);
            let in_cur = snd.current_input();
            let in_title = in_cur.map(|d| d.title.as_str()).unwrap_or("No input devices found");
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_sound_in_dev",
                "Choose your input device",
                in_title,
                "",
                scale,
            );
            if let Some(id) = in_cur {
                let vlbl = if id.mute {
                    format!("{}% (Muted)", id.volume)
                } else {
                    format!("{}%", id.volume)
                };
                y = draw_live_slider_row(
                    surf, text, hits, sliders, pal, x, y, w, ph,
                    "live_sound_in_vol",
                    "Input volume",
                    id.volume,
                    0,
                    100,
                    2,
                    &vlbl,
                    "",
                    scale,
                );
                y = draw_live_toggle_block(
                    surf, text, hits, pal, x, y, w, ph,
                    "live:sound_in_mute",
                    "Mute microphone",
                    id.mute,
                    "Mutes the active default recording source via pactl set-source-mute.",
                    None,
                    false,
                    scale,
                );
            }
            y
        }

        CustomKind::VisualEffectsLive => {
            let Some(vfx) = view.vfx_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Loading visual effects settings…", scale);
            };
            if vfx.own_wm {
                let rows = vec![
                    ("Window contents", "Always shown while moving and resizing (NFUA window manager)".into()),
                    ("Window compositing", if vfx.compositor_on { "On" } else { "Off (low latency)" }.into()),
                ];
                return draw_kv_card(surf, text, &at, x, y + s(4), w, ph, &rows, scale);
            }
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:vfx_drag",
                "Show window contents while dragging",
                vfx.show_drag,
                "Keep windows visible instead of showing an outline while moving them.",
                Some("Stored in: xfconf xfwm4 /general/box_move"),
                view.show_details,
                scale,
            );
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:vfx_resize",
                "Show window contents while resizing",
                vfx.show_resize,
                "Keep windows visible instead of showing an outline while resizing them.",
                Some("Stored in: xfconf xfwm4 /general/box_resize"),
                view.show_details,
                scale,
            );
            let rows = vec![(
                "Window compositing",
                if vfx.compositor_on { "On (press F12 to toggle)" } else { "Off (low-latency gaming mode; press F12 to toggle)" }.into(),
            )];
            draw_kv_card(surf, text, &at, x, y + s(4), w, ph, &rows, scale)
        }

        CustomKind::A11yKeyboardLive => {
            let Some(ak) = view.a11y_kb_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Loading keyboard accessibility settings…", scale);
            };
            let nfua = !ak.until_sign_out && !sys_backends::xfconf_in_use();
            let stored = |at: &'static str| {
                Some(if ak.until_sign_out {
                    "Set in the X server (XKB) until you sign out"
                } else if nfua {
                    "Stored in: ~/.config/nfua/session/config.json (a11y_…)"
                } else {
                    at
                })
            };
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:a11y_sticky",
                "Sticky Keys (press modifier keys one at a time)",
                ak.sticky_keys,
                "Press Shift, Ctrl, or Alt one key at a time instead of holding them together.",
                stored("Stored in: xfconf accessibility /StickyKeys"),
                view.show_details,
                scale,
            );
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:a11y_slow",
                "Slow Keys",
                ak.slow_keys,
                "Requires holding a key briefly before it registers to prevent accidental presses.",
                stored("Stored in: xfconf accessibility /SlowKeys"),
                view.show_details,
                scale,
            );
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:a11y_bounce",
                "Bounce Keys",
                ak.bounce_keys,
                "Ignores fast accidental duplicate key presses.",
                stored("Stored in: xfconf accessibility /BounceKeys"),
                view.show_details,
                scale,
            );
            draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:a11y_mouse",
                "Mouse Keys (move pointer with keypad)",
                ak.mouse_keys,
                "Lets the numeric keypad move the mouse cursor.",
                stored("Stored in: xfconf accessibility /MouseKeys"),
                view.show_details,
                scale,
            )
        }

        CustomKind::AutoPlayToggle => {
            let tb_path = crate::sysdata::taskbar_cfg_path();
            let cur = backends::read_dotted(&tb_path, "drives.autoplay")
                .and_then(|v| v.as_str().map(str::to_string))
                .unwrap_or_else(|| "ask".into());
            let is_on = cur != "nothing";
            draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:autoplay_toggle",
                "Use AutoPlay for all media and devices",
                is_on,
                "Off sets drives.autoplay to \"nothing\"; On restores \"ask\".",
                Some("Stored in: ~/.config/nfua/taskbar/config.json → drives.autoplay"),
                view.show_details,
                scale,
            )
        }

        CustomKind::BatteryLive => {
            let Some(bat) = view.battery_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading /sys/class/power_supply…", scale);
            };
            if !bat.present {
                let rows = vec![("Battery", "No system battery detected on this computer.".into())];
                return draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            }
            let rows = vec![
                ("Charge", bat.summary.clone()),
                ("Battery health", bat.health_text.clone()),
                ("Power draw", bat.watts_text.clone()),
            ];
            y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);

            if let Some(saver) = bat.saver_on {
                y = draw_live_toggle_block(
                    surf, text, hits, pal, x, y, w, ph,
                    "live:bat_saver",
                    "Battery saver",
                    saver,
                    "Lowers power consumption via power-profiles-daemon (powerprofilesctl set power-saver / balanced).",
                    Some("Applied via: powerprofilesctl set power-saver"),
                    view.show_details,
                    scale,
                );
            }
            if !bat.charge_limit_choices.is_empty() {
                let cur_s = bat
                    .charge_limit_current
                    .map(|p| {
                        if p == 100 {
                            "100% (no limit)".to_string()
                        } else if p == 80 {
                            "80% (recommended)".to_string()
                        } else {
                            format!("{p}%")
                        }
                    })
                    .unwrap_or_else(|| "Unknown".into());
                y = draw_live_combo_row(
                    surf, text, hits, pal, &at, view, x, y, w, ph,
                    "live_bat_charge_limit",
                    "Stop charging at (charge limit)",
                    &cur_s,
                    "Preserves long-term battery capacity via io.github.nfuaos.ChargeLimit1.",
                    scale,
                );
            }
            y
        }

        CustomKind::LaptopLive => {
            let Some(lt) = view.laptop_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Detecting laptop drivers (/sys/devices/platform, /sys/class/powercap)…", scale);
            };
            let model = [lt.vendor.as_str(), lt.product.as_str()]
                .iter()
                .filter(|t| !t.is_empty())
                .copied()
                .collect::<Vec<_>>()
                .join(" · ");
            let caps = lt.capabilities();
            let mut rows = vec![
                ("Model", if model.is_empty() { "Not reported".to_string() } else { model }),
                ("Detected controls", if caps.is_empty() { "None".to_string() } else { caps }),
            ];
            if !lt.is_laptop || !lt.has_controls() {
                rows.push(("Laptop", "This computer does not report laptop battery or vendor controls.".into()));
            }
            y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);

            if lt.fan.supported {
                y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Cooling & fan profile", scale);
                y = draw_wrapped_dim(surf, text, x, y, w, ph, &format!("Driver: {}", lt.fan.label), 13.0, pal.dim, scale);
                let items: Vec<(String, String, bool)> = lt
                    .fan
                    .choices
                    .iter()
                    .map(|c| (format!("live:laptop_fan:{}", c.id), c.label.clone(), c.id == lt.fan.current))
                    .collect();
                y = draw_live_pill_row(surf, text, hits, &at, view, x, y, w, ph, &items, scale);
            }

            let cpu = &lt.cpu_power;
            if cpu.supported {
                y = draw_live_subhead(surf, text, pal, x, y, w, ph, "CPU power limit (max performance)", scale);
                let max = cpu.max_watts.unwrap_or(28);
                let daemon = if !cpu.thermald_installed {
                    "not installed"
                } else if cpu.thermald_active {
                    "active"
                } else {
                    "paused"
                };
                let status = if cpu.unlocked {
                    format!("Unlocked to {max} W · Thermal daemon {daemon}")
                } else {
                    let now = cpu.pl1_watts.map_or("unknown".to_string(), |p| format!("{p} W"));
                    format!("Current limit: {now} · Rated TDP: {max} W · Thermal daemon: {daemon}")
                };
                y = draw_live_toggle_block(
                    surf, text, hits, pal, x, y, w, ph,
                    "live:laptop_cpu",
                    "Unlock manufacturer CPU power throttle (PL1)",
                    cpu.unlocked,
                    &status,
                    Some(if cpu.mmio_present {
                        "Applied via: /sys/class/powercap/intel-rapl-mmio:0 (+ intel-rapl:0, never lowered) and a boot unit"
                    } else {
                        "Applied via: /sys/class/powercap/intel-rapl:0 and a boot unit"
                    }),
                    view.show_details,
                    scale,
                );
                y = draw_wrapped_dim(
                    surf, text, x, y - s(4), w, ph,
                    "Pauses the conservative thermal daemon and raises the CPU wattage cap to the processor's rated TDP for higher sustained gaming performance. Fans run louder and the chassis gets warmer; hardware thermal protection (~100°C) stays active.",
                    12.5, pal.dim, scale,
                ) + s(4);
            }

            let cl = &lt.charge_limit;
            if cl.supported {
                y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Battery charge limit", scale);
                let now = match cl.percent {
                    Some(100) => "Charges to 100% (no limit)".to_string(),
                    Some(p) => format!("Stops charging at {p}%"),
                    None => "Current limit: unknown".to_string(),
                };
                y = draw_wrapped_dim(surf, text, x, y, w, ph, &now, 13.0, pal.dim, scale);
                let items: Vec<(String, String, bool)> = cl
                    .choices
                    .iter()
                    .map(|&p| {
                        let lbl = match (p, cl.kind.as_str()) {
                            (100, _) => "100% (full)".to_string(),
                            (60, "ideapad-acpi") => "~60% (conservation)".to_string(),
                            (80, _) => "80% (recommended)".to_string(),
                            _ => format!("{p}%"),
                        };
                        (format!("live:laptop_charge:{p}"), lbl, cl.percent == Some(p))
                    })
                    .collect();
                y = draw_live_pill_row(surf, text, hits, &at, view, x, y, w, ph, &items, scale);
                y = draw_wrapped_dim(
                    surf, text, x, y - s(4), w, ph,
                    "Keeping the battery below full most of the time slows its wear. Kept for every start.",
                    12.5, pal.dim, scale,
                ) + s(4);
            }

            let psr = &lt.intel_psr;
            if psr.supported {
                y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Display & graphics fixes", scale);
                y = draw_live_toggle_block(
                    surf, text, hits, pal, x, y, w, ph,
                    "live:laptop_psr",
                    "Fix Intel laptop screen & window freezing (disable Panel Self-Refresh)",
                    psr.disabled,
                    "Fixes visual freezes on Intel eDP laptop displays where windows stop updating until you move the mouse (writes i915.enable_psr=0).",
                    Some("Stored in: /etc/modprobe.d/99-nfua-intel-no-psr.conf (initramfs updated)"),
                    view.show_details,
                    scale,
                );
                if psr.needs_reboot {
                    let (a, _, lh) = text.line_metrics(13.5, scale, FontRole::UiBold);
                    if vis(y, lh) {
                        surf.draw_text(text, x, y + a, x + w, "Restart required to apply", 13.5, scale, FontRole::UiBold, pal.warn);
                    }
                    y += lh + s(8);
                }
            }

            if !lt.extras.is_empty() {
                y = draw_live_subhead(surf, text, pal, x, y, w, ph, "Hardware extras", scale);
                for e in &lt.extras {
                    y = draw_live_toggle_block(
                        surf, text, hits, pal, x, y, w, ph,
                        &format!("live:laptop_extra:{}", e.key),
                        &e.label,
                        e.enabled,
                        &e.description,
                        None,
                        view.show_details,
                        scale,
                    );
                }
            }
            y
        }

        CustomKind::PerfMitigations => {
            let Some(mit) = view.mitigations else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading CPU mitigations (nfua-sysprop / /proc/cmdline)…", scale);
            };
            let nxt_txt = if mit.pending_reboot {
                format!("{} (pending reboot)", mit.next_label)
            } else {
                mit.next_label.clone()
            };
            let mut rows = vec![
                ("Current boot", mit.current_label.clone()),
                ("Next boot", nxt_txt),
                (
                    "CPU vulnerabilities",
                    format!(
                        "{} total · {} mitigated · {} vulnerable · {} not affected",
                        mit.total_vulns, mit.mitigated, mit.vulnerable, mit.not_affected
                    ),
                ),
            ];
            if !mit.external_off.is_empty() {
                rows.push(("External GRUB override", mit.external_off.join(", ")));
            }
            y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);

            let want_on = view.mit_draft.unwrap_or(mit.next_boot);
            let rh = s(28);
            let (ra, _, rlh) = text.line_metrics(14.0, scale, FontRole::UiRegular);
            for (hid, lbl, sel) in [
                ("live:mit_pick_on", "On — Safe Default (recommended)", want_on),
                ("live:mit_pick_off", "Off — Max Performance (mitigations=off)", !want_on),
            ] {
                if vis(y, rh) {
                    draw_radio_circle(surf, x, y + (rh - s(18)) / 2, scale, sel, pal.accent, pal.groove);
                    surf.draw_text(text, x + s(26), y + (rh - rlh) / 2 + ra, x + w, lbl, 14.0, scale, FontRole::UiRegular, pal.text);
                    hits.push(HitRect { id: hid.into(), x, y, w: s(360).min(w), h: rh, cursor: CursorKind::Pointer });
                }
                y += rh + s(2);
            }
            y = draw_wrapped_dim(
                surf,
                text,
                x,
                y + s(4),
                w,
                ph,
                "Trade-off: Mitigations guard against speculative-execution leaks (Spectre/Meltdown/MDS). Changing writes GRUB config via nfua-sysprop and applies after reboot.",
                12.5,
                pal.dim,
                scale,
            );
            let bh = s(32);
            if vis(y + s(6), bh) {
                let changed = want_on != mit.next_boot;
                draw_styled_btn(
                    surf,
                    text,
                    hits,
                    &at,
                    "live:mit_apply",
                    "Apply change",
                    x,
                    y + s(6),
                    s(140),
                    bh,
                    changed,
                    mit.has_sysprop,
                    view.hover_id,
                    scale,
                );
            }
            y + bh + s(14)
        }

        CustomKind::PerfMemoryZram => {
            let Some(mz) = view.mem_zram else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading /proc/meminfo & /sys/block/zram*…", scale);
            };
            let zram_s = if mz.zram_devices.is_empty() {
                "No active ZRAM swap devices".into()
            } else {
                mz.zram_devices.join(" | ")
            };
            let rows = vec![
                (
                    "Physical RAM",
                    format!(
                        "{:.1} GB used / {:.1} GB total ({:.1} GB available)",
                        mz.ram_used_gb, mz.ram_total_gb, mz.ram_avail_gb
                    ),
                ),
                (
                    "Swap",
                    if mz.swap_total_gb > 0.01 {
                        format!("{:.2} GB used / {:.1} GB total", mz.swap_used_gb, mz.swap_total_gb)
                    } else {
                        "No swap active".into()
                    },
                ),
                ("ZRAM devices", zram_s),
                (
                    "Kernel VM tuning",
                    format!("vm.swappiness = {} · vm.page-cluster = {}", mz.swappiness, mz.page_cluster),
                ),
            ];
            draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
        }

        CustomKind::SigninAutologin => {
            let Some(acc) = view.accounts_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading automatic sign-in state (nfua-accounts)…", scale);
            };
            let on = acc.autologin_on_for_me();
            let who = acc
                .me
                .as_ref()
                .map(|m| m.username.as_str())
                .unwrap_or("current user");
            let desc = if on {
                format!("Enabled for {who} ({}). Takes effect on next startup.", acc.autologin_from)
            } else {
                format!("Off — LightDM asks for {who}'s password at startup.")
            };
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:signin_autologin",
                "Sign in automatically on startup",
                on,
                &desc,
                Some("Applied via: nfua-accounts --autologin on|off <user> --yes"),
                view.show_details,
                scale,
            );
            if !acc.autologin_blockers.is_empty() {
                y = draw_wrapped_dim(
                    surf,
                    text,
                    x,
                    y,
                    w,
                    ph,
                    &format!("Blocker in lightdm.conf.d: {}", acc.autologin_blockers.join(", ")),
                    12.5,
                    pal.warn,
                    scale,
                );
            }
            y
        }

        CustomKind::AccountsYourInfo => {
            let Some(acc) = view.accounts_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading account details (nfua-accounts)…", scale);
            };
            let rows = if let Some(ref me) = acc.me {
                vec![
                    ("Name", me.real_name.clone()),
                    ("Username", me.username.clone()),
                    ("Account type", format!("Local Account · {}", me.role)),
                    ("Account picture", if me.has_picture { "Custom picture set" } else { "Default avatar" }.into()),
                ]
            } else {
                vec![("Account", "Current user details unavailable".into())]
            };
            draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
        }

        CustomKind::AccountsOtherUsers => {
            let Some(acc) = view.accounts_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading local accounts (nfua-accounts)…", scale);
            };
            if acc.others.is_empty() {
                let rows = vec![("Other users", "No other local user accounts on this PC.".into())];
                draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
            } else {
                let rows: Vec<(&str, String)> = acc
                    .others
                    .iter()
                    .map(|u| {
                        (
                            u.username.as_str(),
                            format!("{} · {}", u.real_name, u.role),
                        )
                    })
                    .collect();
                draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
            }
        }

        CustomKind::DateTimeLive => {
            let Some(dt) = view.timelang_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading system clock & timezone (timedatectl)…", scale);
            };
            let rows = vec![
                ("Current date & time", dt.current_time.clone()),
                (
                    "Clock synchronisation",
                    if dt.ntp_synced {
                        "Synchronised (NTP active)".into()
                    } else if dt.ntp {
                        "NTP enabled (syncing)".into()
                    } else {
                        "Manual (NTP off)".into()
                    },
                ),
            ];
            y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);

            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:dt_ntp",
                "Set time automatically (NTP)",
                dt.ntp,
                "Keeps the system clock synced with network time servers via timedatectl set-ntp.",
                Some("Applied via: timedatectl set-ntp true|false"),
                view.show_details,
                scale,
            );

            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_dt_tz",
                "Time zone",
                &dt.timezone.replace('_', " "),
                "Applied to the whole system via timedatectl set-timezone (asks for your password).",
                scale,
            );

            let clock_lbl = match dt.clock_mode.as_str() {
                "24" => "24-hour",
                "12" => "12-hour (AM / PM)",
                _ => "Follow regional format",
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_dt_clock",
                "Shell clock format (12 / 24-hour)",
                clock_lbl,
                "Stored in ~/.config/nfua/shell/region.json → clock.",
                scale,
            );

            let wk_lbl = match dt.week_start.as_str() {
                "monday" => "Monday",
                "tuesday" => "Tuesday",
                "wednesday" => "Wednesday",
                "thursday" => "Thursday",
                "friday" => "Friday",
                "saturday" => "Saturday",
                "sunday" => "Sunday",
                _ => "Follow regional format",
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_dt_week",
                "First day of the week (shell-wide)",
                wk_lbl,
                "Stored in ~/.config/nfua/shell/region.json → week_start.",
                scale,
            );

            draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:dt_local_rtc",
                "Keep hardware clock in local time (dual-boot)",
                dt.local_rtc,
                "Useful when dual-booting with another OS that expects local time in the BIOS/RTC clock.",
                Some("Applied via: timedatectl set-local-rtc 1|0"),
                view.show_details,
                scale,
            )
        }

        CustomKind::RegionLive => {
            let Some(dt) = view.timelang_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading locale & regional formats…", scale);
            };
            let country_lbl = match dt.region_country.as_str() {
                "UA" => "Ukraine",
                "US" => "United States",
                "GB" => "United Kingdom",
                "DE" => "Germany",
                "PL" => "Poland",
                "CA" => "Canada",
                "FR" => "France",
                "JP" => "Japan",
                "system" => "Match system locale",
                other => other,
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_reg_country",
                "Country or region",
                country_lbl,
                "Stored in ~/.config/nfua/shell/region.json → country.",
                scale,
            );

            let locale_lbl = if dt.region_dates == "system" {
                format!("Follow system ({})", dt.system_lang)
            } else {
                dt.region_dates.clone()
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_reg_locale",
                "Regional format locale",
                &locale_lbl,
                "Populated dynamically from installed system locales (locale -a).",
                scale,
            );

            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_reg_date_fmt",
                "Date format",
                &dt.region_date_fmt,
                "",
                scale,
            );

            let clock_lbl = match dt.clock_mode.as_str() {
                "24" => "24-hour",
                "12" => "12-hour (AM / PM)",
                _ => "Follow regional format",
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_dt_clock",
                "Time format",
                clock_lbl,
                "",
                scale,
            );

            let wk_lbl = match dt.week_start.as_str() {
                "monday" => "Monday",
                "sunday" => "Sunday",
                "saturday" => "Saturday",
                _ => "Follow regional format",
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_dt_week",
                "First day of week",
                wk_lbl,
                "",
                scale,
            );

            let units_lbl = if dt.region_units == "imperial" {
                "Imperial (mi, °F, lb)"
            } else {
                "Metric (km, °C, kg)"
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_reg_units",
                "Measurement units",
                units_lbl,
                "",
                scale,
            );

            // Live formatted preview card
            let (preview_date, preview_time) = region_preview_now(&dt.region_date_fmt, &dt.clock_mode);
            let preview_num = if dt.region_dates.starts_with("uk_") || dt.region_dates.starts_with("de_") || dt.region_dates.starts_with("pl_") {
                "1 234 567,89"
            } else {
                "1,234,567.89"
            };
            let preview_units = if dt.region_units == "imperial" { "68 °F · 10.0 mi" } else { "20 °C · 16.1 km" };
            let preview_wk = match dt.week_start.as_str() {
                "monday" => "Monday",
                "sunday" => "Sunday",
                "saturday" => "Saturday",
                _ => {
                    if dt.region_country == "US" {
                        "Sunday"
                    } else {
                        "Monday"
                    }
                }
            };
            let rows = vec![
                ("Live date preview", format!("{preview_date}   (week starts {preview_wk})")),
                ("Live time preview", preview_time.into()),
                ("Numbers preview", preview_num.into()),
                ("Units preview", preview_units.into()),
            ];
            draw_kv_card(surf, text, &at, x, y + s(4), w, ph, &rows, scale)
        }

        CustomKind::LanguageLive => {
            let Some(dt) = view.timelang_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading system locales…", scale);
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_lang_display",
                "Display language",
                &dt.display_language,
                "Writes ~/.config/nfua/shell/region.json and updates system locale via localectl set-locale.",
                scale,
            );
            let locs = if dt.installed_locales.is_empty() {
                dt.system_lang.clone()
            } else {
                dt.installed_locales.join(" · ")
            };
            let rows = vec![
                ("Active system LANG", dt.system_lang.clone()),
                ("Installed locales", locs),
            ];
            draw_kv_card(surf, text, &at, x, y + s(4), w, ph, &rows, scale)
        }

        CustomKind::TypingLive => {
            let Some(dt) = view.timelang_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading keyboard layouts (setxkbmap -query)…", scale);
            };
            let rows = vec![
                ("Keyboard layouts", sys_backends::describe_xkb_layouts(&dt.xkb_layout, &dt.xkb_variant)),
                ("Switch layouts with", sys_backends::describe_layout_switch(&dt.xkb_layout, &dt.xkb_switch)),
                ("Caps Lock key", sys_backends::describe_caps_lock(&dt.xkb_options)),
            ];
            y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            let stored = format!("Read from: {}", dt.numlock_source.label());
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:typ_numlock",
                "NumLock at sign-in",
                dt.numlock_login,
                "Turns the number pad's NumLock on when you sign in.",
                Some(&stored),
                view.show_details,
                scale,
            );
            y
        }

        CustomKind::CursorLive => {
            let Some(cp) = view.cursor_pick else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading pointer themes…", scale);
            };
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_cursor_theme",
                "Cursor theme",
                &cp.theme_label(),
                "",
                scale,
            );
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_cursor_size",
                "Cursor size",
                &crate::mouseprops::cursor_size_label(cp.size),
                "Applied right away; apps started earlier pick it up when they restart.",
                scale,
            );
            y
        }

        CustomKind::KeyboardLayoutsLive => {
            let Some(dt) = view.timelang_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading active XKB layouts (setxkbmap -query)…", scale);
            };
            let pairs = sys_backends::active_layout_pairs(&dt.xkb_layout, &dt.xkb_variant);
            y = draw_layout_list(surf, text, hits, pal, &at, view, x, y, w, ph, &pairs, scale);
            let layout_lbl = sys_backends::layouts_label(&dt.xkb_layout);
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_xkb_layouts",
                "Quick presets",
                &layout_lbl,
                "Replaces the whole list with a ready-made set.",
                scale,
            );
            let sw_lbl = sys_backends::switch_label(&dt.xkb_switch);
            y = draw_live_combo_row(
                surf, text, hits, pal, &at, view, x, y, w, ph,
                "live_xkb_switch",
                "Switch input language shortcut",
                &sw_lbl,
                "Recommended: Ctrl + Shift on release never breaks Ctrl+Shift+<key> shortcuts of apps.",
                scale,
            );
            let rows = vec![
                ("Current XKB layout", dt.xkb_layout.clone()),
                (
                    "Variants",
                    if dt.xkb_variant.is_empty() { "Default".into() } else { dt.xkb_variant.clone() },
                ),
                (
                    "XKB options",
                    if dt.xkb_options.is_empty() { "None".into() } else { dt.xkb_options.clone() },
                ),
                (
                    "Keyboard model",
                    if dt.xkb_model.is_empty() { "pc105".into() } else { dt.xkb_model.clone() },
                ),
            ];
            draw_kv_card(surf, text, &at, x, y + s(4), w, ph, &rows, scale)
        }

        CustomKind::DefaultAppsLock => draw_live_toggle_block(
            surf, text, hits, pal, x, y, w, ph,
            "live:defapps_lock",
            "Lock Default Apps",
            crate::default_lock::is_locked(),
            "Installers and updates cannot change your default apps: your choices are put back. Changes you make on this page are kept.",
            Some("Stored in: ~/.config/nfua/settings/default-apps-lock.json"),
            view.show_details,
            scale,
        ),

        CustomKind::DefaultAppsLive => {
            let Some(rows) = view.default_apps else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading default applications (gio mime)…", scale);
            };
            for row in rows {
                let key = format!("live_defapp:{}", row.id);
                let desc = format!("Types: {}", row.mimes.join(", "));
                y = draw_live_combo_row(
                    surf,
                    text,
                    hits,
                    pal,
                    &at,
                    view,
                    x,
                    y,
                    w,
                    ph,
                    &key,
                    row.label,
                    &row.current_name,
                    &desc,
                    scale,
                );
            }
            y
        }

        CustomKind::NetworkStatusLive => {
            let Some(ns) = view.network_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading network adapters (nmcli / ip / sysfs)…", scale);
            };
            let tone_col = if ns.connected { at.ok } else { at.warn };
            let banner_bg = blend_rgb(tone_col, at.card_bg, if at.light { 0.12 } else { 0.16 });
            let banner_ink = theme::ensure_visible_on_bg(tone_col, banner_bg, 4.5);
            let bh = s(42);
            if vis(y, bh) {
                draw_styled_card(surf, &at, x, y, w, bh, banner_bg, blend_rgb(tone_col, at.border, 0.55));
                let (ba, _, blh) = text.line_metrics(14.0, scale, FontRole::UiBold);
                surf.draw_text(
                    text,
                    x + s(14),
                    y + (bh - blh) / 2 + ba,
                    x + w - s(14),
                    &ns.summary,
                    14.0,
                    scale,
                    FontRole::UiBold,
                    banner_ink,
                );
            }
            y += bh + s(10);

            if ns.adapters.is_empty() {
                let rows = vec![("Adapters", "No physical Ethernet or Wi-Fi adapters detected.".into())];
                return draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            }
            for a in &ns.adapters {
                let mut rows = vec![
                    ("Interface", format!("{} ({})", a.name, a.kind)),
                    (
                        "Status",
                        if a.speed.is_empty() {
                            a.state.clone()
                        } else {
                            format!("{} · {}", a.state, a.speed)
                        },
                    ),
                ];
                if !a.ipv4.is_empty() {
                    rows.push(("IPv4 address", a.ipv4.clone()));
                }
                if !a.gateway.is_empty() {
                    rows.push(("Default gateway", a.gateway.clone()));
                }
                if !a.dns.is_empty() {
                    rows.push(("DNS servers", a.dns.clone()));
                }
                if !a.mac.is_empty() {
                    rows.push(("MAC address", a.mac.clone()));
                }
                y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            }
            y
        }

        CustomKind::SteamShaderPrecache => {
            let Some(ss) = view.steam_shader else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Checking Steam config.vdf…", scale);
            };
            let rows = if !ss.installed {
                vec![("Steam Shader Pre-Caching", "Steam is not installed (config.vdf not found)".into())]
            } else {
                vec![
                    (
                        "Shader Pre-Caching",
                        if ss.enabled { "Enabled" } else { "Disabled" }.into(),
                    ),
                    (
                        "Steam status",
                        if ss.running {
                            "Running (close Steam before editing config.vdf)".into()
                        } else {
                            "Not running".into()
                        },
                    ),
                    ("Config file", ss.path.clone()),
                ]
            };
            draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
        }

        CustomKind::GameModeStatus => {
            let Some(gs) = view.gaming_status else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Querying nfua-gamemode --status…", scale);
            };
            let rows = vec![("Live status", gs.gamemode_summary.clone())];
            draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
        }

        CustomKind::SmoothGaming => {
            let Some(fp) = view.framepace else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Reading the monitor's refresh rate…", scale);
            };
            let pad = s(16);
            let title = "Smooth Gaming (Refresh - 3 FPS + VSync)";
            let desc = "Caps games just below the monitor's refresh rate: no tearing, low latency, even frame pacing. \
                        Uses ~/.config/framepace/config, which running games pick up within 250 ms, no restart needed.";
            let sw_w = s(44);
            let body_w = w - pad * 3 - sw_w;
            let (ta, _, tlh) = text.line_metrics(16.0, scale, FontRole::UiBold);
            let (da, _, dlh) = text.line_metrics(13.0, scale, FontRole::UiRegular);
            let (la, _, llh) = text.line_metrics(13.0, scale, FontRole::UiBold);
            let lines = wrap_lines(text, desc, body_w, 13.0, scale, FontRole::UiRegular, 5);
            let status = wrap_lines(text, &fp.status_line(), w - pad * 2, 13.0, scale, FontRole::UiBold, 3);
            let step = dlh + s(2);
            let card_h = pad * 2 + tlh + s(4) + lines.len() as i32 * step + s(8) + status.len() as i32 * (llh + s(2));
            if vis(y, card_h) {
                draw_styled_card(surf, &at, x, y, w, card_h, at.card_bg, if fp.on() { pal.accent } else { at.border });
                let tcol = theme::ensure_visible_on_bg(at.text, at.card_bg, 4.5);
                let dcol = theme::ensure_visible_on_bg(at.dim, at.card_bg, 3.5);
                let scol = if fp.on() { theme::ensure_visible_on_bg(pal.accent, at.card_bg, 4.5) } else { dcol };
                let (tx, mut ty) = (x + pad, y + pad);
                let el = text.elide_right(title, body_w, 16.0, scale, FontRole::UiBold);
                surf.draw_text(text, tx, ty + ta, tx + body_w, &el, 16.0, scale, FontRole::UiBold, tcol);
                draw_toggle_switch(
                    surf, x + w - pad - sw_w, y + pad, scale, fp.on(), fp.hz.is_some(), pal.accent, pal.text, pal.light,
                );
                ty += tlh + s(4);
                for ln in &lines {
                    surf.draw_text(text, tx, ty + da, tx + body_w, ln, 13.0, scale, FontRole::UiRegular, dcol);
                    ty += step;
                }
                ty += s(8);
                for ln in &status {
                    surf.draw_text(text, tx, ty + la, x + w - pad, ln, 13.0, scale, FontRole::UiBold, scol);
                    ty += llh + s(2);
                }
                hits.push(HitRect {
                    id: "live:smooth_gaming".into(),
                    x,
                    y,
                    w,
                    h: card_h,
                    cursor: CursorKind::Pointer,
                });
            }
            y + card_h + s(12)
        }

        CustomKind::PresetsStatus => {
            let Some(gs) = view.gaming_status else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Querying nfua-presets --status…", scale);
            };
            let rows = vec![("Preset Wheel", gs.presets_summary.clone())];
            draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
        }

        CustomKind::TouchpadLive => {
            let Some(tp) = view.touchpad_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Loading touchpad settings…", scale);
            };
            if !tp.present {
                let rows = vec![("Touchpad", "No touchpad device detected.".into())];
                return draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            }
            let rows = vec![("Device", tp.device_name.clone())];
            y = draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:tp_enabled",
                "Touchpad enabled",
                tp.enabled,
                "Enable or disable the built-in touchpad.",
                None,
                false,
                scale,
            );
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:tp_tap",
                "Tap with a single finger to single-click",
                tp.tap_to_click,
                "Tap the touchpad lightly instead of pressing down to click.",
                None,
                false,
                scale,
            );
            y = draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:tp_natural",
                "Natural scrolling",
                tp.natural_scroll,
                "Scroll content in the same direction as your fingers move.",
                None,
                false,
                scale,
            );
            draw_live_toggle_block(
                surf, text, hits, pal, x, y, w, ph,
                "live:tp_dwt",
                "Turn touchpad off while typing (palm rejection)",
                tp.disable_while_typing,
                "Ignore accidental touchpad brushes while typing.",
                None,
                false,
                scale,
            )
        }

        CustomKind::BluetoothLive => {
            let Some(bt) = view.bluetooth_state else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Scanning /sys/class/bluetooth & rfkill…", scale);
            };
            if bt.adapters.is_empty() {
                let rows = vec![("Bluetooth", "No Bluetooth adapter found in /sys/class/bluetooth.".into())];
                return draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale);
            }
            let rows: Vec<(&str, String)> = bt
                .adapters
                .iter()
                .map(|a| {
                    let st = match a.blocked.as_deref() {
                        Some("hard") => "Turned off by hardware switch (hard rfkill)",
                        Some("soft") => "Turned off (soft rfkill / airplane mode)",
                        _ => "Ready",
                    };
                    (a.hci.as_str(), st.to_string())
                })
                .collect();
            draw_kv_card(surf, text, &at, x, y, w, ph, &rows, scale)
        }

        CustomKind::UsbTopologyLive => crate::usb_topology::render_page(surf, text, hits, &at, view, x, y, w, ph, scale),

        CustomKind::NotifSenders => {
            let Some(ns) = view.notif_senders else {
                return draw_loading_card(surf, text, &at, x, y, w, ph, "Loading notification senders…", scale);
            };
            if ns.senders.is_empty() {
                let card_h = s(56);
                if vis(y, card_h) {
                    surf.fill_rect(x, y, w, card_h, pal.card);
                    surf.stroke_rect(x, y, w, card_h, 1, pal.popup_border);
                    let (a, _, lh) = text.line_metrics(13.5, scale, FontRole::UiRegular);
                    surf.draw_text(
                        text,
                        x + s(14),
                        y + (card_h - lh) / 2 + a,
                        x + w - s(14),
                        "Apps appear here once they send a notification.",
                        13.5,
                        scale,
                        FontRole::UiRegular,
                        pal.dim,
                    );
                }
                return y + card_h + s(12);
            }

            let row_h = s(44);
            let foot_h = s(30);
            let card_h = (ns.senders.len() as i32) * row_h + foot_h;
            if vis(y, card_h) {
                surf.fill_rect(x, y, w, card_h, pal.card);
                surf.stroke_rect(x, y, w, card_h, 1, pal.popup_border);
                let (la, _, llh) = text.line_metrics(14.0, scale, FontRole::UiRegular);
                let (fa, _, flh) = text.line_metrics(12.0, scale, FontRole::UiRegular);
                let bw_on = s(48);
                let bw_quiet = s(62);
                let bw_off = s(48);
                let seg_gap = s(4);
                let seg_total_w = bw_on + bw_quiet + bw_off + 2 * seg_gap;
                let btn_h = s(28);
                let seg_x0 = x + w - s(12) - seg_total_w;
                let name_max_w = (seg_x0 - (x + s(14)) - s(12)).max(s(80));

                for (idx, sender) in ns.senders.iter().enumerate() {
                    let ry = y + (idx as i32) * row_h;
                    if idx > 0 {
                        surf.fill_rect(x + s(12), ry, w - s(24), 1, pal.popup_border);
                    }
                    if !vis(ry, row_h) {
                        continue;
                    }
                    let el = text.elide_right(sender, name_max_w, 14.0, scale, FontRole::UiRegular);
                    surf.draw_text(
                        text,
                        x + s(14),
                        ry + (row_h - llh) / 2 + la,
                        x + s(14) + name_max_w,
                        &el,
                        14.0,
                        scale,
                        FontRole::UiRegular,
                        pal.text,
                    );

                    let cur_mode = sys_backends::notif_sender_mode(sender, &ns.quiet_apps, &ns.muted_apps);
                    let by = ry + (row_h - btn_h) / 2;
                    let segs = [
                        ("on", "On", bw_on, cur_mode == sys_backends::NotifSenderMode::On),
                        ("quiet", "Quiet", bw_quiet, cur_mode == sys_backends::NotifSenderMode::Quiet),
                        ("off", "Off", bw_off, cur_mode == sys_backends::NotifSenderMode::Off),
                    ];
                    let mut sx = seg_x0;
                    for (tag, lbl, bw, active) in segs {
                        let hid = format!("live:notif_sender:{idx}:{tag}");
                        draw_flat_btn(
                            surf,
                            text,
                            hits,
                            pal,
                            &hid,
                            lbl,
                            sx,
                            by,
                            bw,
                            btn_h,
                            active,
                            view.hover_id,
                            scale,
                        );
                        sx += bw + seg_gap;
                    }
                }

                // Subtle legend footer
                let fy = y + (ns.senders.len() as i32) * row_h;
                surf.fill_rect(x + s(12), fy, w - s(24), 1, pal.popup_border);
                if vis(fy, foot_h) {
                    let hint = "Quiet: no pop-ups, stays in Notification Center · Off: muted completely";
                    let el = text.elide_right(hint, w - s(28), 12.0, scale, FontRole::UiRegular);
                    surf.draw_text(
                        text,
                        x + s(14),
                        fy + (foot_h - flh) / 2 + fa,
                        x + w - s(14),
                        &el,
                        12.0,
                        scale,
                        FontRole::UiRegular,
                        pal.dim,
                    );
                }
            }
            y + card_h + s(12)
        }

        _ => y,
    }
}

/// Today's local date and time in the chosen regional formats (the "Live" preview rows).
fn region_preview_now(date_fmt: &str, clock_mode: &str) -> (String, String) {
    let now = unsafe { libc::time(std::ptr::null_mut()) };
    let mut tm: libc::tm = unsafe { std::mem::zeroed() };
    unsafe {
        libc::localtime_r(&now, &mut tm);
    }
    format_region_preview(
        date_fmt,
        clock_mode,
        (tm.tm_year + 1900, (tm.tm_mon + 1) as u32, tm.tm_mday as u32),
        (tm.tm_hour as u32, tm.tm_min as u32),
    )
}

/// Format a date and a time the way the Region page's preview shows them.
pub fn format_region_preview(
    date_fmt: &str,
    clock_mode: &str,
    (y, mo, d): (i32, u32, u32),
    (h, mi): (u32, u32),
) -> (String, String) {
    let date = match date_fmt {
        "YYYY-MM-DD" => format!("{y:04}-{mo:02}-{d:02}"),
        "MM/DD/YYYY" => format!("{mo:02}/{d:02}/{y:04}"),
        "DD/MM/YYYY" => format!("{d:02}/{mo:02}/{y:04}"),
        _ => format!("{d:02}.{mo:02}.{y:04}"),
    };
    let time = if clock_mode == "12" {
        let h12 = if h % 12 == 0 { 12 } else { h % 12 };
        format!("{h12}:{mi:02} {}", if h < 12 { "AM" } else { "PM" })
    } else {
        format!("{h:02}:{mi:02}")
    };
    (date, time)
}

#[cfg(test)]
mod tests {
    use super::format_region_preview;

    #[test]
    fn test_region_preview_uses_the_given_date_not_a_fixed_sample() {
        // Regression: the "Live date preview" always showed 02.12.2026 19:05.
        let day = (2027, 3, 9);
        assert_eq!(format_region_preview("DD.MM.YYYY", "24", day, (8, 4)), ("09.03.2027".into(), "08:04".into()));
        assert_eq!(format_region_preview("YYYY-MM-DD", "24", day, (23, 59)).0, "2027-03-09");
        assert_eq!(format_region_preview("MM/DD/YYYY", "24", day, (0, 0)).0, "03/09/2027");
        assert_eq!(format_region_preview("DD/MM/YYYY", "24", day, (0, 0)).0, "09/03/2027");
        assert_eq!(format_region_preview("", "12", day, (0, 5)).1, "12:05 AM");
        assert_eq!(format_region_preview("", "12", day, (12, 30)).1, "12:30 PM");
        assert_eq!(format_region_preview("", "12", day, (19, 5)).1, "7:05 PM");
    }
}
