#!/usr/bin/env python3
"""Every resolver class, found and not found, in a sandbox home. Resolves only: nothing runs."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox, HERE, REAL_HOME  # noqa: E402

import resolver  # noqa: E402
import complete  # noqa: E402
from nfua_common import apps as shell_apps  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("run resolver")
sb = Sandbox()
ctx = sb.ctx()
H = sb.home
PY = "/usr/bin/python3"
EXPLORER = [PY, sb.app("explorer.py")]


def R(text):
    return resolver.resolve(text, ctx)


def expect(text, kind, argv=None, what=None, **fields):
    r = R(text)
    good = r["kind"] == kind and (argv is None or r.get("argv") == argv) and \
        all(r.get(k) == v for k, v in fields.items())
    t.ok(good, what or "%r -> %s" % (text, kind), r)
    return r


def missing(text, name=None, kind="notfound"):
    r = R(text)
    good = not r["ok"] and r["kind"] == kind
    if name is not None:
        good = good and r["message"] == resolver.NOT_FOUND % name
    t.ok(good, "%r -> %s%s" % (text, kind, "" if name is None else " naming %r" % name), r)
    return r


# ---------------------------------------------------------------- 1. paths
def paths():
    expect("~", "folder", EXPLORER + [H])
    expect(".", "folder", EXPLORER + [H], what="'.' = the home folder")
    expect("..", "folder", EXPLORER + [os.path.dirname(H)])
    expect(H + "/Downloads", "folder", EXPLORER + [H + "/Downloads"], what="absolute folder")
    expect("~/Desktop/Screenshots", "folder", EXPLORER + [H + "/Desktop/Screenshots"])
    expect("$HOME/Documents", "folder", EXPLORER + [H + "/Documents"], what="$HOME")
    expect("${HOME}/Music", "folder", EXPLORER + [H + "/Music"], what="${HOME}")
    expect("%USERPROFILE%\\Downloads", "folder", EXPLORER + [H + "/Downloads"], what="%USERPROFILE% and a backslash")
    expect("%userprofile%/Pictures", "folder", EXPLORER + [H + "/Pictures"], what="%userprofile% in any case")
    expect("%APPDATA%", "folder", EXPLORER + [sb.cfg], what="%APPDATA% -> ~/.config")
    expect("%TEMP%", "folder", EXPLORER + [sb.env["TMPDIR"]], what="%TEMP% -> $TMPDIR")
    expect("~/My Folder", "folder", EXPLORER + [H + "/My Folder"], what="spaces without quotes")
    expect('"~/My Folder"', "folder", EXPLORER + [H + "/My Folder"], what="spaces in quotes")
    expect("'~/My Folder/report.txt'", "file", ["xdg-open", H + "/My Folder/report.txt"], what="file in single quotes")
    expect("Documents/todo.txt", "file", ["xdg-open", H + "/Documents/todo.txt"], what="relative to home",
           app="nfua-notepad.desktop")
    expect("~/Pictures/cat.png", "file", ["xdg-open", H + "/Pictures/cat.png"], app="nfua-photoviewer.desktop",
           what="image -> its default app (Photo Viewer)")
    expect("~/myscript.sh", "program", ["xfce4-terminal", "--hold", "-x", H + "/myscript.sh"],
           what="executable console script runs in a terminal", terminal=True)
    expect("~/guiscript.py", "program", [H + "/guiscript.py"], what="executable GUI script runs without a terminal",
           terminal=False)
    expect("~/myscript.sh --flag ~/x", "program", ["xfce4-terminal", "--hold", "-x", H + "/myscript.sh", "--flag", H + "/x"],
           what="executable with arguments")
    expect("~/ntfs-file.txt", "file", ["xdg-open", H + "/ntfs-file.txt"],
           what="executable bit without #! or ELF = a document (NTFS drives)")
    expect("file://" + H + "/notes.txt", "file", ["xdg-open", H + "/notes.txt"], what="file:// URL")
    expect("Downloads", "folder", EXPLORER + [H + "/Downloads"], what="bare name of a folder in home (last step)")
    expect("notes.txt", "file", ["xdg-open", H + "/notes.txt"], what="bare name of a file in home")
    missing("~/nope", "~/nope")
    missing("/no/such/folder", "/no/such/folder")
    missing("~/My Folder/nothing.txt", "~/My Folder/nothing.txt")
    missing("Documents/todo.txt extra")
    missing("%NOSUCHVAR%\\x")
    r = R("C:\\Data")
    t.ok(not r["ok"] and r["kind"] == "unavailable" and "Drive letters" in r["message"], "C:\\ -> drive letters explained", r)
    r = R("D:")
    t.ok(not r["ok"] and "Drive letters" in r["message"], "D: -> drive letters explained", r)


# ---------------------------------------------------------------- \\server\share
def smb():
    m = sb.mnt
    expect("\\\\fileserver\\Downloads", "folder", EXPLORER + [m + "/Downloads"], what="\\\\fileserver\\Downloads (ssh alias)")
    expect("//10.0.0.5/Photos", "folder", EXPLORER + [m + "/Photos"], what="//address/share")
    expect("\\\\NAS-BOX\\downloads\\Movies", "folder", EXPLORER + [m + "/Downloads/Movies"], what="case and a sub folder")
    expect("\\\\storage\\Media Share", "folder", EXPLORER + [m + "/Media Share"],
           what="share with a space (\\040 in fstab), alias from the user's own names.toml")
    expect("\\\\fileserver", "folder", EXPLORER + [m], what="\\\\server alone -> the folder of its shares")
    missing("\\\\fileserver\\NoShare")
    missing("\\\\fileserver\\Downloads\\NoFolder")
    missing("\\\\other\\x")
    missing("\\\\unknownhost\\share")


# ---------------------------------------------------------------- 2. familiar names
def known_names():
    a = sb.app
    expect("cmd", "alias", ["xfce4-terminal"])
    expect("powershell", "alias", ["xfce4-terminal"])
    expect("WT", "alias", ["xfce4-terminal"], what="names in any case")
    expect("cmd.exe", "alias", ["xfce4-terminal"], what=".exe is ignored")
    expect("explorer", "alias", EXPLORER)
    expect("explorer ~/Downloads", "alias", EXPLORER + [H + "/Downloads"])
    expect("explorer .", "alias", EXPLORER + [H])
    expect("explorer My Folder", "alias", EXPLORER + [H + "/My Folder"], what="explorer <path with spaces>")
    expect("explorer shell:downloads", "folder", EXPLORER + [H + "/Downloads"])
    expect("notepad", "alias", [a("notepad")])
    expect("notepad notes.txt", "alias", [a("notepad"), H + "/notes.txt"], what="notepad <file> relative to home")
    expect("notepad.exe ~/new.txt", "alias", [a("notepad"), H + "/new.txt"], what="notepad <new file>")
    expect("mspaint", "alias", [a("paint")])
    expect("calc", "alias", [a("calc")])
    expect("calc.exe", "alias", [a("calc")])
    expect("taskmgr", "alias", [a("taskmgr")])
    expect("eventvwr", "alias", [a("eventviewer")])
    expect("eventvwr.msc", "alias", [a("eventviewer")], what=".msc is ignored")
    expect("msconfig", "alias", [a("autoruns")])
    expect("shell:startup", "alias", [a("autoruns")])
    expect("shell:Common Startup", "alias", [a("autoruns")], what="shell: with a space, any case")
    expect("shell:downloads", "folder", EXPLORER + [H + "/Downloads"])
    expect("shell:Personal", "folder", EXPLORER + [H + "/Documents"])
    expect("shell:appdata", "folder", EXPLORER + [sb.cfg])
    expect("shell:mycomputerfolder", "folder", EXPLORER, what="shell:mycomputerfolder -> This PC")
    missing("shell:nosuchfolder")
    expect("snippingtool", "alias", [a("snip")])
    for x in ("control", "control.exe", "Control Panel", "control panel"):
        expect(x, "program", [a("controlpanel")], what="%s -> the classic Control Panel (nfua-settings --control)" % x)
    for n in ("sysdm.cpl", "main.cpl", "intl.cpl", "timedate.cpl", "appwiz.cpl", "powercfg.cpl",
              "access.cpl", "hdwwiz.cpl", "srchadmin.dll", "admintools", "folders", "fonts"):
        direct = {"sysdm.cpl": "sysdm", "main.cpl": "mouseprops", "appwiz.cpl": "programs", "hdwwiz.cpl": "devmgr", "folders": "folderopts", "fonts": "fontmgr"}.get(n)
        for x in (n, "control " + n):
            if direct:
                expect(x, "program" if x.startswith("control") else "alias", [a(direct)], what="%s -> %s (own program)" % (x, direct))
            else:
                expect(x, "settings", [a("settings"), "--page", n], what="%s -> nfua-settings --page %s" % (x, n))
    expect("control desk.cpl", "settings", [a("settings"), "--page", "display"])
    for x in ("appwiz.cpl", "appwiz", "control appwiz.cpl", "control programs"):
        expect(x, "program" if x.startswith("control") else "alias", [a("programs")], what="%s -> Programs and Features" % x)
    for x in ("main.cpl", "control main.cpl", "control mouse"):
        expect(x, "program" if x.startswith("control") else "alias", [a("mouseprops")], what="%s -> Mouse Properties" % x)
    for x in ("mmsys.cpl", "mmsys", "MMSYS.CPL"):
        expect(x, "alias", [a("sound")], what="%s -> the Sound window (nfua-sound)" % x)
    for x in ("control mmsys.cpl", "control mmsys"):
        expect(x, "program", [a("sound")], what="%s -> the Sound window (nfua-sound)" % x)
    for x in ("sndvol", "sndvol.exe"):
        expect(x, "program" if x.startswith("control") else "alias", [a("mixer")],
               what="%s -> the Volume Mixer (nfua-taskbar --mixer; Settings has no sound page)" % x)
    for x in ("control.exe folders", "Control Folders"):
        expect(x, "program", [a("folderopts")], what="%s -> the Explorer's Folder Options" % x)
    expect("control intl", "settings", [a("settings"), "--page", "intl.cpl"], what="control intl -> the classic Control Panel item")
    # programs born under the new names
    for x in ("ncpa.cpl", "ncpa", "NCPA.CPL"):
        expect(x, "alias", [a("network_adapters")], what="%s -> Network Connections (nfua-network --page adapters)" % x)
    for x in ("control ncpa.cpl", "control netconnections"):
        expect(x, "program", [a("network_adapters")], what="%s -> Network Connections" % x)
    expect("control printers", "program", [a("printers")], what="control printers -> nfua-devices --printers")
    for x in ("resmon", "resmon.exe", "perfmon /res", "perfmon.exe /RES"):
        expect(x, "alias", [a("resmon")], what="%s -> the Resource Monitor (nfua-resmon)" % x)
    expect("perfmon /other", "alias", [a("perfmon")], what="perfmon with other arguments -> Computer Management")
    for x in ("cleanmgr", "cleanmgr.exe"):
        expect(x, "alias", [a("cleanup")], what="%s -> Disk Cleanup (nfua-cleanup)" % x)
    expect("keybinder", "alias", [a("keybinder")], what="keybinder -> Key Binder (nfua-keybinder)")
    for x, app, what in (("install", "installer", "App Installer (nfua-install)"),
                         ("install.exe", "installer", "App Installer (nfua-install)"),
                         ("sticky", "sticky", "Sticky Notes (nfua-sticky)"),
                         ("STICKY", "sticky", "Sticky Notes (nfua-sticky)"),
                         ("backup", "backup", "Backup and Restore (nfua-backup)"),
                         ("rstrui", "restore", "System Restore (nfua-restore)"),
                         ("rstrui.exe", "restore", "System Restore (nfua-restore)"),
                         ("sdclt", "backup_sdclt", "Backup and Restore (nfua-backup)"),
                         ("sdclt.exe", "backup_sdclt", "Backup and Restore (nfua-backup)")):
        expect(x, "alias", [a(app)], what="%s -> %s" % (x, what))
    expect("control sdclt", "program", [a("backup_sdclt")], what="control sdclt -> Backup and Restore (nfua-backup)")
    expect("ms-settings:network", "settings", [a("settings"), "--page", "network"])
    r = expect("control nosuch.cpl", "settings", [a("settings")], what="unknown applet -> Settings home")
    t.ok("note" in r, "unknown applet says so", r)
    expect("ms-settings:", "settings", [a("settings")])
    expect("ms-settings:display", "settings", [a("settings"), "--page", "display"])
    expect("ms-settings:mousetouchpad", "settings", [a("settings"), "--page", "typing"], what="familiar page name mapped")
    expect("ms-settings:taskbar", "settings", [a("settings"), "--page", "taskbar"])
    expect("ms-settings:personalization-background", "settings", [a("settings"), "--page", "background"])
    r = expect("ms-settings:nosuchpage", "settings", [a("settings")], what="unknown page -> Settings home")
    t.ok("note" in r, "unknown page says so", r)
    expect("winver", "settings", [a("settings"), "--page", "about"])
    for x in ("sysdm.cpl", "sysdm", "SYSDM.CPL", "control sysdm.cpl", "control sysdm"):
        expect(x, "program" if x.startswith("control") else "alias", [a("sysdm")], what="%s -> System Properties (nfua-sysprop)" % x)
    for x in ("system", "System", "control system"):
        expect(x, "program" if x.startswith("control") else "alias", [a("sysprops")], what="%s -> the classic System window (nfua-settings --system)" % x)
    for x, app in (("SystemPropertiesComputerName", "sysdm_name"), ("systempropertieshardware.exe", "sysdm_hw"),
                   ("SystemPropertiesAdvanced", "sysdm_adv"), ("SystemPropertiesProtection", "sysdm_prot"),
                   ("SystemPropertiesRemote", "sysdm_remote"), ("SystemPropertiesPerformance", "sysdm_perf"),
                   ("SystemPropertiesDataExecutionPrevention.exe", "sysdm_perf")):
        expect(x, "alias", [a(app)], what="%s -> nfua-sysprop (%s)" % (x, app))
    # the real table: while nfua-sysprop is missing, every System Properties name falls back to --system
    import tomllib
    real_apps = tomllib.load(open(os.path.join(HERE, "names.toml"), "rb"))["apps"]
    for key in ("sysdm", "sysdm_name", "sysdm_hw", "sysdm_adv", "sysdm_prot", "sysdm_remote", "sysdm_perf"):
        alts = real_apps[key]
        t.ok(alts[0][0] == "@cmd:nfua-sysprop" and alts[-1] == ["@cmd:nfua-settings", "--system"],
             "%s: nfua-sysprop first, nfua-settings --system as the fallback" % key, alts)
    t.ok(real_apps["network_adapters"] == [["@cmd:nfua-network", "--page", "adapters"],
                                           ["@cmd:nfua-settings", "--page", "ncpa.cpl"]],
         "network_adapters: nfua-network first, the Settings item as the fallback", real_apps["network_adapters"])
    t.ok(real_apps["resmon"][0] == ["@cmd:nfua-resmon"], "resmon: nfua-resmon", real_apps["resmon"])
    t.ok(real_apps["printers"] == [["@cmd:nfua-devices", "--printers"]], "printers: nfua-devices --printers")
    t.ok(real_apps["cleanup"] == [["@cmd:nfua-cleanup"]] and real_apps["keybinder"] == [["@cmd:nfua-keybinder"]],
         "cleanup / keybinder: their new commands")
    t.ok(real_apps["installer"] == [["@cmd:nfua-install"]] and real_apps["sticky"] == [["@cmd:nfua-sticky"]]
         and real_apps["backup"] == [["@cmd:nfua-backup"]]
         and real_apps["restore"] == [["@cmd:nfua-restore"]], "installer / sticky / backup / restore: their new commands only")
    t.ok(real_apps["backup_sdclt"] == [["@cmd:nfua-backup"], ["@cmd:nfua-settings", "--page", "sdclt"]],
         "sdclt: nfua-backup first, the Settings item it opened before as the fallback", real_apps["backup_sdclt"])
    # every other shell app by its NEW name through @cmd: / @dir: (no fixed path, no former name)
    words = [w for alts in real_apps.values() for c in alts for w in c]
    bad = [w for w in words if w.startswith("~/.local/bin/") and "shutdown-countdown" not in w]
    t.ok(not bad, "no shell app named by a fixed ~/.local/bin path", bad)
    bad = [w for w in words if w.startswith(("@cmd:", "@dir:")) and not w[5:].startswith("nfua-") and w != "@cmd:snip"]
    t.ok(not bad, "every @cmd: / @dir: names a new nfua- name", bad)
    for x in ("devmgmt.msc", "devmgmt", "hdwwiz.cpl", "control hdwwiz.cpl"):
        expect(x, "program" if x.startswith("control") else "alias", [a("devmgr")],
               what="%s -> the Device Manager (nfua-devmgr)" % x)
    expect("fsmgmt.msc", "alias", [a("sharing_adv")], what="fsmgmt.msc -> nfua-sharing --advanced shares")
    for x, page in (("firewall.cpl", "firewall.cpl"), ("control firewall.cpl", "firewall.cpl"),
):
        expect(x, "settings", [a("settings"), "--page", page], what="%s -> nfua-settings --page %s" % (x, page))
    for x, app in (("netplwiz", "netplwiz"), ("NetPlWiz.exe", "netplwiz"), ("control userpasswords2", "netplwiz"),
                   ("control userpasswords", "accounts"), ("nusrmgr.cpl", "accounts"), ("control nusrmgr.cpl", "accounts")):
        expect(x, "program" if x.startswith("control") else "alias", [a(app)], what="%s -> User Accounts (%s)" % (x, app))
    for key, first, last in (("netplwiz", ["@cmd:nfua-accounts", "--netplwiz"], ["@cmd:nfua-settings", "--page", "netplwiz"]),
                             ("accounts", ["@cmd:nfua-accounts"], ["@cmd:nfua-settings", "--page", "nusrmgr.cpl"]),
                             ("lusrmgr", ["@cmd:nfua-accounts", "--lusrmgr"], ["@cmd:nfua-compmgmt", "lusrmgr"])):
        t.ok(real_apps[key][0] == first and real_apps[key][-1] == last, "%s: nfua-accounts first, today's target as the fallback" % key, real_apps[key])
    for x, app in (("compmgmt.msc", "compmgmt"), ("compmgmt", "compmgmt"), ("lusrmgr.msc", "lusrmgr"),
                   ("perfmon.msc", "perfmon"), ("perfmon", "perfmon"), ("perfmon.exe", "perfmon"), ("PerfMon", "perfmon")):
        expect(x, "alias", [a(app)], what="%s -> Computer Management (%s)" % (x, app))
    expect("wf.msc", "alias", [a("firewall_adv")], what="wf.msc -> nfua-firewall --page advanced")
    for x in ("msinfo32", "msinfo32.exe", "MSINFO32.EXE"):
        expect(x, "alias", [a("msinfo")], what="%s -> System Information (nfua-msinfo)" % x)
    for x in ("fontview", "fontview.exe"):
        expect(x, "alias", [a("fontview")], what="%s -> the Font Viewer (nfua-fontmgr --view)" % x)
    expect("fontview Fonts/a.ttf", "alias", [a("fontview"), H + "/Fonts/a.ttf"], what="fontview <file> -> that file")
    for x in ("taskschd.msc", "taskschd", "TASKSCHD.MSC"):
        expect(x, "alias", [a("tasksched")], what="%s -> the Task Scheduler (nfua-tasksched)" % x)
    for x in ("regedit", "regedit.exe", "REGEDIT", "regedt32", "regedt32.exe"):
        expect(x, "alias", [a("regedit")], what="%s -> the Registry Editor (nfua-regedit)" % x)
    r = R("gpedit.msc")
    t.ok(not r["ok"] and r["kind"] == "unavailable" and "Group Policy" in r["message"] and r["title"] == "gpedit.msc",
         "gpedit.msc -> not available, says why", r)
    for x in ("diskmgmt.msc", "diskmgmt"):
        expect(x, "alias", [a("diskmgmt")], what="%s -> Disk Management (nfua-diskmgmt)" % x)
    for x in ("services.msc", "services", "SERVICES.MSC"):
        expect(x, "alias", [a("services")], what="%s -> Services (nfua-services)" % x)


# ---------------------------------------------------------------- power: never instant
def power_words():
    box = [sb.app("shutdown_box")]
    expect("shutdown /s", "power", [sb.app("shutdown_now")], power="shutdown",
           what="shutdown /s -> the 5 s notice with Cancel")
    expect("shutdown -s -t 0", "power", [sb.app("shutdown_now")], what="shutdown -s -t 0 -> still the notice")
    rs, so = box + ["restart"], box + ["signout"]
    expect("shutdown /r", "power", rs, power="box", choice="restart", what="shutdown /r -> the box, Restart preselected")
    expect("shutdown /g", "power", rs)
    expect("shutdown /l", "power", so, choice="signout", what="shutdown /l -> the box, Sign out preselected")
    expect("shutdown", "power", box, choice=None, what="shutdown alone -> the box, no preselection")
    expect("shutdown /h", "power", box)
    expect("shutdown /i", "power", box)
    expect("shutdown.exe /r /t 0", "power", rs)
    expect("shutdown now", "power", box, what="Linux 'shutdown now' -> the box")
    expect("shutdown -h now", "power", box)
    expect("shutdown -r now", "power", rs, what="Linux 'shutdown -r now' -> Restart preselected")
    expect("logoff", "power", so)
    expect("restart", "power", rs, what="restart -> Restart preselected")
    expect("poweroff", "power", box)
    expect("halt", "power", box)
    expect("reboot", "power", rs)
    expect("systemctl poweroff", "power", box)
    expect("systemctl reboot", "power", rs)
    expect("systemctl suspend", "power", box)
    expect("loginctl terminate-user tester", "power", so, what="loginctl terminate-user -> Sign out preselected")
    expect("xfce4-session-logout --logout", "power", so)
    expect("xfce4-session-logout --reboot", "power", rs)
    expect("sudo reboot", "power", rs)
    expect("sudo -n poweroff", "power", box)
    expect("sh -c 'sleep 1; poweroff'", "power", box, what="sh -c '...poweroff' -> the box")
    expect("consoletool && reboot", "power", rs, what="power word in a shell line -> the box")
    expect(sb.bin + "/poweroff", "power", box, what="the path of a power program -> the box")
    expect(sb.bin + "/reboot", "power", rs, what="the path of reboot -> Restart preselected")
    expect("Power App", "power", box, what=".desktop entry whose Exec powers off -> the box")
    for text in ("shutdown /r", "logoff", "reboot", "poweroff", "restart"):
        r = R(text)
        t.ok(len(r["argv"]) <= 2 and r["argv"][0] == sb.app("shutdown_box") and
             r["argv"][1:] in ([], ["restart"], ["signout"]),
             "%r: only the box, with at most a preselection" % text, r)
    r = R("shutdown /a")
    t.ok(not r["ok"] and r["kind"] == "unavailable", "shutdown /a -> explained, nothing runs", r)
    r = R("systemctl status")
    t.ok(r["kind"] == "command", "systemctl status is not a power action", r)
    sb2 = Sandbox(missing=("shutdown_box", "shutdown_now"))
    r = resolver.resolve("shutdown /s", sb2.ctx())
    t.ok(not r["ok"] and r["kind"] == "unavailable", "no Shut Down box installed -> refused, never a direct power-off", r)
    r = resolver.resolve("poweroff", sb2.ctx())
    t.ok(not r["ok"], "poweroff without the box -> refused", r)
    sb2.cleanup()


# ---------------------------------------------------------------- 3. URLs
def urls():
    expect("example.com", "url", ["xdg-open", "https://example.com"])
    expect("www.example.org/page?x=1", "url", ["xdg-open", "http://www.example.org/page?x=1"])
    expect("github.com/user/repo", "url", ["xdg-open", "https://github.com/user/repo"])
    expect("https://example.com/a b".split()[0], "url", ["xdg-open", "https://example.com/a"])
    expect("http://x.test/", "url", ["xdg-open", "http://x.test/"], what="any http:// URL")
    expect("ftp://files.example.com", "url", ["xdg-open", "ftp://files.example.com"])
    expect("mailto:someone@example.com", "url", ["xdg-open", "mailto:someone@example.com"])
    expect("localhost:8787", "url", ["xdg-open", "http://localhost:8787"])
    expect("10.0.0.20:8080", "url", ["xdg-open", "http://10.0.0.20:8080"])
    expect("printer.local:631", "url", ["xdg-open", "http://printer.local:631"])
    expect("steam://open/games", "url", ["xdg-open", "steam://open/games"], what="scheme with a handler")
    missing("nohandler://x", "nohandler://x")
    missing("notes.md", "notes.md")
    missing("run.py", "run.py")
    missing("999.1.1.1:80")


# ---------------------------------------------------------------- 4. launchers
def launchers():
    g = sb.bin + "/guitool"
    expect("google-chrome", "launcher", [g, "--new"], desktop="google-chrome", what="desktop id")
    expect("chrome", "launcher", [g, "--new"], what="'chrome' = the last part of the id")
    expect("Google Chrome", "launcher", [g, "--new"], what="Name= with a space")
    expect("chrome example.com", "launcher", [g, "--new", "example.com"], what="arguments fill %U")
    expect("steam", "launcher", [g, "-steam"])
    expect("viewer ~/Pictures/cat.png", "launcher", [sb.bin + "/viewerbin", H + "/Pictures/cat.png"], what="reverse-DNS id, %f filled")
    expect("htop", "launcher", ["xfce4-terminal", "-x", sb.bin + "/htopbin"], terminal=True,
           what="Terminal=true entry runs in a terminal")
    expect("my task manager", "launcher", [g, "--tasks"], what="Name= in any case")
    r = R("hidden-app")
    t.ok(r["kind"] != "launcher", "Hidden=true entries are not used", r)
    r = R("kde-only")
    t.ok(r["kind"] != "launcher", "OnlyShowIn=KDE entries are not used", r)
    missing("missing-prog", "missing-prog")
    expect("viewerbin", "launcher", [sb.bin + "/viewerbin"], desktop="org.example.Viewer",
           what="the program name of an entry whose Exec has no own arguments")
    r = R("guitool")
    t.ok(r["kind"] == "command", "an entry whose Exec adds its own arguments is not matched by the program name", r)


# ---------------------------------------------------------------- 5. commands, shell lines
def commands():
    b = sb.bin
    expect("consoletool", "command", ["xfce4-terminal", "--hold", "-x", b + "/consoletool"], terminal=True,
           what="console script on PATH -> terminal")
    expect("consoletool -v ~/x", "command", ["xfce4-terminal", "--hold", "-x", b + "/consoletool", "-v", H + "/x"],
           what="arguments, ~ expanded")
    expect("guitool --x", "command", [b + "/guitool", "--x"], terminal=False, what="GUI script on PATH -> no terminal")
    expect("elfconsole", "command", ["xfce4-terminal", "--hold", "-x", b + "/elfconsole"], what="console ELF -> terminal")
    if sb.gui_elf:
        expect("elfgui", "command", [b + "/elfgui"], terminal=False, what="ELF linked to libX11 -> no terminal")
    expect("xdg-open .", "command", [b + "/xdg-open", "."], what="[gui] list: xdg-open needs no terminal")
    expect("consoletool | consoletool", "shell", ["xfce4-terminal", "--hold", "-x", "sh", "-c", "consoletool | consoletool"])
    expect("guitool && guitool", "shell", ["sh", "-c", "guitool && guitool"], what="GUI shell line -> sh -c, no terminal")
    expect("cd ~/x; consoletool", "shell", ["xfce4-terminal", "--hold", "-x", "sh", "-c", "cd ~/x; consoletool"])
    expect("consoletool *.txt", "shell", None, what="glob -> shell")
    expect("FOO=1 guitool", "shell", ["sh", "-c", "FOO=1 guitool"], what="VAR=value in front -> shell")
    missing("nosuchcommand", "nosuchcommand")
    missing("nosuchcommand --arg", "nosuchcommand")
    missing("nosuchcommand | consoletool", "nosuchcommand")
    missing("xyz")
    missing("   ", kind="empty")


# ---------------------------------------------------------------- order and missing targets
def order_and_targets():
    sb.write_bin("calc", "#!/bin/sh\n")
    expect("calc", "alias", [sb.app("calc")], what="a familiar name wins over a PATH command of that name")
    sb.write_bin("notes.txt", "#!/bin/sh\n")
    r = R("notes.txt")
    t.ok(r["kind"] == "command", "PATH command before a bare home file name", r)
    os.unlink(os.path.join(sb.bin, "notes.txt"))
    sb3 = Sandbox(missing=("calc", "notepad", "explorer", "devmgr", "programs", "tasksched", "sound", "msinfo", "fontmgr", "fontview", "services", "diskmgmt", "regedit", "sharing_adv", "firewall_adv", "compmgmt", "lusrmgr", "perfmon", "accounts", "netplwiz"))
    c3 = sb3.ctx()
    r = resolver.resolve("calc", c3)
    t.ok(r["kind"] == "notfound", "a familiar name whose program is missing falls through", r)
    sb3.write_bin("notepad", "#!/usr/bin/python3\nimport PyQt6\n")
    r = resolver.resolve("notepad", resolver.Context(env=sb3.env, names=sb3.names, fstab=sb3.fstab))
    t.ok(r["kind"] == "command", "... to the next step (a PATH command of that name)", r)
    r = resolver.resolve("devmgmt.msc", c3)
    t.ok(r["kind"] == "notfound", "devmgmt.msc without nfua-devmgr -> not found", r)
    for x in ("fsmgmt.msc", "wf.msc", "compmgmt.msc", "lusrmgr.msc", "perfmon.msc", "netplwiz", "nusrmgr.cpl"):
        r = resolver.resolve(x, c3)
        t.ok(r["kind"] == "notfound", "%s without its program -> cannot find" % x, r)
    r = resolver.resolve("regedit", c3)
    t.ok(r["kind"] == "notfound", "regedit without nfua-regedit -> cannot find", r)
    r = resolver.resolve("diskmgmt.msc", c3)
    t.ok(r["kind"] == "notfound", "diskmgmt.msc without nfua-diskmgmt -> cannot find", r)
    r = resolver.resolve("services.msc", c3)
    t.ok(r["kind"] == "notfound", "services.msc without nfua-services -> cannot find", r)
    r = resolver.resolve("msinfo32", c3)
    t.ok(r["kind"] == "notfound", "msinfo32 without nfua-msinfo -> cannot find", r)
    r = resolver.resolve("mmsys.cpl", c3)
    t.ok(r["kind"] == "notfound", "mmsys.cpl without nfua-sound -> cannot find", r)
    r = resolver.resolve("taskschd.msc", c3)
    t.ok(r["kind"] == "notfound", "taskschd.msc without nfua-tasksched -> cannot find", r)
    r = resolver.resolve("appwiz.cpl", c3)
    t.ok(r["kind"] == "notfound", "appwiz.cpl without nfua-programs -> cannot find", r)
    r = resolver.resolve("~", c3)
    t.ok(r["kind"] == "folder" and r["argv"][0] == "xdg-open", "no Explorer -> folders open with xdg-open", r)
    sb3.cleanup()


# ---------------------------------------------------------------- completion
def completion():
    c = complete.Completer(ctx, ["notepad ~/todo.txt", "calc", "example.com"])
    t.eq(c.complete("note"), "notepad ~/todo.txt", "completion: history first")
    t.eq(c.complete("NOTE"), "notepad ~/todo.txt", "completion: any case")
    t.eq(c.complete("ca"), "calc", "completion: history 'calc'")
    t.eq(c.complete("msc"), "msconfig", "completion: familiar names")
    t.eq(c.complete("conso"), "consoletool", "completion: commands on PATH")
    t.eq(c.complete("google-ch"), "google-chrome", "completion: .desktop ids")
    t.eq(c.complete("~/Dow"), "~/Downloads", "completion: path in home")
    t.eq(c.complete("~/Desktop/Scr"), "~/Desktop/Screenshots", "completion: folder contents after '/'")
    t.eq(c.complete(H + "/My F"), H + "/My Folder", "completion: absolute path with a space")
    t.eq(c.complete("~/.hid"), "~/.hidden", "completion: hidden entries only when '.' is typed")
    t.eq(c.complete("~/zz"), None, "completion: nothing matches -> None")
    t.eq(c.complete("calc"), None, "completion: exact match -> nothing to add")
    # semantic autocomplete & miss suggestions (.desktop Name/GenericName/Keywords, drives, difflib)
    sb.desktop("qbittorrent", Name="qBittorrent", GenericName="BitTorrent client",
               Keywords="torrent;p2p;download;", Exec="guitool --torrent")
    sb.desktop("firefox", Name="Firefox Web Browser", GenericName="Web Browser",
               Keywords="internet;web;browser;", Exec="guitool --browser")
    mounts_file = os.path.join(sb.root, "mounts")
    mnt_torrent = os.path.join(sb.root, "media", "Torrent")
    os.makedirs(mnt_torrent, exist_ok=True)
    # use /run/media/... prefix inside a custom mounts file
    with open(mounts_file, "w") as f:
        f.write("/dev/sda1 /run/media/tester/Torrent ext4 rw 0 0\n")
    exp_cfg = os.path.join(sb.cfg, "nfua", "explorer")
    os.makedirs(exp_cfg, exist_ok=True)
    with open(os.path.join(exp_cfg, "config.json"), "w") as f:
        f.write('{"letters": {"torrent": "G:"}}')
    c_sem = complete.Completer(resolver.Context(env=dict(sb.env, NFUA_RUN_MOUNTS=mounts_file),
                                                names=sb.names, fstab=sb.fstab), [])
    sugs = c_sem.suggest("torrent")
    t.ok(any(s["label"] == "qBittorrent" and s["run_text"] == "qbittorrent" for s in sugs),
         "semantic suggest matches .desktop Keywords (torrent -> qBittorrent)", sugs)
    t.ok(any(s["label"] == "Torrent (G:)" and s["run_text"] == "/run/media/tester/Torrent" for s in sugs),
         "semantic suggest matches mounted drive labels with drive letter", sugs)
    t.ok(any(s["label"] == "Firefox Web Browser" for s in c_sem.suggest("browser")),
         "semantic suggest matches .desktop GenericName/Keywords (browser -> Firefox)", c_sem.suggest("browser"))
    miss_sugs = complete.suggest_for_miss("torrent", c_sem.ctx, limit=3)
    t.ok(1 <= len(miss_sugs) <= 3 and any(s["run_text"] == "qbittorrent" for s in miss_sugs),
         "miss suggestions return up to 3 items including qbittorrent", miss_sugs)
    fuzzy_sugs = complete.suggest_for_miss("notpad", c_sem.ctx, limit=3)
    t.ok(any(s["run_text"] == "notepad" for s in fuzzy_sugs),
         "fuzzy difflib suggests notepad for typo 'notpad'", fuzzy_sugs)
    r_miss = resolver.resolve("torrent", c_sem.ctx)
    t.ok(not r_miss["ok"] and r_miss["kind"] == "notfound",
         "unrecognized keyword never auto-resolves as a launchable guess", r_miss)


def real_table():
    """The real names.toml with the real programs: every [apps] key that exists resolves."""
    path = os.pathsep.join([os.environ.get("PATH", "/usr/bin:/bin"), os.path.join(REAL_HOME, ".local", "bin")])
    real = resolver.Context(env=dict(sb.env, PATH=path), names=os.path.join(HERE, "names.toml"), fstab=sb.fstab)
    for name in ("cmd", "explorer", "notepad", "calc", "taskmgr", "control", "eventvwr", "msconfig",
                 "snippingtool", "winver", "shutdown /s", "shutdown", "logoff"):
        r = resolver.resolve(name, real)
        t.ok(r["ok"] and r["kind"] in ("alias", "settings", "power", "program"), "real table: %r resolves (%s)" % (name, " ".join(r.get("argv", []))), r)
    # other apps by their NEW names through nfua_common.apps: the new folder / command if it
    # exists, else the former one (works before and after each app's rename)
    exp = real.app("explorer")
    t.ok(exp is not None and exp[1] == os.path.join(shell_apps.folder("nfua-explorer"), "run.py"),
         "real table: explorer through @dir: (%s)" % (exp,), exp)
    t.ok(real.word("@dir:nfua-nosuchapp/run.py") is None, "@dir: of an app that is not there -> None")
    # @cmd: before and after an app's rename (stand-ins in a folder of their own)
    olds = shell_apps.names("nfua-calc", "command")[1:]
    cdir = os.path.join(sb.root, "cmdtest")
    os.makedirs(cdir)
    env = dict(sb.env, PATH=cdir)
    c = resolver.Context(env=env, names=os.path.join(HERE, "names.toml"), fstab=sb.fstab)
    t.ok(c.word("@cmd:nfua-calc") is None and c.app("calc") is None, "@cmd: of an app with no command -> not there")
    if olds:
        sb.write_file(os.path.join(cdir, olds[0]), "#!/bin/sh\n", 0o755)
        c = resolver.Context(env=env, names=os.path.join(HERE, "names.toml"), fstab=sb.fstab)
        t.eq(c.word("@cmd:nfua-calc"), os.path.join(cdir, olds[0]), "@cmd: before the rename -> the former command")
    sb.write_file(os.path.join(cdir, "nfua-calc"), "#!/bin/sh\n", 0o755)
    c = resolver.Context(env=env, names=os.path.join(HERE, "names.toml"), fstab=sb.fstab)
    t.eq(c.word("@cmd:nfua-calc"), os.path.join(cdir, "nfua-calc"), "@cmd: after the rename -> the new command")
    t.eq(resolver.resolve("calc.exe", c).get("argv"), [os.path.join(cdir, "nfua-calc")], "calc.exe -> the new command")
    # install / sticky / backup / sdclt / ncpa.cpl: stand-ins on PATH, resolved through nfua_common.apps
    ndir = os.path.join(sb.root, "newapps")
    os.makedirs(ndir)
    nenv = dict(sb.env, PATH=ndir)
    c = resolver.Context(env=nenv, names=os.path.join(HERE, "names.toml"), fstab=sb.fstab)
    for x, cmd in (("install", "nfua-install"), ("sticky", "nfua-sticky"), ("backup", "nfua-backup"), ("sdclt", "nfua-backup"),
                   ("rstrui", "nfua-restore")):
        r = resolver.resolve(x, c)
        t.ok(not r["ok"] and r["kind"] == "notfound" and r["message"] == resolver.NOT_FOUND % x,
             "%s with no %s -> the usual 'cannot find' message" % (x, cmd), r)
    sb.write_file(os.path.join(ndir, "nfua-settings"), "#!/bin/sh\n", 0o755)
    c = resolver.Context(env=nenv, names=os.path.join(HERE, "names.toml"), fstab=sb.fstab)
    for x in ("sdclt", "control sdclt"):
        r = resolver.resolve(x, c)
        t.ok(r["ok"] and r.get("argv") == [os.path.join(ndir, "nfua-settings"), "--page", "sdclt"],
             "%s with no nfua-backup -> the Settings item it opened before" % x, r)
    r = resolver.resolve("backup", c)
    t.ok(not r["ok"] and r["kind"] == "notfound", "backup with no nfua-backup -> 'cannot find' (no fallback)", r)
    for cmd in ("nfua-install", "nfua-sticky", "nfua-backup", "nfua-network", "nfua-restore", "nfua-sysprop"):
        sb.write_file(os.path.join(ndir, cmd), "#!/bin/sh\n", 0o755)
    c = resolver.Context(env=nenv, names=os.path.join(HERE, "names.toml"), fstab=sb.fstab)
    for x, argv in (("install", ["nfua-install"]), ("install.exe", ["nfua-install"]), ("sticky", ["nfua-sticky"]),
                    ("backup", ["nfua-backup"]), ("sdclt", ["nfua-backup"]), ("control sdclt", ["nfua-backup"]),
                    ("ncpa.cpl", ["nfua-network", "--page", "adapters"]), ("rstrui", ["nfua-restore"]),
                    ("rstrui.exe", ["nfua-restore"]),
                    ("SystemPropertiesProtection", ["nfua-sysprop", "--tab", "protection"])):
        r = resolver.resolve(x, c)
        want = [os.path.join(ndir, argv[0])] + argv[1:]
        t.ok(r["ok"] and r.get("argv") == want, "%s -> %s (stand-in on PATH)" % (x, " ".join(argv)), r)
    # the table for other apps (nfua-run --table)
    tb = resolver.table(real)
    t.ok(isinstance(tb.get("apps"), dict) and tb["apps"].get("explorer") == exp and "names" in tb
         and not any(isinstance(v, list) and v and isinstance(v[0], list) for v in tb["apps"].values()),
         "--table: every [apps] entry resolved to one command line (or null)", tb.get("apps"))
    with open(os.path.join(HERE, "names.toml"), "rb") as f:
        shipped = resolver.tomllib.load(f).get("smb", {})
    t.ok(shipped.get("aliases") == {}, "real table: no [smb] aliases shipped", shipped)
    merged = resolver.merge_tables({"smb": {"aliases": {"a": "1"}}, "x": 1},
                                   {"smb": {"aliases": {"b": "2"}}, "x": 2})
    t.ok(merged == {"smb": {"aliases": {"a": "1", "b": "2"}}, "x": 2}, "user names.toml merges table by table", merged)


for fn in (paths, smb, known_names, power_words, urls, launchers, commands, order_and_targets, completion, real_table):
    t.section(fn)
sb.cleanup()
sys.exit(t.finish())
