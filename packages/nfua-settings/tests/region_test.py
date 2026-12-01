#!/usr/bin/env python3
"""Time & Language > Region on a private screen with a sandbox HOME (run by tests/all.sh).
The shell-wide file lives in the sandbox config; the system locale is a stand-in file under
$W/root, changed only by a stand-in `localectl` behind a stand-in `sudo` (both first on PATH).
The real ~/.config/nfua/shell/region.json and the real localectl are never touched."""
import json
import os
import shutil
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
os.environ["NFUA_SHELL_REGION"] = ""          # this test is about the file itself: no pinned format
os.environ.pop("NFUA_SHELL_REGION_FILE", None)
import fixtures  # noqa: E402
from fixtures import tool, w  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))

LOCALE = W + "/root/etc/default/locale"
BEFORE = ("LANG=en_US.UTF-8\nLC_ADDRESS=uk_UA.UTF-8\nLC_IDENTIFICATION=uk_UA.UTF-8\nLC_MEASUREMENT=uk_UA.UTF-8\n"
          "LC_MONETARY=uk_UA.UTF-8\nLC_NAME=uk_UA.UTF-8\nLC_NUMERIC=uk_UA.UTF-8\nLC_PAPER=uk_UA.UTF-8\n"
          "LC_TELEPHONE=uk_UA.UTF-8\nLC_TIME=uk_UA.UTF-8\n")
w(LOCALE, BEFORE)
# the system locale changes through systemd-localed (org.freedesktop.locale1): a stand-in on a PRIVATE bus
import subprocess  # noqa: E402
FD = W + "/fakelocale"
w(FD + "/accounts.json", json.dumps({"Language": "en_US", "Languages": [], "FormatsLocale": "uk_UA.UTF-8"}))
w(FD + "/timedate.json", json.dumps({"Timezone": "Europe/Kyiv", "LocalRTC": False, "CanNTP": True, "NTP": True,
                                     "NTPSynchronized": True}))
w(FD + "/geoclue.json", json.dumps({"latitude": 50.45, "longitude": 30.52, "accuracy": 5000.0}))
XRD = W + "/run-xdg"
os.makedirs(XRD, mode=0o700, exist_ok=True)
BUS_ENV = dict(os.environ, XDG_RUNTIME_DIR=XRD, QT_NO_XDG_DESKTOP_PORTAL="1")
bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--address=unix:path=" + W + "/run-sysbus.sock",
                        "--print-address=1"], stdout=subprocess.PIPE, text=True, env=BUS_ENV)
addr = bus.stdout.readline().strip()
assert W in addr, addr
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr
svc = subprocess.Popen([sys.executable, os.path.join(HERE, "fakelocale.py"), addr], stdout=subprocess.PIPE, text=True,
                       env=BUS_ENV)
assert svc.stdout.readline().strip() == "ready"

import region  # noqa: E402
import store  # noqa: E402

RF = region.REGION_FILE()
assert RF.startswith(W + "/") and store.BACKUP_DIR().startswith(W + "/"), (RF, store.BACKUP_DIR())
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls(word=None):
    try:
        lines = open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
    except OSError:
        lines = []
    return [c for c in lines if word is None or c.split()[0] == word]


