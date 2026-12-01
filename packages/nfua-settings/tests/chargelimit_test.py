#!/usr/bin/env python3
"""System > Battery charge limit: the root helper over D-Bus (private dbus-daemon, stand-in polkit, fake sysfs files
on a fake root), Settings' client (chargelimit.py) on top of it, the boot step (--boot), and the installer's --helper
step into fake roots with and without a charge limit file. This PC's real /sys is only read. No real battery, bus,
unit or sudo is ever used (run by tests/all.sh, no screen)."""
import ast
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.join(ROOT, "service"))
sys.path.insert(0, HERE)
assert os.environ.get("NFUA_HARNESS") or os.environ.get("W10_HARNESS"), "run through tests/all.sh"
import wire  # noqa: E402,F401
from nfua_common import dbus as ndbus  # noqa: E402
import chargefix  # noqa: E402
import chargelimit_helper as ch  # noqa: E402

fails = checks = 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


T = tempfile.mkdtemp(prefix="nfua-settings-charge-")
os.environ.update(XDG_DATA_HOME=os.path.join(T, "data"), XDG_CONFIG_HOME=os.path.join(T, "config"))
os.environ.pop("NFUA_SETTINGS_ROOT", None)
import chargelimit  # noqa: E402
from model import SetError  # noqa: E402

# ---- this PC: the real /sys, read only
real_kind, real_files = ch.find(ch.Ctx("/"))
check("this PC (real /sys, read only): no charge limit file, so no rows and nothing to install",
      real_kind is None and real_files == [] and chargelimit.present() is False, str((real_kind, real_files)))
import pages.laptop as laptop  # noqa: E402
check("... the Battery page's charge limit rows are left out", laptop.charge_limit_items() == [])

# ---- names, files, imports
check("bus name, object, polkit action from nfua_common.dbus", (ch.BUS_NAME, ch.OBJ, ch.ACTION) ==
      (ndbus.bus_name("ChargeLimit"), ndbus.object_path("ChargeLimit"), ndbus.polkit_action("ChargeLimit", "set-limit")))
check("Settings' client uses the same names", (chargelimit.BUS_NAME, chargelimit.OBJ, chargelimit.IFACE) ==
      (ch.BUS_NAME, ch.OBJ, ch.IFACE))
sysd = os.path.join(ROOT, "system")
check("the D-Bus service and policy files name the bus", all(ch.BUS_NAME in open(os.path.join(sysd, f)).read()
      for f in ("io.github.nfuaos.ChargeLimit1.service", "io.github.nfuaos.ChargeLimit1.conf")))
pol = open(os.path.join(sysd, "io.github.nfuaos.chargelimit.policy")).read()
check("the polkit file names the action; the password every time (auth_admin, never kept)",
      'id="%s"' % ch.ACTION in pol and "<allow_active>auth_admin</allow_active>" in pol and "_keep" not in pol)
unit_text = open(os.path.join(sysd, "nfua-settings-charge-limit.service")).read()
check("the boot unit runs the root-owned copy with --boot, only when a limit is kept",
      "ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/nfua-settings/nfua-settings-chargelimit-helper --boot"
      in unit_text and "ConditionPathExists=/var/lib/nfua-settings/charge-limit.json" in unit_text
      and "WantedBy=multi-user.target" in unit_text and os.path.basename(ch.UNIT) == "nfua-settings-charge-limit.service")
mods = set()
for n in ast.walk(ast.parse(open(os.path.join(ROOT, "service", "chargelimit_helper.py")).read())):
    if isinstance(n, ast.Import):
        mods |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom):
        mods.add((n.module or "").split(".")[0])
check("the helper imports only the standard library and gi", mods <= {"glob", "json", "os", "sys", "threading", "time",
                                                                     "gi"}, str(mods))

