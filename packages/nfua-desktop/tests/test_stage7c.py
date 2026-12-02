"""Stage 7c targeted verification suite (M-08, M-09, M-44, M-45, M-100).
Offscreen with a 1366x768 screen, private HOME, private config/runtime dirs, stand-in
nfua-frames / nfua-taskbar CLIs, and fake Explorer config; nothing real is touched.
    python3 tests/test_stage7c.py"""
import atexit
import json
import os
import pwd
import shutil
import sys
import tempfile
import time
import traceback

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfd-7c-", dir=os.path.join(REAL_HOME, ".cache"))
H = os.path.join(SB, "home")
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache",
          "Desktop", "Templates", "Pictures", "Slides"):
    os.makedirs(os.path.join(H, d))
os.makedirs(os.path.join(SB, "run"))
os.chmod(os.path.join(SB, "run"), 0o700)
os.makedirs(os.path.join(SB, "bin"))

for k in ("DISPLAY", "WAYLAND_DISPLAY", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "SESSION_MANAGER",
          "NFUA_SHELL_THEME", "NFUA_SHELL_THEME_FILE", "NFUA_SHELL_ACCENT", "NFUA_DESKTOP_BACKGROUNDS_DIR"):
    os.environ.pop(k, None)

SCREEN = os.path.join(SB, "screen.json")
json.dump({"synchronousWindowSystemEvents": False, "windowFrameMargins": False,
           "screens": [{"name": "small", "x": 0, "y": 0, "width": 1366, "height": 768,
                        "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}, open(SCREEN, "w"))

CFG = os.path.join(SB, "excfg.json")
DCFG = os.path.join(SB, "dcfg")
FR_STATE = os.path.join(SB, "frames.json")
TB_STATE = os.path.join(SB, "taskbar.json")
FR_LOG = os.path.join(SB, "frames.log")
SOUND_LOG = os.path.join(SB, "sound.log")

json.dump({"view": "details", "confirm_trash": True}, open(CFG, "w"))
json.dump({"corner_radius": 8, "button_side": "right", "title_active": "#000000", "title_follow_accent": False,
           "effective_title_active": "#000000"}, open(FR_STATE, "w"))
json.dump({"accent": False, "colors.accent": None, "style": "classic", "alignment": "left"}, open(TB_STATE, "w"))

open(os.path.join(SB, "bin", "nfua-frames"), "w").write("""#!/usr/bin/env python3
import json, os, sys
st_path = %r
log_path = %r
a = sys.argv[1:]
open(log_path, "a").write(" ".join(a) + "\\n")
st = json.load(open(st_path))
if a == ["--status"]:
    print(json.dumps({"settings": st})); sys.exit(0)
if a[:1] == ["--get"] and len(a) == 2:
    print(st.get(a[1], "")); sys.exit(0)
if a == ["--sync-accent"]:
    if st.get("title_follow_accent"):
        st["effective_title_active"] = "#sync"
        json.dump(st, open(st_path, "w"))
    sys.exit(0)
if a[:1] == ["--set"]:
    pairs = a[1:]
    for i in range(0, len(pairs) - 1, 2):
        k, v = pairs[i], pairs[i + 1]
        if k in ("corner_radius",):
            st[k] = int(v)
        elif k == "title_follow_accent":
            st[k] = v.lower() in ("true", "1", "on", "yes")
        elif k == "title_active":
            st[k] = "#000000" if v == "default" else v
            if not st.get("title_follow_accent"):
                st["effective_title_active"] = st[k]
        else:
            st[k] = v
    json.dump(st, open(st_path, "w"))
    sys.exit(0)
sys.exit(2)
""" % (FR_STATE, FR_LOG))
os.chmod(os.path.join(SB, "bin", "nfua-frames"), 0o755)

open(os.path.join(SB, "bin", "nfua-taskbar"), "w").write("""#!/usr/bin/env python3
import json, sys
st_path = %r
a = sys.argv[1:]
st = json.load(open(st_path))
if a == ["--status"]:
    print(json.dumps({"settings": st})); sys.exit(0)
if a[:1] == ["--set"] and len(a) >= 2:
    items = [w.split("=", 1) for w in a[1:]] if all("=" in w for w in a[1:]) else [
        (a[i], a[i + 1]) for i in range(1, len(a) - 1, 2)
    ]
    for k, v in items:
        if k == "accent":
            st[k] = v.lower() in ("true", "1", "on", "yes")
        elif k == "colors.accent":
            st[k] = None if v in ("null", "None", "") else v
        else:
            st[k] = v
    json.dump(st, open(st_path, "w"))
    sys.exit(0)
sys.exit(2)
""" % TB_STATE)
os.chmod(os.path.join(SB, "bin", "nfua-taskbar"), 0o755)

open(os.path.join(SB, "bin", "nfua-sound"), "w").write("""#!/usr/bin/env python3
import json, sys
open(%r, "a").write(json.dumps(sys.argv[1:]) + "\\n")
""" % SOUND_LOG)
os.chmod(os.path.join(SB, "bin", "nfua-sound"), 0o755)

os.environ.update(
    HOME=H,
    XDG_DATA_HOME=os.path.join(H, ".local/share"),
    XDG_CONFIG_HOME=os.path.join(H, ".config"),
    XDG_CACHE_HOME=os.path.join(H, ".cache"),
    XDG_RUNTIME_DIR=os.path.join(SB, "run"),
    QT_QPA_PLATFORM="offscreen:configfile=" + SCREEN,
    QT_NO_XDG_DESKTOP_PORTAL="1",
    NFUA_EXPLORER_CONFIG=CFG,
    NFUA_EXPLORER_SERVER=os.path.join(SB, "run", "ex.sock"),
    NFUA_DESKTOP_FENCE=H,
    NFUA_DESKTOP_CONFIG_DIR=DCFG,
    NFUA_DESKTOP_SERVER=os.path.join(SB, "run", "desk.sock"),
    PATH=os.path.join(SB, "bin") + ":/usr/bin:/bin",
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()

from PIL import Image
Image.new("RGB", (64, 36), (12, 34, 56)).save(os.path.join(H, "Desktop", "photo.png"))
open(os.path.join(H, "Desktop", "note.txt"), "w").write("hello\n")
Image.new("RGB", (64, 36), (10, 80, 20)).save(os.path.join(H, "Slides", "01.png"))
Image.new("RGB", (64, 36), (80, 10, 20)).save(os.path.join(H, "Slides", "02.png"))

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
    print("test_stage7c: %d checks, %d failed%s" % (
        count[0], len(fails), (": " + "; ".join(fails)) if fails else ""), flush=True)
    os._exit(1 if fails else 0)


from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PyQt6.QtWidgets import QApplication

app = QApplication([])
import bridge
import colours as CO
import config as C
import layout as L
import menus
import personalize as P
import slideshow as SS
import wallpaper as WP
from nfua_common import theme
from view import DesktopView

errs = []
sys.excepthook = lambda t, v, tb: errs.append("".join(traceback.format_exception(t, v, tb)))


def pump(sec=0.2, cond=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        if cond and cond():
            return True
        time.sleep(0.01)
    return bool(cond and cond())


ex_cfg = bridge.setup(app)
settings, _err = C.load()
host = bridge.Host(ex_cfg, os.path.join(H, "Desktop"))
view = DesktopView(host, settings, L.Store(C.POSITIONS))
view.resize(1366, 728)
view.show()
pump(0.8, lambda: len(host.model.rows) >= 2)

# ---- M-09: Bundled 5 dark wallpapers discovery (checkout fallback on dev PC)
bundled = WP.bundled_wallpapers()
check("M-09 / M-180: bundled_wallpapers finds all 5 NFUA 4K dark wallpapers with crimson chevron first",
      len(bundled) == 5 and all(os.path.isfile(p) for p in bundled)
      and os.path.basename(bundled[0]).startswith("nfua-crimson-chevron-4k"), bundled)

# ---- M-08 + M-09: Compact Personalize + 3-button Color Palette + Thumbnails + Slideshow
view.change({"wallpaper": {"image": bundled[0], "mode": "picture"}})
pump(0.2)
d = P.show(view)
pump(0.4)
check("M-08: redundant 320x180 preview box removed", not hasattr(d, "preview"))
check("M-08: Personalize fits 1366x728",
      d.frameGeometry().width() <= 1366 and d.frameGeometry().height() <= 728, d.frameGeometry())
check("M-08: solid color grid hidden when Background != Solid color", not d.color_part.isVisible())
check("M-09: Personalize pre-populates 5+ wallpaper thumbnails", len(d.thumbs) >= 5, len(d.thumbs))

# Click bundled #2 thumbnail in Picture mode
d.thumbs[1].clicked.emit(bundled[1])
pump(0.2)
check("M-09: clicking bundled thumbnail sets wallpaper.image & mode=picture",
      view.cfg["wallpaper"]["image"] == bundled[1] and SS.mode_of(view.cfg["wallpaper"]) == "picture",
      view.cfg["wallpaper"])

# Switch to Solid color -> color_part becomes visible
idx_col = d.kind.findData("color")
d.kind.setCurrentIndex(idx_col)
pump(0.2)
check("M-08: Solid color shows background color swatches", d.color_part.isVisible() and not d.thumbs_part.isVisible())

# Unified 3-button Color Palette inside Personalize
col_sec = d.colours
check("M-08: 3 palette target buttons exist",
      set(col_sec.target_btns) == {"accent", "frames", "taskbar"} and col_sec.target == "accent")
col_sec.swatches["#e3008c"].click()
pump(0.1)
check("M-08: Accent colour swatch writes shell theme accent", theme.accent() == "#e3008c", theme.accent())
col_sec.set_target("frames")
col_sec.swatches["#e81123"].click()
pump(0.1)
fr_st = json.load(open(FR_STATE))
check("M-08: Window frames swatch sets title_active & clears follow",
      fr_st["title_active"] == "#e81123" and fr_st["title_follow_accent"] is False, fr_st)
col_sec.follow_btn.click()
pump(0.1)
fr_st2 = json.load(open(FR_STATE))
check("M-08: Window frames Follow accent enables title_follow_accent", fr_st2["title_follow_accent"] is True, fr_st2)
col_sec.set_target("taskbar")
col_sec.swatches["#107c10"].click()
pump(0.1)
tb_st = json.load(open(TB_STATE))
check("M-08: Taskbar swatch sets colors.accent & accent=True",
      tb_st["colors.accent"] == "#107c10" and tb_st["accent"] is True, tb_st)
col_sec.follow_btn.click()
pump(0.1)
tb_st2 = json.load(open(TB_STATE))
check("M-133: Taskbar Follow accent sets accent=True and colors.accent=None",
      tb_st2["accent"] is True and tb_st2["colors.accent"] is None, tb_st2)
col_sec.reset.click()
pump(0.1)
tb_st3 = json.load(open(TB_STATE))
check("M-133: Taskbar Reset to default sets accent=False and colors.accent=None",
      tb_st3["accent"] is False and tb_st3["colors.accent"] is None, tb_st3)
check("M-132: Pure Black (#000000) swatch present in Personalize", "#000000" in col_sec.swatches)
col_sec.buttons_left.click()
pump(0.1)
check("M-132: Window buttons on left sets button_side=left",
      json.load(open(FR_STATE))["button_side"] == "left", json.load(open(FR_STATE)))
col_sec.preset_btns["classic"].click()
pump(0.1)
check("M-132: Classic Desktop preset applies classic+left+right+sharp",
      json.load(open(TB_STATE))["style"] == "classic" and json.load(open(TB_STATE))["alignment"] == "left"
      and json.load(open(FR_STATE))["button_side"] == "right" and json.load(open(FR_STATE))["corner_radius"] == 0,
      (json.load(open(TB_STATE)), json.load(open(FR_STATE))))
col_sec.preset_btns["left_dock"].click()
pump(0.1)
check("M-132: Left-Control Dock preset applies modern+center+left+rounded",
      json.load(open(TB_STATE))["style"] == "modern" and json.load(open(TB_STATE))["alignment"] == "center"
      and json.load(open(FR_STATE))["button_side"] == "left" and json.load(open(FR_STATE))["corner_radius"] == 8,
      (json.load(open(TB_STATE)), json.load(open(FR_STATE))))

# M-132: Footer links launch NFUA Studio, Start button & wheel, Lock screen background
import subprocess as _sub
from nfua_common import apps as _apps
_link_calls = []
_orig_popen = _sub.Popen
_orig_run_args = _apps.run_args
_sub.Popen = lambda argv, **kw: _link_calls.append(argv)
_apps.run_args = lambda name, *a: [name] + list(a)
try:
    for lk in ("studio", "start_wheel", "lockscreen"):
        d.footer_links[lk].linkActivated.emit(lk)
finally:
    _sub.Popen = _orig_popen
    _apps.run_args = _orig_run_args
check("M-132: Personalize footer links launch Studio, Start button & wheel, Lock screen background",
      _link_calls == [["nfua-studio"], ["nfua-presets", "--configure"], ["nfua-settings", "--page", "lockscreen"]],
      _link_calls)

# Switch to Slideshow (Selected pictures mode)
idx_ss = d.kind.findData("slideshow")
d.kind.setCurrentIndex(idx_ss)
pump(0.2)
check("M-09: Slideshow (Selected pictures) activates all 5 bundled wallpapers",
      SS.mode_of(view.cfg["wallpaper"]) == "slideshow"
      and len(SS.selected_pictures(view.cfg["wallpaper"])) == 5
      and view.slides.cfg is not None, view.cfg["wallpaper"])
first_pic = view.slides.current
# Toggle off the last bundled pic -> 4 selected
d.thumbs[4].clicked.emit(bundled[4])
pump(0.2)
check("M-09: clicking thumbnail in Slideshow toggles it in selected pictures",
      len(SS.selected_pictures(view.cfg["wallpaper"])) == 4
      and bundled[4] not in SS.selected_pictures(view.cfg["wallpaper"]))
# Next picture button advances
d.ss_next.click()
pump(0.2)
check("M-09: Next picture button advances slideshow",
      view.slides.current != first_pic and view.slides.current in bundled[:4],
      (first_pic, view.slides.current))

# Folder slideshow mode via change()
view.change({"wallpaper": {"mode": "slideshow",
                           "slideshow": {"source": "folder", "folder": os.path.join(H, "Slides"),
                                         "interval_min": 10, "shuffle": False}}})
pump(0.2)
check("M-09: Folder slideshow loads folder pictures & syncs UI",
      d.src_folder.isChecked() and view.slides.current.endswith("01.png"), view.slides.current)
d.close()
pump(0.3)

# ---- M-09: Desktop menu "Next desktop background" when Slideshow active vs inactive
MENUS = []
real_exec = bridge.DesktopMenu.exec


def fake_exec(self, *a):
    self.tidy()
    import menuglyphs
    menuglyphs.decorate(self)
    MENUS.append(self)


bridge.DesktopMenu.exec = fake_exec
menus.background_menu(view, QPoint(10, 600))
bg_ss = MENUS[-1]
bg_texts = [a.text().replace("&&", "&") for a in bg_ss.actions() if not a.isSeparator() and a.isVisible()]
check("M-09: Desktop menu shows Next desktop background when Slideshow active",
      "Next desktop background" in bg_texts, bg_texts)
check("M-100: Desktop menu includes Arrange this menu...",
      "Arrange this menu..." in bg_texts, bg_texts)

# Switch back to Picture -> Next desktop background hidden
view.change({"wallpaper": {"image": bundled[0], "mode": "picture"}})
pump(0.2)
MENUS.clear()
menus.background_menu(view, QPoint(10, 600))
bg_pic = MENUS[-1]
bg_texts2 = [a.text().replace("&&", "&") for a in bg_pic.actions() if not a.isSeparator() and a.isVisible()]
check("M-09: Desktop menu omits Next desktop background when Slideshow inactive",
      "Next desktop background" not in bg_texts2, bg_texts2)

# ---- M-45: Image file menu deduplicates "Set as desktop background" & applies glyphs
MENUS.clear()
pid = view.ident(next(e for e in host.model.rows if e.name == "photo.png"))
view.select_ids([pid], "set")
spot = view.icon_rect(pid).center().toPoint()
view.item_menu(spot)
pm = MENUS[-1]
pkeys = [a.text().replace("&&", "&") for a in pm.actions() if not a.isSeparator() and a.isVisible()]
check("M-45: Image menu has Set as desktop background exactly once (no duplicate)",
      pkeys.count("Set as desktop background") == 1, pkeys)
first_sep = next(i for i, a in enumerate(pm.actions()) if a.isSeparator())
top_texts = [a.text().replace("&&", "&") for a in pm.actions()[:first_sep] if not a.isSeparator()]
check("M-45: Set as desktop background sits in top block above first separator",
      "Set as desktop background" in top_texts and pkeys[-1] == "Properties", (top_texts, pkeys[-3:]))
pglyphs = {a.text().replace("&&", "&"): a.property("menu_glyph") for a in pm.actions() if not a.isSeparator()}
check("M-45: Image menu carries wallpaper/convert/cut/copy/delete/rename/properties glyphs",
      pglyphs.get("Set as desktop background") == "wallpaper"
      and all(pglyphs.get(k) for k in ("Cut", "Copy", "Delete", "Rename", "Properties")), pglyphs)

bridge.DesktopMenu.exec = real_exec

# ---- M-44: Real Recycle Bin Properties dialog (non-modal, persists limits & confirm_trash)
trash_it = view.items.get("::trash")
check("M-44: Recycle Bin built-in item exists", trash_it is not None)
menus.special_properties(view, "::trash")
pump(0.3)
rb_dlg = bridge.PROPS.get("::trash")
check("M-44: Recycle Bin Properties opens real RecycleBinPropertiesDialog non-modally",
      rb_dlg is not None and rb_dlg.windowTitle() == "Recycle Bin Properties"
      and rb_dlg.isVisible() and not rb_dlg.isModal(), rb_dlg)
# Opening again raises the same window
menus.special_properties(view, "::trash")
pump(0.2)
check("M-44: second open reuses existing RecycleBinPropertiesDialog", bridge.PROPS.get("::trash") is rb_dlg)
rb_dlg.max_mb.setValue(256)
rb_dlg.confirm_cb.setChecked(False)
rb_dlg._ok()
pump(0.4)
ex_saved = json.load(open(CFG))
check("M-44: Recycle Bin Properties persists trash_limits & confirm_trash to Explorer config cleanly",
      ex_saved.get("confirm_trash") is False and ex_saved.get("trash_limits", {}).get("home", {}).get("max_mb") == 256
      and ex_saved.get("view") == "details", ex_saved)

# ---- M-100: Desktop hook into redesigned MenuOrderDialog targeting "desktop"
adlg = menus.arrange_desktop_menu(view)
pump(0.3)
check("M-100: Arrange menu opens MenuOrderDialog targeting 'desktop'",
      adlg is not None and adlg._active_target == "desktop"
      and set(adlg._target_btns) == {"items", "background", "desktop"}
      and hasattr(adlg, "search") and hasattr(adlg, "preview_lay"),
      getattr(adlg, "_active_target", None))
adlg.set_shown("Refresh", False)
adlg.accept()
pump(0.4)
ex_saved2 = json.load(open(CFG))
check("M-100: MenuOrderDialog saves desktop menu_order / menu_hidden via bridge.save_layout",
      "Refresh" in ex_saved2.get("menu_hidden", {}).get("desktop", []), ex_saved2)

# Verify Desktop's next background_menu hides Refresh
MENUS.clear()
bridge.DesktopMenu.exec = fake_exec
menus.background_menu(view, QPoint(10, 600))
bg_after = MENUS[-1]
vis_after = [a.text().replace("&&", "&") for a in bg_after.actions() if not a.isSeparator() and a.isVisible()]
bridge.DesktopMenu.exec = real_exec
check("M-100: hiding Refresh in MenuOrderDialog hides it in desktop background menu immediately",
      "Refresh" not in vis_after, vis_after)

# ---- explorer:filedialog P1: Personalize.browse() in slideshow mode uses nfua_common.qt.filedialog.open(..., multiple=True)
from PyQt6.QtWidgets import QFileDialog, QMessageBox
from nfua_common.qt import filedialog as FD

d_ss = P.show(view)
pump(0.2)
view.change({"wallpaper": {"mode": "slideshow", "slideshow": {"source": "pictures", "folder": "", "pictures": [bundled[0]]}}})
pump(0.2)
fd_calls, qt_calls = [], []
orig_fd_open = FD.open
orig_qt_multi = QFileDialog.getOpenFileNames
slide_extra_1 = os.path.join(H, "Slides", "01.png")
slide_extra_2 = os.path.join(H, "Slides", "02.png")
FD.open = lambda parent=None, title="", folder=None, filters=None, multiple=False, **kw: (
    fd_calls.append((title, folder, filters, multiple)), [slide_extra_1, slide_extra_2])[1]
QFileDialog.getOpenFileNames = staticmethod(lambda *a, **kw: (qt_calls.append(a), ([], ""))[1])
try:
    d_ss.browse()
    pump(0.2)
    pics_after = SS.selected_pictures(view.cfg["wallpaper"])
    check("filedialog: Personalize.browse() in slideshow mode calls filedialog.open(..., multiple=True)",
          len(fd_calls) == 1 and fd_calls[0][0] == "Add pictures to slideshow"
          and fd_calls[0][2] == P.PICTURES and fd_calls[0][3] is True
          and qt_calls == [] and slide_extra_1 in pics_after and slide_extra_2 in pics_after,
          (fd_calls, qt_calls, pics_after))
    # Cancelled dialog returns [] and leaves selected pictures untouched
    FD.open = lambda *a, **kw: []
    d_ss.browse()
    pump(0.2)
    check("filedialog: cancelled Personalize.browse() keeps slideshow pictures unchanged",
          SS.selected_pictures(view.cfg["wallpaper"]) == pics_after,
          SS.selected_pictures(view.cfg["wallpaper"]))
finally:
    FD.open = orig_fd_open
    QFileDialog.getOpenFileNames = orig_qt_multi
    d_ss.close()
    pump(0.2)

# ---- M-31: Empty Recycle Bin plays nfua-sound --play empty_trash once on clean success, skips on error / missing
def _read_sound_calls():
    if not os.path.exists(SOUND_LOG):
        return []
    return [json.loads(ln) for ln in open(SOUND_LOG, encoding="utf-8") if ln.strip()]


trash_files = os.path.join(H, ".local/share/Trash/files")
trash_info = os.path.join(H, ".local/share/Trash/info")
open(os.path.join(trash_files, "old.txt"), "w").write("bye\n")
open(os.path.join(trash_info, "old.txt.trashinfo"), "w").write(
    "[Trash Info]\nPath=%s\nDeletionDate=2026-11-29T00:00:00\n" % os.path.join(H, "Desktop", "old.txt"))
orig_msg = host.message
host.message = lambda *a, **kw: QMessageBox.StandardButton.Yes
try:
    host.trash_empty()
    check("M-31: clean host.trash_empty() empties Trash and invokes nfua-sound --play empty_trash once",
          pump(3.0, lambda: not os.listdir(trash_files) and len(_read_sound_calls()) == 1)
          and _read_sound_calls() == [["--play", "empty_trash"]],
          (_read_sound_calls(), os.listdir(trash_files)))
    # Error during empty_trash -> sound NOT played
    orig_empty = bridge.XT.empty_trash
    bridge.XT.empty_trash = lambda: ["failed to remove"]
    try:
        host.trash_empty()
        pump(0.4)
        check("M-31: host.trash_empty() with errors does NOT play empty_trash sound",
              _read_sound_calls() == [["--play", "empty_trash"]], _read_sound_calls())
    finally:
        bridge.XT.empty_trash = orig_empty
finally:
    host.message = orig_msg

# Missing nfua-sound binary falls back cleanly (no exception, returns False)
sound_bin = os.path.join(SB, "bin", "nfua-sound")
os.remove(sound_bin)
check("M-31: bridge.play_event_sound falls back cleanly when nfua-sound is unavailable",
      bridge.play_event_sound("empty_trash") is False)

# ---- M-147: HiDPI icon sharpness at 150% and 200% (physical size request + smooth downscale + DPR)
from PyQt6.QtGui import QIcon, QImage
theme_dir = os.path.join(SB, "icons", "hicolor")
for sz, rgba in ((24, (0, 0, 255, 255)), (48, (255, 0, 0, 255)), (128, (0, 255, 0, 255))):
    idir = os.path.join(theme_dir, f"{sz}x{sz}", "apps")
    os.makedirs(idir, exist_ok=True)
    im = QImage(sz, sz, QImage.Format.Format_ARGB32)
    im.fill(QApplication.palette().text().color())
    from PyQt6.QtGui import QColor as _QColor
    im.fill(_QColor(*rgba))
    im.save(os.path.join(idir, "m147-sharp.png"))
ns_dir = os.path.join(theme_dir, "256x256", "apps")
os.makedirs(ns_dir, exist_ok=True)
ns_im = QImage(160, 80, QImage.Format.Format_ARGB32)
ns_im.fill(_QColor(255, 0, 255, 255))
ns_im.save(os.path.join(ns_dir, "m147-wide.png"))
open(os.path.join(theme_dir, "index.theme"), "w").write(
    "[Icon Theme]\nName=Hicolor\n"
    "Directories=24x24/apps,48x48/apps,128x128/apps,256x256/apps\n"
    "[24x24/apps]\nSize=24\nType=Threshold\n"
    "[48x48/apps]\nSize=48\nType=Threshold\n"
    "[128x128/apps]\nSize=128\nType=Threshold\n"
    "[256x256/apps]\nSize=256\nType=Threshold\n"
)
open(os.path.join(H, "Desktop", "m147-sharp.desktop"), "w").write(
    "[Desktop Entry]\nType=Application\nName=SharpApp\nIcon=m147-sharp\nExec=true\n"
)
open(os.path.join(H, "Desktop", "m147-wide.desktop"), "w").write(
    "[Desktop Entry]\nType=Application\nName=WideApp\nIcon=m147-wide\nExec=true\n"
)
orig_paths = QIcon.themeSearchPaths()
orig_theme = QIcon.themeName()
QIcon.setThemeSearchPaths([os.path.join(SB, "icons")])
QIcon.setThemeName("hicolor")
view._icons.clear()
view._pix.clear()
pump(1.0, lambda: any(it.entry.name == "m147-sharp.desktop" for it in view.items.values())
     and any(it.entry.name == "m147-wide.desktop" for it in view.items.values()))
sharp_it = next(it for it in view.items.values() if it.entry.name == "m147-sharp.desktop")
wide_it = next(it for it in view.items.values() if it.entry.name == "m147-wide.desktop")
orig_dpr = view.devicePixelRatioF
try:
    for scale in (1.5, 2.0):
        view.devicePixelRatioF = lambda s=scale: s
        view._pix.clear()
        pm = view._pixmap_of(sharp_it)
        phys = int(round(view.m_icon * scale))
        c = pm.toImage().pixelColor(phys // 2, phys // 2)
        check("M-147: %d%% backing pixmap is %dx%d @ %.1fx from 128x128 (green, not upscaled 24/48)"
              % (int(scale * 100), phys, phys, scale),
              pm.width() == phys and pm.height() == phys and pm.devicePixelRatio() == scale
              and (c.red(), c.green(), c.blue()) == (0, 255, 0),
              (pm.width(), pm.height(), pm.devicePixelRatio(), c.getRgb()))
    view.devicePixelRatioF = lambda: 1.5
    view._pix.clear()
    wpm = view._pixmap_of(wide_it)
    phys15 = int(round(view.m_icon * 1.5))
    mid = wpm.toImage().pixelColor(phys15 // 2, phys15 // 2)
    top_edge = wpm.toImage().pixelColor(phys15 // 2, 0)
    check("M-147: non-square icon at 150%% centers onto %dx%d @ 1.5x with transparent padding" % (phys15, phys15),
          wpm.width() == phys15 and wpm.height() == phys15 and wpm.devicePixelRatio() == 1.5
          and (mid.red(), mid.green(), mid.blue()) == (255, 0, 255) and top_edge.alpha() == 0,
          (wpm.width(), wpm.height(), wpm.devicePixelRatio(), mid.getRgb(), top_edge.getRgb()))
finally:
    view.devicePixelRatioF = orig_dpr
    QIcon.setThemeSearchPaths(orig_paths)
    QIcon.setThemeName(orig_theme)

# ---- M-152: clean offscreen startup of desktop.py CLI (--keys --json and no-DISPLAY run)
import subprocess as _sp
r_keys = _sp.run([sys.executable, os.path.join(ROOT, "desktop.py"), "--keys", "--json"],
                 capture_output=True, text=True, timeout=10)
r_nodisp = _sp.run([sys.executable, os.path.join(ROOT, "desktop.py")],
                   capture_output=True, text=True, timeout=10)
check("M-152: desktop.py --keys --json and no-DISPLAY offscreen exit cleanly",
      r_keys.returncode == 0 and "wallpaper.image" in r_keys.stdout and r_nodisp.returncode == 0,
      (r_keys.returncode, r_nodisp.returncode, r_nodisp.stderr))

# ---- M-187 / R15: Direct 1-click Icon & folder style toggle (Classic / Rounded <-> Esports) in Personalize
d_fs = P.show(view)
pump(0.3)
check("M-187: Folder style buttons exist with Classic / Rounded active initially",
      set(d_fs.folder_style_btns) == {"classic", "esports"}
      and d_fs.folder_style_label.text() == "Icon & folder style"
      and d_fs.folder_style_label.toolTip() == P.FOLDER_STYLE_TIP
      and d_fs.folder_style_btns["classic"].toolTip() == P.FOLDER_STYLE_TIP
      and d_fs.folder_style_btns["esports"].toolTip() == P.FOLDER_STYLE_TIP
      and d_fs.folder_style_btns["classic"].text() == "Classic / Rounded"
      and d_fs.folder_style_btns["esports"].text() == "Esports"
      and d_fs.folder_style_btns["classic"].isChecked()
      and not d_fs.folder_style_btns["esports"].isChecked()
      and d_fs.folder_style_btns["classic"].isEnabled()
      and d_fs.folder_style_btns["esports"].isEnabled()
      and not d_fs.folder_style_msg.isVisible(),
      {k: (b.text(), b.isChecked(), b.isEnabled(), b.toolTip()) for k, b in d_fs.folder_style_btns.items()})

check("R15: Classic / Rounded button has rounded border-radius while Esports has 0px sharp corners",
      "border-radius: 7px" in d_fs.folder_style_btns["classic"].styleSheet()
      and "border-radius: 0px" in d_fs.folder_style_btns["esports"].styleSheet(),
      {k: b.styleSheet() for k, b in d_fs.folder_style_btns.items()})

# 1-click toggle to Esports writes Explorer config & updates Desktop core.folder_icons() (safe with nfua-settings absent)
d_fs.folder_style_btns["esports"].click()
pump(0.2)
check("M-187: clicking Esports sets folder_icons=esports in Explorer config & updates live state",
      json.load(open(CFG)).get("folder_icons") == "esports"
      and bridge.core.folder_icons() == "esports"
      and d_fs.folder_style_btns["esports"].isChecked()
      and not d_fs.folder_style_btns["classic"].isChecked()
      and not d_fs.folder_style_msg.isVisible()
      and "border-radius: 7px" in d_fs.folder_style_btns["classic"].styleSheet()
      and "border-radius: 0px" in d_fs.folder_style_btns["esports"].styleSheet(),
      (json.load(open(CFG)).get("folder_icons"), bridge.core.folder_icons(),
       d_fs.folder_style_msg.text(), {k: b.styleSheet() for k, b in d_fs.folder_style_btns.items()}))

# 1-click toggle back to Classic / Rounded
d_fs.folder_style_btns["classic"].click()
pump(0.2)
check("M-187: clicking Classic / Rounded sets folder_icons=classic in Explorer config & updates live state",
      json.load(open(CFG)).get("folder_icons") == "classic"
      and bridge.core.folder_icons() == "classic"
      and d_fs.folder_style_btns["classic"].isChecked()
      and not d_fs.folder_style_btns["esports"].isChecked(),
      (json.load(open(CFG)).get("folder_icons"), bridge.core.folder_icons()))

# External Explorer change refreshes Personalize cleanly via view.statusChanged
ex_ext = json.load(open(CFG))
ex_ext["folder_icons"] = "esports"
json.dump(ex_ext, open(CFG, "w"))
host.follow_explorer_cfg()
view.apply_settings()
pump(0.2)
check("M-187: external Explorer folder_icons change refreshes Personalize toggle",
      bridge.core.folder_icons() == "esports"
      and d_fs.folder_style_btns["esports"].isChecked()
      and not d_fs.folder_style_btns["classic"].isChecked(),
      (bridge.core.folder_icons(), d_fs.folder_style_btns["esports"].isChecked()))

# Stand-in nfua-explorer + nfua-settings CLIs on PATH verify exact --get / --set wiring for both apps (R15)
EX_STATE = os.path.join(SB, "ex_cli_state.json")
EX_LOG = os.path.join(SB, "ex_cli.log")
SET_STATE = os.path.join(SB, "set_cli_state.json")
SET_LOG = os.path.join(SB, "set_cli.log")
json.dump({"folder_icons": "classic"}, open(EX_STATE, "w"))
json.dump({"icon_style": "line"}, open(SET_STATE, "w"))
ex_bin = os.path.join(SB, "bin", "nfua-explorer")
open(ex_bin, "w").write("""#!/usr/bin/env python3
import json, sys
st_path = %r
log_path = %r
a = sys.argv[1:]
open(log_path, "a").write(json.dumps(a) + "\\n")
st = json.load(open(st_path))
if a == ["--get", "folder_icons"]:
    print(json.dumps(st.get("folder_icons", "classic"))); sys.exit(0)
if a[:1] == ["--set"] and len(a) == 2 and a[1].startswith("folder_icons="):
    val = a[1].split("=", 1)[1]
    if val not in ("classic", "esports"):
        sys.exit(1)
    st["folder_icons"] = val
    json.dump(st, open(st_path, "w"))
    print(json.dumps(val)); sys.exit(0)
sys.exit(2)
""" % (EX_STATE, EX_LOG))
os.chmod(ex_bin, 0o755)
set_bin = os.path.join(SB, "bin", "nfua-settings")
open(set_bin, "w").write("""#!/usr/bin/env python3
import json, sys
st_path = %r
log_path = %r
a = sys.argv[1:]
open(log_path, "a").write(json.dumps(a) + "\\n")
st = json.load(open(st_path))
if a[:1] == ["--set"] and len(a) == 2 and a[1].startswith("icon_style="):
    val = a[1].split("=", 1)[1]
    if val not in ("line", "sharp"):
        sys.exit(1)
    st["icon_style"] = val
    json.dump(st, open(st_path, "w"))
    print(json.dumps(val)); sys.exit(0)
sys.exit(2)
""" % (SET_STATE, SET_LOG))
os.chmod(set_bin, 0o755)
d_fs._refresh_folder_style()
d_fs.folder_style_btns["esports"].click()
pump(0.1)
ex_after_esports = json.load(open(EX_STATE))["folder_icons"]
set_after_esports = json.load(open(SET_STATE))["icon_style"]
check("R15: clicking Esports sets folder_icons=esports AND icon_style=sharp",
      ex_after_esports == "esports" and set_after_esports == "sharp"
      and not d_fs.folder_style_msg.isVisible(),
      (ex_after_esports, set_after_esports, d_fs.folder_style_msg.text()))
d_fs.folder_style_btns["classic"].click()
pump(0.1)
ex_calls = [json.loads(ln) for ln in open(EX_LOG).read().splitlines() if ln.strip()]
set_calls = [json.loads(ln) for ln in open(SET_LOG).read().splitlines() if ln.strip()]
check("M-187 / R15: clicking Classic / Rounded sets folder_icons=classic AND icon_style=line with exact CLI args",
      ["--get", "folder_icons"] in ex_calls
      and ["--set", "folder_icons=esports"] in ex_calls
      and ["--set", "folder_icons=classic"] in ex_calls
      and set_calls == [["--set", "icon_style=sharp"], ["--set", "icon_style=line"]]
      and json.load(open(EX_STATE))["folder_icons"] == "classic"
      and json.load(open(SET_STATE))["icon_style"] == "line"
      and not d_fs.folder_style_msg.isVisible(),
      (ex_calls, set_calls))

# Automation / agent session gate locks Folder style when targeting real home (blocks both Explorer & Settings)
import pwd as _pwd
from nfua_common import automation as _auto
_orig_getpwuid = _pwd.getpwuid
_orig_cfg_path = bridge.core.CFG_PATH
_saved_auto = {k: os.environ.pop(k) for k in _auto.keys()}
_real_like_cfg = os.path.join(H, ".config", "nfua", "explorer", "config.json")
os.makedirs(os.path.dirname(_real_like_cfg), exist_ok=True)
json.dump({"folder_icons": "classic"}, open(_real_like_cfg, "w"))
try:
    CO.pwd.getpwuid = lambda uid: type("P", (), {"pw_dir": H})()
    bridge.core.CFG_PATH = _real_like_cfg
    for _marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[_marker] = "1"
        d_fs._refresh_folder_style()
        open(EX_LOG, "w").close()
        open(SET_LOG, "w").close()
        d_fs._set_folder_style("esports")
        pump(0.1)
        _set_blocked = [json.loads(ln) for ln in open(SET_LOG).read().splitlines() if ln.strip()]
        check("M-187 / R15: %s gate disables style buttons, shows reason, and writes nothing to Explorer or Settings" % _marker,
              P._folder_style_gate() == P.FOLDER_STYLE_LOCKED
              and not d_fs.folder_style_btns["classic"].isEnabled()
              and not d_fs.folder_style_btns["esports"].isEnabled()
              and d_fs.folder_style_msg.isVisible()
              and d_fs.folder_style_msg.text() == P.FOLDER_STYLE_LOCKED
              and json.load(open(_real_like_cfg))["folder_icons"] == "classic"
              and _set_blocked == [],
              (P._folder_style_gate(), d_fs.folder_style_msg.text(), _set_blocked))
        os.environ.pop(_marker, None)
finally:
    os.environ.update(_saved_auto)
    CO.pwd.getpwuid = _orig_getpwuid
    bridge.core.CFG_PATH = _orig_cfg_path
    for _p in (ex_bin, set_bin):
        if os.path.exists(_p):
            os.remove(_p)
d_fs.close()
pump(0.2)

check("no unexpected exceptions", not errs, errs[:1])
finish()
