#!/usr/bin/python3
"""0.2.10: nfua_common.gpu on the GPU sweep's stand-in trees (nfua_common.testing.gpu): cards,
kinds, the hybrid rule, fdinfo, numbers per driver, encoders. No display, no real card read."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import os
import shutil
import sys
import tempfile

from nfua_common import gpu  # noqa: E402
from nfua_common.testing import gpu as fake  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("gpu")
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or "/nonexistent", "gpu-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="gpu-", dir=BASE)
R = {p: fake.build(TMP, p) for p in fake.PROFILES}


def env(p):
    return {"NFUA_GPU_ROOT": R[p]}


def test_cards():
    want = {"nvidia": ("nvidia", 1), "amd": ("amd", 1), "intel-i915": ("intel", 1), "intel-xe": ("intel", 1),
            "hybrid-intel-nvidia": ("hybrid", 2), "hybrid-amd-nvidia": ("hybrid", 2), "hybrid-amd-amd": ("hybrid", 2),
            "none": ("none", 0), "virtio": ("none", 0), "partial": ("amd", 1), "stale-nvidiactl": ("intel", 1),
            "hybrid-intel-amd-asleep": ("hybrid", 2), "bmc-nvidia": ("hybrid", 2), "dock-nvidia": ("hybrid", 2),
            "nvidia-no-drm": ("none", 0)}
    for p, (k, n) in want.items():
        cs = gpu.cards(env(p))
        t.eq((gpu.kind(cs), len(gpu.usable(cs))), (k, n), "%s: kind %s, %d usable card(s)" % (p, k, n))
    cs = gpu.cards(env("hybrid-intel-nvidia"))
    t.eq([(c["card"], c["index"], c["driver"], c["slot"], c["boot_vga"], c["render"]) for c in cs],
         [("card0", 0, "i915", "0000:00:02.0", True, "/dev/dri/renderD128"), ("card1", 1, "nvidia", "0000:01:00.0", False, "/dev/dri/renderD129")],
         "cards(): by number, driver from the link, slot from uevent, render node; connectors are not cards")
    t.eq((gpu.has_nvidia(cs), gpu.has_mesa(cs), gpu.display_card(cs)["card"], gpu.games_card(cs)["card"]),
         (True, True, "card0", "card1"), "hybrid: the desktop's card is the Intel one, games go to the NVIDIA one")
    p = gpu.cards(env("partial"))[0]
    t.eq((p["driver"], p["usable"], p["render"]), ("amdgpu", True, None), "no driver link: DRIVER= from uevent")
    t.eq(gpu.cards(env("nvidia"))[0]["card"], "card1", "an NVIDIA-only PC whose card is card1 (never assume card0)")
    t.eq((gpu.cards(env("virtio"))[0]["usable"], gpu.cards({"NFUA_GPU_ROOT": os.path.join(TMP, "nothing")})), (False, []),
         "virtio_gpu is not usable; no drm folder at all: []")
    t.eq(gpu.root({"NFUA_SYSROOT": "/x"}), "/x", "root(): $NFUA_SYSROOT (nfua_common.hw's) when $NFUA_GPU_ROOT is not set")
    t.eq((gpu.normal_bus_id("00000000:2B:00.0"), gpu.normal_bus_id("0000:2b:00.0")), ("0000:2b:00.0", "0000:2b:00.0"),
         "normal_bus_id: NVML's 8-digit upper-case form -> the fdinfo form")


def test_hybrid():
    e = env("hybrid-intel-nvidia")
    root = R["hybrid-intel-nvidia"]
    cs = gpu.cards(e)
    fake.fdinfo(root, 100, "0000:01:00.0", "nvidia", 1, {"gfx": 9000000})
    fake.fdinfo(root, 100, "0000:00:02.0", "i915", 2, {"render": 1000})
    t.eq([c["card"] for c in [gpu.render_card(cs, 100, env=e)[0]]] + [gpu.render_card(cs, 100, env=e)[1]], ["card1", "fdinfo"],
         "1. fdinfo: the slot with the most engine time")
    t.eq(gpu.render_card(cs, 101, nvidia_pids=lambda slot: [101] if slot == "0000:01:00.0" else [], env=e)[0]["card"], "card1",
         "2. NVML's process list (the proprietary driver may not write drm-pdev)")
    fake.environ(root, 102, __NV_PRIME_RENDER_OFFLOAD="1")
    t.eq(gpu.render_card(cs, 102, env=e), (cs[1], "environ __NV_PRIME_RENDER_OFFLOAD"), "3. __NV_PRIME_RENDER_OFFLOAD=1")
    fake.environ(root, 103, DRI_PRIME="1")
    t.eq(gpu.render_card(cs, 103, env=e)[0]["card"], "card1", "...DRI_PRIME=1: the card that is not the desktop's")
    fake.environ(root, 104, DRI_PRIME="pci-0000_00_02_0")
    t.eq(gpu.render_card(cs, 104, env=e)[0]["card"], "card0", "...DRI_PRIME=pci-...: that slot")
    t.eq(gpu.render_card(cs, 105, env=e), (cs[0], "boot_vga"), "4. nothing known: the desktop's card")
    t.eq(gpu.render_card(cs, [105, 103], env=e)[0]["card"], "card1", "a list of pids: the first with an answer")
    t.eq(gpu.render_card(cs, None, env=e)[0]["card"], "card1", "no pid: the card games use")
    t.eq(gpu.render_card(gpu.cards(env("none"))), (None, "no card"), "no usable card: (None, 'no card')")
    t.eq((gpu.parse_dri_prime("1"), gpu.parse_dri_prime("0"), gpu.parse_dri_prime(""), gpu.parse_dri_prime("pci-0000_03_00_0"),
          gpu.parse_dri_prime("1002:73bf", gpu.cards(env("hybrid-amd-amd")))), ("other", None, None, "0000:03:00.0", "0000:03:00.0"),
         "parse_dri_prime: 1, 0, empty, pci-, vendor:device")


def test_fdinfo():
    root = R["amd"]
    fake.fdinfo(root, 200, "0000:03:00.0", "amdgpu", 7, {"gfx": 1000, "compute": 50}, vram_kib=2048, extra="drm-engine-capacity-gfx:\t2")
    fake.fdinfo(root, 200, "0000:03:00.0", "amdgpu", 7, {"gfx": 1000, "compute": 50}, vram_kib=2048,
                extra="drm-engine-capacity-gfx:\t2")                                                 # the same client on a second fd
    fake.fdinfo(root, 200, "0000:03:00.0", "amdgpu", 8, {"sdma": 30}, extra="drm-resident-vram0:\t3 MiB\ndrm-memory-vram:\t9 KiB")
    os.makedirs(os.path.join(root, "proc/200/fdinfo"), exist_ok=True)
    with open(os.path.join(root, "proc/200/fdinfo/99"), "w") as f:
        f.write("drm-driver:\tamdgpu\ndrm-pdev:\t0000:03:00.0\ndrm-engine-gfx:\t99999 ns\n")      # no client id: not a client
    e = gpu.fdinfo(200, env("amd"))["0000:03:00.0"]
    t.eq((e["time"], e["capacity"], e["vram"], sorted(e["clients"])), ({"gfx": 1000, "compute": 50, "sdma": 30}, {"gfx": 2},
                                                                      2048 * 1024 + 3 * 1024 ** 2, ["7", "8"]),
         "fdinfo: each client once, capacity, resident memory preferred, units, an fd without client id skipped")
    t.eq((gpu.engine_group("gfx"), gpu.engine_group("vcs"), gpu.engine_group("ccs"), gpu.engine_group("xyz")),
         ("3D", "Video Decode", "Compute", "xyz"), "engine names -> Task Manager's groups")
    t.eq(gpu.fdinfo(99999, env("amd")), {}, "a process that is not there (or another user's): {}")
    s = gpu.Sampler()
    t.eq(s.busy(300, "0000:03:00.0", env("amd"), now=10.0), None, "Sampler.busy: None at the first reading")
    fake.fdinfo(root, 300, "0000:03:00.0", "amdgpu", 1, {"gfx": 0}, fd=3)
    s.busy(300, "0000:03:00.0", env("amd"), now=10.0)
    fake.fdinfo(root, 300, "0000:03:00.0", "amdgpu", 1, {"gfx": 500000000}, fd=3)
    t.eq(s.busy(300, "0000:03:00.0", env("amd"), now=11.0), {"load": 50, "engine": "3D"}, "...0.5 s of gfx in 1 s: 50 %, 3D")
    xr = R["intel-xe"]
    fake.fdinfo(xr, 301, "0000:03:00.0", "xe", 1, cycles={"rcs": (100, 1000)}, fd=3)
    s.busy(301, "0000:03:00.0", env("intel-xe"), now=1.0)
    fake.fdinfo(xr, 301, "0000:03:00.0", "xe", 1, cycles={"rcs": (400, 2000)}, fd=3)
    t.eq(s.busy(301, "0000:03:00.0", env("intel-xe"), now=2.0), {"load": 30, "engine": "3D"}, "xe cycles: ratio of the deltas")


def test_numbers():
    a = gpu.numbers(gpu.cards(env("amd"))[0], gpu.Sampler(), env("amd"))
    t.eq({k: a.get(k) for k in ("load", "vram_used", "vram_total", "temp", "power", "power_limit", "fan", "fan_rpm", "clock", "mem_clock")},
         {"load": 37, "vram_used": 2 * 1024 ** 3, "vram_total": 8 * 1024 ** 3, "temp": 55, "power": 120, "power_limit": 200,
          "fan": 50, "fan_rpm": 1500, "clock": 2100, "mem_clock": 1000}, "amdgpu: every number from sysfs / hwmon")
    i = gpu.numbers(gpu.cards(env("intel-i915"))[0], gpu.Sampler(), env("intel-i915"))
    t.eq((i.get("clock"), i.get("clock_max"), "load" in i), (1100, 1400, False), "i915: act / max frequency, no load without fdinfo")
    s = gpu.Sampler()
    x = gpu.numbers(gpu.cards(env("intel-xe"))[0], s, env("intel-xe"))
    t.eq((x.get("clock"), x.get("clock_max"), x.get("temp"), x.get("power_limit"), "power" in x), (2000, 2850, 61, 190, False),
         "xe: tile0/gt0/freq0, hwmon; power needs two energy readings")
    p = gpu.numbers(gpu.cards(env("partial"))[0], gpu.Sampler(), env("partial"))
    t.eq(sorted(p), ["card", "driver", "name", "pci", "vendor"], "partial: only the card's facts, no number, no exception")
    t.eq((gpu.dash(None), gpu.dash(55, lambda v: "%d °C" % v)), ("—", "55 °C"), "dash()")
    calls = []

    def nv(sel):
        calls.append(sel)
        return {"name": "NV", "temp": 60}
    t.eq((gpu.render_numbers(env("nvidia"), pid=lambda: 1 / 0, nvidia=nv), calls), ({"name": "NV", "temp": 60}, [None]),
         "render_numbers on an NVIDIA-only PC: the single-card path, the pid is never looked up")
    root = R["hybrid-amd-amd"]
    fake.fdinfo(root, 400, "0000:03:00.0", "amdgpu", 1, {"gfx": 5000})
    g = gpu.render_numbers(env("hybrid-amd-amd"), pid=400)
    t.eq((g["card"], g["load"], g["chosen_by"]), ("card1", 80, "fdinfo"), "render_numbers on an APU + dGPU: the game's card")
    g = gpu.render_numbers(env("hybrid-intel-nvidia"), pid=102, nvidia=lambda sel: {"temp": 70, "sel": sel})
    t.eq((g["sel"], g["card"], g["chosen_by"]), ("0000:01:00.0", "card1", "environ __NV_PRIME_RENDER_OFFLOAD"),
         "hybrid with NVIDIA: the caller's NVML reader by bus id")
    t.eq(gpu.render_numbers(env("none")), None, "no card: None")


def test_encode():
    t.eq(gpu.encode_card(env("nvidia"))[0], "nvenc", "NVIDIA's driver: nvenc")
    api, c = gpu.encode_card(env("amd"))
    t.eq((api, c["render"]), ("vaapi", "/dev/dri/renderD128"), "AMD: vaapi on its render node")
    t.eq(gpu.encode_card(env("none")), ("software", None), "no card: software")
    t.eq((gpu.encoder(gpu.cards(env("nvidia"))[0]), gpu.encoder(gpu.cards(env("amd"))[0]), gpu.encoder(None)),
         ("h264_nvenc", "h264_vaapi", "libx264"), "encoder(card)")
    s = gpu.summary(env("hybrid-intel-nvidia"))
    t.eq((s["kind"], s["games_card"], s["encode"]), ("hybrid", "card1", "nvenc"), "summary()")
    t.raises(ValueError, lambda: fake.build(TMP, "nope"), "testing.gpu.build: an unknown profile is an error")
    from nfua_common import brand
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    rep = brand.scan_paths(root, ["nfua_common/gpu.py", "nfua_common/testing/gpu.py"])
    t.eq([(h["file"], h["line"], h["term"]) for h in rep["hits"]], [], "no brand words")


class _Opens:
    """Records every path gpu.py opens (its module-level `open`), to prove a sleeping card is not read."""

    def __init__(self):
        self.paths = []

    def __enter__(self):
        import builtins

        def rec(p, *a, **k):
            self.paths.append(str(p))
            return builtins.open(p, *a, **k)
        gpu.open = rec
        return self

    def __exit__(self, *a):
        del gpu.open

    def device_reads(self, card):
        """Opened files of CARD's device folder other than the wake-free ones."""
        free = ("/vendor", "/device", "/uevent", "/boot_vga", "/power/runtime_status")
        return [p for p in self.paths if "/%s/device/" % card in p and not p.endswith(free)]


