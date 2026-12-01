"""M-152 real-entrypoint (`run.py` under `QT_QPA_PLATFORM=offscreen`) GUI launch smoke verification.

Launches each key Qt GUI application's real `run.py` entrypoint in an isolated throwaway HOME and
XDG_RUNTIME_DIR without DISPLAY or D-Bus leaks, verifies it starts its Qt event loop cleanly
without NameError / AttributeError / ImportError / Traceback, and shuts it down cleanly.
Supports checking repo checkouts, `build/stage/` trees, or an extracted subset of `rootfs.tar`.
"""
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

from . import gate, image, paths, runner, sources

# (package/repo name, extra CLI args for real GUI launch, shutdown mode: "quit" or "term")
KEY_QT_GUI_APPS = (
    ("nfua-bench", (), "quit"),
    ("nfua-syscheck", (), "quit"),
    ("nfua-security", (), "quit"),
    ("nfua-welcome", (), "quit"),
    ("nfua-polkit-agent", ("--demo",), "term"),
    ("nfua-install", (), "term"),
    ("nfua-settings", (), "quit"),
)

CRASH_MARKERS = (
    "Traceback (most recent call last):",
    "NameError:",
    "AttributeError:",
    "ImportError:",
    "ModuleNotFoundError:",
    "SyntaxError:",
    "TypeError:",
)


