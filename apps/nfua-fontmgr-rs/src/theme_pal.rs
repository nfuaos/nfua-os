//! Exact 1:1 color palette (`look.py`), crisp HiDPI vector glyphs, scrollbars, and font paper tiles.

use crate::fontface::FaceRenderer;
use nfua_common_rs::scrollbar::clamp_len;
use nfua_common_rs::shm_surface::ShmSurface;
use nfua_common_rs::theme::{self, ThemeMode};

pub type Rgb = (u8, u8, u8);

#[derive(Debug, Clone, Copy)]
pub struct Palette {
    pub light: bool,
    pub accent: Rgb,
    pub on_accent: Rgb,
    pub cp_bg: Rgb,
    pub cp_bar: Rgb,
    pub cp_bar_text: Rgb,
    pub cp_field: Rgb,
    pub cp_field_border: Rgb,
    pub cp_field_hover: Rgb,
    pub cp_heading: Rgb,
    pub cp_link: Rgb,
    pub cp_link_hover: Rgb,
    pub cp_dim: Rgb,
    pub cp_glyph: Rgb,
    pub cp_glyph_off: Rgb,
    pub pane_bg: Rgb,
    pub cmdbar: Rgb,
    pub cmdbar_line: Rgb,
    pub cmd_hover: Rgb,
    pub cmd_hover_border: Rgb,
    pub item_hover: Rgb,
    pub item_sel: Rgb,
    pub item_sel_border: Rgb,
    pub item_sel_inactive: Rgb,
    pub item_text: Rgb,
    pub item_text_hidden: Rgb,
    pub text_disabled: Rgb,
    pub details_bg: Rgb,
    pub details_label: Rgb,
    pub page: Rgb,
    pub page_edge: Rgb,
    pub page_shadow: Rgb,
    pub page_ink: Rgb,
    pub doc_bg: Rgb,
    pub doc_text: Rgb,
    pub doc_dim: Rgb,
    pub doc_rule: Rgb,
    pub note_bg: Rgb,
    pub note_text: Rgb,
    pub header_line: Rgb,
    pub btn_bg: Rgb,
    pub btn_border: Rgb,
    pub btn_hover_bg: Rgb,
    pub btn_hover_border: Rgb,
    pub btn_disabled_bg: Rgb,
    pub btn_disabled_border: Rgb,
    pub sb_track: Rgb,
    pub sb_thumb: Rgb,
    pub sb_thumb_hover: Rgb,
}

