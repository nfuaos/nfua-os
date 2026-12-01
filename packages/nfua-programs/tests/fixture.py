#!/usr/bin/env python3
"""Build the stand-in machine of the test sandbox: a fake package database, the stand-in tools,
launchers, a process tree, an apt history, hand-installed programs, a Steam library.

    fixture.py ROOT HOME        (HOME must be a throwaway folder: never the real one)

ROOT gets the system side (/usr/share/applications, /var/lib/dpkg/info, /proc, /opt ...), HOME
the user's side. Tools: ROOT/bin (symlinks to tests/fakebin.py). Use with
NFUA_PROGRAMS_ROOT=ROOT NFUA_PROGRAMS_BIN=ROOT/bin HOME=HOME NFUA_PROGRAMS_SHELL_DIR=HOME/shell.
The user's own protected list goes to HOME/.config/nfua/programs/protected.toml. The user's shell
(HOME/shell) has the new folder names, plus the shell's `legacy-names.txt` rows of its apps,
taken from the real transition table (nfua_common.apps), so a test can give a folder its old
name back: `old_name(new)`.
"""

import json
import os
import pwd
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import wire  # noqa: E402,F401  (puts nfua_common on the path)
import elfstub  # noqa: E402
TOOLS = ("apt-get", "apt-cache", "dpkg-query", "snap", "flatpak", "pkexec", "sudo", "steam",
         "check-patches", "gio", "git")
DAY = 86400
T0 = 1793000000          # 2026-10-26, a fixed "now" for file dates


CPU_OLD = ("fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr sse sse2 ss ht "
           "syscall nx rdtscp lm constant_tsc pni pclmulqdq monitor vmx est ssse3 cx16 pcid sse4_1 sse4_2 x2apic "
           "popcnt xsave avx f16c lahf_lm fsgsbase smep erms xsaveopt")     # a laptop processor without AVX2
CPU_V3 = CPU_OLD + " fma movbe abm bmi1 bmi2 avx2 aes sha_ni"                 # with AVX2 (x86-64-v3)


def cpuinfo(*flag_lines):
    """A stand-in /proc/cpuinfo: one block per processor."""
    return "".join("processor\t: %d\nmodel name\t: Test CPU\nflags\t\t: %s\n\n" % (i, f)
                   for i, f in enumerate(flag_lines))


def pkg(version="1.0-1", size_kb=100, **kw):
    d = {"version": version, "size_kb": size_kb}
    d.update(kw)
    return d