def test_power_0232():
    """0.2.32 (H-09): a sleeping card (runtime_status suspended / suspending / error) is never woken:
    cards() / numbers() / render_numbers() read only the wake-free files of it."""
    e = env("hybrid-intel-amd-asleep")
    dev = os.path.join(R["hybrid-intel-amd-asleep"], "sys/class/drm/card1/device")
    status = os.path.join(dev, "power/runtime_status")

    def set_status(v):
        with open(status, "w") as f:
            f.write(v + "\n")
    gpu._NAMES.clear()
    with _Opens() as o:
        cs = gpu.cards(e)
    d = cs[1]
    t.eq((d["power"], d["state"], d["name"], o.device_reads("card1")), ("suspended", "powered down", "AMD Radeon graphics", []),
         "cards(): a suspended dGPU: no product_name read, the vendor's plain name, state 'powered down'")
    t.eq((cs[0]["power"], cs[0]["state"]), ("active", ""), "...the awake iGPU: state ''")
    with _Opens() as o:
        g = gpu.numbers(d, gpu.Sampler(), e)
    t.eq((g.get("state"), [k for k in ("load", "vram_used", "vram_total", "temp", "power", "fan", "clock") if k in g],
          o.device_reads("card1")), ("powered down", [], []),
         "numbers(): a suspended card: no busy %, memory or hwmon read, state 'powered down'")
    set_status("active")
    cs = gpu.cards(e)
    g = gpu.numbers(cs[1], gpu.Sampler(), e)
    t.eq((cs[1]["name"], cs[1]["state"], g.get("load"), g.get("temp"), "state" in g), ("Stand-in dGPU", "", 37, 55, False),
         "awake again: product name and every number read as before")
    set_status("suspending")
    with _Opens() as o:
        cs2 = gpu.cards(e)
        g = gpu.numbers(cs[1], gpu.Sampler(), e)            # the caller's card dict from the awake poll
    t.eq((cs2[1]["name"], cs2[1]["state"], g.get("state"), "load" in g, o.device_reads("card1")),
         ("Stand-in dGPU", "powered down", "powered down", False, []),
         "suspending: the name from the last awake read (cached); numbers() re-reads the status, not the old dict")
    set_status("error")
    with _Opens() as o:
        cs3 = gpu.cards(e)
        g = gpu.numbers(cs3[1], gpu.Sampler(), e)
    t.eq((cs3[1]["state"], g.get("state"), o.device_reads("card1")), ("unavailable", "unavailable", []),
         "runtime_status error (a wedged card): 'unavailable', nothing read")
    set_status("suspended")
    fake.fdinfo(R["hybrid-intel-amd-asleep"], 500, "0000:01:00.0", "amdgpu", 1, {"gfx": 5000})
    with _Opens() as o:
        g = gpu.render_numbers(e, pid=500)
    t.eq((g["card"], g.get("state"), g["chosen_by"], o.device_reads("card1")), ("card1", "powered down", "fdinfo", []),
         "render_numbers(): the game's card sleeps: its facts and state only")
    nv_root = fake.build(os.path.join(TMP, "nv-asleep"), "hybrid-intel-nvidia")
    os.makedirs(os.path.join(nv_root, "sys/class/drm/card1/device/power"))
    with open(os.path.join(nv_root, "sys/class/drm/card1/device/power/runtime_status"), "w") as f:
        f.write("suspended\n")
    fake.environ(nv_root, 600, __NV_PRIME_RENDER_OFFLOAD="1")
    calls = []
    g = gpu.render_numbers({"NFUA_GPU_ROOT": nv_root}, pid=600, nvidia=lambda sel: calls.append(sel) or {"temp": 1})
    t.eq((g["card"], g.get("state"), calls), ("card1", "powered down", []),
         "a sleeping NVIDIA dGPU: the caller's NVML reader is not called (it would wake the card)")
    s = gpu.summary(e)
    t.eq([(c["card"], c["power"], c["state"]) for c in s["cards"]], [("card0", "active", ""), ("card1", "suspended", "powered down")],
         "summary(): power and state per card")
    t.eq([(c["power"], c["state"]) for c in gpu.cards(env("amd"))], [(None, "")], "no runtime_status file: awake, power None")


