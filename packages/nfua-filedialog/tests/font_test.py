#!/usr/bin/env python3
"""The dialog's application font is the shell's "ui" font role (nfua_common.fonts), the way the
Explorer sets its own (widgets.ui_font), never a family named in the code (it was the library's
fixed crisp.FAMILY until 2026-11-26).

Cases, all with a private roles file / private xsettings file in throwaway HOMEs:
  1. in this process (offscreen): chooser.setup() gives the family of the roles file at 9 pt;
  2. a child started the way D-Bus starts the portal backend: a minimal environment (HOME,
     XDG_RUNTIME_DIR, the bus address; no DISPLAY, no PATH, no XDG_CONFIG_HOME): the role lookup
     answers before PyQt6.QtGui is even imported (no Qt font database before the QApplication),
     and setup() then sets that family;
  3. the same child with no roles file: the desktop's own font setting (the xsettings XML file of
     the HOME, no program started) gives the role, as on this PC.
The child gets the offscreen platform as its stand-in screen and a bus address that leads nowhere:
the live portal and the real session bus are never asked anything."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import fdwire                                        # noqa: E402  (library path)
fdwire.setup()
from nfua_common import testing                     # noqa: E402
from nfua_common.testing import offscreen           # noqa: E402
TMP = offscreen.setup(app="nfua-filedialog")
from nfua_common.testing.check import Checks         # noqa: E402
from nfua_common import fonts                       # noqa: E402

t = Checks("nfua-filedialog font")
ROOT = os.path.join(os.path.expanduser("~"), "font-test")
os.makedirs(ROOT, exist_ok=True)

# two installed families that are not the old fixed one, so the old code (crisp.FAMILY) fails
CANDIDATES = ("DejaVu Sans", "FreeSans", "Liberation Sans", "Noto Sans", "DejaVu Serif", "FreeSerif",
              "Liberation Serif", "Noto Serif")
OLD = "Arial"
PICK = [f for f in CANDIDATES if f != OLD and fonts.installed(f)][:2]
t.ok(len(PICK) == 2, "two installed families other than the old fixed one for the test", PICK)
FAM_FILE, FAM_DESK = (PICK + ["", ""])[:2]


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def roles_file(name, family):
    return write(os.path.join(ROOT, name, "font-roles.json"), json.dumps({"ui": family}))


# ------------------------------------------------------------------ 1. in this process
os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = roles_file("inproc", FAM_FILE)
fonts.refresh()
from PyQt6.QtWidgets import QApplication             # noqa: E402
app = QApplication(sys.argv[:1])
import chooser as CH                                 # noqa: E402
CH.setup(app)
t.eq(app.font().family(), FAM_FILE, "setup(): the application font is the ui role's family (roles file)")
t.eq(app.font().pointSizeF(), 9.0, "setup(): 9 pt, as before")
make = getattr(CH, "ui_font", None)
t.eq(make(9).family() if make else None, FAM_FILE, "chooser.ui_font follows the role")
src = open(os.path.join(HERE, "chooser.py"), encoding="utf-8").read()
t.ok("crisp.FAMILY" not in src and '"Arial"' not in src, "chooser.py names no font family")

# ------------------------------------------------------------------ 2. / 3. D-Bus style child
CHILD = r'''
import json, os, sys
sys.path.insert(0, %(here)r)
import fdwire
fdwire.setup()
from nfua_common import fonts
out = {"display": os.environ.get("DISPLAY"), "path": os.environ.get("PATH")}
out["lookup"] = fonts.family("ui")
out["how"] = fonts.resolve("ui")["how"]
out["qtgui_before_app"] = "PyQt6.QtGui" in sys.modules
from PyQt6.QtWidgets import QApplication
app = QApplication([sys.argv[0]])
import chooser as CH
CH.setup(app)
out["app_font"] = app.font().family()
sys.stdout.write("RESULT " + json.dumps(out) + "\n")
sys.stdout.flush()
os._exit(0)
''' % {"here": HERE}
child_py = write(os.path.join(ROOT, "child.py"), CHILD)


def run_child(name, extra):
    home = os.path.join(ROOT, name, "home")
    run = os.path.join(ROOT, name, "run")
    os.makedirs(home, exist_ok=True)
    os.makedirs(run, mode=0o700, exist_ok=True)
    env = {"HOME": home, "XDG_RUNTIME_DIR": run, "DBUS_SESSION_BUS_ADDRESS": offscreen.NO_BUS,
           "QT_QPA_PLATFORM": "offscreen",                # the stand-in screen (the portal has the real one)
           "NFUA_COMMON": fdwire.LIB, "NFUA_HARNESS": "1"}
    if os.environ.get("NFUA_FILEDIALOG_EXPLORER"):
        env["NFUA_FILEDIALOG_EXPLORER"] = os.environ["NFUA_FILEDIALOG_EXPLORER"]
    env.update(extra(home))
    try:
        r = subprocess.run(["/usr/bin/python3", child_py], env=env, capture_output=True, text=True,
                           timeout=60, cwd=home)
    except subprocess.TimeoutExpired:
        return {}, "timeout"
    for line in r.stdout.splitlines():
        if line.startswith("RESULT "):
            return json.loads(line[7:]), ""
    return {}, (r.stdout + r.stderr)[-1500:]


XSETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<channel name="xsettings" version="1.0">
  <property name="Gtk" type="empty">
    <property name="FontName" type="string" value="%s 10"/>
  </property>
</channel>
"""

for name, want, how, extra in (
        ("dbus-roles", FAM_FILE, "chosen",
         lambda home: {"NFUA_SHELL_FONT_ROLES_FILE": roles_file("dbus-roles", FAM_FILE)}),
        ("dbus-desktop", FAM_DESK, "chosen",
         lambda home: (write(os.path.join(home, ".config", "xfce4", "xfconf", "xfce-perchannel-xml",
                                          "xsettings.xml"), XSETTINGS % FAM_DESK), {})[1])):
    res, err = run_child(name, extra)
    t.ok(bool(res), "%s: the child answered" % name, err)
    if not res:
        continue
    t.eq((res["display"], res["path"]), (None, None), "%s: no DISPLAY, no PATH in the child" % name)
    t.eq(res["qtgui_before_app"], False, "%s: the role lookup needs no Qt (no font database before the QApplication)" % name)
    t.eq((res["lookup"], res["how"]), (want, how), "%s: the role lookup answers in the minimal environment" % name)
    t.eq(res["app_font"], want, "%s: setup() sets the role's family" % name)

testing.qt_exit(t)
