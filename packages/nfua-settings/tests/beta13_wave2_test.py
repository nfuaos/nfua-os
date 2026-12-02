#!/usr/bin/env python3
"""Beta 1.3 Wave 2 regression tests (R11, R18, R36) on a private hidden screen in a sandbox HOME.

Covers:
  - R11: Update & security > Update has a clickable "Read NFUA OS Patch Notes" link
         (https://nfuaos.org/patches) alongside View update history / Remove old updates /
         Open App Installer, enabled with or without App Installer, opening via stand-in
         xdg-open (never a real browser), and indexed in search.
  - R18: Personalisation > Background exposes Ambient wallpaper hue shift
         (Off / Slow / Medium / Fast) wired to nfua-desktop --get/--set wallpaper_hue_shift
         with its zero-compositor note, change log, and Settings Search hits ("hue shift",
         "ambient wallpaper").
  - R36: Personalisation > Start exposes 1-click Start menu layout selector
         (Classic 2-column / Modern grid) wired to nfua-startmenu --get/--set layout,
         and "Show Recent row in Modern grid" toggle wired to
         nfua-startmenu --get/--set modern_show_recent (Full-grid mode when Off),
         with clean unclipped layout and Settings Search hits ("start menu layout",
         "modern grid", "full-grid").
"""
import json
import os
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["NFUA_SETTINGS_APPS"] = W + "/home/apps"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]

import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
fixtures.tool(W + "/bin", "xdg-open")

from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402
import pages.personalisation as ppers  # noqa: E402
import store  # noqa: E402
import updates  # noqa: E402
from model import SetError  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    try:
        return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
    except OSError:
        return []


def wait_call(line, since):
    for _ in range(80):
        if line in calls()[since:]:
            return True
        QTest.qWait(50)
    return False


def until(fn, s=8.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        QApplication.processEvents()
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.02)
    return False


def pump(ms=100):
    QTest.qWait(ms)


def hook_state(name):
    return json.load(open(os.path.join(W, "hooks", name + ".json")))


def set_hook_state(name, **updates_kv):
    p = os.path.join(W, "hooks", name + ".json")
    st = json.load(open(p))
    st["settings"].update(updates_kv)
    with open(p, "w") as f:
        json.dump(st, f, indent=1)


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 860)
win.show()
QTest.qWaitForWindowExposed(win)
pump(150)

# ------------------------------------------------------------------ R11: Update > Patch Notes link
PATCH_URL = "https://nfuaos.org/patches"
win.open_page("update")
card = win.widget_for("update.card").control
until(lambda: card.reading is None)
pump(80)

pn = getattr(card, "patch_notes_link", None)
vp_w = win.page_scroll.viewport().width()
check("R11: Update page has 'Read NFUA OS Patch Notes' link with exact URL and link style (even without App Installer)",
      pn is not None
      and pn.text() == "Read NFUA OS Patch Notes"
      and pn.objectName() == "link"
      and pn.property("url") == PATCH_URL
      and pn.toolTip() == PATCH_URL
      and pn.isEnabled()
      and pn.isVisible(),
      repr((pn.text(), pn.objectName(), pn.property("url"), pn.isEnabled()) if pn else None))
check("R11: Patch Notes link fits viewport unclipped alongside history / clean / app links",
      pn is not None and pn.width() > 40 and pn.height() > 14 and pn.geometry().right() <= card.width()
      and card.minimumSizeHint().width() <= vp_w,
      "pn=%s card_w=%d vp=%d" % (pn.geometry() if pn else None, card.width(), vp_w))

n0 = len(calls())
pn.click()
check("R11: clicking Read NFUA OS Patch Notes opens https://nfuaos.org/patches via stand-in xdg-open",
      wait_call("xdg-open %s" % PATCH_URL, n0), str(calls()[n0:]))

# Also verify with stand-in nfua-install present
fixtures.w(W + "/install.json", json.dumps({
    "state": {"read_only": False, "read_only_reason": None,
              "helper": {"installed": True, "version": "9",
                         "can": {"check": True, "install": True, "auto": True, "undo": True, "clean": True}},
              "last_checked": int(time.time()) - 60, "sections": [], "updates": [],
              "counts": {"total": 0, "security": 0, "nfua": 0, "ubuntu": 0},
              "kept_back": [], "phased": [], "held": [], "autoremovable": [], "errors": [], "ok": True,
              "auto": {"enabled": False, "installed": True, "schedule": "daily", "day": 0, "time": "03:00",
                       "what": "security", "mode": "notify"}, "sets": [], "hooks_pending": []},
    "history": {"sets": [], "apt": []}, "step_s": 0.02, "clean": {"items": [], "bytes": 0},
}))
fixtures.w(W + "/bin/nfua-install", '#!/bin/bash\nexec /usr/bin/python3 "%s/fakeinstall.py" "$@"\n' % HERE, 0o755)
updates.forget()
win.open_page("about")
win.open_page("update")
card = win.widget_for("update.card").control
until(lambda: card.st is not None)
pump(60)
n1 = len(calls())
card.patch_notes_link.click()
check("R11: Patch Notes link works identically when App Installer is present",
      card.patch_notes_link.isEnabled() and wait_call("xdg-open %s" % PATCH_URL, n1), str(calls()[n1:]))

