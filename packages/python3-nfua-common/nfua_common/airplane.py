"""Airplane mode (0.2.34): ONE implementation for every shell app (Action Center tile, taskbar flyout,
Network Settings), so the three always agree.

    from nfua_common import airplane
    airplane.state()             # True (on) / False (off) / None (this PC lists no radios)
    airplane.on()                # every radio off; what was on is remembered
    airplane.off()               # back AS THEY WERE: only the radios that were on come back on
    airplane.radios()            # [{"idx", "type", "name", "soft", "hard"}] from /sys/class/rfkill (read only)
    airplane.snapshot_path()     # ~/.local/share/nfua/shell/airplane.json
    airplane.kernel_handles_key() # the kernel toggles the radios on the airplane key itself (0.2.37)

On:  the radios' state is saved first (the snapshot: every kernel radio's soft block by index / type /
     name, NetworkManager's Wi-Fi and mobile broadband switches, BlueZ's adapter power when rfkill could
     not be used), then `rfkill block all` (no root needed where /dev/rfkill belongs to the seat) AND
     NetworkManager's switches off (`nmcli radio all off` by default), so NetworkManager agrees and does
     not unblock Wi-Fi again. When rfkill does not work: NetworkManager's switches, plus the caller's
     BlueZ hook (`bluez=`) for Bluetooth.
Off: with a snapshot, only what was on before comes back on (a radio that was off stays off; a radio
     whose index changed while airplane mode was on, e.g. a replugged adapter, is found by type + name,
     else by type), NetworkManager's switches that were on are turned on, BlueZ power comes back when
     the hook turned it off; the snapshot is then removed. Without a snapshot (airplane mode was turned
     on elsewhere): every radio and both switches come back on.
State: with kernel radios, on = every radio soft-blocked. Without any (a desktop with neither Wi-Fi nor
     Bluetooth): NetworkManager's switches when the caller passes `nm=` (both off = on), else None.

One snapshot for the whole shell: `snapshot_path()` = paths.shell_file("airplane.json", "data"), i.e.
~/.local/share/nfua/shell/airplane.json, so airplane mode turned on in one app is turned off in another
with the same memory. The Action Center's own file of 0.2.33 and before
(~/.local/share/nfua/actioncenter/airplane.json) is MOVED there once, by the first on() / off() /
adopt() that finds it (an older copy next to a newer shared one is removed: the shared one is current).

Injection points (tests, and apps with their own plumbing), on every call:
    sysfs=     the /sys folder (default: hw.path("/sys"), i.e. $NFUA_SYSROOT/sys in tests, else /sys)
    run=       run(argv, timeout) -> (returncode, stdout); default `default_run` (below)
    nm=        NetworkManager's switches: an object with get(kind) -> "enabled" | "disabled" | None,
               set(kind, on) and all(on) (kind "wifi" / "wwan"); default `Nmcli(run)`. Network Settings
               passes its own D-Bus client this way (its gate, polkit and the test bus stay in charge).
               Exceptions raised by nm.set / nm.all reach the caller (after the snapshot is saved).
    bluez=     bluez(on) -> what the adapter power was (True / False), None without an adapter or when
               refused; used only when rfkill does not work. Default: none (Bluetooth is left alone).
    data_dir=  the folder of the snapshot (default: the shell's data folder above)
    old=       a path (or list) of an app's older snapshot to adopt; default: the Action Center's

Safety: inside a test harness (paths.in_test()) `default_run` never starts a program from the system's
folders (/usr, /bin, /sbin, /lib*, /opt, /snap) or the account's ~/.local/bin: only stand-ins on a test
PATH run, so no test can switch the real radios. Standard library only; no Qt, no D-Bus.
"""
import json
import os
import shutil
import struct
import subprocess
import time

FILE = "airplane.json"
VERSION = 1                                     # the snapshot's "v"
KINDS = ("wifi", "wwan")                        # NetworkManager's radio switches this module touches
SYSTEM_DIRS = ("/usr/", "/bin/", "/sbin/", "/lib/", "/lib32/", "/lib64/", "/libx32/", "/opt/", "/snap/")
EXTRA_TOOL_DIRS = ("/usr/sbin", "/sbin")        # tools like rfkill live in sbin; users may lack it on PATH
RFKILL_TYPE_ALL = 0
RFKILL_OP_CHANGE = 2
RFKILL_OP_CHANGE_ALL = 3


