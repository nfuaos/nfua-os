"""Wave B1 G2 / G2b (2026-11-27): links of a copy window started from the desktop open phone and
camera folders where they are; Esc closes Personalize for good (it opens again); a picture that
arrives after its window or tile is gone, or after a newer one, is dropped; a broken config.json
never loses a rename of a built-in icon; an imported icon layout is checked field by field; & in
names shown in the desktop menu stays a character.  Offscreen, private HOME and config folder,
own Explorer socket; the end-to-end part starts the Explorer's own run.py in the sandbox with the
Explorer's stand-in gio (tests/stand_in_gio.py) playing a phone.  Nothing real is looked at or
changed.        python3 tests/test_robust.py"""
import atexit, json, os, pwd, shutil, subprocess, sys, tempfile, time, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfd-robust-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", "Desktop", "Templates",
          "Pictures"):
    os.makedirs(H + "/" + d)
for d in ("bin", "gio", "run"):
    os.makedirs(SB + "/" + d)
os.chmod(SB + "/run", 0o700)
for k in ("DISPLAY", "WAYLAND_DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)
CFG = SB + "/excfg.json"
DCFG = SB + "/dcfg"
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB + "/run", QT_QPA_PLATFORM="offscreen",
                  QT_NO_XDG_DESKTOP_PORTAL="1",
                  NFUA_EXPLORER_CONFIG=CFG, NFUA_EXPLORER_SERVER=SB + "/run/ex.sock", NFUA_DESKTOP_FENCE=H,
                  NFUA_DESKTOP_CONFIG_DIR=DCFG)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
json.dump({"view": "details"}, open(CFG, "w"))
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:600]), flush=True)
    if not cond:
        fails.append(name)


EXPLORER_PROC = []


def _cleanup():
    for p in EXPLORER_PROC:                 # our own Explorer, by its pid
        if p.poll() is None:
            p.kill()
            p.wait(5)
    shutil.rmtree(SB, ignore_errors=True)


atexit.register(_cleanup)                   # also when a check dies with an exception


def finish():
    _cleanup()
    print("%d checks, %d failed -> %s" % (count[0], len(fails), "ALL OK" if not fails else "FAILED: " + "; ".join(fails)),
          flush=True)
    os._exit(1 if fails else 0)


from PyQt6 import sip                                   # noqa: E402
from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, Qt   # noqa: E402
from PyQt6.QtGui import QColor, QImage                  # noqa: E402
from PyQt6.QtTest import QTest                          # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget       # noqa: E402
app = QApplication([])
import bridge                                           # noqa: E402
import config as C                                      # noqa: E402
import layout as L                                      # noqa: E402
import layoutsdlg                                       # noqa: E402
import menus                                            # noqa: E402
import personalize as P                                 # noqa: E402
import snapshots                                        # noqa: E402
from bridge import EX, core                             # noqa: E402
from view import DesktopView                            # noqa: E402
errs = []
sys.excepthook = lambda t, v, tb: errs.append("".join(traceback.format_exception(t, v, tb)))