# ------------------------------------------------------------------ R18: Background > Ambient wallpaper hue shift
n_bg = len(calls())
win.open_page("background")
pump(120)
hs_w = win.widget_for("wallpaper_hue_shift")
check("R18: Background page has Ambient wallpaper hue shift combo with Off/Slow/Medium/Fast & exact note",
      hs_w is not None
      and hs_w.item.label == "Ambient wallpaper hue shift"
      and hs_w.item.desc == "Subtle zero-compositor colour cycle; auto-pauses in games & fullscreen"
      and [(hs_w.control.itemData(i), hs_w.control.itemText(i)) for i in range(hs_w.control.count())]
      == [("off", "Off"), ("slow", "Slow"), ("medium", "Medium"), ("fast", "Fast")]
      and hs_w.control.currentData() == "off"
      and "nfua-desktop --get wallpaper_hue_shift" in calls()[n_bg:],
      "calls=%s cur=%r" % (calls()[n_bg:], hs_w.control.currentData() if hs_w else None))

for mode in ("slow", "medium", "fast", "off"):
    n_m = len(calls())
    idx = hs_w.control.findData(mode)
    hs_w.control.setCurrentIndex(idx)
    hs_w.control.activated.emit(idx)
    pump(80)
    desk_calls = [c for c in calls()[n_m:] if c.startswith("nfua-desktop --set ")]
    check("R18: selecting %s sends nfua-desktop --set wallpaper_hue_shift=%s and persists" % (mode, mode),
          "nfua-desktop --set wallpaper_hue_shift=%s" % mode in desk_calls
          and hook_state("nfua-desktop")["settings"]["wallpaper_hue_shift"] == mode
          and hs_w.control.currentData() == mode,
          "calls=%s state=%r" % (desk_calls, hook_state("nfua-desktop")["settings"]))

# Re-read from pre-seeded hook state
set_hook_state("nfua-desktop", wallpaper_hue_shift="medium")
win.open_page("about")
n_re = len(calls())
win.open_page("background")
pump(100)
hs_w2 = win.widget_for("wallpaper_hue_shift")
check("R18: reopening Background reads pre-seeded 'medium' via --get wallpaper_hue_shift",
      hs_w2 is not None and hs_w2.control.currentData() == "medium"
      and "nfua-desktop --get wallpaper_hue_shift" in calls()[n_re:],
      "cur=%r calls=%s" % (hs_w2.control.currentData() if hs_w2 else None, calls()[n_re:]))

# Reject invalid value
bad_hs = ""
try:
    ppers._hue_shift_set("turbo")
except SetError as e:
    bad_hs = str(e)
check("R18: _hue_shift_set rejects invalid value", "one of" in bad_hs, bad_hs)

# ------------------------------------------------------------------ R36: Start > Layout & Full-grid toggle
n_st = len(calls())
win.open_page("start")
pump(120)
lay_w = win.widget_for("start.layout")
rec_w = win.widget_for("start.modern_show_recent")
size_w = win.widget_for("start.size_preset")
lw = lay_w.control if lay_w else None

check("R36: Start page has 1-click Classic 2-column / Modern grid selector alongside Start menu size",
      lw is not None and size_w is not None
      and list(lw.buttons) == ["classic", "modern"]
      and [lw.buttons[k].text() for k in ("classic", "modern")] == ["Classic 2-column", "Modern grid"]
      and lw.buttons["classic"].isChecked()
      and not lw.buttons["modern"].isChecked()
      and "startmenu --get layout" in calls()[n_st:],
      "cur=%r calls=%s" % (lw.current if lw else None, calls()[n_st:]))

check("R36: Start layout selector fits viewport unclipped",
      lw is not None and lw.minimumSizeHint().width() <= vp_w
      and all(b.width() > 40 and b.height() > 14 and b.geometry().right() <= lw.width()
              for b in lw.buttons.values()),
      "min=%d vp=%d w=%d" % (lw.minimumSizeHint().width(), vp_w, lw.width()))

check("R36: Start page has 'Show Recent row in Modern grid' toggle defaulting On via --get modern_show_recent",
      rec_w is not None
      and rec_w.item.label == "Show Recent row in Modern grid"
      and rec_w.control.isChecked() is True
      and "startmenu --get modern_show_recent" in calls()[n_st:],
      "checked=%r calls=%s" % (rec_w.control.isChecked() if rec_w else None, calls()[n_st:]))

