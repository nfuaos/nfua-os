""""Start button & wheel", offscreen (run through nfua_offscreen): both tabs, the wheel's new
fields (text on / off, picture file), the live preview and glow colours, Reset to defaults; the
Start button tab's patterns, constructor, rules, off switch, saving, the stand-in renderer and
the built-ins from the taskbar; look sheets of both tabs in both looks."""
import json
import os
import sys
import time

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
TOP = os.path.join(TMP if isinstance(TMP, str) else os.environ["HOME"], "presets-configurator")
os.makedirs(TOP, exist_ok=True)
os.environ.update(standins.make(TOP))

from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common import fonts, theme  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_presets import logopatterns as lp, store  # noqa: E402
from nfua_presets.ui import app as appmod, wheel as wheelmod  # noqa: E402
from nfua_presets.ui.configurator import Configurator  # noqa: E402
from nfua_presets.ui.starttab import StartTab, draw_button  # noqa: E402

t = Checks("configurator")
qa = QApplication.instance() or QApplication(sys.argv[:1])
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
applied = []
cf = Configurator(pixmap_for=appmod.slot_pixmap, on_apply=applied.append)
cf.quiet_close = True
cf.show()
qa.processEvents()
ed, st = cf.wheel, cf.start

# ---- the window ------------------------------------------------------------------------------
print("--", "window")
t.eq(cf.windowTitle(), "Start button & wheel", "window title")
t.eq([cf.tabs.tabText(i) for i in range(cf.tabs.count())], ["&Wheel", "S&tart button"], "two tabs")
cf.show_tab("start")
t.eq(cf.state()["tab"], "start", "--configure start opens the Start button tab")
cf.show_tab("wheel")
t.ok(not ed.b_close.isVisible() and cf.b_close.isVisible() and cf.b_save.isVisible(),
     "unified horizontal footer on Configurator (one Save and Close)")

# ---- Wheel tab -------------------------------------------------------------------------------
print("--", "wheel tab")
t.eq(cf.b_defaults.text(), "Reset to &defaults", "Reset to defaults")
t.ok(not ed.preview_pixmap().isNull(), "live wheel preview drawn")
ed.set_preview_mode("dark")
d0 = ed.preview_pixmap().toImage()
ed.set_preview_mode("light")
l0 = ed.preview_pixmap().toImage()
t.ok(d0.pixelColor(4, 4).lightness() < l0.pixelColor(4, 4).lightness(), "dark preview darker than the light one")
ed.set_preview_mode("dark")
ed.select(0)
t.ok(not ed.s_cap.isVisible() and not ed.s_gpu.isVisible(), "irrelevant spinboxes hidden when No cap / Leave as is")
ed.select(1)
ed._select_id("max-fps")
t.eq(ed.cur, 0, "clicking a wheel slice selects its preset")
glow = {r.text().split(":")[0].split("&nbsp; ")[-1]: r.property("glow") for r in ed.glow_rows}
t.eq(cf.state()["glow"], {"max-fps": "#ff6978", "smooth": "#be80f9", "normal": None},
     "Start glow colour per sector (= state.json active_colour)")
t.ok(any("no glow" in r.text() for r in ed.glow_rows), "Normal: no glow, said so")
t.eq(sum(r.isVisible() for r in ed.glow_rows), 3, "one glow row per sector (rows reused, none left over)")

# Game Mode on / off / leave per sector
ed.select(0)
for i, want in ((2, False), (0, None), (1, True)):
    ed.c_gm.setCurrentIndex(i)
    t.eq(ed.items[0]["settings"]["gamemode"], want, "Game Mode: %s" % {None: "leave", True: "on", False: "off"}[want])

# text off: the icon only (the preview changes; the wheel draws no name)
before = ed.preview_pixmap().toImage()
t.ok(ed.x_text.isChecked(), "text shown by default")
ed.x_text.setChecked(False)
t.eq(ed.items[0]["show_text"], False, "show_text off reaches the preset")
t.ok(ed.preview_pixmap().toImage() != before, "the preview follows at once")
with_text = [dict(p, show_text=True) for p in store.wheel_order(ed.items)]
no_text = [dict(p, show_text=False) for p in store.wheel_order(ed.items)]
a = wheelmod.render(with_text, "dark", None, appmod.slot_pixmap).toImage()
b = wheelmod.render(no_text, "dark", None, appmod.slot_pixmap).toImage()
t.ok(a != b and a.size() == b.size(), "the wheel's own render: icon-only sectors differ from named ones")

