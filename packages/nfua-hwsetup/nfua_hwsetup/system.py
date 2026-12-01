"""The root part: detect, plan, install / undo / status of the system files (install.py --system).

Run AS USER: every root step is one `sudo` call (the user's password is asked by sudo), and the record of
what was written (file checksums, backups, the values it changed) stays in the user's home:
~/.local/share/nfua-hwsetup/system-record.json. A file that was already there is copied to
/var/backups/nfua-hwsetup/<time>/<path> first; --undo puts it back, or removes the file, but only while
the file is still the one this installer wrote (one changed since is left alone and reported).

Every root step's result is checked: a step that fails stops the install (exit 1) or, in --undo, keeps
its entry in the record (exit 1), so the record always says what is really on the system. A command that
must still run (update-grub after a written file, a reload in --undo) is kept as `pending` and run by the
next --system / --undo. The backup folder is root's own (mode 700): whether a backup is there is asked
through sudo (`sudo test -e`), never read as the user.

Tests: $NFUA_HWSETUP_ROOT = a fake root: every file goes below it, every command is written to
<fake root>/var/log/nfua-hwsetup/commands.log instead of being run, and sudo is never called.
$NFUA_HWSETUP_ROOT_RUNNER (fake root only) = a stand-in for root: called as `RUNNER STEP TARGET...` before
each fake-root step (exit not 0 = the step fails) and as `RUNNER exists PATH` for root's view of a path
(0 there, 1 missing, else unknown).
$NFUA_SYSROOT = the fake sysfs / proc tree the detection reads (detect.py).
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

from nfua_common import automation, installer
from nfua_hwsetup import APP, detect, helper, plan

BACKUP_DIR = "/var/backups/nfua-hwsetup"
COMMAND_LOG = "/var/log/nfua-hwsetup/commands.log"           # fake root only
HARNESS_KEYS = ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_COMMON_INSTALL_FENCE", "NFUA_HIDDEN_DISPLAY",
                "NFUA_TEST_NO_ROOT")
AGENT_ENV_BPREFIXES = tuple(p.encode() for p in automation.prefixes())


def agent_ancestor_problem(proc="/proc", pid=None, max_depth=128):
    """Walk /proc/<pid>/environ from parent up to pid 1 before invoking sudo.
    Unreadable parents owned by another uid (e.g. root-owned session parent) are skipped when euid != 0;
    invalid pid/ppid <= 0, cycles, depth >= max_depth, or own-uid unreadable parents fail closed."""
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "invalid parent pid %r (failing closed)" % (pid,)
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= max_depth:
            return "parent chain loops or exceeds %d levels (failing closed)" % max_depth
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                keys = [e.split(b"=", 1)[0] for e in f.read().split(b"\0") if e]
            hit = next((k.decode(errors="replace") for k in keys if k.startswith(AGENT_ENV_BPREFIXES)), None)
            if hit:
                try:
                    with open(os.path.join(base, "comm")) as f:
                        name = f.read().strip()
                except OSError:
                    name = "?"
                return "parent %d (%s) has %s" % (pid, name, hit)
        except OSError as e:
            if uid == 0:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
            try:
                st_uid = os.stat(base).st_uid
            except OSError:
                return "cannot inspect parent %d (%s): refusing (failing closed)" % (pid, e.strerror or e)
            if st_uid == uid:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
        try:
            with open(os.path.join(base, "stat"), "rb") as f:
                stat = f.read()
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (OSError, ValueError, IndexError) as e:
            return "cannot read parent of pid %d (%s): refusing (failing closed)" % (
                pid, getattr(e, "strerror", None) or type(e).__name__)
        if ppid <= 0:
            return "invalid parent pid %d for pid %d (failing closed)" % (ppid, pid)
        pid = ppid
    return None


class Refused(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fake_root(env=None):
    env = os.environ if env is None else env
    return env.get("NFUA_HWSETUP_ROOT", "")


def real_home():
    import pwd
    try:
        own = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return False
    return os.path.realpath(os.environ.get("HOME") or "/nonexistent") == own


def in_harness(env=None):
    """A test harness, or a HOME that is not this account's own (the harnesses strip agent variables,
    so the automation check alone would not catch a test)."""
    env = os.environ if env is None else env
    return any(env.get(k) for k in HARNESS_KEYS) or not real_home()


def refusal(fake, dry, env=None, euid=None):
    """Why the real system must not be changed now, or None. A dry run and a fake root never touch it."""
    env = os.environ if env is None else env
    if fake:
        if not os.path.isabs(fake) or os.path.realpath(fake) == "/":
            return "install.py: $NFUA_HWSETUP_ROOT must be an absolute test folder, not /"
        return None
    if dry:
        return None
    if (os.geteuid() if euid is None else euid) == 0:
        return ("install.py --system: run it as your own user, not with sudo: it asks sudo itself for each file "
                "and keeps its record in your home folder")
    if automation.in_environ(env):
        return ("install.py --system: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run, --status and --plan)" % (automation.label(), automation.label()))
    why = automation.session_problem(env)
    if why:
        return "install.py --system: " + why
    if in_harness(env):
        return ("install.py --system: inside a test harness or with a HOME that is not your own the real system "
                "is never changed (use $NFUA_HWSETUP_ROOT)")
    why = agent_ancestor_problem()
    if why:
        return ("install.py --system: started from an %s (%s): run it yourself in a terminal "
                "(an %s may only use --dry-run, --status and --plan)" % (automation.label(), why, automation.label()))
    return prompt_problem(env)


_PROMPT = {}


def _has_tty():
    try:
        os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY))
        return True
    except OSError:
        return False


def _sudo_ready():
    """sudo runs without asking now (cached credentials or a rule without a password): `sudo -n true`, which
    changes nothing."""
    try:
        return subprocess.run(["sudo", "-n", "true"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def prompt_problem(env=None, has_tty=None, sudo_ready=None):
    """X1 (M-49): the root steps are plain `sudo` calls, made for a terminal: started without one (a desktop
    launcher without a terminal, a graphical program) sudo cannot ask for the password and every step would
    fail one by one. Then refuse at once with a clear message, before anything is written. A program with a
    graphical password prompt for sudo ($SUDO_ASKPASS) or sudo that needs no password now is fine. Asked
    once per run (cached); no graphical program of the shell runs these steps (Network Settings uses the
    polkit-guarded helper io.github.nfuaos.HwSetup1)."""
    env = os.environ if env is None else env
    if has_tty is None and sudo_ready is None and "v" in _PROMPT:
        return _PROMPT["v"]
    tty = (has_tty or _has_tty)()
    why = None
    if not tty and not env.get("SUDO_ASKPASS") and not (sudo_ready or _sudo_ready)():
        why = ("install.py --system: sudo cannot ask for your password here (no terminal): run it in a terminal "
               "(it asks sudo itself for each step). Nothing was changed.")
    if has_tty is None and sudo_ready is None:
        _PROMPT["v"] = why
    return why


def record_path():
    return os.path.join(installer.data_home(), APP, "system-record.json")


def read_record():
    try:
        with open(record_path()) as f:
            r = json.load(f)
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


def write_record(rec):
    p = record_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
    os.replace(tmp, p)


class Root:
    """Every root step. Fake root: below it, commands logged. Real: one sudo call each, after the guard."""

    def __init__(self, fake="", dry=False, out=print):
        self.fake = fake
        self.dry = dry
        self.out = out

    def R(self, path):
        return self.fake + path if self.fake else path

    def _guard(self):
        why = refusal(self.fake, False)
        if why:
            raise Refused(why)

    def _say(self, text):
        self.out("  %s%s" % ("would " if self.dry else "", text))

    def _runner(self, *args):
        """Fake root only: the test's stand-in for root (None when there is none), else its exit code."""
        runner = os.environ.get("NFUA_HWSETUP_ROOT_RUNNER", "") if self.fake else ""
        if not runner:
            return None
        try:
            return subprocess.run([runner] + [str(a) for a in args], timeout=30).returncode
        except (OSError, subprocess.SubprocessError):
            return 127

    def _fake_step(self, *args):
        """Fake root: False when the stand-in for root says this step fails."""
        rc = self._runner(*args)
        return rc is None or rc == 0

    def run(self, argv):
        self._say("run: " + " ".join(argv))
        if self.dry:
            return 0
        self._guard()
        if self.fake:
            p = self.R(COMMAND_LOG)
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "a") as f:
                    f.write(" ".join(argv) + "\n")
            except OSError:
                return 1
            rc = self._runner("run", *argv)
            return 0 if rc is None else rc
        try:
            return subprocess.run(["sudo"] + list(argv)).returncode
        except OSError:
            return 127

    def root_exists(self, path):
        """Is PATH there, as root sees it: True / False / None (could not tell). A file below the backup
        folder (mode 700, root's) cannot be looked at as the user: a PermissionError there says nothing, so
        the real system asks `sudo test -e`. A dry run never calls sudo: it tells what the user can see
        and None when that is nothing."""
        if self.fake:
            rc = self._runner("exists", self.R(path))
            if rc is None:
                return os.path.lexists(self.R(path))
            return {0: True, 1: False}.get(rc)
        try:
            os.lstat(path)
            return True
        except FileNotFoundError:
            return False
        except OSError:                      # PermissionError: a folder on the way is root's (700)
            pass
        if self.dry:
            return None
        self._guard()
        try:
            rc = subprocess.run(["sudo", "test", "-e", path]).returncode
        except OSError:
            return None
        return {0: True, 1: False}.get(rc)

    def read(self, path):
        try:
            with open(self.R(path), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None
        except OSError:
            return b""                       # there but unreadable: treated as someone else's file

    def write(self, dest, data, mode):
        self._say("write %s (%o)" % (dest, mode))
        if self.dry:
            return True
        self._guard()
        if self.fake:
            if not self._fake_step("write", dest):
                return False
            p = self.R(dest)
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(data)
                os.chmod(p, mode)
            except OSError:
                return False
            return True
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(data)
            tmp = f.name
        try:
            rc = subprocess.run(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode,
                                 tmp, dest]).returncode
        finally:
            os.unlink(tmp)
        return rc == 0

    def copy(self, src, dest, backup=False):
        """cp -a SRC DEST. BACKUP: DEST is below BACKUP_DIR, whose new folders are made first (mode 700);
        never `install -d` on an existing system folder (it would change that folder's mode)."""
        self._say("copy %s to %s" % (src, dest))
        if self.dry:
            return True
        self._guard()
        if backup and not dest.startswith(BACKUP_DIR + "/"):
            raise Refused("install.py --system: a backup goes below %s only: %s" % (BACKUP_DIR, dest))
        if self.fake:
            import shutil
            if not self._fake_step("copy", src, dest):
                return False
            try:
                if backup:
                    os.makedirs(self.R(BACKUP_DIR), mode=0o700, exist_ok=True)
                os.makedirs(os.path.dirname(self.R(dest)), exist_ok=True)
                shutil.copy2(self.R(src), self.R(dest))
            except OSError:
                return False
            return True
        try:
            # the backup folder itself (ours) is made / kept 700, so every backup below it is root's alone
            if backup and subprocess.run(["sudo", "install", "-d", "-m", "700", BACKUP_DIR,
                                          os.path.dirname(dest)]).returncode != 0:
                return False
            return subprocess.run(["sudo", "cp", "-a", src, dest]).returncode == 0
        except OSError:
            return False

    def listdir(self, path):
        try:
            return sorted(os.listdir(self.R(path)))
        except OSError:
            return []

    def exists(self, path):
        return os.path.exists(self.R(path))

    def remove(self, dest):
        self._say("remove %s" % dest)
        if self.dry:
            return True
        self._guard()
        if self.fake:
            if not self._fake_step("remove", dest):
                return False
            try:
                os.unlink(self.R(dest))
            except FileNotFoundError:
                pass
            except OSError:
                return False
            return True
        try:
            return subprocess.run(["sudo", "rm", "-f", dest]).returncode == 0
        except OSError:
            return False

    def set_attr(self, path, value):
        """Write a sysfs attribute (power/control)."""
        self._say("set %s = %s" % (path, value))
        if self.dry:
            return True
        self._guard()
        if self.fake:
            if not self._fake_step("set", path, value):
                return False
            p = self.R(path)
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as f:
                    f.write(value + "\n")
            except OSError:
                return False
            return True
        try:
            return subprocess.run(["sudo", "tee", path], input=value + "\n", text=True,
                                  stdout=subprocess.DEVNULL).returncode == 0
        except OSError:
            return False


