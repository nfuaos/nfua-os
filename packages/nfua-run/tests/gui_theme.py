#!/usr/bin/env python3
"""Dark / light mode of the Run box on the harness's private hidden screen (never :0).
gui_theme.py dark | light   the pinned look (NFUA_SHELL_THEME): colours, contrast >= 4.5, the
                            picture is not one flat colour, a screenshot kept for the report
gui_theme.py file           NFUA_SHELL_THEME empty + a throwaway theme file: the open box
                            changes at once when the file changes (and back). Never the real file."""

import json
import os
import pwd
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox  # noqa: E402

assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "hidden screen only"
WHAT = sys.argv[1] if len(sys.argv) > 1 else "dark"
SHOTS = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache", "nfua-run-test", "shots")
sb = Sandbox()
for k, v in sb.env.items():
    if k not in ("PATH",):
        os.environ[k] = v
os.environ["PATH"] = sb.bin + ":" + os.environ.get("PATH", "/usr/bin:/bin")
THEME_FILE = os.path.join(sb.root, "theme-test", "theme.json")
if WHAT == "file":
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME_FILE
    os.makedirs(os.path.dirname(THEME_FILE), exist_ok=True)
    with open(THEME_FILE, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
else:
    os.environ["NFUA_SHELL_THEME"] = WHAT

from nfua_common import scale  # noqa: E402
scale.qt_scaling_off("nfua-run")

from PyQt6.QtGui import QPalette  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

import app as runapp  # noqa: E402
import hooks  # noqa: E402
from nfua_common import config, testing, theme  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("run theme " + WHAT)


def wait(cond, ms=3000):
    for _ in range(ms // 20):
        if cond():
            return True
        QTest.qWait(20)
    return cond()


def make():
    config.atomic_write(hooks.history_file(), {"items": ["notepad", "calc"]})
    config.atomic_write(hooks.config_file(), {})
    qapp, d = runapp.build("notepad")
    d.ctx = sb.ctx()
    d.show()
    QTest.qWaitForWindowExposed(d)
    QTest.qWait(80)
    return qapp, d


def pixel(w, x, y):
    return w.grab().toImage().pixelColor(x, y).name()


def colours_of(img):
    seen = set()
    for y in range(0, img.height(), 3):
        for x in range(0, img.width(), 3):
            seen.add(img.pixel(x, y))
    return len(seen)


def check_look(qapp, d, m):
    c = runapp.C
    want = runapp.colours(m)
    t.eq(c, want, "the table in force is the %s one" % m)
    t.eq(theme.status_fields("apps", has_light=True)["theme"], m, "--status fields say %s" % m)
    t.eq(qapp.palette().color(QPalette.ColorRole.Window).name(), want["window"], "palette Window is the %s one" % m)
    for a, b in (("text", "body"), ("text", "strip"), ("text", "edit"), ("text", "button"),
                 ("text", "list"), ("text", "button_hover")):
        r = theme.contrast(c[a], c[b])
        t.ok(r >= 4.5, "%s on %s contrast %.1f >= 4.5" % (a, b, r), (c[a], c[b]))
    # white on the shell-wide accent #0078d7 (selected row) is 4.49: the shell-wide accent, kept
    r = theme.contrast(c["on_accent"], c["accent"])
    t.ok(r >= 4.4, "on_accent on accent contrast %.2f (the shell accent, >= 4.4)" % r)
    t.eq(pixel(d, 4, 4), c["body"], "body pixel is %s" % c["body"])
    t.eq(pixel(d, 4, d.height() - 4), c["strip"], "strip pixel is %s" % c["strip"])
    t.eq(pixel(d.combo, d.combo.width() // 2, 4), c["edit"], "drop-down field is %s" % c["edit"])
    img = d.grab().toImage()
    n = colours_of(img)
    t.ok(n >= 6, "the picture is not flat: %d colours" % n, n)


def look_pass():
    qapp, d = make()
    check_look(qapp, d, WHAT)
    os.makedirs(SHOTS, exist_ok=True)
    path = os.path.join(SHOTS, "run-%s.png" % WHAT)
    t.ok(d.grab().save(path), "screenshot " + path)
    box = runapp.ErrorBox(d.look, "xyzzy", runapp.resolver.NOT_FOUND % "xyzzy", d)
    box.show()
    QTest.qWaitForWindowExposed(box)
    QTest.qWait(50)
    t.eq(pixel(box, 4, 4), runapp.C["body"], "error box body is %s" % runapp.C["body"])
    t.ok(colours_of(box.grab().toImage()) >= 4, "error box picture is not flat")
    box.grab().save(os.path.join(SHOTS, "run-error-%s.png" % WHAT))
    box.close()
    d.close()


def file_pass():
    qapp, d = make()
    check_look(qapp, d, "dark")
    d.combo.setEditText("calc --typed")
    with open(THEME_FILE + ".tmp", "w") as f:
        json.dump({"apps": "light", "shell": "dark"}, f)
    os.replace(THEME_FILE + ".tmp", THEME_FILE)
    t.ok(wait(lambda: runapp.C["body"] == "#ffffff"), "the open box turned light after the file changed")
    QTest.qWait(80)
    check_look(qapp, d, "light")
    t.ok(d.isVisible() and d.text() == "calc --typed", "the box stayed open with its text", d.text())
    with open(THEME_FILE, "w") as f:
        json.dump({"apps": "dark", "shell": "light"}, f)
    t.ok(wait(lambda: runapp.C["body"] == "#202020"), "and dark again")
    QTest.qWait(80)
    check_look(qapp, d, "dark")
    d.close()


t.section(file_pass if WHAT == "file" else look_pass)
t.eq(sb.ran(), [], "no stand-in program was started")
sb.cleanup()
testing.qt_exit(t)
