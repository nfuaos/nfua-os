//! Wave 6 native-4K procedural live wallpapers:
//! - `cozy-embers`: espresso-to-hearth gradient, glowing embers, pinpoint sparks, soft bokeh orbs,
//!   and gentle bottom hearth shimmer (cursor-reactive swirl when pointer is active).
//! - `synthwave-grid`: sliced retro sunset sun, pinpoint 4K starfield, and razor-sharp perspective
//!   neon grid receding to `y = 0.62 * h`.
//! - `bioluminescent`: deep abyssal indigo-teal ocean, softly undulating diagonal sunlit caustic
//!   rays, and luminous drifting plankton with delicate wakes (cursor-reactive swirl).
//! - `digital-rain`: ultra-crisp native-4K cascading columns of procedural geometric cipher glyphs
//!   with dazzling white-hot heads and exponential tails.
//! - `constellation`: cursor-reactive neon constellation nodes, distance-faded threads, subtle
//!   cursor halo, and trailing expanding neon light ripple rings.
//!
//! All five scenes use zero-DC-bias 4x4 ordered Bayer dithering, cached backdrops, multi-threaded
//! rendering on [`live_pool`], full [`LiveColor`] / 360-degree `HueShift` support, and
//! bit-exact incremental dirty regions.

use super::palette::{self, Rgb};
use super::sky_catalog::{spectral_colors, SKY_CONSTELLATIONS};
use super::{live_pool, lock, split_rows, with_row_px, DirtyRect, LiveColor, LiveDirty};
use std::f32::consts::TAU;
use std::sync::OnceLock;

// ---------------------------------------------------------------------------
// Shared maths, 4x4 zero-DC-bias Bayer dithering, colour themes & tile binner
// ---------------------------------------------------------------------------

/// 4x4 ordered Bayer matrix in 32nds of an LSB (`[-15, +15]`, zero DC bias).
const BAYER4_32: [[i32; 4]; 4] = [
    [-15, 1, -11, 5],
    [9, -7, 13, -3],
    [-9, 7, -13, 3],
    [15, -1, 11, -5],
];

/// 4x4 ordered Bayer matrix in Q8 (`[-120, +120]`, zero DC bias).
const BAYER4_Q8: [[i32; 4]; 4] = [
    [-120, 8, -88, 40],
    [72, -56, 104, -24],
    [-72, 56, -104, 24],
    [120, -8, 88, -40],
];

#[inline(always)]
fn bayer_f32(x: usize, y: usize) -> f32 {
    BAYER4_32[y & 3][x & 3] as f32 * (1.0 / 32.0)
}

#[inline(always)]
fn bayer_q8(x: usize, y: usize) -> i32 {
    BAYER4_Q8[y & 3][x & 3]
}

#[inline(always)]
fn quantize_dither(v: f32, d: f32) -> u8 {
    (v + d + 0.5).clamp(0.0, 255.0) as u8
}

#[cfg(test)]
#[inline(always)]
fn dither_q8_u8(val_q8: i32, x: usize, y: usize) -> u32 {
    ((val_q8 + bayer_q8(x, y) + 128) >> 8).clamp(0, 255) as u32
}

#[inline(always)]
fn pack_dithered_q8(r: i32, g: i32, b: i32, x: usize, y: usize) -> u32 {
    let d = bayer_q8(x, y) + 128;
    let c = |v: i32| ((v + d) >> 8).clamp(0, 255) as u32;
    0xFF00_0000 | (c(r) << 16) | (c(g) << 8) | c(b)
}

#[inline(always)]
fn hash32(mut x: u32) -> u32 {
    x ^= x >> 16;
    x = x.wrapping_mul(0x7feb_352d);
    x ^= x >> 15;
    x = x.wrapping_mul(0x846c_a68b);
    x ^ (x >> 16)
}

#[inline(always)]
fn rnd(i: u32, salt: u32) -> f32 {
    (hash32(i.wrapping_mul(0x9e37_79b9) ^ hash32(salt.wrapping_add(0x632b_e5ab))) >> 8) as f32
        / (1u32 << 24) as f32
}

