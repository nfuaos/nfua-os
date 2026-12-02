#!/usr/bin/env python3
"""Comprehensive regression test for R36: Modern Grid Start Menu Layout (`layout = classic | modern`).

Covers:
- CLI/config switching (`layout=classic|modern`, `modern_show_recent=on|off`, `pinned_folders`)
- `--keys`, `--get`, `--set`, `--status`, invalid value rejection
- Live resident daemon switching (classic <-> modern, size presets compact/normal/large, live Full-grid toggle)
- Full-grid mode expansion (`modern_show_recent=False` hides Recent and expands Pinned to 100%)
- Pinned app folder creation, 2x2 mini-icon preview rendering, rename, add/remove item, ungroup, reorder
- `All apps ▸` <-> `◂ Back` toggle with bottom-pinned `NFUA OS Links`
- Instant search focus, typing -> results (local + mock searchd), Enter launch, Esc clear -> second Esc close
- Keyboard arrow navigation across the Pinned Grid
- Right-click context menus on app tiles, folder tiles, folder members, and unpinned apps
- Footer bar: user avatar + name, My PC / Downloads / Documents / Settings tooltips, Power menu + safety gate
- Smart positioning math: left vs center taskbar alignment across all 4 edges + taskbar config fallback
- Corner radius (0 / 4 / 8 / 12) + Dark/Light live restyle

Runs inside nfua_hidden (tests/sandbox.sh):
    python3 tests/r36_modern_inner.py MENU.py
"""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

F = sys.argv[1]
HERE = os.path.dirname(os.path.realpath(F))
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
CONF = os.path.join(HOME, '.config', 'nfua', 'startmenu', 'config.json')
os.environ['NFUA_STARTMENU_DRYRUN'] = '1'
os.environ['NFUA_STARTMENU_SAVE'] = '1'
os.environ['QT_NO_XDG_DESKTOP_PORTAL'] = '1'
os.environ['XDG_CURRENT_DESKTOP'] = 'XFCE'

ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(info)), flush=True)


def run(*a, timeout=15, env=None):
    return subprocess.run([sys.executable, F, *a], capture_output=True, text=True, timeout=timeout, env=env)


def status():
    return json.loads(run('--status').stdout)


def wait_for(fn, secs=15):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


# Stand-in launchers in fake HOME so we have deterministic apps with distinct categories & icons
APPS_DIR = os.path.join(HOME, '.local', 'share', 'applications')
os.makedirs(APPS_DIR, exist_ok=True)
STANDIN_APPS = {
    'nfua-explorer.desktop': ('Explorer', 'true', 'system-file-manager', 'System;Utility;'),
    'nfua-settings.desktop': ('Settings', 'true', 'preferences-system', 'Settings;'),
    'nfua-calc.desktop': ('Calculator', 'true', 'accessories-calculator', 'Utility;'),
    'nfua-notepad.desktop': ('Notepad', 'true', 'accessories-text-editor', 'Utility;'),
    'test-game-a.desktop': ('Pixel Quest', 'true', 'applications-games', 'Game;'),
    'test-game-b.desktop': ('Arena Racer', 'true', 'applications-games', 'Game;'),
    'test-art.desktop': ('Canvas Studio', 'true', 'applications-graphics', 'Graphics;'),
}
for fn, (name, exe, icon, cats) in STANDIN_APPS.items():
    with open(os.path.join(APPS_DIR, fn), 'w', encoding='utf-8') as f:
        f.write(f'[Desktop Entry]\nType=Application\nName={name}\nExec={exe}\nIcon={icon}\nCategories={cats}\n')

# Create a real local recent file in recently-used.xbel
RECENT_DOC = os.path.join(HOME, 'Documents', 'quarterly-notes.txt')
os.makedirs(os.path.dirname(RECENT_DOC), exist_ok=True)
with open(RECENT_DOC, 'w', encoding='utf-8') as f:
    f.write('local test document\n')
XBEL = os.path.join(HOME, '.local', 'share', 'recently-used.xbel')
os.makedirs(os.path.dirname(XBEL), exist_ok=True)
with open(XBEL, 'w', encoding='utf-8') as f:
    f.write(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<xbel version="1.0" xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks">\n'
        f'  <bookmark href="file://{RECENT_DOC}" added="2026-12-01T10:00:00Z" modified="2026-12-01T10:00:00Z" visited="2026-12-01T10:00:00Z">\n'
        '    <info><metadata owner="http://freedesktop.org"><mime:mime-type xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info" type="text/plain"/></metadata></info>\n'
        '  </bookmark>\n'
        '</xbel>\n'
    )

# ---------------------------------------------------------------- 1. CLI & --keys / --status while stopped
kj = json.loads(run('--keys', '--json').stdout)
check('--keys --json exposes layout (classic | modern, default classic)',
      (kj.get('layout') or {}).get('default') == 'classic'
      and (kj.get('layout') or {}).get('choices') == ['classic', 'modern'], kj.get('layout'))
check('--keys --json exposes modern_show_recent (bool, default True)',
      (kj.get('modern_show_recent') or {}).get('default') is True
      and (kj.get('modern_show_recent') or {}).get('kind') == 'bool', kj.get('modern_show_recent'))
