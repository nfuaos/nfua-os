"""Modern Grid Start Menu view and helpers for nfua-startmenu (R36).

Provides:
- Pure-Python sizing presets (`compact | normal | large`), taskbar alignment + smart
  positioning math, window corner-radius reader (`nfua-frames`), and pinned-folder
  data operations (create, add, remove, rename, ungroup, reorder, move-to-front)
  keeping full backward compatibility with flat `pinned` lists in `config.json`.
- Qt6 widgets for the Modern Grid Start Menu card: instant-focus rounded search bar,
  Pinned Apps grid with 2x2 folder preview tiles, drag-to-reorder & drag-to-group,
  inline folder popover (rename / launch / remove / ungroup), collapsible local Recent
  row (hidden in Full-grid mode when `modern_show_recent=False`), expandable All apps
  view with bottom-pinned NFUA OS Links, full right-click tile menus, and footer bar
  with user avatar, My PC / Downloads / Documents / Settings shortcuts, and Power menu.
"""
import json
import os
import re
import time

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, QStandardPaths, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QBitmap, QColor, QCursor, QFont, QFontMetrics, QIcon, QImage,
                         QPainter, QPainterPath, QPen, QPixmap, QRegion)
from PyQt6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common.qt import qround


# ---------------------------------------------------------------- presets & sizing
MODERN_PRESETS = {
    'compact': dict(
        width=540, height=560, cols=5, icon_px=36, tile_h=82,
        font_px=12, label_px=11, header_px=13, search_h=34, footer_h=46,
        pad=16, grid_gap=4, recent_cols=2, recent_rows=2, recent_row_h=44,
    ),
    'normal': dict(
        width=620, height=640, cols=6, icon_px=40, tile_h=88,
        font_px=13, label_px=11, header_px=14, search_h=38, footer_h=50,
        pad=20, grid_gap=6, recent_cols=2, recent_rows=2, recent_row_h=46,
    ),
    'large': dict(
        width=700, height=720, cols=6, icon_px=48, tile_h=102,
        font_px=15, label_px=12, header_px=15, search_h=42, footer_h=56,
        pad=22, grid_gap=6, recent_cols=2, recent_rows=3, recent_row_h=50,
    ),
}

MODERN_GAP_LOGICAL = 8   # subtle floating margin above the taskbar (logical px)


def modern_size(preset_name='normal', work_w=None, work_h=None, height_min=380):
    """Return `(width, height, spec)` in logical px for the Modern Grid preset, clamped cleanly
    to the available monitor work area so the menu never overflows small screens."""
    spec = dict(MODERN_PRESETS.get(preset_name) or MODERN_PRESETS['normal'])
    w = spec['width']
    h = spec['height']
    if work_w and work_w > 0:
        w = max(440, min(w, int(work_w) - 16))
    if work_h and work_h > 0:
        avail_h = max(height_min, int(work_h) - MODERN_GAP_LOGICAL)
        h = max(height_min, min(h, avail_h))
    return w, h, spec


# ---------------------------------------------------------------- external settings readers
def read_corner_radius(environ=None):
    """Read the user's window corner radius (`0..12` logical px: Square=0, Small=4, Medium=8,
    Large=12) from `nfua-frames` settings. Defaults to 0 when unset or unreadable."""
    env = os.environ if environ is None else environ
    cands = []
    if env.get('NFUA_FRAMES_SETTINGS'):
        cands.append(env['NFUA_FRAMES_SETTINGS'])
    cfg_home = env.get('XDG_CONFIG_HOME') or os.path.join(env.get('HOME') or os.path.expanduser('~'), '.config')
    cands.append(os.path.join(cfg_home, 'nfua', 'frames', 'settings.json'))
    for path in cands:
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict) and 'corner_radius' in data:
                val = int(data['corner_radius'])
                return max(0, min(12, val))
        except (OSError, ValueError, TypeError):
            continue
    return 0


def taskbar_alignment(geo=None, config_path=None, environ=None):
    """Determine taskbar alignment (`'center'` or `'left'`).

    Checks the live taskbar geometry first (`geo['alignment']`), then falls back to reading
    the taskbar configuration file (`config.json` / `settings.json`). Defaults to `'left'`."""
    if isinstance(geo, dict):
        al = geo.get('alignment')
        if al in ('left', 'center'):
            return al
    env = os.environ if environ is None else environ
    cands = []
    if config_path:
        cands.append(config_path)
    if env.get('NFUA_TASKBAR_CONFIG'):
        cands.append(env['NFUA_TASKBAR_CONFIG'])
    cfg_home = env.get('XDG_CONFIG_HOME') or os.path.join(env.get('HOME') or os.path.expanduser('~'), '.config')
    tb_dir = os.path.join(cfg_home, 'nfua', 'taskbar')
    cands.append(os.path.join(tb_dir, 'config.json'))
    cands.append(os.path.join(tb_dir, 'settings.json'))
    for path in cands:
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        al = data.get('alignment')
        if al in ('left', 'center'):
            return al
        if data.get('style') == 'modern':
            return 'center'
        return 'left'
    return 'left'


def modern_menu_origin(geo, w, h, alignment=None, gap_px=0):
    """Top-left corner `(x, y)` in screen px for a `w x h` Modern Grid Start Menu.

    - When taskbar alignment is `'center'`: centers neatly above (or beside) the taskbar
      across the monitor work area.
    - When taskbar alignment is `'left'`: anchors cleanly above (or beside) the Start button.
    - Clamps strictly inside the work area on all four edges (`bottom`, `top`, `left`, `right`).
    Returns `(x, y)` or `None` if `geo` is unusable."""
    try:
        edge = geo['edge']
        bx, by, bw, bh = geo.get('shown_rect') or geo['rect']
        sx, sy, sw, sh = (geo.get('parts') or {}).get('start') or (bx, by, min(bw, bh), min(bw, bh))
        wx, wy, ww, wh = geo.get('workarea') or geo['monitor']
    except (KeyError, TypeError, ValueError):
        return None
    align = alignment if alignment in ('left', 'center') else taskbar_alignment(geo)
    gap = max(0, int(gap_px))
    if edge in ('bottom', 'top'):
        x = (wx + (ww - w) / 2.0) if align == 'center' else sx
        y = (by - h - gap) if edge == 'bottom' else (by + bh + gap)
    elif edge in ('left', 'right'):
        y = (wy + (wh - h) / 2.0) if align == 'center' else sy
        x = (bx + bw + gap) if edge == 'left' else (bx - w - gap)
    else:
        return None
    x = max(wx, min(x, wx + ww - w))
    y = max(wy, min(y, wy + wh - h))
    return round(x), round(y)


# ---------------------------------------------------------------- pinned folders data model
_CAT_FOLDER_NAMES = {
    'Game': 'Games',
    'Graphics': 'Creative',
    'AudioVideo': 'Media',
    'Development': 'Development',
    'Network': 'Internet',
    'Office': 'Office',
    'System': 'Tools',
    'Settings': 'Settings',
    'Utility': 'Tools',
}


