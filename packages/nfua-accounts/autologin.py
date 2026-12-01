"""Automatic sign-in (no Qt), the one implementation for netplwiz, the per-account pages and
Settings > Accounts > Sign-in options. Ported from Settings' signin.py (2026-11-16) with
the same behaviour:

    effective()          what LightDM will do at its next start: [Seat:*] autologin-user / -session from
                         lightdm.conf.d/*.conf (name order), then lightdm.conf (read last, it wins),
                         and which file says so
    blockers()           conf.d files that set autologin-user: AccountsService only reads and writes
                         lightdm.conf, so while one of these holds the line it cannot turn automatic
                         sign-in off (the migration notice)
    migration_command()  the one command the user runs once to comment those lines out (never run here)
    status(state)        all of it as one dict (CLI --autologin status, --list --json)

The change itself is changes.Changes.set_autologin (AccountsService SetAutomaticLogin, polkit
org.freedesktop.accounts.set-login-option = auth_admin_keep). LightDM reads its config only at
start: a change applies the next time the PC starts.

The LightDM folder is /etc/lightdm, or $NFUA_ACCOUNTS_LIGHTDM_DIR (tests: a throwaway copy)."""

import configparser
import glob
import os
import shlex

SEATS = ("Seat:*", "SeatDefaults")


def _env(name):
    """$NFUA_ACCOUNTS_<NAME>. Kept here, not in wire.py: Settings imports this file by its path,
    without the app's folder on sys.path."""
    return os.environ.get("NFUA_ACCOUNTS_" + name)


def lightdm_dir():
    return _env("LIGHTDM_DIR") or "/etc/lightdm"


def _read(path):
    """[(key, value)] of the seat sections of one file, in order (later lines win)."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None, comment_prefixes=("#", ";"))
    cp.optionxform = str
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            cp.read_file(f)
    except (OSError, configparser.Error):
        return []
    out = []
    for sec in SEATS:
        if cp.has_section(sec):
            out += [(k, v.strip()) for k, v in cp.items(sec)]
    return out


def files():
    d = lightdm_dir()
    return sorted(glob.glob(os.path.join(d, "lightdm.conf.d", "*.conf"))) + [os.path.join(d, "lightdm.conf")]


def effective():
    """{"user": str|"", "session": str|"", "from": path|None}: LightDM's view at its next start."""
    res = {"user": "", "session": "", "from": None}
    for path in files():
        for k, v in _read(path):
            if k == "autologin-user":
                res["user"], res["from"] = v, path
            elif k == "autologin-session":
                res["session"] = v
    return res


def blockers():
    """conf.d files that set a non-empty autologin-user."""
    return [p for p in files()[:-1] if any(k == "autologin-user" and v for k, v in _read(p))]


def migration_command():
    paths = blockers()
    if not paths:
        return ""
    return "sudo sed -i 's/^autologin-/#autologin-/' " + " ".join(shlex.quote(p) for p in paths)


def status(state=None):
    eff = effective()
    out = {"effective_user": eff["user"], "effective_session": eff["session"], "from": eff["from"],
           "blockers": blockers(), "migration_command": migration_command(),
           "accountsservice_user": None, "takes_effect": "the next time the PC starts"}
    if state is not None:
        on = [u.name for u in state.users if u.autologin]
        out["accountsservice_user"] = on[0] if on else ""
    return out


def can_turn_off():
    """(ok, reason): AccountsService can turn automatic sign-in off only when no conf.d file sets it."""
    b = blockers()
    if b:
        return False, ("Automatic sign-in is also set in %s, which AccountsService does not change. Run this "
                       "once in a terminal, then try again:\n%s" % (", ".join(b), migration_command()))
    return True, None
