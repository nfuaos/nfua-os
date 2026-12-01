#!/usr/bin/env python3
"""Time & language (Date & time, Region for my account, Language, Keyboard) on a private screen with a sandbox
HOME (run by tests/all.sh). A PRIVATE system bus carries stand-ins for AccountsService, timedate1 and GeoClue
(tests/fakelocale.py); setxkbmap, xfconf-query (keyboard-layout), localectl, sudo, nfua-install and a `locale`
that adds "installed" locales are stand-ins in $W/bin. The start state copies this PC's: LANG en_US.UTF-8, the
formats uk_UA, Europe/Kyiv with NTP on and the hardware clock in local time, us,ua with caps:menu + compose:menu
set by a sign-in script, Xfce's layout handling off and a Ctrl+Shift switcher of its own."""
import json
import os
import shutil
import subprocess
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
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION"] = ""
os.environ.pop("NFUA_SHELL_REGION_FILE", None)
os.environ.pop("NFUA_SHELL_REGION_FILE", None)
os.environ["LANG"] = "en_US.UTF-8"                    # the session this PC runs (read by the pages)
os.environ.pop("LANGUAGE", None)
for k in ("LC_TIME", "LC_NUMERIC", "LC_MONETARY", "LC_PAPER", "LC_NAME", "LC_ADDRESS", "LC_TELEPHONE",
          "LC_MEASUREMENT", "LC_IDENTIFICATION"):
    os.environ[k] = "uk_UA.UTF-8"
os.environ.pop("LC_ALL", None)
import fixtures  # noqa: E402
from fixtures import tool, w  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
B = W + "/bin"
CALLS = os.environ["NFUA_SETTINGS_CALLS"]

# ---- the system locale file, sudo, localectl (region_test's stand-ins)
LOCALE = W + "/root/etc/default/locale"
BEFORE = ("LANG=en_US.UTF-8\nLC_ADDRESS=uk_UA.UTF-8\nLC_IDENTIFICATION=uk_UA.UTF-8\nLC_MEASUREMENT=uk_UA.UTF-8\n"
          "LC_MONETARY=uk_UA.UTF-8\nLC_NAME=uk_UA.UTF-8\nLC_NUMERIC=uk_UA.UTF-8\nLC_PAPER=uk_UA.UTF-8\n"
          "LC_TELEPHONE=uk_UA.UTF-8\nLC_TIME=uk_UA.UTF-8\n")
w(LOCALE, BEFORE)
tool(B, "sudo", '[ "$1" = "-n" ] && shift\nexec "$@"')
tool(B, "localectl", '''case "$1" in
 set-locale) shift; printf '%%s\\n' "$@" > "%s"; exit 0;;
 --no-convert) exit 0;;
esac
echo "unexpected localectl call: $*" >&2; exit 2''' % LOCALE)
# ---- locale -a with the locales the stand-in App Installer "generated"
w(W + "/locales.extra", "")
w(B + "/locale", '#!/bin/bash\nif [ "$1" = "-a" ]; then /usr/bin/locale -a; cat "%s/locales.extra"; exit 0; fi\n'
                 'exec /usr/bin/locale "$@"\n' % W, 0o755)
# ---- App Installer: first without --language, later with it
w(W + "/install.lang", "no")
w(B + "/nfua-install", r'''#!/usr/bin/env python3
import json, os, sys
W = os.environ["W"]
a = sys.argv[1:]
open(os.environ["NFUA_SETTINGS_CALLS"], "a").write("nfua-install %s\n" % " ".join(a))
lang = open(W + "/install.lang").read().strip() == "yes"
if a == ["--help"]:
    print("Command line of App Installer.\n    nfua-install --plan OP\n" +
          ("    nfua-install --language add|remove LOCALE --plan|--run\n" if lang else ""))
    sys.exit(0)
if a[:1] == ["--language"] and lang:                 # App Installer's live contract (71e7718): JSON lines
    op, loc, mode = a[1], a[2], a[3]
    acc = a[a.index("--accept-remove") + 1].split(",") if "--accept-remove" in a else []
    rm = ["hunspell-" + loc[:2]] if op == "remove" else []
    plan = {"op": op, "locale": loc, "generated": op == "remove", "packages": ["language-pack-" + loc[:2]],
            "apt": {"install": ["language-pack-" + loc[:2], "hunspell-" + loc[:2]] if op == "add" else [], "remove": rm},
            "red": ["Remove: %s" % x for x in rm], "nothing": False, "problem": None}
    if os.path.exists(W + "/install.inuse"):
        print(json.dumps({"phase": "error", "message": "%s is in use (LANG of this session); it is never removed" % loc,
                          "kind": "InUse", "plan": plan}))
        sys.exit(4)
    if mode == "--plan":
        print(json.dumps({"phase": "plan", "percent": 100, "message": "%s %s" % (op, loc), "plan": plan}))
        print(json.dumps({"phase": "done", "percent": 100, "message": "Plan only: nothing was changed", "ok": True, "plan": plan}))
        sys.exit(0)
    more = [x for x in rm + (["myspell-" + loc[:2]] if op == "remove" and os.path.exists(W + "/install.more") else [])
            if x not in acc]
    if more:
        print(json.dumps({"phase": "confirm", "message": "These packages will be removed; confirm them first",
                          "kind": "NeedsConfirmation", "unaccepted": {"remove": more, "downgrade": []},
                          "red": ["Remove: %s" % x for x in more]}))
        sys.exit(3)
    p = W + "/locales.extra"
    have = [x for x in open(p).read().split() if x]
    name = loc.replace(".UTF-8", ".utf8")
    have = have + [name] if op == "add" else [x for x in have if x != name]
    open(p, "w").write("".join(x + "\n" for x in have))
    sys.exit(0)
print("unknown option", file=sys.stderr)
sys.exit(2)
''', 0o755)
# ---- keyboard: setxkbmap and the keyboard-layout channel of xfconf
w(W + "/xkb.json", json.dumps({"model": "pc105", "layout": "us,ua", "variant": ",", "options": "caps:menu,compose:menu"}))
w(W + "/xfconf-kbd.json", json.dumps({"/Default/XkbDisable": "true"}))
w(B + "/setxkbmap", r'''#!/usr/bin/env python3
import json, os, sys
W = os.environ["W"]
a = sys.argv[1:]
open(os.environ["NFUA_SETTINGS_CALLS"], "a").write("setxkbmap %s\n" % " ".join(a))
p = W + "/xkb.json"
s = json.load(open(p))
if a == ["-query"]:
    print("rules:      evdev\nmodel:      %s\nlayout:     %s\nvariant:    %s\noptions:    %s" % (
        s["model"], s["layout"], s["variant"], s["options"]))
    sys.exit(0)
opts, i = None, 0
while i < len(a):
    k, v = a[i], a[i + 1]
    if k == "-option":
        opts = [] if v == "" else (opts or []) + v.split(",")
    else:
        s[k[1:]] = v
    i += 2
if opts is not None:
    s["options"] = ",".join(opts)
json.dump(s, open(p, "w"))
''', 0o755)
w(B + "/xfconf-query", r'''#!/usr/bin/env python3
import json, os, sys
W = os.environ["W"]
a = sys.argv[1:]
open(os.environ["NFUA_SETTINGS_CALLS"], "a").write("xfconf-query %s\n" % " ".join(a))
if a[:2] != ["-c", "keyboard-layout"]:
    sys.exit(1)
p = W + "/xfconf-kbd.json"
s = json.load(open(p))
if a[2:] == ["-lv"]:
    for k in sorted(s):
        print("%s  %s" % (k, s[k]))
    sys.exit(0)
prop = a[a.index("-p") + 1]
if "-r" in a:
    s.pop(prop, None)
elif "-s" in a:
    if prop not in s and "-n" not in a:
        print("Property does not exist", file=sys.stderr)
        sys.exit(1)
    s[prop] = a[a.index("-s") + 1]
json.dump(s, open(p, "w"))
''', 0o755)
# ---- autostart: this PC's own switcher and its sign-in keyboard script
AUTO = W + "/home/.config/autostart"
w(AUTO + "/ctrl-shift-layout.desktop", "[Desktop Entry]\nType=Application\nName=ctrl-shift-layout\nExec=ctrl-shift-layout\n")
w(AUTO + "/xfce-keyboard-setup.desktop", "[Desktop Entry]\nType=Application\nName=Keyboard setup\n"
                                         "Exec=xfce-keyboard-setup\n")
