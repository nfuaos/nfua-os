"""Runs inside nfua_hidden on 1920x1200 @ 150% (tests/sandbox.sh; M-121):

1. Control Panel flyout matches Start Menu dark (#232323) and light (#ffffff) surfaces;
2. Flyout icons load at exact physical round(16 * dpr) = 24x24 at 1.5x;
3. Low-contrast dark-blue outline icons (#0078d7, #61a0eb) are boosted for >= 4.5 contrast on #232323;
4. Notification Area Icons resolves nfua-tray when shipped and uses a crisp drawn fallback if missing;
5. Flyout height clamps to <= 85% of work-area height (2 tidy columns, or scroll on tiny work areas)
   across 1920x1200@150%, 1080p@150%, and 1366x768@125%.
"""
import importlib.util
import json
import os
import sys
import time

F = sys.argv[1]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
for k in [k for k in os.environ if k.startswith(('CLAUDE', 'ANTIGRAVITY_', 'AGY_'))]:
    del os.environ[k]
W = os.environ.get('W', HOME)
GEO = os.path.join(W, 'geometry-m121.json')
os.environ['NFUA_STARTMENU_DRYRUN'] = '1'
os.environ['QT_NO_XDG_DESKTOP_PORTAL'] = '1'
os.environ['XDG_CURRENT_DESKTOP'] = 'XFCE'
os.environ['NFUA_TASKBAR_GEOMETRY_FILE'] = GEO

ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(info)), flush=True)


def write_geo(sw, sh, dpr, bar_px):
    work_h = sh - bar_px
    rect = [0, work_h, sw, bar_px]
    g = {
        'version': 1, 'pid': 1, 'scale': dpr, 'gtk_scale': int(dpr),
        'monitor': [0, 0, sw, sh], 'edge': 'bottom', 'look': 'classic', 'alignment': 'left',
        'rect': rect, 'shown_rect': rect, 'autohide': {'on': False, 'shown': True},
        'workarea': [0, 0, sw, work_h], 'parts': {'start': [0, work_h, round(52 * dpr), bar_px]},
    }
    with open(GEO + '.tmp', 'w') as f:
        json.dump(g, f)
    os.replace(GEO + '.tmp', GEO)


write_geo(1920, 1200, 1.5, 69)

from PyQt6.QtCore import QEvent, QPoint, QPointF, QSize, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QIcon, QImage, QMouseEvent, QPainter, QPen  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common.testing import mouse, qt_exit  # noqa: E402

app = QApplication(['nfua-startmenu'])

ICONS = os.path.join(HOME, '.local', 'share', 'icons')
for sz in (16, 24, 32, 48):
    d = os.path.join(ICONS, 'hicolor', f'{sz}x{sz}', 'apps')
    os.makedirs(d, exist_ok=True)
    for nm, hx in (('nfua-cleanup', '#0078d7'), ('nfua-studio', '#0078d7'),
                   ('nfua-restore', '#0078d7'), ('nfua-devices', '#61a0eb')):
        im = QImage(sz, sz, QImage.Format.Format_ARGB32_Premultiplied)
        im.fill(Qt.GlobalColor.transparent)
        p = QPainter(im)
        p.setPen(QPen(QColor(hx), max(1.5, sz / 12.0)))
        p.drawRect(3, 3, sz - 6, sz - 6)
        p.end()
        im.save(os.path.join(d, nm + '.png'))

QIcon.setThemeSearchPaths([ICONS])
QIcon.setThemeName('hicolor')

