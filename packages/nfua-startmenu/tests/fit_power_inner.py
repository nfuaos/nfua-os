"""Runs inside nfua_hidden on a 1366 x 768 screen at 125 % (tests/sandbox.sh; Wave A 2026-11-27):

1. the power button: key power_button (shutdown | restart | sleep | lock | logoff), default shutdown
   (was a fixed Restart), a saved value wins, a bad hand edit counts as the default; the main button
   shows the chosen action and runs it, the arrow submenu lists the other four (a line after
   Lock / Log off); --set applies it live (same pid, no restart);
2. the menu height clamps to the work area: 1366 x 768 at 125 % with a 48 px bar leaves 566 logical px;
   a saved height of 1400 opens as a 566 px menu that ends on the bar's top edge (no overlap, top on
   screen), a lower work area later (the taskbar's geometry file changed) makes the resident menu fit
   again on the next open, a higher one gives the saved height back (up to what fits).
   fit_power_inner.py MENU.py"""
import importlib.util, io, json, os, re, subprocess, sys, time, contextlib

F = sys.argv[1]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
S = float(os.environ['QT_SCREEN_SCALE_FACTORS'])
W = os.environ.get('W', HOME)
GEO = os.path.join(W, 'geometry-fit.json')
CONF = os.path.join(HOME, '.config', 'nfua', 'startmenu', 'config.json')
os.environ['NFUA_STARTMENU_DRYRUN'] = '1'
os.environ['QT_NO_XDG_DESKTOP_PORTAL'] = '1'
os.environ['XDG_CURRENT_DESKTOP'] = 'XFCE'
os.environ['NFUA_TASKBAR_GEOMETRY_FILE'] = GEO
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(info)), flush=True)


def qround(v):
    return int(v + 0.5) if v >= 0 else -int(-v + 0.5)


SW, SH = 1366, 768
T = qround(48 * S)                      # a 48 logical px bar: 60 screen px at 125 %


def write_geo(work_h_px):
    """A stand-in taskbar at the bottom; work_h_px = the work area's height in screen px."""
    rect = [0, work_h_px, SW, SH - work_h_px] if work_h_px < SH - T else [0, SH - T, SW, T]
    g = {'version': 1, 'pid': 1, 'scale': S, 'gtk_scale': int(S), 'monitor': [0, 0, SW, SH], 'edge': 'bottom',
         'look': 'classic', 'alignment': 'left', 'rect': rect, 'shown_rect': rect,
         'autohide': {'on': False, 'shown': True}, 'workarea': [0, 0, SW, work_h_px],
         'parts': {'start': [0, rect[1], qround(52 * S), rect[3]]}}
    tmp = GEO + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(g, f)
    os.replace(tmp, GEO)
    return g


def save_conf(d):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(d, f)
    os.replace(tmp, CONF)


