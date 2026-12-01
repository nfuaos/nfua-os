"""install.py --distro: the distro defaults, written into the root of a freshly installed system (the
installer's mounted target), never into the running system.

    python3 install.py --distro --target ROOT [--ram-bytes N] [--locale L] [--timezone TZ] [--dry-run [--json]]
    python3 install.py --distro --target ROOT --undo [--dry-run]

The installer runs it as root (the one mode allowed under euid 0). ROOT must be another file system's
root: "/" itself, the running root by device + inode, or any folder on the running root's file system is
refused (an installer's target is a separately mounted file system). Values not given are read from ROOT
(etc/default/locale, etc/timezone or the etc/localtime link) and, for the RAM, from /proc/meminfo of the
running installer (it runs on the computer being installed).

The parts (each skipped, with the reason, when ROOT already has its own setting for it: the HARD RULE that
a machine's own tuning stays):
  memory      etc/sysctl.d/60-nfua-memory.conf: vm.min_free_kbytes = 1 % of RAM (at least 65536 KiB, at
              most 1048576 KiB), vm.swappiness = 100 when zram is configured
  zram        etc/systemd/zram-generator.conf: [zram0] zram-size = ram (+ compression-algorithm = zstd when
              the target's kernel has it); only when the target has systemd's zram generator
  coredump    etc/systemd/coredump.conf.d/60-nfua-coredump.conf: MaxUse=150M
  nvidia      etc/systemd/system/<unit>.d/60-nfua-needs-driver.conf (ConditionPathExists=
              /proc/driver/nvidia/gpus) for every NVIDIA unit the target has, + the persistence daemon's
              wait for the device files (61-nfua-wait-for-devices.conf)
  gpu-firstboot  nfua-gpu-firstboot.service (+ its script, unless the target has the package's copy
              /usr/libexec/nfua/nfua-gpu-firstboot), wanted by display-manager.service: gpu-manager
              once at the first start and after a graphics card change; only when the target has gpu-manager
  regdomain   etc/modprobe.d/nfua-regdom.conf: options cfg80211 ieee80211_regdom=XX, the country from the
              locale / time zone (helper.derive); nothing when no country is found (the world rules stay)
  distributor etc/default/grub.d/60-nfua-distributor.cfg: GRUB_DISTRIBUTOR="NFUA OS" (read after
              etc/default/grub, so it wins there) + etc/grub.d/06_nfua_menu_colors (the menu stays white on
              black); only when the target has GRUB; left alone when a grub.d file read later sets the name.
              No update-grub here: the installer's boot loader step makes grub.cfg after this step

Every file this writes is listed in ROOT/var/lib/nfua-hwsetup/distro-record.json (checksum, backup); a file
that was there before is copied to ROOT/var/backups/nfua-hwsetup/<time>/ first. --undo removes / restores
what is still as written and leaves a file changed since alone.
Not here: the kernel command line (mitigations), the initramfs and packages belong to the ISO build.
"""
import hashlib
import json
import os
import re
import time

from nfua_hwsetup import detect, helper
from nfua_hwsetup import plan as hwplan

MARK = "# Written by nfua-hwsetup install.py --distro (NFUA OS distro default)."
MEMORY = "/etc/sysctl.d/60-nfua-memory.conf"
ZRAM = "/etc/systemd/zram-generator.conf"
COREDUMP = "/etc/systemd/coredump.conf.d/60-nfua-coredump.conf"
NV_DROPIN = "60-nfua-needs-driver.conf"
NV_WAIT = "61-nfua-wait-for-devices.conf"
NV_CONDITION = "/proc/driver/nvidia/gpus"
NV_UNITS = ("nvidia-persistenced.service", "nvidia-powerd.service", "nvidia-hibernate.service",
            "nvidia-suspend.service", "nvidia-resume.service", "nvidia-suspend-then-hibernate.service",
            "gpu-power-limit.service")
