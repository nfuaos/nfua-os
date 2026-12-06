//! NFUA 5.0 C6 Titanium Neon native X11 "Start button & wheel" Visual Customizer (`nfua-presets-rs`).
//!
//! - Official NFUA 5.0 Titanium Neon Dark + Light palettes & squircle widgets
//!   (respecting `UiStyle` while keeping strict 90° sharp corners on every 3×3 Start logo cell).
//! - Zero-flicker MIT-SHM rendering (`window_geom::create_zero_flicker_window` + `ShmSurface`).
//! - Drift-free `WindowGeomStore::for_app("presets")` save/restore (`"configurator"` key).
//! - HiDPI themed Xcursors (`CursorManager`), discrete wheel coalescing (`WheelCoalescer`),
//!   native X11 clipboard (`ClipboardManager`), F1 About + Unsaved-Changes modal (`dialogs`),
//!   and native dropdown/context menus (`show_context_menu_with_expose`).

use std::f32::consts::PI;
use std::time::{Duration, Instant};

use nfua_common_rs::clipboard::ClipboardManager;
use nfua_common_rs::context_menu::{show_context_menu_with_expose, MenuItem, MenuMark};
use nfua_common_rs::dialogs::{self, AboutInfo, UnsavedChoice};
use nfua_common_rs::i18n;
use nfua_common_rs::icon_loader::IconLoader;
use nfua_common_rs::modern_ui::ModernTokens;
use nfua_common_rs::scrollbar::VScrollbar;
use nfua_common_rs::shm_surface::{
    PhysicalKeys, ShmSurface, XK_DELETE, XK_DOWN, XK_END, XK_ESCAPE, XK_HOME, XK_LEFT, XK_RETURN,
    XK_RIGHT, XK_TAB, XK_UP,
};
use nfua_common_rs::text::{FontRole, TextEngine};
use nfua_common_rs::theme::{self, ThemeMode, UiStyle};
use nfua_common_rs::wheel::WheelCoalescer;
use nfua_common_rs::window_geom::{self, SavedGeom, WindowGeomStore, ZeroFlickerWindow};
use nfua_common_rs::xcursor::{CursorKind, CursorManager};
use self::math_ui::SQUIRCLE_N;
use self::widgets::{ButtonKind, WidgetState};

mod math_ui {
    use nfua_common_rs::shm_surface::ShmSurface;

    pub type Rgb = (u8, u8, u8);
    pub const SQUIRCLE_N: f32 = 4.0;

