"""Shared names of nfua-cad (standard library only: the light front end loads it without Qt)."""

import os

from nfua_cad import lib  # noqa: F401  (library path first)
from nfua_common import apps, cli, config, instance, legacy, paths  # noqa: E402

APP = "nfua-cad"                 # command, socket, lock, user unit, launcher, icon
CONFIG = "cad"                   # ~/.config/nfua/cad
_OLDS = legacy.old("name", APP) or apps.names(APP, "folder")[1:]
OLD = _OLDS[0] if _OLDS else ""  # former name from the transition table, if present


def _socket():
    """$XDG_RUNTIME_DIR/nfua-cad-<uid>-<display>.sock; $NFUA_CAD_SERVER overrides."""
    return instance.socket_path(APP, per_display=True)


def _old_socket():
    """The former socket path: only READ (run.py asks a copy of the old version there during a
    switch-over); never created. None when a server override is set or no legacy name exists."""
    if not OLD or os.environ.get("NFUA_CAD_SERVER"):
        return None
    p = "%s-%d-%s.sock" % (OLD, os.getuid(), instance.display_id())
    return os.path.join(instance.runtime_dir(), p)


SOCK = _socket()
OLD_SOCK = _old_socket()

KEYS = {
    "theme": cli.Word("follow", ("follow", "dark", "light"),
                      "look of the page: follow the shell's dark / light mode, or always dark / light"),
    "ping_ms": cli.Int(400, 100, 3000, "milliseconds a window has to answer _NET_WM_PING before it is "
                                       "listed as Not responding"),
    "not_responding_s": cli.Int(5, 1, 60, "seconds a window may leave its pings unanswered before the page "
                                          "lists it as Not responding (classic: about 5)"),
    "grab_settle_ms": cli.Int(150, 0, 2000, "after the Ctrl+Alt+Del keys are released, how long a refused "
                                            "keyboard / mouse grab is retried before the page says keys "
                                            "also reach another program (raw mode)"),
    "show_footer_limits": cli.Bool(True, "the small line at the bottom: what to do when even this page "
                                         "cannot help (text console, SSH)"),
    "end_wait_ms": cli.Int(2000, 500, 10000, "End task: how long a program gets to close (first the close "
                                             "request, then SIGTERM) before Force kill is offered"),
}


def config_file():
    """$NFUA_CAD_CONFIG (tests), else ~/.config/nfua/cad/config.json."""
    env = os.environ.get("NFUA_CAD_CONFIG")
    if env:
        return env
    new = paths.config_dir(CONFIG, "config.json")
    old_dir = old_config_dir()
    old = os.path.join(old_dir, "config.json") if old_dir else ""
    if old and not os.path.isdir(os.path.dirname(new)) and os.path.isfile(old):
        return old                           # not migrated yet (the resident's start copies it)
    return new


def old_config_dir():
    if not OLD:
        return ""
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), OLD)


def migrate():
    """Once: copy the legacy settings folder to ~/.config/nfua/cad. Copy, never
    move (install.py renames the old folder afterwards). Returns the library's result dict."""
    old_dir = old_config_dir()
    if not old_dir:
        return {"done": False, "why": "no old"}
    try:
        return paths.migrate(CONFIG, old_dir)
    except OSError as e:
        return {"done": False, "why": "copy failed: %s" % e}


def settings(data=None):
    return cli.effective(KEYS, config.read(config_file()) if data is None else data)


def commands():
    """Optional command overrides from the config file ("commands": {"lock": "…"})."""
    try:
        c = (config.read(config_file()) or {}).get("commands") or {}
        return c if isinstance(c, dict) else {}
    except Exception:
        return {}
