"""Checks run by tests/sandbox.sh inside the sandbox (throwaway HOME, private display and bus)."""
import glob, json, os, shutil, subprocess, sys, time

PY = os.environ['W7_PY']
HOME = os.environ['HOME']
CONF = os.path.join(HOME, '.config/nfua/startmenu/config.json')
REAL = os.environ['W7_REAL_CONF']
assert os.environ.get('REAL_HOME') and HOME != os.environ['REAL_HOME'], 'not in the sandbox (nfua_hidden)'
os.environ['NFUA_STARTMENU_STATE_FILE'] = os.path.join(os.environ['XDG_RUNTIME_DIR'], 'state')
# launchers the checks pin (copies; dry run never starts them)
os.makedirs(os.path.join(HOME, '.local/share/applications'), exist_ok=True)
src = os.path.join(os.environ['REAL_HOME'], '.local/share/applications', 'twincmd.desktop')
if os.path.exists(src):
    shutil.copy(src, os.path.join(HOME, '.local/share/applications', 'twincmd.desktop'))
# stand-in launchers (the real ones change names during the rename): Settings, Calculator, Mouse, and
# Uninstall a program (was Programs and Features until 2026-11-19: the Control Panel entry follows its Name)
STANDIN = {'nfua-settings.desktop': 'Name=Settings\nExec=true\nIcon=preferences-system\n',
           'nfua-calc.desktop': 'Name=Calculator\nExec=true\nIcon=accessories-calculator\n',
           'nfua-settings-mouse.desktop': 'Name=Mouse\nExec=%s/.local/bin/nfua-settings --mouse\nIcon=nfua-settings-mouse\n' % HOME,
           'nfua-programs.desktop': 'Name=Uninstall a program\nExec=%s/.local/bin/nfua-programs\nIcon=nfua-programs\n'
                                    'Keywords=appwiz.cpl;uninstall;programs;\n' % HOME}
for name, body in STANDIN.items():
    with open(os.path.join(HOME, '.local/share/applications', name), 'w') as f:
        f.write('[Desktop Entry]\nType=Application\n' + body)
REALS = [REAL, os.path.join(os.environ['REAL_HOME'], '.config', 'win' + '7startmenu', 'config.json')]   # new folder + the old name


def real_conf_sig():
    return [os.stat(p).st_mtime_ns if os.path.exists(p) else None for p in REALS]


real_before = real_conf_sig()
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    if cond:
        ok += 1; print('PASS', name)
    else:
        bad += 1; print('FAIL', name, info)


def cli(*a, timeout=10):
    t = time.monotonic()
    r = subprocess.run([sys.executable, PY, *a], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr, time.monotonic() - t


def status():
    rc, out, err, dt = cli('--status')
    return json.loads(out), dt


def wait_for(fn, secs=6):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.15)
    return False


# --- menu not running
st, dt = status()
check('status when not running', st['running'] is False and not st['pid'] and st['open'] is False, st)
check('status answers in < 1 s', dt < 1.0, dt)
check('status wrote no file', not os.path.exists(CONF))
check('get default hover_ms', cli('--get', 'hover_ms')[1].strip() == '50')
os.makedirs(os.path.join(HOME, 'Music'), exist_ok=True)
rc = cli('--pin', os.path.join(HOME, 'Music'))[0]
check('--pin while the menu is stopped writes the settings file', rc == 0 and len(json.load(open(CONF))['pinned']) == 6   # 5 default pins + the new one
      and cli('--is-pinned', os.path.join(HOME, 'Music'))[0] == 0, rc)
os.remove(CONF)
check('get default left_theme = follow', cli('--get', 'left_theme')[1].strip().strip('"') == 'follow')
check('status when stopped names the shell mode (pinned dark)', st.get('theme') == 'dark' and st.get('theme_which') == 'shell', st)
for args, why in ((('left_theme', 'purple'), 'theme word'), (('hover_ms', '5000'), 'range'), (('hover_ms', 'x'), 'number'),
                  (('home_max', '0'), 'range'), (('pinned', 'notjson'), 'json'), (('pinned', '["/bin/sh"]'), 'path'),
                  (('all_order', '["x"]'), 'prefix'), (('folder_order', '[]'), 'dict'), (('nokey', '1'), 'unknown key'),
                  (('width', '100'), 'width range'), (('height', '5000'), 'height range'), (('row_height', 'x'), 'row number'),
                  (('icon_size', '99'), 'icon range'), (('font_px', '3'), 'font range'), (('font_role', 'comic'), 'font role word'),
                  (('size_preset', 'giant'), 'size_preset word')):
    rc, out, err, _ = cli('--set', *args)
    check('bad --set refused (%s)' % why, rc == 1 and err.strip() and not os.path.exists(CONF), (rc, err))
check('get unknown key exits non-zero', cli('--get', 'nokey')[0] != 0)
SIZE_DEFAULTS = {'size_preset': 'normal', 'width': 407, 'right_width': 151, 'height': 490, 'row_height': 32, 'icon_size': 24, 'font_px': 13, 'font_role': 'ui'}
got = {k: json.loads(cli('--get', k)[1]) for k in SIZE_DEFAULTS}
check('size keys: defaults = the normal size preset', got == SIZE_DEFAULTS, got)
check('set hover_ms while stopped', cli('--set', 'hover_ms', '120')[0] == 0 and cli('--get', 'hover_ms')[1].strip() == '120')
check('KEY=VALUE form', cli('--set', 'home_max=9')[0] == 0 and cli('--get', 'home_max')[1].strip() == '9')
check('empty pin list accepted', cli('--set', 'pinned', '[]')[0] == 0)
check('pin without a running menu writes the file (since 2026-11-15)', cli('--pin', 'nfua-calc.desktop')[0] == 0 and
      json.load(open(CONF))['pinned'] == ['nfua-calc.desktop'])
cli('--set', 'pinned', '[]')

# --- Control Panel list (2026-11-15): Uninstall a program and Mouse, each with its own icon
r = subprocess.run([sys.executable, '-c', 'import importlib.util as u, json, sys; s = u.spec_from_file_location("w7", sys.argv[1]); '
                    'm = u.module_from_spec(s); s.loader.exec_module(m); '
                    'print(json.dumps({a["name"]: [a["exec"], a["icon"]] for a in m.load_control_panel()}))', PY],
                   capture_output=True, text=True, timeout=30)
