"""Carrying out a driver change: never from an automation session, only on the user's click.

- Packages go to App Installer: `nfua-install --packages --install A,B --remove C,D
  --accept-remove ... --reason TEXT --from nfua-devmgr --json-progress` (one helper job: one
  password, its red lines, its own undo set and after-change hooks). Device Manager itself never
  runs apt, dpkg or sudo.
- The restore point (agreed 2026-11-20, option b): Device Manager does NOT call `nfua-restore
  --create` (a second password prompt). App Installer's package job triggers nfua-restore's apt
  hook, which makes the point as root before dpkg runs, named after the job's reason
  ("Driver: <from> -> <to>"). No package change runs while restore points are not available
  (hold_reason). The console recovery note goes to ~/.local/share/nfua/devmgr/
  driver-recovery.txt BEFORE anything changes, and again with the point's id afterwards (App
  Installer's `restore` line, else `nfua-restore --status --json` last_point made during the job).
- Firmware goes to fwupd: `fwupdmgr update DEVICE-ID --assume-yes --no-reboot-check` as the user;
  fwupd asks for the password through polkit itself.

No Qt here. A job is a child process read line by line in a worker thread; every event goes to a
callback as a dict {phase, message, percent, ...}. Tests: stand-in nfua-install / nfua-restore /
fwupdmgr in $NFUA_DEVMGR_DRIVERS_BIN with $NFUA_DEVMGR_DRIVERS_STAND_IN and a fake
$NFUA_DEVMGR_DRIVERS_ROOT (drivers.tool never looks anywhere else then).
"""

import json
import os
import signal
import subprocess
import threading
import time

import wire
from nfua_common import automation

APP = wire.APP
AGENT_GATE = "Not from an %s: a driver or firmware change is only made by the user." % automation.label()
HARNESS_GATE = "Inside a test harness only the stand-in tools may run."
NO_INSTALLER = "App Installer (nfua-install) is not installed: it carries out package changes."
OLD_INSTALLER = "This App Installer cannot take driver jobs yet (it has no --packages)."
EXIT = {0: "done", 1: "failed", 2: "usage", 3: "confirm", 4: "refused"}


def stand_in():
    return bool(os.environ.get("NFUA_DEVMGR_DRIVERS_STAND_IN") and os.environ.get("NFUA_DEVMGR_DRIVERS_ROOT")
                and os.environ.get("NFUA_DEVMGR_DRIVERS_BIN"))


def in_harness():
    import drivers
    return drivers.in_harness()


def gate():
    """None when a change may be asked for, else the reason (greyed button, tooltip, CLI refusal)."""
    if automation.in_environ():
        return AGENT_GATE
    if os.environ.get("NFUA_DEVMGR_READONLY"):
        return "Read-only mode ($NFUA_DEVMGR_READONLY): nothing is changed."
    if in_harness() and not stand_in():
        return HARNESS_GATE
    return None


def data_dir():
    from nfua_common import paths
    return paths.data_dir("devmgr")


def log_change(what, result, detail=""):
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(os.path.join(data_dir(), "changes.log"), "a") as f:
            f.write("%s\t%s\t%s%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), what, result,
                                        ("\t" + detail.replace("\n", " ")) if detail else ""))
    except OSError:
        pass


def save_recovery(text):
    """The note goes to driver-recovery.txt (the newest) and a dated copy. Returns the path."""
    d = data_dir()
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "driver-recovery.txt")
    for p in (path, os.path.join(d, "driver-recovery-%s.txt" % time.strftime("%Y%m%d-%H%M%S"))):
        tmp = p + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, p)
    return path


def _cmd(new):
    import drivers
    if os.environ.get("NFUA_DEVMGR_DRIVERS_BIN") or drivers.in_harness():
        return drivers.tool(new)                 # tests: the stand-in folder only
    from nfua_common import apps
    return apps.command(new)


def _quick(argv, timeout=20):
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, "", str(e)


def installer():
    """{path, jobs: bool, why}: can App Installer take a package job?"""
    path = _cmd("nfua-install")
    if not path:
        return {"path": None, "jobs": False, "why": NO_INSTALLER}
    rc, out, err = _quick([path, "--help"])
    jobs = "--packages" in (out or "") + (err or "")
    return {"path": path, "jobs": jobs, "why": None if jobs else OLD_INSTALLER}


def restore():
    """{path, enabled, why, status}: are restore points made before package changes?"""
    path = _cmd("nfua-restore")
    if not path:
        return {"path": None, "enabled": False, "status": {},
                "why": "Restore points are not available on this system yet (nfua-restore is not installed)."}
    rc, out, _err = _quick([path, "--status", "--json"])
    try:
        st = json.loads(out) if rc == 0 else {}
    except ValueError:
        st = {}
    if not isinstance(st, dict):
        st = {}
    if not st.get("enabled"):
        return {"path": path, "enabled": False, "status": st,
                "why": "System protection is switched off: no restore point can be made."}
    return {"path": path, "enabled": True, "why": None, "status": st}


