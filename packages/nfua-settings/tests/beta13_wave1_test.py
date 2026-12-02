#!/usr/bin/env python3
"""Beta 1.3 Wave 1 regression tests (R12, R20, R28, R35) on a private hidden screen in a sandbox HOME.

Covers:
  - R12: Apps > App options > Snip long delay label says "(key 9 in the overlay)" (never "key 0").
  - R20: Display scale apply propagates WINIT_X11_SCALE_FACTOR (and QT_SCREEN_SCALE_FACTORS / XCURSOR_SIZE)
         to stand-in dbus-update-activation-environment, and refuses the real binary / automation sessions.
  - R28: Devices > Mouse Middle-click paste toggle defaults Off when unset, writes xfconf xsettings
         /Gtk/EnablePrimaryPaste (true/false) AND atomically syncs sandbox gtk-3.0/settings.ini
         (gtk-enable-primary-paste=1|0) without clobbering other sections/keys, logs changes,
         respects the automation gate, and exposes search keywords.
  - R35: Personalisation > Start menu has 1-click Compact / Normal / Large presets bound to
         nfua-startmenu --set size_preset=... refreshing Start menu size controls in sync;
         System > About has the Community & Support card with all 5 exact URLs opening through
         stand-in xdg-open (never spawning a real browser), clean unclipped layout, and search keywords.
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
os.environ.pop("NFUA_SHELL_SCALE", None)
os.environ["NFUA_SHELL_SCALE_FILE"] = W + "/scale.json"

import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
fixtures.seed_display(W)
fixtures.seed_mouse(W)
fixtures.tool(W + "/bin", "dbus-update-activation-environment")
fixtures.tool(W + "/bin", "xdg-open")

from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import mouse  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402
import pages.common as pcommon  # noqa: E402
import pages.system as psys  # noqa: E402
import store  # noqa: E402
from model import SetError  # noqa: E402
from nfua_common import automation  # noqa: E402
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


def pump(ms=100):
    QTest.qWait(ms)


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 860)
win.show()
QTest.qWaitForWindowExposed(win)
pump(150)

# ------------------------------------------------------------------ R12: Snip long delay label
win.open_page("app-options")
pump(100)
win.set_expanded("snip.advanced", True)
pump(80)
snip_delay = win.widget_for("snip.long_delay")
check("R12: Snip long delay label says key 9 in the overlay",
      snip_delay is not None and snip_delay.item.label == "Long delay (key 9 in the overlay)"
      and snip_delay.label_widget is not None
      and snip_delay.label_widget.text() == "Long delay (key 9 in the overlay)"
      and "key 0" not in snip_delay.item.label,
      repr(snip_delay.item.label if snip_delay else None))
check("R12: Snip default long_delay in fixture is 9",
      snip_delay is not None and snip_delay.control.value() == 9,
      repr(snip_delay.control.value() if snip_delay else None))

# ------------------------------------------------------------------ R20: Scale apply -> WINIT_X11_SCALE_FACTOR
n0 = len(calls())
psys._scale_set(1.5)
dbus_calls = [c for c in calls()[n0:] if c.startswith("dbus-update-activation-environment ")]
check("R20: _scale_set(1.5) calls dbus-update-activation-environment with WINIT_X11_SCALE_FACTOR=1.5",
      len(dbus_calls) == 1
      and "--systemd" in dbus_calls[0]
      and "WINIT_X11_SCALE_FACTOR=1.5" in dbus_calls[0]
      and "QT_SCREEN_SCALE_FACTORS=1.5;1.5;1.5;1.5;1.5;1.5;1.5;1.5" in dbus_calls[0]
      and "QT_FONT_DPI=96" in dbus_calls[0]
      and "XCURSOR_SIZE=" in dbus_calls[0],
      str(dbus_calls))

n1 = len(calls())
psys._scale_set(2.0)
dbus_calls2 = [c for c in calls()[n1:] if c.startswith("dbus-update-activation-environment ")]
check("R20: _scale_set(2.0) calls dbus-update-activation-environment with WINIT_X11_SCALE_FACTOR=2",
      len(dbus_calls2) == 1
      and "WINIT_X11_SCALE_FACTOR=2" in dbus_calls2[0]
      and "QT_FONT_DPI=" not in dbus_calls2[0],
      str(dbus_calls2))

# Refuse real binary outside sandbox
standin_dbus = W + "/bin/dbus-update-activation-environment"
os.rename(standin_dbus, standin_dbus + ".off")
try:
    check("R20: refuses non-sandboxed dbus-update-activation-environment inside test run",
          psys._propagate_scale_env(2.0) is False)
finally:
    os.rename(standin_dbus + ".off", standin_dbus)

# ------------------------------------------------------------------ R28: Mouse Middle-click paste toggle
gtk3_ini = os.path.join(W, "home", ".config", "gtk-3.0", "settings.ini")
fixtures.w(gtk3_ini, "[Settings]\ngtk-theme-name=TestTheme\ngtk-cursor-theme-size=48\n\n[OtherSection]\nkeep_me=yes\n")

# Ensure /Gtk/EnablePrimaryPaste is absent initially
mouse_state = json.load(open(W + "/mouse-state.json"))
mouse_state["xfconf"].setdefault("xsettings", {}).pop("/Gtk/EnablePrimaryPaste", None)
with open(W + "/mouse-state.json", "w") as f:
    json.dump(mouse_state, f)

win.open_page("mouse")
pump(150)
mw = win.widget_for("mouse").control
check("R28: Middle-click paste defaults Off when /Gtk/EnablePrimaryPaste is unset",
      mw.primary_paste.isEnabled() and not mw.primary_paste.isChecked() and mw.primary_paste_text.text() == "Off",
      "%s %s" % (mw.primary_paste.isChecked(), mw.primary_paste_text.text()))

# Toggle ON via UI
n_on = len(calls())
mw.primary_paste.click()
pump(120)
st_after_on = json.load(open(W + "/mouse-state.json"))
ini_on = open(gtk3_ini).read()
check("R28: toggling ON writes xfconf /Gtk/EnablePrimaryPaste=true and gtk-3.0/settings.ini=1 preserving other keys",
      mw.primary_paste.isChecked() and mw.primary_paste_text.text() == "On"
      and st_after_on["xfconf"]["xsettings"].get("/Gtk/EnablePrimaryPaste") == {"t": ["bool"], "v": [True]}
      and "gtk-enable-primary-paste=1" in ini_on
      and "gtk-theme-name=TestTheme" in ini_on
      and "gtk-cursor-theme-size=48" in ini_on
      and "[OtherSection]" in ini_on and "keep_me=yes" in ini_on,
      "xf=%r ini=%r" % (st_after_on["xfconf"]["xsettings"].get("/Gtk/EnablePrimaryPaste"), ini_on))

# Toggle OFF via UI
mw.primary_paste.click()
pump(120)
st_after_off = json.load(open(W + "/mouse-state.json"))
ini_off = open(gtk3_ini).read()
check("R28: toggling OFF writes xfconf /Gtk/EnablePrimaryPaste=false and gtk-3.0/settings.ini=0 preserving other keys",
      not mw.primary_paste.isChecked() and mw.primary_paste_text.text() == "Off"
      and st_after_off["xfconf"]["xsettings"].get("/Gtk/EnablePrimaryPaste") == {"t": ["bool"], "v": [False]}
      and "gtk-enable-primary-paste=0" in ini_off
      and "gtk-theme-name=TestTheme" in ini_off
      and "[OtherSection]" in ini_off and "keep_me=yes" in ini_off,
      "xf=%r ini=%r" % (st_after_off["xfconf"]["xsettings"].get("/Gtk/EnablePrimaryPaste"), ini_off))

# Change log recorded
log_text = open(store.LOG_FILE()).read() if os.path.exists(store.LOG_FILE()) else ""
check("R28: change log records primary_paste and gtk-enable-primary-paste",
      "mouse primary_paste" in log_text and "gtk-enable-primary-paste" in log_text, log_text[-400:])

# Automation gate respected
marker = automation.prefixes()[0] + "CODE"
os.environ[marker] = "1"
try:
    r_gate = mouse.read()
    mw.refresh_now()
    err_gate = ""
    try:
        mouse.apply({"primary_paste": True})
    except mouse.MouseError as e:
        err_gate = str(e)
    st_gated = json.load(open(W + "/mouse-state.json"))
    check("R28: automation gate disables toggle and blocks mouse.apply({'primary_paste': True})",
          "automation session" in r_gate["primary_paste_ok"]
          and not mw.primary_paste.isEnabled()
          and "automation session" in err_gate
          and st_gated["xfconf"]["xsettings"].get("/Gtk/EnablePrimaryPaste") == {"t": ["bool"], "v": [False]}
          and "gtk-enable-primary-paste=0" in open(gtk3_ini).read(),
          "%r / %r" % (r_gate["primary_paste_ok"], err_gate))
finally:
    os.environ.pop(marker, None)
mw.refresh_now()

# ------------------------------------------------------------------ R35A: Personalisation > Start size presets
win.open_page("start")
pump(100)
win.set_expanded("start.advanced", True)
pump(80)
sp = win.widget_for("start.size_preset").control
check("R35: Start page has Compact / Normal / Large preset buttons, Normal active initially",
      list(sp.buttons) == ["compact", "normal", "large"]
      and [sp.buttons[k].text() for k in ("compact", "normal", "large")] == ["Compact", "Normal", "Large"]
      and sp.buttons["normal"].isChecked()
      and not sp.buttons["compact"].isChecked()
      and not sp.buttons["large"].isChecked()
      and "407 × 490 px" in sp.summary.text(),
      "%s / %s" % (sp.current, sp.summary.text()))

n_sm = len(calls())
sp.buttons["compact"].click()
pump(120)
sm_calls_c = [c for c in calls()[n_sm:] if c.startswith("startmenu --set ")]
check("R35: clicking Compact sends --set size_preset=compact and refreshes size controls",
      "startmenu --set size_preset=compact" in sm_calls_c
      and sp.buttons["compact"].isChecked()
      and not sp.buttons["normal"].isChecked()
      and "407 × 443 px" in sp.summary.text()
      and win.widget_for("start.height").control.value() == 443
      and win.widget_for("start.row_height").control.value() == 28
      and win.widget_for("start.icon_size").control.value() == 22
      and win.widget_for("start.font_px").control.value() == 12,
      "calls=%s summary=%s h=%s" % (sm_calls_c, sp.summary.text(), win.widget_for("start.height").control.value()))

n_sm = len(calls())
sp.buttons["large"].click()
pump(120)
sm_calls_l = [c for c in calls()[n_sm:] if c.startswith("startmenu --set ")]
check("R35: clicking Large sends --set size_preset=large and refreshes size controls",
      "startmenu --set size_preset=large" in sm_calls_l
      and sp.buttons["large"].isChecked()
      and "470 × 560 px" in sp.summary.text()
      and win.widget_for("start.width").control.value() == 470
      and win.widget_for("start.height").control.value() == 560
      and win.widget_for("start.row_height").control.value() == 38
      and win.widget_for("start.icon_size").control.value() == 30
      and win.widget_for("start.font_px").control.value() == 15,
      "calls=%s summary=%s" % (sm_calls_l, sp.summary.text()))

n_sm = len(calls())
sp.buttons["normal"].click()
pump(120)
check("R35: clicking Normal returns size_preset=normal and 407 × 490 px",
      "startmenu --set size_preset=normal" in calls()[n_sm:]
      and sp.buttons["normal"].isChecked()
      and win.widget_for("start.width").control.value() == 407
      and win.widget_for("start.height").control.value() == 490)

# ------------------------------------------------------------------ R35B: System > About Community & Support card
EXPECTED_URLS = [
    ("website", "Website", "https://nfuaos.org"),
    ("patches", "Patch Notes", "https://nfuaos.org/patches"),
    ("github", "GitHub", "https://github.com/nfuaos"),
    ("issues", "Report a Bug", "https://github.com/nfuaos/nfua-os/issues"),
    ("discord", "Discord", "https://nfuaos.org/discord"),
]
win.open_page("about")
pump(150)
card = win.widget_for("about.community").control
check("R35: About page has Community & Support card with all 5 links and exact URLs",
      [(slug, card.links[slug].text(), card.urls[slug]) for slug, _t, _u in EXPECTED_URLS] == EXPECTED_URLS,
      str([(s, card.links[s].text(), card.urls[s]) for s in card.links]))

for slug, title, url in EXPECTED_URLS:
    n_u = len(calls())
    card.links[slug].click()
    check("R35: clicking %s opens %s via stand-in xdg-open" % (title, url),
          wait_call("xdg-open %s" % url, n_u), str(calls()[n_u:]))

# Unclipped layout check
vp_w = win.page_scroll.viewport().width()
check("R35: Community & Support card fits viewport width without clipping",
      card.minimumSizeHint().width() <= vp_w
      and all(b.width() > 20 and b.height() > 14 and b.geometry().right() <= card.width()
              for b in card.links.values()),
      "card_min=%d vp=%d card_w=%d" % (card.minimumSizeHint().width(), vp_w, card.width()))

# Non-HTTPS rejected by open_url
bad_url_err = ""
try:
    pcommon.open_url("http://insecure.example")
except SetError as e:
    bad_url_err = str(e)
check("R35: open_url rejects non-https URLs", "https://" in bad_url_err, bad_url_err)

# ------------------------------------------------------------------ Search keywords (--list-pages --json)
entries = {e["name"]: set(e["keywords"].split()) for e in pagelist.entries(reg) if e["kind"] == "page"}
check("R28: Mouse search keywords include middle-click paste / primary paste / middle click",
      {"middle-click", "paste", "primary", "middle", "click"} <= entries["mouse"],
      str(sorted(entries["mouse"])))
check("R35: Start search keywords include start menu size / compact / large",
      {"size", "compact", "large"} <= entries["start"],
      str(sorted(entries["start"])))
check("R35: About search keywords include patch notes / report a bug / discord / github / community",
      {"patch", "notes", "report", "bug", "discord", "github", "community"} <= entries["about"],
      str(sorted(entries["about"])))

for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("beta13_wave1: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(100)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
