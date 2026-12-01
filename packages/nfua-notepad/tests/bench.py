"""Benchmark, not a test (not run by the suite; manual timings).

Open / typing / scrolling / find / save timings and memory for one file (offscreen).

    QT_QPA_PLATFORM=offscreen python3 tests/bench.py <file> [wrap|nowrap]

Edits happen in memory; the save goes to a temporary copy next to the sandbox, never to <file>."""
import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common as C
os.makedirs(C.SANDBOX, exist_ok=True)
os.environ["NFUA_NOTEPAD_SETTINGS"] = os.path.join(C.SANDBOX, "settings-bench.json")
os.environ["QT_QPA_PLATFORM"] = "offscreen"     # never the real desktop (the Xfce session exports xcb + DISPLAY)
os.environ.pop("DISPLAY", None)
import notepad as N
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
def rss():
    for l in open("/proc/self/status"):
        if l.startswith("VmRSS"): return int(l.split()[1]) // 1024
qa = QApplication(["np"])
app = N.NotepadApp(qa); app.set_style(False)
path, wrap = sys.argv[1], (sys.argv[2:3] or ["nowrap"])[0] == "wrap"
w = app.new_window(); w.resize(1600, 1000)
w.ed.set_wrap(wrap)
r0 = rss()
t0 = time.perf_counter()
w.open_path(path, confirmed=True)
# measure UI responsiveness during load: max gap between timer ticks
gaps = []; last = [time.perf_counter()]
def tick():
    now = time.perf_counter(); gaps.append(now - last[0]); last[0] = now
tm = QTimer(); tm.timeout.connect(tick); tm.start(10)
while w.loader is not None:
    qa.processEvents()
tm.stop()
w.ed.viewport().repaint()
t1 = time.perf_counter()
if os.environ.get("SUPER"):
    a = time.perf_counter(); w.a_super.setChecked(True); qa.processEvents()
    print(f"  Super User Mode on: {(time.perf_counter()-a)*1000:.0f} ms ({w.ed.lang.name})")
print(f"{os.path.basename(path)} wrap={wrap}: open {t1-t0:.2f}s, max UI stall during load {max(gaps or [0])*1000:.0f} ms, RSS +{rss()-r0} MB (total {rss()})")
ed = w.ed
ed.setFocus()
for where in ("start", "middle", "end"):
    if where == "middle":
        ed.set_cursor((len(ed.buf)//2, min(5000, len(ed.buf.line(len(ed.buf)//2))//2)))
    elif where == "end":
        ed.set_cursor(ed.doc_end())
    else:
        ed.set_cursor((0, 3))
    qa.processEvents()
    lat = []
    for i in range(15):
        a = time.perf_counter(); QTest.keyClick(ed, Qt.Key.Key_A); qa.processEvents(); lat.append(time.perf_counter() - a)
    for i in range(5):
        a = time.perf_counter(); QTest.keyClick(ed, Qt.Key.Key_Backspace); qa.processEvents(); lat.append(time.perf_counter() - a)
    lat.sort()
    print(f"  typing at {where}: median {lat[len(lat)//2]*1000:.1f} ms, max {lat[-1]*1000:.1f} ms")
for name, fn in [("Ctrl+End", lambda: QTest.keyClick(ed, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)),
                 ("Ctrl+Home", lambda: QTest.keyClick(ed, Qt.Key.Key_Home, Qt.KeyboardModifier.ControlModifier)),
                 ("PageDown", lambda: QTest.keyClick(ed, Qt.Key.Key_PageDown)),
                 ("thumb to middle", lambda: ed.verticalScrollBar().setValue(ed.verticalScrollBar().maximum()//2))]:
    a = time.perf_counter(); fn(); qa.processEvents(); print(f"  {name}: {(time.perf_counter()-a)*1000:.1f} ms")
a = time.perf_counter(); hit = ed.find("zzznotthere", False, True, True); print(f"  find miss (whole file, case-insens.): {(time.perf_counter()-a)*1000:.0f} ms")
ed.set_cursor((0,0))
a = time.perf_counter(); hit = ed.find("світ", False, True, False); print(f"  find hit: {(time.perf_counter()-a)*1000:.1f} ms -> {hit}")
a = time.perf_counter(); n = ed.replace_all("lorem", "LOREM", True); print(f"  replace all ({n:,}): {(time.perf_counter()-a)*1000:.0f} ms")
a = time.perf_counter(); ed.undo(); print(f"  undo replace all: {(time.perf_counter()-a)*1000:.0f} ms")
ed.select_all()
a = time.perf_counter(); s = ed.selected_text(); print(f"  select all + text: {(time.perf_counter()-a)*1000:.0f} ms ({len(s):,} chars)")
del s
import textio as T
outp = C.fenced(os.path.join(C.SANDBOX, "bench-save.out"))
a = time.perf_counter(); T.save_file(outp, ed.buf, w.enc); print(f"  save: {(time.perf_counter()-a)*1000:.0f} ms")
ed.undo(); ed.undo(); ed.undo()
while ed.can_undo(): ed.undo()
T.save_file(outp, ed.buf, w.enc)
print("  unedited save byte-identical:", open(outp,"rb").read() == open(path,"rb").read())
os.unlink(outp)
