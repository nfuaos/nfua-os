#!/usr/bin/env python3
"""Stand-in for nfua-accounts (User Accounts) in the test sandbox: never the real one.

    --list --json             $W/accounts-app.json, with "autologin" from the sandbox copy of its autologin.py
    --dialog WHAT [NAME]      logged; exit code from $W/accounts-dialog.exit (default 0)
    --autologin on USER --yes / --autologin off --yes
                              writes [Seat:*] autologin-user in $NFUA_ACCOUNTS_LIGHTDM_DIR/lightdm.conf (as
                              AccountsService would); $W/accounts.deny = refused (exit 1, the reason on stderr)
    (no arguments) / --page manage   logged
Every call is logged to $NFUA_SETTINGS_CALLS as "nfua-accounts args"."""
import importlib.util
import json
import os
import sys

W = os.environ["W"]


def log(args):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("nfua-accounts %s\n" % " ".join(args))


def module():
    path = os.path.join(os.environ["HOME"], "apps", "nfua-accounts", "autologin.py")
    spec = importlib.util.spec_from_file_location("fake_autologin", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def write_auto(user):
    conf = os.path.join(os.environ["NFUA_ACCOUNTS_LIGHTDM_DIR"], "lightdm.conf")
    lines = [ln for ln in open(conf).read().splitlines() if not ln.startswith("autologin-user=")]
    out = []
    for ln in lines:
        out.append(ln)
        if ln.strip() == "[Seat:*]" and user:
            out.append("autologin-user=%s" % user)
    with open(conf, "w") as f:
        f.write("\n".join(out) + "\n")


def main(args):
    log(args)
    with open(os.path.join(W, "accounts-app.json")) as f:
        st = json.load(f)
    if args[:2] == ["--list", "--json"]:
        m = module()
        a = m.status()
        a["accountsservice_user"] = a["effective_user"] if os.path.basename(a["from"] or "") == "lightdm.conf" else ""
        st["autologin"] = a
        for u in st["users"]:
            u["autologin"] = u["name"] == a["effective_user"]
        print(json.dumps(st, indent=1))
        return 0
    if args[:1] == ["--dialog"]:
        try:
            with open(os.path.join(W, "accounts-dialog.exit")) as f:
                return int(f.read().strip() or 0)
        except OSError:
            return 0
    if args[:1] == ["--autologin"]:
        if os.path.exists(os.path.join(W, "accounts.deny")):
            print("nfua-accounts: not changed: polkit: the password was not given", file=sys.stderr)
            return 1
        ok, why = module().can_turn_off()
        if args[1] == "off" and not ok:
            print("nfua-accounts: %s" % why, file=sys.stderr)
            return 1
        write_auto(args[2] if args[1] == "on" else "")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
