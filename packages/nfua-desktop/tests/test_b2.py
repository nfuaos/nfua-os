"""Wave B2 on the desktop (2026-11-27): Enter / Open on more than 15 icons asks first and then
opens all of them (M-51; before, the first 15 opened and the rest silently not); the Explorer's
item menu on a desktop file has Edit with Notepad and Open with right under Open, Properties last
and the Explorer's line symbols (M-45); This PC's own menu gets the symbols too; Personalize,
Desktop Icon Settings, the icon layouts window and Properties fit a 1366 x 768 screen at 100 %
(X5).  Offscreen with a 1366 x 768 screen of its own (scale 1), private HOME and config folder,
own Explorer socket; nothing real is looked at or changed.        python3 tests/test_b2.py"""
import atexit, json, os, pwd, shutil, sys, tempfile, time, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfd-b2-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", "Desktop", "Templates", "Pictures"):
    os.makedirs(H + "/" + d)
os.makedirs(SB + "/run")
os.chmod(SB + "/run", 0o700)
for k in ("DISPLAY", "WAYLAND_DISPLAY", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "SESSION_MANAGER"):
    os.environ.pop(k, None)
SCREEN = SB + "/screen.json"
json.dump({"synchronousWindowSystemEvents": False, "windowFrameMargins": False,
           "screens": [{"name": "small", "x": 0, "y": 0, "width": 1366, "height": 768,
                        "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}, open(SCREEN, "w"))
CFG = SB + "/excfg.json"
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB + "/run", QT_QPA_PLATFORM="offscreen:configfile=" + SCREEN,
                  QT_NO_XDG_DESKTOP_PORTAL="1", NFUA_EXPLORER_CONFIG=CFG, NFUA_EXPLORER_SERVER=SB + "/run/ex.sock",
                  NFUA_DESKTOP_FENCE=H, NFUA_DESKTOP_CONFIG_DIR=SB + "/dcfg")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
json.dump({"view": "details"}, open(CFG, "w"))
for i in range(20):
    open(H + "/Desktop/note %02d.txt" % i, "w").write("x")
NOTEPAD = SB + "/notepad-standin"
open(NOTEPAD, "w").write("#!/bin/sh\nexit 0\n")
os.chmod(NOTEPAD, 0o755)
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:600]), flush=True)
    if not cond:
        fails.append(name)


atexit.register(lambda: shutil.rmtree(SB, ignore_errors=True))


def finish():
    shutil.rmtree(SB, ignore_errors=True)
    print("%d checks, %d failed -> %s" % (count[0], len(fails), "ALL OK" if not fails else "FAILED: " + "; ".join(fails)),
          flush=True)
    os._exit(1 if fails else 0)


from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, QRect   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox              # noqa: E402
app = QApplication([])
import bridge                                           # noqa: E402
import config as C                                      # noqa: E402
import layout as L                                      # noqa: E402
import layoutsdlg                                       # noqa: E402
import menus                                            # noqa: E402
import personalize as P                                 # noqa: E402
from bridge import EX, core                             # noqa: E402
from view import DesktopView                            # noqa: E402
errs = []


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
    view.resize(1366, 728)
    pump(1.0, lambda: len(host.model.rows) >= 20)
except Exception:
    check("the desktop builds offscreen", False, traceback.format_exc())
    finish()
sys.excepthook = lambda t, v, tb: errs.append("".join(traceback.format_exception(t, v, tb)))
scr = app.primaryScreen()
check("the test screen is 1366 x 768 at scale 1", scr.geometry() == QRect(0, 0, 1366, 768) and scr.devicePixelRatio() == 1,
      (scr.geometry(), scr.devicePixelRatio()))

# =============================================================== M-51
notes = [e for e in host.model.rows if e.name.startswith("note ")]
opened, asked = [], []
answer = [QMessageBox.StandardButton.No]
host.all_selected = lambda: list(notes)
host.open_entry = lambda e: opened.append(e.path)
host.message = lambda title, text, kind="warning", buttons=None: (asked.append(text), answer[0])[1]
host.open_selected()
check("20 icons + Enter: asked first", len(asked) == 1 and "20 items" in asked[0], asked)
check("No opens nothing (never silently the first 15)", opened == [], len(opened))
answer[0] = QMessageBox.StandardButton.Yes
host.open_selected()
check("Yes opens all 20", len(opened) == 20, len(opened))
opened.clear(); asked.clear()
host.all_selected = lambda: list(notes[:15])
host.open_selected()
check("15 icons open without a question", len(opened) == 15 and not asked, (len(opened), asked))
del host.all_selected, host.open_entry, host.message

