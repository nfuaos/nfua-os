"""Offscreen test of copydialog.py with a real FileJob, fenced to a temp sandbox.
    python3 tests/copydialog_test.py      (SHOTS=<dir> also saves screenshots)"""
import os, sys, time, tempfile, shutil
SB = tempfile.mkdtemp(prefix='w10copy-', dir=os.path.expanduser('~/.cache'))
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(HOME=SB, XDG_CONFIG_HOME=SB + '/cfg', QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, copydialog as CD, widgets as W
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer
SHOTS = os.environ.get('SHOTS') or SB
app = QApplication(sys.argv); app.setStyleSheet(W.STYLE)
real = os.path.realpath(SB)
def fenced(p): return os.path.realpath(p).startswith(real + os.sep)
ok = True
def check(cond, msg):
    global ok
    print(('PASS ' if cond else 'FAIL ') + msg); ok &= bool(cond)
def pump_until(cond, secs):
    end = time.time() + secs
    while not cond() and time.time() < end:
        app.processEvents(); time.sleep(0.01)

try:
    # long folder names on purpose: the dialog must stay WIDTH wide
    src = SB + '/Downloads from the old laptop before reinstall 2019'
    dst = SB + '/Desktop with a very long folder name too'
    os.makedirs(src); os.makedirs(dst)
    for i in range(6):
        with open(f'{src}/video_{i}.mkv', 'wb') as f: f.write(os.urandom(24 << 20))
    os.rename(f'{src}/video_5.mkv', f'{src}/video_5 with an extremely long file name that would never fit in the details row.mkv')
    open(dst + '/video_3.mkv', 'wb').write(b'old')            # one conflict
    srcs = sorted(os.path.join(src, n) for n in os.listdir(src))
    assert all(map(fenced, srcs + [dst]))

    # slow the copy down (1 MiB steps, variable speed so the graph has a shape)
    core.FileJob.COPY_CHUNK = 1 << 20
    orig_tick = core.FileJob._tick
    def slow_tick(self, name, force=False):
        time.sleep(0.025 + 0.05 * ((self.done // (8 << 20)) % 3 == 1))
        orig_tick(self, name, force)
    core.FileJob._tick = slow_tick
    orig_copy = core.FileJob._copy_file
    def fenced_copy(self, s, d, *a, **k):
        assert fenced(s) and fenced(d), (s, d)
        return orig_copy(self, s, d, *a, **k)
    core.FileJob._copy_file = fenced_copy

    job = core.FileJob('copy', srcs, dst)
    dlg = CD.CopyDialog(job)
    answers = []
    def on_conflict(s, d):
        r = CD.ReplaceDialog(s, d, dlg, job=job)
        r.show(); app.processEvents(); r.grab().save(SHOTS + '/replace.png')
        answers.append(r.width()); r.hide(); job.answer('replace', False)
    job.conflict.connect(on_conflict)
    done = []
    job.finished_job.connect(lambda c, e: done.append((c, e)))
    CD._save_more(False); dlg.set_more(False)
    dlg.show(); job.start()
    shots, widths, paused_at = [], [], []
    def shot(name):
        app.processEvents(); dlg.grab().save(SHOTS + f'/{name}.png'); shots.append(name); widths.append(dlg.width())
    small = []
    seq = [(2.2, lambda: (small.append((dlg.time_small.text(), dlg.speed_small.text(), dlg.items_small.text())), shot('fewer'))), (0.1, dlg.toggle_details), (1.5, lambda: shot('more')),
           (0.1, dlg.toggle_pause), (0.8, lambda: shot('paused')), (0.0, lambda: paused_at.append(job.done)),
           (0.8, lambda: paused_at.append(job.done)), (0.0, dlg.toggle_pause), (1.0, lambda: shot('resumed'))]
    t = 0
    for d, fn in seq:
        t += d; QTimer.singleShot(int(t * 1000), fn)
    pump_until(lambda: not job.isRunning() and done, 90)
    dlg.finish()
    created, errors = done[0] if done else (None, ['timeout'])
    check(done and not errors, f'job finished without errors {errors}')
    check(all(os.path.getsize(p) == 24 << 20 for p in (os.path.join(dst, os.path.basename(s)) for s in srcs)),
          'all 6 files copied, conflict replaced')
    check(answers and answers[0] == CD.WIDTH, f'one Replace question, {CD.WIDTH} px wide {answers}')
    check(len(paused_at) == 2 and paused_at[0] == paused_at[1], f'no bytes copied while paused {paused_at}')
    check(job.items_total == 6 and job.items_done == 6, f'items counted {job.items_done}/{job.items_total}')
    check(shots == ['fewer', 'more', 'paused', 'resumed'], f'screenshots {shots}')
    check(small and small[0][0].startswith('Time remaining: About ') and small[0][1].startswith('Speed: ')
          and small[0][1].endswith('MB/s') and small[0][2].startswith('Items remaining: '),
          f'compact view shows time, speed and items remaining {small}')
    check(widths and all(w == CD.WIDTH for w in widths), f'dialog stays {CD.WIDTH} px wide with long names {set(widths)}')
    cost = sorted(dlg.tick_cost)
    avg = sum(cost) / max(len(cost), 1) * 1000
    p95 = cost[int(len(cost) * 0.95)] * 1000 if cost else 0
    print(f'     refresh cost: {len(cost)} refreshes, avg {avg:.2f} ms, 95% {p95:.2f} ms, max {cost[-1]*1000 if cost else 0:.2f} ms')
    check(cost and avg < 2 and p95 < 4, 'refresh (10x a second) costs under 2 ms on average')
    check(CD.fmt_remaining(42) == 'About 45 seconds' and CD.fmt_remaining(58) == 'About 1 minute'
          and CD.fmt_remaining(3700) == 'About 1 hour and 2 minutes', 'time wording')

    # write-mode button: cycles, remembered, reaches the running copy, RAM figure shown
    os.makedirs(SB + '/Desktop5')
    job5 = core.FileJob('copy', srcs[:2], SB + '/Desktop5')
    d5 = CD.CopyDialog(job5); d5.show(); job5.start(); pump_until(lambda: job5.done > 0, 10)
    if d5.toggle.more:
        d5.toggle_details()
    app.processEvents()
    check(not d5.step_btn.isVisible() and not d5.depth_btn.isVisible(), 'write settings hidden in the compact view')
    d5.toggle_details(); app.processEvents()
    check(d5.step_btn.isVisible() and d5.depth_btn.isVisible(), 'write settings shown in More details')
    seen = []
    for _ in range(7):
        d5.step_btn.clicked.emit(); app.processEvents()
        seen.append((d5.write_step, job5.write_step_mb, CD.write_settings()[0], d5.step_btn.text()))
    depths = []
    d0 = d5.write_depth
    check(d0 == 3, f'default in flight is 3x {d0}')
    for _ in range(8):
        d5.depth_btn.clicked.emit(); app.processEvents()
        depths.append((d5.write_depth, job5.write_depth, CD.write_settings()[1]))
    pump_until(lambda: False, 0.5)
    check([a for a, *_ in seen] == [128, 256, 512, 1024, 0, -1, 64] and all(a == b == c for a, b, c, _ in seen)
          and seen[3][3] == 'Step: 1 GB' and seen[4][3] == 'Step: RAM cache' and seen[5][3] == 'Step: plain copier',
          f'step setting cycles 64..1 GB..RAM cache, saved, applied live {[x[3] for x in seen]}')
    check([a for a, *_ in depths] == [(d0 + k - 1) % 8 + 1 for k in range(1, 9)] and all(a == b == c for a, b, c in depths)
          and d5.step_btn.isVisible() and d5.depth_btn.isVisible() and d5.depth_btn.text() == f'In flight: {d0}\u00d7',
          f'in-flight setting cycles 1..8, saved, applied live {depths}')
    d5.write_step = 1024; d5.next_step(); app.processEvents()      # -> RAM cache
    check(not d5.depth_btn.isVisible(), 'in-flight setting hidden for RAM cache')
    d5.next_step(); app.processEvents()
    cg = d5.panel.compact.layout()
    pos = lambda w: cg.getItemPosition(cg.indexOf(w))[:2]
    check(pos(d5.panel.items_small) == (0, 0) and pos(d5.panel.speed_small) == (0, 1) and pos(d5.panel.time_small) == (1, 0)
          and not hasattr(d5.panel, 'ram_small') and not hasattr(d5.panel, 'v_ram'),
          'compact rows: items | speed, then time; no RAM figure')
    dg = d5.panel.details.layout()
    order = [dg.itemAtPosition(r, 0).widget().text() for r in range(dg.rowCount())]
    check(order == ['Name:', 'Items remaining:', 'Time remaining:'], f'details order {order}')
    d5.cancel(); pump_until(lambda: not job5.isRunning(), 20)
    jd = core.FileJob('delete', [SB + '/nothing-here'], None)
    d6 = CD.CopyDialog(jd); d6.show(); app.processEvents()
    check(not d6.step_btn.isVisible() and not d6.depth_btn.isVisible(), 'no write settings for delete jobs')
    d6.finish(); d6.hide()

    CD._set_pref('write_step', None); CD._set_pref('write_depth', None); CD._set_pref('write_mode', 'pipeline256')
    check(CD.write_settings() == (256, 3), f'old "Pipeline 3x256" choice carried over {CD.write_settings()}')
    CD._set_pref('write_mode', None)

    # a queued job cancelled while waiting leaves the window at once
    class FJ:
        VERBS = core.FileJob.VERBS
        def __init__(s, i):
            s.mode, s.sources, s.dest = 'copy', [f'/x/a{i}/f'], f'/x/b{i}'
            s.total, s.done, s.items_total, s.items_done, s.measured = 100, 10, 1, 0, True
            s.paused = s.asking = s.cancelled = False
            s.cur_name, s.by_bytes, s.write_step_mb, s.write_depth = 'f', True, 64, 3
        def cancel(s): s.cancelled = True
        def isRunning(s): return True
    q = CD.JobsDialog(); j1, j2 = FJ(1), FJ(2)
    q.add(j1); q.add(j2, waiting=True); q.show(); q.tick(); app.processEvents()
    t_before = q.windowTitle()
    q.panels[j2].cancel(); q.tick(); app.processEvents()
    check(t_before == '2 operations' and list(q.panels) == [j1] and j2.cancelled and not j1.cancelled
          and q.windowTitle().endswith('% complete'), f'cancelled waiting job removed at once ({t_before!r} -> {q.windowTitle()!r})')
    q.started(j2)          # its turn comes later: must not bring it back or re-enable Pause
    check(list(q.panels) == [j1], 'cancelled job does not come back when its turn comes')
    q.finish(); q.hide()

    # folder in the way: only Skip / Keep both are offered
    os.makedirs(SB + '/fw/dst/clip.mkv'); open(SB + '/fw/clip.mkv', 'w').write('x')
    rd = CD.ReplaceDialog(SB + '/fw/clip.mkv', SB + '/fw/dst/clip.mkv')
    rf = CD.ReplaceDialog(SB + '/fw/clip.mkv', srcs[0])
    check(rd.options == ['skip', 'keep'] and rd.windowTitle() == 'Skip or Keep Both' and rf.options == ['replace', 'skip', 'keep'],
          f'folder in the way: question offers {rd.options}; a file in the way offers {rf.options}')
    if os.environ.get('SHOTS'):
        rd.show(); app.processEvents(); rd.grab().save(SHOTS + '/folder-in-way.png'); rd.hide()

    # graph memory stays flat over a very long job; painting stays cheap
    g = CD.SpeedGraph(); g.resize(700, 152)
    for i in range(200000):
        g.add(i / 200000, 50e6 + (i % 977) * 1e4)
    from PyQt6.QtGui import QPixmap
    pm = QPixmap(700, 152); t0 = time.perf_counter()
    for _ in range(50):
        g.render(pm)
    paint = (time.perf_counter() - t0) / 50 * 1000
    check(len(g.vals) == CD.SpeedGraph.BUCKETS and paint < 3, f'graph: {len(g.vals)} points after 200k updates, paint {paint:.2f} ms')

    # empty files only: shows 100 %, not "Calculating..." forever
    e = SB + '/empty'; os.makedirs(e + '/in'); open(e + '/in/a', 'w').close(); os.makedirs(e + '/out')
    j3 = core.FileJob('copy', [e + '/in'], e + '/out'); d3 = CD.CopyDialog(j3); d3.show(); j3.run(); d3.tick()
    check(d3.pct.text() == '100% complete', f'empty files: {d3.pct.text()!r}')

    # cancel with the real copy code: no partial file, buttons disabled
    os.makedirs(SB + '/Desktop2')
    job2 = core.FileJob('copy', srcs[:2], SB + '/Desktop2')
    d2 = CD.CopyDialog(job2); d2.show(); job2.start(); time.sleep(0.3); d2.cancel()
    pump_until(lambda: not job2.isRunning(), 20)
    left = os.listdir(SB + '/Desktop2')
    check(not job2.isRunning() and all(os.path.getsize(SB + '/Desktop2/' + n) == 24 << 20 for n in left)
          and not d2.btn_cancel.isEnabled(), f'cancel leaves no partial file {left}')

    # a Replace question closes itself when the job is cancelled meanwhile
    os.makedirs(SB + '/Desktop3'); open(SB + '/Desktop3/video_0.mkv', 'wb').write(b'old')
    job4 = core.FileJob('copy', srcs[:1], SB + '/Desktop3')
    asked = []
    def ask(s, d):
        r = CD.ReplaceDialog(s, d, None, job=job4); asked.append(r); r.show()
        QTimer.singleShot(300, job4.cancel)
        r.exec(); job4.answer(r.choice, False)
    job4.conflict.connect(ask)
    job4.start()
    pump_until(lambda: asked and not job4.isRunning(), 10)
    check(asked and not asked[0].isVisible() and not job4.isRunning()
          and open(SB + '/Desktop3/video_0.mkv', 'rb').read() == b'old', 'Replace question closes when the copy is cancelled')
finally:
    shutil.rmtree(SB, ignore_errors=True)
testing.qt_exit(0 if ok else 1)
