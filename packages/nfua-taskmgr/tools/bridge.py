#!/usr/bin/env python3
"""Bridge between Task Manager (C++) and the Python projects it shares data with.

Task Manager has no startup-item catalog of its own: it uses NFUA Startup's (catalog.py +
engine.py, imported here, never copied).

    bridge.py catalog [--out FILE]   the resident clones: id, name, script, quit command... (JSON)
    bridge.py startup                Startup tab: every login item with state and measured cost (JSON)
    bridge.py set ID on|off          enable / disable a login item (takes effect at the next login)
    bridge.py restart ID             quit a resident clone and start it again the way login does
    bridge.py eventlog UNIT [--user] open a unit's log in the Event Viewer clone
    bridge.py font [ROLE]            the shell's font family for ROLE (ui, mono, serif, symbol; default ui):
                                     nfua_common.fonts, the user's choice, a free stand-in or the free default
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
APPS_DIR = os.path.dirname(ROOT)  # the folder holding the shell apps


def _env(name):
    """NFUA_TASKMGR_<name>."""
    return os.environ.get("NFUA_TASKMGR_" + name)


def _folder(new, old=None):
    """Another project's folder: the library's apps.folder (new name first), else by hand."""
    try:
        sys.path.insert(0, ROOT)
        import libpath  # noqa: F401,PLC0415  (finds the shared library)
        from nfua_common import apps  # noqa: PLC0415
        found = apps.folder(new)
        if found:
            return found
    except Exception:  # noqa: BLE001  (no library: the folders by name)
        pass
    for n in ((new, old) if old else (new,)):
        if os.path.isdir(os.path.join(APPS_DIR, n)):
            return os.path.join(APPS_DIR, n)
    return os.path.join(APPS_DIR, new)


AUTORUNS = _env("AUTORUNS") or _folder("nfua-startup", "autorunstuner")
EVENTVIEWER = _env("EVENTVIEWER") or _folder("nfua-eventviewer")


def engine():
    sys.path.insert(0, AUTORUNS)
    import engine as eng          # noqa: PLC0415 - NFUA Startup's own module
    return eng.Engine()


def impact(cost, enabled):
    """Startup impact thresholds: High = over 1 s of CPU at startup, Medium = 0.3-1 s, Low = less."""
    if not enabled:
        return "None"
    if not cost or "cpu_ms" not in cost:
        return "Not measured"
    ms = cost["cpu_ms"]
    return "High" if ms > 1000 else "Medium" if ms >= 300 else "Low"


def bios_seconds():
    try:
        out = subprocess.run(["systemd-analyze", "time"], capture_output=True, text=True, timeout=4).stdout
    except (OSError, subprocess.TimeoutExpired):
        return -1
    m = re.search(r"([0-9.]+)(ms|s) \(firmware\)", out)
    if not m:
        return -1
    return float(m.group(1)) / (1000 if m.group(2) == "ms" else 1)


def cmd_catalog(args):
    e = engine()
    items = []
    interp = {"python3", "python", "bash", "sh", "dash", "env", "setsid", "nice", "systemd-cat"}
    for it in e.items:
        # What the running process looks like: the catalog's script, else the script / program
        # named on the autostart entry's Exec line (one-shot items leave no process behind).
        script, comm = it.get("script", ""), ""
        if not script and not it.get("oneshot") and it["kind"] in ("xdg", "xdg-gen"):
            try:
                argv = e.exec_argv(it) or []
            except Exception:                    # noqa: BLE001 - an unreadable entry just has no match
                argv = []
            words = [a for a in argv if not a.startswith("-") and "=" not in a]
            for a in words:
                if os.path.basename(a) in interp:
                    continue
                if "/" in a:
                    script = os.path.expanduser(a)
                else:
                    comm = a
                break
        items.append({
            "id": it["id"], "name": it["name"], "owner": it.get("owner", ""), "kind": it["kind"],
            "script": script, "comm": comm, "unit": it.get("unit", ""),
            "match_args": list(it.get("match_args", ())), "quit": list(it.get("quit", ())),
            "closes_windows": bool(it.get("closes_windows")), "essential": bool(it.get("essential")),
            "confirm": it.get("confirm", "") if isinstance(it.get("confirm"), str) else "",
        })
    text = json.dumps({"items": items}, indent=1)
    if "--out" in args:
        path = args[args.index("--out") + 1]
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    else:
        print(text)
    return 0


def cmd_startup(_args):
    e = engine()
    st = e.status()
    costs = e.load_costs()
    rows = []
    for it in e.items:
        s = st[it["id"]]
        if not s.get("installed", True):
            continue
        enabled = bool(s["on_disk"])
        cost = s.get("cost") or {}
        confirm = it.get("confirm")
        if confirm is True or (it.get("essential") and not isinstance(confirm, str)):
            confirm = it.get("off_means") or "This item is an essential part of the desktop."
        rows.append({
            "id": it["id"], "name": it["name"], "owner": it.get("owner", ""), "group": it["group"],
            "kind": it["kind"], "desc": it.get("desc", ""), "off_means": it.get("off_means", ""),
            "enabled": enabled, "running": bool(s["pids"]) or s.get("active") == "active",
            "impact": impact(cost, enabled), "cpu_ms": cost.get("cpu_ms", -1), "mem": cost.get("mem", -1),
            "confirm": confirm if isinstance(confirm, str) else "",
        })
    print(json.dumps({"items": rows, "bios_sec": bios_seconds(), "measured": costs.get("time", "")}))
    return 0


def cmd_set(args):
    iid, state = args[0], args[1]
    e = engine()
    e.item(iid)                                  # KeyError = unknown id
    report = e.apply({iid: state == "on"}, live=False)
    bad = [m for _, m in report if m.startswith("failed")]
    if bad:
        print("; ".join(bad), file=sys.stderr)
        return 1
    print("; ".join(m for _, m in report))
    return 0


def cmd_restart(args):
    e = engine()
    it = e.item(args[0])
    print(e.stop_now(it))
    msg = e.start_now(it)
    print(msg)
    if msg not in ("started", "already running"):
        print(f"{it['name']}: {msg}", file=sys.stderr)
        return 1
    return 0


def cmd_eventlog(args):
    unit = args[0]
    user = "--user" in args
    viewer = os.path.join(EVENTVIEWER, "eventviewer.py")
    if not os.path.exists(viewer):
        print("Event Viewer is not installed", file=sys.stderr)
        return 1
    sys.path.insert(0, EVENTVIEWER)
    import journal                # noqa: PLC0415 - the Event Viewer's own naming of unit logs
    folder, label = journal.classify_unit(unit, user)
    os.execvp("python3", ["python3", viewer, f"unit:{folder}/{label}"])
    return 1


def cmd_font(args):
    """The font family of a role (Task Manager's Options > Font "Shell font"); one line, exit 1 if none."""
    sys.path.insert(0, ROOT)
    import libpath  # noqa: F401,PLC0415  (finds the shared library)
    from nfua_common import fonts  # noqa: PLC0415
    role = args[0] if args else "ui"
    if role not in fonts.ROLES or len(args) > 1:
        print("usage: bridge.py font [%s]" % "|".join(fonts.ROLES), file=sys.stderr)
        return 2
    fam = fonts.family(role)
    if not fam:
        return 1
    print(fam)
    return 0


def main():
    args = sys.argv[1:]
    cmds = {"catalog": cmd_catalog, "startup": cmd_startup, "set": cmd_set, "restart": cmd_restart, "eventlog": cmd_eventlog,
            "font": cmd_font}
    if not args or args[0] not in cmds:
        print(__doc__)
        return 2
    try:
        return cmds[args[0]](args[1:])
    except KeyError as e:
        print(f"unknown item {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
