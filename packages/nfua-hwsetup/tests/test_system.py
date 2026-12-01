"""install.py --system end to end in fake roots (fake sysfs = fake root, fake HOME, a sudo stand-in that
must never be called): this PC's stand-in, the audit's older hybrid laptop, backups, --undo, --status,
--dry-run and the refusals."""
import json
import os

from common import check, env_for, read, root_runner, run, runner_env, summary, workdir
import fakesys

from nfua_hwsetup import plan, system

D = workdir("system")
X, RULE, SYSCTL, DISP = plan.XCONF, plan.BRIDGE_RULE, plan.SYSCTL, plan.DISPATCHER
HELPER_FILES = {plan.HELPER, plan.HELPER_CONF, plan.HELPER_SERVICE, plan.HELPER_POLICY} | set(plan.HELPER_BUNDLE)
RELOAD = " ".join(plan.DBUS_RELOAD)
PORT = "sys/devices/pci0000:00/0000:00:01.0/power/control"


def setup(name, profile, **kw):
    d = os.path.join(D, name)
    os.makedirs(d)
    root = fakesys.build(d, profile)
    return d, root, env_for(d, sysroot=root, fake=root, **kw)


def f(root, path):
    return os.path.join(root, path.lstrip("/"))


def cmds(root):
    return (read(f(root, system.COMMAND_LOG)) or "").splitlines()


def record(d):
    try:
        return json.loads(read(os.path.join(d, "home/.local/share/nfua-hwsetup/system-record.json")))
    except (TypeError, ValueError):
        return None


def sudo_called(d):
    return read(os.path.join(d, "sudo-called"))


# ---------------------------------------------------------------- this PC (stand-in): hybrid parts change nothing
d, root, env = setup("pc", "this-pc")
before = fakesys.tree(root)
rc, out = run(["--system", "--dry-run"], env)
check(rc == 0 and fakesys.tree(root) == before, "this PC: --system --dry-run exits 0 and changes nothing", out)
check("[skip] Hybrid GPU sleep: the X server" in out and "[skip] Hybrid GPU sleep: the PCIe port" in out,
      "this PC: both hybrid parts say skip", out)
check(out.count("not a hybrid laptop, nothing to do") >= 2, "this PC: and why (one graphics processor)", out)
check("would write " + X not in out and "would write " + RULE not in out, "this PC: no X / udev file would be written")
rc, out = run(["--system"], env)
check(rc == 0, "this PC: --system into the fake root", out)
check(not os.path.exists(f(root, X)) and not os.path.exists(f(root, RULE)),
      "this PC: no X config, no udev rule installed", sorted(os.listdir(f(root, "/etc/X11/xorg.conf.d"))))
check(read(f(root, "/sys/devices/pci0000:00/0000:00:03.1/power/control")) == "on\n",
      "this PC: the GPU's port power/control untouched")
check(not any(c.startswith("udevadm") for c in cmds(root)), "this PC: no udev command", cmds(root))
check(os.path.exists(f(root, SYSCTL)) and os.path.exists(f(root, DISP)),
      "this PC (two Ethernet ports): the route part is the only one installed")
rc, out = run(["--user", "--dry-run"], env)
check(rc == 0 and "Nothing to do" in out, "this PC: --user plans nothing", out)
check(sudo_called(d) is None, "this PC: sudo never called", sudo_called(d))

# ---------------------------------------------------------------- one-NIC hybrid-free machine: nothing at all, no record
d, root, env = setup("none", "desktop-igpu-dgpu")
before = fakesys.tree(root)
rc, out = run(["--system"], env)
check(rc == 0 and "Nothing to do on this computer" in out and fakesys.tree(root) == before,
      "no matching hardware: --system changes nothing and says so", out)
check(record(d) is None, "no matching hardware: no record written")

# ---------------------------------------------------------------- the older hybrid laptop
d, root, env = setup("laptop", "older-hybrid-laptop")
old_x = b"# an older hand-made file\nSection \"ServerFlags\"\nEndSection\n"
with open(f(root, X), "wb") as fh:
    fh.write(old_x)