def rfile():
    with open(RF, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- reader and the shell-wide file
have = region.installed()
check("installed locales (no C / POSIX, no encoding)", {"en_US", "en_GB", "uk_UA"} <= set(have) and
      not any("." in n or n in ("C", "POSIX") for n in have), str(have))
check("Windows style names", (region.display_name("en_US"), region.display_name("en_GB.UTF-8"), region.display_name("uk_UA"))
      == ("English (United States)", "English (United Kingdom)", "Ukrainian (Ukraine)"),
      str([region.display_name(n) for n in ("en_US", "en_GB", "uk_UA")]))
check("choices sorted by name", [t for _v, t in region.choices()] == sorted(t for _v, t in region.choices()))
check("no file = follow the system", not os.path.exists(RF) and region.read() == {"numbers": "system", "dates": "system", "clock": "system", "week_start": "system"})
w(RF, "{broken")
check("unreadable file = follow the system", region.read() == {"numbers": "system", "dates": "system", "clock": "system", "week_start": "system"})
w(RF, json.dumps({"numbers": "en_US", "dates": "system", "comment": "kept", "other": [1, 2]}))
check("file is read", region.read() == {"numbers": "en_US", "dates": "system", "clock": "system", "week_start": "system"})
region.write("en_GB", "uk_UA")
check("write: both keys set, unknown keys kept", rfile() == {"numbers": "en_GB", "dates": "uk_UA", "comment": "kept", "other": [1, 2]},
      str(rfile()))
check("the page writes through the library", region.REGION_FILE() == __import__("nfua_common.fmt", fromlist=["fmt"]).region_file()
      and region.installed() == __import__("nfua_common.fmt", fromlist=["fmt"]).locales())
for bad in ("xx_YY", "en_US.UTF-8", "", "C", None):
    try:
        region.write(bad, "system")
        ok = False
    except region.RegionError:
        ok = True
    check("write refuses %r" % (bad,), ok and rfile()["numbers"] == "en_GB")
region.write("en_US", "system")

T = time.mktime((2026, 11, 15, 14, 5, 9, 0, 0, -1))                # a Sunday afternoon
us = region.samples("en_US", "en_US", T)
check("samples en_US", {k: v for k, v in us.items() if k not in ("currency", "measurement")} == {
    "calendar": "Gregorian Calendar", "first_day": "Sunday", "short_date": "11/15/2026",
    "long_date": "Sunday, November 15, 2026", "short_time": "2:05 PM",
    "long_time": "2:05:09 PM", "numbers": "1,234,567.89      12.5%      1.13 TB"}, str(us))
check("money and units of en_US: $ before the number, US units", us.get("currency") == "−$1,234.56"
      and us.get("measurement") == "US (70 °F)", "%s %s" % (us.get("currency"), us.get("measurement")))
gb = region.samples("en_GB", "en_GB", T)
check("samples en_GB", gb.get("first_day") == "Monday" and gb.get("short_date") == "15/11/2026" and
      gb.get("long_date") == "15 November 2026" and gb.get("short_time") == "14:05" and
      gb.get("numbers") == us["numbers"], str(gb))
ua = region.samples("uk_UA", "uk_UA", T)
check("samples uk_UA: decimal comma, day.month", "567,89" in ua.get("numbers", "") and "12,5%" in ua.get("numbers", "")
      and ua.get("short_date") == "15.11.2026" and ua.get("long_date") == "15 листопада 2026 р." and ua.get("short_time") == "14:05", str(ua))
mix = region.samples("en_US", "uk_UA", T)
check("numbers and dates apart (English numbers, Ukrainian dates)", mix.get("numbers") == us["numbers"] and
      mix.get("short_date") == ua["short_date"] and mix.get("long_date") == ua["long_date"], str(mix))
import locale as _locale  # noqa: E402
check("this program's own locale was not changed", _locale.setlocale(_locale.LC_NUMERIC) in ("C", "C.UTF-8") and
      "%.1f" % 1.5 == "1.5")

# ---------------------------------------------------------------- the system command
cur = region.system_values()
check("system values read from the stand-in file", list(cur)[0] == "LANG" and cur["LC_NUMERIC"] == "uk_UA.UTF-8" and len(cur) == 10)
args = region.set_args(region.wanted_system("en_US", "system"))
check("SetLocale gets every present assignment, LANG unchanged, dates left alone", args == [
    "LANG=en_US.UTF-8", "LC_ADDRESS=en_US.UTF-8", "LC_IDENTIFICATION=en_US.UTF-8",
    "LC_MEASUREMENT=en_US.UTF-8", "LC_MONETARY=en_US.UTF-8", "LC_NAME=en_US.UTF-8", "LC_NUMERIC=en_US.UTF-8",
    "LC_PAPER=en_US.UTF-8", "LC_TELEPHONE=en_US.UTF-8", "LC_TIME=uk_UA.UTF-8"], " ".join(args))
check("command: both follow the system = nothing changes", region.wanted_system("system", "system") == cur)
check("command: dates only", {k: v for k, v in region.wanted_system("system", "en_GB").items() if v != cur[k]} ==
      {"LC_TIME": "en_GB.UTF-8"})
try:
    region.wanted_system("xx_YY", "system")
    ok = False
except region.RegionError:
    ok = True
check("a locale that is not installed is refused", ok)
check("LANG / LC_MESSAGES are in no category list", not (set(region.NEVER) & set(region.FORMAT_CATEGORIES + region.DATE_CATEGORIES)))


# ---------------------------------------------------------------- previews against the C library itself
import subprocess  # noqa: E402
CHECK = r'''
import locale, sys, time
locale.setlocale(locale.LC_ALL, sys.argv[1])
t = time.mktime((2026, 11, 15, 14, 5, 9, 0, 0, -1))
c = locale.localeconv()
print(c["decimal_point"]); print(c["thousands_sep"]); print(time.strftime("%x", time.localtime(t)))
print(locale.nl_langinfo(locale.T_FMT)); print(c["currency_symbol"])
'''
for name in ("en_US", "en_GB", "uk_UA"):
    full = [l for l in subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split()
            if region.base(l) == name and l.lower().endswith(("utf-8", "utf8"))]
    if not full:
        continue
    out = subprocess.run([sys.executable, "-c", CHECK, full[0]], capture_output=True, text=True).stdout.split("\n")
    dec, grp, xdate, tfmt, cur = out[0], out[1], out[2], out[3], out[4]
    smp = region.samples(name, name, T)
    want_num = "1" + grp + "234" + grp + "567" + dec + "89"
    sp = lambda x: x.replace("\u202f", " ").replace("\xa0", " ")      # noqa: E731 (every space kind is a space)
    check("%s: numbers = the C library's separators (%r / %r)" % (name, dec, grp), sp(smp["numbers"]).startswith(sp(want_num)),
          smp["numbers"])
    twelve = "%p" in tfmt or "%r" in tfmt or "%I" in tfmt
    check("%s: 12 / 24 hour as the C library (%s)" % (name, tfmt), ("PM" in smp["short_time"].upper()) == twelve,
          smp["short_time"])
    check("%s: currency symbol as the C library (%s)" % (name, cur), cur in smp["currency"], smp["currency"])

# ---------------------------------------------------------------- the page (no Apply: a format applies at once)
from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import regionpage  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
# this PC's own split, as the user has it: numbers en_US, dates uk_UA
w(RF, json.dumps({"numbers": "en_US", "dates": "uk_UA", "comment": "kept"}))
before_bytes = open(RF, "rb").read()
qapp = appmod.make_app()
MODE = look.MODE[0]                      # after the app follows the harness's pinned mode
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 1100)
win.show()
QTest.qWaitForWindowExposed(win)
win.open_page("region")
QTest.qWait(200)
rw = win.widget_for("region").control
check("migration: opening the page writes nothing", open(RF, "rb").read() == before_bytes)
check("migration: the format shown is the dates' one (Ukrainian), numbers come from English (US)",
      rw.format.currentData() == "uk_UA" and "English (United States)" in rw.mixed.text(), rw.mixed.text())
