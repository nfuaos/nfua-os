"""Detection and plans on stand-in sysfs trees: which computers count as hybrid laptops, which parts each
plans, and that detection never reads PCI config space or a sleeping card's device files."""
import builtins
import os

from common import check, summary, workdir
import fakesys

from nfua_hwsetup import detect, plan

D = workdir("detect")


def load(profile, **kw):
    root = fakesys.build(D, profile, **kw)
    env = {"NFUA_SYSROOT": root}
    h = detect.hybrid(env)
    n = detect.nics(env, run_ip=lambda: None)
    return root, env, h, n, {p["id"]: p for p in plan.system_plan(h, n) + [plan.user_plan(h)]}


# ---------------------------------------------------------------- this PC (stand-in)
root, env, h, n, P = load("this-pc")
check(h["verdict"] == "none", "this PC: not a hybrid laptop", h["reason"])
check("one graphics processor" in h["reason"] and "nvidia" in h["reason"], "this PC: the reason names the one GPU",
      h["reason"])
for pid in ("xconf", "bridge", "igpu-apps"):
    check(not P[pid]["install"] and not P[pid]["files"] and not P[pid]["attrs"] and not P[pid]["after"],
          "this PC: %s plans nothing" % pid, P[pid])
check(n["count"] == 2 and [x["name"] for x in n["physical"]] == ["enp42s0", "enp5s0"],
      "this PC: two physical network interfaces, the tunnel and lo not counted", n)
check(n["virtual"] == ["tun0"], "this PC: the tunnel is listed as virtual", n["virtual"])
check(P["route"]["install"], "this PC: the route part plans (two physical interfaces)", P["route"]["why"])

# ---------------------------------------------------------------- the audit's older hybrid laptop
root, env, h, n, P = load("older-hybrid-laptop")
check(h["verdict"] == "hybrid", "older laptop: hybrid", h["reason"])
check(h["igpu"]["card"] == "card1" and h["igpu"]["driver"] == "i915" and h["igpu"]["panel"] == ["LVDS-1"],
      "older laptop: the i915 card drives the LVDS panel", h["igpu"])
check([d["card"] for d in h["dgpus"]] == ["card0"] and h["dgpus"][0]["power"] == "error",
      "older laptop: card0 is the discrete GPU, runtime state error", h["dgpus"])
b = h["dgpus"][0]["bridge"]
check(b and b["slot"] == "0000:00:01.0" and b["bridge"] and b["power_control"] == "on",
      "older laptop: the port above the discrete GPU is 0000:00:01.0, power/control on", b)
check(P["xconf"]["install"] and P["xconf"]["files"][0][0] == plan.XCONF, "older laptop: X config planned")
x = P["xconf"]["files"][0][1].decode()
check('Section "ServerFlags"' in x and 'Option "AutoAddGPU" "off"' in x and "EndSection" in x,
      "older laptop: the X config turns AutoAddGPU off", x)
check("DRI_PRIME=1" in x and "outputs wired to the discrete GPU" in x, "the X config explains what still works", x)
check(any("error" in t for t in P["xconf"]["notes"]), "older laptop: the plan says the dGPU is in state error")
r = P["bridge"]["files"][0][1].decode()
check('KERNEL=="0000:00:01.0"' in r and 'ATTR{power/control}="auto"' in r and 'SUBSYSTEM=="pci"' in r
      and 'ATTR{vendor}=="0x8086"' in r and 'ATTR{device}=="0x0151"' in r,
      "older laptop: the udev rule sets the port (matched by address and ids) to auto", r)
check(P["bridge"]["attrs"] == {"/sys/bus/pci/devices/0000:00:01.0/power/control": "auto"},
      "older laptop: the port is set to auto now as well", P["bridge"]["attrs"])
check(P["igpu-apps"]["install"] and P["igpu-apps"]["igpu"] == {
    "slot": "0000:00:02.0", "render": "/dev/dri/renderD129", "tag": "pci-0000_00_02_0"},
    "older laptop: the user part targets the integrated GPU's renderD129 (the discrete one is renderD128)",
    P["igpu-apps"].get("igpu"))
check(P["route"]["install"] and [f for f, _d, _m in P["route"]["files"]] == [plan.SYSCTL, plan.DISPATCHER],
      "older laptop: cable + wireless: sysctl + dispatcher planned")
s = P["route"]["files"][0][1].decode()
check("net.ipv4.conf.all.arp_ignore = 1" in s and "net.ipv4.conf.all.arp_announce = 2" in s,
      "the sysctl file sets arp_ignore 1 and arp_announce 2", s)
check(P["route"]["files"][1][2] == 0o755, "the dispatcher script is installed executable")

# ---------------------------------------------------------------- other shapes
root, env, h, n, P = load("hybrid-nvidia-laptop")
check(h["verdict"] == "hybrid" and detect.is_nvidia_hybrid(h) and not P["xconf"]["install"]
      and "nvidia" in P["xconf"]["why"],
      "nvidia discrete GPU: no X config (its offload needs the GPU screen)", P["xconf"]["why"])
check(any("prime-run <program>" in t and "prime-run %command%" in t for t in P["xconf"]["notes"]),
      "nvidia discrete GPU: xconf plan recommends prime-run", P["xconf"]["notes"])
check(P["bridge"]["install"] and P["igpu-apps"]["install"], "nvidia discrete GPU: bridge rule + user part still planned")
check(any("prime-run %command%" in t for t in P["igpu-apps"]["notes"])
      and not any("DRI_PRIME=" in t for t in P["igpu-apps"]["notes"]),
      "nvidia discrete GPU: user plan recommends prime-run and avoids DRI_PRIME", P["igpu-apps"]["notes"])
check(not P["route"]["install"] and "1 physical" in P["route"]["why"], "one interface: no route part", P["route"]["why"])

