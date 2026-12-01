"""User accounts, read from nfua-accounts (its --list --json) and its automatic sign-in module (no Qt).

    tool()          the nfua-accounts launcher, or None (then Settings falls back to its own signin.py)
    listing()       `nfua-accounts --list --json` (users, me, groups, autologin, read_only …); store.Missing on failure
    me(data)        this user's entry
    others(data)    the other people's accounts (no system accounts)
    autologin()     nfua-accounts' autologin.py, imported by its file path (<apps>/nfua-accounts/autologin.py;
                    the generic name cannot clash), or None
    dialog_cmd(*a)  the command of one of its dialogs (`--dialog picture | add | type NAME | remove NAME |
                    password | name | autologin`): warnings, polkit and the log stay in nfua-accounts
    autologin_cmd(on, user)   `nfua-accounts --autologin on USER --yes` / `--autologin off --yes`
                    (exit 0 done, 1 refused with the reason on stderr)

Every change is a nfua-accounts command started by the user's click; Settings writes nothing itself.
"""
import importlib.util
import json
import os

import store

_mod = {}


def tool():
    return store.tool("nfua-accounts")


def listing():
    exe = tool()
    if not exe:
        raise store.Missing("User Accounts is not installed")
    rc, out = store.run([exe, "--list", "--json"], timeout=15)
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        raise store.Missing("nfua-accounts --list --json gave no answer (exit %s)" % rc)
    return data


def me(data):
    return next((u for u in data.get("users", []) if u.get("is_current_user") or u.get("name") == data.get("me")), None)


def others(data):
    m = me(data)
    return [u for u in data.get("users", []) if not u.get("system") and u is not m]


def autologin():
    path = store.project("nfua-accounts", "autologin.py")
    if not os.path.isfile(path):
        return None
    if _mod.get("path") != path:
        spec = importlib.util.spec_from_file_location("nfua_accounts_autologin", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _mod.update(path=path, mod=mod)
    return _mod["mod"]


def dialog_cmd(*args):
    exe = tool()
    return [exe, "--dialog"] + list(args) if exe else None


def autologin_cmd(on, user):
    exe = tool()
    if not exe:
        return None
    return [exe, "--autologin", "on", user, "--yes"] if on else [exe, "--autologin", "off", "--yes"]


def type_name(u):
    return "Administrator" if u.get("type") == "administrator" else "Standard user"