# ---- the file rule (no bus)
R0 = chargefix.world(os.path.join(T, "kinds"), kind=None)
check("a battery without a limit file: none", ch.find(ch.Ctx(R0))[0] is None)
R1 = chargefix.world(os.path.join(T, "std"), kind="standard", batteries=2)
k, f = ch.find(ch.Ctx(R1))
check("standard: every battery's end threshold, never a mouse's (scope Device)", k == "standard" and
      [os.path.basename(os.path.dirname(x)) for x in f] == ["BAT0", "BAT1"], str(f))
R2 = chargefix.world(os.path.join(T, "both"), kind="both")
check("both files: the kernel's standard file wins, the vendor one is the fallback", ch.find(ch.Ctx(R2))[0] == "standard")
R3 = chargefix.world(os.path.join(T, "vendor"), kind="vendor")
check("only the vendor file: the fallback", ch.find(ch.Ctx(R3)) == ("vendor", [chargefix.vendor_file(R3)]))
check("vendor: choices 80 and 100 only; standard: 100 down to 50", ch.choices("vendor") == [80, 100]
      and ch.choices("standard") == [100, 90, 80, 70, 60, 50])
for kind, v, ok in (("vendor", 80, True), ("vendor", 100, True), ("vendor", 60, False), ("vendor", 90, False),
                    ("standard", 60, True), ("standard", 19, False), ("standard", 101, False), (None, 80, False)):
    try:
        ch.check(kind, v)
        got = True
    except ch.Invalid:
        got = False
    check("check(%s, %d) %s" % (kind, v, "accepted" if ok else "refused"), got is ok)

# ---- over the private bus
R = chargefix.world(os.path.join(T, "root"), kind="standard", batteries=2, start=95)
bus = chargefix.start(R)
os.environ["NFUA_SETTINGS_CHARGE_BUS"] = bus.address
os.environ["NFUA_SETTINGS_ROOT"] = R


def try_set(v):
    try:
        return chargelimit.set_limit(v), None
    except SetError as e:
        return None, str(e)


def ends():
    return [chargefix.read(chargefix.end_file(R, n)) for n in (0, 1)]


