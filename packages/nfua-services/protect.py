"""What this window warns about and the few things it never does (user rule "full control with
warnings", 2026-11-16).

- BLOCKS: an action that would instantly break the running session or system (or lock the user
  out of undoing it). Greyed, with the reason; per action (stop, restart, pause, disabled).
- WARNINGS: services whose stop / restart / pause / startup change hurts this PC but does not end
  the session: a red warning that says what happens, then the user's confirmation, then polkit
  (system services). Start is never warned about.
- CRITICAL: the blocked services whose Startup type "Disabled" (mask) is not instant but leaves
  the next boot without a desktop: red warning + the service name typed + the recovery command.

Rules are fnmatch patterns on the unit name, per scope. This shell's resident apps (found through
the shell tool's apps.toml) get a warning with a pointer to its `--restart`."""

import fnmatch
import os

import wire

# the Power Options handler's user unit, new name and the one it had before the rename
POWER_UNITS = tuple(wire.unit_names("nfua-power"))

ACTIONS = ("stop", "restart", "pause", "disabled")


def _uid():
    try:
        return int(os.environ.get("NFUA_SERVICES_UID") or os.getuid())
    except ValueError:
        return os.getuid()


def xfpm_running():
    """True when xfce4-power-manager runs for this user (it then takes the power button over if
    the Power Options handler stops). $NFUA_SERVICES_XFPM=running|absent (tests)."""
    v = os.environ.get("NFUA_SERVICES_XFPM")
    if v:
        return v == "running"
    uid = os.getuid()
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            if os.stat("/proc/" + p).st_uid != uid:
                continue
            with open("/proc/%s/comm" % p) as f:
                if f.read().strip().startswith("xfce4-power-man"):
                    return True
        except OSError:
            continue
    return False


# (patterns, actions, reason): the hard blocks
def blocks_system():
    me = _uid()
    return [
        (("dbus.service", "dbus-broker.service"), ("stop", "restart", "pause"),
         "the system message bus: logind, polkit, NetworkManager and this desktop lose it at once (the session "
         "freezes or ends)"),
        (("systemd-logind.service",), ("stop", "restart", "pause"),
         "logind holds this session's seat: X loses the keyboard, mouse and display devices, and the Power Options "
         "power-button lock goes with it"),
        (("display-manager.service", "lightdm.service", "gdm*.service", "sddm.service"), ("stop", "restart", "pause"),
         "the display manager runs X: this session and every open program end at once (unsaved work is lost)"),
        (("polkit.service", "polkitd.service"), ("stop", "restart", "pause"),
         "polkit is the password prompt itself: its authentication agent in this session would be cut off, and "
         "no later change (the undo included) could ask for the password until you sign out"),
        (("user@%d.service" % me,), ("stop", "restart", "pause"),
         "your user manager: every service of this session (sound, keyring, portals, this shell's apps) ends with it"),
        (("user-runtime-dir@%d.service" % me,), ("stop", "restart"),
         "it removes /run/user/%d (the session bus and every socket of this session) under the running session" % me),
        (("systemd-journald.service",), ("pause",),
         "a paused journal blocks every program that writes to the log: the whole system hangs"),
    ]


def blocks_user():
    out = [
        (("dbus.service", "dbus-broker.service"), ("stop", "restart", "pause"),
         "the session message bus: every desktop program (taskbar, settings, this window) loses it at once"),
    ]
    if not xfpm_running():
        out.append((POWER_UNITS, ("stop", "disabled"),
                    "the Power Options power-button handler holds logind's power-key lock and xfce4-power-manager is "
                    "not running: without it the next press of the power button powers the PC off at once"))
    return out


# services whose Disabled (mask) leaves the next boot without a desktop: typed name
CRITICAL_SYSTEM = ("dbus.service", "dbus-broker.service", "systemd-logind.service", "display-manager.service",
                   "lightdm.service", "gdm*.service", "sddm.service", "polkit.service", "polkitd.service",
                   "user@*.service", "user-runtime-dir@*.service")