cp = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
check('Control Panel lists Uninstall a program by its launcher Name (nfua-programs, own icon)',
      cp.get('Uninstall a program', [''])[0].endswith('nfua-programs') and cp['Uninstall a program'][1] == 'nfua-programs'
      and 'Programs and Features' not in cp, (cp, r.stderr[-300:]))
src = open(PY, encoding='utf-8').read()
# --- taskbar geometry (H-21 follow-up, 2026-11-26): only "alignment" says centred; the old "style" key is gone
r = subprocess.run([sys.executable, '-c', r'''
import importlib.util as u, json, sys
s = u.spec_from_file_location("w7", sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)
def geo(**k):
    d = {"version": 1, "edge": "bottom", "monitor": [0, 0, 3840, 2160], "workarea": [0, 0, 3840, 2068],
         "rect": [0, 2068, 3840, 92], "parts": {"start": [1868, 2068, 104, 92]}, "look": "modern", "alignment": "center"}
    d.update(k)
    return d
old = "win" + "11"
print(json.dumps([m.menu_origin(geo(), 800, 900), m.menu_origin(geo(look="classic", alignment="left"), 800, 900),
                  m.menu_origin(geo(alignment="left", style=old), 800, 900),
                  m.menu_origin(dict((k, v) for k, v in geo().items() if k != "alignment"), 800, 900)]))''', PY],
                   capture_output=True, text=True, timeout=30)
try:
    og = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    og = []
check('taskbar alignment "center" (no style key, as the taskbar writes today): menu centred on Start',
      og[:1] == [[1920 - 400, 2068 - 900]], (og, r.stderr[-300:]))
check('alignment "left": menu at Start, left edges lined up', og[1:2] == [[1868, 2068 - 900]], og)
check('an old leftover "style" key is ignored: alignment "left" wins', og[2:3] == [[1868, 2068 - 900]], og)
check('no alignment key: the classic place (left edges lined up)', og[3:4] == [[1868, 2068 - 900]], og)
check("the menu reads no 'style' key of the geometry file", "get('style')" not in src and 'get("style")' not in src)
# --- own icons (2026-11-20, M$ sweep): app icon nfua-startmenu, folder icon from the user's Folder set
here = os.path.dirname(PY)
check('no old Windows-flag icon.png, no old folder_*.png', not os.path.exists(os.path.join(here, 'icon.png'))
      and not [f for f in os.listdir(os.path.join(here, 'icons')) if f.startswith('folder_')])
for fs in ('classic', 'esports'):
    xc = os.path.join(HOME, 'explorer-%s.json' % fs)
    json.dump({'folder_icons': fs}, open(xc, 'w'))
    r = subprocess.run([sys.executable, '-c', 'import importlib.util as u, sys; s = u.spec_from_file_location("w7", sys.argv[1]); '
                        'm = u.module_from_spec(s); s.loader.exec_module(m); print(m.FOLDER_SET, m.explorer_folder_set())', PY],
                       capture_output=True, text=True, timeout=30, env=dict(os.environ, NFUA_EXPLORER_CONFIG=xc))
    check('folder icon set follows the Explorer folder_icons = %s' % fs, r.stdout.split() == [fs, fs], (r.stdout, r.stderr[-300:]))
r = subprocess.run([sys.executable, '-c', 'import importlib.util as u, sys; s = u.spec_from_file_location("w7", sys.argv[1]); '
                    'm = u.module_from_spec(s); s.loader.exec_module(m); print(m.explorer_folder_set())', PY],
                   capture_output=True, text=True, timeout=30, env=dict(os.environ, NFUA_EXPLORER_CONFIG=os.path.join(HOME, 'none.json')))
check('folder icon set: classic when the Explorer has no config', r.stdout.strip() == 'classic', r.stdout + r.stderr[-200:])
# app icon nfua-startmenu (2026-11-20): the user's chosen picture; 16-48 pixel-snapped, 64+ downscaled, SVG
ma = os.path.join(here, 'tools', 'make_app_icon.py')
r = subprocess.run([sys.executable, ma, '--check'], capture_output=True, text=True, timeout=30)
check('make_app_icon.py --check: every size + svg + SOURCE present', r.returncode == 0, r.stdout + r.stderr[-300:])
r = subprocess.run([sys.executable, '-c', r'''
import json, os, sys
from PIL import Image
here = sys.argv[1]; out = {}
srcl = open(os.path.join(here, 'icons/app/SOURCE')).read()
out['source'] = [l.split(':', 1)[1].strip() for l in srcl.splitlines() if l.startswith(('source:', 'sha256:'))]
for n in (16, 20, 24, 32, 40, 48):
    im = Image.open(os.path.join(here, 'icons/app/nfua-startmenu_%d.png' % n)).convert('RGB'); px = im.load()
    cols = sorted(set(im.getdata()))
    bg = px[0, 0]
    def runs(line):
        r, st, cur = [], None, None
        for i, c in enumerate(list(line) + [bg]):
            if c != cur:
                if cur is not None and cur != bg: r.append((st, i - 1))
                st, cur = i, c
        return r
    row = runs(px[x, n // 2] for x in range(n)); col = runs(px[n // 2, y] for y in range(n))
    out[n] = {'size': im.size, 'colours': ['#%02x%02x%02x' % c for c in cols], 'row': row, 'col': col,
              'centre': '#%02x%02x%02x' % px[n // 2, n // 2]}
print(json.dumps(out))''', here], capture_output=True, text=True, timeout=30)
try:
    ai = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    ai = {}
check('app icon SOURCE: the user\'s nfua-cyan.png with its sha256', ai.get('source') ==
      ['nfua-discord/icons-flat/nfua-cyan.png', '025f8965a0dd864e402e0a812a7163093aa1c4b9708a263a1e60201d5990dad0'], (ai.get('source'), r.stderr[-300:]))
