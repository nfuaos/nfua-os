"""Stand-in sysfs / proc trees shaped like the real ones (device folders under sys/devices with relative
symlinks from sys/bus/pci/devices and sys/class/drm/cardN/device), built in a test's own folder.

    root = build(tmp, "this-pc")      # then NFUA_SYSROOT=root

Profiles:
  this-pc               this desktop: one discrete GPU on the nvidia driver (card1, 0000:2b:00.0 behind the
                        port 0000:00:03.1), four outputs, chassis 3 (desktop), no battery, two Ethernet ports
                        (one up, one without carrier), a VPN tunnel
  older-hybrid-laptop   the audit's older laptop: card0 = discrete amdgpu 0000:01:00.0 (runtime "error", no
                        outputs) behind 0000:00:01.0 ("on"), card1 = integrated i915 0000:00:02.0 with LVDS-1
                        (renderD129), chassis 10, BAT0, Ethernet + wireless both up
  hybrid-nvidia-laptop  i915 eDP + discrete on the nvidia driver, one wireless interface
  hybrid-output-wired   i915 eDP + discrete amdgpu with an HDMI output (not in use)
  hybrid-output-in-use  the same, a screen connected to the discrete GPU's HDMI output now
  hybrid-asleep-output  the same, the discrete GPU asleep (its connector is never read)
  apu-dgpu-laptop       an APU on amdgpu with eDP + a discrete amdgpu, one Ethernet port
  bridge-auto           older-hybrid-laptop with the port already "auto"
  desktop-igpu-dgpu     i915 with HDMI only + a discrete amdgpu, chassis 3: not a laptop
  panel-no-battery      i915 eDP + discrete amdgpu, chassis 3, no battery (an all-in-one desktop)
  one-nic-laptop        older-hybrid-laptop with only the wireless interface
  igpu-amd-asleep       i915 eDP (card1, renderD129, awake) + a discrete amdgpu that registered first (card0,
                        renderD128) and sleeps (runtime "suspended"): the browser's default render node is the
                        sleeping GPU's
  igpu-nvidia-asleep    the same with the discrete GPU on the nvidia driver, asleep
  intel-only-laptop     one i915 with eDP, a battery: no hybrid, video decoding only
  amd-desktop           one amdgpu desktop card: no hybrid, video decoding only
Every card gets its /dev/dri/cardN + renderDN stand-ins (plain files) unless build(..., dev_nodes=False).
"""
import os

PROFILES = ("this-pc", "older-hybrid-laptop", "hybrid-nvidia-laptop", "hybrid-output-wired", "hybrid-output-in-use",
            "hybrid-asleep-output", "apu-dgpu-laptop", "bridge-auto", "desktop-igpu-dgpu", "panel-no-battery",
            "one-nic-laptop", "igpu-amd-asleep", "igpu-nvidia-asleep", "intel-only-laptop", "amd-desktop")
DEV_NODES = [True]


