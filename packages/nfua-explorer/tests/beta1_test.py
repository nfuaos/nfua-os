"""Beta 1 fixes regression tests (offscreen, throwaway HOME, stand-ins only):
- M-181: live accent in look.py + nfua-frames parity (title_active, title_follow_accent, button_side, corner_radius)
- M-183: MenuOrderDialog ("Arrange this menu...") unchecked items render grey, not stuck blue
- M-178: extras.resolve_media_player respects custom .desktop players whose id contains "mpv"
    python3 tests/beta1_test.py        (exit 1 on failure; V=1 prints every check)"""
import json
import os
import pwd
import sys
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")
                or os.path.join(REAL_HOME, "Claude", "nfua-common"))
from nfua_common import testing
from nfua_common.testing import offscreen

SB = offscreen.setup(app="nfua-explorer", scale="1", sandbox=True)
H = os.environ["HOME"]
os.makedirs(SB + "/bin", exist_ok=True)
os.makedirs(H + "/files", exist_ok=True)
os.makedirs(H + "/.local/share/applications", exist_ok=True)
os.makedirs(H + "/.config/nfua/shell", exist_ok=True)
os.makedirs(H + "/.config/nfua/frames", exist_ok=True)

CFGF = SB + "/cfg.json"
FRF = H + "/.config/nfua/frames/settings.json"
THF = H + "/.config/nfua/shell/theme.json"
json.dump({"pins": [H + "/files"], "view": "details"}, open(CFGF, "w"))

# Stand-in gio for M-178 default app resolution
GIO_MODE = SB + "/gio_mode"
GIO = SB + "/bin/gio"
open(GIO, "w").write(f'''#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
if a[:1] == ["mime"]:
    mode = open({GIO_MODE!r}).read().strip() if os.path.exists({GIO_MODE!r}) else "mpv.desktop"
    print(f'Default application for "video/mp4": {{mode}}')
    print(f'Registered applications:\\n\\t{{mode}}')
sys.exit(0)
''')
os.chmod(GIO, 0o755)

for did, name in (("mpv.desktop", "mpv"), ("supermpv.desktop", "SuperMPV"), ("vlc.desktop", "VLC")):
    open(os.path.join(H, ".local/share/applications", did), "w").write(
        f"[Desktop Entry]\nType=Application\nName={name}\nExec=true %f\nMimeType=video/mp4;\n"
    )

os.environ.update(
    NFUA_EXPLORER_CONFIG=CFGF,
    NFUA_EXPLORER_SERVER=SB + "/server.sock",
    NFUA_EXPLORER_FENCE=H + "/files",
    NFUA_FRAMES_SETTINGS=FRF,
    NFUA_SHELL_THEME_FILE=THF,
    NFUA_SHELL_THEME="",
    PATH=SB + "/bin:/usr/bin:/bin",
)
sys.path.insert(0, ROOT)

import core, explorer as X, extras as XT, look, panels as PN, widgets as W  # noqa: E402
from look import K  # noqa: E402
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
app.setStyle("Fusion")
core.init_async()
cfg = core.load_config()
X.__dict__["CFG"] = cfg
W.THUMB_DIR = SB + "/thumbs"

ok, count, failed = True, 0, []


def check(name, cond, detail=""):
    global ok, count
    ok &= bool(cond)
    count += 1
    if not cond:
        failed.append("%s (%s)" % (name, detail) if detail != "" else name)
    if not cond or os.environ.get("V"):
        print(("PASS " if cond else "FAIL ") + name + ((" -> " + repr(detail)) if not cond and detail != "" else ""),
              flush=True)


def pump(t=0.25, cond=None):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)
        if cond and cond():
            break


def shot_colors(widget, rect):
    img = widget.grab().toImage()
    f = img.devicePixelRatio()
    out = set()
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            px, py = int(x * f), int(y * f)
            if 0 <= px < img.width() and 0 <= py < img.height():
                out.add(QColor(img.pixel(px, py)).name())
    return out


# ==========================================================================
# 1. M-181: live accent in look.py & nfua-frames parity
# ==========================================================================
check("M-181: default accent fallback is #0078d7", K.accent.name() == "#0078d7", K.accent.name())

