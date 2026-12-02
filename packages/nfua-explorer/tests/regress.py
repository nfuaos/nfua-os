"""Offscreen regression test.  Runs in a throwaway HOME; every file job is fenced to it.
    python3 tests/regress.py          (prints failures only; V=1 prints every check)"""
import os, sys, time, json, tempfile, shutil, traceback
SB = tempfile.mkdtemp(prefix='w10reg-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-reg')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files')
for d in ('a', 'b', 'c/sub'): os.makedirs(T + '/' + d)
for n in ('f1.txt', 'f2.txt', 'g.log'): open(T + '/' + n, 'w').write('hello world ' + n)
def inside(p):
    rp = os.path.realpath(p); return rp == T or rp.startswith(T + os.sep) or rp.startswith(H + '/.local/share/Trash')
class Outside(Exception): pass
import core, widgets as W, explorer as X, features as F, extras as XT, panels as PN, explorer_features as EF
_fj = core.FileJob.__init__
def fj(self, mode, sources, dest=None, parent=None):
    for p in list(sources) + ([dest] if dest else []):
        if not inside(p): raise Outside(p)
    _fj(self, mode, sources, dest, parent)
core.FileJob.__init__ = fj
_aj = XT.ArchiveJob.__init__
def aj(self, mode, sources, dest, fmt=None, parent=None):
    for p in list(sources) + [dest]:
        if not inside(p): raise Outside(p)
    _aj(self, mode, sources, dest, fmt, parent)
XT.ArchiveJob.__init__ = aj
from PyQt6.QtWidgets import QApplication, QMenu, QDialog
from PyQt6.QtCore import QPoint
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
shown = []
QMenu.exec = lambda self, *a: shown.append([x.text() for x in self.actions()])
TRASH_ASKED = []
def _msg(self, title, text='', *a, **k):
    # only the recoverable Recycle Bin question is answered Yes; everything else (incl.
    # permanent delete) stays No, as the fencing rule requires
    if 'to the Recycle Bin?' in text:
        TRASH_ASKED.append(text)
        return X.QMessageBox.StandardButton.Yes
    return X.QMessageBox.StandardButton.No
