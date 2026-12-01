"""The first-boot script (system/nfua-gpu-firstboot) on fake roots (--root, a stand-in gpu-manager that
records each call): gpu-manager once at the first start, not again while the graphics cards stay the same,
again after a change; never a failing exit code (gpu-manager failing, hanging past its limit or missing);
the distribution's own gpu-manager.service is never doubled while it is enabled and its own conditions let
it run (it runs at every start and notices card changes itself); disabled, masked or held back by a false
condition, the one-shot runs gpu-manager. The unit text it is started by."""
import os
import subprocess
import time

from common import REPO, check, read, summary, workdir
import fakesys

from nfua_hwsetup import distro

D = workdir("firstboot")
SCRIPT = os.path.join(REPO, "system", "nfua-gpu-firstboot")


def root(name, gm="ok", cards=(("0000:2b:00.0", "0x10de", "0x2782"),)):
    r = os.path.join(D, name)
    for slot, ven, dev in cards:
        fakesys.pci_dev(r, [], slot, ven, dev, "0x030000")
    fakesys.pci_dev(r, [], "0000:00:14.0", "0x8086", "0xa36d", "0x0c0330")        # a USB controller: not counted
    log = os.path.join(r, "gm-calls")
    if gm:
        body = {"ok": "exit 0", "fail": "exit 3", "hang": "exec sleep 30"}[gm]
        fakesys.w(os.path.join(r, "usr/bin/gpu-manager"), "#!/bin/sh\necho \"$*\" >> '%s'\n%s" % (log, body))
        os.chmod(os.path.join(r, "usr/bin/gpu-manager"), 0o755)
    return r, log


def boot(r, limit=None):
    env = {"PATH": "/usr/bin:/bin"}
    if limit:
        env["NFUA_GPU_FIRSTBOOT_LIMIT"] = str(limit)
    t = time.monotonic()
    p = subprocess.run(["sh", SCRIPT, "--root", r], capture_output=True, text=True, timeout=60, env=env)
    return p.returncode, p.stdout + p.stderr, time.monotonic() - t


def calls(log):
    return [x for x in (read(log) or "").splitlines() if x]


r, log = root("first")
rc, out, _t = boot(r)
check(rc == 0 and "first start" in out and len(calls(log)) == 1, "first start: gpu-manager runs once", out)
check(calls(log)[0] == "--log %s/var/log/gpu-manager.log" % r, "with its log file", calls(log))
fp = read(os.path.join(r, "var/lib/nfua-hwsetup/gpu-fingerprint")) or ""
check(fp == "0000:2b:00.0=0x10de:0x2782:none", "the fingerprint: the display-class device only (address + ids + driver)", fp)
rc, out, _t = boot(r)
check(rc == 0 and "unchanged" in out and len(calls(log)) == 1, "the next start: cards unchanged, not run again", out)
fakesys.pci_dev(r, [], "0000:00:02.0", "0x8086", "0x4680", "0x030000")
rc, out, _t = boot(r)
check(rc == 0 and "graphics cards changed" in out and len(calls(log)) == 2, "a card added: run again", out)
rc, out, _t = boot(r)
check(len(calls(log)) == 2, "and then not again")

r, log = root("fail", gm="fail")
rc, out, _t = boot(r)
check(rc == 0 and "code 3" in out and len(calls(log)) == 1, "gpu-manager failing: exit 0, the code logged", out)
check(read(os.path.join(r, "var/lib/nfua-hwsetup/gpu-fingerprint")) is None and "not kept" in out,
      "... the fingerprint is not kept (the detection did not finish)", out)
rc, out, _t = boot(r)
check(rc == 0 and len(calls(log)) == 2 and "first start" in out, "... so the next start runs gpu-manager again", out)

r, log = root("hang", gm="hang")
rc, out, took = boot(r, limit=1)
check(rc == 0 and "code 124" in out and took < 15, "gpu-manager hanging: stopped at the limit, exit 0", (out, took))
check(read(os.path.join(r, "var/lib/nfua-hwsetup/gpu-fingerprint")) is None,
      "... timed out (124): no fingerprint either, the next start tries again")
