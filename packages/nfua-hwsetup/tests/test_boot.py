"""Boot-time laptop & hardware quirks (`install.py --boot` + `system/nfua-gpu-firstboot`) on fake roots:
hybrid GPU sleep (`31-nfua-hybrid-gpu-sleep.conf`), bridge PM (`80-nfua-hybrid-gpu-bridge-pm.rules`),
dGPU runtime D3 (`80-nfua-hybrid-dgpu-pm.rules`), NVIDIA sleep memory preservation
(`60-nfua-nvidia-sleep.conf`), dual-NIC route-heal (`90-nfua-route-heal.conf` + dispatcher), dynamic
`/etc/skel/.config/` VA-API + iGPU flags, HARD RULE preservation of foreign files, hardware switches,
`--undo`, automation/harness gating, and end-to-end `nfua-gpu-firstboot` wiring."""
import json
import os
import subprocess

from common import REPO, check, env_for, read, run, summary, workdir
import fakesys

from nfua_hwsetup import boot, plan, system

D = workdir("boot")
SCRIPT = os.path.join(REPO, "system", "nfua-gpu-firstboot")
F = ",".join(plan.VAAPI_FEATURES)


def f(root, path):
    return os.path.join(root, path.lstrip("/"))


def setup(name, profile, **kw):
    d = os.path.join(D, name)
    os.makedirs(d, exist_ok=True)
    root = fakesys.build(d, profile, **kw)
    return d, root, env_for(d, sysroot=root)


def cmds(root):
    return (read(f(root, system.COMMAND_LOG)) or "").splitlines()


# ---------------------------------------------------------------- 1. older-hybrid-laptop (Mesa + bridge PM + route + VA-API)
d, root, env = setup("hybrid", "older-hybrid-laptop")
rc, out = run(["--boot", "--root", root, "--dry-run", "--json"], env)
try:
    js = json.loads(out)
except ValueError:
    js = {}
parts = {p["id"]: p for p in js.get("parts", [])}
check(rc == 0 and parts.get("xconf", {}).get("install") and parts.get("bridge", {}).get("install")
      and parts.get("route", {}).get("install") and parts.get("skel-vaapi", {}).get("install")
      and not parts.get("nvidia-sleep", {}).get("install") and not parts.get("dgpu-pm", {}).get("install"),
      "older-hybrid-laptop: --boot --dry-run --json plans xconf, bridge, route, skel-vaapi (not nvidia-sleep)", js)
check(not os.path.exists(f(root, plan.XCONF)) and not os.path.exists(f(root, plan.BRIDGE_RULE))
      and not os.path.exists(f(root, boot.BOOT_RECORD)), "--boot --dry-run writes nothing")

rc, out = run(["--boot", "--root", root], env)
check(rc == 0, "older-hybrid-laptop: --boot apply", out)
check('Option "AutoAddGPU" "off"' in (read(f(root, plan.XCONF)) or ""), "hybrid xconf installed")
check('KERNEL=="0000:00:01.0"' in (read(f(root, plan.BRIDGE_RULE)) or ""), "bridge PM rule installed")
check(read(f(root, "/sys/bus/pci/devices/0000:00:01.0/power/control")) == "auto\n", "bridge power/control set to auto")
check("net.ipv4.conf.all.arp_ignore = 1" in (read(f(root, plan.SYSCTL)) or "")
      and os.path.isfile(f(root, plan.DISPATCHER))
      and (os.stat(f(root, plan.DISPATCHER)).st_mode & 0o777) == 0o755,
      "route-heal sysctl + executable dispatcher installed")
check("udevadm control --reload" in cmds(root) and ("sysctl -q -p " + plan.SYSCTL) in cmds(root),
      "udevadm + sysctl logged to fake commands.log (never run on host)", cmds(root))
