#!/usr/bin/env python3
"""GPUs of every kind on stand-in trees ($NFUA_GPU_ROOT, the shared GPU stand-in layout): which cards
are listed (GPU 0, GPU 1 ...), the numbers each driver gives ("—" for the rest), per-process GPU use
and engine from fdinfo (amdgpu ns, i915 with capacity, xe cycles, a client shared by two
descriptors) and from NVML (a stand-in library, tests/fakenvml.c) matched to its card by PCI slot.
The real NVIDIA card of this PC is covered by test_perf.py; nothing here reads the real GPU."""
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403

FAKE_NVML = os.path.join(BUILD, "libtm-fakenvml.so")
DASH = "—"


# ---------------------------------------------------------------- stand-in trees
def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)                       # whole files only: the app never reads half a write


def card(root, n, vendor, driver, slot, boot_vga=None, files=None):
    """sys/class/drm/cardN with device/{vendor,uevent,driver link,boot_vga} and extra files
    (paths relative to cardN)."""
    c = os.path.join(root, "sys", "class", "drm", f"card{n}")
    dev = os.path.join(c, "device")
    put(os.path.join(dev, "vendor"), vendor + "\n")
    put(os.path.join(dev, "uevent"), f"DRIVER={driver}\nPCI_SLOT_NAME={slot}\n")
    os.makedirs(os.path.join(root, "sys", "bus", "pci", "drivers", driver), exist_ok=True)
    os.symlink(os.path.join(root, "sys", "bus", "pci", "drivers", driver), os.path.join(dev, "driver"))
    if boot_vga is not None:
        put(os.path.join(dev, "boot_vga"), f"{boot_vga}\n")
    for rel, text in (files or {}).items():
        put(os.path.join(c, rel), text)
    # connectors and render nodes are not cards
    os.makedirs(os.path.join(root, "sys", "class", "drm", f"card{n}-HDMI-A-1"), exist_ok=True)
    os.makedirs(os.path.join(root, "sys", "class", "drm", f"renderD{128 + n}"), exist_ok=True)


AMD_FILES = {
    "device/gpu_busy_percent": "45\n",
    "device/mem_info_vram_used": str(2 << 30) + "\n", "device/mem_info_vram_total": str(8 << 30) + "\n",
    "device/mem_info_gtt_used": str(1 << 30) + "\n", "device/mem_info_gtt_total": str(16 << 30) + "\n",
    "device/product_name": "AMD Radeon RX 7600\n",
    "device/current_link_speed": "16.0 GT/s PCIe\n", "device/current_link_width": "16\n",
    "device/hwmon/hwmon3/name": "amdgpu\n", "device/hwmon/hwmon3/temp1_input": "61000\n",
    "device/hwmon/hwmon3/power1_average": "120000000\n", "device/hwmon/hwmon3/power1_cap": "200000000\n",
    "device/hwmon/hwmon3/fan1_input": "1500\n", "device/hwmon/hwmon3/pwm1": "128\n",
    "device/hwmon/hwmon3/freq1_input": "2400000000\n", "device/hwmon/hwmon3/freq2_input": "1000000000\n",
}
APU_FILES = {"device/gpu_busy_percent": "12\n", "device/mem_info_vram_used": str(384 << 20) + "\n",
             "device/mem_info_vram_total": str(512 << 20) + "\n",
             "device/hwmon/hwmon1/name": "amdgpu\n", "device/hwmon/hwmon1/temp1_input": "48000\n"}
I915_FILES = {"gt_act_freq_mhz": "1150\n", "gt_cur_freq_mhz": "1100\n", "gt_max_freq_mhz": "1450\n"}
XE_FILES = {"device/tile0/gt0/freq0/act_freq": "1300\n", "device/tile0/gt0/freq0/max_freq": "2000\n"}

IGPU_SLOT, DGPU_SLOT, AMD_SLOT = "0000:00:02.0", "0000:01:00.0", "0000:03:00.0"


def nv_proc(root, slot, power=None):
    """The NVIDIA driver's own GPU list (proc/driver/nvidia/gpus/<slot>/information) and, with POWER,
    the PCI device's runtime_status (sys/bus/pci/devices/<slot>/power/runtime_status)."""
    put(os.path.join(root, "proc", "driver", "nvidia", "gpus", slot, "information"), "Model: stand-in\n")
    if power:
        put(os.path.join(root, "sys", "bus", "pci", "devices", slot, "power", "runtime_status"), power + "\n")


def tree(base, kind, folder=None):
    root = os.path.join(base, folder or kind)
    os.makedirs(os.path.join(root, "sys", "class", "drm"), exist_ok=True)
    os.makedirs(os.path.join(root, "proc"), exist_ok=True)
    if kind == "nvidia":
        card(root, 1, "0x10de", "nvidia", DGPU_SLOT, 1)
        nv_proc(root, DGPU_SLOT)
        put(os.path.join(root, "dev", "nvidiactl"), "")
    elif kind == "amd":
        card(root, 0, "0x1002", "amdgpu", AMD_SLOT, 1, AMD_FILES)
    elif kind == "intel-i915":
        card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES)
    elif kind == "intel-xe":
        card(root, 0, "0x8086", "xe", IGPU_SLOT, 1, XE_FILES)
    elif kind == "hybrid-intel-nvidia":
        card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES)
        card(root, 1, "0x10de", "nvidia", DGPU_SLOT, 0)
        nv_proc(root, DGPU_SLOT)
        put(os.path.join(root, "dev", "nvidiactl"), "")
    elif kind == "hybrid-amd-nvidia":
        card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", 1, APU_FILES)
        card(root, 1, "0x10de", "nvidia", DGPU_SLOT, 0)
        nv_proc(root, DGPU_SLOT)
        put(os.path.join(root, "dev", "nvidiactl"), "")
    elif kind == "hybrid-amd-amd":
        card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", 1, APU_FILES)
        card(root, 1, "0x1002", "amdgpu", AMD_SLOT, 0, AMD_FILES)
    elif kind == "virtio":
        card(root, 0, "0x1af4", "virtio_gpu", "0000:00:01.0", 1)
    elif kind == "simpledrm":
        c = os.path.join(root, "sys", "class", "drm", "card0", "device")
        put(os.path.join(c, "uevent"), "DRIVER=simple-framebuffer\n")
    elif kind == "partial":
        card(root, 0, "0x1002", "amdgpu", AMD_SLOT)
    return root


class Fdinfo:
    """Per-process DRM clients under ROOT/proc/<pid>: fd links to /dev/dri/* and fdinfo files whose
    engine counters grow in real time (ns engines at a share of the wall clock; xe cycles as a share
    of the total cycles)."""
    def __init__(self, root):
        self.root = root
        self.clients = []                      # (pid, [fds], text function of seconds)
        self.t0 = time.monotonic()
        self.stop = False
        self.th = None

    def add(self, pid, fds, fn):
        for fd in fds:
            d = os.path.join(self.root, "proc", str(pid), "fd")
            os.makedirs(d, exist_ok=True)
            link = os.path.join(d, str(fd))
            if not os.path.islink(link):
                os.symlink("/dev/dri/renderD128", link)
        self.clients.append((pid, fds, fn))
        self.write()

    def write(self):
        t = time.monotonic() - self.t0
        for pid, fds, fn in self.clients:
            for fd in fds:
                put(os.path.join(self.root, "proc", str(pid), "fdinfo", str(fd)), f"pos:\t0\nflags:\t02100002\n" + fn(t))

    def start(self):
        def loop():
            while not self.stop:
                self.write()
                time.sleep(0.02)
        self.th = threading.Thread(target=loop, daemon=True)
        self.th.start()
        return self

    def close(self):
        self.stop = True
        if self.th:
            self.th.join(2)


def amd_client(slot, client, gfx=0.0, dec=0.0, sdma=0.0, vram_kib=4096):
    return lambda t: (f"drm-driver:\tamdgpu\ndrm-pdev:\t{slot}\ndrm-client-id:\t{client}\n"
                      f"drm-memory-vram:\t{vram_kib} KiB\ndrm-memory-gtt:\t2048 KiB\n"
                      f"drm-engine-gfx:\t{int(gfx * t * 1e9)} ns\ndrm-engine-compute:\t0 ns\n"
                      f"drm-engine-dec:\t{int(dec * t * 1e9)} ns\ndrm-engine-enc:\t0 ns\n"
                      f"drm-engine-sdma:\t{int(sdma * t * 1e9)} ns\n")


def i915_client(slot, client, render=0.0, video=0.0, capacity=2, enhance=0.0, system_kib=None):
    mem = ("" if system_kib is None else
           f"drm-total-system0:\t{system_kib + 512} KiB\ndrm-shared-system0:\t0\ndrm-active-system0:\t0\n"
           f"drm-resident-system0:\t{system_kib} KiB\ndrm-purgeable-system0:\t0\n"
           f"drm-total-stolen-system0:\t0\ndrm-resident-stolen-system0:\t64 KiB\n")
    return lambda t: (f"drm-driver:\ti915\ndrm-pdev:\t{slot}\ndrm-client-id:\t{client}\n"
                      f"drm-engine-render:\t{int(render * t * 1e9)} ns\ndrm-engine-capacity-render:\t{capacity}\n"
                      f"drm-engine-copy:\t0 ns\ndrm-engine-video:\t{int(video * t * 1e9)} ns\n"
                      f"drm-engine-video-enhance:\t{int(enhance * t * 1e9)} ns\n" + mem)


def xe_client(slot, client, share=0.25):
    def fn(t):
        total = int(t * 1e9) + 1000
        return (f"drm-driver:\txe\ndrm-pdev:\t{slot}\ndrm-client-id:\t{client}\n"
                f"drm-resident-vram0:\t8192 KiB\ndrm-total-vram0:\t8192 KiB\n"
                f"drm-cycles-rcs:\t{int(total * share)}\ndrm-total-cycles-rcs:\t{total}\n"
                f"drm-cycles-bcs:\t0\ndrm-total-cycles-bcs:\t{total}\n"
                f"drm-cycles-vcs:\t0\ndrm-total-cycles-vcs:\t{total}\n")
    return fn


def probe(root, ms=0):
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY",)}
    env["NFUA_GPU_ROOT"] = root
    p = subprocess.run([BIN, "--gpu-list"] + ([str(ms)] if ms else []), env=env, capture_output=True, text=True, timeout=20)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"error": p.stdout + p.stderr, "rc": p.returncode}


def near(v, want, tol):
    return v is not None and abs(v - want) <= tol


