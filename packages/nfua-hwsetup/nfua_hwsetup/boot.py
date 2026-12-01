"""install.py --boot: non-interactive hardware and laptop quirks applied at boot (or into --root DIR).

    python3 install.py --boot [--root DIR] [--dry-run [--json]] [--undo [--dry-run]]

Invoked by nfua-gpu-firstboot before the display manager (as root on the real system, or against a fake
--root in tests). Detects the running machine's graphics, bridges, network interfaces and VA-API
capabilities and applies:
  xconf         /etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf (Mesa hybrid laptop, no active dGPU screen)
  bridge        /etc/udev/rules.d/80-nfua-hybrid-gpu-bridge-pm.rules + bridge power/control = auto
  dgpu-pm       /etc/udev/rules.d/80-nfua-hybrid-dgpu-pm.rules + dGPU power/control = auto (when "on")
  nvidia-sleep  /etc/modprobe.d/60-nfua-nvidia-sleep.conf (NVreg_PreserveVideoMemoryAllocations=1 if unset)
  route         /etc/sysctl.d/90-nfua-route-heal.conf + /etc/NetworkManager/dispatcher.d/90-nfua-route-heal
  skel-vaapi    /etc/skel/.config/{chromium-flags.conf,electron-flags.conf,environment.d/60-nfua-hwsetup-igpu.conf}

Real system writes ("/") are refused inside automation/agent sessions, test harnesses, or non-root runs.
"""
import json
import os
import re
import subprocess
import time

from nfua_common import automation
from nfua_hwsetup import detect, distro, plan as hwplan, system, user

BOOT_RECORD = "/var/lib/nfua-hwsetup/boot-record.json"
SKEL_CONFIG = "/etc/skel/.config"
UNDO = "install.py --boot --undo"
MARK_MAP = {
    hwplan.XCONF: b"nfua-hwsetup, hybrid GPU sleep",
    hwplan.BRIDGE_RULE: b"nfua-hwsetup, hybrid GPU sleep",
    hwplan.DGPU_PM_RULE: b"nfua-hwsetup, hybrid GPU sleep",
    hwplan.NVIDIA_SLEEP_MODPROBE: hwplan.NVIDIA_SLEEP_MARK.encode(),
    hwplan.SYSCTL: b"# nfua-hwsetup, dual network route protection",
    hwplan.DISPATCHER: b"nfua-route-heal",
    SKEL_CONFIG + "/environment.d/" + user.ENV_NAME: b"# nfua-hwsetup:",
}


def target_problem(root):
    if not root:
        return "--root DIR cannot be empty"
    if not os.path.isabs(root):
        return "--root %s: an absolute path is needed" % root
    real = os.path.realpath(root)
    if not os.path.isdir(real):
        return "--root %s is not an existing folder" % root
    return None


def write_problem(real_root, env=None, euid=None):
    """Refuse real-root mutations from agent sessions, test harnesses, or unprivileged callers."""
    env = os.environ if env is None else env
    if real_root != "/":
        return None
    if automation.in_environ(env):
        return ("install.py --boot: started from an %s: only --dry-run or --root DIR is allowed"
                % automation.label())
    why = automation.session_problem(env)
    if why:
        return "install.py --boot: " + why
    if any(env.get(k) for k in system.HARNESS_KEYS):
        return "install.py --boot: inside a test harness the real system is never changed (use --root DIR)"
    if (os.geteuid() if euid is None else euid) != 0:
        return "install.py --boot: must run as root (or pass --root DIR / --dry-run)"
    why = system.agent_ancestor_problem()
    if why:
        return ("install.py --boot: started from an %s (%s): only --dry-run or --root DIR is allowed"
                % (automation.label(), why))
    return None


def _own_nvreg_sleep(root):
    files = []
    for d in hwplan.NVIDIA_SLEEP_DIRS:
        files += distro._conf_files(root, None, d)
    rx = re.compile(r"^\s*options\s+nvidia\b[^\n#]*\bNVreg_PreserveVideoMemoryAllocations\b.*$", re.M)
    for rel in files:
        if rel == hwplan.NVIDIA_SLEEP_MODPROBE:
            continue
        text = distro._read(distro.at(root, rel))
        if not text or hwplan.NVIDIA_SLEEP_MARK in text:
            continue
        m = rx.search(text)
        if m:
            return rel, m.group(0).strip()
    return None


