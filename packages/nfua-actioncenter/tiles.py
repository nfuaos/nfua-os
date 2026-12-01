"""Quick action tiles: what each one shows and does.

Every tile has `read()` (the real current state) and `activate()` (change it / run it).
Slow reads (DDC/CI, PipeWire, Home Assistant) run in the daemon's worker
threads; the xfconf read and the daemon's own focus-assist state are quick and run on the
GUI thread (`threaded = False`).

State is a dict: {"on": True/False/None (None = unknown or not a toggle), "label": str,
"icon": icon name, "available": bool}.

Test stubs: with NFUA_AC_STUB=<dir> nothing on the real system is read or changed.  Each
tile reads <dir>/<id> ("1"/"0"/text, missing = off) and writes it back on activate; every
action is appended to <dir>/actions.log.  The volume uses <dir>/volume ("0.30 0").
"""

import ctypes
import ctypes.util
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request

STUB = os.environ.get("NFUA_AC_STUB") or ""
SYSFS = os.environ.get("NFUA_AC_SYSFS") or "/sys"     # a fake tree in tests
HOME = os.path.expanduser("~")
BIN = os.path.join(HOME, ".local", "bin")


def app_cmd(new, *args):
    """[command, *args] of another shell app through the library's app table (its new name first,
    the old one while it is still the only one installed); ~/.local/bin/<new> if the table has none."""
    try:
        from nfua_common import apps
        r = apps.run_args(new, *args)
        if r:
            return r
    except Exception:
        pass
    return [os.path.join(BIN, new), *map(str, args)]


def app_cmd_first(names, *args, environ=None):
    """[command, *args] of the first of NAMES (in order) the library's app table finds installed; else
    ~/.local/bin/<the last name> as app_cmd gives. The Snip tile asks for the package's nfua-snip before this
    PC's snip (M3 W-FIX f)."""
    try:
        from nfua_common import apps
        for n in names:
            r = apps.run_args(n, *args, environ=environ)
            if r:
                return r
    except Exception:
        pass
    return [os.path.join(BIN, names[-1]), *map(str, args)]


SNIP_NAMES = ("nfua-snip", "snip")      # the package's command (/usr/bin/nfua-snip), then this PC's ~/.local/bin/snip
NOTIFY_SETTINGS = app_cmd("nfua-settings", "--page", "notifications")
HA_TOKEN = os.path.join(HOME, ".config", "homeassistant", "token")   # default token file
CO2_HIGH = 1000             # ppm: the reading turns amber


def ha_config_path():
    """The user's own Home Assistant link: home-assistant.json next to config.json
    (NFUA_AC_HA overrides).  Untracked, written by the user; see README "Home Assistant"."""
    if os.environ.get("NFUA_AC_HA"):
        return os.environ["NFUA_AC_HA"]
    import options
    return os.path.join(os.path.dirname(options.config_path()), "home-assistant.json")


def ha_config():
    """{"urls": [...], "token_file": path, "switch": entity, "title": str, "co2" / "temperature" /
    "humidity": entity}; {} when the file is missing or broken (= no Home Assistant here).
    Read on every use (the panel reads it on open / click only)."""
    try:
        with open(ha_config_path()) as f:
            c = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(c, dict):
        return {}
    urls = c.get("urls") or ([c["url"]] if c.get("url") else [])
    c["urls"] = [u.rstrip("/") for u in urls if isinstance(u, str) and u]
    c["token_file"] = os.path.expanduser(c.get("token_file") or HA_TOKEN)
    return c if c["urls"] else {}


def _run(args, timeout=4.0):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return -1, ""


def child_env():
    """The environment of a program this panel starts: the library's child environment (the session's
    own, agent-session markers and systemd's per-unit variables dropped; audit H-38). A copy: this
    process's os.environ is never changed (spawn() runs from several threads)."""
    from nfua_common import scale
    return scale.child_env()


def spawn(args):
    """Start a program detached (no zombie, own session), with child_env()."""
    if STUB:
        _stub_log("spawn " + " ".join(args))
        return True
    from PyQt6.QtCore import QProcess, QProcessEnvironment
    env = QProcessEnvironment()
    for k, v in child_env().items():
        env.insert(k, v)
    p = QProcess()
    p.setProgram(args[0])
    p.setArguments(list(args[1:]))
    p.setWorkingDirectory(HOME)
    p.setProcessEnvironment(env)
    ok, _pid = p.startDetached()
    return ok


# ---------------------------------------------------------------------------- stubs
def _stub_path(name):
    return os.path.join(STUB, name)


def _stub_read(name, default="0"):
    try:
        with open(_stub_path(name)) as f:
            return f.read().strip()
    except OSError:
        return default


def _stub_write(name, value):
    with open(_stub_path(name), "w") as f:
        f.write(str(value))


def _stub_log(line):
    with open(_stub_path("actions.log"), "a") as f:
        f.write(time.strftime("%T ") + line + "\n")