# ---------------------------------------------------------------- the reader alone (no window)
def test_reader(base):
    d = probe(tree(base, "nvidia"))
    check("nvidia: one card, the NVIDIA one (numbers from NVML only)",
          len(d.get("cards", [])) == 1 and d["cards"][0]["driver"] == "nvidia" and d["cards"][0]["slot"] == DGPU_SLOT
          and d["nvidia"] and d["cards"][0]["busy"] is None, d)

    d = probe(tree(base, "amd"))
    c = (d.get("cards") or [{}])[0]
    check("amd: busy / VRAM / GTT / hwmon numbers", c.get("busy") == 45 and c.get("vramUsedKb") == 2 * 1024 * 1024
          and c.get("vramTotalKb") == 8 * 1024 * 1024 and c.get("gttTotalKb") == 16 * 1024 * 1024 and c.get("tempC") == 61
          and c.get("powerW") == 120 and c.get("powerCapW") == 200 and near(c.get("fanPct"), 50.2, 0.2)
          and c.get("gfxMHz") == 2400 and c.get("memMHz") == 1000 and c.get("pcieGen") == 4 and c.get("pcieWidth") == 16
          and c.get("name") == "AMD Radeon RX 7600" and not d["nvidia"], c)

    d = probe(tree(base, "intel-i915"))
    c = (d.get("cards") or [{}])[0]
    check("intel-i915: frequency only (act before cur), the rest missing", c.get("driver") == "i915" and c.get("gfxMHz") == 1150
          and c.get("busy") is None and c.get("vramTotalKb") is None and c.get("tempC") is None and c.get("name") == "Intel graphics", c)

    d = probe(tree(base, "intel-xe"))
    c = (d.get("cards") or [{}])[0]
    check("intel-xe: tile0/gt0/freq0 frequency", c.get("driver") == "xe" and c.get("gfxMHz") == 1300 and c.get("busy") is None, c)

    d = probe(tree(base, "hybrid-intel-nvidia"))
    cs = d.get("cards", [])
    check("hybrid-intel-nvidia: two cards in card order, the integrated one drives the desktop",
          [(c["card"], c["driver"], c["bootVga"]) for c in cs] == [(0, "i915", True), (1, "nvidia", False)] and d["nvidia"], cs)

    d = probe(tree(base, "hybrid-amd-amd"))
    cs = d.get("cards", [])
    check("hybrid-amd-amd: APU and discrete card, each with its own numbers",
          [(c["driver"], c["busy"], c["bootVga"]) for c in cs] == [("amdgpu", 12, True), ("amdgpu", 45, False)], cs)

    for kind in ("none", "virtio", "simpledrm"):
        d = probe(tree(base, kind))
        check(f"{kind}: no usable GPU, no error", d.get("cards") == [] and d.get("nvidia") is False, d)

    d = probe(tree(base, "partial"))
    c = (d.get("cards") or [{}])[0]
    numbers = ("busy", "vramUsedKb", "vramTotalKb", "gttUsedKb", "tempC", "powerW", "powerCapW", "fanPct", "gfxMHz", "memMHz")
    check("partial: the card is there, every number missing", c.get("driver") == "amdgpu" and all(c.get(k) is None for k in numbers)
          and c.get("name") == "AMD Radeon graphics", c)

    # fdinfo: engine use per process
    root = tree(base, "fdinfo-amd")
    card(root, 0, "0x1002", "amdgpu", AMD_SLOT, 1, AMD_FILES)
    f = Fdinfo(root)
    f.add(4101, [5], amd_client(AMD_SLOT, 11, gfx=0.40))
    f.add(4102, [7, 8], amd_client(AMD_SLOT, 12, dec=0.30))            # two descriptors, one client: counted once
    f.add(4103, [3], amd_client(AMD_SLOT, 13, sdma=0.20, vram_kib=1024))
    f.add(4104, [4], lambda t: "pos:\t0\n")                              # a DRM descriptor without stats
    f.start()
    try:
        d = probe(root, 1000)
    finally:
        f.close()
    pr = d.get("procs", {})
    check("fdinfo amdgpu: ns engines -> busy share of wall time (gfx 40 % = 3D)",
          near(pr.get("4101", {}).get("busy"), 40, 6) and pr["4101"]["engine"] == 1 and pr["4101"]["vramKb"] == 4096, pr)
    check("fdinfo: a client shared by two descriptors counts once (dec 30 %, not 60 %)",
          near(pr.get("4102", {}).get("busy"), 30, 6) and pr["4102"]["engine"] == 3 and pr["4102"]["vramKb"] == 4096, pr)
    check("fdinfo amdgpu: sdma = Copy", near(pr.get("4103", {}).get("busy"), 20, 6) and pr["4103"]["engine"] == 5, pr)
    check("fdinfo: descriptors without drm-client-id are not processes on the GPU", "4104" not in pr, pr)
    eng = d["cards"][0]["engines"] if d.get("cards") else []
    check("fdinfo: card engine totals from every client", len(eng) == 7 and near(eng[1], 40, 6) and near(eng[3], 30, 6)
          and near(eng[5], 20, 6) and d["cards"][0]["clientsSeen"], eng)
    check("fdinfo: the descriptor search found them", d.get("drmFds") == 5, d.get("drmFds"))

    root = tree(base, "fdinfo-i915")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES)
    f = Fdinfo(root)
    f.add(4201, [9], i915_client(IGPU_SLOT, 3, render=1.0, capacity=2))  # one of two render engines busy all the time
    f.add(4202, [9], i915_client(IGPU_SLOT, 4, video=0.25, capacity=2))
    f.start()
    try:
        d = probe(root, 1000)
    finally:
        f.close()
    pr = d.get("procs", {})
    check("fdinfo i915: drm-engine-capacity divides the share (100 % of 1 of 2 engines = 50 %)",
          near(pr.get("4201", {}).get("busy"), 50, 6) and pr["4201"]["engine"] == 1, pr)
    check("fdinfo i915: video = Video (engine 7: one class, no decode / encode split)",
          near(pr.get("4202", {}).get("busy"), 25, 6) and pr["4202"]["engine"] == 7, pr)

    root = tree(base, "fdinfo-xe")
    card(root, 0, "0x8086", "xe", IGPU_SLOT, 1, XE_FILES)
    f = Fdinfo(root)
    f.add(4301, [6], xe_client(IGPU_SLOT, 21, 0.25))
    f.start()
    try:
        d = probe(root, 600)
    finally:
        f.close()
    pr = d.get("procs", {})
    check("fdinfo xe: busy = d(cycles) / d(total cycles), resident vram",
          near(pr.get("4301", {}).get("busy"), 25, 1) and pr["4301"]["engine"] == 1 and pr["4301"]["vramKb"] == 8192, pr)

    print(f"   descriptor scan of the real /proc (when a non-NVIDIA card is present): "
          f"{scan_cost(base):.1f} ms first look, then spread over ticks")


def scan_cost(base):
    root = os.path.join(base, "cost")
    card(root, 0, "0x1002", "amdgpu", AMD_SLOT, 1)
    os.symlink("/proc", os.path.join(root, "proc"))
    d = probe(root)
    return d.get("fdScanMs", -1)


