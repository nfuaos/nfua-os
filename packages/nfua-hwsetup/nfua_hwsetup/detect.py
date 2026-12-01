"""What hardware this computer has, read only and wake-free (standard library + nfua_common.gpu).

Every path is read under $NFUA_SYSROOT (default "/"), so the tests run on fake sysfs trees. Nothing here
opens a device node, reads PCI config space or reads a sleeping card's device files: the card list comes
from nfua_common.gpu.cards() (power/runtime_status first), connector names from the sys/class/drm folder
listing (nfua_common.gpu.connectors, 0.2.37), a connector's "enabled" file only while its card is awake,
and the bridge's class, ids and power/control file (nfua_common.gpu.pci_parent, 0.2.37: power-management
attributes, no device access).

    h = hybrid()        # the graphics verdict: {"verdict": "hybrid" | "none", "reason", "igpu", "dgpus", ...}
    n = nics()          # the network interfaces: {"physical": [...], "count", "ip_brief", ...}
"""
import os
import re
import subprocess

from nfua_common import gpu

PANEL_TYPES = ("eDP", "LVDS", "DSI")               # connector types of a built-in panel
IGPU_DRIVERS = ("i915", "xe", "amdgpu")             # drivers an integrated GPU runs on (amdgpu = an APU)
DGPU_DRIVERS = ("amdgpu", "radeon", "nouveau", "nvidia")
MESA_DGPU_DRIVERS = ("amdgpu", "radeon", "nouveau")  # PRIME render offload through the render node (DRI_PRIME=1)
LAPTOP_CHASSIS = {8: "portable", 9: "laptop", 10: "notebook", 11: "hand held", 14: "sub notebook",
                  30: "tablet", 31: "convertible", 32: "detachable"}


def sysroot(env=None):
    env = os.environ if env is None else env
    return env.get("NFUA_SYSROOT") or "/"


def sp(env, *parts):
    return os.path.join(sysroot(env), *[p.lstrip("/") for p in parts])


def read(p):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


# ------------------------------------------------------------------------------ graphics
def output_in_use(env, c, name):
    """True when connector NAME of card C drives a screen now. Read only while the card is awake (the
    connector's cached "enabled" state, no probe); a sleeping card drives nothing."""
    if gpu.asleep(c):
        return False
    return read(os.path.join(sp(env, "sys/class/drm"), "%s-%s" % (c["card"], name), "enabled")) == "enabled"


def laptop(env=None):
    """The laptop evidence: the DMI chassis type and the system batteries (not a mouse's: scope Device)."""
    try:
        chassis = int(read(sp(env, "sys/class/dmi/id/chassis_type")) or "")
    except ValueError:
        chassis = None
    bats = []
    base = sp(env, "sys/class/power_supply")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(base, n)
        if read(os.path.join(d, "type")) == "Battery" and read(os.path.join(d, "scope")) != "Device":
            bats.append(n)
    return {"chassis": chassis, "chassis_name": LAPTOP_CHASSIS.get(chassis), "batteries": bats,
            "laptop": chassis in LAPTOP_CHASSIS or bool(bats)}


def _card(c, env=None):
    out = {k: c.get(k) for k in ("card", "driver", "vendor", "vendor_id", "device_id", "slot", "render",
                                 "boot_vga", "power", "state")}
    out["render_present"] = render_present(env, c.get("render"))
    return out


def render_present(env, node):
    """True when the render node (/dev/dri/renderD<N>, named from the card's sysfs drm folder) exists under
    the sysroot: a test's /dev/dri stand-in, the real device file otherwise. Only its name is looked up
    (os.path.exists: the device is never opened, nothing is woken)."""
    return bool(node) and node.startswith("/dev/dri/renderD") and os.path.exists(sp(env, node))


