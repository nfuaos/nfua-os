#!/usr/bin/env python3
"""Tests for nfua-install catalog indexing and 1-click 'Install <App>' search results (M-195)."""
import json
import os
import shutil
import stat
import sys
import tempfile
import zlib
import struct

HERE = os.path.dirname(os.path.realpath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)
sys.path.insert(0, HERE)

import harness
import config as C
import catalog
import db
import launch
import query


def _make_png(w=48, h=48, rgba=(70, 140, 230, 255)):
    """Minimal valid RGBA PNG bytes without Pillow."""
    raw = b"".join(b"\x00" + bytes(rgba) * w for _ in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _write_desktop(apps_dir, filename, name, exec_cmd, icon="app-generic", wmclass="", comment=""):
    os.makedirs(apps_dir, exist_ok=True)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=" + name,
        "Exec=" + exec_cmd,
        "Icon=" + icon,
    ]
    if wmclass:
        lines.append("StartupWMClass=" + wmclass)
    if comment:
        lines.append("Comment=" + comment)
    p = os.path.join(apps_dir, filename)
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return p


def _reset_env(mapping):
    saved = {}
    for k, v in mapping.items():
        saved[k] = os.environ.get(k)
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    return saved


def _restore_env(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _make_engine(tmp, cfg_data=None):
    os.makedirs(os.path.join(tmp, "cfg"), exist_ok=True)
    cfg = C.Config(os.path.join(tmp, "cfg", "config.json"))
    if cfg_data:
        cfg.data.update(cfg_data)
    cat = catalog.Catalog(PROJECT)
    cat.refresh(force=True)
    usage = query.Usage(os.path.join(tmp, "usage.db"))
    idx = os.path.join(tmp, "index.db")
    con = os.path.join(tmp, "content.db")
    db.open_index(idx).close()
    db.open_content(con).close()
    return cfg, cat, usage, idx, con, query.Engine(cfg, cat, usage, idx, con)


def main():
    ck = harness.Check()
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QImageReader
    from PyQt6.QtWidgets import QApplication
    import flyout

    app = QApplication.instance() or QApplication([])

    # ------------------------------------------------------------------ 1. Missing / malformed catalog dir
    ck.section("missing and malformed catalog directory")
    with tempfile.TemporaryDirectory(prefix="nfua-search-cat-miss-") as tmp:
        empty_bin = os.path.join(tmp, "bin")
        os.makedirs(empty_bin)
        xdg_data = os.path.join(tmp, "share")
        xdg_home = os.path.join(tmp, "local_share")
        xdg_cache = os.path.join(tmp, "cache")
        missing_cat = os.path.join(tmp, "does-not-exist", "catalog")
        saved = _reset_env({
            "HOME": tmp,
            "XDG_DATA_HOME": xdg_home,
            "XDG_DATA_DIRS": xdg_data,
            "XDG_CACHE_HOME": xdg_cache,
            "PATH": empty_bin,
            "NFUA_SEARCH_INSTALL_CATALOG": missing_cat,
            "NFUA_SEARCH_INSTALL_BIN": "/usr/local/bin/nfua-install",
        })
        old_home = catalog.HOME
        catalog.HOME = tmp
        try:
            ck(catalog.install_catalog_dir() is None, "missing NFUA_SEARCH_INSTALL_CATALOG returns None")
            ck(catalog.load_install_catalog([]) == [], "load_install_catalog returns [] when missing")
            cfg, cat, usage, idx, con, eng = _make_engine(tmp)
            ck(all(not getattr(it, "install", False) for it in cat.items), "Catalog loads cleanly with no install items")
            res = eng.search("steam", cat="all")
            ck(isinstance(res, dict) and "items" in res, "query.Engine works normally without catalog")
            usage.c.close()

            bad_cat = os.path.join(tmp, "bad", "catalog")
            os.makedirs(bad_cat)
            with open(os.path.join(bad_cat, "programs.json"), "w") as f:
                f.write("{broken json")
            os.environ["NFUA_SEARCH_INSTALL_CATALOG"] = bad_cat
            ck(catalog.install_catalog_dir() == bad_cat, "existing dir returned by install_catalog_dir")
            ck(catalog.load_install_catalog([]) == [], "malformed JSON returns [] without raising")

            corrupt_cat = os.path.join(tmp, "corrupt", "catalog")
            _write_json(os.path.join(corrupt_cat, "programs.json"), {
                "programs": "bad",
            })
            _write_json(os.path.join(corrupt_cat, "featured.json"), {
                "categories": {"not": "a list"},
                "meta": ["not", "a", "dict"],
                "curated": [
                    123,
                    {"id": "bad id with spaces", "title": "Bad"},
                    {"id": "good-curated", "title": "Good Curated", "package": ["bad"]},
                ],
            })
            _write_json(os.path.join(corrupt_cat, "gaming.json"), {"sections": 123})
            os.environ["NFUA_SEARCH_INSTALL_CATALOG"] = corrupt_cat
            corrupt_out = catalog.load_install_catalog([])
            ck([i.entry_id for i in corrupt_out] == ["good-curated"],
               "wrong top-level/curated field types degrade cleanly without crashing", repr(corrupt_out))

            _write_json(os.path.join(corrupt_cat, "programs.json"), {
                "programs": [
                    "not-a-dict",
                    {"id": 999, "title": "Numeric ID"},
                    {"id": "bad_route_names", "title": "Safe App", "route": ["bad"], "names": "abc",
                     "publisher": {"bad": 1}, "about": 42},
                    {"id": "ok-prog", "title": "OK Prog", "names": ["ok", 123, None], "route": {"via": "apt", "package": "ok"}},
                ]
            })
            _write_json(os.path.join(corrupt_cat, "featured.json"), {
                "categories": [
                    "bad",
                    {"name": 99, "packages": "not-a-list"},
                    {"name": "Tools", "packages": [123, "program:ok-prog", "good-pkg", "bad pkg!"]},
                ],
                "meta": {"good-pkg": ["bad-meta-type"]},
                "curated": "not-a-list",
            })
            _write_json(os.path.join(corrupt_cat, "gaming.json"), {
                "sections": [{"name": "Arcade", "programs": [456, "ok-prog", None]}],
            })
            mixed_out = {i.entry_id: i for i in catalog.load_install_catalog([])}
            ck("bad_route_names" in mixed_out and "ok-prog" in mixed_out and "good-pkg" in mixed_out
               and "bad pkg!" not in mixed_out,
               "corrupt per-field types (route=[], names='abc', meta=[]) skipped safely", sorted(mixed_out))
            ck("gaming" in mixed_out["ok-prog"].keywords and "Tools" in mixed_out["ok-prog"].keywords,
               "valid section and category keywords still attach alongside corrupt siblings",
               mixed_out["ok-prog"].keywords)
        finally:
            catalog.HOME = old_home
            _restore_env(saved)

    # ------------------------------------------------------------------ 2. Mock packaged catalog, hiding, ranking, icons, flyout
    ck.section("mock packaged catalog, hiding, ranking, icons, flyout actions")
    with tempfile.TemporaryDirectory(prefix="nfua-search-cat-mock-") as tmp:
        empty_bin = os.path.join(tmp, "bin")
        os.makedirs(empty_bin)
        xdg_home = os.path.join(tmp, "local_share")
        xdg_data = os.path.join(tmp, "share")
        xdg_cache = os.path.join(tmp, "cache")
        pkg_root = os.path.join(tmp, "usr_lib_nfua", "nfua-install")
        cat_dir = os.path.join(pkg_root, "catalog")
        inst_bin = os.path.join(tmp, "fake-nfua-install")
        with open(inst_bin, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(inst_bin, 0o755)

        # Fallback app-installer icons + cached entry icon
        for sz in (32, 48, 96):
            p = os.path.join(pkg_root, "icons", "app", "png-full", f"app-installer_{sz}.png")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(_make_png(sz, sz, (40, 110, 220, 255)))
        steam_cached_icon = os.path.join(xdg_cache, "nfua", "install", "icons", "steam_48.png")
        os.makedirs(os.path.dirname(steam_cached_icon), exist_ok=True)
        with open(steam_cached_icon, "wb") as f:
            f.write(_make_png(48, 48, (30, 60, 120, 255)))

        _write_json(os.path.join(cat_dir, "programs.json"), {
            "programs": [
                {
                    "id": "steam",
                    "title": "Steam",
                    "publisher": "Game Store Inc",
                    "about": "PC game store and launcher",
                    "names": ["steam", "steam-installer"],
                    "route": {"via": "apt", "package": "steam-installer"},
                },
                {
                    "id": "obs-studio",
                    "title": "OBS Studio",
                    "about": "Screen recorder and broadcaster",
                    "names": ["obs", "obs-studio"],
                    "route": {"via": "flathub", "id": "com.obsproject.Studio"},
                },
                {
                    "id": "chat-client",
                    "title": "Voice Chat",
                    "about": "Team voice and text chat",
                    "names": ["voicechat"],
                    "route": {"via": "deb", "package": "voicechat"},
                },
                {
                    "id": "installed-by-path",
                    "title": "Clip Tool",
                    "about": "CLI clipping helper",
                    "names": ["cliptool"],
                    "route": {"via": "apt", "package": "cliptool"},
                },
            ]
        })
        _write_json(os.path.join(cat_dir, "featured.json"), {
            "categories": [
                {"name": "Media", "packages": ["program:obs-studio", "audacity"]},
            ],
            "meta": {
                "audacity": {"title": "Audacity", "summary": "Multi-track audio editor"},
            },
            "curated": [
                {"id": "heroic", "title": "Heroic Games Launcher", "subtitle": "Open game library launcher", "package": "heroic"},
            ],
        })
        _write_json(os.path.join(cat_dir, "gaming.json"), {
            "sections": [
                {"name": "Stores", "programs": ["steam", "heroic"]},
            ]
        })

        # Executable on PATH hides installed-by-path ("Clip Tool")
        cli_bin = os.path.join(empty_bin, "cliptool")
        with open(cli_bin, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(cli_bin, 0o755)

        # Installed .desktop entry for chat-client hides Voice Chat
        user_apps = os.path.join(xdg_home, "applications")
        _write_desktop(user_apps, "voicechat.desktop", "Voice Chat", "/bin/true")

        # Also add an installed app matching "obs" keyword so installed app outranks Install OBS Studio
        _write_desktop(user_apps, "local-obs-notes.desktop", "Obsidian Notes", "/bin/true", comment="obs")

        saved = _reset_env({
            "HOME": tmp,
            "XDG_DATA_HOME": xdg_home,
            "XDG_DATA_DIRS": xdg_data,
            "XDG_CACHE_HOME": xdg_cache,
            "PATH": empty_bin,
            "NFUA_SEARCH_INSTALL_CATALOG": cat_dir,
            "NFUA_SEARCH_INSTALL_BIN": inst_bin,
            "NFUA_SEARCH_DRYRUN": "1",
        })
        old_home = catalog.HOME
        catalog.HOME = tmp
        old_dry = launch.DRYRUN
        launch.DRYRUN = True
        launch.LAUNCHED.clear()
        try:
            cfg, cat, usage, idx, con, eng = _make_engine(tmp)
            inst_items = {it.entry_id: it for it in cat.items if getattr(it, "install", False)}
            ck("steam" in inst_items, "uninstalled program 'steam' indexed")
            ck("obs-studio" in inst_items, "uninstalled flatpak program 'obs-studio' indexed")
            ck("audacity" in inst_items, "featured.json package 'audacity' indexed")
            ck("heroic" in inst_items, "curated entry 'heroic' indexed")
            ck("chat-client" not in inst_items, "already-installed .desktop hides 'Voice Chat'")
            ck("installed-by-path" not in inst_items, "already-installed executable on PATH hides 'Clip Tool'")

            st_it = inst_items["steam"]
            ck(st_it.name == "Install Steam", "install display name formatted as 'Install <App>'", st_it.name)
            ck(st_it.match_name == "Steam", "match_name kept clean as app title", st_it.match_name)
            ck(st_it.type == "app", "install item type is 'app'")
            ck(st_it.argv == [inst_bin, "--entry", "steam"], "argv runs nfua-install --entry steam", repr(st_it.argv))
            ck(st_it.icon == steam_cached_icon, "cached per-app icon picked when present", st_it.icon)
            ck(os.path.isfile(inst_items["heroic"].icon), "fallback app-installer icon resolves to existing PNG",
               inst_items["heroic"].icon)
            ck(launch.app_icon_file(inst_items["heroic"].icon, 48) is not None, "launch.app_icon_file resolves installer icon")

            # Verify Qt Icons class renders crisp QPixmap for both cached and fallback icons
            icons = flyout.Icons()
            pm1 = icons._load(("app", st_it.icon, 32, 1.0))
            pm2 = icons._load(("app", inst_items["heroic"].icon, 32, 2.0))
            ck(not pm1.isNull() and pm1.width() == 32, "Qt Icons loads crisp pixmap from cached icon", pm1.size())
            ck(not pm2.isNull() and pm2.width() == 64, "Qt Icons picks 96px/scaled HiDPI fallback icon", pm2.size())

            # Search checks
            r_steam = eng.search("steam", cat="all")
            best = r_steam.get("best") or (r_steam.get("groups") or [{}])[0].get("items", [{}])[0]
            ck(best and best.get("name") == "Install Steam" and best.get("install") is True
               and best.get("entry_id") == "steam" and best.get("argv") == [inst_bin, "--entry", "steam"],
               "searching 'steam' returns Install Steam", repr(r_steam))

            r_inst_steam = eng.search("install steam", cat="all")
            found_is = [it for g in (r_inst_steam.get("groups") or []) for it in g.get("items", [])]
            if r_inst_steam.get("best"):
                found_is.insert(0, r_inst_steam["best"])
            ck(any(i.get("entry_id") == "steam" and i.get("name") == "Install Steam" for i in found_is),
               "searching 'install steam' finds Install Steam", repr(found_is))

            # Bare 'install' must not flood unrelated catalog items (only entries whose own name/package includes 'install*')
            r_bare_install = eng.search("install", cat="apps")
            bare_ids = {i.get("entry_id") for i in (r_bare_install.get("items") or []) if i.get("install")}
            ck(not (bare_ids & {"obs-studio", "audacity", "heroic"}),
               "bare 'install' does not flood unrelated catalog entries", repr(bare_ids))

            # Category 'apps' filters cleanly and every returned item keeps type == 'app'
            r_apps = eng.search("heroic", cat="apps")
            ck(r_apps.get("items") and all(i["type"] == "app" for i in r_apps["items"])
               and r_apps["items"][0]["entry_id"] == "heroic",
               "Apps tab returns install item with type == 'app'", repr(r_apps))

            # Home skips install items
            usage.opened("install:steam", "Install Steam", "steam")
            h = eng.home()
            ck(all(not a.get("install") for a in h.get("apps") or []),
               "Home top apps never includes uninstalled install items", repr(h.get("apps")))

            # Flyout metadata + actions + launch DRYRUN check
            st_dict = st_it.to_dict()
            ck(flyout.type_name(st_dict) == "App Installer", "flyout.type_name returns App Installer")
            dummy = type("DummyFlyout", (), {"selected": lambda self: st_dict, "act_sel": 0, "actions": []})()
            flyout.Flyout._build_actions(dummy)
            acts = dummy.actions
            ck(acts == [("open", "Install", flyout.G_OPEN)], "flyout actions shows only Install", repr(acts))
            ck(flyout.Flyout._row_extra(dummy, st_dict) == "App Installer", "flyout row_extra is App Installer")
            ck("PC game store" in flyout.Flyout._subtitle(dummy, st_dict), "flyout subtitle shows description")
            ck(launch.open_item(st_dict) and launch.LAUNCHED[-1] == [inst_bin, "--entry", "steam"],
               "launch.open_item invokes nfua-install --entry steam", repr(launch.LAUNCHED))

            # Ctrl+Shift+Enter / admin action must be ignored on install items
            before_admin = len(launch.LAUNCHED)
            admin_dummy = type("DummyAdmin", (), {
                "selected": lambda self: st_dict,
                "cfg": {"flyout": {"admin_confirm": False}},
                "close": lambda self: None,
                "admin_failed": lambda *a: None,
            })()
            flyout.Flyout.do_action(admin_dummy, "admin")
            ck(len(launch.LAUNCHED) == before_admin,
               "Flyout.do_action('admin') does nothing on install items (Ctrl+Shift+Enter safe)",
               repr(launch.LAUNCHED[before_admin:]))

            # Dynamic refresh hides entry once installed (.desktop added)
            _write_desktop(user_apps, "steam.desktop", "Steam", "/bin/true")
            ck(cat.refresh(force=True), "Catalog.refresh picks up newly added .desktop file")
            ck(not any(getattr(it, "entry_id", "") == "steam" for it in cat.items),
               "newly installed Steam desktop hides 'Install Steam' item on refresh")
            r_after = eng.search("steam", cat="apps")
            ck(r_after["items"] and r_after["items"][0]["name"] == "Steam" and not r_after["items"][0].get("install"),
               "after installing, search shows regular 'Steam' app instead of Install Steam", repr(r_after["items"]))

            usage.c.close()
        finally:
            launch.DRYRUN = old_dry
            catalog.HOME = old_home
            _restore_env(saved)

    # ------------------------------------------------------------------ 3. Real nfua-install catalog checkout + Sandbox searchd
    real_cat_dir = os.path.join(os.path.dirname(PROJECT), "nfua-install", "catalog")
    if os.path.isdir(real_cat_dir):
        ck.section("real nfua-install catalog & sandboxed searchd")
        with tempfile.TemporaryDirectory(prefix="nfua-search-cat-real-") as tmp:
            empty_bin = os.path.join(tmp, "bin")
            os.makedirs(empty_bin)
            xdg_home = os.path.join(tmp, "local_share")
            xdg_data = os.path.join(tmp, "share")
            xdg_cache = os.path.join(tmp, "cache")
            saved = _reset_env({
                "HOME": tmp,
                "XDG_DATA_HOME": xdg_home,
                "XDG_DATA_DIRS": xdg_data,
                "XDG_CACHE_HOME": xdg_cache,
                "PATH": empty_bin,
                "NFUA_SEARCH_INSTALL_CATALOG": real_cat_dir,
                "NFUA_SEARCH_INSTALL_BIN": "/usr/bin/nfua-install",
            })
            old_home = catalog.HOME
            catalog.HOME = tmp
            try:
                items = catalog.load_install_catalog([])
                by_id = {it.entry_id: it for it in items}
                for want_id in ("chrome", "steam", "discord", "obs", "lutris", "heroic"):
                    if any(want_id == k or want_id in k for k in by_id):
                        match_id = want_id if want_id in by_id else next(k for k in by_id if want_id in k)
                        it = by_id[match_id]
                        ck(it.name.startswith("Install ") and it.argv == ["/usr/bin/nfua-install", "--entry", match_id],
                           f"real catalog entry '{match_id}' formatted cleanly", it.name)
                        ck(bool(it.icon) and (not os.path.isabs(it.icon) or os.path.isfile(it.icon)),
                           f"real catalog entry '{match_id}' has valid icon", it.icon)
                # Ensure heroics/steam fallback icon exists cleanly
                ck(len(items) >= 15, f"real catalog yielded >= 15 uninstalled entries (got {len(items)})")
            finally:
                catalog.HOME = old_home
                _restore_env(saved)

        # Full sandboxed searchd daemon query with real catalog
        sb = harness.Sandbox(name="instcat", files=100, seed=7)
        try:
            old_path = sb.env().get("PATH")
            # Start searchd using a minimal PATH (with python3 dir only) and explicit real_cat_dir
            py_dir = os.path.dirname(sys.executable)
            env = sb.env(
                PATH=py_dir,
                XDG_DATA_HOME=sb.p("local_share"),
                XDG_CACHE_HOME=sb.p("cache_home"),
                NFUA_SEARCH_INSTALL_CATALOG=real_cat_dir,
                NFUA_SEARCH_INSTALL_BIN="/usr/bin/nfua-install",
            )
            import subprocess, time
            sb.proc = subprocess.Popen([sys.executable, os.path.join(PROJECT, "searchd.py")], env=env,
                                       stdin=subprocess.DEVNULL, start_new_session=True)
            t0 = time.time()
            while time.time() - t0 < 15:
                if os.path.exists(sb.socket) and sb.call("ping"):
                    break
                time.sleep(0.05)
            sb.wait_idle(60)
            r = sb.search("lutris", cat="apps")
            lut = (r.get("items") or [None])[0]
            ck(lut is not None and lut.get("name") == "Install Lutris" and lut.get("install") is True
               and lut.get("argv") == ["/usr/bin/nfua-install", "--entry", "lutris"],
               "sandboxed searchd serves 'Install Lutris' from real nfua-install catalog", repr(r))
        finally:
            sb.cleanup()
            shutil.rmtree(sb.root, ignore_errors=True)
            lock = sb.root + ".lock"
            if os.path.exists(lock):
                os.unlink(lock)
    else:
        ck(True, "sibling nfua-install checkout optional (skipped when absent)")

    return ck.done()


if __name__ == "__main__":
    raise SystemExit(main())
