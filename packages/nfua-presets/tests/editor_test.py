"""The preset editor, offscreen (run through nfua_offscreen): list limits 2..6, order, every
field, saving and refusing, the Claude gate, pictures in both looks."""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_presets import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402
TMP = offscreen.setup(app="nfua-presets")
testing.require_harness()
for k in [k for k in os.environ if automation.is_marker(k)]:
    del os.environ[k]
import standins  # noqa: E402
TOP = os.path.join(TMP if isinstance(TMP, str) else os.environ["HOME"], "presets-editor")
os.makedirs(TOP, exist_ok=True)
os.environ.update(standins.make(TOP))

from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common import fonts, theme  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_presets import store  # noqa: E402
from nfua_presets.ui import app as appmod  # noqa: E402
from nfua_presets.ui.editor import Editor  # noqa: E402

t = Checks("editor")
qa = QApplication.instance() or QApplication(sys.argv[:1])
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
applied = []
ed = Editor(pixmap_for=appmod.slot_pixmap, on_apply=applied.append)
ed.quiet_close = True
ed.show()
qa.processEvents()

t.eq([ed.list.item(i).text() for i in range(ed.list.count())], ["Max FPS", "Max smoothness", "Normal"], "default Beta 1 presets listed")
t.eq(ed.c_comp.currentData(), False, "Max FPS: compositor off")
t.eq((ed.e_name.text(), ed.c_gm.currentData(), ed.c_cap.currentData(), ed.c_vs.currentData(), ed.c_plan.currentData()),
     ("Max FPS", None, 0, False, "performance"), "Max FPS loaded: Game Mode left as is, no cap, V-Sync off, High performance plan")
t.eq(ed.c_cap.itemText(ed.c_cap.findData("auto")), "Refresh rate - 3", "auto cap dropdown label uses Refresh rate - 3")
t.ok("Proton games: next start" in ed.when["fps_cap"].text() and "MangoHud: live" in ed.when["fps_cap"].text(),
     "when-note under the frame cap (%s)" % ed.when["fps_cap"].text())
t.ok(not ed.c_gpu.isEnabled() and "not available yet" in ed.when["gpu_watts"].text(), "GPU power limit: not available yet")
t.eq([ed.c_plan.itemData(i) for i in range(ed.c_plan.count())], [None, "balanced", "power-saver", "performance"],
     "power plans from Power Options (stand-in)")
t.ok(ed.c_fx is None, "M-196: window_effects hidden in Beta 1 editor")
ed.c_comp.setCurrentIndex(1)
t.ok("costs frames in games" in ed.when["compositor"].text() and "F12" not in ed.when["compositor"].text(),
     "M-176: compositor note says costs frames without stale F12 text", ed.when["compositor"].text())
ed.c_comp.setCurrentIndex(2)
ed.select(2)
t.ok(ed.x_restore.isChecked() and not ed.g_set.isEnabled(), "Normal: restore ticked, settings greyed")

for theme_name in ("dark", "light"):
    os.environ["NFUA_SHELL_THEME"] = theme_name
    c = theme.named(theme_name)
    qa.setPalette(qmode.palette("apps", theme_name))
    qa.setStyleSheet(theme.style_sheet(font=fonts.family("ui"), light=theme_name == "light", indicators=True)
                     + appmod.QSS % c)
    ed.select(1)
    qa.processEvents()
    ed.grab().save(os.path.join(SHOTS, "editor-%s.png" % theme_name))

# limits 2..6
for _ in range(5):
    ed.add()
t.eq(len(ed.items), 6, "up to 6 presets")
t.ok(not ed.b_add.isEnabled(), "Add greyed at 6")
while len(ed.items) > 2:
    ed.remove()
t.eq(len(ed.items), 2, "down to 2 presets")
t.ok(not ed.b_del.isEnabled(), "Remove greyed at 2")
ed.defaults()
t.eq(len(ed.items), 3, "Restore defaults")

# order
ed.select(2)
ed.move(-1)
t.eq([p["id"] for p in ed.items], ["max-fps", "normal", "smooth"], "Up moves the preset")
t.eq(ed.cur, 1, "the moved preset stays selected")
ed.move(1)