def hybrid(env=None):
    """The graphics verdict. "hybrid" = an integrated GPU (i915 / xe / amdgpu) drives a built-in panel
    (eDP / LVDS / DSI) and at least one more real GPU (amdgpu / radeon / nouveau / nvidia) is the
    discrete one, on a computer with laptop evidence (chassis type or a system battery). Anything else
    is "none" with the reason."""
    env = os.environ if env is None else env
    genv = dict(env)
    genv["NFUA_GPU_ROOT"] = sysroot(env)
    cs = gpu.cards(genv)
    real = gpu.real_gpus(cs)
    lap = laptop(env)
    out = {"verdict": "none", "reason": "", "family": gpu.driver_family(cs), "laptop": lap,
           "cards": [dict(_card(c, env), real_gpu=c["real_gpu"], connectors=[n for n, _t in gpu.connectors(genv, c["card"])])
                     for c in cs],
           "igpu": None, "dgpus": []}
    desc = ", ".join("%s on %s" % (c["card"], c["driver"] or "no driver") for c in real) or "none"
    if len(real) < 2:
        out["reason"] = ("one graphics processor (%s): not a hybrid laptop, nothing to do" % desc if real
                         else "no graphics processor found: nothing to do")
        return out
    panel = [c for c in real if c["driver"] in IGPU_DRIVERS
             and any(t in PANEL_TYPES for _n, t in gpu.connectors(genv, c["card"]))]
    if not panel:
        out["reason"] = ("%d graphics processors (%s) but none drives a built-in panel (eDP / LVDS / DSI): "
                         "not a hybrid laptop, nothing to do" % (len(real), desc))
        return out
    ig = panel[0]
    dg = [c for c in real if c is not ig and c["driver"] in DGPU_DRIVERS]
    if not dg:
        out["reason"] = "the second graphics processor is on no discrete-GPU driver (%s): nothing to do" % desc
        return out
    if not lap["laptop"]:
        out["reason"] = ("an integrated GPU drives a built-in panel next to a discrete one, but this is not a "
                         "laptop (chassis type %s, no battery): nothing to do" % lap["chassis"])
        return out
    out["verdict"] = "hybrid"
    out["igpu"] = dict(_card(ig, env), panel=[n for n, t in gpu.connectors(genv, ig["card"]) if t in PANEL_TYPES])
    for c in dg:
        conns = [n for n, _t in gpu.connectors(genv, c["card"])]
        out["dgpus"].append(dict(_card(c, env), outputs=conns,
                                 outputs_in_use=[n for n in conns if output_in_use(env, c, n)],
                                 offload="render node (DRI_PRIME=1)" if c["driver"] in MESA_DGPU_DRIVERS
                                 else "PRIME render offload (prime-run <program>)",
                                 bridge=gpu.pci_parent(genv, c["slot"])))
    out["reason"] = "hybrid laptop: %s on %s drives the panel (%s), discrete %s" % (
        ig["card"], ig["driver"], ", ".join(out["igpu"]["panel"]),
        ", ".join("%s on %s" % (c["card"], c["driver"]) for c in dg))
    return out


def is_nvidia_hybrid(h):
    """True when H is a hybrid laptop with at least one discrete GPU not on a Mesa PRIME driver."""
    return h.get("verdict") == "hybrid" and any(
        d.get("driver") not in MESA_DGPU_DRIVERS for d in h.get("dgpus", []))


def pci_tag(slot):
    """0000:00:02.0 -> pci-0000_00_02_0 (the form DRI_PRIME takes to name one GPU)."""
    return "pci-" + re.sub(r"[:.]", "_", slot or "")


def render_by_path(slot):
    """The render node's stable name (udev): /dev/dri/by-path/pci-0000:00:02.0-render."""
    return "/dev/dri/by-path/pci-%s-render" % slot


# ------------------------------------------------------------------------------ network
def nics(env=None, run_ip=None):
    """The network interfaces from sys/class/net: physical = has a device (not lo, a tunnel, a bridge, a
    VPN); kind ethernet / wireless / other; operstate. ip_brief = `ip -br link` (read only), only on the
    real system (sysroot "/") or through RUN_IP (tests)."""
    base = sp(env, "sys/class/net")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    phys, virt = [], []
    for n in names:
        d = os.path.join(base, n)
        if n == "lo":
            continue
        if not os.path.exists(os.path.join(d, "device")):
            virt.append(n)
            continue
        wireless = os.path.exists(os.path.join(d, "wireless")) or os.path.exists(os.path.join(d, "phy80211"))
        kind = "wireless" if wireless else ("ethernet" if read(os.path.join(d, "type")) == "1" else "other")
        phys.append({"name": n, "kind": kind, "operstate": read(os.path.join(d, "operstate")) or "unknown"})
    brief = None
    if run_ip is not None:
        brief = run_ip()
    elif sysroot(env) == "/":
        try:
            r = subprocess.run(["ip", "-br", "link"], capture_output=True, text=True, timeout=5)
            brief = r.stdout.strip() if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            brief = None
    try:
        wifi_phys = sorted(os.listdir(sp(env, "sys/class/ieee80211")))
    except OSError:
        wifi_phys = []
    return {"physical": phys, "virtual": virt, "count": len(phys), "ip_brief": brief, "wifi_phys": wifi_phys,
            "networkmanager": os.path.isdir(sp(env, "etc/NetworkManager")),
            "sysctl": {k: read(sp(env, "proc/sys/net/ipv4/conf/all", k)) for k in ("arp_ignore", "arp_announce")}}