def test_nvidia_present_0232():
    """0.2.32 (H-19): NVIDIA counts only with /proc/driver/nvidia/gpus entries or a 0x10de card bound
    to the nvidia driver; a static /dev/nvidiactl alone is not NVIDIA."""
    t.eq(gpu.nvidia_present(env("stale-nvidiactl")), False, "a static /dev/nvidiactl, no card, no proc entry: not NVIDIA")
    t.eq(gpu.encode_card(env("stale-nvidiactl"))[0], "vaapi", "...so encoding goes to the Intel card (vaapi), not nvenc")
    t.eq((gpu.nvidia_present(env("nvidia")), gpu.nvidia_present(env("hybrid-intel-nvidia"))), (True, True),
         "proc entry + card; or a 0x10de card bound to nvidia (no proc entry): NVIDIA")
    t.eq((gpu.nvidia_present(env("amd")), gpu.nvidia_present(env("none"))), (False, False), "AMD / no card: not NVIDIA")
    nouveau = os.path.join(TMP, "nouveau")
    fake.card(nouveau, 0, "0x10de", "nouveau", "0000:01:00.0", True, "0x2782", 128)
    t.eq(gpu.nvidia_present({"NFUA_GPU_ROOT": nouveau}), False, "an NVIDIA card on nouveau (Mesa): not NVIDIA's driver")
    only_proc = os.path.join(TMP, "only-proc")
    os.makedirs(os.path.join(only_proc, "proc/driver/nvidia/gpus/0000:01:00.0"))
    t.eq(gpu.nvidia_present({"NFUA_GPU_ROOT": only_proc}), True, "a /proc/driver/nvidia/gpus entry without a DRM card: NVIDIA")
    os.makedirs(os.path.join(TMP, "empty-proc/proc/driver/nvidia/gpus"))
    t.eq(gpu.nvidia_present({"NFUA_GPU_ROOT": os.path.join(TMP, "empty-proc")}), False, "an empty gpus folder: not NVIDIA")