# ------------------------------------------------------------------------------ report
def detected(h, n):
    lines = ["Graphics: " + h["reason"]]
    for c in h["cards"]:
        lines.append("  %s: %s, %s, %s%s%s" % (c["card"], c["driver"] or "no driver", c["slot"] or "no PCI slot",
                                              "real GPU" if c["real_gpu"] else "not a GPU",
                                              ", boot display" if c["boot_vga"] else "",
                                              ", %s" % c["state"] if c["state"] else ""))
    lap = h["laptop"]
    lines.append("Laptop: %s (chassis type %s%s; batteries: %s)" % (
        "yes" if lap["laptop"] else "no", lap["chassis"], ", " + lap["chassis_name"] if lap["chassis_name"] else "",
        ", ".join(lap["batteries"]) or "none"))
    lines.append("Network: %d physical interface(s): %s%s" % (
        n["count"], ", ".join("%s (%s, %s)" % (x["name"], x["kind"], x["operstate"]) for x in n["physical"]) or "none",
        "; virtual: " + ", ".join(n["virtual"]) if n["virtual"] else ""))
    if n["ip_brief"]:
        lines.append("  ip -br link:")
        lines += ["    " + l for l in n["ip_brief"].splitlines()]
    return lines


def show_part(p, out):
    out("[%s] %s" % ("install" if p["install"] else "skip", p["title"]))
    out("    why: " + p["why"])
    for t in p["notes"]:
        out("    note: " + t)
    for t in p["warnings"]:
        out("    WARNING: " + t)


