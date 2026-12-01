"""Makers' updates while automatic updates are on: a user timer (`nfua-maker-check.timer`, the user's own
systemd, no root) on the same schedule as automatic updates that only ASKS the makers for their current version
(`nfua-install --maker-updates --check --notify`: HEAD / version service, never a download) and shows one
notification when something newer is there. Installing stays the user's click (Updates > Update program).

The timer exists only while automatic updates are on; switching them off (or a check that finds them off)
removes it. sync() is called after every automatic-updates change, by install.py and at the window's start
(local files only, no network). Refused from an automation session."""

import os
import subprocess

from nfua_install import gate

TIMER = "nfua-maker-check.timer"
SERVICE = "nfua-maker-check.service"


def unit_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "systemd", "user")


def launcher():
    return os.path.join(os.path.expanduser("~"), ".local", "bin", "nfua-install")


def texts(cfg):
    from nfua_install import autocfg
    svc = ("[Unit]\nDescription=App Installer: ask the makers of your programs for new versions (no download)\n\n"
           "[Service]\nType=oneshot\nExecStart=%s --maker-updates --check --notify\nNice=10\n"
           "TimeoutStartSec=5min\n" % launcher())
    tim = ("[Unit]\nDescription=App Installer: makers' updates on the automatic-updates schedule\n\n"
           "[Timer]\nOnCalendar=%s\nRandomizedDelaySec=30min\nPersistent=true\n\n"
           "[Install]\nWantedBy=timers.target\n" % autocfg.on_calendar(cfg))
    return svc, tim


def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", "--user"] + list(args), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


def present():
    return os.path.isfile(os.path.join(unit_dir(), TIMER))


def sync(auto=None):
    """Make the user timer match automatic updates: {"on": bool, "changed": bool}. auto = autoconf.state()."""
    if gate.refusal():
        return {"on": present(), "changed": False, "refused": True}
    if auto is None:
        from nfua_install import autoconf
        auto = autoconf.state()
    want = bool(auto.get("enabled") and (auto.get("timer") or {}).get("enabled"))
    d = unit_dir()
    paths = [os.path.join(d, SERVICE), os.path.join(d, TIMER)]
    if want:
        svc, tim = texts(auto)
        old = []
        for p in paths:
            try:
                with open(p, encoding="utf-8") as f:
                    old.append(f.read())
            except OSError:
                old.append(None)
        if old == [svc, tim]:
            return {"on": True, "changed": False}
        os.makedirs(d, exist_ok=True)
        for p, text in zip(paths, (svc, tim)):
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(p + ".tmp", p)
        _systemctl("daemon-reload")
        _systemctl("enable", "--now", TIMER)
        return {"on": True, "changed": True}
    if not any(os.path.exists(p) for p in paths):
        return {"on": False, "changed": False}
    _systemctl("disable", "--now", TIMER)
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass
    _systemctl("daemon-reload")
    return {"on": False, "changed": True}


def notify(rows):
    """One notification for the newer versions found (notify-send; nothing when none)."""
    new = [r for r in rows if r.get("new")]
    if not new:
        return False
    if len(new) == 1:
        body = "%s %s is out (you have %s). Open App Installer > Updates to install it." % (
            new[0]["title"], new[0]["new"], new[0]["installed"])
    else:
        body = "New versions of %s. Open App Installer > Updates to install them." % ", ".join(r["title"] for r in new)
    try:
        subprocess.run(["notify-send", "--app-name=App Installer", "--icon=nfua-install",
                        "Program updates", body], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
