"""Personalize > Colors (colours.py): light / dark / custom and the accent, written only through the
library, live both ways, locked in a Claude session; the swatch list equals Settings' (read as text).
Offscreen, private HOME and XDG_CONFIG_HOME (the theme file is the sandbox's own; never the real
one).        python3 tests/test_colours.py"""
import ast, json, os, re, sys, tempfile, time
SB = tempfile.mkdtemp(prefix="w10d-col-", dir=os.path.expanduser("~/.cache"))
H = SB + "/home"
for d in (".config", ".cache"):
    os.makedirs(H + "/" + d)
REAL_SETTINGS = os.path.join(os.path.expanduser("~"), "Claude", "nfua-settings", "iconlook.py")
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER", "NFUA_SHELL_THEME", "NFUA_SHELL_THEME_FILE",
          "WIN10SHELL_THEME", "WIN10SHELL_THEME_FILE", "NFUA_SHELL_THEME", "NFUA_SHELL_THEME_FILE"):
    os.environ.pop(k, None)
os.environ.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB,
                  QT_QPA_PLATFORM="offscreen", NFUA_DESKTOP_CONFIG_DIR=SB + "/cfg", NFUA_DESKTOP_SERVER=SB + "/none.sock")
# stand-in nfua-frames & nfua-taskbar: keep state in JSON files and log every call (never the real ones)
os.makedirs(SB + "/bin")
FR, FRLOG = SB + "/frames.json", SB + "/frames.log"
TB, TBLOG = SB + "/taskbar.json", SB + "/taskbar.log"
open(SB + "/bin/nfua-frames", "w").write("""#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
open(%r, "a").write(" ".join(a) + "\\n")
st = json.load(open(%r))
if a == ["--status"]:
    print(json.dumps({"settings": st})); sys.exit(0)
if a[:1] == ["--get"] and len(a) == 2:
    print(st.get(a[1], "")); sys.exit(0)
if a == ["--sync-accent"]:
    sys.exit(0)
if a[:1] == ["--set"]:
    pairs = a[1:]
    for i in range(0, len(pairs) - 1, 2):
        k, v = pairs[i], pairs[i + 1]
        if k == "corner_radius":
            st[k] = int(v)
        elif k == "title_follow_accent":
            st[k] = v.lower() in ("true", "1", "on", "yes")
        elif k == "title_active":
            st[k] = "#000000" if v == "default" else v
            if not st.get("title_follow_accent"):
                st["effective_title_active"] = st[k]
        else:
            st[k] = v
    json.dump(st, open(%r, "w"))
    sys.exit(0)
sys.exit(2)
""" % (FRLOG, FR, FR))
os.chmod(SB + "/bin/nfua-frames", 0o755)
json.dump({"corner_radius": 6, "button_side": "right", "title_active": "#000000",
           "title_follow_accent": False, "effective_title_active": "#000000"}, open(FR, "w"))

open(SB + "/bin/nfua-taskbar", "w").write("""#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
open(%r, "a").write(" ".join(a) + "\\n")
st = json.load(open(%r))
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
    json.dump(st, open(%r, "w"))
    sys.exit(0)
sys.exit(2)
""" % (TBLOG, TB, TB))
os.chmod(SB + "/bin/nfua-taskbar", 0o755)
json.dump({"accent": False, "colors.accent": None, "style": "classic", "alignment": "left"}, open(TB, "w"))
os.environ["PATH"] = SB + "/bin:/usr/bin:/bin"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: F401  (finds the library)
wire.setup()
import colours as CO
from nfua_common import theme
from PyQt6.QtWidgets import QApplication
app = QApplication([])
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)), flush=True)
    if not cond:
        fails.append(name)


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            return True
    return bool(cond and cond())


def saved():
    try:
        return json.load(open(theme.mode_file()))
    except (OSError, ValueError):
        return {}


check("the theme file is the sandbox's own", os.path.realpath(theme.mode_file()).startswith(os.path.realpath(H) + os.sep),
      theme.mode_file())
