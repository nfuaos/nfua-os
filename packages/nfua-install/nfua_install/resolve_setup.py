"""DaVinci Resolve (Free & Studio) Pro Tools setup module (R8).

Zero redistribution of Blackmagic binaries: the user downloads the official Linux zip from
Blackmagic Design's website and picks it locally in App Installer. This module provides:
- GPU vendor detection for the matching OpenCL ICD package (NVIDIA / AMD / Intel)
- Required Ubuntu 26.04 runtime & OpenCL package calculation
- Safe zip inspection (auto-detecting Free vs Studio and version) and zip-slip-proof extraction
- Ubuntu 24.04/26.04 /opt/resolve/libs/ conflict fix (moves bundled libglib/libgio/libgmodule/libgobject
  into _disabled/ so Resolve launches without libpango/libglib symbol conflicts)
- Desktop entry verification & clean patching (StartupWMClass=resolve and HiDPI scaling check)
- Read-only install status & planning (safe in automation sessions; privileged install goes through
  App Installer's root helper InstallResolve method after polkit confirmation).
"""

import errno
import glob
import hashlib
import os
import re
import shutil
import stat
import tempfile
import zipfile

from nfua_install import aptread, names

DOWNLOAD_URL = "https://www.blackmagicdesign.com/products/davinciresolve"
CARD_TITLE = "DaVinci Resolve (Free & Studio)"
CARD_SUMMARY = "Professional nonlinear video editing, colour grading, Fusion VFX, and Fairlight audio."
CARD_NOTE = (
    "Free Edition on Linux uses DNxHR/ProRes/AV1 "
    "(Studio adds native H.264/H.265/AAC hardware decode & encode)."
)

BASE_PACKAGES = (
    "libapr1t64",
    "libaprutil1t64",
    "libxcb-cursor0",
    "libxcb-xinerama0",
    "libfuse2t64",
    "ocl-icd-libopencl1",
)
GPU_OPENCL_ICD = {
    "nvidia": "nvidia-opencl-icd",
    "amd": "mesa-opencl-icd",
    "intel": "intel-opencl-icd",
}
CONFLICT_LIB_PREFIXES = (
    "libglib-2.0.so",
    "libgio-2.0.so",
    "libgmodule-2.0.so",
    "libgobject-2.0.so",
)
HIDPI_VARS = (
    "QT_AUTO_SCREEN_SCALE_FACTOR",
    "QT_DEVICE_PIXEL_RATIO",
    "QT_SCALE_FACTOR",
    "QT_ENABLE_HIGHDPI_SCALING",
)

_RUN_NAME = re.compile(r"^DaVinci_Resolve(?:_(Studio))?_([0-9][A-Za-z0-9._+-]*)_Linux\.run$")
_ZIP_STUDIO = re.compile(r"DaVinci_Resolve_Studio_", re.I)
MAX_ZIP_BYTES = 8 * 1024 ** 3
MAX_RUN_BYTES = names.MAX_RESOLVE_RUN_BYTES


class Problem(Exception):
    """Raised when a DaVinci Resolve archive or setup step fails validation."""


def detect_gpu_vendor(sys_drm="/sys/class/drm", pci_vendors=None):
    """Detect primary GPU vendor from /sys/class/drm/card*/device/vendor (no subprocesses).

    Returns 'nvidia', 'amd', 'intel', or None. Prioritizes discrete NVIDIA, then AMD, then Intel.
    """
    vendors = set()
    if pci_vendors is not None:
        vendors = {str(v).strip().lower() for v in pci_vendors if v}
    else:
        for vfile in sorted(glob.glob(os.path.join(sys_drm, "card*", "device", "vendor"))):
            try:
                with open(vfile, encoding="utf-8", errors="replace") as f:
                    val = f.read().strip().lower()
                if val:
                    vendors.add(val)
            except OSError:
                continue
    if "0x10de" in vendors or "nvidia" in vendors:
        return "nvidia"
    if "0x1002" in vendors or "amd" in vendors:
        return "amd"
    if "0x8086" in vendors or "intel" in vendors:
        return "intel"
    return None


