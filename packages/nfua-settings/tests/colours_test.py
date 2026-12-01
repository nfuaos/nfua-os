#!/usr/bin/env python3
"""Personalisation > Colours, "Choose your color" (colourspage.py) on a private screen with a
sandbox HOME (run by tests/all.sh). The harness pins the mode to dark; this test takes the pin
off for ITS process and works on the theme file of the sandbox config folder only: the real
~/.config/nfua/shell/theme.json is never read or written."""
import json
import os
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
REALS = [os.path.join(__import__("pwd").getpwuid(os.getuid()).pw_dir, ".config", *d, "theme.json") for d in (("nfua", "shell"), ("win10shell",))]
REAL = REALS[0]
real_before = [os.stat(p).st_mtime_ns if os.path.exists(p) else None for p in REALS]
os.environ["NFUA_SHELL_THEME"] = ""                 # no pin here: the file decides
os.environ.pop("NFUA_SHELL_THEME_FILE", None)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402

fixtures.seed_hooks(W)
fixtures.w(W + "/bin/xfconf-query", '#!/bin/sh\necho "xfconf-query $*" >> "$NFUA_SETTINGS_CALLS"\nexit 0\n', 0o755)
fixtures.w(W + "/bin/gsettings", '#!/bin/sh\necho "gsettings $*" >> "$NFUA_SETTINGS_CALLS"\nexit 0\n', 0o755)
import tidy  # noqa: E402
tidy.set_details(True)      # these checks read the "Saved." / "Stored in" lines (Show technical details on)
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

import app as appmod  # noqa: E402
import colourspage  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
from nfua_common import theme  # noqa: E402

FILE = theme.mode_file()
assert FILE.startswith(W + "/") and FILE not in REALS, FILE
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def pump(ms=60):
    QTest.qWait(ms)


def click(widget):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(8, widget.height() // 2))
    pump()


def choose(w, data):
    w.choice.setCurrentIndex(w.choice.findData(data))
    w.choice.activated.emit(w.choice.currentIndex())
    pump()


def on_disk():
    with open(FILE) as f:
        return json.load(f)


def calls():
    try:
        return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
    except OSError:
        return []


def page():
    win.open_page("background")
    pump(30)
    win.open_page("colours")
    pump(30)
    return win.widget_for("colour-mode").control


def state(w):
    return (w.choice.currentData(), w.custom.isVisible(),
            "light" if w.radios["shell", "light"].isChecked() else "dark",
            "light" if w.radios["apps", "light"].isChecked() else "dark")


def px(w, x, y):
    return w.preview.grab().toImage().pixelColor(int(x * w.preview.devicePixelRatioF()),
                                                 int(y * w.preview.devicePixelRatioF())).name()


def shot(name):
    os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
    win.grab().save(os.path.join(ROOT, "shots", name + ".png"))


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.show_first()
QTest.qWaitForWindowExposed(win)

# ---------------------------------------------------------------- the page and its names
p = reg.find("colours")
check("page colours under Personalisation, with Windows' deep links", p is not None and p.category.id == "personalisation"
      and reg.find("ms-settings:colors") is p and reg.find("personalization-colors") is p)
first = p.build()[0]
check("the mode choice is the first thing on the page", first.kind == "custom" and first.key == "colour-mode"
      and first.label == "Choose your colour")
for words in ("dark mode", "light mode", "theme", "choose your color", "default app mode"):
    check("the search box finds the page by %r" % words, any(h[0].id == "colours" for h in reg.search(words)), words)
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--list-pages", "--json"], capture_output=True, text=True,
                   timeout=20)
entry = [e for e in json.loads(r.stdout) if e["name"] == "colours"]
check("--list-pages --json has the page with dark, light, theme, color, mode", len(entry) == 1 and
      {"dark", "light", "theme", "color", "mode", "custom", "windows"} <= set(entry[0]["keywords"].split())
      and entry[0]["group"] == "Personalisation" and "colors" in entry[0]["aliases"], str(entry)[:300])

