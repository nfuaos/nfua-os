#!/usr/bin/python3
"""X tests of nfua-keys on the private hidden screen (run by tests/all.sh through nfua_hidden).
Keys are faked with XTest by tests/keyinject (refuses :0 and anything that is not Xvfb)."""
import json, os, re, signal, socket, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
W = os.environ['W']
DISP = os.environ['DISPLAY']
assert os.environ.get('NFUA_HIDDEN_DISPLAY') == DISP and DISP not in (':0', ':0.0'), 'hidden screen only'
WATCH, FRONT, INJ = os.path.join(ROOT, 'nfua-keys-watch'), os.path.join(ROOT, 'nfua-keys'), os.path.join(HERE, 'keyinject')
CFG = os.path.join(os.environ['XDG_CONFIG_HOME'], 'nfua', 'keys', 'config.json')
LIB = os.environ.get('NFUA_COMMON') or os.path.join(os.environ.get('REAL_HOME') or os.path.expanduser('~'), 'Claude', 'nfua-common')
sys.path.insert(0, LIB)
COUNT = os.path.join(W, 'fired.txt')
RT = os.environ['XDG_RUNTIME_DIR']
passed = failed = 0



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


def inject(*words):
    return subprocess.run([INJ] + [str(w) for w in words], capture_output=True, text=True, timeout=120)


def status():
    r = subprocess.run([FRONT, '--status'], capture_output=True, text=True, timeout=20)
    return json.loads(r.stdout)


def fired():
    try:
        return os.path.getsize(COUNT)
    except OSError:
        return 0


def settle(want, seconds=6.0):
    """Wait until the count reaches `want`, then a little longer for one too many."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and fired() < want:
        time.sleep(0.01)
    time.sleep(0.25)
    return fired()


def write_cfg(**kw):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    tmp = CFG + '.t'
    with open(tmp, 'w') as f:
        json.dump(kw, f)
    os.replace(tmp, CFG)
    time.sleep(0.15)


def start(env=None):
    p = subprocess.Popen([WATCH], env=dict(os.environ, **(env or {})), stderr=open(os.path.join(W, 'watch.err'), 'a'))
    end = time.monotonic() + 5
    while time.monotonic() < end and not os.path.exists(os.path.join(RT, 'nfua-keys_%s.status.json' % DISP.split(':')[1].split('.')[0])):
        time.sleep(0.01)
    time.sleep(0.1)
    return p


def stop(p):
    p.send_signal(signal.SIGTERM)
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait()


def tap_expect(name, words, delta, key='fired'):
    before, sb = fired(), status()
    inject(*words)
    got = settle(before + delta) - before
    sa = status()
    check(name, got == delta and sa['fired'] - sb['fired'] == delta, 'actions %d (wanted %d), status %s' % (got, delta, sa))
    return sb, sa


class FakeMenu:
    """Stands in for the Start menu's command socket: counts 't' lines, answers OK."""
    def __init__(self, path, answer=True):
        self.n, self.answer, self.path = 0, answer, path
        if os.path.exists(path):
            os.unlink(path)
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.bind(path); self.s.listen(64)
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            try:
                line = c.recv(100)
                if line == b't\n':
                    self.n += 1
                if self.answer:
                    c.sendall(b'OK\n')
                else:
                    time.sleep(0.6)
            except OSError:
                pass
            c.close()

    def close(self):
        self.s.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


# ---------------------------------------------------------------- Ctrl+Alt+Del (nfua-cad DESIGN.md section 10)
SHOTS = os.path.join(ROOT, 'shots')
DIG = {1: 10, 2: 11, 3: 12, 4: 13, 5: 14}          # keycodes of 1-5 (Xvfb's us map)
ESC, UP, DOWN, RET, KP1, NUMLOCK = 9, 111, 116, 36, 87, 77


def cst():
    """The helper's status file, read directly (fast)."""
    try:
        return json.load(open(os.path.join(RT, 'nfua-keys_%s.status.json' % DISP.split(':')[1].split('.')[0])))
    except (OSError, ValueError):
        return {}