X.ExplorerWindow.message = _msg
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond(): break
ok = True
count = 0
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); pump(1)
sel = lambda *n: (w.select_paths([T + '/' + x for x in n]), pump(0.05))
wait = lambda c, t=8: (pump(t, c), pump(0.3))
check('listed', len(w.model.rows) == 6)
w.new_tab(('dir', T + '/a')); pump(0.4); check('tab', len(w.tabs) == 2 and w.loc == ('dir', T + '/a'))
w.switch_tab(0); w.toggle_split(); pump(0.4); p1, p2 = w.tab_of(w.active)['panes']; check('split', w.active is p2)
w.navigate(('dir', T + '/b')); pump(0.4); w._activate(p1); sel('f1.txt'); w.to_other_pane('copy'); wait(lambda: os.path.exists(T + '/b/f1.txt'))
check('copy to other pane', os.path.exists(T + '/b/f1.txt'))
check('session', len(w.session_state()['tabs']) == 2)
w.toggle_split(); w.close_tab(1); pump(0.3)
open(T + '/junk.txt', 'w').write('j'); w.reload(); pump(0.5); sel('junk.txt'); w.delete(); wait(lambda: not os.path.exists(T + '/junk.txt'))
w.navigate(('trash',)); wait(lambda: any(getattr(e, 'orig', '') == T + '/junk.txt' for e in w.model.rows))
te = [e for e in w.model.rows if getattr(e, 'orig', '') == T + '/junk.txt']; check('in bin', len(te) == 1)
w.trash_restore(te); wait(lambda: os.path.exists(T + '/junk.txt')); check('restore', os.path.exists(T + '/junk.txt'))
w.navigate(('dir', T)); pump(0.5); w.rename_entry(core.make_entry(T + '/junk.txt'), 'j2.txt'); pump(0.3)
w.undo(); wait(lambda: os.path.exists(T + '/junk.txt')); check('undo rename', os.path.exists(T + '/junk.txt'))
w.redo(); wait(lambda: os.path.exists(T + '/j2.txt')); check('redo', os.path.exists(T + '/j2.txt'))
w.reload(); pump(0.5); sel('f1.txt', 'f2.txt'); w.compress('7z'); arc = T + '/files.7z'; wait(lambda: os.path.exists(arc) and not X.JOBS, 10)
w.reload(); pump(0.5); w.select_paths([arc]); w.extract('folder'); wait(lambda: os.path.exists(T + '/files/f1.txt') and not X.JOBS, 10)
check('7z round trip', os.path.exists(T + '/files/f1.txt'), os.listdir(T))
for n in ('r1.txt', 'r2.txt'): open(T + '/' + n, 'w').write(n)
w.reload(); pump(0.5); sel('r1.txt', 'r2.txt')
PN.BatchRenameDialog.exec = lambda self: (self.base.setText('Pic'), 1)[1]; w.rename_selected(); pump(0.4)
check('batch rename', os.path.exists(T + '/Pic (1).txt') and os.path.exists(T + '/Pic (2).txt'), sorted(os.listdir(T)))
w.set_view('details'); w.navigate(('dir', T)); pump(0.5); w.model.toggle_expand(T + '/c'); wait(lambda: w.model.row_of(T + '/c/sub') >= 0)
check('expand', w.model.row_of(T + '/c/sub') >= 0)
XT.set_tags(T + '/f2.txt', ['x']); w.model.forget_tags(); check('tags', w.model.data(w.model.index(w.model.row_of(T + '/f2.txt'), 5)) == 'x')
w.pane.search_contents = True; w.navigate(('search', T, 'hello world f2')); wait(lambda: not (w.search_thread and w.search_thread.isRunning()), 5)
check('content search', any(e.name == 'f2.txt' for e in w.model.rows), [e.name for e in w.model.rows])
# This PC: typing searches HOME + every drive, no Enter (2026-11-16 user report: it only filtered the drive tiles)
open(H + '/pcneedle-home.txt', 'w').write('x'); open(T + '/c/sub/pcneedle-drive.txt', 'w').write('x')
w.pane.search_contents = False; w.navigate(X.PC); pump(0.5)
_drives = w.all_drives                                   # one sandbox drive: the real drives are never crawled
w.all_drives = lambda: [{"mount": T + '/c', "mounted": True, "letter": "D", "name": "Data", "kind": "disk", "network": False}]
w.search.setFocus(); w.search.setText('pcneedle')
wait(lambda: w.loc[0] == 'search' and w.search_thread is not None and not w.search_thread.isRunning(), 8)
check('This PC: typing searches HOME and every drive (no Enter)', w.loc == ('search', None, 'pcneedle')
      and sorted(e.name for e in w.model.rows) == ['pcneedle-drive.txt', 'pcneedle-home.txt'], (w.loc, [e.name for e in w.model.rows]))
check('search roots: one inside another is searched once', X.outer_roots(['/a', '/b', '/a/c', '/b/', '/ab']) == ['/a', '/b', '/ab'])
w.all_drives = _drives
w.search.setText(''); wait(lambda: w.loc == X.PC, 3)
check('This PC: clearing the search box goes back to This PC', w.loc == X.PC, w.loc)
w.navigate(('dir', T)); pump(0.5); w.toggle_info(); sel('f2.txt'); pump(0.5); check('info', w.info.name.text() == 'f2.txt')
w.zoom_step(1); check('zoom', w.view_mode == 'list'); w.set_view('details')
# About File Explorer dialog (nfua_common.qt.about, dark/light + typography + HiDPI)
import look as _look
from nfua_common import fonts as _nfonts
_mono_fam = _nfonts.family('mono') or 'monospace'
_orig_mode = _look.K.mode
_about_seen = []
_real_qdialog_exec = QDialog.exec
def _inspect_about(dlg):
    if isinstance(dlg, X.ExplorerAboutDialog):
        dlg.show(); pump(0.1); dlg.ensurePolished()
        dlg.title_label.ensurePolished(); dlg.keycap_labels[0].ensurePolished()
        _about_seen.append({
            'title': dlg.windowTitle(), 'hdr': dlg.title_label.text(),
            'obj': dlg.objectName(), 'dark': dlg.dark,
            'feats': len(dlg.features_list), 'keys': len(dlg.keycap_labels),
            'title_pt': dlg.title_label.font().pointSizeF(), 'title_bold': dlg.title_label.font().bold(),
            'key_fam': dlg.keycap_labels[0].font().family(),
            'has_icon': dlg.icon_label is not None and not dlg.icon_label.pixmap().isNull(),
            'has_scroll': dlg.shortcuts_scroll is not None,
            'tl_fit': dlg.title_label.width() >= dlg.title_label.sizeHint().width(),
            'cap_fit': dlg.keycap_labels[0].width() >= dlg.keycap_labels[0].sizeHint().width(),
            'no_overlap': dlg.keycap_labels[0].geometry().right() < dlg.shortcut_desc_labels[0].geometry().left(),
            'w': dlg.width(),
        })
        dlg.ok_button.click()
        return int(QDialog.DialogCode.Accepted)
    return _real_qdialog_exec(dlg)
