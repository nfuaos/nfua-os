#!/usr/bin/env python3
"""GPU page layout on stand-in machines, at 1.0x, 1.75x and 2.0x (suite gpulayout):

  * an NVIDIA-only desktop like this PC (stand-in NVML with this PC's kind of numbers): the page
    geometry, texts, captions and side list row equal tests/gpu-layout-golden.json, recorded from the
    build before the GPU-page polish (5a02eb1 plus only the geometry dump): this PC's page is unchanged
  * an Intel iGPU laptop (xe, PCI 8086:46a6) with a GPU graph choice saved on a desktop (power first)
  * a hybrid laptop: Intel i915 iGPU (boot_vga, card1) + AMD dGPU (card0, runtime suspended) with a saved
    device order that splits the two GPUs (as found on a laptop: cpu,mem,gpu,disk:..,net:..,gpu:1)
  * an old Intel iGPU (Ivy Bridge, PCI 8086:0166) whose fdinfo has no engine counters: "—", never 0 %

Nothing here reads the real GPU: every tree is under $NFUA_GPU_ROOT. TM_RECORD_GOLDEN=<file> writes the
NVIDIA desktop's figures instead of comparing them (used with the old build only).

The text metrics, and with them every height on the page, follow the font rules the harness copies from
the user's ~/.config/fontconfig (tests/harness.py, Session: "a copy of the real font rules"). The golden
keeps the rendering it was taken under ("render": hinting, hint style, antialiasing); when the user's
rules change, the suite says so in one check instead of failing on moved rectangles. Re-record it the
same way, from the old build, never from the build under test:
    git archive 3a45815 | tar -x -C <scratch>/src; cmake -S <scratch>/src -B <scratch>/build -G Ninja
        -DCMAKE_BUILD_TYPE=Release; cmake --build <scratch>/build
    TM_BUILD=<scratch>/build TM_RECORD_GOLDEN=$PWD/tests/gpu-layout-golden.json ONLY=gpulayout
        prlimit --core=1:1 -- tests/all.sh
(2026-11-27: re-recorded after smoothing off became hintfull; it was taken under hintslight.)"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403
import test_gpu as G  # noqa: E402

GOLDEN = os.path.join(HERE, "gpu-layout-golden.json")
SCALES = ("1", "1.75", "2")
DASH = "—"
THIS_PC_NV = ("dev bus={slot} name=NVIDIA_GeForce_RTX_4070_Ti util=37 mem=12 enc=3 dec=5 used=2048 total=12282 temp=55 "
              "power=30 limit=240 fan=30 gfx=2610 memclk=10501 gen=4 width=16")
POWER_FIRST = "power,3d,copy,enc,dec,vram"          # a desktop's saved choice: power draw in the first place


def session(root, scale, nvml=None, cfg=None):
    env = {"NFUA_GPU_ROOT": root}
    if nvml:
        env.update(NFUA_TASKMGR_TEST_NVML=G.FAKE_NVML, TM_FAKE_NVML=nvml)
    s = Session(scale=scale, extra_env=env)
    if cfg:
        d = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "config.ini"), "w") as f:
            f.write(cfg)
    s.start()
    return s


def settled(s, gid, want, timeout=12):
    """The GPU page once WANT holds and two dumps 0.6 s apart agree on its geometry (values and the stat
    arrangement settle after the first readings)."""
    last = None
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        p = G.page(s, gid, want, 3)
        if p.get("gpu") == gid and want(p):
            if last is not None and p.get("geom") == last.get("geom") and p.get("stats") == last.get("stats"):
                return p
            last = p
        time.sleep(0.6)
    return last or {}


def figures(s, gid):
    """What a golden compares: geometry, texts, graph places of the page and the side list row."""
    p = settled(s, gid, lambda p: p.get("stats", {}).get("Driver version:") and p.get("geom"))
    d = G.devices(s).get(gid, {})
    keep = ("geom", "stats", "captions", "shown", "footers", "slots", "overlays", "graphTops", "title", "model",
            "overflow", "vscroll", "statsWidth")
    return {"page": {k: p.get(k) for k in keep},
            "side": {k: d.get(k) for k in ("title", "line1", "line2", "shown1", "fits1", "fits2", "graphs")}}


HINTSTYLES = {"0": "hintnone", "1": "hintslight", "2": "hintmedium", "3": "hintfull"}


def font_render(s):
    """How fontconfig renders the app's UI font in this session (the user's rules, copied by the harness):
    {"hinting": bool, "hintstyle": "hintfull", "antialias": bool}."""
    family = s.dump().get("font") or "sans-serif"
    p = subprocess.run(["fc-match", "-f", "%{hinting}|%{hintstyle}|%{antialias}", family], env=s.env,
                       capture_output=True, text=True, timeout=10)
    hinting, style, aa = (p.stdout.strip().split("|") + ["", "", ""])[:3]
    return {"hinting": hinting == "True", "hintstyle": HINTSTYLES.get(style, style or "unknown"), "antialias": aa == "True"}


def render_text(r):
    if not r:
        return "not recorded"
    return f"{r.get('hintstyle')}, hinting {'on' if r.get('hinting') else 'off'}, antialias {'on' if r.get('antialias') else 'off'}"


def nvidia_tree(base, scale):
    root = G.tree(base, "none", "lay-nvidia-" + scale)
    G.card(root, 1, "0x10de", "nvidia", G.DGPU_SLOT, 1, {"device/power/runtime_status": "active\n"})
    G.put(os.path.join(root, "proc", "driver", "nvidia", "gpus", G.DGPU_SLOT, "information"), "Model: stand-in\n")
    nv = G.nvml_file(os.path.join(base, "lay-nvidia-" + scale), [THIS_PC_NV.format(slot=G.DGPU_SLOT)])
    return root, nv


SHORT = 560          # a window this short (logical px) needed a vertical scroll bar on an iGPU page before


def short_window(s, scale, gid="gpu"):
    """The page in a short window (a laptop screen): 1060 x SHORT logical pixels."""
    k = float(scale)
    s.tm("resize", int(1060 * k), int(SHORT * k))
    time.sleep(0.8)
    return G.page(s, gid)


# ---------------------------------------------------------------- geometry checks
def inside(r, page):
    return r[0] >= 0 and r[1] >= 0 and r[0] + r[2] <= page[2] + 1


def overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def gapless(geom):
    """The shown graphs tile their area: rows of one or two graphs, a row of two splits the width, no row has a
    hole (a single graph spans the whole width), nothing overlaps. Returns '' or what is wrong."""
    rects = [r for r in geom.get("graphs", []) if r]
    if not rects:
        return "no graph shown"
    left = min(r[0] for r in rects)
    right = max(r[0] + r[2] for r in rects)
    width = right - left
    rows = {}
    for r in rects:
        rows.setdefault(r[1], []).append(r)
    for y, row in rows.items():
        if len(row) > 2:
            return f"row at {y}: {len(row)} graphs"
        if len(row) == 1 and row[0][2] < width - 2:
            return f"row at {y}: one graph {row[0][2]} px of {width} (a hole beside it)"
        if len(row) == 2 and abs(row[0][2] + row[1][2] - width) > width * 0.05:
            return f"row at {y}: two graphs {row[0][2]} + {row[1][2]} px of {width}"
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if overlap(a, b):
                return f"overlap {a} {b}"
    return ""


def stat_holes(geom, page_stats):
    """Shown big values (not the key/value table) sit in columns without an empty cell before a filled one."""
    return [k for k, r in geom.get("stats", {}).items() if r and k in page_stats and page_stats[k] == DASH]


# ---------------------------------------------------------------- the cases
def test_this_pc(base):
    """This PC (NVIDIA-only desktop): every figure equals the golden recorded from the build before."""
    record = os.environ.get("TM_RECORD_GOLDEN")
    out = {}
    try:
        with open(GOLDEN) as f:
            golden = json.load(f)
    except (OSError, ValueError):
        golden = None
    for scale in SCALES:
        root, nv = nvidia_tree(base, scale)
        s = session(root, scale, nv)
        try:
            s.tab("performance")
            wait_for(lambda: G.devices(s).get("gpu", {}).get("line1"), 10)
            got = figures(s, "gpu")
            out[scale] = got
            render = font_render(s)
            out.setdefault("render", render)
            if record:
                continue
            was = (golden or {}).get("render")
            name = f"this PC at {scale}x: the golden was taken under this run's font rendering"
            if was != render:
                name += (f" (golden: {render_text(was)}; now: {render_text(render)}; the user's fontconfig changed: "
                         "re-record the golden from the old build, see the docstring of tests/test_gpulayout.py)")
            if not check(name, was == render, GOLDEN):
                continue
            want = (golden or {}).get(scale)
            if not check(f"this PC at {scale}x: a golden figure set exists", want is not None, GOLDEN):
                continue
            for part in ("geom", "stats", "captions", "shown", "footers", "slots", "overlays", "graphTops", "title",
                         "model", "overflow", "vscroll"):
                check(f"this PC at {scale}x: page {part} unchanged", got["page"].get(part) == want["page"].get(part),
                      (got["page"].get(part), want["page"].get(part)))
            check(f"this PC at {scale}x: side list row unchanged", got["side"] == want["side"], (got["side"], want["side"]))
        finally:
            s.close()
    if record:
        with open(record, "w") as f:
            json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=True)
        print("   recorded", record)


def xe_tree(base, scale):
    root = G.tree(base, "none", "lay-xe-" + scale)
    G.card(root, 0, "0x8086", "xe", G.IGPU_SLOT, 1, {
        "device/device": "0x46a6\n", "device/revision": "0x0c\n", "device/power/runtime_status": "active\n",
        "device/tile0/gt0/freq0/act_freq": "1300\n", "device/tile0/gt0/freq0/cur_freq": "1300\n"})
    os.makedirs(os.path.join(root, "usr", "share", "misc"), exist_ok=True)
    G.put(os.path.join(root, "usr", "share", "misc", "pci.ids"),
          "8086  Intel Corporation\n\t46a6  Alder Lake-P GT2 [Iris Xe Graphics]\n\t0166  3rd Gen Core processor Graphics Controller\n")
    return root


def xe_busy_client(slot, client, share, system_kib):
    def fn(t):
        total = int(t * 1e9) + 1000
        return (f"drm-driver:\txe\ndrm-pdev:\t{slot}\ndrm-client-id:\t{client}\n"
                f"drm-resident-system:\t{system_kib} KiB\ndrm-total-system:\t{system_kib} KiB\n"
                f"drm-cycles-rcs:\t{int(total * share)}\ndrm-total-cycles-rcs:\t{total}\n"
                f"drm-cycles-bcs:\t0\ndrm-total-cycles-bcs:\t{total}\n"
                f"drm-cycles-vcs:\t0\ndrm-total-cycles-vcs:\t{total}\n")
    return fn


def test_iris_xe(base):
    """An Intel iGPU laptop (xe) with a desktop's saved GPU graph choice (power first): the side list graph shows
    a metric the card has (3D at 94 %), no graph place is left blank, Shared GPU memory takes the dedicated memory
    place, absent tiles and rows are gone, one clock reads "1300 MHz", and the page needs no vertical scroll bar."""
    for scale in SCALES:
        root = xe_tree(base, scale)
        f = G.Fdinfo(root)
        s = session(root, scale, cfg=f"[perf]\ngpuSlots={POWER_FIRST}\npage=gpu\n")
        try:
            pid = s.spawn(["sleep", "300"]).pid
            f.add(pid, [5], xe_busy_client(G.IGPU_SLOT, 3, 0.94, 600 * 1024))
            f.start()
            s.tab("performance")
            p = settled(s, "gpu", lambda p: p.get("stats", {}).get("Utilization") == "94%"
                        and p.get("stats", {}).get("Shared GPU memory:") not in (None, DASH))
            st, geom = p.get("stats", {}), p.get("geom", {})
            side = G.devices(s).get("gpu", {})
            check(f"iris xe {scale}x: friendly name from pci.ids", side.get("line1") == "Intel Iris Xe Graphics", side)
            check(f"iris xe {scale}x: the side list graph is not bound to the absent power draw: it draws 3D",
                  side.get("metric") == "3d" and side.get("max") == 100, side)
            check(f"iris xe {scale}x: the side list ring holds the 94 % load",
                  (side.get("last") or 0) > 85, side)
            shown_caps = [c for c, on in zip(p.get("captions", []), p.get("shown", [])) if on]
            check(f"iris xe {scale}x: no power / fan / temperature / dedicated memory graph; Shared GPU memory shown",
                  "Power draw" not in shown_caps and "Fan speed" not in shown_caps and "GPU Temperature" not in shown_caps
                  and "Dedicated GPU memory usage" not in shown_caps and "Shared GPU memory usage" in shown_caps, shown_caps)
            check(f"iris xe {scale}x: no shown graph says 'Not reported'",
                  not any(o for o, on in zip(p.get("overlays", []), p.get("shown", [])) if on), p.get("overlays"))
            why = gapless(geom)
            check(f"iris xe {scale}x: the graphs tile their area (no hole)", not why, (why, geom.get("graphs")))
            check(f"iris xe {scale}x: absent tiles and rows are gone",
                  all(geom.get("stats", {}).get(k) is None for k in ("Dedicated GPU memory", "GPU Temperature", "Power draw",
                                                                    "Fan speed", "PCIe link:", "PCIe traffic:", "Power limit:")),
                  {k: v for k, v in geom.get("stats", {}).items() if v})
            check(f"iris xe {scale}x: no shown tile or row reads a dash", not stat_holes(geom, st), stat_holes(geom, st))
            check(f"iris xe {scale}x: one clock: '1300 MHz'", st.get("Clock speeds") == "1300 MHz", st.get("Clock speeds"))
            small = short_window(s, scale)
            check(f"iris xe {scale}x: the page fits without a vertical scroll bar, nothing cut (default size and "
                  f"a short window, 1060 x {SHORT} at 1x)",
                  p.get("vscroll") is False and small.get("vscroll") is False and p.get("overflow", 1) <= 0 and not p.get("cut")
                  and not small.get("cut"), (p.get("vscroll"), small.get("vscroll"), p.get("cut"), small.get("cut")))
        finally:
            f.close()
            s.close()


def hybrid_tree(base, scale):
    """card0 = AMD dGPU (runtime suspended), card1 = Intel i915 iGPU that drives the screen (boot_vga 1)."""
    root = G.tree(base, "none", "lay-hybrid-" + scale)
    G.card(root, 0, "0x1002", "amdgpu", G.AMD_SLOT, 0, dict(G.AMD_FILES, **{"device/power/runtime_status": "suspended\n"}))
    G.card(root, 1, "0x8086", "i915", G.IGPU_SLOT, 1, {
        "device/device": "0x9a49\n", "device/power/runtime_status": "active\n", "gt_act_freq_mhz": "1100\n"})
    return root


def test_hybrid(base):
    """Intel + AMD laptop, the dGPU asleep, a saved order that split the GPUs: GPU 0 = the boot_vga iGPU,
    both GPUs side by side in the list (also after a restart), the dGPU says Powered down, both pages gapless."""
    for scale in SCALES:
        root = hybrid_tree(base, scale)
        f = G.Fdinfo(root)
        s = session(root, scale)
        try:
            pid = s.spawn(["sleep", "300"]).pid
            f.add(pid, [4], G.i915_client(G.IGPU_SLOT, 7, render=0.5, capacity=1, system_kib=300 * 1024))
            f.start()
            s.tab("performance")
            wait_for(lambda: "gpu:1" in G.devices(s), 10)
            s.tm("tabcmd", "move", "gpu", 2)             # what the laptop had: cpu,mem,gpu,<disks>,<nets>,gpu:1
            order = [d["id"] for d in s.dump().get("data", {}).get("devices", [])]
            others = [i for i in order if not i.startswith("gpu")]
            if not check(f"hybrid {scale}x: the stand-in has disks / adapters between the GPUs to split",
                         len(others) > 2, order):
                continue
            gi = [i for i, d in enumerate(order) if d.startswith("gpu")]
            check(f"hybrid {scale}x: the GPUs stay one block in the list (moved GPU 0 up)",
                  order[2:4] == ["gpu", "gpu:1"] and gi == [2, 3], order)
            devs = G.devices(s)
            check(f"hybrid {scale}x: GPU 0 is the iGPU that drives the screen (boot_vga), GPU 1 the AMD card",
                  devs.get("gpu", {}).get("line1", "").startswith("Intel") and devs.get("gpu:1", {}).get("line2") == "Powered down",
                  (devs.get("gpu"), devs.get("gpu:1")))
            st = s.dump().get("stats", {})
            check(f"hybrid {scale}x: GPU 0 = slot of the iGPU", [g["slot"] for g in st.get("gpus", [])] == [G.IGPU_SLOT, G.AMD_SLOT],
                  st.get("gpus"))
            p0 = settled(s, "gpu", lambda p: p.get("stats", {}).get("Utilization") not in (None, DASH, "0%"))
            why = gapless(p0.get("geom", {}))
            check(f"hybrid {scale}x: iGPU page gapless", not why, (why, p0.get("geom", {}).get("graphs")))
            small = short_window(s, scale)
            check(f"hybrid {scale}x: iGPU page fits without a vertical scroll bar (also in a short window)",
                  p0.get("vscroll") is False and small.get("vscroll") is False, (p0.get("vscroll"), small.get("vscroll")))
            s.tm("resize", int(1060 * float(scale)), int(700 * float(scale)))
            p1 = settled(s, "gpu:1", lambda p: p.get("geom"))
            why = gapless(p1.get("geom", {}))
            check(f"hybrid {scale}x: the sleeping dGPU's page is gapless and says Powered down",
                  not why and all(o.startswith("Powered down") for o, on in zip(p1.get("overlays", []), p1.get("shown", [])) if on),
                  (why, p1.get("overlays")))
            s.client("--quit")
            s.app.wait(5)
            s.start()
            s.tab("performance")
            wait_for(lambda: "gpu:1" in G.devices(s), 10)
            order2 = [d["id"] for d in s.dump().get("data", {}).get("devices", [])]
            check(f"hybrid {scale}x: after a restart (saved order cpu,mem,gpu,..,gpu:1) still one block",
                  order2[2:4] == ["gpu", "gpu:1"], order2)
        finally:
            f.close()
            s.close()


def test_saved_split(base):
    """The laptop's own saved order string (GPU 1 at the end, behind disks and adapters): one block."""
    root = hybrid_tree(base, "split")
    s = session(root, "2")
    try:
        s.tab("performance")
        wait_for(lambda: "gpu:1" in G.devices(s), 10)
        order = [d["id"] for d in s.dump().get("data", {}).get("devices", [])]
        rest = [i for i in order if not i.startswith("gpu") and i not in ("cpu", "mem")]
        saved = ",".join(["cpu", "mem", "gpu"] + rest + ["gpu:1"])
        s.client("--quit")
        s.app.wait(5)
        cfg = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr", "config.ini")
        text = open(cfg).read()
        import re
        text = re.sub(r"(?m)^order=.*\n", "", text)
        line = f'order="{saved}"\n'                  # quoted: QSettings reads a bare a,b,c as a list
        text = text.replace("[perf]\n", "[perf]\n" + line) if "[perf]\n" in text else text + "\n[perf]\n" + line
        with open(cfg, "w") as f:
            f.write(text)
        s.start()
        s.tab("performance")
        wait_for(lambda: "gpu:1" in G.devices(s), 10)
        order = [d["id"] for d in s.dump().get("data", {}).get("devices", [])]
        check("saved split order: GPU 0 and GPU 1 side by side", order[2:4] == ["gpu", "gpu:1"], (saved, order))
    finally:
        s.close()


