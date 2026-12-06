//! Native-4K 3D NASA-textured + procedural Solar System live wallpaper (`solar-system`).
//!
//! Planetary texture maps derived from NASA / JPL / Hubble / Cassini / New Horizons data &
//! Solar System Scope (CC-BY 4.0).
//!
//! Features:
//! - Deep cosmic backdrop with subtle Milky Way dust lane, pinpoint spectral stars, and
//!   zero-DC-bias 4x4 ordered Bayer dithering (cached per size/theme/hue-step).
//! - Blazing animated Sun sampled from NASA SDO imagery with limb darkening and seamless
//!   volumetric Gaussian coronal bloom + streamers.
//! - All 8 planets + Pluto (9 worlds!) orbiting on inclined Keplerian ellipses with true 3D
//!   depth sorting around the Sun, plus Earth's Moon, 3 Galilean moons around Jupiter, Titan
//!   around Saturn, Charon around Pluto, and a 180-body Asteroid Belt.
//! - Real NASA/Hubble/Cassini/New Horizons equirectangular maps (bilinearly sampled on rotating
//!   tilted 3D spheres) with drifting Earth weather clouds, NASA Cassini Saturn ring radial strip
//!   with true back/front occlusion & shadows, 3D Sun-facing day/night shading, and atmospheric
//!   limb glow.
//! - 160 Hz pointer 3D camera tilt parallax, full [`LiveColor`] harmony, and bit-exact
//!   incremental 64x64 tile dirty updates.

use super::palette::{self, Rgb};
use super::{live_pool, lock, split_rows, DirtyRect, LiveColor, LiveDirty};
use std::f32::consts::TAU;
use std::ffi::c_void;
use std::sync::OnceLock;

const TILE: usize = 64;
const POOL_MIN_PX: i64 = 48_000;
const CAM_DIST: f32 = 3.6;
const HUE_STEP_DEG: f32 = 10.0;
const BG_STAR_COUNT: u32 = 280;
const TWINKLE_STAR_COUNT: u32 = 44;
const ASTEROID_COUNT: u32 = 180;
const ORBIT_SEGMENTS_INNER: usize = 72;
const ORBIT_SEGMENTS_OUTER: usize = 108;

/// 4x4 ordered Bayer matrix in 32nds of an LSB (`[-15, +15]`, zero DC bias).
const BAYER4_32: [[i32; 4]; 4] = [
    [-15, 1, -11, 5],
    [9, -7, 13, -3],
    [-9, 7, -13, 3],
    [15, -1, 11, -5],
];

#[inline(always)]
fn bayer_f32(x: usize, y: usize) -> f32 {
    BAYER4_32[y & 3][x & 3] as f32 * (1.0 / 32.0)
}

#[inline(always)]
fn quantize_dither(v: f32, d: f32) -> u8 {
    (v + d + 0.5).clamp(0.0, 255.0) as u8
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
    p[3] = 255;
}