QDialog.exec = _inspect_about
try:
    for _m, _want_dark in (('dark', True), ('light', False)):
        _look.apply(_m, app)
        w.tab_menu('?', QPoint(0, 0))
        pump(0.05)
        check(f'about ({_m}): closed dialog cleaned from look._hooks and parent',
              not any(isinstance(k, X.ExplorerAboutDialog) for k in list(_look._hooks.keys()))
              and w.findChildren(X.ExplorerAboutDialog) == [],
              (list(_look._hooks.keys()), w.findChildren(X.ExplorerAboutDialog)))
finally:
    QDialog.exec = _real_qdialog_exec
    _look.apply(_orig_mode, app)
check('about dialog opens in dark and light', len(_about_seen) == 2, _about_seen)
for _m, _s in zip(('dark', 'light'), _about_seen):
    check(f'about ({_m}): title, objectName, dark parity',
          _s['title'] == 'About File Explorer' and _s['hdr'] == 'File Explorer'
          and _s['obj'] == 'nfuaAboutDialog' and _s['dark'] is (_m == 'dark'), _s)
    check(f'about ({_m}): features and shortcuts',
          _s['feats'] >= 3 and _s['keys'] == len(X.ABOUT_SHORTCUTS) and _s['has_icon'] and _s['has_scroll'], _s)
    check(f'about ({_m}): typography and geometry without clipping',
          _s['title_pt'] > 11.0 and _s['title_bold'] and _s['key_fam'] == _mono_fam
          and _s['tl_fit'] and _s['cap_fit'] and _s['no_overlap'] and _s['w'] >= 480, _s)
QDialog.exec = lambda self: (pump(0.6), shown.append(['props'] + [l.text() for l in self.findChildren(W.QLabel)]))[0]
w.show_properties([T + '/f2.txt']); check('properties', 'MD5:' in shown[-1] and 'Rating:' in shown[-1])
for loc in [('dir', T), X.PC, X.QA, ('trash',), ('recent',), ('search', T, 'f')]:
    w.navigate(loc); pump(0.5)
    for tab in ['File', 'Home', 'Share', 'View', 'Search', 'Recycle Bin Tools']: w.tab_menu(tab, QPoint(0, 0))
    if loc[0] != 'pc':
        w._view_context(w.file_view(), QPoint(5000, 5000))
        if w.model.rows:
            w.select_paths([w.model.rows[0].path]); w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(0, 0)).center())
