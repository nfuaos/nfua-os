"""The driver manager without a screen: reading the stand-in tools and the fake tree, the plans
(branch change with 32-bit libraries, open <-> proprietary, server libraries kept apart, the free
driver, roll back from rotated apt history), the recovery note, firmware and its risks, the gate,
the jobs (the hold, note before App Installer, App Installer's restore point, confirm, failures, firmware), the
command line. Only stand-ins run; HOME and the data folders are this test's own."""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
import wire  # noqa: E402,F401
from nfua_common.testing.check import Checks  # noqa: E402

BASE = tempfile.mkdtemp(prefix="drivers-", dir=os.environ.get("W") or None)
HOME = os.path.join(BASE, "home")
os.makedirs(HOME)
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)
os.environ.update({"HOME": HOME, "XDG_DATA_HOME": os.path.join(HOME, ".local/share"),
                   "XDG_CONFIG_HOME": os.path.join(HOME, ".config"), "XDG_CACHE_HOME": os.path.join(HOME, ".cache")})

import drvstandin as sx   # noqa: E402
R = sx.build(os.path.join(BASE, "root"))
os.environ.update(sx.env(R))

import drivers   # noqa: E402
import drvjob    # noqa: E402

t = Checks("drivers")
GPU = sx.GPU_ID

# ------------------------------------------------------------------ names
d = drivers.describe("nvidia-driver-590-server-open")
t.eq((d["branch"], d["server"], d["open"], d["tag"]), ("590", True, True, "590-server-open"), "describe: server open")
t.eq(drivers.describe("nvidia-driver-590")["label"], "NVIDIA driver 590 (proprietary kernel modules)", "label")
t.ok(drivers.describe("xserver-xorg-video-nouveau")["builtin"], "nouveau is part of the system")
t.eq(drivers.share_key("590-server-open"), "590-server", "library set of a server open driver")
t.eq(drivers.parse_list("a-b, (kernel modules provided by m-1)\nplain-pkg\n"), {"a-b": "m-1", "plain-pkg": None},
     "ubuntu-drivers list parsed")

# ------------------------------------------------------------------ the state
st = drivers.state()
t.eq(st["errors"], [], "no errors with the stand-ins")
t.eq(len(st["devices"]), 2, "two devices with driver lists")
g = st["display"]
t.ok(g is not None and g["id"] == GPU, "the display adapter is the fixture's GPU slot", g and g["id"])
t.eq(g["in_use"], "nvidia-driver-590-open", "driver in use = the installed one matching the loaded open module")
t.eq((g["loaded"]["version"], g["loaded"]["open"]), ("590.10.01", True), "loaded module version and open flavour")
t.eq(g["previous"] and g["previous"]["package"], "nvidia-driver-570-open", "used before: 570 (rotated + current history)")
t.ok(g["previous"]["offered"], "570 is still offered")
rec = [c["package"] for c in g["choices"] if c["recommended"]]
t.eq(rec, ["nvidia-driver-590-open"], "recommended flag")
nv = next(c for c in g["choices"] if c["family"] == "nouveau")
t.ok(nv["installed"] and nv["builtin"] and nv["free"], "nouveau: installed, built in, free")
t.eq(next(c for c in g["choices"] if c["package"] == "nvidia-driver-600-open")["modules"],
     "linux-modules-nvidia-600-open-generic", "kernel modules package from ubuntu-drivers list")
wifi = next(x for x in st["devices"] if not x["display"])
t.eq((wifi["model"], wifi["in_use"]), ("EW-200 Wireless Adapter", None), "other device: no extra driver yet")
t.ok(st["vrr"]["off"] and st["vrr"]["file"] == "20-test-vrr.conf", "variable refresh kept off by the X file")
t.ok(not st["dkms"]["present"] and "prebuilt" in st["dkms"]["note"], "no dkms: prebuilt modules", st["dkms"])
t.ok(all(c["tool"] != "apt" for c in sx.calls(R)), "nothing but the stand-ins ran")

# the nouveau case: no NVIDIA module loaded, nouveau's module folder present
R2 = sx.build(os.path.join(BASE, "root-nouveau"), loaded=False)
os.makedirs(os.path.join(R2, "sys/module/nouveau"))
os.environ.update(sx.env(R2))
st2 = drivers.state()
t.eq(st2["display"]["in_use"], "xserver-xorg-video-nouveau", "nouveau in use when only nouveau is loaded")
t.eq(st2["display"]["previous"], None, "no previous for the free driver")
os.environ.update(sx.env(R))

# ------------------------------------------------------------------ plans
p = drivers.plan_switch(st, GPU, "nvidia-driver-600-open", now="2026-11-20 10:00")
t.eq(p["refused"], None, "600-open may be planned")
t.eq(p["install"][:2], ["nvidia-driver-600-open", "linux-modules-nvidia-600-open-generic"], "driver + its modules")
t.eq(sorted(x for x in p["install"] if x.endswith(":i386")), ["libnvidia-compute-600:i386", "libnvidia-gl-600:i386"],
     "32-bit libraries come along (once each)")
t.ok("nvidia-driver-590-open" in p["remove"] and "libnvidia-gl-590:i386" in p["remove"]
     and "linux-modules-nvidia-590-open-7.0.0-1-generic" in p["remove"] and "nvidia-firmware-590-590.10.01" in p["remove"],
     "the old branch goes, 32-bit and kernel-specific packages too", p["remove"])
t.ok("libnvidia-gl-590-server" not in p["remove"], "a server library is not part of 590")
t.ok("nvidia-settings" not in p["remove"] and "nvidia-prime" not in p["remove"], "shared tools stay")
t.ok(p["display"] and p["restart"] and any("screen runs on this driver" in r for r in p["red"]), "red: the screen")
note = p["recovery"]
t.ok("Ctrl+Alt+F3" in note and "recovery mode" in note, "note: console and recovery mode")
t.ok("sudo apt-get install nvidia-driver-590-open linux-modules-nvidia-590-open-generic" in note,
     "note: the old driver and its modules back", note)
t.ok("libnvidia-gl-590:i386" in note and "nvidia-driver-600-open-" in note and "libnvidia-gl-600:i386-" in note,
     "note: 32-bit libraries back, the new ones out")
t.ok("2026-11-20 10:00" in note and "nfua-restore" not in note, "note: date, no restore point named")
t.ok("nfua-restore-helper --restore rp-9" in drivers.recovery_note(p, restore_id="rp-9"), "note with a restore point")

