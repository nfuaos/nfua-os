//! Anime-inspired procedural live scenes: `midnight-rain`, `sakura-night`, `twilight-comets`.
//!
//! Every scene is split the same way:
//! - a rich **static backdrop** (sky gradient, bokeh / moon / stars / Milky Way veil), built once
//!   per `(w, h, live_color, accent)` on the worker pool with a 4×4 ordered dither so the wide,
//!   dark gradients never band on 4K panels;
//! - a handful of **moving sprites** (rain streaks, ripples, petals, comets, twinkles), each a pure
//!   function of the scene clock, drawn into small disjoint boxes.
//!
//! Incremental frames restore only the previous and current sprite boxes from the cached backdrop
//! (merged into non-overlapping rectangles) and redraw the sprites there, returning
//! `LiveDirty::Rects`; the shell then uploads them in ≤ 16 strips (`coalesce_present_strips`).
//! Because the sprites are drawn in the same order into the same boxes on a full frame, an
//! incremental frame is bit-identical to a full one: no ghost trails.

use super::palette::{self, Rgb};
use super::{live_pool, lock, merge_rects, split_rows, DirtyRect, LiveColor, LiveDirty};
use std::f32::consts::{PI, TAU};
use std::sync::OnceLock;

// ---------------------------------------------------------------------------
// Small maths helpers
// ---------------------------------------------------------------------------

fn hash32(mut x: u32) -> u32 {
    x ^= x >> 16;
    x = x.wrapping_mul(0x7feb_352d);
    x ^= x >> 15;
    x = x.wrapping_mul(0x846c_a68b);
    x ^ (x >> 16)
}

/// Deterministic `[0, 1)` value for item `i` and stream `salt`.
fn rnd(i: u32, salt: u32) -> f32 {
    (hash32(i.wrapping_mul(0x9e37_79b9) ^ hash32(salt.wrapping_add(0x632b_e5ab))) >> 8) as f32 / (1u32 << 24) as f32
}

