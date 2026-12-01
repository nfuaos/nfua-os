"""Dark / light mode: the look follows ~/.config/nfua/shell/theme.json (key "apps"); View > Theme pins it.

Run on a hidden screen (it saves two pictures of the window):
    nfua_hidden --app nfua-notepad --dpi 192 --no-wm -- python3 tests/test_theme.py
Pass 1: NFUA_SHELL_THEME=light pinned by the harness; pass 2: the FILE changes while a window is open.
Never touches the real theme.json (NFUA_SHELL_THEME_FILE in the sandbox).
"""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

SB = C.fresh_dir("theme")
THEME_FILE = os.path.join(SB, "theme.json")
os.environ["NFUA_SHELL_THEME"] = ""                      # the FILE decides in this test
os.environ["NFUA_SHELL_THEME_FILE"] = THEME_FILE
os.environ["NFUA_NOTEPAD_SETTINGS"] = os.path.join(SB, "settings.json")
os.environ["NFUA_NOTEPAD_SESSIONS"] = os.path.join(SB, "sessions")
os.environ["NFUA_NOTEPAD_RUNDIR"] = os.path.join(SB, "run")
os.environ["QT_SCREEN_SCALE_FACTORS"] = "2"
os.environ["DISPLAY"] = C.display()
os.environ["QT_QPA_PLATFORM"] = "xcb"
PICS = os.environ.get("NFUA_THEME_PICS") or SB

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication

import editor as E
import notepad as N
from nfua_common import testing, theme as TH

FAIL = []
PASSED = [0]


def check(cond, msg):
    if cond:
        PASSED[0] += 1
    else:
        FAIL.append(msg)
        print("FAIL:", msg)


def write_theme(mode):
    os.makedirs(os.path.dirname(THEME_FILE), exist_ok=True)
    with open(THEME_FILE + ".tmp", "w") as f:
        json.dump({"apps": mode, "shell": mode}, f)
    os.replace(THEME_FILE + ".tmp", THEME_FILE)       # atomic, like the Settings app


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        if until and until():
            return True
        time.sleep(0.02)
    return until() if until else True


def hexof(q):
    return "#%02x%02x%02x" % (q.red(), q.green(), q.blue())


def pic_stats(w, name):
    img = w.grab().toImage()
    img.save(os.path.join(PICS, name))
    cols = set()
    for y in range(0, img.height(), 4):
        for x in range(0, img.width(), 4):
            cols.add(img.pixel(x, y))
    return img, len(cols)


def dominant(img):
    from collections import Counter
    c = Counter(img.pixel(x, y) for y in range(0, img.height(), 6) for x in range(0, img.width(), 6))
    v = c.most_common(1)[0][0]
    return "#%06x" % (v & 0xFFFFFF)


qa = QApplication(["np"])
write_theme("dark")
app = N.NotepadApp(qa)
app.follow = N.QMODE.follow(qa, app.restyle_all, which="apps", set_palette=False, pin=lambda: app.settings["theme"])
w = app.new_window(show=False)
w.resize(900, 520)
w.show()
w.ed.setFocus()
w.open_bytes(b"def f(x):\n    return x + 1  # text that has to stay\n" * 20)
pump(2.0)
w.ed.set_caret(2, 4) if hasattr(w.ed, "set_caret") else None