def test_real_gpu_0236():
    """0.2.36: a management chip / USB dock is usable (the desktop may run on it) but not a real GPU;
    render_numbers counts only real GPUs; driver_family next to kind."""
    want = {"nvidia": ("nvidia", "nvidia", 1), "amd": ("amd", "mesa", 1), "intel-i915": ("intel", "mesa", 1),
            "intel-xe": ("intel", "mesa", 1), "hybrid-intel-nvidia": ("hybrid", "hybrid", 2),
            "hybrid-amd-nvidia": ("hybrid", "hybrid", 2), "hybrid-amd-amd": ("hybrid", "mesa", 2),
            "none": ("none", "none", 0), "virtio": ("none", "none", 0), "partial": ("amd", "mesa", 1),
            "stale-nvidiactl": ("intel", "mesa", 1), "hybrid-intel-amd-asleep": ("hybrid", "mesa", 2),
            "bmc-nvidia": ("hybrid", "nvidia", 1), "dock-nvidia": ("hybrid", "nvidia", 1), "nvidia-no-drm": ("none", "none", 0)}
    for p, (k, fam, n) in want.items():
        cs = gpu.cards(env(p))
        t.eq((gpu.kind(cs), gpu.driver_family(cs), len(gpu.real_gpus(cs))), (k, fam, n),
             "%s: kind %s (by maker, unchanged), driver_family %s, %d real GPU(s)" % (p, k, fam, n))
    for p in ("bmc-nvidia", "dock-nvidia"):
        cs = gpu.cards(env(p))
        t.eq([(c["driver"], c["usable"], c["real_gpu"], gpu.is_real_gpu(c)) for c in cs],
             [(c["driver"], True, c["driver"] == "nvidia", c["driver"] == "nvidia") for c in cs],
             p + ": the chip / dock is usable (old meaning kept) but not a real GPU")
        t.eq(len(gpu.usable(cs)), 2, p + ": usable() still counts both (Settings' desktop card)")
        calls = []
        g = gpu.render_numbers(env(p), pid=lambda: calls.append("pid") or 1, nvidia=lambda sel: calls.append(sel) or {"name": "NV"},
                               nvidia_pids=lambda slot: calls.append(("pids", slot)) or ())
        t.eq((g, calls), ({"name": "NV"}, [None]), p + ": one NVIDIA card next to it: the single-card path, no pid lookup")
        t.eq(gpu.summary(env(p))["driver_family"], "nvidia", p + ": summary() driver_family")
    t.eq([c["driver"] for c in gpu.real_gpu_cards(env("bmc-nvidia"))], ["nvidia"], "real_gpu_cards(env)")
    other = os.path.join(TMP, "other-maker")
    fake.card(other, 0, "0x1234", "amdgpu", "0000:09:00.0", True)
    t.eq(gpu.is_real_gpu(gpu.cards({"NFUA_GPU_ROOT": other})[0]), False, "a GPU driver on an unknown maker's id: not counted")
    t.eq(gpu.render_numbers(env("bmc-nvidia")), None, "no NVIDIA reader given: None (as before)")