impl Palette {
    pub fn from_mode(mode: ThemeMode, accent_hex: &str) -> Self {
        let raw = theme::hex_to_rgb(accent_hex).unwrap_or((0, 120, 215));
        let pane = match mode {
            ThemeMode::Dark => (0x20, 0x20, 0x20),
            ThemeMode::Light => (0xff, 0xff, 0xff),
        };
        let accent = theme::ensure_visible_on_bg(raw, pane, 3.5);
        match mode {
            ThemeMode::Dark => Self {
                light: false,
                accent,
                on_accent: theme::contrast_ink(accent),
                cp_bg: (0x20, 0x20, 0x20),
                cp_bar: (0x19, 0x19, 0x19),
                cp_bar_text: (0xff, 0xff, 0xff),
                cp_field: (0x19, 0x19, 0x19),
                cp_field_border: (0x53, 0x53, 0x53),
                cp_field_hover: (0x7a, 0x7a, 0x7a),
                cp_heading: (0x8a, 0xb4, 0xff),
                cp_link: (0x4c, 0xc2, 0xff),
                cp_link_hover: (0x99, 0xdc, 0xff),
                cp_dim: (0xa6, 0xa6, 0xa6),
                cp_glyph: (0xff, 0xff, 0xff),
                cp_glyph_off: (0x6d, 0x6d, 0x6d),
                pane_bg: (0x20, 0x20, 0x20),
                cmdbar: (0x2b, 0x2b, 0x2b),
                cmdbar_line: (0x3c, 0x3c, 0x3c),
                cmd_hover: (0x41, 0x41, 0x41),
                cmd_hover_border: (0x5a, 0x5a, 0x5a),
                item_hover: (0x35, 0x35, 0x35),
                item_sel: (0x77, 0x77, 0x77),
                item_sel_border: (0x8c, 0x8c, 0x8c),
                item_sel_inactive: (0x4a, 0x4a, 0x4a),
                item_text: (0xff, 0xff, 0xff),
                item_text_hidden: (0x8a, 0x8a, 0x8a),
                text_disabled: (0x76, 0x76, 0x76),
                details_bg: (0x2b, 0x2b, 0x2b),
                details_label: (0xa6, 0xa6, 0xa6),
                page: (0xff, 0xff, 0xff),
                page_edge: (0x8c, 0x8c, 0x8c),
                page_shadow: (0x10, 0x10, 0x10),
                page_ink: (0x00, 0x00, 0x00),
                doc_bg: (0x19, 0x19, 0x19),
                doc_text: (0xff, 0xff, 0xff),
                doc_dim: (0xa6, 0xa6, 0xa6),
                doc_rule: (0x3c, 0x3c, 0x3c),
                note_bg: (0x2d, 0x3b, 0x4a),
                note_text: (0xff, 0xff, 0xff),
                header_line: (0x3c, 0x3c, 0x3c),
                btn_bg: (0x33, 0x33, 0x33),
                btn_border: (0x5e, 0x5e, 0x5e),
                btn_hover_bg: (0x42, 0x42, 0x42),
                btn_hover_border: (0x7a, 0x7a, 0x7a),
                btn_disabled_bg: (0x2d, 0x2d, 0x2d),
                btn_disabled_border: (0x45, 0x45, 0x45),
                sb_track: (0x24, 0x24, 0x24),
                sb_thumb: (0x5a, 0x5a, 0x5a),
                sb_thumb_hover: (0x7a, 0x7a, 0x7a),
            },
            ThemeMode::Light => Self {
                light: true,
                accent,
                on_accent: theme::contrast_ink(accent),
                cp_bg: (0xff, 0xff, 0xff),
                cp_bar: (0xff, 0xff, 0xff),
                cp_bar_text: (0x00, 0x00, 0x00),
                cp_field: (0xff, 0xff, 0xff),
                cp_field_border: (0xd9, 0xd9, 0xd9),
                cp_field_hover: (0x7e, 0xb4, 0xea),
                cp_heading: (0x1e, 0x43, 0xad),
                cp_link: (0x1e, 0x64, 0xc8),
                cp_link_hover: (0x33, 0x99, 0xff),
                cp_dim: (0x6d, 0x6d, 0x6d),
                cp_glyph: (0x00, 0x00, 0x00),
                cp_glyph_off: (0xb0, 0xb0, 0xb0),
                pane_bg: (0xff, 0xff, 0xff),
                cmdbar: (0xf5, 0xf6, 0xf7),
                cmdbar_line: (0xe3, 0xe3, 0xe3),
                cmd_hover: (0xe5, 0xf3, 0xff),
                cmd_hover_border: (0xcc, 0xe8, 0xff),
                item_hover: (0xe5, 0xf3, 0xff),
                item_sel: (0xcc, 0xe8, 0xff),
                item_sel_border: (0x99, 0xd1, 0xff),
                item_sel_inactive: (0xd9, 0xd9, 0xd9),
                item_text: (0x00, 0x00, 0x00),
                item_text_hidden: (0x8a, 0x8a, 0x8a),
                text_disabled: (0x8c, 0x8c, 0x8c),
                details_bg: (0xf0, 0xf0, 0xf0),
                details_label: (0x6d, 0x6d, 0x6d),
                page: (0xff, 0xff, 0xff),
                page_edge: (0xb4, 0xb4, 0xb4),
                page_shadow: (0xe0, 0xe0, 0xe0),
                page_ink: (0x00, 0x00, 0x00),
                doc_bg: (0xff, 0xff, 0xff),
                doc_text: (0x00, 0x00, 0x00),
                doc_dim: (0x55, 0x55, 0x55),
                doc_rule: (0xd9, 0xd9, 0xd9),
                note_bg: (0xff, 0xf4, 0xce),
                note_text: (0x00, 0x00, 0x00),
                header_line: (0xe5, 0xe5, 0xe5),
                btn_bg: (0xe1, 0xe1, 0xe1),
                btn_border: (0xad, 0xad, 0xad),
                btn_hover_bg: (0xe5, 0xf1, 0xfb),
                btn_hover_border: (0x00, 0x78, 0xd7),
                btn_disabled_bg: (0xe8, 0xe8, 0xe8),
                btn_disabled_border: (0xcc, 0xcc, 0xcc),
                sb_track: (0xf0, 0xf0, 0xf0),
                sb_thumb: (0xc2, 0xc2, 0xc2),
                sb_thumb_hover: (0x9e, 0x9e, 0x9e),
            },
        }
    }
}

pub fn smooth_describe(smooth: bool) -> &'static str {
    if smooth {
        "Shown with font smoothing on (smooth edges), as text looks on this PC."
    } else {
        "Shown with font smoothing off (hard pixels), as text looks on this PC."
    }
}