def skipped():
    """The part ids the user opted out of (the record's `skip`)."""
    rec = read_record() or {}
    return [x for x in rec.get("skip", []) if x in plan.PART_IDS]


def grub_state(root):
    """What the GRUB name part needs, read through ROOT (the fake root in tests): is GRUB set up, the
    grub.d drop-ins' text, the name set now."""
    default = root.read(plan.GRUB_DEFAULT)
    dropins = {}
    for name in root.listdir(plan.GRUB_D):
        if name.endswith(".cfg"):
            data = root.read(plan.GRUB_D + "/" + name)
            dropins[name] = data.decode(errors="replace") if data else ""
    text = default.decode(errors="replace") if default else ""
    return {"has_grub": default is not None or any(root.exists(x) for x in plan.GRUB_PROGRAMS),
            "dropins": dropins, "name_now": plan.grub_name_now(text, dropins)}


def gather(env=None, skip=None):
    h = detect.hybrid(env)
    n = detect.nics(env)
    root = Root(fake_root(env), True)
    rule = root.read(plan.BRIDGE_RULE)
    return h, n, plan.system_plan(h, n, rule.decode(errors="replace") if rule else None,
                                  skipped() if skip is None else skip, grub_state(root),
                                  packaged=root.exists(plan.PACKAGED_HELPER))


