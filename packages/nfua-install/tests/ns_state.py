"""Runs as root of a private user namespace (unshare --user --map-auto --map-root-user, started by
test_rootsafety.py): the timer's read of a user's Game Mode file (autocfg.read_user_state) against files and
folders really owned by another account, with real kernel ownership. Never real root, never sudo: the
namespace's root is this user, its other uids are this user's subordinate ids. Prints one JSON list of
[name, ok, detail].
# nfua-harness: exempt (started by test_rootsafety.py in a user namespace; acts only under its folder argument)"""
import json
import os
import pwd
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, REPO)
from nfua_install import autocfg   # noqa: E402

base = sys.argv[1]
out = []


def check(name, ok, detail=""):
    out.append([name, bool(ok), str(detail)[:300]])


if os.geteuid() != 0 or not base.startswith(("/tmp/", "/var/tmp/")) or "nfua-install-ns-" not in base:
    print(json.dumps([["inside a user namespace as its root, in our own folder", False, "%s %s" % (os.geteuid(), base)]]))
    sys.exit(0)
U = pwd.getpwnam("nobody").pw_uid
OTHER = 0                                          # the namespace's root: another account than U


def world(dir_owner, sub_owner, file_owner):
    root = os.path.join(base, "r")
    shutil.rmtree(root, ignore_errors=True)
    top = os.path.join(root, "run/user/%d" % U)
    gm = os.path.join(top, "nfua/gamemode")
    os.makedirs(gm)
    with open(os.path.join(gm, "state.json"), "w") as f:
        json.dump({"on": True}, f)
    os.chown(top, dir_owner, dir_owner)
    for d in (os.path.join(top, "nfua"), gm):
        os.chown(d, sub_owner, sub_owner)
    os.chown(os.path.join(gm, "state.json"), file_owner, file_owner)
    return root


r = world(U, U, U)
got = autocfg.read_user_state(U, root=r)
check("the user's own file in the user's own folder: read", got == {"on": True}, got)
check("... and Game Mode counts as on for that seat user", autocfg.gamemode_on(r, U) is True)
r = world(U, U, OTHER)
got = autocfg.read_user_state(U, root=r)
check("a state file owned by another account: not read", got is None, got)
check("... so it cannot hold back an automatic run", autocfg.gamemode_on(r, U) is False)
r = world(OTHER, U, U)
got = autocfg.read_user_state(U, root=r)
check("/run/user/<uid> not owned by that uid: not read", got is None, got)
r = world(U, U, U)
check("the file of user U is not read for another seat user", autocfg.read_user_state(OTHER, root=r) is None)
print(json.dumps(out))
