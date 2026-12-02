"""NFUA Dark/Light palette, accent colour, VTE 16-colour palette, GTK CSS, and font resolution."""
import os

from nfua_common import fonts, theme

# High-contrast 16-colour ANSI palettes tuned for Dark and Light backgrounds
DARK_PALETTE_HEX = (
    "#1c1c1c", "#e74856", "#16c60c", "#f9f1a5", "#3b78ff", "#b4009e", "#61d6d6", "#cccccc",
    "#767676", "#f1707a", "#38f2af", "#fff8b8", "#61a8ff", "#d670d6", "#8be9fd", "#f2f2f2",
)

LIGHT_PALETTE_HEX = (
    "#000000", "#c50f1f", "#13a10e", "#9a6700", "#005fb8", "#881798", "#0b7285", "#595959",
    "#6d6d6d", "#e81123", "#107c10", "#b36b00", "#0078d7", "#b4009e", "#008272", "#202020",
)


def effective_mode(theme_setting="follow"):
    """Return 'dark' or 'light' using NFUA shell theme rules."""
    return theme.mode_for(theme_setting, which="apps")


def palette_colors(theme_setting="follow"):
    """Return dict with window/bar/pane/text/accent/terminal colours for current NFUA mode."""
    mode = effective_mode(theme_setting)
    tbl = theme.table_for(mode)
    if mode == "light":
        term_bg = "#ffffff"
        term_fg = "#111111"
        ansi = LIGHT_PALETTE_HEX
    else:
        term_bg = "#14181f"
        term_fg = "#f0f3f7"
        ansi = DARK_PALETTE_HEX
    return {
        "mode": mode,
        "window": tbl["window"],
        "bar": tbl["bar"],
        "pane": tbl["pane"],
        "text": tbl["text"],
        "text_dim": tbl["text_dim"],
        "border": tbl["border"],
        "line": tbl["line"],
        "hover": tbl["hover"],
        "button": tbl["button"],
        "button_hover": tbl["button_hover"],
        "button_border": tbl["button_border"],
        "field": tbl["field"],
        "field_border": tbl["field_border"],
        "accent": tbl["accent"],
        "accent_hover": tbl["accent_hover"],
        "accent_text": tbl["accent_text"],
        "accent_text_bg": tbl["accent_text_bg"],
        "critical": tbl["critical"],
        "term_bg": term_bg,
        "term_fg": term_fg,
        "ansi": ansi,
    }


def resolve_mono_font(setting_family="default", setting_size=11):
    """Return `(family, size_pt, smooth)` using `nfua_common.fonts`."""
    fam = (setting_family or "").strip()
    if not fam or fam.lower() == "default":
        fam = fonts.family("mono") or "monospace"
    ui_fam = fonts.family("ui") or "sans-serif"
    role_sz = fonts.size("mono")
    try:
        sz = int(setting_size) if setting_size else int(role_sz or 11)
    except (TypeError, ValueError):
        sz = int(role_sz or 11)
    sz = max(6, min(48, sz))
    return fam, ui_fam, sz, fonts.is_smooth()