# ---------------------------------------------------------------- sleeping cards (laptop dGPU runtime PM)
class Opens:
    """Which files and folders the app opens under some stand-in folders (inotify IN_OPEN on each
    folder: its files and sub-folders by name). Proves a file was not read at all, not just that its
    number was not shown."""
    IN_OPEN, IN_NONBLOCK = 0x20, 0o4000

    def __init__(self, folders):
        import ctypes
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(self.IN_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.wd = {}
        for f in folders:
            w = self.libc.inotify_add_watch(self.fd, f.encode(), self.IN_OPEN)
            if w < 0:
                raise OSError(ctypes.get_errno(), "inotify_add_watch " + f)
            self.wd[w] = f
        self.seen = []

    def drain(self):
        import struct
        while True:
            try:
                data = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            i = 0
            while i < len(data):
                wd, mask, _cookie, ln = struct.unpack_from("iIII", data, i)
                name = data[i + 16:i + 16 + ln].rstrip(b"\0").decode()
                i += 16 + ln
                self.seen.append(os.path.join(self.wd.get(wd, "?"), name) if name else self.wd.get(wd, "?"))
        out, self.seen = self.seen, []
        return out

    def close(self):
        os.close(self.fd)


# the kernel's own records of the device (and power/): vendor / device / revision are the PCI ids it keeps
WAKE_FREE = ("vendor", "uevent", "boot_vga", "device", "revision")


def sleepy_tree(base, folder, state, extra=False):
    """Laptop: AMD APU card0 (awake, drives the desktop) + AMD dGPU card1 with runtime_status STATE."""
    root = os.path.join(base, folder)
    os.makedirs(os.path.join(root, "sys", "class", "drm"), exist_ok=True)
    os.makedirs(os.path.join(root, "proc"), exist_ok=True)
    card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", 1, dict(APU_FILES, **{"device/power/runtime_status": "active\n"}))
    card(root, 1, "0x1002", "amdgpu", AMD_SLOT, 0, dict(AMD_FILES, **{"device/power/runtime_status": state + "\n"}))
    return root


def dgpu_watch(root, n=1):
    dev = os.path.join(root, "sys", "class", "drm", f"card{n}", "device")
    hw = os.path.join(dev, "hwmon")
    return Opens([dev, hw] + [os.path.join(hw, h) for h in sorted(os.listdir(hw))])


def waking(opened):
    """Opened paths that would wake a sleeping card: anything of the device but its wake-free records."""
    return [p for p in opened if os.path.basename(p) not in WAKE_FREE]


def set_power(root, n, state):
    put(os.path.join(root, "sys", "class", "drm", f"card{n}", "device", "power", "runtime_status"), state + "\n")


def steps_probe(root, steps, between=None, extra_env=None):
    """--gpu-list with the test step mode; BETWEEN(i) runs while the app waits before the i-th "w" step."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY",)}
    env.update(NFUA_GPU_ROOT=root, NFUA_TASKMGR_TEST="1", NFUA_TASKMGR_TEST_DRM_STEPS=steps, **(extra_env or {}))
    flag = os.path.join(root, "step-wait")
    p = subprocess.Popen([BIN, "--gpu-list"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    k = 0
    for _ in range(steps.count("w")):
        if not wait_for(lambda: os.path.exists(flag), 10, 0.01):
            break
        if between:
            between(k)
        k += 1
        os.unlink(flag)
    try:
        out, err = p.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
    try:
        return json.loads(out).get("steps", [])
    except ValueError:
        return [{"error": out + err, "rc": p.returncode}]


def step_card(steps, i, n):
    try:
        return next(c for c in steps[i]["cards"] if c["card"] == n)
    except (IndexError, KeyError, StopIteration):
        return {}


NUMBERS = ("busy", "vramUsedKb", "vramTotalKb", "gttUsedKb", "gttTotalKb", "tempC", "powerW", "powerCapW", "fanPct",
           "gfxMHz", "memMHz")


def test_sleep_reader(base):
    # the watch itself works: an awake dGPU's name, link and hwmon ARE opened
    root = sleepy_tree(base, "sleep-active", "active")
    w = dgpu_watch(root)
    d = probe(root, 300)
    opened = w.drain()
    w.close()
    c = next((c for c in d.get("cards", []) if c["card"] == 1), {})
    check("sleep: (check of the check) an awake dGPU is read: name, link, hwmon, numbers",
          c.get("name") == "AMD Radeon RX 7600" and c.get("busy") == 45 and c.get("pcieGen") == 4 and c.get("power") == "active"
          and any(p.endswith("/product_name") for p in opened) and any(p.endswith("/current_link_speed") for p in opened)
          and any("/hwmon/hwmon3" in p for p in opened), (c, opened))

    for state in ("suspended", "suspending", "error"):
        root = sleepy_tree(base, "sleep-" + state, state)
        w = dgpu_watch(root)
        d = probe(root, 300)
        opened = w.drain()
        w.close()
        cs = {c["card"]: c for c in d.get("cards", [])}
        c = cs.get(1, {})
        check(f"sleep {state}: no product_name / PCIe link / hwmon / driver number of the dGPU is opened",
              opened and not waking(opened), opened)
        check(f"sleep {state}: the dGPU is listed asleep with a plain name and no numbers",
              c.get("asleep") is True and c.get("power") == state and c.get("name") == "AMD Radeon graphics"
              and all(c.get(k) is None for k in NUMBERS) and c.get("pcieGen") == 0, c)
        check(f"sleep {state}: the awake APU keeps its numbers", cs.get(0, {}).get("busy") == 12
              and cs.get(0, {}).get("asleep") is False and cs.get(0, {}).get("tempC") == 48, cs.get(0))

    # awake, then asleep (open window, 10 s rescans): cached name / link, nothing read; awake again: numbers back
    root = sleepy_tree(base, "sleep-cycle", "active")
    watch = {}

    def between(k):
        if k == 0:
            set_power(root, 1, "suspended")
            watch["w"] = dgpu_watch(root)
        elif k == 1:
            watch["asleep"] = watch["w"].drain()
            set_power(root, 1, "error")
        elif k == 2:
            watch["error"] = watch["w"].drain()
            watch["w"].close()
            set_power(root, 1, "active")
    st = steps_probe(root, "o,wo,o,wo,o,wo", between)
    st = st if len(st) == 6 else st + [{}] * (6 - len(st))
    check("sleep cycle: the step probe ran six steps", all("cards" in s for s in st), st)
    a, b, c, e, f, g = (step_card(st, i, 1) for i in range(6))
    check("sleep cycle: awake first (name, link, numbers)", a.get("name") == "AMD Radeon RX 7600" and a.get("pcieGen") == 4
          and a.get("busy") == 45, a)
    check("sleep cycle: asleep through a rescan: cached name and link, no numbers",
          b.get("asleep") and c.get("asleep") and b.get("name") == c.get("name") == "AMD Radeon RX 7600"
          and c.get("pcieGen") == 4 and all(b.get(k) is None and c.get(k) is None for k in NUMBERS)
          and st[2].get("cardScans", 0) > st[1].get("cardScans", 0), (b, c, st[1].get("cardScans"), st[2].get("cardScans")))
    check("sleep cycle: nothing of the dGPU that wakes it opened while it slept",
          watch.get("asleep") is not None and not waking(watch.get("asleep", ["?"])), watch.get("asleep"))
    check("sleep cycle: runtime PM error = unavailable, nothing opened either",
          e.get("power") == "error" and f.get("power") == "error" and e.get("name") == "AMD Radeon RX 7600"
          and all(f.get(k) is None for k in NUMBERS) and watch.get("error") is not None and not waking(watch.get("error", ["?"])),
          (e, f, watch.get("error")))
    check("sleep cycle: awake again: numbers back", g.get("asleep") is False and g.get("busy") == 45 and g.get("tempC") == 61, g)


def test_sleep_hidden(base):
    # hidden (window closed): first look scans, then no rescan while the cardN entries stay the same
    root = sleepy_tree(base, "sleep-hidden", "suspended")
    w = {}

    def between(k):
        if k == 0:
            w["w"] = dgpu_watch(root, 0)              # the awake APU: no product name / link reading while hidden
            set_power(root, 1, "active")            # the dGPU wakes (a game started on it)
        elif k == 1:
            w["opened"] = w["w"].drain()
            w["w"].close()
            card(root, 2, "0x8086", "i915", IGPU_SLOT, 0, I915_FILES)   # a card appears (driver loaded)
    st = steps_probe(root, "h,wh,h,wh,o", between)
    st = st if len(st) == 5 else st + [{}] * (5 - len(st))
    scans = [s.get("cardScans") for s in st]
    check("hidden: one scan at the start, none while the card list stays the same, one when it changes, open = 10 s clock",
          scans == [1, 1, 1, 2, 3], scans)
    first, woke = step_card(st, 0, 1), step_card(st, 1, 1)
    check("hidden: a card asleep since it was first seen gets its name and numbers when it wakes (no rescan needed)",
          first.get("asleep") and first.get("name") == "AMD Radeon graphics" and woke.get("asleep") is False
          and woke.get("name") == "AMD Radeon RX 7600" and woke.get("busy") == 45 and woke.get("pcieGen") == 4, (first, woke))
    check("hidden: no product name / PCIe link / hwmon folder look of an awake card without a rescan",
          w.get("opened") is not None and not [p for p in w["opened"]
                                                if os.path.basename(p) in ("product_name", "current_link_speed", "current_link_width", "hwmon")],
          w.get("opened"))
    check("hidden: the new card is found", [c["card"] for c in st[3].get("cards", [])] == [0, 1, 2], st[3].get("cards"))


def test_sleep_window(base):
    root = sleepy_tree(base, "gui-sleep", "suspended")
    w = dgpu_watch(root)
    s = session(root)
    try:
        t0 = time.monotonic()
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") else None)(devices(s)), 10) or devices(s)
        check("window sleep: the sleeping dGPU is GPU 1, powered down", devs.get("gpu:1", {}).get("line1") == "AMD Radeon graphics"
              and devs["gpu:1"].get("line2") == "Powered down" and devs.get("gpu", {}).get("line2") == "12% (48 °C)", devs)
        pg = page(s, "gpu:1", lambda p: p.get("stats", {}).get("Utilization"))
        st = pg.get("stats", {})
        check("window sleep: GPU 1 page: dashes, every graph says powered down",
              st.get("Utilization") == DASH and st.get("GPU Temperature") == DASH and st.get("PCIe link:") == DASH
              and all(o.startswith("Powered down") for o in pg.get("overlays", [""])), (st, pg.get("overlays")))
        gpus = s.dump().get("stats", {}).get("gpus", [])
        check("window sleep: status gpus[].sleep", [g.get("sleep") for g in gpus] == [0, 1], gpus)
        time.sleep(max(0.0, 11.5 - (time.monotonic() - t0)))   # past one 10 s card rescan
        opened = w.drain()
        check("window sleep: nothing that wakes the dGPU opened over a card rescan", not waking(opened), opened)
        set_power(root, 1, "error")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") == "Unavailable" else None)(devices(s)), 8) or devices(s)
        pg = page(s, "gpu:1", lambda p: all(o.startswith("Unavailable") for o in p.get("overlays", [""])))
        check("window sleep: runtime PM error shows Unavailable", devs.get("gpu:1", {}).get("line2") == "Unavailable"
              and all(o.startswith("Unavailable") for o in pg.get("overlays", [""])), (devs.get("gpu:1"), pg.get("overlays")))
        check("window sleep: still nothing opened", not waking(w.drain()), "")
    finally:
        w.close()
        s.close()


# ---------------------------------------------------------------- names from the PCI ids (no product_name)
AMDGPU_IDS = ("# stand-in of libdrm's amdgpu.ids\n1.0.0\n"
              "1506,\tC0,\tStand-in APU Graphics Pro\n1506,\tC1,\tStand-in APU Graphics A\n"
              "73F0,\tC7,\tStand-in Discrete 7\n")
PCI_IDS = ("# stand-in of pci.ids\n1002  Stand-in Vendor A [VA]\n\t1506  Stand-in Silicon [Stand-in APU from pci.ids]\n"
           "\t7480  Stand-in Silicon 2 [Stand-in Discrete 2]\n"
           "8086  Stand-in Vendor I\n\t46a6  Stand-in GT2 [Stand-in iGPU Graphics]\n\t\t1028 0b1a  a subsystem line\n"
           "\t9a49  Stand-in GT2 without brackets\n"
           "\t0166  3rd Gen Stand-in processor Graphics Controller\n\t0be1  Stand-in Processor Integrated Graphics Controller\n"
           "10de  Stand-in Vendor N\n\t2782  Stand-in Silicon N [Stand-in Discrete N]\n")


def ids_files(root, amd=True, pci=True):
    if amd:
        put(os.path.join(root, "usr", "share", "libdrm", "amdgpu.ids"), AMDGPU_IDS)
    if pci:
        put(os.path.join(root, "usr", "share", "hwdata", "pci.ids"), PCI_IDS)


def pci_ids(device, revision):
    return {"device/device": f"0x{device:04x}\n", "device/revision": f"0x{revision:02x}\n"}


def test_names(base):
    root = tree(base, "none", "names")
    ids_files(root)
    card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", 1, dict(APU_FILES, **pci_ids(0x1506, 0xc1)))
    card(root, 1, "0x1002", "amdgpu", AMD_SLOT, 0, dict(pci_ids(0x73f0, 0xc9), **{"device/gpu_busy_percent": "3\n"}))
    card(root, 2, "0x8086", "i915", IGPU_SLOT, 0, dict(I915_FILES, **pci_ids(0x46a6, 0x0c)))
    card(root, 3, "0x8086", "i915", "0000:00:03.0", 0, dict(I915_FILES, **pci_ids(0x9a49, 0x01)))
    card(root, 4, "0x10de", "nvidia", DGPU_SLOT, 0, pci_ids(0x2782, 0xa1))
    card(root, 5, "0x8086", "i915", "0000:00:04.0", 0, dict(I915_FILES, **pci_ids(0x0166, 0x09)))
    card(root, 6, "0x8086", "i915", "0000:00:05.0", 0, dict(I915_FILES, **pci_ids(0x0be1, 0x00)))
    nv_proc(root, DGPU_SLOT)
    d = probe(root)
    names = {c["card"]: c["name"] for c in d.get("cards", [])}
    check("names: AMD from amdgpu.ids by device and revision", names.get(0) == "Stand-in APU Graphics A", names)
    check("names: AMD revision not listed: the device's first name", names.get(1) == "Stand-in Discrete 7", names)
    check("names: Intel from pci.ids, the part in brackets after the vendor's short name",
          names.get(2) == "Intel Stand-in iGPU Graphics", names)
    check("names: a pci.ids line without brackets is taken whole", names.get(3) == "Intel Stand-in GT2 without brackets", names)
    check("names: NVIDIA cards are not named from the id lists (NVML names them)", names.get(4) == "NVIDIA GPU", names)
    check("names: an Intel chip line without a product name: the product name of its siblings (0166 HD Graphics 4000)",
          names.get(5) == "Intel HD Graphics 4000", names)
    check("names: an Intel chip line not in that table: without the trailing 'Controller'",
          names.get(6) == "Intel Stand-in Processor Integrated Graphics", names)
    check("names: one id list look-up per card that needs one", d.get("idsLookups") == 6, d.get("idsLookups"))

    root = tree(base, "none", "names-product")
    ids_files(root)
    card(root, 0, "0x1002", "amdgpu", AMD_SLOT, 1, dict(AMD_FILES, **pci_ids(0x73f0, 0xc7)))
    d = probe(root)
    check("names: the card's own product_name comes first", (d.get("cards") or [{}])[0].get("name") == "AMD Radeon RX 7600"
          and d.get("idsLookups") == 0, d.get("cards"))

    root = tree(base, "none", "names-misc")
    put(os.path.join(root, "usr", "share", "misc", "pci.ids"), PCI_IDS)
    card(root, 0, "0x1002", "amdgpu", AMD_SLOT, 1, pci_ids(0x7480, 0xc0))
    d = probe(root)
    check("names: AMD not in amdgpu.ids (none here): pci.ids under misc/", (d.get("cards") or [{}])[0].get("name")
          == "AMD Stand-in Discrete 2", d.get("cards"))

    root = tree(base, "none", "names-none")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, dict(I915_FILES, **pci_ids(0x46a6, 0x0c)))
    d = probe(root)
    check("names: no id lists at all: the plain vendor name as before", (d.get("cards") or [{}])[0].get("name")
          == "Intel graphics", d.get("cards"))

    # a dGPU asleep (or runtime PM failed) since it was first seen: its name from the ids, nothing that wakes it
    for state in ("suspended", "error"):
        root = sleepy_tree(base, "names-sleep-" + state, state)
        ids_files(root)
        for n, (dev, rev) in ((0, (0x1506, 0xc1)), (1, (0x73f0, 0xc7))):
            for rel, text in pci_ids(dev, rev).items():
                put(os.path.join(root, "sys", "class", "drm", f"card{n}", rel), text)
        w = dgpu_watch(root)
        d = probe(root, 300)
        opened = w.drain()
        w.close()
        c = next((c for c in d.get("cards", []) if c["card"] == 1), {})
        check(f"names {state}: the sleeping dGPU is named from its PCI ids", c.get("name") == "Stand-in Discrete 7"
              and c.get("asleep") is True and all(c.get(k) is None for k in NUMBERS), c)
        check(f"names {state}: only wake-free records of the sleeping dGPU opened (ids: device, revision)",
              opened and not waking(opened) and any(p.endswith("/device") for p in opened), opened)

    # rescans (open window, 10 s clock) look nothing up again
    root = tree(base, "none", "names-rescan")
    ids_files(root)
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, dict(I915_FILES, **pci_ids(0x46a6, 0x0c)))
    lib = os.path.join(root, "usr", "share", "hwdata")
    w = Opens([lib])
    st = steps_probe(root, "o,o,o,o")
    opened = w.drain()
    w.close()
    check("names: four rescans, the id list read once", [x.get("cardScans") for x in st] == [1, 2, 3, 4]
          and [x.get("idsLookups") for x in st] == [1, 1, 1, 1] and len([p for p in opened if p.endswith("pci.ids")]) == 1,
          ([x.get("cardScans") for x in st], [x.get("idsLookups") for x in st], opened))


# ---------------------------------------------------------------- GPU 0 = boot_vga; old i915 without engine counters: PMU
PMU_HELPER = os.path.join(BUILD, "nfua-taskmgr-gpu-pmu")
FAKE_PMU = os.path.join(HERE, "fakepmu.py")


def probe_env(root, ms=0, extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    env.update(NFUA_GPU_ROOT=root, **(extra or {}))
    p = subprocess.run([BIN, "--gpu-list"] + ([str(ms)] if ms else []), env=env, capture_output=True, text=True, timeout=20)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"error": p.stdout + p.stderr, "rc": p.returncode}


def ivb_client(slot, client):
    """An Ivy Bridge client: drm-client-id and memory, no engine counters (ring submission)."""
    return lambda t: (f"drm-driver:\ti915\ndrm-pdev:\t{slot}\ndrm-client-id:\t{client}\n"
                      "drm-total-system0:\t65536 KiB\ndrm-resident-system0:\t65536 KiB\n")


def run_files(root):
    """procfs of the stand-in: the fdinfo clients are written once (no thread: --gpu-list reads them twice)."""
    f = Fdinfo(root)
    return f


def test_order_and_pmu(base):
    root = tree(base, "none", "bootvga")
    card(root, 0, "0x1002", "amdgpu", AMD_SLOT, 0, AMD_FILES)
    card(root, 1, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES)
    d = probe(root)
    check("boot_vga: the card that drives the screen is GPU 0 (card1 before card0)",
          [c["card"] for c in d.get("cards", [])] == [1, 0], d.get("cards"))
    root = tree(base, "none", "bootvga-none")
    card(root, 0, "0x1002", "amdgpu", AMD_SLOT, None, AMD_FILES)
    card(root, 1, "0x8086", "i915", IGPU_SLOT, None, I915_FILES)
    d = probe(root)
    check("boot_vga: no boot_vga file anywhere: card order as before", [c["card"] for c in d.get("cards", [])] == [0, 1], d.get("cards"))

    # an Ivy Bridge iGPU: clients without engine counters; no PMU source -> no engine numbers ("—" on the page)
    root = tree(base, "none", "ivb")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES)
    f = Fdinfo(root)
    f.add(4242, [4], ivb_client(IGPU_SLOT, 3))
    d = probe_env(root, 200, {"NFUA_TASKMGR_TEST": "1"})
    c = (d.get("cards") or [{}])[0]
    check("old i915: clients seen, no engine counters, no PMU source under a stand-in tree (never the real helper)",
          c.get("clientsSeen") is True and c.get("enginesSeen") is False and c.get("pmu") == "none"
          and d.get("pmuHelper") == "" and c.get("engines") == [0] * 7, (c, d.get("pmuHelper")))
    log = os.path.join(base, "fakepmu.log")
    d = probe_env(root, 400, {"NFUA_TASKMGR_TEST": "1", "NFUA_TASKMGR_PMU_HELPER": FAKE_PMU, "TM_FAKE_PMU_BUSY": "0.7",
                              "TM_FAKE_PMU_LOG": log})
    c = (d.get("cards") or [{}])[0]
    check("old i915: the PMU helper's busy counters are the engines (3D 70 %)", c.get("pmu") == "helper"
          and near((c.get("engines") or [0, 0])[1], 70, 8), c)
    lines = open(log).read().split() if os.path.exists(log) else []
    check("old i915: the helper got the card's slot and ended with the probe", lines[:2] == ["start", IGPU_SLOT]
          and lines[-1] == "end", lines)
    os.makedirs(os.path.join(root, "proc", "4243", "fd"), exist_ok=True)
    f.add(4243, [5], i915_client(IGPU_SLOT, 8, render=0.2, capacity=1))
    os.remove(log)
    d = probe_env(root, 200, {"NFUA_TASKMGR_TEST": "1", "NFUA_TASKMGR_PMU_HELPER": FAKE_PMU, "TM_FAKE_PMU_LOG": log})
    c = (d.get("cards") or [{}])[0]
    check("i915 with engine counters (Broadwell and later): the PMU is never asked", c.get("enginesSeen") is True
          and c.get("pmu") == "" and not os.path.exists(log), (c, os.path.exists(log)))
    f.close()

    # the helper program itself
    if check("PMU helper built", os.access(PMU_HELPER, os.X_OK), PMU_HELPER):
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "NFUA_GPU_ROOT")}
        p = subprocess.run([PMU_HELPER, "../../etc/passwd"], env=env, capture_output=True, text=True, timeout=10)
        check("PMU helper: anything but a PCI slot is refused (exit 2), nothing opened", p.returncode == 2
              and p.stdout.startswith("no usage"), (p.returncode, p.stdout))
        here = any(os.path.isdir(d) for d in ("/sys/bus/event_source/devices/i915",))
        p = subprocess.run([PMU_HELPER, IGPU_SLOT], env=env, capture_output=True, text=True, timeout=10)
        if not here:
            check("PMU helper on this PC (no i915 PMU): 'no i915 PMU missing', exit 3", p.returncode == 3
                  and p.stdout.strip() == "no i915 PMU missing", (p.returncode, p.stdout))
        fake = tree(base, "none", "pmu-sysfs")
        ev = os.path.join(fake, "sys", "bus", "event_source", "devices", "i915")
        put(os.path.join(ev, "type"), "4242\n")
        put(os.path.join(ev, "cpumask"), "0\n")
        put(os.path.join(ev, "events", "rcs0-busy"), "config=0x0\n")
        p = subprocess.run([PMU_HELPER, IGPU_SLOT], env=dict(env, NFUA_GPU_ROOT=fake), capture_output=True, text=True, timeout=10)
        check("PMU helper: a PMU the kernel does not have (stand-in type 4242): a clean 'no', exit 3",
              p.returncode == 3 and p.stdout.startswith("no ") and "\n" == p.stdout[-1:], (p.returncode, p.stdout))
        os.remove(os.path.join(ev, "events", "rcs0-busy"))
        p = subprocess.run([PMU_HELPER, IGPU_SLOT], env=dict(env, NFUA_GPU_ROOT=fake), capture_output=True, text=True, timeout=10)
        check("PMU helper: no busy events: 'no busy events missing'", p.returncode == 3 and p.stdout.strip() == "no busy events missing",
              (p.returncode, p.stdout))

    # this PC's real state: no i915 card, so nothing of the PMU is asked
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "NFUA_GPU_ROOT", "NFUA_SYSROOT")}
    p = subprocess.run([BIN, "--gpu-list"], env=env, capture_output=True, text=True, timeout=20)
    try:
        real = json.loads(p.stdout)
    except ValueError:
        real = {}
    i915 = [c for c in real.get("cards", []) if c.get("driver") == "i915"]
    if not i915:
        check("this PC (no i915 card): no card asks a PMU", real.get("cards") is not None
              and all(c.get("pmu") == "" for c in real.get("cards", [])), real.get("cards"))


# ---------------------------------------------------------------- PMU helper faults: no leak, no SIGPIPE death
CAPFAIL = os.path.join(BUILD, "libtm-capfail.so")


def pipe_fds(pid):
    """The pipe descriptors of PID beyond stdin / stdout / stderr (those are the test's own capture)."""
    out = []
    try:
        for n in os.listdir(f"/proc/{pid}/fd"):
            if int(n) > 2:
                try:
                    if os.readlink(f"/proc/{pid}/fd/{n}").startswith("pipe:"):
                        out.append(int(n))
                except OSError:
                    pass
    except OSError:
        return None
    return sorted(out)


def helper_state(pid):
    """'gone' (reaped), 'Z' (a zombie nobody reaped) or the state letter of a live process."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return "gone"


def log_lines(path):
    try:
        return open(path).read().split("\n")
    except OSError:
        return []


def helper_pid(path):
    return next((int(l.split()[1]) for l in log_lines(path) if l.startswith("pid ")), None)


def own_standin(pid):
    """Our own stand-in helper (checked before a cleanup kill by pid)."""
    try:
        return FAKE_PMU.encode() in open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return False


def file_probe(root, ms, extra, until=None, inspect=None):
    """--gpu-list MS in the background, its output in files (no pipe of the test's is held by the app or
    by a child it leaves behind). Once UNTIL() is true (or 1.5 s passed), inside the probe's sleep
    between its two readings: INSPECT(probe pid). Right when the probe has exited: INSPECT(None).
    Returns ([what INSPECT said ...], the probe's result with its exit code as "rc")."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    env.update(NFUA_GPU_ROOT=root, **extra)
    seen = []
    with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
        p = subprocess.Popen([BIN, "--gpu-list", str(ms)], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, text=True)
        if until is not None:
            t0 = time.monotonic()
            while time.monotonic() - t0 < 1.5 and not until():
                time.sleep(0.02)
            time.sleep(0.15)                   # the app's own close waits up to 0.1 s for the child
            seen.append(inspect(p.pid) if inspect else None)
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if inspect:
            seen.append(inspect(None))
        out.seek(0)
        err.seek(0)
        text, etext = out.read(), err.read()
    try:
        d = json.loads(text)
    except ValueError:
        d = {"error": text + etext}
    d["rc"] = p.returncode
    return seen, d


def test_pmu_faults(base):
    root = tree(base, "none", "ivb-faults")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES)
    f = Fdinfo(root)
    f.add(4242, [4], ivb_client(IGPU_SLOT, 3))
    test = {"NFUA_TASKMGR_TEST": "1", "NFUA_TASKMGR_PMU_HELPER": FAKE_PMU}

    # baseline: no helper at all -> the probe holds no pipe of its own between its readings
    seen, d = file_probe(root, 2000, {"NFUA_TASKMGR_TEST": "1"}, lambda: False, lambda pid: pipe_fds(pid) if pid else None)
    base_fds = seen[0]
    check("PMU faults: baseline probe without a helper holds no pipe of its own", base_fds == [] and d.get("rc") == 0,
          (base_fds, d.get("rc")))

    # "ok" with no engine names: the helper's pipes and the child end at once, not at the window's close
    log = os.path.join(base, "fakepmu-empty.log")

    def mid(pid):
        h = helper_pid(log)
        return (pipe_fds(pid), h, helper_state(h) if h else "no pid") if pid else None
    seen, d = file_probe(root, 2000, dict(test, TM_FAKE_PMU_MODE="empty", TM_FAKE_PMU_LOG=log),
                         lambda: "end" in log_lines(log), mid)
    fds, pid, state = seen[0]
    c = (d.get("cards") or [{}])[0]
    check("PMU 'ok' without engines: no pipe to the helper left open (fd count as without a helper)",
          fds == base_fds, (fds, base_fds))
    check("PMU 'ok' without engines: the helper ended and was reaped at once (no child left while the window is open)",
          pid is not None and state == "gone", (pid, state, log_lines(log)))
    check("PMU 'ok' without engines: no source, said why, started only once", d.get("rc") == 0 and c.get("pmu") == "none"
          and "no engine" in c.get("pmuWhy", "") and [l for l in log_lines(log) if l.startswith("start")] == ["start " + IGPU_SLOT],
          (d.get("rc"), c, log_lines(log)))
    if pid and helper_state(pid) not in ("gone", "Z") and own_standin(pid):
        os.kill(pid, 9)

    # the helper dies between two requests: the next write meets a closed pipe (EPIPE, never SIGPIPE)
    log = os.path.join(base, "fakepmu-die.log")
    _, d = file_probe(root, 300, dict(test, TM_FAKE_PMU_MODE="die", TM_FAKE_PMU_LOG=log))
    c = (d.get("cards") or [{}])[0]
    check("PMU helper died mid-read: Task Manager lives on (no SIGPIPE death), the probe answers",
          d.get("rc") == 0 and bool(d.get("cards")), (d.get("rc"), d.get("error", "")[-300:], log_lines(log)))
    check("PMU helper died mid-read: no source any more, said why", c.get("pmu") == "none"
          and c.get("pmuWhy") == "the PMU stopped answering" and "died" in log_lines(log), (c, log_lines(log)))

    # the reader goes away (end of the probe): the destructor ends the helper (no child outlives it)
    log = os.path.join(base, "fakepmu-linger.log")

    def at_exit(pid):
        h = helper_pid(log)
        return (h, helper_state(h) if h else "no pid") if pid is None else None
    seen, d = file_probe(root, 200, dict(test, TM_FAKE_PMU_MODE="linger", TM_FAKE_PMU_LOG=log), None, at_exit)
    pid, state = seen[-1]
    check("PMU reader destroyed: its helper is ended and reaped before the program exits",
          d.get("rc") == 0 and (d.get("cards") or [{}])[0].get("pmu") == "helper" and pid is not None and state == "gone",
          (d.get("rc"), pid, state, d.get("cards")))
    if pid and helper_state(pid) not in ("gone", "Z") and own_standin(pid):
        os.kill(pid, 9)
    f.close()

    # the helper itself: a capability drop the kernel refuses stops it (events closed, nothing answered)
    if check("capability-drop stand-in built", os.path.exists(CAPFAIL), CAPFAIL):
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        fake = tree(base, "none", "pmu-capfail")
        ev = os.path.join(fake, "sys", "bus", "event_source", "devices", "i915")
        put(os.path.join(ev, "type"), "4242\n")
        put(os.path.join(ev, "cpumask"), "0\n")
        env.update(NFUA_GPU_ROOT=fake, LD_PRELOAD=CAPFAIL)
        p = subprocess.run([PMU_HELPER, IGPU_SLOT], env=env, capture_output=True, text=True, timeout=10)
        check("PMU helper: the stand-in alone changes nothing ('no busy events missing', exit 3)",
              p.returncode == 3 and p.stdout.strip() == "no busy events missing", (p.returncode, p.stdout))
        for var, what in (("TM_FAIL_CAPSET", "capset"), ("TM_FAIL_NNP", "PR_SET_NO_NEW_PRIVS")):
            p = subprocess.run([PMU_HELPER, IGPU_SLOT], env=dict(env, **{var: "1"}), input="r\nr\n",
                               capture_output=True, text=True, timeout=10)
            check(f"PMU helper: {what} refused -> it stops ('no capabilities not dropped', exit 5), answers nothing",
                  p.returncode == 5 and p.stdout == "no capabilities not dropped\n", (p.returncode, p.stdout))

        # N-17 audit: PMU helper accepts only 1 valid PCI slot arg, opens only fixed i915 engine busy counters
        # (no arbitrary event/address/pid/sampling), honors NFUA_GPU_ROOT only when !AT_SECURE, drops caps first,
        # and treats stdin strictly as read triggers.
        for bad_args in ([], [IGPU_SLOT, "--event=0"], ["0000:00:02.0;id"], ["i915/rcs0-busy/"]):
            p = subprocess.run([PMU_HELPER] + bad_args, env=env, capture_output=True, text=True, timeout=10)
            check(f"PMU helper N-17: rejects invalid/extra args {bad_args!r}",
                  p.returncode == 2 and p.stdout.startswith("no usage:"), (p.returncode, p.stdout))

        perf_fake = tree(base, "none", "pmu-n17")
        ev_n17 = os.path.join(perf_fake, "sys", "bus", "event_source", "devices", "i915")
        put(os.path.join(ev_n17, "type"), "77\n")
        put(os.path.join(ev_n17, "cpumask"), "0\n")
        put(os.path.join(ev_n17, "events", "rcs0-busy"), "config=0x11\n")
        put(os.path.join(ev_n17, "events", "vcs0-busy"), "config=0x13\n")
        perf_log = os.path.join(base, "pmu-perf.log")
        n17_env = dict(env, NFUA_GPU_ROOT=perf_fake, TM_LOG_PERF=perf_log, TM_FAKE_PERF_FD="1")
        p = subprocess.run([PMU_HELPER, IGPU_SLOT], env=n17_env,
                           input="event=0xdeadbeef\n/proc/kcore\n", capture_output=True, text=True, timeout=10)
        lines = [l for l in log_lines(perf_log) if l]
        perf_lines = [l for l in lines if l.startswith("perf ")]
        check("PMU helper N-17: opens fixed i915 busy events only, drops caps before serving stdin",
              p.returncode == 0 and p.stdout == "ok rcs0 vcs0\n0 0\n0 0\n"
              and lines == perf_lines + ["capset", "nnp"]
              and perf_lines == [
                  "perf type=77 config=17 pid=-1 cpu=0 group=-1 flags=0x8 sample_type=0 sample_period=0 bp_addr=0 bp_type=0 bp_len=0 read_format=0",
                  "perf type=77 config=19 pid=-1 cpu=0 group=-1 flags=0x8 sample_type=0 sample_period=0 bp_addr=0 bp_type=0 bp_len=0 read_format=0",
              ],
              (p.returncode, p.stdout, lines))

        perf_log_sec = os.path.join(base, "pmu-perf-sec.log")
        p = subprocess.run([PMU_HELPER, IGPU_SLOT], env=dict(n17_env, TM_FAKE_AT_SECURE="1", TM_LOG_PERF=perf_log_sec),
                           input="\n", capture_output=True, text=True, timeout=10)
        sec_perf = [l for l in log_lines(perf_log_sec) if l.startswith("perf ")]
        check("PMU helper N-17: AT_SECURE=1 ignores NFUA_GPU_ROOT (does not open fake root's PMU)",
              not any("type=77 " in l for l in sec_perf), (p.returncode, p.stdout, sec_perf))


# ---------------------------------------------------------------- files a driver does not have: looked for once
OPENCOUNT = os.path.join(BUILD, "libtm-opencount.so")


def counted_opens(root, steps):
    """Runs the step probe with the open-counting stand-in; returns ({path: [errno, ...]}, steps)."""
    log = os.path.join(root + "-opens.log")
    st = steps_probe(root, steps, extra_env={"LD_PRELOAD": OPENCOUNT, "TM_OPEN_LOG": log, "TM_OPEN_PREFIX": root + "/"})
    seen = {}
    try:
        for line in open(log):
            err, path = line.rstrip("\n").split(" ", 1)
            if not path.endswith("/step-wait"):
                seen.setdefault(path[len(root) + 1:], []).append(int(err))
    except OSError:
        pass
    return seen, st


def test_no_polling(base):
    """An Intel laptop iGPU (no hwmon, product name, PCIe link or boot_vga) and an AMD APU whose hwmon has only a
    temperature: over seven updates (open window: card rescans; then hidden) every missing file is asked once."""
    root = tree(base, "none", "nopoll")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, None, I915_FILES)
    card(root, 1, "0x1002", "amdgpu", "0000:05:00.0", 1, APU_FILES)
    seen, st = counted_opens(root, "o,o,o,o,o,h,h")
    missing = {p: e for p, e in seen.items() if any(x == 2 for x in e)}            # ENOENT
    repeated = {p: len(e) for p, e in missing.items() if len(e) > 1}
    check("no polling: the stand-in counted the opens (check of the check: the clock is read at every update)",
          len(st) == 7 and len(seen.get("sys/class/drm/card0/gt_act_freq_mhz", [])) == 7
          and len(seen.get("sys/class/drm/card1/device/hwmon/hwmon1/temp1_input", [])) == 7, (len(st), sorted(seen)[:20]))
    check("no polling: files the drivers lack were found missing (hwmon power / fan, product name, link, boot_vga)",
          {"sys/class/drm/card1/device/hwmon/hwmon1/pwm1", "sys/class/drm/card1/device/hwmon/hwmon1/power1_average",
           "sys/class/drm/card0/device/product_name", "sys/class/drm/card0/device/hwmon",
           "sys/class/drm/card0/device/boot_vga"} <= set(missing), sorted(missing))
    check("no polling: every missing file asked once in seven updates and four card rescans", not repeated, repeated)

    # a card that appears under a name another card had gets its files asked afresh
    root = tree(base, "none", "nopoll-swap")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, None, I915_FILES)

    def between(k):
        import shutil
        shutil.rmtree(os.path.join(root, "sys", "class", "drm", "card0"))
        card(root, 0, "0x1002", "amdgpu", AMD_SLOT, 1, AMD_FILES)
    st = steps_probe(root, "o,wo", between)
    c = step_card(st, 1, 0)
    check("no polling: another device under the same card name is read in full", c.get("driver") == "amdgpu"
          and c.get("powerW") == 120 and c.get("pcieGen") == 4 and c.get("fanPct") is not None, c)


