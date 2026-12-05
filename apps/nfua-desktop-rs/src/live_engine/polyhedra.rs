//! Procedural Scene 3: `polyhedra` — a slowly tumbling crystal that morphs continuously through
//! the Platonic solids and the Kepler–Poinsot star polyhedra, rendered by a small pure-Rust
//! software rasteriser (flat-shaded facets, tight bounding-box z-buffer, z-tested anti-aliased
//! glowing edges, faint armillary cage).
//!
//! # Geometry
//! Every shape of the cycle is one of two fixed triangle meshes whose vertices only slide along
//! fixed directions, so each morph is a smooth interpolation of a few scalars:
//!
//! * **Octahedral mesh** ("jitterbug" + stella spikes): the 12 points `(0, ±a, ±b)` (and cyclic
//!   permutations) with `b = 1`, `a = r`; 8 octant triangles (each split into 3 around an apex
//!   that can rise into a spike) + the 6 square holes as 12 triangles.
//!   `r = 0` → **octahedron**, `r = 0, spike = 1` → **stella octangula** (tips at `(±1, ±1, ±1)`),
//!   `r = 1` → **cuboctahedron**, `r = 1/φ` → **icosahedron** `(0, ±1, ±φ)`.
//! * **Icosahedral mesh** (rhombic triacontahedron): 12 icosahedron directions `w`, 20 dodecahedron
//!   directions `d`, and the 30 edge-midpoint directions `m`; each rhombus `(w, d, w', d')` is four
//!   triangles around its `m` point. Three radii `(ρw, ρd, ρm)` give, *exactly*:
//!   **icosahedron**, **small stellated dodecahedron**, **great dodecahedron**, **great stellated
//!   dodecahedron** and **dodecahedron** (all faces of the stellations lie in the 12 face planes of
//!   the core dodecahedron — checked by the unit tests).
//!
//! The two meshes meet at the icosahedron (identical vertices and faces), where the cycle swaps mesh
//! during a dwell, invisibly.
//!
//! # Rendering
//! The whole drawing stays inside the projected cage sphere, so the dirty region is one fixed
//! square per screen size (≈ 19 % of a 4K frame). Its backdrop (radial gradient + ordered dither)
//! is cached once; each frame restores it and redraws the solid in row bands on the live pool.
//! Every pixel's value depends only on the frame and its own coordinates, never on the band split,
//! so incremental frames are pixel-identical to full ones.

use super::{live_pool, lock, split_rows, DirtyRect, LiveDirty};
use std::sync::{Mutex, OnceLock};

type V3 = [f64; 3];

#[inline]
fn add(a: V3, b: V3) -> V3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}
#[inline]
fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
#[inline]
fn mul(a: V3, s: f64) -> V3 {
    [a[0] * s, a[1] * s, a[2] * s]
}
#[inline]
fn dot(a: V3, b: V3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
#[inline]
fn cross(a: V3, b: V3) -> V3 {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}
#[inline]
fn len(a: V3) -> f64 {
    dot(a, a).sqrt()
}
fn normalize(a: V3) -> V3 {
    let l = len(a);
    if l > 0.0 {
        mul(a, 1.0 / l)
    } else {
        a
    }
}
#[inline]
fn lerp(a: f64, b: f64, t: f64) -> f64 {
    a + (b - a) * t
}

/// The golden ratio φ = (1 + √5) / 2.
pub const PHI: f64 = 1.618_033_988_749_895;

/// Phase units per full morph cycle. The desktop advances `live_phase` by 0.45 / s and wraps it
/// at 1000, so one cycle lasts ≈ 89 s and 40 divides the wrap: the loop is seamless.
const CYCLE: f64 = 40.0;
/// The wrap period of `live_phase`; rotation speeds are whole turns per period.
const PHASE_WRAP: f64 = 1000.0;
/// Radius of the cage sphere (object units). Every shape is normalised to a circumradius ≤ 1.4.
const CAGE_R: f64 = 1.5;
/// Camera distance from the centre (object units).
const CAM_DIST: f64 = 6.0;

// ---------------------------------------------------------------------------
// Meshes
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy)]
struct MeshEdge {
    a: u16,
    b: u16,
    f0: u16,
    /// Second adjacent face (`u16::MAX` when the edge borders only one face).
    f1: u16,
}

struct Mesh {
    nverts: usize,
    tris: Vec<[u16; 3]>,
    edges: Vec<MeshEdge>,
}

impl Mesh {
    /// Build from triangles, orienting each one so `det(a, b, c) > 0` at the reference positions
    /// (both meshes are star-shaped around the origin there), and derive the edge adjacency.
    fn new(nverts: usize, mut tris: Vec<[u16; 3]>, reference: &[V3]) -> Self {
        for t in &mut tris {
            let (a, b, c) = (reference[t[0] as usize], reference[t[1] as usize], reference[t[2] as usize]);
            if dot(a, cross(b, c)) < 0.0 {
                t.swap(1, 2);
            }
        }
        let mut map: std::collections::BTreeMap<(u16, u16), Vec<u16>> = std::collections::BTreeMap::new();
        for (fi, t) in tris.iter().enumerate() {
            for k in 0..3 {
                let (a, b) = (t[k], t[(k + 1) % 3]);
                map.entry((a.min(b), a.max(b))).or_default().push(fi as u16);
            }
        }
        let edges = map
            .into_iter()
            .map(|((a, b), fs)| MeshEdge {
                a,
                b,
                f0: fs[0],
                f1: fs.get(1).copied().unwrap_or(u16::MAX),
            })
            .collect();
        Self { nverts, tris, edges }
    }
}

/// Fixed icosahedral directions shared by the icosahedral mesh and the tests.
struct IcoGeom {
    /// 12 unit icosahedron vertex directions (`(0, ±1, ±φ)` and cyclic permutations).
    w: Vec<V3>,
    /// 20 unit dodecahedron vertex directions (= icosahedron face centres).
    d: Vec<V3>,
    /// 30 rhombi `(w_i, face_a, w_j, face_b)`: icosahedron edge `w_i w_j` with its two faces.
    rhombi: Vec<(usize, usize, usize, usize)>,
    /// `ŵ · d̂` for a face's own vertex (= icosahedron face-centre radius / circumradius).
    cos_wd: f64,
    /// `|ŵ · d̂|` for the far stellation planes meeting at a great stellated tip.
    cos_far: f64,
    /// `ŵ · m̂` (icosahedron edge-midpoint radius / circumradius).
    cos_wm: f64,
    /// `d̂ · m̂` (dodecahedron edge-midpoint radius / circumradius).
    cos_dm: f64,
}

fn ico_geom() -> &'static IcoGeom {
    static G: OnceLock<IcoGeom> = OnceLock::new();
    G.get_or_init(|| {
        let mut w = Vec::with_capacity(12);
        for s1 in [1.0, -1.0] {
            for s2 in [1.0, -1.0] {
                w.push(normalize([0.0, s1, s2 * PHI]));
                w.push(normalize([s1, s2 * PHI, 0.0]));
                w.push(normalize([s2 * PHI, 0.0, s1]));
            }
        }
        let adj = 1.0 / 5f64.sqrt();
        let near = |a: usize, b: usize| (dot(w[a], w[b]) - adj).abs() < 1e-9;
        let mut faces = Vec::with_capacity(20);
        for i in 0..12 {
            for j in i + 1..12 {
                for k in j + 1..12 {
                    if near(i, j) && near(j, k) && near(i, k) {
                        faces.push([i, j, k]);
                    }
                }
            }
        }
        let d: Vec<V3> = faces.iter().map(|f| normalize(add(add(w[f[0]], w[f[1]]), w[f[2]]))).collect();
        let mut rhombi = Vec::with_capacity(30);
        for i in 0..12 {
            for j in i + 1..12 {
                if near(i, j) {
                    let fs: Vec<usize> =
                        (0..faces.len()).filter(|&f| faces[f].contains(&i) && faces[f].contains(&j)).collect();
                    rhombi.push((i, fs[0], j, fs[1]));
                }
            }
        }
        let f0 = faces[0];
        let cos_wd = dot(w[f0[0]], d[0]);
        let cos_far = d
            .iter()
            .map(|dd| dot(w[f0[0]], *dd).abs())
            .filter(|c| *c > 0.05)
            .fold(f64::MAX, f64::min);
        let (i, _, j, _) = rhombi[0];
        let m = normalize(add(w[i], w[j]));
        let cos_wm = dot(w[i], m);
        let cos_dm = dot(d[rhombi[0].1], m);
        IcoGeom { w, d, rhombi, cos_wd, cos_far, cos_wm, cos_dm }
    })
}