SPAWNED = []; _sp = core._spawn; core._spawn = lambda args, cwd=None: (SPAWNED.append(list(args)), True)[1]
_before = list(shown)                                  # the 'menus' check below counts these
core.SYSTEM_PAGE = SB + '/settings-standin'           # never the real Settings (found through the library otherwise)
open(core.SYSTEM_PAGE, 'w').write('#!/bin/sh\n'); os.chmod(core.SYSTEM_PAGE, 0o755)
want = [core.SYSTEM_PAGE, '--system']; w.navigate(X.PC); pump(0.5); w.pc.canvas.select(None) if hasattr(w.pc.canvas, 'select') else None
if os.access(core.SYSTEM_PAGE, os.X_OK):
    w.show_properties(); check('This PC: Properties / Alt+Enter with no drive selected opens the System page', SPAWNED[-1:] == [want], SPAWNED[-1:])
    for label, fn in (('background menu', lambda: w._pc_context(None, QPoint(5000, 5000))), ('ribbon Computer tab', lambda: w.tab_menu('Computer', QPoint(0, 0)))):
        fn()
    core.system_info(); check('system_info starts Settings --system', SPAWNED[-1] == want)
    shown.clear(); w._nav_context({"kind": "pc"}, QPoint(0, 0)); check('navigation pane: This PC has Properties', shown and shown[-1][-1] == 'Properties', shown[-1:])
    shown.clear(); w._nav_context({"kind": "qa"}, QPoint(0, 0)); check('navigation pane: Quick access has no Properties', shown and 'Properties' not in shown[-1], shown[-1:])
# This PC > Manage (Computer Management) only while it is installed (nfua-compmgmt, found through the library)
_cm = core.COMPMGMT; _kept = _before + list(shown)
for there in (False, True):
    core.COMPMGMT = SB + '/compmgmt-standin'
    if there: open(core.COMPMGMT, 'w').write('#!/bin/sh\n'); os.chmod(core.COMPMGMT, 0o755)
    SPAWNED.clear(); shown.clear(); w._nav_context({"kind": "pc"}, QPoint(0, 0)); nav = shown[-1]
    shown.clear(); w.tab_menu('Computer', QPoint(0, 0)); tab = shown[-1]
    check('This PC > Manage %s: navigation pane menu and Computer tab' % ('offered' if there else 'hidden without Computer Management'),
          ('Manage' in nav and 'Manage' in tab) == there and nav.index('Manage') < nav.index('Properties') if there
          else 'Manage' not in nav and 'Manage' not in tab, (nav, tab))
core.open_manage(); check('Manage starts Computer Management as its own process', SPAWNED[-1:] == [[core.COMPMGMT]], SPAWNED[-1:])
core.COMPMGMT = _cm; core.SYSTEM_PAGE = ''; shown[:0] = _kept
core._spawn = _sp
check('menus', len(shown) > 30)
check('no Choose features entry', not any('Choose features...' in m for m in shown))
X.make_spare(); check('spare', len(X.SPARE) == 1); X.open_window(cfg, ('dir', T + '/a')); pump(0.4); check('spare used', not X.SPARE)
check('all features on, no switch', not w.header.edition and all(F.on(cfg, k) for k in F.KEYS))
# ---- Recycle Bin and network shares (audit H-10): a share's bin is never looked at on the UI
# thread; a stalled share (stand-in: every look under it waits) never blocks the window; its bin
# still shows in the Recycle Bin once it answers.  Fake mount table + drive roots in the sandbox.
import threading
def _all_dirs():                                   # (an Explorer from before H-10 has no network switch)
    try: return XT.trash_dirs(network=True)
    except TypeError: return XT.trash_dirs()
_tchg = getattr(XT, 'trash_changed', lambda: None)
MNT = SB + '/mnt'; DATA = MNT + '/data'; SHARE = MNT + '/share'; UIDN = os.getuid()
for _r in (DATA, SHARE):
    os.makedirs(_r + '/.Trash-%d/files' % UIDN); os.makedirs(_r + '/.Trash-%d/info' % UIDN)