abad = []
for n in ('16', '20', '24', '32', '40', '48'):
    a = ai.get(n) or {}
    row, col = a.get('row') or [], a.get('col') or []
    if a.get('size') != [int(n)] * 2 or a.get('colours') != ['#0e0f14', '#38bdf8', '#bae6fd']:
        abad.append('%s: size / colours %r' % (n, a)); continue
    widths = {e - s + 1 for s, e in row} | {e - s + 1 for s, e in col}
    gaps = {row[1][0] - row[0][1] - 1, row[2][0] - row[1][1] - 1}
    lead, trail = row[0][0], int(n) - 1 - row[2][1]
    if len(row) != 3 or len(col) != 3 or len(widths) != 1 or len(gaps) != 1 or abs(lead - trail) > 1 or row != col \
            or a.get('centre') != '#bae6fd':
        abad.append('%s: grid %r %r' % (n, row, col))
check('app icon 16-48: whole-pixel 3x3 grid, equal cells and gaps, centred, only the picture\'s three colours, light centre', not abad, abad)
# the user's picture, where the icon sets are found: the source roots, or the real home's Desktop (read only)
real_src = next((p for p in [os.path.join(r, 'nfua-discord/icons-flat/nfua-cyan.png')
                             for r in __import__('nfua_common.assets', fromlist=['x']).source_roots()
                             + [os.path.join(os.environ['REAL_HOME'], 'Desktop')]] if os.path.isfile(p)), '')
if os.path.isfile(real_src):
    r = subprocess.run([sys.executable, '-c', r'''
import sys
from PIL import Image
src = Image.open(sys.argv[1]).convert('RGB'); ok = []
for n in (64, 96, 128, 192, 256):
    a = Image.open(sys.argv[2] % n).convert('RGB'); b = src.resize((n, n), Image.Resampling.BOX)
    ok.append(a.tobytes() == b.tobytes())
print(all(ok))''', real_src, os.path.join(here, 'icons/app/nfua-startmenu_%d.png')], capture_output=True, text=True, timeout=60)
    check('app icon 64-256: the user\'s picture downscaled as given (dark tile kept)', r.stdout.strip() == 'True', r.stdout + r.stderr[-300:])
svg = open(os.path.join(here, 'icons/app/nfua-startmenu.svg')).read()
check('app icon SVG: tile + 9 cells in the picture\'s colours', svg.count('<rect') == 10 and '#0e0f14' in svg
      and svg.count('#38bdf8') == 8 and svg.count('#bae6fd') == 1)
# install.py in a throwaway HOME: hicolor icon in, legacy launcher backed up + removed, the autostart under
# the new name (old one backed up + removed), the old-name folders copied to ~/.config/nfua/startmenu and
# ~/.local/share/nfua/startmenu, renamed <old>.migrated-<date>, settings link old -> new; --undo puts it back
OLDN = 'win' + '7startmenu'
ih = os.path.join(HOME, 'install-home')
os.makedirs(os.path.join(ih, '.local/share/applications'), exist_ok=True)
leg = os.path.join(ih, '.local/share/applications/net.local.' + 'win' + '7-start-menu.desktop')
open(leg, 'w').write('[Desktop Entry]\nType=Application\nName=Start\nExec=true\n')
aut_old = os.path.join(ih, '.config/autostart', OLDN + '.desktop')
aut = os.path.join(ih, '.config/autostart/nfua-startmenu.desktop')
os.makedirs(os.path.dirname(aut), exist_ok=True)
open(aut_old, 'w').write('[Desktop Entry]\nType=Application\nName=Start menu (background)\nExec=python3 x.py --daemon\n')
oc, od = os.path.join(ih, '.config', OLDN), os.path.join(ih, '.local/share', OLDN)
nc, nd = os.path.join(ih, '.config/nfua/startmenu'), os.path.join(ih, '.local/share/nfua/startmenu')
os.makedirs(os.path.join(od, 'pins'))
os.makedirs(oc)
json.dump({'pinned': ['a.desktop']}, open(os.path.join(oc, 'config.json'), 'w'))
json.dump({'a.desktop': 3}, open(os.path.join(oc, 'usage.json'), 'w'))
open(os.path.join(od, 'pins', 'pin-1.desktop'), 'w').write('[Desktop Entry]\nType=Application\nName=P\nExec=true\n')
OLD_RELOAD = 'win' + '7menu-reload'
ibin = os.path.join(ih, '.local/bin')
os.makedirs(ibin, exist_ok=True)
open(os.path.join(ibin, OLD_RELOAD), 'w').write('#!/bin/bash\nexec old-reload "$@"\n')    # the coordinator's old file
os.chmod(os.path.join(ibin, OLD_RELOAD), 0o755)
os.symlink(os.path.join(here, OLDN + '.py'), os.path.join(ibin, OLDN))      # the old command: a link to the old script
ienv = {k: v for k, v in os.environ.items() if not k.startswith('XDG_DATA_HOME') and not k.startswith('XDG_CONFIG_HOME')}
ienv['HOME'] = ih
real_files = [os.path.join(os.environ['REAL_HOME'], p) for p in (
    '.local/share/applications/net.local.' + 'win' + '7-start-menu.desktop', '.local/share/icons/hicolor/256x256/apps/nfua-startmenu.png',
    '.config/autostart/' + OLDN + '.desktop', '.config/autostart/nfua-startmenu.desktop', '.config/' + OLDN, '.local/share/' + OLDN,
    '.config/nfua/startmenu', '.local/share/nfua/startmenu', '.local/bin/nfua-startmenu-reload', '.local/bin/' + OLD_RELOAD,
    '.local/bin/nfua-startmenu', '.local/bin/' + OLDN)]


def real_files_sig():
    return [(os.path.islink(p), os.lstat(p).st_mtime_ns) if os.path.lexists(p) else None for p in real_files]


real_sig = real_files_sig()
inst = os.path.join(here, 'install.py')
def ist():
    return json.loads(subprocess.run([sys.executable, inst, '--status'], capture_output=True, text=True, env=ienv, timeout=30).stdout)
r = subprocess.run([sys.executable, inst, '--dry-run'], capture_output=True, text=True, env=ienv, timeout=30)
st = ist()
check('install.py --dry-run changes nothing', r.returncode == 0 and st['icon_installed'] == 0 and st['legacy_launcher']
      and st['old_autostart'] and st['folders']['config']['old_folder'] and not st['folders']['config']['new_exists'], (r.stdout, st))
