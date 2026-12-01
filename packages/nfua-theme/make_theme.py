#!/usr/bin/env python3
"""Build the xfwm4 theme "NFUA", device pixels for 200 % scaling.

Source of truth = two reference snips of the wanted look (kept outside the repository since audit H-12:
README), measured pixel by pixel on the 4K screen:
  title bar 60 px; a 2 px grey border (#4c4e51, the taskbar's edge line) on all four sides,
  buttons inside it (a 1 px border in the title colour was tried first: invisible on a dark desktop);
  active #000000, inactive #2a2a2a; glyphs #ffffff / #aaaaaa;
  buttons 92 x 60 (46 x 30 logical);
  minimise = 20 x 2 line, maximise = 20 x 20 box with 2 px strokes (both hard pixels),
  close = 24 x 24 antialiased X (alpha map below, read from the snip), restore = two 16 x 16 boxes;
  hover = white 10 %, pressed = white 25 %, close hover #c42b1c / pressed #b93427.
xfwm4 does not scale themes, so every number here is a device pixel. Those numbers are the 200 %
theme; `--scale S` draws the same design for display scale S % (theme NFUA-S, e.g.
NFUA-100): every size times S/200, glyphs redrawn at that size. 200 % stays byte-identical
to the measured design. The title font is not in the theme: xfwm4 draws xfconf /general/title_font
through GTK, so it follows the session's Xft/DPI x window scaling factor (the sign-in step sets both
from the same scale).

Usage:
  make_theme.py [--scale S] [outdir]   build one scale (S = percent 100..300 step 25, or factor 1..3;
                                  default 200; outdir default build/<theme name>/xfwm4)
  make_theme.py --theme-names     the theme names of the installed scales (setting "scales"), one per line
  make_theme.py --alias-names     any legacy alias theme names from the transition table, one per line
  make_theme.py --status          JSON: every setting, defaults, install state (read-only)
  make_theme.py --get KEY         print one setting
  make_theme.py --get             every setting as JSON (plus the derived title_size)
  make_theme.py --set KEY VALUE [KEY VALUE ...] [--no-apply]
                                  validate all, save, then --apply (unless --no-apply);
                                  VALUE "default" removes the key. KEY=VALUE also works.
  make_theme.py --set-json JSON|- [--no-apply]
                                  the same from one JSON object (null = default); stdin with -
  make_theme.py --keys            every key: type, allowed values / min-max, default, about (JSON)
  make_theme.py --apply           rebuild every scale + install.sh: copies into the user's themes
                                  folder and makes xfwm4 reload the theme (no xfwm4 restart)
  make_theme.py --reset [--no-apply]  every look setting back to the default (keeps "scales"), apply
  (command `nfua-frames` in ~/.local/bin)
Settings file: ~/.config/nfua/frames/settings.json (nfua_common.paths; a legacy settings file is read
until the first write copies it over; env NFUA_FRAMES_SETTINGS overrides); only keys that differ from
the defaults are stored. Without the file the output is the default look, byte for byte.

Rounded corners (corner_radius, logical px): xfwm4 shapes a frame without a compositor from the
pixmaps' transparent pixels (XShape), so the top corners are cut out of the corner pieces. The
buttons then start corner_radius in from the edge (button_offset), because a button has one pixmap
for normal and maximized windows: with the cut in the corner piece only, a maximized window (corner
pieces hidden, buttons at maximized_offset 0) stays square. Bottom corners: the stock xfwm4 4.20
always adds the whole client rectangle to the frame shape (frame.c frameSetShape), so they stay
square there. With corner_radius > 0 the theme also carries, read only by the patched xfwm4 in
xfwm4-patch/ (the stock one ignores them, so one theme fits both): bottom_corner_radius=R and
bottom-{left,right}-round-* (R x R border ring) for rounded bottom corners; top_corner_radius=R,
rounded_button_offset=0, top-{left,right}-square-* and <button>-round-* (the button at a top corner with
the arc cut in) so the buttons reach the border on rounded windows and tiled ones stay square.
"""
import json, os, re, subprocess, sys
from PIL import Image

HERE = os.path.dirname(os.path.realpath(__file__))
NAME = 'NFUA'                 # the theme's name (NFUA OS 2b, 2026-11-19); NFUA-<percent> for other scales


def _common_dir():
    d = os.environ.get('NFUA_COMMON') or ''
    parent = os.path.dirname(HERE)
    cands = [d, os.path.join(parent, 'nfua-common')]
    try:
        cands += [os.path.join(parent, n) for n in sorted(os.listdir(parent)) if not n.endswith('-dev')]
    except OSError:
        pass
    for p in cands:
        if p and os.path.isfile(os.path.join(p, 'nfua_common', '__init__.py')):
            return p
    return None


def _common():
    """(paths, legacy, apps) from nfua_common ($NFUA_COMMON, a sibling project folder, or installed);
    (None, None, None) when unavailable."""
    d = _common_dir()
    if d and d not in sys.path:
        sys.path.insert(0, d)
    try:
        from nfua_common import apps, legacy, paths
        return paths, legacy, apps
    except Exception:
        return None, None, None


PATHS, LEGACY, APPS = _common()
_ALIAS_LIST = LEGACY.old('name', NAME) if LEGACY else []
ALIAS = _ALIAS_LIST[-1] if _ALIAS_LIST else ''     # legacy name from transition table, if present



def parse_scale(v):
    """Percent (100..300, step 25) from '100', '150%', '1.5' or '2'."""
    t = str(v).strip().rstrip('%')
    try:
        f = float(t)
    except ValueError:
        raise ValueError(f'scale {v!r}: a percent like 100 or a factor like 1.5')
    p = round(f * 100) if f <= 4 else round(f)
    if not 100 <= p <= 300 or p % 25:
        raise ValueError(f'scale {v!r}: 100..300 % in steps of 25')
    return p


def theme_name(p, base=NAME):
    return base if p == 200 else f'{base}-{p}'


def our_names():
    """every theme name this project installs: the NFUA names, their -Alt reload slots, and any legacy alias"""
    bases = (NAME, ALIAS) if ALIAS else (NAME,)
    names = [theme_name(p, b) for b in bases for p in scale_list()]
    names += [theme_name(p) + '-Alt' for p in scale_list()]
    return names


