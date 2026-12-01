"""Dark / light mode: the light pass (NFUA_SHELL_THEME=light) and the live change of the theme
FILE while a window is open.  Never touches the real theme.json."""
import json
import os
import sys
import tempfile

shots = os.path.expanduser("~/.cache/nfua-paint-test/shots")
os.makedirs(shots, exist_ok=True)
PASS = sys.argv[1] if len(sys.argv) > 1 else "light"      # "light" (pinned) or "file" (live change)
_dir = tempfile.mkdtemp(prefix="paint-theme-")
_file = os.path.join(_dir, "theme.json")
if PASS == "light":
    os.environ["NFUA_SHELL_THEME"] = "light"       # the harness pins dark; this pass wants light
else:
    os.environ["NFUA_SHELL_THEME"] = ""            # no pin: the (throwaway) file decides
    os.environ["NFUA_SHELL_THEME_FILE"] = _file

import common  # noqa: E402
from common import app, check, pump, summary, window, noise  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
import ui  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common import theme  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402


def px(w, x, y):
    return QColor(w.grab().toImage().pixelColor(x, y)).name()


def flat(img):
    seen = set()
    for y in range(0, img.height(), 3):
        for x in range(0, img.width(), 3):
            seen.add(img.pixel(x, y))
            if len(seen) > 8:
                return False
    return True


if PASS == "light":
    w = window(noise(300, 200))
    check("light: mode is light", ui.MODE == "light" and theme.mode("apps") == "light")
    t = ui.T
    for fg, bg in (("text", "title"), ("dim", "title"), ("text", "deep"), ("text", "dialog"), ("text", "field"),
                   ("text", "hover"), ("text", "checked"), ("text", "press"), ("text", "btn"), ("text", "menu_bg"),
                   ("text", "menu_sel"), ("text", "list_sel"), ("dim", "dialog"), ("link", "dialog"),
                   ("dis", "title"), ("dis", "menu_bg"), ("header_text", "dialog"), ("placeholder", "field")):
        r = theme.contrast(t[fg], t[bg])
        check(f"light contrast {fg}/{bg} >= 4.5 ({r:.1f})", r >= 4.5)
    check("light: palette window is light", ui.make_palette("light").color(ui.QPalette.ColorRole.Window).lightness() > 200)
    img = w.grab().toImage()
    check("light: window picture is not one flat colour", not flat(img))
    check("light: bars are light", ui.C_TITLE.lightness() > 200 and ui.C_BG.lightness() > 150)
    check("light: window toolbar pixel is light", QColor(img.pixelColor(img.width() // 2, 4)).lightness() > 200,
          px(w, img.width() // 2, 4))
    check("light: --status says light", json.loads(os.popen("NFUA_SHELL_THEME=light python3 paint.py --status").read())
          .get("theme") == "light")
    check("light: picture colours untouched", ui.PAIRS["snap"][0] == ui.PAIRS["snap"][1])
    shots = os.path.expanduser("~/.cache/nfua-paint-test/shots")
    os.makedirs(shots, exist_ok=True)
    img.save(os.path.join(shots, "theme-light.png"))
    w.close()

else:
    w = window(noise(300, 200))
    from PyQt6.QtTest import QTest  # noqa: E402


    def write(d):
        tmp = _file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f)
        os.replace(tmp, _file)


    def wait_for(mode):
        for _ in range(80):
            QTest.qWait(30)
            pump(2)
            if ui.MODE == mode:
                break
        pump(5)


    write({"apps": "dark", "shell": "light"})
    wait_for("dark")
    check("file: dark from the file", ui.MODE == "dark" and ui.C_TITLE.name() == "#2b2b2b")
    w.set_tool("rect") if hasattr(w, "set_tool") else None
    zoom, tool = w.view.zoom, getattr(w, "tool_name", None)
    dark_img = w.grab().toImage()
    dark_img.save(os.path.join(shots, "theme-dark.png"))
    write({"apps": "light", "shell": "dark"})
    wait_for("light")
    check("file: window followed to light", ui.MODE == "light" and ui.C_TITLE.name() == "#f5f6f7")
    light_img = w.grab().toImage()
    check("file: picture changed", light_img != dark_img and not flat(light_img))
    check("file: state kept (zoom, tool)", w.view.zoom == zoom and getattr(w, "tool_name", None) == tool)
    check("file: canvas surroundings repainted", ui.C_BG.name() == "#d0d0d0")
    write({"apps": "dark"})
    wait_for("dark")
    check("file: and back to dark", ui.MODE == "dark")
    w.close()
qt_exit(summary("theme " + PASS))
