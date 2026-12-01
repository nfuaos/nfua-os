#!/usr/bin/env python3
"""Regression test (Item 10): Help / TeXInfo removed; NFUA OS Links submenu replaces it.

- menus/startmenu.menu excludes info.desktop (even with Categories=Utility;Documentation;ConsoleOnly;)
  and removes the Help category completely so TeXInfo never appears in Help, Utilities, or Lost & Found.
- NFUA OS Links submenu (nfua-links.directory) appears in both C and uk_UA.UTF-8 locales and contains
  all 4 URL launchers (Website, Leaderboard, GitHub, Discord).
- StartMenu.menu_categories() and StartMenu.build_all() resolve the folder icon and all 4 child item
  icons without falling back to the generic application-x-executable icon.
- install.py --system --destdir stages nfua-links.directory and all 4 nfua-link-*.desktop files, and
  no longer stages nfua-help.directory.

Screenless, throwaway HOME / XDG directories only.
    python3 tests/links_submenu_check.py [MENU.py]
"""
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("startmenu NFUA OS Links submenu (Item 10)")
work = tempfile.mkdtemp(prefix="nfua-startmenu-links-")
old_env = dict(os.environ)

WANT_LINKS = {
    "nfua-link-website.desktop": ("NFUA OS Website", "https://nfuaos.org"),
    "nfua-link-leaderboard.desktop": ("Leaderboard", "https://nfuaos.org/leaderboard"),
    "nfua-link-github.desktop": ("GitHub", "https://github.com/nfuaos"),
    "nfua-link-discord.desktop": ("Discord", "https://nfuaos.org/discord"),
}

