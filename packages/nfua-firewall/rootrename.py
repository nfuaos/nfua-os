"""install.py --root-rename [--undo] [--dry-run]: the firewall service's root names move to the new
names in one step (rebrand phase 4 wave 3). Run as root: `sudo -n python3 install.py --root-rename`.

Forward (from the former live install: legacy bus name, service, state folder, ufw profiles):
  1. a copy of every old root file (service, bus .service / .conf, polkit .policy, each legacy ufw
     profile) goes to BACKUP with a manifest, so --undo can put them back byte for byte;
  2. the new files from this folder: the service (/usr/local/libexec/nfua-firewall/nfua-firewall-service),
     io.github.nfuaos.Firewall1.service / .conf, io.github.nfuaos.firewall.policy;
  3. each legacy ufw profile file is renamed nfua-fw-<x> with its bytes unchanged (the shipped
     ones and the user's own alike keep their ports). A ufw rule names the
     profile's [section] (e.g. "Torrent Client"), never its file, and no section changes, so every rule
     that uses one keeps working; old and new file are never both there (ufw would see each section
     twice). A shipped profile with no old file is written fresh;
  4. the legacy state folder is copied to /var/lib/nfua-firewall and then renamed
     <legacy>.migrated-<date> (never deleted);
  5. the old service (and its folder), the old .service, .conf and .policy are removed (the old bus
     name is retired, H-02: the service owns only the new name, so no file starts it under the old one);
  6. the system bus reloads its configuration (polkit reads its folder by itself). Nothing is
     restarted; ufw is never run and stays as it is (on or off).
A second run changes nothing (only a new file that differs from this folder's copy is written again).

--undo puts back exactly the state before: the old files from BACKUP (a profile whose ports were
changed in the window since keeps those ports), the old state folder under its name (with what
changed in the new one since), the new files and /var/lib/nfua-firewall removed (a copy of that
folder stays in BACKUP). It is refused while install.py --retire-old-names is in effect (undo that first:
its backup holds files this step wrote).

Refused: not root (and no fake root), an automation or test-harness variable in this process's own
environment (unless a fake root is given). --dry-run only reads. Tests use NFUA_FIREWALL_ROOT (a fake
root: no sudo, no real bus; every command only written to <root>/root-rename-commands.log).

install.py passes itself in (`main(argv, install_module)`): this file never does `import install`
(that name can find the library's own installer first on sys.path).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

from nfua_common import automation, legacy
import wire

BACKUP = "/var/backups/nfua-firewall-root-rename"
MANIFEST = BACKUP + "/manifest.json"
_OLD_BUS_PREFIX = (legacy.old("name", "io.github.nfuaos") or [""])[0]
OLD_BUS_NAME = (_OLD_BUS_PREFIX + ".Firewall1") if _OLD_BUS_PREFIX else ""
OLD_BUS_SERVICE = ("/usr/share/dbus-1/system-services/%s.service" % OLD_BUS_NAME) if OLD_BUS_NAME else ""
OLD_CONF = ("/etc/dbus-1/system.d/%s.conf" % OLD_BUS_NAME) if OLD_BUS_NAME else ""
OLD_POLICY = ("/usr/share/polkit-1/actions/%s.firewall.policy" % _OLD_BUS_PREFIX) if _OLD_BUS_PREFIX else ""
GATE_PREFIXES = automation.prefixes()
GATE_VARS = wire.HARNESS + wire.OLD_HARNESS + ("NFUA_COMMON_INSTALL_FENCE",)

I = None            # the install module (set by main)


def R(p):
    return I.R(p)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    try:
        with open(path, "rb") as f:
            return sha(f.read())
    except OSError:
        return None


def tree_sha(path):
    """One hash of a folder's names and contents (None when it is not there)."""
    if not os.path.isdir(path):
        return None
    h = hashlib.sha256()
    for top, dirs, files in os.walk(path):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(top, n)
            h.update(os.path.relpath(p, path).encode() + b"\0")
            h.update((os.readlink(p) if os.path.islink(p) else file_sha(p) or "?").encode() + b"\0")
    return h.hexdigest()


# ----------------------------------------------------------------------------- names
def old_service():
    return I.OLD_SERVICE


def old_state():
    return I.OLD_STATE_DIR


def old_files():
    """The old non-profile root files, in the order they are backed up."""
    return tuple(p for p in (I.OLD_SERVICE, OLD_BUS_SERVICE, OLD_CONF, OLD_POLICY) if p)