check("the format list: own-language name, then the English one", any(" — Ukrainian (Ukraine)" in rw.format.itemText(i)
      for i in range(rw.format.count())) and rw.format.itemText(0).startswith("Recommended ("),
      str([rw.format.itemText(i) for i in range(min(4, rw.format.count()))]))
check("preview rows incl. currency and measurement", set(rw.sample) >= {"currency", "measurement", "short_time"}
      and rw.sample["numbers"].text().startswith("1,234,567.89"), rw.sample["numbers"].text())
check("no Apply button, no system locale names on the main page", not hasattr(rw, "apply") and
      not any("LC_" in lab.text() for lab in rw.findChildren(__import__("PyQt6.QtWidgets", fromlist=["QLabel"]).QLabel)
              if lab.isVisibleTo(win)))
check("country: names, not codes (United Kingdom, Ukraine)", rw.country.findText("Ukraine") >= 0
      and rw.country.findText("United Kingdom") >= 0, str([rw.country.itemText(k) for k in range(min(5, rw.country.count()))]))
if region.supports("country"):
    j = rw.country.findText("Germany")
    rw.country.setCurrentIndex(j)
    rw.country.activated.emit(j)
    QTest.qWait(80)
    check("0.2.23: the country is written (ISO code), formats unchanged", rfile().get("country") == "DE"
          and rfile().get("numbers") == "en_US", str(rfile()))
