"""NTFS volumes left by another OS: their state, the texts the window and the Explorer show, the driver.

    state(volume, source)     {"state": hibernated | unclean | dirty | clean | mounted | unknown,
                               "read_only": bool, "message", "how_to", "repair", ...}
    explorer_hook(lay, X)     the JSON `nfua-diskmgmt --ntfs-state X --json` prints (Explorer)
    driver_info()             {"driver": "ntfs3" | "ntfs-3g", "ntfs3g": installed?, "base": sha}
    set_driver(driver, base)  through the root helper (polkit asks for the password)

Where the facts come from (no Qt, never a write):
    an UNMOUNTED volume    the root helper io.github.nfuaos.DiskMgmt1 ProbeNtfs (reads the NTFS
                           headers read-only; no password for the active user). No helper = state
                           "unknown" and Mount behaves exactly as before.
    a MOUNTED volume       <mount>/hiberfil.sys's first bytes, and the mount's ro / rw from
                           /proc/self/mountinfo (no root at all)
Tests: $NFUA_DISKMGMT_HELPER_BUS = the private bus where the test runs the real helper code on
image files; $NFUA_DISKMGMT_MOUNT_OPTIONS / $NFUA_DISKMGMT_MOUNTINFO_FILE / $NFUA_DISKMGMT_NTFS3G.
"""

import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "service"))
import dmservice  # noqa: E402  (the reader's rules, the helper's names)

import udisks  # noqa: E402
from nfua_common import paths  # noqa: E402

NTFS_TYPES = ("ntfs", "ntfs3")
READ_ONLY_STATES = ("hibernated", "unclean")
SYSTEM_SOCKETS = udisks.SYSTEM_SOCKETS
HELPER_TIMEOUT_MS = 15000

# ------------------------------------------------------------------------------------ the texts
# The same words in the window, in its mount message and in the Explorer (through --ntfs-state).
TITLE_FAST = "The other OS didn't fully shut down (Fast Startup)"
MSG_HIBERNATED = ("The other OS didn't fully shut down (Fast Startup). Opened read-only, so nothing it still "
                  "keeps open on this drive gets damaged.")
MSG_UNCLEAN = ("The other OS didn't fully shut down (Fast Startup, or it stopped without shutting down). "
               "Opened read-only, so the changes it still has to write are not lost.")
MSG_DIRTY = ("This drive is marked as needing a check (the other OS was not shut down cleanly, or the drive was "
             "unplugged while in use). It opens normally; Check and Repair fixes the usual problems.")
MSG_STILL_RW = ("The other OS didn't fully shut down (Fast Startup), but this drive is open with write access. "
                "Don't change files on it: unmount it, start that OS and shut it down fully.")
LINK_FAST = "How to turn Fast Startup off"
HOW_TO = ("To use this drive normally, the other OS has to shut down fully:\n"
          "• Once: in that OS, hold Shift while you click Start > Power > Shut down.\n"
          "• For good: open Control Panel > Power Options > Choose what the power buttons do > "
          "Change settings that are currently unavailable, clear “Turn on fast startup (recommended)” "
          "and click Save changes. (Or, as administrator: powercfg /h off, which also turns hibernation off.)\n"
          "• If you chose Hibernate there: start that OS and shut it down instead.\n"
          "Then start this system again and open the drive: it opens with write access.")
HOW_TO_DIRTY = ("Check and Repair (Disk Management, right-click the volume) runs ntfsfix: it resets the "
                "journal and clears the “needs a check” mark. A full check of every file is "
                "chkdsk in the other OS (chkdsk X: /f).")
REPAIR_WARN_UNCLEAN = ("The other OS still has changes for this drive in its journal. If it is in Fast Startup "
                       "or hibernated, start it and shut it down fully instead: a repair here throws those "
                       "changes away.")
NO_HELPER = ("The state of this NTFS volume cannot be read: the Disk Management helper is not installed "
             "(install.py --helper). It mounts as before.")


# ------------------------------------------------------------------------------------ the helper
def helper_address():
    return paths.test_env("NFUA_DISKMGMT_HELPER_BUS", "")


class HelperError(Exception):
    def __init__(self, text, name=""):
        super().__init__(text)
        self.name = name


_CONN = {}
_CONN_LOCK = threading.Lock()