# ---------------------------------------------------------------- no file: dark for both, nothing created
check("no theme file at the start", not os.path.exists(FILE))
w = page()
check("no file: Dark is shown, the two separate choices are hidden", state(w)[:2] == ("dark", False), str(state(w)))
check("no file: both radio pairs stand on Dark", state(w)[2:] == ("dark", "dark"))
check("no file: the page says that nothing is chosen yet", "Nothing is chosen yet" in w.state_line.text(), w.state_line.text())
check("the three choices are Light, Dark, Custom", [w.choice.itemText(i) for i in range(w.choice.count())] ==
      ["Light", "Dark", "Custom"])
check("where it is stored is a tooltip (no developer line on the page): the file and the two keys",
      not w.stored.isVisible() and store.tilde(FILE) in w.choice.toolTip() and '"shell"' in w.choice.toolTip()
      and '"apps"' in w.choice.toolTip(), w.choice.toolTip())
check("the preview is dark: window, navigation pane, taskbar", (px(w, 300, 60), px(w, 160, 100), px(w, 200, 190)) ==
      (theme.named("dark")["window"], theme.named("dark")["pane"], theme.named("dark")["pane"]),
      str((px(w, 300, 60), px(w, 160, 100), px(w, 200, 190))))
shot("colours-mode-default")
choose(w, "dark")
check("choosing Dark when nothing says otherwise writes nothing", not os.path.exists(FILE) and w.message.text() == "")
w = page()
pump(300)
check("showing the page, leaving it and coming back creates no file", not os.path.exists(FILE))
check("the mode in force without a file is dark for both", theme.mode("apps") == "dark" and theme.mode("shell") == "dark")

# ---------------------------------------------------------------- Custom
choose(w, "custom")
check("Custom shows the two choices and writes nothing", state(w) == ("custom", True, "dark", "dark")
      and not os.path.exists(FILE), str(state(w)))
labels = [x.text() for x in w.custom.findChildren(type(w.state_line))]
check("the two choices in plain words", "Choose your default shell mode" in labels
      and "Choose your default app mode" in labels, str(labels))
check("Custom stays chosen when the page is opened again", state(page()) == ("custom", True, "dark", "dark"))
w = page()
n_calls = len(calls())
click(w.radios["shell", "light"])
check("Windows mode Light: only the key shell is written", on_disk() == {"shell": "light"} and w.message.text() == "Saved.",
      "%s %s" % (on_disk(), w.message.text()))
check("shell mode change alone leaves GTK theme untouched",
      not any(c.startswith(("xfconf-query ", "gsettings ")) for c in calls()[n_calls:]), str(calls()[n_calls:]))
check("in force: shell light, apps dark", (theme.mode("shell"), theme.mode("apps")) == ("light", "dark"))
check("the page shows Custom with Light / Dark", state(w) == ("custom", True, "light", "dark"), str(state(w)))
check("the preview: light taskbar and Start menu, dark window", (px(w, 200, 190), px(w, 60, 90), px(w, 300, 60)) ==
      (theme.named("light")["pane"], theme.named("light")["window"], theme.named("dark")["window"]),
      str((px(w, 200, 190), px(w, 60, 90), px(w, 300, 60))))
n_calls = len(calls())
click(w.radios["apps", "light"])
check("app mode Light updates GTK theme (Arc) and color-scheme (default)",
      "xfconf-query -c xsettings -p /Net/ThemeName -n -t string -s Arc" in calls()[n_calls:]
      and "gsettings set org.gnome.desktop.interface color-scheme default" in calls()[n_calls:], str(calls()[n_calls:]))
click(w.radios["shell", "dark"])
check("app mode Light, Windows mode Dark", on_disk() == {"shell": "dark", "apps": "light"}
      and state(w) == ("custom", True, "dark", "light"), "%s %s" % (on_disk(), state(w)))
shot("colours-mode-custom")
check("the preview: dark taskbar, light window with dark text", (px(w, 200, 190), px(w, 300, 60)) ==
      (theme.named("dark")["pane"], theme.named("light")["window"]) and
      theme.contrast(theme.named("light")["text"], theme.named("light")["window"]) >= 4.5)

# ---------------------------------------------------------------- Light / Dark = both keys
choose(w, "light")
check("Light: both keys light, the two choices go away", on_disk() == {"shell": "light", "apps": "light"}
      and state(w) == ("light", False, "light", "light") and w.message.text() == "Saved.", "%s %s" % (on_disk(), state(w)))