# ---------------------------------------------------------------- laptop iGPUs: shared memory, video engines, idle clock
def xe_sys_client(slot, client, system_kib):
    return lambda t: (f"drm-driver:\txe\ndrm-pdev:\t{slot}\ndrm-client-id:\t{client}\n"
                      f"drm-total-system:\t{system_kib} KiB\ndrm-resident-system:\t{system_kib} KiB\n"
                      f"drm-total-gtt:\t0\ndrm-resident-gtt:\t0\n"
                      f"drm-cycles-rcs:\t{int(t * 1e9 * 0.1)}\ndrm-total-cycles-rcs:\t{int(t * 1e9) + 1}\n")


def test_igpu_reader(base):
    root = tree(base, "intel-i915", "igpu-mem")
    f = Fdinfo(root)
    f.add(4401, [5], i915_client(IGPU_SLOT, 31, render=0.2, system_kib=400 * 1024))
    f.add(4402, [6], i915_client(IGPU_SLOT, 32, video=0.5, system_kib=20 * 1024))
    f.add(4403, [7], i915_client(IGPU_SLOT, 32, video=0.5, system_kib=20 * 1024))   # the same client again (another process)
    f.add(4404, [8], i915_client(IGPU_SLOT, 33, enhance=0.3))
    f.start()
    try:
        d = probe(root, 1000)
    finally:
        f.close()
    pr, c = d.get("procs", {}), (d.get("cards") or [{}])[0]
    check("i915: per-process shared GPU memory = drm-resident-system0 (not stolen, not total)",
          pr.get("4401", {}).get("sharedKb") == 400 * 1024 and pr.get("4402", {}).get("sharedKb") == 20 * 1024
          and pr.get("4401", {}).get("vramKb") == 0, pr)
    check("i915: the card's clients hold 420 MB (a client shared by two processes once)",
          c.get("clientSharedKb") == 420 * 1024, c.get("clientSharedKb"))
    check("i915: video = Video (7), video-enhance = Video Enhance (8)",
          pr.get("4402", {}).get("engine") == 7 and pr.get("4404", {}).get("engine") == 8, pr)

    root = tree(base, "intel-xe", "igpu-xe-mem")
    f = Fdinfo(root)
    f.add(4501, [4], xe_sys_client(IGPU_SLOT, 41, 96 * 1024))
    f.start()
    try:
        d = probe(root, 600)
    finally:
        f.close()
    check("xe: per-process shared GPU memory = drm-resident-system", d.get("procs", {}).get("4501", {}).get("sharedKb") == 96 * 1024,
          d.get("procs"))

    root = tree(base, "amd", "igpu-amd-gtt")
    f = Fdinfo(root)
    f.add(4601, [5], amd_client(AMD_SLOT, 51, gfx=0.1))
    f.start()
    try:
        d = probe(root, 600)
    finally:
        f.close()
    p = d.get("procs", {}).get("4601", {})
    check("amdgpu: GTT (drm-memory-gtt) is the process's shared GPU memory, VRAM its dedicated memory",
          p.get("sharedKb") == 2048 and p.get("vramKb") == 4096 and p.get("engine") == 1, p)

    root = tree(base, "none", "igpu-idle")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, {"gt_act_freq_mhz": "0\n", "gt_cur_freq_mhz": "300\n"})
    card(root, 1, "0x8086", "xe", "0000:00:03.0", 0, {"device/tile0/gt0/freq0/act_freq": "0\n",
                                                     "device/tile0/gt0/freq0/cur_freq": "600\n"})
    cs = {c["card"]: c for c in probe(root).get("cards", [])}
    check("i915 / xe in RC6 (actual clock 0): idle, not the requested clock",
          cs.get(0, {}).get("gfxIdle") is True and cs.get(0, {}).get("gfxMHz") == 0
          and cs.get(1, {}).get("gfxIdle") is True, cs)