root, env, h, n, P = load("hybrid-output-wired")
check(P["xconf"]["install"] and any("HDMI-A-2" in t for t in P["xconf"]["warnings"]),
      "an output wired to the discrete GPU: installed with a warning naming it", P["xconf"]["warnings"])
root, env, h, n, P = load("hybrid-output-in-use")
check(not P["xconf"]["install"] and "HDMI-A-2" in P["xconf"]["why"],
      "a screen on the discrete GPU's output now: no X config", P["xconf"]["why"])
root, env, h, n, P = load("hybrid-asleep-output")
check(P["xconf"]["install"] and h["dgpus"][0]["outputs_in_use"] == [],
      "a sleeping discrete GPU drives nothing (its connector is not read)")

root, env, h, n, P = load("apu-dgpu-laptop")
check(h["verdict"] == "hybrid" and h["igpu"]["slot"] == "0000:05:00.0" and h["dgpus"][0]["slot"] == "0000:03:00.0",
      "APU + discrete amdgpu: the panel card is the integrated one", h["reason"])
check(P["xconf"]["install"] and P["bridge"]["install"], "APU + discrete amdgpu: X config + bridge rule")

root, env, h, n, P = load("bridge-auto")
check(not P["bridge"]["install"] and "already" in P["bridge"]["why"], "the port is already auto: no rule",
      P["bridge"]["why"])
root, env, h, n, P = load("desktop-igpu-dgpu")
check(h["verdict"] == "none" and "panel" in h["reason"], "a desktop with iGPU + dGPU (no panel): nothing", h["reason"])
root, env, h, n, P = load("panel-no-battery")
check(h["verdict"] == "none" and "not a laptop" in h["reason"], "a panel but no laptop evidence: nothing", h["reason"])
check(detect.laptop({"NFUA_SYSROOT": root})["batteries"] == [], "a wireless mouse's battery is not a system battery")
root, env, h, n, P = load("one-nic-laptop")
check(not P["route"]["install"], "a laptop with one interface: no route part")
check(detect.pci_tag("0000:00:02.0") == "pci-0000_00_02_0", "the DRI_PRIME form of a PCI address")

# ---------------------------------------------------------------- wake-free reads
for profile in ("older-hybrid-laptop", "hybrid-asleep-output"):
    base = os.path.join(D, "spy-" + profile)
    os.makedirs(base)
    root = fakesys.build(base, profile)
    opened = []
    real_open = builtins.open

    def spy(p, *a, **k):
        opened.append(os.path.realpath(p) if isinstance(p, str) else p)
        return real_open(p, *a, **k)
    builtins.open = spy
    try:
        h = detect.hybrid({"NFUA_SYSROOT": root})
        plan.system_plan(h, detect.nics({"NFUA_SYSROOT": root}, run_ip=lambda: None))
    finally:
        builtins.open = real_open
    dg = os.path.realpath(os.path.join(root, "sys/bus/pci/devices/0000:01:00.0"))
    check(not [p for p in opened if isinstance(p, str) and p.endswith("/config")],
          "%s: PCI config space is never read" % profile, [p for p in opened if str(p).endswith("/config")])
    asleep_reads = [os.path.relpath(p, dg) for p in opened if isinstance(p, str) and p.startswith(dg + "/")]
    allowed = {"power/runtime_status", "vendor", "uevent", "device", "boot_vga"}
    check("power/runtime_status" in asleep_reads, "%s: the read spy sees the card's files" % profile, asleep_reads)
    check(set(asleep_reads) <= allowed, "%s: the sleeping discrete GPU: only wake-free files read" % profile,
          sorted(set(asleep_reads) - allowed))
    conn = [p for p in opened if isinstance(p, str) and "/card1-" in p and profile == "hybrid-asleep-output"]
    check(not conn, "%s: no connector file of the sleeping card is read" % profile, conn)

# ---------------------------------------------------------------- the library's helpers (0.2.37), no app-side copies
from nfua_common import gpu  # noqa: E402
check(not hasattr(detect, "connectors") and not hasattr(detect, "pci_parent") and not hasattr(detect, "PCI_ADDR"),
      "detect.py has no own connectors() / pci_parent() any more (nfua_common.gpu 0.2.37 has them)")
os.makedirs(os.path.join(D, "lib"))
root = fakesys.build(os.path.join(D, "lib"), "older-hybrid-laptop")
seen = {"connectors": 0, "pci_parent": 0}
orig = gpu.connectors, gpu.pci_parent


def count(name, fn):
    def wrap(*a, **k):
        seen[name] += 1
        return fn(*a, **k)
    return wrap


gpu.connectors, gpu.pci_parent = count("connectors", orig[0]), count("pci_parent", orig[1])
try:
    h = detect.hybrid({"NFUA_SYSROOT": root})
finally:
    gpu.connectors, gpu.pci_parent = orig
check(seen["connectors"] > 0 and seen["pci_parent"] == 1, "the verdict uses gpu.connectors and gpu.pci_parent", seen)
check(h["dgpus"][0]["bridge"] == gpu.pci_parent({"NFUA_GPU_ROOT": root}, "0000:01:00.0") and
      h["dgpus"][0]["bridge"]["slot"] == "0000:00:01.0" and h["igpu"]["panel"] == ["LVDS-1"],
      "same answers as before: the port above the discrete GPU, the LVDS panel", h["dgpus"][0]["bridge"])
check(sorted(gpu.connectors({"NFUA_GPU_ROOT": root}, "card1")) == [("DP-1", "DP"), ("HDMI-A-1", "HDMI-A"),
                                                                   ("LVDS-1", "LVDS"), ("VGA-1", "VGA")],
      "gpu.connectors: names and types from the folder listing")

raise SystemExit(summary())