shot("colours-mode-light")
n_calls = len(calls())
choose(w, "dark")
check("Dark updates GTK theme (Arc-Dark) and color-scheme (prefer-dark)",
      "xfconf-query -c xsettings -p /Net/ThemeName -n -t string -s Arc-Dark" in calls()[n_calls:]
      and "gsettings set org.gnome.desktop.interface color-scheme prefer-dark" in calls()[n_calls:], str(calls()[n_calls:]))
check("Dark: both keys dark, the file stays (it is not deleted)", on_disk() == {"shell": "dark", "apps": "dark"}
      and state(w) == ("dark", False, "dark", "dark") and w.state_line.text() == "", "%s %s" % (on_disk(), w.state_line.text()))
n = os.stat(FILE).st_mtime_ns
choose(w, "dark")
check("choosing what the file says already does not rewrite it", os.stat(FILE).st_mtime_ns == n and w.message.text() == "")
log = open(store.LOG_FILE()).read() if os.path.exists(store.LOG_FILE()) else ""
check("every change is in the change log, with old and new value", log.count("shell colour mode") == 5
      and "'apps=light shell=light' -> 'apps=dark shell=dark'" in log and FILE in log, log[-400:])

# ---------------------------------------------------------------- the file changed elsewhere; other keys are kept
store.atomic_write(FILE, json.dumps({"apps": "light", "shell": "dark", "accent": "#ff0000", "later": [1, 2]}))
QTest.qWait(600)
check("a change of the file from outside shows on the open page at once", state(w) == ("custom", True, "dark", "light"),
      str(state(w)))
choose(w, "light")
check("keys this page does not know are kept", on_disk() == {"apps": "light", "shell": "light", "accent": "#ff0000",
                                                             "later": [1, 2]}, str(on_disk()))
store.atomic_write(FILE, json.dumps({"apps": "pink", "accent": "#ff0000"}))
QTest.qWait(600)
check("a value the contract does not know counts as dark, and the page says so", state(w)[0] == "dark"
      and "counts as dark" in w.state_line.text() and theme.mode("apps") == "dark", "%s %s" % (state(w), w.state_line.text()))
store.atomic_write(FILE, "{ this is not json")
QTest.qWait(600)
check("a broken file: dark, no crash", state(w)[0] == "dark" and theme.mode("shell") == "dark", str(state(w)))
choose(w, "light")
check("a broken file is replaced by the choice", on_disk() == {"apps": "light", "shell": "light"}, open(FILE).read()[:200])

# ---------------------------------------------------------------- the pin of the test harness
os.environ["NFUA_SHELL_THEME"] = "light:dark"            # apps:shell
w = page()
check("under a test pin the page shows the pinned modes and names the pin",
      state(w) == ("custom", True, "dark", "light") and "NFUA_SHELL_THEME" in w.state_line.text()
      and theme.mode("apps") == "light", "%s %s" % (state(w), w.state_line.text()))
os.environ["NFUA_SHELL_THEME"] = ""
theme.set_mode(apps="dark", shell="dark")

# ---------------------------------------------------------------- the rest of the page is as before
check("the apps' own mode settings are still on the page", win.widget_for("tm.themeMode") is not None
      and win.widget_for("np.theme") is not None and win.widget_for("colours.start") is not None)
colourspage._STATE["custom"] = False

# ---------------------------------------------------------------- G8: an automation session only reads the mode
disk = open(FILE).read()
os.environ["CLAUDECODE"] = "1"
try:
    w = page()
    check("from an automation session: the mode is shown, the choice and the radio buttons are greyed with the reason",
          not w.choice.isEnabled() and not any(r.isEnabled() for r in w.radios.values())
          and "automation session" in w.message.text() and w.choice.currentData() == "dark", w.message.text())
    w._chosen("light")
    w._write(apps="light")
    check("... a choice asked anyway writes nothing", open(FILE).read() == disk and theme.mode("apps") == "dark"
          and "automation session" in w.message.text())
finally:
    os.environ.pop("CLAUDECODE", None)
w = page()
check("back on the desktop: the choice works again", w.choice.isEnabled() and colourspage.gate() is None)
check("only the sandbox file was used; the real theme file is untouched",
      [os.stat(p).st_mtime_ns if os.path.exists(p) else None for p in REALS] == real_before)
win.close()
pump(100)
print("colours: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
from nfua_common.qt import leave  # noqa: E402
leave.leave(1 if fails else 0)