def pump(sec, cond=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        if cond and cond():
            return True
        time.sleep(0.01)
    return bool(cond and cond())


try:
    ex_cfg = bridge.setup(app)
    settings, _err = C.load()
    host = bridge.Host(ex_cfg, H + "/Desktop")
    view = DesktopView(host, settings, L.Store(C.POSITIONS))
    view.resize(1600, 900)
    pump(1.0)
except Exception:
    check("the desktop builds offscreen", False, traceback.format_exc())
    finish()
sys.excepthook = lambda t, v, tb: errs.append("".join(traceback.format_exception(t, v, tb)))

# =============================================================== phone / camera links (G2)
PHONE = "mtp://Phone_1/"
LINK = PHONE + "Internal storage/DCIM"                 # as a copy window's link carries it
LINK_URI = PHONE + "Internal%20storage/DCIM"
asked, spawned = [], []
real_hand_over, real_spawn = bridge.EXRUN.hand_over, core._spawn
bridge.EXRUN.hand_over = lambda msg: (asked.append(msg), True)[1]
if not hasattr(EX, "open_job_folder"):
    check("the Explorer's copy window links go through explorer.open_job_folder", False, EX.__file__)
else:
    EX.open_job_folder(LINK)
    check("a phone folder link of a copy window asks the Explorer for that folder (was This PC)",
          asked == ["OPEN\t" + LINK_URI + "\n"], asked)
    asked.clear()
    EX.open_job_folder("gphoto2://[usb:002,004]/DCIM/100CANON")
    check("... a camera folder too (its odd host kept as it is)",
          asked == ["OPEN\tgphoto2://[usb:002,004]/DCIM/100CANON\n"], asked)
    asked.clear()
    bridge.open_in_explorer(("dev", PHONE, ""))
    check("... the top of a phone: its address", asked == ["OPEN\t" + PHONE + "\n"], asked)
    asked.clear()
    EX.open_job_folder(H + "/Desktop")
    check("... a plain folder is unchanged", asked == ["OPEN\t" + H + "/Desktop\n"], asked)
    bridge.EXRUN.hand_over = lambda msg: False         # no Explorer runs: run.py is started with it
    core._spawn = lambda argv, **kw: (spawned.append(argv), True)[1]
    EX.open_job_folder(LINK)
    check("... with no Explorer running, run.py is started with the address",
          spawned and spawned[-1][1:] == [os.path.join(bridge.EXPLORER_DIR, "run.py"), LINK_URI], spawned)
bridge.EXRUN.hand_over, core._spawn = real_hand_over, real_spawn

# end to end: the Explorer's own run.py, its stand-in phone, the desktop's link
stand_in = os.path.join(bridge.EXPLORER_DIR, "tests", "stand_in_gio.py")
ex_knows = False
try:
    ex_knows = EX.start_target(LINK_URI)[0][0] == "dev"
except Exception:
    pass
if not ex_knows or not os.path.isfile(stand_in):
    print("SKIP end to end with the Explorer's stand-in phone: the Explorer at %s does not open a phone "
          "address from outside yet (needs Explorer dev 1b1aafb); run paired with its tree" % bridge.EXPLORER_DIR,
          flush=True)
else:
    tree = SB + "/phone"
    os.makedirs(tree + "/Internal storage/DCIM")
    open(tree + "/Internal storage/DCIM/IMG_0001.jpg", "wb").write(b"A" * 100)
    json.dump({"devices": [{"uri": PHONE, "label": "Phone", "monitor": "MTP", "mounted": True, "tree": tree}]},
              open(SB + "/gio/state.json", "w"))
    shutil.copy(stand_in, SB + "/bin/gio")
    os.chmod(SB + "/bin/gio", 0o755)
    json.dump({"local": [], "network": [], "devices": "gio"}, open(SB + "/drives.json", "w"))
    env = dict(os.environ, GIO_FAKE=SB + "/gio", NFUA_EXPLORER_FAKE_DRIVES=SB + "/drives.json",
               PATH=SB + "/bin:/usr/bin:/bin")
    run_py = os.path.join(bridge.EXPLORER_DIR, "run.py")
    log = open(SB + "/explorer.log", "w")
    p = subprocess.Popen(["/usr/bin/python3", run_py, "--background", "--in-unit"], env=env, cwd=H,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    EXPLORER_PROC.append(p)

    def status():
        r = subprocess.run(["/usr/bin/python3", run_py, "--status"], env=env, cwd=H, capture_output=True,
                           text=True, timeout=20)
        try:
            return json.loads(r.stdout)
        except ValueError:
            return {}

    up = pump(20, lambda: real_hand_over("PING") or p.poll() is not None)
    check("the sandbox Explorer answers", up and p.poll() is None, open(SB + "/explorer.log").read()[-800:])
    if up and p.poll() is None:
        EX.open_job_folder(LINK)                     # the desktop's own way: bridge -> OPEN on the socket
        wins = []

        def at_phone():
            wins[:] = [w for w in status().get("windows", []) if w.get("location") == "dev"]
            return bool(wins)
        pump(15, at_phone)
        check("end to end: the Explorer opens the phone folder the link names (stand-in phone)",
              wins and wins[-1].get("path") == LINK_URI, (wins, status().get("windows")))
        real_hand_over("QUIT")
        pump(5, lambda: p.poll() is not None)

# =============================================================== Esc closes Personalize for good
P.WP_preview = P.WP.preview
d1 = P.show(view)
pump(0.5)
QTest.keyClick(d1, Qt.Key.Key_Escape)
pump(1.0)
check("Esc closes Personalize", sip.isdeleted(d1) or not d1.isVisible())
check("... and stops following the theme / the desktop", d1.colours._stop is None and not P._open,
      (d1.colours._stop, P._open))
try:
    d2 = P.show(view)
    pump(0.3)
    ok = not sip.isdeleted(d2) and d2.isVisible() and d2 is not d1
except RuntimeError as ex:
    d2, ok = None, False
    errs.append(repr(ex))
check("Personalize opens again after Esc (it never did)", ok, errs[-1:])
if d2 is not None and not sip.isdeleted(d2):
    d2.close()
    pump(0.5)
try:
    d3 = P.show(view)
except RuntimeError:                               # (the old code: go on with a fresh window)
    d3 = None
pump(0.3)
check("... and after Close", d3 is not None and not sip.isdeleted(d3) and d3.isVisible())
if d3 is None:
    P._open.clear()
    d3 = P.show(view)
    pump(0.3)

# a picture that arrives late: only the newest tile survives, never into a window that is gone
order = []


def slow_then_fast(path, style, color, size):
    n = len(order)
    order.append(path)
    time.sleep(0.8 if n == 0 else 0.05)
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    img.fill(QColor("#ff0000" if n == 0 else "#0000ff"))
    return img


P.WP.preview = slow_then_fast
slow_pic = os.path.join(H, "Pictures", "slow.png")
fast_pic = os.path.join(H, "Pictures", "fast.png")
open(slow_pic, "wb").write(b"x")
open(fast_pic, "wb").write(b"x")
d3.fill_thumbs([slow_pic], "picture", slow_pic, [])  # slow (red)
pump(0.1)
d3.fill_thumbs([fast_pic], "picture", fast_pic, [])  # replaces slow tile with fast (blue)
pump(2.0, lambda: len(order) >= 2)
pump(1.2)
pm = d3.thumbs[0].pm if d3.thumbs else None
col = pm.toImage().pixelColor(0, 0).name() if pm is not None and not pm.isNull() else None
check("an older thumbnail that finishes last does not replace the newer one", col == "#0000ff" and not errs, (col, order, errs))
order.clear()
errs.clear()
d3.fill_thumbs([slow_pic], "picture", slow_pic, [])  # slow, then the window goes
pump(0.1)
d3.close()
pump(2.0)
check("a thumbnail that arrives after Personalize closed is dropped without an error", not errs, errs[-1:])
P.WP.preview = P.WP_preview

parent = QWidget()
t = P.Thumb(H + "/Pictures/none.png")
t.setParent(parent)
sip.delete(t)
try:
    t._ready(QImage(4, 4, QImage.Format.Format_RGB32))
    ok = True
except RuntimeError as ex:
    ok = False
    errs.append(repr(ex))
check("a tile's picture arriving after the tile was removed is dropped", ok, errs[-1:])
errs.clear()

# =============================================================== Esc on Icon layouts
dl = layoutsdlg.show(view)
pump(0.3)
QTest.keyClick(dl, Qt.Key.Key_Escape)
pump(1.0)
try:
    dl2 = layoutsdlg.show(view)
    pump(0.3)
    ok = not sip.isdeleted(dl2) and dl2.isVisible()
except RuntimeError as ex:
    dl2, ok = None, False
    errs.append(repr(ex))
check("Icon layouts opens again after Esc", ok, errs[-1:])
if dl2 is not None and not sip.isdeleted(dl2):
    dl2.close()
    pump(0.3)

# =============================================================== rename with a broken config.json
row = view.row_ids.index("::pc") if "::pc" in view.row_ids else -1
check("This PC is on the desktop", row >= 0, view.row_ids)
os.makedirs(os.path.dirname(C.CONFIG), exist_ok=True)
open(C.CONFIG, "w").write('{"icon_size": 48, broken')
try:
    view.commit_rename(view.model().index(row, 0), "My Computer")
    ok = True
except Exception:
    ok = False
    errs.append(traceback.format_exc())
try:
    saved = json.load(open(C.CONFIG))
except (OSError, ValueError):
    saved = None
check("renaming This PC with a broken config.json saves the name (no exception)",
      ok and isinstance(saved, dict) and saved.get("special_names") == {"pc": "My Computer"}, (errs[-1:], saved))
check("... the broken file is kept aside as config.json.broken",
      os.path.isfile(C.CONFIG + ".broken") and "broken" in open(C.CONFIG + ".broken").read())
pump(0.5)
try:
    view.commit_rename(view.model().index(view.row_ids.index("::pc"), 0), "This PC")
    back = json.load(open(C.CONFIG)).get("special_names")
except Exception as ex:
    back = repr(ex)
check("... renaming back to the default takes the name out (not merged back in)", back == {}, back)
errs.clear()

# =============================================================== imported icon layouts
cfgdir = C.CONFIG_DIR


def imp(name, data, raw=None):
    path = SB + "/" + name
    with open(path, "w") as f:
        f.write(raw if raw is not None else json.dumps(data))
    return snapshots.import_file(cfgdir, path)


s_bad = imp("junk.json", {"pos": {"a": [1, 2]}, "time": "yesterday", "cols": "abc", "rows": -5, "screen": 5,
                          "name": ["x"], "reason": {"r": 1}})
check("an imported layout with odd fields is taken with clean ones",
      s_bad is not None and isinstance(s_bad["time"], float) and s_bad["cols"] == 2 and s_bad["rows"] == 3
      and isinstance(s_bad["screen"], str) and isinstance(s_bad["name"], str) and s_bad["reason"] == "", s_bad)
s_mix = imp("mix.json", None, raw='{"pos": {"ok.txt": [3, 4], "nan": [NaN, 1], "str": ["x", 1], "one": [1], '
            '"neg": [-1, 2], "huge": [1e308, 1], "bool": [true, false]}, "cols": 25, "rows": 10, "time": 1764000000}')
check("... places that are not two cell numbers are dropped",
      s_mix is not None and s_mix["pos"] == {"ok.txt": [3.0, 4.0]} and s_mix["count"] == 1, s_mix)
check("... a file without one usable place is refused",
      imp("none.json", {"pos": {"a": "x", "b": [None, None]}}) is None and imp("list.json", [1, 2]) is None
      and imp("nopos.json", {"cols": 3}) is None)
check("... a file too big to be a layout is refused",
      imp("big.json", None, raw='{"pos": {"a": [1, 2]}, "pad": "' + "x" * (getattr(snapshots, "MAX_BYTES", 4 << 20) + 10) + '"}') is None)
s_ctl = imp("ctl.json", {"pos": {"a": [0, 0]}, "name": "evil\nname\t" + "y" * 500})
check("... names in the list are one short line", s_ctl is not None and s_ctl["name"].startswith("evil name ")
      and len(snapshots.title(snapshots.all_snapshots(cfgdir)[0])) <= getattr(snapshots, "MAX_TEXT", 200))
# a hand-damaged file already in the layouts folder: the dialog, the menu and a restore cope
with open(os.path.join(snapshots.folder(cfgdir), "20250101-000000-000-auto.json"), "w") as f:
    json.dump({"pos": {"x": [1, "y"], "alpha": [0, 1]}, "time": 1e30, "cols": None, "screen": ["s"]}, f)
try:
    dl = layoutsdlg.LayoutsDialog(view)
    dl.show()
    for i in range(dl.list.topLevelItemCount()):
        dl.list.setCurrentItem(dl.list.topLevelItem(i))
        dl.preview.grab()
    dl.close()
    for s in snapshots.all_snapshots(cfgdir):
        snapshots.places_for(s, 25, 10)
        snapshots.describe(s)
    ok = True
except Exception:
    ok = False
    errs.append(traceback.format_exc())
check("the layouts list, its preview and the places of every saved layout work with damaged files", ok and not errs,
      errs[-1:])
errs.clear()

# =============================================================== & in the desktop menu's names
snapshots.take(cfgdir, "k", 25, 10, {"alpha.txt": (0, 0)}, ["alpha.txt"], name="Me & you")
open(H + "/Templates/Q&A notes.txt", "w").write("")
MENUS = []
real_exec = bridge.DesktopMenu.exec
bridge.DesktopMenu.exec = lambda self, *a: MENUS.append(self)
menus.background_menu(view, QPoint(400, 300))
bridge.DesktopMenu.exec = real_exec


def sub(m, text):
    a = next((a for a in m.actions() if a.menu() is not None and a.text().replace("&&", "&") == text), None)
    return a.menu() if a is not None else None


m = MENUS[-1] if MENUS else None
rm = sub(sub(m, "View"), "Restore icon layout") if m else None
nm = sub(m, "New") if m else None
rtexts = [a.text() for a in rm.actions()] if rm else []
ntexts = [a.text() for a in nm.actions()] if nm else []
check("a saved layout named with & shows the & (doubled for Qt, no mnemonic)",
      any(t.startswith("Me && you  -  ") for t in rtexts), rtexts)
check("a template named with & shows the &", "Q&&A notes" in ntexts, ntexts)
from PyQt6.QtWidgets import QMenu as _QM
_qm = _QM()
check("menus.amp + the Explorer's act double every & exactly once (wave B2: act doubles it itself)",
      view.host.act(_qm, menus.amp("a&b&&c")).text() == "a&&b&&&&c", view.host.act(_qm, menus.amp("a&b&&c")).text())

# =============================================================== M-88 cold-boot X11 map / geometry recovery
import view as view_mod
orig_state, orig_force = view_mod._x11_window_state, view_mod._x11_force_geometry
was_visible = view.isVisible()
forced = []
try:
    view.show()
    app.processEvents()
    view_mod._x11_force_geometry = lambda wid, px, py, pw, ph: forced.append((wid, px, py, pw, ph)) or True
    prim = app.primaryScreen()
    virt = prim.virtualGeometry()
    dpr = float(prim.devicePixelRatio() or 1.0)
    pw, ph = max(int(round(virt.width() * dpr)), 1), max(int(round(virt.height() * dpr)), 1)
    view_mod._x11_window_state = lambda _wid: {"x": 0, "y": 0, "width": 320, "height": 320, "map_state": 0}
    rec = view.ensure_mapped_geometry()
    check("M-88: unmapped/320x320 stub triggers X11 geometry & map recovery",
          rec is True and len(forced) == 1 and forced[0][3:] == (pw, ph), (rec, forced))
    forced.clear()
    view_mod._x11_window_state = lambda _wid: {"x": 0, "y": 0, "width": pw, "height": ph, "map_state": 2}
    rec2 = view.ensure_mapped_geometry()
    check("M-88: already viewable full-screen window is left alone",
          rec2 is False and forced == [], (rec2, forced))
finally:
    view_mod._x11_window_state, view_mod._x11_force_geometry = orig_state, orig_force
    if not was_visible:
        view.hide()

# ---- N-26: signal handlers must queue log() via QTimer.singleShot, never log synchronously
import ast as _ast
_tree = _ast.parse(open(os.path.join(ROOT, "desktop.py"), encoding="utf-8").read())
_on_sig = next(n for n in _ast.walk(_tree) if isinstance(n, _ast.FunctionDef) and n.name == "on_signal")


def _direct_log_calls(node):
    hits = []
    for child in _ast.iter_child_nodes(node):
        if isinstance(child, (_ast.Lambda, _ast.FunctionDef)):
            continue
        if isinstance(child, _ast.Call) and isinstance(child.func, _ast.Name) and child.func.id == "log":
            hits.append(child.lineno)
        hits.extend(_direct_log_calls(child))
    return hits


_sighup_nodes = [c for c in _ast.walk(_tree) if isinstance(c, _ast.Call)
                 and isinstance(c.func, _ast.Attribute) and c.func.attr == "signal"
                 and len(c.args) >= 2 and isinstance(c.args[0], _ast.Attribute) and c.args[0].attr == "SIGHUP"]
check("N-26: on_signal and SIGHUP do not call log() synchronously in the signal handler",
      not _direct_log_calls(_on_sig) and _sighup_nodes
      and all(not _direct_log_calls(c.args[1].body if isinstance(c.args[1], _ast.Lambda) else c.args[1])
              for c in _sighup_nodes),
      (_direct_log_calls(_on_sig), len(_sighup_nodes)))

check("no exceptions on the way", not errs, errs[:1])
finish()