def validate_pinned_folders(raw):
    """Validate and normalize `pinned_folders` config value.

    Expected schema: list of `{"id": str, "name": str, "apps": ["a.desktop", ...]}`.
    Missing `id` fields are assigned deterministic ids (`folder-1`, ...)."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ValueError('takes JSON list, e.g. \'[{"id":"f1","name":"Games","apps":["a.desktop"]}]\'')
    if not isinstance(raw, list):
        raise ValueError('must be a JSON list of folder objects')
    out = []
    used_ids = set()
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ValueError('each folder entry must be a JSON object')
        name = entry.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ValueError('each folder must have a non-empty string "name"')
        apps = entry.get('apps')
        if not (isinstance(apps, list) and all(isinstance(a, str) and a.endswith('.desktop') and '/' not in a for a in apps)):
            raise ValueError('folder "apps" must be a list of launcher ids like "name.desktop"')
        fid = entry.get('id')
        if fid is not None and (not isinstance(fid, str) or not fid.strip()):
            raise ValueError('folder "id" must be a non-empty string')
        if not fid:
            n = idx + 1
            while f'folder-{n}' in used_ids:
                n += 1
            fid = f'folder-{n}'
        if fid in used_ids:
            raise ValueError(f'duplicate folder id: {fid!r}')
        used_ids.add(fid)
        dedup = list(dict.fromkeys(apps))
        out.append({'id': fid.strip(), 'name': name.strip()[:48], 'apps': dedup})
    return out


def sanitize_pinned_folders(raw):
    """Defensively normalize `pinned_folders` from disk or runtime config without raising.

    Skips malformed entries (non-list, non-dict, non-string id/name, non-list apps,
    non-string or unhashable app ids) and ensures unique non-empty ids."""
    if not isinstance(raw, list):
        return []
    out = []
    used_ids = set()
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            continue
        raw_name = entry.get('name')
        name = raw_name.strip()[:48] if isinstance(raw_name, str) else ''
        if not name:
            continue
        raw_apps = entry.get('apps')
        if not isinstance(raw_apps, list):
            continue
        apps = []
        seen_apps = set()
        for a in raw_apps:
            if isinstance(a, str) and a.endswith('.desktop') and '/' not in a and a not in seen_apps:
                seen_apps.add(a)
                apps.append(a)
        if not apps:
            continue
        raw_id = entry.get('id')
        fid = raw_id.strip() if isinstance(raw_id, str) else ''
        if not fid or fid in used_ids:
            n = idx + 1
            while f'folder-{n}' in used_ids:
                n += 1
            fid = f'folder-{n}'
        used_ids.add(fid)
        out.append({'id': fid, 'name': name, 'apps': apps})
    return out


def _clean_pins(pinned_ids):
    if not isinstance(pinned_ids, list):
        return []
    out = []
    seen = set()
    for aid in pinned_ids:
        if isinstance(aid, str) and aid and aid not in seen:
            seen.add(aid)
            out.append(aid)
    return out


def _next_folder_id(folders):
    used = {f.get('id') for f in folders if isinstance(f, dict) and isinstance(f.get('id'), str)}
    n = 1
    while f'folder-{n}' in used:
        n += 1
    return f'folder-{n}'


def suggest_folder_name(app_ids, apps_map):
    """Pick a friendly initial name when grouping tiles based on shared XDG categories."""
    cat_sets = []
    for aid in app_ids:
        a = apps_map.get(aid)
        if a and a.get('cats'):
            cat_sets.append(set(a['cats']))
    if cat_sets:
        common = set.intersection(*cat_sets) if len(cat_sets) > 1 else cat_sets[0]
        for cat, label in _CAT_FOLDER_NAMES.items():
            if cat in common:
                return label
        for cat, label in _CAT_FOLDER_NAMES.items():
            if any(cat in cs for cs in cat_sets):
                return label
    return 'New folder'


def resolve_modern_tiles(pinned_ids, folders, apps_map, pins_map):
    """Build ordered Modern Grid tiles from flat `pinned_ids` + structured `folders`.

    Each folder appears at the position of its first member in `pinned_ids`.
    Returns a list of tuples:
      - `('app', app_dict)`
      - `('folder', {'id': str, 'name': str, 'apps': [app_dict, ...], 'app_ids': [str, ...]})`"""
    def lookup(aid):
        return apps_map.get(aid) or pins_map.get(aid)

    folder_list = sanitize_pinned_folders(folders)
    app_to_folder = {}
    for f in folder_list:
        for aid in f['apps']:
            app_to_folder.setdefault(aid, f)

    tiles = []
    emitted_folders = set()
    emitted_apps = set()

    def emit_folder(f):
        fid = f['id']
        if fid in emitted_folders:
            return
        emitted_folders.add(fid)
        resolved = []
        r_ids = []
        for aid in f['apps']:
            if aid in emitted_apps:
                continue
            a = lookup(aid)
            if a is not None:
                resolved.append(a)
                r_ids.append(aid)
                emitted_apps.add(aid)
        if resolved:
            tiles.append(('folder', {'id': fid, 'name': f['name'], 'apps': resolved, 'app_ids': r_ids}))

    for aid in _clean_pins(pinned_ids):
        f = app_to_folder.get(aid)
        if f is not None:
            emit_folder(f)
            continue
        if aid in emitted_apps:
            continue
        a = lookup(aid)
        if a is not None:
            emitted_apps.add(aid)
            tiles.append(('app', a))

    # Include any folders whose apps were configured directly via --set pinned_folders
    for f in folder_list:
        if f['id'] not in emitted_folders:
            emit_folder(f)

    return tiles


def _block_ids_for_tile(tile, folders_by_id):
    kind, val = tile
    if kind == 'app':
        return [val['id']]
    f = folders_by_id.get(val['id'])
    return list(f['apps']) if f else list(val.get('app_ids') or [])


def group_into_folder(pinned_ids, folders, source_id, target_id, apps_map, name=None):
    """Create a new folder containing `[target_id, source_id]` (or `[source_id]` alone when
    `target_id is None`). Keeps all member IDs contiguous in `pinned_ids`.
    Returns `(new_pinned, new_folders, new_folder_id)`."""
    pins = _clean_pins(pinned_ids)
    flds = sanitize_pinned_folders(folders)
    members = [i for i in ([target_id, source_id] if target_id and target_id != source_id else [source_id])
               if isinstance(i, str) and i]
    if not members:
        return pins, flds, None
    # Remove members from any existing folders
    cleaned = []
    for f in flds:
        f['apps'] = [a for a in f['apps'] if a not in members]
        if f['apps']:
            cleaned.append(f)
    flds = cleaned

    anchor = target_id if target_id in pins else (source_id if source_id in pins else None)
    insert_at = pins.index(anchor) if anchor is not None else len(pins)
    rest = [i for i in pins if i not in members]
    # Adjust insertion position after removals preceding anchor
    removed_before = sum(1 for i in pins[:insert_at] if i in members)
    insert_at = max(0, min(insert_at - removed_before, len(rest)))
    for offset, mid in enumerate(members):
        rest.insert(insert_at + offset, mid)

    fid = _next_folder_id(flds)
    fname = (name or '').strip() or suggest_folder_name(members, apps_map)
    flds.append({'id': fid, 'name': fname[:48], 'apps': members})
    return rest, flds, fid


def add_to_folder(pinned_ids, folders, app_id, folder_id):
    """Add `app_id` into existing folder `folder_id` and keep it contiguous in `pinned_ids`."""
    pins = _clean_pins(pinned_ids)
    flds = sanitize_pinned_folders(folders)
    target = next((f for f in flds if f['id'] == folder_id), None)
    if target is None or not isinstance(app_id, str) or not app_id:
        return pins, flds
    cleaned = []
    for f in flds:
        if f['id'] != folder_id:
            f['apps'] = [a for a in f['apps'] if a != app_id]
        if f['apps'] or f['id'] == folder_id:
            cleaned.append(f)
    flds = cleaned
    if app_id not in target['apps']:
        target['apps'].append(app_id)
    # Place app_id right after the last member of target in pins
    if app_id in pins:
        pins.remove(app_id)
    positions = [pins.index(a) for a in target['apps'] if a in pins and a != app_id]
    pos = (max(positions) + 1) if positions else len(pins)
    pins.insert(pos, app_id)
    return pins, flds


def remove_from_folder(pinned_ids, folders, app_id, folder_id):
    """Remove `app_id` from folder `folder_id` while keeping `app_id` pinned on the grid."""
    pins = _clean_pins(pinned_ids)
    flds = sanitize_pinned_folders(folders)
    target = next((f for f in flds if f['id'] == folder_id), None)
    if target is None or app_id not in target['apps']:
        return pins, flds
    target['apps'] = [a for a in target['apps'] if a != app_id]
    remaining = list(target['apps'])
    flds = [f for f in flds if f['apps']]
    if app_id in pins:
        pins.remove(app_id)
    positions = [pins.index(a) for a in remaining if a in pins]
    pos = (max(positions) + 1) if positions else len(pins)
    pins.insert(pos, app_id)
    return pins, flds


def rename_folder(folders, folder_id, new_name):
    """Rename folder `folder_id` (ignores blank names)."""
    clean = (new_name or '').strip()[:48] if isinstance(new_name, str) else ''
    flds = sanitize_pinned_folders(folders)
    if not clean:
        return flds
    for f in flds:
        if f['id'] == folder_id:
            f['name'] = clean
            break
    return flds


def ungroup_folder(pinned_ids, folders, folder_id):
    """Dissolve folder `folder_id`, keeping all its member apps pinned in order."""
    pins = _clean_pins(pinned_ids)
    flds = [f for f in sanitize_pinned_folders(folders) if f['id'] != folder_id]
    return pins, flds


def reorder_tile(pinned_ids, folders, tiles, from_idx, to_idx):
    """Move tile at `from_idx` to `to_idx` (insertion index in `tiles`), returning updated `pinned_ids`."""
    pins = _clean_pins(pinned_ids)
    if not tiles or from_idx < 0 or from_idx >= len(tiles):
        return pins
    to_idx = max(0, min(to_idx, len(tiles)))
    if to_idx == from_idx or to_idx == from_idx + 1:
        return pins
    fby = {f['id']: f for f in sanitize_pinned_folders(folders)}
    blocks = [_block_ids_for_tile(t, fby) for t in tiles]
    moved = blocks.pop(from_idx)
    if to_idx > from_idx:
        to_idx -= 1
    blocks.insert(max(0, min(to_idx, len(blocks))), moved)
    visible_ids = []
    for blk in blocks:
        for aid in blk:
            if aid not in visible_ids:
                visible_ids.append(aid)
    extras = [i for i in pins if i not in visible_ids]
    return visible_ids + extras


def move_tile_to_front(pinned_ids, folders, tile_kind, tile_id):
    """Move an app or folder block to index 0 of `pinned_ids`."""
    pins = _clean_pins(pinned_ids)
    if tile_kind == 'folder':
        f = next((x for x in sanitize_pinned_folders(folders) if x['id'] == tile_id), None)
        block = list(f['apps']) if f else []
    else:
        block = [tile_id] if isinstance(tile_id, str) and tile_id else []
    if not block:
        return pins
    rest = [i for i in pins if i not in block]
    return block + rest


# ---------------------------------------------------------------- palette & drawing helpers
def _mix_hex(fg, bg, alpha):
    f, b = QColor(fg), QColor(bg)
    return QColor(
        round(f.red() * alpha + b.red() * (1.0 - alpha)),
        round(f.green() * alpha + b.green() * (1.0 - alpha)),
        round(f.blue() * alpha + b.blue() * (1.0 - alpha)),
    ).name()


def modern_palette(mode='dark', accent='#0078d7'):
    """Cohesive high-contrast palette for the Modern Grid Start Menu (dark or light)."""
    acc = accent or '#0078d7'
    if mode == 'light':
        return {
            'mode': 'light',
            'accent': acc,
            'bg': '#f3f3f3',
            'border': '#c6c6c6',
            'footer_bg': '#e8e8e8',
            'sep': '#d2d2d2',
            'text': '#141414',
            'dim': '#525252',
            'search_bg': '#ffffff',
            'search_border': '#c2c2c2',
            'search_focus': acc,
            'placeholder': '#666666',
            'tile_hover': '#e3e3e3',
            'tile_sel': _mix_hex(acc, '#ffffff', 0.16),
            'tile_sel_border': _mix_hex(acc, '#ffffff', 0.72),
            'folder_box_bg': '#e2e2e2',
            'folder_box_border': '#c4c4c4',
            'btn_bg': '#ffffff',
            'btn_hover': '#e6e6e6',
            'btn_border': '#c4c4c4',
            'overlay_scrim': QColor(0, 0, 0, 55),
            'overlay_bg': '#fafafa',
            'overlay_border': '#bdbdbd',
            'scroll_track': '#f3f3f3',
            'scroll_handle': '#c0c0c0',
            'scroll_hover': '#969696',
            'dragline': acc,
        }
    return {
        'mode': 'dark',
        'accent': acc,
        'bg': '#202020',
        'border': '#3e3e3e',
        'footer_bg': '#191919',
        'sep': '#323232',
        'text': '#ffffff',
        'dim': '#b8b8b8',
        'search_bg': '#2b2b2b',
        'search_border': '#484848',
        'search_focus': _mix_hex('#ffffff', acc, 0.18),
        'placeholder': '#a8a8a8',
        'tile_hover': '#2e2e2e',
        'tile_sel': _mix_hex(acc, '#202020', 0.28),
        'tile_sel_border': _mix_hex(acc, '#202020', 0.78),
        'folder_box_bg': '#2b2b2b',
        'folder_box_border': '#464646',
        'btn_bg': '#2c2c2c',
        'btn_hover': '#3a3a3a',
        'btn_border': '#484848',
        'overlay_scrim': QColor(0, 0, 0, 120),
        'overlay_bg': '#262626',
        'overlay_border': '#4e4e4e',
        'scroll_track': '#202020',
        'scroll_handle': '#4a4a4a',
        'scroll_hover': '#666666',
        'dragline': _mix_hex('#ffffff', acc, 0.25),
    }


def rounded_window_mask(w, h, radius):
    """Crisp X11-safe QRegion mask for rounded corners without requiring a compositor.
    Returns None when radius <= 0 (square corners)."""
    r = max(0, int(radius))
    if r <= 0 or w <= 0 or h <= 0:
        return None
    bm = QBitmap(w, h)
    bm.fill(Qt.GlobalColor.color0)
    p = QPainter(bm)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(Qt.GlobalColor.color1)
    p.drawRoundedRect(QRect(0, 0, w, h), r, r)
    p.end()
    return QRegion(bm)


def render_folder_preview(pixmaps, box_px, dpr=1.0, bg_hex='#2b2b2b', border_hex='#464646', radius=6):
    """Render a crisp 2x2 mini-icon preview pixmap at exact physical `qround(box_px * dpr)` px."""
    dpr = dpr or 1.0
    phys = max(16, qround(box_px * dpr))
    img = QImage(phys, phys, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    rad = max(0.0, radius * dpr)
    bw = max(1.0, dpr)
    rect = QRectF(bw / 2.0, bw / 2.0, phys - bw, phys - bw)
    p.setBrush(QColor(bg_hex))
    p.setPen(QPen(QColor(border_hex), bw))
    if rad > 0:
        p.drawRoundedRect(rect, rad, rad)
    else:
        p.drawRect(rect)

    pad = max(2, qround(box_px * 0.12 * dpr))
    gap = max(1, qround(box_px * 0.08 * dpr))
    cell = max(4, (phys - 2 * pad - gap) // 2)
    origin_x = (phys - (2 * cell + gap)) // 2
    origin_y = (phys - (2 * cell + gap)) // 2
    for idx, src in enumerate(pixmaps[:4]):
        if src is None or src.isNull():
            continue
        col = idx % 2
        row = idx // 2
        tx = origin_x + col * (cell + gap)
        ty = origin_y + row * (cell + gap)
        scaled = src.scaled(cell, cell, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        dx = tx + (cell - scaled.width()) // 2
        dy = ty + (cell - scaled.height()) // 2
        p.drawPixmap(dx, dy, scaled)
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


def _draw_glyph_icon(kind, size_px, dpr, color_hex):
    """Crisp vector fallback glyphs for footer shortcuts, power, search, and full-grid toggle."""
    dpr = dpr or 1.0
    phys = max(12, qround(size_px * dpr))
    img = QImage(phys, phys, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    fg = QColor(color_hex)
    sw = max(1.4, phys * 0.095)
    pen = QPen(fg, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == 'power':
        cx, cy = phys / 2.0, phys / 2.0 + phys * 0.03
        r = phys * 0.34
        p.drawArc(QRectF(cx - r, cy - r, 2 * r, 2 * r), 130 * 16, 280 * 16)
        p.drawLine(QPointF(cx, phys * 0.14), QPointF(cx, cy - r * 0.15))
    elif kind == 'search':
        cx, cy = phys * 0.44, phys * 0.44
        r = phys * 0.26
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.drawLine(QPointF(cx + r * 0.72, cy + r * 0.72), QPointF(phys * 0.84, phys * 0.84))
    elif kind == 'pc':
        p.drawRect(QRectF(phys * 0.14, phys * 0.18, phys * 0.72, phys * 0.48))
        p.drawLine(QPointF(phys * 0.50, phys * 0.66), QPointF(phys * 0.50, phys * 0.82))
        p.drawLine(QPointF(phys * 0.30, phys * 0.82), QPointF(phys * 0.70, phys * 0.82))
    elif kind == 'downloads':
        p.drawLine(QPointF(phys * 0.50, phys * 0.16), QPointF(phys * 0.50, phys * 0.64))
        p.drawLine(QPointF(phys * 0.30, phys * 0.46), QPointF(phys * 0.50, phys * 0.66))
        p.drawLine(QPointF(phys * 0.70, phys * 0.46), QPointF(phys * 0.50, phys * 0.66))
        p.drawLine(QPointF(phys * 0.20, phys * 0.82), QPointF(phys * 0.80, phys * 0.82))
    elif kind == 'documents':
        p.drawLine(QPointF(phys * 0.24, phys * 0.16), QPointF(phys * 0.58, phys * 0.16))
        p.drawLine(QPointF(phys * 0.58, phys * 0.16), QPointF(phys * 0.76, phys * 0.34))
        p.drawLine(QPointF(phys * 0.76, phys * 0.34), QPointF(phys * 0.76, phys * 0.84))
        p.drawLine(QPointF(phys * 0.76, phys * 0.84), QPointF(phys * 0.24, phys * 0.84))
        p.drawLine(QPointF(phys * 0.24, phys * 0.84), QPointF(phys * 0.24, phys * 0.16))
        p.drawLine(QPointF(phys * 0.36, phys * 0.50), QPointF(phys * 0.64, phys * 0.50))
        p.drawLine(QPointF(phys * 0.36, phys * 0.66), QPointF(phys * 0.64, phys * 0.66))
    elif kind == 'settings':
        cx, cy = phys / 2.0, phys / 2.0
        p.drawEllipse(QPointF(cx, cy), phys * 0.16, phys * 0.16)
        p.drawEllipse(QPointF(cx, cy), phys * 0.34, phys * 0.34)
    elif kind == 'grid':
        # 2x2 sharp squares icon for Full-grid toggle
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg)
        m = max(2, int(phys * 0.18))
        g = max(2, int(phys * 0.12))
        s = max(2, (phys - 2 * m - g) // 2)
        for r in range(2):
            for c in range(2):
                p.drawRect(m + c * (s + g), m + r * (s + g), s, s)
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return QIcon(pm)


def user_avatar_pixmap(user, home_dir, size_px, dpr, accent_hex, dark):
    """Load the user's face avatar (~/.face or AccountsService) clipped to a crisp circle,
    or draw a clean circular initial badge."""
    dpr = dpr or 1.0
    phys = max(16, qround(size_px * dpr))
    src = QPixmap()
    for cand in (
        os.path.join(home_dir, '.face'),
        os.path.join(home_dir, '.face.icon'),
        os.path.join('/var/lib/AccountsService/icons', user or ''),
    ):
        if cand and os.path.isfile(cand):
            if src.load(cand) and not src.isNull():
                break
    img = QImage(phys, phys, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    clip = QPainterPath()
    clip.addEllipse(QRectF(0.5, 0.5, phys - 1.0, phys - 1.0))
    p.setClipPath(clip)
    if not src.isNull():
        scaled = src.scaled(phys, phys, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            Qt.TransformationMode.SmoothTransformation)
        dx = (phys - scaled.width()) // 2
        dy = (phys - scaled.height()) // 2
        p.drawPixmap(dx, dy, scaled)
    else:
        bg = QColor(accent_hex or '#0078d7')
        p.fillRect(0, 0, phys, phys, bg)
        initial = (user[:1] or 'U').upper()
        f = QFont()
        f.setPixelSize(max(10, int(phys * 0.48)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor('#ffffff'))
        p.drawText(QRect(0, 0, phys, phys), Qt.AlignmentFlag.AlignCenter, initial)
    p.setClipping(False)
    p.setPen(QPen(QColor('#555555' if dark else '#bbbbbb'), max(1.0, dpr * 0.75)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(0.5, 0.5, phys - 1.0, phys - 1.0))
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


def _elide_two_lines(fm, text, max_w):
    """Split text cleanly into at most 2 lines with ElideRight on the second line."""
    words = text.split()
    if not words:
        return ['']
    if fm.horizontalAdvance(text) <= max_w:
        return [text]
    line1 = ''
    idx = 0
    while idx < len(words):
        cand = (line1 + ' ' + words[idx]).strip()
        if fm.horizontalAdvance(cand) <= max_w:
            line1 = cand
            idx += 1
        else:
            break
    if not line1:
        # Single very long word: split cleanly by character width
        cut = 1
        while cut < len(text) and fm.horizontalAdvance(text[:cut + 1]) <= max_w:
            cut += 1
        line1 = text[:cut]
        rem = text[cut:].strip()
    else:
        rem = ' '.join(words[idx:])
    if not rem:
        return [line1]
    line2 = fm.elidedText(rem, Qt.TextElideMode.ElideRight, max_w)
    return [line1, line2]


# ---------------------------------------------------------------- Qt widgets
class ModernTile(QWidget):
    """One tile in the Modern Grid (either a pinned app or a 2x2 pinned folder)."""

    activated = pyqtSignal(object)          # emits self
    contextRequested = pyqtSignal(object, QPoint)

    def __init__(self, kind, data, icon_pixmap, label, palette, icon_px, label_px,
                 tile_radius=4, folder_id=None, parent=None):
        super().__init__(parent)
        self.kind = kind                    # 'app' | 'folder'
        self.data = data                    # app dict or folder dict
        self.icon_pixmap = icon_pixmap      # QPixmap (HiDPI)
        self.label = label
        self.pal = palette
        self.icon_px = icon_px
        self.label_px = label_px
        self.tile_radius = tile_radius
        self.folder_id = folder_id          # non-None when rendered inside FolderOverlay
        self.hovered = False
        self.selected = False
        self.drop_group_hover = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if kind == 'folder':
            cnt = len(data.get('apps') or [])
            self.setToolTip('%s (%d %s)' % (label, cnt, 'app' if cnt == 1 else 'apps'))
        else:
            self.setToolTip(label)

    def set_palette_data(self, pal, tile_radius):
        self.pal = pal
        self.tile_radius = tile_radius
        self.update()

    def enterEvent(self, ev):
        self.hovered = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self.hovered = False
        self.update()
        super().leaveEvent(ev)

    def contextMenuEvent(self, ev):
        self.contextRequested.emit(self, ev.globalPos())
        ev.accept()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        rad = float(self.tile_radius)

        if self.drop_group_hover:
            p.setBrush(QColor(self.pal['tile_sel']))
            p.setPen(QPen(QColor(self.pal['accent']), 2.0))
            p.drawRoundedRect(r, rad, rad) if rad > 0 else p.drawRect(r)
        elif self.selected:
            p.setBrush(QColor(self.pal['tile_sel']))
            p.setPen(QPen(QColor(self.pal['tile_sel_border']), 1.0))
            p.drawRoundedRect(r, rad, rad) if rad > 0 else p.drawRect(r)
        elif self.hovered:
            p.setBrush(QColor(self.pal['tile_hover']))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, rad, rad) if rad > 0 else p.drawRect(r)

        # Icon centered in upper area
        top_pad = max(6, (self.height() - self.icon_px - self.label_px * 2 - 10) // 2)
        ix = (self.width() - self.icon_px) // 2
        if self.icon_pixmap is not None and not self.icon_pixmap.isNull():
            p.drawPixmap(QRect(ix, top_pad, self.icon_px, self.icon_px), self.icon_pixmap)

        # Two-line elided centered label
        f = QFont(self.font())
        f.setPixelSize(self.label_px)
        p.setFont(f)
        p.setPen(QColor(self.pal['text']))
        fm = QFontMetrics(f)
        max_w = max(24, self.width() - 8)
        lines = _elide_two_lines(fm, self.label, max_w)
        ty = top_pad + self.icon_px + 5
        lh = fm.height()
        for idx, line in enumerate(lines[:2]):
            lr = QRect(4, ty + idx * lh, self.width() - 8, lh)
            p.drawText(lr, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, line)
        p.end()


class PinnedGridWidget(QWidget):
    """Pinned apps + folders grid supporting drag-to-reorder and drag-onto-tile folder grouping."""

    tileActivated = pyqtSignal(object)
    tileContext = pyqtSignal(object, QPoint)
    tileReordered = pyqtSignal(int, int)            # from_idx, to_idx
    tileGrouped = pyqtSignal(str, str, str)         # source_app_id, target_kind ('app'|'folder'), target_id

    def __init__(self, cols, tile_h, gap, parent=None):
        super().__init__(parent)
        self.cols = cols
        self.tile_h = tile_h
        self.gap = gap
        self.tiles = []
        self.selected_idx = -1
        self._press_tile = None
        self._press_idx = -1
        self._press_pos = None
        self._dragging = False
        self._drop_target_idx = -1
        self._drop_insert_idx = None

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(gap)
        self._grid.setVerticalSpacing(gap)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        self._insert_bar = QWidget(self)
        self._insert_bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._insert_bar.hide()

    def set_tiles(self, tiles, tile_w, dragline_hex):
        self._cancel_drag()
        for t in self.tiles:
            self._grid.removeWidget(t)
            t.removeEventFilter(self)
            t.deleteLater()
        self.tiles = list(tiles)
        self.selected_idx = -1
        self._insert_bar.setStyleSheet('background: %s; border-radius: 1px;' % dragline_hex)
        for idx, t in enumerate(self.tiles):
            t.setParent(self)
            t.setFixedSize(tile_w, self.tile_h)
            t.installEventFilter(self)
            t.contextRequested.connect(self.tileContext.emit)
            r, c = divmod(idx, self.cols)
            self._grid.addWidget(t, r, c)
            t.show()
        self.adjustSize()

    def set_selected(self, idx):
        if not self.tiles:
            self.selected_idx = -1
            return
        old = self.selected_idx
        self.selected_idx = idx if 0 <= idx < len(self.tiles) else -1
        for i in (old, self.selected_idx):
            if 0 <= i < len(self.tiles):
                self.tiles[i].selected = (i == self.selected_idx)
                self.tiles[i].update()

    def step(self, direction):
        """Keyboard arrow navigation across the grid ('left', 'right', 'up', 'down')."""
        n = len(self.tiles)
        if not n:
            return None
        cur = self.selected_idx
        if cur < 0:
            nxt = n - 1 if direction == 'up' else 0
        elif direction == 'right':
            nxt = min(n - 1, cur + 1)
        elif direction == 'left':
            nxt = max(0, cur - 1)
        elif direction == 'down':
            nxt = cur + self.cols if cur + self.cols < n else cur
        elif direction == 'up':
            nxt = cur - self.cols if cur - self.cols >= 0 else cur
        else:
            nxt = cur
        self.set_selected(nxt)
        return self.tiles[nxt]

    def current_tile(self):
        if 0 <= self.selected_idx < len(self.tiles):
            return self.tiles[self.selected_idx]
        return None

    def _clear_drop_visuals(self):
        self._insert_bar.hide()
        if 0 <= self._drop_target_idx < len(self.tiles):
            self.tiles[self._drop_target_idx].drop_group_hover = False
            self.tiles[self._drop_target_idx].update()
        self._drop_target_idx = -1
        self._drop_insert_idx = None

    def _cancel_drag(self):
        self._press_tile = None
        self._press_idx = -1
        self._press_pos = None
        self._dragging = False
        self._clear_drop_visuals()
        self.unsetCursor()

    def _evaluate_drop(self, local_pos):
        """Decide whether a drag at `local_pos` groups onto a tile or inserts between tiles."""
        self._clear_drop_visuals()
        src = self._press_tile
        if src is None:
            return
        for idx, tile in enumerate(self.tiles):
            geo = tile.geometry()
            if not geo.contains(local_pos):
                continue
            if idx == self._press_idx:
                return
            # Center 60% of a tile while dragging an app tile -> group into folder!
            margin_x = max(8, int(geo.width() * 0.20))
            if src.kind == 'app' and (geo.left() + margin_x <= local_pos.x() <= geo.right() - margin_x):
                self._drop_target_idx = idx
                tile.drop_group_hover = True
                tile.update()
                return
            # Edge of tile -> reorder insertion bar
            before = local_pos.x() < geo.center().x()
            self._drop_insert_idx = idx if before else idx + 1
            bx = geo.left() - max(1, self.gap // 2) if before else geo.right() + max(1, self.gap // 2)
            self._insert_bar.setGeometry(max(0, bx - 1), geo.top() + 6, 3, max(16, geo.height() - 12))
            self._insert_bar.show()
            self._insert_bar.raise_()
            return
        # Past the last tile on the same/lower row -> append to end
        if self.tiles:
            last = self.tiles[-1].geometry()
            if local_pos.y() >= last.top():
                self._drop_insert_idx = len(self.tiles)
                bx = last.right() + max(1, self.gap // 2)
                self._insert_bar.setGeometry(min(self.width() - 3, bx), last.top() + 6, 3, max(16, last.height() - 12))
                self._insert_bar.show()
                self._insert_bar.raise_()

    def eventFilter(self, obj, ev):
        if not isinstance(obj, ModernTile) or obj not in self.tiles:
            return False
        t = ev.type()
        if t == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
            self._press_tile = obj
            self._press_idx = self.tiles.index(obj)
            self._press_pos = obj.mapTo(self, ev.position().toPoint())
            self._dragging = False
            self.set_selected(self._press_idx)
            return True
        if t == QEvent.Type.MouseMove and self._press_tile is obj and (ev.buttons() & Qt.MouseButton.LeftButton):
            pos = obj.mapTo(self, ev.position().toPoint())
            if not self._dragging and (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                self._dragging = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging:
                self._evaluate_drop(pos)
                return True
        if t == QEvent.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton and self._press_tile is obj:
            was_dragging = self._dragging
            src_idx = self._press_idx
            src_tile = self._press_tile
            pos = obj.mapTo(self, ev.position().toPoint())
            if was_dragging:
                self._evaluate_drop(pos)
                target_idx = self._drop_target_idx
                insert_idx = self._drop_insert_idx
                self._cancel_drag()
                if target_idx >= 0 and target_idx < len(self.tiles) and src_tile.kind == 'app':
                    tgt = self.tiles[target_idx]
                    tgt_id = tgt.data['id']
                    self.tileGrouped.emit(src_tile.data['id'], tgt.kind, tgt_id)
                elif insert_idx is not None:
                    self.tileReordered.emit(src_idx, insert_idx)
            else:
                self._cancel_drag()
                if obj.rect().contains(ev.position().toPoint()):
                    self.tileActivated.emit(obj)
            return True
        return False


class FolderOverlay(QWidget):
    """Inline folder popover over the Modern Grid body: rename, launch, remove, ungroup."""

    closed = pyqtSignal()
    renamed = pyqtSignal(str, str)           # folder_id, new_name
    ungrouped = pyqtSignal(str)              # folder_id
    appActivated = pyqtSignal(dict)          # app dict
    appContext = pyqtSignal(object, QPoint)  # ModernTile, global pos

    def __init__(self, body, parent=None):
        super().__init__(parent)
        self.body = body
        self.folder_id = None
        self.folder_data = None
        self.tiles = []
        self.selected_idx = -1
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.card = QFrame(self)
        self.card.setObjectName('modern_folder_card')
        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(16, 14, 16, 14)
        card_lay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.name_edit = QLineEdit(self.card)
        self.name_edit.setObjectName('modern_folder_name')
        self.name_edit.setPlaceholderText('Folder name')
        self.name_edit.editingFinished.connect(self._commit_rename)
        self.name_edit.installEventFilter(self)
        hdr.addWidget(self.name_edit, 1)

        self.ungroup_btn = QPushButton('Ungroup', self.card)
        self.ungroup_btn.setObjectName('modern_subtle_btn')
        self.ungroup_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ungroup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ungroup_btn.clicked.connect(self._do_ungroup)
        hdr.addWidget(self.ungroup_btn)

        self.close_btn = QPushButton('\u00d7', self.card)
        self.close_btn.setObjectName('modern_subtle_btn')
        self.close_btn.setFixedWidth(28)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip('Close folder')
        self.close_btn.clicked.connect(self.close_overlay)
        hdr.addWidget(self.close_btn)
        card_lay.addLayout(hdr)

        self.scroll = QScrollArea(self.card)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(6)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        card_lay.addWidget(self.scroll, 1)

        self.hide()

    def apply_style(self, pal, corner_radius, font):
        self.setFont(font)
        rad = min(10, corner_radius) if corner_radius > 0 else 0
        btn_rad = min(6, corner_radius) if corner_radius > 0 else 0
        self.card.setStyleSheet(
            f'QFrame#modern_folder_card {{ background: {pal["overlay_bg"]}; '
            f'border: 1px solid {pal["overlay_border"]}; border-radius: {rad}px; }}'
            f'QLineEdit#modern_folder_name {{ background: transparent; color: {pal["text"]}; '
            f'border: 1px solid transparent; border-radius: {btn_rad}px; padding: 3px 6px; font-weight: bold; }}'
            f'QLineEdit#modern_folder_name:hover {{ border-color: {pal["btn_border"]}; }}'
            f'QLineEdit#modern_folder_name:focus {{ background: {pal["search_bg"]}; '
            f'border-color: {pal["search_focus"]}; }}'
            f'QPushButton#modern_subtle_btn {{ background: {pal["btn_bg"]}; color: {pal["text"]}; '
            f'border: 1px solid {pal["btn_border"]}; border-radius: {btn_rad}px; padding: 3px 10px; }}'
            f'QPushButton#modern_subtle_btn:hover {{ background: {pal["btn_hover"]}; }}'
            f'QScrollArea, QWidget {{ background: transparent; }}'
        )
        nf = QFont(font)
        nf.setPixelSize(self.body.spec['header_px'])
        nf.setBold(True)
        self.name_edit.setFont(nf)
        for t in self.tiles:
            t.set_palette_data(pal, min(6, corner_radius))
        self.update()

    def open_folder(self, folder_data, focus_rename=False):
        self.folder_id = folder_data['id']
        self.folder_data = folder_data
        self.name_edit.blockSignals(True)
        self.name_edit.setText(folder_data['name'])
        self.name_edit.blockSignals(False)
        for t in self.tiles:
            t.removeEventFilter(self)
            t.hide()
            self.grid.removeWidget(t)
            t.deleteLater()
        self.tiles = []
        self.selected_idx = -1

        apps = folder_data.get('apps') or []
        cols = 4 if len(apps) > 6 else 3
        icon_px = self.body.spec['icon_px']
        tile_h = self.body.spec['tile_h']
        tile_w = max(84, icon_px + 48)
        pal = self.body.pal
        rad = min(6, self.body.corner_radius)
        for idx, a in enumerate(apps):
            pm = self.body.app_tile_pixmap(a, icon_px)
            tile = ModernTile('app', a, pm, a['name'], pal, icon_px, self.body.spec['label_px'],
                              tile_radius=rad, folder_id=self.folder_id, parent=self.grid_host)
            tile.setFont(self.font())
            tile.setFixedSize(tile_w, tile_h)
            tile.installEventFilter(self)
            tile.contextRequested.connect(self.appContext.emit)
            r, c = divmod(idx, cols)
            self.grid.addWidget(tile, r, c)
            self.tiles.append(tile)

        self._layout_card(cols, tile_w, tile_h, len(apps))
        self.show()
        self.raise_()
        if focus_rename:
            self.name_edit.setFocus()
            self.name_edit.selectAll()

    def _layout_card(self, cols, tile_w, tile_h, count):
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        rows = max(1, (count + cols - 1) // cols)
        want_w = cols * tile_w + max(0, cols - 1) * 6 + 38
        want_h = min(rows, 3) * tile_h + max(0, min(rows, 3) - 1) * 6 + 76
        cw = min(max(300, want_w), max(300, self.width() - 32))
        ch = min(max(180, want_h), max(180, self.height() - 24))
        self.card.setGeometry((self.width() - cw) // 2, (self.height() - ch) // 2, cw, ch)

    def _commit_rename(self):
        if not self.folder_id:
            return
        new_name = self.name_edit.text().strip()
        if new_name and self.folder_data and new_name != self.folder_data.get('name'):
            self.folder_data['name'] = new_name
            self.renamed.emit(self.folder_id, new_name)

    def _do_ungroup(self):
        fid = self.folder_id
        self.close_overlay()
        if fid:
            self.ungrouped.emit(fid)

    def close_overlay(self):
        if self.isHidden():
            return
        self._commit_rename()
        self.hide()
        self.folder_id = None
        self.closed.emit()

    def _select_index(self, idx):
        old = self.selected_idx
        self.selected_idx = idx if 0 <= idx < len(self.tiles) else -1
        for i in (old, self.selected_idx):
            if 0 <= i < len(self.tiles):
                self.tiles[i].selected = (i == self.selected_idx)
                self.tiles[i].update()

    def step(self, direction):
        n = len(self.tiles)
        if not n:
            return
        cols = 4 if n > 6 else 3
        cur = self.selected_idx
        if cur < 0:
            nxt = 0
        elif direction == 'right':
            nxt = min(n - 1, cur + 1)
        elif direction == 'left':
            nxt = max(0, cur - 1)
        elif direction == 'down':
            nxt = cur + cols if cur + cols < n else cur
        elif direction == 'up':
            nxt = cur - cols if cur - cols >= 0 else cur
        else:
            nxt = cur
        self._select_index(nxt)

    def activate_selected(self):
        if 0 <= self.selected_idx < len(self.tiles):
            self._commit_rename()
            self.appActivated.emit(self.tiles[self.selected_idx].data)
            return True
        if self.tiles:
            self._commit_rename()
            self.appActivated.emit(self.tiles[0].data)
            return True
        return False

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if not self.isHidden() and self.folder_data:
            apps = self.folder_data.get('apps') or []
            cols = 4 if len(apps) > 6 else 3
            tile_w = max(84, self.body.spec['icon_px'] + 48)
            self._layout_card(cols, tile_w, self.body.spec['tile_h'], len(apps))

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), self.body.pal['overlay_scrim'])
        p.end()

    def mousePressEvent(self, ev):
        if not self.card.geometry().contains(ev.position().toPoint()):
            self.close_overlay()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def eventFilter(self, obj, ev):
        if obj is self.name_edit and ev.type() == QEvent.Type.KeyPress:
            if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._commit_rename()
                if self.body.menu.isVisible():
                    self.body.menu.search.setFocus()
                return True
            if ev.key() == Qt.Key.Key_Escape:
                if self.folder_data:
                    self.name_edit.setText(self.folder_data['name'])
                if self.body.menu.isVisible():
                    self.body.menu.search.setFocus()
                return True
        if isinstance(obj, ModernTile) and obj in self.tiles:
            if ev.type() == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                self._commit_rename()
                self._select_index(self.tiles.index(obj))
                return True
            if ev.type() == QEvent.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton:
                if obj.rect().contains(ev.position().toPoint()):
                    self._commit_rename()
                    self.appActivated.emit(obj.data)
                    return True
        return super().eventFilter(obj, ev)


class RecentItemRow(QPushButton):
    """One local recent file or recently-used app entry in the Recent section."""

    contextRequested = pyqtSignal(object, QPoint)

    def __init__(self, kind, data, icon_pm, title, subtitle, pal, corner_radius, parent=None):
        super().__init__(parent)
        self.kind = kind              # 'file' | 'app'
        self.data = data              # file path str or app dict
        self.icon_pm = icon_pm
        self.title = title
        self.subtitle = subtitle
        self.pal = pal
        self.rad = min(6, corner_radius)
        self.hovered = False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(data if kind == 'file' else title)

    def enterEvent(self, ev):
        self.hovered = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self.hovered = False
        self.update()
        super().leaveEvent(ev)

    def contextMenuEvent(self, ev):
        self.contextRequested.emit(self, ev.globalPos())
        ev.accept()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        if self.hovered:
            p.setBrush(QColor(self.pal['tile_hover']))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, self.rad, self.rad) if self.rad > 0 else p.drawRect(r)
        ic_sz = min(24, self.height() - 14)
        iy = (self.height() - ic_sz) // 2
        if self.icon_pm is not None and not self.icon_pm.isNull():
            p.drawPixmap(QRect(8, iy, ic_sz, ic_sz), self.icon_pm)
        tx = 8 + ic_sz + 10
        tw = max(20, self.width() - tx - 8)
        f1 = QFont(self.font())
        f1.setPixelSize(max(11, self.font().pixelSize() - 1))
        fm1 = QFontMetrics(f1)
        f2 = QFont(self.font())
        f2.setPixelSize(max(10, self.font().pixelSize() - 2))
        fm2 = QFontMetrics(f2)
        total_h = fm1.height() + (fm2.height() if self.subtitle else 0)
        ty = (self.height() - total_h) // 2
        p.setFont(f1)
        p.setPen(QColor(self.pal['text']))
        p.drawText(QRect(tx, ty, tw, fm1.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm1.elidedText(self.title, Qt.TextElideMode.ElideRight, tw))
        if self.subtitle:
            p.setFont(f2)
            p.setPen(QColor(self.pal['dim']))
            p.drawText(QRect(tx, ty + fm1.height(), tw, fm2.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm2.elidedText(self.subtitle, Qt.TextElideMode.ElideRight, tw))
        p.end()


class FooterIconButton(QPushButton):
    """Square icon button in the Modern footer (My PC, Downloads, Documents, Settings, Power)."""

    def __init__(self, tip, parent=None):
        super().__init__(parent)
        self.setToolTip(tip)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)


# ---------------------------------------------------------------- Main Modern Grid Body
class ModernStartBody(QWidget):
    """Complete Modern Grid Start Menu body embedded inside `StartMenu` when `layout == 'modern'`."""

    def __init__(self, menu, preset_name, mode, accent, show_recent=True):
        super().__init__(menu)
        self.menu = menu
        self.preset_name = preset_name
        _, _, self.spec = modern_size(preset_name)
        self.corner_radius = read_corner_radius()
        self.pal = modern_palette(mode, accent)
        self.show_recent = bool(show_recent)
        self.resolved_tiles = []
        self._page = 'home'

        self.setFont(menu.font())
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Top + Middle main content
        content = QWidget(self)
        self.content_widget = content
        clay = QVBoxLayout(content)
        pad = self.spec['pad']
        clay.setContentsMargins(pad, pad - 4, pad, 10)
        clay.setSpacing(12)

        # ---- Top: Rounded search bar
        self.search_frame = QFrame(content)
        self.search_frame.setObjectName('modern_search_frame')
        self.search_frame.setFixedHeight(self.spec['search_h'])
        slay = QHBoxLayout(self.search_frame)
        slay.setContentsMargins(12, 0, 10, 0)
        slay.setSpacing(8)
        self.search_icon_lbl = QLabel(self.search_frame)
        self.search_icon_lbl.setFixedSize(16, 16)
        slay.addWidget(self.search_icon_lbl)
        menu.search.setParent(self.search_frame)
        menu.search.setPlaceholderText('Search apps, settings, and files\u2026')
        slay.addWidget(menu.search, 1)
        clay.addWidget(self.search_frame)

        # ---- Middle container (hosts QStackedWidget + FolderOverlay)
        self.middle_host = QWidget(content)
        mlay = QVBoxLayout(self.middle_host)
        mlay.setContentsMargins(0, 0, 0, 0)
        mlay.setSpacing(0)
        self.stack = QStackedWidget(self.middle_host)
        mlay.addWidget(self.stack, 1)

        # Page 0: Pinned + optional Recent
        self.home_page = QWidget()
        hlay = QVBoxLayout(self.home_page)
        hlay.setContentsMargins(0, 0, 0, 0)
        hlay.setSpacing(8)

        pinned_hdr = QHBoxLayout()
        pinned_hdr.setContentsMargins(2, 0, 2, 0)
        self.pinned_lbl = QLabel('Pinned', self.home_page)
        self.pinned_lbl.setObjectName('modern_section_hdr')
        pinned_hdr.addWidget(self.pinned_lbl)
        pinned_hdr.addStretch(1)

        self.fullgrid_btn = QPushButton(self.home_page)
        self.fullgrid_btn.setObjectName('modern_subtle_btn')
        self.fullgrid_btn.setFixedHeight(26)
        self.fullgrid_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fullgrid_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fullgrid_btn.clicked.connect(self.toggle_full_grid)
        pinned_hdr.addWidget(self.fullgrid_btn)

        self.all_apps_btn = QPushButton('All apps \u25b8', self.home_page)
        self.all_apps_btn.setObjectName('modern_subtle_btn')
        self.all_apps_btn.setFixedHeight(26)
        self.all_apps_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.all_apps_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.all_apps_btn.clicked.connect(lambda: menu.show_all())
        pinned_hdr.addWidget(self.all_apps_btn)
        hlay.addLayout(pinned_hdr)

        self.pinned_scroll = QScrollArea(self.home_page)
        self.pinned_scroll.setObjectName('modern_pinned_scroll')
        self.pinned_scroll.setWidgetResizable(True)
        self.pinned_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.pinned_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pinned_grid = PinnedGridWidget(self.spec['cols'], self.spec['tile_h'], self.spec['grid_gap'])
        self.pinned_grid.tileActivated.connect(self._on_tile_activated)
        self.pinned_grid.tileContext.connect(self._on_tile_context)
        self.pinned_grid.tileReordered.connect(self._on_tile_reordered)
        self.pinned_grid.tileGrouped.connect(self._on_tile_grouped)
        self.pinned_scroll.setWidget(self.pinned_grid)
        hlay.addWidget(self.pinned_scroll, 1)

        # Recent / Recommended section (hidden in Full-grid mode)
        self.recent_sep = QFrame(self.home_page)
        self.recent_sep.setObjectName('modern_sep')
        self.recent_sep.setFixedHeight(1)
        hlay.addWidget(self.recent_sep)

        self.recent_section = QWidget(self.home_page)
        rlay = QVBoxLayout(self.recent_section)
        rlay.setContentsMargins(0, 4, 0, 0)
        rlay.setSpacing(6)
        self.recent_lbl = QLabel('Recent', self.recent_section)
        self.recent_lbl.setObjectName('modern_section_hdr')
        rlay.addWidget(self.recent_lbl)

        self.recent_grid_host = QWidget(self.recent_section)
        self.recent_grid = QGridLayout(self.recent_grid_host)
        self.recent_grid.setContentsMargins(0, 0, 0, 0)
        self.recent_grid.setHorizontalSpacing(8)
        self.recent_grid.setVerticalSpacing(2)
        rlay.addWidget(self.recent_grid_host)
        self.recent_rows = []
        hlay.addWidget(self.recent_section, 0)

        self.stack.addWidget(self.home_page)

        # Page 1: All apps
        self.all_page = QWidget()
        alay = QVBoxLayout(self.all_page)
        alay.setContentsMargins(0, 0, 0, 0)
        alay.setSpacing(8)
        all_hdr = QHBoxLayout()
        all_hdr.setContentsMargins(2, 0, 2, 0)
        self.all_lbl = QLabel('All apps', self.all_page)
        self.all_lbl.setObjectName('modern_section_hdr')
        all_hdr.addWidget(self.all_lbl)
        all_hdr.addStretch(1)
        self.back_btn = QPushButton('\u25c2 Back', self.all_page)
        self.back_btn.setObjectName('modern_subtle_btn')
        self.back_btn.setFixedHeight(26)
        self.back_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(lambda: menu.show_home())
        all_hdr.addWidget(self.back_btn)
        alay.addLayout(all_hdr)

        all_tree = menu.trees['all']
        all_tree.setParent(self.all_page)
        all_tree.setRootIsDecorated(True)
        all_tree.setIndentation(20)
        all_tree.setUniformRowHeights(False)
        all_tree.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        all_tree.show()
        alay.addWidget(all_tree, 1)
        self.stack.addWidget(self.all_page)

        # Page 2: Search results
        self.search_page = QWidget()
        splay = QVBoxLayout(self.search_page)
        splay.setContentsMargins(0, 0, 0, 0)
        splay.setSpacing(8)
        srch_hdr = QHBoxLayout()
        srch_hdr.setContentsMargins(2, 0, 2, 0)
        self.search_lbl = QLabel('Search results', self.search_page)
        self.search_lbl.setObjectName('modern_section_hdr')
        srch_hdr.addWidget(self.search_lbl)
        srch_hdr.addStretch(1)
        self.search_back_btn = QPushButton('\u25c2 Back', self.search_page)
        self.search_back_btn.setObjectName('modern_subtle_btn')
        self.search_back_btn.setFixedHeight(26)
        self.search_back_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.search_back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_back_btn.clicked.connect(lambda: menu.search.clear())
        srch_hdr.addWidget(self.search_back_btn)
        splay.addLayout(srch_hdr)

        srch_tree = menu.trees['search']
        srch_tree.setParent(self.search_page)
        srch_tree.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        srch_tree.show()
        splay.addWidget(srch_tree, 1)
        self.stack.addWidget(self.search_page)

        # Inline folder overlay sits above the stacked middle view
        self.folder_overlay = FolderOverlay(self, self.middle_host)
        self.folder_overlay.renamed.connect(self._on_folder_renamed)
        self.folder_overlay.ungrouped.connect(self._on_folder_ungrouped)
        self.folder_overlay.appActivated.connect(lambda a: menu.start_app(a))
        self.folder_overlay.appContext.connect(self._on_tile_context)
        self.folder_overlay.closed.connect(lambda: menu.isVisible() and menu.search.setFocus())

        clay.addWidget(self.middle_host, 1)
        root.addWidget(content, 1)

        # ---- Footer bar
        self.footer_sep = QFrame(self)
        self.footer_sep.setObjectName('modern_sep')
        self.footer_sep.setFixedHeight(1)
        root.addWidget(self.footer_sep)

        self.footer = QFrame(self)
        self.footer.setObjectName('modern_footer')
        self.footer.setFixedHeight(self.spec['footer_h'])
        flay = QHBoxLayout(self.footer)
        flay.setContentsMargins(pad, 0, pad, 0)
        flay.setSpacing(6)

        # Left: user avatar + display name
        self.account_btn = QPushButton(self.footer)
        self.account_btn.setObjectName('modern_account_btn')
        self.account_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.account_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.account_btn.setFlat(True)
        self.account_btn.setToolTip('Open user folder (%s)' % menu.user)
        self.account_btn.clicked.connect(lambda: menu.open_dir(menu.home_dir()))
        self.account_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.account_btn.customContextMenuRequested.connect(self._account_context)
        alay_btn = QHBoxLayout(self.account_btn)
        alay_btn.setContentsMargins(6, 4, 10, 4)
        alay_btn.setSpacing(8)
        self.avatar_lbl = QLabel(self.account_btn)
        self.avatar_lbl.setFixedSize(28, 28)
        alay_btn.addWidget(self.avatar_lbl)
        self.user_lbl = QLabel(menu.user, self.account_btn)
        self.user_lbl.setObjectName('modern_user_lbl')
        alay_btn.addWidget(self.user_lbl)
        flay.addWidget(self.account_btn)

        flay.addStretch(1)

        # Middle-right: quick folder/settings icon shortcuts
        loc = QStandardPaths.StandardLocation
        self.btn_mypc = FooterIconButton('My PC', self.footer)
        self.btn_mypc.clicked.connect(menu.open_computer)
        self.btn_downloads = FooterIconButton('Downloads', self.footer)
        self.btn_downloads.clicked.connect(lambda: menu.open_std(loc.DownloadLocation))
        self.btn_documents = FooterIconButton('Documents', self.footer)
        self.btn_documents.clicked.connect(lambda: menu.open_std(loc.DocumentsLocation))
        self.btn_settings = FooterIconButton('Settings', self.footer)
        self.btn_settings.clicked.connect(lambda: menu.open_settings())

        self.power_btn = FooterIconButton('Power', self.footer)
        self.power_btn.clicked.connect(self.open_power_menu)

        self.footer_buttons = (
            (self.btn_mypc, 'pc'),
            (self.btn_downloads, 'downloads'),
            (self.btn_documents, 'documents'),
            (self.btn_settings, 'settings'),
            (self.power_btn, 'power'),
        )
        btn_sz = min(36, self.spec['footer_h'] - 10)
        for btn, _g in self.footer_buttons:
            btn.setObjectName('modern_footer_btn')
            btn.setFixedSize(btn_sz, btn_sz)
            btn.setIconSize(QSize(18, 18))
            flay.addWidget(btn)

        root.addWidget(self.footer)

        self._update_recent_visibility()
        self.apply_theme(mode, accent, self.corner_radius)

    # ------------------------------------------------------------ theme & chrome
    def _dpr(self):
        scr = self.menu.screen() or QApplication.primaryScreen()
        return (scr.devicePixelRatio() if scr else 1.0) or 1.0

    def app_tile_pixmap(self, app_dict, px):
        return self.menu.modern_icon_pixmap(app_dict.get('icon', ''), px)

    def _tile_width(self):
        pad = self.spec['pad']
        cols = self.spec['cols']
        gap = self.spec['grid_gap']
        avail = max(360, self.menu.width() - 2 * pad - 14)
        return max(74, (avail - (cols - 1) * gap) // cols)

    def apply_theme(self, mode, accent, corner_radius=None):
        if corner_radius is not None:
            self.corner_radius = max(0, min(12, int(corner_radius)))
        pal = self.pal = modern_palette(mode, accent)
        dark = (mode != 'light')
        dpr = self._dpr()
        cr = self.corner_radius
        search_r = max(6, min(self.spec['search_h'] // 2, cr + 6))
        btn_r = min(6, cr) if cr > 0 else 0
        focus_col = pal['search_focus'] if self.menu.search.text() else pal['search_border']

        hf = QFont(self.menu.font())
        hf.setPixelSize(self.spec['header_px'])
        hf.setBold(True)
        for lbl in (self.pinned_lbl, self.recent_lbl, self.all_lbl, self.search_lbl):
            lbl.setFont(hf)

        self.setStyleSheet(
            f'QLabel#modern_section_hdr {{ color: {pal["text"]}; background: transparent; }}'
            f'QLabel#modern_user_lbl {{ color: {pal["text"]}; background: transparent; }}'
            f'QFrame#modern_sep {{ background: {pal["sep"]}; border: none; }}'
            f'QFrame#modern_footer {{ background: {pal["footer_bg"]}; border: none; }}'
            f'QFrame#modern_search_frame {{ background: {pal["search_bg"]}; '
            f'border: 1px solid {focus_col}; border-radius: {search_r}px; }}'
            f'QPushButton#modern_subtle_btn {{ background: {pal["btn_bg"]}; color: {pal["text"]}; '
            f'border: 1px solid {pal["btn_border"]}; border-radius: {btn_r}px; padding: 2px 10px; }}'
            f'QPushButton#modern_subtle_btn:hover {{ background: {pal["btn_hover"]}; }}'
            f'QPushButton#modern_account_btn {{ background: transparent; border: none; border-radius: {btn_r}px; }}'
            f'QPushButton#modern_account_btn:hover {{ background: {pal["tile_hover"]}; }}'
            f'QPushButton#modern_footer_btn {{ background: transparent; border: none; border-radius: {btn_r}px; }}'
            f'QPushButton#modern_footer_btn:hover {{ background: {pal["tile_hover"]}; }}'
            f'QScrollArea#modern_pinned_scroll, QScrollArea#modern_pinned_scroll > QWidget > QWidget {{ '
            f'background: transparent; border: none; }}'
            f'QScrollBar:vertical {{ width: 8px; background: {pal["scroll_track"]}; border: none; margin: 0; }}'
            f'QScrollBar::handle:vertical {{ background: {pal["scroll_handle"]}; min-height: 24px; border-radius: 4px; }}'
            f'QScrollBar::handle:vertical:hover {{ background: {pal["scroll_hover"]}; }}'
            f'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}'
            f'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}'
        )

        # Search QLineEdit styling
        self.menu.search.setStyleSheet(
            f'QLineEdit {{ border: none; background: transparent; color: {pal["text"]}; '
            f'selection-background-color: {pal["accent"]}; padding: 0 2px; }}'
        )
        spal = self.menu.search.palette()
        spal.setColor(spal.ColorRole.PlaceholderText, QColor(pal['placeholder']))
        self.menu.search.setPalette(spal)

        # Search glyph & footer icons
        glyph_col = pal['text']
        self.search_icon_lbl.setPixmap(_draw_glyph_icon('search', 16, dpr, pal['dim']).pixmap(16, 16))
        self.avatar_lbl.setPixmap(user_avatar_pixmap(self.menu.user, self.menu.home_dir(), 28, dpr, pal['accent'], dark))
        self.fullgrid_btn.setIcon(_draw_glyph_icon('grid', 14, dpr, glyph_col))
        self.fullgrid_btn.setIconSize(QSize(14, 14))
        self._update_fullgrid_button()

        for btn, glyph_kind in self.footer_buttons:
            btn.setIcon(_draw_glyph_icon(glyph_kind, 18, dpr, glyph_col))

        # Tree styling for All apps & Search results
        tree_qss = self._modern_tree_qss()
        for k in ('all', 'search'):
            self.menu.trees[k].setStyleSheet(tree_qss)

        # Folder overlay
        self.folder_overlay.apply_style(pal, cr, self.menu.font())

        # Apply X11-safe rounded corner mask (or clear for Square)
        mask = rounded_window_mask(self.menu.width(), self.menu.height(), cr)
        if mask is not None:
            self.menu.setMask(mask)
        else:
            self.menu.clearMask()

        self.rebuild_home()
        self.update()

    def _modern_tree_qss(self):
        pal = self.pal
        rad = min(6, self.corner_radius)
        return (
            f'QTreeWidget {{ background: transparent; border: none; outline: 0; color: {pal["text"]}; }}'
            f'QTreeWidget::item {{ border: 1px solid transparent; border-radius: {rad}px; '
            f'color: {pal["text"]}; padding: 3px 6px; }}'
            f'QTreeWidget::item:hover {{ background: {pal["tile_hover"]}; }}'
            f'QTreeWidget::item:selected {{ background: {pal["tile_sel"]}; '
            f'border: 1px solid {pal["tile_sel_border"]}; color: {pal["text"]}; }}'
            f'QTreeWidget::branch {{ background: transparent; }}'
            f'QScrollBar:vertical {{ width: 8px; background: {pal["scroll_track"]}; border: none; margin: 0; }}'
            f'QScrollBar::handle:vertical {{ background: {pal["scroll_handle"]}; min-height: 24px; border-radius: 4px; }}'
            f'QScrollBar::handle:vertical:hover {{ background: {pal["scroll_hover"]}; }}'
            f'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}'
            f'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}'
        )

    def update_search_border(self):
        cr = self.corner_radius
        search_r = max(6, min(self.spec['search_h'] // 2, cr + 6))
        col = self.pal['search_focus'] if self.menu.search.text() else self.pal['search_border']
        self.search_frame.setStyleSheet(
            f'QFrame#modern_search_frame {{ background: {self.pal["search_bg"]}; '
            f'border: 1px solid {col}; border-radius: {search_r}px; }}'
        )

    def paint_window(self, win, p):
        """Paint the rounded/square Modern Grid outer surface and crisp 1px border."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing, self.corner_radius > 0)
        rect = QRectF(win.rect())
        cr = float(self.corner_radius)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.pal['bg']))
        if cr > 0:
            p.drawRoundedRect(rect, cr, cr)
        else:
            p.fillRect(win.rect(), QColor(self.pal['bg']))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(self.pal['border']), 1.0))
        border_r = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        if cr > 0:
            p.drawRoundedRect(border_r, cr, cr)
        else:
            p.drawRect(border_r)

    # ------------------------------------------------------------ Full-grid / Recent toggle
    def _update_fullgrid_button(self):
        if self.show_recent:
            self.fullgrid_btn.setText('Full grid')
            self.fullgrid_btn.setToolTip('Hide Recent row so Pinned fills 100% of the menu')
        else:
            self.fullgrid_btn.setText('Show recent')
            self.fullgrid_btn.setToolTip('Show local Recent items below Pinned')

    def _update_recent_visibility(self):
        self.recent_sep.setVisible(self.show_recent)
        self.recent_section.setVisible(self.show_recent)
        self._update_fullgrid_button()

    def set_show_recent(self, show):
        show = bool(show)
        if self.show_recent == show:
            return
        self.show_recent = show
        self._update_recent_visibility()
        if show:
            self._rebuild_recent()
        self.home_page.layout().activate()
        self.update()

    def toggle_full_grid(self):
        new_val = not self.show_recent
        self.menu.set_modern_show_recent(new_val, save=True)

    # ------------------------------------------------------------ pages & content
    def set_page(self, name):
        self._page = name
        if name != 'home':
            self.close_folder()
        idx = {'home': 0, 'all': 1, 'search': 2}.get(name, 0)
        self.stack.setCurrentIndex(idx)

    def close_folder(self):
        if not self.folder_overlay.isHidden():
            self.folder_overlay.close_overlay()

    def rebuild_home(self):
        """Rebuild the Pinned grid (with 2x2 folder previews) and local Recent row."""
        pins_ids = self.menu.conf.get('pinned') or []
        folders = self.menu.conf.get('pinned_folders') or []
        self.menu.refresh_pins_cache()
        tiles_data = resolve_modern_tiles(pins_ids, folders, self.menu.apps, self.menu.pins)
        self.resolved_tiles = tiles_data

        icon_px = self.spec['icon_px']
        label_px = self.spec['label_px']
        dpr = self._dpr()
        rad = min(6, self.corner_radius)
        tile_w = self._tile_width()
        widgets = []
        for kind, val in tiles_data:
            if kind == 'folder':
                sub_pms = [self.app_tile_pixmap(a, max(16, icon_px // 2)) for a in val['apps'][:4]]
                pm = render_folder_preview(
                    sub_pms, icon_px, dpr=dpr,
                    bg_hex=self.pal['folder_box_bg'],
                    border_hex=self.pal['folder_box_border'],
                    radius=max(0, min(8, self.corner_radius)) if self.corner_radius > 0 else 4,
                )
                w = ModernTile('folder', val, pm, val['name'], self.pal, icon_px, label_px, tile_radius=rad)
            else:
                pm = self.app_tile_pixmap(val, icon_px)
                w = ModernTile('app', val, pm, val['name'], self.pal, icon_px, label_px, tile_radius=rad)
            w.setFont(self.menu.font())
            widgets.append(w)
        self.pinned_grid.set_tiles(widgets, tile_w, self.pal['dragline'])

        # If a folder overlay is open, refresh it (or close it if the folder was deleted)
        if not self.folder_overlay.isHidden() and self.folder_overlay.folder_id:
            cur_f = next((v for k, v in tiles_data if k == 'folder' and v['id'] == self.folder_overlay.folder_id), None)
            if cur_f is not None:
                self.folder_overlay.open_folder(cur_f, focus_rename=False)
            else:
                self.folder_overlay.close_overlay()

        if self.show_recent:
            self._rebuild_recent()

    def _rebuild_recent(self):
        for w in self.recent_rows:
            self.recent_grid.removeWidget(w)
            w.deleteLater()
        self.recent_rows = []
        cols = self.spec['recent_cols']
        rows = self.spec['recent_rows']
        limit = cols * rows
        row_h = self.spec['recent_row_h']

        entries = []
        # 1. Local recent files via nfua_common.recent (zero web junk)
        for path in self.menu.local_recent_files(limit=limit):
            base = os.path.basename(path) or path
            parent = os.path.basename(os.path.dirname(path)) or os.path.dirname(path)
            pm = self.menu.modern_file_pixmap(path, 22)
            entries.append(('file', path, pm, base, parent))

        # 2. Fill remaining slots with locally most-used / recent apps
        if len(entries) < limit:
            for a in self.menu.local_recent_apps(limit=limit - len(entries)):
                pm = self.app_tile_pixmap(a, 22)
                sub = a.get('generic') or 'Recently used'
                entries.append(('app', a, pm, a['name'], sub))

        if not entries:
            empty = QLabel('No recent local items yet', self.recent_grid_host)
            empty.setStyleSheet('color: %s; padding: 6px 4px;' % self.pal['dim'])
            self.recent_grid.addWidget(empty, 0, 0, 1, cols)
            self.recent_rows.append(empty)
            return

        for idx, (kind, data, pm, title, subtitle) in enumerate(entries[:limit]):
            btn = RecentItemRow(kind, data, pm, title, subtitle, self.pal, self.corner_radius, self.recent_grid_host)
            btn.setFont(self.menu.font())
            btn.setFixedHeight(row_h)
            if kind == 'file':
                btn.clicked.connect(lambda _=False, p=data: self.menu.open_file(p))
            else:
                btn.clicked.connect(lambda _=False, a=data: self.menu.start_app(a))
            btn.contextRequested.connect(self._on_recent_context)
            r, c = divmod(idx, cols)
            self.recent_grid.addWidget(btn, r, c)
            self.recent_rows.append(btn)

    # ------------------------------------------------------------ interactions
    def _on_tile_activated(self, tile):
        if tile.kind == 'folder':
            self.folder_overlay.open_folder(tile.data, focus_rename=False)
        else:
            self.menu.start_app(tile.data)

    def _on_tile_reordered(self, from_idx, to_idx):
        self.menu.sync_conf(False)
        new_pins = reorder_tile(self.menu.conf.get('pinned') or [],
                                self.menu.conf.get('pinned_folders') or [],
                                self.resolved_tiles, from_idx, to_idx)
        if new_pins != self.menu.conf.get('pinned'):
            self.menu.conf['pinned'] = new_pins
            self.menu.save()
            QTimer.singleShot(0, self.rebuild_home)

    def _on_tile_grouped(self, source_app_id, target_kind, target_id):
        self.menu.sync_conf(False)
        pins = self.menu.conf.get('pinned') or []
        flds = self.menu.conf.get('pinned_folders') or []
        if target_kind == 'folder':
            new_pins, new_flds = add_to_folder(pins, flds, source_app_id, target_id)
            open_fid = target_id
        else:
            new_pins, new_flds, open_fid = group_into_folder(pins, flds, source_app_id, target_id, self.menu.apps)
        self.menu.conf['pinned'] = new_pins
        self.menu.conf['pinned_folders'] = new_flds
        self.menu.save()
        self.rebuild_home()
        # Open the newly grouped folder so the user can see/rename it immediately
        cur_f = next((v for k, v in self.resolved_tiles if k == 'folder' and v['id'] == open_fid), None)
        if cur_f is not None and target_kind == 'app':
            self.folder_overlay.open_folder(cur_f, focus_rename=True)

    def _on_folder_renamed(self, folder_id, new_name):
        self.menu.sync_conf(False)
        self.menu.conf['pinned_folders'] = rename_folder(self.menu.conf.get('pinned_folders') or [], folder_id, new_name)
        self.menu.save()
        QTimer.singleShot(0, self.rebuild_home)

    def _on_folder_ungrouped(self, folder_id):
        self.menu.sync_conf(False)
        new_pins, new_flds = ungroup_folder(self.menu.conf.get('pinned') or [],
                                            self.menu.conf.get('pinned_folders') or [], folder_id)
        self.menu.conf['pinned'] = new_pins
        self.menu.conf['pinned_folders'] = new_flds
        self.menu.save()
        QTimer.singleShot(0, self.rebuild_home)

    def _group_single_app(self, app_dict):
        self.menu.sync_conf(False)
        new_pins, new_flds, fid = group_into_folder(
            self.menu.conf.get('pinned') or [],
            self.menu.conf.get('pinned_folders') or [],
            app_dict['id'], None, self.menu.apps,
        )
        self.menu.conf['pinned'] = new_pins
        self.menu.conf['pinned_folders'] = new_flds
        self.menu.save()
        self.rebuild_home()
        cur_f = next((v for k, v in self.resolved_tiles if k == 'folder' and v['id'] == fid), None)
        if cur_f is not None:
            self.folder_overlay.open_folder(cur_f, focus_rename=True)

    def _add_app_to_folder(self, app_id, folder_id):
        self.menu.sync_conf(False)
        new_pins, new_flds = add_to_folder(
            self.menu.conf.get('pinned') or [],
            self.menu.conf.get('pinned_folders') or [],
            app_id, folder_id,
        )
        self.menu.conf['pinned'] = new_pins
        self.menu.conf['pinned_folders'] = new_flds
        self.menu.save()
        QTimer.singleShot(0, self.rebuild_home)

    def _remove_app_from_folder(self, app_id, folder_id):
        self.menu.sync_conf(False)
        new_pins, new_flds = remove_from_folder(
            self.menu.conf.get('pinned') or [],
            self.menu.conf.get('pinned_folders') or [],
            app_id, folder_id,
        )
        self.menu.conf['pinned'] = new_pins
        self.menu.conf['pinned_folders'] = new_flds
        self.menu.save()
        QTimer.singleShot(0, self.rebuild_home)

    def _move_to_front(self, kind, tile_id):
        self.menu.sync_conf(False)
        self.menu.conf['pinned'] = move_tile_to_front(
            self.menu.conf.get('pinned') or [],
            self.menu.conf.get('pinned_folders') or [],
            kind, tile_id,
        )
        self.menu.save()
        QTimer.singleShot(0, self.rebuild_home)

    def _on_tile_context(self, tile, global_pos):
        if tile.kind == 'folder':
            m = self.menu.build_modern_folder_menu(tile.data)
        else:
            m = self.menu.build_modern_app_menu(tile.data, folder_id=tile.folder_id)
        m.aboutToHide.connect(m.deleteLater)
        m.popup(global_pos)

    def _on_recent_context(self, row, global_pos):
        if row.kind == 'file':
            m = self.menu.build_modern_file_menu(row.data)
        else:
            m = self.menu.build_modern_app_menu(row.data, folder_id=None)
        m.aboutToHide.connect(m.deleteLater)
        m.popup(global_pos)

    def _account_context(self, pos):
        m = self.menu.build_modern_account_menu()
        m.aboutToHide.connect(m.deleteLater)
        m.popup(self.account_btn.mapToGlobal(pos))

    def open_power_menu(self):
        m = self.menu.build_modern_power_menu()
        m.aboutToHide.connect(m.deleteLater)
        sh = m.sizeHint()
        gp = self.power_btn.mapToGlobal(QPoint(self.power_btn.width() - sh.width(), -sh.height() - 4))
        m.popup(gp)

    # ------------------------------------------------------------ keyboard routing
    def handle_key(self, ev):
        """Handle navigation keys from `StartMenu.eventFilter` when Modern Grid is active.
        Returns True if handled, False to pass through to `QLineEdit`."""
        k = ev.key()
        # Folder overlay active
        if not self.folder_overlay.isHidden():
            if self.folder_overlay.name_edit.hasFocus():
                return False
            if k == Qt.Key.Key_Escape:
                self.folder_overlay.close_overlay()
                return True
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
                dmap = {Qt.Key.Key_Left: 'left', Qt.Key.Key_Right: 'right',
                        Qt.Key.Key_Up: 'up', Qt.Key.Key_Down: 'down'}
                self.folder_overlay.step(dmap[k])
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.folder_overlay.activate_selected()
                return True
            return False

        # Escape clears search first; second Escape closes menu
        if k == Qt.Key.Key_Escape:
            if self.menu.search.text():
                self.menu.search.clear()
            else:
                self.menu.close()
            return True

        # Home (Pinned grid) navigation when search box is empty
        if self._page == 'home' and not self.menu.search.text():
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
                dmap = {Qt.Key.Key_Left: 'left', Qt.Key.Key_Right: 'right',
                        Qt.Key.Key_Up: 'up', Qt.Key.Key_Down: 'down'}
                tile = self.pinned_grid.step(dmap[k])
                if tile is not None:
                    self.pinned_scroll.ensureWidgetVisible(tile)
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                tile = self.pinned_grid.current_tile()
                if tile is not None:
                    self._on_tile_activated(tile)
                    return True
                return False

        # All apps view
        if self._page == 'all':
            if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.menu.step(k == Qt.Key.Key_Down)
                return True
            if k == Qt.Key.Key_Right:
                it = self.menu.trees['all'].currentItem()
                if it is not None and it.childCount() > 0:
                    it.setExpanded(True)
                    return True
            if k == Qt.Key.Key_Left:
                it = self.menu.trees['all'].currentItem()
                if it is not None:
                    if it.isExpanded():
                        it.setExpanded(False)
                        return True
                    if it.parent() is not None:
                        self.menu.trees['all'].setCurrentItem(it.parent())
                        return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                it = self.menu.trees['all'].currentItem()
                if it is not None:
                    data = it.data(0, Qt.ItemDataRole.UserRole)
                    if data and data[0] == 'folder':
                        it.setExpanded(not it.isExpanded())
                        return True
                    self.menu.activate(it)
                    return True
                return False

        # Search view
        if self._page == 'search':
            if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.menu.step(k == Qt.Key.Key_Down)
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.menu.activate()
                return True
        return False

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if not self.folder_overlay.isHidden():
            self.folder_overlay.setGeometry(self.middle_host.rect())