os.environ["XDG_CONFIG_DIRS"] = W + "/xdg"
os.environ["NFUA_SETTINGS_PROC"] = W + "/proc"
os.makedirs(W + "/proc", exist_ok=True)
# ---- System Properties' sign-in step (so the language file reaches the desktop)
w(W + "/home/.local/bin/nfua-sysprop-signin", "#!/bin/sh\nexit 0\n", 0o755)
w(W + "/home/.xsessionrc", '[ -x "$HOME/.local/bin/nfua-sysprop-signin" ] && eval "$("$HOME/.local/bin/nfua-sysprop-signin" --sh)"\n')

# ---- time.tzset calls of the pages are counted (Wave B2): glibc keeps the zone it read first, so a page that does not
# call it after a zone change shows the old time (a real session has no TZ: tzset re-reads /etc/localtime)
TZSET = []
_real_tzset = time.tzset
time.tzset = lambda: (TZSET.append(1), _real_tzset())[1]
# ---- the private system bus with the stand-in services
FD = W + "/fakelocale"
w(FD + "/accounts.json", json.dumps({"Language": "en_US", "Languages": [], "FormatsLocale": "uk_UA.UTF-8"}))
w(FD + "/timedate.json", json.dumps({"Timezone": "Europe/Kyiv", "LocalRTC": True, "CanNTP": True, "NTP": True,
                                     "NTPSynchronized": True}))
w(FD + "/geoclue.json", json.dumps({"latitude": 52.52, "longitude": 13.40, "accuracy": 5000.0}))
sock = W + "/run-sysbus.sock"
XRD = W + "/run-xdg"                                  # the private bus gets its own runtime folder (house rule)
os.makedirs(XRD, mode=0o700, exist_ok=True)
BUS_ENV = dict(os.environ, XDG_RUNTIME_DIR=XRD, QT_NO_XDG_DESKTOP_PORTAL="1")
bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--address=unix:path=" + sock,
                        "--print-address=1"], stdout=subprocess.PIPE, text=True, env=BUS_ENV)
addr = bus.stdout.readline().strip()
assert W in addr, addr
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr
svc = subprocess.Popen([sys.executable, os.path.join(HERE, "fakelocale.py"), addr], stdout=subprocess.PIPE, text=True,
                       env=BUS_ENV)
assert svc.stdout.readline().strip() == "ready"

import keyboard  # noqa: E402
import langdata  # noqa: E402
import language  # noqa: E402
import region  # noqa: E402
import store  # noqa: E402
import timedate  # noqa: E402
from nfua_common import fmt  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls(word=None):
    try:
        lines = open(CALLS).read().splitlines()
    except OSError:
        lines = []
    return [c for c in lines if word is None or c.split()[0] == word or c.startswith(word + " ")]