r = subprocess.run([sys.executable, inst], capture_output=True, text=True, env=ienv, timeout=60)
st = ist()
check('install.py: icon nfua-startmenu in hicolor (all sizes + svg), legacy launcher removed, one backup',
      r.returncode == 0 and st['icon_files'] == 12 and st['icon_installed'] == 12 and not st['legacy_launcher']
      and len(st['backups']) == 1 and os.path.isfile(os.path.join(ih, '.local/share/icons/hicolor/scalable/apps/nfua-startmenu.svg')),
      (r.stdout[-400:], r.stderr[-300:], st))
atxt = open(aut).read() if os.path.exists(aut) else ''
check('install.py: autostart nfua-startmenu.desktop runs nfua-startmenu.py --restart; the old-name one backed up + removed',
      st['autostart_current'] and 'nfua-startmenu.py --restart' in atxt and 'Icon=nfua-startmenu' in atxt
      and not os.path.exists(aut_old) and os.path.isfile(os.path.join(nc, 'backup', st['backups'][0], OLDN + '.desktop')), (atxt, st))
mig = sorted(n for n in os.listdir(os.path.join(ih, '.config')) if n.startswith(OLDN + '.migrated-'))
check('install.py: settings copied to ~/.config/nfua/startmenu, old folder renamed .migrated-<stamp>, no link made under the old name',
      json.load(open(os.path.join(nc, 'config.json'))) == {'pinned': ['a.desktop']} and json.load(open(os.path.join(nc, 'usage.json'))) == {'a.desktop': 3}
      and len(mig) == 1 and not os.path.lexists(oc), (mig, st['folders']))
check('install.py: pins copied to ~/.local/share/nfua/startmenu/pins, old data folder renamed, no link there',
      os.path.isfile(os.path.join(nd, 'pins', 'pin-1.desktop')) and not os.path.lexists(od)
      and len(glob.glob(od + '.migrated-*')) == 1, st['folders'])
nr, orl = os.path.join(ibin, 'nfua-startmenu-reload'), os.path.join(ibin, OLD_RELOAD)
nc_, oc_ = os.path.join(ibin, 'nfua-startmenu'), os.path.join(ibin, OLDN)
check('install.py: commands nfua-startmenu-reload (-> bin/ here) and nfua-startmenu (-> nfua-startmenu.py) linked',
      os.path.islink(nr) and os.path.realpath(nr) == os.path.realpath(os.path.join(here, 'bin', 'nfua-startmenu-reload'))
      and os.path.islink(nc_) and os.path.realpath(nc_) == os.path.realpath(os.path.join(here, 'nfua-startmenu.py'))
      and st['reload_current'] and st['command_current'], (st, os.listdir(ibin)))
check('install.py: old command names that are still there are left alone (not relinked, not removed)',
      os.path.isfile(orl) and not os.path.islink(orl) and 'old-reload' in open(orl).read()
      and os.path.islink(oc_) and os.readlink(oc_) == os.path.join(here, OLDN + '.py'), os.listdir(ibin))
rc_ = subprocess.run([nc_, '--status'], capture_output=True, text=True, env=dict(ienv, NFUA_STARTMENU_SERVER=os.path.join(ih, 'none.sock')), timeout=30)
check('the command nfua-startmenu runs the menu (--status through the link)',
      rc_.returncode == 0 and json.loads(rc_.stdout or '{}').get('running') is False, (rc_.stdout[:200], rc_.stderr[-300:]))
rs = open(os.path.join(here, 'bin', 'nfua-startmenu-reload')).read()
check('reload command runs nfua-startmenu.py --restart next to itself (follows its link), valid bash',
      '"$here/../nfua-startmenu.py" --restart' in rs and 'realpath' in rs
      and subprocess.run(['bash', '-n', os.path.join(here, 'bin', 'nfua-startmenu-reload')]).returncode == 0
      and os.access(os.path.join(here, 'bin', 'nfua-startmenu-reload'), os.X_OK), rs)
r2 = subprocess.run([sys.executable, inst], capture_output=True, text=True, env=ienv, timeout=60)
check('install.py a second time: no change', r2.returncode == 0 and r2.stdout.strip().endswith('0 change(s)'), r2.stdout[-400:])
# the coordinator moved the old names out (wave 2b); the first install of wave 2a had backed them up
os.remove(orl); os.remove(oc_)
b2a = os.path.join(nc, 'backup', '20261121-000000')
os.makedirs(b2a)
open(os.path.join(b2a, OLD_RELOAD), 'w').write('#!/bin/bash\nexec old-reload "$@"\n')
os.symlink(os.path.join(here, OLDN + '.py'), os.path.join(b2a, OLDN))
r2 = subprocess.run([sys.executable, inst], capture_output=True, text=True, env=ienv, timeout=60)
st = ist()
check('install.py after the old names were moved out: none created again, no change, --status all current',
      r2.returncode == 0 and r2.stdout.strip().endswith('0 change(s)') and not os.path.lexists(orl) and not os.path.lexists(oc_)
      and not os.path.lexists(oc) and st['reload_current'] and st['command_current'], (r2.stdout[-400:], st))
r3 = subprocess.run([sys.executable, PY, '--get', 'pinned'], capture_output=True, text=True, env=dict(ienv, NFUA_STARTMENU_SERVER=os.path.join(ih, 'none.sock')), timeout=30)
check('menu after install: settings read from ~/.config/nfua/startmenu', 'a.desktop' in r3.stdout, (r3.stdout, r3.stderr[-300:]))
r = subprocess.run([sys.executable, inst, '--undo'], capture_output=True, text=True, env=ienv, timeout=60)
st = ist()
check('install.py --undo: icon files removed, launcher + old-name autostart restored, new autostart gone',
      r.returncode == 0 and st['icon_installed'] == 0 and st['legacy_launcher'] and 'Name=Start' in open(leg).read()
      and os.path.exists(aut_old) and '--daemon' in open(aut_old).read() and not os.path.exists(aut), (r.stdout, st))
check('install.py --undo: the old commands back from the backup (reload file, command link to the old script), new links removed',
      not os.path.lexists(nr) and not os.path.lexists(nc_) and os.path.isfile(orl) and not os.path.islink(orl)
      and 'old-reload' in open(orl).read() and os.path.islink(oc_) and os.readlink(oc_) == os.path.join(here, OLDN + '.py'), r.stdout)
