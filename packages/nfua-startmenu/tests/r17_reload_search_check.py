#!/usr/bin/env python3
"""Regression test (R17): immediate debounced reload, stale QIcon theme cache flush, hicolor disk
fallback, and duplicate .desktop filtering in searchd Files results.

Screenless, throwaway HOME / XDG directories only.
    python3 tests/r17_reload_search_check.py [MENU.py]
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("startmenu R17 reload + icon cache flush + .desktop dedup")
work = tempfile.mkdtemp(prefix="nfua-startmenu-r17-")
old_env = dict(os.environ)

try:
    fake_home = os.path.join(work, "home")
    fake_cfg = os.path.join(fake_home, ".config")
    fake_data = os.path.join(fake_home, ".local", "share")
    fake_apps = os.path.join(fake_data, "applications")
    fake_icons = os.path.join(fake_data, "icons")
    fake_desktop = os.path.join(fake_home, "Desktop")
    fake_docs = os.path.join(fake_home, "Documents")
    fake_sys_hicolor = os.path.join(work, "sys-hicolor")
    for d in (
        fake_cfg,
        fake_apps,
        os.path.join(fake_icons, "testtheme", "48x48", "apps"),
        os.path.join(fake_icons, "hicolor", "48x48", "apps"),
        fake_desktop,
        fake_docs,
        os.path.join(fake_sys_hicolor, "32x32", "apps"),
        os.path.join(fake_sys_hicolor, "64x64", "apps"),
        os.path.join(fake_sys_hicolor, "scalable", "apps"),
    ):
        os.makedirs(d, exist_ok=True)

    with open(os.path.join(fake_icons, "testtheme", "index.theme"), "w", encoding="utf-8") as f:
        f.write(
            "[Icon Theme]\nName=testtheme\nInherits=hicolor\nDirectories=48x48/apps\n"
            "[48x48/apps]\nSize=48\nType=Threshold\nThreshold=2\n"
        )
    with open(os.path.join(fake_icons, "hicolor", "index.theme"), "w", encoding="utf-8") as f:
        f.write(
            "[Icon Theme]\nName=hicolor\nDirectories=48x48/apps\n"
            "[48x48/apps]\nSize=48\nType=Threshold\nThreshold=2\n"
        )

    os.environ.pop("DISPLAY", None)
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
    os.environ.pop("SESSION_MANAGER", None)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["HOME"] = fake_home
    os.environ["XDG_CONFIG_HOME"] = fake_cfg
    os.environ["XDG_DATA_HOME"] = fake_data
    os.environ["XDG_RUNTIME_DIR"] = work
    os.environ["NFUA_STARTMENU_DRYRUN"] = "1"
    os.environ["NFUA_STARTMENU_CONFIG"] = os.path.join(fake_cfg, "nfua", "startmenu", "config.json")
    os.environ["NFUA_STARTMENU_SERVER"] = os.path.join(work, "test.sock")

    from PyQt6.QtCore import QFileSystemWatcher, QSize, Qt  # noqa: E402
    from PyQt6.QtGui import QColor, QIcon, QImage  # noqa: E402
    from PyQt6.QtWidgets import QApplication  # noqa: E402

    app = QApplication.instance() or QApplication(sys.argv[:1])

    # Create a fallback application-x-executable icon in testtheme so we can detect fallback vs real icon
    im_fb = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    im_fb.fill(QColor("#aa2222"))
    im_fb.save(os.path.join(fake_icons, "testtheme", "48x48", "apps", "application-x-executable.png"))

    QIcon.setThemeSearchPaths([fake_icons] + QIcon.themeSearchPaths())
    QIcon.setThemeName("testtheme")

    spec = importlib.util.spec_from_file_location("w7_r17", MENU)
    w7 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w7)
    w7.BASE_ICON_THEME = "testtheme"
    w7.APP_DIRS = [fake_apps]
    w7.HICOLOR_SYS_DIRS = (fake_sys_hicolor,)
    w7.set_look("dark")
    w7.set_icon_theme()

    menu = w7.StartMenu()
    watcher = QFileSystemWatcher([fake_apps])
    watcher.directoryChanged.connect(menu.mark_dirty)
    menu.prewarm()

    # 1. Populate Qt6 negative lookup cache and _ICONS/_LOCAL_ICONS for a not-yet-installed app icon
    t.ok("r17-fresh.desktop" not in menu.apps, "r17-fresh.desktop absent before installation")
    ic_before = w7.fast_icon("r17-fresh-icon", w7.ICON_LIST)
    pm_before = ic_before.pixmap(QSize(w7.ICON_LIST, w7.ICON_LIST), 1.0).toImage()
    t.eq(pm_before.pixelColor(w7.ICON_LIST // 2, w7.ICON_LIST // 2).name(), "#aa2222",
         "before install: missing icon falls back to application-x-executable (#aa2222)")
    t.ok(QIcon.fromTheme("r17-fresh-icon").isNull(),
         "before install: QIcon.fromTheme negative-caches r17-fresh-icon")

    # 2. Simulate package installation: write icon into hicolor + .desktop into watched apps dir
    im_new = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    im_new.fill(QColor("#00dd66"))
    im_new.save(os.path.join(fake_icons, "hicolor", "48x48", "apps", "r17-fresh-icon.png"))
    fresh_desktop = os.path.join(fake_apps, "r17-fresh.desktop")
    with open(fresh_desktop, "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\nType=Application\nName=Fresh Installed App\n"
            "Exec=/bin/true\nIcon=r17-fresh-icon\nCategories=Utility;\n"
        )

    # Pump Qt event loop so QFileSystemWatcher + ~500 ms debounced QTimer fire while hidden
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and ("r17-fresh.desktop" not in menu.apps or menu.dirty):
        app.processEvents()
        time.sleep(0.05)

    t.ok("r17-fresh.desktop" in menu.apps and not menu.dirty,
         "debounced directoryChanged reload picks up newly installed app while hidden")
    ic_after = w7.fast_icon("r17-fresh-icon", w7.ICON_LIST)
    pm_after = ic_after.pixmap(QSize(w7.ICON_LIST, w7.ICON_LIST), 1.0).toImage()
    t.ok(not ic_after.isNull() and pm_after.pixelColor(w7.ICON_LIST // 2, w7.ICON_LIST // 2).name() == "#00dd66",
         "after debounced reload: icon resolves to crisp #00dd66 (not fallback ! / gear)",
         pm_after.pixelColor(w7.ICON_LIST // 2, w7.ICON_LIST // 2).name())

    # 3. Direct system hicolor disk fallback when QIcon.fromTheme returns null
    # (fake_sys_hicolor is NOT in QIcon.themeSearchPaths(), simulating stale icon-theme.cache)
    im_sys32 = QImage(32, 32, QImage.Format.Format_ARGB32_Premultiplied)
    im_sys32.fill(QColor("#2288ff"))
    im_sys32.save(os.path.join(fake_sys_hicolor, "32x32", "apps", "r17-sys-only.png"))
    im_sys64 = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
    im_sys64.fill(QColor("#44ccff"))
    im_sys64.save(os.path.join(fake_sys_hicolor, "64x64", "apps", "r17-sys-only.png"))
    t.ok(QIcon.fromTheme("r17-sys-only").isNull(), "r17-sys-only not in Qt themeSearchPaths")
    ic_sys = w7.fast_icon("r17-sys-only", w7.ICON_LIST)
    pm_sys = ic_sys.pixmap(QSize(w7.ICON_LIST, w7.ICON_LIST), 1.0).toImage()
    col_sys = pm_sys.pixelColor(w7.ICON_LIST // 2, w7.ICON_LIST // 2).name()
    t.ok(not ic_sys.isNull() and col_sys in ("#2288ff", "#44ccff"),
         "themed_icon() direct hicolor disk fallback resolves PNG when QIcon.fromTheme is null", col_sys)

    # SVG scalable fallback in system hicolor
    with open(os.path.join(fake_sys_hicolor, "scalable", "apps", "r17-sys-svg.svg"), "w", encoding="utf-8") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="#ff9900"/></svg>')
    ic_svg = w7.fast_icon("r17-sys-svg", w7.ICON_LIST)
    pm_svg = ic_svg.pixmap(QSize(w7.ICON_LIST, w7.ICON_LIST), 1.0).toImage()
    t.eq(pm_svg.pixelColor(w7.ICON_LIST // 2, w7.ICON_LIST // 2).name(), "#ff9900",
         "themed_icon() direct hicolor disk fallback resolves scalable SVG")

    # 4. Immediate refresh in on_searchd() when dirty or when searchd reports a brand-new .desktop before timer fires
    brand_new_desktop = os.path.join(fake_apps, "r17-instant.desktop")
    with open(brand_new_desktop, "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\nType=Application\nName=Instant Search App\n"
            "Exec=/bin/true\nIcon=r17-sys-only\nCategories=Utility;\n"
        )
    # Deliberately mark dirty WITHOUT waiting 500 ms and invoke on_searchd() immediately
    menu.dirty = True
    menu.search.setText("instant")
    desktop_shortcut = os.path.join(fake_desktop, "Instant Search App.desktop")
    with open(desktop_shortcut, "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\nType=Application\nName=Instant Search App\n"
            "Exec=/bin/true\nIcon=r17-sys-only\n"
        )
    real_doc = os.path.join(fake_docs, "instant-notes.txt")
    with open(real_doc, "w", encoding="utf-8") as f:
        f.write("notes\n")
    unrelated_desktop = os.path.join(fake_docs, "custom-unrelated.desktop")
    with open(unrelated_desktop, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Unrelated Script\nExec=/bin/echo hi\n")

    menu.on_searchd("instant", [
        {"type": "app", "name": "Instant Search App", "desktop": brand_new_desktop, "key": "app:r17-instant.desktop"},
        {"type": "file", "name": "r17-instant.desktop", "path": brand_new_desktop},
        {"type": "file", "name": "Instant Search App.desktop", "path": desktop_shortcut},
        {"type": "file", "name": "instant-notes.txt", "path": real_doc},
        {"type": "file", "name": "custom-unrelated.desktop", "path": unrelated_desktop},
    ])
    stree = menu.trees["search"]
    rows = [(stree.topLevelItem(i).text(0), stree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole))
            for i in range(stree.topLevelItemCount())]
    prog_rows = [r[0] for r in rows if r[1] and r[1][0] == "app"]
    file_rows = [r[1][1]["path"] for r in rows if r[1] and r[1][0] == "path"]
    t.eq(prog_rows, ["Instant Search App"],
         "on_searchd() refreshes dirty apps immediately so brand-new app is shown in Programs")
    t.ok(brand_new_desktop not in file_rows and desktop_shortcut not in file_rows,
         "on_searchd() hides duplicate .desktop files (app dir + Desktop copy) from Files", file_rows)
    t.eq(file_rows, [real_doc, unrelated_desktop],
         "on_searchd() keeps real user files and non-duplicate .desktop files in Files")

    # 5. If ALL Files hits are duplicate .desktop entries, Files section header is omitted entirely
    menu.on_searchd("instant", [
        {"type": "app", "name": "Instant Search App", "desktop": brand_new_desktop, "key": "app:r17-instant.desktop"},
        {"type": "file", "name": "r17-instant.desktop", "path": brand_new_desktop},
        {"type": "file", "name": "Instant Search App.desktop", "path": desktop_shortcut},
    ])
    headers = [stree.topLevelItem(i).text(0) for i in range(stree.topLevelItemCount())
               if stree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) is None]
    t.ok(any(h.startswith("Programs") for h in headers) and not any(h.startswith("Files") for h in headers),
         "Files header omitted when all file hits were duplicate .desktop launchers", headers)

    # 6. popup() refreshes immediately if menu.dirty is still True before the 500 ms timer fires
    popup_desktop = os.path.join(fake_apps, "r17-popup.desktop")
    with open(popup_desktop, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Popup Fresh App\nExec=/bin/true\nIcon=r17-sys-only\n")
    menu.dirty = True
    menu.popup()
    t.ok("r17-popup.desktop" in menu.apps and not menu.dirty,
         "popup() immediately refreshes dirty self.apps before showing")

    # 7. P1 security: reject path traversal, absolute paths, and glob wildcards in icon lookups
    # Place an escape image directly outside apps/ so traversal would succeed if unguarded
    escape_png = os.path.join(fake_icons, "hicolor", "48x48", "escape.png")
    im_esc = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    im_esc.fill(QColor("#ff00ff"))
    im_esc.save(escape_png)
    bad_names = [
        "", ".", "..", "../escape", "../../escape", "../48x48/escape",
        "/usr/share/pixmaps/foo", escape_png, "*", "r17-*", "r17-fresh-ico?",
        "[r]17-fresh-icon", "a/b", "a\\b", "bad\x00name",
    ]
    for bn in bad_names:
        t.ok(w7.local_icon(bn) is None, f"local_icon({bn!r}) rejected (None)")
        t.ok(w7.hicolor_icon(bn) is None, f"hicolor_icon({bn!r}) rejected (None)")
    for bn in ("../escape", "..", "*", "r17-*", "r17-fresh-ico?", "[r]17-fresh-icon", "a\\b", "bad\x00name"):
        ic_bad = w7.themed_icon(bn)
        pm_bad = ic_bad.pixmap(QSize(w7.ICON_LIST, w7.ICON_LIST), 1.0).toImage()
        col_bad = pm_bad.pixelColor(w7.ICON_LIST // 2, w7.ICON_LIST // 2).name() if not pm_bad.isNull() else ""
        t.eq(col_bad, "#aa2222",
             f"themed_icon({bn!r}) rejects traversal/wildcard and falls back to fallback icon")

    # 8. P1 perf: filtered .desktop (NoDisplay=true) triggers at most 1 refresh (0 on subsequent keystrokes),
    # and a dirty on_searchd() never double-refreshes
    hidden_desktop = os.path.join(fake_apps, "r17-nodisplay.desktop")
    with open(hidden_desktop, "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\nType=Application\nName=Hidden Helper\n"
            "Exec=/bin/true\nIcon=r17-sys-only\nNoDisplay=true\n"
        )
    refresh_count = [0]
    orig_refresh = menu.refresh_apps

    def counted_refresh(*args, **kwargs):
        refresh_count[0] += 1
        return orig_refresh(*args, **kwargs)

    menu.refresh_apps = counted_refresh
    # Case A: dirty=True + filtered desktop -> exactly 1 refresh (no double refresh)
    menu.search.blockSignals(True)
    menu.search.setText("hid")
    menu.search.blockSignals(False)
    menu.dirty = True
    menu.on_searchd("hid", [{"type": "app", "name": "Hidden Helper", "desktop": hidden_desktop}])
    t.eq(refresh_count[0], 1, "dirty on_searchd() with NoDisplay .desktop refreshes exactly once (no double refresh)")
    # Subsequent keystrokes for the same filtered desktop -> 0 additional refreshes
    for q2 in ("hidd", "hidde", "hidden"):
        menu.search.blockSignals(True)
        menu.search.setText(q2)
        menu.search.blockSignals(False)
        menu.on_searchd(q2, [{"type": "app", "name": "Hidden Helper", "desktop": hidden_desktop}])
    t.eq(refresh_count[0], 1, "subsequent search keystrokes with memoized NoDisplay .desktop trigger 0 refreshes")

    # Case B: clean state (dirty=False) + brand-new NoDisplay .desktop -> 1 refresh on first miss, 0 thereafter
    hidden_desktop2 = os.path.join(fake_apps, "r17-nodisplay2.desktop")
    with open(hidden_desktop2, "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\nType=Application\nName=Hidden Helper Two\n"
            "Exec=/bin/true\nIcon=r17-sys-only\nNoDisplay=true\n"
        )
    refresh_count[0] = 0
    menu.dirty = False
    for q2 in ("two1", "two2", "two3"):
        menu.search.setText(q2)
        menu.on_searchd(q2, [{"type": "app", "name": "Hidden Helper Two", "desktop": hidden_desktop2}])
    t.eq(refresh_count[0], 1,
         "clean on_searchd() with new NoDisplay .desktop triggers at most 1 refresh across repeated keystrokes")

    # Modifying that .desktop to NoDisplay=false (newer mtime) clears the miss and shows it
    time.sleep(0.02)
    with open(hidden_desktop2, "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\nType=Application\nName=Hidden Helper Two\n"
            "Exec=/bin/true\nIcon=r17-sys-only\nNoDisplay=false\n"
        )
    menu.search.setText("two4")
    menu.on_searchd("two4", [{"type": "app", "name": "Hidden Helper Two", "desktop": hidden_desktop2}])
    t.ok("r17-nodisplay2.desktop" in menu.apps and refresh_count[0] == 2,
         "edited .desktop (new mtime, NoDisplay=false) invalidates miss memo and loads into Programs")

    menu.close()
    menu.deleteLater()
    app.processEvents()
finally:
    os.environ.clear()
    os.environ.update(old_env)
    shutil.rmtree(work, ignore_errors=True)

sys.exit(t.finish())
