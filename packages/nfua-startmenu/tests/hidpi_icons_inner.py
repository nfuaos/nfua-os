"""Runs inside nfua_hidden at 150% and 200% scale (tests/sandbox.sh; M-147):

Verify HiDPI app icons request physical size at dpr=1.0 and fall back to the smallest
available size >= phys smooth-downscaled to phys x phys with devicePixelRatio == dpr,
instead of Qt6 returning an upscaled or under-sized low-res bitmap.
"""
import importlib.util
import os
import sys

F = sys.argv[1]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
for k in [k for k in os.environ if k.startswith(('CLAUDE', 'ANTIGRAVITY_', 'AGY_'))]:
    del os.environ[k]
os.environ['NFUA_STARTMENU_DRYRUN'] = '1'
os.environ['QT_NO_XDG_DESKTOP_PORTAL'] = '1'
os.environ['XDG_CURRENT_DESKTOP'] = 'XFCE'

ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(info)), flush=True)


from PyQt6.QtCore import QSize  # noqa: E402
from PyQt6.QtGui import QColor, QIcon, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402

app = QApplication(['nfua-startmenu'])
scr = app.primaryScreen()
dpr = (scr.devicePixelRatio() if scr else 1.0) or 1.0

ICONS = os.path.join(HOME, '.local', 'share', 'icons')

# Threshold theme (like hicolor):
# - m147-app ships 16 (#cc0000), 24 (#ff6600), 32 (#cccc00), 48 (#00cc44), 256 (#0044ff).
# - m147-gap omits 32 so raw Qt6 pixmap(QSize(24, 24), 1.5) falls back to 24x24 @ 1.0 (#ff6600)
#   and pixmap(QSize(27, 27), 1.0) returns 24x24; _exact_pixmap must pick 48x48 (#00cc44).
# - m147-small ships only 16 and 24 (#00aacc).
thresh_sizes = ((16, '#cc0000'), (24, '#ff6600'), (32, '#cccc00'), (48, '#00cc44'), (256, '#0044ff'))
dirs = []
for sz, hx in thresh_sizes:
    d = os.path.join(ICONS, 'm147thresh', f'{sz}x{sz}', 'apps')
    os.makedirs(d, exist_ok=True)
    im = QImage(sz, sz, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(QColor(hx))
    im.save(os.path.join(d, 'm147-app.png'))
    if sz != 32:
        im.save(os.path.join(d, 'm147-gap.png'))
    if sz in (16, 24):
        im2 = QImage(sz, sz, QImage.Format.Format_ARGB32_Premultiplied)
        im2.fill(QColor('#00aacc' if sz == 24 else '#aa00aa'))
        im2.save(os.path.join(d, 'm147-small.png'))
    dirs.append(f'{sz}x{sz}/apps')
with open(os.path.join(ICONS, 'm147thresh', 'index.theme'), 'w', encoding='utf-8') as f:
    f.write('[Icon Theme]\nName=m147thresh\nDirectories=' + ','.join(dirs) + '\n' +
            ''.join(f'[{sz}x{sz}/apps]\nSize={sz}\nType=Threshold\nThreshold=2\n' for sz, _ in thresh_sizes))

QIcon.setThemeSearchPaths([ICONS] + QIcon.themeSearchPaths())
QIcon.setThemeName('m147thresh')

spec = importlib.util.spec_from_file_location('w7', F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
w7.BASE_ICON_THEME = 'm147thresh'
w7.set_look('dark')
w7.set_icon_theme()

pct = int(round(dpr * 100))
for side in (w7.ICON_LIST, w7.ICON_BIG):
    phys = w7.qround(side * dpr)
    want_col = '#cccc00' if phys <= 32 else '#00cc44'
    ic = w7.fast_icon('m147-app', side)
    pm = ic.pixmap(QSize(side, side), dpr)
    col = pm.toImage().pixelColor(phys // 2, phys // 2).name()
    check(f'M-147 ({pct}%): fast_icon(m147-app, {side}) backing pixmap is {phys}x{phys} @ {dpr} ({want_col})',
          pm.width() == phys and pm.height() == phys and abs(pm.devicePixelRatio() - dpr) < 1e-6 and col == want_col,
          (pm.width(), pm.height(), pm.devicePixelRatio(), col))

    ic_gap = w7.fast_icon('m147-gap', side)
    pm_gap = ic_gap.pixmap(QSize(side, side), dpr)
    col_g = pm_gap.toImage().pixelColor(phys // 2, phys // 2).name()
    check(f'M-147 ({pct}%): fast_icon(m147-gap, {side}) picks 48x48 (#00cc44) at {phys}x{phys} @ {dpr}',
          pm_gap.width() == phys and pm_gap.height() == phys
          and abs(pm_gap.devicePixelRatio() - dpr) < 1e-6 and col_g == '#00cc44',
          (pm_gap.width(), pm_gap.height(), pm_gap.devicePixelRatio(), col_g))

    ic_small = w7.fast_icon('m147-small', side)
    pm_small = ic_small.pixmap(QSize(side, side), dpr)
    col_s = pm_small.toImage().pixelColor(phys // 2, phys // 2).name()
    check(f'M-147 ({pct}%): fast_icon(m147-small, {side}) backing pixmap is {phys}x{phys} @ {dpr} (#00aacc)',
          pm_small.width() == phys and pm_small.height() == phys
          and abs(pm_small.devicePixelRatio() - dpr) < 1e-6 and col_s == '#00aacc',
          (pm_small.width(), pm_small.height(), pm_small.devicePixelRatio(), col_s))

phys_big = w7.qround(w7.ICON_BIG * dpr)
want_w = w7.qround((w7.ICON_BIG + 1) * dpr)
for nm in ('m147-app', 'm147-gap'):
    hic = w7.home_icon(nm)
    hpm = hic.pixmap(QSize(w7.ICON_BIG + 1, w7.ICON_BIG), dpr)
    him = hpm.toImage()
    hcol = him.pixelColor(phys_big // 2, phys_big // 2).name()
    margin_alpha = him.pixelColor(want_w - 1, phys_big // 2).alpha()
    check(f'M-147 ({pct}%): home_icon({nm}) backing pixmap is {want_w}x{phys_big} @ {dpr}, sharp #00cc44, clean 1px margin',
          hpm.width() == want_w and hpm.height() == phys_big and abs(hpm.devicePixelRatio() - dpr) < 1e-6
          and hcol == '#00cc44' and margin_alpha == 0,
          (hpm.width(), hpm.height(), hpm.devicePixelRatio(), hcol, margin_alpha))

print(f'{ok} passed, {bad} failed')
qt_exit(1 if bad else 0)