# ---- 1: dark, then the file says light: the open window follows at once ----------------------
check(w.ed.theme.dark and app.effective_dark(), "starts dark with theme.json = dark")
img_d, ncol_d = pic_stats(w, "notepad-dark.png")
check(ncol_d > 4, f"dark picture is not one flat colour ({ncol_d})")
text_before = w.ed.buf.full_text() if hasattr(w.ed.buf, "full_text") else None
caret_before = w.ed.caret_rect().topLeft().y() if hasattr(w.ed, "caret_rect") else None
cur_before = (w.ed.line_col())
sess_before = w._sess_entry
mod_before = w.ed.is_modified()
t0 = time.time()
write_theme("light")
ok = pump(3.0, lambda: not w.ed.theme.dark)
check(ok, "open window follows the file to light")
check(time.time() - t0 < 1.5, f"...within a moment ({time.time() - t0:.2f} s)")
pump(0.3)
img_l, ncol_l = pic_stats(w, "notepad-light.png")
check(ncol_l > 4, f"light picture is not one flat colour ({ncol_l})")
check(dominant(img_l) != dominant(img_d), "the picture really changed")
check((text_before is None or w.ed.buf.full_text() == text_before), "text kept")
check(w.ed.line_col() == cur_before, f"caret position kept {w.ed.line_col()} vs {cur_before}")
check(w._sess_entry == sess_before, "session state kept")
check(w.ed.is_modified() == mod_before, "modified flag unchanged by the switch")
th = w.ed.theme
check(TH.contrast(hexof(th.fg), hexof(th.bg)) >= 4.5, f"light editor text contrast {TH.contrast(hexof(th.fg), hexof(th.bg)):.1f}")
check(TH.contrast("#000000", hexof(qa.palette().window().color())) >= 4.5, "light window text contrast")
check(not app.windows[0].status.dark and not N.NPMenu.dark, "status bar and menus are light")

# ---- 2: back to dark ---------------------------------------------------------------------------
write_theme("dark")
check(pump(3.0, lambda: w.ed.theme.dark), "and back to dark")
check(w.ed.line_col() == cur_before, "caret kept after the second switch")

# ---- 3: View > Theme: a pin ignores the file, Follow takes it up again ------------------------------
w.set_theme("light")
check(not w.ed.theme.dark and w.a_theme["light"].isChecked(), "pinned Light while the file says dark")
write_theme("light"); write_theme("dark")
pump(0.6)
check(not w.ed.theme.dark, "a pinned look ignores a change of the file")
check(app.settings["theme"] == "light", "pin stored in the settings")
w.set_theme("follow")
check(w.ed.theme.dark and w.a_theme["follow"].isChecked(), "Follow the Shell takes the file's mode again")
w.set_theme("dark")
write_theme("light")
pump(0.6)
check(w.ed.theme.dark, "pinned Dark stays dark while the file says light")
w.set_theme("follow")
check(pump(2.0, lambda: not w.ed.theme.dark), "follow again: light")

# ---- 4: the old key "dark" ---------------------------------------------------------------------
def cli(*a):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    env.pop("DISPLAY", None)
    return subprocess.run([sys.executable, os.path.join(C.ROOT, "notepad.py"), *a], env=env,
                          capture_output=True, text=True, timeout=30)


r = cli("--status")
st = json.loads(r.stdout)
check(st.get("theme") == "light" and st.get("theme_which") == "apps", f"--status theme fields {st.get('theme')} {st.get('theme_which')}")
check(st.get("theme_setting") == "follow" and st["settings"]["theme"] == "follow" and "dark" in st["settings"], "--status settings theme/dark")
cli("--set", "dark=true")
check(json.loads(cli("--get", "theme").stdout) == "dark", "--set dark=true pins dark")
st = json.loads(cli("--status").stdout)
check(st.get("theme") == "dark" and st.get("theme_setting") == "dark", "--status shows the pin")
cli("--set", "dark=false")
check(json.loads(cli("--get", "theme").stdout) == "follow", "--set dark=false = follow")
check(cli("--set", "theme=blue").returncode == 2, "bad theme value refused")

# ---- 5: the old file: "dark": true pins, "dark": false does not -----------------------------------
for raw, want in (({"dark": True}, "dark"), ({"dark": False}, "follow"), ({}, "follow"),
                  ({"dark": True, "theme": "light"}, "light"), ({"theme": "nonsense"}, "follow")):
    with open(os.environ["NFUA_NOTEPAD_SETTINGS"], "w") as f:
        json.dump(raw, f)
    check(N.Settings()["theme"] == want, f"old settings {raw} -> theme {want}")

w.setProperty("x", 1)
w._force_close = True
w.close()
print(f"theme: {PASSED[0]} checks passed, {len(FAIL)} failed; pictures in {PICS}")
testing.qt_exit(1 if FAIL else 0)
