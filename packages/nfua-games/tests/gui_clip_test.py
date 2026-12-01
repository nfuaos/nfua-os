"""M-92 & M-03 regression tests: responsive TopBar wrapping + nfua_common.testing.clipcheck
across narrow/medium/wide widths at 100%, 150%, and 200% scale, plus Install GE-Proton flow."""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
W = os.environ["W"]
import fixtures  # noqa: E402
import pebuild as B  # noqa: E402

P = fixtures.build(os.path.join(W, "lib-clip"))
fixtures.apply(P)

from nfua_common import config, scale  # noqa: E402
from nfua_common.testing import clipcheck  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-games")
from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QFont  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_games import store  # noqa: E402
from nfua_games.setup import plan as planmod  # noqa: E402
from nfua_games.ui import app as appmod, installer, look  # noqa: E402
from nfua_games.ui.window import LibraryWindow  # noqa: E402

config.merge_write(store.settings_path(), {"theme": "dark"})
t = Checks("gui-clip")
sh = appmod.Shell(scale_factor=1)
qa = sh.app
sh.win.close()


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def toolbar_overlaps(win):
    top = win.top
    top_rect = QRect(0, 0, top.width(), top.height())
    controls = [
        ("title", win.title),
        ("search", win.search),
        ("show_seg", win.show_seg),
        ("sort", win.sort),
        ("tiles", win.tiles),
        ("pick_btn", win.pick_btn),
        ("add_btn", win.add_btn),
        ("settings_btn", win.settings_btn),
        ("refresh_btn", win.refresh_btn),
    ]
    rects = []
    probs = []
    for name, w in controls:
        if not w.isVisible():
            continue
        tl = w.mapTo(top, w.rect().topLeft())
        r = QRect(tl, w.size())
        if not top_rect.contains(r):
            probs.append("%s outside topbar %s not in %s" % (name, r, top_rect))
        for prev_name, prev_r in rects:
            if r.intersects(prev_r):
                probs.append("%s %s overlaps %s %s" % (name, r, prev_name, prev_r))
        rects.append((name, r))
    return probs


def test_responsive_toolbar():
    orig_font = qa.font()
    try:
        for s in (1.0, 1.5, 2.0):
            look.use("dark")
            lk = look.Look(s)
            f = QFont(orig_font)
            f.setFamily("Liberation Sans")
            f.setPixelSize(lk.px(12))
            qa.setFont(f)
            qa.setStyleSheet(lk.qss())

            win = LibraryWindow(lk)
            win.worker.sync = True
            win.loader.sync = True
            win.restyle_icons()
            win.show_seg.set_items([
                ("installed", "Installed (100)"),
                ("not_installed", "Not installed (64)"),
                ("all", "All (164)"),
            ])
            win.show()
            spin(80)

            for label, w_px, h_px in (("narrow", 900, 620), ("medium", 1200, 760), ("wide", 1480, 920)):
                win.resize(lk.px(w_px), lk.px(h_px))
                spin(100)
                bad = clipcheck.find_clipped(win.top, include_labels=True)
                t.eq(bad, [], "scale %.1fx %s (%d): no clipped toolbar controls" % (s, label, win.width()), bad)
                ov = toolbar_overlaps(win)
                t.eq(ov, [], "scale %.1fx %s (%d): no overlapping toolbar controls" % (s, label, win.width()), ov)
                t.ok(win.search.width() >= lk.px(160),
                     "scale %.1fx %s: search keeps min width (%d >= %d)" % (s, label, win.search.width(), lk.px(160)))
                if label == "narrow":
                    t.ok(win.top._two_rows is True, "scale %.1fx narrow: wraps into 2 rows" % s)
                    t.ok(win.sort.mapTo(win.top, win.sort.rect().topLeft()).y()
                         > win.show_seg.mapTo(win.top, win.show_seg.rect().bottomLeft()).y(),
                         "scale %.1fx narrow: row 2 sits cleanly below row 1" % s)
                elif label == "wide":
                    t.ok(win.top._two_rows is False, "scale %.1fx wide: fits on 1 row" % s)
            win.close()
            win.deleteLater()
            spin(40)
    finally:
        qa.setFont(orig_font)
        spin(20)


