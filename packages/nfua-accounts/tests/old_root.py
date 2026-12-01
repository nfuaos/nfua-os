"""Stand-ins for a fake root (tests only, never the real one).

    old_root.py build ROOT [--with-state]
                               the live state from before the rename (phase 4 wave 3) in ROOT: a copy
                               of this PC's old-name root files, read (read-only) from the real /etc,
                               /usr/local, /usr/share and /var/lib (a stand-in for any that is missing
                               or unreadable), the old state folder with the names readable there;
                               --with-state adds stand-in descriptions and a change log
    old_root.py renamed ROOT   the live state after the rename and before --retire-old-names in ROOT: the
                               helper's four new files, the old bus name's activation file (starts the
                               new helper) and the old polkit file, copied read-only from this PC while
                               it is in that state, else from tests/live-renamed (the same files, kept)
    old_root.py tree ROOT OUT  every file / folder / link under ROOT with mode and sha256 (JSON), to
                               compare a fake root before and after (dbus-reload.log and the rename's
                               moved-aside folders are left out by `compare`)
    old_root.py same-new-state A B   exit 0 when two trees after a rename hold the same new state
    old_root.py compare A B    exit 0 when the two trees are the same (moved-aside .undone-* folders
                               and the stand-in reload log left out); prints the differences
"""
import hashlib
import json
import os
import sys

OLD = "org.win10shell"          # the old names, written only into a throwaway fake root
OLD_APP = "win10accounts"


def guard(root):
    real = os.path.realpath(root)
    if real == "/" or not os.environ.get("W") or not real.startswith(os.path.realpath(os.environ["W"]) + os.sep):
        sys.exit("old_root: refusing %r: not inside the harness's work folder" % root)
    return real


def put(root, path, text, mode):
    p = root + path
    os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    os.chmod(p, mode)


def live(path):
    """The real file's bytes and mode (read only), else None."""
    try:
        with open(path, "rb") as f:
            return f.read(), os.stat(path).st_mode & 0o7777
    except OSError:
        return None


def put_live(root, path, stand_in, mode):
    got = live(path)
    data, mode = got if got else (stand_in.encode(), mode)
    p = root + path
    os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    os.chmod(p, mode)
    return bool(got)


def build(root, with_state=False):
    root = guard(root)
    helper = "/usr/local/libexec/%s/%s-helper" % (OLD_APP, OLD_APP)
    n = 0
    n += put_live(root, helper, "#!/usr/bin/python3 -I\n# the old helper copy (stand-in)\n", 0o755)
    n += put_live(root, "/usr/share/dbus-1/system-services/%s.Accounts1.service" % OLD,
                  "[D-BUS Service]\nName=%s.Accounts1\nExec=/usr/bin/python3 -I %s\nUser=root\n" % (OLD, helper), 0o644)
    n += put_live(root, "/etc/dbus-1/system.d/%s.Accounts1.conf" % OLD,
                  '<busconfig><policy user="root"><allow own="%s.Accounts1"/></policy></busconfig>\n' % OLD, 0o644)
    n += put_live(root, "/usr/share/polkit-1/actions/%s.accounts.policy" % OLD,
                  '<policyconfig><action id="%s.accounts.groups"/></policyconfig>\n' % OLD, 0o644)
    state = "/var/lib/%s" % OLD_APP
    os.makedirs(root + state, mode=0o755, exist_ok=True)
    try:
        names = sorted(os.listdir(state))          # only what a plain user may list / read
    except OSError:
        names = []
    for name in names:
        if os.path.isfile(state + "/" + name):
            put_live(root, state + "/" + name, "(unreadable without root: stand-in)\n", 0o644)
    if with_state:
        put(root, state + "/descriptions.json", '{"users": {"anna": "Anna"}, "groups": {}}\n', 0o644)
        put(root, state + "/changes.log", "2026-11-16T15:56:00 uid=1000 pid=1 CreateGroup [] -> done\n", 0o644)
    os.chmod(root + state, 0o755)
    print("old_root: %d of 4 root files copied from this PC, %d state names" % (n, len(names)))