fn smoothstep(e0: f32, e1: f32, x: f32) -> f32 {
    let t = ((x - e0) / (e1 - e0)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

fn mix(a: Rgb, b: Rgb, t: f32) -> Rgb {
    palette::mix(a, b, t)
}

fn hex(c: u32) -> Rgb {
    [((c >> 16) & 255) as f32, ((c >> 8) & 255) as f32, (c & 255) as f32]
}

fn luma(c: Rgb) -> f32 {
    0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
}

/// `c` rescaled to luminance `l` (black stays black).
fn with_luma(c: Rgb, l: f32) -> Rgb {
    let cl = luma(c);
    if cl < 1.0 {
        c
    } else {
        palette::scale(c, l / cl).map(|v| v.clamp(0.0, 255.0))
    }
}

/// `exp(-x)` for `x >= 0` through a 2048-entry table (the sprite glows' hot path).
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

/// Sky gradient through `stops` (`(position, colour)`, ascending), smooth between stops.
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

/// Screen blend of `c` (8-bit levels) onto `d`.
#[inline(always)]
fn screen(d: Rgb, c: Rgb) -> Rgb {
    [
        d[0] + (255.0 - d[0]) * (c[0] / 255.0).min(1.0),
        d[1] + (255.0 - d[1]) * (c[1] / 255.0).min(1.0),
        d[2] + (255.0 - d[2]) * (c[2] / 255.0).min(1.0),
    ]
}

/// 4×4 ordered Bayer dither offsets in `[-15, +15]` thirty-seconds of an LSB (`[-0.5, +0.5)`, zero DC bias).
const BAYER4: [[i32; 4]; 4] = [
    [-15, 1, -11, 5],
    [9, -7, 13, -3],
    [-9, 7, -13, 3],
    [15, -1, 11, -5],
];

#[inline(always)]
fn dither(x: usize, y: usize) -> f32 {
    BAYER4[y & 3][x & 3] as f32 * (1.0 / 32.0)
}

#[inline(always)]
fn quantize_dither(v: f32, d: f32) -> u8 {
    (v + d + 0.5).clamp(0.0, 255.0) as u8
}

/// Smooth 2-D value noise in `[0, 1]` (cell size 1).
fn value_noise(x: f32, y: f32, salt: u32) -> f32 {
    let (xi, yi) = (x.floor(), y.floor());
    let (fx, fy) = (x - xi, y - yi);
    let (sx, sy) = (fx * fx * (3.0 - 2.0 * fx), fy * fy * (3.0 - 2.0 * fy));
    let h = |dx: i32, dy: i32| {
        let k = (xi as i32 + dx) as u32 ^ ((yi as i32 + dy) as u32).wrapping_mul(0x27d4_eb2d);
        rnd(k, salt)
    };
    let top = h(0, 0) + (h(1, 0) - h(0, 0)) * sx;
    let bot = h(0, 1) + (h(1, 1) - h(0, 1)) * sx;
    top + (bot - top) * sy
}

/// Hue rotation for the `hue_shift` theme at `deg` (identity elsewhere).
fn hue_rot(c: Rgb, m: &Option<[[f32; 3]; 3]>) -> Rgb {
    match m {
        Some(m) => palette::apply(m, c),
        None => c,
    }
}

/// Backdrop hue step of the `hue_shift` theme: the cached backdrop is rebuilt every 10° (≈ 0.7 s
/// at speed 1) while the sprites turn continuously.
const HUE_STEP_DEG: f32 = 10.0;

fn hue_step(color: LiveColor, phase: f32) -> i32 {
    if color == LiveColor::HueShift {
        (palette::hue_shift_deg(phase) / HUE_STEP_DEG) as i32
    } else {
        0
    }
}

/// Continuous hue matrix of the `hue_shift` theme for the sprites.
fn sprite_hue(color: LiveColor, phase: f32) -> Option<[[f32; 3]; 3]> {
    (color == LiveColor::HueShift).then(|| palette::hue_matrix(-palette::hue_shift_deg(phase)))
}

/// Hue matrix of a cached backdrop step.
fn step_hue(color: LiveColor, step: i32) -> Option<[[f32; 3]; 3]> {
    (color == LiveColor::HueShift).then(|| palette::hue_matrix(-(step as f32) * HUE_STEP_DEG))
}

/// Theme tones (`None` for `Default` and `HueShift`, which turn the signature colours instead).
fn theme_tones(color: LiveColor, accent: [u8; 3]) -> Option<palette::Tones> {
    match color {
        LiveColor::Default | LiveColor::HueShift => None,
        c => palette::tones(c, accent, 0.0),
    }
}

// ---------------------------------------------------------------------------
// Sprites
// ---------------------------------------------------------------------------

const LINE_RAMP_STEPS: usize = 64;

/// A tapered streak from `a` (t = 0) to `b` (t = 1): half-width, colour and opacity interpolate
/// along it (opacity as `t^gamma`). `soft` = Gaussian cross-section (plasma tails), otherwise a
/// crisp anti-aliased edge (rain).
#[derive(Clone, Copy, Debug)]
struct Line {
    a: [f32; 2],
    b: [f32; 2],
    hw0: f32,
    hw1: f32,
    c0: Rgb,
    c1: Rgb,
    ramp: [f32; LINE_RAMP_STEPS + 1],
    soft: bool,
}

impl Line {
    #[allow(clippy::too_many_arguments)]
    fn new(
        a: [f32; 2],
        b: [f32; 2],
        hw0: f32,
        hw1: f32,
        c0: Rgb,
        c1: Rgb,
        a0: f32,
        a1: f32,
        gamma: f32,
        soft: bool,
    ) -> Self {
        let mut ramp = [0f32; LINE_RAMP_STEPS + 1];
        for (i, v) in ramp.iter_mut().enumerate() {
            *v = a0 + (a1 - a0) * (i as f32 / LINE_RAMP_STEPS as f32).powf(gamma);
        }
        Self { a, b, hw0, hw1, c0, c1, ramp, soft }
    }
}

/// Radial glow (`exp(-d²)`, cut at 3 radii) with an optional 4-point cross flare.
#[derive(Clone, Copy, Debug)]
struct Glow {
    c: [f32; 2],
    r: f32,
    color: Rgb,
    alpha: f32,
    /// Flare arm length (px), 0 = none.
    flare: f32,
    /// Flare arm half-width at the centre (px; the arms taper to ~half towards their tips),
    /// 0 = derived from `r`.
    spike: f32,
}

/// Thin anti-aliased ellipse outline (water ripple).
#[derive(Clone, Copy, Debug)]
struct Ring {
    c: [f32; 2],
    rx: f32,
    ry: f32,
    hw: f32,
    color: Rgb,
    alpha: f32,
}

/// A notched sakura petal tumbling in 3-D: `roll` turns it in the screen plane, `fu` / `fv`
/// (cos yaw / cos pitch, signed) foreshorten its length / width as it flips.
#[derive(Clone, Copy, Debug)]
struct Petal {
    c: [f32; 2],
    len: f32,
    roll: (f32, f32),
    fu: f32,
    fv: f32,
    base: Rgb,
    light: Rgb,
    pearl: Rgb,
    vein: Rgb,
    vein_k: f32,
    alpha: f32,
}

#[derive(Clone, Debug)]
enum Sprite {
    Line(Box<Line>),
    Glow(Glow),
    Ring(Ring),
    Petal(Petal),
}

impl Sprite {
    #[allow(clippy::too_many_arguments)]
    fn line(
        a: [f32; 2],
        b: [f32; 2],
        hw0: f32,
        hw1: f32,
        c0: Rgb,
        c1: Rgb,
        a0: f32,
        a1: f32,
        gamma: f32,
        soft: bool,
    ) -> Self {
        Self::Line(Box::new(Line::new(a, b, hw0, hw1, c0, c1, a0, a1, gamma, soft)))
    }
}

fn clip_rect(x0: f32, y0: f32, x1: f32, y1: f32, w: u32, h: u32) -> Option<DirtyRect> {
    let r = DirtyRect {
        x0: (x0.floor() as i32).clamp(0, w as i32),
        y0: (y0.floor() as i32).clamp(0, h as i32),
        x1: (x1.ceil() as i32 + 1).clamp(0, w as i32),
        y1: (y1.ceil() as i32 + 1).clamp(0, h as i32),
    };
    (!r.is_empty()).then_some(r)
}

/// Pixel `(x, y)` of a chunk whose first row is `y_base`, as a mutable BGR triple.
#[inline(always)]
fn px_at(chunk: &mut [u8], stride: usize, y_base: i32, x: i32, y: i32) -> &mut [u8] {
    let o = (y - y_base) as usize * stride + x as usize * 4;
    &mut chunk[o..o + 3]
}

#[inline(always)]
fn load(p: &[u8]) -> Rgb {
    [f32::from(p[2]), f32::from(p[1]), f32::from(p[0])]
}

#[inline(always)]
fn store(p: &mut [u8], c: Rgb, x: i32, y: i32) {
    // Negated backdrop Bayer phase cancels correlated quantization error when blending soft
    // comet wakes / glows over the pre-dithered backdrop while preserving untouched pixels.
    let d = -dither(x as usize, y as usize);
    p[2] = quantize_dither(c[0], d);
    p[1] = quantize_dither(c[1], d);
    p[0] = quantize_dither(c[2], d);
}

impl Line {
    /// How far (px) light reaches from the centre line.
    fn reach(&self) -> f32 {
        let hw = self.hw0.max(self.hw1);
        if self.soft {
            hw * 2.6 + 1.0
        } else {
            hw + 1.5
        }
    }

    /// Disjoint boxes covering the streak: pieces of ≤ 40 px along its major axis.
    fn boxes(&self, w: u32, h: u32, out: &mut Vec<DirtyRect>) {
        let pad = self.reach();
        let (dx, dy) = (self.b[0] - self.a[0], self.b[1] - self.a[1]);
        let major_x = dx.abs() >= dy.abs();
        let (am, bm, an, bn) = if major_x { (self.a[0], self.b[0], self.a[1], self.b[1]) } else { (self.a[1], self.b[1], self.a[0], self.b[0]) };
        let (m0, m1) = (am.min(bm) - pad, am.max(bm) + pad);
        let span = bm - am;
        // Minor coordinate of the segment at major coordinate `m` (clamped to the end points).
        let minor_at = |m: f32| {
            let t = if span.abs() < 1e-3 { 0.5 } else { ((m - am) / span).clamp(0.0, 1.0) };
            an + (bn - an) * t
        };
        let pieces = (((m1 - m0) / 40.0).ceil() as usize).max(1);
        let step = (m1 - m0) / pieces as f32;
        let mut last_end: Option<i32> = None;
        for k in 0..pieces {
            let p0 = m0 + step * k as f32;
            let p1 = p0 + step;
            let (na, nb) = (minor_at(p0 - pad), minor_at(p1 + pad));
            let (n0, n1) = (na.min(nb) - pad, na.max(nb) + pad);
            // Integer piece bounds along the major axis must not overlap.
            let mut i0 = p0.floor() as i32;
            if let Some(e) = last_end {
                i0 = i0.max(e);
            }
            let i1 = (p1.floor() as i32 + 1).max(i0);
            last_end = Some(i1);
            let (x0, y0, x1, y1) = if major_x { (i0 as f32, n0, i1 as f32 - 1.0, n1) } else { (n0, i0 as f32, n1, i1 as f32 - 1.0) };
            if let Some(r) = clip_rect(x0, y0, x1, y1, w, h) {
                out.push(r);
            }
        }
    }

    fn draw(&self, chunk: &mut [u8], stride: usize, y_base: i32, r: DirtyRect) {
        let (dx, dy) = (self.b[0] - self.a[0], self.b[1] - self.a[1]);
        let len2 = (dx * dx + dy * dy).max(1e-6);
        let reach = self.reach();
        let reach2 = reach * reach;
        let has_dy = dy.abs() >= 1e-4;
        let inv_dy = if has_dy { 1.0 / dy } else { 0.0 };
        let (seg_x0, seg_x1) = (
            self.a[0] + dx.min(0.0) - reach - 1.0,
            self.a[0] + dx.max(0.0) + reach + 1.0,
        );
        for y in r.y0..r.y1 {
            let py = y as f32 + 0.5 - self.a[1];
            let (x_lo, x_hi) = if has_dy {
                let ta = (py - reach) * inv_dy;
                let tb = (py + reach) * inv_dy;
                let u_lo = ta.min(tb);
                let u_hi = ta.max(tb);
                if u_hi < 0.0 || u_lo > 1.0 {
                    continue;
                }
                let t0 = u_lo.clamp(0.0, 1.0);
                let t1 = u_hi.clamp(0.0, 1.0);
                let px_a = dx * t0;
                let px_b = dx * t1;
                let fx0 = (self.a[0] + px_a.min(px_b) - reach - 0.5).floor() as i32;
                let fx1 = (self.a[0] + px_a.max(px_b) + reach + 0.5).ceil() as i32;
                (fx0.max(r.x0), fx1.min(r.x1))
            } else {
                if py.abs() >= reach {
                    continue;
                }
                ((seg_x0.floor() as i32).max(r.x0), (seg_x1.ceil() as i32).min(r.x1))
            };
            if x_lo >= x_hi {
                continue;
            }
            for x in x_lo..x_hi {
                let px = x as f32 + 0.5 - self.a[0];
                let t = ((px * dx + py * dy) / len2).clamp(0.0, 1.0);
                let (ex, ey) = (px - dx * t, py - dy * t);
                let d2 = ex * ex + ey * ey;
                if d2 >= reach2 {
                    continue;
                }
                let hw = self.hw0 + (self.hw1 - self.hw0) * t;
                let cov = if self.soft {
                    let ih = 1.0 / hw.max(0.3);
                    exp_neg(d2 * ih * ih)
                } else {
                    (hw + 0.5 - d2.sqrt()).clamp(0.0, 1.0)
                };
                let f = t * LINE_RAMP_STEPS as f32;
                let i = (f as usize).min(LINE_RAMP_STEPS - 1);
                let a = (self.ramp[i] + (self.ramp[i + 1] - self.ramp[i]) * (f - i as f32)) * cov;
                if a <= 0.002 {
                    continue;
                }
                let c = mix(self.c0, self.c1, t);
                let p = px_at(chunk, stride, y_base, x, y);
                store(p, screen(load(p), palette::scale(c, a)), x, y);
            }
        }
    }
}

impl Glow {
    fn extent(&self) -> f32 {
        (self.r * 3.0).max(self.flare) + 1.0
    }

    fn boxes(&self, w: u32, h: u32, out: &mut Vec<DirtyRect>) {
        let e = self.extent();
        if let Some(r) = clip_rect(self.c[0] - e, self.c[1] - e, self.c[0] + e, self.c[1] + e, w, h) {
            out.push(r);
        }
    }

    fn draw(&self, chunk: &mut [u8], stride: usize, y_base: i32, r: DirtyRect) {
        let inv_r2 = 1.0 / (self.r * self.r).max(0.05);
        let thin = if self.spike > 0.0 { self.spike } else { (self.r * 0.35).max(0.55) };
        for y in r.y0..r.y1 {
            let dy = y as f32 + 0.5 - self.c[1];
            for x in r.x0..r.x1 {
                let dx = x as f32 + 0.5 - self.c[0];
                let d2 = (dx * dx + dy * dy) * inv_r2;
                let mut v = if d2 < 9.0 { exp_neg(d2) } else { 0.0 };
                if self.flare > 0.0 {
                    // Needle arms: bright at the core, tapering in width and light to the tips.
                    let arm = |along: f32, across: f32| {
                        let k = (1.0 - along.abs() / self.flare).max(0.0);
                        let q = across / (thin * (0.5 + 0.5 * k));
                        k * k * k * exp_neg(q * q)
                    };
                    v += 0.75 * (arm(dx, dy) + arm(dy, dx));
                }
                let a = v.min(1.0) * self.alpha;
                if a <= 0.002 {
                    continue;
                }
                let p = px_at(chunk, stride, y_base, x, y);
                store(p, screen(load(p), palette::scale(self.color, a)), x, y);
            }
        }
    }
}

impl Ring {
    fn boxes(&self, w: u32, h: u32, out: &mut Vec<DirtyRect>) {
        let (ex, ey) = (self.rx + self.hw + 1.5, self.ry + self.hw + 1.5);
        if let Some(r) = clip_rect(self.c[0] - ex, self.c[1] - ey, self.c[0] + ex, self.c[1] + ey, w, h) {
            out.push(r);
        }
    }

    fn draw(&self, chunk: &mut [u8], stride: usize, y_base: i32, r: DirtyRect) {
        let (irx2, iry2) = (1.0 / (self.rx * self.rx).max(0.25), 1.0 / (self.ry * self.ry).max(0.25));
        for y in r.y0..r.y1 {
            let dy = y as f32 + 0.5 - self.c[1];
            for x in r.x0..r.x1 {
                let dx = x as f32 + 0.5 - self.c[0];
                let q = (dx * dx * irx2 + dy * dy * iry2).sqrt();
                // Distance to the ellipse ≈ |q - 1| / |∇q|.
                let gx = dx * irx2;
                let gy = dy * iry2;
                let g = (gx * gx + gy * gy).sqrt() / q.max(1e-3);
                let dist = (q - 1.0).abs() / g.max(1e-4);
                let cov = (self.hw + 0.5 - dist).clamp(0.0, 1.0);
                let a = cov * self.alpha;
                if a <= 0.002 {
                    continue;
                }
                let p = px_at(chunk, stride, y_base, x, y);
                store(p, screen(load(p), palette::scale(self.color, a)), x, y);
            }
        }
    }
}

impl Petal {
    fn extent(&self) -> f32 {
        self.len * 0.62 + 1.5
    }

    fn boxes(&self, w: u32, h: u32, out: &mut Vec<DirtyRect>) {
        let e = self.extent();
        if let Some(r) = clip_rect(self.c[0] - e, self.c[1] - e, self.c[0] + e, self.c[1] + e, w, h) {
            out.push(r);
        }
    }

    /// Signed distance-like value of the petal outline in local units (`< 0` inside): an obovate
    /// blade from the stem (`u = 0`) to two rounded lobes split by the notch at `u = 1`.
    fn shape(u: f32, v: f32) -> f32 {
        let av = v.abs();
        let hw = 0.37 * u.max(0.0).powf(0.55) * (1.0 - 0.27 * u);
        let side = av - hw;
        let stem = -u;
        let top = 1.0 - 0.32 * (av / 0.28).powi(3) - 0.17 * (1.0 - av / 0.085).max(0.0);
        side.max(stem).max(u - top)
    }

    fn draw(&self, chunk: &mut [u8], stride: usize, y_base: i32, r: DirtyRect) {
        let (s, c) = self.roll;
        // Never fully edge-on: a petal is curved, so it keeps some width as it flips.
        let lu = self.len * self.fu.abs().max(0.28);
        let lv = self.len * self.fv.abs().max(0.28);
        let flip_u = self.fu < 0.0;
        // One local unit in px (smallest axis), for the anti-aliased edge.
        let unit_px = lu.min(lv);
        let edge_px = (0.10 * unit_px).max(1.1);
        let facing = (self.fu * self.fv).abs();
        let shade = (0.62 + 0.38 * facing) * if self.fu * self.fv < 0.0 { 0.86 } else { 1.0 };
        for y in r.y0..r.y1 {
            let dy = y as f32 + 0.5 - self.c[1];
            for x in r.x0..r.x1 {
                let dx = x as f32 + 0.5 - self.c[0];
                let a_ = dx * c + dy * s;
                let b_ = -dx * s + dy * c;
                let mut u = a_ / lu;
                if flip_u {
                    u = -u;
                }
                let u = u + 0.5;
                let v = b_ / lv;
                let sd_px = Self::shape(u, v) * unit_px;
                let cov = (0.5 - sd_px).clamp(0.0, 1.0);
                if cov <= 0.0 {
                    continue;
                }
                let mut col = mix(self.base, self.light, (u * 0.75).clamp(0.0, 1.0));
                if self.vein_k > 0.0 {
                    let vw = exp_neg((v / 0.03).powi(2)) * smoothstep(0.05, 0.22, u) * (1.0 - smoothstep(0.5, 0.78, u));
                    col = mix(col, self.vein, self.vein_k * vw);
                }
                col = palette::scale(col, shade);
                // Moonlit pearl rim along the outline.
                let ew = (1.0 + sd_px / edge_px).clamp(0.0, 1.0);
                col = mix(col, self.pearl, 0.55 * ew * (0.55 + 0.45 * facing));
                let a = cov * self.alpha;
                let p = px_at(chunk, stride, y_base, x, y);
                let d = load(p);
                store(p, mix(d, col, a), x, y);
            }
        }
    }
}

impl Sprite {
    fn boxes(&self, w: u32, h: u32, out: &mut Vec<DirtyRect>) {
        match self {
            Sprite::Line(l) => l.boxes(w, h, out),
            Sprite::Glow(g) => g.boxes(w, h, out),
            Sprite::Ring(r) => r.boxes(w, h, out),
            Sprite::Petal(p) => p.boxes(w, h, out),
        }
    }

    fn draw(&self, chunk: &mut [u8], stride: usize, y_base: i32, r: DirtyRect) {
        match self {
            Sprite::Line(l) => l.draw(chunk, stride, y_base, r),
            Sprite::Glow(g) => g.draw(chunk, stride, y_base, r),
            Sprite::Ring(x) => x.draw(chunk, stride, y_base, r),
            Sprite::Petal(p) => p.draw(chunk, stride, y_base, r),
        }
    }
}

// ---------------------------------------------------------------------------
// Shared scene core: cached backdrop + dirty-rect sprite compositing
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct BackdropKey {
    w: u32,
    h: u32,
    color: LiveColor,
    accent: [u8; 3],
    hue_step: i32,
}

/// Restore / sprite work below this many pixels stays on the calling thread.
const POOL_MIN_PX: i64 = 48_000;

struct SceneCore {
    key: Option<BackdropKey>,
    /// Dithered backdrop, BGRA bytes, row-major.
    backdrop: Vec<u8>,
    /// Sprite boxes of the frame the surface holds (`None` = no valid previous frame).
    prev: Option<Vec<DirtyRect>>,
    color: LiveColor,
    accent: [u8; 3],
}

impl SceneCore {
    fn new() -> Self {
        Self { key: None, backdrop: Vec::new(), prev: None, color: LiveColor::Default, accent: [0, 120, 215] }
    }

    /// The backdrop key of this frame (`accent` only matters for `Follow Accent`).
    fn key_for(&self, w: u32, h: u32, phase: f32) -> BackdropKey {
        BackdropKey {
            w,
            h,
            color: self.color,
            accent: if self.color == LiveColor::Accent { self.accent } else { [0; 3] },
            hue_step: hue_step(self.color, phase),
        }
    }

    /// Rebuild the backdrop when the key changed; `row(y, acc)` fills one row of float colour.
    fn ensure_backdrop(&mut self, key: BackdropKey, row: &(dyn Fn(usize, &mut [Rgb]) + Sync)) {
        if self.key == Some(key) && self.backdrop.len() == (key.w * key.h * 4) as usize {
            return;
        }
        self.key = Some(key);
        self.prev = None;
        let (iw, ih) = (key.w as usize, key.h as usize);
        let stride = iw * 4;
        self.backdrop.clear();
        self.backdrop.resize(stride * ih, 255);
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
                row(y, &mut acc);
                for (x, (p, c)) in out.as_chunks_mut::<4>().0.iter_mut().zip(&acc).enumerate() {
                    let d = dither(x, y);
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

    /// Composite `sprites` over the cached backdrop (see the module docs).
    fn render(&mut self, dst: &mut [u8], w: u32, h: u32, sprites: &[Sprite], incremental: bool) -> LiveDirty {
        let (iw, ih) = (w as usize, h as usize);
        let stride = iw * 4;
        let mut items: Vec<(u32, DirtyRect)> = Vec::with_capacity(sprites.len() * 2);
        let mut tmp = Vec::new();
        for (i, s) in sprites.iter().enumerate() {
            tmp.clear();
            s.boxes(w, h, &mut tmp);
            items.extend(tmp.iter().map(|r| (i as u32, *r)));
        }
        let new_boxes: Vec<DirtyRect> = items.iter().map(|it| it.1).collect();
        let mut rects: Vec<DirtyRect> = Vec::new();
        let mut inc = incremental && self.prev.is_some();
        if inc {
            rects.extend(self.prev.as_deref().unwrap_or(&[]));
            rects.extend(&new_boxes);
            inc = merge_rects(&mut rects, 1);
        }
        let area = |rs: &[DirtyRect]| rs.iter().map(|r| i64::from(r.x1 - r.x0) * i64::from(r.y1 - r.y0)).sum::<i64>();
        let work = if inc { area(&rects) } else { (iw * ih) as i64 };
        let pool = live_pool();
        let parts = if work < POOL_MIN_PX || ih < 64 { 1 } else { pool.workers().min(ih / 16).max(1) };
        let per = ih.div_ceil(parts);
        let spans: Vec<(usize, usize)> = (0..parts).map(|i| (i * per, ((i + 1) * per).min(ih))).filter(|s| s.0 < s.1).collect();
        let backdrop = &self.backdrop;
        let rects_ref = &rects;
        let items_ref = &items;
        let jobs = split_rows(&mut dst[..ih * stride], stride, &spans);
        let job = |i: usize| {
            let mut g = lock(&jobs[i]);
            let (y0, y1, ref mut chunk) = *g;
            let (cy0, cy1) = (y0 as i32, y1 as i32);
            if inc {
                for r in rects_ref {
                    let (ra, rb) = (r.y0.max(cy0), r.y1.min(cy1));
                    for y in ra..rb {
                        let src = y as usize * stride;
                        let dsto = (y - cy0) as usize * stride;
                        let (a, b) = (r.x0 as usize * 4, r.x1 as usize * 4);
                        chunk[dsto + a..dsto + b].copy_from_slice(&backdrop[src + a..src + b]);
                    }
                }
            } else {
                chunk.copy_from_slice(&backdrop[y0 * stride..y1 * stride]);
            }
            for (si, r) in items_ref {
                let clipped = DirtyRect { x0: r.x0, x1: r.x1, y0: r.y0.max(cy0), y1: r.y1.min(cy1) };
                if !clipped.is_empty() {
                    sprites[*si as usize].draw(chunk, stride, cy0, clipped);
                }
            }
        };
        if jobs.len() == 1 {
            job(0);
        } else {
            pool.run(jobs.len(), &job);
        }
        drop(jobs);
        self.prev = Some(new_boxes);
        if inc {
            LiveDirty::Rects(rects)
        } else {
            LiveDirty::Full
        }
    }
}

/// Crisp pinpoint star into row `y` of float colour: a tight Gaussian core (σ ≈ 0.45–0.8 px, at
/// any resolution) and, with `glint > 0`, a tiny 4-point diamond glint of that arm length (px).
fn paint_star(acc: &mut [Rgb], y: usize, st: &BgStar, glint: f32) {
    let reach = if glint > 0.0 { glint + 1.0 } else { 2.0 };
    let dy = y as f32 + 0.5 - st.y;
    if dy.abs() > reach {
        return;
    }
    let sigma = 0.42 + 0.38 * st.lum.min(1.0);
    let inv = 1.0 / (2.0 * sigma * sigma);
    let x0 = (st.x - reach).floor().max(0.0) as usize;
    let x1 = ((st.x + reach).ceil() as usize).min(acc.len());
    for (x, dst) in acc.iter_mut().enumerate().take(x1).skip(x0) {
        let dx = x as f32 + 0.5 - st.x;
        let mut v = exp_neg((dx * dx + dy * dy) * inv);
        if glint > 0.0 {
            let arm = |along: f32, across: f32| {
                let k = (1.0 - along.abs() / glint).max(0.0);
                let q = across / 0.42;
                0.55 * k * k * exp_neg(q * q)
            };
            v += arm(dx, dy) + arm(dy, dx);
        }
        let a = (st.lum * v * 1.25).min(1.0);
        if a > 0.002 {
            *dst = mix(*dst, st.color, a);
        }
    }
}

/// Diamond-glint arm length (px) of the brightest backdrop stars at screen height `h`.
fn glint_len(h: u32) -> f32 {
    (3.6 * (h as f32 / 1080.0).sqrt()).max(2.5)
}

/// Star count for screen `w × h`: `base` at 1080p and below, scaling with `√area` (stars) or the
/// area (fine dust) above, so a 4K sky gains detail instead of getting sparser.
fn star_count(base: u32, w: u32, h: u32, by_area: bool) -> u32 {
    let ratio = (f64::from(w) * f64::from(h) / (1920.0 * 1080.0)).max(1.0);
    (f64::from(base) * if by_area { ratio } else { ratio.sqrt() }) as u32
}

/// A baked backdrop star (also the anchor of a twinkle sprite).
#[derive(Clone, Copy, Debug)]
struct BgStar {
    x: f32,
    y: f32,
    lum: f32,
    color: Rgb,
}

const STAR_TINTS: [u32; 4] = [0xe6eeff, 0xfffaf0, 0xc4d8ff, 0xffe8cc];

/// Twinkle sprite for `star` at the scene clock `t` (`None` while it rests).
fn twinkle(star: &BgStar, i: u32, t: f32, s: f32, color: Rgb) -> Option<Sprite> {
    let rate = 1.6 + 2.2 * rnd(i, 71);
    let v = (t * rate + TAU * rnd(i, 72)).sin().max(0.0).powi(4);
    (v > 0.02).then(|| {
        // A pinpoint core with hair-thin glint spikes (sizes grow only with √scale: crisp at 4K).
        let k = s.sqrt();
        Sprite::Glow(Glow { c: [star.x, star.y], r: (0.75 * k).max(0.6), color, alpha: 0.8 * v, flare: (5.0 * k).max(3.0), spike: (0.38 * k).max(0.4) })
    })
}

// ---------------------------------------------------------------------------
// Scene A: Midnight Rain
// ---------------------------------------------------------------------------

const RAIN_SKY: [(f32, u32); 3] = [(0.0, 0x070a18), (0.5, 0x101730), (1.0, 0x191d38)];
/// Signature neon bokeh: warm amber, city cyan, sakura rose, violet.
const RAIN_BOKEH: [u32; 4] = [0xffb86c, 0x38bdf8, 0xff6b9d, 0xa78bfa];
const RAIN_BOKEH_COUNT: u32 = 22;
/// Rain slant from vertical (≈ 11°).
const RAIN_SLANT: f32 = 0.192;
/// `(drops, length / h, half-width px @1080p, opacity, fall speed in h per clock unit, colour)`.
const RAIN_LAYERS: [(u32, f32, f32, f32, f32, u32); 3] = [
    (50, 0.030, 0.50, 0.17, 2.2, 0x8ca0c8),
    (40, 0.055, 0.75, 0.30, 3.0, 0xb9d7f5),
    (20, 0.100, 1.15, 0.50, 4.0, 0xe1f0ff),
];
const RIPPLES: u32 = 14;
/// Wet reflection band: bottom 14 % of the screen.
const RAIN_REFLECT_Y: f32 = 0.86;

#[derive(Clone, Copy, Debug)]
struct Bokeh {
    x: f32,
    y: f32,
    r: f32,
    color: Rgb,
    lum: f32,
}

/// Bokeh palette of a theme (four colours).
fn rain_palette(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 4] {
    let sig = RAIN_BOKEH.map(hex);
    if let Some(t) = theme_tones(color, accent) {
        return [t.glow, t.core, t.second, mix(t.glow, t.second, 0.5)];
    }
    sig.map(|c| hue_rot(c, hue))
}

pub struct MidnightRainEngine {
    core: SceneCore,
}

impl Default for MidnightRainEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl MidnightRainEngine {
    pub fn new() -> Self {
        Self { core: SceneCore::new() }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.core.color = color;
        self.core.accent = accent;
    }

    fn bokeh(w: u32, h: u32, pal: &[Rgb; 4]) -> Vec<Bokeh> {
        let (wf, hf) = (w as f32, h as f32);
        (0..RAIN_BOKEH_COUNT)
            .map(|i| {
                // Clustered towards the horizon (y 48 %..92 %), sizes mixed.
                let y = 0.48 + 0.44 * rnd(i, 2).powf(0.8);
                Bokeh {
                    x: (0.02 + 0.96 * (i as f32 + rnd(i, 1)) / RAIN_BOKEH_COUNT as f32) * wf,
                    y: y * hf,
                    r: (0.012 + 0.034 * rnd(i, 3).powi(2)) * hf,
                    color: pal[(hash32(i ^ 0xb0c) % 4) as usize],
                    lum: 0.30 + 0.40 * rnd(i, 4),
                }
            })
            .collect()
    }

    fn backdrop_row(y: usize, acc: &mut [Rgb], w: u32, h: u32, bokeh: &[Bokeh], sky: &[(f32, Rgb)]) {
        let (wf, hf) = (w as f32, h as f32);
        let yf = y as f32 / hf;
        let base = gradient(sky, yf);
        acc.fill(base);
        let py = y as f32 + 0.5;
        // Soft city haze behind the lights (their mean colour).
        let haze = 0.05 * exp_neg(((yf - 0.76) / 0.16).powi(2));
        if haze > 0.002 && !bokeh.is_empty() {
            let mean = bokeh.iter().fold([0.0; 3], |a, b| [a[0] + b.color[0], a[1] + b.color[1], a[2] + b.color[2]]);
            let c = palette::scale(mean, haze / bokeh.len() as f32);
            for p in acc.iter_mut() {
                *p = screen(*p, c);
            }
        }
        for b in bokeh {
            let reach = b.r * 2.2;
            if (py - b.y).abs() > reach {
                continue;
            }
            let (xa, xb) = (((b.x - reach).floor().max(0.0)) as usize, ((b.x + reach).ceil().min(wf - 1.0)) as usize);
            let dy = py - b.y;
            for (x, dst) in acc.iter_mut().enumerate().take(xb + 1).skip(xa) {
                let dx = x as f32 + 0.5 - b.x;
                let d = (dx * dx + dy * dy).sqrt() / b.r;
                // Lens bokeh: luminous filled disc, gently brighter rim, soft feathered edge,
                // faint outer glow.
                let feather = (2.5 / b.r).max(0.07);
                let body = (0.62 + 0.26 * smoothstep(0.6, 0.95, d)) * (1.0 - smoothstep(1.0 - feather, 1.0 + feather, d));
                let halo = 0.12 * exp_neg((d - 1.0).max(0.0) * 3.0);
                let v = (body + halo) * b.lum;
                if v > 0.001 {
                    *dst = screen(*dst, palette::scale(b.color, v));
                }
            }
        }
        // Wet street reflection: darker band, vertical smears of the lights, a cool sheen line.
        if yf >= RAIN_REFLECT_Y {
            let depth = (yf - RAIN_REFLECT_Y) / (1.0 - RAIN_REFLECT_Y);
            let sheen = 0.05 * exp_neg(((yf - RAIN_REFLECT_Y - 0.004) / 0.004).powi(2));
            let wobble = 0.65 + 0.35 * (y as f32 * 0.9 * 1080.0 / hf).sin();
            for (x, p) in acc.iter_mut().enumerate() {
                *p = palette::scale(*p, 0.80 + 0.08 * depth);
                *p = screen(*p, palette::scale([150.0, 190.0, 255.0], sheen));
                for b in bokeh {
                    let dx = (x as f32 + 0.5 - b.x) / (b.r * 0.65);
                    if dx.abs() < 3.0 {
                        let v = 0.16 * b.lum * exp_neg(dx * dx) * wobble * (1.0 - 0.6 * depth);
                        *p = screen(*p, palette::scale(b.color, v));
                    }
                }
            }
        }
    }

    fn sprites(&self, w: u32, h: u32, phase: f32, pal: &[Rgb; 4]) -> Vec<Sprite> {
        let (wf, hf) = (w as f32, h as f32);
        let s = hf / 1080.0;
        let t = f64::from(phase);
        let tones = theme_tones(self.core.color, self.core.accent);
        let hue = sprite_hue(self.core.color, phase);
        let tint = |c: Rgb| match &tones {
            Some(tn) => mix(c, tn.core, 0.35),
            None => hue_rot(c, &hue).map(|v| v.max(0.0)),
        };
        let mut out = Vec::with_capacity(160);
        let (sl, cl) = (RAIN_SLANT, (1.0 - RAIN_SLANT * RAIN_SLANT).sqrt());
        let pad = 0.06 * hf;
        let span_x = wf + 2.0 * pad;
        let mut id = 0u32;
        for (layer, &(n, len_f, hw, alpha, speed, col)) in RAIN_LAYERS.iter().enumerate() {
            let len = len_f * hf;
            let margin = len / hf + 0.02;
            let color = tint(hex(col));
            for _ in 0..n {
                let i = id;
                id += 1;
                let v = f64::from(speed * (0.85 + 0.3 * rnd(i, 11))) / f64::from(1.0 + 2.0 * margin);
                let p = f64::from(rnd(i, 12)) + t * v;
                let cycle = p.floor() as u32;
                let fy = (p - p.floor()) as f32;
                let y_head = (fy * (1.0 + 2.0 * margin) - margin) * hf;
                let x0 = rnd(i ^ cycle.wrapping_mul(0x9e37), 13) * span_x;
                let x_head = (x0 + y_head * sl / cl).rem_euclid(span_x) - pad;
                let head = [x_head, y_head];
                let tail = [x_head - sl * len, y_head - cl * len];
                // Width grows only with √scale: razor-crisp 1–3 px streaks at 4K.
                let hw1 = (hw * s.sqrt()).max(0.5);
                let glint = if layer == 2 { mix(color, pal[(i % 4) as usize], 0.45) } else { color };
                out.push(Sprite::line(
                    tail,
                    head,
                    hw1 * 0.4,
                    hw1,
                    color,
                    glint,
                    0.0,
                    alpha,
                    1.4,
                    false,
                ));
                if layer == 2 {
                    out.push(Sprite::Glow(Glow { c: head, r: (1.1 * s.sqrt()).max(0.9), color: mix(glint, [255.0; 3], 0.4), alpha: 0.45, flare: 0.0, spike: 0.0 }));
                }
            }
        }
        // Ripples where drops land in the reflection band.
        let ring_col = tint([170.0, 200.0, 240.0]);
        for j in 0..RIPPLES {
            let p = f64::from(rnd(j, 21)) + t * f64::from(1.1 + 0.5 * rnd(j, 22));
            let cycle = p.floor() as u32;
            let life = (p - p.floor()) as f32;
            let k = j ^ cycle.wrapping_mul(0x85eb);
            let c = [(0.03 + 0.94 * rnd(k, 23)) * wf, (0.85 + 0.13 * rnd(k, 24)) * hf];
            let rmax = (0.018 + 0.02 * rnd(k, 25)) * wf.min(hf * 1.78);
            let rx = rmax * (0.12 + 0.88 * life);
            let a = 0.32 * (1.0 - life).powf(1.6) * smoothstep(0.0, 0.06, life);
            if a < 0.01 {
                continue;
            }
            let hw = (0.65 * s.sqrt()).max(0.45);
            out.push(Sprite::Ring(Ring { c, rx, ry: rx * 0.24, hw, color: ring_col, alpha: a }));
            out.push(Sprite::Ring(Ring { c, rx: rx * 0.6, ry: rx * 0.6 * 0.24, hw, color: ring_col, alpha: a * 0.55 }));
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
        let key = self.core.key_for(w, h, phase);
        let bg_pal = rain_palette(key.color, key.accent, &step_hue(key.color, key.hue_step));
        let bokeh = Self::bokeh(w, h, &bg_pal);
        let tones = theme_tones(key.color, key.accent);
        let sky: Vec<(f32, Rgb)> = RAIN_SKY.iter().map(|&(p, c)| (p, tones.map_or(hex(c), |tn| mix(hex(c), with_luma(tn.glow, luma(hex(c))), 0.25)))).collect();
        self.core.ensure_backdrop(key, &|y, acc| Self::backdrop_row(y, acc, w, h, &bokeh, &sky));
        let pal = rain_palette(self.core.color, self.core.accent, &sprite_hue(self.core.color, phase));
        let sprites = self.sprites(w, h, phase, &pal);
        self.core.render(dst, w, h, &sprites, incremental)
    }
}

// ---------------------------------------------------------------------------
// Scene B: Sakura Night
// ---------------------------------------------------------------------------

const SAKURA_SKY: [(f32, u32); 3] = [(0.0, 0x070816), (0.5, 0x13112b), (1.0, 0x22183a)];
const MOON_X: f32 = 0.76;
const MOON_Y: f32 = 0.22;
const MOON_R: f32 = 0.052;
const SAKURA_STARS: u32 = 110;
const SAKURA_TWINKLES: u32 = 14;
/// `(petals, length / h, fall speed in h per clock unit, opacity)`: distant specks, mid, foreground.
const PETAL_LAYERS: [(u32, f32, f32, f32); 3] = [(18, 0.008, 0.10, 0.55), (22, 0.021, 0.15, 0.82), (16, 0.042, 0.22, 0.97)];

/// Petal colours of a theme: `(mid base, foreground base, light, pearl, vein)`.
fn petal_colors(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 5] {
    let h = |cs: [u32; 5]| cs.map(hex);
    match color {
        LiveColor::Borealis => h([0x6ef0d2, 0x8ff5dc, 0xc0fff0, 0xecfffa, 0x1fa896]),
        LiveColor::Crimson => h([0xff4d6d, 0xff8fa3, 0xffb3c1, 0xffe0e6, 0xa8203c]),
        LiveColor::Gold => h([0xffc94a, 0xffd166, 0xffe6a0, 0xfff8dc, 0xc8821e]),
        LiveColor::Violet => h([0xb565f5, 0xc77dff, 0xe0beff, 0xf5ebff, 0x7a36be]),
        LiveColor::Emerald => h([0x4cc97a, 0x6ee08e, 0xaaf5be, 0xe6ffec, 0x1e7a44]),
        LiveColor::Accent => {
            let t = palette::tones(color, accent, 0.0).expect("accent tones");
            [t.glow, mix(t.glow, t.core, 0.4), t.core, mix(t.core, [255.0; 3], 0.7), palette::scale(t.glow, 0.55)]
        }
        LiveColor::Default | LiveColor::HueShift => h([0xff9ec7, 0xffb8d8, 0xffd6e8, 0xfff0f6, 0xd95b96]).map(|c| hue_rot(c, hue)),
    }
}

pub struct SakuraNightEngine {
    core: SceneCore,
    stars: Vec<BgStar>,
    stars_for: (u32, u32),
}

impl Default for SakuraNightEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl SakuraNightEngine {
    pub fn new() -> Self {
        Self { core: SceneCore::new(), stars: Vec::new(), stars_for: (0, 0) }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.core.color = color;
        self.core.accent = accent;
    }

    fn make_stars(w: u32, h: u32) -> Vec<BgStar> {
        let (wf, hf) = (w as f32, h as f32);
        let (mx, my, mr) = (MOON_X * wf, MOON_Y * hf, MOON_R * hf);
        let n = star_count(SAKURA_STARS, w, h, false);
        let mut out = Vec::with_capacity(n as usize);
        let mut i = 0u32;
        while out.len() < n as usize && i < n * 4 {
            let (x, y) = (rnd(i, 31) * (wf - 2.0) + 1.0, (0.02 + 0.68 * rnd(i, 32)) * hf);
            let dm = ((x - mx).powi(2) + (y - my).powi(2)).sqrt() / mr;
            if dm > 2.8 {
                let lum = (0.22 + 0.7 * rnd(i, 33).powf(2.0)) * (1.0 - 0.5 * smoothstep(0.4, 0.72, y / hf)) * smoothstep(2.8, 6.0, dm).max(0.45);
                out.push(BgStar { x, y, lum, color: hex(STAR_TINTS[(hash32(i) % 4) as usize]) });
            }
            i += 1;
        }
        // Brightest first: the twinkles use the head of the list.
        out.sort_by(|a, b| b.lum.total_cmp(&a.lum));
        out
    }

    fn backdrop_row(y: usize, acc: &mut [Rgb], w: u32, h: u32, stars: &[BgStar], sky: &[(f32, Rgb)], halo: &[Rgb; 3]) {
        let (wf, hf) = (w as f32, h as f32);
        let yf = y as f32 / hf;
        let mut base = gradient(sky, yf);
        // Low plum horizon glow.
        base = screen(base, palette::scale([70.0, 34.0, 84.0], 0.22 * exp_neg((1.0 - yf) / 0.12)));
        acc.fill(base);
        let (mx, my, mr) = (MOON_X * wf, MOON_Y * hf, MOON_R * hf);
        let py = y as f32 + 0.5;
        let reach = mr * 10.0;
        if (py - my).abs() < reach {
            let dy = py - my;
            let (xa, xb) = ((mx - reach).max(0.0) as usize, ((mx + reach).ceil() as usize).min(w as usize));
            for (x, dst) in acc.iter_mut().enumerate().take(xb).skip(xa) {
                let dx = x as f32 + 0.5 - mx;
                let d = (dx * dx + dy * dy).sqrt() / mr;
                let e = (d - 1.0).max(0.0);
                // Layered atmospheric halo: tight silver, mid lavender, wide faint violet.
                let hv = [0.36 * exp_neg(e / 0.22), 0.17 * exp_neg(e / 0.9), 0.07 * exp_neg(e / 3.0)];
                let mut p = *dst;
                for k in 0..3 {
                    p = screen(p, palette::scale(halo[k], hv[k]));
                }
                if d < 1.0 + 2.0 / mr {
                    // Moon disc: limb darkening + soft maria, anti-aliased rim.
                    let cov = ((1.0 - d) * mr + 0.5).clamp(0.0, 1.0);
                    let mu = (1.0 - (d * d).min(1.0)).sqrt();
                    let maria = value_noise(dx / mr * 1.6 + 7.0, dy / mr * 1.6 + 3.0, 5) * 0.75 + value_noise(dx / mr * 3.2, dy / mr * 3.2, 6) * 0.25;
                    let lum = (0.84 + 0.16 * mu) * (1.0 - 0.08 * smoothstep(0.4, 0.8, maria));
                    p = mix(p, palette::scale([248.0, 244.0, 255.0], lum), cov);
                }
                *dst = p;
            }
        }
        let glint = glint_len(h);
        for (i, st) in stars.iter().enumerate() {
            if (st.y - py).abs() < glint + 1.5 {
                paint_star(acc, y, st, if i < 8 { glint } else { 0.0 });
            }
        }
    }

    fn sprites(&self, w: u32, h: u32, phase: f32) -> Vec<Sprite> {
        let (wf, hf) = (w as f32, h as f32);
        let s = hf / 1080.0;
        let t = f64::from(phase);
        let tf = phase;
        let hue = sprite_hue(self.core.color, phase);
        let [mid, fore, light, pearl, vein] = petal_colors(self.core.color, self.core.accent, &hue);
        let mut out = Vec::with_capacity(80);
        let tw_col = mix([255.0; 3], light, 0.2);
        for (i, st) in self.stars.iter().take(SAKURA_TWINKLES as usize).enumerate() {
            if let Some(sp) = twinkle(st, i as u32 + 500, tf, s, tw_col) {
                out.push(sp);
            }
        }
        let pad = 0.08 * hf;
        let span_x = wf + 2.0 * pad;
        let mut id = 0u32;
        for (layer, &(n, len_f, vy, alpha)) in PETAL_LAYERS.iter().enumerate() {
            let len = (len_f * hf).max(3.0);
            let margin = len / hf + 0.03;
            for _ in 0..n {
                let i = id;
                id += 1;
                // 70 % drift with the breeze to the right, the rest against it.
                let dir = if rnd(i, 40) < 0.7 { 1.0 } else { -1.0 };
                let v = f64::from(vy * (0.8 + 0.4 * rnd(i, 41))) / f64::from(1.0 + 2.0 * margin);
                let p = f64::from(rnd(i, 42)) + t * v;
                let cycle = p.floor() as u32;
                let fy = (p - p.floor()) as f32;
                let y = (fy * (1.0 + 2.0 * margin) - margin) * hf;
                let ph = TAU * rnd(i, 43);
                let sway = 0.03 * hf * (tf * (0.9 + 0.6 * rnd(i, 44)) + ph).sin();
                let flutter = 0.012 * hf * (tf * (2.1 + rnd(i, 45)) + ph * 1.7).sin();
                let x0 = rnd(i ^ cycle.wrapping_mul(0x2f6b), 46) * span_x;
                let x = (x0 + dir * 0.85 * (y + margin * hf) + sway).rem_euclid(span_x) - pad;
                let yaw = TAU * rnd(i, 47) + tf * (0.8 + 1.2 * rnd(i, 48));
                let pitch = TAU * rnd(i, 49) + tf * (1.0 + 1.6 * rnd(i, 50));
                let roll = TAU * rnd(i, 51) + dir * tf * (0.3 + 0.6 * rnd(i, 52));
                let (base, vein_k, lt) = match layer {
                    0 => (mix(mid, pearl, 0.5), 0.0, mix(light, pearl, 0.5)),
                    1 => (mid, 0.18, light),
                    _ => (fore, 0.38, light),
                };
                out.push(Sprite::Petal(Petal {
                    c: [x, y + flutter],
                    len,
                    roll: roll.sin_cos(),
                    fu: yaw.cos(),
                    fv: pitch.cos(),
                    base,
                    light: lt,
                    pearl,
                    vein,
                    vein_k,
                    alpha,
                }));
            }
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
        if self.stars_for != (w, h) {
            self.stars = Self::make_stars(w, h);
            self.stars_for = (w, h);
        }
        let key = self.core.key_for(w, h, phase);
        let bh = step_hue(key.color, key.hue_step);
        let tones = theme_tones(key.color, key.accent);
        let halo = [[215.0, 210.0, 255.0], [170.0, 160.0, 240.0], [120.0, 100.0, 200.0]].map(|c| match &tones {
            Some(tn) => mix(c, with_luma(tn.core, luma(c)), 0.28),
            None => hue_rot(c, &bh),
        });
        let sky: Vec<(f32, Rgb)> = SAKURA_SKY.iter().map(|&(p, c)| (p, hex(c))).collect();
        let stars = &self.stars;
        self.core.ensure_backdrop(key, &|y, acc| Self::backdrop_row(y, acc, w, h, stars, &sky, &halo));
        let sprites = self.sprites(w, h, phase);
        self.core.render(dst, w, h, &sprites, incremental)
    }
}

// ---------------------------------------------------------------------------
// Scene C: Twilight Comets
// ---------------------------------------------------------------------------

const DUSK_SKY: [(f32, u32); 5] = [(0.0, 0x05091a), (0.35, 0x111c42), (0.62, 0x3b1d5a), (0.82, 0x6e2b62), (1.0, 0x8a3b58)];
const DUSK_STARS: u32 = 180;
const DUST_STARS: u32 = 240;
const DUSK_TWINKLES: u32 = 28;
/// Comet glide angle below the horizontal (≈ 24°).
const COMET_ANGLE: f32 = 24.0 * PI / 180.0;
/// `(cycle period in clock units, visible share of the cycle, tail length / w, size)`.
const COMETS: [(f32, f32, f32, f32); 2] = [(15.0, 1.0, 0.26, 1.0), (21.0, 0.62, 0.17, 0.72)];
/// `(period in clock units, visible share)` of the quick shooting stars.
const SHOOTING: [(f32, f32); 2] = [(2.6, 0.14), (3.7, 0.12)];

/// Comet colours: `(mist end, mist head, core end, core head, halo, nucleus)`.
fn comet_colors(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> [Rgb; 6] {
    match theme_tones(color, accent) {
        Some(t) => [t.second, mix(t.glow, t.second, 0.5), t.glow, mix(t.core, [255.0; 3], 0.4), t.core, [255.0, 250.0, 238.0]],
        None => [hex(0xff7ac6), [130.0, 120.0, 255.0], [80.0, 150.0, 255.0], hex(0xa8f0ff), [150.0, 230.0, 255.0], [255.0, 246.0, 222.0]]
            .map(|c| hue_rot(c, hue)),
    }
}

pub struct TwilightCometsEngine {
    core: SceneCore,
    stars: Vec<BgStar>,
    dust: Vec<BgStar>,
    stars_for: (u32, u32),
}

impl Default for TwilightCometsEngine {
    fn default() -> Self {
        Self::new()
    }
}

/// Signed distance (in h units) from the Milky Way's diagonal axis, lower-left → upper-right.
fn milky_way_d(xn: f32, yn: f32, aspect: f32) -> f32 {
    // Axis through (0.05·w, 0.80·h) and (0.95·w, 0.04·h), measured in h units.
    let (ax, ay, bx, by) = (0.05 * aspect, 0.80, 0.95 * aspect, 0.04);
    let (dx, dy) = (bx - ax, by - ay);
    let l = (dx * dx + dy * dy).sqrt();
    ((xn * aspect - ax) * dy - (yn - ay) * dx) / l
}

impl TwilightCometsEngine {
    pub fn new() -> Self {
        Self { core: SceneCore::new(), stars: Vec::new(), dust: Vec::new(), stars_for: (0, 0) }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.core.color = color;
        self.core.accent = accent;
    }

    fn make_stars(w: u32, h: u32) -> (Vec<BgStar>, Vec<BgStar>) {
        let (wf, hf) = (w as f32, h as f32);
        let mut stars: Vec<BgStar> = (0..star_count(DUSK_STARS, w, h, false))
            .map(|i| {
                let y = (0.01 + 0.71 * rnd(i, 61).powf(1.25)) * hf;
                let lum = (0.2 + 0.78 * rnd(i, 62).powf(2.4)) * (1.0 - 0.7 * smoothstep(0.42, 0.74, y / hf));
                BgStar { x: rnd(i, 60) * (wf - 2.0) + 1.0, y, lum, color: hex(STAR_TINTS[(hash32(i ^ 7) % 4) as usize]) }
            })
            .collect();
        stars.sort_by(|a, b| b.lum.total_cmp(&a.lum));
        // Faint stardust crowding the Milky Way band.
        let aspect = wf / hf;
        let dust = (0..star_count(DUST_STARS, w, h, true))
            .filter_map(|i| {
                let along = rnd(i, 64);
                let (ax, ay, bx, by) = (0.05 * aspect, 0.80, 0.95 * aspect, 0.04);
                let (dx, dy) = (bx - ax, by - ay);
                let l = (dx * dx + dy * dy).sqrt();
                let off = (rnd(i, 65) + rnd(i, 66) + rnd(i, 67) - 1.5) * 0.09;
                let xn = (ax + dx * along - dy / l * off) / aspect;
                let yn = ay + dy * along + dx / l * off;
                ((0.0..1.0).contains(&xn) && (0.0..0.78).contains(&yn)).then(|| BgStar {
                    x: xn * wf,
                    y: yn * hf,
                    lum: 0.12 + 0.28 * rnd(i, 68),
                    color: hex(STAR_TINTS[(hash32(i ^ 9) % 4) as usize]),
                })
            })
            .collect();
        (stars, dust)
    }

    #[allow(clippy::too_many_arguments)]
    fn backdrop_row(y: usize, acc: &mut [Rgb], w: u32, h: u32, stars: &[BgStar], dust: &[BgStar], sky: &[(f32, Rgb)], veil: &[Rgb; 2]) {
        let (wf, hf) = (w as f32, h as f32);
        let yn = y as f32 / hf;
        acc.fill(gradient(sky, yn));
        let aspect = wf / hf;
        let fade = 1.0 - smoothstep(0.55, 0.84, yn);
        if fade > 0.0 {
            for (x, p) in acc.iter_mut().enumerate() {
                let xn = (x as f32 + 0.5) / wf;
                let d = milky_way_d(xn, yn, aspect);
                if d.abs() > 0.30 {
                    continue;
                }
                let band = exp_neg((d / 0.11).powi(2));
                if band < 0.01 {
                    continue;
                }
                let (u, v) = (xn * aspect, yn);
                // Multi-scale stardust: clouds, clumps and a fine grain (≈ 12 px cells at 1080p).
                let n = 0.5 * value_noise(u * 12.0, v * 12.0, 81) + 0.3 * value_noise(u * 31.0, v * 31.0, 82) + 0.2 * value_noise(u * 90.0, v * 90.0, 85);
                let lane = 1.0 - 0.45 * exp_neg((d / 0.022).powi(2)) * value_noise(u * 7.0, v * 7.0, 83);
                let k = band * (0.30 + 0.70 * n) * lane * fade * 0.12;
                let c = mix(veil[0], veil[1], value_noise(u * 4.0, v * 4.0, 84));
                *p = screen(*p, palette::scale(c, k));
            }
        }
        let py = y as f32 + 0.5;
        let glint = glint_len(h);
        for (i, st) in stars.iter().chain(dust).enumerate() {
            if (st.y - py).abs() < glint + 1.5 {
                paint_star(acc, y, st, if i < 12 { glint } else { 0.0 });
            }
        }
    }

    fn sprites(&self, w: u32, h: u32, phase: f32) -> Vec<Sprite> {
        let (wf, hf) = (w as f32, h as f32);
        let s = hf / 1080.0;
        let tf = phase;
        let hue = sprite_hue(self.core.color, phase);
        let [mist_end, mist_head, core_end, core_head, halo, nucleus] = comet_colors(self.core.color, self.core.accent, &hue);
        let mut out = Vec::with_capacity(96);
        for (i, st) in self.stars.iter().take(DUSK_TWINKLES as usize).enumerate() {
            if let Some(sp) = twinkle(st, i as u32, tf, s, mix(st.color, core_head, 0.15)) {
                out.push(sp);
            }
        }
        let (ca, sa) = (COMET_ANGLE.cos(), COMET_ANGLE.sin());
        // Quick shooting stars (behind the comets).
        for (ci, &(period, vis)) in SHOOTING.iter().enumerate() {
            let p = f64::from(phase) / f64::from(period) + f64::from(rnd(ci as u32, 90));
            let cycle = p.floor() as u32;
            let local = (p - p.floor()) as f32;
            if local >= vis {
                continue;
            }
            let l = local / vis;
            let k = cycle.wrapping_mul(0x9e37) ^ ci as u32;
            let dir = if rnd(k, 91) < 0.5 { 1.0 } else { -1.0 };
            let ang = (22.0 + 18.0 * rnd(k, 92)).to_radians();
            let (dx, dy) = (dir * ang.cos(), ang.sin());
            let start = [(0.12 + 0.76 * rnd(k, 93)) * wf, (0.05 + 0.36 * rnd(k, 94)) * hf];
            let travel = 0.22 * wf * (1.0 - (1.0 - l).powi(2));
            let head = [start[0] + dx * travel, start[1] + dy * travel];
            let len = 0.085 * wf * (0.35 + 0.65 * l);
            let env = (PI * l).sin().powf(0.7);
            out.push(Sprite::line(
                [head[0] - dx * len, head[1] - dy * len],
                head,
                0.3,
                (0.8 * s.sqrt()).max(0.7),
                core_end,
                [235.0, 245.0, 255.0],
                0.0,
                0.9 * env,
                1.6,
                false,
            ));
            out.push(Sprite::Glow(Glow { c: head, r: (1.0 * s.sqrt()).max(0.9), color: [240.0, 248.0, 255.0], alpha: 0.85 * env, flare: 0.0, spike: 0.0 }));
        }
        // The slow, majestic comets.
        for (ci, &(period, vis, tail_f, size)) in COMETS.iter().enumerate() {
            let p = f64::from(phase) / f64::from(period) + f64::from(0.37 * ci as f32);
            let cycle = p.floor() as u32;
            let local = (p - p.floor()) as f32;
            if local >= vis {
                continue;
            }
            let q = local / vis;
            let k = cycle.wrapping_mul(0x51ed) ^ (ci as u32 * 7);
            let y0 = if ci == 0 { 0.04 + 0.12 * rnd(k, 95) } else { 0.10 + 0.18 * rnd(k, 95) };
            let (xs, xe) = (-0.06, 0.74);
            let hx = (xs + (xe - xs) * q) * wf;
            let head = [hx, y0 * hf + (hx - xs * wf) * sa / ca];
            let env = smoothstep(0.0, 0.10, q) * (1.0 - smoothstep(0.74, 1.0, q));
            if env < 0.01 {
                continue;
            }
            let tail = tail_f * wf;
            let u = [-ca, -sa];
            let at = |d: f32| [head[0] + u[0] * d, head[1] + u[1] * d];
            // Crisp detail grows only with √scale (pixel-sharp at 4K); the soft plasma with `h`.
            let ks = s.sqrt() * size;
            // Silky translucent outer plasma wake.
            out.push(Sprite::line(
                at(tail),
                at(0.004 * wf),
                0.030 * hf * size,
                0.006 * hf * size,
                mist_end,
                mist_head,
                0.0,
                0.30 * env,
                1.3,
                true,
            ));
            // Soft ion sheath around the filament.
            out.push(Sprite::line(
                at(tail * 0.72),
                head,
                0.0042 * hf * size,
                0.0016 * hf * size,
                core_end,
                core_head,
                0.0,
                0.42 * env,
                1.6,
                true,
            ));
            // Split strands fanning out of the coma (crisp hairlines, ±1–3°).
            for (j, &(ang, len_f, alpha)) in [(-0.045f32, 0.62f32, 0.30f32), (-0.022, 0.80, 0.36), (0.018, 0.70, 0.32), (0.040, 0.48, 0.26)].iter().enumerate() {
                let (cs, sn) = (ang.cos(), ang.sin());
                let v = [u[0] * cs - u[1] * sn, u[0] * sn + u[1] * cs];
                let start = 0.010 * wf * size;
                let l = tail * len_f;
                let wob = 0.04 * (tf * 0.8 + j as f32 * 1.9).sin();
                out.push(Sprite::line(
                    [head[0] + v[0] * l, head[1] + v[1] * l * (1.0 + wob)],
                    [head[0] + v[0] * start, head[1] + v[1] * start],
                    0.2,
                    (0.42 * ks).max(0.45),
                    mist_head,
                    mix(core_head, mist_head, 0.3),
                    0.0,
                    alpha * env,
                    1.5,
                    false,
                ));
            }
            // Razor-fine white-cyan filament at the heart of the tail.
            out.push(Sprite::line(
                at(tail * 0.66),
                at(0.6 * ks),
                0.2,
                (0.55 * ks).max(0.5),
                core_end,
                mix(core_head, [255.0; 3], 0.55),
                0.0,
                0.92 * env,
                1.7,
                false,
            ));
            // Split stardust sparks with micro-trails drifting back from the head.
            for j in 0..14u32 {
                let drift = (tf * 0.55 + rnd(j, 96 + ci as u32)).fract();
                let back = (0.014 + 0.011 * j as f32 + 0.05 * drift) * wf * size;
                let side = ((rnd(j, 97) - 0.5) * 0.026 + 0.006 * (tf * 1.7 + j as f32).sin()) * hf * size;
                let c = [head[0] + u[0] * back - u[1] * side, head[1] + u[1] * back + u[0] * side];
                let a = env * (1.0 - drift) * (1.0 - j as f32 / 18.0);
                if a > 0.02 {
                    let col = mix(core_head, [255.0; 3], 0.55);
                    let trail = (5.0 + 9.0 * rnd(j, 98)) * ks;
                    out.push(Sprite::line(
                        [c[0] + u[0] * trail, c[1] + u[1] * trail],
                        c,
                        0.15,
                        (0.38 * ks).max(0.4),
                        core_end,
                        col,
                        0.0,
                        0.6 * a,
                        1.2,
                        false,
                    ));
                    out.push(Sprite::Glow(Glow {
                        c,
                        r: (0.6 * ks).max(0.5),
                        color: col,
                        alpha: a,
                        flare: if j % 3 == 0 { (4.5 * ks).max(2.5) } else { 0.0 },
                        spike: (0.36 * ks).max(0.4),
                    }));
                }
            }
            // Coma: a wide faint violet bloom, a cyan halo, a tight corona, then the white-hot
            // pinpoint nucleus with needle diffraction spikes.
            out.push(Sprite::Glow(Glow { c: head, r: 0.020 * hf * size, color: mist_head, alpha: 0.24 * env, flare: 0.0, spike: 0.0 }));
            out.push(Sprite::Glow(Glow { c: head, r: 0.0085 * hf * size, color: halo, alpha: 0.45 * env, flare: 0.0, spike: 0.0 }));
            out.push(Sprite::Glow(Glow { c: head, r: (3.0 * ks).max(1.4), color: mix(halo, nucleus, 0.5), alpha: 0.8 * env, flare: 0.0, spike: 0.0 }));
            out.push(Sprite::Glow(Glow {
                c: head,
                r: (1.3 * ks).max(0.9),
                color: mix(nucleus, [255.0; 3], 0.6),
                alpha: env,
                flare: 0.06 * hf * size,
                spike: (0.5 * ks).max(0.45),
            }));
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
        if self.stars_for != (w, h) {
            (self.stars, self.dust) = Self::make_stars(w, h);
            self.stars_for = (w, h);
        }
        let key = self.core.key_for(w, h, phase);
        let bh = step_hue(key.color, key.hue_step);
        let tones = theme_tones(key.color, key.accent);
        // The dusk bands (from the violet one down) take the theme; the zenith stays deep blue.
        let sky: Vec<(f32, Rgb)> = DUSK_SKY
            .iter()
            .map(|&(p, c)| {
                let c = hex(c);
                let c = if p >= 0.6 {
                    match &tones {
                        Some(tn) => mix(c, with_luma(mix(tn.glow, tn.second, 0.4), luma(c)), 0.55),
                        None => hue_rot(c, &bh),
                    }
                } else {
                    c
                };
                (p, c)
            })
            .collect();
        let veil = [[120.0, 132.0, 195.0], [176.0, 126.0, 196.0]].map(|c| match &tones {
            Some(tn) => mix(c, tn.core, 0.3),
            None => hue_rot(c, &bh),
        });
        let (stars, dust) = (&self.stars, &self.dust);
        self.core.ensure_backdrop(key, &|y, acc| Self::backdrop_row(y, acc, w, h, stars, dust, &sky, &veil));
        let sprites = self.sprites(w, h, phase);
        self.core.render(dst, w, h, &sprites, incremental)
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::super::{coalesce_present_strips, MAX_PRESENT_STRIPS};
    use super::*;

    trait AnimeScene {
        fn set(&mut self, c: LiveColor, a: [u8; 3]);
        fn frame(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, inc: bool) -> LiveDirty;
    }
    macro_rules! scene {
        ($t:ty) => {
            impl AnimeScene for $t {
                fn set(&mut self, c: LiveColor, a: [u8; 3]) {
                    self.set_color(c, a);
                }
                fn frame(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, inc: bool) -> LiveDirty {
                    self.render_bgra_dirty(dst, w, h, phase, inc)
                }
            }
        };
    }
    scene!(MidnightRainEngine);
    scene!(SakuraNightEngine);
    scene!(TwilightCometsEngine);

    fn make(kind: usize) -> Box<dyn AnimeScene> {
        match kind {
            0 => Box::new(MidnightRainEngine::new()),
            1 => Box::new(SakuraNightEngine::new()),
            _ => Box::new(TwilightCometsEngine::new()),
        }
    }

    const NAMES: [&str; 3] = ["midnight-rain", "sakura-night", "twilight-comets"];

    fn full(kind: usize, color: LiveColor, w: u32, h: u32, phase: f32) -> Vec<u8> {
        let mut e = make(kind);
        e.set(color, [0, 120, 215]);
        let mut buf = vec![0u8; (w * h * 4) as usize];
        assert_eq!(e.frame(&mut buf, w, h, phase, false), LiveDirty::Full);
        buf
    }

    #[test]
    fn incremental_frames_match_full_frames_pixel_for_pixel() {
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
                for step in 0..24 {
                    // 60 FPS steps plus a few big jumps (wraps, new cycles).
                    phase += if step % 7 == 6 { 5.3 } else { 0.0075 };
                    let before = a.clone();
                    let dirty = eng.frame(&mut a, w, h, phase, true);
                    let want = full(kind, color, w, h, phase);
                    assert!(a == want, "{name} {color:?}: incremental differs from full at {phase}");
                    let LiveDirty::Rects(rects) = dirty else {
                        // The hue-shift backdrop steps every 10°: a full frame then.
                        assert_eq!(color, LiveColor::HueShift, "{name}: {dirty:?}");
                        continue;
                    };
                    partial += 1;
                    for (k, r) in rects.iter().enumerate() {
                        assert!(!r.is_empty() && r.x0 >= 0 && r.y0 >= 0 && r.x1 <= w as i32 && r.y1 <= h as i32);
                        for o in &rects[k + 1..] {
                            assert!(!r.near(o, 0), "overlap {r:?} {o:?}");
                        }
                    }
                    let strips = coalesce_present_strips(&rects, h, MAX_PRESENT_STRIPS);
                    assert!(strips.len() <= MAX_PRESENT_STRIPS);
                    let area: i64 = rects.iter().map(|r| i64::from(r.x1 - r.x0) * i64::from(r.y1 - r.y0)).sum();
                    // Rain is dense at this toy size (≈ 9 % of a 4K frame); the others stay small
                    // frame to frame (a 5-unit clock jump moves everything far: no bound then).
                    let cap = match (kind, step % 7 == 6) {
                        (_, true) => i64::from(w * h),
                        (0, _) => i64::from(w * h) * 3 / 4,
                        _ => i64::from(w * h) / 4,
                    };
                    assert!(area <= cap, "{name}: dirty area {area}");
                    // Every changed pixel lies inside a dirty rect.
                    for y in 0..h as usize {
                        let row = y * iw * 4..(y + 1) * iw * 4;
                        if a[row.clone()] == before[row] {
                            continue;
                        }
                        for x in 0..iw {
                            let o = (y * iw + x) * 4;
                            if a[o..o + 4] != before[o..o + 4] {
                                let (xi, yi) = (x as i32, y as i32);
                                assert!(rects.iter().any(|r| xi >= r.x0 && xi < r.x1 && yi >= r.y0 && yi < r.y1), "{name} pixel {x},{y}");
                            }
                        }
                    }
                }
                assert!(partial >= 12, "{name} {color:?}: mostly partial frames ({partial})");
                // Resize / non-incremental → full.
                let mut small = vec![0u8; 200 * 120 * 4];
                assert_eq!(eng.frame(&mut small, 200, 120, phase, true), LiveDirty::Full);
            }
        }
    }

    #[test]
    fn scenes_animate_and_stay_opaque() {
        let (w, h) = (480u32, 270u32);
        for (kind, &name) in NAMES.iter().enumerate() {
            let a = full(kind, LiveColor::Default, w, h, 10.0);
            let b = full(kind, LiveColor::Default, w, h, 10.2);
            assert!(a != b, "{name} animates");
            assert!(a.as_chunks::<4>().0.iter().all(|p| p[3] == 255));
        }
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
    fn colour_themes_produce_distinct_palettes() {
        let (w, h) = (320u32, 180u32);
        for (kind, &name) in NAMES.iter().enumerate() {
            let frames: Vec<(LiveColor, Vec<u8>)> = LiveColor::ALL.iter().map(|&c| (c, full(kind, c, w, h, 4.0))).collect();
            for i in 0..frames.len() {
                for j in i + 1..frames.len() {
                    assert!(frames[i].1 != frames[j].1, "{name}: {:?} == {:?}", frames[i].0, frames[j].0);
                }
            }
            let m = |c: LiveColor| mean_rgb(&frames.iter().find(|f| f.0 == c).unwrap().1);
            let (crim, emer) = (m(LiveColor::Crimson), m(LiveColor::Emerald));
            assert!(crim[0] - crim[1] > emer[0] - emer[1], "{name}: crimson warmer than emerald");
            // Follow Accent tracks the shell accent.
            let mut e = make(kind);
            let mut x = vec![0u8; (w * h * 4) as usize];
            let mut y = x.clone();
            e.set(LiveColor::Accent, [255, 40, 40]);
            e.frame(&mut x, w, h, 4.0, false);
            e.set(LiveColor::Accent, [40, 200, 255]);
            assert_eq!(e.frame(&mut y, w, h, 4.0, true), LiveDirty::Full, "{name}: new accent rebuilds");
            assert!(x != y);
        }
    }

    #[test]
    fn backdrops_are_dark_enough_for_white_icon_labels() {
        let (w, h) = (480u32, 270u32);
        for (kind, &name) in NAMES.iter().enumerate() {
            for c in LiveColor::ALL {
                let m = mean_rgb(&full(kind, c, w, h, 2.0));
                let l = 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2];
                assert!(l < 70.0, "{name} {c:?}: mean luma {l}");
            }
        }
    }

    #[test]
    fn sakura_moon_and_petals_and_comet_glow() {
        let (w, h) = (640u32, 360u32);
        let buf = full(1, LiveColor::Default, w, h, 6.0);
        let at = |b: &[u8], x: u32, y: u32| {
            let o = ((y * w + x) * 4) as usize;
            [b[o + 2], b[o + 1], b[o]]
        };
        let moon = at(&buf, (MOON_X * w as f32) as u32, (MOON_Y * h as f32) as u32);
        assert!(moon.iter().all(|&v| v > 190), "luminous moon {moon:?}");
        let pink = buf.as_chunks::<4>().0.iter().filter(|p| p[2] > 180 && i32::from(p[2]) > i32::from(p[1]) + 30 && p[0] > p[1]).count();
        assert!(pink > 40, "pink petals: {pink}");
        // The comet head is white-hot somewhere in the upper-to-mid sky.
        let c = full(2, LiveColor::Default, w, h, 4.0);
        let hot = c.as_chunks::<4>().0.iter().filter(|p| p[0] > 230 && p[1] > 230 && p[2] > 220).count();
        assert!(hot > 3, "comet nucleus: {hot}");
        // Rain: crisp bright streaks exist over the dark sky.
        let r = full(0, LiveColor::Default, w, h, 4.0);
        let streak = r.as_chunks::<4>().0.iter().take((w * h / 2) as usize).filter(|p| p[0] > 80 && p[1] > 70).count();
        assert!(streak > 20, "rain streaks: {streak}");
    }

    #[test]
    fn petal_shape_has_a_notch() {
        assert!(Petal::shape(0.5, 0.0) < 0.0, "inside the blade");
        assert!(Petal::shape(0.97, 0.0) > 0.0, "notch at the tip centre");
        assert!(Petal::shape(0.93, 0.15) < 0.0, "lobe beside the notch");
        assert!(Petal::shape(0.5, 0.4) > 0.0, "outside the side");
    }

    #[test]
    fn bayer4_is_balanced_and_smooths_shallow_ramp_without_clipping() {
        let sum: i32 = BAYER4.iter().flatten().sum();
        assert_eq!(sum, 0, "4x4 Bayer matrix must have zero DC bias");
        for y in 0..4 {
            for x in 0..4 {
                let d = dither(x, y);
                assert!((-0.5..0.5).contains(&d), "dither offset {d} out of [-0.5, +0.5)");
                assert_eq!(quantize_dither(0.0, d), 0);
                assert_eq!(quantize_dither(255.0, d), 255);
                assert_eq!(quantize_dither(16.0, d), 16);
            }
        }
        // Shallow 1-step ramp from 16.0 to 17.0 in 1/16 LSB steps: spatial mean increases monotonically
        // and stays strictly within [16, 17].
        let mut prev_sum = 0u32;
        for step in 0..=16 {
            let v = 16.0 + step as f32 / 16.0;
            let mut tile_sum = 0u32;
            for y in 0..4 {
                for x in 0..4 {
                    let q = u32::from(quantize_dither(v, dither(x, y)));
                    assert!(q == 16 || q == 17, "unexpected value {q} at step {step}");
                    tile_sum += q;
                }
            }
            assert!(tile_sum >= prev_sum, "non-monotone ramp at step {step}");
            prev_sum = tile_sum;
        }
        assert_eq!(prev_sum, 17 * 16);

        // Compositing a soft sprite over the pre-dithered backdrop preserves exact values when delta=0
        // and maintains zero mean error on a 0.5-LSB blend.
        for y in 0..4 {
            for x in 0..4 {
                let bg = quantize_dither(16.5, dither(x, y));
                let mut px = [bg, bg, bg, 255];
                store(&mut px, [f32::from(bg); 3], x as i32, y as i32);
                assert_eq!(px[0], bg, "zero-delta store must be bit-preserving");
            }
        }
        let mut sum_half = 0u32;
        for y in 0..4 {
            for x in 0..4 {
                let bg = quantize_dither(16.5, dither(x, y));
                let mut px = [bg, bg, bg, 255];
                store(&mut px, [f32::from(bg) + 0.5; 3], x as i32, y as i32);
                sum_half += u32::from(px[0]);
            }
        }
        assert_eq!(sum_half, 17 * 16);
    }

    /// Writes four 1280×720 preview PNGs into `$NFUA_LIVE_PREVIEW_DIR`.
    /// `NFUA_LIVE_PREVIEW_DIR=/tmp/previews cargo test -p nfua-desktop-rs --lib render_live_previews -- --ignored`
    #[test]
    #[ignore]
    fn render_live_previews() {
        let Ok(dir) = std::env::var("NFUA_LIVE_PREVIEW_DIR") else {
            eprintln!("set NFUA_LIVE_PREVIEW_DIR");
            return;
        };
        let dir = std::path::PathBuf::from(dir);
        std::fs::create_dir_all(&dir).unwrap();
        let (w, h) = (1280u32, 720u32);
        let save = |name: &str, bgra: &[u8]| {
            let f = std::fs::File::create(dir.join(name)).unwrap();
            let mut enc = png::Encoder::new(std::io::BufWriter::new(f), w, h);
            enc.set_color(png::ColorType::Rgb);
            enc.set_depth(png::BitDepth::Eight);
            let rgb: Vec<u8> = bgra.as_chunks::<4>().0.iter().flat_map(|p| [p[2], p[1], p[0]]).collect();
            enc.write_header().unwrap().write_image_data(&rgb).unwrap();
        };
        let mut buf = vec![0u8; (w * h * 4) as usize];
        let mut aurora = super::super::AuroraEngine::new();
        aurora.set_color(LiveColor::Borealis, [0; 3]);
        aurora.render_bgra(&mut buf, w, h, 12.0);
        save("borealis.png", &buf);
        for (kind, name, phase) in [(0, "midnight_rain.png", 7.3f32), (1, "sakura_night.png", 9.0), (2, "twilight_comets.png", 6.2)] {
            save(name, &full(kind, LiveColor::Default, w, h, phase));
        }
    }

    /// 1080p frames plus 1000×1000 native-pixel crops of 4K renders (Northern Lights around the
    /// main curtain's lower edge, Twilight Comets around the comet head; Midnight Rain and Sakura
    /// Night crops too), written into `$NFUA_LIVE_PREVIEW_DIR`; prints release-build 4K frame times.
    /// `NFUA_LIVE_PREVIEW_DIR=/tmp/previews cargo test --release -p nfua-desktop-rs --lib render_4k_previews -- --ignored --nocapture`
    #[test]
    #[ignore]
    fn render_4k_previews() {
        let Ok(dir) = std::env::var("NFUA_LIVE_PREVIEW_DIR") else {
            eprintln!("set NFUA_LIVE_PREVIEW_DIR");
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
        const C: u32 = 1000;
        let crop = |buf: &[u8], w: u32, h: u32, cx: u32, cy: u32| -> Vec<u8> {
            let x0 = cx.saturating_sub(C / 2).min(w - C) as usize;
            let y0 = cy.saturating_sub(C / 2).min(h - C) as usize;
            let mut out = Vec::with_capacity((C * C * 4) as usize);
            for y in y0..y0 + C as usize {
                let o = (y * w as usize + x0) * 4;
                out.extend_from_slice(&buf[o..o + C as usize * 4]);
            }
            out
        };
        let time = |f: &mut dyn FnMut(f32)| {
            let mut best = f64::MAX;
            for i in 0..20 {
                let t = std::time::Instant::now();
                f(12.0 + i as f32 * 0.016);
                best = best.min(t.elapsed().as_secs_f64() * 1000.0);
            }
            best
        };
        let (w1, h1, w4, h4) = (1920u32, 1080u32, 3840u32, 2160u32);
        let mut b1 = vec![0u8; (w1 * h1 * 4) as usize];
        let mut b4 = vec![0u8; (w4 * h4 * 4) as usize];
        let mut aurora = super::super::AuroraEngine::new();
        aurora.set_color(LiveColor::Borealis, [0; 3]);
        aurora.render_bgra(&mut b1, w1, h1, 12.0);
        save("borealis_1080p.png", &b1, w1, h1);
        aurora.render_bgra(&mut b4, w4, h4, 12.0);
        // Around the main curtain's lower edge, left of centre.
        let rim = super::super::borealis::BorealisEngine::rim_row(1, (w4 / 3) as usize, w4 as usize, h4 as usize, 12.0) as u32;
        save("borealis_4k_crop.png", &crop(&b4, w4, h4, w4 / 3, rim.saturating_sub(C / 4)), C, C);
        let full_ms = time(&mut |p| {
            let _ = aurora.render_bgra_dirty(&mut b4, w4, h4, p, false);
        });
        let inc_ms = time(&mut |p| {
            let _ = aurora.render_bgra_dirty(&mut b4, w4, h4, p, true);
        });
        eprintln!("4K northern-lights: full {full_ms:.2} ms | incremental {inc_ms:.2} ms");
        for (kind, name, phase) in [(0usize, "midnight_rain", 7.3f32), (1, "sakura_night", 9.0), (2, "twilight_comets", 6.2)] {
            save(&format!("{name}_1080p.png"), &full(kind, LiveColor::Default, w1, h1, phase), w1, h1);
            let big = full(kind, LiveColor::Default, w4, h4, phase);
            // Comets: centre on the brightest white-hot pixel (the nucleus); others: the middle.
            let (cx, cy) = if kind == 2 {
                let mut best = (0u32, 0usize);
                for (i, p) in big.as_chunks::<4>().0.iter().enumerate() {
                    let v = u32::from(p[0]) + u32::from(p[1]) + u32::from(p[2]);
                    if v > best.0 && (i / w4 as usize) < h4 as usize * 2 / 3 {
                        best = (v, i);
                    }
                }
                ((best.1 % w4 as usize) as u32, (best.1 / w4 as usize) as u32)
            } else {
                (w4 / 2, h4 / 2)
            };
            save(&format!("{name}_4k_crop.png"), &crop(&big, w4, h4, cx, cy), C, C);
            let mut e = make(kind);
            let full_ms = time(&mut |p| {
                let _ = e.frame(&mut b4, w4, h4, p, false);
            });
            let inc_ms = time(&mut |p| {
                let _ = e.frame(&mut b4, w4, h4, p, true);
            });
            eprintln!("4K {}: full {full_ms:.2} ms | incremental {inc_ms:.2} ms", NAMES[kind]);
        }
    }
}