# ---------------------------------------------------------------------------- base
class Tile:
    id = ""
    title = ""
    icon = ""
    icon_off = ""
    toggle = True
    threaded = True
    settings = None            # args to open the related settings page (right-click)
    close_first = False        # hide the panel before running (snip, screen off)

    def __init__(self, ctx):
        self.ctx = ctx         # the daemon (watcher, D-Bus helpers)

    def state(self, on, label=None, available=True, icon=None):
        ic = icon or (self.icon if on or not self.icon_off else self.icon_off)
        return {"on": on, "label": label or self.title, "icon": ic, "available": available}

    def read(self):
        if STUB:
            v = _stub_read(self.id)
            st = self.state(v == "1" if self.toggle else None)
            sub = _stub_read(self.id + ".sub", "")
            if sub:
                st["sub"] = sub
                st["warn"] = _stub_read(self.id + ".warn", "") == "1"
            return st
        return self._read()

    def activate(self, current):
        """Change the state; returns the new state (or None to re-read later)."""
        if STUB:
            _stub_log(f"activate {self.id} {current}")
            if self.toggle:
                _stub_write(self.id, "0" if current else "1")
            return self.read()
        return self._activate(current)

    def _read(self):
        return self.state(None)

    def _activate(self, current):
        return None

    def present(self):
        """False = this PC has nothing for the tile: it is not shown (nor offered by "+ Add")."""
        return True


# ---------------------------------------------------------------------------- tiles
class Compositor(Tile):
    """xfwm4's compositor (xfconf xfwm4 /general/use_compositing, the same switch F12 uses)."""
    id, title, icon = "compositor", "Compositor", "layers"
    threaded = False
    settings = ["xfwm4-tweaks-settings"]
    XFCONF = ["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing"]

    def _read(self):
        rc, out = _run(self.XFCONF, timeout=2.0)
        return self.state(out.strip() == "true", available=rc == 0)

    def _activate(self, current):
        _run(self.XFCONF + ["-s", "false" if current else "true"], timeout=2.0)
        return self._read()


def osd_command():
    """The OSD's command (nfua-osd) through the app table; $NFUA_AC_OSD in tests."""
    if os.environ.get("NFUA_AC_OSD"):
        p = os.environ["NFUA_AC_OSD"]
        return p if os.access(p, os.X_OK) else None
    try:
        from nfua_common import apps
        return apps.command("nfua-osd")
    except Exception:
        p = os.path.join(BIN, "nfua-osd")
        return p if os.access(p, os.X_OK) else None


def _osd_devices(ddc=False):
    """`osd --get-brightness --json [--ddc]` as a dict, or None."""
    osd = osd_command()
    if not osd:
        return None
    rc, out = _run([osd, "--get-brightness", "--json"] + (["--ddc"] if ddc else []), timeout=8 if ddc else 4)
    try:
        return json.loads(out) if rc == 0 else None
    except ValueError:
        return None


