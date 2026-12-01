#!/usr/bin/python3
"""nfua-explorer's installer: the staged system install for packaging (contract K1 of NFUA OS M3).

    install.py --system --destdir DIR   stage the package's /usr + /etc layout under DIR
    install.py --status                 what this installer does (JSON, read only)

The user install of a development PC is still `launcher/install.sh` (and `--undo`, `--retire-old`):
this file does not run it and changes nothing about it. Plain `install.py` / `--undo` say so.

What is staged (README "Package layout"):
  /usr/lib/nfua/nfua-explorer/        the code, icons/ and assets/ (no tests, docs, launcher/, dbus/)
  /usr/bin/nfua-explorer              wrapper of run.py
  /usr/share/applications/            nfua-explorer.desktop (File Explorer), nfua-explorer-this-pc.desktop
                                      (This PC): the launcher/ templates with the installed paths
  /usr/share/icons/hicolor/           both app icon sets of launcher/icons/
  /usr/share/dbus-1/services/         org.freedesktop.FileManager1.service -> fmproxy.py
  /usr/share/xfce4/helpers/           nfua-explorer.desktop: the Xfce "file manager" helper entry
  /etc/xdg/xdg-nfua/autostart/        nfua-explorer-fmproxy.desktop, nfua-explorer-background.desktop
Not staged: org.xfce.FileManager.service (the file of that name belongs to the archive's thunar-data;
fmproxy takes the name itself from its autostart entry), the Thunar unit drop-in (Thunar is not on
the image), mimeapps / helpers.rc (nfua-session owns the session defaults).
Staging writes only under DIR (the library's installer.Stage refuses anything else), needs no root,
no network, and never touches HOME, /usr or /etc.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


def _library():
    """The library to import (the wire order): $NFUA_COMMON, the nfua-common folder beside this one,
    else the installed python3-nfua-common."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            return d
    return None


_library()
from nfua_common import installer  # noqa: E402

APP = "nfua-explorer"
APP_DIR = installer.SYSTEM_APPS + "/" + APP
PY = "/usr/bin/python3"
# repo parts that are not the program: the user installer and its templates (rendered below), the
# package description, this file and the licence (the pipeline writes /usr/share/doc/<pkg>/copyright)
CODE_SKIP = ("launcher", "dbus", "packaging", "./install.py", "./LICENSE", "./.git")   # .git: a worktree's pointer file
LAUNCHERS = ("nfua-explorer.desktop", "nfua-explorer-this-pc.desktop")
# the same entry the running Explorer writes for itself on a development PC (explorer.sync_autostart)
BACKGROUND = {"Name": "File Explorer (background)", "Exec": "%s %s/run.py --background" % (PY, APP_DIR)}
FMPROXY = {"Name": "Explorer as system file manager",
           "Comment": "Folder, show-in-folder and Recycle Bin requests from apps and the desktop go to File Explorer",
           "Exec": "%s %s/fmproxy.py" % (PY, APP_DIR),
           "X-GNOME-Autostart-Phase": "Initialization"}
HELPER = ("[Desktop Entry]\nVersion=1.0\nIcon=nfua-explorer\nType=X-XFCE-Helper\nName=File Explorer\n"
          "StartupNotify=false\nX-XFCE-Binaries=nfua-explorer;\nX-XFCE-Category=FileManager\n"
          "X-XFCE-Commands=nfua-explorer\nX-XFCE-CommandsWithParameter=nfua-explorer \"%s\"\n")


# freedesktop main categories: every visible menu entry of a package names one (lintian
# desktop-entry-lacks-main-category). This PC's This PC template has only the X window-system category; the package adds
# System in front (the start menu's .menu files keep entries of that category out of its System folder, so the
# entry stays where it is). The user install's template is not changed.
MAIN_CATEGORIES = ("AudioVideo", "Audio", "Video", "Development", "Education", "Game", "Graphics", "Network",
                   "Office", "Science", "Settings", "System", "Utility")


def with_main_category(text, main="System"):
    """TEXT with MAIN put first in Categories= when that line names no main category (else unchanged)."""
    out = []
    for line in text.splitlines(True):
        if line.startswith("Categories="):
            cats = [c for c in line[len("Categories="):].strip().split(";") if c]
            if not any(c in MAIN_CATEGORIES for c in cats):
                line = "Categories=%s;\n" % ";".join([main] + cats)
        out.append(line)
    return "".join(out)


def render(name):
    """A launcher/ template with the installed program: the user install's `/usr/bin/python3
    @APP_DIR@/run.py` becomes the wrapper nfua-explorer, and a main category is added where the template has
    none (same keys otherwise)."""
    with open(os.path.join(HERE, "launcher", name), encoding="utf-8") as f:
        text = f.read()
    text = text.replace("%s @APP_DIR@/run.py" % PY, "nfua-explorer").replace("@APP_DIR@", APP_DIR)
    text = with_main_category(text)
    if "@APP_DIR@" in text:
        raise SystemExit("%s install --system: %s still names @APP_DIR@" % (APP, name))
    return text


def icons():
    """[(source, installed path)] of launcher/icons/hicolor/<size>/apps/*."""
    out = []
    base = os.path.join(HERE, "launcher", "icons", "hicolor")
    for size in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        d = os.path.join(base, size, "apps")
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            out.append((os.path.join(d, n), "/usr/share/icons/hicolor/%s/apps/%s" % (size, n)))
    return out


def system(st):
    st.code(extra_skip=CODE_SKIP)
    st.launcher("nfua-explorer", script="run.py")
    for name in LAUNCHERS:
        st.write("/usr/share/applications/" + name, render(name))
    for src, dest in icons():
        st.file(dest, src)
    st.dbus_session_service("org.freedesktop.FileManager1", "%s %s/fmproxy.py" % (PY, APP_DIR))
    st.write("/usr/share/xfce4/helpers/nfua-explorer.desktop", HELPER)
    st.autostart("nfua-explorer-fmproxy", **FMPROXY)
    st.autostart("nfua-explorer-background", **BACKGROUND)
    return 0


def status():
    print(json.dumps({"user_install": "launcher/install.sh [--undo | --retire-old]",
                      "system": "install.py --system --destdir DIR",
                      "launchers": list(LAUNCHERS), "icons": len(icons()),
                      "autostart": ["nfua-explorer-fmproxy", "nfua-explorer-background"]}, indent=1))
    return 0


def user_install():
    print("nfua-explorer: the user install is launcher/install.sh (--undo, --retire-old); install.py only "
          "stages the package: install.py --system --destdir DIR", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], user_install, user_install, status, system=system, app=APP))