r, log = root("fail-changed", gm="fail")
fakesys.w(os.path.join(r, "var/lib/nfua-hwsetup/gpu-fingerprint"), "0000:01:00.0=0x1002:0x73bf")
rc, out, _t = boot(r)
check(rc == 0 and len(calls(log)) == 1 and (read(os.path.join(r, "var/lib/nfua-hwsetup/gpu-fingerprint")) or "")
      .strip() == "0000:01:00.0=0x1002:0x73bf", "a card change with gpu-manager failing: the old fingerprint stays (retried)", out)

r, log = root("missing", gm=None)
rc, out, _t = boot(r)
check(rc == 0 and "not installed" in out, "gpu-manager missing: exit 0, said", out)

STOCK = "[Unit]\nDescription=stand-in of the distribution's unit\nBefore=display-manager.service\n%s\n" \
        "[Service]\nType=oneshot\nExecStart=/usr/bin/gpu-manager --log /var/log/gpu-manager.log\n"


def stock(r, state="enabled", condition="", cmdline="BOOT_IMAGE=/vmlinuz root=UUID=0 ro quiet"):
    fakesys.w(os.path.join(r, "usr/lib/systemd/system/gpu-manager.service"), STOCK % condition)
    fakesys.w(os.path.join(r, "proc/cmdline"), cmdline)
    if state == "enabled":
        for w in ("display-manager.service.wants", "oem-config.service.wants"):
            os.makedirs(os.path.join(r, "etc/systemd/system", w), exist_ok=True)
            os.symlink("/usr/lib/systemd/system/gpu-manager.service",
                       os.path.join(r, "etc/systemd/system", w, "gpu-manager.service"))
    elif state == "masked":
        os.makedirs(os.path.join(r, "etc/systemd/system/display-manager.service.wants"))
        os.symlink("/usr/lib/systemd/system/gpu-manager.service",
                   os.path.join(r, "etc/systemd/system/display-manager.service.wants/gpu-manager.service"))
        os.symlink("/dev/null", os.path.join(r, "etc/systemd/system/gpu-manager.service"))


FP = "var/lib/nfua-hwsetup/gpu-fingerprint"
r, log = root("stock")
stock(r)
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "is enabled and runs at every start" in out and read(os.path.join(r, FP)),
      "the distribution's unit enabled: gpu-manager not doubled, the fingerprint kept", out)
fakesys.pci_dev(r, [], "0000:00:02.0", "0x8086", "0x4680", "0x030000")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "graphics cards changed" in out and "0000:00:02.0" in (read(os.path.join(r, FP)) or ""),
      "... a card added: still not doubled (that unit runs at every start, gpu-manager notices), fingerprint updated", out)
for name, state in (("stock-disabled", "disabled"), ("stock-masked", "masked")):
    r, log = root(name)
    stock(r, state)
    rc, out, _t = boot(r)
    check(rc == 0 and len(calls(log)) == 1 and "gpu-manager.service is %s" % state in out,
          "the distribution's unit %s: the one-shot runs gpu-manager" % state, out)
    rc, out, _t = boot(r)
    check(len(calls(log)) == 1, "... once (unchanged cards: not again)")
r, log = root("stock-cmdline-off")
stock(r, condition="ConditionKernelCommandLine=!nogpumanager", cmdline="root=UUID=0 ro nogpumanager quiet")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "switched off on the kernel command line (nogpumanager)" in out,
      "enabled, but switched off with nogpumanager: the user's choice is kept, nothing runs", out)
r, log = root("stock-cmdline-on")
stock(r, condition="ConditionKernelCommandLine=!nogpumanager")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "is enabled" in out, "enabled, condition true (no nogpumanager word): not doubled", out)
r, log = root("stock-path-false")
stock(r, condition="ConditionPathExists=/etc/stand-in-missing-file")
rc, out, _t = boot(r)
check(rc == 0 and len(calls(log)) == 1 and "will not run at this start" in out,
      "enabled, but its own ConditionPathExists is false: the one-shot runs gpu-manager", out)
r, log = root("stock-dropin")
stock(r)
fakesys.w(os.path.join(r, "etc/systemd/system/gpu-manager.service.d/10-local.conf"),
          "[Unit]\nConditionPathExists=!/etc/stand-in-present")
fakesys.w(os.path.join(r, "etc/stand-in-present"), "x")
rc, out, _t = boot(r)
check(rc == 0 and len(calls(log)) == 1 and "will not run at this start" in out,
      "a drop-in's condition counts too (negated path present: that unit is skipped, the one-shot runs)", out)

