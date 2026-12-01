#!/usr/bin/env python3
"""The CPU page on stand-in trees ($NFUA_SYSROOT: proc/cpuinfo, proc/stat, sys/devices/cpu_core|cpu_atom,
sys/class/hwmon, sys/class/thermal): a hybrid laptop CPU (P cores + E cores: the clock averages of each
kind apart, the Speed line, the side list's two lines, P / E labels on the per-core graphs), an AMD laptop
CPU and an ordinary one (one average, as before), the package temperature (coretemp / k10temp / thermal
zone, looked for once). Of the real system only this PC's own CPU is read, for the "unchanged" checks."""
import re
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def cpu_tree(base, name, mhz, p_list=None, e_list=None, model="Stand-in CPU"):
    """ROOT with proc/cpuinfo (one block per logical CPU, its clock from MHZ), proc/stat and, for a
    hybrid CPU, sys/devices/cpu_core/cpus (P_LIST) and sys/devices/cpu_atom/cpus (E_LIST)."""
    root = os.path.join(base, name)
    blocks = []
    for i, m in enumerate(mhz):
        blocks.append(f"processor\t: {i}\nvendor_id\t: StandIn\nmodel name\t: {model}\nphysical id\t: 0\n"
                      f"core id\t\t: {i}\ncpu MHz\t\t: {m:.3f}\nbogomips\t: 4200.00\nflags\t\t: fpu vmx\n\n")
    put(os.path.join(root, "proc", "cpuinfo"), "".join(blocks))
    stat = "cpu  100 0 100 10000 0 0 0 0 0 0\n" + "".join(f"cpu{i} 10 0 10 1000 0 0 0 0 0 0\n" for i in range(len(mhz)))
    put(os.path.join(root, "proc", "stat"), stat + "intr 0\nctxt 0\nbtime 0\nprocesses 1\n")
    for i in range(len(mhz)):
        os.makedirs(os.path.join(root, "sys", "devices", "system", "cpu", f"cpu{i}"), exist_ok=True)
    if p_list is not None:
        put(os.path.join(root, "sys", "devices", "cpu_core", "cpus"), p_list + "\n")
    if e_list is not None:
        put(os.path.join(root, "sys", "devices", "cpu_atom", "cpus"), e_list + "\n")
    os.makedirs(os.path.join(root, "sys", "class", "drm"), exist_ok=True)     # no GPU in these trees
    return root


def hwmon(root, n, name, temps):
    """sys/class/hwmon/hwmonN with name NAME and TEMPS = [(label, millidegrees), ...] as temp1, temp2 ..."""
    d = os.path.join(root, "sys", "class", "hwmon", f"hwmon{n}")
    put(os.path.join(d, "name"), name + "\n")
    for i, (label, mdeg) in enumerate(temps, 1):
        put(os.path.join(d, f"temp{i}_label"), label + "\n")
        put(os.path.join(d, f"temp{i}_input"), f"{mdeg}\n")
    return d


def zone(root, n, kind, mdeg):
    d = os.path.join(root, "sys", "class", "thermal", f"thermal_zone{n}")
    put(os.path.join(d, "type"), kind + "\n")
    put(os.path.join(d, "temp"), f"{mdeg}\n")


def throttle_files(root, n, package=51571, core=12):
    for i in range(n):
        d = os.path.join(root, "sys", "devices", "system", "cpu", f"cpu{i}")
        put(os.path.join(d, "thermal_throttle", "package_throttle_count"), f"{package}\n")
        put(os.path.join(d, "thermal_throttle", "core_throttle_count"), f"{core}\n")
        put(os.path.join(d, "topology", "physical_package_id"), "0\n")


def bump_package(root, n, package):
    for i in range(n):
        put(os.path.join(root, "sys", "devices", "system", "cpu", f"cpu{i}", "thermal_throttle", "package_throttle_count"),
            f"{package}\n")


def intel_laptop(base, name):
    """4 P cores x 2 threads (CPUs 0-7) + 8 E cores (8-15), coretemp with a package reading, other sensors too,
    thermal throttle counters."""
    root = cpu_tree(base, name, HYBRID_MHZ, "0-7", "8-15", "Stand-in hybrid laptop CPU")
    throttle_files(root, 16)
    hwmon(root, 0, "acpitz", [("", 50000)])
    hwmon(root, 3, "nvme", [("Composite", 40000)])
    hwmon(root, 6, "coretemp", [("Package id 0", 91000), ("Core 0", 88000), ("Core 4", 90000)])
    zone(root, 0, "acpitz", 50000)
    zone(root, 9, "x86_pkg_temp", 92000)
    return root


