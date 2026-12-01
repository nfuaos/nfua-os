"""install.py --retire-old-names [--undo] [--dry-run]: the helper's old bus name is retired (audit H-02).
Run as root: `sudo -n python3 install.py --retire-old-names` (a dry run needs no root).

After the root rename (install.py --root-rename) the old bus name (devservice.OLD_BUS_NAME) still had a
bus activation file that started the new helper, and the helper owned both names: two activations at
once could start two root helpers, and the one that lost the new name quit with a call in flight.
Now the helper owns and answers only io.github.nfuaos.DevMgr1 (and asks polkit only for the new ids).

Forward:
  1. the helper must be installed under the new names (else: refused, run --root-rename or --helper
     first); an old helper still installed under the old names is refused too (run --root-rename);
  2. a copy of every file this step removes or replaces goes to BACKUP (with a manifest), so --undo can
     put each one back byte for byte;
  3. the old bus files still present are removed (OLD_BUS_FILES: the old name's bus activation file, its
     bus policy in /etc/dbus-1/system.d and its polkit actions file);
  4. the helper and its bus / polkit files are reinstalled from this folder (the same files --root-rename
     and --helper write: the helper that owns only the new name, the bus policy and polkit actions
     without the old names);
  5. the system bus reloads its configuration (polkit reads its folder by itself). Nothing is
     restarted: a helper still running from before idles out within a minute; the next call starts the
     new copy.
A second run changes nothing (an old file that came back, or a new file that differs from this folder's
copy, is handled again; the first backup of each file is kept).

--undo puts back exactly the state before the first run: every file from BACKUP, and the files this step
wrote where nothing was before are removed; the system bus reloads. The backups stay in BACKUP.

Refused: not root (and no fake root), an automation session (nfua_common.automation.refuse) or an
automation session / test harness anywhere in the process tree (sudo clears the environment, so the parents
are read too). Tests use NFUA_DEVMGR_INSTALL_ROOT (a fake root: no sudo, no real bus; every command is
only written to <root>/retire-old-names-commands.log).
"""
import hashlib
import json
import os
import sys
import time

import install
import devservice as ds
import rootrename as rr

BACKUP = "/var/backups/nfua-devmgr-retire-old-names"
MANIFEST = BACKUP + "/manifest.json"
OLD_BUS_FILES = tuple(p for p in (rr.OLD_SERVICE, rr.OLD_CONF, rr.OLD_POLICY) if p)
USAGE = "usage: install.py --retire-old-names [--undo] [--dry-run]"


def R(p):
    return install.R(p)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    try:
        with open(path, "rb") as f:
            return sha(f.read())
    except OSError:
        return None


class Step(rr.Step):
    def run(self, argv):
        """A command on the real root; on a fake root only written down (stand-in)."""
        self.say("run " + " ".join(argv))
        if self.dry:
            return 0
        if install.FAKE_ROOT:
            with open(R("/retire-old-names-commands.log"), "a") as f:
                f.write(" ".join(argv) + "\n")
            return 0
        import subprocess
        return subprocess.run(argv, stdin=subprocess.DEVNULL).returncode