#[inline(always)]
fn smoothstep(e0: f32, e1: f32, x: f32) -> f32 {
    let t = ((x - e0) / (e1 - e0)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

#[inline(always)]
fn mix(a: Rgb, b: Rgb, t: f32) -> Rgb {
    palette::mix(a, b, t)
}

#[inline(always)]
fn hex(c: u32) -> Rgb {
    [((c >> 16) & 255) as f32, ((c >> 8) & 255) as f32, (c & 255) as f32]
}

#[inline(always)]
fn luma(c: Rgb) -> f32 {
    0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
}

fn with_luma(c: Rgb, target_l: f32) -> Rgb {
    let cl = luma(c);
    if cl < 1.0 {
        c
    } else {
        palette::scale(c, target_l / cl).map(|v| v.clamp(0.0, 255.0))
    }
}

#[inline(always)]
fn screen(d: Rgb, c: Rgb) -> Rgb {
    [
        d[0] + (255.0 - d[0]) * (c[0] * (1.0 / 255.0)).min(1.0),
        d[1] + (255.0 - d[1]) * (c[1] * (1.0 / 255.0)).min(1.0),
        d[2] + (255.0 - d[2]) * (c[2] * (1.0 / 255.0)).min(1.0),
    ]
}

fn gradient(stops: &[(f32, Rgb)], t: f32) -> Rgb {
    let t = t.clamp(0.0, 1.0);
    for pair in stops.windows(2) {
        let (a, b) = (pair[0], pair[1]);
        if t <= b.0 {
            return mix(a.1, b.1, smoothstep(a.0, b.0, t));
        }
    }
    stops.last().map(|s| s.1).unwrap_or([0.0; 3])
}

/// Fast tabulated `exp(-x)` for `x >= 0`.
#[inline(always)]
fn exp_neg(x: f32) -> f32 {
    const N: usize = 2048;
    const MAX: f32 = 12.0;
    static LUT: OnceLock<Vec<f32>> = OnceLock::new();
    let lut = LUT.get_or_init(|| (0..=N).map(|i| (-(i as f32) * MAX / N as f32).exp()).collect());
    if x >= MAX {
        return 0.0;
    }
    let f = x.max(0.0) * (N as f32 / MAX);
    let i = f as usize;
    let t = f - i as f32;
    lut[i] + (lut[i + 1] - lut[i]) * t
}

/// Fast value noise in `[0, 1]` for subtle atmospheric variations.
fn noise1(x: f64, salt: u32) -> f32 {
    let xi = x.floor();
    let t = (x - xi) as f32;
    let k = xi as i64 as u32;
    let (a, b) = (rnd(k, salt), rnd(k.wrapping_add(1), salt));
    let f = t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
    a + (b - a) * f
}

/// Complex-rotation oscillator (avoids per-step trig calls).
struct SinWalk {
    s: f64,
    c: f64,
    ds: f64,
    dc: f64,
}

impl SinWalk {
    fn new(a0: f64, da: f64) -> Self {
        let (s, c) = a0.sin_cos();
        let (ds, dc) = da.sin_cos();
        Self { s, c, ds, dc }
    }

    #[inline(always)]
    fn next(&mut self) -> f64 {
        let v = self.s;
        (self.s, self.c) = (self.s * self.dc + self.c * self.ds, self.c * self.dc - self.s * self.ds);
        v
    }
}

const HUE_STEP_DEG: f32 = 10.0;

fn hue_step(color: LiveColor, phase: f32) -> i32 {
    if color == LiveColor::HueShift {
        (palette::hue_shift_deg(phase) / HUE_STEP_DEG) as i32
    } else {
        0
    }
}

fn step_hue(color: LiveColor, step: i32) -> Option<[[f32; 3]; 3]> {
    (color == LiveColor::HueShift).then(|| palette::hue_matrix(-(step as f32) * HUE_STEP_DEG))
}

fn sprite_hue(color: LiveColor, phase: f32) -> Option<[[f32; 3]; 3]> {
    (color == LiveColor::HueShift).then(|| palette::hue_matrix(-palette::hue_shift_deg(phase)))
}

fn hue_rot(c: Rgb, m: &Option<[[f32; 3]; 3]>) -> Rgb {
    match m {
        Some(m) => palette::apply(m, c),
        None => c,
    }
}

fn theme_tones(color: LiveColor, accent: [u8; 3]) -> Option<palette::Tones> {
    match color {
        LiveColor::Default | LiveColor::HueShift => None,
        c => palette::tones(c, accent, 0.0),
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct PointerState {
    x: f32,
    y: f32,
    active: bool,
}

impl Default for PointerState {
    fn default() -> Self {
        Self { x: 0.5, y: 0.5, active: false }
    }
}

impl PointerState {
    fn set(&mut self, x: f32, y: f32, active: bool) {
        self.x = if x.is_finite() { x.clamp(0.0, 1.0) } else { 0.5 };
        self.y = if y.is_finite() { y.clamp(0.0, 1.0) } else { 0.5 };
        self.active = active;
    }
}

/// Gentle radial + tangential curl deflection around the active cursor.
#[inline]
#[allow(clippy::too_many_arguments)]
fn cursor_swirl(
    x: f32,
    y: f32,
    px: f32,
    py: f32,
    radius: f32,
    push_amp: f32,
    swirl_amp: f32,
    phase: f32,
    seed: f32,
) -> (f32, f32, f32) {
    let dx = x - px;
    let dy = y - py;
    let d2 = dx * dx + dy * dy;
    let r2 = radius * radius;
    if d2 >= r2 || d2 < 1e-4 {
        return (x, y, 0.0);
    }
    let d = d2.sqrt();
    let t = 1.0 - d / radius;
    let falloff = t * t * (3.0 - 2.0 * t);
    let inv_d = 1.0 / d;
    let (nx, ny) = (dx * inv_d, dy * inv_d);
    let sign = if (seed * 17.3).sin() >= 0.0 { 1.0 } else { -1.0 };
    let (tx, ty) = (-ny * sign, nx * sign);
    let osc = 0.65 + 0.35 * (phase * 1.4 + seed * TAU).sin();
    (
        x + nx * push_amp * falloff + tx * swirl_amp * falloff * osc,
        y + ny * push_amp * falloff + ty * swirl_amp * falloff * osc,
        falloff,
    )
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct BackdropKey {
    w: u32,
    h: u32,
    color: LiveColor,
    accent: [u8; 3],
    hue_step: i32,
}

#[inline(always)]
fn load_px(p: &[u8]) -> Rgb {
    [f32::from(p[2]), f32::from(p[1]), f32::from(p[0])]
}

#[inline(always)]
fn store_px(p: &mut [u8], c: Rgb, x: i32, y: i32) {
    let d = -bayer_f32(x as usize, y as usize);
    p[2] = quantize_dither(c[0], d);
    p[1] = quantize_dither(c[1], d);
    p[0] = quantize_dither(c[2], d);
}

#[inline(always)]
fn px_at(chunk: &mut [u8], stride: usize, y_base: i32, x: i32, y: i32) -> &mut [u8] {
    let o = (y - y_base) as usize * stride + x as usize * 4;
    &mut chunk[o..o + 3]
}

// ---------------------------------------------------------------------------
// Fast 64x64 tile-binned sprite compositing (O(tiles), zero merge_rects bloat)
// ---------------------------------------------------------------------------

const TILE: usize = 64;
const POOL_MIN_PX: i64 = 48_000;

#[derive(Clone, Copy)]
enum TileSprite {
    /// Radial soft Gaussian glow (with optional 4-point glint flare).
    Glow {
        cx: f32,
        cy: f32,
        r: f32,
        color: Rgb,
        alpha: f32,
        flare: f32,
        spike: f32,
    },
    /// Soft lens bokeh disc with rim lift and outer Gaussian bloom.
    Bokeh {
        cx: f32,
        cy: f32,
        r: f32,
        color: Rgb,
        alpha: f32,
    },
    /// Anti-aliased tapered glowing line segment.
    Line {
        ax: f32,
        ay: f32,
        bx: f32,
        by: f32,
        hw0: f32,
        hw1: f32,
        c0: Rgb,
        c1: Rgb,
        a0: f32,
        a1: f32,
        soft: bool,
    },
    /// Anti-aliased expanding neon ring.
    Ring {
        cx: f32,
        cy: f32,
        r: f32,
        hw: f32,
        color: Rgb,
        alpha: f32,
    },
}

impl TileSprite {
    fn aabb(&self, w: u32, h: u32) -> Option<DirtyRect> {
        let (x0, y0, x1, y1) = match *self {
            TileSprite::Glow { cx, cy, r, flare, .. } => {
                let e = (r * 2.35).max(flare) + 1.5;
                (cx - e, cy - e, cx + e, cy + e)
            }
            TileSprite::Bokeh { cx, cy, r, .. } => {
                let e = r * 1.42 + 1.5;
                (cx - e, cy - e, cx + e, cy + e)
            }
            TileSprite::Line { ax, ay, bx, by, hw0, hw1, soft, .. } => {
                let hw = hw0.max(hw1);
                let pad = if soft { hw * 2.6 + 1.5 } else { hw + 1.8 };
                (ax.min(bx) - pad, ay.min(by) - pad, ax.max(bx) + pad, ay.max(by) + pad)
            }
            TileSprite::Ring { cx, cy, r, hw, .. } => {
                let e = r + hw + 2.5;
                (cx - e, cy - e, cx + e, cy + e)
            }
        };
        let rect = DirtyRect {
            x0: (x0.floor() as i32).clamp(0, w as i32),
            y0: (y0.floor() as i32).clamp(0, h as i32),
            x1: (x1.ceil() as i32 + 1).clamp(0, w as i32),
            y1: (y1.ceil() as i32 + 1).clamp(0, h as i32),
        };
        (!rect.is_empty()).then_some(rect)
    }

    #[inline]
    fn touches_tile(&self, tx0: i32, ty0: i32, tx1: i32, ty1: i32) -> bool {
        match *self {
            TileSprite::Line { ax, ay, bx, by, hw0, hw1, soft, .. } => {
                let hw = hw0.max(hw1);
                let pad = if soft { hw * 2.6 + 1.5 } else { hw + 1.8 };
                let cx = 0.5 * (tx0 + tx1) as f32;
                let cy = 0.5 * (ty0 + ty1) as f32;
                let hx = 0.5 * (tx1 - tx0) as f32 + pad;
                let hy = 0.5 * (ty1 - ty0) as f32 + pad;
                let (dx, dy) = (bx - ax, by - ay);
                let len2 = (dx * dx + dy * dy).max(1e-6);
                let t = (((cx - ax) * dx + (cy - ay) * dy) / len2).clamp(0.0, 1.0);
                let sx = ax + dx * t;
                let sy = ay + dy * t;
                (cx - sx).abs() <= hx && (cy - sy).abs() <= hy
            }
            TileSprite::Ring { cx, cy, r, hw, .. } => {
                let pad = hw + 2.5;
                let nx = cx.clamp(tx0 as f32, tx1 as f32);
                let ny = cy.clamp(ty0 as f32, ty1 as f32);
                let dmin = ((cx - nx).powi(2) + (cy - ny).powi(2)).sqrt();
                let fx = if (cx - tx0 as f32).abs() > (cx - tx1 as f32).abs() { tx0 as f32 } else { tx1 as f32 };
                let fy = if (cy - ty0 as f32).abs() > (cy - ty1 as f32).abs() { ty0 as f32 } else { ty1 as f32 };
                let dmax = ((cx - fx).powi(2) + (cy - fy).powi(2)).sqrt();
                dmin <= r + pad && dmax >= (r - pad).max(0.0)
            }
            _ => true,
        }
    }

    fn draw(&self, chunk: &mut [u8], stride: usize, y_base: i32, tile: DirtyRect) {
        match *self {
            TileSprite::Glow { cx, cy, r, color, alpha, flare, spike } => {
                let reach = (r * 2.35).max(flare) + 1.0;
                let reach2 = reach * reach;
                let inv_r2 = 1.0 / (r * r).max(0.04);
                let thin = if spike > 0.0 { spike } else { (r * 0.35).max(0.55) };
                let ya = tile.y0.max((cy - reach).floor() as i32);
                let yb = tile.y1.min((cy + reach).ceil() as i32 + 1);
                for y in ya..yb {
                    let dy = y as f32 + 0.5 - cy;
                    let dy2 = dy * dy;
                    if dy2 > reach2 {
                        continue;
                    }
                    let span = (reach2 - dy2).sqrt();
                    let xa = tile.x0.max((cx - span).floor() as i32);
                    let xb = tile.x1.min((cx + span).ceil() as i32 + 1);
                    for x in xa..xb {
                        let dx = x as f32 + 0.5 - cx;
                        let d2 = (dx * dx + dy2) * inv_r2;
                        let mut v = if d2 < 5.6 { exp_neg(d2) } else { 0.0 };
                        if flare > 0.0 {
                            let arm = |along: f32, across: f32| {
                                let k = (1.0 - along.abs() / flare).max(0.0);
                                let q = across / (thin * (0.5 + 0.5 * k));
                                k * k * k * exp_neg(q * q)
                            };
                            v += 0.75 * (arm(dx, dy) + arm(dy, dx));
                        }
                        let a = v.min(1.0) * alpha;
                        if a > 0.002 {
                            let p = px_at(chunk, stride, y_base, x, y);
                            store_px(p, screen(load_px(p), palette::scale(color, a)), x, y);
                        }
                    }
                }
            }
            TileSprite::Bokeh { cx, cy, r, color, alpha } => {
                let reach = r * 1.42 + 1.0;
                let reach2 = reach * reach;
                let inv_r2 = 1.0 / (r * r).max(1.0);
                let feather2 = (5.0 / r.max(1.0)).clamp(0.06, 0.24);
                let ya = tile.y0.max((cy - reach).floor() as i32);
                let yb = tile.y1.min((cy + reach).ceil() as i32 + 1);
                for y in ya..yb {
                    let dy = y as f32 + 0.5 - cy;
                    let dy2 = dy * dy;
                    if dy2 > reach2 {
                        continue;
                    }
                    let span = (reach2 - dy2).sqrt();
                    let xa = tile.x0.max((cx - span).floor() as i32);
                    let xb = tile.x1.min((cx + span).ceil() as i32 + 1);
                    for x in xa..xb {
                        let dx = x as f32 + 0.5 - cx;
                        let d2 = (dx * dx + dy2) * inv_r2;
                        if d2 >= 2.02 {
                            continue;
                        }
                        let body = (0.52 + 0.36 * smoothstep(0.42, 0.94, d2))
                            * (1.0 - smoothstep(1.0 - feather2, 1.0 + feather2, d2));
                        let halo = 0.14 * exp_neg((d2 - 1.0).max(0.0) * 2.2);
                        let a = (body + halo) * alpha;
                        if a > 0.002 {
                            let p = px_at(chunk, stride, y_base, x, y);
                            store_px(p, screen(load_px(p), palette::scale(color, a)), x, y);
                        }
                    }
                }
            }
            TileSprite::Line { ax, ay, bx, by, hw0, hw1, c0, c1, a0, a1, soft } => {
                let (dx, dy) = (bx - ax, by - ay);
                let len2 = (dx * dx + dy * dy).max(1e-6);
                let hw_max = hw0.max(hw1);
                let reach = if soft { hw_max * 2.35 + 1.0 } else { hw_max + 1.5 };
                let reach2 = reach * reach;
                let ya = tile.y0.max((ay.min(by) - reach).floor() as i32);
                let yb = tile.y1.min((ay.max(by) + reach).ceil() as i32 + 1);
                let xa_box = tile.x0.max((ax.min(bx) - reach).floor() as i32);
                let xb_box = tile.x1.min((ax.max(bx) + reach).ceil() as i32 + 1);
                let inv_dy = if dy.abs() > 1e-3 { 1.0 / dy } else { 0.0 };
                let pad_x = reach * (1.0 + (dx * inv_dy).abs()).min(8.0);
                for y in ya..yb {
                    let py_w = y as f32 + 0.5;
                    let py = py_w - ay;
                    let (xa, xb) = if inv_dy != 0.0 {
                        let t0 = ((py_w - reach - ay) * inv_dy).clamp(0.0, 1.0);
                        let t1 = ((py_w + reach - ay) * inv_dy).clamp(0.0, 1.0);
                        let (x_a, x_b) = (ax + dx * t0, ax + dx * t1);
                        (
                            xa_box.max((x_a.min(x_b) - pad_x).floor() as i32),
                            xb_box.min((x_a.max(x_b) + pad_x).ceil() as i32 + 1),
                        )
                    } else {
                        (xa_box, xb_box)
                    };
                    for x in xa..xb {
                        let px = x as f32 + 0.5 - ax;
                        let t = ((px * dx + py * dy) / len2).clamp(0.0, 1.0);
                        let (ex, ey) = (px - dx * t, py - dy * t);
                        let d2 = ex * ex + ey * ey;
                        if d2 >= reach2 {
                            continue;
                        }
                        let hw = hw0 + (hw1 - hw0) * t;
                        let cov = if soft {
                            let ih = 1.0 / hw.max(0.3);
                            exp_neg(d2 * ih * ih)
                        } else {
                            (hw + 0.5 - d2.sqrt()).clamp(0.0, 1.0)
                        };
                        let a = (a0 + (a1 - a0) * t) * cov;
                        if a <= 0.002 {
                            continue;
                        }
                        let col = mix(c0, c1, t);
                        let p = px_at(chunk, stride, y_base, x, y);
                        store_px(p, screen(load_px(p), palette::scale(col, a)), x, y);
                    }
                }
            }
            TileSprite::Ring { cx, cy, r, hw, color, alpha } => {
                let outer2 = (r + hw + 2.0).powi(2);
                let inner = (r - hw - 2.0).max(0.0);
                let inner2 = inner * inner;
                for y in tile.y0..tile.y1 {
                    let dy = y as f32 + 0.5 - cy;
                    let dy2 = dy * dy;
                    for x in tile.x0..tile.x1 {
                        let dx = x as f32 + 0.5 - cx;
                        let d2 = dx * dx + dy2;
                        if d2 > outer2 || d2 < inner2 {
                            continue;
                        }
                        let dist = (d2.sqrt() - r).abs();
                        let cov = (hw + 0.5 - dist).clamp(0.0, 1.0);
                        let glow = 0.28 * exp_neg((dist / (hw + 1.6)).powi(2));
                        let a = (cov + glow).min(1.0) * alpha;
                        if a > 0.002 {
                            let p = px_at(chunk, stride, y_base, x, y);
                            store_px(p, screen(load_px(p), palette::scale(color, a)), x, y);
                        }
                    }
                }
            }
        }
    }
}

struct TileCore {
    key: Option<BackdropKey>,
    backdrop: Vec<u8>,
    tiles_x: usize,
    tiles_y: usize,
    prev_dirty: Vec<u8>,
    cur_dirty: Vec<u8>,
    heads: Vec<i32>,
    nodes: Vec<(u32, i32)>,
    color: LiveColor,
    accent: [u8; 3],
}

impl TileCore {
    fn new() -> Self {
        Self {
            key: None,
            backdrop: Vec::new(),
            tiles_x: 0,
            tiles_y: 0,
            prev_dirty: Vec::new(),
            cur_dirty: Vec::new(),
            heads: Vec::new(),
            nodes: Vec::new(),
            color: LiveColor::Default,
            accent: [0, 120, 215],
        }
    }

    fn key_for(&self, w: u32, h: u32, phase: f32) -> BackdropKey {
        BackdropKey {
            w,
            h,
            color: self.color,
            accent: if self.color == LiveColor::Accent { self.accent } else { [0; 3] },
            hue_step: hue_step(self.color, phase),
        }
    }

    fn ensure_backdrop(&mut self, key: BackdropKey, row_fn: &(dyn Fn(usize, &mut [Rgb]) + Sync)) {
        if self.key == Some(key) && self.backdrop.len() == (key.w * key.h * 4) as usize {
            return;
        }
        self.key = Some(key);
        let (iw, ih) = (key.w as usize, key.h as usize);
        let stride = iw * 4;
        self.backdrop.clear();
        self.backdrop.resize(stride * ih, 255);
        self.tiles_x = iw.div_ceil(TILE);
        self.tiles_y = ih.div_ceil(TILE);
        let n_tiles = self.tiles_x * self.tiles_y;
        self.prev_dirty.clear();
        self.prev_dirty.resize(n_tiles, 0);
        self.cur_dirty.resize(n_tiles, 0);
        self.heads.resize(n_tiles, -1);

        let pool = live_pool();
        let parts = if ih < 128 { 1 } else { (pool.workers() * 2).min(ih) };
        let per = ih.div_ceil(parts);
        let spans: Vec<(usize, usize)> = (0..parts).map(|i| (i * per, ((i + 1) * per).min(ih))).filter(|s| s.0 < s.1).collect();
        let jobs = split_rows(&mut self.backdrop, stride, &spans);
        let job = |i: usize| {
            let mut g = lock(&jobs[i]);
            let (y0, _, ref mut chunk) = *g;
            let mut acc = vec![[0f32; 3]; iw];
            for (dy, out) in chunk.chunks_exact_mut(stride).enumerate() {
                let y = y0 + dy;
                row_fn(y, &mut acc);
                for (x, (p, c)) in out.as_chunks_mut::<4>().0.iter_mut().zip(&acc).enumerate() {
                    let d = bayer_f32(x, y);
                    p[0] = quantize_dither(c[2], d);
                    p[1] = quantize_dither(c[1], d);
                    p[2] = quantize_dither(c[0], d);
                    p[3] = 255;
                }
            }
        };
        if parts == 1 {
            (0..jobs.len()).for_each(job);
        } else {
            pool.run(jobs.len(), &job);
        }
    }

    /// Bin `sprites` into 64x64 tiles and composite over cached `backdrop`.
    /// `forced_band` (`(fb0, fb1)`) keeps `[fb0, fb1)` dynamic via `band_overlay`.
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    fn render_with_tiles(
        &mut self,
        dst: &mut [u8],
        w: u32,
        h: u32,
        sprites: &[TileSprite],
        incremental: bool,
        forced_band: (usize, usize),
        band_overlay: Option<&(dyn Fn(usize, usize, &mut [u8]) + Sync)>,
    ) -> LiveDirty {
        let (iw, ih) = (w as usize, h as usize);
        let stride = iw * 4;
        let n_tiles = self.tiles_x * self.tiles_y;
        self.cur_dirty.fill(0);
        self.heads.fill(-1);
        self.nodes.clear();
        if self.nodes.capacity() < sprites.len() * 4 {
            self.nodes.reserve(sprites.len() * 4);
        }
        let (fb0, fb1) = (forced_band.0.min(ih), forced_band.1.min(ih));
        if fb1 > fb0 {
            let fty0 = fb0 / TILE;
            let fty1 = fb1.div_ceil(TILE).min(self.tiles_y);
            for ty in fty0..fty1 {
                let base = ty * self.tiles_x;
                self.cur_dirty[base..base + self.tiles_x].fill(1);
            }
        }
        // Push in reverse order so linked-list traversal matches ascending sprite order.
        for (si, sp) in sprites.iter().enumerate().rev() {
            let Some(box_r) = sp.aabb(w, h) else { continue };
            let tx0 = (box_r.x0 as usize / TILE).min(self.tiles_x - 1);
            let tx1 = ((box_r.x1 as usize - 1) / TILE).min(self.tiles_x - 1);
            let ty0 = (box_r.y0 as usize / TILE).min(self.tiles_y - 1);
            let ty1 = ((box_r.y1 as usize - 1) / TILE).min(self.tiles_y - 1);
            for ty in ty0..=ty1 {
                let y0 = (ty * TILE) as i32;
                let y1 = ((ty + 1) * TILE).min(ih) as i32;
                for tx in tx0..=tx1 {
                    let x0 = (tx * TILE) as i32;
                    let x1 = ((tx + 1) * TILE).min(iw) as i32;
                    if !sp.touches_tile(x0, y0, x1, y1) {
                        continue;
                    }
                    let tid = ty * self.tiles_x + tx;
                    let node_idx = self.nodes.len() as i32;
                    self.nodes.push((si as u32, self.heads[tid]));
                    self.heads[tid] = node_idx;
                    self.cur_dirty[tid] = 1;
                }
            }
        }

        let inc = incremental && self.prev_dirty.len() == n_tiles && self.prev_dirty.iter().any(|&v| v != 0);
        let mut rects = Vec::new();
        let mut dirty_px = 0i64;
        if inc {
            for ty in 0..self.tiles_y {
                let y0 = (ty * TILE) as i32;
                let y1 = ((ty + 1) * TILE).min(ih) as i32;
                let base = ty * self.tiles_x;
                let mut tx = 0;
                while tx < self.tiles_x {
                    if self.cur_dirty[base + tx] == 0 && self.prev_dirty[base + tx] == 0 {
                        tx += 1;
                        continue;
                    }
                    let start = tx;
                    while tx < self.tiles_x && (self.cur_dirty[base + tx] != 0 || self.prev_dirty[base + tx] != 0) {
                        tx += 1;
                    }
                    let x0 = (start * TILE) as i32;
                    let x1 = (tx * TILE).min(iw) as i32;
                    dirty_px += i64::from(x1 - x0) * i64::from(y1 - y0);
                    rects.push(DirtyRect { x0, y0, x1, y1 });
                }
            }
        }

        let work = if inc { dirty_px } else { (iw * ih) as i64 };
        let pool = live_pool();
        let rows_per_part = if work < POOL_MIN_PX || ih < 128 {
            self.tiles_y
        } else {
            self.tiles_y.div_ceil(pool.workers() * 2).max(1)
        };
        let mut spans = Vec::new();
        let mut ty_start = 0;
        while ty_start < self.tiles_y {
            let ty_end = (ty_start + rows_per_part).min(self.tiles_y);
            let y0 = ty_start * TILE;
            let y1 = (ty_end * TILE).min(ih);
            if y0 < y1 {
                spans.push((y0, y1));
            }
            ty_start = ty_end;
        }
        let backdrop = &self.backdrop;
        let prev_dirty = &self.prev_dirty;
        let cur_dirty = &self.cur_dirty;
        let heads = &self.heads;
        let nodes = &self.nodes;
        let tiles_x = self.tiles_x;
        let tiles_y = self.tiles_y;
        let jobs = split_rows(&mut dst[..ih * stride], stride, &spans);
        let job = |part_idx: usize| {
            let mut g = lock(&jobs[part_idx]);
            let (cy0, cy1, ref mut chunk) = *g;
            if !inc {
                if fb1 <= fb0 || cy1 <= fb0 || cy0 >= fb1 {
                    chunk.copy_from_slice(&backdrop[cy0 * stride..cy1 * stride]);
                } else {
                    if cy0 < fb0 {
                        chunk[..(fb0 - cy0) * stride].copy_from_slice(&backdrop[cy0 * stride..fb0 * stride]);
                    }
                    if cy1 > fb1 {
                        let off = fb1 - cy0;
                        chunk[off * stride..].copy_from_slice(&backdrop[fb1 * stride..cy1 * stride]);
                    }
                }
            }
            if let Some(overlay_fn) = band_overlay {
                if fb1 > fb0 && cy0 < fb1 && cy1 > fb0 {
                    let oa = cy0.max(fb0);
                    let ob = cy1.min(fb1);
                    overlay_fn(oa, ob, &mut chunk[(oa - cy0) * stride..(ob - cy0) * stride]);
                }
            }

            let tya = cy0 / TILE;
            let tyb = cy1.div_ceil(TILE).min(tiles_y);
            for ty in tya..tyb {
                let y0 = (ty * TILE).max(cy0);
                let y1 = ((ty + 1) * TILE).min(cy1);
                let base = ty * tiles_x;
                if inc {
                    let mut tx = 0;
                    while tx < tiles_x {
                        if cur_dirty[base + tx] == 0 && prev_dirty[base + tx] == 0 {
                            tx += 1;
                            continue;
                        }
                        let start = tx;
                        while tx < tiles_x && (cur_dirty[base + tx] != 0 || prev_dirty[base + tx] != 0) {
                            tx += 1;
                        }
                        let xa = start * TILE * 4;
                        let xb = (tx * TILE).min(iw) * 4;
                        if fb1 <= fb0 || y1 <= fb0 || y0 >= fb1 {
                            for y in y0..y1 {
                                let dsto = (y - cy0) * stride;
                                let srco = y * stride;
                                chunk[dsto + xa..dsto + xb].copy_from_slice(&backdrop[srco + xa..srco + xb]);
                            }
                        } else {
                            for y in y0..y1.min(fb0) {
                                let dsto = (y - cy0) * stride;
                                let srco = y * stride;
                                chunk[dsto + xa..dsto + xb].copy_from_slice(&backdrop[srco + xa..srco + xb]);
                            }
                            for y in y0.max(fb1)..y1 {
                                let dsto = (y - cy0) * stride;
                                let srco = y * stride;
                                chunk[dsto + xa..dsto + xb].copy_from_slice(&backdrop[srco + xa..srco + xb]);
                            }
                        }
                    }
                }
                for tx in 0..tiles_x {
                    let tid = base + tx;
                    let mut cur = heads[tid];
                    if cur < 0 {
                        continue;
                    }
                    let tile_rect = DirtyRect {
                        x0: (tx * TILE) as i32,
                        y0: y0 as i32,
                        x1: ((tx + 1) * TILE).min(iw) as i32,
                        y1: y1 as i32,
                    };
                    while cur >= 0 {
                        let (si, next) = nodes[cur as usize];
                        sprites[si as usize].draw(chunk, stride, cy0 as i32, tile_rect);
                        cur = next;
                    }
                }
            }
        };
        if jobs.len() == 1 {
            job(0);
        } else {
            pool.run(jobs.len(), &job);
        }
        drop(jobs);

        self.prev_dirty.copy_from_slice(&self.cur_dirty);
        if inc {
            LiveDirty::Rects(rects)
        } else {
            LiveDirty::Full
        }
    }
}

// ---------------------------------------------------------------------------
// Scene 1: Cozy Fireplace Embers (`cozy-embers`)
// ---------------------------------------------------------------------------

const EMBER_SKY: [(f32, u32); 4] = [
    (0.0, 0x100908),
    (0.40, 0x20100b),
    (0.76, 0x42190c),
    (1.0, 0x6b280e),
];
const EMBER_BOKEH_COUNT: u32 = 16;
const EMBER_SOFT_COUNT: u32 = 32;
const EMBER_HERO_COUNT: u32 = 28;
const EMBER_SPARK_COUNT: u32 = 30;
const EMBER_HEARTH_START: f32 = 0.87;

pub struct CozyEmbersEngine {
    core: TileCore,
    pointer: PointerState,
    bot_key: Option<BackdropKey>,
    bot_sky_q8: Vec<[i32; 3]>,
    hearth_x_q8: Vec<i32>,
}

impl Default for CozyEmbersEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl CozyEmbersEngine {
    pub fn new() -> Self {
        Self {
            core: TileCore::new(),
            pointer: PointerState::default(),
            bot_key: None,
            bot_sky_q8: Vec::new(),
            hearth_x_q8: Vec::new(),
        }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.core.color = color;
        self.core.accent = accent;
    }

    pub fn set_pointer(&mut self, x: f32, y: f32, active: bool) {
        self.pointer.set(x, y, active);
    }

    fn backdrop_row(y: usize, acc: &mut [Rgb], w: u32, h: u32, sky: &[(f32, Rgb)], hearth: Rgb) {
        let (wf, hf) = (w as f32, h as f32);
        let yf = (y as f32 + 0.5) / hf;
        let base = gradient(sky, yf);
        let dy = (yf - 1.04) / 0.36;
        let dy2 = dy * dy;
        if dy2 >= 6.0 {
            acc.fill(base);
            return;
        }
        let inv_rx = 1.0 / 0.52;
        for (x, dst) in acc.iter_mut().enumerate() {
            let xn = (x as f32 + 0.5) / wf;
            let dx = (xn - 0.5) * inv_rx;
            let glow = exp_neg((dx * dx + dy2) * 1.1) * 0.42;
            *dst = if glow > 0.002 { screen(base, palette::scale(hearth, glow)) } else { base };
        }
    }

    fn theme_colors(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 5] {
        // [hearth_glow, ember_deep, ember_mid, spark_hot, bokeh_terracotta]
        match theme_tones(color, accent) {
            Some(t) => [
                palette::scale(t.second, 0.72),
                t.second,
                t.glow,
                mix(t.core, [255.0, 248.0, 232.0], 0.55),
                mix(t.glow, t.second, 0.45),
            ],
            None => [
                hex(0xa83b12),
                hex(0xff521b),
                hex(0xff9b26),
                hex(0xffe9b0),
                hex(0xd96028),
            ]
            .map(|c| hue_rot(c, hue)),
        }
    }

    fn sprites(&self, w: u32, h: u32, phase: f32) -> Vec<TileSprite> {
        let (wf, hf) = (w as f32, h as f32);
        let s = hf / 1080.0;
        let ks = s.sqrt();
        let hue = sprite_hue(self.core.color, phase);
        let [_hearth, deep, mid, hot, terracotta] = Self::theme_colors(self.core.color, self.core.accent, &hue);
        let mut out = Vec::with_capacity(145);
        let (px, py) = (self.pointer.x * wf, self.pointer.y * hf);
        let swirl_r = 0.17 * hf;

        // 1. Flickering warm gold / terracotta bokeh orbs
        for i in 0..EMBER_BOKEH_COUNT {
            let speed = 0.035 + 0.035 * rnd(i, 20);
            let prog = (rnd(i, 21) + phase * speed).fract();
            let cy = (1.04 - 0.72 * prog) * hf;
            let sway = 0.024 * wf * (phase * (0.55 + 0.3 * rnd(i, 22)) + TAU * rnd(i, 23)).sin();
            let cx = ((0.06 + 0.88 * rnd(i, 24)) * wf + sway).rem_euclid(wf);
            let r = (0.011 + 0.013 * rnd(i, 25)) * hf;
            let env = smoothstep(0.0, 0.18, prog) * (1.0 - smoothstep(0.65, 1.0, prog));
            let flick = 0.65 + 0.35 * (phase * (1.5 + rnd(i, 26)) + TAU * rnd(i, 27)).sin();
            let col = if i % 2 == 0 { mix(mid, hot, 0.32) } else { terracotta };
            out.push(TileSprite::Bokeh { cx, cy, r, color: col, alpha: 0.28 * env * flick });
        }

        // 2. Soft rising background embers
        for i in 0..EMBER_SOFT_COUNT {
            let speed = 0.075 + 0.065 * rnd(i, 30);
            let prog = (rnd(i, 31) + phase * speed).fract();
            let cy0 = (1.04 - 1.10 * prog) * hf;
            let ph0 = TAU * rnd(i, 32);
            let curl = 0.036 * wf * (prog * 5.0 + phase * 0.7 + ph0).sin()
                + 0.016 * wf * (prog * 11.0 - phase * 1.1 + ph0 * 1.7).cos();
            let cx0 = ((rnd(i, 33) * wf) + curl).rem_euclid(wf);
            let (cx, cy, excite) = if self.pointer.active {
                cursor_swirl(cx0, cy0, px, py, swirl_r, 0.050 * hf, 0.032 * hf, phase, rnd(i, 34))
            } else {
                (cx0, cy0, 0.0)
            };
            let env = smoothstep(0.0, 0.08, prog) * (1.0 - smoothstep(0.58, 1.0, prog));
            let flick = 0.62 + 0.38 * (phase * (2.6 + 1.8 * rnd(i, 35)) + ph0).sin();
            let col = mix(deep, mid, 0.42 + 0.45 * flick);
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (0.0075 + 0.0065 * rnd(i, 36)) * hf,
                color: col,
                alpha: (0.44 + 0.18 * excite) * env * flick,
                flare: 0.0,
                spike: 0.0,
            });
        }

        // 3. Hero rising embers (luminous halo + bright core + graceful curl wake)
        for i in 0..EMBER_HERO_COUNT {
            let speed = 0.11 + 0.09 * rnd(i, 40);
            let prog = (rnd(i, 41) + phase * speed).fract();
            let cycle = (rnd(i, 41) + phase * speed).floor() as u32;
            let k = i ^ cycle.wrapping_mul(0x9e37);
            let ph0 = TAU * rnd(k, 42);
            let f1 = 4.5 + 3.0 * rnd(k, 43);
            let f2 = 10.5 + 4.0 * rnd(k, 44);
            let pos_at = |p: f32| {
                let y = (1.04 - 1.10 * p) * hf;
                let x = (rnd(k, 45) * wf
                    + 0.042 * wf * (p * f1 + phase * 0.8 + ph0).sin()
                    + 0.015 * wf * (p * f2 - phase * 1.2 + ph0 * 1.4).cos())
                .rem_euclid(wf);
                (x, y)
            };
            let (cx0, cy0) = pos_at(prog);
            let (tx0, ty0) = pos_at(prog - 0.042);
            let (cx, cy, excite) = if self.pointer.active {
                cursor_swirl(cx0, cy0, px, py, swirl_r, 0.058 * hf, 0.036 * hf, phase, rnd(i, 46))
            } else {
                (cx0, cy0, 0.0)
            };
            let (tx, ty) = if (tx0 - cx0).abs() < 0.25 * wf && (ty0 - cy0).abs() < 0.25 * hf {
                (tx0 + (cx - cx0), ty0 + (cy - cy0))
            } else {
                (cx, cy + 16.0 * ks)
            };
            let env = smoothstep(0.0, 0.07, prog) * (1.0 - smoothstep(0.64, 1.0, prog));
            let flick = 0.62 + 0.38 * (phase * (3.2 + 2.5 * rnd(k, 47)) + ph0).sin();
            if env * flick < 0.03 {
                continue;
            }
            let halo_r = (0.0085 + 0.0055 * rnd(k, 48)) * hf;
            out.push(TileSprite::Line {
                ax: tx,
                ay: ty,
                bx: cx,
                by: cy,
                hw0: (0.75 * ks).max(0.5),
                hw1: (1.9 * ks).max(1.1),
                c0: deep,
                c1: mix(mid, hot, 0.45),
                a0: 0.0,
                a1: (0.68 + 0.15 * excite) * env * flick,
                soft: true,
            });
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: halo_r,
                color: mix(deep, mid, 0.60),
                alpha: (0.58 + 0.20 * excite) * env * flick,
                flare: 0.0,
                spike: 0.0,
            });
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (2.6 * ks).max(1.4),
                color: mix(mid, hot, 0.78 + 0.18 * excite),
                alpha: (0.98 * env * flick).min(1.0),
                flare: if i % 3 == 0 { (6.5 * ks).max(3.5) } else { 0.0 },
                spike: (0.48 * ks).max(0.4),
            });
        }

        // 4. Crisp pinpoint crackling sparks
        for i in 0..EMBER_SPARK_COUNT {
            let speed = 0.15 + 0.13 * rnd(i, 50);
            let prog = (rnd(i, 51) + phase * speed).fract();
            let cycle = (rnd(i, 51) + phase * speed).floor() as u32;
            let k = i ^ cycle.wrapping_mul(0x51ed);
            let ph0 = TAU * rnd(k, 52);
            let cy0 = (1.03 - 1.08 * prog) * hf;
            let cx0 = (rnd(k, 53) * wf + 0.028 * wf * (prog * 9.0 + phase * 1.4 + ph0).sin()).rem_euclid(wf);
            let (cx, cy, excite) = if self.pointer.active {
                cursor_swirl(cx0, cy0, px, py, swirl_r, 0.062 * hf, 0.040 * hf, phase, rnd(i, 54))
            } else {
                (cx0, cy0, 0.0)
            };
            let env = smoothstep(0.0, 0.05, prog) * (1.0 - smoothstep(0.60, 1.0, prog));
            let spark = (0.45 + 0.55 * (phase * (5.5 + 3.0 * rnd(k, 55)) + ph0).sin().abs()).powf(1.1);
            let a = (env * spark * (0.95 + 0.20 * excite)).min(1.0);
            if a < 0.04 {
                continue;
            }
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (1.45 * ks).max(0.95),
                color: hot,
                alpha: a,
                flare: if i % 2 == 0 { (4.8 * ks).max(2.6) } else { 0.0 },
                spike: (0.38 * ks).max(0.35),
            });
        }
        out
    }

    pub fn render_bgra(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32) {
        let _ = self.render_bgra_dirty(dst, w, h, phase, false);
    }

    pub fn render_bgra_dirty(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, incremental: bool) -> LiveDirty {
        let (iw, ih) = (w as usize, h as usize);
        if iw == 0 || ih == 0 || dst.len() < iw * ih * 4 {
            return LiveDirty::Full;
        }
        let key = self.core.key_for(w, h, phase);
        let bh = step_hue(key.color, key.hue_step);
        let tones = theme_tones(key.color, key.accent);
        let sky: Vec<(f32, Rgb)> = EMBER_SKY
            .iter()
            .map(|&(p, c)| {
                let c = hex(c);
                let themed = match &tones {
                    Some(tn) => mix(c, with_luma(mix(tn.second, tn.glow, 0.35), luma(c)), 0.62),
                    None => hue_rot(c, &bh),
                };
                (p, themed)
            })
            .collect();
        let hearth = Self::theme_colors(key.color, key.accent, &bh)[0];
        self.core.ensure_backdrop(key, &|y, acc| Self::backdrop_row(y, acc, w, h, &sky, hearth));

        let hearth_start = ((EMBER_HEARTH_START * ih as f32).round() as usize).clamp(0, ih);
        let bot_rows = ih - hearth_start;
        if self.bot_key != Some(key) || self.bot_sky_q8.len() != bot_rows || self.hearth_x_q8.len() != iw {
            self.bot_key = Some(key);
            self.bot_sky_q8 = (hearth_start..ih)
                .map(|y| {
                    let yf = (y as f32 + 0.5) / ih as f32;
                    let c = gradient(&sky, yf);
                    [(c[0] * 256.0).round() as i32, (c[1] * 256.0).round() as i32, (c[2] * 256.0).round() as i32]
                })
                .collect();
            self.hearth_x_q8 = (0..iw)
                .map(|x| {
                    let xn = (x as f32 + 0.5) / iw as f32;
                    let dx = (xn - 0.5) / 0.52;
                    (exp_neg(dx * dx * 1.1) * 256.0).round() as i32
                })
                .collect();
        }

        // Fast bottom hearth shimmer overlay across `hearth_start..ih`.
        let shue = sprite_hue(self.core.color, phase);
        let [hearth_live, _, mid_live, _, _] = Self::theme_colors(self.core.color, self.core.accent, &shue);
        let shimmer_col = mix(hearth_live, mid_live, 0.35);
        let tau = std::f64::consts::TAU;
        let ph = f64::from(phase);
        let mut s1 = SinWalk::new(ph * 1.4, tau / (0.28 * iw as f64));
        let mut s2 = SinWalk::new(-ph * 1.9 + 1.3, tau / (0.17 * iw as f64));
        let mut s3 = SinWalk::new(ph * 2.7 + 2.4, tau / (0.11 * iw as f64));
        let hearth_x_ref = &self.hearth_x_q8;
        let shim_wv_q8: Vec<i32> = (0..iw)
            .map(|_x| {
                let wv = 0.55 + 0.45 * (0.45 * s1.next() + 0.35 * s2.next() + 0.20 * s3.next()) as f32;
                (wv * 0.28 * 256.0).round() as i32
            })
            .collect();

        let bot_sky_q8 = &self.bot_sky_q8;
        let shim_wv_ref = &shim_wv_q8;
        let h_lv = [
            hearth_live[0].round() as i32,
            hearth_live[1].round() as i32,
            hearth_live[2].round() as i32,
        ];
        let s_lv = [
            shimmer_col[0].round() as i32,
            shimmer_col[1].round() as i32,
            shimmer_col[2].round() as i32,
        ];
        let stride = iw * 4;
        let bot_overlay = |y0: usize, _y1: usize, chunk: &mut [u8]| {
            let mut scratch = Vec::new();
            let hf = ih as f32;
            for (dy_c, row) in chunk.chunks_exact_mut(stride).enumerate() {
                let y = y0 + dy_c;
                let yf = (y as f32 + 0.5) / hf;
                let dy = (yf - 1.04) / 0.36;
                let dy_glow = (exp_neg(dy * dy * 1.1) * 256.0).round() as i32;
                let shim_y = ((smoothstep(EMBER_HEARTH_START, 1.0, yf) * 256.0).round() as i32).clamp(0, 256);
                let sq = bot_sky_q8[y - hearth_start];
                let d = [
                    bayer_q8(0, y) + 128,
                    bayer_q8(1, y) + 128,
                    bayer_q8(2, y) + 128,
                    bayer_q8(3, y) + 128,
                ];
                let inv_r = 255 - (sq[0] >> 8);
                let inv_g = 255 - (sq[1] >> 8);
                let inv_b = 255 - (sq[2] >> 8);
                let sr = sq[0];
                let sg = sq[1];
                let sb = sq[2];
                // Blend static hearth colour smoothly into shimmer tint with `shim_y`.
                let cr_lv = h_lv[0] + (((s_lv[0] - h_lv[0]) * shim_y) >> 8);
                let cg_lv = h_lv[1] + (((s_lv[1] - h_lv[1]) * shim_y) >> 8);
                let cb_lv = h_lv[2] + (((s_lv[2] - h_lv[2]) * shim_y) >> 8);
                let n4 = iw / 4 * 4;
                with_row_px(row, &mut scratch, |out| {
                    for ((o, hx4), wv4) in out[..n4]
                        .as_chunks_mut::<4>()
                        .0
                        .iter_mut()
                        .zip(hearth_x_ref[..n4].as_chunks::<4>().0)
                        .zip(shim_wv_ref[..n4].as_chunks::<4>().0)
                    {
                        for k in 0..4 {
                            // `1075` in Q10 = `0.42 * 256` -> exact continuity at `shim_y == 0`!
                            let amp_q8 = 108 + ((wv4[k] * shim_y) >> 8);
                            let g = (((hx4[k] * dy_glow) >> 8) * amp_q8) >> 8;
                            let r = sr + (inv_r * ((cr_lv * g) >> 8));
                            let gr = sg + (inv_g * ((cg_lv * g) >> 8));
                            let b = sb + (inv_b * ((cb_lv * g) >> 8));
                            let cr = ((r + d[k]) >> 8).clamp(0, 255) as u32;
                            let cg = ((gr + d[k]) >> 8).clamp(0, 255) as u32;
                            let cb = ((b + d[k]) >> 8).clamp(0, 255) as u32;
                            o[k] = 0xFF00_0000 | (cr << 16) | (cg << 8) | cb;
                        }
                    }
                    for x in n4..iw {
                        let amp_q8 = 108 + ((shim_wv_ref[x] * shim_y) >> 8);
                        let g = (((hearth_x_ref[x] * dy_glow) >> 8) * amp_q8) >> 8;
                        let r = sr + inv_r * ((cr_lv * g) >> 8);
                        let gr = sg + inv_g * ((cg_lv * g) >> 8);
                        let b = sb + inv_b * ((cb_lv * g) >> 8);
                        out[x] = pack_dithered_q8(r, gr, b, x, y);
                    }
                });
            }
        };

        let sprites = self.sprites(w, h, phase);
        self.core.render_with_tiles(dst, w, h, &sprites, incremental, (hearth_start, ih), Some(&bot_overlay))
    }
}