SCALE = 200
if '--scale' in sys.argv:
    _i = sys.argv.index('--scale')
    try:
        SCALE = parse_scale(sys.argv[_i + 1])
    except (IndexError, ValueError) as e:
        sys.exit(f'--scale: {e}')
    del sys.argv[_i:_i + 2]
K = SCALE / 200                 # factor against the measured 200 % design


def px(v, least=1):
    """A 200 % size in device px -> this scale (round half up, at least `least`)."""
    return max(least, int(v * K + 0.5))


APP = 'frames'                  # nfua_common.paths app name (apps.toml id)
_OLD_APP_LIST = ((APPS.names('nfua-frames', 'folder')[1:] if APPS else [])
                 or (LEGACY.old('folder', 'nfua-frames') if LEGACY else []))
_OLD_APP = _OLD_APP_LIST[0] if _OLD_APP_LIST else ''
OLD_DIR = os.path.expanduser('~/.config/' + _OLD_APP) if _OLD_APP else ''


def new_settings():
    if PATHS:
        try:
            return PATHS.config_dir(APP, 'settings.json')
        except Exception:
            pass
    base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(base, 'nfua', APP, 'settings.json')


ENV_SETTINGS = os.environ.get('NFUA_FRAMES_SETTINGS')
NEW_SETTINGS = ENV_SETTINGS or new_settings()
OLD_SETTINGS = os.path.join(OLD_DIR, 'settings.json') if OLD_DIR else ''


def settings_path():
    """The file to read: the new file, else any legacy one (until the first write copies the old
    folder over). Worked out at every call: a value kept from import time would still name the old
    file after the first write in this process (the write's own apply() then read stale settings)."""
    return NEW_SETTINGS if (ENV_SETTINGS or not OLD_SETTINGS or os.path.exists(NEW_SETTINGS)
                            or not os.path.exists(OLD_SETTINGS)) else OLD_SETTINGS


SETTINGS = settings_path()     # at import (kept for callers); the readers below call settings_path()

# key -> (default, kind, allowed, what it does)
KEYS = {
    'title_height':    (60, 'int', (40, 120), 'title bar height in device px (below the top border)'),
    'border':          (2, 'int', (1, 8), 'border width on all four sides, device px'),
    'border_color':    ('#4c4e51', 'color', None, 'border colour (active and inactive)'),
    'title_active':    ('#000000', 'color', None, 'title bar colour, active window (hover/pressed tints follow)'),
    'title_follow_accent': (False, 'bool', None, 'active title bar colour follows the shell accent colour'),
    'title_inactive':  ('#2a2a2a', 'color', None, 'title bar colour, inactive window'),
    'text_active':     ('#ffffff', 'color', None, 'title text + button glyphs, active window'),
    'text_inactive':   ('#aaaaaa', 'color', None, 'title text + button glyphs, inactive window'),
    'close_hover':     ('#c42b1c', 'color', None, 'close button background on hover'),
    'close_pressed':   ('#b93427', 'color', None, 'close button background when pressed'),
    'title_alignment': ('left', 'word', ('left', 'center', 'right'), 'title text alignment'),
    'show_app_icon':   (True, 'bool', None, 'app icon in the title bar (needs O in button_layout)'),
    'button_layout':   ('O|HMC', 'layout', None, 'xfwm4 letters O H M C, each at most once, and one |'),
    'accent_border':   (False, 'bool', None, 'active window border in accent_color (inactive keeps border_color)'),
    'accent_color':    ('#0078d7', 'color', None, 'accent colour (border with accent_border, flat-button hover glyph)'),
    'button_style':    ('current', 'word', ('current', 'flat', 'outline'),
                        'current = filled hover; flat = no fills, the glyph lights up; outline = framed buttons'),
    'corner_radius':   (0, 'int', (0, 12), 'top corner radius in logical px (x2 at 200 %); maximized stays square'),
    'title_font':      ('role:ui', 'font', None, 'title font: role:ui / role:mono / role:serif (nfua_common.fonts) or an '
                        'installed family; written to xfconf xfwm4 /general/title_font (not part of the theme files)'),
    'title_font_size': (9, 'int', (6, 24), 'title font size in points'),
    'title_font_bold': (True, 'bool', None, 'bold title font'),
    # 200 % (the measured design), 100 %, and the fractional display scales the sign-in step asks for
    # (nfua_common.signin: NFUA-125 / -150 / -175), so those screens get their own theme, not the nearest one
    'scales':          ('200,175,150,125,100', 'scales', None, 'display scales (percent) to build + install, 200 always'),
}
FONT_KEYS = ('title_font', 'title_font_size', 'title_font_bold')     # xfconf, no rebuild
# title_size: a preset name for title_height (device px at 200 %); not stored, derived on --get
TITLE_SIZES = {'compact': 48, 'normal': 60, 'large': 72}
# button_side: preset for button_layout + title_alignment; not stored, derived on --get
BUTTON_SIDES = {'right': ('O|HMC', 'left'), 'left': ('CHM|', 'center')}
LOOK_KEYS = [k for k in KEYS if k != 'scales']      # what --reset puts back
# title_height and border are given in 200 % device px; other scales multiply them by S/200.


