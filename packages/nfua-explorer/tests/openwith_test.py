"""Open with and default apps (openwith.py): "Choose another app" in the Open with submenu, the
"How do you want to open this file?" box (Keep using / Other options / More apps / Look for
another app, "Always use this app"), Paint's exception, a double-click on a file with no
default program, Properties > "Opens with: … Change...".  Offscreen in a throwaway HOME with its
OWN mimeapps.list, empty XDG_CONFIG_DIRS and stand-in desktop entries (their Exec only writes
what it got into a file); the system's MIME database is linked in read-only.  The real
~/.config/mimeapps.list is checked to stay untouched.  Pictures of the box in both looks go to
$OPENWITH_SHOTS when that is set.
    python3 tests/openwith_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, traceback, hashlib, pwd
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
REAL_LIST = os.path.join(REAL_HOME, '.config', 'mimeapps.list')
def digest(p):
    try: return hashlib.sha256(open(p, 'rb').read()).hexdigest()
    except OSError: return None
REAL_BEFORE = digest(REAL_LIST)
SB = tempfile.mkdtemp(prefix='w10ow-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share/applications', '.config', '.cache', 'files', 'share/applications', 'xdg', 'bin'):
    os.makedirs(H + '/' + d if not d.startswith(('share', 'xdg', 'bin')) else SB + '/' + d)
os.symlink('/usr/share/mime', SB + '/share/mime')         # MIME detection only; no system app is seen
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)        # offscreen forced, no DISPLAY
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_DATA_DIRS=SB + '/share', XDG_CONFIG_DIRS=SB + '/xdg', QT_QPA_PLATFORM='offscreen',
                  NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER=SB + '/s.sock')
os.environ.pop('XDG_CURRENT_DESKTOP', None)
os.environ['WIN10DESKTOP_FENCE'] = os.environ['NFUA_DESKTOP_FENCE'] = SB                  # the Desktop part below: nothing outside the sandbox
LIST = H + '/.config/mimeapps.list'
LAUNCHED = SB + '/launched.txt'
STANDIN = SB + '/bin/standin'
open(STANDIN, 'w').write('#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\n' % LAUNCHED); os.chmod(STANDIN, 0o755)
def entry(app_id, name, mimes='', extra=''):
    open(SB + '/share/applications/' + app_id, 'w').write(
        '[Desktop Entry]\nType=Application\nName=%s\nExec=%s %s %%f\nIcon=text-x-generic\n%s%s'
        % (name, STANDIN, app_id[:-8], ('MimeType=%s;\n' % mimes) if mimes else '', extra))
entry('textedit.desktop', 'Text Edit', 'text/plain')
entry('otherpad.desktop', 'Other Pad', 'text/plain')
entry('pdfview.desktop', 'PDF View', 'application/pdf')
entry('win10paint.desktop', 'Paint', 'image/png;text/plain')
entry('lonely.desktop', 'Lonely App')
entry('ghost.desktop', 'Ghost', 'text/plain', 'NoDisplay=true\n')
entry('gone.desktop', 'Gone App', '', 'Hidden=true\n')
import subprocess
subprocess.run(['update-desktop-database', SB + '/share/applications'], check=True)   # gio finds apps through mimeinfo.cache
F = os.path.realpath(H + '/files')
for n in ('notes.txt', 'data.unknownthing', 'pic.png'):
    open(F + '/' + n, 'w').write('x')
open(F + '/blob.sqlite3', 'wb').write(b'SQLite format 3\x00' + b'\0' * 100)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
json.dump({"pins": [F], "view": "details"}, open(SB + '/cfg.json', 'w'))
import core, widgets as W, explorer as X, openwith as OW, look
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QDialog
from PyQt6.QtCore import Qt
app = QApplication([]); app.setStyle('Fusion')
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
menus = []; boxes = []
QMenu.exec = lambda self, *a, **k: menus.append(self)
QMessageBox.warning = staticmethod(lambda *a, **k: boxes.append(a[2] if len(a) > 2 else ''))
def launched(wait=3.0):
    end = time.time() + wait
    while time.time() < end:
        if os.path.exists(LAUNCHED):
            t = open(LAUNCHED).read().splitlines()
            if t: return t
        time.sleep(0.05)
    return []
def clear_launched():
    if os.path.exists(LAUNCHED): os.remove(LAUNCHED)
def mimelist(): return open(LIST).read() if os.path.exists(LIST) else ''
SCRIPT = []                 # what the next box does: fn(dialog) -> None (it then presses OK) or 'cancel'
seen_boxes = []
def box_exec(self):
    seen_boxes.append(self); self.show(); pump(0.2)
    act = SCRIPT.pop(0) if SCRIPT else (lambda d: 'cancel')
    if act(self) == 'cancel':
        self.reject(); return 0
    self.ok.click(); return int(self.result() == QDialog.DialogCode.Accepted)
OW.ChooseAppDialog.exec = box_exec
def pick(name):
    def f(d):
        for i in range(d.list.count()):
            it = d.list.item(i)
            if isinstance(it.data(OW.ROLE), OW.App) and it.data(OW.ROLE).name == name:
                d.list.setCurrentItem(it); pump(0.05); return
        raise AssertionError('no ' + name + ' in the box')
    return f
def names(d): return [a.name for a in d.shown_apps()]
def items(d): return d.row_texts()

# ---------------------------------------------------------------- lookups
dflt, reg = OW.query('text/plain')
check('gio sees the stand-ins for text/plain (and no system app)', set(reg) == {'textedit.desktop', 'otherpad.desktop', 'win10paint.desktop', 'ghost.desktop'}, reg)
check('no default program for a type nobody registered', OW.default_app('application/vnd.sqlite3') is None and OW.query('application/vnd.sqlite3')[1] == [])
alln = [a.name for a in OW.all_apps()]
check('all apps: shown ones by name; NoDisplay and Hidden left out', alln == ['Lonely App', 'Other Pad', 'Paint', 'PDF View', 'Text Edit'], alln)
try: OW.set_default(OW.app_by_id('win10paint.desktop'), 'image/png'); refused = False
except OW.SetError: refused = True
check('Paint can never be set as a default (refused before xdg-mime runs)', refused and 'win10paint' not in mimelist())

# ---------------------------------------------------------------- the menu
w = X.ExplorerWindow(cfg, ('dir', F)); w.resize(1000, 600); w.show(); pump(1.0)
def item_menu(name):
    w.select_paths([F + '/' + name]); pump(0.2)
    v = w.file_view(); idx = v.currentIndex() if v.currentIndex().isValid() else v.selectedIndexes()[0]
    del menus[:]; w._view_context(v, v.visualRect(idx).center()); pump(0.1)
    return menus[-1]
m = item_menu('notes.txt')
ow = next((a.menu() for a in m.actions() if a.menu() is not None and a.text() == 'Open with'), None)
texts = [a.text() for a in ow.actions() if not a.isSeparator()] if ow else []
check('Open with lists the registered apps with icons, "Choose another app" last',
      ow is not None and texts[-1] == 'Choose another app' and {'Text Edit', 'Other Pad', 'Paint'} <= set(texts)
      and all(not a.icon().isNull() for a in ow.actions() if not a.isSeparator() and a.text() != 'Choose another app'), texts)
m = item_menu('blob.sqlite3')
one = [a for a in m.actions() if a.text() == 'Open with...']
check('a type with no registered app: one item "Open with..." (no submenu)', len(one) == 1 and one[0].menu() is None)

# ---------------------------------------------------------------- the box, from "Choose another app"
clear_launched()
SCRIPT.append(pick('Other Pad'))
next(a for a in ow.actions() if a.text() == 'Choose another app').trigger(); pump(0.3)
d = seen_boxes[-1]
it = items(d)
check('box: "How do you want to open this file?", Keep using / Other options / More apps',
      d.findChildren(type(d.always_box.parent().findChild(type(d.ok))))[0] is not None and it[0] == 'Keep using this app'
      and 'Other options' in it and it[-1].startswith('More apps'), it)
check('the default is on top, the others under Other options', d.default is not None and it[1] == d.default.name
      and set(names(d)) == {'Text Edit', 'Other Pad', 'Paint', 'Ghost'}, names(d))
check('"Always use this app to open .txt files", not ticked from Choose another app; tooltip has the MIME type',
      d.always_box.text() == 'Always use this app to open .txt files' and not d.always_box.isChecked() and 'text/plain' in d.always_box.toolTip())
check('OK without Always: opened once with the chosen app', launched() == ['otherpad ' + F + '/notes.txt'], launched())
check('... and the default was not changed', 'text/plain' not in mimelist(), mimelist())

clear_launched()
SCRIPT.append(lambda d: (pick('Other Pad')(d), d.always_box.setChecked(True)) and None)
w.choose_app(F + '/notes.txt'); pump(0.3)
check('OK with Always: opened and made the default through xdg-mime (the sandbox list)',
      launched() == ['otherpad ' + F + '/notes.txt'] and 'text/plain=otherpad.desktop' in mimelist(), mimelist())
check('gio now reports it as the default', OW.query('text/plain')[0] == 'otherpad.desktop')
SCRIPT.append(lambda d: 'cancel'); w.choose_app(F + '/notes.txt'); pump(0.2)
d = seen_boxes[-1]
check('next time "Keep using this app" is the new default', d.default.id == 'otherpad.desktop' and items(d)[1] == 'Other Pad')

# More apps, Paint
clear_launched(); before = mimelist()
def more_and_paint(d):
    more = next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(OW.ROLE) == 'more')
    d._clicked(more); pump(0.1)
    globals()['expanded'] = (names(d), items(d))
    d.always_box.setChecked(True)
    pick('Paint')(d)
    globals()['paint_state'] = (d.always_box.isEnabled(), d.always_box.isChecked(), d.always_box.toolTip())
    pick('Text Edit')(d)
    globals()['back_state'] = (d.always_box.isEnabled(), d.always_box.isChecked())
    pick('Paint')(d)
SCRIPT.append(more_and_paint); w.choose_app(F + '/notes.txt'); pump(0.3)
nm, it = expanded
check('More apps: every other installed app joins the list, then "Look for another app on this PC"',
      {'Lonely App', 'PDF View'} <= set(nm) and it[-1] == 'Look for another app on this PC' and not any(t.startswith('More apps') for t in it), it)
check('Paint chosen: "Always use" greyed and unticked, plain tooltip', paint_state == (False, False, OW.PAINT_TIP), paint_state)
check('another app chosen again: "Always use" back as it was', back_state == (True, True), back_state)
check('OK on Paint: opened with Paint, never made the default', launched() == ['win10paint ' + F + '/notes.txt'] and mimelist() == before)

# Look for another app on this PC
clear_launched()
prog = SB + '/bin/myviewer'; open(prog, 'w').write('#!/bin/sh\nprintf "myviewer %%s\\n" "$*" >> "%s"\n' % LAUNCHED); os.chmod(prog, 0o755)
def look_for(d):
    d.always_box.setChecked(True); d.pick_program(prog); return 'done'
SCRIPT.append(look_for); w.choose_app(F + '/notes.txt'); pump(0.3)
ua = H + '/.local/share/applications/nfua-explorer-userapp-myviewer.desktop'
check('a program picked on the PC: a hidden launcher is made for it, the file opened with it',
      os.path.isfile(ua) and 'NoDisplay=true' in open(ua).read() and launched() == ['myviewer ' + F + '/notes.txt'], launched())
check('... and with Always it is the default', 'text/plain=nfua-explorer-userapp-myviewer.desktop' in mimelist(), mimelist())
check('a file that is not a program is refused with a message, nothing opened',
      (lambda d: (d.pick_program(F + '/data.unknownthing'), boxes[-1:])[1])(OW.ChooseAppDialog(F + '/notes.txt')) != [] and 'not a program' in boxes[-1])

# ---------------------------------------------------------------- double-click with no default program
clear_launched(); n0 = len(seen_boxes)
SCRIPT.append(pick('Lonely App'))
e = core.make_entry(F + '/blob.sqlite3'); w.open_entry(e); pump(0.3)
d = seen_boxes[-1] if len(seen_boxes) > n0 else None
check('double-click on a file with no default program opens the box (it used to fail)', d is not None)
check('... with every app listed at once and "Always use" ticked', d is not None and d.always_box.isChecked()
      and {'Lonely App', 'Text Edit', 'PDF View'} <= set(names(d)) and d.default is None)
mime_db = OW.mime_of(F + '/blob.sqlite3')
check('... the file opens with the choice, which becomes the default', launched() == ['lonely ' + F + '/blob.sqlite3']
      and '%s=lonely.desktop' % mime_db in mimelist(), (launched(), mimelist()))
clear_launched(); n0 = len(seen_boxes)
w.open_entry(core.make_entry(F + '/blob.sqlite3')); pump(0.3)
check('next double-click opens it directly (no box)', len(seen_boxes) == n0)

# a gio that answers nothing (the Desktop's tests have a stand-in one) is not "no program"
real_gio_mime = OW._gio_mime
for fake in ('', None, 'garbage'):
    OW._gio_mime = lambda mime, fake=fake: fake
    check('gio answers %r: not "no program" (the file goes to xdg-open as before)' % (fake,), OW.no_program('application/x-whatever') is False)
OW._gio_mime = real_gio_mime
check('gio\'s plain "No default applications" is "no program"', OW.no_program('application/x-nothing-here-xyz') is True)

# ---------------------------------------------------------------- core.open_file: gio open first, xdg-open fallback
of_both = SB + '/openfile-both'
of_fallback = SB + '/openfile-fallback'
os.makedirs(of_both); os.makedirs(of_fallback)
of_log = SB + '/openfile.log'
def _write_stub(path, tag):
    open(path, 'w').write('#!/bin/sh\nprintf "%s:%%s\\n" "$*" >> "%s"\n' % (tag, of_log))
    os.chmod(path, 0o755)
_write_stub(of_both + '/gio', 'gio')
_write_stub(of_both + '/xdg-open', 'xdg-open')
_write_stub(of_fallback + '/xdg-open', 'xdg-open')
def _read_of_log(wait=2.0):
    end = time.time() + wait
    while time.time() < end:
        if os.path.exists(of_log):
            lines = open(of_log).read().splitlines()
            if lines: return lines
        time.sleep(0.02)
    return []
old_path = os.environ.get('PATH', '')
try:
    os.environ['PATH'] = of_both + ':' + old_path
    r1 = core.open_file(F + '/notes.txt')
    l1 = _read_of_log()
    check('open_file: tries gio open first when gio is on PATH',
          r1 is True and l1 == ['gio:open ' + F + '/notes.txt'], l1)
    if os.path.exists(of_log): os.remove(of_log)
    os.environ['PATH'] = of_fallback
    r2 = core.open_file(F + '/notes.txt')
    l2 = _read_of_log()
    check('open_file: falls back to xdg-open when gio is unavailable',
          r2 is True and l2 == ['xdg-open:' + F + '/notes.txt'], l2)
finally:
    os.environ['PATH'] = old_path

# ---------------------------------------------------------------- Properties > Opens with
X.QDialog = QDialog
props = []
orig_exec = W.PropertiesDialog.exec
W.PropertiesDialog.exec = lambda self: (props.append(self), self.show(), pump(0.3), 0)[-1]
w.show_properties([F + '/notes.txt']); pump(0.2)
pd = props[-1]
check('Properties: "Opens with:" shows the default app with its icon and Change...',
      getattr(pd, 'opens_with_label', None) is not None and pd.opens_with_label.text() == 'myviewer'
      and not pd.opens_with_button.isHidden(), pd.opens_with_label.text() if hasattr(pd, 'opens_with_label') else None)
def change(d):
    globals()['chg'] = (d.mode, d.always_box.isVisibleTo(d), next((d.list.item(i).flags() for i in range(d.list.count())
                        if isinstance(d.list.item(i).data(OW.ROLE), OW.App) and d.list.item(i).data(OW.ROLE).id == 'win10paint.desktop'), None))
    pick('Text Edit')(d)
clear_launched(); SCRIPT.append(change); pd.opens_with_button.click(); pump(0.3)
check('Change...: "from now on" box, no check box, Paint not choosable', chg[0] == 'change' and chg[1] is False
      and chg[2] == Qt.ItemFlag.NoItemFlags, chg)
check('... OK sets the default and opens nothing', 'text/plain=textedit.desktop' in mimelist() and launched(1.0) == [])
check('... and the row shows the new app', pd.opens_with_label.text() == 'Text Edit')
seen_boxes[-1].setWindowTitle(' '); pd.close()
w.show_properties([F + '/blob.sqlite3']); pump(0.2)
check('a folder or launcher has no Opens with row; a file of an unknown type shows its app', props[-1].opens_with_label.text() == 'Lonely App')
props[-1].close()
w.show_properties([F]); pump(0.2)
check('folders have no "Opens with" row', not hasattr(props[-1], 'opens_with_label'))
props[-1].close()
W.PropertiesDialog.exec = orig_exec

# ---------------------------------------------------------------- pictures (both looks)
shots = os.environ.get('OPENWITH_SHOTS')
if shots:
    os.makedirs(shots, exist_ok=True)
    for mode in ('dark', 'light'):
        look.apply(mode); pump(0.2)
        for name, path, kind, more in (('open', F + '/notes.txt', 'open', False), ('more', F + '/notes.txt', 'open', True),
                                       ('nodefault', F + '/data.unknownthing', 'open', False), ('change', F + '/notes.txt', 'change', False)):
            d = OW.ChooseAppDialog(path, kind, always=(name == 'nodefault'))
            if more and d.more_item is not None: d._more()
            d.show(); pump(0.4); d.grab().save('%s/choose-%s-%s.png' % (shots, name, mode)); d.close()
        W.PropertiesDialog.exec = lambda self: (self.show(), pump(0.4), self.grab().save('%s/properties-%s.png' % (shots, mode)), self.close(), 0)[-1]
        w.show_properties([F + '/notes.txt']); pump(0.2)
        W.PropertiesDialog.exec = orig_exec
    look.apply('dark')
    print('pictures in', shots)

w.close(); pump(0.2)
# ---------------------------------------------------------------- the Desktop (its Host uses this code)
DESK = os.path.join(REAL_HOME, 'Claude', 'nfua-desktop')
if os.path.isfile(DESK + '/bridge.py'):
    sys.path.insert(0, DESK)
    import bridge
    open(F + '/book.epub', 'wb').write(b'PK\x03\x04')
    host = bridge.Host(cfg, F); pump(0.5)
    host.select_paths([F + '/notes.txt']); pump(0.2)
    v = host.file_view(); idx = v.currentIndex() if v.currentIndex().isValid() else v.selectedIndexes()[0]
    del menus[:]; host._view_context(v, v.visualRect(idx).center()); pump(0.1)
    dm = menus[-1]
    check('Desktop: its file menu is a DesktopMenu with Open with > Choose another app (after its tidy-up)',
          isinstance(dm, bridge.DesktopMenu) and any(a.menu() is not None and a.text() == 'Open with'
          and a.menu().actions()[-1].text() == 'Choose another app' for a in dm.actions()))
    clear_launched(); n0 = len(seen_boxes); SCRIPT.append(pick('PDF View'))
    host.open_entry(core.make_entry(F + '/book.epub')); pump(0.3)
    check('Desktop: double-click on a file with no default program opens the box, then the file',
          len(seen_boxes) == n0 + 1 and seen_boxes[-1].always_box.isChecked() and launched() == ['pdfview ' + F + '/book.epub'], launched())
    props.clear(); W.PropertiesDialog.exec = lambda self: (props.append(self), 0)[-1]
    host.show_properties([F + '/book.epub']); pump(0.2)
    check('Desktop: Properties has the Opens with row', props and props[-1].opens_with_label.text() == 'PDF View')
    W.PropertiesDialog.exec = orig_exec
    if host in X.WINDOWS: X.WINDOWS.remove(host)
    host.close()
else:
    print('SKIP the Desktop part: no win10desktop next to this app')
d = OW.ChooseAppDialog(F + '/notes.txt'); d.show(); pump(0.3)
lab = d.list.itemWidget(d.more_item); im = lab.grab().toImage()
cols = {im.pixelColor(x, y).name() for x in range(im.width()) for y in range(im.height())}
check('"More apps" is drawn in the link colour', look.K.link.name() in cols, sorted(cols)[:6]); d.close()
check('no exception', not errs, errs[:1])
check('the real ~/.config/mimeapps.list was not touched', digest(REAL_LIST) == REAL_BEFORE)
shutil.rmtree(SB, ignore_errors=True)
for f in failed: print('FAILED CHECK:', f, flush=True)
print('%d checks, %s' % (count, 'ALL OK' if ok else '%d FAILED' % len(failed)), flush=True)
os._exit(0 if ok else 1)
