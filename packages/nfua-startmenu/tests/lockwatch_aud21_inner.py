#!/usr/bin/env python3
"""Regression tests for LockWatch integration and AUD-21 (clean NFUA menu & .directory files).

Runs inside `nfua_hidden` (private Xvfb, private D-Bus session bus, throwaway HOME).
    python3 tests/lockwatch_aud21_inner.py /path/to/nfua-startmenu.py
"""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import time

from PyQt6.QtCore import QPoint, QTimer
from PyQt6.QtWidgets import QApplication

PY = os.path.realpath(sys.argv[1])
ROOT = os.path.dirname(PY)
from nfua_common import instance, lockwatch  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("startmenu lockwatch + AUD-21")


def spin(app, sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_until(app, pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


# ---- AUD-21: menus/startmenu.menu & menus/directories/nfua-*.directory
def check_aud21():
    mdir = os.path.join(ROOT, "menus")
    ddir = os.path.join(mdir, "directories")
    dfiles = sorted(os.listdir(ddir))
    t.ok(bool(dfiles) and all(f.startswith("nfua-") and f.endswith(".directory") for f in dfiles),
         "AUD-21: all menus/directories/*.directory files start with nfua-", dfiles)
    want_dirs = {
        "nfua-accessories.directory",
        "nfua-administrative-tools.directory",
        "nfua-development.directory",
        "nfua-education.directory",
        "nfua-games.directory",
        "nfua-graphics.directory",
        "nfua-internet.directory",
        "nfua-links.directory",
        "nfua-multimedia.directory",
        "nfua-office.directory",
        "nfua-science.directory",
        "nfua-settings.directory",
        "nfua-system.directory",
        "nfua-system-category.directory",
        "nfua-utilities.directory",
        "nfua-unknown.directory",
        "nfua-applications.directory",
    }
    t.ok(want_dirs <= set(dfiles), "AUD-21: all expected NFUA category .directory files exist", sorted(want_dirs - set(dfiles)))

    bad_pat = re.compile(r"(kf5|kde|suse|yast|kmenuedit)", re.I)
    bad_hits = []
    for base, _dirs, names in os.walk(mdir):
        for fn in names:
            if bad_pat.search(fn):
                bad_hits.append(fn)
            p = os.path.join(base, fn)
            with open(p, encoding="utf-8") as f:
                for ln, line in enumerate(f, 1):
                    if bad_pat.search(line):
                        bad_hits.append(f"{fn}:{ln}:{line.strip()}")
    t.eq(bad_hits, [], "AUD-21: zero legacy desktop-suite references anywhere under menus/")

    missing_i18n = []
    for fn in dfiles:
        txt = open(os.path.join(ddir, fn), encoding="utf-8").read()
        if "Name=" not in txt or "Name[uk]=" not in txt:
            missing_i18n.append(fn)
    t.eq(missing_i18n, [], "AUD-21: every .directory file has Name= and Name[uk]=")

    # Create temporary desktop files in XDG_DATA_HOME/applications covering every standard XDG category
    apps_dir = os.path.join(os.environ["XDG_DATA_HOME"], "applications")
    os.makedirs(apps_dir, exist_ok=True)
    standin = {
        "nfua-test-acc.desktop": ("Test Acc", "Accessories;"),
        "nfua-test-dev.desktop": ("Test Dev", "Development;"),
        "nfua-test-edu.desktop": ("Test Edu", "Education;"),
        "nfua-test-game.desktop": ("Test Game", "Game;"),
        "nfua-test-gfx.desktop": ("Test Gfx", "Graphics;"),
        "nfua-test-net.desktop": ("Test Net", "Network;"),
        "nfua-test-av.desktop": ("Test AV", "AudioVideo;"),
        "nfua-test-off.desktop": ("Test Off", "Office;"),
        "nfua-test-sci.desktop": ("Test Sci", "Science;"),
        "nfua-test-set.desktop": ("Test Set", "Settings;"),
        "nfua-test-sys.desktop": ("Test Sys", "System;"),
        "nfua-test-util.desktop": ("Test Util", "Utility;"),
        "nfua-test-adm.desktop": ("Test Adm", "System;X-NFUA-AdministrativeTools;"),
        "nfua-test-nsys.desktop": ("Test NSys", "System;X-NFUA-System;"),
    }
    created = []
    try:
        for fid, (nm, cats) in standin.items():
            p = os.path.join(apps_dir, fid)
            with open(p, "w", encoding="utf-8") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName={nm}\nExec=true\nCategories={cats}\n")
            created.append(p)
        spec = importlib.util.spec_from_file_location("w7_aud21", PY)
        w7 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(w7)
        w7.set_look("dark")
        app = QApplication.instance() or QApplication(sys.argv[:1])
        menu = w7.StartMenu()
        cats = menu.menu_categories()
        t.ok(cats is not None, "AUD-21: StartMenu.menu_categories() parses cleanly")
        folder_names = {name for name, _ic, _sub, _apps in cats[0]} if cats else set()
        want_folders = {
            "Accessories", "Development", "Education", "Games", "Graphics", "Internet",
            "Multimedia", "Office", "Science", "Settings", "System", "Utilities",
            "NFUA Administrative Tools", "NFUA System", "NFUA OS Links",
        }
        t.ok(want_folders <= folder_names, "AUD-21: menu_categories() yields all standard + NFUA folders",
             sorted(want_folders - folder_names))
        t.ok("Help" not in folder_names, "AUD-21: Help category removed from menu_categories()", sorted(folder_names))
        t.ok(w7.category_icon("Accessories") == "catslot:utilities", "AUD-21: Accessories maps to utilities category icon")
        menu.close()
        menu.deleteLater()
        app.processEvents()
        return w7, app
    finally:
        for p in created:
            try:
                os.remove(p)
            except OSError:
                pass


# ---- LockWatch integration: direct widget + daemon socket
def check_lockwatch(w7, app):
    # Ensure unlocked initially
    os.environ["NFUA_LOCK_STATE"] = "0"
    menu = w7.StartMenu()
    menu.start_lockwatch(env=dict(os.environ, NFUA_LOCK_STATE="0"))
    t.ok(menu.lockwatch.wait_ready(timeout=3.0), "LockWatch ready in StartMenu")

    try:
        # 1) Open menu + open a SubMenu + open ControlPanelFlyout, then emit Locking on session bus
        t.eq(menu.popup(), True, "popup() opens while unlocked")
        app.processEvents()
        t.ok(menu.isVisible(), "StartMenu visible after popup()")

        sub = w7.SubMenu(menu)
        sub.addAction("Item 1")
        sub.popup(menu.mapToGlobal(QPoint(10, 10)))
        app.processEvents()
        t.ok(sub.isVisible(), "SubMenu visible before lock signal")

        subprocess.run(
            ["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
             "--signal", "io.github.nfuaos.LockScreen.Locking"],
            check=True, capture_output=True, timeout=5,
        )
        closed = wait_until(app, lambda: not menu.isVisible() and not sub.isVisible() and QApplication.activePopupWidget() is None)
        t.ok(closed, "LockScreen.Locking signal closes StartMenu, SubMenu, and activePopupWidget")
        t.ok(menu.lockwatch.locked is True, "LockWatch.locked is True after Locking signal")

        # 2) popup(), open_for_drag(), toggle() refuse while lockwatch.locked
        t.eq(menu.popup(), False, "popup() returns False while lockwatch.locked")
        t.ok(not menu.isVisible(), "StartMenu stays hidden on locked popup()")
        t.eq(menu.open_for_drag(), False, "open_for_drag() returns False while lockwatch.locked")
        t.ok(not menu.isVisible(), "StartMenu stays hidden on locked open_for_drag()")
        t.eq(menu.toggle(), False, "toggle() returns False while lockwatch.locked")
        t.ok(not menu.isVisible(), "StartMenu stays hidden on locked toggle()")

        # 3) ControlPanelFlyout closes on lock/sleep too
        menu.lockwatch._set_locked(False)
        os.environ["NFUA_LOCK_STATE"] = "0"
        menu.hidden_at = 0.0
        t.eq(menu.popup(), True, "popup() opens again after unlock")
        app.processEvents()
        cp = menu.control_menu()
        cp.popup(menu.mapToGlobal(QPoint(20, 20)))
        app.processEvents()
        t.ok(cp.isVisible(), "ControlPanelFlyout visible before sleep lock")
        menu.lockwatch._emit_lock("sleep")
        t.ok(wait_until(app, lambda: not menu.isVisible() and not cp.isVisible()),
             "PrepareForSleep/lock closes both StartMenu and ControlPanelFlyout")

        # 4) is_session_locked() override (NFUA_LOCK_STATE=1) blocks even if lockwatch.locked is False
        menu.lockwatch._set_locked(False)
        os.environ["NFUA_LOCK_STATE"] = "1"
        t.eq(menu.popup(), False, "popup() refuses when is_session_locked() is True")
        t.eq(menu.open_for_drag(), False, "open_for_drag() refuses when is_session_locked() is True")
        t.eq(menu.toggle(), False, "toggle() refuses when is_session_locked() is True")

        # 4b) P0-1: is_locked() uses cached LockWatch.is_locked(), never calling lockwatch.is_session_locked()
        os.environ["NFUA_LOCK_STATE"] = "0"
        orig_isl = lockwatch.is_session_locked
        lockwatch.is_session_locked = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("is_session_locked called"))
        try:
            menu.lockwatch._set_locked(False)
            t.eq(menu.is_locked(), False, "P0-1: is_locked() False from cached LockWatch without subprocess")
            menu.lockwatch._set_locked(True)
            t.eq(menu.is_locked(), True, "P0-1: is_locked() True from cached LockWatch without subprocess")
            menu.lockwatch._set_locked(False)
        finally:
            lockwatch.is_session_locked = orig_isl

        # 4c) P1-6: _taskbar_screen resolves from geo['monitor'], not QCursor.pos()
        class _FakeRect:
            def __init__(self, x, y, w, h):
                self._x, self._y, self._w, self._h = x, y, w, h
            def x(self): return self._x
            def y(self): return self._y
            def width(self): return self._w
            def height(self): return self._h
        class _FakeScr:
            def __init__(self, x, y, w, h, dpr):
                self._g, self._dpr = _FakeRect(x, y, w, h), dpr
            def geometry(self): return self._g
            def devicePixelRatio(self): return self._dpr
        s_4k = _FakeScr(0, 0, 1920, 1080, 2.0)
        s_fhd = _FakeScr(1920, 0, 1920, 1080, 1.0)
        orig_screens = w7.QGuiApplication.screens
        orig_screenAt = w7.QGuiApplication.screenAt
        w7.QGuiApplication.screens = staticmethod(lambda: [s_4k, s_fhd])
        w7.QGuiApplication.screenAt = staticmethod(lambda _pt: s_fhd)
        try:
            t.ok(w7._taskbar_screen({"monitor": [0, 0, 3840, 2160]}) is s_4k,
                 "P1-6: _taskbar_screen picks 4K HiDPI taskbar monitor even when cursor screenAt returns 1080p")
            t.ok(w7._taskbar_screen({"monitor": [3840, 0, 1920, 1080]}) is s_fhd,
                 "P1-6: _taskbar_screen picks secondary monitor when taskbar is placed there")
        finally:
            w7.QGuiApplication.screens = orig_screens
            w7.QGuiApplication.screenAt = orig_screenAt

        # 4d) P2-7: taskbar_pinned fallback matches nfua-taskbar defaults (no google-chrome-canary)
        orig_other = w7.other_config
        w7.other_config = lambda _name: os.path.join(os.environ["XDG_CONFIG_HOME"], "nonexistent-taskbar.json")
        try:
            for fid in ("nfua-explorer.desktop", "firefox.desktop", "nfua-install.desktop", "nfua-settings.desktop"):
                t.ok(w7.taskbar_pinned({"file": fid}), "P2-7: taskbar_pinned fallback includes %s" % fid)
            t.ok(not w7.taskbar_pinned({"file": "google-chrome-canary.desktop"}),
                 "P2-7: taskbar_pinned fallback excludes stale google-chrome-canary")
        finally:
            w7.other_config = orig_other
    finally:
        os.environ.pop("NFUA_LOCK_STATE", None)
        menu.close_lockwatch()
        menu.close()
        menu.deleteLater()
        app.processEvents()

    # 5) Resident daemon socket returns REFUSED locked while locked
    sock = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-startmenu-lw-test.sock")
    env_daemon = dict(os.environ, NFUA_STARTMENU_SERVER=sock, NFUA_LOCK_STATE="1")
    proc = subprocess.Popen([sys.executable, PY, "--daemon"], env=env_daemon,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ready = wait_until(app, lambda: instance.ask(sock, instance.PING, timeout=0.3) is not None, timeout=8.0)
        t.ok(ready, "resident test daemon started for socket lock check")
        t.eq(instance.ask(sock, "t"), "REFUSED locked", "socket 't' returns REFUSED locked while session locked")
        t.eq(instance.ask(sock, "D"), "REFUSED locked", "socket 'D' returns REFUSED locked while session locked")
        r_cli = subprocess.run([sys.executable, PY], env=env_daemon, capture_output=True, text=True, timeout=5)
        t.eq(r_cli.returncode, 1, "CLI toggle returns exit 1 while locked")
        r_drag = subprocess.run([sys.executable, PY, "--open-for-drag"], env=env_daemon, capture_output=True, text=True, timeout=5)
        t.eq(r_drag.returncode, 1, "CLI --open-for-drag returns exit 1 while locked")
    finally:
        instance.ask(sock, "q")
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


w7_mod, qapp = check_aud21()
check_lockwatch(w7_mod, qapp)
sys.exit(t.finish())
