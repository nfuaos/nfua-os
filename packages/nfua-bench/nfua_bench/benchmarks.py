"""Benchmark runner orchestrating native C microbenchmarks + Qt OpenGL + Desktop/Media."""
import hashlib
import json
import os
import shutil
import subprocess
import time

from nfua_common import hw, paths

from . import INDEX_VERSION, SEASON, graphics, scoring, sysinfo

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _is_fresh(bin_path, src_path):
    if not (os.path.isfile(bin_path) and os.access(bin_path, os.X_OK)):
        return False
    if os.path.isfile(src_path) and os.path.getmtime(bin_path) < os.path.getmtime(src_path):
        return False
    return True


def _compile_core(c_src, out_bin):
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc:
        return None
    os.makedirs(os.path.dirname(out_bin), exist_ok=True)
    tmp = out_bin + ".tmp"
    r = subprocess.run([cc, "-O2", "-pthread", "-Wall", c_src, "-o", tmp, "-lm", "-lpthread"],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode == 0 and os.path.isfile(tmp):
        os.chmod(tmp, 0o755)
        os.replace(tmp, out_bin)
        return out_bin
    try:
        os.unlink(tmp)
    except OSError:
        pass
    return None


def core_binary():
    """Find or rebuild nfua-bench-core safely without mutating packaged /usr paths."""
    packaged = "/usr/lib/nfua/nfua-bench/nfua-bench-core"
    if os.path.isfile(packaged) and os.access(packaged, os.X_OK):
        return packaged

    c_src = os.path.join(HERE, "native", "bench_core.c")
    local_build = os.path.join(HERE, "build", "nfua-bench-core")
    if _is_fresh(local_build, c_src):
        return local_build

    if os.path.isfile(c_src) and os.access(HERE, os.W_OK):
        built = _compile_core(c_src, local_build)
        if built:
            return built

    cache_bin = os.path.join(paths.cache_dir("bench", create=True), "nfua-bench-core")
    if _is_fresh(cache_bin, c_src):
        return cache_bin
    if os.path.isfile(c_src):
        built = _compile_core(c_src, cache_bin)
        if built:
            return built

    if os.path.isfile(local_build) and os.access(local_build, os.X_OK):
        return local_build
    raise RuntimeError("nfua-bench-core binary unavailable and C compiler not found")


def resolve_mount_dir(mount_path=None):
    """Pick a safe writable directory for temporary storage benchmark file."""
    if mount_path:
        p = os.path.abspath(os.path.expanduser(mount_path))
        if not os.path.isdir(p) or not os.access(p, os.W_OK | os.X_OK):
            raise ValueError("Benchmark target directory is not writable: %s" % p)
        return p
    return paths.cache_dir("bench", create=True)


def terminate_proc(proc, grace=2.0):
    """Gracefully SIGTERM a subprocess before escalating to SIGKILL."""
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            proc.wait(timeout=2.0)
        except OSError:
            pass
    except OSError:
        pass


def run_native_part(mode, mount_dir, quick=False, timeout=60, proc_holder=None):
    """Run one native C benchmark stage (`cpu-single`, `cpu-multi`, `memory`, `storage`, or `all`)."""
    bin_path = core_binary()
    argv = [bin_path, "--mode", mode, "--mount", mount_dir]
    if quick:
        argv.append("--quick")
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, stdin=subprocess.DEVNULL)
    if proc_holder is not None:
        proc_holder["proc"] = proc
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        terminate_proc(proc)
        raise RuntimeError("nfua-bench-core (%s) timed out after %ds" % (mode, timeout))
    finally:
        if proc_holder is not None and proc_holder.get("proc") is proc:
            proc_holder["proc"] = None

    if proc.returncode != 0:
        raise RuntimeError("nfua-bench-core (%s) failed rc=%d: %s" % (mode, proc.returncode, (err or "").strip()))
    data = json.loads(out)
    st_err = ((data.get("storage") or {}).get("error") or "").strip()
    if mode in ("storage", "all") and st_err:
        raise RuntimeError("storage benchmark failed: %s" % st_err)
    return data