def amd_laptop(base, name):
    """8 cores x 2 threads, k10temp (Tctl + a CCD reading), not hybrid."""
    root = cpu_tree(base, name, [1400.0, 3800.0] * 8, model="Stand-in laptop APU")
    hwmon(root, 1, "amdgpu", [("edge", 47000)])
    hwmon(root, 4, "k10temp", [("Tctl", 55500), ("Tccd1", 51000)])
    return root


# 4 P cores with two threads each (CPUs 0-7) at 3.1 GHz, 8 E cores (CPUs 8-15) at 0.9 GHz
HYBRID_MHZ = [3100.0] * 8 + [900.0] * 8


def probe(root, n=1, extra_env=None):
    env = {k: v for k, v in os.environ.items() if k != "DISPLAY"}
    env.update(extra_env or {})
    if root:
        env["NFUA_SYSROOT"] = root
    else:
        env.pop("NFUA_SYSROOT", None)
    p = subprocess.run([BIN, "--cpu-list", str(n)], env=env, capture_output=True, text=True, timeout=60)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"error": p.stdout + p.stderr, "rc": p.returncode}


def test_reader(base):
    d = probe(cpu_tree(base, "hybrid", HYBRID_MHZ, "0-7", "8-15"))
    check("hybrid: P / E kinds from cpu_core / cpu_atom", d.get("hybrid") is True and d.get("kinds") == [1] * 8 + [2] * 8, d)
    check("hybrid: P and E averages apart (3.1 / 0.9 GHz), the plain average as before (2.0 GHz)",
          d.get("mhzP") == 3100 and d.get("mhzE") == 900 and d.get("mhz") == 2000, d)

    d = probe(cpu_tree(base, "hybrid-lists", [3000.0, 1000.0, 3000.0, 1000.0, 1000.0, 3000.0], "0,2,5", "1,3-4"))
    check("hybrid: CPU lists with commas and ranges", d.get("kinds") == [1, 2, 1, 2, 2, 1]
          and d.get("mhzP") == 3000 and d.get("mhzE") == 1000, d)

    d = probe(cpu_tree(base, "plain", [3900.0, 4100.0, 4000.0, 4000.0]))
    check("ordinary CPU: one average, no kinds", d.get("hybrid") is False and d.get("kinds") == []
          and d.get("mhz") == 4000 and d.get("mhzP") == 0 and d.get("mhzE") == 0, d)

    d = probe(cpu_tree(base, "core-only", [4000.0] * 4, "0-3"))
    check("only cpu_core listed: not hybrid", d.get("hybrid") is False and d.get("mhzP") == 0, d)

    d = probe(cpu_tree(base, "atom-empty", [4000.0] * 4, "0-3", ""))
    check("cpu_atom empty (E cores switched off): not hybrid", d.get("hybrid") is False and d.get("mhzE") == 0, d)

    d = probe(cpu_tree(base, "hybrid-3", HYBRID_MHZ, "0-7", "8-15"), 3)
    check("the kind files are read once, the clocks every time", d.get("kindReads") == 1 and len(d.get("steps", [])) == 3, d)

    # M-198: hybrid P+E busy-weighted headline clock + fallback to active P+E peak
    e_heavy_mhz = [500.0] * 8 + [2900.0] * 8
    eroot = cpu_tree(base, "hybrid-e-load", e_heavy_mhz, "0-7", "8-15")
    d0 = probe(eroot)
    check("M-198 hybrid fallback (no busy delta): P idle 500 / E active 2900 -> P+E peak 2900 MHz",
          abs((d0.get("mhzHeadline") or 0) - 2900.0) < 1.0, d0)
    # Two-step probe with proc/stat delta: E-cores 90% busy @ 2900 MHz, P-cores 0% busy @ 500 MHz
    import threading, time as _time
    def _bump_stat(r, busy_indices, busy_ticks=900, idle_ticks=100):
        _time.sleep(0.35)
        lines = [f"cpu  {busy_ticks * len(busy_indices)} 0 0 {idle_ticks * len(busy_indices) + 1000 * (16 - len(busy_indices))} 0 0 0 0 0 0\n"]
        for i in range(16):
            if i in busy_indices:
                lines.append(f"cpu{i} {10 + busy_ticks} 0 10 {1000 + idle_ticks} 0 0 0 0 0 0\n")
            else:
                lines.append(f"cpu{i} 10 0 10 2000 0 0 0 0 0 0\n")
        put(os.path.join(r, "proc", "stat"), "".join(lines) + "intr 0\nctxt 0\nbtime 0\nprocesses 1\n")
    th = threading.Thread(target=_bump_stat, args=(eroot, set(range(8, 16))))
    th.start()
    d2 = probe(eroot, 2)
    th.join()
    s1 = d2.get("steps", [{}])[0]
    s2 = d2.get("steps", [{}, {}])[1]
    check("M-198 hybrid E-core unpacking load: step 1 fallback = 2900, step 2 weighted = 2900 MHz",
          abs((s1.get("mhzHeadline") or 0) - 2900.0) < 1.0 and abs((s2.get("mhzHeadline") or 0) - 2900.0) < 1.0, (s1, s2))

    mixed_mhz = [3800.0] * 8 + [2800.0] * 8
    mroot = cpu_tree(base, "hybrid-mixed-load", mixed_mhz, "0-7", "8-15")
    def _bump_mixed(r):
        _time.sleep(0.35)
        lines = ["cpu  1000 0 0 10000 0 0 0 0 0 0\n"]
        for i in range(16):
            if i < 8:
                lines.append(f"cpu{i} 610 0 10 {1400} 0 0 0 0 0 0\n")   # 60% busy
            else:
                lines.append(f"cpu{i} 810 0 10 {1200} 0 0 0 0 0 0\n")   # 80% busy
        put(os.path.join(r, "proc", "stat"), "".join(lines) + "intr 0\nctxt 0\nbtime 0\nprocesses 1\n")
    th = threading.Thread(target=_bump_mixed, args=(mroot,))
    th.start()
    dm = probe(mroot, 2)
    th.join()
    sm2 = dm.get("steps", [{}, {}])[1]
    want_mixed = (8 * 60 * 3800.0 + 8 * 80 * 2800.0) / (8 * 60 + 8 * 80)
    check("M-198 hybrid mixed P+E load: weighted average = 3228.6 MHz",
          abs((sm2.get("mhzHeadline") or 0) - want_mixed) < 5.0, (sm2, want_mixed))

    hroot = cpu_tree(base, "homo-active", [4500.0] * 2 + [1200.0] * 14)
    d_h0 = probe(hroot)
    th = threading.Thread(target=_bump_stat, args=(hroot, {0, 1}))
    th.start()
    d_h2 = probe(hroot, 2)
    th.join()
    sh2 = d_h2.get("steps", [{}, {}])[1]
    want_homo_fallback = (2 * 4500.0 + 14 * 1200.0) / 16.0
    check("M-198 homogeneous CPU: zero-delta fallback = all-core avg, active delta = weighted 4500 MHz",
          abs((d_h0.get("mhzHeadline") or 0) - want_homo_fallback) < 1.0
          and abs((sh2.get("mhzHeadline") or 0) - 4500.0) < 1.0, (d_h0, sh2))

    # M-198 P1: sparse offline CPUs (nosmt: odd siblings 1,3,5,7 offline; high E-cores 12-15 active @ 3100 MHz)
    sparse_ids = [0, 2, 4, 6] + list(range(8, 16))
    sparse_mhz = {0: 500.0, 2: 500.0, 4: 500.0, 6: 500.0,
                  8: 900.0, 9: 900.0, 10: 900.0, 11: 900.0,
                  12: 3100.0, 13: 3100.0, 14: 3100.0, 15: 3100.0}
    sroot = os.path.join(base, "hybrid-sparse")
    put(os.path.join(sroot, "proc", "cpuinfo"), "".join(
        f"processor\t: {i}\nvendor_id\t: StandIn\nmodel name\t: Stand-in sparse hybrid CPU\nphysical id\t: 0\n"
        f"core id\t\t: {i}\ncpu MHz\t\t: {sparse_mhz[i]:.3f}\nbogomips\t: 4200.00\nflags\t\t: fpu vmx\n\n"
        for i in sparse_ids))
    put(os.path.join(sroot, "proc", "stat"),
        "cpu  100 0 100 10000 0 0 0 0 0 0\n"
        + "".join(f"cpu{i} 10 0 10 1000 0 0 0 0 0 0\n" for i in sparse_ids)
        + "intr 0\nctxt 0\nbtime 0\nprocesses 1\n")
    for i in sparse_ids:
        os.makedirs(os.path.join(sroot, "sys", "devices", "system", "cpu", f"cpu{i}"), exist_ok=True)
    put(os.path.join(sroot, "sys", "devices", "cpu_core", "cpus"), "0,2,4,6\n")
    put(os.path.join(sroot, "sys", "devices", "cpu_atom", "cpus"), "8-15\n")
    os.makedirs(os.path.join(sroot, "sys", "class", "drm"), exist_ok=True)
    def _bump_sparse(r):
        _time.sleep(0.35)
        lines = ["cpu  3700 0 100 14000 0 0 0 0 0 0\n"]
        for i in sparse_ids:
            lines.append(f"cpu{i} {'910 0 10 1100' if i >= 12 else '10 0 10 2000'} 0 0 0 0 0 0\n")
        put(os.path.join(r, "proc", "stat"), "".join(lines) + "intr 0\nctxt 0\nbtime 0\nprocesses 1\n")
    th = threading.Thread(target=_bump_sparse, args=(sroot,))
    th.start()
    ds = probe(sroot, 2)
    th.join()
    ss2 = ds.get("steps", [{}, {}])[1]
    check("M-198 sparse offline CPUs (nosmt): cpuProbe matches logical IDs 12-15 -> 3100 MHz",
          abs((ss2.get("mhzHeadline") or 0) - 3100.0) < 1.0, ss2)

    # package temperature
    d = probe(intel_laptop(base, "temp-coretemp"))
    check("temperature: coretemp 'Package id 0' (not a core, not acpitz, not the thermal zone)",
          d.get("tempC") == 91 and d.get("tempSensor") == "coretemp Package id 0", d)
    d = probe(amd_laptop(base, "temp-k10-tctl"))
    check("temperature: k10temp Tctl (not a CCD, not the iGPU's sensor)", d.get("tempC") == 55.5
          and d.get("tempSensor") == "k10temp Tctl", d)
    root = amd_laptop(base, "temp-k10-tdie")
    hwmon(root, 4, "k10temp", [("Tctl", 75000), ("Tdie", 65000)])
    d = probe(root)
    check("temperature: k10temp Tdie before Tctl (Tctl may carry an offset)", d.get("tempC") == 65
          and d.get("tempSensor") == "k10temp Tdie", d)
    root = cpu_tree(base, "temp-zone", [2000.0] * 4)
    hwmon(root, 0, "acpitz", [("", 50000)])
    zone(root, 0, "acpitz", 50000)
    zone(root, 1, "x86_pkg_temp", 77000)
    d = probe(root)
    check("temperature: no CPU hwmon driver: the x86_pkg_temp thermal zone", d.get("tempC") == 77
          and d.get("tempSensor") == "thermal zone x86_pkg_temp", d)
    root = cpu_tree(base, "temp-none", [2000.0] * 4)
    hwmon(root, 0, "acpitz", [("", 50000)])
    d = probe(root, 3)
    check("temperature: no CPU sensor: none shown, looked for once in three readings", d.get("tempC") is None
          and d.get("tempSensor") == "" and d.get("sensorScans") == 1 and all(x.get("tempC") is None for x in d.get("steps", [])), d)

    # thermal throttling counters
    d = probe(intel_laptop(base, "throttle-intel"), 2)
    check("throttle: counters found once, package counted once per package (not per CPU), cores summed",
          d.get("throttleScans") == 1 and d.get("throttle") == 0 and d.get("throttlePackage") == 51571
          and d.get("throttleCore") == 12 * 16, d)
    root = amd_laptop(base, "throttle-amd")
    log = root + "-opens.log"
    env_pre = {"LD_PRELOAD": os.path.join(BUILD, "libtm-opencount.so"), "TM_OPEN_LOG": log, "TM_OPEN_PREFIX": root + "/"}
    d = probe(root, 4, env_pre)
    missing = {}
    for line in open(log) if os.path.exists(log) else []:
        err, path = line.rstrip("\n").split(" ", 1)
        if err == "2":
            missing[path] = missing.get(path, 0) + 1
    check("throttle: none on this CPU (no thermal_throttle): not reported, looked for once",
          d.get("throttle") == -1 and d.get("throttleScans") == 1 and len(d.get("steps", [])) == 4, d)
    check("no polling (CPU): in four readings every missing file asked at most once (counted opens)",
          os.path.exists(log) and not {p: n for p, n in missing.items() if n > 1}, missing)

    d = probe(None)
    real_hybrid = os.path.exists("/sys/devices/cpu_atom/cpus") and os.path.exists("/sys/devices/cpu_core/cpus")
    check("this computer's CPU: hybrid only if it is one (this PC: no), one average",
          d.get("hybrid") is real_hybrid and (real_hybrid or (d.get("mhzP") == 0 and (d.get("mhz") or 0) > 0)), d)


