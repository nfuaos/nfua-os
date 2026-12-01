#!/usr/bin/env python3
"""Install the Game Library for this user (no root part): the launcher ~/.local/bin/nfua-games,
the menu entry ~/.local/share/applications/nfua-games.desktop, its icon (the slot games.app,
drawn now) and the sign-in step ~/.config/autostart/nfua-games.desktop (`nfua-games
--steam-watch --start`: the automatic Steam setup as the user unit nfua-games-watch; nothing
when it is off). `install.py --status`,
`install.py --undo` (exact: what was there before comes back). Nothing of Steam's is touched by the installer.

Setup files: the menu entry lists the .exe / .msi file types (`nfua-games %f`: a double-click opens the
install window) and a right-click menu file ~/.local/share/kio/servicemenus/nfua-games-install.desktop
adds "Install with Game Library" / "Run once with Game Library". Nothing else opens .exe files here, so
GLib takes the Game Library as their program; `install.py --no-file-types` leaves both out (then
"Add a game..." in the library is the way in)."""
import os
import re
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_games import wire  # noqa: E402,F401
from nfua_games import APP, DISPLAY_NAME, SHORT  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)
# the exact names the file manager's Qt database gives (it matches the right-click menu by these,
# without aliases), plus the alias other programs use
FILE_TYPES = ["application/x-msdownload", "application/vnd.microsoft.portable-executable",
              "application/x-ms-dos-executable", "application/x-ms-ne-executable", "application/x-msi"]
SERVICE_MENU = "nfua-games-install"


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(SHORT), "install-state.json"))


def argv():
    """The launcher finds the library the way the program does (nfua_games.wire); only a library
    given by $NFUA_COMMON at install time is written into it."""
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def service_menu_path():
    return os.path.join(installer.data_home(), "kio", "servicemenus", SERVICE_MENU + ".desktop")


def install(opts=frozenset()):
    files = "--no-file-types" not in opts
    i = ins()
    i.launcher(APP, argv())
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_games.ui import look, widgets as w
    look.use("dark")
    for z in SIZES:
        pm = w.slot_pixmap("games.app", z, look.C["gold"])
        if pm is not None and not pm.isNull():
            i.icon_bytes(APP, z, widgets.png_bytes(pm, z))
    del qa
    keys = dict(Name=DISPLAY_NAME, GenericName="Game launcher",
                Comment="All your games in one place: Steam and the games folder, with Game Mode, presets and the "
                        "performance overlay per game",
                Exec=i.bin(APP) + (" %f" if files else ""), Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["Game", "Qt"],
                Keywords=["games", "library", "steam", "proton", "launcher", "play", "prefix", "wine", "setup",
                          "install"])
    if files:
        keys["MimeType"] = FILE_TYPES
    i.desktop_entry(APP, **keys)
    if files:
        i.write(service_menu_path(), installer.desktop_text(
            Type="Service", MimeType=FILE_TYPES, TryExec=i.bin(APP), Icon=APP,
            **{"X-KDE-MaxNumberOfUrls": 1},
            actions={"installGame": {"Name": "Install with Game Library", "Icon": APP,
                                     "Exec": "%s --open --mode install %%f" % i.bin(APP)},
                     "runOnce": {"Name": "Run once with Game Library", "Icon": APP,
                                 "Exec": "%s --open --mode run-once %%f" % i.bin(APP)}}))
    i.autostart(APP, Name="%s: Steam setup" % DISPLAY_NAME, Exec="%s --steam-watch --start" % i.bin(APP),
                Comment="Sets up newly installed Steam games when Steam is closed (only when switched on; "
                        "ends at once otherwise)")
    i.finish()
    return True


def undo(_opts=frozenset()):
    return ins().undo()


def status(_opts=frozenset()):
    rows = ins().status()
    for path, st in rows:
        print("%-10s %s" % (st, path))
    if not rows:
        print("not installed")
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


ENTRY = dict(Name=DISPLAY_NAME, GenericName="Game launcher",
             Comment="All your games in one place: Steam and the games folder, with Game Mode, presets and the "
                     "performance overlay per game",
             Terminal=False, StartupWMClass=APP, Categories=["Game", "Qt"],
             Keywords=["games", "library", "steam", "proton", "launcher", "play", "prefix", "wine", "setup", "install"])