def w(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(str(text) + "\n")


def _link(target, link):
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink(os.path.relpath(target, os.path.dirname(link)), link)


def pci_dev(root, parents, slot, vendor, device, cls, control="on", runtime="active"):
    """A PCI device folder below its upstream ports (PARENTS, root bus first) + its bus link."""
    d = os.path.join(root, "sys/devices/pci0000:00", *parents, slot)
    for k, v in (("vendor", vendor), ("device", device), ("class", cls)):
        w(os.path.join(d, k), v)
    if control is not None:
        w(os.path.join(d, "power/control"), control)
    if runtime is not None:
        w(os.path.join(d, "power/runtime_status"), runtime)
    for i in range(len(parents) + 1):
        s = (list(parents) + [slot])[i]
        link = os.path.join(root, "sys/bus/pci/devices", s)
        if not os.path.lexists(link):
            _link(os.path.join(root, "sys/devices/pci0000:00", *(list(parents) + [slot])[:i + 1]), link)
    return d


def bridge(root, slot, control="on", vendor="0x8086", device="0x0151"):
    return pci_dev(root, [], slot, vendor, device, "0x060400", control=control)


def card(root, index, parents, slot, vendor, device, driver, boot_vga, render, outputs=(), runtime="active",
         in_use=(), product=None):
    d = pci_dev(root, parents, slot, vendor, device, "0x030000", control="auto", runtime=runtime)
    w(os.path.join(d, "uevent"), "DRIVER=%s\nPCI_SLOT_NAME=%s" % (driver, slot))
    w(os.path.join(d, "boot_vga"), "1" if boot_vga else "0")
    drv = os.path.join(root, "sys/bus/pci/drivers", driver)
    os.makedirs(drv, exist_ok=True)
    _link(drv, os.path.join(d, "driver"))
    os.makedirs(os.path.join(d, "drm", "renderD%d" % render), exist_ok=True)
    os.makedirs(os.path.join(d, "drm", "card%d" % index), exist_ok=True)
    if product:
        w(os.path.join(d, "product_name"), product)
    w(os.path.join(d, "config"), "PCI config space: reading it wakes the device")
    cd = os.path.join(root, "sys/class/drm/card%d" % index)
    os.makedirs(cd, exist_ok=True)
    _link(d, os.path.join(cd, "device"))
    os.makedirs(os.path.join(root, "sys/class/drm/renderD%d" % render), exist_ok=True)
    if DEV_NODES[0]:
        w(os.path.join(root, "dev/dri/renderD%d" % render), "stand-in render node")
        w(os.path.join(root, "dev/dri/card%d" % index), "stand-in card node")
    for o in outputs:
        c = os.path.join(root, "sys/class/drm/card%d-%s" % (index, o))
        w(os.path.join(c, "enabled"), "enabled" if o in in_use else "disabled")
        w(os.path.join(c, "status"), "connected" if o in in_use else "disconnected")
    return d


def nic(root, name, kind="ethernet", operstate="up", physical=True):
    d = os.path.join(root, "sys/class/net", name)
    w(os.path.join(d, "type"), "1" if kind in ("ethernet", "wireless") else "65534")
    w(os.path.join(d, "operstate"), operstate)
    if physical:
        os.makedirs(os.path.join(d, "device"), exist_ok=True)
    if kind == "wireless":
        os.makedirs(os.path.join(d, "wireless"), exist_ok=True)


def machine(root, chassis, batteries=()):
    w(os.path.join(root, "sys/class/dmi/id/chassis_type"), chassis)
    for b in batteries:
        w(os.path.join(root, "sys/class/power_supply", b, "type"), "Battery")
        w(os.path.join(root, "sys/class/power_supply", b, "scope"), "System")
    w(os.path.join(root, "sys/class/power_supply/mouse_battery_0/type"), "Battery")      # a wireless mouse's
    w(os.path.join(root, "sys/class/power_supply/mouse_battery_0/scope"), "Device")
    w(os.path.join(root, "sys/class/power_supply/AC/type"), "Mains")


def common(root, ignore="0", announce="0"):
    w(os.path.join(root, "proc/sys/net/ipv4/conf/all/arp_ignore"), ignore)
    w(os.path.join(root, "proc/sys/net/ipv4/conf/all/arp_announce"), announce)
    os.makedirs(os.path.join(root, "etc/NetworkManager/dispatcher.d"), exist_ok=True)
    os.makedirs(os.path.join(root, "etc/X11/xorg.conf.d"), exist_ok=True)
    os.makedirs(os.path.join(root, "etc/udev/rules.d"), exist_ok=True)
    os.makedirs(os.path.join(root, "etc/sysctl.d"), exist_ok=True)
    nic(root, "lo", "loopback", "unknown", physical=False)


def _intel_panel(root, render=128, panel="eDP-1", index=0):
    card(root, index, [], "0000:00:02.0", "0x8086", "0x46a6", "i915", True, render, outputs=(panel, "HDMI-A-1"))


def _amd_dgpu(root, index=1, render=129, outputs=(), in_use=(), runtime="active", control="on"):
    bridge(root, "0000:00:01.0", control=control)
    card(root, index, ["0000:00:01.0"], "0000:01:00.0", "0x1002", "0x6660", "amdgpu", False, render,
         outputs=outputs, in_use=in_use, runtime=runtime, product="Stand-in discrete GPU")


def build(base, profile, **kw):
    if profile not in PROFILES:
        raise ValueError(profile)
    root = os.path.join(base, profile)
    os.makedirs(root, exist_ok=False)
    DEV_NODES[0] = kw.get("dev_nodes", True)
    common(root)
    if profile == "this-pc":
        bridge(root, "0000:00:03.1", control="on", vendor="0x1022", device="0x1483")
        card(root, 1, ["0000:00:03.1"], "0000:2b:00.0", "0x10de", "0x2782", "nvidia", True, 128,
             outputs=("DP-1", "DP-2", "DP-3", "HDMI-A-1"), in_use=("HDMI-A-1",))
        w(os.path.join(root, "proc/driver/nvidia/gpus/0000:2b:00.0/information"), "Model: stand-in")
        machine(root, 3)
        nic(root, "enp42s0", "ethernet", "up")
        nic(root, "enp5s0", "ethernet", "down")
        nic(root, "tun0", "tunnel", "unknown", physical=False)
    elif profile in ("older-hybrid-laptop", "bridge-auto", "one-nic-laptop"):
        _amd_dgpu(root, index=0, render=kw.get("dgpu_render", 128), runtime="error",
                  control="auto" if profile == "bridge-auto" else "on")
        card(root, 1, [], "0000:00:02.0", "0x8086", "0x0166", "i915", True, kw.get("igpu_render", 129),
             outputs=("LVDS-1", "HDMI-A-1", "VGA-1", "DP-1"), in_use=("LVDS-1",))
        machine(root, 10, ["BAT0"])
        if profile != "one-nic-laptop":
            nic(root, "eno1", "ethernet", "up")
        nic(root, "wlo1", "wireless", "up")
    elif profile == "hybrid-nvidia-laptop":
        _intel_panel(root)
        bridge(root, "0000:00:01.0")
        card(root, 1, ["0000:00:01.0"], "0000:01:00.0", "0x10de", "0x25a0", "nvidia", False, 129)
        machine(root, 10, ["BAT0"])
        nic(root, "wlp0s20f3", "wireless", "up")
    elif profile in ("hybrid-output-wired", "hybrid-output-in-use", "hybrid-asleep-output"):
        _intel_panel(root)
        _amd_dgpu(root, outputs=("HDMI-A-2",), in_use=("HDMI-A-2",) if profile != "hybrid-output-wired" else (),
                  runtime="suspended" if profile == "hybrid-asleep-output" else "active")
        machine(root, 10, ["BAT1"])
        nic(root, "wlan0", "wireless", "up")
    elif profile == "apu-dgpu-laptop":
        card(root, 0, ["0000:00:08.1"], "0000:05:00.0", "0x1002", "0x1681", "amdgpu", True, 128, outputs=("eDP-1",))
        bridge(root, "0000:00:01.1", vendor="0x1022", device="0x1633")
        card(root, 1, ["0000:00:01.1"], "0000:03:00.0", "0x1002", "0x73df", "amdgpu", False, 129)
        machine(root, 31, ["BAT0"])
        nic(root, "eth0", "ethernet", "up")
    elif profile == "desktop-igpu-dgpu":
        card(root, 0, [], "0000:00:02.0", "0x8086", "0x4680", "i915", True, 128, outputs=("HDMI-A-1", "DP-1"))
        _amd_dgpu(root, outputs=("DP-2",))
        machine(root, 3)
        nic(root, "eth0", "ethernet", "up")
    elif profile in ("igpu-amd-asleep", "igpu-nvidia-asleep"):
        bridge(root, "0000:00:01.0")
        if profile == "igpu-amd-asleep":
            card(root, 0, ["0000:00:01.0"], "0000:01:00.0", "0x1002", "0x7480", "amdgpu", False, 128,
                 outputs=("HDMI-A-2",), runtime="suspended", product="Stand-in discrete GPU")
        else:
            card(root, 0, ["0000:00:01.0"], "0000:01:00.0", "0x10de", "0x28e0", "nvidia", False, 128,
                 runtime="suspended")
        card(root, 1, [], "0000:00:02.0", "0x8086", "0xa7a0", "i915", True, 129, outputs=("eDP-1", "HDMI-A-1"),
             in_use=("eDP-1",))
        machine(root, 10, ["BAT0"])
        nic(root, "wlp0s20f3", "wireless", "up")
    elif profile == "intel-only-laptop":
        _intel_panel(root)
        machine(root, 10, ["BAT0"])
        nic(root, "wlp0s20f3", "wireless", "up")
    elif profile == "amd-desktop":
        bridge(root, "0000:00:01.1", vendor="0x1022", device="0x1633")
        card(root, 0, ["0000:00:01.1"], "0000:03:00.0", "0x1002", "0x73df", "amdgpu", True, 128,
             outputs=("DP-1", "HDMI-A-1"), in_use=("DP-1",))
        machine(root, 3)
        nic(root, "eth0", "ethernet", "up")
    elif profile == "panel-no-battery":
        _intel_panel(root)
        _amd_dgpu(root)
        machine(root, 3)
        nic(root, "eth0", "ethernet", "up")
    return root


def tree(root):
    """{relative path: bytes or link target} of everything under ROOT (to prove nothing changed)."""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = "link:" + os.readlink(p)
            elif os.path.isfile(p):
                with open(p, "rb") as f:
                    out[rel] = f.read()
            else:
                out[rel] = "dir"
    return out
