#!/usr/bin/env python3
"""Personalisation > Taskbar, the reworked page (2026-11-20, notes/briefs/taskbar-settings-page-rework.md), against a
stand-in taskbar (tests/fakehook.py as $W/bin/nfua-taskbar): first from the old `--keys` Markdown table (Settings'
own labels, the old values win10 / win11), then from the newer `--keys --json` (classic / modern). In the mode the
harness line pins (dark / light, tests/all.sh) at 200 %; saves the look sheets shots/taskbar-sheet-<mode>*.png.
Sandbox HOME; the real taskbar is never asked."""
import json
import os
import re
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit  # noqa: E402
import app as appmod  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import pages.personalisation as pp  # noqa: E402
import store  # noqa: E402
import taskbarspec  # noqa: E402

fails, checks = 0, 0
RX = re.compile(r"\bWindows\b|\bWin ?(7|10|11)\b|\bwin(7|10|11)|win7|Microsoft")
import wire  # noqa: E402,F401  (the library)
from nfua_common import brand, testing  # noqa: E402
RULES = brand.load(machine=False, local=False)      # the brand check's own banned words (proprietary font names too)


class BANNED:                                       # noqa: N801  (used like the regex it replaces)
    @staticmethod
    def search(text):
        return RX.search(text) or next(iter(brand.terms_in(text, RULES)), None)

RAW = re.compile(r"Stored in|Applied by|Default |Values:|Saved\.")


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def hook():
    return json.load(open(W + "/hooks/nfua-taskbar.json"))


def save_hook(st):
    with open(W + "/hooks/nfua-taskbar.json", "w") as f:
        json.dump(st, f, indent=1)


def H():
    return hook()["settings"]


def calls():
    return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()


def pump(ms=150):
    QTest.qWait(ms)


qapp = appmod.make_app()
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
mode = look.MODE[0]
print("mode %s, scale %.2f" % (mode, win.devicePixelRatioF()))


def visible_texts():
    """Every text a user sees on the page now (labels, buttons, dropdown entries, line edits)."""
    body = win.page_scroll.widget()
    out = []
    for w in body.findChildren(QLabel) + body.findChildren(QAbstractButton):
        if w.isVisibleTo(win) and w.text():
            out.append(w.text())
    for c in body.findChildren(QComboBox):
        if c.isVisibleTo(win):
            out += [c.itemText(i) for i in range(c.count())]
    for e in body.findChildren(QLineEdit):
        if e.isVisibleTo(win):
            out += [e.text(), e.placeholderText()]
    return [t for t in out if t]


def shown(key):
    w = win.widget_for(key)
    return w is not None and w.isVisibleTo(win)


def headers():
    return [w.item.label for w in win.item_widgets if w.item.kind == "header" and w.isVisibleTo(win)]


def combo_texts(key):
    c = win.widget_for(key).control
    return [c.itemText(i) for i in range(c.count())]


def pick(key, text):
    c = win.widget_for(key).control
    i = c.findText(text)
    c.setCurrentIndex(i)
    c.activated.emit(i)
    pump()


def open_taskbar(item_key=None):
    taskbarspec._cache.clear()
    pp.TASKBAR._at = 0.0                     # the stand-in's file was edited here: no 1 s status cache
    win.set_expanded(pp.TB_ADVANCED, False)
    win.open_page("taskbar", item_key)
    pump(250)


def common(src):
    texts = visible_texts()
    check("%s: no banned word on the page" % src, not [t for t in texts if BANNED.search(t)],
          str([t for t in texts if BANNED.search(t)][:5]))
    check("%s: no storage / default / Saved line on the page" % src, not [t for t in texts if RAW.search(t)],
          str([t for t in texts if RAW.search(t)][:5]))
    sw = win.widget_for("style")
    check("%s: Taskbar style is a dropdown Classic / Modern" % src, sw is not None and sw.item.kind == "choice"
          and combo_texts("style") == ["Classic", "Modern"], str(sw and combo_texts("style")))
    check("%s: the label's tooltip keeps the detail" % src, "Stored in" in (sw.label_widget.toolTip() or ""),
          sw.label_widget.toolTip())
    check("%s: location stays hidden (TB_LOCATION_READY off)" % src, win.widget_for("edge") is None)
    check("%s: small_buttons not on the page" % src, win.widget_for("small_buttons") is None)