def parse(key, value, check_installed=True):
    """Validate a string (or JSON value) for KEY; return the typed value or raise ValueError."""
    if key == 'title_size':
        if value not in TITLE_SIZES:
            raise ValueError(f'title_size: one of {", ".join(TITLE_SIZES)}')
        return value
    if key == 'button_side':
        if value not in BUTTON_SIDES:
            raise ValueError(f'button_side: one of {", ".join(BUTTON_SIDES)}')
        return value
    if key not in KEYS:
        raise ValueError(f'unknown key {key!r} (keys: {", ".join(list(KEYS) + ["title_size", "button_side"])})')
    d, kind, extra, _ = KEYS[key]
    v = value.strip() if isinstance(value, str) else value
    if kind == 'int':
        if isinstance(v, bool):
            raise ValueError(f'{key}: not a whole number: {value!r}')
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise ValueError(f'{key}: not a whole number: {value!r}')
        if not extra[0] <= n <= extra[1]:
            raise ValueError(f'{key}: must be {extra[0]}..{extra[1]}')
        return n
    if kind == 'color':
        if not isinstance(v, str) or not re.fullmatch(r'#?[0-9a-fA-F]{6}', v):
            raise ValueError(f'{key}: colour must be #rrggbb')
        return '#' + v.lstrip('#').lower()
    if kind == 'word':
        if v not in extra:
            raise ValueError(f'{key}: one of {", ".join(extra)}')
        return v
    if kind == 'bool':
        if isinstance(v, bool):
            return v
        if str(v).lower() in ('true', '1', 'yes', 'on'):
            return True
        if str(v).lower() in ('false', '0', 'no', 'off'):
            return False
        raise ValueError(f'{key}: true or false')
    if kind == 'font':
        if not isinstance(v, str) or not v:
            raise ValueError(f'{key}: role:ui, role:mono, role:serif or a font family name')
        if v.startswith('role:'):
            if v[5:] not in ('ui', 'mono', 'serif'):
                raise ValueError(f'{key}: roles are role:ui, role:mono, role:serif')
            return v
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._'&+-]{0,63}", v) or re.search(r'\s\d+$', v):
            raise ValueError(f'{key}: not a font family name: {value!r}')
        if check_installed and not family_installed(v):
            raise ValueError(f'{key}: font family not installed: {v!r}')
        return v
    if kind == 'scales':
        try:
            ps = sorted({parse_scale(x) for x in str(v).split(',') if x.strip()}, reverse=True)
        except ValueError as e:
            raise ValueError(f'{key}: {e}')
        if 200 not in ps:
            raise ValueError(f'{key}: must include 200 (the measured design)')
        ps.remove(200)
        return ','.join(str(p) for p in [200] + ps)
    if (not isinstance(v, str) or v.count('|') != 1 or not re.fullmatch(r'[OHMC|]+', v)
            or len(set(v)) != len(v)):
        raise ValueError(f'{key}: letters O H M C (each at most once) and exactly one |')
    return v