#[inline(always)]
fn px_at(chunk: &mut [u8], stride: usize, y_base: i32, x: i32, y: i32) -> &mut [u8] {
    let o = (y - y_base) as usize * stride + x as usize * 4;
    &mut chunk[o..o + 4]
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
fn screen(d: Rgb, c: Rgb) -> Rgb {
    [
        d[0] + (255.0 - d[0]) * (c[0] * (1.0 / 255.0)).min(1.0),
        d[1] + (255.0 - d[1]) * (c[1] * (1.0 / 255.0)).min(1.0),
        d[2] + (255.0 - d[2]) * (c[2] * (1.0 / 255.0)).min(1.0),
    ]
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

type Vec3 = [f32; 3];

#[inline(always)]
fn dot3(a: Vec3, b: Vec3) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline(always)]
fn cross3(a: Vec3, b: Vec3) -> Vec3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

#[inline(always)]
fn add3(a: Vec3, b: Vec3) -> Vec3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

#[inline(always)]
fn mul3(a: Vec3, s: f32) -> Vec3 {
    [a[0] * s, a[1] * s, a[2] * s]
}

#[inline(always)]
fn norm3(a: Vec3) -> Vec3 {
    let l2 = dot3(a, a);
    if l2 > 1e-12 {
        mul3(a, 1.0 / l2.sqrt())
    } else {
        [0.0, 0.0, 1.0]
    }
}

/// Smooth seam-free 3D spherical trig fBm in `[0, 1]`.
#[inline(always)]
fn sph_fbm(x: f32, y: f32, z: f32) -> f32 {
    let a = (x * 3.1 + (y * 2.7 + z * 1.9).sin()).sin();
    let b = (y * 5.3 - (z * 4.1 - x * 3.3).cos()).cos();
    let c = ((x * 8.7 + z * 7.3) * 0.7 + (y * 9.1).sin()).sin();
    (0.50 + 0.28 * a + 0.14 * b + 0.08 * c).clamp(0.0, 1.0)
}

#[inline]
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
        if !active {
            self.x = 0.5;
            self.y = 0.5;
            self.active = false;
            return;
        }
        let cx = if x.is_finite() { x.clamp(0.0, 1.0) } else { 0.5 };
        let cy = if y.is_finite() { y.clamp(0.0, 1.0) } else { 0.5 };
        const PTR_BINS: f32 = 96.0;
        let qx = (cx * PTR_BINS).round() / PTR_BINS;
        let qy = (cy * PTR_BINS).round() / PTR_BINS;
        // Hysteresis keeps sub-step (1-3px) cursor jitter from re-dirtying all orbit tiles.
        if !self.active || (cx - self.x).abs() >= (0.65 / PTR_BINS) || (cy - self.y).abs() >= (0.65 / PTR_BINS) {
            self.x = qx;
            self.y = qy;
            self.active = true;
        }
    }

    fn sig(self) -> (u32, u32, bool) {
        if self.active {
            (self.x.to_bits(), self.y.to_bits(), true)
        } else {
            (0, 0, false)
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct BackdropKey {
    w: u32,
    h: u32,
    color: LiveColor,
    accent: [u8; 3],
    hue_step: i32,
}

#[derive(Clone, Copy)]
struct SpaceTheme {
    sky_edge: Rgb,
    sky_mid: Rgb,
    mw_dust: Rgb,
    mw_core: Rgb,
    orbit_tint: Rgb,
    star_tints: [Rgb; 4],
    ambient_tint: Rgb,
    ambient_mix: f32,
}

impl SpaceTheme {
    fn for_backdrop(color: LiveColor, accent: [u8; 3], hue_step_idx: i32) -> Self {
        let bh = step_hue(color, hue_step_idx);
        Self::build(color, accent, &bh)
    }

    fn build(color: LiveColor, accent: [u8; 3], hue: &Option<[[f32; 3]; 3]>) -> Self {
        let tones = theme_tones(color, accent);
        let base_stars = [hex(0xe4eeff), hex(0xc5dbff), hex(0xfff1d6), hex(0xffd8b2)];
        match tones {
            Some(t) => {
                let sky_edge = mix(hex(0x020309), with_luma(t.second, 6.0), 0.35);
                let sky_mid = mix(hex(0x070c1e), with_luma(mix(t.second, t.glow, 0.35), 14.0), 0.45);
                let mw_dust = palette::scale(mix(t.second, t.glow, 0.35), 0.28);
                let mw_core = palette::scale(mix(t.glow, t.core, 0.30), 0.20);
                let orbit_tint = mix(t.core, [220.0, 232.0, 255.0], 0.32);
                let star_tints = base_stars.map(|s| mix(s, t.core, 0.30));
                Self {
                    sky_edge,
                    sky_mid,
                    mw_dust,
                    mw_core,
                    orbit_tint,
                    star_tints,
                    ambient_tint: mix(t.second, t.glow, 0.45),
                    ambient_mix: 0.24,
                }
            }
            None => Self {
                sky_edge: hue_rot(hex(0x020309), hue),
                sky_mid: hue_rot(hex(0x070c1e), hue),
                mw_dust: hue_rot(hex(0x142554), hue),
                mw_core: hue_rot(hex(0x281d42), hue),
                orbit_tint: hue_rot(hex(0x9fc2ff), hue),
                star_tints: base_stars.map(|s| hue_rot(s, hue)),
                ambient_tint: hue_rot(hex(0x1c3168), hue),
                ambient_mix: if hue.is_some() { 0.22 } else { 0.0 },
            },
        }
    }
}

// ---------------------------------------------------------------------------
// 3D Camera & Keplerian Solar System Catalogue (All 8 Planets + Pluto!)
// ---------------------------------------------------------------------------

#[derive(Clone, Copy)]
struct Camera {
    origin_x: f32,
    origin_y: f32,
    scale: f32,
    cam_x: Vec3,
    cam_y: Vec3,
    cam_z: Vec3,
}

impl Camera {
    fn from_pointer(w: u32, h: u32, ptr: PointerState) -> Self {
        let (wf, hf) = (w as f32, h as f32);
        let scale = hf.min(wf * (9.0 / 16.0));
        let (px, py) = if ptr.active {
            ((ptr.x - 0.5) * 2.0, (ptr.y - 0.5) * 2.0)
        } else {
            (0.0, 0.0)
        };
        let yaw = (px * 5.5).to_radians();
        let pitch = (24.5 + py * 4.5).clamp(15.0, 36.0).to_radians();
        let roll = (-6.2_f32).to_radians();

        let (sy, cy) = yaw.sin_cos();
        let (sp, cp) = pitch.sin_cos();
        let (sr, cr) = roll.sin_cos();

        let cam_z = [sy * cp, -cy * cp, sp];
        let right0 = norm3(cross3([0.0, 0.0, 1.0], cam_z));
        let down0 = norm3(cross3(right0, cam_z));

        let cam_x = [
            right0[0] * cr + down0[0] * sr,
            right0[1] * cr + down0[1] * sr,
            right0[2] * cr + down0[2] * sr,
        ];
        let cam_y = [
            -right0[0] * sr + down0[0] * cr,
            -right0[1] * sr + down0[1] * cr,
            -right0[2] * sr + down0[2] * cr,
        ];

        Self {
            origin_x: wf * 0.504 - px * 0.011 * wf,
            origin_y: hf * 0.505 - py * 0.008 * hf,
            scale,
            cam_x,
            cam_y,
            cam_z,
        }
    }

    #[inline(always)]
    fn project(&self, p: Vec3) -> (f32, f32, f32, f32) {
        let vx = dot3(p, self.cam_x);
        let vy = dot3(p, self.cam_y);
        let vz = dot3(p, self.cam_z);
        let persp = CAM_DIST / (CAM_DIST - vz).max(0.45);
        (
            self.origin_x + vx * persp * self.scale,
            self.origin_y + vy * persp * self.scale,
            vz,
            persp,
        )
    }

    #[inline(always)]
    fn world_to_cam(&self, v: Vec3) -> Vec3 {
        [dot3(v, self.cam_x), dot3(v, self.cam_y), dot3(v, self.cam_z)]
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum PlanetKind {
    Mercury,
    Venus,
    Earth,
    Mars,
    Jupiter,
    Saturn,
    Uranus,
    Neptune,
    Pluto,
    Moon(MoonStyle),
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum MoonStyle {
    Luna,
    Io,
    Europa,
    Ganymede,
    Titan,
    Charon,
}

#[derive(Clone, Copy)]
struct RingSpec {
    inner: f32,
    outer: f32,
    is_saturn: bool,
}

#[derive(Clone, Copy)]
struct PlanetSpec {
    kind: PlanetKind,
    a: f32,
    ecc: f32,
    inc_deg: f32,
    asc_deg: f32,
    argp_deg: f32,
    m0_deg: f32,
    orb_turns_1000: i32,
    radius: f32,
    obliquity_deg: f32,
    tilt_az_deg: f32,
    spin0_deg: f32,
    spin_turns_1000: i32,
    orbit_tint: [u8; 3],
    atmo_col: [u8; 3],
    atmo_strength: f32,
    ring: Option<RingSpec>,
}

const PLANETS: [PlanetSpec; 9] = [
    PlanetSpec {
        kind: PlanetKind::Mercury,
        a: 0.122,
        ecc: 0.08,
        inc_deg: 7.0,
        asc_deg: 48.0,
        argp_deg: 29.0,
        m0_deg: 76.0,
        orb_turns_1000: 80,
        radius: 0.0082,
        obliquity_deg: 2.0,
        tilt_az_deg: 0.0,
        spin0_deg: 15.0,
        spin_turns_1000: 240,
        orbit_tint: [165, 162, 158],
        atmo_col: [0, 0, 0],
        atmo_strength: 0.0,
        ring: None,
    },
    PlanetSpec {
        kind: PlanetKind::Venus,
        a: 0.168,
        ecc: 0.01,
        inc_deg: 3.4,
        asc_deg: 76.0,
        argp_deg: 55.0,
        m0_deg: 255.0,
        orb_turns_1000: 48,
        radius: 0.0138,
        obliquity_deg: 177.0,
        tilt_az_deg: 30.0,
        spin0_deg: 40.0,
        spin_turns_1000: -180,
        orbit_tint: [232, 212, 168],
        atmo_col: [242, 224, 178],
        atmo_strength: 0.45,
        ring: None,
    },
    PlanetSpec {
        kind: PlanetKind::Earth,
        a: 0.226,
        ecc: 0.017,
        inc_deg: 0.5,
        asc_deg: 0.0,
        argp_deg: 102.0,
        m0_deg: 202.0,
        orb_turns_1000: 30,
        radius: 0.0154,
        obliquity_deg: 23.4,
        tilt_az_deg: 35.0,
        spin0_deg: 80.0,
        spin_turns_1000: 405,
        orbit_tint: [110, 188, 248],
        atmo_col: [100, 180, 245],
        atmo_strength: 0.78,
        ring: None,
    },
    PlanetSpec {
        kind: PlanetKind::Mars,
        a: 0.282,
        ecc: 0.055,
        inc_deg: 1.85,
        asc_deg: 49.0,
        argp_deg: 286.0,
        m0_deg: 90.0,
        orb_turns_1000: 20,
        radius: 0.0110,
        obliquity_deg: 25.2,
        tilt_az_deg: 65.0,
        spin0_deg: 130.0,
        spin_turns_1000: 380,
        orbit_tint: [222, 128, 88],
        atmo_col: [235, 148, 108],
        atmo_strength: 0.24,
        ring: None,
    },
    PlanetSpec {
        kind: PlanetKind::Jupiter,
        a: 0.435,
        ecc: 0.035,
        inc_deg: 1.3,
        asc_deg: 100.0,
        argp_deg: 273.0,
        m0_deg: 113.0,
        orb_turns_1000: 9,
        radius: 0.0375,
        obliquity_deg: 3.1,
        tilt_az_deg: 20.0,
        spin0_deg: 66.6,
        spin_turns_1000: 676,
        orbit_tint: [228, 198, 158],
        atmo_col: [240, 220, 190],
        atmo_strength: 0.22,
        ring: None,
    },
    PlanetSpec {
        kind: PlanetKind::Saturn,
        a: 0.552,
        ecc: 0.04,
        inc_deg: 2.5,
        asc_deg: 113.0,
        argp_deg: 339.0,
        m0_deg: 266.0,
        orb_turns_1000: 6,
        radius: 0.0290,
        obliquity_deg: 26.7,
        tilt_az_deg: 250.0,
        spin0_deg: 50.0,
        spin_turns_1000: 580,
        orbit_tint: [232, 212, 164],
        atmo_col: [240, 224, 184],
        atmo_strength: 0.24,
        ring: Some(RingSpec { inner: 1.28, outer: 2.26, is_saturn: true }),
    },
    PlanetSpec {
        kind: PlanetKind::Uranus,
        a: 0.642,
        ecc: 0.035,
        inc_deg: 0.8,
        asc_deg: 74.0,
        argp_deg: 96.0,
        m0_deg: 141.0,
        orb_turns_1000: 4,
        radius: 0.0196,
        obliquity_deg: 97.8,
        tilt_az_deg: 35.0,
        spin0_deg: 0.0,
        spin_turns_1000: -440,
        orbit_tint: [138, 220, 232],
        atmo_col: [148, 228, 238],
        atmo_strength: 0.42,
        ring: Some(RingSpec { inner: 1.48, outer: 1.72, is_saturn: false }),
    },
    PlanetSpec {
        kind: PlanetKind::Neptune,
        a: 0.706,
        ecc: 0.01,
        inc_deg: 1.8,
        asc_deg: 131.0,
        argp_deg: 273.0,
        m0_deg: 56.0,
        orb_turns_1000: 3,
        radius: 0.0190,
        obliquity_deg: 28.3,
        tilt_az_deg: 235.0,
        spin0_deg: 210.0,
        spin_turns_1000: 480,
        orbit_tint: [108, 160, 245],
        atmo_col: [90, 148, 248],
        atmo_strength: 0.50,
        ring: None,
    },
    PlanetSpec {
        kind: PlanetKind::Pluto,
        a: 0.762,
        ecc: 0.055,
        inc_deg: 16.5,
        asc_deg: 128.0,
        argp_deg: 6.0,
        m0_deg: 37.0,
        orb_turns_1000: 2,
        radius: 0.0080,
        obliquity_deg: 122.5,
        tilt_az_deg: 210.0,
        spin0_deg: 22.0,
        spin_turns_1000: -270,
        orbit_tint: [212, 192, 174],
        atmo_col: [195, 206, 224],
        atmo_strength: 0.14,
        ring: None,
    },
];

const SUN_WORLD_RADIUS: f32 = 0.050;

/// Evaluate a Keplerian orbital point in 3D world space for eccentric anomaly `ea`.
fn kepler_point(spec: &PlanetSpec, ea: f32) -> Vec3 {
    let b = spec.a * (1.0 - spec.ecc * spec.ecc).sqrt();
    let (se, ce) = ea.sin_cos();
    let x_orb = spec.a * (ce - spec.ecc);
    let y_orb = b * se;

    let (sw, cw) = spec.argp_deg.to_radians().sin_cos();
    let x1 = x_orb * cw - y_orb * sw;
    let y1 = x_orb * sw + y_orb * cw;

    let (si, ci) = spec.inc_deg.to_radians().sin_cos();
    let x2 = x1;
    let y2 = y1 * ci;
    let z2 = y1 * si;

    let (so, co) = spec.asc_deg.to_radians().sin_cos();
    [x2 * co - y2 * so, x2 * so + y2 * co, z2]
}

fn solve_eccentric_anomaly(mean_anom: f32, ecc: f32) -> f32 {
    let mut ea = mean_anom + ecc * mean_anom.sin();
    for _ in 0..2 {
        let (s, c) = ea.sin_cos();
        let f = ea - ecc * s - mean_anom;
        let fp = 1.0 - ecc * c;
        ea -= f / fp;
    }
    ea
}

fn planet_world_pos(spec: &PlanetSpec, phase: f32) -> Vec3 {
    let m = spec.m0_deg.to_radians() + phase * (spec.orb_turns_1000 as f32 * TAU / 1000.0);
    let ea = solve_eccentric_anomaly(m, spec.ecc);
    kepler_point(spec, ea)
}

/// Build orthonormal rotating body frame `(rot_u, rot_v, pole)` in world space.
fn planet_spin_frame(obliquity_deg: f32, tilt_az_deg: f32, spin_rad: f32) -> (Vec3, Vec3, Vec3) {
    let (st, ct) = obliquity_deg.to_radians().sin_cos();
    let (sa, ca) = tilt_az_deg.to_radians().sin_cos();
    let pole = norm3([st * ca, st * sa, ct]);
    let ref_v = if pole[2].abs() < 0.92 { [0.0, 0.0, 1.0] } else { [1.0, 0.0, 0.0] };
    let eq_u0 = norm3(cross3(ref_v, pole));
    let eq_v0 = cross3(pole, eq_u0);
    let (ss, cs) = spin_rad.sin_cos();
    let rot_u = add3(mul3(eq_u0, cs), mul3(eq_v0, ss));
    let rot_v = add3(mul3(eq_u0, -ss), mul3(eq_v0, cs));
    (rot_u, rot_v, pole)
}

// ---------------------------------------------------------------------------
// Embedded NASA / Hubble / Cassini / New Horizons Textures & UV Sampling
// ---------------------------------------------------------------------------

const TEX_SUN: &[u8] = include_bytes!("../../assets/solar/sun.jpg");
const TEX_MERCURY: &[u8] = include_bytes!("../../assets/solar/mercury.jpg");
const TEX_VENUS: &[u8] = include_bytes!("../../assets/solar/venus.jpg");
const TEX_EARTH: &[u8] = include_bytes!("../../assets/solar/earth.jpg");
const TEX_EARTH_CLOUDS: &[u8] = include_bytes!("../../assets/solar/earth_clouds.jpg");
const TEX_MOON: &[u8] = include_bytes!("../../assets/solar/moon.jpg");
const TEX_MARS: &[u8] = include_bytes!("../../assets/solar/mars.jpg");
const TEX_JUPITER: &[u8] = include_bytes!("../../assets/solar/jupiter.jpg");
const TEX_SATURN: &[u8] = include_bytes!("../../assets/solar/saturn.jpg");
const TEX_SATURN_RING: &[u8] = include_bytes!("../../assets/solar/saturn_ring.png");
const TEX_URANUS: &[u8] = include_bytes!("../../assets/solar/uranus.jpg");
const TEX_NEPTUNE: &[u8] = include_bytes!("../../assets/solar/neptune.jpg");
const TEX_PLUTO: &[u8] = include_bytes!("../../assets/solar/pluto.jpg");

struct EquirectTex {
    w: usize,
    h: usize,
    /// Packed `[r, g, b, tag]`, where `tag` is `255` on Earth's oceans or cloud luminance.
    px: Vec<[u8; 4]>,
}

impl EquirectTex {
    #[inline(always)]
    fn sample_uv(&self, u: f32, v: f32) -> (Rgb, f32) {
        let wf = self.w as f32;
        let hf = self.h as f32;
        let fx = u.rem_euclid(1.0) * wf - 0.5;
        let fy = v.clamp(0.0, 1.0) * hf - 0.5;
        let x0 = (fx.floor() as i32).rem_euclid(self.w as i32) as usize;
        let x1 = (x0 + 1) % self.w;
        let y0 = (fy.floor() as i32).clamp(0, self.h as i32 - 1) as usize;
        let y1 = (y0 + 1).min(self.h - 1);
        let tx = fx - fx.floor();
        let ty = (fy - fy.floor()).clamp(0.0, 1.0);

        let p00 = self.px[y0 * self.w + x0];
        let p10 = self.px[y0 * self.w + x1];
        let p01 = self.px[y1 * self.w + x0];
        let p11 = self.px[y1 * self.w + x1];

        let lerp = |k: usize| {
            let a = f32::from(p00[k]) + (f32::from(p10[k]) - f32::from(p00[k])) * tx;
            let b = f32::from(p01[k]) + (f32::from(p11[k]) - f32::from(p01[k])) * tx;
            a + (b - a) * ty
        };
        ([lerp(0), lerp(1), lerp(2)], lerp(3) * (1.0 / 255.0))
    }

    #[inline(always)]
    fn sample_dir(&self, bx: f32, by: f32, bz: f32) -> (Rgb, f32) {
        let lon = by.atan2(bx);
        let lat = bz.clamp(-1.0, 1.0).asin();
        let u = lon * (1.0 / TAU) + 0.5;
        let v = 0.5 - lat * (1.0 / std::f32::consts::PI);
        self.sample_uv(u, v)
    }
}

struct DlGuard {
    handles: [*mut c_void; 3],
}

impl Drop for DlGuard {
    fn drop(&mut self) {
        for &h in &self.handles {
            if !h.is_null() {
                unsafe {
                    libc::dlclose(h);
                }
            }
        }
    }
}

struct GdkPixbufLoaderApi {
    lib: *mut c_void,
    gobj: *mut c_void,
    glib: *mut c_void,
    new_with_type: unsafe extern "C" fn(*const libc::c_char, *mut *mut c_void) -> *mut c_void,
    write: unsafe extern "C" fn(*mut c_void, *const u8, usize, *mut *mut c_void) -> libc::c_int,
    close: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> libc::c_int,
    get_pixbuf: unsafe extern "C" fn(*mut c_void) -> *mut c_void,
    get_width: unsafe extern "C" fn(*const c_void) -> libc::c_int,
    get_height: unsafe extern "C" fn(*const c_void) -> libc::c_int,
    get_rowstride: unsafe extern "C" fn(*const c_void) -> libc::c_int,
    get_n_channels: unsafe extern "C" fn(*const c_void) -> libc::c_int,
    get_bits_per_sample: unsafe extern "C" fn(*const c_void) -> libc::c_int,
    get_pixels: unsafe extern "C" fn(*const c_void) -> *const u8,
    unref: unsafe extern "C" fn(*mut c_void),
    err_free: Option<unsafe extern "C" fn(*mut c_void)>,
}

impl Drop for GdkPixbufLoaderApi {
    fn drop(&mut self) {
        unsafe {
            for &h in &[self.glib, self.gobj, self.lib] {
                if !h.is_null() {
                    libc::dlclose(h);
                }
            }
        }
    }
}

impl GdkPixbufLoaderApi {
    unsafe fn load() -> Option<Self> {
        unsafe {
            let lib = libc::dlopen(c"libgdk_pixbuf-2.0.so.0".as_ptr(), libc::RTLD_LAZY);
            if lib.is_null() {
                return None;
            }
            let gobj = libc::dlopen(c"libgobject-2.0.so.0".as_ptr(), libc::RTLD_LAZY);
            let glib = libc::dlopen(c"libglib-2.0.so.0".as_ptr(), libc::RTLD_LAZY);
            let mut guard = DlGuard {
                handles: [glib, gobj, lib],
            };

            macro_rules! sym {
                ($h:expr, $name:expr, $ty:ty) => {{
                    let p = libc::dlsym($h, $name.as_ptr());
                    if p.is_null() {
                        return None;
                    }
                    std::mem::transmute::<*mut c_void, $ty>(p)
                }};
            }

            let unref_h = if !gobj.is_null() { gobj } else { lib };
            let err_free = if !glib.is_null() {
                let p = libc::dlsym(glib, c"g_error_free".as_ptr());
                (!p.is_null()).then(|| std::mem::transmute::<*mut c_void, unsafe extern "C" fn(*mut c_void)>(p))
            } else {
                None
            };

            let api = Self {
                lib,
                gobj,
                glib,
                new_with_type: sym!(lib, c"gdk_pixbuf_loader_new_with_type", unsafe extern "C" fn(*const libc::c_char, *mut *mut c_void) -> *mut c_void),
                write: sym!(lib, c"gdk_pixbuf_loader_write", unsafe extern "C" fn(*mut c_void, *const u8, usize, *mut *mut c_void) -> libc::c_int),
                close: sym!(lib, c"gdk_pixbuf_loader_close", unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> libc::c_int),
                get_pixbuf: sym!(lib, c"gdk_pixbuf_loader_get_pixbuf", unsafe extern "C" fn(*mut c_void) -> *mut c_void),
                get_width: sym!(lib, c"gdk_pixbuf_get_width", unsafe extern "C" fn(*const c_void) -> libc::c_int),
                get_height: sym!(lib, c"gdk_pixbuf_get_height", unsafe extern "C" fn(*const c_void) -> libc::c_int),
                get_rowstride: sym!(lib, c"gdk_pixbuf_get_rowstride", unsafe extern "C" fn(*const c_void) -> libc::c_int),
                get_n_channels: sym!(lib, c"gdk_pixbuf_get_n_channels", unsafe extern "C" fn(*const c_void) -> libc::c_int),
                get_bits_per_sample: sym!(lib, c"gdk_pixbuf_get_bits_per_sample", unsafe extern "C" fn(*const c_void) -> libc::c_int),
                get_pixels: sym!(lib, c"gdk_pixbuf_get_pixels", unsafe extern "C" fn(*const c_void) -> *const u8),
                unref: sym!(unref_h, c"g_object_unref", unsafe extern "C" fn(*mut c_void)),
                err_free,
            };
            guard.handles = [std::ptr::null_mut(); 3];
            Some(api)
        }
    }

    fn free_gerr(&self, gerr: &mut *mut c_void) {
        if !(*gerr).is_null() {
            if let Some(ef) = self.err_free {
                unsafe {
                    ef(*gerr);
                }
            }
            *gerr = std::ptr::null_mut();
        }
    }

    fn decode_jpeg(&self, bytes: &[u8], tag_ocean: bool) -> Option<EquirectTex> {
        unsafe {
            let mut gerr: *mut c_void = std::ptr::null_mut();
            let loader = (self.new_with_type)(c"jpeg".as_ptr(), &mut gerr);
            if loader.is_null() {
                self.free_gerr(&mut gerr);
                return None;
            }
            let ok_w = (self.write)(loader, bytes.as_ptr(), bytes.len(), &mut gerr);
            if ok_w == 0 {
                self.free_gerr(&mut gerr);
                let _ = (self.close)(loader, &mut gerr);
                self.free_gerr(&mut gerr);
                (self.unref)(loader);
                return None;
            }
            let ok_c = (self.close)(loader, &mut gerr);
            if ok_c == 0 {
                self.free_gerr(&mut gerr);
                (self.unref)(loader);
                return None;
            }
            let pb = (self.get_pixbuf)(loader);
            if pb.is_null() {
                (self.unref)(loader);
                return None;
            }
            let w = (self.get_width)(pb).max(0) as usize;
            let h = (self.get_height)(pb).max(0) as usize;
            let rs = (self.get_rowstride)(pb).max(0) as usize;
            let nc = (self.get_n_channels)(pb).max(0) as usize;
            let bps = (self.get_bits_per_sample)(pb);
            let ptr = (self.get_pixels)(pb);
            let out = if w > 0 && h > 0 && bps == 8 && (nc == 3 || nc == 4) && !ptr.is_null() {
                let valid_layout = w
                    .checked_mul(nc)
                    .filter(|&row_bytes| rs >= row_bytes)
                    .and_then(|row_bytes| {
                        (h - 1)
                            .checked_mul(rs)
                            .and_then(|rows_off| rows_off.checked_add(row_bytes))
                    })
                    .zip(w.checked_mul(h));
                if let Some((total, cap)) = valid_layout {
                    let raw = std::slice::from_raw_parts(ptr, total);
                    let mut px = Vec::with_capacity(cap);
                    for y in 0..h {
                        let row = &raw[y * rs..y * rs + w * nc];
                        for x in 0..w {
                            let o = x * nc;
                            let (r, g, b) = (row[o], row[o + 1], row[o + 2]);
                            let tag = if tag_ocean {
                                if b > r.saturating_add(32) && r < 80 { 255 } else { 0 }
                            } else {
                                ((u16::from(r) * 54 + u16::from(g) * 183 + u16::from(b) * 19) >> 8) as u8
                            };
                            px.push([r, g, b, tag]);
                        }
                    }
                    Some(EquirectTex { w, h, px })
                } else {
                    None
                }
            } else {
                None
            };
            (self.unref)(loader);
            out
        }
    }
}

fn decode_saturn_ring_png(bytes: &[u8]) -> Option<Vec<[f32; 4]>> {
    let mut dec = png::Decoder::new(std::io::Cursor::new(bytes));
    dec.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut reader = dec.read_info().ok()?;
    let mut buf = vec![0u8; reader.output_buffer_size()];
    let info = reader.next_frame(&mut buf).ok()?;
    let w = info.width as usize;
    if w == 0 || info.color_type != png::ColorType::Rgba {
        return None;
    }
    let strip = &buf[..w * 4];
    Some(
        strip
            .as_chunks::<4>()
            .0
            .iter()
            .map(|p| {
                let a = if p[3] < 12 { 0.0 } else { f32::from(p[3]) * (1.0 / 255.0) };
                [
                    (f32::from(p[0]) * 1.85).min(255.0),
                    (f32::from(p[1]) * 1.85).min(255.0),
                    (f32::from(p[2]) * 1.85).min(255.0),
                    a,
                ]
            })
            .collect(),
    )
}

/// Fill New Horizons' unmapped southern-winter shadow region seamlessly per column.
fn fill_pluto_southern_shadow(mut tex: EquirectTex) -> EquirectTex {
    let (w, h) = (tex.w, tex.h);
    let max_row_cap = (h * 70) / 100;
    for x in 0..w {
        let mut last_valid = h / 2;
        for y in (h * 45 / 100)..max_row_cap {
            let p = tex.px[y * w + x];
            if u16::from(p[0]) + u16::from(p[1]) + u16::from(p[2]) >= 42 {
                last_valid = y;
            } else {
                break;
            }
        }
        let anchor = last_valid.saturating_sub(3);
        let fill_px = tex.px[anchor * w + x];
        let warm_south = [
            ((u16::from(fill_px[0]) * 3 + 178) / 4) as u8,
            ((u16::from(fill_px[1]) * 3 + 154) / 4) as u8,
            ((u16::from(fill_px[2]) * 3 + 136) / 4) as u8,
            fill_px[3],
        ];
        for y in (anchor + 1)..h {
            let t = ((y - anchor) as f32 / (h - anchor).max(1) as f32).min(1.0);
            let src_y = anchor.saturating_sub(((y - anchor) / 2).min(12));
            let sp = tex.px[src_y * w + x];
            tex.px[y * w + x] = [
                (f32::from(sp[0]) * (1.0 - t * 0.6) + f32::from(warm_south[0]) * (t * 0.6)) as u8,
                (f32::from(sp[1]) * (1.0 - t * 0.6) + f32::from(warm_south[1]) * (t * 0.6)) as u8,
                (f32::from(sp[2]) * (1.0 - t * 0.6) + f32::from(warm_south[2]) * (t * 0.6)) as u8,
                sp[3],
            ];
        }
    }
    tex
}

struct SolarTextures {
    sun: EquirectTex,
    mercury: EquirectTex,
    venus: EquirectTex,
    earth: EquirectTex,
    earth_clouds: EquirectTex,
    moon: EquirectTex,
    mars: EquirectTex,
    jupiter: EquirectTex,
    saturn: EquirectTex,
    saturn_ring: Vec<[f32; 4]>,
    uranus: EquirectTex,
    neptune: EquirectTex,
    pluto: EquirectTex,
}

fn solar_textures() -> Option<&'static SolarTextures> {
    static CACHE: OnceLock<Option<SolarTextures>> = OnceLock::new();
    CACHE
        .get_or_init(|| {
            let api = unsafe { GdkPixbufLoaderApi::load() }?;
            Some(SolarTextures {
                sun: api.decode_jpeg(TEX_SUN, false)?,
                mercury: api.decode_jpeg(TEX_MERCURY, false)?,
                venus: api.decode_jpeg(TEX_VENUS, false)?,
                earth: api.decode_jpeg(TEX_EARTH, true)?,
                earth_clouds: api.decode_jpeg(TEX_EARTH_CLOUDS, false)?,
                moon: api.decode_jpeg(TEX_MOON, false)?,
                mars: api.decode_jpeg(TEX_MARS, false)?,
                jupiter: api.decode_jpeg(TEX_JUPITER, false)?,
                saturn: api.decode_jpeg(TEX_SATURN, false)?,
                saturn_ring: decode_saturn_ring_png(TEX_SATURN_RING)?,
                uranus: api.decode_jpeg(TEX_URANUS, false)?,
                neptune: api.decode_jpeg(TEX_NEPTUNE, false)?,
                pluto: fill_pluto_southern_shadow(api.decode_jpeg(TEX_PLUTO, false)?),
            })
        })
        .as_ref()
}

const EARTH_TEX_W: usize = 256;
const EARTH_TEX_H: usize = 128;

fn point_in_poly(x: f32, y: f32, poly: &[(f32, f32)]) -> bool {
    let mut inside = false;
    let mut j = poly.len() - 1;
    for (i, &(xi, yi)) in poly.iter().enumerate() {
        let (xj, yj) = poly[j];
        if ((yi > y) != (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi) {
            inside = !inside;
        }
        j = i;
    }
    inside
}

const NORTH_AMERICA: &[(f32, f32)] = &[
    (-168.0, 65.0), (-162.0, 55.0), (-138.0, 59.0), (-125.0, 49.0), (-123.0, 38.0),
    (-115.0, 31.0), (-105.0, 20.0), (-92.0, 15.0), (-83.0, 9.0), (-78.0, 9.0),
    (-83.0, 15.0), (-87.0, 21.0), (-97.0, 22.0), (-96.0, 28.0), (-83.0, 29.0),
    (-81.0, 25.0), (-80.0, 32.0), (-75.0, 35.0), (-70.0, 42.0), (-65.0, 44.0),
    (-55.0, 47.0), (-57.0, 52.0), (-64.0, 59.0), (-78.0, 62.0), (-82.0, 68.0),
    (-96.0, 71.0), (-125.0, 71.0), (-156.0, 71.0),
];
const GREENLAND: &[(f32, f32)] = &[
    (-52.0, 60.0), (-42.0, 60.0), (-20.0, 70.0), (-18.0, 81.0), (-45.0, 83.0),
    (-70.0, 78.0), (-56.0, 70.0),
];
const SOUTH_AMERICA: &[(f32, f32)] = &[
    (-78.0, 9.0), (-72.0, 11.0), (-62.0, 10.0), (-50.0, 1.0), (-35.0, -6.0),
    (-39.0, -15.0), (-42.0, -23.0), (-53.0, -33.0), (-64.0, -42.0), (-68.0, -54.0),
    (-74.0, -53.0), (-74.0, -40.0), (-71.0, -30.0), (-70.0, -18.0), (-81.0, -5.0),
    (-79.0, 2.0),
];
const AFRICA: &[(f32, f32)] = &[
    (-17.0, 15.0), (-13.0, 28.0), (-6.0, 36.0), (10.0, 37.0), (11.0, 33.0),
    (25.0, 32.0), (33.0, 31.0), (43.0, 12.0), (51.0, 12.0), (41.0, -2.0),
    (40.0, -11.0), (35.0, -24.0), (28.0, -33.0), (18.0, -35.0), (14.0, -22.0),
    (12.0, -6.0), (9.0, 4.0), (2.0, 6.0), (-8.0, 5.0), (-16.0, 11.0),
];
const MADAGASCAR: &[(f32, f32)] = &[
    (44.0, -25.0), (47.0, -25.0), (50.0, -14.0), (49.0, -12.0), (44.0, -17.0),
];
const EUROPE: &[(f32, f32)] = &[
    (-9.0, 37.0), (-9.0, 43.0), (-2.0, 43.0), (-5.0, 48.0), (2.0, 51.0),
    (8.0, 54.0), (8.0, 57.0), (5.0, 61.0), (15.0, 69.0), (29.0, 71.0),
    (42.0, 67.0), (60.0, 68.0), (60.0, 48.0), (40.0, 46.0), (29.0, 41.0),
    (23.0, 37.0), (18.0, 40.0), (16.0, 38.0), (12.0, 44.0), (8.0, 44.0),
    (3.0, 42.0), (-5.0, 36.0),
];
const BRITAIN: &[(f32, f32)] = &[(-6.0, 50.0), (1.5, 51.0), (-2.0, 58.5), (-6.0, 57.0)];
const IRELAND: &[(f32, f32)] = &[(-10.0, 51.5), (-6.0, 52.0), (-6.0, 55.0), (-10.0, 54.0)];
const ASIA: &[(f32, f32)] = &[
    (27.0, 41.0), (36.0, 36.0), (35.0, 29.0), (43.0, 13.0), (59.0, 22.0),
    (56.0, 26.0), (50.0, 30.0), (62.0, 25.0), (68.0, 24.0), (77.0, 8.0),
    (81.0, 15.0), (90.0, 22.0), (98.0, 16.0), (104.0, 2.0), (105.0, 10.0),
    (109.0, 13.0), (108.0, 21.0), (121.0, 24.0), (122.0, 31.0), (119.0, 39.0),
    (126.0, 35.0), (129.0, 38.0), (135.0, 44.0), (141.0, 53.0), (156.0, 51.0),
    (163.0, 60.0), (179.0, 66.0), (160.0, 70.0), (110.0, 74.0), (72.0, 72.0),
    (60.0, 68.0), (60.0, 48.0), (44.0, 42.0), (40.0, 41.0),
];
const JAPAN: &[(f32, f32)] = &[
    (130.0, 31.0), (136.0, 34.0), (141.0, 38.0), (145.0, 44.0), (140.0, 42.0),
    (136.0, 37.0), (131.0, 34.0),
];
const SUMATRA: &[(f32, f32)] = &[(95.0, 5.0), (105.0, -6.0), (106.0, -3.0), (99.0, 3.0)];
const BORNEO: &[(f32, f32)] = &[(109.0, -3.0), (118.0, -3.0), (118.0, 6.0), (111.0, 2.0)];
const NEW_GUINEA: &[(f32, f32)] = &[
    (132.0, -2.0), (141.0, -3.0), (150.0, -10.0), (140.0, -8.0), (133.0, -4.0),
];
const AUSTRALIA: &[(f32, f32)] = &[
    (114.0, -22.0), (122.0, -17.0), (130.0, -12.0), (136.0, -12.0), (141.0, -11.0),
    (146.0, -18.0), (153.0, -27.0), (150.0, -37.0), (141.0, -38.0), (131.0, -32.0),
    (121.0, -34.0), (115.0, -34.0), (114.0, -26.0),
];
const NEW_ZEALAND: &[(f32, f32)] = &[
    (167.0, -46.0), (174.0, -41.0), (178.0, -37.0), (173.0, -35.0), (172.0, -41.0),
    (166.0, -45.0),
];

/// Equirectangular `[r, g, b, land_alpha]` Blue Marble texture built once from real world geography.
fn earth_texture() -> &'static [[f32; 4]] {
    static TEX: OnceLock<Vec<[f32; 4]>> = OnceLock::new();
    TEX.get_or_init(|| {
        let polys: [&[(f32, f32)]; 15] = [
            NORTH_AMERICA,
            GREENLAND,
            SOUTH_AMERICA,
            AFRICA,
            MADAGASCAR,
            EUROPE,
            BRITAIN,
            IRELAND,
            ASIA,
            JAPAN,
            SUMATRA,
            BORNEO,
            NEW_GUINEA,
            AUSTRALIA,
            NEW_ZEALAND,
        ];
        let mut land = vec![0.0f32; EARTH_TEX_W * EARTH_TEX_H];
        for y in 0..EARTH_TEX_H {
            let lat0 = 90.0 - (y as f32 + 0.5) * (180.0 / EARTH_TEX_H as f32);
            let (sl, cl) = lat0.to_radians().sin_cos();
            for x in 0..EARTH_TEX_W {
                let lon0 = -180.0 + (x as f32 + 0.5) * (360.0 / EARTH_TEX_W as f32);
                let (so, co) = lon0.to_radians().sin_cos();
                let sx = cl * co;
                let sy = cl * so;
                let sz = sl;
                // Organic coastal detail wobble (~1.6 deg) without breaking continent shapes.
                let w1 = (sx * 11.0 + sy * 9.0 + sz * 7.0).sin() * 1.4;
                let w2 = (sy * 13.0 - sz * 11.0).cos() * 1.1;
                let lon = (lon0 + w1).clamp(-179.9, 179.9);
                let lat = (lat0 + w2).clamp(-89.9, 89.9);
                let mut hit = lat <= -69.5 + 3.2 * (lon * 0.06).sin()
                    || point_in_poly(lon, lat, &[(-64.0, -70.0), (-56.0, -63.0), (-61.0, -63.0), (-67.0, -70.0)]);
                if !hit {
                    for poly in polys {
                        if point_in_poly(lon, lat, poly) {
                            hit = true;
                            break;
                        }
                    }
                }
                land[y * EARTH_TEX_W + x] = if hit { 1.0 } else { 0.0 };
            }
        }
        // Smooth coastline mask for crisp AA coastlines & shallow continental shelves.
        let mut shelf = vec![0.0f32; EARTH_TEX_W * EARTH_TEX_H];
        for y in 0..EARTH_TEX_H {
            for x in 0..EARTH_TEX_W {
                let mut sum = 0.0f32;
                let mut wt = 0.0f32;
                for dy in -2i32..=2 {
                    let yy = (y as i32 + dy).clamp(0, EARTH_TEX_H as i32 - 1) as usize;
                    for dx in -2i32..=2 {
                        let xx = (x as i32 + dx).rem_euclid(EARTH_TEX_W as i32) as usize;
                        let w = if dx == 0 && dy == 0 { 4.0 } else if dx.abs() + dy.abs() <= 2 { 1.5 } else { 0.6 };
                        sum += land[yy * EARTH_TEX_W + xx] * w;
                        wt += w;
                    }
                }
                shelf[y * EARTH_TEX_W + x] = sum / wt;
            }
        }

        let mut out = vec![[0.0f32; 4]; EARTH_TEX_W * EARTH_TEX_H];
        for y in 0..EARTH_TEX_H {
            let lat = 90.0 - (y as f32 + 0.5) * (180.0 / EARTH_TEX_H as f32);
            let (sl, cl) = lat.to_radians().sin_cos();
            for x in 0..EARTH_TEX_W {
                let lon = -180.0 + (x as f32 + 0.5) * (360.0 / EARTH_TEX_W as f32);
                let (so, co) = lon.to_radians().sin_cos();
                let n = sph_fbm(cl * co * 2.4, cl * so * 2.4, sl * 2.4);
                let idx = y * EARTH_TEX_W + x;
                let is_land = land[idx];
                let sh = shelf[idx];

                let deep_ocean = hex(0x0f3b74);
                let mid_ocean = hex(0x164e94);
                let coastal = hex(0x216db4);
                let sea = mix(mix(deep_ocean, mid_ocean, n * 0.55), coastal, smoothstep(0.08, 0.55, sh));

                // Real global desert belts: Sahara/Arabia, Central Asia/Gobi, Outback, SW North America, Atacama/Namib
                let sahara = smoothstep(11.0, 18.0, lat) * (1.0 - smoothstep(29.0, 36.0, lat))
                    * smoothstep(-18.0, -10.0, lon) * (1.0 - smoothstep(52.0, 62.0, lon));
                let central_asia = smoothstep(33.0, 40.0, lat) * (1.0 - smoothstep(46.0, 52.0, lat))
                    * smoothstep(52.0, 60.0, lon) * (1.0 - smoothstep(104.0, 114.0, lon));
                let outback = smoothstep(-31.0, -26.0, lat) * (1.0 - smoothstep(-20.0, -15.0, lat))
                    * smoothstep(116.0, 122.0, lon) * (1.0 - smoothstep(140.0, 145.0, lon));
                let sw_na = smoothstep(22.0, 28.0, lat) * (1.0 - smoothstep(37.0, 43.0, lat))
                    * smoothstep(-119.0, -113.0, lon) * (1.0 - smoothstep(-103.0, -98.0, lon));
                let arid = (sahara + central_asia * 0.85 + outback * 0.90 + sw_na * 0.78).clamp(0.0, 1.0);

                let rainforest = hex(0x255a2c);
                let temperate = hex(0x3b6d39);
                let steppe = hex(0x6d7946);
                let desert = hex(0xc7aa74);
                let ice = hex(0xedf4fb);

                let veg = mix(rainforest, mix(temperate, steppe, smoothstep(0.45, 0.78, n)), smoothstep(8.0, 32.0, lat.abs()));
                let mut terrain = mix(veg, desert, arid * (0.78 + 0.22 * n));
                let polar_ice = smoothstep(66.0, 74.0, lat.abs() + (n - 0.5) * 8.0)
                    .max(if lat < -64.0 { 1.0 } else { 0.0 })
                    .max(if point_in_poly(lon, lat, GREENLAND) { 0.92 } else { 0.0 });
                terrain = mix(terrain, ice, polar_ice);

                // Also place Arctic sea ice pack near pole.
                let arctic_sea = smoothstep(78.0, 84.0, lat + (n - 0.5) * 6.0);
                let sea_final = mix(sea, ice, arctic_sea * 0.88);
                let land_blend = (is_land * 0.75 + smoothstep(0.35, 0.75, sh) * 0.25).clamp(0.0, 1.0);
                let rgb = mix(sea_final, terrain, land_blend);
                out[idx] = [rgb[0], rgb[1], rgb[2], land_blend];
            }
        }
        out
    })
}

#[inline(always)]
fn sample_earth_tex(bx: f32, by: f32, bz: f32) -> (Rgb, f32) {
    let tex = earth_texture();
    let lon = by.atan2(bx); // -PI..+PI
    let lat = bz.clamp(-1.0, 1.0).asin(); // -PI/2..+PI/2
    let u = (lon * (1.0 / TAU) + 0.5) * EARTH_TEX_W as f32 - 0.5;
    let v = (0.5 - lat * (1.0 / std::f32::consts::PI)) * EARTH_TEX_H as f32 - 0.5;
    let x0 = (u.floor() as i32).rem_euclid(EARTH_TEX_W as i32) as usize;
    let x1 = (x0 + 1) % EARTH_TEX_W;
    let y0 = (v.floor() as i32).clamp(0, EARTH_TEX_H as i32 - 1) as usize;
    let y1 = (y0 + 1).min(EARTH_TEX_H - 1);
    let tx = u - u.floor();
    let ty = (v - v.floor()).clamp(0.0, 1.0);

    let p00 = tex[y0 * EARTH_TEX_W + x0];
    let p10 = tex[y0 * EARTH_TEX_W + x1];
    let p01 = tex[y1 * EARTH_TEX_W + x0];
    let p11 = tex[y1 * EARTH_TEX_W + x1];

    let lerp4 = |k: usize| {
        let top = p00[k] + (p10[k] - p00[k]) * tx;
        let bot = p01[k] + (p11[k] - p01[k]) * tx;
        top + (bot - top) * ty
    };
    ([lerp4(0), lerp4(1), lerp4(2)], lerp4(3))
}

const JUPITER_LUT_N: usize = 256;

/// Hubble-matched Jupiter zonal band profile indexed smoothly by latitude `bz`.
fn jupiter_lat_lut() -> &'static [Rgb] {
    static LUT: OnceLock<Vec<Rgb>> = OnceLock::new();
    LUT.get_or_init(|| {
        let butter_ez = hex(0xf5cf8e);
        let cream_ez = hex(0xf6e6c9);
        let neb_salmon = hex(0xb85e42);
        let neb_dark = hex(0x9a4932);
        let cool_white = hex(0xf2efe9);
        let seb_rose = hex(0xd1ab92);
        let seb_pale = hex(0xe8d9c8);
        let stb_taupe = hex(0xb6a492);
        let ntb_taupe = hex(0xb58d70);
        let polar_hood = hex(0x7c7268);

        let band = |lat: f32| -> Rgb {
            let a = lat.abs();
            if a < 7.0 {
                // Warm creamy-butter-gold Equatorial Zone
                let edge = smoothstep(4.5, 7.0, a);
                mix(butter_ez, cream_ez, edge * 0.65)
            } else if (7.0..17.0).contains(&lat) {
                // Prominent warm salmon-sienna North Equatorial Belt
                let env = smoothstep(6.6, 8.5, lat) * (1.0 - smoothstep(15.2, 17.2, lat));
                let core = smoothstep(9.0, 12.0, lat) * (1.0 - smoothstep(13.0, 15.5, lat));
                let neb_col = mix(neb_salmon, neb_dark, core * 0.45);
                mix(cream_ez, neb_col, env)
            } else if (-17.5..=-7.0).contains(&lat) {
                // Paler dusty rose-taupe South Equatorial Belt with creamy central rift
                let env = smoothstep(-6.6, -8.4, lat) * (1.0 - smoothstep(-15.5, -17.8, lat));
                let rift = smoothstep(-10.0, -11.5, lat) * (1.0 - smoothstep(-12.5, -14.0, lat));
                let seb_col = mix(seb_rose, seb_pale, rift * 0.72);
                mix(cream_ez, seb_col, env)
            } else if (-28.5..-17.5).contains(&lat) {
                // Bright luminous alabaster-white South Tropical Zone (frames the Great Red Spot!)
                mix(seb_pale, cool_white, smoothstep(-17.5, -20.5, lat))
            } else if (17.0..25.5).contains(&lat) {
                // Crisp creamy-white North Tropical Zone
                mix(cream_ez, cool_white, 0.55)
            } else if (25.5..33.0).contains(&lat) {
                // North Temperate Belt
                let env = smoothstep(25.0, 27.2, lat) * (1.0 - smoothstep(31.2, 33.4, lat));
                mix(cool_white, ntb_taupe, env)
            } else if (-36.0..=-28.5).contains(&lat) {
                // South Temperate Belt
                let env = smoothstep(-28.0, -30.2, lat) * (1.0 - smoothstep(-34.2, -36.5, lat));
                mix(cool_white, stb_taupe, env)
            } else if a < 58.0 {
                // Fine alternating high-temperate taupe & cream ribbons
                let rib = ((a - 36.0) * 0.75).sin() * 0.5 + 0.5;
                mix(stb_taupe, seb_pale, rib * 0.68)
            } else {
                // Muted slate-taupe polar hoods
                mix(stb_taupe, polar_hood, smoothstep(56.0, 74.0, a))
            }
        };

        (0..JUPITER_LUT_N)
            .map(|i| {
                let bz = ((i as f32 / (JUPITER_LUT_N - 1) as f32) * 2.0 - 1.0).clamp(-1.0, 1.0);
                band(bz.asin().to_degrees())
            })
            .collect()
    })
}

#[inline(always)]
fn sample_jupiter_band(bz_warped: f32) -> Rgb {
    let lut = jupiter_lat_lut();
    let f = ((bz_warped.clamp(-1.0, 1.0) * 0.5 + 0.5) * (JUPITER_LUT_N - 1) as f32).clamp(0.0, (JUPITER_LUT_N - 1) as f32);
    let i0 = (f as usize).min(JUPITER_LUT_N - 2);
    mix(lut[i0], lut[i0 + 1], f - i0 as f32)
}

#[inline(always)]
fn eval_sun_color(dx: f32, dy: f32, dz: f32, u: Vec3, v: Vec3, n: Vec3, plasma_t: f32) -> Rgb {
    let bx = dx * u[0] + dy * u[1] + dz * u[2];
    let by = dx * v[0] + dy * v[1] + dz * v[2];
    let bz = dx * n[0] + dy * n[1] + dz * n[2];

    let mu = dz.clamp(0.0, 1.0);
    let mu_s = mu.sqrt();
    let limb = mu_s * (0.86 + 0.14 * mu);

    if let Some(tex) = solar_textures() {
        let (sun_rgb, _) = tex.sun.sample_dir(bx, by, bz);
        let shimmer = 0.94 + 0.06 * (bx * 14.0 + plasma_t * 1.4).sin() * (bz * 13.0 - plasma_t * 1.1).cos();
        let center_boost = mu * mu * mu;
        let warm_core = mix(sun_rgb, hex(0xfffce8), center_boost * 0.42);
        let limb_tinted = mix(hex(0xe84808), warm_core, limb);
        return [
            (limb_tinted[0] * shimmer).min(255.0),
            (limb_tinted[1] * shimmer).min(255.0),
            (limb_tinted[2] * shimmer).min(255.0),
        ];
    }

    let cell1 = (bx * 18.0 + (by * 15.0 + plasma_t * 1.4).sin()).sin()
        * (bz * 17.5 - (bx * 14.5 - plasma_t * 1.1).cos()).cos();
    let cell2 = ((bx * 31.0 - bz * 26.0 + plasma_t * 1.9).sin()
        + (by * 29.0 + bx * 24.0 - plasma_t * 1.6).cos())
        * 0.5;
    let gran = (0.52 + 0.30 * cell1 + 0.18 * cell2).clamp(0.0, 1.0);

    let core_white = hex(0xfffde8);
    let solar_gold = hex(0xffd24a);
    let molten_orange = hex(0xff7414);
    let deep_rim = hex(0xe03b06);

    let base = if limb > 0.55 {
        mix(solar_gold, core_white, (limb - 0.55) / 0.45)
    } else if limb > 0.22 {
        mix(molten_orange, solar_gold, (limb - 0.22) / 0.33)
    } else {
        mix(deep_rim, molten_orange, limb / 0.22)
    };
    let flare_boost = 0.90 + 0.18 * gran;
    [
        (base[0] * flare_boost).min(255.0),
        (base[1] * (0.88 + 0.20 * gran)).min(255.0),
        (base[2] * (0.84 + 0.22 * gran)).min(255.0),
    ]
}

#[inline(always)]
fn eval_heart_mask(bx: f32, by: f32, bz: f32) -> f32 {
    // Tombaugh Regio centered near (+14 deg lat, 0 deg lon) on Pluto's rotating sphere.
    let dot_center = bx * 0.970 + bz * 0.242;
    if dot_center <= 0.42 {
        return 0.0;
    }
    let u = by / 0.31;
    let v = (-0.242 * bx + 0.970 * bz) / 0.31 + 0.10;
    let lobe = u.abs().sqrt() * 0.65;
    let f2 = (u * 1.12) * (u * 1.12) + (v * 1.18 - lobe) * (v * 1.18 - lobe);
    smoothstep(1.02, 0.52, f2)
}

#[inline(always)]
fn eval_grs_mask(bx: f32, by: f32, bz: f32) -> (f32, f32, f32, f32) {
    // Iconic Hubble Great Red Spot nestled at lat = -0.32 rad (-18.3 deg), lon = 0 deg.
    let dot_center = bx * 0.949 - bz * 0.315;
    if dot_center <= 0.45 {
        return (0.0, 0.0, 0.0, 0.0);
    }
    let du = by / 0.40;
    let dv = (bx * 0.315 + bz * 0.949) / 0.215;
    let q2 = du * du + dv * dv;
    if q2 >= 1.95 {
        return (0.0, 0.0, 0.0, 0.0);
    }
    let q = q2.sqrt();
    let collar = smoothstep(1.38, 0.96, q) * (1.0 - smoothstep(0.96, 0.78, q));
    let vortex = smoothstep(0.96, 0.64, q);
    let ring = smoothstep(0.84, 0.60, q) * (1.0 - smoothstep(0.60, 0.34, q));
    let swirl = 0.5 + 0.5 * (du * 6.0 - dv * 7.0 + q * 10.0).sin();
    (vortex, collar, ring, swirl)
}

#[allow(clippy::too_many_arguments)]
#[inline(always)]
fn shade_planet_pixel(
    kind: PlanetKind,
    dx: f32,
    dy: f32,
    dz: f32,
    l_cam: Vec3,
    half_cam: Vec3,
    u_cam: Vec3,
    v_cam: Vec3,
    n_cam: Vec3,
    cu_cam: Vec3,
    cv_cam: Vec3,
    atmo_col: Rgb,
    atmo_strength: f32,
    ring_shadow: f32,
    theme: &SpaceTheme,
) -> Rgb {
    let bx = dx * u_cam[0] + dy * u_cam[1] + dz * u_cam[2];
    let by = dx * v_cam[0] + dy * v_cam[1] + dz * v_cam[2];
    let bz = dx * n_cam[0] + dy * n_cam[1] + dz * n_cam[2];

    let ndotl = dx * l_cam[0] + dy * l_cam[1] + dz * l_cam[2];
    let mut night_glow = [0.0f32; 3];
    let mut spec_boost = 0.0f32;

    let albedo = if let Some(tex) = solar_textures() {
        match kind {
            PlanetKind::Mercury => tex.mercury.sample_dir(bx, by, bz).0,
            PlanetKind::Venus => tex.venus.sample_dir(bx, by, bz).0,
            PlanetKind::Earth => {
                let (earth_rgb, ocean_tag) = tex.earth.sample_dir(bx, by, bz);
                let cbx = dx * cu_cam[0] + dy * cu_cam[1] + dz * cu_cam[2];
                let cby = dx * cv_cam[0] + dy * cv_cam[1] + dz * cv_cam[2];
                let (_, cloud_lum) = tex.earth_clouds.sample_dir(cbx, cby, bz);
                let cloud = ((cloud_lum - 0.10) * 1.15).clamp(0.0, 0.88);
                if ocean_tag > 0.45 && cloud < 0.65 {
                    let hdot = (dx * half_cam[0] + dy * half_cam[1] + dz * half_cam[2]).max(0.0);
                    let h4 = hdot * hdot * hdot * hdot;
                    spec_boost = h4 * h4 * 0.28 * smoothstep(0.0, 0.25, ndotl);
                }
                if ndotl < 0.06 && ocean_tag < 0.45 && bz.abs() < 0.68 && cloud < 0.55 {
                    let c1 = (bx * 27.0 + by * 19.0).sin() * (bz * 23.0 - bx * 17.0).cos();
                    let c2 = (by * 41.0 - bz * 37.0).sin() * (bx * 33.0 + bz * 29.0).cos();
                    let city = smoothstep(0.60, 0.90, c1 * c2 * 1.7) * smoothstep(0.06, -0.18, ndotl);
                    night_glow = palette::scale(hex(0xffbe52), city * 0.60);
                }
                mix(earth_rgb, hex(0xf6f9fd), cloud * 0.80)
            }
            PlanetKind::Mars => tex.mars.sample_dir(bx, by, bz).0,
            PlanetKind::Jupiter => tex.jupiter.sample_dir(bx, by, bz).0,
            PlanetKind::Saturn => tex.saturn.sample_dir(bx, by, bz).0,
            PlanetKind::Uranus => tex.uranus.sample_dir(bx, by, bz).0,
            PlanetKind::Neptune => tex.neptune.sample_dir(bx, by, bz).0,
            PlanetKind::Pluto => tex.pluto.sample_dir(bx, by, bz).0,
            PlanetKind::Moon(style) => {
                let (m_rgb, _) = tex.moon.sample_dir(bx, by, bz);
                match style {
                    MoonStyle::Luna => m_rgb,
                    MoonStyle::Io => mix(m_rgb, hex(0xf2cb58), 0.72),
                    MoonStyle::Europa => mix(m_rgb, hex(0xf0ece2), 0.55),
                    MoonStyle::Ganymede => mix(m_rgb, hex(0xb6afa3), 0.42),
                    MoonStyle::Titan => mix(m_rgb, hex(0xe3a858), 0.75),
                    MoonStyle::Charon => mix(m_rgb, hex(0xb0b5bf), 0.35),
                }
            }
        }
    } else {
        match kind {
        PlanetKind::Mercury => {
            let terrain = sph_fbm(bx * 1.9, by * 1.9, bz * 1.9);
            let cr = (bx * 11.5 + (by * 9.0).sin()).sin() * (bz * 10.5 + (bx * 8.0).cos()).cos();
            let mare = mix(hex(0x706c68), hex(0xaea9a3), terrain);
            if cr > 0.56 {
                mix(mare, hex(0xcac6c0), (cr - 0.56) * 1.6)
            } else if cr < -0.52 {
                mix(mare, hex(0x5b5854), (-cr - 0.52) * 1.4)
            } else {
                mare
            }
        }
        PlanetKind::Venus => {
            let swirl = (bx * 3.0 + (bz * bz) * 3.4 + (by * 2.5).sin()).sin() * 0.5 + 0.5;
            let bands = (bz * 5.2 + (bx * 2.4 - by * 2.1).cos() * 0.55).sin() * 0.5 + 0.5;
            let c1 = mix(hex(0xd6b87a), hex(0xe8d5a7), swirl);
            mix(c1, hex(0xf2e5c2), bands * 0.65)
        }
        PlanetKind::Earth => {
            let (tex_rgb, land_alpha) = sample_earth_tex(bx, by, bz);
            if land_alpha < 0.45 {
                let hdot = (dx * half_cam[0] + dy * half_cam[1] + dz * half_cam[2]).max(0.0);
                let h4 = hdot * hdot * hdot * hdot;
                spec_boost = h4 * h4 * 0.30 * smoothstep(0.0, 0.25, ndotl);
            }

            // Translucent wispy swirling weather clouds (drifting faster than Earth's crust!).
            let cbx = dx * cu_cam[0] + dy * cu_cam[1] + dz * cu_cam[2];
            let cby = dx * cv_cam[0] + dy * cv_cam[1] + dz * cv_cam[2];
            let cn = sph_fbm(cbx * 2.2 - 0.6, cby * 2.2 + 0.5, bz * 2.5)
                + (cbx * 5.2 + bz * 7.0 + cby * 3.4).sin() * 0.105;
            let cloud = smoothstep(0.57, 0.80, cn);

            if ndotl < 0.06 && land_alpha >= 0.52 && bz.abs() < 0.68 && cloud < 0.62 {
                let c1 = (bx * 27.0 + by * 19.0).sin() * (bz * 23.0 - bx * 17.0).cos();
                let c2 = (by * 41.0 - bz * 37.0).sin() * (bx * 33.0 + bz * 29.0).cos();
                let city = smoothstep(0.60, 0.90, c1 * c2 * 1.7) * smoothstep(0.06, -0.18, ndotl);
                night_glow = palette::scale(hex(0xffbe52), city * 0.62);
            }
            mix(tex_rgb, hex(0xf6f9fd), cloud * 0.70)
        }
        PlanetKind::Mars => {
            let mare = sph_fbm(bx * 1.7 - 0.45, by * 1.7 + 0.30, bz * 1.6);
            let dust = mix(hex(0xc25b32), hex(0xdb7b48), smoothstep(0.45, 0.78, mare));
            let basalt = if mare < 0.44 && bz.abs() < 0.68 {
                mix(hex(0x884229), dust, smoothstep(0.28, 0.44, mare))
            } else {
                dust
            };
            let polar = smoothstep(0.83, 0.90, bz.abs() + 0.05 * (bx * 5.0 + by * 4.0).sin());
            mix(basalt, hex(0xf2f4f9), polar)
        }
        PlanetKind::Jupiter => {
            let eddy = 0.024 * (bx * 8.0 + bz * 16.0).sin() * (by * 6.5).cos()
                + 0.012 * (bx * 16.0 - by * 13.0 + bz * 9.0).sin();
            let mut band = sample_jupiter_band(bz + eddy);
            // Subtle bluish-slate equatorial festoon chevrons hugging the lower edge of the NEB + white oval storms
            let festoon = smoothstep(0.76, 0.96, (bx * 9.0 + by * 10.0 + bz * 22.0).sin())
                * (1.0 - smoothstep(0.01, 0.07, (bz - 0.095).abs()));
            band = mix(band, hex(0xa2aebc), festoon * 0.28);

            let oval1 = smoothstep(0.968, 0.990, bx * 0.80 - by * 0.28 - bz * 0.53);
            let oval2 = smoothstep(0.972, 0.992, bx * 0.72 + by * 0.44 - bz * 0.54);
            band = mix(band, hex(0xf6f3ee), (oval1 + oval2).min(1.0) * 0.90);

            let (vortex, collar, ring, swirl) = eval_grs_mask(bx, by, bz);
            band = mix(band, hex(0xf7f4ef), collar * 0.92);
            let grs_core = mix(hex(0xd84e1a), hex(0xea6f24), swirl * 0.62);
            let grs = mix(grs_core, hex(0xf4943e), ring * 0.65);
            mix(band, grs, vortex * 0.98)
        }
        PlanetKind::Saturn => {
            let lat = bz + 0.012 * (bx * 4.5 + bz * 8.5).sin();
            let b1 = (lat * 12.0).sin() * 0.5 + 0.5;
            let b2 = (lat * 21.0 + 1.1).cos() * 0.5 + 0.5;
            let band = mix(hex(0xcbb077), hex(0xe7d6a5), b1 * 0.70 + b2 * 0.30);
            let polar = smoothstep(0.77, 0.93, bz.abs());
            mix(band, hex(0x9a947e), polar * 0.58)
        }
        PlanetKind::Uranus => {
            let lat_band = (bz * 6.5).cos() * 0.5 + 0.5;
            let polar_cap = smoothstep(0.68, 0.92, bz.abs());
            let base = mix(hex(0x6ecad4), hex(0x92dfe6), lat_band * 0.58);
            mix(base, hex(0xbaf0f4), polar_cap * 0.50)
        }
        PlanetKind::Neptune => {
            let bands = (bz * 9.5 + 0.22 * (bx * 4.0).sin()).sin() * 0.5 + 0.5;
            let storm = (bx * 4.5 + bz * 14.0).sin() * (by * 5.2 - bz * 7.5).cos();
            let streaks = smoothstep(0.66, 0.93, storm) * (1.0 - smoothstep(0.72, 0.95, bz.abs()));
            let dark_spot = smoothstep(0.78, 0.94, bx * 0.94 - bz * 0.34) * smoothstep(0.28, 0.0, by.abs());
            let mut base = mix(hex(0x224ec2), hex(0x366ee8), bands * 0.72);
            base = mix(base, hex(0x16348c), dark_spot * 0.48);
            mix(base, hex(0xd4eaff), streaks * 0.75)
        }
        PlanetKind::Pluto => {
            let patch = sph_fbm(bx * 2.1 + 0.4, by * 2.1 - 0.3, bz * 2.1);
            let cthulhu = smoothstep(0.54, 0.24, patch) * (1.0 - smoothstep(0.18, 0.48, bz.abs()));
            let frost = mix(hex(0xa8917d), hex(0xd1bc9e), smoothstep(0.45, 0.80, patch));
            let terrain = mix(frost, hex(0x754d3e), cthulhu * 0.78);
            let heart = eval_heart_mask(bx, by, bz);
            mix(terrain, hex(0xf3ebe1), heart * 0.92)
        }
        PlanetKind::Moon(style) => {
            let n = sph_fbm(bx * 2.4, by * 2.4, bz * 2.4);
            match style {
                MoonStyle::Luna => mix(hex(0x90949c), hex(0xd6d9df), n),
                MoonStyle::Io => mix(hex(0xc9923a), hex(0xf0da78), n),
                MoonStyle::Europa => mix(hex(0xbcb5aa), hex(0xeeeae2), n),
                MoonStyle::Ganymede => mix(hex(0x827c74), hex(0xc2bbb0), n),
                MoonStyle::Titan => mix(hex(0xc98c44), hex(0xebb972), n),
                MoonStyle::Charon => mix(hex(0x7f848d), hex(0xbac0ca), n),
            }
        }
    }
    };

    // 3D Sun-facing Lambertian illumination + natural deep-space earthshine/starlight nightside floor!
    let wrap = if atmo_strength > 0.05 { 0.11 } else { 0.04 };
    let raw_diff = ((ndotl + wrap) / (1.0 + wrap)).clamp(0.0, 1.0);
    let diff = raw_diff * (1.12 - 0.12 * raw_diff) * ring_shadow;
    let ambient_floor = if atmo_strength > 0.05 { 0.165 } else { 0.145 };
    let amb_col = if theme.ambient_mix > 0.0 {
        mix(hex(0x162140), theme.ambient_tint, theme.ambient_mix)
    } else {
        hex(0x162140)
    };
    let twilight = smoothstep(-0.14, 0.04, ndotl) * (1.0 - smoothstep(0.04, 0.24, ndotl)) * atmo_strength;
    let t_rim = (1.0 - dz.clamp(0.0, 1.0)).max(0.0);
    let limb = t_rim * t_rim * t_rim.sqrt() * smoothstep(-0.22, 0.35, ndotl) * atmo_strength;

    let mut out = [
        albedo[0] * (diff + ambient_floor * (0.45 + 0.55 * amb_col[0] * (1.0 / 64.0)))
            + night_glow[0]
            + 255.0 * spec_boost,
        albedo[1] * (diff + ambient_floor * (0.45 + 0.55 * amb_col[1] * (1.0 / 64.0)))
            + night_glow[1]
            + 255.0 * spec_boost,
        albedo[2] * (diff + ambient_floor * (0.45 + 0.55 * amb_col[2] * (1.0 / 64.0)))
            + night_glow[2]
            + 255.0 * spec_boost,
    ];
    if twilight > 0.005 {
        let tw_col = mix(atmo_col, hex(0xff8e4a), 0.35);
        out = mix(out, tw_col, (twilight * 0.22).min(0.35));
    }
    if limb > 0.004 {
        out = screen(out, palette::scale(atmo_col, limb * 0.72));
    }
    out.map(|c| c.clamp(0.0, 255.0))
}

#[inline(always)]
fn saturn_ring_sample(r: f32, px_w: f32, is_saturn: bool) -> (Rgb, f32) {
    if !is_saturn {
        let cov = smoothstep(1.48 - px_w, 1.48 + px_w, r) * (1.0 - smoothstep(1.72 - px_w, 1.72 + px_w, r));
        return (hex(0xa8eaf5), cov * 0.36);
    }
    let outer_edge = 1.0 - smoothstep(2.26 - px_w, 2.26 + px_w, r);
    let inner_edge = smoothstep(1.26 - px_w, 1.26 + px_w, r);
    let edge = inner_edge * outer_edge;
    if edge <= 0.002 {
        return ([0.0; 3], 0.0);
    }
    if let Some(tex) = solar_textures() {
        let strip = &tex.saturn_ring;
        let u = ((r - 1.26) / (2.30 - 1.26)).clamp(0.0, 0.942);
        let f = u * (strip.len() - 1) as f32;
        let i0 = (f as usize).min(strip.len() - 2);
        let t = f - i0 as f32;
        let p0 = strip[i0];
        let p1 = strip[i0 + 1];
        let col = [
            p0[0] + (p1[0] - p0[0]) * t,
            p0[1] + (p1[1] - p0[1]) * t,
            p0[2] + (p1[2] - p0[2]) * t,
        ];
        let a = (p0[3] + (p1[3] - p0[3]) * t) * edge;
        return (col, a.clamp(0.0, 0.96));
    }
    let ringlets = 0.90 + 0.10 * (r * 78.0).sin();
    // C-ring (1.28..1.50), B-ring (1.50..1.89), Cassini Division (1.89..1.98), A-ring (1.98..2.24)
    let (col, base_a) = if r < 1.50 {
        (hex(0xb99d74), 0.24)
    } else if r < 1.89 {
        (mix(hex(0xe2cba0), hex(0xf7ebd2), ((r - 1.50) / 0.39).clamp(0.0, 1.0)), 0.86)
    } else if r < 1.98 {
        let cd = smoothstep(1.89 - px_w, 1.89 + px_w, r) * (1.0 - smoothstep(1.98 - px_w, 1.98 + px_w, r));
        (hex(0x9b8668), 0.82 * (1.0 - cd * 0.92))
    } else {
        let encke = smoothstep(2.145 - px_w, 2.145 + px_w, r) * (1.0 - smoothstep(2.17 - px_w, 2.17 + px_w, r));
        (hex(0xd8ccb4), 0.62 * (1.0 - encke * 0.55))
    };
    (col, (base_a * ringlets * edge).clamp(0.0, 0.95))
}

#[inline(always)]
fn saturn_ring_shadow_opacity(r: f32) -> f32 {
    if !(1.28..=2.24).contains(&r) {
        return 0.0;
    }
    if r < 1.50 {
        0.18
    } else if r < 1.89 {
        0.60
    } else if r < 1.98 {
        0.06
    } else {
        0.42
    }
}

// ---------------------------------------------------------------------------
// Tile-Binned Scene Primitives
// ---------------------------------------------------------------------------

#[derive(Clone)]
enum SolarPrim {
    StarDot {
        cx: f32,
        cy: f32,
        r: f32,
        core_col: Rgb,
        halo_col: Rgb,
        alpha: f32,
        flare: f32,
    },
    OrbitSeg {
        ax: f32,
        ay: f32,
        bx: f32,
        by: f32,
        hw: f32,
        c0: Rgb,
        c1: Rgb,
        a0: f32,
        a1: f32,
    },
    Asteroid {
        cx: f32,
        cy: f32,
        r: f32,
        lit_col: Rgb,
        dark_col: Rgb,
        lx: f32,
        ly: f32,
        seed: f32,
    },
    Sun {
        cx: f32,
        cy: f32,
        r_px: f32,
        u_cam: Vec3,
        v_cam: Vec3,
        n_cam: Vec3,
        corona_col: Rgb,
        plasma_t: f32,
    },
    Planet {
        kind: PlanetKind,
        cx: f32,
        cy: f32,
        r_px: f32,
        l_cam: Vec3,
        half_cam: Vec3,
        u_cam: Vec3,
        v_cam: Vec3,
        n_cam: Vec3,
        cu_cam: Vec3,
        cv_cam: Vec3,
        atmo_col: Rgb,
        atmo_strength: f32,
        ring: Option<RingSpec>,
    },
}

impl SolarPrim {
    fn is_orbit(&self) -> bool {
        matches!(self, SolarPrim::OrbitSeg { .. })
    }

    fn aabb(&self, w: u32, h: u32) -> Option<DirtyRect> {
        let (x0, y0, x1, y1) = match *self {
            SolarPrim::StarDot { cx, cy, r, flare, .. } => {
                let e = (r * 2.4).max(flare) + 1.5;
                (cx - e, cy - e, cx + e, cy + e)
            }
            SolarPrim::OrbitSeg { ax, ay, bx, by, hw, .. } => {
                let pad = hw + 1.8;
                (ax.min(bx) - pad, ay.min(by) - pad, ax.max(bx) + pad, ay.max(by) + pad)
            }
            SolarPrim::Asteroid { cx, cy, r, .. } => {
                let e = r + 1.5;
                (cx - e, cy - e, cx + e, cy + e)
            }
            SolarPrim::Sun { cx, cy, r_px, .. } => {
                let e = r_px * 2.65 + 2.0;
                (cx - e, cy - e, cx + e, cy + e)
            }
            SolarPrim::Planet { cx, cy, r_px, ring, atmo_strength, .. } => {
                let mult = match ring {
                    Some(rg) => rg.outer + 0.08,
                    None if atmo_strength > 0.05 => 1.22,
                    None => 1.04,
                };
                let e = r_px * mult + 2.0;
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
        let circle_touches = |cx: f32, cy: f32, reach: f32| {
            let nx = cx.clamp(tx0 as f32, tx1 as f32);
            let ny = cy.clamp(ty0 as f32, ty1 as f32);
            let dx = cx - nx;
            let dy = cy - ny;
            dx * dx + dy * dy <= reach * reach
        };
        match *self {
            SolarPrim::OrbitSeg { ax, ay, bx, by, hw, .. } => {
                let pad = hw + 1.8;
                let cx = 0.5 * (tx0 + tx1) as f32;
                let cy = 0.5 * (ty0 + ty1) as f32;
                let hx = 0.5 * (tx1 - tx0) as f32 + pad;
                let hy = 0.5 * (ty1 - ty0) as f32 + pad;
                let (dx, dy) = (bx - ax, by - ay);
                let len2 = (dx * dx + dy * dy).max(1e-6);
                let t = (((cx - ax) * dx + (cy - ay) * dy) / len2).clamp(0.0, 1.0);
                (cx - (ax + dx * t)).abs() <= hx && (cy - (ay + dy * t)).abs() <= hy
            }
            SolarPrim::Sun { cx, cy, r_px, .. } => circle_touches(cx, cy, r_px * 2.65 + 2.0),
            SolarPrim::Planet { cx, cy, r_px, ring, atmo_strength, .. } => {
                let mult = match ring {
                    Some(rg) => rg.outer + 0.08,
                    None if atmo_strength > 0.05 => 1.22,
                    None => 1.04,
                };
                circle_touches(cx, cy, r_px * mult + 2.0)
            }
            _ => true,
        }
    }

    fn draw(&self, chunk: &mut [u8], stride: usize, y_base: i32, tile: DirtyRect, theme: &SpaceTheme) {
        match *self {
            SolarPrim::StarDot { cx, cy, r, core_col, halo_col, alpha, flare } => {
                let reach = (r * 2.4).max(flare) + 1.2;
                let reach2 = reach * reach;
                let inv_r2 = 1.0 / (r * r).max(0.04);
                let spike = (r * 0.34).max(0.35);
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
                        let d2 = dx * dx + dy2;
                        let k_core = exp_neg(d2 * inv_r2);
                        let mut k_halo = exp_neg(d2 * inv_r2 * 0.25) * 0.38;
                        if flare > 0.0 {
                            let arm = |along: f32, across: f32| {
                                let k = (1.0 - along.abs() / flare).max(0.0);
                                let q = across / (spike * (0.5 + 0.5 * k));
                                k * k * k * exp_neg(q * q)
                            };
                            k_halo += 0.55 * (arm(dx, dy) + arm(dy, dx));
                        }
                        let c_add = [
                            (core_col[0] * k_core + halo_col[0] * k_halo) * alpha,
                            (core_col[1] * k_core + halo_col[1] * k_halo) * alpha,
                            (core_col[2] * k_core + halo_col[2] * k_halo) * alpha,
                        ];
                        if c_add[0] + c_add[1] + c_add[2] > 1.2 {
                            let p = px_at(chunk, stride, y_base, x, y);
                            store_px(p, screen(load_px(p), c_add), x, y);
                        }
                    }
                }
            }
            SolarPrim::OrbitSeg { ax, ay, bx, by, hw, c0, c1, a0, a1 } => {
                let (dx, dy) = (bx - ax, by - ay);
                let len2 = (dx * dx + dy * dy).max(1e-6);
                let reach = hw + 1.5;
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
                        let cov = (hw + 0.5 - d2.sqrt()).clamp(0.0, 1.0);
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
            SolarPrim::Asteroid { cx, cy, r, lit_col, dark_col, lx, ly, seed } => {
                let reach = r + 1.4;
                let inv_r = 1.0 / r.max(0.5);
                let ya = tile.y0.max((cy - reach).floor() as i32);
                let yb = tile.y1.min((cy + reach).ceil() as i32 + 1);
                let xa = tile.x0.max((cx - reach).floor() as i32);
                let xb = tile.x1.min((cx + reach).ceil() as i32 + 1);
                for y in ya..yb {
                    let dy = (y as f32 + 0.5 - cy) * inv_r;
                    for x in xa..xb {
                        let dx = (x as f32 + 0.5 - cx) * inv_r;
                        let d2 = dx * dx + dy * dy;
                        if d2 > 1.45 {
                            continue;
                        }
                        let c2 = dx * dx - dy * dy;
                        let s2 = 2.0 * dx * dy;
                        let irr = 1.0 + 0.14 * (c2 * seed.cos() + s2 * seed.sin()) + 0.08 * (dx * 1.4 - dy * 1.2);
                        let d = d2.sqrt();
                        let cov = ((irr - d) * r + 0.5).clamp(0.0, 1.0);
                        if cov <= 0.004 {
                            continue;
                        }
                        let nd = (dx * lx + dy * ly + (1.0 - (d / irr).min(1.0)) * 0.45).clamp(0.0, 1.0);
                        let col = mix(dark_col, lit_col, 0.20 + 0.80 * nd);
                        let p = px_at(chunk, stride, y_base, x, y);
                        store_px(p, mix(load_px(p), col, cov), x, y);
                    }
                }
            }
            SolarPrim::Sun { cx, cy, r_px, u_cam, v_cam, n_cam, corona_col, plasma_t } => {
                let reach = r_px * 2.65 + 1.5;
                let reach2 = reach * reach;
                let inv_r = 1.0 / r_px.max(1.0);
                let (st3, ct3) = (plasma_t * 0.32).sin_cos();
                let (st5, ct5) = (plasma_t * 0.48).sin_cos();
                let ya = tile.y0.max((cy - reach).floor() as i32);
                let yb = tile.y1.min((cy + reach).ceil() as i32 + 1);
                for y in ya..yb {
                    let dy_px = y as f32 + 0.5 - cy;
                    let dy2 = dy_px * dy_px;
                    if dy2 > reach2 {
                        continue;
                    }
                    let span = (reach2 - dy2).sqrt();
                    let xa = tile.x0.max((cx - span).floor() as i32);
                    let xb = tile.x1.min((cx + span).ceil() as i32 + 1);
                    let dy = dy_px * inv_r;
                    for x in xa..xb {
                        let dx = (x as f32 + 0.5 - cx) * inv_r;
                        let d2 = dx * dx + dy * dy;
                        if d2 < 1.06 {
                            let d = d2.sqrt();
                            let cov = ((1.0 - d) * r_px + 0.5).clamp(0.0, 1.0);
                            let p = px_at(chunk, stride, y_base, x, y);
                            let mut col = if cov < 0.998 {
                                let mut bg = load_px(p);
                                let r2_out = (d2 - 0.96).max(0.0);
                                let inv_d2 = 1.0 / d2.max(1e-4);
                                let nx2 = dx * dx * inv_d2;
                                let ny2 = dy * dy * inv_d2;
                                let nxy = dx * dy * inv_d2;
                                let c4 = nx2 * nx2 - 6.0 * nx2 * ny2 + ny2 * ny2;
                                let s4 = 4.0 * nxy * (nx2 - ny2);
                                let ray = 1.0 + 0.12 * (c4 * ct3 + s4 * st3) + 0.08 * (s4 * ct5 - c4 * st5);
                                let inner_bloom = exp_neg(r2_out * 5.4 / ray) * 0.92;
                                let outer_bloom = exp_neg(r2_out * 1.45 / (0.88 + 0.12 * ray)) * 0.44;
                                let glow_rgb = [
                                    corona_col[0] * (inner_bloom + outer_bloom * 0.90),
                                    corona_col[1] * (inner_bloom * 0.86 + outer_bloom * 0.50),
                                    corona_col[2] * (inner_bloom * 0.48 + outer_bloom * 0.18),
                                ];
                                bg = screen(bg, glow_rgb);
                                bg
                            } else {
                                [0.0; 3]
                            };
                            if cov > 0.002 {
                                let dz = (1.0 - d2).max(0.0).sqrt();
                                let sun_rgb = eval_sun_color(dx, dy, dz, u_cam, v_cam, n_cam, plasma_t);
                                col = mix(col, sun_rgb, cov);
                            }
                            store_px(p, col, x, y);
                        } else {
                            let r2_out = d2 - 0.96;
                            let inv_d2 = 1.0 / d2;
                            let nx2 = dx * dx * inv_d2;
                            let ny2 = dy * dy * inv_d2;
                            let nxy = dx * dy * inv_d2;
                            let c4 = nx2 * nx2 - 6.0 * nx2 * ny2 + ny2 * ny2;
                            let s4 = 4.0 * nxy * (nx2 - ny2);
                            let ray = 1.0 + 0.12 * (c4 * ct3 + s4 * st3) + 0.08 * (s4 * ct5 - c4 * st5);
                            let outer_win = smoothstep(7.0, 1.5, d2);
                            let inner_bloom = if d2 < 2.5 { exp_neg(r2_out * 5.4 / ray) * 0.92 } else { 0.0 };
                            let outer_bloom = exp_neg(r2_out * 1.45 / (0.88 + 0.12 * ray)) * 0.44 * outer_win;
                            let glow_rgb = [
                                corona_col[0] * (inner_bloom + outer_bloom * 0.90),
                                corona_col[1] * (inner_bloom * 0.86 + outer_bloom * 0.50),
                                corona_col[2] * (inner_bloom * 0.48 + outer_bloom * 0.18),
                            ];
                            if glow_rgb[0] + glow_rgb[1] + glow_rgb[2] > 0.6 {
                                let p = px_at(chunk, stride, y_base, x, y);
                                store_px(p, screen(load_px(p), glow_rgb), x, y);
                            }
                        }
                    }
                }
            }
            SolarPrim::Planet {
                kind,
                cx,
                cy,
                r_px,
                l_cam,
                half_cam,
                u_cam,
                v_cam,
                n_cam,
                cu_cam,
                cv_cam,
                atmo_col,
                atmo_strength,
                ring,
            } => {
                let reach_mult = match ring {
                    Some(rg) => rg.outer + 0.08,
                    None if atmo_strength > 0.05 => 1.22,
                    None => 1.04,
                };
                let reach = r_px * reach_mult + 1.5;
                let reach2 = reach * reach;
                let inv_r = 1.0 / r_px.max(0.5);
                let ya = tile.y0.max((cy - reach).floor() as i32);
                let yb = tile.y1.min((cy + reach).ceil() as i32 + 1);
                let ring_nz_ok = ring.is_some() && n_cam[2].abs() > 0.035;
                let l_dot_n = dot3(l_cam, n_cam);

                for y in ya..yb {
                    let dy_px = y as f32 + 0.5 - cy;
                    let dy2 = dy_px * dy_px;
                    if dy2 > reach2 {
                        continue;
                    }
                    let span = (reach2 - dy2).sqrt();
                    let xa = tile.x0.max((cx - span).floor() as i32);
                    let xb = tile.x1.min((cx + span).ceil() as i32 + 1);
                    let py = dy_px * inv_r;
                    for x in xa..xb {
                        let px = (x as f32 + 0.5 - cx) * inv_r;
                        let d2 = px * px + py * py;
                        if d2 > reach_mult * reach_mult {
                            continue;
                        }
                        let (d, cov) = if d2 < 1.08 {
                            let d = d2.sqrt();
                            (d, ((1.0 - d) * r_px + 0.5).clamp(0.0, 1.0))
                        } else {
                            (0.0, 0.0)
                        };

                        let mut z_ring = 0.0f32;
                        let mut ring_rgb = [0.0f32; 3];
                        let mut ring_alpha = 0.0f32;
                        if let Some(rg) = ring {
                            if ring_nz_ok {
                                let nz = n_cam[2];
                                z_ring = -(px * n_cam[0] + py * n_cam[1]) / nz;
                                let r_ring = (d2 + z_ring * z_ring).sqrt();
                                if r_ring >= rg.inner - 0.06 && r_ring <= rg.outer + 0.06 {
                                    let dr_dx = (px - z_ring * (n_cam[0] / nz)) / r_ring.max(1e-4);
                                    let dr_dy = (py - z_ring * (n_cam[1] / nz)) / r_ring.max(1e-4);
                                    let px_w = ((dr_dx * dr_dx + dr_dy * dr_dy).sqrt() * inv_r).max(inv_r);
                                    let (rc, ra) = saturn_ring_sample(r_ring, px_w, rg.is_saturn);
                                    if ra > 0.002 {
                                        // Check planet shadow cast onto the ring away from the Sun!
                                        let proj = px * l_cam[0] + py * l_cam[1] + z_ring * l_cam[2];
                                        let shadow = if proj < 0.0 {
                                            let perp = (d2 + z_ring * z_ring - proj * proj).max(0.0).sqrt();
                                            0.24 + 0.76 * smoothstep(0.92, 1.06, perp)
                                        } else {
                                            1.0
                                        };
                                        let ring_lit = (0.58 + 0.42 * l_dot_n.abs()) * shadow;
                                        ring_rgb = palette::scale(rc, ring_lit);
                                        ring_alpha = ra;
                                    }
                                }
                            }
                        }

                        let has_atmo = atmo_strength > 0.05 && (0.81..=1.54).contains(&d2);
                        if cov <= 0.002 && ring_alpha <= 0.002 && !has_atmo {
                            continue;
                        }

                        let p = px_at(chunk, stride, y_base, x, y);
                        let need_bg = cov < 0.998 || (ring_alpha > 0.002 && z_ring < 0.0);
                        let mut col = if need_bg { load_px(p) } else { [0.0; 3] };

                        // 1. Back half of ring (behind planet)
                        if ring_alpha > 0.002 && z_ring < 0.0 {
                            col = mix(col, ring_rgb, ring_alpha);
                        }

                        // 2. Planet sphere
                        if cov > 0.002 {
                            let dz = (1.0 - d2).max(0.0).sqrt();
                            let mut ring_shadow = 1.0f32;
                            if let Some(rg) = ring {
                                if rg.is_saturn && l_dot_n.abs() > 0.04 {
                                    let n_dot_p = px * n_cam[0] + py * n_cam[1] + dz * n_cam[2];
                                    let t_hit = -n_dot_p / l_dot_n;
                                    if t_hit > 0.0 {
                                        let hx = px + t_hit * l_cam[0];
                                        let hy = py + t_hit * l_cam[1];
                                        let hz = dz + t_hit * l_cam[2];
                                        let rh = (hx * hx + hy * hy + hz * hz).sqrt();
                                        ring_shadow = 1.0 - saturn_ring_shadow_opacity(rh);
                                    }
                                }
                            }
                            let p_rgb = shade_planet_pixel(
                                kind,
                                px,
                                py,
                                dz,
                                l_cam,
                                half_cam,
                                u_cam,
                                v_cam,
                                n_cam,
                                cu_cam,
                                cv_cam,
                                atmo_col,
                                atmo_strength,
                                ring_shadow,
                                theme,
                            );
                            col = mix(col, p_rgb, cov);
                        }

                        // 3. Soft sunlit outer atmospheric halo outside the planet limb
                        if atmo_strength > 0.05 && d2 > 0.96 && d2 <= 1.54 {
                            let d_halo = if d > 0.0 { d } else { d2.sqrt() };
                            let inv_d = 1.0 / d_halo.max(1e-4);
                            let nd_limb = (px * l_cam[0] + py * l_cam[1]) * inv_d;
                            let sun_side = smoothstep(-0.25, 0.55, nd_limb);
                            let fall = exp_neg((d_halo - 1.0).max(0.0) * 16.0);
                            let halo_a = fall * sun_side * atmo_strength * 0.44;
                            if halo_a > 0.003 {
                                col = screen(col, palette::scale(atmo_col, halo_a));
                            }
                        }

                        // 4. Front half of ring (passing cleanly in front of planet)
                        if ring_alpha > 0.002 && z_ring >= 0.0 {
                            col = mix(col, ring_rgb, ring_alpha);
                        }

                        store_px(p, col, x, y);
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// SolarSystemEngine: Cached Backdrop + Parallel 64x64 Tile Renderer
// ---------------------------------------------------------------------------

pub struct SolarSystemEngine {
    key: Option<BackdropKey>,
    backdrop: Vec<u8>,
    tiles_x: usize,
    tiles_y: usize,
    prev_dyn_dirty: Vec<u8>,
    cur_dyn_dirty: Vec<u8>,
    prev_orbit_dirty: Vec<u8>,
    cur_orbit_dirty: Vec<u8>,
    prev_cam_sig: Option<(u32, u32, bool)>,
    prev_hue_step: Option<i32>,
    heads: Vec<i32>,
    nodes: Vec<(u32, i32)>,
    color: LiveColor,
    accent: [u8; 3],
    pointer: PointerState,
}

impl Default for SolarSystemEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl SolarSystemEngine {
    pub fn new() -> Self {
        Self {
            key: None,
            backdrop: Vec::new(),
            tiles_x: 0,
            tiles_y: 0,
            prev_dyn_dirty: Vec::new(),
            cur_dyn_dirty: Vec::new(),
            prev_orbit_dirty: Vec::new(),
            cur_orbit_dirty: Vec::new(),
            prev_cam_sig: None,
            prev_hue_step: None,
            heads: Vec::new(),
            nodes: Vec::new(),
            color: LiveColor::Default,
            accent: [0, 120, 215],
            pointer: PointerState::default(),
        }
    }

    pub fn set_color(&mut self, color: LiveColor, accent: [u8; 3]) {
        self.color = color;
        self.accent = accent;
    }

    pub fn set_pointer(&mut self, x: f32, y: f32, active: bool) {
        self.pointer.set(x, y, active);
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

    fn ensure_backdrop(&mut self, key: BackdropKey) -> bool {
        if self.key == Some(key) && self.backdrop.len() == (key.w * key.h * 4) as usize {
            return false;
        }
        self.key = Some(key);
        let (iw, ih) = (key.w as usize, key.h as usize);
        let stride = iw * 4;
        self.backdrop.clear();
        self.backdrop.resize(stride * ih, 255);
        self.tiles_x = iw.div_ceil(TILE);
        self.tiles_y = ih.div_ceil(TILE);
        let n_tiles = self.tiles_x * self.tiles_y;
        self.prev_dyn_dirty.clear();
        self.prev_dyn_dirty.resize(n_tiles, 0);
        self.cur_dyn_dirty.resize(n_tiles, 0);
        self.prev_orbit_dirty.clear();
        self.prev_orbit_dirty.resize(n_tiles, 0);
        self.cur_orbit_dirty.resize(n_tiles, 0);
        self.prev_cam_sig = None;
        self.heads.resize(n_tiles, -1);

        let theme = SpaceTheme::for_backdrop(key.color, key.accent, key.hue_step);
        let (wf, hf) = (key.w as f32, key.h as f32);
        let n_stars = ((f64::from(key.w) * f64::from(key.h) / (1920.0 * 1080.0)).max(1.0).sqrt()
            * f64::from(BG_STAR_COUNT)) as u32;
        let bg_stars: Vec<(f32, f32, f32, Rgb)> = (0..n_stars)
            .map(|i| {
                (
                    1.0 + rnd(i, 10) * (wf - 2.0),
                    1.0 + rnd(i, 11) * (hf - 2.0),
                    0.18 + 0.56 * rnd(i, 12).powf(2.2),
                    theme.star_tints[(hash32(i) % 4) as usize],
                )
            })
            .collect();

        let pool = live_pool();
        let parts = if ih < 128 { 1 } else { (pool.workers() * 2).min(ih) };
        let per = ih.div_ceil(parts);
        let spans: Vec<(usize, usize)> =
            (0..parts).map(|i| (i * per, ((i + 1) * per).min(ih))).filter(|s| s.0 < s.1).collect();
        let jobs = split_rows(&mut self.backdrop, stride, &spans);
        let job = |i: usize| {
            let mut g = lock(&jobs[i]);
            let (y0, _, ref mut chunk) = *g;
            let mut acc = vec![[0f32; 3]; iw];
            for (dy, out) in chunk.chunks_exact_mut(stride).enumerate() {
                let y = y0 + dy;
                let py = y as f32 + 0.5;
                let yf = py / hf;
                for (x, dst) in acc.iter_mut().enumerate() {
                    let xn = (x as f32 + 0.5) / wf;
                    let r_d2 = ((xn - 0.50) * 1.15).powi(2) + ((yf - 0.50) * 1.05).powi(2);
                    let mut c = mix(theme.sky_mid, theme.sky_edge, smoothstep(0.05, 0.88, r_d2));

                    // Faint diagonal Milky Way cosmic stardust nebula.
                    let u = (xn - 0.52) * 0.72 + (yf - 0.48) * 0.69;
                    let v = (xn - 0.52) * 0.69 - (yf - 0.48) * 0.72;
                    let band = exp_neg(u * u * 13.5);
                    let rift = 1.0 - 0.34 * exp_neg((u - 0.015 * (v * 7.5).sin()).powi(2) * 140.0);
                    let cloud = 0.75 + 0.15 * (v * 8.5 + u * 5.0).sin() + 0.10 * (v * 15.0 - u * 9.5).cos();
                    let mw = 0.48 * band * rift * cloud;
                    if mw > 0.002 {
                        c = screen(c, palette::scale(theme.mw_dust, mw));
                    }
                    let core_d2 = ((xn - 0.34) / 0.25).powi(2) + ((yf - 0.74) / 0.26).powi(2);
                    let gc = 0.38 * exp_neg(core_d2 * 1.4);
                    if gc > 0.002 {
                        c = screen(c, palette::scale(theme.mw_core, gc));
                    }
                    *dst = c;
                }
                for &(sx, sy, lum, scol) in &bg_stars {
                    let sdy = py - sy;
                    if sdy.abs() > 1.7 {
                        continue;
                    }
                    let xa = (sx - 1.7).floor().max(0.0) as usize;
                    let xb = ((sx + 1.7).ceil() as usize).min(iw);
                    for (x, p) in acc.iter_mut().enumerate().take(xb).skip(xa) {
                        let sdx = x as f32 + 0.5 - sx;
                        let v = exp_neg((sdx * sdx + sdy * sdy) * 2.4) * lum;
                        if v > 0.003 {
                            *p = mix(*p, scol, v.min(1.0));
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
        if parts == 1 {
            (0..jobs.len()).for_each(job);
        } else {
            pool.run(jobs.len(), &job);
        }
        true
    }

    fn build_primitives(&self, w: u32, h: u32, phase: f32, theme: &SpaceTheme) -> Vec<SolarPrim> {
        let (wf, hf) = (w as f32, h as f32);
        let cam = Camera::from_pointer(w, h, self.pointer);
        let ks = (cam.scale / 1080.0).sqrt();
        let (sun_sx, sun_sy, _, sun_persp) = cam.project([0.0, 0.0, 0.0]);
        let sun_r_px = SUN_WORLD_RADIUS * sun_persp * cam.scale;

        let mut back_orbits = Vec::with_capacity(450);
        let mut front_orbits = Vec::with_capacity(450);
        let mut pts = Vec::with_capacity(ORBIT_SEGMENTS_OUTER + 1);

        for (pi, spec) in PLANETS.iter().enumerate() {
            let segs = if pi < 4 { ORBIT_SEGMENTS_INNER } else { ORBIT_SEGMENTS_OUTER };
            let orb_col = mix(rgb_u8(spec.orbit_tint), theme.orbit_tint, 0.62);
            let hw = ((if pi == 8 { 0.82 } else { 0.68 }) * ks).max(0.45);
            pts.clear();
            for si in 0..=segs {
                let ea = si as f32 * TAU / segs as f32;
                let wp = kepler_point(spec, ea);
                let (sx, sy, vz, _) = cam.project(wp);
                pts.push((sx, sy, vz));
            }
            for w2 in pts.windows(2) {
                let ((ax, ay, az), (bx, by, bz)) = (w2[0], w2[1]);
                let vz_mid = 0.5 * (az + bz);
                let mx = 0.5 * (ax + bx) - sun_sx;
                let my = 0.5 * (ay + by) - sun_sy;
                let d_sun = (mx * mx + my * my).sqrt();
                let sun_fade = smoothstep(sun_r_px * 0.92, sun_r_px * 1.75, d_sun);
                let base_a = if pi == 8 { 0.18 } else { 0.135 };
                let depth_a = if vz_mid >= 0.0 {
                    base_a * (1.05 + 0.35 * (vz_mid / spec.a).clamp(0.0, 1.0)) * (0.28 + 0.72 * sun_fade)
                } else {
                    base_a * (0.52 + 0.28 * (1.0 + vz_mid / spec.a).clamp(0.0, 1.0)) * sun_fade
                };
                let seg = SolarPrim::OrbitSeg {
                    ax,
                    ay,
                    bx,
                    by,
                    hw,
                    c0: orb_col,
                    c1: orb_col,
                    a0: depth_a,
                    a1: depth_a,
                };
                if vz_mid < 0.0 {
                    back_orbits.push(seg);
                } else {
                    front_orbits.push(seg);
                }
            }
        }

        struct DepthBody {
            vz: f32,
            prim: SolarPrim,
        }
        let mut back_bodies: Vec<DepthBody> = Vec::with_capacity(210);
        let mut front_bodies: Vec<DepthBody> = Vec::with_capacity(210);
        let mut push_body = |vz: f32, prim: SolarPrim| {
            if vz < 0.0 {
                back_bodies.push(DepthBody { vz, prim });
            } else {
                front_bodies.push(DepthBody { vz, prim });
            }
        };

        // Main Asteroid Belt between Mars (0.278) and Jupiter (0.438)
        for i in 0..ASTEROID_COUNT {
            let r_orbit = 0.322 + 0.048 * rnd(i, 100);
            let turns = 11 + (hash32(i ^ 0x55aa) % 5) as i32;
            let ang0 = rnd(i, 101) * TAU;
            let ang = ang0 + phase * (turns as f32 * TAU / 1000.0);
            let inc_z = (rnd(i, 102) - 0.5) * 0.028 * r_orbit;
            let wp = [r_orbit * ang.cos(), r_orbit * ang.sin(), inc_z];
            let (sx, sy, vz, persp) = cam.project(wp);
            let l_cam = cam.world_to_cam(norm3([-wp[0], -wp[1], -wp[2]]));
            let rad = (0.0010 + 0.0013 * rnd(i, 103)) * persp * cam.scale;
            let shade = 0.72 + 0.28 * rnd(i, 104);
            let lit_col = palette::scale(hex(0xb5a898), shade);
            let dark_col = palette::scale(hex(0x3a3736), shade);
            push_body(
                vz,
                SolarPrim::Asteroid {
                    cx: sx,
                    cy: sy,
                    r: rad.max(0.75),
                    lit_col,
                    dark_col,
                    lx: l_cam[0],
                    ly: l_cam[1],
                    seed: rnd(i, 105) * TAU,
                },
            );
        }

        // All 9 Planets + Moons
        for spec in &PLANETS {
            let wp = planet_world_pos(spec, phase);
            let (cx, cy, vz, persp) = cam.project(wp);
            let r_px = spec.radius * persp * cam.scale;
            let l_world = norm3([-wp[0], -wp[1], -wp[2]]);
            let l_cam = cam.world_to_cam(l_world);
            let half_cam = norm3(add3(l_cam, [0.0, 0.0, 1.0]));

            let spin_rad = spec.spin0_deg.to_radians() + phase * (spec.spin_turns_1000 as f32 * TAU / 1000.0);
            let (wu, wv, wn) = planet_spin_frame(spec.obliquity_deg, spec.tilt_az_deg, spin_rad);
            let u_cam = cam.world_to_cam(wu);
            let v_cam = cam.world_to_cam(wv);
            let n_cam = cam.world_to_cam(wn);

            let (cu_cam, cv_cam) = if spec.kind == PlanetKind::Earth {
                let (cwu, cwv, _) =
                    planet_spin_frame(spec.obliquity_deg, spec.tilt_az_deg, spin_rad * 1.08 + 0.7);
                (cam.world_to_cam(cwu), cam.world_to_cam(cwv))
            } else {
                (u_cam, v_cam)
            };

            push_body(
                vz,
                SolarPrim::Planet {
                    kind: spec.kind,
                    cx,
                    cy,
                    r_px,
                    l_cam,
                    half_cam,
                    u_cam,
                    v_cam,
                    n_cam,
                    cu_cam,
                    cv_cam,
                    atmo_col: rgb_u8(spec.atmo_col),
                    atmo_strength: spec.atmo_strength,
                    ring: spec.ring,
                },
            );

            // Moons attached cleanly in 3D space around parent planets!
            match spec.kind {
                PlanetKind::Earth => {
                    push_moon(
                        &cam,
                        wp,
                        0.030,
                        0.0046,
                        5.1,
                        20.0,
                        180,
                        0.6,
                        phase,
                        MoonStyle::Luna,
                        &mut push_body,
                    );
                }
                PlanetKind::Jupiter => {
                    push_moon(&cam, wp, 0.049, 0.0038, 1.8, 10.0, 110, 2.1, phase, MoonStyle::Io, &mut push_body);
                    push_moon(&cam, wp, 0.058, 0.0034, 2.2, 45.0, 80, 2.6, phase, MoonStyle::Europa, &mut push_body);
                    push_moon(&cam, wp, 0.068, 0.0048, 1.5, 90.0, 55, 4.1, phase, MoonStyle::Ganymede, &mut push_body);
                }
                PlanetKind::Saturn => {
                    push_moon(&cam, wp, 0.076, 0.0045, 26.7, 180.0, 70, 1.4, phase, MoonStyle::Titan, &mut push_body);
                }
                PlanetKind::Pluto => {
                    push_moon(&cam, wp, 0.021, 0.0042, 18.0, 70.0, 140, 2.8, phase, MoonStyle::Charon, &mut push_body);
                }
                _ => {}
            }
        }

        back_bodies.sort_by(|a, b| a.vz.total_cmp(&b.vz));
        front_bodies.sort_by(|a, b| a.vz.total_cmp(&b.vz));

        // Subtle twinkling foreground stars behind everything.
        let mut out = Vec::with_capacity(
            TWINKLE_STAR_COUNT as usize + back_orbits.len() + back_bodies.len() + 1 + front_orbits.len() + front_bodies.len(),
        );
        for i in 0..TWINKLE_STAR_COUNT {
            let sx = (0.02 + 0.96 * rnd(i, 210)) * wf;
            let sy = (0.02 + 0.96 * rnd(i, 211)) * hf;
            let ph0 = rnd(i, 212) * TAU;
            let freq = (10 + (hash32(i ^ 0x7711) % 14)) as f32 * TAU / 1000.0;
            let tw = 0.62 + 0.38 * (phase * freq * 30.0 + ph0).sin();
            let base_r = (0.85 + 1.45 * rnd(i, 213).powf(2.1)) * ks;
            let col = theme.star_tints[(hash32(i.wrapping_add(7)) % 4) as usize];
            let flare = if i % 9 == 0 { (5.2 * ks).max(2.6) } else { 0.0 };
            out.push(SolarPrim::StarDot {
                cx: sx,
                cy: sy,
                r: base_r.max(0.65),
                core_col: [255.0, 253.0, 248.0],
                halo_col: col,
                alpha: (0.42 + 0.50 * rnd(i, 214)) * tw,
                flare,
            });
        }

        out.extend(back_orbits);
        out.extend(back_bodies.into_iter().map(|b| b.prim));

        // Central Blazing Animated Sun
        let solar_spin = phase * (45.0 * TAU / 1000.0);
        let (su, sv, sn) = planet_spin_frame(7.25, 15.0, solar_spin);
        let corona_col = if theme.ambient_mix > 0.0 {
            mix(hex(0xff9224), theme.orbit_tint, 0.16)
        } else {
            hex(0xff9224)
        };
        out.push(SolarPrim::Sun {
            cx: sun_sx,
            cy: sun_sy,
            r_px: sun_r_px,
            u_cam: cam.world_to_cam(su),
            v_cam: cam.world_to_cam(sv),
            n_cam: cam.world_to_cam(sn),
            corona_col,
            plasma_t: phase * (60.0 * TAU / 1000.0),
        });

        out.extend(front_orbits);
        out.extend(front_bodies.into_iter().map(|b| b.prim));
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
        let key = self.key_for(w, h, phase);
        let rebuilt = self.ensure_backdrop(key);
        let theme = SpaceTheme::for_backdrop(self.color, self.accent, key.hue_step);
        let prims = self.build_primitives(w, h, phase, &theme);

        let n_tiles = self.tiles_x * self.tiles_y;
        self.cur_dyn_dirty.fill(0);
        self.cur_orbit_dirty.fill(0);
        self.heads.fill(-1);
        self.nodes.clear();
        if self.nodes.capacity() < prims.len() * 3 {
            self.nodes.reserve(prims.len() * 3);
        }

        // Push in reverse order so linked-list traversal matches ascending Z-order.
        for (pi, sp) in prims.iter().enumerate().rev() {
            let Some(box_r) = sp.aabb(w, h) else { continue };
            let tx0 = (box_r.x0 as usize / TILE).min(self.tiles_x - 1);
            let tx1 = ((box_r.x1 as usize - 1) / TILE).min(self.tiles_x - 1);
            let ty0 = (box_r.y0 as usize / TILE).min(self.tiles_y - 1);
            let ty1 = ((box_r.y1 as usize - 1) / TILE).min(self.tiles_y - 1);
            let is_orb = sp.is_orbit();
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
                    self.nodes.push((pi as u32, self.heads[tid]));
                    self.heads[tid] = node_idx;
                    if is_orb {
                        self.cur_orbit_dirty[tid] = 1;
                    } else {
                        self.cur_dyn_dirty[tid] = 1;
                    }
                }
            }
        }

        let cur_cam_sig = self.pointer.sig();
        let cam_or_hue_changed =
            self.prev_cam_sig != Some(cur_cam_sig) || self.prev_hue_step != Some(key.hue_step);
        let inc = incremental
            && !rebuilt
            && self.prev_dyn_dirty.len() == n_tiles
            && self.prev_dyn_dirty.iter().any(|&v| v != 0);

        let tile_dirty = |tid: usize| -> bool {
            self.cur_dyn_dirty[tid] != 0
                || self.prev_dyn_dirty[tid] != 0
                || (cam_or_hue_changed && (self.cur_orbit_dirty[tid] != 0 || self.prev_orbit_dirty[tid] != 0))
        };

        let mut rects = Vec::new();
        let mut dirty_px = 0i64;
        if inc {
            for ty in 0..self.tiles_y {
                let y0 = (ty * TILE) as i32;
                let y1 = ((ty + 1) * TILE).min(ih) as i32;
                let base = ty * self.tiles_x;
                let mut tx = 0;
                while tx < self.tiles_x {
                    if !tile_dirty(base + tx) {
                        tx += 1;
                        continue;
                    }
                    let start = tx;
                    while tx < self.tiles_x && tile_dirty(base + tx) {
                        tx += 1;
                    }
                    let x0 = (start * TILE) as i32;
                    let x1 = (tx * TILE).min(iw) as i32;
                    dirty_px += i64::from(x1 - x0) * i64::from(y1 - y0);
                    rects.push(DirtyRect { x0, y0, x1, y1 });
                }
            }
        }

        let stride = iw * 4;
        let work = if inc { dirty_px } else { (iw * ih) as i64 };
        let pool = live_pool();
        let rows_per_part = if work < POOL_MIN_PX || ih < 128 {
            self.tiles_y
        } else {
            self.tiles_y.div_ceil((pool.workers() * 2).max(1)).max(1)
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
        let prev_dyn = &self.prev_dyn_dirty;
        let cur_dyn = &self.cur_dyn_dirty;
        let prev_orb = &self.prev_orbit_dirty;
        let cur_orb = &self.cur_orbit_dirty;
        let heads = &self.heads;
        let nodes = &self.nodes;
        let tiles_x = self.tiles_x;
        let tiles_y = self.tiles_y;
        let jobs = split_rows(&mut dst[..ih * stride], stride, &spans);
        let job = |part_idx: usize| {
            let mut g = lock(&jobs[part_idx]);
            let (cy0, cy1, ref mut chunk) = *g;
            if !inc {
                chunk.copy_from_slice(&backdrop[cy0 * stride..cy1 * stride]);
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
                        let dirty = |t: usize| {
                            cur_dyn[base + t] != 0
                                || prev_dyn[base + t] != 0
                                || (cam_or_hue_changed && (cur_orb[base + t] != 0 || prev_orb[base + t] != 0))
                        };
                        if !dirty(tx) {
                            tx += 1;
                            continue;
                        }
                        let start = tx;
                        while tx < tiles_x && dirty(tx) {
                            tx += 1;
                        }
                        let xa = start * TILE * 4;
                        let xb = (tx * TILE).min(iw) * 4;
                        for y in y0..y1 {
                            let dsto = (y - cy0) * stride;
                            let srco = y * stride;
                            chunk[dsto + xa..dsto + xb].copy_from_slice(&backdrop[srco + xa..srco + xb]);
                        }
                    }
                }
                for tx in 0..tiles_x {
                    let tid = base + tx;
                    let mut cur = heads[tid];
                    if cur < 0 {
                        continue;
                    }
                    let tile_dirty_now = !inc
                        || cur_dyn[tid] != 0
                        || prev_dyn[tid] != 0
                        || (cam_or_hue_changed && (cur_orb[tid] != 0 || prev_orb[tid] != 0));
                    if !tile_dirty_now {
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
                        prims[si as usize].draw(chunk, stride, cy0 as i32, tile_rect, &theme);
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

        self.prev_dyn_dirty.copy_from_slice(&self.cur_dyn_dirty);
        self.prev_orbit_dirty.copy_from_slice(&self.cur_orbit_dirty);
        self.prev_cam_sig = Some(cur_cam_sig);
        self.prev_hue_step = Some(key.hue_step);
        if inc {
            LiveDirty::Rects(rects)
        } else {
            LiveDirty::Full
        }
    }
}

#[inline(always)]
fn rgb_u8(c: [u8; 3]) -> Rgb {
    [f32::from(c[0]), f32::from(c[1]), f32::from(c[2])]
}

#[allow(clippy::too_many_arguments)]
fn push_moon(
    cam: &Camera,
    parent_wp: Vec3,
    orbit_r: f32,
    moon_r: f32,
    inc_deg: f32,
    asc_deg: f32,
    turns_1000: i32,
    m0: f32,
    phase: f32,
    style: MoonStyle,
    push: &mut dyn FnMut(f32, SolarPrim),
) {
    let ang = m0 + phase * (turns_1000 as f32 * TAU / 1000.0);
    let (sa, ca) = ang.sin_cos();
    let (si, ci) = inc_deg.to_radians().sin_cos();
    let (so, co) = asc_deg.to_radians().sin_cos();
    let x2 = orbit_r * ca;
    let y2 = orbit_r * sa * ci;
    let z2 = orbit_r * sa * si;
    let mp = [
        parent_wp[0] + x2 * co - y2 * so,
        parent_wp[1] + x2 * so + y2 * co,
        parent_wp[2] + z2,
    ];
    let (cx, cy, vz, persp) = cam.project(mp);
    let l_world = norm3([-mp[0], -mp[1], -mp[2]]);
    let l_cam = cam.world_to_cam(l_world);
    let half_cam = norm3(add3(l_cam, [0.0, 0.0, 1.0]));
    let (wu, wv, wn) = planet_spin_frame(inc_deg, asc_deg, ang);
    let u_cam = cam.world_to_cam(wu);
    let v_cam = cam.world_to_cam(wv);
    let n_cam = cam.world_to_cam(wn);
    push(
        vz,
        SolarPrim::Planet {
            kind: PlanetKind::Moon(style),
            cx,
            cy,
            r_px: moon_r * persp * cam.scale,
            l_cam,
            half_cam,
            u_cam,
            v_cam,
            n_cam,
            cu_cam: u_cam,
            cv_cam: v_cam,
            atmo_col: [0.0; 3],
            atmo_strength: 0.0,
            ring: None,
        },
    );
}

// ---------------------------------------------------------------------------
// Unit Tests, Physics/Visibility Verification & 1080p Preview/4K Bench
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::super::{coalesce_present_strips, MAX_PRESENT_STRIPS};
    use super::*;

    #[test]
    fn bayer4_zero_dc_bias_holds() {
        assert_eq!(BAYER4_32.iter().flatten().sum::<i32>(), 0);
        for y in 0..4 {
            for x in 0..4 {
                let bg = quantize_dither(18.5, bayer_f32(x, y));
                let mut px = [bg, bg, bg, 255];
                store_px(&mut px, [f32::from(bg); 3], x as i32, y as i32);
                assert_eq!(px[0], bg);
            }
        }
    }

    #[test]
    fn all_nine_planets_including_pluto_and_earth_moon_stay_in_frame_and_separate() {
        assert_eq!(PLANETS.len(), 9, "Mercury through Pluto = 9 worlds");
        assert_eq!(PLANETS[0].kind, PlanetKind::Mercury);
        assert_eq!(PLANETS[2].kind, PlanetKind::Earth);
        assert_eq!(PLANETS[6].kind, PlanetKind::Uranus);
        assert_eq!(PLANETS[7].kind, PlanetKind::Neptune);
        assert_eq!(PLANETS[8].kind, PlanetKind::Pluto);
        assert!(PLANETS[8].inc_deg > 15.0, "Pluto must keep visibly inclined orbit");

        let (w, h) = (1920u32, 1080u32);
        for ptr in [
            PointerState { x: 0.5, y: 0.5, active: false },
            PointerState { x: 0.0, y: 0.0, active: true },
            PointerState { x: 1.0, y: 1.0, active: true },
        ] {
            let cam = Camera::from_pointer(w, h, ptr);
            for spec in &PLANETS {
                for step in 0..64 {
                    let ea = step as f32 * TAU / 64.0;
                    let (sx, sy, _, persp) = cam.project(kepler_point(spec, ea));
                    let r = spec.radius * persp * cam.scale * 2.3;
                    assert!(
                        sx - r > 0.0 && sx + r < w as f32 && sy - r > 0.0 && sy + r < h as f32,
                        "{:?} clipped at ({sx:.1}, {sy:.1}) r={r:.1} for ptr={ptr:?}",
                        spec.kind
                    );
                }
            }
        }

        // At showcase phase, check every planet center clears the Sun and every other planet cleanly.
        let cam = Camera::from_pointer(w, h, PointerState::default());
        let (sun_x, sun_y, _, sun_p) = cam.project([0.0, 0.0, 0.0]);
        let sun_r = SUN_WORLD_RADIUS * sun_p * cam.scale;
        let mut centers = Vec::new();
        for spec in &PLANETS {
            let wp = planet_world_pos(spec, 7.4);
            let (cx, cy, _, persp) = cam.project(wp);
            let r = spec.radius * persp * cam.scale;
            let ds = ((cx - sun_x).powi(2) + (cy - sun_y).powi(2)).sqrt();
            assert!(ds > sun_r + r + 8.0, "{:?} too close to Sun at phase 7.4", spec.kind);
            centers.push((spec.kind, cx, cy, r));
        }
        for i in 0..centers.len() {
            for j in i + 1..centers.len() {
                let d = ((centers[i].1 - centers[j].1).powi(2) + (centers[i].2 - centers[j].2).powi(2)).sqrt();
                assert!(
                    d > centers[i].3 + centers[j].3 + 12.0,
                    "{:?} and {:?} overlap at phase 7.4 (d={d:.1})",
                    centers[i].0,
                    centers[j].0
                );
            }
        }
    }

    #[test]
    fn planets_spin_shade_in_3d_and_saturn_rings_occlude_cleanly() {
        let (w, h) = (1280u32, 720u32);
        let mut eng = SolarSystemEngine::new();
        let mut b0 = vec![0u8; (w * h * 4) as usize];
        let mut b1 = vec![0u8; (w * h * 4) as usize];
        eng.render_bgra(&mut b0, w, h, 4.0);
        eng.render_bgra(&mut b1, w, h, 4.35);
        assert!(b0 != b1, "solar system must animate visibly");
        assert!(b0.as_chunks::<4>().0.iter().all(|p| p[3] == 255));

        assert!(solar_textures().is_some(), "all 13 NASA solar system textures must decode cleanly");

        // Verify NASA Earth geography texture has both continents and oceans, and NASA Jupiter LUT has a bright Equatorial Zone between darker NEB/SEB belts.
        let etex = earth_texture();
        let has_land = etex.iter().any(|p| p[3] > 0.8 && p[1] > p[2]);
        let has_sea = etex.iter().any(|p| p[3] < 0.2 && p[2] > p[0] + 40.0);
        assert!(has_land && has_sea, "Earth texture must contain real continents and blue oceans");
        let jlut = jupiter_lat_lut();
        let ez_luma = luma(jlut[JUPITER_LUT_N / 2]);
        let neb_luma = luma(jlut[(JUPITER_LUT_N as f32 * 0.60) as usize]);
        assert!(ez_luma > neb_luma + 20.0, "Jupiter butter-gold EZ ({ez_luma:.1}) must be brighter than salmon-sienna NEB ({neb_luma:.1})");

        // Check crisp non-black Sun & planet rendering and icon-safe average luma.
        let bright = b0
            .as_chunks::<4>()
            .0
            .iter()
            .filter(|p| p[2] > 200 && p[1] > 140)
            .count();
        assert!(bright > 400, "blazing Sun & highlights must shine brightly, got {bright}");
        let mean_luma: f64 = b0
            .as_chunks::<4>()
            .0
            .iter()
            .map(|p| 0.2126 * f64::from(p[2]) + 0.7152 * f64::from(p[1]) + 0.0722 * f64::from(p[0]))
            .sum::<f64>()
            / f64::from(w * h);
        assert!(mean_luma < 45.0, "space wallpaper must keep mean luma dark for white desktop icons ({mean_luma:.1})");

        // Verify 3D Sun-facing day/night contrast directly across Earth's disc.
        let cam = Camera::from_pointer(w, h, PointerState::default());
        let earth = &PLANETS[2];
        let wp = planet_world_pos(earth, 7.4);
        let (ecx, ecy, _, ep) = cam.project(wp);
        let er = earth.radius * ep * cam.scale;
        let l_cam = cam.world_to_cam(norm3([-wp[0], -wp[1], -wp[2]]));
        let mut buf = vec![0u8; (w * h * 4) as usize];
        eng.render_bgra(&mut buf, w, h, 7.4);
        let sample = |ux: f32, uy: f32| -> u32 {
            let x = (ecx + ux * er * 0.68).round().clamp(0.0, w as f32 - 1.0) as usize;
            let y = (ecy + uy * er * 0.68).round().clamp(0.0, h as f32 - 1.0) as usize;
            let o = (y * w as usize + x) * 4;
            u32::from(buf[o]) + u32::from(buf[o + 1]) + u32::from(buf[o + 2])
        };
        let l_len = (l_cam[0] * l_cam[0] + l_cam[1] * l_cam[1]).sqrt().max(1e-4);
        let (lx, ly) = (l_cam[0] / l_len, l_cam[1] / l_len);
        let day_sum = sample(lx, ly);
        let night_sum = sample(-lx, -ly);
        assert!(
            day_sum > night_sum * 2 + 40,
            "Earth sunlit hemisphere ({day_sum}) must be much brighter than night hemisphere ({night_sum})"
        );

        // Verify Saturn ring spans wider than Saturn's globe along its sunlit major ring ansa.
        let saturn = &PLANETS[5];
        let swp = planet_world_pos(saturn, 7.4);
        let (scx, scy, _, sp) = cam.project(swp);
        let sr = saturn.radius * sp * cam.scale;
        let sl_cam = cam.world_to_cam(norm3([-swp[0], -swp[1], -swp[2]]));
        let (_, _, swn) = planet_spin_frame(saturn.obliquity_deg, saturn.tilt_az_deg, 0.0);
        let sn_cam = cam.world_to_cam(swn);
        let major_len = (sn_cam[0] * sn_cam[0] + sn_cam[1] * sn_cam[1]).sqrt().max(1e-4);
        let (mut mx, mut my) = (sn_cam[1] / major_len, -sn_cam[0] / major_len);
        if mx * sl_cam[0] + my * sl_cam[1] < 0.0 {
            mx = -mx;
            my = -my;
        }
        let ring_x = (scx + mx * sr * 1.72).round() as usize;
        let ring_y = (scy + my * sr * 1.72).round() as usize;
        let o = (ring_y * w as usize + ring_x) * 4;
        assert!(
            u32::from(buf[o + 2]) > 75 && u32::from(buf[o + 1]) > 65,
            "Saturn's wide sunlit ring ansa must be clearly illuminated at ({ring_x}, {ring_y}) -> rgb={:?}",
            &buf[o..o + 3]
        );
    }

    #[test]
    fn incremental_dirty_rects_match_full_render_and_react_to_pointer_and_themes() {
        let (w, h) = (640u32, 360u32);
        let len = (w * h * 4) as usize;
        for color in [LiveColor::Default, LiveColor::HueShift] {
            let mut inc = SolarSystemEngine::new();
            inc.set_color(color, [0, 140, 255]);
            let mut a = vec![0u8; len];
            assert_eq!(inc.render_bgra_dirty(&mut a, w, h, 3.0, true), LiveDirty::Full);
            let mut phase = 3.0f32;
            let mut partial = 0usize;
            for step in 0..16 {
                phase += if step % 5 == 4 { 4.2 } else { 0.012 };
                if step == 8 {
                    inc.set_pointer(0.28, 0.72, true);
                }
                let dirty = inc.render_bgra_dirty(&mut a, w, h, phase, true);
                let mut full_eng = SolarSystemEngine::new();
                full_eng.set_color(color, [0, 140, 255]);
                if step >= 8 {
                    full_eng.set_pointer(0.28, 0.72, true);
                }
                let mut want = vec![0u8; len];
                full_eng.render_bgra(&mut want, w, h, phase);
                assert!(a == want, "{color:?} step {step}: incremental != full at phase {phase}");
                if let LiveDirty::Rects(rects) = dirty {
                    partial += 1;
                    let strips = coalesce_present_strips(&rects, h, MAX_PRESENT_STRIPS);
                    assert!(strips.len() <= MAX_PRESENT_STRIPS);
                }
            }
            assert!(partial >= 10, "{color:?}: expected mostly partial frames, got {partial}");
        }

        // Verify pointer hysteresis ignores 1px jitter and HueShift skips unchanged hue steps for orbit tiles.
        let mut hs = SolarSystemEngine::new();
        hs.set_color(LiveColor::HueShift, [0, 140, 255]);
        hs.set_pointer(0.5, 0.5, true);
        let mut hs_buf = vec![0u8; (w * h * 4) as usize];
        assert_eq!(hs.render_bgra_dirty(&mut hs_buf, w, h, 3.0, true), LiveDirty::Full);
        let s0 = hs.pointer.sig();
        // Tiny sub-threshold jitter (0.5px on 4K width) leaves camera signature untouched.
        hs.set_pointer(0.5 + 0.5 / 3840.0, 0.5 + 0.5 / 2160.0, true);
        assert_eq!(hs.pointer.sig(), s0);
        // Same discrete hue_step (small phase step) keeps pure-orbit tiles out of dirty rects.
        if let LiveDirty::Rects(r_hs) = hs.render_bgra_dirty(&mut hs_buf, w, h, 3.005, true) {
            let pure_orbit_tile_dirtied = (0..(hs.tiles_x * hs.tiles_y)).any(|tid| {
                if hs.cur_orbit_dirty[tid] != 0 && hs.cur_dyn_dirty[tid] == 0 && hs.prev_dyn_dirty[tid] == 0 {
                    let tx = (tid % hs.tiles_x) as i32 * TILE as i32;
                    let ty = (tid / hs.tiles_x) as i32 * TILE as i32;
                    r_hs.iter().any(|rc| rc.x0 <= tx && rc.x1 > tx && rc.y0 <= ty && rc.y1 > ty)
                } else {
                    false
                }
            });
            assert!(
                !pure_orbit_tile_dirtied,
                "HueShift must not dirty pure-orbit tiles when hue_step is unchanged"
            );
        }

        // Verify all LiveColor themes produce distinct renders and pointer tilts camera cleanly.
        let frames: Vec<Vec<u8>> = LiveColor::ALL
            .iter()
            .map(|&c| {
                let mut e = SolarSystemEngine::new();
                e.set_color(c, [240, 60, 120]);
                let mut b = vec![0u8; len];
                e.render_bgra(&mut b, w, h, 5.2);
                b
            })
            .collect();
        for i in 0..frames.len() {
            for j in i + 1..frames.len() {
                assert!(frames[i] != frames[j], "theme {i} == theme {j}");
            }
        }
    }

    #[test]
    #[ignore]
    fn render_solar_system_preview_and_4k_bench() {
        let out_path = std::env::var("NFUA_SOLAR_PREVIEW_PATH")
            .map(std::path::PathBuf::from)
            .unwrap_or_else(|_| std::env::temp_dir().join("nfua-preview-solar_system_nasa_v5.png"));
        if let Some(parent) = out_path.parent() {
            std::fs::create_dir_all(parent).unwrap();
        }
        let (w1, h1, w4, h4) = (1920u32, 1080u32, 3840u32, 2160u32);
        let mut b1 = vec![0u8; (w1 * h1 * 4) as usize];
        let mut e1 = SolarSystemEngine::new();
        e1.render_bgra(&mut b1, w1, h1, 7.4);

        let f = std::fs::File::create(&out_path).unwrap();
        let mut enc = png::Encoder::new(std::io::BufWriter::new(f), w1, h1);
        enc.set_color(png::ColorType::Rgb);
        enc.set_depth(png::BitDepth::Eight);
        let rgb: Vec<u8> = b1.as_chunks::<4>().0.iter().flat_map(|p| [p[2], p[1], p[0]]).collect();
        enc.write_header().unwrap().write_image_data(&rgb).unwrap();

        let mut b4 = vec![0u8; (w4 * h4 * 4) as usize];
        let mut e4 = SolarSystemEngine::new();
        let _ = e4.render_bgra_dirty(&mut b4, w4, h4, 7.0, false);
        let time = |f: &mut dyn FnMut(f32)| {
            let mut best = f64::MAX;
            for i in 0..24 {
                let t = std::time::Instant::now();
                f(7.0 + i as f32 * 0.04);
                best = best.min(t.elapsed().as_secs_f64() * 1000.0);
            }
            best
        };
        let full_ms = time(&mut |p| {
            let _ = e4.render_bgra_dirty(&mut b4, w4, h4, p, false);
        });
        let mut dirty_cnt = 0usize;
        let mut inc_area = 0i64;
        let inc_ms = time(&mut |p| {
            if let LiveDirty::Rects(r) = e4.render_bgra_dirty(&mut b4, w4, h4, p, true) {
                dirty_cnt = r.len();
                inc_area = r.iter().map(|rc| i64::from(rc.x1 - rc.x0) * i64::from(rc.y1 - rc.y0)).sum();
            }
        });
        let dyn_tiles = e4.cur_dyn_dirty.iter().filter(|&&v| v != 0).count();
        let orb_tiles = e4.cur_orbit_dirty.iter().filter(|&&v| v != 0).count();
        eprintln!(
            "4K solar-system: full {full_ms:.2} ms | incremental {inc_ms:.2} ms | rects={dirty_cnt} area={:.1}% dyn_tiles={dyn_tiles}/{} orb_tiles={orb_tiles} | preview {}",
            inc_area as f64 * 100.0 / f64::from(w4 * h4),
            e4.tiles_x * e4.tiles_y,
            out_path.display()
        );
    }
}