# a picture file instead of the icon
pic = os.path.join(TOP, "home", "Pictures", "cs.png")
os.makedirs(os.path.dirname(pic), exist_ok=True)
img = QImage(64, 32, QImage.Format.Format_ARGB32)
img.fill(QColor("#00ff00"))
img.save(pic)
ed._set_picture(pic)
t.eq(ed.items[0]["icon_file"], "~/Pictures/cs.png", "picture kept as a ~ path")
t.ok("cs.png" in ed.l_pic.text() and ed.b_nopic.isEnabled(), "the picture is named, 'Use the icon' enabled")
pm = wheelmod.file_pixmap(pic, 32)
t.ok(pm is not None and pm.width() == 32 and pm.toImage().pixelColor(16, 16) == QColor("#00ff00")
     and pm.toImage().pixelColor(16, 2).alpha() == 0, "the picture is fitted into the square, aspect kept")
t.eq(wheelmod.file_pixmap(os.path.join(TOP, "missing.png"), 24), None, "a missing picture: None")
ed._set_picture(os.path.join(TOP, "missing.png"))
t.ok("cannot be read" in ed.l_pic.text(), "a missing picture: said so, the icon is shown")
ed._set_picture(pic)
t.ok(ed.save(), "Save")
data = json.load(open(store.settings_path()))
t.eq((data["presets"][0]["show_text"], data["presets"][0]["icon_file"]), (False, "~/Pictures/cs.png"),
     "settings.json holds show_text and icon_file")
t.eq((store.load()[0][0]["show_text"], store.load()[0][1]["show_text"]), (False, True), "read back (others: true)")
t.raises(ValueError, lambda: store.check_presets([{"name": "A", "icon_file": 5}, {"name": "B"}]),
         "icon_file: a path or null")
ed._set_picture(None)
t.eq(ed.items[0]["icon_file"], None, "Use the icon clears the picture")

# Choose a picture...: the library's Open dialog (stand-in for its Qt dialog, no portal), never QFileDialog
from nfua_common.qt import filedialog  # noqa: E402
from nfua_presets.ui import editor as editormod  # noqa: E402
from PyQt6.QtWidgets import QFileDialog  # noqa: E402
os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"
asked, replies, direct = [], [], []


def _stand_in(mode, parent=None, title="", folder=None, filters=None, multiple=False, **_k):
    asked.append((mode, title, folder, filters, multiple))
    r = replies.pop(0) if replies else None
    return filedialog.Result(paths=r if isinstance(r, list) else [r], via="qt") if r else \
        filedialog.Result(via="qt", cancelled=True)


_real_qt, _real_get, _real_open = filedialog.qt_dialog, QFileDialog.getOpenFileName, filedialog.open
filedialog.qt_dialog = _stand_in
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: direct.append(a) or ("", ""))
try:
    ed.select(0)
    replies.append(pic)
    ed.pick_picture()
    t.eq(ed.items[0]["icon_file"], "~/Pictures/cs.png", "Choose a picture: the chosen file is the sector's picture")
    t.ok(asked and asked[-1][0] == "open" and not asked[-1][4] and "*.png" in (asked[-1][3] or ""),
         "Choose a picture: one Open dialog (one file, the picture filter)", asked)
    t.eq(asked[-1][2] if asked else None, os.path.dirname(pic), "it starts in the current picture's folder")
    replies.append(None)
    ed.pick_picture()
    t.eq(ed.items[0]["icon_file"], "~/Pictures/cs.png", "Choose a picture: Cancel keeps the picture")
    other = os.path.join(TOP, "home", "Pictures", "b.png")
    img.save(other)
    filedialog.open = lambda *_a, **_k: [other, pic]          # a list, as with multiple=True: not taken as a path
    ed.pick_picture()
    t.eq(ed.items[0]["icon_file"], "~/Pictures/cs.png", "a list answer is not mistaken for a path")
    filedialog.open = _real_open
    t.eq(direct, [], "no direct QFileDialog call (the shell's chooser instead)")
    src = open(editormod.__file__, encoding="utf-8").read()
    t.ok("QFileDialog" not in src, "editor.py has no QFileDialog left")