p = drivers.plan_switch(st, GPU, "nvidia-driver-590")
t.eq(p["install"], ["nvidia-driver-590", "linux-modules-nvidia-590-generic", "nvidia-vaapi-driver"],
     "open -> proprietary, same branch (+ the video decode bridge, not installed yet)")
t.eq(sorted(p["remove"]), ["linux-modules-nvidia-590-open-7.0.0-1-generic", "linux-modules-nvidia-590-open-generic",
                           "nvidia-driver-590-open", "nvidia-kernel-source-590-open"],
     "only the open flavour's packages go; libraries stay")
t.ok(any("Proprietary kernel modules" in r for r in p["red"]), "red: proprietary modules")
p = drivers.plan_switch(st, GPU, "nvidia-driver-590-server-open")
t.ok("libnvidia-gl-590-server:i386" in p["install"] and "libnvidia-gl-590" in p["remove"], "server: other library set")
p = drivers.plan_switch(st, GPU, "nvidia-driver-570-open")
t.ok(any("older driver" in r for r in p["red"]), "red: an older driver")
p = drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")
t.eq(p["install"], [], "nouveau: nothing to install (already there)")
t.ok("nvidia-driver-590-open" in p["remove"] and any("free driver" in r for r in p["red"]), "nouveau: NVIDIA out, red")
t.ok(drivers.plan_switch(st, GPU, "nvidia-driver-590-open")["refused"], "the driver in use: refused")
t.ok(drivers.plan_switch(st, GPU, "nvidia-driver-999")["refused"], "a driver not offered: refused")
t.ok(drivers.plan_switch(st, "/devices/none", "x")["refused"], "unknown device: refused")
p = drivers.plan_switch(st, wifi["id"], "example-wl-dkms")
t.eq((p["install"], p["remove"], p["display"]), (["example-wl-dkms"], [], False), "other device: one package, no red screen line")
# M-16: an NVIDIA desktop driver brings the video decode bridge (VA-API) along; not for servers, not twice,
# not when apt has no candidate for it, never for the free driver or other devices
t.eq(st["vaapi"], {"package": "nvidia-vaapi-driver", "installed": False, "available": True,
                   "candidate": "0.0.14-1"}, "state: the bridge is not installed, apt has it (stand-in apt-cache)")
t.ok("nvidia-vaapi-driver" in drivers.plan_switch(st, GPU, "nvidia-driver-600-open")["install"],
     "600-open: the bridge is installed with it")
t.ok("nvidia-vaapi-driver-" in drivers.plan_switch(st, GPU, "nvidia-driver-600-open")["recovery"],
     "the recovery note takes it out again with the new driver")
t.ok("nvidia-vaapi-driver" not in drivers.plan_switch(st, GPU, "nvidia-driver-590-server-open")["install"],
     "a server driver: no video decode bridge")
t.ok("nvidia-vaapi-driver" not in drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")["install"] and
     "nvidia-vaapi-driver" not in drivers.plan_switch(st, wifi["id"], "example-wl-dkms")["install"],
     "the free driver / another device: no bridge")
st_have = dict(st, vaapi=dict(st["vaapi"], installed=True))
t.ok("nvidia-vaapi-driver" not in drivers.plan_switch(st_have, GPU, "nvidia-driver-600-open")["install"],
     "already installed: not asked again")
sx.configure(R, vaapi_candidate=None)
st_none = drivers.state()
t.ok(not st_none["vaapi"]["available"] and "nvidia-vaapi-driver" not in
     drivers.plan_switch(st_none, GPU, "nvidia-driver-600-open")["install"],
     "apt has no candidate: left out (the driver change does not fail on it)")
sx.configure(R, vaapi_candidate="0.0.14-1")
R3 = sx.build(os.path.join(BASE, "root-noaptcache"), tools=tuple(x for x in sx.TOOLS if x != "apt-cache"))
os.environ.update(sx.env(R3))
st3 = drivers.state()
t.ok(not st3["vaapi"]["available"] and "nvidia-vaapi-driver" not in
     drivers.plan_switch(st3, GPU, "nvidia-driver-600-open")["install"], "no apt-cache: left out")
os.environ.update(sx.env(R))
t.eq(drivers.plan_switch(st, GPU, "nvidia-driver-600-open")["remove"].count("nvidia-vaapi-driver"), 0,
     "a branch change never removes the bridge")
# user decision 2026-11-27: back to the free driver = the video decode bridge goes too (it only works on
# NVIDIA's driver); the recovery note puts it back with the old driver; not there = nothing extra removed
p = drivers.plan_switch(st_have, GPU, "xserver-xorg-video-nouveau")
t.ok("nvidia-vaapi-driver" in p["remove"] and "nvidia-driver-590-open" in p["remove"],
     "nouveau: the installed bridge is removed with the NVIDIA driver", p["remove"])
t.ok("nvidia-vaapi-driver" in p["recovery"].split("sudo apt-get install", 1)[1].splitlines()[0].split()
     and "nvidia-vaapi-driver-" not in p["recovery"], "nouveau: the note installs the bridge again", p["recovery"])
st_inst = dict(st, installed=st["installed"] + [{"package": "nvidia-vaapi-driver", "arch": "amd64", "version": "0.0.14-1"}])
t.eq(drivers.plan_switch(st_inst, GPU, "xserver-xorg-video-nouveau")["remove"].count("nvidia-vaapi-driver"), 1,
     "nouveau: the bridge from the package list is removed once")
t.ok("nvidia-vaapi-driver" not in drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")["remove"],
     "nouveau: no bridge installed = nothing extra removed")
t.ok("nvidia-vaapi-driver" not in drivers.plan_switch(st_inst, GPU, "nvidia-driver-600-open")["remove"] and
     "nvidia-vaapi-driver" not in drivers.plan_switch(st_inst, GPU, "nvidia-driver-590-server-open")["remove"],
     "NVIDIA -> NVIDIA (desktop or server): the bridge stays")
rb = drivers.plan_rollback(st, GPU)
t.eq((rb["refused"], rb["to"], rb["rollback"]["date"]), (None, "nvidia-driver-570-open", "2026-11-02 11:00:00"),
     "roll back = 570, the driver used before")
t.ok(drivers.plan_rollback(st2, st2["display"]["id"])["refused"], "roll back without history: refused")
st3 = json.loads(json.dumps(st))
st3["display"]["previous"]["offered"] = False
st3["devices"][0] = st3["display"]
t.ok("no longer offers" in drivers.plan_rollback(st3, GPU)["refused"], "roll back to a driver no longer offered: refused")