os.environ["NFUA_SHELL_ACCENT"] = "#e81123"
check("M-181: K.accent reads live NFUA_SHELL_ACCENT", K.accent.name() == "#e81123" and K["accent"] == "#e81123",
      (K.accent.name(), K["accent"]))
os.environ.pop("NFUA_SHELL_ACCENT", None)

json.dump({"apps": "dark", "shell": "dark", "accent": "#107c10"}, open(THF, "w"))
look.apply("dark", app)
check("M-181: look.apply refreshes live accent from theme.json", K.accent.name() == "#107c10", K.accent.name())
check("M-181: dark mode keeps field_focus=#7a7a7a and button_border_hover=#d6d6d6",
      K.field_focus.name() == "#7a7a7a" and K.button_border_hover.name() == "#d6d6d6",
      (K.field_focus.name(), K.button_border_hover.name()))
look.apply("light", app)
check("M-181: light mode field_focus and button_border_hover follow custom theme.accent()",
      K.field_focus.name() == "#107c10" and K.button_border_hover.name() == "#107c10",
      (K.field_focus.name(), K.button_border_hover.name()))
look.apply("dark", app)
check("M-181: palette Highlight follows live accent",
      app.palette().color(app.palette().ColorRole.Highlight).name() == "#107c10")

# Custom frameless Explorer window with live watcher
stop_look = X.start_look(app)
json.dump({"title_follow_accent": True, "button_side": "right", "corner_radius": 0}, open(FRF, "w"))
w = X.open_window(cfg, ("dir", H + "/files"))
w.resize(900, 560)
w.show()
w.activateWindow()
pump(0.4)