THROTTLE_REASONS = ("status", "pl1", "pl2", "pl4", "prochot", "ratl", "thermal", "vr_tdc", "vr_thermalert")


def i915_throttle(root, n, **on):
    for r in THROTTLE_REASONS:
        put(os.path.join(root, "sys", "class", "drm", f"card{n}", "gt", "gt0", f"throttle_reason_{r}"), f"{int(on.get(r, 0))}\n")


def test_throttle_reader(base):
    root = tree(base, "none", "thr")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES)
    i915_throttle(root, 0, status=1, pl4=1)
    card(root, 1, "0x8086", "xe", "0000:00:03.0", 0, dict(XE_FILES, **{
        "device/tile0/gt0/freq0/throttle/status": "1\n", "device/tile0/gt0/freq0/throttle/reason_pl1": "0\n",
        "device/tile0/gt0/freq0/throttle/reason_thermal": "1\n"}))
    card(root, 2, "0x1002", "amdgpu", AMD_SLOT, 0, AMD_FILES)
    cs = {c["card"]: c for c in probe(root).get("cards", [])}
    check("throttle: i915 gt/gt0/throttle_reason_* read (pl4 + status on)",
          cs.get(0, {}).get("throttle") == {r: r in ("status", "pl4") for r in THROTTLE_REASONS}, cs.get(0, {}).get("throttle"))
    check("throttle: xe freq0/throttle/status + reason_*", cs.get(1, {}).get("throttle") == {"status": True, "pl1": False, "thermal": True},
          cs.get(1, {}).get("throttle"))
    check("throttle: other drivers: none", cs.get(2, {}).get("throttle") is None, cs.get(2, {}).get("throttle"))


def test_igpu_window(base):
    """An Intel laptop (i915 iGPU only): Video / Video Enhance places, idle clock, shared GPU memory."""
    root = tree(base, "none", "gui-igpu")
    card(root, 0, "0x8086", "i915", IGPU_SLOT, 1, {"gt_act_freq_mhz": "0\n", "gt_cur_freq_mhz": "300\n",
                                                  "device/power/runtime_status": "active\n"})
    i915_throttle(root, 0)
    f = Fdinfo(root)
    s = session(root)
    try:
        pid = s.spawn(["sleep", "300"]).pid
        f.add(pid, [4], i915_client(IGPU_SLOT, 9, render=0.1, video=0.6, capacity=1, system_kib=400 * 1024))
        f.start()
        s.tab("performance")
        pg = page(s, "gpu", lambda p: p.get("stats", {}).get("Shared GPU memory:") not in (None, DASH), 12)
        st = pg.get("stats", {})
        check("igpu window: no power file: the power graph is left out, the last graph shown carries the time line",
              pg.get("shown") == [True] * 5 + [False] and pg.get("footers") == [False] * 4 + [True, False], (pg.get("shown"), pg.get("footers")))
        check("igpu window: the video places are Video Enhance / Video",
              pg.get("captions", [])[:4] == ["3D", "Copy", "Video Enhance", "Video"], pg.get("captions"))
        check("igpu window: Throttling: No", st.get("Throttling:") == "No", st)
        i915_throttle(root, 0, status=1, pl1=1, pl4=1)
        pg2 = page(s, "gpu", lambda p: p.get("stats", {}).get("Throttling:", "No") != "No", 8)
        check("igpu window: power limits named", pg2.get("stats", {}).get("Throttling:") == "Yes, power limit (PL1, PL4)", pg2.get("stats"))
        i915_throttle(root, 0, status=1, thermal=1, vr_tdc=1)
        pg2 = page(s, "gpu", lambda p: "temperature" in p.get("stats", {}).get("Throttling:", ""), 8)
        check("igpu window: temperature and current limit", pg2.get("stats", {}).get("Throttling:") == "Yes, temperature, current limit",
              pg2.get("stats"))
        check("igpu window: clock 'Idle' in RC6, shared GPU memory of the clients", st.get("Clock speeds") == "Idle"
              and st.get("Shared GPU memory:") == "0.4 GB", st)
        put(os.path.join(root, "sys", "class", "drm", "card0", "gt_act_freq_mhz"), "1350\n")
        pg = page(s, "gpu", lambda p: p.get("stats", {}).get("Clock speeds") != "Idle", 8)
        check("igpu window: busy again: one clock, '1350 MHz'", pg.get("stats", {}).get("Clock speeds") == "1350 MHz", pg.get("stats"))
        s.tab("details")
        r = detail_row(s, pid, lambda r: r.get("gpuEngine") == "GPU 0 - Video" and r.get("sharedGpuKb"))
        check("igpu window: the process: engine 'GPU 0 - Video', shared GPU memory 400 MB",
              r.get("gpuEngine") == "GPU 0 - Video" and r.get("sharedGpuKb") == 400 * 1024 and r.get("vramKb") == 0, r)
        cols = s.dump().get("data", {}).get("columns", [])
        check("igpu window: the Shared GPU memory column is there to choose, hidden at first",
              "Shared GPU memory" not in cols and "Name" in cols, cols)
    finally:
        f.close()
        s.close()


OLD_HEADER = r"""
import base64, sys
from PyQt6.QtGui import QStandardItemModel
from PyQt6.QtWidgets import QApplication, QTreeView
app = QApplication([])
m = QStandardItemModel(0, 24)          # the Details columns of before Shared GPU memory (24)
v = QTreeView()
v.setModel(m)
h = v.header()
h.setSectionsMovable(True)
h.setStretchLastSection(True)
for i in range(24):
    h.resizeSection(i, 100 + i)
for c in (5, 7, 10, 11, 12, 13, 14, 15, 16, 18, 20, 21, 22):   # hidden; GPU (17) and Dedicated GPU memory (19) shown
    h.hideSection(c)
h.moveSection(h.visualIndex(23), 1)    # Command line moved to the second place
sys.stdout.write(bytes(h.saveState().toBase64()).decode())
"""