write_geo(SH - T)
# ---------------------------------------------------------------- 1. in process: labels, submenu, commands
spec = importlib.util.spec_from_file_location('w7', F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
from nfua_common.testing import qt_exit  # noqa: E402
NEW = 'power_button' in w7.KEYS and hasattr(w7, 'fit_height')     # False = the code before the fix (still measured below)
check('key power_button: default shutdown, values shutdown restart sleep lock logoff',
      NEW and w7.KEYS['power_button'].default == 'shutdown'
      and w7.KEYS['power_button'].choices == ('shutdown', 'restart', 'sleep', 'lock', 'logoff'),
      vars(w7.KEYS['power_button']) if NEW else 'no key')
check('fit_height: fits -> the saved height; too high -> the work area; unknown -> saved; never below 380',
      NEW and [w7.fit_height(443, 566), w7.fit_height(1400, 566), w7.fit_height(566, 566.4), w7.fit_height(1400, None),
       w7.fit_height(1400, 300)] == [443, 566, 566, 1400, 380])
def in_process():
    from PyQt6.QtWidgets import QApplication
    app = QApplication(['nfua-startmenu'])
    w7.set_look(w7.theme.mode('shell'))
    w7.set_icon_theme()
    menu = w7.StartMenu()

    def texts(m):
        return [a.text() for a in m.actions()]


    LABEL = {'shutdown': 'Shut down', 'restart': 'Restart', 'sleep': 'Sleep', 'lock': 'Lock', 'logoff': 'Log off'}
    CMD = {'shutdown': "['systemctl', 'poweroff']", 'restart': "['systemctl', 'reboot']",
           'sleep': "['systemctl', 'suspend']", 'lock': "['loginctl', 'lock-session']",
           'logoff': "['xfce4-session-logout', '--logout', '--fast']"}
    # Wave B1 G6: Switch user (the display manager's switch, never a power_button value) heads the arrow submenu
    WANT_SUB = {'shutdown': ['Switch user', 'Lock', 'Log off', '', 'Restart', 'Sleep'],
                'restart': ['Switch user', 'Lock', 'Log off', '', 'Shut down', 'Sleep'],
                'sleep': ['Switch user', 'Lock', 'Log off', '', 'Restart', 'Shut down'],
                'lock': ['Switch user', 'Log off', '', 'Restart', 'Shut down', 'Sleep'],
                'logoff': ['Switch user', 'Lock', '', 'Restart', 'Shut down', 'Sleep']}
    SUB_CMD = dict(CMD, switch="['dm-tool', 'switch-to-greeter']")

    def ran(fn):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fn()
        return [ln[4:] for ln in buf.getvalue().splitlines() if ln.startswith('RUN ')]


    check('no saved value: the main button is Shut down and runs systemctl poweroff (not Restart)',
          menu.shut.text() == 'Shut down' and ran(menu.shut.click) == [CMD['shutdown']], (menu.shut.text(),))
    for key in ('restart', 'sleep', 'lock', 'logoff', 'shutdown'):
        save_conf({'power_button': key})
        time.sleep(0.02)
        menu.sync_conf()
        sub = menu.power_menu()
        acts = [a for a in sub.actions() if not a.isSeparator()]
        runs = [ran(a.trigger) for a in acts]
        others = [k for k in SUB_CMD if k != key]
        check('power_button %s: main button %r runs %s; arrow lists the other four %s, each runs its own command'
              % (key, LABEL[key], CMD[key], WANT_SUB[key]),
              menu.shut.text() == LABEL[key] and ran(menu.shut.click) == [CMD[key]] and texts(sub) == WANT_SUB[key]
              and sorted(r[0] for r in runs) == sorted(SUB_CMD[k] for k in others) and all(len(r) == 1 for r in runs),
              (menu.shut.text(), texts(sub), runs))
    save_conf({'power_button': 'reboot'})
    time.sleep(0.02)
    menu.sync_conf()
    check('a bad hand edit (power_button "reboot") counts as the default: Shut down', menu.shut.text() == 'Shut down',
          menu.shut.text())
    menu.close()
    menu.deleteLater()
    app.processEvents()
    del app


if NEW:
    in_process()
else:
    check('no saved value: the main button is Shut down (the code before the fix has no power_button key)', False)


# ---------------------------------------------------------------- 2. the resident menu
def run(*a, timeout=15):
    return subprocess.run([sys.executable, F, *a], capture_output=True, text=True, timeout=timeout)


def status():
    return json.loads(run('--status').stdout)


def wait_for(fn, secs=8):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def xrect(pid):
    ids = subprocess.run(['xdotool', 'search', '--onlyvisible', '--pid', str(pid)], capture_output=True,
                         text=True, timeout=5).stdout.split()
    best = None
    for wid in ids:
        out = subprocess.run(['xwininfo', '-id', wid], capture_output=True, text=True, timeout=5).stdout
        v = {k: int(n) for k, n in re.findall(r'(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)', out)}
        if len(v) == 4 and v['Width'] > 200 and v['Height'] > 200:
            best = [v['Absolute upper-left X'], v['Absolute upper-left Y'], v['Width'], v['Height']]
    return best


def open_and_measure():
    run()
    opened = wait_for(lambda: status()['open'], 8)
    time.sleep(0.5)
    st = status()
    r = xrect(st.get('pid'))
    run()
    wait_for(lambda: not status()['open'], 4)
    time.sleep(0.3)
    return opened, st, r


save_conf({'power_button': 'restart'})
log = open(W + '/fit-power.log', 'w')
mp = subprocess.Popen([sys.executable, F, '--daemon'], stdout=log, stderr=subprocess.STDOUT)
check('menu answers', wait_for(lambda: status()['running'], 15))
st = status()
pid0 = st['pid']
check('a saved power_button wins over the new default: --get gives restart, the running menu has restart',
      run('--get', 'power_button').stdout.strip() == '"restart"' and st['settings'].get('power_button') == 'restart',
      (run('--get', 'power_button').stdout, st['settings'].get('power_button')))
keys = run('--keys').stdout
check('--keys lists power_button with its values and the default shutdown',
      'power_button' in keys and all(v in keys for v in ('shutdown', 'restart', 'sleep', 'lock', 'logoff')), keys[-800:])
r = run('--set', 'power_button', 'sleep')
time.sleep(0.5)
st = status()
check('--set power_button sleep: saved, applied live (same pid, no restart)',
      r.returncode == 0 and st['pid'] == pid0 and st['settings'].get('power_button') == 'sleep'
      and json.load(open(CONF)).get('power_button') == 'sleep', (r.returncode, r.stdout, r.stderr[-300:], st.get('pid'), pid0))
r = run('--set', 'power_button', 'hibernate')
check('--set power_button hibernate: refused (exit 1), nothing saved', r.returncode == 1
      and json.load(open(CONF)).get('power_button') == 'sleep', (r.returncode, r.stderr))

work = SH - T                                           # 708 screen px = 566.4 logical
check('stand-in work area: 566 logical px at 125 %', int(work / S) == 566, work / S)
opened, st, r = open_and_measure()
check('height 490 (default normal preset) on a 566 px work area: in force 490, opens above the bar, inside the work area',
      opened and r is not None and st.get('height_in_force') == 490 and st.get('work_height') == 566
      and r[3] == qround(490 * S) and r[1] + r[3] == work and r[1] >= 0, (st.get('height_in_force'), st.get('work_height'), r))
r_ = run('--set', 'height', '1400')
check('menu back after --set height 1400 (restarts in place)', r_.returncode == 0 and wait_for(lambda: status()['running'], 15)
      and wait_for(lambda: status().get('height_in_force') == 566, 10), (r_.returncode, r_.stderr[-300:]))
opened, st, r = open_and_measure()
check('height 1400 on a 566 px work area: in force 566, the window ends on the bar\'s top edge, top on screen, '
      'never over the bar', opened and r is not None and st.get('height_in_force') == 566 and r[3] <= work
      and r[1] >= 0 and r[1] + r[3] <= work and work - (r[1] + r[3]) <= 1, (st.get('height_in_force'), r, work))
check('--get height still gives the saved 1400 (only the height in force is clamped)',
      run('--get', 'height').stdout.strip() == '1400', run('--get', 'height').stdout)
pid1 = status()['pid']
write_geo(500)                                          # the taskbar got taller: 400 logical px left
opened, st, r = open_and_measure()
check('the work area got lower while the menu runs: the next open fits it (in force 400, same pid, opened)',
      opened and r is not None and st.get('height_in_force') == 400 and st['pid'] == pid1
      and r[1] >= 0 and r[1] + r[3] <= 500, (st.get('height_in_force'), st.get('pid'), pid1, r))
opened2, st2, r2 = open_and_measure()
check('the open after that needs no new start (pid and height unchanged)',
      opened2 and st2.get('height_in_force') == 400 and st2['pid'] == pid1, (st2.get('height_in_force'), r2))
write_geo(SH - T)
opened, st, r = open_and_measure()
check('more room again: back to 566 (as much of the saved 1400 as fits), ends on the bar',
      opened and r is not None and st.get('height_in_force') == 566 and r[1] + r[3] <= work, (st.get('height_in_force'), r))
run('--set', 'height', '443')
wait_for(lambda: status()['running'] and status().get('height_in_force') == 443, 15)
run('--quit')
try:
    mp.wait(10)
except subprocess.TimeoutExpired:
    mp.kill()
text = open(W + '/fit-power.log').read()
check('no tracebacks', 'Traceback' not in text, text[-800:])
print(f'{ok} passed, {bad} failed')
qt_exit(1 if bad else 0)