// ---------------------------------------------------------------------------
// Scene 2: Synthwave Horizon 4K (`synthwave-grid`)
// ---------------------------------------------------------------------------

const SYNTH_HORIZON_Y: f32 = 0.62;
const SYNTH_STARS: u32 = 180;
const SYNTH_SKY: [(f32, u32); 4] = [
    (0.0, 0x050212),
    (0.45, 0x13062d),
    (0.80, 0x2c0b47),
    (1.0, 0x5c1458),
];

pub struct SynthwaveGridEngine {
    size: (u32, u32),
    key: Option<BackdropKey>,
    /// Cached sky + sliced sun + flank mountains (`0 .. y_hor`), Bayer-dithered.
    sky_bgra: Vec<u8>,
    /// Unquantized Q8 RGB for the last `HORIZON_HALO_UP` rows above `y_hor` (seamless horizon laser bloom).
    horizon_top_q8: Vec<[i32; 3]>,
    /// Cached X reflection envelope across screen width.
    refl_x_q8: Vec<i32>,
    color: LiveColor,
    accent: [u8; 3],
    has_prev: bool,
}

impl Default for SynthwaveGridEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl SynthwaveGridEngine {
    const HORIZON_HALO_UP: usize = 10;

    pub fn new() -> Self {
        Self {
            size: (0, 0),
            key: None,
            sky_bgra: Vec::new(),
            horizon_top_q8: Vec::new(),
            refl_x_q8: Vec::new(),
            color: LiveColor::Default,
            accent: [0, 120, 215],
            has_prev: false,
        }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.color = color;
        self.accent = accent;
    }

    fn key_for(&self, w: u32, h: u32, phase: f32) -> BackdropKey {
        BackdropKey {
            w,
            h,
            color: self.color,
            accent: if self.color == LiveColor::Accent { self.accent } else { [0; 3] },
            hue_step: hue_step(self.color, phase),
        }
    }

    /// Theme palette: `[sun_top, sun_mid, sun_bot, grid_x_cyan, grid_z_magenta, horizon_glow]`.
    fn theme_palette(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 6] {
        match theme_tones(color, accent) {
            Some(t) => [
                mix(t.core, [255.0, 250.0, 210.0], 0.55),
                t.core,
                t.second,
                t.glow,
                t.second,
                mix(t.glow, t.core, 0.5),
            ],
            None => [
                hex(0xfff07a),
                hex(0xff7d34),
                hex(0xff1e78),
                hex(0x00f0ff),
                hex(0xff2aa0),
                hex(0xff42b8),
            ]
            .map(|c| hue_rot(c, hue)),
        }
    }

    /// Flank low-poly mountain ridge height (normalized to `h`, `0` behind center sun).
    fn ridge_height(xn: f32) -> f32 {
        let center_clear = smoothstep(0.18, 0.36, (xn - 0.5).abs());
        if center_clear <= 0.001 {
            return 0.0;
        }
        // Piecewise triangular sawtooth peaks for a crisp retro silhouette.
        let tri = |u: f32| 1.0 - ((u.fract() * 2.0) - 1.0).abs();
        let h1 = 0.048 * tri(xn * 6.5 + 0.2);
        let h2 = 0.026 * tri(xn * 15.0 + 0.7);
        let h3 = 0.012 * tri(xn * 31.0 + 0.4);
        (h1 + h2 + h3) * center_clear
    }