def parse_skip(value):
    """--skip VALUE -> (list of part ids | [] for "none", None) or (None, error)."""
    names = [x.strip() for x in (value or "").split(",") if x.strip()]
    if names == ["none"]:
        return [], None
    bad = [x for x in names if x not in plan.PART_IDS]
    if not names or bad:
        return None, ("install.py --system --skip: a part id (%s) or none, not %s"
                      % (", ".join(plan.PART_IDS), ", ".join(bad) or "nothing"))
    return sorted(set(names)), None


def set_skip(skip, dry, out, env=None):
    """Keep the opt-out list in the record (the user's home, no root). Refused only where a test could reach
    the real home (a harness with the real HOME)."""
    env = os.environ if env is None else env
    rec = read_record() or {"files": {}, "sysctl_before": {}, "attrs_before": {}}
    if sorted(rec.get("skip", [])) == skip:
        out("Opt-out unchanged: %s" % (", ".join(skip) or "none"))
        return True
    if dry:
        out("would keep the opt-out in %s: %s" % (record_path(), ", ".join(skip) or "none"))
        return True
    if any(env.get(k) for k in HARNESS_KEYS) and real_home():
        out("install.py --system --skip: inside a test harness the real home's record is never changed")
        return False
    rec["skip"] = skip
    rec["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
    write_record(rec)
    out("Opt-out kept in %s: %s" % (record_path(), ", ".join(skip) or "none"))
    return True


# ------------------------------------------------------------------------------ actions
def install(dry=False, out=print, env=None, skip=None):
    """SKIP: a new opt-out list (install.py --system --skip ...), kept in the record first; None = keep."""
    fake = fake_root(env)
    if skip is not None and not set_skip(skip, dry, out, env):
        return 2
    h, n, parts = gather(env, skip)
    for line in detected(h, n):
        out(line)
    out("")
    for p in parts:
        show_part(p, out)
    todo = [p for p in parts if p["install"]]
    if not todo:
        out("\nNothing to do on this computer: no part matches its hardware. Nothing was changed.")
        return 0
    why = refusal(fake, dry, env)
    if why:
        out(why)
        return 2
    root = Root(fake, dry, out)
    rec = read_record() or {"files": {}, "sysctl_before": {}, "attrs_before": {}}
    rec.setdefault("files", {})
    rec.setdefault("sysctl_before", {})
    rec.setdefault("attrs_before", {})
    pending = [list(a) for a in rec.get("pending", []) if isinstance(a, list)]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out("\nInstalling%s%s:" % (" (dry run: nothing changes)" if dry else "", " into %s" % fake if fake else " (sudo)"))
    try:
        for p in todo:
            out("%s:" % p["id"])
            wrote = False
            for dest, data, mode in p["files"]:
                cur = root.read(dest)
                entry = rec["files"].get(dest) or {}
                if cur == data:
                    out("  %s is current" % dest)
                    rec["files"][dest] = dict(entry, sha=sha(data), part=p["id"], mode=mode,
                                              backup=entry.get("backup"))
                    continue
                backup = entry.get("backup")
                if cur is not None and not (entry and sha(cur) == entry.get("sha")):
                    backup = os.path.join(BACKUP_DIR, stamp, dest.lstrip("/"))
                    if not root.copy(dest, backup, backup=True):
                        out("install.py --system: could not back up %s; stopped" % dest)
                        return 1
                if not root.write(dest, data, mode):
                    out("install.py --system: could not write %s; stopped" % dest)
                    return 1
                wrote = True
                rec["files"][dest] = {"sha": sha(data), "part": p["id"], "mode": mode, "backup": backup}
            for key in p["sysctl"]:
                rec["sysctl_before"].setdefault(key, detect.read(detect.sp(env, "proc/sys", key.replace(".", "/"))))
            for argv in p["after"]:
                if wrote or not p.get("after_if_written") or list(argv) in pending:
                    if list(argv) not in pending:
                        pending.append(list(argv))       # kept until it ran (a failure is retried next time)
                    rc = root.run(argv)
                    if rc != 0:
                        out("install.py --system: `%s` failed (exit %s); stopped. It runs again at the next "
                            "install.py --system" % (" ".join(argv), rc))
                        return 1
                    pending.remove(list(argv))
            for attr, value in p["attrs"].items():
                before = detect.read(detect.sp(env, attr))
                if not root.set_attr(attr, value):
                    out("install.py --system: could not set %s = %s; stopped" % (attr, value))
                    return 1
                rec["attrs_before"].setdefault(attr, before)
    except Refused as e:
        out(str(e))
        return 2
    finally:
        if pending:
            rec["pending"] = pending
        else:
            rec.pop("pending", None)
        if not dry and (rec["files"] or pending or rec.get("skip") or os.path.exists(record_path())):
            rec["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
            write_record(rec)
    out("Done%s. Undo: python3 install.py --system --undo" % (" (dry run: nothing changed)" if dry else ""))
    return 0


def undo(dry=False, out=print, env=None):
    """Every step's result is checked: what could not be put back stays in the record (files, values,
    `pending` commands) and the exit is 1; the record is deleted only when everything was undone."""
    fake = fake_root(env)
    rec = read_record()
    pending = [list(a) for a in (rec or {}).get("pending", []) if isinstance(a, list)]
    if not rec or not (rec.get("files") or pending or rec.get("sysctl_before") or rec.get("attrs_before")):
        if rec and rec.get("skip"):
            out("install.py --system --undo: no files to remove; the opt-out (%s) stays (back: --skip none)"
                % ", ".join(rec["skip"]))
            return 0
        out("install.py --system --undo: nothing was installed by this account's install.py --system "
            "(no record in %s); nothing changed" % record_path())
        return 0
    why = refusal(fake, dry, env)
    if why:
        out(why)
        return 2
    root = Root(fake, dry, out)
    files = rec.get("files", {})
    left, sysctl_left, attrs_left = {}, {}, {}
    failed = []
    out("Removing the system part%s%s:" % (" (dry run: nothing changes)" if dry else "",
                                           " from %s" % fake if fake else " (sudo)"))
    try:
        for dest, e in sorted(files.items()):
            cur = root.read(dest)
            if cur is not None and sha(cur) != e.get("sha"):
                out("  %s was changed since it was installed: left alone" % dest)
                left[dest] = e
                continue
            if e.get("backup"):
                there = root.root_exists(e["backup"])
                if there is False:
                    out("  the backup of %s (%s) is missing: the file is left in place" % (dest, e["backup"]))
                    left[dest] = e
                    failed.append(dest)
                    continue
                if there is None and not dry:
                    out("  could not tell whether the backup %s is there: %s is left in place" % (e["backup"], dest))
                    left[dest] = e
                    failed.append(dest)
                    continue
                if not root.copy(e["backup"], dest):
                    out("  could not put back %s from %s: left in place" % (dest, e["backup"]))
                    left[dest] = e
                    failed.append(dest)
                    continue
            elif cur is not None and not root.remove(dest):
                out("  could not remove %s" % dest)
                left[dest] = e
                failed.append(dest)
                continue
            # the reloads this file needs after it went
            if dest.startswith("/etc/udev/"):
                pending.append(["udevadm", "control", "--reload"])
            if dest.startswith("/etc/dbus-1/"):
                pending.append(list(plan.DBUS_RELOAD))
            if dest in (plan.DISTRIBUTOR_FILE, plan.COLORS_SCRIPT):
                pending.append(list(plan.UPDATE_GRUB))      # the boot menu without the name again
        for key, before in sorted(rec.get("sysctl_before", {}).items()):
            if before is None:
                continue
            if any(d == plan.SYSCTL for d in left):
                sysctl_left[key] = before                 # our file is still there: its values stay too
                continue
            if root.run(["sysctl", "-q", "-w", "%s=%s" % (key, before)]) != 0:
                out("  could not set %s back to %s" % (key, before))
                sysctl_left[key] = before
                failed.append(key)
        todo, pending = list(dict.fromkeys(tuple(a) for a in pending)), []
        for argv in todo:
            if root.run(list(argv)) != 0:
                out("  `%s` failed: it runs again at the next install.py --system --undo" % " ".join(argv))
                pending.append(list(argv))
                failed.append(" ".join(argv))
        for attr, before in sorted(rec.get("attrs_before", {}).items()):
            if before and not root.set_attr(attr, before):
                out("  could not set %s back to %s" % (attr, before))
                attrs_left[attr] = before
                failed.append(attr)
    except Refused as e:
        out(str(e))
        return 2
    if not dry:
        if left or pending or sysctl_left or attrs_left or rec.get("skip"):
            new = {"files": left, "sysctl_before": sysctl_left, "attrs_before": attrs_left,
                   "skip": rec.get("skip", []), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            if pending:
                new["pending"] = pending
            write_record(new)
        else:
            try:
                os.unlink(record_path())
            except OSError:
                pass
    if failed:
        out("install.py --system --undo: %d step(s) failed (%s); what is left stays in %s: run --undo again"
            % (len(failed), ", ".join(failed), record_path()))
        return 1
    out("Done%s.%s%s" % (" (dry run: nothing changed)" if dry else "",
                         " The X server setting goes at the next sign-in." if any(
                             d == plan.XCONF for d in files) else "",
                         " The Wi-Fi country you chose stays in %s (remove it for the world rules)." % helper.MODPROBE
                         if plan.HELPER in files and root.read(helper.MODPROBE) is not None else ""))
    return 0


def status(env=None):
    fake = fake_root(env)
    h, n, parts = gather(env)
    rec = read_record() or {"files": {}}
    root = Root(fake, True, lambda *_a: None)
    files = {}
    for p in parts:
        for dest, data, _m in (p["files"] or []):
            files[dest] = None
    for dest in set(files) | set(rec.get("files", {})) | {plan.XCONF, plan.BRIDGE_RULE, plan.SYSCTL, plan.DISPATCHER,
                                                          plan.HELPER, plan.HELPER_CONF, plan.HELPER_SERVICE,
                                                          plan.HELPER_POLICY, plan.DISTRIBUTOR_FILE,
                                                          plan.COLORS_SCRIPT} | set(plan.HELPER_BUNDLE):
        cur = root.read(dest)
        mine = rec.get("files", {}).get(dest)
        want = next((d for p in parts for f, d, _m in p["files"] if f == dest), None)
        if cur is None:
            st = "not installed"
        elif mine and sha(cur) != mine.get("sha"):
            st = "changed since install"
        elif mine:
            st = "installed" + ("" if want is None or sha(want) == mine.get("sha") else ", older than this version: "
                                "run install.py --system")
        else:
            st = "present, not installed by this account's install.py"
        files[dest] = st
    return {"graphics": h["reason"], "network": "%d physical interface(s)" % n["count"],
            "parts": {p["id"]: {"plan": "install" if p["install"] else "nothing to do", "why": p["why"]} for p in parts},
            "files": dict(sorted(files.items())), "skip": skipped(), "pending": rec.get("pending", []),
            "record": record_path() if read_record() else None}


def main(opts, out=print, skip=None):
    dry = "--dry-run" in opts
    if "--status" in opts:
        print(json.dumps(status(), indent=1))
        return 0
    if "--undo" in opts:
        return undo(dry, out)
    return install(dry, out, skip=skip)


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:])))