/// Octahedral ("jitterbug") mesh: vertices 0..12 = `(0, ±a, ±b)` slots, 12..20 = octant apexes.
fn jit_index(slot: usize, sa: f64, sb: f64) -> u16 {
    (slot * 4 + usize::from(sa < 0.0) * 2 + usize::from(sb < 0.0)) as u16
}

const OCTANTS: [[f64; 3]; 8] = [
    [1.0, 1.0, 1.0],
    [1.0, 1.0, -1.0],
    [1.0, -1.0, 1.0],
    [1.0, -1.0, -1.0],
    [-1.0, 1.0, 1.0],
    [-1.0, 1.0, -1.0],
    [-1.0, -1.0, 1.0],
    [-1.0, -1.0, -1.0],
];

fn jit_positions(r: f64, spike: f64, out: &mut Vec<V3>) {
    out.clear();
    let (a, b) = (r, 1.0);
    for slot in 0..3 {
        for (sa, sb) in [(1.0, 1.0), (1.0, -1.0), (-1.0, 1.0), (-1.0, -1.0)] {
            out.push(match slot {
                0 => [0.0, sa * a, sb * b],
                1 => [sa * a, sb * b, 0.0],
                _ => [sa * b, 0.0, sb * a],
            });
        }
    }
    for s in OCTANTS {
        let [p0, p1, p2] = jit_octant(s).map(|i| out[i as usize]);
        let c = mul(add(add(p0, p1), p2), 1.0 / 3.0);
        out.push(add(c, mul(sub(s, c), spike)));
    }
}

/// The three slot vertices of octant `s`.
fn jit_octant(s: [f64; 3]) -> [u16; 3] {
    [jit_index(0, s[1], s[2]), jit_index(1, s[0], s[1]), jit_index(2, s[0], s[2])]
}

fn jit_mesh() -> &'static Mesh {
    static M: OnceLock<Mesh> = OnceLock::new();
    M.get_or_init(|| {
        let mut tris = Vec::with_capacity(36);
        for (oi, s) in OCTANTS.iter().enumerate() {
            let [p0, p1, p2] = jit_octant(*s);
            let ap = (12 + oi) as u16;
            tris.extend([[p0, p1, ap], [p1, p2, ap], [p2, p0, ap]]);
        }
        for sx in [1.0, -1.0] {
            // Square at x = ±b: diagonal (b, 0, ±a), corners (a, ±b, 0).
            let (d0, d1) = (jit_index(2, sx, 1.0), jit_index(2, sx, -1.0));
            tris.push([d0, d1, jit_index(1, sx, 1.0)]);
            tris.push([d0, d1, jit_index(1, sx, -1.0)]);
            // Square at y = ±b: diagonal (±a, b, 0), corners (0, a, ±b).
            let (d0, d1) = (jit_index(1, 1.0, sx), jit_index(1, -1.0, sx));
            tris.push([d0, d1, jit_index(0, sx, 1.0)]);
            tris.push([d0, d1, jit_index(0, sx, -1.0)]);
            // Square at z = ±b: diagonal (0, ±a, b), corners (±b, 0, a).
            let (d0, d1) = (jit_index(0, 1.0, sx), jit_index(0, -1.0, sx));
            tris.push([d0, d1, jit_index(2, 1.0, sx)]);
            tris.push([d0, d1, jit_index(2, -1.0, sx)]);
        }
        let mut reference = Vec::new();
        jit_positions(0.5, 0.3, &mut reference);
        Mesh::new(20, tris, &reference)
    })
}

/// Icosahedral mesh: vertices 0..12 = `w`, 12..32 = `d`, 32..62 = rhombus centres `m`.
fn ico_positions(rw: f64, rd: f64, rm: f64, out: &mut Vec<V3>) {
    let g = ico_geom();
    out.clear();
    out.extend(g.w.iter().map(|v| mul(*v, rw)));
    out.extend(g.d.iter().map(|v| mul(*v, rd)));
    out.extend(g.rhombi.iter().map(|&(i, _, j, _)| mul(normalize(add(g.w[i], g.w[j])), rm)));
}

fn ico_mesh() -> &'static Mesh {
    static M: OnceLock<Mesh> = OnceLock::new();
    M.get_or_init(|| {
        let g = ico_geom();
        let mut tris = Vec::with_capacity(120);
        for (k, &(i, fa, j, fb)) in g.rhombi.iter().enumerate() {
            let (wi, wj, da, db, m) = (i as u16, j as u16, (12 + fa) as u16, (12 + fb) as u16, (32 + k) as u16);
            tris.extend([[wi, da, m], [da, wj, m], [wj, db, m], [db, wi, m]]);
        }
        let mut reference = Vec::new();
        ico_positions(1.0, 1.1, 0.9, &mut reference);
        Mesh::new(62, tris, &reference)
    })
}

// ---------------------------------------------------------------------------
// Keyframes + timeline
// ---------------------------------------------------------------------------

/// The named solids the morph cycle dwells on.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Solid {
    Octahedron,
    StellaOctangula,
    Cuboctahedron,
    Icosahedron,
    SmallStellatedDodecahedron,
    GreatDodecahedron,
    GreatStellatedDodecahedron,
    Dodecahedron,
}

#[cfg(test)]
impl Solid {
    pub const ALL: [Solid; 8] = [
        Solid::Octahedron,
        Solid::StellaOctangula,
        Solid::Cuboctahedron,
        Solid::Icosahedron,
        Solid::SmallStellatedDodecahedron,
        Solid::GreatDodecahedron,
        Solid::GreatStellatedDodecahedron,
        Solid::Dodecahedron,
    ];