    fn ensure_backdrop(&mut self, key: BackdropKey, y_hor: usize) {
        if self.key == Some(key) && self.size == (key.w, key.h) && self.sky_bgra.len() == key.w as usize * y_hor * 4 {
            return;
        }
        self.key = Some(key);
        self.size = (key.w, key.h);
        self.has_prev = false;

        let (iw, ih) = (key.w as usize, key.h as usize);
        let stride = iw * 4;
        self.sky_bgra.clear();
        self.sky_bgra.resize(stride * y_hor, 255);
        let halo_rows = Self::HORIZON_HALO_UP.min(y_hor);
        let halo_y0 = y_hor - halo_rows;
        self.horizon_top_q8.clear();
        self.horizon_top_q8.resize(halo_rows * iw, [0; 3]);

        let bh = step_hue(key.color, key.hue_step);
        let tones = theme_tones(key.color, key.accent);
        let [sun_top, sun_mid, sun_bot, grid_x, _, hor_glow] = Self::theme_palette(key.color, key.accent, &bh);
        let sky_stops: Vec<(f32, Rgb)> = SYNTH_SKY
            .iter()
            .map(|&(p, c)| {
                let c = hex(c);
                let themed = match &tones {
                    Some(tn) => mix(c, with_luma(mix(tn.second, tn.glow, 0.3), luma(c)), 0.45),
                    None => hue_rot(c, &bh),
                };
                (p, themed)
            })
            .collect();

        // Precompute pinpoint stars in the upper 52% of screen.
        let (wf, hf) = (iw as f32, ih as f32);
        let star_n = ((f64::from(key.w) * f64::from(key.h) / (1920.0 * 1080.0)).max(1.0).sqrt() * f64::from(SYNTH_STARS)) as u32;
        let sun_cx = 0.5 * wf;
        let sun_cy = 0.435 * hf;
        let sun_r = (0.185 * hf).max(16.0);
        let stars: Vec<(f32, f32, f32, Rgb)> = (0..star_n)
            .filter_map(|i| {
                let x = 1.0 + rnd(i, 10) * (wf - 2.0);
                let y = (0.02 + 0.52 * rnd(i, 11)) * hf;
                let ds = ((x - sun_cx).powi(2) + (y - sun_cy).powi(2)).sqrt() / sun_r;
                if ds < 1.25 {
                    return None;
                }
                let fade = 1.0 - smoothstep(0.36, 0.54, y / hf);
                let lum = (0.25 + 0.72 * rnd(i, 12).powf(2.0)) * fade;
                let tint = [hex(0xf0f6ff), hex(0xc8f4ff), hex(0xffd6f6), hex(0xfff4d4)][(hash32(i) % 4) as usize];
                Some((x, y, lum, hue_rot(tint, &bh)))
            })
            .collect();

        let ridge_px: Vec<f32> = (0..iw).map(|x| Self::ridge_height((x as f32 + 0.5) / wf) * hf).collect();

        let pool = live_pool();
        let parts = if y_hor < 128 { 1 } else { (pool.workers() * 2).min(y_hor) };
        let per = y_hor.div_ceil(parts.max(1));
        let spans: Vec<(usize, usize)> = (0..parts).map(|i| (i * per, ((i + 1) * per).min(y_hor))).filter(|s| s.0 < s.1).collect();
        let jobs = split_rows(&mut self.sky_bgra, stride, &spans);
        let hor_y_f = y_hor as f32;
        let ridge_fill = match &tones {
            Some(tn) => palette::scale(tn.second, 0.08),
            None => hex(0x0c041a),
        };
        let ridge_rim = mix(grid_x, hor_glow, 0.45);

        // Compute sky rows across pool, capturing Q8 for `halo_y0..y_hor` afterwards cleanly in one fast loop.
        let job = |pi: usize| {
            let mut g = lock(&jobs[pi]);
            let (y0, _, ref mut chunk) = *g;
            let mut acc = vec![[0f32; 3]; iw];
            for (dy, out) in chunk.chunks_exact_mut(stride).enumerate() {
                let y = y0 + dy;
                let py = y as f32 + 0.5;
                let sky_t = (py / hor_y_f).clamp(0.0, 1.0);
                let mut row_bg = gradient(&sky_stops, sky_t);
                // Soft horizon atmospheric haze.
                let haze = 0.34 * exp_neg(((hor_y_f - py) / (0.11 * hf)).powi(2));
                row_bg = screen(row_bg, palette::scale(hor_glow, haze));
                acc.fill(row_bg);

                // Stars.
                for (si, &(sx, sy, lum, scol)) in stars.iter().enumerate() {
                    let reach = if si < 12 { 3.5 } else { 1.8 };
                    let sdy = py - sy;
                    if sdy.abs() > reach {
                        continue;
                    }
                    let inv = 1.0 / (2.0 * (0.45 + 0.35 * lum).powi(2));
                    let xa = (sx - reach).floor().max(0.0) as usize;
                    let xb = ((sx + reach).ceil() as usize).min(iw);
                    for (x, p) in acc.iter_mut().enumerate().take(xb).skip(xa) {
                        let sdx = x as f32 + 0.5 - sx;
                        let mut v = exp_neg((sdx * sdx + sdy * sdy) * inv);
                        if si < 12 {
                            let arm = |a: f32, b: f32| {
                                let k = (1.0 - a.abs() / 3.4).max(0.0);
                                0.5 * k * k * exp_neg((b / 0.42).powi(2))
                            };
                            v += arm(sdx, sdy) + arm(sdy, sdx);
                        }
                        let a = (lum * v * 1.25).min(1.0);
                        if a > 0.002 {
                            *p = mix(*p, scol, a);
                        }
                    }
                }

                // Sun atmospheric bloom + sliced sunset disc.
                let sdy = py - sun_cy;
                if sdy.abs() < sun_r * 2.4 {
                    let xa = (sun_cx - sun_r * 2.4).floor().max(0.0) as usize;
                    let xb = ((sun_cx + sun_r * 2.4).ceil() as usize).min(iw);
                    let u = ((py - (sun_cy - sun_r)) / (2.0 * sun_r)).clamp(0.0, 1.0);
                    let sun_col = if u < 0.42 {
                        mix(sun_top, sun_mid, u / 0.42)
                    } else {
                        mix(sun_mid, sun_bot, (u - 0.42) / 0.58)
                    };
                    // Crisp horizontal scanline cutouts in lower 56% of the sun disc.
                    let slice_cov = if u <= 0.44 {
                        1.0
                    } else {
                        let v = (u - 0.44) / 0.56; // 0..1 down to bottom of sun
                        let bands = 7.0;
                        let cell = v * bands;
                        let frac = cell.fract(); // 0..1 inside each slice
                        let gap = 0.11 + 0.38 * v.powf(1.25);
                        let band_px = (0.56 * 2.0 * sun_r) / bands;
                        let edge = (1.1 / band_px).clamp(0.02, 0.25);
                        smoothstep(gap - edge, gap + edge, frac)
                    };
                    for (x, p) in acc.iter_mut().enumerate().take(xb).skip(xa) {
                        let sdx = x as f32 + 0.5 - sun_cx;
                        let dist = (sdx * sdx + sdy * sdy).sqrt();
                        let d_norm = dist / sun_r;
                        if d_norm > 1.0 {
                            let bloom = 0.36 * exp_neg((d_norm - 1.0) * 2.6);
                            *p = screen(*p, palette::scale(mix(sun_mid, sun_bot, 0.5), bloom));
                        } else {
                            let bloom = 0.36;
                            let outer = screen(*p, palette::scale(mix(sun_mid, sun_bot, 0.5), bloom));
                            let rim = (sun_r - dist + 0.5).clamp(0.0, 1.0);
                            let disc_a = rim * slice_cov;
                            *p = mix(outer, sun_col, disc_a);
                        }
                    }
                }

                // Flank mountain ridge silhouettes.
                let dist_above_hor = hor_y_f - py;
                if dist_above_hor <= 0.08 * hf {
                    for (x, p) in acc.iter_mut().enumerate() {
                        let rh = ridge_px[x];
                        if rh > 0.5 {
                            let sd = dist_above_hor - rh;
                            if sd < 1.5 {
                                let fill_a = (0.5 - sd).clamp(0.0, 1.0);
                                let rim_a = (1.0 - sd.abs() / 1.4).clamp(0.0, 1.0);
                                *p = mix(*p, ridge_fill, fill_a);
                                if rim_a > 0.01 {
                                    *p = screen(*p, palette::scale(ridge_rim, 0.55 * rim_a));
                                }
                            }
                        }
                    }
                }

                for (x, (p, c)) in out.as_chunks_mut::<4>().0.iter_mut().zip(&acc).enumerate() {
                    let d = bayer_f32(x, y);
                    p[0] = quantize_dither(c[2], d);
                    p[1] = quantize_dither(c[1], d);
                    p[2] = quantize_dither(c[0], d);
                    p[3] = 255;
                }
            }
        };
        if jobs.len() == 1 {
            job(0);
        } else {
            pool.run(jobs.len(), &job);
        }
        drop(jobs);

        // Extract Q8 values of the bottom `halo_rows` of sky_bgra for seamless horizon laser overlay.
        for r in 0..halo_rows {
            let y = halo_y0 + r;
            let row = &self.sky_bgra[y * stride..(y + 1) * stride];
            let dst_q = &mut self.horizon_top_q8[r * iw..(r + 1) * iw];
            for (x, p) in row.as_chunks::<4>().0.iter().enumerate() {
                dst_q[x] = [i32::from(p[2]) << 8, i32::from(p[1]) << 8, i32::from(p[0]) << 8];
            }
        }
        let cx = 0.5 * wf;
        self.refl_x_q8 = (0..iw)
            .map(|x| {
                let dx = (x as f32 + 0.5 - cx) / (0.18 * wf);
                (exp_neg(dx * dx * 1.4) * 256.0).round() as i32
            })
            .collect();
    }

    pub fn render_bgra(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32) {
        let _ = self.render_bgra_dirty(dst, w, h, phase, false);
    }

    pub fn render_bgra_dirty(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, incremental: bool) -> LiveDirty {
        let (iw, ih) = (w as usize, h as usize);
        if iw == 0 || ih < 2 || dst.len() < iw * ih * 4 {
            return LiveDirty::Full;
        }
        let y_hor = ((SYNTH_HORIZON_Y * ih as f32).round() as usize).clamp(1, ih - 1);
        let key = self.key_for(w, h, phase);
        self.ensure_backdrop(key, y_hor);

        let stride = iw * 4;
        let halo_rows = Self::HORIZON_HALO_UP.min(y_hor);
        let band_top = y_hor - halo_rows;
        let inc = incremental && self.has_prev;

        // LUT [dist_q4 in 0..256] -> (core_q8, glow_q8) for crisp 1.35px anti-aliased line + soft 6px glow.
        let s = ih as f32 / 1080.0;
        let line_hw = (0.72 * s.sqrt()).max(0.55);
        let glow_sig = (2.8 * s.sqrt()).max(1.8);
        let mut line_lut = [(0i32, 0i32); 256];
        for (i, entry) in line_lut.iter_mut().enumerate() {
            let d_px = i as f32 * (1.0 / 16.0);
            let core = (line_hw + 0.5 - d_px).clamp(0.0, 1.0);
            let glow = 0.42 * (-(d_px * d_px) / (2.0 * glow_sig * glow_sig)).exp();
            *entry = ((core * 256.0).round() as i32, (glow * 256.0).round() as i32);
        }

        let shue = sprite_hue(self.color, phase);
        let [_, sun_mid, sun_bot, grid_x_c, grid_z_c, hor_glow_c] = Self::theme_palette(self.color, self.accent, &shue);
        let refl_tint = mix(sun_mid, sun_bot, 0.45);
        let to_q8 = |c: Rgb| [c[0].round() as i32 * 256, c[1].round() as i32 * 256, c[2].round() as i32 * 256];
        let to_levels = |c: Rgb| [c[0].round() as i32, c[1].round() as i32, c[2].round() as i32];
        let gx_lv = to_levels(grid_x_c);
        let gz_lv = to_levels(grid_z_c);
        let hg_lv = to_levels(hor_glow_c);
        let floor_top = match theme_tones(self.color, self.accent) {
            Some(tn) => palette::scale(tn.second, 0.08),
            None => hue_rot(hex(0x100526), &shue),
        };
        let floor_bot = match theme_tones(self.color, self.accent) {
            Some(tn) => palette::scale(tn.second, 0.03),
            None => hue_rot(hex(0x05020f), &shue),
        };

        // Perspective grid parameters (seamless at phase = 1000.0 because 1.35 * 1000 = 1350).
        let (wf, hf) = (iw as f32, ih as f32);
        let cx = 0.5 * wf;
        let z_scale = 0.38 * hf;
        let cell_world = 0.42f32; // world-space square size
        let scroll = (phase * 1.35).fract();
        let hor_y_f = y_hor as f32;

        // Precompute per-row grid parameters for `y_hor..ih`.
        struct RowGrid {
            bg_q8: [i32; 3],
            refl_q8: [i32; 3],
            dy: f32,
            cell_px: f32,
            hz_core_q8: i32,
            hz_glow_q8: i32,
            hor_beam_q8: i32,
            u0: u32,
            du: u32,
            cell_px_q12: i64,
        }
        let grid_rows = ih - y_hor;
        let mut row_params = Vec::with_capacity(grid_rows);
        for y in y_hor..ih {
            let py = y as f32 + 0.5;
            let dy = py - hor_y_f;
            let depth_t = (dy / (hf - hor_y_f).max(1.0)).clamp(0.0, 1.0);
            let bg = mix(floor_top, floor_bot, depth_t.powf(0.7));
            let wz = z_scale / dy;
            let wz_cell = wz / cell_world;
            let wz_shifted = wz_cell + scroll;
            let wz_nearest = (wz_shifted.round() - scroll).max(0.05);
            let y_line = hor_y_f + z_scale / (wz_nearest * cell_world);
            let d_py = (py - y_line).abs();
            // Spacing between adjacent transverse lines for moire attenuation near horizon.
            let y_next = hor_y_f + z_scale / ((wz_nearest + 1.0) * cell_world);
            let spacing_z = (y_line - y_next).abs();
            let moire_z = ((spacing_z - 1.5) / 2.8).clamp(0.0, 1.0);
            let hz_idx = ((d_py * 16.0).round() as usize).min(255);
            let (hc, hg) = line_lut[hz_idx];
            let hz_core_q8 = ((hc as f32 * moire_z).round() as i32).clamp(0, 256);
            let hz_glow_q8 = ((hg as f32 * moire_z).round() as i32).clamp(0, 256);

            let cell_px = (cell_world * dy).max(0.5);
            let inv_cell = 1.0 / cell_px;
            let du = (inv_cell * 16_777_216.0).round() as u32;
            let u0_f = (-cx * inv_cell).rem_euclid(1.0);
            let u0 = (u0_f * 16_777_216.0) as u32;
            let cell_px_q12 = (cell_px * 4096.0).round() as i64;
            let beam = (1.0 - dy / (6.5 * s.sqrt()).max(3.0)).clamp(0.0, 1.0);
            let hor_beam_q8 = (beam * beam * 240.0).round() as i32;
            let refl = 0.24 * exp_neg(depth_t * 3.8);

            row_params.push(RowGrid {
                bg_q8: to_q8(bg),
                refl_q8: to_levels(palette::scale(refl_tint, refl)),
                dy,
                cell_px,
                hz_core_q8,
                hz_glow_q8,
                hor_beam_q8,
                u0,
                du,
                cell_px_q12,
            });
        }

        let pool = live_pool();
        let draw_start = band_top;
        let copy_end = band_top;
        let mut spans = Vec::new();
        if !inc && copy_end > 0 {
            let parts = if copy_end < 256 { 1 } else { pool.workers().min(copy_end / 64).max(1) };
            let per = copy_end.div_ceil(parts);
            for i in 0..parts {
                let a = i * per;
                let b = ((i + 1) * per).min(copy_end);
                if a < b {
                    spans.push((a, b));
                }
            }
        }
        let anim_rows = ih - draw_start;
        let anim_parts = if ih < 128 { 1 } else { (pool.workers() * 2).min(anim_rows.div_ceil(16)).max(1) };
        let anim_per = anim_rows.div_ceil(anim_parts);
        for i in 0..anim_parts {
            let a = draw_start + i * anim_per;
            let b = (draw_start + (i + 1) * anim_per).min(ih);
            if a < b {
                spans.push((a, b));
            }
        }

        let sky_bgra = &self.sky_bgra;
        let horizon_top_q8 = &self.horizon_top_q8;
        let row_params_ref = &row_params;
        let refl_x_ref = &self.refl_x_q8;
        let line_lut_ref = &line_lut;
        let jobs = split_rows(&mut dst[..ih * stride], stride, &spans);
        let glow_up_len = Self::HORIZON_HALO_UP as f32;

        let job = |pi: usize| {
            let mut g = lock(&jobs[pi]);
            let (cy0, cy1, ref mut chunk) = *g;
            if cy1 <= band_top {
                chunk.copy_from_slice(&sky_bgra[cy0 * stride..cy1 * stride]);
                return;
            }
            let mut scratch = Vec::new();
            for (dy_chunk, row) in chunk.chunks_exact_mut(stride).enumerate() {
                let y = cy0 + dy_chunk;
                if y < band_top {
                    row.copy_from_slice(&sky_bgra[y * stride..(y + 1) * stride]);
                    continue;
                }
                if y < y_hor {
                    let dist = (y_hor - y) as f32;
                    let beam = ((1.0 - dist / glow_up_len).max(0.0)).powi(2);
                    let add_r = (hg_lv[0] as f32 * beam * 0.90).round() as i32 * 256;
                    let add_g = (hg_lv[1] as f32 * beam * 0.90).round() as i32 * 256;
                    let add_b = (hg_lv[2] as f32 * beam * 0.90).round() as i32 * 256;
                    let src_q8 = &horizon_top_q8[(y - band_top) * iw..(y - band_top + 1) * iw];
                    with_row_px(row, &mut scratch, |out| {
                        for (x, (px_out, &sq)) in out.iter_mut().zip(src_q8.iter()).enumerate() {
                            *px_out = pack_dithered_q8(sq[0] + add_r, sq[1] + add_g, sq[2] + add_b, x, y);
                        }
                    });
                    continue;
                }

                // Fast integer/LUT perspective grid row (`y >= y_hor`) with hoisted row base + LUT slope.
                static INV_HYPOT_Q8: OnceLock<[i64; 512]> = OnceLock::new();
                let inv_hypot = INV_HYPOT_Q8.get_or_init(|| {
                    std::array::from_fn(|i| {
                        let slope = i as f32 * (1.0 / 32.0);
                        (256.0 / (1.0 + slope * slope).sqrt()).round() as i64
                    })
                });
                let rp = &row_params_ref[y - y_hor];
                let mut u = rp.u0;
                let du = rp.du;
                let cell_px_q12 = rp.cell_px_q12;
                let inv_dy_lut = 32.0 / rp.dy;
                let cell_px_q8 = (rp.cell_px * 256.0).round() as i32;
                let hz_core = rp.hz_core_q8;
                let hz_tot = hz_core + rp.hz_glow_q8;
                let hbeam = rp.hor_beam_q8;
                let hbeam_sp = (hbeam >> 2) * 220;
                let row_r = rp.bg_q8[0] + hg_lv[0] * hbeam + gz_lv[0] * hz_tot + hbeam_sp;
                let row_g = rp.bg_q8[1] + hg_lv[1] * hbeam + gz_lv[1] * hz_tot + hbeam_sp;
                let row_b = rp.bg_q8[2] + hg_lv[2] * hbeam + gz_lv[2] * hz_tot + hbeam_sp;
                let (rr, rg, rb) = (rp.refl_q8[0], rp.refl_q8[1], rp.refl_q8[2]);
                let dith = [
                    bayer_q8(0, y) + 128,
                    bayer_q8(1, y) + 128,
                    bayer_q8(2, y) + 128,
                    bayer_q8(3, y) + 128,
                ];

                with_row_px(row, &mut scratch, |out| {
                    let n16 = iw / 16 * 16;
                    for (bi, (o16, rx16)) in out[..n16].as_chunks_mut::<16>().0.iter_mut().zip(refl_x_ref[..n16].as_chunks::<16>().0).enumerate() {
                        let lut_i = ((((bi * 16) as f32 + 8.0 - cx).abs() * inv_dy_lut) as usize).min(511);
                        let inv_s_q8 = inv_hypot[lut_i];
                        let cell_perp_q12 = (cell_px_q12 * inv_s_q8) >> 8;
                        let perp_cell_q8 = (cell_px_q8 * (inv_s_q8 as i32)) >> 8;
                        let aa_fade = (((perp_cell_q8 - 435) * 366) >> 10).clamp(0, 256);
                        for k in 0..16 {
                            let frac = u & 0x00FF_FFFF;
                            let dist_cell = frac.min(0x0100_0000 - frac);
                            let idx = (((dist_cell as i64 * cell_perp_q12) >> 32) as usize).min(255);
                            u = u.wrapping_add(du);

                            let (vc, vg) = line_lut_ref[idx];
                            let vx_core = (vc * aa_fade) >> 8;
                            let vx_glow = (vg * aa_fade) >> 8;
                            let vx_tot = vx_core + vx_glow;
                            let rx = rx16[k];

                            let sp = ((vx_core * hz_core) >> 9) * 220;
                            let r = row_r + rr * rx + gx_lv[0] * vx_tot + sp;
                            let g = row_g + rg * rx + gx_lv[1] * vx_tot + sp;
                            let b = row_b + rb * rx + gx_lv[2] * vx_tot + sp;
                            let d = dith[k & 3];
                            let cr = ((r + d) >> 8).clamp(0, 255) as u32;
                            let cg = ((g + d) >> 8).clamp(0, 255) as u32;
                            let cb = ((b + d) >> 8).clamp(0, 255) as u32;
                            o16[k] = 0xFF00_0000 | (cr << 16) | (cg << 8) | cb;
                        }
                    }
                    for x in n16..iw {
                        let lut_i = (((x as f32 + 0.5 - cx).abs() * inv_dy_lut) as usize).min(511);
                        let inv_s_q8 = inv_hypot[lut_i];
                        let cell_perp_q12 = (cell_px_q12 * inv_s_q8) >> 8;
                        let perp_cell_q8 = (cell_px_q8 * (inv_s_q8 as i32)) >> 8;
                        let aa_fade = (((perp_cell_q8 - 435) * 366) >> 10).clamp(0, 256);
                        let frac = u & 0x00FF_FFFF;
                        let dist_cell = frac.min(0x0100_0000 - frac);
                        let idx = (((dist_cell as i64 * cell_perp_q12) >> 32) as usize).min(255);
                        u = u.wrapping_add(du);
                        let (vc, vg) = line_lut_ref[idx];
                        let vx_core = (vc * aa_fade) >> 8;
                        let vx_tot = vx_core + ((vg * aa_fade) >> 8);
                        let rx = refl_x_ref[x];
                        let sp = ((vx_core * hz_core) >> 9) * 220;
                        let r = row_r + rr * rx + gx_lv[0] * vx_tot + sp;
                        let g = row_g + rg * rx + gx_lv[1] * vx_tot + sp;
                        let b = row_b + rb * rx + gx_lv[2] * vx_tot + sp;
                        out[x] = pack_dithered_q8(r, g, b, x, y);
                    }
                });
            }
        };
        if jobs.len() == 1 {
            job(0);
        } else {
            pool.run(jobs.len(), &job);
        }
        drop(jobs);

        self.has_prev = true;
        if inc {
            LiveDirty::Band { y0: band_top as u32, y1: h }
        } else {
            LiveDirty::Full
        }
    }
}

