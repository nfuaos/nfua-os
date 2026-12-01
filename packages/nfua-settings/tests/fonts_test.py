#!/usr/bin/env python3
"""Personalization > Fonts (fontspage.py) against a stand-in nfua-fonts on a private screen: the switch
runs the command only on a click, the layers follow, the report (restart list) is shown, Undo, a
refusal, a missing command, layers that do not agree. Never the real font layers."""
import os
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
fixtures.seed_fonts(W)
fixtures.seed_control(W)                         # the Control Panel's stand-ins (Fonts item)
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import cpitems  # noqa: E402
import fontspage  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
            return [c for c in f.read().splitlines() if c.startswith("nfua-fonts")]
    except OSError:
        return []


def pump(ms=100):
    QTest.qWait(ms)


check("the tool found is the sandbox stand-in", fontspage.tool() == W + "/bin/nfua-fonts", str(fontspage.tool()))
qapp = appmod.make_app()
qapp.setCursorFlashTime(0)
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
pump(300)
check("--page fonts opens it, also by 'cleartype'", win.open_page("cleartype") and win.current.id == "fonts")
pump(300)
fw = win.widget_for("font-smoothing").control
check("opening the page only reads (--status), changes nothing", calls() == ["nfua-fonts --status"], str(calls()))
check("off today: the switch is off, every layer says hard pixels", not fw.switch.isChecked() and fw.state.text() == "Off" and
      all(fw.rows[k].text().startswith("Hard pixels") for k in fw.rows) and fw.agree.text() == "Every layer agrees.",
      str({k: v.text() for k, v in fw.rows.items()}))
check("the layers show their values", "hintstyle hintslight" in fw.rows["fontconfig"].text() and
      "HintStyle hintfull" in fw.rows["xsettings"].text(), fw.rows["xsettings"].text())
win.grab().save(os.path.join(SHOTS, "fonts-dark.png"))
n = len(calls())
fw.switch.click()
pump(200)
check("a click switches through nfua-fonts --smoothing on", calls()[n:n + 1] == ["nfua-fonts --smoothing on"], str(calls()[n:]))
check("the page shows the new state of every layer", fw.switch.isChecked() and fw.state.text() == "On" and
      all(fw.rows[k].text().startswith("Smooth") for k in fw.rows), str({k: v.text() for k, v in fw.rows.items()}))
check("the command's report is shown, with the programs that change only after a restart",
      "after a restart: Notepad" in fw.message.text() and fw.message.objectName() == "ok", fw.message.text())
n = len(calls())
fw.undo.click()
pump(200)
check("Undo runs nfua-fonts --undo, back to off", calls()[n:n + 1] == ["nfua-fonts --undo"] and not fw.switch.isChecked(),
      str(calls()[n:]))
open(W + "/fonts.fail", "w").close()
fw.switch.click()
pump(200)
check("a refusal is said, the switch shows what is really set", "failed (exit 3)" in fw.message.text() and
      fw.message.objectName() == "err" and not fw.switch.isChecked(), fw.message.text())
os.remove(W + "/fonts.fail")
fixtures.seed_fonts(W, mixed=True)
fw.fill()
check("layers that do not agree are marked, with what to do", "does not agree" in fw.rows["xresources"].text() and
      "do not agree" in fw.agree.text(), fw.agree.text())
fixtures.seed_fonts(W)
os.rename(W + "/bin/nfua-fonts", W + "/bin/nfua-fonts.off")
fw.fill()
check("nfua-fonts missing: the switch is greyed with the reason", not fw.switch.isEnabled() and
      "not installed" in fw.message.text(), fw.message.text())
os.rename(W + "/bin/nfua-fonts.off", W + "/bin/nfua-fonts")
fw.fill()
fw._say("", True)
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.open_page("fonts")
pump(300)
win.grab().save(os.path.join(SHOTS, "fonts-light.png"))
check("light: the page follows the mode", look.MODE[0] == "light")
# ---- the developer detail is collapsed; the sentence about own renderers is generic
fw = win.widget_for("font-smoothing").control
check("Details (where it is set, stored) collapsed at first", not fw.details.isVisible() and fw.details_button.isVisible())
fw.details_button.click()
pump(100)
check("... and opens", fw.details.isVisible() and fw.rows["fontconfig"].isVisible())
from PyQt6.QtWidgets import QLabel as _QL  # noqa: E402
_texts = " ".join(l.text() for l in fw.findChildren(_QL))
check("no program names in the note about own renderers", "Some programs draw text with their own renderer" in _texts
      and "Chrome" not in _texts and "Claude" not in _texts)
