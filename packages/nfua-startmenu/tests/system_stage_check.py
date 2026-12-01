"""The package's staged install (NFUA OS M3, contract K1) and the user install next to it. Screenless.

- `install.py --system --destdir DIR` (nfua_common.testing.stage: python3 -I -B, a fresh empty HOME, an
  environment built from nothing) writes the package layout and nothing else: the menu in
  /usr/lib/nfua/nfua-startmenu (no tests, tools, shots, design, bin, packaging, CREDITS.txt, install.py,
  audit.py, old-name stub, git file), /usr/bin/nfua-startmenu, /usr/bin/nfua-startmenu-reload (= --restart),
  the app icon in hicolor (every size of icons/app + the SVG, byte for byte), the NFUA session's autostart
  (--restart, OnlyShowIn=XFCE;); the real /usr, /etc and the real home's install folders are unchanged;
  the layout lint is clean;
- packaging/package.toml passes the K2 check;
- the USER install is unchanged by the packaging work: install.py of the commit before it (3f55734, from
  git) and of this tree, run one after the other in the same throwaway HOME (with the old-name autostart,
  command and folders of before the rename), give the same files, links and output for --dry-run,
  install, --status, install again, --undo;
- no reference picture is shipped (design/reference/ is a repo folder the release checks skip).
   system_stage_check.py INSTALL.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

INST = os.path.realpath(sys.argv[1])
ROOT = os.path.dirname(INST)
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASE = '3f55734'            # the last commit before the packaging work (the user install's reference)
APP = '/usr/lib/nfua/nfua-startmenu'
t = Checks()                # a bare result line: tests/sandbox.sh counts the PASS / FAIL lines


def keys(path):
    out = {}
    with open(path) as f:
        for line in f:
            if '=' in line and not line.startswith('['):
                k, v = line.rstrip('\n').split('=', 1)
                out[k] = v
    return out


def repo_files():
    top = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
    if top.returncode == 0 and os.path.realpath(top.stdout.strip()) == ROOT:
        return subprocess.run(['git', '-C', ROOT, 'ls-files'], capture_output=True, text=True).stdout.split()
    out = []
    for d, dirs, names in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in ('__pycache__', '.git')]
        out += [os.path.relpath(os.path.join(d, n), ROOT) for n in names if not n.endswith('.pyc') and n != '.git']
    return out


def staged_tree():
    run = stage.run(INST)
    try:
        stage.check(t, run, arch='all', must=['/usr/bin/nfua-startmenu', '/usr/bin/nfua-startmenu-reload',
                                              APP + '/nfua-startmenu.py', APP + '/menus/startmenu.menu',
                                              APP + '/assets/slots.json',
                                              '/usr/share/icons/hicolor/scalable/apps/nfua-startmenu.svg',
                                              '/usr/share/icons/hicolor/48x48/apps/nfua-startmenu.png'],
                    autostart=['nfua-startmenu'])
        files = set(run.staged)
        skip = ('tests/', 'tools/', 'shots/', 'design/', 'bin/', 'packaging/', 'backup/')
        want = sorted(APP + '/' + f for f in repo_files() if not f.startswith(skip) and not f.endswith('.md')
                      and f not in ('install.py', 'audit.py', 'win7startmenu.py', 'CREDITS.txt', '.gitignore', 'LICENSE'))
        t.eq(sorted(f for f in files if f.startswith(APP + '/')), want,
             'the program folder = the repository\'s program files (%d)' % len(want))
        t.ok(not any('/reference/' in f or '/design/' in f for f in files), 'no reference / design picture shipped')
        icons = sorted(f for f in files if f.startswith('/usr/share/icons/'))
        src = sorted(n for n in os.listdir(os.path.join(ROOT, 'icons', 'app')) if n.startswith('nfua-startmenu'))
        t.eq(len(icons), len(src), 'every app icon file of icons/app in hicolor (%d)' % len(src))
        same = all(open(os.path.join(ROOT, 'icons', 'app', n), 'rb').read() == open(run.dest + (
            '/usr/share/icons/hicolor/scalable/apps/nfua-startmenu.svg' if n.endswith('.svg') else
            '/usr/share/icons/hicolor/%sx%s/apps/nfua-startmenu.png' % ((n.rsplit('_', 1)[1][:-4],) * 2)), 'rb').read()
            for n in src)
        t.ok(same, 'each hicolor icon is its icons/app file byte for byte, at its own size folder')
        rest = sorted(f for f in files if not f.startswith((APP + '/', '/usr/share/icons/hicolor/')))
        t.eq(rest, ['/etc/xdg/xdg-nfua/autostart/nfua-startmenu.desktop', '/usr/bin/nfua-startmenu',
                    '/usr/bin/nfua-startmenu-reload'], 'beside them only the two commands and the autostart')
        with open(run.dest + '/usr/bin/nfua-startmenu') as f:
            t.eq(f.read(), '#!/bin/sh\nexec /usr/bin/python3 %s/nfua-startmenu.py "$@"\n' % APP, 'nfua-startmenu runs the menu')
        with open(run.dest + '/usr/bin/nfua-startmenu-reload') as f:
            t.eq(f.read(), '#!/bin/sh\nexec /usr/bin/python3 %s/nfua-startmenu.py --restart "$@"\n' % APP,
                 'nfua-startmenu-reload = --restart (as bin/nfua-startmenu-reload)')
        a = keys(run.dest + '/etc/xdg/xdg-nfua/autostart/nfua-startmenu.desktop')
        t.eq((a.get('Exec'), a.get('OnlyShowIn'), a.get('NoDisplay'), a.get('Icon')),
             ('nfua-startmenu --restart', 'XFCE;', 'true', 'nfua-startmenu'),
             'autostart: --restart (the fixed user unit), OnlyShowIn=XFCE;, hidden, the app icon')
        t.eq((a.get('Name'), a.get('Comment')), ('Start menu (background)',
             'Keeps the Start menu loaded so it opens instantly (user unit nfua-startmenu)'),
             'autostart: the user install\'s name and comment (NFUA Startup lists it by them)')
        t.eq(sorted(os.listdir(run.home)), [], 'the fresh HOME stayed empty')
    finally:
        run.cleanup()


def package_toml():
    r = packaging.check_repo(ROOT)
    t.eq(r['problems'], [], 'packaging/package.toml passes the K2 check')
    pkg = (r['data'] or {}).get('package', r['data'] or {})
    t.eq((pkg.get('name'), pkg.get('architecture')), ('nfua-startmenu', 'all'), 'package nfua-startmenu, architecture all')
    deps = ' '.join(pkg.get('depends') or [])
    for d in ('python3-nfua-common', 'python3-pyqt6', 'python3-xdg'):
        t.ok(d in deps, 'Depends names %s' % d)
    stamp = re.compile(r'\d{8}-\d{6}')
    t.ok(not stamp.search(json.dumps(pkg)), '(no stamp in the package data)')


STAMP = re.compile(r'\d{8}-\d{6}')


def tree(top, roots):
    out = {}
    for d, dirs, names in os.walk(top):
        for n in sorted(names) + sorted(x for x in dirs if os.path.islink(os.path.join(d, x))):
            p = os.path.join(d, n)
            rel = STAMP.sub('<stamp>', os.path.relpath(p, top))
            if os.path.islink(p):
                v = '-> ' + os.readlink(p)
            else:
                try:
                    with open(p, encoding='utf-8') as f:
                        v = f.read()
                except (OSError, UnicodeDecodeError):
                    v = '<binary %d>' % os.path.getsize(p)
            for r in roots:
                v = v.replace(r, '<ROOT>')
            out[rel] = re.sub(r'"time": \d+', '"time": <now>', STAMP.sub('<stamp>', v))
    return out


def user_install(tree_dir, work, roots, lib_dir=None):
    home = os.path.join(work, 'home')
    if os.path.isdir(home):
        shutil.rmtree(home)
    cfg, data, bindir = os.path.join(home, '.config'), os.path.join(home, '.local', 'share'), os.path.join(home, '.local', 'bin')
    for d in (os.path.join(cfg, 'autostart'), os.path.join(cfg, 'win7startmenu'), os.path.join(data, 'win7startmenu', 'pins'),
              os.path.join(data, 'applications'), bindir):
        os.makedirs(d)
    with open(os.path.join(cfg, 'autostart', 'win7startmenu.desktop'), 'w') as f:      # before the rename, switched off
        f.write('[Desktop Entry]\nType=Application\nName=Start menu\nExec=/usr/bin/python3 /x/win7startmenu.py --daemon\nHidden=true\n')
    with open(os.path.join(cfg, 'win7startmenu', 'config.json'), 'w') as f:
        f.write('{"pinned": ["a.desktop"]}\n')
    with open(os.path.join(data, 'win7startmenu', 'pins', 'pin-1.desktop'), 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=P\nExec=true\n')
    with open(os.path.join(data, 'applications', 'net.local.' + 'win7-start-menu.desktop'), 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=Legacy\nExec=true\n')
    with open(os.path.join(bindir, 'win' + '7menu-reload'), 'w') as f:
        f.write('#!/bin/sh\necho old\n')
    run_dir = os.path.join(work, 'run')
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    env = {'PATH': '/usr/bin:/bin', 'HOME': home, 'LANG': 'C.UTF-8', 'XDG_CONFIG_HOME': cfg, 'XDG_DATA_HOME': data,
           'XDG_CACHE_HOME': os.path.join(home, '.cache'), 'XDG_RUNTIME_DIR': run_dir,
           'NFUA_COMMON': lib_dir or os.environ.get('NFUA_COMMON', '')}
    steps = []
    for args in (['--dry-run'], [], ['--status'], [], ['--undo']):
        r = subprocess.run(['/usr/bin/python3', os.path.join(tree_dir, 'install.py')] + args, env=env,
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        out = STAMP.sub('<stamp>', r.stdout)
        for x in roots:
            out = out.replace(x, '<ROOT>')
        steps.append({'args': ' '.join(args) or '(install)', 'rc': r.returncode, 'out': out, 'home': tree(home, roots)})
    return steps


def history_repo():
    """A repository that has BASE: this tree, else (the official run tests an exported copy of the commit)
    the app's main folder in the apps folder the harness names ($NFUA_SHELL_ROOT; a worktree shares its
    objects). Read only: git cat-file / archive."""
    for d in (ROOT, os.path.join(os.environ.get('NFUA_SHELL_ROOT') or '/nonexistent', 'nfua-startmenu')):
        r = subprocess.run(['git', '-C', d, 'cat-file', '-e', BASE + '^{commit}'], capture_output=True)
        if r.returncode == 0:
            return d
    return None


def _legacy_lib(work):
    """For BASE (3f55734, written before nfua_common 0.2.49 dropped installer.refuse_claude_session):
    a tiny shim forwarding that removed alias to automation.refuse so the baseline runs."""
    real_lib = os.environ.get('NFUA_COMMON', '')
    from nfua_common import installer
    if hasattr(installer, 'refuse_claude_session') or not real_lib:
        return None
    shim = os.path.join(work, 'legacy-lib')
    pkg = os.path.join(shim, 'nfua_common')
    os.makedirs(pkg, exist_ok=True)
    with open(os.path.join(pkg, '__init__.py'), 'w') as f:
        f.write('__path__.append(%r)\n' % os.path.join(real_lib, 'nfua_common'))
    with open(os.path.join(pkg, 'installer.py'), 'w') as f:
        f.write('import importlib.util as _u, os\n'
                '_s = _u.spec_from_file_location("_real_installer", os.path.join(%r, "installer.py"))\n'
                '_m = _u.module_from_spec(_s); _s.loader.exec_module(_m)\n'
                'globals().update({k: v for k, v in vars(_m).items() if not k.startswith("__")})\n'
                'from nfua_common import automation as _auto\n'
                'refuse_claude_session = _auto.refuse\n' % os.path.join(real_lib, 'nfua_common'))
    return shim


def user_install_same():
    git_dir = history_repo()
    if git_dir is None:
        t.ok(True, 'user install comparison skipped: commit %s in no repository here' % BASE)
        return
    work = tempfile.mkdtemp(prefix='startmenu-user-install-')
    try:
        old = os.path.join(work, 'old')
        os.makedirs(old)
        arch = subprocess.run(['git', '-C', git_dir, 'archive', BASE], capture_output=True, check=True).stdout
        subprocess.run(['tar', '-x', '-C', old], input=arch, check=True)
        roots = [ROOT, os.path.realpath(old), old, work]
        a = user_install(old, os.path.join(work, 'a'), roots, lib_dir=_legacy_lib(work))
        b = user_install(ROOT, os.path.join(work, 'a'), roots)
        for sa, sb in zip(a, b):
            for part in ('rc', 'out', 'home'):
                t.eq(sb[part], sa[part], 'user install %s: %s as before the packaging work' % (sa['args'], part))
        t.ok('.config/autostart/nfua-startmenu.desktop' in a[1]['home'] and a[1]['rc'] == 0,
             '(the reference install wrote its autostart)', a[1]['out'][-300:])
    finally:
        if os.path.basename(work).startswith('startmenu-user-install-'):
            shutil.rmtree(work, ignore_errors=True)


t.section(staged_tree, 'staged tree')
t.section(package_toml, 'package.toml')
t.section(user_install_same, 'user install unchanged')
sys.exit(t.finish())