// ---------------------------------------------------------------------------
// Scene 3: Bioluminescent Deep (`bioluminescent`)
// ---------------------------------------------------------------------------

const BIO_SKY: [(f32, u32); 4] = [
    (0.0, 0x052436),
    (0.34, 0x04162b),
    (0.70, 0x030c1c),
    (1.0, 0x020610),
];
const BIO_CAUSTIC_END: f32 = 0.66;
const BIO_FAR_COUNT: u32 = 34;
const BIO_MID_COUNT: u32 = 38;
const BIO_HERO_COUNT: u32 = 24;

pub struct BioluminescentEngine {
    core: TileCore,
    pointer: PointerState,
    /// Unquantized ocean sky RGB (Q8) for the top `caustic_rows` so caustics + sky dither once.
    top_sky_q8: Vec<[i32; 3]>,
    top_sky_key: Option<BackdropKey>,
}

impl Default for BioluminescentEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl BioluminescentEngine {
    pub fn new() -> Self {
        Self {
            core: TileCore::new(),
            pointer: PointerState::default(),
            top_sky_q8: Vec::new(),
            top_sky_key: None,
        }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.core.color = color;
        self.core.accent = accent;
    }

    pub fn set_pointer(&mut self, x: f32, y: f32, active: bool) {
        self.pointer.set(x, y, active);
    }

    fn ocean_stops(key: BackdropKey) -> Vec<(f32, Rgb)> {
        let bh = step_hue(key.color, key.hue_step);
        let tones = theme_tones(key.color, key.accent);
        BIO_SKY
            .iter()
            .map(|&(p, c)| {
                let c = hex(c);
                let themed = match &tones {
                    Some(tn) => mix(c, with_luma(mix(tn.second, tn.glow, 0.45), luma(c)), 0.55),
                    None => hue_rot(c, &bh),
                };
                (p, themed)
            })
            .collect()
    }

    fn theme_colors(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 4] {
        // [caustic_ray, cyan_aqua, bio_emerald, core_mint]
        match theme_tones(color, accent) {
            Some(t) => [
                mix(t.glow, t.core, 0.35),
                t.second,
                t.glow,
                mix(t.core, [245.0, 255.0, 255.0], 0.5),
            ],
            None => [
                hex(0x18b4d8),
                hex(0x00e5ff),
                hex(0x10f2a0),
                hex(0xd8fff5),
            ]
            .map(|c| hue_rot(c, hue)),
        }
    }

    fn sprites(&self, w: u32, h: u32, phase: f32) -> Vec<TileSprite> {
        let (wf, hf) = (w as f32, h as f32);
        let s = hf / 1080.0;
        let ks = s.sqrt();
        let hue = sprite_hue(self.core.color, phase);
        let [_, aqua, emerald, mint] = Self::theme_colors(self.core.color, self.core.accent, &hue);
        let mut out = Vec::with_capacity(140);
        let (px, py) = (self.pointer.x * wf, self.pointer.y * hf);
        let swirl_r = 0.18 * hf;

        // 1. Deep soft far-field spores
        for i in 0..BIO_FAR_COUNT {
            let ph0 = TAU * rnd(i, 60);
            let drift_y = (rnd(i, 61) - phase * (0.015 + 0.015 * rnd(i, 62))).rem_euclid(1.0);
            let cx0 = (rnd(i, 63) + 0.025 * (phase * 0.4 + ph0).sin()).rem_euclid(1.0) * wf;
            let cy0 = (0.06 + 0.90 * drift_y) * hf;
            let (cx, cy, excite) = if self.pointer.active {
                cursor_swirl(cx0, cy0, px, py, swirl_r, 0.045 * hf, 0.032 * hf, phase, rnd(i, 64))
            } else {
                (cx0, cy0, 0.0)
            };
            let pulse = 0.35 + 0.65 * (phase * (0.7 + 0.6 * rnd(i, 65)) + ph0).sin().powi(2);
            let col = if i % 2 == 0 { aqua } else { emerald };
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (0.006 + 0.006 * rnd(i, 66)) * hf,
                color: col,
                alpha: (0.28 + 0.16 * excite) * pulse,
                flare: 0.0,
                spike: 0.0,
            });
        }

        // 2. Mid-layer bioluminescent plankton with swimming wakes
        for i in 0..BIO_MID_COUNT {
            let ph0 = TAU * rnd(i, 70);
            let pos_at = |t: f32| {
                let y = (rnd(i, 71) - t * (0.024 + 0.020 * rnd(i, 72)) + 0.025 * (t * 0.8 + ph0).cos()).rem_euclid(1.0) * hf;
                let x = (rnd(i, 73) + t * (0.010 * (rnd(i, 74) - 0.5)) + 0.035 * (t * 0.65 + ph0 * 1.3).sin()).rem_euclid(1.0) * wf;
                (x, y)
            };
            let (cx0, cy0) = pos_at(phase);
            let (tx0, ty0) = pos_at(phase - 0.34);
            let (cx, cy, excite) = if self.pointer.active {
                cursor_swirl(cx0, cy0, px, py, swirl_r, 0.056 * hf, 0.038 * hf, phase, rnd(i, 75))
            } else {
                (cx0, cy0, 0.0)
            };
            let (tx, ty) = if (tx0 - cx0).abs() < 0.25 * wf && (ty0 - cy0).abs() < 0.25 * hf {
                (tx0 + (cx - cx0), ty0 + (cy - cy0))
            } else {
                (cx, cy + 16.0 * ks)
            };
            let pulse = 0.45 + 0.55 * (phase * (0.9 + 0.8 * rnd(i, 76)) + ph0).sin().powi(2);
            let col = if i % 3 == 0 { aqua } else { emerald };
            out.push(TileSprite::Line {
                ax: tx,
                ay: ty,
                bx: cx,
                by: cy,
                hw0: (0.7 * ks).max(0.55),
                hw1: (1.8 * ks).max(1.1),
                c0: col,
                c1: mint,
                a0: 0.0,
                a1: (0.58 + 0.22 * excite) * pulse,
                soft: true,
            });
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (0.0085 + 0.004 * rnd(i, 77)) * hf,
                color: col,
                alpha: (0.48 + 0.22 * excite) * pulse,
                flare: 0.0,
                spike: 0.0,
            });
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (1.8 * ks).max(1.1),
                color: mint,
                alpha: (0.90 * pulse + 0.2 * excite).min(1.0),
                flare: 0.0,
                spike: 0.0,
            });
        }

        // 3. Hero foreground bioluminescent organisms with silky bloom + wakes
        for i in 0..BIO_HERO_COUNT {
            let ph0 = TAU * rnd(i, 80);
            let pos_at = |t: f32| {
                let y = (rnd(i, 81) - t * (0.032 + 0.025 * rnd(i, 82)) + 0.030 * (t * 0.9 + ph0).sin()).rem_euclid(1.0) * hf;
                let x = (rnd(i, 83) + t * (0.016 * (rnd(i, 84) - 0.5)) + 0.042 * (t * 0.72 + ph0 * 1.4).cos()).rem_euclid(1.0) * wf;
                (x, y)
            };
            let (cx0, cy0) = pos_at(phase);
            let (tx0, ty0) = pos_at(phase - 0.42);
            let (cx, cy, excite) = if self.pointer.active {
                cursor_swirl(cx0, cy0, px, py, swirl_r, 0.065 * hf, 0.042 * hf, phase, rnd(i, 85))
            } else {
                (cx0, cy0, 0.0)
            };
            let (tx, ty) = if (tx0 - cx0).abs() < 0.25 * wf && (ty0 - cy0).abs() < 0.25 * hf {
                (tx0 + (cx - cx0), ty0 + (cy - cy0))
            } else {
                (cx, cy + 22.0 * ks)
            };
            let pulse = 0.55 + 0.45 * (phase * (1.1 + 0.9 * rnd(i, 86)) + ph0).sin().powi(2);
            let col = if i % 2 == 0 { emerald } else { aqua };
            out.push(TileSprite::Line {
                ax: tx,
                ay: ty,
                bx: cx,
                by: cy,
                hw0: (0.9 * ks).max(0.65),
                hw1: (2.5 * ks).max(1.3),
                c0: col,
                c1: mint,
                a0: 0.0,
                a1: (0.72 + 0.22 * excite) * pulse,
                soft: true,
            });
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (0.013 + 0.006 * rnd(i, 87)) * hf,
                color: col,
                alpha: (0.45 + 0.22 * excite) * pulse,
                flare: 0.0,
                spike: 0.0,
            });
            out.push(TileSprite::Glow {
                cx,
                cy,
                r: (2.6 * ks).max(1.5),
                color: mint,
                alpha: (0.95 * pulse + 0.2 * excite).min(1.0),
                flare: (6.0 * ks).max(3.0),
                spike: (0.45 * ks).max(0.4),
            });
        }
        out
    }

    pub fn render_bgra(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32) {
        let _ = self.render_bgra_dirty(dst, w, h, phase, false);
    }

    pub fn render_bgra_dirty(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, incremental: bool) -> LiveDirty {
        let (iw, ih) = (w as usize, h as usize);
        if iw == 0 || ih == 0 || dst.len() < iw * ih * 4 {
            return LiveDirty::Full;
        }
        let key = self.core.key_for(w, h, phase);
        let stops = Self::ocean_stops(key);
        self.core.ensure_backdrop(key, &|y, acc| {
            let base = gradient(&stops, (y as f32 + 0.5) / ih as f32);
            acc.fill(base);
        });

        let caustic_end = ((BIO_CAUSTIC_END * ih as f32).round() as usize).clamp(1, ih);
        if self.top_sky_key != Some(key) || self.top_sky_q8.len() != caustic_end {
            self.top_sky_key = Some(key);
            self.top_sky_q8 = (0..caustic_end)
                .map(|y| {
                    let c = gradient(&stops, (y as f32 + 0.5) / ih as f32);
                    [
                        (c[0] * 256.0).round() as i32,
                        (c[1] * 256.0).round() as i32,
                        (c[2] * 256.0).round() as i32,
                    ]
                })
                .collect();
        }

        // 1-D diagonal caustic shaft profile evaluated via fast SinWalk (seamless on TAU waves).
        let tilt = 0.36f32;
        let tilt_q16 = (tilt * 65536.0).round() as i64;
        let u_len = iw + ((caustic_end as f32 * tilt).ceil() as usize) + 12;
        let tau = std::f64::consts::TAU;
        let hf = ih as f64;
        let ph = f64::from(phase);
        let mut s1 = SinWalk::new(ph * 0.72, tau / (0.145 * hf));
        let mut s2 = SinWalk::new(-ph * 0.53 + 1.2, tau / (0.091 * hf));
        let mut s3 = SinWalk::new(ph * 1.15 + 2.7, tau / (0.056 * hf));
        let mut s4 = SinWalk::new(-ph * 0.31 + 0.8, tau / (0.28 * hf));
        let mut caustic_u_q10 = Vec::with_capacity(u_len);
        for u in 0..u_len {
            let n = |v: f64| (0.5 + 0.5 * v) as f32;
            let (a, b, c, env) = (n(s1.next()), n(s2.next()), n(s3.next()), n(s4.next()));
            let raw = 0.42 * a + 0.34 * b + 0.24 * c;
            let beam = raw.powf(2.6) * (0.45 + 0.55 * env);
            let n_mod = 0.75 + 0.25 * noise1(u as f64 / (0.16 * hf) + ph * 0.08, 91);
            caustic_u_q10.push(((beam * n_mod * 1024.0).round() as i32).clamp(0, 1280));
        }

        // Depth falloff per row (Q8 brightness of the caustic ray colour).
        let shue = sprite_hue(self.core.color, phase);
        let ray_col = Self::theme_colors(self.core.color, self.core.accent, &shue)[0];
        let ray_q8 = [
            (ray_col[0] * 256.0).round() as i32,
            (ray_col[1] * 256.0).round() as i32,
            (ray_col[2] * 256.0).round() as i32,
        ];
        let mut depth_q8 = Vec::with_capacity(caustic_end);
        for y in 0..caustic_end {
            let yf = y as f32 / ih as f32;
            let env = exp_neg(yf / 0.34) * (1.0 - smoothstep(0.50, BIO_CAUSTIC_END, yf));
            // Gentle horizontal shimmer along the water column.
            let shim = 0.88 + 0.12 * (yf * 11.0 - phase * 0.9).sin();
            depth_q8.push(((env * shim * 0.46 * 256.0).round() as i32).clamp(0, 256));
        }

        let top_sky_q8 = &self.top_sky_q8;
        let caustic_u = &caustic_u_q10;
        let depth_ref = &depth_q8;
        let stride = iw * 4;
        let top_overlay = |y0: usize, _y1: usize, chunk: &mut [u8]| {
            let mut scratch = Vec::new();
            let rr = ray_q8[0];
            let rg = ray_q8[1];
            let rb = ray_q8[2];
            for (dy, row) in chunk.chunks_exact_mut(stride).enumerate() {
                let y = y0 + dy;
                let sq = top_sky_q8[y];
                let dq = depth_ref[y];
                let shift = ((y as i64 * tilt_q16) >> 16) as usize;
                let cu = &caustic_u[shift..shift + iw];
                let dith = [
                    bayer_q8(0, y) + 128,
                    bayer_q8(1, y) + 128,
                    bayer_q8(2, y) + 128,
                    bayer_q8(3, y) + 128,
                ];
                let (sr, sg, sb) = (sq[0], sq[1], sq[2]);
                let n4 = iw / 4 * 4;
                with_row_px(row, &mut scratch, |out| {
                    for (o, cv4) in out[..n4].as_chunks_mut::<4>().0.iter_mut().zip(cu[..n4].as_chunks::<4>().0) {
                        for idx in 0..4 {
                            let k = (dq * cv4[idx]) >> 10;
                            let r = sr + ((rr * k) >> 8);
                            let g = sg + ((rg * k) >> 8);
                            let b = sb + ((rb * k) >> 8);
                            let cr = ((r + dith[idx]) >> 8).clamp(0, 255) as u32;
                            let cg = ((g + dith[idx]) >> 8).clamp(0, 255) as u32;
                            let cb = ((b + dith[idx]) >> 8).clamp(0, 255) as u32;
                            o[idx] = 0xFF00_0000 | (cr << 16) | (cg << 8) | cb;
                        }
                    }
                    for x in n4..iw {
                        let k = (dq * cu[x]) >> 10;
                        let r = sr + ((rr * k) >> 8);
                        let g = sg + ((rg * k) >> 8);
                        let b = sb + ((rb * k) >> 8);
                        out[x] = pack_dithered_q8(r, g, b, x, y);
                    }
                });
            }
        };

        let sprites = self.sprites(w, h, phase);
        self.core.render_with_tiles(dst, w, h, &sprites, incremental, (0, caustic_end), Some(&top_overlay))
    }
}

// ---------------------------------------------------------------------------
// Scene 4: Digital Rain Emerald (`digital-rain`)
// ---------------------------------------------------------------------------

const GLYPH_COUNT: usize = 36;
const RAIN_BACKDROP: [(f32, u32); 3] = [(0.0, 0x020704), (0.5, 0x030e08), (1.0, 0x020805)];

/// Crisp geometric stroke segments in normalized `[0, 1] x [0, 1]` for 36 procedural cipher glyphs.
const GLYPH_STROKES: [&[[f32; 4]]; GLYPH_COUNT] = [
    &[[0.22, 0.22, 0.78, 0.22], [0.50, 0.22, 0.50, 0.80], [0.24, 0.52, 0.76, 0.52]],
    &[[0.25, 0.20, 0.75, 0.20], [0.75, 0.20, 0.75, 0.78], [0.36, 0.78, 0.75, 0.78]],
    &[[0.24, 0.22, 0.24, 0.80], [0.24, 0.22, 0.76, 0.22], [0.55, 0.48, 0.78, 0.80]],
    &[[0.20, 0.34, 0.80, 0.34], [0.38, 0.18, 0.38, 0.78], [0.66, 0.18, 0.66, 0.56], [0.38, 0.78, 0.76, 0.56]],
    &[[0.22, 0.22, 0.78, 0.22], [0.50, 0.22, 0.24, 0.80], [0.50, 0.52, 0.76, 0.80]],
    &[[0.24, 0.22, 0.76, 0.22], [0.24, 0.50, 0.76, 0.50], [0.24, 0.78, 0.76, 0.78], [0.76, 0.22, 0.76, 0.66]],
    &[[0.26, 0.18, 0.26, 0.82], [0.26, 0.44, 0.74, 0.60]],
    &[[0.20, 0.26, 0.80, 0.26], [0.50, 0.26, 0.50, 0.80], [0.26, 0.80, 0.74, 0.62]],
    &[[0.30, 0.20, 0.30, 0.62], [0.70, 0.20, 0.70, 0.78], [0.32, 0.82, 0.70, 0.66]],
    &[[0.22, 0.24, 0.76, 0.24], [0.76, 0.24, 0.28, 0.78], [0.54, 0.54, 0.80, 0.78]],
    &[[0.20, 0.28, 0.78, 0.28], [0.50, 0.16, 0.50, 0.56], [0.28, 0.78, 0.74, 0.48]],
    &[[0.24, 0.18, 0.76, 0.40], [0.24, 0.56, 0.76, 0.78], [0.48, 0.20, 0.48, 0.80]],
    &[[0.22, 0.22, 0.78, 0.22], [0.78, 0.22, 0.22, 0.78], [0.22, 0.78, 0.78, 0.78]],
    &[[0.24, 0.20, 0.24, 0.78], [0.52, 0.20, 0.52, 0.78], [0.76, 0.20, 0.76, 0.66]],
    &[[0.24, 0.24, 0.76, 0.24], [0.24, 0.52, 0.76, 0.52], [0.42, 0.24, 0.26, 0.80], [0.68, 0.52, 0.68, 0.80]],
    &[[0.22, 0.38, 0.78, 0.38], [0.50, 0.18, 0.50, 0.82], [0.26, 0.18, 0.34, 0.28], [0.66, 0.18, 0.74, 0.28]],
    &[[0.24, 0.22, 0.76, 0.22], [0.50, 0.22, 0.50, 0.78], [0.20, 0.78, 0.80, 0.78]],
    &[[0.24, 0.22, 0.76, 0.22], [0.24, 0.22, 0.24, 0.54], [0.24, 0.54, 0.76, 0.54], [0.76, 0.34, 0.76, 0.80]],
    &[[0.22, 0.24, 0.40, 0.40], [0.22, 0.78, 0.78, 0.26]],
    &[[0.22, 0.24, 0.42, 0.44], [0.22, 0.52, 0.42, 0.66], [0.28, 0.82, 0.78, 0.36]],
    &[[0.22, 0.30, 0.78, 0.30], [0.34, 0.18, 0.34, 0.72], [0.68, 0.18, 0.68, 0.80], [0.34, 0.72, 0.60, 0.72]],
    &[[0.24, 0.22, 0.76, 0.22], [0.76, 0.22, 0.50, 0.78], [0.32, 0.48, 0.60, 0.48]],
    &[[0.20, 0.36, 0.78, 0.24], [0.46, 0.18, 0.46, 0.80], [0.46, 0.48, 0.76, 0.66]],
    &[[0.24, 0.20, 0.24, 0.78], [0.24, 0.78, 0.76, 0.44]],
    &[[0.22, 0.26, 0.76, 0.26], [0.48, 0.26, 0.24, 0.78], [0.74, 0.20, 0.74, 0.78]],
    &[[0.26, 0.20, 0.76, 0.20], [0.26, 0.20, 0.26, 0.78], [0.76, 0.20, 0.50, 0.78]],
    &[[0.22, 0.28, 0.78, 0.28], [0.22, 0.56, 0.78, 0.56], [0.50, 0.18, 0.50, 0.82]],
    &[[0.26, 0.20, 0.74, 0.50], [0.74, 0.50, 0.26, 0.80], [0.52, 0.20, 0.76, 0.20]],
    &[[0.24, 0.24, 0.76, 0.24], [0.24, 0.24, 0.24, 0.78], [0.54, 0.44, 0.78, 0.44], [0.78, 0.44, 0.78, 0.78]],
    &[[0.24, 0.20, 0.76, 0.20], [0.50, 0.20, 0.24, 0.52], [0.50, 0.20, 0.76, 0.52], [0.50, 0.52, 0.50, 0.82]],
    &[[0.24, 0.22, 0.76, 0.22], [0.24, 0.50, 0.76, 0.50], [0.24, 0.22, 0.24, 0.78], [0.46, 0.78, 0.78, 0.78]],
    &[[0.22, 0.34, 0.78, 0.34], [0.50, 0.18, 0.50, 0.80], [0.28, 0.58, 0.42, 0.74], [0.72, 0.58, 0.58, 0.74]],
    &[[0.22, 0.22, 0.50, 0.50], [0.78, 0.22, 0.50, 0.50], [0.50, 0.50, 0.50, 0.82]],
    &[[0.26, 0.22, 0.74, 0.22], [0.26, 0.78, 0.74, 0.78], [0.36, 0.22, 0.64, 0.78]],
    &[[0.24, 0.24, 0.76, 0.24], [0.50, 0.24, 0.50, 0.78], [0.26, 0.50, 0.74, 0.78]],
    &[[0.28, 0.20, 0.28, 0.80], [0.68, 0.20, 0.68, 0.80], [0.28, 0.48, 0.68, 0.48]],
];