/// Simple integer rectangle in physical pixels.
#[derive(Debug, Clone, Copy, Default)]
pub struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl Rect {
    pub fn new(x: i32, y: i32, w: i32, h: i32) -> Self {
        Self { x, y, w, h }
    }

    pub fn contains(self, px: i32, py: i32) -> bool {
        px >= self.x && px < self.x + self.w && py >= self.y && py < self.y + self.h
    }
}

// ---------------------------------------------------------------------------
// Crisp HiDPI line / arc primitives for navigation & toolbar glyphs
// ---------------------------------------------------------------------------

fn draw_thick_line(
    surf: &mut ShmSurface,
    x0: f32,
    y0: f32,
    x1: f32,
    y1: f32,
    thickness: f32,
    col: Rgb,
) {
    let dx = x1 - x0;
    let dy = y1 - y0;
    let steps = dx.abs().max(dy.abs()).ceil().max(1.0) as i32;
    let t = thickness.round().max(1.0) as i32;
    let half = t / 2;
    for i in 0..=steps {
        let frac = i as f32 / steps as f32;
        let px = (x0 + dx * frac).round() as i32;
        let py = (y0 + dy * frac).round() as i32;
        surf.fill_rect(px - half, py - half, t, t, col);
    }
}

pub fn draw_glyph_back(surf: &mut ShmSurface, r: Rect, col: Rgb) {
    let s = r.w.min(r.h) as f32;
    let cx = r.x as f32 + r.w as f32 / 2.0;
    let cy = r.y as f32 + r.h as f32 / 2.0;
    let t = (s / 16.0).max(1.0);
    draw_thick_line(surf, cx + s * 0.34, cy, cx - s * 0.34, cy, t, col);
    draw_thick_line(surf, cx - s * 0.34, cy, cx - s * 0.04, cy - s * 0.30, t, col);
    draw_thick_line(surf, cx - s * 0.34, cy, cx - s * 0.04, cy + s * 0.30, t, col);
}

pub fn draw_glyph_forward(surf: &mut ShmSurface, r: Rect, col: Rgb) {
    let s = r.w.min(r.h) as f32;
    let cx = r.x as f32 + r.w as f32 / 2.0;
    let cy = r.y as f32 + r.h as f32 / 2.0;
    let t = (s / 16.0).max(1.0);
    draw_thick_line(surf, cx - s * 0.34, cy, cx + s * 0.34, cy, t, col);
    draw_thick_line(surf, cx + s * 0.34, cy, cx + s * 0.04, cy - s * 0.30, t, col);
    draw_thick_line(surf, cx + s * 0.34, cy, cx + s * 0.04, cy + s * 0.30, t, col);
}

pub fn draw_glyph_up(surf: &mut ShmSurface, r: Rect, col: Rgb) {
    let s = r.w.min(r.h) as f32;
    let cx = r.x as f32 + r.w as f32 / 2.0;
    let cy = r.y as f32 + r.h as f32 / 2.0;
    let t = (s / 16.0).max(1.0);
    draw_thick_line(surf, cx, cy - s * 0.34, cx, cy + s * 0.34, t, col);
    draw_thick_line(surf, cx, cy - s * 0.34, cx - s * 0.30, cy - s * 0.04, t, col);
    draw_thick_line(surf, cx, cy - s * 0.34, cx + s * 0.30, cy - s * 0.04, t, col);
}

pub fn draw_glyph_down(surf: &mut ShmSurface, r: Rect, col: Rgb) {
    let s = r.w.min(r.h) as f32;
    let cx = r.x as f32 + r.w as f32 / 2.0;
    let cy = r.y as f32 + r.h as f32 / 2.0;
    let t = (s / 16.0).max(1.0);
    draw_thick_line(
        surf,
        cx - s * 0.22,
        cy - s * 0.08,
        cx,
        cy + s * 0.14,
        t,
        col,
    );
    draw_thick_line(
        surf,
        cx,
        cy + s * 0.14,
        cx + s * 0.22,
        cy - s * 0.08,
        t,
        col,
    );
}

// ---------------------------------------------------------------------------
// Anti-aliased signed-distance shapes (smooth HiDPI vector glyphs)
// ---------------------------------------------------------------------------

/// Blend `col` over the BGRA pixel at `(x, y)` with coverage `a` in `0.0..=1.0`.
fn blend_px(buf: &mut [u8], bw: i32, bh: i32, x: i32, y: i32, col: Rgb, a: f32) {
    if x < 0 || y < 0 || x >= bw || y >= bh || a <= 0.0 {
        return;
    }
    let a = a.min(1.0);
    let off = ((y as usize) * (bw as usize) + x as usize) * 4;
    let mix = |dst: u8, src: u8| (src as f32 * a + dst as f32 * (1.0 - a)).round() as u8;
    buf[off] = mix(buf[off], col.2);
    buf[off + 1] = mix(buf[off + 1], col.1);
    buf[off + 2] = mix(buf[off + 2], col.0);
    buf[off + 3] = 255;
}