# the conditions read as systemd reads them: the user's switch-off wins, empty resets, triggering (|)
r, log = root("off-then-path-false")
stock(r, condition="ConditionKernelCommandLine=!nogpumanager\nConditionPathExists=/etc/stand-in-missing-file",
      cmdline="root=UUID=0 ro nogpumanager quiet")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "switched off on the kernel command line (nogpumanager)" in out,
      "switched off with nogpumanager, a later false ConditionPathExists: still the user's switch-off, nothing runs",
      out)
r, log = root("path-false-then-off")
stock(r, condition="ConditionPathExists=/etc/stand-in-missing-file\nConditionKernelCommandLine=!nogpumanager",
      cmdline="root=UUID=0 ro nogpumanager quiet")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "switched off" in out, "... and in the other order too", out)
r, log = root("dropin-reset")
stock(r, condition="ConditionPathExists=/etc/stand-in-missing-file")
fakesys.w(os.path.join(r, "etc/systemd/system/gpu-manager.service.d/10-local.conf"), "[Unit]\nConditionPathExists=")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "is enabled" in out,
      "a drop-in's empty ConditionPathExists= resets the conditions: that unit runs, not doubled", out)
r, log = root("dropin-reset-off")
stock(r, condition="ConditionKernelCommandLine=!nogpumanager", cmdline="root=UUID=0 ro nogpumanager quiet")
fakesys.w(os.path.join(r, "etc/systemd/system/gpu-manager.service.d/10-local.conf"),
          "[Unit]\nConditionKernelCommandLine=")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "is enabled" in out,
      "a drop-in's empty reset also ends the nogpumanager condition: that unit runs, not doubled", out)
r, log = root("trigger-true")
stock(r, condition="ConditionPathExists=|/etc/stand-in-missing-file\nConditionPathExists=|/etc/stand-in-present")
fakesys.w(os.path.join(r, "etc/stand-in-present"), "x")
rc, out, _t = boot(r)
check(rc == 0 and not calls(log) and "is enabled" in out,
      "triggering conditions (|), one holds: that unit runs, not doubled", out)
r, log = root("trigger-false")
stock(r, condition="ConditionPathExists=|/etc/stand-in-missing-file\nConditionPathExists=|!/etc/stand-in-present")
fakesys.w(os.path.join(r, "etc/stand-in-present"), "x")
rc, out, _t = boot(r)
check(rc == 0 and len(calls(log)) == 1 and "triggering" in out,
      "triggering conditions (| and |!), none holds: that unit will not run, the one-shot runs gpu-manager", out)
r, log = root("spaced")
stock(r, condition="ConditionPathExists = /etc/stand-in-missing-file")
rc, out, _t = boot(r)
check(rc == 0 and len(calls(log)) == 1 and "will not run at this start" in out,
      "a condition written with spaces around = counts too", out)

r, log = root("nogpu", cards=())
rc, out, _t = boot(r)
rc, out2, _t = boot(r)
check(rc == 0 and len(calls(log)) == 1 and "unchanged (none)" in out2,
      "no graphics card at all: run once, then \"none\" is the fingerprint", out + out2)

r, log = root("readonly")
os.makedirs(os.path.join(r, "var/lib"))
os.chmod(os.path.join(r, "var/lib"), 0o500)
try:
    rc, out, _t = boot(r)
finally:
    os.chmod(os.path.join(r, "var/lib"), 0o700)
check(rc == 0 and "could not keep the fingerprint" in out, "the state folder not writable: exit 0, said", out)

# this PC's own unit and its wants links, copied read-only into a fake root: what the script decides here
real_unit = next((p for p in ("/usr/lib/systemd/system/gpu-manager.service", "/lib/systemd/system/gpu-manager.service")
                  if os.path.isfile(p)), None)
