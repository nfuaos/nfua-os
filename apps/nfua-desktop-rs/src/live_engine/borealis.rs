//! Northern Lights: `aurora-silk` with `live_color = borealis`.
//!
//! Folded auroral curtains drawn the way they look in a long-exposure photograph:
//! - a deep arctic midnight sky (`#020610` → `#051120`) with ~140 pinpoint stars, baked once per
//!   resize into a dithered backdrop (no per-frame star cost);
//! - three curtains hanging along slowly undulating S-curve magnetic arcs `y_base(x, t)`. The lower
//!   edge is the brightest part of each curtain, but below the arc the light is feathered into a
//!   soft atmospheric bloom (a wide Gaussian plus a faint exponential glow), so overlapping
//!   curtains add up like translucent light instead of cutting dark silhouettes; above the arc the
//!   emission decays tall and soft;
//! - each curtain is ~68 % **volumetric veil** (wide, billowing folds from multi-octave smooth
//!   noise, leaning gently with height) and ~32 % **ray drapes**: broad, softly modulated
//!   field-aligned columns (`0.72..1.08`, wavelengths ≥ 3 % of the screen height) sampled at
//!   `x_field = x + 0.14 · h_above`, so they lean slightly and shimmer sideways like silk;
//! - the altitude emission spectrum, mapped strictly to the height above the rim: a faint N₂
//!   pink-magenta fringe on the brightest folds, the 557.7 nm oxygen emerald turning glacial teal
//!   through the lower curtain, and the high 630.0 nm violet-crimson crown dissolving into the sky.
//!
//! The vertical profiles × spectrum are per-curtain lookup tables (quarter-pixel steps), veil and
//! rays per-frame 1-D tables, so a pixel costs a few integer multiply-adds per curtain. Wide
//! screens sample every 2nd column and every 4th row exactly and interpolate the rest (the light
//! has no feature narrower than ~16 px there, so the interpolation is invisible).
//! Rows of the curtain band are split across the live worker pool; everything outside the band is
//! the cached backdrop, and incremental frames redraw only the band (`LiveDirty::Band`).

use super::{live_pool, lock, split_rows, with_row_px, LiveDirty};

/// Zenith `#020610` and horizon `#051120` of the arctic midnight sky.
const SKY_ZENITH: [f32; 3] = [2.0, 6.0, 16.0];
const SKY_HORIZON: [f32; 3] = [5.0, 17.0, 32.0];

/// Pinpoint stars baked into the backdrop (upper 75 % of the sky).
const STAR_COUNT: u32 = 140;

/// Emission colours (8-bit RGB).
const N2_FRINGE: [f32; 3] = [224.0, 64.0, 160.0]; // #e040a0
const O_GREEN: [f32; 3] = [32.0, 255.0, 136.0]; // #20ff88
const O_GREEN_DEEP: [f32; 3] = [24.0, 224.0, 112.0]; // #18e070
const GLACIAL_TEAL: [f32; 3] = [0.0, 216.0, 192.0]; // #00d8c0
const O_VIOLET: [f32; 3] = [146.0, 56.0, 255.0]; // #9238ff
const O_CRIMSON: [f32; 3] = [184.0, 50.0, 128.0]; // #b83280

/// Ray tilt: `x_field = x + 0.14 · h_above`, as a Q16 factor on Q8 heights.
const TILT_Q16: i64 = 36; // 36 / 256 = 0.1406
/// The veil leans less than the rays (`0.05 · h_above`), so the two layers read as depth.
const VEIL_TILT_Q16: i64 = 13;
/// Share of the light in the soft veil and in the ray drapes.
const VEIL_SHARE: f32 = 0.68;
const RAY_SHARE: f32 = 0.32;
/// Largest Q10 brightness of a veil / ray table entry.
const DRAPE_MAX: i32 = 2047;

/// One hanging curtain (fractions of the screen size; phase speeds per scene clock unit).
struct Curtain {
    /// Mean rim altitude (fraction of `h` from the top).
    base: f32,
    /// Rim undulation amplitude.
    amp: f32,
    /// Curtain height `H` above the rim.
    height: f32,
    /// Horizontal extent (soft ends).
    x0: f32,
    x1: f32,
    /// S-curve spatial frequencies (cycles per screen width) and drift speeds.
    f1: f32,
    f2: f32,
    s1: f32,
    s2: f32,
    ph: f32,
    gain: f32,
}

const CURTAINS: [Curtain; 3] = [
    // Background crown: higher, dimmer, wide.
    Curtain { base: 0.50, amp: 0.055, height: 0.30, x0: 0.04, x1: 0.98, f1: 0.85, f2: 1.9, s1: 0.13, s2: 0.09, ph: 2.1, gain: 0.55 },
    // Main curtain, sweeping from the left.
    Curtain { base: 0.60, amp: 0.07, height: 0.34, x0: -0.08, x1: 0.78, f1: 1.1, f2: 2.3, s1: 0.18, s2: 0.11, ph: 0.0, gain: 1.0 },
    // Lower fold on the right.
    Curtain { base: 0.67, amp: 0.05, height: 0.28, x0: 0.34, x1: 1.10, f1: 1.4, f2: 2.9, s1: 0.15, s2: 0.12, ph: 4.0, gain: 0.82 },
];