    pub fn name(self) -> &'static str {
        match self {
            Solid::Octahedron => "octahedron",
            Solid::StellaOctangula => "stella octangula",
            Solid::Cuboctahedron => "cuboctahedron",
            Solid::Icosahedron => "icosahedron",
            Solid::SmallStellatedDodecahedron => "small stellated dodecahedron",
            Solid::GreatDodecahedron => "great dodecahedron",
            Solid::GreatStellatedDodecahedron => "great stellated dodecahedron",
            Solid::Dodecahedron => "dodecahedron",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Shape {
    /// Octahedral mesh: square-hole ratio `r = a / b`, spike height `t`.
    Jit { r: f64, t: f64 },
    /// Icosahedral mesh radii.
    Ico { rw: f64, rd: f64, rm: f64 },
}

/// A keyframe: shape on its mesh + displayed circumradius (object units).
#[derive(Debug, Clone, Copy, PartialEq)]
struct Key {
    solid: Solid,
    shape: Shape,
    radius: f64,
}

fn key(solid: Solid, icosahedral_mesh: bool) -> Key {
    let g = ico_geom();
    let s5 = 5f64.sqrt();
    // Dodecahedron with inradius 1: faces on the planes `ŵ·x = 1`; its vertices at 1 / cos_wd.
    let rd_dod = 1.0 / g.cos_wd;
    let (shape, radius) = match solid {
        Solid::Octahedron => (Shape::Jit { r: 0.0, t: 0.0 }, 1.0),
        Solid::StellaOctangula => (Shape::Jit { r: 0.0, t: 1.0 }, 1.3),
        Solid::Cuboctahedron => (Shape::Jit { r: 1.0, t: 0.0 }, 1.0),
        Solid::Icosahedron if !icosahedral_mesh => (Shape::Jit { r: 1.0 / PHI, t: 0.0 }, 1.0),
        Solid::Icosahedron => (Shape::Ico { rw: 1.0, rd: g.cos_wd, rm: g.cos_wm }, 1.0),
        // Tips at the 12 icosahedron points √5·ŵ, spikes on the 12 dodecahedron faces.
        Solid::SmallStellatedDodecahedron => (Shape::Ico { rw: s5, rd: rd_dod, rm: rd_dod * g.cos_dm }, 1.3),
        // Same 12 vertices, 20 triangular dimples down to the dodecahedron vertices.
        Solid::GreatDodecahedron => (Shape::Ico { rw: s5, rd: rd_dod, rm: s5 * g.cos_wm }, 1.12),
        // 20 triangular spikes on the icosahedron √5·ŵ, tips where three far planes meet.
        Solid::GreatStellatedDodecahedron => (Shape::Ico { rw: s5, rd: 1.0 / g.cos_far, rm: s5 * g.cos_wm }, 1.4),
        Solid::Dodecahedron => (Shape::Ico { rw: 1.0, rd: rd_dod, rm: rd_dod * g.cos_dm }, 1.0),
    };
    Key { solid, shape, radius }
}

/// `(seconds at the default speed, from, to)`; `from == to` is a dwell. Consecutive segments
/// share keys; the mesh swap happens between the two icosahedron dwells (identical shapes).
fn timeline() -> &'static [(f64, Key, Key)] {
    static T: OnceLock<Vec<(f64, Key, Key)>> = OnceLock::new();
    T.get_or_init(|| {
        use Solid::*;
        let j = |s| key(s, false);
        let i = |s| key(s, true);
        vec![
            (4.0, j(Octahedron), j(Octahedron)),
            (4.0, j(Octahedron), j(StellaOctangula)),
            (5.0, j(StellaOctangula), j(StellaOctangula)),
            (5.0, j(StellaOctangula), j(Cuboctahedron)),
            (2.0, j(Cuboctahedron), j(Cuboctahedron)),
            (3.5, j(Cuboctahedron), j(Icosahedron)),
            (2.5, j(Icosahedron), j(Icosahedron)),
            (2.5, i(Icosahedron), i(Icosahedron)),
            (5.0, i(Icosahedron), i(SmallStellatedDodecahedron)),
            (5.0, i(SmallStellatedDodecahedron), i(SmallStellatedDodecahedron)),
            (3.5, i(SmallStellatedDodecahedron), i(GreatDodecahedron)),
            (3.0, i(GreatDodecahedron), i(GreatDodecahedron)),
            (4.0, i(GreatDodecahedron), i(GreatStellatedDodecahedron)),
            (5.0, i(GreatStellatedDodecahedron), i(GreatStellatedDodecahedron)),
            (5.0, i(GreatStellatedDodecahedron), i(Dodecahedron)),
            (5.0, i(Dodecahedron), i(Dodecahedron)),
            (4.0, i(Dodecahedron), i(Icosahedron)),
            (1.5, i(Icosahedron), i(Icosahedron)),
            (1.5, j(Icosahedron), j(Icosahedron)),
            (5.0, j(Icosahedron), j(Octahedron)),
        ]
    })
}

/// Cosine ease-in-out (`0 → 1`, zero velocity at both ends).
fn ease(x: f64) -> f64 {
    0.5 - 0.5 * (std::f64::consts::PI * x.clamp(0.0, 1.0)).cos()
}

/// Shape at cycle position `u ∈ [0, 1)`: `(shape, radius, dwell solid if resting on one)`.
fn shape_at(u: f64) -> (Shape, f64, Option<Solid>) {
    let tl = timeline();
    let total: f64 = tl.iter().map(|s| s.0).sum();
    let mut t = u.rem_euclid(1.0) * total;
    for &(secs, from, to) in tl {
        if t < secs {
            let e = ease(t / secs);
            if from == to {
                return (from.shape, from.radius, Some(from.solid));
            }
            let shape = match (from.shape, to.shape) {
                (Shape::Jit { r: r0, t: t0 }, Shape::Jit { r: r1, t: t1 }) => Shape::Jit {
                    r: lerp(r0, r1, e),
                    // Spikes retract before the squares open (and grow back after they close).
                    t: lerp(t0, t1, e),
                },
                (Shape::Ico { rw: a0, rd: b0, rm: c0 }, Shape::Ico { rw: a1, rd: b1, rm: c1 }) => {
                    Shape::Ico { rw: lerp(a0, a1, e), rd: lerp(b0, b1, e), rm: lerp(c0, c1, e) }
                }
                _ => unreachable!("timeline segments never cross meshes"),
            };
            return (shape, lerp(from.radius, to.radius, e), None);
        }
        t -= secs;
    }
    let last = tl[tl.len() - 1].2;
    (last.shape, last.radius, None)
}

fn cycle_pos(phase: f32) -> f64 {
    (f64::from(phase) / CYCLE).rem_euclid(1.0)
}

/// Vertex positions (normalised to the shape's display circumradius) + the mesh they belong to.
fn build_shape(shape: Shape, radius: f64, out: &mut Vec<V3>) -> &'static Mesh {
    let mesh = match shape {
        Shape::Jit { r, t } => {
            jit_positions(r, t, out);
            jit_mesh()
        }
        Shape::Ico { rw, rd, rm } => {
            ico_positions(rw, rd, rm, out);
            ico_mesh()
        }
    };
    let maxr = out.iter().map(|p| len(*p)).fold(0.0, f64::max);
    if maxr > 0.0 {
        let s = radius / maxr;
        for p in out.iter_mut() {
            *p = mul(*p, s);
        }
    }
    mesh
}

/// Object rotation at `phase`: three incommensurate whole-turn rates per 1000-unit wrap.
fn rotation(phase: f64, turns: [f64; 3], tilt: [f64; 3]) -> [[f64; 3]; 3] {
    let tau = std::f64::consts::TAU;
    let wrap = phase.rem_euclid(PHASE_WRAP) / PHASE_WRAP;
    let (a, b, c) = (tau * turns[0] * wrap + tilt[0], tau * turns[1] * wrap + tilt[1], tau * turns[2] * wrap + tilt[2]);
    let (sa, ca) = a.sin_cos();
    let (sb, cb) = b.sin_cos();
    let (sc, cc) = c.sin_cos();
    let ry = [[ca, 0.0, sa], [0.0, 1.0, 0.0], [-sa, 0.0, ca]];
    let rx = [[1.0, 0.0, 0.0], [0.0, cb, -sb], [0.0, sb, cb]];
    let rz = [[cc, -sc, 0.0], [sc, cc, 0.0], [0.0, 0.0, 1.0]];
    mat_mul(mat_mul(rx, ry), rz)
}

fn mat_mul(a: [[f64; 3]; 3], b: [[f64; 3]; 3]) -> [[f64; 3]; 3] {
    let mut o = [[0.0; 3]; 3];
    for (i, row) in o.iter_mut().enumerate() {
        for (j, v) in row.iter_mut().enumerate() {
            *v = (0..3).map(|k| a[i][k] * b[k][j]).sum();
        }
    }
    o
}

fn mat_apply(m: &[[f64; 3]; 3], p: V3) -> V3 {
    [dot(m[0], p), dot(m[1], p), dot(m[2], p)]
}

// ---------------------------------------------------------------------------
// Frame preparation (single-threaded, tiny) + band rasterisation (pool)
// ---------------------------------------------------------------------------

/// One screen-space triangle: vertices, `1/z` plane, packed colour.
struct RTri {
    p: [[f32; 2]; 3],
    y0: f32,
    y1: f32,
    /// `iz(x, y) = a·x + b·y + c` with `iz = CAM_DIST / z` (bigger = nearer).
    a: f32,
    b: f32,
    c: f32,
    col: u32,
}

/// One anti-aliased, z-tested additive line segment.
struct RLine {
    x0: f32,
    y0: f32,
    x1: f32,
    y1: f32,
    iz0: f32,
    iz1: f32,
    /// Core colour × strength (0..255 scale).
    core: [f32; 3],
    /// Glow colour × strength.
    glow: [f32; 3],
    /// Multiplier when the segment is hidden behind a facet (0 = invisible).
    hidden: f32,
    /// Polyline piece: pixels past the end point belong to the next piece (no double-lit joints).
    open_end: bool,
}

struct Frame {
    tris: Vec<RTri>,
    lines: Vec<RLine>,
    /// Core half-width and glow radius (px).
    hw: f32,
    glow_r: f32,
    /// Silhouette ring of the cage sphere: centre, radius, half-width, colour.
    ring: (f32, f32, f32, f32, [f32; 3]),
}