def cpu_page(s, want=None, timeout=10):
    def get():
        s.tm("tabcmd", "select", "cpu")
        d = s.dump().get("data", {})
        p = d.get("page", {})
        return d if p.get("title") == "CPU" and (want is None or want(d)) else None
    return wait_for(get, timeout, 0.2) or s.dump().get("data", {})


def side(d, id_="cpu"):
    return next((i for i in d.get("devices", []) if i["id"] == id_), {})


def session(root):
    s = Session(extra_env={"NFUA_SYSROOT": root, "NFUA_GPU_ROOT": root})
    s.start()
    s.tab("performance")
    return s


def test_hybrid_window(base):
    s = session(cpu_tree(base, "gui-hybrid", HYBRID_MHZ, "0-7", "8-15", "Stand-in hybrid CPU"))
    try:
        d = cpu_page(s, lambda d: d["page"].get("stats", {}).get("Speed"))
        st = d.get("page", {}).get("stats", {})
        check("window hybrid: Speed = single active/highest P-core clock", st.get("Speed") == "3.10 GHz", st)
        check("window hybrid: P / E clocks in spec table", st.get("P / E clocks:") == "3.10 / 0.90 GHz", st)
        check("window hybrid: Cores shows P + E split", st.get("Cores:") == "16 (8P + 8E)"
              and st.get("Logical processors:") == "16"
              and d.get("page", {}).get("model") == "Stand-in hybrid CPU", (st, d.get("page", {}).get("model")))
        c = side(d)
        check("window hybrid: clean single-line sidebar with primary P clock",
              c.get("line1", "").endswith(" 3.10 GHz") and not c.get("line2"), c)
    finally:
        s.close()

    # Unequal P cores: main Speed + sidebar show highest active P-core clock (3.80 GHz),
    # while P / E clocks in spec table keeps the P/E averages (2.70 / 0.90 GHz).
    unequal = [3800.0, 3800.0, 1600.0, 1600.0, 2700.0, 2700.0, 2700.0, 2700.0] + [900.0] * 8
    s = session(cpu_tree(base, "gui-hybrid-maxp", unequal, "0-7", "8-15", "Stand-in hybrid CPU"))
    try:
        d = cpu_page(s, lambda d: d["page"].get("stats", {}).get("Speed"))
        st = d.get("page", {}).get("stats", {})
        c = side(d)
        check("unequal P cores: main Speed & sidebar show highest P clock (3.80 GHz)",
              st.get("Speed") == "3.80 GHz" and c.get("line1", "").endswith(" 3.80 GHz") and not c.get("line2"), (st, c))
        check("unequal P cores: P / E clocks row keeps P/E averages (2.70 / 0.90 GHz)",
              st.get("P / E clocks:") == "2.70 / 0.90 GHz", st)
    finally:
        s.close()

    # M-198 GUI: idle P-cores (500 MHz, 0% busy) + heavy E-core unpacking load (2900 MHz, 90% busy)
    e_root = cpu_tree(base, "gui-hybrid-ecore", [500.0] * 8 + [2900.0] * 8, "0-7", "8-15", "Stand-in hybrid CPU")
    s = session(e_root)
    try:
        # Advance proc/stat once so Sampler computes non-zero busy_pct on E-cores (8-15) and 0% on P-cores (0-7)
        lines = ["cpu  7300 0 100 18000 0 0 0 0 0 0\n"]
        for i in range(16):
            lines.append(f"cpu{i} {'910 0 10 1100' if i >= 8 else '10 0 10 2000'} 0 0 0 0 0 0\n")
        put(os.path.join(e_root, "proc", "stat"), "".join(lines) + "intr 0\nctxt 0\nbtime 0\nprocesses 1\n")
        d = cpu_page(s, lambda x: x.get("page", {}).get("stats", {}).get("Utilization", "0%") != "0%"
                     and x.get("page", {}).get("stats", {}).get("Speed"))
        st = d.get("page", {}).get("stats", {})
        c = side(d)
        check("M-198 GUI E-core unpacking load: Speed = 2.90 GHz (not 0.50 GHz P idle), P/E row = 0.50 / 2.90 GHz",
              st.get("Speed") == "2.90 GHz" and c.get("line1", "").endswith(" 2.90 GHz")
              and st.get("P / E clocks:") == "0.50 / 2.90 GHz", (st, c))
    finally:
        s.close()

    # M-198 P1 GUI: sparse offline CPUs (1,3,5,7 offline) with high E-cores 12-15 busy @ 3100 MHz
    s = session(os.path.join(base, "hybrid-sparse"))
    try:
        lines = ["cpu  7400 0 100 22000 0 0 0 0 0 0\n"]
        for i in [0, 2, 4, 6] + list(range(8, 16)):
            lines.append(f"cpu{i} {'1810 0 10 1200' if i >= 12 else '10 0 10 3000'} 0 0 0 0 0 0\n")
        put(os.path.join(base, "hybrid-sparse", "proc", "stat"), "".join(lines) + "intr 0\nctxt 0\nbtime 0\nprocesses 1\n")
        d = cpu_page(s, lambda x: x.get("page", {}).get("stats", {}).get("Utilization", "0%") != "0%"
                     and x.get("page", {}).get("stats", {}).get("Speed"))
        st = d.get("page", {}).get("stats", {})
        c = side(d)
        check("M-198 P1 GUI sparse offline CPUs: high E-cores 12-15 active -> Speed = 3.10 GHz",
              st.get("Speed") == "3.10 GHz" and c.get("line1", "").endswith(" 3.10 GHz"), (st, c))
    finally:
        s.close()


