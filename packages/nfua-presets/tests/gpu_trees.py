"""Fake sysfs / proc trees for the shared GPU stand-in layout ($NFUA_GPU_ROOT), built in a
test's own folder. Only WHICH cards exist and their vendor / driver matter to the presets.

    root = gpu_trees.make(FOLDER, "hybrid-intel-nvidia")   # returns the root for NFUA_GPU_ROOT
    gpu_trees.game(root, pid, slot=..., env={...})          # a running game's fdinfo / environ
"""
import os

NAMES = ("nvidia", "amd", "intel-i915", "intel-xe", "hybrid-intel-nvidia", "hybrid-amd-nvidia",
         "hybrid-amd-amd", "none", "virtio", "partial")
EXTRA = ("bmc-nvidia", "dock-amd")          # a plain display chip next to one real GPU (library 0.2.36)


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def card(root, n, vendor, driver, slot, boot_vga=None, extra=None, uevent_only=False):
    base = os.path.join(root, "sys/class/drm", "card%d" % n)
    dev = os.path.join(base, "device")
    os.makedirs(dev, exist_ok=True)
    _w(os.path.join(dev, "vendor"), vendor + "\n")
    drvdir = os.path.join(root, "sys/bus/pci/drivers", driver)
    os.makedirs(drvdir, exist_ok=True)
    if uevent_only:
        _w(os.path.join(dev, "uevent"), "DRIVER=%s\n" % driver)
    else:
        os.symlink(drvdir, os.path.join(dev, "driver"))
        _w(os.path.join(dev, "uevent"), "DRIVER=%s\nPCI_SLOT_NAME=%s\n" % (driver, slot))
    if boot_vga is not None:
        _w(os.path.join(dev, "boot_vga"), "%d\n" % boot_vga)
    for rel, text in (extra or {}).items():
        _w(os.path.join(base, rel), text)
    # connectors and render nodes that detection must skip
    os.makedirs(os.path.join(root, "sys/class/drm", "card%d-DP-1" % n), exist_ok=True)
    os.makedirs(os.path.join(root, "sys/class/drm", "renderD%d" % (128 + n)), exist_ok=True)


AMD_FULL = {"device/gpu_busy_percent": "12\n", "device/mem_info_vram_used": "1073741824\n",
            "device/mem_info_vram_total": "8589934592\n", "device/hwmon/hwmon3/name": "amdgpu\n",
            "device/hwmon/hwmon3/temp1_input": "51000\n", "device/hwmon/hwmon3/power1_average": "45000000\n"}


def make(folder, name):
    root = os.path.join(folder, "gpu-" + name)
    os.makedirs(os.path.join(root, "sys/class/drm"), exist_ok=True)
    _w(os.path.join(root, "sys/class/drm/version"), "drm 1.1.0\n")
    if name == "nvidia":
        card(root, 1, "0x10de", "nvidia", "0000:01:00.0", 1)
        _w(os.path.join(root, "dev/nvidiactl"), "")
    elif name == "amd":
        card(root, 0, "0x1002", "amdgpu", "0000:03:00.0", 1, AMD_FULL)
    elif name == "intel-i915":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", 1, {"gt_act_freq_mhz": "350\n", "gt_max_freq_mhz": "1300\n"})
    elif name == "intel-xe":
        card(root, 0, "0x8086", "xe", "0000:00:02.0", 1, {"device/tile0/gt0/freq0/act_freq": "400\n",
                                                          "device/tile0/gt0/freq0/max_freq": "2000\n"})
    elif name == "hybrid-intel-nvidia":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", 1)
        card(root, 1, "0x10de", "nvidia", "0000:01:00.0", 0)
        _w(os.path.join(root, "dev/nvidiactl"), "")
    elif name == "hybrid-amd-nvidia":
        card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", 1, AMD_FULL)
        card(root, 1, "0x10de", "nvidia", "0000:01:00.0", 0)
        _w(os.path.join(root, "dev/nvidiactl"), "")
    elif name == "hybrid-amd-amd":
        card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", 1, AMD_FULL)
        card(root, 1, "0x1002", "amdgpu", "0000:03:00.0", 0, dict(AMD_FULL, **{"device/product_name": "Radeon dGPU\n"}))
    elif name == "virtio":
        card(root, 0, "0x1af4", "virtio_gpu", "0000:00:01.0", 1)
    elif name == "partial":
        card(root, 0, "0x1002", "amdgpu", "", None, uevent_only=True)
    elif name == "bmc-nvidia":                               # a server: the desktop on its management chip
        card(root, 0, "0x1a03", "ast", "0000:05:00.0", 1)
        card(root, 1, "0x10de", "nvidia", "0000:2b:00.0", 0)
    elif name == "dock-amd":                                 # a USB dock next to one Radeon card
        card(root, 0, "0x1002", "amdgpu", "0000:03:00.0", 1, AMD_FULL)
        card(root, 1, "0x17e9", "evdi", "", 0, uevent_only=True)
    elif name != "none":
        raise ValueError(name)
    return root


def game(root, pid, slot=None, env=None, engine_ns=5000000):
    """A running game PID: an fdinfo DRM client on SLOT (and a small one on the other slot) and /
    or an environment."""
    d = os.path.join(root, "proc", str(pid))
    os.makedirs(os.path.join(d, "fdinfo"), exist_ok=True)
    if slot:
        _w(os.path.join(d, "fdinfo", "7"), "pos:\t0\ndrm-driver:\tx\ndrm-pdev:\t%s\ndrm-client-id:\t17\n"
           "drm-engine-gfx:\t%d ns\n" % (slot, engine_ns))
        _w(os.path.join(d, "fdinfo", "8"), "pos:\t0\ndrm-driver:\tx\ndrm-pdev:\t%s\ndrm-client-id:\t17\n"
           "drm-engine-gfx:\t%d ns\n" % (slot, engine_ns))       # same client again: counted once
    with open(os.path.join(d, "environ"), "wb") as f:
        f.write(b"\0".join(("%s=%s" % kv).encode() for kv in (env or {}).items()))