open(SHARE + '/.Trash-%d/files/onshare.txt' % UIDN, 'w').write('x')
open(SHARE + '/.Trash-%d/info/onshare.txt.trashinfo' % UIDN, 'w').write('[Trash Info]\nPath=onshare.txt\nDeletionDate=2026-11-26T10:00:00\n')
open(SB + '/mounts', 'w').write('/dev/sdz1 %s ext4 rw 0 0\nsystemd-1 %s autofs rw 0 0\n//server/share %s cifs rw 0 0\n' % (DATA, SHARE, SHARE))
_mounts, _roots, _nt = getattr(XT, 'MOUNTS', None), getattr(XT, 'DRIVE_ROOTS', None), getattr(XT, 'NET_TIMEOUT', None)
XT.MOUNTS, XT.DRIVE_ROOTS, XT.NET_TIMEOUT = SB + '/mounts', (MNT + '/',), 0.5
STALL, UI_TOUCH = threading.Event(), []
_real = {n: getattr(os, n) for n in ('stat', 'lstat', 'scandir', 'listdir', 'statvfs')}
def _stalled(name):
    real = _real[name]
    def f(path='.', *a, **k):
        if isinstance(path, str) and (path == SHARE or path.startswith(SHARE + '/')):
            if threading.current_thread() is threading.main_thread(): UI_TOUCH.append((name, path))
            STALL.wait(6)                            # a sleeping server (bounded, so an old build cannot hang the suite)
        return real(path, *a, **k)
    return f
for _n in _real: setattr(os, _n, _stalled(_n))
EF_BIN = '%s/.Trash-%d' % (SHARE, UIDN)
check('trash: the mount table gives the drive and the share (cifs = network, autofs line skipped)',
      XT._mount_points() == [(DATA, False), (SHARE, True)], XT._mount_points())
_t0 = time.time(); _d = XT.trash_dirs(); _full = w._trash_full(); w.nav_rebuild(); w.special_icon(('trash',)); _dt = time.time() - _t0
check('trash: trash_dirs() (UI thread) has the local drive\'s bin, not the share\'s', '%s/.Trash-%d' % (DATA, UIDN) in _d and EF_BIN not in _d, _d)
check('trash: bin icon state + navigation pane with a stalled share: no look at the share on the UI thread',
      not UI_TOUCH, UI_TOUCH[:3])
check('trash: ... and they return at once (%.2f s)' % _dt, _dt < 0.5, _dt)
_t0 = time.time(); _hb = []
_ths = [threading.Thread(target=lambda: _hb.append(_all_dirs())) for _ in range(2)]
for _th in _ths: _th.start()
for _th in _ths: _th.join(10)
check('trash: worker look at a stalled share gives up after NET_TIMEOUT and leaves it out',
      time.time() - _t0 < 3 and len(_hb) == 2 and all(EF_BIN not in x for x in _hb), (time.time() - _t0, _hb))
check('trash: ... one look per share at a time (no pile of stuck threads)',
      sum(t.name == 'recycle-bin-share' for t in threading.enumerate()) == 1, [t.name for t in threading.enumerate()])
_gap, _last = 0.0, time.time()
w.navigate(('trash',))
_e = time.time() + 2.5
while time.time() < _e:
    app.processEvents(); time.sleep(0.01); _now = time.time(); _gap = max(_gap, _now - _last); _last = _now
check('trash: the Recycle Bin view opens while the share is stalled; the window keeps answering', _gap < 0.5 and not UI_TOUCH, (_gap, UI_TOUCH[:3]))
STALL.set(); pump(0.3)
check('trash: once the share answers, its bin is part of the Recycle Bin (worker threads)', EF_BIN in _all_dirs(), _all_dirs())
w.reload(); wait(lambda: any(getattr(e, 'orig', '') == SHARE + '/onshare.txt' for e in w.model.rows))
check('trash: the Recycle Bin view lists the item recycled on the share (original place kept)',
      any(getattr(e, 'orig', '') == SHARE + '/onshare.txt' for e in w.model.rows), [(e.name, getattr(e, 'orig', '')) for e in w.model.rows])