spec = importlib.util.spec_from_file_location('w7', F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
w7.BASE_ICON_THEME = 'hicolor'
w7.set_look('dark')
w7.set_icon_theme()

menu = w7.StartMenu()

entries = [
    {'id': 'nfua-devices.desktop', 'name': 'Devices and Printers', 'icon': 'nfua-devices', 'exec': 'true', 'terminal': False, 'path': ''},
    {'id': 'nfua-cleanup.desktop', 'name': 'Disk Cleanup', 'icon': 'nfua-cleanup', 'exec': 'true', 'terminal': False, 'path': ''},
    {'id': 'nfua-studio.desktop', 'name': 'NFUA Studio', 'icon': 'nfua-studio', 'exec': 'true', 'terminal': False, 'path': ''},
    {'id': 'nfua-restore.desktop', 'name': 'System Restore', 'icon': 'nfua-restore', 'exec': 'true', 'terminal': False, 'path': ''},
    {'id': 'nfua-tray.desktop', 'name': 'Notification Area Icons', 'icon': 'preferences-desktop-notification', 'exec': 'true', 'terminal': False, 'path': ''},
]
for i in range(27):
    entries.append({
        'id': f'cp-extra-{i:02d}.desktop', 'name': f'Control Applet {i:02d}',
        'icon': 'nfua-cleanup', 'exec': 'true', 'terminal': False, 'path': '',
    })

dpr = app.primaryScreen().devicePixelRatio()
check('screen DPR is 1.5x', abs(dpr - 1.5) < 1e-6, dpr)

flyout = w7.ControlPanelFlyout(menu, entries=entries)
flyout.popup(QPoint(410, 400))
for _ in range(10):
    app.processEvents(); time.sleep(0.01)

shot_dark = flyout.grab().toImage()
check('dark surface is #232323 (not #444444/#555555)', shot_dark.pixelColor(2, 2).name() == '#232323',
      shot_dark.pixelColor(2, 2).name())

want_px = w7.qround(w7.CP_ICON_PX * dpr)
row_sizes = []
for r in flyout._rows[:5]:
    pm = r.row_icon.pixmap(QSize(w7.CP_ICON_PX, w7.CP_ICON_PX), dpr)
    row_sizes.append((r.item['name'], pm.width(), pm.height(), pm.devicePixelRatio()))
check('flyout icons are exact physical round(16 * dpr) = 24x24 at 1.5x',
      all(w == want_px and h == want_px and abs(pd - dpr) < 1e-6 for _, w, h, pd in row_sizes), row_sizes)


def contrast_on_dark(pm):
    im = pm.toImage()
    bg = w7._srgb_lum(0x23, 0x23, 0x23)
    lums = [w7._srgb_lum(im.pixelColor(x, y).red(), im.pixelColor(x, y).green(), im.pixelColor(x, y).blue())
            for y in range(im.height()) for x in range(im.width()) if im.pixelColor(x, y).alpha() > 40]
    return ((max(lums) + 0.05) / (bg + 0.05)) if lums else 0.0


crs = {r.item['name']: round(contrast_on_dark(r.row_icon.pixmap(QSize(w7.CP_ICON_PX, w7.CP_ICON_PX), dpr)), 2)
       for r in flyout._rows[:4]}
check('dark surface contrast boosted >= 4.5 for Devices/Cleanup/Studio/Restore',
      all(v >= 4.5 for v in crs.values()), crs)

tray_pm = flyout._rows[4].row_icon.pixmap(QSize(w7.CP_ICON_PX, w7.CP_ICON_PX), dpr)
check('Notification Area Icons has crisp non-empty fallback when icon is missing',
      not tray_pm.isNull() and tray_pm.width() == want_px and contrast_on_dark(tray_pm) >= 4.5,
      (tray_pm.size(), contrast_on_dark(tray_pm)))

# Now ship a stand-in nfua-tray icon (M-42) and verify cp_flyout_icon prefers it over missing theme icon
for sz in (16, 24, 32):
    im = QImage(sz, sz, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(QColor('#00ff88'))
    im.save(os.path.join(ICONS, 'hicolor', f'{sz}x{sz}', 'apps', 'nfua-tray.png'))
w7._LOCAL_ICONS.clear()
w7._CP_ICONS.clear()
tray_ic = w7.cp_flyout_icon('preferences-desktop-notification', w7.CP_ICON_PX, True, app.primaryScreen())
tray_real_pm = tray_ic.pixmap(QSize(w7.CP_ICON_PX, w7.CP_ICON_PX), dpr)
mid_col = tray_real_pm.toImage().pixelColor(want_px // 2, want_px // 2)
check('Notification Area Icons resolves nfua-tray icon once shipped (M-42)',
      tray_real_pm.width() == want_px and mid_col.green() > 200, (tray_real_pm.size(), mid_col.name()))

# Check height clamp <= 85% across 1920x1200@150%, 1080p@150%, 1366x768@125%, and tiny work area
for label, sw, sh, fdpr, bar in (
    ('1920x1200@150%', 1920, 1200, 1.5, 69),
    ('1080p@150%', 1920, 1080, 1.5, 69),
    ('1366x768@125%', 1366, 768, 1.25, 60),
):
    write_geo(sw, sh, fdpr, bar)
    flyout.hide()
    flyout._built_key = None
    flyout.popup(QPoint(410, 400))
    app.processEvents()
    wh = w7.work_area_rect(app.primaryScreen()).height()
    limit = int(wh * 0.85)
    check(f'{label}: flyout height {flyout.height()} <= 85% ({limit}) and 2 columns',
          flyout.height() <= limit and flyout._cols == 2 and flyout.y() >= 0,
          (flyout.geometry(), wh, limit, flyout._cols))

write_geo(1366, 420, 1.5, 60)  # tiny work area -> 240 logical px -> 85% = 204 -> scrollbar enabled
flyout.hide()
flyout._built_key = None
flyout.popup(QPoint(410, 200))
app.processEvents()
wh_tiny = w7.work_area_rect(app.primaryScreen()).height()
check('tiny work area clamps height <= 85% and enables vertical scroll',
      flyout.height() <= int(wh_tiny * 0.85)
      and flyout._scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded,
      (flyout.height(), int(wh_tiny * 0.85)))

# Light mode surface
write_geo(1920, 1200, 1.5, 69)
menu.restyle(None, 'light')
flyout.restyle()
flyout.popup(QPoint(410, 400))
for _ in range(10):
    app.processEvents(); time.sleep(0.01)
shot_light = flyout.grab().toImage()
check('light surface is #ffffff', shot_light.pixelColor(2, 2).name() == '#ffffff',
      shot_light.pixelColor(2, 2).name())

# M-142: pointer sweep across rows (both columns), column gap, and outside bounds on X11 hidden display
menu.restyle(None, 'dark')
flyout.restyle()
flyout.popup(QPoint(410, 200))
for _ in range(10):
    app.processEvents(); time.sleep(0.01)

sweep_idxs = [0, 3, 7, flyout._rows_per_col, flyout._rows_per_col + 4, len(flyout._rows) - 1, 1]
sweep_ok = True
sweep_info = []
for idx in sweep_idxs:
    r = flyout._rows[idx]
    gp = r.mapToGlobal(r.rect().center())
    mouse.glide(round(gp.x() * dpr), round(gp.y() * dpr), steps=4, step=0.01)
    for _ in range(6):
        app.processEvents(); time.sleep(0.005)
    actives = [i for i, rw in enumerate(flyout._rows) if rw.active]
    if flyout.active_idx != idx or actives != [idx]:
        sweep_ok = False
        sweep_info.append((idx, flyout.active_idx, actives))
check('M-142: pointer sweep across flyout rows matches exact active row index', sweep_ok, sweep_info)

# Check column gap sets active_idx = -1
if flyout._cols == 2:
    gap_gp = flyout.mapToGlobal(QPoint(1 + flyout._pad + flyout._col_w + flyout._col_gap // 2, 20))
    mouse.move(round(gap_gp.x() * dpr), round(gap_gp.y() * dpr), settle=0.02)
    for _ in range(6):
        app.processEvents(); time.sleep(0.005)
    check('M-142: pointer in column gap clears active_idx to -1',
          flyout.active_idx == -1 and not any(rw.active for rw in flyout._rows),
          flyout.active_idx)

# Hover row 2, then move outside bounds -> active_idx == -1 and row 2 repaints to #232323 (no stale hover pixels)
r2 = flyout._rows[2]
gp2 = r2.mapToGlobal(r2.rect().center())
mouse.move(round(gp2.x() * dpr), round(gp2.y() * dpr), settle=0.02)
for _ in range(6):
    app.processEvents(); time.sleep(0.005)
gp_out = flyout.mapToGlobal(QPoint(-30, -30))
mouse.move(round(gp_out.x() * dpr), round(gp_out.y() * dpr), settle=0.02)
for _ in range(8):
    app.processEvents(); time.sleep(0.01)
r2_img = r2.grab().toImage()
bg_sample = r2_img.pixelColor(r2_img.width() - 3, r2_img.height() // 2).name()
check('M-142: pointer outside flyout clears active_idx (-1) and repaints inactive row to menu_bg #232323',
      flyout.active_idx == -1 and not any(rw.active for rw in flyout._rows) and bg_sample == '#232323',
      (flyout.active_idx, bg_sample))

# Direct mouseMoveEvent hit-test check via ControlPanelFlyout.mouseMoveEvent
r5 = flyout._rows[5]
gp5 = QPointF(r5.mapToGlobal(r5.rect().center()))
ev_in = QMouseEvent(QEvent.Type.MouseMove, QPointF(flyout.mapFromGlobal(gp5.toPoint())), gp5,
                    Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
flyout.mouseMoveEvent(ev_in)
in_ok = (flyout.active_idx == 5)
gp_far = QPointF(flyout.mapToGlobal(QPoint(flyout.width() + 40, flyout.height() + 40)))
ev_out = QMouseEvent(QEvent.Type.MouseMove, QPointF(flyout.mapFromGlobal(gp_far.toPoint())), gp_far,
                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
flyout.mouseMoveEvent(ev_out)
check('M-142: ControlPanelFlyout.mouseMoveEvent hit-tests _container.mapFromGlobal and resets outside',
      in_ok and flyout.active_idx == -1, (in_ok, flyout.active_idx))

flyout.hide()
flyout.deleteLater()
menu.deleteLater()
app.processEvents()
print(f'{ok} passed, {bad} failed')
qt_exit(1 if bad else 0)