RENAMED = ("/usr/local/libexec/nfua-accounts/nfua-accounts-helper",
           "/usr/share/dbus-1/system-services/io.github.nfuaos.Accounts1.service",
           "/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf",
           "/usr/share/polkit-1/actions/io.github.nfuaos.accounts.policy",
           "/usr/share/dbus-1/system-services/%s.Accounts1.service" % OLD,
           "/usr/share/polkit-1/actions/%s.accounts.policy" % OLD)
FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live-renamed")


def renamed(root):
    """The one-release state (see `renamed` above). Returns where the files came from."""
    root = guard(root)
    got = [live(p) for p in RENAMED]
    still = got[4] is not None and b"/usr/local/libexec/nfua-accounts/" in got[4][0]   # the old name -> new helper
    from_live = still and all(g is not None for g in got)
    for p, g in zip(RENAMED, got):
        if from_live:
            data, mode = g
        else:
            with open(os.path.join(FIXTURE, p.lstrip("/").replace("/", "%")), "rb") as f:
                data = f.read()
            mode = 0o755 if p.endswith("-helper") else 0o644
        q = root + p
        os.makedirs(os.path.dirname(q), mode=0o755, exist_ok=True)
        with open(q, "wb") as f:
            f.write(data)
        os.chmod(q, mode)
    os.makedirs(root + "/var/lib/nfua-accounts", mode=0o755, exist_ok=True)
    print("old_root: the one-release state from %s" % ("this PC" if from_live else "tests/live-renamed"))
    return "live" if from_live else "fixture"


def tree(root):
    root = guard(root)
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            st = os.lstat(p)
            if os.path.islink(p):
                out[rel] = ["link", os.readlink(p)]
            elif os.path.isdir(p):
                out[rel] = ["dir", st.st_mode & 0o7777]
            else:
                with open(p, "rb") as f:
                    out[rel] = ["file", st.st_mode & 0o7777, hashlib.sha256(f.read()).hexdigest()]
    return out


def skip(rel):
    return rel == "dbus-reload.log" or rel.startswith("var/lib/nfua-accounts.undone-") or \
        rel == "var/backups" or rel.startswith("var/backups/nfua-accounts-retire-old-names")


def same_new_state(a, b):
    """Two trees after a rename hold the same new state (the dated folders and the manifest's time aside)."""
    k = lambda d: {p: v for p, v in d.items() if ".migrated-" not in p and ".undone-" not in p
                   and p not in ("dbus-reload.log", "var/lib/nfua-accounts/root-rename.json", "var/backups")
                   and not p.startswith("var/backups/nfua-accounts-retire-old-names")}
    return k(a) == k(b)


def main(argv):
    if argv[:1] == ["build"] and len(argv) in (2, 3) and argv[2:] in ([], ["--with-state"]):
        build(argv[1], with_state=argv[2:] == ["--with-state"])
        return 0
    if argv[:1] == ["renamed"] and len(argv) == 2:
        renamed(argv[1])
        return 0
    if argv[:1] == ["same-new-state"] and len(argv) == 3:
        a, b = (json.load(open(x)) for x in argv[1:])
        return 0 if same_new_state(a, b) else 1
    if argv[:1] == ["tree"] and len(argv) == 3:
        with open(argv[2], "w") as f:
            json.dump(tree(argv[1]), f, indent=0, sort_keys=True)
        return 0
    if argv[:1] == ["compare"] and len(argv) == 3:
        a, b = (json.load(open(x)) for x in argv[1:])
        a = {k: v for k, v in a.items() if not skip(k)}
        b = {k: v for k, v in b.items() if not skip(k)}
        diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        for k in diff:
            print("  differs: %s: %r -> %r" % (k, a.get(k), b.get(k)))
        return 1 if diff else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