#[derive(Clone)]
struct GlyphAtlas {
    col_w: usize,
    cell_h: usize,
    /// `GLYPH_COUNT` crisp core alpha maps (`col_w * cell_h` each, `0..=255`).
    core: Vec<u8>,
    /// Subtle tight phosphor glow alpha map around the glyph strokes (`col_w * cell_h` each).
    glow: Vec<u8>,
}

impl GlyphAtlas {
    fn build(col_w: usize, cell_h: usize) -> Self {
        let cell_px = col_w * cell_h;
        let mut core = vec![0u8; GLYPH_COUNT * cell_px];
        let mut glow = vec![0u8; GLYPH_COUNT * cell_px];
        let (wf, hf) = (col_w as f32, cell_h as f32);
        let stroke_hw = (col_w as f32 * 0.088).max(0.85);
        let glow_sig = (col_w as f32 * 0.21).max(1.8);
        let inv_2s2 = 1.0 / (2.0 * glow_sig * glow_sig);

        for (gi, segs) in GLYPH_STROKES.iter().enumerate() {
            let off = gi * cell_px;
            for y in 0..cell_h {
                let py = y as f32 + 0.5;
                for x in 0..col_w {
                    let px = x as f32 + 0.5;
                    let mut min_d2 = f32::MAX;
                    for &[axn, ayn, bxn, byn] in *segs {
                        let (ax, ay) = (axn * wf, ayn * hf);
                        let (bx, by) = (bxn * wf, byn * hf);
                        let (dx, dy) = (bx - ax, by - ay);
                        let len2 = (dx * dx + dy * dy).max(1e-4);
                        let t = (((px - ax) * dx + (py - ay) * dy) / len2).clamp(0.0, 1.0);
                        let ex = px - (ax + dx * t);
                        let ey = py - (ay + dy * t);
                        min_d2 = min_d2.min(ex * ex + ey * ey);
                    }
                    let d = min_d2.sqrt();
                    let cov = (stroke_hw + 0.5 - d).clamp(0.0, 1.0);
                    let gl = exp_neg(min_d2 * inv_2s2) * 0.45;
                    core[off + y * col_w + x] = (cov * 255.0).round() as u8;
                    glow[off + y * col_w + x] = (gl * 255.0).round() as u8;
                }
            }
        }
        Self { col_w, cell_h, core, glow }
    }
}

#[derive(Clone, Copy)]
struct RainColumn {
    x0: usize,
    x1: usize,
    /// Two staggered vertical streams: `(start_offset_rows, speed_rows_per_phase, tail_rows, depth_scale)`.
    streams: [(f32, f32, usize, f32); 2],
}

pub struct DigitalRainEngine {
    key: Option<BackdropKey>,
    backdrop: Vec<u8>,
    backdrop_q8: Vec<[i32; 3]>,
    atlas: Option<GlyphAtlas>,
    cols: Vec<RainColumn>,
    n_rows: usize,
    prev_ranges: Vec<(i32, i32)>,
    color: LiveColor,
    accent: [u8; 3],
}

impl Default for DigitalRainEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl DigitalRainEngine {
    pub fn new() -> Self {
        Self {
            key: None,
            backdrop: Vec::new(),
            backdrop_q8: Vec::new(),
            atlas: None,
            cols: Vec::new(),
            n_rows: 0,
            prev_ranges: Vec::new(),
            color: LiveColor::Default,
            accent: [0, 120, 215],
        }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.color = color;
        self.accent = accent;
    }

    fn key_for(&self, w: u32, h: u32, phase: f32) -> BackdropKey {
        BackdropKey {
            w,
            h,
            color: self.color,
            accent: if self.color == LiveColor::Accent { self.accent } else { [0; 3] },
            hue_step: hue_step(self.color, phase),
        }
    }

    fn theme_colors(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 3] {
        // [head_white, bright_emerald, deep_tail]
        match theme_tones(color, accent) {
            Some(t) => [
                mix(t.core, [255.0, 255.0, 255.0], 0.72),
                t.glow,
                palette::scale(t.second, 0.75),
            ],
            None => [
                hex(0xf0fff7),
                hex(0x20ff88),
                hex(0x098c46),
            ]
            .map(|c| hue_rot(c, hue)),
        }
    }

    fn ensure_backdrop(&mut self, key: BackdropKey) {
        if self.key == Some(key) && self.backdrop.len() == (key.w * key.h * 4) as usize {
            return;
        }
        self.key = Some(key);
        let (iw, ih) = (key.w as usize, key.h as usize);
        let stride = iw * 4;
        self.backdrop.clear();
        self.backdrop.resize(stride * ih, 255);
        self.backdrop_q8.clear();
        self.backdrop_q8.resize(ih, [0; 3]);

        let col_w = ((iw as f32 / 128.0).round() as usize).clamp(8, 30);
        let cell_h = ((col_w as f32 * 1.34).round() as usize).clamp(11, 40);
        if self.atlas.as_ref().is_none_or(|a| a.col_w != col_w || a.cell_h != cell_h) {
            self.atlas = Some(GlyphAtlas::build(col_w, cell_h));
        }

        let n_cols = iw.div_ceil(col_w);
        self.n_rows = ih.div_ceil(cell_h);
        self.cols = (0..n_cols)
            .map(|c| {
                let ci = c as u32;
                let x0 = c * col_w;
                let x1 = ((c + 1) * col_w).min(iw);
                let tail0 = 13 + (hash32(ci ^ 0x11) % 13) as usize;
                let tail1 = 10 + (hash32(ci ^ 0x29) % 11) as usize;
                let period0 = (self.n_rows + tail0 + 8) as f32;
                let period1 = (self.n_rows + tail1 + 10) as f32;
                // Integer cycles over 1000 phase units for clean wraps.
                let cyc0 = (22.0 + 26.0 * rnd(ci, 10)).round();
                let cyc1 = (16.0 + 18.0 * rnd(ci, 11)).round();
                RainColumn {
                    x0,
                    x1,
                    streams: [
                        (rnd(ci, 12) * period0, cyc0 * period0 / 1000.0, tail0, 1.0),
                        (rnd(ci, 13) * period1, cyc1 * period1 / 1000.0, tail1, 0.52),
                    ],
                }
            })
            .collect();
        self.prev_ranges.clear();
        self.prev_ranges.resize(n_cols, (0, 0));

        let bh = step_hue(key.color, key.hue_step);
        let tones = theme_tones(key.color, key.accent);
        let stops: Vec<(f32, Rgb)> = RAIN_BACKDROP
            .iter()
            .map(|&(p, c)| {
                let c = hex(c);
                let themed = match &tones {
                    Some(tn) => mix(c, with_luma(tn.second, luma(c)), 0.55),
                    None => hue_rot(c, &bh),
                };
                (p, themed)
            })
            .collect();

        for y in 0..ih {
            let c = gradient(&stops, (y as f32 + 0.5) / ih as f32);
            self.backdrop_q8[y] = [
                (c[0] * 256.0).round() as i32,
                (c[1] * 256.0).round() as i32,
                (c[2] * 256.0).round() as i32,
            ];
            let q = self.backdrop_q8[y];
            let pat: [u32; 4] = std::array::from_fn(|k| pack_dithered_q8(q[0], q[1], q[2], k, y));
            let row = &mut self.backdrop[y * stride..(y + 1) * stride];
            let mut scratch = Vec::new();
            with_row_px(row, &mut scratch, |out| {
                for ch in out.chunks_mut(4) {
                    ch.copy_from_slice(&pat[..ch.len()]);
                }
            });
        }
    }

    pub fn render_bgra(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32) {
        let _ = self.render_bgra_dirty(dst, w, h, phase, false);
    }

    pub fn render_bgra_dirty(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, incremental: bool) -> LiveDirty {
        let (iw, ih) = (w as usize, h as usize);
        if iw == 0 || ih == 0 || dst.len() < iw * ih * 4 {
            return LiveDirty::Full;
        }
        let key = self.key_for(w, h, phase);
        self.ensure_backdrop(key);

        let inc = incremental && self.prev_ranges.iter().any(|&(a, b)| b > a);
        let atlas = self.atlas.as_ref().expect("atlas built");
        let (col_w, cell_h, n_rows) = (atlas.col_w, atlas.cell_h, self.n_rows);
        let cell_px = col_w * cell_h;
        let stride = iw * 4;

        let shue = sprite_hue(self.color, phase);
        let [head_col, mid_col, tail_col] = Self::theme_colors(self.color, self.accent, &shue);
        let to_levels = |c: Rgb| [c[0].round() as i32, c[1].round() as i32, c[2].round() as i32];
        let hc = to_levels(head_col);
        let mc = to_levels(mid_col);
        let tc = to_levels(tail_col);

        // Compute active row span `[y_min, y_max)` and head positions per column.
        struct ActiveCell {
            row: usize,
            glyph: usize,
            is_head: bool,
            /// Brightness Q8 `[0..256]`.
            bright_q8: i32,
        }
        let mut col_cells: Vec<Vec<ActiveCell>> = Vec::with_capacity(self.cols.len());
        let mut cur_ranges = Vec::with_capacity(self.cols.len());
        let mut dirty_rects = Vec::new();
        let mut dirty_px = 0i64;
        let tick = (phase * 2.8) as u32;

        for (ci, col) in self.cols.iter().enumerate() {
            let mut cells: Vec<ActiveCell> = Vec::with_capacity(32);
            let mut ymin = ih as i32;
            let mut ymax = 0i32;

            for (si, &(off, speed, tail, depth_scale)) in col.streams.iter().enumerate() {
                let period = (n_rows + tail + 8 + si * 2) as f32;
                let head_f = (off + phase * speed).rem_euclid(period);
                let head_r = head_f.floor() as i32;
                let sub = head_f - head_f.floor();
                let start_r = (head_r - tail as i32).max(0);
                let end_r = head_r.min(n_rows as i32 - 1);
                if start_r <= end_r {
                    ymin = ymin.min(start_r * cell_h as i32);
                    ymax = ymax.max(((end_r + 1) * cell_h as i32).min(ih as i32));
                }
                for r in start_r..=end_r {
                    let dist = (head_r - r) as f32 + sub;
                    let is_head = r == head_r;
                    let decay = if is_head {
                        1.0
                    } else {
                        exp_neg((dist / (tail as f32 * 0.56)) * 1.45)
                    };
                    let b_q8 = (decay * depth_scale * 256.0).round() as i32;
                    if b_q8 < 8 {
                        continue;
                    }
                    let ru = r as u32;
                    let mut seed = hash32((ci as u32).wrapping_mul(0x9e37) ^ ru.wrapping_mul(0x85eb) ^ (si as u32 * 71));
                    if (seed & 7) == 0 {
                        seed = hash32(seed ^ tick);
                    }
                    let glyph = (seed as usize) % GLYPH_COUNT;
                    let cand = ActiveCell { row: r as usize, glyph, is_head, bright_q8: b_q8 };
                    if let Some(existing) = cells.iter_mut().find(|c| c.row == cand.row) {
                        if (cand.is_head && !existing.is_head) || (cand.is_head == existing.is_head && cand.bright_q8 > existing.bright_q8) {
                            *existing = cand;
                        }
                    } else {
                        cells.push(cand);
                    }
                }
            }
            let cur_r = if ymin < ymax { (ymin, ymax) } else { (0, 0) };
            cur_ranges.push(cur_r);
            if inc {
                let prev_r = self.prev_ranges[ci];
                let (ua, ub) = match (prev_r.1 > prev_r.0, cur_r.1 > cur_r.0) {
                    (true, true) => (prev_r.0.min(cur_r.0), prev_r.1.max(cur_r.1)),
                    (true, false) => prev_r,
                    (false, true) => cur_r,
                    (false, false) => (0, 0),
                };
                if ub > ua {
                    let r = DirtyRect { x0: col.x0 as i32, y0: ua, x1: col.x1 as i32, y1: ub };
                    dirty_px += i64::from(r.x1 - r.x0) * i64::from(r.y1 - r.y0);
                    dirty_rects.push(r);
                }
            }
            col_cells.push(cells);
        }

        // Partition by columns across `live_pool()` so each worker owns strictly disjoint X slices?
        // Actually row-strips via `split_rows` keep `&mut dst` cleanly non-overlapping per worker!
        let work = if inc { dirty_px } else { (iw * ih) as i64 };
        let pool = live_pool();
        let parts = if work < POOL_MIN_PX || ih < 128 { 1 } else { pool.workers().min(ih / 32).max(1) };
        let per = ih.div_ceil(parts);
        let spans: Vec<(usize, usize)> = (0..parts).map(|i| (i * per, ((i + 1) * per).min(ih))).filter(|s| s.0 < s.1).collect();

        let backdrop = &self.backdrop;
        let backdrop_q8 = &self.backdrop_q8;
        let cols = &self.cols;
        let prev_ranges = &self.prev_ranges;
        let cur_ranges_ref = &cur_ranges;
        let col_cells_ref = &col_cells;
        let jobs = split_rows(&mut dst[..ih * stride], stride, &spans);

        let job = |pi: usize| {
            let mut g = lock(&jobs[pi]);
            let (cy0, cy1, ref mut chunk) = *g;
            if !inc {
                chunk.copy_from_slice(&backdrop[cy0 * stride..cy1 * stride]);
            } else {
                // Restore only dirty row intervals per column.
                for (ci, col) in cols.iter().enumerate() {
                    let pr = prev_ranges[ci];
                    let cr = cur_ranges_ref[ci];
                    let (ua, ub) = match (pr.1 > pr.0, cr.1 > cr.0) {
                        (true, true) => (pr.0.min(cr.0), pr.1.max(cr.1)),
                        (true, false) => pr,
                        (false, true) => cr,
                        (false, false) => continue,
                    };
                    let ya = (ua as usize).max(cy0);
                    let yb = (ub as usize).min(cy1);
                    if ya >= yb {
                        continue;
                    }
                    let xa = col.x0 * 4;
                    let xb = col.x1 * 4;
                    for y in ya..yb {
                        let dsto = (y - cy0) * stride;
                        let srco = y * stride;
                        chunk[dsto + xa..dsto + xb].copy_from_slice(&backdrop[srco + xa..srco + xb]);
                    }
                }
            }

            // Stamp lit glyphs intersecting `[cy0, cy1)`.
            for (ci, col) in cols.iter().enumerate() {
                let cw = col.x1 - col.x0;
                for cell in &col_cells_ref[ci] {
                    let ry0 = cell.row * cell_h;
                    let ry1 = ((cell.row + 1) * cell_h).min(ih);
                    let ya = ry0.max(cy0);
                    let yb = ry1.min(cy1);
                    if ya >= yb {
                        continue;
                    }
                    let goff = cell.glyph * cell_px;
                    let bq = cell.bright_q8;
                    let (cr, cg, cb) = if cell.is_head {
                        (hc[0], hc[1], hc[2])
                    } else {
                        let t = bq.clamp(0, 256);
                        (
                            tc[0] + (((mc[0] - tc[0]) * t) >> 8),
                            tc[1] + (((mc[1] - tc[1]) * t) >> 8),
                            tc[2] + (((mc[2] - tc[2]) * t) >> 8),
                        )
                    };
                    let scale = if cell.is_head { 256 } else { bq };
                    for y in ya..yb {
                        let gy = y - ry0;
                        let bq_row = backdrop_q8[y];
                        let core_row = &atlas.core[goff + gy * col_w..goff + gy * col_w + cw];
                        let glow_row = &atlas.glow[goff + gy * col_w..goff + gy * col_w + cw];
                        let row_bytes = &mut chunk[(y - cy0) * stride + col.x0 * 4..(y - cy0) * stride + col.x1 * 4];
                        for dx in 0..cw {
                            let ca = i32::from(core_row[dx]);
                            let ga = i32::from(glow_row[dx]);
                            if ca == 0 && (!cell.is_head || ga == 0) {
                                continue;
                            }
                            let a = ((ca * scale) >> 8) + if cell.is_head { (ga * 72) >> 8 } else { 0 };
                            if a <= 0 {
                                continue;
                            }
                            let a = a.min(255);
                            let px = col.x0 + dx;
                            let r = bq_row[0] + cr * a;
                            let gr = bq_row[1] + cg * a;
                            let b = bq_row[2] + cb * a;
                            let p = pack_dithered_q8(r, gr, b, px, y);
                            row_bytes[dx * 4..dx * 4 + 4].copy_from_slice(&p.to_le_bytes());
                        }
                    }
                }
            }
        };
        if jobs.len() == 1 {
            job(0);
        } else {
            pool.run(jobs.len(), &job);
        }
        drop(jobs);

        self.prev_ranges = cur_ranges;
        if inc {
            LiveDirty::Rects(dirty_rects)
        } else {
            LiveDirty::Full
        }
    }
}

// ---------------------------------------------------------------------------
// Scene 5: Real Astronomical Night Sky & Zodiac Constellations (`constellation`)
// ---------------------------------------------------------------------------

const CONST_SKY: [(f32, u32); 3] = [(0.0, 0x02050f), (0.5, 0x060d22), (1.0, 0x0a1632)];
const CONST_BG_STARS: u32 = 520;
const RIPPLE_LIFE: f32 = 1.65;
const MAX_RIPPLES: usize = 8;

#[derive(Clone, Copy)]
struct CursorRipple {
    x: f32,
    y: f32,
    birth_phase: f32,
}

