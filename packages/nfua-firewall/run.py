#!/usr/bin/env python3
"""NFUA Firewall (firewall.cpl and wf.msc) for ufw on this desktop.

    nfua-firewall                     the Control Panel item (status page)
    nfua-firewall --page PAGE         status | apps | onoff | notify | defaults | troubleshoot | advanced
                                      (advanced = wf.msc, NFUA Firewall with Advanced Security)
    nfua-firewall [--page apps] --allow-port PROTO/PORT [--name NAME] [--program PATH]
                                      Allowed apps with "Add an app" filled in (PROTO tcp, udp or any;
                                      PORT 51413, 8000-8010 or 80,443): the Event Viewer's "Allow access".
                                      Nothing changes until the user presses Add and polkit allows it.
    nfua-firewall --list [--json]     on / off, networks and their profiles, inbound and outbound rules,
                                      allowed apps, application profiles (read-only)
    nfua-firewall --scan [--json]     what listens on this PC and what the firewall does to it now, and
                                      what turning it on would do with the proposed allow rules (read-only)
    nfua-firewall --status            JSON: running, windows, page, counts, theme fields
    nfua-firewall --get KEY | --set KEY=VALUE [KEY=VALUE...] | --do refresh
    nfua-firewall --quit              close the windows

Exit codes: 0 done, 1 refused / not readable, 2 usage. Nothing on the command line changes the
firewall: every change is a click in the window and a permission prompt (polkit) from the root
service that install.py --helper puts in place. A window started from an automation session only shows.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
from nfua_common import cli, config, instance, paths, scale          # noqa: E402  (no Qt here)

APP = wire.APP
SOCK = instance.socket_path(APP)
SETTINGS = paths.config_dir(wire.FILES, "settings.json")
OLD_SOCKS = [instance.socket_path(o) for o in wire.old_names()]   # a window still open under the old name


def ask(line, timeout):
    """The reply of the open window: the new socket first, then a window started under the old name
    (side by side for one restart after the rename); None when none is open."""
    for sock in [SOCK] + OLD_SOCKS:
        reply = instance.ask(sock, line, timeout=timeout)
        if reply is not None:
            return reply
    return None
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "actions_pane": cli.Bool(True, "wf.msc View > Action Pane"),
        "notify_private": cli.Bool(True, "Notify me when NFUA Firewall blocks a new app (private networks)"),
        "notify_public": cli.Bool(True, "Notify me when NFUA Firewall blocks a new app (public networks)"),
        "refresh": cli.Action("read the firewall again (Refresh)")}
PAGES = ("status", "apps", "onoff", "notify", "defaults", "troubleshoot", "advanced")


def stopped_state():
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=config.read(SETTINGS).get("theme", "follow")))
    return st


def list_firewall(as_json):
    import model
    st, err = model.read_state(model.Client())
    s = model.summary(st)
    s["read_error"] = err
    if as_json:
        print(json.dumps(s, indent=1))
        return 0
    print("NFUA Firewall: %s (ufw %s, logging %s)" % ("On" if s["enabled"] else "Off", s["status"],
                                                                   s["logging"]))
    print("Defaults: incoming %(incoming)s, outgoing %(outgoing)s, routed %(routed)s" % s["defaults"])
    for n in s["networks"] or []:
        print("Network %s: %s, %s" % (n["name"], n.get("state"), "Private" if n.get("category") == "private" else "Public"))
    if s["note"]:
        print("Note: %s" % s["note"])
    for title, rows in (("Inbound Rules", s["inbound"]), ("Outbound Rules", s["outbound"])):
        if rows is None:
            continue
        print(title)
        for r in rows:
            print("  %-44s %-7s %-4s %-20s %-6s %-14s %s" % (r["name"][:44], r["profile"], r["enabled"], r["action"],
                                                             r["protocol"], r["local_port"][:14], r["remote_address"]))
    print("Allowed apps")
    for a in s["allowed_apps"]:
        print("  %-44s Private %-3s Public %s" % (a["name"][:44], "yes" if a["private"] else "no",
                                                  "yes" if a["public"] else "no"))
    return 0


def scan(as_json):
    import model
    st, err = model.read_state(model.Client())
    socks = model.listeners()
    now = model.verdicts(st, socks) if st.get("enabled") else [dict(s, verdict="allowed", why="the firewall is off")
                                                                for s in socks]
    plan = model.turn_on_plan(st)
    known = {p["name"] for p in st.get("profiles", [])}
    extra = [dict(model.fs.validate_rule(f, known), id="plan", status="active")
             for f in model.plan_rules(plan, {p["key"] for p in plan if p["on"]})]
    if_on = model.verdicts(st, socks, extra)
    out = {"enabled": st.get("enabled"), "read_error": err, "now": now, "if_turned_on": if_on,
           "proposed": [{k: p[k] for k in ("key", "title", "on", "exists", "fields")} for p in plan]}
    if as_json:
        print(json.dumps(out, indent=1))
        return 0
    print("Listening sockets (firewall %s):" % ("on" if st.get("enabled") else "off"))
    for v in if_on:
        print("  %-18s %-4s %-6d %-16s when on: %s (%s)" % ((v["process"] or "?")[:18], v["proto"], v["port"],
                                                          v["address"][:16], v["verdict"], v["why"]))
    print("Proposed allow rules before turning on:")
    for p in plan:
        print("  [%s] %s%s" % ("x" if p["on"] else " ", p["title"], "  (already there)" if p["exists"] else ""))
    return 0


def parse_page(args):
    """(page, allow spec or None); (None, None) after a usage message."""
    def bad(text):
        print("nfua-firewall: %s (see --help)" % text, file=sys.stderr)
        return None, None
    page, allow, opts = "status", None, {}
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--page", "--allow-port", "--name", "--program"):
            if i + 1 >= len(args):
                return bad("%s needs a value" % a)
            if a in opts:
                return bad("%s given twice" % a)
            opts[a] = args[i + 1]
            i += 2
        else:
            return bad("unknown argument %s" % a)
    if "--page" in opts:
        page = opts["--page"]
        if page not in PAGES:
            return bad("--page needs one of %s" % ", ".join(PAGES))
    if "--allow-port" in opts:
        if page not in ("status", "apps") or ("--page" in opts and page != "apps"):
            return bad("--allow-port goes with --page apps")
        sys.path.insert(0, os.path.join(HERE, "service"))
        import fwservice as fs
        proto, _, port = opts["--allow-port"].partition("/")
        proto = proto.lower()
        if proto not in ("tcp", "udp", "any"):
            return bad("--allow-port is PROTO/PORT with PROTO tcp, udp or any")
        try:
            port = fs.check_ports(port.replace("-", ":"))
        except fs.Invalid as e:
            return bad("--allow-port: %s" % e)
        if not port:
            return bad("--allow-port needs a port")
        name = opts.get("--name", "")
        if name and not fs.NAME_RE.match(name):
            return bad("--name: up to 80 characters, no control characters, no '")
        prog = opts.get("--program", "")
        if prog and not prog.startswith("/"):
            return bad("--program needs a full path")
        allow = {"proto": proto, "port": port, "name": name, "program": prog}
        page = "apps"
    elif "--name" in opts or "--program" in opts:
        return bad("--name / --program go with --allow-port")
    return page, allow


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        wire.migrate()                    # once, before a --set writes the new settings folder
        return cli.run_hooks(args, APP, KEYS, SOCK, SETTINGS,
                             stopped=stopped_state, strict=True, running=lambda: instance.lock_pid(APP))
    if args[:1] in (["--list"], ["--scan"]):
        bad = [a for a in args[1:] if a != "--json"]
        if bad:
            print("nfua-firewall: unknown option %s for %s" % (bad[0], args[0]), file=sys.stderr)
            return 2
        return (list_firewall if args[0] == "--list" else scan)("--json" in args)
    if args[:1] == ["--quit"]:
        for sock in [SOCK] + OLD_SOCKS:
            instance.ask(sock, "QUIT", timeout=3)
        return 0
    page, allow = parse_page(args)
    if page is None:
        return 2
    line = ("ALLOW\t" + json.dumps(allow)) if allow else ("PAGE\t" + page)
    reply = ask(line, timeout=5)
    if reply:
        if reply.startswith("ERR"):
            print("nfua-firewall: %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print("nfua-firewall: the open NFUA Firewall window does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(page, allow)


if __name__ == "__main__":
    sys.exit(main())