/// Distance from `p` to the segment `a`-`b`.
fn seg_dist(px: f32, py: f32, ax: f32, ay: f32, bx: f32, by: f32) -> f32 {
    let (vx, vy) = (bx - ax, by - ay);
    let len2 = vx * vx + vy * vy;
    let t = if len2 > 0.0 {
        (((px - ax) * vx + (py - ay) * vy) / len2).clamp(0.0, 1.0)
    } else {
        0.0
    };
    let (dx, dy) = (px - ax - vx * t, py - ay - vy * t);
    (dx * dx + dy * dy).sqrt()
}

/// Signed distance to a simple polygon (negative inside).
fn polygon_sdf(px: f32, py: f32, pts: &[(f32, f32)]) -> f32 {
    let mut d = f32::MAX;
    let mut inside = false;
    let n = pts.len();
    for i in 0..n {
        let (ax, ay) = pts[i];
        let (bx, by) = pts[(i + 1) % n];
        d = d.min(seg_dist(px, py, ax, ay, bx, by));
        if (ay > py) != (by > py) && px < ax + (bx - ax) * (py - ay) / (by - ay) {
            inside = !inside;
        }
    }
    if inside {
        -d
    } else {
        d
    }
}

/// Fill the zero-level set of `sdf` (pixel-centre sampled, 1 px analytic anti-aliasing)
/// inside the pixel box `(x0, y0)..(x1, y1)`.
fn fill_sdf(
    surf: &mut ShmSurface,
    x0: i32,
    y0: i32,
    x1: i32,
    y1: i32,
    col: Rgb,
    sdf: impl Fn(f32, f32) -> f32,
) {
    let bw = surf.width() as i32;
    let bh = surf.height() as i32;
    let buf = surf.pixels_mut();
    for y in y0.max(0)..y1.min(bh) {
        for x in x0.max(0)..x1.min(bw) {
            let d = sdf(x as f32 + 0.5, y as f32 + 0.5);
            let a = (0.5 - d).clamp(0.0, 1.0);
            if a > 0.0 {
                blend_px(buf, bw, bh, x, y, col, a);
            }
        }
    }
}

/// Clockwise "refresh" glyph: a smooth anti-aliased ~295 degree circular arc with a uniform
/// DPI-scaled stroke and a sharp triangular arrowhead pointing clockwise into the gap.
pub fn draw_glyph_refresh(surf: &mut ShmSurface, r: Rect, col: Rgb) {
    use std::f32::consts::TAU;
    let s = r.w.min(r.h) as f32;
    let cx = r.x as f32 + r.w as f32 / 2.0;
    let cy = r.y as f32 + r.h as f32 / 2.0;
    let rad = s * 0.30;
    let half_t = (s * 0.09).max(1.2) / 2.0;
    // Screen coords (y down): increasing angle = clockwise. The arc ends at 12 o'clock and the
    // ~65 degree gap opens towards the upper right, where the arrowhead points.
    let sweep = 295.0f32.to_radians();
    let a1 = (-90.0f32).to_radians();
    let a0 = a1 - sweep;
    let (sx, sy) = (cx + rad * a0.cos(), cy + rad * a0.sin());
    // Arrowhead at the arc end, pointing along the clockwise tangent.
    let (nx, ny) = (a1.cos(), a1.sin());
    let (tx, ty) = (-ny, nx);
    let (ex, ey) = (cx + rad * nx, cy + rad * ny);
    let head_len = s * 0.25;
    let head_half = s * 0.165;
    let back = s * 0.03;
    let tri = [
        (ex + tx * head_len, ey + ty * head_len),
        (ex - tx * back + nx * head_half, ey - ty * back + ny * head_half),
        (ex - tx * back - nx * head_half, ey - ty * back - ny * head_half),
    ];
    let arc_sdf = |px: f32, py: f32| -> f32 {
        let (dx, dy) = (px - cx, py - cy);
        let theta = dy.atan2(dx);
        let rel = (theta - a0).rem_euclid(TAU);
        if rel <= sweep {
            ((dx * dx + dy * dy).sqrt() - rad).abs() - half_t
        } else {
            // Round start cap (the end cap is hidden under the arrowhead).
            let (qx, qy) = (px - sx, py - sy);
            (qx * qx + qy * qy).sqrt() - half_t
        }
    };
    let ext = (rad + head_half.max(head_len) + 2.0).ceil() as i32;
    let (icx, icy) = (cx.floor() as i32, cy.floor() as i32);
    fill_sdf(
        surf,
        icx - ext,
        icy - ext,
        icx + ext + 1,
        icy + ext + 1,
        col,
        |px, py| arc_sdf(px, py).min(polygon_sdf(px, py, &tri)),
    );
}