def _dgpu_controls(root, h):
    """Read power/control for non-sleeping hybrid dGPUs only (never wake suspended GPUs)."""
    out = {}
    if h.get("verdict") != "hybrid":
        return out
    for d in h.get("dgpus", []):
        slot = d.get("slot")
        if not slot or d.get("power") in ("suspended", "suspending", "error"):
            continue
        val = detect.read(distro.at(root, "/sys/bus/pci/devices/%s/power/control" % slot))
        if val is not None:
            out[slot] = val
    return out


def _boot_route_plan(root, n):
    p = hwplan.route_plan(n)
    if not p["install"]:
        return p
    keys = []
    for k, v in hwplan.ROUTE_SYSCTL:
        own = distro.own_setting(
            root, distro._conf_files(root, "/etc/sysctl.conf", "/etc/sysctl.d"),
            r"^\s*%s\s*=.*$" % re.escape(k).replace(r"\.", r"[./]"),
            skip=(hwplan.SYSCTL,),
        )
        if own:
            p["notes"].append("%s: the target sets it itself (%s: %s): left alone" % (k, own[0], own[1]))
        else:
            keys.append((k, v))
    p["files"] = []
    p["after"] = []
    p["sysctl"] = {}
    if keys:
        p["files"].append((hwplan.SYSCTL, hwplan.sysctl_text(n, keys=tuple(keys), undo=UNDO), 0o644))
        p["after"].append(["sysctl", "-q", "-p", hwplan.SYSCTL])
        p["sysctl"] = dict(keys)
    if n.get("networkmanager"):
        p["files"].append((hwplan.DISPATCHER, hwplan.dispatcher_bytes(), 0o755))
    if not p["files"]:
        p["install"] = False
        p["why"] = "nothing to set: " + "; ".join(p["notes"])
    return p


def _skel_vaapi_plan(root, h):
    u = hwplan.user_plan(h)
    p = hwplan._part("skel-vaapi", "Default browser VA-API and hybrid GPU flags (%s)" % SKEL_CONFIG)
    if not u["install"]:
        p["why"] = u["why"]
        return p
    node = u["igpu"]["render"] if u["igpu"] else None
    feats = tuple(u["video"]["features"]) if u["video"] else ()
    chrome_path = SKEL_CONFIG + "/" + user.BROWSER_FLAGS
    chrome_cur = distro._read(distro.at(root, chrome_path))
    p["files"].append((chrome_path, user.flags_text(chrome_cur, node, feats).encode("utf-8"), 0o644))
    if u["igpu"]:
        el_path = SKEL_CONFIG + "/" + user.ELECTRON_FLAGS
        el_cur = distro._read(distro.at(root, el_path))
        p["files"].append((el_path, user.flags_text(el_cur, node).encode("utf-8"), 0o644))
        if not detect.is_nvidia_hybrid(h):
            env_path = SKEL_CONFIG + "/environment.d/" + user.ENV_NAME
            p["files"].append((env_path, user.env_text(u).encode("utf-8"), 0o644))
    p["install"] = True
    p["why"] = u["why"]
    p["notes"] = list(u["notes"])
    return p


def plan(root, env=None):
    is_fake = os.path.realpath(root) != "/"
    sys_env = dict(os.environ if env is None else env)
    sys_env["NFUA_SYSROOT"] = root
    h = detect.hybrid(sys_env)
    n = detect.nics(sys_env, run_ip=(lambda: None) if is_fake else None)
    bridge_now = distro._read(distro.at(root, hwplan.BRIDGE_RULE))
    dgpu_now = distro._read(distro.at(root, hwplan.DGPU_PM_RULE))
    parts = [
        hwplan.xconf_plan(h),
        hwplan.bridge_plan(h, bridge_now),
        hwplan.dgpu_pm_plan(h, _dgpu_controls(root, h), dgpu_now, undo=UNDO),
        hwplan.nvidia_sleep_plan(h, own=_own_nvreg_sleep(root), undo=UNDO),
        _boot_route_plan(root, n),
        _skel_vaapi_plan(root, h),
    ]
    return h, n, parts


