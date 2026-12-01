#!/usr/bin/env python3
"""Install Network Settings for this user (no root part): the launcher ~/.local/bin/nfua-network, the menu entry
~/.local/share/applications/nfua-network.desktop (action: Network Connections), its multi-size icons from
assets/icons/nfua-network-center-*.png, and the autostart entry ~/.config/autostart/nfua-network-agent.desktop
of the password agent (`nfua-network --agent`, from the next sign-in; start it now with `nfua-network --agent-restart`).
`install.py --status`, `install.py --undo` (exact: what was there before comes back).

`install.py --system --destdir DIR` (NFUA OS packaging, contract K1) stages the package's layout under DIR and
nothing else: the code in /usr/lib/nfua/nfua-network, /usr/bin/nfua-network, the menu entry, the password agent's
entry in the NFUA session's autostart folder /etc/xdg/xdg-nfua/autostart (OnlyShowIn=XFCE;) and the bundled
multi-size icons. The user install above is unchanged."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_network import wire  # noqa: E402
from nfua_network import APP, ADAPTERS_NAME, ID, NAME, appicon  # noqa: E402
from nfua_common import installer, paths  # noqa: E402


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(ID), "install-state.json"))


def argv():
    """The launcher finds the library the same way the program does (nfua_network.wire): only a library
    pointed at by $NFUA_COMMON at install time, away from the documented spot, is written into it."""
    lib = os.environ.get("NFUA_COMMON")
    head = ["env", "NFUA_COMMON=" + lib] if lib and os.path.realpath(lib) != os.path.realpath(wire.DEFAULT) else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def menu_keys(command):
    """The menu entry's keys (actions, keys) for the command COMMAND (the user's ~/.local/bin path or the package's)."""
    return ({"adapters": {"Name": ADAPTERS_NAME, "Exec": "%s --page adapters" % command}},
            dict(Name=NAME, GenericName="Network settings",
                 Comment="Network status, adapters, IP and DNS settings, Wi-Fi and airplane mode",
                 Exec=command, Icon=APP, Terminal=False, StartupWMClass=APP,
                 Categories=["Settings", "Network", "Qt"], Keywords=["network", "ethernet", "wifi", "ip", "dns",
                                                                   "adapter", "airplane", "internet"]))


def agent_keys(command):
    return dict(Name="Network password agent", Exec="%s --agent" % command,
                Comment="Answers NetworkManager when a Wi-Fi, VPN or enterprise network needs a password",
                Icon=APP, Terminal=False)


def icon_paths():
    """[(size, path)] of the bundled multi-size RGBA PNG icons."""
    return sorted(appicon.icon_paths().items())


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, path in icon_paths():
        i.icon_file(APP, z, path)
    appicon.forget_stamp()
    actions, keys = menu_keys(i.bin(APP))
    i.desktop_entry(APP, actions=actions, **keys)
    i.autostart(APP + "-agent", **agent_keys(i.bin(APP)))
    i.finish()
    return True


SYSTEM_SKIP = ("shots", "tests", "packaging")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def system(st):
    """The package's layout under st.destdir (see the module text): nothing in a home folder, no stamp file."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    actions, keys = menu_keys(APP)
    st.desktop_entry(APP, actions=actions, **keys)
    st.autostart(APP + "-agent", **agent_keys("/usr/bin/" + APP))
    for z, path in icon_paths():
        st.icon_file(APP, z, path)
    return 0


def undo():
    appicon.forget_stamp()
    return ins().undo()


def status():
    rows = ins().status()
    for path, st in rows:
        print("%-10s %s" % (st, path))
    if not rows:
        print("not installed")
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