/// Feathered underside below the arc: Gaussian σ as a fraction of `h` ...
const RIM_SIGMA: f32 = 0.0085;
/// ... plus a faint exponential bloom (share, decay length as a fraction of `h`) ...
const BLOOM_SHARE: f32 = 0.30;
const BLOOM_LEN: f32 = 0.034;
/// ... that fades out smoothly this far below the arc (fraction of `h`).
const BELOW_REACH: f32 = 0.13;
/// Crown cut-off (fraction of the curtain height).
const CROWN_TOP: f32 = 1.15;
/// From this width the curtains are sampled on every 2nd column and every `ROW_STEP`-th row (the
/// rest interpolated).
const HALF_RATE_MIN_W: usize = 2560;
/// Exact-row spacing on those screens (a power of two).
const ROW_STEP: usize = 4;

/// Per-curtain lookup tables, rebuilt when the screen height changes.
struct CurtainLut {
    /// Q8 offset of the first entry relative to the rim (`y_q8 - rim_q8`, negative = above).
    lo_q8: i32,
    /// Last valid Q8 offset (below the rim).
    hi_q8: i32,
    /// Veil profile × emission colour × `VEIL_SHARE`, Q8 levels, quarter-pixel steps.
    veil: Vec<[i32; 3]>,
    /// Ray profile × emission colour × `RAY_SHARE`.
    ray: Vec<[i32; 3]>,
    /// N₂ pink fringe (only the rim), Q8 levels.
    fringe: Vec<[i32; 3]>,
}