def test_shared_column(base):
    """A Details header saved before the Shared GPU memory column existed (made with Qt itself, 24 columns):
    the user's columns, order and widths stay, the new column is hidden, right after Dedicated GPU memory,
    and every later start restores the header (a state saved from Qt's own merge did not restore)."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER",
                                                            "QT_QPA_PLATFORMTHEME", "DBUS_SESSION_BUS_ADDRESS")}
    # no session bus at all: Qt's theme asked the portal for its colour scheme, which D-Bus-activated the
    # desktop portal (and through it a live file dialog backend that aborted without a display, 2026-11-26)
    env.update(QT_QPA_PLATFORM="offscreen", QT_NO_XDG_DESKTOP_PORTAL="1", DBUS_SESSION_BUS_ADDRESS="disabled:")
    p = subprocess.run([sys.executable, "-I", "-c", OLD_HEADER], env=env, capture_output=True, text=True, timeout=60)
    old = p.stdout.strip()
    if not check("shared column: an old 24-column header made with Qt", p.returncode == 0 and len(old) > 100, p.stderr[-300:]):
        return
    s = Session()
    try:
        d = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "config.ini"), "w") as f:
            f.write(f'[General]\ndefaultTab=details\n[details]\nheader="@ByteArray({old})"\n')
        want = ["Name", "Command line", "PID", "Status", "User name", "CPU", "Memory (private)", "Threads", "Priority",
                "GPU", "Dedicated GPU memory"]
        orders = []
        for _ in range(3):
            s.start()
            s.tab("details")
            orders.append(s.dump().get("data", {}).get("columnOrder"))
            s.client("--quit")
            s.app.wait(5)
        check("shared column: the old header's columns and order kept, the new column hidden, over three starts",
              orders == [want] * 3, orders)
        s.start()
        s.tab("details")
        s.tm("tabcmd", "column", "Shared GPU memory", "1")
        s.client("--quit")
        s.app.wait(5)
        s.start()
        s.tab("details")
        got = s.dump().get("data", {}).get("columnOrder")
        check("shared column: shown by the user, it comes right after Dedicated GPU memory and stays",
              got == want + ["Shared GPU memory"], got)
    finally:
        s.close()


# ---------------------------------------------------------------- in the window
def nvml_file(base, lines):
    path = os.path.join(base, "nvml.txt")
    put(path, "driver 595.10\n" + "".join(l + "\n" for l in lines))
    return path


def session(root, nvml=None):
    env = {"NFUA_GPU_ROOT": root}
    if nvml:
        env.update(NFUA_TASKMGR_TEST_NVML=FAKE_NVML, TM_FAKE_NVML=nvml)
    s = Session(extra_env=env)
    s.start()
    return s


def devices(s):
    return {d["id"]: d for d in s.dump().get("data", {}).get("devices", [])}


def page(s, gid, want=None, timeout=8):
    def get():
        s.tm("tabcmd", "select", gid)          # (again: the page may be registered only with the next reading)
        p = s.dump().get("data", {}).get("page", {})
        return p if p.get("gpu") == gid and (want is None or want(p)) else None
    return wait_for(get, timeout, 0.2) or s.dump().get("data", {}).get("page", {})


def detail_row(s, pid, want, timeout=12):
    def get():
        s.tm("tabcmd", "select", pid)
        r = s.dump().get("data", {}).get("currentRow") or {}
        return r if r.get("pid") == pid and want(r) else None
    return wait_for(get, timeout, 0.3) or (s.dump().get("data", {}).get("currentRow") or {})


NV_STATS = ("Utilization", "Dedicated GPU memory", "GPU Temperature", "Power draw", "Fan speed", "Clock speeds",
            "Driver version:", "Shared GPU memory:", "PCIe link:", "PCIe traffic:", "Power limit:")


def test_nvidia_only(base):
    """An NVIDIA-only desktop (like this PC): one GPU 0 page, exactly the layout and numbers as before."""
    root = tree(base, "gui-nvidia")
    card(root, 1, "0x10de", "nvidia", DGPU_SLOT, 1, {"device/power/runtime_status": "active\n"})   # as this PC's card
    put(os.path.join(root, "dev", "nvidiactl"), "")
    nv = nvml_file(os.path.join(base, "gui-nvidia"), [
        f"dev bus={DGPU_SLOT} name=NVIDIA_GeForce_RTX_4070_Ti util=37 mem=12 enc=3 dec=5 used=2048 total=12282 temp=55 power=30 limit=240 fan=30 gfx=2610 memclk=10501 gen=4 width=16"])
    s = session(root, nv)
    try:
        sleeper = s.spawn(["sleep", "300"]).pid
        put(nv, open(nv).read() + f"proc dev=0 pid={sleeper} vram=300 sm=40\n")
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if "gpu" in d and d["gpu"].get("line1") else None)(devices(s)), 10) or devices(s)
        gpus = [i for i in devs if i.startswith("gpu")]
        check("nvidia only: one GPU entry, GPU 0", gpus == ["gpu"] and devs["gpu"]["title"] == "GPU 0", devs)
        check("nvidia only: list rows as before", devs.get("gpu", {}).get("line1") == "NVIDIA GeForce RTX 4070 Ti"
              and devs["gpu"].get("line2") == "37% (55 °C)  30 W", devs.get("gpu"))
        pg = page(s, "gpu", lambda p: p.get("stats", {}).get("Driver version:"))
        st = pg.get("stats", {})
        check("nvidia only: page title, name and every stat as before",
              pg.get("title") == "GPU 0" and pg.get("model") == "NVIDIA GeForce RTX 4070 Ti" and all(k in st for k in NV_STATS)
              and st["Utilization"] == "37%" and st["Dedicated GPU memory"] == "2.0/12.0 GB" and st["GPU Temperature"] == "55 °C"
              and st["Power draw"] == "30 W" and st["Fan speed"] == "30%" and st["Clock speeds"] == "2610 / 10501 MHz"
              and st["Driver version:"] == "595.10" and st["Shared GPU memory:"] == "Not used by the Linux driver"
              and st["PCIe link:"] == "Gen 4 x16" and st["Power limit:"] == "240 W" and DASH not in json.dumps(st), st)
        check("nvidia only: six graph places, default order, nothing greyed",
              pg.get("slots") == ["3d", "copy", "enc", "dec", "vram", "power"] and not any(pg.get("overlays", ["?"])), pg)
        check("nvidia only: exactly the stats of before (no Throttling line), every graph shown, the video places as before",
              sorted(st) == sorted(NV_STATS) and pg.get("shown") == [True] * 6 and pg.get("footers") == [False] * 5 + [True]
              and pg.get("captions", [])[2:4] == ["Video Encode", "Video Decode"], (sorted(st), pg.get("shown"), pg.get("captions")))
        s.tab("details")
        row = detail_row(s, sleeper, lambda r: r.get("gpu", 0) > 0)
        check("nvidia only: per-process GPU and engine from NVML (GPU 0 - 3D)",
              row.get("gpuEngine") == "GPU 0 - 3D" and near(row.get("gpu"), 40, 0.5) and row.get("vramKb") == 300 * 1024, row)
        st = s.dump().get("stats", {})
        check("nvidia only: status GPU 0 from NVML, matched by slot", st.get("gpuPresent") and [g["id"] for g in st.get("gpus", [])] == ["gpu"]
              and st["gpus"][0]["nvml"] and st["gpus"][0]["slot"] == DGPU_SLOT, st.get("gpus"))
    finally:
        s.close()


def test_hybrid(base, kind, igpu_driver, igpu_slot, client_fn, igpu_name):
    """Laptop: iGPU (boot_vga 1) + NVIDIA dGPU with PRIME offload. GPU 0 = iGPU, GPU 1 = NVIDIA, each with
    its own numbers; a process on the iGPU (fdinfo) is credited to GPU 0, one on the dGPU (NVML) to GPU 1.
    NVML lists a second device first: matching is by PCI slot, never by NVML index."""
    root = tree(base, kind, "gui-" + kind)
    nv = nvml_file(os.path.join(base, "gui-" + kind), [
        "dev bus=0000:02:00.0 name=Other_NVIDIA util=99 used=1 total=4096",            # NVML index 0, no card in the tree
        f"dev bus={DGPU_SLOT} name=NVIDIA_GeForce_RTX_4060_Laptop_GPU util=22 used=1024 total=8192 temp=52 power=35 limit=80"])
    f = Fdinfo(root)
    s = session(root, nv)
    try:
        on_igpu = s.spawn(["sleep", "300"]).pid
        on_dgpu = s.spawn(["sleep", "300"]).pid
        f.add(on_igpu, [4], client_fn(igpu_slot))
        f.start()
        put(nv, open(nv).read() + f"proc dev=1 pid={on_dgpu} vram=500 sm=40\nproc dev=0 pid={on_igpu} vram=1 sm=99\n")
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if "gpu:1" in d and d["gpu:1"].get("line1") else None)(devices(s)), 10) or devices(s)
        gpus = sorted(i for i in devs if i.startswith("gpu"))
        check(f"{kind}: two GPU entries, GPU 0 and GPU 1", gpus == ["gpu", "gpu:1"]
              and devs["gpu"]["title"] == "GPU 0" and devs["gpu:1"]["title"] == "GPU 1", devs)
        check(f"{kind}: GPU 0 is the integrated {igpu_driver} card, GPU 1 the NVIDIA one (matched by slot)",
              devs.get("gpu", {}).get("line1") == igpu_name and devs.get("gpu:1", {}).get("line1") == "NVIDIA GeForce RTX 4060 Laptop GPU"
              and devs["gpu:1"].get("line2") == "22% (52 °C)  35 W", devs)
        p1 = page(s, "gpu:1", lambda p: p.get("stats", {}).get("Driver version:"))
        st1 = p1.get("stats", {})
        check(f"{kind}: GPU 1 page has the NVIDIA numbers", p1.get("title") == "GPU 1" and st1.get("Utilization") == "22%"
              and st1.get("Dedicated GPU memory") == "1.0/8.0 GB" and st1.get("Power limit:") == "80 W", st1)
        p0 = page(s, "gpu", lambda p: p.get("stats", {}).get("Driver version:") and p.get("stats", {}).get("Utilization") not in (None, DASH), 12)
        st0 = p0.get("stats", {})
        check(f"{kind}: GPU 0 page has the {igpu_driver} numbers; what the driver does not report is left out",
              p0.get("title") == "GPU 0" and st0.get("Driver version:") == igpu_driver and "PCIe traffic:" not in st0
              and "Power draw" not in st0 and "Power limit:" not in st0 and DASH not in st0.values(), st0)
        s.tab("details")
        # each refresh is a new sample: the stand-in's counter thread (20 ms ticks) lags under a loaded machine,
        # so one sample can read low (31 % twice on 2026-11-21 while other suites ran); wait for one in range
        r0 = detail_row(s, on_igpu, lambda r: r.get("gpuEngine") == "GPU 0 - 3D" and near(r.get("gpu"), 40, 8))
        check(f"{kind}: the process on the iGPU is credited to GPU 0 (fdinfo)",
              r0.get("gpuEngine") == "GPU 0 - 3D" and near(r0.get("gpu"), 40, 8), r0)
        r1 = detail_row(s, on_dgpu, lambda r: r.get("gpu", 0) > 0)
        check(f"{kind}: the process on the dGPU is credited to GPU 1 (NVML device with the card's slot)",
              r1.get("gpuEngine") == "GPU 1 - 3D" and near(r1.get("gpu"), 40, 0.5) and r1.get("vramKb") == 500 * 1024, r1)
        st = s.dump().get("stats", {})
        check(f"{kind}: the unmatched NVML device is not listed with a stand-in tree",
              [(g["id"], g["nvml"], g["slot"]) for g in st.get("gpus", [])] == [("gpu", False, igpu_slot), ("gpu:1", True, DGPU_SLOT)], st.get("gpus"))
    finally:
        f.close()
        s.close()


def test_amd_page(base):
    root = tree(base, "amd", "gui-amd")
    s = session(root)
    try:
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if "gpu" in d else None)(devices(s)), 8) or devices(s)
        check("amd: one GPU entry with name and line", devs.get("gpu", {}).get("line1") == "AMD Radeon RX 7600"
              and devs["gpu"].get("line2") == "45% (61 °C)  120 W", devs.get("gpu"))
        pg = page(s, "gpu", lambda p: p.get("stats", {}).get("Utilization") == "45%")
        st = pg.get("stats", {})
        check("amd: every number amdgpu gives", st.get("Utilization") == "45%" and st.get("Dedicated GPU memory") == "2.0/8.0 GB"
              and st.get("GPU Temperature") == "61 °C" and st.get("Power draw") == "120 W" and st.get("Fan speed") == "50%"
              and st.get("Clock speeds") == "2400 / 1000 MHz" and st.get("Driver version:") == "amdgpu"
              and st.get("Shared GPU memory:") == "1.0/16.0 GB" and st.get("PCIe link:") == "Gen 4 x16"
              and st.get("Power limit:") == "200 W" and "PCIe traffic:" not in st, st)
        check("amd: no graph greyed", not any(pg.get("overlays", ["?"])) and pg.get("overflow", 1) <= 0, pg.get("overlays"))
        check("amd: every graph shown (power and fan files there)", pg.get("shown") == [True] * 6, pg.get("shown"))
        check("amd: no Throttling line", "Throttling:" not in st, st)
        s.tm("tabcmd", "gpuslot", 1, "fan", "gpu")
        pg = page(s, "gpu", lambda p: p.get("slots", [""])[1] == "fan")
        check("amd: graph places can be chosen on any GPU page", pg.get("captions", ["", ""])[1] == "Fan speed", pg.get("captions"))
        s.tm("tabcmd", "gpuslot", 1, "copy", "gpu")
        hk = s.dump().get("stats", {})
        check("amd: no NVIDIA helper without an NVIDIA card", not any(
            open(f"/proc/{p}/comm").read().strip() == "nfua-taskmgr-gp"
            for p in subprocess.run(["pgrep", "-P", str(s.app_pid())], capture_output=True, text=True).stdout.split()), hk.get("gpus"))
    finally:
        s.close()


def test_amd_amd(base):
    root = tree(base, "hybrid-amd-amd", "gui-amd-amd")
    s = session(root)
    try:
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if "gpu:1" in d else None)(devices(s)), 8) or devices(s)
        check("hybrid-amd-amd: GPU 0 = APU, GPU 1 = discrete card", devs.get("gpu", {}).get("line1") == "AMD Radeon graphics"
              and devs.get("gpu", {}).get("line2") == "12% (48 °C)" and devs.get("gpu:1", {}).get("line1") == "AMD Radeon RX 7600", devs)
        p0 = page(s, "gpu", lambda p: p.get("stats", {}).get("Utilization"))
        st = p0.get("stats", {})
        check("hybrid-amd-amd: APU page numbers; the power / fan tiles and the power graph it does not report are left out",
              st.get("Utilization") == "12%" and st.get("Dedicated GPU memory") == "0.4/0.5 GB"
              and "Power draw" not in st and "Fan speed" not in st and "power" in p0.get("slots", [])
              and p0["shown"][p0["slots"].index("power")] is False
              and not any(o for o, on in zip(p0.get("overlays", []), p0.get("shown", [])) if on), (st, p0.get("shown"), p0.get("overlays")))
    finally:
        s.close()


def test_partial(base):
    root = tree(base, "partial", "gui-partial")
    s = session(root)
    try:
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if "gpu" in d else None)(devices(s)), 8) or devices(s)
        check("partial: listed, line shows a dash", devs.get("gpu", {}).get("line2") == DASH, devs.get("gpu"))
        pg = page(s, "gpu", lambda p: p.get("stats", {}).get("Utilization"))
        st = pg.get("stats", {})
        big = ("Utilization", "Dedicated GPU memory", "GPU Temperature", "Power draw", "Fan speed", "Clock speeds")
        check("partial: Utilization a dash, the tiles and rows it does not report left out",
              st.get("Utilization") == DASH and not any(k in st for k in big[1:]) and "Shared GPU memory:" not in st
              and st.get("Driver version:") == "amdgpu", st)
        check("partial: one graph place stays (nothing reported at all) and says the driver does not report it",
              pg.get("shown") == [True] + [False] * 5
              and all(o.startswith("Not reported by the amdgpu driver") for o in pg.get("overlays", [""])), (pg.get("shown"), pg.get("overlays")))
        check("partial: nothing went wrong", s.app.poll() is None and "Traceback" not in s.stderr(), s.stderr()[-300:])
    finally:
        s.close()


def test_xe_window(base):
    root = tree(base, "intel-xe", "gui-xe")
    f = Fdinfo(root)
    s = session(root)
    try:
        pid = s.spawn(["sleep", "300"]).pid
        f.add(pid, [6], xe_client(IGPU_SLOT, 5, 0.25))
        f.start()
        s.tab("performance")
        pg = page(s, "gpu", lambda p: p.get("stats", {}).get("Utilization") == "25%", 12)
        st = pg.get("stats", {})
        check("intel-xe: utilisation from the fdinfo cycle counters, clock from freq0",
              st.get("Utilization") == "25%" and st.get("Clock speeds") == "1300 MHz", st)
        s.tab("details")
        r = detail_row(s, pid, lambda r: r.get("gpuEngine") == "GPU 0 - 3D" and r.get("gpu", 0) > 20)
        check("intel-xe: per-process engine and memory", r.get("gpuEngine") == "GPU 0 - 3D" and near(r.get("gpu"), 25, 1)
              and r.get("vramKb") == 8192, r)
    finally:
        f.close()
        s.close()


def test_no_gpu(base):
    for kind in ("none", "virtio"):
        root = tree(base, kind, "gui-" + kind)
        s = session(root)
        try:
            s.tab("performance")
            time.sleep(1.5)
            ids = list(devices(s))
            st = s.dump().get("stats", {})
            check(f"{kind}: no GPU entry, no error", "cpu" in ids and not any(i.startswith("gpu") for i in ids)
                  and st.get("gpus") == [] and not st.get("gpuPresent") and s.app.poll() is None, (ids, st.get("gpus")))
        finally:
            s.close()


# ---------------------------------------------------------------- NVIDIA detection and sleeping NVIDIA GPUs (audit H-19)
OTHER_SLOT = "0000:02:00.0"


def nvml_log(path):
    try:
        with open(path) as f:
            return f.read().split()
    except FileNotFoundError:
        return []


def test_nvidia_detection(base):
    """NVIDIA's driver counts only by its own GPU list or a card bound to it, never by dev/nvidiactl."""
    def case(folder, build):
        root = tree(base, "none", folder)
        build(root)
        return probe(root)

    d = case("det-stale-node", lambda r: (card(r, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES),
                                          put(os.path.join(r, "dev", "nvidiactl"), "")))
    check("detect: a stale dev/nvidiactl on an Intel laptop is no NVIDIA driver", d.get("nvidia") is False
          and [c["driver"] for c in d.get("cards", [])] == ["i915"], d)
    d = case("det-empty-list", lambda r: (card(r, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES),
                                          os.makedirs(os.path.join(r, "proc", "driver", "nvidia", "gpus")),
                                          put(os.path.join(r, "dev", "nvidiactl"), "")))
    check("detect: an empty proc/driver/nvidia/gpus (+ the node) is no NVIDIA GPU", d.get("nvidia") is False, d)
    d = case("det-nouveau", lambda r: (card(r, 0, "0x10de", "nouveau", DGPU_SLOT, 1),
                                       put(os.path.join(r, "dev", "nvidiactl"), "")))
    check("detect: an NVIDIA card on nouveau is no NVIDIA driver (fdinfo path)", d.get("nvidia") is False
          and [c["driver"] for c in d.get("cards", [])] == ["nouveau"], d)
    d = case("det-card", lambda r: card(r, 1, "0x10de", "nvidia", DGPU_SLOT, 1, {"device/power/runtime_status": "active\n"}))
    check("detect: a card bound to nvidia counts without the node or the driver list",
          d.get("nvidia") is True and d.get("nvidiaAsleep") is False and d.get("nvidiaWithoutCard") == [], d)
    d = case("det-proc-only", lambda r: (card(r, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES),
                                         nv_proc(r, "0000:2b:00.0", "suspended")))
    check("detect: the driver's GPU list alone counts (no nvidia-drm card); its slot and wake-free status",
          d.get("nvidia") is True and d.get("nvidiaAsleep") is True
          and d.get("nvidiaWithoutCard") == [{"slot": "0000:2b:00.0", "power": "suspended", "asleep": True}], d)
    for state, asleep in (("suspended", True), ("suspending", True), ("error", True), ("active", False)):
        d = case("det-card-" + state, lambda r: (card(r, 1, "0x10de", "nvidia", DGPU_SLOT, 0, {"device/power/runtime_status": state + "\n"}),
                                                 nv_proc(r, DGPU_SLOT)))
        check(f"detect: NVIDIA card {state}: nvidiaAsleep {asleep}", d.get("nvidia") is True and d.get("nvidiaAsleep") is asleep
              and d.get("nvidiaWithoutCard") == [], d)