CRITICAL_USER = ("dbus.service", "dbus-broker.service")

SYSTEM = [
    (("display-manager.service", "lightdm.service", "gdm*.service", "sddm.service"),
     "the display manager runs the login screen and this desktop session"),
    (("systemd-logind.service",), "logind manages the log-on sessions, the power button and the seats"),
    (("dbus.service", "dbus-broker.service"), "the system message bus: every other service talks over it"),
    (("NetworkManager*.service",), "the network connection: stopping it drops the network (internet, network "
                                   "shares, other computers on the network)"),
    (("nvidia-*.service", "nvidia*.service"), "the NVIDIA driver's own services (display, power, persistence): the "
                                               "screen or games may stop working properly"),
    (("systemd-journald*.service",), "the system log (journald): log lines are lost while it is stopped"),
    (("systemd-udevd*.service",), "the device manager (udev): newly plugged keyboards, mice and drives are not "
                                  "set up while it is stopped"),
    (("polkit.service", "polkitd.service"), "polkit decides who may change the system (also for this window)"),
    (("user@*.service", "user-runtime-dir@*.service"), "the user manager of a logged-on user (that user's session "
                                                      "and services end with it)"),
    (("systemd-resolved.service",), "name resolution: web addresses stop working while it is stopped"),
]

USER = [
    (("dbus.service", "dbus-broker.service"), "the session message bus: every desktop program talks over it"),
    (("gnome-keyring-daemon.service",), "the keyring: browsers and other programs cannot read their saved "
                                        "passwords until it runs again"),
    (("pipewire*.service", "wireplumber.service"), "the sound server (PipeWire / WirePlumber): all sound stops"),
    (("ssh-agent.service",), "the SSH agent: open SSH sessions lose their keys"),
    (("xfconfd.service",), "Xfce's settings store (window manager, keyboard, display settings)"),
    (("xdg-desktop-portal*.service", "xdg-document-portal.service", "xdg-permission-store.service"),
     "the desktop portal: open / save dialogs of browsers and sandboxed programs stop working"),
    (POWER_UNITS, "the Power Options power-button handler: while it is stopped, xfce4-power-manager "
                              "or logind decides what the power button does"),
]


def _rules(scope):
    return SYSTEM if scope == "system" else USER


def _hit(name, patterns):
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def shell_tool():
    """The shell tool's command name as installed now (new name, else the one before the rename)."""
    try:
        from nfua_common import apps
        c = apps.command("nfua-shell")
    except Exception:
        c = None
    return os.path.basename(c) if c else "nfua-shell"


def reason(scope, name, resident_app=None):
    """The warning for this unit (what happens on this PC), or None. resident_app: the shell tool's
    id of this shell's resident app the unit runs (user scope)."""
    for patterns, why in _rules(scope):
        if _hit(name, patterns):
            return why
    if scope == "user" and resident_app:
        return ("this shell's own app \"%s\": it disappears until it is started again; `%s --restart %s` "
                "starts it with its session environment" % (resident_app, shell_tool(), resident_app))
    return None


def blocks(scope, name):
    """{action: reason} of the hard blocks of this unit (actions: stop, restart, pause, disabled)."""
    out = {}
    for patterns, actions, why in (blocks_system() if scope == "system" else blocks_user()):
        if _hit(name, patterns):
            for a in actions:
                out.setdefault(a, why)
    return out


def critical(scope, name):
    return _hit(name, CRITICAL_SYSTEM if scope == "system" else CRITICAL_USER)


def patterns():
    """Every rule, for --status and the README."""
    return {s: {"warnings": [{"units": list(p), "why": r} for p, r in _rules(s)],
                "blocks": [{"units": list(p), "actions": list(a), "why": r}
                           for p, a, r in (blocks_system() if s == "system" else blocks_user())]}
            for s in ("system", "user")}