finally:
    filedialog.qt_dialog, QFileDialog.getOpenFileName = _real_qt, _real_get
    filedialog.open = _real_open
    del os.environ["NFUA_COMMON_FILEDIALOG"]
ed._set_picture(None)
ed.add()
t.eq(sum(r.isVisible() for r in ed.glow_rows), 4, "a sector added: four glow rows")
ed.defaults()
t.eq(sum(r.isVisible() for r in ed.glow_rows), 3, "back to three glow rows")
t.eq([p["id"] for p in ed.items], ["max-fps", "smooth", "normal"], "Reset to defaults: the three Beta 1 presets")
t.ok(all(p["show_text"] and p["icon_file"] is None for p in ed.items), "Reset: text on, no picture")
ed.save()

# ---- Start button tab ------------------------------------------------------------------------
print("--", "start tab")
cf.show_tab("start")
qa.processEvents()
t.eq(st.all_ids()[:5], ["builtin:base", "builtin:preset-max-fps", "builtin:game", "builtin:mic", "builtin:camera"],
     "fallback built-ins listed first")
t.ok(all("(built in)" in st.l_pats.item(i).text() for i in range(5)), "built-ins marked")
t.eq(st.builtins_from, "fallback", "no --logo-patterns in this taskbar: the fallback built-ins")
st.select_pattern("builtin:game")
t.ok(not st.cells[0].isEnabled() and not st.e_name.isEnabled() and not st.b_delp.isEnabled(), "built-ins read only")
t.ok("Approximate" not in st.l_render.text() and not st.l_pats.item(0).icon().isNull(),
     "no Approximate disclaimer and pattern list has 3x3 thumbnails", st.l_render.text())
t.ok(not st.l_layers.isVisible(), "layer priority list tucked behind toggle by default")
pid = st.duplicate()
t.eq((pid, st.pattern()["name"], st.pattern()["squares"][1], st.pattern()["off"], "priority" in st.pattern()),
     ("game-mode-copy", "Game Mode copy", "#16c60c", "dark", False), "Duplicate: an own copy (no priority key)")
t.ok(st.cells[0].isEnabled() and st.b_delp.isEnabled(), "own pattern editable")
st.e_name.setText("Alpha game")
st.e_name.textEdited.emit("Alpha game")
st.set_square(4, "#ff8800")
st.set_square(0, "base")
st.set_square(2, "ink")
st.set_square(6, "accent")
st.g_glow.setChecked(True)
t.eq(st.pattern()["glow"], {"colour": "accent", "strength": 60, "size": 100}, "glow on: accent, 100 % by default")
st._glow_colour_changed("#ff7a00")
st.s_gstr.setValue(80)
st.s_gsize.setValue(70)
t.eq(st.s_gsize.minimum(), 40, "glow size from 40 %")
st.c_anim.setCurrentIndex(lp.ANIMS.index("breathe"))
t.eq((st.pattern()["glow"], st.pattern()["anim"], st.pattern()["period_ms"]),
     ({"colour": "#ff7a00", "strength": 80, "size": 70}, "breathe", 2400), "glow colour, strength, size; breathe")
st.c_off.setCurrentIndex(0)
t.eq(st.pattern()["off"], "hidden", "off squares: not drawn")
im = draw_button(st.pattern(), "classic", "normal", "dark").toImage()
t.eq((im.width(), im.height()), (50, 40), "approximate drawing: the classic Medium Start button 50 x 40")
t.eq(im.pixelColor(25, 20).name(), "#ff8800", "approximate drawing: the centre square")
t.ok(all(not st.previews[k].pixmap().isNull() for k in st.previews), "6 previews (3 sizes x 2 looks)")
t.ok(st.previews[("dark", "large")].pixmap().width() > st.previews[("dark", "small")].pixmap().width(), "sizes differ")
st.c_style.setCurrentIndex(1)
_sp = st.previews[("dark", "small")].pixmap()
t.eq(round(_sp.width() / _sp.devicePixelRatio()), 28, "modern taskbar: Small button 28 px wide")
t.ok(st.b_style_modern.isChecked() and not st.b_style_classic.isChecked(), "segmented pill stays synced with style")
st.c_style.setCurrentIndex(0)
t.ok(st.b_style_classic.isChecked() and not st.b_style_modern.isChecked(), "segmented pill returns to Classic")