def test_nvidia_sleep_0236():
    """0.2.36: a sleeping NVIDIA card is never asked: no DRM card (PCI runtime_status), the DRM path
    keeps the awake name, render_card skips NVML's process list."""
    gpu._NV_NAMES.clear()
    e, root = env("nvidia-no-drm"), R["nvidia-no-drm"]
    calls = []

    def nv(sel):
        calls.append(sel)
        return {"name": "Stand-in NV 1", "temp": 50}
    t.eq((gpu.render_numbers(e, nvidia=nv), calls), ({"name": "Stand-in NV 1", "temp": 50}, [None]),
         "no DRM card, awake: the single-card reader")
    fake.pci_runtime(root, "0000:01:00.0", "suspended")
    del calls[:]
    with _Opens() as o:
        g = gpu.render_numbers(e, nvidia=nv)
    t.eq((g, calls), ({"name": "Stand-in NV 1", "vendor": "nvidia", "driver": "nvidia", "pci": "0000:01:00.0",
                       "state": "powered down"}, []),
         "no DRM card, asleep: not asked; the name it gave while awake")
    t.eq([p for p in o.paths if "/sys/bus/pci/devices/" in p and not p.endswith("/power/runtime_status")], [],
         "...only the PCI device's runtime_status is read")
    fake.pci_runtime(root, "0000:01:00.0", "error")
    gpu._NV_NAMES.clear()
    t.eq((gpu.render_numbers(e, nvidia=nv)["state"], gpu.render_numbers(e, nvidia=nv)["name"], calls), ("unavailable", "NVIDIA graphics", []),
         "error, no name known yet: 'unavailable', the vendor's plain name, not asked")
    t.eq(gpu.nvidia_sleeping(e), ("0000:01:00.0", "unavailable"), "nvidia_sleeping()")
    fake.pci_runtime(root, "0000:01:00.0", "active")
    t.eq(gpu.nvidia_sleeping(e), None, "nvidia_sleeping(): None when awake")

    nv_root = fake.build(os.path.join(TMP, "nv-0236"), "nvidia")
    ne = {"NFUA_GPU_ROOT": nv_root}
    status = os.path.join(nv_root, "sys/class/drm/card1/device/power/runtime_status")

    def set_status(v):
        os.makedirs(os.path.dirname(status), exist_ok=True)
        with open(status, "w") as f:
            f.write(v + "\n")
    set_status("active")
    del calls[:]
    gpu.render_numbers(ne, nvidia=nv)
    set_status("suspended")
    g = gpu.render_numbers(ne, nvidia=nv)
    t.eq((g["name"], g["state"], g["card"], calls), ("Stand-in NV 1", "powered down", "card1", [None]),
         "DRM NVIDIA card asleep: the name NVML gave while awake (was the vendor's plain name), not asked")
    gpu._NV_NAMES.clear()
    t.eq(gpu.render_numbers(ne, nvidia=nv)["name"], "NVIDIA graphics", "...asleep since boot: the vendor's plain name")

    hy = fake.build(os.path.join(TMP, "hy-0236"), "hybrid-intel-nvidia")
    he = {"NFUA_GPU_ROOT": hy}
    os.makedirs(os.path.join(hy, "sys/class/drm/card1/device/power"))
    hs = os.path.join(hy, "sys/class/drm/card1/device/power/runtime_status")
    with open(hs, "w") as f:
        f.write("suspended\n")
    asked = []
    cs = gpu.cards(he)
    c, how = gpu.render_card(cs, 700, nvidia_pids=lambda slot: asked.append(slot) or [700], env=he)
    t.eq((c["card"], how, asked), ("card0", "boot_vga", []), "render_card: a sleeping NVIDIA card's process list is not asked")
    with open(hs, "w") as f:
        f.write("active\n")
    c, how = gpu.render_card(cs, 700, nvidia_pids=lambda slot: asked.append(slot) or [700], env=he)
    t.eq((c["card"], how, asked), ("card1", "nvml processes", ["0000:01:00.0"]), "...awake: asked as before")
    del calls[:]
    g = gpu.render_numbers(he, pid=700, nvidia=lambda sel: calls.append(sel) or {"name": "Stand-in Laptop NV"},
                           nvidia_pids=lambda slot: [700])
    t.eq((g["name"], g["chosen_by"], calls), ("Stand-in Laptop NV", "nvml processes", ["0000:01:00.0"]), "hybrid awake: by bus id")
    with open(hs, "w") as f:
        f.write("suspended\n")
    fake.environ(hy, 701, __NV_PRIME_RENDER_OFFLOAD="1")
    del calls[:]
    g = gpu.render_numbers(he, pid=701, nvidia=lambda sel: calls.append(sel) or {})
    t.eq((g["name"], g["state"], g["chosen_by"], calls), ("Stand-in Laptop NV", "powered down", "environ __NV_PRIME_RENDER_OFFLOAD", []),
         "hybrid dGPU asleep: the awake name kept, not asked")


for fn in (test_cards, test_hybrid, test_fdinfo, test_numbers, test_encode, test_power_0232, test_nvidia_present_0232,
           test_real_gpu_0236, test_nvidia_sleep_0236):
    t.section(fn)
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