UNIT_DIRS = ("etc/systemd/system", "usr/lib/systemd/system", "lib/systemd/system")
FIRSTBOOT_UNIT = "/etc/systemd/system/nfua-gpu-firstboot.service"
# the first-boot script: the package nfua-hwsetup's copy when the target has it (NFUA OS), else this step writes
# its own copy to FIRSTBOOT_SCRIPT (a target without the package)
FIRSTBOOT_SCRIPT = "/usr/local/libexec/nfua-hwsetup/nfua-gpu-firstboot"
FIRSTBOOT_PACKAGED = hwplan.PACKAGED_FIRSTBOOT
FIRSTBOOT_LINK = "/etc/systemd/system/display-manager.service.wants/nfua-gpu-firstboot.service"
GPU_MANAGER = "/usr/bin/gpu-manager"
REGDOM = helper.MODPROBE
RECORD = "/var/lib/nfua-hwsetup/distro-record.json"
BACKUP_DIR = "/var/backups/nfua-hwsetup"
KIB = 1024
MIN_FREE_FLOOR = 65536            # KiB = 64 MiB
MIN_FREE_CAP = 1048576            # KiB = 1 GiB
COREDUMP_MAX = "150M"
SWAPPINESS = 100
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
UNDO = "install.py --distro --target <this root> --undo"


