"""The resident handler: holds logind's block inhibitor for the power, suspend and hibernate keys
and the lid for its whole life (so logind never powers off on the key), does what the settings
say when the power / sleep button is pressed or the lid is closed, keeps the display and sleep
timeouts (per power source on a laptop) and turns battery saver on at the chosen battery level.

Event-driven only (GLib main loop): the X connection (raw key presses of the ACPI button devices,
idle alarms), UPower's PropertiesChanged signals (lid, power source, battery level), the command
socket, a file monitor on the settings file, SIGTERM / SIGINT. No timer runs while nothing happens.
On a desktop (no lid, no battery) the UPower part never acts."""

import json
import os
import re
import signal
import subprocess
import sys
import time

import power
import cooling
from power import APP, KEYS, WHO, WHY, KEYS_WHAT, IDLE_WHY

from nfua_common import automation, cli, config, instance
from nfua_common.gtk.instance import GLibLineServer


def fd_add(GLib, fd, cond, cb, *data):
    try:
        gi_unix = __import__("gi.repository.GLibUnix", fromlist=["GLibUnix"])
        return gi_unix.fd_add_full(GLib.PRIORITY_DEFAULT, fd, cond, cb, *data)
    except (ImportError, AttributeError):
        return GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, fd, cond, cb, *data)


def signal_add(GLib, sig, cb):
    try:
        gi_unix = __import__("gi.repository.GLibUnix", fromlist=["GLibUnix"])
        return gi_unix.signal_add(GLib.PRIORITY_HIGH, sig, cb)
    except (ImportError, AttributeError):
        return GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, cb)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


def which(name):
    """A program by name on PATH; outside a test, ~/.local/bin as a last resort."""
    for d in os.environ.get("PATH", "").split(":"):
        p = os.path.join(d or ".", name)
        if os.access(p, os.X_OK) and not os.path.isdir(p):
            return p
    if not power.in_test():
        p = os.path.join(os.path.expanduser("~"), ".local", "bin", name)
        if os.access(p, os.X_OK) and not os.path.isdir(p):
            return p
    return None


def notify(icon, text, urgent=False):
    return launch(["notify-send"] + (["-u", "critical"] if urgent else []) + ["-i", icon, "Power Options", text])[0]


def start_detached(argv, text):
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as e:
        return False, str(e)
    return True, text