# ------------------------------------------------------------------------------ plumbing
def _system_tool(exe):
    """True when EXE (a full path) is a real program of this system, not a test's stand-in."""
    real = os.path.realpath(exe)
    if real.startswith(SYSTEM_DIRS):
        return True
    try:
        import pwd
        home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)   # home-scan: ok (refusing the real ~/.local/bin in tests)
    except (KeyError, OSError):
        return False
    return real.startswith(os.path.join(home, ".local", "bin") + os.sep)


def _find_tool(name, include_sbin=True):
    """Find NAME on PATH, or in standard sbin directories when omitted from user PATH."""
    exe = shutil.which(name)
    if exe or os.sep in name or not include_sbin:
        return exe
    for d in EXTRA_TOOL_DIRS:
        cand = os.path.join(d, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def default_run(argv, timeout=5.0):
    """Run ARGV (no shell, stdin closed): (returncode, stdout). 127 = not on PATH, 126 = refused inside a
    test harness (a real system program), -1 = could not run / timed out."""
    from nfua_common import paths
    in_test = paths.in_test()
    exe = _find_tool(argv[0], include_sbin=not in_test)
    if not exe:
        return 127, ""
    if in_test and _system_tool(exe):
        return 126, ""
    try:
        r = subprocess.run([exe] + [str(a) for a in argv[1:]], capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return -1, ""
    return r.returncode, r.stdout


def _dev_rfkill(op, soft, idx=0, dev_rfkill=None):
    """Pure-Python /dev/rfkill write fallback when the `rfkill` binary is absent.
    Refuses real /dev/rfkill inside a test harness unless an explicit test path is passed."""
    from nfua_common import paths
    if dev_rfkill == "":
        return False
    if dev_rfkill is None and paths.in_test():
        return False
    target = dev_rfkill if dev_rfkill is not None else "/dev/rfkill"
    try:
        pkt = struct.pack("=IBBBB", int(idx), RFKILL_TYPE_ALL, int(op), 1 if soft else 0, 0)
    except (ValueError, OverflowError, struct.error):
        return False
    try:
        flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_CLOEXEC", 0)
        fd = os.open(target, flags)
    except OSError:
        return False
    try:
        written = os.write(fd, pkt)
        return written == len(pkt)
    except OSError:
        return False
    finally:
        os.close(fd)


class Nmcli:
    """NetworkManager's radio switches through `nmcli` (the default `nm=`)."""

    def __init__(self, run=None):
        self.run = run or default_run

    def get(self, kind):
        rc, out = self.run(["nmcli", "-t", "radio", kind], 2)
        out = (out or "").strip()
        return out if rc == 0 and out in ("enabled", "disabled") else None

    def set(self, kind, on):
        return self.run(["nmcli", "radio", kind, "on" if on else "off"], 5)[0] == 0

    def all(self, on):
        return self.run(["nmcli", "radio", "all", "on" if on else "off"], 5)[0] == 0


def sysfs_root(sysfs=None):
    if sysfs:
        return sysfs
    from nfua_common import hw
    return hw.path("/sys")


def snapshot_path(data_dir=None):
    """Where the snapshot lives: DATA_DIR/airplane.json, default ~/.local/share/nfua/shell/airplane.json."""
    if data_dir:
        return os.path.join(data_dir, FILE)
    from nfua_common import paths
    return paths.shell_file(FILE, "data")


def old_paths():
    """Older per-app snapshots adopted once (the Action Center's, 0.2.33 and before)."""
    from nfua_common import paths
    return [paths.data_dir("actioncenter", FILE)]


# ------------------------------------------------------------------------------ reading
def radios(sysfs=None):
    """[{"idx", "type", "name", "soft", "hard"}] of the kernel's radios, by index (sysfs, read only)."""
    base = os.path.join(sysfs_root(sysfs), "class", "rfkill")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    out = []
    for n in names:
        idx = n[6:] if n.startswith("rfkill") else ""
        d = os.path.join(base, n)

        def rd(name):
            try:
                with open(os.path.join(d, name)) as f:
                    return f.read().strip()
            except OSError:
                return ""
        soft = rd("soft")
        if not idx.isdigit() or soft not in ("0", "1"):
            continue
        out.append({"idx": int(idx), "type": rd("type"), "name": rd("name"), "soft": soft == "1",
                    "hard": rd("hard") == "1"})
    out.sort(key=lambda r: r["idx"])
    return out


def state(sysfs=None, nm=None):
    """True = airplane mode on, False = off, None = unknown (no kernel radios, and no `nm` given or it
    does not answer)."""
    soft = [r["soft"] for r in radios(sysfs)]
    if soft:
        return all(soft)
    if nm is None:
        return None
    got = [nm.get(k) for k in KINDS]
    if all(g is None for g in got):
        return None
    return not any(g == "enabled" for g in got)


def load(data_dir=None):
    """The saved snapshot (a dict) or None."""
    try:
        with open(snapshot_path(data_dir)) as f:
            snap = json.load(f)
        return snap if isinstance(snap, dict) else None
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------------------ the snapshot file
def _save(snap, data_dir=None):
    p = snapshot_path(data_dir)
    try:
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        tmp = "%s.%d.tmp" % (p, os.getpid())
        with open(tmp, "w") as f:
            json.dump(snap, f)
        os.replace(tmp, p)
        return p
    except OSError:
        return None


def _forget(data_dir=None):
    try:
        os.unlink(snapshot_path(data_dir))
    except OSError:
        pass


def adopt(old=None, data_dir=None):
    """Move an older per-app snapshot to the shared place once. OLD: a path or a list; default
    `old_paths()` (only when DATA_DIR is not given). Returns the path that was moved, else None. An old
    file next to an existing shared one is removed (the shared one is the current state)."""
    if old is None:
        olds = old_paths() if data_dir is None else []
    else:
        olds = [old] if isinstance(old, str) else list(old)
    new = snapshot_path(data_dir)
    moved = None
    for o in olds:
        if not o or not os.path.isfile(o) or os.path.realpath(o) == os.path.realpath(new):
            continue
        try:
            if os.path.exists(new):
                os.unlink(o)
                continue
            os.makedirs(os.path.dirname(new), mode=0o700, exist_ok=True)
            try:
                os.replace(o, new)
            except OSError:                      # another file system: copy, then remove the old one
                shutil.copy2(o, new + ".tmp")
                os.replace(new + ".tmp", new)
                os.unlink(o)
            moved = o
        except OSError:
            pass
    return moved


# ------------------------------------------------------------------------------ on / off
def on(sysfs=None, run=None, nm=None, bluez=None, data_dir=None, old=None, dev_rfkill=None):
    """Airplane mode on. Returns {"on": state after, "rfkill": True when `rfkill block all` worked,
    "nm": True when NetworkManager's switches went off, "bluez": what BlueZ's power was when the hook
    was used (else None), "snapshot": the saved file or None (could not be written)}."""
    run = run or default_run
    nm = nm if nm is not None else Nmcli(run)
    adopt(old, data_dir)
    snap = {"v": VERSION, "time": int(time.time()), "rfkill": radios(sysfs),
            "nm": {k: nm.get(k) for k in KINDS}, "bluez": None}
    rc = run(["rfkill", "block", "all"], 5)[0]
    ok = rc == 0 or (rc == 127 and _dev_rfkill(RFKILL_OP_CHANGE_ALL, True, dev_rfkill=dev_rfkill))
    if not ok and bluez is not None:              # no rfkill: Bluetooth through BlueZ, if there is one
        snap["bluez"] = bluez(False)
    snap["rfkill_ok"] = ok
    saved = _save(snap, data_dir)
    done = bool(nm.all(False))
    return {"on": state(sysfs), "rfkill": ok, "nm": done, "bluez": snap["bluez"], "snapshot": saved}


def off(sysfs=None, run=None, nm=None, bluez=None, data_dir=None, old=None, dev_rfkill=None):
    """Airplane mode off. Returns {"on": state after, "from": "snapshot" | "all" (no snapshot: everything
    back on), "unblocked": [kernel radio indexes turned back on], "nm": [switches turned on ("wifi",
    "wwan")], "bluez": True when BlueZ's power was turned back on}."""
    run = run or default_run
    nm = nm if nm is not None else Nmcli(run)
    adopt(old, data_dir)
    snap = load(data_dir)
    if not snap:                                  # turned on elsewhere: everything back on
        rc = run(["rfkill", "unblock", "all"], 5)[0]
        ok = rc == 0 or (rc == 127 and _dev_rfkill(RFKILL_OP_CHANGE_ALL, False, dev_rfkill=dev_rfkill))
        nm.all(True)
        _forget(data_dir)
        return {"on": state(sysfs), "from": "all", "unblocked": [r["idx"] for r in radios(sysfs)] if ok else [],
                "nm": list(KINDS), "bluez": False}
    before = snap.get("rfkill") or []
    now = {r["idx"]: r for r in radios(sysfs)}
    unblocked = []
    for r in before:
        if not isinstance(r, dict) or r.get("soft"):
            continue                              # it was off before airplane mode: stays off
        cur = now.get(r.get("idx"))
        if cur and (cur["type"], cur["name"]) == (r.get("type"), r.get("name")):
            targets = [cur]
        else:                                     # the index changed (replugged): by name, else by type
            same = [c for c in now.values() if (c["type"], c["name"]) == (r.get("type"), r.get("name"))]
            targets = same or [c for c in now.values() if c["type"] == r.get("type")]
        for c in targets:
            if c["idx"] in unblocked:
                continue
            rc = run(["rfkill", "unblock", str(c["idx"])], 5)[0]
            if rc == 0 or (rc == 127 and _dev_rfkill(RFKILL_OP_CHANGE, False, idx=c["idx"], dev_rfkill=dev_rfkill)):
                unblocked.append(c["idx"])
    sw = snap.get("nm") or {}
    turned = []
    for kind in KINDS:
        if sw.get(kind) == "enabled":             # NetworkManager's switch was on: on again
            nm.set(kind, True)
            turned.append(kind)
    bz = False
    if snap.get("bluez") is True and bluez is not None:
        bluez(True)
        bz = True
    _forget(data_dir)
    return {"on": state(sysfs), "from": "snapshot", "unblocked": unblocked, "nm": turned, "bluez": bz}


def set_mode(want, **kw):
    """on(**kw) when WANT is true, else off(**kw)."""
    return on(**kw) if want else off(**kw)


if __name__ == "__main__":                        # read only: python3 -m nfua_common.airplane
    print(json.dumps({"on": state(nm=Nmcli()), "radios": radios(), "snapshot": snapshot_path(),
                      "saved": load()}, indent=1))


# ------------------------------------------------------------------------------ the airplane mode key (0.2.37)
def handlers_path():
    """/proc/bus/input/handlers (under $NFUA_SYSROOT in tests)."""
    from nfua_common import hw
    return hw.path("/proc/bus/input/handlers")


def kernel_handles_key(path=None):
    """True when the kernel's own rfkill input handler is registered: it toggles every radio's soft
    block on KEY_RFKILL (the laptop's airplane mode key, X keysym XF86RFKill) by itself, before X has
    delivered the key, so an app must then only SHOW the new state (a second toggle would undo it).
    Kernels built with CONFIG_RFKILL_INPUT register it as "Name=rfkill" in /proc/bus/input/handlers.
    False when it is not listed or the file cannot be read. PATH: a stand-in handlers file (tests).
    Moved in from the volume / brightness indicator (radios.py kernel_handles)."""
    try:
        with open(path or handlers_path(), errors="replace") as f:
            return any(line.split("Name=", 1)[-1].split()[:1] == ["rfkill"]
                       for line in f if "Name=" in line)
    except OSError:
        return False