# ------------------------------------------------------------------ apt history parsing
ev = drivers.apt_history()
t.eq([e["date"] for e in ev], ["2026-10-01 10:00:00", "2026-11-02 11:00:00"], "history: rotated first, driver events only")
t.eq(drivers.previous_driver("nvidia-driver-570-open", ev), None, "the first driver has no previous")

# ------------------------------------------------------------------ firmware
fw = drivers.firmware()
t.eq(fw["error"], None, "fwupd stand-in read")
t.eq([x["name"] for x in fw["devices"]], ["Boot Signature List", "Test SSD 1TB", "Test CPU"],
     "updates first, nameless entries left out")
bk = fw["devices"][0]
t.eq((bk["risk"], bk["updates"][0]["version"]), ("boot-keys", "20260101"), "boot signature list: risk + update")


class FakeDev:
    def __init__(self, name, serial=""):
        self.name, self.props = name, ({"ID_SERIAL_SHORT": serial} if serial else {})


t.eq(drivers.firmware_for(fw, FakeDev("Some disk", "TD123"))["id"], sx.DISK_FW_ID, "firmware found by serial number")
t.eq(drivers.firmware_for(fw, FakeDev("Test CPU @ 4 GHz"))["name"], "Test CPU", "firmware found by name")
t.eq(drivers.firmware_for(fw, FakeDev("Boot Signature List")), None, "boot lists never match a device by name")
pf = drivers.plan_firmware(fw, sx.BOOTKEY_ID)
t.ok(pf["refused"] is None and any("trusts at start-up" in r for r in pf["red"]), "boot list update: red warning")
pf = drivers.plan_firmware(fw, sx.DISK_FW_ID)
t.ok(any("Do not switch the PC off" in r for r in pf["red"]) and pf["restart"], "disk update: power + restart lines")
t.ok(drivers.plan_firmware(fw, "c9u0000000000000000000000000000000000cc")["refused"], "no update waiting: refused")