def nv_session(base, folder, build, nvml_lines):
    root = tree(base, "none", folder)
    build(root)
    nv = nvml_file(root, nvml_lines)
    log = os.path.join(root, "nvml-calls.log")
    s = Session(extra_env={"NFUA_GPU_ROOT": root, "NFUA_TASKMGR_TEST_NVML": FAKE_NVML, "TM_FAKE_NVML": nv,
                           "TM_FAKE_NVML_LOG": log})
    s.start()
    return root, log, s


LAPTOP_NV = f"dev bus={DGPU_SLOT} name=NVIDIA_GeForce_RTX_4060_Laptop_GPU util=22 used=1024 total=8192 temp=52 power=35 limit=80"


def test_nvidia_stale_node_window(base):
    """Intel laptop with a stale dev/nvidiactl: the NVIDIA helper is never started, NVML never asked
    (the stand-in NVML would answer with a device, as a real one would only log "No NVIDIA GPU found")."""
    root, log, s = nv_session(base, "gui-stale-node", lambda r: (card(r, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES),
                                                               put(os.path.join(r, "dev", "nvidiactl"), "")), [LAPTOP_NV])
    try:
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu", {}).get("line1") else None)(devices(s)), 10) or devices(s)
        time.sleep(3)
        st = s.dump().get("stats", {})
        check("stale node: one GPU (the Intel one), no NVIDIA error", [g.get("id") for g in st.get("gpus", [])] == ["gpu"]
              and devs.get("gpu", {}).get("line1") == "Intel graphics" and not st.get("gpuError"), (devs, st.get("gpus"), st.get("gpuError")))
        check("stale node: NVML never asked (no helper start, no nvmlInit)", nvml_log(log) == [], nvml_log(log))
    finally:
        s.close()


def test_nvidia_sleep_window(base):
    """Laptop i915 + NVIDIA dGPU with runtime PM: asleep at the start = NVML never asked, GPU 1 powered down;
    awake = NVML numbers as before; asleep again = no further NVML call, NVML's name kept; error = Unavailable."""
    root, log, s = nv_session(base, "gui-nv-sleep", lambda r: (card(r, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES),
                                                              card(r, 1, "0x10de", "nvidia", DGPU_SLOT, 0,
                                                                   {"device/power/runtime_status": "suspended\n"}),
                                                              nv_proc(r, DGPU_SLOT)), [LAPTOP_NV])
    try:
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") else None)(devices(s)), 10) or devices(s)
        time.sleep(2.5)
        devs = devices(s)
        check("nvidia asleep: GPU 1 powered down, plain name, GPU 0 as before",
              devs.get("gpu:1", {}).get("line1") == "NVIDIA GPU" and devs["gpu:1"].get("line2") == "Powered down"
              and devs.get("gpu", {}).get("line1") == "Intel graphics", devs)
        pg = page(s, "gpu:1", lambda p: p.get("stats", {}).get("Utilization"))
        st = pg.get("stats", {})
        check("nvidia asleep: GPU 1 page: dashes, every graph says powered down",
              st.get("Utilization") == DASH and st.get("GPU Temperature") == DASH and st.get("PCIe link:") == DASH
              and pg.get("overlays") and all(o.startswith("Powered down") for o in pg.get("overlays", [""])), (st, pg.get("overlays")))
        gpus = s.dump().get("stats", {}).get("gpus", [])
        check("nvidia asleep: status gpus[].sleep / nvml", [(g.get("sleep"), g.get("nvml")) for g in gpus] == [(0, False), (1, False)], gpus)
        check("nvidia asleep: NVML never asked (no helper start, no nvmlInit, no query)", nvml_log(log) == [], nvml_log(log))

        set_power(root, 1, "active")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") == "22% (52 °C)  35 W" else None)(devices(s)), 10) or devices(s)
        check("nvidia awake: GPU 1 has NVML's name and numbers (as before)",
              devs.get("gpu:1", {}).get("line1") == "NVIDIA GeForce RTX 4060 Laptop GPU"
              and devs["gpu:1"].get("line2") == "22% (52 °C)  35 W", devs.get("gpu:1"))
        calls = nvml_log(log)
        check("nvidia awake: NVML started and asked", "init" in calls and "util" in calls, calls)

        set_power(root, 1, "suspended")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") == "Powered down" else None)(devices(s)), 8) or devices(s)
        time.sleep(1.5)                           # a request already on its way may still be answered
        before = len(nvml_log(log))
        time.sleep(4)
        after = nvml_log(log)
        check("nvidia asleep again: no NVML call for 4 s", len(after) == before, (before, len(after)))
        check("nvidia asleep again: powered down with the name NVML gave while awake",
              devs.get("gpu:1", {}).get("line1") == "NVIDIA GeForce RTX 4060 Laptop GPU"
              and devs["gpu:1"].get("line2") == "Powered down", devs.get("gpu:1"))
        pg = page(s, "gpu:1", lambda p: p.get("stats", {}).get("Driver version:") == "595.10"
                  and all(o.startswith("Powered down") for o in p.get("overlays", [""])))
        st = pg.get("stats", {})
        check("nvidia asleep again: page model / driver version cached, numbers dashes",
              pg.get("model") == "NVIDIA GeForce RTX 4060 Laptop GPU" and st.get("Driver version:") == "595.10"
              and st.get("Utilization") == DASH and st.get("Power limit:") == DASH, (pg.get("model"), st))

        set_power(root, 1, "error")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") == "Unavailable" else None)(devices(s)), 8) or devices(s)
        time.sleep(2)
        check("nvidia runtime PM error: Unavailable, still no NVML call",
              devs.get("gpu:1", {}).get("line2") == "Unavailable" and len(nvml_log(log)) == before, (devs.get("gpu:1"), len(nvml_log(log)), before))
    finally:
        s.close()