def reload_bus(st):
    st.run(["busctl", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReloadConfig"])


def read_manifest():
    try:
        with open(R(MANIFEST)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_manifest(man):
    path = R(MANIFEST)
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(man, f, indent=1)
    os.chmod(tmp, 0o644)               # paths and hashes only
    os.replace(tmp, path)


def unique(path):
    cand, n = path, 1
    while os.path.lexists(R(cand)):
        n += 1
        root, ext = os.path.splitext(path)
        cand = "%s-%d%s" % (root, n, ext)
    return cand


def old_present():
    return [p for p in OLD_BUS_FILES if p and os.path.lexists(R(p))]


def refusal(dry):
    if install.FAKE_ROOT:
        if os.path.realpath(install.FAKE_ROOT) == "/":
            return "install.py --retire-old-names: a fake root of / is the real root"
        return None
    if dry:
        return None                                   # reads only
    if os.geteuid() != 0:
        return "install.py --retire-old-names: run it as root: sudo -n python3 install.py --retire-old-names"
    who = rr.gated_parent()
    if who:
        return ("install.py --retire-old-names: refused: process %s is an automation session or a test harness "
                "(the user runs this step from the Desktop launcher)" % who)
    return None


def backup(st, man, dest):
    """A copy of DEST (once: the first copy is the state before this step), or a note that nothing was there."""
    if dest in man["backups"] or dest in man["absent"]:
        return
    if not os.path.lexists(R(dest)):
        man["absent"].append(dest)
        return
    with open(R(dest), "rb") as f:
        data = f.read()
    copy = BACKUP + "/files" + dest
    st.write(copy, data, 0o644)          # copies of world-readable files
    man["backups"][dest] = {"sha": sha(data), "mode": os.stat(R(dest)).st_mode & 0o7777, "copy": copy}


def forward(dry):
    st = Step(dry)
    if ds.OLD_HELPER and os.path.lexists(R(ds.OLD_HELPER)):
        print("install.py --retire-old-names: the helper is still installed under its old names (%s); move it "
              "first: sudo -n python3 install.py --root-rename" % ds.OLD_HELPER, file=sys.stderr)
        return 1
    if not os.path.exists(R(ds.HELPER)):
        print("install.py --retire-old-names: the helper is not installed (%s); nothing to retire (a fresh "
              "install.py --helper uses only the new names)" % ds.HELPER, file=sys.stderr)
        return 1
    man = read_manifest()
    first = man is None
    if first:
        man = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "backups": {}, "absent": [], "removed": [], "written": {}}
    print("Device Manager: retiring the old bus name %s%s%s:" % (
        ds.OLD_BUS_NAME, " (already done %s; checking again)" % man["time"] if not first else "",
        " in %s" % install.FAKE_ROOT if install.FAKE_ROOT else ""))
    changed = False
    # the old bus files go (a copy first)
    for p in old_present():
        backup(st, man, p)
        st.remove(p)
        if p not in man["removed"]:
            man["removed"].append(p)
        changed = True
    # the helper and its files from this folder (the helper owns only the new name now)
    for dest, src, mode in install.ROOT_FILES:
        data = rr.repo(src)
        if file_sha(R(dest)) != sha(data):
            backup(st, man, dest)
            st.write(dest, data, mode)
            changed = True
        if dest in man["backups"] or dest in man["absent"]:
            man["written"][dest] = sha(data)
    if changed:
        reload_bus(st)
    if dry:
        print("Done (dry run: nothing changed).")
        return 0
    if changed or first:
        save_manifest(man)
    print("Done: %s. Undo: sudo -n python3 install.py --retire-old-names --undo" % (
        "the old bus name is retired; the helper answers only as %s" % ds.BUS_NAME if changed else "nothing to change"))
    return 0


def backward(dry):
    st = Step(dry)
    man = read_manifest()
    if not man:
        print("Device Manager: no retire-old-names step recorded (%s); nothing to undo" % MANIFEST)
        return 0
    print("Device Manager: the old bus name back as before %s%s:" % (
        man.get("time"), " in %s" % install.FAKE_ROOT if install.FAKE_ROOT else ""))
    for p, b in sorted(man.get("backups", {}).items()):       # every copy checked before anything changes
        if file_sha(R(b["copy"])) != b["sha"]:
            print("install.py --retire-old-names --undo: the backup of %s is damaged; nothing changed" % p,
                  file=sys.stderr)
            return 1
    for p, b in sorted(man.get("backups", {}).items()):
        with open(R(b["copy"]), "rb") as f:
            st.write(p, f.read(), b["mode"])
    for p in man.get("absent", []):
        if os.path.lexists(R(p)):
            st.remove(p)
    reload_bus(st)
    if not dry:
        os.replace(R(MANIFEST), R(unique("%s/manifest.undone-%s.json" % (BACKUP, time.strftime("%Y%m%d-%H%M%S")))))
    print("Done%s. The old bus files are back as they were." % (" (dry run: nothing changed)" if dry else ""))
    return 0


def main(argv):
    opts = set(argv) - {"--retire-old-names"}
    if opts - {"--undo", "--dry-run"}:
        print(USAGE, file=sys.stderr)
        return 2
    dry = "--dry-run" in opts
    if not dry:
        from nfua_common import automation
        automation.refuse("install.py --retire-old-names")
    why = refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 2
    return backward(dry) if "--undo" in opts else forward(dry)
