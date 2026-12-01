"""Runs as root of a private user namespace (unshare --user --map-auto --map-root-user, started by
test_core.py): the helper's .deb staging against a caller that is another account (nobody), with real
kernel permission checks. Never real root, never sudo: the namespace's root is this user, its other
uids are this user's subordinate ids. Prints one JSON list of [name, ok, detail]."""
import hashlib
import json
import os
import pwd
import sys

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, REPO)
from nfua_install import debfile, names   # noqa: E402

base = sys.argv[1]
out = []


def check(name, ok, detail=""):
    out.append([name, bool(ok), str(detail)[:300]])


def try_stage(path, caller):
    try:
        return debfile.stage(path, SHA, os.path.join(base, "staging"), caller), ""
    except (debfile.Refused, names.Invalid) as e:
        return None, str(e)


if os.geteuid() != 0 or not base.startswith(("/tmp/", "/var/tmp/")) or "nfua-install-ns-" not in base:
    print(json.dumps([["inside a user namespace as its root, in our own folder", False, "%s %s" % (os.geteuid(), base)]]))
    sys.exit(0)
nobody = pwd.getpwnam("nobody")
CALLER = nobody.pw_uid
DATA = b"!<arch>\n" + os.urandom(4096)
SHA = hashlib.sha256(DATA).hexdigest()


def put(rel, mode, uid=0, gid=0):
    p = os.path.join(base, rel)
    with open(p, "wb") as f:
        f.write(DATA)
    os.chown(p, uid, gid)
    os.chmod(p, mode)
    return p


def folder(rel, mode):
    p = os.path.join(base, rel)
    os.mkdir(p)
    os.chmod(p, mode)
    return p


folder("pub", 0o755)
folder("secret", 0o700)
folder("xonly", 0o711)
os.symlink(os.path.join(base, "pub"), os.path.join(base, "linkdir"))
ok_path = put("pub/ok.deb", 0o644)
put("secret/x.deb", 0o644)
put("xonly/ok.deb", 0o644)
put("pub/root-only.deb", 0o600)
put("pub/group.deb", 0o640, 0, nobody.pw_gid)
put("pub/mine.deb", 0o600, CALLER, nobody.pw_gid)
os.symlink(ok_path, os.path.join(base, "pub", "last-link.deb"))

got, why = try_stage(ok_path, CALLER)
check("another account's 0644 file in a 0755 folder: staged", got and open(got, "rb").read() == DATA, why)
got, why = try_stage(os.path.join(base, "secret", "x.deb"), CALLER)
check("a 0644 file inside a 0700 folder of another owner: refused", got is None and "Permission denied" in why,
      why or got)
got, why = try_stage(os.path.join(base, "linkdir", "ok.deb"), CALLER)
check("a link in the middle of the path: refused", got is None and "link" in why, why or got)
real = os.path.realpath
os.path.realpath = lambda p, **kw: p          # a link swapped in after any up-front check (the race)
try:
    got, why = try_stage(os.path.join(base, "linkdir", "ok.deb"), CALLER)
finally:
    os.path.realpath = real
check("a link swapped in mid-path after an up-front check: refused", got is None and "link" in why, why or got)
got, why = try_stage(os.path.join(base, "pub", "last-link.deb"), CALLER)
check("a link as the last part: refused", got is None and "link" in why, why or got)
got, why = try_stage(os.path.join(base, "pub", "root-only.deb"), CALLER)
check("root's 0600 file: refused", got is None and "Permission denied" in why, why or got)
got, why = try_stage(os.path.join(base, "pub", "group.deb"), CALLER)
check("a 0640 file of the caller's group: staged (the kernel checks groups)", got, why)
got, why = try_stage(os.path.join(base, "xonly", "ok.deb"), CALLER)
check("through a 0711 folder (search right only): staged", got, why)
got, why = try_stage(os.path.join(base, "pub", "mine.deb"), CALLER)
check("the caller's own 0600 file: staged", got, why)
got, why = try_stage(os.path.join(base, "secret", "x.deb"), 0)
check("a root caller may stage from the 0700 folder", got, why)
got, why = try_stage(ok_path, 4242424)
check("a caller with no account: refused", got is None and "unknown" in why, why or got)
check("the helper keeps root and its groups after staging", os.geteuid() == 0 and os.getegid() == 0,
      (os.geteuid(), os.getegid()))
print(json.dumps(out))