def test_nvidia_sleep_cardless(base):
    """NVIDIA GPU of the driver's list without a DRM card (nvidia-drm not loaded): its PCI device's
    runtime_status gates NVML the same way; awake it is listed with NVML's numbers."""
    root, log, s = nv_session(base, "gui-nv-cardless", lambda r: (card(r, 0, "0x8086", "i915", IGPU_SLOT, 1, I915_FILES),
                                                                 nv_proc(r, DGPU_SLOT, "suspended")), [LAPTOP_NV])
    try:
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") else None)(devices(s)), 10) or devices(s)
        time.sleep(2)
        check("cardless asleep: listed as GPU 1, powered down, NVML never asked",
              devs.get("gpu:1", {}).get("line2") == "Powered down" and nvml_log(log) == [], (devs, nvml_log(log)))
        put(os.path.join(root, "sys", "bus", "pci", "devices", DGPU_SLOT, "power", "runtime_status"), "active\n")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:1", {}).get("line2") == "22% (52 °C)  35 W" else None)(devices(s)), 10) or devices(s)
        check("cardless awake: NVML's name and numbers", devs.get("gpu:1", {}).get("line1") == "NVIDIA GeForce RTX 4060 Laptop GPU"
              and devs["gpu:1"].get("line2") == "22% (52 °C)  35 W" and "init" in nvml_log(log), devs.get("gpu:1"))
    finally:
        s.close()


def test_nvidia_two_one_asleep(base):
    """Two NVIDIA GPUs, one asleep: NVML (whose start attaches every GPU) is not asked; the awake one says why."""
    root, log, s = nv_session(base, "gui-nv-two", lambda r: (card(r, 1, "0x10de", "nvidia", DGPU_SLOT, 1, {"device/power/runtime_status": "active\n"}),
                                                            card(r, 2, "0x10de", "nvidia", OTHER_SLOT, 0, {"device/power/runtime_status": "suspended\n"}),
                                                            nv_proc(r, DGPU_SLOT), nv_proc(r, OTHER_SLOT)),
                              [LAPTOP_NV, f"dev bus={OTHER_SLOT} name=Second_NVIDIA util=5"])
    try:
        s.tab("performance")
        wait_for(lambda: len(s.dump().get("stats", {}).get("gpus", [])) == 2, 10)
        time.sleep(2)
        gpus = s.dump().get("stats", {}).get("gpus", [])
        check("two NVIDIA, one asleep: awake one unread with a reason, the other powered down, NVML never asked",
              [(g.get("slot"), g.get("present"), g.get("sleep")) for g in gpus] == [(DGPU_SLOT, False, 0), (OTHER_SLOT, True, 1)]
              and "another NVIDIA GPU is powered down" in s.dump().get("stats", {}).get("gpuError", "")
              and nvml_log(log) == [], (gpus, nvml_log(log)))
    finally:
        s.close()


# ---------------------------------------------------------------- window closed, tray icon on (Wave B: laptop dGPU sleep)
def opens_since(log, pos):
    """Opens noted by the stand-in (tests/opencount.c) after byte POS of its log: [path, ...] and the new end."""
    try:
        with open(log) as f:
            f.seek(pos)
            text = f.read()
            return [ln.split(" ", 1)[1] for ln in text.splitlines() if " " in ln], pos + len(text.encode())
    except FileNotFoundError:
        return [], pos


def tray_session(base, folder, build, nvml_lines, client=None):
    root = tree(base, "none", folder)
    build(root)
    side = os.path.join(base, folder + "-side")    # the stand-in NVML's files and both logs: outside the counted tree
    nv = nvml_file(side, nvml_lines)
    nlog, olog = os.path.join(side, "nvml-calls.log"), os.path.join(side, "opens.log")
    f = Fdinfo(root)
    s = Session(extra_env={"NFUA_GPU_ROOT": root, "NFUA_TASKMGR_TEST_NVML": FAKE_NVML, "TM_FAKE_NVML": nv,
                           "TM_FAKE_NVML_LOG": nlog, "LD_PRELOAD": OPENCOUNT, "TM_OPEN_LOG": olog, "TM_OPEN_PREFIX": root + "/"})
    s.start()
    if client:
        f.add(s.spawn(["sleep", "300"]).pid, [4], client)
        f.start()
    s.client("--set", "appHistory", "false")      # no once-a-minute App history tick inside the counted time
    s.tm("option", "trayIcon", 1)
    return root, nlog, olog, f, s


def counted(s, nlog, olog, seconds):
    """GPU file opens (under the stand-in root) and NVML calls over SECONDS."""
    _, pos = opens_since(olog, 0)
    calls = len(nvml_log(nlog))
    time.sleep(seconds)
    opened, _ = opens_since(olog, pos)
    return opened, nvml_log(nlog)[calls:]


def test_tray_hidden(base):
    """Laptop (i915 iGPU = GPU 0 driving the screen, NVIDIA and AMD dGPUs awake) with only the tray icon on: while the
    window is closed no GPU file is opened and NVML is not asked at all (a reading every second keeps a dGPU from
    runtime-suspending); the tooltip has no GPU figure; open, the GPUs are read again at once at the normal rate."""
    hidden_s = 12
    root, nlog, olog, f, s = tray_session(base, "tray-laptop", lambda r: (
        card(r, 0, "0x8086", "i915", IGPU_SLOT, 1, dict(I915_FILES, **{"device/power/runtime_status": "active\n"})),
        card(r, 1, "0x10de", "nvidia", DGPU_SLOT, 0, {"device/power/runtime_status": "active\n"}),
        nv_proc(r, DGPU_SLOT),
        card(r, 2, "0x1002", "amdgpu", AMD_SLOT, 0, dict(AMD_FILES, **{"device/power/runtime_status": "active\n"}))),
        [LAPTOP_NV], i915_client(IGPU_SLOT, 7, render=0.5))
    try:
        s.tab("performance")
        devs = wait_for(lambda: (lambda d: d if d.get("gpu:2", {}).get("line2") and d.get("gpu:1", {}).get("line2") else None)(devices(s)), 10) or devices(s)
        check("tray laptop: three GPUs read with the window open", [devs.get(g, {}).get("title") for g in ("gpu", "gpu:1", "gpu:2")]
              == ["GPU 0", "GPU 1", "GPU 2"], devs)
        opened, calls = counted(s, nlog, olog, 5)
        dgpu = [p for p in opened if "/card1/" in p or "/card2/" in p]
        check("tray laptop, open: the normal rate (dGPU files and NVML every second, fdinfo read)",
              len([p for p in opened if p.endswith("card2/device/gpu_busy_percent")]) >= 4 and calls.count("util") >= 4
              and any("/fdinfo/" in p for p in opened), (len(opened), len(dgpu), calls.count("util")))
        s.client("--hide")
        time.sleep(1.5)                           # a tick already on its way
        opened, calls = counted(s, nlog, olog, hidden_s)
        check(f"tray laptop, hidden {hidden_s} s: no GPU file opened (iGPU, dGPUs, fdinfo, card list)", opened == [], opened[:12])
        check(f"tray laptop, hidden {hidden_s} s: NVML not asked at all", calls == [], calls[:12])
        d = s.dump()
        tip = d.get("trayTip", "")
        check("tray laptop, hidden: the tray copy still ticks (CPU / memory in the tooltip), no GPU figure",
              d.get("tray") is True and "CPU" in tip and "Memory" in tip and "GPU" not in tip and d.get("gpuLive") is False, (d.get("tray"), tip, d.get("gpuLive")))
        _, pos = opens_since(olog, 0)
        calls0 = len(nvml_log(nlog))
        s.client("--show")
        t0 = time.monotonic()
        back = wait_for(lambda: (lambda o: o if any(p.endswith("card2/device/gpu_busy_percent") for p in o) else None)(opens_since(olog, pos)[0]), 3, 0.05)
        took = time.monotonic() - t0
        asked = wait_for(lambda: "util" in nvml_log(nlog)[calls0:], 3)
        check("tray laptop, shown again: the GPUs are read at once (files within 1.5 s, NVML asked)", bool(back) and took < 1.5 and bool(asked), (took, bool(asked)))
        opened, calls = counted(s, nlog, olog, 4)
        check("tray laptop, shown again: the normal rate", len([p for p in opened if p.endswith("card2/device/gpu_busy_percent")]) >= 3
              and calls.count("util") >= 3, (len(opened), calls.count("util")))
        devs = devices(s)
        check("tray laptop, shown again: the numbers are back", devs.get("gpu:1", {}).get("line2") == "22% (52 °C)  35 W"
              and devs.get("gpu:2", {}).get("line2", "").startswith("45%"), (devs.get("gpu:1"), devs.get("gpu:2")))
    finally:
        f.close()
        s.close()

    # P0-10: desktop NVIDIA card (boot_vga 1) while hidden or covered by a fullscreen window:
    # NVML is NOT polled every 2 s while hidden or obscured; tooltip has CPU / Memory without GPU,
    # and the GPU helper reaps cleanly after its idle timeout.
    root, nlog, olog, f, s = tray_session(base, "tray-desktop", lambda r: (
        card(r, 1, "0x10de", "nvidia", DGPU_SLOT, 1, {"device/power/runtime_status": "active\n"}),
        put(os.path.join(r, "dev", "nvidiactl"), "")),
        [f"dev bus={DGPU_SLOT} name=NVIDIA_GeForce_RTX_4070_Ti util=37 mem=12 used=2048 total=12282 temp=55 power=30 limit=240 fan=30"])
    try:
        s.tab("performance")
        wait_for(lambda: devices(s).get("gpu", {}).get("line2"), 10)
        s.client("--hide")
        time.sleep(1.5)
        opened, calls = counted(s, nlog, olog, 8)
        check("tray desktop, hidden: NVML NOT asked at all (P0-10)", calls == [], calls[:12])
        check("tray desktop, hidden: no GPU file opened while hidden", opened == [], opened[:12])
        d = s.dump()
        tip = d.get("trayTip", "")
        check("tray desktop, hidden: tooltip has CPU / Memory without GPU figure",
              d.get("tray") is True and "CPU" in tip and "Memory" in tip and "GPU" not in tip and d.get("gpuLive") is False,
              (tip, d.get("gpuLive")))

        # Fullscreen window covering visible Task Manager also stops GPU / NVML polling (P0-10)
        s.client("--show")
        wait_for(lambda: s.dump().get("effectiveVisible") is True, 4)
        fs_script = os.path.join(base, "fs_cover.py")
        with open(fs_script, "w") as fp:
            fp.write(
                "import os, signal, sys\n"
                "os.environ['QT_QPA_PLATFORMTHEME'] = 'generic'\n"
                "os.environ.setdefault('QT_XCB_GL_INTEGRATION', 'none')\n"
                "from PyQt6.QtWidgets import QApplication, QLabel\n"
                "from PyQt6.QtCore import QTimer\n"
                "app = QApplication([sys.argv[0], '-name', 'tmfscover'])\n"
                "w = QLabel('fullscreen cover')\n"
                "w.setWindowTitle('TM Fullscreen Cover')\n"
                "w.showFullScreen()\n"
                "signal.signal(signal.SIGTERM, lambda *a: app.quit())\n"
                "t = QTimer(); t.timeout.connect(lambda: None); t.start(200)\n"
                "sys.exit(app.exec())\n"
            )
        fs_proc = s.spawn(["python3", fs_script])
        obscured = wait_for(lambda: s.dump().get("obscured") is True and s.dump().get("effectiveVisible") is False, 6)
        check("fullscreen window covering Task Manager marks it obscured (effectiveVisible=False)", bool(obscured), s.dump())
        time.sleep(1.5)
        opened, calls = counted(s, nlog, olog, 5)
        check("fullscreen-covered Task Manager: NVML NOT asked while covered (P0-10)", calls == [], calls[:12])
        check("fullscreen-covered Task Manager: no GPU file opened while covered", opened == [], opened[:12])
        fs_proc.terminate()
        fs_proc.wait(3)
        resumed = wait_for(lambda: s.dump().get("effectiveVisible") is True, 6)
        check("fullscreen closed: effectiveVisible restored", bool(resumed), s.dump())
    finally:
        f.close()
        s.close()


def main():
    if not os.path.exists(FAKE_NVML):
        check("stand-in NVML built", False, FAKE_NVML)
        return summary("gpu")
    import tempfile
    base = tempfile.mkdtemp(prefix="w10tm-gpu.")
    try:
        test_reader(base)
        test_sleep_reader(base)
        test_sleep_hidden(base)
        test_names(base)
        test_order_and_pmu(base)
        test_pmu_faults(base)
        test_igpu_reader(base)
        test_no_polling(base)
        test_throttle_reader(base)
        test_nvidia_detection(base)
        test_nvidia_only(base)
        test_hybrid(base, "hybrid-intel-nvidia", "i915", IGPU_SLOT, lambda slot: i915_client(slot, 7, render=0.8, capacity=2), "Intel graphics")
        test_hybrid(base, "hybrid-amd-nvidia", "amdgpu", "0000:05:00.0", lambda slot: amd_client(slot, 8, gfx=0.4), "AMD Radeon graphics")
        test_amd_page(base)
        test_amd_amd(base)
        test_partial(base)
        test_xe_window(base)
        test_igpu_window(base)
        test_shared_column(base)
        test_no_gpu(base)
        test_sleep_window(base)
        test_nvidia_stale_node_window(base)
        test_nvidia_sleep_window(base)
        test_nvidia_sleep_cardless(base)
        test_nvidia_two_one_asleep(base)
        test_tray_hidden(base)
    finally:
        if base.startswith(tempfile.gettempdir() + "/w10tm-gpu."):
            subprocess.run(["rm", "-rf", "--", base])
    return summary("gpu")


if __name__ == "__main__":
    sys.exit(main())