# ---- the swatches are Settings' list (plus Pure Black #000000)
src = open(os.path.join(os.path.dirname(os.path.dirname(ROOT)), "Claude", "nfua-settings", "iconlook.py")
           if not os.path.exists(REAL_SETTINGS) else REAL_SETTINGS).read()
m = re.search(r"^SWATCHES\s*=\s*(\[.*?\])", src, re.S | re.M)
theirs = ast.literal_eval(m.group(1)) if m else None
check("the accent swatches match Settings' list + Pure Black (#000000), default blue first",
      theirs is not None and CO.SWATCHES[0] == CO.DEFAULT_ACCENT and "#000000" in CO.SWATCHES
      and (theirs == CO.SWATCHES or [c for c in CO.SWATCHES if c != "#000000"] == theirs),
      (theirs, CO.SWATCHES))

theme.set_mode(apps="dark", shell="dark")
sec = CO.ColorsSection()
sec.show(); pump(0.3)
check("Dark in force: the combo says Dark, no custom rows", sec.mode.currentText() == "Dark" and not sec.custom_part.isVisible())
sec.mode.setCurrentIndex(0); pump(0.3)
check("Light: both keys written light", saved().get("apps") == "light" and saved().get("shell") == "light", saved())
sec.mode.setCurrentIndex(2); pump(0.2)
check("Custom: the two rows show, nothing written yet", sec.custom_part.isVisible() and saved().get("apps") == "light")
sec.rows["apps"].setCurrentIndex(1); pump(0.3)
check("Custom > app mode Dark: only apps written", saved().get("apps") == "dark" and saved().get("shell") == "light", saved())
check("... and Custom stays chosen", sec.mode.currentText() == "Custom")

# ---- accent
sec.swatches["#e3008c"].click(); pump(0.3)
check("a swatch: the accent written through the library", saved().get("accent") == "#e3008c" and theme.accent() == "#e3008c")
check("... marked as current, the cells keep their size", sec.swatches["#e3008c"].property("current")
      and all(b.width() == CO.SWATCH and b.height() == CO.SWATCH for b in sec.swatches.values()))
sec.reset.click(); pump(0.3)
check("Reset to default: the accent key removed", "accent" not in saved() and theme.accent() == CO.DEFAULT_ACCENT, saved())