#[derive(Debug, Clone, Copy, PartialEq)]
struct View {
    cx: f64,
    cy: f64,
    /// Focal length in px.
    f: f64,
    /// Device pixel scale (1 at 1080p, 2 at 4K).
    px: f64,
}

impl View {
    fn new(w: u32, h: u32) -> Self {
        let (wf, hf) = (f64::from(w), f64::from(h));
        let unit = 0.19 * hf.min(wf * 0.9);
        Self { cx: wf * 0.54, cy: hf * 0.50, f: unit * CAM_DIST, px: (hf / 1080.0).max(0.5) }
    }

    /// Screen position + `iz` of a view-space point.
    fn project(&self, p: V3) -> (f64, f64, f64) {
        let z = p[2] + CAM_DIST;
        (self.cx + self.f * p[0] / z, self.cy - self.f * p[1] / z, CAM_DIST / z)
    }

    /// Projected radius of the cage sphere's silhouette.
    fn cage_px(&self) -> f64 {
        self.f * CAGE_R / (CAM_DIST * CAM_DIST - CAGE_R * CAGE_R).sqrt()
    }

    fn glow_r(&self) -> f64 {
        5.0 * self.px
    }

    /// The fixed region every frame draws into: cage silhouette + glow margin, clipped.
    fn region(&self, w: u32, h: u32) -> DirtyRect {
        let r = self.cage_px() + self.glow_r() + 3.0 * self.px + 2.0;
        DirtyRect {
            x0: ((self.cx - r).floor() as i32).clamp(0, w as i32),
            y0: ((self.cy - r).floor() as i32).clamp(0, h as i32),
            x1: ((self.cx + r).ceil() as i32).clamp(0, w as i32),
            y1: ((self.cy + r).ceil() as i32).clamp(0, h as i32),
        }
    }
}

const BAYER4: [[u8; 4]; 4] = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]];

/// Backdrop: `#060910` at the rim of the glow → `#0d1726` at the crystal's centre, as a
/// 1024-entry Q8 lookup over the squared normalised distance (no sqrt per pixel).
struct Backdrop {
    cx2: i64,
    cy2: i64,
    /// Glow radius² in doubled-coordinate units.
    rg2: i64,
    lut: Vec<[u16; 3]>,
}

impl Backdrop {
    fn new(w: u32, h: u32, view: &View) -> Self {
        let rg = 0.70 * f64::from(w.max(h)).max(1.0);
        let outer = [6.0, 9.0, 16.0];
        let center = [13.0, 23.0, 38.0];
        let lut = (0..=1024)
            .map(|i| {
                let t2 = f64::from(i) / 1024.0;
                let s = (1.0 - t2).powi(2);
                let c = |k: usize| ((outer[k] + (center[k] - outer[k]) * s) * 256.0).round() as u16;
                [c(0), c(1), c(2)]
            })
            .collect();
        Self {
            cx2: (view.cx * 2.0).round() as i64,
            cy2: (view.cy * 2.0).round() as i64,
            rg2: ((rg * 2.0) * (rg * 2.0)) as i64,
            lut,
        }
    }

    #[inline]
    fn px(&self, x: usize, y: usize) -> u32 {
        let dx = (x as i64) * 2 + 1 - self.cx2;
        let dy = (y as i64) * 2 + 1 - self.cy2;
        let idx = (((dx * dx + dy * dy) * 1024) / self.rg2).min(1024) as usize;
        let c = self.lut[idx];
        let d = u32::from(BAYER4[y & 3][x & 3]) * 16 + 8;
        let ch = |v: u16| ((u32::from(v) + d) >> 8).min(255);
        0xFF00_0000 | (ch(c[0]) << 16) | (ch(c[1]) << 8) | ch(c[2])
    }
}

pub struct PolyhedraEngine {
    size: (u32, u32),
    view: Option<View>,
    backdrop: Option<Backdrop>,
    /// Fixed drawing region for the current size.
    region: DirtyRect,
    /// Cached backdrop pixels of `region` (row-major, region width).
    bg_region: Vec<u32>,
    /// `1/z` depth buffer over `region` (0 = empty).
    zbuf: Vec<f32>,
    /// Region of the frame the surface holds.
    prev_region: Option<DirtyRect>,
    verts: Vec<V3>,
}

impl Default for PolyhedraEngine {
    fn default() -> Self {
        Self::new()
    }
}

impl PolyhedraEngine {
    pub fn new() -> Self {
        Self {
            size: (0, 0),
            view: None,
            backdrop: None,
            region: DirtyRect { x0: 0, y0: 0, x1: 0, y1: 0 },
            bg_region: Vec::new(),
            zbuf: Vec::new(),
            prev_region: None,
            verts: Vec::new(),
        }
    }

    fn ensure_size(&mut self, w: u32, h: u32) {
        if self.size == (w, h) && self.view.is_some() {
            return;
        }
        let view = View::new(w, h);
        let bd = Backdrop::new(w, h, &view);
        let r = view.region(w, h);
        let rw = (r.x1 - r.x0).max(0) as usize;
        let rh = (r.y1 - r.y0).max(0) as usize;
        let mut bg = vec![0u32; rw * rh];
        for (dy, row) in bg.chunks_exact_mut(rw.max(1)).take(rh).enumerate() {
            for (dx, px) in row.iter_mut().enumerate() {
                *px = bd.px(r.x0 as usize + dx, r.y0 as usize + dy);
            }
        }
        self.size = (w, h);
        self.view = Some(view);
        self.backdrop = Some(bd);
        self.region = r;
        self.bg_region = bg;
        self.zbuf = vec![0.0; rw * rh];
        self.prev_region = None;
    }

    /// Render a full frame into BGRA32.
    pub fn render_bgra(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32) {
        let _ = self.render_bgra_dirty(dst, w, h, phase, false);
    }

    /// Render a frame. With `incremental` (the surface still holds this engine's previous frame,
    /// untouched apart from the same icon overlay) only the crystal's region is restored from the
    /// cached backdrop and redrawn (`LiveDirty::Rects`, one rectangle = previous ∪ current region);
    /// otherwise the whole frame (`Full`).
    pub fn render_bgra_dirty(&mut self, dst: &mut [u8], w: u32, h: u32, phase: f32, incremental: bool) -> LiveDirty {
        let iw = w as usize;
        let ih = h as usize;
        if iw == 0 || ih == 0 || dst.len() < iw * ih * 4 {
            return LiveDirty::Full;
        }
        self.ensure_size(w, h);
        let stride = iw * 4;
        let pool = live_pool();
        let incremental = incremental && self.prev_region == Some(self.region);

        if !incremental {
            // Whole backdrop from the gradient function (bit-identical to the region cache).
            let parts = if ih < 256 { 1 } else { pool.workers() };
            let per = ih.div_ceil(parts);
            let spans: Vec<(usize, usize)> = (0..parts).map(|i| (i * per, ((i + 1) * per).min(ih))).collect();
            let bd = self.backdrop.as_ref().expect("backdrop");
            let jobs = split_rows(&mut dst[..ih * stride], stride, &spans);
            let job = |i: usize| {
                let mut g = lock(&jobs[i]);
                let (y0, _, ref mut chunk) = *g;
                for (dy, row) in chunk.chunks_exact_mut(stride).enumerate() {
                    for (x, px) in row.chunks_exact_mut(4).enumerate() {
                        px.copy_from_slice(&bd.px(x, y0 + dy).to_le_bytes());
                    }
                }
            };
            pool.run(jobs.len(), &job);
        }

        let region = self.region;
        if !region.is_empty() {
            let frame = self.prepare(phase);
            self.raster(dst, stride, &frame);
        }
        self.prev_region = Some(region);
        if incremental {
            LiveDirty::Rects(if region.is_empty() { Vec::new() } else { vec![region] })
        } else {
            LiveDirty::Full
        }
    }