class Brightness(Tile):
    """Screen brightness for the slider and the sun button.  Backends, best first:
      osd     a laptop panel: the OSD's CLI (`--get-brightness --json`, `brightness N --device ID
              --no-show`; /sys/class/backlight through logind, no root)
      toggle  ~/.local/bin/brightness-toggle (this PC's DDC/CI monitor, Alt+Q / Alt+Z; read with
              ddcutil on the bus that script remembers, skipped while it runs) - unchanged
      osd     no laptop panel and no brightness-toggle: the first DDC/CI monitor the OSD finds
              (`--ddc`, ~1 s, looked up once per 10 min) as `ddc:BUS`
    None of them: the slider is greyed out."""
    id, title, icon = "brightness", "Brightness", "sun"
    _cache = (0.0, None)
    _backend = (0.0, None)          # (time, ("osd", device id) | ("toggle",) | None)
    _ddc_at = 0.0

    _detected = False

    @classmethod
    def backend(cls, fresh=False):
        t, b = cls._backend
        if not fresh and t and time.time() - t < 60:
            return b
        b = None
        j = _osd_devices()
        if j and j.get("default"):
            b = ("osd", j["default"])
            if j.get("level") is not None:
                Brightness._cache = (time.time(), int(j["level"]))
        elif os.access(os.path.join(BIN, "brightness-toggle"), os.X_OK):
            b = ("toggle",)
        elif osd_command():
            old = cls._backend[1]
            if old and old[0] == "osd" and time.time() - cls._ddc_at < 600:
                b = old
            else:
                cls._ddc_at = time.time()
                j = _osd_devices(ddc=True) or {}
                d = next((d for d in j.get("devices", []) if str(d.get("id", "")).startswith("ddc:")), None)
                if d:
                    b = ("osd", d["id"])
                    if d.get("level") is not None:
                        Brightness._cache = (time.time(), int(d["level"]))
        cls._backend = (time.time(), b)
        return b

    def _bus(self):
        rt = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        path = os.path.join(rt, "brightness-toggle.bus")
        try:
            with open(path) as f:
                return f.read().strip()
        except OSError:
            pass
        if Brightness._detected or not shutil.which("ddcutil"):
            return ""
        Brightness._detected = True        # look the monitor up once, like the script does
        rc, out = _run(["ddcutil", "detect", "--brief"], timeout=10)
        m = re.search(r"I2C bus:\s*/dev/i2c-(\d+)", out)
        if not m:
            return ""
        try:
            with open(path, "w") as f:
                f.write(m.group(1) + "\n")
        except OSError:
            pass
        return m.group(1)

    def _value(self):
        b = self.backend()
        if b is None:
            return None
        if b[0] == "osd":
            j = _osd_devices(ddc=b[1].startswith("ddc:")) or {}
            d = next((d for d in j.get("devices", []) if d.get("id") == b[1]), None)
            return int(d["level"]) if d and d.get("level") is not None else None
        bus = self._bus()
        if not bus or not shutil.which("ddcutil"):
            return None
        import fcntl
        rt = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        try:
            fd = os.open(os.path.join(rt, "brightness-toggle.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            return None
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return None                 # the toggle script is talking to the monitor
            rc, out = _run(["ddcutil", "--bus", bus, "--skip-ddc-checks", "--brief", "--terse",
                            "getvcp", "10"], timeout=3)
        finally:
            os.close(fd)
        m = re.search(r"^VCP\s+\S+\s+\S+\s+(\d+)", out, re.M)
        return int(m.group(1)) if m else None

    def set_value(self, pct):
        """Set the monitor's brightness (slider).  Coalesced by the daemon."""
        pct = max(0, min(100, int(pct)))
        if STUB:
            _stub_write("brightness.value", pct)
            return pct
        # the SAME path as Settings > Display (nfua-settings brightness.write) and Alt+Q / Alt+Z:
        # `brightness-toggle N` takes the flock, finds the bus, writes and reads back; it steps
        # aside (exit 0) while another brightness command holds the lock, so read back once
        b = self.backend()
        if b is None:
            return None
        if b[0] == "osd":
            rc, _out = _run([osd_command(), "brightness", str(pct), "--device", b[1], "--no-show"], timeout=15)
            if rc != 0:
                return None
            Brightness._cache = (time.time(), pct)
            return pct
        exe = os.path.join(BIN, "brightness-toggle")
        rc, _out = _run([exe, str(pct)], timeout=15)
        if rc != 0:
            return None
        now = self._value()
        if now is not None and now != pct:
            time.sleep(0.2)
            _run([exe, str(pct)], timeout=15)
        Brightness._cache = (time.time(), pct)
        return pct

    def value(self, fresh=False):
        """Current brightness 0..100, or None."""
        if STUB:
            try:
                return int(_stub_read("brightness.value", "60"))
            except ValueError:
                return 60
        st = self._read(fresh)
        return Brightness._cache[1] if st.get("available") else None

    def _read(self, fresh=False):
        t, v = Brightness._cache
        if fresh or v is None or time.time() - t > 20:
            nv = self._value()
            if nv is not None:
                v = nv
                Brightness._cache = (time.time(), v)
        if v is None:
            return self.state(None, "Brightness", available=False)
        return self.state(v > 80, f"{v} %")

    def _activate(self, current):
        b = self.backend()
        if b and b[0] == "osd":                  # the sun button: 100 % <-> 60 % like Alt+Q
            v = Brightness._cache[1]
            self.set_value(60 if v is not None and v > 80 else 100)
        elif b:
            _run([os.path.join(BIN, "brightness-toggle")], timeout=8)
        return self._read(fresh=True)


def _audio_tool():
    """"wpctl" (PipeWire), else "pactl" (PulseAudio or pipewire-pulse), else None."""
    for t in ("wpctl", "pactl"):
        if shutil.which(t):
            return t
    return None


def _pactl_mute(kind):
    """kind "sink" | "source": True / False, None = no such device."""
    rc, out = _run(["pactl", f"get-{kind}-mute", f"@DEFAULT_{kind.upper()}@"], timeout=2)
    if rc != 0 or "Mute:" not in out:
        return None
    return "yes" in out.split("Mute:", 1)[1].split()[:1]


class Mic(Tile):
    """Default source mute: PipeWire (wpctl), else PulseAudio (pactl).  No microphone = greyed,
    "No microphone"."""
    id, title, icon, icon_off = "mic", "Microphone", "mic", "mic_off"
    settings = app_cmd("nfua-sound", "--tab", "recording")   # the Sound dialog, Recording tab

    def read(self):
        if STUB:
            on = _stub_read(self.id, "1") == "1"
            return self.state(on, "Microphone" if on else "Mic muted")
        return self._read()

    def _read(self):
        on = None
        if shutil.which("wpctl"):
            rc, out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"], timeout=2)
            if rc == 0 and "Volume" in out:
                on = "MUTED" not in out
        if on is None and shutil.which("pactl"):
            m = _pactl_mute("source")
            if m is not None:
                on = not m
        if on is None:
            return self.state(None, "No microphone", available=False)
        return self.state(on, "Microphone" if on else "Mic muted")

    def activate(self, current):
        if STUB:
            _stub_log(f"activate mic {current}")
            _stub_write(self.id, "0" if current else "1")
            return self.read()
        if _audio_tool() == "wpctl":
            rc, _o = _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "0" if not current else "1"], timeout=2)
            if rc == 0:
                return self._read()
        if shutil.which("pactl"):
            _run(["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "0" if not current else "1"], timeout=2)
        return self._read()


class Dnd(Tile):
    """Focus assist: toasts held back (critical ones still show), history kept; also on
    while an app holds an Inhibit() on our notification server or a HoldFocusAssist() (Game
    Mode: "On (Game Mode)").  A click toggles the user's own setting only."""
    id, title, icon = "dnd", "Focus assist", "dnd"
    threaded = False
    settings = NOTIFY_SETTINGS          # Notifications & actions page of the Settings app

    def read(self):
        on = self.ctx.dnd_active()
        st = self.state(on, "Focus assist")
        own = bool(self.ctx.settings.get("dnd"))
        until = self.ctx.settings.get("dnd_until") or 0
        holds = self.ctx.focus_holds() if hasattr(self.ctx, "focus_holds") else []
        if on and own and until:            # timed: "until 15:30"
            from nfua_common import fmt
            st["sub"] = "until " + fmt.time(until)
        elif on and not own and holds:      # only held by an app: "On (Game Mode)"
            st["sub"] = "On (" + ", ".join(dict.fromkeys(holds)) + ")"
        return st

    def activate(self, current):
        self.ctx.set_dnd(not self.ctx.settings.get("dnd"))
        return self.read()


class Ventilation(Tile):
    """A Home Assistant on/off entity of the user's own (home-assistant.json "switch", e.g. a fan
    or an input_boolean; fine to switch without asking) with an optional CO2 reading under it
    ("co2").  The token is read from the "token_file" for each request and never printed.
    No home-assistant.json = the tile is unavailable (it is not pinned by default)."""
    id, title, icon = "ventilation", "Ventilation", "fan"

    def _req(self, method, path, body=None, cfg=None):
        cfg = cfg if cfg is not None else ha_config()
        if not cfg:
            return None
        try:
            with open(cfg["token_file"]) as f:
                token = f.read().strip()
        except OSError:
            return None
        data = json.dumps(body).encode() if body is not None else None
        for base in cfg["urls"]:
            req = urllib.request.Request(base + path, data=data, method=method, headers={
                "Authorization": "Bearer " + token, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=2.5) as r:
                    return json.loads(r.read() or b"null")
            except Exception:
                continue
        return None

    def _read(self):
        cfg = ha_config()
        ent = cfg.get("switch")
        if not ent:
            return self.state(None, available=False)
        r = self._req("GET", f"/api/states/{ent}", cfg=cfg)
        if not isinstance(r, dict) or r.get("state") not in ("on", "off"):
            return self.state(None, cfg.get("title"), available=False)
        st = self.state(r["state"] == "on", cfg.get("title"))
        if cfg.get("co2"):
            c = self._req("GET", f"/api/states/{cfg['co2']}", cfg=cfg)
            try:
                ppm = int(round(float(c.get("state"))))
                st["sub"] = f"{ppm} ppm"
                st["warn"] = ppm >= CO2_HIGH
            except (AttributeError, TypeError, ValueError):
                pass
        return st

    def _activate(self, current):
        cfg = ha_config()
        ent = cfg.get("switch")
        if ent:
            svc = "turn_off" if current else "turn_on"
            self._req("POST", f"/api/services/{ent.split('.')[0]}/{svc}", {"entity_id": ent}, cfg=cfg)
        return self._read()


class Network(Tile):
    """NetworkManager's state: lit while connected, label = the active connection's name.
    A click opens Settings > Network & Internet > Status.
    State by event (events.py: NetworkManager's StateChanged / PropertiesChanged)."""
    id, title, icon, icon_off = "network", "Network", "network", "network_off"
    opens = True
    close_first = True
    settings = app_cmd("nfua-settings", "--page", "network")

    def read(self):
        if STUB:
            raw = _stub_read("network.nmcli", "")       # a whole nmcli answer: the real rules
            if raw:
                return self._from(raw)
            name = _stub_read("network", "")
            return self.state(bool(name), name or "Not connected",
                              icon="net:" + ("wired" if name else "disconnected"))
        return self._read()

    def _from(self, text):
        """The tile from the taskbar's nmcli query (netstate.py): picture of the user's Tray-Net set
        (icon "net:<name>", slot actioncenter.net.<name>), label = the connection's name."""
        import netstate
        st = netstate.parse(text)
        if not st["ok"]:
            return None
        return self.state(bool(netstate.active(st)), netstate.label(st), icon="net:" + netstate.icon(st))

    def _read(self):
        import netstate
        rc, out = _run(["/bin/sh", "-c", netstate.READ], timeout=4)
        st = self._from(out) if rc == 0 else None
        if st is not None:
            return st
        rc, out = _run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"], timeout=2)
        if rc != 0:
            return self.state(None, available=False)
        names = [ln.split(":")[0].replace("\\:", ":") for ln in out.splitlines()
                 if ln and ":loopback:" not in ln and not ln.endswith(":lo")]
        return self.state(bool(names), names[0] if names else "Not connected")

    def activate(self, current):
        if STUB:
            _stub_log("activate network")
            return None
        spawn(self.settings)
        return None


def devices_args():
    """Devices and Printers (nfua-devices) through the app table, or None when not installed."""
    try:
        from nfua_common import apps
        return apps.run_args("nfua-devices")
    except Exception:          # an older library without the app table
        p = os.path.join(BIN, "nfua-devices")
        return [p] if os.access(p, os.X_OK) else None


class Bluetooth(Tile):
    """BlueZ's adapter on / off (bluetooth.py).  Not shown when there is no adapter.  Right-click
    opens Devices and Printers.  State by event (events.py: org.bluez signals)."""
    id, title, icon, icon_off = "bluetooth", "Bluetooth", "bluetooth", "bluetooth_off"

    @property
    def settings(self):
        return devices_args()

    def present(self):
        import bluetooth
        return bluetooth.present()

    def read(self):                 # stand-in BlueZ in tests, never the stub files
        import bluetooth
        st = bluetooth.state()
        if self.ctx is not None and hasattr(self.ctx, "bt_read"):
            self.ctx.bt_read(st)
        return self.state(st["powered"] if st["present"] else None, available=st["present"])

    def activate(self, current):
        import bluetooth
        try:
            st = bluetooth.set_powered(not current)
        except Exception as e:
            _log_err("bluetooth", e)
            return None
        if self.ctx is not None and hasattr(self.ctx, "bt_read"):
            self.ctx.bt_read(st)
        return self.state(st["powered"] if st["present"] else None, available=st["present"])


class Connect(Tile):
    """Connect quick action: opens the Connect pane inside the panel (paired
    headphones / controllers / speakers, one-click connect / disconnect, "Pair a new device")."""
    id, title, icon = "connect", "Connect", "connect"
    toggle = False
    threaded = False
    pane = True

    @property
    def settings(self):
        return devices_args()

    def present(self):
        import bluetooth
        return bluetooth.present()

    def read(self):
        return self.state(None)

    def activate(self, current):
        return None


# ---------------------------------------------------------------------------- laptop tiles
def _app_args(new, *args):
    try:
        from nfua_common import apps
        return apps.run_args(new, *args)
    except Exception:
        return None


class _Hardware(Tile):
    """A tile shown only when this PC has the hardware (sysfs under $NFUA_AC_SYSFS, checked at
    most every 30 s).  In stub tests: <stub>/<id>.present = "1"."""
    _seen = None

    def present(self):
        if STUB:
            return _stub_read(self.id + ".present", "0") == "1"
        t, v = self._seen or (0.0, False)
        if time.time() - t > 30:
            v = bool(self._probe())
            self._seen = (time.time(), v)
        return v

    def _probe(self):
        return False


class Wifi(_Hardware):
    """NetworkManager's Wi-Fi radio on / off (`nmcli radio wifi`); label = the Wi-Fi network in use.
    Shown when a wireless interface exists.  State by event (NetworkManager signals)."""
    id, title, icon, icon_off = "wifi", "Wi-Fi", "wifi", "wifi_off"

    @property
    def settings(self):
        return _app_args("nfua-settings", "--page", "network")

    def _probe(self):
        import glob
        return glob.glob(os.path.join(SYSFS, "class", "net", "*", "wireless")) and shutil.which("nmcli")

    def _read(self):
        rc, out = _run(["nmcli", "-t", "radio", "wifi"], timeout=2)
        if rc != 0:
            return self.state(None, available=False)
        on = out.strip() == "enabled"
        name = ""
        if on:
            rc, out = _run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"], timeout=2)
            for ln in out.splitlines():
                if ln.endswith(":802-11-wireless"):
                    name = ln.rsplit(":", 1)[0].replace("\\:", ":")
                    break
        return self.state(on, name or "Wi-Fi")

    def _activate(self, current):
        _run(["nmcli", "radio", "wifi", "off" if current else "on"], timeout=5)
        return self._read()


class Airplane(_Hardware):
    """Airplane mode: Wi-Fi, Bluetooth and mobile broadband off together, then back AS THEY WERE.
    The logic is the shell's one Airplane mode, nfua_common.airplane (0.2.34; the taskbar flyout and
    Network Settings use the same): the radios' state is saved first (one snapshot for the shell,
    ~/.local/share/nfua/shell/airplane.json; this tile's old airplane.json in its data folder is moved
    there once), then `rfkill block all` AND NetworkManager's switches off; off brings back only what
    was on. Without a working rfkill: NetworkManager's switches plus BlueZ's adapter power through
    bluetooth.py (the hook below). Shown when the kernel lists radios (/sys/class/rfkill)."""
    id, title, icon = "airplane", "Airplane mode", "airplane"

    @property
    def settings(self):
        return _app_args("nfua-settings", "--page", "network")

    def _probe(self):
        from nfua_common import airplane
        return airplane.radios(SYSFS)

    @staticmethod
    def radios():
        """[{"idx", "type", "name", "soft", "hard"}] of the kernel's radios (sysfs, read only)."""
        from nfua_common import airplane
        return airplane.radios(SYSFS)

    @staticmethod
    def saved_path():
        from nfua_common import airplane
        return airplane.snapshot_path()

    @staticmethod
    def old_path():
        """Where this tile kept the snapshot before 0.2.34 (moved to the shared place once)."""
        import store
        return os.path.join(store.data_dir(), "airplane.json")

    def _read(self):
        from nfua_common import airplane
        on = airplane.state(SYSFS)
        if on is None:
            return self.state(None, available=False)
        return self.state(on)

    def _activate(self, current):
        from nfua_common import airplane
        try:
            airplane.set_mode(not current, sysfs=SYSFS, bluez=self._bluez, old=self.old_path())
        except Exception as e:            # never a broken tile: the state is read back either way
            _log_err("airplane", e)
        return self._read()

    @staticmethod
    def _bluez(on):
        """BlueZ adapter power: set to ON and return what it was (True / False), None without an
        adapter or when the change is refused (bluetooth.py's own gate: tests, automation sessions)."""
        try:
            import bluetooth
            st = bluetooth.state()
            if not st.get("present"):
                return None
            was = bool(st.get("powered"))
            if was != on:
                bluetooth.set_powered(on)
            return was
        except Exception as e:
            _log_err("airplane: bluetooth", e)
            return None


class BatterySaver(_Hardware):
    """Battery saver = power-profiles-daemon's "power-saver" profile (`powerprofilesctl`); off =
    "balanced".  Shown on a PC with a system battery (not a mouse's) and the daemon's tool.
    Right-click opens Power Options."""
    id, title, icon = "battery_saver", "Battery saver", "battery_saver"

    @property
    def settings(self):
        return _app_args("nfua-power")

    def _probe(self):
        import glob
        for d in glob.glob(os.path.join(SYSFS, "class", "power_supply", "*")):
            try:
                with open(os.path.join(d, "type")) as f:
                    if f.read().strip() != "Battery":
                        continue
                scope = ""
                if os.path.exists(os.path.join(d, "scope")):
                    with open(os.path.join(d, "scope")) as f:
                        scope = f.read().strip()
                if scope != "Device":
                    return bool(shutil.which("powerprofilesctl"))
            except OSError:
                pass
        return False

    def _read(self):
        rc, out = _run(["powerprofilesctl", "get"], timeout=3)
        if rc != 0:
            return self.state(None, available=False)
        return self.state(out.strip() == "power-saver")

    def _activate(self, current):
        _run(["powerprofilesctl", "set", "balanced" if current else "power-saver"], timeout=5)
        return self._read()


class NightLight(Tile):
    """Night light (warmer colour, the OSD's `nightlight`): click = `osd nightlight toggle`, state =
    `osd nightlight status --json` ({on, why manual|schedule|off, level, schedule, next_change}).
    Shown when the OSD is installed.  No events: read on open and every few seconds while the panel
    is open (actioncenter._poll_open).  Right-click = Settings > Night light."""
    id, title, icon = "nightlight", "Night light", "night"
    _seen = None

    @property
    def settings(self):
        return _app_args("nfua-settings", "--page", "nightlight")

    def present(self):
        if STUB:
            return _stub_read(self.id + ".present", "0") == "1"
        t, v = self._seen or (0.0, False)
        if time.time() - t > 30:
            v = bool(osd_command())
            self._seen = (time.time(), v)
        return v

    def _status(self):
        if STUB and not os.environ.get("NFUA_AC_OSD"):
            return None                  # a test without a stand-in OSD never asks the real one
        osd = osd_command()
        if not osd:
            return None
        rc, out = _run([osd, "nightlight", "status", "--json"], timeout=4)
        try:
            st = json.loads(out) if rc == 0 else None
        except ValueError:
            return None
        return st if isinstance(st, dict) else None

    def read(self):                  # a stand-in OSD in tests ($NFUA_AC_OSD), never the stub files
        st = self._status()
        if st is None:
            return self.state(None, available=False)
        out = self.state(bool(st.get("on")))
        nxt = st.get("next_change") or ""
        if st.get("why") == "schedule" and len(nxt) >= 16:
            # "until 07:00" / "from 21:30": the schedule's next change, as the shell writes times
            try:
                import datetime as dt
                from nfua_common import fmt
                when = fmt.time(dt.datetime.fromisoformat(nxt).timestamp())
            except Exception:
                when = nxt[11:16]
            out["sub"] = ("until " if st.get("on") else "from ") + when
        return out

    def activate(self, current):
        osd = osd_command()
        if not osd or (STUB and not os.environ.get("NFUA_AC_OSD")):
            return None
        _run([osd, "nightlight", "toggle"], timeout=8)
        return self.read()


def _log_err(what, e):
    try:
        import actioncenter
        actioncenter.log(f"{what}: {e}")
    except Exception:
        pass


class Clipboard(Tile):
    """Opens the Win+V clipboard history."""
    id, title, icon = "clipboard", "Clipboard", "clipboard"
    toggle = False
    threaded = False
    close_first = True

    def read(self):
        return self.state(None)

    def activate(self, current):
        spawn(app_cmd("nfua-clipboard", "--show"))
        return None


def home_glance():
    """Room climate for the header: {"temp": 22.4, "hum": 41, "co2": 493} (missing = unknown)."""
    if STUB:
        try:
            return json.loads(_stub_read("glance", "{}"))
        except ValueError:
            return {}
    cfg = ha_config()
    v = Ventilation(None)
    out = {}
    for key, name in (("temp", "temperature"), ("hum", "humidity"), ("co2", "co2")):
        ent = cfg.get(name)
        if not ent:
            continue
        r = v._req("GET", f"/api/states/{ent}", cfg=cfg)
        try:
            out[key] = float(r.get("state"))
        except (AttributeError, TypeError, ValueError):
            pass
    return out


class _Action(Tile):
    toggle = False
    threaded = False
    args = []

    def read(self):
        return self.state(None)

    def activate(self, current):
        spawn(self.args)
        return None


class Snip(_Action):
    id, title, icon = "snip", "Screen snip", "snip"
    close_first = True
    args = app_cmd_first(SNIP_NAMES)


class ScreenOff(_Action):
    """Turns the screens off: X11 DPMS (`xset dpms force off`; any key / mouse move wakes them).
    A PC with its own ~/.local/bin/screen-off-keyonly (this one: only a key wakes it) keeps it."""
    id, title, icon = "screen_off", "Screen off", "screen_off"
    close_first = True

    @property
    def args(self):
        own = os.path.join(BIN, "screen-off-keyonly")
        return [own] if os.access(own, os.X_OK) else ["xset", "dpms", "force", "off"]


class Settings(_Action):
    id, title, icon = "settings", "All settings", "settings"
    args = app_cmd("nfua-settings")


class TaskManager(_Action):
    """Opens the Task Manager (nfua-taskmgr)."""
    id, title, icon = "taskmgr", "Task Manager", "pulse"
    args = app_cmd("nfua-taskmgr", "--show")


class Search(_Action):
    """Opens Search (nfua-search, Win+S)."""
    id, title, icon = "search", "Search", "search"
    close_first = True
    args = app_cmd("nfua-search", "--show")


ALL = [Settings, Network, Wifi, Airplane, BatterySaver, Dnd, Snip, Compositor, Ventilation, Mic, ScreenOff,
       Clipboard, Bluetooth, Connect, NightLight, Brightness, TaskManager, Search]
# Wi-Fi, Airplane mode, Battery saver, Bluetooth and Connect are pinned by default but only shown
# on a PC with that hardware (a wireless card, radios, a battery, a Bluetooth adapter)
# unpinned by default ("+ Add" in edit mode): the compositor tile (zero-compositor default),
# the brightness tile (the panel has a slider), Task Manager (the header's CPU / RAM / GPU line
# opens it), Search (typing + Enter hands over to it) and Ventilation (needs the user's own
# home-assistant.json)
# the default before v3 (tiles at the top), to tell an untouched list from an edited one
OLD_DEFAULT_ORDER = ["compositor", "ventilation", "dnd", "mic", "snip", "screen_off", "clipboard", "settings"]
DEFAULT_ORDER = [c.id for c in ALL if c not in (Compositor, Brightness, TaskManager, Search, Ventilation)]


# ---------------------------------------------------------------------------- system load
_cpu_prev = None


def _cpu_times():
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:9]]
    return sum(v), v[3] + v[4]                  # total, idle + iowait


def system_load():
    """{"cpu": 12, "ram": 31, "gpu": 5} in percent for the header line (missing = unknown).
    CPU is the load since the previous call (the first call samples for 0.15 s)."""
    global _cpu_prev
    if STUB:
        try:
            return json.loads(_stub_read("load", "{}"))
        except ValueError:
            return {}
    out = {}
    try:
        cur = _cpu_times()
        if _cpu_prev is None:
            _cpu_prev = cur
            time.sleep(0.15)
            cur = _cpu_times()
        dt, di = cur[0] - _cpu_prev[0], cur[1] - _cpu_prev[1]
        _cpu_prev = cur
        if dt > 0:
            out["cpu"] = round(100 * (1 - di / dt))
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, _, rest = line.partition(":")
                if k in ("MemTotal", "MemAvailable"):
                    mem[k] = int(rest.split()[0])
        if mem.get("MemTotal"):
            out["ram"] = round(100 * (1 - mem.get("MemAvailable", 0) / mem["MemTotal"]))
    except (OSError, ValueError, IndexError):
        pass
    gpu = gpu_busy()
    if gpu is not None:
        out["gpu"] = gpu
    return out


GPU_ASLEEP = ("suspended", "suspending")     # runtime_status of a powered-down card: load 0, not read
GPU_SKIP = ("error",)                         # a card stuck in a failed resume: no number at all


def _gpu_env():
    """The root nfua_common.gpu reads under: $NFUA_GPU_ROOT, else the folder above SYSFS ("/" for
    the real /sys; the tests' stand-in tree has sys/ and proc/ side by side)."""
    return {"NFUA_GPU_ROOT": os.environ.get("NFUA_GPU_ROOT") or os.path.dirname(SYSFS.rstrip("/")) or "/"}


def nvidia_state():
    """None: NVIDIA's own driver drives no card (nfua_common.gpu.nvidia_present: a loaded driver
    with a GPU, not a bare /dev/nvidiactl or an installed nvidia-smi); "asleep": every NVIDIA
    device is in runtime suspend (power/runtime_status, read without waking it); "unavailable":
    every one is stuck in "error"; else "awake"."""
    from nfua_common import gpu
    env = _gpu_env()
    cs = gpu.cards(env)
    if not gpu.nvidia_present(env, cs):
        return None
    status = [c["power"] for c in gpu.nvidia_cards(cs)]
    slots = {c["slot"] for c in gpu.nvidia_cards(cs) if c["slot"]}
    try:
        for bus in os.listdir(gpu.path(env, "proc/driver/nvidia/gpus")):
            if bus.lower() not in slots:       # a GPU without a DRM card: its PCI device's status
                try:
                    with open(gpu.path(env, "sys/bus/pci/devices", bus.lower(), "power", "runtime_status")) as f:
                        status.append(f.read().strip())
                except OSError:
                    status.append(None)
    except OSError:
        pass
    if status and all(st in GPU_SKIP for st in status):
        return "unavailable"
    return "asleep" if status and all(st in GPU_ASLEEP + GPU_SKIP for st in status) else "awake"


def _gpu_busy_files(dev):
    """Candidate sysfs busy-percent files for a DRM card (AMD gpu_busy_percent, Intel gt_busy_percent)."""
    out = []
    for name in ("gpu_busy_percent", "gt_busy_percent"):
        p = os.path.join(dev, name)
        if os.path.exists(p):
            out.append(p)
    gt_root = os.path.join(dev, "gt")
    try:
        for gt in sorted(os.listdir(gt_root)):
            p = os.path.join(gt_root, gt, "gt_busy_percent")
            if os.path.exists(p):
                out.append(p)
    except OSError:
        pass
    try:
        for tile in sorted(t for t in os.listdir(dev) if t.startswith("tile")):
            tdir = os.path.join(dev, tile)
            for gt in sorted(os.listdir(tdir)):
                p = os.path.join(tdir, gt, "gt_busy_percent")
                if os.path.exists(p):
                    out.append(p)
    except OSError:
        pass
    return out


class _NvmlUtil(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


_nvml = None
_nvml_init = False
_nvml_fail_at = -1e9
_nvml_smi_at = -1e9


def _nvml_busy():
    """Read NVIDIA GPU utilization in-process via libnvidia-ml.so.1 (zero subprocess spawns)."""
    global _nvml, _nvml_init, _nvml_fail_at
    now = time.monotonic()
    if not _nvml_init and now - _nvml_fail_at < 60.0:
        return None
    try:
        if _nvml is None:
            lib = ctypes.CDLL(ctypes.util.find_library("nvidia-ml") or "libnvidia-ml.so.1")
            lib.nvmlInit_v2.restype = ctypes.c_int
            lib.nvmlDeviceGetCount_v2.argtypes = [ctypes.POINTER(ctypes.c_uint)]
            lib.nvmlDeviceGetCount_v2.restype = ctypes.c_int
            lib.nvmlDeviceGetHandleByIndex_v2.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
            lib.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
            lib.nvmlDeviceGetUtilizationRates.argtypes = [ctypes.c_void_p, ctypes.POINTER(_NvmlUtil)]
            lib.nvmlDeviceGetUtilizationRates.restype = ctypes.c_int
            _nvml = lib
        if not _nvml_init:
            if _nvml.nvmlInit_v2() != 0:
                _nvml_fail_at = now
                return None
            _nvml_init = True
        cnt = ctypes.c_uint()
        if _nvml.nvmlDeviceGetCount_v2(ctypes.byref(cnt)) != 0 or cnt.value == 0:
            return None
        vals = []
        handle = ctypes.c_void_p()
        util = _NvmlUtil()
        for idx in range(cnt.value):
            if _nvml.nvmlDeviceGetHandleByIndex_v2(idx, ctypes.byref(handle)) == 0:
                if _nvml.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(util)) == 0:
                    vals.append(int(util.gpu))
        return max(vals) if vals else None
    except (OSError, AttributeError):
        _nvml_fail_at = now
        return None


def gpu_busy():
    """GPU load in percent: NVIDIA (in-process NVML on real /sys, test stand-in nvidia-smi), else
    the kernel's gpu_busy_percent / gt_busy_percent (AMD / Intel), else None.
    A sleeping card is never woken (audit H-09)."""
    global _nvml_smi_at
    vals = []
    nv = nvidia_state()
    if nv == "awake":
        real_sys = SYSFS == "/sys" and not STUB and not os.environ.get("NFUA_GPU_ROOT")
        if real_sys:
            busy = _nvml_busy()
            if busy is not None:
                return busy
        if (not real_sys or time.monotonic() - _nvml_smi_at >= 30.0) and shutil.which("nvidia-smi"):
            _nvml_smi_at = time.monotonic()
            rc, txt = _run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], timeout=2)
            try:
                if rc == 0:
                    return int(txt.strip().splitlines()[0])
            except (ValueError, IndexError):
                pass
    elif nv == "asleep":
        vals.append(0)                        # a sleeping NVIDIA card: 0 %, nothing run
    base = os.path.join(SYSFS, "class", "drm")
    try:
        names = sorted(n for n in os.listdir(base) if n.startswith("card") and n[4:].isdigit())
    except OSError:
        names = []
    for n in names:
        dev = os.path.join(base, n, "device")
        files = _gpu_busy_files(dev)
        if not files:                             # stat only: a card without busy-percent files is skipped
            continue
        try:
            with open(os.path.join(dev, "power", "runtime_status")) as fh:
                rs = fh.read().strip()
        except OSError:
            rs = ""
        if rs in GPU_SKIP:
            continue
        if rs in GPU_ASLEEP:
            vals.append(0)
            continue
        for f in files:
            try:
                with open(f) as fh:
                    vals.append(int(fh.read().strip()))
            except (OSError, ValueError):
                pass
    return max(vals) if vals else None