# low-contrast tiles dropdown + live draw_button contrast check (< 1.8)
t.eq([st.c_low_contrast.itemData(i) for i in range(st.c_low_contrast.count())],
     ["outline", "shade", "as-is"], "Low-contrast tiles dropdown options")
t.eq(st.c_low_contrast.currentData(), "outline", "default low-contrast handling is Thin outline")
low_pat = {"name": "LowDark", "squares": ["#181818"] * 9, "off": "hidden", "glow": None, "anim": "none", "period_ms": 2400}
im_out = draw_button(low_pat, "classic", "normal", "dark", low_contrast="outline").toImage()
im_shd = draw_button(low_pat, "classic", "normal", "dark", low_contrast="shade").toImage()
im_asi = draw_button(low_pat, "classic", "normal", "dark", low_contrast="as-is").toImage()
# center square at 50x40: logo=16, m=1, s=4, gap=1 -> x0=(50-16)//2=17, y0=(40-16)//2=12; center tile = (23..26, 18..21)
t.eq((im_out.pixelColor(23, 18).name(), im_out.pixelColor(24, 19).name()), ("#ffffff", "#181818"),
     "low-contrast outline: 1 px ink frame around low-contrast square")
t.ok(im_shd.pixelColor(24, 19).lightness() > QColor("#181818").lightness(),
     "low-contrast shade: shifts colour toward contrasting ink")
t.eq((im_asi.pixelColor(23, 18).name(), im_asi.pixelColor(24, 19).name()), ("#181818", "#181818"),
     "low-contrast as-is: draws exact colour untouched")

# rules
st.add_rule("gamealpha", pid)
st.add_rule("gamebeta", "builtin:preset-max-fps")
t.eq([r["program"]["value"] for r in st.data["rules"]], ["gamealpha", "gamebeta"], "two rules")
st.select_rule(1)
st.c_when.setCurrentIndex(lp.WHENS.index("front"))
t.eq(st.data["rules"][1]["when"], "front", "when: is in front")
t.ok("gamebeta is in front" in st.l_rules.item(1).text(), "rule text", st.l_rules.item(1).text())
st.x_enabled.setChecked(False)
t.ok(st.data["rules"][1]["enabled"] is False and st.l_rules.item(1).text().startswith("(off)"), "a rule switched off")
st.move_rule(-1)
t.eq([r["program"]["value"] for r in st.data["rules"]], ["gamebeta", "gamealpha"], "Up: priority order")
offered = [st.c_rpat.itemData(i) for i in range(st.c_rpat.count())]
t.ok("builtin:mic" not in offered and "builtin:camera" not in offered and pid in offered,
     "the privacy signals are not offered for rules")
st.select_pattern(pid)
st.delete_pattern()
t.ok(pid in st.data["patterns"] and "rule(s) use" in st.l_status.text(), "a pattern in use is not deleted")
# editing a pattern keeps the selected rule and its own pattern (was: the rule's pattern box and the
# list went back to their first row, and the next rule edit wrote the first pattern into the rule)
st.select_rule(1)
t.eq(st.data["rules"][1]["pattern"], pid, "rule 2 uses the own pattern")
t.ok(st.c_rpat.findData(pid) > 0, "the own pattern is not the box's first entry (the test means something)")
before_rules = [dict(r) for r in st.data["rules"]]
st.select_pattern(pid)
st.e_name.setText("Alpha game edited")
st.e_name.textEdited.emit("Alpha game edited")
t.eq(st.rule, 1, "pattern renamed: the selected rule is still rule 2")
t.eq(st.l_rules.currentRow(), 1, "pattern renamed: the rule list still shows rule 2 selected")
t.eq(st.c_rpat.currentData(), pid, "pattern renamed: the rule's pattern box still shows its own pattern")
t.ok("Alpha game edited" in st.l_rules.item(1).text(), "the rule text names the new pattern name", st.l_rules.item(1).text())
st.e_value.setText("gamealpha")
st.e_value.textEdited.emit("gamealpha")
t.eq(st.data["rules"][1]["pattern"], pid, "a rule edit after the rename keeps the rule's pattern")
t.eq(st.data["rules"][0], before_rules[0], "the other rule is untouched")
dup = st.duplicate()                     # a new pattern refills the pattern box too
t.eq((st.rule, st.l_rules.currentRow(), st.c_rpat.currentData()), (1, 1, pid),
     "a new pattern: rule 2 stays selected with its own pattern")