def packages():
    P = {}
    base = dict(auto=False, origin="Ubuntu")
    # --- the system
    P["libc6"] = pkg("2.43-1", 13000, priority="required", section="libs", **base)
    P["bash"] = pkg("5.3-1", 7000, essential=True, priority="required", section="shells", **base)
    P["systemd"] = pkg("259-1", 30000, priority="important", section="admin", depends=["libc6"], files=["/usr/lib/systemd/systemd"], **base)
    P["sed"] = pkg("4.9-2", 900, essential=True, section="utils", **base)
    P["tar"] = pkg("1.35-1", 1000, priority="required", section="utils", **base)
    P["sudo"] = pkg("1.9.17-1", 2500, section="admin", **base)
    P["apt"] = pkg("3.2.1", 4000, priority="important", section="admin", **base)
    P["dpkg"] = pkg("1.23.1", 6000, essential=True, priority="required", section="admin", **base)
    P["python3"] = pkg("3.14.0-1", 90, section="python", **base)
    P["libqt6core6t64"] = pkg("6.10.2-1", 6000, section="libs", auto=True, origin="Ubuntu",
                              files=["/usr/lib/x86_64-linux-gnu/libQt6Core.so.6"])
    P["python3-pyqt6"] = pkg("6.10.0-1", 12000, section="python", depends=["python3", "libqt6core6t64"], **base)
    P["libshellonly1"] = pkg("0.5-1", 300, section="libs", auto=False, origin="Ubuntu", files=["/usr/lib/libshellonly.so.1"])
    P["xserver-xorg-core"] = pkg("21.1.22-1", 4000, section="x11", files=["/usr/lib/xorg/Xorg"], **base)
    P["lightdm"] = pkg("1.32.0-6", 850, section="x11", files=["/usr/sbin/lightdm"], **base)
    P["libxfce4ui-2-0"] = pkg("4.20.2-1", 700, section="libs", auto=True, origin="Ubuntu")
    P["xfwm4"] = pkg("4.20.0-1", 3000, section="xfce", depends=["libxfce4ui-2-0", "themepack"],
                     files=["/usr/share/applications/xfce-wm-settings.desktop", "/usr/bin/xfwm4"], **base)
    P["xfce4-session"] = pkg("4.20.4-1", 2000, section="xfce", depends=["xfwm4"], files=["/usr/bin/xfce4-session"], **base)
    P["xfce4-settings"] = pkg("4.20.1-1", 5700, section="xfce", files=["/usr/bin/xfsettingsd"], **base)
    P["linux-image-7.0.0-43-generic"] = pkg("7.0.0-43.43", 15000, section="kernel", **base)
    P["nvidia-driver-595-open"] = pkg("595.99.02-0ubuntu1", 1500, section="non-free/libs", **base)
    P["network-manager"] = pkg("1.54.0-1", 7000, section="net", **base)
    P["pipewire"] = pkg("1.4.9-1", 300, section="sound", **base)
    P["grub-efi-amd64"] = pkg("2.14-1", 200, section="admin", **base)
    P["claude-desktop"] = pkg("5.11492.5", 640000, section="utils", origin="Anthropic PBC",
                              maintainer="Anthropic <support@anthropic.example>",
                              files=["/usr/share/applications/com.anthropic.Claude.desktop"])
    P["libnative-data"] = pkg("1.0", 50, section="libs", auto=False, origin="Ubuntu", arch="all")
    P["libmulti1:i386"] = pkg("1.0-1", 400, section="libs", auto=False, origin="Ubuntu", arch="i386")
    P["base-cli"] = pkg("2.0", 900, section="utils", **base)                       # manual, but from the OS installer
    P["oldconf"] = pkg("0.1", 10, status="rc", origin="Ubuntu")                     # only configuration files left
    # --- programs
    P["themepack"] = pkg("3.1-2", 2200, section="x11", homepage="https://themepack.example",
                         summary="themes the window manager cannot live without",
                         files=["/usr/share/applications/themepack.desktop"], **base)
    P["notes-app"] = pkg("2:4.5.1-0ubuntu2", 5400, section="editors", conffiles=True, homepage="https://notes.example/help",
                         summary="simple note taking", files=["/usr/share/applications/org.example.Notes.desktop", "/usr/bin/notes-app",
                                                     "/usr/lib/x86_64-linux-gnu/glibc-hwcaps/x86-64-v3/libnotes.so.1"], **base)
    P["libmedia1"] = pkg("0.41-2", 4100, section="libs", auto=True, origin="Ubuntu")
    P["media-player"] = pkg("0.41.0-2ubuntu4", 3600, section="video", depends=["libmedia1"], conffiles=True,
                            summary="plays films", files=["/usr/share/applications/media-player.desktop", "/usr/bin/media-player"], **base)
    P["media-player-plugins"] = pkg("0.41.0-2ubuntu4", 800, section="video", depends=["media-player"], auto=False, origin="Ubuntu")
    P["browser-stable"] = pkg("157.0.8103.78-1", 462000, section="web", origin="Example LLC", homepage="https://browser.example",
                              maintainer="Browser Linux Team <linux@browser.example>",
                              files=["/usr/share/applications/browser.desktop", "/opt/example/browser/browser"])
    P["heldapp"] = pkg("1.2.3", 2000, section="utils", hold=True, files=["/usr/share/applications/heldapp.desktop"], **base)
    P["failapp"] = pkg("0.9", 1200, section="utils", fail=True, files=["/usr/share/applications/failapp.desktop"], **base)
    P["bigsuite"] = pkg("7.0", 9000, section="office", files=["/usr/share/applications/bigsuite.desktop"], **base)
    for i in range(1, 13):
        P["bigsuite-part%02d" % i] = pkg("7.0", 500, section="office", depends=["bigsuite"], auto=False, origin="Ubuntu")
    P["swapper"] = pkg("1.0", 300, section="utils", replaced_by="swapper-alt", files=["/usr/share/applications/swapper.desktop"], **base)
    P["xdotool"] = pkg("1.2-3", 40, section="x11", summary="a protected helper installed on purpose, without launcher", **base)
    P["cli-tool"] = pkg("1.37.0-4", 2000, section="net", summary="a command line tool installed on purpose", **base)
    P["libdev-thing-dev"] = pkg("1.0", 100, section="libdevel", **base)             # on purpose, but a -dev package
    P["nolauncher-auto"] = pkg("1.0", 100, section="utils", auto=True, origin="Ubuntu")
    P["cli-tool"]["depends"] = ["nolauncher-auto"]
    P["localdeb"] = pkg("150-104a", 0, section="net", maintainer="Parsnip Cloud, Inc. <team@parsnip.example>",
                        files=["/usr/share/applications/localdeb.desktop"])           # dpkg -i: no origin, no size
    P["snapd"] = pkg("2.74", 100000, section="admin", files=[], **base)
    return P