try:
    check("the client sees the fake laptop's limit (100 %)", chargelimit.present() and chargelimit.current() == 100)
    check("the client finds the helper", chargelimit.helper_ready())
    check("the drop-down explains 80 %", dict(chargelimit.options())[80].startswith("80 % (recommended"))
    info = json.loads(chargelimit._conn().call_sync(ch.BUS_NAME, ch.OBJ, ch.IFACE, "GetInfo", None, None, 0, 5000,
                                                    None).unpack()[0])
    check("GetInfo: kind, both files by their real names, the value, no polkit", info["kind"] == "standard" and
          info["files"] == ["/sys/class/power_supply/BAT0/charge_control_end_threshold",
                            "/sys/class/power_supply/BAT1/charge_control_end_threshold"]
          and info["current"] == 100 and info["stored"] is None and bus.polkit_calls() == [], str(info))
    # refusals before polkit
    r, e = try_set(15)
    check("a value the page never offers is refused before the password", e and "outside" in e and ends() == ["100", "100"]
          and bus.polkit_calls() == [], e)
    from gi.repository import GLib  # noqa: E402
    try:
        chargelimit._conn().call_sync(ch.BUS_NAME, ch.OBJ, ch.IFACE, "SetChargeLimit", GLib.Variant("(u)", (15,)),
                                      GLib.VariantType("(s)"), 0, 5000, None)
        direct = "accepted"
    except GLib.Error as ex:
        direct = ex.message
    check("the helper itself refuses 15 % sent straight over the bus, before polkit", "Invalid" in direct
          and "outside 20 to 100" in direct and bus.polkit_calls() == [] and ends() == ["100", "100"], direct)
    code = ("import os, sys; sys.path.insert(0, %r); import chargelimit\n"
            "try:\n chargelimit.set_limit(80); print('DONE')\nexcept Exception as e: print(e)\n") % ROOT
    env = dict(os.environ, CLAUDE_TEST_MARK="1")
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    check("a caller with CLAUDE* is refused by the helper, polkit not asked", "automation session" in p.stdout
          and bus.polkit_calls() == [] and ends() == ["100", "100"], p.stdout + p.stderr[-300:])
    bus.polkit("no")
    r, e = try_set(80)
    check("polkit says no: said plainly, nothing changed", e and "not given permission" in e and ends() == ["100", "100"], e)
    bus.polkit("dismissed")
    r, e = try_set(80)
    check("the password prompt closed: nothing changed", e and "prompt was closed" in e and ends() == ["100", "100"], e)
    check("polkit was asked with the prompt, for this action", bus.polkit_calls()[-1]["interactive"]
          and bus.polkit_calls()[-1]["action"] == ch.ACTION)
    bus.polkit("yes")
    n = len(bus.polkit_calls())
    r, e = try_set(80)
    st = json.load(open(os.path.join(R, "var/lib/nfua-settings/charge-limit.json")))
    check("80 %: both batteries, kept for the boot unit", e is None and ends() == ["80", "80"] and st["limit"] == 80
          and st["kind"] == "standard" and "stops charging at 80 %" in r and "Kept for every start" in r, (r, e))
    check("... the start threshold (95) was lowered below the new end first",
          chargefix.read(os.path.join(R, "sys/class/power_supply/BAT0", ch.START)) == "75")
    check("the user install's world (no packaged unit): the helper enables nothing itself",
          not os.path.lexists(os.path.join(R, ch.WANTS.lstrip("/"))) and "boot unit" not in (r or ""), r)
    r, e = try_set(90)
    check("a second change asks the password again (auth_admin, nothing kept)", e is None and
          len(bus.polkit_calls()) == n + 2 and ends() == ["90", "90"], (r, e))
    check("the page reads the new value", chargelimit.current() == 90)
    r, e = try_set(100)
    check("100 %: no limit, said so", e is None and ends() == ["100", "100"] and "charges to 100 %" in r, (r, e))
    log = open(os.path.join(R, "var/lib/nfua-settings/chargelimit-changes.log")).read()
    check("post-auth requests are in the helper's log; pre-auth refusals are not",
          "set 80 %" in log and "invalid:" not in log and "refused (automation session" not in log, log[-300:])
    # a driver that refuses the value: said, nothing kept
    os.chmod(chargefix.end_file(R, 1), 0o444)
    if os.access(chargefix.end_file(R, 1), os.W_OK):          # running as root (never here): skip this check
        pass
    else:
        r, e = try_set(70)
        check("a driver that refuses: the error is shown, the battery already set is put back, the kept value stays "
              "the last good one", e and "refused 70" in e and ends() == ["100", "100"] and
              json.load(open(os.path.join(R, "var/lib/nfua-settings/charge-limit.json")))["limit"] == 100, (e, ends()))
    os.chmod(chargefix.end_file(R, 1), 0o644)
    # the client's own gate: no private bus = never the real system bus in a test
    del os.environ["NFUA_SETTINGS_CHARGE_BUS"]
    os.environ["NFUA_SETTINGS_CALLS"] = os.path.join(T, "calls.log")
    r, e = try_set(80)
    check("without a private bus a test reaches no system bus (or the automation gate stops it first)", e and
          ("Settings' system part" in e or "automation session" in e) and not chargelimit.helper_ready() and ends()[0] == "100", e)
    del os.environ["NFUA_SETTINGS_CALLS"]
    os.environ["NFUA_SETTINGS_CHARGE_BUS"] = bus.address
finally:
    bus.stop()