check('--keys --json exposes pinned_folders (default [])',
      (kj.get('pinned_folders') or {}).get('default') == [], kj.get('pinned_folders'))

st0 = status()
check('--status while stopped reports layout=classic and modern_show_recent=True without creating config',
      st0.get('layout') == 'classic' and st0.get('modern_show_recent') is True
      and st0['settings']['layout'] == 'classic' and st0['settings']['modern_show_recent'] is True
      and not os.path.exists(CONF), st0)

for bad_args, why in (
    (('layout', 'grid'), 'bad layout'),
    (('modern_show_recent', 'maybe'), 'bad bool'),
    (('pinned_folders', 'notjson'), 'bad json'),
    (('pinned_folders', '[{"name":"","apps":["a.desktop"]}]'), 'empty folder name'),
    (('pinned_folders', '[{"name":"Games","apps":["/etc/passwd"]}]'), 'bad app id'),
):
    r = run('--set', *bad_args)
    check(f'bad --set refused ({why})', r.returncode == 1 and bool(r.stderr.strip()) and not os.path.exists(CONF),
          (r.returncode, r.stderr))

# ---------------------------------------------------------------- 2. Pure-Python positioning, folders, corner radius
sys.path.insert(0, HERE)
import modern_view  # noqa: E402

# Smart positioning: center vs left on bottom/top/left/right bars
geo_center_bottom = {
    'edge': 'bottom', 'monitor': [0, 0, 1920, 1080], 'workarea': [0, 0, 1920, 1032],
    'rect': [0, 1032, 1920, 48], 'parts': {'start': [760, 1032, 48, 48]}, 'alignment': 'center',
}
geo_left_bottom = dict(geo_center_bottom, alignment='left', parts={'start': [0, 1032, 48, 48]})
pos_c = modern_view.modern_menu_origin(geo_center_bottom, 620, 640, gap_px=8)
pos_l = modern_view.modern_menu_origin(geo_left_bottom, 620, 640, gap_px=8)
check('modern_menu_origin center alignment centers neatly above bottom taskbar',
      pos_c == ((1920 - 620) // 2, 1032 - 640 - 8), pos_c)
check('modern_menu_origin left alignment anchors cleanly above Start button',
      pos_l == (0, 1032 - 640 - 8), pos_l)

geo_top = {'edge': 'top', 'monitor': [0, 0, 1920, 1080], 'workarea': [0, 48, 1920, 1032],
           'rect': [0, 0, 1920, 48], 'parts': {'start': [0, 0, 48, 48]}, 'alignment': 'center'}
check('modern_menu_origin center on top taskbar positions centered below bar',
      modern_view.modern_menu_origin(geo_top, 620, 640, gap_px=8) == ((1920 - 620) // 2, 48 + 8))

geo_left_edge = {'edge': 'left', 'monitor': [0, 0, 1920, 1080], 'workarea': [48, 0, 1872, 1080],
                 'rect': [0, 0, 48, 1080], 'parts': {'start': [0, 0, 48, 48]}, 'alignment': 'center'}
check('modern_menu_origin center on left vertical bar centers vertically to the right',
      modern_view.modern_menu_origin(geo_left_edge, 620, 640, gap_px=8) == (48 + 8, (1080 - 640) // 2))

geo_right_edge = {'edge': 'right', 'monitor': [0, 0, 1920, 1080], 'workarea': [0, 0, 1872, 1080],
                  'rect': [1872, 0, 48, 1080], 'parts': {'start': [1872, 0, 48, 48]}, 'alignment': 'left'}
check('modern_menu_origin left on right vertical bar anchors to Start top',
      modern_view.modern_menu_origin(geo_right_edge, 620, 640, gap_px=8) == (1872 - 620 - 8, 0))

# Taskbar alignment config reader fallback (config.json & settings.json)
with tempfile.TemporaryDirectory(prefix='r36-tb-') as td:
    tb_cfg = os.path.join(td, 'config.json')
    with open(tb_cfg, 'w') as f:
        json.dump({'alignment': 'center'}, f)
    check('taskbar_alignment reads alignment=center from taskbar config file',
          modern_view.taskbar_alignment(None, config_path=tb_cfg) == 'center')
    with open(tb_cfg, 'w') as f:
        json.dump({'alignment': 'left'}, f)
    check('taskbar_alignment reads alignment=left from taskbar config file',
          modern_view.taskbar_alignment(None, config_path=tb_cfg) == 'left')
    with open(tb_cfg, 'w') as f:
        json.dump({'style': 'modern'}, f)
    check('taskbar_alignment infers center when taskbar style=modern without explicit alignment',
          modern_view.taskbar_alignment(None, config_path=tb_cfg) == 'center')

    # Corner radius reader (Square=0, Small=4, Medium=8, Large=12)
    fr_cfg = os.path.join(td, 'frames-settings.json')
    for want_r in (0, 4, 8, 12):
        with open(fr_cfg, 'w') as f:
            json.dump({'corner_radius': want_r}, f)
        got_r = modern_view.read_corner_radius({'NFUA_FRAMES_SETTINGS': fr_cfg})
        check(f'read_corner_radius reads {want_r} px cleanly', got_r == want_r, got_r)

# ---------------------------------------------------------------- 3. In-process Modern Grid UI tests
spec = importlib.util.spec_from_file_location('w7_r36', F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)

from PyQt6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent, QPixmap  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(['nfua-startmenu'])
w7.set_look('dark')
w7.set_icon_theme()
w7.LAYOUT = 'modern'

# Write initial modern pins so we have a rich grid
os.makedirs(os.path.dirname(CONF), exist_ok=True)
init_pins = ['nfua-explorer.desktop', 'nfua-settings.desktop', 'test-game-a.desktop',
             'test-game-b.desktop', 'nfua-calc.desktop', 'nfua-notepad.desktop']
with open(CONF, 'w', encoding='utf-8') as f:
    json.dump({'layout': 'modern', 'modern_show_recent': True, 'pinned': init_pins, 'pinned_folders': []}, f)
w7.CFG.reload()

# Capture launched commands cleanly without spawning processes
launched = []
orig_run = w7.run
w7.run = lambda cmd, cwd=None: launched.append(list(cmd))

menu = w7.StartMenu()
try:
    check('Modern StartMenu constructs ModernStartBody', menu.modern is not None)
    check('Modern normal preset dimensions are 620x640',
          (menu.width(), menu.height()) == (620, 640), (menu.width(), menu.height()))

    # Show menu and verify 0 ms search focus
    menu.popup()
    app.processEvents()
    check('search bar gets instant focus on open', menu.search.hasFocus())
    check('Pinned grid renders all 6 pinned apps',
          len(menu.modern.pinned_grid.tiles) == 6
          and all(t.kind == 'app' for t in menu.modern.pinned_grid.tiles),
          len(menu.modern.pinned_grid.tiles))

    # Full-grid mode expansion (`modern_show_recent=True` -> `False`)
    app.processEvents()
    h_with_recent = menu.modern.pinned_scroll.height()
    check('Recent section visible when modern_show_recent=True and shows local recent file',
          menu.modern.recent_section.isVisible() and menu.modern.recent_sep.isVisible()
          and any(getattr(r, 'kind', '') == 'file' and 'quarterly-notes.txt' in getattr(r, 'title', '')
                  for r in menu.modern.recent_rows),
          [(getattr(r, 'kind', ''), getattr(r, 'title', '')) for r in menu.modern.recent_rows])

    menu.set_modern_show_recent(False, save=True)
    app.processEvents()
    h_full_grid = menu.modern.pinned_scroll.height()
    check('Full-grid mode (modern_show_recent=False) hides Recent and expands Pinned scroll area',
          (not menu.modern.recent_section.isVisible()) and (not menu.modern.recent_sep.isVisible())
          and h_full_grid > h_with_recent + 80,
          (h_with_recent, h_full_grid))

    # Toggle back via button
    menu.modern.fullgrid_btn.click()
    app.processEvents()
    check('Full-grid header button toggles modern_show_recent back to True',
          menu.modern_show_recent is True and menu.modern.recent_section.isVisible())

    # Pinned App Folders: group two Game tiles -> 2x2 preview -> rename -> add -> remove -> ungroup
    menu.modern._on_tile_grouped('test-game-b.desktop', 'app', 'test-game-a.desktop')
    app.processEvents()
    flds = menu.conf.get('pinned_folders') or []
    check('grouping two game tiles creates named "Games" folder and keeps flat pinned backward compatible',
          len(flds) == 1 and flds[0]['name'] == 'Games'
          and flds[0]['apps'] == ['test-game-a.desktop', 'test-game-b.desktop']
          and 'test-game-a.desktop' in menu.conf['pinned'] and 'test-game-b.desktop' in menu.conf['pinned'],
          (flds, menu.conf['pinned']))
    check('grouping opened FolderOverlay immediately for viewing/renaming',
          menu.modern.folder_overlay.isVisible() and len(menu.modern.folder_overlay.tiles) == 2)

    # Check 2x2 mini-icon preview pixmap rendered on folder tile
    folder_tile = next((t for t in menu.modern.pinned_grid.tiles if t.kind == 'folder'), None)
    check('folder tile rendered on Pinned grid with crisp 2x2 preview pixmap',
          folder_tile is not None and folder_tile.icon_pixmap is not None and not folder_tile.icon_pixmap.isNull()
          and folder_tile.icon_pixmap.width() >= 36,
          folder_tile.icon_pixmap.size() if folder_tile and folder_tile.icon_pixmap else None)

    # Verify 2x2 preview renders distinct pixels across quadrants using render_folder_preview
    red_pm = QPixmap(24, 24); red_pm.fill(Qt.GlobalColor.red)
    blue_pm = QPixmap(24, 24); blue_pm.fill(Qt.GlobalColor.blue)
    green_pm = QPixmap(24, 24); green_pm.fill(Qt.GlobalColor.green)
    yellow_pm = QPixmap(24, 24); yellow_pm.fill(Qt.GlobalColor.yellow)
    prev_img = modern_view.render_folder_preview([red_pm, blue_pm, green_pm, yellow_pm], 40, dpr=1.0).toImage()
    q_cols = {
        prev_img.pixelColor(11, 11).name(),
        prev_img.pixelColor(29, 11).name(),
        prev_img.pixelColor(11, 29).name(),
        prev_img.pixelColor(29, 29).name(),
    }
    check('2x2 folder preview draws all 4 mini-icons in distinct quadrants', len(q_cols) == 4, q_cols)

    # Rename folder in overlay
    fid = flds[0]['id']
    menu.modern.folder_overlay.name_edit.setText('Action Games')
    menu.modern.folder_overlay._commit_rename()
    app.processEvents()
    check('folder rename updates pinned_folders and persists to config.json',
          menu.conf['pinned_folders'][0]['name'] == 'Action Games'
          and json.load(open(CONF))['pinned_folders'][0]['name'] == 'Action Games',
          menu.conf['pinned_folders'])

    # Add a 3rd app to folder, then remove one app from folder
    menu.modern._add_app_to_folder('nfua-calc.desktop', fid)
    app.processEvents()
    check('add_to_folder adds app into folder (3 items)',
          len(menu.conf['pinned_folders'][0]['apps']) == 3, menu.conf['pinned_folders'])
    menu.modern._remove_app_from_folder('nfua-calc.desktop', fid)
    app.processEvents()
    check('remove_from_folder moves app back out to top-level Pinned without unpinning',
          len(menu.conf['pinned_folders'][0]['apps']) == 2
          and 'nfua-calc.desktop' in menu.conf['pinned'],
          (menu.conf['pinned_folders'], menu.conf['pinned']))

    # Drag-to-reorder tile & move-to-front
    before_first = menu.modern.resolved_tiles[0][1]['id']
    menu.modern._move_to_front('folder', fid)
    app.processEvents()
    check('move_to_front moves folder tile to index 0',
          menu.modern.resolved_tiles[0][0] == 'folder' and menu.modern.resolved_tiles[0][1]['id'] == fid,
          menu.modern.resolved_tiles[0])

    # Close overlay with Esc key, then test Ungroup
    menu.modern.folder_overlay.close_overlay()
    app.processEvents()
    check('folder overlay closes cleanly', not menu.modern.folder_overlay.isVisible())

    menu.modern._on_folder_ungrouped(fid)
    app.processEvents()
    check('ungroup_folder dissolves folder while preserving all pinned apps',
          menu.conf.get('pinned_folders') == [] and len(menu.modern.pinned_grid.tiles) == 6,
          (menu.conf.get('pinned_folders'), len(menu.modern.pinned_grid.tiles)))

    # Keyboard arrow navigation across the Pinned Grid
    ev_r = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    menu.eventFilter(menu.search, ev_r)
    check('Right arrow selects tile 0 in Pinned Grid', menu.modern.pinned_grid.selected_idx == 0)
    menu.eventFilter(menu.search, ev_r)
    check('second Right arrow advances to tile 1 in Pinned Grid', menu.modern.pinned_grid.selected_idx == 1)
    ev_l = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
    menu.eventFilter(menu.search, ev_l)
    check('Left arrow returns to tile 0 in Pinned Grid', menu.modern.pinned_grid.selected_idx == 0)

    # All apps -> Back toggle + NFUA OS Links pinned at bottom
    menu.modern.all_apps_btn.click()
    app.processEvents()
    all_tree = menu.trees['all']
    top_names = [all_tree.topLevelItem(i).text(0) for i in range(all_tree.topLevelItemCount())]
    check('All apps button switches to All apps view with bottom-pinned NFUA OS Links',
          menu.mode == 'all' and menu.modern.stack.currentIndex() == 1
          and bool(top_names) and top_names[-1] == 'NFUA OS Links', top_names[-3:])
    # Clicking a category expands it in-place
    last_cat = all_tree.topLevelItem(all_tree.topLevelItemCount() - 1)
    menu.activate(last_cat)
    check('clicking a category in Modern All apps expands it in-place', last_cat.isExpanded())
    menu.modern.back_btn.click()
    app.processEvents()
    check('Back button returns cleanly to Pinned view',
          menu.mode == 'home' and menu.modern.stack.currentIndex() == 0)

    # Instant search typing + Enter launch + Esc clear + second Esc close (with mock searchd!)
    sock_path = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', f'r36-searchd-{os.getpid()}.sock')
    if os.path.exists(sock_path):
        os.remove(sock_path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(4)
    srv_stop = threading.Event()

    def _serve_searchd():
        srv.settimeout(0.2)
        while not srv_stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                buf = b''
                conn.settimeout(1.0)
                while not srv_stop.is_set():
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                    while b'\n' in buf:
                        line, buf = buf.split(b'\n', 1)
                        req = json.loads(line.decode('utf-8'))
                        if req.get('op') == 'search':
                            resp = {
                                'id': req['id'], 'q': req['q'], 'ok': True,
                                'items': [
                                    {'type': 'app', 'name': 'Canvas Studio', 'key': 'app:test-art',
                                     'desktop': os.path.join(APPS_DIR, 'test-art.desktop')},
                                    {'type': 'file', 'name': 'quarterly-notes.txt', 'key': 'file:q',
                                     'path': RECENT_DOC},
                                ],
                            }
                            conn.sendall(json.dumps(resp).encode('utf-8') + b'\n')
            except Exception:
                pass
            finally:
                conn.close()

    t_srv = threading.Thread(target=_serve_searchd, daemon=True)
    t_srv.start()
    os.environ['NFUA_SEARCH_SOCKET'] = sock_path
    menu.slink.down_until = 0.0
    if menu.slink.sock is not None:
        menu.slink.sock.abort()
    menu.search.setText('Canvas')
    wait_for(lambda: (app.processEvents(), menu.mode == 'search' and menu.trees['search'].topLevelItemCount() >= 2)[1], 3)
    check('typing in Modern search box fetches searchd results and switches to search view',
          menu.mode == 'search' and menu.modern.stack.currentIndex() == 2
          and menu.trees['search'].topLevelItemCount() >= 2,
          (menu.mode, menu.trees['search'].topLevelItemCount()))

    # First Esc clears search and returns to Pinned; menu stays open
    ev_esc = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    menu.eventFilter(menu.search, ev_esc)
    app.processEvents()
    check('first Esc clears search and returns to Pinned while keeping menu open',
          menu.search.text() == '' and menu.mode == 'home' and menu.isVisible(),
          (menu.search.text(), menu.mode, menu.isVisible()))

    # Type again and press Enter -> launches top hit and closes menu
    launched.clear()
    menu.search.setText('Canvas')
    wait_for(lambda: (app.processEvents(), menu.mode == 'search' and menu.trees['search'].topLevelItemCount() >= 1)[1], 3)
    ev_ret = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    menu.eventFilter(menu.search, ev_ret)
    app.processEvents()
    check('Enter launches top search hit and closes menu',
          bool(launched) and launched[-1] == ['true'] and not menu.isVisible(),
          (launched, menu.isVisible()))

    # Reopen and verify second Esc closes menu when search is empty
    menu.popup()
    app.processEvents()
    menu.eventFilter(menu.search, ev_esc)
    app.processEvents()
    check('second Esc (with empty search) closes menu', not menu.isVisible())
    srv_stop.set()
    srv.close()
    try:
        os.remove(sock_path)
    except OSError:
        pass
    os.environ.pop('NFUA_SEARCH_SOCKET', None)

    # Right-click context menus
    app_sample = menu.apps['nfua-explorer.desktop']
    m_pinned = menu.build_modern_app_menu(app_sample, folder_id=None)
    acts_pinned = [a.text() for a in m_pinned.actions() if not a.isSeparator()]
    check('pinned app tile right-click menu has Move to front, Unpin, Group into folder, Pin/Unpin taskbar, Open file location, Uninstall, App options',
          {'Open', 'Move to front', 'Unpin from Start', 'Group into folder', 'Open file location',
           'Uninstall', 'App options'} <= set(acts_pinned)
          and any('taskbar' in x.lower() for x in acts_pinned), acts_pinned)
    m_pinned.deleteLater()

    m_in_folder = menu.build_modern_app_menu(app_sample, folder_id='folder-1')
    acts_in_f = [a.text() for a in m_in_folder.actions() if not a.isSeparator()]
    check('app tile inside folder context menu includes Remove from folder',
          'Remove from folder' in acts_in_f, acts_in_f)
    m_in_folder.deleteLater()

    m_unpinned = menu.build_modern_app_menu(menu.apps['test-art.desktop'], folder_id=None)
    acts_unp = [a.text() for a in m_unpinned.actions() if not a.isSeparator()]
    check('unpinned app context menu includes Pin to Start, Open file location, Uninstall, App options',
          {'Pin to Start', 'Open file location', 'Uninstall', 'App options'} <= set(acts_unp), acts_unp)
    m_unpinned.deleteLater()

    m_fld = menu.build_modern_folder_menu({'id': 'folder-1', 'name': 'Games', 'apps': [app_sample]})
    acts_fld = [a.text() for a in m_fld.actions() if not a.isSeparator()]
    check('folder tile context menu has Open folder, Rename folder, Move to front, Ungroup folder',
          {'Open folder', 'Rename folder', 'Move to front', 'Ungroup folder'} <= set(acts_fld), acts_fld)
    m_fld.deleteLater()

    # Footer bar: avatar, user name, shortcut tooltips, Power menu
    check('footer shows user display name and non-null avatar pixmap',
          menu.modern.user_lbl.text() == menu.user
          and not menu.modern.avatar_lbl.pixmap().isNull())
    tips = [b.toolTip() for b, _ in menu.modern.footer_buttons]
    check('footer shortcut buttons have My PC, Downloads, Documents, Settings, Power tooltips',
          tips == ['My PC', 'Downloads', 'Documents', 'Settings', 'Power'], tips)
    m_pow = menu.build_modern_power_menu()
    pow_acts = [a.text() for a in m_pow.actions() if not a.isSeparator()]
    check('footer Power menu lists Switch user, Lock, Sign out, Sleep, Restart, Shut down',
          pow_acts == ['Switch user', 'Lock', 'Sign out', 'Sleep', 'Restart', 'Shut down'], pow_acts)
    m_pow.deleteLater()

    # Live restyle (light / dark) + corner radius mask
    menu.modern.apply_theme('light', '#0078d7', corner_radius=8)
    check('live restyle to light mode + 8px corner radius applies mask and light background',
          menu.modern.pal['mode'] == 'light' and menu.modern.pal['bg'] == '#f3f3f3'
          and menu.modern.corner_radius == 8 and not menu.mask().isEmpty())
    menu.modern.apply_theme('dark', '#e81123', corner_radius=0)
    check('live restyle to dark mode + accent + Square (0px) clears mask',
          menu.modern.pal['mode'] == 'dark' and menu.modern.pal['accent'] == '#e81123'
          and menu.modern.corner_radius == 0 and menu.mask().isEmpty())

    # ---- P1-1: Defensive validation for malformed pinned_folders & malformed taskbar config
    malformed_raw = [
        None, 'not-a-dict', 42,
        {'id': 123, 'name': 'BadApps', 'apps': 'not-a-list'},
        {'id': 'f-empty', 'name': '', 'apps': ['nfua-calc.desktop']},
        {'id': ['unhashable'], 'name': 'Recovered', 'apps': [{'bad': 1}, ['nested'], '/etc/passwd', 'nfua-calc.desktop', 'nfua-calc.desktop']},
        {'id': 'folder-1', 'name': 'DupOne', 'apps': ['nfua-notepad.desktop']},
        {'id': 'folder-1', 'name': 'DupTwo', 'apps': ['nfua-explorer.desktop']},
    ]
    san = modern_view.sanitize_pinned_folders(malformed_raw)
    check('sanitize_pinned_folders handles malformed/unhashable entries without raising and dedups cleanly',
          len(san) == 3 and san[0]['name'] == 'Recovered' and san[0]['apps'] == ['nfua-calc.desktop']
          and len({f['id'] for f in san}) == 3 and modern_view.sanitize_pinned_folders('bad') == [],
          san)
    # All mutators + resolve_modern_tiles tolerate malformed input without raising
    mut_ok = True
    try:
        modern_view.resolve_modern_tiles(init_pins, malformed_raw, menu.apps, menu.pins)
        modern_view.group_into_folder(init_pins, malformed_raw, 'test-game-a.desktop', 'test-game-b.desktop', menu.apps)
        modern_view.add_to_folder(init_pins, malformed_raw, 'test-game-a.desktop', 'folder-1')
        modern_view.remove_from_folder(init_pins, malformed_raw, 'nfua-notepad.desktop', 'folder-1')
        modern_view.rename_folder(malformed_raw, 'folder-1', 'Renamed')
        modern_view.ungroup_folder(init_pins, malformed_raw, 'folder-1')
        modern_view.reorder_tile(init_pins, malformed_raw, menu.modern.resolved_tiles, 0, 2)
        modern_view.move_tile_to_front(init_pins, malformed_raw, 'folder', 'folder-1')
    except Exception as e:
        mut_ok = False
        check('resolve_modern_tiles and all 7 folder mutators tolerate malformed pinned_folders', False, e)
    if mut_ok:
        check('resolve_modern_tiles and all 7 folder mutators tolerate malformed pinned_folders', True)

    # Malformed pinned_folders in config.json -> load_conf() sanitizes and build_modern_app_menu() does not crash
    with open(CONF, 'w', encoding='utf-8') as f:
        json.dump({'layout': 'modern', 'pinned': init_pins, 'pinned_folders': malformed_raw}, f)
    w7.CFG.reload()
    loaded_c = w7.load_conf()
    menu.conf['pinned_folders'] = malformed_raw
    m_mal = menu.build_modern_app_menu(app_sample, folder_id=None)
    m_mal.deleteLater()
    check('load_conf() sanitizes malformed pinned_folders and build_modern_app_menu() stays resilient',
          isinstance(loaded_c.get('pinned_folders'), list) and len(loaded_c['pinned_folders']) == 3,
          loaded_c.get('pinned_folders'))
    # Restore clean config
    menu.conf['pinned'] = list(init_pins)
    menu.conf['pinned_folders'] = []
    menu.save()
    menu.build_home()

    # Malformed taskbar config in taskbar_pinned()
    with tempfile.TemporaryDirectory(prefix='r36-badtb-') as badtb:
        bad_tb_cfg = os.path.join(badtb, 'config.json')
        prev_tb_env = os.environ.get('NFUA_TASKBAR_CONFIG')
        os.environ['NFUA_TASKBAR_CONFIG'] = bad_tb_cfg
        tb_ok = True
        for payload in ('[]', '{"tasks": null}', '{"tasks": "oops"}', '{"tasks": {"pinned": "notalist"}}'):
            with open(bad_tb_cfg, 'w', encoding='utf-8') as f:
                f.write(payload)
            try:
                res = w7.taskbar_pinned(app_sample)
                if not isinstance(res, bool):
                    tb_ok = False
            except Exception as e:
                tb_ok = False
                check(f'taskbar_pinned survives malformed taskbar config ({payload})', False, e)
                break
        if prev_tb_env is None:
            os.environ.pop('NFUA_TASKBAR_CONFIG', None)
        else:
            os.environ['NFUA_TASKBAR_CONFIG'] = prev_tb_env
        if tb_ok:
            check('taskbar_pinned survives malformed taskbar config shapes (list/null/str)', True)

    # ---- P1-2 & P1-3: FolderOverlay reset across hide/lock + MouseButtonPress + rename commit on tile click
    from PyQt6.QtCore import QPointF  # noqa: E402
    from PyQt6.QtGui import QMouseEvent  # noqa: E402

    menu.popup()
    app.processEvents()
    menu.modern._on_tile_grouped('test-game-b.desktop', 'app', 'test-game-a.desktop')
    app.processEvents()
    ov = menu.modern.folder_overlay
    check('FolderOverlay open before hide/reset check', not ov.isHidden() and ov.folder_id is not None)
    # Hide menu first, then call reset() -> FolderOverlay MUST close even while parent menu is hidden!
    menu.hide()
    app.processEvents()
    menu.reset()
    app.processEvents()
    check('FolderOverlay closes in reset() even when parent StartMenu is already hidden',
          ov.isHidden() and ov.folder_id is None, (ov.isHidden(), ov.folder_id))
    menu.popup()
    app.processEvents()
    check('FolderOverlay stays closed after reopening StartMenu', ov.isHidden())

    # Open folder again, hide menu, then on_session_lock() -> FolderOverlay closes
    fld_data = next(v for k, v in menu.modern.resolved_tiles if k == 'folder')
    ov.open_folder(fld_data, focus_rename=True)
    app.processEvents()
    menu.hide()
    app.processEvents()
    menu.on_session_lock('locked')
    app.processEvents()
    check('FolderOverlay closes in on_session_lock() even when parent StartMenu is hidden',
          ov.isHidden() and ov.folder_id is None, (ov.isHidden(), ov.folder_id))

    # P1-3: Pending inline rename committed on MouseButtonPress/Release of a tile inside FolderOverlay
    menu.popup()
    app.processEvents()
    fld_data = next(v for k, v in menu.modern.resolved_tiles if k == 'folder')
    ov.open_folder(fld_data, focus_rename=True)
    app.processEvents()
    ov.name_edit.setText('Renamed On Click')
    launched.clear()
    tile0 = ov.tiles[0]
    pt = QPointF(tile0.width() / 2.0, tile0.height() / 2.0)
    gp = QPointF(tile0.mapToGlobal(pt.toPoint()))
    ev_press = QMouseEvent(QEvent.Type.MouseButtonPress, pt, gp,
                           Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    ev_rel = QMouseEvent(QEvent.Type.MouseButtonRelease, pt, gp,
                         Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    handled_press = ov.eventFilter(tile0, ev_press)
    handled_rel = ov.eventFilter(tile0, ev_rel)
    app.processEvents()
    check('FolderOverlay.eventFilter intercepts MouseButtonPress and commits pending rename on tile click',
          handled_press is True and handled_rel is True and bool(launched)
          and menu.conf['pinned_folders'][0]['name'] == 'Renamed On Click',
          (handled_press, handled_rel, launched, menu.conf['pinned_folders']))
    menu.modern._on_folder_ungrouped(fld_data['id'])
    app.processEvents()

    # ---- P1-4: Modern layout with pinned left_theme=light/dark keeps shell-consistent contrast & icons
    orig_left_setting = w7.LEFT_SETTING
    orig_base_icon = w7.BASE_ICON_THEME
    orig_qicon_theme = w7.QIcon.themeName()
    try:
        # Shell dark + pinned left_theme=light
        w7.BASE_ICON_THEME = 'breeze-dark'
        w7.LEFT_SETTING = 'light'
        menu.restyle(None, 'dark')
        app.processEvents()
        check('Modern dark shell with pinned left_theme=light keeps breeze-dark icon theme',
              w7.QIcon.themeName() == 'breeze-dark', w7.QIcon.themeName())
        m_ctx_dark = menu.build_modern_app_menu(app_sample)
        check('Modern dark shell context menu uses shell dark R palette even with pinned left_theme=light',
              m_ctx_dark.left is False and w7.R['menu_bg'] in m_ctx_dark.styleSheet(),
              (m_ctx_dark.left, m_ctx_dark.styleSheet()[:120]))
        m_ctx_dark.deleteLater()
        # Check on_searchd header colour uses modern pal['dim'], not classic light L['header'] (#1e3287)
        menu.search.setText('Explorer')
        menu.on_searchd('Explorer', [{'type': 'app', 'name': 'Explorer', 'key': 'app:ex',
                                      'desktop': os.path.join(APPS_DIR, 'nfua-explorer.desktop')}])
        hdr_item = menu.trees['search'].topLevelItem(0)
        hdr_hex = hdr_item.foreground(0).color().name() if hdr_item is not None else ''
        check('Modern dark search section header uses modern pal["dim"], not classic L["header"]',
              hdr_hex == menu.modern.pal['dim'] and hdr_hex != '#1e3287',
              (hdr_hex, menu.modern.pal['dim']))
        menu.search.clear()

        # Shell light + pinned left_theme=dark
        w7.LEFT_SETTING = 'dark'
        menu.restyle(None, 'light')
        app.processEvents()
        check('Modern light shell with pinned left_theme=dark switches icon theme to light breeze',
              w7.QIcon.themeName() == 'breeze', w7.QIcon.themeName())
        m_ctx_light = menu.build_modern_app_menu(app_sample)
        check('Modern light shell context menu uses shell light R palette even with pinned left_theme=dark',
              m_ctx_light.left is False and w7.R['menu_bg'] in m_ctx_light.styleSheet(),
              (m_ctx_light.left, m_ctx_light.styleSheet()[:120]))
        m_ctx_light.deleteLater()
    finally:
        w7.LEFT_SETTING = orig_left_setting
        w7.BASE_ICON_THEME = orig_base_icon
        w7.QIcon.setThemeName(orig_qicon_theme)
        menu.restyle(None, 'dark')

    # ---- P1/Safety: power_do() automation gate refusal in Modern mode
    prev_cc = os.environ.get('CLAUDECODE')
    os.environ['CLAUDECODE'] = '1'
    try:
        launched.clear()
        refused_all = all(menu.power_do(k) is False for k in ('shutdown', 'restart', 'lock', 'logoff', 'sleep', 'switch'))
        check('power_do() refuses all power actions in Modern mode under CLAUDE* automation gate',
              refused_all and not launched, (refused_all, launched))
    finally:
        if prev_cc is None:
            os.environ.pop('CLAUDECODE', None)
        else:
            os.environ['CLAUDECODE'] = prev_cc

    # ---- P2 checks: drop_index_at returns None in Modern mode; place alignment fallback
    check('drop_index_at returns None in Modern mode (no Classic home-tree interference)',
          menu.drop_index_at(QPoint(10, 10)) is None)
finally:
    w7.run = orig_run
    menu.close()
    menu.deleteLater()
    app.processEvents()

# ---------------------------------------------------------------- 4. Resident daemon CLI switching tests
if os.path.exists(CONF):
    os.remove(CONF)
W = os.environ.get('W', HOME)
log = open(os.path.join(W, 'r36-modern.log'), 'w')
mp = subprocess.Popen([sys.executable, F, '--daemon'], stdout=log, stderr=subprocess.STDOUT)
try:
    check('daemon starts in default classic layout',
          wait_for(lambda: status()['running'] and status()['layout'] == 'classic'))
    st = status()
    pid0 = st['pid']
    d = st['rect'][2] / 407.0

    # Switch live to layout=modern (restarts in place, same PID!)
    r = run('--set', 'layout=modern')
    check('--set layout=modern switches resident daemon in place',
          r.returncode == 0 and wait_for(lambda: status()['running'] and status()['layout'] == 'modern'))
    st = status()
    check('modern daemon keeps same PID and uses 620x640 normal modern dimensions',
          st['pid'] == pid0 and st['layout'] == 'modern' and st['settings']['layout'] == 'modern'
          and st['modern_show_recent'] is True
          and st['rect'][2:] == [round(620 * d), round(640 * d)],
          (st['pid'], pid0, st['layout'], st['rect']))

    # Live toggle modern_show_recent=off (same PID, no restart!)
    r = run('--set', 'modern_show_recent=off')
    check('--set modern_show_recent=off applies live (same PID)',
          r.returncode == 0 and status()['modern_show_recent'] is False
          and status()['settings']['modern_show_recent'] is False and status()['pid'] == pid0,
          status())

    # Scale with size_preset=compact and size_preset=large in modern layout
    r = run('--set', 'size_preset=compact')
    check('--set size_preset=compact in modern layout -> 540x560',
          r.returncode == 0 and wait_for(lambda: status()['running'] and status()['settings']['size_preset'] == 'compact')
          and status()['rect'][2:] == [round(540 * d), round(560 * d)], status().get('rect'))

    r = run('--set', 'size_preset=large')
    check('--set size_preset=large in modern layout -> 700x720',
          r.returncode == 0 and wait_for(lambda: status()['running'] and status()['settings']['size_preset'] == 'large')
          and status()['rect'][2:] == [round(700 * d), round(720 * d)], status().get('rect'))

    # Switch back to classic + normal
    r = run('--set', 'layout=classic', 'size_preset=normal')
    check('--set layout=classic size_preset=normal restores classic 407x490 cleanly',
          r.returncode == 0 and wait_for(lambda: status()['running'] and status()['layout'] == 'classic')
          and status()['pid'] == pid0 and status()['rect'][2:] == [round(407 * d), round(490 * d)],
          status())
finally:
    run('--quit')
    try:
        mp.wait(10)
    except subprocess.TimeoutExpired:
        mp.kill()
    log.close()

text = open(os.path.join(W, 'r36-modern.log')).read()
check('no tracebacks in r36-modern.log', 'Traceback' not in text, text[-800:])
from nfua_common.testing import qt_exit  # noqa: E402
print(f'{ok} passed, {bad} failed')
qt_exit(1 if bad else 0)