# =============================================================== M-45 on the desktop
EX.ExplorerWindow.NOTEPAD = NOTEPAD
MENUS = []
real_exec = bridge.DesktopMenu.exec


def fake_exec(self, *a):
    self.tidy()
    import menuglyphs
    menuglyphs.decorate(self)
    MENUS.append(self)


bridge.DesktopMenu.exec = fake_exec
first = next(e for e in host.model.rows if e.name == "note 00.txt")
fid = view.ident(first)                                  # desktop items are known by name
view.show()
pump(0.5, lambda: view.lay is not None and fid in view.lay.pos)
view.select_ids([fid], "set")
spot = view.icon_rect(fid).center().toPoint()
check("the file's icon is under its spot", view.item_at(spot) is not None and view.item_at(spot).id == fid,
      (spot, view.lay is not None))
view.item_menu(spot)
m = MENUS[-1] if MENUS else None
keys = [a.text().replace("&&", "&") for a in (m.actions() if m else []) if not a.isSeparator() and a.isVisible()]
check("desktop file menu: Edit with Notepad right under Open", keys[:2] == ["Open", "Edit with Notepad"], keys[:4])
check("... then Open with", len(keys) > 2 and keys[2] in ("Open with", "Open with..."), keys[:4])
check("... Properties last", keys and keys[-1] == "Properties", keys[-4:])
glyphs = {a.text(): a.property("menu_glyph") for a in (m.actions() if m else []) if not a.isSeparator()}
check("... Cut, Copy, Delete, Rename, Properties carry the line symbols",
      all(glyphs.get(k) for k in ("Cut", "Copy", "Delete", "Rename", "Properties")), glyphs)
MENUS.clear()
pc = view.items.get("::pc")
if pc is not None:
    menus.special_menu(view, pc, QPoint(10, 10))
    sm = MENUS[-1] if MENUS else None
    sg = {a.text(): a.property("menu_glyph") for a in (sm.actions() if sm else []) if not a.isSeparator()}
    check("This PC's own menu: Delete, Rename, Properties carry the symbols",
          sg.get("Delete") == "delete" and sg.get("Rename") == "rename" and sg.get("Properties") == "properties", sg)
else:
    check("the This PC icon is there", False, sorted(view.items)[:5])
MENUS.clear()
menus.background_menu(view, QPoint(5, 600))
bg = MENUS[-1] if MENUS else None
iconed = [a.text() for a in (bg.actions() if bg else []) if not a.isSeparator() and not a.icon().isNull()]
check("desktop background menu: no line symbols / app icons (only its own Display settings / Personalize)",
      not ({"Paste", "Open in Terminal", "Paste shortcut"} & set(iconed)), iconed)
bridge.DesktopMenu.exec = real_exec

# =============================================================== X5: 1366 x 768
AREA = QRect(0, 0, 1366, 728)


def fits(name, wdg):
    wdg.show()
    pump(0.3)
    g = wdg.frameGeometry()
    mh = wdg.minimumSizeHint()
    check("%s fits 1366 x 728 (%d x %d)" % (name, g.width(), g.height()),
          g.width() <= AREA.width() and g.height() <= AREA.height() and mh.height() <= AREA.height(), (g, mh))
    check("%s lies on the screen" % name, scr.availableGeometry().contains(g), g)


d = P.show(view)
fits("Personalize", d)
fits("Desktop Icon Settings", P.IconSettings(view, d))
d.close()
dl = layoutsdlg.show(view)
fits("Icon layouts", dl)
dl.close()
pd = bridge.PropertiesDialog([first.path], None, host, host.properties_extra) if hasattr(bridge, "PropertiesDialog") \
    else EX.W.PropertiesDialog([first.path], None, host, host.properties_extra)
fits("Properties of a desktop file", pd)
pd.close()

check("no exceptions on the way", not errs, errs[:1])
finish()
