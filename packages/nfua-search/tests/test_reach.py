#!/usr/bin/env python3
"""Search reaching further: Settings pages, Control Panel items and classic windows (the Run box's
Windows names), and Calculator answers, against a sandbox searchd.  The Settings app's page list and
the Run box's name table are read from those apps themselves (read-only); the real launchers of the
shell apps are copied into the sandbox's launcher folder.  Nothing is started (NFUA_SEARCH_DRYRUN).

    tests/test_reach.py          (tests/all.sh reach)
"""
import glob
import tempfile
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from harness import PROJECT, Check, Sandbox

check = Check()
REAL_APPS = os.path.join(os.path.expanduser("~"), ".local", "share", "applications")
sys.path.insert(0, PROJECT)
from catalog import app_name  # noqa: E402  (old and new launcher names: win10msinfo = nfua-msinfo)


def installed(f):
    """The installed launcher of app launcher F under its new name, else its old one, else None.
    An old-named file next to the new one is the NoDisplay leftover: the new one is the launcher."""
    for name in (app_name(f) + ".desktop", f):
        if os.path.isfile(os.path.join(REAL_APPS, name)):
            return name
    return None


def same_launcher(path, f):
    return bool(path) and app_name(os.path.basename(path)) == app_name(f)


def best(sb, q):
    r = sb.search(q) or {}
    b = r.get("best") or {}
    return b.get("name"), b.get("type"), b


def top(sb, q, n=3):
    return [(i.get("name"), i.get("type")) for i in sb.results(q)[:n]]