def test_old_i915(base):
    """Ivy Bridge HD 4000 (8086:0166): fdinfo with memory but without engine counters: Utilization "—"
    (no flat 0 %), the name from the clean table, no 3D graph of zeros; with a busy source from the
    PMU helper stand-in (tests/fakepmu.py): the busy share."""
    root = G.tree(base, "none", "lay-ivb")
    G.card(root, 0, "0x8086", "i915", G.IGPU_SLOT, 1, {
        "device/device": "0x0166\n", "device/revision": "0x09\n", "device/power/runtime_status": "active\n",
        "gt_act_freq_mhz": "650\n", "gt_cur_freq_mhz": "650\n"})
    os.makedirs(os.path.join(root, "usr", "share", "misc"), exist_ok=True)
    G.put(os.path.join(root, "usr", "share", "misc", "pci.ids"),
          "8086  Intel Corporation\n\t0166  3rd Gen Core processor Graphics Controller\n")
    mem_only = lambda t: (f"drm-driver:\ti915\ndrm-pdev:\t{G.IGPU_SLOT}\ndrm-client-id:\t4\n"     # noqa: E731
                          "drm-total-system0:\t81920 KiB\ndrm-resident-system0:\t81920 KiB\n")
    for helper in (None, "fake"):
        f = G.Fdinfo(root)
        env = {}
        if helper:
            env["NFUA_TASKMGR_PMU_HELPER"] = os.path.join(HERE, "fakepmu.py")
            env["TM_FAKE_PMU_BUSY"] = "0.62"
            env["TM_FAKE_PMU_LOG"] = os.path.join(base, "fakepmu-window.log")
        s = Session(scale="2", extra_env=dict(env, NFUA_GPU_ROOT=root))
        s.start()
        try:
            pid = s.spawn(["sleep", "300"]).pid
            f.add(pid, [4], mem_only)
            f.start()
            s.tab("performance")
            want = (lambda p: p.get("stats", {}).get("Utilization") == "62%") if helper else \
                   (lambda p: p.get("stats", {}).get("Shared GPU memory:") not in (None, DASH))
            p = settled(s, "gpu", want)
            st = p.get("stats", {})
            side = G.devices(s).get("gpu", {})
            check(f"old i915 ({helper or 'no busy source'}): name 'Intel HD Graphics 4000'",
                  side.get("line1") == "Intel HD Graphics 4000", side)
            if not helper:
                check("old i915 (no busy source): Utilization '—', side line '—', never a flat 0 %",
                      st.get("Utilization") == DASH and side.get("line2") == DASH, (st.get("Utilization"), side.get("line2")))
                caps = [c for c, on in zip(p.get("captions", []), p.get("shown", [])) if on]
                check("old i915 (no busy source): no engine graph of zeros; Shared GPU memory shown",
                      "3D" not in caps and "Copy" not in caps and "Shared GPU memory usage" in caps, caps)
                check("old i915 (no busy source): the page is gapless", not gapless(p.get("geom", {})), p.get("geom"))
            else:
                check("old i915 (PMU busy source): Utilization 62 %, side line 62 %, a 3D graph",
                      st.get("Utilization") == "62%" and side.get("line2", "").startswith("62%")
                      and "3D" in [c for c, on in zip(p.get("captions", []), p.get("shown", [])) if on],
                      (st.get("Utilization"), side.get("line2"), p.get("captions")))
                logf = env["TM_FAKE_PMU_LOG"]
                s.client("--hide")
                ended = wait_for(lambda: open(logf).read().split()[-1:] == ["end"], 6)
                n1 = open(logf).read().count("read")
                time.sleep(3)
                n2 = open(logf).read().count("read")
                check("old i915 (PMU busy source): window closed: the helper ends, nothing read while hidden",
                      ended and n1 == n2, (n1, n2, open(logf).read()[-80:]))
                s.client("--show", "performance")
                again = wait_for(lambda: open(logf).read().count("start") == 2 and open(logf).read().count("read") > n2, 8)
                check("old i915 (PMU busy source): window open again: the helper starts again", again, open(logf).read()[-120:])
        finally:
            f.close()
            s.close()


def main():
    import tempfile
    base = tempfile.mkdtemp(prefix="tm-gpulayout.")
    try:
        test_this_pc(base)
        if not os.environ.get("TM_RECORD_GOLDEN"):
            test_iris_xe(base)
            test_hybrid(base)
            test_saved_split(base)
            test_old_i915(base)
    finally:
        if base.startswith(tempfile.gettempdir() + "/tm-gpulayout."):
            subprocess.run(["rm", "-rf", "--", base])
    return summary("gpulayout")


if __name__ == "__main__":
    sys.exit(main())
