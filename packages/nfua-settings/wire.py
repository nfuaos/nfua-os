"""What run.py (no Qt) and app.py share: where the common library is, the instance socket, the
(empty) table of settable keys, and the exit code for a running window's reply."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


def library():
    """Where nfua_common is: $NFUA_COMMON, else the library folder next to this app (nfua-common), else None."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            return d
    return None


LIB = library()
if LIB and LIB not in sys.path:
    sys.path.insert(0, LIB)
LIBRARY = "0.2.37"                 # needs nfua_common.hw.bluetooth_adapters (Devices > Bluetooth & other devices)
import nfua_common  # noqa: E402
nfua_common.require(1, LIBRARY)
from nfua_common import apps, instance  # noqa: E402

APP = "nfua-settings"
SOCK = instance.socket_path(APP)   # $XDG_RUNTIME_DIR/nfua-settings-UID.sock, or $NFUA_SETTINGS_SERVER
from nfua_common import cli  # noqa: E402
KEYS = {                           # Settings' own options (--get / --set; config.json)
    "icon_style": cli.Word("line", ("line", "sharp"), "the look of Settings' own icons: line (rounded) or sharp"),
    "home_layout": cli.Word("stacked", ("side", "stacked"), "the Home page's tiles: icon beside the name (side) or above it (stacked)"),
    "show_details": cli.Bool(False, "show where each setting is stored and how it applies under every row (technical details)"),
}
SYS_APP = "nfua-settings-system"   # the classic System window: its own instance
SYS_SOCK = instance.socket_path(SYS_APP)   # ...-system-UID.sock, or $NFUA_SETTINGS_SYSTEM_SERVER
MOUSE_APP = "nfua-settings-mouse"  # the classic Mouse Properties window: its own instance
MOUSE_SOCK = instance.socket_path(MOUSE_APP)   # ...-mouse-UID.sock, or $NFUA_SETTINGS_MOUSE_SERVER
CP_APP = "nfua-settings-control"    # the classic Control Panel window: its own instance
CP_SOCK = instance.socket_path(CP_APP)   # ...-control-UID.sock, or $NFUA_SETTINGS_CONTROL_SERVER
PROJECT_APP = "nfua-settings-project"   # Win+P, the Project flyout: its own instance (resident at login),
                                        # ...-project-UID.sock, or $NFUA_SETTINGS_PROJECT_SERVER
_OLD_NAMES = apps.names(APP, kind="folder")[1:]
OLD_APP = _OLD_NAMES[0] if _OLD_NAMES else None


def old_socket(sock):
    """The socket a window started by an earlier version listens on (<old app name>-UID.sock), for SOCK of one of the
    windows above; None when there is no legacy name or SOCK was set by its $..._SERVER variable (tests, a second profile)."""
    if not OLD_APP:
        return None
    for app in (APP, SYS_APP, MOUSE_APP, CP_APP, PROJECT_APP):
        if instance.socket_path(app) == sock:
            if os.environ.get(instance.env_name(app, "SERVER")):
                return None
            old_name = OLD_APP + app[len(APP):]
            return instance.socket_path(old_name) if not os.environ.get(
                instance.env_name(old_name, "SERVER")) else None
    return None


def ask(sock, line, timeout=3):
    """instance.ask on the window's socket; when nobody answers there, on the socket of a window the old code
    started (still running until its next restart)."""
    reply = instance.ask(sock, line, timeout=timeout)
    if reply is None:
        old = old_socket(sock)
        if old and old != sock and os.path.exists(old):
            reply = instance.ask(old, line, timeout=timeout)
    return reply


def answered(reply, page):
    """Exit code for a running window's reply to PAGE."""
    if reply.startswith("NOPAGE"):
        print("nfua-settings: unknown page %r (see --list-pages)" % page, file=sys.stderr)
        return 2
    return 0