    /// Geometry, transform, shading and projection of one frame.
    fn prepare(&mut self, phase: f32) -> Frame {
        let view = self.view.expect("view");
        let (shape, radius, _) = shape_at(cycle_pos(phase));
        let mut verts = std::mem::take(&mut self.verts);
        let mesh = build_shape(shape, radius, &mut verts);
        let ph = f64::from(phase);
        let rot = rotation(ph, [47.0, 29.0, 11.0], [0.35, 0.55, 0.2]);
        let vv: Vec<V3> = verts.iter().map(|p| mat_apply(&rot, *p)).collect();
        let proj: Vec<(f64, f64, f64)> = vv.iter().map(|p| view.project(*p)).collect();
        debug_assert_eq!(vv.len(), mesh.nverts);

        // Face normals (view space, mesh winding = outward) and validity.
        let normals: Vec<Option<V3>> = mesh
            .tris
            .iter()
            .map(|t| {
                let (a, b, c) = (vv[t[0] as usize], vv[t[1] as usize], vv[t[2] as usize]);
                let n = cross(sub(b, a), sub(c, a));
                let l = len(n);
                (l > 1e-10).then(|| mul(n, 1.0 / l))
            })
            .collect();

        let cam = [0.0, 0.0, -CAM_DIST];
        let key = normalize([-0.55, 0.65, -0.55]);
        let fill = normalize([0.75, -0.25, -0.45]);
        let back = normalize([0.25, 0.45, 1.0]);
        let mut tris = Vec::with_capacity(mesh.tris.len());
        for (t, n) in mesh.tris.iter().zip(&normals) {
            let Some(n) = *n else { continue };
            let (pa, pb, pc) = (proj[t[0] as usize], proj[t[1] as usize], proj[t[2] as usize]);
            let (x0, y0, z0) = pa;
            let (x1, y1, z1) = pb;
            let (x2, y2, z2) = pc;
            let den = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
            if den.abs() < 1e-7 {
                continue;
            }
            let a = ((z1 - z0) * (y2 - y0) - (z2 - z0) * (y1 - y0)) / den;
            let b = ((x1 - x0) * (z2 - z0) - (x2 - x0) * (z1 - z0)) / den;
            let c = z0 - a * x0 - b * y0;
            let centre = mul(add(add(vv[t[0] as usize], vv[t[1] as usize]), vv[t[2] as usize]), 1.0 / 3.0);
            let v = normalize(sub(cam, centre));
            let n = if dot(n, v) < 0.0 { mul(n, -1.0) } else { n };
            let col = shade(n, v, key, fill, back);
            tris.push(RTri {
                p: [[x0 as f32, y0 as f32], [x1 as f32, y1 as f32], [x2 as f32, y2 as f32]],
                y0: y0.min(y1).min(y2) as f32,
                y1: y0.max(y1).max(y2) as f32,
                a: a as f32,
                b: b as f32,
                c: c as f32,
                col,
            });
        }

        let mut lines = Vec::with_capacity(mesh.edges.len() + 160);
        // Cage first (drawn beneath the crystal's own edges): two great circles turning on their
        // own slow axes, like the rings of an armillary sphere.
        let cage_rot = rotation(ph, [-13.0, 7.0, 5.0], [1.1, 0.4, 0.0]);
        for (k, tilt) in [(0usize, 0.0f64), (1, std::f64::consts::FRAC_PI_2)] {
            let segs = 96;
            let pt = |i: usize| -> (f64, f64, f64) {
                let a = std::f64::consts::TAU * i as f64 / segs as f64;
                let (s, c) = a.sin_cos();
                let p = if k == 0 { [c * CAGE_R, 0.0, s * CAGE_R] } else { [0.0, c * CAGE_R, s * CAGE_R] };
                let tilted = mat_apply(&rotation(0.0, [0.0; 3], [tilt * 0.5, 0.3, 0.0]), p);
                view.project(mat_apply(&cage_rot, tilted))
            };
            let mut prev = pt(0);
            for i in 1..=segs {
                let cur = pt(i);
                lines.push(RLine {
                    x0: prev.0 as f32,
                    y0: prev.1 as f32,
                    x1: cur.0 as f32,
                    y1: cur.1 as f32,
                    iz0: prev.2 as f32,
                    iz1: cur.2 as f32,
                    core: [30.0, 70.0, 105.0],
                    glow: [0.0; 3],
                    hidden: 0.25,
                    open_end: true,
                });
                prev = cur;
            }
        }

        // Crystal edges: every fold of the surface, weighted by how sharp it is (flat internal
        // splits fade out, so subdivisions never show and creases fade in continuously).
        let accent = [0.0f32, 200.0, 255.0];
        let core_col = [150.0f32, 232.0, 255.0];
        for e in &mesh.edges {
            let n0 = normals[e.f0 as usize];
            let n1 = if e.f1 == u16::MAX { None } else { normals[e.f1 as usize] };
            let crease = match (n0, n1) {
                (Some(a), Some(b)) => smoothstep(0.0006, 0.02, 1.0 - dot(a, b)),
                (Some(_), None) | (None, Some(_)) => 1.0,
                (None, None) => 0.0,
            } as f32;
            if crease <= 0.002 {
                continue;
            }
            let (pa, pb) = (proj[e.a as usize], proj[e.b as usize]);
            if (pa.0 - pb.0).abs() + (pa.1 - pb.1).abs() < 0.05 {
                continue;
            }
            lines.push(RLine {
                x0: pa.0 as f32,
                y0: pa.1 as f32,
                x1: pb.0 as f32,
                y1: pb.1 as f32,
                iz0: pa.2 as f32,
                iz1: pb.2 as f32,
                core: core_col.map(|c| c * 0.95 * crease),
                glow: accent.map(|c| c * 0.42 * crease),
                hidden: 0.13,
                open_end: false,
            });
        }
        self.verts = verts;
        let cage = view.cage_px() as f32;
        Frame {
            tris,
            lines,
            hw: (0.6 * view.px) as f32,
            glow_r: view.glow_r() as f32,
            ring: (view.cx as f32, view.cy as f32, cage, (0.5 * view.px) as f32, [26.0, 52.0, 80.0]),
        }
    }

    /// Restore the region's backdrop and draw `frame` into it, in row bands on the live pool.
    fn raster(&mut self, dst: &mut [u8], stride: usize, frame: &Frame) {
        let r = self.region;
        let (rx0, rx1) = (r.x0 as usize, r.x1 as usize);
        let (ry0, ry1) = (r.y0 as usize, r.y1 as usize);
        let rw = rx1 - rx0;
        let rh = ry1 - ry0;
        let pool = live_pool();
        let parts = if rh < 64 { 1 } else { (pool.workers() * 2).min(rh.div_ceil(16)) };
        let per = rh.div_ceil(parts);
        let spans: Vec<(usize, usize)> = (0..parts)
            .map(|i| (ry0 + i * per, (ry0 + (i + 1) * per).min(ry1)))
            .filter(|s| s.0 < s.1)
            .collect();
        let rows = split_rows(&mut dst[..ry1 * stride], stride, &spans);
        let mut zrest: &mut [f32] = &mut self.zbuf[..rw * rh];
        let mut zchunks = Vec::with_capacity(spans.len());
        for &(a, b) in &spans {
            let (head, tail) = std::mem::take(&mut zrest).split_at_mut((b - a) * rw);
            zchunks.push(Mutex::new(head));
            zrest = tail;
        }
        let bg = &self.bg_region;
        let job = |i: usize| {
            let mut rg = lock(&rows[i]);
            let (y0, y1, ref mut chunk) = *rg;
            let mut zg = lock(&zchunks[i]);
            let band = Band { y0, y1, x0: rx0, x1: rx1, stride, rows: chunk, z: &mut zg };
            draw_band(band, &bg[(y0 - ry0) * rw..(y1 - ry0) * rw], frame);
        };
        pool.run(rows.len(), &job);
    }
}

#[cfg(test)]
impl PolyhedraEngine {
    /// The solid the cycle is resting on at `phase` (`None` mid-morph).
    pub fn solid_at(phase: f32) -> Option<Solid> {
        shape_at(cycle_pos(phase)).2
    }

    /// A phase in the middle of the (last) dwell on `solid`.
    pub fn phase_of(solid: Solid) -> f32 {
        let tl = timeline();
        let total: f64 = tl.iter().map(|s| s.0).sum();
        let mut t = 0.0;
        let mut best = 0.0;
        for &(secs, from, to) in tl {
            if from == to && from.solid == solid {
                best = t + secs * 0.5;
            }
            t += secs;
        }
        (best / total * CYCLE) as f32
    }