check("country: shown, waits for the library when it lacks the key", rw.country.count() > 0 and
      (rw.country.isEnabled() == region.supports("country")))
# choose another format: applied at once, Undo for 10 s
i = rw.format.findData("en_GB")
rw.format.setCurrentIndex(i)
rw.format.activated.emit(i)
QTest.qWait(100)
f = rfile()
check("a format applies at once, whole (numbers and dates, the format's own clock and first day), unknown keys kept",
      f.get("numbers") == "en_GB" and f.get("dates") == "en_GB" and f.get("comment") == "kept"
      and f.get("clock", "system") == "system", str(f))
check("Undo shows for 10 s", rw.undo.isVisibleTo(win) and rw.undo_timer.isActive() and rw.undo_timer.interval() == 10000)
win.page_scroll.widget().grab().save(os.path.join(SHOTS, "region-main-%s.png" % MODE))
rw.undo.click()
QTest.qWait(100)
f = rfile()
check("Undo puts the split back", f.get("numbers") == "en_US" and f.get("dates") == "uk_UA" and not rw.undo.isVisibleTo(win), str(f))

# ---------------------------------------------------------------- Change data formats (sub-page)
rw.fine_link.click()
QTest.qWait(200)
check("Change data formats opens the sub-page; the side bar keeps Region lit and has no row of its own",
      win.current.id == "region-formats" and win.nav_rows["region"].selected and "region-formats" not in win.nav_rows)
fw = win.widget_for("region-formats").control
check("sub-page: the mixed choice shows English (US) numbers", fw.numbers.currentData() == "en_US")
j = fw.clock.findData("12")
fw.clock.setCurrentIndex(j)
fw.clock.activated.emit(j)
QTest.qWait(100)
check("Time: 12-hour written (clock 12), dates and numbers kept", rfile().get("clock") == "12"
      and rfile().get("numbers") == "en_US", str(rfile()))
j = fw.week.findData("sunday")
fw.week.setCurrentIndex(j)
fw.week.activated.emit(j)
QTest.qWait(100)
check("First day of week written", rfile().get("week_start") == "sunday", str(rfile()))
check("the later rows (dates, numbers, units) wait for the library, saying so", all(
    b.isEnabled() == region.supports(k) for k, b in fw.later.items()) and (fw.later_note.isVisibleTo(win)
                                                                            != region.supports("date_short")))
if region.supports("date_short"):                     # nfua_common 0.2.23+: the rows are real choices
    def pick_later(key, data):
        b = fw.later[key]
        k = b.findData(data)
        b.setCurrentIndex(k)
        b.activated.emit(k)
        QTest.qWait(80)
    pick_later("date_short", "%Y-%m-%d")
    pick_later("decimal", ",| ")
    pick_later("units", "metric")
    f = rfile()
    check("0.2.23: short date, numbers and units written as the library names them", f.get("date_short") == "%Y-%m-%d"
          and f.get("decimal") == "," and f.get("group") == " " and f.get("units") == "metric", str(f))
    check("... the sub-page shows them chosen, the main page's preview follows", fw.later["date_short"].currentData() ==
          "%Y-%m-%d" and fw.later["decimal"].currentData() == ",| ", str(fw.later["decimal"].currentData()))
    sm = region.samples(f["numbers"], f["dates"], **{k: f[k] for k in region.LATER if k in f})
    check("... preview: 2026-.. dates, 1 234 567,89, Metric (21 °C)", sm["short_date"][:4].isdigit() and "-" in sm["short_date"]
          and sm["numbers"].startswith("1 234 567,89") and sm["measurement"].startswith("Metric (21"), str(sm))