def test_hybrid_lines(base):
    s = session(intel_laptop(base, "gui-intel-laptop"))
    try:
        d = cpu_page(s, lambda d: d["page"].get("coreLabels"))
        c = side(d)
        check("hybrid laptop: side list single clean line = load, primary P clock, package temperature",
              re.fullmatch(r"\d+% 3\.10 GHz \(91 °C\)", c.get("line1", "")) and c.get("fits1") and not c.get("line2"), c)
        st = d.get("page", {}).get("stats", {})
        check("hybrid laptop: P / E clocks & Cores split in spec table",
              st.get("P / E clocks:") == "3.10 / 0.90 GHz" and st.get("Cores:") == "16 (8P + 8E)", st)
        check("hybrid laptop: Throttling: No while the counters stand still", st.get("Throttling:") == "No", st)
        bump_package(s.env["NFUA_SYSROOT"], 16, 51600)
        d2 = cpu_page(s, lambda d: d["page"].get("stats", {}).get("Throttling:") == "Yes, temperature", 8)
        check("hybrid laptop: a rising counter = Throttling: Yes, temperature",
              d2.get("page", {}).get("stats", {}).get("Throttling:") == "Yes, temperature", d2.get("page", {}).get("stats"))
        d2 = cpu_page(s, lambda d: d["page"].get("stats", {}).get("Throttling:") == "No", 12)
        check("hybrid laptop: back to No 5 s after the counter stopped", d2.get("page", {}).get("stats", {}).get("Throttling:") == "No",
              d2.get("page", {}).get("stats"))
        check("hybrid laptop: per-core graphs labelled P0-P7, E0-E7",
              d.get("page", {}).get("coreLabels") == [f"P{i}" for i in range(8)] + [f"E{i}" for i in range(8)]
              and d.get("page", {}).get("cores") == 16, d.get("page"))
    finally:
        s.close()
    s = session(amd_laptop(base, "gui-amd-laptop"))
    try:
        d = cpu_page(s, lambda d: "°C" in side(d).get("line1", ""))
        c = side(d)
        st = d.get("page", {}).get("stats", {})
        check("AMD laptop: no Throttling line (the CPU does not report it)", "Throttling:" not in st, st)
        check("AMD laptop: one clock, the temperature, no second line, no P / E labels",
              re.fullmatch(r"\d+% 2\.60 GHz \(56 °C\)", c.get("line1", "")) and not c.get("line2")
              and st.get("Speed") == "2.60 GHz" and d.get("page", {}).get("coreLabels") == [], (c, st, d.get("page", {}).get("coreLabels")))
    finally:
        s.close()