def family_installed(fam):
    try:
        out = subprocess.run(['fc-list', ':', 'family'], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return True                     # cannot tell: let xfwm4 / fontconfig fall back
    names = {n.strip().lower() for line in out.splitlines() for n in line.split(',')}
    return fam.lower() in names


def font_family(cfg):
    """title_font -> a family name (a role through nfua_common.fonts, else fontconfig's generic name)."""
    f = cfg['title_font']
    if not f.startswith('role:'):
        return f
    role = f[5:]
    try:
        from nfua_common import fonts
        fam = fonts.resolve(role).get('family')
        if fam:
            return fam
    except Exception:
        pass
    return {'ui': 'Sans', 'mono': 'Monospace', 'serif': 'Serif'}[role]


def title_font_string(cfg):
    """The xfconf value, e.g. 'Arial Bold 9' (Pango font description)."""
    return '%s%s %d' % (font_family(cfg), ' Bold' if cfg['title_font_bold'] else '', cfg['title_font_size'])


def load():
    """Defaults overlaid by the settings file; a bad value or broken file falls back to the default."""
    cfg = {k: v[0] for k, v in KEYS.items()}
    try:
        with open(settings_path()) as f:
            data = json.load(f)
        for k, v in (data.items() if isinstance(data, dict) else ()):
            try:
                cfg[k] = parse(k, v, check_installed=False)
            except ValueError as e:
                print('settings ignored:', e, file=sys.stderr)
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        print('settings file unreadable, using defaults:', e, file=sys.stderr)
    return cfg


def raw_settings():
    try:
        with open(settings_path()) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# _common_dir() is defined at the top next to _common()


def shell_accent(default='#0078d7'):
    d = _common_dir()
    if d and d not in sys.path:
        sys.path.insert(0, d)
    try:
        from nfua_common import theme
        c = str(theme.accent() or '').strip().lower()
        if re.fullmatch(r'#[0-9a-f]{6}', c):
            return c
    except Exception:
        pass
    return default


def luminance(c):
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def effective_title_active(cfg):
    return shell_accent(cfg['title_active']) if cfg.get('title_follow_accent') else cfg['title_active']


def rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _configure(scale=200, cfg=None, raw=None, out=None, accent_color=None):
    """Initialize all scale- and settings-dependent theme parameters for `scale`."""
    global SCALE, K, RAW_SETTINGS, CFG, ACTIVE_COLOR, ACTIVE_RGB, LIGHT_ACTIVE, ACTIVE_TEXT
    global THEME, OUT, TITLE, BORDER, LINE, ACCENT, LINES, STYLE, TOP, BTN_W, BTN_H
    global BG, FG, CLOSE_HOVER, CLOSE_PRESSED, HOVER_A, PRESSED_A
    global RADIUS, CORNER_W, BUTTON_OFFSET, MENU_W, MENU_H, TITLE2_W, TITLE_HOFFSET
    global STROKE, _G, _X, GLYPHS, THEMERC

    SCALE = scale
    K = SCALE / 200                 # factor against the measured 200 % design
    RAW_SETTINGS = raw_settings() if raw is None else raw
    CFG = load() if cfg is None else cfg
    if accent_color is not None and CFG.get('title_follow_accent'):
        ACTIVE_COLOR = accent_color
    else:
        ACTIVE_COLOR = effective_title_active(CFG)
    ACTIVE_RGB = rgb(ACTIVE_COLOR)
    LIGHT_ACTIVE = luminance(ACTIVE_RGB) > 0.35
    ACTIVE_TEXT = CFG['text_active'] if 'text_active' in RAW_SETTINGS else ('#000000' if LIGHT_ACTIVE else CFG['text_active'])
    THEME = theme_name(SCALE)
    OUT = out or os.path.join(HERE, 'build', THEME, 'xfwm4')

    TITLE = px(CFG['title_height'])  # title bar height below the top border
    BORDER = px(CFG['border'])       # all four sides
    LINE = rgb(CFG['border_color'])  # border colour (inactive; active too unless accent_border)
    ACCENT = rgb(CFG['accent_color'])
    LINES = {'active': ACCENT if CFG['accent_border'] else LINE, 'inactive': LINE}
    STYLE = CFG['button_style']
    TOP = TITLE + BORDER          # height of every top pixmap
    BTN_W, BTN_H = px(92), TITLE
    BG = {'active': ACTIVE_RGB, 'inactive': rgb(CFG['title_inactive'])}
    FG = {'active': rgb(ACTIVE_TEXT), 'inactive': rgb(CFG['text_inactive'])}
    CLOSE_HOVER, CLOSE_PRESSED = rgb(CFG['close_hover']), rgb(CFG['close_pressed'])
    HOVER_A, PRESSED_A = 0.10, 0.25
    # App icon ("menu" button) and title text. Measured on xfwm4 4.20: left buttons start at
    # border + button_offset, the icon is centred in the menu pixmap, and the text cannot start
    # before the pixmap's end + 1 (title_horizontal_offset only pulls it back to there).
    RADIUS = min(int(CFG['corner_radius'] * SCALE / 100 + 0.5), TOP)   # device px; 0 = square
    CORNER_W = max(BORDER, RADIUS)  # width of the top corner pieces
    # buttons inside the border (a button over the corner kills its resize handle); with round corners
    # they start after the corner piece, so the cut lives only in the corner pieces (hidden when maximized)
    BUTTON_OFFSET = CORNER_W - BORDER
    MENU_W, MENU_H = px(54), px(32)  # icon slot 11 px inside the border (200 %)
    TITLE2_W = 1
    TITLE_HOFFSET = 0             # never negative: xfwm4 then slides the text under the icon slot and
                                  # clips its first columns (the T of "Task Manager" lost 2 px, 2026-11-13)

    STROKE = px(2)                  # glyph line width
    _G = px(20)                     # glyph box (10 logical px)
    _X = close_alpha() if SCALE == 200 else close_alpha_scaled()
    GLYPHS = {
        'hide': ([[255] * _G] * STROKE, px(36, 0), (TITLE - STROKE) // 2),
        'maximize': (box_alpha(_G, _G, STROKE), px(36, 0), (TITLE - _G) // 2),
        'maximize-toggled': (restore_alpha(), px(36, 0), (TITLE - _G) // 2),
        'close': (_X, (BTN_W - len(_X)) // 2, (TITLE - len(_X)) // 2),
    }
    THEMERC = f"""# {THEME} for xfwm4, generated by nfua-frames/make_theme.py
# Device pixels for {SCALE} % scaling. Edit the script, not the PNGs.
active_text_color={hexc(FG['active'])}
inactive_text_color={hexc(FG['inactive'])}
active_text_shadow_color={hexc(BG['active'])}
inactive_text_shadow_color={hexc(BG['inactive'])}
title_shadow_active=false
title_shadow_inactive=false
title_alignment={CFG['title_alignment']}
title_horizontal_offset={TITLE_HOFFSET}
title_vertical_offset_active={px(1, 0)}
title_vertical_offset_inactive={px(1, 0)}
full_width_title=true
button_offset={BUTTON_OFFSET}
button_spacing=0
button_layout={CFG['button_layout']}
show_app_icon={'true' if CFG['show_app_icon'] else 'false'}
maximized_offset=0
""" + (f"bottom_corner_radius={RADIUS}\ntop_corner_radius={RADIUS}\nrounded_button_offset=0\n" if RADIUS else '')


K = SCALE / 200                 # updated by _configure(); kept here before function defs

# One quadrant-symmetric antialiased X, 24 x 24, values = coverage 0..255 (from ref snip).
_X_EDGE = {0: 0x00, 1: 0x32, 2: 0xee, 3: 0xff}


def close_alpha():
    a = [[0] * 24 for _ in range(24)]
    for y in range(24):
        for d in (y, 23 - y):                      # both diagonals, 5 px wide profile
            for k, v in ((-2, 0x32), (-1, 0xee), (0, 0xff), (1, 0xee), (2, 0x32)):
                x = d + k
                if 0 <= x < 24:
                    a[y][x] = max(a[y][x], v)
    # rounded stroke ends, exactly as in the reference snip
    ends = {(0, 0): 0x00, (0, 1): 0x12, (0, 2): 0x2e, (1, 0): 0x12, (1, 1): 0xce, (2, 0): 0x2e}
    for (y, x), v in ends.items():
        for yy, xx in ((y, x), (y, 23 - x), (23 - y, x), (23 - y, 23 - x)):
            a[yy][xx] = v
    for y in (0, 23):
        a[y][3] = a[y][20] = 0
    for x in (0, 23):
        a[3][x] = a[20][x] = 0
    return a


def close_alpha_scaled():
    """The X for scales other than 200 %: two antialiased diagonals, 12 logical px, drawn 16x and
    box-filtered (the 200 % map above is the measured one)."""
    from PIL import ImageDraw
    n, ss = px(24), 16
    w = 1.17 * SCALE / 100                       # stroke width matching the 200 % map
    im = Image.new('L', (n * ss, n * ss), 0)
    d = ImageDraw.Draw(im)
    e = w / 2 / 2 ** 0.5                         # keep the round ends inside the box
    for (x0, y0, x1, y1) in ((e, e, n - e, n - e), (n - e, e, e, n - e)):
        d.line([(x0 * ss, y0 * ss), (x1 * ss, y1 * ss)], fill=255, width=max(1, round(w * ss)))
        for x, y in ((x0, y0), (x1, y1)):
            r = w * ss / 2
            d.ellipse([x * ss - r, y * ss - r, x * ss + r, y * ss + r], fill=255)
    im = im.resize((n, n), Image.BOX)
    return [[im.getpixel((x, y)) for x in range(n)] for y in range(n)]


def box_alpha(w, h, s=2):
    return [[255 if (x < s or x >= w - s or y < s or y >= h - s) else 0 for x in range(w)] for y in range(h)]


def restore_alpha():
    # 10 x 10 logical: front box (0,2)-(8,10), back box (2,0)-(10,8) showing top + right
    n, o, t = px(20), px(4), STROKE                # 200 %: 20, 4, 2
    a = [[0] * n for _ in range(n)]
    for y in range(n):
        for x in range(n):
            front = 0 <= x < n - o and o <= y < n and not (t <= x < n - o - t and o + t <= y < n - t)
            back = (o <= x < n and 0 <= y < n - o and not (o + t <= x < n - t and t <= y < n - o - t)
                    and not (x < n - o and y >= o))
            a[y][x] = 255 if front or back else 0
    return a


def mix(bg, fg, a):
    # both parts rounded on their own, which reproduces every reference pixel
    # (0x2a under 0xaa at 0xee/255 -> 0xa2, not 0xa1)
    return tuple(int(b * (255 - a) / 255 + 0.5) + int(f * a / 255 + 0.5) for b, f in zip(bg, fg))


def white(bg, frac):
    return tuple(int(b + (255 - b) * frac + 0.5) for b in bg)


def solid(w, h, col):
    return Image.new('RGB', (w, h), col)


def _draw_pill(im, rect, radius, bg, fill):
    """Paint an anti-aliased rounded pill inside `im` over `bg`."""
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    ss = 4
    mask_hi = Image.new('L', (w * ss, h * ss), 0)
    ImageDraw.Draw(mask_hi).rounded_rectangle(
        (0, 0, w * ss - 1, h * ss - 1), radius=max(1, radius * ss), fill=255)
    mask = mask_hi.resize((w, h), Image.Resampling.LANCZOS)
    px_im = im.load()
    px_m = mask.load()
    for y in range(h):
        for x in range(w):
            a = px_m[x, y]
            if a:
                px_im[x0 + x, y0 + y] = mix(bg, fill, a)


def button(kind, state, flush=False):
    line = LINES['active' if state != 'inactive' else 'inactive']
    hot = state in ('prelight', 'pressed')
    base_bg = BG['inactive' if state == 'inactive' else 'active']
    if not hot:
        bg, fg = BG[state], FG[state]
    else:
        if kind == 'close':
            fg = (255, 255, 255)
            bg = CLOSE_HOVER if state == 'prelight' else CLOSE_PRESSED
        else:
            fg = FG['active']
            target = (0, 0, 0) if LIGHT_ACTIVE else (255, 255, 255)
            frac = HOVER_A if state == 'prelight' else PRESSED_A
            bg = tuple(int(b + (t - b) * frac + 0.5) for b, t in zip(BG['active'], target))
    box = None
    pill = RADIUS > 0 and not flush and STYLE == 'current'
    if STYLE == 'flat':                 # no fills: the glyph takes the colour
        fill = base_bg
        if hot:
            c = CLOSE_HOVER if kind == 'close' else ACCENT
            fg = c if state == 'prelight' else tuple(int(v * 0.75 + 0.5) for v in c)
        bg = fill
        im = solid(BTN_W, TOP, bg)
    elif STYLE == 'outline':            # a framed box round the glyph; hover fills only the box
        im = solid(BTN_W, TOP, base_bg)
        bw, bh = px(60), min(px(40), TITLE - 2 * px(4))
        bx, by = (BTN_W - bw) // 2, BORDER + (TITLE - bh) // 2
        t = max(1, px(1))
        edge = fg if hot else mix(base_bg, FG[state], 102)
        im.paste(edge, (bx, by, bx + bw, by + bh))
        im.paste(bg if hot else base_bg, (bx + t, by + t, bx + bw - t, by + bh - t))
        box = (bx + t, by + t, bx + bw - t, by + bh - t)
    elif pill:
        # Stock xfwm4 insets buttons inside top-right/top-left corners; use a framed rounded pill
        # so close hover/pressed never leaves an awkward detached dark gap against the curve.
        im = solid(BTN_W, TOP, base_bg)
        if hot:
            pad_x = px(8)
            pad_y = min(px(8), max(1, (TITLE - px(28)) // 2))
            bx, by = pad_x, BORDER + pad_y
            bw, bh = max(px(20), BTN_W - 2 * pad_x), max(px(20), TITLE - 2 * pad_y)
            pr = min(px(8), RADIUS, bh // 3)
            _draw_pill(im, (bx, by, bx + bw, by + bh), pr, base_bg, bg)
            box = (bx + 2, by + 2, bx + bw - 2, by + bh - 2)
    else:
        im = solid(BTN_W, TOP, bg)
    im.paste(line, (0, 0, BTN_W, BORDER))             # the top border runs over the buttons
    amap, gx, gy = GLYPHS[kind]
    gy += BORDER
    gbg = bg if (STYLE not in ('outline', 'current') or not pill and STYLE == 'current' or hot) else base_bg
    px_ = im.load()
    for y, row in enumerate(amap):
        for x, a in enumerate(row):
            if a:
                cx, cy = gx + x, gy + y
                cbg = bg if (box is None or (box[0] <= cx < box[2] and box[1] <= cy < box[3])) else base_bg
                if STYLE == 'outline' and not hot:
                    cbg = base_bg
                elif pill and not hot:
                    cbg = base_bg
                px_[cx, cy] = mix(cbg, fg, a)
    return im


def round_corner(im, line):
    """Cut the top-left corner of IM (frame corner at 0,0) to RADIUS: outside = transparent (XShape),
    the last BORDER px inside = border colour. Hard pixels (a shape mask has no half pixels)."""
    im = im.convert('RGBA')
    p = im.load()
    r = RADIUS
    for y in range(min(r, im.height)):
        for x in range(min(r, im.width)):
            dx, dy = r - (x + 0.5), r - (y + 0.5)
            d = (dx * dx + dy * dy) ** 0.5
            if d > r:
                p[x, y] = (0, 0, 0, 0)
            elif d > r - BORDER:
                p[x, y] = line + (255,)
    return im


def top_corner(st):
    line = LINES[st]
    if not RADIUS:
        return solid(BORDER, TOP, line)
    im = solid(CORNER_W, TOP, BG[st])
    im.paste(line, (0, 0, BORDER, TOP))
    im.paste(line, (0, 0, CORNER_W, BORDER))
    return round_corner(im, line)


def bottom_round_corner(st):
    """Bottom-left piece for the patched xfwm4's rounded bottom corners (xfwm4-patch/): RADIUS x RADIUS,
    only the border ring along the arc is opaque. The patched WM stacks it above the client and cuts the
    frame (client included) outside the arc; the stock xfwm4 never loads it (other file name)."""
    im = Image.new('RGBA', (RADIUS, RADIUS), (0, 0, 0, 0))
    return round_corner(im, LINES[st]).transpose(Image.FLIP_TOP_BOTTOM)


EDGE_KINDS = {'H': 'hide', 'M': 'maximize', 'C': 'close'}   # O (the app icon) never reaches the arc rows


def edge_buttons():
    """{kind: side} of the buttons that sit in a top corner when the patched xfwm4 puts the buttons at
    the border (rounded_button_offset 0): the first button of the left part, the last of the right."""
    left, _, right = CFG['button_layout'].partition('|')
    out = {}
    if left and left[0] in EDGE_KINDS:
        out[EDGE_KINDS[left[0]]] = 'left'
    if right and right[-1] in EDGE_KINDS:
        out[EDGE_KINDS[right[-1]]] = 'right'
    return out


def round_button(im, side, line):
    """The patched xfwm4's "<button>-round-<state>": the button at a top corner, BORDER px in from the
    frame's side and at its top, gets the frame's arc (outside transparent, the ring in the border colour).
    Built for the right corner; a left one is mirrored."""
    if side == 'left':
        return round_button(im.transpose(Image.FLIP_LEFT_RIGHT), 'right', line).transpose(Image.FLIP_LEFT_RIGHT)
    im = im.convert('RGBA')
    p = im.load()
    r = RADIUS
    cx, cy = im.width + BORDER - r, r
    for y in range(min(r, im.height)):
        for x in range(max(0, int(cx)), im.width):
            dx, dy = (x + 0.5) - cx, cy - (y + 0.5)
            if dx <= 0 or dy <= 0:
                continue
            d = (dx * dx + dy * dy) ** 0.5
            if d > r:
                p[x, y] = (0, 0, 0, 0)
            elif d > r - BORDER:
                p[x, y] = line + (255,)
    return im


def save(im, name):
    im.save(os.path.join(OUT, name + '.png'))


def main(out, quiet=False):
    global OUT
    OUT = out
    os.makedirs(OUT, exist_ok=True)
    for f in os.listdir(OUT):
        if f.endswith('.png') or f == 'themerc':
            os.remove(os.path.join(OUT, f))
    for st in ('active', 'inactive'):
        c, line = BG[st], LINES[st]
        for n in range(1, 6):
            im = solid(TITLE2_W if n == 2 else 8, TOP, c)
            im.paste(line, (0, 0, im.width, BORDER))
            save(im, f'title-{n}-{st}')
        tl = top_corner(st)
        save(tl, f'top-left-{st}')
        save(tl.transpose(Image.FLIP_LEFT_RIGHT), f'top-right-{st}')
        for side in ('left', 'right'):
            save(solid(BORDER, 8, line), f'{side}-{st}')
            save(solid(BORDER, BORDER, line), f'bottom-{side}-{st}')
        save(solid(8, BORDER, line), f'bottom-{st}')
        if RADIUS:   # read only by the patched xfwm4 (xfwm4-patch/), with bottom_corner_radius in themerc
            sq = solid(BORDER, TOP, line)       # top corners of windows that stay square (tiled, ...)
            save(sq, f'top-left-square-{st}')
            save(sq, f'top-right-square-{st}')
            bl = bottom_round_corner(st)
            save(bl, f'bottom-left-round-{st}')
            save(bl.transpose(Image.FLIP_LEFT_RIGHT), f'bottom-right-round-{st}')
    edges = edge_buttons() if RADIUS else {}
    for kind in GLYPHS:
        for st in ('active', 'inactive', 'prelight', 'pressed'):
            im = button(kind, st)
            save(im, f'{kind}-{st}')
            if kind in edges:    # read only by the patched xfwm4 (top_corner_radius in themerc)
                im_flush = button(kind, st, flush=True)
                save(round_button(im_flush, edges[kind], LINES['active' if st != 'inactive' else 'inactive']),
                     f'{kind}-round-{st}')
    for st in ('active', 'inactive', 'prelight', 'pressed'):
        save(solid(MENU_W, MENU_H, BG['inactive' if st == 'inactive' else 'active']), f'menu-{st}')
    with open(os.path.join(OUT, 'themerc'), 'w') as f:
        f.write(THEMERC)
    if not quiet:
        print('wrote', OUT)


def hexc(c):
    return '#%02x%02x%02x' % c


_configure(SCALE)


def build_all(buildroot):
    """Build every configured scale in a single Python process and emit `<theme>|<alias>|wrote <dir>`."""
    raw = raw_settings()
    cfg = load()
    accent = shell_accent(cfg['title_active']) if cfg.get('title_follow_accent') else None
    scales = [int(p) for p in cfg['scales'].split(',')]
    for p in scales:
        t = theme_name(p)
        a = theme_name(p, ALIAS) if ALIAS else ''
        out = os.path.join(buildroot, t, 'xfwm4')
        _configure(p, cfg=cfg, raw=raw, out=out, accent_color=accent)
        main(out, quiet=True)
        print(f'{t}|{a}|wrote {out}')
    return 0


def installed_dir(name=NAME):
    return os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'),
                        'themes', name, 'xfwm4')


def scale_list():
    return [int(p) for p in CFG['scales'].split(',')]


def status():
    """Read-only: writes nothing; reads the installed themerc and one xfconf value."""
    try:
        sel = subprocess.run(['xfconf-query', '-c', 'xfwm4', '-p', '/general/theme'], capture_output=True,
                             text=True, timeout=0.8).stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        sel = None
    inst = None
    inst_dir = installed_dir()
    cands = ([installed_dir(NAME + '-Alt'), installed_dir()] if sel == NAME + '-Alt'
             else [installed_dir(), installed_dir(NAME + '-Alt')])
    if ALIAS:
        cands.append(installed_dir(ALIAS))
    for d in cands:
        try:
            with open(os.path.join(d, 'themerc')) as f:
                inst = f.read()
            inst_dir = d
            break
        except OSError:
            pass
    pids = subprocess.run(['pgrep', '-u', str(os.getuid()), '-x', 'xfwm4'], capture_output=True,
                          text=True).stdout.split()
    nfua_slots = {name: name for p in scale_list() for name in (theme_name(p), theme_name(p) + '-Alt')}
    scales_out = {}
    for p in scale_list():
        t = theme_name(p)
        t_alt = t + '-Alt'
        inst_a = os.path.exists(os.path.join(installed_dir(t), 'themerc'))
        inst_b = os.path.exists(os.path.join(installed_dir(t_alt), 'themerc'))
        slot = t_alt if sel == t_alt else (t if sel == t else None)
        scales_out[str(p)] = {
            'theme': t, 'alt_theme': t_alt,
            'installed': inst_a or inst_b, 'alt_installed': inst_b,
            'selected': slot is not None, 'active_slot': slot,
            'alias': theme_name(p, ALIAS) if ALIAS else '',
            'alias_installed': bool(ALIAS and os.path.exists(
                os.path.join(installed_dir(theme_name(p, ALIAS)), 'themerc'))),
            'alias_selected': bool(ALIAS and sel == theme_name(p, ALIAS)),
        }
    return {
        'app': 'nfua-frames', 'theme': NAME, 'alias': ALIAS, 'running': False, 'pid': None,
        'note': 'generated xfwm4 theme, no process of its own; xfwm4 draws it',
        'xfwm4_pids': [int(p) for p in pids],
        'selected_theme': sel, 'selected': sel in our_names(),
        'active_slot': nfua_slots.get(sel),
        'scales': scales_out,
        'installed': inst is not None, 'installed_dir': inst_dir,
        'installed_matches_settings': inst == THEMERC,
        'settings_file': settings_path(), 'settings_file_exists': os.path.exists(settings_path()),
        'settings': settings_view(), 'defaults': {**{k: v[0] for k, v in KEYS.items()},
                                                  'title_size': 'normal', 'button_side': 'right'},
        'keys': {**{k: {'type': v[1], 'allowed': list(v[2]) if v[2] else None, 'about': v[3]}
                    for k, v in KEYS.items()},
                 'title_size': {'type': 'word', 'allowed': list(TITLE_SIZES) + ['custom'],
                                'about': 'title bar height preset (sets title_height: %s; custom = '
                                         'any other height, read only)' % ', '.join(
                                             '%s %d' % kv for kv in TITLE_SIZES.items())},
                 'button_side': {'type': 'word', 'allowed': list(BUTTON_SIDES) + ['custom'],
                                 'about': 'window button side preset (right = O|HMC + left title, '
                                          'left = CHM| + center title; custom = any other combo, read only)'}},
        'old_settings_file': OLD_SETTINGS if OLD_SETTINGS and os.path.exists(OLD_SETTINGS) else None,
    }


def title_size():
    for name, h in TITLE_SIZES.items():
        if CFG['title_height'] == h:
            return name
    return 'custom'


def button_side(cfg=None):
    c = CFG if cfg is None else cfg
    for name, (layout, align) in BUTTON_SIDES.items():
        if c['button_layout'] == layout and c['title_alignment'] == align:
            return name
    return 'custom'


def settings_view():
    d = dict(CFG)
    d['effective_title_active'] = effective_title_active(CFG)
    d['title_size'] = title_size()
    d['button_side'] = button_side(CFG)
    d['title_font_value'] = title_font_string(CFG)     # what --apply writes to xfconf (read only)
    return d


def _writable_settings():
    """The file a write goes to. First write under the new name: the old folder is copied over once
    (nfua_common.paths.migrate: copy, never move; the old copy stays until the final clean-up)."""
    if ENV_SETTINGS:
        return ENV_SETTINGS
    if OLD_DIR and not os.path.exists(NEW_SETTINGS) and os.path.isdir(OLD_DIR):
        try:
            if PATHS:
                PATHS.migrate(APP, OLD_DIR)
            elif OLD_SETTINGS:
                import shutil
                os.makedirs(os.path.dirname(NEW_SETTINGS), mode=0o700, exist_ok=True)
                if os.path.exists(OLD_SETTINGS):
                    shutil.copy2(OLD_SETTINGS, NEW_SETTINGS)
        except OSError as e:
            print('settings: copy from the old folder failed:', e, file=sys.stderr)
    global SETTINGS
    SETTINGS = NEW_SETTINGS
    return NEW_SETTINGS


def save_settings(changes, reset=False):
    """changes = {key: typed value or 'default'}; reset = drop every look key first."""
    path = _writable_settings()
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    if reset:
        for k in LOOK_KEYS:
            data.pop(k, None)
    ordered = sorted(changes.items(), key=lambda kv: 0 if kv[0] == 'button_side' else 1)
    for key, value in ordered:
        if key == 'title_size':
            key, value = 'title_height', TITLE_SIZES['normal' if value == 'default' else value]
        elif key == 'button_side':
            layout, align = BUTTON_SIDES['right' if value == 'default' else value]
            for sk, sv in (('button_layout', layout), ('title_alignment', align)):
                if sv == KEYS[sk][0]:
                    data.pop(sk, None)
                else:
                    data[sk] = sv
            continue
        v = KEYS[key][0] if value == 'default' else parse(key, value)
        if v == KEYS[key][0]:
            data.pop(key, None)
        else:
            data[key] = v
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + '.tmp%d' % os.getpid()
    with open(tmp, 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write('\n')
    os.replace(tmp, path)


def save_setting(key, value):
    save_settings({key: value})


def _set_xfconf_str(prop, val, what):
    try:
        cur = subprocess.run(['xfconf-query', '-c', 'xfwm4', '-p', prop],
                             capture_output=True, text=True, timeout=3).stdout.strip()
        if cur != val:
            r = subprocess.run(['xfconf-query', '-c', 'xfwm4', '-p', prop, '-n', '-t', 'string',
                                '-s', val], capture_output=True, text=True, timeout=3)
            if r.returncode:
                print(f'{what} not set: ' + (r.stderr.strip() or '?'), file=sys.stderr)
                return 1
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f'{what} not set:', e, file=sys.stderr)
        return 1
    return 0


def apply(theme=True, font=None, layout=None):
    """theme: rebuild every scale and run install.sh (installs into the inactive A/B slot and
    performs one clean xfconf switch between <theme> and <theme>-Alt; no xfwm4 restart).
    font / layout: write title_font / button_layout to xfconf (None = only when stored, so hand-set
    xfconf values are left alone). Returns an exit code."""
    cfg = load()
    if font is None:
        font = font_keys_stored()
    if font and _set_xfconf_str('/general/title_font', title_font_string(cfg), 'title font'):
        return 1
    if layout is None:
        layout = layout_key_stored()
    if layout and _set_xfconf_str('/general/button_layout', cfg['button_layout'], 'button layout'):
        return 1
    if not theme or os.environ.get('NFUA_FRAMES_NO_INSTALL'):
        return 0
    r = subprocess.run([os.path.join(HERE, 'install.sh')], capture_output=True, text=True)
    if r.returncode:
        msg = ((r.stderr or r.stdout).strip().splitlines() or ['?'])[-1]
        print('install failed: ' + msg, file=sys.stderr)
        return 1
    return 0


def font_keys_stored():
    try:
        with open(settings_path()) as f:
            data = json.load(f)
        return isinstance(data, dict) and any(k in data for k in FONT_KEYS)
    except (OSError, ValueError):
        return False


def layout_key_stored():
    try:
        with open(settings_path()) as f:
            data = json.load(f)
        return isinstance(data, dict) and 'button_layout' in data
    except (OSError, ValueError):
        return False


def _automation_problem():
    d = _common_dir()
    if d and d not in sys.path:
        sys.path.insert(0, d)
    try:
        from nfua_common import automation
        return automation.session_problem()
    except Exception as e:
        return 'refusing to change the system: nfua_common.automation check failed (%s)' % e


def keys_json():
    """--keys: every key with kind, allowed values / range, default, about (for presets / editors)."""
    out = {}
    for k, (d, kind, extra, about) in KEYS.items():
        e = {'type': kind, 'default': d, 'about': about}
        if kind == 'int':
            e['min'], e['max'] = extra
        elif kind == 'word':
            e['allowed'] = list(extra)
        elif kind == 'bool':
            e['allowed'] = [True, False]
        elif kind == 'font':
            e['allowed'] = ['role:ui', 'role:mono', 'role:serif', '<installed family>']
        elif kind == 'layout':
            e['allowed'] = 'letters O H M C, each at most once, and one |'
        elif kind == 'scales':
            e['allowed'] = 'comma list of percents 100..300 step 25, 200 included'
        out[k] = e
    out['title_size'] = {'type': 'word', 'default': 'normal', 'allowed': list(TITLE_SIZES),
                         'about': 'preset for title_height (%s); --get says custom for other heights; not stored'
                                  % ', '.join('%s %d' % kv for kv in TITLE_SIZES.items())}
    out['button_side'] = {'type': 'word', 'default': 'right', 'allowed': list(BUTTON_SIDES),
                          'about': 'preset for button_layout + title_alignment (right = O|HMC + left, '
                                   'left = CHM| + center); --get says custom otherwise; not stored'}
    return out


def set_many(pairs, no_apply):
    """pairs = [(key, value)]: all validated first (exit 2, nothing saved), one save, one apply:
    one rebuild + reload only when a theme key is among them; font keys only touch xfconf."""
    changes = {}
    for key, value in pairs:
        try:
            if (key not in KEYS and key not in ('title_size', 'button_side')) or value != 'default':
                parse(key, value)
            if key == 'title_size' and value == 'default':
                value = 'normal'
            elif key == 'button_side' and value == 'default':
                value = 'right'
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        changes[key] = value
    why = _automation_problem()
    if why:
        print('nfua-frames:', why, file=sys.stderr)
        return 3
    save_settings(changes)
    if no_apply:
        return 0
    font = any(k in FONT_KEYS for k in changes)
    theme = any(k not in FONT_KEYS for k in changes)
    layout = any(k in ('button_layout', 'button_side') for k in changes)
    return apply(theme=theme, font=font, layout=layout)


USAGE = ('usage: --status | --keys | --get [KEY] | --set KEY VALUE [KEY VALUE ...] [--no-apply] | '
         '--set-json JSON|- [--no-apply] | --apply | --sync-accent [--no-apply] | --reset [--no-apply] | '
         '--build-all BUILDROOT | --theme-names | --alias-names')


def cli(argv):
    no_apply = '--no-apply' in argv
    argv = [a for a in argv if a != '--no-apply']
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    if argv[0] == '--status' and len(argv) == 1:
        print(json.dumps(status(), indent=1))
        return 0
    if argv[0] == '--theme-names':
        print('\n'.join(theme_name(p) for p in scale_list()))
        return 0
    if argv[0] == '--alias-names':     # legacy alias names, same order as --theme-names
        if ALIAS:
            print('\n'.join(theme_name(p, ALIAS) for p in scale_list()))
        return 0
    if argv[0] == '--legacy-app':
        if _OLD_APP:
            print(_OLD_APP)
        return 0
    if argv[0] == '--get':
        view = settings_view()
        if len(argv) == 1:
            print(json.dumps(view, indent=1, sort_keys=True))
            return 0
        if len(argv) != 2 or argv[1] not in view:
            print('usage: --get [KEY] (keys: %s)' % ', '.join(view), file=sys.stderr)
            return 2
        v = view[argv[1]]
        print(json.dumps(v) if isinstance(v, bool) else v)
        return 0
    if argv[0] == '--set':
        a = []
        for x in argv[1:]:
            a += x.split('=', 1) if ('=' in x and len(a) % 2 == 0) else [x]   # KEY=VALUE
        if not a or len(a) % 2:
            print('usage: --set KEY VALUE [KEY VALUE ...] [--no-apply]', file=sys.stderr)
            return 2
        return set_many(list(zip(a[::2], a[1::2])), no_apply)
    if argv[0] == '--set-json' and len(argv) == 2:
        try:
            data = json.loads(sys.stdin.read() if argv[1] == '-' else argv[1])
            if not isinstance(data, dict):
                raise ValueError('not an object')
        except ValueError as e:
            print('--set-json: a JSON object {"key": value, ...} (or - for stdin): %s' % e, file=sys.stderr)
            return 2
        return set_many([(k, 'default' if v is None else v) for k, v in data.items()], no_apply)
    if argv[0] == '--keys' and len(argv) == 1:
        print(json.dumps(keys_json(), indent=1))
        return 0
    if argv[0] == '--build-all' and len(argv) == 2:
        return build_all(argv[1])
    if argv[0] == '--apply' and len(argv) == 1:
        why = _automation_problem()
        if why:
            print('nfua-frames:', why, file=sys.stderr)
            return 3
        return apply()
    if argv[0] == '--sync-accent' and len(argv) == 1:
        cfg = load()
        if not cfg.get('title_follow_accent') or no_apply:
            return 0
        why = _automation_problem()
        if why:
            print('nfua-frames:', why, file=sys.stderr)
            return 3
        return apply(theme=True, font=None)
    if argv[0] == '--reset' and len(argv) == 1:
        why = _automation_problem()
        if why:
            print('nfua-frames:', why, file=sys.stderr)
            return 3
        had_font = font_keys_stored()
        had_layout = layout_key_stored()
        save_settings({}, reset=True)
        return 0 if no_apply else apply(font=had_font, layout=had_layout)
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1].startswith('--'):
        sys.exit(cli(sys.argv[1:]))
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'build', THEME, 'xfwm4'))