def _read_record(root):
    try:
        r = json.loads(distro._read(distro.at(root, BOOT_RECORD)) or "")
        return r if isinstance(r, dict) else None
    except ValueError:
        return None


def _run_cmd(root, is_fake, argv, dry, out):
    out("  %srun: %s" % ("would " if dry else "", " ".join(argv)))
    if dry:
        return 0
    if is_fake:
        p = distro.at(root, system.COMMAND_LOG)
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(" ".join(argv) + "\n")
        except OSError:
            return 1
        return 0
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        return r.returncode
    except (OSError, subprocess.SubprocessError):
        return 127


def _set_attr(root, attr, value, dry, out):
    out("  %sset %s = %s" % ("would " if dry else "", attr, value))
    if dry:
        return True
    p = distro.at(root, attr)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(value + "\n")
        return True
    except OSError as e:
        out("  warning: could not set %s = %s (%s)" % (attr, value, e.strerror or e))
        return False


def _is_foreign(dest, cur, entry):
    if cur is None or entry:
        return False
    mark = MARK_MAP.get(dest)
    return bool(mark) and mark not in cur


def apply(root, parts, dry=False, out=print):
    is_fake = os.path.realpath(root) != "/"
    rec = _read_record(root) or {"files": {}}
    rec.setdefault("files", {})
    stamp = time.strftime("%Y%m%d-%H%M%S")
    desired = {}
    changed = False
    udev_dirty = False
    for p in parts:
        if not p["install"]:
            continue
        out("%s:" % p["id"])
        wrote = False
        for dest, data, mode in p["files"]:
            desired[dest] = True
            cur = distro._read(distro.at(root, dest), "rb")
            entry = rec["files"].get(dest) or {}
            if _is_foreign(dest, cur, entry):
                out("  %s exists (not written by nfua-hwsetup): left alone" % dest)
                continue
            if cur == data:
                out("  %s is current" % dest)
                rec["files"][dest] = dict(entry, sha=distro.sha(data), part=p["id"], mode=mode)
                continue
            backup = entry.get("backup")
            if cur is not None and distro.sha(cur) != entry.get("sha"):
                backup = os.path.join(distro.BACKUP_DIR, stamp, dest.lstrip("/"))
                out("  %scopy %s to %s" % ("would " if dry else "", dest, backup))
                if not dry:
                    distro._copy(root, dest, backup)
            out("  %swrite %s (%o)" % ("would " if dry else "", dest, mode))
            if not dry:
                distro._write(root, dest, data, mode)
                wrote = True
                changed = True
                if dest.startswith("/etc/udev/rules.d/"):
                    udev_dirty = True
            rec["files"][dest] = {"sha": distro.sha(data), "backup": backup, "part": p["id"], "mode": mode}
        for argv in p["after"]:
            if argv[:1] == ["udevadm"] and not dry:
                continue
            if wrote or dry:
                _run_cmd(root, is_fake, argv, dry, out)
        for attr, value in sorted((p.get("attrs") or {}).items()):
            cur_val = detect.read(distro.at(root, attr))
            if cur_val == value:
                continue
            _set_attr(root, attr, value, dry, out)

    # Clean up previously managed files whose part no longer applies on current hardware.
    for dest in sorted(list(rec["files"])):
        if dest in desired:
            continue
        entry = rec["files"][dest]
        cur = distro._read(distro.at(root, dest), "rb")
        if cur is None:
            if not dry:
                del rec["files"][dest]
                changed = True
            continue
        if distro.sha(cur) != entry.get("sha"):
            continue
        if entry.get("backup") and os.path.exists(distro.at(root, entry["backup"])):
            out("  %sput back %s from %s" % ("would " if dry else "", dest, entry["backup"]))
            if not dry:
                distro._copy(root, entry["backup"], dest, backup=False)
                del rec["files"][dest]
                changed = True
        else:
            out("  %sremove %s" % ("would " if dry else "", dest))
            if not dry:
                os.unlink(distro.at(root, dest))
                del rec["files"][dest]
                changed = True
        if dest.startswith("/etc/udev/rules.d/"):
            udev_dirty = True

    if udev_dirty and not dry:
        _run_cmd(root, is_fake, ["udevadm", "control", "--reload"], False, out)

    if not dry and (changed or rec["files"]):
        rec["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        distro._write(root, BOOT_RECORD, (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode(), 0o644)
    return 0


def undo(root, dry=False, out=print):
    rec = _read_record(root)
    if not rec or not rec.get("files"):
        out("install.py --boot --undo: nothing was written into %s by --boot; nothing changed" % root)
        return 0
    is_fake = os.path.realpath(root) != "/"
    left = {}
    udev_dirty = False
    for dest, e in sorted(rec.get("files", {}).items()):
        cur = distro._read(distro.at(root, dest), "rb")
        if cur is not None and distro.sha(cur) != e.get("sha"):
            out("  %s was changed since it was written: left alone" % dest)
            left[dest] = e
            continue
        if e.get("backup") and os.path.exists(distro.at(root, e["backup"])):
            out("  %sput back %s from %s" % ("would " if dry else "", dest, e["backup"]))
            if not dry:
                distro._copy(root, e["backup"], dest, backup=False)
        elif cur is not None:
            out("  %sremove %s" % ("would " if dry else "", dest))
            if not dry:
                os.unlink(distro.at(root, dest))
        if dest.startswith("/etc/udev/rules.d/"):
            udev_dirty = True
    if udev_dirty and not dry:
        _run_cmd(root, is_fake, ["udevadm", "control", "--reload"], False, out)
    if not dry:
        if left:
            distro._write(root, BOOT_RECORD, (json.dumps({"files": left}, indent=1) + "\n").encode(), 0o644)
        else:
            try:
                os.unlink(distro.at(root, BOOT_RECORD))
            except OSError:
                pass
    out("Done%s." % (" (dry run: nothing changed)" if dry else ""))
    return 0


def as_json(root, h, n, parts, refused=None):
    return {
        "root": root,
        "refused": refused,
        "graphics": h,
        "network": n,
        "parts": [{
            "id": p["id"],
            "title": p["title"],
            "install": p["install"],
            "why": p["why"],
            "notes": p["notes"],
            "warnings": p["warnings"],
            "files": [{"path": d, "mode": "%o" % m, "text": data.decode("utf-8", "replace")}
                      for d, data, m in p["files"]],
            "attrs": p.get("attrs") or {},
            "after": p.get("after") or [],
        } for p in parts],
    }


def main(root=None, dry=False, js=False, do_undo=False, env=None, out=print, euid=None):
    env = os.environ if env is None else env
    raw_root = "/" if root is None else root
    why = target_problem(raw_root)
    if why:
        if js:
            out(json.dumps({"root": raw_root, "refused": "install.py --boot: " + why}, indent=1))
        else:
            out("install.py --boot: " + why)
        return 2
    real = os.path.realpath(raw_root)
    if do_undo:
        if not dry:
            why = write_problem(real, env, euid=euid)
            if why:
                out(why)
                return 2
        try:
            return undo(real, dry, out)
        except OSError as e:
            out("install.py --boot --undo: could not update %s: %s" % (real, e.strerror or e))
            return 1
    h, n, parts = plan(real, env)
    if js:
        out(json.dumps(as_json(real, h, n, parts), indent=1, default=str))
        return 0
    for line in system.detected(h, n):
        out(line)
    out("")
    for p in parts:
        system.show_part(p, out)
    rec = _read_record(real) or {}
    if not any(p["install"] for p in parts) and not rec.get("files"):
        out("\nNothing to apply under %s." % real)
        return 0
    if not dry:
        why = write_problem(real, env, euid=euid)
        if why:
            out(why)
            return 2
    out("\nApplying%s under %s:" % (" (dry run: nothing changes)" if dry else "", real))
    try:
        return apply(real, parts, dry, out)
    except OSError as e:
        out("install.py --boot: could not write under %s: %s" % (real, e.strerror or e))
        return 1