    /// Screen region every frame of this size is drawn into.
    pub fn region_for(w: u32, h: u32) -> DirtyRect {
        View::new(w, h).region(w, h)
    }
}

fn smoothstep(e0: f64, e1: f64, x: f64) -> f64 {
    let t = ((x - e0) / (e1 - e0)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

/// Faceted titanium: dark base lit by a key light, violet fill, cyan fresnel rim, warm back rim
/// and a sharp specular glint.
fn shade(n: V3, v: V3, key: V3, fill: V3, back: V3) -> u32 {
    let dark = [17.0, 28.0, 46.0];
    let light = [31.0, 51.0, 82.0];
    let d1 = dot(n, key).max(0.0);
    let d2 = dot(n, fill).max(0.0);
    let h = normalize(add(key, v));
    let spec = dot(n, h).max(0.0).powi(64) * 0.16;
    let fres = (1.0 - dot(n, v).clamp(0.0, 1.0)).powi(3);
    let rim = dot(n, back).max(0.0).powi(2);
    let mut c = [0.0; 3];
    for k in 0..3 {
        let base = dark[k] + (light[k] - dark[k]) * d1;
        let lit = base * (0.75 + 0.9 * d1);
        let spec_c = [200.0, 228.0, 255.0][k];
        let cyan = [0.0, 200.0, 255.0][k];
        let gold = [255.0, 186.0, 92.0][k];
        let violet = [112.0, 82.0, 210.0][k];
        c[k] = lit + spec_c * spec + cyan * fres * 0.20 + gold * rim * 0.09 + violet * d2 * 0.10;
    }
    let ch = |v: f64| (v.round().clamp(0.0, 255.0)) as u32;
    0xFF00_0000 | (ch(c[0]) << 16) | (ch(c[1]) << 8) | ch(c[2])
}

/// One horizontal band `[y0, y1)` × region columns `[x0, x1)`: its surface rows (full stride,
/// starting at row `y0`) and its depth rows (region width).
struct Band<'a> {
    y0: usize,
    y1: usize,
    x0: usize,
    x1: usize,
    stride: usize,
    rows: &'a mut [u8],
    z: &'a mut [f32],
}

impl Band<'_> {
    #[inline]
    fn add_px(&mut self, x: usize, y: usize, rgb: [f32; 3], a: f32) {
        let off = (y - self.y0) * self.stride + x * 4;
        let px = &mut self.rows[off..off + 3];
        // BGRA byte order.
        for (k, ch) in [2usize, 1, 0].into_iter().enumerate() {
            let v = f32::from(px[k]) + rgb[ch] * a;
            px[k] = v.min(255.0) as u8;
        }
    }
}