rc, out = run(["--system", "--dry-run"], env)
check(rc == 0 and "would write " + X in out and "would write " + RULE in out and "would run: udevadm control --reload"
      in out and "would set /sys/bus/pci/devices/0000:00:01.0/power/control = auto" in out,
      "older laptop: --dry-run lists every step", out)
check(read(f(root, X), "rb") == old_x and not os.path.exists(f(root, RULE)) and record(d) is None
      and not cmds(root), "older laptop: --dry-run changed nothing")
rc, out = run(["--system"], env)
check(rc == 0, "older laptop: --system into the fake root", out)
x = read(f(root, X)) or ""
check('Option "AutoAddGPU" "off"' in x, "X config installed", x)
check('KERNEL=="0000:00:01.0"' in (read(f(root, RULE)) or ""), "udev rule installed")
check(read(f(root, PORT)) == "auto\n", "the port's power/control is auto now")
check(oct(os.stat(f(root, DISP)).st_mode & 0o777) == "0o755", "dispatcher script mode 755")
check("udevadm control --reload" in cmds(root) and "sysctl -q -p " + SYSCTL in cmds(root),
      "udev reloaded, sysctl file applied", cmds(root))
rec = record(d)
check(rec and set(rec["files"]) == {X, RULE, SYSCTL, DISP} | HELPER_FILES,
      "record in the user's home lists the 4 files + the 4 Wi-Fi country helper files (the laptop has Wi-Fi)", rec)
bk = rec["files"][X]["backup"] if rec else None
check(bk and bk.startswith(system.BACKUP_DIR + "/") and read(f(root, bk), "rb") == old_x,
      "the older X file was backed up under /var/backups/nfua-hwsetup", bk)
check(rec and rec["sysctl_before"] == {"net.ipv4.conf.all.arp_ignore": "0", "net.ipv4.conf.all.arp_announce": "0"}
      and rec["attrs_before"] == {"/sys/bus/pci/devices/0000:00:01.0/power/control": "on"},
      "the values before are in the record", rec)
st = json.loads(run(["--system", "--status"], env)[1])
check(all(st["files"][p] == "installed" for p in (X, RULE, SYSCTL, DISP)), "--status: all four installed", st)
check(st["parts"]["xconf"]["plan"] == "install", "--status: the plan per part", st["parts"])
rc, out = run(["--system"], env)
check(rc == 0 and out.count("is current") == 11 and record(d)["files"][X]["backup"] == bk,
      "a second --system: everything current, the first backup kept", out)

rc, out = run(["--system", "--undo", "--dry-run"], env)
check(rc == 0 and os.path.exists(f(root, RULE)) and "would remove " + RULE in out, "--undo --dry-run changes nothing",
      out)
rc, out = run(["--system", "--undo"], env)
check(rc == 0, "older laptop: --undo", out)
check(read(f(root, X), "rb") == old_x, "--undo put the older X file back")
check(not os.path.exists(f(root, RULE)) and not os.path.exists(f(root, SYSCTL)) and not os.path.exists(f(root, DISP)),
      "--undo removed the rule, the sysctl file and the dispatcher script")
check(read(f(root, PORT)) == "on\n", "--undo set the port back to on")
c = cmds(root)
check("sysctl -q -w net.ipv4.conf.all.arp_ignore=0" in c and "sysctl -q -w net.ipv4.conf.all.arp_announce=0" in c,
      "--undo set the ARP values back", c)
check(record(d) is None, "--undo removed the record")
rc, out = run(["--system", "--undo"], env)
check(rc == 0 and "nothing was installed" in out, "a second --undo: nothing to do", out)

# a file changed since the install is left alone by --undo
d, root, env = setup("changed", "older-hybrid-laptop")
run(["--system"], env)
with open(f(root, SYSCTL), "a") as fh:
    fh.write("net.ipv4.ip_forward = 1\n")
rc, out = run(["--system", "--undo"], env)
check(rc == 0 and os.path.exists(f(root, SYSCTL)) and "changed since it was installed: left alone" in out,
      "--undo leaves a file changed since alone and says so", out)