class Refused(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def at(root, path):
    return os.path.join(root, path.lstrip("/"))


def _read(p, mode="r"):
    try:
        with open(p, mode) as f:
            return f.read()
    except OSError:
        return None


# ------------------------------------------------------------------------------ the target
def fenced(real, env):
    """Inside a test harness, a target below the test's own fence ($NFUA_COMMON_INSTALL_FENCE) may sit on
    the running root's file system (a test folder there); nowhere else."""
    from nfua_hwsetup import system
    fence = env.get("NFUA_COMMON_INSTALL_FENCE") or ""
    if not fence or not any(env.get(k) for k in system.HARNESS_KEYS):
        return False
    f = os.path.realpath(fence)
    return f != "/" and real.startswith(f.rstrip("/") + "/")


def target_problem(target, env=None):
    """Why TARGET is not an installed system's root this may write into, or None."""
    env = os.environ if env is None else env
    if not target:
        return "--target ROOT is required (the installed system's root, mounted by the installer)"
    if not os.path.isabs(target):
        return "--target %s: an absolute path is needed" % target
    real = os.path.realpath(target)
    try:
        st, rs = os.stat(real), os.stat("/")
    except OSError as e:
        return "--target %s: %s" % (target, e.strerror or e)
    if real == "/" or (st.st_dev, st.st_ino) == (rs.st_dev, rs.st_ino):
        return ("--target %s is the running system's own root: the distro defaults go only into an installed "
                "system's root (the installer's target), never into this one" % target)
    if st.st_dev == rs.st_dev and not fenced(real, env):
        return ("--target %s is on the running system's own file system: an installer's target is a separately "
                "mounted file system; this refuses anything else" % target)
    if not os.path.isdir(real):
        return "--target %s is not a folder" % target
    if not os.path.isdir(os.path.join(real, "etc")):
        return "--target %s has no etc folder: not an installed system's root" % target
    return None


def write_problem(target, env=None):
    """Why the files must not be written now (a dry run never asks this)."""
    from nfua_common import automation
    from nfua_hwsetup import system
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return ("install.py --distro: started from an %s: an %s only plans (--dry-run); "
                "the installer runs this" % (automation.label(), automation.label()))
    why = automation.session_problem(env)
    if why:
        return "install.py --distro: " + why
    # a test harness by its own variables only: the installer runs as root with HOME unset or /root, which the
    # --system rule ("a HOME that is not the account's own") would take for a test
    if any(env.get(k) for k in system.HARNESS_KEYS) and not fenced(os.path.realpath(target), env):
        return ("install.py --distro: inside a test harness the target must be below the test's own folder "
                "($NFUA_COMMON_INSTALL_FENCE)")
    return None


# ------------------------------------------------------------------------------ the values
def meminfo_bytes(env=None):
    text = _read(detect.sp(env, "proc/meminfo")) or ""
    m = re.search(r"^MemTotal:\s+(\d+)\s*kB", text, re.M)
    return int(m.group(1)) * KIB if m else None


def min_free_kib(ram_bytes):
    """1 % of RAM in KiB, at least MIN_FREE_FLOOR, at most MIN_FREE_CAP."""
    return max(MIN_FREE_FLOOR, min(MIN_FREE_CAP, int(round(ram_bytes / KIB / 100.0))))


def gib(n):
    return "%.1f GiB" % (n / float(1 << 30))


def values(root, ram_bytes=None, locale=None, timezone=None, env=None):
    ram, ram_src = ram_bytes, "--ram-bytes"
    if ram is None:
        ram, ram_src = meminfo_bytes(env), "/proc/meminfo (MemTotal)"
    d = helper.derive(root, locale, timezone, detect.sysroot(env))
    loc = d["locale"]
    return {"ram_bytes": ram, "ram_from": ram_src if ram else "unknown (no --ram-bytes and no /proc/meminfo)",
            "locale": locale or loc.get("LANG"), "locale_from": "--locale" if locale else (
                "etc/default/locale" if loc else "not set"),
            "timezone": d["timezone"], "timezone_from": "--timezone" if timezone else (
                "etc/timezone / etc/localtime" if d["timezone"] else "not set"),
            "country": d["country"], "country_from": d["source"]}


# ------------------------------------------------------------------------------ what the target has
def _conf_files(root, single, folder):
    out = [single] if single else []
    try:
        out += [os.path.join(folder, n) for n in sorted(os.listdir(at(root, folder))) if n.endswith(".conf")]
    except OSError:
        pass
    return out


def own_setting(root, files, pattern, skip=()):
    """(file, line) of the first FILES entry (ROOT-relative) with an active line matching PATTERN, not one of
    SKIP and not written by this mode; else None."""
    rx = re.compile(pattern, re.M)
    for rel in files:
        if rel in skip:
            continue
        text = _read(at(root, rel))
        if not text or MARK in text:
            continue
        m = rx.search(text)
        if m:
            return rel, m.group(0).strip()
    return None


def sysctl_own(root, key):
    return own_setting(root, _conf_files(root, "/etc/sysctl.conf", "/etc/sysctl.d"),
                       r"^\s*%s\s*=.*$" % re.escape(key).replace(r"\.", r"[./]"))


def has_zram_generator(root):
    return any(os.path.exists(at(root, p)) for p in ("usr/lib/systemd/system-generators/zram-generator",
                                                    "lib/systemd/system-generators/zram-generator"))


def zstd_in_kernel(root):
    """True / False when the target's kernel config says (zram's own backend list on newer kernels, the
    crypto module on older ones), else whether a zstd module is there; None = cannot tell."""
    verdict = None
    try:
        configs = sorted(n for n in os.listdir(at(root, "boot")) if n.startswith("config-"))
    except OSError:
        configs = []
    for n in configs:
        text = _read(at(root, "boot/" + n)) or ""
        if "CONFIG_ZRAM_BACKEND_" in text:
            ok = bool(re.search(r"^CONFIG_ZRAM_BACKEND_ZSTD=y", text, re.M))
        else:
            ok = bool(re.search(r"^CONFIG_CRYPTO_ZSTD=[ym]", text, re.M))
        verdict = ok if verdict is None else (verdict and ok)
    if verdict is not None:
        return verdict
    for base in ("usr/lib/modules", "lib/modules"):
        try:
            for kver in os.listdir(at(root, base)):
                d = at(root, "%s/%s/kernel/crypto" % (base, kver))
                if any(n.startswith("zstd.ko") for n in (os.listdir(d) if os.path.isdir(d) else [])):
                    return True
        except OSError:
            continue
    return None


def unit_file(root, unit):
    for d in UNIT_DIRS:
        p = "/%s/%s" % (d, unit)
        if os.path.isfile(at(root, p)):
            return p
    return None


def dropins(root, unit):
    return _conf_files(root, None, "/etc/systemd/system/%s.d" % unit)


# ------------------------------------------------------------------------------ the parts
def _part(pid, title):
    return {"id": pid, "title": title, "install": False, "why": "", "notes": [], "files": [], "links": []}


def memory_text(ram, keys, zram):
    kib = min_free_kib(ram)
    lines = [MARK,
             "# Memory defaults for this computer's RAM: MemTotal %s = %d KiB." % (gib(ram), ram // KIB),
             "# vm.min_free_kbytes = 1 %% of RAM in KiB (%d / 100 = %d), at least %d KiB (64 MiB), at most %d KiB"
             % (ram // KIB, int(round(ram / KIB / 100.0)), MIN_FREE_FLOOR, MIN_FREE_CAP),
             "#   (1 GiB): the kernel keeps this much free for allocations that cannot wait (network, disk, the",
             "#   compressed swap in RAM itself), so a full memory slows down instead of freezing.",
             ]
    if "vm.swappiness" in keys:
        lines += ["# vm.swappiness = %d: swap goes to zram (compressed RAM, %s), far cheaper than reading files"
                  % (SWAPPINESS, zram),
                  "#   back from disk, so moving idle memory there early is the better trade."]
    lines.append("# Remove: %s" % UNDO)
    if "vm.min_free_kbytes" in keys:
        lines.append("vm.min_free_kbytes = %d" % kib)
    if "vm.swappiness" in keys:
        lines.append("vm.swappiness = %d" % SWAPPINESS)
    return ("\n".join(lines) + "\n").encode()


def zram_text(zstd):
    lines = [MARK,
             "# Compressed swap in RAM: zram-size = ram gives a swap device as large as the RAM; what it holds is",
             "# compressed (typically to a third), so it uses far less. Read by systemd's zram generator at start."]
    if zstd:
        lines.append("# compression-algorithm = zstd: the target's kernel has it (better ratio than the default).")
    else:
        lines.append("# The kernel's default compression is used (zstd was not found in the target's kernel).")
    lines.append("# Remove: %s" % UNDO)
    lines += ["[zram0]", "zram-size = ram"]
    if zstd:
        lines.append("compression-algorithm = zstd")
    return ("\n".join(lines) + "\n").encode()


def coredump_text():
    return ("%s\n# Crash dumps of programs take at most %s on disk (systemd-coredump removes the oldest first), so\n"
            "# a program that crashes over and over cannot fill the disk.\n# Remove: %s\n"
            "[Coredump]\nMaxUse=%s\n" % (MARK, COREDUMP_MAX, UNDO, COREDUMP_MAX)).encode()


def nv_condition_text(unit):
    return ("%s\n# %s starts only where NVIDIA's driver drives a graphics card (%s has an entry): on a\n"
            "# computer without one (or with the driver not loaded) it is skipped instead of failing.\n"
            "# Remove: %s\n[Unit]\nConditionPathExists=%s\n" % (MARK, unit, NV_CONDITION, UNDO, NV_CONDITION)).encode()


def nv_wait_text():
    return ("%s\n# At boot the persistence daemon can start before the driver's device files (/dev/nvidiactl,\n"
            "# /dev/nvidiaN) exist and fail once (\"Failed to query NVIDIA devices\"). Wait for them up to 10 s;\n"
            "# after that it starts as before.\n# Remove: %s\n[Service]\n"
            "ExecStartPre=/bin/sh -c 'i=0; until [ -e /dev/nvidiactl ] && ls /dev/nvidia[0-9]* >/dev/null 2>&1; do "
            "[ $$i -ge 50 ] && exit 0; sleep 0.2; i=$$((i+1)); done; exit 0'\n" % (MARK, UNDO)).encode()


def firstboot_script_path(root):
    """The script the unit runs: the package nfua-hwsetup's copy when the target has it (nothing then goes to
    /usr/local, which a distro system keeps empty), else the copy this step writes (a target without the
    package)."""
    return FIRSTBOOT_PACKAGED if os.path.isfile(at(root, FIRSTBOOT_PACKAGED)) else FIRSTBOOT_SCRIPT


def firstboot_unit_text(script=FIRSTBOOT_SCRIPT, mark=None, undo=UNDO):
    head = [mark or MARK,
            "# gpu-manager once at the first start and again when the graphics cards change, before the display",
            "# manager. It never holds up or fails the start: the script gives gpu-manager at most 60 s and always",
            "# exits 0, the unit itself is stopped after 90 s, and the display manager only wants it."]
    if undo:
        head.append("# Remove: %s" % undo)
    return ("\n".join(head) + "\n"
            "[Unit]\nDescription=Graphics detection at the first start and after a graphics card change\n"
            "Before=display-manager.service\nConditionPathExists=%s\n\n"
            "[Service]\nType=oneshot\nExecStart=-/bin/sh %s\nTimeoutStartSec=90\nStandardOutput=journal\n\n"
            "[Install]\nWantedBy=display-manager.service\n" % (GPU_MANAGER, script)).encode()


def firstboot_script():
    with open(os.path.join(HERE, "system", "nfua-gpu-firstboot"), "rb") as f:
        return f.read()


def memory_plans(root, v, zram_configured, zram_src):
    p = _part("memory", "Memory defaults scaled to the RAM (%s)" % MEMORY)
    if not v["ram_bytes"]:
        p["why"] = "the RAM size is not known (no --ram-bytes, no /proc/meminfo): not written"
        return p
    keys = []
    for key in ("vm.min_free_kbytes", "vm.swappiness"):
        own = sysctl_own(root, key)
        if own:
            p["notes"].append("%s: the target sets it itself (%s: %s): left alone" % (key, own[0], own[1]))
        elif key == "vm.swappiness" and not zram_configured:
            p["notes"].append("vm.swappiness: no zram on the target (%s): the kernel default stays" % zram_src)
        else:
            keys.append(key)
    if not keys:
        p["why"] = "nothing to set: " + "; ".join(p["notes"])
        return p
    p["install"] = True
    kib = min_free_kib(v["ram_bytes"])
    p["why"] = "RAM %s (%s): vm.min_free_kbytes = %d KiB%s" % (
        gib(v["ram_bytes"]), v["ram_from"], kib,
        " (the floor)" if kib == MIN_FREE_FLOOR else " (the cap)" if kib == MIN_FREE_CAP else " (1 %)")
    if "vm.swappiness" in keys:
        p["why"] += ", vm.swappiness = %d (zram)" % SWAPPINESS
    p["files"].append((MEMORY, memory_text(v["ram_bytes"], keys, ZRAM), 0o644))
    return p


def zram_plan(root):
    """(part, zram configured after this, why)."""
    p = _part("zram", "Compressed swap in RAM (%s)" % ZRAM)
    own = os.path.exists(at(root, ZRAM)) and MARK not in (_read(at(root, ZRAM)) or "")
    extra = _conf_files(root, None, "/etc/systemd/zram-generator.conf.d")
    if own or extra:
        p["why"] = "the target has its own zram configuration (%s): left alone" % (ZRAM if own else extra[0])
        return p, True, p["why"]
    if not has_zram_generator(root):
        p["why"] = "systemd's zram generator is not installed in the target: nothing to configure"
        return p, False, "the zram generator is not installed"
    zstd = zstd_in_kernel(root)
    p["install"] = True
    p["why"] = "zram-size = ram%s" % (", compression zstd" if zstd else " (kernel default compression: zstd %s)" % (
        "not in the target's kernel" if zstd is False else "not found"))
    p["files"].append((ZRAM, zram_text(zstd), 0o644))
    return p, True, "configured here"


def coredump_plan(root):
    p = _part("coredump", "Crash dumps take at most %s (%s)" % (COREDUMP_MAX, COREDUMP))
    own = own_setting(root, _conf_files(root, "/etc/systemd/coredump.conf", "/etc/systemd/coredump.conf.d"),
                      r"^\s*MaxUse\s*=.*$", skip=(COREDUMP,))
    if own:
        p["why"] = "the target sets it itself (%s: %s): left alone" % own
        return p
    p["install"] = True
    p["why"] = "MaxUse=%s" % COREDUMP_MAX
    p["files"].append((COREDUMP, coredump_text(), 0o644))
    return p


def nvidia_plan(root):
    p = _part("nvidia", "NVIDIA units start only with the driver (ConditionPathExists=%s)" % NV_CONDITION)
    found = [(u, unit_file(root, u)) for u in NV_UNITS]
    found = [(u, f) for u, f in found if f]
    if not found:
        p["why"] = "no NVIDIA unit in the target (not the NVIDIA variant): nothing to do"
        return p
    for unit, f in found:
        d = "/etc/systemd/system/%s.d" % unit
        own = own_setting(root, [f] + dropins(root, unit), r"^\s*ConditionPathExists\s*=\s*\|?%s.*$" % re.escape(
            "/proc/driver/nvidia"), skip=(d + "/" + NV_DROPIN,))
        if own:
            p["notes"].append("%s: already conditional (%s): left alone" % (unit, own[0]))
        else:
            p["files"].append((d + "/" + NV_DROPIN, nv_condition_text(unit), 0o644))
        if unit == "nvidia-persistenced.service":
            wait = own_setting(root, [f] + dropins(root, unit), r"^\s*ExecStartPre\s*=.*/dev/nvidiactl.*$",
                               skip=(d + "/" + NV_WAIT,))
            if wait:
                p["notes"].append("%s: already waits for the device files (%s): left alone" % (unit, wait[0]))
            else:
                p["files"].append((d + "/" + NV_WAIT, nv_wait_text(), 0o644))
    if not p["files"]:
        p["why"] = "every NVIDIA unit is already set up: " + "; ".join(p["notes"])
        return p
    p["install"] = True
    p["why"] = "NVIDIA units in the target: " + ", ".join(u for u, _f in found)
    p["notes"].append("Takes effect at the next start of the installed system (systemd reads drop-ins at boot).")
    return p


def stock_gpu_manager(root):
    """"missing" | "masked" | "disabled" | "enabled": the distribution's own gpu-manager.service in ROOT (the
    same reading the first-boot script does at every start)."""
    if not any(os.path.lexists(at(root, "/%s/gpu-manager.service" % d)) for d in UNIT_DIRS):
        return "missing"
    try:
        if os.readlink(at(root, "/etc/systemd/system/gpu-manager.service")) == "/dev/null":
            return "masked"
    except OSError:
        pass
    import glob
    for base in ("etc/systemd/system", "usr/lib/systemd/system"):
        if glob.glob(os.path.join(at(root, base), "*.wants", "gpu-manager.service")):
            return "enabled"
    return "disabled"


def firstboot_plan(root):
    p = _part("gpu-firstboot", "gpu-manager once at the first start and after a graphics change "
                               "(nfua-gpu-firstboot.service)")
    if not os.path.exists(at(root, GPU_MANAGER)):
        p["why"] = "gpu-manager is not installed in the target: nothing to run"
        return p
    p["install"] = True
    p["why"] = "%s is installed in the target" % GPU_MANAGER
    script = firstboot_script_path(root)
    if script == FIRSTBOOT_SCRIPT:
        p["files"].append((FIRSTBOOT_SCRIPT, firstboot_script(), 0o755))
    else:
        p["notes"].append("The unit runs the package nfua-hwsetup's script %s (no copy is written)." % script)
    p["files"].append((FIRSTBOOT_UNIT, firstboot_unit_text(script), 0o644))
    p["links"].append((FIRSTBOOT_LINK, FIRSTBOOT_UNIT))
    st = stock_gpu_manager(root)
    if st == "enabled":
        p["notes"].append("The distribution's own gpu-manager.service is enabled in the target: it runs gpu-manager at "
                          "every start and notices card changes itself, so this one-shot never runs it a second "
                          "time; it only keeps the graphics card fingerprint (and runs gpu-manager itself if that "
                          "unit is later disabled or its own conditions keep it from running).")
    else:
        p["notes"].append("The distribution's own gpu-manager.service is %s in the target: this one-shot runs "
                          "gpu-manager at the first start and after a graphics card change." % st)
    return p


def regdom_plan(root, v):
    p = _part("regdomain", "Wi-Fi country (%s)" % REGDOM)
    code, where = helper.configured(root)
    if code and where != REGDOM:
        p["why"] = "the target sets the country itself (%s: %s): left alone" % (where, code)
        return p
    if not v["country"]:
        p["why"] = "no country found: %s" % v["country_from"]
        return p
    p["install"] = True
    p["why"] = "%s from %s" % (v["country"], v["country_from"])
    p["files"].append((REGDOM, helper.modprobe_text(v["country"], v["country_from"]).encode(), 0o644))
    p["notes"].append("A module option (cfg80211 ieee80211_regdom): read whenever the wireless core loads, with "
                      "every driver that follows the kernel's rules, no daemon needed. Changed later in Network "
                      "Settings > Wi-Fi (the Hardware setup helper).")
    return p


def grub_state(root):
    """The target's GRUB setup for the distributor part (as system.grub_state reads the running one)."""
    default = _read(at(root, hwplan.GRUB_DEFAULT))
    dropins = {}
    try:
        names = sorted(os.listdir(at(root, hwplan.GRUB_D)))
    except OSError:
        names = []
    for n in names:
        if n.endswith(".cfg"):
            dropins[n] = _read(at(root, hwplan.GRUB_D + "/" + n)) or ""
    return {"has_grub": default is not None or any(os.path.exists(at(root, x)) for x in hwplan.GRUB_PROGRAMS),
            "dropins": dropins, "name_now": hwplan.grub_name_now(default or "", dropins)}


def distributor_plan(root):
    p = hwplan.distributor_plan(grub_state(root), UNDO, update=False, mark=MARK)
    p.setdefault("links", [])
    if p["install"]:
        p["notes"].append("The installer's boot loader step (grub-mkconfig) writes the boot menu after this step.")
    return p


def plan(root, v):
    zp, zram_on, zram_src = zram_plan(root)
    return [memory_plans(root, v, zram_on, zram_src), zp, coredump_plan(root), nvidia_plan(root),
            firstboot_plan(root), regdom_plan(root, v), distributor_plan(root)]


# ------------------------------------------------------------------------------ writing
def read_record(root):
    try:
        r = json.loads(_read(at(root, RECORD)) or "")
        return r if isinstance(r, dict) else None
    except ValueError:
        return None


def _write(root, dest, data, mode):
    p = at(root, dest)
    os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
    tmp = "%s.nfua-%d" % (p, os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, p)


def _copy(root, src, dest, backup=True):
    """A backup's new folders are private (700); a restore's missing folders get the usual 755."""
    import shutil
    p = at(root, dest)
    os.makedirs(os.path.dirname(p), mode=0o700 if backup else 0o755, exist_ok=True)
    shutil.copy2(at(root, src), p)


def apply(root, parts, v, dry=False, out=print):
    rec = read_record(root) or {"files": {}, "links": {}}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    changed = False
    for p in parts:
        if not p["install"]:
            continue
        out("%s:" % p["id"])
        for dest, data, mode in p["files"]:
            cur = _read(at(root, dest), "rb")
            entry = rec["files"].get(dest) or {}
            if cur == data:
                out("  %s is current" % dest)
                rec["files"][dest] = dict(entry, sha=sha(data))
                continue
            backup = entry.get("backup")
            if cur is not None and sha(cur) != entry.get("sha"):
                backup = os.path.join(BACKUP_DIR, stamp, dest.lstrip("/"))
                out("  %scopy %s to %s" % ("would " if dry else "", dest, backup))
                if not dry:
                    _copy(root, dest, backup)
            out("  %swrite %s (%o)" % ("would " if dry else "", dest, mode))
            if not dry:
                _write(root, dest, data, mode)
                changed = True
            rec["files"][dest] = {"sha": sha(data), "backup": backup, "part": p["id"]}
        for link, target in p["links"]:
            lp = at(root, link)
            if os.path.islink(lp) and os.readlink(lp) == target:
                out("  %s is current" % link)
            else:
                out("  %slink %s -> %s" % ("would " if dry else "", link, target))
                if not dry:
                    os.makedirs(os.path.dirname(lp), mode=0o755, exist_ok=True)
                    if os.path.lexists(lp):
                        os.unlink(lp)
                    os.symlink(target, lp)
                    changed = True
            rec["links"][link] = target
    if not dry and (changed or rec["files"]):
        rec.update(time=time.strftime("%Y-%m-%d %H:%M:%S"),
                   values={k: v[k] for k in ("ram_bytes", "locale", "timezone", "country")})
        _write(root, RECORD, (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode(), 0o644)
    return 0


def undo(root, dry=False, out=print):
    rec = read_record(root)
    if not rec or not (rec.get("files") or rec.get("links")):
        out("install.py --distro --undo: nothing was written into %s by this mode (no %s); nothing changed"
            % (root, RECORD))
        return 0
    left = {}
    for dest, e in sorted(rec.get("files", {}).items()):
        cur = _read(at(root, dest), "rb")
        if cur is not None and sha(cur) != e.get("sha"):
            out("  %s was changed since it was written: left alone" % dest)
            left[dest] = e
            continue
        if e.get("backup") and os.path.exists(at(root, e["backup"])):
            out("  %sput back %s from %s" % ("would " if dry else "", dest, e["backup"]))
            if not dry:
                _copy(root, e["backup"], dest, backup=False)
        elif cur is not None:
            out("  %sremove %s" % ("would " if dry else "", dest))
            if not dry:
                os.unlink(at(root, dest))
    for link, target in sorted(rec.get("links", {}).items()):
        lp = at(root, link)
        if os.path.islink(lp) and os.readlink(lp) == target:
            out("  %sremove %s" % ("would " if dry else "", link))
            if not dry:
                os.unlink(lp)
    if not dry:
        if left:
            _write(root, RECORD, (json.dumps({"files": left, "links": {}}, indent=1) + "\n").encode(), 0o644)
        else:
            os.unlink(at(root, RECORD))
    out("Done%s." % (" (dry run: nothing changed)" if dry else ""))
    return 0


# ------------------------------------------------------------------------------ front end
def show(root, v, parts, out):
    out("Target: %s" % root)
    out("RAM: %s (%s)" % (gib(v["ram_bytes"]) if v["ram_bytes"] else "unknown", v["ram_from"]))
    out("Locale: %s (%s); time zone: %s (%s)" % (v["locale"] or "not set", v["locale_from"], v["timezone"] or "not set",
                                                 v["timezone_from"]))
    out("Wi-Fi country: %s (%s)" % (v["country"] or "world rules", v["country_from"]))
    for p in parts:
        out("[%s] %s" % ("install" if p["install"] else "skip", p["title"]))
        out("    why: " + p["why"])
        for t in p["notes"]:
            out("    note: " + t)


def as_json(root, v, parts, refused=None):
    return {"target": root, "refused": refused, "values": v,
            "parts": [{"id": p["id"], "title": p["title"], "install": p["install"], "why": p["why"],
                       "notes": p["notes"],
                       "files": [{"path": d, "mode": "%o" % m, "text": data.decode("utf-8", "replace")}
                                 for d, data, m in p["files"]],
                       "links": [{"path": l, "target": t} for l, t in p["links"]]} for p in parts]}


def main(target, ram=None, locale=None, timezone=None, dry=False, js=False, do_undo=False, env=None, out=print):
    env = os.environ if env is None else env
    why = target_problem(target, env)
    if why:
        if js:
            out(json.dumps({"target": target, "refused": "install.py --distro: " + why}, indent=1))
        else:
            out("install.py --distro: " + why)
        return 2
    root = os.path.realpath(target)
    if do_undo:
        if not dry:
            why = write_problem(root, env)
            if why:
                out(why)
                return 2
        return undo(root, dry, out)
    v = values(root, ram, locale, timezone, env)
    parts = plan(root, v)
    if js:
        out(json.dumps(as_json(root, v, parts), indent=1, default=str))
        return 0
    show(root, v, parts, out)
    if not any(p["install"] for p in parts):
        out("\nNothing to write into %s." % root)
        return 0
    if not dry:
        why = write_problem(root, env)
        if why:
            out(why)
            return 2
    out("\nWriting%s into %s:" % (" (dry run: nothing changes)" if dry else "", root))
    try:
        apply(root, parts, v, dry, out)
    except OSError as e:
        out("install.py --distro: could not write into %s: %s; stopped" % (root, e.strerror or e))
        return 1
    out("Done%s. Undo: install.py --distro --target %s --undo" % (" (dry run: nothing changed)" if dry else "", root))
    return 0
