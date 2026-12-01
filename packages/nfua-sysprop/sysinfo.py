"""What the tabs read (no Qt): the computer name, the workgroup, the swap areas, the accounts'
profiles, the backups, the visual-effect switches that really exist. Every outside program is
found through tool() so tests can put stand-ins first ($NFUA_SYSPROP_TOOLS_DIR)."""

import json
import os
import pwd
import re
import shutil
import subprocess
import time

import sysbus
from sysbus import sp

USEC = 1000000
BACKUP_FIELDS = ("title", "timer", "service", "user", "icon", "what", "where", "restore", "size_path", "size_hint",
                 "run_note")


def backups_file():
    """The user's own list of backup timers shown on System Protection (untracked, per PC):
    ~/.config/nfua/sysprop/backups.json, a JSON list of objects with "title", "timer",
    "service" (unit names), "user" (true = user unit), and optional "icon" (drive | cloud), "what",
    "where", "restore", "size_path" (folder whose size Configure counts), "size_hint" (text shown
    instead of a size) and "run_note" (what Create runs, for system units' warning)."""
    from nfua_common import paths
    return paths.config_dir("sysprop", "backups.json")


def backups():
    """The configured backups (empty when there is no file or it is not valid)."""
    try:
        data = json.loads(read(backups_file()) or "[]")
    except ValueError:
        return []
    out = []
    for i, b in enumerate(data if isinstance(data, list) else []):
        if not isinstance(b, dict) or not all(isinstance(b.get(k), str) and b.get(k) for k in ("title", "timer",
                                                                                               "service")):
            continue
        r = {k: b.get(k) for k in BACKUP_FIELDS}
        r["key"] = "backup%d" % i
        r["user"] = bool(b.get("user"))
        r["icon"] = b.get("icon") if b.get("icon") in ("drive", "cloud") else "drive"
        for k in ("what", "where", "restore", "size_hint", "run_note"):
            r[k] = r[k] if isinstance(r[k], str) else ""
        r["size_path"] = os.path.expanduser(r["size_path"]) if isinstance(r["size_path"], str) and r["size_path"] \
            else None
        out.append(r)
    return out


def tool_names(name):
    """NAME, then its old command names while the shell's transition table has them (a shell
    app's new name first); a plain program (xfconf-query) is just itself."""
    try:
        from nfua_common import apps
        return apps.names(name, "command")
    except ImportError:
        return [name]


def tool(name):
    """A program by name: $NFUA_SYSPROP_TOOLS_DIR first (tests, new name first), else
    nfua_common.apps.command (PATH and ~/.local/bin, new name first, old ones as its fallback).
    Inside a test harness without $NFUA_SYSPROP_TOOLS_DIR nothing is found: a test never starts a real program (xfce4-session-logout, nfua-fonts, xfconf-query, ...)."""
    from nfua_common import paths
    d = paths.test_env("NFUA_SYSPROP_TOOLS_DIR")
    names = tool_names(name)
    if d:
        for n in names:
            p = os.path.join(d, n)
            if os.access(p, os.X_OK):
                return p
        return None
    if sysbus.in_harness():
        return None
    try:
        from nfua_common import apps
        return apps.command(name)            # new name first, old ones only as its fallback
    except ImportError:
        p = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "bin", name)
        return p if os.access(p, os.X_OK) else shutil.which(name)


def run(argv, timeout=10):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


# --------------------------------------------------------------------------- computer name
def computer():
    static = read(sysbus.real_path("/etc/hostname")).strip()
    kernel = read(sysbus.real_path("/proc/sys/kernel/hostname")).strip()
    hosts = read(sysbus.real_path("/etc/hosts"))
    try:
        journal = json.loads(read(sysbus.state_file("hostname.json")) or "{}")
    except ValueError:
        journal = {}
    old = journal.get("old") or ""
    names = sp.hosts_names(hosts)
    return {"static": static or kernel, "kernel": kernel, "pending": bool(static) and static != kernel,
            "workgroup": workgroup(), "hosts_names": names,
            "tidy": bool(old) and old != static and kernel == static and old in names,
            "old": old, "base": sp.sha256_bytes((sp.sha256_file(sysbus.real_path("/etc/hostname")) +
                                                 sp.sha256_file(sysbus.real_path("/etc/hosts"))).encode())}


