"""Stand-in GPU trees for tests (0.2.10; the GPU sweep's spec): build one under a test's own folder
and point `$NFUA_GPU_ROOT` at it.

    from nfua_common.testing import gpu as fake
    root = fake.build(tmpdir, "hybrid-intel-nvidia")
    fake.fdinfo(root, 4242, "0000:01:00.0", driver="nvidia", engines={"gfx": 5_000_000})
    fake.environ(root, 4242, DRI_PRIME="1")
    os.environ["NFUA_GPU_ROOT"] = root

Profiles: nvidia, amd, intel-i915, intel-xe, hybrid-intel-nvidia, hybrid-amd-nvidia,
hybrid-amd-amd, none, virtio, partial, stale-nvidiactl (0.2.32: an Intel laptop with a static
/dev/nvidiactl and no NVIDIA card), hybrid-intel-amd-asleep (0.2.32: the AMD dGPU's
runtime_status is "suspended"; `card(..., runtime=)` sets any status), bmc-nvidia / dock-nvidia
(0.2.36: one NVIDIA card next to a server's management chip on ast / a USB dock on evdi, neither a
real GPU), nvidia-no-drm (0.2.36: a /proc/driver/nvidia/gpus entry without a DRM card, its PCI
device's power/runtime_status "active"; `pci_runtime(root, bus, status)` changes it). Numbers of an NVIDIA card come from the app's own NVML
fake; the tree only decides which cards exist.
"""
import os

PROFILES = ("nvidia", "amd", "intel-i915", "intel-xe", "hybrid-intel-nvidia", "hybrid-amd-nvidia",
            "hybrid-amd-amd", "none", "virtio", "partial", "stale-nvidiactl", "hybrid-intel-amd-asleep",
            "bmc-nvidia", "dock-nvidia", "nvidia-no-drm")