# ------------------------------------------------------------------ the gate
for k, v in (("CLAUDECODE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
    os.environ[k] = v
    t.eq(drvjob.gate(), drvjob.AGENT_GATE, "agent session (%s) is refused (even with stand-ins)" % k)
    os.environ.pop(k)
os.environ["NFUA_HARNESS"] = os.environ.get("NFUA_HARNESS") or "noscreen"
os.environ.pop("NFUA_DEVMGR_DRIVERS_STAND_IN")
t.eq(drvjob.gate(), drvjob.HARNESS_GATE, "inside the harness without stand-ins: refused")
os.environ["NFUA_DEVMGR_DRIVERS_STAND_IN"] = "1"
t.eq(drvjob.gate(), None, "stand-ins in the harness: allowed")
os.environ["NFUA_DEVMGR_READONLY"] = "1"
t.ok(drvjob.gate(), "read-only mode refused")
os.environ.pop("NFUA_DEVMGR_READONLY")

# ------------------------------------------------------------------ the jobs
NOTE = os.path.join(drvjob.data_dir(), "driver-recovery.txt")
os.environ["NFUA_STANDIN_NOTE"] = NOTE
t.ok(drvjob.data_dir().startswith(HOME), "the note goes to this test's own data folder", drvjob.data_dir())


def run_job(start):
    evs = []
    j = drvjob.Job(evs.append)
    start(j)
    j.thread.join(30)
    return j, evs


inst = drvjob.installer()
t.ok(inst["jobs"] and inst["path"].startswith(R), "App Installer stand-in takes jobs", inst)
t.eq(drvjob.restore()["enabled"], False, "restore points off in the stand-in")
plan = drivers.plan_switch(st, GPU, "nvidia-driver-600-open")

# the hold: no restore points -> no package change at all
t.ok("wait for restore points" in drvjob.hold_reason(inst, drvjob.restore()), "hold: restore points missing")
t.eq(drvjob.hold_reason(None, None), "Checking App Installer and restore points...", "hold: still checking")
t.eq(drvjob.hold_reason({"jobs": False, "why": "x"}, {"enabled": True}), "x", "hold: App Installer first")
t.eq(drvjob.hold_reason({"jobs": True}, {"enabled": True}), None, "no hold when both work")
sx.clear_calls(R)
j, evs = run_job(lambda j: j.start_switch(plan))
t.ok(evs[-1]["kind"] == "refused" and "wait for restore points" in evs[-1]["message"], "switch held: refused", evs[-1])
t.ok(not [x for x in sx.calls(R, "nfua-install") if x["argv"][:1] == ["--packages"]] and not os.path.exists(NOTE),
     "...no App Installer job, no note written")

# restore points on: App Installer makes the point, then the packages
sx.configure(R, restore=True)
sx.clear_calls(R)
j, evs = run_job(lambda j: j.start_switch(plan))
fin = evs[-1]
t.eq((fin["phase"], fin["kind"], fin["ok"]), ("finished", "done", True), "switch: done", fin)
pk = [x for x in sx.calls(R, "nfua-install") if x["argv"][:1] == ["--packages"]]
t.eq(len(pk), 1, "one App Installer job")
a = pk[0]["argv"]
t.eq(a[a.index("--install") + 1].split(","), plan["install"], "job: install list")
t.eq(a[a.index("--remove") + 1].split(","), plan["remove"], "job: remove list")
t.eq(a[a.index("--accept-remove") + 1].split(","), plan["remove"], "job: the confirmed removals are accepted")
t.ok("--json-progress" in a and a[a.index("--from") + 1] == "nfua-devmgr" and "--plan" not in a, "job: progress, from, no --plan")
t.eq(a[a.index("--restore-type") + 1], "driver", "job: restore type driver")
t.ok(a[a.index("--reason") + 1].startswith("Driver: NVIDIA driver 590"), "job: reason 'Driver: ...' names the point")
t.ok("--skip-restore" not in a, "job: no --skip-restore")
t.ok(not [x for x in sx.calls(R, "nfua-restore") if "--create" in x["argv"]],
     "Device Manager never calls nfua-restore --create (one password prompt)")
t.ok(pk[0]["note_exists"], "the recovery note existed BEFORE App Installer ran")
rid = fin.get("restore_id") or ""
t.ok(rid.startswith("20") and "nfua-restore-helper --restore %s" % rid in open(NOTE).read(),
     "the note names the point the apt hook made (read from --status last_point)", rid)
t.ok(len([f for f in os.listdir(drvjob.data_dir()) if f.startswith("driver-recovery-")]) >= 1, "a dated copy is kept")
t.ok(any(e.get("percent") == 60 for e in evs), "progress percent passed through")
log = open(os.path.join(drvjob.data_dir(), "changes.log")).read()
t.ok("driver TV100 [Test Graphics 9000]: nvidia-driver-590-open -> nvidia-driver-600-open\tdone" in log, "changes.log line")
sx.configure(R, restore_fail=True)
j, evs = run_job(lambda j: j.start_switch(plan))
t.ok(evs[-1]["kind"] == "done" and evs[-1].get("restore_id") is None and
     any("No restore point from this change" in (e.get("message") or "") for e in evs),
     "the hook made no point: done, and said so", evs[-1])
t.ok("nfua-restore-helper" not in open(NOTE).read(), "...the note has no point to name")
sx.configure(R, restore_fail=False, installer_restore_line=True)
j, evs = run_job(lambda j: j.start_switch(plan))
t.eq(evs[-1].get("restore_id"), "20261120-090000", "an id in App Installer's own restore line wins")
sx.configure(R, installer_restore_line=False)

# App Installer wants more removals confirmed, then the second run
sx.configure(R, installer="confirm")
j, evs = run_job(lambda j: j.start_switch(plan))
t.eq((evs[-1]["kind"], evs[-1].get("unaccepted")), ("confirm", ["extra-pkg"]), "exit 3: the extra removal is named")
j, evs = run_job(lambda j: j.start_switch(plan, accept_remove=list(plan["remove"]) + ["extra-pkg"]))
t.eq(evs[-1]["kind"], "done", "accepted: done")
sx.configure(R, installer="fail")
j, evs = run_job(lambda j: j.start_switch(plan))
t.ok(evs[-1]["kind"] == "failed" and "apt failed" in evs[-1]["message"], "App Installer failure passed on", evs[-1])
sx.configure(R, installer="done", jobs=False)
j, evs = run_job(lambda j: j.start_switch(plan))
t.eq((evs[-1]["kind"], evs[-1]["message"]), ("refused", drvjob.OLD_INSTALLER), "an App Installer without --packages")
sx.configure(R, jobs=True)
j, evs = run_job(lambda j: j.start_switch(drivers.plan_switch(st, GPU, "nvidia-driver-590-open")))
t.eq(evs[-1]["kind"], "refused", "a refused plan never runs")
os.environ["CLAUDE_X"] = "1"
sx.clear_calls(R)
j, evs = run_job(lambda j: j.start_switch(plan))
t.ok(evs[-1]["kind"] == "refused" and not sx.calls(R), "Claude session: refused before any tool runs")
os.environ.pop("CLAUDE_X")

# firmware
sx.clear_calls(R)
fp = drivers.plan_firmware(fw, sx.DISK_FW_ID)
j, evs = run_job(lambda j: j.start_firmware(fp))
t.eq(evs[-1]["kind"], "done", "firmware: done")
t.eq(sx.calls(R, "fwupdmgr")[-1]["argv"], ["update", sx.DISK_FW_ID, "--assume-yes", "--no-reboot-check"],
     "fwupdmgr update DEVICE-ID")
t.ok("restart" in evs[-1]["message"], "firmware: finishes at the restart")
sx.configure(R, fw_exit=1)
j, evs = run_job(lambda j: j.start_firmware(fp))
t.eq(evs[-1]["kind"], "failed", "firmware failure reported")
sx.configure(R, fw_exit=0)

# App Installer / nfua-restore not installed
R4 = sx.build(os.path.join(BASE, "root-bare"), tools=("ubuntu-drivers", "dpkg-query"))
os.environ.update(sx.env(R4))
t.eq(drvjob.installer()["why"], drvjob.NO_INSTALLER, "no App Installer: said so")
t.ok("not installed" in drvjob.restore()["why"], "no nfua-restore: said so")
t.ok("not installed" in drivers.firmware()["error"], "no fwupd: said so")
os.environ.update(sx.env(R))

# ------------------------------------------------------------------ the command line
env = dict(os.environ)
env.pop("NFUA_STANDIN_NOTE", None)


def cli(*args, extra=None):
    e = dict(env, **(extra or {}))
    p = subprocess.run([sys.executable, os.path.join(HERE, "run.py")] + list(args), capture_output=True,
                       text=True, env=e, timeout=60)
    return p.returncode, p.stdout, p.stderr


rc, out, err = cli("--drivers", "--json")
j = json.loads(out)
t.ok(rc == 0 and j["display"]["in_use"] == "nvidia-driver-590-open", "--drivers --json", err)
rc, out, _e = cli("--drivers")
t.ok("Driver in use: NVIDIA driver 590 (open kernel modules)" in out and "Used before: NVIDIA driver 570" in out,
     "--drivers text")
rc, out, _e = cli("--drivers", "--plan", "rollback", "--json", extra={"CLAUDECODE": "1"})
j = json.loads(out)
t.ok(rc == 0 and j["to"] == "nvidia-driver-570-open" and j["gate"] == drvjob.AGENT_GATE,
     "--plan rollback works from a Claude session (dry run, gate named)")
rc, out, _e = cli("--drivers", "--plan", "nvidia-driver-590-open")
t.ok(rc == 1 and "Refused" in out, "--plan of the driver in use: exit 1", (rc, out[-300:], _e[-300:]))
rc, out, _e = cli("--drivers", "--plan", "example-wl-dkms", "--device", "/sys/devices/pci0000:00/0000:00:07.0")
t.ok(rc == 0 and "Install: example-wl-dkms" in out, "--plan --device with a /sys path")
rc, out, _e = cli("--drivers", "--firmware")
t.ok(rc == 0 and "Boot Signature List (Example CA): 20240101  -> update 20260101  [boot signature list]" in out,
     "--drivers --firmware")
rc, out, _e = cli("--drivers", "--plan-firmware", sx.BOOTKEY_ID, "--json")
t.ok(rc == 0 and json.loads(out)["risk"] == "boot-keys", "--plan-firmware")
rc, out, _e = cli("--drivers", "--check", "--json")
j = json.loads(out)
t.ok(rc == 0 and j["installer"]["jobs"] and j["gate"] is None, "--drivers --check")
rc, _o, err = cli("--drivers", "--bogus")
t.eq(rc, 2, "unknown --drivers form: usage")
rc, _o, err = cli("--view", "nowhere")
t.eq(rc, 2, "--view with an unknown view: usage")
t.ok(not os.path.exists(os.path.join(HOME, ".local/share/nfua/devmgr/install-state.json")), "nothing installed")

# ------------------------------------------------------------------ AUD-20 & AUD-52 (plan + devservice + job)
sys.path.insert(0, os.path.join(HERE, "service"))
import busfix        # noqa: E402
import devservice as ds   # noqa: E402
import fakekernel    # noqa: E402
import fixture       # noqa: E402


def _make_hybrid_sysfs(root):
    igpu = os.path.join(root, "sys/devices/pci0000:00/0000:00:09.0")
    drv = os.path.join(root, "sys/bus/pci/drivers/i915")
    drm = os.path.join(root, "sys/class/drm")
    os.makedirs(igpu, exist_ok=True)
    os.makedirs(drv, exist_ok=True)
    os.makedirs(os.path.join(drm, "card1"), exist_ok=True)
    os.makedirs(os.path.join(drm, "card1-eDP-1"), exist_ok=True)
    with open(os.path.join(igpu, "boot_vga"), "w") as f:
        f.write("1\n")
    with open(os.path.join(drm, "card1-eDP-1/status"), "w") as f:
        f.write("connected\n")
    if not os.path.lexists(os.path.join(igpu, "driver")):
        os.symlink(drv, os.path.join(igpu, "driver"))
    if not os.path.lexists(os.path.join(drm, "card1/device")):
        os.symlink(igpu, os.path.join(drm, "card1/device"))


RH = sx.build(os.path.join(BASE, "root-hybrid"), loaded=False, restore=True)
os.makedirs(os.path.join(RH, "sys/module/nouveau"), exist_ok=True)
_make_hybrid_sysfs(RH)
MARKED_XCONF = (
    "# nfua-hwsetup, hybrid GPU sleep. Installed because the integrated GPU drives the panel.\n"
    "Section \"ServerFlags\"\n    Option \"AutoAddGPU\" \"off\"\nEndSection\n"
)
sx.w(RH, drivers.HYBRID_XCONF, MARKED_XCONF)
os.environ.update(sx.env(RH))
sth = drivers.state()
p_hyb = drivers.plan_switch(sth, GPU, "nvidia-driver-590-open")
t.ok(p_hyb["hybrid_dgpu"] and p_hyb["hybrid_xconf"] == "backup",
     "AUD-20 plan: hybrid dGPU (i915 panel) switching to nvidia plans backing up marked 31-nfua-hybrid-gpu-sleep.conf",
     p_hyb)
t.ok(any("31-nfua-hybrid-gpu-sleep.conf" in x for x in p_hyb["system_actions"]), "AUD-20 system_actions note")

# non-display dGPU (display=False) also plans backup
sth_nondisp = json.loads(json.dumps(sth))
sth_nondisp["display"]["display"] = False
sth_nondisp["devices"][0]["display"] = False
t.eq(drivers.plan_switch(sth_nondisp, GPU, "nvidia-driver-590-open")["hybrid_xconf"], "backup",
     "AUD-20 plan: non-display dGPU switching to nvidia plans backup")

# unmarked user-authored 31-nfua-hybrid-gpu-sleep.conf is left untouched
sx.w(RH, drivers.HYBRID_XCONF, "# my own Xorg tweak\nSection \"ServerFlags\"\nEndSection\n")
t.eq(drivers.plan_switch(sth, GPU, "nvidia-driver-590-open")["hybrid_xconf"], None,
     "AUD-20 plan: unmarked user-authored 31-nfua-hybrid-gpu-sleep.conf untouched")

# single-GPU desktop (no iGPU, display=True) with marked file: untouched
sx.w(R, drivers.HYBRID_XCONF, MARKED_XCONF)
os.environ.update(sx.env(R))
t.eq(drivers.plan_switch(st, GPU, "nvidia-driver-590-open")["hybrid_xconf"], None,
     "AUD-20 plan: single display GPU desktop does not touch hybrid sleep conf")
os.unlink(os.path.join(R, drivers.HYBRID_XCONF.lstrip("/")))

# AUD-52 plan: nvidia -> nouveau with gpu-power-limit.service, and restore on switch/rollback back to nvidia
UNIT_TXT = "[Unit]\nDescription=GPU power limit\n[Service]\nExecStart=/usr/bin/nvidia-smi -pl 240\n[Install]\nWantedBy=multi-user.target\n"
sx.w(R, ds.POWER_LIMIT_PATH, UNIT_TXT)
p_nou = drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")
t.eq(p_nou["gpu_power_limit"], "disable_backup",
     "AUD-52 plan: nvidia -> nouveau plans disabling & backing up gpu-power-limit.service")
os.unlink(os.path.join(R, ds.POWER_LIMIT_PATH.lstrip("/")))
t.eq(drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")["gpu_power_limit"], None,
     "AUD-52 plan: no gpu-power-limit.service -> None")

# rollback / switch back to nvidia restores backups when present and targets absent
sx.w(RH, drivers.HYBRID_XCONF_BACKUP, MARKED_XCONF)
sx.w(RH, drivers.POWER_LIMIT_BACKUP, UNIT_TXT)
os.unlink(os.path.join(RH, drivers.HYBRID_XCONF.lstrip("/")))
os.environ.update(sx.env(RH))
p_back_nv = drivers.plan_switch(sth, GPU, "nvidia-driver-590-open")
t.eq((p_back_nv["hybrid_xconf"], p_back_nv["gpu_power_limit"]), (None, "restore"),
     "AUD-52 plan: switch to nvidia restores backed up gpu-power-limit.service")
sth_rb = json.loads(json.dumps(sth))
sth_rb["display"]["previous"] = {"package": "nvidia-driver-590-open", "date": "2026-11-28",
                                 "label": "NVIDIA driver 590 (open kernel modules)", "offered": True}
sth_rb["devices"][0] = sth_rb["display"]
t.eq(drivers.plan_rollback(sth_rb, GPU)["gpu_power_limit"], "restore",
     "AUD-52 plan_rollback: restores gpu-power-limit.service")
# when target already exists, restore is skipped (never overwrites)
sx.w(RH, drivers.HYBRID_XCONF, "# user file\n")
t.eq(drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")["hybrid_xconf"], None,
     "AUD-20 plan: restore skipped when 31-nfua-hybrid-gpu-sleep.conf already exists")
os.unlink(os.path.join(RH, drivers.HYBRID_XCONF.lstrip("/")))
os.environ.update(sx.env(R))
t.eq(drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")["hybrid_xconf"], None,
     "AUD-20 plan: restore check reads current root only")
sx.w(R, drivers.HYBRID_XCONF_BACKUP, MARKED_XCONF)
t.eq(drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")["hybrid_xconf"], "restore",
     "AUD-20 plan: nvidia -> nouveau plans restoring backed up 31-nfua-hybrid-gpu-sleep.conf")
os.unlink(os.path.join(R, drivers.HYBRID_XCONF_BACKUP.lstrip("/")))


# Fake-root unit tests of devservice.Devices.apply_driver_switch
class SpySystemd:
    def __init__(self, paths):
        self.p = paths
        self.calls = []
        self.real_fake = ds.FakeSystemdUnits(paths)
        self.fail_enable = False
        self.fail_reload = False
        self.runtime_enabled = False
        self.backup_ready_at_disable = None

    def unit_file_state(self, unit):
        if self.runtime_enabled:
            return "enabled-runtime"
        return self.real_fake.unit_file_state(unit)

    def disable(self, unit):
        self.backup_ready_at_disable = (
            os.path.isfile(self.p.at(ds.POWER_LIMIT_BACKUP))
            and os.path.isfile(self.p.at(ds.POWER_LIMIT_STATE))
            and os.path.isfile(self.p.at(ds.POWER_LIMIT_PATH))
        )
        self.calls.append(("disable", unit))
        self.real_fake.disable(unit)

    def enable(self, unit, wants=()):
        self.calls.append(("enable", unit, tuple(wants)))
        if self.fail_enable:
            raise ds.Failed("enable failed (test)")
        self.real_fake.enable(unit, wants)

    def reload(self):
        self.calls.append(("reload",))
        if self.fail_reload:
            raise ds.Failed("reload failed (test)")


RF = os.path.join(BASE, "root-devsvc-drv")
os.makedirs(RF, exist_ok=True)
spy = SpySystemd(ds.Paths(RF))
dv = ds.Devices(ds.Paths(RF), kernel=fakekernel.FakeKernel(RF), unmounter=fakekernel.FakeUnmounter(RF), systemd=spy)

# 1. AUD-20 unmarked file untouched
sx.w(RF, ds.HYBRID_XCONF, "# user custom\n")
res = dv.apply_driver_switch("nvidia", hybrid=True)
t.eq(res, "", "AUD-20 devservice: unmarked 31-nfua-hybrid-gpu-sleep.conf -> no-op")
t.ok(os.path.isfile(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/")))
     and not os.path.exists(os.path.join(RF, ds.HYBRID_XCONF_BACKUP.lstrip("/"))),
     "AUD-20 devservice: unmarked file left intact and not backed up")

# 2. AUD-20 marked file + non-hybrid vs hybrid + 0700/0600 modes
sx.w(RF, ds.HYBRID_XCONF, MARKED_XCONF)
t.eq(dv.apply_driver_switch("nvidia", hybrid=False), "",
     "AUD-20 devservice: non-hybrid desktop leaves marked file untouched")
t.ok(os.path.isfile(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/"))), "non-hybrid kept original")
res = dv.apply_driver_switch("nvidia", hybrid=True)
t.ok("backed up 31-nfua-hybrid-gpu-sleep.conf" in res, "AUD-20 devservice: hybrid -> backed up")
bak_dir = os.path.join(RF, ds.BACKUP_DIR.lstrip("/"))
xconf_bak = os.path.join(RF, ds.HYBRID_XCONF_BACKUP.lstrip("/"))
t.eq((os.stat(bak_dir).st_mode & 0o777, os.stat(xconf_bak).st_mode & 0o777), (0o700, 0o600),
     "backup dir is 0700 and backup conf is 0600")
t.ok(not os.path.exists(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/")))
     and open(xconf_bak).read() == MARKED_XCONF,
     "AUD-20 devservice: original removed and backup holds exact content")
# restore when target exists -> does not overwrite
sx.w(RF, ds.HYBRID_XCONF, "# user wrote new\n")
dv.apply_driver_switch("nouveau")
t.eq(open(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/"))).read(), "# user wrote new\n",
     "AUD-20 devservice: restore does not overwrite existing file")
os.unlink(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/")))
res = dv.apply_driver_switch("nouveau")
t.ok("restored 31-nfua-hybrid-gpu-sleep.conf" in res, "AUD-20 devservice: restored on nouveau")
t.eq(os.stat(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/"))).st_mode & 0o777, 0o644,
     "restored xorg conf has mode 0644")
t.ok(open(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/"))).read() == MARKED_XCONF
     and not os.path.exists(xconf_bak),
     "AUD-20 devservice: conf back in place, backup consumed")

# 3. AUD-52 enabled unit -> copy backup before disable -> remove -> restore + re-enable
sx.w(RF, ds.POWER_LIMIT_PATH, UNIT_TXT)
wants_p = os.path.join(RF, ds.POWER_LIMIT_WANTS.lstrip("/"))
os.makedirs(os.path.dirname(wants_p), exist_ok=True)
os.symlink(ds.POWER_LIMIT_PATH, wants_p)
spy.calls.clear()
res = dv.apply_driver_switch("nouveau")
t.ok("disabled and backed up gpu-power-limit.service" in res, "AUD-52 devservice: disabled and backed up")
t.ok(spy.backup_ready_at_disable, "AUD-52 ordering: backup + state written BEFORE systemd.disable() ran")
t.ok(("disable", ds.POWER_LIMIT_UNIT) in spy.calls and ("reload",) in spy.calls,
     "AUD-52 devservice: systemd disable + reload called", spy.calls)
t.ok(not os.path.exists(os.path.join(RF, ds.POWER_LIMIT_PATH.lstrip("/")))
     and not os.path.lexists(wants_p),
     "AUD-52 devservice: unit file and multi-user.target.wants symlink removed")
pl_bak_p = os.path.join(RF, ds.POWER_LIMIT_BACKUP.lstrip("/"))
pl_state_p = os.path.join(RF, ds.POWER_LIMIT_STATE.lstrip("/"))
t.eq((os.stat(pl_bak_p).st_mode & 0o777, os.stat(pl_state_p).st_mode & 0o777), (0o600, 0o600),
     "backed up unit and state JSON have mode 0600")
t.eq(open(pl_bak_p).read(), UNIT_TXT, "AUD-52 devservice: unit file moved to /var/backups/nfua-devmgr")
t.eq(json.load(open(pl_state_p)),
     {"enabled": True, "wants": [ds.POWER_LIMIT_WANTS]},
     "AUD-52 devservice: enable state + wants symlink recorded")

# Restore rollback when systemd.enable fails: pl_dst cleaned up, pl_bak + state remain intact for retry
spy.calls.clear()
spy.fail_enable = True
try:
    dv.apply_driver_switch("nvidia")
    t.ok(False, "expected Failed when systemd.enable fails")
except ds.Failed:
    t.ok(True, "AUD-52 restore: raises Failed when systemd.enable fails")
spy.fail_enable = False
t.ok(not os.path.lexists(os.path.join(RF, ds.POWER_LIMIT_PATH.lstrip("/")))
     and not os.path.lexists(wants_p),
     "AUD-52 restore rollback: partial unit file and wants symlink cleaned up")
t.ok(os.path.isfile(pl_bak_p) and os.path.isfile(pl_state_p),
     "AUD-52 restore rollback: backup unit and state JSON kept intact for retry")

# Retry succeeds cleanly
spy.calls.clear()
res = dv.apply_driver_switch("nvidia")
t.ok("restored gpu-power-limit.service" in res, "AUD-52 devservice: retry restore succeeds")
t.ok(("enable", ds.POWER_LIMIT_UNIT, (ds.POWER_LIMIT_WANTS,)) in spy.calls and spy.calls.count(("reload",)) == 2,
     "AUD-52 devservice: systemd reload + enable + reload called", spy.calls)
t.eq(os.stat(os.path.join(RF, ds.POWER_LIMIT_PATH.lstrip("/"))).st_mode & 0o777, 0o644,
     "restored unit file has mode 0644")
t.ok(open(os.path.join(RF, ds.POWER_LIMIT_PATH.lstrip("/"))).read() == UNIT_TXT
     and os.path.islink(wants_p) and os.readlink(wants_p) == ds.POWER_LIMIT_PATH,
     "AUD-52 devservice: unit file and wants symlink restored")
t.ok(not os.path.exists(pl_bak_p) and not os.path.exists(pl_state_p),
     "AUD-52 devservice: backup and state file cleaned up after restore")

# 3b. Corrupt gpu-power-limit.json is preserved as .broken and refuses restore (never assumed disabled)
os.unlink(os.path.join(RF, ds.POWER_LIMIT_PATH.lstrip("/")))
sx.w(RF, ds.POWER_LIMIT_BACKUP, UNIT_TXT)
sx.w(RF, ds.POWER_LIMIT_STATE, "{not-valid-json")
try:
    dv.apply_driver_switch("nvidia")
    t.ok(False, "expected Failed on corrupt gpu-power-limit.json")
except ds.Failed as e:
    t.ok("corrupt backup state" in str(e), "AUD-52 corrupt state raises Failed", str(e))
t.ok(os.path.isfile(pl_state_p + ".broken") and not os.path.exists(pl_state_p)
     and os.path.isfile(pl_bak_p) and not os.path.exists(os.path.join(RF, ds.POWER_LIMIT_PATH.lstrip("/"))),
     "AUD-52 corrupt state preserved as .broken, backup kept, unit not silently restored disabled")
os.unlink(pl_state_p + ".broken")
os.unlink(pl_bak_p)

# 3c. nouveau switch: reload() failure still leaves HYBRID_XCONF restored from backup
if os.path.lexists(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/"))):
    os.unlink(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/")))
if os.path.lexists(wants_p):
    os.unlink(wants_p)
sx.w(RF, ds.HYBRID_XCONF_BACKUP, MARKED_XCONF)
sx.w(RF, ds.POWER_LIMIT_PATH, UNIT_TXT)
spy.fail_reload = True
try:
    dv.apply_driver_switch("nouveau")
    t.ok(False, "expected Failed when reload fails")
except ds.Failed:
    t.ok(True, "nouveau switch reports reload failure")
spy.fail_reload = False
t.ok(os.path.isfile(os.path.join(RF, ds.HYBRID_XCONF.lstrip("/")))
     and not os.path.exists(xconf_bak)
     and os.path.isfile(pl_bak_p) and os.path.isfile(pl_state_p),
     "AUD-20 + AUD-52: reload() error did not abandon 31-nfua-hybrid-gpu-sleep.conf restoration")
dv.apply_driver_switch("nvidia", hybrid=False)

# 3d. enabled-runtime with empty wants restores via FakeSystemdUnits.enable
spy.runtime_enabled = True
spy.calls.clear()
dv.apply_driver_switch("nouveau")
spy.runtime_enabled = False
t.eq(json.load(open(pl_state_p)), {"enabled": True, "wants": []},
     "enabled-runtime recorded enabled=True with empty wants")
dv.apply_driver_switch("nvidia")
t.ok(os.path.islink(wants_p), "FakeSystemdUnits.enable recreated default wants symlink for empty wants")
os.unlink(wants_p)

# 4. AUD-52 disabled unit (no wants symlink) stays disabled on restore
spy.calls.clear()
dv.apply_driver_switch("nouveau")
t.eq(json.load(open(pl_state_p)),
     {"enabled": False, "wants": []}, "AUD-52 devservice: disabled unit recorded enabled=False")
spy.calls.clear()
dv.apply_driver_switch("nvidia")
t.ok(not any(c[0] == "enable" for c in spy.calls) and not os.path.lexists(wants_p),
     "AUD-52 devservice: disabled unit not re-enabled on restore", spy.calls)
t.ok(os.path.isfile(os.path.join(RF, ds.POWER_LIMIT_PATH.lstrip("/"))), "disabled unit file still restored")

# 5. End-to-end drvjob.Job + busfix on fake root (failed install touches nothing; success runs ApplyDriverSwitch)
RB = fixture.build(os.path.join(BASE, "root-drvbus"))
_make_hybrid_sysfs(RB)
sx.build(RB, loaded=False, restore=True)
os.makedirs(os.path.join(RB, "sys/module/nouveau"), exist_ok=True)
sx.w(RB, ds.HYBRID_XCONF, MARKED_XCONF)
sx.w(RB, ds.POWER_LIMIT_BACKUP, UNIT_TXT)
sx.w(RB, ds.POWER_LIMIT_STATE, json.dumps({"enabled": True, "wants": [ds.POWER_LIMIT_WANTS]}))
fx = busfix.start(RB)
saved_env = {k: os.environ.get(k) for k in ("NFUA_DEVMGR_ROOT", "NFUA_DEVMGR_BUS_ADDRESS",
                                            "NFUA_DEVMGR_DRIVERS_ROOT", "NFUA_DEVMGR_DRIVERS_BIN",
                                            "NFUA_DEVMGR_DRIVERS_STAND_IN")}
try:
    os.environ.update(sx.env(RB))
    os.environ["NFUA_DEVMGR_ROOT"] = RB
    os.environ["NFUA_DEVMGR_BUS_ADDRESS"] = fx.address
    st_rb = drivers.state()
    plan_to_nv = drivers.plan_switch(st_rb, GPU, "nvidia-driver-590-open")
    t.eq((plan_to_nv["hybrid_xconf"], plan_to_nv["gpu_power_limit"]), ("backup", "restore"),
         "end-to-end plan: backup hybrid conf + restore gpu-power-limit")
    sx.configure(RB, installer="fail")
    j, evs = run_job(lambda j: j.start_switch(plan_to_nv))
    t.eq(evs[-1]["kind"], "failed", "failed package install stops before helper step")
    t.ok(os.path.isfile(os.path.join(RB, ds.HYBRID_XCONF.lstrip("/")))
         and os.path.isfile(os.path.join(RB, ds.POWER_LIMIT_BACKUP.lstrip("/"))),
         "failed install leaves system config files untouched")
    sx.configure(RB, installer="done")
    j, evs = run_job(lambda j: j.start_switch(plan_to_nv))
    t.eq(evs[-1]["kind"], "done", "end-to-end job to nvidia: done", evs[-1])
    t.ok(not os.path.exists(os.path.join(RB, ds.HYBRID_XCONF.lstrip("/")))
         and os.path.isfile(os.path.join(RB, ds.HYBRID_XCONF_BACKUP.lstrip("/")))
         and os.path.isfile(os.path.join(RB, ds.POWER_LIMIT_PATH.lstrip("/")))
         and os.path.islink(os.path.join(RB, ds.POWER_LIMIT_WANTS.lstrip("/"))),
         "end-to-end nvidia: hybrid conf backed up and gpu-power-limit restored + enabled")

    # Switch back to nouveau via drvjob
    sx.w(RB, "proc/driver/nvidia/version",
         "NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  590.10.01  Release Build  (builder@test)\n")
    st_rb2 = drivers.state()
    plan_to_nou = drivers.plan_switch(st_rb2, GPU, "xserver-xorg-video-nouveau")
    t.eq((plan_to_nou["hybrid_xconf"], plan_to_nou["gpu_power_limit"]), ("restore", "disable_backup"),
         "end-to-end plan back to nouveau")
    j, evs = run_job(lambda j: j.start_switch(plan_to_nou))
    t.eq(evs[-1]["kind"], "done", "end-to-end job to nouveau: done", evs[-1])
    t.ok(os.path.isfile(os.path.join(RB, ds.HYBRID_XCONF.lstrip("/")))
         and not os.path.exists(os.path.join(RB, ds.POWER_LIMIT_PATH.lstrip("/")))
         and not os.path.lexists(os.path.join(RB, ds.POWER_LIMIT_WANTS.lstrip("/")))
         and os.path.isfile(os.path.join(RB, ds.POWER_LIMIT_BACKUP.lstrip("/"))),
         "end-to-end nouveau: hybrid conf restored and gpu-power-limit disabled & backed up")

    # 6. EACCES (0700 root-owned /var/backups/nfua-devmgr) visibility via GetState
    orig_lstat = drivers.os.lstat

    def eacces_lstat(path):
        if os.path.abspath(path).startswith(os.path.abspath(os.path.join(RB, ds.BACKUP_DIR.lstrip("/")))):
            raise PermissionError(13, "Permission denied", path)
        return orig_lstat(path)

    drivers.os.lstat = eacces_lstat
    try:
        st_eacces = drivers.state()
        t.eq(st_eacces.get("driver_backups"), {"hybrid_xconf": False, "power_limit": True},
             "0700 EACCES fallback: drivers.state() queries helper GetState for backup visibility")
        t.eq(drivers.plan_switch(st_eacces, GPU, "nvidia-driver-600-open")["gpu_power_limit"], "restore",
             "0700 EACCES fallback: plan_switch sees backed up gpu-power-limit.service via GetState")
        # Also verify drvjob fallback if plan had None due to stale state without driver_backups
        plan_stale = dict(drivers.plan_switch(st_eacces, GPU, "nvidia-driver-600-open"),
                          hybrid_xconf=None, gpu_power_limit=None)
        j, evs = run_job(lambda j: j.start_switch(plan_stale))
        t.eq(evs[-1]["kind"], "done", "drvjob fallback with 0700 EACCES: done", evs[-1])
        t.ok(os.path.isfile(os.path.join(RB, ds.POWER_LIMIT_PATH.lstrip("/")))
             and not os.path.exists(os.path.join(RB, ds.POWER_LIMIT_BACKUP.lstrip("/"))),
             "drvjob fallback: restored gpu-power-limit.service via GetState check")
    finally:
        drivers.os.lstat = orig_lstat
finally:
    fx.stop()
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

# ------------------------------------------------------------------ nothing real
saved = {k: os.environ.pop(k) for k in ("NFUA_DEVMGR_DRIVERS_BIN", "NFUA_DEVMGR_DRIVERS_ROOT")}
os.environ["NFUA_HARNESS"] = os.environ.get("NFUA_HARNESS") or "noscreen"
t.ok(all(drivers.tool(n) is None for n in ("ubuntu-drivers", "dpkg-query", "fwupdmgr", "nfua-install", "sh")),
     "inside the harness without the stand-in folder no tool is found at all")
t.eq(drivers.state()["errors"][0][:23], "ubuntu-drivers is not i", "...so the state reads nothing real")
os.environ.update(saved)
src = open(os.path.join(HERE, "drivers.py")).read() + open(os.path.join(HERE, "drvjob.py")).read()
import re   # noqa: E402
t.eq(re.findall(r'\[\s*"(apt|apt-get|dpkg|sudo|pkexec)"', src), [], "no apt / dpkg / sudo / pkexec is ever run by Device Manager")
sys.exit(t.finish())