def test_this_pc():
    """This PC (no stand-in): the CPU looks as before, plus the temperature on the side list."""
    s = Session()
    try:
        s.start()
        s.tab("performance")
        d = cpu_page(s, lambda d: d["page"].get("stats", {}).get("Speed"))
        c, st = side(d), d.get("page", {}).get("stats", {})
        has_sensor = any(open(os.path.join("/sys/class/hwmon", h, "name")).read().strip() in ("k10temp", "coretemp")
                         for h in os.listdir("/sys/class/hwmon") if os.path.exists(os.path.join("/sys/class/hwmon", h, "name")))
        real_hybrid = os.path.exists("/sys/devices/cpu_atom/cpus")
        want = r"\d+% \d+\.\d\d GHz" + (r" \(\d+ °C\)" if has_sensor else "")
        check("this PC: side line = load, one clock" + (", the temperature" if has_sensor else "") + "; no second line",
              real_hybrid or (re.fullmatch(want, c.get("line1", "")) and c.get("fits1") and not c.get("line2")), c)
        has_thr = os.path.exists("/sys/devices/system/cpu/cpu0/thermal_throttle")
        check("this PC: a Throttling line only if the CPU reports it (this PC: no)", has_thr or "Throttling:" not in st, st)
        check("this PC: Speed one value, no P / E labels", real_hybrid or (re.fullmatch(r"\d+\.\d\d GHz", st.get("Speed", ""))
              and d.get("page", {}).get("coreLabels") == []), (st, d.get("page", {}).get("coreLabels")))
    finally:
        s.close()