def main():
    sb = Sandbox("reach", files=300)
    apps = os.path.join(sb.root, "share", "applications")
    os.makedirs(apps, exist_ok=True)
    for f in glob.glob(os.path.join(REAL_APPS, "win10*.desktop")) + glob.glob(os.path.join(REAL_APPS, "nfua-*.desktop")):
        shutil.copy(f, apps)                     # read the user's launchers; the sandbox gets copies
    for tag, extra in (("hidden", ""), ("shown", "X-NFUA-Search=true\n")):
        with open(os.path.join(apps, "zyx%s-probe.desktop" % tag), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Zyx%s Probe\nExec=/bin/true\nNoDisplay=true\n%s"
                    % (tag, extra))
    # System Properties (nfua-sysprop): stand-ins of its three launchers (two NoDisplay, for Search only),
    # under the ids it installs since its rename (they shadow the real ones; an old id would lose to them)
    for fn, name, arg, hidden in (("nfua-sysprop.desktop", "System Properties", "", False),
                                  ("nfua-sysprop-env.desktop", "Edit environment variables for your account", " --env", True),
                                  ("nfua-sysprop-advanced.desktop", "Edit the system environment variables",
                                   " --tab advanced", True)):
        with open(os.path.join(apps, fn), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=/bin/true%s\nIcon=nfua-sysprop\n"
                    "Categories=System;Settings;\nKeywords=sysdm.cpl;environment variables;path;\n%s"
                    % (name, arg, "NoDisplay=true\n" if hidden else ""))
    sb.start()

    check.section("Settings pages (the Settings app's own list)")
    for q, want in (("region", "Region"), ("storage", "Storage"), ("alt tab", "Alt+Tab switcher"),
                    ("notifications", "Notifications & actions"), ("display", "Display"),
                    ("wallpaper", "Background"), ("default apps", "Default apps"),
                    ("brightness", "Display"), ("gsync", ("Display", "Advanced display"))):
        # gsync: both pages name it since win10settings 9f7b920 (Advanced display holds the driver's switch)
        name, typ, b = best(sb, q)
        check(name in (want if isinstance(want, tuple) else (want,)) and typ == "setting", "'%s' -> %s settings page" % (q, " or ".join(want) if isinstance(want, tuple) else want), (name, typ, top(sb, q)))
    name, typ, b = best(sb, "region")
    check(b.get("argv", [])[-2:] == ["--page", "region"] and b.get("argv", [""])[0].endswith("/nfua-settings"),
          "Enter runs nfua-settings --page NAME (the new command first)", b.get("argv"))
    check(b.get("sub") == "Time & language settings", "the group is shown under the name (Windows style)", b.get("sub"))
    r = sb.search("display") or {}
    groups = [g.get("title") or g.get("cat") for g in r.get("groups") or []]
    check(any("ettings" in str(g) for g in groups) or r.get("best", {}).get("type") == "setting",
          "pages are in the Settings group", groups)
    names = [n for n, t in top(sb, "notifications", 8)]
    check(names.count("Notifications & actions") == 1, "no second 'Notifications & actions' from an Xfce dialog", names)

    name, typ, b = best(sb, "mouse")
    check(name == "Mouse" and typ in ("app", "setting"), "'mouse' -> Mouse (the classic window or the page)", (name, typ))
    pages = [n for n, t in top(sb, "mouse", 6) if t == "setting"]
    check("Mouse" in pages, "... and the Mouse settings page is listed", top(sb, "mouse", 6))

    check.section("Control Panel items and classic windows (the Run box's names)")
    # appwiz.cpl / uninstall: the Programs app's launcher is named "Uninstall a program" since its rename
    # (nfua-programs.desktop); either it or the Control Panel item "Programs and Features" is right
    uninstall = ("Programs and Features", "Uninstall a program")
    for q, want in (("appwiz.cpl", uninstall), ("uninstall", uninstall),
                    ("devmgmt.msc", "Device Manager"), ("devmgmt", "Device Manager"),
                    ("main.cpl", "Mouse"), ("sysdm.cpl", "System"), ("taskmgr", "Task Manager"),
                    ("eventvwr", "Event Viewer"), ("run", "Run")):
        name, typ, b = best(sb, q)
        want = want if isinstance(want, tuple) else (want,)
        check(name in want, "'%s' -> %s" % (q, " or ".join(want)), (name, typ, top(sb, q)))
    name, typ, b = best(sb, "intl.cpl")
    check(name in ("Region", "Language") and typ == "setting", "'intl.cpl' -> the page the Run box opens for it",
          (name, typ))

    mixer = installed("win10taskbar-mixer.desktop")
    if mixer and "X-NFUA-Search=true" in open(os.path.join(REAL_APPS, mixer), encoding="utf-8", errors="replace").read():
        for q in ("sndvol", "volume mixer"):
            name, typ, b = best(sb, q)
            check(name == "Volume Mixer" and b.get("argv", [])[-1:] == ["--mixer"],
                  "'%s' -> Volume Mixer (NoDisplay launcher with X-NFUA-Search=true)" % q, (name, typ, top(sb, q)))
    else:
        print("  SKIP: Volume Mixer (mixer launcher not installed with X-NFUA-Search=true)", flush=True)
    # mmsys.cpl is the Sound dialog in Windows (the mixer is sndvol): win10sound's launcher names it
    snd = next((f for f in ("nfua-sound.desktop", "win10sound.desktop") if installed(f)), None)   # new id first
    if snd:
        name, typ, b = best(sb, "mmsys.cpl")
        check(name == "Sound" and os.path.basename(b.get("desktop") or "") in ("nfua-sound.desktop", "win10sound.desktop"),
              "'mmsys.cpl' -> Sound (%s)" % snd, (name, typ, b.get("desktop"), top(sb, "mmsys.cpl")))
    else:
        print("  SKIP: Sound (neither nfua-sound.desktop nor win10sound.desktop is installed)", flush=True)
    # shell apps installed 2026-11-16: found by their Windows names
    for f, qs, want in (("win10msinfo.desktop", ("msinfo32", "system information"), "System Information"),
                        ("win10fontmgr.desktop", ("fonts",), "Fonts"),
                        ("win10power.desktop", ("power options", "powercfg", "power plan"), "Power Options"),
                        ("win10regedit.desktop", ("regedit", "registry", "registry editor"), "Registry Editor"),
                        ("win10services.desktop", ("services.msc", "services"), "Services"),
                        ("win10diskmgmt.desktop", ("diskmgmt.msc", "disk management"), "Disk Management")):
        if not installed(f):
            print("  SKIP: %s (%s is not installed)" % (want, f), flush=True)
            continue
        f = installed(f)
        for q in qs:
            hits = top(sb, q, 8)
            name, typ, b = best(sb, q)
            check(name == want and same_launcher(b.get("desktop"), f),
                  "'%s' -> %s (%s)" % (q, want, f), (name, typ, b.get("desktop"), hits))
    hits = top(sb, "power manager", 10) + top(sb, "sleep", 10)
    check(not any(n == "Power Manager" for n, t in hits),
          "the retired xfce4-power-manager-settings dialog is not listed", hits)
    check.section("System Properties (win10sysprop)")
    for q, want, argv in (("edit environment variables for your account", "Edit environment variables for your account",
                           ["/bin/true", "--env"]),
                          ("edit the system environment variables", "Edit the system environment variables",
                           ["/bin/true", "--tab", "advanced"]),
                          ("view advanced system settings", "View advanced system settings", ["/bin/true", "--tab", "advanced"]),
                          ("adjust the appearance and performance", "Adjust the appearance and performance of NFUA OS",
                           ["/bin/true", "--performance"]),
                          ("rename this pc", "Rename this PC (advanced)", ["/bin/true", "--tab", "name"]),
                          ("system properties", "System Properties", ["/bin/true"])):
        name, typ, b = best(sb, q)
        check(name == want and b.get("argv") == argv, "'%s' -> %s %s" % (q, want, " ".join(argv[1:])),
              (name, typ, b.get("argv"), top(sb, q)))
    if not installed("nfua-restore-create.desktop"):          # else Restore points' Create window answers it
        name, typ, b = best(sb, "create a restore point")
        check(name == "Create a restore point" and b.get("argv") == ["/bin/true", "--tab", "protection"],
              "'create a restore point' -> System Properties --tab protection", (name, b.get("argv")))
    names = [n for n, t in top(sb, "environment variables", 8)]
    check("Edit environment variables for your account" in names and "Edit the system environment variables" in names,
          "'environment variables' lists both NoDisplay entries", names)

    name, typ, b = best(sb, "mouse properties")
    check(name == "Mouse Properties" and b.get("argv", [])[-1:] == ["--mouse"],
          "a page's own 'exec' is run (Mouse Properties -> win10settings --mouse)", (name, b.get("argv")))

    check.section("degrading cleanly")
    import catalog
    exe = os.path.join(sb.root, "bin", "win10settings")
    check(catalog._page_exec(None, exe) is None and catalog._page_exec([], exe) is None,
          "no 'exec' -> the --page form is used", "")
    check(catalog._page_exec("nfua-settings --page x", "/bin/true") == ["/bin/true", "--page", "x"]
          and catalog._page_exec("win10settings --page x", "/bin/true") == ["/bin/true", "--page", "x"],
          "'exec' as a string; a bare Settings command (new or old name) is the binary we asked", "")
    check(catalog._page_exec(["no-such-program-x", "--y"], exe) is None, "'exec' naming a missing program is ignored", "")
    for q, want in (("zyxhidden", None), ("zyxshown", "Zyxshown Probe")):
        name, typ, b = best(sb, q)
        names = [n for n, t in top(sb, q, 8)]
        check((want in names) if want else not any("Probe" in str(n) for n in names), "NoDisplay launcher %s" % ("with X-NFUA-Search=true is found" if want
              else "without X-NFUA-Search stays hidden"), names)

    check.section("Restore points (nfua-restore)")
    if installed("nfua-restore.desktop"):
        for q in ("rstrui", "rstrui.exe", "system restore", "restore points"):
            name, typ, b = best(sb, q)
            check(name == "System Restore" and same_launcher(b.get("desktop"), "nfua-restore.desktop")
                  and b.get("argv", [])[-1:] == ["--wizard"],
                  "'%s' -> System Restore (nfua-restore --wizard)" % q, (name, typ, b.get("desktop"), top(sb, q)))
        hits = top(sb, "restore point", 4)       # Windows too puts "Create a restore point" first here
        check(hits[:1] in ([("System Restore", "app")], [("Create a restore point", "app")])
              and ("System Restore", "app") in hits,
              "'restore point' -> the Restore points app (wizard or Create window), the wizard listed", hits)
    else:
        print("  SKIP: System Restore (nfua-restore.desktop is not installed)", flush=True)
    if installed("nfua-restore-create.desktop"):
        for q in ("create a restore point", "create restore point"):
            name, typ, b = best(sb, q)
            check(name == "Create a restore point" and same_launcher(b.get("desktop"), "nfua-restore-create.desktop")
                  and b.get("argv", [])[-1:] == ["--create-dialog"],
                  "'%s' -> Create a restore point (nfua-restore --create-dialog, NoDisplay launcher)" % q,
                  (name, typ, b.get("desktop"), b.get("argv"), top(sb, q)))
        names = [n for n, t in top(sb, "create a restore point", 8)]
        check(names.count("Create a restore point") == 1,
              "one 'Create a restore point' (System Properties' tab phrase steps aside)", names)
        name, typ, b = best(sb, "system restore")
        check(name != "Create a restore point", "'system restore' is the wizard, not the Create window", name)
    else:
        print("  SKIP: Create a restore point (nfua-restore-create.desktop is not installed)", flush=True)

    check.section("old and new app names (nfua_common.apps)")
    check(catalog.app_name("win10msinfo.desktop") == "nfua-msinfo" and catalog.app_name("nfua-msinfo") == "nfua-msinfo",
          "a launcher's old name maps to its new one, the new one stays", catalog.app_name("win10msinfo.desktop"))
    check(catalog.app_name("win10sysprop-env") == "nfua-sysprop-env" and catalog.app_name("xfce4-about") == "xfce4-about",
          "a suffixed launcher keeps its suffix; names with no row stay as they are", catalog.app_name("win10sysprop-env"))
    check(catalog._argv_key(["/x/win10services", "--a"]) == catalog._argv_key(["/y/nfua-services", "--a"]),
          "a Run box command under the old name matches the launcher under the new one", "")
    for q in ("msinfo32", "services.msc", "eventvwr"):
        b = (sb.search(q) or {}).get("best") or {}
        check(os.path.basename(b.get("desktop") or "").startswith("nfua-") or not glob.glob(os.path.join(apps, "nfua-*")),
              "'%s' opens the new launcher, not the old NoDisplay leftover" % q, b.get("desktop"))
    with tempfile.TemporaryDirectory(prefix="w10s-names-") as td:
        data, apps3 = os.path.join(td, "data"), os.path.join(td, "data", "applications")
        os.makedirs(apps3)
        for fn, nd in (("win10zyxtest.desktop", False), ("win10eventviewer.desktop", False),
                       ("nfua-eventviewer.desktop", False)):
            with open(os.path.join(apps3, fn), "w") as fh:
                fh.write("[Desktop Entry]\nType=Application\nName=Zyx %s\nExec=/bin/true %s\n" % (fn, fn))
        saved = {k: os.environ.get(k) for k in ("XDG_DATA_HOME", "XDG_DATA_DIRS", "NFUA_SEARCH_RUN_NAMES",
                                                "NFUA_SEARCH_SETTINGS_BIN")}
        os.environ.update(XDG_DATA_HOME=data, XDG_DATA_DIRS=os.path.join(td, "none"),
                          NFUA_SEARCH_RUN_NAMES=os.path.join(td, "none.toml"),
                          NFUA_SEARCH_SETTINGS_BIN=os.path.join(td, "no-settings"))
        try:
            files = [os.path.basename(it.path) for it in catalog.Catalog(PROJECT)._load() if it.path]
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        check("nfua-eventviewer.desktop" in files and "win10eventviewer.desktop" not in files
              and "win10zyxtest.desktop" in files,
              "an old-named launcher next to its new one is left out; one without a new twin stays", files)

    check.section("the Run box's names follow names.toml (sysdm.cpl -> its first existing program)")
    with tempfile.TemporaryDirectory(prefix="w10s-runnames-") as td:
        fake, fake2 = os.path.join(td, "fakesysprop"), os.path.join(td, "fakesettings")
        for f in (fake, fake2):
            with open(f, "w") as fh:
                fh.write("#!/bin/sh\n")
            os.chmod(f, 0o755)
        data, apps2 = os.path.join(td, "data"), os.path.join(td, "data", "applications")
        os.makedirs(apps2)
        with open(os.path.join(apps2, "win10sysprop.desktop"), "w") as fh:
            fh.write("[Desktop Entry]\nType=Application\nName=System Properties\nExec=%s\n" % fake)
        with open(os.path.join(apps2, "zyx-system.desktop"), "w") as fh:
            fh.write("[Desktop Entry]\nType=Application\nName=Zyx System Page\nExec=%s --system\n" % fake2)
        names = os.path.join(td, "names.toml")
        saved = {k: os.environ.get(k) for k in ("NFUA_SEARCH_RUN_NAMES", "XDG_DATA_HOME", "XDG_DATA_DIRS",
                                                "NFUA_SEARCH_SETTINGS_BIN")}
        os.environ.update(NFUA_SEARCH_RUN_NAMES=names, XDG_DATA_HOME=data, XDG_DATA_DIRS=os.path.join(td, "none"),
                          NFUA_SEARCH_SETTINGS_BIN=os.path.join(td, "no-settings"))
        try:
            def keywords_of(first):
                with open(names, "w") as fh:
                    fh.write('[apps]\nsysdm = [["%s"], ["%s", "--system"]]\nsysdm_adv = [["%s", "--tab", "advanced"]]\n'
                             'sysprops = [["%s", "--system"]]\n[names]\nsysdm = { app = "sysdm" }\n'
                             'systempropertiesadvanced = { app = "sysdm_adv" }\nsystem = { app = "sysprops" }\n'
                             '[control]\n"sysdm.cpl" = "@sysdm"\n' % (first, fake2, fake, fake2))
                items = catalog.Catalog(PROJECT)._load()
                return {it.name: [k.lower() for k in it.keywords] for it in items}
            kw = keywords_of(fake)
            check("sysdm.cpl" in kw.get("System Properties", []) and "sysdm" in kw.get("System Properties", []),
                  "sysdm.cpl and sysdm go to the app names.toml gives sysdm (win10sysprop)", kw.get("System Properties"))
            check("sysdm.cpl" not in kw.get("Zyx System Page", []) and "system" in kw.get("Zyx System Page", []),
                  "... not to the System page, which keeps 'system' (sysprops)", kw.get("Zyx System Page"))
            check("systempropertiesadvanced" in kw.get("View advanced system settings", []),
                  "SystemPropertiesAdvanced goes to 'View advanced system settings' (same command)",
                  kw.get("View advanced system settings"))
            kw = keywords_of(os.path.join(td, "not-installed"))
            check("sysdm.cpl" in kw.get("Zyx System Page", []),
                  "first program missing: sysdm.cpl follows the next candidate (win10settings --system)",
                  kw.get("Zyx System Page"))
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    check.section("the Run box's names come from `<run box> --table`, else from names.toml")
    with tempfile.TemporaryDirectory(prefix="w10s-runtable-") as td:
        fake, fake2 = os.path.join(td, "fakesysprop"), os.path.join(td, "fakesettings")
        for f in (fake, fake2):
            with open(f, "w") as fh:
                fh.write("#!/bin/sh\n")
            os.chmod(f, 0o755)
        data, apps2 = os.path.join(td, "data"), os.path.join(td, "data", "applications")
        os.makedirs(apps2)
        with open(os.path.join(apps2, "nfua-sysprop.desktop"), "w") as fh:
            fh.write("[Desktop Entry]\nType=Application\nName=System Properties\nExec=%s\n" % fake)
        names = os.path.join(td, "names.toml")
        with open(names, "w") as fh:          # the old file names a different program for sysdm
            fh.write('[apps]\nsysdm = [["%s"]]\n[names]\nsysdmfile = { app = "sysdm" }\n'
                     '[control]\n"sysdm.cpl" = "@sysdm"\n' % fake2)
        table = os.path.join(td, "table.json")
        import json
        with open(table, "w") as fh:          # what nfua-run --table prints: tokens already resolved
            json.dump({"apps": {"sysdm": [fake], "gone": None}, "names": {"sysdmtable": {"app": "sysdm"},
                       "gonename": {"app": "gone"}}, "control": {"sysdm.cpl": "@sysdm"},
                       "ms_settings": {"about": "about"}}, fh)
        log = os.path.join(td, "calls.log")
        new_run, old_run, bad_run = (os.path.join(td, n) for n in ("new-run", "old-run", "bad-run"))
        with open(new_run, "w") as fh:
            fh.write('#!/bin/sh\necho "$*" >> "%s"\n[ "$1" = --table ] && [ $# -eq 1 ] && exec cat "%s"\n'
                     'echo "unknown option" >&2; exit 2\n' % (log, table))
        with open(old_run, "w") as fh:        # today's Run box: refuses the unknown option
            fh.write('#!/bin/sh\necho "$*" >> "%s"\necho "win10run: unknown option $1 (see --help)" >&2\nexit 1\n'
                     % log)
        with open(bad_run, "w") as fh:        # answers, but not with a table
            fh.write('#!/bin/sh\necho "$*" >> "%s"\necho "[1, 2]"\n' % log)
        for f in (new_run, old_run, bad_run):
            os.chmod(f, 0o755)
        keys = ("NFUA_SEARCH_RUN_NAMES", "NFUA_SEARCH_RUN_BIN", "XDG_DATA_HOME", "XDG_DATA_DIRS",
                "NFUA_SEARCH_SETTINGS_BIN")
        saved = {k: os.environ.get(k) for k in keys}
        os.environ.update(NFUA_SEARCH_RUN_NAMES=names, XDG_DATA_HOME=data, XDG_DATA_DIRS=os.path.join(td, "none"),
                          NFUA_SEARCH_SETTINGS_BIN=os.path.join(td, "no-settings"))
        try:
            def kw_with(run_bin):
                if run_bin:
                    os.environ["NFUA_SEARCH_RUN_BIN"] = run_bin
                else:
                    os.environ.pop("NFUA_SEARCH_RUN_BIN", None)
                items = catalog.Catalog(PROJECT)._load()
                return {it.name: [k.lower() for k in it.keywords] for it in items}.get("System Properties", [])
            kw = kw_with(new_run)
            check("sysdmtable" in kw and "sysdm.cpl" in kw and "sysdmfile" not in kw,
                  "a Run box with --table: its resolved table is used, names.toml is not read", kw)
            apps, by_app, by_page = catalog.run_names()
            check(apps.get("sysdm") == [fake] and "gone" not in apps and by_page.get("about") == ["ms-settings:about"],
                  "... [apps] taken as resolved (None = not installed, dropped), ms_settings kept",
                  (apps, by_page))
            for label, rb in (("a Run box without --table (refuses the option)", old_run),
                              ("a Run box that prints no table", bad_run),
                              ("a Run box command that is not there", os.path.join(td, "no-run"))):
                kw = kw_with(rb)
                check("sysdmfile" not in kw and "sysdm.cpl" not in kw and "sysdmtable" not in kw,
                      "%s: falls back to names.toml (sysdm -> the other program there)" % label, kw)
            with open(names, "w") as fh:
                fh.write('[apps]\nsysdm = [["%s"]]\n[names]\nsysdmfile = { app = "sysdm" }\n' % fake)
            kw = kw_with(old_run)
            check("sysdmfile" in kw, "... and the names.toml fallback still resolves its own programs", kw)
            kw = kw_with(None)
            check("sysdmfile" in kw, "only NFUA_SEARCH_RUN_NAMES set (tests): the file alone, no command asked", kw)
            with open(log) as fh:
                calls = fh.read().split("\n")
            check(all(c == "--table" for c in calls if c), "the Run box was only ever asked for --table", calls)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    check.section("calculator answers")
    for q, want in (("12*7", 84.0), ("2^10", 1024.0), ("15% of 80", 12.0), ("sqrt(2)", 2 ** 0.5),
                    ("(1+2)*3", 9.0), ("10/4", 2.5), ("144 * 1.5", 216.0), ("sqrt(144)", 12.0),
                    ("0xff", 255.0), ("0b1010", 10.0), ("0o755", 493.0)):
        name, typ, b = best(sb, q)
        try:
            ok = typ == "calc" and abs(float(b.get("value")) - want) < 1e-9
        except (TypeError, ValueError):
            ok = False
        check(ok, "'%s' = %s is the top hit" % (q, want), (name, typ, b.get("value")))
    for q, want_val in (("240w to kw", "0.24 kW"), ("100 km to mi", "62.13711922 mi"),
                        ("32 c to f", "89.6 °F"), ("212 f to c", "100 °C"),
                        ("255 to hex", "0xff"), ("0xff to bin", "0b11111111"), ("0b1010 to dec", "10")):
        name, typ, b = best(sb, q)
        check(typ == "calc" and b.get("value") == want_val and name == "= " + want_val,
              "converter '%s' -> %s at top" % (q, want_val), (name, typ, b.get("value")))
    name, typ, b = best(sb, "100 usd to eur")
    check(typ == "calc" and str(b.get("value", "")).endswith(" EUR") and "offline approx." in b.get("sub", ""),
          "offline currency conversion works non-blocking", (name, typ, b))
    # Ukrainian / Russian "of" (Wave B1 G9: the Cyrillic words were listed but never reached the Calculator)
    for q in ("15% від 80", "15% от 80", "15% ВІД 80"):
        name, typ, b = best(sb, q)
        try:
            ok = typ == "calc" and abs(float(b.get("value")) - 12.0) < 1e-9
        except (TypeError, ValueError):
            ok = False
        check(ok, "'%s' = 12 is the top hit" % q, (name, typ, b.get("value")))
        check(ok and (b.get("argv") or [])[-2:] == ["--expr", "15% of 80"],
              "... Open in Calculator hands it over as '15% of 80'", b.get("argv"))
    for q in ("__import__('os')", "привіт 2+2", "15% від", "від 2+2 до", "os.system(1)", "open('x')", "lambda: 1", "2 if 1 else 3", "[1]*9**9",
              "9**9**9", "2**10000", "10**500", "exec(1)", "x*2", "sqrt(2", "12*", "2024-01-15", "10-20"):
        name, typ, b = best(sb, q)
        check(typ != "calc", "not pure arithmetic / bounded DoS rejected: %r" % q, (name, typ))

    check.section("ranking")
    for q, want in (("task manager", "Task Manager"), ("device manager", "Device Manager"),
                    ("calculator", "Calculator")):
        name, typ, b = best(sb, q)
        check(name == want and typ == "app", "exact app name '%s' wins over any settings page" % q, (name, typ))
    sb.stop()
    sb.cleanup()
    return check.done()


if __name__ == "__main__":
    sys.exit(main())