try:
    fake_home = os.path.join(work, "home")
    fake_cfg = os.path.join(fake_home, ".config")
    fake_data = os.path.join(fake_home, ".local", "share")
    fake_apps = os.path.join(fake_data, "applications")
    fake_icons = os.path.join(fake_data, "icons")
    for d in (fake_cfg, fake_apps, fake_icons):
        os.makedirs(d)

    # Stand-in info.desktop matching TeXInfo's real categories so we catch any leak into Utilities or Lost & Found
    with open(os.path.join(fake_apps, "info.desktop"), "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\n"
            "Name=TeXInfo\n"
            "Comment=The viewer for TexInfo documents\n"
            "Exec=info\n"
            "Icon=dialog-information\n"
            "Type=Application\n"
            "Categories=Utility;Documentation;ConsoleOnly;\n"
            "Terminal=true\n"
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
    os.environ["NFUA_STARTMENU_CONFIG"] = os.path.join(fake_cfg, "nfua", "startmenu", "config.json")
    os.environ["NFUA_STARTMENU_SERVER"] = os.path.join(work, "test.sock")

    import xdg.Locale  # noqa: E402
    import xdg.Menu  # noqa: E402

    menu_xml = os.path.join(HERE, "menus", "startmenu.menu")
    for lang, expected_folder in (("C", "NFUA OS Links"), ("uk_UA.UTF-8", "Посилання NFUA OS")):
        xdg.Locale.update(lang)
        root = xdg.Menu.parse(menu_xml)
        folder_members = {}
        loose = []

        def walk(m, path=""):
            for e in m.getEntries():
                if isinstance(e, xdg.Menu.Menu):
                    sub = f"{path}/{e.getName()}" if path else e.getName()
                    folder_members.setdefault(sub, [])
                    walk(e, sub)
                elif isinstance(e, xdg.Menu.MenuEntry):
                    if path:
                        folder_members[path].append(e.DesktopFileID)
                    else:
                        loose.append(e.DesktopFileID)

        walk(root)
        t.ok("Help" not in folder_members and "Довідка" not in folder_members,
             f"{lang}: Help folder absent from parsed menu tree", sorted(folder_members))
        info_hits = [k for k, v in folder_members.items() if "info.desktop" in v] + (["<root>"] if "info.desktop" in loose else [])
        t.eq(info_hits, [], f"{lang}: info.desktop excluded from all folders and root")
        t.ok(expected_folder in folder_members,
             f"{lang}: {expected_folder!r} folder present in parsed menu tree", sorted(folder_members))
        t.eq(set(folder_members.get(expected_folder, ())), set(WANT_LINKS),
             f"{lang}: {expected_folder!r} contains exactly the 4 link launchers")
        for fid in WANT_LINKS:
            other = [k for k, v in folder_members.items() if k != expected_folder and fid in v]
            t.eq(other, [], f"{lang}: {fid} appears only inside {expected_folder!r}")

    xdg.Locale.update("C")

    from PyQt6.QtCore import QSize, Qt  # noqa: E402
    from PyQt6.QtGui import QColor, QIcon, QImage  # noqa: E402
    from PyQt6.QtWidgets import QApplication  # noqa: E402

    app = QApplication.instance() or QApplication(sys.argv[:1])

    # Stand-in Breeze-shaped theme (has internet-web-browser + im-irc, lacks web-browser + internet-chat)
    # so icon resolution + fallback logic is verified reproducibly in fake HOME.
    th_dir = os.path.join(fake_icons, "testbreeze")
    for sub, names_cols in (
        ("24x24/apps", {"internet-web-browser": "#1e88e5", "im-irc": "#7289da", "application-x-executable": "#666666"}),
        ("24x24/categories", {"applications-games": "#43a047", "applications-development": "#fb8c00"}),
    ):
        os.makedirs(os.path.join(th_dir, sub), exist_ok=True)
        for nm, hx in names_cols.items():
            im = QImage(24, 24, QImage.Format.Format_ARGB32_Premultiplied)
            im.fill(QColor(hx))
            im.save(os.path.join(th_dir, sub, f"{nm}.png"))
    with open(os.path.join(th_dir, "index.theme"), "w", encoding="utf-8") as f:
        f.write(
            "[Icon Theme]\nName=testbreeze\nDirectories=24x24/apps,24x24/categories\n"
            "[24x24/apps]\nSize=24\nType=Threshold\nThreshold=2\n"
            "[24x24/categories]\nSize=24\nType=Threshold\nThreshold=2\n"
        )

    QIcon.setThemeSearchPaths([fake_icons] + QIcon.themeSearchPaths())
    QIcon.setThemeName("testbreeze")

    spec = importlib.util.spec_from_file_location("w7_links_check", MENU)
    w7 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w7)
    w7.BASE_ICON_THEME = "testbreeze"
    w7.set_look("dark")
    w7.set_icon_theme()

    menu = w7.StartMenu()
    cats = menu.menu_categories()
    t.ok(cats is not None, "StartMenu.menu_categories() parses cleanly")
    folders, loose_apps = cats
    cat_map = {name: apps for name, _ic, _sub, apps in folders}
    t.ok("Help" not in cat_map, "Help folder absent from menu_categories()")
    t.ok("NFUA OS Links" in cat_map, "NFUA OS Links folder present in menu_categories()")
    all_cat_ids = {a["id"] for apps in cat_map.values() for a in apps} | {a["id"] for a in loose_apps}
    t.ok("info.desktop" not in all_cat_ids, "info.desktop absent from all menu_categories() entries")

    links_apps = {a["id"]: a for a in cat_map.get("NFUA OS Links", ())}
    t.eq(set(links_apps), set(WANT_LINKS), "menu_categories() NFUA OS Links contains all 4 launchers")

    themes_to_check = ["testbreeze"]
    if os.path.isdir("/usr/share/icons/elementary-xfce"):
        themes_to_check.append("elementary-xfce")

    for theme_name in themes_to_check:
        QIcon.setThemeName(theme_name)
        w7._ICONS.clear()
        generic_img = QIcon.fromTheme("application-x-executable").pixmap(QSize(18, 18)).toImage().convertToFormat(
            QImage.Format.Format_ARGB32_Premultiplied
        )
        for fid, (want_name, want_url) in WANT_LINKS.items():
            a = links_apps[fid]
            t.eq(a["name"], want_name, f"{theme_name} {fid}: Name matches")
            t.eq(a["terminal"], False, f"{theme_name} {fid}: Terminal=false")
            t.eq(w7.build_argv(a["exec"], a["terminal"]), ["xdg-open", want_url],
                 f"{theme_name} {fid}: Exec resolves to xdg-open {want_url}")
            ic = w7.fast_icon(a["icon"], w7.ICON_LIST)
            pm = ic.pixmap(QSize(w7.ICON_LIST, w7.ICON_LIST))
            t.ok(not ic.isNull() and not pm.isNull(),
                 f"{theme_name} {fid}: icon {a['icon']!r} resolves to non-null pixmap")
            img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            t.ok(img != generic_img,
                 f"{theme_name} {fid}: icon {a['icon']!r} does not fall back to generic executable gear")

    QIcon.setThemeName("testbreeze")
    w7._ICONS.clear()
    menu.build_all()
    tree = menu.trees["all"]
    top_items = {tree.topLevelItem(i).text(0): tree.topLevelItem(i) for i in range(tree.topLevelItemCount())}
    t.ok("Help" not in top_items, "All Programs tree does not contain Help")
    t.ok("NFUA OS Links" in top_items, "All Programs tree contains NFUA OS Links")

    links_item = top_items["NFUA OS Links"]
    t.eq(links_item.data(0, w7.ICON_KEY), "catslot:internet",
         "NFUA OS Links folder uses catslot:internet category icon")
    t.ok(not links_item.icon(0).isNull(), "NFUA OS Links folder has a non-null icon")
    child_names = {links_item.child(i).text(0): links_item.child(i) for i in range(links_item.childCount())}
    t.eq(set(child_names), {nm for nm, _url in WANT_LINKS.values()},
         "NFUA OS Links tree item contains all 4 link items")
    for nm, child in child_names.items():
        t.ok(not child.icon(0).isNull(), f"All Programs child {nm!r} has a non-null icon")

    # Ensure TeXInfo is nowhere in All Programs tree
    tree_ids = set()
    for i in range(tree.topLevelItemCount()):
        it = tree.topLevelItem(i)
        kind, val = it.data(0, Qt.ItemDataRole.UserRole)
        if kind == "app":
            tree_ids.add(val["id"])
        for j in range(it.childCount()):
            ck, cv = it.child(j).data(0, Qt.ItemDataRole.UserRole)
            if ck == "app":
                tree_ids.add(cv["id"])
    t.ok("info.desktop" not in tree_ids, "info.desktop absent from All Programs tree")

    menu.close()
    menu.deleteLater()
    app.processEvents()

    # Verify install.py --system --destdir stages the new files and omits nfua-help.directory
    run = stage.run(os.path.join(HERE, "install.py"))
    try:
        staged = set(run.staged)
        app_root = "/usr/lib/nfua/nfua-startmenu"
        t.ok(f"{app_root}/menus/directories/nfua-links.directory" in staged,
             "install.py --system stages menus/directories/nfua-links.directory")
        t.ok(f"{app_root}/menus/directories/nfua-help.directory" not in staged,
             "install.py --system does not stage removed nfua-help.directory")
        for fid in WANT_LINKS:
            t.ok(f"{app_root}/menus/applications/{fid}" in staged,
                 f"install.py --system stages menus/applications/{fid}")
    finally:
        run.cleanup()
finally:
    os.environ.clear()
    os.environ.update(old_env)
    shutil.rmtree(work, ignore_errors=True)

sys.exit(t.finish())