// ---------------------------------------------------------------------------
// Row clip: keeps everything drawn between `save` and `restore` inside a band of rows
// ---------------------------------------------------------------------------

/// Snapshot of every pixel row outside `[top, bottom)`. Drawing done between [`RowClip::save`]
/// and [`RowClip::restore`] is thereby clipped to the band, so partially scrolled grid rows can
/// never bleed over the chrome above (address bar, header, command bar) or the pane below.
/// The buffers are reused between frames.
#[derive(Debug, Default)]
pub struct RowClip {
    top: usize,
    bottom: usize,
    width: u32,
    height: u32,
    above: Vec<u8>,
    below: Vec<u8>,
}

impl RowClip {
    pub fn save(&mut self, surf: &ShmSurface, top: i32, bottom: i32) {
        let h = surf.height() as usize;
        let stride = surf.width() as usize * 4;
        let top = top.clamp(0, h as i32) as usize;
        let bottom = bottom.clamp(top as i32, h as i32) as usize;
        let px = surf.pixels();
        self.top = top;
        self.bottom = bottom;
        self.width = surf.width();
        self.height = surf.height();
        self.above.clear();
        self.above.extend_from_slice(&px[..top * stride]);
        self.below.clear();
        self.below.extend_from_slice(&px[bottom * stride..h * stride]);
    }

    pub fn restore(&self, surf: &mut ShmSurface) {
        if surf.width() != self.width || surf.height() != self.height {
            return;
        }
        let stride = self.width as usize * 4;
        let h = self.height as usize;
        let px = surf.pixels_mut();
        px[..self.top * stride].copy_from_slice(&self.above);
        px[self.bottom * stride..h * stride].copy_from_slice(&self.below);
    }
}

pub fn draw_glyph_icons(surf: &mut ShmSurface, r: Rect, col: Rgb) {
    let s = r.w.min(r.h) as f32;
    let x0 = r.x as f32 + (r.w as f32 - s) / 2.0;
    let y0 = r.y as f32 + (r.h as f32 - s) / 2.0;
    let t = (s / 16.0).round().max(1.0) as i32;
    let sq = (s * 0.32).round().max(3.0) as i32;
    for i in 0..2 {
        for j in 0..2 {
            let bx = (x0 + s * 0.13 + i as f32 * s * 0.42).round() as i32;
            let by = (y0 + s * 0.13 + j as f32 * s * 0.42).round() as i32;
            surf.stroke_rect(bx, by, sq, sq, t, col);
        }
    }
}

pub fn draw_glyph_details(surf: &mut ShmSurface, r: Rect, col: Rgb) {
    let s = r.w.min(r.h) as f32;
    let x0 = r.x as f32 + (r.w as f32 - s) / 2.0;
    let y0 = r.y as f32 + (r.h as f32 - s) / 2.0;
    let t = (s / 16.0).round().max(1.0) as i32;
    for j in 0..4 {
        let y = (y0 + s * 0.20 + j as f32 * s * 0.20).round() as i32;
        let x1 = (x0 + s * 0.12).round() as i32;
        let w1 = (s * 0.10).round().max(t as f32) as i32;
        let x2 = (x0 + s * 0.30).round() as i32;
        let w2 = (s * 0.58).round().max(2.0) as i32;
        surf.fill_rect(x1, y, w1, t, col);
        surf.fill_rect(x2, y, w2, t, col);
    }
}

pub fn draw_sort_triangle(surf: &mut ShmSurface, cx: i32, cy: i32, asc: bool, scale: f32, col: Rgb) {
    let half = (3.0 * scale).round().max(2.0) as i32;
    for row in 0..=half {
        let w = if asc { row * 2 + 1 } else { (half - row) * 2 + 1 };
        let y = cy - half / 2 + row;
        surf.fill_rect(cx - w / 2, y, w, 1, col);
    }
}

// ---------------------------------------------------------------------------
// Paper-sheet Font Tile rendering (matches icons.py `draw_tile` 1:1)
// ---------------------------------------------------------------------------

