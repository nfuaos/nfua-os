#!/usr/bin/env python3
"""Unit & CLI tests for nfua-bench (NFUA-IDX v3.0): core metrics, Log-Bell Elo scoring,
7 tiers, flex tags, world percentile, VM/GPU detection, upload gating/mock HTTP, Flex Card PNG,
privacy redaction, --compare, and packaging check."""
import hashlib
import http.server
import json
import math
import os
import pwd
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_bench import wire  # noqa: E402,F401
from nfua_bench import benchmarks, card, history, privacy, safety, scoring, sysinfo, upload  # noqa: E402
from nfua_common import automation, instance, packaging, paths, testing  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("cli and bench")
RUN_PY = os.path.join(ROOT, "run.py")


def run_cli(args, env=None, timeout=60):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run([sys.executable, RUN_PY] + list(args), capture_output=True, text=True,
                          env=e, timeout=timeout, stdin=subprocess.DEVNULL)


with tempfile.TemporaryDirectory(prefix="nfua-bench-test-") as tmp:
    cfg_home = os.path.join(tmp, "config")
    data_home = os.path.join(tmp, "data")
    cache_home = os.path.join(tmp, "cache")
    state_home = os.path.join(tmp, "state")
    mount_dir = os.path.join(tmp, "mount")
    os.makedirs(mount_dir, exist_ok=True)
    os.makedirs(cache_home, exist_ok=True)
    test_env = {
        "HOME": tmp,
        "XDG_CONFIG_HOME": cfg_home,
        "XDG_DATA_HOME": data_home,
        "XDG_CACHE_HOME": cache_home,
        "XDG_STATE_HOME": state_home,
        "QT_QPA_PLATFORM": "offscreen",
    }

    # 1. --version & --status
    rv = run_cli(["--version"], env=test_env)
    t.eq(rv.returncode, 0, "--version exits 0")
    t.ok("NFUA-IDX v3.0" in rv.stdout and "0.3.0" in rv.stdout, "--version prints 0.3.0 + NFUA-IDX v3.0", rv.stdout)

    rs = run_cli(["--status"], env=test_env)
    t.eq(rs.returncode, 0, "--status exits 0")
    st = json.loads(rs.stdout)
    t.eq(st.get("index_version"), "NFUA-IDX v3.0", "--status includes NFUA-IDX v3.0")
    t.eq(st.get("season"), "Season 2026", "--status includes Season 2026")
    t.eq(st.get("running"), False, "--status shows not running")

    # 2. --keys --json & agent gate on --set & error handling
    rk = run_cli(["--keys", "--json"], env=test_env)
    t.eq(rk.returncode, 0, "--keys --json exits 0", rk.stderr)
    kd = json.loads(rk.stdout)
    t.ok("theme" in kd and "quick_default" in kd and "display_handle" in kd,
         "--keys --json lists theme, quick_default, display_handle", kd)

    r_bad = run_cli(["--run", "--json", "--bogus-flag"], env=test_env)
    t.eq(r_bad.returncode, 2, "unknown flag exits 2")
    bad_json = json.loads(r_bad.stdout)
    t.eq(bad_json.get("ok"), False, "unknown flag with --json emits JSON error envelope")

    r_miss = run_cli(["--export-card", "--quick"], env=test_env)
    t.eq(r_miss.returncode, 2, "opt() rejects flag passed as value")

    for prefix in automation.prefixes():
        marker = prefix + "TEST"
        gated_env = dict(test_env, **{marker: "1"})
        r_m = run_cli(["--set", "theme=dark"], env=gated_env)
        t.eq(r_m.returncode, 1, "--set refused under %s=1" % marker)
        t.eq(safety.can_save_history(os.path.join(os.path.expanduser("~"), ".local/share/nfua/bench/history.json"),
                                     env={marker: "1"}), False,
             "safety.can_save_history refuses real home under %s" % marker)
    t.eq(safety.can_save_history(os.path.join(tmp, "history.json"),
                                 env={automation.prefixes()[0] + "TEST": "1"}), True,
         "safety.can_save_history allows sandboxed path")
    t.ok(safety.gate_pid(0) is not None and safety.gate_pid(99999999) is not None,
         "safety.gate_pid fails closed on unreadable pid")

    # 3. --run --json --quick (first run) & native bench_core v3 fields
    r1 = run_cli(["--run", "--json", "--quick", "--mount", mount_dir], env=test_env)
    t.eq(r1.returncode, 0, "--run --json --quick exits 0", r1.stderr)
    d1 = json.loads(r1.stdout)
    t.eq(d1.get("index_version"), "NFUA-IDX v3.0", "run JSON has NFUA-IDX v3.0")
    t.eq(d1.get("season"), "Season 2026", "run JSON has Season 2026")
    t.ok(int(d1.get("total_elo", 0)) > 0 and d1.get("total_elo") == d1.get("total_points"),
         "total_elo > 0 and total_points == total_elo", d1.get("total_elo"))
    t.ok(1 <= int(d1.get("world_percentile", 0)) <= 99,
         "world_percentile in 1..99", d1.get("world_percentile"))
    t.ok(d1.get("tier") in [td["name"] for td in scoring.TIER_DEFS],
         "valid 7-tier rank", d1.get("tier"))
    t.ok(len(str(d1.get("build_hash") or "")) == 64, "build_hash is 64-hex SHA-256", d1.get("build_hash"))
    t.eq(d1.get("background_cpu_pct"), None, "quick run skips /proc/stat sampling")

    for k in scoring.CATEGORY_ORDER:
        row = (d1.get("categories") or {}).get(k)
        t.ok(isinstance(row, dict), "category present: %s" % k)
        t.ok("elo" in row and "points" in row and "tier" in row,
             "category %s includes elo, points, tier" % k, row)
    t.ok(bool((d1.get("weakest") or {}).get("tip")), "weakest-link tip present")

    mem_raw = ((d1.get("categories") or {}).get("memory") or {}).get("raw") or {}
    t.eq(mem_raw.get("lat_mb"), 32, "quick run memory lat_mb is 32 MB (> 8 MB L3)", mem_raw)
    t.ok(int(mem_raw.get("bw_threads") or 0) >= 1, "memory reports bw_threads", mem_raw)

    st_raw = ((d1.get("categories") or {}).get("storage") or {}).get("raw") or {}
    t.ok("qd1_rand_read_iops" in st_raw and "qd1_rand_write_iops" in st_raw,
         "storage reports QD1 4K IOPS", st_raw)
    t.ok("qd32_rand_read_iops" in st_raw and "qd32_rand_write_iops" in st_raw,
         "storage reports QD32 4K IOPS", st_raw)
    t.ok("rand_read_iops" in st_raw and "rand_write_iops" in st_raw,
         "storage preserves legacy rand_*_iops keys", st_raw)
    t.ok(bool(st_raw.get("checksum")), "storage emits checksum", st_raw)

    st_summary = ((d1.get("categories") or {}).get("storage") or {}).get("summary") or ""
    t.ok("QD1" in st_summary and "QD32" in st_summary,
         "storage summary formats both QD1 and QD32", st_summary)

    # 3b. NFUA-IDX v3.0 Scoring engine, GPU label, 7 tiers, Log-Bell Elo, O_DIRECT & desktop_media rules
    t.eq(scoring.CATEGORY_LABELS["graphics_3d"], "GPU", "graphics_3d label is GPU")
    t.eq([td["name"] for td in scoring.TIER_DEFS],
         ["Potato PC", "Wooden PC", "Toaster", "Office PC", "Gaming PC", "Esports PC", "Supercomputer"],
         "Exact 7 tier names from tiers.json")
    t.eq(scoring.tier_for(999), "Potato PC", "999 -> Potato PC")
    t.eq(scoring.tier_for(1000), "Wooden PC", "1000 -> Wooden PC")
    t.eq(scoring.tier_for(1500), "Toaster", "1500 -> Toaster")
    t.eq(scoring.tier_for(1900), "Office PC", "1900 -> Office PC")
    t.eq(scoring.tier_for(2300), "Gaming PC", "2300 -> Gaming PC")
    t.eq(scoring.tier_for(2650), "Esports PC", "2650 -> Esports PC")
    t.eq(scoring.tier_for(3000), "Supercomputer", "3000 -> Supercomputer")

    # Compare helper linear % math: +65 ELO -> +11.9%
    t.eq(scoring.format_elo_delta(65), "+65 ELO (+11.9%)", "Elo delta linear % formula matches +65 ELO (+11.9%)")

    # Desktop & Media strictly scored on fps_1080p_eq (zero free bonus for vaapi/renderD*)
    dm_hw = scoring.score_desktop_media({"fps_1080p_eq": 876.0, "vaapi_available": True, "hw_decode": "NVDEC / VA-API Bridge"})
    dm_sw = scoring.score_desktop_media({"fps_1080p_eq": 876.0, "vaapi_available": False, "hw_decode": "Software Decode Only"})
    t.eq(dm_hw["elo"], dm_sw["elo"], "desktop_media scores strictly on fps_1080p_eq (zero free VA-API/renderD bonus)")

    # Software GL capped <= 850 ELO (matches server _worker.js)
    sw_gpu = scoring.score_graphics_3d({"gl_available": True, "software_renderer": True, "fps": 90.0, "mpix_s": 500.0, "renderer": "llvmpipe"})
    t.ok(sw_gpu["elo"] <= 850, "Software GL capped <= 850 ELO", sw_gpu["elo"])

    # OC 2026 Flagship parity (CPU 1T/MT, GPU, Storage, Media all 3,000; Memory >= 2000)
    flagship = scoring.evaluate({
        "cpu_single": {"mops": 12000.0},
        "cpu_multi": {"threads": 32, "mops": 205000.0, "throttle_pct": 0.0},
        "memory": {"bandwidth_gb_s": 140.0, "latency_ns": 42.0},
        "graphics_3d": {"gl_available": True, "software_renderer": False, "fps": 800.0, "mpix_s": scoring.ANCHOR_3D_MPIX_S},
        "storage": {"seq_read_mb_s": 14500.0, "seq_write_mb_s": 13000.0,
                    "qd1_rand_read_iops": 100000.0, "qd1_rand_write_iops": 85000.0,
                    "qd32_rand_read_iops": 450000.0, "qd32_rand_write_iops": 350000.0, "direct_io": True},
        "desktop_media": {"fps_1080p_eq": 1600.0, "vaapi_available": True, "hw_decode": "NVDEC / VA-API Bridge"},
    }, specs={"ram_gb": 64})
    t.eq(flagship["categories"]["cpu_single"]["elo"], 3000, "2026 OC Flagship CPU 1T = 3,000 ELO")
    t.eq(flagship["categories"]["cpu_multi"]["elo"], 3000, "2026 OC Flagship CPU MT = 3,000 ELO")
    t.eq(flagship["categories"]["graphics_3d"]["elo"], 3000, "2026 OC Flagship GPU = 3,000 ELO")
    t.eq(flagship["categories"]["desktop_media"]["elo"], 3000, "2026 OC Flagship Media = 3,000 ELO")
    t.ok(flagship["categories"]["storage"]["elo"] >= 2850, "2026 OC Flagship Storage >= 2850 ELO", flagship["categories"]["storage"]["elo"])

    # Memory ELO 1:1 parity with _worker.js computeV3FromRaw()
    def _expected_mem_elo(bw, lat, ram_gb):
        ram_cap = max(4.0, min(128.0, float(ram_gb if (ram_gb is not None and ram_gb > 0) else 32.0)))
        comp = bw * ((70.0 / max(30.0, lat)) ** 0.4) * ((ram_cap / 32.0) ** 0.14)
        sigma = max(0.05, (math.log(95.0) - math.log(28.0)) / 2.3377)
        z = (math.log(comp) - math.log(28.0)) / sigma
        return max(100, min(3999, round(2100 + 385 * z)))

    t.eq(scoring._CHANNEL_PARAMS["memory"], (28.0, 95.0), "memory channel params match _worker.js (28.0, 95.0)")
    mem_sample = {"bandwidth_gb_s": 62.5, "latency_ns": 58.0}
    for test_ram in (16, 32, 64, 128, None, 0, -8, 2, 256):
        sm = scoring.score_memory(mem_sample, ram_gb=test_ram)
        exp = _expected_mem_elo(62.5, 58.0, test_ram)
        t.eq(sm["elo"], exp, "score_memory matches _worker.js for ram_gb=%r" % (test_ram,))
        ev = scoring.evaluate({"memory": mem_sample}, specs={"ram_gb": test_ram} if test_ram is not None else None)
        t.eq(ev["categories"]["memory"]["elo"], exp, "evaluate(specs) threads ram_gb=%r 1:1" % (test_ram,))
    t.ok(scoring.score_memory(mem_sample, ram_gb=128)["elo"]
         > scoring.score_memory(mem_sample, ram_gb=64)["elo"]
         > scoring.score_memory(mem_sample, ram_gb=32)["elo"]
         > scoring.score_memory(mem_sample, ram_gb=16)["elo"],
         "Memory ELO scales monotonically across 16/32/64/128 GB")
    t.eq(scoring.score_memory({"bandwidth_gb_s": 28.0, "latency_ns": 70.0}, ram_gb=32)["elo"], 2100,
         "28 GB/s @ 70 ns @ 32 GB anchors at median 2,100 ELO")
    t.eq(scoring.score_memory({"bandwidth_gb_s": 62.5, "latency_ns": 20.0}, ram_gb=32)["elo"],
         scoring.score_memory({"bandwidth_gb_s": 62.5, "latency_ns": 30.0}, ram_gb=32)["elo"],
         "Memory latency floor clamps at 30.0 ns matching _worker.js")
    t.eq(scoring.score_memory({"bandwidth_gb_s": 62.5, "latency_ns": 58.0, "ram_gb": 64})["elo"],
         _expected_mem_elo(62.5, 58.0, 64),
         "score_memory falls back to raw.ram_gb when ram_gb arg is omitted")
    t.eq(scoring.evaluate({"memory": mem_sample}, specs={"ram": "64 GB DDR5"})["categories"]["memory"]["elo"],
         _expected_mem_elo(62.5, 58.0, 64),
         "evaluate extracts ram_gb from specs['ram'] when specs['ram_gb'] absent")

    # Next-gen uncapped > 3,000 ELO (clamped <= 3,999)
    nextgen = scoring.evaluate({
        "cpu_single": {"mops": 18000.0},
        "cpu_multi": {"threads": 32, "mops": 320000.0, "throttle_pct": 0.0},
        "memory": {"bandwidth_gb_s": 220.0, "latency_ns": 36.0},
        "graphics_3d": {"gl_available": True, "software_renderer": False, "fps": 1200.0, "mpix_s": scoring.ANCHOR_3D_MPIX_S * 1.5},
        "storage": {"seq_read_mb_s": 20000.0, "seq_write_mb_s": 18000.0,
                    "qd1_rand_read_iops": 140000.0, "qd1_rand_write_iops": 120000.0,
                    "qd32_rand_read_iops": 650000.0, "qd32_rand_write_iops": 500000.0, "direct_io": True},
        "desktop_media": {"fps_1080p_eq": 2400.0},
    }, specs={"ram_gb": 128})
    t.ok(3000 < nextgen["total_elo"] <= 3999, "Next-gen hardware climbs past 3,000 ELO", nextgen["total_elo"])

    # Storage weighting & O_DIRECT buffered clamp
    optane_s = scoring.score_storage({
        "seq_read_mb_s": 2500.0, "seq_write_mb_s": 2200.0,
        "qd1_rand_read_iops": 90000.0, "qd1_rand_write_iops": 80000.0,
        "qd32_rand_read_iops": 250000.0, "qd32_rand_write_iops": 220000.0, "direct_io": True,
    })
    nand_s = scoring.score_storage({
        "seq_read_mb_s": 7000.0, "seq_write_mb_s": 6000.0,
        "qd1_rand_read_iops": 18000.0, "qd1_rand_write_iops": 45000.0,
        "qd32_rand_read_iops": 300000.0, "qd32_rand_write_iops": 250000.0, "direct_io": True,
    })
    t.ok(optane_s["elo"] > nand_s["elo"], "High QD1 IOPS beats high-seq NAND", (optane_s["elo"], nand_s["elo"]))
    buf_spoof = scoring.score_storage({
        "seq_read_mb_s": 18000.0, "seq_write_mb_s": 18000.0,
        "qd1_rand_read_iops": 2000000.0, "qd1_rand_write_iops": 2000000.0,
        "qd32_rand_read_iops": 5000000.0, "qd32_rand_write_iops": 5000000.0, "direct_io": False,
    })
    t.ok(buf_spoof["elo"] < 2100, "Buffered O_DIRECT clamp keeps spoofed storage below median 2100 ELO", buf_spoof["elo"])

    # 3c. World Percentile monotonicity (1..99 across ~650..3180)
    t.eq(scoring.world_percentile(3200), 1, "3200 ELO -> Top 1%")
    t.eq(scoring.world_percentile(600), 99, "600 ELO -> Top 99%")
    t.ok(scoring.world_percentile(2800) < scoring.world_percentile(2200) < scoring.world_percentile(1500),
         "world_percentile decreases monotonically with higher Elo")

    # 3d. Auto Hardware Flex / Roast Quips (all 9 badges)
    def _tag_labels(cats_ov, specs_ov):
        return {x["label"] for x in scoring.compute_flex_tags(cats_ov, specs=specs_ov)}

    base_cats = {k: {"elo": 2500, "raw": {}} for k in scoring.CATEGORY_ORDER}
    base_cats["cpu_multi"]["raw"] = {"threads": 16}
    base_cats["storage"]["direct_io"] = True

    t1 = _tag_labels({**base_cats, "graphics_3d": {"elo": 3050}, "storage": {"elo": 2700, "direct_io": True}}, {"ram_gb": 64})
    t.ok({"RAM Millionaire", "Sold a Kidney", "Zero Load Screens", "Core Hoarder"}.issubset(t1),
         "High-end rig earns RAM Millionaire, Sold a Kidney, Zero Load Screens, Core Hoarder", t1)

    t2 = _tag_labels({**base_cats, "graphics_3d": {"elo": 2750}}, {"ram_gb": 32})
    t.ok({"Tab Hoarder", "Dedicated Breaker"}.issubset(t2),
         "32GB + Esports GPU earns Tab Hoarder + Dedicated Breaker", t2)

    t3 = _tag_labels({**base_cats, "graphics_3d": {"elo": 2400}}, {"ram_gb": 32})
    t.ok("Room Heater" in t3, "Gaming GPU earns Room Heater", t3)

    t4 = _tag_labels({
        "cpu_single": {"elo": 2650, "raw": {}},
        "cpu_multi": {"elo": 2650, "raw": {"threads": 4}},
        "memory": {"elo": 2100, "raw": {}},
        "graphics_3d": {"elo": 900, "raw": {}},
        "storage": {"elo": 1200, "direct_io": True, "raw": {}},
        "desktop_media": {"elo": 2200, "raw": {}},
    }, {"ram_gb": 8})
    t.ok({"Swap Survivor", "CPU Carrying the Team", "Coffee Break Drive", "Bottleneck Alert"}.issubset(t4),
         "Imbalanced low-RAM/HDD rig earns Swap Survivor, CPU Carrying the Team, Coffee Break Drive, Bottleneck Alert", t4)

    # 3e. VM detection, Form Factor, Hybrid GPU attribution, RAM GB
    fake_sys = os.path.join(tmp, "fakesys")
    os.makedirs(os.path.join(fake_sys, "sys/class/dmi/id"), exist_ok=True)
    with open(os.path.join(fake_sys, "sys/class/dmi/id/sys_vendor"), "w") as f:
        f.write("QEMU\n")
    with open(os.path.join(fake_sys, "sys/class/dmi/id/product_name"), "w") as f:
        f.write("Standard PC (Q35 + ICH9, 2009)\n")
    old_sysroot = os.environ.get("NFUA_SYSROOT")
    os.environ["NFUA_SYSROOT"] = fake_sys
    try:
        v_vm = sysinfo.detect_virtualization()
        t.eq(v_vm["is_vm"], True, "DMI QEMU detected as VM", v_vm)
        t.eq(v_vm["virt"], "qemu", "DMI QEMU virt name is qemu", v_vm)
        t.eq(sysinfo.detect_form_factor(v_vm), "VM", "VM form factor detected")
    finally:
        if old_sysroot is None:
            os.environ.pop("NFUA_SYSROOT", None)
        else:
            os.environ["NFUA_SYSROOT"] = old_sysroot

    # Hybrid laptop GPU attribution uses active gl_renderer directly
    t.eq(sysinfo._gpu_model("NVIDIA GeForce RTX 4060 Laptop GPU/PCIe/SSE2"),
         "NVIDIA GeForce RTX 4060 Laptop GPU",
         "_gpu_model strips /PCIe/SSE2 and attributes active GL GPU")
    t.eq(sysinfo._gpu_model("Mesa Intel(R) Iris(R) Xe Graphics (ADL GT2)"),
         "Mesa Intel(R) Iris(R) Xe Graphics (ADL GT2)",
         "_gpu_model attributes Intel iGPU when it rendered the 3D stage")
    t.ok(isinstance(d1["specs"].get("ram_gb"), (int, float)) and d1["specs"]["ram_gb"] > 0,
         "specs includes numeric ram_gb", d1["specs"])

    # 3f. CPU load warning helper (> 15.0%)
    t.eq(benchmarks.load_warning_for(12.0), None, "12% CPU load produces no warning")
    t.ok("18.5%" in (benchmarks.load_warning_for(18.5) or ""), "18.5% CPU load triggers load_warning")

    # 4. Simulated interruption (SIGTERM + SIGKILL) & storage error reporting
    core_bin = benchmarks.core_binary()
    sig_dir = os.path.join(tmp, "sigmount")
    os.makedirs(sig_dir, exist_ok=True)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        proc = subprocess.Popen([core_bin, "--mode", "storage", "--mount", sig_dir],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        time.sleep(0.01)
        proc.send_signal(sig)
        proc.wait(timeout=10)
        sig_leftovers = [n for n in os.listdir(sig_dir) if n.startswith(".nfua-bench-")]
        t.eq(sig_leftovers, [], "no leftover temp benchmark files after %s" % sig.name)

    ro_dir = os.path.join(tmp, "nonexistent-mount")
    ro_res = subprocess.run([core_bin, "--mode", "storage", "--mount", ro_dir],
                            capture_output=True, text=True, timeout=10)
    t.eq(ro_res.returncode, 0, "bench_core exits cleanly with JSON error on bad mount")
    ro_json = json.loads(ro_res.stdout)
    t.ok(bool((ro_json.get("storage") or {}).get("error")), "storage error field populated on open fail", ro_json)

    # 4b. H-2: O_CREAT | O_EXCL | O_NOFOLLOW temp file safety + symlink target refusal
    with open(os.path.join(ROOT, "native", "bench_core.c"), "r", encoding="utf-8") as cf:
        c_src_txt = cf.read()
    t.ok("O_CREAT | O_EXCL | O_NOFOLLOW" in c_src_txt, "bench_core.c opens temp file with O_CREAT | O_EXCL | O_NOFOLLOW")
    t.ok(c_src_txt.count("open(") == 1, "bench_core.c routes all temp opens through open_unique_tmp_file()", c_src_txt.count("open("))

    local_core_bin = os.path.join(ROOT, "build", "nfua-bench-core")
    t.ok(os.path.isfile(local_core_bin) and os.access(local_core_bin, os.X_OK),
         "compiled build/nfua-bench-core exists and is executable", local_core_bin)

    sym_dir = os.path.join(tmp, "symtest")
    os.makedirs(sym_dir, exist_ok=True)
    secret_target = os.path.join(tmp, "victim-secret.txt")
    with open(secret_target, "w", encoding="utf-8") as sf:
        sf.write("DO-NOT-OVERWRITE")
    sym_link = os.path.join(sym_dir, "planted-link")
    os.symlink(secret_target, sym_link)
    try:
        os.open(sym_link, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_RDWR, 0o600)
        sym_refused = False
    except (FileExistsError, OSError):
        sym_refused = True
    t.ok(sym_refused, "O_CREAT | O_EXCL | O_NOFOLLOW refuses pre-existing symlink target")
    sym_mount_res = subprocess.run([local_core_bin, "--mode", "storage", "--quick", "--mount", sym_link],
                                   capture_output=True, text=True, timeout=10)
    t.eq(sym_mount_res.returncode, 0, "bench_core exits cleanly when --mount is a symlink to a file")
    t.ok(bool((json.loads(sym_mount_res.stdout).get("storage") or {}).get("error")),
         "bench_core refuses symlink-to-file mount without touching target")
    with open(secret_target, "r", encoding="utf-8") as sf:
        t.eq(sf.read(), "DO-NOT-OVERWRITE", "symlink target file remains untouched")

    strace_bin = shutil.which("strace")
    if strace_bin:
        st_dir = os.path.join(tmp, "stracemount")
        os.makedirs(st_dir, exist_ok=True)
        st_out = subprocess.run(
            [strace_bin, "-f", "-e", "trace=openat", local_core_bin, "--mode", "storage", "--quick", "--mount", st_dir],
            capture_output=True, text=True, timeout=20,
        )
        t.eq(st_out.returncode, 0, "strace run of build/nfua-bench-core succeeded")
        open_lines = [ln for ln in st_out.stderr.splitlines() if ".nfua-bench-" in ln and "openat(" in ln]
        t.ok(len(open_lines) >= 1, "strace observed storage temp file openat call(s)", open_lines)
        t.ok(all("O_CREAT" in ln and "O_EXCL" in ln and "O_NOFOLLOW" in ln and "0600" in ln for ln in open_lines),
             "every temp file openat uses O_CREAT|O_EXCL|O_NOFOLLOW mode 0600", open_lines)
        opened_paths = [m.group(1) for ln in open_lines for m in [re.search(r'"([^"]+\.nfua-bench-[^"]+)"', ln)] if m]
        t.eq(len(opened_paths), len(set(opened_paths)),
             "every temp file openat uses a distinct unique path (no filename reuse)", opened_paths)

    # 5. Second run + --compare --json + P1-27/P2-17/X-4 checks
    r2 = run_cli(["--run", "--json", "--quick", "--mount", mount_dir], env=test_env)
    t.eq(r2.returncode, 0, "second --run --json --quick exits 0", r2.stderr)
    rcmp = run_cli(["--compare", "--json"], env=test_env)
    t.eq(rcmp.returncode, 0, "--compare --json exits 0", rcmp.stderr)
    dcmp = json.loads(rcmp.stdout)
    t.ok("delta_elo" in dcmp and "delta_pct" in dcmp and "delta_text" in dcmp,
         "--compare returns delta_elo, delta_pct, delta_text", dcmp)
    t.eq(len(dcmp.get("categories") or {}), 6, "--compare includes all 6 categories")

    # P1-27: per-channel Elo slopes + raw-metric % delta (2x GPU = +100.0%, not +54.7%)
    t.ok(245.0 <= scoring.CHANNEL_ELO_DOUBLING["graphics_3d"] <= 260.0,
         "GPU Elo slope per doubling ~252", scoring.CHANNEL_ELO_DOUBLING["graphics_3d"])
    t.ok(585.0 <= scoring.CHANNEL_ELO_DOUBLING["cpu_single"] <= 605.0,
         "CPU single Elo slope per doubling ~594", scoring.CHANNEL_ELO_DOUBLING["cpu_single"])
    base_raw = {
        "cpu_single": {"mops": 5000.0},
        "cpu_multi": {"threads": 8, "mops": 40000.0, "throttle_pct": 0.0},
        "memory": {"bandwidth_gb_s": 40.0, "latency_ns": 70.0},
        "graphics_3d": {"gl_available": True, "software_renderer": False, "fps": 200.0, "mpix_s": 300.0},
        "storage": {"seq_read_mb_s": 3000.0, "seq_write_mb_s": 2500.0, "qd1_rand_read_iops": 40000.0, "direct_io": True},
        "desktop_media": {"fps_1080p_eq": 800.0},
    }
    double_gpu_raw = dict(base_raw, graphics_3d={"gl_available": True, "software_renderer": False, "fps": 400.0, "mpix_s": 600.0})
    r_base = dict(scoring.evaluate(base_raw, specs={"ram_gb": 32}), id="r_base", quick=False, build_hash="aaa", compiler="gcc 15")
    r_2x = dict(scoring.evaluate(double_gpu_raw, specs={"ram_gb": 32}), id="r_2x", quick=False, build_hash="bbb", compiler="gcc 16")
    cmp_2x = history.compare_runs(r_2x, r_base)
    t.eq(cmp_2x["categories"]["graphics_3d"]["delta_pct"], 100.0,
         "P1-27: 2x faster GPU prints +100.0% from raw mpix_s (never +54.7% from flat 400 ELO)", cmp_2x["categories"]["graphics_3d"])
    t.eq(cmp_2x["build_mismatch"], True, "P2-17: build_hash mismatch flagged")
    t.eq(cmp_2x["compiler_mismatch"], True, "P2-17: compiler mismatch flagged")

    # P1-27: refuse cross-mode comparisons (Quick vs Full)
    r_quick_cmp = dict(r_2x, id="r_quick", quick=True)
    t.eq(history.compare_runs(r_quick_cmp, r_base), None, "P1-27: cross-mode Quick vs Full compare refused")

    # P1-27: sched_getaffinity limits worker threads to allowed CPUs
    taskset_bin = shutil.which("taskset")
    if taskset_bin:
        aff_res = subprocess.run(
            [taskset_bin, "-c", "0-1", local_core_bin, "--mode", "cpu-multi", "--quick"],
            capture_output=True, text=True, timeout=20,
        )
        t.eq(aff_res.returncode, 0, "taskset -c 0-1 bench_core cpu-multi exits 0")
        aff_json = json.loads(aff_res.stdout)
        t.eq((aff_json.get("cpu_multi") or {}).get("threads"), 2,
             "P1-27: cpu_multi uses sched_getaffinity (2 threads under taskset -c 0-1)", aff_json.get("cpu_multi"))
        t.eq((aff_json.get("cpu_multi") or {}).get("allowed_cpus"), 2,
             "P1-27: allowed_cpus reports 2 under taskset -c 0-1", aff_json.get("cpu_multi"))

    # Fable X-4: packaged entry ignores test env switches
    t.eq(paths.test_env("NFUA_BENCH_EXPORT_JSON_PATH",
                        environ={"NFUA_HARNESS": "1", "NFUA_BENCH_EXPORT_JSON_PATH": "/tmp/x.json"},
                        entry="/usr/bin/nfua-bench"),
         "", "Fable X-4: packaged /usr/bin/nfua-bench ignores NFUA_BENCH_EXPORT_JSON_PATH")

    # 5b. Upload gating, payload size < 15 KB, persistent salt, nonce fallback, and mock HTTP POST
    old_xdg_env = {k: os.environ.get(k) for k in ("HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME")}
    os.environ.update({k: test_env[k] for k in ("HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME")})
    try:
        ok_quick, reason_quick = upload.can_submit(d1, env={})
        t.eq(ok_quick, False, "upload blocked on Quick Run", reason_quick)
        gated_marker = automation.prefixes()[0] + "TEST"
        ok_gate, reason_gate = upload.can_submit(dict(d1, quick=False), env={gated_marker: "1"})
        t.eq(ok_gate, False, "upload blocked when automation gate is active", reason_gate)

        s1 = upload.get_or_create_salt()
        s2 = upload.get_or_create_salt()
        t.ok(len(s1) >= 32 and s1 == s2, "persistent local salt stored in state_dir('bench')")
        rh = upload.compute_rig_hash(d1["specs"], salt=s1)
        t.eq(len(rh), 64, "rig_hash is 64-hex SHA-256")

        full_mock_run = dict(d1, quick=False)
        saved_mock = history.save_run(full_mock_run)
        payload = upload.build_submit_payload(saved_mock, display_handle="Tester99", form_factor="desktop", nonce="abc123")
        raw_payload = json.dumps(payload, separators=(",", ":"))
        t.ok(len(raw_payload.encode("utf-8")) < upload.MAX_PAYLOAD_BYTES,
             "submission payload < 15 KB (%d bytes)" % len(raw_payload.encode("utf-8")))
        t.eq(payload["build_commitment"],
             hashlib.sha256((saved_mock["build_hash"] + "abc123" + upload.collect_raw_checksums(saved_mock)).encode("utf-8")).hexdigest(),
             "build_commitment matches sha256(build_hash + nonce + raw_checksums)")

        # Verify exact _worker.js payload schema keys & constraints
        req_keys = (
            "handle", "form_factor", "is_vm", "env", "os_version", "index_version", "season",
            "cpu_model", "gpu_model", "ram_gb", "storage_model", "display_info",
            "total_score", "cpu_single", "cpu_multi", "memory_score", "gpu_3d", "storage_score", "media_score",
            "limiting_factor", "from_export", "quick", "rig_hash", "nonce", "build_commitment",
            "checksums", "raw_metrics",
        )
        t.ok(all(k in payload for k in req_keys), "payload has all _worker.js required top-level keys", list(payload.keys()))
        t.ok("display_handle" not in payload, "payload sends 'handle', not 'display_handle'")
        t.eq(payload["handle"], "Tester99", "handle field populated cleanly")
        t.eq(payload["index_version"], "3.0", "payload index_version is '3.0'")
        t.eq(payload["season"], "2026", "payload season is '2026'")
        t.eq(payload["from_export"], True, "payload from_export is True")
        t.eq(payload["quick"], False, "payload quick is False")
        t.ok(1 <= payload["ram_gb"] <= 4096, "ram_gb is int 1..4096", payload["ram_gb"])
        t.ok(len(json.dumps(payload["env"], separators=(",", ":"))) <= 1024, "env JSON <= 1024 bytes")
        rm = payload["raw_metrics"]
        t.ok(len(json.dumps(rm, separators=(",", ":"))) < 4000, "raw_metrics JSON < 4000 chars")
        t.ok("qd32_read_iops" in rm["storage"] and "qd1_read_iops" in rm["storage"] and "rand_read_iops" in rm["storage"],
             "raw_metrics.storage uses qd32_read_iops + qd1_read_iops + rand_read_iops", rm["storage"])

        # Local mock HTTP server testing POST /api/leaderboard/nonce (GET -> 405!) and top_pct response
        received = []
        nonce_methods = []
        nonce_mode = {"code": 200}
        server_share_url = {"val": "https://nfuaos.org/leaderboard?rig=rig-test123"}

        # H-1: share_url validation rejects http://, javascript:, file://, empty/whitespace, malformed
        t.eq(upload.sanitize_share_url("https://nfuaos.org/leaderboard?rig=1"),
             "https://nfuaos.org/leaderboard?rig=1", "sanitize_share_url accepts valid https:// URL")
        t.eq(upload.sanitize_share_url("HTTPS://nfuaos.org/leaderboard?rig=1"),
             "https://nfuaos.org/leaderboard?rig=1", "sanitize_share_url normalizes HTTPS:// scheme")
        for bad_url in (
            "", "   \n ", None,
            "http://nfuaos.org/leaderboard?rig=1",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "data:text/html,<script>alert(1)</script>",
            "https://",
            "https:///path",
            "https://:443/path",
            "https://[invalid",
            "https://nfuaos.org/with space",
            "https://nfuaos.org/with\nnewline",
        ):
            t.eq(upload.sanitize_share_url(bad_url), "", "sanitize_share_url rejects %r" % (bad_url,))

        class MockHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.path == "/api/leaderboard/nonce":
                    nonce_methods.append("GET")
                    self.send_response(405)
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                if self.path == "/api/leaderboard/nonce":
                    nonce_methods.append("POST")
                    if nonce_mode["code"] == 404:
                        self.send_response(404)
                        self.end_headers()
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"ok":true,"nonce":"srv-nonce-42","expires_in":90,"season":"2026"}')
                    return
                if self.path == "/api/leaderboard":
                    ln = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(ln).decode("utf-8")
                    received.append(json.loads(body))
                    self.send_response(201)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({
                        "ok": True,
                        "id": "rig-test123",
                        "status": "verified",
                        "personal_best": True,
                        "run_count": 1,
                        "elo_total": 2621,
                        "tier_id": "gaming-pc",
                        "tier_name": "Gaming PC",
                        "top_pct": 12,
                        "better_than_pct": 88,
                        "share_url": server_share_url["val"],
                    }).encode("utf-8"))
                    return
                self.send_response(404)
                self.end_headers()

        srv = http.server.HTTPServer(("127.0.0.1", 0), MockHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            # Clear automation markers temporarily inside sandboxed HOME to exercise upload.submit()
            saved_auto = {k: os.environ.pop(k) for k in list(os.environ)
                          if any(k.startswith(p) for p in automation.prefixes())}
            try:
                up1 = upload.submit(saved_mock, display_handle="Tester99", form_factor="desktop",
                                    base_url="http://127.0.0.1:%d" % port)
                t.eq(nonce_methods[-1], "POST", "fetch_nonce() sends POST (not GET) to /api/leaderboard/nonce")
                t.eq(up1["ok"], True, "mock upload succeeded with POST nonce=200")
                t.eq(up1["top_pct"], 12, "upload returned server top_pct=12")
                t.eq(up1["world_percentile"], 12, "upload mapped top_pct -> world_percentile=12")
                t.eq(up1["top_pct_label"], "Top 12% in the world", "upload formatted top_pct_label")
                t.eq(up1["share_url"], "https://nfuaos.org/leaderboard?rig=rig-test123", "upload returned share_url")
                t.eq(received[-1]["nonce"], "srv-nonce-42", "POST payload carried fetched nonce")

                updated_hist = history.find_run(saved_mock["id"])
                t.eq(updated_hist.get("world_percentile"), 12, "history.json updated with top_pct -> world_percentile")
                t.eq(updated_hist.get("top_pct_label"), "Top 12% in the world", "history.json updated with top_pct_label")
                t.eq(updated_hist.get("share_url"), "https://nfuaos.org/leaderboard?rig=rig-test123", "history.json updated with share_url")

                # Test 404 fallback on POST /api/leaderboard/nonce + H-1 rejection of http:// share_url
                nonce_mode["code"] = 404
                server_share_url["val"] = "http://insecure.example/leaderboard?rig=bad"
                saved_mock_no_url = dict(saved_mock)
                saved_mock_no_url.pop("share_url", None)
                up2 = upload.submit(saved_mock_no_url, display_handle="Tester99", form_factor="desktop",
                                    base_url="http://127.0.0.1:%d" % port)
                t.eq(up2["ok"], True, "mock upload succeeded with POST nonce=404 graceful fallback")
                t.eq(received[-1]["nonce"], "", "nonce=404 falls back gracefully to empty nonce")
                t.eq(up2["share_url"], "", "upload.submit rejects http:// share_url")
            finally:
                os.environ.update(saved_auto)
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        for k, v in old_xdg_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 6. --export-card OUT.png (1200x675 PNG dimensions + zero personal leaks)
    out_png = os.path.join(tmp, "flex_card.png")
    rexp = run_cli(["--export-card", out_png], env=test_env)
    t.eq(rexp.returncode, 0, "--export-card exits 0", rexp.stderr)
    t.ok(os.path.isfile(out_png), "PNG card created")
    with open(out_png, "rb") as f:
        raw_png = f.read()
    t.eq(raw_png[:8], b"\x89PNG\r\n\x1a\n", "valid PNG header")
    ihdr_w, ihdr_h = struct.unpack(">II", raw_png[16:24])
    t.eq((ihdr_w, ihdr_h), (1200, 675), "Flex Card dimensions are 1200x675")
    t.ok(b"tEXt" not in raw_png and b"iTXt" not in raw_png, "no tEXt/iTXt metadata chunks in PNG")

    # 6b. --export-json OUT.json + privacy-safe leaderboard payload (zero network)
    out_json = os.path.join(tmp, "leaderboard_export.json")
    rj = run_cli(["--export-json", out_json], env=test_env)
    t.eq(rj.returncode, 0, "--export-json exits 0", rj.stderr)
    t.ok(os.path.isfile(out_json), "Exported leaderboard JSON created")
    with open(out_json, "r", encoding="utf-8") as f:
        exported_raw = f.read()
    exported = json.loads(exported_raw)
    t.eq(exported.get("index_version"), "NFUA-IDX v3.0", "Exported JSON has NFUA-IDX v3.0")
    t.eq(exported.get("season"), "Season 2026", "Exported JSON has Season 2026")
    t.ok(isinstance(exported.get("overall"), dict) and "elo" in exported["overall"] and "world_percentile" in exported["overall"],
         "Exported JSON overall includes elo, tier, world_percentile", exported.get("overall"))
    t.eq(len(exported.get("categories") or {}), 6, "Exported JSON includes all 6 categories")

    # 7. Privacy redaction guarantee
    real_user = pwd.getpwuid(os.getuid()).pw_name
    real_host = socket.gethostname().split(".")[0]
    for tok in (real_user, real_host, os.path.expanduser("~")):
        if len(tok) >= 3 and tok.lower() not in ("user", "root", "nfua", "localhost"):
            t.ok(tok not in r1.stdout, "CLI JSON does not leak real identity token %r" % tok)
            t.ok(tok not in exported_raw, "Exported leaderboard JSON does not leak real identity token %r" % tok)

    fake_user = "SecretGamer99"
    fake_host = "my-private-rig"
    fake_mount = "/mnt/private-vault/games"
    fake_ip = ".".join(("203", "0", "113", "42"))
    fake_sn = "SN:ZX99887766"
    dirty_specs = {
        "cpu": "Ryzen 9 5950X %s (AMD Pro CPU)" % fake_user,
        "gpu": "RTX 4070 Ti 0000:03:00.0 on %s (%s ::1 2001:db8:: ::ffff:203.0.113.42)" % (fake_host, fake_ip),
        "ram": "64 GB RAM",
        "ram_gb": 64,
        "storage": "NVMe SSD at %s /opt/vault/disk %s" % (fake_mount, fake_sn),
        "display": "3840x2160 @ 160 Hz",
    }
    clean_specs = privacy.sanitize_specs(dirty_specs, extra_redact=(fake_user, fake_host, "ram", "amd", "cpu"))
    joined_clean = json.dumps(clean_specs)
    for secret in (fake_user, fake_host, fake_mount, "/opt/vault/disk", fake_ip,
                   "0000:03:00.0", ".0", "::1", "2001:db8::", "::ffff:203.0.113.42", "ZX99887766"):
        t.ok(secret not in joined_clean, "sanitize_specs redacted %r" % secret, joined_clean)
    t.ok("64 GB RAM" in clean_specs["ram"], "word-boundary generic guard keeps '64 GB RAM'", clean_specs["ram"])

    # Verify DejaVu Sans vs Arial Flex Card header pill spacing + sanitized PNG rendering
    # inside an isolated HOME subprocess so no Qt process ever runs with real HOME.
    qt_script = """
import json, os, sys
sys.path.insert(0, %r)
from PyQt6.QtGui import QFont, QFontMetrics
from nfua_bench import card, graphics
_qa, _created = graphics._ensure_qt_app()
for fam in ("Arial", "DejaVu Sans"):
    tf = QFont(fam)
    tf.setPixelSize(26)
    tf.setBold(True)
    tw = QFontMetrics(tf).horizontalAdvance("NFUA PERFORMANCE INDEX")
    pr = card.header_pill_rect(tf)
    assert pr.left() >= 46 + tw + 16, (fam, pr.left(), 46 + tw)
with open(%r, "r", encoding="utf-8") as f:
    dirty_res = json.load(f)
with open(%r, "r", encoding="utf-8") as f:
    sc_res = json.load(f)
card.save_png(dirty_res, %r, extra_redact=(%r, %r))
card.save_png(sc_res, %r, extra_redact=(%r, %r))
"""
    dirty_res_path = os.path.join(tmp, "dirty_res.json")
    sc_res_path = os.path.join(tmp, "sc_res.json")
    dirty_png = os.path.join(tmp, "dirty_card.png")
    sc_png = os.path.join(tmp, "supercomputer_card.png")
    with open(dirty_res_path, "w", encoding="utf-8") as f:
        json.dump(dict(d1, specs=dirty_specs), f)
    with open(sc_res_path, "w", encoding="utf-8") as f:
        json.dump(dict(flagship, specs=dirty_specs), f)
    qt_env = dict(os.environ, **test_env, XDG_RUNTIME_DIR=tmp, QT_NO_XDG_DESKTOP_PORTAL="1")
    r_qt = subprocess.run(
        [sys.executable, "-c", qt_script % (ROOT, dirty_res_path, sc_res_path,
                                            dirty_png, fake_user, fake_host,
                                            sc_png, fake_user, fake_host)],
        capture_output=True, text=True, env=qt_env, timeout=30, stdin=subprocess.DEVNULL,
    )
    t.eq(r_qt.returncode, 0, "isolated Qt Flex Card pill & PNG render succeeded", r_qt.stderr)
    t.ok(os.path.isfile(dirty_png) and os.path.getsize(dirty_png) > 5000, "sanitized card renders cleanly")
    t.ok(os.path.isfile(sc_png) and os.path.getsize(sc_png) > 5000, "Supercomputer Flex Card renders cleanly")

    # 8. Offscreen real-entrypoint launch smoke test (run.py -> GUI init -> STATUS -> QUIT)
    smoke_sock = os.path.join(tmp, "smoke-bench.sock")
    smoke_env = dict(test_env, XDG_RUNTIME_DIR=tmp, NFUA_BENCH_SERVER=smoke_sock,
                     QT_NO_XDG_DESKTOP_PORTAL="1",
                     QT_SCREEN_SCALE_FACTORS="2", NFUA_SHELL_SCALE="2")
    smoke_proc = subprocess.Popen(
        [sys.executable, RUN_PY],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env=smoke_env, stdin=subprocess.DEVNULL,
    )
    smoke_status = None
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline and smoke_proc.poll() is None:
        rep = instance.ask(smoke_sock, "STATUS", timeout=1.0)
        if rep:
            try:
                smoke_status = json.loads(rep)
                break
            except ValueError:
                pass
        time.sleep(0.1)
    t.ok(isinstance(smoke_status, dict) and smoke_status.get("running") is True,
         "run.py GUI initializes cleanly offscreen and answers STATUS", smoke_status)
    t.eq((smoke_status or {}).get("index_version"), "NFUA-IDX v3.0", "GUI STATUS reports NFUA-IDX v3.0")
    if smoke_proc.poll() is None:
        instance.ask(smoke_sock, "QUIT", timeout=3.0)
    try:
        s_out, s_err = smoke_proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        smoke_proc.kill()
        s_out, s_err = smoke_proc.communicate(timeout=5)
    t.eq(smoke_proc.returncode, 0, "run.py GUI exits 0 cleanly on QUIT", s_err)
    t.ok("NameError" not in s_err and "AttributeError" not in s_err and "Traceback" not in s_err,
         "run.py GUI launch has zero NameError/AttributeError/Traceback", s_err)

    # 9. Packaging K2 check
    rep = packaging.check_repo(ROOT)
    t.eq(rep["problems"], [], "packaging/package.toml passes nfua_common.packaging check", rep["problems"])

testing.qt_exit(t)