else:
    check("before 0.2.23: date / numbers / units greyed with the line", all(not b.isEnabled() for b in fw.later.values())
          and fw.later_note.isVisibleTo(win))
fw.details_button.click()
QTest.qWait(80)
check("Details shows the LC_* lines only when opened", fw.details.isVisibleTo(win) and "LC_TIME=uk_UA.UTF-8" in fw.details.text())
check("Only my account / Everyone on this PC: a radio pair, my account first", fw.mine.isChecked() and not fw.everyone.isChecked())
win.page_scroll.widget().grab().save(os.path.join(SHOTS, "region-formats-%s.png" % MODE))
fw.everyone.setChecked(True)
QTest.qWait(50)
fw.ask_use()
QTest.qWait(50)
check("Everyone: a yellow confirmation before anything changes", fw.confirm.isVisibleTo(win) and
      "Every user" in fw.confirm_text.text() and "#e0b000" in fw.confirm_text.styleSheet() and open(LOCALE).read() == BEFORE)
got = []
fw.account_done.connect(lambda: got.append(1))
fw.yes.click()
for _ in range(100):
    QTest.qWait(40)
    if got:
        break
check("Everyone went through systemd-localed (locale1 SetLocale, interactive), not sudo",
      any(c.startswith("fakelocale SetLocale") and c.rstrip().endswith("true]") for c in calls()) and not calls("sudo"),
      str([c for c in calls() if "SetLocale" in c][-1:]))
new = region.system_values()
check("Everyone: the system file gets the formats (dates uk_UA, numbers en_US), LANG kept",
      new.get("LC_NUMERIC") == "en_US.UTF-8" and new.get("LC_TIME") == "uk_UA.UTF-8" and new.get("LANG") == "en_US.UTF-8",
      str(new))
fw.do_reset()
QTest.qWait(100)
f = rfile()
check("Reset: the format's own (numbers = dates, clock and first day the format's, no own dates / numbers / units)",
      f.get("numbers") == "uk_UA" and f.get("clock") == "system" and f.get("week_start") == "system"
      and not any(f.get(k) for k in ("date_short", "decimal", "group", "units")), str(f))

# ---------------------------------------------------------------- Add a format
win.open_page("region")
QTest.qWait(150)
rw = win.widget_for("region").control
rw.open_add()
QTest.qWait(150)
dlg = rw.add_dialog
check("Add a format: lists formats that are not installed (none of the installed ones)", dlg.list.count() > 0 and
      not any(dlg.list.item(k).data(__import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.ItemDataRole.UserRole) in region.installed()
              for k in range(dlg.list.count())))
dlg.list.setCurrentRow(0)
check("... Add greyed with the plain reason while the formats helper is not installed", not dlg.add.isEnabled()
      and "formats helper" in dlg.msg.text(), dlg.msg.text())
dlg.grab().save(os.path.join(SHOTS, "region-addformat-%s.png" % MODE))
# ---- G8: the dialog in the mode in force (pixels), an answer after the list changed, the page's drop-down follows
from PyQt6.QtGui import QColor  # noqa: E402


def near(c, want, tol=24):
    want = QColor(want)
    return abs(c.red() - want.red()) <= tol and abs(c.green() - want.green()) <= tol and abs(c.blue() - want.blue()) <= tol


dlg.list.clearSelection()
dlg.list.setCurrentRow(-1)
QTest.qWait(50)
vp = dlg.list.viewport().grab().toImage()
r0 = dlg.list.visualItemRect(dlg.list.item(0))
bg = vp.pixelColor(vp.width() - 4, vp.height() - 4) if dlg.list.count() * r0.height() < vp.height() - 8 else \
    vp.pixelColor(vp.width() - 4, r0.center().y())