# ================================================================ 1. the old table (live taskbar today)
open_taskbar()
spec, source = taskbarspec.load()
check("table: source is the old table", source == "table", source)
common("table")
check("table: Classic shown for classic", win.widget_for("style").control.currentText() == "Classic")
check("table: alignment hidden for Classic", win.widget_for("alignment") is not None and not shown("alignment"))
hd = headers()
want = ["Taskbar", "Taskbar items", "System icons", "Notification area", "Start button", "App buttons",
        "Clock and calendar", "Volume", "Input indicator", "AutoPlay and drives"]
check("table: sections in order", [h for h in hd if h in want] == [h for h in want if h in hd] and hd[0] == "Taskbar"
      and "Advanced" not in hd, str(hd))
check("table: no 'More options' dump", not [h for h in hd if h.startswith("More options")], str(hd))
main = [w.item.key for w in win.item_widgets if w.item.kind in ("toggle", "choice") and not getattr(w.item, "under", None)]
check("table: the Taskbar section in the brief's order", main[:6] == ["style", "alignment", "size", "locked", "autohide",
                                                                    "tasks.combine"], str(main[:8]))
check("table: alignment labels Left / Centered", combo_texts("alignment") == ["Left", "Centered"],
      str(combo_texts("alignment")))
n = len(calls())
pick("style", "Modern")
check("table: Modern written with the taskbar's style value", H()["style"] == "modern"
      and "nfua-taskbar --set style modern" in calls()[n:], str(calls()[n:]))
check("table: alignment shows at once for Modern", shown("alignment"))
check("table: no Saved. after a change", not win.widget_for("style").msg.isVisible())
pick("alignment", "Left")
check("table: Left written", H()["alignment"] == "left")
pick("style", "Classic")
check("table: alignment hides again for Classic", not shown("alignment") and H()["style"] == "classic")

# the Advanced expander: closed, every advanced key hidden; open, all shown
adv = [e["key"] for e in spec if e.get("advanced") and not e.get("hidden") and e["key"] not in pp.TB_LOCATION_KEYS]
under = [w.item.key for w in win.item_widgets if getattr(w.item, "under", None) == pp.TB_ADVANCED
         and w.item.kind not in ("header", "note", "value")]
check("table: the Advanced expander holds every advanced key", sorted(under) == sorted(adv),
      str(sorted(set(adv) ^ set(under))))
check("table: closed: none of them shown", not [k for k in adv if shown(k)])
exp = [w for w in win.item_widgets if w.item.kind == "expander"]
check("table: one expander, at the bottom", len(exp) == 1 and exp[0].item.label == "Advanced"
      and win.item_widgets.index(exp[0]) > max(win.item_widgets.index(win.widget_for(k)) for k in
                                                 ("style", "tasks.combine", "tray.show_all")))
exp[0].control.click()
pump()
check("table: open: all advanced rows shown (but dependent ones)", all(shown(k) for k in adv
                                                                        if not getattr(win.widget_for(k).item, "shown_if", None)),
      str([k for k in adv if not shown(k)][:5]))
if mode == "dark":
    win.page_scroll.widget().grab().save(os.path.join(ROOT, "shots", "taskbar-sheet-%s-table.png" % mode))

# Automatic: start.width "auto" -> box ticked, spin box disabled; untick writes the number
sw_ = win.widget_for("start.width")
check("table: start.width has Automatic ticked, spin box off", sw_.auto_box is not None and sw_.auto_box.isChecked()
      and not sw_.control.isEnabled())
sw_.auto_box.setChecked(False)
pump()
check("table: untick writes a number", isinstance(H()["start.width"], int), str(H()["start.width"]))
sw_.auto_box.setChecked(True)
pump()
check("table: tick writes auto again", H()["start.width"] == "auto")

# a colour that may be empty (null = the look's own)
cw = win.widget_for("colors.background")
check("table: colour box empty, placeholder Automatic", cw.control.text() == "" and cw.control.placeholderText() == "Automatic")
cw.control.setText("#123456")
cw.control.editingFinished.emit()
pump()
check("table: colour written", H()["colors.background"] == "#123456" and not cw.msg.isVisible(), cw.msg.text())
cw.control.setText("")
cw.control.editingFinished.emit()
pump()
check("table: cleared colour writes null", H()["colors.background"] is None and not cw.msg.isVisible(), cw.msg.text())