# ---------------------------------------------------------------------------- volume
def read_volume():
    """(volume 0..1.5, muted) of the default sink, or None."""
    if STUB:
        try:
            v, m = _stub_read("volume", "0.30 0").split()
            return float(v), m == "1"
        except ValueError:
            return 0.3, False
    if shutil.which("wpctl"):
        rc, out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=2)
        m = re.search(r"Volume:\s*([\d.]+)", out)
        if rc == 0 and m:
            return float(m.group(1)), "MUTED" in out
    if shutil.which("pactl"):                 # PulseAudio: "Volume: front-left: 19661 /  30% / ..."
        rc, out = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], timeout=2)
        m = re.search(r"(\d+)%", out)
        if rc == 0 and m:
            return int(m.group(1)) / 100, bool(_pactl_mute("sink"))
    return None                               # no audio device: the slider is greyed out


def set_volume(v):
    v = max(0.0, min(1.0, v))
    if STUB:
        old = read_volume() or (0, False)
        _stub_write("volume", f"{v:.2f} {1 if old[1] else 0}")
        return
    if _audio_tool() == "wpctl":
        rc, _o = _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{v:.2f}"], timeout=2)
        if rc == 0:
            return
    if shutil.which("pactl"):
        _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{round(v * 100)}%"], timeout=2)


def set_mute(on):
    if STUB:
        old = read_volume() or (0.3, False)
        _stub_write("volume", f"{old[0]:.2f} {1 if on else 0}")
        _stub_log(f"mute {on}")
        return
    if _audio_tool() == "wpctl":
        rc, _o = _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if on else "0"], timeout=2)
        if rc == 0:
            return
    if shutil.which("pactl"):
        _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if on else "0"], timeout=2)
