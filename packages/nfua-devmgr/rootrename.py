"""install.py --root-rename [--undo] [--dry-run]: the root names of Device Manager's helper move to the
new names in one step (rebrand phase 4 wave 3). Run as root: `sudo -n python3 install.py --root-rename`.

Forward (from the live old-name install: ds.OLD_BUS_NAME + ds.OLD_HELPER + ds.OLD_STATE_DIR):
  1. a copy of every old root file goes to BACKUP (with a manifest), so --undo can put them back byte for byte;
  2. the new files: the helper (/usr/local/libexec/nfua-devmgr/nfua-devmgr-helper, a root-owned copy of
     service/devservice.py), io.github.nfuaos.DevMgr1.service / .conf, io.github.nfuaos.devmgr.policy,
     /var/lib/nfua-devmgr;
  3. the state moves: the helper's own --migrate copies disabled.json + changes.log and writes the udev rules
     as 61-nfua-devmgr-disabled.rules (new helper path, every boot word); the old rules file goes;
  4. ds.OLD_STATE_DIR is renamed <old>.migrated-<date> (never deleted);
  5. the old helper (and its folder), the old .service, .conf and .policy are removed (the old bus name
     is retired, H-02: the helper owns only the new name, so no file starts it under the old one);
  6. the system bus reloads its configuration, udev its rules. Nothing is restarted.
A second run changes nothing (only a new file that differs from this folder's copy is written again).

--undo puts back exactly the state before: the old files from BACKUP, the old state folder under its
name (with the current list of disabled devices, when it changed since), the old rules file; the new
files and /var/lib/nfua-devmgr are removed (a copy of that folder stays in BACKUP). It is refused while
install.py --retire-old-names is in effect (undo that first: its backup holds files this step wrote).

Refused: not root (and no fake root), an automation session or a test harness anywhere in the process
tree (sudo clears the environment, so the parents are read too). Tests use NFUA_DEVMGR_INSTALL_ROOT
(a fake root: no sudo, no real bus, every command only written to <root>/root-rename-commands.log).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import install
import devservice as ds
from nfua_common import automation

BACKUP = "/var/backups/nfua-devmgr-root-rename"
MANIFEST = BACKUP + "/manifest.json"
OLD_SERVICE = ("/usr/share/dbus-1/system-services/%s.service" % ds.OLD_BUS_NAME) if ds.OLD_BUS_NAME else ""
OLD_CONF = ("/etc/dbus-1/system.d/%s.conf" % ds.OLD_BUS_NAME) if ds.OLD_BUS_NAME else ""
OLD_POLICY = ("/usr/share/polkit-1/actions/%s.devmgr.policy" % ds.OLD_PREFIX) if ds.OLD_PREFIX else ""
OLD_FILES = tuple(p for p in (ds.OLD_HELPER, OLD_SERVICE, OLD_CONF, OLD_POLICY, ds.OLD_RULES) if p)
NEW_FILES = tuple(d for d, _s, _m in install.ROOT_FILES)
GATE_VARS = tuple(p.encode() for p in automation.prefixes()) + (
    b"NFUA_HARNESS=", b"NFUA_HIDDEN_DISPLAY=", b"NFUA_COMMON_INSTALL_FENCE=", b"NFUA_COMMON_RESTART_TEST=")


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


# ----------------------------------------------------------------------------- gates
def gated_parent(pid=None, proc="/proc"):
    """The first process from this one up to pid 1 whose environment has an agent-session or
    test-harness variable (or that cannot be read / invalid pid / cycle / depth >= 128: fail closed),
    else None."""
    pid = os.getpid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return -1
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= 128:
            return pid if pid in seen else -1
        seen.add(pid)
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read().split(b"\0")
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                stat = f.read()
        except OSError:
            return pid
        if any(item.startswith(v) for item in env for v in GATE_VARS):
            return pid
        try:
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return pid
        if ppid <= 0:
            return -1
        pid = ppid
    return None


def refusal(dry):
    if install.FAKE_ROOT:
        if os.path.realpath(install.FAKE_ROOT) == "/":
            return "install.py --root-rename: a fake root of / is the real root"
        return None
    if dry:
        return None
    if automation.in_environ():
        return ("install.py --root-rename: refused: started from an %s (%s); the user runs "
                "this step from the Desktop launcher" % (automation.label(), automation.keys()[0]))
    if os.geteuid() != 0:
        return "install.py --root-rename: run it as root: sudo -n python3 install.py --root-rename"
    who = gated_parent()
    if who:
        return ("install.py --root-rename: refused: process %s is an %s or a test harness "
                "(the user runs this step from the Desktop launcher)" % (who, automation.label()))
    return None


# ----------------------------------------------------------------------------- actions
class Step:
    def __init__(self, dry):
        self.dry = dry
        self.log = []

    def say(self, text):
        print(("  would " if self.dry else "  ") + text)
        self.log.append(text)

    def write(self, dest, data, mode):
        self.say("write %s (%o)" % (dest, mode))
        if self.dry:
            return
        path = R(dest)
        os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
        tmp = "%s.nfua-tmp%d" % (path, os.getpid())
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)

    def remove(self, dest):
        self.say("remove %s" % dest)
        if not self.dry and os.path.lexists(R(dest)):
            os.unlink(R(dest))

    def rmdir_empty(self, dest):
        if os.path.isdir(R(dest)) and not os.listdir(R(dest)):
            self.say("remove empty folder %s" % dest)
            if not self.dry:
                os.rmdir(R(dest))

    def rename(self, src, dst):
        self.say("rename %s -> %s" % (src, dst))
        if not self.dry:
            os.rename(R(src), R(dst))

    def run(self, argv):
        """A command on the real root; on a fake root only written down (stand-in)."""
        self.say("run " + " ".join(argv))
        if self.dry:
            return 0
        if install.FAKE_ROOT:
            with open(R("/root-rename-commands.log"), "a") as f:
                f.write(" ".join(argv) + "\n")
            return 0
        return subprocess.run(argv, stdin=subprocess.DEVNULL).returncode


def reload_all(st):
    st.run(["busctl", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReloadConfig"])
    st.run(["udevadm", "control", "--reload"])


def read_manifest():
    try:
        with open(R(MANIFEST)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def repo(src):
    with open(os.path.join(install.HERE, src), "rb") as f:
        return f.read()


def devices():
    return ds.Devices(ds.Paths(install.FAKE_ROOT), unmounter="unused (migrate only)")


def state_sha():
    return file_sha(R(ds.STATE_DIR + "/disabled.json"))


def forward(dry):
    st = Step(dry)
    man = read_manifest()
    old_there = [p for p in OLD_FILES if os.path.lexists(R(p))]
    if man:
        print("Device Manager root names: already renamed (%s); checking the new files" % man.get("time"))
        changed = False
        for dest, src, mode in install.ROOT_FILES:
            data = repo(src)
            if file_sha(R(dest)) != sha(data):
                st.write(dest, data, mode)
                man["created"][dest] = sha(data)
                changed = True
        if changed and not dry:
            reload_all(st)
            save_manifest(man)
        print("Done: %s" % ("new files updated" if changed else "nothing to change"))
        return 0
    if not old_there and (not ds.OLD_STATE_DIR or not os.path.isdir(R(ds.OLD_STATE_DIR))):
        print("Device Manager root names: no helper under the old names here; nothing to rename "
              "(a fresh install uses install.py --helper)")
        return 0
    print("Device Manager root names -> io.github.nfuaos.DevMgr1 / nfua-devmgr%s:" % (
        " in %s" % install.FAKE_ROOT if install.FAKE_ROOT else ""))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    man = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "backups": {}, "created": {}, "compat": {},
           "state_renamed": None, "state_dir_created": not os.path.isdir(R(ds.STATE_DIR)),
           "new_existed": {d: file_sha(R(d)) for d in NEW_FILES + (ds.RULES,) if os.path.lexists(R(d))}}
    # 1. backups of the old files
    for p in old_there:
        with open(R(p), "rb") as f:
            data = f.read()
        copy = BACKUP + "/files" + p
        st.write(copy, data, 0o644)      # copies of world-readable files
        man["backups"][p] = {"sha": sha(data), "mode": os.stat(R(p)).st_mode & 0o777, "copy": copy}
    # 2. the new files
    for dest, src, mode in install.ROOT_FILES:
        data = repo(src)
        if file_sha(R(dest)) != sha(data):
            st.write(dest, data, mode)
        man["created"][dest] = sha(data)
    if man["state_dir_created"]:
        st.say("make folder %s (755)" % ds.STATE_DIR)
        if not dry:
            os.makedirs(R(ds.STATE_DIR), mode=0o755, exist_ok=True)
    # 3. the state and rules under the new names (the helper's own code)
    if install.FAKE_ROOT:
        st.say("migrate (fake root, in process)")
        if not dry:
            print("    " + devices().migrate())
    elif st.run(["/usr/bin/python3", "-I", "-B", ds.HELPER, "--migrate"]) != 0:
        print("install.py --root-rename: moving the state failed; run --root-rename --undo", file=sys.stderr)
        if not dry:
            save_manifest(man)
        return 1
    if ds.OLD_RULES and os.path.lexists(R(ds.OLD_RULES)):
        st.remove(ds.OLD_RULES)
    # 4. the old state folder keeps its contents under a new name
    if ds.OLD_STATE_DIR and os.path.isdir(R(ds.OLD_STATE_DIR)) and not os.path.islink(R(ds.OLD_STATE_DIR)):
        to = "%s.migrated-%s" % (ds.OLD_STATE_DIR, stamp[:8])
        n = 1
        while os.path.lexists(R(to)):
            n += 1
            to = "%s.migrated-%s-%d" % (ds.OLD_STATE_DIR, stamp[:8], n)
        st.rename(ds.OLD_STATE_DIR, to)
        man["state_renamed"] = [ds.OLD_STATE_DIR, to]
    # 5. the old files go (the old bus name is retired: nothing starts the helper under it)
    for p in (ds.OLD_HELPER, OLD_SERVICE, OLD_CONF, OLD_POLICY):
        if p and os.path.lexists(R(p)):
            st.remove(p)
    if ds.OLD_HELPER:
        st.rmdir_empty(os.path.dirname(ds.OLD_HELPER))
    man["state_sha_after"] = state_sha() if not dry else None
    # 6. reload
    reload_all(st)
    if not dry:
        save_manifest(man)
    print("Done%s. Device Manager's helper answers as io.github.nfuaos.DevMgr1. Undo: sudo -n python3 install.py "
          "--root-rename --undo" % (" (dry run: nothing changed)" if dry else ""))
    return 0


def save_manifest(man):
    path = R(MANIFEST)
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(man, f, indent=1)
    os.chmod(tmp, 0o644)               # paths and hashes only: the user part's --undo reads it
    os.replace(tmp, path)


def unique(path):
    """PATH, or PATH-2, PATH-3 ... when it is taken (two runs in the same second)."""
    cand, n = path, 1
    while os.path.lexists(R(cand)):
        n += 1
        root, ext = os.path.splitext(path) if path.endswith(".json") else (path, "")
        cand = "%s-%d%s" % (root, n, ext)
    return cand


def backward(dry):
    st = Step(dry)
    man = read_manifest()
    if not man:
        print("Device Manager root names: no root rename recorded (%s); nothing to undo" % MANIFEST)
        return 0
    import retirenames
    if retirenames.read_manifest():
        print("install.py --root-rename --undo: install.py --retire-old-names is in effect; undo it first: "
              "sudo -n python3 install.py --retire-old-names --undo", file=sys.stderr)
        return 1
    print("Device Manager root names back to the old names%s:" % (" in %s" % install.FAKE_ROOT if install.FAKE_ROOT else ""))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    changed = state_sha() != man.get("state_sha_after")
    cur = None
    if changed:
        try:
            with open(R(ds.STATE_DIR + "/disabled.json")) as f:
                cur = json.load(f)
        except (OSError, ValueError):
            cur = {"disabled": {}}
    # the old state folder under its own name
    ren = man.get("state_renamed")
    if ren and not os.path.lexists(R(ren[0])) and os.path.isdir(R(ren[1])):
        st.rename(ren[1], ren[0])
    if changed and ds.OLD_STATE_DIR:                  # devices disabled / enabled since: keep the user's list
        st.say("copy the current list of disabled devices to %s" % ds.OLD_STATE_DIR)
        if not dry:
            os.makedirs(R(ds.OLD_STATE_DIR), mode=0o755, exist_ok=True)
            for name in ("disabled.json", "changes.log"):
                src = R(ds.STATE_DIR + "/" + name)
                if os.path.exists(src):
                    shutil.copy2(src, R(ds.OLD_STATE_DIR + "/" + name))
    # the old files, byte for byte
    for p, b in sorted(man.get("backups", {}).items()):
        if p == ds.OLD_RULES and changed:
            continue
        with open(R(b["copy"]), "rb") as f:
            data = f.read()
        if sha(data) != b["sha"]:
            print("install.py --root-rename --undo: the backup of %s is damaged; nothing more changed" % p, file=sys.stderr)
            return 1
        st.write(p, data, b["mode"])
    if changed and ds.OLD_RULES:
        kept = {d: e for d, e in (cur or {}).get("disabled", {}).items() if not e.get("pending")}
        text = ds.rule_lines(kept, ds.OLD_HELPER)
        if text:
            st.write(ds.OLD_RULES, text.encode(), 0o644)
        elif os.path.lexists(R(ds.OLD_RULES)):
            st.remove(ds.OLD_RULES)
    for p in man.get("compat", {}):
        if p not in man.get("backups", {}):
            st.remove(p)
    # the new files go (unless they were there before the rename)
    existed = man.get("new_existed", {})
    for p in sorted(set(man.get("created", {})) | {ds.RULES}):
        if p in existed:
            continue
        if os.path.lexists(R(p)):
            st.remove(p)
    st.rmdir_empty(os.path.dirname(ds.HELPER))
    if man.get("state_dir_created") and os.path.isdir(R(ds.STATE_DIR)):
        keep = unique("%s/state-at-undo-%s" % (BACKUP, stamp))
        st.say("copy %s to %s, then remove it" % (ds.STATE_DIR, keep))
        if not dry:
            shutil.copytree(R(ds.STATE_DIR), R(keep), symlinks=True)
            shutil.rmtree(R(ds.STATE_DIR))
    reload_all(st)
    if not dry:
        os.replace(R(MANIFEST), R(unique("%s/manifest.undone-%s.json" % (BACKUP, stamp))))
    print("Done%s. The helper is back under %s." % (" (dry run: nothing changed)" if dry else "", ds.OLD_BUS_NAME))
    return 0


def main(argv):
    opts = set(argv) - {"--root-rename"}
    if opts - {"--undo", "--dry-run"}:
        print("usage: install.py --root-rename [--undo] [--dry-run]", file=sys.stderr)
        return 2
    dry = "--dry-run" in opts
    why = refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 2
    return backward(dry) if "--undo" in opts else forward(dry)