# dependent: glow strength only for Glow, as a slider with %
check("table: glow strength hidden for No effect", not shown("start.glow_strength"))
pick("start.hover_effect", "Glow")
check("table: glow strength and colour show for Glow", shown("start.glow_strength") and shown("start.glow_colour")
      and win.widget_for("start.glow_strength").item.slider)
gc = win.widget_for("start.glow_colour")
gc.control.setText("bad!")
gc.control.editingFinished.emit()
pump()
check("table: an error is still shown", gc.msg.isVisible() and gc.msg.objectName() == "err", gc.msg.text())
pick("start.hover_effect", "No effect")
check("table: hidden again", not shown("start.glow_strength"))

# window list -> previews
hv = win.widget_for("tasks.hover_list")
hv.control.click()
pump()
check("table: previews hide when the window list is off", H()["tasks.hover_list"] is False and not shown("tasks.previews"))
hv.control.click()
pump()
check("table: and show again", shown("tasks.previews"))

# notification area switches hide while Always show all is on
sa = win.widget_for("tray.show_all")
check("table: icon switches shown while show-all is off", shown("tray.icon.a"))
sa.control.click()
pump()
check("table: icon switches hidden while show-all is on", not shown("tray.icon.a"))
sa.control.click()
pump()

# a search jump to an advanced key opens Advanced
open_taskbar("tasks.icon_size")
check("table: a jump into Advanced opens it", shown("tasks.icon_size") and win.expanded(pp.TB_ADVANCED))
check("table: logo colours dropdown has the preset pictures", not win.widget_for("start.logo_colours").control.itemIcon(0).isNull())

# ================================================================ 2. the newer --keys --json
st = hook()
st["keys_json"] = fixtures.TASKBAR_KEYS_JSON
st["settings"]["style"] = "classic"
save_hook(st)
open_taskbar()
spec, source = taskbarspec.load()
check("json: source is --keys --json", source == "json", source)
common("json")
check("json: alignment hidden for classic", not shown("alignment"))
pick("style", "Modern")
check("json: modern written, alignment shown", H()["style"] == "modern" and shown("alignment"))
check("json: help line under the label", "Modern centres the apps" in " ".join(visible_texts()))
check("json: previews depend on the window list", shown("tasks.previews"))
adv = sorted(e["key"] for e in fixtures.TASKBAR_KEYS_JSON if e.get("advanced") and not e.get("hidden"))
under = sorted(w.item.key for w in win.item_widgets if getattr(w.item, "under", None) == pp.TB_ADVANCED
               and w.item.kind not in ("header", "note", "value"))
check("json: Advanced = the advanced keys", under == adv, "%s vs %s" % (under, adv))
check("json: height has Automatic", win.widget_for("height").auto_box is not None)
keys_now = [w.item.key for w in win.item_widgets]
check("Start button: effects first, then privacy, then the Customize link", "start.logo_effects" in keys_now
      and keys_now.index("start.logo_effects") < keys_now.index("start.logo_privacy") < keys_now.index("taskbar.start-configure"),
      str([k for k in keys_now if k.startswith(("start.", "taskbar.start"))]))
check("privacy shows only while the effects are off", not shown("start.logo_privacy"))
win.widget_for("start.logo_effects").control.click()
pump()
check("... effects off: privacy shows at once", H()["start.logo_effects"] is False and shown("start.logo_privacy"))
win.widget_for("start.logo_effects").control.click()
pump()
win.set_expanded(pp.TB_ADVANCED, True)
pump()
win.page_scroll.widget().grab().save(os.path.join(ROOT, "shots", "taskbar-sheet-%s.png" % mode))
pick("style", "Classic")

# style modern shows Modern and alignment
st = hook()
st["settings"]["style"] = "modern"
save_hook(st)
open_taskbar()
check("json: modern shows as Modern, alignment shown", win.widget_for("style").control.currentText() == "Modern"
      and shown("alignment"))
win.close()
print("taskbarpage: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