def last_point_id():
    lp = (restore().get("status") or {}).get("last_point")
    return lp.get("id") if isinstance(lp, dict) else None


def point_since(since, before_id):
    """The id of the newest restore point when it is new (not `before_id`, made at or after
    `since`, epoch), else None."""
    lp = (restore().get("status") or {}).get("last_point")
    if isinstance(lp, dict) and lp.get("id") and lp["id"] != before_id and float(lp.get("time") or 0) >= since - 5:
        return lp["id"]
    return None


def hold_reason(inst, rs):
    """None when a package change may run, else why not. Every driver package change needs App
    Installer's --packages AND working restore points (App Installer makes the point first; the
    coordinator's rule of 2026-11-20: Apply / Roll Back stay refused until both are live)."""
    if inst is None or rs is None:
        return "Checking App Installer and restore points..."
    if not inst.get("jobs"):
        return inst.get("why") or NO_INSTALLER
    if not rs.get("enabled"):
        return "Driver changes wait for restore points: %s" % (rs.get("why") or "not available.")
    return None


def package_argv(path, plan, accept_remove=None, preview=False):
    argv = [path, "--packages"]
    if plan["install"]:
        argv += ["--install", ",".join(plan["install"])]
    if plan["remove"]:
        argv += ["--remove", ",".join(plan["remove"])]
    acc = list(dict.fromkeys(list(plan["remove"]) + list(accept_remove or [])))
    if acc and not preview:
        argv += ["--accept-remove", ",".join(acc)]
    argv += ["--reason", "Driver: %s -> %s" % (plan.get("from_label", "?"), plan.get("to_label", "?")),
             "--from", APP, "--restore-type", "driver"]
    if preview:
        argv.append("--plan")
    argv.append("--json-progress")
    return argv


def firmware_argv(path, plan):
    return [path, "update", plan["fw_id"], "--assume-yes", "--no-reboot-check"]