POLICY = "io.github.nfuaos.games"           # data/io.github.nfuaos.games.policy (the password check's action)
SYSTEM_SERVICE_MENU = "/usr/share/kio/servicemenus/%s.desktop" % SERVICE_MENU


def icons():
    """{size: PNG bytes} of the app icon, drawn from its slot (games.app) as the user install does."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_games.ui import look, widgets as w
    look.use("dark")
    out = {}
    for z in SIZES:
        pm = w.slot_pixmap("games.app", z, look.C["gold"])
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def packaged_policy():
    """The polkit action file of the package: allow_active uses auth_self_keep so standard
    non-admin accounts can install games into ~/Games (matching README.md)."""
    with open(os.path.join(HERE, "data", POLICY + ".policy"), encoding="utf-8") as f:
        text = f.read()
    for key, value in (("allow_any", "auth_admin"), ("allow_inactive", "auth_admin"), ("allow_active", "auth_self_keep")):
        text, n = re.subn(r"<%s>[a-z_]+</%s>" % (key, key), "<%s>%s</%s>" % (key, value, key), text)
        if n != 1:
            raise SystemExit("%s install --system: the policy file has no single <%s>" % (APP, key))
    return text.replace("Installed to /usr/share/polkit-1/actions/ by the user (a root part).",
                        "Shipped by the package in /usr/share/polkit-1/actions/.")


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage, contract K1): the files of the
    package nfua-games under DIR only. Code -> /usr/lib/nfua/nfua-games, the command
    /usr/bin/nfua-games, the menu entry with the setup file types (the NFUA session's mime list
    names it), the right-click menu file, the icon (drawn from its slot here, Qt's caches in the
    stage's scratch folder), the password check's polkit action, and the NFUA session's sign-in step
    `--steam-watch --start` (ends at once while the automatic Steam setup is off, its default: Steam's
    files are never touched before the user says "Set up all games"). Not shipped: tests, tools,
    shots, packaging, data/ (the policy goes to polkit's folder), install.py."""
    scratch = st.scratch("home")
    os.environ.update(HOME=scratch, XDG_CACHE_HOME=os.path.join(scratch, ".cache"),
                      XDG_CONFIG_HOME=os.path.join(scratch, ".config"),
                      XDG_DATA_HOME=os.path.join(scratch, ".local", "share"),
                      XDG_STATE_HOME=os.path.join(scratch, ".local", "state"),
                      XDG_RUNTIME_DIR=st.scratch("runtime"))
    os.chmod(os.environ["XDG_RUNTIME_DIR"], 0o700)
    st.code(extra_skip=("shots", "tools", "packaging", "data"),
            skip_globs=installer.CODE_SKIP_GLOBS + ("install.py", ".git"))
    st.launcher(APP)
    st.desktop_entry(APP, Exec=APP + " %f", Icon=APP, MimeType=FILE_TYPES, **ENTRY)
    st.write(SYSTEM_SERVICE_MENU, installer.desktop_text(
        Type="Service", MimeType=FILE_TYPES, TryExec=APP, Icon=APP, **{"X-KDE-MaxNumberOfUrls": 1},
        actions={"installGame": {"Name": "Install with Game Library", "Icon": APP,
                                 "Exec": "%s --open --mode install %%f" % APP},
                 "runOnce": {"Name": "Run once with Game Library", "Icon": APP,
                             "Exec": "%s --open --mode run-once %%f" % APP}}))
    drawn = icons()
    if sorted(drawn) != sorted(SIZES):
        raise SystemExit("%s install --system: the icon could not be drawn at %s" % (APP, sorted(set(SIZES) - set(drawn))))
    for z in SIZES:
        st.icon_bytes(APP, z, drawn[z])
    st.polkit(POLICY, text=packaged_policy())
    st.autostart(APP, Name="%s: Steam setup" % DISPLAY_NAME, Exec="%s --steam-watch --start" % APP,
                 Comment="Sets up newly installed Steam games when Steam is closed (only when switched on; "
                         "ends at once otherwise)")
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, options=("--no-file-types",),
                                  system=system, app=APP))