def test_install_ge_proton_flow():
    lk = look.Look(1.0)
    qa.setFont(lk.font())
    qa.setStyleSheet(lk.qss())

    empty_steam = os.path.join(W, "empty-steam-clip")
    os.makedirs(os.path.join(empty_steam, "steamapps"), exist_ok=True)
    exe = B.write(os.path.join(W, "clip-tool.exe"), B.pe(64, {"ProductName": "Clip Tool"}))

    old_root = os.environ.get("NFUA_GAMES_STEAM_ROOT")
    old_path = os.environ.get("PATH", "")
    old_fence = os.environ.get("NFUA_GAMES_FENCE")
    try:
        os.environ["NFUA_GAMES_STEAM_ROOT"] = empty_steam
        # 1. Missing nfua-install -> graceful feedback
        no_inst_dir = os.path.join(W, "no-inst-bin")
        os.makedirs(no_inst_dir, exist_ok=True)
        os.environ["PATH"] = no_inst_dir
        os.environ["NFUA_GAMES_FENCE"] = P["W"]

        dlg = installer.InstallWindow(lk, exe, mode="run-once")
        orig_argv = dlg._installer_argv
        dlg._installer_argv = lambda: None
        dlg.show()
        spin(100)
        t.ok(dlg.install_proton_btn.isVisible(), "missing tool shows Install GE-Proton button")
        t.ok(dlg.recheck_tool_btn.isVisible(), "missing tool shows Check again button")
        t.ok(not dlg.yes_btn.isEnabled(), "Yes stays disabled until compatibility tool is installed")
        t.eq(clipcheck.find_clipped(dlg), [], "InstallWindow (missing tool): zero clipped controls")

        dlg.install_proton_btn.click()
        spin(50)
        t.ok("not available" in dlg.c_status.text().lower(),
             "missing nfua-install gives graceful feedback", dlg.c_status.text())

        # 2. Stand-in nfua-install inside test fence -> opens --page gaming
        dlg._installer_argv = orig_argv
        log_file = os.path.join(W, "nfua-install-calls.log")
        fence_bin = os.path.join(P["W"], "fence-bin")
        os.makedirs(fence_bin, exist_ok=True)
        inst_bin = os.path.join(fence_bin, "nfua-install")
        with open(inst_bin, "w") as f:
            f.write("#!/bin/sh\necho \"$*\" >> %r\n" % log_file)
        os.chmod(inst_bin, 0o755)
        os.environ["PATH"] = fence_bin + os.pathsep + old_path

        dlg.install_proton_btn.click()
        end = time.monotonic() + 5
        while time.monotonic() < end and not os.path.isfile(log_file):
            spin(30)
        t.ok(os.path.isfile(log_file), "Install GE-Proton button launches nfua-install")
        if os.path.isfile(log_file):
            t.ok("--page gaming" in open(log_file).read(), "opens nfua-install at Gaming page",
                 open(log_file).read())

        # 3. Installing GE-Proton + Check again unlocks Yes
        ge_dir = os.path.join(empty_steam, "compatibilitytools.d", "GE-Proton10-20")
        os.makedirs(ge_dir, exist_ok=True)
        with open(os.path.join(ge_dir, "compatibilitytool.vdf"), "w") as f:
            f.write('"compatibilitytools"\n{\n "compat_tools"\n {\n  "GE-Proton10-20"\n  {\n'
                    '   "install_path" "."\n   "display_name" "GE-Proton10-20"\n  }\n }\n}\n')
        with open(os.path.join(ge_dir, "proton"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(ge_dir, "proton"), 0o755)

        dlg.recheck_tool_btn.click()
        spin(60)
        t.ok(dlg.yes_btn.isEnabled(), "Check again unlocks Yes once GE-Proton is installed")
        t.ok(not dlg.install_proton_btn.isVisible(), "Install GE-Proton button hides once tool is ready")
        dlg.reject()

        # 4. Standalone GE-Proton discovery without Steam (NFUA_GAMES_STEAM_ROOT unset, fake HOME)
        standalone_home = os.path.join(W, "standalone-home")
        ge_standalone = os.path.join(standalone_home, ".steam", "root", "compatibilitytools.d", "GE-Proton10-5")
        os.makedirs(ge_standalone, exist_ok=True)
        with open(os.path.join(ge_standalone, "compatibilitytool.vdf"), "w") as f:
            f.write('"compatibilitytools"\n{\n "compat_tools"\n {\n  "GE-Proton10-5"\n  {\n'
                    '   "install_path" "."\n   "display_name" "GE-Proton10-5"\n  }\n }\n}\n')
        with open(os.path.join(ge_standalone, "proton"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(ge_standalone, "proton"), 0o755)
        r = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, %r); from nfua_games.setup import plan; "
             "print([t['name'] for t in plan.tools()])" % HERE],
            env=dict(os.environ, HOME=standalone_home),
            capture_output=True, text=True, timeout=30,
        )
        # pop NFUA_GAMES_STEAM_ROOT for the standalone subprocess check
        env2 = {k: v for k, v in os.environ.items() if k != "NFUA_GAMES_STEAM_ROOT"}
        env2["HOME"] = standalone_home
        r = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, %r); from nfua_games.setup import plan; "
             "print([t['name'] for t in plan.tools()])" % HERE],
            env=env2, capture_output=True, text=True, timeout=30,
        )
        t.eq(r.returncode, 0, "standalone GE-Proton check succeeds", r.stderr)
        t.ok("GE-Proton10-5" in r.stdout, "standalone GE-Proton discovered without Steam", r.stdout)
    finally:
        if old_root is None:
            os.environ.pop("NFUA_GAMES_STEAM_ROOT", None)
        else:
            os.environ["NFUA_GAMES_STEAM_ROOT"] = old_root
        os.environ["PATH"] = old_path
        if old_fence is None:
            os.environ.pop("NFUA_GAMES_FENCE", None)
        else:
            os.environ["NFUA_GAMES_FENCE"] = old_fence


t.section(test_responsive_toolbar)
t.section(test_install_ge_proton_flow)
testing.qt_exit(t, app=qa)