# ---- Choose your fonts (nfua_common.fonts roles; locked with one line on an older library)
import fontroles  # noqa: E402
rw = win.widget_for("font-roles").control
if not fontroles.supported():
    check("library without font roles: one plain line, no dead pickers", rw.note.isVisible()
          and rw.note.text() == fontroles.WAITING and not rw.rows["ui"][0].isVisible() and not rw.reset.isVisible())
    print("note: nfua_common has no fonts.set_role here: the font-role checks ran in their locked form")
else:
    for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
        os.environ.pop(k)
    from nfua_common import fonts as _f  # noqa: E402
    fam_box, size_box, prev = rw.rows["mono"]
    want = next(fam_box.itemData(i) for i in range(1, fam_box.count()) if "Mono" in (fam_box.itemData(i) or ""))
    fam_box.setCurrentIndex(fam_box.findData(want))
    size_box.setCurrentIndex(size_box.findData(12))
    fam_box.activated.emit(fam_box.currentIndex())
    pump(100)
    check("Monospace = %s 12 pt: written through the library's roles file" % want,
          _f.choices()["mono"][0] == want and _f.size("mono") == 12, str(_f.choices()))
    check("... the preview line is drawn in it", prev.font().family() == want, prev.font().family())
    # G8: the window's sheet (`* { font-family; font-size }`) must not win over the preview: a rebuilt page (first
    # show = polish after fill) still draws the role's own family and size
    win.open_page("cleartype")
    pump(100)
    win.open_page("fonts")
    pump(300)
    rw = win.widget_for("font-roles").control
    fam_box, size_box, prev = rw.rows["mono"]
    from PyQt6.QtGui import QFontInfo  # noqa: E402
    fi = QFontInfo(prev.font())
    check("... after the page is built again the preview still shows %s at 12 pt (not the window's font)" % want,
          prev.font().family() == want and abs(prev.font().pointSizeF() - 12) < 0.01, "%s %s / real %s" % (
              prev.font().family(), prev.font().pointSizeF(), fi.family()))
    ui_box, ui_size, _ui_prev = rw.rows["ui"]
    check("(default) family: no size to pick (the library keeps a size only with a family), said in its tooltip",
          ui_box.currentData() is None and not ui_size.isEnabled() and "Choose a font first" in ui_size.toolTip())
    before = dict(_f.choices())
    ui_size.setCurrentIndex(ui_size.findData(14))
    rw.pick("ui")
    pump(50)
    check("... a size with (default) is not dropped without a word: said, nothing written",
          _f.choices() == before and "Choose a font first" in rw.msg.text() and ui_size.currentData() is None,
          rw.msg.text())
    check("a chosen family: its size can be picked", size_box.isEnabled())
    os.environ["CLAUDECODE"] = "1"
    rw.rows["ui"][0].setCurrentIndex(2)
    rw.rows["ui"][0].activated.emit(2)
    pump(100)
    check("an automation session's change is refused, nothing written", _f.choices()["ui"][1] != "file" and "automation session" in rw.msg.text())
    os.environ.pop("CLAUDECODE")
    rw.fill()                                            # this process is the desktop one again
    rw.reset.click()
    pump(100)
    check("Reset to default: no role chosen any more", all(_f.choices()[r][1] != "file" for r in ("ui", "mono", "serif")))
# G8: font smoothing refuses an automation session (the state is still shown)
win.open_page("fonts")
pump(200)
fw = win.widget_for("font-smoothing").control
os.environ["CLAUDECODE"] = "1"
try:
    n = len(calls())
    fw.fill()
    check("from an automation session: the switch and Undo greyed with the reason, the state shown",
          not fw.switch.isEnabled() and not fw.undo.isEnabled() and "automation session" in fw.message.text()
          and fw.state.text() in ("On", "Off"), fw.message.text())
    fw.flip(True)
    fw.undo_last()
    check("... a switch or Undo asked anyway runs nothing (only --status)", all(c == "nfua-fonts --status" for c in calls()[n:])
          and "automation session" in fw.message.text(), str(calls()[n:]))
finally:
    os.environ.pop("CLAUDECODE", None)
fw.fill()
check("back on the desktop: the switch works again", fw.switch.isEnabled())
gm = win.widget_for("fonts.get-more")
check("Get more fonts: App Installer's classic web fonts (greyed while it is missing)", gm is not None)
fonts_item = next(i for i in cpitems.shown_items() if i[0] == "fonts")
check("Control Panel > Fonts has 'Adjust text smoothing', opening this page",
      any(t == "Adjust text smoothing" and c[-2:] == ["--page", "fonts"] for t, c in fonts_item[5]), str(fonts_item[5]))
look.stop(qapp)
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("fonts: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