class Job:
    """One change, run in a worker thread. on_event(dict) is called from that thread; the last
    event has phase 'finished' with ok, kind ('done', 'failed', 'confirm', 'refused', 'cancelled'),
    message, and for 'confirm' the extra removals App Installer wants accepted (`unaccepted`)."""

    def __init__(self, on_event):
        self.on_event = on_event
        self.proc = None
        self.cancelled = False
        self.thread = None
        self.restore_id = None
        self.note_path = None

    def _emit(self, **ev):
        try:
            self.on_event(ev)
        except Exception:                      # the window may be closing: the job still ends cleanly
            pass

    def _finish(self, ok, kind, message, **extra):
        self._emit(phase="finished", ok=ok, kind=kind, message=message, **extra)

    def cancel(self):
        self.cancelled = True
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                os.kill(p.pid, signal.SIGTERM)       # App Installer cancels while downloading only
            except OSError:
                pass

    # -------------------------------------------------------------- driver packages
    def start_switch(self, plan, accept_remove=None):
        self.thread = threading.Thread(target=self._switch, args=(plan, accept_remove),
                                       name="driver-job", daemon=True)
        self.thread.start()
        return self.thread

    def _switch(self, plan, accept_remove):
        import drivers
        why = gate()
        if why:
            return self._finish(False, "refused", why)
        if plan.get("refused"):
            return self._finish(False, "refused", plan["refused"])
        why = hold_reason(installer(), restore())
        if why:
            return self._finish(False, "refused", why)
        inst = installer()
        what = "%s: %s -> %s" % (plan["device"], plan["from"], plan["to"])
        # 1. the recovery note, before anything changes
        try:
            self.note_path = save_recovery(plan["recovery"])
            self._emit(phase="note", message="Recovery note saved: %s" % self.note_path, path=self.note_path)
        except OSError as e:
            return self._finish(False, "failed", "The recovery note could not be saved (%s); nothing was changed." % e)
        if self.cancelled:
            return self._finish(False, "cancelled", "Cancelled before any package changed.")

        # 2. App Installer: its restore point first (one point per change, made by App Installer),
        #    then the packages. The point's id goes into the note as soon as it is known.
        def restore_line(ev):
            if ev.get("phase") != "restore" or ev.get("restore") != "made":
                return
            rid = None
            try:
                rid = json.loads(ev.get("output") or "{}").get("id")
            except (ValueError, AttributeError):
                rid = None
            if rid:
                self.restore_id = rid
                try:
                    self.note_path = save_recovery(drivers.recovery_note(plan, restore_id=rid))
                except OSError:
                    pass
        argv = package_argv(inst["path"], plan, accept_remove)
        self._emit(phase="start", message="App Installer: %s" % " ".join(argv[1:]))
        started, before = time.time(), last_point_id()
        last = self._run_lines(argv, json_lines=True, on_json=restore_line)
        rc = self.proc.returncode
        if not self.restore_id:
            rid = point_since(started, before)
            if rid:
                restore_line({"phase": "restore", "restore": "made", "output": json.dumps({"id": rid})})
            elif rc == 0:
                self._emit(phase="restore", message="No restore point from this change was found; the recovery "
                                                    "note is the way back.")
        kind = EXIT.get(rc, "failed")
        if self.cancelled and rc != 0:
            kind = "cancelled"
        msg = (last or {}).get("message") or {"done": "The new driver is installed. It is used after a restart.",
                                              "confirm": "App Installer needs more removals confirmed.",
                                              "cancelled": "Cancelled.", "refused": "App Installer refused the job.",
                                              }.get(kind, "The driver change failed.")
        if kind == "done":
            import devctl
            to_family = drivers.describe(plan["to"])["family"]
            need_cfg = bool(plan.get("hybrid_xconf") or plan.get("gpu_power_limit"))
            if not need_cfg and to_family in ("nvidia", "nouveau") and os.path.isdir(drivers.rp(drivers.BACKUP_DIR)):
                try:
                    backups = devctl.Client().state().get("driver_backups") or {}
                    need_cfg = bool((to_family == "nvidia" and backups.get("power_limit"))
                                    or (to_family == "nouveau" and backups.get("hybrid_xconf")))
                except devctl.ServiceError:
                    pass
            if need_cfg and to_family in ("nvidia", "nouveau"):
                hybrid = bool(plan.get("hybrid_dgpu")) or (plan.get("hybrid_xconf") == "backup")
                try:
                    self._emit(phase="config", message="Updating system graphics configuration...")
                    res = devctl.Client().apply_driver_switch(to_family, hybrid=hybrid)
                    if res:
                        self._emit(phase="config", message=res)
                except devctl.ServiceError as e:
                    warn = "System graphics configuration note: %s" % e.words()
                    self._emit(phase="config", message=warn)
                    msg = "%s (%s)" % (msg, warn)
        log_change("driver " + what, kind, msg)
        extra = {}
        if kind == "confirm":
            extra["unaccepted"] = (last or {}).get("unaccepted") or []
            extra["red"] = (last or {}).get("red") or []
        return self._finish(kind == "done", kind, msg, restore_id=self.restore_id, note=self.note_path, **extra)

    # -------------------------------------------------------------- firmware
    def start_firmware(self, plan):
        self.thread = threading.Thread(target=self._firmware, args=(plan,), name="firmware-job", daemon=True)
        self.thread.start()
        return self.thread

    def _firmware(self, plan):
        why = gate()
        if why:
            return self._finish(False, "refused", why)
        if plan.get("refused"):
            return self._finish(False, "refused", plan["refused"])
        import drivers
        path = drivers.tool("fwupdmgr")
        if not path:
            return self._finish(False, "refused", "fwupd is not installed.")
        argv = firmware_argv(path, plan)
        self._emit(phase="start", message="fwupd: %s" % " ".join(argv[1:]))
        self._run_lines(argv, json_lines=False)
        rc = self.proc.returncode
        kind = "done" if rc == 0 else ("cancelled" if self.cancelled else "failed")
        msg = {"done": "The firmware update was handed to the device." + (" It finishes at the next restart."
                                                                           if plan.get("restart") else ""),
               "cancelled": "Cancelled."}.get(kind, "The firmware update failed (fwupd exit %s)." % rc)
        log_change("firmware %s: %s -> %s" % (plan["device"], plan.get("from"), plan.get("to")), kind, msg)
        return self._finish(rc == 0, kind, msg)

    # -------------------------------------------------------------- child process
    def _run_lines(self, argv, json_lines, on_json=None):
        last = None
        env = dict(os.environ)
        try:
            self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, env=env, bufsize=1)
        except OSError as e:
            self.proc = subprocess.CompletedProcess(argv, 127)
            self._emit(phase="error", message=str(e))
            return {"message": str(e)}
        for line in self.proc.stdout:
            line = line.rstrip("\n")
            if not line:
                continue
            ev = None
            if json_lines:
                try:
                    ev = json.loads(line)
                except ValueError:
                    ev = None
            if isinstance(ev, dict):
                last = ev
                if on_json is not None:
                    on_json(ev)
                self._emit(phase=ev.get("phase", "progress"), message=ev.get("message", ""),
                           percent=ev.get("overall", ev.get("percent")), package=ev.get("package"))
            else:
                self._emit(phase="output", message=line)
        self.proc.wait()
        return last
