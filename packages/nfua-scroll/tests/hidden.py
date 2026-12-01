#!/usr/bin/python3
"""X tests of nfua-scroll on the private hidden screen (run by tests/all.sh through nfua_hidden).
Xvfb has no libinput driver: tests/fakedriver plays the patched driver's part (it keeps the
property and sends as many wheel clicks per notch as the property says at that moment)."""
import json, os, shlex, signal, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
W = os.environ['W']
DISP = os.environ['DISPLAY']
assert os.environ.get('NFUA_HIDDEN_DISPLAY') == DISP and DISP not in (':0', ':0.0'), 'hidden screen only'
WATCH, FRONT, FD, WIN = (os.path.join(ROOT, 'nfua-scroll-watch'), os.path.join(ROOT, 'nfua-scroll'),
                         os.path.join(HERE, 'fakedriver'), os.path.join(HERE, 'wheelwin'))
CFG = os.path.join(os.environ['XDG_CONFIG_HOME'], 'nfua', 'scroll', 'config.json')
LIB = os.environ.get('NFUA_COMMON') or os.path.join(os.path.dirname(ROOT), 'nfua-common')
sys.path.insert(0, LIB)
RT = os.environ['XDG_RUNTIME_DIR']
NUM = DISP.split(':')[1].split('.')[0]
STATUS = os.path.join(RT, 'nfua-scroll_%s.status.json' % NUM)
os.environ['NFUA_SCROLL_RUN'] = os.path.join(W, 'norun')
os.environ['NFUA_SCROLL_BACKOFF_MS'] = '1500'
passed = failed = 0
CTRL, SHIFT, ALT, SUPER, NUMLOCK = 37, 50, 64, 133, 77



def own_standins(name, workdir):
    """Pids named NAME that are this test's own stand-ins: their program lies in WORKDIR and they run on
    this test's hidden display. Never a process of another suite or of the real session."""
    out = []
    disp = os.environ.get('DISPLAY', '')
    for x in subprocess.run(['pgrep', '-x', name], capture_output=True, text=True).stdout.split():
        p = int(x)
        try:
            exe = os.path.realpath('/proc/%d/exe' % p)
            env = open('/proc/%d/environ' % p, 'rb').read().split(b'\0')
        except OSError:
            continue
        d = next((e[8:].decode() for e in env if e.startswith(b'DISPLAY=')), None)
        if exe.startswith(os.path.realpath(workdir) + '/') and d == disp:
            out.append(p)
    return out

def check(name, ok, detail=''):
    global passed, failed
    if ok:
        passed += 1; print('PASS: %s' % name)
    else:
        failed += 1; print('FAIL: %s %s' % (name, detail))
    sys.stdout.flush()


def fd(*words, timeout=300):
    return subprocess.run([FD] + [str(w) for w in words], capture_output=True, text=True, timeout=timeout).stdout.strip()


def factor():
    return fd('get')