def test_plain_window(base):
    s = session(cpu_tree(base, "gui-plain", [4000.0] * 16, model="Stand-in desktop CPU"))
    try:
        d = cpu_page(s, lambda d: d["page"].get("stats", {}).get("Speed"))
        st = d.get("page", {}).get("stats", {})
        c = side(d)
        check("window ordinary CPU: one Speed value, side line as before",
              st.get("Speed") == "4.00 GHz" and c.get("line1", "").endswith("% 4.00 GHz") and not c.get("line2"), (st, c))
    finally:
        s.close()


def test_laptop_layout(base):
    """On 1280x800 and 1920x1200@150% laptop windows (even with hybrid CPU + Throttling + DejaVu Sans):
    the % Utilization graph stays >= 160 logical px tall and the hardware spec column sits side-by-side
    to the right of Utilization / Processes / Up time."""
    hybrid = intel_laptop(base, "laptop-layout")
    cases = [
        ("1280x800@100% default", "1280x800", "1", None, None, None),
        ("1280x800@100% 1280x800", "1280x800", "1", (1280, 800), None, None),
        ("1920x1200@150% hybrid default", "1920x1200", "1.5", None, hybrid, "DejaVu Sans"),
        ("1920x1200@150% hybrid 1280x800", "1920x1200", "1.5", (1280, 800), hybrid, "DejaVu Sans"),
    ]
    for label, screen, scale, resize, sysroot, font_cfg in cases:
        env = {"NFUA_SYSROOT": sysroot, "NFUA_GPU_ROOT": sysroot} if sysroot else {}
        s = Session(scale=scale, screen=screen, extra_env=env)
        try:
            if font_cfg:
                cfg_dir = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr")
                os.makedirs(cfg_dir, exist_ok=True)
                with open(os.path.join(cfg_dir, "config.ini"), "w") as f:
                    f.write(f"[font]\nfamily={font_cfg}\nsize=9\n")
            s.start()
            s.tab("performance")
            if resize:
                s.tm("resize", *resize)
            # Wait for the first snapshot AND Qt's async LayoutRequest pass to settle after resize / value fill.
            d = cpu_page(s, lambda d: d["page"].get("stats", {}).get("Speed") and d["page"].get("geom") and not d["page"].get("cut"))
            p = d.get("page", {})
            g = p.get("geom", {})
            sc = g.get("scale", 1.0)
            ov = g.get("overall") or [0, 0, 0, 0]
            left_r = g.get("statsLeft") or [0, 0, 0, 0]
            right_r = g.get("statsRight") or [0, 0, 0, 0]
            check(f"{label}: CPU graph height >= 160 logical px", ov[3] / sc >= 160, (ov, sc))
            check(f"{label}: hardware spec column sits beside Utilization/Processes/Up time",
                  g.get("sideBySide") is True and right_r[0] >= left_r[0] + left_r[2] and right_r[1] == left_r[1],
                  (g.get("sideBySide"), left_r, right_r))
            check(f"{label}: page fits without vertical scroll or cut values (L2 cache visible)",
                  p.get("vscroll") is False and p.get("overflow", 1) <= 0 and not p.get("cut")
                  and bool(p.get("stats", {}).get("L2 cache:")),
                  (p.get("vscroll"), p.get("overflow"), p.get("cut"), p.get("stats", {}).get("L2 cache:")))
            s.tm("tabcmd", "percore", 1)
            d2 = cpu_page(s, lambda d: d["page"].get("perCore") is True and d["page"].get("geom", {}).get("gridBox"))
            gb = d2.get("page", {}).get("geom", {}).get("gridBox") or [0, 0, 0, 0]
            check(f"{label}: per-core grid height >= 160 logical px", gb[3] / sc >= 160, (gb, sc))
        finally:
            s.close()