def _read_proc_stat_cpu():
    raw = hw.read("/proc/stat", "") or ""
    for line in raw.splitlines():
        if line.startswith("cpu "):
            parts = line.split()[1:]
            vals = [int(x) for x in parts[:8] if x.isdigit()]
            if len(vals) >= 4:
                total = sum(vals)
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                return total, idle
    return None


def measure_background_cpu(duration=0.13, quick=False):
    """Sample /proc/stat over ~130 ms to detect background CPU load (skipped on quick runs)."""
    if quick:
        return None
    s1 = _read_proc_stat_cpu()
    if s1 is None:
        return None
    time.sleep(max(0.05, min(0.25, float(duration))))
    s2 = _read_proc_stat_cpu()
    if s2 is None:
        return None
    dt_total = s2[0] - s1[0]
    dt_idle = s2[1] - s1[1]
    if dt_total <= 0:
        return None
    busy = max(0.0, min(100.0, (1.0 - (dt_idle / float(dt_total))) * 100.0))
    return round(busy, 1)


def load_warning_for(bg_pct):
    """Return a load warning banner string when background CPU exceeds 15.0%."""
    if bg_pct is not None and float(bg_pct) > 15.0:
        return "High background CPU load (%.1f%%) detected — close heavy apps for best accuracy." % float(bg_pct)
    return None


_COMPILER_VERSION = None


def compiler_version():
    """Return first line of `gcc --version` / `cc --version` (cached)."""
    global _COMPILER_VERSION
    if _COMPILER_VERSION is not None:
        return _COMPILER_VERSION
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc:
        _COMPILER_VERSION = ""
        return _COMPILER_VERSION
    try:
        r = subprocess.run([cc, "--version"], capture_output=True, text=True,
                           timeout=5, stdin=subprocess.DEVNULL)
        first = (r.stdout or "").splitlines()[0].strip() if r.stdout else ""
        _COMPILER_VERSION = first[:120]
    except (OSError, subprocess.SubprocessError, IndexError):
        _COMPILER_VERSION = ""
    return _COMPILER_VERSION


def build_hash():
    """Return public SHA-256 digest of core_binary() + INDEX_VERSION (zero embedded secrets)."""
    h = hashlib.sha256()
    try:
        bin_path = core_binary()
        with open(bin_path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
    except (OSError, RuntimeError):
        pass
    h.update(INDEX_VERSION.encode("utf-8"))
    return h.hexdigest()


def run_all(quick=False, mount_path=None, progress_cb=None):
    """Run all 6 NFUA-IDX v3.0 benchmarks sequentially and return full scored report."""
    mount_dir = resolve_mount_dir(mount_path)
    bg_pct = measure_background_cpu(quick=quick)
    t0 = time.monotonic()

    def notify(idx, key, label):
        if progress_cb is not None:
            progress_cb(idx, 6, key, label)

    raw = {}
    stages = (
        ("cpu_single", "cpu-single", "CPU Single-Core"),
        ("cpu_multi", "cpu-multi", "CPU Multi-Core"),
        ("memory", "memory", "Memory (RAM)"),
        ("storage", "storage", "Primary Storage"),
    )
    for idx, (key, c_mode, label) in enumerate(stages, 1):
        notify(idx, key, label)
        res = run_native_part(c_mode, mount_dir, quick=quick)
        raw[key] = res[key]

    notify(5, "graphics_3d", "GPU")
    raw["graphics_3d"] = graphics.run_graphics_3d(quick=quick)

    notify(6, "desktop_media", "Desktop & Media")
    raw["desktop_media"] = graphics.run_desktop_media(quick=quick)

    specs = sysinfo.collect(mount_path=mount_dir, gl_renderer=raw["graphics_3d"].get("renderer"))
    scored = scoring.evaluate(raw, specs=specs)
    elapsed_s = round(time.monotonic() - t0, 2)

    return {
        "index_version": INDEX_VERSION,
        "season": SEASON,
        "quick": bool(quick),
        "elapsed_s": elapsed_s,
        "background_cpu_pct": bg_pct,
        "load_warning": load_warning_for(bg_pct),
        "build_hash": build_hash(),
        "compiler": compiler_version(),
        "specs": specs,
        **scored,
    }
