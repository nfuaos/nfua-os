#!/usr/bin/env python3
"""Regression test (Item 13): distinct category icons for System vs Settings in All Programs.

- 'System' resolves to 'catslot:nfua-administrative-tools'
  (icons/category/nfua-administrative-tools-nfua_*.png / -multi_*.png).
- 'Settings' stays on 'catslot:system' (icons/category/system-nfua_*.png / -multi_*.png).
- Both resolve cleanly via assets/slots.json, fast_icon(), and StartMenu.build_all(), and
  their resolved asset paths and rendered pixels are distinct.

Screenless, throwaway HOME / XDG directories only.
    python3 tests/system_settings_icon_check.py [MENU.py]
"""
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("startmenu distinct System vs Settings category icons")
work = tempfile.mkdtemp(prefix="nfua-startmenu-sysicon-")
old_env = dict(os.environ)

try:
    fake_home = os.path.join(work, "home")
    fake_cfg = os.path.join(fake_home, ".config")
    fake_data = os.path.join(fake_home, ".local", "share")
    fake_apps = os.path.join(fake_data, "applications")
    for d in (fake_cfg, fake_apps):
        os.makedirs(d)

    for fid, (nm, cat) in {
        "nfua-test-sys.desktop": ("Test System App", "System;"),
        "nfua-test-set.desktop": ("Test Settings App", "Settings;"),
    }.items():
        with open(os.path.join(fake_apps, fid), "w", encoding="utf-8") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={nm}\nExec=true\nCategories={cat}\n")

    os.environ.pop("DISPLAY", None)
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
    os.environ.pop("SESSION_MANAGER", None)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["HOME"] = fake_home
    os.environ["XDG_CONFIG_HOME"] = fake_cfg
    os.environ["XDG_DATA_HOME"] = fake_data
    os.environ["XDG_RUNTIME_DIR"] = work
    os.environ["NFUA_STARTMENU_CONFIG"] = os.path.join(fake_cfg, "nfua", "startmenu", "config.json")
    os.environ["NFUA_STARTMENU_SERVER"] = os.path.join(work, "test.sock")

    from PyQt6.QtCore import QSize  # noqa: E402
    from PyQt6.QtGui import QImage  # noqa: E402
    from PyQt6.QtWidgets import QApplication  # noqa: E402

    app = QApplication.instance() or QApplication(sys.argv[:1])
    spec = importlib.util.spec_from_file_location("w7_sys_set_icon", MENU)
    w7 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w7)

    t.eq(w7.category_icon("System"), "catslot:nfua-administrative-tools",
         "System resolves to catslot:nfua-administrative-tools")
    t.eq(w7.category_icon("Settings"), "catslot:system",
         "Settings resolves to catslot:system")
    t.ok(w7.category_icon("System") != w7.category_icon("Settings"),
         "System and Settings map to distinct category slots")

    manifest = w7.cat_manifest()
    t.ok(manifest is not None, "assets/slots.json manifest loads")

    for cw in ("nfua", "multi"):
        w7.set_category_icons(cw)
        sys_slot = w7.cat_slot("nfua-administrative-tools")
        set_slot = w7.cat_slot("system")
        t.eq(sys_slot, f"startmenu.cat.nfua-administrative-tools.{cw}",
             f"{cw}: System slot id")
        t.eq(set_slot, f"startmenu.cat.system.{cw}",
             f"{cw}: Settings slot id")
        t.ok(manifest is not None and sys_slot in manifest and set_slot in manifest,
             f"{cw}: both slots exist in assets/slots.json")

        for px in (18, 24, 32):
            w7._CAT_USED.clear()
            sys_ic = w7.fast_icon(w7.category_icon("System"), px)
            sys_used = os.path.realpath(w7._CAT_USED.get("nfua-administrative-tools", ""))
            set_ic = w7.fast_icon(w7.category_icon("Settings"), px)
            set_used = os.path.realpath(w7._CAT_USED.get("system", ""))

            want_sys = os.path.realpath(os.path.join(HERE, "icons", "category", f"nfua-administrative-tools-{cw}_{px}.png"))
            want_set = os.path.realpath(os.path.join(HERE, "icons", "category", f"system-{cw}_{px}.png"))
            t.eq(sys_used, want_sys, f"{cw} {px}px: System resolves to {os.path.basename(want_sys)}")
            t.eq(set_used, want_set, f"{cw} {px}px: Settings resolves to {os.path.basename(want_set)}")
            t.ok(sys_used != set_used and os.path.isfile(sys_used) and os.path.isfile(set_used),
                 f"{cw} {px}px: distinct asset files exist")

            sys_img = sys_ic.pixmap(QSize(px, px)).toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            set_img = set_ic.pixmap(QSize(px, px)).toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            t.ok(not sys_img.isNull() and not set_img.isNull() and sys_img != set_img,
                 f"{cw} {px}px: System and Settings render distinct pixmaps")

    # Verify All Programs tree items actually carry distinct ICON_KEYs for System vs Settings
    w7.set_look("dark")
    menu = w7.StartMenu()
    menu.build_all()
    tree = menu.trees["all"]
    found = {
        tree.topLevelItem(i).text(0): tree.topLevelItem(i).data(0, w7.ICON_KEY)
        for i in range(tree.topLevelItemCount())
    }
    t.eq(found.get("System"), "catslot:nfua-administrative-tools",
         "All Programs 'System' folder carries catslot:nfua-administrative-tools", found)
    t.eq(found.get("Settings"), "catslot:system",
         "All Programs 'Settings' folder carries catslot:system", found)
    menu.close()
    menu.deleteLater()
    app.processEvents()
finally:
    os.environ.clear()
    os.environ.update(old_env)
    shutil.rmtree(work, ignore_errors=True)

sys.exit(t.finish())
