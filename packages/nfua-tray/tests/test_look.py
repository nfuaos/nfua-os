#!/usr/bin/env python3
"""The dark and the light look of the tray settings window (shell-wide dark / light mode, key
"shell"), offscreen: no screen, no session bus, a throwaway HOME, a theme file of its own.

    python3 tests/test_look.py [outdir]      pictures: <outdir>/tray-dark.png, tray-light.png

The window's data is a fixed stand-in (the real tray is never asked). Last line: N passed, M failed.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common"))
from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-tray")
THEME_FILE = os.path.join(TMP, "theme.json")
os.environ["NFUA_SHELL_THEME"] = ""                   # this test is about the FILE (its own, never the real one)
os.environ["NFUA_SHELL_THEME_FILE"] = THEME_FILE
OUT = os.path.realpath(sys.argv[1]) if len(sys.argv) > 1 else TMP
os.makedirs(OUT, exist_ok=True)

from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common import theme  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
import app as tray  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "   [%s]" % (detail,) if detail and not ok else ""), flush=True)


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def put(text):
    with open(THEME_FILE + ".tmp", "w") as f:
        f.write(text)
    os.replace(THEME_FILE + ".tmp", THEME_FILE)


def fake_collect(*_a):
    st = {"live": True, "backend": "nfua-taskbar", "hideNew": True, "shown": ["alpha"], "hidden": ["beta"],
          "extra": ["volume", "clock"], "kind": "taskbar", "known": []}
    apps = [{"id": n, "title": t, "sub": s, "icon": i, "icon_path": None, "desktop_icon": None, "desktop": None,
             "pixmap": None, "running": r, "active": True, "choice": c, "system": False}
            for n, t, s, i, r, c in (("alpha", "Alpha Terminal", "alpha.desktop", "utilities-terminal", True, "show"),
                                     ("beta", "Beta Calculator", "beta.desktop", "accessories-calculator", False, "notify"))]
    sysi = [{"id": n, "title": t, "sub": "", "icon": i, "system": True, "running": True, "active": True, "choice": c}
            for n, t, i, c in (("volume", "Volume", "audio-volume-high", "show"), ("clock", "Clock", "preferences-system-time", "off"))]
    return st, apps, sysi


def colours_of(img):
    seen = {}
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 2):
            c = img.pixelColor(x, y).name()
            seen[c] = seen.get(c, 0) + 1
    return seen


REAL_COLLECT = tray.collect


def wave_b2(qapp):
    """Wave B2: drag boxes never cut off, forget asks first, XEmbed icons count as running, no
    fixed font name / 2x ratio, the small screen (its own process)."""
    import subprocess
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QMouseEvent
    import traycore
    import tasktray
    # 1. many icons, a short window (the lists scroll): every row of both boxes is shown
    many = [{"id": "app%d" % i, "title": "App %d" % i, "sub": "", "icon": None, "icon_path": None, "desktop_icon": None,
             "desktop": None, "pixmap": None, "running": True, "active": True, "choice": "show" if i % 3 else "notify",
             "system": False} for i in range(40)]
    st, _a, sysi = fake_collect()
    few = many[:2]
    tray.collect = lambda *_x: (st, few, sysi)         # opened with two icons ...
    w = tray.Window(load=False)
    w.timer.stop()
    w.show()
    spin(1200)                                         # the library fits a new window into the screen once
    w.resize(900, 420)
    spin(200)
    tray.collect = lambda *_x: (st, many, sysi)        # ... then forty arrive, the window keeps its size
    w.reload()                                         # the boxes must grow to show every row
    spin(200)
    s = w.strips
    per = max(1, ((s.width() - 16) // 2 - 12) // s.CELL)
    bar = sum(1 for i in many if tray.on_bar(i))
    rows = -(-max(bar, len(many) - bar) // per)
    need = 24 + 12 + rows * s.CELL + 4
    check("drag boxes: %d icons in a short window, all %d rows shown (height %d >= %d)" % (len(many), rows, s.height(), need),
          s.height() >= need, (s.height(), need, s.minimumHeight()))
    w.resize(600, 420)                                 # narrower: more rows
    spin(200)
    per = max(1, ((s.width() - 16) // 2 - 12) // s.CELL)
    rows2 = -(-max(bar, len(many) - bar) // per)
    need2 = 24 + 12 + rows2 * s.CELL + 4
    check("... made narrower: still every row (%d rows, height %d >= %d)" % (rows2, s.height(), need2),
          rows2 > rows and s.height() >= need2, (rows2, s.height(), need2))
    src = open(os.path.join(os.path.dirname(HERE), "app.py")).read()
    check("drag boxes: no fixed height on them", "setFixedHeight" not in src.split("class Strips", 1)[1].split("class ChoicePopup", 1)[0])
    w.close()
    # 2. right-click on an app that is not running: asked first, No keeps it
    tray.collect = fake_collect
    w = tray.Window(load=False)
    w.timer.stop()
    w.show()
    spin(150)
    asked, gone = [], []
    w.app_list.forget.disconnect()
    w.app_list.forget.connect(gone.append)
    answer = [False]
    tray.confirm = lambda parent, title, text: (asked.append(text), answer[0])[1]
    lst = w.app_list
    i = next(n for n, it in enumerate(lst.items) if not it["running"])
    pos = QPointF(20, i * lst.ROW + lst.ROW / 2)

    def right_click():
        lst.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, QPointF(lst.mapToGlobal(pos.toPoint())),
                                          Qt.MouseButton.RightButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    right_click()
    check("forget: right-click asks first; No keeps the icon", len(asked) == 1 and not gone and "Beta Calculator" in asked[0],
          (asked, gone))
    answer[0] = True
    right_click()
    check("... Yes forgets it", gone == ["beta"], gone)
    w.close()
    # 3. an old-style (XEmbed) icon the taskbar hosts: running, with its entry's icon
    tray.collect = REAL_COLLECT
    os.makedirs(traycore.AUTOSTART, exist_ok=True)
    with open(os.path.join(traycore.AUTOSTART, "watch-stand-in.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Watch stand-in\nExec=/bin/true\nIcon=dialog-warning\n")
    cfg = traycore.load_config()
    cfg["apps"]["watch-stand-in"] = {"title": "watch-stand-in", "exe": "/bin/true", "first_seen": 1, "last_seen": 1}
    traycore.save_config(cfg)
    tasktray.running = lambda: True
    tasktray._dump = lambda: {"items": ["start", "tasks", "tray", "clock"], "available": ["tray", "clock"],
                              "tray": {"cfg_order": ["watch-stand-in"], "cfg_shown": ["watch-stand-in"],
                                       "new_icons": "overflow", "shown": ["watch-stand-in", "old-icon"], "hidden": [],
                                       "xembed": {"host": True, "icons": [{"id": "watch-stand-in", "title": "Watch"},
                                                                          {"id": "old-icon", "title": "Old icon"}]}}}
    stt = tasktray.state()
    check("taskbar state: the icons on the tray now, XEmbed ones included",
          stt.get("running") == ["watch-stand-in", "old-icon"] and set(stt.get("xembed") or {}) == {"watch-stand-in", "old-icon"},
          (stt.get("running"), stt.get("xembed")))
    _st, apps, _s = tray.collect(stt, {})
    row = {a["id"]: a for a in apps}
    r = row.get("watch-stand-in") or {}
    check("an XEmbed icon live in the tray (no StatusNotifier answer) is listed as running",
          r.get("running") is True and "not running" not in (r.get("sub") or ""), r)
    check("... with the icon of its own desktop entry (not a blank one)", r.get("desktop_icon") == "dialog-warning", r)
    o = row.get("old-icon") or {}
    check("... and one with no record yet gets its own row, running", o.get("running") is True and o.get("title") == "Old icon", o)
    # M-79: tasktray defaults new_icons to "bar" when omitted, and honors explicit "overflow"
    tasktray._dump = lambda: {"items": ["start", "tasks", "tray", "clock"], "available": ["tray", "clock"],
                              "tray": {"cfg_order": ["a"], "cfg_shown": ["a"], "shown": ["a"], "hidden": []}}
    check("M-79: omitted new_icons defaults to bar (hideNew is False)", tasktray.state()["hideNew"] is False, tasktray.state())
    tasktray._dump = lambda: {"items": ["start", "tasks", "tray", "clock"], "available": ["tray", "clock"],
                              "tray": {"cfg_order": ["a"], "cfg_shown": ["a"], "new_icons": "overflow", "shown": ["a"], "hidden": []}}
    check("M-79: explicit new_icons='overflow' sets hideNew=True", tasktray.state()["hideNew"] is True, tasktray.state())
    # 4. no fixed font name, no fixed 2x ratio
    import re
    hits = []
    for name in ("app.py", "crisp.py", "xfcetray.py", "traycore.py", "tasktray.py", "run.py"):
        text = open(os.path.join(os.path.dirname(HERE), name)).read()
        hits += ["%s: %s" % (name, m) for m in re.findall(r"\bArial\b|, 2\.0\)", text)]
    check("no fixed font name and no fixed 2x pixel ratio in the code", not hits, hits)
    check("the UI font comes from its role", tray.F_TEXT.family() == tray.fonts.family("ui"),
          (tray.F_TEXT.family(), tray.fonts.family("ui")))
    check("no third-party product name in the window's texts", "Autoruns" not in src)
    # 5. the small screen: own process
    r = subprocess.run([sys.executable, os.path.join(HERE, "place_small.py")], capture_output=True, text=True, timeout=60,
                       env={k: v for k, v in os.environ.items() if k not in ("QT_QPA_PLATFORM",)})
    lines = [l for l in r.stdout.splitlines() if l.startswith(("ok  ", "FAIL"))]
    for l in lines:
        check("1366 x 768: " + l[6:].strip(), l.startswith("ok  "))
    check("1366 x 768: the small-screen run ended cleanly", r.returncode == 0 and lines, (r.returncode, r.stderr[-300:]))


def main():
    tray.collect = fake_collect
    # the tables
    dark, light = tray.colours("dark"), tray.colours("light")
    check("every colour has a dark and a light value", set(dark) == set(light) == set(tray.LOOKS) and
          all(QColor(v).isValid() for t in (dark, light) for v in t.values()))
    old = {"bg": "#202020", "card": "#2b2b2b", "text": "#ffffff", "dim": "#a6a6a6", "dim2": "#6e6e6e", "line": "#3a3a3a",
           "hover": "#333333", "accent": "#0078d7", "drop": "#1a3d5c"}
    check("the dark values are the ones the window always had", all(dark[k] == v for k, v in old.items()),
          {k: dark[k] for k in old if dark[k] != old[k]})
    pairs = [(t, b) for t in ("text", "dim") for b in ("bg", "card", "hover", "field_hover", "popup_hover", "drop")]
    pairs += [("dim2", "card"), ("dim2", "bg"), ("on_accent", "accent"), ("knob", "bg"), ("field_edge_hover", "card")]
    low = [(t, b, round(theme.contrast(light[t], light[b]), 2)) for t, b in pairs if theme.contrast(light[t], light[b]) < 4.5]
    check("light: text and glyph colours contrast at least 4.5 with their backgrounds (%d pairs)" % len(pairs), not low, low)
    src = open(os.path.join(os.path.dirname(HERE), "app.py")).read()
    body = src.split("restyle()", 1)[1]
    import re
    check("no colour is written out below the table", not re.findall(r"#[0-9a-fA-F]{6}\b", body), re.findall(r"#[0-9a-fA-F]{6}\b", body)[:5])

    qapp = QApplication(sys.argv[:1])
    stop = qmode.follow(qapp, tray.restyle, which=tray.WHICH, set_palette=False, colours=tray.colours)
    w = tray.Window(load=False)
    w.timer.stop()
    w.show()
    spin(300)

    def look(table, mode, name):
        img = w.grab().toImage()
        img.save(os.path.join(OUT, name))
        seen = colours_of(img)
        back = max(seen, key=seen.get)
        best = max(seen, key=lambda c: theme.contrast(c, back))
        return (tray.MODE == mode and back == table["bg"] and len(seen) > 3 and theme.contrast(best, back) >= 4.5
                and table["text"] in seen and table["card"] in seen), (tray.MODE, back, best, len(seen))

    ok, d = look(dark, "dark", "tray-dark.png")
    check("no theme file: the dark window, as before the switch existed", ok, d)
    check("... no breeze icon-theme dependency; window icon and system/fallback glyphs render directly",
          "breeze" not in src and not w.windowIcon().isNull() and not w.windowIcon().pixmap(32, 32).isNull()
          and {(sz.width(), sz.height()) for sz in w.windowIcon().availableSizes()} >= {(s, s) for s in tray.APP_ICON_SIZES},
          [(sz.width(), sz.height()) for sz in w.windowIcon().availableSizes()])
    import tasktray
    import xfcetray
    sys_icons_dark = [tray.item_icon({"id": k, "icon": v[1], "system": True}, 32)
                      for d_ in (tasktray.SYSTEM_ICONS, xfcetray.SYSTEM_ICONS) for k, v in d_.items()]
    fallback_dark = tray.item_icon({"id": "unknown-no-theme", "icon": "nonexistent-icon-name",
                                    "desktop_icon": None, "system": False}, 32)
    check("... every system icon and generic app fallback renders non-empty in dark mode",
          all(not pm.isNull() and not pm.toImage().isNull() for pm in sys_icons_dark) and not fallback_dark.isNull())
    title, rows = w.title.text, len(w.app_list.items) if hasattr(w.app_list, "items") else None
    w.resize(700, 800)
    put(json.dumps({"apps": "dark", "shell": "light"}))
    spin(800)
    ok, d = look(light, "light", "tray-light.png")
    check("the file says light: the open window turns light at once", ok, d)
    sys_icons_light = [tray.item_icon({"id": k, "icon": v[1], "system": True}, 32)
                       for d_ in (tasktray.SYSTEM_ICONS, xfcetray.SYSTEM_ICONS) for k, v in d_.items()]
    fallback_light = tray.item_icon({"id": "unknown-no-theme", "icon": "nonexistent-icon-name",
                                     "desktop_icon": None, "system": False}, 32)
    check("... every system icon and generic fallback re-tints for light mode",
          all(not pm.isNull() for pm in sys_icons_light) and not fallback_light.isNull()
          and fallback_dark.toImage() != fallback_light.toImage())
    check("... and keeps its size and content", (w.width(), w.height()) == (700, 800) and w.title.text == title and
          (rows is None or len(w.app_list.items) == rows) and w.isVisible())
    put(json.dumps({"apps": "light", "shell": "dark"}))
    spin(800)
    ok, d = look(dark, "dark", "tray-dark-again.png")
    check("back to dark (the apps key does not matter to this window)", ok, d)
    put("not JSON")
    spin(600)
    check("a broken theme file means dark", tray.MODE == "dark", tray.MODE)
    from PyQt6.QtCore import QRect

    class Scr:                                         # a stand-in screen: only its free area matters
        def __init__(self, w, h):
            self.r = QRect(0, 0, w, h)

        def availableGeometry(self):
            return self.r
    check("first-run size: the 4K screen at 200 % (1920 x 1034 free) keeps 720 x 860",
          tray.fit_size(720, 860, Scr(1920, 1034)) == (720, 860), tray.fit_size(720, 860, Scr(1920, 1034)))
    check("... a 1080p screen at 100 % (1920 x 1040) keeps it too",
          tray.fit_size(720, 860, Scr(1920, 1040)) == (720, 860))
    check("... a 1366 x 728 laptop: fitted into 90 % (720 x 655)",
          tray.fit_size(720, 860, Scr(1366, 728)) == (720, 655), tray.fit_size(720, 860, Scr(1366, 728)))
    check("... a 1280 x 720 screen at 150 % (853 x 450 free): 720 x 405",
          tray.fit_size(720, 860, Scr(853, 450)) == (720, 405), tray.fit_size(720, 860, Scr(853, 450)))
    stop()
    w.close()
    wave_b2(qapp)
    print("\n%d passed, %d failed" % (passed, failed))
    print("pictures: %s" % OUT)
    sys.stdout.flush()
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