def new_files():
    """[(dest, repo source, mode)]: the new non-profile root files."""
    return [(d, s, m) for d, s, m in I.ROOT_FILES if not d.startswith(I.PROFILE_DIR + "/")] + [
        (I.HELPER_DATA, I.automation.DATA_FILE, 0o644)]


def shipped_profiles():
    return [(d, s, m) for d, s, m in I.ROOT_FILES if d.startswith(I.PROFILE_DIR + "/")]


def old_profiles():
    """The legacy ufw profile files there now: {old dest: new dest}."""
    out = {}
    if not I.OLD_PROFILE_PREFIX:
        return out
    try:
        names = sorted(os.listdir(R(I.PROFILE_DIR)))
    except OSError:
        return out
    for n in names:
        if n.startswith(I.OLD_PROFILE_PREFIX) and os.path.isfile(R(I.PROFILE_DIR + "/" + n)):
            out[I.PROFILE_DIR + "/" + n] = I.PROFILE_DIR + "/" + I.PROFILE_PREFIX + n[len(I.OLD_PROFILE_PREFIX):]
    return out


def sections():
    """{section name: [files]} over every ufw profile file (to prove no rule loses its profile)."""
    out = {}
    try:
        names = sorted(os.listdir(R(I.PROFILE_DIR)))
    except OSError:
        return out
    for n in names:
        p = R(I.PROFILE_DIR + "/" + n)
        try:
            with open(p, "rb") as f:
                secs = I.profile_sections(f.read())
        except OSError:
            continue
        for s in secs:
            out.setdefault(s, []).append(n)
    return out


# ----------------------------------------------------------------------------- gates
def gated_parent(pid=None, proc="/proc"):
    """The first process from this one up to pid 1 whose environment has an agent-session or
    test-harness variable (or that cannot be read / invalid pid / cycle / depth >= 128: fail closed),
    else None. Used by --root-rename and --retire-old-names."""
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
        for item in env:
            key = item.split(b"=", 1)[0].decode("ascii", "replace")
            if key.startswith(GATE_PREFIXES) or key in GATE_VARS:
                return pid
        try:
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return pid
        if ppid <= 0:
            return -1
        pid = ppid
    return None


def refusal(dry, environ=None):
    environ = os.environ if environ is None else environ
    if I.FAKE_ROOT:
        if os.path.realpath(I.FAKE_ROOT) == "/":
            return "install.py --root-rename: a fake root of / is the real root"
        return None
    if dry:
        return None                                   # reads only
    marks = sorted(k for k in environ if k.startswith(GATE_PREFIXES) or k in GATE_VARS)
    if marks:
        return ("install.py --root-rename: refused: started from an %s or a test harness (%s); "
                "the user runs this step (sudo -n python3 install.py --root-rename)" % (automation.label(), ", ".join(marks)))
    who = gated_parent()                  # sudo clears the environment: the parents count too (audit H2)
    if who:
        return ("install.py --root-rename: refused: process %s is an %s or a test harness (the "
                "user runs this step from the Desktop launcher)" % (who, automation.label()))
    if os.geteuid() != 0:
        return "install.py --root-rename: run it as root: sudo -n python3 install.py --root-rename"
    return None


# ----------------------------------------------------------------------------- actions
class Step:
    def __init__(self, dry):
        self.dry = dry

    def say(self, text):
        print(("  would " if self.dry else "  ") + text)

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

    def copy_tree(self, src, dst):
        """SRC's contents into DST (made when missing; files there are replaced)."""
        self.say("copy %s/ to %s/" % (src, dst))
        if not self.dry:
            if not os.path.isdir(R(dst)):
                os.makedirs(R(dst), mode=0o755)
                shutil.copystat(R(src), R(dst))
            shutil.copytree(R(src), R(dst), symlinks=True, dirs_exist_ok=True)

    def run(self, argv):
        """A command on the real root; on a fake root only written down (stand-in)."""
        self.say("run " + " ".join(argv))
        if self.dry:
            return 0
        if I.FAKE_ROOT:
            with open(R("/root-rename-commands.log"), "a") as f:
                f.write(" ".join(argv) + "\n")
            return 0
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
    os.chmod(tmp, 0o644)               # paths and hashes only: the user part's install / --undo reads it
    os.replace(tmp, path)


def repo(src):
    with open(os.path.join(I.HERE, src), "rb") as f:
        return f.read()


def pending():
    """True when something is still installed under the old root names and no rename is recorded."""
    if read_manifest():
        return False
    old = old_state()
    return any(p and os.path.lexists(R(p)) for p in old_files()) or bool(old_profiles()) or (
        bool(old) and os.path.isdir(R(old)))