def workgroup():
    """[global] workgroup of /etc/samba/smb.conf (Samba's default WORKGROUP when not set)."""
    text = read(sysbus.real_path("/etc/samba/smb.conf"))
    if not text:
        return None
    section = ""
    for line in text.splitlines():
        s = line.strip()
        if not s or s[0] in "#;":
            continue
        m = re.match(r"^\[(.+)\]$", s)
        if m:
            section = m.group(1).strip().lower()
            continue
        if section == "global":
            m = re.match(r"^workgroup\s*=\s*(.*)$", s, re.I)
            if m:
                return m.group(1).strip()
    return "WORKGROUP"


def pretty(hn=None):
    try:
        return (hn or sysbus.Hostnamed()).pretty(), None
    except sysbus.ServiceError as e:
        info = read(sysbus.real_path("/etc/machine-info"))
        m = re.search(r'^PRETTY_HOSTNAME=(.*)$', info, re.M)
        return (m.group(1).strip().strip('"') if m else ""), e.kind


def mitigations():
    """Current Boot vs Next Boot CPU security mitigations state + hardware vulnerability readout."""
    from sysbus import sp
    paths = sp.Paths(
        default_grub=sysbus.real_path("/etc/default/grub"),
        default_grub_d=sysbus.real_path("/etc/default/grub.d"),
        grub_cfg=sysbus.real_path("/boot/grub/grub.cfg"),
        proc_cmdline=sysbus.real_path("/proc/cmdline"),
        cpu_vulnerabilities=sysbus.real_path("/sys/devices/system/cpu/vulnerabilities"),
    )
    try:
        st = sysbus.Helper().mitigations()
        st["helper_installed"] = True
        st["read_only"] = sysbus.gate() is not None
        st["gate"] = sysbus.gate()
        return st
    except sysbus.ServiceError as e:
        st = sp.read_mitigations_state(paths)
        st["helper_installed"] = sysbus.Helper().installed()
        st["helper_error"] = "%s: %s" % (e.kind, e.message)
        st["read_only"] = True
        st["gate"] = sysbus.gate() or sysbus.INSTALL_HINT
        return st


# --------------------------------------------------------------------------- swap
def swaps():
    rows = []
    text = read("/proc/swaps")
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) < 5:
            continue
        name, kind, size_kb, used_kb, prio = f[0], f[1], int(f[2]), int(f[3]), int(f[4])
        row = {"name": name, "type": kind, "size": size_kb * 1024, "used": used_kb * 1024, "priority": prio}
        if name.startswith("/dev/zram"):
            dev = os.path.basename(name)
            alg = read("/sys/block/%s/comp_algorithm" % dev)
            m = re.search(r"\[(\w+)\]", alg)
            row.update(kind="zram", label="Compressed swap in RAM (%s)" % dev,
                       detail="zram, %s, set in /etc/systemd/zram-generator.conf" % (m.group(1) if m else "?"))
        else:
            row.update(kind="file" if kind == "file" else "partition",
                       label="%s on the system drive" % name if kind == "file" else name,
                       detail="/etc/fstab")
        rows.append(row)
    sysctl = {k: read("/proc/sys/vm/%s" % k).strip() for k in ("swappiness", "page-cluster")}
    return {"areas": rows, "total": sum(r["size"] for r in rows), "sysctl": sysctl,
            "ram": _mem_total()}


def _mem_total():
    m = re.search(r"^MemTotal:\s+(\d+) kB", read("/proc/meminfo"), re.M)
    return int(m.group(1)) * 1024 if m else 0


# --------------------------------------------------------------------------- profiles
def profiles():
    out = []
    me = os.getuid()
    for p in pwd.getpwall():
        if p.pw_uid < 1000 or p.pw_uid >= 60000 or not p.pw_dir.startswith("/home/"):
            continue
        try:
            mod = os.stat(p.pw_dir).st_mtime
        except OSError:
            mod = None
        out.append({"name": p.pw_name, "uid": p.pw_uid, "home": p.pw_dir, "modified": mod, "size": None,
                    "current": p.pw_uid == me, "type": "Local", "status": "Local"})
    return out