ink = [vp.pixelColor(x, y) for x in range(r0.left(), min(r0.right(), r0.left() + 260)) for y in range(r0.top(), r0.bottom())]
check("Add a format, %s: the list wears the page's colours (background %s)" % (MODE, look.K["s_bg"]),
      near(bg, look.K["s_bg"]), bg.name())
check("... its names are drawn in the text colour on it (not white on white)",
      any(near(c, look.K["s_text"], 60) for c in ink) and not near(QColor(look.K["s_text"]), bg.name(), 60),
      "bg %s" % bg.name())
se = dlg.search.grab().toImage()
sb = se.pixelColor(se.width() - 8, se.height() // 2)
check("... the search box wears the field colour (%s)" % look.K["s_field"], near(sb, look.K["s_field"]), sb.name())
import formathelper  # noqa: E402
pending = []
_add, _why = formathelper.add, formathelper.why_not
formathelper.add = lambda name, done: pending.append((name, done))
formathelper.why_not = lambda: None
try:
    dlg.fill()
    dlg.list.setCurrentRow(0)
    new_name, new_text = dlg.list.item(0).data(__import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.ItemDataRole.UserRole), \
        dlg.list.item(0).text()
    dlg.do_add()
    check("Add: one request, Add greyed while it runs", len(pending) == 1 and pending[0][0] == new_name
          and not dlg.add.isEnabled())
    dlg.search.setText("zzz-nothing")           # the list is filled again: the item asked for is gone
    QTest.qWait(50)
    # the helper made it: a stand-in `locale -a` now lists it too (first on PATH, the real one for everything else)
    w(W + "/bin-locale/locale", '#!/bin/bash\nif [ "$1" = -a ]; then /usr/bin/locale -a; echo "%s.utf8"; exit 0; fi\n'
      'exec /usr/bin/locale "$@"\n' % new_name)
    os.chmod(W + "/bin-locale/locale", 0o755)
    os.environ["PATH"] = W + "/bin-locale:" + os.environ["PATH"]
    got = []
    dlg.added.connect(lambda n: got.append(n))
    try:
        pending[0][1](None)
        err = None
    except Exception as e:                       # noqa: BLE001  (the old code: the deleted list item)
        err = repr(e)
    check("the answer after the list was filled again: no error, the message names the format", err is None
          and new_text in dlg.msg.text() and got == [new_name], "%s %s" % (err, dlg.msg.text()))
    check("... the page's Regional format drop-down lists the new format at once, the choice in force kept",
          rw.format.findData(new_name) >= 0 and rw.format.currentData() == regionpage.format_of(rw.saved),
          "%s %s" % (rw.format.findData(new_name), rw.format.currentData()))
    dlg.search.setText("")
    QTest.qWait(50)
    check("... and the dialog no longer offers it", all(dlg.list.item(k).data(__import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.ItemDataRole.UserRole) != new_name for k in range(dlg.list.count())))
    # an answer that comes after the dialog was closed with its page: nothing touches the deleted widgets
    dlg.list.setCurrentRow(0)
    dlg.do_add()
    dlg.deleteLater()
    QTest.qWait(50)
    try:
        pending[-1][1]("the password was not given (polkit)")
        err = None
    except Exception as e:                       # noqa: BLE001
        err = repr(e)
    check("an answer after the dialog is gone is dropped quietly", err is None and len(pending) == 2, str(err))
finally:
    formathelper.add, formathelper.why_not = _add, _why
    os.environ["PATH"] = os.environ["PATH"].replace(W + "/bin-locale:", "", 1)
    region.rescan()
dlg = None
win.close()
svc.terminate()                          # our own children, by pid
bus.terminate()
print("region: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
# end as the app itself ends (no interpreter teardown with Qt alive: it could crash after ALL OK)
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=__import__("app").page_workers())