# ---- the vendor fallback over the bus
RV = chargefix.world(os.path.join(T, "vroot"), kind="vendor")
bv = chargefix.start(RV)
os.environ["NFUA_SETTINGS_CHARGE_BUS"] = bv.address
os.environ["NFUA_SETTINGS_ROOT"] = RV
try:
    r, e = try_set(70)
    check("vendor file: 70 refused before the password (80 or 100 only)", e and "only 80 or 100" in e
          and bv.polkit_calls() == [], e)
    r, e = try_set(80)
    check("vendor file: 80 written", e is None and chargefix.read(chargefix.vendor_file(RV)) == "80", (r, e))
    items = laptop.charge_limit_items()
    keys = [i.key for i in items]
    check("the Battery page: header, the drop-down (80 / 100) and the warning note", keys ==
          ["Charge limit", "battery.charge-limit", "battery.charge-limit.note"] and [v for v, _t in items[1].options] == [80, 100]
          and "80 %" in items[0].desc and items[2].tone == "warn" and "only 80 % or a full charge" in items[2].label, keys)
finally:
    bv.stop()
os.environ.pop("NFUA_SETTINGS_CHARGE_BUS", None)

# ---- the package: the boot unit ships NOT enabled; the first kept limit enables it (coordinator decision 2026-11-28)
RP = chargefix.world(os.path.join(T, "pkg"), kind="standard")
pkg_unit, wants = os.path.join(RP, ch.PKG_UNIT.lstrip("/")), os.path.join(RP, ch.WANTS.lstrip("/"))
os.makedirs(os.path.dirname(pkg_unit), exist_ok=True)
with open(os.path.join(sysd, "nfua-settings-charge-limit.service")) as f:
    open(pkg_unit, "w").write(f.read())
bp = chargefix.start(RP)
os.environ["NFUA_SETTINGS_CHARGE_BUS"] = bp.address
os.environ["NFUA_SETTINGS_ROOT"] = RP
try:
    info = json.loads(chargelimit._conn().call_sync(ch.BUS_NAME, ch.OBJ, ch.IFACE, "GetInfo", None, None, 0, 5000,
                                                    None).unpack()[0])
    check("package: GetInfo names the packaged unit, not enabled before any limit is set",
          info["unit"] == ch.PKG_UNIT and not os.path.lexists(wants), str(info))
    bp.polkit("dismissed")
    r, e = try_set(80)
    check("package: a refused password enables nothing", e and not os.path.lexists(wants), e)
    bp.polkit("yes")
    r, e = try_set(80)
    check("package: the first kept limit enables the boot unit (its wants link names the packaged unit)",
          e is None and os.path.islink(wants) and os.readlink(wants) == ch.PKG_UNIT and "Kept for every start" in r, (r, e))
    os.unlink(wants)                                     # the administrator disables it afterwards
    r, e = try_set(70)
    check("package: a later change leaves the administrator's disable alone", e is None and not os.path.lexists(wants)
          and chargefix.read(chargefix.end_file(RP)) == "70", (r, e))
finally:
    bp.stop()
os.environ.pop("NFUA_SETTINGS_CHARGE_BUS", None)
RM = chargefix.world(os.path.join(T, "masked"), kind="standard")
os.makedirs(os.path.join(RM, "usr/lib/systemd/system"), exist_ok=True)
open(os.path.join(RM, ch.PKG_UNIT.lstrip("/")), "w").write("[Unit]\n")
os.makedirs(os.path.join(RM, "etc/systemd/system"), exist_ok=True)
os.symlink("/dev/null", os.path.join(RM, "etc/systemd/system", os.path.basename(ch.PKG_UNIT)))
check("package: a masked unit is never enabled", ch.enable_boot_unit(ch.Ctx(RM)) is None
      and not os.path.lexists(os.path.join(RM, ch.WANTS.lstrip("/"))))
calls = []
check("this PC (real /, no packaged unit, no charge limit): the step does nothing, systemd is not called",
      ch.unit_path(ch.Ctx("/")) == ch.UNIT and ch.enable_boot_unit(ch.Ctx("/"), None, lambda *a: calls.append(a)) is None
      and calls == [])


class FakeConn:
    def __init__(self):
        self.calls = []

    def call_sync(self, dest, path, iface, method, params, reply, flags, timeout, cancel):
        self.calls.append((dest, path, iface, method, params.unpack() if params is not None else None))