#[allow(clippy::too_many_arguments)]
pub fn draw_font_tile(
    surf: &mut ShmSurface,
    faces: &mut FaceRenderer,
    pal: &Palette,
    rect: Rect,
    file: &str,
    index: i32,
    stacked: bool,
    hidden: bool,
    scale: f32,
    custom_preview: Option<&str>,
) {
    let sheet_w = (rect.w as f32).min(rect.h as f32 * 0.80);
    let sheet_h = sheet_w;
    let off = if stacked { (4.0 * scale).round() } else { 0.0 };
    let x0 = rect.x as f32 + rect.w as f32 / 2.0 - sheet_w / 2.0 - off;
    let y0 = rect.y as f32 + (rect.h as f32 - sheet_h) / 2.0 - off / 2.0;

    let alpha: u8 = if hidden { 115 } else { 255 };
    let border = scale.round().max(1.0) as i32;
    let sh_off = scale.round().max(1.0) as i32;

    let layers: &[i32] = if stacked { &[2, 1, 0] } else { &[0] };
    let mut front = rect;

    for &k in layers {
        let sx = (x0 + k as f32 * off).round() as i32;
        let sy = (y0 + k as f32 * off / 2.0).round() as i32;
        let sw = sheet_w.round().max(4.0) as i32;
        let sh = sheet_h.round().max(4.0) as i32;
        let cur = Rect::new(sx, sy, sw, sh);

        if alpha == 255 {
            surf.fill_rect(cur.x + sh_off, cur.y + sh_off, cur.w, cur.h, pal.page_shadow);
            surf.fill_rect(cur.x, cur.y, cur.w, cur.h, pal.page);
            surf.stroke_rect(cur.x, cur.y, cur.w, cur.h, border, pal.page_edge);
        } else {
            surf.blend_rect(
                cur.x + sh_off,
                cur.y + sh_off,
                cur.w,
                cur.h,
                pal.page_shadow,
                alpha,
            );
            surf.blend_rect(cur.x, cur.y, cur.w, cur.h, pal.page, alpha);
            // Blended border
            surf.blend_rect(cur.x, cur.y, cur.w, border, pal.page_edge, alpha);
            surf.blend_rect(
                cur.x,
                cur.y + cur.h - border,
                cur.w,
                border,
                pal.page_edge,
                alpha,
            );
            surf.blend_rect(cur.x, cur.y, border, cur.h, pal.page_edge, alpha);
            surf.blend_rect(
                cur.x + cur.w - border,
                cur.y,
                border,
                cur.h,
                pal.page_edge,
                alpha,
            );
        }
        if k == 0 {
            front = cur;
        }
    }

    let sample = match custom_preview.map(str::trim).filter(|s| !s.is_empty()) {
        Some(custom) => custom.chars().take(6).collect::<String>(),
        None => faces.sample_for(file, index, 3),
    };

    let base_size = (front.h as f32 * 0.42).max(6.0);
    let mut px_size = base_size.round().max(6.0) as u32;
    let tw = faces.measure_width(file, index, &sample, px_size);
    let max_tw = (front.w as f32 * 0.84).max(4.0);
    if tw as f32 > max_tw && tw > 0 {
        px_size = ((base_size * max_tw / tw as f32).floor().max(5.0)) as u32;
    }
    let final_w = faces.measure_width(file, index, &sample, px_size);
    let met = faces.metrics(file, index, px_size);
    let pad = (2.0 * scale).round().max(1.0) as i32;
    let inner_x0 = front.x + pad;
    let inner_x1 = front.x + front.w - pad;
    let inner_y0 = front.y + pad;
    let inner_y1 = front.y + front.h - pad;

    let origin_x = front.x + (front.w - final_w) / 2;
    let baseline_y = front.y + (front.h + met.ascent - met.descent) / 2;
    let bw = surf.width();
    let bh = surf.height();
    faces.draw_line_bgra(
        surf.pixels_mut(),
        bw,
        bh,
        file,
        index,
        origin_x,
        baseline_y,
        inner_x0,
        inner_x1,
        inner_y0,
        inner_y1,
        &sample,
        px_size,
        pal.page_ink,
        alpha,
    );
}

// ---------------------------------------------------------------------------
// Vertical scrollbar helper
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy)]
pub struct ScrollbarGeom {
    pub track: Rect,
    pub thumb: Rect,
    pub max_scroll: i32,
}

