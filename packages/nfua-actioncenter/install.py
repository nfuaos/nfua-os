#!/usr/bin/env python3
"""Packaging entry of the Notification Center (contract K1, nfua_common 0.2.42):

    install.py --system --destdir DIR     stage the package's /usr + /etc layout under DIR

The user install on a development PC stays `install.sh` (launcher, Super+A, autostart, the
user D-Bus activation file, the daemon restart) and `install.sh --undo`; this file never runs it
and changes nothing outside DIR. Staged (package nfua-actioncenter, amd64 for the C client):

  /usr/lib/nfua/nfua-actioncenter/     the code (no tests, docs, backups, the prebuilt `client`,
                                       the old panel plugin folder xfce/)
  /usr/bin/nfua-actioncenter           client.c built here with RUN_PY = the installed run.py
  /usr/share/applications/nfua-actioncenter.desktop     the app's identity (hidden entry)
  /etc/xdg/xdg-nfua/autostart/nfua-actioncenter.desktop the daemon at sign-in (NFUA session only)
  /usr/share/dbus-1/services/org.freedesktop.Notifications.service
                                       session activation: a notification starts the daemon
  /usr/share/icons/hicolor/<size>/apps/nfua-actioncenter.png   the carried icon PNGs
Super+A is a [[hotkey]] row of packaging/package.toml (the session writes the shortcut table).
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-actioncenter"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)      # the same sizes install.sh copies
# repo-only parts that never ship: the old shots / backups, the client binary built on this PC,
# the panel plugin of the stock Xfce panel (not in the NFUA session)
SKIP = ("shots", "backup", "xfce", "packaging")
SKIP_FILES = ("client", "install.sh", "install.py", "client.c", ".git")   # .git: the link file of a worktree


def _library():
    """$NFUA_COMMON, the nfua-common folder beside this one, else the installed library."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            return d
    return None


def system(st):
    app_dir = st.app_dir()
    from nfua_common import installer
    st.code(extra_skip=SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SKIP_FILES)
    run_py = app_dir + "/run.py"
    st.cc("/usr/bin/" + APP, ["client.c"], defines={"RUN_PY": run_py}, cflags=("-O2", "-Wall"))
    st.desktop_entry(APP, Name="Notification Center", Comment="Notification history and quick actions (Super+A)",
                     Exec=APP, Icon=APP, NoDisplay=True, StartupNotify=False)
    st.autostart(APP, Name="Notification center",
                 Comment="The desktop's notification server and the Notification Center (kept ready)",
                 Exec="/usr/bin/python3 %s --daemon" % run_py, Icon=APP)
    st.dbus_session_service("org.freedesktop.Notifications", app_dir + "/notifications-activate")
    sys.path.insert(0, HERE)
    import appicon
    have = appicon.files()
    for z in SIZES:
        st.icon_file(APP, z, have[z])
    return 0


def main(argv):
    if "--system" not in argv:
        print("install.py only stages the package: install.py --system --destdir DIR\n"
              "The user install is install.sh (install.sh --undo removes it).", file=sys.stderr)
        return 2
    _library()
    from nfua_common import installer
    no_user = lambda *a: main([])      # noqa: E731  (never reached: --system returns first)
    return installer.main_flags(argv, no_user, no_user, system=system, app=APP)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