def build_css(colors, ui_font_family="sans-serif", smooth=True):
    """Build GTK 3 CSS string matching NFUA Dark/Light palette + accent colour."""
    fam = (ui_font_family or "sans-serif").replace("\\", "").replace('"', "")
    is_light = colors.get("mode") == "light"
    valid_fg = "#107c10" if is_light else "#3fb950"
    typo_fg = "#9a6700" if is_light else "#e5a93c"
    return f"""
    window.nfua-terminal-window,
    dialog.nfua-dialog {{
        background-color: {colors["window"]};
        color: {colors["text"]};
        font-family: "{fam}";
    }}
    .nfua-headerbar,
    .nfua-tabstrip-actions {{
        background-color: {colors["bar"]};
        padding: 1px 4px;
    }}
    .nfua-tabbar-btn {{
        min-height: 20px;
        padding: 1px 7px;
    }}
    .nfua-tab-close {{
        background-image: none;
        background-color: transparent;
        border: none;
        color: {colors["text_dim"]};
        padding: 0px 4px;
        min-height: 16px;
        min-width: 16px;
    }}
    .nfua-tab-close:hover {{
        color: {colors["text"]};
        background-color: {colors["hover"]};
        border-radius: 3px;
    }}
    .nfua-helperbar {{
        background-color: {colors["pane"]};
        border-bottom: 1px solid {colors["line"]};
        padding: 3px 6px;
    }}
    .nfua-searchbar {{
        background-color: {colors["bar"]};
        border-bottom: 1px solid {colors["line"]};
        padding: 4px 8px;
    }}
    .nfua-tabbar {{
        background-color: {colors["bar"]};
    }}
    .nfua-btn {{
        background-image: none;
        background-color: {colors["button"]};
        color: {colors["text"]};
        border: 1px solid {colors["button_border"]};
        border-radius: 3px;
        padding: 2px 8px;
        min-height: 22px;
    }}
    .nfua-btn:hover {{
        background-color: {colors["button_hover"]};
        border-color: {colors["accent"]};
    }}
    .nfua-mode-easy {{
        background-image: none;
        background-color: {colors["accent_text_bg"]};
        color: {colors["accent_text"]};
        border: 1px solid {colors["accent"]};
        border-radius: 3px;
        padding: 2px 9px;
        min-height: 22px;
        font-weight: 600;
    }}
    .nfua-mode-easy:hover {{
        background-color: {colors["accent_hover"]};
    }}
    .nfua-mode-standard {{
        background-image: none;
        background-color: {colors["button"]};
        color: {colors["text"]};
        border: 1px solid {colors["button_border"]};
        border-radius: 3px;
        padding: 2px 9px;
        min-height: 22px;
    }}
    .nfua-mode-standard:hover {{
        border-color: {colors["accent"]};
    }}
    .nfua-entry {{
        background-color: {colors["field"]};
        color: {colors["text"]};
        border: 1px solid {colors["field_border"]};
        border-radius: 2px;
        padding: 2px 6px;
    }}
    .nfua-entry:focus {{
        border-color: {colors["accent"]};
    }}
    .nfua-warn-banner {{
        background-color: {colors["pane"]};
        border: 1px solid {colors["critical"]};
        border-radius: 3px;
        padding: 8px;
    }}
    .nfua-code-preview {{
        background-color: {colors["pane"]};
        color: {colors["text"]};
        border: 1px solid {colors["border"]};
        padding: 6px;
    }}
    notebook.nfua-notebook > header {{
        background-color: {colors["bar"]};
        border-bottom: 1px solid {colors["line"]};
        padding: 2px 4px;
    }}
    notebook.nfua-notebook > header tab {{
        background-color: {colors["bar"]};
        color: {colors["text_dim"]};
        padding: 2px 8px;
        min-height: 24px;
        border: none;
        border-bottom: 2px solid transparent;
    }}
    notebook.nfua-notebook > header tab:checked {{
        background-color: {colors["window"]};
        color: {colors["text"]};
        border-bottom: 2px solid {colors["accent"]};
    }}
    paned > separator {{
        background-color: {colors["line"]};
        min-width: 2px;
        min-height: 2px;
    }}
    .nfua-pane-focused {{
        border-top: 2px solid {colors["accent"]};
    }}
    .nfua-pane-idle {{
        border-top: 2px solid transparent;
    }}
    .nfua-about-title {{
        font-size: 14pt;
        font-weight: bold;
        color: {colors["text"]};
    }}
    .nfua-about-version {{
        background-color: {colors["bar"]};
        color: {colors["text_dim"]};
        border: 1px solid {colors["border"]};
        border-radius: 9px;
        padding: 1px 8px;
        font-size: 8.5pt;
        font-weight: 600;
    }}
    .nfua-about-dim {{
        color: {colors["text_dim"]};
    }}
    .nfua-about-bullet {{
        color: {colors["accent"]};
        font-weight: bold;
    }}
    .nfua-about-section {{
        font-weight: bold;
        color: {colors["text"]};
    }}
    .nfua-about-keycap {{
        background-color: {colors["bar"]};
        color: {colors["text"]};
        border: 1px solid {colors["border"]};
        border-radius: 4px;
        padding: 2px 7px;
        font-size: 8.5pt;
        font-weight: 600;
    }}
    .nfua-about-divider {{
        background-color: {colors["line"]};
        min-height: 1px;
    }}
    .nfua-ghost-text {{
        color: {colors["text_dim"]};
        opacity: 0.58;
        background-color: transparent;
    }}
    .nfua-suggest-popup {{
        background-color: {colors["pane"]};
        color: {colors["text"]};
        border: 1px solid {colors["border"]};
        border-radius: 4px;
        padding: 4px;
    }}
    .nfua-suggest-header {{
        padding: 2px 6px 4px 6px;
        border-bottom: 1px solid {colors["line"]};
        font-size: 8.5pt;
    }}
    .nfua-suggest-status-valid {{
        color: {valid_fg};
    }}
    .nfua-suggest-status-typo {{
        color: {typo_fg};
    }}
    .nfua-suggest-status-unknown {{
        color: {colors["critical"]};
    }}
    .nfua-suggest-row {{
        padding: 3px 6px;
        border-radius: 3px;
        background-color: transparent;
    }}
    .nfua-suggest-row:hover {{
        background-color: {colors["hover"]};
    }}
    .nfua-suggest-row-selected {{
        background-color: {colors["accent_text_bg"]};
        color: {colors["accent_text"]};
    }}
    .nfua-suggest-row-selected .nfua-suggest-cmd,
    .nfua-suggest-row-selected .nfua-suggest-desc {{
        color: {colors["accent_text"]};
    }}
    .nfua-suggest-cmd {{
        font-weight: 600;
        color: {colors["text"]};
    }}
    .nfua-suggest-desc {{
        color: {colors["text_dim"]};
        font-size: 8.5pt;
    }}
    .nfua-suggest-badge {{
        background-color: {colors["bar"]};
        color: {colors["text_dim"]};
        border: 1px solid {colors["border"]};
        border-radius: 3px;
        padding: 0px 4px;
        font-size: 7.5pt;
    }}
    .nfua-suggest-footer {{
        color: {colors["text_dim"]};
        font-size: 7.5pt;
        padding: 3px 6px 1px 6px;
        border-top: 1px solid {colors["line"]};
    }}
    """


def gdk_rgba(hex_color):
    """Parse '#rrggbb' into a Gdk.RGBA."""
    import gi
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk
    c = Gdk.RGBA()
    c.parse(hex_color)
    return c


def cairo_font_options(smooth):
    """Return cairo.FontOptions matching NFUA hard-pixel or smooth font setting."""
    import cairo
    opts = cairo.FontOptions()
    if smooth:
        opts.set_antialias(cairo.Antialias.DEFAULT)
        opts.set_hint_style(cairo.HintStyle.SLIGHT)
    else:
        opts.set_antialias(cairo.Antialias.NONE)
        opts.set_hint_style(cairo.HintStyle.FULL)
    return opts