def _conn():
    addr = helper_address()
    with _CONN_LOCK:
        if addr in _CONN:
            return _CONN[addr]
        from gi.repository import Gio
        if addr:
            path = addr.split("unix:path=", 1)[-1].split(",", 1)[0]
            if not addr.startswith("unix:path=") or path in SYSTEM_SOCKETS or addr == os.environ.get("DBUS_SYSTEM_BUS_ADDRESS"):
                raise HelperError("refusing helper bus %r: it looks like the real system bus" % addr)
            c = Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        else:
            if udisks.in_harness():
                raise HelperError("inside a test harness the real helper is never contacted")
            c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        _CONN[addr] = c
        return c


def helper_call(method, args=(), sig="()", interactive=False, timeout=HELPER_TIMEOUT_MS):
    from gi.repository import Gio, GLib
    try:
        r = _conn().call_sync(dmservice.BUS_NAME, dmservice.OBJ, dmservice.IFACE, method,
                              GLib.Variant(sig, tuple(args)), GLib.VariantType("(s)"),
                              Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive
                              else Gio.DBusCallFlags.NONE, timeout, None)
    except GLib.Error as e:
        name = ""
        if Gio.DBusError.is_remote_error(e):
            name = (Gio.DBusError.get_remote_error(e) or "").rsplit(".", 1)[-1]
            Gio.DBusError.strip_remote_error(e)
        if name in ("ServiceUnknown", "NameHasNoOwner"):
            raise HelperError("the Disk Management helper is not installed (install.py --helper)", name) from None
        raise HelperError(e.message, name) from None
    return json.loads(r.unpack()[0])


def probe(device):
    """The helper's reading of an unmounted volume (dict with "state"), never raises."""
    try:
        return helper_call("ProbeNtfs", (device,), "(s)")
    except HelperError as e:
        return {"state": "unknown", "error": str(e), "helper": e.name or "error"}
    except Exception as e:                                   # noqa: BLE001 - a reading never fails the scan
        return {"state": "unknown", "error": "%s: %s" % (type(e).__name__, e)}


# ------------------------------------------------------------------------------------ mounts
def _unescape(s):
    return s.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def mount_options(path=None):
    """{mount point: (options set, fstype)} from mountinfo (tests: a copy in their folder)."""
    path = path or paths.test_env("NFUA_DISKMGMT_MOUNTINFO_FILE", "") or "/proc/self/mountinfo"
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                parts = ln.split()
                if " - " not in ln or len(parts) < 6:
                    continue
                tail = ln.split(" - ", 1)[1].split()
                out[_unescape(parts[4])] = (set(parts[5].split(",")), tail[0] if tail else "")
    except OSError:
        pass
    return out


def hiberfil_of_mount(top):
    """(present, hibernated) from <top>/hiberfil.sys (any case), read as the user."""
    try:
        name = next((n for n in os.listdir(top) if n.lower() == "hiberfil.sys"), None)
    except OSError:
        return None, None
    if name is None:
        return False, False
    p = os.path.join(top, name)
    try:
        size = os.path.getsize(p)
        with open(p, "rb") as f:
            magic = f.read(4)
    except OSError:
        return True, None
    return True, dmservice.hiber_magic_state(magic, size)


def is_ntfs(v):
    return v.fstype in NTFS_TYPES


def state(v, source, mounts=None):
    """The NTFS state of volume `v` (see the module text). None for other file systems."""
    if not is_ntfs(v):
        return None
    if v.mounted:
        mp = v.mount_point
        mounts = mount_options() if mounts is None else mounts
        opts, fstype = mounts.get(mp, (set(), ""))
        ro = "ro" in opts
        present, hib = hiberfil_of_mount(source.real(mp))
        st = {"state": "mounted", "mounted": True, "read_only_mount": ro, "driver": fstype, "hiberfil": present,
              "hibernated": hib}
        if hib:
            st["state"] = "hibernated"
            st["message"] = MSG_HIBERNATED if ro else MSG_STILL_RW
            st["how_to"] = HOW_TO
        return _finish(st)
    st = dict(probe(v.path))
    st["mounted"] = False
    return _finish(st)


def _finish(st):
    s = st.get("state") or "unknown"
    st["state"] = s
    st["read_only"] = s in READ_ONLY_STATES
    if not st.get("message"):
        st["message"] = {"hibernated": MSG_HIBERNATED, "unclean": MSG_UNCLEAN, "dirty": MSG_DIRTY}.get(s, "")
    if not st.get("how_to"):
        st["how_to"] = HOW_TO if s in READ_ONLY_STATES else (HOW_TO_DIRTY if s == "dirty" else "")
    st["link"] = LINK_FAST if s in READ_ONLY_STATES else ""
    st["repair"] = s in ("unclean", "dirty")
    return st