pub struct ConstellationEngine {
    core: TileCore,
    pointer: PointerState,
    ripples: Vec<CursorRipple>,
    last_ripple_pos: Option<(f32, f32)>,
}

impl Default for ConstellationEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl ConstellationEngine {
    pub fn new() -> Self {
        Self {
            core: TileCore::new(),
            pointer: PointerState::default(),
            ripples: Vec::new(),
            last_ripple_pos: None,
        }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.core.color = color;
        self.core.accent = accent;
    }

    pub fn set_pointer(&mut self, x: f32, y: f32, active: bool) {
        self.pointer.set(x, y, active);
        if !active {
            self.last_ripple_pos = None;
        }
    }

    fn theme_colors(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 5] {
        // [line_base, line_active, core_white, ripple_neon, m42_nebula]
        match theme_tones(color, accent) {
            Some(t) => [
                mix(t.second, [140.0, 175.0, 225.0], 0.35),
                t.glow,
                mix(t.core, [255.0, 255.0, 255.0], 0.58),
                t.core,
                mix(t.second, t.glow, 0.5),
            ],
            None => [
                hex(0x3a6aa8),
                hex(0x6ebfff),
                hex(0xf4f8ff),
                hex(0x7aaeff),
                hex(0xd26cb8),
            ]
            .map(|c| hue_rot(c, hue)),
        }
    }

    fn backdrop_row(
        y: usize,
        acc: &mut [Rgb],
        w: u32,
        h: u32,
        sky: &[(f32, Rgb)],
        nebula_cols: (Rgb, Rgb),
        bg_stars: &[(f32, f32, f32, Rgb)],
    ) {
        let (nebula, galactic_core) = nebula_cols;
        let (wf, hf) = (w as f32, h as f32);
        let py = y as f32 + 0.5;
        let yf = py / hf;
        let base = gradient(sky, yf);
        // Subtle diagonal Milky Way stardust band sweeping from Scorpius/Sagittarius up through Cygnus/Cassiopeia.
        for (x, dst) in acc.iter_mut().enumerate() {
            let xn = (x as f32 + 0.5) / wf;
            let u = (xn - 0.58) * 0.78 + (yf - 0.45) * 0.62;
            let v = (xn - 0.58) * 0.62 - (yf - 0.45) * 0.78;
            let band = exp_neg(u * u * 16.0);
            let dust_rift = 1.0 - 0.36 * exp_neg((u - 0.012 * (v * 8.0).sin()).powi(2) * 180.0);
            let cloud = 0.76 + 0.14 * (v * 9.5 + u * 6.0).sin() + 0.10 * (v * 17.0 - u * 11.0).cos();
            let mw = 0.22 * band * dust_rift * cloud;
            let core_d2 = ((xn - 0.38) / 0.22).powi(2) + ((yf - 0.82) / 0.24).powi(2);
            let gc = 0.16 * exp_neg(core_d2 * 1.4);
            let mut c = if mw > 0.002 { screen(base, palette::scale(nebula, mw)) } else { base };
            if gc > 0.002 {
                c = screen(c, palette::scale(galactic_core, gc));
            }
            *dst = c;
        }
        for &(sx, sy, lum, scol) in bg_stars {
            let sdy = py - sy;
            if sdy.abs() > 1.7 {
                continue;
            }
            let xa = (sx - 1.7).floor().max(0.0) as usize;
            let xb = ((sx + 1.7).ceil() as usize).min(w as usize);
            for (x, p) in acc.iter_mut().enumerate().take(xb).skip(xa) {
                let sdx = x as f32 + 0.5 - sx;
                let v = exp_neg((sdx * sdx + sdy * sdy) * 2.4) * lum;
                if v > 0.003 {
                    *p = mix(*p, scol, v.min(1.0));
                }
            }
        }
    }

    fn update_ripples(&mut self, phase: f32) {
        self.ripples.retain(|r| {
            let age = (phase - r.birth_phase).rem_euclid(1000.0);
            (0.0..=RIPPLE_LIFE).contains(&age)
        });
        if self.pointer.active {
            let cur = (self.pointer.x, self.pointer.y);
            match self.last_ripple_pos {
                Some((lx, ly)) => {
                    let dist = ((cur.0 - lx).powi(2) + (cur.1 - ly).powi(2)).sqrt();
                    if dist >= 0.025 {
                        if self.ripples.len() >= MAX_RIPPLES {
                            self.ripples.remove(0);
                        }
                        self.ripples.push(CursorRipple { x: cur.0, y: cur.1, birth_phase: phase });
                        self.last_ripple_pos = Some(cur);
                    }
                }
                None => {
                    self.last_ripple_pos = Some(cur);
                }
            }
        }
    }

    fn sprites(&self, w: u32, h: u32, phase: f32) -> Vec<TileSprite> {
        let (wf, hf) = (w as f32, h as f32);
        let s = hf / 1080.0;
        let ks = s.sqrt();
        let hue = sprite_hue(self.core.color, phase);
        let tones = theme_tones(self.core.color, self.core.accent);
        let [line_base, line_active, core_white, ripple_neon, m42_col] =
            Self::theme_colors(self.core.color, self.core.accent, &hue);

        // Gentle, serene celestial sidereal drift (exact 1000-phase loop, rigid per-constellation so shapes stay pure).
        let drift_a = phase * TAU / 1000.0 * 2.0;
        let drift_x = 0.0038 * wf * drift_a.sin();
        let drift_y = 0.0028 * hf * drift_a.cos();

        let (px, py) = (self.pointer.x * wf, self.pointer.y * hf);
        let hover_r = 0.19 * hf;
        let mut out = Vec::with_capacity(620);

        // Pre-allocate scratch buffer for projected stars of one constellation.
        let mut pts: Vec<(f32, f32)> = Vec::with_capacity(24);
        let mut star_id: u32 = 0;

        // Collect all projected stars for subtle cursor star-links & crisp top-layer rendering.
        struct RenderStar {
            x: f32,
            y: f32,
            mag: f32,
            core_col: Rgb,
            halo_col: Rgb,
            lum: f32,
            excite: f32,
            is_hero: bool,
        }
        let mut all_stars: Vec<RenderStar> = Vec::with_capacity(170);

        for c in SKY_CONSTELLATIONS {
            pts.clear();
            let mut min_dist2 = f32::MAX;
            for star in c.stars {
                let (sx, sy) = c.project_star(star, wf, hf);
                let x = sx + drift_x;
                let y = sy + drift_y;
                pts.push((x, y));
                if self.pointer.active {
                    let dx = px - x;
                    let dy = py - y;
                    min_dist2 = min_dist2.min(dx * dx + dy * dy);
                }
            }

            let excite_c = if self.pointer.active {
                let d = min_dist2.sqrt();
                smoothstep(hover_r, 0.015 * hf, d)
            } else {
                0.0
            };

            // Deep-sky nebula glows anchored to real astronomical objects:
            // 1) M42 Orion Nebula (at Orion index 9 = Theta1 Ori)
            if c.name == "Orion" && pts.len() > 9 {
                let (nx, ny) = pts[9];
                let pulse = 0.88 + 0.12 * (phase * 1.1).sin();
                out.push(TileSprite::Glow {
                    cx: nx,
                    cy: ny,
                    r: (0.017 + 0.005 * excite_c) * hf,
                    color: m42_col,
                    alpha: (0.30 + 0.20 * excite_c) * pulse,
                    flare: 0.0,
                    spike: 0.0,
                });
                out.push(TileSprite::Glow {
                    cx: nx,
                    cy: ny,
                    r: (0.008 + 0.003 * excite_c) * hf,
                    color: mix(line_active, core_white, 0.45),
                    alpha: (0.36 + 0.20 * excite_c) * pulse,
                    flare: 0.0,
                    spike: 0.0,
                });
            }
            // 2) M45 Pleiades reflection nebula in Taurus (centered on Alcyone = index 10)
            if c.name == "Taurus" && pts.len() > 10 {
                let (mx, my) = pts[10];
                let pleiades_col = match &tones {
                    Some(t) => mix(t.glow, core_white, 0.35),
                    None => hue_rot(hex(0x6ab8ff), &hue),
                };
                out.push(TileSprite::Glow {
                    cx: mx,
                    cy: my,
                    r: (0.018 + 0.004 * excite_c) * hf,
                    color: pleiades_col,
                    alpha: 0.25 + 0.16 * excite_c,
                    flare: 0.0,
                    spike: 0.0,
                });
            }

            // Draw gossamer planetarium hairline edges with a breathing gap around each star jewel.
            let base_hw = if c.is_hero { (0.34 * ks).max(0.24) } else { (0.26 * ks).max(0.20) };
            for (ei, &(ia, ib)) in c.edges.iter().enumerate() {
                let (ax0, ay0) = pts[ia];
                let (bx0, by0) = pts[ib];
                let dx = bx0 - ax0;
                let dy = by0 - ay0;
                let len = (dx * dx + dy * dy).sqrt();
                if len < 3.0 {
                    continue;
                }
                let inv_len = 1.0 / len;
                let (ux, uy) = (dx * inv_len, dy * inv_len);
                let bright_a = ((3.8 - c.stars[ia].mag).clamp(0.0, 3.8) / 3.8).powf(0.9);
                let bright_b = ((3.8 - c.stars[ib].mag).clamp(0.0, 3.8) / 3.8).powf(0.9);
                let hero_g = if c.is_hero { 1.15 } else { 1.0 };
                let gap_a = ((4.8 + 5.2 * bright_a) * hero_g * ks).min(len * 0.26);
                let gap_b = ((4.8 + 5.2 * bright_b) * hero_g * ks).min(len * 0.26);
                if len <= gap_a + gap_b + 2.0 * ks {
                    continue;
                }
                let (ax, ay) = (ax0 + ux * gap_a, ay0 + uy * gap_a);
                let (bx, by) = (bx0 - ux * gap_b, by0 - uy * gap_b);

                let is_primary = ei < c.primary_edges;
                let base_alpha = if c.is_hero {
                    if is_primary { 0.24 } else { 0.13 }
                } else if is_primary {
                    0.17
                } else {
                    0.10
                };
                let alpha = (base_alpha + 0.25 * excite_c).min(0.48);
                let col = mix(line_base, line_active, 0.20 + 0.80 * excite_c);

                // Whisper-soft outer glow only on cursor-illuminated constellations.
                if excite_c > 0.08 {
                    out.push(TileSprite::Line {
                        ax,
                        ay,
                        bx,
                        by,
                        hw0: (0.95 * ks).max(0.75),
                        hw1: (0.95 * ks).max(0.75),
                        c0: line_active,
                        c1: line_active,
                        a0: 0.11 * excite_c,
                        a1: 0.11 * excite_c,
                        soft: true,
                    });
                }
                let hw = base_hw * (1.0 + 0.25 * excite_c);
                out.push(TileSprite::Line {
                    ax,
                    ay,
                    bx,
                    by,
                    hw0: hw,
                    hw1: hw,
                    c0: col,
                    c1: col,
                    a0: alpha,
                    a1: alpha,
                    soft: false,
                });
            }

            // Collect stars with spectral chromaticity + scintillation.
            for (si, star) in c.stars.iter().enumerate() {
                let (x, y) = pts[si];
                let id = star_id;
                star_id = star_id.wrapping_add(1);
                let (spec_core, spec_halo) = spectral_colors(star.spectral);
                let (core_col, halo_col) = match &tones {
                    Some(t) => (
                        mix(spec_core, mix(t.core, [255.0, 255.0, 255.0], 0.35), 0.48),
                        mix(spec_halo, t.glow, 0.56),
                    ),
                    None => (hue_rot(spec_core, &hue), hue_rot(spec_halo, &hue)),
                };
                let p_tw = TAU * rnd(id, 41);
                let freq = 1.3 + 1.1 * rnd(id, 42);
                let twinkle = 0.85 + 0.15 * (phase * freq + p_tw).sin();
                let mag_norm = ((4.6 - star.mag).clamp(0.2, 4.6) / 4.6).powf(0.88);
                let hero_boost = if c.is_hero { 1.12 } else { 1.0 };
                let star_excite = if self.pointer.active {
                    let d = ((px - x).powi(2) + (py - y).powi(2)).sqrt();
                    excite_c.max(smoothstep(0.14 * hf, 0.01 * hf, d))
                } else {
                    0.0
                };
                let lum = ((0.44 + 0.62 * mag_norm) * hero_boost * twinkle + 0.32 * star_excite).min(1.25);
                all_stars.push(RenderStar {
                    x,
                    y,
                    mag: star.mag,
                    core_col,
                    halo_col,
                    lum,
                    excite: star_excite,
                    is_hero: c.is_hero,
                });
            }
        }

        // Subtle cursor star-links & cursor halo + trailing ripples.
        if self.pointer.active {
            let d_cur = 0.130 * hf;
            let d_cur2 = d_cur * d_cur;
            let cur_thread_col = mix(line_active, ripple_neon, 0.40);
            for st in &all_stars {
                let dx = st.x - px;
                let dy = st.y - py;
                let d2 = dx * dx + dy * dy;
                if d2 >= d_cur2 || d2 < 36.0 {
                    continue;
                }
                let d = d2.sqrt();
                let fade = (1.0 - d / d_cur).powf(1.45);
                let a = (fade * 0.36).min(0.45);
                if a > 0.025 {
                    let gap = (5.0 * ks).min(d * 0.25);
                    let ux = dx / d;
                    let uy = dy / d;
                    out.push(TileSprite::Line {
                        ax: px + ux * (2.5 * ks),
                        ay: py + uy * (2.5 * ks),
                        bx: st.x - ux * gap,
                        by: st.y - uy * gap,
                        hw0: (0.42 * ks).max(0.30),
                        hw1: (0.24 * ks).max(0.20),
                        c0: core_white,
                        c1: cur_thread_col,
                        a0: a,
                        a1: a * 0.35,
                        soft: false,
                    });
                }
            }
            out.push(TileSprite::Glow {
                cx: px,
                cy: py,
                r: 0.022 * hf,
                color: cur_thread_col,
                alpha: 0.22,
                flare: 0.0,
                spike: 0.0,
            });
            out.push(TileSprite::Glow {
                cx: px,
                cy: py,
                r: (2.2 * ks).max(1.5),
                color: core_white,
                alpha: 0.78,
                flare: (6.5 * ks).max(3.5),
                spike: (0.38 * ks).max(0.35),
            });
            let pulse_t = (phase * 0.85).fract();
            let amb_r = (0.012 + 0.044 * pulse_t) * hf;
            let amb_a = 0.20 * (1.0 - pulse_t).powf(1.5) * smoothstep(0.0, 0.08, pulse_t);
            if amb_a > 0.01 {
                out.push(TileSprite::Ring {
                    cx: px,
                    cy: py,
                    r: amb_r,
                    hw: (0.55 * ks).max(0.45),
                    color: ripple_neon,
                    alpha: amb_a,
                });
            }
        }

        // Trailing expanding celestial ripple rings along cursor movement path.
        for rip in &self.ripples {
            let age = (phase - rip.birth_phase).rem_euclid(1000.0);
            if !(0.0..=RIPPLE_LIFE).contains(&age) {
                continue;
            }
            let t = age / RIPPLE_LIFE;
            let r = (0.010 + 0.110 * t) * hf;
            let a = 0.38 * (1.0 - t).powf(1.40) * smoothstep(0.0, 0.06, t);
            if a > 0.01 {
                let rcol = mix(line_active, ripple_neon, t * 0.65);
                out.push(TileSprite::Ring {
                    cx: rip.x * wf,
                    cy: rip.y * hf,
                    r,
                    hw: (0.75 * ks).max(0.50),
                    color: rcol,
                    alpha: a,
                });
                out.push(TileSprite::Ring {
                    cx: rip.x * wf,
                    cy: rip.y * hf,
                    r: r * 0.68,
                    hw: (0.50 * ks).max(0.38),
                    color: core_white,
                    alpha: a * 0.32,
                });
            }
        }

        // Draw all real stars cleanly on top with spectral halos & magnitude-scaled diffraction spikes.
        for st in &all_stars {
            let bright = ((3.8 - st.mag).clamp(0.0, 3.8) / 3.8).powf(0.95);
            let hero_scale = if st.is_hero { 1.15 } else { 1.0 };
            let halo_r = ((0.0028 + 0.0052 * bright) * hero_scale + 0.0036 * st.excite) * hf;
            out.push(TileSprite::Glow {
                cx: st.x,
                cy: st.y,
                r: halo_r,
                color: st.halo_col,
                alpha: ((0.38 + 0.32 * bright + 0.25 * st.excite) * st.lum.min(1.0)).min(0.95),
                flare: 0.0,
                spike: 0.0,
            });
            let show_flare = st.mag <= 2.55 || st.excite > 0.45;
            let flare = if show_flare {
                ((3.4 + 6.4 * bright) * hero_scale + 3.2 * st.excite) * ks
            } else {
                0.0
            };
            let core_r = ((1.05 + 1.15 * bright) * hero_scale + 0.45 * st.excite) * ks;
            out.push(TileSprite::Glow {
                cx: st.x,
                cy: st.y,
                r: core_r.max(0.9),
                color: st.core_col,
                alpha: st.lum.min(1.0),
                flare: if flare > 0.0 { flare.max(2.6) } else { 0.0 },
                spike: (0.36 * ks).max(0.32),
            });
        }

        out
    }

    pub fn render_bgra(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32) {
        let _ = self.render_bgra_dirty(dst, w, h, phase, false);
    }

    pub fn render_bgra_dirty(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, incremental: bool) -> LiveDirty {
        if w == 0 || h == 0 || dst.len() < (w * h * 4) as usize {
            return LiveDirty::Full;
        }
        self.update_ripples(phase);
        let key = self.core.key_for(w, h, phase);
        let bh = step_hue(key.color, key.hue_step);
        let tones = theme_tones(key.color, key.accent);
        let sky: Vec<(f32, Rgb)> = CONST_SKY
            .iter()
            .map(|&(p, c)| {
                let c = hex(c);
                let themed = match &tones {
                    Some(tn) => mix(c, with_luma(mix(tn.second, tn.glow, 0.3), luma(c)), 0.45),
                    None => hue_rot(c, &bh),
                };
                (p, themed)
            })
            .collect();
        let nebula = match &tones {
            Some(tn) => palette::scale(tn.second, 0.40),
            None => hue_rot(hex(0x1b3478), &bh),
        };
        let galactic_core = match &tones {
            Some(tn) => palette::scale(tn.glow, 0.30),
            None => hue_rot(hex(0x2e3b7a), &bh),
        };
        let (wf, hf) = (w as f32, h as f32);
        let n_stars = ((f64::from(w) * f64::from(h) / (1920.0 * 1080.0)).max(1.0).sqrt() * f64::from(CONST_BG_STARS)) as u32;
        let bg_stars: Vec<(f32, f32, f32, Rgb)> = (0..n_stars)
            .map(|i| {
                let tint = [hex(0xdce8ff), hex(0xbad6ff), hex(0xfff0d4), hex(0xffd6b2)][(hash32(i) % 4) as usize];
                let themed_tint = match &tones {
                    Some(tn) => mix(tint, tn.core, 0.32),
                    None => hue_rot(tint, &bh),
                };
                (
                    1.0 + rnd(i, 90) * (wf - 2.0),
                    1.0 + rnd(i, 91) * (hf - 2.0),
                    0.16 + 0.48 * rnd(i, 92).powf(2.4),
                    themed_tint,
                )
            })
            .collect();
        self.core.ensure_backdrop(key, &|y, acc| {
            Self::backdrop_row(y, acc, w, h, &sky, (nebula, galactic_core), &bg_stars)
        });
        let sprites = self.sprites(w, h, phase);
        self.core.render_with_tiles(dst, w, h, &sprites, incremental, (0, 0), None)
    }
}