fc = FakeConn()
ch.systemd_enable(fc, "nfua-settings-charge-limit.service")
check("the real system's step is systemd's own EnableUnitFiles (not runtime, no force) then Reload, on the bus it is given",
      [c[3:] for c in fc.calls] == [("EnableUnitFiles", (["nfua-settings-charge-limit.service"], False, False)),
                                    ("Reload", None)] and fc.calls[0][:3] == ("org.freedesktop.systemd1",
      "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager"), str(fc.calls))

# ---- the boot step
RB = chargefix.world(os.path.join(T, "boot"), kind="standard")
check("boot: nothing kept = nothing done", ch.boot_apply(ch.Ctx(RB), wait=0) == (0, "no charge limit kept: nothing to do")
      and chargefix.read(chargefix.end_file(RB)) == "100")
ch.keep(ch.Ctx(RB), 80, "standard")
rc, line = ch.boot_apply(ch.Ctx(RB), wait=0)
check("boot: the kept 80 % is put back", rc == 0 and chargefix.read(chargefix.end_file(RB)) == "80" and "80 %" in line, line)
RW = chargefix.world(os.path.join(T, "late"), kind=None)
ch.keep(ch.Ctx(RW), 80, "standard")
slept = []


def late(_s):                                           # the battery driver's file appears after two seconds
    slept.append(1)
    if len(slept) == 2:
        chargefix._w(chargefix.end_file(RW), "100\n")


rc, line = ch.boot_apply(ch.Ctx(RW), wait=30, sleep=late)
check("boot: waits for a driver that comes up late", rc == 0 and len(slept) == 2 and chargefix.read(chargefix.end_file(RW)) == "80",
      line)
RN = chargefix.world(os.path.join(T, "never"), kind=None)
ch.keep(ch.Ctx(RN), 80, "standard")
rc, line = ch.boot_apply(ch.Ctx(RN), wait=0)
check("boot: no file at all: a failed unit with the reason, nothing written", rc == 1 and "no charge limit file" in line, line)
ch.keep(ch.Ctx(RV), 70, "vendor")
rc, line = ch.boot_apply(ch.Ctx(RV), wait=0)
check("boot: a kept value the file cannot take is not written", rc == 1 and chargefix.read(chargefix.vendor_file(RV)) == "80",
      line)
p = subprocess.run([sys.executable, os.path.join(ROOT, "service", "chargelimit_helper.py"), "--boot"],
                   capture_output=True, text=True, timeout=30)
check("--boot as a normal user: refused, nothing done", p.returncode == 2 and "runs as root" in p.stderr, p.stderr)

# ---- install.py --helper into fake roots (never sudo)
inst = [sys.executable, os.path.join(ROOT, "install.py")]
CHARGE = {"/usr/local/libexec/nfua-settings/nfua-settings-chargelimit-helper": 0o755,
          "/usr/share/dbus-1/system-services/io.github.nfuaos.ChargeLimit1.service": 0o644,
          "/etc/dbus-1/system.d/io.github.nfuaos.ChargeLimit1.conf": 0o644,
          "/usr/share/polkit-1/actions/io.github.nfuaos.chargelimit.policy": 0o644,
          "/etc/systemd/system/nfua-settings-charge-limit.service": 0o644}
WANTS = "/etc/systemd/system/multi-user.target.wants/nfua-settings-charge-limit.service"


def env_for(fr, home):
    os.makedirs(home, exist_ok=True)
    e = dict(os.environ, NFUA_SETTINGS_INSTALL_ROOT=fr, HOME=home, XDG_DATA_HOME=home + "/.local/share",
             XDG_CONFIG_HOME=home + "/.config")
    e.pop("NFUA_SETTINGS_ROOT", None)
    return e