def wait_factor(want, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if factor() == str(want):
            return True
        time.sleep(0.02)
    return False


def front(*args):
    return subprocess.run([FRONT] + list(args), capture_output=True, text=True, timeout=30)


def status():
    return json.loads(front('--status').stdout)


class Count:
    def __init__(self):
        self.p = subprocess.Popen([WIN, 'count'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.p.stdout.readline()
        fd('move=1200,780')

    def read(self):
        """(up, down, releases, with Ctrl, with Shift, other buttons) since the last read."""
        time.sleep(0.05)
        self.p.stdin.write('\n'); self.p.stdin.flush()
        return tuple(int(x) for x in self.p.stdout.readline().split())

    def close(self):
        self.p.stdin.close(); self.p.wait(5)


def window(cls):
    p = subprocess.Popen([WIN, 'class', cls], stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    return p


def close(p):
    p.kill(); p.wait()


def start(env=None, wait_status=True):
    p = subprocess.Popen([WATCH], env=dict(os.environ, **(env or {})), stderr=open(os.path.join(W, 'watch.err'), 'a'))
    end = time.monotonic() + 5
    while wait_status and time.monotonic() < end and not os.path.exists(STATUS):
        time.sleep(0.01)
    time.sleep(0.15)
    return p


def stop(p):
    p.send_signal(signal.SIGTERM)
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait()


def switches(pid):
    t = open('/proc/%d/status' % pid).read()
    return sum(int(l.split()[1]) for l in t.splitlines() if 'ctxt_switches' in l)


def main():
    cnt = Count()
    ldd = subprocess.run(['ldd', WATCH], capture_output=True, text=True).stdout
    check('helper is not linked against XTest (cannot send input)', 'libXtst' not in ldd)

    # ---- stock driver: no property
    p = start()
    st = status()
    check('stock driver (no property): running, says "driver without the property", plain wheel',
          st.get('running') is True and st.get('driver') == 'without the property' and 'plain wheel' in st.get('wheel', '')
          and 'driver without the property' in st.get('last_error', ''), str(st))
    fd('notch=50,0,4'); c = cnt.read()
    check('stock driver: the wheel works plainly (50 notches = 50 steps)', c[0] == 50, str(c))

    # ---- the patched driver appears
    fd('init')
    check('property appears (patched driver): factor 3 set at once', wait_factor(3))
    st = status()
    check('status: driver patched, factor 3, default rule, error cleared', st.get('driver') == 'patched' and st.get('factor') == 3 and
          st.get('active_rule') == 'default lines' and st.get('last_error') == '', str(st))

    # ---- exact step counts: 10 000 notches, both directions, as fast as the server takes them (while status view is open)
    sw = subprocess.Popen([FRONT, '--status', '--watch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    before = json.loads(sw.stdout.readline())
    for lines in (1, 3, 10):
        front('--set', 'lines=%d' % lines)
        ok = wait_factor(lines)
        t = time.monotonic()
        fd('notch=10000,0,4'); up = cnt.read()
        fd('notch=10000,0,5'); down = cnt.read()
        took = time.monotonic() - t
        sw.stdin.write('\n'); sw.stdin.flush()
        after = json.loads(sw.stdout.readline())
        check('%d lines: 10 000 notches up = %d steps, 10 000 down = %d steps, none lost or doubled (%.1f s)' % (lines, 10000 * lines, 10000 * lines, took),
              ok and up[0] == 10000 * lines and up[1] == 0 and down[1] == 10000 * lines and down[0] == 0 and up[2] == up[0] and down[2] == down[1],
              'up %s down %s' % (up, down))
        check('%d lines: helper counters agree while status view is open (steps out %d + %d, notches in 10 000 + 10 000)' % (lines, 10000 * lines, 10000 * lines),
              after['steps_out_up'] - before['steps_out_up'] == 10000 * lines and after['steps_out_down'] - before['steps_out_down'] == 10000 * lines
              and after['notches_in_up'] - before['notches_in_up'] == 10000 and after['notches_in_down'] - before['notches_in_down'] == 10000,
              '%s -> %s' % ({k: before[k] for k in before if 'steps' in k or 'notches' in k}, {k: after[k] for k in after if 'steps' in k or 'notches' in k}))
        before = after
    sw.stdin.close(); sw.wait(5)
    front('--set', 'lines=3'); wait_factor(3)
    fd('notch=300,100,4'); c = cnt.read()
    check('3 lines at a human rate (100 notches/s): 300 notches = 900 steps', c[0] == 900, str(c))

    # ---- per-application rules follow the ACTIVE window
    for cls, want in (('nfua-explorer', 2), ('cs2', 1), ('steam_app_730', 1), ('mpv', 1), ('Notepad', 3)):
        w = window(cls)
        ok = wait_factor(want, 6)                  # the window manager can be slow to focus under load
        st = status()
        fd('notch=20,0,5'); c = cnt.read()
        check('active window %s: %d step(s) per notch (20 notches = %d steps)' % (cls, want, 20 * want),
              ok and c[1] == 20 * want and st.get('active_class') == cls, '%s %s' % (c, st.get('active_class')))
        if cls == 'nfua-explorer':
            check('status names the active rule (%s)' % cls, st.get('active_rule') == '^nfua-explorer$=2' and st.get('factor') == 2,
                  str(st.get('active_rule')))
        close(w)
    a = window('Notepad'); wait_factor(3)
    for attempt in range(4):                               # the window manager may hand the focus back once: wait until it rests
        b = window('mpv')
        ok1 = wait_factor(1)
        time.sleep(0.6)
        if ok1 and factor() == '1' and status().get('active_class') == 'mpv':
            break
        close(b); wait_factor(3)
    fd('notch=10,0,4'); c1 = cnt.read()
    close(b)
    ok2 = wait_factor(3)
    fd('notch=10,0,4'); c2 = cnt.read()
    check('focus moves Notepad -> mpv -> Notepad: 3, then 1, then 3 again', ok1 and ok2 and c1[0] == 10 and c2[0] == 30, '%s %s' % (c1, c2))

    # ---- modifiers: once per notch (Notepad still active)
    for name, code, idx in (('Ctrl', CTRL, 3), ('Shift', SHIFT, 4), ('Alt', ALT, None), ('Win', SUPER, None)):
        fd('kd=%d' % code); ok = wait_factor(1)
        fd('notch=20,0,4'); c = cnt.read()
        fd('ku=%d' % code); ok2 = wait_factor(3)
        check('%s held: once per notch (20 notches = 20 steps%s), back to 3 on release' % (name, ', all carrying the modifier' if idx else ''),
              ok and ok2 and c[0] == 20 and (idx is None or c[idx] == 20), str(c))
    fd('notch=20,0,4'); c = cnt.read()
    check('after the modifiers: 3 again (20 notches = 60 steps, none carrying Ctrl or Shift)', c[0] == 60 and c[3] == 0 and c[4] == 0, str(c))
    lag = []
    for _ in range(100):
        t = time.monotonic(); fd('kd=%d' % CTRL)
        while factor() != '1' and time.monotonic() - t < 1:
            pass
        lag.append(time.monotonic() - t)
        fd('ku=%d' % CTRL); wait_factor(3)
    lag.sort()
    print('INFO: Ctrl press -> factor 1 seen by another client: median %.1f ms, worst %.1f ms (includes two test-tool process starts)' % (lag[50] * 1000, lag[-1] * 1000))
    fd('kd=%d' % NUMLOCK, 'ku=%d' % NUMLOCK, 'sleep=100')
    check('NumLock on is not a held modifier: still 3', factor() == '3')
    fd('kd=%d' % NUMLOCK, 'ku=%d' % NUMLOCK, 'sleep=100')
    front('--set', 'modifier_once=false'); time.sleep(0.2)
    fd('kd=%d' % CTRL, 'sleep=60', 'notch=20,0,4', 'ku=%d' % CTRL); c = cnt.read()
    check('modifier_once=false: Ctrl changes nothing (60 steps)', c[0] == 60, str(c))
    front('--set', 'modifier_once=true'); time.sleep(0.2)
    close(a)
    g = window('cs2'); wait_factor(1)
    fd('kd=%d' % CTRL, 'sleep=60', 'notch=20,0,4', 'ku=%d' % CTRL, 'sleep=60'); c = cnt.read()
    check('excluded class with Ctrl held and released: stays 1 throughout', c[0] == 20 and factor() == '1', str(c))
    close(g); wait_factor(3)

    # ---- re-plug, stock driver after an update, somebody else changing the value
    before = status()
    fd('replug')
    check('re-plug (device back with factor 1): 3 again without any action', wait_factor(3))
    fd('notch=20,0,4'); c = cnt.read()
    end = time.monotonic() + 2                  # the status file can lag behind under load: wait for the count
    while time.monotonic() < end and status().get('replugs', 0) <= before['replugs']:
        time.sleep(0.05)
    check('after the re-plug: 20 notches = 60 steps; counted in the status', c[0] == 60 and status()['replugs'] > before['replugs'],
          '%s replugs %s -> %s' % (c, before['replugs'], status().get('replugs')))
    # the order that left a re-plug uncounted (2026-11-27): the helper handles the first hierarchy change while
    # the property is missing, everything after it only once the property is back (server grab in the stand-in)
    before = status()
    fd('replug-held=300')
    ok = wait_factor(3)
    end = time.monotonic() + 2
    while time.monotonic() < end and status().get('replugs', 0) <= before['replugs']:
        time.sleep(0.05)
    time.sleep(0.3)                             # a second count would come within this
    check('re-plug whose property comes back before the helper rescans: 3 again, counted exactly once', ok and status()['replugs'] == before['replugs'] + 1,
          'replugs %s -> %s' % (before['replugs'], status().get('replugs')))
    fd('remove'); time.sleep(0.3)
    st = status()
    fd('notch=20,0,4'); c = cnt.read()
    check('property gone (stock driver came back): reported, wheel plain (20 steps)', st.get('driver') == 'without the property' and
          'driver without the property' in st.get('last_error', '') and c[0] == 20, '%s %s' % (st.get('driver'), c))
    fd('init')
    check('property back: 3 again', wait_factor(3) and status().get('driver') == 'patched')
    before = status()
    fd('set=7', 'sleep=150')
    check('another program sets the property to 7: put back to 3 and counted', factor() == '3' and status()['changed_by_others'] > before['changed_by_others'])

    # ---- settings and hooks, live
    r = front('--set', 'lines=5')
    check('--set lines=5: live', r.returncode == 0 and wait_factor(5))
    r = front('--disable')
    st = status()
    check('--disable: plain wheel at once, status says switched off', wait_factor(1) and st['settings']['enabled'] is False and st.get('active_rule') == 'switched off', str(st.get('active_rule')))
    fd('notch=20,0,4'); c = cnt.read()
    check('disabled: 20 notches = 20 steps', c[0] == 20, str(c))
    front('--enable')
    check('--enable: 5 again', wait_factor(5))
    r = front('--rules', 'add', 'Notepad', '4')
    a = window('Notepad')
    check('--rules add Notepad 4: live for the active Notepad', r.returncode == 0 and wait_factor(4) and json.loads(r.stdout)[0] == {'match': 'Notepad', 'lines': 4}, r.stdout)
    r = front('--rules', 'add', 'Notepad', 'leave')
    check('--rules add again replaces the rule (leave = 1)', wait_factor(1) and len([x for x in json.loads(r.stdout) if x['match'] == 'Notepad']) == 1, r.stdout)
    r = front('--rules', 'remove', 'Notepad')
    check('--rules remove: default again', r.returncode == 0 and wait_factor(5))
    r = front('--rules', 'remove', 'Nothing')
    check('--rules remove of an unknown rule: exit 1', r.returncode == 1)
    r = front('--rules', 'add', '((', '3')
    check('--rules add with a broken expression: exit 1, nothing changed', r.returncode == 1 and factor() == '5')
    r = front('--rules', 'add', 'x', '11')
    check('--rules add with 11 lines: exit 1', r.returncode == 1)
    r = front('--rules', 'reset')
    check('--rules reset: the three default rules', [x['match'] for x in json.loads(r.stdout)] == ['^nfua-explorer$', 'cs2|steam_app', 'mpv'], r.stdout)
    r = front('--set', 'lines=11')
    check('--set lines=11 refused (exit 1)', r.returncode == 1 and factor() == '5')
    r = front('--get', 'lines')
    check('--get lines', r.returncode == 0 and r.stdout.strip() == '5', r.stdout)
    good = open(CFG).read()
    open(CFG, 'w').write('{"lines": 9, ')
    time.sleep(0.3)
    st = status()
    check('broken settings file: reported, the settings in use stay (5)', st.get('settings_file_ok') is False and factor() == '5' and 'not valid JSON' in st.get('last_error', ''), str(st.get('last_error')))
    open(CFG + '.t', 'w').write(good); os.replace(CFG + '.t', CFG); time.sleep(0.3)
    front('--set', 'lines=3')
    check('repaired settings file is taken again', wait_factor(3) and status().get('settings_file_ok') is True)
    close(a); time.sleep(0.3)

    # ---- the helper dies in the middle of scrolling
    st = status()
    wpid = st['worker_pid']
    check('status: supervisor pid and worker pid differ', st['pid'] == p.pid and wpid != p.pid, str(st))
    stream = subprocess.Popen([FD, 'notch=600,200,4'])
    time.sleep(0.5)
    os.kill(wpid, signal.SIGKILL)                          # own process, by pid
    time.sleep(0.35)
    f_dead = factor()
    st_file = json.load(open(STATUS))
    stream.wait(30)
    c = cnt.read()
    check('worker killed in mid-scroll: factor back to 1 within 0.35 s (plain wheel)', f_dead == '1', f_dead)
    check('... scrolling went on: every notch gave 3 or 1 steps, none 0 (600 notches -> %d steps)' % c[0], 600 <= c[0] <= 1800 and c[2] == c[0], str(c))
    check('... supervisor alive, says why and when it starts again', p.poll() is None and 'signal 9' in st_file.get('last_error', '') and st_file.get('worker_restarts') == 1, str(st_file))
    check('... new worker after the pause: 3 again', wait_factor(3, 4))
    st = status()
    check('... the new worker still reports why the old one ended', 'signal 9' in st.get('last_error', '') and st.get('worker_restarts') == 1, str(st.get('last_error')))
    fd('notch=100,0,4'); c = cnt.read()
    check('... and exact again (100 notches = 300 steps)', c[0] == 300, str(c))
    st = status()
    os.kill(st['worker_pid'], signal.SIGKILL)
    time.sleep(0.3)
    fd('notch=100,0,5'); c = cnt.read()
    check('while no worker runs: plain wheel, 100 notches = 100 steps', c[1] == 100, str(c))
    wait_factor(3, 4)
    wpid = status()['worker_pid']
    p.kill(); p.wait()                                      # the supervisor itself
    time.sleep(0.5)
    check('supervisor killed: the worker stops by itself and leaves the plain wheel', factor() == '1' and not os.path.exists('/proc/%d' % wpid), factor())
    check('... status: not running', status().get('running') is False)
    fd('notch=50,0,4'); c = cnt.read()
    check('... wheel works: 50 notches = 50 steps', c[0] == 50, str(c))
    p = start({'NFUA_SCROLL_BACKOFF_MS': '100'})
    wait_factor(3)
    for i in range(5):
        end = time.monotonic() + 3
        wp = 0
        while time.monotonic() < end:
            try:
                wp = json.load(open(STATUS)).get('worker_pid', 0)
            except (OSError, ValueError):
                wp = 0
            if wp and os.path.exists('/proc/%d' % wp):
                break
            time.sleep(0.02)
        if p.poll() is not None or not wp:
            break
        os.kill(wp, signal.SIGKILL)
        time.sleep(0.25)
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass
    left = json.load(open(STATUS)) if os.path.exists(STATUS) else {}
    check('5 worker failures in a row: the supervisor gives up (no restart loop), plain wheel, reason in the status',
          p.poll() == 1 and factor() == '1' and 'gave up' in left.get('last_error', ''), '%s %s %s' % (p.poll(), factor(), left))
    if p.poll() is None:
        stop(p)

    # ---- clean stop, nothing grabbed, idle cost
    p = start(); wait_factor(3)
    stop(p)
    check('SIGTERM: helper gone, plain wheel left behind, status file removed', factor() == '1' and not os.path.exists(STATUS))
    check('nothing left grabbed: another client gets keyboard and pointer grabs', 'grab 0 0' in fd('grabcheck'))
    p = start(); wait_factor(3)
    st = status(); time.sleep(0.5)
    a0, b0 = switches(st['pid']), switches(st['worker_pid']); time.sleep(3)
    a1, b1 = switches(st['pid']), switches(st['worker_pid'])
    check('idle wake-ups in 3 s: supervisor 0, worker 0', a1 - a0 == 0 and b1 - b0 == 0, '%d %d' % (a1 - a0, b1 - b0))
    b0 = switches(st['worker_pid'])
    fd('motion=5000'); time.sleep(0.2)
    b1 = switches(st['worker_pid'])
    check('5000 pointer motion events: the helper is not woken once (it is not in the path of motion)', b1 - b0 == 0, str(b1 - b0))

    # ---- P1-25: no raw button wakeups when status view is closed; status written only on request
    b0 = switches(st['worker_pid'])
    fd(*(['devbtn=1'] * 100), 'notch=50,0,4', 'sleep=150')
    b1 = switches(st['worker_pid'])
    check('P1-25: mouse clicks and wheel steps with status view closed cause 0 worker wakeups', b1 - b0 == 0, str(b1 - b0))
    st_stat0 = os.stat(STATUS)
    for _ in range(10):
        fd('kd=%d' % CTRL, 'sleep=20', 'ku=%d' % CTRL, 'sleep=20')
    mw = window('cs2'); wait_factor(1); close(mw); wait_factor(3)
    st_stat1 = os.stat(STATUS)
    check('P1-25: modifier presses/releases and window switches do 0 background status rewrites',
          (st_stat1.st_ino, st_stat1.st_mtime_ns) == (st_stat0.st_ino, st_stat0.st_mtime_ns),
          '%s -> %s' % ((st_stat0.st_ino, st_stat0.st_mtime_ns), (st_stat1.st_ino, st_stat1.st_mtime_ns)))
    st = status()
    st_stat2 = os.stat(STATUS)
    check('P1-25: explicit status request (--status) refreshes status file',
          (st_stat2.st_ino, st_stat2.st_mtime_ns) != (st_stat0.st_ino, st_stat0.st_mtime_ns) and st.get('running') is True)
    # Unclean kill of --status --watch auto-disarms XI_RawButtonPress on the next button press
    sw = subprocess.Popen([FRONT, '--status', '--watch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    sw.stdout.readline()
    sw.kill(); sw.wait(5)
    fd('devbtn=1', 'sleep=100')
    b0 = switches(st['worker_pid'])
    fd(*(['devbtn=1'] * 100), 'sleep=150')
    b1 = switches(st['worker_pid'])
    check('P1-25: crashed status view auto-disarms raw button events (0 wakeups afterwards)', b1 - b0 == 0, str(b1 - b0))
    r = subprocess.run([WATCH], timeout=10)
    check('second copy exits 0 and the first keeps running', r.returncode == 0 and p.poll() is None and status()['pid'] == p.pid)
    r = front('--quit')
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass
    check('--quit stops it by pid; plain wheel', r.returncode == 0 and p.poll() is not None and factor() == '1')
    fd('set=4')
    front('--disable')
    check('--disable without a running helper: sets the plain wheel itself', factor() == '1')
    front('--enable')
    r = front('--restart')
    from nfua_common import restart
    calls = restart.test_calls()
    st = status()
    check('--restart starts it as unit nfua-scroll', r.returncode == 0 and st.get('running') is True and
          any(c.get('op') == 'start' and c.get('unit') == 'nfua-scroll' for c in calls) and wait_factor(3), r.stdout + r.stderr)
    front('--quit'); time.sleep(0.3)

    # ---- the switch: confirmation flow against a fake root (real guard code, stand-in systemctl)
    import test_root
    R = test_root.Root(W)
    built = test_root.sha(test_root.BUILT)
    stock = test_root.sha(R.mod)
    run_dir = R.p('run/nfua-scroll')
    notes = os.path.join(W, 'notify-log.jsonl')
    ns = subprocess.Popen([sys.executable, os.path.join(HERE, 'fakenotify.py'), notes], stderr=open(os.path.join(W, 'fakenotify.err'), 'w'))

    def nlog(op=None):
        try:
            rows = [json.loads(l) for l in open(notes)]
        except (OSError, ValueError):
            rows = []
        return [e for e in rows if op is None or e.get('op') == op]

    def wait_for(cond, seconds=8.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.05)
        return False

    check('stand-in notification server on the private bus is up', wait_for(lambda: nlog('ready'), 5), open(os.path.join(W, 'fakenotify.err')).read())
    PROMPT = os.path.join(RT, 'nfua-scroll_%s.prompt.json' % NUM)
    env = {'NFUA_SCROLL_RUN': run_dir, 'NFUA_SCROLL_FRONT': FRONT}
    os.environ.update(env)
    r = front('--confirm')
    check('--confirm with no switch waiting: exit 1, says so', r.returncode == 1 and 'nothing to confirm' in r.stdout, r.stdout + r.stderr)
    check('fake root: install', R.run('install', test_root.BUILT, test_root.INFO, '--limit', '60').returncode == 0 and test_root.sha(R.mod) == built)
    R.fake_x()
    g = R.popen('guard')
    check('guard sees the X server with the patched driver: confirmation pending', R.wait_file('run/nfua-scroll/pending'))
    fd('remove')
    p = start(env)
    r = front('--confirm')
    check('--confirm while this session has NO patched driver: refused', r.returncode == 1 and 'not active in this session' in r.stderr and
          not os.path.exists(os.path.join(run_dir, 'drop', 'confirm')), r.stdout + r.stderr)
    stop(p)
    fd('init')
    p = start(env); wait_factor(3)
    st = status()
    check('helper: confirm_pending true; status shows the armed guard', st.get('confirm_pending') is True, str(st.get('confirm_pending')))
    fd('kd=38', 'ku=38', 'notch=3,0,4', 'sleep=300')
    check('faked (XTEST) key and wheel events do NOT count as real input', not os.path.exists(os.path.join(run_dir, 'drop', 'input-seen')) and not nlog('notify'))
    out = fd('devkey=38', 'devbtn=1', 'sleep=300')
    check('events from the devices themselves: "input seen" written for the guard', 'nodevice' not in out and
          wait_for(lambda: os.path.exists(os.path.join(run_dir, 'drop', 'input-seen'))), out)
    check('one "Keep it?" prompt shown, with its id recorded', wait_for(lambda: len(nlog('notify')) == 1 and os.path.exists(PROMPT)) and
          nlog('notify')[0]['actions'][:2] == ['confirm', 'Keep it'], str(nlog()))
    # the cause of the bug on the real desktop: status requests (SIGUSR1) re-read the pending file
    for i in range(5):
        fd('devkey=38', 'devbtn=1', 'devkey=40', 'devbtn=3')
        front('--status')
        fd('devbtn=1', 'devkey=38', 'sleep=100')
    fd('replug'); wait_factor(3)
    fd('devkey=38', 'devbtn=1', 'sleep=200')
    wp = status()['worker_pid']
    os.kill(wp, signal.SIGKILL)                             # own process, by pid: a new worker must remember the offer
    wait_factor(1, 2); wait_factor(3, 5)
    fd('devkey=38', 'devbtn=1', 'devkey=38', 'devbtn=1', 'sleep=400')
    r = front('--offer-confirm')
    check('--offer-confirm while a prompt is open: exits at once, shows nothing', r.returncode == 0)
    time.sleep(0.5)
    check('input many times + 5 status requests + re-plug + worker restart while pending: still ONE prompt',
          len(nlog('notify')) == 1, str(nlog('notify')))
    st = status()
    check('helper status: prompt_offered true, confirm_pending false (input reported once)', st.get('prompt_offered') is True and st.get('confirm_pending') is False,
          '%s %s' % (st.get('prompt_offered'), st.get('confirm_pending')))
    prompt = json.load(open(PROMPT))
    r = front('--confirm')
    check('--confirm: confirmed', r.returncode == 0 and 'confirmed' in r.stdout, r.stdout + r.stderr)
    check('--confirm closes the open prompt (CloseNotification with its id)', any(e['id'] == prompt['id'] and e['was_open'] for e in nlog('close')), str(nlog()))
    check('... its --offer-confirm process ends and the prompt record is removed', wait_for(lambda: not os.path.exists('/proc/%d' % prompt['pid']) and not os.path.exists(PROMPT), 5))
    try:
        g.wait(15)
    except subprocess.TimeoutExpired:
        g.kill()
    check('guard: confirmed -> disarmed, the patched driver stays, no display manager restart', g.returncode == 0 and R.state().get('armed') is False and
          R.state().get('confirmed') and test_root.sha(R.mod) == built and not any('display-manager' in c for c in R.called()), str(R.state()))
    time.sleep(0.2)
    fd('devkey=38', 'devbtn=1', 'sleep=300'); front('--status'); time.sleep(0.3)
    check('after the confirmation: no new prompt, nothing pending', len(nlog('notify')) == 1 and status().get('confirm_pending') is False)
    stop(p)

    # ---- the other route: the button in the notification
    time.sleep(1.1)                                         # a new countdown has a new deadline
    R = test_root.Root(W)
    run_dir = R.p('run/nfua-scroll')
    os.environ['NFUA_SCROLL_RUN'] = run_dir
    env = {'NFUA_SCROLL_RUN': run_dir, 'NFUA_SCROLL_FRONT': FRONT}
    R.run('install', test_root.BUILT, test_root.INFO, '--limit', '60')
    R.fake_x()
    g = R.popen('guard')
    R.wait_file('run/nfua-scroll/pending')
    p = start(env); wait_factor(3)
    fd('devkey=38', 'devbtn=1', 'sleep=300')
    check('new countdown (next boot): one new prompt', wait_for(lambda: len(nlog('notify')) == 2 and os.path.exists(PROMPT)), str(nlog('notify')))
    prompt = json.load(open(PROMPT))
    open(notes + '.click', 'w').write('%d confirm\n' % prompt['id'])
    try:
        g.wait(20)
    except subprocess.TimeoutExpired:
        g.kill()
    check('button "Keep it": guard confirmed and disarmed', g.returncode == 0 and R.state().get('confirmed') and R.state().get('armed') is False, str(R.state()))
    check('... the prompt is gone and its process ended', wait_for(lambda: not os.path.exists(PROMPT) and not os.path.exists('/proc/%d' % prompt['pid']), 5))
    check('... still two prompts in all (one per countdown)', len(nlog('notify')) == 2, str(nlog('notify')))
    stop(p)
    ns.terminate(); ns.wait(5)                              # own process, by pid

    # ---- install.py never reaches the REAL sudo from a test (incident 2026-11-16 15:58 elsewhere:
    # an undo in a test ran before its fake root was set). A stand-in sudo first on PATH records
    # every call and exits 1; none may happen.
    import importlib.util, pwd as _pwd
    inst = os.path.join(ROOT, 'install.py')
    sbin = os.path.join(W, 'sudo-standin'); os.makedirs(sbin, exist_ok=True)
    slog = os.path.join(W, 'sudo-calls.log')
    open(os.path.join(sbin, 'sudo'), 'w').write('#!/bin/sh\necho "$@" >> %s\nexit 1\n' % shlex.quote(slog))
    os.chmod(os.path.join(sbin, 'sudo'), 0o755)
    sudo_calls = lambda: open(slog).read() if os.path.exists(slog) else ''
    home = os.environ['HOME']
    auto = os.path.join(os.environ['XDG_CONFIG_HOME'], 'autostart'); os.makedirs(auto, exist_ok=True)
    def homefacts():
        out = {}
        for d in (auto, os.path.join(home, '.local/bin'), os.path.join(os.environ['XDG_CONFIG_HOME'], 'nfua', 'scroll')):
            out[d] = sorted(os.listdir(d)) if os.path.isdir(d) else None
        return out
    before = homefacts()
    envs = dict(os.environ, PATH=sbin + ':' + os.environ['PATH'])
    envs.pop('NFUA_SCROLL_ROOT', None); envs.pop('NFUA_SCROLL_BIN', None)
    for args in ([], ['--undo'], ['--limit', '120']):
        r = subprocess.run([sys.executable, inst] + args, env=envs, capture_output=True, text=True, timeout=60)
        check('install.py %s inside the harness WITHOUT a fake root: refused (exit 1), real sudo never called, home not changed' % ' '.join(args or ['(switch)']),
              r.returncode == 1 and 'refused' in r.stdout and 'NFUA_HIDDEN_DISPLAY' in r.stdout and not sudo_calls() and homefacts() == before,
              r.stdout + r.stderr + sudo_calls())
    bare = {'PATH': sbin + ':/usr/bin:/bin', 'HOME': home, 'DISPLAY': os.environ['DISPLAY'], 'NFUA_COMMON': LIB}
    for args in ([], ['--undo']):
        r = subprocess.run([sys.executable, inst] + args, env=bare, capture_output=True, text=True, timeout=60)
        check('install.py %s with every test marker stripped but a test HOME: refused (HOME is not the real home), sudo never called' % ' '.join(args or ['(switch)']),
              r.returncode == 1 and 'not the real home' in r.stdout and not sudo_calls() and homefacts() == before, r.stdout + r.stderr + sudo_calls())
    e = dict(envs, NFUA_SCROLL_ROOT=os.path.join(W, 'no-root')); e.pop('NFUA_HIDDEN_DISPLAY')
    r = subprocess.run([sys.executable, inst, '--undo'], env=e, capture_output=True, text=True, timeout=60)
    check('install.py with $NFUA_SCROLL_ROOT but outside the hidden harness: refused, sudo never called',
          r.returncode == 1 and 'test suite only' in r.stdout and not sudo_calls() and homefacts() == before, r.stdout + r.stderr)
    for args in (['--dry-run'], ['--undo', '--dry-run']):
        r = subprocess.run([sys.executable, inst] + args, env=envs, capture_output=True, text=True, timeout=60)
        check('install.py %s without a fake root: only prints ("would: sudo ..."), sudo never called, home not changed' % ' '.join(args),
              r.returncode == 0 and 'would: sudo' in r.stdout and not sudo_calls() and homefacts() == before, r.stdout + r.stderr)
    spec = importlib.util.spec_from_file_location('nfua_scroll_install', inst)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    real = _pwd.getpwuid(os.getuid()).pw_dir
    clean = {'HOME': real, 'PATH': '/usr/bin', 'DISPLAY': ':0'}
    check('real_system_refusal: the user\'s own run (real HOME, no marker) is allowed', mod.real_system_refusal(clean) == '')
    check('real_system_refusal: each test marker alone refuses, even with the real HOME',
          all(m in mod.real_system_refusal(dict(clean, **{m: '1'})) for m in mod.TEST_MARKERS), str(mod.TEST_MARKERS))
    check('real_system_refusal: an automation session, root, another HOME, another XDG_CONFIG_HOME, no HOME: refused',
          mod.real_system_refusal(dict(clean, CLAUDECODE='1')) and mod.real_system_refusal(clean, 0) and
          mod.real_system_refusal(dict(clean, HOME=home)) and mod.real_system_refusal(dict(clean, XDG_CONFIG_HOME=os.path.join(home, '.config'))) and
          mod.real_system_refusal({'PATH': '/usr/bin'}))
    check('real_system_refusal: any agent-session variable alone with the real HOME is refused, not only CLAUDECODE (audit H-03 / M-110)',
          all('automation session' in mod.real_system_refusal(dict(clean, **{v: '1'}))
              for v in ('CLAUDE_SESSION', 'CLAUDE_AGENT_X', 'CLAUDECODE', 'ANTIGRAVITY_AGENT', 'AGY_SESSION')),
          [mod.real_system_refusal(dict(clean, **{v: '1'}))
           for v in ('CLAUDE_SESSION', 'CLAUDE_AGENT_X', 'ANTIGRAVITY_AGENT', 'AGY_SESSION')])
    # main() on the real system calls nfua_common.automation.refuse() first (switch, --undo, --home-only;
    # not --dry-run): a stand-in gate records the call and refuses; this switch's own rules are stubbed to stop,
    # so a missing call ends with exit 1 here instead of changing anything
    gate_calls = []

    class _Gate:
        @staticmethod
        def refuse(app='install.py', environ=None):
            gate_calls.append(app)
            raise SystemExit(3)

        @staticmethod
        def session_problem(environ=None):
            return ''

        @staticmethod
        def label():
            return 'automation session'

        @staticmethod
        def keys(environ=None):
            return []
    keep = (mod.automation, mod.real_system_refusal, mod.FAKE_ROOT, mod.DRY, mod.HOME_ONLY, sys.argv)
    results = []
    try:
        mod.automation, mod.real_system_refusal, mod.FAKE_ROOT, mod.DRY = _Gate, (lambda *a, **k: 'stand-in stop'), '', False
        for args in ([], ['--undo'], ['--home-only']):
            mod.HOME_ONLY = '--home-only' in args
            sys.argv = [inst] + args
            try:
                results.append(mod.main())
            except SystemExit as e:
                results.append(('exit', e.code))
    finally:
        mod.automation, mod.real_system_refusal, mod.FAKE_ROOT, mod.DRY, mod.HOME_ONLY, sys.argv = keep
    check('install.py main(): switch, --undo and --home-only call nfua_common.automation.refuse() first (exit 3), '
          'sudo never called, home not changed', results == [('exit', 3)] * 3 and gate_calls == ['install.py'] * 3 and
          not sudo_calls() and homefacts() == before, (results, gate_calls))
    old_path = os.environ['PATH']; os.environ['PATH'] = sbin + ':' + old_path
    try:
        mod.FAKE_ROOT, mod.DRY = '', False
        rc = mod.root_tool('restore')
    finally:
        os.environ['PATH'] = old_path
    check('root_tool() itself re-checks right before sudo: refused inside the harness, sudo never called', rc == 1 and not sudo_calls(), sudo_calls())

    # ---- install.py and its undo in the throwaway home, fake root, stand-in imwheel
    R = test_root.Root(W)
    env2 = dict(os.environ, NFUA_SCROLL_ROOT=R.r, NFUA_SCROLL_BIN=R.bin, NFUA_SCROLL_POLL='0.05', NFUA_SCROLL_RUN=R.p('run/nfua-scroll'))
    home = os.environ['HOME']
    auto = os.path.join(os.environ['XDG_CONFIG_HOME'], 'autostart'); os.makedirs(auto, exist_ok=True)
    fake = os.path.join(W, 'imwheel')
    open(fake + '.c', 'w').write('#include <unistd.h>\nint main(void){for(;;)pause();}\n')
    subprocess.run(['cc', '-o', fake, fake + '.c'], check=True)
    imw = os.path.join(auto, 'imwheel.desktop')
    open(imw, 'w').write('[Desktop Entry]\nType=Application\nName=Mouse Wheel Speed\nExec=%s -b "4 5"\nOnlyShowIn=XFCE;\n' % fake)
    real_imwheel = [int(x) for x in subprocess.run(['pgrep', '-x', 'imwheel'], capture_output=True, text=True).stdout.split()]
    fi = subprocess.Popen([fake, '-b', '4 5'])
    inst = os.path.join(ROOT, 'install.py')
    R.versions['libinput10'] = '9.9'; R.write_versions()
    r = subprocess.run([sys.executable, inst], env=env2, capture_output=True, text=True, timeout=120)
    check('install.py with a changed libinput version: refused, nothing changed (driver, home)', r.returncode == 1 and test_root.sha(R.mod) == stock and
          not os.path.exists(os.path.join(auto, 'nfua-scroll.desktop')) and 'Hidden=true' not in open(imw).read(), r.stdout + r.stderr)
    R.versions['libinput10'] = json.load(open(test_root.INFO))['libinput10']; R.write_versions()
    r = subprocess.run([sys.executable, inst, '--limit', '120'], env=env2, capture_output=True, text=True, timeout=120)
    check('install.py: exit 0', r.returncode == 0, r.stdout + r.stderr)
    check('install.py: patched driver in the (fake) system, guard armed with the limit given', test_root.sha(R.mod) == built and R.state().get('armed') is True and R.state().get('limit') == 120)
    check('install.py: links, autostart entry, imwheel autostart hidden', os.path.realpath(os.path.join(home, '.local/bin/nfua-scroll-watch')) == WATCH and
          os.path.exists(os.path.join(auto, 'nfua-scroll.desktop')) and 'Hidden=true' in open(imw).read())
    check('install.py: imwheel is NOT stopped (it keeps working until log-off); helper not started yet', fi.poll() is None and status().get('running') is False)
    check('install.py: tells to log off and to confirm', 'log off' in r.stdout.lower() and '--confirm' in r.stdout, r.stdout)
    hp = subprocess.Popen([os.path.join(home, '.local/bin/nfua-scroll-watch')])     # what the autostart entry runs at log-on
    check('helper started through the installed link works', wait_factor(3))
    r = subprocess.run([sys.executable, inst, '--undo'], env=env2, capture_output=True, text=True, timeout=120)
    time.sleep(0.4)
    check('undo: exit 0', r.returncode == 0, r.stdout + r.stderr)
    check('undo: stock driver back, guard unit and tool gone', test_root.sha(R.mod) == stock and not os.path.exists(R.p('etc/systemd/system/nfua-scroll-guard.service')) and not R.state())
    check('undo: helper stopped (plain wheel), autostart entry and links gone', hp.poll() is not None and factor() == '1' and
          not os.path.exists(os.path.join(auto, 'nfua-scroll.desktop')) and not os.path.lexists(os.path.join(home, '.local/bin/nfua-scroll')))
    check('undo: imwheel autostart shown again; the running imwheel left as it is (not started twice)', 'Hidden=true' not in open(imw).read() and fi.poll() is None and
          len([q for q in own_standins('imwheel', W) if q not in real_imwheel]) == 1)
    fi.kill(); fi.wait()
    subprocess.run([sys.executable, inst], env=env2, capture_output=True, text=True, timeout=120)
    r = subprocess.run([sys.executable, inst, '--undo'], env=env2, capture_output=True, text=True, timeout=120)
    time.sleep(0.5)
    mine = [q for q in own_standins('imwheel', W) if q not in real_imwheel]
    check('undo when imwheel is not running: it is started again (stand-in)', len(mine) == 1, str(mine))
    for q in mine:
        os.kill(q, signal.SIGTERM)                          # own stand-in, by pid
    check('every other imwheel was left alone', all(os.path.exists('/proc/%d' % q) for q in real_imwheel), str(real_imwheel))

    # ---- --home-only (no sudo) over the live state: preserves settings and restarts helper cleanly
    r = subprocess.run([sys.executable, inst, '--home-only'], env=env2, capture_output=True, text=True, timeout=120)
    check('--home-only with the driver not switched: refused, nothing changed', r.returncode == 1 and 'not switched' in r.stdout and
          not os.path.exists(os.path.join(auto, 'nfua-scroll.desktop')), r.stdout + r.stderr)
    subprocess.run([sys.executable, inst], env=env2, capture_output=True, text=True, timeout=120)      # the full switch (fake root)
    keep_cfg = json.load(open(CFG)) if os.path.exists(CFG) else {}
    with open(CFG, 'w') as f:
        json.dump(dict(keep_cfg, lines=4), f)
    other = os.path.join(home, '.local/bin', 'other-tool')
    with open(other, 'w') as f:
        f.write('x')
    calls0 = len(sudo_calls())
    r = subprocess.run([sys.executable, inst, '--home-only'], env=env2, capture_output=True, text=True, timeout=120)
    time.sleep(0.3)
    st = status()
    check('--home-only: exit 0, no sudo, helper restarted with stored settings (4 lines)',
          r.returncode == 0 and len(sudo_calls()) == calls0 and st.get('running') is True and wait_factor(4),
          r.stdout + r.stderr + str(st.get('settings')))
    check('--home-only: links and autostart point to the live tree, other files untouched',
          os.path.exists(other) and os.path.realpath(os.path.join(home, '.local/bin/nfua-scroll-watch')) == WATCH and
          os.path.exists(os.path.join(auto, 'nfua-scroll.desktop')))
    r = subprocess.run([sys.executable, inst, '--home-only'], env=env2, capture_output=True, text=True, timeout=120)
    check('--home-only run again over the live state: exit 0, helper remains running', r.returncode == 0 and
          status().get('running') is True, r.stdout + r.stderr)
    r = subprocess.run([sys.executable, inst, '--undo'], env=env2, capture_output=True, text=True, timeout=120)
    time.sleep(0.4)
    check('undo: exit 0, helper stopped, links gone, stored config retained',
          r.returncode == 0 and status().get('running') is False and
          not any(os.path.lexists(os.path.join(home, '.local/bin', n)) for n in ('nfua-scroll', 'nfua-scroll-watch'))
          and not os.path.exists(os.path.join(auto, 'nfua-scroll.desktop')) and os.path.exists(CFG), r.stdout + r.stderr)
    os.unlink(other)
    with open(CFG, 'w') as f:
        json.dump(keep_cfg, f)
    for q in [q for q in own_standins('imwheel', W) if q not in real_imwheel]:
        os.kill(q, signal.SIGTERM)                          # own stand-in, by pid

    # ---- undo after the imwheel package was removed (stand-in: its Exec names a program that does not exist)
    R = test_root.Root(W)
    env2 = dict(os.environ, NFUA_SCROLL_ROOT=R.r, NFUA_SCROLL_BIN=R.bin, NFUA_SCROLL_POLL='0.05', NFUA_SCROLL_RUN=R.p('run/nfua-scroll'))
    gone = os.path.join(W, 'removed-package', 'imwheel')
    open(imw, 'w').write('[Desktop Entry]\nType=Application\nName=Mouse Wheel Speed\nExec=%s -b "4 5"\nOnlyShowIn=XFCE;\n' % gone)
    r = subprocess.run([sys.executable, inst], env=env2, capture_output=True, text=True, timeout=120)
    check('switch (for the imwheel-removed case): exit 0, entry hidden', r.returncode == 0 and 'Hidden=true' in open(imw).read(), r.stdout + r.stderr)
    hp = subprocess.Popen([os.path.join(home, '.local/bin/nfua-scroll-watch')]); wait_factor(3)
    r = subprocess.run([sys.executable, inst, '--undo'], env=env2, capture_output=True, text=True, timeout=120)
    time.sleep(0.4)
    check('undo with imwheel not installed: exit 0, no traceback', r.returncode == 0 and 'Traceback' not in r.stderr, r.stdout + r.stderr)
    check('... says so: stock driver back, plain wheel, "sudo apt install imwheel" is the user\'s step',
          'imwheel is not installed' in r.stdout and 'sudo apt install imwheel' in r.stdout and 'stock driver' in r.stdout, r.stdout)
    check('... the stock driver is back and the helper stopped (plain wheel)', test_root.sha(R.mod) == stock and hp.poll() is not None and factor() == '1')
    check('... imwheel\'s login entry stays hidden (no entry for a missing program), our entry and links gone',
          'Hidden=true' in open(imw).read() and not os.path.exists(os.path.join(auto, 'nfua-scroll.desktop')) and
          not os.path.lexists(os.path.join(home, '.local/bin/nfua-scroll')))
    # the user installs imwheel again, then runs the undo once more
    os.makedirs(os.path.dirname(gone), exist_ok=True)
    subprocess.run(['cc', '-o', gone, fake + '.c'], check=True)
    r = subprocess.run([sys.executable, inst, '--undo'], env=env2, capture_output=True, text=True, timeout=120)
    time.sleep(0.5)
    mine = [q for q in own_standins('imwheel', W) if q not in real_imwheel]
    check('after "apt install imwheel" (stand-in) a second undo shows the entry again and starts imwheel', r.returncode == 0 and
          'Hidden=true' not in open(imw).read() and len(mine) == 1 and 'imwheel does the wheel again' in r.stdout, r.stdout + r.stderr + str(mine))
    for q in mine:
        os.kill(q, signal.SIGTERM)                          # own stand-in, by pid
    check('every other imwheel still left alone', all(os.path.exists('/proc/%d' % q) for q in real_imwheel), str(real_imwheel))

    # ---- the user's self-test window (counts only)
    cnt.close()
    fd('init')
    p = start(); wait_factor(3)
    front('--set', 'lines=1'); wait_factor(1)
    dump = os.path.join(W, 'selftest.json')
    sp = subprocess.Popen([FRONT, '--selftest'], env=dict(os.environ, NFUA_SCROLL_SELFTEST_DUMP=dump, QT_QPA_PLATFORM='xcb'),
                          stderr=open(os.path.join(W, 'selftest.err'), 'w'))
    geo = ''
    end = time.monotonic() + 20
    while time.monotonic() < end and 'Absolute upper-left X' not in geo:
        geo = subprocess.run(['xwininfo', '-name', 'Wheel self-test (counts only)'], capture_output=True, text=True).stdout
        time.sleep(0.2)
    vals = {l.split(':')[0].strip(): l.split(':')[1].strip() for l in geo.splitlines() if ':' in l}
    if 'Absolute upper-left X' in vals:
        x = int(vals['Absolute upper-left X']) + int(vals['Width']) // 2
        y = int(vals['Absolute upper-left Y']) + int(vals['Height']) // 2
        time.sleep(1.0)
        fd('move=%d,%d' % (x, y), 'sleep=200', 'notch=20,0,4', 'notch=20,0,5', 'sleep=400')
        d = json.load(open(dump)) if os.path.exists(dump) else {}
        check('self-test window at 1 line: 40 notches seen, 40 steps, verdict OK', d.get('events') == 40 and d.get('steps') == 40 and
              d.get('irregular') == 0 and str(d.get('verdict', '')).startswith('OK'), str(d))
        front('--set', 'lines=3'); wait_factor(3)
        fd('sleep=200', 'notch=10,0,4', 'sleep=400')
        d = json.load(open(dump)) if os.path.exists(dump) else {}
        check('self-test window notices wheel events that are not worth the factor (stand-in sends 3 separate clicks)',
              d.get('irregular', 0) > 0 and str(d.get('verdict', '')).startswith('NOT exact') and d.get('factor') == 3, str(d))
    else:
        check('self-test window appears', False, open(os.path.join(W, 'selftest.err')).read()[-400:])
    sp.terminate()
    try:
        sp.wait(5)
    except subprocess.TimeoutExpired:
        sp.kill()
    stop(p)
    check('at the end: plain wheel, no helper left', factor() == '1' and status().get('running') is False)
    print('%d passed, %d failed' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