fn draw_band(mut b: Band<'_>, bg: &[u32], frame: &Frame) {
    let rw = b.x1 - b.x0;
    // 1. Backdrop restore + depth clear.
    for y in b.y0..b.y1 {
        let off = (y - b.y0) * b.stride + b.x0 * 4;
        let src = &bg[(y - b.y0) * rw..(y - b.y0 + 1) * rw];
        for (d, s) in b.rows[off..off + rw * 4].chunks_exact_mut(4).zip(src) {
            d.copy_from_slice(&s.to_le_bytes());
        }
    }
    b.z.fill(0.0);

    // 2. Cage silhouette ring (behind everything; the crystal never reaches it).
    {
        let (cx, cy, rr, hw, col) = frame.ring;
        let outer = rr + hw + 1.0;
        let inner = (rr - hw - 1.0).max(0.0);
        for y in b.y0..b.y1 {
            let dy = y as f32 + 0.5 - cy;
            if dy.abs() >= outer {
                continue;
            }
            let xo = (outer * outer - dy * dy).sqrt();
            let xi = if dy.abs() < inner { (inner * inner - dy * dy).sqrt() } else { 0.0 };
            for (lo, hi) in [(cx - xo, cx - xi), (cx + xi, cx + xo)] {
                let xa = ((lo - 0.5).floor().max(b.x0 as f32)) as usize;
                let xb = ((hi + 0.5).ceil().min(b.x1 as f32)) as usize;
                for x in xa..xb {
                    let dx = x as f32 + 0.5 - cx;
                    let d = (dx * dx + dy * dy).sqrt();
                    let a = (hw + 0.5 - (d - rr).abs()).clamp(0.0, 1.0);
                    if a > 0.0 {
                        b.add_px(x, y, col, a);
                    }
                }
            }
        }
    }

    // 3. Facets: exact scanline spans at pixel centres, depth-tested in `1/z`.
    for t in &frame.tris {
        let ya = ((t.y0 - 0.5).ceil().max(b.y0 as f32)) as usize;
        let yb = ((t.y1 - 0.5).ceil().min(b.y1 as f32)).max(0.0) as usize;
        for y in ya..yb.max(ya) {
            let yc = y as f32 + 0.5;
            let mut xl = f32::MAX;
            let mut xr = f32::MIN;
            for k in 0..3 {
                let (p, q) = (t.p[k], t.p[(k + 1) % 3]);
                if (p[1] <= yc && yc < q[1]) || (q[1] <= yc && yc < p[1]) {
                    let x = p[0] + (yc - p[1]) * (q[0] - p[0]) / (q[1] - p[1]);
                    xl = xl.min(x);
                    xr = xr.max(x);
                }
            }
            if xl > xr {
                continue;
            }
            let xa = ((xl - 0.5).ceil().max(b.x0 as f32)) as usize;
            let xb = ((xr - 0.5).ceil().min(b.x1 as f32)).max(0.0) as usize;
            if xa >= xb {
                continue;
            }
            let zrow = (y - b.y0) * rw;
            let prow = (y - b.y0) * b.stride;
            let bytes = t.col.to_le_bytes();
            for x in xa..xb {
                let iz = t.a * (x as f32 + 0.5) + t.b * yc + t.c;
                let zp = &mut b.z[zrow + x - b.x0];
                if iz > *zp {
                    *zp = iz;
                    b.rows[prow + x * 4..prow + x * 4 + 4].copy_from_slice(&bytes);
                }
            }
        }
    }

    // 4. Lines: anti-aliased core + soft glow, z-tested against the facets.
    let hw = frame.hw;
    for l in &frame.lines {
        let has_glow = l.glow.iter().any(|c| *c > 0.0);
        let reach = if has_glow { frame.glow_r.max(hw + 1.0) } else { hw + 1.0 };
        let (minx, maxx) = (l.x0.min(l.x1) - reach, l.x0.max(l.x1) + reach);
        let (miny, maxy) = (l.y0.min(l.y1) - reach, l.y0.max(l.y1) + reach);
        if maxy < b.y0 as f32 || miny >= b.y1 as f32 || maxx < b.x0 as f32 || minx >= b.x1 as f32 {
            continue;
        }
        let (dx, dy) = (l.x1 - l.x0, l.y1 - l.y0);
        let len2 = dx * dx + dy * dy;
        if len2 < 1e-6 {
            continue;
        }
        let seg_len = len2.sqrt();
        let ya = ((miny - 0.5).floor().max(b.y0 as f32)) as usize;
        let yb = ((maxy + 0.5).ceil().min(b.y1 as f32)).max(0.0) as usize;
        for y in ya..yb.max(ya) {
            let yc = y as f32 + 0.5;
            let (mut lo, mut hi) = (minx, maxx);
            if dy.abs() > 1e-3 {
                let xl = l.x0 + (yc - l.y0) * dx / dy;
                let half = reach * seg_len / dy.abs();
                lo = lo.max(xl - half);
                hi = hi.min(xl + half);
            }
            let xa = ((lo - 0.5).floor().max(b.x0 as f32)) as usize;
            let xb = ((hi + 0.5).ceil().min(b.x1 as f32)).max(0.0) as usize;
            for x in xa..xb.max(xa) {
                let xc = x as f32 + 0.5;
                let t_raw = ((xc - l.x0) * dx + (yc - l.y0) * dy) / len2;
                if l.open_end && t_raw >= 1.0 {
                    continue;
                }
                let t = t_raw.clamp(0.0, 1.0);
                let (ex, ey) = (xc - (l.x0 + dx * t), yc - (l.y0 + dy * t));
                let d = (ex * ex + ey * ey).sqrt();
                if d >= reach {
                    continue;
                }
                let core = (hw + 0.5 - d).clamp(0.0, 1.0);
                let glow = if has_glow {
                    let g = 1.0 - d / frame.glow_r;
                    g * g
                } else {
                    0.0
                };
                if core <= 0.0 && glow <= 0.0 {
                    continue;
                }
                let iz = l.iz0 + (l.iz1 - l.iz0) * t;
                let zb = b.z[(y - b.y0) * rw + x - b.x0];
                let vis = if iz >= zb * 0.993 { 1.0 } else { l.hidden };
                if vis <= 0.0 {
                    continue;
                }
                let g = if vis < 1.0 { 0.0 } else { glow };
                let rgb = [
                    l.core[0] * core + l.glow[0] * g,
                    l.core[1] * core + l.glow[1] * g,
                    l.core[2] * core + l.glow[2] * g,
                ];
                b.add_px(x, y, rgb, vis);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Non-degenerate triangles of a keyframe (positions normalised for display).
    fn keyframe_tris(solid: Solid, ico: bool) -> Vec<[V3; 3]> {
        let k = key(solid, ico);
        let mut v = Vec::new();
        let mesh = build_shape(k.shape, k.radius, &mut v);
        assert_eq!(v.len(), mesh.nverts);
        assert!(v.iter().all(|p| p.iter().all(|c| c.is_finite())), "{solid:?}: finite vertices");
        mesh.tris
            .iter()
            .map(|t| t.map(|i| v[i as usize]))
            .filter(|[a, b, c]| len(cross(sub(*b, *a), sub(*c, *a))) > 1e-9)
            .collect()
    }

    /// Distinct face planes `(unit normal, distance)` of the visible surface; every non-degenerate
    /// triangle must lie exactly (1e-9) on one of them.
    fn planes(tris: &[[V3; 3]]) -> Vec<(V3, f64)> {
        let mut out: Vec<(V3, f64)> = Vec::new();
        for [a, b, c] in tris {
            let mut n = normalize(cross(sub(*b, *a), sub(*c, *a)));
            let mut d = dot(n, *a);
            if d < 0.0 {
                n = mul(n, -1.0);
                d = -d;
            }
            assert!((dot(n, *b) - d).abs() < 1e-9 && (dot(n, *c) - d).abs() < 1e-9);
            if !out.iter().any(|(m, e)| dot(*m, n) > 1.0 - 1e-9 && (e - d).abs() < 1e-9) {
                out.push((n, d));
            }
        }
        out
    }

    fn verts_of(tris: &[[V3; 3]]) -> Vec<V3> {
        let mut out: Vec<V3> = Vec::new();
        for t in tris {
            for p in t {
                if !out.iter().any(|q| len(sub(*p, *q)) < 1e-9) {
                    out.push(*p);
                }
            }
        }
        out
    }

    #[test]
    fn meshes_are_closed_two_manifolds() {
        for (name, mesh) in [("octahedral", jit_mesh()), ("icosahedral", ico_mesh())] {
            assert!(mesh.edges.iter().all(|e| e.f1 != u16::MAX), "{name}: every edge has two faces");
            // Euler characteristic of a sphere.
            let chi = mesh.nverts as i64 - mesh.edges.len() as i64 + mesh.tris.len() as i64;
            assert_eq!(chi, 2, "{name}: V - E + F = 2");
        }
        let g = ico_geom();
        assert_eq!((g.w.len(), g.d.len(), g.rhombi.len()), (12, 20, 30));
    }

    #[test]
    fn keyframes_are_the_exact_solids() {
        let g = ico_geom();
        let (diag, axes): (Vec<V3>, Vec<V3>) = (
            OCTANTS.iter().map(|s| normalize(*s)).collect(),
            vec![[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        );
        let on = |n: V3, dirs: &[V3]| dirs.iter().any(|d| dot(n, *d).abs() > 1.0 - 1e-9);
        // (solid, mesh, face planes, visible vertices, plane normals drawn from)
        let cases: [(Solid, bool, usize, usize, &[V3]); 9] = [
            // Flat octant faces keep their (centred) apex vertex: 6 + 8, 12 + 8.
            (Solid::Octahedron, false, 8, 6 + 8, &diag),
            (Solid::StellaOctangula, false, 8, 6 + 8, &diag),
            (Solid::Cuboctahedron, false, 14, 12 + 8, &[]),
            (Solid::Icosahedron, false, 20, 12 + 8, &g.d),
            (Solid::Icosahedron, true, 20, 12 + 20 + 30, &g.d),
            (Solid::SmallStellatedDodecahedron, true, 12, 12 + 20 + 30, &g.w),
            (Solid::GreatDodecahedron, true, 12, 12 + 20 + 30, &g.w),
            (Solid::GreatStellatedDodecahedron, true, 12, 12 + 20 + 30, &g.w),
            (Solid::Dodecahedron, true, 12, 12 + 20 + 30, &g.w),
        ];
        for (solid, ico, nplanes, nverts, dirs) in cases {
            let tris = keyframe_tris(solid, ico);
            let pl = planes(&tris);
            assert_eq!(pl.len(), nplanes, "{solid:?} (ico mesh {ico}): face planes");
            if solid == Solid::Cuboctahedron {
                assert!(pl.iter().all(|(n, _)| on(*n, &diag) || on(*n, &axes)));
            } else {
                assert!(pl.iter().all(|(n, _)| on(*n, dirs)), "{solid:?}: plane normals");
                // Regular solids and Kepler–Poinsot stars: all faces at one distance.
                assert!(pl.iter().all(|(_, d)| (d - pl[0].1).abs() < 1e-9), "{solid:?}: equal plane distances");
            }
            let vs = verts_of(&tris);
            assert_eq!(vs.len(), nverts, "{solid:?} (ico mesh {ico}): mesh vertices in use");
            let k = key(solid, ico);
            let maxr = vs.iter().map(|p| len(*p)).fold(0.0, f64::max);
            assert!((maxr - k.radius).abs() < 1e-9, "{solid:?}: normalised circumradius");
        }

        // Equilateral icosahedron at r = 1/φ; regular octahedron / stella tips.
        let ico: Vec<V3> = verts_of(&keyframe_tris(Solid::Icosahedron, false))
            .into_iter()
            .filter(|p| (len(*p) - 1.0).abs() < 1e-9)
            .collect();
        let dists: Vec<f64> =
            (0..12).flat_map(|i| (i + 1..12).map(move |j| (i, j))).map(|(i, j)| len(sub(ico[i], ico[j]))).collect();
        let e0 = dists.iter().copied().fold(f64::MAX, f64::min);
        assert_eq!(dists.iter().filter(|d| (*d - e0).abs() < 1e-9).count(), 30, "icosahedron: 30 equal edges");
        // Edge / circumradius of the regular icosahedron = 4 / √(10 + 2√5).
        assert!((e0 - 4.0 / (10.0 + 2.0 * 5f64.sqrt()).sqrt()).abs() < 1e-9);
        let stella = verts_of(&keyframe_tris(Solid::StellaOctangula, false));
        let tips = stella.iter().filter(|p| (len(**p) - 1.3).abs() < 1e-9).count();
        assert_eq!(tips, 8, "stella octangula: 8 tetrahedral tips");
        // Great stellated dodecahedron: 20 tips on the dodecahedron directions.
        let gsd = verts_of(&keyframe_tris(Solid::GreatStellatedDodecahedron, true));
        let tips = gsd.iter().filter(|p| (len(**p) - 1.4).abs() < 1e-9).count();
        assert_eq!(tips, 20, "great stellated dodecahedron: 20 tips");
        let ssd = verts_of(&keyframe_tris(Solid::SmallStellatedDodecahedron, true));
        let tips = ssd.iter().filter(|p| (len(**p) - 1.3).abs() < 1e-9).count();
        assert_eq!(tips, 12, "small stellated dodecahedron: 12 tips");
    }

    #[test]
    fn mesh_swap_happens_between_identical_icosahedra() {
        let a: Vec<V3> = verts_of(&keyframe_tris(Solid::Icosahedron, false))
            .into_iter()
            .filter(|p| (len(*p) - 1.0).abs() < 1e-9)
            .collect();
        let b: Vec<V3> = verts_of(&keyframe_tris(Solid::Icosahedron, true))
            .into_iter()
            .filter(|p| (len(*p) - 1.0).abs() < 1e-9)
            .collect();
        assert_eq!(a.len(), 12);
        assert_eq!(b.len(), 12);
        assert!(a.iter().all(|p| b.iter().any(|q| len(sub(*p, *q)) < 1e-9)));
        let pa = planes(&keyframe_tris(Solid::Icosahedron, false));
        let pb = planes(&keyframe_tris(Solid::Icosahedron, true));
        assert!(pa.iter().all(|(n, d)| pb.iter().any(|(m, e)| dot(*n, *m) > 1.0 - 1e-9 && (d - e).abs() < 1e-9)));
    }

    #[test]
    fn timeline_dwells_on_every_solid_and_moves_continuously() {
        for s in Solid::ALL {
            assert_eq!(PolyhedraEngine::solid_at(PolyhedraEngine::phase_of(s)), Some(s), "{}", s.name());
        }
        // Continuity: normalised vertex positions move little between close samples (the mesh
        // swap is compared by surface: both sides are the same icosahedron).
        let mut prev: Option<(usize, Vec<V3>)> = None;
        let n = 4000;
        for i in 0..=n {
            let (shape, r, _) = shape_at(i as f64 / n as f64);
            let mut v = Vec::new();
            let mesh = build_shape(shape, r, &mut v);
            assert!(v.iter().all(|p| p.iter().all(|c| c.is_finite())));
            if let Some((pn, pv)) = &prev {
                if *pn == mesh.nverts {
                    let step = pv.iter().zip(&v).map(|(a, b)| len(sub(*a, *b))).fold(0.0, f64::max);
                    assert!(step < 0.02, "sample {i}: jump {step}");
                }
            }
            prev = Some((mesh.nverts, v));
        }
        // Seamless wrap of live_phase at 1000.
        assert_eq!(shape_at(cycle_pos(0.0)), shape_at(cycle_pos(1000.0)));
    }

    fn bg_at(w: u32, h: u32, x: usize, y: usize) -> u32 {
        let v = View::new(w, h);
        Backdrop::new(w, h, &v).px(x, y)
    }

    #[test]
    fn every_solid_renders_shaded_facets_and_glowing_edges() {
        let (w, h) = (640u32, 360u32);
        let mut eng = PolyhedraEngine::new();
        let mut buf = vec![0u8; (w * h * 4) as usize];
        let reg = PolyhedraEngine::region_for(w, h);
        for s in Solid::ALL {
            eng.render_bgra(&mut buf, w, h, PolyhedraEngine::phase_of(s));
            assert!(buf.chunks_exact(4).all(|p| p[3] == 255));
            let mut facet = 0;
            let mut edge = 0;
            for y in reg.y0 as usize..reg.y1 as usize {
                for x in reg.x0 as usize..reg.x1 as usize {
                    let o = (y * w as usize + x) * 4;
                    let px = u32::from_le_bytes([buf[o], buf[o + 1], buf[o + 2], buf[o + 3]]);
                    if px != bg_at(w, h, x, y) {
                        facet += 1;
                    }
                    if buf[o] > 200 && buf[o + 1] > 170 {
                        edge += 1;
                    }
                }
            }
            assert!(facet > 4000, "{}: {facet} drawn pixels", s.name());
            assert!(edge > 60, "{}: {edge} bright edge pixels", s.name());
            // Outside the region: untouched backdrop.
            assert_eq!(&buf[0..4], &bg_at(w, h, 0, 0).to_le_bytes());
        }
    }

    #[test]
    fn dirty_frames_match_full_frames_pixel_for_pixel() {
        for (w, h) in [(640u32, 360u32), (1280, 720), (333, 517)] {
            let mut inc = PolyhedraEngine::new();
            let mut full = PolyhedraEngine::new();
            let mut a = vec![0u8; (w * h * 4) as usize];
            let mut b = a.clone();
            let reg = PolyhedraEngine::region_for(w, h);
            assert_eq!(inc.render_bgra_dirty(&mut a, w, h, 0.0, true), LiveDirty::Full);
            // Steps across stella, the mesh swap, the stars and the wrap.
            let mut phase = 0.0f32;
            for step in 0..40 {
                phase = (phase + 1.0 + step as f32 * 0.37) % 1000.0;
                let d = inc.render_bgra_dirty(&mut a, w, h, phase, true);
                assert_eq!(d, LiveDirty::Rects(vec![reg]));
                full.render_bgra(&mut b, w, h, phase);
                assert!(a == b, "{w}x{h} phase {phase}: incremental frame differs from full");
            }
        }
    }

    #[test]
    fn region_is_a_quarter_of_4k_or_less_and_right_of_centre() {
        let r = PolyhedraEngine::region_for(3840, 2160);
        let area = i64::from(r.x1 - r.x0) * i64::from(r.y1 - r.y0);
        assert!(area * 4 <= 3840 * 2160, "region {r:?}");
        assert!((r.x0 + r.x1) / 2 > 1920);
        let r = PolyhedraEngine::region_for(10, 6);
        assert!(r.x1 <= 10 && r.y1 <= 6);
        let mut tiny = vec![0u8; 10 * 6 * 4];
        PolyhedraEngine::new().render_bgra(&mut tiny, 10, 6, 3.0);
        assert!(tiny.chunks_exact(4).all(|p| p[3] == 255));
    }

    /// `POLYHEDRA_PREVIEW_DIR=/tmp cargo test -p nfua-desktop-rs polyhedra_preview -- --ignored`
    /// writes 4K previews of three stars + a timing line.
    #[test]
    #[ignore]
    fn polyhedra_preview() {
        let dir = std::env::var("POLYHEDRA_PREVIEW_DIR").unwrap_or_else(|_| "/tmp".into());
        let (w, h) = (3840u32, 2160u32);
        let mut eng = PolyhedraEngine::new();
        let mut buf = vec![0u8; (w * h * 4) as usize];
        eng.render_bgra(&mut buf, w, h, 0.0);
        let solids =
            [Solid::StellaOctangula, Solid::SmallStellatedDodecahedron, Solid::GreatStellatedDodecahedron];
        for (i, s) in solids.into_iter().enumerate() {
            let ph = PolyhedraEngine::phase_of(s);
            let t0 = std::time::Instant::now();
            let n = 30;
            for k in 0..n {
                eng.render_bgra_dirty(&mut buf, w, h, ph + k as f32 * 0.01, true);
            }
            let ms = t0.elapsed().as_secs_f64() * 1000.0 / f64::from(n);
            eprintln!("{}: {ms:.2} ms / incremental 4K frame", s.name());
            let mut rgba = buf.clone();
            for p in rgba.chunks_exact_mut(4) {
                p.swap(0, 2);
            }
            let path = format!("{dir}/polyhedra-preview-{}.png", i + 1);
            let f = std::fs::File::create(&path).unwrap();
            let mut enc = png::Encoder::new(std::io::BufWriter::new(f), w, h);
            enc.set_color(png::ColorType::Rgba);
            enc.set_depth(png::BitDepth::Eight);
            enc.write_header().unwrap().write_image_data(&rgba).unwrap();
        }
        // Every keyframe + a few mid-morph frames at 720p.
        let (w, h) = (1280u32, 720u32);
        let mut buf = vec![0u8; (w * h * 4) as usize];
        let mut phases: Vec<f32> = Solid::ALL.iter().map(|s| PolyhedraEngine::phase_of(*s)).collect();
        phases.extend([3.0, 9.5, 20.0, 27.0, 37.5]);
        for (i, ph) in phases.into_iter().enumerate() {
            eng.render_bgra(&mut buf, w, h, ph);
            for p in buf.chunks_exact_mut(4) {
                p.swap(0, 2);
            }
            let f = std::fs::File::create(format!("{dir}/polyhedra-frame-{i:02}.png")).unwrap();
            let mut enc = png::Encoder::new(std::io::BufWriter::new(f), w, h);
            enc.set_color(png::ColorType::Rgba);
            enc.set_depth(png::BitDepth::Eight);
            enc.write_header().unwrap().write_image_data(&buf).unwrap();
        }
    }
}
