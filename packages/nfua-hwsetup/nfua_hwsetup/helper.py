#!/usr/bin/python3 -I
"""Hardware setup's root helper (io.github.nfuaos.HwSetup1) and the Wi-Fi country rules it shares with
`install.py --distro`. Standard library only (gi is imported by the D-Bus service alone), so `install.py
--system` copies this file and its minimal `nfua_common.automation` bundle to /usr/local/libexec/nfua-hwsetup/
(root never runs code from the user's home; the packaged distro uses `/usr/lib/python3/dist-packages/nfua_common`).
Bus-activated as root on the system bus; exits after 60 s idle.

The Wi-Fi country (regulatory domain): the kernel's wireless core (cfg80211) starts with the world rules
"00" (fewer channels, passive scanning on 5 GHz, lower power) until it learns the country. The country is
kept in /etc/modprobe.d/nfua-regdom.conf as `options cfg80211 ieee80211_regdom=XX`: the module option is
read whenever cfg80211 loads, works with every driver that follows the kernel's rules, needs no extra
daemon or package, and stays when NetworkManager or wpa_supplicant is replaced. Adapters that manage their
own rules ("self-managed") keep their firmware's country either way.

    derive(root, locale=None, timezone=None)   {"country": "UA" | None, "source": "..."}: the country from the
                                               regional locale (LC_ADDRESS, LC_TELEPHONE, ... of
                                               etc/default/locale), else the time zone (zone.tab /
                                               zone1970.tab), else the language locale (LANG), else None
                                               (the world rules stay)
    countries(root)                            (set of codes, source): the regulatory database's countries,
                                               else the ISO 3166 table of the zone files
    modprobe_text(code, source)                the file's text

Methods (interface io.github.nfuaos.HwSetup1):
    GetInfo() -> s                  JSON {version, configured, derived, countries, countries_from, iw} (no polkit)
    At most MAX_REQUESTS (4) requests are worked on at once; another one gets the error ...Error.Busy at once.
    SetRegdomain(s country) -> s    JSON {applied, previous, file, applied_now, detail}; "00" = back to the world
                                    rules (the file is removed)

SetRegdomain checks the code BEFORE the password is asked (an ISO 3166 alpha-2 code the regulatory database
knows, or the zone tables when the database is missing); polkit's action io.github.nfuaos.hwsetup.regdomain
is auth_admin (the password every time). Then the file is written and `iw reg set XX` applies it at once.
Gates before polkit: a caller with an automation-session marker in its environment or a parent's is
refused (fail closed when a process cannot be read). Every request is logged in
/var/lib/nfua-hwsetup/regdomain-changes.log.
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time

VERSION = "1.1"
BUS_NAME = "io.github.nfuaos.HwSetup1"
OBJ = "/io/github/nfuaos/HwSetup1"
IFACE = "io.github.nfuaos.HwSetup1"
ERR = IFACE + ".Error."
ACTION = "io.github.nfuaos.hwsetup.regdomain"
MODPROBE = "/etc/modprobe.d/nfua-regdom.conf"
WORLD = "00"
STATE_DIR = "/var/lib/nfua-hwsetup"
LOG_FILE = "regdomain-changes.log"
IDLE_SECONDS = 60
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# the regional categories say where the computer is; LANG / LANGUAGE only which language is read (en_US is
# the installer's default language almost everywhere), so they count after the time zone
REGIONAL = ("LC_ALL", "LC_ADDRESS", "LC_TELEPHONE", "LC_MEASUREMENT", "LC_PAPER", "LC_MONETARY", "LC_NAME",
            "LC_TIME", "LC_NUMERIC")
LANGUAGE = ("LANG",)
REGDB = ("lib/firmware/regulatory.db", "usr/lib/firmware/regulatory.db")
ZONEINFO = "usr/share/zoneinfo"
# a whole locale name, anchored at both ends (\Z: no trailing newline, nothing after the modifier):
# language_TERRITORY[.codeset][@modifier]
_TERRITORY = re.compile(r"^[a-z]{2,3}_([A-Z]{2})(?:\.[A-Za-z0-9_-]+)?(?:@[A-Za-z0-9_-]+)?\Z")
_CODE = re.compile(r"^[A-Z]{2}\Z")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
MAX_REQUESTS = 4             # D-Bus requests worked on at once; more are answered Busy at once

def _load_automation():
    try:
        from nfua_common import automation
        return automation
    except ImportError:
        here = os.path.dirname(os.path.realpath(__file__))
        if (os.path.isfile(os.path.join(here, "nfua_common", "__init__.py"))
                and os.path.isfile(os.path.join(here, "nfua_common", "automation.py"))):
            if here not in sys.path:
                sys.path.insert(0, here)
            try:
                from nfua_common import automation
                return automation
            except ImportError:
                pass
        return None


_automation = _load_automation()
MAX_DEPTH = _automation.MAX_DEPTH if _automation is not None else 128

XML = """
<node>
 <interface name="io.github.nfuaos.HwSetup1">
  <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
  <method name="SetRegdomain"><arg type="s" name="country" direction="in"/><arg type="s" name="result" direction="out"/></method>
 </interface>