check('install.py --undo: old folders back (.migrated renamed back)',
      os.path.isdir(oc) and not os.path.islink(oc) and os.path.isfile(os.path.join(oc, 'config.json'))
      and os.path.isdir(os.path.join(od, 'pins')) and not glob.glob(oc + '.migrated-*') and not glob.glob(od + '.migrated-*'), r.stdout)
r = subprocess.run([sys.executable, inst], capture_output=True, text=True, env=ienv, timeout=60)
check('install.py again after --undo: autostart and new commands back, old folder renamed again, no old name relinked',
      r.returncode == 0 and not os.path.lexists(oc) and glob.glob(oc + '.migrated-*') and os.path.exists(aut) and not os.path.exists(aut_old)
      and os.path.islink(nr) and os.path.islink(nc_) and os.path.isfile(orl) and not os.path.islink(orl), r.stdout[-400:])
# the automation-session gate (audit H-03): install and --undo call nfua_common.automation.refuse()
# before any change; --status / --dry-run do not. A stand-in library records the call and refuses (exit 3), so
# no real home is ever needed here (the real library refuses only on the real home).
stub = os.path.join(HOME, 'gate-stub')
os.makedirs(os.path.join(stub, 'nfua_common'))
with open(os.path.join(stub, 'nfua_common', '__init__.py'), 'w') as f:
    f.write('__path__.append(%r)\n' % os.path.join(os.environ['NFUA_COMMON'], 'nfua_common'))   # every other module: the real one
with open(os.path.join(stub, 'nfua_common', 'automation.py'), 'w') as f:
    f.write('import os, sys, importlib.util as _u\n'
            '_s = _u.spec_from_file_location("_real_automation", os.path.join(%r, "automation.py"))\n'
            '_m = _u.module_from_spec(_s); _s.loader.exec_module(_m)\n'
            'globals().update({k: v for k, v in vars(_m).items() if not k.startswith("__")})\n'
            'def refuse(app="install.py", environ=None, **kw):\n' % os.path.join(os.environ['NFUA_COMMON'], 'nfua_common'))
    f.write(
            '    open(os.environ["GATE_LOG"], "a").write(app + "\\n")\n'
            '    print(app + ": stand-in refusal", file=sys.stderr)\n'
            '    raise SystemExit(3)\n')
gh = os.path.join(HOME, 'gate-home')
os.makedirs(os.path.join(gh, '.config', OLDN))
json.dump({'pinned': ['g.desktop']}, open(os.path.join(gh, '.config', OLDN, 'config.json'), 'w'))
glog = os.path.join(HOME, 'gate.log')
genv = dict(ienv, HOME=gh, NFUA_COMMON=stub, GATE_LOG=glog)
genv.pop('WIN10COMMON', None)


def gate_tree():
    return sorted((os.path.relpath(os.path.join(d, n), gh), os.lstat(os.path.join(d, n)).st_mtime_ns)
                  for d, ds, fs in os.walk(gh) for n in ds + fs)


g0 = gate_tree()
rs_ = [subprocess.run([sys.executable, inst] + a, capture_output=True, text=True, env=genv, timeout=60) for a in ([], ['--undo'])]
glines = open(glog).read().split() if os.path.exists(glog) else []
check('automation-session gate: install and --undo call automation.refuse() first: exit 3, nothing in the home changed',
      [r.returncode for r in rs_] == [3, 3] and glines == ['install.py', 'install.py'] and gate_tree() == g0,
      ([(r.returncode, r.stdout[-300:], r.stderr[-300:]) for r in rs_], glines))
rs_ = [subprocess.run([sys.executable, inst] + a, capture_output=True, text=True, env=genv, timeout=60) for a in (['--status'], ['--dry-run'], ['--undo', '--dry-run'])]
check('automation-session gate: --status, --dry-run and --undo --dry-run stay open (exit 0, no gate call, nothing changed)',
      [r.returncode for r in rs_] == [0, 0, 0] and (open(glog).read().split() if os.path.exists(glog) else []) == glines
      and gate_tree() == g0, [(r.returncode, r.stderr[-300:]) for r in rs_])
check('install.py tests left the real HOME alone', real_files_sig() == real_sig, real_sig)
# --- rebrand (2026-11-20): no Windows / Microsoft name in any visible All Programs folder (English, Ukrainian, every locale)
# a stand-in launcher with the new opt-in key, so the (otherwise empty in the sandbox) admin folder shows
with open(os.path.join(HOME, '.local/share/applications', 'nfua-test-admintool.desktop'), 'w') as f:
    f.write('[Desktop Entry]\nType=Application\nName=Test Admin Tool\nExec=true\nCategories=System;X-NFUA-AdministrativeTools;\n')
r = subprocess.run([sys.executable, '-c', r'''
import json, os, sys, importlib.util as u
import xdg.Menu, xdg.Locale
out = {}
for lang in ('C', 'uk_UA.UTF-8'):
    xdg.Locale.update(lang)
    root = xdg.Menu.parse(os.path.join(os.path.dirname(sys.argv[1]), 'menus', 'startmenu.menu'))
    names, members = [], {}
    def walk(m, path):
        for e in m.getEntries():
            if isinstance(e, xdg.Menu.Menu):
                names.append(path + e.getName()); walk(e, path + e.getName() + '/')
            elif isinstance(e, xdg.Menu.MenuEntry) and not path.count('/'):
                pass
            elif isinstance(e, xdg.Menu.MenuEntry):
                members.setdefault(path.rstrip('/'), []).append(e.DesktopFileID)
    walk(root, '')
    out[lang] = {'names': names, 'members': members}
s = u.spec_from_file_location('w7', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)
out['order'] = m.renamed_order(['folder:/Win' + 'dows System', 'folder:/Games', 'app:x.desktop'])
out['forder'] = m.folder_order_for({'folder_order': {'/Win' + 'dows Administrative Tools': ['a.desktop']}}, '/NFUA Administrative Tools')
out['icons'] = [m.category_icon('NFUA Administrative Tools'), m.category_icon('NFUA System'), m.category_icon('System'), m.category_icon('Settings')]
print(json.dumps(out))''', PY], capture_output=True, text=True, timeout=60)
try:
    mn = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    mn = {}