def status_word(st):
    """The extra word in the volume's status column (e.g. 'Healthy (… )')."""
    if not st:
        return ""
    s = st.get("state")
    if s == "hibernated":
        return "Other OS hibernated, read-only" if st.get("mounted") is False or st.get("read_only_mount") \
            else "Other OS hibernated"
    if s == "unclean":
        return "Other OS not shut down, read-only"
    if s == "dirty":
        return "Needs check"
    return ""


# ------------------------------------------------------------------------------------ the driver
def mount_options_path():
    return paths.test_env("NFUA_DISKMGMT_MOUNT_OPTIONS", "") or dmservice.MOUNT_OPTIONS


def ntfs3g_installed():
    forced = paths.test_env("NFUA_DISKMGMT_NTFS3G", None)
    if forced is not None:
        return forced == "1"
    return any(os.path.exists(p) for p in ("/sbin/mount.ntfs-3g", "/usr/sbin/mount.ntfs-3g", "/usr/bin/ntfs-3g"))


def driver_info():
    """Read straight from the file (world-readable): no helper needed to show the choice."""
    p = mount_options_path()
    try:
        with open(p, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        text = None
    except OSError as e:
        return {"driver": "ntfs3", "file": p, "error": str(e), "ntfs3g": ntfs3g_installed(), "base": ""}
    return {"driver": dmservice.read_driver(text), "file": p, "exists": text is not None,
            "base": dmservice.sha256_file(p), "ntfs3g": ntfs3g_installed()}


def driver_gate():
    """None when the driver may be changed from here, else why not."""
    if os.environ.get("NFUA_DISKMGMT_READONLY"):
        return "Read-only mode ($NFUA_DISKMGMT_READONLY): nothing is changed."
    if helper_address():
        return None
    if udisks.in_harness():
        return "Inside a test harness only the stand-in helper may be changed."
    if udisks.agent_ancestry():
        return udisks.AGENT_GATE
    return None


def set_driver(driver, base):
    """(ok, text). Through the helper; polkit asks for the administrator password."""
    if driver not in dmservice.DRIVERS:
        return False, "Unknown driver %r." % driver
    if driver == "ntfs-3g" and not ntfs3g_installed():
        return False, "ntfs-3g is not installed (package ntfs-3g)."
    why = driver_gate()
    if why:
        return False, why
    try:
        r = helper_call("SetNtfsDriver", (driver, base), "(ss)", interactive=True, timeout=300000)
    except HelperError as e:
        texts = {"NotAuthorized": udisks.ERRORS["NotAuthorized"], "Dismissed": udisks.ERRORS["NotAuthorizedDismissed"]}
        return False, texts.get(e.name, str(e))
    if not r.get("changed"):
        return True, "Nothing to change: udisks already uses %s." % driver
    return True, ("NTFS volumes now mount with %s. Volumes mounted already keep their driver until they are "
                  "mounted again." % driver)


# ------------------------------------------------------------------------------------ the Explorer
def explorer_hook(lay, target):
    """What the Explorer shows for drive `target` (a letter, label, device, UUID or mount point)."""
    v = lay.find(target)
    if v is None or getattr(v, "kind", "") != "volume":
        return None
    st = v.ntfs if v.ntfs is not None else state(v, lay.source)
    out = {"device": v.path, "name": v.name, "fstype": v.fstype, "ntfs": is_ntfs(v), "mounted": v.mounted,
           "mount_point": v.mount_point}
    if not is_ntfs(v):
        out.update(state="not-ntfs", read_only=False, message="", how_to="", link="", repair=False)
        return out
    out.update({k: st.get(k) for k in ("state", "read_only", "message", "how_to", "link", "repair")})
    out["read_only_mount"] = st.get("read_only_mount")
    out["mount_options"] = mount_request(st) if not v.mounted else None
    out["error"] = st.get("error", "")
    return out


def mount_request(st):
    """The udisks Mount options for a volume in state `st`, then the fallback (None = none):
    read-only for an OS that did not shut down, ntfs-3g first there (it mounts such a volume
    read-only reliably), the other driver as the fallback."""
    if st and st.get("read_only"):
        if ntfs3g_installed():
            return [{"fstype": "ntfs", "options": "ro"}, {"options": "ro"}]
        return [{"options": "ro"}, None]
    return [{}, None]