check(not os.path.exists(f(root, X)), "--undo still removed the unchanged files")
check(record(d) and list(record(d)["files"]) == [SYSCTL], "the record keeps only the file left alone", record(d))
check(sudo_called(d) is None, "fake root: sudo never called", sudo_called(d))

# ---------------------------------------------------------------- refusals (the real system is never changed)
d, root, env = setup("refuse", "older-hybrid-laptop")
real = dict(env)
real.pop("NFUA_HWSETUP_ROOT")
rc, out = run(["--system"], dict(real, NFUA_HARNESS="x"))
check(rc == 2 and "test harness" in out, "--system without a fake root inside a harness: refused", out)
for k, v in (("CLAUDE_X", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
    rc, out = run(["--system"], dict(real, **{k: v}))
    check(rc == 2 and "automation session" in out, "--system from an agent session (%s): refused" % k, out)
rc, out = run(["--system", "--undo"], dict(real, CLAUDE_X="1"))
check(rc == 0 and "nothing was installed" in out, "--undo without a record: nothing to refuse")
check(sudo_called(d) is None, "refusals: sudo never called", sudo_called(d))
rc, out = run(["--system", "--dry-run"], dict(real, CLAUDE_X="1"))
check(rc == 0 and "would write " + X in out and sudo_called(d) is None,
      "--dry-run on the real system from a Claude session: allowed, no sudo", out)
rc, out = run(["--system"], dict(env, NFUA_HWSETUP_ROOT="/"))
check(rc == 2 and "not /" in out, "a fake root of / is refused", out)
check(system.refusal("", False, env={}, euid=0) and "not with sudo" in system.refusal("", False, env={}, euid=0),
      "run under sudo: refused (it asks sudo itself; the record stays in the user's home)")
check(system.refusal("", True, env={"CLAUDE_X": "1"}) is None, "a dry run is never refused")
for args in (["--system", "--undo", "--status"], ["--system", "--json"], ["--plan", "--undo"], [], ["--system", "--user"],
             ["--user", "--refresh", "--dry-run"]):
    rc, out = run(args, env)
    check(rc == 2 and "usage:" in out, "usage error: %s" % " ".join(args) or "(none)", out)
rc, out = run(["--plan", "--json"], env)
try:
    js = json.loads(out)
except ValueError:
    js = {}
check(rc == 0 and js.get("graphics", {}).get("verdict") == "hybrid" and [p["id"] for p in js.get("system", [])] == list(plan.PART_IDS),
      "--plan --json", out[:300])

# ---------------------------------------------------------------- the Wi-Fi country helper (only with a Wi-Fi adapter)
d, root, env = setup("wifi", "one-nic-laptop")          # wireless only: the route part plans nothing
rc, out = run(["--system"], env)
check(rc == 0 and all(os.path.exists(f(root, p)) for p in HELPER_FILES), "Wi-Fi laptop: the 4 helper files installed",
      out)
check(oct(os.stat(f(root, plan.HELPER)).st_mode & 0o777) == "0o755" and
      read(f(root, plan.HELPER), "rb") == read(os.path.join(plan.HERE, "nfua_hwsetup/helper.py"), "rb"),
      "the helper program is a 755 copy of nfua_hwsetup/helper.py (root runs no code from the home)")
pol = read(f(root, plan.HELPER_POLICY)) or ""
check('id="io.github.nfuaos.hwsetup.regdomain"' in pol and "<allow_active>auth_admin</allow_active>" in pol
      and "auth_admin_keep" not in pol, "polkit: io.github.nfuaos.hwsetup.regdomain, the password every time", pol[-400:])
check("Exec=/usr/bin/python3 -I -B " + plan.HELPER in (read(f(root, plan.HELPER_SERVICE)) or ""),
      "the D-Bus service starts the root-owned copy with python3 -I -B")
check(RELOAD in cmds(root), "the bus reloads its configuration after the install", cmds(root))
st = json.loads(run(["--system", "--status"], env)[1])
check(all(st["files"][p] == "installed" for p in HELPER_FILES) and st["parts"]["regdomain"]["plan"] == "install",
      "--status: the helper files installed", st)
os.makedirs(f(root, "/etc/modprobe.d"), exist_ok=True)
with open(f(root, "/etc/modprobe.d/nfua-regdom.conf"), "w") as fh:     # what the helper would write later
    fh.write("options cfg80211 ieee80211_regdom=UA\n")
rc, out = run(["--system", "--undo"], env)
check(rc == 0 and not any(os.path.exists(f(root, p)) for p in HELPER_FILES), "--undo removes the helper files", out)
check(cmds(root).count(RELOAD) == 2, "--undo reloads the bus configuration too", cmds(root))
check(os.path.exists(f(root, "/etc/modprobe.d/nfua-regdom.conf")) and "Wi-Fi country you chose stays" in out,
      "--undo leaves the Wi-Fi country the user chose and says where it is", out)
d, root, env = setup("nowifi", "this-pc")
rc, out = run(["--system", "--dry-run"], env)
check("[skip] Wi-Fi country helper" in out and "no Wi-Fi adapter" in out and "nfua-hwsetup-helper" not in out,
      "no Wi-Fi adapter: the helper is not planned", out)
w = fakesys.build(os.path.join(D, "phy"), "this-pc")
os.makedirs(os.path.join(w, "sys/class/ieee80211/phy0"))
rc, out = run(["--plan"], env_for(os.path.join(D, "phy"), sysroot=w, fake=w))
check("[install] Wi-Fi country helper" in out and "phy0" in out, "a radio in sys/class/ieee80211 counts as Wi-Fi", out)

# ---------------------------------------------------------------- the user's opt-out (--skip), kept in the record
d, root, env = setup("skip", "this-pc")
before = fakesys.tree(root)
rc, out = run(["--system", "--dry-run", "--skip", "route"], env)
check(rc == 0 and "skipped by your choice" in out and "would keep the opt-out" in out and record(d) is None
      and fakesys.tree(root) == before, "--skip route --dry-run: says so, keeps nothing, changes nothing", out)
rc, out = run(["--system", "--skip", "route"], env)
check(rc == 0 and "Nothing to do on this computer" in out and fakesys.tree(root) == before,
      "this PC with --skip route: nothing to install, nothing changed", out)
check(record(d) and record(d).get("skip") == ["route"], "the opt-out is kept in the record", record(d))
check(sudo_called(d) is None, "--skip: no sudo (the record lives in the home)")
rc, out = run(["--system", "--dry-run"], env)
check(rc == 0 and "skipped by your choice" in out and "would write " + SYSCTL not in out,
      "a later --system remembers the opt-out", out)
st = json.loads(run(["--system", "--status"], env)[1])
check(st.get("skip") == ["route"] and st["parts"]["route"]["plan"] == "nothing to do", "--status shows the opt-out", st)
rc, out = run(["--system", "--undo"], env)
check(rc == 0 and "opt-out (route) stays" in out and record(d).get("skip") == ["route"],
      "--undo with nothing installed keeps the opt-out", out)
rc, out = run(["--system", "--skip=none"], env)
check(rc == 0 and os.path.exists(f(root, SYSCTL)) and record(d).get("skip") == [],
      "--skip none ends the opt-out (the route part installs again)", out)
rc, out = run(["--system", "--skip", "route"], env)
check(rc == 0 and os.path.exists(f(root, SYSCTL)) and record(d).get("skip") == ["route"] and SYSCTL in record(d)["files"],
      "an opt-out after an install removes nothing (that is --undo's job)", out)
rc, out = run(["--system", "--undo"], env)
check(rc == 0 and not os.path.exists(f(root, SYSCTL)) and record(d) == dict(record(d), skip=["route"], files={}),
      "--undo removes the files and keeps the opt-out", record(d))
for args in (["--system", "--skip", "bogus"], ["--system", "--skip"], ["--system", "--undo", "--skip", "route"],
             ["--user", "--skip", "route"], ["--system", "--skip", "route", "--skip", "xconf"]):
    rc, out = run(args, env)
    check(rc == 2, "--skip misuse refused: %s" % " ".join(args), out)

# ---------------------------------------------------------------- every root step's result counts (a stand-in for root)
RUNNER = root_runner(D)


def laptop_installed(name):
    d, root, env = setup(name, "older-hybrid-laptop")
    with open(f(root, X), "wb") as fh:
        fh.write(old_x)
    rc, out = run(["--system"], env)
    return d, root, env, rc, out


# the backup folder is root's (700): as the user nothing below it can be read, so a PermissionError must not
# count as "the backup is there"; root's own view decides (sudo test -e, here the stand-in)
d, root, env, rc, out = laptop_installed("nobackup")
ours = read(f(root, X), "rb")
bk = record(d)["files"][X]["backup"]
os.unlink(f(root, bk))
lock = f(root, system.BACKUP_DIR)
os.chmod(lock, 0)
try:
    rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER, locked=lock))