FD = os.path.join(T, "desk")                             # a stand-in of this PC: no battery at all
os.makedirs(FD)
env = env_for(FD, os.path.join(T, "home-desk"))
p = subprocess.run(inst + ["--helper"], env=env, capture_output=True, text=True, timeout=60)
check("a desktop without a charge limit: --helper skips that part (no helper, no unit, no link)", p.returncode == 0
      and "skipped: battery charge limit" in p.stdout and not any(os.path.lexists(FD + f) for f in list(CHARGE) + [WANTS])
      and os.path.isfile(FD + "/usr/local/libexec/nfua-settings/nfua-settings-gpu-helper"), p.stdout + p.stderr)
p = subprocess.run(inst + ["--status"], env=env, capture_output=True, text=True, timeout=60)
check("... --status: its five files 'not needed', the eight others current", p.stdout.count("not needed") == 5
      and p.stdout.count("current") == 8 and "chargelimit-helper" not in p.stdout.split("version", 1)[-1], p.stdout)
p = subprocess.run(inst + ["--undo"], env=env, capture_output=True, text=True, timeout=60)
check("... --undo: no charge limit step there", p.returncode == 0 and "disable" not in p.stdout, p.stdout + p.stderr)

FL = os.path.join(T, "laptop")                           # a laptop with the kernel's file
chargefix.world(FL, kind="standard")
env = env_for(FL, os.path.join(T, "home-laptop"))
p = subprocess.run(inst + ["--helper", "--dry-run"], env=env, capture_output=True, text=True, timeout=60)
check("a laptop: --dry-run names the five files and the enable, writes nothing", p.returncode == 0
      and "would write /etc/systemd/system/nfua-settings-charge-limit.service" in p.stdout and "would enable" in p.stdout
      and not any(os.path.lexists(FL + f) for f in CHARGE), p.stdout + p.stderr)
p = subprocess.run(inst + ["--helper"], env=env, capture_output=True, text=True, timeout=60)
check("a laptop: --helper writes the helper, D-Bus, polkit files and the boot unit, and enables it", p.returncode == 0
      and all(os.path.isfile(FL + f) and (os.stat(FL + f).st_mode & 0o777) == m for f, m in CHARGE.items())
      and os.readlink(FL + WANTS) == "/etc/systemd/system/nfua-settings-charge-limit.service"
      and open(FL + "/usr/local/libexec/nfua-settings/nfua-settings-chargelimit-helper").read()
      == open(os.path.join(ROOT, "service", "chargelimit_helper.py")).read()
      and "and the battery charge limit" in p.stdout, p.stdout + p.stderr)
p = subprocess.run(inst + ["--status"], env=env, capture_output=True, text=True, timeout=60)
check("... --status: all 13 files current, the charge helper's version listed", p.stdout.count("current") == 13
      and "not needed" not in p.stdout and "version   %s /usr/local/libexec/nfua-settings/nfua-settings-chargelimit-helper" % ch.VERSION
      in p.stdout, p.stdout)
p = subprocess.run(inst + ["--undo"], env=env, capture_output=True, text=True, timeout=60)
check("... --undo: unit disabled (link gone) and every file removed, the sysfs untouched", p.returncode == 0
      and not any(os.path.lexists(FL + f) for f in list(CHARGE) + [WANTS]) and "disable nfua-settings-charge-limit" in p.stdout
      and chargefix.read(chargefix.end_file(FL)) == "100", p.stdout + p.stderr)
env.pop("NFUA_SETTINGS_INSTALL_ROOT")
p = subprocess.run(inst + ["--helper", "--dry-run"], env=env, capture_output=True, text=True, timeout=60)
check("this PC, real /, --dry-run (read only): the charge limit part is skipped", p.returncode == 0
      and "skipped: battery charge limit" in p.stdout and "nfua-settings-charge-limit" not in p.stdout, p.stdout + p.stderr)
p = subprocess.run(inst + ["--helper"], env=env, capture_output=True, text=True, timeout=60)
check("without a fake root, inside the harness: refused, no sudo", p.returncode == 2
      and ("test harness" in p.stderr or "automation session" in p.stderr), p.stdout + p.stderr)
import shutil  # noqa: E402
shutil.rmtree(T, ignore_errors=True)
print("chargelimit: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