skel_chr = read(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf")) or ""
skel_el = read(f(root, boot.SKEL_CONFIG + "/electron-flags.conf")) or ""
skel_env = read(f(root, boot.SKEL_CONFIG + "/environment.d/60-nfua-hwsetup-igpu.conf")) or ""
check(("--enable-features=" + F) in skel_chr and "--render-node-override=/dev/dri/renderD129" in skel_chr
      and "--render-node-override=/dev/dri/renderD129" in skel_el
      and "DRI_PRIME=pci-0000_00_02_0" in skel_env,
      "skel VA-API + render-node + DRI_PRIME defaults written dynamically", (skel_chr, skel_el, skel_env))

# second run: idempotent
before_cmds = len(cmds(root))
rc, out = run(["--boot", "--root", root], env)
check(rc == 0 and "is current" in out and len(cmds(root)) == before_cmds,
      "older-hybrid-laptop: second --boot run is a clean idempotent no-op", out)

# --boot --undo restores / removes everything cleanly
rc, out = run(["--boot", "--root", root, "--undo"], env)
check(rc == 0 and not os.path.exists(f(root, plan.XCONF)) and not os.path.exists(f(root, plan.BRIDGE_RULE))
      and not os.path.exists(f(root, plan.SYSCTL)) and not os.path.exists(f(root, plan.DISPATCHER))
      and not os.path.exists(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf"))
      and not os.path.exists(f(root, boot.SKEL_CONFIG + "/electron-flags.conf"))
      and not os.path.exists(f(root, boot.SKEL_CONFIG + "/environment.d/60-nfua-hwsetup-igpu.conf"))
      and not os.path.exists(f(root, boot.BOOT_RECORD)),
      "older-hybrid-laptop: --boot --undo removes all managed files and boot-record.json", out)


# ---------------------------------------------------------------- 2. hybrid-nvidia-laptop + sleep memory + dGPU runtime D3
d, root, env = setup("nv-hybrid", "hybrid-nvidia-laptop")
# Simulate dGPU power/control = "on" (needs runtime D3)
fakesys.w(f(root, "/sys/bus/pci/devices/0000:01:00.0/power/control"), "on")
rc, out = run(["--boot", "--root", root], env)
check(rc == 0, "hybrid-nvidia-laptop: --boot apply", out)
nv_sleep = read(f(root, plan.NVIDIA_SLEEP_MODPROBE)) or ""
dgpu_rule = read(f(root, plan.DGPU_PM_RULE)) or ""
check("options nvidia NVreg_PreserveVideoMemoryAllocations=1\n" in nv_sleep
      and not os.path.exists(f(root, plan.XCONF))
      and os.path.isfile(f(root, plan.BRIDGE_RULE))
      and 'KERNEL=="0000:01:00.0"' in dgpu_rule and 'ATTR{power/control}="auto"' in dgpu_rule
      and read(f(root, "/sys/bus/pci/devices/0000:01:00.0/power/control")) == "auto\n"
      and read(f(root, "/sys/bus/pci/devices/0000:00:01.0/power/control")) == "auto\n"
      and not os.path.exists(f(root, boot.SKEL_CONFIG + "/environment.d/60-nfua-hwsetup-igpu.conf"))
      and "--render-node-override=/dev/dri/renderD128" in (read(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf")) or ""),
      "hybrid-nvidia-laptop: nvidia-sleep + bridge PM + dGPU D3 + skel flags (no xconf, no DRI_PRIME)",
      (out, nv_sleep, dgpu_rule))

# Existing Ubuntu nvidia-graphics-drivers-kms.conf: HARD RULE leaves nvidia-sleep alone
d2, root2, env2 = setup("nv-own", "hybrid-nvidia-laptop")
fakesys.w(f(root2, "/etc/modprobe.d/nvidia-graphics-drivers-kms.conf"),
          "options nvidia NVreg_PreserveVideoMemoryAllocations=1\noptions nvidia NVreg_TemporaryFilePath=/var")
rc, out2 = run(["--boot", "--root", root2], env2)
check(rc == 0 and not os.path.exists(f(root2, plan.NVIDIA_SLEEP_MODPROBE))
      and "already configured" in out2,
      "hybrid-nvidia-laptop with existing nvidia-graphics-drivers-kms.conf: 60-nfua-nvidia-sleep.conf skipped", out2)

# Sleeping dGPU (suspended): power/control is never read or rewritten
d3, root3, env3 = setup("asleep-dgpu", "igpu-amd-asleep")
rc, js3_out = run(["--boot", "--root", root3, "--dry-run", "--json"], env3)
js3 = json.loads(js3_out)
p3 = {p["id"]: p for p in js3["parts"]}
check(rc == 0 and not p3["dgpu-pm"]["install"] and "suspended" in p3["dgpu-pm"]["why"],
      "suspended dGPU: dgpu-pm skips cleanly without waking", p3["dgpu-pm"])

# Boot 1 (power/control=on) installs 80-nfua-hybrid-dgpu-pm.rules; Boot 2 (runtime_status=suspended) retains it
# without reading or writing the sleeping dGPU's power/control
d4, root4, env4 = setup("dgpu-d3-retain", "hybrid-nvidia-laptop")
dgpu_ctrl = f(root4, "/sys/bus/pci/devices/0000:01:00.0/power/control")
dgpu_rt = f(root4, "/sys/bus/pci/devices/0000:01:00.0/power/runtime_status")
fakesys.w(dgpu_ctrl, "on")
rc, out4 = run(["--boot", "--root", root4], env4)
rule_bytes = read(f(root4, plan.DGPU_PM_RULE), "rb")
check(rc == 0 and rule_bytes is not None and read(dgpu_ctrl) == "auto\n",
      "boot 1 (power/control=on): installs 80-nfua-hybrid-dgpu-pm.rules and sets auto", out4)
fakesys.w(dgpu_rt, "suspended")
os.chmod(dgpu_ctrl, 0o000)
try:
    rc, out4b = run(["--boot", "--root", root4], env4)
finally:
    os.chmod(dgpu_ctrl, 0o644)
check(rc == 0 and read(f(root4, plan.DGPU_PM_RULE), "rb") == rule_bytes and "is current" in out4b,
      "boot 2 (runtime_status=suspended): retains 80-nfua-hybrid-dgpu-pm.rules without touching power/control", out4b)


# ---------------------------------------------------------------- 3. intel-only-laptop & this-pc (no hybrid, no unwanted VA-API)
d, root, env = setup("intel-only", "intel-only-laptop")
rc, out = run(["--boot", "--root", root], env)
chr_in = read(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf")) or ""
check(rc == 0 and ("--enable-features=" + F) in chr_in and "--render-node-override" not in chr_in
      and not os.path.exists(f(root, boot.SKEL_CONFIG + "/electron-flags.conf"))
      and not os.path.exists(f(root, plan.XCONF)) and not os.path.exists(f(root, plan.BRIDGE_RULE)),
      "intel-only-laptop: VA-API chromium flags only, no hybrid files", (out, chr_in))

d, root, env = setup("this-pc", "this-pc")
fakesys.w(f(root, "/etc/modprobe.d/nvidia-graphics-drivers-kms.conf"),
          "options nvidia NVreg_PreserveVideoMemoryAllocations=1")
rc, out = run(["--boot", "--root", root], env)
check(rc == 0 and not os.path.exists(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf"))
      and not os.path.exists(f(root, plan.XCONF)) and not os.path.exists(f(root, plan.BRIDGE_RULE))
      and not os.path.exists(f(root, plan.NVIDIA_SLEEP_MODPROBE))
      and os.path.isfile(f(root, plan.SYSCTL)),
      "this-pc: no VA-API flags, no hybrid rules, no duplicate nvidia modprobe; route-heal only", out)


# ---------------------------------------------------------------- 4. HARD RULE foreign preservation & hardware switch cleanup
d, root, env = setup("foreign", "older-hybrid-laptop")
foreign_x = '# custom xorg\nSection "ServerFlags"\nEndSection\n'
foreign_sc = 'net.ipv4.conf.all.arp_ignore = 2\n'
existing_skel = '# existing skel\n--ozone-platform-hint=auto\n'
fakesys.w(f(root, plan.XCONF), foreign_x.rstrip("\n"))
fakesys.w(f(root, "/etc/sysctl.d/10-own.conf"), foreign_sc.rstrip("\n"))
fakesys.w(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf"), existing_skel.rstrip("\n"))
rc, out = run(["--boot", "--root", root], env)
check(rc == 0 and read(f(root, plan.XCONF)) == foreign_x
      and "not written by nfua-hwsetup" in out
      and "net.ipv4.conf.all.arp_ignore = 1" not in (read(f(root, plan.SYSCTL)) or "")
      and "net.ipv4.conf.all.arp_announce = 2" in (read(f(root, plan.SYSCTL)) or ""),
      "HARD RULE: foreign xconf untouched, own arp_ignore respected while arp_announce set", out)
chr_merged = read(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf")) or ""
check("--ozone-platform-hint=auto" in chr_merged and ("--enable-features=" + F) in chr_merged,
      "existing skel chromium-flags.conf preserves custom lines while adding VA-API + render node", chr_merged)
rc, out = run(["--boot", "--root", root, "--undo"], env)
check(rc == 0 and read(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf")) == existing_skel
      and read(f(root, plan.XCONF)) == foreign_x,
      "--boot --undo restores original skel chromium-flags.conf and leaves foreign xconf untouched", out)

# Hardware switch: hybrid-nvidia-laptop -> nouveau swaps nvidia-sleep for xconf + DRI_PRIME
d_sw = os.path.join(D, "hw-swap")
os.makedirs(d_sw)
root_sw = fakesys.build(d_sw, "hybrid-nvidia-laptop")
env_sw = env_for(d_sw, sysroot=root_sw)
run(["--boot", "--root", root_sw], env_sw)
check(os.path.isfile(f(root_sw, plan.NVIDIA_SLEEP_MODPROBE)), "in-place switch: nvidia modprobe written")
# Swap card 1 driver from nvidia to nouveau
dev1 = os.path.join(root_sw, "sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0")
os.unlink(os.path.join(dev1, "driver"))
os.makedirs(os.path.join(root_sw, "sys/bus/pci/drivers/nouveau"), exist_ok=True)
fakesys._link(os.path.join(root_sw, "sys/bus/pci/drivers/nouveau"), os.path.join(dev1, "driver"))
rc, out = run(["--boot", "--root", root_sw], env_sw)
check(rc == 0 and not os.path.exists(f(root_sw, plan.NVIDIA_SLEEP_MODPROBE))
      and os.path.isfile(f(root_sw, plan.XCONF))
      and os.path.isfile(f(root_sw, boot.SKEL_CONFIG + "/environment.d/60-nfua-hwsetup-igpu.conf")),
      "in-place switch nvidia -> nouveau: removes managed nvidia-sleep, adds xconf + DRI_PRIME", out)


# ---------------------------------------------------------------- 5. Harness / automation / privilege gates
d, root, env = setup("gates", "older-hybrid-laptop")
real_env = env_for(d)  # no NFUA_HWSETUP_ROOT, has NFUA_COMMON_INSTALL_FENCE
for k, v in (("CLAUDE_X", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x"), ("NFUA_HARNESS", "1")):
    rc, out = run(["--boot"], dict(real_env, **{k: v}))
    check(rc == 2 and ("--dry-run" in out or "test harness" in out),
          "--boot without --root refused under %s" % k, (rc, out))
check(boot.write_problem("/", env={}, euid=1000) is not None
      and "must run as root" in boot.write_problem("/", env={}, euid=1000),
      "--boot without --root refused for non-root euid")
rc, out = run(["--boot", "--dry-run"], dict(real_env, CLAUDE_X="1"))
check(rc == 0, "--boot --dry-run allowed from automation session", out)
for bad in ("relative/dir", os.path.join(D, "missing-dir")):
    rc, out = run(["--boot", "--root", bad], env)
    check(rc == 2, "--boot refuses invalid --root %s" % bad, out)


# ---------------------------------------------------------------- 6. End-to-end nfua-gpu-firstboot wiring on hybrid laptop
d, root, env = setup("e2e-fb", "older-hybrid-laptop")
fakesys.w(f(root, "usr/bin/gpu-manager"), "#!/bin/sh\necho \"$*\" >> '%s/gm-calls'\nexit 0" % root)
os.chmod(f(root, "usr/bin/gpu-manager"), 0o755)
p = subprocess.run(["sh", SCRIPT, "--root", root], env={"PATH": "/usr/bin:/bin"},
                   capture_output=True, text=True, timeout=60)
check(p.returncode == 0
      and os.path.isfile(f(root, "var/lib/nfua-hwsetup/gpu-fingerprint"))
      and os.path.isfile(f(root, plan.XCONF))
      and os.path.isfile(f(root, plan.BRIDGE_RULE))
      and read(f(root, "/sys/bus/pci/devices/0000:00:01.0/power/control")) == "auto\n"
      and os.path.isfile(f(root, plan.SYSCTL))
      and os.path.isfile(f(root, plan.DISPATCHER))
      and os.path.isfile(f(root, boot.SKEL_CONFIG + "/chromium-flags.conf"))
      and os.path.isfile(f(root, boot.SKEL_CONFIG + "/electron-flags.conf"))
      and os.path.isfile(f(root, boot.SKEL_CONFIG + "/environment.d/60-nfua-hwsetup-igpu.conf")),
      "nfua-gpu-firstboot --root applies gpu-manager + ALL laptop quirks in one boot pass", p.stdout + p.stderr)

# Second boot (cards unchanged): idempotent, gpu-manager not run again
p2 = subprocess.run(["sh", SCRIPT, "--root", root], env={"PATH": "/usr/bin:/bin"},
                    capture_output=True, text=True, timeout=60)
gm_lines = (read(f(root, "gm-calls")) or "").splitlines()
check(p2.returncode == 0 and "unchanged" in (p2.stdout + p2.stderr) and len(gm_lines) == 1,
      "nfua-gpu-firstboot second boot: gpu-manager stays once, quirks stay current", p2.stdout + p2.stderr)

check(read(os.path.join(D, "sudo-called")) is None, "boot tests never call sudo")

raise SystemExit(summary())