finally:
    os.chmod(lock, 0o700)
check(rc == 1 and "backup of %s" % X in out and "missing" in out and read(f(root, X), "rb") == ours,
      "--undo: a backup root says is missing (the folder unreadable for the user): the file is left, exit 1", out)
check(record(d) and list(record(d)["files"]) == [X] and not os.path.exists(f(root, RULE)),
      "... the record keeps only that file; the rest was removed", record(d))
check("exists %s" % f(root, bk) in (read(os.path.join(d, "runner-log")) or ""),
      "... asked root's view (the root runner), not the user's read", read(os.path.join(d, "runner-log")))

d, root, env, rc, out = laptop_installed("copyfail")
lock = f(root, system.BACKUP_DIR)
os.chmod(lock, 0)
try:
    rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER, locked=lock))
finally:
    os.chmod(lock, 0o700)
check(rc == 1 and "could not put back " + X in out and "step(s) failed" in out and record(d)
      and list(record(d)["files"]) == [X], "--undo: restoring a backup fails: reported, exit 1, the record keeps it", out)
rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER))
check(rc == 0 and read(f(root, X), "rb") == old_x and record(d) is None,
      "... the next --undo puts it back and only then deletes the record", out)

d, root, env, rc, out = laptop_installed("rmfail")
rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER, fail=["remove " + RULE]))
check(rc == 1 and os.path.exists(f(root, RULE)) and record(d) and list(record(d)["files"]) == [RULE]
      and not os.path.exists(f(root, DISP)), "--undo: a failed remove keeps that file in the record, exit 1", out)
rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER))
check(rc == 0 and not os.path.exists(f(root, RULE)) and record(d) is None, "... then a clean --undo", out)

d, root, env, rc, out = laptop_installed("undo-runfail")
rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER, fail=["run udevadm", "run sysctl -q -w net.ipv4.conf.all.arp_ignore",
                                                                "set /sys"]))
rec = record(d) or {}
check(rc == 1 and rec.get("pending") == [["udevadm", "control", "--reload"]] and
      rec.get("sysctl_before") == {"net.ipv4.conf.all.arp_ignore": "0"} and
      rec.get("attrs_before") == {"/sys/bus/pci/devices/0000:00:01.0/power/control": "on"} and rec.get("files") == {},
      "--undo: a failed reload, sysctl value and port setting stay in the record (pending / values), exit 1",
      (out, rec))
rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER))
c = cmds(root)
check(rc == 0 and record(d) is None and c[-2:] == ["sysctl -q -w net.ipv4.conf.all.arp_ignore=0",
                                                   "udevadm control --reload"] and read(f(root, PORT)) == "on\n",
      "... the next --undo runs only what was left, then deletes the record", (out, c[-4:]))

d, root, env = setup("inst-runfail", "older-hybrid-laptop")
rc, out = run(["--system"], runner_env(d, env, RUNNER, fail=["run udevadm"]))
rec = record(d) or {}
check(rc == 1 and "failed (exit 1); stopped" in out and rec.get("pending") == [["udevadm", "control", "--reload"]]
      and RULE in rec.get("files", {}) and not os.path.exists(f(root, SYSCTL)),
      "--system: a failed command stops the install (exit 1); the record lists what was written + the pending command",
      (out, rec))
