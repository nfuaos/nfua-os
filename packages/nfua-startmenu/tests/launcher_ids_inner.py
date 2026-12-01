"""Renamed launchers (Explorer rebrand 2b, 2026-11-20): saved pins / usage counts naming
win10explorer*.desktop switch to nfua-explorer*.desktop once the new launcher is installed.
Run by tests/sandbox_inner.py inside the harness (throwaway HOME); everything here lives in its own
temp folder (XDG_DATA_HOME / XDG_CONFIG_HOME), the real files are never read."""
import json, os, shutil, subprocess, sys, tempfile, time

PY = os.environ['W7_PY']
assert os.environ.get('REAL_HOME') and os.environ['HOME'] != os.environ['REAL_HOME'], 'not in the sandbox (nfua_hidden)'
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    if cond:
        ok += 1; print('PASS', name, flush=True)
    else:
        bad += 1; print('FAIL', name, info, flush=True)


ROOT = tempfile.mkdtemp(prefix='w7m-ids.', dir=os.environ['HOME'])
DATA, CONFH = os.path.join(ROOT, 'data'), os.path.join(ROOT, 'config')
APPS = os.path.join(DATA, 'applications')
CONF = os.path.join(CONFH, 'nfua', 'startmenu', 'config.json')
USAGE = os.path.join(CONFH, 'nfua', 'startmenu', 'usage.json')