fn smoothstep(e0: f32, e1: f32, x: f32) -> f32 {
    let t = ((x - e0) / (e1 - e0)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

fn lerp3(a: [f32; 3], b: [f32; 3], t: f32) -> [f32; 3] {
    [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]
}

/// Emission colour at `hf` = height above the rim / curtain height.
fn emission(hf: f32) -> [f32; 3] {
    if hf <= 0.28 {
        lerp3(O_GREEN, O_GREEN_DEEP, smoothstep(0.0, 0.28, hf))
    } else if hf <= 0.48 {
        lerp3(O_GREEN_DEEP, GLACIAL_TEAL, smoothstep(0.28, 0.48, hf))
    } else if hf <= 0.66 {
        lerp3(GLACIAL_TEAL, O_VIOLET, smoothstep(0.48, 0.66, hf))
    } else {
        lerp3(O_VIOLET, O_CRIMSON, smoothstep(0.66, 1.0, hf))
    }
}

/// Brightness at the lower border relative to the emission peak just above it.
const EDGE_LEVEL: f32 = 0.5;
/// The emission peaks this far above the border (fraction of the curtain height).
const PEAK_HF: f32 = 0.07;

/// Soft rise from the lower border (`EDGE_LEVEL`) to the emission peak at `PEAK_HF`.
fn rise(hf: f32) -> f32 {
    EDGE_LEVEL + (1.0 - EDGE_LEVEL) * smoothstep(0.0, PEAK_HF, hf)
}

/// Veil brightness above the rim: the soft 557.7 nm body plus the faint, diffuse 630.0 nm layer
/// higher up, fading out at the crown.
fn profile_veil(hf: f32) -> f32 {
    let green = rise(hf) * (0.45 * (-hf / 0.12).exp() + 0.55 * (-hf / 0.42).exp());
    let red_layer = 0.20 * (-((hf - 0.70) / 0.24).powi(2)).exp();
    (green + red_layer) * (1.0 - smoothstep(0.88, CROWN_TOP, hf))
}

/// Ray brightness above the rim: the drapes reach higher than the veil body.
fn profile_ray(hf: f32) -> f32 {
    let green = rise(hf) * (-hf / 0.36).exp();
    let red_layer = 0.26 * (-((hf - 0.72) / 0.22).powi(2)).exp();
    (green + red_layer) * (1.0 - smoothstep(0.92, CROWN_TOP, hf))
}

/// Brightness `d` px below the rim (`EDGE_LEVEL` at the rim): a wide Gaussian feather plus a
/// faint exponential bloom, faded to zero at `reach`.
fn profile_below(d: f32, sigma: f32, bloom_len: f32, reach: f32) -> f32 {
    let g = (-(d * d) / (2.0 * sigma * sigma)).exp();
    let b = (-d / bloom_len).exp() * (1.0 - smoothstep(0.55 * reach, reach, d));
    EDGE_LEVEL * ((1.0 - BLOOM_SHARE) * g + BLOOM_SHARE * b)
}

impl CurtainLut {
    fn build(c: &Curtain, h: u32) -> Self {
        let hf_px = c.height * h as f32;
        let sigma = (RIM_SIGMA * h as f32).max(1.2);
        let bloom_len = (BLOOM_LEN * h as f32).max(2.0);
        let reach = (BELOW_REACH * h as f32).max(4.0 * sigma);
        let lo_q8 = -((hf_px * CROWN_TOP * 256.0) as i32);
        let hi_q8 = (reach * 256.0) as i32;
        let n = ((hi_q8 - lo_q8) >> 6) as usize + 1;
        let (mut veil, mut ray, mut fringe) = (Vec::with_capacity(n), Vec::with_capacity(n), Vec::with_capacity(n));
        for i in 0..n {
            let d = ((lo_q8 + ((i as i32) << 6)) as f32 + 32.0) / 256.0; // px, + below the rim
            let (vv, vr, hf, fw) = if d >= 0.0 {
                let v = profile_below(d, sigma, bloom_len, reach);
                // The N₂ pink stays on the Gaussian feather (not the wide bloom).
                (v, v, 0.0, 0.22 * EDGE_LEVEL * (-(d * d) / (2.0 * sigma * sigma)).exp())
            } else {
                let hf = -d / hf_px;
                let v = profile_veil(hf);
                // Soft pink haze over the lowest 8 %, 22 % strength at the border.
                (v, profile_ray(hf), hf, 0.22 * EDGE_LEVEL * (1.0 - smoothstep(0.0, 0.08, hf)))
            };
            let col = emission(hf);
            veil.push(col.map(|ch| (ch * vv * VEIL_SHARE * 256.0).round() as i32));
            ray.push(col.map(|ch| (ch * vr * RAY_SHARE * 256.0).round() as i32));
            fringe.push(N2_FRINGE.map(|ch| (ch * fw * 256.0).round() as i32));
        }
        Self { lo_q8, hi_q8, veil, ray, fringe }
    }
}

/// 4×4 ordered Bayer dither offsets in Q8 (`[-120, +120]`, zero DC bias, `[-15/32, +15/32)` LSB).
const BAYER4: [[i32; 4]; 4] = [
    [-120, 8, -88, 40],
    [72, -56, 104, -24],
    [-72, 56, -104, 24],
    [120, -8, 88, -40],
];

#[inline(always)]
fn bayer_q8(x: usize, y: usize) -> i32 {
    BAYER4[y & 3][x & 3]
}

#[inline(always)]
fn dither_q8_u8(val_q8: i32, x: usize, y: usize) -> u32 {
    ((val_q8 + bayer_q8(x, y) + 128) >> 8).clamp(0, 255) as u32
}

fn hash32(mut x: u32) -> u32 {
    x ^= x >> 16;
    x = x.wrapping_mul(0x7feb_352d);
    x ^= x >> 15;
    x = x.wrapping_mul(0x846c_a68b);
    x ^ (x >> 16)
}

fn rnd(i: u32, salt: u32) -> f32 {
    (hash32(i.wrapping_mul(0x9e37_79b9) ^ salt.wrapping_mul(0x85eb_ca6b)) >> 8) as f32 / (1u32 << 24) as f32
}

/// Smooth 1-D value noise in `[0, 1]` (cell size 1, quintic fade: no visible cell joints).
fn noise1(x: f64, salt: u32) -> f32 {
    let xi = x.floor();
    let t = (x - xi) as f32;
    let k = xi as i64 as u32;
    let (a, b) = (rnd(k, salt), rnd(k.wrapping_add(1), salt));
    let f = t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
    a + (b - a) * f
}

/// `sin(a0 + n·da)` for n = 0, 1, 2, … by complex rotation (f64: drift < 1e-12 over 10k steps).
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

    fn next(&mut self) -> f64 {
        let v = self.s;
        (self.s, self.c) = (self.s * self.dc + self.c * self.ds, self.c * self.dc - self.s * self.ds);
        v
    }
}

/// One row of curtain light, struct of arrays (R, G, B) so the blends vectorise.
#[derive(Default)]
struct LightRow {
    ch: [Vec<i32>; 3],
}

impl LightRow {
    fn resize(&mut self, n: usize) {
        for c in &mut self.ch {
            c.resize(n, 0);
        }
    }

    #[inline(always)]
    fn set(&mut self, x: usize, v: [i32; 3]) {
        self.ch[0][x] = v[0];
        self.ch[1][x] = v[1];
        self.ch[2][x] = v[2];
    }
}

/// A baked star: sub-pixel position + brightness.
#[derive(Clone, Copy)]
struct SkyStar {
    x: f32,
    y: f32,
    lum: f32,
    tint: [f32; 3],
}

pub struct BorealisEngine {
    size: (u32, u32),
    /// Unquantized sky colour of each row (Q8 RGB), so lit rows combine sky + aurora before dithering once.
    sky_q8: Vec<[i32; 3]>,
    /// Dithered sky of each row: the gradient is constant along a row, so with the 4×4 ordered
    /// dither a row is a 4-pixel pattern (packed `0xFFRRGGBB`, by `x & 3`).
    sky_pat: Vec<[u32; 4]>,
    /// Star pixels of each row: `(x, packed backdrop value)`, sorted by `x`.
    star_px: Vec<Vec<(u32, u32)>>,
    /// Unquantized star pixels of each row: `(x, Q8 RGB)`, for lit rows (avoids double-dithering).
    star_q8: Vec<Vec<(u32, [i32; 3])>>,
    luts: Vec<CurtainLut>,
    /// Band rows `[y0, y1)` of the frame the surface holds.
    prev_band: Option<(usize, usize)>,
}

impl Default for BorealisEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl BorealisEngine {
    pub fn new() -> Self {
        Self {
            size: (0, 0),
            sky_q8: Vec::new(),
            sky_pat: Vec::new(),
            star_px: Vec::new(),
            star_q8: Vec::new(),
            luts: Vec::new(),
            prev_band: None,
        }
    }

    /// Forget the previous frame (the next one is full).
    pub fn invalidate(&mut self) {
        self.prev_band = None;
    }

    fn stars(w: u32, h: u32) -> Vec<SkyStar> {
        let tints = [[220.0, 232.0, 255.0], [255.0, 250.0, 240.0], [190.0, 214.0, 255.0], [255.0, 236.0, 210.0]];
        (0..STAR_COUNT)
            .map(|i| {
                let lum = 0.18 + 0.72 * rnd(i, 3).powf(2.2);
                SkyStar {
                    x: rnd(i, 1) * (w as f32 - 2.0) + 1.0,
                    // Upper 75 % of the sky, never on the very first rows.
                    y: (0.02 + 0.73 * rnd(i, 2)) * h as f32,
                    lum,
                    tint: tints[(hash32(i ^ 0x51) % 4) as usize],
                }
            })
            .collect()
    }

    /// Sky colour (float 8-bit levels) of row `y`.
    fn sky(y: usize, h: usize) -> [f32; 3] {
        let t = (y as f32 / (h.max(2) - 1) as f32).powf(1.15);
        lerp3(SKY_ZENITH, SKY_HORIZON, t)
    }

    fn ensure_size(&mut self, w: u32, h: u32) {
        if self.size == (w, h) && self.sky_pat.len() == h as usize {
            return;
        }
        self.size = (w, h);
        self.prev_band = None;
        self.luts = CURTAINS.iter().map(|c| CurtainLut::build(c, h)).collect();
        let (iw, ih) = (w as usize, h as usize);
        let to_q8 = |c: [f32; 3]| c.map(|v| (v * 256.0).round() as i32);
        let pack_q8 = |c: [i32; 3], x: usize, y: usize| {
            0xFF00_0000 | (dither_q8_u8(c[0], x, y) << 16) | (dither_q8_u8(c[1], x, y) << 8) | dither_q8_u8(c[2], x, y)
        };
        self.sky_q8 = (0..ih).map(|y| to_q8(Self::sky(y, ih))).collect();
        self.sky_pat = (0..ih).map(|y| std::array::from_fn(|k| pack_q8(self.sky_q8[y], k, y))).collect();
        // Bilinear star splats: each star lights the 2×2 pixels around its centre.
        let mut lit: std::collections::BTreeMap<(usize, usize), [f32; 3]> = std::collections::BTreeMap::new();
        for st in Self::stars(w, h) {
            let (fx, fy) = (st.x - 0.5, st.y - 0.5);
            let (xl, yt) = (fx.floor(), fy.floor());
            let (wx, wy) = (fx - xl, fy - yt);
            for (yy, wyy) in [(yt as i64, 1.0 - wy), (yt as i64 + 1, wy)] {
                for (xx, wxx) in [(xl as i64, 1.0 - wx), (xl as i64 + 1, wx)] {
                    if (0..iw as i64).contains(&xx) && (0..ih as i64).contains(&yy) {
                        let (x, y) = (xx as usize, yy as usize);
                        let p = lit.entry((y, x)).or_insert_with(|| Self::sky(y, ih));
                        let a = (st.lum * wyy * wxx * 1.6).min(1.0);
                        for k in 0..3 {
                            p[k] += (st.tint[k] - p[k]) * a;
                        }
                    }
                }
            }
        }
        self.star_px = vec![Vec::new(); ih];
        self.star_q8 = vec![Vec::new(); ih];
        for ((y, x), c) in lit {
            let cq = to_q8(c);
            self.star_px[y].push((x as u32, pack_q8(cq, x, y)));
            self.star_q8[y].push((x as u32, cq));
        }
    }

    /// Fill a backdrop row: the dithered sky pattern plus its star pixels.
    fn fill_bg_row(out: &mut [u32], pat: &[u32; 4], stars: &[(u32, u32)]) {
        for c in out.chunks_mut(4) {
            c.copy_from_slice(&pat[..c.len()]);
        }
        for &(x, v) in stars {
            out[x as usize] = v;
        }
    }

    /// Rim line of every curtain (Q8 rows per column) for this frame.
    fn rims(w: usize, h: usize, phase: f32) -> [Vec<i32>; 3] {
        let tau = std::f64::consts::TAU;
        let (hf, ph) = (h as f64, f64::from(phase));
        let mk = |c: &Curtain| -> Vec<i32> {
            let du = tau / w as f64;
            let mut a = SinWalk::new(f64::from(c.ph) + ph * f64::from(c.s1), du * f64::from(c.f1));
            let mut b = SinWalk::new(2.0 * f64::from(c.ph) - ph * f64::from(c.s2), du * f64::from(c.f2));
            // A gentle fold riding on the arc (≈ 1/7 of the width).
            let mut f = SinWalk::new(3.0 * f64::from(c.ph) + ph * 0.41, du * 7.3 * f64::from(c.f1));
            (0..w)
                .map(|_| {
                    let s = 0.62 * a.next() + 0.38 * b.next() + 0.03 * f.next();
                    ((f64::from(c.base) + f64::from(c.amp) * s) * hf * 256.0) as i32
                })
                .collect()
        };
        [mk(&CURTAINS[0]), mk(&CURTAINS[1]), mk(&CURTAINS[2])]
    }

    /// Veil and ray tables of curtain `c` (Q10, `0..=DRAPE_MAX`), `len` entries from `x = 0`:
    /// fold brightness × horizontal envelope × the billowing veil, and the same × the soft ray
    /// modulation (`0.72..1.08`).
    fn drapes(c: &Curtain, w: usize, h: usize, len: usize, phase: f32) -> (Vec<i32>, Vec<i32>) {
        let tau = std::f64::consts::TAU;
        let (hf, ph, cph) = (h as f64, f64::from(phase), f64::from(c.ph));
        // Broad ray columns (≈ 36 / 57 / 90 / 227 px at 1080p, mutually incommensurate so the
        // drapes never repeat), gathered into bundles by a slow envelope. The sines advance by
        // rotation (no per-column `sin`).
        let mut s1 = SinWalk::new(ph * 3.1 + cph, tau / (0.0333 * hf));
        let mut s2 = SinWalk::new(-ph * 2.3 + 1.3 * cph, tau / (0.0527 * hf));
        let mut s3 = SinWalk::new(ph * 1.7 + 0.7 * cph, tau / (0.0831 * hf));
        let mut s4 = SinWalk::new(-ph * 0.9, tau / (0.21 * hf));
        let mut sb = SinWalk::new(ph * 0.5 + 2.0 * cph, tau / (0.43 * hf));
        let mut sf = SinWalk::new(ph * 0.31 + cph, tau * 1.7 / w as f64);
        // Veil octaves: cell sizes as fractions of `h`, drift (fractions of `h` per clock unit).
        let salt = (c.ph * 1000.0) as u32;
        let oct: [(f64, f64, f32); 3] = [(0.40, 0.030, 0.55), (0.17, -0.045, 0.30), (0.075, 0.07, 0.15)];
        let mut veil = Vec::with_capacity(len);
        let mut rays = Vec::with_capacity(len);
        for x in 0..len {
            let n = |v: f64| (0.5 + 0.5 * v) as f32;
            let (r1, r2, r3, r4) = (n(s1.next()), n(s2.next()), n(s3.next()), n(s4.next()));
            let (bundle, fo) = (n(sb.next()), n(sf.next()));
            let u = x as f32 / w as f32;
            let env = smoothstep(c.x0, c.x0 + 0.16, u) * (1.0 - smoothstep(c.x1 - 0.16, c.x1, u));
            if env <= 0.0 {
                veil.push(0);
                rays.push(0);
                continue;
            }
            let xf = x as f64;
            let mut fbm = 0.0;
            for (k, &(cell, drift, wgt)) in oct.iter().enumerate() {
                fbm += wgt * noise1((xf / hf + ph * drift) / cell + 7.3 * k as f64, salt ^ (k as u32 * 0x2545));
            }
            let billow = 0.28 + 0.72 * smoothstep(0.18, 0.86, fbm);
            let fine = 0.30 * r1 * r1 + 0.28 * r2 * r2 + 0.24 * r3 + 0.18 * r4;
            let ray = 0.72 + 0.36 * fine * (0.55 + 0.45 * bundle);
            let fold = 0.5 + 0.5 * fo * fo.sqrt();
            let base = env * fold * billow * c.gain * 1.55 * 1024.0;
            veil.push((base as i32).clamp(0, DRAPE_MAX));
            rays.push(((base * ray) as i32).clamp(0, DRAPE_MAX));
        }
        (veil, rays)
    }

    /// Render a frame; with `incremental` only the rows of the previous ∪ current curtain band are
    /// redrawn (`LiveDirty::Band`), otherwise the whole frame (`Full`).
    pub fn render_bgra_dirty(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, incremental: bool) -> LiveDirty {
        let (iw, ih) = (w as usize, h as usize);
        if iw == 0 || ih == 0 || dst.len() < iw * ih * 4 {
            return LiveDirty::Full;
        }
        self.ensure_size(w, h);
        let rims = Self::rims(iw, ih, phase);
        // The tallest lean of a ray is 0.14 × the tallest crown.
        let lean_max = ((self.luts.iter().map(|l| -l.lo_q8).max().unwrap_or(0) as i64 * TILT_Q16) >> 16) as usize + 2;
        let ray_len = iw + lean_max;
        let mut veils = Vec::with_capacity(3);
        let mut rays = Vec::with_capacity(3);
        for c in &CURTAINS {
            let (v, r) = Self::drapes(c, iw, ih, ray_len, phase);
            veils.push(v);
            rays.push(r);
        }
        // Rim-level brightness of each column drives the N₂ fringe (only the brightest folds).
        let fringe_w: Vec<Vec<i32>> = veils
            .iter()
            .map(|r| r[..iw].iter().map(|&a| ((a - 640).max(0) * 1024) / 384).map(|v| v.min(1024)).collect())
            .collect();
        let mut min_y = i32::MAX;
        let mut max_y = i32::MIN;
        for (k, lut) in self.luts.iter().enumerate() {
            let (lo, hi) = rims[k].iter().fold((i32::MAX, i32::MIN), |(a, b), &v| (a.min(v), b.max(v)));
            min_y = min_y.min((lo + lut.lo_q8) >> 8);
            max_y = max_y.max(((hi + lut.hi_q8) >> 8) + 2);
        }
        let cur = {
            let a = min_y.max(0) as usize;
            let b = (max_y.max(0) as usize).min(ih);
            if a < b {
                (a, b)
            } else {
                (0, 0)
            }
        };

        let full = !incremental || self.prev_band.is_none();
        let prev = self.prev_band.unwrap_or((0, 0));
        // Backdrop rows: everything outside the band on a full frame, else what the old band left.
        let mut spans: Vec<(usize, usize, bool)> = Vec::new();
        let mut push = |a: usize, b: usize, band: bool| {
            if a < b {
                spans.push((a, b, band));
            }
        };
        if full {
            push(0, cur.0, false);
            push(cur.1, ih, false);
        } else {
            push(prev.0, prev.1.min(cur.0).max(prev.0), false);
            push(prev.0.max(cur.1), prev.1, false);
        }
        let pool = live_pool();
        let band_rows = cur.1 - cur.0;
        let parts = if band_rows == 0 { 0 } else if ih < 256 { 1 } else { pool.workers().min(band_rows.div_ceil(16)).max(1) };
        if parts > 0 {
            let per = band_rows.div_ceil(parts);
            let mut y = cur.0;
            while y < cur.1 {
                let e = (y + per).min(cur.1);
                push(y, e, true);
                y = e;
            }
        }
        spans.sort_unstable_by_key(|s| s.0);
        let kinds: Vec<bool> = spans.iter().map(|s| s.2).collect();
        let ranges: Vec<(usize, usize)> = spans.iter().map(|s| (s.0, s.1)).collect();
        let stride = iw * 4;
        let (sky_q8, sky_pat, star_px, star_q8) = (&self.sky_q8, &self.sky_pat, &self.star_px, &self.star_q8);
        let luts = &self.luts;
        let half = iw >= HALF_RATE_MIN_W;
        let jobs = split_rows(&mut dst[..ih * stride], stride, &ranges);
        // Light every curtain adds at column `x` of row `y` (Q18: Q8 levels × Q10 brightness).
        let sample = |x: usize, y_q8: i32| -> [i32; 3] {
            let mut acc = [0i32; 3];
            for (k, lut) in luts.iter().enumerate() {
                let dq = y_q8 - rims[k][x];
                if dq < lut.lo_q8 || dq > lut.hi_q8 {
                    continue;
                }
                let idx = ((dq - lut.lo_q8) >> 6) as usize;
                let (lr, lv) = if dq < 0 { (((i64::from(-dq) * TILT_Q16) >> 16) as usize, ((i64::from(-dq) * VEIL_TILT_Q16) >> 16) as usize) } else { (0, 0) };
                let (a, ar) = (veils[k][x + lv], rays[k][x + lr]);
                if a == 0 && ar == 0 {
                    continue;
                }
                let (p, q) = (&lut.veil[idx], &lut.ray[idx]);
                acc[0] += a * p[0] + ar * q[0];
                acc[1] += a * p[1] + ar * q[1];
                acc[2] += a * p[2] + ar * q[2];
                let fw = fringe_w[k][x];
                if fw > 0 {
                    let f = &lut.fringe[idx];
                    if f[0] != 0 {
                        let af = (a * fw) >> 10;
                        acc[0] += af * f[0];
                        acc[1] += af * f[1];
                        acc[2] += af * f[2];
                    }
                }
            }
            acc
        };
        let y_q8_of = |y: usize| ((y as i32) << 8) + 128;
        // One row of light (struct of arrays: R, G, B). Wide screens: even columns exact, odd ones
        // the mean of their neighbours (the narrowest ray columns are ≥ 70 px wide there).
        let acc_row = |y: usize, out: &mut LightRow| {
            let yq = y_q8_of(y);
            out.resize(iw);
            let step = if half { 2 } else { 1 };
            let mut x = 0;
            while x < iw {
                out.set(x, sample(x, yq));
                x += step;
            }
            if half {
                let mut x = 1;
                while x < iw {
                    if x + 1 < iw {
                        for c in &mut out.ch {
                            c[x] = (c[x - 1] + c[x + 1]) >> 1;
                        }
                    } else {
                        out.set(x, sample(x, yq));
                    }
                    x += 2;
                }
            }
        };
        let job = |i: usize| {
            let mut g = lock(&jobs[i]);
            let (y0, _, ref mut chunk) = *g;
            let mut scratch = Vec::new();
            let (mut above, mut below, mut cur) = (LightRow::default(), LightRow::default(), LightRow::default());
            // Rows `above` / `below` hold (`usize::MAX` = none).
            let (mut above_y, mut below_y) = (usize::MAX, usize::MAX);
            for (dy, row) in chunk.chunks_exact_mut(stride).enumerate() {
                let y = y0 + dy;
                let (pat, stars) = (&sky_pat[y], &star_px[y][..]);
                if !kinds[i] {
                    with_row_px(row, &mut scratch, |out| Self::fill_bg_row(out, pat, stars));
                    continue;
                }
                let t = y % ROW_STEP;
                let (ya, yb) = (y - t, y - t + ROW_STEP);
                let light: &LightRow = if !half || t == 0 || yb >= ih {
                    // Exact row (reused when the rows before it already computed it).
                    if below_y == y {
                        std::mem::swap(&mut above, &mut below);
                        (above_y, below_y) = (y, above_y);
                    } else if above_y != y {
                        acc_row(y, &mut above);
                        above_y = y;
                    }
                    &above
                } else {
                    if above_y != ya {
                        acc_row(ya, &mut above);
                        above_y = ya;
                    }
                    if below_y != yb {
                        acc_row(yb, &mut below);
                        below_y = yb;
                    }
                    let (wb, wa) = (t as i32, (ROW_STEP - t) as i32);
                    let sh = ROW_STEP.trailing_zeros();
                    cur.resize(iw);
                    for c in 0..3 {
                        for ((o, &a), &b) in cur.ch[c].iter_mut().zip(&above.ch[c]).zip(&below.ch[c]) {
                            *o = (a * wa + b * wb) >> sh;
                        }
                    }
                    &cur
                };
                // Unquantized Q8 backdrop + Q18 aurora light, single-pass ordered Bayer dither before
                // clamping to u8 (zero double-dithering, zero temporal shimmer, exact match with sky_pat
                // wherever aurora light is 0).
                let sq = sky_q8[y];
                let st_q8 = &star_q8[y][..];
                let dith: [i32; 4] = std::array::from_fn(|k| bayer_q8(k, y) + 128);
                let [lr, lg, lb] = &light.ch;
                let ch = |base_q8: i32, l: i32, d: i32| ((base_q8 + ((l + 512) >> 10) + d) >> 8).clamp(0, 255) as u32;
                let px = |base: [i32; 3], r: i32, g: i32, bl: i32, d: i32| {
                    0xFF00_0000 | (ch(base[0], r, d) << 16) | (ch(base[1], g, d) << 8) | ch(base[2], bl, d)
                };
                with_row_px(row, &mut scratch, |out| {
                    // 4 pixels at a time: the sky and the dither repeat every 4 columns.
                    let n4 = iw / 4 * 4;
                    for (((o, r), g), bl) in out[..n4]
                        .as_chunks_mut::<4>()
                        .0
                        .iter_mut()
                        .zip(lr.as_chunks::<4>().0)
                        .zip(lg.as_chunks::<4>().0)
                        .zip(lb.as_chunks::<4>().0)
                    {
                        for k in 0..4 {
                            o[k] = px(sq, r[k], g[k], bl[k], dith[k]);
                        }
                    }
                    for x in n4..iw {
                        out[x] = px(sq, lr[x], lg[x], lb[x], dith[x & 3]);
                    }
                    for &(x, base) in st_q8 {
                        let x = x as usize;
                        out[x] = px(base, lr[x], lg[x], lb[x], dith[x & 3]);
                    }
                });
            }
        };
        if ih < 256 {
            (0..jobs.len()).for_each(job);
        } else {
            pool.run(jobs.len(), &job);
        }
        drop(jobs);
        self.prev_band = Some(cur);
        if full {
            LiveDirty::Full
        } else {
            let (a, b) = match (prev.1 > prev.0, cur.1 > cur.0) {
                (true, true) => (prev.0.min(cur.0), prev.1.max(cur.1)),
                (false, true) => cur,
                _ => prev,
            };
            LiveDirty::Band { y0: a as u32, y1: b as u32 }
        }
    }

    /// Rim row of curtain `k` at column `x` (tests: where the emerald edge must be).
    #[cfg(test)]
    pub(crate) fn rim_row(k: usize, x: usize, w: usize, h: usize, phase: f32) -> usize {
        (Self::rims(w, h, phase)[k][x] >> 8) as usize
    }

    /// Curtain height of `k` in px (tests).
    #[cfg(test)]
    pub(crate) fn curtain_height(k: usize, h: usize) -> usize {
        (CURTAINS[k].height * h as f32) as usize
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn frame(w: u32, h: u32, phase: f32) -> Vec<u8> {
        let mut buf = vec![0u8; (w * h * 4) as usize];
        BorealisEngine::new().render_bgra_dirty(&mut buf, w, h, phase, false);
        buf
    }

    fn px(buf: &[u8], w: usize, x: usize, y: usize) -> [i32; 3] {
        let o = (y * w + x) * 4;
        [buf[o + 2] as i32, buf[o + 1] as i32, buf[o] as i32]
    }

    #[test]
    fn emission_spectrum_follows_altitude() {
        let g = emission(0.05);
        assert!(g[1] > g[0] && g[1] > g[2], "emerald at the rim {g:?}");
        let t = emission(0.48);
        assert!(t[1] > 150.0 && t[2] > 150.0 && t[0] < 30.0, "teal {t:?}");
        let v = emission(0.75);
        assert!(v[2] > v[1] && v[0] > v[1], "violet-crimson crown {v:?}");
        // Feathered below the rim (no paper-cutout edge, but it does fade out), tall and soft above.
        let lut = CurtainLut::build(&CURTAINS[1], 1080);
        let at = |d_px: f32| {
            let i = (((d_px * 256.0) as i32 - lut.lo_q8) >> 6) as usize;
            lut.veil[i.min(lut.veil.len() - 1)][1]
        };
        assert!(at(-1.0) > 0 && at(6.0) > at(-1.0) / 2, "soft feathered rim: {} vs {}", at(6.0), at(-1.0));
        assert!(at(40.0) < at(-1.0) / 8, "fades out below: {} vs {}", at(40.0), at(-1.0));
        assert!(at(lut.hi_q8 as f32 / 256.0 - 0.5) <= 1, "bloom ends at zero");
        // The feather is monotone: no dark band under the rim.
        let mut last = at(0.0);
        for d in 1..60 {
            let v = at(d as f32);
            assert!(v <= last, "monotone feather at {d}px");
            last = v;
        }
        assert!(at(-60.0) > at(-1.0) / 4, "tall soft decay upward");
        // The ray drapes are broad and gentle: modulation within 0.72..1.08 of the veil.
        let (veil, rays) = BorealisEngine::drapes(&CURTAINS[1], 1920, 1080, 1920, 3.0);
        for x in 200..1400 {
            if veil[x] > 200 {
                let r = rays[x] as f32 / veil[x] as f32;
                assert!((0.70..=1.10).contains(&r), "ray contrast {r} at {x}");
            }
        }
    }

    #[test]
    fn rim_is_emerald_crown_is_violet_sky_is_dark() {
        let (w, h) = (640usize, 360usize);
        let buf = frame(w as u32, h as u32, 7.0);
        // Main curtain, column in its brightest stretch.
        let (mut green_rim, mut violet_crown) = (0, 0);
        for x in (w / 8..w / 2).step_by(3) {
            let rim = BorealisEngine::rim_row(1, x, w, h, 7.0);
            let hp = BorealisEngine::curtain_height(1, h);
            // The emerald emission peaks just above the soft lower border.
            let p = px(&buf, w, x, rim.saturating_sub((hp as f32 * PEAK_HF) as usize));
            if p[1] > p[0] && p[1] > p[2] && p[1] > 60 {
                green_rim += 1;
            }
            let c = px(&buf, w, x, rim.saturating_sub(hp * 82 / 100));
            if c[2] > c[1] && c[0] > c[1] {
                violet_crown += 1;
            }
            // Well below the (feathered) rim the sky is dark again, where no lower curtain hangs.
            if (x as f32) < CURTAINS[2].x0 * w as f32 {
                let below = px(&buf, w, x, (rim + h * 8 / 100).min(h - 1));
                assert!(below.iter().all(|&v| v < 40), "dark below the rim at x={x}: {below:?}");
            }
        }
        assert!(green_rim > 25, "emerald rim columns: {green_rim}");
        assert!(violet_crown > 25, "violet crown columns: {violet_crown}");
        // The zenith stays deep midnight.
        let top = px(&buf, w, 3, 0);
        assert_eq!(top, [2, 6, 16]);
    }

    #[test]
    fn incremental_band_matches_full_and_animates() {
        let (w, h) = (400u32, 260u32);
        let mut eng = BorealisEngine::new();
        let mut a = vec![0u8; (w * h * 4) as usize];
        assert_eq!(eng.render_bgra_dirty(&mut a, w, h, 1.0, true), LiveDirty::Full);
        let mut last = a.clone();
        for step in 1..6 {
            let phase = 1.0 + step as f32 * 0.4;
            let LiveDirty::Band { y0, y1 } = eng.render_bgra_dirty(&mut a, w, h, phase, true) else { panic!("band") };
            assert!(y1 - y0 < h);
            assert!(a == frame(w, h, phase), "incremental == full at {phase}");
            assert!(a != last, "animation advances");
            last = a.clone();
        }
    }

    #[test]
    fn bayer4_is_balanced_and_smooths_shallow_ramp_without_clipping() {
        let sum: i32 = BAYER4.iter().flatten().sum();
        assert_eq!(sum, 0, "4x4 Bayer matrix must have zero DC bias");
        for row in &BAYER4 {
            for &v in row {
                assert!((-128..128).contains(&v), "Q8 offset {v} out of [-0.5, +0.5) LSB");
            }
        }
        // Exact bounds 0 and 255 must never clip/wrap or introduce noise.
        for y in 0..4 {
            for x in 0..4 {
                assert_eq!(dither_q8_u8(0, x, y), 0);
                assert_eq!(dither_q8_u8(255 << 8, x, y), 255);
                assert_eq!(dither_q8_u8(16 << 8, x, y), 16);
            }
        }
        // Shallow 1-step ramp from 16.0 to 17.0 in 1/16 LSB steps: spatial mean increases monotonically
        // and stays strictly within [16, 17].
        let mut prev_sum = 0u32;
        for step in 0..=16 {
            let val_q8 = (16 << 8) + step * 16;
            let mut tile_sum = 0u32;
            for y in 0..4 {
                for x in 0..4 {
                    let q = dither_q8_u8(val_q8, x, y);
                    assert!(q == 16 || q == 17, "unexpected value {q} at step {step}");
                    tile_sum += q;
                }
            }
            assert!(tile_sum >= prev_sum, "non-monotone ramp at step {step}");
            prev_sum = tile_sum;
        }
        assert_eq!(prev_sum, 17 * 16);
    }
}