def required_packages(gpu_vendor=None, installed=None, available=None, sys_drm="/sys/class/drm"):
    """Compute required runtime & GPU-matched OpenCL packages and which ones are missing."""
    vendor = gpu_vendor if gpu_vendor is not None else detect_gpu_vendor(sys_drm=sys_drm)
    icd = GPU_OPENCL_ICD.get(vendor, "mesa-opencl-icd")
    pkgs = list(BASE_PACKAGES) + [icd]
    if available is not None:
        pkgs = [p for p in pkgs if p in available]
    inst = aptread.installed() if installed is None else installed
    missing = [p for p in pkgs if p not in inst]
    return {
        "gpu_vendor": vendor,
        "opencl_icd": icd,
        "all": pkgs,
        "missing": missing,
    }


def _exec_refs_resolve(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > 256 * 1024:
            return False
        with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as f:
            fd = None
            in_entry = False
            for raw in f:
                s = raw.strip()
                if s.startswith("[") and s.endswith("]"):
                    in_entry = (s == "[Desktop Entry]")
                elif in_entry and "=" in raw and not s.startswith("#"):
                    k, v = raw.split("=", 1)
                    if k.strip() == "Exec" and "/opt/resolve/bin/resolve" in v:
                        return True
        return False
    finally:
        if fd is not None:
            os.close(fd)


def _find_desktop_file(root_prefix):
    apps_dir = root_prefix + "/usr/share/applications"
    if not os.path.isdir(apps_dir) or os.path.islink(apps_dir):
        return None
    preferred = os.path.join(apps_dir, "com.blackmagicdesign.resolve.desktop")
    if os.path.isfile(preferred) and not os.path.islink(preferred):
        return preferred
    for name in sorted(os.listdir(apps_dir)):
        low = name.lower()
        if low.endswith(".desktop") and "resolve" in low:
            full = os.path.join(apps_dir, name)
            if not os.path.islink(full) and _exec_refs_resolve(full):
                return full
    return None


def _inspect_desktop(path):
    if not path or not os.path.isfile(path):
        return {"path": path, "present": False, "startup_wm_class": None, "has_hidpi": False, "studio": False}
    wm_class = None
    exec_line = ""
    name_line = ""
    in_entry = False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                s = raw.strip()
                if not s or s.startswith("#"):
                    continue
                if s.startswith("["):
                    in_entry = (s == "[Desktop Entry]")
                    continue
                if not in_entry or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k, v = k.strip(), v.strip()
                if k == "StartupWMClass":
                    wm_class = v
                elif k == "Exec":
                    exec_line = v
                elif k == "Name":
                    name_line = v
    except OSError:
        return {"path": path, "present": False, "startup_wm_class": None, "has_hidpi": False, "studio": False}
    has_hidpi = any(v in exec_line for v in HIDPI_VARS)
    return {
        "path": path,
        "present": True,
        "startup_wm_class": wm_class,
        "has_hidpi": has_hidpi,
        "studio": "studio" in name_line.lower(),
    }


def _conflicting_libs(libs_dir):
    if not os.path.isdir(libs_dir):
        return []
    found = []
    try:
        for name in sorted(os.listdir(libs_dir)):
            if any(name.startswith(pref) for pref in CONFLICT_LIB_PREFIXES):
                full = os.path.join(libs_dir, name)
                if os.path.isfile(full) or os.path.islink(full):
                    found.append(name)
    except OSError:
        pass
    return found


def status(root=None, installed=None, sys_drm="/sys/class/drm"):
    """Local read-only status of DaVinci Resolve (no network, no subprocesses when installed is passed)."""
    r = aptread.root() if root is None else root
    resolve_bin = r + "/opt/resolve/bin/resolve"
    libs_dir = r + "/opt/resolve/libs"
    disabled_dir = os.path.join(libs_dir, "_disabled")
    is_installed = os.path.isfile(resolve_bin)
    conflicts = _conflicting_libs(libs_dir) if is_installed else []
    disabled = _conflicting_libs(disabled_dir) if os.path.isdir(disabled_dir) else []
    desk_path = _find_desktop_file(r)
    desk = _inspect_desktop(desk_path)

    edition = None
    if is_installed:
        if desk.get("studio"):
            edition = "Studio"
        else:
            readme = r + "/opt/resolve/docs/ReadMe.html"
            try:
                if os.path.isfile(readme):
                    with open(readme, encoding="utf-8", errors="replace") as f:
                        head = f.read(4096)
                    edition = "Studio" if "DaVinci Resolve Studio" in head else "Free"
                else:
                    edition = "Free"
            except OSError:
                edition = "Free"

    deps = required_packages(installed=installed, sys_drm=sys_drm)
    return {
        "installed": is_installed,
        "edition": edition,
        "binary": resolve_bin if is_installed else None,
        "conflicting_libs": conflicts,
        "disabled_libs": disabled,
        "libs_fixed": bool(is_installed and not conflicts),
        "desktop": desk,
        "packages": deps,
        "download_url": DOWNLOAD_URL,
        "note": CARD_NOTE,
    }


def _check_zip_member_safe(info):
    """Reject zip-slip traversal, absolute paths, backslashes, symlinks, and oversized files."""
    name = info.filename
    if not name or "\0" in name or "\\" in name:
        raise Problem("unsafe archive entry %r" % (name,))
    if name.startswith("/") or os.path.isabs(name):
        raise Problem("unsafe absolute archive path %r" % (name,))
    parts = [p for p in name.split("/") if p]
    if any(p == ".." for p in parts):
        raise Problem("unsafe archive path traversal %r" % (name,))
    mode = (info.external_attr >> 16) & 0o170000
    if mode and stat.S_ISLNK(mode):
        raise Problem("archive contains unsupported symbolic link %r" % (name,))
    if info.file_size > MAX_RUN_BYTES:
        raise Problem("archive entry %r exceeds size limit" % (name,))


def _inspect_open_zip(zf, zip_path):
    infos = zf.infolist()
    if not infos:
        raise Problem("zip archive is empty")
    run_matches = []
    for info in infos:
        _check_zip_member_safe(info)
        if info.is_dir():
            continue
        base = os.path.basename(info.filename)
        m = _RUN_NAME.match(base)
        if m:
            run_matches.append((info, base, m))
    if not run_matches:
        raise Problem("no official DaVinci_Resolve_*_Linux.run installer was found inside the zip")
    if len(run_matches) > 1:
        raise Problem("zip archive contains multiple .run installers; expected exactly one")
    info, base, m = run_matches[0]
    is_studio = bool(m.group(1)) or bool(_ZIP_STUDIO.search(os.path.basename(zip_path)))
    edition = "Studio" if is_studio else "Free"
    version = m.group(2)
    return {
        "ok": True,
        "zip_path": os.path.abspath(zip_path),
        "edition": edition,
        "version": version,
        "run_member": info.filename,
        "run_name": base,
        "run_size": info.file_size,
    }


def inspect_zip(zip_path):
    """Validate a local DaVinci_Resolve_*_Linux.zip and auto-detect Free vs Studio edition & version."""
    if not zip_path or not os.path.isfile(zip_path):
        raise Problem("selected zip file does not exist")
    try:
        st = os.stat(zip_path)
    except OSError as e:
        raise Problem("cannot read zip file: %s" % (e.strerror or e))
    if not stat.S_ISREG(st.st_mode):
        raise Problem("selected file is not a regular file")
    if st.st_size > MAX_ZIP_BYTES:
        raise Problem("zip file exceeds size limit")
    if not zipfile.is_zipfile(zip_path):
        raise Problem("selected file is not a valid .zip archive")
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            return _inspect_open_zip(zf, zip_path)
    except zipfile.BadZipFile:
        raise Problem("zip archive is corrupted or unreadable")


def _staging_base():
    try:
        from nfua_common import paths
        d = paths.cache_dir("install", "downloads", "resolve")
    except Exception:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        d = os.path.join(base, "nfua", "install", "downloads", "resolve")
    return d


def extract_installer(zip_path, dest_dir=None, on_progress=None):
    """Safely extract ONLY the validated .run installer from zip_path (zip-slip protected) and compute SHA-256."""
    if not zip_path or not os.path.isfile(zip_path):
        raise Problem("selected zip file does not exist")
    try:
        st = os.stat(zip_path)
    except OSError as e:
        raise Problem("cannot read zip file: %s" % (e.strerror or e))
    if not stat.S_ISREG(st.st_mode):
        raise Problem("selected file is not a regular file")
    if st.st_size > MAX_ZIP_BYTES:
        raise Problem("zip file exceeds size limit")

    base_dir = dest_dir or _staging_base()
    os.makedirs(base_dir, mode=0o700, exist_ok=True)
    stage_dir = tempfile.mkdtemp(prefix="resolve-stage-", dir=base_dir)
    os.chmod(stage_dir, 0o700)

    h = hashlib.sha256()
    got = 0
    last_pct = -1
    try:
        try:
            zf = zipfile.ZipFile(zip_path, "r")
        except zipfile.BadZipFile:
            raise Problem("selected file is not a valid .zip archive")
        with zf:
            meta = _inspect_open_zip(zf, zip_path)
            member_info = zf.getinfo(meta["run_member"])
            _check_zip_member_safe(member_info)
            out_path = os.path.join(stage_dir, meta["run_name"])
            if os.path.dirname(os.path.realpath(out_path)) != os.path.realpath(stage_dir):
                raise Problem("unsafe output path for installer")
            total = meta["run_size"] or None
            with zf.open(member_info, "r") as src, open(out_path, "wb") as dst:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > MAX_RUN_BYTES:
                        raise Problem("extracted installer exceeds size limit")
                    h.update(chunk)
                    dst.write(chunk)
                    if on_progress and total:
                        pct = int(got * 20 / total)
                        if pct != last_pct:
                            last_pct = pct
                            on_progress("Extracting %s (%d%%)..." % (meta["run_name"], min(100, pct * 5)))
        os.chmod(out_path, 0o700)
        return {
            "path": out_path,
            "name": meta["run_name"],
            "sha256": h.hexdigest(),
            "size": got,
            "edition": meta["edition"],
            "version": meta["version"],
            "staging_dir": stage_dir,
        }
    except BaseException:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise


def disable_conflicting_libs(libs_dir):
    """Move Ubuntu 24.04/26.04 conflicting bundled GLib/GIO libraries into <libs_dir>/_disabled/.

    Refuses symlinks for libs_dir and _disabled (uses O_DIRECTORY|O_NOFOLLOW + dir_fd renames).
    Idempotent: calling again when libraries are already disabled moves nothing.
    """
    disabled_dir = os.path.join(libs_dir, "_disabled")
    moved = []
    dflags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        libs_fd = os.open(libs_dir, dflags)
    except FileNotFoundError:
        return {"moved": moved, "already_disabled": [], "disabled_dir": disabled_dir}
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Problem("refusing to modify symlink libs directory %s" % libs_dir)
        raise
    dis_fd = None
    try:
        already = []
        try:
            dis_fd = os.open("_disabled", dflags, dir_fd=libs_fd)
            already = sorted(n for n in os.listdir(dis_fd)
                             if any(n.startswith(p) for p in CONFLICT_LIB_PREFIXES))
        except FileNotFoundError:
            dis_fd = None
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.ENOTDIR):
                raise Problem("refusing to use symlink _disabled directory under %s" % libs_dir)
            raise
        hits = []
        for name in sorted(os.listdir(libs_fd)):
            if not any(name.startswith(p) for p in CONFLICT_LIB_PREFIXES):
                continue
            try:
                st = os.lstat(name, dir_fd=libs_fd)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
                hits.append(name)
        if hits:
            if dis_fd is None:
                try:
                    os.mkdir("_disabled", 0o755, dir_fd=libs_fd)
                except FileExistsError:
                    pass
                try:
                    dis_fd = os.open("_disabled", dflags, dir_fd=libs_fd)
                except OSError as e:
                    if e.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise Problem("refusing to use symlink _disabled directory under %s" % libs_dir)
                    raise
            for name in hits:
                os.rename(name, name, src_dir_fd=libs_fd, dst_dir_fd=dis_fd)
                moved.append(name)
        return {
            "moved": moved,
            "already_disabled": already,
            "disabled_dir": disabled_dir,
        }
    finally:
        if dis_fd is not None:
            os.close(dis_fd)
        os.close(libs_fd)


