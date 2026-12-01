"""Settings' root helper for the graphics card's power cap (Display > Graphics).

A system D-Bus service (io.github.nfuaos.Gpu1), bus-activated as root, standard library + gi only.
`install.py --helper` (run by the user) copies this one file to /usr/local/libexec/nfua-settings/;
root never runs code from the user's home. It exits after 60 s idle.

Methods (interface io.github.nfuaos.Gpu1):
    GetInfo() -> s              JSON {version, limits: {current, requested, default, min, max} (watts),
                                unit: path, unit_value: watts set at boot or null, unit_state} (no polkit)
    SetPowerLimit(u watts) -> s JSON {applied, previous, persisted, unit, detail}

SetPowerLimit takes ONE whole number of watts, checked against the card's own min / max before the
password is asked. Then `nvidia-smi -i BUS -pl W` (now), and the boot value is changed IN PLACE in the
one existing setter, the unit `gpu-power-limit.service` (`ExecStart=…nvidia-smi [-i ID] -pl N`: only N is
replaced; the first original is kept in /var/lib/nfua-settings/). No unit yet: it is created and enabled
with that one line, naming the card by its PCI bus id. A unit whose ExecStart is not that form, names
another card, or (with several cards) has no -i and so sets every card, is left alone (applied for this
boot only, said so). Never G-SYNC, VRR, clocks or anything else of the card.

The card (1.1, H-34): every nvidia-smi call names ONE card by its PCI bus id (`-i 00000000:2B:00.0`, the
form nvidia-smi lists), never a bare index: the card that drives the desktop (its PCI device's boot_vga
is 1), else the lowest bus id. Settings' client (gpu.py) picks by the same rule; GetInfo says which.

Gates before polkit: a caller with an automation session variable in its environment or a parent's is refused
(fail closed when a process cannot be read) or the parent chain is deeper than 128. Every request is logged in
/var/lib/nfua-settings/gpu-changes.log.
At most MAX_REQUESTS requests are worked at once (each may wait for the password); one more is answered
Busy at once, so a flood of calls never starts a flood of root threads.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time

VERSION = "1.2"
BUS_NAME = "io.github.nfuaos.Gpu1"
OBJ = "/io/github/nfuaos/Gpu1"
IFACE = "io.github.nfuaos.Gpu1"
ERR = IFACE + ".Error."
ACTION = "io.github.nfuaos.gpu.set-power-limit"
UNIT = "/etc/systemd/system/gpu-power-limit.service"
STATE_DIR = "/var/lib/nfua-settings"
IDLE_SECONDS = 60
MAX_REQUESTS = 4                # requests in work at once (each may wait minutes for the password)
MAX_LOG_BYTES = 256 * 1024
BUSY_WORDS = "Settings' system part is busy with %d other requests: try again in a moment"
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
EXEC_RE = re.compile(r"^(ExecStart=\S*nvidia-smi(?:\s+-i\s+(\S+))?\s+-pl\s+)(\d+(?:\.\d+)?)(\s*)$", re.M)
UNIT_CONDITIONS = (
    "ConditionPathExists=/dev/nvidiactl",
    "ConditionPathExists=/proc/driver/nvidia/gpus",
    "ConditionPathExists=/usr/bin/nvidia-smi",
)
NEW_UNIT = """[Unit]
Description=Set the graphics card power limit (Settings > Display > Graphics)
After=nvidia-persistenced.service
Wants=nvidia-persistenced.service
""" + "\n".join(UNIT_CONDITIONS) + """

[Service]
Type=oneshot
ExecStartPre=/usr/bin/nvidia-smi -i %(bus)s -pm 1
ExecStart=/usr/bin/nvidia-smi -i %(bus)s -pl %(watts)d
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
"""

XML = """
<node>
 <interface name="io.github.nfuaos.Gpu1">
  <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
  <method name="SetPowerLimit"><arg type="u" name="watts" direction="in"/><arg type="s" name="result" direction="out"/></method>
 </interface>