def _w(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(str(text) + "\n")


def card(root, index, vendor_id, driver, slot, boot_vga=False, device_id="0x0000", render=None, product=None, driver_link=True,
         runtime=None):
    """One cardN with its device folder; the driver as a symlink (driver_link) or only in uevent;
    RUNTIME = device/power/runtime_status ("active", "suspended", "error", ...; 0.2.32)."""
    dev = os.path.join(root, "sys/class/drm/card%d/device" % index)
    os.makedirs(dev, exist_ok=True)
    _w(os.path.join(dev, "vendor"), vendor_id)
    _w(os.path.join(dev, "device"), device_id)
    _w(os.path.join(dev, "uevent"), "DRIVER=%s\nPCI_SLOT_NAME=%s" % (driver, slot))
    _w(os.path.join(dev, "boot_vga"), "1" if boot_vga else "0")
    if driver_link:
        target = os.path.join(root, "sys/bus/pci/drivers", driver)
        os.makedirs(target, exist_ok=True)
        os.symlink(target, os.path.join(dev, "driver"))
    if render is not None:
        os.makedirs(os.path.join(dev, "drm", "renderD%d" % render), exist_ok=True)
    if product:
        _w(os.path.join(dev, "product_name"), product)
    if runtime is not None:
        _w(os.path.join(dev, "power", "runtime_status"), runtime)
    os.makedirs(os.path.join(root, "sys/class/drm/card%d-HDMI-A-1" % index), exist_ok=True)    # a connector: never a card
    return dev


def amd_numbers(dev, busy=37, vram=(2 * 1024 ** 3, 8 * 1024 ** 3), temp=55000, power=120000000, cap=200000000,
                pwm=128, rpm=1500, sclk=2100000000, mclk=1000000000):
    _w(os.path.join(dev, "gpu_busy_percent"), busy)
    _w(os.path.join(dev, "mem_info_vram_used"), vram[0])
    _w(os.path.join(dev, "mem_info_vram_total"), vram[1])
    _w(os.path.join(dev, "mem_info_gtt_used"), 1024 ** 2)
    _w(os.path.join(dev, "mem_info_gtt_total"), 4 * 1024 ** 3)
    h = os.path.join(dev, "hwmon", "hwmon3")
    for k, v in (("name", "amdgpu"), ("temp1_input", temp), ("power1_average", power), ("power1_cap", cap),
                 ("pwm1", pwm), ("fan1_input", rpm), ("freq1_input", sclk), ("freq2_input", mclk)):
        _w(os.path.join(h, k), v)


def build(base, profile):
    """A stand-in tree for PROFILE under BASE/<profile>; returns its root."""
    if profile not in PROFILES:
        raise ValueError("testing.gpu: unknown profile %r (%s)" % (profile, ", ".join(PROFILES)))
    root = os.path.join(base, profile)
    os.makedirs(os.path.join(root, "sys/class/drm"), exist_ok=True)
    os.makedirs(os.path.join(root, "proc"), exist_ok=True)
    os.makedirs(os.path.join(root, "dev"), exist_ok=True)
    nv = lambda i, slot, boot: card(root, i, "0x10de", "nvidia", slot, boot, "0x2782", 128 + i)  # noqa: E731
    if profile == "nvidia":
        nv(1, "0000:2b:00.0", True)
        _w(os.path.join(root, "dev/nvidiactl"), "")
        _w(os.path.join(root, "proc/driver/nvidia/gpus/0000:2b:00.0/information"), "Model: stand-in")
    elif profile == "amd":
        amd_numbers(card(root, 0, "0x1002", "amdgpu", "0000:03:00.0", True, "0x73bf", 128))
    elif profile == "intel-i915":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", True, "0x46a6", 128)
        for k, v in (("gt_act_freq_mhz", 1100), ("gt_cur_freq_mhz", 1150), ("gt_max_freq_mhz", 1400)):
            _w(os.path.join(root, "sys/class/drm/card0", k), v)
    elif profile == "intel-xe":
        dev = card(root, 0, "0x8086", "xe", "0000:03:00.0", True, "0xe20b", 128)
        for k, v in (("act_freq", 2000), ("cur_freq", 2050), ("max_freq", 2850)):
            _w(os.path.join(dev, "tile0/gt0/freq0", k), v)
        h = os.path.join(dev, "hwmon", "hwmon5")
        for k, v in (("name", "xe"), ("power1_max", 190000000), ("energy1_input", 1000000), ("temp1_input", 61000)):
            _w(os.path.join(h, k), v)
    elif profile == "hybrid-intel-nvidia":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", True, "0x46a6", 128)
        nv(1, "0000:01:00.0", False)
        _w(os.path.join(root, "dev/nvidiactl"), "")
    elif profile == "hybrid-amd-nvidia":
        amd_numbers(card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", True, "0x1681", 128))
        nv(1, "0000:01:00.0", False)
        _w(os.path.join(root, "dev/nvidiactl"), "")
    elif profile == "hybrid-amd-amd":
        amd_numbers(card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", True, "0x1681", 128), busy=5)
        amd_numbers(card(root, 1, "0x1002", "amdgpu", "0000:03:00.0", False, "0x73bf", 129), busy=80)
    elif profile == "stale-nvidiactl":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", True, "0x46a6", 128)
        _w(os.path.join(root, "dev/nvidiactl"), "")              # a static node, no NVIDIA card, no proc entry
    elif profile == "hybrid-intel-amd-asleep":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", True, "0x46a6", 128, runtime="active")
        dev = card(root, 1, "0x1002", "amdgpu", "0000:01:00.0", False, "0x6823", 129, product="Stand-in dGPU",
                   runtime="suspended")
        amd_numbers(dev)
        _w(os.path.join(dev, "current_link_speed"), "8.0 GT/s PCIe")
    elif profile == "bmc-nvidia":
        card(root, 0, "0x1a03", "ast", "0000:05:00.0", True, "0x2000")          # the desktop on the management chip
        nv(1, "0000:2b:00.0", False)
        _w(os.path.join(root, "proc/driver/nvidia/gpus/0000:2b:00.0/information"), "Model: stand-in")
    elif profile == "dock-nvidia":
        nv(0, "0000:2b:00.0", True)
        card(root, 1, "0x17e9", "evdi", "", False, "0x0000", driver_link=False)    # a USB dock: no PCI slot
    elif profile == "nvidia-no-drm":
        _w(os.path.join(root, "proc/driver/nvidia/gpus/0000:01:00.0/information"), "Model: stand-in")
        pci_runtime(root, "0000:01:00.0", "active")
    elif profile == "virtio":
        card(root, 0, "0x1af4", "virtio_gpu", "0000:00:01.0", True, "0x1050", 128)
    elif profile == "partial":
        card(root, 0, "0x1002", "amdgpu", "0000:03:00.0", True, driver_link=False)
    return root


def pci_runtime(root, bus, status):
    """sys/bus/pci/devices/BUS/power/runtime_status = STATUS (0.2.36; a card without a DRM card)."""
    _w(os.path.join(root, "sys/bus/pci/devices", bus, "power", "runtime_status"), status)


def fdinfo(root, pid, slot, driver="amdgpu", client=1, engines=None, cycles=None, vram_kib=None, fd=None, extra=""):
    """One fdinfo file of PID: engines {name: ns}, cycles {name: (cycles, total)}, vram in KiB."""
    d = os.path.join(root, "proc/%d/fdinfo" % pid)
    os.makedirs(d, exist_ok=True)
    n = fd if fd is not None else len(os.listdir(d)) + 3
    lines = ["pos:\t0", "drm-driver:\t%s" % driver, "drm-pdev:\t%s" % slot, "drm-client-id:\t%d" % client]
    lines += ["drm-engine-%s:\t%d ns" % (k, v) for k, v in (engines or {}).items()]
    for k, (c, t) in (cycles or {}).items():
        lines += ["drm-cycles-%s:\t%d" % (k, c), "drm-total-cycles-%s:\t%d" % (k, t)]
    if vram_kib is not None:
        lines.append("drm-memory-vram:\t%d KiB" % vram_kib)
    _w(os.path.join(d, str(n)), "\n".join(lines) + ("\n" + extra if extra else ""))


def environ(root, pid, **values):
    """/proc/PID/environ with VALUES."""
    p = os.path.join(root, "proc/%d/environ" % pid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b"\0".join(("%s=%s" % kv).encode() for kv in values.items()) + b"\0")