def du(path, timeout=300):
    """Bytes under `path` on its own filesystem (du -sxb), or None."""
    rc, out, _err = run(["du", "-sxb", "--", path], timeout=timeout)
    try:
        return int(out.split()[0])
    except (IndexError, ValueError):
        return None


# --------------------------------------------------------------------------- backups
def backup_rows():
    rows = []
    for b in backups():
        r = dict(b)
        try:
            sd = sysbus.Systemd(user=b["user"])
            t = sd.props(b["timer"], ("Unit", "Timer"))
            s = sd.props(b["service"], ("Unit", "Service"))
            r.update(installed=t.get("LoadState") == "loaded", on=t.get("ActiveState") == "active",
                     enabled=t.get("UnitFileState"), next=_t(t.get("NextElapseUSecRealtime")),
                     last_trigger=_t(t.get("LastTriggerUSec")), running=s.get("ActiveState") in ("activating", "active"),
                     result=s.get("Result"), last_start=_t(s.get("ExecMainStartTimestamp")),
                     last_end=_t(s.get("ExecMainExitTimestamp")), error=None)
        except sysbus.ServiceError as e:
            r.update(installed=None, on=None, error="%s: %s" % (e.kind, e.message))
        rows.append(r)
    return rows


def _t(us):
    return us / USEC if us else None


# --------------------------------------------------------------------------- visual effects
def xfconf_get(channel, prop):
    q = tool("xfconf-query")
    if not q:
        return None
    rc, out, _ = run([q, "-c", channel, "-p", prop])
    return out.strip() if rc == 0 else None


def xfconf_set(channel, prop, value):
    q = tool("xfconf-query")
    if not q:
        raise OSError("xfconf-query is not installed")
    rc, _out, err = run([q, "-c", channel, "-p", prop, "-s", value])
    if rc != 0:
        raise OSError(err.strip() or "xfconf-query failed")


def desktop_config():
    """The Desktop's settings file: ~/.config/nfua/desktop/config.json once that folder exists,
    else the one in its old settings folder (until the Desktop's own move)."""
    from nfua_common import apps, legacy, paths
    new = paths.config_dir("desktop", "config.json")
    if os.path.isdir(os.path.dirname(new)):
        return new
    base = legacy.xdg_base("config")
    for n in apps.names("nfua-desktop", "folder")[1:]:
        p = os.path.join(base, n, "config.json")
        if os.path.isdir(os.path.dirname(p)):
            return p
    return new


def effects():
    """The Visual Effects boxes that map onto a real switch, with their state now (None = not readable)."""
    out = {}
    bm, br = xfconf_get("xfwm4", "/general/box_move"), xfconf_get("xfwm4", "/general/box_resize")
    out["drag_contents"] = None if bm is None else (bm == "false" and br != "true")
    f = tool("nfua-fonts")
    if f:
        rc, o, _ = run([f, "--status"])
        try:
            out["font_smoothing"] = json.loads(o)["setting"]["smoothing"] == "on"
        except (ValueError, KeyError, TypeError):
            out["font_smoothing"] = None
    else:
        out["font_smoothing"] = None
    dc = desktop_config()
    if tool("nfua-desktop") or os.path.exists(dc):
        try:
            d = json.loads(read(dc) or "{}")
        except ValueError:
            d = {}
        out["icon_shadows"] = bool((d.get("label") or {}).get("shadow", True))
        out["thumbnails"] = bool(d.get("thumbnails", True))
    else:
        out["icon_shadows"] = out["thumbnails"] = None
    return out