def wait_for(pred, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


class FakeCad:
    """Stands in for the Ctrl+Alt+Del screen's socket. mode: ok (answers after `delay`), late (after 0.5 s; records
    whether that write failed), err (answers ERR), silent (takes the line, never answers)."""
    def __init__(self, path, mode='ok', delay=0.01):
        self.lines, self.mode, self.delay, self.path, self.late_write = [], mode, delay, path, None
        if os.path.exists(path):
            os.unlink(path)
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.bind(path); self.s.listen(16)
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        try:
            c.settimeout(3)
            data = b''
            while b'\n' not in data:
                r = c.recv(200)
                if not r:
                    break
                data += r
            self.lines.append(data.decode(errors='replace').strip())
            if self.mode == 'ok':
                time.sleep(self.delay); c.sendall(b'OK shown 7 grab\n')
            elif self.mode == 'err':
                c.sendall(b'ERR no screen\n')
            elif self.mode == 'lateword':                 # the screen could not paint by mono + wait - 10 ms
                m = re.match(r'SHOW keys mono=(\d+) wait=(\d+)$', self.lines[-1])
                if m:
                    left = (int(m.group(1)) + int(m.group(2)) - 10) / 1000.0 - time.monotonic()
                    time.sleep(max(0.0, left))
                c.sendall(b'LATE\n')
            elif self.mode == 'late':
                time.sleep(0.5)
                try:
                    c.sendall(b'OK shown 480 grab\n'); self.late_write = 'written'
                except OSError as e:
                    self.late_write = 'failed: %s' % e.__class__.__name__
            else:
                time.sleep(2)
        except OSError:
            pass
        c.close()

    def close(self):
        self.s.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


def chord(c=37, a=64, d=119, extra=()):
    inject('d%d' % c, 'd%d' % a, 'd%d' % d, *extra, 'u%d' % d, 'u%d' % a, 'u%d' % c)


def cad_tests(p, counter):
    stop(p)
    rows_log = os.path.join(W, 'cad-rows.log')
    row = os.path.join(W, 'cad-row.sh')
    with open(row, 'w') as f:
        f.write('#!/bin/sh\necho "$1" >> %s\n' % rows_log)
    os.chmod(row, 0o755)
    def rows():
        try:
            return open(rows_log).read().split()
        except OSError:
            return []
    sock = os.path.join(W, 'cad.sock')
    env = {'NFUA_CAD_SERVER': sock, 'NFUA_KEYS_CAD_TASKMGR': row + ' taskmgr', 'NFUA_KEYS_CAD_WM': row + ' wm',
           'NFUA_KEYS_CAD_RESTART': row + ' restart', 'NFUA_KEYS_CAD_SIGNOUT': row + ' signout', 'NFUA_KEYS_TEST': '1'}
    write_cfg(action=[counter])
    p = start(env)
    st = cst()
    check('cad: key tables (Ctrl 37/105, Alt 64/108, Delete 119 and the keypad Delete 91)',
          {37, 105} <= set(st.get('ctrl_keycodes', [])) and {64, 108} <= set(st.get('alt_keycodes', [])) and
          {119, 91} <= set(st.get('del_keycodes', [])), str(st))
    check('cad: status has the settings and counters', st.get('cad_enabled') is True and st.get('cad_ack_ms') == 300 and
          st.get('cad_shown') == 0 and st.get('cad_fallback') == 0 and st.get('cad_menu_up') is False, str(st))

    # ---- the Ctrl+Alt+Del screen answers OK in 10 ms: no menu
    cad = FakeCad(sock, 'ok')
    n = 0
    for c in (37, 105):
        for a in (64, 108):
            for d in (119, 91):
                chord(c, a, d); n += 1
                wait_for(lambda: len(cad.lines) >= n)
    time.sleep(0.2); st = cst()
    check('cad: each Ctrl / Alt / Delete variant (8) sends exactly one "SHOW keys mono=<ms> wait=300"',
          len(cad.lines) == 8 and all(re.match(r'SHOW keys mono=\d+ wait=300$', l) for l in cad.lines), str(cad.lines))
    t_now = time.monotonic() * 1000
    chord(); wait_for(lambda: len(cad.lines) >= 9)
    mono = int(re.match(r'SHOW keys mono=(\d+)', cad.lines[-1]).group(1)) if len(cad.lines) >= 9 else -1
    check('cad: mono= is CLOCK_MONOTONIC in ms at sending (this test\'s own clock, within 0-500 ms)',
          0 <= mono - t_now <= 500, 'mono %d, test clock %d' % (mono, t_now))
    cad.lines.pop()
    check('cad: answered OK: counted shown, no fallback menu, the ms of "OK shown 7" kept',
          st['cad_shown'] == 8 and st['cad_fallback'] == 0 and st['cad_menu_up'] is False and st['cad_last_ms'] == 7 and
          st['cad_last_reply'] == 'OK shown 7 grab', str(st))
    print('TIMING: cad SHOW answered OK in 10 ms (stand-in): helper waited %d ms' % st['cad_last_wait_ms'])
    check('cad: the wait for an OK in 10 ms is short (< 100 ms)', 0 <= st['cad_last_wait_ms'] < 100, str(st['cad_last_wait_ms']))
    def numlock():
        r = subprocess.run(['xset', 'q'], capture_output=True, text=True).stdout
        return 'Num Lock:    on' in r
    inject('d%d' % NUMLOCK, 'u%d' % NUMLOCK); time.sleep(0.1)
    on = numlock()
    chord(37, 64, 91); wait_for(lambda: len(cad.lines) >= 9)
    chord(37, 64, 119); wait_for(lambda: len(cad.lines) >= 10)
    inject('d%d' % NUMLOCK, 'u%d' % NUMLOCK); time.sleep(0.1)
    off = not numlock()
    chord(37, 64, 91); wait_for(lambda: len(cad.lines) >= 11)
    check('cad: NumLock on: Ctrl+Alt+keypad Del (KP_Decimal) and Delete still fire; NumLock off: keypad Del fires',
          on and off and len(cad.lines) == 11, 'numlock on=%s off=%s lines=%d' % (on, off, len(cad.lines)))
    k = len(cad.lines)
    inject('d119', 'u119'); inject('d37', 'd119', 'u119', 'u37'); inject('d64', 'd119', 'u119', 'u64')
    inject('d37', 'd64', 'd40', 'u40', 'u64', 'u37')                    # Ctrl+Alt+D
    inject('d50', 'd37', 'd119', 'u119', 'u37', 'u50')                  # Shift+Ctrl+Delete
    time.sleep(0.5)
    check('cad: no SHOW on Delete alone, Ctrl+Delete, Alt+Delete, Ctrl+Alt+D, Shift+Ctrl+Delete', len(cad.lines) == k, str(cad.lines[k:]))
    inject('d37', 'd64', 'd119', 's900', 'u119', 'u64', 'u37')          # held: the server's auto-repeat
    inject('d37', 'd64', 'd119', 'd119', 'd119', 'u119', 'u64', 'u37')  # pressed again while down
    time.sleep(0.5)
    check('cad: auto-repeat / a second press while down: one SHOW per press', len(cad.lines) == k + 2, str(cad.lines[k:]))
    inject('d133', 'd37', 'd64', 'd119', 'u119', 'u64', 'u37', 'u133'); time.sleep(0.4)
    check('cad: Win held does not matter, and the chord is no Win tap', len(cad.lines) == k + 3 and cst()['fired'] == st['fired'], str(cst()))
    write_cfg(action=[counter], enabled=False, exclude=['.*'])
    chord(); wait_for(lambda: len(cad.lines) >= k + 4)
    check('cad: not subject to enabled=false or exclude (an emergency key)', len(cad.lines) == k + 4)
    write_cfg(action=[counter], cad_enabled=False)
    chord(); time.sleep(0.4); st = cst()
    check('cad: cad_enabled=false: no SHOW, counted as switched off', len(cad.lines) == k + 4 and st['cad_switched_off'] == 1 and
          st['cad_enabled'] is False, str(st))
    write_cfg(action=[counter])
    cad.close()

    # ---- the Ctrl+Alt+Del screen answers too late (500 ms): the fallback menu; the late OK cannot be written
    late = FakeCad(sock, 'late')
    t = time.monotonic(); chord()
    up = wait_for(lambda: cst().get('cad_menu_up') is True); dt = time.monotonic() - t
    st = cst()
    check('cad: OK after 500 ms (> 300): fallback menu opens, counted, reason given; nobody restarted (it listened)',
          up and st['cad_fallback'] == 1 and 'no answer in time' in st['last_error'] and 'restart' not in rows(), str(st) + str(rows()))
    check('cad: waited the 300 ms limit (280-450 ms), not longer', 280 <= st['cad_last_wait_ms'] <= 450, str(st['cad_last_wait_ms']))
    print('TIMING: cad no answer: helper waited %d ms, menu open %d ms after the press was handled, %.0f ms after the fake key '
          'press (incl. test tool and status write)' % (st['cad_last_wait_ms'], st['cad_menu_ms'], dt * 1000))
    wait_for(lambda: late.late_write is not None, 2)
    check('cad: the late OK\'s write fails (the helper closed the connection: the screen hides again)',
          (late.late_write or '').startswith('failed'), str(late.late_write))
    m = st.get('cad_menu', {})
    check('cad menu: on the primary monitor (whole screen here), scale 1, Xft font, 6 rows', m.get('x') == 0 and m.get('y') == 0 and
          m.get('w') == 1280 and m.get('h') == 800 and m.get('scale') == 1 and m.get('xft') is True and len(m.get('rows', [])) == 6, str(m))
    nl = len(late.lines)
    chord(); time.sleep(0.4); st = cst()
    check('cad: a second Ctrl+Alt+Del while the menu is up: ignored (no SHOW, no second menu)',
          len(late.lines) == nl and st['cad_ignored'] == 1 and st['cad_menu_opened'] == 1, str(st))
    inject('d%d' % ESC, 'u%d' % ESC)
    check('cad menu: Esc closes it, nothing run', wait_for(lambda: cst().get('cad_menu_up') is False) and rows() == [] and
          cst()['cad_menu_last_row'] == 'close')
    late.close()

    # ---- the Ctrl+Alt+Del screen answers LATE (it cancelled the show by mono + wait - 10 ms): the menu
    lw = FakeCad(sock, 'lateword')
    write_cfg(action=[counter], cad_ack_ms=500)
    chord(); up = wait_for(lambda: cst().get('cad_menu_up') is True); st = cst()
    check('cad: answer LATE (sent by the screen at mono + wait - 10 ms; wait=500 sent as set): fallback menu, reason LATE',
          up and lw.lines and lw.lines[-1].endswith(' wait=500') and st['cad_fallback'] == 2 and st['cad_last_reply'] == 'LATE' and
          'LATE' in st['last_error'] and 450 <= st['cad_last_wait_ms'] < 500, str(st) + str(lw.lines))
    inject('d%d' % ESC, 'u%d' % ESC); wait_for(lambda: cst().get('cad_menu_up') is False)
    write_cfg(action=[counter])
    lw.close()

    # ---- the Ctrl+Alt+Del screen answers ERR: menu at once
    errc = FakeCad(sock, 'err')
    chord(); up = wait_for(lambda: cst().get('cad_menu_up') is True); st = cst()
    check('cad: an ERR answer opens the menu at once (no wait for the limit)', up and st['cad_last_wait_ms'] < 100 and
          'ERR no screen' in st['last_error'], str(st))
    inject('d%d' % ESC, 'u%d' % ESC); wait_for(lambda: cst().get('cad_menu_up') is False)

    errc.close()

    # ---- nobody listens: menu + nfua-cad --restart (stand-in), once
    chord(); up = wait_for(lambda: cst().get('cad_menu_up') is True)
    wait_for(lambda: 'restart' in rows())
    st = cst()
    check('cad: no socket: menu opens and `nfua-cad --restart` runs once (stand-in)', up and rows() == ['restart'] and
          st['cad_restarts'] == 1 and 'not running' in st['last_error'], str(st) + str(rows()))
    print('TIMING: cad no socket: menu open %d ms after the press was handled' % st['cad_menu_ms'])
    inject('d%d' % ESC, 'u%d' % ESC); wait_for(lambda: cst().get('cad_menu_up') is False)
    open(rows_log, 'w').close()

    # ---- the rows, by key (a silent Ctrl+Alt+Del screen: the menu without a restart)
    silent = FakeCad(sock, 'silent')
    def menu():
        chord()
        return wait_for(lambda: cst().get('cad_menu_up') is True)
    for digit, name in ((1, 'taskmgr'), (3, 'wm'), (5, 'signout')):
        open(rows_log, 'w').close()
        ok = menu()
        inject('d%d' % DIG[digit], 'u%d' % DIG[digit])
        wait_for(lambda: rows() == [name])
        check('cad menu: key %d runs "%s" (stand-in) and closes' % (digit, name),
              ok and rows() == [name] and cst().get('cad_menu_up') is False, str(rows()) + str(cst()))
    open(rows_log, 'w').close()
    menu(); inject('d%d' % KP1, 'u%d' % KP1); wait_for(lambda: rows() == ['taskmgr'])
    check('cad menu: keypad 1 (NumLock off) runs row 1', rows() == ['taskmgr'] and cst().get('cad_menu_up') is False, str(rows()))
    open(rows_log, 'w').close()
    menu(); inject('d%d' % UP, 'u%d' % UP, 'd%d' % RET, 'u%d' % RET); time.sleep(0.3)
    check('cad menu: Up from row 1 goes to "Esc Close this menu"; Return there closes, nothing run',
          rows() == [] and cst().get('cad_menu_up') is False, str(rows()))
    # row 4: restart, then SHOW once more after 1.5 s; no second fallback when that fails too
    open(rows_log, 'w').close()
    menu(); nl = len(silent.lines); t = time.monotonic()
    inject('d%d' % DIG[4], 'u%d' % DIG[4])
    wait_for(lambda: len(silent.lines) > nl, 4); dt = time.monotonic() - t
    time.sleep(0.8); st = cst()
    check('cad menu: key 4 restarts the Ctrl+Alt+Del screen (stand-in) and closes', rows() == ['restart'], str(rows()))
    check('cad menu: row 4 sends SHOW again after 1.5 s (1.3-2.2 s)', len(silent.lines) == nl + 1 and 1.3 <= dt <= 2.2 and
          st['cad_resends'] == 1, '%.2f s %s' % (dt, st))
    check('cad menu: that SHOW unanswered too: no second fallback menu', st['cad_menu_up'] is False and st['cad_menu_opened'] == 10, str(st))
    # click: press + release over the same row runs it; over different rows nothing
    open(rows_log, 'w').close()
    menu(); r = cst()['cad_menu']['rows']
    cx = lambda i: r[i - 1][0] + r[i - 1][2] // 2
    cy = lambda i: r[i - 1][1] + r[i - 1][3] // 2
    inject('m%d,%d' % (cx(1), cy(1)), 's100', 'B1', 's150', 'm%d,%d' % (cx(3), cy(3)), 's150', 'b1'); time.sleep(0.3)
    check('cad menu: press on row 1, release on row 3: nothing, menu stays', rows() == [] and cst().get('cad_menu_up') is True, str(rows()))
    open(rows_log, 'w').close()
    inject('m%d,%d' % (cx(5), cy(5)), 's100', 'B1', 's100', 'b1'); wait_for(lambda: rows() == ['signout'])
    check('cad menu: click on row 5 runs it', rows() == ['signout'] and cst().get('cad_menu_up') is False, str(rows()))

    # ---- a stand-in game holding keyboard + pointer grabs: raw keys still drive the menu; row 2 kills it
    game_src = os.path.join(os.environ.get('REAL_HOME') or os.path.expanduser('~'), 'Claude', 'nfua-cad', 'tests', 'fakegame.c')
    fg = os.path.join(W, 'fakegame')
    built = os.path.exists(game_src) and subprocess.run(['cc', '-O2', '-o', fg, game_src, '-lX11']).returncode == 0
    check('cad: stand-in game built from nfua-cad/tests/fakegame.c', built, game_src)
    if built:
        os.makedirs(SHOTS, exist_ok=True)
        g = subprocess.Popen([fg, '--grab', 'both', '--answer', '--title', 'Fake Game (holds keyboard and mouse)'],
                             stdout=subprocess.PIPE, text=True)
        ready = g.stdout.readline().strip()
        time.sleep(0.4)
        check('cad: the stand-in game holds the keyboard and pointer grabs', 'kbd=0' in ready and 'ptr=0' in ready, ready)
        open(rows_log, 'w').close()
        for dpi, scale in (('96', 1), ('192', 2)):
            subprocess.run(['xrdb', '-merge'], input='Xft.dpi: %s\n' % dpi, text=True)
            ok = menu(); st = cst(); m = st.get('cad_menu', {})
            check('cad menu at Xft.dpi %s while the game grabs: open, scale %d, focused app = the game (title, pid), killable' % (dpi, scale),
                  ok and m.get('scale') == scale and m.get('pid') == g.pid and m.get('title', '').startswith('Fake Game') and m.get('kill_ok') is True,
                  str(m))
            print('TIMING: cad menu at scale %d: open %d ms after the press was handled' % (scale, st['cad_menu_ms']))
            time.sleep(0.2)
            from nfua_common.testing import hidden as _h
            _h.shot(os.path.join(SHOTS, 'cadmenu-scale%d.png' % scale))
            # keep on top: a later override-redirect popup is covered again within 250 ms
            pop = subprocess.Popen([fg, '--override', '--grab', 'none', '--answer', '--size', '200x200+0+0', '--title', 'popup'],
                                   stdout=subprocess.PIPE, text=True)
            pop.stdout.readline(); time.sleep(0.6)
            pic = os.path.join(W, 'ontop.png'); _h.shot(pic)
            from PIL import Image
            px = Image.open(pic).convert('RGB').getpixel((100, 100))
            check('cad menu at scale %d: re-raised over a later popup (its green is covered)' % scale, px == (0, 0, 0), str(px))
            pop.kill(); pop.wait()
            if scale == 1:
                inject('d%d' % ESC, 'u%d' % ESC); wait_for(lambda: cst().get('cad_menu_up') is False)
        subprocess.run(['xrdb', '-merge'], input='Xft.dpi: 96\n', text=True)
        inject('d%d' % DOWN, 'u%d' % DOWN); time.sleep(0.15)
        check('cad menu: Down from row 1 selects row 2 (usable here)', cst().get('cad_menu', {}).get('selected') == 2)
        inject('d%d' % DIG[2], 'u%d' % DIG[2])
        dead = wait_for(lambda: g.poll() is not None, 3)
        wait_for(lambda: cst().get('cad_menu_last_row') == 'force-kill' and cst().get('cad_menu_up') is False)   # status written after the kill
        check('cad menu: key 2 force-kills the focused game (grabs and all), menu closed, nothing else run',
              dead and g.returncode == -9 and cst().get('cad_menu_up') is False and rows() == [] and
              cst()['cad_menu_last_row'] == 'force-kill', '%s %s' % (g.returncode, rows()))
        r = inject('g')
        check('cad: after the kill another client gets keyboard and pointer grabs', 'grab 0 0' in r.stdout, r.stdout)
        # protected names: the library's list (nfua_common/data/protected.txt), a list file given for the
        # test (its format: first word, '#' comments, 15-byte comm), and the built-in copy when no list
        # can be read
        prot = os.path.join(W, 'prot'); os.makedirs(prot, exist_ok=True)
        lst = os.path.join(W, 'protected.txt')
        with open(lst, 'w') as f:
            f.write('# test list\n\n   mygame      # a comment after the name\nalongerprocessname  # comm keeps 15 bytes\n')
        libfile = os.path.join(LIB, 'nfua_common', 'data', 'protected.txt')
        check('cad: the library\'s protected list exists', os.path.exists(libfile), libfile)
        cases = (
            (None, 'nfua-power', True, 'the library list', libfile),
            (lst, 'mygame', True, 'a list file, name with a comment after it', lst),
            (lst, 'alongerprocessname', True, 'a list file, a name longer than comm\'s 15 bytes', lst),
            (lst, 'nfua-power', False, 'a list file without it (the file is the source, no other list)', lst),
            (os.path.join(W, 'no-such-list.txt'), 'nfua-power', True, 'no readable list: the built-in copy', 'built-in'),
            (os.path.join(W, 'no-such-list.txt'), 'mygame', False, 'no readable list: the built-in copy', 'built-in'),
        )
        cases += ((('nomarker', lst), 'nfua-power', True, 'a stand-in list WITHOUT NFUA_KEYS_TEST=1 is ignored: the library list', libfile),)
        cur = 'unset'
        for over, name, want, how, source in cases:
            if over != cur:
                if isinstance(over, tuple):            # the stand-in list without the test marker
                    e = dict(env, NFUA_KEYS_PROTECTED=over[1]); e.pop('NFUA_KEYS_TEST', None)
                else:
                    e = dict(env, NFUA_KEYS_PROTECTED=over, NFUA_KEYS_TEST='1') if over else env
                stop(p); p = start(e); cur = over
            exe = os.path.join(prot, name)
            if not os.path.exists(exe):
                subprocess.run(['cp', fg, exe], check=True)
            pg = subprocess.Popen([exe, '--grab', 'none', '--answer', '--title', 'Stand-in ' + name], stdout=subprocess.PIPE, text=True)
            pg.stdout.readline(); time.sleep(0.4)
            ok = menu(); m = cst().get('cad_menu', {})
            if want:
                check('cad menu: %s is protected (%s): row 2 greyed with the reason' % (name, how),
                      ok and m.get('pid') == pg.pid and m.get('kill_ok') is False and name[:15] in m.get('why', '') and
                      m.get('protected_list') == source, str(m))
                inject('d%d' % DIG[2], 'u%d' % DIG[2]); time.sleep(0.4)
                check('cad menu: key 2 on the greyed row does nothing (process alive, menu stays)',
                      pg.poll() is None and cst().get('cad_menu_up') is True)
                if name == 'nfua-power' and over is None:
                    inject('d%d' % DOWN, 'u%d' % DOWN); time.sleep(0.15)
                    check('cad menu: Down skips the greyed row (1 -> 3)', cst().get('cad_menu', {}).get('selected') == 3)
            else:
                check('cad menu: %s is not protected (%s): row 2 usable' % (name, how),
                      ok and m.get('pid') == pg.pid and m.get('kill_ok') is True and m.get('protected_list') == source, str(m))
            inject('d%d' % ESC, 'u%d' % ESC); wait_for(lambda: cst().get('cad_menu_up') is False)
            pg.terminate(); pg.wait()                         # own stand-in, by pid
        stop(p); p = start(env)
    # ---- the stand-in commands count only with NFUA_KEYS_TEST=1: without it the default command runs
    # (here a stand-in "nfua-taskmgr" first on PATH, so nothing real is started)
    pbin = os.path.join(W, 'pathbin'); os.makedirs(pbin, exist_ok=True)
    with open(os.path.join(pbin, 'nfua-taskmgr'), 'w') as f:
        f.write('#!/bin/sh\necho default-taskmgr "$@" >> %s\n' % rows_log)
    os.chmod(os.path.join(pbin, 'nfua-taskmgr'), 0o755)
    e = dict(env, PATH=pbin + ':' + os.environ['PATH']); e.pop('NFUA_KEYS_TEST')
    stop(p); p = start(e)
    open(rows_log, 'w').close()
    ok = menu(); inject('d%d' % DIG[1], 'u%d' % DIG[1]); wait_for(lambda: rows() != [])
    check('cad menu: without NFUA_KEYS_TEST=1 the stand-in command variable is ignored: row 1 runs the default `nfua-taskmgr --show`',
          ok and rows() == ['default-taskmgr', '--show'], str(rows()))
    stop(p); p = start(env)
    silent.close()

    # ---- the menu's font: the shell's ui font role (2026-11-27; no family named in the code), read at each
    # opening: font-roles.json, else the desktop's Gtk/FontName, then the free defaults; only in this test's
    # throwaway config folder
    errc = FakeCad(sock, 'err')               # the menu at once
    xch = os.environ['XDG_CONFIG_HOME']
    assert os.path.realpath(xch) != os.path.realpath(os.path.join(os.environ.get('REAL_HOME') or '/nonexistent', '.config')), 'throwaway config only'
    roles = os.path.join(xch, 'nfua', 'shell', 'font-roles.json')
    xs = os.path.join(xch, 'xfce4', 'xfconf', 'xfce-perchannel-xml', 'xsettings.xml')
    os.makedirs(os.path.dirname(roles), exist_ok=True); os.makedirs(os.path.dirname(xs), exist_ok=True)
    def have(fam):
        out = subprocess.run(['fc-list', ':family=' + fam, 'family'], capture_output=True, text=True).stdout
        return any(fam.lower() in [x.strip().lower() for x in l.split(',')] for l in out.splitlines())
    free = next((f for f in ('Selawik', 'Liberation Sans') if have(f)), None)
    other = next((f for f in ('DejaVu Sans', 'Noto Sans', 'DejaVu Serif', 'Liberation Serif') if have(f)), None)
    def menu_font():
        chord(); up = wait_for(lambda: cst().get('cad_menu_up') is True); m = cst().get('cad_menu', {})
        inject('d%d' % ESC, 'u%d' % ESC); wait_for(lambda: cst().get('cad_menu_up') is False)
        return up, m
    for f in (roles, xs):
        if os.path.exists(f):
            os.unlink(f)
    up, m = menu_font()
    check('cad menu font: no roles file, no desktop font: a free default (%s)' % free,
          up and m.get('font_choice') == '' and m.get('font_source') == '' and free is not None and m.get('font') == free, str(m))
    if other:
        with open(roles, 'w') as f:
            json.dump({'ui': other}, f)
        up, m = menu_font()
        check('cad menu font: font-roles.json "ui": "%s" is used (read at the opening, no restart)' % other,
              up and m.get('font') == other and m.get('font_choice') == other and m.get('font_source') == 'file', str(m))
    else:
        check('cad menu font: a second installed family to choose', False, 'none of DejaVu Sans, Noto Sans, DejaVu Serif, Liberation Serif')
    with open(roles, 'w') as f:
        json.dump({'ui': {'family': 'No Such Family Q7', 'size': 9}}, f)
    up, m = menu_font()
    check('cad menu font: a chosen family that is not installed ends on a free default (%s)' % free,
          up and m.get('font_choice') == 'No Such Family Q7' and m.get('font') == free, str(m))
    os.unlink(roles)
    if other:
        with open(xs, 'w') as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xsettings" version="1.0">\n'
                    '  <property name="Gtk" type="empty">\n    <property name="FontName" type="string" value="%s Bold 11"/>\n'
                    '  </property>\n</channel>\n' % other)
        up, m = menu_font()
        check('cad menu font: no roles file: the desktop\'s own font (Gtk/FontName "%s Bold 11" -> %s)' % (other, other),
              up and m.get('font') == other and m.get('font_source') == 'desktop', str(m))
        os.unlink(xs)
    errc.close()

    # ---- locked session: NFUA_KEYS_LOCKED=1 and lockscreen marker block SHOW, fallback menu, and Super tap
    stop(p)
    open(rows_log, 'w').close()
    p = start(dict(env, NFUA_KEYS_TEST='1', NFUA_KEYS_LOCKED='1'))
    lc = FakeCad(sock, 'ok')
    chord(); time.sleep(0.35); st = cst()
    check('cad locked: NFUA_KEYS_LOCKED=1 blocks SHOW, no fallback menu, cad_ignored incremented',
          lc.lines == [] and st.get('cad_menu_up') is False and st.get('cad_fallback') == 0 and
          st.get('cad_ignored', 0) >= 1, str(st) + str(lc.lines))
    lc.close()
    chord(); time.sleep(0.35); st = cst()
    check('cad locked (no socket): NFUA_KEYS_LOCKED=1 blocks fallback menu and nfua-cad --restart',
          st.get('cad_menu_up') is False and rows() == [] and st.get('cad_restarts') == 0 and
          st.get('cad_ignored', 0) >= 2, str(st) + str(rows()))
    stop(p)
    # live lockscreen marker also blocks CAD SHOW/fallback/restart
    p = start(env)
    ldir = os.path.join(os.environ['XDG_RUNTIME_DIR'], 'nfua', 'lockscreen')
    os.makedirs(ldir, mode=0o700, exist_ok=True)
    lmarker = os.path.join(ldir, 'locked-%d' % p.pid)
    open(lmarker, 'w').close()
    try:
        open(rows_log, 'w').close()
        chord(); time.sleep(0.35); st = cst()
        check('cad locked (marker): blocks fallback menu and nfua-cad --restart',
              st.get('cad_menu_up') is False and rows() == [] and st.get('cad_restarts') == 0 and
              st.get('cad_ignored', 0) >= 1, str(st) + str(rows()))
    finally:
        if os.path.exists(lmarker):
            os.unlink(lmarker)
    stop(p)
    # P0-1: zero busctl forks on CAD & fallback menu loop, and fails OPEN when logind is broken/unknown without marker
    busctl_dir = os.path.join(W, 'p01-fakebin')
    os.makedirs(busctl_dir, exist_ok=True)
    busctl_log = os.path.join(W, 'p01-busctl.log')
    open(busctl_log, 'w').close()
    for tool in ('busctl', 'gdbus'):
        tp = os.path.join(busctl_dir, tool)
        with open(tp, 'w') as f:
            f.write('#!/bin/sh\necho "%s $*" >> "%s"\nexit 1\n' % (tool, busctl_log))
        os.chmod(tp, 0o755)
    p01_env = dict(env, PATH=busctl_dir + ':' + env.get('PATH', ''))
    open(rows_log, 'w').close()
    p = start(p01_env)
    chord(); time.sleep(0.75); st = cst()
    b_calls = open(busctl_log).read().strip()
    check('cad P0-1: fails open to fallback menu when logind unavailable and no marker exists',
          st.get('cad_menu_up') is True and st.get('cad_menu_opened', 0) >= 1, str(st))
    check('cad P0-1: zero busctl/gdbus forks on CAD chord and 250ms fallback menu loop',
          b_calls == '', repr(b_calls))
    inject('d%d' % ESC, 'u%d' % ESC)
    wait_for(lambda: cst().get('cad_menu_up') is False)
    stop(p)
    p = start(env)

    # ---- idle again after the menu: no wake-ups
    def switches():
        t = open('/proc/%d/status' % p.pid).read()
        return sum(int(l.split()[1]) for l in t.splitlines() if 'ctxt_switches' in l)
    time.sleep(0.5); a = switches(); time.sleep(2); b = switches()
    check('cad: after the menu closed: idle wake-ups in 2 s: 0', b - a == 0, '%d' % (b - a))
    check('cad: the helper never died', p.poll() is None)
    stop(p)
    write_cfg(action=[counter])
    return start()