brand = ('Win' + 'dows', 'Micro' + 'soft')
for lang in ('C', 'uk_UA.UTF-8'):
    names = (mn.get(lang) or {}).get('names', [])
    check('menu folders (%s): no brand name in any visible folder name' % lang,
          names and not [n for n in names if any(b.lower() in n.lower() for b in brand)], (names, r.stderr[-300:]))
en = (mn.get('C') or {}).get('names', [])
check('menu folders: NFUA Administrative Tools and NFUA System, separate from System',
      {'NFUA Administrative Tools', 'NFUA System', 'System'} <= set(en), en)
check('menu folders (uk): Ukrainian names for the two NFUA folders',
      {'Засоби адміністрування NFUA', 'Система NFUA'} <= set((mn.get('uk_UA.UTF-8') or {}).get('names', [])), mn.get('uk_UA.UTF-8'))
check('menu: Control Panel launcher sits in NFUA System (X-NFUA-System), not in System',
      'nfua-startmenu-control-panel.desktop' in (mn.get('C') or {}).get('members', {}).get('NFUA System', [])
      and 'nfua-startmenu-control-panel.desktop' not in (mn.get('C') or {}).get('members', {}).get('System', []), mn.get('C'))
check('menu: a launcher with X-NFUA-AdministrativeTools sits in NFUA Administrative Tools, not in System',
      'nfua-test-admintool.desktop' in (mn.get('C') or {}).get('members', {}).get('NFUA Administrative Tools', [])
      and 'nfua-test-admintool.desktop' not in (mn.get('C') or {}).get('members', {}).get('System', []), mn.get('C'))
check('saved order under the old folder names follows the rename (all_order, folder_order)',
      mn.get('order') == ['folder:/NFUA System', 'folder:/Games', 'app:x.desktop'] and mn.get('forder') == ['a.desktop'], mn)
check('System, Settings, and NFUA folders keep distinct category icons', mn.get('icons') == ['catslot:nfua-administrative-tools', 'catslot:nfua-system',
      'catslot:nfua-administrative-tools', 'catslot:system'], mn.get('icons'))
mdir = os.path.join(os.path.dirname(PY), 'menus')
vis = [f + ': ' + l.strip() for d, _, fs in os.walk(mdir) for f in fs for l in open(os.path.join(d, f), encoding='utf-8')
       if (l.startswith('Name') or l.strip().startswith('<Name>')) and any(b in l for b in brand)]
os.remove(os.path.join(HOME, '.local/share/applications', 'nfua-test-admintool.desktop'))
check('menus/: no Name= or <Name> line with a brand name', not vis, vis[:5])
dir_files = sorted(os.listdir(os.path.join(mdir, 'directories')))
check('menus/directories: all category directory files carry nfua- names (no kf5-/kde-)',
      dir_files and all(f.startswith('nfua-') and f.endswith('.directory') for f in dir_files)
      and {'nfua-administrative-tools.directory', 'nfua-system.directory'} <= set(dir_files), dir_files)
# icon build script (2026-11-20): reads only this project's own sources (no other app's icons/ paths), none missing;
# the only other make_* scripts were removed with the old category sets (2026-11-19)
mk = os.path.join(os.path.dirname(PY), 'tools', 'make_category_icons.py')
r = subprocess.run([sys.executable, mk, '--check'], capture_output=True, text=True, timeout=60)
check('make_category_icons.py --check: every source and size file present', r.returncode == 0, (r.stdout + r.stderr)[-400:])
mksrc = open(mk, encoding='utf-8').read()
check('make_category_icons.py reads no other app\'s folder', 'win10explorer' not in mksrc and 'nfua-explorer' not in mksrc
      and ('~/' + 'Claude') not in mksrc and '../' not in mksrc
      and '/home/' not in mksrc, 'path found')
tools_dir = os.path.dirname(mk)
check('no other make_* icon scripts left (category / folder + app icon only)', sorted(f for f in os.listdir(tools_dir) + os.listdir(os.path.dirname(PY))
      if f.startswith('make_') and f.endswith('.py')) == ['make_app_icon.py', 'make_category_icons.py'])
check('right column row reads Uninstall a program (renamed 2026-11-19)',
      "('Uninstall a program', lambda: self.go(CMD_PROGRAMS)" in src and "('Programs and Features'," not in src)
check('Control Panel lists Mouse (nfua-settings --mouse, own icon)',
      cp.get('Mouse', [''])[0].endswith('nfua-settings --mouse') and cp['Mouse'][1] == 'nfua-settings-mouse', cp)

# --- start the resident menu
log = open(os.path.join(os.environ['XDG_RUNTIME_DIR'], 'menu.log'), 'w')
proc = subprocess.Popen([sys.executable, PY, '--daemon'], stdout=log, stderr=subprocess.STDOUT)
check('menu starts', wait_for(lambda: status()[0]['running'], 15))
st, dt = status()
check('status pid is the menu', st.get('pid') == proc.pid, st.get('pid'))
check('status running answers in < 1 s', dt < 1.0, dt)
check('look keys applied at start', st['settings']['hover_ms'] == 120 and st['settings']['home_max'] == 9, st['settings'])
check('closed after --daemon', st['open'] is False)
cli()                                                       # like a Start press
check('open after toggle', wait_for(lambda: status()[0]['open'] is True))
check('state file says open', open(os.environ['NFUA_STARTMENU_STATE_FILE']).read().strip() == 'open')
cli()
check('closed after second toggle', wait_for(lambda: status()[0]['open'] is False))

check('--pin works', cli('--pin', 'nfua-calc.desktop')[0] == 0 and
      wait_for(lambda: 'nfua-calc.desktop' in status()[0]['settings']['pinned']))
check('pin saved to the file', 'nfua-calc.desktop' in json.load(open(CONF))['pinned'])
check('look keys kept when the menu saves', json.load(open(CONF)).get('hover_ms') == 120)

# outside edit (atomic, like the Settings app would) -> the menu follows, never writes the old list back
d = json.load(open(CONF)); d['pinned'] = ['twincmd.desktop', 'nfua-settings.desktop']
tmp = CONF + '.tmp'; json.dump(d, open(tmp, 'w')); os.replace(tmp, CONF)
check('outside edit picked up', wait_for(lambda: status()[0]['settings']['pinned'] == ['twincmd.desktop', 'nfua-settings.desktop']))
cli('--unpin', 'twincmd.desktop')
check('menu change after outside edit keeps it', wait_for(lambda: json.load(open(CONF))['pinned'] == ['nfua-settings.desktop']),
      json.load(open(CONF))['pinned'])