# fields
ed.select(0)
ed.e_name.setText("Competitive")
ed.e_name.textEdited.emit("Competitive")
ed.c_cap.setCurrentIndex(3)
ed.s_cap.setValue(240)
ed.c_vs.setCurrentIndex(0)
ed.c_plan.setCurrentIndex(ed.c_plan.findData("power-saver"))
ed.c_icon.setCurrentIndex(ed.c_icon.findData("presets.custom"))
ed.c_cpu.setCurrentIndex(ed.c_cpu.findData("off"))
t.eq(ed.items[0]["settings"]["gamemode_cpu"], "off", "Game Mode CPUs: No split")
t.ok("when Game Mode turns on" in ed.when["gamemode_cpu"].text(), "its when-note", ed.when["gamemode_cpu"].text())
p0 = ed.items[0]
t.eq((p0["name"], p0["settings"]["fps_cap"], p0["settings"]["vsync"], p0["settings"]["power_plan"], p0["icon"]),
     ("Competitive", 240, None, "power-saver", "presets.custom"), "edits reach the preset")
t.eq(ed.list.item(0).text(), "Competitive", "the list follows the name")
t.ok(ed.changed() and "not saved" in ed.l_status.text(), "changed and said so")
t.ok(ed.save(), "Save")
data = json.load(open(store.settings_path()))
t.eq(data["presets"][0]["settings"]["fps_cap"], 240, "settings.json holds the new cap")
t.eq((data.get("colour_max_fps"), "colour_beauty" in data), ("#ff374b", False),
     "a fixed preset's colour is saved in its colour key (no colour_beauty in Beta 1)")
t.eq(store.load()[0][0]["name"], "Competitive", "store.load reads it back")
t.ok(store.settings_path().startswith(TOP), "settings written inside the test's own home")

# refuse a duplicate name
ed.select(1)
ed.e_name.setText("competitive")
ed.e_name.textEdited.emit("competitive")
t.ok(not ed.save() and "Not saved" in ed.l_status.text(), "two presets of one name: not saved, said why")
t.eq(json.load(open(store.settings_path()))["presets"][1]["name"], "Max smoothness", "the file keeps the old list")
ed.e_name.setText("Smooth")
ed.e_name.textEdited.emit("Smooth")

# apply now saves first, then hands the preset over
ed.select(0)
ed.apply_now()
t.ok(applied and applied[-1]["name"] == "Competitive" and not ed.changed(), "Apply now: saved, preset handed over")

# a PC without an NVIDIA card: the power limit is greyed and says "not on this GPU"
import gpu_trees  # noqa: E402
nv_root = os.environ["NFUA_GPU_ROOT"]
os.environ["NFUA_GPU_ROOT"] = gpu_trees.make(TOP, "amd")
ed3 = Editor(pixmap_for=appmod.slot_pixmap, on_apply=applied.append)
ed3.quiet_close = True
ed3.select(0)
t.ok(not ed3.c_gpu.isEnabled() and ed3.when["gpu_watts"].text() == "not on this GPU",
     "AMD card: GPU power limit greyed, 'not on this GPU'", ed3.when["gpu_watts"].text())
ed3.select(next(i for i, p in enumerate(ed3.items) if p["settings"].get("vsync") is not None and not p["restore"]))
t.ok("vblank_mode" in ed3.when["vsync"].text(), "AMD card: the V-Sync note names Mesa's vblank_mode",
     ed3.when["vsync"].text())
ed3.close()
os.environ["NFUA_GPU_ROOT"] = nv_root
t.ok("vblank_mode" not in ed.when["vsync"].text(), "NVIDIA card: no Mesa note")

# the Claude gate
os.environ["CLAUDECODE"] = "1"
ed2 = Editor(pixmap_for=appmod.slot_pixmap, on_apply=applied.append)
ed2.quiet_close = True
t.ok(not ed2.b_apply.isEnabled() and "automation session" in ed2.b_apply.toolTip(), "from an automation session Apply now is greyed")
del os.environ["CLAUDECODE"]
testing.qt_exit(t)