def main():
    # the counting stand-in action: one byte per run
    counter = os.path.join(W, 'count.sh')
    with open(counter, 'w') as f:
        f.write('#!/bin/sh\nprintf x >> "%s"\n' % COUNT)
    os.chmod(counter, 0o755)
    write_cfg(action=[counter])
    ldd = subprocess.run(['ldd', WATCH], capture_output=True, text=True).stdout
    check('helper is not linked against XTest (cannot fake a key)', 'libXtst' not in ldd)
    src = ''.join(open(os.path.join(ROOT, n)).read() for n in ('cadmenu.c', 'cadmenu.h', 'nfua-keys.c'))
    check('no font family named in the code (the menu asks for the ui font role) and no SSH hint text',
          'Arial' not in src and 'SSH' not in src)

    p = start()
    st = status()
    check('status: running with pid', st.get('running') is True and st.get('pid') == p.pid, str(st))
    env_nodisp = {k: v for k, v in os.environ.items() if k != 'DISPLAY'}
    r_nd = subprocess.run([FRONT, '--status'], env=env_nodisp, capture_output=True, text=True, timeout=20)
    st_nd = json.loads(r_nd.stdout) if r_nd.returncode == 0 else {}
    check('status without DISPLAY: running with pid (N-15)', st_nd.get('running') is True and st_nd.get('pid') == p.pid, str(st_nd))
    codes = st.get('win_keycodes', [])
    check('Win keycodes found', len(codes) >= 1, str(st))
    L = codes[0] if codes else 133
    R = codes[1] if len(codes) > 1 else L
    X, R_, S, A, V, LK, SH, CT = 53, 27, 39, 38, 55, 46, 50, 37     # evdev key positions

    tap_expect('lone tap of the left Win key fires once', ['d%d' % L, 's40', 'u%d' % L], 1)
    tap_expect('lone tap of the right Win key fires once', ['d%d' % R, 's40', 'u%d' % R], 1)
    tap_expect('tap just under the limit fires', ['d%d' % L, 's300', 'u%d' % L], 1)
    sb, sa = tap_expect('Win held longer than the limit never fires', ['d%d' % L, 's550', 'u%d' % L], 0)
    check('... and is counted as too long', sa['too_long'] - sb['too_long'] == 1, str(sa))
    for nm, k in (('X', X), ('R', R_), ('S', S), ('A', A), ('V', V), ('L', LK)):
        sb, sa = tap_expect('Win+%s never fires' % nm, ['d%d' % L, 's20', 'd%d' % k, 's20', 'u%d' % k, 's20', 'u%d' % L], 0)
        check('Win+%s counted as spoiled' % nm, sa['spoiled'] - sb['spoiled'] == 1, str(sa))
    tap_expect('Win+Shift+S never fires', ['d%d' % L, 'd%d' % SH, 'd%d' % S, 'u%d' % S, 'u%d' % SH, 'u%d' % L], 0)
    tap_expect('Shift held, then Win tap: never fires', ['d%d' % SH, 's20', 'd%d' % L, 's20', 'u%d' % L, 'u%d' % SH], 0)
    tap_expect('Ctrl+Win (Ctrl first) never fires', ['d%d' % CT, 'd%d' % L, 'u%d' % L, 'u%d' % CT], 0)
    tap_expect('Win, key released first then Win: never fires', ['d%d' % L, 'd%d' % X, 'u%d' % L, 'u%d' % X], 0)
    tap_expect('mouse click in between never fires', ['d%d' % L, 's20', 'B1', 'b1', 's20', 'u%d' % L], 0)
    tap_expect('wheel step in between never fires', ['d%d' % L, 'B4', 'b4', 'u%d' % L], 0)
    tap_expect('Win pressed while a mouse button is down never fires', ['B1', 's20', 'd%d' % L, 's20', 'u%d' % L, 'b1'], 0)
    tap_expect('both Win keys never fire', ['d%d' % L, 's20', 'd%d' % R, 's20', 'u%d' % L, 's20', 'u%d' % R], 0 if L != R else 1)
    tap_expect('both Win keys with no pause at all never fire', ['d%d' % L, 'd%d' % R, 'u%d' % L, 'u%d' % R], 0 if L != R else 1)
    tap_expect('Shift, Win, Shift up, Win up with no pause never fires', ['d%d' % SH, 'd%d' % L, 'u%d' % SH, 'u%d' % L], 0)
    tap_expect('button, Win, button up, Win up with no pause never fires', ['B1', 'd%d' % L, 'b1', 'u%d' % L], 0)
    tap_expect('a tap right after a combination fires', ['d%d' % L, 'd%d' % X, 'u%d' % X, 'u%d' % L, 's30', 'd%d' % L, 'u%d' % L], 1)
    tap_expect('a click before the tap does not block it', ['B1', 'b1', 'd%d' % L, 'u%d' % L], 1)

    # lone Win tap gated while session is locked (NFUA_KEYS_LOCKED=1 and live lockscreen marker)
    stop(p); p = start({'NFUA_KEYS_TEST': '1', 'NFUA_KEYS_LOCKED': '1'})
    tap_expect('lone Win tap while NFUA_KEYS_LOCKED=1 never fires', ['d%d' % L, 's40', 'u%d' % L], 0)
    stop(p); p = start()
    ldir = os.path.join(os.environ['XDG_RUNTIME_DIR'], 'nfua', 'lockscreen')
    os.makedirs(ldir, mode=0o700, exist_ok=True)
    lmarker = os.path.join(ldir, 'locked-%d' % p.pid)
    open(lmarker, 'w').close()
    try:
        tap_expect('lone Win tap while lockscreen marker is up never fires', ['d%d' % L, 's40', 'u%d' % L], 0)
    finally:
        if os.path.exists(lmarker):
            os.unlink(lmarker)
    tap_expect('lone Win tap fires again after lockscreen marker removed', ['d%d' % L, 's40', 'u%d' % L], 1)

    # 1000 fast taps = 1000 actions
    before, sb = fired(), status()
    t = time.monotonic()
    inject('x1000', 'd%d' % L, 'u%d' % L)
    took = time.monotonic() - t
    got = settle(before + 1000, 30) - before
    sa = status()
    check('1000 fast taps = 1000 actions (command; injected in %.2f s)' % took, got == 1000 and sa['fired'] - sb['fired'] == 1000,
          'actions %d, fired %d' % (got, sa['fired'] - sb['fired']))
    check('no failed action so far', sa['action_failed'] == 0 and sa['last_error'] == '', str(sa))
    kids = subprocess.run(['ps', '--ppid', str(p.pid), '-o', 'pid=,stat='], capture_output=True, text=True).stdout.split()
    check('no zombie or child left under the helper', kids == [], str(kids))

    # under a keyboard + pointer grab of another client
    before = fired()
    r = inject('g', 's50', 'd%d' % L, 's30', 'u%d' % L, 's100')
    check('test client really held both grabs', 'grab 0 0' in r.stdout, r.stdout + r.stderr)
    check('tap while another client holds keyboard and pointer grabs fires', settle(before + 1) - before == 1)

    # exclude list: the active window's class
    win = subprocess.Popen([os.path.join(HERE, 'classwin'), 'steam_app_730'], stdout=subprocess.PIPE, text=True)
    win.stdout.readline(); time.sleep(0.6)
    sb, sa = tap_expect('tap with an excluded class active (steam_app_730) never fires', ['d%d' % L, 'u%d' % L], 0)
    check('... and is counted as excluded', sa['excluded'] - sb['excluded'] == 1, str(sa))
    win.kill(); win.wait()
    win = subprocess.Popen([os.path.join(HERE, 'classwin'), 'Notepad'], stdout=subprocess.PIPE, text=True)
    win.stdout.readline(); time.sleep(0.6)
    tap_expect('tap with another class active fires', ['d%d' % L, 'u%d' % L], 1)
    win.kill(); win.wait(); time.sleep(0.3)

    # settings through the front end, taken over live
    r = subprocess.run([FRONT, '--set', 'timeout_ms=100'], capture_output=True, text=True)
    time.sleep(0.2)
    check('--set timeout_ms=100 accepted', r.returncode == 0 and status()['settings']['timeout_ms'] == 100, r.stdout + r.stderr)
    check('action kept by --set (only the changed key is written)', json.load(open(CFG)).get('action') == [counter])
    tap_expect('150 ms tap with a 100 ms limit never fires', ['d%d' % L, 's150', 'u%d' % L], 0)
    tap_expect('40 ms tap with a 100 ms limit fires', ['d%d' % L, 's40', 'u%d' % L], 1)
    subprocess.run([FRONT, '--set', 'timeout_ms=400', 'enabled=false'], capture_output=True); time.sleep(0.2)
    sb, sa = tap_expect('enabled=false: tap never fires', ['d%d' % L, 'u%d' % L], 0)
    check('... counted as switched off', sa['switched_off'] - sb['switched_off'] == 1, str(sa))
    subprocess.run([FRONT, '--set', 'enabled=true'], capture_output=True); time.sleep(0.2)
    tap_expect('enabled=true again: fires', ['d%d' % L, 'u%d' % L], 1)
    r = subprocess.run([FRONT, '--set', 'timeout_ms=5'], capture_output=True, text=True)
    check('--set of a value out of range is refused (exit 1)', r.returncode == 1, str(r.returncode))
    r = subprocess.run([FRONT, '--set', 'exclude=(('], capture_output=True, text=True)
    check('--set of a broken expression is refused (exit 1)', r.returncode == 1, str(r.returncode))
    r = subprocess.run([FRONT, '--get', 'exclude'], capture_output=True, text=True)
    check('--get exclude gives the default list', r.returncode == 0 and 'steam_app' in r.stdout and 'cs2' in r.stdout, r.stdout)
    good = open(CFG).read()
    with open(CFG, 'w') as f:
        f.write('{"timeout_ms": 50, ')
    time.sleep(0.25)
    sa = status()
    check('broken settings file: reported, old settings stay', sa.get('settings_file_ok') is False and 'not valid JSON' in sa.get('last_error', ''), str(sa))
    tap_expect('... and a tap still fires with the old settings', ['d%d' % L, 's200', 'u%d' % L], 1)
    with open(CFG + '.t', 'w') as f:
        f.write(good)
    os.replace(CFG + '.t', CFG); time.sleep(0.25)
    check('repaired settings file is taken again', status().get('settings_file_ok') is True)

    # keyboard changes: mapping (Win key on another keycode) and device hierarchy
    inject('kSuper_L=200', 'kVoidSymbol=%d' % L); time.sleep(0.3)
    check('mapping change: new keycode listed', 200 in status()['win_keycodes'] and L not in status()['win_keycodes'], str(status()['win_keycodes']))
    tap_expect('tap on the new Win keycode fires', ['d200', 'u200'], 1)
    tap_expect('tap on the old keycode does nothing', ['d%d' % L, 'u%d' % L], 0)
    inject('kSuper_L=%d' % L, 'kVoidSymbol=200'); time.sleep(0.3)
    tap_expect('mapping put back: fires again', ['d%d' % L, 'u%d' % L], 1)
    inject('h'); time.sleep(0.3)
    tap_expect('after a device added and removed (hierarchy change): fires', ['d%d' % L, 'u%d' % L], 1)
    inject('d%d' % L, 'h', 'u%d' % L); time.sleep(0.2)
    tap_expect('tap after a hierarchy change in mid-press: fires', ['d%d' % L, 'u%d' % L], 1)

    # idle: no wake-ups at all
    def switches():
        t = open('/proc/%d/status' % p.pid).read()
        return sum(int(l.split()[1]) for l in t.splitlines() if 'ctxt_switches' in l)
    time.sleep(0.5); a = switches(); time.sleep(3); b = switches()
    check('idle wake-ups in 3 s: 0', b - a == 0, '%d' % (b - a))

    # a second copy leaves at once, the first stays
    r = subprocess.run([WATCH], timeout=10)
    check('second copy exits 0 and the first keeps running', r.returncode == 0 and p.poll() is None and status()['pid'] == p.pid)
    r = subprocess.run([FRONT], timeout=10)
    check('front end without arguments: already running, exit 0', r.returncode == 0 and status()['pid'] == p.pid)

    # the Start menu's own socket (stand-in)
    write_cfg()                                           # action = [] -> the Start menu
    sock = os.path.join(W, 'menu.sock')
    stop(p)
    check('SIGTERM: helper ends, status says not running', status().get('running') is False)
    menu = FakeMenu(sock)
    marker = os.path.join(W, 'menu-started.txt')
    standin = os.path.join(W, 'fake_menu.py')
    with open(standin, 'w') as f:
        f.write('open(%r, "a").write("x")\n' % marker)
    p = start({'NFUA_STARTMENU_SERVER': sock, 'NFUA_KEYS_MENU': standin})
    inject('d%d' % L, 'u%d' % L); time.sleep(0.3)
    check('Start menu action: exactly one "t" line on the menu socket', menu.n == 1 and status()['fired'] == 1, '%d' % menu.n)
    inject('x1000', 'd%d' % L, 'u%d' % L)
    end = time.monotonic() + 20
    while time.monotonic() < end and menu.n < 1001:
        time.sleep(0.02)
    time.sleep(0.3)
    check('1000 fast taps = 1000 toggles on the menu socket', menu.n == 1001 and status()['fired'] == 1001, '%d %s' % (menu.n, status()['fired']))
    check('menu was not started a second way', not os.path.exists(marker))
    menu.close()
    hung = FakeMenu(sock, answer=False)
    inject('d%d' % L, 'u%d' % L); time.sleep(1.0)
    sa = status()
    check('menu that does not answer: counted as failed with the reason, helper alive',
          sa['action_failed'] == 1 and 'did not answer' in sa['last_error'] and p.poll() is None and not os.path.exists(marker), str(sa))
    hung.close()
    inject('d%d' % L, 'u%d' % L)
    end = time.monotonic() + 5
    while time.monotonic() < end and not os.path.exists(marker):
        time.sleep(0.02)
    check('no resident menu: the menu program is started instead', os.path.exists(marker) and os.path.getsize(marker) == 1)
    # no $NFUA_KEYS_MENU: the command nfua-startmenu from PATH (a stand-in); none on PATH = nothing started, helper alive
    stop(p)
    mbin = os.path.join(W, 'menubin'); os.makedirs(mbin, exist_ok=True)
    marker2 = os.path.join(W, 'menu-cmd-started.txt')
    with open(os.path.join(mbin, 'nfua-startmenu'), 'w') as f:
        f.write('#!/bin/sh\nprintf x >> %s\n' % marker2)
    os.chmod(os.path.join(mbin, 'nfua-startmenu'), 0o755)
    p = start({'NFUA_STARTMENU_SERVER': sock, 'NFUA_KEYS_MENU': '', 'PATH': mbin + ':' + os.environ.get('PATH', '')})
    inject('d%d' % L, 'u%d' % L)
    end = time.monotonic() + 5
    while time.monotonic() < end and not os.path.exists(marker2):
        time.sleep(0.02)
    check('no resident menu, no $NFUA_KEYS_MENU: the nfua-startmenu command on PATH is started', os.path.exists(marker2) and os.path.getsize(marker2) == 1)
    stop(p)
    os.remove(marker2)
    p = start({'NFUA_STARTMENU_SERVER': sock, 'NFUA_KEYS_MENU': '', 'PATH': '/usr/bin:/bin'})
    inject('d%d' % L, 'u%d' % L); time.sleep(0.5)
    check('no menu anywhere: nothing started, helper alive, no home path guessed', not os.path.exists(marker2) and p.poll() is None)
    stop(p)
    p = start({'NFUA_STARTMENU_SERVER': sock, 'NFUA_KEYS_MENU': standin})
    write_cfg()
    write_cfg(action=['/nonexistent/program'])
    inject('d%d' % L, 'u%d' % L); time.sleep(0.4)
    sa = status()
    check('action that cannot be run: failed + reason, helper alive', sa['action_failed'] == 1 and 'cannot run' in sa['last_error'] and p.poll() is None, str(sa))
    # the command gets exactly 0, 1 and 2 (the spare /dev/null descriptor stayed open in it before 2026-11-27)
    # and the default SIGPIPE (the helper ignores it; an ignored signal stays ignored across exec)
    fdout = os.path.join(W, 'action-fds.txt')
    lister = os.path.join(W, 'fdlist')
    with open(lister + '.c', 'w') as f:
        f.write('#include <fcntl.h>\n#include <signal.h>\n#include <stdio.h>\nint main(int c, char **v) {\n'
                '  char t[600]; snprintf(t, sizeof t, "%s.t", v[1]); FILE *o = fopen(t, "w"); if (!o) return 1;\n'
                '  int me = fileno(o); for (int i = 0; i < 1024; i++) if (i != me && fcntl(i, F_GETFD) >= 0) fprintf(o, "fd %d\\n", i);\n'
                '  struct sigaction sa; sigaction(SIGPIPE, NULL, &sa); fprintf(o, "sigpipe %s\\n", sa.sa_handler == SIG_IGN ? "ignored" : "default");\n'
                '  fclose(o); return rename(t, v[1]); }\n')
    built = subprocess.run(['cc', '-O2', '-o', lister, lister + '.c']).returncode == 0
    write_cfg(action=[lister, fdout])
    inject('d%d' % L, 'u%d' % L)
    end = time.monotonic() + 5
    while time.monotonic() < end and not os.path.exists(fdout):
        time.sleep(0.02)
    lines = open(fdout).read().splitlines() if os.path.exists(fdout) else []
    fds = [int(l.split()[1]) for l in lines if l.startswith('fd ')]
    check('action command: open descriptors exactly 0, 1, 2 (got %s)' % fds, built and fds == [0, 1, 2], '\n'.join(lines) or 'no output')
    check('action command: SIGPIPE back to the default (the helper ignores it)', 'sigpipe default' in lines, str(lines))
    write_cfg(action=[counter])

    # killed in mid-press: nothing stuck
    before = fired()
    inject('d%d' % L)
    p.kill(); p.wait()
    inject('u%d' % L); time.sleep(0.2)
    check('helper killed (SIGKILL) in mid-press: status says not running', status().get('running') is False)
    r = inject('g')
    check('nothing left grabbed: another client gets keyboard and pointer grabs', 'grab 0 0' in r.stdout, r.stdout)
    p = start()
    check('a new copy starts after the kill (lock was freed)', status().get('running') is True and status()['pid'] == p.pid)
    tap_expect('first tap after the restart fires', ['d%d' % L, 'u%d' % L], 1)
    check('no action happened while it was dead', fired() - before == 1)

    p = cad_tests(p, counter)


    # --quit and --restart of the front end (restart is in test mode inside the harness)
    r = subprocess.run([FRONT, '--quit'], timeout=15)
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass
    check('--quit stops the helper by pid', r.returncode == 0 and p.poll() is not None and status().get('running') is False)
    r = subprocess.run([FRONT, '--restart'], capture_output=True, text=True, timeout=30)
    st = status()
    from nfua_common import restart
    calls = restart.test_calls()
    check('--restart starts it as unit nfua-keys', r.returncode == 0 and st.get('running') is True and
          any(c.get('op') == 'start' and c.get('unit') == 'nfua-keys' for c in calls), r.stdout + r.stderr + str(calls))
    tap_expect('tap after --restart fires', ['d%d' % L, 'u%d' % L], 1)
    pid1 = st['pid']
    r = subprocess.run([FRONT, '--restart'], capture_output=True, text=True, timeout=30)
    st = status()
    check('--restart of a running helper: new pid', r.returncode == 0 and st.get('running') is True and st['pid'] != pid1, str(st))

    # the switch script, in the throwaway HOME, with a stand-in xcape of this hidden display
    auto = os.path.join(os.environ['XDG_CONFIG_HOME'], 'autostart')
    os.makedirs(auto, exist_ok=True)
    fake = os.path.join(W, 'xcape')                 # a stand-in that only waits
    with open(fake + '.c', 'w') as f:
        f.write('#include <unistd.h>\nint main(void){for(;;)pause();}\n')
    subprocess.run(['cc', '-o', fake, fake + '.c'], check=True)
    xc = os.path.join(auto, 'xcape-meta.desktop')
    with open(xc, 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=x\nExec=%s 600\nOnlyShowIn=XFCE;\n' % fake)
    fx = subprocess.Popen([fake, '600'])
    real = [int(x) for x in subprocess.run(['pgrep', '-x', 'xcape'], capture_output=True, text=True).stdout.split() if int(x) != fx.pid]
    inst = os.path.join(ROOT, 'install.py')
    # ---- the guard: install.py only ever changes a throwaway home on the hidden screen from a test.
    # Refusals are run only with throwaway homes; the real-home cases are checked as a pure function
    # (a broken guard must never get the chance to touch the real home).
    import importlib.util, pwd as _pwd
    home = os.environ['HOME']
    def homefacts():
        out = {}
        for d in (auto, os.path.join(home, '.local/bin'), os.path.join(os.environ['XDG_CONFIG_HOME'], 'nfua', 'keys')):
            out[d] = sorted(os.listdir(d)) if os.path.isdir(d) else None
        out['xcape'] = open(xc).read()
        return out
    before = homefacts()
    bad_envs = [
        ('markers but no hidden screen', dict(os.environ, NFUA_HIDDEN_DISPLAY=''), 'without a hidden screen'),
        ('DISPLAY not the hidden screen', dict(os.environ, DISPLAY=':4242'), 'not the hidden screen'),
        ('every marker stripped, a test HOME', {'PATH': os.environ['PATH'], 'HOME': home, 'DISPLAY': os.environ['DISPLAY'],
                                                 'NFUA_COMMON': LIB}, 'not the real home'),
    ]
    for name, env, want in bad_envs:
        for args in ([], ['--undo']):
            r = subprocess.run([sys.executable, inst] + args, env=env, capture_output=True, text=True, timeout=60)
            check('guard: install.py %s with %s: refused (exit 1), nothing changed, stand-in xcape still runs' % (' '.join(args or ['(switch)']), name),
                  r.returncode == 1 and want in r.stdout and homefacts() == before and fx.poll() is None, r.stdout + r.stderr)
    for args in (['--dry-run'], ['--undo', '--dry-run']):
        r = subprocess.run([sys.executable, inst] + args, env=dict(os.environ, DISPLAY=':4242'), capture_output=True, text=True, timeout=60)
        check('guard: install.py %s where a real run is refused: only prints, nothing changed' % ' '.join(args),
              r.returncode == 0 and 'would:' in r.stdout and homefacts() == before and fx.poll() is None, r.stdout + r.stderr)
    spec = importlib.util.spec_from_file_location('nfua_keys_install', inst)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    realhome = _pwd.getpwuid(os.getuid()).pw_dir
    clean = {'HOME': realhome, 'PATH': '/usr/bin', 'DISPLAY': ':0'}
    harness = dict(os.environ)
    check('target_refusal: the harness with its throwaway home is allowed', mod.target_refusal(harness) == '', mod.target_refusal(harness))
    check('target_refusal: the user\'s own run (real HOME, no marker) is allowed', mod.target_refusal(clean) == '')
    check('target_refusal: a test run with the real HOME, or HOME / XDG_CONFIG_HOME inside the real .config / .local: refused',
          all(mod.target_refusal(dict(harness, **kw)) for kw in (
              {'HOME': realhome}, {'XDG_CONFIG_HOME': os.path.join(realhome, '.config')},
              {'HOME': os.path.join(realhome, '.local/share/x')}, {'XDG_CONFIG_HOME': os.path.join(realhome, '.config/x')})))
    check('target_refusal: each test marker alone with the real HOME is refused',
          all(mod.target_refusal(dict(clean, **{m: ':150'})) for m in mod.TEST_MARKERS), str(mod.TEST_MARKERS))
    check('target_refusal: hidden screen :0, an automation session, root, another HOME, another XDG_CONFIG_HOME: refused',
          mod.target_refusal(dict(harness, NFUA_HIDDEN_DISPLAY=':0', DISPLAY=':0')) and mod.target_refusal(dict(clean, CLAUDECODE='1')) and
          mod.target_refusal(clean, 0) and mod.target_refusal(dict(clean, HOME=home)) and
          mod.target_refusal(dict(clean, XDG_CONFIG_HOME=os.path.join(home, '.config'))))
    check('target_refusal: any CLAUDE*/ANTIGRAVITY_*/AGY_* variable alone with the real HOME is refused (audit H-03 / M-110)',
          all('automation session' in mod.target_refusal(dict(clean, **{v: '1'}))
              for v in ('CLAUDE_SESSION', 'CLAUDE_AGENT_X', 'CLAUDECODE', 'ANTIGRAVITY_AGENT', 'AGY_TOKEN')),
          [mod.target_refusal(dict(clean, **{v: '1'})) for v in ('CLAUDE_SESSION', 'ANTIGRAVITY_AGENT', 'AGY_TOKEN')])
    # main() calls nfua_common.automation.refuse() before anything else (install and --undo; not --dry-run):
    # a stand-in gate records the call and refuses; this switch's own rules are stubbed to stop, so a missing
    # call ends with exit 1 here instead of changing anything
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
    keep = (mod.automation, mod.target_refusal, mod.DRY, sys.argv)
    results = []
    try:
        mod.automation, mod.target_refusal, mod.DRY = _Gate, (lambda *a, **k: 'stand-in stop'), False
        for args in (['--no-start'], ['--undo', '--no-start']):
            sys.argv = [inst] + args
            try:
                results.append(mod.main())
            except SystemExit as e:
                results.append(('exit', e.code))
    finally:
        mod.automation, mod.target_refusal, mod.DRY, sys.argv = keep
    check('install.py main(): install and --undo call nfua_common.automation.refuse() first (exit 3), nothing changed',
          results == [('exit', 3), ('exit', 3)] and gate_calls == ['install.py', 'install.py'] and homefacts() == before and fx.poll() is None,
          (results, gate_calls))

    # ---- settings of the old name (throwaway home): copied once to ~/.config/nfua/keys
    import shutil
    newdir, olddir = os.path.dirname(CFG), os.path.join(os.environ['XDG_CONFIG_HOME'], 'win10keys')
    keep_cfg = json.load(open(CFG)) if os.path.exists(CFG) else {}
    shutil.rmtree(newdir)
    os.makedirs(olddir, exist_ok=True)
    with open(os.path.join(olddir, 'config.json'), 'w') as f:
        json.dump(dict(keep_cfg, timeout_ms=350), f)
    with open(os.path.join(olddir, 'install-state.json'), 'w') as f:
        json.dump({'installed': 'before the rename'}, f)
    r = subprocess.run([FRONT, '--get', 'timeout_ms'], capture_output=True, text=True, timeout=30)
    check('config move: the front end copies the old folder once (the old one stays as it is)', r.stdout.strip() == '350' and
          os.path.exists(os.path.join(newdir, '.migrated-from')) and os.path.exists(os.path.join(olddir, 'config.json')), r.stdout + r.stderr)
    with open(os.path.join(olddir, 'config.json'), 'w') as f:
        json.dump(dict(keep_cfg, timeout_ms=999), f)
    r = subprocess.run([FRONT, '--get', 'timeout_ms'], capture_output=True, text=True, timeout=30)
    check('config move: only once (a later change in the old folder is not copied again)', r.stdout.strip() == '350', r.stdout)

    def xfget(prop):
        xr = subprocess.run(['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', prop], capture_output=True, text=True)
        return xr.stdout.strip() if xr.returncode == 0 else None
    subprocess.run(['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', '/commands/custom/<Primary><Super>t',
                    '-n', '-t', 'string', '-s', '/bin/true old-pin'], capture_output=True)
    r = subprocess.run([sys.executable, inst], capture_output=True, text=True, timeout=60)
    time.sleep(0.3)
    home = os.environ['HOME']
    check('install: exit 0', r.returncode == 0, r.stdout + r.stderr)
    check('install: reversible Win+Ctrl+T and Win+Shift+C custom shortcuts bound',
          xfget('/commands/custom/<Primary><Super>t') == os.path.join(home, '.local/bin/nfua-keys --toggle-top')
          and xfget('/commands/custom/<Shift><Super>c') == os.path.join(home, '.local/bin/nfua-keys --pick-color'),
          (xfget('/commands/custom/<Primary><Super>t'), xfget('/commands/custom/<Shift><Super>c')))
    import glob
    moved = glob.glob(olddir + '.migrated-*')
    check('install: the old settings folder renamed to win10keys.migrated-<date>, the new one in use',
          not os.path.exists(olddir) and len(moved) == 1 and status().get('settings', {}).get('timeout_ms') == 350, str(moved) + str(status().get('settings')))
    check('install: its state file is in the new folder', os.path.exists(os.path.join(newdir, 'install-state.json')))
    check('install: stand-in xcape of this display stopped', fx.poll() is not None)
    check('install: every other xcape left alone', all(os.path.exists('/proc/%d' % q) for q in real), str(real))
    check('install: xcape autostart hidden, ours written', 'Hidden=true' in open(xc).read() and os.path.exists(os.path.join(auto, 'nfua-keys.desktop')))
    check('install: links in ~/.local/bin', os.path.realpath(os.path.join(home, '.local/bin/nfua-keys-watch')) == WATCH)
    check('install: helper runs', status().get('running') is True)
    check('install: files only inside the throwaway home', home.startswith(W) or '/.cache/' in home or home.startswith('/tmp'))
    tap_expect('install: tap fires', ['d%d' % L, 'u%d' % L], 1)
    r = subprocess.run([sys.executable, inst, '--undo'], capture_output=True, text=True, timeout=60)
    time.sleep(0.5)
    check('undo: exit 0', r.returncode == 0, r.stdout + r.stderr)
    check('undo: Win+Ctrl+T restored and Win+Shift+C removed',
          xfget('/commands/custom/<Primary><Super>t') == '/bin/true old-pin'
          and xfget('/commands/custom/<Shift><Super>c') is None,
          (xfget('/commands/custom/<Primary><Super>t'), xfget('/commands/custom/<Shift><Super>c')))
    check('undo: helper stopped, autostart and links gone', status().get('running') is False and not os.path.exists(os.path.join(auto, 'nfua-keys.desktop'))
          and not os.path.lexists(os.path.join(home, '.local/bin/nfua-keys-watch')))
    check('undo: xcape autostart shown again', 'Hidden=true' not in open(xc).read())
    check('undo: the old settings folder back under its own name; the new copy stays',
          os.path.exists(os.path.join(olddir, 'config.json')) and not glob.glob(olddir + '.migrated-*') and os.path.exists(CFG))
    mine = [q for q in own_standins('xcape', W) if q not in real]
    check('undo: xcape started again (stand-in)', len(mine) == 1, str(mine))
    # leftovers of the old names from before the rename: removed by the next switch
    with open(os.path.join(auto, 'win10keys.desktop'), 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=old\nExec=%s\n' % os.path.join(home, '.local/bin/win10keys-watch'))
    os.makedirs(os.path.join(home, '.local/bin'), exist_ok=True)
    for n in ('win10keys', 'win10keys-watch'):
        if not os.path.lexists(os.path.join(home, '.local/bin', n)):
            os.symlink(os.path.join(ROOT, 'nfua-keys'), os.path.join(home, '.local/bin', n))
    keep = os.path.join(home, '.local/bin', 'other-tool')
    with open(keep, 'w') as f:
        f.write('x')
    for q in mine:
        os.kill(q, signal.SIGTERM)                 # own stand-in, by pid
    mine = []
    r = subprocess.run([sys.executable, inst], capture_output=True, text=True, timeout=60)
    time.sleep(0.3)
    check('install over old-name leftovers: exit 0, old entry and old links gone, other files untouched, settings folder renamed again',
          r.returncode == 0 and not os.path.exists(os.path.join(auto, 'win10keys.desktop')) and os.path.exists(keep) and
          not any(os.path.lexists(os.path.join(home, '.local/bin', n)) for n in ('win10keys', 'win10keys-watch')) and
          not os.path.exists(olddir) and len(glob.glob(olddir + '.migrated-*')) == 1, r.stdout + r.stderr)
    r2 = subprocess.run([sys.executable, inst], capture_output=True, text=True, timeout=60)
    check('install run again over the live state: exit 0, nothing of the old name comes back', r2.returncode == 0 and
          not os.path.exists(olddir) and status().get('running') is True, r2.stdout + r2.stderr)
    r = subprocess.run([sys.executable, inst, '--undo'], capture_output=True, text=True, timeout=60)
    time.sleep(0.5)
    check('undo again: exit 0, settings folder back', r.returncode == 0 and os.path.exists(olddir), r.stdout + r.stderr)
    mine = [q for q in own_standins('xcape', W) if q not in real]
    os.unlink(keep)
    for q in mine:
        os.kill(q, signal.SIGTERM)                 # own stand-in, by pid
    check('undo: every other xcape still left alone', all(os.path.exists('/proc/%d' % q) for q in real), str(real))

    # undo after the xcape package was removed (stand-in: its Exec names a program that does not exist)
    gone = os.path.join(W, 'removed-package', 'xcape')
    with open(xc, 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=x\nExec=%s 600\nOnlyShowIn=XFCE;\n' % gone)
    r = subprocess.run([sys.executable, inst], capture_output=True, text=True, timeout=60)
    check('switch (for the xcape-removed case): exit 0, entry hidden, helper runs', r.returncode == 0 and 'Hidden=true' in open(xc).read()
          and status().get('running') is True, r.stdout + r.stderr)
    r = subprocess.run([sys.executable, inst, '--undo'], capture_output=True, text=True, timeout=60)
    time.sleep(0.5)
    check('undo with xcape not installed: exit 0, no traceback', r.returncode == 0 and 'Traceback' not in r.stderr, r.stdout + r.stderr)
    check('... says so: the lone tap does nothing, "sudo apt install xcape" is the user\'s step',
          'xcape is not installed' in r.stdout and 'does nothing' in r.stdout and 'sudo apt install xcape' in r.stdout, r.stdout)
    check('... helper stopped, our entry and links gone, xcape\'s entry stays hidden (no entry for a missing program)',
          status().get('running') is False and not os.path.exists(os.path.join(auto, 'nfua-keys.desktop')) and
          not os.path.lexists(os.path.join(home, '.local/bin/nfua-keys-watch')) and 'Hidden=true' in open(xc).read())
    tap_expect('... a lone tap then does nothing', ['d%d' % L, 'u%d' % L], 0)
    os.makedirs(os.path.dirname(gone), exist_ok=True)
    subprocess.run(['cc', '-o', gone, fake + '.c'], check=True)
    r = subprocess.run([sys.executable, inst, '--undo'], capture_output=True, text=True, timeout=60)
    time.sleep(0.5)
    mine = [q for q in own_standins('xcape', W) if q not in real]
    check('after "apt install xcape" (stand-in) a second undo shows the entry again and starts xcape', r.returncode == 0 and
          'Hidden=true' not in open(xc).read() and len(mine) == 1, r.stdout + r.stderr + str(mine))
    for q in mine:
        os.kill(q, signal.SIGTERM)                 # own stand-in, by pid
    check('every other xcape still left alone', all(os.path.exists('/proc/%d' % q) for q in real), str(real))

    # ---- M-123 #2 & #3: Always on Top (--toggle-top) + Win+Shift+C (--pick-color) + LockedHint preservation
    cw_bin = os.path.join(ROOT, 'tests', 'classwin')
    cw = subprocess.Popen([cw_bin, 'nfua-top-test'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        wid_line = cw.stdout.readline().strip()
        wid = int(wid_line)
        time.sleep(0.3)
        def wm_above(w_id):
            xp = subprocess.run(['xprop', '-id', str(w_id), '_NET_WM_STATE'], capture_output=True, text=True)
            return '_NET_WM_STATE_ABOVE' in xp.stdout

        tenv = dict(os.environ, NFUA_KEYS_TEST='1', NFUA_KEYS_TOAST_MS='200', NFUA_KEYS_LOCKED='0')
        check('test window initially not Always on Top', not wm_above(wid))
        r1 = subprocess.run([FRONT, '--toggle-top'], env=tenv, capture_output=True, text=True, timeout=15)
        time.sleep(0.1)
        check('--toggle-top sets _NET_WM_STATE_ABOVE on active window', r1.returncode == 0 and 'pinned' in r1.stdout and wm_above(wid),
              (r1.returncode, r1.stdout, r1.stderr))
        time.sleep(0.35)  # let toast exit cleanly
        r2 = subprocess.run([FRONT, '--toggle-top', '--no-toast'], env=tenv, capture_output=True, text=True, timeout=15)
        time.sleep(0.1)
        check('--toggle-top again removes _NET_WM_STATE_ABOVE', r2.returncode == 0 and 'unpinned' in r2.stdout and not wm_above(wid),
              (r2.returncode, r2.stdout, r2.stderr))

        # Stand-in snip for --pick-color
        snip_log = os.path.join(W, 'snip-pick.log')
        snip_stub = os.path.join(W, 'snip-stub')
        with open(snip_stub, 'w') as f:
            f.write('#!/usr/bin/env python3\nimport os, sys\nopen(%r, "w").write(" ".join(sys.argv[1:]) + "\\n" + ",".join(sorted(k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")))))\n' % snip_log)
        os.chmod(snip_stub, 0o755)
        penv = dict(tenv, NFUA_KEYS_SNIP=snip_stub, CLAUDECODE='1', ANTIGRAVITY_AGENT='1', AGY_X='1')
        rp = subprocess.run([FRONT, '--pick-color'], env=penv, capture_output=True, text=True, timeout=15)
        time.sleep(0.2)
        snip_out = open(snip_log).read() if os.path.exists(snip_log) else None
        check('--pick-color launches snip --pick-color with clean env (no CLAUDE/ANTIGRAVITY_/AGY_)',
              rp.returncode == 0 and snip_out == '--pick-color\n', (rp.returncode, rp.stderr, snip_out))

        # LockedHint / lock-screen bypass strictly prevented for BOTH --toggle-top and --pick-color!
        if os.path.exists(snip_log):
            os.unlink(snip_log)
        lenv = dict(penv, NFUA_KEYS_LOCKED='1')
        rl1 = subprocess.run([FRONT, '--toggle-top'], env=lenv, capture_output=True, text=True, timeout=15)
        rl2 = subprocess.run([FRONT, '--pick-color'], env=lenv, capture_output=True, text=True, timeout=15)
        time.sleep(0.1)
        check('lock screen (NFUA_KEYS_LOCKED=1) blocks --toggle-top and leaves _NET_WM_STATE_ABOVE unchanged',
              rl1.returncode != 0 and 'locked' in rl1.stderr.lower() and not wm_above(wid), (rl1.returncode, rl1.stderr))
        check('lock screen (NFUA_KEYS_LOCKED=1) blocks --pick-color and never launches snip',
              rl2.returncode != 0 and 'locked' in rl2.stderr.lower() and not os.path.exists(snip_log), (rl2.returncode, rl2.stderr))

        # Also test fake busctl LockedHint=true (no NFUA_KEYS_LOCKED override)
        fbin = os.path.join(W, 'fake-busctl')
        os.makedirs(fbin, exist_ok=True)
        busctl = os.path.join(fbin, 'busctl')
        with open(busctl, 'w') as f:
            f.write('#!/bin/sh\necho "b true"\n')
        os.chmod(busctl, 0o755)
        benv = {k: v for k, v in penv.items() if k != 'NFUA_KEYS_LOCKED'}
        benv['PATH'] = fbin + ':' + benv['PATH']
        benv['NFUA_KEYS_SNIP'] = snip_stub
        rb1 = subprocess.run([FRONT, '--toggle-top'], env=benv, capture_output=True, text=True, timeout=15)
        rb2 = subprocess.run([FRONT, '--pick-color'], env=benv, capture_output=True, text=True, timeout=15)
        check('logind LockedHint=true blocks --toggle-top and --pick-color',
              rb1.returncode != 0 and rb2.returncode != 0 and not wm_above(wid) and not os.path.exists(snip_log),
              (rb1.returncode, rb2.returncode, rb1.stderr, rb2.stderr))

        # Spoofed NFUA_KEYS_LOCKED=0 without NFUA_KEYS_TEST=1 cannot bypass LockedHint=true
        senv = dict(benv, NFUA_KEYS_LOCKED='0')
        senv.pop('NFUA_KEYS_TEST', None)
        senv.pop('NFUA_HIDDEN_DISPLAY', None)
        rs1 = subprocess.run([FRONT, '--toggle-top'], env=senv, capture_output=True, text=True, timeout=15)
        check('NFUA_KEYS_LOCKED=0 without NFUA_KEYS_TEST=1 does not bypass LockedHint=true',
              rs1.returncode != 0 and not wm_above(wid), (rs1.returncode, rs1.stderr))

        # Agent session on :0 outside test harness cannot invoke --pick-color
        aenv = {k: v for k, v in os.environ.items() if k not in ('NFUA_KEYS_TEST', 'NFUA_HIDDEN_DISPLAY', 'W10_HIDDEN_DISPLAY')}
        aenv.update(DISPLAY=':0', CLAUDECODE='1', ANTIGRAVITY_AGENT='1', AGY_X='1')
        ra = subprocess.run([FRONT, '--pick-color'], env=aenv, capture_output=True, text=True, timeout=15)
        check('--pick-color refused on :0 outside test harness from agent session',
              ra.returncode == 3 and 'refused' in ra.stderr.lower() and not os.path.exists(snip_log),
              (ra.returncode, ra.stderr))
    finally:
        cw.terminate()
        cw.wait(5)

    print('%d passed, %d failed' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