def ensure_desktop_entry(path):
    """Ensure StartupWMClass=resolve and clean HiDPI scaling flag in Resolve's .desktop file.

    Refuses symlinks on parent dir or desktop file, preserves custom Exec flags, and writes
    atomically via an O_EXCL random temporary file on dir_fd.
    """
    if not path:
        return {"updated": False, "present": False, "path": path, "startup_wm_class": None, "hidpi_added": False}
    parent = os.path.dirname(path) or "."
    base = os.path.basename(path)
    try:
        dir_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return {"updated": False, "present": False, "path": path, "startup_wm_class": None, "hidpi_added": False}
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Problem("refusing to modify desktop entry inside symlink directory %s" % parent)
        raise
    try:
        try:
            fd = os.open(base, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dir_fd)
        except FileNotFoundError:
            return {"updated": False, "present": False, "path": path, "startup_wm_class": None, "hidpi_added": False}
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise Problem("refusing to modify symlink desktop entry %s" % path)
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise Problem("desktop entry %s is not a regular file" % path)
            with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as f:
                fd = None
                lines = f.read().splitlines()
        finally:
            if fd is not None:
                os.close(fd)

        out = []
        in_entry = False
        seen_entry = False
        has_wm_class = False
        changed = False
        hidpi_added = False

        def flush_missing():
            nonlocal changed, has_wm_class
            if not has_wm_class:
                out.append("StartupWMClass=resolve")
                has_wm_class = True
                changed = True

        for line in lines:
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                if in_entry:
                    flush_missing()
                in_entry = (s == "[Desktop Entry]")
                if in_entry:
                    seen_entry = True
                out.append(line)
                continue
            if in_entry and "=" in line and not s.startswith("#"):
                k, v = line.split("=", 1)
                ks = k.strip()
                vs = v.strip()
                if ks == "StartupWMClass":
                    has_wm_class = True
                    if vs != "resolve":
                        out.append("StartupWMClass=resolve")
                        changed = True
                    else:
                        out.append(line)
                    continue
                if ks == "Exec":
                    if not any(var in vs for var in HIDPI_VARS) and vs.startswith("/opt/resolve/bin/resolve"):
                        out.append("Exec=env QT_AUTO_SCREEN_SCALE_FACTOR=1 " + vs)
                        changed = True
                        hidpi_added = True
                    else:
                        out.append(line)
                    continue
            out.append(line)

        if in_entry:
            flush_missing()
        elif not seen_entry:
            return {"updated": False, "present": True, "path": path, "startup_wm_class": None, "hidpi_added": False}

        if changed:
            tmp = ".%s.%s.tmp" % (base, os.urandom(8).hex())
            wfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                          0o600, dir_fd=dir_fd)
            try:
                with os.fdopen(wfd, "w", encoding="utf-8") as wf:
                    wf.write("\n".join(out) + "\n")
                    wf.flush()
                    os.fchmod(wf.fileno(), 0o644)
                os.replace(tmp, base, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            except BaseException:
                try:
                    os.unlink(tmp, dir_fd=dir_fd)
                except OSError:
                    pass
                raise

        return {
            "updated": changed,
            "present": True,
            "path": path,
            "startup_wm_class": "resolve",
            "hidpi_checked": True,
            "hidpi_added": hidpi_added,
        }
    finally:
        os.close(dir_fd)


def plan_install(zip_path=None, installed=None, root=None, gpu_vendor=None, sys_drm="/sys/class/drm"):
    """Read-only install plan for DaVinci Resolve (safe in automation sessions)."""
    st = status(root=root, installed=installed, sys_drm=sys_drm)
    deps = required_packages(gpu_vendor=gpu_vendor, installed=installed, sys_drm=sys_drm)
    st["packages"] = deps
    archive = inspect_zip(zip_path) if zip_path else None
    return {
        "status": st,
        "packages": deps,
        "archive": archive,
        "steps": [
            "Install runtime & OpenCL packages: %s" % (", ".join(deps["missing"]) or "all installed"),
            "Extract official .run installer safely (zip-slip protected) and verify SHA-256",
            "Run Blackmagic installer (SKIP_PACKAGE_CHECK=1 <installer> -i -y) via root helper",
            "Move conflicting Ubuntu 26.04 GLib/GIO libraries to /opt/resolve/libs/_disabled/",
            "Verify StartupWMClass=resolve and HiDPI scaling in Resolve desktop entry",
        ],
    }