pub fn calc_scrollbar(
    viewport: Rect,
    content_h: i32,
    scroll_y: i32,
    scale: f32,
) -> Option<ScrollbarGeom> {
    if content_h <= viewport.h || viewport.h <= 0 {
        return None;
    }
    let sb_w = (17.0 * scale).round().max(10.0) as i32;
    let min_thumb = (24.0 * scale).round().max(16.0) as i32;
    let track = Rect::new(viewport.x + viewport.w - sb_w, viewport.y, sb_w, viewport.h);
    let max_scroll = (content_h - viewport.h).max(1);
    // `clamp_len`: a viewport shorter than the minimum thumb (tiny window) must not panic.
    let thumb_h = clamp_len(
        (viewport.h as f64 * viewport.h as f64 / content_h as f64).round() as i32,
        min_thumb,
        viewport.h,
    );
    let avail = (viewport.h - thumb_h).max(1);
    let ratio = (scroll_y.clamp(0, max_scroll) as f64) / (max_scroll as f64);
    let thumb_y = track.y + (ratio * avail as f64).round() as i32;
    let thumb = Rect::new(track.x + 2, thumb_y, (track.w - 4).max(4), thumb_h);
    Some(ScrollbarGeom {
        track,
        thumb,
        max_scroll,
    })
}

pub fn draw_scrollbar(surf: &mut ShmSurface, geom: ScrollbarGeom, pal: &Palette, hovered: bool) {
    surf.fill_rect(
        geom.track.x,
        geom.track.y,
        geom.track.w,
        geom.track.h,
        pal.sb_track,
    );
    let col = if hovered {
        pal.sb_thumb_hover
    } else {
        pal.sb_thumb
    };
    surf.fill_rect(
        geom.thumb.x,
        geom.thumb.y,
        geom.thumb.w,
        geom.thumb.h,
        col,
    );
}

#[cfg(test)]
mod contrast_tests {
    use super::*;

    /// Pitch-black, pure-white and mid-tone accents must never blend into the window.
    #[test]
    fn accent_stays_visible_and_readable() {
        for light in [false, true] {
            for acc in ["#000000", "#ffffff", "#202020", "#f0f0f0", "#ffff00", "#0078d7"] {
                let p = Palette::from_mode(if light { ThemeMode::Light } else { ThemeMode::Dark }, acc);
                let r = nfua_common_rs::theme::contrast_ratio_rgb(p.accent, p.pane_bg);
                assert!(r >= 3.5, "{acc} light={light}: {r:.2}");
                assert_eq!(p.on_accent, nfua_common_rs::theme::contrast_ink(p.accent), "{acc} light={light}");
            }
        }
    }

    /// A window squeezed shorter than the minimum scrollbar thumb used to panic in
    /// `clamp(min_thumb, viewport.h)`; every tiny viewport must now yield a sane thumb.
    #[test]
    fn scrollbar_never_panics_on_tiny_viewports() {
        for scale in [1.0_f32, 2.0, 3.0] {
            for h in 1..64 {
                let vp = Rect::new(0, 0, 40, h);
                let sb = calc_scrollbar(vp, 10_000, 5_000, scale).expect("content overflows");
                assert!(sb.thumb.h >= 1 && sb.thumb.h <= h.max(1), "h={h} scale={scale}");
                assert!(sb.max_scroll >= 1);
            }
        }
        assert!(calc_scrollbar(Rect::new(0, 0, 40, 0), 100, 0, 2.0).is_none());
        assert!(calc_scrollbar(Rect::new(0, 0, 40, -5), 100, 0, 2.0).is_none());
        assert!(calc_scrollbar(Rect::new(0, 0, 40, 100), 50, 0, 2.0).is_none());
    }
}

#[cfg(test)]
mod clip_and_glyph_tests {
    use super::*;
    use crate::fontdb;
    use nfua_common_rs::text::TextMode;

    fn px_at(s: &ShmSurface, x: i32, y: i32) -> [u8; 4] {
        let o = ((y as usize) * s.width() as usize + x as usize) * 4;
        let p = s.pixels();
        [p[o], p[o + 1], p[o + 2], p[o + 3]]
    }

