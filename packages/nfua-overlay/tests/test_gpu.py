"""Graphics cards of every maker on stand-in sysfs / proc trees ($NFUA_GPU_ROOT, all inside the test
folder): NVIDIA unchanged (the old NVML stand-in, the same commands), AMD, Intel (i915 / xe),
hybrid laptops (Intel or AMD + NVIDIA with PRIME offload, AMD APU + AMD card: the card that renders
the game gives the numbers, NVIDIA matched by PCI bus id), no usable card (a VM, virtio), a card with
every file missing ("—", never an error); the encoder per maker (NVENC / VAAPI / processor) for
ffmpeg and gpu-screen-recorder; --plan names the maker."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import fmt, testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("gpu")
W = os.path.realpath(os.environ["W"])
TREES = os.path.join(W, "gpu-trees")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
for k in ("NFUA_GPU_ROOT", "NFUA_OVERLAY_GPU_FAKE", "NFUA_OVERLAY_ENCODER"):
    os.environ.pop(k, None)
from nfua_overlay import gpuinfo, gsr, plan, settings, stats  # noqa: E402

DASH = "\u2014"
HAVE = {"hevc_nvenc", "h264_nvenc", "av1_nvenc", "hevc_vaapi", "h264_vaapi", "av1_vaapi", "libx265", "libx264"}
NV_FULL = {"name": "GeForce Test 1000", "temp": 54, "load": 37, "vram_used": 3_300_000_000,
           "vram_total": 12_884_901_888, "clock": 2610, "fan": 30, "power": 120, "power_limit": 240}
OLD_LINE = ("GeForce Test 1000:  54 °C  ·  load 37 %  ·  memory " + fmt.size(3_300_000_000) + " / "
            + fmt.size(12_884_901_888) + "  ·  2,610 MHz  ·  fan 30 %  ·  120 W")


def inside(p):
    p = os.path.realpath(p)
    assert p == W or p.startswith(W + os.sep), "outside the test folder: " + p
    return p


def write(p, text):
    p = inside(p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(str(text))


def card(root, n, vendor, driver, pci, boot_vga=0, render=True, link=True, files=None):
    dev = os.path.join(root, "sys/class/drm/card%d/device" % n)
    write(os.path.join(dev, "vendor"), vendor + "\n")
    write(os.path.join(dev, "uevent"), "DRIVER=%s\nPCI_SLOT_NAME=%s\n" % (driver, pci))
    write(os.path.join(dev, "boot_vga"), "%d\n" % boot_vga)
    if link:
        os.symlink("../../../bus/pci/drivers/" + driver, inside(os.path.join(dev, "driver")))
    if render:
        os.makedirs(inside(os.path.join(dev, "drm", "renderD%d" % (128 + n))))
    os.makedirs(inside(os.path.join(root, "sys/class/drm/card%d-HDMI-A-1" % n)), exist_ok=True)   # a connector: not a card
    for rel, v in (files or {}).items():
        write(os.path.join(root, "sys/class/drm/card%d" % n, rel), v)


def nvidiactl(root):
    write(os.path.join(root, "dev/nvidiactl"), "")


AMD_FULL = {"device/gpu_busy_percent": 42, "device/mem_info_vram_used": 2 * 1024 ** 3,
            "device/mem_info_vram_total": 8 * 1024 ** 3, "device/mem_info_gtt_used": 1024, "device/mem_info_gtt_total": 4096,
            "device/product_name": "Radeon Test 7000", "device/hwmon/hwmon3/name": "amdgpu",
            "device/hwmon/hwmon3/temp1_input": 65000, "device/hwmon/hwmon3/power1_average": 151_400_000,
            "device/hwmon/hwmon3/power1_cap": 220_000_000, "device/hwmon/hwmon3/fan1_input": 1500,
            "device/hwmon/hwmon3/pwm1": 102, "device/hwmon/hwmon3/freq1_input": 1_850_000_000,
            "device/hwmon/hwmon3/freq2_input": 1_000_000_000}


def tree(name):
    root = os.path.join(TREES, name)
    os.makedirs(inside(os.path.join(root, "sys/class/drm")), exist_ok=True)
    if name == "nvidia":
        card(root, 1, "0x10de", "nvidia", "0000:2b:00.0", boot_vga=1)
        nvidiactl(root)
    elif name == "amd":
        card(root, 0, "0x1002", "amdgpu", "0000:03:00.0", boot_vga=1, files=AMD_FULL)
    elif name == "intel-i915":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", boot_vga=1, link=False,
             files={"gt_act_freq_mhz": 1300, "gt_cur_freq_mhz": 1250, "gt_max_freq_mhz": 2200})
    elif name == "intel-xe":
        card(root, 0, "0x8086", "xe", "0000:00:02.0", boot_vga=1,
             files={"device/tile0/gt0/freq0/act_freq": 1900, "device/tile0/gt0/freq0/max_freq": 2400})
    elif name == "hybrid-intel-nvidia":
        card(root, 0, "0x8086", "i915", "0000:00:02.0", boot_vga=1, files={"gt_act_freq_mhz": 700, "gt_max_freq_mhz": 1450})
        card(root, 1, "0x10de", "nvidia", "0000:01:00.0", boot_vga=0)
        nvidiactl(root)
    elif name == "hybrid-amd-nvidia":
        card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", boot_vga=1,
             files={"device/gpu_busy_percent": 9, "device/product_name": "Radeon Test APU"})
        card(root, 1, "0x10de", "nvidia", "0000:01:00.0", boot_vga=0)
        nvidiactl(root)
    elif name == "hybrid-amd-amd":
        card(root, 0, "0x1002", "amdgpu", "0000:05:00.0", boot_vga=1,
             files={"device/gpu_busy_percent": 5, "device/product_name": "Radeon Test APU"})
        card(root, 1, "0x1002", "amdgpu", "0000:03:00.0", boot_vga=0,
             files={"device/gpu_busy_percent": 88, "device/product_name": "Radeon Test 7000"})
    elif name == "none":
        pass
    elif name == "virtio":
        card(root, 0, "0x1af4", "virtio_gpu", "0000:00:01.0", boot_vga=1)
    elif name == "partial":
        dev = os.path.join(root, "sys/class/drm/card0/device")
        write(os.path.join(dev, "vendor"), "0x1002\n")
        os.symlink("../../../bus/pci/drivers/amdgpu", inside(os.path.join(dev, "driver")))
    return root


def proc(root, pid, environ=None, fdinfo=None):
    base = os.path.join(root, "proc", str(pid))
    os.makedirs(inside(os.path.join(base, "fdinfo")), exist_ok=True)
    with open(inside(os.path.join(base, "environ")), "wb") as f:
        f.write(b"".join(("%s=%s\0" % kv).encode() for kv in (environ or {"HOME": "/home/jdoe"}).items()))
    for fd, text in (fdinfo or {}).items():
        write(os.path.join(base, "fdinfo", str(fd)), text)


def fdi(driver, pdev, client, **engines):
    lines = ["pos:\t0", "flags:\t02100002", "drm-driver:\t" + driver, "drm-pdev:\t" + pdev, "drm-client-id:\t%d" % client]
    for k, v in engines.items():
        k = k.replace("_", "-")
        lines.append("drm-%s:\t%s" % (k, ("%d ns" % v) if k.startswith("engine-") and "capacity" not in k else v))
    return "\n".join(lines) + "\n"


FAKE = os.path.join(W, "gpu-fake.json")


def fake(data):
    write(FAKE, json.dumps(data))


def env_for(root, **more):
    e = dict(os.environ, NFUA_GPU_ROOT=root, NFUA_OVERLAY_GPU_FAKE=FAKE)
    e.update(more)
    return e


S = dict(settings.load(), desktop_audio=True, mic=False, codec="hevc")


def gsr_line(env, vendor=None):
    return gsr.argv(S, (1920, 1080), "/o", "/r", ["default_output"], "/x/gpu-screen-recorder", 120,
                    vendor=gpuinfo.capture_vendor(env) if vendor is None else vendor)


# ---------------------------------------------------------------- NVIDIA: exactly as before
def nvidia_unchanged():
    root = tree("nvidia")
    fake(NV_FULL)
    env = env_for(root)
    t.eq(stats.gpu(env=env), NV_FULL, "nvidia tree: the stand-in NVML numbers, untouched (no added keys)")
    old_env = {k: v for k, v in env.items() if k != "NFUA_GPU_ROOT"}
    t.eq(stats.gpu(env=old_env), NV_FULL, "no stand-in root: the old fake path answers alone")
    calls = []
    gpuinfo.numbers(env=env, pid=lambda: calls.append("pid") or 1, nvidia=lambda sel: calls.append(sel) or {})
    t.eq(calls, [None], "single NVIDIA card: the old reader (NVML index 0), the game pid is never asked")
    t.eq(gpuinfo.text(NV_FULL, fmt), OLD_LINE, "panel line with every number: the old text")
    t.eq(plan.choose_encoder("hevc", env, have=HAVE), ("hevc_nvenc", "hevc", "graphics card"), "ffmpeg: NVENC as before")
    t.eq(plan.choose_encoder("hevc", env, have=HAVE, gpu=True)[0], "hevc_nvenc", "gpu=True still means NVENC")
    a = plan.build(S, ":5", (1920, 1080), "/R", "hevc_nvenc", [], [], env=env)
    t.ok("-init_hw_device" in a and "-vaapi_device" not in a, "ffmpeg NVENC line unchanged", a)
    t.eq(gsr_line(env), gsr.argv(S, (1920, 1080), "/o", "/r", ["default_output"], "/x/gpu-screen-recorder", 120),
         "gpu-screen-recorder line identical to the one without a maker")
    t.eq(gpuinfo.capture_vendor(env), "nvidia", "gsr encodes on the NVIDIA card")
    t.ok(plan.gsr_ok(env), "Automatic still picks gpu-screen-recorder")


# ---------------------------------------------------------------- AMD
def amd():
    root = tree("amd")
    env = env_for(root)
    g = stats.gpu(env=env)
    want = {"name": "Radeon Test 7000", "load": 42, "vram_used": 2 * 1024 ** 3, "vram_total": 8 * 1024 ** 3, "temp": 65,
            "power": 151, "power_limit": 220, "fan": 40, "fan_rpm": 1500, "clock": 1850, "mem_clock": 1000}
    t.eq({k: g.get(k) for k in want}, want, "amd: busy %, VRAM, hwmon temp / power / cap / fan / clocks", g)
    line = gpuinfo.text(g, fmt)
    t.ok("65 °C" in line and "load 42 %" in line and "1,850 MHz" in line and "151 W" in line and DASH not in line,
         "amd panel line", line)
    enc = plan.choose_encoder("hevc", env, have=HAVE)
    t.eq(enc[:2], ("hevc_vaapi", "hevc"), "amd: ffmpeg encodes with VAAPI", enc)
    a = plan.build(S, ":5", (3840, 2160), "/R", "hevc_vaapi", [], [], env=env)
    j = " ".join(a)
    t.ok("-vaapi_device /dev/dri/renderD128" in j and "format=nv12,hwupload,scale_vaapi=" not in j
         and "format=nv12,hwupload" in j and "cuda" not in j, "VAAPI line: render node + upload", j)
    a2 = plan.build(dict(S, resolution="1080"), ":5", (3840, 2160), "/R", "hevc_vaapi", [], [], env=env)
    t.ok("scale_vaapi=w=1920:h=1080" in " ".join(a2), "VAAPI scaling on the card", a2)
    t.eq(plan.choose_encoder("av1", env, have=HAVE - {"av1_vaapi"})[:2], ("hevc_vaapi", "hevc"),
         "no AV1 on the card: HEVC through VAAPI")
    line = gsr_line(env)
    t.ok("-fallback-cpu-encoding" in line and "-encoder" not in line and line[line.index("-k") + 1] == "hevc",
         "gsr on AMD: VAAPI with a processor fallback", line)


def intel():
    root = tree("intel-i915")
    env = env_for(root)
    g = stats.gpu(env=env)
    t.eq((g["name"], g.get("clock"), g.get("clock_max"), g.get("load")), ("Intel graphics", 1300, 2200, None),
         "i915: act freq, max freq, no busy without a game", g)
    t.ok(DASH + " °C" in gpuinfo.text(g, fmt) and "load " + DASH in gpuinfo.text(g, fmt), "i915: missing numbers are —",
         gpuinfo.text(g, fmt))
    os.unlink(inside(os.path.join(root, "sys/class/drm/card0/gt_act_freq_mhz")))
    t.eq(stats.gpu(env=env).get("clock"), 1250, "i915: cur freq when act is missing")
    t.eq(plan.choose_encoder("h264", env, have=HAVE)[0], "h264_vaapi", "intel: VAAPI")
    t.eq(gpuinfo.capture_vendor(env), "intel", "gsr vendor intel")
    # busy from the game's fdinfo (render engine time between two reads)
    proc(root, 4242, fdinfo={5: fdi("i915", "0000:00:02.0", 7, engine_render=1_000_000_000, engine_video=0),
                             6: fdi("i915", "0000:00:02.0", 7, engine_render=1_000_000_000)})       # same client: once
    t.eq(gpuinfo.busy_from_fdinfo(4242, "0000:00:02.0", env, now=100.0), None, "first read: no busy yet")
    proc(root, 4242, fdinfo={5: fdi("i915", "0000:00:02.0", 7, engine_render=1_600_000_000, engine_video=100_000_000),
                             6: fdi("i915", "0000:00:02.0", 7, engine_render=1_600_000_000)})
    t.eq(gpuinfo.busy_from_fdinfo(4242, "0000:00:02.0", env, now=101.0), 60, "i915 busy = busiest engine 60 %")

    root = tree("intel-xe")
    env = env_for(root)
    g = stats.gpu(env=env)
    t.eq((g.get("clock"), g.get("clock_max")), (1900, 2400), "xe: tile0/gt0/freq0", g)
    proc(root, 77, fdinfo={3: fdi("xe", "0000:00:02.0", 1, cycles_rcs=100, total_cycles_rcs=1000)})
    gpuinfo.busy_from_fdinfo(77, "0000:00:02.0", env, now=5.0)
    proc(root, 77, fdinfo={3: fdi("xe", "0000:00:02.0", 1, cycles_rcs=400, total_cycles_rcs=2000)})
    t.eq(gpuinfo.busy_from_fdinfo(77, "0000:00:02.0", env, now=6.0), 30, "xe busy from cycles / total cycles")


# ---------------------------------------------------------------- hybrid laptops
def hybrid_nvidia():
    for name, igpu_name in (("hybrid-intel-nvidia", "Intel graphics"), ("hybrid-amd-nvidia", "Radeon Test APU")):
        root = tree(name)
        dgpu = dict(NV_FULL, name="GeForce Laptop Test")
        fake({"by_pci": {"0000:01:00.0": dgpu}, "pids": {"0000:01:00.0": [555]}})
        env = env_for(root)
        calls = []

        def nv(sel):
            calls.append(sel)
            return stats.nvidia(sel, env)
        proc(root, 900, environ={"__NV_PRIME_RENDER_OFFLOAD": "1", "__GLX_VENDOR_LIBRARY_NAME": "nvidia"})
        g = gpuinfo.numbers(env=env, pid=900, nvidia=nv)
        t.eq((g["name"], g["chosen_by"], calls), ("GeForce Laptop Test", "environ __NV_PRIME_RENDER_OFFLOAD", ["0000:01:00.0"]),
             name + ": game with PRIME offload -> NVML by PCI bus id (not index 0)", g)
        t.eq(gpuinfo.text(g, fmt).split(":", 1)[0], "GeForce Laptop Test", name + ": panel names the dGPU")
        proc(root, 555)
        g = stats.gpu(env=env, pid=555)
        t.eq((g["name"], g["chosen_by"]), ("GeForce Laptop Test", "nvml processes"), name + ": NVML process list puts it on the dGPU")
        proc(root, 901)
        g = stats.gpu(env=env, pid=lambda: 901)
        t.eq((g["name"], g["chosen_by"], g["card"]), (igpu_name, "boot_vga", "card0"),
             name + ": game on the integrated card -> its sysfs numbers", g)
        drv = "i915" if "intel" in name else "amdgpu"
        proc(root, 902, environ={"__NV_PRIME_RENDER_OFFLOAD": "1"},
             fdinfo={4: fdi(drv, "0000:00:02.0" if drv == "i915" else "0000:05:00.0", 3, engine_gfx=5_000_000)})
        g = stats.gpu(env=env, pid=902)
        t.eq((g["name"], g["chosen_by"]), (igpu_name, "fdinfo"), name + ": fdinfo wins over the environment", g)
        g = stats.gpu(env=env)
        t.eq(g["name"], igpu_name, name + ": no game known -> the desktop's card")
        t.eq(plan.choose_encoder("hevc", env, have=HAVE)[0], "hevc_nvenc", name + ": ffmpeg keeps NVENC (driver loaded)")
        t.eq(gpuinfo.capture_vendor(env), "intel" if "intel" in name else "amd",
             name + ": gsr encodes on the X screen's card")


def hybrid_amd():
    root = tree("hybrid-amd-amd")
    env = env_for(root)
    proc(root, 10, fdinfo={3: fdi("amdgpu", "0000:05:00.0", 1, engine_gfx=1_000),
                           4: fdi("amdgpu", "0000:03:00.0", 2, engine_gfx=9_000_000, engine_dec=10)})
    g = stats.gpu(env=env, pid=10)
    t.eq((g["name"], g["load"], g["chosen_by"]), ("Radeon Test 7000", 88, "fdinfo"), "APU + card: fdinfo picks the card", g)
    proc(root, 11, environ={"DRI_PRIME": "1"})
    t.eq(stats.gpu(env=env, pid=11)["card"], "card1", "DRI_PRIME=1 -> the card that is not boot_vga")
    proc(root, 12, environ={"DRI_PRIME": "pci-0000_05_00_0"})
    t.eq(stats.gpu(env=env, pid=12)["card"], "card0", "DRI_PRIME=pci-0000_05_00_0 -> that slot")
    proc(root, 13)
    t.eq(stats.gpu(env=env, pid=13)["name"], "Radeon Test APU", "nothing known -> boot_vga")
    t.eq(stats.gpu(env=env, pid=99999)["card"], "card0", "a pid that is gone -> boot_vga, no error")
    t.eq(gpuinfo.summary(env)["render_node"], "/dev/dri/renderD128", "VAAPI on the desktop's card (card0)")


# ---------------------------------------------------------------- nothing usable / partial
def no_card():
    for name in ("none", "virtio"):
        root = tree(name)
        fake(NV_FULL)
        env = env_for(root)
        t.eq(stats.gpu(env=env), None, name + ": no numbers, no error")
        t.eq(plan.choose_encoder("hevc", env, have=HAVE)[:2], ("libx265", "hevc"), name + ": processor encoder")
        t.eq(gpuinfo.capture_vendor(env), "none", name + ": gsr has no card")
        t.ok(not plan.gsr_ok(env), name + ": Automatic takes the screen grab")
        line = gsr_line(env)
        t.ok("-encoder" in line and line[line.index("-encoder") + 1] == "cpu" and line[line.index("-k") + 1] == "h264",
             name + ": a forced gsr encodes H.264 on the processor", line)
        d = plan.describe(dict(S, backend="auto"), env=dict(env, NFUA_OVERLAY_GSR=sys.executable), display=":7",
                          size=(1280, 720), resolve=False)
        t.eq((d["backend"], d["gpu"]["vendor"], d["gpu"]["encoding"]), ("ffmpeg", "none", "processor"),
             name + ": plan names the processor", d["gpu"])


def partial():
    root = tree("partial")
    env = env_for(root)
    g = stats.gpu(env=env)
    t.eq(sorted(k for k in g if g.get(k) is not None and k not in ("name", "vendor", "driver", "card", "pci", "chosen_by")), [],
         "partial: every number missing, no exception", g)
    line = gpuinfo.text(g, fmt)
    t.eq(line, "AMD Radeon graphics:  " + "  ·  ".join([DASH + " °C", "load " + DASH, "memory " + DASH, DASH + " MHz",
                                                          "fan " + DASH, DASH + " W"]), "partial: all —")
    t.eq(plan.choose_encoder("hevc", env, have=HAVE)[0], "libx265", "partial: no render node -> processor")
    t.eq(gpuinfo.text({}, fmt).count(DASH), 6, "an empty reading: six —")


def plan_cli():
    for name, want in (("amd", ("gsr", "amd", "gpu-screen-recorder on amd")),
                       ("nvidia", ("gsr", "nvidia", "gpu-screen-recorder on nvidia"))):
        root = os.path.join(TREES, name)
        e = env_for(root, NFUA_OVERLAY_GSR=sys.executable)
        e.pop("DISPLAY", None)
        r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--plan"], capture_output=True, text=True,
                           timeout=60, env=e)
        try:
            d = json.loads(r.stdout)
        except ValueError:
            d = {}
        t.eq((d.get("backend"), (d.get("gpu") or {}).get("vendor"), (d.get("gpu") or {}).get("encoding")), want,
             "--plan on the %s tree names the maker" % name, r.stderr[-400:])
        e["NFUA_OVERLAY_GSR"] = "/nonexistent/gsr"
        r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--plan"], capture_output=True, text=True,
                           timeout=60, env=e)
        d = json.loads(r.stdout or "{}")
        t.ok("Traceback" not in r.stderr and d.get("encoder", "").endswith("_vaapi" if name == "amd" else "_nvenc"),
             "--plan without gsr on %s: %s" % (name, d.get("encoder")), r.stderr[-400:])


for fn in (nvidia_unchanged, amd, intel, hybrid_nvidia, hybrid_amd, no_card, partial, plan_cli):
    print("--", fn.__name__)
    t.section(fn)
# ---------------------------------------------------------------- Intel QSV
HAVE_QSV = HAVE | {"hevc_qsv", "h264_qsv"}


def runtime(root):
    write(os.path.join(root, "usr/lib/x86_64-linux-gnu/libmfx-gen.so.1.2"), "")


def qsv():
    root = os.path.join(TREES, "intel-i915")
    env = env_for(root)
    t.eq(plan.choose_encoder("hevc", env, have=HAVE_QSV)[0], "hevc_vaapi", "Intel without the media runtime: VAAPI")
    runtime(root)
    t.eq(plan.choose_encoder("hevc", env, have=HAVE_QSV), ("hevc_qsv", "hevc", "graphics card (Intel QSV)"),
         "Intel with the runtime + ffmpeg's QSV encoder: QSV first")
    t.eq(plan.choose_encoder("h264", env, have=HAVE_QSV)[0], "h264_qsv", "H.264 on QSV")
    t.eq(plan.choose_encoder("av1", env, have=HAVE_QSV)[0], "av1_vaapi", "AV1: not through QSV here, VAAPI")
    t.eq(plan.choose_encoder("hevc", env, have=HAVE)[0], "hevc_vaapi", "ffmpeg without QSV encoders: VAAPI")
    a = " ".join(plan.build(S, ":5", (3840, 2160), "/R", "hevc_qsv", [], [], env=env))
    t.ok("-qsv_device /dev/dri/renderD128" in a and "-vf format=nv12 -c:v hevc_qsv" in a and "cuda" not in a
         and "vaapi" not in a, "QSV line: device + nv12 frames", a)
    a = " ".join(plan.build(dict(S, resolution="1080"), ":5", (3840, 2160), "/R", "hevc_qsv", [], [], env=env))
    t.ok("scale=1920:1080,format=nv12" in a, "QSV scaling", a)
    xe = os.path.join(TREES, "intel-xe")
    runtime(xe)
    t.eq(plan.choose_encoder("hevc", env_for(xe), have=HAVE_QSV)[0], "hevc_qsv", "xe card: QSV too")
    for name, want in (("amd", "hevc_vaapi"), ("nvidia", "hevc_nvenc"), ("hybrid-intel-nvidia", "hevc_nvenc")):
        r = os.path.join(TREES, name)
        runtime(r)
        t.eq(plan.choose_encoder("hevc", env_for(r), have=HAVE_QSV)[0], want, name + ": no QSV (%s)" % want)
    d = plan.describe(dict(S, backend="ffmpeg"), env=env, display=":7", size=(1280, 720), resolve=False)
    t.eq((d["encoder"], d["gpu"]["encoding"]), ("hevc_qsv", "Intel QSV"), "--plan names QSV", d["gpu"])


# ---------------------------------------------------------------- the game's monitor (x11grab)
# The one-monitor commands, pinned. Re-pinned 2026-11-19 by the overlay's microphone fix: desktop and
# microphone are mixed into track 1 now (filter_complex + one mapped [mix] track); the video part and
# everything the several-monitors change guarded are as before.
REF = {"hevc_nvenc": "4e2f613260bf161bff5b508cef176fedd7e3c73dd1a5f64291046a92056c8b46",
       "libx264": "327faa1b2fbd89da2e9b9568b0c2a92fcebf5b83737de89546cb25f769e86bea"}
RS = {"fps": "60", "resolution": "native", "bitrate_now": 35, "cursor": True, "desktop_audio": True, "mic": True}
RTL = [{"name": "desktop", "title": "Desktop sound", "channels": 2}, {"name": "mic", "title": "Microphone", "channels": 1}]


def ref_cmd(enc, area=None):
    return " ".join(plan.build(RS, ":5", (3840, 2160), "/R", enc, ["/R/desktop.pcm", "/R/mic.pcm"], RTL,
                               env={"NFUA_OVERLAY_FFMPEG": "ffmpeg"}, area=area))


def monitors():
    import hashlib
    for enc, h in REF.items():
        t.eq(hashlib.sha256(ref_cmd(enc).encode()).hexdigest(), h, "one monitor: %s command byte for byte as before" % enc)
    xr = ("Monitors: 2\n 0: +*DP-1 1920/527x1080/296+0+0  DP-1\n 1: +HDMI-A-1 1920/527x1080/296+1920+0  HDMI-A-1\n")
    t.eq(plan.monitors(":5", {"NFUA_OVERLAY_MONITORS": xr}), [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)],
         "xrandr --listactivemonitors parsed")
    side = {"NFUA_OVERLAY_MONITORS": "1920x1080+0+0,1920x1080+1920+0"}
    t.eq(plan.game_area(":5", side, rect=(2000, 100, 800, 600)), (1920, 0, 1920, 1080), "side by side: game on the right one")
    t.eq(plan.game_area(":5", side, rect=(1500, 0, 1000, 500)), (1920, 0, 1920, 1080), "straddling: the larger part wins")
    t.eq(plan.game_area(":5", side, rect=(0, 0, 1920, 1080)), (0, 0, 1920, 1080), "full screen on the left one")
    above = {"NFUA_OVERLAY_MONITORS": "1920x1080+960+0,3840x2160+0+1080"}
    t.eq(plan.game_area(":5", above, rect=(1000, 50, 1920, 1080)), (960, 0, 1920, 1080), "monitor above with an offset")
    t.eq(plan.game_area(":5", above, rect=(0, 1080, 3840, 2160)), (0, 1080, 3840, 2160), "the big one below")
    t.eq(plan.game_area(":5", {"NFUA_OVERLAY_MONITORS": "3840x2160+0+0"}, rect=(0, 0, 100, 100)), None,
         "one monitor: whole screen (None)")
    t.eq(plan.game_area(":5", side, rect=None, wid=0), None, "no game window: whole screen")
    t.eq(plan.game_area(":5", side, rect=(5000, 3000, 10, 10)), None, "window off every monitor: whole screen")
    a = ref_cmd("hevc_nvenc", area=(960, 0, 1920, 1080))
    t.ok("-video_size 1920x1080 -i :5+960,0" in a and "3840" not in a, "x11grab of the game's monitor only", a)
    b = ref_cmd("libx264", area=(1920, 0, 1920, 1080))
    t.ok("-video_size 1920x1080 -i :5+1920,0" in b, "right monitor offset", b)
    d = plan.describe(dict(S, backend="ffmpeg"), env=dict(os.environ, NFUA_OVERLAY_ENCODER="libx264", **side),
                      display=":7", size=(3840, 1080), resolve=False)
    t.ok(d["source"] == "whole screen" and "+0,0" in d["command"], "describe without a game window: whole screen", d["source"])


# ---------------------------------------------------------------- a sleeping card is never woken (audit H-09)
OPENED = []                                  # every file / folder this process touches while recording


def _audit(event, args):
    if OPENED and OPENED[0] is True and event in ("open", "os.listdir", "os.scandir") and args and isinstance(args[0], str):
        OPENED.append(args[0])


sys.addaudithook(_audit)


def touched(fn):
    """(result of fn(), every path it opened or listed)."""
    OPENED[:] = [True]
    try:
        return fn(), [os.path.realpath(p) for p in OPENED[1:]]
    finally:
        OPENED[:] = []


# wake-free sysfs files: the PCI ids (vendor / device) and boot_vga are kept by the kernel, the
# drm folder and the driver link are sysfs entries; none of them touches the card
WAKE_FREE = ("vendor", "device", "uevent", "boot_vga", "power/runtime_status", "drm", "driver")


def woken(paths, dev):
    """The paths under the card's device folder (or the card folder) that are not wake-free."""
    dev = os.path.realpath(dev)
    card = os.path.dirname(dev)
    bad = []
    for p in paths:
        if p == card or p == dev:
            continue
        if p.startswith(dev + os.sep):
            if os.path.relpath(p, dev) not in WAKE_FREE:
                bad.append(p)
        elif p.startswith(card + os.sep):
            bad.append(p)                    # card-level files (i915 clocks) count too
    return bad