check('--is-pinned', cli('--is-pinned', 'nfua-settings.desktop')[0] == 0 and cli('--is-pinned', 'twincmd.desktop')[0] == 1)
# pins of paths (2026-11-15; Explorer's Send to > Pin to Start menu calls these)
os.makedirs(os.path.join(HOME, 'Projects'), exist_ok=True)
open(os.path.join(HOME, 'report.txt'), 'w').write('x')
fol, doc = os.path.join(HOME, 'Projects'), os.path.join(HOME, 'report.txt')
check('--pin folder path: exit 0', cli('--pin', fol)[0] == 0)
check('--is-pinned folder path: 0', wait_for(lambda: cli('--is-pinned', fol)[0] == 0))
check('--pin document path: shown live', cli('--pin', doc)[0] == 0 and
      wait_for(lambda: len(status()[0]['settings']['pinned']) == 3), status()[0]['settings']['pinned'])
check('--pin same folder again: exit 0, not added twice', cli('--pin', fol)[0] == 0 and
      len(json.load(open(CONF))['pinned']) == 3, json.load(open(CONF))['pinned'])
check('--pin a launcher file path pins its id', cli('--pin', os.path.join(HOME, '.local/share/applications/twincmd.desktop'))[0] == 0
      and wait_for(lambda: 'twincmd.desktop' in json.load(open(CONF))['pinned']))
check('--unpin folder path', cli('--unpin', fol)[0] == 0 and wait_for(lambda: cli('--is-pinned', fol)[0] == 1))
check('--unpin by launcher id', cli('--unpin', 'twincmd.desktop')[0] == 0 and wait_for(lambda: cli('--is-pinned', 'twincmd.desktop')[0] == 1))
check('--unpin document path', cli('--unpin', doc)[0] == 0 and wait_for(lambda: cli('--is-pinned', doc)[0] == 1))
check('--pin missing path: exit 1', cli('--pin', os.path.join(HOME, 'nothing-here'))[0] == 1)
check('--pin unknown launcher id: exit 1', cli('--pin', 'no-such-app.desktop')[0] == 1)
check('--pin without argument: exit 2', cli('--pin')[0] == 2 and cli('--is-pinned')[0] == 2)
check('set pinned order while running', cli('--set', 'pinned', '["nfua-calc.desktop", "nfua-settings.desktop"]')[0] == 0 and
      wait_for(lambda: status()[0]['settings']['pinned'] == ['nfua-calc.desktop', 'nfua-settings.desktop']))
check('set hidden (un-hide) while running', cli('--set', 'hidden', '[]')[0] == 0 and
      wait_for(lambda: status()[0]['settings']['hidden'] == []))
check('reset all_order', cli('--set', 'all_order', '[]')[0] == 0 and wait_for(lambda: status()[0]['settings']['all_order'] == []))
check('set hover_ms live (menu restarts itself)', cli('--set', 'hover_ms', '80')[0] == 0 and
      wait_for(lambda: (lambda st: st['running'] and st['settings']['hover_ms'] == 80)(status()[0]), 15))
check('set left_theme live', cli('--set', 'left_theme', 'black')[0] == 0 and
      wait_for(lambda: (lambda st: st['running'] and st['settings']['left_theme'] == 'black')(status()[0]), 15))
check('still one menu, same pid after restart', status()[0]['pid'] == proc.pid)
check('left_theme applied live: left_look black', wait_for(lambda: status()[0].get('left_look') == 'black'), status()[0].get('left_look'))
check('left_theme follow: left_look dark with a dark shell (2026-11-19)', cli('--set', 'left_theme', 'follow')[0] == 0 and
      wait_for(lambda: (lambda st: st.get('left_look') == 'dark' and st.get('theme') == 'dark'
                        and st.get('theme_which') == 'shell')(status()[0])), status()[0])
check('left_theme changes keep the process', status()[0]['pid'] == proc.pid)
# category icons (2026-11-19; M-118 default 'multi'): colourway multi | nfua, applied live (no restart), lists rebuilt with the new files
check('category_icons default multi in force', wait_for(lambda: (lambda st: st.get('category_icons') == 'multi'
      and '-multi_' in st.get('category_files', {}).get('games', ''))(status()[0])), status()[0].get('category_files'))
check('category_icons nfua applied live', cli('--set', 'category_icons', 'nfua')[0] == 0 and
      wait_for(lambda: (lambda st: st['settings']['category_icons'] == 'nfua' and st.get('category_icons') == 'nfua'
                        and '-nfua_' in st.get('category_files', {}).get('games', '')
                        and '-nfua_' in st.get('category_files', {}).get('nfua-system', ''))(status()[0])),
      status()[0].get('category_files'))
check('category_icons change keeps the process', status()[0]['pid'] == proc.pid)
check('category_icons bad value refused', cli('--set', 'category_icons', 'rainbow')[0] == 1)
check('category_icons back to multi', cli('--set', 'category_icons', 'multi')[0] == 0 and
      wait_for(lambda: '-multi_' in status()[0].get('category_files', {}).get('games', '')))
cli()
check('opens after the restart', wait_for(lambda: status()[0]['open'] is True))
cli()

# --- size keys (2026-11-19, NFUA Studio): several in one --set = one restart in place, new size in force
r0 = status()[0]['rect']
d = r0[2] / 407.0                                           # device px per logical px on this screen
rc = cli('--set', 'width=480', 'height=520', 'row_height=36', 'icon_size=32', 'font_px=14', 'font_role=serif')[0]
want = {'width': 480, 'height': 520, 'row_height': 36, 'icon_size': 32, 'font_px': 14, 'font_role': 'serif'}
check('multi-key size --set applied (menu restarts itself once)', rc == 0 and wait_for(
    lambda: (lambda st: st['running'] and all(st['settings'][k] == v for k, v in want.items()))(status()[0]), 15), status()[0].get('settings'))
check('size keys keep the process', status()[0]['pid'] == proc.pid)
check('menu rectangle follows width / height', wait_for(lambda: status()[0]['rect'][2:] == [round(480 * d), round(520 * d)]),
      (status()[0]['rect'], d))
