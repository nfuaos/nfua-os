"""Dark / light look of the Explorer (contract the shell notes' theme-mode.md, key "apps"):
the one colour table (look.PAIRS), the one restyle (look.apply), live change with a window
open, the status fields.  Offscreen in a throwaway HOME; no file is copied, moved or deleted
and the real theme.json is never read or written.
    python3 tests/theme_test.py        (SHOTS=<dir> saves pictures; exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, traceback, re, glob
SB = tempfile.mkdtemp(prefix='w10theme-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, theme pinned dark
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-theme')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
T = os.path.realpath(H + '/files'); os.makedirs(T)
for i in range(60): open(T + '/file%02d.txt' % i, 'w').close()
os.makedirs(T + '/folder')
import core, widgets as W, explorer as X, look, exwire, hooks
from look import K
from nfua_common import theme
def no_jobs(*a, **k): raise RuntimeError('file job in a colour-only test')
core.FileJob.__init__ = no_jobs
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
json.dump({"pins": [T + '/folder'], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setCursorFlashTime(0)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.002)
ok = True; count = 0; failed = []
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c: failed.append('%s %s' % (n, x))
    print('PASS' if c else 'FAIL', n, x, flush=True)
def shot(widget, name):
    img = widget.grab().toImage()
    if os.environ.get('SHOTS'): img.save(os.path.join(os.environ['SHOTS'], name + '.png'))
    return img

# ---- the table
check('the table has only valid colour pairs', look.pairs_check() == [], look.pairs_check())
src = {f: open(os.path.join(ROOT, f)).read() for f in ('widgets.py', 'explorer.py', 'look.py', 'panels.py', 'copydialog.py',
                                                      'explorer_features.py', 'features.py', 'menuglyphs.py',
                                                      'resolve_convert.py', 'encrypted_drives.py')}
used = set()
for f, t in src.items():
    used |= set(m[1] or m[2] or m[3] for m in re.finditer(r'\bK\.([a-z_]+)\b(?!\()|%\(([a-z_]+)\)s|K\.hex\("([a-z_]+)"\)', t))
used |= set(re.findall(r'"([a-z_]+)"\)[,)]', src['look.py'][src['look.py'].index('def palette():'):src['look.py'].index('def apply(')]))
used -= {'mode', 'hex', 'role', 'ui_font'}     # ui_font: the style sheet's font field (the "ui" font role), not a colour
check('every colour the code asks for is in the table', used <= set(look.PAIRS), sorted(used - set(look.PAIRS)))
check('every colour of the table is used', set(look.PAIRS) <= used, sorted(set(look.PAIRS) - used))
check('the table starts dark', K.mode == 'dark' and K.text.name() == '#ffffff' and K['nav'] == '#191919')
check('a see-through colour is given to style sheets as rgba()', K['drop_shade'] == 'rgba(0,120,215,50)' and K.drop_shade.alpha() == 50)

# ---- old names for code outside the Explorer (the Desktop)
stop0 = X.start_look(app)
check('widgets.STYLE is the style sheet in force', W.STYLE == W.style_sheet() and app.styleSheet().endswith(W.STYLE) and '#202020' in W.STYLE)
check('widgets.C_TEXT and the other old names give the colour in force', W.C_TEXT.name() == '#ffffff' and W.C_NAV.name() == '#191919')
check('explorer.dark_palette() is the palette in force', X.dark_palette() == look.palette() == app.palette())
check('both looks exist: the pinned dark is shown and reported',
      exwire.HAS_LIGHT_LOOK is True and exwire.theme_status() == {'theme': 'dark', 'theme_which': 'apps'}, exwire.theme_status())
os.environ['NFUA_SHELL_THEME'] = 'light'
st = exwire.theme_status()
check('light asked for: reported as shown, nothing "wanted"', st == {'theme': 'light', 'theme_which': 'apps'}, st)
check('the status of a stopped Explorer carries the same fields', hooks.stopped_state().get('theme') == 'light')
os.environ['NFUA_SHELL_THEME'] = 'dark'

# ---- one restyle, live, with a window open
w = X.open_window(cfg, ('dir', T)); w.resize(1000, 600); w.show(); w.activateWindow(); pump(1.5)
w.drive_timer.stop()
check('the status of a running Explorer carries the fields', X.hook_state().get('theme') == 'dark' and X.hook_state().get('theme_which') == 'apps')
w.select_paths([T + '/file07.txt', T + '/file09.txt']); pump(0.2)
w.details.verticalScrollBar().setValue(5); pump(0.3)
before = shot(w, 'dark-before')
state = (w.loc, sorted(w.selected_paths()), w.view_mode, w.details.verticalScrollBar().value(), w.size())
look.apply('light'); pump(0.5)
light = shot(w, 'light')
check('apply("light") changes the open window at once', light != before and K.mode == 'light')
check('the window keeps its place, selection, view and scroll position',
      (w.loc, sorted(w.selected_paths()), w.view_mode, w.details.verticalScrollBar().value(), w.size()) == state)
check('palette and style sheet are the light ones', app.palette().color(app.palette().ColorRole.Base).name() == look.PAIRS['pal_base'][1]
      and app.styleSheet().endswith(W.style_sheet()) and look.PAIRS['bg'][1] in app.styleSheet())
check('old names follow', W.C_NAV.name() == look.PAIRS['nav'][1] and app.styleSheet().endswith(W.STYLE))
px = light.pixelColor(light.width() - 100, light.height() - 100).name()
check('the file list is painted in the light background', px == look.PAIRS['bg'][1], px)
look.apply('dark'); pump(0.5)
after = shot(w, 'dark-after')
check('back to dark gives the very same pixels as before', after == before)

# ---- both looks can be read: text and glyphs against what they are drawn on
ON = [('text', 'bg'), ('text', 'nav'), ('text', 'chrome'), ('arrow_hover', 'chrome'), ('disabled', 'chrome'), ('disabled', 'menu_bg'), ('text', 'title'), ('text', 'tabrow'), ('text', 'tab_hover'), ('text', 'status'),
      ('dim', 'status'), ('dim', 'bg'), ('dim', 'dialog'), ('head_text', 'bg'), ('head_text', 'head_hover'),
      ('text', 'menu_bg'), ('text', 'menu_hover'), ('text', 'tip_bg'), ('text', 'hover'), ('text', 'selfocus'), ('text', 'sel'),
      ('text', 'cell_sel_hover'), ('text', 'cell_sel_idle'), ('text', 'nav_hover'), ('text', 'nav_current'),
      ('text', 'nav_current_hover'), ('text', 'crumb_hover'), ('text', 'crumb_near'), ('text', 'dialog'), ('text', 'button'),
      ('text', 'button_hover'), ('text', 'button_pressed'), ('text', 'field'), ('text', 'edition_bg'), ('text', 'edition_hover'),
      ('dim', 'edition_bg'), ('text', 'toggle_on'), ('text', 'toggle_hover'), ('text', 'ftab_hover'), ('ftab_text', 'ftab'),
      ('ftab_plus', 'nav'), ('ftab_close', 'ftab'), ('on_accent', 'file'), ('on_accent', 'file_hover'), ('on_accent', 'accent'),
      ('on_accent', 'unpin'), ('on_accent', 'close_hover'), ('manage_text', 'manage'), ('edit_text', 'edit_bg'),
      ('empty_text', 'bg'), ('search_glyph', 'nav'), ('chevron_closed', 'nav'), ('chevron_closed', 'bg'),
      ('group_chevron', 'bg'), ('group_hover', 'bg'), ('arrow_hover', 'nav'), ('link', 'dialog'), ('prop_hidden_text', 'dialog'),
      # copy window, panels, feature dialogs
      ('text', 'glyph_hover'), ('text', 'graph_bg'), ('graph_line', 'graph_bg'), ('text', 'option_hover'), ('sub_text', 'dialog'),
      ('sub_text', 'option_hover'), ('link', 'option_hover'), ('note', 'dialog'), ('note', 'bg'), ('key_text', 'bg'),
      ('text', 'sel_bar'), ('text', 'sel_bar_hover'), ('changed', 'bg'), ('warn', 'dialog'), ('warn_note', 'dialog'),
      ('slider_handle', 'status'), ('on_accent', 'accent'), ('text', 'tip_bg')]
for m in ('light',):          # dark is the look as it was sampled from Windows: not changed here
    low = [(a, b, round(theme.contrast(look.PAIRS[a][m == 'light'][-6:].join(('#', '')), look.PAIRS[b][m == 'light'][-6:].join(('#', ''))), 2))
           for a, b in ON]
    low = [x for x in low if x[2] < 4.5]
    check('%s: text and glyphs contrast with their backgrounds (>= 4.5)' % m, not low, low)
look.apply('light'); pump(0.5)
def colours_of(img, step=7):
    return {img.pixel(x, y) for x in range(0, img.width(), step) for y in range(0, img.height(), step)}
for name, wd in (('window', w), ('header', w.header), ('address', w.addr), ('nav', w.nav), ('status', w.status)):
    img = shot(wd, 'light-' + name)
    check('light: the %s is not one flat colour' % name, len(colours_of(img)) > 3, len(colours_of(img)))
hd = shot(w.header, 'light-header')
check('light: the tab row has its own colour, the File tab is blue', hd.pixelColor(hd.width() // 2, hd.height() - 6).name() == look.PAIRS['tabrow'][1]
      and hd.pixelColor(8, hd.height() - 6).name() == look.PAIRS['file'][1], hd.pixelColor(8, hd.height() - 6).name())
# ---- light has structure: grey chrome with lines around a white file area, menus with a clear edge
L = lambda role: look.PAIRS[role][1][-6:].join(('#', ''))
cr = lambda a, b: theme.contrast(L(a), L(b))
check('light: tab row and address row are not the white of the file area', L('tabrow') != L('bg') and L('chrome') != L('bg')
      and L('bg') == L('nav') == '#ffffff', (L('tabrow'), L('chrome')))
check('light: the lines under tab row and address row show on both sides (>= 1.2)',
      min(cr('tabrow_line', 'tabrow'), cr('chrome_line', 'chrome'), cr('chrome_line', 'bg')) >= 1.2,
      (cr('tabrow_line', 'tabrow'), cr('chrome_line', 'chrome'), cr('chrome_line', 'bg')))
check('light: the address field stands out from its row by its frame', cr('border', 'chrome') >= 1.2 and L('nav') != L('chrome'), cr('border', 'chrome'))
check('light: a menu is not the colour of what is behind it', L('menu_bg') not in (L('bg'), L('nav'), L('chrome'), L('tabrow'), L('dialog')), L('menu_bg'))
check('light: the menu border shows against the menu and against every background (>= 2)',
      min(cr('menu_border', b) for b in ('menu_bg', 'bg', 'chrome', 'tabrow', 'dialog', 'status')) >= 2.0,
      [(b, round(cr('menu_border', b), 2)) for b in ('menu_bg', 'bg', 'chrome', 'tabrow', 'dialog', 'status')])
check('light: menu hover and separator show on the menu', cr('menu_hover', 'menu_bg') >= 1.5 and cr('menu_sep', 'menu_bg') >= 1.4,
      (cr('menu_hover', 'menu_bg'), cr('menu_sep', 'menu_bg')))
check('light: the header draws the line under the tab row', hd.pixelColor(hd.width() // 2, hd.height() - 1).name() == L('tabrow_line'),
      hd.pixelColor(hd.width() // 2, hd.height() - 1).name())
bar = w.addr.parentWidget(); bi = shot(bar, 'light-address-row')
check('light: the address row is grey with a line under it, the field in it white',
      bi.pixelColor(2, 3).name() == L('chrome') and bi.pixelColor(2, bi.height() - 1).name() == L('chrome_line')
      and shot(w.addr, 'light-address').pixelColor(w.addr.width() // 2, 3).name() == L('nav'),
      (bi.pixelColor(2, 3).name(), bi.pixelColor(2, bi.height() - 1).name()))
from PyQt6.QtWidgets import QMenu
mn = QMenu(w); mn.addAction('Open'); mn.addSeparator(); a_off = mn.addAction('Paste'); a_off.setEnabled(False)
mn.ensurePolished(); mn.resize(mn.sizeHint()); mi = shot(mn, 'light-menu')
edge = {mi.pixelColor(x, y).name() for x, y in ((0, 0), (mi.width() - 1, 0), (0, mi.height() - 1), (mi.width() - 1, mi.height() - 1),
                                                (mi.width() // 2, 0), (0, mi.height() // 2), (mi.width() - 1, mi.height() // 2), (mi.width() // 2, mi.height() - 1))}
col = {mi.pixelColor(mi.width() - 20, y).name() for y in range(4, mi.height() - 4)}      # a column through the separator
check('light: a real menu has the border on all four sides', edge == {L('menu_border')}, edge)
check('light: its body and its separator line are the table colours', mi.pixelColor(3, 5).name() == L('menu_bg')
      and L('menu_sep') in col, col)
mn.deleteLater()
look.apply('dark'); pump(0.3)
check('dark: no line appears under the tab row or the address row', look.PAIRS['tabrow_line'][0] == look.PAIRS['tabrow'][0]
      and look.PAIRS['chrome_line'][0] == look.PAIRS['chrome'][0] == look.PAIRS['nav'][0])

# ---- the shell-wide FILE, changed while a window is open (a throwaway file, never the real one)
import panels as P, copydialog as CD, features as F
TF = SB + '/theme.json'
stop0()                                   # the watcher of the pinned start: the file is another one now
os.environ['NFUA_SHELL_THEME'] = ''; os.environ['NFUA_SHELL_THEME_FILE'] = TF
stop = X.start_look(app); pump(0.3)
check('no theme file: dark', K.mode == 'dark' and theme.mode('apps') == 'dark' and callable(stop))
dlg = F.FeaturesDialog(cfg, w); dlg.show()
bar = P.SelectionBar(); bar.show(); pump(0.4)
d_dark, b_dark, w_dark = shot(dlg, 'file-dialog-dark'), shot(bar, 'file-selbar-dark'), shot(w, 'file-window-dark')
state = (w.loc, sorted(w.selected_paths()), w.view_mode, w.details.verticalScrollBar().value())
json.dump({'apps': 'light', 'shell': 'dark'}, open(TF, 'w'))
t0 = time.time()
while K.mode != 'light' and time.time() - t0 < 5: pump(0.05)
took = time.time() - t0; pump(0.4)
check('the file says light: the open window follows by itself', K.mode == 'light', '%.2f s' % took)
check('within a second, without polling the file', took < 1.0, '%.2f s' % took)
d_light, b_light, w_light = shot(dlg, 'file-dialog-light'), shot(bar, 'file-selbar-light'), shot(w, 'file-window-light')
check('window, an open dialog and a panel changed', w_light != w_dark and d_light != d_dark and b_light != b_dark)
check('the dialog is light', d_light.pixelColor(6, 6).name() == look.PAIRS['dialog'][1], d_light.pixelColor(6, 6).name())
check('the selection bar is light', b_light.pixelColor(3, 3).name() == look.PAIRS['sel_bar'][1], b_light.pixelColor(3, 3).name())
check('state kept through the change', (w.loc, sorted(w.selected_paths()), w.view_mode, w.details.verticalScrollBar().value()) == state)
check('--status of the running Explorer says light', X.hook_state().get('theme') == 'light')
json.dump({'apps': 'dark', 'shell': 'light'}, open(TF, 'w'))
t0 = time.time()
while K.mode != 'dark' and time.time() - t0 < 5: pump(0.05)
pump(0.4)
check('"shell" alone does not move the Explorer; "apps": "dark" brings dark back', K.mode == 'dark')
check('and the very same pixels as before', shot(w, 'file-window-dark-again') == w_dark and shot(dlg, 'file-dialog-dark-again') == d_dark)
json.dump({'apps': 'nonsense'}, open(TF, 'w')); pump(0.6)
check('a bad value means dark', K.mode == 'dark')
stop(); dlg.close(); bar.close()
os.environ['NFUA_SHELL_THEME'] = 'dark'; os.environ.pop('NFUA_SHELL_THEME_FILE')
check('the real theme file was not created by this test', not os.path.exists(H + '/.config/win10shell/theme.json') and not os.path.exists(H + '/.config/nfua/shell/theme.json'))

# ---- nothing is kept alive by the table
import weakref
from PyQt6.QtWidgets import QLabel
class Owner:
    def __init__(self):
        self.label = QLabel('x'); self.seen = 0
        look.styled(self.label, 'color:%(text)s;'); look.on_restyle(self.label, self.changed)
    def changed(self, _w): self.seen += 1
o = Owner(); n0 = o.seen; look.apply('light'); look.apply('dark')
check('a registered method is called on every change', o.seen == n0 + 2, (n0, o.seen))
ro, rl = weakref.ref(o), weakref.ref(o.label); del o
check('owner and widget are freed when they go (the table holds them weakly)', ro() is None and rl() is None)

# ---- generated pictures: one file per colour
a = W.glyph_png(W.G_CANCEL, 10, '#d0d0d0', 'theme_test'); b = W.glyph_png(W.G_CANCEL, 10, '#5a5a5a', 'theme_test')
check('glyph_png keeps one picture per colour', a and b and a != b and os.path.exists(a) and os.path.exists(b), (a, b))
if a and b:
    ia, ib = QImage(a), QImage(b)
    mid = lambda im: max((im.pixelColor(x, y) for x in range(im.width()) for y in range(im.height())), key=lambda c: c.alpha())
    check('each in its own colour', mid(ia).name() == '#d0d0d0' and mid(ib).name() == '#5a5a5a', (mid(ia).name(), mid(ib).name()))

w.close(); pump(0.3)
# ---- the Explorer's own icons (draw_icons.py, 2026-11-20: no Windows picture left): every one
# drawn by the script, at every size, and the files in icons/ are exactly what it draws now
ICONS = ROOT + '/icons'
import draw_icons as DI
_names = sorted(DI.all_icons())
missing = [n for n in _names for s in DI.SIZES if not os.path.exists('%s/%s_%d.png' % (ICONS, n, s))]
check('every drawn icon (card, %d file types, status, places, disc) in all %d sizes' % (len(_names), len(DI.SIZES)),
      not missing and {'file', 'file_bat', 'file_exe', 'file_txt', 'error', 'saved_search'} <= set(_names) and 'network' not in _names, missing[:5])
_tmp = SB + '/redraw'
DI.main(_tmp)
_diff = [f for f in sorted(os.listdir(_tmp)) if open(os.path.join(_tmp, f), 'rb').read() != open(os.path.join(ICONS, f), 'rb').read()]
check('... and icons/ holds exactly what draw_icons.py draws (no old picture under these names)', not _diff, _diff[:5])
_extra = [f for f in os.listdir(ICONS) if re.fullmatch(r'(%s)_\d+\.png' % '|'.join(map(re.escape, _names)), f) and f not in os.listdir(_tmp)]
check('... no other sizes of these names are left over', not _extra, _extra[:5])
exts = [e for _n, (_l, _c, _s, ee) in core.TYPE_ICONS.items() for e in ee]
check('no extension belongs to two types', len(exts) == len(set(exts)), sorted(e for e in set(exts) if exts.count(e) > 1))
want = {'RECORD FIX.bat': 'file_bat', 'x.cmd': 'file_bat', 'a.PDF': 'file_pdf', 'a.docx': 'file_word', 'a.xlsx': 'file_excel', 'a.pptx': 'file_ppt',
        'a.7z': 'file_7z', 'a.rar': 'file_rar', 'a.tar': 'file_tar', 'a.py': 'file_py', 'a.sh': 'file_sh', 'a.json': 'file_json', 'a.ttf': 'file_font',
        'a.torrent': 'file_torrent', 'a.iso': 'disc_image', 'a.zip': 'zip_folder', 'a.txt': 'file_txt', 'a.log': 'file_log', 'a.ini': 'file_ini', 'a.conf': 'file_cfg', 'a.msi': 'file_msi', 'a.AppImage': 'file_app', 'a.deb': 'file_app', 'a.png': 'file_image',
        'a.mp3': 'file_media', 'a.mkv': 'file_video', 'a.exe': 'file_exe', 'a.dll': 'file_dll', 'a.unknownext': 'file', 'noext': 'file'}
got = {n: core.icon_name_for('/x/' + n, False) for n in want}
check('each file type gets its own icon, the old ones keep theirs', got == want, {n: v for n, v in got.items() if v != want[n]})
px = [core.icon(core.icon_name_for('/x/a.' + e, False)).pixmap(32, 32) for e in ('bat', 'pdf', 'docx', 'py')]
check('the icons load and differ from the blank page', all(not p.isNull() and p.toImage() != core.icon('file').pixmap(32, 32).toImage() for p in px))
# ---- check boxes, radio buttons, checkable rows: the shared accent form (nfua_common 0.1.21, "Blue everywhere")
from PyQt6.QtWidgets import QCheckBox, QRadioButton, QWidget, QVBoxLayout, QTreeWidget, QTreeWidgetItem
from PyQt6.QtCore import QSize, Qt as _Qt
for mode in ('dark', 'light'):
    look.apply(mode); pump(0.2)
    sheet = app.styleSheet(); lt = mode == 'light'; tc = theme.colours(lt)
    check(mode + ': app sheet has the shared indicator rules (also for checkable rows)',
          'QCheckBox::indicator:checked, QAbstractItemView::indicator:checked { background:%s' % tc['accent'] in sheet
          and 'QRadioButton::indicator:checked { border-color:%s; image:url(' % tc['accent'] in sheet
          and 'QCheckBox::indicator, QAbstractItemView::indicator, QRadioButton::indicator { width:13px; height:13px;' in sheet)
    check(mode + ': exactly one set of indicator rules', sheet.count('QCheckBox::indicator:checked, QAbstractItemView::indicator:checked {') == 1)
    host = QWidget(); lay = QVBoxLayout(host)
    on, off, dis = QCheckBox('on'), QCheckBox('off'), QCheckBox('dis'); on.setChecked(True); dis.setChecked(True); dis.setEnabled(False)
    rb = QRadioButton('radio'); rb.setChecked(True)
    for w_ in (on, off, dis, rb): lay.addWidget(w_)
    host.resize(200, 220); host.show(); pump(0.4)
    def ind(w_):
        im = w_.grab().toImage(); f = im.devicePixelRatio()
        return {QColor(im.pixel(x, y)).name() for x in range(0, int(18 * f)) for y in range(im.height())}
    acc, white = tc['accent'], '#ffffff'
    check(mode + ': a ticked box is accent-filled with a white tick', acc in ind(on) and white in ind(on), sorted(ind(on))[:8])
    check(mode + ': an unticked box has no accent', acc not in ind(off))
    check(mode + ': a disabled ticked box is grey, no accent', acc not in ind(dis) and tc['box_disabled'] in ind(dis))
    check(mode + ': a chosen radio button has the accent ring / dot', acc in ind(rb))
    # the checkable rows of Folder Options > View (the Explorer's only checkable rows)
    od = X.show_options(cfg, 'view'); pump(0.4)
    tree = od.tree; it = od.boxes['folders_first'][0]; X.apply_settings(cfg, {'folders_first': True}); pump(0.1)
    r = tree.visualItemRect(it); im = tree.viewport().grab().toImage()
    f = im.devicePixelRatio()             # the picture is in device pixels, the rect in logical ones
    row = {QColor(im.pixel(int(x * f), int(y * f))).name() for x in range(max(0, r.left() - 4), r.left() + 40) for y in range(r.top(), r.bottom() + 1)}
    check(mode + ': a ticked checkable row (Folder Options) shows the accent box with its tick', acc in row and white in row, sorted(row)[:8])
    check(mode + ': checkable rows are tall enough for the box (>= 13 + 2 px)', r.height() >= 15, r.height())
    rr = od.hidden_radio[False]; check(mode + ': the hidden-files rows are radio buttons with the accent dot', acc in ind(rr) if rr.isChecked() else acc in ind(od.hidden_radio[True]))
    od.reject(); pump(0.1); host.close()
# ---- the two launchers (2026-11-16): File Explorer = folder icon, This PC = monitor icon, as Windows splits them
import configparser, subprocess as _sp
def entry(name):
    c = configparser.RawConfigParser(); c.optionxform = str; c.read(os.path.join(ROOT, 'launcher', name)); return c['Desktop Entry']
fe, tp = entry('nfua-explorer.desktop'), entry('nfua-explorer-this-pc.desktop')
check('launcher: File Explorer keeps the folder icon, finds "This PC" by keyword, opens This PC with no argument',
      fe['Name'] == 'File Explorer' and fe['Icon'] == 'nfua-explorer' and 'This PC' in fe['Keywords'].split(';') and fe['Exec'].endswith('run.py %u'))
check('launcher: This PC has the monitor icon and the NFUA System key, opens This PC',
      tp['Name'] == 'This PC' and tp['Icon'] == 'nfua-explorer-this-pc' and 'X-NFUA-System' in tp['Categories'].split(';')
      and tp['Exec'].endswith('run.py "This PC"') and tp.get('StartupWMClass') == 'nfua-explorer' == fe.get('StartupWMClass'))
for f in ('nfua-explorer.desktop', 'nfua-explorer-this-pc.desktop'):
    r = _sp.run(['desktop-file-validate', os.path.join(ROOT, 'launcher', f)], capture_output=True, text=True)
    check('launcher %s is valid (hints allowed)' % f, r.returncode == 0 and 'error' not in r.stdout.lower(), r.stdout)
sizes = (16, 20, 24, 32, 48, 64, 96, 128, 256)
pics = [QImage(os.path.join(ROOT, 'launcher/icons/hicolor/%dx%d/apps/nfua-explorer-this-pc.png' % (n, n))) for n in sizes]
check('This PC icon set: hicolor 16..256 (the user\'s sizes), each its own size, the user\'s picture',
      all(not im.isNull() and im.width() == n == im.height() for im, n in zip(pics, sizes))
      and pics[4] == QImage(os.path.join(ROOT, 'icons', 'this_pc_48.png')).convertToFormat(pics[4].format()))
# ---- File Explorer's folder icon set lives in the repo (2026-11-16: stray pixels found in the installed copies)
FE = os.path.join(ROOT, 'launcher/icons/hicolor')
fe_sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)      # the user's set (no 22 / 512)
def _bbox(im):
    xs = [x for y in range(im.height()) for x in range(im.width()) if im.pixelColor(x, y).alpha() > 0]
    ys = [y for y in range(im.height()) for x in range(im.width()) if im.pixelColor(x, y).alpha() > 0]
    return min(xs), min(ys), max(xs), max(ys)
src = QImage(os.path.join(FE, '256x256/apps/nfua-explorer.png')).convertToFormat(QImage.Format.Format_ARGB32)
check('File Explorer icon: every size of the user\'s set and the scalable SVG are in the repo',
      all(os.path.isfile(os.path.join(FE, '%dx%d/apps/nfua-explorer.png' % (n, n))) for n in fe_sizes)
      and os.path.isfile(os.path.join(FE, 'scalable/apps/nfua-explorer.svg')))
b = _bbox(src); strays = {}
for n in fe_sizes:
    im = QImage(os.path.join(FE, '%dx%d/apps/nfua-explorer.png' % (n, n))).convertToFormat(QImage.Format.Format_ARGB32)
    k = n / 256.0
    x0, y0, x1, y1 = int(b[0] * k) - 1, int(b[1] * k) - 1, int((b[2] + 1) * k) + 1, int((b[3] + 1) * k) + 1
    out = [(x, y) for y in range(n) for x in range(n) if im.pixelColor(x, y).alpha() > 0 and not (x0 <= x <= x1 and y0 <= y <= y1)]
    if im.width() != n or out:
        strays[n] = (im.width(), out[:4])
check('File Explorer icon: no pixel outside the picture (the 256 px box scaled to each size, 1 px slack)', not strays, strays)
def _spurs(im, solid=200):
    # a solid pixel touching at most one pixel that is not fully transparent: what the stray dots
    # were (48 px (45,12) / (45,37), 64 px (60,16) / (60,50): one pixel sticking out of the edge)
    n, m = im.width(), im.height()
    al = lambda x, y: im.pixelColor(x, y).alpha() if 0 <= x < n and 0 <= y < m else 0
    return [(x, y) for y in range(m) for x in range(n) if al(x, y) >= solid
            and sum(al(x + dx, y + dy) > 0 for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))) <= 1]
sp = {n: _spurs(QImage(os.path.join(FE, '%dx%d/apps/nfua-explorer.png' % (n, n))).convertToFormat(QImage.Format.Format_ARGB32)) for n in fe_sizes}
check('File Explorer icon: no one-pixel spur at any size (the stray-dot shape)', not any(sp.values()), {k: v for k, v in sp.items() if v})
planted = QImage(os.path.join(FE, '48x48/apps/nfua-explorer.png')).convertToFormat(QImage.Format.Format_ARGB32)
_al = lambda x, y: planted.pixelColor(x, y).alpha() if 0 <= x < 48 and 0 <= y < 48 else 0
spot = next((x, y) for y in range(1, 47) for x in range(1, 47)
            if all(_al(x + dx, y + dy) == 0 for dx in (-1, 0, 1) for dy in (-1, 0, 1)))   # an empty spot of the art
planted.setPixelColor(spot[0], spot[1], QColor('#ffffff'))
check('... the spur check sees a stray dot put at 48 px %s' % (spot,), _spurs(planted) == [spot], _spurs(planted))
# the user's File Explorer icon (2026-11-20, icons/app + SOURCE.txt): the launcher set is it, byte for byte
import hashlib as _hl
APPD = os.path.join(ROOT, 'icons', 'app')
srcs = {l.split()[1]: l.split()[0] for l in open(os.path.join(APPD, 'SOURCE.txt')) if l.strip() and not l.startswith('#')}
check('app icon: SOURCE.txt lists every carried file with its sha256',
      sorted(srcs) == sorted(f for f in os.listdir(APPD) if f != 'SOURCE.txt')
      and all(_hl.sha256(open(os.path.join(APPD, f), 'rb').read()).hexdigest() == h for f, h in srcs.items()), sorted(srcs))
check('app icon: the launcher\'s hicolor set is the carried files (every size + scalable)',
      all(open(os.path.join(dp, f), 'rb').read() == open(os.path.join(APPD, ('nfua-explorer.svg' if f.endswith('.svg') else
          'nfua-explorer_%s.png' % os.path.basename(os.path.dirname(dp)).split('x')[0])), 'rb').read()
          for dp, _d, fs in os.walk(FE) for f in fs if f.startswith('nfua-explorer.')))
_ai = core.icon('app')
check('app icon in the program (window icon): each size is its carried file',
      all(_ai.pixmap(QSize(n, n), 1.0).toImage().convertToFormat(QImage.Format.Format_ARGB32)
          == QPixmap(os.path.join(APPD, 'nfua-explorer_%d.png' % n)).toImage().convertToFormat(QImage.Format.Format_ARGB32)
          for n in (16, 24, 32, 48, 256)))
check('... and main() sets it as the app\'s window icon', 'app.setWindowIcon(icon("app"))' in open(os.path.join(ROOT, 'explorer.py')).read())
# the help button's H (user, 2026-11-20): the squares drawn in code = the user's PNGs at every size
bad = {}
for n_ in sorted(W.HELP_GRID):
    ref = QImage(os.path.join(ROOT, 'icons', 'help', 'help-h-d-blue-h-clear_%d.png' % n_)).convertToFormat(QImage.Format.Format_ARGB32)
    want = {(x, y) for y in range(n_) for x in range(n_) if ref.pixelColor(x, y).alpha() > 0}
    got = {(x + i, y + j) for x, y, side in W.help_h_cells(n_) for i in range(side) for j in range(side)}
    if want != got:
        bad[n_] = (len(want ^ got),)
check('help button H: the squares drawn in code are the user\'s PNG pixels at 16..64', not bad, bad)
img = QImage(32, 32, QImage.Format.Format_ARGB32); img.fill(QColor(0, 0, 0, 0))
from PyQt6.QtCore import QRect
_hp = QPainter(img); W.draw_help_h(_hp, QRect(8, 8, 16, 16), QColor('#123456')); _hp.end()
check('... drawn in the colour given (the live accent), only inside its 16 px box',
      img.pixelColor(8 + 1, 8 + 1) == QColor('#123456') and img.pixelColor(8 + 7, 8 + 1).alpha() == 0
      and img.pixelColor(4, 4).alpha() == 0)
# the user's This PC and Recycle Bin icons (2026-11-20): every file listed with its sha256, as is
_us = {l.split()[1]: l.split()[0] for l in open(os.path.join(ROOT, 'icons', 'SOURCE-user-pc-icons.txt'))
       if l.strip() and not l.startswith('#')}
_want = {'this_pc_%d.png' % n for n in (16, 20, 24, 32, 48, 64, 96, 128, 256)} | {'%s_%d.png' % (b, n) for b in ('trash_empty', 'trash_full') for n in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)}
check('This PC / Recycle Bin: the user\'s files, each listed with its sha256, nothing else under those names',
      set(_us) == _want and all(_hl.sha256(open(os.path.join(ROOT, 'icons', f), 'rb').read()).hexdigest() == h for f, h in _us.items())
      and {f for f in os.listdir(os.path.join(ROOT, 'icons')) if f.startswith(('this_pc_', 'trash_empty_', 'trash_full_'))} == _want,
      sorted(set(_us) ^ _want))
check('... the This PC launcher set is the same pictures',
      all(open(os.path.join(FE, '%dx%d/apps/nfua-explorer-this-pc.png' % (n, n)), 'rb').read()
          == open(os.path.join(ROOT, 'icons', 'this_pc_%d.png' % n), 'rb').read() for n in (16, 20, 24, 32, 48, 64, 96, 128, 256))
      and not os.path.exists(os.path.join(FE, '40x40/apps/nfua-explorer-this-pc.png')))
# folder previews (2026-11-20, the user: "like in live style where it is fully visible on front"):
# the picture ON the set's front, unfaded, the tab untouched
_pic = QImage(400, 300, QImage.Format.Format_RGB32); _pic.fill(QColor('#1e90ff'))
for _st in ('classic', 'esports'):
    core.set_folder_icons(_st)
    _plain = core.folder_image(512).convertToFormat(QImage.Format.Format_ARGB32)
    _one = W._folder_with_pictures([_pic]).convertToFormat(QImage.Format.Format_ARGB32)
    u = 16
    _tab = _one.pixelColor(int(6 * u), int(6.2 * u)); _tab0 = _plain.pixelColor(int(6 * u), int(6.2 * u))
    _mid, _low = _one.pixelColor(256, int(18 * u)), _one.pixelColor(256, int(25.5 * u))
    check('folder preview (%s): the tab stays the set\'s own pixels' % _st, _tab == _tab0, (_tab.name(), _tab0.name()))
    check('... the picture fully visible on the front, also low on it (nothing over it)',
          _mid.name() == '#1e90ff' and _low.name() == '#1e90ff', (_mid.name(), _low.name()))
    _front = _plain.pixelColor(256, int(20 * u))
    _hi, _rim, _side = _one.pixelColor(256, int(9.6 * u)), _one.pixelColor(256, int(8.5 * u)), _one.pixelColor(int(2.5 * u), int(9.6 * u))
    check('... the picture reaches up to near the back\'s top edge (the strip above the old front is used)',
          _hi.name() == '#1e90ff' and _plain.pixelColor(256, int(9.6 * u)) != _front, (_hi.name(),))
    check('... a thin rim of the front\'s own colour above it and beside it, the same as the side rims',
          _rim == _front and _side == _front, (_rim.name(), _side.name(), _front.name()))
    _three = W._folder_with_pictures([_pic, _pic, _pic])
    check('... three pictures fit (nothing outside the icon\'s own box)', _three.width() == 512 and not _three.isNull())
core.set_folder_icons('classic')
# image files without a thumbnail (2026-11-20): the user's qa-pictures, its own file per size
_fi, _qp = core.icon('file_image'), os.path.join(ROOT, 'icons')
check('image file icon = the qa-pictures files at each size; the old file_image art is gone',
      all(_fi.pixmap(QSize(n, n), 1.0).toImage().convertToFormat(QImage.Format.Format_ARGB32)
          == QPixmap(os.path.join(_qp, 'qa_pictures_%d.png' % n)).toImage().convertToFormat(QImage.Format.Format_ARGB32)
          for n in (16, 20, 24, 32, 48, 96, 256))
      and not [f for f in os.listdir(_qp) if f.startswith('file_image_')] and core.icon_name_for('/x/a.webp', False) == 'file_image')
for _alias, _src, _ext in (('file_video', 'qa_videos', 'mkv'), ('file_media', 'qa_music', 'flac')):
    _ai = core.icon(_alias)
    check('%s = the %s files at each size; old art gone; .%s maps to it' % (_alias, _src, _ext),
          all(_ai.pixmap(QSize(n, n), 1.0).toImage().convertToFormat(QImage.Format.Format_ARGB32)
              == QPixmap(os.path.join(_qp, '%s_%d.png' % (_src, n))).toImage().convertToFormat(QImage.Format.Format_ARGB32)
              for n in (16, 24, 32, 48, 256))
          and not [f for f in os.listdir(_qp) if f.startswith(_alias + '_')] and core.icon_name_for('/x/a.' + _ext, False) == _alias)
# the Network place: the user's own picture (net-pill-01-carbon-globe-cables), each size as listed
_ns = {l.split()[1]: l.split()[0] for l in open(os.path.join(ROOT, 'icons', 'SOURCE-network.txt')) if l.strip() and not l.startswith('#')}
check('Network place: the user\'s files with their sha256 (11 sizes + svg), drawn 1:1',
      len(_ns) == 12 and all(_hl.sha256(open(os.path.join(ROOT, 'icons', f), 'rb').read()).hexdigest() == h for f, h in _ns.items())
      and core.icon('network').pixmap(QSize(32, 32), 1.0).toImage().convertToFormat(QImage.Format.Format_ARGB32)
      == QPixmap(os.path.join(ROOT, 'icons', 'network_32.png')).toImage().convertToFormat(QImage.Format.Format_ARGB32), sorted(_ns))
# New > Text Document: Notepad's own app icon files (win10notepad icons/app, slot notepad.app), 1:1
_nd = core.notepad_dir()
check('New > Text Document: Notepad\'s icon, each size its own file (Explorer and Desktop menus)',
      _nd is not None and all(core.icon('notepad_app').pixmap(QSize(n, n), 1.0).toImage().convertToFormat(QImage.Format.Format_ARGB32)
                              == QPixmap(str(_nd / ('app-notepad_%d.png' % n))).toImage().convertToFormat(QImage.Format.Format_ARGB32)
                              for n in (16, 20, 24, 32, 48))
      and 'self.act(nm, "Text Document", self.new_text, icon_name="notepad_app")' in open(os.path.join(ROOT, 'explorer.py')).read())
# "needs admin rights" marker (Manage): the library's shared symbol.admin-shield, its own file per size
from nfua_common import assets as _na
_sh = core.icon('admin_shield')
_m = _na.shared()
_same = []
for _z in (16, 24, 32, 48):
    _r = _m.resolve('symbol.admin-shield', _z)
    _same.append(_r.kind == 'file' and _sh.pixmap(QSize(_z, _z), 1.0).toImage().convertToFormat(QImage.Format.Format_ARGB32)
                 == QPixmap(_r.path).toImage().convertToFormat(QImage.Format.Format_ARGB32))
check('admin shield (Manage): the library slot symbol.admin-shield, its file at each size', all(_same), _same)
check('... the old shield art is gone and no menu asks for it',
      not [f for f in os.listdir(os.path.join(ROOT, 'icons')) if f.startswith('shield_')]
      and 'icon_name="shield"' not in open(os.path.join(ROOT, 'explorer.py')).read())
# install.sh into a throwaway HOME (its own folders only; the real ones are never touched)
IH = SB + '/install-home'; os.makedirs(IH + '/.local/share/icons/hicolor/48x48/apps')
open(IH + '/.local/share/icons/hicolor/48x48/apps/win10explorer.png', 'wb').write(b'old')
open(IH + '/.local/share/icons/hicolor/48x48/apps/nfua-explorer.png', 'wb').write(b'newold')
r = _sp.run(['bash', os.path.join(ROOT, 'launcher/install.sh')], capture_output=True, text=True,
            env=dict(os.environ, HOME=IH, XDG_DATA_HOME=IH + '/.local/share', XDG_CONFIG_HOME=IH + '/.config'))
same = lambda a, b: os.path.isfile(b) and open(a, 'rb').read() == open(b, 'rb').read()
check('install.sh installs both launchers and every icon file from the repo', r.returncode == 0
      and all(same(os.path.join(dp, f), os.path.join(IH, '.local/share/icons/hicolor', os.path.relpath(dp, FE), f))
              for dp, _d, fs in os.walk(FE) for f in fs)
      and os.path.isfile(IH + '/.local/share/applications/nfua-explorer-this-pc.desktop'), (r.returncode, r.stderr[-300:]))
_rendered = [open(p).read() for p in (IH + '/.local/share/applications/nfua-explorer.desktop',
             IH + '/.local/share/dbus-1/services/org.freedesktop.FileManager1.service',
             IH + '/.config/autostart/nfua-explorer-fmproxy.desktop') if os.path.isfile(p)]
check('... launchers and fmproxy files get this copy\'s folder for @APP_DIR@', len(_rendered) == 3
      and all('@APP_DIR@' not in t and os.path.join(ROOT, '') in t for t in _rendered), [t[-120:] for t in _rendered])
bk = [os.path.join(dp, f) for dp, _d, fs in os.walk(IH + '/.local/share/nfua/explorer/install-backup') for f in fs]
check('... nothing written under the old name win10explorer* (wave 2c); an old one still there is left alone',
      open(IH + '/.local/share/icons/hicolor/48x48/apps/win10explorer.png', 'rb').read() == b'old'
      and [f for dp, _d, fs in os.walk(IH + '/.local/share/icons') for f in fs if f.startswith('win10explorer')] == ['win10explorer.png'])
check('... an icon it replaces is kept in nfua/explorer/install-backup first', any(p.endswith('48x48/nfua-explorer.png') and open(p, 'rb').read() == b'newold' for p in bk), bk)
# rebrand 2b (2026-11-20): the launcher ids' migration and its undo, in throwaway homes (tests/rename2b_test.py)
_rn = _sp.run([sys.executable, os.path.join(ROOT, 'tests', 'rename2b_test.py')], capture_output=True, text=True, timeout=600)
check('launcher ids nfua-explorer: install over an old / half-done install, second run, undo, the real file\'s shape (%s)'
      % (_rn.stdout.strip().splitlines() or ['no output'])[-1], _rn.returncode == 0, (_rn.stdout[-1500:], _rn.stderr[-500:]))
look.apply('dark'); pump(0.2)
check('no exception', not errs, errs[:1])
shutil.rmtree(SB, ignore_errors=True)
for f in failed: print('FAILED CHECK:', f, flush=True)
print('%d checks, %s' % (count, 'ALL OK' if ok else '%d FAILED' % len(failed)), flush=True)
os._exit(0 if ok else 1)