def no_power(cs):
    """Card dicts without the library's raw runtime status ("power": None without the file)."""
    return [{k: v for k, v in c.items() if k != "power"} for c in cs]


def copy(name, prefix="asleep-"):
    """A fresh copy of a stand-in tree (new root = no name remembered yet)."""
    import shutil
    dst = inside(os.path.join(TREES, prefix + name))
    shutil.copytree(inside(os.path.join(TREES, name)), dst, symlinks=True)
    return dst


def status(root, n, value):
    write(os.path.join(root, "sys/class/drm/card%d/device/power/runtime_status" % n), value + "\n")


def asleep():
    root = copy("hybrid-amd-amd")
    dev = os.path.join(root, "sys/class/drm/card1/device")
    env = env_for(root)
    proc(root, 20, environ={"DRI_PRIME": "1"})
    status(root, 1, "active")
    g, paths = touched(lambda: stats.gpu(env=env, pid=20))
    t.eq((g["name"], g["load"], g.get("state")), ("Radeon Test 7000", 88, None), "awake dGPU (active): numbers as before", g)
    t.ok(any(p.endswith("/card1/device/gpu_busy_percent") for p in paths), "awake: busy % is read (the recorder sees opens)")
    for value, want in (("suspended", "powered down"), ("suspending", "powered down"), ("error", "unavailable")):
        status(root, 1, value)
        g, paths = touched(lambda: stats.gpu(env=env, pid=20))
        t.eq((g["card"], g["name"], g.get("state")), ("card1", "Radeon Test 7000", want),
             "dGPU %s: last known name, state %s" % (value, want), g)
        t.eq(sorted(k for k in ("load", "vram_used", "vram_total", "temp", "power", "fan", "clock") if k in g), [],
             "dGPU %s: no numbers" % value, g)
        t.eq(woken(paths, dev), [], "dGPU %s: only wake-free files read (no product_name / busy / VRAM / hwmon)" % value)
        t.eq(gpuinfo.text(g, fmt), "Radeon Test 7000:  " + want, "dGPU %s: panel line" % value)
        cs, paths = touched(lambda: gpuinfo.summary(env))
        t.eq([c.get("state") for c in cs["cards"]], [None, want], "dGPU %s: --status names the state" % value, cs)
        t.eq(woken(paths, dev), [], "dGPU %s: --status / --plan reads wake nothing" % value)
    t.eq(stats.gpu(env=env, pid=13)["name"], "Radeon Test APU", "the awake desktop card still gives numbers")
    # a computer that booted with the card asleep: no name known yet, the maker's name, product_name never opened
    root2 = copy("amd")
    status(root2, 0, "suspended")
    g, paths = touched(lambda: stats.gpu(env=env_for(root2)))
    t.eq((g["name"], g.get("state")), ("AMD Radeon graphics", "powered down"), "asleep since boot: the maker's name", g)
    t.eq(woken(paths, os.path.join(root2, "sys/class/drm/card0/device")), [], "asleep since boot: nothing wakes it")
    status(root2, 0, "active")
    g = stats.gpu(env=env_for(root2))
    t.eq((g["name"], g["load"], g.get("state")), ("Radeon Test 7000", 42, None), "awake again: numbers and the name are back")
    # an Intel card's clocks are card-level files: skipped too while it sleeps
    root3 = copy("intel-i915")
    status(root3, 0, "error")
    g, paths = touched(lambda: stats.gpu(env=env_for(root3)))
    t.eq((g.get("clock"), g.get("state")), (None, "unavailable"), "i915 in error: no clocks read", g)
    t.eq(woken(paths, os.path.join(root3, "sys/class/drm/card0/device")), [], "i915 in error: no gt_*_freq_mhz opened")
    # the NVIDIA desktop (this PC: one active card): everything exactly as without the status file
    root4 = copy("nvidia")
    env4 = env_for(root4)
    fake(NV_FULL)
    before = (gpuinfo.summary(env4), stats.gpu(env=env4), no_power(gpuinfo.cards(env4)))
    status(root4, 1, "active")
    t.eq((gpuinfo.summary(env4), stats.gpu(env=env4), no_power(gpuinfo.cards(env4))), before,
         "nvidia, runtime_status active: summary / numbers / cards identical")
    t.eq([c["power"] for c in gpuinfo.cards(env4)], ["active"], "the library's card dict carries the raw runtime status")
    t.ok("state" not in before[0]["cards"][0] and before[1] == NV_FULL, "nvidia: no state key in --status, NVML numbers untouched")