</node>
"""
AUTOMATION_WORDS = ("the power cap is not changed for an automation session or its terminal (process %s has "
                    "automation session variables); open Settings from the Start menu")


class Invalid(Exception):
    pass


class Failed(Exception):
    pass


class Ctx:
    """Where the helper acts: `root` "/" for real; a test gives a fake root whose standin/ folder holds
    stand-ins of nvidia-smi and systemctl."""

    def __init__(self, root="/"):
        self.root = root

    def at(self, path):
        return path if self.root == "/" else os.path.join(self.root, path.lstrip("/"))

    def cmd(self, name):
        return "/usr/bin/" + name if self.root == "/" else os.path.join(self.root, "standin", name)

    def run(self, name, args, timeout=30):
        try:
            p = subprocess.run([self.cmd(name)] + list(args), capture_output=True, text=True, timeout=timeout,
                               env={"PATH": SAFE_PATH, "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired) as e:
            return 127, "", str(e)
        return p.returncode, p.stdout, p.stderr


def normal_bus(bus):
    """"00000000:2B:00.0" / "0000:2b:00.0" -> "0000:2b:00.0" (the /sys/bus/pci/devices name)."""
    b = (bus or "").strip().lower()
    dom, sep, rest = b.partition(":")
    if sep and rest.count(":") == 1 and re.fullmatch(r"[0-9a-f]+", dom):
        return "%04x:%s" % (int(dom, 16), rest)
    return b


def cards(ctx):
    """[{"index", "bus", "name"}] of every card nvidia-smi lists, in its order."""
    rc, out, err = ctx.run("nvidia-smi", ["--query-gpu=index,pci.bus_id,name", "--format=csv,noheader"])
    if rc != 0:
        raise Failed("nvidia-smi: %s" % ((err or out).strip().splitlines() or ["exit %s" % rc])[-1])
    found = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",", 2)]
        if len(parts) == 3 and parts[0].isdigit() and ":" in parts[1]:
            found.append({"index": int(parts[0]), "bus": parts[1], "name": parts[2]})
    if not found:
        raise Failed("nvidia-smi lists no card (%r)" % out.strip()[:120])
    return found


def boot_vga(ctx, bus):
    try:
        with open(ctx.at("/sys/bus/pci/devices/%s/boot_vga" % normal_bus(bus)), encoding="ascii") as f:
            return f.read().strip() == "1"
    except OSError:
        return False


def pick_card(found, is_boot_vga):
    """THE card: the one that drives the desktop (boot_vga), else the lowest PCI bus id."""
    ordered = sorted(found, key=lambda c: normal_bus(c["bus"]))
    for c in ordered:
        if is_boot_vga(c["bus"]):
            return c
    return ordered[0]


def card(ctx):
    found = cards(ctx)
    c = dict(pick_card(found, lambda b: boot_vga(ctx, b)))
    c["count"] = len(found)
    c["all"] = found
    return c


def names_card(ident, c):
    """Does an nvidia-smi -i value (index or bus id) name card c?"""
    ident = (ident or "").strip()
    if ident.isdigit():
        return int(ident) == c["index"]
    return normal_bus(ident) == normal_bus(c["bus"])


def read_limits(ctx, c=None):
    c = c or card(ctx)
    rc, out, err = ctx.run("nvidia-smi", ["-i", c["bus"], "--query-gpu=power.limit,power.default_limit,power.min_limit,"
                                          "power.max_limit", "--format=csv,noheader,nounits"])
    if rc != 0:
        raise Failed("nvidia-smi: %s" % ((err or out).strip().splitlines() or ["exit %s" % rc])[-1])
    try:
        cur, dflt, lo, hi = (float(x) for x in out.strip().splitlines()[0].split(","))
    except (ValueError, IndexError):
        raise Failed("nvidia-smi gave no power limits (%r)" % out.strip()[:120])
    return {"current": cur, "default": dflt, "min": lo, "max": hi}


def unit_state(ctx, c=None):
    """(state, watts or None, text): state "ours" (the form we may edit, for card c), "missing", or "foreign"
    (another form, another card's -i, or no -i while there are several cards: it would set every card)."""
    try:
        with open(ctx.at(UNIT), encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return "missing", None, ""
    except OSError as e:
        return "foreign", None, str(e)
    m = EXEC_RE.findall(text)
    if len(m) != 1:
        return "foreign", None, text
    ident = m[0][1]
    if c is not None and (not names_card(ident, c) if ident else c.get("count", 1) > 1):
        return "foreign", None, text
    return "ours", float(m[0][2]), text


def check_watts(watts, limits):
    if isinstance(watts, bool) or not isinstance(watts, int):
        raise Invalid("watts must be a whole number")
    if not limits["min"] <= watts <= limits["max"]:
        raise Invalid("%d W is outside the card's range %d to %d W" % (watts, limits["min"], limits["max"]))
    return watts


def _write(ctx, path, text, mode=0o644):
    p = ctx.at(path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.nfua-%d" % (p, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, p)


def _ensure_unit_conditions(text):
    """Ensure [Unit] carries all UNIT_CONDITIONS lines without duplicating or emitting an empty ConditionPathExists=."""
    lines = text.splitlines()
    unit_idx = next((i for i, ln in enumerate(lines) if ln.strip() == "[Unit]"), None)
    if unit_idx is None:
        return "\n".join(["[Unit]", *UNIT_CONDITIONS, "", *lines]) + ("\n" if text.endswith("\n") or not text else "")
    end_idx = next((i for i in range(unit_idx + 1, len(lines)) if lines[i].strip().startswith("[") and lines[i].strip().endswith("]")), len(lines))
    existing = {ln.strip() for ln in lines[unit_idx + 1:end_idx]}
    missing = [c for c in UNIT_CONDITIONS if c not in existing]
    if not missing:
        return text
    insert_at = end_idx
    while insert_at > unit_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    updated = lines[:insert_at] + missing + lines[insert_at:]
    return "\n".join(updated) + ("\n" if text.endswith("\n") else "")


def persist(ctx, watts, state_dir, c):
    """Change the boot value in place. Returns (persisted, detail)."""
    state, _old, text = unit_state(ctx, c)
    if state == "foreign":
        return False, "%s is not of the form 'ExecStart=…nvidia-smi -pl N' for this card (%s): left alone, the cap " \
                      "lasts until the next restart" % (UNIT, c["bus"])
    if state == "ours":
        keep = os.path.join(ctx.at(state_dir), "gpu-power-limit.service.original")
        if not os.path.exists(keep):
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            with open(keep, "w", encoding="utf-8") as f:
                f.write(text)
        updated = _ensure_unit_conditions(EXEC_RE.sub(lambda m: m.group(1) + str(watts) + m.group(4), text))
        _write(ctx, UNIT, updated)
        ctx.run("systemctl", ["daemon-reload"])
        return True, "boot value in %s changed to %d W" % (UNIT, watts)
    _write(ctx, UNIT, NEW_UNIT % {"bus": c["bus"], "watts": watts})
    ctx.run("systemctl", ["daemon-reload"])
    rc, out, err = ctx.run("systemctl", ["enable", os.path.basename(UNIT)])
    if rc != 0:
        return False, "%s written, but systemctl enable failed: %s" % (UNIT, (err or out).strip()[:200])
    return True, "%s created and enabled (%d W at boot)" % (UNIT, watts)


def _automation_prefixes():
    """Env prefixes identifying an automation session, loaded from nfua_common automation.txt."""
    here = os.path.dirname(os.path.realpath(__file__))
    candidates = [
        os.path.join(here, "automation.txt"),
        "/usr/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/local/lib/python3/dist-packages/nfua_common/data/automation.txt",
    ]
    if os.geteuid() != 0:
        env_common = os.environ.get("NFUA_COMMON")
        if env_common:
            candidates.append(os.path.join(env_common, "nfua_common", "data", "automation.txt"))
        parent = os.path.dirname(os.path.dirname(here))
        for name in ("nfua-common", "nfua-common-dev"):
            candidates.append(os.path.join(parent, name, "nfua_common", "data", "automation.txt"))
    for path in candidates:
        try:
            with open(path, encoding="utf-8") as f:
                prefixes = []
                for raw in f:
                    line = raw.split("#", 1)[0].strip()
                    parts = line.split(None, 1)
                    if len(parts) == 2 and parts[0] == "prefix" and parts[1]:
                        prefixes.append(parts[1].encode("ascii"))
                if prefixes:
                    return tuple(prefixes)
        except (OSError, ValueError):
            pass
    return ()


def automation_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment has an
    automation session variable, -1 when a process cannot be read, no prefix list was loaded, or the chain is
    deeper than 128 (fail closed), else None."""
    prefixes = _automation_prefixes()
    if not prefixes:
        return -1
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return -1
    if pid <= 0:
        return -1
    seen = 0
    while pid > 1 and pid != stop_pid and seen < 128:
        seen += 1
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read()
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                st = f.read()
        except OSError:
            return -1
        if any(item.startswith(prefixes) for item in env.split(b"\0")):
            return pid
        try:
            ppid = int(st[st.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return -1
        if ppid <= 0:
            return -1
        pid = ppid
    if pid > 1 and pid != stop_pid:
        return -1                                     # deeper than 128 parents: not checked to the end, fail closed
    return None


class PolkitAuthority:
    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action, interactive):
        from gi.repository import Gio, GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1 if interactive else 0, "")),
                                    GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 600000, None)
        except GLib.Error as e:
            return "no", "polkit: %s" % e.message
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


def _short(val, limit=40):
    return val if isinstance(val, (int, float, bool)) else str(val)[:limit]


class Service:
    def __init__(self, conn, ctx, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn, self.ctx, self.authority = conn, ctx, authority
        self.stop_pid, self.idle, self.on_idle = stop_pid, idle, on_idle
        self.state_dir = STATE_DIR
        self.busy = 0
        self.last = time.monotonic()
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        self.one = threading.Lock()
        self._log_lock = threading.Lock()
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    def log(self, uid, pid, method, args, result):
        safe_args = [_short(a) for a in args] if isinstance(args, (tuple, list)) else _short(args)
        safe_res = str(result).replace("\r", " ").replace("\n", " ")[:200]
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (
            time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, _short(method),
            json.dumps(safe_args, default=str)[:120], safe_res)
        try:
            d = self.ctx.at(self.state_dir)
            os.makedirs(d, mode=0o755, exist_ok=True)
            p = os.path.join(d, "gpu-changes.log")
            with self._log_lock:
                try:
                    if os.path.getsize(p) >= MAX_LOG_BYTES:
                        os.replace(p, p + ".1")
                except OSError:
                    pass
                with open(p, "a", encoding="utf-8") as f:
                    f.write(line)
        except OSError:
            pass

    def _caller(self, sender):
        from gi.repository import GLib
        out = []
        for m in ("GetConnectionUnixProcessID", "GetConnectionUnixUser"):
            r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", m,
                                    GLib.Variant("(s)", (sender,)), GLib.VariantType("(u)"), 0, 5000, None)
            out.append(r.unpack()[0])
        return out

    def _call(self, conn, sender, path, iface, method, params, invocation):
        if not self.slots.acquire(blocking=False):           # at most MAX_REQUESTS worker threads, never a flood
            invocation.return_dbus_error(ERR + "Busy", BUSY_WORDS % MAX_REQUESTS)
            return
        self.busy += 1
        self.last = time.monotonic()
        try:
            threading.Thread(target=self._slot, args=(sender, method, params.unpack(), invocation), daemon=True).start()
        except Exception as e:                               # no thread: the slot back, the caller answered
            self.slots.release()
            self.busy -= 1
            invocation.return_dbus_error(ERR + "Failed", "could not start the request: %s" % e)

    def _slot(self, sender, method, args, invocation):
        try:
            self._work(sender, method, args, invocation)
        finally:
            self.slots.release()

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib

        def done():
            if error:
                invocation.return_dbus_error(ERR + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def info(self):
        c = card(self.ctx)
        state, watts, _t = unit_state(self.ctx, c)
        return {"version": VERSION, "limits": read_limits(self.ctx, c), "unit": UNIT, "unit_value": watts,
                "unit_state": state, "card": {"bus": c["bus"], "index": c["index"], "name": c["name"],
                                              "cards": c["count"]}}

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        authed = False
        try:
            if method == "GetInfo":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(self.info()),)))
            if method != "SetPowerLimit":
                return self._finish(invocation, error=("Invalid", "unknown method %s" % str(method)[:40]))
            pid, uid = self._caller(sender)
            who = automation_in_tree(pid, self.stop_pid)
            if who is not None:
                return self._finish(invocation, error=("AutomationSession", AUTOMATION_WORDS % who))
            raw = args[0] if args else None
            if isinstance(raw, str) and len(raw) > 24:
                raise Invalid("watts must be a whole number: %r" % (raw[:40],))
            c = card(self.ctx)
            limits = read_limits(self.ctx, c)
            watts = check_watts(int(raw), limits)             # before the password prompt
            verdict, why = self.authority.check(sender, ACTION, True)
            if verdict != "yes":
                self.log(uid, pid, method, args, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            authed = True
            with self.one:
                rc, out, err = self.ctx.run("nvidia-smi", ["-i", c["bus"], "-pl", str(watts)])
                if rc != 0:
                    raise Failed("nvidia-smi -pl %d: %s" % (watts, ((err or out).strip().splitlines()
                                                                     or ["exit %s" % rc])[-1]))
                ok, detail = persist(self.ctx, watts, self.state_dir, c)
            res = {"applied": watts, "previous": limits["current"], "persisted": ok, "unit": UNIT, "detail": detail,
                   "card": c["bus"]}
            self.log(uid, pid, method, args, "set %d W (was %s); %s" % (watts, limits["current"], detail))
            return self._finish(invocation, GLib.Variant("(s)", (json.dumps(res),)))
        except Invalid as e:
            if authed:
                self.log(uid, pid, method, args, "invalid: %s" % str(e)[:120])
            return self._finish(invocation, error=("Invalid", str(e)))
        except Exception as e:                                # never leave a caller hanging
            if authed:
                self.log(uid, pid, method, args, "error: %r" % (str(e)[:120],))
            return self._finish(invocation, error=("Failed", str(e)[:200] if isinstance(e, Failed)
                                                   else "%s: %s" % (type(e).__name__, str(e)[:120])))

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        print("usage: nfua-settings-gpu-helper   (started by the system bus)", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-settings-gpu-helper: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    os.environ["PATH"] = SAFE_PATH
    for k in [k for k in os.environ if k.startswith(("NFUA_", "LD_", "PYTHON"))]:
        del os.environ[k]
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    svc = Service(conn, Ctx("/"), PolkitAuthority(conn), on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