_calls = []
_on = getattr(XT, 'on_trash_full_change', lambda fn: None); _on(lambda: _calls.append(1)); _on(getattr(X, 'trash_full_changed', None))
_tchg(); wait(lambda: _calls, 5)
check('trash: the shares\' part of "bin is full" is found off the UI thread and announced', _calls and w._trash_full(), (_calls, getattr(XT, '_net_full', None)))
check('trash: ... the navigation pane\'s Recycle Bin row follows', w.nav.extra.get('trash_full') is True, w.nav.extra)
check('trash: the Explorer listens for it at start', 'XT.on_trash_full_change(trash_full_changed)' in open(X.__file__).read())
os.unlink(SHARE + '/.Trash-%d/files/onshare.txt' % UIDN); _tchg(); wait(lambda: len(_calls) > 1, 5)
check('trash: emptied on the share -> announced again, bin empty', len(_calls) > 1 and not w._trash_full(), (_calls, getattr(XT, '_net_full', None)))
# extracting onto a stalled place: the free-space look runs on a worker thread with a time limit
import zipfile
STALL.clear(); _sd = T + '/stall'; os.makedirs(_sd)
with zipfile.ZipFile(T + '/z.zip', 'w') as _z: _z.writestr('inzip.txt', 'zz')
_real_sv = _real['statvfs']; _sv_ui = []
def _sv(path, *a, **k):
    if isinstance(path, str) and path.startswith(_sd):
        if threading.current_thread() is threading.main_thread(): _sv_ui.append(path)
        STALL.wait(6)
    return _real_sv(path, *a, **k)
for _n in _real: setattr(os, _n, _real[_n])
os.statvfs = _sv
_gap, _last, _e = 0.0, time.time(), time.time() + 10
w.navigate(('dir', T)); pump(0.3); w.extract_native([T + '/z.zip'], _sd, 'folder')
_found = lambda: any('inzip.txt' in fs for _r, _ds, fs in os.walk(_sd))
while time.time() < _e and not _found():
    app.processEvents(); time.sleep(0.01); _now = time.time(); _gap = max(_gap, _now - _last); _last = _now
STALL.set(); os.statvfs = _real_sv; pump(0.5)
check('extract onto a stalled place: no statvfs on the UI thread, the window keeps answering (gap %.2f s)' % _gap,
      not _sv_ui and _gap < 1.0, (_sv_ui, _gap))
check('... and the extraction still runs (free space unknown = not refused)', _found(), list(os.walk(_sd)))
XT.MOUNTS, XT.DRIVE_ROOTS, XT.NET_TIMEOUT = _mounts, _roots, _nt
getattr(XT, '_full_listeners', []).clear()
for x in list(X.WINDOWS): x.close()
pump(0.4)

# previews in memory are bounded per view (tests/thumbcache_test.py, its own throwaway HOME)
import subprocess as _sp
_tc = _sp.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'thumbcache_test.py')],
              capture_output=True, text=True, timeout=600)
check('previews in memory: bounded per view, least recently shown dropped first (%s)'
      % (_tc.stdout.strip().splitlines() or ['no output'])[-1], _tc.returncode == 0, (_tc.stdout[-1500:], _tc.stderr[-500:]))
# clean names (audit H-39: font by role, own words, brand-free slot id), the --keys tables and the start
# without an X display (exit 75, library 0.2.38), hostile names reaching a shell (terminal cd,
# service-menu actions; wave B0 E1)
# wave B2: menu look and order (M-45), its fixes (M-51, P2s, X2-X4), every window on a 1366 x 768 screen (X5)
# M3: the packaged layout (install.py --system --destdir, fresh DESTDIR + HOME; the user install unchanged)
for _t in ('cleannames_test.py', 'keys_test.py', 'displaywait_test.py', 'injection_test.py',
           'menulook_test.py', 'b2fixes_test.py', 'fit1366_test.py', 'system_stage_test.py',
           'mount_fence_test.py', 'wave_c2_test.py', 'beta1_test.py', 'folder_media_test.py',
           'wave_a4_test.py', 'appimage_test.py', 'resolve_convert_test.py', 'encrypted_drives_test.py'):
    _r = _sp.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), _t)],
                 capture_output=True, text=True, timeout=600)
    check('%s (%s)' % (_t, (_r.stdout.strip().splitlines() or ['no output'])[-1]), _r.returncode == 0,
          (_r.stdout[-1500:], _r.stderr[-500:]))
print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
shutil.rmtree(SB, ignore_errors=True); os._exit(0 if ok and not errs else 1)