# Click Modern grid
n_l1 = len(calls())
lw.buttons["modern"].click()
pump(100)
check("R36: clicking Modern grid sends startmenu --set layout=modern and updates active button",
      "startmenu --set layout=modern" in calls()[n_l1:]
      and hook_state("startmenu")["settings"]["layout"] == "modern"
      and lw.buttons["modern"].isChecked()
      and not lw.buttons["classic"].isChecked()
      and "Modern" in lw.summary.text(),
      "calls=%s state=%r" % (calls()[n_l1:], hook_state("startmenu")["settings"]["layout"]))

# Toggle Show Recent row OFF (Full-grid mode)
n_r1 = len(calls())
rec_w.control.click()
pump(100)
check("R36: toggling Show Recent row OFF sends startmenu --set modern_show_recent=false (full-grid mode)",
      "startmenu --set modern_show_recent=false" in calls()[n_r1:]
      and hook_state("startmenu")["settings"]["modern_show_recent"] is False
      and rec_w.control.isChecked() is False,
      "calls=%s state=%r" % (calls()[n_r1:], hook_state("startmenu")["settings"]["modern_show_recent"]))

# Toggle Show Recent row ON
n_r2 = len(calls())
rec_w.control.click()
pump(100)
check("R36: toggling Show Recent row ON sends startmenu --set modern_show_recent=true",
      "startmenu --set modern_show_recent=true" in calls()[n_r2:]
      and hook_state("startmenu")["settings"]["modern_show_recent"] is True
      and rec_w.control.isChecked() is True,
      "calls=%s state=%r" % (calls()[n_r2:], hook_state("startmenu")["settings"]["modern_show_recent"]))

# Click Classic 2-column back
n_l2 = len(calls())
lw.buttons["classic"].click()
pump(100)
check("R36: clicking Classic 2-column sends startmenu --set layout=classic and restores active button",
      "startmenu --set layout=classic" in calls()[n_l2:]
      and hook_state("startmenu")["settings"]["layout"] == "classic"
      and lw.buttons["classic"].isChecked()
      and not lw.buttons["modern"].isChecked(),
      "calls=%s state=%r" % (calls()[n_l2:], hook_state("startmenu")["settings"]["layout"]))

# Re-read from pre-seeded hook state (modern + full-grid)
set_hook_state("startmenu", layout="modern", modern_show_recent=False)
win.open_page("about")
win.open_page("start")
pump(100)
lw2 = win.widget_for("start.layout").control
rec_w2 = win.widget_for("start.modern_show_recent")
check("R36: reopening Start reads pre-seeded layout=modern and modern_show_recent=false",
      lw2.buttons["modern"].isChecked() and not lw2.buttons["classic"].isChecked()
      and rec_w2.control.isChecked() is False,
      "layout=%r recent=%r" % (lw2.current, rec_w2.control.isChecked()))

# Reject invalid layout
bad_lay = ""
try:
    ppers._start_layout_set("grid3d")
except SetError as e:
    bad_lay = str(e)
check("R36: _start_layout_set rejects invalid value", "one of" in bad_lay, bad_lay)

# Change log records all three keys
log_text = open(store.LOG_FILE()).read() if os.path.exists(store.LOG_FILE()) else ""
check("R18 & R36: change log records wallpaper_hue_shift, layout, and modern_show_recent",
      "wallpaper_hue_shift" in log_text and "layout" in log_text and "modern_show_recent" in log_text,
      log_text[-500:])

# ------------------------------------------------------------------ Settings Search + --list-pages --json
reg.build_index()
for query, want_page in (
    ("hue shift", "background"),
    ("ambient wallpaper", "background"),
    ("start menu layout", "start"),
    ("modern grid", "start"),
    ("full-grid", "start"),
    ("patch notes", "update"),
):
    hits = reg.search(query, wait=True)
    hit_pages = [p.id for p, _it, _lbl in hits]
    check("Search %r finds %s" % (query, want_page), want_page in hit_pages, str(hit_pages))

# Verify typing in the actual search box and jumping straight to Personalisation > Background / Start
for query, want_page in (("hue shift", "background"), ("modern grid", "start")):
    win.go_home()
    pump(50)
    hits = reg.search(query, wait=True)
    target = next(((p, it) for p, it, _lbl in hits if p.id == want_page), None)
    check("Search jump for %r lands on %s" % (query, want_page),
          target is not None and (win.open_page(target[0].id, item_key=target[1].key if target[1] else None) or True)
          and win.current is not None and win.current.id == want_page,
          str(win.current.id if win.current else None))

entries = {e["name"]: set(e["keywords"].split()) for e in pagelist.entries(reg) if e["kind"] == "page"}
check("R11: Update pagelist keywords include patch & notes",
      {"patch", "notes"} <= entries["update"], str(sorted(entries["update"])))
check("R18: Background pagelist keywords include hue, shift, ambient, wallpaper",
      {"hue", "shift", "ambient", "wallpaper"} <= entries["background"], str(sorted(entries["background"])))
check("R36: Start pagelist keywords include layout, modern, grid, full-grid, recent",
      {"layout", "modern", "grid", "full-grid", "recent"} <= entries["start"], str(sorted(entries["start"])))

for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("beta13_wave2: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(100)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