def unique(path):
    cand, n = path, 1
    while os.path.lexists(R(cand)):
        n += 1
        cand = "%s-%d" % (path, n)
    return cand


def forward(dry):
    st = Step(dry)
    man = read_manifest()
    if man:
        print("Firewall root names: already renamed (%s); checking the new files" % man.get("time"))
        changed = False
        for dest, src, mode in new_files():
            data = repo(src)
            if file_sha(R(dest)) != sha(data):
                st.write(dest, data, mode)
                if dest in man.get("compat", {}):
                    man["compat"][dest] = sha(data)
                else:
                    man["created"][dest] = sha(data)
                changed = True
        if changed and not dry:
            reload_bus(st)
            save_manifest(man)
        print("Done: %s" % ("new files updated" if changed else "nothing to change"))
        return 0
    if not pending():
        print("Firewall root names: nothing installed under the old names here; nothing to rename "
              "(a fresh install.py uses the new names)")
        return 0
    print("Firewall root names -> io.github.nfuaos.Firewall1 / nfua-firewall%s:" % (
        " in %s" % I.FAKE_ROOT if I.FAKE_ROOT else ""))
    secs_before = sections()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    profs = old_profiles()
    new_dests = [d for d, _s, _m in new_files()] + [d for d, _s, _m in shipped_profiles()] + list(profs.values())
    man = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "backups": {}, "created": {}, "compat": {},
           "profiles": {}, "state_renamed": None, "state_copied": False,
           "new_existed": {d: file_sha(R(d)) for d in new_dests if os.path.lexists(R(d))}}
    # 1. backups of the old files (world-readable files; the copies stay root's)
    for p in list(old_files()) + list(profs):
        if not os.path.lexists(R(p)):
            continue
        with open(R(p), "rb") as f:
            data = f.read()
        copy = BACKUP + "/files" + p
        st.write(copy, data, 0o644)
        man["backups"][p] = {"sha": sha(data), "mode": os.stat(R(p)).st_mode & 0o777, "copy": copy}
    # 2. the new service, bus and polkit files
    for dest, src, mode in new_files():
        data = repo(src)
        if file_sha(R(dest)) != sha(data):
            st.write(dest, data, mode)
        (man["compat"] if dest == OLD_BUS_SERVICE else man["created"])[dest] = sha(data)
    # 3. the ufw profiles: renamed, bytes unchanged (rules name the [section], not the file)
    for old, new in sorted(profs.items()):
        with open(R(old), "rb") as f:
            data = f.read()
        have = file_sha(R(new))
        if have is not None and have != sha(data):
            print("  note: %s is there already with other contents: %s stays as it is" % (new, old))
            man["backups"].pop(old, None)
            continue
        if have is None:
            st.write(new, data, os.stat(R(old)).st_mode & 0o777)
        st.remove(old)
        man["profiles"][old] = new
        man["created"][new] = sha(data)
    for dest, src, mode in shipped_profiles():
        if dest in man["created"] or os.path.lexists(R(dest)):
            continue
        data = repo(src)                      # shipped, but not installed under the old name
        st.write(dest, data, mode)
        man["created"][dest] = sha(data)
    # 4. the state: copied to the new folder, the old one renamed (kept)
    old = old_state()
    if old and os.path.isdir(R(old)) and not os.path.islink(R(old)):
        if not os.path.exists(R(I.STATE_DIR + "/state.json")):
            man["state_copied"] = not os.path.isdir(R(I.STATE_DIR))
            st.copy_tree(old, I.STATE_DIR)
        else:
            print("  %s/state.json is there already: kept" % I.STATE_DIR)
        to = unique("%s.migrated-%s" % (old, stamp[:8]))
        st.rename(old, to)
        man["state_renamed"] = [old, to]
    # 5. the old files go (the old bus name is retired: nothing starts the service under it)
    for p in old_files():
        if p and os.path.lexists(R(p)):
            st.remove(p)
    if old_service():
        st.rmdir_empty(os.path.dirname(old_service()))
    # 6. reload
    reload_bus(st)
    if dry:
        print("Done (dry run: nothing changed).")
        return 0
    man["state_sha_after"] = tree_sha(R(I.STATE_DIR))
    man["profile_sha_after"] = {n: file_sha(R(n)) for n in man["profiles"].values()}
    save_manifest(man)
    after = sections()
    lost = sorted(s for s in secs_before if s not in after)
    twice = sorted(s for s, f in after.items() if len(f) > 1 and len(secs_before.get(s, ())) < 2)
    if lost or twice:
        print("install.py --root-rename: WARNING: ufw profiles %s%s; undo: sudo -n python3 install.py "
              "--root-rename --undo" % ("lost: %s" % ", ".join(lost) if lost else "",
                                        " twice: %s" % ", ".join(twice) if twice else ""), file=sys.stderr)
        return 1
    print("Done. The firewall service answers as io.github.nfuaos.Firewall1; every ufw profile kept its [section] name, so rules that use one keep working. "
          "The firewall itself was not touched (ufw %s). Undo: sudo -n python3 install.py --root-rename --undo"
          % I.ufw_state())
    return 0