# ---------------------------------------------------------------- the NVIDIA driver must really drive a card (audit H-19)
def recorder():
    calls = []
    return calls, (lambda sel: calls.append(("read", sel)) or dict(NV_FULL)), \
        (lambda bus: calls.append(("pids", bus)) or {555})


def nvidiactl_stale():
    """An Intel (or card-less) computer with a static /dev/nvidiactl and no NVIDIA card: never NVENC."""
    root = copy("intel-i915", "h19-")
    nvidiactl(root)
    runtime(root)
    env = env_for(root)
    t.ok(not gpuinfo.nvidia_present(env) and not plan.nvidia_present(env), "stale /dev/nvidiactl alone: no NVIDIA driver")
    t.eq(plan.choose_encoder("hevc", env, have=HAVE_QSV)[0], "hevc_qsv", "stale node + Intel runtime: QSV, not NVENC")
    t.eq(plan.choose_encoder("hevc", env, have=HAVE)[0], "hevc_vaapi", "stale node, no QSV: VAAPI, not NVENC")
    t.eq(plan.encode_api(env), "vaapi", "stale node: encode api vaapi")
    t.eq(gpuinfo.capture_vendor(env), "intel", "stale node: gsr encodes on Intel")
    calls, nv, pids = recorder()
    g = gpuinfo.numbers(env=env, nvidia=nv, nvidia_pids=pids)
    t.eq((g["name"], calls), ("Intel graphics", []), "stale node: Intel numbers, the NVIDIA reader never asked", calls)
    d = plan.describe(dict(S, backend="ffmpeg"), env=env, display=":7", size=(1280, 720), resolve=False)
    t.ok(d["encoder"] in ("hevc_qsv", "hevc_vaapi") and "nvenc" not in d["command"], "--plan: no NVENC", d["encoder"])
    none = copy("none", "h19-")
    nvidiactl(none)
    calls, nv, pids = recorder()
    t.eq((gpuinfo.numbers(env=env_for(none), nvidia=nv), calls), (None, []), "no card + stale node: no numbers, no NVIDIA call")
    t.eq(plan.choose_encoder("hevc", env_for(none), have=HAVE)[0], "libx265", "no card + stale node: processor encoder")
    t.eq(gpuinfo.capture_vendor(env_for(none)), "none", "no card + stale node: gsr has no card")
    # a 0x10de card on another driver (nouveau) is not NVIDIA's driver either
    nv_root = inside(os.path.join(TREES, "nouveau"))
    card(nv_root, 0, "0x10de", "nouveau", "0000:01:00.0", boot_vga=1)
    nvidiactl(nv_root)
    t.ok(not gpuinfo.nvidia_present(env_for(nv_root)), "0x10de bound to nouveau: not the NVIDIA driver")
    # the real rule: a 0x10de card bound to nvidia, or an entry in /proc/driver/nvidia/gpus
    t.ok(gpuinfo.nvidia_present(env_for(os.path.join(TREES, "nvidia"))), "0x10de bound to nvidia: present")
    gp = copy("none", "h19gpus-")
    os.makedirs(inside(os.path.join(gp, "proc/driver/nvidia/gpus/0000:01:00.0")))
    t.ok(gpuinfo.nvidia_present(env_for(gp)), "/proc/driver/nvidia/gpus entry (no DRM card): present")
    calls, nv, pids = recorder()
    t.eq((gpuinfo.numbers(env=env_for(gp), nvidia=nv)["name"], calls), (NV_FULL["name"], [("read", None)]),
         "driver without a DRM card, awake: the old index-0 reader")
    write(os.path.join(gp, "sys/bus/pci/devices/0000:01:00.0/power/runtime_status"), "suspended\n")
    calls, nv, pids = recorder()
    g, paths = touched(lambda: gpuinfo.numbers(env=env_for(gp), nvidia=nv))
    t.eq((g.get("state"), g.get("pci"), calls), ("powered down", "0000:01:00.0", []),
         "driver without a DRM card, asleep: state, the NVIDIA reader not asked", g)
    t.eq((g.get("name"), gpuinfo.text(g, fmt)), (NV_FULL["name"], NV_FULL["name"] + ":  powered down"),
         "driver without a DRM card, asleep: the name NVML gave while awake (library 0.2.36)", g)


