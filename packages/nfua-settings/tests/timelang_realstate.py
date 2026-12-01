#!/usr/bin/env python3
"""Real-state check of Time & language (READ ONLY; run by tests/all.sh before and after the whole suite).

    timelang_realstate.py --save FILE      read this PC's state, print it, keep it in FILE
    timelang_realstate.py --compare FILE   read it again: every value must be what --save saw

What it reads (never writes, never changes anything): timedate1 (time zone, NTP, hardware clock mode) and
locale1 (system locale, X11 keyboard) and this user's AccountsService language / formats over the REAL system
bus (properties only); /etc/default/locale; the user's own files the pages may write: the account's
environment.d language file, the clock / week keys of the shell-wide region file, the automatic-time-zone
setting and its sign-in entry, Xfce's keyboard-layout channel file, the Settings backups of these pages.
It also checks the pages' readers against the system's own tools (timedatectl, localectl) on the same values.
"""
import json
import os
import pwd
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
if os.environ.get("NFUA_SETTINGS_CALLS") or os.environ.get("DISPLAY"):
    sys.exit("timelang_realstate: runs only outside the hidden tests (no stand-in bus, no screen)")
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
USER = pwd.getpwuid(os.getuid()).pw_name


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        return "(unreadable: %s)" % e.__class__.__name__


def exists(path):
    return os.path.exists(path)


def props(name, path, iface):
    import sysdbus
    try:
        return {k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in sysdbus.props(name, path, iface).items()}
    except sysdbus.BusError as e:
        return {"error": str(e)}


def tool(argv):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=10, env=dict(os.environ, LC_ALL="C"))
        return r.stdout
    except (OSError, subprocess.SubprocessError) as e:
        return "(%s)" % e


def snapshot():
    import sysdbus
    td = props("org.freedesktop.timedate1", "/org/freedesktop/timedate1", "org.freedesktop.timedate1")
    l1 = props("org.freedesktop.locale1", "/org/freedesktop/locale1", "org.freedesktop.locale1")
    try:
        upath = sysdbus.call("org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts",
                             "FindUserByName", "(s)", (USER,), "(o)")[0]
        acc = props("org.freedesktop.Accounts", upath, "org.freedesktop.Accounts.User")
    except sysdbus.BusError as e:
        acc = {"error": str(e)}
    cfg = os.path.join(REAL_HOME, ".config")
    region = {}
    for p in (os.path.join(cfg, "nfua", "shell", "region.json"), os.path.join(cfg, "win10shell", "region.json")):
        if exists(p):
            try:
                d = json.loads(read(p))
                region = {k: d.get(k) for k in ("clock", "week_start")}
            except ValueError:
                region = {"error": "unreadable"}
            break
    backups = [os.path.join(REAL_HOME, ".local", "share", *d, "backup") for d in (("nfua", "settings"), ("win10settings",))]
    own = [os.path.join(cfg, *d, "datetime.json") for d in (("nfua", "settings"), ("win10settings",))]
    return {
        "timedate": {k: td.get(k) for k in ("Timezone", "NTP", "LocalRTC", "CanNTP", "error") if k in td},
        "locale1": {k: l1.get(k) for k in ("Locale", "X11Layout", "X11Variant", "X11Options", "X11Model", "error")
                    if k in l1},
        "accounts": {k: acc.get(k) for k in ("Language", "Languages", "FormatsLocale", "error") if k in acc},
        "etc_default_locale": read("/etc/default/locale"),
        "env_language_file": read(os.path.join(cfg, "environment.d", "50-nfua-language.conf"))
        if exists(os.path.join(cfg, "environment.d", "50-nfua-language.conf")) else None,
        "region_clock_keys": region,
        "auto_timezone_entry": [exists(os.path.join(cfg, "autostart", n)) for n in
                                ("nfua-settings-autotimezone.desktop", "win10settings-autotimezone.desktop")],
        "datetime_settings": [read(p) if exists(p) else None for p in own],
        "xfconf_keyboard_layout": read(os.path.join(cfg, "xfce4", "xfconf", "xfce-perchannel-xml", "keyboard-layout.xml")),
        "backups": sorted(n for n in ("language.previous.json", "keyboard.previous.json",
                                      "etc-default-locale-lang.previous") for b in backups if exists(os.path.join(b, n))),
    }


def readers_agree(snap):
    """The pages' own readers give what the system's tools say (read only)."""
    import region
    import timedate
    out = []
    tds = dict(line.split("=", 1) for line in tool(["timedatectl", "show"]).splitlines() if "=" in line)
    try:
        st = timedate.clock_state()
        if tds and (st["timezone"] != tds.get("Timezone") or st["ntp"] != (tds.get("NTP") == "yes") or
                    st["local_rtc"] != (tds.get("LocalRTC") == "yes")):
            out.append("timedate.clock_state() %s differs from timedatectl show %s" % (st, tds))
    except Exception as e:                                              # noqa: BLE001
        out.append("timedate.clock_state() failed: %s" % e)
    lc = tool(["localectl", "status"])
    sysv = region.system_values()
    for k, v in sysv.items():
        if lc and "%s=%s" % (k, v) not in lc:
            out.append("region.system_values() %s=%s not in localectl status" % (k, v))
    return out


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("--save", "--compare"):
        print(__doc__.strip())
        return 2
    snap = snapshot()
    bad = readers_agree(snap)
    td, l1, acc = snap["timedate"], snap["locale1"], snap["accounts"]
    print("realstate: time zone %s, NTP %s, hardware clock %s; system %s; X11 %s (%s); account language %s, formats %s"
          % (td.get("Timezone"), td.get("NTP"), "local" if td.get("LocalRTC") else "UTC", " ".join(l1.get("Locale") or []),
             l1.get("X11Layout"), l1.get("X11Options"), acc.get("Language"), acc.get("FormatsLocale")))
    for b in bad:
        print("FAIL", b)
    if sys.argv[1] == "--save":
        os.makedirs(os.path.dirname(os.path.abspath(sys.argv[2])), exist_ok=True)
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=1, default=str)
        print("realstate: saved %d values%s" % (len(snap), "" if not bad else ", %d reader mismatches" % len(bad)))
        return 1 if bad else 0
    try:
        with open(sys.argv[2], encoding="utf-8") as f:
            before = json.load(f)
    except (OSError, ValueError) as e:
        print("FAIL no saved state to compare with: %s" % e)
        return 1
    now = json.loads(json.dumps(snap, default=str))
    changed = [k for k in before if before[k] != now.get(k)]
    for k in changed:
        print("FAIL changed during the tests: %s: %r -> %r" % (k, before[k], now.get(k)))
    print("realstate: %d values, %s" % (len(now), "unchanged" if not changed else "%d CHANGED" % len(changed)))
    try:
        os.unlink(sys.argv[2])
    except OSError:
        pass
    return 1 if changed or bad else 0


if __name__ == "__main__":
    sys.exit(main())