if real_unit:
    r, log = root("this-pc-stock")
    fakesys.w(os.path.join(r, "usr/lib/systemd/system/gpu-manager.service"), (read(real_unit) or "").rstrip("\n"))
    for w in sorted(os.listdir("/etc/systemd/system")):
        if w.endswith(".wants") and os.path.lexists(os.path.join("/etc/systemd/system", w, "gpu-manager.service")):
            os.makedirs(os.path.join(r, "etc/systemd/system", w), exist_ok=True)
            os.symlink("/usr/lib/systemd/system/gpu-manager.service", os.path.join(r, "etc/systemd/system", w,
                                                                                  "gpu-manager.service"))
    fakesys.w(os.path.join(r, "proc/cmdline"), (read("/proc/cmdline") or "").strip())
    want = distro.stock_gpu_manager("/")
    rc, out, _t = boot(r)
    check(rc == 0 and ((not calls(log) and "is enabled" in out) if want == "enabled" else len(calls(log)) == 1),
          "this PC's own gpu-manager.service (%s, its conditions read-only): %s" % (
              want, "not doubled" if want == "enabled" else "the one-shot would run it"), out)
    print("this PC: gpu-manager.service is %s; conditions: %s" % (want, [l for l in (read(real_unit) or "").splitlines()
                                                                        if l.startswith("Condition")] or "none"))

u = distro.firstboot_unit_text().decode()
check("Before=display-manager.service" in u and "WantedBy=display-manager.service" in u and "ExecStart=-/bin/sh" in u
      and "TimeoutStartSec=90" in u and "ConditionPathExists=/usr/bin/gpu-manager" in u,
      "the unit: before the display manager, only wanted, failure ignored, 90 s, only with gpu-manager", u)
check(distro.firstboot_script() == read(SCRIPT, "rb"), "--distro installs this very script")


# ---------------------------------------------------------------- AUD-20: nouveau <-> nvidia xorg config reconciliation
def hybrid_root(name, dgpu_driver="nouveau", dgpu_outputs=(), dgpu_connected=(), dgpu_enabled=(),
                dgpu_runtime="active", xconf_text=None):
    r = os.path.join(D, name)
    fakesys.common(r)
    fakesys.card(r, 0, [], "0000:00:02.0", "0x8086", "0x46a6", "i915", True, 128, outputs=("eDP-1",), in_use=("eDP-1",))
    fakesys.bridge(r, "0000:00:01.0")
    fakesys.card(r, 1, ["0000:00:01.0"], "0000:01:00.0", "0x10de", "0x25a0", dgpu_driver, False, 129,
                 outputs=dgpu_outputs, runtime=dgpu_runtime)
    for o in dgpu_outputs:
        c = os.path.join(r, "sys/class/drm/card1-%s" % o)
        fakesys.w(os.path.join(c, "status"), "connected" if o in dgpu_connected else "disconnected")
        fakesys.w(os.path.join(c, "enabled"), "enabled" if o in dgpu_enabled else "disabled")
    fakesys.w(os.path.join(r, "usr/bin/gpu-manager"), "#!/bin/sh\nexit 0")
    os.chmod(os.path.join(r, "usr/bin/gpu-manager"), 0o755)
    if xconf_text is not None:
        fakesys.w(os.path.join(r, "etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf"), xconf_text)
    return r


def switch_dgpu_driver(r, new_driver):
    dev = os.path.join(r, "sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0")
    drv_link = os.path.join(dev, "driver")
    if os.path.lexists(drv_link):
        os.unlink(drv_link)
    drv_dir = os.path.join(r, "sys/bus/pci/drivers", new_driver)
    os.makedirs(drv_dir, exist_ok=True)
    fakesys._link(drv_dir, drv_link)


MARKED_XCONF = '# nfua-hwsetup, hybrid GPU sleep.\nSection "ServerFlags"\n    Option "AutoAddGPU" "off"\nEndSection'
XCONF_REL = "etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf"
BK_REL = "var/backups/nfua-hwsetup/xconf-before-nvidia.conf"

# 1. nouveau -> nvidia moves marked xconf to backup; nvidia -> nouveau restores it
r = hybrid_root("aud20-switch", dgpu_driver="nouveau", dgpu_outputs=("HDMI-A-2",), xconf_text=MARKED_XCONF)
rc, out, _t = boot(r)
fp = read(os.path.join(r, FP)) or ""
check(rc == 0 and ":i915" in fp and ":nouveau" in fp and os.path.isfile(os.path.join(r, XCONF_REL))
      and not os.path.exists(os.path.join(r, BK_REL)),
      "AUD-20 nouveau first boot: fingerprint records drivers, marked xconf kept", (fp, out))

