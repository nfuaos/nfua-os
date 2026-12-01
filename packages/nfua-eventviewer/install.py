#!/usr/bin/env python3
"""Install Event Viewer and its tray watcher for this user (user space only, no root part):

  ~/.local/bin/nfua-eventviewer                          launcher of the viewer (eventviewer.py)
  ~/.local/share/applications/nfua-eventviewer.desktop   menu entry, with icons of slot eventviewer.app
  ~/.config/autostart/nfua-eventviewer-watcher.desktop   the tray watcher at sign-in

Old names are no longer created (phase 4 wave 2c): an old command link, hidden old menu entry or
switched-off old autostart entry left by an earlier version is left alone (the coordinator's
clean-up removes them) and a missing one is not a problem for --status; --undo still puts back
what was there before the rename.  Settings are copied by the apps themselves at their next
start (oldnames.migrate).

    install.py            install / update
    install.py --status   what is installed
    install.py --undo     exact undo: what was there before comes back
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else: code in /usr/lib/nfua/nfua-eventviewer with the journal reader evtread
                          compiled from evtread.c there (installed paths, never the checked-in binary),
                          /usr/bin/nfua-eventviewer, the menu entry, the icons of icons/app byte for
                          byte, the watcher's login entry in the NFUA session's autostart folder;
                          nothing in a home folder
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import libpath  # noqa: E402,F401
import oldnames  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

APP = "nfua-eventviewer"
WATCHER = "nfua-eventviewer-watcher"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE,
                               state_file=os.path.join(paths.config_dir(oldnames.APP), "install-state.json"))


def icon_files():
    """{size: picture file} of slot eventviewer.app: the user's set picture carried in icons/app."""
    import appicon
    have = appicon.files()
    return {z: have[z] for z in SIZES}


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name="Event Viewer", GenericName="System Log Viewer",
                Comment="Read the system journal: errors, warnings and events of every service",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False, StartupWMClass=APP,
                Categories=["System", "Monitor"], Keywords=["journal", "log", "logs", "events", "errors"])


def watcher_keys(folder):
    """The watcher's login entry keys, its code in FOLDER (this checkout or the package's folder)."""
    return dict(Name="Event Viewer tray watcher",
                Comment="Tray badge for new Critical and Error events of the journal",
                Exec="/usr/bin/python3 " + os.path.join(folder, "watcher.py"), Icon=APP, Terminal=False)


def _ensure_helper():
    """Compile evtread from evtread.c on demand if absent or older (silently, so output matches)."""
    src = os.path.join(HERE, "evtread.c")
    exe = os.path.join(HERE, "evtread")
    if not os.path.isfile(src):
        return
    try:
        if os.access(exe, os.X_OK) and os.path.getmtime(exe) >= os.path.getmtime(src):
            return
        import shutil
        import subprocess
        if shutil.which("gcc"):
            tmp = "%s.tmp.%d" % (exe, os.getpid())
            r = subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-o", tmp, src, "-l:libsystemd.so.0"],
                               capture_output=True, timeout=60)
            if r.returncode == 0:
                os.replace(tmp, exe)
            elif os.path.exists(tmp):
                os.unlink(tmp)
    except (OSError, subprocess.SubprocessError):
        pass


def install():
    _ensure_helper()
    i = ins()
    exe = i.bin(APP)
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "eventviewer.py")])
    for z, path in icon_files().items():
        i.icon_file(APP, z, path)
    i.desktop_entry(APP, **menu_keys(exe))
    i.autostart(WATCHER, **watcher_keys(HERE))
    # old names: never created (wave 2c); records of an earlier version stay for --undo
    i.finish()
    return True


def undo():
    return ins().undo()


def old_paths(i):
    """Old-name files an earlier version installed (kept in the state only for --undo)."""
    olds = oldnames.old_names()
    if not olds:
        return set()
    auto = oldnames.old_autostart()
    out = {i.bin(c) for c in oldnames.old_commands()} | {i.applications(olds[0])}
    if auto:
        out.add(i.autostart_path(auto))
    return out


def status():
    i = ins()
    old = old_paths(i)
    rows = []
    for path, st in i.status():
        if path in old:
            print("%-10s %s" % ("old name" if st != "missing" else "moved out", path))
            continue
        rows.append((path, st))
        print("%-10s %s" % (st, path))
    if not rows:
        print("not installed")
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


SYSTEM_SKIP = ("shots", "tests", "packaging", "build")
# the user installer, the C source and its build script (the reader is compiled below, so a packaged
# copy never rebuilds itself: eventviewer.ensure_helper finds no source), the checked-in binary of this
# PC, a worktree's link file
SYSTEM_SKIP_FILES = ("install.py", "evtread.c", "build.sh", "evtread", ".git")


def system(st):
    """The package's layout under st.destdir: nothing in a home folder, no migration step (the apps
    copy old folders themselves at their start). icons/app stays in the code folder too (the windows
    load their pictures from there)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.cc(st.app_dir() + "/evtread", ["evtread.c"], cflags=("-O2", "-Wall", "-Wextra"),
          libs=["-l:libsystemd.so.0"], compiler="gcc")
    st.launcher(APP, script="eventviewer.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for z, path in icon_files().items():
        st.icon_file(APP, z, path)
    st.autostart(WATCHER, **watcher_keys(st.app_dir()))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
