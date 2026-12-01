#!/usr/bin/env python3
"""Display > Graphics: the GPU power-limit root helper over D-Bus (private dbus-daemon, stand-in polkit,
stand-in nvidia-smi / systemctl on a fake root), Settings' client (gpu.py) on top of it, and the installer's
--helper step into a fake root. No real card, unit, bus or sudo is ever used (run by tests/all.sh, no screen)."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.join(ROOT, "service"))
assert os.environ.get("NFUA_HARNESS") or os.environ.get("W10_HARNESS"), "run through tests/all.sh"
import wire  # noqa: E402,F401
from nfua_common import dbus as ndbus  # noqa: E402
import gpufix  # noqa: E402
import gpu_helper as gh  # noqa: E402

fails = checks = 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


T = tempfile.mkdtemp(prefix="nfua-settings-gpu-")
# this test runs without a sandbox HOME (nfua_noscreen): Settings' own files (changes.log, config) go to its temp folder,
# never the user's (2026-11-19: every run wrote four stand-in "GPU power limit" lines into the real changes.log)
os.environ.update(XDG_DATA_HOME=os.path.join(T, "data"), XDG_CONFIG_HOME=os.path.join(T, "config"))
R = gpufix.world(os.path.join(T, "root"))
os.environ["NFUA_SETTINGS_ROOT"] = R
bus = gpufix.start(R)
os.environ["NFUA_SETTINGS_GPU_BUS"] = bus.address
import gpu  # noqa: E402
from model import SetError  # noqa: E402

UNIT = os.path.join(R, gpufix.UNIT)


def unit():
    try:
        return open(UNIT).read()
    except OSError:
        return None


def card():
    return json.load(open(os.path.join(R, "gpu.json")))["current"]


def try_set(w):
    try:
        return gpu.set_limit(w), None
    except SetError as e:
        return None, str(e)


try:
    # ---- names, files, imports
    check("bus name, object, polkit action from nfua_common.dbus", (gh.BUS_NAME, gh.OBJ, gh.ACTION) ==
          (ndbus.bus_name("Gpu"), ndbus.object_path("Gpu"), ndbus.polkit_action("Gpu", "set-power-limit")))
    check("Settings' client uses the same names", (gpu.BUS_NAME, gpu.OBJ, gpu.IFACE) == (gh.BUS_NAME, gh.OBJ, gh.IFACE))
    sysd = os.path.join(ROOT, "system")
    check("the D-Bus service and policy files name the bus", all(gh.BUS_NAME in open(os.path.join(sysd, f)).read()
          for f in ("io.github.nfuaos.Gpu1.service", "io.github.nfuaos.Gpu1.conf")))
    pol = open(os.path.join(sysd, "io.github.nfuaos.gpu.policy")).read()
    check("the polkit file names the action, password kept a while", 'id="%s"' % gh.ACTION in pol and "auth_admin_keep" in pol)
    check("the service runs the root-owned copy, never the home", "/usr/local/libexec/nfua-settings/" in
          open(os.path.join(sysd, "io.github.nfuaos.Gpu1.service")).read())
    mods = set()
    for n in ast.walk(ast.parse(open(os.path.join(ROOT, "service", "gpu_helper.py")).read())):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add((n.module or "").split(".")[0])
    check("the helper imports only the standard library and gi", mods <= {"json", "os", "re", "subprocess", "sys",
                                                                         "threading", "time", "gi"}, str(mods))
    # ---- reading
    check("the client finds the helper", gpu.helper_ready())
    check("the boot value is read from the one setter", gpu.boot_value() == (240.0, "ours"), str(gpu.boot_value()))
    info = json.loads(gpu._conn().call_sync(gh.BUS_NAME, gh.OBJ, gh.IFACE, "GetInfo", None, None, 0, 5000, None).unpack()[0])
    check("GetInfo: limits and the unit, no polkit", info["limits"] == {"current": 240, "default": 285, "min": 100, "max": 285}
          and info["unit_value"] == 240 and info["unit_state"] == "ours" and bus.polkit_calls() == [], str(info))
    # ---- refusals before polkit
    before = unit()
    for w, what in ((50, "below the card's minimum"), (300, "above its maximum"), (0, "zero")):
        r, e = try_set(w)
        check("refused: %s (%d W)" % (what, w), r is None and "outside the card's range" in (e or ""), e)
    check("no password prompt for a refused value, nothing set", bus.polkit_calls() == [] and unit() == before
          and not [c for c in gpufix.calls(R) if " -pl " in c])
    code = ("import os, sys; sys.path.insert(0, %r); import gpu\n"
            "try:\n gpu.set_limit(200); print('DONE')\nexcept Exception as e: print(e)\n") % ROOT
    p = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, CLAUDE_TEST_MARK="1"), capture_output=True,
                       text=True, timeout=30)
    check("a caller with CLAUDE* is refused by the helper, polkit not asked", "automation session" in p.stdout
          and bus.polkit_calls() == [] and card() == 240, p.stdout + p.stderr[-300:])
    bus.polkit("no")
    r, e = try_set(200)
    check("polkit says no: said plainly, nothing changed", e and "not given permission" in e and card() == 240 and unit() == before, e)
    bus.polkit("dismissed")
    r, e = try_set(200)
    check("the password prompt closed: nothing changed", e and "prompt was closed" in e and card() == 240, e)
    check("polkit was asked with the prompt (interactive)", bus.polkit_calls() and bus.polkit_calls()[-1]["interactive"]
          and bus.polkit_calls()[-1]["action"] == gh.ACTION)
    bus.polkit("yes")
    # ---- the change
    n = len(gpufix.calls(R))
    r, e = try_set(250)
    check("250 W: set now through nvidia-smi -pl", e is None and card() == 250 and r["applied"] == 250 and r["previous"] == 240
          and "nvidia-smi -i 00000000:2B:00.0 -pl 250" in gpufix.calls(R)[n:], (r, e))
    u250 = unit()
    check("... the ONE number replaced and all 3 ConditionPathExists lines added under [Unit]", r["persisted"]
          and "nvidia-smi -pl 250" in u250 and gpu.boot_value() == (250.0, "ours")
          and all(c in u250 for c in gh.UNIT_CONDITIONS) and "ConditionPathExists=\n" not in u250, u250)
    keep = os.path.join(R, "var/lib/nfua-settings/gpu-power-limit.service.original")
    check("the original unit kept once, daemon-reload run", open(keep).read() == before and
          "systemctl daemon-reload" in gpufix.calls(R)[n:] and not [c for c in gpufix.calls(R) if "enable" in c])
    r, e = try_set(285)
    check("a second change keeps the FIRST original and only replaces the number", e is None
          and open(keep).read() == before and u250.replace("nvidia-smi -pl 250", "nvidia-smi -pl 285") == unit())
    log = open(os.path.join(R, "var/lib/nfua-settings/gpu-changes.log")).read()
    check("post-auth requests are in the helper's log; pre-auth refusals are not",
          "set 250 W" in log and "invalid:" not in log and "refused (automation session" not in log, log[-300:])
    # ---- AUD-52: partial ConditionPathExists or missing [Unit] gets all 3 conditions added
    partial = ("[Unit]\nDescription=Custom\nConditionPathExists=/dev/nvidiactl\n\n"
               "[Service]\nExecStart=/usr/bin/nvidia-smi -pl 240\n")
    with open(UNIT, "w") as f:
        f.write(partial)
    r, e = try_set(210)
    up = unit()
    check("partial conditions: missing ConditionPathExists lines added without duplicating existing one",
          e is None and r["persisted"] and all(up.count(c) == 1 for c in gh.UNIT_CONDITIONS)
          and "nvidia-smi -pl 210" in up, up)
    with open(UNIT, "w") as f:
        f.write("[Service]\nExecStart=/usr/bin/nvidia-smi -pl 240\n")
    r, e = try_set(215)
    up2 = unit()
    check("missing [Unit] section: [Unit] with all 3 ConditionPathExists lines prepended",
          e is None and r["persisted"] and "[Unit]\n" in up2
          and all(up2.count(c) == 1 for c in gh.UNIT_CONDITIONS) and "nvidia-smi -pl 215" in up2, up2)
    # ---- no boot setter yet / a setter of another form
    os.remove(UNIT)
    n = len(gpufix.calls(R))
    r, e = try_set(220)
    check("no setter yet: the unit is created with that one line, all 3 ConditionPathExists, and enabled", e is None and r["persisted"]
          and "ExecStart=/usr/bin/nvidia-smi -i 00000000:2B:00.0 -pl 220" in unit()
          and "ExecStartPre=/usr/bin/nvidia-smi -i 00000000:2B:00.0 -pm 1" in unit()
          and all(c in unit() for c in gh.UNIT_CONDITIONS) and "ConditionPathExists=\n" not in unit()
          and "systemctl enable gpu-power-limit.service" in gpufix.calls(R)[n:], (r, e))
    other = "[Service]\nExecStart=/usr/local/bin/my-gpu-tool --watts 200\n"
    with open(UNIT, "w") as f:
        f.write(other)
    r, e = try_set(230)
    check("a setter of another form is left alone: applied for this boot, said so", e is None and card() == 230
          and r["persisted"] is False and unit() == other and gpu.boot_value() == (None, "foreign"), (r, e))
    # ---- H-34: the card is named by its PCI bus id, the same card for reading, setting and the boot unit
    check("H-34: no nvidia-smi call of the helper names a bare index (-i 0)",
          not [c for c in gpufix.calls(R) if " -i 0 " in c + " "], str([c for c in gpufix.calls(R) if " -i 0" in c]))
    g = json.load(open(os.path.join(R, "gpu.json")))
    g["others"] = [{"bus": "00000000:0A:00.0", "name": "Second card", "current": 150.0, "default": 200.0,
                    "min": 120.0, "max": 220.0}]
    json.dump(g, open(os.path.join(R, "gpu.json"), "w"))

    def other():
        return json.load(open(os.path.join(R, "gpu.json")))["others"][0]["current"]

    def getinfo():
        return json.loads(gpu._conn().call_sync(gh.BUS_NAME, gh.OBJ, gh.IFACE, "GetInfo", None, None, 0, 5000,
                                                None).unpack()[0])
    info = getinfo()
    check("two cards, none drives the desktop: the lowest PCI bus id (0A before 2B), its own limits",
          info["card"]["bus"] == "00000000:0A:00.0" and info["card"]["cards"] == 2 and info["limits"]["max"] == 220, str(info))
    vga = os.path.join(R, "sys/bus/pci/devices/0000:2b:00.0/boot_vga")
    os.makedirs(os.path.dirname(vga))
    open(vga, "w").write("1\n")
    info = getinfo()
    check("two cards: the one that drives the desktop (boot_vga) wins", info["card"]["bus"] == "00000000:2B:00.0"
          and info["limits"]["max"] == 285, str(info))
    with open(UNIT, "w") as f:
        f.write(gpufix.UNIT_TEXT)                     # no -i: with two cards it would set BOTH at boot
    before = unit()
    n = len(gpufix.calls(R))
    r, e = try_set(260)
    check("two cards and a boot unit without -i: set now on the one card only, the unit left alone (it sets every card)",
          e is None and card() == 260 and other() == 150 and r["persisted"] is False and unit() == before
          and "nvidia-smi -i 00000000:2B:00.0 -pl 260" in gpufix.calls(R)[n:], (r, e, gpufix.calls(R)[n:]))
    check("... and the page says the boot unit is not ours then", getinfo()["unit_state"] == "foreign")
    with open(UNIT, "w") as f:
        f.write(gpufix.UNIT_TEXT.replace("nvidia-smi -pl 240", "nvidia-smi -i 00000000:0a:00.0 -pl 240"))
    r, e = try_set(255)
    check("a boot unit for the OTHER card is left alone", e is None and r["persisted"] is False and "-pl 240" in unit()
          and card() == 255 and other() == 150, (r, e))
    with open(UNIT, "w") as f:
        f.write(gpufix.UNIT_TEXT.replace("nvidia-smi -pl 240", "nvidia-smi -i 1 -pl 240"))
    r, e = try_set(250)
    check("a boot unit naming this card by its index: only the number replaced",
          e is None and r["persisted"] and "nvidia-smi -i 1 -pl 250" in unit(), (r, e, unit()))
    os.remove(UNIT)
    r, e = try_set(245)
    check("a new boot unit names the card by its bus id (two cards)", e is None and r["persisted"]
          and "ExecStart=/usr/bin/nvidia-smi -i 00000000:2B:00.0 -pl 245" in unit() and other() == 150, (r, e))
    os.environ["NFUA_SETTINGS_CALLS"] = os.path.join(T, "calls.log")
    os.environ["W"] = R                                # display.tool: the stand-in nvidia-smi in the fake root
    smi_dir = os.path.join(T, "smibin")
    os.makedirs(smi_dir)
    os.symlink(os.path.join(R, "standin", "nvidia-smi"), os.path.join(smi_dir, "nvidia-smi"))
    old_path = os.environ["PATH"]
    os.environ["PATH"] = smi_dir + ":" + old_path
    gr = os.path.join(T, "gpuroot")                    # the client's card list: both cards, 2B drives the desktop
    from nfua_common.testing import gpu as fakegpu
    fakegpu.card(gr, 0, "0x10de", "nvidia", "0000:0a:00.0", False)
    fakegpu.card(gr, 1, "0x10de", "nvidia", "0000:2b:00.0", True)
    os.makedirs(os.path.join(gr, "proc/driver/nvidia/gpus/0000:2b:00.0"))
    os.environ["NFUA_GPU_ROOT"] = gr
    try:
        lim = gpu.limits()
    except Exception as ex:                            # noqa: BLE001
        lim = repr(ex)
    check("Settings' page reads the same card the helper changes (bus id, not index 0)",
          isinstance(lim, dict) and lim["bus"] == "0000:2b:00.0" and lim["max"] == 285, str(lim))
    os.environ["PATH"] = old_path
    for k in ("NFUA_SETTINGS_CALLS", "W", "NFUA_GPU_ROOT"):
        os.environ.pop(k, None)
    g = json.load(open(os.path.join(R, "gpu.json")))
    g.pop("others", None)
    g["current"] = 230.0                               # as the checks below expect it
    json.dump(g, open(os.path.join(R, "gpu.json"), "w"))
    os.remove(vga)
    # ---- the client's own gate (no private bus = never the real system bus in a test)
    del os.environ["NFUA_SETTINGS_GPU_BUS"]
    os.environ["NFUA_SETTINGS_CALLS"] = os.path.join(T, "calls.log")
    r, e = try_set(240)
    check("without a private bus a test reaches no system bus (or the automation gate stops it first)", e and
      ("real system bus" in e or "automation session" in e) and not gpu.helper_ready() and card() == 230, e)
    del os.environ["NFUA_SETTINGS_CALLS"]
    os.environ["NFUA_SETTINGS_GPU_BUS"] = bus.address
finally:
    bus.stop()

# ---- idle exit
R2 = gpufix.world(os.path.join(T, "root2"))
b2 = gpufix.start(R2, idle=1)
try:
    b2.svc.wait(8)
except subprocess.TimeoutExpired:
    pass
check("the helper leaves when idle", b2.svc.poll() is not None)
b2.stop()

# ---- install.py --helper into a fake root (never sudo)
FR = os.path.join(T, "fakeroot")
HOME2 = os.path.join(T, "home")
os.makedirs(HOME2)
env = dict(os.environ, NFUA_SETTINGS_INSTALL_ROOT=FR, HOME=HOME2, XDG_DATA_HOME=HOME2 + "/.local/share",
           XDG_CONFIG_HOME=HOME2 + "/.config")
inst = [sys.executable, os.path.join(ROOT, "install.py")]
p = subprocess.run(inst + ["--helper"], env=env, capture_output=True, text=True, timeout=60)
files = {"/usr/local/libexec/nfua-settings/nfua-settings-gpu-helper": 0o755,
         "/usr/share/dbus-1/system-services/io.github.nfuaos.Gpu1.service": 0o644,
         "/etc/dbus-1/system.d/io.github.nfuaos.Gpu1.conf": 0o644,
         "/usr/share/polkit-1/actions/io.github.nfuaos.gpu.policy": 0o644}
check("--helper writes the helper copy, the D-Bus and polkit files (fake root)", p.returncode == 0 and all(
    os.path.isfile(FR + f) and (os.stat(FR + f).st_mode & 0o777) == m for f, m in files.items())
      and open(FR + "/usr/local/libexec/nfua-settings/nfua-settings-gpu-helper").read()
      == open(os.path.join(ROOT, "service", "gpu_helper.py")).read(), p.stdout + p.stderr)
p = subprocess.run(inst + ["--status"], env=env, capture_output=True, text=True, timeout=60)
check("--status: the helpers are current (GPU and formats, 4 files each)", p.stdout.count("current") == 8, p.stdout)
p = subprocess.run(inst + ["--undo"], env=env, capture_output=True, text=True, timeout=60)
check("--undo removes the helper files", p.returncode == 0 and not any(os.path.exists(FR + f) for f in files), p.stdout + p.stderr)
env.pop("NFUA_SETTINGS_INSTALL_ROOT")
p = subprocess.run(inst + ["--helper"], env=env, capture_output=True, text=True, timeout=60)
check("without a fake root, inside the harness: refused, no sudo", p.returncode == 2
      and ("test harness" in p.stderr or "automation session" in p.stderr) and "sudo" not in p.stdout, p.stdout + p.stderr)
as_root = [sys.executable, "-c", "import os, runpy, sys; os.geteuid = lambda: 0; sys.argv = [sys.argv[1], '--helper']; "
           "runpy.run_path(sys.argv[0], run_name='__main__')", os.path.join(ROOT, "install.py")]
p = subprocess.run(as_root, env=env, capture_output=True, text=True, timeout=60)
check("under sudo (euid 0, no fake root): refused before any change (this installer's own rule, or the library's root "
      "gate when an automation session is among the parents, exit 3)", p.returncode in (2, 3) and ("not under sudo" in p.stderr or
      "from a automation session" in p.stderr or "from an automation session" in p.stderr) and "would write" not in p.stdout
      and "sudo install" not in p.stdout, p.stdout + p.stderr)
p = subprocess.run(inst + ["--helper", "--dry-run"], env=env, capture_output=True, text=True, timeout=60)
check("--dry-run only says what it would do", p.returncode == 0 and "would write /etc/dbus-1/system.d/io.github.nfuaos.Gpu1.conf"
      in p.stdout and "would run: install -d" in p.stdout and not os.path.exists(HOME2 + "/.local/share/nfua/settings/install-root.json"),
      p.stdout + p.stderr)
import shutil  # noqa: E402
shutil.rmtree(T, ignore_errors=True)
print("gpu: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