def J(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def acc():
    return J(FD + "/accounts.json")


def td():
    return J(FD + "/timedate.json")


check("sandbox paths", fmt.region_file().startswith(W + "/") and language.env_file().startswith(W + "/") and
      store.BACKUP_DIR().startswith(W + "/"), "%s %s" % (fmt.region_file(), language.env_file()))

# ================================================================ langdata: every language glibc has
es = langdata.supported()
check("glibc's list: hundreds of UTF-8 locales", len(es) > 250, str(len(es)))
de = langdata.entry("de_AT.UTF-8")
check("names in English and in the language's own words", de and de.english == "German (Austria)" and
      de.native == "Deutsch (Österreich)" and de.full == "de_AT.UTF-8", de and de.as_dict())
check("Ukrainian in its own words", langdata.native("uk_UA") == "українська (Україна)", langdata.native("uk_UA"))
check("a copied address block does not lend another language's name (eu_FR)",
      langdata.entry("eu_FR") is None or not langdata.entry("eu_FR").native.startswith("français"))
check("modifiers kept apart (sr_RS@latin)", langdata.entry("sr_RS@latin") is None or
      langdata.entry("sr_RS@latin").full == "sr_RS.UTF-8@latin")
check("search by own words, English and code", [e.name for e in langdata.search("deutsch österreich")] == ["de_AT"] and
      "de_DE" in [e.name for e in langdata.search("german germany")] and
      "uk_UA" in [e.name for e in langdata.search("uk_UA")])
check("no flags anywhere (names only)", not any(ord(ch) >= 0x1F1E6 and ord(ch) <= 0x1F1FF for e in es
                                                 for ch in e.label()))
check("LANGUAGE value: regional, then the plain language once", langdata.language_list(["de_AT", "de_DE", "en_US"]) ==
      "de_AT:de_DE:de:en_US:en", langdata.language_list(["de_AT", "de_DE", "en_US"]))
check("Region names come from the locale data, not a fixed map", region.display_name("pt_BR") == "Portuguese (Brazil)"
      and region.display_name("de_CH") == "German (Switzerland)" and not hasattr(region, "LANGUAGES"))
check("the cache file was written in the sandbox", os.path.isfile(W + "/home/.cache/nfua/settings/langdata.json") or
      os.path.isfile(os.path.join(os.environ.get("XDG_CACHE_HOME", W + "/home/.cache"), "nfua-settings", "langdata.json")))

# ================================================================ Date & time back end
check("clock / week: nothing written = follow the region", timedate.formats() == {"clock": "system", "week_start": "system"})
w(fmt.region_file(), json.dumps({"numbers": "en_GB", "dates": "en_GB", "keep": [1]}))
T = time.mktime((2026, 11, 15, 14, 5, 9, 0, 0, -1))
s = timedate.sample(when=T)
check("sample follows the region (en_GB: 24 h, Monday)", s["time"] == "14:05" and s["first_day"] == "Monday", str(s))
timedate.set_formats("12", "sunday")
check("12 h + Sunday written next to numbers / dates, other keys kept", J(fmt.region_file()) ==
      {"numbers": "en_GB", "dates": "en_GB", "keep": [1], "clock": "12", "week_start": "sunday"}, str(J(fmt.region_file())))
s = timedate.sample(when=T)
check("sample: 12-hour, Sunday", s["time"] == "2:05 PM" and s["time_long"] == "2:05:09 PM" and s["first_day"] == "Sunday",
      str(s))
for bad in (("13", None), (None, "funday")):
    try:
        timedate.set_formats(*bad)
        ok = False
    except timedate.TimeError:
        ok = True
    check("bad clock / week value refused %r" % (bad,), ok and timedate.formats()["clock"] == "12")
timedate.set_formats("system", "system")
st = timedate.clock_state()
check("timedate1 read (stand-in)", st == {"timezone": "Europe/Kyiv", "ntp": True, "can_ntp": True, "synced": True,
                                          "local_rtc": True}, str(st))
zs = timedate.zones()
check("zones from ListTimezones, by offset, with UTC labels", [z for z, _l in zs][:2] == ["America/New_York", "UTC"] and
      any(l.endswith("Europe/Kyiv") and l.startswith("(UTC+0") for _z, l in zs), str(zs))
check("nearest zone from coordinates", (timedate.nearest_zone(50.45, 30.52), timedate.nearest_zone(52.52, 13.4),
                                        timedate.nearest_zone(40.71, -74.0)) ==
      ("Europe/Kyiv", "Europe/Berlin", "America/New_York"))
check("automatic time zone: off by default, no sign-in entry", not timedate.auto_timezone() and
      not os.path.exists(timedate._autostart_file()))
check("--auto-timezone while off: asks nothing", "off" in timedate.detect_and_set() and not calls("fakelocale GetClient"))
_orig_old_auto = timedate.OLD_AUTOSTART
timedate.OLD_AUTOSTART = None
try:
    timedate.set_auto_timezone(True)
    timedate.set_auto_timezone(False)
    check("set_auto_timezone handles empty OLD_AUTOSTART (None)", not timedate.auto_timezone()
          and not os.path.exists(timedate._autostart_file()))
finally:
    timedate.OLD_AUTOSTART = _orig_old_auto

# ================================================================ Keyboard back end
cat = keyboard.catalog()
check("every XKB layout and variant", len(cat["layouts"]) > 80 and sum(len(l["variants"]) for l in cat["layouts"]) > 300
      and any(o == "lv3:ralt_switch" for o, _t in cat["lv3"]) and any(o == "compose:menu" for o, _t in cat["compose"]))
deks = keyboard.for_language("de_AT")
check("keyboards offered with the language (de_AT: German (Austria) first)", deks[0]["name"] == "German (Austria)" and
      any(x["layout"] == "de" and x["variant"] == "nodeadkeys" for x in deks), str([x["name"] for x in deks[:5]]))
check("dead-key hints", (keyboard.dead_keys("us", "intl"), keyboard.dead_keys("us", "altgr-intl"),
                         keyboard.dead_keys("de", "nodeadkeys"), keyboard.dead_keys("us")) ==
      ("dead keys", "AltGr dead keys", "no dead keys", ""))
kn = keyboard.now()
check("state: this PC's keyboards, Xfce not managing, own switcher and sign-in script found",
      kn["session"]["layouts"] == ["us", "ua"] and kn["compose"] == "compose:menu" and not kn["xfce_manages"] and
      [o["name"] for o in kn["other_switcher"]] == ["ctrl-shift-layout"] and
      [o["name"] for o in kn["tools"]] == ["Keyboard setup"], str(kn))
p = keyboard.plan({"layouts": ["us", "ua", "de"], "variants": ["", "", "nodeadkeys"], "switch": "grp:alt_shift_toggle"}, kn)
argv = [s_["argv"] for s_ in p["steps"]]
check("never a switch key on top of another switcher", not any("grp:" in " ".join(a) for a in argv) and
      any("ctrl-shift-layout already switches" in n for n in p["notes"]), str(argv))
check("the live set keeps caps:menu and the Compose key", ["setxkbmap", "-model", "pc105", "-layout", "us,ua,de",
                                                           "-variant", ",,nodeadkeys", "-option", "", "-option",
                                                           "caps:menu,compose:menu"] in argv, str(argv))
check("take-over of Xfce's layout handling named in red with the sign-in script",
      argv[0][-2:] == ["-s", "false"] and any("Keyboard setup" in r for r in p["red"]), str(p["red"]))
p2 = keyboard.plan({"layouts": ["us"], "variants": [""], "lv3": "lv3:ralt_switch"}, kn)
check("a third-level key lasts until sign-out unless the system default is ticked",
      any("third-level key lasts" in n for n in p2["notes"]) and not any(a[0] == "localectl" for a in
                                                                         [s_["argv"] for s_ in p2["steps"]]))
p3 = keyboard.plan({"layouts": ["us"], "variants": [""], "lv3": "lv3:ralt_switch", "system": True}, kn)
check("system default = localectl set-x11-keymap with every option, red line",
      ["localectl", "--no-convert", "set-x11-keymap", "us", "pc105", "", "caps:menu,lv3:ralt_switch,compose:menu"] in
      [s_["argv"] for s_ in p3["steps"]] and p3["red"], str([s_["argv"] for s_ in p3["steps"]]))
for bad in ({"layouts": []}, {"layouts": ["xx"]}, {"layouts": ["de"], "variants": ["nonsense"]},
            {"layouts": ["us"], "lv3": "grp:toggle"}, {"layouts": ["a", "b", "c", "d", "e"]}):
    try:
        keyboard.plan(bad, kn)
        ok = False
    except keyboard.KeyboardError:
        ok = True
    check("bad keyboard choice refused %s" % json.dumps(bad), ok)

# ================================================================ Language back end
a0 = language.accounts_state()
check("AccountsService read (stand-in)", a0["language"] == "en_US" and a0["formats"] == "uk_UA.UTF-8" and
      a0["has_languages"], str(a0))
check("preferred languages = this PC's display language", language.preferred() == ["en_US"], str(language.preferred()))
check("in use: uk_UA (formats), en_US, en_GB (the shell's region file); en_AU free", language.in_use("uk_UA") and
      language.in_use("en_US") and language.in_use("en_GB") == ["the shell apps' regional format"] and
      language.in_use("en_AU") == [], "%s / %s" % (language.in_use("uk_UA"), language.in_use("en_AU")))
check("App Installer without --language: greyed with a reason", language.installer_support()[0] is False and
      "--language" in language.installer_support()[1])
try:
    language.plan_preferred(["de_DE"])
    ok = False
except language.LanguageError as e:
    ok = "not installed" in str(e)
check("a language that is not installed cannot be the display language", ok)
pl = language.plan_preferred(["uk_UA", "en_US"])
check("plan: LANG + LANGUAGE for the next sign-in", pl["env"] == {"LANG": "uk_UA.UTF-8", "LANGUAGE": "uk_UA:uk:en_US:en"}
      and any("Display language" in c for c in pl["changes"]), str(pl))
check("plan: the system language alone = no file of our own", language.plan_preferred(["en_US"])["same"])
check("the sign-in step is set up in this sandbox", language.signin_step()[0])

# ================================================================ the window
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402

qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
QTest.qWait(150)


def pump(ms=60):
    QTest.qWait(ms)


def click(widget):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(widget.width() // 2, widget.height() // 2))
    pump()


def pick(box, data):
    i = box.findData(data)
    assert i >= 0, (data, [box.itemData(k) for k in range(box.count())])
    box.setCurrentIndex(i)
    box.activated.emit(i)
    pump(40)


def wait_done(widget, ms=6000, before=None):
    got = []
    widget.done.connect(lambda: got.append(1))
    if before:
        before()
    t = 0
    while not got and t < ms:
        QTest.qWait(40)
        t += 40
    return bool(got)


def shot(name, widget=None):
    os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
    (widget or win).grab().save(os.path.join(ROOT, "shots", name + ".png"))


def full_shot(name):
    os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
    win.page_scroll.widget().grab().save(os.path.join(ROOT, "shots", name + ".png"))


time_pages = [p.id for p in reg.categories[[c.id for c in reg.categories].index("time")].pages
              if not getattr(p, "parent", None)]                 # sub-pages (Change data formats) have no row
check("Time & language has Date & time, Region, Language, Keyboard", time_pages ==
      ["dateandtime", "region", "language", "keyboard-layouts"], str(time_pages))
for name, pid in (("datetime", "dateandtime"), ("ms-settings:dateandtime", "dateandtime"), ("regionlanguage", "language"),
                  ("ms-settings:regionlanguage", "language"), ("language-keyboard", "keyboard-layouts"),
                  ("regionformatting", "region")):
    check("deep link %s" % name, reg.find(name) is not None and reg.find(name).id == pid)
for word, pid in (("altgr", "keyboard-layouts"), ("dead keys", "keyboard-layouts"), ("display language", "language"),
                  ("time zone automatically", "dateandtime"), ("ntp", "dateandtime"), ("12 hour", "dateandtime")):
    check("search %r finds %s" % (word, pid), any(p_.id == pid for p_, _it, _t in reg.search(word)))

# ---------------------------------------------------------------- Date & time page
check("Date & time opens", win.open_page("dateandtime") and win.current.id == "dateandtime")
pump(150)
dw = win.widget_for("datetime").control
check("start state shown: NTP on, automatic zone off, Kyiv chosen and changeable", dw.ntp.isChecked() and
      dw.ntp.isEnabled() and not dw.auto.isChecked() and dw.zone.currentData() == "Europe/Kyiv" and dw.zone.isEnabled(),
      "%s %s %s" % (dw.ntp.isChecked(), dw.auto.isChecked(), dw.zone.currentData()))
check("current date and time ticks while shown", dw.tick.isActive() and dw.now.text())
check("privacy note: GeoClue, beaconDB, off by default", "beaconDB" in timedate.PRIVACY and "Off by default" in timedate.PRIVACY)
check("hardware clock: the dual-boot switch shows local time (on), changeable", dw.rtc_switch.isChecked() and
      dw.rtc_switch.isEnabled() and "local time" in dw.rtc.text() and dw.rtc_state.text() == "On", dw.rtc.text())
check("clock format: follow the region (now 24-hour), first day follow (now Monday)",
      dw.clock.currentData() == "system" and "24-hour" in dw.clock.itemText(0) and dw.week.currentData() == "system" and
      "Monday" in dw.week.itemText(0), "%s / %s" % (dw.clock.itemText(0), dw.week.itemText(0)))
shot("timelang-datetime")
full_shot("timelang-datetime-full")
pick(dw.clock, "12")
check("12-hour picked: written at once, sample in AM / PM", J(fmt.region_file()).get("clock") == "12" and
      ("AM" in dw.sample.text() or "PM" in dw.sample.text()) and dw.fmt_note.text().startswith("Saved"), dw.sample.text())
pick(dw.week, "sunday")
check("Sunday picked", J(fmt.region_file()).get("week_start") == "sunday" and "Sunday" in dw.sample.text())
pick(dw.clock, "system")
pick(dw.week, "system")
check("back to following the region", timedate.formats() == {"clock": "system", "week_start": "system"})

n = len(calls())
check("NTP off answered", wait_done(dw, before=lambda: click(dw.ntp)))
check("…through timedate1 SetNTP(false, interactive)", 'fakelocale SetNTP [false, true]' in calls()[n:] and
      td()["NTP"] is False and not dw.ntp.isChecked() and "own time" in dw.ntp_note.text(), str(calls()[n:]))
check("NTP on again", wait_done(dw, before=lambda: click(dw.ntp)) and td()["NTP"] is True and dw.ntp.isChecked())
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=/nonexistent/system_bus_socket"
n = len(calls())
wait_done(dw, ms=2000, before=lambda: click(dw.ntp))
check("off its own bus: refused before anything is sent", "Not changed" in dw.ntp_note.text() and
      not calls("fakelocale")[len(calls("fakelocale")):] and td()["NTP"] is True and
      not any(c.startswith("fakelocale SetNTP") for c in calls()[n:]), dw.ntp_note.text())
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr
dw.fill()
pick(dw.zone, "Asia/Tokyo")
check("a time zone pick asks first, nothing sent yet", dw.confirm.isVisible() and "Asia/Tokyo" in dw.confirm.text.text()
      and td()["Timezone"] == "Europe/Kyiv" and dw.zone.currentData() == "Europe/Kyiv")
dw.confirm.no.click()
check("Cancel: no change", not dw.confirm.isVisible() and td()["Timezone"] == "Europe/Kyiv")
pick(dw.zone, "Asia/Tokyo")
check("Yes: SetTimezone through timedate1", wait_done(dw, before=dw.confirm.yes.click) and td()["Timezone"] == "Asia/Tokyo"
      and dw.zone.currentData() == "Asia/Tokyo" and "Asia/Tokyo" in dw.zone_note.text())
check("... and this process takes the new zone at once (time.tzset after the change)", TZSET, str(TZSET))
w(W + "/timedate.deny", "x")
pick(dw.zone, "Europe/Kyiv")
check("polkit says no: shown, nothing changed", wait_done(dw, before=dw.confirm.yes.click) and
      td()["Timezone"] == "Asia/Tokyo" and "Not changed" in dw.zone_note.text(), dw.zone_note.text())
os.unlink(W + "/timedate.deny")
pick(dw.zone, "Europe/Kyiv")
wait_done(dw, before=dw.confirm.yes.click)
check("back to Kyiv", td()["Timezone"] == "Europe/Kyiv")
del TZSET[:]
dw.fill()
check("no zone change: no tzset (nothing re-read for nothing)", not TZSET)
w(FD + "/timedate.json", json.dumps(dict(td(), Timezone="Asia/Tokyo")))      # changed elsewhere (another program)
dw.fill()
check("a zone changed by another program is taken at the next look", TZSET)
w(FD + "/timedate.json", json.dumps(dict(td(), Timezone="Europe/Kyiv")))
dw.fill()

# ---- M-17: Use local time for the hardware clock (dual-boot fix), timedate1 SetLocalRTC on the stand-in bus only
n = len(calls())
click(dw.rtc_switch)
check("the switch asks first, nothing sent yet", dw.rtc_confirm.isVisible() and "UTC" in dw.rtc_confirm.text.text()
      and td()["LocalRTC"] is True and dw.rtc_switch.isChecked() and not dw.rtc_switch.isEnabled()
      and not any("SetLocalRTC" in c for c in calls()[n:]), dw.rtc_confirm.text.text())
dw.rtc_confirm.no.click()
check("Cancel: nothing changed, the switch usable again", not dw.rtc_confirm.isVisible() and td()["LocalRTC"] is True
      and dw.rtc_switch.isChecked() and dw.rtc_switch.isEnabled())
click(dw.rtc_switch)
check("Use UTC: SetLocalRTC(false, keep the system time, interactive) through timedate1",
      wait_done(dw, before=dw.rtc_confirm.yes.click) and 'fakelocale SetLocalRTC [false, false, true]' in calls()[n:]
      and td()["LocalRTC"] is False and not dw.rtc_switch.isChecked() and "UTC" in dw.rtc_note.text(),
      "%s %s" % (dw.rtc_note.text(), calls()[n:]))
w(W + "/timedate.deny", "x")
click(dw.rtc_switch)
check("polkit says no: a clear message, nothing changed", wait_done(dw, before=dw.rtc_confirm.yes.click) and
      td()["LocalRTC"] is False and not dw.rtc_switch.isChecked() and "Not changed" in dw.rtc_note.text(),
      dw.rtc_note.text())
os.unlink(W + "/timedate.deny")
click(dw.rtc_switch)
check("Use local time again (this PC's own start state)", wait_done(dw, before=dw.rtc_confirm.yes.click) and
      'fakelocale SetLocalRTC [true, false, true]' in calls()[n:] and td()["LocalRTC"] is True and dw.rtc_switch.isChecked())
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=/nonexistent/system_bus_socket"
m = len(calls())
click(dw.rtc_switch)
wait_done(dw, ms=2000, before=dw.rtc_confirm.yes.click)
check("off its own bus (the real system bus): refused before anything is sent", "Not changed" in dw.rtc_note.text()
      and not any("SetLocalRTC" in c for c in calls()[m:]) and td()["LocalRTC"] is True, dw.rtc_note.text())
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr
dw.fill()
check("the change log has the hardware clock lines", "hardware clock in local time" in open(store.LOG_FILE()).read())

n = len(calls())
check("automatic time zone on: asks GeoClue (city level, own id), sets the zone it finds",
      wait_done(dw, ms=8000, before=lambda: click(dw.auto)) and td()["Timezone"] == "Europe/Berlin" and
      'fakelocale SetProperty DesktopId "nfua-settings"' in calls()[n:] and
      "fakelocale SetProperty RequestedAccuracyLevel 4" in calls()[n:] and "Europe/Berlin" in dw.auto_note.text(),
      "%s %s" % (dw.auto_note.text(), calls()[n:]))
check("…switch on, setting + sign-in entry written, zone greyed", timedate.auto_timezone() and dw.auto.isChecked() and
      open(timedate._autostart_file()).read().count("Exec=nfua-settings --auto-timezone") == 1 and not dw.zone.isEnabled())
check("GeoClue stopped after the answer", "fakelocale Stop []" in calls()[n:])
shot("timelang-datetime-auto")
w(FD + "/geoclue.json", json.dumps({"latitude": 50.45, "longitude": 30.52}))
check("the sign-in run sets the zone of the place found", "Europe/Kyiv" in timedate.detect_and_set() and
      td()["Timezone"] == "Europe/Kyiv")
check("…and again changes nothing when right", "nothing changed" in timedate.detect_and_set())
w(W + "/geoclue.deny", "x")
check("GeoClue refuses: the line says why (one-time system file)", "90-nfua-settings.conf" in timedate.detect_and_set())
check("off: the sign-in entry is removed", wait_done(dw, before=lambda: click(dw.auto)) and not timedate.auto_timezone()
      and not os.path.exists(timedate._autostart_file()) and dw.zone.isEnabled())
check("on while GeoClue refuses: switch stays on, amber note why", wait_done(dw, ms=8000, before=lambda: click(dw.auto)) and
      dw.auto.isChecked() and "not found this time" in dw.auto_note.text(), dw.auto_note.text())
wait_done(dw, before=lambda: click(dw.auto))
os.unlink(W + "/geoclue.deny")
check("timedate state as at the start", td() == {"Timezone": "Europe/Kyiv", "LocalRTC": True, "CanNTP": True, "NTP": True,
                                                 "NTPSynchronized": True}, str(td()))

# ---------------------------------------------------------------- Language page
check("Language opens", win.open_page("language") and win.current.id == "language")
pump(150)
lw = win.widget_for("language").control
check("display language = English (United States), in its words", lw.display.currentData() == "en_US" and
      lw.display.findData("uk_UA") >= 0 and "українська" in lw.display.itemText(lw.display.findData("uk_UA")))
check("state line: what runs now", "LANG=en_US.UTF-8" in lw.state.text() and not lw.signin.isVisible(), lw.state.text())
check("Undo off before any change", not lw.undo.isEnabled())
check("files: uk_UA and en_US in use (greyed), App Installer note", "--language" in lw.files_note.text())
shot("timelang-language")
pick(lw.display, "uk_UA")
check("a pick asks first, names the change, nothing sent", lw.confirm.isVisible() and
      "українська (Україна)" in lw.confirm.text.text() and acc()["Language"] == "en_US" and
      not os.path.exists(language.env_file()), lw.confirm.text.text())
lw.confirm.no.click()
check("Cancel: nothing written", not os.path.exists(language.env_file()) and acc()["Language"] == "en_US")
pick(lw.display, "uk_UA")
check("Yes: AccountsService SetLanguage + SetLanguages, the sign-in file", wait_done(lw, before=lw.confirm.yes.click) and
      acc()["Language"] == "uk_UA.UTF-8" and acc()["Languages"] == ["uk_UA.UTF-8", "en_US.UTF-8"] and
      language.read_env() == {"LANG": "uk_UA.UTF-8", "LANGUAGE": "uk_UA:uk:en_US:en"}, "%s %s" % (acc(), language.read_env()))
check("…says next sign-in, offers Undo, keeps the session as it is", "Sign out" in lw.note.text() and lw.undo.isEnabled()
      and os.environ["LANG"] == "en_US.UTF-8" and "At your next sign-in: українська" in lw.state.text(), lw.note.text())
check("preferred list shows both, the first marked", lw.pending == ["uk_UA", "en_US"])
check("the backup holds the state before", language.previous()["accounts"]["language"] == "en_US" and
      language.previous()["env"] is None)
click(lw.undo)
check("Undo asks", lw.confirm.isVisible())
check("Undo puts both back", wait_done(lw, before=lw.confirm.yes.click) and acc()["Language"] == "en_US" and
      acc()["Languages"] == [] and not os.path.exists(language.env_file()) and not lw.undo.isEnabled(),
      "%s %s" % (acc(), lw.note.text()))
w(W + "/accounts.deny", "x")
pick(lw.display, "uk_UA")
check("AccountsService refuses: said so, the sign-in file put back", wait_done(lw, before=lw.confirm.yes.click) and
      "Not changed" in lw.note.text() and not os.path.exists(language.env_file()) and acc()["Language"] == "en_US",
      lw.note.text())
os.unlink(W + "/accounts.deny")

click(lw.add_btn)
check("Add a language: the list of every language", lw.add.isVisible() and lw.list.count() > 250)
lw.search.setText("deutsch deutschland")
pump(60)
check("search in its own words", lw.list.count() == 1 and lw.selected() == "de_DE" and "Deutsch (Deutschland)" in
      lw.list.item(0).text())
check("not installed + App Installer without --language: Install greyed with the reason", not lw.install.isEnabled() and
      "--language" in lw.add_note.text() and not lw.add_one.isEnabled())
check("its keyboards are offered", lw.keyboards.isVisible() and "German" in lw.keyboards.text())
shot("timelang-language-add")
w(W + "/install.lang", "yes")
language._support.clear()
lw.picked_add()
check("App Installer can: Install enabled", lw.install.isEnabled())
n = len(calls())
click(lw.install)
for _ in range(100):
    pump(40)
    if lw.confirm.isVisible():
        break
check("plan from App Installer shown and asked", lw.confirm.isVisible() and "language-pack-de" in lw.confirm.text.text()
      and "nfua-install --language add de_DE.UTF-8 --plan --json-progress" in calls()[n:], str(calls()[n:]))
check("installed after Yes, added to the list", wait_done(lw, ms=10000, before=lw.confirm.yes.click) and
      "de_DE" in language.installed() and "de_DE" in lw.pending and lw.save.isEnabled() and
      "nfua-install --language add de_DE.UTF-8 --run --json-progress" in calls(), "%s %s" % (lw.pending, lw.add_note.text()))
idx = lw.pending.index("de_DE")
lw.move(idx, -idx)
check("moved to the top", lw.pending[0] == "de_DE")
click(lw.save)
check("Save asks", lw.confirm.isVisible() and "Deutsch (Deutschland)" in lw.confirm.text.text())
check("Saved: German first, English after", wait_done(lw, before=lw.confirm.yes.click) and
      language.read_env() == {"LANG": "de_DE.UTF-8", "LANGUAGE": "de_DE:de:en_US:en"} and acc()["Language"] == "de_DE.UTF-8",
      str(language.read_env()))
check("…de_DE now in use: no Uninstall", language.in_use("de_DE"))
click(lw.keyboards)
pump(100)
check("the keyboards link opens Keyboard with that language's layouts", win.current.id == "keyboard-layouts" and
      win.widget_for("keyboard-layouts").control.list.count() > 0 and
      "German" in win.widget_for("keyboard-layouts").control.offer.text())
win.open_page("language")
pump(100)
lw = win.widget_for("language").control
check("system language: offered for the sign-in screen", lw.use_system.isEnabled() and "Deutsch" in lw.use_system.text())
click(lw.use_system)
check("asks in red first", lw.confirm.isVisible() and lw.confirm.red.isVisible() and
      "LANG: en_US.UTF-8 → de_DE.UTF-8" in lw.confirm.text.text() and open(LOCALE).read() == BEFORE, lw.confirm.text.text())
wait_done(lw, before=lw.confirm.yes.click)
now = region.system_values()
check("LANG changed through systemd-localed (locale1 SetLocale) with the full set, formats kept", now["LANG"] == "de_DE.UTF-8" and
      now["LC_TIME"] == "uk_UA.UTF-8" and len(now) == 10 and lw.restore.isEnabled(), str(now))
click(lw.restore)
wait_done(lw, before=lw.confirm.yes.click)
check("Restore previous: the system file as at the start", open(LOCALE).read().split() == BEFORE.split(),
      open(LOCALE).read())
try:
    region._apply(dict(region.system_values(), LANG="de_DE.UTF-8"), "format test", lambda *a: None)
    ok = False
except region.RegionError as e:
    ok = "refusing to change LANG" in str(e)
check("LANG only through the asked path (the format path refuses it)", ok)
pick(lw.display, "en_US")
wait_done(lw, before=lw.confirm.yes.click)
check("English first again, German second", lw.pending == ["en_US", "de_DE"] and
      language.read_env() == {"LANG": "en_US.UTF-8", "LANGUAGE": "en_US:en:de_DE:de"}, str(language.read_env()))
lw.remove(1)
click(lw.save)
check("back to the system language alone = no LANG lines of our own", wait_done(lw, before=lw.confirm.yes.click) and
      not os.path.exists(language.env_file()) and acc()["Language"] == "en_US.UTF-8" and
      acc()["Languages"] == ["en_US.UTF-8"], "%s %s" % (language.read_env(), acc()))
lw.fill()
row = None
for i in range(lw.files.count()):
    wdg = lw.files.itemAt(i).widget()
    b = [c for c in wdg.findChildren(type(lw.save)) if c.accessibleName() == "Uninstall German (Germany)"]
    if b:
        row = b[0]
ub = [None]
for i in range(lw.files.count()):
    for c in lw.files.itemAt(i).widget().findChildren(type(lw.save)):
        if c.accessibleName() == "Uninstall Ukrainian (Ukraine)":
            ub[0] = c
check("Uninstall: free language enabled, the one in use greyed", row is not None and row.isEnabled() and
      ub[0] is not None and not ub[0].isEnabled() and "In use" in ub[0].toolTip())
click(row)
for _ in range(100):
    pump(40)
    if lw.confirm.isVisible():
        break
check("Uninstall asks with App Installer's plan (--plan --json-progress) and its removals in red",
      lw.confirm.isVisible() and lw.confirm.red.isVisible() and "REMOVE: hunspell-de" in lw.confirm.text.text()
      and "hunspell-de" in lw.confirm.red.text(), lw.confirm.text.text())
w(W + "/install.more", "1")                          # the run finds one more removal than the plan said (exit 3)
n = len(calls())
lw.confirm.yes.click()
for _ in range(200):
    pump(40)
    if lw.confirm.isVisible() and "more than it said" in lw.confirm.text.text():
        break
check("Yes runs with --accept-remove hunspell-de; App Installer wants one more (exit 3): asked again, in red",
      "nfua-install --language remove de_DE.UTF-8 --run --json-progress --accept-remove hunspell-de" in calls()[n:]
      and lw.confirm.isVisible() and "myspell-de" in lw.confirm.red.text(), "%s | %s" % (calls()[n:], lw.confirm.text.text()))
check("removed after the second Yes (both removals accepted)", wait_done(lw, ms=10000, before=lw.confirm.yes.click)
      and "de_DE" not in language.installed()
      and "nfua-install --language remove de_DE.UTF-8 --run --json-progress --accept-remove hunspell-de,myspell-de" in calls())
os.unlink(W + "/install.more")
w(W + "/install.inuse", "1")
try:
    language.install_plan("add", "fr_FR")
    ok = False
except language.LanguageError as e:
    ok = "in use" in str(e) and "never removed" in str(e)
check("App Installer's refusal (exit 4, kind InUse) is said in words", ok)
os.unlink(W + "/install.inuse")
try:
    language.install_plan("remove", "uk_UA")
    ok = False
except language.LanguageError as e:
    ok = "in use" in str(e)
check("the one in use is refused by the back end too", ok)
full_shot("timelang-language-full")

# ---------------------------------------------------------------- Region: only for my account
region.write("en_GB", "uk_UA")
win.open_page("region-formats")                 # Region > Change data formats > Other programs (2026-11-20)
pump(100)
rw = win.widget_for("region-formats").control
rw.file_changed()
rw.refresh_system()
check("Only my account: chosen first, Use offered", rw.mine.isChecked() and rw.use.isEnabled())
click(rw.use)
check("asks first, nothing written", rw.confirm.isVisible() and "Your account" in rw.confirm_text.text())
got = []
rw.account_done.connect(lambda: got.append(1))
rw.yes.click()
for _ in range(100):
    pump(40)
    if got:
        break
env = language.read_env()
check("account formats: SetFormatsLocale + LC_* in the sign-in file, system file untouched",
      acc()["FormatsLocale"] == "en_GB.UTF-8" and env.get("LC_NUMERIC") == "en_GB.UTF-8" and
      env.get("LC_TIME") == "uk_UA.UTF-8" and open(LOCALE).read().split() == BEFORE.split() and
      "Done" in rw.sys_note.text(), "%s %s" % (env, rw.sys_note.text()))
language.undo(lambda err: got.append(err))
pump(300)
check("Undo on the language side puts the account formats back", acc()["FormatsLocale"] == "uk_UA.UTF-8" and
      not os.path.exists(language.env_file()), str(acc()))

# ---------------------------------------------------------------- Keyboard page
win.open_page("keyboard-layouts")
pump(150)
kw = win.widget_for("keyboard-layouts").control
kw.lang = None
kw.fill()
check("keyboards of this session: English (US), Ukrainian", kw.pending == [("us", ""), ("ua", "")])
check("switch key: greyed, names this PC's own switcher", not kw.switch.isEnabled() and
      "ctrl-shift-layout" in kw.switch_note.text() and kw.switch.count() == 1)
check("the sign-in script is named", "Keyboard setup" in kw.tools.text())
check("third level / compose keep what is there", kw.lv3.currentData() == "keep" and "Menu" in kw.compose.itemText(0)
      and not kw.apply_btn.isEnabled())
shot("timelang-keyboard")
click(kw.add_btn)
kw.search.setText("german no dead keys")
pump(60)
check("search every layout and variant", kw.list.count() >= 1 and
      kw.list.currentItem().data(Qt.ItemDataRole.UserRole) == ("de", "nodeadkeys"), kw.list.currentItem().text())
click(kw.add_ok)
check("added (not applied yet)", kw.pending[-1] == ("de", "nodeadkeys") and kw.apply_btn.isEnabled() and
      json.loads(open(W + "/xkb.json").read())["layout"] == "us,ua")
pick(kw.lv3, "lv3:ralt_switch")
check("third-level note", "until you sign out" in kw.note.text())
shot("timelang-keyboard-add")
full_shot("timelang-keyboard-full")
n = len(calls())
click(kw.apply_btn)
check("Apply asks with the steps and the red take-over line", kw.confirm.isVisible() and kw.confirm.red.isVisible() and
      "Keyboard setup" in kw.confirm.red.text() and "German (no dead keys)" in kw.confirm.text.text())
check("Applied", wait_done(kw, ms=8000, before=kw.confirm.yes.click) and "Done" in kw.note.text(), kw.note.text())
xk, xf = J(W + "/xkb.json"), J(W + "/xfconf-kbd.json")
check("session: three keyboards, caps:menu and compose kept, AltGr added, no switch key",
      xk["layout"] == "us,ua,de" and xk["variant"] == ",,nodeadkeys" and
      xk["options"] == "caps:menu,lv3:ralt_switch,compose:menu", str(xk))
check("desktop settings keep them (Xfce's handling on, layouts, variants, compose)", xf == {
    "/Default/XkbDisable": "false", "/Default/XkbLayout": "us,ua,de", "/Default/XkbVariant": ",,nodeadkeys",
    "/Default/XkbOptions/Compose": "compose:menu"}, str(xf))
check("no system default without the tick", not any(c.startswith("localectl --no-convert") for c in calls()[n:]))
click(kw.undo_btn)
check("Undo puts the desktop settings back", wait_done(kw, ms=8000, before=kw.confirm.yes.click) and
      J(W + "/xfconf-kbd.json") == {"/Default/XkbDisable": "true"}, "%s %s" % (J(W + "/xfconf-kbd.json"), kw.note.text()))
check("…session keyboards as at the start", J(W + "/xkb.json")["layout"] == "us,ua" and
      J(W + "/xkb.json")["options"] == "caps:menu,compose:menu", str(J(W + "/xkb.json")))

# ---------------------------------------------------------------- G8: answers that come after the page was left
import datetimepage  # noqa: E402
import language as _language  # noqa: E402
import region as _region  # noqa: E402
import timedate as _timedate  # noqa: E402
held = []
saved_fns = (_timedate.set_ntp, _timedate.set_timezone, _language.set_preferred, _language.set_formats, _region.set_system)
_timedate.set_ntp = lambda on, done: held.append(("ntp", lambda: done(None)))
_timedate.set_timezone = lambda z, done: held.append(("zone", lambda: done("the password was not given (polkit)")))
_language.set_preferred = lambda new, done: held.append(("languages", lambda: done(None)))
_language.set_formats = lambda n, d, done: held.append(("formats", lambda: done(None)))
_region.set_system = lambda n, d, done: held.append(("system", lambda: done(None, "Done.")))
try:
    win.open_page("dateandtime")
    QTest.qWait(150)
    dw = win.widget_for("datetime").control
    dw.flip_ntp(not dw.ntp.isChecked())
    dw.set_zone("Europe/Kyiv")
    win.open_page("language")
    QTest.qWait(150)
    lw = win.widget_for("language").control
    lw._apply_list(list(lw.saved or []) or ["en_US"])
    win.open_page("region-formats")
    QTest.qWait(150)
    fw2 = win.widget_for("region-formats").control
    fw2.pending = "account"
    fw2.do_confirmed()
    fw2.pending = "system"
    fw2.do_confirmed()
    win.open_page("keyboard-layouts")                 # every page above is gone now
    QTest.qWait(200)
    errors = []
    for what, answer in held:
        try:
            answer()
        except Exception as e:                       # noqa: BLE001  (the old code: deleted labels)
            errors.append("%s: %r" % (what, e))
    check("answers after their page was left (time server, time zone, languages, formats, every user) are dropped "
          "quietly", len(held) == 5 and not errors, "%d %s" % (len(held), errors))
finally:
    (_timedate.set_ntp, _timedate.set_timezone, _language.set_preferred, _language.set_formats,
     _region.set_system) = saved_fns

# ---------------------------------------------------------------- nothing real was run
real = [c for c in calls() if c.split()[0] in ("timedatectl", "locale-gen", "apt", "apt-get", "update-locale",
                                                "dpkg-reconfigure", "gsettings")]
check("no other system tool was called", not real, str(real))
check("change log has the language, clock and keyboard lines",
      all(x in open(store.LOG_FILE()).read() for x in ("display language", "clock format", "keyboard")))
# AUD-28: packaged sign-in step accepted without ~/.xsessionrc
_saved_xsession = open(store.home(".xsessionrc")).read() if os.path.exists(store.home(".xsessionrc")) else None
try:
    if os.path.exists(store.home(".xsessionrc")):
        os.unlink(store.home(".xsessionrc"))
    ok_no, _msg_no = _language.signin_step()
    fixtures.w(W + "/root/etc/X11/Xsession.d/45nfua-sysprop-signin", "# packaged hook\n", 0o644)
    fixtures.w(W + "/root/usr/bin/nfua-sysprop-signin", "#!/bin/sh\nexit 0\n", 0o755)
    ok_pkg, _msg_pkg = _language.signin_step()
    check("AUD-28: packaged 45nfua-sysprop-signin + /usr/bin/nfua-sysprop-signin accepted", (not ok_no) and ok_pkg)
finally:
    if _saved_xsession is not None:
        fixtures.w(store.home(".xsessionrc"), _saved_xsession)
win.close()
svc.kill()
bus.kill()
print("timelang: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=appmod.page_workers())