def launcher(name, nodisplay=False):
    os.makedirs(APPS, exist_ok=True)
    with open(os.path.join(APPS, name), 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=%s\nExec=true\n%s' % (name, 'NoDisplay=true\n' if nodisplay else ''))


def reset(files):
    shutil.rmtree(APPS, ignore_errors=True)
    for n, nd in files:
        launcher(n, nd)


def env():
    e = dict(os.environ, XDG_DATA_HOME=DATA, XDG_CONFIG_HOME=CONFH, NFUA_STARTMENU_DRYRUN='1', NFUA_STARTMENU_SAVE='1')
    e.pop('NFUA_STARTMENU_CONFIG', None)
    return e


# ---- the pure mapping (module loaded in a child with this folder's XDG dirs)
PURE = r'''
import json, os, sys, types, importlib.util as u
s = u.spec_from_file_location('w7', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)
apps, case = sys.argv[2], sys.argv[3]
def put(n, nd=False):
    os.makedirs(apps, exist_ok=True)
    open(os.path.join(apps, n), 'w').write('[Desktop Entry]\nType=Application\nName=x\nExec=true\n' + ('NoDisplay=true\n' if nd else ''))
def rm(n):
    p = os.path.join(apps, n)
    os.path.exists(p) and os.remove(p)
out = {}
def run(conf, use):
    a = m.migrate_launcher_ids(conf, use); b = m.migrate_launcher_ids(conf, use)
    return {'conf': conf, 'use': use, 'first': list(a), 'second': list(b)}
for n in ('a.desktop', 'b.desktop'):
    put(n)
put('win10explorer.desktop'); put('win10explorer-this-pc.desktop')
pins = ['a.desktop', 'win10explorer.desktop', 'b.desktop']
use = {'win10explorer.desktop': 3, 'nfua-explorer.desktop': 2, 'win10explorer-this-pc.desktop': 1, 'a.desktop': 7}
out['absent'] = run({'pinned': list(pins)}, {k: v for k, v in use.items() if not k.startswith('nfua-')})   # before 2b: old ids only
put('nfua-explorer.desktop'); put('nfua-explorer-this-pc.desktop')
put('win10explorer.desktop', True); put('win10explorer-this-pc.desktop', True)     # old ids = hidden aliases now
out['present'] = run({'pinned': list(pins), 'hidden': ['win10explorer-this-pc.desktop'],
                      'all_order': ['folder:/Games', 'app:win10explorer.desktop'],
                      'folder_order': {'/NFUA System': ['win10explorer.desktop', 'b.desktop']}}, dict(use))
# ids that no longer exist anywhere: the menu's own launcher by its old name, an old This PC id
out['stale'] = run({'pinned': []}, {'win' + '7startmenu-control-panel.desktop': 4, 'win' + '10explorer-this-pc.desktop': 1,
                                    'nfua-explorer-this-pc.desktop': 2})
out['both_pinned'] = run({'pinned': ['nfua-explorer.desktop', 'a.desktop', 'win10explorer.desktop']}, {})
out['pinned_default'] = [m.current_launcher_id(i) for i in m.PINNED_DEFAULT]
out['variants'] = [m.launcher_variants('nfua-explorer.desktop'), m.launcher_variants('win10explorer.desktop'), m.launcher_variants('a.desktop')]
rm('nfua-explorer.desktop'); rm('nfua-explorer-this-pc.desktop')
put('win10explorer.desktop'); put('win10explorer-this-pc.desktop')                     # rename undone
out['undo'] = run({'pinned': ['a.desktop', 'nfua-explorer.desktop']}, {'nfua-explorer.desktop': 4})
# the library's folder rows name the families of launchers named like their app (Calculator), and of
# <app>-<part> launchers (Settings' Mouse page)
put('win10calc.desktop'); put('nfua-calc.desktop'); put('win10settings-mouse.desktop'); put('nfua-settings-mouse.desktop')
out['library'] = run({'pinned': ['win10calc.desktop', 'win10settings-mouse.desktop']}, {'win10calc.desktop': 2})
out['part_variants'] = m.launcher_variants('nfua-settings-mouse.desktop')
print(json.dumps(out))
'''
r = subprocess.run([sys.executable, '-c', PURE, PY, APPS, ''], capture_output=True, text=True, env=env(), timeout=60)
try:
    o = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    o = {}
    check('mapping child ran', False, r.stderr[-1200:])
if o:
    a = o['absent']
    check('old pin, new launcher absent: pin and counts unchanged, nothing to save',
          a['conf']['pinned'] == ['a.desktop', 'win10explorer.desktop', 'b.desktop'] and a['first'] == [False, False]
          and a['use']['win10explorer.desktop'] == 3, a)
    p = o['present']
    check('old pin, new launcher present: switched in the same position',
          p['conf']['pinned'] == ['a.desktop', 'nfua-explorer.desktop', 'b.desktop'] and p['first'][0] is True, p)
    check('counts under both ids added together (3 + 2), This PC moved, others untouched',
          p['use'] == {'nfua-explorer.desktop': 5, 'nfua-explorer-this-pc.desktop': 1, 'a.desktop': 7} and p['first'][1] is True, p['use'])
    check('hidden, all_order and folder_order follow the rename',
          p['conf']['hidden'] == ['nfua-explorer-this-pc.desktop'] and p['conf']['all_order'] == ['folder:/Games', 'app:nfua-explorer.desktop']
          and p['conf']['folder_order'] == {'/NFUA System': ['nfua-explorer.desktop', 'b.desktop']}, p['conf'])
    check('a second run changes nothing', p['second'] == [False, False] and a['second'] == [False, False]
          and o['both_pinned']['second'] == [False, False], (p['second'], a['second']))
    sm = o['stale']
    check('usage of ids that no longer exist mapped once: own launcher -> nfua-startmenu-control-panel, old This PC id added to the new one',
          sm['use'] == {'nfua-startmenu-control-panel.desktop': 4, 'nfua-explorer-this-pc.desktop': 3}
          and sm['first'] == [False, True] and sm['second'] == [False, False], sm)
    check('old and new both pinned: one pin left, at the first one\'s place',
          o['both_pinned']['conf']['pinned'] == ['nfua-explorer.desktop', 'a.desktop'], o['both_pinned'])
    check('default pins use the new Explorer id once it is installed',
          o['pinned_default'][0] == 'nfua-explorer.desktop', o['pinned_default'])
    check('lookups find either name (new first)', o['variants'] == [['nfua-explorer.desktop', 'win10explorer.desktop'],
          ['win10explorer.desktop', 'nfua-explorer.desktop'], ['a.desktop']], o['variants'])
    u_ = o['undo']
    check('after an undo of the rename (new id gone) a new id maps back to the old one',
          u_['conf']['pinned'] == ['a.desktop', 'win10explorer.desktop'] and u_['use'] == {'win10explorer.desktop': 4}, u_)
    lb = o['library']
    check('families from the library tables: an app-named launcher and an <app>-<part> one',
          lb['conf']['pinned'] == ['nfua-calc.desktop', 'nfua-settings-mouse.desktop'] and lb['use'] == {'nfua-calc.desktop': 2}
          and o['part_variants'] == ['nfua-settings-mouse.desktop', 'win10settings-mouse.desktop'], (lb, o['part_variants']))


# ---- Task Manager (2026-11-20): win10taskmgr.desktop -> nfua-taskmgr.desktop; All Programs shows one of the two, never both
TREE = r"""
import json, os, sys, types, importlib.util as u
s = u.spec_from_file_location('w7', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)
apps = sys.argv[2]
def put(n, nd=False):
    os.makedirs(apps, exist_ok=True)
    open(os.path.join(apps, n), 'w').write('[Desktop Entry]\nType=Application\nName=Task Manager\nExec=true\nCategories=X-NFUA-System;\n' + ('NoDisplay=true\n' if nd else ''))
def rm(n):
    p = os.path.join(apps, n)
    os.path.exists(p) and os.remove(p)
def shown():
    a = m.load_apps()
    folders, _ = m.StartMenu.menu_categories(types.SimpleNamespace(apps=a))
    out = {}
    def walk(fs, path):
        for name, _i, sub, loose in fs:
            ids = [x['id'] for x in loose if 'taskmgr' in x['id']]
            if ids:
                out[path + name] = ids
            walk(sub, path + name + '/')
    walk(folders, '')
    return {'tree': out, 'apps': sorted(i for i in a if 'taskmgr' in i)}
o = {}
put('win10taskmgr.desktop'); o['old_only'] = shown()
put('nfua-taskmgr.desktop'); o['both_visible'] = shown()
put('win10taskmgr.desktop', True); o['old_hidden'] = shown()
rm('nfua-taskmgr.desktop'); put('win10taskmgr.desktop'); put('win10taskmgr.desktop')
put('nfua-taskmgr.desktop'); put('win10taskmgr.desktop', True)
conf, use = {'pinned': ['win10taskmgr.desktop', 'x.desktop']}, {'win10taskmgr.desktop': 4, 'nfua-taskmgr.desktop': 1}
o['map'] = [m.migrate_launcher_ids(conf, use), conf, use, m.migrate_launcher_ids(conf, use)]
print(json.dumps(o))
"""
TH = os.path.join(ROOT, 'treehome')
TAPPS = os.path.join(TH, '.local', 'share', 'applications')
r = subprocess.run([sys.executable, '-c', TREE, PY, TAPPS], capture_output=True, text=True, timeout=60,
                   env=dict(env(), HOME=TH, XDG_DATA_HOME=os.path.join(TH, '.local', 'share'), XDG_CONFIG_HOME=os.path.join(TH, '.config')))
try:
    t = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    t = {}
    check('task manager child ran', False, r.stderr[-1200:])
if t:
    def folders_with(case, fid):
        return sorted(k for k, v in t[case]['tree'].items() if fid in v)
    want = ['NFUA System']     # Task Manager sits only there (System and Utilities exclude both ids)
    check('Task Manager: only the old launcher installed -> the old one in its folders',
          folders_with('old_only', 'win10taskmgr.desktop') == want and not folders_with('old_only', 'nfua-taskmgr.desktop'), t['old_only'])
    check('Task Manager: new installed, old hidden -> only the new one, same folders',
          folders_with('old_hidden', 'nfua-taskmgr.desktop') == want and not folders_with('old_hidden', 'win10taskmgr.desktop')
          and t['old_hidden']['apps'] == ['nfua-taskmgr.desktop'], t['old_hidden'])
    check('Task Manager: both still visible -> only the new one (never both, also in the program list)',
          folders_with('both_visible', 'nfua-taskmgr.desktop') == want and not folders_with('both_visible', 'win10taskmgr.desktop')
          and t['both_visible']['apps'] == ['nfua-taskmgr.desktop'], t['both_visible'])
    first, conf, use, second = t['map']
    check('Task Manager: pin switched in place, counts added (4 + 1), second run unchanged',
          conf['pinned'] == ['nfua-taskmgr.desktop', 'x.desktop'] and use == {'nfua-taskmgr.desktop': 5}
          and first == [True, True] and second == [False, False], t['map'])


# ---- the real menu: config.json + usage.json migrated by the running menu, each saved once
SOCK = os.path.join(os.environ['XDG_RUNTIME_DIR'], 'w7m-ids.sock')


def menu(*a, timeout=10):
    return subprocess.run([sys.executable, PY, *a], capture_output=True, text=True, timeout=timeout,
                          env=dict(env(), NFUA_STARTMENU_SERVER=SOCK))


def running():
    try:
        return json.loads(menu('--status').stdout)['running']
    except Exception:
        return False


def wait_for(fn, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.15)
    return False


def session():
    """Start the menu, open and close it once (the home page is built), quit it."""
    log = open(os.path.join(ROOT, 'menu.log'), 'a')
    p = subprocess.Popen([sys.executable, PY, '--daemon'], stdout=log, stderr=subprocess.STDOUT,
                         env=dict(env(), NFUA_STARTMENU_SERVER=SOCK))
    up = wait_for(running, 15)
    menu(); time.sleep(0.6); menu(); time.sleep(0.3)
    menu('--quit')
    try:
        p.wait(8)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait()
    log.close()
    return up


def write_saved():
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    json.dump({'pinned': ['a.desktop', 'win10explorer.desktop', 'b.desktop'], 'hidden': []}, open(CONF, 'w'))
    json.dump({'win10explorer.desktop': 3, 'a.desktop': 1}, open(USAGE, 'w'))


def sig():
    return [(os.stat(p).st_mtime_ns, open(p).read()) for p in (CONF, USAGE)]


reset([('a.desktop', False), ('b.desktop', False), ('win10explorer.desktop', False)])
write_saved()
before = sig()
up = session()
check('menu: new launcher absent -> config.json and usage.json untouched', up and sig() == before,
      (up, sig(), open(os.path.join(ROOT, 'menu.log')).read()[-600:]))
reset([('a.desktop', False), ('b.desktop', False), ('win10explorer.desktop', True), ('nfua-explorer.desktop', False)])
json.dump({'win10explorer.desktop': 3, 'nfua-explorer.desktop': 2, 'a.desktop': 1}, open(USAGE, 'w'))   # counts under both ids
up = session()
c, us = json.load(open(CONF)), json.load(open(USAGE))
check('menu: new launcher present -> pin switched in place, saved',
      up and c.get('pinned') == ['a.desktop', 'nfua-explorer.desktop', 'b.desktop'], (up, c))
check('menu: usage counts merged (3 + 2 = 5) and saved', us == {'nfua-explorer.desktop': 5, 'a.desktop': 1}, us)
after = sig()
up = session()
check('menu: a second run changes neither file', up and sig() == after, (sig(), after))
errors = [l for l in open(os.path.join(ROOT, 'menu.log')) if 'Traceback' in l]
check('menu: no tracebacks', not errors, open(os.path.join(ROOT, 'menu.log')).read()[-1500:] if errors else '')
if ROOT.startswith(os.path.join(os.environ['HOME'], 'w7m-ids.')):
    shutil.rmtree(ROOT, ignore_errors=True)
print(f'{ok} passed, {bad} failed', flush=True)
sys.exit(1 if bad else 0)