def set_effects(changes):
    """Apply {key: bool} through each owner's own way. Returns [(key, error or None)]."""
    done = []
    for k, v in changes.items():
        try:
            if k == "drag_contents":
                xfconf_set("xfwm4", "/general/box_move", "false" if v else "true")
                xfconf_set("xfwm4", "/general/box_resize", "false" if v else "true")
            elif k == "font_smoothing":
                f = tool("nfua-fonts")
                if not f:
                    raise OSError("nfua-fonts is not installed")
                rc, _o, err = run([f, "--smoothing", "on" if v else "off"], timeout=30)
                if rc != 0:
                    raise OSError(err.strip() or "nfua-fonts failed")
            elif k in ("icon_shadows", "thumbnails"):
                from nfua_common import config
                change = {"label.shadow": bool(v)} if k == "icon_shadows" else {"thumbnails": bool(v)}
                config.merge_write(desktop_config(), change)
            done.append((k, None))
        except Exception as e:
            done.append((k, str(e)))
    return done


def now():
    return time.time()


# --------------------------------------------------------------------------- remote access & game streaming
SUNSHINE_FLATPAK = "dev.lizardbyte.app.Sunshine"
MOONLIGHT_FLATPAK = "com.moonlight_stream.Moonlight"
SUNSHINE_UNIT = "sunshine.service"
SUNSHINE_AUTOSTART = "nfua-sunshine.desktop"
SUNSHINE_WEBUI_URL = "https://localhost:47990"
SUNSHINE_FIREWALL_PORTS = "any/47984,47989,47998-48000,48010"


def flatpak_apps():
    """(flatpak_cmd_or_None, set_of_installed_app_ids) via sysinfo.tool('flatpak')."""
    fp = tool("flatpak")
    if not fp:
        return None, set()
    rc, out, _err = run([fp, "list", "--app", "--columns=application"], timeout=6)
    if rc != 0:
        return fp, set()
    ids = set()
    for line in out.splitlines():
        app_id = line.strip().split("\t")[0].strip()
        if app_id and app_id != "Application ID":
            ids.add(app_id)
    return fp, ids


def _proc_running(names, arg_substrs=()):
    """True if this user has a live process matching NAMES or ARG_SUBSTRS (outside test harness)."""
    if sysbus.in_harness():
        return False
    uid = os.getuid()
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        base = "/proc/" + pid
        try:
            if os.stat(base).st_uid != uid:
                continue
            with open(base + "/comm", "r", encoding="utf-8", errors="replace") as f:
                comm = f.read().strip()
            if comm in names:
                return True
            if arg_substrs:
                with open(base + "/cmdline", "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
                if any(s in cmd for s in arg_substrs):
                    return True
        except OSError:
            continue
    return False


def sunshine_autostart_path():
    from nfua_common import legacy, paths
    return paths.guard(os.path.join(legacy.xdg_base("config"), "autostart", SUNSHINE_AUTOSTART))


def set_sunshine_autostart_desktop(enabled, exec_line):
    p = sunshine_autostart_path()
    if not enabled:
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Sunshine\n"
        "Comment=Game and desktop streaming host\n"
        "Exec=%s\n"
        "Terminal=false\n"
        "X-NFUA-Managed=nfua-sysprop\n"
    ) % exec_line
    tmp = p + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, p)


def _unit_state(sd, names):
    for u in names:
        try:
            p = sd.props(u, ("Unit",))
        except sysbus.ServiceError as e:
            if e.kind == "Refused":
                return {"unit": u, "loaded": False, "active": "", "file_state": "", "error": e.message}
            continue
        if p.get("LoadState") == "loaded":
            return {"unit": u, "loaded": True, "active": p.get("ActiveState") or "",
                    "sub": p.get("SubState") or "", "file_state": p.get("UnitFileState") or "", "error": None}
    return {"unit": names[0], "loaded": False, "active": "", "sub": "", "file_state": "", "error": None}


def _sys_bin_exists(path):
    if sysbus.in_harness() and not sysbus.stand_in():
        return False
    return os.path.exists(sysbus.real_path(path))