check("M-181: frameless Header title_h > 0", w.header.title_h > 0, w.header.title_h)
hdr_img = w.header.grab().toImage()
check("M-181: title_follow_accent paints titlebar in live accent #107c10",
      QColor(hdr_img.pixel(hdr_img.width() // 2, 4)).name() == "#107c10",
      QColor(hdr_img.pixel(hdr_img.width() // 2, 4)).name())

# Live accent update via theme.json while window is open
json.dump({"apps": "dark", "shell": "dark", "accent": "#8764b8"}, open(THF, "w"))
pump(1.5, lambda: K.accent.name() == "#8764b8")
pump(0.2)
hdr_img2 = w.header.grab().toImage()
check("M-181: live theme.json accent update refreshes Header titlebar",
      K.accent.name() == "#8764b8" and QColor(hdr_img2.pixel(hdr_img2.width() // 2, 4)).name() == "#8764b8",
      (K.accent.name(), QColor(hdr_img2.pixel(hdr_img2.width() // 2, 4)).name()))

# Explicit title_active overrides when title_follow_accent is False
json.dump({"title_follow_accent": False, "title_active": "#204060", "button_layout": "O|HMC", "corner_radius": 0},
          open(FRF, "w"))
pump(1.5, lambda: look.frames_settings().get("title_active") == "#204060")
pump(0.2)
hdr_img3 = w.header.grab().toImage()
check("M-181: title_active sets active titlebar color",
      QColor(hdr_img3.pixel(hdr_img3.width() // 2, 4)).name() == "#204060",
      QColor(hdr_img3.pixel(hdr_img3.width() // 2, 4)).name())

# Button side: right vs left (both via button_layout="CHM|" and button_side="left")
r_right = w.header._rects()
check("M-181: button_side right places close button on right edge",
      r_right["btn:close"].left() > w.header.width() - 60 and r_right["qat:props"].left() < 60,
      (r_right["btn:close"], r_right["qat:props"]))

json.dump({"title_follow_accent": False, "button_layout": "CHM|", "title_alignment": "center", "corner_radius": 8},
          open(FRF, "w"))
pump(1.5, lambda: look.frames_settings().get("button_side") == "left" and look.frames_settings().get("corner_radius") == 8)
pump(0.2)

r_left = w.header._rects()
check("M-181: button_layout CHM| places close/min/max on the left and shifts QAT right",
      r_left["btn:close"].left() == 0
      and r_left["btn:min"].left() == 46
      and r_left["btn:max"].left() == 92
      and r_left["qat:props"].left() > r_left["btn:max"].right()
      and w.header._hit(r_left["btn:close"].center()) == "btn:close"
      and w.header._hit(r_left["btn:min"].center()) == "btn:min"
      and w.header._hit(r_left["btn:max"].center()) == "btn:max",
      (r_left["btn:close"], r_left["btn:min"], r_left["btn:max"], r_left["qat:props"]))

# Light custom title_active paints dark text for contrast
json.dump({"title_follow_accent": False, "title_active": "#ffffff", "button_layout": "CHM|", "corner_radius": 8},
          open(FRF, "w"))
pump(1.5, lambda: look.frames_settings().get("title_active") == "#ffffff")
w.header.set_state(["File", "Home"], None, "TestTitle", True, "this_pc")
pump(0.2)
title_cols = shot_colors(w.header, w.header.rect().adjusted(150, 2, -120, -w.header.tab_h - 2))
check("M-181: light title_active #ffffff uses dark foreground text",
      "#ffffff" in title_cols and "#000000" in title_cols, sorted(title_cols)[:8])

# Rounded window mask geometry
mask = w.mask()
check("M-181: corner_radius=8 sets non-empty rounded top mask",
      not mask.isEmpty()
      and not mask.contains(QPoint(0, 0))
      and not mask.contains(QPoint(w.width() - 1, 0))
      and mask.contains(QPoint(0, w.height() - 1))
      and mask.contains(QPoint(w.width() - 1, w.height() - 1))
      and mask.contains(QPoint(w.width() // 2, w.height() // 2)),
      (mask.isEmpty(), mask.boundingRect()))

w.showMaximized()
pump(0.3)
check("M-181: maximized window clears rounded mask", w.mask().isEmpty(), w.mask().boundingRect())
w.showNormal()
pump(0.3)
check("M-181: unmaximized window restores rounded mask",
      not w.mask().isEmpty() and not w.mask().contains(QPoint(0, 0)))

json.dump({"corner_radius": 0, "button_side": "right"}, open(FRF, "w"))
pump(1.5, lambda: look.frames_settings().get("corner_radius") == 0)
pump(0.2)
check("M-181: corner_radius=0 clears mask and restores right buttons",
      w.mask().isEmpty() and w.header._rects()["btn:close"].left() > w.header.width() - 60)

w.close()
pump(0.2)

# SPARE window frame refresh: both live _refresh_frames() and open_window() reuse
cfg_fs = dict(cfg)
cfg_fs["features"] = {"fast_start": True}
X.__dict__["CFG"] = cfg_fs
X.drop_spares()
json.dump({"corner_radius": 0, "button_side": "right"}, open(FRF, "w"))
look.frames_settings(refresh=True)
X.make_spare()
check("M-181: SPARE window created with corner_radius=0 (empty mask)",
      len(X.SPARE) == 1 and X.SPARE[0].mask().isEmpty())

json.dump({"corner_radius": 8, "button_side": "left"}, open(FRF, "w"))
pump(1.5, lambda: len(X.SPARE) == 1 and not X.SPARE[0].mask().isEmpty())
check("M-181: _refresh_frames() updates SPARE window mask on live frames change",
      len(X.SPARE) == 1 and not X.SPARE[0].mask().isEmpty()
      and not X.SPARE[0].mask().contains(QPoint(0, 0)))

# Also when frames config changes without watcher firing yet, open_window() refreshes reused SPARE
json.dump({"corner_radius": 0, "button_side": "right"}, open(FRF, "w"))
look.frames_settings(refresh=True)
w_reused = X.open_window(cfg_fs, ("dir", H + "/files"))
pump(0.2)
check("M-181: open_window() refreshes reused SPARE frame mask and button_side",
      w_reused.mask().isEmpty() and w_reused.header._rects()["btn:close"].left() > w_reused.header.width() - 60)
w_reused.close()
X.drop_spares()
X.__dict__["CFG"] = cfg

if stop_look:
    stop_look()
pump(0.2)

# ==========================================================================
# 2. M-183: MenuOrderDialog unchecked items must not render stuck blue
# ==========================================================================
json.dump({"apps": "dark", "shell": "dark", "accent": "#0078d7"}, open(THF, "w"))
look.apply("dark", app)
dlg = PN.MenuOrderDialog("items", ["Open", "Cut", "---", "Delete", "Properties"],
                         ["Open", "Cut", "---", "Delete", "Properties"],
                         hidden=["Delete"])
dlg.resize(620, 480)
dlg.show()
pump(0.4)

# Verify CheckStateRole raw value is int 0 in PyQt6 and delegate does not treat it as shown
del_item = next(dlg.list.item(i) for i in range(dlg.list.count())
                if dlg.list.item(i).data(Qt.ItemDataRole.UserRole) == "Delete")
open_item = next(dlg.list.item(i) for i in range(dlg.list.count())
                 if dlg.list.item(i).data(Qt.ItemDataRole.UserRole) == "Open")
del_idx = dlg.list.indexFromItem(del_item)
open_idx = dlg.list.indexFromItem(open_item)
check("M-183: PyQt6 CheckStateRole returns 0 for unchecked item", del_idx.data(Qt.ItemDataRole.CheckStateRole) == 0,
      repr(del_idx.data(Qt.ItemDataRole.CheckStateRole)))

dlg.list.setCurrentRow(-1)
dlg.list.clearSelection()
pump(0.2)

delegate = dlg.list.itemDelegate()
_, del_tog_rc = delegate._rects(dlg.list.visualRect(del_idx))
_, open_tog_rc = delegate._rects(dlg.list.visualRect(open_idx))

del_cols = shot_colors(dlg.list.viewport(), del_tog_rc)
open_cols = shot_colors(dlg.list.viewport(), open_tog_rc)
acc_hex = K.accent.name()
border_hex = K.border.name()
check("M-183: unchecked toggle renders grey (border), NOT stuck blue (accent)",
      acc_hex not in del_cols and border_hex in del_cols, sorted(del_cols))
check("M-183: checked toggle renders in accent blue",
      acc_hex in open_cols, sorted(open_cols))

# Interactive toggle off: "Open" turns unchecked -> no longer blue
dlg.set_shown("Open", False)
pump(0.2)
open_cols_after = shot_colors(dlg.list.viewport(), open_tog_rc)
check("M-183: toggling Open off switches pill from blue to grey",
      acc_hex not in open_cols_after and border_hex in open_cols_after, sorted(open_cols_after))
dlg.reject()
pump(0.1)

# ==========================================================================
# 3. M-178: Exact mpv.desktop check in extras.resolve_media_player
# ==========================================================================
sample_mp4 = os.path.join(H, "files", "clip.mp4")
open(sample_mp4, "wb").write(b"0" * 16)

open(GIO_MODE, "w").write("supermpv.desktop\n")
pl_custom = XT.resolve_media_player(sample_mp4)
check("M-178: custom wrapper supermpv.desktop is respected (not forced to stock mpv.desktop)",
      pl_custom is not None and pl_custom["label"] == "Play with SuperMPV"
      and pl_custom["app"] is not None and pl_custom["app"].id == "supermpv.desktop",
      pl_custom)

open(GIO_MODE, "w").write("mpv.desktop\n")
pl_stock = XT.resolve_media_player(sample_mp4)
check("M-178: stock mpv.desktop uses Play with mpv",
      pl_stock is not None and pl_stock["label"] == "Play with mpv"
      and pl_stock["app"] is not None and pl_stock["app"].id == "mpv.desktop",
      pl_stock)

open(GIO_MODE, "w").write("vlc.desktop\n")
pl_vlc = XT.resolve_media_player(sample_mp4)
check("M-178: non-mpv player vlc.desktop is respected",
      pl_vlc is not None and pl_vlc["label"] == "Play with VLC"
      and pl_vlc["app"] is not None and pl_vlc["app"].id == "vlc.desktop",
      pl_vlc)

print("beta1_test: %d checks, %d failed%s" % (count, len(failed), (": " + "; ".join(failed)) if failed else ""),
      flush=True)
testing.qt_exit(0 if ok else 1)