check('saved_look lists the size keys', all(status()[0]['saved_look'].get(k) == v for k, v in want.items()), status()[0]['saved_look'])
cli()
check('opens with the new size', wait_for(lambda: status()[0]['open'] is True))
cli()
check('size keys back to the defaults in one --set', cli('--set', *('%s=%s' % kv for kv in SIZE_DEFAULTS.items()))[0] == 0 and
      wait_for(lambda: (lambda st: st['running'] and st['rect'][2:] == r0[2:])(status()[0]), 15), (status()[0].get('rect'), r0))

# --- new with the library move (2026-11-15): on top of the 42 checks above
d = os.environ['DISPLAY']
for spelling in (d, d + '.0'):
    r = subprocess.run([sys.executable, PY, '--status'], capture_output=True, text=True, timeout=10,
                       env=dict(os.environ, DISPLAY=spelling))
    check('DISPLAY %s reaches the menu' % spelling, json.loads(r.stdout).get('pid') == proc.pid, r.stdout[:200])
check('settings file follows XDG_CONFIG_HOME', status()[0]['config'] ==
      os.path.join(os.environ['XDG_CONFIG_HOME'], 'nfua', 'startmenu', 'config.json'), status()[0]['config'])
sys.path.insert(0, os.environ['NFUA_COMMON'])
from nfua_common import restart
restart.test_calls(clear=True)
rc = cli('--restart', timeout=30)[0]
calls = restart.test_calls()
start = [c for c in calls if c.get('op') == 'start']
check('--restart exits 0', rc == 0, rc)
check('--restart starts the fixed unit nfua-startmenu ("Start menu") with --daemon',
      len(start) == 1 and start[0]['unit'] == 'nfua-startmenu' and start[0]['argv'][-1] == '--daemon'
      and start[0]['restart_on_failure'] and start[0].get('description') == 'Start menu', calls)
stops = [c.get('unit') for c in calls if c.get('op') == 'stop']
check('--restart stops the old unit name (win7startmenu and its numbered leftovers) and frees nfua-startmenu',
      'win7startmenu' in stops and 'nfua-startmenu' in stops, calls)
check('--restart: no number and no Windows in the unit name or description',
      all(not any(ch.isdigit() for ch in c.get('unit', '')) and 'Windows' not in c.get('description', '') for c in start), start)
check('--restart: the old copy ended', wait_for(lambda: proc.poll() is not None, 5))
check('--restart: a new copy answers', wait_for(lambda: status()[0]['running'] and status()[0]['pid'] != proc.pid, 10))
cli()
check('the new copy opens and writes the state file', wait_for(lambda: open(os.environ['NFUA_STARTMENU_STATE_FILE']).read().strip() == 'open'))
cli()
cli('--quit')
check('quit', wait_for(lambda: status()[0]['running'] is False))
try:
    proc.wait(5)
except subprocess.TimeoutExpired:
    proc.kill()
log.close()
# Qt's own platform-theme line about the desktop portal (blocked on the harness's private bus) is not the menu's
errors = [l for l in open(log.name) if ('Traceback' in l or 'Error' in l) and not l.startswith('qt.qpa.theme')]
check('no tracebacks in the menu log', not errors, ''.join(open(log.name).readlines()[-40:]) if errors else '')
# category icons at 1x / 1.25x / 1.5x / 2x: exact files, drawn 1:1 (tests/caticons_inner.py)
for sc in ('1', '1.25', '1.5', '2'):
    env = {k: v for k, v in os.environ.items() if k not in ('QT_SCALE_FACTOR', 'QT_SCREEN_SCALE_FACTORS', 'QT_AUTO_SCREEN_SCALE_FACTOR')}
    env.update(QT_SCREEN_SCALE_FACTORS=sc, QT_SCALE_FACTOR_ROUNDING_POLICY='PassThrough', QT_ENABLE_HIGHDPI_SCALING='1', W7_SCALE=sc)
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(PY), 'tests', 'caticons_inner.py')],
                       capture_output=True, text=True, env=env, timeout=240)
    lines = [l for l in r.stdout.splitlines() if l.startswith(('PASS ', 'FAIL '))]
    for l in lines:
        check(l[5:].split(' [')[0] if l.startswith('PASS') else l[5:], l.startswith('PASS'))
    check('category icon check at scale %s ran' % sc, r.returncode == 0 and len(lines) >= 25, r.stderr[-800:])
# launches go into their own scope (stand-in systemd-run, private runtime folder)
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(PY), 'tests', 'launch_scope_inner.py')],
                   capture_output=True, text=True, timeout=60)
lines = [l for l in r.stdout.splitlines() if l.startswith(('PASS ', 'FAIL '))]
for l in lines:
    check(l[5:], l.startswith('PASS'))
check('launch scope checks ran', r.returncode == 0 and len(lines) == 6, (r.stdout[-400:], r.stderr[-800:]))
# NFUA rename, phase 4 wave 1: new script / socket / state / folders, the old names still served (tests/rename_inner.py)
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(PY), 'tests', 'rename_inner.py')],
                   capture_output=True, text=True, timeout=240)
lines = [l for l in r.stdout.splitlines() if l.startswith(('PASS ', 'FAIL '))]
for l in lines:
    check(l[5:].split(' (')[0] if l.startswith('PASS') else l[5:], l.startswith('PASS'))
check('rename checks ran', r.returncode == 0 and len(lines) >= 14, (r.stdout[-600:], r.stderr[-800:]))
# renamed launchers: pins / usage counts follow an app's old launcher id to its new one (tests/launcher_ids_inner.py)
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(PY), 'tests', 'launcher_ids_inner.py')],
                   capture_output=True, text=True, timeout=180)
lines = [l for l in r.stdout.splitlines() if l.startswith(('PASS ', 'FAIL '))]
for l in lines:
    check(l[5:].split(' (')[0] if l.startswith('PASS') else l[5:], l.startswith('PASS'))
check('launcher id checks ran', r.returncode == 0 and len(lines) == 20, (r.stdout[-600:], r.stderr[-800:]))
check('real config untouched (new folder and old name)', real_conf_sig() == real_before, (real_conf_sig(), real_before))
print(f'{ok} passed, {bad} failed', flush=True)     # the result line the library's nfua_count wants (0.1.27)
sys.exit(1 if bad else 0)