def nvidia_asleep():
    """A sleeping NVIDIA card is never asked through NVML / nvidia-smi (the pid list either)."""
    root = copy("nvidia", "h19-")
    env = env_for(root)
    dev = os.path.join(root, "sys/class/drm/card1/device")
    status(root, 1, "active")
    calls, nv, pids = recorder()
    t.eq((gpuinfo.numbers(env=env, nvidia=nv), calls), (NV_FULL, [("read", None)]), "awake NVIDIA desktop: the old reader")
    for value, want in (("suspended", "powered down"), ("error", "unavailable")):
        status(root, 1, value)
        calls, nv, pids = recorder()
        g, paths = touched(lambda: gpuinfo.numbers(env=env, nvidia=nv, nvidia_pids=pids))
        t.eq((g.get("name"), g.get("state"), calls), (NV_FULL["name"], want, []),
             "NVIDIA card %s: state with the name NVML gave while awake, no NVML call" % value, g)
        t.eq(woken(paths, dev), [], "NVIDIA card %s: only wake-free files read" % value)
        t.eq(gpuinfo.text(g, fmt), NV_FULL["name"] + ":  " + want, "NVIDIA card %s: panel line" % value)
    for name in ("hybrid-intel-nvidia", "hybrid-amd-nvidia"):
        root = copy(name, "h19-")
        env = env_for(root)
        status(root, 1, "suspended")
        proc(root, 555)
        calls, nv, pids = recorder()
        g = gpuinfo.numbers(env=env, pid=555, nvidia=nv, nvidia_pids=pids)
        t.eq((g["card"], g["chosen_by"], calls), ("card0", "boot_vga", []),
             name + ", dGPU asleep: no NVML process list asked, the desktop's card", calls)
        proc(root, 900, environ={"__NV_PRIME_RENDER_OFFLOAD": "1"})
        calls, nv, pids = recorder()
        g, paths = touched(lambda: gpuinfo.numbers(env=env, pid=900, nvidia=nv, nvidia_pids=pids))
        t.eq((g["card"], g.get("state"), calls), ("card1", "powered down", []),
             name + ", PRIME game but dGPU asleep: state, no NVML call", g)
        t.eq(woken(paths, os.path.join(root, "sys/class/drm/card1/device")), [], name + ": nothing wakes the dGPU")
        status(root, 1, "active")
        calls, nv, pids = recorder()
        g = gpuinfo.numbers(env=env, pid=900, nvidia=nv, nvidia_pids=pids)
        t.eq((g["card"], g.get("state"), calls), ("card1", None, [("pids", "0000:01:00.0"), ("read", "0000:01:00.0")]),
             name + ", dGPU awake again: NVML process list + numbers by bus id as before", g)