    /// A scrolled grid (rows straddling both edges, stacked shadows, selection highlight,
    /// sample text) must leave 0 pixels modified above `grid_top` and below `grid_bottom`.
    #[test]
    fn scrolled_grid_never_paints_outside_viewport() {
        let pal = Palette::from_mode(ThemeMode::Light, "#0078d7");
        let mut faces = FaceRenderer::new(TextMode::HardPixel).expect("libfreetype available");
        let installed = fontdb::installed_faces();
        let face = installed.iter().find(|f| f.file.ends_with(".ttf"));
        let (file, index) = face
            .map(|f| (f.file.clone(), f.index))
            .unwrap_or_else(|| ("/nonexistent.ttf".to_string(), 0));
        for scale in [1.0f32, 1.25, 1.5, 2.0] {
            let (w, h) = (900, 700);
            let mut s = ShmSurface::new_offscreen(w, h);
            // Distinct chrome pattern everywhere so any stray write is detectable.
            for y in 0..h as i32 {
                s.fill_rect(0, y, w as i32, 1, ((y * 7 % 256) as u8, 0x40, (y % 256) as u8));
            }
            let before = s.pixels().to_vec();
            let grid_top = (120.0 * scale) as i32;
            let grid_bottom = (h as i32) - (90.0 * scale) as i32;
            let cell_w = (100.0 * scale).round() as i32;
            let cell_h = (117.0 * scale).round() as i32;
            let stride_y = cell_h + (4.0 * scale).round() as i32;
            let mut clip = RowClip::default();
            for scroll in [17, 63, (cell_h / 2), cell_h - 3] {
                s.pixels_mut().copy_from_slice(&before);
                clip.save(&s, grid_top, grid_bottom);
                let origin_y = grid_top + (6.0 * scale) as i32 - scroll;
                for row in 0..6 {
                    for col in 0..6 {
                        let cell = Rect::new(8 + col * (cell_w + 4), origin_y + row * stride_y, cell_w, cell_h);
                        s.fill_rect(cell.x, cell.y, cell.w, cell.h, pal.item_sel);
                        s.stroke_rect(cell.x, cell.y, cell.w, cell.h, 1, pal.item_sel_border);
                        let tile = Rect::new(cell.x, cell.y + (4.0 * scale) as i32, cell.w, (72.0 * scale) as i32);
                        draw_font_tile(&mut s, &mut faces, &pal, tile, &file, index, col % 2 == 0, row == 1, scale, None);
                    }
                }
                clip.restore(&mut s);
                let stride = w as usize * 4;
                let top = grid_top as usize * stride;
                let bot = grid_bottom as usize * stride;
                let after = s.pixels();
                let above_changed = after[..top].iter().zip(&before[..top]).filter(|(a, b)| a != b).count();
                let below_changed = after[bot..].iter().zip(&before[bot..]).filter(|(a, b)| a != b).count();
                assert_eq!(above_changed, 0, "scale {scale} scroll {scroll}: bytes changed above grid_top");
                assert_eq!(below_changed, 0, "scale {scale} scroll {scroll}: bytes changed below grid_bottom");
                let inside_changed = after[top..bot].iter().zip(&before[top..bot]).any(|(a, b)| a != b);
                assert!(inside_changed, "scale {scale}: the grid itself must still be drawn");
            }
        }
    }

    /// The refresh glyph is a smooth anti-aliased arc + arrowhead: partial-coverage edge
    /// pixels exist, the stroke scales with DPI, and the gap at the top stays open.
    #[test]
    fn refresh_glyph_is_antialiased_and_scales() {
        let mut inked = Vec::new();
        for scale in [1.0f32, 1.25, 1.5, 2.0] {
            let sz = (16.0 * scale).round() as i32;
            let mut s = ShmSurface::new_offscreen(sz as u32 + 20, sz as u32 + 20);
            s.clear((255, 255, 255));
            draw_glyph_refresh(&mut s, Rect::new(10, 10, sz, sz), (0, 0, 0));
            let (mut full, mut partial, mut ink) = (0, 0, 0.0f32);
            for y in 0..s.height() as i32 {
                for x in 0..s.width() as i32 {
                    let v = px_at(&s, x, y)[0];
                    if v == 0 {
                        full += 1;
                    } else if v < 255 {
                        partial += 1;
                    }
                    ink += (255 - v) as f32 / 255.0;
                }
            }
            assert!(full > 0, "scale {scale}: solid stroke pixels");
            assert!(partial > 0, "scale {scale}: anti-aliased edge pixels");
            // The gap at about 1 o'clock (between the arrow tip and the arc start)
            // must stay background.
            let c = 10.0 + sz as f32 / 2.0;
            let rad = sz as f32 * 0.30;
            let a = (-55.0f32).to_radians();
            let gx = (c + rad * a.cos()) as i32;
            let gy = (c + rad * a.sin()) as i32;
            assert!(px_at(&s, gx, gy)[0] > 200, "scale {scale}: gap must stay open");
            // The opposite side of the ring is solidly inked.
            let by = (c + rad) as i32;
            assert!(px_at(&s, c as i32, by)[0] < 128, "scale {scale}: ring bottom inked");
            inked.push(ink);
        }
        // Ink grows monotonically with DPI (uniform stroke scaled cleanly).
        assert!(inked.windows(2).all(|w| w[1] > w[0]), "{inked:?}");
        assert!(inked[3] > inked[0] * 3.0, "{inked:?}");
    }
}