# ---- rounded window corners (the frames app's corner_radius; 0 = sharp)
import json as _j
sec.refresh(); pump(0.2)
# ---- Pure Black swatch has visible border on dark mode
blk_img = sec.swatches["#000000"].grab().toImage()
edge_px = blk_img.pixelColor(0, 0)
center_px = blk_img.pixelColor(CO.SWATCH // 2, CO.SWATCH // 2)
check("M-132: Pure Black (#000000) swatch renders subtle visible border on dark mode",
      (edge_px.red(), edge_px.green(), edge_px.blue()) != (0, 0, 0)
      and (center_px.red(), center_px.green(), center_px.blue()) == (0, 0, 0),
      (edge_px.getRgb(), center_px.getRgb()))

# ---- M-134: Window frames single-call update (no double --set / Default flash)
open(FRLOG, "w").close()
sec.set_target("frames"); pump(0.1)
sec.swatches["#e81123"].click(); pump(0.2)
fr_lines = [ln for ln in open(FRLOG).read().splitlines() if ln.startswith("--set ")]
check("M-134: Window frames swatch uses a single --set call (title_follow_accent + title_active)",
      fr_lines == ["--set title_follow_accent false title_active #e81123"], fr_lines)
open(FRLOG, "w").close()
sec.reset.click(); pump(0.2)
fr_reset_lines = [ln for ln in open(FRLOG).read().splitlines() if ln.startswith("--set ")]
check("M-134: Window frames Reset uses a single --set call",
      fr_reset_lines == ["--set title_follow_accent false title_active default"], fr_reset_lines)

# ---- M-133: Taskbar Follow accent vs Reset to default
sec.set_target("taskbar"); pump(0.1)
check("M-133: Taskbar default has Follow accent enabled and Reset disabled",
      sec.follow_btn.isEnabled() and not sec.reset.isEnabled())
sec.swatches["#107c10"].click(); pump(0.2)
tb_st = _j.load(open(TB))
check("M-133: Taskbar swatch sets accent=True and colors.accent",
      tb_st["accent"] is True and tb_st["colors.accent"] == "#107c10", tb_st)
sec.follow_btn.click(); pump(0.2)
tb_follow = _j.load(open(TB))
check("M-133: Taskbar Follow accent sets accent=True and colors.accent=None",
      tb_follow["accent"] is True and tb_follow["colors.accent"] is None
      and not sec.follow_btn.isEnabled() and sec.reset.isEnabled(), tb_follow)
sec.reset.click(); pump(0.2)
tb_reset = _j.load(open(TB))
check("M-133: Taskbar Reset to default sets accent=False and colors.accent=None",
      tb_reset["accent"] is False and tb_reset["colors.accent"] is None
      and sec.follow_btn.isEnabled() and not sec.reset.isEnabled(), tb_reset)
sec.set_target("accent"); pump(0.1)

# ---- M-132: Window buttons on left toggle, Taskbar Classic/Modern + Left/Centered, Look presets
open(FRLOG, "w").close()
sec.buttons_left.click(); pump(0.2)
bl_lines = [ln for ln in open(FRLOG).read().splitlines() if ln.startswith("--set ")]
check("M-132: Window buttons on left issues single --set button_side left",
      bl_lines == ["--set button_side left"] and _j.load(open(FR))["button_side"] == "left", (bl_lines, _j.load(open(FR))))
open(FRLOG, "w").close()
sec.buttons_left.click(); pump(0.2)
br_lines = [ln for ln in open(FRLOG).read().splitlines() if ln.startswith("--set ")]
check("M-132: unticking Window buttons on left issues single --set button_side right",
      br_lines == ["--set button_side right"] and _j.load(open(FR))["button_side"] == "right", (br_lines, _j.load(open(FR))))

sec.tb_style_btns["modern"].click(); pump(0.2)
sec.tb_align_btns["center"].click(); pump(0.2)
tb_mod = _j.load(open(TB))
check("M-132: Taskbar row updates style=modern and alignment=center",
      tb_mod["style"] == "modern" and tb_mod["alignment"] == "center", tb_mod)

sec.preset_btns["left_dock"].click(); pump(0.2)
check("M-132: Left-Control Dock preset applies modern+center+left buttons+rounded corners",
      _j.load(open(TB))["style"] == "modern" and _j.load(open(TB))["alignment"] == "center"
      and _j.load(open(FR))["button_side"] == "left" and _j.load(open(FR))["corner_radius"] > 0
      and sec.preset_btns["left_dock"].isChecked(), (_j.load(open(TB)), _j.load(open(FR))))

sec.preset_btns["classic"].click(); pump(0.2)
check("M-132: Classic Desktop preset applies classic+left+right buttons+sharp corners",
      _j.load(open(TB))["style"] == "classic" and _j.load(open(TB))["alignment"] == "left"
      and _j.load(open(FR))["button_side"] == "right" and _j.load(open(FR))["corner_radius"] == 0
      and sec.preset_btns["classic"].isChecked(), (_j.load(open(TB)), _j.load(open(FR))))

sec.preset_btns["modern"].click(); pump(0.2)
check("M-132: Modern Centered preset applies modern+center+right buttons+remembered rounded corners",
      _j.load(open(TB))["style"] == "modern" and _j.load(open(TB))["alignment"] == "center"
      and _j.load(open(FR))["button_side"] == "right" and _j.load(open(FR))["corner_radius"] == 6
      and sec.preset_btns["modern"].isChecked(), (_j.load(open(TB)), _j.load(open(FR))))

# restore FR corner_radius=6 before corner tests
_j.dump({"corner_radius": 6, "button_side": "right", "title_active": "#000000",
         "title_follow_accent": False, "effective_title_active": "#000000"}, open(FR, "w"))
sec.refresh(); pump(0.2)
check("corners: ticked while the frames have a radius (6)", sec.corners.isChecked() and sec.corners.isEnabled())
sec.corners.setChecked(False)
check("unticked: --set corner_radius 0", pump(5, lambda: _j.load(open(FR))["corner_radius"] == 0), open(FRLOG).read())
sec.refresh(); pump(0.2)
check("... shown unticked", not sec.corners.isChecked())
sec.corners.setChecked(True)
check("ticked again: the radius it had before (6), not the default", pump(5, lambda: _j.load(open(FR))["corner_radius"] == 6),
      open(FRLOG).read())
os.remove(CO._radius_file())
_j.dump({"corner_radius": 0, "button_side": "right"}, open(FR, "w")); sec.refresh(); pump(0.2)
sec.corners.setChecked(True)
check("ticked with nothing remembered: the user's 8", pump(5, lambda: _j.load(open(FR))["corner_radius"] == 8), open(FRLOG).read())

# ---- live: a change made elsewhere (Settings) shows here at once
theme.set_accent("#107c10")
check("an accent set elsewhere is shown here at once", pump(3, lambda: sec.swatches["#107c10"].property("current")))
theme.set_mode(apps="light", shell="light")
sec2 = CO.ColorsSection(); pump(0.3)
check("a fresh section after both light: Light", sec2.mode.currentText() == "Light")
theme.set_mode(apps="dark", shell="dark")
check("... and Dark when Settings sets dark", pump(3, lambda: sec2.mode.currentText() == "Dark"), sec2.mode.currentText())

# ---- More color settings: Settings at its Colours page
import subprocess
calls = []
real_popen = subprocess.Popen
subprocess.Popen = lambda argv, **k: calls.append(argv)
import nfua_common.apps as A
real_run = A.run_args
A.run_args = lambda *a: ["nfua-settings"] + list(a[1:])
sec.open_settings()
subprocess.Popen, A.run_args = real_popen, real_run
check("More color settings: Settings --page colours", calls == [["nfua-settings", "--page", "colours"]], calls)

# ---- an agent session (CLAUDE* / ANTIGRAVITY_* / AGY_*): locked with the reason, nothing written
import pwd as _pwd
real_getpwuid = _pwd.getpwuid
CO.pwd.getpwuid = lambda uid: type("P", (), {"pw_dir": H})()     # this sandbox plays the real home
from nfua_common import automation as _auto
_saved_markers = {k: os.environ.pop(k) for k in _auto.keys()}
try:
    for _marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[_marker] = "1"
        before = saved()
        sec3 = CO.ColorsSection(); pump(0.2)
        sec3.swatches["#ff8c00"].click(); sec3.mode.setCurrentIndex(0); pump(0.3)
        _fr_before = open(FR).read()
        _tb_before = open(TB).read()
        sec3.corners.setChecked(not sec3.corners.isChecked()); pump(1)
        check("%s session: locked with the reason, controls off, nothing written" % _marker,
              CO.gate() == CO.LOCKED and sec3.msg.text() == CO.LOCKED and not sec3.swatches["#ff8c00"].isEnabled()
              and not sec3.corners.isEnabled() and not sec3.buttons_left.isEnabled()
              and all(not b.isEnabled() for b in sec3.tb_style_btns.values())
              and all(not b.isEnabled() for b in sec3.preset_btns.values())
              and saved() == before and open(FR).read() == _fr_before and open(TB).read() == _tb_before,
              (CO.gate(), sec3.msg.text(), saved()))
        sec3.stop()
        os.environ.pop(_marker, None)
finally:
    os.environ.update(_saved_markers)
    CO.pwd.getpwuid = real_getpwuid

# ---- the dialog: Colors between Background and Desktop icons
psrc = open(os.path.join(ROOT, "personalize.py")).read()
check("Personalize: Background, then Colors, then Desktop icons", psrc.index('head = QLabel("Background")') <
      psrc.index("colours.ColorsSection") < psrc.index('head2 = QLabel("Desktop icons")'))
for s in (sec, sec2):
    s.stop()
import shutil
shutil.rmtree(SB, ignore_errors=True)
print("%d checks, %s" % (count[0], "ALL OK" if not fails else "%d FAILED" % len(fails)), flush=True)
from nfua_common import testing  # noqa: E402
testing.qt_exit(1 if fails else 0)