st.select_pattern(dup)
st.delete_pattern()
t.ok(dup not in st.data["patterns"], "the extra pattern is deleted again")
t.eq(st.c_rpat.currentData(), pid, "after deleting a pattern: the rule's pattern box still shows its own pattern")
st.select_pattern(pid)
st.e_name.setText("Alpha game")
st.e_name.textEdited.emit("Alpha game")
procs = lp.running_programs()
t.ok(isinstance(procs, list) and procs == sorted(procs, key=str.lower), "running programs (/proc): a sorted list")

# the top effects toggle and privacy option (taskbar settings, written on Save)
t.ok(st.x_effects.isChecked() and not st.x_priv.isEnabled(), "effects on; the privacy option greyed while on")
st.x_effects.setChecked(False)
t.ok(st.x_priv.isEnabled() and not st.x_priv.isChecked(), "effects off: privacy option enabled, unticked by default")
st.x_priv.setChecked(True)
st.c_low_contrast.setCurrentIndex(lp.LOW_CONTRASTS.index("shade"))
t.ok("Enable Start button effects" in st.x_effects.text() and "microphone and camera" in st.x_priv.text(), "the two ticks' words")
t.ok(st.changed() and "not saved" in st.l_status.text(), "changed and said so")
n0 = len(standins.calls(TOP))
t.ok(st.save(), "Save", st.l_status.text())
sets = [c[1:] for c in standins.calls(TOP)[n0:] if c[:2] == ["nfua-taskbar", "--set"]]
t.eq(sets, [["--set", "start.logo_effects=false"], ["--set", "start.logo_privacy=true"],
            ["--set", 'start.logo_low_contrast="shade"']],
     "Save writes all three taskbar settings (KEY=VALUE, JSON)")
f = lp.path()
t.ok(f.startswith(TOP) and f.endswith("/.config/nfua/taskbar/logo-patterns.json"), "file in the test's own home")
saved = json.load(open(f))
t.eq((saved["version"], "effects_off" in saved, list(saved["patterns"]), len(saved["rules"])),
     (1, False, [pid], 2), "logo-patterns.json: version 1, no off key in it, own patterns only, rules")
t.eq(saved["patterns"][pid]["squares"][:3], ["base", "#16c60c", "ink"], "squares saved (base, colour, ink)")
t.eq(saved["rules"][0]["enabled"], False, "enabled saved")
st2 = StartTab()
t.eq((st2.data, st2.x_effects.isChecked(), st2.x_priv.isChecked(), st2.c_low_contrast.currentData()),
     (saved, False, True, "shade"), "read back (file + settings)")
st2.stop_workers()
# unknown keys survive a rewrite
saved["future"] = 1
saved["patterns"][pid]["sparkle"] = True
saved["rules"][0]["note"] = "x"
json.dump(saved, open(f, "w"))
st4 = StartTab()
st4.data["rules"][0]["when"] = "running"
t.ok(st4.save(), "Save keeps going with unknown keys")
st4.stop_workers()
again = json.load(open(f))
t.eq((again.get("future"), again["patterns"][pid].get("sparkle"), again["rules"][0].get("note")), (1, True, "x"),
     "keys this side does not know are kept")
# checks of the contract
t.raises(ValueError, lambda: lp.check({"patterns": {"builtin:x": lp.BUILTINS["builtin:base"]}}),
         "builtin: ids are refused in the file")
t.raises(ValueError, lambda: lp.check({"rules": [{"program": {"by": "process", "value": "x"}, "pattern": "nope"}]}),
         "a rule to a missing pattern is refused")
t.raises(ValueError, lambda: lp.check({"patterns": {"a": dict(lp.BUILTINS["builtin:mic"], squares=["red"] * 9)}}),
         "a colour name is refused (#rrggbb / ink / accent / off / base)")
t.raises(ValueError, lambda: lp.check({"patterns": {"a": {"name": "A", "squares": ["base"] * 9,
                                                         "glow": {"colour": "accent", "strength": 50, "size": 30}}}}),
         "glow size under 40 % refused")
t.raises(ValueError, lambda: lp.check({"version": 2}), "version 2 refused")
t.eq(lp.check({"effects_off": True})["patterns"], {}, "the old draft key is dropped")
open(f, "w").write("{broken")
d, err = lp.load()
t.ok(d == lp.empty() and "cannot be read" in err, "a broken file: empty and said why")
json.dump(again, open(f, "w"))

