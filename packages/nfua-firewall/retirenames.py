"""install.py --retire-old-names [--undo] [--dry-run]: the firewall service's old bus name is retired
(audit H-02). Run as root: `sudo -n python3 install.py --retire-old-names` (a dry run needs no root).

After the root rename (install.py --root-rename) the old bus name (rootrename.OLD_BUS_SERVICE names it) still had a
bus activation file that started the new service, and the service owned both names: two activations
at once could start two root services, and the one that lost the new name quit with a call in flight.
Now the service owns and answers only io.github.nfuaos.Firewall1 (and asks polkit only for the new ids).

Forward:
  1. the service must be installed under the new names (else: refused, run --root-rename or --helper
     first); a service still installed under the old names is refused too (run --root-rename);
  2. a copy of every file this step removes or replaces goes to BACKUP (with a manifest), so --undo can
     put each one back byte for byte;
  3. the old bus files still present are removed (old_bus_files(): the old name's bus activation file,
     its bus policy in /etc/dbus-1/system.d and its polkit actions file);
  4. the service and its bus / polkit files are reinstalled from this folder (the same files
     --root-rename and --helper write: the service that owns only the new name, the bus policy and
     polkit actions without the old names). The ufw profiles are not touched;
  5. the system bus reloads its configuration (polkit reads its folder by itself). Nothing is restarted
     and ufw is never run: a service still running from before idles out within a minute; the next call
     starts the new copy.
A second run changes nothing (an old file that came back, or a new file that differs from this folder's
copy, is handled again; the first backup of each file is kept).

--undo puts back exactly the state before the first run: every file from BACKUP, and the files this step
wrote where nothing was before are removed; the system bus reloads. The backups stay in BACKUP.

Refused: not root (and no fake root), an automation session (nfua_common.automation.refuse),
and an automation session or test harness anywhere in the process tree (sudo clears the environment, so the
parents are read too). Tests use NFUA_FIREWALL_ROOT (a fake root: no sudo, no real bus; every command is
only written to <root>/retire-old-names-commands.log).

install.py hands itself in (I) and rootrename.py (RR); this file never does `import install`.
"""
import hashlib
import json
import os
import subprocess
import sys
import time

BACKUP = "/var/backups/nfua-firewall-retire-old-names"
MANIFEST = BACKUP + "/manifest.json"
USAGE = "usage: install.py --retire-old-names [--undo] [--dry-run]"

I = None            # the install module (set by install.retirenames_module)
RR = None           # rootrename.py (the old file names, Step)


def R(p):
    return I.R(p)


def old_bus_files():
    return tuple(p for p in (RR.OLD_BUS_SERVICE, RR.OLD_CONF, RR.OLD_POLICY) if p)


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
    """The first process from this one up to pid 1 whose environment has an automation or test-harness
    variable (or that cannot be read: fail closed), else None (rootrename.gated_parent, shared)."""
    return RR.gated_parent(pid, proc)


def refusal(dry):
    if I.FAKE_ROOT:
        if os.path.realpath(I.FAKE_ROOT) == "/":
            return "install.py --retire-old-names: a fake root of / is the real root"
        return None
    if dry:
        return None                                   # reads only
    if os.geteuid() != 0:
        return "install.py --retire-old-names: run it as root: sudo -n python3 install.py --retire-old-names"
    who = gated_parent()
    if who:
        return ("install.py --retire-old-names: refused: process %s is an %s or a test harness "
                "(the user runs this step from the Desktop launcher)" % (who, I.automation.label()))
    return None


# ----------------------------------------------------------------------------- actions
class Step:
    def __init__(self, dry):
        self.dry = dry
        self.inner = RR.Step(dry)

    def say(self, text):
        self.inner.say(text)

    def write(self, dest, data, mode):
        self.inner.write(dest, data, mode)

    def remove(self, dest):
        self.inner.remove(dest)

    def run(self, argv):
        """A command on the real root; on a fake root only written down (stand-in)."""
        self.say("run " + " ".join(argv))
        if self.dry:
            return 0
        if I.FAKE_ROOT:
            with open(R("/retire-old-names-commands.log"), "a") as f:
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
    os.chmod(tmp, 0o644)               # paths and hashes only
    os.replace(tmp, path)


def unique(path):
    cand, n = path, 1
    while os.path.lexists(R(cand)):
        n += 1
        root, ext = os.path.splitext(path)
        cand = "%s-%d%s" % (root, n, ext)
    return cand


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
    man["backups"][dest] = {"sha": sha(data), "mode": os.stat(R(dest)).st_mode & 0o777, "copy": copy}


def forward(dry):
    st = Step(dry)
    if I.OLD_SERVICE and os.path.lexists(R(I.OLD_SERVICE)):
        print("install.py --retire-old-names: the service is still installed under its old names (%s); move it "
              "first: sudo -n python3 install.py --root-rename" % I.OLD_SERVICE, file=sys.stderr)
        return 1
    if not os.path.exists(R(I.SERVICE)):
        print("install.py --retire-old-names: the service is not installed (%s); nothing to retire (install.py "
              "--helper uses only the new names)" % I.SERVICE, file=sys.stderr)
        return 1
    man = read_manifest()
    first = man is None
    if first:
        man = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "backups": {}, "absent": [], "removed": [], "written": {}}
    old_bus = RR.OLD_BUS_SERVICE.rsplit("/", 1)[1][:-len(".service")] if RR.OLD_BUS_SERVICE else "legacy"
    print("Firewall: retiring the old bus name %s%s%s:" % (
        old_bus,
        " (already done %s; checking again)" % man["time"] if not first else "",
        " in %s" % I.FAKE_ROOT if I.FAKE_ROOT else ""))
    changed = False
    for p in old_bus_files():
        if os.path.lexists(R(p)):
            backup(st, man, p)
            st.remove(p)
            if p not in man["removed"]:
                man["removed"].append(p)
            changed = True
    for dest, src, mode in RR.new_files():
        data = RR.repo(src)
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
    print("Done: %s. The firewall itself was not touched (ufw %s). Undo: sudo -n python3 install.py "
          "--retire-old-names --undo" % ("the old bus name is retired; the service answers only as "
                                         "io.github.nfuaos.Firewall1" if changed else "nothing to change", I.ufw_state()))
    return 0


def backward(dry):
    st = Step(dry)
    man = read_manifest()
    if not man:
        print("Firewall: no retire-old-names step recorded (%s); nothing to undo" % MANIFEST)
        return 0
    print("Firewall: the old bus name back as before %s%s:" % (man.get("time"), " in %s" % I.FAKE_ROOT if I.FAKE_ROOT else ""))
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
        I.automation.refuse("install.py --retire-old-names")
    why = refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 2
    return backward(dry) if "--undo" in opts else forward(dry)