# ---------------------------------------------------------------- one reader: nfua_common.gpu (audit H-41)
def library():
    """The card list, the NVIDIA-driver rule and the encoder card are the library's own functions;
    the Overlay's module reads no card file itself; the library's root variables and rules apply."""
    from nfua_common import gpu as lib
    t.ok(gpuinfo.cards is lib.cards and gpuinfo.nvidia_present is lib.nvidia_present
         and gpuinfo.encode_card is lib.encode_card and gpuinfo.path is lib.path, "cards / NVIDIA test / encoder: nfua_common.gpu")
    t.ok(gpuinfo.usable_cards is lib.real_gpu_cards, "usable cards = the library's real GPUs (0.2.36)")
    src = open(gpuinfo.__file__).read()
    t.eq((wire.LIBRARY, [w for w in ("COUNTED", "_NAMES", "_nvidia_sleeping", "_awake_pids", "def _read") if w in src]),
         ("0.2.47", []), "needs nfua_common 0.2.47; no app-side GPU rule left (real GPUs, sleeping NVIDIA, names)")
    seen = []
    real_rn = lib.render_numbers
    lib.render_numbers = lambda *a: seen.append(a) or {"name": "x"}
    try:
        gpuinfo.numbers(env={"NFUA_GPU_ROOT": "/nonexistent"}, pid=7, nvidia=len, nvidia_pids=abs)
    finally:
        lib.render_numbers = real_rn
    t.eq([a[1:4] + (a[4] is gpuinfo._SAMPLER,) for a in seen], [(7, len, abs, True)],
         "gpuinfo.numbers = the library's render_numbers with the Overlay's own sampler")
    src = open(gpuinfo.__file__).read()
    t.eq([w for w in ("sys/class/drm", "product_name", "fdinfo/", "gpu_busy_percent", "hwmon", "environ\"")
          if w in src], [], "gpuinfo.py reads no card file of its own (no vendored copy)")
    # $NFUA_SYSROOT (the harness's hardware profiles) is the library's second root variable
    amd = os.path.join(TREES, "amd")
    e = {k: v for k, v in env_for(amd).items() if k not in ("NFUA_GPU_ROOT", "NFUA_OVERLAY_GPU_FAKE")}
    e["NFUA_SYSROOT"] = amd
    t.eq([c["driver"] for c in gpuinfo.usable_cards(e)], ["amdgpu"], "without $NFUA_GPU_ROOT the profile's $NFUA_SYSROOT tree")
    t.eq(stats.gpu(env=e)["name"], "Radeon Test 7000", "numbers from the profile's tree")
    t.eq(gpuinfo.root(env_for(amd, NFUA_SYSROOT="/nonexistent")), amd, "$NFUA_GPU_ROOT wins over $NFUA_SYSROOT")
    # the library's fdinfo rule: a DRM fd without a client id is not a client (Task Manager's rule)
    root = copy("hybrid-amd-amd", "h41-")
    env = env_for(root)
    proc(root, 30, fdinfo={3: fdi("amdgpu", "0000:03:00.0", 1, engine_gfx=9_000_000).replace("drm-client-id:\t1\n", "")})
    t.eq(stats.gpu(env=env, pid=30)["chosen_by"], "boot_vga", "fdinfo without drm-client-id: not counted")
    # the library's DRI_PRIME=vendor:device form picks that card (the old copy took any non-desktop card)
    write(os.path.join(root, "sys/class/drm/card0/device/device"), "0x1638\n")
    write(os.path.join(root, "sys/class/drm/card1/device/device"), "0x73bf\n")
    proc(root, 31, environ={"DRI_PRIME": "1002:1638"})
    g = stats.gpu(env=env, pid=31)
    t.eq((g["card"], g["chosen_by"]), ("card0", "environ DRI_PRIME"), "DRI_PRIME=1002:1638 -> the card with that id", g)
    # __NV_PRIME_RENDER_OFFLOAD needs NVIDIA's driver: a 0x10de card on nouveau is not picked for it
    nv = inside(os.path.join(TREES, "h41-nouveau-hybrid"))
    card(nv, 0, "0x8086", "i915", "0000:00:02.0", boot_vga=1, files={"gt_act_freq_mhz": 700})
    card(nv, 1, "0x10de", "nouveau", "0000:01:00.0", boot_vga=0)
    proc(nv, 32, environ={"__NV_PRIME_RENDER_OFFLOAD": "1"})
    g = stats.gpu(env=env_for(nv), pid=32)
    t.eq((g["card"], g["chosen_by"]), ("card0", "boot_vga"), "PRIME offload variable with nouveau: not NVIDIA's driver", g)
    # the library's real-GPU rule (0.2.36, was the Overlay's own): a management chip next to one NVIDIA card is not counted
    bmc = inside(os.path.join(TREES, "h41-bmc"))
    card(bmc, 0, "0x1a03", "ast", "0000:05:00.0", boot_vga=1)
    card(bmc, 1, "0x10de", "nvidia", "0000:2b:00.0", boot_vga=0)
    fake(NV_FULL)
    calls, nvr, pids = recorder()
    t.eq((gpuinfo.numbers(env=env_for(bmc), pid=1, nvidia=nvr, nvidia_pids=pids), calls), (NV_FULL, [("read", None)]),
         "management chip + one NVIDIA card: the single-card NVML path")
    t.eq([c["usable"] for c in gpuinfo.summary(env_for(bmc))["cards"]], [False, True], "--status: the chip is not usable")
    t.eq(gpuinfo.capture_vendor(env_for(bmc)), "nvidia", "gsr: the NVIDIA card")


for fn in (qsv, monitors, asleep, nvidiactl_stale, nvidia_asleep, library):
    print("--", fn.__name__)
    t.section(fn)
sys.exit(t.finish())
