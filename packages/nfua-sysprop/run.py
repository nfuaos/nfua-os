#!/usr/bin/env python3
"""System Properties (sysdm.cpl) for this desktop.

    nfua-sysprop [--tab name|hardware|advanced|protection|remote]
                                     System Properties on that tab (default: Computer Name)
    nfua-sysprop --env               Environment Variables on their own ("Edit environment variables for
                                     your account"; rundll32 sysdm.cpl,EditEnvironmentVariables)
    nfua-sysprop --performance | --startup | --profiles
                                     Performance Options / Startup and Recovery / User Profiles on their own
    nfua-sysprop --list [--json] [--values]
                                     computer name, boot menu, environment variables with where they come
                                     from (names only; --values adds them), backups, swap, profiles (read-only)
    nfua-sysprop --mitigations [--json]
                                     CPU security mitigations state (Current Boot vs Next Boot, read-only)
    nfua-sysprop --set-mitigations on|off [--json]
                                     toggle CPU security mitigations via the polkit root helper
    nfua-sysprop --status            JSON: running, tab, dialogs, helper, theme fields
    nfua-sysprop --get KEY | --set KEY=VALUE [...]
    nfua-sysprop --quit              close the windows

Keys: theme (follow, dark, light), import_all (true: the sign-in importer applies every
~/.config/environment.d file to the desktop session; false: only 99-nfua-sysprop.conf).
Exit codes: 0 done, 1 refused / not readable, 2 usage. Nothing on the command line changes the
system: every change is a click in a window (and polkit's password prompt for root's files). When
started from an automation session the window only shows.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                                    # noqa: E402  (finds nfua_common)
from nfua_common import cli, config, instance, scale          # noqa: E402  (no Qt here)

APP = wire.APP
SOCK = instance.socket_path(APP)
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"), "the look: follow the shell, or pin Dark / Light"),
        "import_all": cli.Bool(True, "the sign-in importer also applies your other ~/.config/environment.d files to "
                                     "programs started from the desktop (off: only 99-nfua-sysprop.conf)")}
TABS = ("name", "hardware", "advanced", "protection", "remote")
DIALOG_FLAGS = {"--env": "env", "--performance": "performance", "--startup": "startup", "--profiles": "profiles"}


def socks():
    """This app's socket, then the old name's (a window of the build before the rename, for one
    restart)."""
    return [SOCK] + [instance.socket_path(o) for o in wire.old_names()]


def stopped_state():
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=config.read(config.path(wire.CONFIG_APP, "settings.json")).get("theme", "follow")))
    return st


def listing(values=False):
    import envmodel
    import sysbus
    import sysinfo
    from sysbus import sp
    out = {"helper": {"installed": sysbus.Helper().installed(),
                      "current": None if sysbus.service_outdated() is None else not sysbus.service_outdated()},
           "changes_allowed": sysbus.gate() is None, "gate": sysbus.gate()}
    c = sysinfo.computer()
    pretty, perr = sysinfo.pretty()
    out["computer"] = {"name": c["static"], "running_name": c["kernel"], "pending_restart": c["pending"],
                       "workgroup": c["workgroup"], "description": pretty, "description_error": perr,
                       "old_name_in_hosts": c["tidy"]}
    try:
        b = sysbus.Helper().boot_state()
        out["boot"] = {"default": b["values"].get("GRUB_DEFAULT"), "default_entry": b["default_entry"],
                       "os_prober": b.get("os_prober") or {"in_menu": [e["path"] for e in sp.os_prober_entries(
                           b["entries"]) if e["os"]], "on": None, "old_helper": True},
                       "values": b["values"], "menu_forced": b.get("menu_forced"), "overrides": b.get("overrides"),
                       "entries": [e["path"] for e in b["entries"] if e["os"]]}
    except sysbus.ServiceError as e:
        vals = sp.effective_default_grub(sysbus.real_path("/etc/default/grub"),
                                         sysbus.real_path("/etc/default/grub.d"))
        out["boot"] = {"values": {k: vals.get(k) for k in sp.GRUB_KEYS},
                       "entries": None, "note": "boot menu not readable without the helper (%s)" % e.kind}
    vals = sp.effective_default_grub(sysbus.real_path("/etc/default/grub"),
                                     sysbus.real_path("/etc/default/grub.d"))
    osp = (out["boot"].get("os_prober") if out["boot"].get("entries") is not None else None)
    osp_override = (out["boot"].get("overrides") or {}).get("GRUB_DISABLE_OS_PROBER")
    out["dual_boot"] = {
        "os_prober_setting": vals.get("GRUB_DISABLE_OS_PROBER"),
        "os_prober_on": (osp["on"] if osp and osp["on"] is not None and not osp_override
                         else sp.os_prober_on(vals.get("GRUB_DISABLE_OS_PROBER"), None)),
                        "os_prober_installed": os.access("/usr/bin/os-prober", os.X_OK) if not sysbus.stand_in()
                        else (osp or {}).get("installed"),
                        "other_systems_in_menu": osp.get("in_menu") if osp else None}
    try:
        c = sysbus.Timedated().state()
        out["dual_boot"]["clock"] = {"local_rtc": c["LocalRTC"], "ntp": c["NTP"], "timezone": c["Timezone"]}
    except sysbus.ServiceError as e:
        out["dual_boot"]["clock"] = {"error": e.kind}
    env = None
    try:
        from nfua_common import scale as sc
        env = sc.original_env()
    except Exception:
        pass
    env = dict(env or os.environ)

    def row(r):
        d = {"name": r["name"], "file": r.get("path"), "editable": r["editable"], "why": r.get("why") or None}
        if values:
            d["value"] = r["template"]
        return d
    out["user_variables"] = [row(r) for r in envmodel.user_rows(env)]
    out["system_variables"] = [row(r) for r in envmodel.system_rows(env, environment=sysbus.real_path("/etc/environment"))]
    try:
        import signin
        imp = signin.compute(env)
        out["signin_import"] = {"import_all": imp["import_all"], "export": sorted(imp["exports"]),
                                "skipped": imp["skipped"], "path_before": imp["path"]["before"],
                                "path_after": imp["path"]["after"]}
    except Exception as e:
        out["signin_import"] = {"error": str(e)}
    out["backups"] = [{k: r.get(k) for k in ("title", "timer", "service", "user", "on", "running", "result",
                                              "last_start", "next", "error")} for r in sysinfo.backup_rows()]
    sw = sysinfo.swaps()
    out["swap"] = {"total": sw["total"], "areas": [{k: a[k] for k in ("name", "kind", "size", "priority")}
                                                  for a in sw["areas"]], "sysctl": sw["sysctl"]}
    mit = sysinfo.mitigations()
    out["mitigations"] = {k: mit.get(k) for k in ("current_boot", "current_label", "next_boot", "next_label",
                                                  "pending_reboot", "managed_file", "managed_exists", "external_off",
                                                  "summary")}
    out["profiles"] = [{k: p[k] for k in ("name", "home", "current")} for p in sysinfo.profiles()]
    out["remote"] = sysinfo.remote()
    return out


def print_listing(d):
    c = d["computer"]
    print("Computer name: %s%s   Workgroup: %s   Description: %s" % (
        c["name"], " (after the restart; running as %s)" % c["running_name"] if c["pending_restart"] else "",
        c["workgroup"], c["description"] or "-"))
    b = d["boot"]
    print("Boot: GRUB_DEFAULT=%s  timeout=%s style=%s recovery=%s" % (
        b["values"].get("GRUB_DEFAULT"), b["values"].get("GRUB_TIMEOUT"), b["values"].get("GRUB_TIMEOUT_STYLE"),
        b["values"].get("GRUB_RECORDFAIL_TIMEOUT") or "(30)"))
    for e in b.get("entries") or []:
        print("  %s" % e)
    db = d["dual_boot"]
    clk = db.get("clock") or {}
    print("Other systems at startup (os-prober): %s (GRUB_DISABLE_OS_PROBER=%s)%s" % (
        "on" if db["os_prober_on"] else "off", db["os_prober_setting"] or "(unset = auto)",
        "" if db["os_prober_on"] is None or db["other_systems_in_menu"] is None
        else "; in the menu: " + (", ".join(db["other_systems_in_menu"]) or "none")))
    print("Hardware clock: %s" % ("error %s" % clk["error"] if "error" in clk else
                                  "%s (%s, network time %s)" % ("local time" if clk["local_rtc"] else "UTC",
                                                                clk["timezone"], "on" if clk["ntp"] else "off")))
    for title, rows in (("User variables", d["user_variables"]), ("System variables", d["system_variables"])):
        print(title)
        for r in rows:
            print("  %-28s %s%s" % (r["name"], "= %s  " % r["value"] if "value" in r else "",
                                    r["why"] or (r["file"] or "")))
    si = d["signin_import"]
    print("Sign-in import: %s" % json.dumps(si))
    for r in d["backups"]:
        print("Backup: %s: %s" % (r["title"], "on" if r["on"] else ("off" if r["on"] is False else r.get("error"))))
    print("Swap: %d MB in %d areas" % (d["swap"]["total"] // 1048576, len(d["swap"]["areas"])))
    mit = d.get("mitigations") or {}
    print("CPU mitigations: current=%s  next=%s" % (mit.get("current_label"), mit.get("next_label")))
    rem = d.get("remote") or {}
    sun, moon = rem.get("sunshine") or {}, rem.get("moonlight") or {}
    ssh, xrdp = rem.get("ssh") or {}, rem.get("xrdp") or {}
    print("Remote: Sunshine=%s  Moonlight=%s  SSH=%s  xrdp=%s" % (
        ("running" if sun.get("running") else "stopped") if sun.get("installed") else "not installed",
        "installed" if moon.get("installed") else "not installed",
        ssh.get("state", "not_installed"),
        xrdp.get("state", "not_installed"),
    ))
    print("Helper: %s" % json.dumps(d["helper"]))


def _cmd_mitigations(args):
    import sysinfo
    bad = [a for a in args if a != "--json"]
    if bad:
        print("nfua-sysprop: unknown option %s for --mitigations" % bad[0], file=sys.stderr)
        return 2
    st = sysinfo.mitigations()
    if "--json" in args:
        print(json.dumps(st, indent=1, default=str))
    else:
        print("Current Boot: %s" % st.get("current_label"))
        print("Next Boot:    %s" % st.get("next_label"))
        if st.get("pending_reboot"):
            print("Pending:      reboot required for change to take effect")
        s = st.get("summary") or {}
        print("Hardware:     %d entries (%d mitigated, %d vulnerable, %d not affected)" % (
            s.get("total", 0), s.get("mitigated", 0), s.get("vulnerable", 0), s.get("not_affected", 0)))
    return 0


def _cmd_set_mitigations(args):
    import sysbus
    want_json = "--json" in args
    rest = [a for a in args if a != "--json"]
    if len(rest) != 1 or rest[0] not in ("on", "off"):
        print("nfua-sysprop: --set-mitigations expects on or off", file=sys.stderr)
        return 2
    why = sysbus.gate()
    if why:
        print("nfua-sysprop: " + why, file=sys.stderr)
        return 1
    enabled = rest[0] == "on"
    try:
        h = sysbus.Helper()
        st = h.mitigations()
        res = h.set_mitigations(enabled, st["base"])
    except sysbus.ServiceError as e:
        print("nfua-sysprop: %s" % e.message, file=sys.stderr)
        return 1
    if want_json:
        print(json.dumps(res, indent=1, default=str))
    else:
        nxt = (res.get("state") or {}).get("next_label") or ("On — Safe Default" if enabled else "Off — Max Performance")
        print("Next Boot set to: %s (reboot required)" % nxt if res.get("changed") else "Already %s" % nxt)
    return 0


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, config.path(wire.CONFIG_APP, "settings.json"),
                             stopped=stopped_state, strict=True, running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--list"]:
        bad = [a for a in args[1:] if a not in ("--json", "--values")]
        if bad:
            print("nfua-sysprop: unknown option %s for --list" % bad[0], file=sys.stderr)
            return 2
        d = listing("--values" in args)
        if "--json" in args:
            print(json.dumps(d, indent=1, default=str))
        else:
            print_listing(d)
        return 0
    if args[:1] == ["--mitigations"]:
        return _cmd_mitigations(args[1:])
    if args[:1] == ["--set-mitigations"]:
        return _cmd_set_mitigations(args[1:])
    if args[:1] == ["--quit"]:
        for sock in socks():
            instance.ask(sock, "QUIT", timeout=3)
        return 0
    line = "TAB\tname"
    if args[:1] == ["--tab"]:
        if len(args) != 2 or args[1] not in TABS:
            print("nfua-sysprop: --tab needs one of %s" % ", ".join(TABS), file=sys.stderr)
            return 2
        line = "TAB\t" + args[1]
    elif len(args) == 1 and args[0] in DIALOG_FLAGS:
        line = "OPEN\t" + DIALOG_FLAGS[args[0]]
    elif args:
        print("nfua-sysprop: unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    reply = None
    for sock in socks():                # an open window of the build before the rename answers too
        reply = instance.ask(sock, line, timeout=5)
        if reply is not None:
            break
    if reply:
        if reply.startswith("ERR"):
            print("nfua-sysprop: %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print("nfua-sysprop: the open System Properties window does not answer", file=sys.stderr)
        return 1
    wire.migrate()                      # once: the old settings / data / state folders to ~/.config/nfua/sysprop ...
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(line)


if __name__ == "__main__":
    sys.exit(main())