LAUNCHERS = {       # system launchers: file -> (Name, Exec, Icon, extra lines)
    "themepack.desktop": ("Theme Pack", "themepack", "preferences-desktop-theme", ""),
    "org.example.Notes.desktop": ("Notes", "notes-app %F", "accessories-text-editor", ""),
    "media-player.desktop": ("Media Player", "media-player %U", "multimedia-video-player", ""),
    "browser.desktop": ("Example Browser", "/opt/example/browser/browser %U", "web-browser", ""),
    "heldapp.desktop": ("Held App", "heldapp", "applications-utilities", ""),
    "failapp.desktop": ("Fail App", "failapp", "applications-utilities", ""),
    "bigsuite.desktop": ("Big Suite", "bigsuite", "applications-office", ""),
    "swapper.desktop": ("Swapper", "swapper", "applications-utilities", ""),
    "localdeb.desktop": ("Local Deb", "localdeb", "applications-internet", ""),
    "com.anthropic.Claude.desktop": ("Claude", "claude-desktop %U", "claude-desktop", ""),
    "xfce-wm-settings.desktop": ("Window Manager", "xfwm4-settings", "xfwm4", "OnlyShowIn=XFCE;\nCategories=XFCE;Settings;X-XFCE-SettingsDialog;\n"),
    "com.vendor.suite.desktop": ("Vendor Suite", "@ROOT@/opt/vendorsuite/bin/suite %u", "vendor-suite", ""),
    "com.vendor.suite-Installer.desktop": ("Uninstall Vendor Suite", "@ROOT@/opt/vendorsuite/uninstall", "vendor-suite", ""),
}

HISTORY = """
Start-Date: 2026-10-01  10:00:00
Commandline: apt-get --yes -oDebug::pkgDepCache::AutoInstall=yes install base-cli themepack notes-app
Install: base-cli:amd64 (2.0), themepack:amd64 (3.1-2), notes-app:amd64 (2:4.5.0-0ubuntu1), libc6:amd64 (2.43-1, automatic)
End-Date: 2026-10-01  10:05:00

Start-Date: 2026-10-10  09:00:00
Commandline: apt-get install -y cli-tool libdev-thing-dev
Requested-By: tester (1000)
Install: cli-tool:amd64 (1.37.0-4), libdev-thing-dev:amd64 (1.0), nolauncher-auto:amd64 (1.0, automatic)
End-Date: 2026-10-10  09:00:09

Start-Date: 2026-10-11  09:00:00
Commandline: apt-get install -y xdotool
Requested-By: tester (1000)
Install: xdotool:amd64 (1.2-3)
End-Date: 2026-10-11  09:00:02

Start-Date: 2026-10-20  06:11:00
Commandline: /usr/bin/unattended-upgrade
Upgrade: notes-app:amd64 (2:4.5.0-0ubuntu1, 2:4.5.1-0ubuntu2), libc6:amd64 (2.42-9, 2.43-1)
End-Date: 2026-10-20  06:11:40

Start-Date: 2026-10-22  18:30:00
Commandline: apt-get install -y --only-upgrade browser-stable
Requested-By: tester (1000)
Upgrade: browser-stable:amd64 (157.0.8103.50-1, 157.0.8103.78-1)
End-Date: 2026-10-22  18:30:31
"""


def write(path, text="", mode=None, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)
    if mtime:
        os.utime(path, (mtime, mtime))


def desktop(name, exec_, icon, extra=""):
    return "[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nIcon=%s\n%s" % (name, exec_, icon, extra)