check(read(f(root, PORT)) == "on\n" and not rec.get("attrs_before"), "... nothing after it ran (the port untouched)")
rc, out = run(["--system"], runner_env(d, env, RUNNER))
check(rc == 0 and "pending" not in (record(d) or {}) and read(f(root, PORT)) == "auto\n",
      "... the next --system finishes it", out)

d, root, env = setup("inst-setfail", "older-hybrid-laptop")
rc, out = run(["--system"], runner_env(d, env, RUNNER, fail=["set /sys"]))
check(rc == 1 and "could not set" in out and not (record(d) or {}).get("attrs_before"),
      "--system: a failed port setting stops (exit 1) and no value-before is recorded for it", (out, record(d)))

d, root, env = setup("inst-writefail", "older-hybrid-laptop")
rc, out = run(["--system"], runner_env(d, env, RUNNER, fail=["write " + RULE]))
check(rc == 1 and "could not write " + RULE in out and RULE not in (record(d) or {}).get("files", {}),
      "--system: a failed write stops (exit 1), the file is not in the record", out)

# ---------------------------------------------------------------- the real-system commands, recorded in-process (nothing runs)
calls = []


class Done:
    returncode = 0


orig_run, orig_refusal = system.subprocess.run, system.refusal
system.subprocess.run = lambda argv, **k: calls.append(list(argv)) or Done()
system.refusal = lambda *a, **k: None
try:
    r = system.Root("", False, out=lambda *_a: None)
    r.write(X, b"x", 0o644)
    r.copy(X, system.BACKUP_DIR + "/20261126-000000" + X, backup=True)
    r.copy(system.BACKUP_DIR + "/20261126-000000" + X, X)
    r.set_attr("/sys/bus/pci/devices/0000:00:01.0/power/control", "auto")
    r.remove(RULE)
    r.run(["udevadm", "control", "--reload"])
    locked = os.path.join(D, "locked")
    os.makedirs(locked)
    os.chmod(locked, 0)
    try:
        there = r.root_exists(os.path.join(locked, "backup-file"))
        free = r.root_exists(os.path.join(D, "no-such-file"))
    finally:
        os.chmod(locked, 0o700)
    try:
        r.copy(X, "/etc/elsewhere", backup=True)
        bad = False
    except system.Refused:
        bad = True
finally:
    system.subprocess.run, system.refusal = orig_run, orig_refusal
check(all(c[0] == "sudo" for c in calls), "real system: every root step is one sudo call", calls)
check(calls[0][:8] == ["sudo", "install", "-D", "-o", "root", "-g", "root", "-m"] and calls[0][8] == "644"
      and calls[0][-1] == X, "real write: sudo install -D -o root -g root -m 644 <temp> <file>", calls[0])
dirs = [c for c in calls if c[1:3] == ["install", "-d"]]
check(len(dirs) == 1 and dirs[0][-1].startswith(system.BACKUP_DIR + "/") and dirs[0][3:6] == ["-m", "700",
                                                                                         system.BACKUP_DIR],
      "install -d -m 700 only for the backup folder itself + the new one below it, never on a system folder", dirs)
check(["sudo", "test", "-e", os.path.join(locked, "backup-file")] in calls and there is True and free is False
      and not [c for c in calls if "no-such-file" in " ".join(c)],
      "a path the user cannot look at (PermissionError): root's view through sudo test -e; a missing one: no sudo",
      calls)
check(["sudo", "cp", "-a", system.BACKUP_DIR + "/20261126-000000" + X, X] in calls, "restore: sudo cp -a backup file")
check(["sudo", "tee", "/sys/bus/pci/devices/0000:00:01.0/power/control"] in calls, "sysfs value: sudo tee")
check(["sudo", "rm", "-f", RULE] in calls and ["sudo", "udevadm", "control", "--reload"] in calls, "remove + run")
check(bad, "a backup outside /var/backups/nfua-hwsetup is refused")

