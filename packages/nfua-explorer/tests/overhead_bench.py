"""Overhead of the copy window (offscreen, so drawing to the real screen is not counted).
Not run by `win10shell --test`: a benchmark (prints times, no pass / fail).
    python3 tests/overhead_bench.py
1) refresh cost with 1 and with 10 queued jobs, compact and More details;
2) the same 2 GiB copy with no window and with the window open: wall time and CPU.
Works in a throwaway folder in ~/.cache, removed at the end."""
import os, sys, time, shutil, tempfile, threading, resource
SB = tempfile.mkdtemp(prefix='w10over-', dir=os.path.expanduser('~/.cache'))
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(XDG_CONFIG_HOME=SB + '/cfg', QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, copydialog as CD, widgets as W
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setStyleSheet(W.STYLE)


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


class FakeJob:
    """Counters only, like a FileJob mid-copy (for refresh timing without real I/O)."""
    VERBS = core.FileJob.VERBS
    def __init__(self, i):
        self.mode, self.sources, self.dest = 'copy', [f'/x/src{i}/movie{i}.mkv'], f'/x/dst{i}'
        self.total, self.done, self.items_total, self.items_done = 80 << 30, 0, 3, 1
        self.measured, self.paused, self.asking, self.cancelled = True, False, False, False
        self.cur_name, self.by_bytes, self.write_step_mb, self.write_depth = f'movie{i}.mkv', True, 64, 3
    def cancel(self): self.cancelled = True
    def isRunning(self): return True


def refresh_cost(n, more):
    d = CD.JobsDialog()
    jobs = [FakeJob(i) for i in range(n)]
    for i, j in enumerate(jobs):
        d.add(j, waiting=i > 0)
    if d.toggle.more != more:
        d.toggle_details()
    d.show(); app.processEvents()
    d.timer.stop()
    times = []
    for k in range(300):
        jobs[0].done += 120 << 20
        t0 = time.perf_counter(); d.tick(); app.processEvents(); times.append(time.perf_counter() - t0)
    d.finish(); d.hide(); d.deleteLater(); app.processEvents()
    times.sort()
    return sum(times) / len(times) * 1000, times[int(len(times) * .95)] * 1000


try:
    print('1) one refresh (tick + repaint), offscreen:')
    for n in (1, 10):
        for more in (False, True):
            avg, p95 = refresh_cost(n, more)
            print(f'   {n:2} job{"s" if n > 1 else " "} {"More details" if more else "compact     "}: '
                  f"avg {avg:.2f} ms, 95% {p95:.2f} ms  ->  {avg * 10:.1f} ms of CPU per second (10 refreshes)")

    src = SB + '/src.bin'
    with open(src, 'wb') as f:
        block = os.urandom(64 << 20)
        for _ in range(32): f.write(block)                       # 2 GiB
    print('\n2) copying 2 GiB on this drive (best of 3), Step 64 MB x3:')
    for label, with_window in (('no window', False), ('window, compact', 'compact'), ('window, More details', 'more')):
        best = None
        for rep in range(3):
            out = SB + '/out'; shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
            os.sync()
            fd = os.open(src, os.O_RDONLY); os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED); os.close(fd)
            job = core.FileJob('copy', [src], out)
            d = None
            if with_window:
                d = CD.CopyDialog(job)
                if d.toggle.more != (with_window == 'more'):
                    d.toggle_details()
                d.show()
            c0, t0 = cpu(), time.perf_counter()
            job.start()
            while job.isRunning():
                app.processEvents(); time.sleep(0.005)
            job.wait()
            t, c = time.perf_counter() - t0, cpu() - c0
            if d:
                d.finish(); d.hide(); d.deleteLater(); app.processEvents()
            assert not job.errors and os.path.getsize(out + '/src.bin') == 2 << 30
            if best is None or t < best[0]:
                best = (t, c)
        print(f'   {label:22} {best[0]*1000:6.0f} ms  ({(2 << 30) / best[0] / 1e6:5.0f} MB/s), process CPU {best[1]*1000:6.0f} ms')
finally:
    shutil.rmtree(SB, ignore_errors=True)
    print('cleaned up' if not os.path.exists(SB) else 'LEFT ' + SB)
sys.stdout.flush(); os._exit(0)