def backward(dry):
    st = Step(dry)
    man = read_manifest()
    if not man:
        print("Firewall root names: no root rename recorded (%s); nothing to undo" % MANIFEST)
        return 0
    if I.retirenames_module().read_manifest():
        print("install.py --root-rename --undo: install.py --retire-old-names is in effect; undo it first: "
              "sudo -n python3 install.py --retire-old-names --undo", file=sys.stderr)
        return 1
    print("Firewall root names back to the old names%s:" % (" in %s" % I.FAKE_ROOT if I.FAKE_ROOT else ""))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backups = man.get("backups", {})
    for p, b in backups.items():                     # check every copy before anything changes
        if file_sha(R(b["copy"])) != b["sha"]:
            print("install.py --root-rename --undo: the backup of %s is damaged; nothing changed" % p, file=sys.stderr)
            return 1
    # the old state folder under its own name, with what changed since in the new one
    ren = man.get("state_renamed")
    if ren and not os.path.lexists(R(ren[0])) and os.path.isdir(R(ren[1])):
        st.rename(ren[1], ren[0])
    changed = tree_sha(R(I.STATE_DIR)) != man.get("state_sha_after")
    if changed and man.get("state_copied") and os.path.isdir(R(I.STATE_DIR)) and ren:
        st.copy_tree(I.STATE_DIR, ren[0])
    # the old files, byte for byte (the service first: the old bus name is never without one)
    for p in old_files():
        if p in backups:
            with open(R(backups[p]["copy"]), "rb") as f:
                st.write(p, f.read(), backups[p]["mode"])
    for p in man.get("compat", {}):
        if p not in backups and os.path.lexists(R(p)):
            st.remove(p)
    # the profiles under their old file names (with the ports they have now)
    existed = man.get("new_existed", {})
    for old, new in sorted(man.get("profiles", {}).items()):
        b = backups.get(old)
        if os.path.isfile(R(new)) and file_sha(R(new)) != man.get("profile_sha_after", {}).get(new):
            with open(R(new), "rb") as f:
                data = f.read()                      # changed in the window since: keep that
        else:
            with open(R(b["copy"]), "rb") as f:
                data = f.read()
        st.write(old, data, b["mode"] if b else 0o644)
        if new not in existed and os.path.lexists(R(new)):
            st.remove(new)
    # the other new files go (unless they were there before the rename)
    for p in sorted(man.get("created", {})):
        if p in existed or p in man.get("profiles", {}).values():
            continue
        if os.path.lexists(R(p)):
            st.remove(p)
    st.rmdir_empty(os.path.dirname(I.SERVICE))
    if man.get("state_copied") and os.path.isdir(R(I.STATE_DIR)):
        keep = unique("%s/state-at-undo-%s" % (BACKUP, stamp))
        st.say("copy %s to %s, then remove it" % (I.STATE_DIR, keep))
        if not dry:
            shutil.copytree(R(I.STATE_DIR), R(keep), symlinks=True)
            shutil.rmtree(R(I.STATE_DIR))
    reload_bus(st)
    if not dry:
        os.replace(R(MANIFEST), R(unique("%s/manifest.undone-%s.json" % (BACKUP, stamp))))
    print("Done%s. The firewall service is back under %s." % (
        " (dry run: nothing changed)" if dry else "", OLD_BUS_NAME or "its former bus name"))
    return 0


def main(argv, install_module):
    global I
    I = install_module
    opts = set(argv) - {"--root-rename"}
    if opts - {"--undo", "--dry-run"}:
        print("usage: install.py --root-rename [--undo] [--dry-run]", file=sys.stderr)
        return 2
    dry = "--dry-run" in opts
    if not dry:
        I.automation.refuse("install.py --root-rename")     # exit 3 (the library's gate)
    why = refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 2
    return backward(dry) if "--undo" in opts else forward(dry)