# ---------------------------------------------------------------- X1: no terminal = a clear refusal up front
from nfua_hwsetup import system as sysmod   # noqa: E402

no, yes = (lambda: False), (lambda: True)
why = sysmod.prompt_problem({}, has_tty=no, sudo_ready=no)
check(why and "no terminal" in why and "Nothing was changed" in why,
      "X1: started without a terminal (a desktop launcher / graphical program) and sudo would ask: refused at once "
      "with a clear message", why)
check(sysmod.prompt_problem({}, has_tty=yes, sudo_ready=no) is None, "X1: in a terminal sudo asks: fine")
check(sysmod.prompt_problem({"SUDO_ASKPASS": "/usr/bin/x"}, has_tty=no, sudo_ready=no) is None,
      "X1: a graphical askpass program for sudo: fine")
check(sysmod.prompt_problem({}, has_tty=no, sudo_ready=yes) is None, "X1: sudo needs no password now: fine")
saved = (sysmod.in_harness, sysmod.automation.session_problem, sysmod.agent_ancestor_problem, sysmod.prompt_problem)
try:
    sysmod.in_harness = lambda env=None: False
    sysmod.automation.session_problem = lambda env=None: None
    sysmod.agent_ancestor_problem = lambda *a, **k: None
    sysmod.prompt_problem = lambda env=None: "no-terminal-stand-in"
    check(sysmod.refusal("", False, env={}, euid=1000) == "no-terminal-stand-in",
          "X1: the real (not dry, not fake) run asks the terminal check last, before any step")
    check(sysmod.refusal("", True, env={}, euid=1000) is None, "X1: a dry run never asks it")
    # non-root ancestor walk catches stripped env when an ancestor has agent markers, and Root._guard enforces it
    pr = os.path.join(D, "sys-proc")
    for pid, ppid, envb in ((10, 1, b"PATH=/bin\0"), (11, 10, b"ANTIGRAVITY_AGENT=1\0"), (12, 10, b"AGY_ACCOUNT=x\0"),
                            (20, 21, b"PATH=/bin\0"), (21, 20, b"PATH=/bin\0"), (22, 0, b"PATH=/bin\0")):
        os.makedirs(os.path.join(pr, str(pid)), exist_ok=True)
        open(os.path.join(pr, str(pid), "environ"), "wb").write(envb)
        open(os.path.join(pr, str(pid), "stat"), "wb").write(b"%d (sh) S %d 0 0" % (pid, ppid))
    orig_walk = saved[2]
    check(orig_walk(pr, 10) is None and "ANTIGRAVITY_AGENT" in orig_walk(pr, 11) and "AGY_ACCOUNT" in orig_walk(pr, 12),
          "agent_ancestor_problem: clean passes, ANTIGRAVITY_AGENT and AGY_ACCOUNT caught")
    check("invalid" in orig_walk(pr, 0) and "invalid" in orig_walk(pr, -5) and "loops" in orig_walk(pr, 20)
          and "invalid parent pid 0" in orig_walk(pr, 22),
          "agent_ancestor_problem: pid<=0, cycle, ppid<=0 fail closed")
    sysmod.agent_ancestor_problem = lambda *a, **k: "parent 10 (node) has ANTIGRAVITY_AGENT"
    why_anc = sysmod.refusal("", False, env={}, euid=1000)
    check(why_anc and "automation session" in why_anc, "refusal() catches agent ancestor even with clean env", why_anc)
    refused_sudo = False
    try:
        sysmod.Root("", dry=False).run(["true"])
    except sysmod.Refused:
        refused_sudo = True
    check(refused_sudo, "Root.run() refuses before sudo when agent ancestor is present")
finally:
    sysmod.in_harness, sysmod.automation.session_problem, sysmod.agent_ancestor_problem, sysmod.prompt_problem = saved

raise SystemExit(summary())