def hold_lock(root, path, pid):
    """A stand-in for a held apt/dpkg lock: the lock file below root and its line in
    root/proc/locks (as the kernel writes it; pid -1 = an OFD lock). pid None removes them all."""
    locks = os.path.join(root, "proc", "locks")
    if pid is None:
        if os.path.exists(locks):
            os.unlink(locks)
        return
    f = root + path
    os.makedirs(os.path.dirname(f), exist_ok=True)
    open(f, "a").close()
    st = os.stat(f)
    os.makedirs(os.path.dirname(locks), exist_ok=True)
    with open(locks, "a") as out:
        out.write("1: POSIX  ADVISORY  WRITE %d %02x:%02x:%d 0 EOF\n" % (pid, os.major(st.st_dev), os.minor(st.st_dev), st.st_ino))


def proc(root, pid, comm, ppid, uid, exe, cmdline=(), maps=()):
    d = os.path.join(root, "proc", str(pid))
    os.makedirs(d, exist_ok=True)
    write(os.path.join(d, "status"), "Name:\t%s\nPPid:\t%d\nUid:\t%d\t%d\t%d\t%d\n" % (comm, ppid, uid, uid, uid, uid))
    if exe:
        if os.path.lexists(os.path.join(d, "exe")):
            os.unlink(os.path.join(d, "exe"))
        os.symlink(root + exe, os.path.join(d, "exe"))
    with open(os.path.join(d, "cmdline"), "wb") as f:
        f.write(b"\0".join(c.encode() for c in cmdline) + b"\0")
    write(os.path.join(d, "maps"), "".join("7f00-7f01 r-xp 00000000 08:01 1 %s\n" % m for m in maps))



def old_name(new):
    """NEW's old folder name from the real transition table ("" when it has none)."""
    from nfua_common import apps
    olds = apps.names(new, "folder")[1:]
    return olds[0] if olds else ""