    #[inline]
    fn ln_norm(a: f32, b: f32, n: f32) -> f32 {
        if n == 2.0 {
            a.hypot(b)
        } else if n == 4.0 {
            let (a2, b2) = (a * a, b * b);
            (a2 * a2 + b2 * b2).sqrt().sqrt()
        } else {
            (a.powf(n) + b.powf(n)).powf(1.0 / n)
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn sdf_squircle_box(
        px: f32,
        py: f32,
        cx: f32,
        cy: f32,
        hx: f32,
        hy: f32,
        r: f32,
        n: f32,
    ) -> f32 {
        let (hx, hy) = (hx.max(0.0), hy.max(0.0));
        let (ax, ay) = ((px - cx).abs(), (py - cy).abs());
        let r = r.min(hx).min(hy);
        if r <= 0.0 {
            let (qx, qy) = (ax - hx, ay - hy);
            return qx.max(0.0).hypot(qy.max(0.0)) + qx.max(qy).min(0.0);
        }
        let n = if n.is_finite() && n >= 1.0 { n } else { SQUIRCLE_N };
        let (qx, qy) = (ax - (hx - r), ay - (hy - r));
        if qx > 0.0 && qy > 0.0 {
            let norm = ln_norm(qx, qy, n);
            let g = if n == 2.0 {
                1.0
            } else {
                let (u, v) = (qx / norm, qy / norm);
                let e = n - 1.0;
                let (gu, gv) = if n == 4.0 {
                    (u * u * u, v * v * v)
                } else {
                    (u.powf(e), v.powf(e))
                };
                gu.hypot(gv).max(1e-6)
            };
            let w = (norm / r).min(1.0);
            (norm - r) / (1.0 + (g - 1.0) * w)
        } else {
            qx.max(qy) - r
        }
    }

    #[inline]
    fn aa_coverage(dist: f32) -> f32 {
        (0.5 - dist).clamp(0.0, 1.0)
    }

    #[inline]
    fn blend_px(buf: &mut [u8], idx: usize, col: Rgb, alpha: f32) {
        if alpha <= 0.001 {
            return;
        }
        if alpha >= 0.999 {
            buf[idx] = col.2;
            buf[idx + 1] = col.1;
            buf[idx + 2] = col.0;
            buf[idx + 3] = 255;
            return;
        }
        let mix = |d: u8, s: u8| {
            (f32::from(d) + (f32::from(s) - f32::from(d)) * alpha)
                .round()
                .clamp(0.0, 255.0) as u8
        };
        buf[idx] = mix(buf[idx], col.2);
        buf[idx + 1] = mix(buf[idx + 1], col.1);
        buf[idx + 2] = mix(buf[idx + 2], col.0);
        buf[idx + 3] = 255;
    }

    fn clip(surf: &ShmSurface, x: i32, y: i32, w: i32, h: i32) -> Option<(i32, i32, i32, i32)> {
        let (sw, sh) = (surf.width() as i32, surf.height() as i32);
        let (x0, y0, x1, y1) = (x.max(0), y.max(0), (x + w).min(sw), (y + h).min(sh));
        (x0 < x1 && y0 < y1).then_some((x0, y0, x1, y1))
    }

    #[allow(clippy::too_many_arguments)]
    pub fn fill_squircle_rect(
        surf: &mut ShmSurface,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        r: i32,
        n: f32,
        col: Rgb,
    ) {
        if w <= 0 || h <= 0 {
            return;
        }
        let r = r.clamp(0, (w.min(h) / 2).max(0));
        if r == 0 {
            surf.fill_rect(x, y, w, h, col);
            return;
        }
        let Some((x0, y0, x1, y1)) = clip(surf, x, y, w, h) else {
            return;
        };
        let (hx, hy) = (w as f32 * 0.5, h as f32 * 0.5);
        let (cx, cy) = (x as f32 + hx, y as f32 + hy);
        let rf = r as f32;
        let stride = surf.width() as usize;
        let mut flat_rows = Vec::new();
        {
            let buf = surf.pixels_mut();
            for py in y0..y1 {
                if py >= y + r && py < y + h - r {
                    flat_rows.push(py);
                    continue;
                }
                let fy = py as f32 + 0.5;
                let row = py as usize * stride;
                for px in x0..x1 {
                    let d = sdf_squircle_box(px as f32 + 0.5, fy, cx, cy, hx, hy, rf, n);
                    blend_px(buf, (row + px as usize) * 4, col, aa_coverage(d));
                }
            }
        }
        if let (Some(&a), Some(&b)) = (flat_rows.first(), flat_rows.last()) {
            surf.fill_rect(x0, a, x1 - x0, b - a + 1, col);
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn stroke_squircle_rect(
        surf: &mut ShmSurface,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        r: i32,
        thickness: i32,
        n: f32,
        col: Rgb,
    ) {
        if w <= 0 || h <= 0 || thickness <= 0 {
            return;
        }
        let r = r.clamp(0, (w.min(h) / 2).max(0));
        if r == 0 {
            surf.stroke_rect(x, y, w, h, thickness, col);
            return;
        }
        let Some((x0, y0, x1, y1)) = clip(surf, x, y, w, h) else {
            return;
        };
        let (hx, hy) = (w as f32 * 0.5, h as f32 * 0.5);
        let (cx, cy) = (x as f32 + hx, y as f32 + hy);
        let (rf, t) = (r as f32, thickness as f32);
        let band = r.max(thickness + 1);
        let stride = surf.width() as usize;
        let buf = surf.pixels_mut();
        for py in y0..y1 {
            let fy = py as f32 + 0.5;
            let row = py as usize * stride;
            let mut px_at = |px: i32| {
                let d = sdf_squircle_box(px as f32 + 0.5, fy, cx, cy, hx, hy, rf, n);
                let cov = aa_coverage(d).min(aa_coverage(-d - t));
                blend_px(buf, (row + px as usize) * 4, col, cov);
            };
            if py < y + band || py >= y + h - band {
                (x0..x1).for_each(&mut px_at);
            } else {
                (x0..(x + band).min(x1)).for_each(&mut px_at);
                ((x + w - band).max(x0).max((x + band).min(x1))..x1).for_each(&mut px_at);
            }
        }
    }
}

mod neon_palette {
    use nfua_common_rs::modern_ui::{self, mix_rgb, ModernPaletteId, ModernTokens};
    use nfua_common_rs::theme;

    pub type Rgb = (u8, u8, u8);

    #[derive(Debug, Clone, Copy, PartialEq, Eq)]
    pub struct NeonSurfaces {
        pub base: Rgb,
        pub sidebar: Rgb,
        pub surface: Rgb,
        pub header: Rgb,
        pub hover: Rgb,
        pub border: Rgb,
        pub border_strong: Rgb,
        pub text: Rgb,
        pub muted: Rgb,
    }

    const DARK: NeonSurfaces = NeonSurfaces {
        base: (0x0b, 0x10, 0x18),
        sidebar: (0x0e, 0x14, 0x1f),
        surface: (0x10, 0x18, 0x26),
        header: (0x14, 0x1f, 0x30),
        hover: (0x16, 0x22, 0x35),
        border: (0x24, 0x35, 0x4d),
        border_strong: (0x3a, 0x51, 0x70),
        text: (0xee, 0xf4, 0xff),
        muted: (0x8e, 0xa3, 0xc2),
    };

    const LIGHT: NeonSurfaces = NeonSurfaces {
        base: (0xf2, 0xf6, 0xfc),
        sidebar: (0xea, 0xf0, 0xf8),
        surface: (0xff, 0xff, 0xff),
        header: (0xf6, 0xf9, 0xfd),
        hover: (0xe5, 0xed, 0xf8),
        border: (0xc5, 0xd4, 0xe8),
        border_strong: (0xa3, 0xb8, 0xd4),
        text: (0x10, 0x18, 0x28),
        muted: (0x4f, 0x60, 0x7a),
    };

    const fn surfaces(is_light: bool) -> NeonSurfaces {
        if is_light {
            LIGHT
        } else {
            DARK
        }
    }

    fn legible_accent(raw: Rgb, card: Rgb, canvas: Rgb) -> Rgb {
        let mut acc = theme::ensure_visible_on_bg(raw, card, 3.5);
        if theme::contrast_ratio_rgb(acc, canvas) < 3.5 {
            acc = theme::ensure_visible_on_bg(acc, canvas, 3.5);
        }
        acc
    }

    pub fn tokens(is_light: bool, accent_hex: &str) -> ModernTokens {
        let palette = modern_ui::current_palette_id();
        let mut tok = ModernTokens::for_palette(palette, is_light, accent_hex);
        if is_light || palette == ModernPaletteId::TitaniumNeon {
            let s = surfaces(is_light);
            tok.canvas = s.base;
            tok.sidebar = s.sidebar;
            tok.card = s.surface;
            tok.card2 = s.header;
            tok.hover = s.hover;
            tok.border = s.border;
            tok.border_strong = s.border_strong;
            tok.text = s.text;
            tok.muted = s.muted;
            let raw = theme::hex_to_rgb(accent_hex).unwrap_or((56, 152, 255));
            tok.accent = legible_accent(raw, s.surface, s.base);
            tok.accent_ink = theme::contrast_ink(tok.accent);
            tok.accent_soft = mix_rgb(s.surface, tok.accent, if is_light { 0.14 } else { 0.24 });
        }
        let overrides = modern_ui::current_custom_colors();
        if !overrides.is_empty() {
            tok.apply_overrides(&overrides);
        }
        tok
    }

    pub fn surfaces_for_tokens(tok: &ModernTokens) -> NeonSurfaces {
        let canon = surfaces(tok.is_light);
        if tok.canvas == canon.base && tok.card == canon.surface {
            return canon;
        }
        NeonSurfaces {
            base: tok.canvas,
            sidebar: tok.sidebar,
            surface: tok.card,
            header: tok.card2,
            hover: tok.hover,
            border: tok.border,
            border_strong: tok.border_strong,
            text: tok.text,
            muted: tok.muted,
        }
    }
}

mod widgets {
    use nfua_common_rs::modern_ui::{fill_rounded_rect, mix_rgb, ModernTokens};
    use nfua_common_rs::shm_surface::ShmSurface;

    use super::math_ui::{self, Rgb, SQUIRCLE_N};

    fn hairline(scale: f32) -> i32 {
        (scale.round() as i32).max(1)
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq)]
    pub enum ButtonKind {
        Primary,
        Secondary,
    }

    #[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
    pub struct WidgetState {
        pub hovered: bool,
        pub pressed: bool,
        pub focused: bool,
        pub disabled: bool,
    }

    impl WidgetState {
        pub const fn hovered(h: bool) -> Self {
            Self {
                hovered: h,
                pressed: false,
                focused: false,
                disabled: false,
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn draw_button(
        surf: &mut ShmSurface,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        tok: &ModernTokens,
        kind: ButtonKind,
        st: WidgetState,
        scale: f32,
    ) -> Rgb {
        let (fill, border, ink) = if st.disabled {
            let fill = mix_rgb(tok.card, tok.card2, 0.5);
            let ink = mix_rgb(tok.muted, tok.card, 0.45);
            (fill, mix_rgb(tok.border, tok.card, 0.45), ink)
        } else {
            let lift = |c: Rgb, t: f32| {
                if tok.is_light {
                    mix_rgb(c, (0, 0, 0), t)
                } else {
                    mix_rgb(c, (255, 255, 255), t)
                }
            };
            match kind {
                ButtonKind::Primary => {
                    let fill = if st.pressed {
                        mix_rgb(tok.accent, (0, 0, 0), 0.14)
                    } else if st.hovered {
                        lift(tok.accent, 0.12)
                    } else {
                        tok.accent
                    };
                    (fill, fill, tok.accent_ink)
                }
                ButtonKind::Secondary => {
                    let fill = if st.pressed {
                        lift(tok.hover, 0.06)
                    } else if st.hovered {
                        tok.hover
                    } else {
                        tok.card2
                    };
                    let border = if st.focused {
                        tok.accent
                    } else if st.hovered {
                        tok.border_strong
                    } else {
                        tok.border
                    };
                    (fill, border, tok.text)
                }
            }
        };
        let r = ModernTokens::radius_px(tok.r_pill, w, h, scale);
        math_ui::fill_squircle_rect(surf, x, y, w, h, r, SQUIRCLE_N, fill);
        if border != fill {
            math_ui::stroke_squircle_rect(surf, x, y, w, h, r, hairline(scale), SQUIRCLE_N, border);
        }
        ink
    }

    #[allow(clippy::too_many_arguments)]
    pub fn draw_input(
        surf: &mut ShmSurface,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        tok: &ModernTokens,
        st: WidgetState,
        r_lpx: i32,
        scale: f32,
    ) -> (Rgb, Rgb) {
        let r = ModernTokens::radius_px(r_lpx, w, h, scale);
        let fill = if st.focused {
            tok.card
        } else if st.hovered {
            tok.hover
        } else if tok.is_light {
            tok.card
        } else {
            tok.sidebar
        };
        math_ui::fill_squircle_rect(surf, x, y, w, h, r, SQUIRCLE_N, fill);
        let (border, bw) = if st.focused {
            (
                tok.accent,
                (hairline(scale) * 2).min(((2.0 * scale).round() as i32).max(2)),
            )
        } else if st.hovered {
            (tok.border_strong, hairline(scale))
        } else {
            (tok.border, hairline(scale))
        };
        math_ui::stroke_squircle_rect(surf, x, y, w, h, r, bw, SQUIRCLE_N, border);
        (tok.text, tok.muted)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn draw_tab_pill(
        surf: &mut ShmSurface,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        tok: &ModernTokens,
        active: bool,
        hovered: bool,
        scale: f32,
    ) -> Rgb {
        let r = ModernTokens::radius_px(tok.r_pill, w, h, scale);
        if active {
            math_ui::fill_squircle_rect(surf, x, y, w, h, r, SQUIRCLE_N, tok.accent_soft);
            let bar_h = ((3.0 * scale).round() as i32).max(2);
            let bar_w = (w / 3).max(((12.0 * scale).round()) as i32).min(w);
            let bx = x + (w - bar_w) / 2;
            fill_rounded_rect(surf, bx, y + h - bar_h, bar_w, bar_h, bar_h / 2, tok.accent);
            tok.text
        } else {
            if hovered {
                math_ui::fill_squircle_rect(surf, x, y, w, h, r, SQUIRCLE_N, tok.hover);
            }
            if hovered { tok.text } else { tok.muted }
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn draw_scroll_thumb(
        surf: &mut ShmSurface,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        tok: &ModernTokens,
        hovered: bool,
        scale: f32,
    ) {
        let inset = if hovered {
            hairline(scale)
        } else {
            ((w as f32) * 0.25).round() as i32
        };
        let tw = (w - inset * 2).max(2);
        let col = if hovered { tok.muted } else { tok.border_strong };
        fill_rounded_rect(surf, x + inset, y, tw, h, tw / 2, col);
    }

    pub fn draw_card(
        surf: &mut ShmSurface,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        scale: f32,
        tok: &ModernTokens,
    ) {
        let r = ModernTokens::radius_px(tok.r_card, w, h, scale);
        let bw = hairline(scale);
        math_ui::fill_squircle_rect(surf, x, y, w, h, r, SQUIRCLE_N, tok.card);
        math_ui::stroke_squircle_rect(surf, x, y, w, h, r, bw, SQUIRCLE_N, tok.border);
        if !tok.is_light && w > r * 2 + 4 {
            let spec = mix_rgb(tok.card, (255, 255, 255), 0.12);
            surf.fill_rect(x + r, y + bw, w - r * 2, bw, spec);
        }
    }
}
use serde_json::{json, Value};
use x11rb::connection::Connection;
use x11rb::protocol::xproto::{
    ButtonPressEvent, ButtonReleaseEvent, ClientMessageEvent, ConnectionExt, EventMask, KeyButMask,
    KeyPressEvent, MotionNotifyEvent,
};
use x11rb::rust_connection::RustConnection;

use crate::model::{
    self, Ctx, FpsCap, GlowSpec, LogoPattern, LogoPatternsData, Preset, PresetSettings,
    ProgramRule, ANIMS, BYS, CURATED_NEON_SWATCHES, EFFECTS_KEY, ICONS, LAYER_ORDER, LOW_CONTRASTS,
    LOW_CONTRAST_KEY, MAX_PRESETS, MIN_PRESETS, NOT_GPU, NOT_YET, NO_RULES, PRIVACY_KEY,
    QUICK_COLOURS, VERSION, WHENS,
};
use crate::wheel_render::{
    draw_circle, draw_logo_cell, draw_pattern_thumb, draw_rounded_box, draw_start_button_preview,
    effective_rim_rgb, index_for_angle, mix_rgb, render_wheel_into_surface, HoverTarget,
    WheelRenderOpts, OUTER_BOUND, R_CHASSIS, R_IN,
};

pub const TITLE: &str = "Start button & wheel";

pub fn window_title() -> &'static str {
    i18n::tr(TITLE)
}
pub const DEFAULT_W_LOGICAL: f32 = 1140.0;
/// Tall enough that the whole Start button tab (effects, logo designer and the
/// "Program rules" card) fits without scrolling; see `start_tab_content_h_logical`.
pub const DEFAULT_H_LOGICAL: f32 = 580.0;
const MIN_W_LOGICAL: f32 = 900.0;
const MIN_H_LOGICAL: f32 = 480.0;
const PT_TO_PX: f32 = 96.0 / 72.0;
const UI_LPX: f32 = 9.0 * PT_TO_PX;
const TITLE_LPX: f32 = 9.8 * PT_TO_PX;
const SMALL_LPX: f32 = 8.2 * PT_TO_PX;

// Window chrome around the tab pane (logical px): outer pad, tab strip, footer.
const CHROME_PAD_LOGICAL: f32 = 8.0;
const CHROME_TAB_H_LOGICAL: f32 = 34.0;
const CHROME_FOOTER_H_LOGICAL: f32 = 36.0;
const CHROME_FOOTER_GAP_LOGICAL: f32 = 6.0;
// Start tab: pane inner padding (top / bottom) and the three cards.
const START_PAD_TOP_LOGICAL: f32 = 12.0;
const START_PAD_BOT_LOGICAL: f32 = 4.0;
const START_CARD1_H_LOGICAL: f32 = 58.0;
const START_CARD2_H_LOGICAL: f32 = 514.0;
const START_LAYERS_EXTRA_H_LOGICAL: f32 = 140.0;
const START_CARD3_H_LOGICAL: f32 = 182.0;
const START_CARD_GAP_LOGICAL: f32 = 10.0;
const START_TAIL_LOGICAL: f32 = 8.0;

/// Full scrollable height of the Start button tab's cards (logical px).
#[cfg(test)]
pub fn start_tab_content_h_logical(layers_expanded: bool) -> f32 {
    START_CARD1_H_LOGICAL
        + START_CARD_GAP_LOGICAL
        + START_CARD2_H_LOGICAL
        + if layers_expanded { START_LAYERS_EXTRA_H_LOGICAL } else { 0.0 }
        + START_CARD_GAP_LOGICAL
        + START_CARD3_H_LOGICAL
        + START_TAIL_LOGICAL
}

/// Visible height of the Start tab's scroll view for a window `win_h` logical px tall.
#[cfg(test)]
pub fn start_tab_view_h_logical(win_h: f32) -> f32 {
    let pane_h = (win_h
        - (CHROME_PAD_LOGICAL + CHROME_TAB_H_LOGICAL)
        - CHROME_FOOTER_H_LOGICAL
        - CHROME_FOOTER_GAP_LOGICAL
        - CHROME_PAD_LOGICAL)
        .max(200.0);
    (pane_h - START_PAD_TOP_LOGICAL - START_PAD_BOT_LOGICAL).max(100.0)
}

/// Top and bottom of the "Program rules" card in scroll content coordinates (logical px).
#[cfg(test)]
pub fn start_rules_card_span_logical(layers_expanded: bool) -> (f32, f32) {
    let top = start_tab_content_h_logical(layers_expanded) - START_TAIL_LOGICAL - START_CARD3_H_LOGICAL;
    (top, top + START_CARD3_H_LOGICAL)
}

const XK_BACKSPACE: u32 = 0xff08;
const XK_F1: u32 = 0xffbe;
const XK_KP_ENTER: u32 = 0xff8d;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ConfigTab {
    Wheel,
    Start,
}

impl ConfigTab {
    pub fn from_str_opt(s: &str) -> Self {
        if s.eq_ignore_ascii_case("start") {
            Self::Start
        } else {
            Self::Wheel
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Wheel => "wheel",
            Self::Start => "start",
        }
    }
}

#[derive(Debug, Clone, Copy)]
struct Palette {
    light: bool,
    style: UiStyle,
    tok: ModernTokens,
    window: (u8, u8, u8),
    header: (u8, u8, u8),
    pane: (u8, u8, u8),
    card2: (u8, u8, u8),
    text: (u8, u8, u8),
    dim_text: (u8, u8, u8),
    border: (u8, u8, u8),
    card_border: (u8, u8, u8),
    border_strong: (u8, u8, u8),
    hover: (u8, u8, u8),
    selection: (u8, u8, u8),
    accent: (u8, u8, u8),
    accent_ink: (u8, u8, u8),
    accent_bg: (u8, u8, u8),
    accent_text: (u8, u8, u8),
    disabled: (u8, u8, u8),
    btn_bg: (u8, u8, u8),
    input_bg: (u8, u8, u8),
    check_bg: (u8, u8, u8),
    check_border: (u8, u8, u8),
    emerald: (u8, u8, u8),
}

impl Palette {
    fn from_mode(light: bool, accent_hex: &str) -> Self {
        let tok = neon_palette::tokens(light, accent_hex);
        let s = neon_palette::surfaces_for_tokens(&tok);
        let accent = tok.accent;
        let accent_ink = tok.accent_ink;
        let card = s.surface;
        let selection = mix_rgb(card, accent, if light { 0.14 } else { 0.22 });
        let disabled = mix_rgb(s.muted, card, 0.45);
        let emerald = if light {
            (0x15, 0x80, 0x3d)
        } else {
            (0x2e, 0xe6, 0xa0)
        };
        Self {
            light,
            style: UiStyle::Modern,
            tok,
            window: s.base,
            header: s.header,
            pane: card,
            card2: s.header,
            text: s.text,
            dim_text: s.muted,
            border: s.border,
            card_border: s.border,
            border_strong: s.border_strong,
            hover: s.hover,
            selection,
            accent,
            accent_ink,
            accent_bg: accent,
            accent_text: accent_ink,
            disabled,
            btn_bg: s.header,
            input_bg: if light { card } else { s.sidebar },
            check_bg: s.sidebar,
            check_border: s.border_strong,
            emerald,
        }
    }

    fn radius(&self, r_lpx: i32, w: i32, h: i32, scale: f32) -> i32 {
        if self.style.is_modern() {
            ModernTokens::radius_px(r_lpx, w, h, scale)
        } else {
            0
        }
    }
}

#[derive(Debug, Clone, Copy, Default)]
struct Rect {
    x: i32,
    y: i32,
    w: i32,
    h: i32,
}

impl Rect {
    fn new(x: i32, y: i32, w: i32, h: i32) -> Self {
        Self { x, y, w, h }
    }
    fn contains(self, px: i32, py: i32) -> bool {
        px >= self.x && px < self.x + self.w && py >= self.y && py < self.y + self.h
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum StatusKind {
    Normal,
    Saved,
    Error,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum FocusField {
    None,
    PresetName,
    PatternName,
    RuleProgram,
    FilterInput,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum FpsPillChoice {
    AppDefault,
    Uncapped,
    Fixed(u32),
    Auto,
    Custom,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum HitId {
    Tab(ConfigTab),
    BtnAbout,
    // Footer
    BtnDefaults,
    BtnApply,
    BtnSave,
    BtnSaveApply,
    BtnClose,
    // Filter
    FilterInput,
    FilterClear,
    // Wheel tab
    PresetRow(usize),
    PresetAdd,
    PresetRemove,
    PresetUp,
    PresetDown,
    InputPresetName,
    SwatchColour(usize),
    BtnColour,
    IconPill(usize),
    BtnPicture,
    BtnUseIcon,
    ChkShowText,
    ChkRestore,
    FpsPill(FpsPillChoice),
    VsyncPill(Option<bool>),
    PowerPlanPill(usize),
    GameModePill(Option<bool>),
    GameModeCpuPill(usize),
    CompositorPill(Option<bool>),
    GpuLimitPill(bool),
    SpinFpsCapUp,
    SpinFpsCapDown,
    SpinFpsCapBody,
    SpinGpuWattsUp,
    SpinGpuWattsDown,
    SpinGpuWattsBody,
    SegPrevDark,
    SegPrevLight,
    WheelPreviewArea,
    // Start tab
    ChkEffects,
    ChkPrivacy,
    PatternRow(usize),
    PatNew,
    PatDup,
    PatDel,
    InputPatternName,
    LogoTile(usize),
    BrushMode(usize),    // 0=Menu, 1=Base, 2=Ink, 3=Accent, 4=Off
    BrushQuick(usize),   // 0..7
    BrushCustom,
    ComboOffTiles,
    ComboLowContrast,
    ChkGlow,
    ComboGlowCol,
    SpinGlowStrUp,
    SpinGlowStrDown,
    SpinGlowStrBody,
    SpinGlowSizeUp,
    SpinGlowSizeDown,
    SpinGlowSizeBody,
    ComboAnim,
    SpinPeriodUp,
    SpinPeriodDown,
    SpinPeriodBody,
    SegStyleClassic,
    SegStyleModern,
    ToggleLayers,
    RuleRow(usize),
    RuleAdd,
    RuleDel,
    RuleUp,
    RuleDown,
    ChkRuleEnabled,
    ComboRuleBy,
    InputRuleProgram,
    BtnRunningProgs,
    ComboRuleWhen,
    ComboRulePattern,
}

#[derive(Debug, Clone, Copy)]
struct HitBox {
    rect: Rect,
    id: HitId,
    cursor: CursorKind,
    enabled: bool,
}

pub enum ConfigAction {
    None,
    Closed,
    ApplyPreset(Preset),
}

pub struct Configurator {
    pub win: ZeroFlickerWindow,
    pub surface: ShmSurface,
    pub geom_store: Option<WindowGeomStore>,
    pub w: u32,
    pub h: u32,
    pub scale: f32,
    pub tab: ConfigTab,
    pub quiet_close: bool,
    pub paints: u64,
    pub light_theme: bool,
    pub accent_hex: String,

    // Shared context
    pub ctx: Ctx,
    pub hz: Option<u32>,
    pub vrr: bool,
    pub automation_gate: Option<&'static str>,

    // Wheel tab state
    pub items: Vec<Preset>,
    pub saved_items: Vec<Preset>,
    pub cur_preset: usize,
    pub active_id: Option<String>,
    pub preview_light: bool,
    pub wheel_hover: HoverTarget,
    pub fps_cap_spin: u32,
    pub fps_custom_mode: bool,
    pub gpu_watts_spin: u32,
    pub offered_power_plans: Vec<String>,

    // Start button tab state
    pub logo_data: LogoPatternsData,
    pub saved_logo_data: LogoPatternsData,
    pub cur_pat_id: String,
    pub cur_rule: Option<usize>,
    pub effects: bool,
    pub privacy: bool,
    pub low_contrast: String,
    pub saved_switches: (bool, bool, String),
    pub active_brush: Option<String>, // None = Menu
    pub bar_style: String,            // "classic" | "modern"
    pub layers_expanded: bool,
    pub start_scroll_y: i32,
    pub start_max_scroll: i32,
    start_sb: Option<VScrollbar>,
    start_sb_drag: Option<i32>,
    start_sb_hover: bool,
    pub anim_phase: f32,
    pub last_anim_tick: Instant,

    // Search/filter (Ctrl+F)
    pub filter_open: bool,
    pub filter_text: String,

    // UI interaction state
    pub status_text: String,
    status_kind: StatusKind,
    focus: FocusField,
    caret: usize,
    hover_hit: Option<HitId>,
    hits: Vec<HitBox>,
    wheel_preview_rect: Rect,
    cursors: CursorManager,
    wheel_coalescer: WheelCoalescer,
    clipboard: Option<ClipboardManager>,
    pub needs_repaint: bool,
}

impl Configurator {
    pub fn open(
        conn: &RustConnection,
        screen_num: usize,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
        scale: f32,
        tab: ConfigTab,
        theme_setting: &str,
    ) -> Result<Self, String> {
        let geom_store = WindowGeomStore::for_app(model::ID).ok();
        let def_w = (DEFAULT_W_LOGICAL * scale).round() as u32;
        let def_h = (DEFAULT_H_LOGICAL * scale).round() as u32;
        let min_w = (MIN_W_LOGICAL * scale).round() as u32;
        let min_h = (MIN_H_LOGICAL * scale).round() as u32;
        let screen = &conn.setup().roots[screen_num];
        let def_x = ((screen.width_in_pixels as i32 - def_w as i32) / 2).max(0);
        let def_y = ((screen.height_in_pixels as i32 - def_h as i32) / 2).max(0);
        let saved = geom_store
            .as_ref()
            .and_then(|s| s.load("configurator", scale))
            .unwrap_or_else(|| SavedGeom::new(def_x, def_y, def_w, def_h, false, scale));
        let (x, y, w, h) = window_geom::clamp_client_to_workarea(
            conn,
            screen_num,
            saved.x,
            saved.y,
            saved.w,
            saved.h,
            min_w,
            min_h,
        );
        let mask = EventMask::EXPOSURE
            | EventMask::STRUCTURE_NOTIFY
            | EventMask::KEY_PRESS
            | EventMask::BUTTON_PRESS
            | EventMask::BUTTON_RELEASE
            | EventMask::POINTER_MOTION
            | EventMask::LEAVE_WINDOW
            | EventMask::FOCUS_CHANGE;
        let win = window_geom::create_zero_flicker_window(
            conn, screen_num, x, y, w, h, min_w, min_h, None, mask,
        )?;
        window_geom::set_window_title(conn, win.window, window_title());
        window_geom::set_wm_class(conn, win.window, model::APP, model::APP);

        let snap_theme = theme::current_theme();
        let light_theme = match theme_setting {
            "light" => true,
            "dark" => false,
            _ => snap_theme.apps_mode == ThemeMode::Light,
        };
        let accent_hex = snap_theme.accent.clone();

        let mut ctx = Ctx::new();
        let hz = ctx.refresh();
        let vrr = ctx.vrr_active();
        let automation_gate = model::gate(Some(&ctx.env));
        let offered_power_plans: Vec<String> = model::power_info(&ctx)
            .and_then(|v| v.get("offered").and_then(Value::as_array).cloned())
            .map(|a| {
                a.iter()
                    .filter_map(Value::as_str)
                    .map(String::from)
                    .collect()
            })
            .unwrap_or_default();

        let (items, load_err) = model::load_presets();
        let saved_items = items.clone();
        let state = model::read_state();
        let active_id = state.get("active").and_then(Value::as_str).map(String::from);

        let (mut logo_data, logo_err) = model::load_logo_patterns();
        let snap_dark = snap_theme.shell_mode != ThemeMode::Light;
        let snap_acc = model::normalize_hex(&accent_hex)
            .map(|h| model::parse_rgb(&h))
            .unwrap_or((0x00, 0x78, 0xd7));
        for pat in &mut logo_data.patterns {
            sanitize_logo_tricolor_inversion(pat, snap_dark, snap_acc);
        }
        let saved_logo_data = logo_data.clone();
        let cur_pat_id = logo_data
            .builtins
            .first()
            .map(|p| p.id.clone())
            .unwrap_or_else(|| "builtin:base".into());
        let cur_rule = if logo_data.rules.is_empty() {
            None
        } else {
            Some(0)
        };
        let effects = model::taskbar_get_bool(&ctx, EFFECTS_KEY, true);
        let privacy = model::taskbar_get_bool(&ctx, PRIVACY_KEY, false);
        let lc_raw = model::taskbar_get_str(&ctx, LOW_CONTRAST_KEY, "outline");
        let low_contrast = if LOW_CONTRASTS.contains(&lc_raw.as_str()) {
            lc_raw
        } else {
            "outline".into()
        };

        let mut surface = ShmSurface::new(conn);
        surface.ensure_size(conn, w, h);

        let mut cfg = Self {
            win,
            surface,
            geom_store,
            w,
            h,
            scale,
            tab,
            quiet_close: false,
            paints: 0,
            light_theme,
            accent_hex,
            ctx,
            hz,
            vrr,
            automation_gate,
            items,
            saved_items,
            cur_preset: 0,
            active_id,
            preview_light: light_theme,
            wheel_hover: HoverTarget::None,
            fps_cap_spin: 120,
            fps_custom_mode: false,
            gpu_watts_spin: 200,
            offered_power_plans,
            logo_data,
            saved_logo_data,
            cur_pat_id,
            cur_rule,
            effects,
            privacy,
            low_contrast: low_contrast.clone(),
            saved_switches: (effects, privacy, low_contrast),
            active_brush: None,
            bar_style: "classic".into(),
            layers_expanded: false,
            start_scroll_y: 0,
            start_max_scroll: 0,
            start_sb: None,
            start_sb_drag: None,
            start_sb_hover: false,
            anim_phase: 0.0,
            last_anim_tick: Instant::now(),
            filter_open: false,
            filter_text: String::new(),
            status_text: load_err.or(logo_err).unwrap_or_default(),
            status_kind: StatusKind::Normal,
            focus: FocusField::None,
            caret: 0,
            hover_hit: None,
            hits: Vec::new(),
            wheel_preview_rect: Rect::default(),
            cursors: CursorManager::new(conn, screen_num, scale),
            wheel_coalescer: WheelCoalescer::new(),
            clipboard: ClipboardManager::new(conn).ok(),
            needs_repaint: true,
        };
        cfg.sync_spinboxes_from_current();
        // Pre-paint before map_window for zero-flash startup!
        cfg.paint(conn, text, icons);
        let _ = conn.map_window(win.window);
        let _ = cfg.surface.present(conn, win.window, win.gc, win.depth);
        let _ = conn.flush();
        Ok(cfg)
    }

    pub fn update_theme(&mut self, theme_setting: &str) {
        let snap = theme::current_theme();
        self.light_theme = match theme_setting {
            "light" => true,
            "dark" => false,
            _ => snap.apps_mode == ThemeMode::Light,
        };
        self.accent_hex = snap.accent;
        self.needs_repaint = true;
    }

    pub fn show_tab(&mut self, tab: ConfigTab) {
        if self.tab != tab {
            self.tab = tab;
            self.focus = FocusField::None;
            self.needs_repaint = true;
        }
    }

    pub fn on_locale_changed(&mut self, conn: &RustConnection) {
        window_geom::set_window_title(conn, self.win.window, window_title());
        let dirty = match self.tab {
            ConfigTab::Wheel => self.wheel_dirty(),
            ConfigTab::Start => self.start_dirty(),
        };
        if dirty {
            self.status_text = i18n::tr("Changed: not saved yet.").into();
            self.status_kind = StatusKind::Normal;
        } else if self.status_kind == StatusKind::Saved {
            self.status_text = i18n::tr("Saved").into();
        }
        self.needs_repaint = true;
    }

    pub fn wheel_dirty(&self) -> bool {
        self.items != self.saved_items
    }

    pub fn start_dirty(&self) -> bool {
        self.logo_data != self.saved_logo_data
            || (self.effects, self.privacy, self.low_contrast.clone()) != self.saved_switches
    }

    pub fn any_dirty(&self) -> bool {
        self.wheel_dirty() || self.start_dirty()
    }

    pub fn is_animated(&self) -> bool {
        if self.tab != ConfigTab::Start {
            return false;
        }
        if let Some(p) = self.current_pattern() {
            return p.glow.is_some() && p.anim != "none";
        }
        false
    }

    pub fn tick_animation(&mut self) -> bool {
        if !self.is_animated() {
            return false;
        }
        let now = Instant::now();
        let dt_ms = now.duration_since(self.last_anim_tick).as_secs_f32() * 1000.0;
        if dt_ms < 35.0 {
            return false;
        }
        self.last_anim_tick = now;
        let period = self
            .current_pattern()
            .map(|p| p.period_ms.max(600) as f32)
            .unwrap_or(2400.0);
        self.anim_phase = (self.anim_phase + dt_ms / period) % 1.0;
        self.needs_repaint = true;
        true
    }

    fn glow_scale(&self) -> f32 {
        let Some(p) = self.current_pattern() else {
            return 1.0;
        };
        if p.glow.is_none() || p.anim == "none" {
            return 1.0;
        }
        let wave = 0.5 - 0.5 * (2.0 * PI * self.anim_phase).cos();
        if p.anim == "pulse" {
            0.20 + 0.80 * wave
        } else {
            0.45 + 0.55 * wave
        }
    }

    fn sync_spinboxes_from_current(&mut self) {
        self.fps_custom_mode = false;
        if let Some(p) = self.items.get(self.cur_preset) {
            if let Some(FpsCap::Fixed(n)) = p.settings.fps_cap {
                if n > 0 {
                    self.fps_cap_spin = n.clamp(1, 1000);
                    if !matches!(n, 60 | 120 | 141 | 160 | 240) {
                        self.fps_custom_mode = true;
                    }
                }
            }
            if let Some(w) = p.settings.gpu_watts {
                self.gpu_watts_spin = w.clamp(30, 1000);
            }
        }
    }

    fn update_dirty_status(&mut self) {
        let dirty = match self.tab {
            ConfigTab::Wheel => self.wheel_dirty(),
            ConfigTab::Start => self.start_dirty(),
        };
        self.status_kind = StatusKind::Normal;
        self.status_text = if dirty {
            i18n::tr("Changed: not saved yet.").into()
        } else {
            String::new()
        };
    }

    fn all_patterns(&self) -> Vec<&LogoPattern> {
        let mut out: Vec<&LogoPattern> = self.logo_data.builtins.iter().collect();
        out.extend(self.logo_data.patterns.iter());
        out
    }

    fn current_pattern(&self) -> Option<&LogoPattern> {
        self.logo_data
            .patterns
            .iter()
            .find(|p| p.id == self.cur_pat_id)
            .or_else(|| {
                self.logo_data
                    .builtins
                    .iter()
                    .find(|p| p.id == self.cur_pat_id)
            })
            .or_else(|| self.logo_data.builtins.first())
    }

    fn current_pattern_mut(&mut self) -> Option<&mut LogoPattern> {
        let id = self.cur_pat_id.clone();
        self.logo_data.patterns.iter_mut().find(|p| p.id == id)
    }

    fn is_current_pattern_builtin(&self) -> bool {
        self.logo_data.builtins.iter().any(|p| p.id == self.cur_pat_id)
    }

    fn pattern_name_by_id(&self, pid: &str) -> String {
        self.logo_data
            .patterns
            .iter()
            .chain(self.logo_data.builtins.iter())
            .find(|p| p.id == pid)
            .map(|p| {
                if p.builtin {
                    i18n::tr_dyn(&p.name).into_owned()
                } else {
                    p.name.clone()
                }
            })
            .unwrap_or_else(|| pid.to_string())
    }

    pub fn save_geometry(&self, conn: &RustConnection) {
        if let Some(ref store) = self.geom_store {
            if let Some((ox, oy, ow, oh)) =
                window_geom::query_outer_geometry(conn, self.win.root, self.win.window)
            {
                let max = window_geom::is_maximized(conn, self.win.window);
                let _ = store.save("configurator", SavedGeom::new(ox, oy, ow, oh, max, self.scale));
            }
        }
    }

    pub fn destroy(mut self, conn: &RustConnection) {
        self.save_geometry(conn);
        self.cursors.release(conn);
        self.surface.release(conn);
        let _ = conn.destroy_window(self.win.window);
        let _ = conn.free_gc(self.win.gc);
        let _ = conn.flush();
    }

    fn hit_rect_json(&self, id: HitId) -> Value {
        self.hits
            .iter()
            .rev()
            .find(|hb| hb.id == id)
            .map(|hb| json!([hb.rect.x, hb.rect.y, hb.rect.w, hb.rect.h]))
            .unwrap_or(Value::Null)
    }

    pub fn status_json(&self) -> Value {
        let mut glow_map = serde_json::Map::new();
        for p in &self.items {
            glow_map.insert(
                p.id.clone(),
                model::glow_colour(p)
                    .map(Value::String)
                    .unwrap_or(Value::Null),
            );
        }
        let cur_slice = self.items.get(self.cur_preset);
        json!({
            "visible": true,
            "title": window_title(),
            "tab": self.tab.as_str(),
            "presets": self.items.iter().map(|p| p.name.as_str()).collect::<Vec<_>>(),
            "current": self.cur_preset,
            "current_preset": cur_slice.map(Preset::to_json).unwrap_or(Value::Null),
            "changed": self.wheel_dirty(),
            "status": self.status_text,
            "glow": glow_map,
            "paints": self.paints,
            "ui_rects": {
                "add_slice": self.hit_rect_json(HitId::PresetAdd),
                "fps_60": self.hit_rect_json(HitId::FpsPill(FpsPillChoice::Fixed(60))),
                "fps_120": self.hit_rect_json(HitId::FpsPill(FpsPillChoice::Fixed(120))),
                "fps_uncapped": self.hit_rect_json(HitId::FpsPill(FpsPillChoice::Uncapped)),
                "fps_custom": self.hit_rect_json(HitId::FpsPill(FpsPillChoice::Custom)),
                "vsync_default": self.hit_rect_json(HitId::VsyncPill(None)),
                "vsync_off": self.hit_rect_json(HitId::VsyncPill(Some(false))),
                "vsync_on": self.hit_rect_json(HitId::VsyncPill(Some(true))),
                "swatch_2": self.hit_rect_json(HitId::SwatchColour(2)),
                "save": self.hit_rect_json(HitId::BtnSave),
                "save_apply": self.hit_rect_json(HitId::BtnSaveApply),
            },
            "start": {
                "patterns": self.all_patterns().iter().map(|p| p.id.as_str()).collect::<Vec<_>>(),
                "current": self.cur_pat_id,
                "rules": self.logo_data.rules.len(),
                "effects": self.effects,
                "privacy": self.privacy,
                "low_contrast": self.low_contrast,
                "changed": self.start_dirty(),
            }
        })
    }

    // -----------------------------------------------------------------------
    // Save / Actions
    // -----------------------------------------------------------------------

    pub fn save_wheel(&mut self) -> bool {
        match model::save_presets(&self.items) {
            Ok(clean) => {
                self.items = clean;
                self.saved_items = self.items.clone();
                self.status_kind = StatusKind::Saved;
                self.status_text = i18n::tr("Saved").into();
                self.needs_repaint = true;
                true
            }
            Err(e) => {
                self.status_kind = StatusKind::Error;
                self.status_text = if i18n::current_locale() == "en" {
                    format!("Not saved: {e}")
                } else {
                    format!("{}: {e}", i18n::tr("Error"))
                };
                self.needs_repaint = true;
                false
            }
        }
    }

    fn bar_polarity_and_accent(&self) -> (bool, (u8, u8, u8)) {
        let snap = theme::current_theme();
        let dark_bar = snap.shell_mode != ThemeMode::Light;
        let accent = model::normalize_hex(&self.accent_hex)
            .map(|h| model::parse_rgb(&h))
            .unwrap_or((0x00, 0x78, 0xd7));
        (dark_bar, accent)
    }

    pub fn paint_logo_tile(&mut self, idx: usize, spec: String) {
        if idx >= 9 || self.is_current_pattern_builtin() {
            return;
        }
        let (dark_bar, accent) = self.bar_polarity_and_accent();
        let inverted = if let Some(p) = self.current_pattern_mut() {
            p.squares[idx] = spec;
            sanitize_logo_tricolor_inversion(p, dark_bar, accent)
        } else {
            false
        };
        self.update_dirty_status();
        if inverted {
            self.status_kind = StatusKind::Normal;
            self.status_text = i18n::tr_dyn("Auto-inverted pattern colors.").into_owned();
        }
        self.needs_repaint = true;
    }

    pub fn save_start(&mut self) -> bool {
        let (dark_bar, accent) = self.bar_polarity_and_accent();
        let (env_dark, env_acc) = current_bar_polarity_and_accent();
        for pat in &mut self.logo_data.patterns {
            sanitize_logo_tricolor_inversion(pat, dark_bar, accent);
            sanitize_logo_tricolor_inversion(pat, env_dark, env_acc);
        }
        if let Err(e) = model::save_logo_patterns(&self.logo_data) {
            self.status_kind = StatusKind::Error;
            self.status_text = if i18n::current_locale() == "en" {
                format!("Not saved: {e}")
            } else {
                format!("{}: {e}", i18n::tr("Error"))
            };
            self.needs_repaint = true;
            return false;
        }
        self.saved_logo_data = self.logo_data.clone();
        let mut notes = Vec::new();
        if self.effects != self.saved_switches.0 {
            let (ok, d) = model::taskbar_set_setting(&self.ctx, EFFECTS_KEY, &json!(self.effects));
            if !ok {
                notes.push(format!("{EFFECTS_KEY}: {d}"));
            }
        }
        if self.privacy != self.saved_switches.1 {
            let (ok, d) = model::taskbar_set_setting(&self.ctx, PRIVACY_KEY, &json!(self.privacy));
            if !ok {
                notes.push(format!("{PRIVACY_KEY}: {d}"));
            }
        }
        if self.low_contrast != self.saved_switches.2 {
            let (ok, d) =
                model::taskbar_set_setting(&self.ctx, LOW_CONTRAST_KEY, &json!(self.low_contrast));
            if !ok {
                notes.push(format!("{LOW_CONTRAST_KEY}: {d}"));
            }
        }
        if !notes.is_empty() {
            self.status_kind = StatusKind::Error;
            self.status_text = format!("{}: {}", i18n::tr("Saved"), notes.join("; "));
            self.needs_repaint = true;
            return false;
        }
        self.saved_switches = (self.effects, self.privacy, self.low_contrast.clone());
        self.status_kind = StatusKind::Saved;
        self.status_text = i18n::tr("Saved").into();
        self.needs_repaint = true;
        true
    }

    fn save_active(&mut self) -> bool {
        match self.tab {
            ConfigTab::Wheel => self.save_wheel(),
            ConfigTab::Start => self.save_start(),
        }
    }

    pub fn try_close(
        &mut self,
        conn: &RustConnection,
        screen_num: usize,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
    ) -> bool {
        if !self.any_dirty() || self.quiet_close {
            return true;
        }
        let Some(eng) = text.as_mut() else {
            return true;
        };
        let mut dirty_names = Vec::new();
        if self.wheel_dirty() {
            dirty_names.push(i18n::tr("the wheel"));
        }
        if self.start_dirty() {
            dirty_names.push(i18n::tr("the Start button"));
        }
        let doc_label = dirty_names.join(i18n::tr(" and "));
        let choice = dialogs::show_unsaved_changes_dialog(
            conn,
            screen_num,
            self.win.window,
            eng,
            self.scale,
            self.light_theme,
            &doc_label,
            &mut || {
                let _ = self
                    .surface
                    .present(conn, self.win.window, self.win.gc, self.win.depth);
                let _ = conn.flush();
            },
        );
        match choice {
            UnsavedChoice::Cancel => {
                self.paint(conn, text, icons);
                false
            }
            UnsavedChoice::DontSave => true,
            UnsavedChoice::Save => {
                if self.wheel_dirty() && !self.save_wheel() {
                    self.tab = ConfigTab::Wheel;
                    self.paint(conn, text, icons);
                    return false;
                }
                if self.start_dirty() && !self.save_start() {
                    self.tab = ConfigTab::Start;
                    self.paint(conn, text, icons);
                    return false;
                }
                true
            }
        }
    }

    fn show_about(
        &mut self,
        conn: &RustConnection,
        screen_num: usize,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
    ) {
        if let Some(eng) = text.as_mut() {
            dialogs::show_about_dialog(
                conn,
                screen_num,
                self.win.window,
                eng,
                self.scale,
                self.light_theme,
                &AboutInfo {
                    app_name: model::display_name(),
                    version: VERSION,
                    summary: i18n::tr("Split Arc Blades radial preset wheel and Start button designer."),
                    bullets: &[
                        i18n::tr("Instant middle-click preset wheel with 2 to 6 customizable blades"),
                        i18n::tr("Atomic snapshot & restore for Proton, MangoHud, compositor & power plans"),
                        i18n::tr("3×3 Start button logo designer with per-program rules and live previews"),
                    ],
                    shortcuts: &[
                        ("1–6", i18n::tr("Pick preset on wheel")),
                        ("Esc", i18n::tr("Close wheel or dialog")),
                        ("Ctrl+S", i18n::tr("Save active tab")),
                        ("Ctrl+F", i18n::tr("Filter presets or patterns")),
                        ("F1", i18n::tr("About Performance Presets")),
                    ],
                    footer: "NFUA OS",
                },
                &mut || {
                    let _ = self
                        .surface
                        .present(conn, self.win.window, self.win.gc, self.win.depth);
                    let _ = conn.flush();
                },
            );
        }
        self.paint(conn, text, icons);
    }

    // -----------------------------------------------------------------------
    // Event Handling
    // -----------------------------------------------------------------------

    pub fn handle_configure(&mut self, conn: &RustConnection, w: u32, h: u32) {
        if w > 0 && h > 0 && (w != self.w || h != self.h) {
            self.w = w;
            self.h = h;
            self.surface.ensure_size(conn, w, h);
            self.needs_repaint = true;
        }
    }

    pub fn handle_client_message(
        &mut self,
        conn: &RustConnection,
        screen_num: usize,
        ev: &ClientMessageEvent,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
    ) -> ConfigAction {
        if ev.type_ == self.win.wm_protocols
            && ev.data.as_data32()[0] == self.win.wm_delete_window
            && self.try_close(conn, screen_num, text, icons)
        {
            return ConfigAction::Closed;
        }
        ConfigAction::None
    }

    pub fn handle_selection_request(
        &mut self,
        conn: &RustConnection,
        req: &x11rb::protocol::xproto::SelectionRequestEvent,
    ) {
        if let Some(ref clip) = self.clipboard {
            clip.handle_selection_request(conn, req);
        }
    }

    pub fn handle_selection_clear(&mut self, ev: &x11rb::protocol::xproto::SelectionClearEvent) {
        if let Some(ref mut clip) = self.clipboard {
            clip.handle_selection_clear(ev);
        }
    }

    fn hit_at(&self, px: i32, py: i32) -> Option<HitBox> {
        for hb in self.hits.iter().rev() {
            if hb.rect.contains(px, py) {
                return Some(*hb);
            }
        }
        None
    }

    fn wheel_preview_slice_at(&self, px: i32, py: i32) -> Option<usize> {
        let r = self.wheel_preview_rect;
        if !r.contains(px, py) || self.items.is_empty() {
            return None;
        }
        let cx = r.x as f32 + r.w as f32 * 0.5;
        let cy = r.y as f32 + r.h as f32 * 0.5;
        let dx = px as f32 - cx;
        let dy = py as f32 - cy;
        let dist = (dx * dx + dy * dy).sqrt();
        let sc = r.w as f32 / (2.0 * OUTER_BOUND);
        if dist < R_IN * sc || dist > R_CHASSIS * sc {
            return None;
        }
        let ang = (-dy).atan2(dx).to_degrees().rem_euclid(360.0);
        let order = model::wheel_order(&self.items);
        Some(index_for_angle(order.len(), ang))
    }

    pub fn handle_motion(&mut self, conn: &RustConnection, ev: &MotionNotifyEvent) {
        let px = ev.event_x as i32;
        let py = ev.event_y as i32;
        if let (Some(grab), Some(sb)) = (self.start_sb_drag, self.start_sb) {
            let ns = sb.drag_scroll(py, grab);
            if ns != self.start_scroll_y {
                self.start_scroll_y = ns;
                self.needs_repaint = true;
            }
            return;
        }
        let next_sb_hov = self.tab == ConfigTab::Start
            && self.start_sb.is_some_and(|sb| sb.hit_track(px, py));
        if next_sb_hov != self.start_sb_hover {
            self.start_sb_hover = next_sb_hov;
            self.needs_repaint = true;
        }
        let hb = if next_sb_hov { None } else { self.hit_at(px, py) };
        let new_id = hb.filter(|b| b.enabled).map(|b| b.id);
        let mut cursor = hb
            .filter(|b| b.enabled)
            .map(|b| b.cursor)
            .unwrap_or(CursorKind::Arrow);

        if self.tab == ConfigTab::Wheel {
            let new_wh = match self.wheel_preview_slice_at(px, py) {
                Some(idx) => {
                    cursor = CursorKind::Pointer;
                    HoverTarget::Slice(idx)
                }
                None => HoverTarget::None,
            };
            if new_wh != self.wheel_hover {
                self.wheel_hover = new_wh;
                self.needs_repaint = true;
            }
        }
        if new_id != self.hover_hit {
            self.hover_hit = new_id;
            self.needs_repaint = true;
        }
        self.cursors.set(conn, self.win.window, cursor);
    }

    pub fn handle_button_release(&mut self, ev: &ButtonReleaseEvent) {
        if ev.detail == 1 && self.start_sb_drag.take().is_some() {
            let px = ev.event_x as i32;
            let py = ev.event_y as i32;
            self.start_sb_hover = self.tab == ConfigTab::Start
                && self.start_sb.is_some_and(|sb| sb.hit_track(px, py));
            self.needs_repaint = true;
        }
    }

    pub fn handle_leave(&mut self, conn: &RustConnection) {
        let mut ch = false;
        if self.hover_hit.is_some() || self.wheel_hover != HoverTarget::None {
            self.hover_hit = None;
            self.wheel_hover = HoverTarget::None;
            ch = true;
        }
        if self.start_sb_drag.is_none() && self.start_sb_hover {
            self.start_sb_hover = false;
            ch = true;
        }
        if ch {
            self.needs_repaint = true;
        }
        self.cursors.set(conn, self.win.window, CursorKind::Arrow);
    }

    fn popup_menu(
        &mut self,
        conn: &RustConnection,
        screen_num: usize,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
        items: &[MenuItem],
        root_pos: (i32, i32),
    ) -> Option<String> {
        let (root_x, root_y) = root_pos;
        let eng = text.as_mut()?;
        let res = show_context_menu_with_expose(
            conn,
            screen_num,
            eng,
            icons,
            items,
            root_x,
            root_y,
            self.scale,
            None,
            Some(self.light_theme),
            Some(&mut || {
                let _ = self
                    .surface
                    .present(conn, self.win.window, self.win.gc, self.win.depth);
                let _ = conn.flush();
            }),
        );
        self.needs_repaint = true;
        res
    }

    fn rect_bottom_left_root(&self, conn: &RustConnection, r: Rect) -> (i32, i32) {
        if let Ok(ck) = conn.translate_coordinates(
            self.win.window,
            self.win.root,
            r.x as i16,
            (r.y + r.h) as i16,
        ) {
            if let Ok(rep) = ck.reply() {
                return (rep.dst_x as i32, rep.dst_y as i32);
            }
        }
        (r.x, r.y + r.h)
    }

    fn active_text_mut(&mut self) -> Option<(&mut String, usize)> {
        match self.focus {
            FocusField::PresetName => self.items.get_mut(self.cur_preset).map(|p| (&mut p.name, 32)),
            FocusField::PatternName => {
                if self.is_current_pattern_builtin() {
                    None
                } else {
                    self.current_pattern_mut().map(|p| (&mut p.name, 60))
                }
            }
            FocusField::RuleProgram => self
                .cur_rule
                .and_then(|i| self.logo_data.rules.get_mut(i))
                .map(|r| (&mut r.value, 256)),
            FocusField::FilterInput => Some((&mut self.filter_text, 64)),
            FocusField::None => None,
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn handle_button_press(
        &mut self,
        conn: &RustConnection,
        screen_num: usize,
        ev: &ButtonPressEvent,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
    ) -> ConfigAction {
        let px = ev.event_x as i32;
        let py = ev.event_y as i32;

        // Wheel events (Buttons 4/5/6/7) via WheelCoalescer
        if let Some(dir) = WheelCoalescer::dir_from_button(ev.detail) {
            // Spin boxes step once per physical notch; the page scrolls on every event.
            let delta = dir;
            if let Some(hb) = self.hit_at(px, py) {
                let is_spin = matches!(
                    hb.id,
                    HitId::SpinFpsCapBody
                        | HitId::SpinFpsCapUp
                        | HitId::SpinFpsCapDown
                        | HitId::SpinGpuWattsBody
                        | HitId::SpinGpuWattsUp
                        | HitId::SpinGpuWattsDown
                        | HitId::SpinGlowStrBody
                        | HitId::SpinGlowStrUp
                        | HitId::SpinGlowStrDown
                        | HitId::SpinGlowSizeBody
                        | HitId::SpinGlowSizeUp
                        | HitId::SpinGlowSizeDown
                        | HitId::SpinPeriodBody
                        | HitId::SpinPeriodUp
                        | HitId::SpinPeriodDown
                );
                if hb.enabled {
                    if is_spin && !self.wheel_coalescer.accept(dir, ev.time) {
                        return ConfigAction::None;
                    }
                    match hb.id {
                        HitId::SpinFpsCapBody | HitId::SpinFpsCapUp | HitId::SpinFpsCapDown => {
                            self.step_fps_cap(delta * 5);
                            return ConfigAction::None;
                        }
                        HitId::SpinGpuWattsBody | HitId::SpinGpuWattsUp | HitId::SpinGpuWattsDown => {
                            self.step_gpu_watts(delta * 5);
                            return ConfigAction::None;
                        }
                        HitId::SpinGlowStrBody | HitId::SpinGlowStrUp | HitId::SpinGlowStrDown => {
                            self.step_glow_strength(delta * 5);
                            return ConfigAction::None;
                        }
                        HitId::SpinGlowSizeBody | HitId::SpinGlowSizeUp | HitId::SpinGlowSizeDown => {
                            self.step_glow_size(delta * 5);
                            return ConfigAction::None;
                        }
                        HitId::SpinPeriodBody | HitId::SpinPeriodUp | HitId::SpinPeriodDown => {
                            self.step_period(delta * 100);
                            return ConfigAction::None;
                        }
                        _ => {}
                    }
                }
            }
            if self.tab == ConfigTab::Start && self.start_max_scroll > 0 {
                let step = (18.0 * self.scale).round() as i32;
                self.start_scroll_y = (self.start_scroll_y - delta * step).clamp(0, self.start_max_scroll);
                self.needs_repaint = true;
            }
            return ConfigAction::None;
        }

        // Right click context menus
        if ev.detail == 3 {
            let rx = ev.root_x as i32;
            let ry = ev.root_y as i32;
            if let Some(hb) = self.hit_at(px, py) {
                match hb.id {
                    HitId::LogoTile(idx) if hb.enabled => {
                        self.open_tile_menu(conn, screen_num, text, icons, idx, (rx, ry));
                        return ConfigAction::None;
                    }
                    HitId::PresetRow(idx) => {
                        if idx < self.items.len() {
                            self.cur_preset = idx;
                            self.sync_spinboxes_from_current();
                            let can_del = self.items.len() > MIN_PRESETS;
                            let can_up = idx > 0;
                            let can_down = idx + 1 < self.items.len();
                            let can_apply = self.automation_gate.is_none();
                            let menu = vec![
                                MenuItem::action("apply", i18n::tr("Apply now")).with_enabled(can_apply),
                                MenuItem::Separator,
                                MenuItem::action("up", i18n::tr("Move Up")).with_enabled(can_up),
                                MenuItem::action("down", i18n::tr("Move Down")).with_enabled(can_down),
                                MenuItem::Separator,
                                MenuItem::action("remove", i18n::tr("Remove"))
                                    .with_enabled(can_del)
                                    .with_danger(),
                            ];
                            if let Some(act) =
                                self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry))
                            {
                                match act.as_str() {
                                    "apply" => return self.trigger_apply_now(),
                                    "up" => self.move_preset(-1),
                                    "down" => self.move_preset(1),
                                    "remove" => self.remove_preset(),
                                    _ => {}
                                }
                            }
                        }
                        return ConfigAction::None;
                    }
                    HitId::InputPresetName
                    | HitId::InputPatternName
                    | HitId::InputRuleProgram
                    | HitId::FilterInput => {
                        self.focus = match hb.id {
                            HitId::InputPresetName => FocusField::PresetName,
                            HitId::InputPatternName => FocusField::PatternName,
                            HitId::InputRuleProgram => FocusField::RuleProgram,
                            _ => FocusField::FilterInput,
                        };
                        let menu = vec![
                            MenuItem::action("cut", i18n::tr("Cut")).with_shortcut("Ctrl+X"),
                            MenuItem::action("copy", i18n::tr("Copy")).with_shortcut("Ctrl+C"),
                            MenuItem::action("paste", i18n::tr("Paste")).with_shortcut("Ctrl+V"),
                            MenuItem::Separator,
                            MenuItem::action("clear", i18n::tr("Clear")),
                        ];
                        if let Some(act) =
                            self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry))
                        {
                            self.run_text_edit_cmd(conn, &act);
                        }
                        return ConfigAction::None;
                    }
                    _ => {}
                }
            }
            return ConfigAction::None;
        }

        if ev.detail != 1 {
            return ConfigAction::None;
        }

        if self.tab == ConfigTab::Start {
            if let Some(sb) = self.start_sb {
                if let Some((grab, jump)) = sb.on_press(px, py) {
                    self.start_sb_drag = Some(grab);
                    self.start_sb_hover = true;
                    if let Some(ns) = jump {
                        self.start_scroll_y = ns;
                    }
                    self.needs_repaint = true;
                    return ConfigAction::None;
                }
            }
        }

        let Some(hb) = self.hit_at(px, py) else {
            self.focus = FocusField::None;
            self.needs_repaint = true;
            return ConfigAction::None;
        };
        if !hb.enabled {
            return ConfigAction::None;
        }

        // Clear text focus unless clicking a text input
        if !matches!(
            hb.id,
            HitId::InputPresetName
                | HitId::InputPatternName
                | HitId::InputRuleProgram
                | HitId::FilterInput
        ) {
            self.focus = FocusField::None;
        }

        match hb.id {
            HitId::Tab(t) => self.show_tab(t),
            HitId::BtnAbout => self.show_about(conn, screen_num, text, icons),
            HitId::BtnDefaults => {
                self.items = model::default_presets();
                self.cur_preset = 0;
                self.sync_spinboxes_from_current();
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::BtnApply => return self.trigger_apply_now(),
            HitId::BtnSave => {
                self.save_active();
            }
            HitId::BtnSaveApply => return self.trigger_save_and_apply(),
            HitId::BtnClose => {
                if self.try_close(conn, screen_num, text, icons) {
                    return ConfigAction::Closed;
                }
            }
            HitId::FilterInput => {
                self.focus = FocusField::FilterInput;
                self.caret = self.filter_text.chars().count();
                self.needs_repaint = true;
            }
            HitId::FilterClear => {
                self.filter_text.clear();
                self.filter_open = false;
                self.focus = FocusField::None;
                self.needs_repaint = true;
            }
            // Wheel tab
            HitId::PresetRow(i) => {
                if i < self.items.len() {
                    self.cur_preset = i;
                    self.sync_spinboxes_from_current();
                    self.needs_repaint = true;
                }
            }
            HitId::PresetAdd => self.add_preset(),
            HitId::PresetRemove => self.remove_preset(),
            HitId::PresetUp => self.move_preset(-1),
            HitId::PresetDown => self.move_preset(1),
            HitId::InputPresetName => {
                self.focus = FocusField::PresetName;
                self.caret = self
                    .items
                    .get(self.cur_preset)
                    .map(|p| p.name.chars().count())
                    .unwrap_or(0);
                self.needs_repaint = true;
            }
            HitId::SwatchColour(idx) => {
                if let Some(&(_, hex)) = CURATED_NEON_SWATCHES.get(idx) {
                    if let Some(p) = self.items.get_mut(self.cur_preset) {
                        p.colour = hex.to_string();
                    }
                    self.update_dirty_status();
                    self.needs_repaint = true;
                }
            }
            HitId::BtnColour => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cur_col = self
                    .items
                    .get(self.cur_preset)
                    .map(|p| p.colour.clone())
                    .unwrap_or_else(|| "#ff374b".into());
                let presets_cols = [
                    ("Crimson Red (#ff374b)", "#ff374b"),
                    ("Electric Violet (#a855f7)", "#a855f7"),
                    ("Cyber Cyan (#00e5ff)", "#00e5ff"),
                    ("Emerald Frost (#10b981)", "#10b981"),
                    ("Pure Frost (#ffffff)", "#ffffff"),
                    ("Sky Blue (#38bdf8)", "#38bdf8"),
                    ("Solar Amber (#ff7a00)", "#ff7a00"),
                    ("Gold Spark (#f59e0b)", "#f59e0b"),
                    ("Teal Cyan (#14b8a6)", "#14b8a6"),
                    ("Royal Blue (#0078d7)", "#0078d7"),
                    ("Soft Purple (#8764b8)", "#8764b8"),
                    ("Neon Rose (#ec4899)", "#ec4899"),
                ];
                let menu: Vec<MenuItem> = presets_cols
                    .iter()
                    .map(|&(label, hex)| {
                        MenuItem::action(hex, i18n::tr(label)).with_mark(if cur_col.eq_ignore_ascii_case(hex) {
                            MenuMark::Radio
                        } else {
                            MenuMark::None
                        })
                    })
                    .collect();
                if let Some(hex) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if let Some(p) = self.items.get_mut(self.cur_preset) {
                        p.colour = hex;
                    }
                    self.update_dirty_status();
                }
            }
            HitId::IconPill(idx) => {
                if let Some(&slot) = ICONS.get(idx) {
                    if let Some(p) = self.items.get_mut(self.cur_preset) {
                        p.icon = slot.to_string();
                        p.icon_file = None;
                    }
                    self.update_dirty_status();
                    self.needs_repaint = true;
                }
            }
            HitId::FpsPill(choice) => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    match choice {
                        FpsPillChoice::AppDefault => {
                            self.fps_custom_mode = false;
                            p.settings.fps_cap = None;
                        }
                        FpsPillChoice::Uncapped => {
                            self.fps_custom_mode = false;
                            p.settings.fps_cap = Some(FpsCap::Fixed(0));
                        }
                        FpsPillChoice::Fixed(n) => {
                            self.fps_custom_mode = false;
                            self.fps_cap_spin = n;
                            p.settings.fps_cap = Some(FpsCap::Fixed(n));
                        }
                        FpsPillChoice::Auto => {
                            self.fps_custom_mode = false;
                            p.settings.fps_cap = Some(FpsCap::Auto);
                        }
                        FpsPillChoice::Custom => {
                            self.fps_custom_mode = true;
                            let n = self.fps_cap_spin.max(1);
                            self.fps_cap_spin = n;
                            p.settings.fps_cap = Some(FpsCap::Fixed(n));
                        }
                    }
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::VsyncPill(val) => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.settings.vsync = val;
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::PowerPlanPill(idx) => {
                let offered = self.offered_power_plans.clone();
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    if idx == 0 {
                        p.settings.power_plan = None;
                    } else if let Some(name) = offered.get(idx - 1) {
                        p.settings.power_plan = Some(name.clone());
                    }
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::GameModePill(val) => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.settings.gamemode = val;
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::GameModeCpuPill(idx) => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.settings.gamemode_cpu = match idx {
                        1 => Some("auto".into()),
                        2 => Some("manual".into()),
                        3 => Some("off".into()),
                        _ => None,
                    };
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::CompositorPill(val) => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.settings.compositor = val;
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::GpuLimitPill(on) => {
                let w = self.gpu_watts_spin.clamp(30, 1000);
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.settings.gpu_watts = if on { Some(w) } else { None };
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::BtnPicture => {
                // Offer Pictures directory image picker via menu (zero external dialog freeze)
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let pic_dir = nfua_common_rs::paths::home_dir().join("Pictures");
                let mut menu = Vec::new();
                if let Ok(rd) = std::fs::read_dir(&pic_dir) {
                    let mut files: Vec<_> = rd
                        .flatten()
                        .map(|e| e.path())
                        .filter(|p| {
                            p.is_file()
                                && p.extension()
                                    .and_then(|s| s.to_str())
                                    .is_some_and(|ext| {
                                        matches!(
                                            ext.to_ascii_lowercase().as_str(),
                                            "png" | "svg" | "jpg" | "jpeg"
                                        )
                                    })
                        })
                        .collect();
                    files.sort();
                    for f in files.into_iter().take(12) {
                        let lbl = f.file_name().and_then(|s| s.to_str()).unwrap_or("image");
                        menu.push(MenuItem::action(f.to_string_lossy().to_string(), lbl));
                    }
                }
                if menu.is_empty() {
                    menu.push(
                        MenuItem::action("none", i18n::tr("No pictures in ~/Pictures")).with_enabled(false),
                    );
                }
                if let Some(path) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if path != "none" {
                        if let Some(p) = self.items.get_mut(self.cur_preset) {
                            p.icon_file = Some(path);
                        }
                        self.update_dirty_status();
                    }
                }
            }
            HitId::BtnUseIcon => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.icon_file = None;
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::ChkShowText => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.show_text = !p.show_text;
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::ChkRestore => {
                if let Some(p) = self.items.get_mut(self.cur_preset) {
                    p.restore = !p.restore;
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::SpinFpsCapUp => self.step_fps_cap(5),
            HitId::SpinFpsCapDown => self.step_fps_cap(-5),
            HitId::SpinFpsCapBody => {}
            HitId::SpinGpuWattsUp => self.step_gpu_watts(5),
            HitId::SpinGpuWattsDown => self.step_gpu_watts(-5),
            HitId::SpinGpuWattsBody => {}
            HitId::SegPrevDark => {
                self.preview_light = false;
                self.needs_repaint = true;
            }
            HitId::SegPrevLight => {
                self.preview_light = true;
                self.needs_repaint = true;
            }
            HitId::WheelPreviewArea => {
                if let Some(sidx) = self.wheel_preview_slice_at(px, py) {
                    let order = model::wheel_order(&self.items);
                    if let Some(target) = order.get(sidx) {
                        if let Some(pos) = self.items.iter().position(|p| p.id == target.id) {
                            self.cur_preset = pos;
                            self.sync_spinboxes_from_current();
                            self.needs_repaint = true;
                        }
                    }
                }
            }
            // Start button tab
            HitId::ChkEffects => {
                self.effects = !self.effects;
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::ChkPrivacy => {
                if !self.effects {
                    self.privacy = !self.privacy;
                    self.update_dirty_status();
                    self.needs_repaint = true;
                }
            }
            HitId::PatternRow(idx) => {
                let ids: Vec<String> = self.all_patterns().into_iter().map(|p| p.id.clone()).collect();
                if let Some(pid) = ids.get(idx) {
                    self.cur_pat_id = pid.clone();
                    self.anim_phase = 0.0;
                    self.needs_repaint = true;
                }
            }
            HitId::PatNew => self.new_pattern(None, None),
            HitId::PatDup => {
                if let Some(cur) = self.current_pattern().cloned() {
                    let base_name = if cur.builtin {
                        i18n::tr_dyn(&cur.name).into_owned()
                    } else {
                        cur.name.clone()
                    };
                    let nm = if i18n::current_locale() == "en" {
                        format!("{base_name} copy")
                    } else {
                        format!("{base_name} ({})", i18n::tr("Copy"))
                    };
                    self.new_pattern(Some(cur), Some(nm));
                }
            }
            HitId::PatDel => self.delete_pattern(),
            HitId::InputPatternName => {
                if !self.is_current_pattern_builtin() {
                    self.focus = FocusField::PatternName;
                    self.caret = self
                        .current_pattern()
                        .map(|p| p.name.chars().count())
                        .unwrap_or(0);
                    self.needs_repaint = true;
                }
            }
            HitId::LogoTile(idx) => {
                if !self.is_current_pattern_builtin() {
                    if let Some(brush) = self.active_brush.clone() {
                        self.paint_logo_tile(idx, brush);
                    } else {
                        let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                        self.open_tile_menu(conn, screen_num, text, icons, idx, (rx, ry));
                    }
                }
            }
            HitId::BrushMode(m) => {
                self.active_brush = match m {
                    1 => Some("base".into()),
                    2 => Some("ink".into()),
                    3 => Some("accent".into()),
                    4 => Some("off".into()),
                    _ => None,
                };
                self.needs_repaint = true;
            }
            HitId::BrushQuick(q) => {
                if let Some(&(_, hex)) = QUICK_COLOURS.get(q) {
                    self.active_brush = Some(hex.to_string());
                    self.needs_repaint = true;
                }
            }
            HitId::BrushCustom => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cols = [
                    ("Crimson (#ff374b)", "#ff374b"),
                    ("Sky (#38bdf8)", "#38bdf8"),
                    ("Gold (#ffd60a)", "#ffd60a"),
                    ("Mint (#10b981)", "#10b981"),
                    ("Magenta (#ec4899)", "#ec4899"),
                    ("White (#ffffff)", "#ffffff"),
                    ("Slate (#48515d)", "#48515d"),
                ];
                let menu: Vec<MenuItem> = cols
                    .iter()
                    .map(|&(l, h)| MenuItem::action(h, i18n::tr(l)))
                    .collect();
                if let Some(hex) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    self.active_brush = Some(hex);
                    self.needs_repaint = true;
                }
            }
            HitId::ComboOffTiles => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cur = self
                    .current_pattern()
                    .map(|p| p.off.clone())
                    .unwrap_or_else(|| "hidden".into());
                let menu = vec![
                    MenuItem::action("hidden", i18n::tr("Not drawn"))
                        .with_mark(if cur == "hidden" { MenuMark::Radio } else { MenuMark::None }),
                    MenuItem::action("dark", i18n::tr("Dark squares"))
                        .with_mark(if cur == "dark" { MenuMark::Radio } else { MenuMark::None }),
                ];
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if let Some(p) = self.current_pattern_mut() {
                        p.off = v;
                    }
                    self.update_dirty_status();
                }
            }
            HitId::ComboLowContrast => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let opts = [
                    ("outline", i18n::tr("Thin outline")),
                    ("shade", i18n::tr("Shaded")),
                    ("as-is", i18n::tr("As they are")),
                ];
                let menu: Vec<MenuItem> = opts
                    .iter()
                    .map(|&(k, lbl)| {
                        MenuItem::action(k, lbl).with_mark(if self.low_contrast == k {
                            MenuMark::Radio
                        } else {
                            MenuMark::None
                        })
                    })
                    .collect();
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    self.low_contrast = v;
                    self.update_dirty_status();
                }
            }
            HitId::ChkGlow => {
                if let Some(p) = self.current_pattern_mut() {
                    if p.glow.is_some() {
                        p.glow = None;
                    } else {
                        p.glow = Some(GlowSpec {
                            colour: "accent".into(),
                            strength: 60,
                            size: 100,
                        });
                    }
                }
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::ComboGlowCol => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cur = self
                    .current_pattern()
                    .and_then(|p| p.glow.as_ref())
                    .map(|g| g.colour.clone())
                    .unwrap_or_else(|| "accent".into());
                let mut menu = vec![MenuItem::action("accent", i18n::tr("Accent colour"))
                    .with_mark(if cur == "accent" { MenuMark::Radio } else { MenuMark::None })];
                menu.push(MenuItem::Separator);
                for &(nm, hex) in QUICK_COLOURS {
                    menu.push(
                        MenuItem::action(hex, format!("{} ({hex})", i18n::tr(nm))).with_mark(
                            if cur.eq_ignore_ascii_case(hex) {
                                MenuMark::Radio
                            } else {
                                MenuMark::None
                            },
                        ),
                    );
                }
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if let Some(p) = self.current_pattern_mut() {
                        if let Some(ref mut g) = p.glow {
                            g.colour = v;
                        }
                    }
                    self.update_dirty_status();
                }
            }
            HitId::SpinGlowStrUp => self.step_glow_strength(5),
            HitId::SpinGlowStrDown => self.step_glow_strength(-5),
            HitId::SpinGlowStrBody => {}
            HitId::SpinGlowSizeUp => self.step_glow_size(5),
            HitId::SpinGlowSizeDown => self.step_glow_size(-5),
            HitId::SpinGlowSizeBody => {}
            HitId::ComboAnim => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cur = self
                    .current_pattern()
                    .map(|p| p.anim.clone())
                    .unwrap_or_else(|| "none".into());
                let menu: Vec<MenuItem> = ANIMS
                    .iter()
                    .map(|&a| {
                        let lbl = match a {
                            "pulse" => i18n::tr("Pulse"),
                            "breathe" => i18n::tr("Breathe"),
                            _ => i18n::tr("Steady"),
                        };
                        MenuItem::action(a, lbl)
                            .with_mark(if cur == a { MenuMark::Radio } else { MenuMark::None })
                    })
                    .collect();
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if let Some(p) = self.current_pattern_mut() {
                        p.anim = v;
                    }
                    self.update_dirty_status();
                }
            }
            HitId::SpinPeriodUp => self.step_period(100),
            HitId::SpinPeriodDown => self.step_period(-100),
            HitId::SpinPeriodBody => {}
            HitId::SegStyleClassic => {
                self.bar_style = "classic".into();
                self.needs_repaint = true;
            }
            HitId::SegStyleModern => {
                self.bar_style = "modern".into();
                self.needs_repaint = true;
            }
            HitId::ToggleLayers => {
                self.layers_expanded = !self.layers_expanded;
                self.needs_repaint = true;
            }
            HitId::RuleRow(idx) => {
                if idx < self.logo_data.rules.len() {
                    self.cur_rule = Some(idx);
                    self.needs_repaint = true;
                }
            }
            HitId::RuleAdd => {
                let pat = if !NO_RULES.contains(&self.cur_pat_id.as_str()) {
                    self.cur_pat_id.clone()
                } else {
                    self.logo_data
                        .patterns
                        .first()
                        .map(|p| p.id.clone())
                        .unwrap_or_else(|| "builtin:base".into())
                };
                self.logo_data.rules.push(ProgramRule {
                    by: "process".into(),
                    value: "program".into(),
                    when: "running".into(),
                    pattern: pat,
                    enabled: true,
                });
                self.cur_rule = Some(self.logo_data.rules.len() - 1);
                self.update_dirty_status();
                self.needs_repaint = true;
            }
            HitId::RuleDel => {
                if let Some(i) = self.cur_rule {
                    if i < self.logo_data.rules.len() {
                        self.logo_data.rules.remove(i);
                        self.cur_rule = if self.logo_data.rules.is_empty() {
                            None
                        } else {
                            Some(i.min(self.logo_data.rules.len() - 1))
                        };
                        self.update_dirty_status();
                        self.needs_repaint = true;
                    }
                }
            }
            HitId::RuleUp => self.move_rule(-1),
            HitId::RuleDown => self.move_rule(1),
            HitId::ChkRuleEnabled => {
                if let Some(i) = self.cur_rule {
                    if let Some(r) = self.logo_data.rules.get_mut(i) {
                        r.enabled = !r.enabled;
                        self.update_dirty_status();
                        self.needs_repaint = true;
                    }
                }
            }
            HitId::ComboRuleBy => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cur = self
                    .cur_rule
                    .and_then(|i| self.logo_data.rules.get(i))
                    .map(|r| r.by.clone())
                    .unwrap_or_else(|| "process".into());
                let menu: Vec<MenuItem> = BYS
                    .iter()
                    .map(|&k| {
                        let lbl = match k {
                            "exe" => i18n::tr("Program file (path or name)"),
                            "wm_class" => i18n::tr("Window class"),
                            _ => i18n::tr("Process name"),
                        };
                        MenuItem::action(k, lbl)
                            .with_mark(if cur == k { MenuMark::Radio } else { MenuMark::None })
                    })
                    .collect();
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if let Some(i) = self.cur_rule {
                        if let Some(r) = self.logo_data.rules.get_mut(i) {
                            r.by = v;
                            self.update_dirty_status();
                        }
                    }
                }
            }
            HitId::InputRuleProgram => {
                if self.cur_rule.is_some() {
                    self.focus = FocusField::RuleProgram;
                    self.caret = self
                        .cur_rule
                        .and_then(|i| self.logo_data.rules.get(i))
                        .map(|r| r.value.chars().count())
                        .unwrap_or(0);
                    self.needs_repaint = true;
                }
            }
            HitId::BtnRunningProgs => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let progs = model::running_programs();
                let mut menu: Vec<MenuItem> = progs
                    .into_iter()
                    .take(18)
                    .map(|n| MenuItem::action(n.clone(), n))
                    .collect();
                if menu.is_empty() {
                    menu.push(MenuItem::action("none", i18n::tr("No running programs")).with_enabled(false));
                }
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if v != "none" {
                        if let Some(i) = self.cur_rule {
                            if let Some(r) = self.logo_data.rules.get_mut(i) {
                                r.by = "process".into();
                                r.value = v;
                                self.update_dirty_status();
                            }
                        }
                    }
                }
            }
            HitId::ComboRuleWhen => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cur = self
                    .cur_rule
                    .and_then(|i| self.logo_data.rules.get(i))
                    .map(|r| r.when.clone())
                    .unwrap_or_else(|| "running".into());
                let menu: Vec<MenuItem> = WHENS
                    .iter()
                    .map(|&k| {
                        let lbl = if k == "front" {
                            i18n::tr("is in front")
                        } else if i18n::current_locale() == "en" {
                            "runs"
                        } else {
                            i18n::tr("Running")
                        };
                        MenuItem::action(k, lbl)
                            .with_mark(if cur == k { MenuMark::Radio } else { MenuMark::None })
                    })
                    .collect();
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if let Some(i) = self.cur_rule {
                        if let Some(r) = self.logo_data.rules.get_mut(i) {
                            r.when = v;
                            self.update_dirty_status();
                        }
                    }
                }
            }
            HitId::ComboRulePattern => {
                let (rx, ry) = self.rect_bottom_left_root(conn, hb.rect);
                let cur = self
                    .cur_rule
                    .and_then(|i| self.logo_data.rules.get(i))
                    .map(|r| r.pattern.clone())
                    .unwrap_or_default();
                let menu: Vec<MenuItem> = self
                    .all_patterns()
                    .into_iter()
                    .filter(|p| !NO_RULES.contains(&p.id.as_str()))
                    .map(|p| {
                        let pnm = if p.builtin {
                            i18n::tr_dyn(&p.name).into_owned()
                        } else {
                            p.name.clone()
                        };
                        MenuItem::action(p.id.clone(), pnm)
                            .with_mark(if cur == p.id { MenuMark::Radio } else { MenuMark::None })
                    })
                    .collect();
                if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
                    if let Some(i) = self.cur_rule {
                        if let Some(r) = self.logo_data.rules.get_mut(i) {
                            r.pattern = v;
                            self.update_dirty_status();
                        }
                    }
                }
            }
        }
        ConfigAction::None
    }

    fn open_tile_menu(
        &mut self,
        conn: &RustConnection,
        screen_num: usize,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
        idx: usize,
        pos: (i32, i32),
    ) {
        let (rx, ry) = pos;
        let cur = self
            .current_pattern()
            .map(|p| p.squares[idx].clone())
            .unwrap_or_default();
        let mut menu = Vec::new();
        for &(nm, hex) in QUICK_COLOURS {
            menu.push(MenuItem::action(hex, i18n::tr(nm)).with_mark(if cur.eq_ignore_ascii_case(hex) {
                MenuMark::Radio
            } else {
                MenuMark::None
            }));
        }
        menu.push(MenuItem::Separator);
        for &(k, lbl) in &[
            ("ink", "Ink (auto light/dark)"),
            ("accent", "Accent colour"),
            ("off", "Off (transparent)"),
            ("base", "Base (inherits preset/theme)"),
        ] {
            menu.push(
                MenuItem::action(k, i18n::tr(lbl))
                    .with_mark(if cur == k { MenuMark::Radio } else { MenuMark::None }),
            );
        }
        if let Some(v) = self.popup_menu(conn, screen_num, text, icons, &menu, (rx, ry)) {
            self.paint_logo_tile(idx, v);
        }
    }

    fn trigger_apply_now(&mut self) -> ConfigAction {
        if self.automation_gate.is_some() {
            return ConfigAction::None;
        }
        if self.wheel_dirty() && !self.save_wheel() {
            return ConfigAction::None;
        }
        if let Some(p) = self.items.get(self.cur_preset).cloned() {
            self.active_id = Some(p.id.clone());
            self.status_kind = StatusKind::Normal;
            self.status_text = format!("{}: {}", i18n::tr("Apply"), i18n::tr_dyn(&p.name));
            self.needs_repaint = true;
            return ConfigAction::ApplyPreset(p);
        }
        ConfigAction::None
    }

    fn trigger_save_and_apply(&mut self) -> ConfigAction {
        if !self.save_wheel() {
            return ConfigAction::None;
        }
        if self.automation_gate.is_some() {
            self.status_kind = StatusKind::Saved;
            self.status_text = i18n::tr("Saved (automation session: apply disabled).").into();
            self.needs_repaint = true;
            return ConfigAction::None;
        }
        if let Some(p) = self.items.get(self.cur_preset).cloned() {
            self.active_id = Some(p.id.clone());
            self.status_kind = StatusKind::Saved;
            self.status_text = format!("{} · {}", i18n::tr("Saved"), i18n::tr_dyn(&p.name));
            self.needs_repaint = true;
            return ConfigAction::ApplyPreset(p);
        }
        ConfigAction::None
    }

    fn add_preset(&mut self) {
        if self.items.len() >= MAX_PRESETS {
            return;
        }
        let mut n = 1usize;
        while self
            .items
            .iter()
            .any(|p| p.name.eq_ignore_ascii_case(&format!("Preset {n}")))
        {
            n += 1;
        }
        let pbase = i18n::tr("Preset");
        let name = format!("{pbase} {n}");
        self.items.push(Preset {
            id: format!("preset-{n}"),
            name,
            colour: "#8764b8".into(),
            icon: "presets.custom".into(),
            icon_file: None,
            show_text: true,
            restore: false,
            settings: PresetSettings::default(),
        });
        self.cur_preset = self.items.len() - 1;
        self.sync_spinboxes_from_current();
        self.update_dirty_status();
        self.needs_repaint = true;
    }

    fn remove_preset(&mut self) {
        if self.items.len() <= MIN_PRESETS || self.cur_preset >= self.items.len() {
            return;
        }
        self.items.remove(self.cur_preset);
        self.cur_preset = self.cur_preset.min(self.items.len() - 1);
        self.sync_spinboxes_from_current();
        self.update_dirty_status();
        self.needs_repaint = true;
    }

    fn move_preset(&mut self, step: isize) {
        let j = self.cur_preset as isize + step;
        if j < 0 || j as usize >= self.items.len() {
            return;
        }
        self.items.swap(self.cur_preset, j as usize);
        self.cur_preset = j as usize;
        self.update_dirty_status();
        self.needs_repaint = true;
    }

    fn new_pattern(&mut self, base: Option<LogoPattern>, base_name: Option<String>) {
        let mut pat = base.unwrap_or(LogoPattern {
            id: String::new(),
            name: String::new(),
            squares: std::array::from_fn(|_| "base".to_string()),
            off: "hidden".into(),
            glow: None,
            anim: "none".into(),
            period_ms: 2400,
            builtin: false,
        });
        pat.builtin = false;
        let want_name = base_name.unwrap_or_else(|| i18n::tr("My pattern").into());
        let existing_names: Vec<String> = self
            .all_patterns()
            .into_iter()
            .map(|p| fold_name(&p.name))
            .collect();
        let mut nm = want_name.clone();
        let mut n = 2usize;
        while existing_names.contains(&fold_name(&nm)) {
            nm = format!("{want_name} {n}");
            n += 1;
        }
        pat.name = nm.clone();
        let pid = model::new_pattern_id(&self.logo_data, &nm);
        pat.id = pid.clone();
        self.logo_data.patterns.push(pat);
        self.cur_pat_id = pid;
        self.update_dirty_status();
        self.needs_repaint = true;
    }

    fn delete_pattern(&mut self) {
        if self.is_current_pattern_builtin() {
            return;
        }
        let used = self
            .logo_data
            .rules
            .iter()
            .filter(|r| r.pattern == self.cur_pat_id)
            .count();
        if used > 0 {
            self.status_kind = StatusKind::Error;
            self.status_text = if i18n::current_locale() == "en" {
                format!("Not deleted: {used} rule(s) use this pattern; change them first.")
            } else {
                format!(
                    "{}: {} ({used})",
                    i18n::tr("Error"),
                    i18n::tr("Active Rules")
                )
            };
            self.needs_repaint = true;
            return;
        }
        let id = self.cur_pat_id.clone();
        self.logo_data.patterns.retain(|p| p.id != id);
        self.cur_pat_id = self
            .logo_data
            .builtins
            .first()
            .map(|p| p.id.clone())
            .unwrap_or_else(|| "builtin:base".into());
        self.update_dirty_status();
        self.needs_repaint = true;
    }

    fn move_rule(&mut self, step: isize) {
        let Some(i) = self.cur_rule else { return };
        let j = i as isize + step;
        if j < 0 || j as usize >= self.logo_data.rules.len() {
            return;
        }
        self.logo_data.rules.swap(i, j as usize);
        self.cur_rule = Some(j as usize);
        self.update_dirty_status();
        self.needs_repaint = true;
    }

    fn step_fps_cap(&mut self, delta: i32) {
        self.fps_cap_spin = (self.fps_cap_spin as i32 + delta).clamp(1, 1000) as u32;
        if let Some(p) = self.items.get_mut(self.cur_preset) {
            if matches!(p.settings.fps_cap, Some(FpsCap::Fixed(n)) if n > 0) {
                p.settings.fps_cap = Some(FpsCap::Fixed(self.fps_cap_spin));
                self.update_dirty_status();
                self.needs_repaint = true;
            }
        }
    }

    fn step_gpu_watts(&mut self, delta: i32) {
        self.gpu_watts_spin = (self.gpu_watts_spin as i32 + delta).clamp(30, 1000) as u32;
        if let Some(p) = self.items.get_mut(self.cur_preset) {
            if p.settings.gpu_watts.is_some() {
                p.settings.gpu_watts = Some(self.gpu_watts_spin);
                self.update_dirty_status();
                self.needs_repaint = true;
            }
        }
    }

    fn step_glow_strength(&mut self, delta: i32) {
        if let Some(p) = self.current_pattern_mut() {
            if let Some(ref mut g) = p.glow {
                g.strength = (g.strength as i32 + delta).clamp(0, 100) as u32;
                self.update_dirty_status();
                self.needs_repaint = true;
            }
        }
    }

    fn step_glow_size(&mut self, delta: i32) {
        if let Some(p) = self.current_pattern_mut() {
            if let Some(ref mut g) = p.glow {
                g.size = (g.size as i32 + delta).clamp(40, 100) as u32;
                self.update_dirty_status();
                self.needs_repaint = true;
            }
        }
    }

    fn step_period(&mut self, delta: i32) {
        if let Some(p) = self.current_pattern_mut() {
            if p.anim != "none" {
                p.period_ms = (p.period_ms as i32 + delta).clamp(600, 10000) as u32;
                self.update_dirty_status();
                self.needs_repaint = true;
            }
        }
    }

    fn run_text_edit_cmd(&mut self, conn: &RustConnection, cmd: &str) {
        let win = self.win.window;
        match cmd {
            "copy" => {
                if let Some((s, _)) = self.active_text_mut() {
                    let txt = s.clone();
                    if let Some(ref mut clip) = self.clipboard {
                        clip.set_text(conn, win, txt);
                    }
                }
            }
            "cut" => {
                let mut copied = None;
                if let Some((s, _)) = self.active_text_mut() {
                    copied = Some(s.clone());
                    s.clear();
                }
                if let Some(txt) = copied {
                    self.caret = 0;
                    if let Some(ref mut clip) = self.clipboard {
                        clip.set_text(conn, win, txt);
                    }
                    self.update_dirty_status();
                    self.needs_repaint = true;
                }
            }
            "paste" => {
                let pasted = self
                    .clipboard
                    .as_mut()
                    .and_then(|c| c.read_text(conn, win, false, Duration::from_millis(120)));
                if let Some(txt) = pasted {
                    let clean: String = txt.chars().filter(|c| !c.is_control()).collect();
                    let caret = self.caret;
                    if let Some((s, max_len)) = self.active_text_mut() {
                        let mut chars: Vec<char> = s.chars().collect();
                        let pos = caret.min(chars.len());
                        let room = max_len.saturating_sub(chars.len());
                        let ins: Vec<char> = clean.chars().take(room).collect();
                        let add = ins.len();
                        chars.splice(pos..pos, ins);
                        *s = chars.into_iter().collect();
                        self.caret = pos + add;
                        self.update_dirty_status();
                        self.needs_repaint = true;
                    }
                }
            }
            "clear" => {
                if let Some((s, _)) = self.active_text_mut() {
                    s.clear();
                    self.caret = 0;
                    self.update_dirty_status();
                    self.needs_repaint = true;
                }
            }
            _ => {}
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn handle_key_press(
        &mut self,
        conn: &RustConnection,
        screen_num: usize,
        ev: &KeyPressEvent,
        phys_keys: &PhysicalKeys,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
    ) -> ConfigAction {
        let kc = ev.detail;
        let ctrl = ev.state.contains(KeyButMask::CONTROL);

        if phys_keys.is_keycode(kc, XK_F1) {
            self.show_about(conn, screen_num, text, icons);
            return ConfigAction::None;
        }
        if ctrl && phys_keys.is_keycode(kc, b's' as u32) {
            self.save_active();
            return ConfigAction::None;
        }
        if ctrl && phys_keys.is_keycode(kc, b'f' as u32) {
            self.filter_open = !self.filter_open;
            if self.filter_open {
                self.focus = FocusField::FilterInput;
                self.caret = self.filter_text.chars().count();
            } else {
                self.filter_text.clear();
                self.focus = FocusField::None;
            }
            self.needs_repaint = true;
            return ConfigAction::None;
        }
        if ctrl && phys_keys.is_keycode(kc, b'c' as u32) && self.focus != FocusField::None {
            self.run_text_edit_cmd(conn, "copy");
            return ConfigAction::None;
        }
        if ctrl && phys_keys.is_keycode(kc, b'x' as u32) && self.focus != FocusField::None {
            self.run_text_edit_cmd(conn, "cut");
            return ConfigAction::None;
        }
        if ctrl && phys_keys.is_keycode(kc, b'v' as u32) && self.focus != FocusField::None {
            self.run_text_edit_cmd(conn, "paste");
            return ConfigAction::None;
        }
        if ctrl && phys_keys.is_keycode(kc, XK_TAB) {
            self.show_tab(match self.tab {
                ConfigTab::Wheel => ConfigTab::Start,
                ConfigTab::Start => ConfigTab::Wheel,
            });
            return ConfigAction::None;
        }
        if phys_keys.is_keycode(kc, XK_ESCAPE) {
            if self.filter_open {
                self.filter_open = false;
                self.filter_text.clear();
                self.focus = FocusField::None;
                self.needs_repaint = true;
                return ConfigAction::None;
            }
            if self.focus != FocusField::None {
                self.focus = FocusField::None;
                self.needs_repaint = true;
                return ConfigAction::None;
            }
            if self.try_close(conn, screen_num, text, icons) {
                return ConfigAction::Closed;
            }
            return ConfigAction::None;
        }

        // Focused text editing
        if self.focus != FocusField::None {
            if phys_keys.is_keycode(kc, XK_RETURN) || phys_keys.is_keycode(kc, XK_KP_ENTER) {
                self.focus = FocusField::None;
                self.needs_repaint = true;
                return ConfigAction::None;
            }
            let cur_caret = self.caret;
            let focus = self.focus;
            if let Some((s, max_len)) = self.active_text_mut() {
                let mut chars: Vec<char> = s.chars().collect();
                let pos = cur_caret.min(chars.len());
                if phys_keys.is_keycode(kc, XK_BACKSPACE) {
                    if pos > 0 {
                        chars.remove(pos - 1);
                        *s = chars.into_iter().collect();
                        self.caret = pos - 1;
                        if focus != FocusField::FilterInput {
                            self.update_dirty_status();
                        }
                        self.needs_repaint = true;
                    }
                    return ConfigAction::None;
                }
                if phys_keys.is_keycode(kc, XK_DELETE) {
                    if pos < chars.len() {
                        chars.remove(pos);
                        *s = chars.into_iter().collect();
                        if focus != FocusField::FilterInput {
                            self.update_dirty_status();
                        }
                        self.needs_repaint = true;
                    }
                    return ConfigAction::None;
                }
                if phys_keys.is_keycode(kc, XK_LEFT) {
                    self.caret = pos.saturating_sub(1);
                    self.needs_repaint = true;
                    return ConfigAction::None;
                }
                if phys_keys.is_keycode(kc, XK_RIGHT) {
                    self.caret = (pos + 1).min(chars.len());
                    self.needs_repaint = true;
                    return ConfigAction::None;
                }
                if phys_keys.is_keycode(kc, XK_HOME) {
                    self.caret = 0;
                    self.needs_repaint = true;
                    return ConfigAction::None;
                }
                if phys_keys.is_keycode(kc, XK_END) {
                    self.caret = chars.len();
                    self.needs_repaint = true;
                    return ConfigAction::None;
                }
                if !ctrl {
                    // Active layout group (Ukrainian, accented Latin...), not just group-0 ASCII.
                    let typed = crate::typing::typed_char(conn, kc, ev.state);
                    if let Some(new_caret) = typed.and_then(|ch| insert_typed(s, pos, max_len, ch)) {
                        self.caret = new_caret;
                        if focus != FocusField::FilterInput {
                            self.update_dirty_status();
                        }
                        self.needs_repaint = true;
                    }
                }
            }
            return ConfigAction::None;
        }

        // Unfocused list navigation
        if self.tab == ConfigTab::Wheel {
            if phys_keys.is_keycode(kc, XK_UP) && self.cur_preset > 0 {
                self.cur_preset -= 1;
                self.sync_spinboxes_from_current();
                self.needs_repaint = true;
            } else if phys_keys.is_keycode(kc, XK_DOWN) && self.cur_preset + 1 < self.items.len() {
                self.cur_preset += 1;
                self.sync_spinboxes_from_current();
                self.needs_repaint = true;
            }
        }
        ConfigAction::None
    }

    // -----------------------------------------------------------------------
    // 1:1 Painting Engine
    // -----------------------------------------------------------------------

    fn px(&self, logical: f32) -> i32 {
        (logical * self.scale).round() as i32
    }

    fn measure_ui_w(
        &self,
        text: &mut Option<TextEngine>,
        s: &str,
        lpx: f32,
        role: FontRole,
        fallback_logical: f32,
    ) -> i32 {
        text.as_mut()
            .map(|e| e.measure_width(s, lpx, self.scale, role))
            .unwrap_or_else(|| self.px(fallback_logical))
    }

    fn distributed_widths(
        &self,
        text: &mut Option<TextEngine>,
        labels: &[&str],
        total_w: i32,
        gap: i32,
    ) -> Vec<i32> {
        let n = labels.len();
        if n == 0 {
            return Vec::new();
        }
        let avail = (total_w - (n as i32 - 1) * gap).max(n as i32 * 16);
        let desired: Vec<i32> = labels
            .iter()
            .map(|lbl| self.measure_ui_w(text, lbl, UI_LPX, FontRole::UiRegular, 56.0) + self.px(16.0))
            .collect();
        let sum: i32 = desired.iter().sum::<i32>().max(1);
        let mut out: Vec<i32> = Vec::with_capacity(n);
        let mut used = 0i32;
        if sum <= avail {
            let extra = (avail - sum) / n as i32;
            for (i, d) in desired.iter().enumerate() {
                let w = if i + 1 == n { avail - used } else { d + extra };
                used += w;
                out.push(w);
            }
        } else {
            for (i, d) in desired.iter().enumerate() {
                let w = if i + 1 == n {
                    avail - used
                } else {
                    ((*d as i64 * avail as i64) / sum as i64) as i32
                };
                used += w;
                out.push(w.max(16));
            }
        }
        out
    }

    fn pill_w(&self, text: &mut Option<TextEngine>, lbl: &str, min_logical: f32) -> i32 {
        let tw = self.measure_ui_w(text, lbl, SMALL_LPX, FontRole::UiBold, min_logical - 20.0);
        (tw + self.px(20.0)).max(self.px(min_logical))
    }

    fn push_hit(&mut self, rect: Rect, id: HitId, cursor: CursorKind, enabled: bool) {
        self.hits.push(HitBox {
            rect,
            id,
            cursor,
            enabled,
        });
    }

    fn draw_header_bar(&mut self, text: &mut Option<TextEngine>, pal: Palette, w: i32, pad: i32, tab_h: i32) {
        let hdr_h = pad + tab_h;
        self.surface.fill_rect(0, 0, w, hdr_h, pal.header);
        let bw = self.px(1.0).max(1);
        self.surface.fill_rect(0, hdr_h - bw, w, bw, pal.border);

        // Strict 90-degree sharp 3x3 NFUA emblem on left of header
        let logo_sz = self.px(18.0);
        let lx = pad + self.px(6.0);
        let ly = (hdr_h - logo_sz) / 2;
        let sq = (logo_sz / 4).max(2);
        let gap = ((logo_sz - 3 * sq) / 2).max(1);
        let act_col = self
            .items
            .get(self.cur_preset)
            .map(effective_rim_rgb)
            .unwrap_or(pal.accent);
        for r in 0..3 {
            for c in 0..3 {
                let col = if r == 1 && c == 1 { act_col } else { pal.text };
                self.surface
                    .fill_rect(lx + c * (sq + gap), ly + r * (sq + gap), sq, sq, col);
            }
        }

        let title_str = window_title();
        let title_x = lx + logo_sz + self.px(10.0);
        let title_w = text
            .as_mut()
            .map(|e| e.measure_width(title_str, UI_LPX, self.scale, FontRole::UiBold))
            .unwrap_or(self.px(130.0))
            + self.px(16.0);
        self.draw_left_text(
            text,
            Rect::new(title_x, 0, title_w, hdr_h - bw),
            title_str,
            UI_LPX,
            FontRole::UiBold,
            pal.text,
        );

        // Sleek NFUA 5.0 segmented tab pills ("Radial Wheel" | "Start Button")
        let mut tx = title_x + title_w + self.px(8.0);
        let pill_h = self.px(26.0);
        let py = (hdr_h - bw - pill_h) / 2;
        for (tab_kind, label_en) in [(ConfigTab::Wheel, "Radial Wheel"), (ConfigTab::Start, "Start Button")] {
            let label = i18n::tr(label_en);
            let tw = text
                .as_mut()
                .map(|e| e.measure_width(label, UI_LPX, self.scale, FontRole::UiBold))
                .unwrap_or(self.px(84.0))
                + self.px(26.0);
            let tr = Rect::new(tx, py, tw, pill_h);
            let active = self.tab == tab_kind;
            let hov = self.hover_hit == Some(HitId::Tab(tab_kind));
            let fg = widgets::draw_tab_pill(
                &mut self.surface,
                tr.x,
                tr.y,
                tr.w,
                tr.h,
                &pal.tok,
                active,
                hov,
                self.scale,
            );
            self.draw_centered_text(
                text,
                tr,
                label,
                UI_LPX,
                if active { FontRole::UiBold } else { FontRole::UiRegular },
                fg,
            );
            self.push_hit(tr, HitId::Tab(tab_kind), CursorKind::Pointer, true);
            tx += tw + self.px(6.0);
        }

        // Right header controls: Help pill + optional Ctrl+F filter bar
        let help_lbl = i18n::tr("F1 Help");
        let help_w = (self.measure_ui_w(text, help_lbl, UI_LPX, FontRole::UiRegular, 46.0)
            + self.px(22.0))
        .max(self.px(68.0));
        let help_r = Rect::new(w - pad - help_w, py, help_w, pill_h);
        self.draw_button(
            text,
            pal,
            help_r,
            help_lbl,
            false,
            true,
            self.hover_hit == Some(HitId::BtnAbout),
        );
        self.push_hit(help_r, HitId::BtnAbout, CursorKind::Pointer, true);

        if self.filter_open {
            let fw = self
                .px(220.0)
                .min((help_r.x - tx - self.px(16.0)).max(self.px(110.0)));
            let fx = help_r.x - self.px(8.0) - fw;
            let fr = Rect::new(fx, py, fw - self.px(28.0), pill_h);
            self.draw_text_input(
                text,
                pal,
                fr,
                &self.filter_text.clone(),
                i18n::tr("Filter..."),
                self.focus == FocusField::FilterInput,
                true,
            );
            self.push_hit(fr, HitId::FilterInput, CursorKind::Text, true);
            let cr = Rect::new(fr.x + fr.w + self.px(4.0), py, self.px(24.0), pill_h);
            self.draw_button(
                text,
                pal,
                cr,
                "×",
                false,
                true,
                self.hover_hit == Some(HitId::FilterClear),
            );
            self.push_hit(cr, HitId::FilterClear, CursorKind::Pointer, true);
        }
    }

    pub fn paint(
        &mut self,
        conn: &RustConnection,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
    ) {
        self.surface.ensure_size(conn, self.w, self.h);
        self.hits.clear();
        let pal = Palette::from_mode(self.light_theme, &self.accent_hex);
        self.surface.clear(pal.window);

        let w = self.w as i32;
        let h = self.h as i32;
        let pad = self.px(CHROME_PAD_LOGICAL);
        let tab_h = self.px(CHROME_TAB_H_LOGICAL);
        let footer_h = self.px(CHROME_FOOTER_H_LOGICAL);
        let footer_gap = self.px(CHROME_FOOTER_GAP_LOGICAL);
        let pane_y = pad + tab_h;
        let pane_h = (h - pane_y - footer_h - footer_gap - pad).max(self.px(200.0));
        let pane_rect = Rect::new(pad, pane_y, (w - 2 * pad).max(self.px(400.0)), pane_h);

        self.draw_header_bar(text, pal, w, pad, tab_h);

        // Paint active tab body
        match self.tab {
            ConfigTab::Wheel => self.paint_wheel_tab(text, icons, pal, pane_rect),
            ConfigTab::Start => self.paint_start_tab(text, pal, pane_rect),
        }

        // Unified NFUA 5.0 Footer bar
        let fy = pane_rect.y + pane_rect.h + footer_gap;
        let btn_h = self.px(28.0);
        let btn_y = fy + (footer_h - btn_h) / 2;
        let bw_line = self.px(1.0).max(1);
        self.surface.fill_rect(0, pane_rect.y + pane_rect.h, w, bw_line, pal.border);

        let mut left_x = pad + self.px(4.0);
        if self.tab == ConfigTab::Wheel {
            let reset_lbl = i18n::tr("Reset to defaults");
            let dw = (self.measure_ui_w(text, reset_lbl, UI_LPX, FontRole::UiRegular, 112.0)
                + self.px(24.0))
            .max(self.px(136.0));
            let dr = Rect::new(left_x, btn_y, dw, btn_h);
            self.draw_button(
                text,
                pal,
                dr,
                reset_lbl,
                false,
                true,
                self.hover_hit == Some(HitId::BtnDefaults),
            );
            self.push_hit(dr, HitId::BtnDefaults, CursorKind::Pointer, true);
            left_x += dw + self.px(12.0);
        }

        let gap = self.px(8.0);
        let close_lbl = i18n::tr("Close");
        let save_lbl = i18n::tr("Save");
        let sa_lbl = i18n::tr("Save & Apply");
        let close_w = (self.measure_ui_w(text, close_lbl, UI_LPX, FontRole::UiRegular, 58.0)
            + self.px(24.0))
        .max(self.px(82.0));
        let save_w = (self.measure_ui_w(text, save_lbl, UI_LPX, FontRole::UiBold, 58.0)
            + self.px(24.0))
        .max(self.px(82.0));
        let save_apply_w = (self.measure_ui_w(text, sa_lbl, UI_LPX, FontRole::UiBold, 100.0)
            + self.px(26.0))
        .max(self.px(124.0));

        let close_r = Rect::new(w - pad - close_w, btn_y, close_w, btn_h);
        self.draw_button(
            text,
            pal,
            close_r,
            close_lbl,
            false,
            true,
            self.hover_hit == Some(HitId::BtnClose),
        );
        self.push_hit(close_r, HitId::BtnClose, CursorKind::Pointer, true);

        let right_limit = if self.tab == ConfigTab::Wheel {
            let sa_r = Rect::new(close_r.x - gap - save_apply_w, btn_y, save_apply_w, btn_h);
            let sv_r = Rect::new(sa_r.x - gap - save_w, btn_y, save_w, btn_h);
            self.draw_button(
                text,
                pal,
                sa_r,
                sa_lbl,
                true,
                true,
                self.hover_hit == Some(HitId::BtnSaveApply),
            );
            self.push_hit(sa_r, HitId::BtnSaveApply, CursorKind::Pointer, true);
            self.draw_button(
                text,
                pal,
                sv_r,
                save_lbl,
                false,
                true,
                self.hover_hit == Some(HitId::BtnSave),
            );
            self.push_hit(sv_r, HitId::BtnSave, CursorKind::Pointer, true);
            sv_r.x - gap
        } else {
            let sv_r = Rect::new(close_r.x - gap - save_w, btn_y, save_w, btn_h);
            self.draw_button(
                text,
                pal,
                sv_r,
                save_lbl,
                true,
                true,
                self.hover_hit == Some(HitId::BtnSave),
            );
            self.push_hit(sv_r, HitId::BtnSave, CursorKind::Pointer, true);
            sv_r.x - gap
        };

        if !self.status_text.is_empty() && right_limit > left_x + self.px(20.0) {
            let sr = Rect::new(left_x, btn_y, right_limit - left_x, btn_h);
            let st_col = match self.status_kind {
                StatusKind::Error => pal.tok.danger,
                StatusKind::Saved => pal.emerald,
                StatusKind::Normal => pal.text,
            };
            self.draw_left_text(
                text,
                sr,
                &self.status_text.clone(),
                UI_LPX,
                FontRole::UiBold,
                st_col,
            );
        }

        let _ = self
            .surface
            .present(conn, self.win.window, self.win.gc, self.win.depth);
        let _ = conn.flush();
        self.paints += 1;
        self.needs_repaint = false;
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_pill_chip(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        label: &str,
        active: bool,
        accent_override: Option<(u8, u8, u8)>,
        enabled: bool,
        hovered: bool,
    ) {
        let acc = accent_override.unwrap_or(pal.accent);
        let rad = pal.radius(pal.tok.r_pill, r.w, r.h, self.scale);
        let bw = self.px(1.0).max(1);
        let (fill, border, fg) = if !enabled {
            (
                mix_rgb(pal.pane, pal.card2, 0.45),
                mix_rgb(pal.border, pal.pane, 0.45),
                pal.disabled,
            )
        } else if active {
            (
                mix_rgb(pal.pane, acc, if pal.light { 0.16 } else { 0.24 }),
                acc,
                pal.text,
            )
        } else if hovered {
            (pal.hover, pal.border_strong, pal.text)
        } else {
            (pal.card2, pal.border, pal.dim_text)
        };
        math_ui::fill_squircle_rect(&mut self.surface, r.x, r.y, r.w, r.h, rad, SQUIRCLE_N, fill);
        math_ui::stroke_squircle_rect(&mut self.surface, r.x, r.y, r.w, r.h, rad, bw, SQUIRCLE_N, border);
        self.draw_centered_text(
            text,
            r,
            label,
            SMALL_LPX,
            if active && enabled {
                FontRole::UiBold
            } else {
                FontRole::UiRegular
            },
            fg,
        );
    }

    fn paint_wheel_tab(
        &mut self,
        text: &mut Option<TextEngine>,
        icons: &mut IconLoader,
        pal: Palette,
        pane: Rect,
    ) {
        let pad = self.px(12.0);
        let col_gap = self.px(14.0);
        let top_y = pane.y + pad;
        let cols_h = (pane.h - 2 * pad).max(self.px(320.0));

        let left_w = self.px(416.0).min((pane.w * 42) / 100);
        let right_w = (pane.w - 2 * pad - left_w - col_gap).max(self.px(340.0));
        let left_card = Rect::new(pane.x + pad, top_y, left_w, cols_h);
        let right_x = left_card.x + left_card.w + col_gap;

        let cur = self
            .items
            .get(self.cur_preset)
            .cloned()
            .unwrap_or_else(|| model::default_presets().remove(0));
        let cur_rim = effective_rim_rgb(&cur);

        // ---- Left Hero Card: Live Interactive Miniature Wheel Preview ----
        self.draw_card(pal, left_card);
        let lpx = self.px(16.0);
        let lpy = self.px(14.0);
        let seg_h = self.px(26.0);
        let dark_lbl = i18n::tr("Dark");
        let light_lbl = i18n::tr("Light");
        let seg_half = self
            .measure_ui_w(text, dark_lbl, SMALL_LPX, FontRole::UiBold, 36.0)
            .max(self.measure_ui_w(text, light_lbl, SMALL_LPX, FontRole::UiBold, 36.0));
        let seg_w = (seg_half * 2 + self.px(26.0)).max(self.px(110.0)).min(left_card.w / 2);
        let seg_r = Rect::new(left_card.x + left_card.w - lpx - seg_w, left_card.y + lpy, seg_w, seg_h);
        self.draw_left_text(
            text,
            Rect::new(left_card.x + lpx, left_card.y + lpy, left_card.w - 2 * lpx - seg_w - self.px(8.0), seg_h),
            i18n::tr("Live Wheel Preview"),
            TITLE_LPX,
            FontRole::UiBold,
            pal.text,
        );
        self.draw_segbar(
            text,
            pal,
            seg_r,
            dark_lbl,
            light_lbl,
            !self.preview_light,
            HitId::SegPrevDark,
            HitId::SegPrevLight,
        );

        let wp_max = (left_card.w - 2 * lpx).min(self.px(356.0));
        let wp_side = wp_max.max(self.px(160.0));
        let wp_x = left_card.x + (left_card.w - wp_side) / 2;
        let wp_y = seg_r.y + seg_r.h + self.px(10.0);
        self.wheel_preview_rect = Rect::new(wp_x, wp_y, wp_side, wp_side);
        let order = model::wheel_order(&self.items);
        let prev_bg = if self.preview_light {
            (0xf2, 0xf6, 0xfc)
        } else {
            pal.pane
        };
        let opts = WheelRenderOpts {
            presets: &order,
            active: self.active_id.as_deref(),
            hover: self.wheel_hover,
            selected_id: Some(cur.id.as_str()),
            under_bgra: None,
            bg_rgb: prev_bg,
            light_preview: self.preview_light,
            show_edit_btn: false,
            hz: self.hz,
            vrr: self.vrr,
            target_side_px: wp_side as u32,
        };
        render_wheel_into_surface(&mut self.surface, wp_x, wp_y, text, icons, &opts);
        self.push_hit(
            self.wheel_preview_rect,
            HitId::WheelPreviewArea,
            CursorKind::Arrow,
            true,
        );

        let hint_y = wp_y + wp_side + self.px(8.0);
        self.draw_centered_text(
            text,
            Rect::new(left_card.x + lpx, hint_y, left_card.w - 2 * lpx, self.px(18.0)),
            i18n::tr("Click any slice to select · Middle-click desktop to summon"),
            SMALL_LPX,
            FontRole::UiRegular,
            pal.dim_text,
        );

        // Quick slice reorder + remove + apply row inside Left Card
        let act_y = hint_y + self.px(24.0);
        let act_h = self.px(28.0);
        let agap = self.px(6.0);
        let can_up = self.cur_preset > 0;
        let can_down = self.cur_preset + 1 < self.items.len();
        let can_del = self.items.len() > MIN_PRESETS;
        let can_apply = self.automation_gate.is_none();
        let act_items = [
            (i18n::tr("◀ Earlier"), HitId::PresetUp, can_up),
            (i18n::tr("Later ▶"), HitId::PresetDown, can_down),
            (i18n::tr("Remove"), HitId::PresetRemove, can_del),
            (i18n::tr("Apply Now"), HitId::BtnApply, can_apply),
        ];
        let act_lbls: Vec<&str> = act_items.iter().map(|&(l, _, _)| l).collect();
        let act_ws = self.distributed_widths(text, &act_lbls, left_card.w - 2 * lpx, agap);
        let mut ax_cur = left_card.x + lpx;
        for (&(lbl, hit, en), aw) in act_items.iter().zip(act_ws) {
            let br = Rect::new(ax_cur, act_y, aw, act_h);
            self.draw_button(text, pal, br, lbl, false, en, self.hover_hit == Some(hit));
            self.push_hit(br, hit, CursorKind::Pointer, en);
            ax_cur += aw + agap;
        }

        let div_y = act_y + act_h + self.px(12.0);
        self.surface.fill_rect(
            left_card.x + lpx,
            div_y,
            left_card.w - 2 * lpx,
            self.px(1.0).max(1),
            pal.border,
        );

        // Start button glow summary
        let glow_y = div_y + self.px(10.0);
        if glow_y + self.px(40.0) < left_card.y + left_card.h {
            self.draw_left_text(
                text,
                Rect::new(left_card.x + lpx, glow_y, left_card.w - 2 * lpx, self.px(20.0)),
                i18n::tr("Start button glow"),
                UI_LPX,
                FontRole::UiBold,
                pal.text,
            );
            let mut gy = glow_y + self.px(24.0);
            let g_row_h = self.px(22.0);
            let snap_reserve = self.px(44.0);
            let mut items_snap = self.items.clone();
            items_snap.sort_by_key(|p| model::glow_colour(p).is_none());
            for p in &items_snap {
                if gy + g_row_h > left_card.y + left_card.h - snap_reserve {
                    break;
                }
                let pdisp = i18n::tr_dyn(&p.name);
                if let Some(gc) = model::glow_colour(p) {
                    // Strict 90-degree square swatch matching Start emblem geometry
                    let sw = self.px(11.0);
                    self.surface.fill_rect(
                        left_card.x + lpx,
                        gy + (g_row_h - sw) / 2,
                        sw,
                        sw,
                        model::parse_rgb(&gc),
                    );
                    self.draw_left_text(
                        text,
                        Rect::new(
                            left_card.x + lpx + sw + self.px(8.0),
                            gy,
                            left_card.w - 2 * lpx - sw - self.px(8.0),
                            g_row_h,
                        ),
                        &format!("{pdisp}  ·  {gc}"),
                        SMALL_LPX,
                        FontRole::UiRegular,
                        pal.text,
                    );
                } else {
                    let row_s = if i18n::current_locale() == "en" {
                        format!("{}: no glow (restores saved desktop)", p.name)
                    } else {
                        format!("{pdisp}: {}", i18n::tr("Restore Settings"))
                    };
                    self.draw_left_text(
                        text,
                        Rect::new(left_card.x + lpx, gy, left_card.w - 2 * lpx, g_row_h),
                        &row_s,
                        SMALL_LPX,
                        FontRole::UiRegular,
                        pal.dim_text,
                    );
                }
                gy += g_row_h + self.px(2.0);
            }
        }

        // Snapshot status line pinned at bottom of Left Card
        let st = model::read_state();
        let snap_msg = if let Some(sn) = st.get("snapshot").and_then(Value::as_object) {
            let fcnt = sn
                .get("files")
                .and_then(Value::as_object)
                .map(|m| m.len())
                .unwrap_or(0);
            let cmds: Vec<&str> = sn
                .get("commands")
                .and_then(Value::as_object)
                .map(|m| m.keys().map(|k| model::setting_title(k)).collect())
                .unwrap_or_default();
            let sw = if cmds.is_empty() {
                i18n::tr("no switches").to_string()
            } else {
                cmds.join(", ")
            };
            if i18n::current_locale() == "en" {
                format!("Saved desktop snapshot: {fcnt} file(s), {sw}.")
            } else {
                format!("{}: {} {fcnt}, {sw}.", i18n::tr("Snapshot"), i18n::tr("Files"))
            }
        } else {
            i18n::tr("No snapshot saved yet: first applied preset saves baseline.").to_string()
        };
        let snap_r = Rect::new(
            left_card.x + lpx,
            left_card.y + left_card.h - self.px(38.0),
            left_card.w - 2 * lpx,
            self.px(30.0),
        );
        self.draw_wrapped_text(text, snap_r, &snap_msg, SMALL_LPX, FontRole::UiRegular, pal.dim_text, 2);

        // ---- Right Column: Slice Selector Strip + Clean NFUA 5.0 Card Editor ----
        let bar_h = self.px(38.0);
        let bar_r = Rect::new(right_x, top_y, right_w, bar_h);
        let can_add = self.items.len() < MAX_PRESETS;
        let add_lbl = i18n::tr("+ Add Slice");
        let add_w = (self.measure_ui_w(text, add_lbl, UI_LPX, FontRole::UiRegular, 84.0)
            + self.px(22.0))
        .max(self.px(106.0));
        let gap = self.px(6.0);
        let add_r = Rect::new(bar_r.x + bar_r.w - add_w, bar_r.y, add_w, bar_h);
        let slices_avail = (bar_r.w - add_w - gap).max(self.px(160.0));
        let n_items = self.items.len().max(1) as i32;
        let pill_w = ((slices_avail - (n_items - 1) * gap) / n_items).max(self.px(60.0));
        let filt = fold_name(self.filter_text.trim());

        for i in 0..self.items.len() {
            let p = self.items[i].clone();
            let sel = i == self.cur_preset;
            let hov = self.hover_hit == Some(HitId::PresetRow(i));
            let rim = effective_rim_rgb(&p);
            let pr = Rect::new(bar_r.x + i as i32 * (pill_w + gap), bar_r.y, pill_w, bar_h);
            let rad = pal.radius(pal.tok.r_input, pr.w, pr.h, self.scale);
            let pdisp = i18n::tr_dyn(&p.name);
            let dim_filt = !filt.is_empty()
                && !fold_name(&p.name).contains(&filt)
                && !fold_name(&pdisp).contains(&filt);
            let (fill, border, fg) = if sel {
                (mix_rgb(pal.pane, rim, if pal.light { 0.14 } else { 0.22 }), rim, pal.text)
            } else if hov {
                (pal.hover, pal.border_strong, pal.text)
            } else {
                (pal.card2, pal.border, if dim_filt { pal.disabled } else { pal.dim_text })
            };
            let bw = if sel { self.px(1.5).max(1) } else { self.px(1.0).max(1) };
            math_ui::fill_squircle_rect(&mut self.surface, pr.x, pr.y, pr.w, pr.h, rad, SQUIRCLE_N, fill);
            math_ui::stroke_squircle_rect(
                &mut self.surface,
                pr.x,
                pr.y,
                pr.w,
                pr.h,
                rad,
                bw,
                SQUIRCLE_N,
                border,
            );
            let dot_r = 4.5 * self.scale;
            let dot_cx = pr.x as f32 + self.px(14.0) as f32;
            let dot_cy = pr.y as f32 + pr.h as f32 * 0.5;
            draw_circle(&mut self.surface, dot_cx, dot_cy, dot_r, rim, None);
            let lbl = if i18n::current_locale() == "en" && self.items.len() <= 3 {
                format!("Slice {} · {}", i + 1, p.name)
            } else {
                format!("{} · {pdisp}", i + 1)
            };
            self.draw_left_text(
                text,
                Rect::new(pr.x + self.px(24.0), pr.y, pr.w - self.px(30.0), pr.h),
                &lbl,
                SMALL_LPX,
                if sel { FontRole::UiBold } else { FontRole::UiRegular },
                fg,
            );
            self.push_hit(pr, HitId::PresetRow(i), CursorKind::Pointer, true);
        }

        self.draw_button(
            text,
            pal,
            add_r,
            add_lbl,
            false,
            can_add,
            self.hover_hit == Some(HitId::PresetAdd),
        );
        self.push_hit(add_r, HitId::PresetAdd, CursorKind::Pointer, can_add);

        // ---- Card 1: Slice Identity & Visuals ----
        let c1_y = bar_r.y + bar_h + self.px(10.0);
        let has_pic_note = cur.icon_file.is_some();
        let c1_h = self.px(if has_pic_note { 236.0 } else { 216.0 });
        let c1 = Rect::new(right_x, c1_y, right_w, c1_h);
        self.draw_card(pal, c1);
        let cpad_x = self.px(16.0);
        let cpad_y = self.px(12.0);
        let row_labels = [
            "Label:",
            "Rim Color:",
            "Icon:",
            "FPS Cap:",
            "V-Sync:",
            "Power Plan:",
            "Game Mode:",
            "CPU Split:",
            "Compositor:",
            "GPU Limit:",
        ];
        let max_lbl_w = row_labels
            .iter()
            .map(|&l| self.measure_ui_w(text, i18n::tr(l), UI_LPX, FontRole::UiRegular, 84.0))
            .max()
            .unwrap_or(self.px(84.0));
        let lbl_w = (max_lbl_w + self.px(12.0)).clamp(self.px(96.0), self.px(142.0));
        let fx = c1.x + cpad_x + lbl_w;
        let fw = (c1.w - 2 * cpad_x - lbl_w).max(self.px(200.0));
        let ctrl_h = self.px(28.0);

        // Header + Mode badge
        let mode_lbl = if cur.restore {
            i18n::tr("Restore Mode")
        } else {
            i18n::tr("Performance Slice")
        };
        let badge_w = (self.measure_ui_w(text, mode_lbl, SMALL_LPX, FontRole::UiBold, 104.0)
            + self.px(22.0))
        .max(self.px(126.0));
        let hdr_r = Rect::new(
            c1.x + cpad_x,
            c1.y + cpad_y,
            c1.w - 2 * cpad_x - badge_w - self.px(10.0),
            self.px(22.0),
        );
        let c1_title = if i18n::current_locale() == "en" {
            format!("Slice {} of {} — Identity & Visuals", self.cur_preset + 1, self.items.len())
        } else {
            format!(
                "{} {}/{} — {}",
                i18n::tr("Preset"),
                self.cur_preset + 1,
                self.items.len(),
                i18n::tr("Identity")
            )
        };
        self.draw_left_text(
            text,
            hdr_r,
            &c1_title,
            TITLE_LPX,
            FontRole::UiBold,
            pal.text,
        );
        let badge_r = Rect::new(c1.x + c1.w - cpad_x - badge_w, c1.y + cpad_y - self.px(1.0), badge_w, self.px(22.0));
        self.draw_pill_chip(
            text,
            pal,
            badge_r,
            mode_lbl,
            true,
            Some(if cur.restore { pal.emerald } else { cur_rim }),
            true,
            false,
        );

        let mut fy = c1.y + cpad_y + self.px(32.0);
        let row_gap = self.px(10.0);

        // Label input
        self.draw_left_text(
            text,
            Rect::new(c1.x + cpad_x, fy, lbl_w, ctrl_h),
            i18n::tr("Label:"),
            UI_LPX,
            FontRole::UiRegular,
            pal.text,
        );
        let name_r = Rect::new(fx, fy, fw, ctrl_h);
        self.draw_text_input(
            text,
            pal,
            name_r,
            &cur.name,
            i18n::tr("Slice name (e.g. Max FPS, Silent / Eco)"),
            self.focus == FocusField::PresetName,
            true,
        );
        self.push_hit(name_r, HitId::InputPresetName, CursorKind::Text, true);
        fy += ctrl_h + row_gap;

        // Rim Color curated neon swatches + Custom...
        self.draw_left_text(
            text,
            Rect::new(c1.x + cpad_x, fy, lbl_w, ctrl_h),
            i18n::tr("Rim Color:"),
            UI_LPX,
            FontRole::UiRegular,
            pal.text,
        );
        let sw_sz = self.px(26.0);
        let sw_gap = self.px(7.0);
        let mut sx = fx;
        for (idx, &(_nm, hex)) in CURATED_NEON_SWATCHES.iter().enumerate() {
            let sr = Rect::new(sx, fy + (ctrl_h - sw_sz) / 2, sw_sz, sw_sz);
            let sel = cur.colour.eq_ignore_ascii_case(hex);
            let hov = self.hover_hit == Some(HitId::SwatchColour(idx));
            let col = model::parse_rgb(hex);
            let rad = sw_sz / 2;
            if sel {
                let inner_r = (rad - self.px(5.0)).max(2) as f32;
                draw_circle(
                    &mut self.surface,
                    sr.x as f32 + rad as f32,
                    sr.y as f32 + rad as f32,
                    rad as f32,
                    col,
                    Some((255, 255, 255)),
                );
                draw_circle(
                    &mut self.surface,
                    sr.x as f32 + rad as f32,
                    sr.y as f32 + rad as f32,
                    inner_r,
                    col,
                    Some((10, 14, 22)),
                );
            } else {
                let idle_r = (rad - self.px(2.0)).max(3) as f32;
                draw_circle(
                    &mut self.surface,
                    sr.x as f32 + rad as f32,
                    sr.y as f32 + rad as f32,
                    idle_r,
                    col,
                    Some(if hov { pal.text } else { pal.border }),
                );
            }
            self.push_hit(sr, HitId::SwatchColour(idx), CursorKind::Pointer, true);
            sx += sw_sz + sw_gap;
        }
        let cust_w = (fx + fw - sx).max(self.px(96.0)).min(self.px(124.0));
        let col_r = Rect::new(sx + self.px(4.0), fy, cust_w - self.px(4.0), ctrl_h);
        self.draw_colour_button(
            text,
            pal,
            col_r,
            &cur.colour,
            self.hover_hit == Some(HitId::BtnColour),
        );
        self.push_hit(col_r, HitId::BtnColour, CursorKind::Pointer, true);
        fy += ctrl_h + row_gap;

        // Icon pills + Picture... + Use icon
        self.draw_left_text(
            text,
            Rect::new(c1.x + cpad_x, fy, lbl_w, ctrl_h),
            i18n::tr("Icon:"),
            UI_LPX,
            FontRole::UiRegular,
            pal.text,
        );
        let pic_lbl = i18n::tr("Picture...");
        let use_lbl = i18n::tr("Use Icon");
        let mut icon_lbls: Vec<&str> = ICONS.iter().map(|s| model::icon_title(s)).collect();
        icon_lbls.push(pic_lbl);
        icon_lbls.push(use_lbl);
        let igap = self.px(5.0);
        let icon_ws = self.distributed_widths(text, &icon_lbls, fw, igap);
        let mut ix = fx;
        for (idx, (&slot, &w_i)) in ICONS.iter().zip(icon_ws.iter()).enumerate() {
            let ir = Rect::new(ix, fy, w_i, ctrl_h);
            let active = cur.icon_file.is_none() && cur.icon == slot;
            self.draw_pill_chip(
                text,
                pal,
                ir,
                model::icon_title(slot),
                active,
                Some(cur_rim),
                true,
                self.hover_hit == Some(HitId::IconPill(idx)),
            );
            self.push_hit(ir, HitId::IconPill(idx), CursorKind::Pointer, true);
            ix += w_i + igap;
        }
        let pic_w = icon_ws[ICONS.len()];
        let use_w = icon_ws[ICONS.len() + 1];
        let pic_r = Rect::new(ix, fy, pic_w, ctrl_h);
        let use_r = Rect::new(pic_r.x + pic_w + igap, fy, use_w, ctrl_h);
        self.draw_button(
            text,
            pal,
            pic_r,
            pic_lbl,
            false,
            true,
            self.hover_hit == Some(HitId::BtnPicture),
        );
        self.push_hit(pic_r, HitId::BtnPicture, CursorKind::Pointer, true);
        let use_en = cur.icon_file.is_some();
        self.draw_button(
            text,
            pal,
            use_r,
            use_lbl,
            false,
            use_en,
            self.hover_hit == Some(HitId::BtnUseIcon),
        );
        self.push_hit(use_r, HitId::BtnUseIcon, CursorKind::Pointer, use_en);
        fy += ctrl_h + self.px(8.0);

        if let Some(ref fpath) = cur.icon_file {
            let base = std::path::Path::new(fpath)
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or(fpath);
            let pic_note = if i18n::current_locale() == "en" {
                format!("Custom picture: {base} (replaces icon)")
            } else {
                format!("{}: {base}", i18n::tr("Picture"))
            };
            self.draw_left_text(
                text,
                Rect::new(fx, fy, fw, self.px(16.0)),
                &pic_note,
                SMALL_LPX,
                FontRole::UiRegular,
                pal.dim_text,
            );
            fy += self.px(20.0);
        }

        // Behavior toggles
        let chk_h = self.px(22.0);
        let chk1_lbl = i18n::tr("Show label & pill on wheel");
        let chk2_lbl = i18n::tr("Restore desktop settings (Normal)");
        let chk1_need = self.px(24.0) + self.measure_ui_w(text, chk1_lbl, UI_LPX, FontRole::UiRegular, 180.0);
        let chk1_w = chk1_need.clamp(self.px(210.0), (fw - self.px(200.0)).max(self.px(210.0)));
        let chk1_r = Rect::new(fx, fy, chk1_w, chk_h);
        self.draw_checkbox(
            text,
            pal,
            chk1_r,
            chk1_lbl,
            cur.show_text,
            true,
            self.hover_hit == Some(HitId::ChkShowText),
        );
        self.push_hit(chk1_r, HitId::ChkShowText, CursorKind::Pointer, true);
        let chk2_r = Rect::new(fx + chk1_w + self.px(12.0), fy, (fw - chk1_w - self.px(12.0)).max(self.px(180.0)), chk_h);
        self.draw_checkbox(
            text,
            pal,
            chk2_r,
            chk2_lbl,
            cur.restore,
            true,
            self.hover_hit == Some(HitId::ChkRestore),
        );
        self.push_hit(chk2_r, HitId::ChkRestore, CursorKind::Pointer, true);

        // ---- Card 2: Performance & Display Rules ----
        let c2_y = c1.y + c1.h + self.px(12.0);
        let c2_h = (top_y + cols_h - c2_y).max(self.px(240.0));
        let c2 = Rect::new(right_x, c2_y, right_w, c2_h);
        self.draw_card(pal, c2);
        let set_en = !cur.restore;

        self.draw_left_text_fit(
            text,
            Rect::new(c2.x + cpad_x, c2.y + cpad_y, c2.w - 2 * cpad_x, self.px(22.0)),
            if set_en {
                i18n::tr("Performance & Display Rules")
            } else {
                i18n::tr("Performance & Display Rules  (disabled — Restore Mode puts back saved desktop settings)")
            },
            TITLE_LPX,
            FontRole::UiBold,
            if set_en { pal.text } else { pal.dim_text },
        );

        let mut sy = c2.y + cpad_y + self.px(32.0);
        let max_sy = c2.y + c2.h - self.px(10.0);
        let pgap = self.px(6.0);

        // 1. FPS Cap pills (Uncapped, 60, 120, 141, 160, 240, Auto Hz-3, Custom, App Default)
        self.draw_left_text(
            text,
            Rect::new(c2.x + cpad_x, sy, lbl_w, ctrl_h),
            i18n::tr("FPS Cap:"),
            UI_LPX,
            FontRole::UiRegular,
            if set_en { pal.text } else { pal.dim_text },
        );
        let is_fixed_preset = |n: u32| -> bool {
            !self.fps_custom_mode && cur.settings.fps_cap == Some(FpsCap::Fixed(n))
        };
        let is_custom_active = self.fps_custom_mode
            || matches!(
                cur.settings.fps_cap,
                Some(FpsCap::Fixed(n)) if n > 0 && !matches!(n, 60 | 120 | 141 | 160 | 240)
            );
        let uncap_lbl = i18n::tr("Uncapped");
        let fps_row_a = [
            (uncap_lbl, FpsPillChoice::Uncapped, self.pill_w(text, uncap_lbl, 82.0), !self.fps_custom_mode && cur.settings.fps_cap == Some(FpsCap::Fixed(0))),
            ("60", FpsPillChoice::Fixed(60), self.px(52.0), is_fixed_preset(60)),
            ("120", FpsPillChoice::Fixed(120), self.px(58.0), is_fixed_preset(120)),
            ("141", FpsPillChoice::Fixed(141), self.px(58.0), is_fixed_preset(141)),
            ("160", FpsPillChoice::Fixed(160), self.px(58.0), is_fixed_preset(160)),
            ("240", FpsPillChoice::Fixed(240), self.px(58.0), is_fixed_preset(240)),
        ];
        let mut rx_a = fx;
        for (lbl, choice, pw, active) in fps_row_a {
            if rx_a > fx && rx_a + pw > fx + fw {
                rx_a = fx;
                sy += ctrl_h + pgap;
            }
            let r = Rect::new(rx_a, sy, pw, ctrl_h);
            let hit = HitId::FpsPill(choice);
            self.draw_pill_chip(text, pal, r, lbl, active && set_en, Some(cur_rim), set_en, self.hover_hit == Some(hit));
            self.push_hit(r, hit, CursorKind::Pointer, set_en);
            rx_a += pw + pgap;
        }
        sy += ctrl_h + self.px(6.0);

        let auto_lbl = match model::auto_cap_for_hz(self.hz, self.vrr) {
            Some(cap) => {
                let base = i18n::tr("Auto (Hz-3)");
                if let Some(pos) = base.find('(') {
                    format!("{}{cap} {}", &base[..=pos], &base[pos + 1..])
                } else {
                    format!("{} ({cap})", i18n::tr("Auto"))
                }
            }
            None => i18n::tr("Auto (Hz-3)").to_string(),
        };
        let cust_lbl = i18n::tr("Custom");
        let app_def_lbl = i18n::tr("App Default");
        let mut rx_b = fx;
        let auto_w = self.pill_w(text, &auto_lbl, 114.0);
        let auto_r = Rect::new(rx_b, sy, auto_w, ctrl_h);
        self.draw_pill_chip(
            text,
            pal,
            auto_r,
            &auto_lbl,
            !self.fps_custom_mode && cur.settings.fps_cap == Some(FpsCap::Auto) && set_en,
            Some(cur_rim),
            set_en,
            self.hover_hit == Some(HitId::FpsPill(FpsPillChoice::Auto)),
        );
        self.push_hit(auto_r, HitId::FpsPill(FpsPillChoice::Auto), CursorKind::Pointer, set_en);
        rx_b += auto_w + pgap;

        let cust_w = self.pill_w(text, cust_lbl, 74.0);
        if rx_b > fx && rx_b + cust_w > fx + fw {
            rx_b = fx;
            sy += ctrl_h + pgap;
        }
        let cust_r = Rect::new(rx_b, sy, cust_w, ctrl_h);
        self.draw_pill_chip(
            text,
            pal,
            cust_r,
            cust_lbl,
            is_custom_active && set_en,
            Some(cur_rim),
            set_en,
            self.hover_hit == Some(HitId::FpsPill(FpsPillChoice::Custom)),
        );
        self.push_hit(cust_r, HitId::FpsPill(FpsPillChoice::Custom), CursorKind::Pointer, set_en);
        rx_b += cust_w + pgap;

        let spin_w = self.px(106.0);
        if rx_b > fx && rx_b + spin_w > fx + fw {
            rx_b = fx;
            sy += ctrl_h + pgap;
        }
        let spin_en = set_en && matches!(cur.settings.fps_cap, Some(FpsCap::Fixed(n)) if n > 0);
        self.draw_spinbox(
            text,
            pal,
            Rect::new(rx_b, sy, spin_w, ctrl_h),
            &format!("{} {}", self.fps_cap_spin, i18n::tr("FPS")),
            spin_en,
            HitId::SpinFpsCapBody,
            HitId::SpinFpsCapUp,
            HitId::SpinFpsCapDown,
        );
        rx_b += spin_w + pgap;

        let def_w = self.pill_w(text, app_def_lbl, 96.0);
        if rx_b > fx && rx_b + def_w > fx + fw {
            rx_b = fx;
            sy += ctrl_h + pgap;
        }
        let def_r = Rect::new(rx_b, sy, def_w, ctrl_h);
        self.draw_pill_chip(
            text,
            pal,
            def_r,
            app_def_lbl,
            !self.fps_custom_mode && cur.settings.fps_cap.is_none() && set_en,
            Some(cur_rim),
            set_en,
            self.hover_hit == Some(HitId::FpsPill(FpsPillChoice::AppDefault)),
        );
        self.push_hit(def_r, HitId::FpsPill(FpsPillChoice::AppDefault), CursorKind::Pointer, set_en);
        sy += ctrl_h + self.px(3.0);

        let fps_note = self.setting_note(&cur, "fps_cap");
        if !fps_note.is_empty() && sy < max_sy {
            let used = self.draw_wrapped_text(
                text,
                Rect::new(fx, sy, fw, self.px(32.0)),
                &fps_note,
                SMALL_LPX,
                FontRole::UiRegular,
                pal.dim_text,
                2,
            );
            sy += used + self.px(8.0);
        } else {
            sy += self.px(8.0);
        }

        // 2. V-Sync pills (App Default, Off, On)
        if sy + ctrl_h <= max_sy {
            self.draw_left_text(
                text,
                Rect::new(c2.x + cpad_x, sy, lbl_w, ctrl_h),
                i18n::tr("V-Sync:"),
                UI_LPX,
                FontRole::UiRegular,
                if set_en { pal.text } else { pal.dim_text },
            );
            let mut vx = fx;
            let off_lbl = i18n::tr("Off");
            let on_lbl = i18n::tr("On");
            for (lbl, val, pw) in [
                (app_def_lbl, None, self.pill_w(text, app_def_lbl, 102.0)),
                (off_lbl, Some(false), self.pill_w(text, off_lbl, 68.0)),
                (on_lbl, Some(true), self.pill_w(text, on_lbl, 68.0)),
            ] {
                let vr = Rect::new(vx, sy, pw, ctrl_h);
                let hit = HitId::VsyncPill(val);
                let active = cur.settings.vsync == val && set_en;
                self.draw_pill_chip(text, pal, vr, lbl, active, Some(cur_rim), set_en, self.hover_hit == Some(hit));
                self.push_hit(vr, hit, CursorKind::Pointer, set_en);
                vx += pw + pgap;
            }
            sy += ctrl_h + self.px(3.0);
            let vs_note = self.setting_note(&cur, "vsync");
            if !vs_note.is_empty() && sy < max_sy {
                let used = self.draw_wrapped_text(
                    text,
                    Rect::new(fx, sy, fw, self.px(32.0)),
                    &vs_note,
                    SMALL_LPX,
                    FontRole::UiRegular,
                    pal.dim_text,
                    2,
                );
                sy += used + self.px(8.0);
            } else {
                sy += self.px(8.0);
            }
        }

        // 3. Power Plan pills
        if sy + ctrl_h <= max_sy {
            self.draw_left_text(
                text,
                Rect::new(c2.x + cpad_x, sy, lbl_w, ctrl_h),
                i18n::tr("Power Plan:"),
                UI_LPX,
                FontRole::UiRegular,
                if set_en { pal.text } else { pal.dim_text },
            );
            let mut px_x = fx;
            let def_pw = self.pill_w(text, app_def_lbl, 98.0);
            let def_r = Rect::new(px_x, sy, def_pw, ctrl_h);
            self.draw_pill_chip(
                text,
                pal,
                def_r,
                app_def_lbl,
                cur.settings.power_plan.is_none() && set_en,
                Some(cur_rim),
                set_en,
                self.hover_hit == Some(HitId::PowerPlanPill(0)),
            );
            self.push_hit(def_r, HitId::PowerPlanPill(0), CursorKind::Pointer, set_en);
            px_x += def_pw + pgap;

            let offered = self.offered_power_plans.clone();
            for (idx, plan_name) in offered.iter().enumerate() {
                let lbl = model::plan_title(plan_name);
                let pw = self.pill_w(text, lbl, 72.0);
                if px_x > fx && px_x + pw > fx + fw {
                    if sy + 2 * ctrl_h + pgap <= max_sy {
                        px_x = fx;
                        sy += ctrl_h + pgap;
                    } else {
                        break;
                    }
                }
                let pr = Rect::new(px_x, sy, pw.min(fx + fw - px_x), ctrl_h);
                let hit = HitId::PowerPlanPill(idx + 1);
                let act = cur.settings.power_plan.as_deref() == Some(plan_name.as_str()) && set_en;
                self.draw_pill_chip(text, pal, pr, lbl, act, Some(cur_rim), set_en, self.hover_hit == Some(hit));
                self.push_hit(pr, hit, CursorKind::Pointer, set_en);
                px_x += pr.w + pgap;
            }
            if let Some(ref want) = cur.settings.power_plan {
                if !offered.contains(want) {
                    let lbl = if i18n::current_locale() == "en" {
                        format!("{} (not offered)", model::plan_title(want))
                    } else {
                        format!("{} ({})", model::plan_title(want), i18n::tr("not offered on this PC"))
                    };
                    let pw = self.pill_w(text, &lbl, 110.0);
                    if px_x > fx && px_x + pw.min(fw) > fx + fw && sy + 2 * ctrl_h + pgap <= max_sy {
                        px_x = fx;
                        sy += ctrl_h + pgap;
                    }
                    let pr = Rect::new(px_x, sy, pw.min((fx + fw - px_x).max(60)), ctrl_h);
                    self.draw_pill_chip(text, pal, pr, &lbl, set_en, Some(cur_rim), set_en, false);
                }
            }
            sy += ctrl_h + self.px(10.0);
        }

        // 4. Game Mode pills
        if sy + ctrl_h <= max_sy {
            self.draw_left_text(
                text,
                Rect::new(c2.x + cpad_x, sy, lbl_w, ctrl_h),
                i18n::tr("Game Mode:"),
                UI_LPX,
                FontRole::UiRegular,
                if set_en { pal.text } else { pal.dim_text },
            );
            let mut gx_x = fx;
            let on_lbl = i18n::tr("On");
            let off_lbl = i18n::tr("Off");
            for (lbl, val, pw) in [
                (app_def_lbl, None, self.pill_w(text, app_def_lbl, 102.0)),
                (on_lbl, Some(true), self.pill_w(text, on_lbl, 68.0)),
                (off_lbl, Some(false), self.pill_w(text, off_lbl, 68.0)),
            ] {
                let gr = Rect::new(gx_x, sy, pw, ctrl_h);
                let hit = HitId::GameModePill(val);
                self.draw_pill_chip(
                    text,
                    pal,
                    gr,
                    lbl,
                    cur.settings.gamemode == val && set_en,
                    Some(cur_rim),
                    set_en,
                    self.hover_hit == Some(hit),
                );
                self.push_hit(gr, hit, CursorKind::Pointer, set_en);
                gx_x += pw + pgap;
            }
            sy += ctrl_h + self.px(10.0);
        }

        // 5. Game Mode CPU Split pills
        if sy + ctrl_h <= max_sy {
            self.draw_left_text(
                text,
                Rect::new(c2.x + cpad_x, sy, lbl_w, ctrl_h),
                i18n::tr("CPU Split:"),
                UI_LPX,
                FontRole::UiRegular,
                if set_en { pal.text } else { pal.dim_text },
            );
            let mut cx_x = fx;
            let auto_split_lbl = i18n::tr("Automatic split");
            let man_split_lbl = i18n::tr("Manual CPU map");
            let no_split_lbl = i18n::tr("No split");
            for (idx, (lbl, key_opt, pw)) in [
                (app_def_lbl, None, self.pill_w(text, app_def_lbl, 102.0)),
                (auto_split_lbl, Some("auto"), self.pill_w(text, auto_split_lbl, 118.0)),
                (man_split_lbl, Some("manual"), self.pill_w(text, man_split_lbl, 124.0)),
                (no_split_lbl, Some("off"), self.pill_w(text, no_split_lbl, 84.0)),
            ]
            .into_iter()
            .enumerate()
            {
                if cx_x > fx && cx_x + pw > fx + fw && sy + 2 * ctrl_h + pgap <= max_sy {
                    cx_x = fx;
                    sy += ctrl_h + pgap;
                }
                let cr = Rect::new(cx_x, sy, pw.min(fw), ctrl_h);
                let hit = HitId::GameModeCpuPill(idx);
                self.draw_pill_chip(
                    text,
                    pal,
                    cr,
                    lbl,
                    cur.settings.gamemode_cpu.as_deref() == key_opt && set_en,
                    Some(cur_rim),
                    set_en,
                    self.hover_hit == Some(hit),
                );
                self.push_hit(cr, hit, CursorKind::Pointer, set_en);
                cx_x += cr.w + pgap;
            }
            sy += ctrl_h + self.px(10.0);
        }

        // 6. Compositor & GPU Power Limit
        if sy + ctrl_h <= max_sy {
            self.draw_left_text(
                text,
                Rect::new(c2.x + cpad_x, sy, lbl_w, ctrl_h),
                i18n::tr("Compositor:"),
                UI_LPX,
                FontRole::UiRegular,
                if set_en { pal.text } else { pal.dim_text },
            );
            let mut cm_x = fx;
            let off_lbl = i18n::tr("Off");
            for (lbl, val, pw) in [
                (app_def_lbl, None, self.pill_w(text, app_def_lbl, 102.0)),
                (off_lbl, Some(false), self.pill_w(text, off_lbl, 68.0)),
            ] {
                let cr = Rect::new(cm_x, sy, pw, ctrl_h);
                let hit = HitId::CompositorPill(val);
                self.draw_pill_chip(
                    text,
                    pal,
                    cr,
                    lbl,
                    cur.settings.compositor == val && set_en,
                    Some(cur_rim),
                    set_en,
                    self.hover_hit == Some(hit),
                );
                self.push_hit(cr, hit, CursorKind::Pointer, set_en);
                cm_x += pw + pgap;
            }
            let comp_note = self.setting_note(&cur, "compositor");
            if !comp_note.is_empty() {
                self.draw_left_text_fit(
                    text,
                    Rect::new(cm_x + self.px(6.0), sy, (fx + fw - cm_x - self.px(6.0)).max(60), ctrl_h),
                    &comp_note,
                    SMALL_LPX,
                    FontRole::UiRegular,
                    pal.dim_text,
                );
            }
            sy += ctrl_h + self.px(10.0);
        }

        if sy + ctrl_h <= max_sy {
            self.draw_left_text(
                text,
                Rect::new(c2.x + cpad_x, sy, lbl_w, ctrl_h),
                i18n::tr("GPU Limit:"),
                UI_LPX,
                FontRole::UiRegular,
                if set_en { pal.text } else { pal.dim_text },
            );
            let gpu_set = cur.settings.gpu_watts.is_some();
            let has_nv = self.ctx.has_nvidia();
            let gpu_toggle_en = set_en && (gpu_set || has_nv);
            let def_pw = self.pill_w(text, app_def_lbl, 102.0);
            let d_r = Rect::new(fx, sy, def_pw, ctrl_h);
            self.draw_pill_chip(
                text,
                pal,
                d_r,
                app_def_lbl,
                !gpu_set && set_en,
                Some(cur_rim),
                gpu_toggle_en,
                self.hover_hit == Some(HitId::GpuLimitPill(false)),
            );
            self.push_hit(d_r, HitId::GpuLimitPill(false), CursorKind::Pointer, gpu_toggle_en);

            let set_to_lbl = i18n::tr("Set to");
            let set_pw = self.pill_w(text, set_to_lbl, 74.0);
            let s_r = Rect::new(d_r.x + d_r.w + pgap, sy, set_pw, ctrl_h);
            self.draw_pill_chip(
                text,
                pal,
                s_r,
                set_to_lbl,
                gpu_set && set_en,
                Some(cur_rim),
                gpu_toggle_en,
                self.hover_hit == Some(HitId::GpuLimitPill(true)),
            );
            self.push_hit(s_r, HitId::GpuLimitPill(true), CursorKind::Pointer, gpu_toggle_en);

            let gspin_x = s_r.x + s_r.w + pgap;
            if gpu_set {
                let gspin_w = self.px(102.0);
                self.draw_spinbox(
                    text,
                    pal,
                    Rect::new(gspin_x, sy, gspin_w, ctrl_h),
                    &format!("{} W", self.gpu_watts_spin),
                    set_en,
                    HitId::SpinGpuWattsBody,
                    HitId::SpinGpuWattsUp,
                    HitId::SpinGpuWattsDown,
                );
            } else {
                let gpu_note = self.setting_note(&cur, "gpu_watts");
                if !gpu_note.is_empty() {
                    self.draw_left_text_fit(
                        text,
                        Rect::new(gspin_x + self.px(4.0), sy, (fx + fw - gspin_x - self.px(4.0)).max(60), ctrl_h),
                        &gpu_note,
                        SMALL_LPX,
                        FontRole::UiRegular,
                        pal.dim_text,
                    );
                }
            }
        }
    }

    fn setting_note(&mut self, preset: &Preset, key: &str) -> String {
        if preset.restore {
            return String::new();
        }
        let val = preset.settings.get_value(key);
        let Some(v) = val else {
            if key == "gpu_watts" {
                return if !self.ctx.has_nvidia() {
                    i18n::tr(NOT_GPU).into()
                } else if let Some(info) = model::gpu_info(&mut self.ctx) {
                    if i18n::current_locale() == "en" {
                        let def_part = info
                            .limits
                            .default
                            .map(|d| format!(", default {d} W"))
                            .unwrap_or_default();
                        match (info.limits.min, info.limits.max, info.limits.current) {
                            (Some(lo), Some(hi), Some(cur)) => {
                                format!("now {cur} W (range {lo}..{hi} W{def_part})")
                            }
                            (Some(lo), Some(hi), None) => format!("range {lo}..{hi} W{def_part}"),
                            (_, _, Some(cur)) => format!("now {cur} W{def_part}"),
                            _ => String::new(),
                        }
                    } else {
                        let now_l = i18n::tr("Now");
                        let rng_l = i18n::tr("Range");
                        let def_part = info
                            .limits
                            .default
                            .map(|d| format!(", {}: {d} W", i18n::tr("Default")))
                            .unwrap_or_default();
                        match (info.limits.min, info.limits.max, info.limits.current) {
                            (Some(lo), Some(hi), Some(cur)) => {
                                format!("{now_l}: {cur} W ({rng_l}: {lo}–{hi} W{def_part})")
                            }
                            (Some(lo), Some(hi), None) => format!("{rng_l}: {lo}–{hi} W{def_part}"),
                            (_, _, Some(cur)) => format!("{now_l}: {cur} W{def_part}"),
                            _ => String::new(),
                        }
                    }
                } else {
                    i18n::tr(NOT_YET).into()
                };
            }
            return String::new();
        };
        let pl = model::plan_setting(key, &v, &mut self.ctx);
        let mut bits = Vec::new();
        let sw = model::short_when(&pl.when);
        if !sw.is_empty() && sw != "now" && sw != i18n::tr("Now") {
            bits.push(sw);
        }
        bits.extend(pl.notes);
        bits.join(" · ")
    }

    fn paint_start_tab(&mut self, text: &mut Option<TextEngine>, pal: Palette, pane: Rect) {
        let pad = self.px(12.0);
        let sb_w = self.px(12.0);
        let content_w = pane.w - 2 * pad - sb_w;
        let inner_top = pane.y + self.px(START_PAD_TOP_LOGICAL);
        let inner_bot = pane.y + pane.h - self.px(START_PAD_BOT_LOGICAL);

        let card1_h = self.px(START_CARD1_H_LOGICAL);
        let card2_h = self.px(START_CARD2_H_LOGICAL)
            + if self.layers_expanded { self.px(START_LAYERS_EXTRA_H_LOGICAL) } else { 0 };
        let card3_h = self.px(START_CARD3_H_LOGICAL);
        let gap = self.px(START_CARD_GAP_LOGICAL);
        let total_h = card1_h + gap + card2_h + gap + card3_h + self.px(START_TAIL_LOGICAL);
        let view_h = (inner_bot - inner_top).max(self.px(100.0));
        self.start_max_scroll = (total_h - view_h).max(0);
        self.start_scroll_y = self.start_scroll_y.clamp(0, self.start_max_scroll);

        let cy0 = inner_top - self.start_scroll_y;
        let cx = pane.x + pad;

        // ---- Card 1: Master toggles (effectsCard) ----
        let c1 = Rect::new(cx, cy0, content_w, card1_h);
        if c1.y + c1.h > inner_top && c1.y < inner_bot {
            self.draw_card(pal, c1);
            let r1 = Rect::new(c1.x + self.px(12.0), c1.y + self.px(8.0), c1.w - self.px(24.0), self.px(20.0));
            self.draw_checkbox(
                text,
                pal,
                r1,
                i18n::tr("Enable Start button effects (glow, custom patterns, and activity signals)"),
                self.effects,
                true,
                self.hover_hit == Some(HitId::ChkEffects),
            );
            self.push_hit(r1, HitId::ChkEffects, CursorKind::Pointer, true);

            let priv_en = !self.effects;
            let r2 = Rect::new(
                c1.x + self.px(34.0),
                c1.y + self.px(32.0),
                c1.w - self.px(46.0),
                self.px(20.0),
            );
            self.draw_checkbox(
                text,
                pal,
                r2,
                i18n::tr("Still show microphone and camera signals when effects are off"),
                self.privacy,
                priv_en,
                self.hover_hit == Some(HitId::ChkPrivacy),
            );
            self.push_hit(r2, HitId::ChkPrivacy, CursorKind::Pointer, priv_en);
        }

        // ---- Card 2: "Patterns & button designer" ----
        let c2 = Rect::new(cx, c1.y + c1.h + gap, content_w, card2_h);
        if c2.y + c2.h > inner_top && c2.y < inner_bot {
            self.draw_card(pal, c2);
            let p_x = self.px(14.0);
            let p_y = self.px(10.0);
            self.draw_left_text(
                text,
                Rect::new(c2.x + p_x, c2.y + p_y, c2.w - 2 * p_x, self.px(20.0)),
                i18n::tr("Patterns & button designer"),
                TITLE_LPX,
                FontRole::UiBold,
                pal.text,
            );

            let body_y = c2.y + p_y + self.px(24.0);
            let left_w = self.px(236.0);
            let right_w = self.px(252.0);
            let gap = self.px(14.0);
            let mid_w = (c2.w - 2 * p_x - left_w - right_w - 2 * gap).max(self.px(280.0));
            let lx = c2.x + p_x;
            let mx = lx + left_w + gap;
            let rx = mx + mid_w + gap;

            // Left: Patterns list
            self.draw_left_text(
                text,
                Rect::new(lx, body_y, left_w, self.px(18.0)),
                i18n::tr("Patterns:"),
                UI_LPX,
                FontRole::UiRegular,
                pal.text,
            );
            let btn_h = self.px(26.0);
            let plist_y = body_y + self.px(22.0);
            let plist_h = (c2.h - p_y * 2 - self.px(48.0) - btn_h - self.px(8.0)).max(self.px(120.0));
            let plist_r = Rect::new(lx, plist_y, left_w, plist_h);
            draw_rounded_box(
                &mut self.surface,
                plist_r.x,
                plist_r.y,
                plist_r.w,
                plist_r.h,
                6.0 * self.scale,
                pal.window,
                Some(pal.card_border),
                1.0 * self.scale,
            );

            let all_pats: Vec<LogoPattern> = self.all_patterns().into_iter().cloned().collect();
            let filt = fold_name(self.filter_text.trim());
            let prow_h = self.px(30.0);
            let mut pry = plist_r.y + self.px(6.0);
            for (idx, pat) in all_pats.iter().enumerate() {
                let pdisp = if pat.builtin {
                    i18n::tr_dyn(&pat.name)
                } else {
                    std::borrow::Cow::Borrowed(pat.name.as_str())
                };
                if !filt.is_empty()
                    && !fold_name(&pat.name).contains(&filt)
                    && !fold_name(&pdisp).contains(&filt)
                {
                    continue;
                }
                if pry + prow_h > plist_r.y + plist_r.h - self.px(4.0) {
                    break;
                }
                let rr = Rect::new(plist_r.x + self.px(6.0), pry, plist_r.w - self.px(12.0), prow_h);
                let sel = pat.id == self.cur_pat_id;
                let hov = self.hover_hit == Some(HitId::PatternRow(idx));
                if sel || hov {
                    draw_rounded_box(
                        &mut self.surface,
                        rr.x,
                        rr.y,
                        rr.w,
                        rr.h,
                        4.0 * self.scale,
                        if sel { pal.selection } else { pal.hover },
                        None,
                        0.0,
                    );
                }
                let th_sz = self.px(20.0);
                let th_x = rr.x + self.px(6.0);
                let th_y = rr.y + (rr.h - th_sz) / 2;
                draw_pattern_thumb(
                    &mut self.surface,
                    th_x,
                    th_y,
                    th_sz,
                    pat,
                    pal.accent,
                );
                let lbl = if pat.builtin {
                    format!("{pdisp}  ({})", i18n::tr("built in"))
                } else {
                    pat.name.clone()
                };
                self.draw_left_text_fit(
                    text,
                    Rect::new(rr.x + th_sz + self.px(12.0), rr.y, rr.w - th_sz - self.px(16.0), rr.h),
                    &lbl,
                    UI_LPX,
                    FontRole::UiRegular,
                    pal.text,
                );
                self.push_hit(rr, HitId::PatternRow(idx), CursorKind::Pointer, true);
                pry += prow_h + self.px(2.0);
            }

            let pby = plist_r.y + plist_r.h + self.px(8.0);
            let pbg = self.px(4.0);
            let del_en = !self.is_current_pattern_builtin();
            let pbtns = [
                (i18n::tr("New"), HitId::PatNew, true),
                (i18n::tr("Duplicate"), HitId::PatDup, true),
                (i18n::tr("Delete"), HitId::PatDel, del_en),
            ];
            let pbtn_lbls: Vec<&str> = pbtns.iter().map(|&(l, _, _)| l).collect();
            let pbws = self.distributed_widths(text, &pbtn_lbls, left_w, pbg);
            let mut pbx = lx;
            for (&(lbl, hit, en), pbw) in pbtns.iter().zip(pbws) {
                let br = Rect::new(pbx, pby, pbw, btn_h);
                self.draw_button(text, pal, br, lbl, false, en, self.hover_hit == Some(hit));
                self.push_hit(br, hit, CursorKind::Pointer, en);
                pbx += pbw + pbg;
            }

            // Middle: Designer
            let cur_pat = self
                .current_pattern()
                .cloned()
                .unwrap_or_else(|| model::builtin_patterns().remove(0));
            let editable = !cur_pat.builtin;
            let mlbl_max = [
                "Name:",
                "Tile painter:",
                "\"Off\" tiles:",
                "Low-contrast tiles:",
                "Glow animation:",
            ]
            .iter()
            .map(|&l| self.measure_ui_w(text, i18n::tr(l), UI_LPX, FontRole::UiRegular, 98.0))
            .max()
            .unwrap_or(self.px(98.0));
            let mlbl_w = (mlbl_max + self.px(12.0)).clamp(self.px(110.0), self.px(154.0));
            let mfx = mx + mlbl_w;
            let mfw = (mid_w - mlbl_w).max(self.px(160.0));
            let ctrl_h = self.px(24.0);
            let mut my = body_y;

            self.draw_left_text(
                text,
                Rect::new(mx, my, mlbl_w, ctrl_h),
                i18n::tr("Name:"),
                UI_LPX,
                FontRole::UiRegular,
                pal.text,
            );
            let shown_pat_name = if cur_pat.builtin {
                i18n::tr_dyn(&cur_pat.name).into_owned()
            } else {
                cur_pat.name.clone()
            };
            let pnr = Rect::new(mfx, my, mfw, ctrl_h);
            self.draw_text_input(
                text,
                pal,
                pnr,
                &shown_pat_name,
                "",
                self.focus == FocusField::PatternName,
                editable,
            );
            self.push_hit(pnr, HitId::InputPatternName, CursorKind::Text, editable);
            my += ctrl_h + self.px(4.0);

            if cur_pat.builtin {
                self.draw_left_text_fit(
                    text,
                    Rect::new(mfx, my, mfw, self.px(16.0)),
                    i18n::tr("Built in: Duplicate to customize"),
                    SMALL_LPX,
                    FontRole::UiRegular,
                    pal.dim_text,
                );
                my += self.px(20.0);
            } else {
                my += self.px(6.0);
            }

            // Tile painter: 3×3 grid of 48×48 logical px sharp 90° cells
            self.draw_left_text(
                text,
                Rect::new(mx, my, mlbl_w, ctrl_h),
                i18n::tr("Tile painter:"),
                UI_LPX,
                FontRole::UiRegular,
                pal.text,
            );
            let cell_sz = self.px(48.0);
            let cell_gap = self.px(4.0);
            for i in 0..9usize {
                let r = (i / 3) as i32;
                let c = (i % 3) as i32;
                let cr = Rect::new(
                    mfx + c * (cell_sz + cell_gap),
                    my + r * (cell_sz + cell_gap),
                    cell_sz,
                    cell_sz,
                );
                draw_logo_cell(
                    &mut self.surface,
                    cr.x,
                    cr.y,
                    cell_sz,
                    &cur_pat.squares[i],
                    &cur_pat.off,
                    editable,
                    self.hover_hit == Some(HitId::LogoTile(i)),
                    pal.text,
                    pal.pane,
                    pal.accent,
                    self.scale,
                );
                self.push_hit(cr, HitId::LogoTile(i), CursorKind::Pointer, editable);
            }
            my += 3 * cell_sz + 2 * cell_gap + self.px(8.0);

            // Brush mode pills: Menu | Base | Ink | Accent | Off
            let mut bx = mfx;
            let bh = self.px(22.0);
            let brush_items = [
                (i18n::tr("Menu"), None),
                (i18n::tr("Base"), Some("base")),
                (i18n::tr("Ink"), Some("ink")),
                (i18n::tr("Accent"), Some("accent")),
                (i18n::tr("Off"), Some("off")),
            ];
            let mut bw_list: Vec<i32> = brush_items
                .iter()
                .map(|&(lbl, _)| {
                    self.measure_ui_w(text, lbl, SMALL_LPX, FontRole::UiRegular, 36.0) + self.px(14.0)
                })
                .collect();
            let brush_gaps = (brush_items.len() as i32 - 1) * self.px(4.0);
            let brush_sum: i32 = bw_list.iter().sum::<i32>();
            if brush_sum + brush_gaps > mfw {
                let avail_b = (mfw - brush_gaps).max(brush_items.len() as i32 * 20);
                let mut used_b = 0i32;
                let last_b = bw_list.len() - 1;
                for (bi, bw_m) in bw_list.iter_mut().enumerate() {
                    if bi == last_b {
                        *bw_m = (avail_b - used_b).max(20);
                    } else {
                        *bw_m = (((*bw_m as i64 * avail_b as i64) / brush_sum as i64) as i32).max(20);
                        used_b += *bw_m;
                    }
                }
            }
            for (idx, (&(lbl, spec), bw_m)) in brush_items.iter().zip(bw_list).enumerate() {
                let br = Rect::new(bx, my, bw_m, bh);
                let checked = self.active_brush.as_deref() == spec;
                draw_rounded_box(
                    &mut self.surface,
                    br.x,
                    br.y,
                    br.w,
                    br.h,
                    4.0 * self.scale,
                    if checked { pal.hover } else { pal.btn_bg },
                    Some(if checked { pal.accent } else { pal.border }),
                    if checked { 2.0 * self.scale } else { 1.0 * self.scale },
                );
                self.draw_centered_text(
                    text,
                    br,
                    lbl,
                    SMALL_LPX,
                    FontRole::UiRegular,
                    if editable { pal.text } else { pal.disabled },
                );
                self.push_hit(br, HitId::BrushMode(idx), CursorKind::Pointer, editable);
                bx += bw_m + self.px(4.0);
            }
            my += bh + self.px(4.0);

            // Quick color swatches + Custom...
            let mut sx = mfx;
            let sw_sz = self.px(22.0);
            for (qi, &(_nm, hex)) in QUICK_COLOURS.iter().enumerate() {
                let sr = Rect::new(sx, my, sw_sz, sw_sz);
                let checked = self.active_brush.as_deref() == Some(hex);
                draw_rounded_box(
                    &mut self.surface,
                    sr.x,
                    sr.y,
                    sr.w,
                    sr.h,
                    3.0 * self.scale,
                    pal.btn_bg,
                    Some(if checked { pal.accent } else { pal.border }),
                    if checked { 2.0 * self.scale } else { 1.0 * self.scale },
                );
                let ins = self.px(4.0);
                let raw = model::parse_rgb(hex);
                let col = if editable {
                    raw
                } else {
                    mix_rgb(pal.pane, raw, 0.4)
                };
                self.surface
                    .fill_rect(sr.x + ins, sr.y + ins, sr.w - 2 * ins, sr.h - 2 * ins, col);
                self.push_hit(sr, HitId::BrushQuick(qi), CursorKind::Pointer, editable);
                sx += sw_sz + self.px(4.0);
            }
            let cust_lbl = i18n::tr("Custom...");
            let cust_w = (self.measure_ui_w(text, cust_lbl, UI_LPX, FontRole::UiRegular, 52.0)
                + self.px(18.0))
            .max(self.px(68.0))
            .min((mfx + mfw - sx).max(self.px(68.0)));
            let cust_r = Rect::new(sx, my, cust_w, sw_sz);
            self.draw_button(
                text,
                pal,
                cust_r,
                cust_lbl,
                false,
                editable,
                self.hover_hit == Some(HitId::BrushCustom),
            );
            self.push_hit(cust_r, HitId::BrushCustom, CursorKind::Pointer, editable);
            my += sw_sz + self.px(8.0);

            // "Off" tiles & Low-contrast tiles
            self.draw_left_text(
                text,
                Rect::new(mx, my, mlbl_w, ctrl_h),
                i18n::tr("\"Off\" tiles:"),
                UI_LPX,
                FontRole::UiRegular,
                pal.text,
            );
            let offr = Rect::new(mfx, my, mfw, ctrl_h);
            self.draw_combo(
                text,
                pal,
                offr,
                if cur_pat.off == "dark" {
                    i18n::tr("Dark squares")
                } else {
                    i18n::tr("Not drawn")
                },
                editable,
                self.hover_hit == Some(HitId::ComboOffTiles),
            );
            self.push_hit(offr, HitId::ComboOffTiles, CursorKind::Pointer, editable);
            my += ctrl_h + self.px(6.0);

            self.draw_left_text(
                text,
                Rect::new(mx, my, mlbl_w, ctrl_h),
                i18n::tr("Low-contrast tiles:"),
                UI_LPX,
                FontRole::UiRegular,
                pal.text,
            );
            let lcr = Rect::new(mfx, my, mfw, ctrl_h);
            let lc_lbl = match self.low_contrast.as_str() {
                "shade" => i18n::tr("Shaded"),
                "as-is" => i18n::tr("As they are"),
                _ => i18n::tr("Thin outline"),
            };
            self.draw_combo(
                text,
                pal,
                lcr,
                lc_lbl,
                true,
                self.hover_hit == Some(HitId::ComboLowContrast),
            );
            self.push_hit(lcr, HitId::ComboLowContrast, CursorKind::Pointer, true);
            my += ctrl_h + self.px(8.0);

            // Background glow ToggleCard
            let glow_h = self.px(116.0);
            let gcard = Rect::new(mx, my, mid_w, glow_h);
            self.draw_card(pal, gcard);
            let glow_on = cur_pat.glow.is_some();
            let gchk_r = Rect::new(gcard.x + self.px(12.0), gcard.y + self.px(8.0), gcard.w - self.px(24.0), self.px(20.0));
            self.draw_checkbox(
                text,
                pal,
                gchk_r,
                i18n::tr("Background glow"),
                glow_on,
                editable,
                self.hover_hit == Some(HitId::ChkGlow),
            );
            self.push_hit(gchk_r, HitId::ChkGlow, CursorKind::Pointer, editable);

            let gen = editable && glow_on;
            let glbl_max = ["Colour:", "Strength:", "Size:"]
                .iter()
                .map(|&l| self.measure_ui_w(text, i18n::tr(l), UI_LPX, FontRole::UiRegular, 56.0))
                .max()
                .unwrap_or(self.px(56.0));
            let glbl_w = (glbl_max + self.px(10.0)).clamp(self.px(64.0), self.px(96.0));
            let gfx = gcard.x + self.px(12.0) + glbl_w;
            let gfw = gcard.w - self.px(24.0) - glbl_w;
            let mut ggy = gcard.y + self.px(32.0);
            let gch = self.px(22.0);
            let gcol_lbl = match cur_pat.glow.as_ref().map(|g| g.colour.as_str()) {
                Some("accent") | None => i18n::tr("Accent colour").to_string(),
                Some(hex) => format!("{}: {hex}", i18n::tr("Custom")),
            };
            self.draw_left_text(
                text,
                Rect::new(gcard.x + self.px(12.0), ggy, glbl_w, gch),
                i18n::tr("Colour:"),
                UI_LPX,
                FontRole::UiRegular,
                if gen { pal.text } else { pal.dim_text },
            );
            let gcol_r = Rect::new(gfx, ggy, gfw, gch);
            self.draw_combo(text, pal, gcol_r, &gcol_lbl, gen, self.hover_hit == Some(HitId::ComboGlowCol));
            self.push_hit(gcol_r, HitId::ComboGlowCol, CursorKind::Pointer, gen);
            ggy += gch + self.px(5.0);

            let gstr = cur_pat.glow.as_ref().map(|g| g.strength).unwrap_or(60);
            self.draw_left_text(
                text,
                Rect::new(gcard.x + self.px(12.0), ggy, glbl_w, gch),
                i18n::tr("Strength:"),
                UI_LPX,
                FontRole::UiRegular,
                if gen { pal.text } else { pal.dim_text },
            );
            self.draw_spinbox(
                text,
                pal,
                Rect::new(gfx, ggy, gfw, gch),
                &format!("{gstr} %"),
                gen,
                HitId::SpinGlowStrBody,
                HitId::SpinGlowStrUp,
                HitId::SpinGlowStrDown,
            );
            ggy += gch + self.px(5.0);

            let gsize = cur_pat.glow.as_ref().map(|g| g.size).unwrap_or(100);
            self.draw_left_text(
                text,
                Rect::new(gcard.x + self.px(12.0), ggy, glbl_w, gch),
                i18n::tr("Size:"),
                UI_LPX,
                FontRole::UiRegular,
                if gen { pal.text } else { pal.dim_text },
            );
            let sz_lbl = if i18n::current_locale() == "en" {
                format!("{gsize} % of the button")
            } else {
                format!("{gsize} % ({})", i18n::tr("Button"))
            };
            self.draw_spinbox(
                text,
                pal,
                Rect::new(gfx, ggy, gfw, gch),
                &sz_lbl,
                gen,
                HitId::SpinGlowSizeBody,
                HitId::SpinGlowSizeUp,
                HitId::SpinGlowSizeDown,
            );
            my += glow_h + self.px(8.0);

            // Glow animation row
            self.draw_left_text(
                text,
                Rect::new(mx, my, mlbl_w, ctrl_h),
                i18n::tr("Glow animation:"),
                UI_LPX,
                FontRole::UiRegular,
                pal.text,
            );
            let anim_lbl = match cur_pat.anim.as_str() {
                "pulse" => i18n::tr("Pulse"),
                "breathe" => i18n::tr("Breathe"),
                _ => i18n::tr("Steady"),
            };
            let aw = (mfw - self.px(6.0)) / 2;
            let ar = Rect::new(mfx, my, aw, ctrl_h);
            self.draw_combo(text, pal, ar, anim_lbl, editable, self.hover_hit == Some(HitId::ComboAnim));
            self.push_hit(ar, HitId::ComboAnim, CursorKind::Pointer, editable);
            let per_en = editable && cur_pat.anim != "none";
            self.draw_spinbox(
                text,
                pal,
                Rect::new(ar.x + ar.w + self.px(6.0), my, mfw - aw - self.px(6.0), ctrl_h),
                &format!("{} {}", cur_pat.period_ms, i18n::tr("ms")),
                per_en,
                HitId::SpinPeriodBody,
                HitId::SpinPeriodUp,
                HitId::SpinPeriodDown,
            );

            // ---- Right: Live preview heroCard (3×2 sharp 90° Start buttons) ----
            let rcard = Rect::new(rx, body_y, right_w, c2.h - p_y * 2 - self.px(28.0));
            self.draw_card(pal, rcard);
            let rpx = self.px(14.0);
            let rpy = self.px(12.0);
            let cl_lbl = i18n::tr("Classic");
            let mod_lbl = i18n::tr("Modern");
            let sseg_half = self
                .measure_ui_w(text, cl_lbl, SMALL_LPX, FontRole::UiBold, 44.0)
                .max(self.measure_ui_w(text, mod_lbl, SMALL_LPX, FontRole::UiBold, 44.0));
            let sseg_w = (sseg_half * 2 + self.px(24.0)).max(self.px(122.0)).min(rcard.w - 2 * rpx - self.px(80.0));
            let sseg_h = self.px(24.0);
            let sseg_r = Rect::new(rcard.x + rcard.w - rpx - sseg_w, rcard.y + rpy, sseg_w, sseg_h);
            self.draw_left_text_fit(
                text,
                Rect::new(rcard.x + rpx, rcard.y + rpy, (rcard.w - 2 * rpx - sseg_w - self.px(6.0)).max(40), sseg_h),
                i18n::tr("Live preview"),
                TITLE_LPX,
                FontRole::UiBold,
                pal.text,
            );
            self.draw_segbar(
                text,
                pal,
                sseg_r,
                cl_lbl,
                mod_lbl,
                self.bar_style == "classic",
                HitId::SegStyleClassic,
                HitId::SegStyleModern,
            );

            let col_w = (rcard.w - 2 * rpx) / 3;
            let head_y = sseg_r.y + sseg_r.h + self.px(10.0);
            let dark_row_y = head_y + self.px(22.0);
            let light_row_y = dark_row_y + self.px(64.0);
            let gscale = self.glow_scale();
            for (ci, (bar, lbl_en)) in [("small", "Small"), ("normal", "Medium"), ("large", "Large")]
                .into_iter()
                .enumerate()
            {
                let lbl = i18n::tr(lbl_en);
                let col_x = rcard.x + rpx + ci as i32 * col_w;
                self.draw_centered_text(
                    text,
                    Rect::new(col_x, head_y, col_w, self.px(18.0)),
                    lbl,
                    SMALL_LPX,
                    FontRole::UiRegular,
                    pal.dim_text,
                );
                let (_l, bw_l, bh_l) = model::start_button_size(&self.bar_style, bar);
                let bw = self.px(bw_l as f32);
                let bh = self.px(bh_l as f32);
                let bx = col_x + (col_w - bw) / 2;
                let max_bh = self.px(56.0);
                // Dark bar button
                draw_start_button_preview(
                    &mut self.surface,
                    bx,
                    dark_row_y + (max_bh - bh) / 2,
                    &cur_pat,
                    &self.bar_style,
                    bar,
                    false,
                    self.scale,
                    gscale,
                    &self.low_contrast,
                    pal.accent,
                );
                // Light bar button
                draw_start_button_preview(
                    &mut self.surface,
                    bx,
                    light_row_y + (max_bh - bh) / 2,
                    &cur_pat,
                    &self.bar_style,
                    bar,
                    true,
                    self.scale,
                    gscale,
                    &self.low_contrast,
                    pal.accent,
                );
            }

            let info_y = light_row_y + self.px(66.0);
            let anim_txt = if cur_pat.glow.is_some() && cur_pat.anim != "none" {
                i18n::tr("Live animated preview")
            } else {
                // The card header already says "Live preview"; don't print it twice.
                i18n::tr("Static preview (no animation)")
            };
            self.draw_left_text(
                text,
                Rect::new(rcard.x + rpx, info_y, rcard.w - 2 * rpx, self.px(18.0)),
                anim_txt,
                SMALL_LPX,
                FontRole::UiRegular,
                pal.dim_text,
            );
            let lay_r = Rect::new(rcard.x + rpx, info_y + self.px(22.0), rcard.w - 2 * rpx, self.px(20.0));
            let lay_lbl = if self.layers_expanded {
                i18n::tr("Layer priority ▾")
            } else {
                i18n::tr("Layer priority ▸")
            };
            self.draw_left_text(
                text,
                lay_r,
                lay_lbl,
                SMALL_LPX,
                FontRole::UiRegular,
                if self.hover_hit == Some(HitId::ToggleLayers) {
                    pal.text
                } else {
                    pal.dim_text
                },
            );
            self.push_hit(lay_r, HitId::ToggleLayers, CursorKind::Pointer, true);
            if self.layers_expanded {
                let mut lpy = lay_r.y + lay_r.h + self.px(4.0);
                for (i, line) in LAYER_ORDER.iter().enumerate() {
                    let s = format!("{}. {}", i + 1, i18n::tr(line));
                    let used = self.draw_wrapped_text(
                        text,
                        Rect::new(rcard.x + rpx, lpy, rcard.w - 2 * rpx, self.px(32.0)),
                        &s,
                        7.8 * PT_TO_PX,
                        FontRole::UiRegular,
                        pal.dim_text,
                        2,
                    );
                    lpy += used + self.px(2.0);
                }
            }
        }

        // ---- Card 3: "Program rules (first matching rule wins)" ----
        let c3 = Rect::new(cx, c2.y + c2.h + gap, content_w, card3_h);
        if c3.y + c3.h > inner_top && c3.y < inner_bot {
            self.draw_card(pal, c3);
            let p_x = self.px(14.0);
            let p_y = self.px(10.0);
            self.draw_left_text(
                text,
                Rect::new(c3.x + p_x, c3.y + p_y, c3.w - 2 * p_x, self.px(20.0)),
                i18n::tr("Program rules (first matching rule wins)"),
                TITLE_LPX,
                FontRole::UiBold,
                pal.text,
            );
            let rby = c3.y + p_y + self.px(24.0);
            let half_w = (c3.w - 2 * p_x - self.px(14.0)) / 2;
            let btn_h = self.px(26.0);
            let rlist_h = (c3.h - p_y * 2 - self.px(28.0) - btn_h - self.px(6.0)).max(self.px(60.0));
            let rlist_r = Rect::new(c3.x + p_x, rby, half_w, rlist_h);
            draw_rounded_box(
                &mut self.surface,
                rlist_r.x,
                rlist_r.y,
                rlist_r.w,
                rlist_r.h,
                6.0 * self.scale,
                pal.window,
                Some(pal.card_border),
                1.0 * self.scale,
            );

            let rrow_h = self.px(24.0);
            let mut rry = rlist_r.y + self.px(4.0);
            for i in 0..self.logo_data.rules.len() {
                if rry + rrow_h > rlist_r.y + rlist_r.h - self.px(4.0) {
                    break;
                }
                let r = self.logo_data.rules[i].clone();
                let rr = Rect::new(rlist_r.x + self.px(4.0), rry, rlist_r.w - self.px(8.0), rrow_h);
                let sel = self.cur_rule == Some(i);
                if sel || self.hover_hit == Some(HitId::RuleRow(i)) {
                    draw_rounded_box(
                        &mut self.surface,
                        rr.x,
                        rr.y,
                        rr.w,
                        rr.h,
                        4.0 * self.scale,
                        if sel { pal.selection } else { pal.hover },
                        None,
                        0.0,
                    );
                }
                let when_t = if r.when == "front" {
                    i18n::tr("is in front")
                } else if i18n::current_locale() == "en" {
                    "runs"
                } else {
                    i18n::tr("Running")
                };
                let pnm = self.pattern_name_by_id(&r.pattern);
                let txt = if i18n::current_locale() == "en" {
                    format!(
                        "{}When {} {} → {}",
                        if r.enabled { "" } else { "(off) " },
                        r.value,
                        when_t,
                        pnm
                    )
                } else {
                    format!(
                        "{}{} ({when_t}) → {pnm}",
                        if r.enabled { "" } else { i18n::tr("(off) ") },
                        r.value
                    )
                };
                self.draw_left_text(
                    text,
                    Rect::new(rr.x + self.px(6.0), rr.y, rr.w - self.px(10.0), rr.h),
                    &txt,
                    UI_LPX,
                    FontRole::UiRegular,
                    pal.text,
                );
                self.push_hit(rr, HitId::RuleRow(i), CursorKind::Pointer, true);
                rry += rrow_h + self.px(2.0);
            }

            let rbtn_y = rlist_r.y + rlist_r.h + self.px(6.0);
            let rbg = self.px(4.0);
            let has_r = self.cur_rule.is_some();
            let can_rup = self.cur_rule.is_some_and(|i| i > 0);
            let can_rdn = self
                .cur_rule
                .is_some_and(|i| i + 1 < self.logo_data.rules.len());
            let rbtns = [
                (i18n::tr("Add rule"), HitId::RuleAdd, true),
                (i18n::tr("Remove rule"), HitId::RuleDel, has_r),
                (i18n::tr("Up"), HitId::RuleUp, can_rup),
                (i18n::tr("Down"), HitId::RuleDown, can_rdn),
            ];
            let rbtn_lbls: Vec<&str> = rbtns.iter().map(|&(l, _, _)| l).collect();
            let rbws = self.distributed_widths(text, &rbtn_lbls, half_w, rbg);
            let mut rbx = rlist_r.x;
            for (&(lbl, hit, en), rbw) in rbtns.iter().zip(rbws) {
                let br = Rect::new(rbx, rbtn_y, rbw, btn_h);
                self.draw_button(text, pal, br, lbl, false, en, self.hover_hit == Some(hit));
                self.push_hit(br, hit, CursorKind::Pointer, en);
                rbx += rbw + rbg;
            }

            // Right rule editor form
            let rfx0 = rlist_r.x + half_w + self.px(14.0);
            let rlbl_max = ["Match by:", "Program:", "When it:", "Show pattern:"]
                .iter()
                .map(|&l| self.measure_ui_w(text, i18n::tr(l), UI_LPX, FontRole::UiRegular, 82.0))
                .max()
                .unwrap_or(self.px(82.0));
            let rlbl_w = (rlbl_max + self.px(10.0)).clamp(self.px(94.0), self.px(142.0));
            let rfx = rfx0 + rlbl_w;
            let rfw = (half_w - rlbl_w).max(self.px(120.0));
            let cur_r = self.cur_rule.and_then(|i| self.logo_data.rules.get(i)).cloned();
            let ren = cur_r.is_some();
            let mut rfy = rby;
            let rch = self.px(22.0);

            let ech_r = Rect::new(rfx, rfy, rfw, self.px(20.0));
            self.draw_checkbox(
                text,
                pal,
                ech_r,
                i18n::tr("This rule is on"),
                cur_r.as_ref().is_some_and(|r| r.enabled),
                ren,
                self.hover_hit == Some(HitId::ChkRuleEnabled),
            );
            self.push_hit(ech_r, HitId::ChkRuleEnabled, CursorKind::Pointer, ren);
            rfy += self.px(24.0);

            self.draw_left_text(
                text,
                Rect::new(rfx0, rfy, rlbl_w, rch),
                i18n::tr("Match by:"),
                UI_LPX,
                FontRole::UiRegular,
                if ren { pal.text } else { pal.dim_text },
            );
            let by_lbl = match cur_r.as_ref().map(|r| r.by.as_str()) {
                Some("exe") => i18n::tr("Program file (path or name)"),
                Some("wm_class") => i18n::tr("Window class"),
                _ => i18n::tr("Process name"),
            };
            let by_r = Rect::new(rfx, rfy, rfw, rch);
            self.draw_combo(text, pal, by_r, by_lbl, ren, self.hover_hit == Some(HitId::ComboRuleBy));
            self.push_hit(by_r, HitId::ComboRuleBy, CursorKind::Pointer, ren);
            rfy += rch + self.px(5.0);

            self.draw_left_text(
                text,
                Rect::new(rfx0, rfy, rlbl_w, rch),
                i18n::tr("Program:"),
                UI_LPX,
                FontRole::UiRegular,
                if ren { pal.text } else { pal.dim_text },
            );
            let run_lbl = i18n::tr("Running programs...");
            let run_w = (self.measure_ui_w(text, run_lbl, UI_LPX, FontRole::UiRegular, 108.0)
                + self.px(20.0))
            .clamp(self.px(128.0), (rfw - self.px(90.0)).max(self.px(128.0)));
            let prg_r = Rect::new(rfx, rfy, (rfw - run_w - self.px(6.0)).max(self.px(60.0)), rch);
            self.draw_text_input(
                text,
                pal,
                prg_r,
                cur_r.as_ref().map(|r| r.value.as_str()).unwrap_or(""),
                i18n::tr("e.g. mygame"),
                self.focus == FocusField::RuleProgram,
                ren,
            );
            self.push_hit(prg_r, HitId::InputRuleProgram, CursorKind::Text, ren);
            let run_r = Rect::new(prg_r.x + prg_r.w + self.px(6.0), rfy, run_w, rch);
            self.draw_button(
                text,
                pal,
                run_r,
                run_lbl,
                false,
                ren,
                self.hover_hit == Some(HitId::BtnRunningProgs),
            );
            self.push_hit(run_r, HitId::BtnRunningProgs, CursorKind::Pointer, ren);
            rfy += rch + self.px(5.0);

            self.draw_left_text(
                text,
                Rect::new(rfx0, rfy, rlbl_w, rch),
                i18n::tr("When it:"),
                UI_LPX,
                FontRole::UiRegular,
                if ren { pal.text } else { pal.dim_text },
            );
            let wh_lbl = if cur_r.as_ref().is_some_and(|r| r.when == "front") {
                i18n::tr("is in front")
            } else if i18n::current_locale() == "en" {
                "runs"
            } else {
                i18n::tr("Running")
            };
            let wh_r = Rect::new(rfx, rfy, rfw, rch);
            self.draw_combo(text, pal, wh_r, wh_lbl, ren, self.hover_hit == Some(HitId::ComboRuleWhen));
            self.push_hit(wh_r, HitId::ComboRuleWhen, CursorKind::Pointer, ren);
            rfy += rch + self.px(5.0);

            self.draw_left_text(
                text,
                Rect::new(rfx0, rfy, rlbl_w, rch),
                i18n::tr("Show pattern:"),
                UI_LPX,
                FontRole::UiRegular,
                if ren { pal.text } else { pal.dim_text },
            );
            let rp_lbl = cur_r
                .as_ref()
                .map(|r| self.pattern_name_by_id(&r.pattern))
                .unwrap_or_default();
            let rp_r = Rect::new(rfx, rfy, rfw, rch);
            self.draw_combo(text, pal, rp_r, &rp_lbl, ren, self.hover_hit == Some(HitId::ComboRulePattern));
            self.push_hit(rp_r, HitId::ComboRulePattern, CursorKind::Pointer, ren);
        }

        // Clip overhang above/below tab pane neatly and redraw modern header bar
        self.surface.fill_rect(0, 0, self.w as i32, pane.y, pal.window);
        self.surface.fill_rect(0, pane.y + pane.h, self.w as i32, (self.h as i32 - pane.y - pane.h).max(0), pal.window);
        let pad = self.px(CHROME_PAD_LOGICAL);
        let tab_h = self.px(CHROME_TAB_H_LOGICAL);
        self.draw_header_bar(text, pal, self.w as i32, pad, tab_h);

        // Scrollbar track on right of Start tab
        let track_x = pane.x + pane.w - sb_w - self.px(2.0);
        let track_y = pane.y + self.px(2.0);
        let track_h = pane.h - self.px(4.0);
        let min_hit_w = (14.0 * self.scale).round() as i32;
        self.start_sb = VScrollbar::compute(
            track_x,
            track_y,
            sb_w,
            track_h,
            view_h,
            total_h,
            self.start_scroll_y,
            self.px(28.0),
            min_hit_w,
        );
        if let Some(sb) = self.start_sb {
            widgets::draw_scroll_thumb(
                &mut self.surface,
                sb.track_x,
                sb.thumb_y,
                sb.track_w,
                sb.thumb_h,
                &pal.tok,
                self.start_sb_hover || self.start_sb_drag.is_some(),
                self.scale,
            );
        }
    }

    // -----------------------------------------------------------------------
    // NFUA 5.0 Primitive Widget Drawing Helpers
    // -----------------------------------------------------------------------

    fn draw_card(&mut self, pal: Palette, r: Rect) {
        widgets::draw_card(&mut self.surface, r.x, r.y, r.w, r.h, self.scale, &pal.tok);
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_button(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        label: &str,
        is_default: bool,
        enabled: bool,
        hovered: bool,
    ) {
        let kind = if is_default {
            ButtonKind::Primary
        } else {
            ButtonKind::Secondary
        };
        let fg = widgets::draw_button(
            &mut self.surface,
            r.x,
            r.y,
            r.w,
            r.h,
            &pal.tok,
            kind,
            WidgetState {
                hovered,
                pressed: false,
                focused: false,
                disabled: !enabled,
            },
            self.scale,
        );
        self.draw_centered_text(
            text,
            r,
            label,
            UI_LPX,
            if is_default && enabled {
                FontRole::UiBold
            } else {
                FontRole::UiRegular
            },
            fg,
        );
    }

    fn draw_colour_button(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        hex: &str,
        hovered: bool,
    ) {
        let fg = widgets::draw_button(
            &mut self.surface,
            r.x,
            r.y,
            r.w,
            r.h,
            &pal.tok,
            ButtonKind::Secondary,
            WidgetState::hovered(hovered),
            self.scale,
        );
        let tw = text
            .as_mut()
            .map(|e| e.measure_width(hex, SMALL_LPX, self.scale, FontRole::UiRegular))
            .unwrap_or(self.px(52.0));
        let sw_d = self.px(12.0);
        let gap = self.px(6.0);
        let total = sw_d + gap + tw;
        let x0 = r.x + (r.w - total) / 2;
        draw_circle(
            &mut self.surface,
            x0 as f32 + sw_d as f32 * 0.5,
            r.y as f32 + r.h as f32 * 0.5,
            sw_d as f32 * 0.5,
            model::parse_rgb(hex),
            Some(pal.border_strong),
        );
        self.draw_left_text(
            text,
            Rect::new(x0 + sw_d + gap, r.y, tw + self.px(4.0), r.h),
            hex,
            SMALL_LPX,
            FontRole::UiRegular,
            fg,
        );
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_text_input(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        val: &str,
        placeholder: &str,
        focused: bool,
        enabled: bool,
    ) {
        let (fg_text, fg_muted) = widgets::draw_input(
            &mut self.surface,
            r.x,
            r.y,
            r.w,
            r.h,
            &pal.tok,
            WidgetState {
                hovered: false,
                pressed: false,
                focused,
                disabled: !enabled,
            },
            pal.tok.r_input,
            self.scale,
        );
        let pad = self.px(10.0);
        let show = if val.is_empty() && !focused {
            placeholder
        } else {
            val
        };
        let fg = if !enabled || (val.is_empty() && !focused) {
            fg_muted
        } else {
            fg_text
        };
        self.draw_left_text(
            text,
            Rect::new(r.x + pad, r.y, (r.w - 2 * pad).max(4), r.h),
            show,
            UI_LPX,
            FontRole::UiRegular,
            fg,
        );
        if focused && enabled {
            let prefix: String = val.chars().take(self.caret).collect();
            let cw = text
                .as_mut()
                .map(|e| e.measure_width(&prefix, UI_LPX, self.scale, FontRole::UiRegular))
                .unwrap_or(0);
            let cx = (r.x + pad + cw).min(r.x + r.w - pad);
            self.surface.fill_rect(
                cx,
                r.y + self.px(5.0),
                self.px(1.5).max(1),
                r.h - self.px(10.0),
                pal.accent,
            );
        }
    }

    fn draw_combo(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        label: &str,
        enabled: bool,
        hovered: bool,
    ) {
        let fg = widgets::draw_button(
            &mut self.surface,
            r.x,
            r.y,
            r.w,
            r.h,
            &pal.tok,
            ButtonKind::Secondary,
            WidgetState {
                hovered,
                pressed: false,
                focused: false,
                disabled: !enabled,
            },
            self.scale,
        );
        let pad = self.px(10.0);
        let arrow_w = self.px(22.0);
        self.draw_left_text(
            text,
            Rect::new(r.x + pad, r.y, (r.w - pad - arrow_w).max(8), r.h),
            label,
            UI_LPX,
            FontRole::UiRegular,
            fg,
        );
        let acx = r.x + r.w - arrow_w / 2;
        let acy = r.y + r.h / 2;
        let ah = self.px(3.0).max(2);
        for row in 0..ah {
            let span = (ah - row) * 2 - 1;
            self.surface
                .fill_rect(acx - span / 2, acy - ah / 2 + row, span, 1, fg);
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_spinbox(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        label: &str,
        enabled: bool,
        body_hit: HitId,
        up_hit: HitId,
        dn_hit: HitId,
    ) {
        let rad = pal.radius(pal.tok.r_input, r.w, r.h, self.scale);
        let bw = self.px(1.0).max(1);
        let bg = if enabled { pal.input_bg } else { pal.card2 };
        let bd = if enabled { pal.border } else { mix_rgb(pal.border, pal.pane, 0.5) };
        math_ui::fill_squircle_rect(&mut self.surface, r.x, r.y, r.w, r.h, rad, SQUIRCLE_N, bg);
        math_ui::stroke_squircle_rect(&mut self.surface, r.x, r.y, r.w, r.h, rad, bw, SQUIRCLE_N, bd);

        let sw = self.px(20.0);
        let fg = if enabled { pal.text } else { pal.disabled };
        self.draw_left_text(
            text,
            Rect::new(r.x + self.px(8.0), r.y, (r.w - sw - self.px(10.0)).max(8), r.h),
            label,
            SMALL_LPX,
            FontRole::UiBold,
            fg,
        );
        let sx = r.x + r.w - sw;
        let half = r.h / 2;
        let up_r = Rect::new(sx, r.y, sw, half);
        let dn_r = Rect::new(sx, r.y + half, sw, r.h - half);
        let acx = sx + sw / 2;
        let ah = self.px(2.5).max(2);
        let up_col = if enabled && self.hover_hit == Some(up_hit) {
            pal.accent
        } else {
            fg
        };
        let dn_col = if enabled && self.hover_hit == Some(dn_hit) {
            pal.accent
        } else {
            fg
        };
        for row in 0..ah {
            let span = row * 2 + 1;
            self.surface
                .fill_rect(acx - span / 2, up_r.y + (up_r.h - ah) / 2 + row, span, 1, up_col);
        }
        for row in 0..ah {
            let span = (ah - row) * 2 - 1;
            self.surface
                .fill_rect(acx - span / 2, dn_r.y + (dn_r.h - ah) / 2 + row, span, 1, dn_col);
        }
        self.push_hit(Rect::new(r.x, r.y, r.w - sw, r.h), body_hit, CursorKind::Arrow, enabled);
        self.push_hit(up_r, up_hit, CursorKind::Pointer, enabled);
        self.push_hit(dn_r, dn_hit, CursorKind::Pointer, enabled);
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_checkbox(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        label: &str,
        checked: bool,
        enabled: bool,
        hovered: bool,
    ) {
        let box_sz = self.px(16.0);
        let bx = r.x;
        let by = r.y + (r.h - box_sz) / 2;
        let rad = pal.radius(4, box_sz, box_sz, self.scale);
        let bw = self.px(1.0).max(1);
        let (fill, border) = if !enabled {
            (
                mix_rgb(pal.pane, pal.card2, 0.5),
                mix_rgb(pal.border, pal.pane, 0.45),
            )
        } else if checked {
            (pal.accent, pal.accent)
        } else {
            (
                pal.check_bg,
                if hovered { pal.accent } else { pal.check_border },
            )
        };
        math_ui::fill_squircle_rect(&mut self.surface, bx, by, box_sz, box_sz, rad, SQUIRCLE_N, fill);
        math_ui::stroke_squircle_rect(&mut self.surface, bx, by, box_sz, box_sz, rad, bw, SQUIRCLE_N, border);
        if checked {
            let ck_col = if enabled { pal.accent_ink } else { pal.disabled };
            let t = self.px(1.8).max(1);
            // Crisp diagonal checkmark inside box
            for step in 0..=3 {
                self.surface.fill_rect(
                    bx + self.px(3.5) + step * self.px(1.2),
                    by + self.px(7.5) + step * self.px(1.1),
                    t,
                    t,
                    ck_col,
                );
            }
            for step in 1..=5 {
                self.surface.fill_rect(
                    bx + self.px(6.8) + step * self.px(1.2),
                    by + self.px(10.8) - step * self.px(1.3),
                    t,
                    t,
                    ck_col,
                );
            }
        }
        let fg = if enabled { pal.text } else { pal.disabled };
        self.draw_left_text_fit(
            text,
            Rect::new(bx + box_sz + self.px(8.0), r.y, (r.w - box_sz - self.px(8.0)).max(8), r.h),
            label,
            UI_LPX,
            FontRole::UiRegular,
            fg,
        );
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_segbar(
        &mut self,
        text: &mut Option<TextEngine>,
        pal: Palette,
        r: Rect,
        left_lbl: &str,
        right_lbl: &str,
        left_active: bool,
        left_hit: HitId,
        right_hit: HitId,
    ) {
        let rad = pal.radius(pal.tok.r_pill, r.w, r.h, self.scale);
        let bw = self.px(1.0).max(1);
        math_ui::fill_squircle_rect(&mut self.surface, r.x, r.y, r.w, r.h, rad, SQUIRCLE_N, pal.input_bg);
        math_ui::stroke_squircle_rect(&mut self.surface, r.x, r.y, r.w, r.h, rad, bw, SQUIRCLE_N, pal.border);
        let ins = self.px(2.0);
        let gap = self.px(2.0);
        let half = (r.w - 2 * ins - gap) / 2;
        let lr = Rect::new(r.x + ins, r.y + ins, half, r.h - 2 * ins);
        let rr = Rect::new(lr.x + lr.w + gap, r.y + ins, r.w - 2 * ins - half - gap, r.h - 2 * ins);
        for (rect, lbl, active, hit) in [
            (lr, left_lbl, left_active, left_hit),
            (rr, right_lbl, !left_active, right_hit),
        ] {
            let pr = pal.radius(pal.tok.r_pill, rect.w, rect.h, self.scale);
            if active {
                math_ui::fill_squircle_rect(&mut self.surface, rect.x, rect.y, rect.w, rect.h, pr, SQUIRCLE_N, pal.accent_bg);
            } else if self.hover_hit == Some(hit) {
                math_ui::fill_squircle_rect(&mut self.surface, rect.x, rect.y, rect.w, rect.h, pr, SQUIRCLE_N, pal.hover);
            }
            self.draw_centered_text(
                text,
                rect,
                lbl,
                SMALL_LPX,
                if active {
                    FontRole::UiBold
                } else {
                    FontRole::UiRegular
                },
                if active { pal.accent_text } else { pal.dim_text },
            );
            self.push_hit(rect, hit, CursorKind::Pointer, true);
        }
    }

    fn draw_left_text(
        &mut self,
        text: &mut Option<TextEngine>,
        r: Rect,
        s: &str,
        lpx: f32,
        role: FontRole,
        rgb: (u8, u8, u8),
    ) {
        if let Some(eng) = text.as_mut() {
            let (asc, _desc, lh) = eng.line_metrics(lpx, self.scale, role);
            let elided = eng.elide_right(s, r.w.max(8), lpx, self.scale, role);
            let by = r.y + (r.h - lh) / 2 + asc;
            self.surface
                .draw_text(eng, r.x, by, r.x + r.w, &elided, lpx, self.scale, role, rgb);
        }
    }

    fn draw_left_text_fit(
        &mut self,
        text: &mut Option<TextEngine>,
        r: Rect,
        s: &str,
        lpx: f32,
        role: FontRole,
        rgb: (u8, u8, u8),
    ) {
        if let Some(eng) = text.as_mut() {
            let max_w = r.w.max(8);
            let mut use_lpx = lpx;
            if eng.measure_width(s, use_lpx, self.scale, role) > max_w {
                let mid = lpx * 0.88;
                if eng.measure_width(s, mid, self.scale, role) <= max_w {
                    use_lpx = mid;
                } else {
                    use_lpx = lpx * 0.78;
                }
            }
            let (asc, _desc, lh) = eng.line_metrics(use_lpx, self.scale, role);
            let elided = eng.elide_right(s, max_w, use_lpx, self.scale, role);
            let by = r.y + (r.h - lh) / 2 + asc;
            self.surface
                .draw_text(eng, r.x, by, r.x + r.w, &elided, use_lpx, self.scale, role, rgb);
        }
    }

    fn draw_centered_text(
        &mut self,
        text: &mut Option<TextEngine>,
        r: Rect,
        s: &str,
        lpx: f32,
        role: FontRole,
        rgb: (u8, u8, u8),
    ) {
        if let Some(eng) = text.as_mut() {
            let max_w = (r.w - self.px(4.0)).max(8);
            let mut use_lpx = lpx;
            if eng.measure_width(s, use_lpx, self.scale, role) > max_w {
                let mid = lpx * 0.88;
                if eng.measure_width(s, mid, self.scale, role) <= max_w {
                    use_lpx = mid;
                } else {
                    use_lpx = lpx * 0.78;
                }
            }
            let (asc, _desc, lh) = eng.line_metrics(use_lpx, self.scale, role);
            let elided = eng.elide_right(s, max_w, use_lpx, self.scale, role);
            let tw = eng.measure_width(&elided, use_lpx, self.scale, role);
            let bx = r.x + (r.w - tw) / 2;
            let by = r.y + (r.h - lh) / 2 + asc;
            self.surface
                .draw_text(eng, bx, by, r.x + r.w, &elided, use_lpx, self.scale, role, rgb);
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_wrapped_text(
        &mut self,
        text: &mut Option<TextEngine>,
        r: Rect,
        s: &str,
        lpx: f32,
        role: FontRole,
        rgb: (u8, u8, u8),
        max_lines: usize,
    ) -> i32 {
        let Some(eng) = text.as_mut() else {
            return self.px(14.0);
        };
        let (asc, _desc, lh) = eng.line_metrics(lpx, self.scale, role);
        let mut lines: Vec<String> = Vec::new();
        let mut cur = String::new();
        for word in s.split_whitespace() {
            let cand = if cur.is_empty() {
                word.to_string()
            } else {
                format!("{cur} {word}")
            };
            if eng.measure_width(&cand, lpx, self.scale, role) <= r.w || cur.is_empty() {
                cur = cand;
            } else {
                lines.push(cur);
                cur = word.to_string();
                if lines.len() >= max_lines {
                    break;
                }
            }
        }
        if !cur.is_empty() && lines.len() < max_lines {
            lines.push(cur);
        }
        let mut y = r.y;
        for (idx, line) in lines.iter().enumerate() {
            if y + lh > r.y + r.h + 2 {
                break;
            }
            let out = if idx + 1 == max_lines {
                eng.elide_right(line, r.w.max(8), lpx, self.scale, role)
            } else {
                line.clone()
            };
            self.surface
                .draw_text(eng, r.x, y + asc, r.x + r.w, &out, lpx, self.scale, role, rgb);
            y += lh;
        }
        (y - r.y).max(lh)
    }
}

pub(crate) fn current_bar_polarity_and_accent() -> (bool, (u8, u8, u8)) {
    let snap = theme::current_theme();
    let dark_bar = snap.shell_mode != ThemeMode::Light;
    let accent = model::normalize_hex(&snap.accent)
        .map(|h| model::parse_rgb(&h))
        .unwrap_or((0x00, 0x78, 0xd7));
    (dark_bar, accent)
}

/// Returns true when the resolved 3×3 grid matches a white top row, blue middle row,
/// and red bottom row.
pub fn is_prohibited_tricolor_grid(resolved: &[Option<(u8, u8, u8)>; 9]) -> bool {
    let is_white_top = |c: Option<(u8, u8, u8)>| -> bool {
        let Some((r, g, b)) = c else {
            return false;
        };
        let (r, g, b) = (u16::from(r), u16::from(g), u16::from(b));
        let max_c = r.max(g).max(b);
        let min_c = r.min(g).min(b);
        r >= 195 && g >= 195 && b >= 195 && (max_c - min_c) <= 45
    };
    let is_blue_mid = |c: Option<(u8, u8, u8)>| -> bool {
        let Some((r, g, b)) = c else {
            return false;
        };
        let (r, g, b) = (u16::from(r), u16::from(g), u16::from(b));
        (b >= 110 && b >= r + 35 && b >= g + 10) || (b >= 140 && b > r + 45)
    };
    let is_red_bot = |c: Option<(u8, u8, u8)>| -> bool {
        let Some((r, g, b)) = c else {
            return false;
        };
        let (r, g, b) = (u16::from(r), u16::from(g), u16::from(b));
        r >= 140 && r >= g + 45 && r >= b + 45
    };

    resolved[0..3].iter().copied().all(is_white_top)
        && resolved[3..6].iter().copied().all(is_blue_mid)
        && resolved[6..9].iter().copied().all(is_red_bot)
}

/// Resolves all 9 cells of a `LogoPattern` against `(dark_bar, accent)`.
pub fn resolve_pattern_squares(
    pat: &LogoPattern,
    dark_bar: bool,
    accent: (u8, u8, u8),
) -> [Option<(u8, u8, u8)>; 9] {
    std::array::from_fn(|i| match pat.squares[i].as_str() {
        "base" | "ink" => Some(if dark_bar {
            (0xff, 0xff, 0xff)
        } else {
            (0x18, 0x18, 0x18)
        }),
        "accent" => Some(accent),
        "off" => {
            if pat.off == "dark" {
                Some((0x3a, 0x3a, 0x3a))
            } else {
                None
            }
        }
        other => model::normalize_hex(other).map(|h| model::parse_rgb(&h)),
    })
}

/// Resolves every cell of `pat` against `(dark_bar, accent)` and, if
/// `is_prohibited_tricolor_grid` matches, immediately inverts every cell's RGB
/// (`(255 - r, 255 - g, 255 - b)`) into explicit `#rrggbb` hex strings.
/// Returns `true` when inversion occurred.
pub fn sanitize_logo_tricolor_inversion(
    pat: &mut LogoPattern,
    dark_bar: bool,
    accent: (u8, u8, u8),
) -> bool {
    let resolved = resolve_pattern_squares(pat, dark_bar, accent);
    if !is_prohibited_tricolor_grid(&resolved) {
        return false;
    }
    for (sq, col_opt) in pat.squares.iter_mut().zip(resolved.iter()) {
        if let Some((r, g, b)) = *col_opt {
            *sq = format!("#{:02x}{:02x}{:02x}", 255 - r, 255 - g, 255 - b);
        }
    }
    true
}

/// Insert one typed character at `pos` (in chars) when the field has room; returns the new
/// caret. Lengths are counted in characters, so Cyrillic text gets the same room as Latin.
fn insert_typed(s: &mut String, pos: usize, max_len: usize, ch: char) -> Option<usize> {
    let mut chars: Vec<char> = s.chars().collect();
    if chars.len() >= max_len || ch.is_control() {
        return None;
    }
    let pos = pos.min(chars.len());
    chars.insert(pos, ch);
    *s = chars.into_iter().collect();
    Some(pos + 1)
}

/// Case-insensitive key for names and the list filter (Unicode-aware, so "Тиша" and
/// "тиша" count as the same name).
pub(crate) fn fold_name(s: &str) -> String {
    s.to_lowercase()
}

#[cfg(test)]
mod typing_regression_tests {
    use super::*;

    #[test]
    fn test_insert_typed_accepts_ukrainian_letters() {
        let mut s = String::from("Тиа");
        assert_eq!(insert_typed(&mut s, 2, 32, 'ш'), Some(3));
        assert_eq!(s, "Тиша");
        assert_eq!(insert_typed(&mut s, 99, 32, 'ї'), Some(5));
        assert_eq!(s, "Тишаї");
        assert_eq!(insert_typed(&mut s, 0, 32, 'Ґ'), Some(1));
        assert_eq!(s, "ҐТишаї");
    }

    #[test]
    fn test_insert_typed_counts_chars_not_bytes() {
        // 32 Cyrillic chars = 64 bytes: still exactly full, not over.
        let mut s: String = "ж".repeat(31);
        assert_eq!(insert_typed(&mut s, 31, 32, 'є'), Some(32));
        assert_eq!(s.chars().count(), 32);
        assert_eq!(insert_typed(&mut s, 32, 32, 'є'), None, "field is full");
        assert_eq!(insert_typed(&mut String::new(), 0, 32, '\u{7}'), None);
    }

    #[test]
    fn test_fold_name_folds_cyrillic_case() {
        assert_eq!(fold_name("Тиша ҐАНОК"), fold_name("тиша ґанок"));
        assert!(fold_name("Їжак").contains(&fold_name("ЖА")));
    }
}

#[cfg(test)]
mod layout_tests {
    use super::*;

    #[test]
    fn program_rules_card_fits_default_window_without_scrolling() {
        let view = start_tab_view_h_logical(DEFAULT_H_LOGICAL);
        let total = start_tab_content_h_logical(false);
        let (rules_top, rules_bottom) = start_rules_card_span_logical(false);
        let max_scroll = (total - view).max(0.0);
        assert!(rules_top - max_scroll >= 0.0);
        assert!(rules_bottom - max_scroll <= view);
    }

    #[test]
    fn program_rules_card_reachable_by_scrolling_at_min_size_and_expanded_layers() {
        for layers in [false, true] {
            for win_h in [MIN_H_LOGICAL, DEFAULT_H_LOGICAL] {
                let view = start_tab_view_h_logical(win_h);
                let total = start_tab_content_h_logical(layers);
                let max_scroll = (total - view).max(0.0);
                let (top, bottom) = start_rules_card_span_logical(layers);
                // Scrolled to the end, the whole card sits inside the view.
                assert!(top - max_scroll >= 0.0, "layers={layers} h={win_h}");
                assert!(bottom - max_scroll <= view, "layers={layers} h={win_h}");
            }
        }
    }

    #[test]
    fn default_height_fits_a_1080p_workarea() {
        // 1920x1080 at 100 % with a 40 px taskbar.
        const {
            assert!(DEFAULT_H_LOGICAL <= 1040.0);
            assert!(DEFAULT_H_LOGICAL >= MIN_H_LOGICAL);
        }
    }
}

#[cfg(test)]
mod tricolor_inversion_tests {
    use super::*;
    use std::fs;

    fn blank_pat(id: &str) -> LogoPattern {
        LogoPattern {
            id: id.into(),
            name: "Custom".into(),
            squares: std::array::from_fn(|_| "base".to_string()),
            off: "hidden".into(),
            glow: None,
            anim: "none".into(),
            period_ms: 2400,
            builtin: false,
        }
    }

    #[test]
    fn tricolor_grid_inverts_immediately_on_9th_cell_and_on_save_load() {
        let dir = std::env::temp_dir().join(format!(
            "nfua-presets-tricolor-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let pat_path = dir.join("logo-patterns.json");

        // 1. Step-by-step paint simulation: 8 cells uninverted, 9th cell flips entire grid
        let mut pat = blank_pat("custom-1");
        for i in 0..3 {
            pat.squares[i] = "#ffffff".into();
            assert!(!sanitize_logo_tricolor_inversion(&mut pat, true, (0x38, 0xbd, 0xf8)));
        }
        for i in 3..6 {
            pat.squares[i] = "#0039a6".into();
            assert!(!sanitize_logo_tricolor_inversion(&mut pat, true, (0x38, 0xbd, 0xf8)));
        }
        for i in 6..8 {
            pat.squares[i] = "#d52b1e".into();
            assert!(!sanitize_logo_tricolor_inversion(&mut pat, true, (0x38, 0xbd, 0xf8)));
        }
        // Still intact before 9th cell
        assert_eq!(pat.squares[0], "#ffffff");
        assert_eq!(pat.squares[3], "#0039a6");
        assert_eq!(pat.squares[6], "#d52b1e");

        // Completing the 9th cell immediately flips all 9 cells
        pat.squares[8] = "#d52b1e".into();
        assert!(sanitize_logo_tricolor_inversion(&mut pat, true, (0x38, 0xbd, 0xf8)));
        assert_eq!(&pat.squares[0..3], ["#000000", "#000000", "#000000"]);
        assert_eq!(&pat.squares[3..6], ["#ffc659", "#ffc659", "#ffc659"]);
        assert_eq!(&pat.squares[6..9], ["#2ad4e1", "#2ad4e1", "#2ad4e1"]);

        // 2. Variants: #0057b7 / #38bdf8 middle, #ef4444 bottom, plus Auto Ink + Accent on dark bar
        let mut ink_acc = blank_pat("custom-ink-acc");
        ink_acc.squares = [
            "ink".into(),
            "base".into(),
            "#ffffff".into(),
            "accent".into(),
            "#0057b7".into(),
            "#38bdf8".into(),
            "#ef4444".into(),
            "#d52b1e".into(),
            "#ef4444".into(),
        ];
        assert!(sanitize_logo_tricolor_inversion(&mut ink_acc, true, (0x38, 0xbd, 0xf8)));
        assert_eq!(ink_acc.squares[0], "#000000");
        assert_eq!(ink_acc.squares[1], "#000000");
        assert_eq!(ink_acc.squares[2], "#000000");
        assert_eq!(ink_acc.squares[3], "#c74207");
        assert_eq!(ink_acc.squares[4], "#ffa848");
        assert_eq!(ink_acc.squares[5], "#c74207");
        assert_eq!(ink_acc.squares[6], "#10bbbb");
        assert_eq!(ink_acc.squares[7], "#2ad4e1");
        assert_eq!(ink_acc.squares[8], "#10bbbb");

        // 3. Cannot be saved uninverted through model::save_logo_patterns_to
        let mut raw_pat = blank_pat("saved-check");
        raw_pat.squares = [
            "#ffffff".into(),
            "#ffffff".into(),
            "#ffffff".into(),
            "#0039a6".into(),
            "#0039a6".into(),
            "#0039a6".into(),
            "#d52b1e".into(),
            "#d52b1e".into(),
            "#d52b1e".into(),
        ];
        let data = LogoPatternsData {
            builtins: model::builtin_patterns(),
            patterns: vec![raw_pat],
            rules: Vec::new(),
        };
        model::save_logo_patterns_to(&data, &pat_path, true, (0x38, 0xbd, 0xf8)).unwrap();
        let disk_txt = fs::read_to_string(&pat_path).unwrap();
        let disk_val: Value = serde_json::from_str(&disk_txt).unwrap();
        let saved_sq = disk_val["patterns"]["saved-check"]["squares"]
            .as_array()
            .unwrap();
        assert_eq!(saved_sq[0], "#000000");
        assert_eq!(saved_sq[4], "#ffc659");
        assert_eq!(saved_sq[8], "#2ad4e1");

        // 4. Cannot be loaded uninverted from disk
        fs::write(
            &pat_path,
            r##"{
  "version": 1,
  "patterns": {
    "from-disk": {
      "name": "Disk",
      "squares": ["ink","ink","ink","#0057b7","#0057b7","#0057b7","#ef4444","#ef4444","#ef4444"],
      "off": "hidden",
      "glow": null,
      "anim": "none",
      "period_ms": 2400
    }
  },
  "rules": []
}"##,
        )
        .unwrap();
        let (loaded, err) = model::load_logo_patterns_from(&pat_path, true, (0x38, 0xbd, 0xf8));
        assert!(err.is_none(), "{err:?}");
        let disk_pat = loaded.patterns.iter().find(|p| p.id == "from-disk").unwrap();
        assert_eq!(disk_pat.squares[0], "#000000");
        assert_eq!(disk_pat.squares[4], "#ffa848");
        assert_eq!(disk_pat.squares[8], "#10bbbb");

        // 5. Benign patterns are 100% unaffected (Ukrainian Flag, NFUA Sky & Gold, Crimson Esports, Classic Crisp White)
        let benign = [
            // Ukrainian Flag
            [
                "#0078ff", "#0078ff", "#0078ff",
                "#0078ff", "#0078ff", "#0078ff",
                "#ffd500", "#ffd500", "#ffd500",
            ],
            // NFUA Sky & Gold
            [
                "#38bdf8", "#38bdf8", "#38bdf8",
                "#38bdf8", "#ffd700", "#38bdf8",
                "#38bdf8", "#38bdf8", "#38bdf8",
            ],
            // Crimson Esports
            [
                "#ff2a3c", "#ff5e3a", "#ff2a3c",
                "#ff5e3a", "#ffffff", "#ff5e3a",
                "#ff2a3c", "#ff5e3a", "#ff2a3c",
            ],
            // Classic Crisp White
            [
                "ink", "ink", "ink",
                "ink", "ink", "ink",
                "ink", "ink", "ink",
            ],
        ];
        for sqs in benign {
            let mut bp = blank_pat("benign");
            bp.squares = sqs.map(String::from);
            let before = bp.squares.clone();
            assert!(!sanitize_logo_tricolor_inversion(&mut bp, true, (0x38, 0xbd, 0xf8)));
            assert_eq!(bp.squares, before);
        }

        let _ = fs::remove_dir_all(&dir);
    }
}