// ---------------------------------------------------------------------------
// Tests & 1080p/4K preview + benchmark harness
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::super::{coalesce_present_strips, MAX_PRESENT_STRIPS};
    use super::*;

    trait Wave6Scene {
        fn set(&mut self, c: LiveColor, a: [u8; 3]);
        fn ptr(&mut self, x: f32, y: f32, active: bool);
        fn frame(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, inc: bool) -> LiveDirty;
    }

    macro_rules! impl_wave6_noptr {
        ($t:ty) => {
            impl Wave6Scene for $t {
                fn set(&mut self, c: LiveColor, a: [u8; 3]) {
                    self.set_color(c, a);
                }
                fn ptr(&mut self, _x: f32, _y: f32, _active: bool) {}
                fn frame(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, inc: bool) -> LiveDirty {
                    self.render_bgra_dirty(dst, w, h, phase, inc)
                }
            }
        };
    }

    impl Wave6Scene for CozyEmbersEngine {
        fn set(&mut self, c: LiveColor, a: [u8; 3]) { self.set_color(c, a); }
        fn ptr(&mut self, x: f32, y: f32, active: bool) { self.set_pointer(x, y, active); }
        fn frame(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, inc: bool) -> LiveDirty {
            self.render_bgra_dirty(dst, w, h, phase, inc)
        }
    }
    impl_wave6_noptr!(SynthwaveGridEngine);
    impl Wave6Scene for BioluminescentEngine {
        fn set(&mut self, c: LiveColor, a: [u8; 3]) { self.set_color(c, a); }
        fn ptr(&mut self, x: f32, y: f32, active: bool) { self.set_pointer(x, y, active); }
        fn frame(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, inc: bool) -> LiveDirty {
            self.render_bgra_dirty(dst, w, h, phase, inc)
        }
    }
    impl_wave6_noptr!(DigitalRainEngine);
    impl Wave6Scene for ConstellationEngine {
        fn set(&mut self, c: LiveColor, a: [u8; 3]) { self.set_color(c, a); }
        fn ptr(&mut self, x: f32, y: f32, active: bool) { self.set_pointer(x, y, active); }
        fn frame(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, inc: bool) -> LiveDirty {
            self.render_bgra_dirty(dst, w, h, phase, inc)
        }
    }

    const NAMES: [&str; 5] = [
        "cozy-embers",
        "synthwave-grid",
        "bioluminescent",
        "digital-rain",
        "constellation",
    ];

    fn make(kind: usize) -> Box<dyn Wave6Scene> {
        match kind {
            0 => Box::new(CozyEmbersEngine::new()),
            1 => Box::new(SynthwaveGridEngine::new()),
            2 => Box::new(BioluminescentEngine::new()),
            3 => Box::new(DigitalRainEngine::new()),
            _ => Box::new(ConstellationEngine::new()),
        }
    }

    fn full(kind: usize, color: LiveColor, w: u32, h: u32, phase: f32) -> Vec<u8> {
        let mut e = make(kind);
        e.set(color, [0, 120, 215]);
        let mut buf = vec![0u8; (w * h * 4) as usize];
        assert_eq!(e.frame(&mut buf, w, h, phase, false), LiveDirty::Full);
        buf
    }

    fn mean_rgb(buf: &[u8]) -> [f64; 3] {
        let n = (buf.len() / 4) as f64;
        let mut s = [0f64; 3];
        for p in buf.as_chunks::<4>().0 {
            s[0] += f64::from(p[2]);
            s[1] += f64::from(p[1]);
            s[2] += f64::from(p[0]);
        }
        s.map(|v| v / n)
    }

    #[test]
    fn wave6_bayer4_has_zero_dc_bias() {
        assert_eq!(BAYER4_32.iter().flatten().sum::<i32>(), 0);
        assert_eq!(BAYER4_Q8.iter().flatten().sum::<i32>(), 0);
        for y in 0..4 {
            for x in 0..4 {
                assert_eq!(dither_q8_u8(0, x, y), 0);
                assert_eq!(dither_q8_u8(255 * 256, x, y), 255);
                let bg = quantize_dither(18.5, bayer_f32(x, y));
                let mut px = [bg, bg, bg, 255];
                store_px(&mut px, [f32::from(bg); 3], x as i32, y as i32);
                assert_eq!(px[0], bg);
            }
        }
    }

    #[test]
    fn wave6_incremental_matches_full_pixel_for_pixel() {
        let (w, h) = (640u32, 360u32);
        let (iw, len) = (w as usize, (w * h * 4) as usize);
        for (kind, &name) in NAMES.iter().enumerate() {
            for color in [LiveColor::Default, LiveColor::HueShift] {
                let mut eng = make(kind);
                eng.set(color, [0, 120, 215]);
                let mut a = vec![0u8; len];
                assert_eq!(eng.frame(&mut a, w, h, 3.0, true), LiveDirty::Full, "first frame is full");
                let mut phase = 3.0f32;
                let mut partial = 0;
                for step in 0..16 {
                    phase += if step % 5 == 4 { 4.2 } else { 0.012 };
                    let before = a.clone();
                    let dirty = eng.frame(&mut a, w, h, phase, true);
                    let want = full(kind, color, w, h, phase);
                    assert!(a == want, "{name} {color:?}: incremental differs from full at {phase}");
                    match dirty {
                        LiveDirty::Full => {
                            assert_eq!(color, LiveColor::HueShift, "{name}: unexpected Full");
                        }
                        LiveDirty::Band { y0, y1 } => {
                            partial += 1;
                            assert!(y0 < y1 && y1 <= h);
                            assert!(y1 - y0 < h, "{name}: band covers whole frame");
                            let stride = iw * 4;
                            for y in 0..h as usize {
                                if a[y * stride..(y + 1) * stride] != before[y * stride..(y + 1) * stride] {
                                    assert!((y0 as usize..y1 as usize).contains(&y), "{name} row {y} outside band {y0}..{y1}");
                                }
                            }
                        }
                        LiveDirty::Rects(rects) => {
                            partial += 1;
                            for (k, r) in rects.iter().enumerate() {
                                assert!(!r.is_empty() && r.x0 >= 0 && r.y0 >= 0 && r.x1 <= w as i32 && r.y1 <= h as i32);
                                for o in &rects[k + 1..] {
                                    assert!(!(r.x0 < o.x1 && o.x0 < r.x1 && r.y0 < o.y1 && o.y0 < r.y1), "overlap {r:?} {o:?}");
                                }
                            }
                            let strips = coalesce_present_strips(&rects, h, MAX_PRESENT_STRIPS);
                            assert!(strips.len() <= MAX_PRESENT_STRIPS);
                            for y in 0..h as usize {
                                let row = y * iw * 4..(y + 1) * iw * 4;
                                if a[row.clone()] == before[row] {
                                    continue;
                                }
                                for x in 0..iw {
                                    let o = (y * iw + x) * 4;
                                    if a[o..o + 4] != before[o..o + 4] {
                                        let (xi, yi) = (x as i32, y as i32);
                                        assert!(
                                            rects.iter().any(|r| xi >= r.x0 && xi < r.x1 && yi >= r.y0 && yi < r.y1),
                                            "{name} pixel {x},{y} changed outside dirty rects"
                                        );
                                    }
                                }
                            }
                        }
                    }
                }
                assert!(partial >= 10, "{name} {color:?}: mostly partial frames ({partial})");
                let mut small = vec![0u8; 200 * 120 * 4];
                assert_eq!(eng.frame(&mut small, 200, 120, phase, true), LiveDirty::Full);
            }
        }
    }

    #[test]
    fn wave6_scenes_animate_stay_opaque_and_keep_icon_contrast() {
        let (w, h) = (480u32, 270u32);
        for (kind, &name) in NAMES.iter().enumerate() {
            let a = full(kind, LiveColor::Default, w, h, 8.0);
            let b = full(kind, LiveColor::Default, w, h, 8.25);
            assert!(a != b, "{name} animates");
            assert!(a.as_chunks::<4>().0.iter().all(|p| p[3] == 255), "{name} opaque");
            for c in LiveColor::ALL {
                let m = mean_rgb(&full(kind, c, w, h, 4.0));
                let l = 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2];
                assert!(l < 70.0, "{name} {c:?}: mean luma {l} too bright for white icon labels");
            }
        }
    }

    #[test]
    fn wave6_colour_themes_are_distinct_and_track_accent() {
        let (w, h) = (320u32, 180u32);
        for (kind, &name) in NAMES.iter().enumerate() {
            let frames: Vec<(LiveColor, Vec<u8>)> = LiveColor::ALL.iter().map(|&c| (c, full(kind, c, w, h, 4.0))).collect();
            for i in 0..frames.len() {
                for j in i + 1..frames.len() {
                    assert!(frames[i].1 != frames[j].1, "{name}: {:?} == {:?}", frames[i].0, frames[j].0);
                }
            }
            let mut e = make(kind);
            let mut x = vec![0u8; (w * h * 4) as usize];
            let mut y = x.clone();
            e.set(LiveColor::Accent, [255, 40, 40]);
            e.frame(&mut x, w, h, 4.0, false);
            e.set(LiveColor::Accent, [40, 200, 255]);
            assert_eq!(e.frame(&mut y, w, h, 4.0, true), LiveDirty::Full);
            assert!(x != y);
        }
    }

    #[test]
    fn wave6_cursor_reactivity_changes_particles_and_constellation_ripples() {
        let (w, h) = (640u32, 360u32);
        let len = (w * h * 4) as usize;
        for kind in [0usize, 2, 4] {
            let mut idle = make(kind);
            let mut active = make(kind);
            let mut b_idle = vec![0u8; len];
            let mut b_act = vec![0u8; len];
            idle.frame(&mut b_idle, w, h, 5.0, false);
            active.ptr(0.55, 0.45, true);
            active.frame(&mut b_act, w, h, 4.8, false);
            active.ptr(0.65, 0.45, true);
            active.frame(&mut b_act, w, h, 5.0, true);
            assert!(b_idle != b_act, "{} reacts to active cursor", NAMES[kind]);
            // Verify incremental and full stay bit-identical under matching cursor sequence.
            let mut truth = make(kind);
            let mut b_truth = vec![0u8; len];
            truth.ptr(0.55, 0.45, true);
            truth.frame(&mut b_truth, w, h, 4.8, false);
            truth.ptr(0.65, 0.45, true);
            truth.frame(&mut b_truth, w, h, 5.0, false);
            assert!(b_act == b_truth, "{} cursor incremental != full", NAMES[kind]);
        }
    }

    #[test]
    fn constellation_real_sky_renders_orion_spectral_stars_and_hover_glow() {
        let (w, h) = (640u32, 360u32);
        let mut eng = ConstellationEngine::new();
        let mut buf_idle = vec![0u8; (w * h * 4) as usize];
        eng.render_bgra(&mut buf_idle, w, h, 4.0);
        // Must have non-black luminous star pixels across the sky.
        let bright_px = buf_idle
            .as_chunks::<4>()
            .0
            .iter()
            .filter(|p| p[0] > 90 || p[1] > 90 || p[2] > 90)
            .count();
        assert!(bright_px > 120, "expected crisp visible stars, got {bright_px}");

        // Hovering near Orion's Belt (center ~0.50, 0.54) must brighten Orion pixels.
        let mut buf_hover = vec![0u8; (w * h * 4) as usize];
        eng.set_pointer(0.50, 0.54, true);
        eng.render_bgra(&mut buf_hover, w, h, 4.0);
        let sum_luma = |buf: &[u8]| -> u64 {
            buf.as_chunks::<4>()
                .0
                .iter()
                .map(|p| u64::from(p[0]) + u64::from(p[1]) + u64::from(p[2]))
                .sum()
        };
        assert!(
            sum_luma(&buf_hover) > sum_luma(&buf_idle),
            "hovering near Orion must illuminate the constellation"
        );

        // Verify Betelgeuse (warm orange-red, R > B) vs Rigel (blue-white, B >= R) spectral tints in Default theme.
        let orion = SKY_CONSTELLATIONS.iter().find(|c| c.name == "Orion").unwrap();
        let betelgeuse = orion.stars.iter().find(|s| s.name == "Betelgeuse").unwrap();
        let rigel = orion.stars.iter().find(|s| s.name == "Rigel").unwrap();
        let (bx, by) = orion.project_star(betelgeuse, w as f32, h as f32);
        let (rx, ry) = orion.project_star(rigel, w as f32, h as f32);
        let patch_rgb = |cx: f32, cy: f32| -> (u64, u64) {
            let (ix, iy) = (cx.round() as i32, cy.round() as i32);
            let mut r_sum = 0u64;
            let mut b_sum = 0u64;
            for dy in -3..=3 {
                for dx in -3..=3 {
                    let x = (ix + dx).clamp(0, w as i32 - 1) as usize;
                    let y = (iy + dy).clamp(0, h as i32 - 1) as usize;
                    let o = (y * w as usize + x) * 4;
                    b_sum += u64::from(buf_idle[o]);
                    r_sum += u64::from(buf_idle[o + 2]);
                }
            }
            (r_sum, b_sum)
        };
        let (br, bb) = patch_rgb(bx, by);
        let (rr, rb) = patch_rgb(rx, ry);
        assert!(br > bb, "Betelgeuse should be warmer (R={br} > B={bb})");
        assert!(rb >= rr, "Rigel should be cooler/blue-white (B={rb} >= R={rr})");
    }

    #[test]
    #[ignore]
    fn render_constellation_real_sky_preview() {
        let out_path = std::env::var("NFUA_CONSTELLATION_PREVIEW_PATH")
            .map(std::path::PathBuf::from)
            .unwrap_or_else(|_| std::env::temp_dir().join("nfua-preview-constellation_real_sky_v3.png"));
        if let Some(parent) = out_path.parent() {
            std::fs::create_dir_all(parent).unwrap();
        }
        let (w1, h1, w4, h4) = (1920u32, 1080u32, 3840u32, 2160u32);
        let mut b1 = vec![0u8; (w1 * h1 * 4) as usize];
        let mut e = ConstellationEngine::new();
        // Gentle active cursor motion grazing Orion's Shield / Taurus border so Orion shines clearly.
        for (step, (px, py)) in [(0.60, 0.43), (0.58, 0.45), (0.555, 0.47)].into_iter().enumerate() {
            e.set_pointer(px, py, true);
            let _ = e.render_bgra_dirty(&mut b1, w1, h1, 7.4 - (2 - step) as f32 * 0.25, step > 0);
        }
        let f = std::fs::File::create(&out_path).unwrap();
        let mut enc = png::Encoder::new(std::io::BufWriter::new(f), w1, h1);
        enc.set_color(png::ColorType::Rgb);
        enc.set_depth(png::BitDepth::Eight);
        let rgb: Vec<u8> = b1.as_chunks::<4>().0.iter().flat_map(|p| [p[2], p[1], p[0]]).collect();
        enc.write_header().unwrap().write_image_data(&rgb).unwrap();

        let mut b4 = vec![0u8; (w4 * h4 * 4) as usize];
        let mut e4 = ConstellationEngine::new();
        e4.set_pointer(0.505, 0.535, true);
        let _ = e4.render_bgra_dirty(&mut b4, w4, h4, 11.4, false);
        let time = |f: &mut dyn FnMut(f32)| {
            let mut best = f64::MAX;
            for i in 0..24 {
                let t = std::time::Instant::now();
                f(12.0 + i as f32 * 0.016);
                best = best.min(t.elapsed().as_secs_f64() * 1000.0);
            }
            best
        };
        let full_ms = time(&mut |p| { let _ = e4.render_bgra_dirty(&mut b4, w4, h4, p, false); });
        let inc_ms = time(&mut |p| { let _ = e4.render_bgra_dirty(&mut b4, w4, h4, p, true); });
        eprintln!("4K real-sky constellation: full {full_ms:.2} ms | incremental {inc_ms:.2} ms | preview {}", out_path.display());
    }

    /// Renders 1920x1080 preview PNGs for all 5 Wave 6 scenes into `$NFUA_WAVE6_PREVIEW_DIR`
    /// and prints release-mode 3840x2160 4K frame timings (full and incremental).
    #[test]
    #[ignore]
    fn render_wave6_previews_and_4k_bench() {
        let Ok(dir) = std::env::var("NFUA_WAVE6_PREVIEW_DIR") else {
            eprintln!("set NFUA_WAVE6_PREVIEW_DIR");
            return;
        };
        let dir = std::path::PathBuf::from(dir);
        std::fs::create_dir_all(&dir).unwrap();
        let save = |name: &str, bgra: &[u8], w: u32, h: u32| {
            let f = std::fs::File::create(dir.join(name)).unwrap();
            let mut enc = png::Encoder::new(std::io::BufWriter::new(f), w, h);
            enc.set_color(png::ColorType::Rgb);
            enc.set_depth(png::BitDepth::Eight);
            let rgb: Vec<u8> = bgra.as_chunks::<4>().0.iter().flat_map(|p| [p[2], p[1], p[0]]).collect();
            enc.write_header().unwrap().write_image_data(&rgb).unwrap();
        };
        let time = |f: &mut dyn FnMut(f32)| {
            let mut best = f64::MAX;
            for i in 0..24 {
                let t = std::time::Instant::now();
                f(12.0 + i as f32 * 0.016);
                best = best.min(t.elapsed().as_secs_f64() * 1000.0);
            }
            best
        };

        let (w1, h1, w4, h4) = (1920u32, 1080u32, 3840u32, 2160u32);
        let mut b1 = vec![0u8; (w1 * h1 * 4) as usize];
        let mut b4 = vec![0u8; (w4 * h4 * 4) as usize];

        let specs = [
            (0usize, "cozy_embers_1080p.png", 8.5f32),
            (1, "synthwave_grid_1080p.png", 6.2),
            (2, "bioluminescent_1080p.png", 9.1),
            (3, "digital_rain_1080p.png", 14.3),
            (4, "constellation_1080p.png", 7.4),
        ];

        for (kind, fname, phase) in specs {
            let mut e = make(kind);
            if kind == 4 {
                // Simulate active cursor motion ending near center-right to showcase web + ripples.
                for (step, (px, py)) in [(0.52, 0.50), (0.58, 0.48), (0.63, 0.45), (0.68, 0.43)].into_iter().enumerate() {
                    e.ptr(px, py, true);
                    let _ = e.frame(&mut b1, w1, h1, phase - (3 - step) as f32 * 0.28, step > 0);
                }
            } else {
                let _ = e.frame(&mut b1, w1, h1, phase, false);
            }
            save(fname, &b1, w1, h1);

            let mut e4 = make(kind);
            if kind == 4 {
                e4.ptr(0.58, 0.48, true);
                let _ = e4.frame(&mut b4, w4, h4, 11.4, false);
                e4.ptr(0.68, 0.43, true);
            }
            let full_ms = time(&mut |p| {
                let _ = e4.frame(&mut b4, w4, h4, p, false);
            });
            let inc_ms = time(&mut |p| {
                let _ = e4.frame(&mut b4, w4, h4, p, true);
            });
            eprintln!("4K {}: full {full_ms:.2} ms | incremental {inc_ms:.2} ms", NAMES[kind]);
        }
    }

    #[test]
    fn synthwave_handles_degenerate_one_pixel_height_without_panic() {
        let mut eng = SynthwaveGridEngine::new();
        let mut buf = vec![0u8; 64 * 4];
        assert_eq!(eng.render_bgra_dirty(&mut buf, 64, 1, 1.0, false), LiveDirty::Full);
    }
}
