#!/usr/bin/env python3
"""Check every entry the start menu can launch, without launching anything.

For each program, jump-list action (Steam games, Chrome apps, desktop actions) and Control Panel
page it builds the exact argv the menu would run (nfua-startmenu.py build_argv) and reports:
  ERROR  - would fail: program not found, empty "" argument left from "%f", bad working dir,
           Control Panel module not installed
  WARN   - suspicious: leftover %-codes, shell parse fallback, icon falls back to the generic one
Run on a display with the session's environment (needs Qt for the icon checks).
"""
import importlib.util, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('w7', os.path.join(HERE, 'nfua-startmenu.py'))
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon

app = QApplication(sys.argv)
if QIcon.themeName().endswith('-dark'):
    QIcon.setThemeName(QIcon.themeName()[:-5])
GENERIC = QIcon.fromTheme('application-x-executable').cacheKey()

problems = []


def report(level, where, msg):
    problems.append((level, where, msg))


def program_of(argv):
    """The executable the argv will start (skips env VAR=x / options)."""
    i = 0
    if argv and os.path.basename(argv[0]) == 'env':
        i = 1
        while i < len(argv) and (argv[i].startswith('-') or re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', argv[i])):
            i += 1
    return argv[i] if i < len(argv) else None


def resolvable(prog):
    if prog is None:
        return False
    if os.path.isabs(prog):
        return os.path.isfile(prog) and os.access(prog, os.X_OK)
    return shutil.which(prog) is not None


def check_exec(where, exec_line, terminal=False, path=''):
    argv = w7.build_argv(exec_line, terminal)
    if argv[:2] == ['sh', '-c'] and 'sh -c' not in exec_line:
        report('WARN', where, f'Exec could not be parsed, falls back to sh -c: {exec_line!r}')
    prog = program_of(argv)
    if not resolvable(prog):
        report('ERROR', where, f'program not found: {prog!r}  (argv {argv})')
    if any(a == '' for a in argv):
        report('ERROR', where, f'empty argument left after removing field codes: {argv}')
    if any(re.search(r'%[a-zA-Z]', a) for a in argv):
        report('WARN', where, f'leftover %-code in argv: {argv}')
    if argv and argv[-1] == '--':
        report('ERROR', where, f'dangling "--": {argv}')
    if path and not os.path.isdir(path):
        report('WARN', where, f'working directory missing: {path} (menu falls back to home)')
    if prog == 'flatpak' and 'run' in argv:
        ref = argv[argv.index('run') + 1:]
        ref = [a for a in ref if not a.startswith('-')]
        if ref and subprocess.run(['flatpak', 'info', ref[0]], capture_output=True).returncode:
            report('ERROR', where, f'flatpak app not installed: {ref[0]}')
    return argv


def check_icon(where, name, fallback='application-x-executable'):
    ic = w7.themed_icon(name, fallback)
    if ic.isNull() or (name and ic.cacheKey() == GENERIC):
        report('WARN', where, f'icon {name!r} not found - shows the generic icon')


apps = w7.load_apps()
n_exec = 0
for fid, a in sorted(apps.items()):
    where = f'{a["name"]} ({fid})'
    check_exec(where, a['exec'], a['terminal'], a['path'])
    check_icon(where, a['icon'])
    n_exec += 1
    for name, ex, icon in a['actions']:
        act = w7.action_app(a, ex)          # an action runs with its launcher's Terminal / Path
        check_exec(f'{a["name"]} > {name}', act['exec'], act['terminal'], act['path'])
        n_exec += 1

# a settings page is usable when its plugin file exists (kcmshell6 --list only shows the main
# System Settings modules, not window-decoration or other plugins that still open fine)
import glob
known = {os.path.basename(f)[:-3] for f in glob.glob('/usr/lib/*/qt6/plugins/**/kcm_*.so', recursive=True)}
cp = w7.load_control_panel()
for a in cp:
    where = f'Control Panel > {a["name"]}'
    argv = check_exec(where, a['exec'])
    check_icon(where, a['icon'], 'preferences-system')
    mods = [x for x in argv[1:] if x.startswith('kcm_')]
    if argv and os.path.basename(argv[0]) in ('systemsettings', 'kcmshell6') and mods and known and mods[0] not in known:
        report('ERROR', where, f'settings plugin {mods[0]}.so is not installed')
    n_exec += 1

# the fixed links in the right column
# (taken from the menu itself, so they follow the desktop it runs under)
for label, argv in (('Run...', w7.CMD_RUN), ('Settings', w7.CMD_SETTINGS), ('Control Panel', w7.CMD_CONTROL), ('Uninstall a program', w7.CMD_PROGRAMS),
                    ('Open file location', w7.SHOW_ITEM('/')), ('Lock', w7.CMD_LOCK), ('Log off', w7.CMD_LOGOFF),
                    ('Switch user', w7.CMD_SWITCH),
                    ('folders', ['xdg-open'])):
    if not resolvable(argv[0]):
        report('ERROR', f'right column > {label}', f'program not found: {argv[0]}')
    if len(argv) > 1 and known and argv[1] not in known:
        report('ERROR', f'right column > {label}', f'settings plugin {argv[1]}.so is not installed')

print(f'checked {len(apps)} programs, {len(cp)} Control Panel pages, {n_exec} launch commands in total')
for level in ('ERROR', 'WARN'):
    rows = [p for p in problems if p[0] == level]
    print(f'\n{level}: {len(rows)}')
    for _, where, msg in rows:
        print(f'  {where}: {msg}')