def launch(argv):
    """Start a program detached (it outlives the handler); (ok, text)."""
    exe = argv[0] if os.path.isabs(argv[0]) and os.access(argv[0], os.X_OK) else which(argv[0])
    if not exe:
        return False, "%s not found" % argv[0]
    try:
        subprocess.Popen([exe] + list(argv[1:]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return False, str(e)
    return True, " ".join(argv)


def run_quiet(argv):
    exe = which(argv[0])
    if not exe:
        return False, "%s not found" % argv[0]
    try:
        r = subprocess.run([exe] + list(argv[1:]), capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr or "").strip()[:200] or " ".join(argv)


class Handler:
    def __init__(self):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.loop = GLib.MainLoop()
        self.live = False                      # the live USB session (set at run())
        self.cfg = config.Config(power.CFG, cli.effective(KEYS, {}))
        self.bus = power.safe_system_bus()
        self.keys_fd = None
        self.idle_fd = None
        self.started = time.time()
        self.presses = []
        self.last_press = {}
        self.alarms = {"display": 0, "sleep": 0}
        self.limits, self.armed = {"display": 0, "sleep": 0}, {}
        self.idle_fired = {"display": 0, "sleep": 0}
        self.xset_applied = None
        self.errors = []
        self.x = None
        self.x_watch = None
        self.up = power.upower(self.bus)
        self.lid_events = []
        self.lid_display_off = False
        self.saver = self._saver_load()
        self.auto_profile = self._auto_profile_load()
        self.warned = []
        self.bright_grab = {}
        self.bright_presses = 0
        self.active_plan = power.active_plan()
        self._last_cooling_key = None
        self.cooling_sync = None

    # ---- UPower: lid, power source, battery
    def on_battery(self):
        """On battery only on a laptop (a desktop's UPS reports OnBattery too, but has no battery
        rows in the window: its plugged-in times stay in force)."""
        return bool(self.up["on_battery"] and power.is_laptop(self.up))

    def cur(self, key, st=None):
        """The value in force for the current power source."""
        st = st or self.s()
        return st[power.key_for(key, self.on_battery())]

    def up_changed(self, *_a):
        old = self.up
        self.up = power.upower(self.bus)
        if self.up["lid_present"] and self.up["lid_closed"] != old["lid_closed"]:
            self.lid(self.up["lid_closed"])
        if (self.up["on_battery"], self.up["battery"]["present"]) != (old["on_battery"], old["battery"]["present"]):
            log("power source: %s" % ("battery" if self.on_battery() else "plugged in"))
            self.apply_all()
        elif self.up["battery"]["percent"] != old["battery"]["percent"]:
            self.check_saver()
        self.warn_battery(old)
        if power.is_laptop(self.up) != power.is_laptop(old):
            self.brightness_keys()

    def warn_battery(self, old):
        """Low / critical battery notifications (xfce4-power-manager's job): once per level, on battery.
        UPower itself does the critical action (its CriticalPowerAction) at the "action" level."""
        w, was = self.up["battery"]["warning"], old["battery"]["warning"]
        if w == was or not self.on_battery():
            return
        pct = self.up["battery"]["percent"]
        if w == "low" and was not in ("critical", "action"):
            self.warned.append("low")
            notify("battery-low", "Battery low: %d %% left. Plug in your PC." % round(pct or 0))
        elif w in ("critical", "action") and was not in ("critical", "action"):
            self.warned.append("critical")
            notify("battery-empty", "Battery very low: %d %% left. Plug in now or your PC will sleep or "
                   "shut down soon." % round(pct or 0), urgent=True)
        del self.warned[:-10]

    def brightness_keys(self):
        """On a laptop the handler takes XF86MonBrightnessUp / Down (xfce4-power-manager's job) and
        calls `nfua-osd brightness up|down`; a desktop leaves them alone."""
        if not self.x:
            return
        if power.is_laptop(self.up):
            if not self.x.grabbed:
                self.bright_grab = self.x.grab_brightness()
                log("brightness keys: %s" % self.bright_grab)
        elif self.x.grabbed:
            self.x.ungrab_brightness()
            self.bright_grab = {}

    def watch_upower(self):
        Gio = self.Gio
        for path in (power.UP_PATH, power.UP_DISPLAY):
            self.bus.signal_subscribe(power.UP, "org.freedesktop.DBus.Properties", "PropertiesChanged", path,
                                      None, Gio.DBusSignalFlags.NONE, self.up_changed)
        self.bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                  "/org/freedesktop/DBus", power.UP, Gio.DBusSignalFlags.NONE, self.up_changed)
        for ppd_bus, ppd_path in (("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
                                  ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles")):
            self.bus.signal_subscribe(ppd_bus, "org.freedesktop.DBus.Properties", "PropertiesChanged", ppd_path,
                                      None, Gio.DBusSignalFlags.NONE, lambda *_a: self.apply_all())

    def lid(self, closed):
        """The lid was closed / opened (logind leaves it to us: we hold handle-lid-switch)."""
        if closed:
            action = self.cur("lid")
            if self.xfpm_active():
                result, done = (True, "left to xfce4-power-manager (it still runs)"), "xfpm"
            else:
                docked = power.logind_prop("Docked", self.bus)
                if docked:                             # an external display / dock: logind's rule
                    rule = power.logind_prop("HandleLidSwitchDocked", self.bus) or "ignore"
                    action = {"suspend": "sleep", "hibernate": "hibernate", "poweroff": "shutdown",
                              "hybrid-sleep": "sleep", "suspend-then-hibernate": "sleep"}.get(rule, "nothing")
                    log("lid closed while docked: logind HandleLidSwitchDocked=%s -> %s" % (rule, action))
                if action in ("sleep", "hibernate") and not power.possible(action):
                    log("lid: %s is not possible here, turning the display off instead" % action)
                    action = "display_off"
                if action == "display_off":            # the built-in panel: the X server's DPMS
                    result = run_quiet(["xset", "dpms", "force", "off"])
                    self.lid_display_off = result[0]
                else:
                    result = self.do(action)
                done = action + (" (docked)" if docked else "")
        else:
            done = "display_on" if self.lid_display_off else "nothing"
            result = run_quiet(["xset", "dpms", "force", "on"]) if self.lid_display_off else (True, "nothing")
            self.lid_display_off = False
        entry = {"time": time.strftime("%H:%M:%S"), "lid": "closed" if closed else "opened",
                 "source": "battery" if self.on_battery() else "plugged in", "action": done,
                 "ok": result[0], "detail": result[1]}
        self.lid_events.append(entry)
        del self.lid_events[:-10]
        log("lid %s (%s): %s -> %s" % (entry["lid"], entry["source"], done, result[1]))

    # ---- battery saver: plan Power saver at or below the threshold on battery, back when plugged in
    def _saver_path(self):
        return os.path.join(power.folder("cache"), "saver.json")

    def _saver_load(self):
        try:
            with open(self._saver_path()) as f:
                d = json.load(f)
            return {"active": bool(d.get("active")), "previous_plan": d.get("previous_plan")}
        except (OSError, ValueError, AttributeError):
            return {"active": False, "previous_plan": None}

    def _saver_save(self):
        p = self._saver_path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + ".tmp", "w") as f:
                json.dump(self.saver, f)
            os.replace(p + ".tmp", p)
        except OSError as e:
            self.error("saver state: %s" % e)

    def check_saver(self, st=None):
        st = st or self.s()
        b = self.up["battery"]
        thr = st["saver_threshold"]
        if not self.saver["active"]:
            if not (self.on_battery() and b["present"] and thr and b["percent"] is not None and b["percent"] <= thr):
                return
            info = power.plans()
            if "power-saver" not in info.get("offered", []):
                return
            prev = info.get("active")
            if prev != "power-saver":
                ok, text = power.set_plan("power-saver")
                if not ok:
                    self.error("battery saver: " + text)
                    return
            self.saver = {"active": True, "previous_plan": prev if prev != "power-saver" else None}
            self._saver_save()
            log("battery saver on at %s %% (threshold %d %%), plan was %s" % (b["percent"], thr, prev))
            notify("battery-caution", "Battery saver is on: battery at %d %%. It turns off when you plug in."
                   % round(b["percent"]))
        elif not self.on_battery():
            prev = self.saver.get("previous_plan")
            info = power.plans()
            if prev and info.get("active") == "power-saver":       # the user did not pick another plan meanwhile
                ok, text = power.set_plan(prev)
                if not ok:
                    self.error("battery saver off: " + text)
            self.saver = {"active": False, "previous_plan": None}
            self._saver_save()
            log("battery saver off (plugged in), plan back to %s" % (prev or "unchanged"))

    # ---- AC <-> Battery Auto-Profile (M-123 #5; opt-in, battery-equipped machines only)
    def _auto_profile_path(self):
        return os.path.join(power.folder("cache"), "auto-profile.json")

    def _auto_profile_load(self):
        try:
            with open(self._auto_profile_path()) as f:
                d = json.load(f)
            return {
                "active": bool(d.get("active")),
                "previous_hz": dict(d.get("previous_hz") or {}),
                "previous_plan": d.get("previous_plan"),
                "applied_plan": d.get("applied_plan"),
            }
        except (OSError, ValueError, AttributeError):
            return {"active": False, "previous_hz": {}, "previous_plan": None, "applied_plan": None}

    def _auto_profile_save(self):
        p = self._auto_profile_path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + ".tmp", "w") as f:
                json.dump(self.auto_profile, f)
            os.replace(p + ".tmp", p)
        except OSError as e:
            self.error("auto-profile state: %s" % e)

    def _xrandr_cmd(self):
        return power.env("XRANDR") or "xrandr"

    def _read_xrandr_rates(self):
        """Return {output: {'mode': WxH, 'active': str, 'rate60': str|None}} for active connected outputs."""
        exe = which(self._xrandr_cmd()) if "/" not in self._xrandr_cmd() else self._xrandr_cmd()
        if not exe:
            return {}
        try:
            r = subprocess.run([exe, "--current"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return {}
        if r.returncode != 0:
            return {}
        out, cur = {}, None
        for line in r.stdout.splitlines():
            if line and not line[0].isspace():
                parts = line.split()
                cur = parts[0] if len(parts) >= 2 and parts[1] == "connected" else None
                continue
            if cur and "*" in line and cur not in out:
                tokens = line.split()
                if len(tokens) < 2:
                    continue
                mode = tokens[0]
                rates, active = [], None
                for tok in tokens[1:]:
                    raw = tok.rstrip("*+")
                    try:
                        val = float(raw)
                    except ValueError:
                        continue
                    rates.append((val, raw))
                    if "*" in tok:
                        active = (val, raw)
                if not active:
                    continue
                r60 = [raw for val, raw in rates if 58.5 <= val <= 61.5]
                best60 = min(r60, key=lambda s: abs(float(s) - 60.0)) if r60 else None
                out[cur] = {"mode": mode, "active_val": active[0], "active": active[1], "rate60": best60}
        return out

    def _set_output_rate(self, output, mode, rate_str):
        cmd = self._xrandr_cmd()
        return run_quiet([cmd, "--output", output, "--mode", mode, "--rate", str(rate_str)])

    def _restore_auto_profile(self):
        prev_hz = self.auto_profile.get("previous_hz") or {}
        if prev_hz:
            cur_outputs = self._read_xrandr_rates()
            for out, rec in prev_hz.items():
                if out in cur_outputs and rec.get("mode") and rec.get("rate"):
                    ok, text = self._set_output_rate(out, rec["mode"], rec["rate"])
                    if not ok:
                        self.error("auto-profile rate restore (%s): %s" % (out, text))
        prev_plan = self.auto_profile.get("previous_plan")
        applied_plan = self.auto_profile.get("applied_plan")
        if prev_plan:
            info = power.plans()
            if info.get("active") == applied_plan and prev_plan in (info.get("offered") or []):
                ok, text = power.set_plan(prev_plan)
                if not ok:
                    self.error("auto-profile plan restore: %s" % text)
        self.auto_profile = {"active": False, "previous_hz": {}, "previous_plan": None, "applied_plan": None}
        self._auto_profile_save()
        log("auto-profile restored (hz=%s, plan=%s)" % (prev_hz or "unchanged", prev_plan or "unchanged"))

    def check_auto_profile(self, st=None):
        st = st or self.s()
        has_bat = bool(self.up["battery"]["present"])
        enabled = bool(st.get("ac_battery_auto_profile")) and has_bat
        if not enabled:
            if self.auto_profile.get("active"):
                self._restore_auto_profile()
            return
        if self.on_battery() and not self.auto_profile.get("active"):
            saved_hz = {}
            for out, info in self._read_xrandr_rates().items():
                if info["active_val"] > 62.0 and info["rate60"]:
                    ok, text = self._set_output_rate(out, info["mode"], info["rate60"])
                    if ok:
                        saved_hz[out] = {"mode": info["mode"], "rate": info["active"]}
                    else:
                        self.error("auto-profile 60 Hz (%s): %s" % (out, text))
            pinfo = power.plans()
            offered = pinfo.get("offered") or []
            prev_plan = pinfo.get("active")
            target_plan = None
            if "power-saver" in offered and prev_plan != "power-saver":
                target_plan = "power-saver"
            elif "balanced" in offered and prev_plan == "performance":
                target_plan = "balanced"
            applied_plan = prev_plan
            if target_plan:
                ok, text = power.set_plan(target_plan)
                if ok:
                    applied_plan = target_plan
                else:
                    self.error("auto-profile plan (%s): %s" % (target_plan, text))
            self.auto_profile = {
                "active": True,
                "previous_hz": saved_hz,
                "previous_plan": prev_plan if target_plan else None,
                "applied_plan": applied_plan if target_plan else None,
            }
            self._auto_profile_save()
            log("auto-profile on battery (saved_hz=%s, plan=%s->%s)" % (saved_hz, prev_plan, applied_plan))
        elif not self.on_battery() and self.auto_profile.get("active"):
            self._restore_auto_profile()

    # ---- logind
    def inhibit(self, what, why):
        Gio, GLib = self.Gio, self.GLib
        r, fds = self.bus.call_with_unix_fd_list_sync(
            "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Inhibit",
            GLib.Variant("(ssss)", (what, WHO, why, "block")), GLib.VariantType("(h)"),
            Gio.DBusCallFlags.NONE, 5000, None, None)
        return fds.get(r.unpack()[0])

    def take_keys(self):
        """The block inhibitor for the keys and the lid; kept until the process ends."""
        self.keys_fd = self.inhibit(KEYS_WHAT, WHY)
        os.set_inheritable(self.keys_fd, False)
        log("inhibitor held: %s (fd %d)" % (KEYS_WHAT, self.keys_fd))

    def set_presentation(self, on):
        if on and self.idle_fd is None:
            try:
                self.idle_fd = self.inhibit("idle", IDLE_WHY)
                os.set_inheritable(self.idle_fd, False)
            except Exception as e:
                self.error("idle inhibitor: %s" % e)
        elif not on and self.idle_fd is not None:
            os.close(self.idle_fd)
            self.idle_fd = None

    def keys_held(self):
        return power.keys_holder(power.inhibitors(self.bus), WHO) == os.getpid()

    def xfpm_active(self):
        """xfce4-power-manager still runs and holds the keys: it does the button, we do not."""
        return bool(power.keys_holder(power.inhibitors(self.bus), power.XFPM))

    def error(self, text):
        log("error:", text)
        self.errors.append({"time": time.strftime("%H:%M:%S"), "text": text})
        del self.errors[:-10]

    # ---- settings
    def s(self):
        raw = config.read(power.CFG) or {}
        return power.settings(plan=self.active_plan, data=raw)

    def _apply_timeout_overrides(self, values):
        if any(k in power.TIMEOUT_KEYS for k in values):
            raw = config.read(power.CFG) or {}
            new_per = power._clear_active_plan_overrides(raw, values, self.active_plan)
            if new_per is not None:
                return dict(values, plan_timeouts=new_per)
        return values

    def apply(self, key=None, value=None):
        self.active_plan = power.active_plan()
        if key is not None:
            vals = self._apply_timeout_overrides({key: value})
            self.cfg.change(vals)
        self.apply_all()

    def apply_many(self, values):
        self.active_plan = power.active_plan()
        self.cfg.change(self._apply_timeout_overrides(values))
        self.apply_all()

    def method(self, st=None):
        """How the display is turned off: "brightness" only where the local program is installed."""
        st = st or self.s()
        return "brightness" if st["display_method"] == "brightness" and power.override("display_off") else "dpms"

    def apply_all(self):
        self.active_plan = power.active_plan()
        st = self.s()
        m = power.minute_seconds()
        # the live USB session never turns off the display or sleeps by itself
        display_off = 0 if self.live else self.cur("display_off", st)
        sleep_after = 0 if self.live else self.cur("sleep_after", st)
        dpms = self.method(st) == "dpms" and display_off
        # the X server's own saver and DPMS: off unless the user chose the DPMS way with a time
        want = ("dpms", int(display_off * m)) if dpms else ("off",)
        if want != self.xset_applied:
            if dpms:
                ok, t = run_quiet(["xset", "s", "off", "+dpms", "dpms", "0", "0", str(max(1, want[1]))])
            else:
                ok, t = run_quiet(["xset", "s", "off", "-dpms"])
            if ok:
                self.xset_applied = want
            else:
                self.error("xset: " + t)
        self.limits = {"display": 0 if dpms else display_off * m,
                       "sleep": sleep_after * m if power.possible("sleep") else 0}
        if self.x:
            for which in ("display", "sleep"):
                if self.limits[which] != self.armed.get(which):
                    self.alarms[which] = self.x.alarm(self.limits[which], self.alarms[which])
                    self.armed[which] = self.limits[which]
        self.set_presentation(not sleep_after)
        self.check_saver(st)
        self.check_auto_profile(st)
        ckey = (self.active_plan, st.get("fan_boost", "auto"), st.get("vendor_fan_mode", "auto"))
        if ckey != self._last_cooling_key:
            self._last_cooling_key = ckey
            if not automation.in_environ():
                self.cooling_sync = cooling.sync_for_plan(
                    self.active_plan,
                    probe=not automation.in_environ(),
                    fan_boost=ckey[1],
                    vendor_mode=ckey[2],
                )

    # ---- the buttons
    def pressed(self, key, device):
        now = time.monotonic()
        last = self.last_press.get(key, 0)
        self.last_press[key] = now
        if now - last < 1.0:                # one press = one action (bounce, a held key)
            return
        st = self.s()
        action = self.cur("button", st) if key == "power" else \
            self.cur("sleep_button", st) if key in ("sleep", "hibernate") else "nothing"
        if self.xfpm_active():
            result = (True, "left to xfce4-power-manager (it still runs)")
            action_done = "xfpm"
        else:
            result = self.do(action)
            action_done = action
        entry = {"time": time.strftime("%H:%M:%S"), "key": key, "device": device, "action": action_done,
                 "ok": result[0], "detail": result[1]}
        self.presses.append(entry)
        del self.presses[:-10]
        log("key %s (device %s): %s -> %s" % (key, device, action_done, result[1]))

    def do(self, action):
        if action == "nothing":
            return True, "nothing"
        if action == "ask":
            return launch([power.program("nfua-taskbar"), "--shutdown-dialog"])
        if action == "shutdown":
            local = power.override("shutdown")
            if local:                                   # a PC's own notice (this PC: Alt+Pause's)
                return launch([local])
            return start_detached([sys.executable, os.path.join(power.HERE, "run.py"), "--countdown"],
                                  "built-in countdown, then logind PowerOff")
        if action == "display_off":
            local = self.method() == "brightness" and power.override("display_off")
            if local:
                return launch([local])
            return run_quiet(["xset", "dpms", "force", "off"])
        if action in ("sleep", "hibernate"):
            if not power.possible(action):
                return False, "%s is not possible on this PC" % action
            try:
                power.logind_call("Suspend" if action == "sleep" else "Hibernate",
                                  self.GLib.Variant("(b)", (False,)), bus=self.bus)
                return True, action
            except Exception as e:
                return False, str(e)
        return False, "unknown action %r" % action

    def idle(self, which):
        self.idle_fired[which] += 1
        if which == "display":
            r = self.do("display_off")
        else:
            others = [i for i in power.inhibitors(self.bus) or ()
                      if i["mode"] == "block" and set(i["what"].split(":")) & {"idle", "sleep"}
                      and i["pid"] != os.getpid()]
            if others:
                r = (False, "not sleeping: %s holds an idle / sleep inhibitor" % others[0]["who"])
            else:
                r = self.do("sleep")
        log("idle %s: %s" % (which, r[1]))

    # ---- X
    def x_ready(self, *_a):
        try:
            for ev in self.x.events():
                if ev[0] == "key":
                    self.pressed(ev[1], ev[2])
                elif ev[0] == "devices":
                    self.x.select()
                elif ev[0] == "brightness":
                    self.bright_presses += 1
                    r = launch([power.program("nfua-osd"), "brightness", "up" if ev[1] == "brightness-up" else "down"])
                    if not r[0]:
                        self.error("brightness key: " + r[1])
                elif ev[0] == "alarm":
                    for which, a in list(self.alarms.items()):
                        if a and a == ev[1]:
                            self.idle(which)
                            # again at the plain limit: fires after the next input + that much idle
                            if self.alarms.get(which) == a:
                                self.alarms[which] = self.x.alarm(self.limits[which], a, from_now=False)
        except Exception as e:
            self.error("X: %s" % e)
        return True

    def x_lost(self, *_a):
        self.error("X connection lost")
        self.loop.quit()
        self.exit_code = 3
        return False

    # ---- socket
    def state(self):
        c = power.cooling_state()
        st = {"inhibitor_held_by_me": self.keys_fd is not None and self.keys_held(),
              "live_session": self.live,
              "idle_limits": dict(getattr(self, "limits", {}) or {}),
              "presentation_mode": self.idle_fd is not None,
              "key_devices": {str(k): v for k, v in (self.x.devices if self.x else {}).items()},
              "idle_alarms": {k: bool(v) for k, v in self.alarms.items()},
              "idle_fired": dict(self.idle_fired),
              "xset": list(self.xset_applied) if self.xset_applied else None,
              "presses": list(self.presses), "errors": list(self.errors),
              "power_source": "battery" if self.on_battery() else "plugged in",
              "laptop": power.is_laptop(self.up), "lid_present": self.up["lid_present"],
              "lid_closed": self.up["lid_closed"], "battery": dict(self.up["battery"]),
              "lid_events": list(self.lid_events), "battery_saver": dict(self.saver),
              "auto_profile": dict(self.auto_profile),
              "cooling": c, "cooling_profile": c.get("profile"),
              "plan_timeouts": power.all_plan_timeouts(config.read(power.CFG) or {}),
              "battery_warnings": list(self.warned), "brightness_keys": dict(self.bright_grab),
              "brightness_presses": self.bright_presses, "display_method_in_force": self.method(),
              "uptime_s": int(time.time() - self.started)}
        return st

    def command(self, line, pid):
        if line == "QUIT":
            return "OK", self.loop.quit
        if line == "PLAN_CHANGED":
            self.active_plan = power.active_plan()
            self.apply_all()
            return "OK"
        if line.startswith("SET_PLAN_TIMEOUTS "):
            try:
                payload = json.loads(line[len("SET_PLAN_TIMEOUTS "):])
                plan = power.normalize_plan(payload.get("plan"))
                values = payload.get("values") or {}
                if plan not in power.PLANS or not isinstance(values, dict):
                    return "ERR invalid plan timeouts payload"
                bad = [k for k in values if k not in power.TIMEOUT_KEYS]
                if bad:
                    return "ERR invalid timeout key(s): %s" % ", ".join(bad)
                parsed = cli.parse_many({k: KEYS[k] for k in power.TIMEOUT_KEYS}, values)
            except (ValueError, TypeError, cli.Bad) as e:
                return "ERR %s" % str(e).replace("\n", " ")
            raw = config.read(power.CFG) or {}
            per_plan = dict(raw.get("plan_timeouts") or {}) if isinstance(raw.get("plan_timeouts"), dict) else {}
            pmap = dict(per_plan.get(plan) or {}) if isinstance(per_plan.get(plan), dict) else {}
            pmap.update(parsed)
            per_plan[plan] = pmap
            self.cfg.set("plan_timeouts", per_plan)
            self.apply_all()
            return "OK " + json.dumps(power.timeouts_for_plan(plan, config.read(power.CFG) or {}))
        if line == "PRESS power" or line == "PRESS sleep":       # tests and --selftest only via the socket
            if power.env("TEST_PRESS") == "1":
                self.pressed(line.split()[1], "socket")
                return "OK"
            return "ERR PRESS is for tests"
        return cli.serve_hook(line, KEYS, settings=self.s, apply=self.apply,
                              state=self.state, apply_many=self.apply_many)

    def file_changed(self, *_a):
        if self.cfg.changed_on_disk():
            self.cfg.reload()
            self.apply_all()

    # ---- run
    def retire_old(self):
        """A handler started from the code before the rename (it holds the old lock) is asked to quit
        (its unit's guard then finds this one holding the key). The old lock is only asked for, never
        taken, and a stale old-name lock / socket nobody holds is removed (audit H-29: no runtime file
        of the old name is created any more). Returns False when an old handler did not quit."""
        pid = power.old_handler()
        if pid:
            log("asking the old handler (pid %s) to quit" % pid)
            if os.path.exists(power.OLD_SOCK):
                instance.ask(power.OLD_SOCK, "QUIT", timeout=2)
            end = time.monotonic() + 5
            while power.old_handler() and time.monotonic() < end:
                time.sleep(0.1)
            if power.old_handler():
                return False
        gone = power.retire_old_runtime()
        if gone:
            log("removed stale runtime files of the old name: %s" % " ".join(gone))
        return True

    def run(self):
        GLib, Gio = self.GLib, self.Gio
        lock = instance.lock(APP)
        if lock is None:
            log("another handler is running")
            return 0
        self.take_keys()                          # first: from here on logind leaves the keys alone
        if not self.retire_old():                 # an old handler quits only after this one holds the keys
            log("a handler started from the old code (%s) is running and did not quit" % power.OLD)
            return 0
        log("folders: %s" % power.migrate())      # copied once; from now on the new folders
        self.live = power.live()
        if self.live:
            log("live session: no idle sleep")
        self.cfg = config.Config(power.CFG, cli.effective(KEYS, {}))
        import xlib
        try:
            self.x = xlib.Display()
        except OSError as e:
            self.error(str(e))
            self.x = None
        if self.x:
            log("watching key devices:", self.x.devices or "none")
            self.x_watch = fd_add(GLib, self.x.fileno(), GLib.IOCondition.IN, self.x_ready)
            fd_add(GLib, self.x.fileno(), GLib.IOCondition.HUP | GLib.IOCondition.ERR, self.x_lost)
        self.watch_upower()
        self.brightness_keys()
        log("UPower: %s" % ("not reachable" if not self.up["reachable"] else
                            "lid %s, battery %s, %s" % ("present" if self.up["lid_present"] else "none",
                                                        "present" if self.up["battery"]["present"] else "none",
                                                        "on battery" if self.on_battery() else "plugged in")))
        self.apply_all()
        self.server = GLibLineServer(power.SOCK, self.command)
        if not self.server.listen():
            log("socket taken")
        os.makedirs(os.path.dirname(power.CFG), exist_ok=True)
        self.mon = Gio.File.new_for_path(os.path.dirname(power.CFG)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
        self.mon.connect("changed", lambda _m, f, _o, _e: f.get_basename() == os.path.basename(power.CFG)
                         and self.file_changed())
        self.exit_code = 0
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal_add(GLib, sig, lambda *_a: (self.loop.quit(), True)[1])
        log("ready, pid %d" % os.getpid())
        self.loop.run()
        self.server.close()
        try:
            os.unlink(power.SOCK)
        except OSError:
            pass
        log("stopped")
        return self.exit_code


def main():
    return Handler().run()


if __name__ == "__main__":
    sys.exit(main())