def _clean_offscreen_env(home_dir, runtime_dir, lib_dir):
    env = {
        "PATH": runner.CLEAN_PATH,
        "HOME": home_dir,
        "LANG": "C.UTF-8",
        "XDG_CONFIG_HOME": os.path.join(home_dir, ".config"),
        "XDG_DATA_HOME": os.path.join(home_dir, ".local", "share"),
        "XDG_CACHE_HOME": os.path.join(home_dir, ".cache"),
        "XDG_STATE_HOME": os.path.join(home_dir, ".local", "state"),
        "XDG_RUNTIME_DIR": runtime_dir,
        "QT_QPA_PLATFORM": "offscreen",
        "QT_NO_XDG_DESKTOP_PORTAL": "1",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/nfua-verify",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if lib_dir:
        env["NFUA_COMMON"] = lib_dir
    return env


def _ask_socket(sock_path, msg, timeout=2.0):
    dfd = None
    target = sock_path
    if len(sock_path.encode("utf-8")) >= 100:
        dfd = os.open(os.path.dirname(sock_path), os.O_RDONLY | os.O_DIRECTORY)
        target = "/proc/self/fd/%d/%s" % (dfd, os.path.basename(sock_path))
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(target)
            s.sendall((msg + "\n").encode("utf-8"))
            return s.recv(4096).decode("utf-8", "replace").strip()
    finally:
        if dfd is not None:
            os.close(dfd)


def check_app(app_name, app_dir, lib_dir, work_dir, extra_args=(), shutdown="quit", timeout=25.0):
    """Run APP_DIR/run.py under QT_QPA_PLATFORM=offscreen in an isolated temp home/runtime under
    WORK_DIR. Returns dict {app, ok, rc, elapsed, error, stdout, stderr}."""
    run_py = os.path.join(app_dir, "run.py")
    if not os.path.isfile(run_py):
        return {"app": app_name, "ok": False, "rc": -1, "elapsed": 0.0,
                "error": "missing entrypoint %s" % run_py, "stdout": "", "stderr": ""}
    hm = os.path.join(work_dir, app_name, "home")
    rt = os.path.join(work_dir, app_name, "run")
    shutil.rmtree(os.path.join(work_dir, app_name), ignore_errors=True)
    os.makedirs(hm, exist_ok=True)
    os.makedirs(rt, mode=0o700, exist_ok=True)
    os.chmod(rt, 0o700)
    env = _clean_offscreen_env(hm, rt, lib_dir)
    sock_path = os.path.join(rt, "%s-%d.sock" % (app_name, os.getuid()))

    t0 = time.monotonic()
    proc = subprocess.Popen(
        [sys.executable, "-B", run_py] + list(extra_args),
        env=env,
        cwd=app_dir,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    started = False
    reason = ""
    try:
        if extra_args == ("--demo",):
            deadline = time.monotonic() + 0.65
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
            started = proc.poll() is None
            if not started:
                reason = "exited prematurely with code %s" % proc.returncode
        else:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and proc.poll() is None:
                if os.path.exists(sock_path):
                    try:
                        rep = _ask_socket(sock_path, "PING", timeout=2.0)
                        if rep:
                            started = True
                            break
                    except OSError:
                        pass
                time.sleep(0.05)
            if not started:
                reason = ("exited prematurely with code %s" % proc.returncode
                          if proc.poll() is not None else "timed out waiting for control socket")

        if proc.poll() is None:
            if shutdown == "quit":
                try:
                    _ask_socket(sock_path, "QUIT", timeout=2.0)
                except OSError:
                    proc.terminate()
            else:
                proc.terminate()
        try:
            out, err = proc.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate(timeout=3.0)
    except Exception as e:
        proc.kill()
        out, err = proc.communicate(timeout=3.0)
        reason = reason or str(e)

    elapsed = time.monotonic() - t0
    rc = proc.returncode
    combined = (out or "") + "\n" + (err or "")
    crash_hit = next((m for m in CRASH_MARKERS if m in combined), None)
    if crash_hit and not reason:
        reason = "startup error (%s)" % crash_hit
    if shutdown == "quit" and started and not reason and rc != 0:
        reason = "non-zero exit after QUIT (%s)" % rc
    if shutdown == "term" and started and not reason and rc not in (0, -15, 143):
        reason = "unexpected exit after SIGTERM (%s)" % rc
    ok = bool(started and not crash_hit and not reason)
    return {
        "app": app_name,
        "ok": ok,
        "rc": rc,
        "elapsed": elapsed,
        "error": reason,
        "stdout": out or "",
        "stderr": err or "",
    }


def verify_apps(app_dirs, lib_dir, apps=KEY_QT_GUI_APPS, timeout=25.0):
    """Run M-152 offscreen launch smoke check on APPS ({name: dir}) using LIB_DIR.
    Returns (all_ok, [result dicts])."""
    os.makedirs(paths.folder("tmp"), exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="nfua-verify-", dir=paths.sub("tmp")) as work:
        for app_name, extra_args, shutdown in apps:
            app_dir = app_dirs.get(app_name)
            if not app_dir:
                results.append({"app": app_name, "ok": False, "rc": -1, "elapsed": 0.0,
                                "error": "app directory not found", "stdout": "", "stderr": ""})
                continue
            results.append(check_app(app_name, app_dir, lib_dir, work,
                                     extra_args=extra_args, shutdown=shutdown, timeout=timeout))
    return all(r["ok"] for r in results), results


def verify_repos(apps=KEY_QT_GUI_APPS, timeout=25.0):
    """Run M-152 offscreen launch smoke check against sibling repo checkouts."""
    lib_dir = gate.library_dir()
    app_dirs = {}
    for app_name, _args, _shut in apps:
        try:
            app_dirs[app_name] = sources.repo_dir(app_name)
        except runner.BuildError:
            pass
    return verify_apps(app_dirs, lib_dir, apps=apps, timeout=timeout)


def verify_staged(stage_root=None, apps=KEY_QT_GUI_APPS, timeout=25.0):
    """Run M-152 offscreen launch smoke check against build/stage/<pkg>/ trees."""
    stage_root = stage_root or paths.sub("stage")
    lib_dir = os.path.join(stage_root, "python3-nfua-common", "usr", "lib", "python3", "dist-packages")
    if not os.path.isdir(os.path.join(lib_dir, "nfua_common")):
        lib_dir = gate.library_dir()
    app_dirs = {}
    for app_name, _args, _shut in apps:
        cand = os.path.join(stage_root, app_name, "usr", "lib", "nfua", app_name)
        if os.path.isdir(cand):
            app_dirs[app_name] = cand
    return verify_apps(app_dirs, lib_dir, apps=apps, timeout=timeout)


def _extract_rootfs_subset(tar_path, dest, app_names):
    """Extract only nfua_common, /usr/share/nfua, and target /usr/lib/nfua/<app> trees from TAR_PATH."""
    prefixes = (
        "usr/lib/python3/dist-packages/nfua_common/",
        "usr/share/nfua/",
    ) + tuple("usr/lib/nfua/%s/" % n for n in app_names)
    with tarfile.open(tar_path) as t:
        for m in t:
            norm = m.name[2:] if m.name.startswith("./") else m.name.lstrip("/")
            if not any(norm == p.rstrip("/") or norm.startswith(p) for p in prefixes):
                continue
            if m.isdev() or m.isfifo():
                continue
            out = os.path.realpath(os.path.join(dest, norm))
            if out != dest and not out.startswith(dest + os.sep):
                continue
            if m.isdir():
                os.makedirs(out, exist_ok=True)
            elif m.issym():
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if os.path.lexists(out):
                    os.unlink(out)
                os.symlink(m.linkname, out)
            elif m.isreg():
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with t.extractfile(m) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.chmod(out, 0o755 if (m.mode & 0o111) else 0o644)


def verify_rootfs(tar_path, apps=KEY_QT_GUI_APPS, timeout=25.0):
    """Selectively extract the key Qt GUI apps + nfua_common from TAR_PATH and run M-152 checks."""
    if not os.path.isfile(tar_path):
        raise runner.BuildError("verify: missing rootfs tar %s" % tar_path)
    os.makedirs(paths.folder("tmp"), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nfua-rootfs-verify-", dir=paths.sub("tmp")) as root:
        _extract_rootfs_subset(tar_path, root, [a[0] for a in apps])
        lib_dir = os.path.join(root, "usr", "lib", "python3", "dist-packages")
        if not os.path.isdir(os.path.join(lib_dir, "nfua_common")):
            lib_dir = gate.library_dir()
        app_dirs = {}
        for app_name, _args, _shut in apps:
            cand = os.path.join(root, "usr", "lib", "nfua", app_name)
            if os.path.isdir(cand):
                app_dirs[app_name] = cand
        return verify_apps(app_dirs, lib_dir, apps=apps, timeout=timeout)


def format_report(title, results):
    lines = ["%s: %d/%d passed" % (title, sum(1 for r in results if r["ok"]), len(results))]
    for r in results:
        status = "OK" if r["ok"] else "FAIL"
        detail = r["error"] or ("rc=%s (%.2fs)" % (r["rc"], r["elapsed"]))
        lines.append("  %-20s %-4s %s" % (r["app"], status, detail))
        if not r["ok"] and r["stderr"].strip():
            for ln in r["stderr"].strip().splitlines()[-8:]:
                lines.append("      stderr: %s" % ln)
    return "\n".join(lines)


FIRMWARE_INTEL_PREFIXES = ("usr/lib/firmware/intel/", "lib/firmware/intel/")


def verify_firmware(tar_path):
    """M-162: assert TAR_PATH contains non-empty Intel Bluetooth firmware (`ibt-*`) including at least
    one AX200 firmware file (`ibt-20-*`) under usr/lib/firmware/intel/ or lib/firmware/intel/.
    Returns sorted list of verified firmware paths; raises runner.BuildError if missing or empty."""
    if not os.path.isfile(tar_path):
        raise runner.BuildError("verify: missing rootfs tar %s" % tar_path)
    reg_nonempty = {}
    symlinks = {}
    with tarfile.open(tar_path) as t:
        for m in t:
            norm = m.name[2:] if m.name.startswith("./") else m.name.lstrip("/")
            for pref in FIRMWARE_INTEL_PREFIXES:
                if norm.startswith(pref):
                    base = norm[len(pref):]
                    if "/" in base or not base.startswith("ibt-"):
                        break
                    if m.isreg() and m.size > 0:
                        reg_nonempty[base] = norm
                    elif m.issym() and m.linkname:
                        symlinks[base] = (norm, m.linkname)
                    break
    if not reg_nonempty:
        raise runner.BuildError("M-162: no non-empty Intel Bluetooth firmware (ibt-*) found in %s" % tar_path)
    valid = dict(reg_nonempty)
    for base, (norm, target) in symlinks.items():
        if os.path.basename(target) in reg_nonempty:
            valid[base] = norm
    if not any(base.startswith("ibt-20-") for base in valid):
        raise runner.BuildError("M-162: missing Intel AX200 Bluetooth firmware (ibt-20-*) in %s" % tar_path)
    return sorted(valid.values())


def check_variant(v):
    """Run M-152 and M-162 verification against variant V's rootfs.tar, raising BuildError on failure."""
    tar = image.tar_path(v)
    fw = verify_firmware(tar)
    print("verify M-162 (%s): %d Intel Bluetooth firmware file(s) present" % (v["variant"], len(fw)), flush=True)
    ok, results = verify_rootfs(tar)
    print(format_report("verify M-152 (%s)" % v["variant"], results), flush=True)
    if not ok:
        bad = ", ".join(r["app"] for r in results if not r["ok"])
        raise runner.BuildError("M-152 offscreen launch verification failed: %s" % bad)
    return results
