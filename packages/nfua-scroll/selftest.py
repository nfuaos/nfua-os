#!/usr/bin/python3
"""nfua-scroll --selftest: a window that only COUNTS what the wheel delivers. It changes nothing.

Roll the wheel over the window. One notch of the mouse arrives as one wheel event; the event
says how many steps it is worth (120 units = 1 step). With the patched driver and N lines every
event must be worth exactly N steps. The window shows notches seen, steps delivered, the factor
the helper has set, and every event that was not a whole multiple.
"""
import fcntl, json, os, signal, sys, time


_last_refresh = 0.0


class Counter:
    """Pure counting (tested in tests/test_selftest.py). delta: wheel units of one event, 120 = one step."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.events = 0; self.units_up = 0; self.units_down = 0; self.irregular = 0; self.per_event = {}

    def add(self, delta, factor):
        if delta == 0:
            return
        self.events += 1
        if delta > 0:
            self.units_up += delta
        else:
            self.units_down += -delta
        steps = abs(delta) / 120.0
        key = ('%g' % steps)
        self.per_event[key] = self.per_event.get(key, 0) + 1
        if factor and abs(delta) != 120 * factor:
            self.irregular += 1

    @property
    def steps(self):
        return (self.units_up + self.units_down) / 120.0

    def verdict(self, factor):
        if not self.events:
            return 'Roll the wheel over this window.'
        if not factor:
            return 'The helper is not running: nothing to compare with (plain wheel expected: 1 step per notch).'
        if self.irregular == 0:
            return 'OK: every one of the %d notches gave exactly %d step%s.' % (self.events, factor, '' if factor == 1 else 's')
        return 'NOT exact: %d of %d wheel events were not worth %d step%s (steps per event: %s).' % (
            self.irregular, self.events, factor, '' if factor == 1 else 's',
            ', '.join('%s x %d' % (k, v) for k, v in sorted(self.per_event.items())))


def _refresh_status(base):
    """Ask the running helper on this display to refresh status.json (rate-limited)."""
    global _last_refresh
    now = time.monotonic()
    if now - _last_refresh < 0.15:
        return
    _last_refresh = now
    try:
        lfd = os.open(base + '.lock', os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return
    pid = None
    try:
        try:
            fcntl.flock(lfd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(lfd, fcntl.LOCK_UN)
        except OSError:
            try:
                pid = int(os.pread(lfd, 32, 0).split()[0])
            except (OSError, ValueError, IndexError):
                pid = None
    finally:
        os.close(lfd)
    if not pid:
        return
    try:
        exe = os.path.basename(os.readlink('/proc/%d/exe' % pid)).replace(' (deleted)', '')
    except OSError:
        return
    if exe != 'nfua-scroll-watch':
        return
    st_path = base + '.status.json'
    try:
        before = os.stat(st_path).st_mtime_ns
    except OSError:
        before = 0
    try:
        os.kill(pid, signal.SIGUSR1)
    except OSError:
        return
    end = time.monotonic() + 0.2
    while time.monotonic() < end:
        try:
            if os.stat(st_path).st_mtime_ns != before:
                break
        except OSError:
            pass
        time.sleep(0.005)


def helper_factor():
    """(factor in force or None, text) from the helper's status file. Read only."""
    rt = os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
    disp = os.environ.get('DISPLAY', '').rpartition(':')[2].split('.')[0]
    base = os.path.join(rt, 'nfua-scroll_%s' % (disp if disp.isdigit() else 'none'))
    _refresh_status(base)
    try:
        with open(base + '.status.json') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None, 'helper not running'
    if d.get('driver') != 'patched':
        return 1, 'driver without the property: plain wheel'
    return int(d.get('factor') or 1), 'rule: %s' % d.get('active_rule', '')


def main():
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

    app = QApplication(sys.argv[:1])
    app.setApplicationName('nfua-scroll-selftest')
    counter = Counter()

    class Win(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle('Wheel self-test (counts only)')
            self.resize(760, 420)
            lay = QVBoxLayout(self)
            self.info = QLabel(); self.info.setWordWrap(True)
            self.counts = QLabel(); self.counts.setTextFormat(Qt.TextFormat.PlainText)
            self.result = QLabel(); self.result.setWordWrap(True)
            btn = QPushButton('&Start again')
            btn.clicked.connect(self.again)
            for w in (self.info, self.counts, self.result):
                lay.addWidget(w)
            lay.addStretch(1)
            lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
            self.factor, self.why = None, ''
            self.show_all()
            QTimer.singleShot(400, self.show_all)          # the helper needs a moment to see this window active

        def again(self):
            counter.reset()
            self.show_all()

        def show_all(self):
            self.factor, self.why = helper_factor()
            self.info.setText('Roll the wheel over this window, for example 20 notches up, then 20 down, slowly and fast. '
                              'Hold no key. This window only counts.')
            self.counts.setText('Factor set by the helper now: %s   (%s)\n'
                                'Wheel notches seen (events): %d\n'
                                'Steps delivered: %g   (up %g, down %g)' % (
                                    self.factor if self.factor else 'unknown', self.why, counter.events, counter.steps,
                                    counter.units_up / 120.0, counter.units_down / 120.0))
            self.result.setText(counter.verdict(self.factor))
            dump = os.environ.get('NFUA_SCROLL_SELFTEST_DUMP')       # test hook: what the window shows
            if dump:
                with open(dump + '.tmp', 'w') as f:
                    json.dump({'events': counter.events, 'steps': counter.steps, 'irregular': counter.irregular,
                               'factor': self.factor, 'verdict': counter.verdict(self.factor)}, f)
                os.replace(dump + '.tmp', dump)

        def wheelEvent(self, e):
            if e.modifiers() != Qt.KeyboardModifier.NoModifier:
                self.result.setText('A modifier key is held: not counted (with a modifier the wheel is 1 step per notch on purpose).')
                return
            self.factor, self.why = helper_factor()
            counter.add(e.angleDelta().y(), self.factor)
            self.show_all()

    w = Win()
    w.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