def test_btrfs_disk_layout(base):
    """M-120 Disk page: compact 1-line btrfs multi-subvolume Mounted at + tooltip + generous graph heights
    and unclipped Type: SSD (NVMe) at 1920x1200@150%."""
    root_dev = next((ln.split()[0] for ln in open("/proc/self/mounts") if ln.split()[1] == "/" and ln.split()[0].startswith("/dev/")), "")
    if not root_dev:
        return
    part = os.path.basename(os.path.realpath(root_dev))
    disk = next((d for d in os.listdir("/sys/block") if part.startswith(d)), "")
    if not disk:
        return
    droot = os.path.join(base, "btrfs-disk")
    os.makedirs(os.path.join(droot, "proc", "self"), exist_ok=True)
    with open(os.path.join(droot, "proc", "self", "mounts"), "w") as f:
        for sub in ("/", "/home", "/var/log", "/var/cache", "/.snapshots"):
            f.write(f"/dev/{part} {sub} btrfs rw,relatime 0 0\n")
    os.makedirs(os.path.join(droot, "dev"), exist_ok=True)
    open(os.path.join(droot, "dev", part), "w").close()
    blk_dir = os.path.join(droot, "sys", "devices", "virtual", "block", disk, part)
    os.makedirs(blk_dir, exist_ok=True)
    open(os.path.join(blk_dir, "partition"), "w").close()
    os.makedirs(os.path.join(droot, "sys", "class", "block"), exist_ok=True)
    os.symlink(os.path.relpath(blk_dir, os.path.join(droot, "sys", "class", "block")), os.path.join(droot, "sys", "class", "block", part))

    s = Session(scale="1.5", screen="1920x1200", extra_env={"NFUA_DISK_ROOT": droot})
    try:
        s.start()
        s.tab("performance")
        s.tm("resize", 1280, 800)
        disk_id = "disk:" + disk
        wait_for(lambda: next((i for i in s.dump().get("data", {}).get("devices", []) if i.get("id") == disk_id), None), 10)
        s.tm("tabcmd", "select", disk_id)
        d = wait_for(lambda: (lambda x: x if x.get("current") == disk_id
                              and x.get("page", {}).get("geom", {}).get("active")
                              and not x.get("page", {}).get("cut") else None)(s.dump().get("data", {})), 8) or s.dump().get("data", {})
        p = d.get("page", {})
        st = p.get("stats", {})
        g = p.get("geom", {})
        sc = g.get("scale", 1.5)
        act = g.get("active") or [0, 0, 0, 0]
        rate = g.get("rate") or [0, 0, 0, 0]
        check("btrfs Disk: Mounted at compacted onto 1 clean line with full tooltip",
              st.get("Mounted at:") == "C: (/, /home, +3 more)" and "/.snapshots" in p.get("mountsTooltip", ""), (st, p.get("mountsTooltip")))
        check("btrfs Disk 1920x1200@150%: stats side-by-side, no scroll, no clipped Type:",
              g.get("sideBySide") is True and p.get("vscroll") is False and p.get("overflow", 1) <= 0
              and not p.get("cut") and bool(st.get("Type:")),
              (g.get("sideBySide"), p.get("vscroll"), p.get("cut"), st.get("Type:")))
        check("btrfs Disk 1920x1200@150%: Active & transfer graphs have generous height",
              act[3] / sc >= 90 and rate[3] / sc >= 60, (act, rate, sc))
    finally:
        s.close()


def main():
    base = tempfile.mkdtemp(prefix="nfua-tm-cpu.")
    try:
        test_reader(base)
        test_hybrid_window(base)
        test_hybrid_lines(base)
        test_plain_window(base)
        test_laptop_layout(base)
        test_btrfs_disk_layout(base)
        test_this_pc()
    finally:
        if base.startswith(tempfile.gettempdir() + "/nfua-tm-cpu."):
            subprocess.run(["rm", "-rf", "--", base])
    return summary("cpu")


if __name__ == "__main__":
    sys.exit(main())