</node>
"""
AGENT_WORDS = ("the Wi-Fi country is not changed for an automation session (process %s); "
               "open Network Settings from the Start menu")


class Invalid(Exception):
    pass


class Failed(Exception):
    pass


def at(root, path):
    return os.path.join(root or "/", path.lstrip("/"))


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


# ------------------------------------------------------------------------------ where the computer is
def territory(locale):
    """uk_UA.UTF-8 -> "UA"; C, POSIX, C.UTF-8, en_150, anything with more after the name -> None."""
    m = _TERRITORY.match((locale or "").strip())
    return m.group(1) if m else None


def read_locale(root):
    """{KEY: value} of etc/default/locale, else etc/locale.conf (systemd)."""
    for rel in ("etc/default/locale", "etc/locale.conf"):
        text = _read(at(root, rel))
        if text is None:
            continue
        out = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("\"'")
        return out
    return {}


def read_timezone(root):
    """The time zone name of ROOT: etc/timezone, else the etc/localtime link (read as text, not followed)."""
    text = (_read(at(root, "etc/timezone")) or "").strip().splitlines()
    if text and text[0].strip():
        return text[0].strip()
    try:
        link = os.readlink(at(root, "etc/localtime"))
    except OSError:
        return None
    return link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else None


def _zone_roots(root, fallback="/"):
    return [r for r in dict.fromkeys([root or "/", fallback or "/"]) if os.path.isdir(at(r, ZONEINFO))]


def zone_country(root, zone, fallback="/"):
    """The country of time zone ZONE: zone.tab (one country per zone), else zone1970.tab (the first of the
    zone's countries); an old name (Europe/Kiev) is followed to its current one through tzdata.zi's links.
    The target's tables first, then the running system's (FALLBACK)."""
    if not zone or zone.startswith(("Etc/", "UTC", "GMT")) or zone in ("UTC", "Universal", "Zulu"):
        return None
    for r in _zone_roots(root, fallback):
        base = at(r, ZONEINFO)
        names = [zone]
        for line in (_read(os.path.join(base, "tzdata.zi")) or "").splitlines():
            p = line.split()
            if len(p) == 3 and p[0] == "L" and p[2] == zone:
                names.append(p[1])
        for tab in ("zone.tab", "zone1970.tab"):
            for line in (_read(os.path.join(base, tab)) or "").splitlines():
                if line.startswith("#"):
                    continue
                p = line.split("\t")
                if len(p) >= 3 and p[2] in names:
                    code = p[0].split(",")[0].strip()
                    if _CODE.match(code):
                        return code
    return None


def regdb_countries(root, fallback="/"):
    """The country codes of the wireless regulatory database (regulatory.db: magic RGDB, version, then 4-byte
    entries alpha2 + collection pointer, ended by a zero pointer), or None when it is missing / unreadable."""
    for r in dict.fromkeys([root or "/", fallback or "/"]):
        for rel in REGDB:
            try:
                with open(at(r, rel), "rb") as f:
                    data = f.read(65536)
            except OSError:
                continue
            if len(data) < 8 or struct.unpack(">I", data[:4])[0] != 0x52474442:
                continue
            out, o = set(), 8
            while o + 4 <= len(data):
                code = data[o:o + 2]
                if not struct.unpack(">H", data[o + 2:o + 4])[0]:
                    break
                try:
                    out.add(code.decode("ascii"))
                except UnicodeDecodeError:
                    pass
                o += 4
            if out:
                return out
    return None


def iso_countries(root, fallback="/"):
    """The ISO 3166 alpha-2 codes of the zone files' iso3166.tab."""
    for r in _zone_roots(root, fallback):
        text = _read(os.path.join(at(r, ZONEINFO), "iso3166.tab"))
        if text:
            out = {line.split("\t")[0] for line in text.splitlines()
                   if line and not line.startswith("#") and _CODE.match(line.split("\t")[0])}
            if out:
                return out
    return None


def countries(root="/", fallback="/"):
    """(set of valid codes, where from). The regulatory database decides when it is there (a code it does not
    know would only give the world rules); else the zone tables' ISO 3166 list; else nothing is valid."""
    db = regdb_countries(root, fallback)
    if db:
        return {c for c in db if _CODE.match(c)}, "the wireless regulatory database"
    iso = iso_countries(root, fallback)
    if iso:
        return iso, "the ISO 3166 table of the time zone files"
    return set(), "nothing (no regulatory database and no time zone tables)"


def check(code, valid):
    """The upper-case code, or Invalid (before any password prompt). "00" = the world rules."""
    if not isinstance(code, str):
        raise Invalid("the country must be a two-letter code")
    c = code.strip().upper()
    if c == WORLD:
        return c
    if not _CODE.match(c):
        raise Invalid("\"%s\" is not a two-letter country code (ISO 3166 alpha-2)" % code[:20])
    if c not in valid:
        raise Invalid("%s is not a country this computer's Wi-Fi rules know" % c)
    return c


def derive(root="/", locale=None, timezone=None, fallback="/"):
    """The Wi-Fi country of the computer whose root is ROOT. LOCALE / TIMEZONE override what ROOT says (the
    installer passes its choices); LOCALE counts as the language (LANG) unless ROOT's locale file names a
    regional locale. A code the rules do not know is dropped. FALLBACK: the running system's root, whose
    zone tables and regulatory database count when ROOT has none."""
    loc = read_locale(root)
    if locale:
        loc["LANG"] = locale
    tz = timezone or read_timezone(root)
    valid, _src = countries(root, fallback)
    tried = []
    for key in REGIONAL:
        c = territory(loc.get(key))
        if c:
            tried.append(("locale %s=%s" % (key, loc[key]), c))
            break
    c = zone_country(root, tz, fallback)
    if c:
        tried.append(("time zone %s" % tz, c))
    for key in LANGUAGE:
        c = territory(loc.get(key))
        if c:
            tried.append(("locale %s=%s" % (key, loc[key]), c))
    for source, c in tried:
        if c in valid:
            return {"country": c, "source": source, "timezone": tz, "locale": loc}
    why = ("%s: not in %s" % ("; ".join("%s -> %s" % t for t in tried), _src)) if tried else \
        "no regional locale and no time zone with a country"
    return {"country": None, "source": "none (%s): the world rules stay" % why, "timezone": tz, "locale": loc}


def modprobe_text(code, source):
    """The file's text. SOURCE goes into a comment line: line breaks and other control characters in it
    (a locale or time zone value read from a file / given by the installer) become spaces, so it can never
    start a modprobe line of its own. CODE must be a checked two-letter code."""
    if not isinstance(code, str) or not (_CODE.match(code) or code == WORLD):
        raise ValueError("modprobe_text: not a two-letter country code: %r" % (code,))
    source = _CONTROL.sub(" ", str(source)).strip()[:200]
    return ("# NFUA OS hardware setup: the Wi-Fi country (regulatory domain) is %s, from %s.\n"
            "# The kernel's wireless core (cfg80211) starts with the world rules \"00\" (fewer channels, lower\n"
            "# transmit power, slower 5 GHz scans) until it knows the country. This module option sets it whenever\n"
            "# cfg80211 loads: it works with every driver that follows the kernel's rules, needs no extra daemon\n"
            "# and stays when the network manager is replaced. Adapters that manage their own rules keep their\n"
            "# firmware's country. Change: Network Settings > Wi-Fi > Country or region; remove this file for the\n"
            "# world rules.\n"
            "options cfg80211 ieee80211_regdom=%s\n" % (code, source, code))


_OPTION = re.compile(r"^\s*options\s+cfg80211\s+(?:.*\s)?ieee80211_regdom=([0-9A-Za-z]{2})\b", re.M)


def configured(root="/"):
    """(code, file) of the country a modprobe.d file sets for cfg80211, ours first; (None, None)."""
    ours = _read(at(root, MODPROBE))
    m = _OPTION.search(ours or "")
    if m:
        return m.group(1).upper(), MODPROBE
    d = at(root, "/etc/modprobe.d")
    try:
        names = sorted(os.listdir(d))
    except OSError:
        names = []
    for n in names:
        if n.endswith(".conf") and n != os.path.basename(MODPROBE):
            m = _OPTION.search(_read(os.path.join(d, n)) or "")
            if m:
                return m.group(1).upper(), "/etc/modprobe.d/" + n
    return None, None


# ------------------------------------------------------------------------------ the root side
class Ctx:
    """Where the helper acts: `root` "/" for real; a test gives a fake root and a stand-in iw."""

    def __init__(self, root="/", iw=None):
        self.root = root
        self._iw = iw

    def at(self, path):
        return at(self.root, path)

    def iw(self):
        return self._iw if self._iw is not None else (shutil.which("iw", path=SAFE_PATH) or "")


def write_file(path, text):
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = "%s.nfua-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def apply(ctx, code, source="your choice in Network Settings"):
    """Keep CODE in the modprobe file (00: remove it) and apply it now with `iw reg set`. Returns the result."""
    prev, _f = configured(ctx.root)
    path = ctx.at(MODPROBE)
    try:
        if code == WORLD:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
        else:
            write_file(path, modprobe_text(code, source))
    except OSError as e:
        raise Failed("could not write %s: %s" % (MODPROBE, e.strerror or e))
    now, detail = False, ""
    exe = ctx.iw()
    if exe:
        try:
            r = subprocess.run([exe, "reg", "set", code], capture_output=True, text=True, timeout=10,
                               env={"PATH": SAFE_PATH, "LC_ALL": "C"})
            now = r.returncode == 0
            detail = "applied now" if now else "kept for the next start; iw reg set: %s" % (
                (r.stderr or r.stdout or "exit %d" % r.returncode).strip().splitlines()[0][:200])
        except (OSError, subprocess.SubprocessError) as e:
            detail = "kept for the next start; iw could not be run (%s)" % type(e).__name__
    else:
        detail = "kept for the next start (the iw tool is not installed)"
    return {"applied": code, "previous": prev, "file": None if code == WORLD else MODPROBE, "applied_now": now,
            "detail": detail}


def agent_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has an agent-session marker variable, -1 when `pid` is invalid, a process cannot be read,
    a cycle or `ppid <= 0` is hit, or the walk passes MAX_DEPTH parents (fail closed), else None."""
    mod = _automation if _automation is not None else _load_automation()
    if mod is None:
        return -1
    try:
        return mod.in_tree(pid, stop_pid=stop_pid, proc=proc, max_depth=MAX_DEPTH)
    except RuntimeError:
        return -1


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


class Service:
    def __init__(self, conn, ctx, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn, self.ctx, self.authority = conn, ctx, authority
        self.stop_pid, self.idle, self.on_idle = stop_pid, idle, on_idle
        self.busy = 0
        self.last = time.monotonic()
        self.one = threading.Lock()
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    def log(self, uid, pid, method, args, result):
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, method,
                                                    json.dumps(args, default=str)[:200], result)
        try:
            d = self.ctx.at(STATE_DIR)
            os.makedirs(d, mode=0o755, exist_ok=True)
            with open(os.path.join(d, LOG_FILE), "a", encoding="utf-8") as f:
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
        self.last = time.monotonic()
        if not self.slots.acquire(blocking=False):      # never one thread per request without a bound
            invocation.return_dbus_error(ERR + "Busy", "the helper is busy with %d requests; try again in a moment"
                                         % MAX_REQUESTS)
            return
        self.busy += 1
        try:
            threading.Thread(target=self._slot, args=(sender, method, params.unpack(), invocation), daemon=True).start()
        except Exception:                                 # no thread: answer here, free the slot
            self.slots.release()
            self.busy -= 1
            invocation.return_dbus_error(ERR + "Failed", "the helper could not start the request")

    def _slot(self, *args):
        try:
            self._work(*args)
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
        valid, src = countries(self.ctx.root)
        code, where = configured(self.ctx.root)
        d = derive(self.ctx.root)
        return {"version": VERSION, "configured": code, "configured_in": where,
                "derived": {"country": d["country"], "source": d["source"]},
                "countries": sorted(valid), "countries_from": src, "iw": bool(self.ctx.iw()), "file": MODPROBE}

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        try:
            if method == "GetInfo":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(self.info()),)))
            if method != "SetRegdomain":
                return self._finish(invocation, error=("Invalid", "unknown method %s" % method))
            pid, uid = self._caller(sender)
            who = agent_in_tree(pid, self.stop_pid)
            if who is not None:
                self.log(uid, pid, method, args, "refused (automation session, pid %s)" % who)
                return self._finish(invocation, error=("AutomationSession", AGENT_WORDS % who))
            code = check(args[0], countries(self.ctx.root)[0])          # before the password prompt
            verdict, why = self.authority.check(sender, ACTION, True)
            if verdict != "yes":
                self.log(uid, pid, method, args, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            with self.one:
                res = apply(self.ctx, code)
            self.log(uid, pid, method, args, "set %s (was %s); %s" % (code, res["previous"], res["detail"]))
            return self._finish(invocation, GLib.Variant("(s)", (json.dumps(res),)))
        except Invalid as e:
            self.log(uid, pid, method, args, "invalid: %s" % e)
            return self._finish(invocation, error=("Invalid", str(e)))
        except Exception as e:                                # never leave a caller hanging
            self.log(uid, pid, method, args, "error: %r" % e)
            return self._finish(invocation, error=("Failed", str(e) if isinstance(e, Failed)
                                                   else "%s: %s" % (type(e).__name__, e)))

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        print("usage: nfua-hwsetup-helper   (started by the system bus)", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-hwsetup-helper: runs as root, started by the system bus", file=sys.stderr)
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