# the taskbar's v1 commands (stand-in): built-ins, renderer, check, windows, a refused key
tb = standins.state(TOP, "nfua-taskbar")
tb.update(render=True, check=True, windows=[{"process": "gamealpha", "exe": "/g/gamealpha", "wm_class": "gamealpha", "title": "Alpha",
                                             "pid": 1, "front": True}],
          builtins=[{"id": "builtin:game", "name": "Game Mode (taskbar)", "squares": ["off"] * 9, "glow": None,
                     "anim": "none", "priority": 50, "builtin": True},
                    {"id": "builtin:preset-max-fps", "name": "Max FPS glow", "squares": ["base"] * 9,
                     "glow": {"colour": "accent", "strength": 60, "size": 70}, "anim": "none", "priority": 45,
                     "builtin": True},
                    {"id": pid, "name": "Alpha game", "squares": ["base"] * 9, "builtin": False}])
json.dump(tb, open(os.path.join(TOP, "nfua-taskbar.json"), "w"))
def wait_exact(tab, secs=3.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        qa.processEvents()
        if "pixel exact" in tab.l_render.text():
            return True
        time.sleep(0.02)
    return "pixel exact" in tab.l_render.text()


st3 = StartTab()
t0_prev = time.perf_counter()
st3.preview()
prev_ms = (time.perf_counter() - t0_prev) * 1000
t.ok(prev_ms < 50, "preview() renders immediately in-process without blocking on renderer.png (%.1f ms)" % prev_ms)
t.ok(wait_exact(st3), "debounced background worker completes taskbar pixel exact preview", st3.l_render.text())
t.eq((st3.builtins_from, list(st3.builtins), st3.pattern("builtin:game")["name"]),
     ("taskbar", ["builtin:game", "builtin:preset-max-fps"], "Game Mode (taskbar)"),
     "built-ins from --logo-patterns (the file's own ones skipped)")
t.eq(len(st3.data["rules"]), 2, "the file loads against the taskbar's built-ins")
t.ok("pixel exact" in st3.l_render.text(), "with --logo-render: drawn by the taskbar", st3.l_render.text())
pmd = st3.previews[("dark", "normal")].pixmap()
pml = st3.previews[("light", "normal")].pixmap()
t.eq((pmd.toImage().pixelColor(2, 2).name(), pml.toImage().pixelColor(2, 2).name(),
      round(pmd.width() / pmd.devicePixelRatio()), round(pmd.height() / pmd.devicePixelRatio())),
     ("#ff00ff", "#00ffff", 50, 40), "previews = the renderer's whole button (per look, classic Medium 50 x 40)")
renders = [c for c in standins.calls(TOP) if c[:2] == ["nfua-taskbar", "--logo-render"]
           and not c[2].endswith("probe.json")]
t.ok(any(c[:2] == ["nfua-taskbar", "--logo-render"] and c[2].endswith("probe.json") for c in standins.calls(TOP)),
     "the renderer is probed by drawing the plain built-in (no --help)")
t.ok(renders and all("--ignore-effects" in c for c in renders), "the editor shows the pattern even with effects off")
t.ok(renders and all("--button" in c for c in renders)
     and {c[c.index("--bar-size") + 1] for c in renders} == {"small", "normal", "large"},
     "the whole button asked for at three bar sizes")
# stale generation discard check
stale_gen = st3._render_gen - 1
st3._on_exact_rendered(stale_gen, {k: QImage(10, 10, QImage.Format.Format_ARGB32) for k in st3.previews})
t.eq(st3.previews[("dark", "normal")].pixmap().toImage().pixelColor(2, 2).name(), "#ff00ff",
     "stale background render generation is discarded")
tb["no_ignore"] = True
json.dump(tb, open(os.path.join(TOP, "nfua-taskbar.json"), "w"))
st5 = StartTab()
t.ok(wait_exact(st5), "no_ignore: debounced exact preview finishes", st5.l_render.text())
t.ok(st5.renderer.cmd and st5.renderer.extra == [] and "pixel exact" in st5.l_render.text(),
     "a taskbar without --ignore-effects: still its pictures")
st5.stop_workers()
tb["no_ignore"] = False
json.dump(tb, open(os.path.join(TOP, "nfua-taskbar.json"), "w"))
t.eq(st3.running_choices(), [("gamealpha  (Alpha)", "process", "gamealpha")], "program picker: the taskbar's open windows")
tb["check_refuses"] = "rule 1: bad"
json.dump(tb, open(os.path.join(TOP, "nfua-taskbar.json"), "w"))
st3.data["rules"][0]["when"] = "front"
t.ok(not st3.save() and "the taskbar refuses it: rule 1: bad" in st3.l_status.text(), "--logo-check refusal: not saved")
t.eq(json.load(open(f)), again, "the file is unchanged after a refusal")
tb.update(check_refuses=None, refuse_keys=["start.logo_privacy"])
json.dump(tb, open(os.path.join(TOP, "nfua-taskbar.json"), "w"))
st3.x_priv.setChecked(False)
t.ok(not st3.save() and "start.logo_privacy not set" in st3.l_status.text(),
     "a key the taskbar does not know yet: said so")
st3.stop_workers()
tb.update(render=False, builtins=None, check=False, windows=None, refuse_keys=[])
json.dump(tb, open(os.path.join(TOP, "nfua-taskbar.json"), "w"))

# ---- look sheets -----------------------------------------------------------------------------
for theme_name in ("dark", "light"):
    os.environ["NFUA_SHELL_THEME"] = theme_name
    c = theme.named(theme_name)
    qa.setPalette(qmode.palette("apps", theme_name))
    qa.setStyleSheet(theme.style_sheet(font=fonts.family("ui"), light=theme_name == "light", indicators=True)
                     + appmod.QSS % c)
    for tab in ("wheel", "start"):
        cf.show_tab(tab)
        if tab == "wheel":
            ed.select(0)
        else:
            st.select_pattern(pid)
        qa.processEvents()
        cf.grab().save(os.path.join(SHOTS, "configurator-%s-%s.png" % (tab, theme_name)))
t.ok(all(os.path.getsize(os.path.join(SHOTS, "configurator-%s-%s.png" % (a, b))) > 5000
         for a in ("wheel", "start") for b in ("dark", "light")), "look sheets: both tabs, both looks")
# ---- Wave B2 G11: X4 "off" squares in Light, X5 1366 x 768, escaped preset names ---------------
print("--", "wave b2")
import re  # noqa: E402
from PyQt6.QtWidgets import QScrollArea  # noqa: E402
cf.show_tab("start")
st.select_pattern(pid)
st.c_off.setCurrentIndex(lp.OFFS.index("hidden"))
st.set_square(8, "off")


def cell_fg(i):
    m = re.search(r"color: (#[0-9a-fA-F]{6})", st.cells[i].styleSheet())
    return m.group(1).lower() if m else None


for theme_name in ("light", "dark", "light"):     # what the app's restyle does on a live switch
    qa.setPalette(qmode.palette("apps", theme_name))
    qa.setStyleSheet(theme.style_sheet(font=fonts.family("ui"), light=theme_name == "light", indicators=True)
                     + appmod.QSS % theme.named(theme_name))
    qa.processEvents()
    want = theme.table_for(theme_name)["text"].lower()
    t.eq(cell_fg(8), want, "X4: a not-drawn \"off\" square's label in the %s text colour after a live switch "
         "(white was invisible on the light window)" % theme_name)
t.ok(cell_fg(4) == "#000000", "X4: a filled square keeps the text that contrasts with its own fill", cell_fg(4))
t.ok(all(isinstance(cf.tabs.widget(i), QScrollArea) for i in range(cf.tabs.count())),
     "X5: both tabs scroll inside the window")
m = cf.minimumSizeHint()
t.ok(m.width() <= 1366 and m.height() <= 768 - 48, "X5: the window's smallest size fits a 1366 x 768 work area "
     "(the pages alone need about 1180 x 925)", (m.width(), m.height()))
cf.show_tab("wheel")
ed.select(0)
old_name = ed.items[0]["name"]
ed.e_name.setText("Fast <b> & co")
ed.e_name.textEdited.emit("Fast <b> & co")
qa.processEvents()
rows = [r.text() for r in ed.glow_rows if r.isVisible()]
t.ok(any("Fast &lt;b&gt; &amp; co" in r for r in rows), "a preset name with < and & is shown as text in its glow row",
     rows)
ed.e_name.setText(old_name)
ed.e_name.textEdited.emit(old_name)
cf.close()
testing.qt_exit(t)