switch_dgpu_driver(r, "nvidia")
rc, out, _t = boot(r)
fp2 = read(os.path.join(r, FP)) or ""
check(rc == 0 and ":nvidia" in fp2 and not os.path.exists(os.path.join(r, XCONF_REL))
      and (read(os.path.join(r, BK_REL)) or "").strip() == MARKED_XCONF
      and (os.stat(os.path.dirname(os.path.join(r, BK_REL))).st_mode & 0o777) == 0o700,
      "AUD-20 nouveau -> nvidia: fingerprint updated, marked xconf moved to 0700 backup dir", (fp2, out))

switch_dgpu_driver(r, "nouveau")
rc, out, _t = boot(r)
fp3 = read(os.path.join(r, FP)) or ""
check(rc == 0 and ":nouveau" in fp3 and (read(os.path.join(r, XCONF_REL)) or "").strip() == MARKED_XCONF
      and not os.path.exists(os.path.join(r, BK_REL)),
      "AUD-20 nvidia -> nouveau (no active outputs): marked xconf restored from backup", (fp3, out))

# 2. nvidia -> nouveau with a connected output on the dGPU: xconf stays in backup
r = hybrid_root("aud20-connected", dgpu_driver="nvidia", dgpu_outputs=("HDMI-A-2",))
fakesys.w(os.path.join(r, BK_REL), MARKED_XCONF)
fakesys.w(os.path.join(r, FP), "0000:00:02.0=0x8086:0x46a6:i915;0000:01:00.0=0x10de:0x25a0:nvidia")
switch_dgpu_driver(r, "nouveau")
fakesys.w(os.path.join(r, "sys/class/drm/card1-HDMI-A-2/status"), "connected")
rc, out, _t = boot(r)
check(rc == 0 and not os.path.exists(os.path.join(r, XCONF_REL)) and os.path.isfile(os.path.join(r, BK_REL)),
      "AUD-20 nvidia -> nouveau with connected dGPU output: xconf NOT restored", out)

# 3. unmarked user xconf is left untouched on nouveau -> nvidia, and not overwritten on nvidia -> nouveau
UNMARKED = '# my custom xorg file\nSection "ServerFlags"\n    Option "AutoAddGPU" "off"\nEndSection'
r = hybrid_root("aud20-unmarked", dgpu_driver="nouveau", xconf_text=UNMARKED)
boot(r)
switch_dgpu_driver(r, "nvidia")
rc, out, _t = boot(r)
check(rc == 0 and (read(os.path.join(r, XCONF_REL)) or "").strip() == UNMARKED
      and not os.path.exists(os.path.join(r, BK_REL)),
      "AUD-20 unmarked user xconf is left alone on nouveau -> nvidia", out)
fakesys.w(os.path.join(r, BK_REL), MARKED_XCONF)
switch_dgpu_driver(r, "nouveau")
rc, out, _t = boot(r)
check(rc == 0 and (read(os.path.join(r, XCONF_REL)) or "").strip() == UNMARKED
      and os.path.isfile(os.path.join(r, BK_REL)),
      "AUD-20 unmarked user xconf is not overwritten by backup on nvidia -> nouveau", out)

# 4. first check (no fingerprint yet) when nvidia is already bound and marked xconf exists
r = hybrid_root("aud20-first-nvidia", dgpu_driver="nvidia", xconf_text=MARKED_XCONF)
rc, out, _t = boot(r)
check(rc == 0 and not os.path.exists(os.path.join(r, XCONF_REL))
      and (read(os.path.join(r, BK_REL)) or "").strip() == MARKED_XCONF,
      "AUD-20 first check on nvidia hybrid moves stale marked xconf to backup", out)

# 5. sleeping / suspending dGPU on nvidia -> nouveau restores xconf without failing
for rt_state in ("suspended", "suspending"):
    r = hybrid_root("aud20-" + rt_state, dgpu_driver="nvidia", dgpu_outputs=("HDMI-A-2",),
                    dgpu_connected=("HDMI-A-2",), dgpu_runtime=rt_state)
    fakesys.w(os.path.join(r, BK_REL), MARKED_XCONF)
    fakesys.w(os.path.join(r, FP), "0000:00:02.0=0x8086:0x46a6:i915;0000:01:00.0=0x10de:0x25a0:nvidia")
    switch_dgpu_driver(r, "nouveau")
    rc, out, _t = boot(r)
    check(rc == 0 and (read(os.path.join(r, XCONF_REL)) or "").strip() == MARKED_XCONF,
          "AUD-20 %s dGPU on nvidia -> nouveau restores xconf cleanly" % rt_state, out)

raise SystemExit(summary())