def build(root, home):
    real_home = pwd.getpwuid(os.getuid()).pw_dir
    if os.path.realpath(home) == os.path.realpath(real_home) or not os.path.realpath(home).startswith(("/tmp/", real_home + "/.cache/")):
        sys.exit("fixture: HOME must be a throwaway folder under /tmp or ~/.cache")
    if not os.path.realpath(root).startswith(("/tmp/", real_home + "/.cache/")):
        sys.exit("fixture: ROOT must be under /tmp or ~/.cache")
    uid = os.getuid()
    P = packages()
    for n, p in P.items():
        if p.get("status", "ii") == "ii":
            write(root + "/var/lib/dpkg/info/%s.list" % n, "\n".join(p.get("files", [])) + "\n",
                  mtime=T0 - (hash(n) % 20) * DAY if False else T0 - (sum(map(ord, n)) % 20) * DAY)
        for f in p.get("files", []):
            if not f.endswith(".desktop"):
                write(root + f, "#!/bin/sh\n", 0o755)
    for f, (name, ex, icon, extra) in LAUNCHERS.items():
        write(root + "/usr/share/applications/" + f, desktop(name, ex.replace("@ROOT@", root), icon, extra))
    # the processor (a desktop one with AVX2, no AVX-512, like this PC) and marked program files:
    # media-player is built for x86-64-v3 (AVX2), notes-app for the baseline, and a v3 copy of a
    # library notes-app picks only on processors that have it (never counted)
    write(root + "/proc/cpuinfo", cpuinfo(CPU_V3, CPU_V3))
    elfstub.write(root + "/usr/bin/media-player", 3)
    elfstub.write(root + "/usr/bin/notes-app", 1)
    elfstub.write(root + "/usr/lib/x86_64-linux-gnu/glibc-hwcaps/x86-64-v3/libnotes.so.1", 3)
    db = {"packages": P, "lock": False, "sudo_denies": False,
          "patches": {"browser-stable": "Browser pop-ups off"},
          "snaps": {"snapd": {"version": "2.74", "rev": "25000", "publisher": "canonical**", "notes": "snapd"},
                    "core22": {"version": "20260101", "rev": "2100", "publisher": "canonical**", "notes": "base"},
                    "hello-snap": {"version": "3.2", "rev": "77", "publisher": "example-dev", "notes": "-"}},
          "flatpaks": [
              {"application": "org.example.Paint", "name": "Example Paint", "version": "2.1", "size": "310.5 MB",
               "origin": "flathub", "installation": "user", "ref": "app/org.example.Paint/x86_64/stable"},
              {"application": "org.example.Viewer", "name": "Example Viewer", "version": "9", "size": "42.0 MB",
               "origin": "flathub", "installation": "system", "ref": "app/org.example.Viewer/x86_64/stable"},
              {"application": "org.freedesktop.Platform", "name": "Freedesktop Platform", "version": "25.08", "size": "1.2 GB",
               "origin": "flathub", "installation": "system", "ref": "runtime/org.freedesktop.Platform/x86_64/25.08", "runtime": True}]}
    write(root + "/fakedb.json", json.dumps(db, indent=1))
    write(root + "/calls.log", "")
    os.makedirs(root + "/bin", exist_ok=True)
    for t in TOOLS:
        link = os.path.join(root, "bin", t)
        if os.path.lexists(link):
            os.unlink(link)
        os.symlink(os.path.join(HERE, "fakebin.py"), link)
    write(root + "/var/log/apt/history.log", HISTORY)
    write(root + "/var/lib/apt/extended_states", "".join(
        "Package: %s\nArchitecture: %s\nAuto-Installed: 1\n\n" % (n.split(":")[0], p.get("arch", "amd64"))
        for n, p in sorted(P.items()) if p.get("auto")))
    # apt's local cache: notes-app is there (repairable), media-player is not
    write(root + "/var/cache/apt/archives/notes-app_2%3a4.5.1-0ubuntu2_amd64.deb", "deb")
    # snap and flatpak files
    for n, rev, size in (("snapd", "25000", 40000000), ("core22", "2100", 70000000), ("hello-snap", "77", 12345678)):
        p = root + "/var/lib/snapd/snaps/%s_%s.snap" % (n, rev)
        write(p, "")
        os.truncate(p, size)
        os.utime(p, (T0 - 3 * DAY, T0 - 3 * DAY))
    write(root + "/var/lib/snapd/desktop/applications/hello-snap_hello.desktop", desktop("Hello Snap", "/snap/bin/hello-snap", "hello"))
    os.makedirs(root + "/var/lib/flatpak/app/org.example.Viewer", exist_ok=True)
    os.makedirs(home + "/.local/share/flatpak/app/org.example.Paint", exist_ok=True)
    # --- processes: systemd(1) -> lightdm(300) -> xfce4-session(400) -> this program(500)
    proc(root, 1, "systemd", 0, 0, "/usr/lib/systemd/systemd")
    proc(root, 300, "lightdm", 1, 0, "/usr/sbin/lightdm")
    proc(root, 310, "Xorg", 300, 0, "/usr/lib/xorg/Xorg")
    proc(root, 400, "xfce4-session", 300, uid, "/usr/bin/xfce4-session")
    proc(root, 410, "xfsettingsd", 400, uid, "/usr/bin/xfsettingsd")
    proc(root, 420, "notes-app", 400, uid, "/usr/bin/notes-app")              # an application: not protected by running
    proc(root, 430, "python3", 400, uid, "", ["python3", home + "/shell/nfua-calc/run.py"],
         ["/usr/lib/x86_64-linux-gnu/libQt6Core.so.6", "/usr/lib/libshellonly.so.1", "/home/x/not-packaged.so"])
    proc(root, 500, "python3", 400, uid, "")
    if os.path.lexists(root + "/proc/self"):
        os.unlink(root + "/proc/self")
    os.symlink("500", root + "/proc/self")
    # --- hand-installed programs
    apps = home + "/.local/share/applications"
    write(home + "/.local/opt/handtool/handtool", "#!/bin/sh\n", 0o755)
    write(home + "/.local/opt/handtool/data/big.bin", "x" * 300000)
    write(home + "/.local/bin/handtool", '#!/bin/bash\nexec %s/.local/opt/handtool/handtool "$@"\n' % home, 0o755)
    write(apps + "/handtool.desktop", desktop("Hand Tool", home + "/.local/bin/handtool", "handtool"))
    write(home + "/.local/share/icons/hicolor/48x48/apps/handtool.png", "png")
    write(home + "/Applications/Sketch-1.2.3.AppImage", "\x7fELF\x02\x01\x01\x00AI\x02" + "x" * 5000, 0o755, mtime=T0 - 5 * DAY)
    write(apps + "/sketch.desktop", desktop("Sketch", home + "/Applications/Sketch-1.2.3.AppImage %U", "sketch"))
    write(home + "/.local/opt/nolauncher/run", "#!/bin/sh\n", 0o755)
    write(home + "/Downloads/Old Game/launch.sh", "#!/bin/sh\n", 0o755)          # a game unpacked in Downloads
    elfstub.write(home + "/Downloads/Old Game/game.bin", 4)          # its program file: built for x86-64-v4
    write(home + "/Downloads/loose-file.txt", "keep me")
    write(apps + "/old-game.desktop", desktop("Old Game", '"%s/Downloads/Old Game/launch.sh"' % home,
                                               home + "/Downloads/Old Game/icon.png"))
    write(home + "/VideoTool/video-tool", "#!/bin/sh\n", 0o755)
    write(apps + "/video-tool.desktop", desktop("Video Tool", home + "/VideoTool/video-tool %U", "mpv"))
    # the user's own additions to the protected set (untracked file, merged with protected.toml)
    cfg = os.environ.get("XDG_CONFIG_HOME") or ""
    cfg = cfg if cfg.startswith(home.rstrip("/") + "/") else home + "/.config"
    write(cfg + "/nfua/programs/protected.toml",
          '[[packages]]\nwhy = "the Claude desktop app"\nnames = ["claude-desktop"]\n\n'
          '[[packages]]\nwhy = "part of this desktop\'s set-up"\nnames = ["xdotool"]\n\n'
          '[[paths]]\nwhy = "Video Tool, the default video player (built by hand)"\npaths = ["~/VideoTool"]\n')
    # a vendor program in /opt that is not the user's to move, with its own uninstaller
    write(root + "/opt/vendorsuite/bin/suite", "#!/bin/sh\n", 0o755)
    write(root + "/opt/vendorsuite/uninstall", "#!/bin/sh\n", 0o755)
    os.makedirs(root + "/opt/example/browser", exist_ok=True)
    os.chmod(root + "/opt", 0o555)
    # --- the user's shell (protected rows)
    write(home + "/shell/nfua-shell/apps.toml",
          '[[app]]\nid = "calc"\nname = "Calculator"\ndir = "nfua-calc"\nkind = "ondemand"\n'
          '[[app]]\nid = "taskbar"\nname = "Taskbar"\ndir = "nfua-taskbar"\nkind = "resident"\n')
    write(home + "/shell/nfua-shell/legacy-names.txt",
          "".join("folder %s %s\n" % (n, old_name(n)) for n in ("nfua-calc", "nfua-taskbar") if old_name(n)))
    write(home + "/shell/nfua-calc/run.py", "print(1)\n")
    write(home + "/shell/nfua-taskbar/run.py", "print(1)\n")
    write(apps + "/nfua-calc.desktop", desktop("Calculator", "/usr/bin/python3 %s/shell/nfua-calc/run.py" % home, "accessories-calculator"))
    # a user launcher over a packaged one (same file name), and a hidden helper
    write(apps + "/media-player.desktop", desktop("Media Player (mine)", "media-player --fs %U", "multimedia-video-player"))
    write(apps + "/hidden.desktop", desktop("Hidden Helper", "true", "none", "NoDisplay=true\n"))
    # --- Steam
    write(home + "/.steam/steam/steamapps/libraryfolders.vdf", '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s/.steam/steam"\n\t}\n}\n' % home)
    write(home + "/.steam/steam/steamapps/appmanifest_730.acf",
          '"AppState"\n{\n\t"appid"\t\t"730"\n\t"name"\t\t"Counter-Strike 2"\n\t"installdir"\t\t"CS2"\n\t"LastUpdated"\t\t"%d"\n'
          '\t"SizeOnDisk"\t\t"73652209307"\n\t"buildid"\t\t"26598758"\n}\n' % (T0 - 2 * DAY))
    write(home + "/.steam/steam/steamapps/appmanifest_1493710.acf",
          '"AppState"\n{\n\t"appid"\t\t"1493710"\n\t"name"\t\t"Proton Experimental"\n\t"installdir"\t\t"Proton"\n'
          '\t"LastUpdated"\t\t"0"\n\t"SizeOnDisk"\t\t"1700000000"\n\t"buildid"\t\t"1"\n}\n')
    write(apps + "/Counter-Strike 2.desktop", desktop("Counter-Strike 2", "steam steam://rungameid/730", "steam_icon_730"))
    return root


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(build(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])))