def remote():
    """Remote desktop & game streaming state (Sunshine host, Moonlight client, OpenSSH, xrdp)."""
    fp_cmd, fp_apps = flatpak_apps()
    # Sunshine
    sun_bin = tool("sunshine")
    sun_fp = SUNSHINE_FLATPAK in fp_apps
    u_sd = sysbus.Systemd(user=True)
    sun_u = _unit_state(u_sd, (SUNSHINE_UNIT,))
    sun_loaded = sun_u["loaded"]
    sun_installed = bool(sun_fp or sun_bin or sun_loaded)
    sun_source = "flatpak" if sun_fp else ("native" if sun_bin else ("unit" if sun_loaded else None))
    sun_running = sun_u["active"] in ("active", "activating")
    if sun_installed and not sun_running:
        sun_running = _proc_running(("sunshine",), (SUNSHINE_FLATPAK,))
    sun_fstate = sun_u["file_state"]
    if sun_loaded and sun_fstate not in ("", "transient", "not-found", "static", "indirect"):
        sun_auto_mode = "systemd"
        sun_auto = sun_fstate in ("enabled", "enabled-runtime")
    elif sun_installed:
        sun_auto_mode = "desktop"
        try:
            sun_auto = os.path.isfile(sunshine_autostart_path())
        except Exception:
            sun_auto = False
    else:
        sun_auto_mode = None
        sun_auto = False
    sun_launch = ([sun_bin] if sun_bin else
                  ([fp_cmd, "run", SUNSHINE_FLATPAK] if sun_fp and fp_cmd else None))
    # Moonlight
    moon_bin = tool("moonlight") or tool("moonlight-qt")
    moon_fp = MOONLIGHT_FLATPAK in fp_apps
    moon_installed = bool(moon_fp or moon_bin)
    moon_source = "native" if moon_bin else ("flatpak" if moon_fp else None)
    moon_launch = ([moon_bin] if moon_bin else
                   ([fp_cmd, "run", MOONLIGHT_FLATPAK] if moon_fp and fp_cmd else None))
    # Classic SSH / xrdp (read-only)
    s_sd = sysbus.Systemd(user=False)
    ssh_u = _unit_state(s_sd, ("ssh.service", "sshd.service"))
    ssh_sock = _unit_state(s_sd, ("ssh.socket",))
    ssh_installed = bool(ssh_u["loaded"] or ssh_sock["loaded"] or _sys_bin_exists("/usr/sbin/sshd"))
    if ssh_u["active"] in ("active", "activating"):
        ssh_state = "running"
    elif ssh_sock["active"] in ("active", "activating"):
        ssh_state = "listening"
    elif ssh_installed:
        ssh_state = "stopped"
    else:
        ssh_state = "not_installed"
    ssh_unit = ssh_u["unit"] if ssh_u["loaded"] else (ssh_sock["unit"] if ssh_sock["loaded"] else "ssh.service")
    xrdp_u = _unit_state(s_sd, ("xrdp.service",))
    xrdp_installed = bool(xrdp_u["loaded"] or _sys_bin_exists("/usr/sbin/xrdp"))
    if xrdp_u["active"] in ("active", "activating"):
        xrdp_state = "running"
    elif xrdp_installed:
        xrdp_state = "stopped"
    else:
        xrdp_state = "not_installed"
    return {
        "sunshine": {
            "installed": sun_installed, "source": sun_source, "flatpak": sun_fp,
            "binary": sun_bin, "unit": SUNSHINE_UNIT, "unit_loaded": sun_loaded,
            "active_state": sun_u["active"], "unit_file_state": sun_fstate,
            "running": sun_running, "autostart": sun_auto, "autostart_mode": sun_auto_mode,
            "launch_argv": sun_launch, "webui_url": SUNSHINE_WEBUI_URL,
        },
        "moonlight": {
            "installed": moon_installed, "source": moon_source, "flatpak": moon_fp,
            "binary": moon_bin, "launch_argv": moon_launch,
        },
        "ssh": {
            "installed": ssh_installed, "state": ssh_state, "unit": ssh_unit,
        },
        "xrdp": {
            "installed": xrdp_installed, "state": xrdp_state, "unit": "xrdp.service",
        },
        "tools": {
            "installer": bool(tool("nfua-install")),
            "firewall": bool(tool("nfua-firewall")),
            "services": bool(tool("nfua-services")),
            "xdg_open": bool(tool("xdg-open")),
        },
    }
